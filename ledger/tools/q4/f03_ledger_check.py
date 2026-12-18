#!/usr/bin/env python3
"""LQ-F03 state ledger on real weights (v3.0.203), strict check of queue 2026-12-06e.

Gates (every run, from its own json; nothing is taken from a summary line):
  ledger     the run's memory.ledger has exactly the expected items (7; 8 with the speculative snapshot), every item's
             planned bytes equal its allocated bytes, ledger_match is true and state_allocated is their sum;
  formula    every allocated item equals the bytes recomputed here from the release constants and the run's own
             capacity / tmax (independent of the Rust ledger);
  R          the three Q4-08 prompts keep the sha256 of runs/q4/gpu_20261205T071812Z for logits, layers, stepwise and
             teacher layers (the ledger code leaves plain launches bit for bit unchanged);
  C          the capacity runs report the capacity asked for and no non-finite value;
  T          the speculative run passes its own gate (txn arm, no differing row) and holds the snapshot;
  runs       rcs == "0" and an rc=0 STATUS line per run.
Report only: memory used at each mark, weights / session deltas, the session's bytes outside the ledger (scratch and
allocator rounding) next to the workspace estimate, nvidia-smi peaks, and the per-token slope between capacities.
usage: f03_ledger_check.py QUEUE_DIR --r8 DIR --rcs RC [--out FILE]; prints json, then PASS / FAIL.
"""
import hashlib, json, os, re, sys

MIB = 1 << 20
SCORE_BYTES = 32 * MIB
# Release constants (Qwen4-35B-A3B, checked by Q4-08 .. Q4-12): QSA layers; f16 values per token and layer for K and V
# (2 (K, V) x 2 heads x 256 = 1,024, the Rust release_plans test's 10,240 values per token over 10 layers); indexer key
# dim; compression; GDN layers, recurrence bytes (32 x 128 x 128 f32), conv channels (2 x 16 x 128 + 32 x 128) x 3 rows;
# PLE history 9 rows x 4 streams x 2048. v3.0.204: the first check counted K and V once (KV = 2 x 256), see 07.
N_QSA, KV, IDX, C = 10, 2 * 2 * 256, 128, 4
N_GDN, GDN_STATE, GDN_CONV = 30, 32 * 128 * 128 * 4, 8192 * 3 * 4
PLE = 9 * 4 * 2048 * 4
SNAPSHOT = N_GDN * (GDN_STATE + GDN_CONV) + PLE
R_FILES = ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")
RUNS = {"r_p1": "R p1", "r_p2": "R p2", "r_p3": "R p3", "c_16384": "C 16384", "c_57344": "C 57344", "t_s": "T s"}


