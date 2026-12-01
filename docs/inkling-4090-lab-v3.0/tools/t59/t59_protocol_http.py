#!/usr/bin/env python3
"""Supplemental live T59 checks against an already running candidate HTTP server.

Run once for draft and once for plain. Historical 12-cell logs have a separate
verdict. Start the candidate with ASTRAL_PREFILL_LOG=1 and keep stderr in
a fresh, readable log. Keep unrelated traffic off the candidate.
"""
import argparse
import http.client
import json
import re
import socket
import struct
import sys
import time
import urllib.parse
from contextlib import closing
from pathlib import Path

CHAT = "/v1/chat/completions"
COMPLETIONS = "/v1/completions"
TOKENIZE = "/tokenize"
SHORT = {
    "prompt": "Count upward starting from one.",
    "temperature": 0,
    "max_tokens": 3,
    "ignore_eos": True,
}


class Failure(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Failure(message)


class Client:
    def __init__(self, url, timeout):
        endpoint = urllib.parse.urlsplit(url)
        if endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1" or endpoint.port is None:
            raise ValueError("expected http://127.0.0.1:PORT")
        self.address = (endpoint.hostname, endpoint.port)
        self.timeout = timeout

    def request(self, path, body, half_close=False):
        payload = json.dumps(body).encode()
        headers = (
            f"POST {path} HTTP/1.1\r\nHost: {self.address[0]}:{self.address[1]}\r\n"
            f"Content-Length: {len(payload)}\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n"
        ).encode()
        stream = socket.create_connection(self.address, self.timeout)
        try:
            stream.sendall(headers + payload)
            if half_close:
                stream.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(stream)
            response.begin()
        except BaseException:
            stream.close()
            raise
        return stream, response

    def json(self, path, body, half_close=False):
        stream, response = self.request(path, body, half_close)
        with stream, closing(response):
            require(response.status == 200, f"{path} returned HTTP {response.status}")
            return json.load(response)


def nested_tool_keys(client):
    # This is the checkpoint template's literal output for this conversation.
    # The token IDs on both sides are supplied by the running model tokenizer.
    args = '{"z_outer":1,"a_nested":{"z_first":2,"a_second":3}}'
    messages = [
        {"role": "user", "content": "Read the saved values."},
        {"role": "assistant", "tool_calls": [
            {"id": "call_observed", "function": {"name": "read_values", "arguments": args}},
        ]},
    ]
    expected = (
        "<|message_system|><|content_text|>Thinking effort level: 0<|end_message|>"
        "<|message_user|><|content_text|>Read the saved values.<|end_message|>"
        '<|message_model|>read_values<|content_invoke_tool_json|>{"name":"read_values",'
        '"args":{"a_nested":{"z_first":2,"a_second":3},"z_outer":1}}<|end_message|>'
        "<|content_model_end_sampling|>"
    )
    wrong = expected.replace('"z_first":2,"a_second":3', '"a_second":3,"z_first":2')
    expected_tokens = client.json(TOKENIZE, {"prompt": expected})["tokens"]
    wrong_tokens = client.json(TOKENIZE, {"prompt": wrong})["tokens"]
    actual_tokens = client.json(TOKENIZE, {"messages": messages, "reasoning_effort": "none"})["tokens"]
    require(expected_tokens and expected_tokens != wrong_tokens, "nested key order negative control has no distinct tokens")
    require(actual_tokens == expected_tokens, "assistant tool arguments changed nested key order or failed top-level sorting")
    return f"exact token match ({len(actual_tokens)} tokens); wrong-order control differs"


def thinking_budget(client):
    prompt = {"messages": [{"role": "user", "content": "Explain why 17 is prime."}]}
    common = {**prompt, "temperature": 0, "ignore_eos": True, "max_tokens": 7}
    token_counts = {}
    for effort in ("none", "high"):
        options = {**prompt, "reasoning_effort": effort}
        tokenized = client.json(TOKENIZE, options)
        token_counts[effort] = tokenized["tokens"]
        for override, needed in ((None, 7), (4, 4)):
            request = {**common, "reasoning_effort": effort, "max_completion_tokens": override}
            response = client.json(CHAT, request)
            usage = response["usage"]
            require(
                response["choices"][0]["finish_reason"] == "length"
                and usage["completion_tokens"] == needed
                and usage["prompt_tokens"] == len(tokenized["tokens"])
                and usage["total_tokens"] == len(tokenized["tokens"]) + needed,
                f"effort={effort} max_completion_tokens={override}, invalid finish or usage: {usage}",
            )
    require(token_counts["none"] != token_counts["high"], "thinking settings rendered identical prompts")
    return "7 fallback and 4 override tokens for both thinking settings"


def half_close(client):
    # The older server checks the connection every 250 ms. A short
    # completion can finish before the broken read-EOF check runs.
    body = {**SHORT, "max_tokens": 256}
    start = time.monotonic()
    control = client.json(COMPLETIONS, body)
    elapsed = time.monotonic() - start
    require(elapsed > 0.25, f"half-close control finishes before the old 250 ms connection check: {elapsed:.3f}s")
    attempt = client.json(COMPLETIONS, body, half_close=True)
    require(
        attempt["choices"][0]["text"] == control["choices"][0]["text"]
        and attempt["choices"][0]["finish_reason"] == "length"
        and attempt["usage"] == control["usage"]
        and attempt["usage"]["completion_tokens"] == body["max_tokens"],
        "write-half-closed client did not receive the independent control response",
    )
    return f"256-token completion returned after shutdown(SHUT_WR); control {elapsed:.3f}s"


def first_event(response):
    while True:
        line = response.readline()
        require(bool(line), "SSE closed before its first event")
        if line.startswith(b"data:"):
            event = json.loads(line[5:])
            require("error" not in event and bool(event.get("choices")), "SSE failed before its first completion")
            return


def prefill_events(log, offset, total):
    with log.open() as reader:
        reader.seek(offset)
        for line in reader:
            match = re.fullmatch(r"prefill_block mode=(plain|spec) phase=(target|draft|cancel) "
                                 r"pos=(\d+) rows=(\d+) total=(\d+)\n", line)
            if match and int(match[5]) == total:
                yield match[1], match[2], int(match[3]), int(match[4])


def rst_prefill(client, log, mode):
    control_started = time.monotonic()
    control = client.json(COMPLETIONS, SHORT)
    short_time = time.monotonic() - control_started
    tokenizer = client.json(TOKENIZE, {"prompt": "The blue and green lighthouses guide boats safely."})
    prompt = tokenizer["tokens"]
    wanted = tokenizer["max_model_len"] * 9 // 10
    require(bool(prompt) and wanted >= 8000, "use a context capacity of at least 9K for the long-prefill check")
    body = {
        **SHORT,
        "prompt": (prompt * ((wanted + len(prompt) - 1) // len(prompt)))[:wanted],
        "max_tokens": 1,
        "stream": True,
    }
    start = time.monotonic()
    stream, response = client.request(COMPLETIONS, body)
    with stream, closing(response):
        require(response.status == 200, f"long control returned HTTP {response.status}")
        first_event(response)
        long_time = time.monotonic() - start
        require(b"data: [DONE]" in response.read(), "long control lacked SSE [DONE]")
    # stderr is written before each block. Save a byte offset after the
    # control so the long request's repeated token count cannot match it.
    offset = log.stat().st_size
    stream, response = client.request(COMPLETIONS, body)
    with stream, closing(response):
        require(response.status == 200, f"cancel target returned HTTP {response.status}")
        deadline = time.monotonic() + min(client.timeout, max(2.0, long_time * 2))
        while time.monotonic() < deadline:
            events = list(prefill_events(log, offset, wanted))
            if events:
                observed, first, pos, rows = events[0]
                require((observed, first, pos) == (mode, "target", 0) and 0 < rows < wanted,
                        f"expected a multi-block {mode} prefill start, saw {events}")
                break
            time.sleep(0.01)
        else:
            raise Failure("candidate did not report a target prefill block")
        # The server has accepted the HTTP request and entered actual prefill.
        stream.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    follow_started = time.monotonic()
    followup = client.json(COMPLETIONS, SHORT)
    follow_time = time.monotonic() - follow_started
    require(
        followup["choices"] == control["choices"] and followup["usage"] == control["usage"],
        "completion after an RST differed from the independent short control",
    )
    events = list(prefill_events(log, offset, wanted))
    cancels = [event for event in events if event[1] == "cancel"]
    require(len(cancels) == 1 and cancels[0] == events[-1],
            f"expected one terminal cancel and no further prefill after it, saw {events}")
    observed, _, pos, rows = cancels[0]
    require(observed == mode and 0 <= pos < wanted and 0 < rows <= wanted - pos,
            f"cancel did not stop pending {mode} prefill, saw {cancels[0]}")
    return (f"canceled {mode} prefill at {pos}/{wanted} before a pending {rows}-token block/stage; "
            f"uncanceled TTFT {long_time:.3f}s, short control {short_time:.3f}s, post-RST short {follow_time:.3f}s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--prefill-log", required=True, type=Path)
    parser.add_argument("--mode", required=True, choices=("plain", "spec"))
    args = parser.parse_args()
    if not 0 < args.timeout < float("inf"):
        parser.error("timeout must be positive and finite")
    try:
        client = Client(args.url, args.timeout)
    except ValueError as error:
        parser.error(str(error))
    failures = 0
    for check in (nested_tool_keys, thinking_budget, half_close, rst_prefill):
        try:
            result = check(client, args.prefill_log, args.mode) if check is rst_prefill else check(client)
        except (Failure, OSError, ValueError, TypeError, KeyError, IndexError, http.client.HTTPException) as error:
            failures += 1
            print(f"FAIL {check.__name__}: {error}")
        else:
            print(f"PASS {check.__name__}: {result}")
    print(f"T59_PROTOCOL {'FAIL' if failures else 'PASS'} ({failures} failures)")
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
