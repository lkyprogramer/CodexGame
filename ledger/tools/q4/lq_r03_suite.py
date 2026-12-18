#!/usr/bin/env python3
"""LQ-R03 capability baseline on serve-qwen4: agentic_state_planner (n=80) and humanevalfix_think (n=164).

usage:
  lq_r03_suite.py run <url> <arm> <out.jsonl> --hefix <humanevalpack python jsonl> [--suites a,b] [--reps 1] [--effort xhigh] [--limit n]
  lq_r03_suite.py stats <dir> [--base stock]
  lq_r03_suite.py items [--hefix <jsonl>]   sha256 of the item prompts

The suites, prompts, graders and the think-budget rule are the author's (jasontitus/loopedqwen 24e130a4,
scripts/vllm_eval_v4_six_arm.py, scripts/vllm_eval_grid.py, scripts/eval_public_coding.py), ported verbatim where marked:
  temperature 0.6, top_p 0.95, top_k 20, max_tokens 20480, seed = 42 + rep * 10000 + i; with a 28,672 think budget the
  effective budget is min(28672, max(2048, 20480 - 4096)) = 16384: a rollout still thinking there gets Qwen's early-stop text
  and </think>, then completes in the remaining room. A rollout counts only if it ended on a stop and the grader accepts it.
Differences: the first part goes to /v1/chat/completions (its reply split into reasoning_content and content; the text of
/v1/completions drops the </think> token); a continuation goes to /v1/completions with the prompt ids /tokenize rendered from
the chat messages plus the re-tokenized reasoning (the server returns text, not ids). The think-token count is the token count
of the reasoning text (by /tokenize) plus </think>. reasoning_effort comes from --effort.

One change in the ported code: build_stateful_agent_bench drew stale_tx from list(needs_mig), the iteration order of a set of
strings, which follows Python's per-process hash seed, so the author's 80 items are not reproducible; it is sorted(needs_mig)
here (marked), which fixes the items (sha256 of their prompts printed by `items`).

Ported code: Copyright (c) 2026 Jason Titus, MIT License (see the repository's LICENSE); the notice applies to the marked parts.
"""
import json
import math
import os
import re
import random
import subprocess
import sys
import time
import urllib.request
from typing import Dict, List, Optional

# ---- ported verbatim (MIT, Jason Titus): scripts/eval_public_coding.py ----
CODE_BLOCK_RE = re.compile(r"```(?:python)?\s*\n(.*?)```", re.DOTALL)


def extract_code(text: str, thinking: bool) -> Optional[str]:
    if "</think>" in text:
        _, _, body = text.rpartition("</think>")
    elif thinking or "<think>" in text:
        return None
    else:
        body = text
    blocks = CODE_BLOCK_RE.findall(body)
    if blocks:
        return blocks[-1].strip()
    stripped = body.strip()
    return stripped if ("def " in stripped or "class Solution" in stripped or "import " in stripped or "input(" in stripped) else None



