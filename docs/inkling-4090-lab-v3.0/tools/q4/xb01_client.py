#!/usr/bin/env python3
"""XB-01 client: the same streamed /v1/completions requests against an astral server (Inkling `serve` or
`serve-qwen4`), timed on the client side so both engines are measured the same way (v3.0.236).

Usage: xb01_client.py <url> <cases.json> <out.jsonl>

cases.json: a list of {"tag", "ids" (path of space separated token ids), "max_tokens", "speculative" (bool),
"rounds"}; the cases run in the listed order, round by round (round r of every case, then round r + 1), so slow drift
spreads over all cases. Every request: prompt = the ids, temperature 0, ignore_eos, stream with usage. One json line
per request: tag, round, speculative, prompt_tokens, completion_tokens, status, ttft_s (send to the first text),
decode_s (first to last text), decode_ms_per_token ((decode_s) / (completion_tokens - 1)), e2e_s, output_bytes,
text_sha256 (v3.0.245: of the streamed text, so runs can be compared without keeping it), t_send / t_end (unix
seconds, for the memory samples), finish, and the server's request id.
"""
import hashlib
import json
import sys
import time
import urllib.request


def stream(url, body, timeout=3600):
    req = urllib.request.Request(url + "/v1/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    first = last = None
    text, usage, finish, rid, status = [], None, None, None, None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        status = r.status
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            ev = json.loads(data)
            if "error" in ev:
                raise RuntimeError("server error: %s" % ev["error"])
            rid = ev.get("id", rid)
            if ev.get("usage"):
                usage = ev["usage"]
            for ch in ev.get("choices") or []:
                t = ch.get("text") or ""
                if t:
                    now = time.time()
                    first = first if first is not None else now
                    last = now
                    text.append(t)
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
    t1 = time.time()
    return {"status": status, "t_send": t0, "t_end": t1, "first": first, "last": last, "text": "".join(text), "usage": usage,
            "finish": finish, "id": rid}


def run(url, cases, out):
    rounds = max(c["rounds"] for c in cases)
    with open(out, "a") as f:
        for r in range(1, rounds + 1):
            for c in cases:
                if r > c["rounds"]:
                    continue
                with open(c["ids"]) as g:
                    ids = [int(x) for x in g.read().split()]
                body = {"prompt": ids, "max_tokens": int(c["max_tokens"]), "temperature": 0, "ignore_eos": True,
                        "speculative": bool(c["speculative"]), "stream": True, "stream_options": {"include_usage": True}}
                row = {"tag": c["tag"], "round": r, "speculative": bool(c["speculative"]), "prompt_ids": len(ids)}
                try:
                    s = stream(url, body)
                    u = s["usage"] or {}
                    n = u.get("completion_tokens")
                    row.update({"status": s["status"], "id": s["id"], "finish": s["finish"], "prompt_tokens": u.get("prompt_tokens"),
                                "completion_tokens": n, "t_send": s["t_send"], "t_end": s["t_end"], "e2e_s": s["t_end"] - s["t_send"],
                                "ttft_s": None if s["first"] is None else s["first"] - s["t_send"],
                                "decode_s": None if s["first"] is None else s["last"] - s["first"],
                                "output_bytes": len(s["text"].encode("utf-8")),
                                "text_sha256": hashlib.sha256(s["text"].encode("utf-8")).hexdigest()})
                    if n and n > 1 and s["first"] is not None:
                        row["decode_ms_per_token"] = 1e3 * (s["last"] - s["first"]) / (n - 1)
                except Exception as e:  # noqa: BLE001 (a failed request is a row, the report decides)
                    row.update({"status": "error", "error": "%s: %s" % (type(e).__name__, e)})
                f.write(json.dumps(row) + "\n")
                f.flush()
    return 0


def main(argv):
    if len(argv) != 3:
        raise SystemExit(__doc__)
    with open(argv[1]) as f:
        cases = json.load(f)
    return run(argv[0], cases, argv[2])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
