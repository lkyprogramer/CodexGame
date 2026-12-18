#!/usr/bin/env python3
"""K24 lifecycle driver: one fixed request sequence against a running astral serve.

The server must run with ASTRAL_PREFILL_LOG=1 and its stderr in a fresh file (--log). Requests are
sent one at a time; prompts are token-id lists cut from the T17 ids file. Writes one JSON object
with the per-request results and the prefill_block events of the cancelled request.
"""
import argparse
import http.client
import json
import re
import socket
import struct
import sys
import time
from contextlib import closing
from pathlib import Path

PATH = "/v1/completions"
# name, prompt length, offset into the ids file, speculative, cancel after this many target blocks
SEQUENCE = [
    ("A", 8192, 0, True, 0),         # draft 1 (below alt-from): capture, then replay
    ("B", 6144, 9000, True, 0),      # same draft, new prompt: replay from the first block
    ("C", 20480, 16000, True, 0),    # crosses alt-from: draft 2 swapped in, new key, capture
    ("D", 24576, 40000, True, 0),    # draft 2 again: replay from the first block
    ("E", 30000, 70000, True, 2),    # draft 2, disconnected (RST) after two target blocks
    ("F", 10000, 110000, True, 0),   # draft 1 after the cancel; 1,808-row tail block
    ("G", 30000, 70000, True, 0),    # E's prompt to completion
    ("H", 1000, 130000, True, 0),    # no full block
    ("J", 8192, 0, False, 0),        # plain request with drafts loaded (no active draft)
    ("K", 8192, 140000, True, 0),    # draft 1 right after the plain request
    ("I", 8192, 0, True, 0),         # A's prompt again (must equal A within the arm)
]
BLOCK = re.compile(r"prefill_block mode=(plain|spec) phase=(target|draft|cancel) pos=(\d+) rows=(\d+) total=(\d+)\n")


def events(log, start, end, total):
    with log.open() as reader:
        reader.seek(start)
        text = reader.read(max(0, end - start))
    out = []
    for line in text.splitlines(keepends=True):
        m = BLOCK.fullmatch(line)
        if m and int(m[5]) == total:
            out.append([m[1], m[2], int(m[3]), int(m[4])])
    return out


def post(host, port, body, timeout):
    payload = json.dumps(body).encode()
    head = (f"POST {PATH} HTTP/1.1\r\nHost: {host}:{port}\r\nContent-Length: {len(payload)}\r\n"
            "Content-Type: application/json\r\nConnection: close\r\n\r\n").encode()
    stream = socket.create_connection((host, port), timeout)
    stream.sendall(head + payload)
    response = http.client.HTTPResponse(stream)
    response.begin()
    return stream, response


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("port", type=int)
    ap.add_argument("ids", type=Path)
    ap.add_argument("--log", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--max-tokens", type=int, default=64)
    ap.add_argument("--timeout", type=float, default=600)
    a = ap.parse_args()
    ids = json.loads(a.ids.read_text())
    results = []
    for name, n, off, spec, cancel_after in SEQUENCE:
        prompt = ids[off:off + n]
        if len(prompt) != n:
            sys.exit(f"ids file too short for {name}")
        body = {"prompt": prompt, "temperature": 0, "max_tokens": a.max_tokens, "ignore_eos": True, "speculative": spec}
        rec = {"name": name, "n": n, "offset": off, "speculative": spec, "_start": a.log.stat().st_size}
        start = rec["_start"]
        t0 = time.monotonic()
        if cancel_after:
            body["stream"] = True
            stream, response = post("127.0.0.1", a.port, body, a.timeout)
            with stream, closing(response):
                if response.status != 200:
                    sys.exit(f"{name}: HTTP {response.status}")
                deadline = time.monotonic() + a.timeout
                while time.monotonic() < deadline:
                    ev = [e for e in events(a.log, start, a.log.stat().st_size, n) if e[1] == "target"]
                    if len(ev) >= cancel_after:
                        break
                    time.sleep(0.01)
                else:
                    sys.exit(f"{name}: no target blocks seen")
                stream.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            rec["cancel_sent_after_s"] = round(time.monotonic() - t0, 3)
        else:
            stream, response = post("127.0.0.1", a.port, body, a.timeout)
            with stream, closing(response):
                if response.status != 200:
                    sys.exit(f"{name}: HTTP {response.status}")
                r = json.load(response)
            ch = r["choices"][0]
            rec.update(text=ch.get("text"), finish_reason=ch.get("finish_reason"), usage=r.get("usage"),
                       seconds=round(time.monotonic() - t0, 3))
        results.append(rec)
        print(name, n, "spec" if spec else "plain", rec.get("usage"), rec.get("seconds", rec.get("cancel_sent_after_s")), flush=True)
    # The cancelled request's events: from its start to G's start. Only E and G have total 30000,
    # and G is sent after F has completed, so E's terminal cancel line is already written.
    for i, r in enumerate(results):
        if r.get("cancel_sent_after_s") is not None:
            end = next(x["_start"] for x in results[i + 1:] if x["n"] == r["n"])
            r["events"] = events(a.log, r["_start"], end, r["n"])
    for r in results:
        r.pop("_start")
    a.out.write_text(json.dumps(results, indent=1) + "\n")



if __name__ == "__main__":
    main()
