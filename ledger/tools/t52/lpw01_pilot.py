#!/usr/bin/env python3
"""T52 LPW01 depth-signal pilot (stdlib only). usage: lpw01_pilot.py run MODEL OUTDIR [PORT] | report OUTDIR
Four engine servers one after another (ASTRAL_PASSES=1, 2, 3 and 3 again as the noise floor), plain decode, greedy,
max 1536 new tokens, one request at a time on 127.0.0.1. Problems and answers are lpw_data.build() (128, fixed seed).
Frozen before any generation (2026-12-01): problem hash, budget, scoring (lpw_data.score), primary metric = verified success;
PASS if net repair (problems solved at R3 but not R1, minus the reverse) > 0 and no family has a net below -2;
NO_BENEFIT if the overall net is <= 0 (stop the deep-teacher branch; one pre-declared review of the family is allowed);
anything else is a SCREEN result only (128 problems cannot show a 2% effect).
"""
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.request

import lpw_data as D

MAX_TOKENS = 1536
RUNS = [("r1", 1), ("r2", 2), ("r3", 3), ("r3b", 3)]
NET_FLOOR = -2


def http(port, path, body=None, timeout=1800):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def serve(model, passes, port, log):
    env = dict(os.environ, ASTRAL_PASSES=str(passes))
    astral = os.path.expanduser("~/inkling-lab-v3/src/astral/target/release/astral")
    return subprocess.Popen([astral, "serve", model, "--no-draft", "--ctx", "8192", "--host", "127.0.0.1", "--port", str(port), "--name", "lpw01"],
                            env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)


def wait_ready(port, proc, limit=900):
    t0 = time.time()
    while time.time() - t0 < limit:
        if proc.poll() is not None:
            raise RuntimeError("server exited rc=%s" % proc.returncode)
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/v1/models" % port, timeout=5) as r:
                if r.status == 200:
                    return time.time() - t0
        except Exception:
            time.sleep(2)
    raise RuntimeError("server not ready")


def run(model, outdir, port=18321):
    os.makedirs(outdir, exist_ok=True)
    probs = D.build()
    ids = [p["id"] for p in probs]
    with open(outdir + "/problems.sha256", "w") as f:
        import hashlib
        f.write(hashlib.sha256(json.dumps(probs, ensure_ascii=False, sort_keys=True).encode()).hexdigest() + "\n")
    for name, passes in RUNS:
        path = "%s/%s.jsonl" % (outdir, name)
        if os.path.exists(path):
            continue
        log = open("%s/server_%s.log" % (outdir, name), "w")
        proc = serve(model, passes, port, log)
        try:
            ready = wait_ready(port, proc)
            print("run %s passes %d ready %.1f s" % (name, passes, ready), flush=True)
            with open(path + ".tmp", "w") as f:
                for p in probs:
                    t0 = time.time()
                    rec = {"id": p["id"], "family": p["family"], "group": p["group"]}
                    try:
                        r = http(port, "/v1/chat/completions", {"model": "lpw01", "messages": [{"role": "user", "content": p["prompt"]}],
                                                              "temperature": 0, "max_tokens": MAX_TOKENS})
                        m = r["choices"][0]["message"]
                        rec.update(finish=r["choices"][0].get("finish_reason"), usage=r.get("usage"), content=m.get("content"),
                                   reasoning=m.get("reasoning_content") or m.get("reasoning"), wall=round(time.time() - t0, 3))
                    except Exception as e:
                        rec.update(error=repr(e)[:300], wall=round(time.time() - t0, 3))
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    f.flush()
            os.replace(path + ".tmp", path)
        finally:
            proc.terminate()
            try:
                proc.wait(60)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait()
            log.close()
        print("run %s done" % name, flush=True)


def load(outdir, name):
    return [json.loads(l) for l in open("%s/%s.jsonl" % (outdir, name))]


