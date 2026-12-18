#!/usr/bin/env python3
"""Q4-15 verdict (contract: docs/07_tasks.md, card "Q4 plain milestone", Q4-15 gates G0-G7). PASS or FAIL; thresholds
are fixed here before the run.

usage: q4_15_check.py <queue dir> --cli <queue 2026-12-07a dir> --out <q15.json>
<queue dir> holds build.txt (the rc lines of q4_15_build.sh), A.json and B.json (q4_15_e2e.py) and g1.json
(q4_15_oracle.py). The CLI references are queue 2026-12-07a's S_<p>_on_r<k>.json (binary 345c1629, the same
session code; qwen4-spec --n 192): plain tokens and timing from "plain", speculative ones from "spec".
"""
import json
import statistics
import sys
from pathlib import Path

PROMPTS = ["a1", "a2", "a3", "l"]
ROUNDS = 5
G1_MIN = 13
CANCEL_S = 1.0
ENGINE_SLOW = 1.01
CLIENT_SLOW = 1.02
STOP_IDS = {248046, 248044}
BUILD_KEYS = ["build", "clippy", "fmt", "test_api", "test_model"]


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def per_token(ms, n):
    return ms / (n - 1) if ms is not None and n and n > 1 else None


def check(q, cli):
    fails, res = [], {"thresholds": {"g1_min": G1_MIN, "cancel_s": CANCEL_S, "engine_slow": ENGINE_SLOW, "client_slow": CLIENT_SLOW}}

    def need(ok, msg):
        if not ok:
            fails.append(msg)
        return ok

    # G0 / G2: build, lints and unit tests (qwen4chat render and parser, the sampler, the engine queue).
    rcs = {}
    for line in (q / "build.txt").read_text().splitlines():
        k, _, v = line.partition("=")
        rcs[k.strip()] = v.strip()
    res["build"] = rcs
    for k in BUILD_KEYS:
        need(rcs.get(k) == "0", "G0 %s rc %s" % (k, rcs.get(k)))
    A, B, g1 = load(q / "A.json"), load(q / "B.json"), load(q / "g1.json")
    # G1: layout and control tokens against the release template.
    res["g1"] = {k: g1.get(k) for k in ("n", "layout_ok", "controls_ok", "flat_equal", "pass")}
    need(g1.get("pass") is True and g1.get("n", 0) >= G1_MIN, "G1 %s" % res["g1"])
    # CLI references.
    ref = {p: [load(cli / ("S_%s_on_r%d.json" % (p, k))) for k in range(1, ROUNDS + 1)] for p in PROMPTS}
    # G3: token parity.
    g3 = {}
    for p in PROMPTS:
        want_plain, want_spec = ref[p][0]["plain"]["tokens"], ref[p][0]["spec"]["tokens"]
        need(all(r["plain"]["tokens"] == want_plain and r["spec"]["tokens"] == want_spec for r in ref[p]), "G3 %s: CLI rounds differ" % p)
        for arm, src, want, mode in [("spec", A, want_spec, "spec"), ("plain", A, want_plain, "plain"), ("plain_nodraft", B, want_plain, "plain")]:
            row = src.get("g3", {}).get("%s_%s" % (p, "spec" if arm == "spec" else "plain")) or {}
            rc = row.get("receipt") or {}
            ok = row.get("status") == 200 and rc.get("tokens") == want and rc.get("mode") == mode and rc.get("finish") == "length"
            g3["%s_%s" % (p, arm)] = ok
            need(ok, "G3 %s %s: status %s mode %s finish %s, tokens equal %s" % (p, arm, row.get("status"), rc.get("mode"), rc.get("finish"), rc.get("tokens") == want))
    res["g3"] = g3
    # G4: cancel in the prefill.
    g4 = B.get("g4") or {}
    rc = g4.get("receipt") or {}
    lat = rc.get("elapsed_us", 0) / 1e6 - g4.get("close_s", 0) if rc else None
    res["g4"] = {"finish": rc.get("finish"), "committed_end": rc.get("committed_end"), "prompt_tokens": g4.get("prompt_tokens"), "latency_s": lat,
                 "after_equal": (g4.get("after") or {}).get("tokens") == ref["a1"][0]["plain"]["tokens"], "ready": g4.get("ready")}
    need(rc.get("finish") == "cancelled", "G4 finish %s" % rc.get("finish"))
    need(isinstance(rc.get("committed_end"), int) and 0 < rc["committed_end"] < g4.get("prompt_tokens", 0), "G4 committed_end %s" % rc.get("committed_end"))
    need(lat is not None and lat <= CANCEL_S, "G4 latency %s s" % lat)
    need(res["g4"]["after_equal"], "G4 next request differs from a fresh session")
    need(g4.get("ready") == 200, "G4 ready %s" % g4.get("ready"))
    # G5: admission and termination.
    g5 = A.get("g5") or {}
    for k in ("too_long", "max_tokens_too_big"):
        need((g5.get(k) or {}).get("status") == 400 and (g5.get(k) or {}).get("receipts_added") == 0, "G5 %s %s" % (k, g5.get(k)))
    for k in ("tool_choice_required", "image_part", "effort_medium", "thinking_conflict"):
        need((g5.get(k) or {}).get("status") == 400, "G5 %s %s" % (k, g5.get(k)))
    need(g5.get("health") == 200 and g5.get("ready") == 200, "G5 health %s ready %s" % (g5.get("health"), g5.get("ready")))
    eos = g5.get("eos") or {}
    erc = eos.get("receipt") or {}
    toks = erc.get("tokens") or []
    over = (erc.get("committed_end") or 0) - (erc.get("prompt_tokens") or 0) - (erc.get("worker_enqueued_tokens") or 0)
    res["g5_eos"] = {"finish": eos.get("finish"), "emitted": erc.get("worker_enqueued_tokens"), "committed_past_output": over, "block": eos.get("block")}
    need(eos.get("status") == 200 and eos.get("finish") == "stop" and erc.get("finish") == "stop", "G5 eos finish %s / %s" % (eos.get("finish"), erc.get("finish")))
    need(not STOP_IDS & set(toks), "G5 eos: a stop token was sent")
    need(0 <= over <= (eos.get("block") or 0), "G5 eos: %s positions committed past the output (block %s)" % (over, eos.get("block")))
    sc = g5.get("stop_content_only") or {}
    need(sc.get("status") == 200 and sc.get("finish") == "stop" and "e" not in (sc.get("content") or ""), "G5 stop string: %s" % {k: sc.get(k) for k in ("status", "finish", "content")})
    # G6: decode overhead against the CLI (medians per prompt).
    g6 = {}
    for arm, src, key, cli_of in [("spec", A, "g6_spec", lambda r: per_token(r["spec"]["decode_ms"], r["spec"]["produced"])),
                                  ("plain", B, "g6_plain", lambda r: per_token(r["plain"]["decode_ms"], r["plain"]["steps"] + 1))]:
        for p in PROMPTS:
            rows = [x for x in (src.get(key) or {}).get(p, []) if x.get("status") == 200]
            c = statistics.median(cli_of(r) for r in ref[p])
            # Tokens produced: a speculative request stops inside its last round, so count what the rounds made (as
            # the CLI's "produced" does), not what was sent.
            n = [(x["accepted"] + x["rounds"] + 1) if arm == "spec" and x.get("rounds") is not None and x.get("accepted") is not None else x.get("emitted") for x in rows]
            eng = [per_token(x.get("decode_ms"), m) for x, m in zip(rows, n)]
            cl = [per_token(None if x.get("last_text_s") is None else (x["last_text_s"] - x["first_text_s"]) * 1e3, m) for x, m in zip(rows, n)]
            ok_rows = len(rows) == 3 and all(v is not None for v in eng + cl) and all(x.get("mode") == arm for x in rows)
            e = statistics.median(eng) / c if ok_rows else None
            k = statistics.median(cl) / c if ok_rows else None
            g6["%s_%s" % (p, arm)] = {"cli_ms": c, "engine_ratio": e, "client_ratio": k}
            need(ok_rows and e <= ENGINE_SLOW and k <= CLIENT_SLOW, "G6 %s %s: engine %s client %s (rows %d)" % (p, arm, e, k, len(rows)))
    res["g6"] = g6
    # G7: tool round trips without protocol errors, at least one complete.
    g7 = A.get("g7") or []
    errors = [(c["scenario"], t) for c in g7 for t in c["turns"] if t.get("status") != 200 or t.get("error") or not t.get("args_json", False)]
    complete = sum(1 for c in g7 if any(t.get("finish") == "tool_calls" for t in c["turns"]) and c["turns"][-1].get("finish") == "stop")
    res["g7"] = {"scenarios": len(g7), "errors": len(errors), "complete": complete}
    need(len(g7) == 3 and not errors, "G7 protocol errors: %s" % errors[:3])
    need(complete >= 1, "G7 no complete tool round trip")
    res["fails"] = fails
    res["verdict"] = "PASS" if not fails else "FAIL"
    return res


def main():
    a = sys.argv[1:]
    q = Path(a[0])
    cli = Path(a[a.index("--cli") + 1])
    out = Path(a[a.index("--out") + 1])
    res = check(q, cli)
    out.write_text(json.dumps(res, indent=1) + "\n")
    for f in res["fails"]:
        print("FAIL:", f)
    print(res["verdict"])


if __name__ == "__main__":
    main()
