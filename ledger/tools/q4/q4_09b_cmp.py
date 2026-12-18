"""Q4-09b: qwen4-gpu --dump-layers against qwen4-ref --layer on the same inputs (contract: docs/07_tasks.md,
Q4 M1 row, v3.0.183).  usage: python -I q4_09b_cmp.py <dir> <layers, comma-separated> [<G7 layers, default 3,39>]
Files: <dir>/gpu.L<l>.in.f32, gpu.L<l>.out.f32, gpu.L<l>.kept.u32 (QSA), ref.L<l>.layer.f32, ref.L<l>.kept.u32 (QSA);
for G7 also gpu_r.*, gpu_s.*, gpu_old.* of the G7 layers.
  G0 every array read is finite (counted first: max() and sorted() would hide a NaN) and the sizes agree
  G5 per layer: delta_rel = |G - R| / |R - in| over all tokens <= 1e-2
  G6 per QSA layer: the same kept blocks for >= 97% of tokens, a symmetric difference of at most 4 blocks at every
     token, and selection active (some token keeps fewer complete blocks than it can see)
  G7 implementation equivalence of the raw-key ring and grouped scoring (v3.0.183): gpu_s (--score-bytes 1, one
     query per scoring group) and gpu_old (the binary before the ring) against gpu. When the repeat gpu_r is
     bitwise identical to gpu, both must be bitwise identical too; otherwise (non-deterministic kernels) neither
     may differ from gpu by more than twice what gpu_r does (largest |difference| of the layer inputs and outputs,
     tokens with different kept blocks). Missing files: G7 is null (pending).
Report only: delta_rel per 512-token segment (does the error grow along the sequence?).
The last line is the verdict: PASS, INCOMPLETE (a gate pending, none failed) or FAIL.
v3.0.193: G6 is required on every QSA layer (q4_kept.is_qsa), on both kept files, each with exactly one legal entry
per token (q4_kept.load). A missing kept file leaves G6 pending (INCOMPLETE); an illegal one fails it.
"""
import array, hashlib, json, math, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_kept  # noqa: E402

D, LAYERS = sys.argv[1], [int(x) for x in sys.argv[2].split(",")]
G7_LAYERS = [int(x) for x in (sys.argv[3] if len(sys.argv) > 3 else "3,39").split(",")]
SH, C = int(os.environ.get("Q4_09B_ROW", 4 * 2048)), 4  # values per token; the variable is for the unit test only
K = int(os.environ.get("Q4_09B_KB", 512))  # blocks kept per token at most; the variable is for the unit test only
G5, G6_SAME, G6_DIFF = 1e-2, 0.97, 4
CH = 1 << 20


def f32(p):
    a = array.array("f")
    with open(p, "rb") as f:
        a.frombytes(f.read())
    return a


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def nonfinite(a):
    return len(a) - sum(map(math.isfinite, a))


def kept(p):
    a = array.array("I")
    with open(p, "rb") as f:
        a.frombytes(f.read())
    out, i = [], 0
    while i < len(a):
        n = a[i]
        out.append(set(a[i + 1:i + 1 + n]))
        i += 1 + n
    return out


def chunks(p):
    with open(p, "rb") as f:
        while True:
            b = f.read(4 * CH)
            if not b:
                return
            a = array.array("f")
            a.frombytes(b)
            yield a


def maxabs_stream(p, q):
    """Largest |p - q| over two equally long f32 files, read in chunks; inf on a size mismatch or a non-finite value."""
    if os.path.getsize(p) != os.path.getsize(q):
        return float("inf")
    m = 0.0
    for a, b in zip(chunks(p), chunks(q)):
        for x, y in zip(a, b):
            if not (math.isfinite(x) and math.isfinite(y)):
                return float("inf")
            d = abs(x - y)
            if d > m:
                m = d
    return m


