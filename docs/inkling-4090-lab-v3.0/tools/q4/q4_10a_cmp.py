"""Q4-10a: chunk and sparse-border invariance of the P0 session (contract: docs/07_tasks.md, Q4-10 row, v3.0.188).
usage: python -I q4_10a_cmp.py <dir> <layers, comma-separated> <base tmax> <other tmax values, comma-separated> [<Q4-09b dir>]
Files: <dir>/t<T>.L<l>.in.f32, t<T>.L<l>.out.f32 ([tokens][4 * 2048] f32) and t<T>.L<l>.kept.u32 (QSA layers; per token
the count, then the kept blocks), written by qwen4-gpu --dump-layers <layers> --tmax <T> on the same ids.
Each other launch size T is compared with the base B, per dumped layer l:
  G0 every array is finite (counted first) and all arms have the same sizes
  G2 delta_rel = |out_T - out_B| / |out_B - in_B| over all tokens <= 1e-2
  G3 the largest per-token |out_T - out_B|, divided by the RMS over tokens of |out_B - in_B|, <= 0.1 (a fault local to
     a few positions, such as a wrong raw-key ring row at a launch edge, is invisible in G2 but not here)
  G4 QSA layers: the same kept blocks for >= 99.5% of tokens, a symmetric difference of at most 2 blocks (one
     near-tie swap) at every token, and selection active in B (some token keeps fewer complete blocks than it can see).
     Stricter than Q4-09b's G6 (97%, 4), which compares with the f64 CPU reference; here only the launch size differs.
Report only: the border window (tokens 2,040 - 2,071: the first sparse token is 2,051) per arm, how many differing
tokens sit in the first 4 tokens of a launch of T (against the share expected if differences fell anywhere), the position of the
largest G3 value, and, with a Q4-09b dir, B against that run's gpu.L<l> files (same ids, launches of 128, the build
before --tmax).
A missing or empty arm makes the verdict INCOMPLETE (a gate pending, none failed); the last line is the verdict.
v3.0.193: every dumped QSA layer (q4_kept.is_qsa) needs the kept files of the base and of every arm; each file must
hold exactly one legal entry per token (q4_kept.load: count = min(512, visible complete blocks), ids visible and
distinct). A missing kept file leaves G4 pending (INCOMPLETE), an illegal one fails it, and PASS needs every
(arm, layer) row present and passing, with G4 explicitly true on every QSA layer.
"""
import hashlib, json, os, sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_kept  # noqa: E402

D, LAYERS = sys.argv[1], [int(x) for x in sys.argv[2].split(",")]
BASE, ARMS = int(sys.argv[3]), [int(x) for x in sys.argv[4].split(",")]
R9B = sys.argv[5] if len(sys.argv) > 5 else None
SH, C = int(os.environ.get("Q4_10A_ROW", 4 * 2048)), 4  # values per token; the variable is for the unit test only
KB = int(os.environ.get("Q4_10A_KB", q4_kept.K))  # blocks kept per token at most; the variable is for the unit test only
G2, G3, G4_SAME, G4_DIFF = 1e-2, 0.1, 0.995, 2
BORDER = (2040, 2072)


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def load(p):
    a = np.fromfile(p, dtype="<f4")
    return a.reshape(-1, SH) if a.size % SH == 0 else None


def path(t, l, e):
    return os.path.join(D, "t%d.L%d.%s" % (t, l, e))


