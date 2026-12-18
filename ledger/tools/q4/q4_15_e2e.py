#!/usr/bin/env python3
"""Q4-15 end-to-end checks against a running serve-qwen4 (stdlib only; contract: docs/07_tasks.md, Q4 plain milestone).

  q4_15_e2e.py A --base URL --log REQLOG --ids DIR --fixtures F --block N --out OUT
      Server with the DFlash2 draft, ctx 8192, P0. G1 ids (POST /tokenize per fixture; q4_15_oracle.py compares
      them), G3 parity (a1 a2 a3 l: greedy, 192 tokens, ignore_eos, speculative and plain), G5 admission and
      termination, G6 speculative timing (3 streamed rounds per prompt), G7 tool round trips.
  q4_15_e2e.py B --base URL --log REQLOG --ids DIR --long FILE --out OUT
      Server without a draft, ctx 24576. G4 cancel in the prefill of a 20,000-token prompt, then a1 against the
      CLI; G3 plain parity and G6 plain timing (3 streamed rounds per prompt).

Receipts are the server's request log (ASTRAL_REQUEST_LOG): one request_end row per request, matched by id.
"""
import argparse
import http.client
import json
import socket
import time
import urllib.parse
from pathlib import Path

PROMPTS = ["a1", "a2", "a3", "l"]
STOP_IDS = {248046, 248044}


