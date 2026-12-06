#!/usr/bin/env python3
"""LQ-F04 KernelContract check (v3.0.204): the contracts of kernel_contracts.json against one binary's artifacts and
fresh evidence runs (queue 2026-12-06f). Strict: every contract is judged from the raw run outputs of this queue.

Run-level gates:
  contracts  every contract has the section 8.2 fields, a class C0 / C1 / C2 and known evidence kinds;
  manifest   manifest.json says PASS for this binary (sha256), and every contract symbol is a function of its module's
             sm_89 code with LOCAL 0;
  traces     p1.sqlite and l.sqlite (nsys CUDA traces of this queue) launched kernels, all of them functions of the
             manifest; every launch's static + dynamic shared memory is at most block_smem_optin;
  runs       rcs == "0" and an rc=0 STATUS line for M, H p1, H l, D def and D one.
Per contract (its evidence kinds):
  manifest              (above);
  launch_trace          each symbol launched at least once over the two traces, no must_not_launch symbol launched;
  launch_trace_smem     each launch of the contract's symbols within block_smem_optin (also a run-level gate);
  launch_txn_bitwise    t_l.json, the traced qwen4-txn run on the 6,144-id prompt: only the txn arm, which passed with
                        no differing row and an equal prefill over rounds k = 1..7 (verify launches of 2..8 rows equal
                        single-token steps byte for byte);
  score_groups_bitwise  d_def / d_one, qwen4-gpu dumps of layers 3 and 39 on the same prompt with the default score cap
                        and with --score-bytes 1 (one query per group): same capacity and tmax, no non-finite value, and
                        every dumped file (in, out, attn_in, kept) byte-identical between the two.
Report only: launches, GPU time, max shared memory and registers per contract symbol; manifest resource rows.
usage: kernel_contract_check.py CONTRACTS QUEUE_DIR BINARY --rcs RC [--out FILE]; prints json, then PASS / FAIL.
"""
import hashlib, json, os, re, sqlite3, sys

FIELDS = ("id", "op", "class", "symbols", "must_not_launch", "shapes", "dtypes", "alias", "scratch", "resources", "numerics",
          "phases", "state", "sync", "fallback", "covered", "uncovered", "evidence")
KINDS = {"manifest", "launch_trace", "launch_trace_smem", "launch_txn_bitwise", "score_groups_bitwise"}
TRACES = ("p1", "l")
LABELS = ("M", "H p1", "H l", "D def", "D one")
DUMP = [("L%d.%s" % (l, s)) for l in (3, 39) for s in ("in.f32", "out.f32", "attn_in.f32", "kept.u32")]
DEFAULT_SCORE_BYTES = 32 << 20


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def load(path):
    with open(path) as f:
        return json.load(f)


def trace(path):
    """{kernel: {launches, max_smem, max_static, max_dynamic, max_regs, total_ns}} from an nsys sqlite export."""
    if not os.path.exists(path):
        raise OSError("%s missing" % path)
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(CUPTI_ACTIVITY_KIND_KERNEL)")}
        name = "shortName" if "shortName" in cols else "demangledName"
        q = ("SELECT s.value, COUNT(*), MAX(k.staticSharedMemory + k.dynamicSharedMemory), MAX(k.staticSharedMemory), "
             "MAX(k.dynamicSharedMemory), MAX(k.registersPerThread), SUM(k.end - k.start) FROM CUPTI_ACTIVITY_KIND_KERNEL k "
             "JOIN StringIds s ON s.id = k.%s GROUP BY s.value" % name)
        return {r[0]: {"launches": r[1], "max_smem": r[2], "max_static": r[3], "max_dynamic": r[4], "max_regs": r[5], "total_ns": r[6]}
                for r in con.execute(q)}
    finally:
        con.close()


def merge(ts):
    out = {}
    for t in ts:
        for n, v in t.items():
            o = out.setdefault(n, {"launches": 0, "max_smem": 0, "max_static": 0, "max_dynamic": 0, "max_regs": 0, "total_ns": 0})
            o["launches"] += v["launches"]
            o["total_ns"] += v["total_ns"] or 0
            for k in ("max_smem", "max_static", "max_dynamic", "max_regs"):
                o[k] = max(o[k], v[k] or 0)
    return out


def check_contracts(doc, err):
    cs = doc.get("contracts") if isinstance(doc, dict) else None
    if not isinstance(cs, list) or not cs:
        err.append("no contracts")
        return []
    if not isinstance(doc.get("block_smem_optin"), int) or doc.get("arch") != "sm_89":
        err.append("contracts: arch / block_smem_optin")
    ids = [c.get("id") for c in cs]
    if len(set(ids)) != len(ids):
        err.append("contracts: duplicate ids %s" % ids)
    for c in cs:
        miss = [f for f in FIELDS if f not in c or c[f] in (None, "")]
        if miss:
            err.append("%s: missing fields %s" % (c.get("id"), miss))
        if c.get("class") not in ("C0", "C1", "C2"):
            err.append("%s: class %r" % (c.get("id"), c.get("class")))
        if not set(c.get("evidence") or []) <= KINDS or not c.get("evidence"):
            err.append("%s: evidence %r" % (c.get("id"), c.get("evidence")))
        if not isinstance(c.get("symbols"), dict) or not any(c["symbols"].values()):
            err.append("%s: no symbols" % c.get("id"))
    return cs


