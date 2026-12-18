"""Re-check the kept-block evidence of runs judged before v3.0.193, with the q4_kept legality checks (pure Python).
  q410a <dir> <base T> <arms, comma-separated> <layers, comma-separated>
      every run (base and arms) logged rc=0 in STATUS; every kept file is present and legal; G4 (>= 99.5% of tokens
      with the same set, symmetric difference <= 2, selection active in the base) holds for every (arm, layer) pair;
      and, as the layer f32 files were deleted after the PASS, each arm's in / out sha256 recorded in cmp.json equals
      the base's (bitwise, so G2 = G3 = 0).
  q409b <dir> <layers, comma-separated>
      for every QSA layer: gpu and ref kept files present and legal, G6 (>= 97%, <= 4, active) recomputed, and the
      numbers equal to those in the run's cmp.json.
Tokens: the word count of <dir>/ids.txt (positions from 0). Writes <dir>/kept_recheck.json; the last line is the verdict.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_kept  # noqa: E402


def tokens(d):
    return len(open(os.path.join(d, "ids.txt")).read().split())


def q410a(d, base, arms, layers):
    base, arms, layers = int(base), [int(x) for x in arms.split(",")], [int(x) for x in layers.split(",")]
    n, res, ok = tokens(d), {"mode": "q410a", "rows": {}}, True
    st = open(os.path.join(d, "STATUS")).read()
    rc = {t: (re.findall(r" t%d rc=(\d+) " % t, st) or [None])[-1] for t in [base] + arms}
    res["rc"] = rc
    ok &= all(v == "0" for v in rc.values())
    sha = json.load(open(os.path.join(d, "cmp.json"))).get("sha256", {})
    for l in layers:
        kb, pb = q4_kept.load(os.path.join(d, "t%d.L%d.kept.u32" % (base, l)), n)
        res["rows"]["t%d.L%d" % (base, l)] = {"legal": kb is not None, "problems": pb, "selection_active_tokens": q4_kept.active(kb) if kb else None}
        ok &= kb is not None
        for t in arms:
            key = "t%d.L%d" % (t, l)
            kt, pt = q4_kept.load(os.path.join(d, "%s.kept.u32" % key), n)
            row = {"legal": kt is not None, "problems": pt}
            bit = {e: sha.get("%s.%s" % (key, e)) is not None and sha.get("%s.%s" % (key, e)) == sha.get("t%d.L%d.%s" % (base, l, e)) for e in ("in.f32", "out.f32")}
            row["bitwise_in_out_by_sha256"] = bit
            if kb is not None and kt is not None:
                g = q4_kept.compare(kb, kt, 0.995, 2)
                g.pop("_diff")
                row["g4"] = g
            row["pass"] = bool(kt is not None and kb is not None and row["g4"]["pass"] and all(bit.values()))
            ok &= row["pass"]
            res["rows"][key] = row
            print(key, "legal", kt is not None, "g4", row.get("g4", {}).get("pass"), "same", row.get("g4", {}).get("kept_same_fraction"),
                  "active", row.get("g4", {}).get("selection_active_tokens"), "in/out by sha", bit)
    return res, ok


def q409b(d, layers):
    n, res, ok = tokens(d), {"mode": "q409b", "rows": {}}, True
    old = json.load(open(os.path.join(d, "cmp.json")))["layers"]
    for l in [int(x) for x in layers.split(",")]:
        if not q4_kept.is_qsa(l):
            continue
        a, pa = q4_kept.load(os.path.join(d, "gpu.L%d.kept.u32" % l), n)
        b, pb = q4_kept.load(os.path.join(d, "ref.L%d.kept.u32" % l), n)
        row = {"gpu_legal": a is not None, "ref_legal": b is not None, "problems": {"gpu": pa, "ref": pb}}
        if a is not None and b is not None:
            g = q4_kept.compare(a, b, 0.97, 4)
            g.pop("_diff")
            o = old.get(str(l), {})
            row["g6"] = g
            row["same_as_recorded"] = all(o.get(k) == g[k] for k in ("kept_same_fraction", "kept_max_symdiff", "selection_active_tokens"))
        row["pass"] = bool(a is not None and b is not None and row["g6"]["pass"] and row["same_as_recorded"])
        ok &= row["pass"]
        res["rows"]["L%d" % l] = row
        print("L%d" % l, "legal", a is not None, b is not None, "g6", row.get("g6", {}).get("pass"), "same as recorded", row.get("same_as_recorded"))
    return res, ok


if __name__ == "__main__":
    mode, d, args = sys.argv[1], sys.argv[2], sys.argv[3:]
    res, ok = {"q410a": q410a, "q409b": q409b}[mode](d, *args)
    res["tokens"], res["verdict"] = tokens(d), "PASS" if ok else "FAIL"
    json.dump(res, open(os.path.join(d, "kept_recheck.json"), "w"), indent=1)
    print("verdict", res["verdict"])