class Server:
    def __init__(self, base, log):
        u = urllib.parse.urlparse(base)
        self.host, self.port, self.log = u.hostname, u.port, Path(log)

    def call(self, method, path, body=None, timeout=600):
        c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        data = None if body is None else json.dumps(body).encode()
        c.request(method, path, body=data, headers={"Content-Type": "application/json"} if data else {})
        r = c.getresponse()
        raw = r.read()
        c.close()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw.decode("utf-8", "replace")

    def stream(self, path, body, timeout=600):
        """POST with stream=true: (status, chunks as (seconds since send, json), seconds to the first byte)."""
        body = dict(body, stream=True)
        c = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        t0 = time.monotonic()
        c.request("POST", path, body=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        r = c.getresponse()
        chunks, first = [], None
        if r.status != 200:
            raw = r.read()
            c.close()
            return r.status, raw.decode("utf-8", "replace"), None
        while True:
            line = r.fp.readline()
            if not line:
                break
            line = line.strip()
            if not line.startswith(b"data: "):
                continue
            now = time.monotonic() - t0
            if first is None:
                first = now
            if line == b"data: [DONE]":
                break
            chunks.append((now, json.loads(line[6:])))
        c.close()
        return 200, chunks, first

    def receipts(self):
        rows = {}
        if self.log.exists():
            for line in self.log.read_text(encoding="utf-8").splitlines():
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get("event") == "request_end":
                    rows[j["request_id"]] = j
        return rows

    def receipt(self, rid, wait=5.0):
        end = time.monotonic() + wait
        while True:
            r = self.receipts().get(rid)
            if r is not None or time.monotonic() > end:
                return r
            time.sleep(0.05)


def ids_of(d, p):
    return [int(x) for x in (Path(d) / (p + ".ids")).read_text().replace(",", " ").split()]


def parity(s, ids_dir, spec, out):
    for p in PROMPTS:
        st, r = s.call("POST", "/v1/completions", {"prompt": ids_of(ids_dir, p), "max_tokens": 192, "temperature": 0, "ignore_eos": True, "speculative": spec})
        rc = s.receipt(r["id"]) if st == 200 else None
        out.setdefault("g3", {})["%s_%s" % (p, "spec" if spec else "plain")] = {
            "status": st, "finish": r["choices"][0]["finish_reason"] if st == 200 else r,
            "receipt": {k: rc["data"].get(k) for k in ("mode", "finish", "tokens", "prefill_ms", "decode_ms", "rounds", "accepted", "committed_end", "prompt_tokens")} if rc else None}


def timing(s, ids_dir, spec, out, rounds=3):
    key = "g6_spec" if spec else "g6_plain"
    for k in range(rounds):
        for p in PROMPTS:
            st, chunks, first = s.stream("/v1/completions", {"prompt": ids_of(ids_dir, p), "max_tokens": 192, "temperature": 0, "ignore_eos": True, "speculative": spec})
            row = {"status": st, "round": k + 1}
            if st == 200 and chunks:
                rc = s.receipt(chunks[0][1]["id"])
                d = rc["data"] if rc else {}
                text = [c for c in chunks if c[1]["choices"] and c[1]["choices"][0].get("text")]
                row.update({"ttft_s": first, "first_text_s": text[0][0] if text else None, "last_text_s": text[-1][0] if text else None,
                            "emitted": d.get("worker_enqueued_tokens"), "mode": d.get("mode"), "prefill_ms": d.get("prefill_ms"),
                            "decode_ms": d.get("decode_ms"), "rounds": d.get("rounds"), "accepted": d.get("accepted")})
            out.setdefault(key, {}).setdefault(p, []).append(row)


def chat(s, body):
    st, r = s.call("POST", "/v1/chat/completions", body)
    rc = s.receipt(r["id"]) if st == 200 and isinstance(r, dict) and "id" in r else None
    return st, r, (rc["data"] if rc else None)


def admission(s, ids_dir, block, out):
    g = out.setdefault("g5", {})
    a1 = ids_of(ids_dir, "a1")
    before = len(s.receipts())
    st, r = s.call("POST", "/v1/completions", {"prompt": (a1 * (8193 // len(a1) + 1))[:8193], "max_tokens": 1})
    g["too_long"] = {"status": st, "receipts_added": len(s.receipts()) - before}
    st, r = s.call("POST", "/v1/completions", {"prompt": a1, "max_tokens": 8192})
    g["max_tokens_too_big"] = {"status": st, "receipts_added": len(s.receipts()) - before}
    for name, body in [
        ("tool_choice_required", {"messages": [{"role": "user", "content": "hi"}], "tool_choice": "required"}),
        ("image_part", {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:,"}}]}]}),
        ("effort_medium", {"messages": [{"role": "user", "content": "hi"}], "reasoning_effort": "medium"}),
        ("thinking_conflict", {"messages": [{"role": "user", "content": "hi"}], "enable_thinking": True, "reasoning_effort": "off"}),
    ]:
        st, r = s.call("POST", "/v1/chat/completions", body)
        g[name] = {"status": st}
    g["health"] = s.call("GET", "/health")[0]
    g["ready"] = s.call("GET", "/ready")[0]
    st, r, d = chat(s, {"messages": [{"role": "user", "content": "Reply with exactly one word: OK"}], "reasoning_effort": "off", "max_tokens": 64, "temperature": 0})
    g["eos"] = {"status": st, "finish": r["choices"][0]["finish_reason"] if st == 200 else r, "content": r["choices"][0]["message"].get("content") if st == 200 else None,
                "receipt": d and {k: d.get(k) for k in ("mode", "finish", "tokens", "committed_end", "prompt_tokens", "worker_enqueued_tokens")}, "block": block}
    st, r, d = chat(s, {"messages": [{"role": "user", "content": "Write one sentence about the sea."}], "reasoning_effort": "low", "max_tokens": 512, "temperature": 0, "stop": ["e"]})
    m = r["choices"][0]["message"] if st == 200 else {}
    g["stop_content_only"] = {"status": st, "finish": r["choices"][0]["finish_reason"] if st == 200 else r, "content": m.get("content"), "reasoning": m.get("reasoning_content")}


TOOLS = [
    {"type": "function", "function": {"name": "get_weather", "description": "Current weather for a city.", "parameters": {"type": "object", "properties": {"city": {"type": "string"}, "unit": {"type": "string", "enum": ["c", "f"]}}, "required": ["city"]}}},
    {"type": "function", "function": {"name": "add", "description": "Add two integers.", "parameters": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}, "required": ["a", "b"]}}},
]
RESULTS = {"get_weather": lambda a: "Sunny, 21 C in %s" % a.get("city"), "add": lambda a: str(int(a.get("a", 0)) + int(a.get("b", 0)))}


def tools(s, out):
    rows = []
    for k, (q, stream) in enumerate([("What is the weather in Paris? Use the tool.", False), ("Use the add tool to compute 17 + 25.", False),
                                     ("Check the weather in Tokyo with the tool, then add 3 and 4 with the other tool.", True)]):
        msgs = [{"role": "user", "content": q}]
        conv = {"scenario": k, "turns": []}
        for turn in range(4):
            body = {"messages": msgs, "tools": TOOLS, "reasoning_effort": "low", "max_tokens": 2048, "temperature": 0}
            if stream:
                st, chunks, _ = s.stream("/v1/chat/completions", body)
                if st != 200:
                    conv["turns"].append({"status": st, "error": chunks})
                    break
                errors = [c for _, c in chunks if "error" in c]
                fin = [c["choices"][0].get("finish_reason") for _, c in chunks if c.get("choices")]
                calls = [tc for _, c in chunks if c.get("choices") for tc in c["choices"][0].get("delta", {}).get("tool_calls", [])]
                content = "".join(c["choices"][0].get("delta", {}).get("content") or "" for _, c in chunks if c.get("choices"))
                reasoning = "".join(c["choices"][0].get("delta", {}).get("reasoning_content") or "" for _, c in chunks if c.get("choices"))
                finish = next((f for f in reversed(fin) if f), None)
                msg = {"role": "assistant", "content": content, "reasoning_content": reasoning}
                if errors:
                    conv["turns"].append({"status": 200, "error": errors})
                    break
            else:
                st, r = s.call("POST", "/v1/chat/completions", body)
                if st != 200:
                    conv["turns"].append({"status": st, "error": r})
                    break
                msg = r["choices"][0]["message"]
                finish, calls = r["choices"][0]["finish_reason"], msg.get("tool_calls") or []
            row = {"status": st, "finish": finish, "calls": []}
            ok_args = True
            for tc in calls:
                try:
                    args = json.loads(tc["function"]["arguments"])
                    ok_args &= isinstance(args, dict)
                except (ValueError, KeyError, TypeError):
                    args, ok_args = None, False
                row["calls"].append({"name": tc.get("function", {}).get("name"), "arguments": args})
            row["args_json"] = ok_args
            conv["turns"].append(row)
            if finish != "tool_calls" or not calls:
                break
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "reasoning_content": msg.get("reasoning_content") or "",
                         "tool_calls": [{"id": tc["id"], "type": "function", "function": tc["function"]} for tc in calls]})
            for tc, c in zip(calls, row["calls"]):
                fn = RESULTS.get(c["name"])
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": fn(c["arguments"] or {}) if fn else "unknown tool"})
        rows.append(conv)
    out["g7"] = rows


def cancel(s, long_path, ids_dir, out):
    ids = [int(x) for x in Path(long_path).read_text().split()]
    u = (s.host, s.port)
    body = json.dumps({"prompt": ids, "max_tokens": 16, "temperature": 0, "stream": True}).encode()
    sock = socket.create_connection(u, timeout=30)
    t0 = time.monotonic()
    sock.sendall(b"POST /v1/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
    head = sock.recv(4096)
    rid = None
    time.sleep(3.0)
    t_close = time.monotonic() - t0
    sock.shutdown(socket.SHUT_RDWR)
    sock.close()
    time.sleep(2.0)
    # The cancelled request: the newest receipt with that prompt length.
    rows = [r for r in s.receipts().values() if r["data"].get("prompt_tokens") == len(ids)]
    rc = max(rows, key=lambda r: r["elapsed_us"]) if rows else None
    g = {"prompt_tokens": len(ids), "close_s": t_close, "head": head[:12].decode("latin-1"), "receipt": rc and {"finish": rc["data"].get("finish"), "committed_end": rc["data"].get("committed_end"), "elapsed_us": rc["elapsed_us"], "request_id": rc["request_id"]}}
    st, r = s.call("POST", "/v1/completions", {"prompt": ids_of(ids_dir, "a1"), "max_tokens": 192, "temperature": 0, "ignore_eos": True, "speculative": False})
    after = s.receipt(r["id"]) if st == 200 else None
    g["after"] = {"status": st, "tokens": after and after["data"].get("tokens"), "prefill_ms": after and after["data"].get("prefill_ms")}
    g["ready"] = s.call("GET", "/ready")[0]
    out["g4"] = g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["A", "B"])
    ap.add_argument("--base", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--ids", required=True)
    ap.add_argument("--fixtures")
    ap.add_argument("--long")
    ap.add_argument("--block", type=int, default=8)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    s = Server(a.base, a.log)
    out = {"stage": a.stage}
    if a.stage == "A":
        fx = json.loads(Path(a.fixtures).read_text(encoding="utf-8"))["fixtures"]
        out["g1"] = {}
        for f in fx:
            st, r = s.call("POST", "/tokenize", f["body"])
            out["g1"][f["name"]] = r["tokens"] if st == 200 else {"status": st, "error": r}
        parity(s, a.ids, True, out)
        parity(s, a.ids, False, out)
        admission(s, a.ids, a.block, out)
        tools(s, out)
        timing(s, a.ids, True, out)
    else:
        cancel(s, a.long, a.ids, out)
        parity(s, a.ids, False, out)
        timing(s, a.ids, False, out)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("stage", a.stage, "done")


if __name__ == "__main__":
    main()
