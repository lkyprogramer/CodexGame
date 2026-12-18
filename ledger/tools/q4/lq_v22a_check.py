#!/usr/bin/env python3
"""LQ-V22a: the v2.2 adapter on our loop (contract: docs/07_tasks.md, LQ-V22a, v3.0.309): strict check.

Wraps lq_r01_check.py (beside it) and applies R01's short-part gates S0 - S5 unchanged to v2.2 on Q4-08 p1..p3:
  S0 receipts (loop receipt with 0 zero-LoRA-B tensors: v2.2 has no LoRA), S1 T1 bypass (t1 == trunk byte for byte; the plan
  fingerprint is the trunk run's own, recorded, since the fork has moved on from R01's), S2 isolation, S3 free run, S4 launches,
  S5 loop effect (with v3.0.207's routing-flip rule). The oracle is this queue's v2.2 CPU run (oracle/p?_t2, p?_t3); its sha256
  table stands in for r00.json (provenance: this queue), and T1 is the refd CPU trunk with R00's p?_t1.json, as in R01.
  runs  rcs == "0"; one rc=0 STATUS line for each of C p? t2 / t3 / n3, S p? b / t1 / t2 / t3 and P trunk / t1 / t3
Report only: s_hat (n3 = mul_ref_rms against t3 = rms_match on the CPU: max |dlogit|, top-1 agreement, mean |dNLL|), the cost
(qwen4-prof phases of P_b / P_t1 / P_t3), and the adapter's sha256.
usage: lq_v22a_check.py Q --oracle O --r00q Q00 --ref RD --rcs N [--out FILE]; prints the json, then PASS or FAIL.
"""
import hashlib, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lq_r01_check as r  # noqa: E402

r.ZERO_LORA_B = 0
ARMS_C = ("t2", "t3", "n3")


def sha(path):
    return r.sha_file(path) if os.path.exists(path) else None


def s_hat_report(o):
    out = {}
    for p in r.PROMPTS:
        try:
            a, b = r.jload(os.path.join(o, p + "_t3.json")), r.jload(os.path.join(o, p + "_n3.json"))
            la, lb = r.f32(r.raw(os.path.join(o, p + "_t3.logits.f32"))), r.f32(r.raw(os.path.join(o, p + "_n3.logits.f32")))
        except (OSError, ValueError) as e:
            out[p] = {"error": repr(e)}
            continue
        pa, pb = a["positions"], b["positions"]
        dn = [x["next_nll"] - y["next_nll"] for x, y in zip(pb, pa) if x["next_nll"] is not None and y["next_nll"] is not None]
        out[p] = {"max_abs_dlogit": max(abs(x - y) for x, y in zip(la, lb)), "top1_agree": sum(x["top"][0][0] == y["top"][0][0] for x, y in zip(pa, pb)),
                  "positions": len(pa), "mean_abs_dnll": sum(map(abs, dn)) / len(dn) if dn else None, "max_abs_dnll": max(map(abs, dn)) if dn else None}
    return out


def cost_report(q):
    out = {}
    for s in ("P_b", "P_t1", "P_t3"):
        try:
            j = r.jload(os.path.join(q, s + ".json"))
            out[s] = j.get("phases", j)
        except (OSError, ValueError) as e:
            out[s] = {"error": repr(e)}
    return out


def check(q, o, q00, rd, rcs):
    res = {"thresholds": {"iso_max": r.ISO_MAX, "iso_median": r.ISO_MED, "nll_mean": r.NLL_MEAN, "nll_max": r.NLL_MAX, "gap": r.GAP, "effect": r.EFFECT,
                          "flip_free": r.FLIP_FREE, "flip_teacher": r.FLIP_TEACHER, "min_clean": r.MIN_CLEAN}, "prompts": {}}
    ok = rcs == "0"
    lq = os.path.join(os.environ.get("LAB", os.path.dirname(os.path.dirname(q))), "dl_lq_v22")
    res["adapter"] = {f: sha(os.path.join(lq, f)) for f in ("ckpt_best.json", "ckpt_best.safetensors")}
    try:
        r.TRUNK_FP = r.jload(os.path.join(q, "S_p1_b.json")).get("plan_fingerprint")
    except (OSError, ValueError):
        r.TRUNK_FP = None
    res["trunk_plan_fingerprint"] = r.TRUNK_FP
    ok &= bool(r.TRUNK_FP)
    table = {"verdict": "PASS", "prompts": {}}
    for p in r.PROMPTS:
        sh = {a: {"logits": sha(os.path.join(o, "%s_%s.logits.f32" % (p, a))), "layers": sha(os.path.join(o, "%s_%s.layers.f32" % (p, a)))} for a in ("t2", "t3")}
        sh["t1"] = {"logits": sha(os.path.join(rd, p + ".logits.f32")), "layers": sha(os.path.join(rd, p + ".layers.f32"))}
        table["prompts"][p] = {"sha256": sh}
    res["oracle_sha256"] = table["prompts"]
    for p in r.PROMPTS:
        errs, info = r.short_prompt(q, o, q00, rd, p, table, r.CFG)
        res["prompts"][p] = {"errors": errs, **info}
        ok &= not errs
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" ((?:C p[123] (?:t2|t3|n3))|(?:S p[123] (?:b|t1|t2|t3))|(?:P (?:trunk|t1|t3))) rc=(\d+)", st)
    want = sorted(["C %s %s" % (p, a) for p in r.PROMPTS for a in ARMS_C] + ["S %s %s" % (p, a) for p in r.PROMPTS for a in r.S_ARMS] + ["P trunk", "P t1", "P t3"])
    runs_ok = sorted(x for x, _ in lines) == want and all(c == "0" for _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "nonzero": [x for x, c in lines if c != "0"], "ok": runs_ok}
    ok &= runs_ok
    res["report"] = {"s_hat_n3_vs_t3": s_hat_report(o), "cost_32768": cost_report(q)}
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--oracle", "--r00q", "--ref", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--oracle"], opt["--r00q"], opt["--ref"], opt.get("--rcs", ""))
    text = json.dumps(res, indent=1, sort_keys=True)
    out = opt.get("--out")
    if out:  # the receipt is on disk (tmp, fsync, rename) before the verdict is printed
        tmp = out + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
    print(text)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
