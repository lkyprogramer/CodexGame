#!/usr/bin/env python3
"""Collect exact Astral prompt IDs and measure full-block prefix opportunities offline."""
import argparse
import hashlib
import http.client
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def signed(value):
    return {**value, "content_sha256": sha(canonical(value))}


def load_inputs(arm):
    run_raw = (arm / "run.json").read_bytes()
    summary_raw = (arm / "summary.json").read_bytes()
    run, summary = json.loads(run_raw), json.loads(summary_raw)
    require(run["mode"] == "T60", "only actual T60 arm receipts qualify")
    cases = run["case_ids"]
    require(cases and len(cases) == len(set(cases)) and [rec["case_id"] for rec in summary] == cases,
            "arm summary differs from the frozen case order")
    expected = {"run_sha256": sha(run_raw), "summary_sha256": sha(summary_raw)}
    rows, omitted, seen = [], [], set()
    for receipt in summary:
        case = receipt["case_id"]
        require(re.fullmatch(r"[A-Z]{2}[0-9]{3}", case), "invalid case ID")
        path = arm / case / "http.jsonl"
        wire = sorted((json.loads(line) for line in path.read_bytes().splitlines()), key=lambda r: r["sequence"]) if path.exists() else []
        require(wire == receipt.get("http_requests", []), f"{case}: HTTP receipt differs from arm summary")
        require([r["sequence"] for r in wire] == list(range(1, len(wire) + 1)), f"{case}: bad request sequences")
        for rec in wire:
            seq, rid = rec["sequence"], rec.get("request_id")
            if not rid:
                omitted.append({"case_id": case, "sequence": seq, "reason": "no SSE request_id"})
                continue
            require(isinstance(rid, str) and rid not in seen, f"{case}: duplicate or invalid request id")
            seen.add(rid)
            body = (arm / case / f"http-{seq:03d}.request.json").read_bytes()
            body_hash = sha(body)
            require(body_hash == rec["request_sha256"], f"{case}/{rid}: body digest differs")
            parsed = json.loads(body)
            require(isinstance(parsed.get("messages"), list) and parsed["model"] == run["model"]
                    and parsed["stream"] is True, f"{case}/{rid}: expected original chat SSE body")
            key = {"case_id": case, "sequence": seq, "request_id": rid, "request_sha256": body_hash}
            rows.append((key, body, rec))
    return run, expected, rows, omitted


