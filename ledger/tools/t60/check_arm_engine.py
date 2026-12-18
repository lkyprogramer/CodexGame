#!/usr/bin/env python3
"""Join a T60 arm's Pi HTTP receipts to a dedicated engine boot's sealed request log."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_bytes())


def json_lines(data):
    return [json.loads(line) for line in data.splitlines()]


def check_response(path, rec):
    finished = []
    usages = []
    done = False
    for line in path.read_bytes().splitlines():
        if not line.startswith(b"data:"):
            continue
        require(not done, "SSE data after [DONE]")
        data = line[5:].strip()
        if data == b"[DONE]":
            done = True
            continue
        event = json.loads(data)
        require(event.get("id") == rec["request_id"] and not event.get("error"), "wrong request id or error in archived SSE")
        finished.extend(c["finish_reason"] for c in event.get("choices", []) if c.get("finish_reason"))
        if event.get("usage") is not None:
            usages.append(event["usage"])
    require(done and finished == [rec["finish_reason"]] and usages == [rec["usage"]],
            "archived SSE lacks unique finish, usage or [DONE]")


def check_arm(arm_dir, engine_dir):
    run = read_json(arm_dir / "run.json")
    summaries = read_json(arm_dir / "summary.json")
    ident = read_json(engine_dir / "service_identity.json")
    process = read_json(engine_dir / "identity.json")
    server_rc = int((engine_dir / "server-exit.txt").read_text().strip())
    require((process["arm"], process["pid"], process["sha256"], process["port"]) ==
            (ident["arm"], ident["pid"], ident["exe_sha256"], ident["listen_port"])
            and ident["server_rc"] == server_rc, "sealed identity differs from live process receipt")
    log = (engine_dir / "requests.jsonl").read_bytes()
    digest = hashlib.sha256(log).hexdigest()
    require(run["mode"] == "T60" and run["os_isolated"] is True, "not an isolated T60 arm")
    boot, mode = ident["boot"], ident["mode"]
    require(re.fullmatch(r"[0-9a-f]{16}", boot) and mode in ("plain", "spec"), "invalid engine boot or mode")
    require(type(ident["pid"]) is int and ident["pid"] > 0
            and type(ident["listen_port"]) is int and 0 < ident["listen_port"] <= 65535,
            "missing serving PID or listening port")
    require(ident["arm"] == run["arm"] and ident["model"] == run["model"] and ident["context"] == run["context"]
            and re.fullmatch(r"[0-9a-f]{64}", ident["exe_sha256"])
            and ident["exe_sha256"] == run["server_sha256"], "serving identity differs from arm")
    expected_port = run.get("engine_listen_port") or urlsplit(run["url"]).port
    require(expected_port == ident["listen_port"], "remote port differs from arm")
    require(digest == ident["requests_sha256"], "engine log digest mismatch")

    case_ids = run["case_ids"]
    require(len(case_ids) == len(set(case_ids)) == 8 and all(re.fullmatch(r"[A-Z]{2}[0-9]{3}", s) for s in case_ids)
            and [c["case_id"] for c in summaries] == case_ids, "incomplete planned denominator")
    groups = {}
    for row in json_lines(log):
        require(row["version"] == 1 and row["boot"] == boot, "different engine boot in dedicated log")
        groups.setdefault(row["request_id"], []).append(row)

    joined = []
    seen = set()
    outcomes = []
    for case in summaries:
        name = case["case_id"]
        captured = case["capture_status"]
        require(captured in ("PASS", "FAIL", "NOT_RUN"), f"{name}: invalid capture status")
        path = arm_dir / name / "http.jsonl"
        wire = sorted(json_lines(path.read_bytes()), key=lambda r: r["sequence"]) if path.exists() else []
        if captured == "NOT_RUN":
            require(not wire and not case.get("http_requests"), f"{name}: requests for unstarted case")
            outcomes.append({"case_id": name, "status": "NOT_RUN", "autonomous_complete": False})
            continue
        require(wire == case.get("http_requests", []) and
                [r["sequence"] for r in wire] == list(range(1, len(wire) + 1)),
                f"{name}: raw HTTP receipts differ from summary")
        if captured == "PASS":
            require(wire and case.get("capture_complete") is True and case.get("terminal_ok") is True
                    and case.get("verifier", {}).get("artifact_correct") is True
                    and case.get("pi_rc") == 0 and case.get("timed_out") is False,
                    f"{name}: PASS lacks Pi and verifier evidence")
        for rec in wire:
            rid = rec.get("request_id")
            require(isinstance(rid, str) and rid not in seen and rid in groups, f"{name}: missing or reused engine request id {rid!r}")
            seen.add(rid)
            request = (arm_dir / name / f"http-{rec['sequence']:03d}.request.json").read_bytes()
            body = json.loads(request)
            require(hashlib.sha256(request).hexdigest() == rec["request_sha256"]
                    and body.get("model") == rec["model"] and body.get("max_tokens") == rec["max_tokens"],
                    f"{name}/{rid}: raw Pi request differs from HTTP receipt")
            events = groups[rid]
            labels = [e["event"] for e in events]
            require(labels[0] == "request_queued" and labels.count("request_queued") == 1
                    and labels[-1] == "request_end" and labels.count("request_end") == 1,
                    f"{name}/{rid}: missing or duplicate engine boundaries")
            queued, end = events[0]["data"], events[-1]["data"]
            require(rec["model"] == run["model"] and queued["mode"] == mode
                    and queued["max_tokens"] == rec["max_tokens"], f"{name}/{rid}: request settings differ")
            if end["phase"] == "worker":
                require(labels.count("kv_layout") == 1 and labels[1] == "kv_layout"
                        and events[1]["data"]["capacity"] == ident["context"]
                        and events[1]["data"]["mode"] == mode, f"{name}/{rid}: engine layout differs")
            else:
                require(end["phase"] == "queue" and end["finish"] == "cancelled", f"{name}/{rid}: unexpected end")
            if rec.get("done") and not rec.get("error"):
                check_response(arm_dir / name / f"http-{rec['sequence']:03d}.response", rec)
                usage = rec.get("usage") or {}
                expected_finish = "stop" if rec.get("finish_reason") == "tool_calls" else rec.get("finish_reason")
                require(expected_finish in ("length", "stop") and end["finish"] == expected_finish
                        and queued["prompt_tokens"] == usage.get("prompt_tokens")
                        and end["worker_enqueued_tokens"] == usage.get("completion_tokens"),
                        f"{name}/{rid}: engine finish or usage differs from HTTP")
            elif captured == "PASS":
                raise ValueError(f"{name}/{rid}: PASS contains unfinished HTTP request")
            joined.append({"case_id": name, "sequence": rec["sequence"], "boot": boot, "request_id": rid,
                           "worker_finish": end["finish"]})
        outcomes.append({"case_id": name, "status": captured, "autonomous_complete": captured == "PASS",
                         "artifact_correct": case.get("verifier", {}).get("artifact_correct")})
    require(joined and seen == set(groups), "unmatched requests in dedicated engine log or no joined requests")
    return {"scope": "request_correlation", "arm": run["arm"], "boot": boot, "pid": ident["pid"],
            "listen_port": ident["listen_port"], "exe_sha256": ident["exe_sha256"], "requests_sha256": digest,
            "planned": len(case_ids), "attempted": sum(c["status"] != "NOT_RUN" for c in outcomes),
            "autonomous_complete": sum(c["autonomous_complete"] for c in outcomes),
            "cases": outcomes, "requests": joined}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm_dir", type=Path)
    parser.add_argument("engine_dir", type=Path)
    args = parser.parse_args()
    try:
        result = check_arm(args.arm_dir, args.engine_dir)
    except (ValueError, OSError, TypeError, KeyError, IndexError) as exc:
        parser.exit(1, f"T60 engine correlation incomplete: {exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
