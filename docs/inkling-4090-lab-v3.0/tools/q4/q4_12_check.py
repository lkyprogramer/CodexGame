#!/usr/bin/env python3
"""Q4-12 device state transaction (queue 2026-12-06c, v3.0.200): strict check from the raw rows, prompt by prompt.

Per prompt (s: Q4-08 p2, 26 ids; l: the Q4-09b prompt, 6,144 ids, so every step runs the sparse QSA path) one
`astral qwen4-txn` run wrote <p>.json, <p>.ref.f32 (prefill logits, then each plain greedy step's) and, per arm,
<p>.<arm>.rows.f32 (rows 0..j of every verify, then the tail steps). Everything is recomputed here:
  reference  rows finite, [rows][VOCAB] f32; g[i] = argmax of row i (first maximum) equals the receipt's tokens;
  plan       rounds (k, k // 2, rollback) then (k, j, commit) for j = 0..k, k = 1..KMAX; each round's boundary is
             prompt + q, its tokens are g[q] then g[q + i], except draft j + 1 = the second choice of row q + j + 1
             (the largest logit at another index); a commit moves q by j + 1, a rollback keeps it;
  txn arm    every stored row equals its reference row byte for byte (verify row i <-> reference row q + 1 + i, tail
             step t <-> reference row q + 1), so the greedy acceptance read from the rows is j and the bonus token is
             g[q + j + 1]; receipt flags, accepted, bonus and boundaries equal the recomputed values; prefill equal;
  coverage   every (k, j) committed; KMAX rollbacks; commits that drop a block the verify completed (stale block key)
             and rollbacks that do; boundaries in all c residues; prompt l only on the sparse path (boundary > 2,050);
  faults     gdn, ple and replay each differ from the reference in at least one stored row (the check catches them);
  regression R: Q4-08's three prompts through qwen4-gpu (teacher, 32 greedy steps) give files with the sha256 of
             runs/q4/gpu_20261205T071812Z (the transaction code leaves plain launches bit for bit unchanged);
  runs       rcs == "0" and an rc=0 line per run in STATUS.
Report only: verify and commit (restore + replay) times per k against the plain step time.
usage: q4_12_check.py QUEUE_DIR --r8 DIR --rcs N [--out FILE]; prints the json, then PASS or FAIL.
"""
import array, hashlib, json, os, re, statistics, sys

VOCAB = 248320
KMAX, TAIL, C = 7, 8, 4
PROMPTS = {"s": 26, "l": 6144}
ARMS = {"txn": "None", "gdn": "SkipGdnRestore", "ple": "SkipPleRestore", "replay": "SkipReplay"}
R_FILES = ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")
SPARSE_FROM = 2050


def jload(path):
    with open(path) as f:
        return json.load(f)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def rows_of(path, n):
    """Yields n rows of VOCAB f32 as (bytes, array)."""
    with open(path, "rb") as f:
        for _ in range(n):
            b = f.read(4 * VOCAB)
            if len(b) != 4 * VOCAB:
                raise ValueError("%s: short row" % path)
            a = array.array("f")
            a.frombytes(b)
            yield b, a


def argmax(a):
    return max(range(len(a)), key=a.__getitem__)


def second(a):
    m = argmax(a)
    return max((i for i in range(len(a)) if i != m), key=a.__getitem__)


def finite(a):
    return all(x == x and x not in (float("inf"), float("-inf")) for x in a)