res, ok, pending = {"thresholds": {"g5": G5, "g6_same": G6_SAME, "g6_max_diff": G6_DIFF}, "layers": {}, "sha256": {}}, True, False
for l in LAYERS:
    paths = {k: os.path.join(D, "%s.L%d.%s" % (s, l, e)) for k, s, e in (("in", "gpu", "in.f32"), ("gpu", "gpu", "out.f32"), ("ref", "ref", "layer.f32"))}
    res["sha256"].update({os.path.basename(p): sha(p) for p in paths.values()})
    xi, g, r = f32(paths["in"]), f32(paths["gpu"]), f32(paths["ref"])
    nf = {"in": nonfinite(xi), "gpu": nonfinite(g), "ref": nonfinite(r)}
    sizes = len(xi) == len(g) == len(r) and len(g) % SH == 0
    n = len(g) // SH
    row = {"tokens": n, "g0": {"pass": sizes and not any(nf.values()), "nonfinite": nf, "sizes_ok": sizes}}
    if not row["g0"]["pass"]:
        row["pass"] = False
        ok = False
        res["layers"][l] = row
        print("layer", l, "G0 FAIL", row["g0"])
        continue
    seg, num_t, den_t = [], 0.0, 0.0
    for s0 in range(0, n, 512):
        a, b = s0 * SH, min(n, s0 + 512) * SH
        num = sum((x - y) * (x - y) for x, y in zip(g[a:b], r[a:b]))
        den = sum((y - z) * (y - z) for y, z in zip(r[a:b], xi[a:b]))
        num_t += num
        den_t += den
        seg.append(float("%.3g" % math.sqrt(num / den)) if den > 0 else None)
    dr = math.sqrt(num_t / den_t) if den_t > 0 else float("inf")
    row.update({"delta_rel": dr, "delta_rel_per_512": seg, "g5": dr <= G5})
    del xi, g, r
    kg, kr = os.path.join(D, "gpu.L%d.kept.u32" % l), os.path.join(D, "ref.L%d.kept.u32" % l)
    if q4_kept.is_qsa(l):
        a, pa = q4_kept.load(kg, n, C, K)
        b, pb = q4_kept.load(kr, n, C, K)
        if a is None or b is None:
            st = ["ok" if s is not None else ("missing" if p and p[0].startswith("missing") else "illegal") for s, p in ((a, pa), (b, pb))]
            row.update({"g6": False if "illegal" in st else None, "kept_state": {"gpu": st[0], "ref": st[1]}, "kept_problems": {"gpu": pa, "ref": pb}})
        else:
            cmpk = q4_kept.compare(a, b, G6_SAME, G6_DIFF)
            cmpk.pop("_diff")
            row.update({"g6": cmpk.pop("pass"), **cmpk})
    gates = [row["g5"]] + ([row["g6"]] if q4_kept.is_qsa(l) else [])
    row["pass"] = False if False in gates else (None if None in gates else True)
    pending |= row["pass"] is None
    ok &= row["pass"] is not False
    res["layers"][l] = row
    print("layer", l, "delta_rel %.3g" % dr, "kept same %.4f maxdiff %s active %s" % (row["kept_same_fraction"], row["kept_max_symdiff"], row["selection_active_tokens"]) if "kept_same_fraction" in row else ("G6 %s" % row.get("g6") if q4_kept.is_qsa(l) else ""), "pass", row["pass"])

# G7
def run_files(name):
    fs = []
    for l in G7_LAYERS:
        for e in ("in.f32", "out.f32", "kept.u32"):
            fs.append(os.path.join(D, "%s.L%d.%s" % (name, l, e)))
    return fs


base = run_files("gpu")
g7 = {"layers": G7_LAYERS}
if not all(os.path.exists(p) for name in ("gpu", "gpu_r", "gpu_s", "gpu_old") for p in run_files(name)):
    g7.update({"pass": None, "why": "missing G7 dumps: " + ", ".join(os.path.basename(p) for name in ("gpu_r", "gpu_s", "gpu_old") for p in run_files(name) if not os.path.exists(p))})
else:
    hb = {os.path.basename(p): sha(p) for p in base}
    runs = {}
    for name in ("gpu_r", "gpu_s", "gpu_old"):
        fs = run_files(name)
        bit = all(sha(p) == hb[os.path.basename(q)] for p, q in zip(fs, base))
        st = {"bitwise": bit}
        if not bit:
            st["max_abs"] = max(maxabs_stream(p, q) for p, q in zip(fs, base) if p.endswith(".f32"))
            st["kept_diff_tokens"] = sum(sum(1 for x, y in zip(kept(p), kept(q)) if x != y) for p, q in zip(fs, base) if p.endswith(".u32"))
        else:
            st.update({"max_abs": 0.0, "kept_diff_tokens": 0})
        runs[name] = st
    if runs["gpu_r"]["bitwise"]:
        mode, p7 = "bitwise", runs["gpu_s"]["bitwise"] and runs["gpu_old"]["bitwise"]
    else:
        mode = "replay-bounded"
        p7 = all(runs[x]["max_abs"] <= 2 * runs["gpu_r"]["max_abs"] and runs[x]["kept_diff_tokens"] <= 2 * runs["gpu_r"]["kept_diff_tokens"] for x in ("gpu_s", "gpu_old"))
    g7.update({"pass": p7, "mode": mode, "runs": runs})
res["g7"] = g7
print("G7", g7.get("pass"), g7.get("mode", g7.get("why")), json.dumps(g7.get("runs", {})))
pending |= g7["pass"] is None
ok &= g7["pass"] is not False
res["verdict"] = ("INCOMPLETE" if pending else "PASS") if ok else "FAIL"
json.dump(res, open(os.path.join(D, "cmp.json"), "w"), indent=1)
print("verdict", res["verdict"])
