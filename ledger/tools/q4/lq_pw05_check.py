#!/usr/bin/env python3
"""LQ-PW05 state-only commit (queue 2026-12-06m, v3.0.217): strict check.

F = fork (CommitMode::StateOnly: a verify records, per GDN visit, the qkvz and a / b rows and, per PLE visit, the conv
input rows; a partly accepted step restores the snapshot and redoes only the in-place state updates of the kept rows;
ASTRAL_STATE_COMMIT=1 or qwen4-txn --state-commit; fault arms overrun and hist). A C0 change (v3.0.212): every output
bit must equal the replay's, only the time may change.
  kernel       K_selftest.log: no FAIL line, some PASS lines
  transaction  X_<plan>/<p> (qwen4-txn --state-commit --tail 64; plan b: the trunk, t2 / t3: --loop --passes T; p: s
               (Q4-08 p2) and l (the Q4-09b prompt, on the sparse QSA path)): q4_12_check's per-prompt check with TAIL
               64 and the arms txn, gdn, ple, replay, overrun, hist (plus pass on t2 / t3): the txn arm equals the
               token-by-token reference byte for byte in every verify row and in 64 tail steps, the coverage holds,
               every fault arm differs somewhere. Receipt: commit_mode StateOnly, record_bytes > 0, ledger_match (the
               ledger has txn_record, planned == allocated), visits 40 / 56 / 72
  replay       Y_<plan>/<p>: the same in replay mode, arm txn only: q4_12's check, commit_mode Replay, and its txn rows
               file has the sha256 of X's (full replay, state-only and token-by-token agree byte for byte)
  regression   R_<p> (p1..p3, qwen4-gpu --teacher --generate 32 under ASTRAL_STATE_COMMIT=1): R8's sha256
  output       S_<p>_<arm>_r<k> (qwen4-spec --n 192; p a1 a2 a3 l; arm replay = ASTRAL_STATE_COMMIT=0, state = 1; k 1..5):
               commit_mode the arm's, gemv_shared [8, 2048]; plain tokens == Q4-13's; spec tokens == plain; the rounds'
               (pos, anchor, drafts, accepted, bonus) == Q4-13's
  speed        per prompt and round: gain = 1 - t(state, k) / t(replay, k), t = spec decode_ms / plain steps (returned
               tokens); the median over the 5 rounds >= GAIN (3%, the C0 gate) on every prompt
  runs         rcs == "0", one rc=0 line per run in STATUS
Verdict: PASS when kernel, transaction, replay, regression, output and runs hold and speed passes; NO_BENEFIT when only
speed fails; FAIL otherwise.
Report only: per prompt and arm the medians of plain and spec ms per returned token, spec / plain, the per-round draft /
verify / commit medians; per plan and prompt the commit times per k in both modes; record bytes; run peaks.
usage: lq_pw05_check.py QUEUE_DIR --r8 DIR --q13 DIR --rcs N [--out FILE]; prints the json, then PASS, NO_BENEFIT or
FAIL.
"""
import json, os, re, statistics, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q4_12_check as q12  # noqa: E402
import lq_pw04_check as pw4  # noqa: E402

TAIL = 64
PLANS = {"b": 40, "t2": 56, "t3": 72}
X_ARMS = {"txn": "None", "gdn": "SkipGdnRestore", "ple": "SkipPleRestore", "replay": "SkipReplay", "overrun": "StateOverrun", "hist": "SkipPleHistory"}
LOOP_ARMS = dict(X_ARMS, **{"pass": "SkipExtraPassRestore"})
ARMS = {"replay": "Replay", "state": "StateOnly"}
SHARED = [8, 2048]
ROUNDS = 5
GAIN = 0.03


def run_names():
    names = ["K selftest"] + ["%s %s %s" % (m, pl, p) for m in ("X", "Y") for pl in PLANS for p in q12.PROMPTS] + ["R %s" % p for p in pw4.R_PROMPTS]
    names += ["S %s %s r%d" % (p, a, k) for k in range(1, ROUNDS + 1) for p in pw4.PROMPTS for a in ARMS]
    return names


