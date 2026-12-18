#!/usr/bin/env python3
"""R17 step 1 summary: KL of the reduced-depth prefill against the noise reference.

usage: r17_sum.py <run dir> <contract json>

Reads kl-<model>-<L>.json (t25_kld.py: pair 0 = ref vs r2, pair 1 = ref vs t1k), the dump-logits logs
(prefill time) and STATUS. Gate per A1 length (G2 / V4 form): kl_mean(r2) <= max(2 kl_mean(t1k), 0.005)
and kl_p99(r2) <= max(2 kl_p99(t1k), 0.05). Prints the table and the verdict line.
"""
import json
import os
import re
import sys


def prefill_s(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        m = re.findall(r"^prefill \d+ tokens in ([0-9.]+) s", f.read(), re.M)
    return float(m[-1]) if m else None


def status(o):
    p = os.path.join(o, "STATUS")
    out = {}
    if os.path.exists(p):
        with open(p) as f:
            for l in f:
                x = l.split()
                if len(x) >= 3 and x[2].startswith("rc="):
                    out[x[1]] = x[2][3:]
    return out


def judge(r2, noise):
    lim_m = max(2 * noise["kl_mean"], 0.005)
    lim_p = max(2 * noise["kl_p99"], 0.05)
    return r2["kl_mean"] <= lim_m and r2["kl_p99"] <= lim_p, lim_m, lim_p


def report(o, c):
    st = status(o)
    lines, bad, res = [], [], {}
    for m, L in c["runs"]:
        p = os.path.join(o, "kl-%s-%d.json" % (m, L))
        if not os.path.exists(p):
            (bad if m in c["gate"]["models"] else lines).append("%s %d: no KL file" % (m, L))
            continue
        with open(p) as f:
            k = json.load(f)
        r2, nz = k.get("0"), k.get("1")
        if not r2 or not nz or r2["positions"] != c["validity"]["positions"] or nz["positions"] != c["validity"]["positions"]:
            (bad if m in c["gate"]["models"] else lines).append("%s %d: incomplete KL pairs" % (m, L))
            continue
        runs_ok = all(st.get("%s-%s-%d" % (m, a, L)) == "0" for a in ("ref", "r2", "t1k"))
        if not runs_ok and m in c["gate"]["models"]:
            bad.append("%s %d: a dump run failed" % (m, L))
            continue
        ok, lm, lp = judge(r2, nz)
        tr, t2 = prefill_s(os.path.join(o, "%s-ref-%d.log" % (m, L))), prefill_s(os.path.join(o, "%s-r2-%d.log" % (m, L)))
        ratio = "%.3f" % (t2 / tr) if tr and t2 else "n/a"
        res[(m, L)] = ok
        lines.append("%s %6d: r2 KL mean %.5f (limit %.5f) p99 %.4f (limit %.4f) top1 %.4f flips@0.5 %d; noise mean %.5f p99 %.4f; prefill r2 / ref %s: %s"
                     % (m, L, r2["kl_mean"], lm, r2["kl_p99"], lp, r2["top1"], r2["flips_margin_ge_0.5"], nz["kl_mean"], nz["kl_p99"], ratio, "PASS" if ok else "FAIL"))
    if bad:
        lines += ["INVALID: " + b for b in bad]
        verdict = "INVALID"
    else:
        gm = [k for k in res if k[0] in c["gate"]["models"]]
        verdict = "GO" if gm and all(res[k] for k in gm) else "NO_GO"
    lines.append("R17 step 1 verdict: %s" % verdict)
    return lines, verdict


def main():
    o, cp = sys.argv[1], sys.argv[2]
    with open(cp) as f:
        lines, _ = report(o, json.load(f))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
