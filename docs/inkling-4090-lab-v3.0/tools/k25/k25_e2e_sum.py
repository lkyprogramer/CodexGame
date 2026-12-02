"""K25 step 1b summary: python3 -I k25_e2e_sum.py <run dir>. Stdlib only. Exit 0 only on KEEP.

v2 (v3.0.78, after review): v1 checked only line counts and the speed gate, so three copies of round 1 with 0 decoded
tokens and four copies of one t45 line still gave KEEP. v2 keeps every v1 threshold (tokens equal, path markers, gain
greater than the larger max-min spread) and first validates the receipts against the raw files of the run:
- ident: exactly the three frozen t45-diff cases (f16 1016, f16 65528, KV8 130936) once each and one t45_sha line; each
  diff line agrees with its raw t45_*.txt (rc, marker count, last line "row 0 identical in all 48 slots"); the three raw
  files differ; the sha line agrees with sha.txt (and with the marker count under num/ when num/ is present).
- req: exactly the 12 cells (rounds 1-3 x off/on x prompt 1024 / 65536, n 1024), once each, in the order k25_e2e.sh
  writes them (arm order swapped in even rounds); prompt tokens = L, decode tokens = n - 1, rc 0; every line equals what
  its raw gen log says (timing line, marker count, token hash), the log holds exactly n token ids, and the 12 logs differ.
"""
import hashlib, os, re, statistics as st, sys

N = 1024
LENS = (1024, 65536)
T45 = [("f16", 1016), ("f16", 65528), ("kv8", 130936)]
MK = "K25 nvfp4 items1 path taken"
EMPTY = hashlib.sha256(b"").hexdigest()[:16]