def txn(q, mode, plan, p, arms):
    """q4_12_check's per-prompt check of <mode>_<plan>/<p> with TAIL and arms, plus the receipt facts."""
    d = os.path.join(q, "%s_%s" % (mode, plan))
    try:
        with open(os.path.join(d, p + ".ids")) as f:
            ids = [int(x) for x in f.read().split()]
        j = q12.jload(os.path.join(d, p + ".json"))
    except (OSError, ValueError) as e:
        return ["receipt: %r" % e], {}
    saved = (q12.ARMS, q12.TAIL)
    q12.ARMS, q12.TAIL = arms, TAIL
    try:
        errs, info = q12.check_prompt(d, p, ids)
    finally:
        q12.ARMS, q12.TAIL = saved
    want = "StateOnly" if mode == "X" else "Replay"
    if j.get("commit_mode") != want:
        errs.append("commit_mode %r, want %s" % (j.get("commit_mode"), want))
    if mode == "X" and not (isinstance(j.get("record_bytes"), int) and j["record_bytes"] > 0):
        errs.append("record_bytes %r" % j.get("record_bytes"))
    mem = j.get("memory") or {}
    if mem.get("ledger_match") is not True:
        errs.append("ledger_match is not true")
    led = {x.get("name"): x for x in mem.get("ledger") or []}
    if mode == "X" and (led.get("txn_record") or {}).get("planned") != j.get("record_bytes"):
        errs.append("ledger txn_record %r, record_bytes %r" % (led.get("txn_record"), j.get("record_bytes")))
    passes = (j.get("loop") or {}).get("passes") if j.get("loop") else None
    if j.get("visits") != PLANS[plan] or passes != (None if plan == "b" else int(plan[1])):
        errs.append("plan receipt: visits %r, passes %r" % (j.get("visits"), passes))
    info["record_bytes"] = j.get("record_bytes")
    return errs, info


def check_txn(q):
    errs, res = [], {}
    for plan in PLANS:
        for p in q12.PROMPTS:
            arms = X_ARMS if plan == "b" else LOOP_ARMS
            e1, i1 = txn(q, "X", plan, p, arms)
            e2, i2 = txn(q, "Y", plan, p, {"txn": "None"})
            a = os.path.join(q, "X_%s" % plan, "%s.txn.rows.f32" % p)
            b = os.path.join(q, "Y_%s" % plan, "%s.txn.rows.f32" % p)
            try:
                same = pw4.sha(a) == pw4.sha(b)
            except OSError:
                same = False
            if not same:
                e2.append("the replay's txn rows are not the state-only's")
            key = "%s_%s" % (plan, p)
            errs += ["X %s: %s" % (key, e) for e in e1] + ["Y %s: %s" % (key, e) for e in e2]
            commit = lambda info: {k: v.get("commit_ms") for k, v in (((info.get("arms") or {}).get("txn") or {}).get("times_median_ms") or {}).items()}
            res[key] = {"x_errors": e1, "y_errors": e2, "record_bytes": i1.get("record_bytes"), "commit_ms_state": commit(i1), "commit_ms_replay": commit(i2),
                        "fault_rows_differing": {a2: x.get("rows_differing") for a2, x in (i1.get("arms") or {}).items() if a2 != "txn"},
                        "sha256": i1.get("sha256")}
    return errs, res


def check_regression(q, r8):
    errs, shas = [], {}
    for p in pw4.R_PROMPTS:
        for f in pw4.R_FILES:
            a, b = os.path.join(q, "R_%s.%s" % (p, f)), os.path.join(r8, "%s.%s" % (p, f))
            try:
                x, y = pw4.sha(a), pw4.sha(b)
            except OSError as e:
                errs.append("R %s %s: %s" % (p, f, e))
                continue
            shas["%s.%s" % (p, f)] = x
            if x != y:
                errs.append("R %s %s: sha256 %s, R8 %s" % (p, f, x[:16], y[:16]))
    return errs, shas