def plan():
    out = []
    for k in range(1, KMAX + 1):
        out.append((k, k // 2, True))
        out.extend((k, j, False) for j in range(k + 1))
    return out


def completes_block(lo, hi):
    """Some position in [lo, hi] ends a block of C."""
    return lo <= hi and any(p % C == C - 1 for p in range(lo, hi + 1))


def check_prompt(q, p, ids):
    errs, info = [], {}
    try:
        j = jload(os.path.join(q, p + ".json"))
    except (OSError, ValueError) as e:
        return ["receipt: %r" % e], info
    n = len(ids)
    if j.get("prompt") != ids or n != PROMPTS[p]:
        errs.append("prompt differs from the ids file (%d ids)" % n)
    if j.get("kmax") != KMAX or j.get("tail") != TAIL or sorted(j.get("arms", {})) != sorted(ARMS):
        errs.append("kmax / tail / arms: %r %r %r" % (j.get("kmax"), j.get("tail"), sorted(j.get("arms", {}))))
        return errs, info
    rp = os.path.join(q, p + ".ref.f32")
    nref = j["reference"]["rows"]
    if not os.path.exists(rp) or os.path.getsize(rp) != nref * 4 * VOCAB:
        return errs + ["reference file size"], info
    ref, g = [], []
    for b, a in rows_of(rp, nref):
        if not finite(a):
            errs.append("reference row %d not finite" % len(ref))
        ref.append(b)
        g.append(argmax(a))
    if g != j["reference"]["tokens"]:
        errs.append("reference tokens differ from the argmax of the reference rows")
    sec = {}

    def second_of(i):
        if i not in sec:
            a = array.array("f")
            a.frombytes(ref[i])
            sec[i] = second(a)
        return sec[i]

    pl = plan()
    stored = sum(jj + 1 for _, jj, _ in pl) + TAIL
    info["arms"] = {}
    for arm, fault in ARMS.items():
        aj = j["arms"][arm]
        ae, cov = [], {"pairs": set(), "rollbacks": 0, "stale_commit": 0, "stale_rollback": 0, "residues": set(), "min_start": None}
        path = os.path.join(q, "%s.%s.rows.f32" % (p, arm))
        if aj.get("fault") != fault or len(aj.get("rounds", [])) != len(pl) or len(aj.get("tail_equal", [])) != TAIL:
            info["arms"][arm] = {"errors": ["receipt shape (fault %r, %d rounds)" % (aj.get("fault"), len(aj.get("rounds", [])))]}
            errs.append("%s: receipt shape" % arm)
            continue
        if not os.path.exists(path) or os.path.getsize(path) != stored * 4 * VOCAB:
            info["arms"][arm] = {"errors": ["rows file size"]}
            errs.append("%s: rows file size" % arm)
            continue
        it = rows_of(path, stored)
        qq, differ, nonfinite, accept_ok, times = 0, 0, 0, True, {}
        for (k, jj, rb), r in zip(pl, aj["rounds"]):
            start = n + qq
            toks = [g[qq]] + [second_of(qq + i) if i == jj + 1 else g[qq + i] for i in range(1, k + 1)]
            if (r["k"], r["j"], r["rollback"], r["start"], r["tokens"]) != (k, jj, rb, start, toks):
                ae.append("round k=%d j=%d: receipt k / j / rollback / start / tokens differ from the plan" % (k, jj))
            eq, acc, rows = [], 0, []
            for i in range(jj + 1):
                b, a = next(it)
                rows.append(a)
                eq.append(b == ref[qq + 1 + i])
                nonfinite += not finite(a)
            while acc <= jj and acc < k and argmax(rows[acc]) == toks[acc + 1]:
                acc += 1
            differ += eq.count(False)
            if eq != r["rows_equal"]:
                ae.append("round k=%d j=%d start %d: receipt row flags differ from the bytes" % (k, jj, start))
            if arm == "txn":
                bonus = argmax(rows[jj])
                if acc != jj or r["accepted"] != jj or bonus != g[qq + jj + 1] or r["bonus"] != bonus:
                    accept_ok = False
                    ae.append("round k=%d j=%d start %d: accepted %d (receipt %d), bonus %d vs %d" % (k, jj, start, acc, r["accepted"], bonus, g[qq + jj + 1]))
            want_end = start if rb else start + jj + 1
            if r["committed"] != want_end:
                ae.append("round k=%d j=%d: boundary %d after the round, expected %d" % (k, jj, r["committed"], want_end))
            times.setdefault(k, {"verify_ms": [], "commit_ms": [], "rollback_ms": []})
            times[k]["verify_ms"].append(r["verify_ms"])
            times[k]["rollback_ms" if rb else "commit_ms"].append(r["commit_ms"])
            cov["residues"].add(start % C)
            cov["min_start"] = start if cov["min_start"] is None else min(cov["min_start"], start)
            if rb:
                cov["rollbacks"] += 1
                cov["stale_rollback"] += completes_block(start, start + k)
            else:
                cov["pairs"].add((k, jj))
                cov["stale_commit"] += completes_block(start + jj + 1, start + k)
                qq += jj + 1
        tail_eq = []
        for t in range(TAIL):
            b, a = next(it)
            tail_eq.append(b == ref[qq + 1])
            nonfinite += not finite(a)
            qq += 1
        differ += tail_eq.count(False)
        if tail_eq != aj["tail_equal"] or differ != aj.get("rows_differing") or aj.get("end") != n + qq:
            ae.append("tail flags / differing count / end boundary differ from the receipt")
        if nonfinite:
            ae.append("%d non-finite rows" % nonfinite)
        if arm == "txn":
            if differ or not aj.get("prefill_equal") or not accept_ok:
                ae.append("%d stored rows differ from the reference%s" % (differ, "" if aj.get("prefill_equal") else ", prefill differs"))
            want_pairs = {(k, jj) for k in range(1, KMAX + 1) for jj in range(k + 1)}
            if cov["pairs"] != want_pairs or cov["rollbacks"] != KMAX or not cov["stale_commit"] or not cov["stale_rollback"] or cov["residues"] != set(range(C)):
                ae.append("coverage %r" % {k: (sorted(v) if isinstance(v, set) else v) for k, v in cov.items() if k != "pairs"})
            if p == "l" and cov["min_start"] <= SPARSE_FROM:
                ae.append("prompt l reaches the dense range (boundary %d)" % cov["min_start"])
        elif differ == 0:
            ae.append("fault %s not caught: every stored row equals the reference" % fault)
        info["arms"][arm] = {"errors": ae, "rows_differing": differ, "stale_commit": cov["stale_commit"], "stale_rollback": cov["stale_rollback"],
                             "residues": sorted(cov["residues"]), "min_start": cov["min_start"],
                             "first_differing_round": next((i for i, r in enumerate(aj["rounds"]) if not all(r["rows_equal"])), None),
                             "times_median_ms": {k: {m: statistics.median(v) for m, v in d.items() if v} for k, d in sorted(times.items())}}
        errs += ["%s: %s" % (arm, e) for e in ae]
    info["step_ms"] = 1e3 * j["reference"]["step_seconds"]
    info["snapshot_bytes"] = j.get("snapshot_bytes")
    info["sha256"] = {f: sha(os.path.join(q, f)) for f in sorted(os.listdir(q)) if f.startswith(p + ".") and f.endswith(".f32")}
    return errs, info


def check(q, r8, rcs):
    res = {"prompts": {}, "regression": {}}
    ok = rcs == "0"
    for p in PROMPTS:
        try:
            with open(os.path.join(q, p + ".ids")) as f:
                ids = [int(x) for x in f.read().split()]
        except (OSError, ValueError) as e:
            res["prompts"][p] = {"errors": ["ids: %r" % e]}
            ok = False
            continue
        errs, info = check_prompt(q, p, ids)
        res["prompts"][p] = {"errors": errs, **info}
        ok &= not errs
    for p in ("p1", "p2", "p3"):
        for e in R_FILES:
            a, b = os.path.join(q, "r_%s.%s" % (p, e)), os.path.join(r8, "%s.%s" % (p, e))
            pair = [sha(a) if os.path.exists(a) else None, sha(b) if os.path.exists(b) else None]
            res["regression"]["%s.%s" % (p, e)] = pair
            ok &= pair[0] is not None and pair[0] == pair[1]
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" (R p[123]|T [sl]) rc=(\d+)", st)
    want = sorted(["R p1", "R p2", "R p3", "T s", "T l"])
    runs_ok = sorted(x for x, _ in lines) == want and all(c == "0" for _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--r8", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--r8"], opt.get("--rcs", ""))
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