def text(path):
    with open(path, errors="replace") as f:
        return f.read()


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main(o):
    errors = []
    err = errors.append
    # ident
    lines = text(os.path.join(o, "ident.txt")).splitlines()
    diffs = [l for l in lines if l.startswith("diff ")]
    shas = [l for l in lines if l.startswith("sha ")]
    seen, raw = [], []
    for l in diffs:
        m = re.fullmatch(r"diff (f16|kv8) p=(\d+) rc=(\d+) marker=(\d+) (.*)", l)
        if not m:
            err("ident: bad line: " + l)
            continue
        case = (m[1], int(m[2]))
        seen.append(case)
        f = os.path.join(o, "t45_%s_%d.txt" % case)
        if not os.path.isfile(f):
            err("ident: raw file missing for %s" % (case,))
            continue
        body = text(f)
        last = body.rstrip("\n").splitlines()[-1] if body.strip() else ""
        if m[3] != "0" or int(m[4]) < 1 or "row 0 identical in all 48 slots" not in m[5]:
            err("ident: %s not rc 0 with the marker and identical rows: %s" % (case, l))
        if body.count(MK) != int(m[4]) or not last.startswith(m[5].strip()) or "row 0 identical in all 48 slots" not in last:
            err("ident: %s line does not match %s" % (case, os.path.basename(f)))
        raw.append(sha(f))
    if sorted(seen) != sorted(T45) or len(seen) != len(set(seen)):
        err("ident: cases %s, expected each of %s once" % (seen, T45))
    if len(set(raw)) != len(raw):
        err("ident: two t45 raw files are identical")
    if len(shas) != 1:
        err("ident: %d sha lines, expected 1" % len(shas))
    else:
        m = re.fullmatch(r"sha rc=(\d+) marker=(\d+) (.*)", shas[0])
        sf = os.path.join(o, "sha.txt")
        if not m or m[1] != "0" or int(m[2]) < 1:
            err("ident: sha line not rc 0 with the marker: " + shas[0])
        elif not os.path.isfile(sf) or not os.path.getsize(sf):
            err("ident: sha.txt missing or empty")
        else:
            tail = " ".join(text(sf).splitlines()[-2:])
            if not tail.startswith(m[3].strip()[:60]):
                err("ident: sha line does not match sha.txt")
            num = os.path.join(o, "num")
            if os.path.isdir(num):
                n = sum(text(os.path.join(d, f)).count(MK) for d, _, fs in os.walk(num) for f in fs)
                if n != int(m[2]):
                    err("ident: sha marker %s, num/ holds %d" % (m[2], n))
    # req
    order = [(i, arm, L) for i in (1, 2, 3) for L in LENS for arm in (("off", "on") if i % 2 else ("on", "off"))]
    rows = [l for l in text(os.path.join(o, "req.txt")).splitlines() if l.strip()]
    got, D, logs = [], {L: [] for L in LENS}, []
    for l in rows:
        m = re.fullmatch(r"(\d+) (off|on) (\d+) (\d+) rc=(\d+) (prompt (\d+) tok in [\d.]+ s; decode (\d+) tok at ([\d.]+) tok/s) marker=(\d+) tok=(\w+)", l)
        if not m:
            err("req: bad line: " + l)
            continue
        i, arm, L, n = int(m[1]), m[2], int(m[3]), int(m[4])
        got.append((i, arm, L))
        if n != N or m[5] != "0" or int(m[7]) != L or int(m[8]) != N - 1 or m[11] == EMPTY:
            err("req: cell %s: n, rc, prompt or decode count wrong, or no tokens: %s" % ((i, arm, L), l))
        f = os.path.join(o, "gen_%d_%d_%s_%d.log" % (L, n, arm, i))
        if not os.path.isfile(f):
            err("req: raw log missing for %s" % ((i, arm, L),))
            continue
        body = text(f)
        timing = re.findall(r"prompt \d+ tok in [\d.]+ s; decode \d+ tok at [\d.]+ tok/s", body)
        toks = [t for t in body.splitlines() if t.startswith("tokens:")]
        ids = re.findall(r"-?\d+", toks[0]) if len(toks) == 1 else []
        thash = hashlib.sha256((toks[0] + "\n").encode()).hexdigest()[:16] if len(toks) == 1 else ""
        if timing != [m[6]] or body.count(MK) != int(m[10]) or thash != m[11] or len(ids) != N:
            err("req: cell %s does not match %s (timing %s, markers %d, tokens %d)" % ((i, arm, L), os.path.basename(f), timing, body.count(MK), len(ids)))
        logs.append(sha(f))
        D[L].append(dict(rnd=i, arm=arm, tps=float(m[9]), marker=int(m[10]), tok=m[11]))
    if got != order:
        err("req: cells %s, expected exactly %s in that order" % (got, order))
    if len(set(logs)) != len(logs):
        err("req: two raw gen logs are identical")
    ok = not errors
    for e in errors:
        print("INVALID " + e)
    print("receipts:", "VALID" if ok else "INVALID (%d problems)" % len(errors))
    print("ident+sha:", "PASS" if ok else "not judged")
    for l in diffs + shas:
        print("  " + l)
    for L in LENS:
        rows = D[L]
        off = [r["tps"] for r in rows if r["arm"] == "off"]
        on = [r["tps"] for r in rows if r["arm"] == "on"]
        if len(off) != 3 or len(on) != 3:
            print("%d: missing cells" % L)
            ok = False
            continue
        toks = len({r["tok"] for r in rows}) == 1
        marks = all(r["marker"] >= 1 for r in rows if r["arm"] == "on") and all(r["marker"] == 0 for r in rows if r["arm"] == "off")
        gain = st.median(on) - st.median(off)
        spread = max(max(off) - min(off), max(on) - min(on))
        good = toks and marks and gain > spread
        ok &= good
        print("%d n %d: tokens equal %s | markers %s | decode off %s on %s tok/s | median %.2f -> %.2f (%+.2f%%), gain %.2f vs larger spread %.2f -> %s"
              % (L, N, toks, marks, sorted(off), sorted(on), st.median(off), st.median(on), 100 * gain / st.median(off), gain, spread, "PASS" if good else "FAIL"))
    import csv, glob
    for f in sorted(glob.glob(os.path.join(o, "ns_1024_*_cuda_gpu_kern_sum.csv"))):
        with open(f) as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            if r["Name"].startswith(("astral_gemm_nvfp4_items", "astral_gemm_q8_0_items")):
                print("%s: %s instances %s avg %.2f us total %.2f ms" % (os.path.basename(f), r["Name"], r["Instances"], float(r["Avg (ns)"]) / 1000, float(r["Total Time (ns)"]) / 1e6))
    print("verdict:", "KEEP" if ok else "NO_BENEFIT" if not errors else "INVALID")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