def expected(cap, tmax, snapshot):
    nb = cap // C
    e = {
        "qsa_kv": N_QSA * cap * KV * 2,
        "indexer_block_keys": N_QSA * nb * IDX * 4,
        "gdn_state": N_GDN * GDN_STATE,
        "gdn_conv_tail": N_GDN * GDN_CONV,
        "ple_history": PLE,
        "indexer_raw_ring": N_QSA * min(tmax + C - 1, cap) * IDX * 4,
        "indexer_scores": min(max(SCORE_BYTES // (4 * max(nb, 1)), 1), max(tmax, 1)) * nb * 4,
    }
    if snapshot:
        e["txn_snapshot"] = SNAPSHOT
    return e


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def peak(path):
    try:
        with open(path) as f:
            v = [int(x) for x in f.read().split() if x.isdigit()]
        return max(v) if v else None
    except OSError:
        return None


def check_run(q, run, err):
    try:
        with open(os.path.join(q, run + ".json")) as f:
            j = json.load(f)
    except (OSError, ValueError) as e:
        err.append("%s: %r" % (run, e))
        return None
    m = j.get("memory")
    if not isinstance(m, dict):
        err.append("%s: no memory report" % run)
        return None
    cap = j.get("capacity")
    tmax = j.get("tmax") if run == "t_s" else min(max(len(j.get("tokens") or []), 1), 128)
    snap = run == "t_s"
    exp = expected(cap, tmax, snap) if isinstance(cap, int) and cap > 0 and cap % C == 0 else {}
    if not exp:
        err.append("%s: capacity %r" % (run, cap))
    rows = m.get("ledger") or []
    names = [r.get("name") for r in rows]
    if sorted(names) != sorted(exp):
        err.append("%s: ledger items %s, expected %s" % (run, names, sorted(exp)))
    for r in rows:
        n, p, a = r.get("name"), r.get("planned"), r.get("allocated")
        if p != a:
            err.append("%s: %s planned %s, allocated %s" % (run, n, p, a))
        if n in exp and a != exp[n]:
            err.append("%s: %s allocated %s, recomputed %s" % (run, n, a, exp[n]))
    if m.get("ledger_match") is not True:
        err.append("%s: ledger_match %r" % (run, m.get("ledger_match")))
    if m.get("state_allocated") != sum(r.get("allocated") or 0 for r in rows):
        err.append("%s: state_allocated is not the sum of the items" % run)
    used = {u.get("mark"): u.get("used") for u in m.get("used") or []}
    if set(used) != {"context", "weights", "session", "end"}:
        err.append("%s: memory marks %s" % (run, sorted(used)))
        return j
    st = m.get("state_allocated") or 0
    sess = used["session"] - used["weights"]
    rep = {
        "capacity": cap, "tmax": tmax, "used_mib": {k: round(v / MIB, 1) for k, v in used.items()},
        "weights_delta_mib": round((used["weights"] - used["context"]) / MIB, 1), "weight_bytes_mib": round((m.get("weight_bytes") or 0) / MIB, 1),
        "session_delta_mib": round(sess / MIB, 1), "state_mib": round(st / MIB, 1),
        "session_outside_ledger_mib": round((sess - (st - (SNAPSHOT if snap else 0))) / MIB, 1),
        "workspace_estimate_mib": round((m.get("workspace_estimate") or 0) / MIB, 1),
        "end_minus_session_mib": round((used["end"] - used["session"]) / MIB, 1),
        "nvidia_smi_peak_mib": peak(os.path.join(q, "peak_%s.txt" % run)),
    }
    j["_report"] = rep
    return j


def check(q, r8, rcs):
    err, rep = [], {}
    js = {run: check_run(q, run, err) for run in RUNS}
    for run, j in js.items():
        if j is not None and "_report" in j:
            rep[run] = j.pop("_report")
    for p in ("p1", "p2", "p3"):
        for e in R_FILES:
            a, b = os.path.join(q, "r_%s.%s" % (p, e)), os.path.join(r8, "%s.%s" % (p, e))
            try:
                if sha(a) != sha(b):
                    err.append("R %s %s: sha256 differs from %s" % (p, e, r8))
            except OSError as x:
                err.append("R %s %s: %r" % (p, e, x))
    for run, want in (("c_16384", 16384), ("c_57344", 57344)):
        j = js.get(run)
        if j is not None:
            if j.get("capacity") != want:
                err.append("%s: capacity %r" % (run, j.get("capacity")))
            nf = j.get("nonfinite")
            if not isinstance(nf, dict) or any(v != 0 for v in nf.values()):
                err.append("%s: non-finite %r" % (run, nf))
    t = js.get("t_s")
    if t is not None:
        arm = (t.get("arms") or {}).get("txn") or {}
        if t.get("ok") is not True or arm.get("pass") is not True or arm.get("rows_differing") != 0 or set(t.get("arms") or {}) != {"txn"}:
            err.append("t_s: speculative run did not pass (ok %r, arms %s)" % (t.get("ok"), sorted(t.get("arms") or {})))
    try:
        with open(os.path.join(q, "STATUS")) as f:
            status = f.read()
    except OSError as e:
        status = ""
        err.append(repr(e))
    for run, label in RUNS.items():
        if not re.search(r"^\S+ %s rc=0:" % re.escape(label), status, re.M):
            err.append("no rc=0 STATUS line for %s" % label)
    if rcs != "0":
        err.append("rcs %r" % rcs)
    c16, c57 = rep.get("c_16384"), rep.get("c_57344")
    if c16 and c57:
        rep["slope_bytes_per_token"] = {
            "session_delta": round((c57["session_delta_mib"] - c16["session_delta_mib"]) * MIB / (57344 - 16384), 1),
            "state": round((c57["state_mib"] - c16["state_mib"]) * MIB / (57344 - 16384), 1),
        }
    return {"errors": err, "report": rep, "verdict": "PASS" if not err else "FAIL"}


def main():
    a = sys.argv[1:]
    opt = {}
    for k in ("--r8", "--rcs", "--out"):
        if k in a:
            i = a.index(k)
            opt[k] = a[i + 1]
            del a[i:i + 2]
    res = check(a[0], opt["--r8"], opt["--rcs"])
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