def bootstrap(groups, vals, n=10000):
    """cluster bootstrap over groups; vals is a list of (group, value). Returns the 95% CI of the mean."""
    r = random.Random(20261201)
    by = {}
    for g, v in vals:
        by.setdefault(g, []).append(v)
    gs = list(by)
    means = []
    for _ in range(n):
        s, c = 0.0, 0
        for _ in gs:
            xs = by[r.choice(gs)]
            s += sum(xs); c += len(xs)
        means.append(s / c)
    means.sort()
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def report(outdir):
    probs = {p["id"]: p for p in D.build()}
    R = {}
    for name, _ in RUNS:
        recs = {r["id"]: r for r in load(outdir, name)}
        R[name] = {}
        for pid, p in probs.items():
            rec = recs.get(pid, {})
            text = rec.get("content") or ""
            R[name][pid] = {"ok": D.score(p, text), "finish": rec.get("finish"), "tokens": (rec.get("usage") or {}).get("completion_tokens"),
                            "error": rec.get("error"), "content": text, "group": p["group"], "family": p["family"]}
    lines = []
    for name, _ in RUNS:
        per = {}
        for pid, d in R[name].items():
            per.setdefault(d["family"], []).append(d["ok"])
        acc = {f: "%d/%d" % (sum(v), len(v)) for f, v in per.items()}
        tot = sum(d["ok"] for d in R[name].values())
        lens = sum(1 for d in R[name].values() if d["finish"] == "length")
        errs = sum(1 for d in R[name].values() if d["error"])
        toks = [d["tokens"] for d in R[name].values() if d["tokens"]]
        lines.append("%s: %d/128 %s | truncated %d, errors %d, mean completion tokens %.0f" % (name, tot, acc, lens, errs, sum(toks) / max(1, len(toks))))
    ids = list(probs)
    rep = lambda a, b: [(R[a][i]["ok"] - R[b][i]["ok"]) for i in ids]
    # noise floor: r3 vs r3b
    same = sum(R["r3"][i]["content"] == R["r3b"][i]["content"] for i in ids)
    lines.append("R3 repeat: identical text on %d of 128; score disagreements %d" % (same, sum(R["r3"][i]["ok"] != R["r3b"][i]["ok"] for i in ids)))
    diff_r1 = sum(R["r3"][i]["content"] != R["r1"][i]["content"] for i in ids)
    lines.append("R1 vs R3 texts differ on %d of 128 (pass count takes effect)" % diff_r1)
    for a, b in (("r3", "r1"), ("r2", "r1"), ("r3", "r2")):
        d = rep(a, b)
        fixed = sum(x > 0 for x in d); broke = sum(x < 0 for x in d)
        fam = {}
        for i, x in zip(ids, d):
            fam[R[a][i]["family"]] = fam.get(R[a][i]["family"], 0) + x
        lo, hi = bootstrap(None, [(R[a][i]["group"], x) for i, x in zip(ids, d)])
        lines.append("%s - %s: net %+d (fixed %d, broken %d) by family %s, cluster-bootstrap 95%% CI of the mean difference [%.3f, %.3f]" %
                     (a, b, sum(d), fixed, broke, fam, lo, hi))
    d = rep("r3", "r1")
    fam = {}
    for i, x in zip(ids, d):
        fam[probs[i]["family"]] = fam.get(probs[i]["family"], 0) + x
    net = sum(d)
    verdict = "PASS" if net > 0 and all(v >= NET_FLOOR for v in fam.values()) else ("NO_BENEFIT" if net <= 0 else "REVIEW")
    lines.append("GATE (net R3 - R1 > 0, no family below %d): net %+d family %s -> %s" % (NET_FLOOR, net, fam, verdict))
    text = "\n".join(lines) + "\n"
    with open(outdir + "/report.txt", "w") as f:
        f.write(text)
    print(text)


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 18321)
    else:
        report(sys.argv[2])