# ---- ported verbatim (MIT, Jason Titus): scripts/vllm_eval_v4_six_arm.py ----
def build_stateful_agent_bench(n: int = 80, seed: int = 2026) -> List[dict]:
    """Deterministic multi-step stateful agentic tool-planning benchmark.

    Each task gives the agent a microservice deployment / repository / database environment
    with 5-7 services, dependency edges, dirty git worktrees, held locks, failing migrations,
    and quota constraints, plus a strict JSON tool schema (`acquire_lock`, `release_lock`,
    `stash_changes`, `run_migration`, `restart_service`, `verify_health`, `rollback_tx`).
    Graded by simulating the exact sequence of emitted tool calls and verifying all target
    services reach `healthy_v2` with zero deadlocks, zero violated dependencies, and all locks
    cleanly released at termination.
    """
    rng = random.Random(seed)
    svc_pool = ["auth", "billing", "catalog", "gateway", "indexer", "ledger", "notifier", "search", "worker"]
    items: List[dict] = []

    for idx in range(n):
        k = rng.choice([4, 5, 6])
        svcs = rng.sample(svc_pool, k)
        # DAG: svcs[j] can depend on a subset of svcs[:j]
        deps: Dict[str, List[str]] = {s: [] for s in svcs}
        for j in range(1, k):
            n_dep = rng.randint(1, min(2, j))
            deps[svcs[j]] = sorted(rng.sample(svcs[:j], n_dep))

        pre_locked = set(rng.sample(svcs, rng.randint(1, 2)))
        dirty_cfg = set(rng.sample(svcs, rng.randint(1, 2)))
        needs_mig = set(rng.sample(svcs, rng.randint(2, min(3, k))))
        stale_tx = set(rng.sample(sorted(needs_mig), 1))  # LQ-R03: was list(needs_mig), hash-seed dependent
        max_concurrent_locks = 1 if (idx % 2 == 0) else 2

        env_spec = {
            "services": svcs,
            "dependencies_must_be_upgraded_first": deps,
            "initially_locked_by_stale_runner": sorted(pre_locked),
            "dirty_local_config": sorted(dirty_cfg),
            "requires_db_migration_before_restart": sorted(needs_mig),
            "has_aborted_db_transaction": sorted(stale_tx),
            "max_simultaneous_locks": max_concurrent_locks,
        }

        prompt = (
            "You are an autonomous infrastructure agent upgrading a cluster of services to `v2`.\n"
            "Read the environment state and execution rules carefully, then output ONLY a JSON array of tool calls "
            "inside a ```json ... ``` block. Each element must be `{\"tool\": \"<name>\", \"service\": \"<svc>\"}`.\n\n"
            "### Tool Execution Rules (ALL strictly enforced by simulator)\n"
            f"1. **Lock capacity:** At most **{max_concurrent_locks}** lock(s) may be held across the cluster at any moment "
            "(including `initially_locked_by_stale_runner`!). Calling `release_lock(s)` releases a stale or held lock; "
            "calling `acquire_lock(s)` acquires a lock on `s`.\n"
            "2. **Mutating tools require holding `s`'s lock:** `stash_changes(s)`, `rollback_tx(s)`, `run_migration(s)`, "
            "and `restart_service(s)` FAIL immediately unless `s` is currently locked.\n"
            "3. **Clean config precondition:** If `s` is in `dirty_local_config`, you MUST call `stash_changes(s)` before "
            "`run_migration(s)` or `restart_service(s)`.\n"
            "4. **Transaction precondition:** If `s` is in `has_aborted_db_transaction`, you MUST call `rollback_tx(s)` "
            "before `run_migration(s)`.\n"
            "5. **Migration precondition:** If `s` is in `requires_db_migration_before_restart`, you MUST call "
            "`run_migration(s)` before `restart_service(s)`.\n"
            "6. **Topological dependency order:** Before calling `restart_service(s)`, EVERY dependency `d` in "
            "`dependencies_must_be_upgraded_first[s]` MUST already be restarted AND verified via `verify_health(d)`!\n"
            "7. **Health & Lock cleanup:** Every service in `services` must be restarted (`restart_service(s)`), "
            "verified (`verify_health(s)` — which may be called with or without holding `s`'s lock, after `restart_service(s)`), "
            "and **0 locks** may remain held at the end of the plan.\n\n"
            f"### Cluster State\n```json\n{json.dumps(env_spec, indent=2)}\n```"
        )
        items.append({"id": f"agentic_state_{idx}", "spec": env_spec, "prompt": prompt})
    return items



def grade_stateful_agent(item: dict, raw_text: str, thinking: bool) -> bool:
    if thinking and "</think>" not in raw_text:
        return False
    body = raw_text.rpartition("</think>")[2] if "</think>" in raw_text else raw_text
    m = re.findall(r"```(?:json)?\s*(\[.*?\])\s*```", body, flags=re.S)
    cand_str = m[-1] if m else body.strip()
    if not m:
        b0, b1 = cand_str.find("["), cand_str.rfind("]")
        if b0 >= 0 and b1 > b0:
            cand_str = cand_str[b0 : b1 + 1]
    try:
        calls = json.loads(cand_str)
    except Exception:
        return False
    if not isinstance(calls, list) or not (1 <= len(calls) <= 80):
        return False

    sp = item["spec"]
    svcs = set(sp["services"])
    deps = {k: set(v) for k, v in sp["dependencies_must_be_upgraded_first"].items()}
    locked = set(sp["initially_locked_by_stale_runner"])
    dirty = set(sp["dirty_local_config"])
    needs_mig = set(sp["requires_db_migration_before_restart"])
    aborted_tx = set(sp["has_aborted_db_transaction"])
    max_locks = int(sp["max_simultaneous_locks"])

    restarted: set[str] = set()
    verified: set[str] = set()

    for step in calls:
        if not isinstance(step, dict):
            return False
        tool = str(step.get("tool", "")).strip()
        svc = str(step.get("service", "")).strip()
        if svc not in svcs:
            return False
        if tool == "release_lock":
            if svc not in locked:
                return False
            locked.remove(svc)
        elif tool == "acquire_lock":
            if svc in locked or len(locked) >= max_locks:
                return False
            locked.add(svc)
        elif tool == "stash_changes":
            if svc not in locked:
                return False
            dirty.discard(svc)
        elif tool == "rollback_tx":
            if svc not in locked:
                return False
            aborted_tx.discard(svc)
        elif tool == "run_migration":
            if svc not in locked or svc in dirty or svc in aborted_tx:
                return False
            needs_mig.discard(svc)
        elif tool == "restart_service":
            if svc not in locked or svc in dirty or svc in aborted_tx or svc in needs_mig:
                return False
            if not deps[svc].issubset(verified):
                return False
            restarted.add(svc)
        elif tool == "verify_health":
            if svc not in restarted:
                return False
            verified.add(svc)
        else:
            return False

    return (verified == svcs) and (len(locked) == 0)