def read_local(port, method, path, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        connection.request(method, path, body, {"Content-Type": "application/json", "Connection": "close"})
        with connection.getresponse() as response:
            payload = response.read(4 << 20)
            require(response.status == 200, f"{path}: HTTP {response.status} {payload[:220]!r}")
            return json.loads(payload)
    finally:
        connection.close()


def collect(arm, url):
    run, fingerprints, rows, omitted = load_inputs(arm)
    require(url == run["url"], "collector URL differs from the arm's recorded serving route")
    parsed = urlsplit(url)
    require(parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.port
            and parsed.path == "/v1" and not (parsed.username or parsed.password or parsed.query or parsed.fragment),
            "expected http://127.0.0.1:PORT/v1")
    require(rows, "no completed HTTP capture with an SSE request ID")
    models = read_local(parsed.port, "GET", "/v1/models")
    require(any(m["id"] == run["model"] and m["max_model_len"] == run["context"] for m in models["data"]),
            "serving model ID/context differs from the archived T60 arm")
    captured = []
    for key, body, rec in rows:
        # This is deliberately the archived byte string. Reserializing an
        # object could change nested tool argument order.
        tokenized = read_local(parsed.port, "POST", "/tokenize", body)
        tokens = tokenized["tokens"]
        require(isinstance(tokens, list) and tokens and all(type(i) is int and 0 <= i < (1 << 32) for i in tokens)
                and len(tokens) == tokenized["count"] and tokenized["max_model_len"] == run["context"],
                f"{key['request_id']}: invalid tokenization response")
        usage = rec.get("usage") or {}
        if usage.get("prompt_tokens") is not None:
            require(usage["prompt_tokens"] == len(tokens), f"{key['request_id']}: token count differs from SSE usage")
        captured.append({**key, "tokens": tokens, "tokens_sha256": sha(canonical(tokens)), "count": len(tokens)})
    return signed({"kind": "t60_prompt_ids", "version": 1, "arm": run["arm"], **fingerprints,
                   "url": url, "server_sha256_reported": run["server_sha256"], "models": models,
                   "captured": captured, "omitted": omitted})


def integer(value):
    return type(value) is int and value >= 0


def blocks_for(records, count, rid):
    bounds, cursor, partial = [], 0, False
    previous_elapsed_us = 0
    for event in records:
        if event["event"] != "prefill_block":
            continue
        b = event["data"]
        start, rows = b["begin"], b["rows"]
        require(not partial and integer(start) and start == cursor and integer(rows) and rows > 0
                and start + rows <= count and b["block"] == len(bounds), f"{rid}: invalid prefill block coverage")
        end = start + rows
        committed = b["committed_end"] == end
        require((committed and b["cancelled_before"] is None and b["target_consumed_end"] == end)
                or (not committed and b["cancelled_before"] is not None and b["committed_end"] == start
                    and b["target_consumed_end"] in (start, end)), f"{rid}: inconsistent prefill boundary")
        elapsed_us = event["elapsed_us"]
        require(integer(b["block_us"]) and integer(elapsed_us) and elapsed_us >= previous_elapsed_us
                and elapsed_us >= b["block_us"]
                and all(v is None or integer(v) for v in (b["target_us"], b["draft_us"])),
                f"{rid}: invalid block clock")
        previous_elapsed_us = elapsed_us
        if not committed:
            partial = True
        else:
            require(integer(b["target_us"]), f"{rid}: missing measured target work")
            require(b["target_us"] + (b["draft_us"] or 0) <= b["block_us"], f"{rid}: inconsistent block clock")
            cursor = end
        bounds.append({"block": b["block"], "begin": start, "end": end, "committed": committed,
                       "request_elapsed_us": elapsed_us, "block_us": b["block_us"],
                       "target_us": b["target_us"], "draft_us": b["draft_us"]})
    terminal = records[-1]["data"]
    if terminal["phase"] == "worker" and terminal["finish"] in ("stop", "length"):
        require(cursor == count and not partial, f"{rid}: completed request lacks full measured prefill")
    return bounds, cursor


def lcp(left, right):
    return next((i for i, (a, b) in enumerate(zip(left, right)) if a != b), min(len(left), len(right)))


def measure(arm, engine, token_path, checker):
    run, fingerprints, raw, omitted = load_inputs(arm)
    token_file = json.loads(token_path.read_bytes())
    payload = {k: v for k, v in token_file.items() if k != "content_sha256"}
    require(token_file["content_sha256"] == sha(canonical(payload)), "token receipt content digest mismatch")
    require(payload["kind"] == "t60_prompt_ids" and payload["arm"] == run["arm"]
            and {k: payload[k] for k in fingerprints} == fingerprints and payload["omitted"] == omitted,
            "token receipt differs from the current arm evidence")
    checked = subprocess.run([sys.executable, "-IB", str(checker), str(arm), str(engine)],
                             capture_output=True, text=True, timeout=30)
    require(checked.returncode == 0, "serving identity/request join failed: " + checked.stderr.strip())
    joined = json.loads(checked.stdout)
    require(payload["server_sha256_reported"] == joined["exe_sha256"]
            and len(payload["captured"]) == len(raw) == len(joined["requests"]), "incomplete identity join")
    trace = (engine / "requests.jsonl").read_bytes()
    require(sha(trace) == joined["requests_sha256"], "engine trace changed after join")
    by_request = {}
    for event in (json.loads(line) for line in trace.splitlines()):
        by_request.setdefault((event["boot"], event["request_id"]), []).append(event)
    seen_keys = {r["request_id"]: r for r in joined["requests"]}
    results, pairs, previous = [], [], None
    for tokenized, (raw_key, _, _) in zip(payload["captured"], raw):
        rid = raw_key["request_id"]
        join = seen_keys[rid]
        require(all(tokenized.get(k) == v for k, v in raw_key.items())
                and join["case_id"] == raw_key["case_id"] and join["sequence"] == raw_key["sequence"],
                f"{rid}: case/request identity differs")
        tokens = tokenized["tokens"]
        n = len(tokens)
        ev = by_request[(joined["boot"], rid)]
        require(n == tokenized["count"] == ev[0]["data"]["prompt_tokens"]
                and sha(canonical(tokens)) == tokenized["tokens_sha256"], f"{rid}: token stream differs from engine count or digest")
        blocks, prefill_end = blocks_for(ev, n, rid)
        committed = [b for b in blocks if b["committed"]]
        results.append({**raw_key, "boot": joined["boot"], "prompt_tokens": n, "prefill_committed_end": prefill_end,
                        "worker_finish": ev[-1]["data"]["finish"], "blocks": blocks})
        if previous is not None and previous[0]["case_id"] == raw_key["case_id"]:
            prev_key, prev_tokens, prev_prefill_end = previous
            # Capture can omit a failed request without an ID. Do not jump over it.
            if raw_key["sequence"] == prev_key["sequence"] + 1:
                prefix = lcp(prev_tokens, tokens)
                reusable_end = min(prefix, prev_prefill_end)
                potential = [b for b in committed if b["end"] <= reusable_end]
                crossing = next((b["block"] for b in blocks if b["begin"] < reusable_end < b["end"]), None)
                pairs.append({
                    "case_id": raw_key["case_id"], "previous_request_id": prev_key["request_id"],
                    "request_id": rid, "boot": joined["boot"], "lcp_tokens": prefix,
                    "prefix_covered_by_previous_prefill_tokens": reusable_end,
                    "fully_covered_current_blocks": [b["block"] for b in potential],
                    "crossing_block_excluded": crossing,
                    "potential_full_block_us": sum(b["block_us"] for b in potential),
                    "potential_target_us": sum(b["target_us"] for b in potential),
                    "potential_draft_us": sum(b["draft_us"] or 0 for b in potential),
                    "observed_current_prefill_from_zero": prefill_end == n,
                    "observed_saved_block_us": 0 if prefill_end == n else None,
                })
        previous = raw_key, tokens, prefill_end
    return signed({
        "kind": "t60_kvx00_observation", "version": 1, **fingerprints,
        "token_capture_sha256": token_file["content_sha256"], "engine_requests_sha256": joined["requests_sha256"],
        "arm": joined["arm"], "engine_boot": joined["boot"], "engine_pid": joined["pid"],
        "engine_exe_sha256": joined["exe_sha256"], "requests": results, "adjacent_request_pairs": pairs,
        "scope": "token-compatible whole blocks only; partial blocks excluded; no measured cache savings",
        "residency": "KV survival and restoration at the matching prefix are not established by this observation",
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("collect", "measure"):
        command = commands.add_parser(name)
        command.add_argument("--arm-dir", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if name == "collect":
            command.add_argument("--url", required=True)
        else:
            command.add_argument("--engine-dir", type=Path, required=True)
            command.add_argument("--tokens", type=Path, required=True)
            command.add_argument("--checker", type=Path, default=Path(__file__).with_name("check_arm_engine.py"))
    args = parser.parse_args()
    try:
        result = (collect(args.arm_dir, args.url) if args.command == "collect"
                  else measure(args.arm_dir, args.engine_dir, args.tokens, args.checker))
        with args.output.open("x") as output:
            json.dump(result, output, indent=2, ensure_ascii=False)
            output.write("\n")
    except (ValueError, OSError, TypeError, KeyError, IndexError, http.client.HTTPException, subprocess.SubprocessError) as error:
        parser.exit(1, f"KVX-00 incomplete: {error}\n")
    print(f"KVX-00 {args.command} wrote {args.output} ({result['content_sha256']})")


if __name__ == "__main__":
    main()
