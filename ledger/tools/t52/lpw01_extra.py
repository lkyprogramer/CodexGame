#!/usr/bin/env python3
"""T52 LPW01 POST-HOC rerun (not part of the frozen gate): the problems truncated at 1536 tokens in any of the first three
runs, regenerated for R1, R2, R3 with a larger cap, so "ran out of tokens" can be separated from "answered wrong".
usage: lpw01_extra.py run MODEL PILOT_DIR OUTDIR [CAP] | report PILOT_DIR OUTDIR"""
import json
import os
import sys
import time

import lpw01_pilot as L
import lpw_data as D


def run(model, pilot, out, cap=6144):
    os.makedirs(out, exist_ok=True)
    probs = {p["id"]: p for p in D.build()}
    trunc = set()
    for n, _ in L.RUNS[:3]:
        trunc |= {r["id"] for r in map(json.loads, open("%s/%s.jsonl" % (pilot, n))) if r.get("finish") == "length"}
    trunc = [i for i in probs if i in trunc]
    with open(out + "/ids.txt", "w") as f:
        f.write("\n".join(trunc) + "\n")
    print("truncated problems", len(trunc))
    for name, passes in L.RUNS[:3]:
        path = "%s/%s.jsonl" % (out, name)
        log = open("%s/server_%s.log" % (out, name), "w")
        proc = L.serve(model, passes, 18321, log)
        try:
            L.wait_ready(18321, proc)
            with open(path, "w") as f:
                for i in trunc:
                    t0 = time.time()
                    rec = {"id": i}
                    try:
                        r = L.http(18321, "/v1/chat/completions", {"model": "lpw01", "messages": [{"role": "user", "content": probs[i]["prompt"]}],
                                                                  "temperature": 0, "max_tokens": cap})
                        m = r["choices"][0]["message"]
                        rec.update(finish=r["choices"][0].get("finish_reason"), usage=r.get("usage"), content=m.get("content"),
                                   wall=round(time.time() - t0, 2))
                    except Exception as e:
                        rec.update(error=repr(e)[:300])
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n"); f.flush()
        finally:
            proc.terminate()
            try:
                proc.wait(60)
            except Exception:
                proc.kill(); proc.wait()
            log.close()
        print("extra", name, "done", flush=True)


def report(pilot, out):
    probs = {p["id"]: p for p in D.build()}
    ids = [l.strip() for l in open(out + "/ids.txt")]
    acc = {}
    for n, _ in L.RUNS[:3]:
        ex = {r["id"]: r for r in map(json.loads, open("%s/%s.jsonl" % (out, n)))}
        ok = {i: D.score(probs[i], ex[i].get("content") or "") for i in ids}
        still = sum(ex[i].get("finish") == "length" for i in ids)
        toks = [ex[i]["usage"]["completion_tokens"] for i in ids if ex[i].get("usage")]
        acc[n] = (ok, {i: ex[i].get("finish") for i in ids})
        print("%s: solved %d of %d truncated-at-1536 problems with cap 6144, still truncated %d, mean tokens %.0f" %
              (n, sum(ok.values()), len(ids), still, sum(toks) / max(1, len(toks))))
    # combine with the original runs: problems not truncated keep their original result
    base = {n: {r["id"]: r for r in map(json.loads, open("%s/%s.jsonl" % (pilot, n)))} for n, _ in L.RUNS[:3]}
    comb = {}
    for n, _ in L.RUNS[:3]:
        comb[n] = {i: (acc[n][0][i] if i in acc[n][0] else D.score(probs[i], base[n][i].get("content") or "")) for i in probs}
    for a, b in (("r3", "r1"), ("r2", "r1"), ("r3", "r2")):
        d = [comb[a][i] - comb[b][i] for i in probs]
        print("combined cap 6144 (post-hoc): %s - %s net %+d fixed %d broken %d" % (a, b, sum(d), sum(x > 0 for x in d), sum(x < 0 for x in d)))
    print("combined accuracy", {n: sum(comb[n].values()) for n in comb})


if __name__ == "__main__":
    if sys.argv[1] == "run":
        run(sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]) if len(sys.argv) > 5 else 6144)
    else:
        report(sys.argv[2], sys.argv[3])
