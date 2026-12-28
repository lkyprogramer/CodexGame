"""Offline gates for the fourth Qwen4 window. Never print prompts or generation data."""
import hashlib
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "inputs"))
import check_experiment
import q4_round_coverage
import tb_preflight

ARMS = ("1.A", "2.B", "3.B", "4.A")
COUNT = 776
TASKS = 54


class Blocked(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise Blocked(reason)


def digest(path):
    return check_experiment.digest(path)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def write(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


def source_contract(source):
    lengths = []
    tasks = set()
    for row in tb_preflight.rows(source):
        body = row["body"]
        need(row["i"] == len(lengths) and row["path"] == "/v1/chat/completions"
             and body["stream"] is True and body["ignore_eos"] is True
             and body["max_tokens"] == row["out"] > 0, "wrong fixed workload")
        lengths.append(row["out"])
        tasks.add(row["task"])
    need((len(lengths), len(tasks), sum(lengths)) == (COUNT, TASKS, 541737), "wrong replay size")
    return lengths


def outcome(data):
    n = data["max_tokens"]
    ids, prompt = data["tokens"], data["prompt"]
    need(data["phase"] == "worker" and data["finish"] == "length" and type(n) is int
         and n > 0 and len(ids) == data["worker_enqueued_tokens"] == n, "bad finish or length")
    need(len(prompt) == data["prompt_tokens"] > 0 and isinstance(ids, list)
         and isinstance(prompt, list), "missing prompt or output")
    need(all(type(t) is int and 0 <= t < 248320 for t in ids), "invalid output ID")
    return (fingerprint(prompt), fingerprint(ids), n, data["mode"], data["finish"],
            data["reused_tokens"], data["committed_end"])


def inspect(path, count, *, ordered=True):
    boot, actual, _ = check_experiment.read_trace(path)
    need(actual == count, "incomplete request log")
    with path.open("rb") as f:
        modes = q4_round_coverage.summarize(f, count)
    need(not modes["excluded"], "error, cancellation or empty decode")
    rows = []
    spans = []
    with path.open("rb") as f:
        for row in map(json.loads, f):
            if row["event"] != "request_end":
                continue
            d = row["data"]
            rows.append(outcome(d))
            hits, members, _, _ = d["merged"]
            spans.append(dict(mode=d["mode"], prompt=len(d["prompt"]), reuse=d["reused_tokens"],
                              path=d["reuse"], marks=d["marks"],
                              prefill=d["prefill_ms"], hits=hits, multiple=members > hits))
    need(len(rows) == count, "missing worker end")
    if not ordered:
        need(len({r[0] for r in rows}) == count, "ambiguous concurrent prompt")
        rows.sort()
    return boot, rows, spans


def equal(expected, actual):
    need(len(expected) == len(actual), "request count changed")
    for i, (a, b) in enumerate(zip(expected, actual)):
        for field, x, y in zip(("prompt", "generated IDs", "length", "mode", "finish",
                                "reuse", "committed position"), a, b):
            need(x == y, f"request {i} changed {field}")


def compare_target(kind, rows, spans, reference):
    if reference is not None:
        equal(reference, rows)
    if kind in ("prefill", "parity"):
        expected = 16384 if kind == "prefill" else 12288
        need(spans[-1]["reuse"] == expected and spans[-1]["path"] == "mark",
             "wrong prefix checkpoint")
    if kind == "prefill":
        long = [x for x in spans if x["prompt"] == 204800]
        need(len(long) == 1 and long[0]["reuse"] == 0 and long[0]["prefill"] > 0, "200K was not cold")
        return dict(cold_200k_ms=long[0]["prefill"], cold_200k_marks=long[0]["marks"],
                    branch_cached=spans[-1]["reuse"])
    if kind in ("mix", "hybrid", "sampled"):
        want = {"mix": {"spec"}, "hybrid": {"spec", "spec-sampled"},
                "sampled": {"spec-sampled"}}[kind]
        need({x["mode"] for x in spans} == want, "wrong merge modes")
        for mode in want:
            need(any(x["mode"] == mode and x["multiple"] for x in spans), "no multi-member verify")
        return dict(member_rounds=sum(x["hits"] for x in spans))
    need(kind == "parity", "unknown target")
    return dict(requests=len(rows))


def audit_replay(root, source):
    lengths = source_contract(source)
    seen, boots = set(), set()
    reference = None
    for block in ARMS:
        _, boot, _, _ = check_experiment.read_logs(root, block + ".", COUNT, seen)
        need(boot not in boots, "reused replay boot")
        boots.add(boot)
        trace_boot, rows, _ = inspect(root / (block + ".requests.jsonl"), COUNT)
        need(boot == trace_boot and [r[2] for r in rows] == lengths, "wrong trace lengths or boot")
        if reference is not None:
            equal(reference, rows)
        reference = rows
    r = tb_preflight.replay(source, root)
    need(r["requests"] == COUNT and r["tasks"] == TASKS, "partial ABBA")
    r["total_requests"] = COUNT * len(ARMS)
    r["token_and_state_fields_equal"] = True
    need(not any(r["cache_missing"]) and not any(r["cache_changed_vs_first"]), "cache mismatch")
    if r["status"] == "PASS":
        r["slowdown"] = r["b_over_a"] > 1.01
    return r


def paired(a1, b1, b2, a2):
    need(all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0
             for x in (a1, b1, b2, a2)), "invalid measurement")
    stable = .99 <= a2 / a1 <= 1.01 and .99 <= b2 / b1 <= 1.01
    r = dict(a2_a1=a2/a1, b2_b1=b2/b1, stable=stable)
    if stable:
        r["b_over_a"] = (b1+b2)/(a1+a2)
    return r