# ---- ported verbatim (MIT, Jason Titus): scripts/vllm_eval_grid.py ----
def build_humanevalfix_prompt(item: dict) -> str:
    buggy_full = (item.get("declaration") or "") + (item.get("buggy_solution") or "")
    doc = (item.get("docstring") or "").strip()
    spec = f"Specification:\n{doc}\n\n" if doc else ""
    return (
        "The following Python function contains a bug. Identify the root cause and fix it "
        "while preserving the exact function signature. Return only a single ```python code block "
        "containing the complete corrected function (including imports).\n\n"
        f"{spec}```python\n{buggy_full.rstrip()}\n```"
    )



def grade_humanevalfix(item: dict, code: Optional[str], timeout_s: float = 8.0) -> bool:
    if not code:
        return False
    ep = item["entry_point"]
    setup = (item.get("import") or "") + "\n" + (item.get("test_setup") or "")
    if f"def {ep}" in code:
        full_src = (
            "from typing import *\nimport math, re, collections, heapq, bisect, itertools, functools\n"
            + setup + "\n" + code + "\n\n" + item["test"] + "\n"
        )
    else:
        full_src = setup + "\n" + item["declaration"] + code + "\n\n" + item["test"] + "\n"
    try:
        proc = subprocess.run([sys.executable, "-I", "-c", full_src], capture_output=True, text=True, timeout=timeout_s)
        return proc.returncode == 0
    except Exception:
        return False


# ---- end of ported code ----

EARLY_STOP = "\n\nConsidering the limited time by the user, I have to give the solution based on the thinking directly now."
THINK_END = "</think>"
MAX_TOKENS, BUDGET = 20480, 16384
SAMPLING = {"temperature": 0.6, "top_p": 0.95, "top_k": 20}


def post(url, path, body, timeout=7200):
    req = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def ntok(url, text):
    return post(url, "/tokenize", {"prompt": text})["count"] if text else 0


def load_suites(hefix_path, names):
    out = {}
    if "agentic_state_planner" in names:
        out["agentic_state_planner"] = [(it["id"], it, it["prompt"]) for it in build_stateful_agent_bench()]
    if "humanevalfix_think" in names:
        items = [json.loads(l) for l in open(hefix_path)]
        if len(items) != 164:
            sys.exit("humanevalfix: %d items, want 164" % len(items))
        out["humanevalfix_think"] = [(it["task_id"], it, build_humanevalfix_prompt(it)) for it in items]
    return out


def grade(sname, item, full):
    if sname == "agentic_state_planner":
        return grade_stateful_agent(item, full, thinking=True)
    return grade_humanevalfix(item, extract_code(full, thinking=True))


def rollout(url, prompt, effort, seed):
    msgs = [{"role": "user", "content": prompt}]
    ids = post(url, "/tokenize", {"messages": msgs, "reasoning_effort": effort})["tokens"]
    end_ids = post(url, "/tokenize", {"prompt": THINK_END})["tokens"]
    t0 = time.time()
    # The chat endpoint parses the reply into reasoning and content (/v1/completions drops the </think> token from its text).
    r1 = post(url, "/v1/chat/completions", dict(SAMPLING, messages=msgs, reasoning_effort=effort, max_tokens=BUDGET, seed=seed))
    c1 = r1["choices"][0]
    reason, content = c1["message"].get("reasoning_content") or "", c1["message"].get("content") or ""
    fin, ctoks, forced = c1["finish_reason"], r1["usage"]["completion_tokens"], False
    if fin == "length" and not content:
        # Still thinking at the budget: the early-stop text and </think>, then the answer in the room left.
        forced = True
        reason = reason + EARLY_STOP
        cont = ids + post(url, "/tokenize", {"prompt": reason})["tokens"] + end_ids
        r2 = post(url, "/v1/completions", dict(SAMPLING, prompt=cont, max_tokens=MAX_TOKENS - ctoks, seed=seed + 777777))
        c2 = r2["choices"][0]
        content, fin, ctoks = c2["text"], c2["finish_reason"], ctoks + r2["usage"]["completion_tokens"]
    elif fin == "length" and ctoks < MAX_TOKENS:
        # The answer ran past the first request's cap: carried on to max_tokens.
        cont = ids + post(url, "/tokenize", {"prompt": reason})["tokens"] + end_ids + post(url, "/tokenize", {"prompt": content})["tokens"]
        r2 = post(url, "/v1/completions", dict(SAMPLING, prompt=cont, max_tokens=MAX_TOKENS - ctoks, seed=seed + 777777))
        c2 = r2["choices"][0]
        content, fin, ctoks = content + c2["text"], c2["finish_reason"], ctoks + r2["usage"]["completion_tokens"]
    full = "<think>\n" + reason + THINK_END + content
    return {"prompt_tokens": len(ids), "completion_tokens": ctoks, "think_tokens": ntok(url, reason) + 1, "forced": forced, "finish": fin,
            "wall_ms": round((time.time() - t0) * 1e3, 1), "text": full}


