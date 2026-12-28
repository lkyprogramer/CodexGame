"""Private workload run only by the bounded child of lab_window.py."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import json
import math
from pathlib import Path
import random
import re
import subprocess
import sys
import threading
import time

from gates import ARMS, COUNT, compare_target, digest, equal, inspect, need, paired, source_contract, write
from plan import (BINS, FIXED, FULL_MIN, MERGE, NAME, PF, PORT, RUN, SOURCE, TOOLS,
                  command, environment)

PYTHON = [sys.executable, "-IB"]
now = time.monotonic


def request(port, path, body=None, timeout=3):
    conn = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET" if body is None else "POST", path,
                     None if body is None else json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def healthy(port):
    try:
        if request(port, "/ready") != (200, b"ready") or request(port, "/health") != (200, b"ok"):
            return False
        status, data = request(port, "/v1/models")
        return status == 200 and any(m["id"] == NAME and m["max_model_len"] == 206848
                                     for m in json.loads(data)["data"])
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return False


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


@contextmanager
def server(root, label, binary, flag, plan, idle):
    idle()
    trace = root / (label + ".requests.jsonl")
    log = root / (label + ".server.log")
    need(not trace.exists(), "stale trace")
    print("boot", root.name, label, binary, flag or "off", flush=True)
    with log.open("xb") as out:
        proc = subprocess.Popen(command(binary), stdout=out, stderr=subprocess.STDOUT,
                                env=environment(trace, flag))
        try:
            deadline = now() + 210
            while not healthy(PORT):
                need(proc.poll() is None and now() < deadline, "server did not become ready")
                time.sleep(1)
            need(Path(f"/proc/{proc.pid}/exe").samefile(BINS[binary]), "unexpected server process")
            expected = plan["settings"][flag or binary]["startup"]
            lines = [s for s in log.read_text().splitlines() if s.startswith("astral: preset ")]
            need(lines == ["astral: " + expected], "runtime settings differ from preview")
            yield trace
            need(proc.poll() is None and healthy(PORT), "worker unhealthy after requests")
        finally:
            stop(proc)


def kernel(binary, idle):
    idle()
    log = RUN / (binary + ".selftest.log")
    with log.open("xb") as f:
        subprocess.run([BINS[binary], "selftest"], stdout=f, stderr=subprocess.STDOUT, timeout=240,
                       env=environment(RUN / "unused.jsonl"), check=True)
    text = log.read_text()
    results = re.findall(r"^(\d+) / (\d+) cases passed$", text, re.MULTILINE)
    need(len(results) == 1 and results[0][0] == results[0][1] and int(results[0][0]) > 0
         and "FAIL" not in text, "incomplete kernel selftest")
    return int(results[0][0])


def prompt(seed, n):
    rng = random.Random(seed)
    return [200 + seed] + [rng.randrange(1000, 50000) for _ in range(n - 1)]


def complete(ids, n=48, sample=False, barrier=None):
    body = dict(model=NAME, prompt=ids, max_tokens=n, temperature=0, ignore_eos=True,
                stream=False, seed=519021 + ids[0])
    if sample:
        # In concurrent arms keep the sampled code path with a single possible token.
        # The serial control exercises ordinary fixed-seed sampling with top_k=20.
        body.update(temperature=.7, top_p=.95, top_k=1 if barrier else 20)
    if barrier:
        barrier.wait(timeout=10)
    status, raw = request(PORT, "/v1/completions", body, timeout=360)
    need(status == 200, "HTTP completion failed")
    data = json.loads(raw)
    need(data["choices"][0]["finish_reason"] == "length" and
         data["usage"]["completion_tokens"] == n and data["usage"]["prompt_tokens"] == len(ids),
         "HTTP length mismatch")
    return data["usage"]["prompt_tokens_details"]["cached_tokens"]


def parity():
    complete(prompt(1, 256))
    complete(prompt(2, 513), sample=True)
    origin = prompt(3, 16385)
    complete(origin)
    need(complete(origin[:12289] + prompt(4, 65)) == 12288, "wrong HTTP parity reuse")


def prefill():
    for i in range(4):
        # At 8192..8195 the 4096 boundary would be a retained end mark.
        complete(prompt(8 + i, 8448 + i))
    complete(prompt(12, 32769))
    long = prompt(13, 204800)
    need(complete(long, 64) == 0, "HTTP long prompt was not cold")
    need(complete(long[:16387] + prompt(14, 129), 64) == 16384, "wrong HTTP long branch reuse")


def mix(root, label):
    path = root / (label + ".mix.log")
    with path.open("xb") as f:
        subprocess.run(PYTHON + [TOOLS / "http_probes.py", "mix"], check=True,
                       stdout=f, stderr=subprocess.STDOUT, timeout=180)
    lines = path.read_text().splitlines()
    need(len(lines) == 5 and lines[-1] == "MIX_OK", "incomplete mix")
    trials = [json.loads(line) for line in lines[:4]]
    need([t["trial"] for t in trials] == list(range(4)), "incomplete trials")
    roles = [r for t in trials for r in t["roles"]]
    gaps = sorted(g for role in roles for g in role["gaps"])
    need(len(roles) == 16 and gaps, "missing stream timings")
    per_role = {}
    for index, name in enumerate(("interactive", "background", "large", "late_interactive")):
        group = [t["roles"][index] for t in trials]
        values = sorted(g for r in group for g in r["gaps"])
        per_role[name] = dict(max_ttft_ms=max(r["ttft_ms"] for r in group),
                              max_finish_ms=max(r["finish_ms"] for r in group),
                              max_gap_ms=max(values), p95_gap_ms=values[math.ceil(.95 * len(values)) - 1])
    for i, samples in enumerate(((False, True), (True, True))):
        barrier = threading.Barrier(2)
        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(complete, prompt(20 + 2*i + j, 512), 416, sampled, barrier)
                       for j, sampled in enumerate(samples)]
            for future in futures:
                future.result()
    return dict(elapsed_s=sum(t["elapsed_s"] for t in trials), per_role=per_role,
                max_ttft_ms=max(r["ttft_ms"] for r in roles), max_gap_ms=max(gaps),
                p95_gap_ms=gaps[math.ceil(.95 * len(gaps)) - 1])


def trace_rows(path, count, boots, ordered=True):
    boot, rows, spans = inspect(path, count, ordered=ordered)
    need(boot not in boots, "same server used twice")
    boots.add(boot)
    return rows, spans


def compare_mix(rows, spans, ref):
    # Completion order is free within each concurrent group. The groups run serially.
    need(len({r[0] for r in rows}) == 21, "duplicate mix prompt")
    result = {}
    for kind, start, end in (("mix", 0, 17), ("hybrid", 17, 19), ("sampled", 19, 21)):
        expected = None if ref is None else sorted(ref[start:end])
        result[kind] = compare_target(kind, sorted(rows[start:end]), spans[start:end], expected)
    return result


def targeted(plan, idle, boots):
    report = {"kernel": {b: kernel(b, idle) for b in ("control", "trials")}}
    need(len(set(report["kernel"].values())) == 1, "kernel suite changed")
    root = RUN / "parity"
    root.mkdir()
    ref = None
    for binary in BINS:
        with server(root, binary, binary, None, plan, idle) as path:
            parity()
        rows, spans = trace_rows(path, 4, boots)
        need([r[3] for r in rows] == ["spec", "spec-sampled", "spec", "spec"],
             "missing sampled control")
        compare_target("parity", rows, spans, ref)
        ref = rows
    report["parity"] = {"binaries": list(BINS), "requests_each": 4}
    for name, flag, metric in (("prefill", PF, "cold_200k_ms"), ("merge", MERGE, "elapsed_s")):
        root = RUN / name
        root.mkdir()
        ref, records = None, []
        for block in ARMS:
            with server(root, block, "trials", flag if block.endswith("B") else None, plan, idle) as path:
                if name == "prefill":
                    prefill()
                else:
                    timings = mix(root, block)
            if name == "prefill":
                rows, spans = trace_rows(path, 7, boots)
                need(all(r[3] == "spec" for r in rows), "unexpected prefill mode")
                records.append(compare_target(name, rows, spans, ref))
            else:
                rows, spans = trace_rows(path, 21, boots)
                records.append({**timings, **compare_mix(rows, spans, ref)})
            ref = rows
        timing = paired(*(r[metric] for r in records))
        report[name] = dict(blocks=records, timing=timing)
        write(root / "summary.json", report[name])
        need(not timing["stable"] or timing["b_over_a"] <= 1.01, "repeatable targeted slowdown")
    write(RUN / "target.json", report)
    print("target correctness and coverage passed", flush=True)


def run_client(args, log, out, lengths):
    # The frozen client flushes one row per request but returns zero even on HTTP failures.
    proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
    deadline = now() + 2200
    count = offset = 0
    try:
        while True:
            done = proc.poll() is not None
            if out.exists():
                with out.open("rb") as f:
                    f.seek(offset)
                    for line in f:
                        if not line.endswith(b"\n"):
                            break
                        r = json.loads(line)
                        need(count < len(lengths) and r["status"] == 200 and r["i"] == count
                             and r["out"] == r["want"] == lengths[count], "failed replay response")
                        offset += len(line)
                        count += 1
            if done:
                need(proc.returncode == 0 and count == len(lengths) and out.stat().st_size == offset,
                     "incomplete replay client")
                return
            need(now() < deadline, "replay block timed out")
            time.sleep(.5)
    finally:
        stop(proc)


def replay(plan, idle, boots):
    root = RUN / "replay"
    root.mkdir()
    lengths = source_contract(SOURCE)
    ref = None
    for block in ARMS:
        need(digest(SOURCE) == FIXED[SOURCE], "replay set changed")
        out = root / (block + ".jsonl")
        with server(root, block, "trials", PF if block.endswith("B") else None, plan, idle) as path:
            with (root / (block + ".client.log")).open("xb") as log:
                run_client(PYTHON + [TOOLS / "tb_replay.py", "run", SOURCE, str(PORT), out],
                           log, out, lengths)
        rows, _ = trace_rows(path, COUNT, boots)
        need([r[2] for r in rows] == lengths, "wrong replay token count")
        if ref is not None:
            equal(ref, rows)
        ref = rows
        with out.open() as stream:
            responses = list(map(json.loads, stream))
        need(len(responses) == COUNT and all(r["status"] == 200 and r["i"] == i
             and r["out"] == r["want"] == lengths[i] and r["cached"] == rows[i][5]
             for i, r in enumerate(responses)), "replay response mismatch")
        print("complete", block, COUNT, flush=True)


def run(plan, idle, deadline):
    boots = set()
    targeted(plan, idle, boots)
    need(deadline - now() >= FULL_MIN, "too little time for complete replay")
    replay(plan, idle, boots)
    need(len(boots) == 15, "missing fresh starts")