def check_prompt(q, q13, p):
    errs, t, rep = [], {a: {} for a in ARMS}, {a: {"plain": [], "spec": [], "prefill": [], "draft": [], "verify": [], "commit": []} for a in ARMS}
    try:
        ref = pw4.jload(os.path.join(q13, "S_%s.json" % p))
    except (OSError, ValueError) as e:
        return ["Q4-13 S_%s: %s" % (p, e)], t, rep
    want, want_rounds = ref["plain"]["tokens"], pw4.rounds_of(ref["spec"])
    for k in range(1, ROUNDS + 1):
        for a, mode in ARMS.items():
            name = "S_%s_%s_r%d" % (p, a, k)
            try:
                j = pw4.jload(os.path.join(q, name + ".json"))
            except (OSError, ValueError) as e:
                errs.append("%s: %s" % (name, e))
                continue
            pl, sp = j.get("plain") or {}, j.get("spec") or {}
            if j.get("commit_mode") != mode or j.get("gemv_shared") != SHARED:
                errs.append("%s: commit_mode %r, gemv_shared %r" % (name, j.get("commit_mode"), j.get("gemv_shared")))
            if pl.get("tokens") != want or len(want) != pw4.N:
                errs.append("%s: plain tokens differ from Q4-13's" % name)
            if sp.get("tokens") != pl.get("tokens"):
                errs.append("%s: spec tokens differ from plain" % name)
            if pw4.rounds_of(sp) != want_rounds:
                errs.append("%s: rounds differ from Q4-13's" % name)
            steps = pl.get("steps")
            if steps != pw4.N - 1:
                errs.append("%s: plain steps %r" % (name, steps))
                continue
            t[a][k] = sp["decode_ms"] / steps
            r = rep[a]
            r["plain"].append(pl["decode_ms"] / steps)
            r["spec"].append(t[a][k])
            r["prefill"].append(sp.get("prefill_ms"))
            for x in ("draft", "verify", "commit"):
                v = [rd.get(x + "_ms") for rd in sp.get("rounds") or [] if isinstance(rd.get(x + "_ms"), (int, float))]
                if v:
                    r[x].append(statistics.median(v))
    return errs, t, rep


def check(q, r8, q13, rcs):
    res = {"thresholds": {"gain": GAIN, "tail": TAIL, "rounds": ROUNDS}}
    st = pw4.text(os.path.join(q, "K_selftest.log"))
    kerr = (["selftest: FAIL lines"] if re.search(r"^FAIL", st, re.M) else []) + ([] if re.search(r"^PASS", st, re.M) else ["selftest: no PASS line"])
    xerr, res["transaction"] = check_txn(q)
    rerr, res["r_sha256"] = check_regression(q, r8)
    oerr, gains, report = [], {}, {}
    for p in pw4.PROMPTS:
        e, t, rep = check_prompt(q, q13, p)
        oerr += e
        report[p] = {a: {"plain_ms_per_token": pw4.med(r["plain"]), "spec_ms_per_token": pw4.med(r["spec"]), "prefill_ms": pw4.med(r["prefill"]),
                         "draft_ms": pw4.med(r["draft"]), "verify_ms": pw4.med(r["verify"]), "commit_ms": pw4.med(r["commit"])} for a, r in rep.items()}
        for a in report[p]:
            x = report[p][a]
            x["spec_vs_plain"] = x["plain_ms_per_token"] / x["spec_ms_per_token"] if x["plain_ms_per_token"] and x["spec_ms_per_token"] else None
        g = [1 - t["state"][k] / t["replay"][k] for k in range(1, ROUNDS + 1) if k in t["state"] and k in t["replay"]]
        gains[p] = {"per_round": g, "median": statistics.median(g) if len(g) == ROUNDS else None}
    speed = all((gains[p]["median"] if gains[p]["median"] is not None else -1) >= GAIN for p in pw4.PROMPTS)
    sts = pw4.text(os.path.join(q, "STATUS"))
    lines = re.findall(r" (K selftest|[XY] (?:b|t2|t3) [sl]|R p\d|S \w+ \w+ r\d) rc=(\d+)", sts)
    peaks = dict(re.findall(r" ([XYS] [\w ]+?) rc=0 peak (\d+) MiB", sts))
    runs_ok = rcs == "0" and sorted(x for x, _ in lines) == sorted(run_names()) and all(v == "0" for _, v in lines)
    res.update({"errors": {"kernel": kerr, "transaction": xerr, "regression": rerr, "output": oerr}, "gains": gains, "report": report, "speed_pass": speed,
                "peak_mib": peaks, "runs": {"rcs": rcs, "lines": len(lines), "want": len(run_names()), "nonzero": [x for x, v in lines if v != "0"], "ok": runs_ok}})
    exact = not kerr and not xerr and not rerr and not oerr and runs_ok
    res["verdict"] = ("PASS" if speed else "NO_BENEFIT") if exact else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--r8", "--q13", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--r8"], opt["--q13"], opt.get("--rcs", ""))
    text = json.dumps(res, indent=1, sort_keys=True, default=str)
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