def cmd_run(a):
    url, arm, out = a[0], a[1], a[2]
    opt = dict(zip(a[3::2], a[4::2]))
    names = opt.get("--suites", "agentic_state_planner,humanevalfix_think").split(",")
    reps, effort, limit = int(opt.get("--reps", "1")), opt.get("--effort", "xhigh"), int(opt.get("--limit", "0"))
    suites = load_suites(opt.get("--hefix", ""), names)
    done = set()
    if os.path.exists(out):
        for l in open(out):
            r = json.loads(l)
            done.add((r["suite"], r["id"], r["rep"]))
    with open(out, "a") as f:
        for sname in names:
            items = suites[sname][:limit] if limit else suites[sname]
            for rep in range(reps):
                for i, (iid, item, prompt) in enumerate(items):
                    if (sname, iid, rep) in done:
                        continue
                    seed = 42 + rep * 10000 + i
                    r = rollout(url, prompt, effort, seed)
                    ok = r["finish"] == "stop" and bool(grade(sname, item, r["text"]))
                    rec = dict(suite=sname, id=iid, i=i, rep=rep, seed=seed, arm=arm, effort=effort, ok=ok, **r)
                    f.write(json.dumps(rec) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                    print("%s %s %s rep %d ok %s think %d tokens %d %s %.0f ms" % (arm, sname, iid, rep, ok, r["think_tokens"], r["completion_tokens"], "forced" if r["forced"] else "", r["wall_ms"]), flush=True)


def sign_p(w, l):
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(math.comb(n, j) for j in range(0, k + 1)) / 2.0 ** n)


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def cmd_items(a):
    import hashlib
    opt = dict(zip(a[0::2], a[1::2]))
    names = ["agentic_state_planner"] + (["humanevalfix_think"] if "--hefix" in opt else [])
    for s, items in load_suites(opt.get("--hefix", ""), names).items():
        h = hashlib.sha256("\n".join(p for _, _, p in items).encode()).hexdigest()
        print(s, len(items), h)


def cmd_stats(a):
    d = a[0]
    opt = dict(zip(a[1::2], a[2::2]))
    base = opt.get("--base", "stock")
    rows = {}
    for fn in sorted(os.listdir(d)):
        if fn.startswith("roll_") and fn.endswith(".jsonl"):
            for l in open(os.path.join(d, fn)):
                r = json.loads(l)
                rows[(r["arm"], r["suite"], r["id"], r["rep"])] = r
    arms = sorted({k[0] for k in rows})
    for s in sorted({k[1] for k in rows}):
        print("== %s" % s)
        for arm in arms:
            rs = [r for k, r in rows.items() if k[0] == arm and k[1] == s]
            if rs:
                th = [r["think_tokens"] for r in rs]
                print("  %-10s n %4d acc %6.2f%% think mean %7.1f median %7.1f forced %3d wall mean %8.0f ms tokens mean %7.1f" % (
                    arm, len(rs), 100.0 * sum(r["ok"] for r in rs) / len(rs), sum(th) / len(th), median(th), sum(r["forced"] for r in rs),
                    sum(r["wall_ms"] for r in rs) / len(rs), sum(r["completion_tokens"] for r in rs) / len(rs)))
        for arm in arms:
            if arm == base:
                continue
            pairs = [(rows[(base, s, i, rp)], r) for (ar, ss, i, rp), r in rows.items() if ar == arm and ss == s and (base, s, i, rp) in rows]
            if pairs:
                w = sum(1 for b, r in pairs if r["ok"] and not b["ok"])
                l = sum(1 for b, r in pairs if b["ok"] and not r["ok"])
                sh = sum(1 for b, r in pairs if r["think_tokens"] < b["think_tokens"])
                lo = sum(1 for b, r in pairs if r["think_tokens"] > b["think_tokens"])
                print("  %s vs %s: pairs %d acc W/L %d/%d (p %.4f); think shorter/longer %d/%d (p %.3g)" % (arm, base, len(pairs), w, l, sign_p(w, l), sh, lo, sign_p(sh, lo)))


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("run", "stats", "items"):
        sys.exit(__doc__)
    {"run": cmd_run, "stats": cmd_stats, "items": cmd_items}[sys.argv[1]](sys.argv[2:])