def check(contracts_path, q, binary, rcs):
    err = []
    doc = load(contracts_path)
    cs = check_contracts(doc, err)
    limit = doc.get("block_smem_optin") or 0
    try:
        man = load(os.path.join(q, "manifest.json"))
    except (OSError, ValueError) as e:
        man = {}
        err.append("manifest: %r" % e)
    if man.get("verdict") != "PASS":
        err.append("manifest verdict %r" % man.get("verdict"))
    try:
        if man.get("binary_sha256") != sha(binary):
            err.append("manifest names another binary")
    except OSError as e:
        err.append(repr(e))
    funcs = {m: (mod.get("functions") or {}) for m, mod in (man.get("modules") or {}).items()}
    owner = {fn for fs in funcs.values() for fn in fs}
    ts = []
    for t in TRACES:
        try:
            k = trace(os.path.join(q, "%s.sqlite" % t))
        except (OSError, sqlite3.Error) as e:
            err.append("trace %s: %r" % (t, e))
            k = {}
        if not k:
            err.append("trace %s: no kernel launches" % t)
        ts.append(k)
    launched = merge(ts)
    outside = sorted(n for n in launched if n not in owner)
    if outside:
        err.append("launched kernels outside the manifest: %s" % outside)
    over = {n: v["max_smem"] for n, v in launched.items() if v["max_smem"] > limit}
    if over:
        err.append("launches over %d B of shared memory: %s" % (limit, over))
    try:
        with open(os.path.join(q, "STATUS")) as f:
            status = f.read()
    except OSError as e:
        status = ""
        err.append(repr(e))
    for label in LABELS:
        if not re.search(r"^\S+ %s rc=0:" % re.escape(label), status, re.M):
            err.append("no rc=0 STATUS line for %s" % label)
    if rcs != "0":
        err.append("rcs %r" % rcs)
    per, rep = {}, {}
    for c in cs:
        cid, e = c.get("id"), []
        syms = [(m, s) for m, ss in (c.get("symbols") or {}).items() for s in ss]
        ev = set(c.get("evidence") or [])
        for m, s in syms:
            row = funcs.get(m, {}).get(s)
            if row is None:
                e.append("%s.%s not in the manifest" % (m, s))
            elif row.get("LOCAL") != 0:
                e.append("%s.%s LOCAL %r" % (m, s, row.get("LOCAL")))
        if "launch_trace" in ev:
            e += ["%s not launched" % s for _, s in syms if launched.get(s, {}).get("launches", 0) < 1]
            e += ["%s launched (must not be)" % s for s in c.get("must_not_launch") or [] if s in launched]
        if "launch_trace_smem" in ev:
            e += ["%s: %d B of shared memory" % (s, launched[s]["max_smem"]) for _, s in syms if s in launched and launched[s]["max_smem"] > limit]
            e += ["%s not launched" % s for _, s in syms if s not in launched]
        if "launch_txn_bitwise" in ev:
            e += txn_evidence(q)
        if "score_groups_bitwise" in ev:
            e += score_evidence(q)
        per[cid] = {"errors": e, "verdict": "PASS" if not e else "FAIL"}
        rep[cid] = {s: {"launched": launched.get(s), "manifest": funcs.get(m, {}).get(s)} for m, s in syms}
        err += ["%s: %s" % (cid, x) for x in e]
    return {"contracts": per, "errors": err, "report": rep, "binary_sha256": man.get("binary_sha256"),
            "kernels_launched": len(launched), "verdict": "PASS" if not err else "FAIL"}


def txn_evidence(q):
    try:
        t = load(os.path.join(q, "t_l.json"))
    except (OSError, ValueError) as e:
        return ["t_l: %r" % e]
    arms = t.get("arms") or {}
    a = arms.get("txn") or {}
    e = []
    if set(arms) != {"txn"}:
        e.append("t_l arms %s" % sorted(arms))
    if t.get("ok") is not True or a.get("pass") is not True or a.get("rows_differing") != 0 or a.get("prefill_equal") is not True:
        e.append("t_l: the txn arm did not pass")
    ks = {r.get("k") for r in a.get("rounds") or []}
    if ks != set(range(1, 8)):
        e.append("t_l: rounds cover k %s" % sorted(k for k in ks if k is not None))
    if len(t.get("prompt") or []) < 2050:
        e.append("t_l: prompt of %d ids does not reach the sparse path" % len(t.get("prompt") or []))
    return e


def score_evidence(q):
    e = []
    try:
        d, o = load(os.path.join(q, "d_def.json")), load(os.path.join(q, "d_one.json"))
    except (OSError, ValueError) as x:
        return ["dumps: %r" % x]
    if d.get("score_bytes") != DEFAULT_SCORE_BYTES or o.get("score_bytes") != 1:
        e.append("score caps %r / %r" % (d.get("score_bytes"), o.get("score_bytes")))
    for k in ("capacity", "tmax", "tokens", "layers"):
        if d.get(k) != o.get(k):
            e.append("dumps differ in %s" % k)
    if (d.get("tokens") or 0) < 2050 or d.get("layers") != [3, 39]:
        e.append("dumps: %r tokens, layers %r" % (d.get("tokens"), d.get("layers")))
    if d.get("nonfinite") != 0 or o.get("nonfinite") != 0:
        e.append("dumps: non-finite values")
    for s in DUMP:
        a, b = os.path.join(q, "d_def.%s" % s), os.path.join(q, "d_one.%s" % s)
        try:
            if os.path.getsize(a) == 0 or sha(a) != sha(b):
                e.append("%s differs between the score caps" % s)
        except OSError as x:
            e.append("%s: %r" % (s, x))
    return e


def main():
    a = sys.argv[1:]
    opt = {}
    for k in ("--rcs", "--out"):
        if k in a:
            i = a.index(k)
            opt[k] = a[i + 1]
            del a[i:i + 2]
    res = check(a[0], a[1], a[2], opt.get("--rcs"))
    text = json.dumps(res, indent=1, sort_keys=True)
    if "--out" in opt:
        tmp = opt["--out"] + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, opt["--out"])
    print(text)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