res = {"thresholds": {"g2": G2, "g3": G3, "g4_same": G4_SAME, "g4_max_diff": G4_DIFF}, "base": BASE, "arms": {}, "sha256": {}}
ok, pending = True, False
for l in LAYERS:
    bi, bo = path(BASE, l, "in.f32"), path(BASE, l, "out.f32")
    if not (os.path.exists(bi) and os.path.exists(bo)):
        res["arms"]["base.L%d" % l] = {"pass": None, "why": "missing base files"}
        pending = True
        continue
    res["sha256"].update({os.path.basename(p): sha(p) for p in (bi, bo)})
    xin, xout = load(bi), load(bo)
    b_nf = None if xin is None or xout is None else int((~np.isfinite(xin)).sum() + (~np.isfinite(xout)).sum())
    if b_nf is None or b_nf or xin.shape != xout.shape:
        res["arms"]["base.L%d" % l] = {"pass": False, "g0": {"nonfinite": b_nf, "sizes_ok": False if b_nf is None else xin.shape == xout.shape}}
        ok = False
        print("layer", l, "base G0 FAIL")
        continue
    n = xin.shape[0]
    upd = np.linalg.norm((xout.astype(np.float64) - xin), axis=1)
    den_t, rms_u = float((upd ** 2).sum()), float(np.sqrt((upd ** 2).mean()))
    qsa = q4_kept.is_qsa(l)
    kb, kb_state = None, None
    if qsa:
        kb, kprob = q4_kept.load(path(BASE, l, "kept.u32"), n, C, KB)
        kb_state = "ok" if kb is not None else ("missing" if not os.path.exists(path(BASE, l, "kept.u32")) else "illegal")
        res["arms"]["base.L%d.kept" % l] = {"state": kb_state, "problems": kprob, "selection_active_tokens": q4_kept.active(kb) if kb else None}
        if kb_state == "illegal":
            ok = False
            print("layer", l, "base kept illegal:", kprob[:3])
        elif kb_state == "missing":
            pending = True
            print("layer", l, "base kept missing")
    if R9B:
        q = os.path.join(R9B, "gpu.L%d.out.f32" % l)
        if os.path.exists(q):
            g = load(q)
            res["arms"]["q409b.L%d" % l] = {"bitwise": sha(q) == res["sha256"][os.path.basename(bo)],
                                            "max_abs": float(np.abs(g - xout).max()) if g is not None and g.shape == xout.shape else None}
            del g
    for t in ARMS:
        key = "t%d.L%d" % (t, l)
        fi, fo = path(t, l, "in.f32"), path(t, l, "out.f32")
        if not (os.path.exists(fi) and os.path.exists(fo)) or os.path.getsize(fo) == 0:
            res["arms"][key] = {"pass": None, "why": "missing files"}
            pending = True
            print(key, "missing")
            continue
        res["sha256"].update({os.path.basename(p): sha(p) for p in (fi, fo)})
        yi, yo = load(fi), load(fo)
        nf = None if yi is None or yo is None else int((~np.isfinite(yi)).sum() + (~np.isfinite(yo)).sum())
        sizes = nf is not None and yi.shape == xin.shape and yo.shape == xout.shape
        row = {"g0": {"pass": bool(sizes and nf == 0), "nonfinite": nf, "sizes_ok": bool(sizes)}}
        if not row["g0"]["pass"]:
            row["pass"] = False
            ok = False
            res["arms"][key] = row
            print(key, "G0 FAIL", row["g0"])
            continue
        d = np.linalg.norm(yo.astype(np.float64) - xout, axis=1)
        dr = float(np.sqrt((d ** 2).sum() / den_t)) if den_t > 0 else float("inf")
        e = d / rms_u if rms_u > 0 else np.full(n, np.inf)
        a, b = BORDER
        row.update({"delta_rel": dr, "g2": dr <= G2, "e_max": float(e.max()), "e_argmax": int(e.argmax()),
                    "border_e_max": float(e[a:min(b, n)].max()) if n > a else None, "g3": bool(e.max() <= G3),
                    "bitwise_out": bool(np.array_equal(yo, xout))})
        del yi, yo, d, e
        if qsa:
            kt, kprob = q4_kept.load(path(t, l, "kept.u32"), n, C, KB) if kb is not None else (None, [])
            if kb is None:
                row.update({"g4": None if kb_state == "missing" else False, "g4_why": "base kept " + kb_state})
            elif kt is None:
                miss = not os.path.exists(path(t, l, "kept.u32"))
                row.update({"g4": None if miss else False, "g4_why": "arm kept " + ("missing" if miss else "illegal"), "kept_problems": kprob})
            else:
                cmpk = q4_kept.compare(kb, kt, G4_SAME, G4_DIFF)
                diff = cmpk.pop("_diff")
                row.update(cmpk)
                row.pop("pass")
                row.update({"border_same": "%d/%d" % (sum(v == 0 for v in diff[a:b]), len(diff[a:b])),
                            "launch_edge_diff_tokens": sum(1 for p, v in enumerate(diff) if v and p % t < 4) if t > 1 else None,
                            "launch_edge_share_expected": min(4, t) / t if t > 1 else None, "g4": cmpk["pass"]})
        gates = [row["g2"], row["g3"]] + ([row["g4"]] if qsa else [])
        row["pass"] = False if False in gates else (None if None in gates else True)
        if row["pass"] is None:
            pending = True
        ok &= row["pass"] is not False
        res["arms"][key] = row
        print(key, "delta_rel %.3g e_max %.3g at %d border %.3g" % (dr, row["e_max"], row["e_argmax"], row["border_e_max"] or 0),
              "kept same %.4f maxdiff %d border %s" % (row["kept_same_fraction"], row["kept_max_symdiff"], row["border_same"]) if row.get("g4") is not None and "kept_same_fraction" in row else "G4 %s (%s)" % (row.get("g4"), row.get("g4_why", "not QSA")),
              "pass", row["pass"])
    del xin, xout
expected = ["t%d.L%d" % (t, l) for l in LAYERS for t in ARMS]
complete = all(res["arms"].get(k, {}).get("pass") is True for k in expected) and all(
    res["arms"][k].get("g4") is True for k in expected if q4_kept.is_qsa(int(k.split(".L")[1])))
res["expected_rows"], res["rows_passed"] = len(expected), sum(1 for k in expected if res["arms"].get(k, {}).get("pass") is True)
if ok and not pending and not complete:
    pending = True  # defensive: a row or an explicit G4 is missing
res["verdict"] = ("INCOMPLETE" if pending else "PASS") if ok else "FAIL"
json.dump(res, open(os.path.join(D, "cmp.json"), "w"), indent=1)
print("verdict", res["verdict"])
