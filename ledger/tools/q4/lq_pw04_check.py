#!/usr/bin/env python3
"""LQ-PW04 shared-matrix BF16 GEMV (queue 2026-12-06k, v3.0.214): strict check.

F = fork (gemv.cu astral_gemv_bf16_x2 / x4 / x8, Gemv::set_shared_rows, ASTRAL_SHARED_ROWS=B:min_n; qwen4-gpu and
qwen4-spec record the setting as gemv_shared). A C0 change (v3.0.212): every output bit must equal the warp-per-row
kernel's, only the time may change.
  kernel      K_selftest.log: no FAIL line, the 12 "astral_gemv_bf16_x (shared rows)" cases and the launch-invariant case
              PASS; K_kb<s>.log (kbench bf16-shared on the LM head, 248320 x 2048, s = 2, 3, 5, 8 slots, B 8): "bitwise
              true" and "CHECKS PASS"
  regression  R_<p>.json (p1..p3, qwen4-gpu --teacher --generate 32 under ASTRAL_SHARED_ROWS=8:0, every eligible BF16
              matrix shared): gemv_shared == [8, 0]; logits / layers / stepwise / teacher.layers .f32 keep R8's sha256
  output      S_<p>_<arm>_r<k>.json (qwen4-spec --n 192; p in a1 a2 a3 l; arm off, 4096 = 8:4096, 2048 = 8:2048; k 1..5):
              gemv_shared is the arm's; plain tokens == Q4-13's S_<p> plain tokens; spec tokens == plain tokens; the
              rounds' (pos, anchor, drafts, accepted, bonus) == Q4-13's S_<p> rounds
  speed       per prompt, arm a != off and round k: gain = 1 - t(a, k) / t(off, k), t = spec decode_ms / plain steps (the
              returned tokens, v3.0.212); an arm passes when its median gain over the rounds is >= GAIN (3%, the C0
              gate) on every prompt
  runs        rcs == "0" and one rc=0 line per run in STATUS
Verdict: PASS when kernel, regression, output and runs hold and some arm passes speed; NO_BENEFIT when only speed fails;
FAIL otherwise. The default named: of the passing arms the lowest geometric mean over the prompts of the median t; arms
within TIE (1%) of the best count as tied and the largest min_n among them wins (fewer matrices change kernel).
Report only: per prompt and arm the medians of plain and spec ms per returned token, the spec / plain multiple, prefill
ms, and the per-round draft / verify / commit medians.
usage: lq_pw04_check.py QUEUE_DIR --r8 DIR --q13 DIR --rcs N [--out FILE]; prints the json, then PASS, NO_BENEFIT or FAIL.
"""
import hashlib, json, math, os, re, statistics, sys

N = 192
PROMPTS = ("a1", "a2", "a3", "l")
ARMS = {"off": [1, 0], "4096": [8, 4096], "2048": [8, 2048]}
ROUNDS = 5
SLOTS = (2, 3, 5, 8)
R_PROMPTS = ("p1", "p2", "p3")
R_FILES = ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")
SHARED_CASES = 12
GAIN, TIE = 0.03, 0.01
ROUND_KEYS = ("pos", "anchor", "drafts", "accepted", "bonus")


def jload(path):
    with open(path) as f:
        return json.load(f)


def text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def run_names():
    names = ["K selftest"] + ["K kb%d" % s for s in SLOTS] + ["R %s" % p for p in R_PROMPTS]
    names += ["S %s %s r%d" % (p, a, k) for k in range(1, ROUNDS + 1) for p in PROMPTS for a in ARMS]
    return names


def check_kernel(q):
    errs = []
    st = text(os.path.join(q, "K_selftest.log"))
    if re.search(r"^FAIL", st, re.M):
        errs.append("selftest: FAIL lines")
    shared = re.findall(r"^(PASS|FAIL)\s+astral_gemv_bf16_x \(shared rows\)", st, re.M)
    if shared.count("PASS") != SHARED_CASES or len(shared) != SHARED_CASES:
        errs.append("selftest: %d shared-rows cases, %d PASS (want %d)" % (len(shared), shared.count("PASS"), SHARED_CASES))
    if not re.search(r"^PASS\s+astral_gemv_bf16 \(launch-invariant\)", st, re.M):
        errs.append("selftest: the launch-invariant case did not pass")
    kb = {}
    for s in SLOTS:
        t = text(os.path.join(q, "K_kb%d.log" % s))
        if not re.search(r"slots%d B8: bitwise true .*CHECKS PASS" % s, t):
            errs.append("kbench %d slots: not bitwise / CHECKS PASS" % s)
        m = re.findall(r"^\s+(base|shared)\s+([0-9.]+) us", t, re.M)
        kb[s] = {k: float(v) for k, v in m}
    return errs, kb


def check_regression(q, r8):
    errs, shas = [], {}
    for p in R_PROMPTS:
        try:
            j = jload(os.path.join(q, "R_%s.json" % p))
        except (OSError, ValueError) as e:
            errs.append("R %s: %s" % (p, e))
            continue
        if j.get("gemv_shared") != [8, 0]:
            errs.append("R %s: gemv_shared %r" % (p, j.get("gemv_shared")))
        for f in R_FILES:
            a, b = os.path.join(q, "R_%s.%s" % (p, f)), os.path.join(r8, "%s.%s" % (p, f))
            try:
                x, y = sha(a), sha(b)
            except OSError as e:
                errs.append("R %s %s: %s" % (p, f, e))
                continue
            shas["%s.%s" % (p, f)] = x
            if x != y:
                errs.append("R %s %s: sha256 %s, R8 %s" % (p, f, x[:16], y[:16]))
    return errs, shas


def rounds_of(spec):
    return [[rd.get(k) for k in ROUND_KEYS] for rd in spec.get("rounds") or []]


def check_prompt(q, q13, p):
    errs, t, rep = [], {a: {} for a in ARMS}, {a: {"plain": [], "spec": [], "prefill": [], "draft": [], "verify": [], "commit": []} for a in ARMS}
    try:
        ref = jload(os.path.join(q13, "S_%s.json" % p))
    except (OSError, ValueError) as e:
        return ["Q4-13 S_%s: %s" % (p, e)], t, rep
    want, want_rounds = ref["plain"]["tokens"], rounds_of(ref["spec"])
    for k in range(1, ROUNDS + 1):
        for a, setting in ARMS.items():
            name = "S_%s_%s_r%d" % (p, a, k)
            try:
                j = jload(os.path.join(q, name + ".json"))
            except (OSError, ValueError) as e:
                errs.append("%s: %s" % (name, e))
                continue
            pl, sp = j.get("plain") or {}, j.get("spec") or {}
            if j.get("gemv_shared") != setting:
                errs.append("%s: gemv_shared %r, want %r" % (name, j.get("gemv_shared"), setting))
            if pl.get("tokens") != want or len(want) != N:
                errs.append("%s: plain tokens differ from Q4-13's" % name)
            if sp.get("tokens") != pl.get("tokens"):
                errs.append("%s: spec tokens differ from plain" % name)
            if rounds_of(sp) != want_rounds:
                errs.append("%s: rounds differ from Q4-13's" % name)
            steps = pl.get("steps")
            if steps != N - 1:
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


def med(v):
    v = [x for x in v if isinstance(x, (int, float))]
    return statistics.median(v) if v else None


def check(q, r8, q13, rcs):
    res = {}
    kerr, res["kbench_us"] = check_kernel(q)
    rerr, res["r_sha256"] = check_regression(q, r8)
    oerr, gains, report, times = [], {}, {}, {}
    for p in PROMPTS:
        e, t, rep = check_prompt(q, q13, p)
        oerr += e
        times[p] = t
        report[p] = {a: {"plain_ms_per_token": med(r["plain"]), "spec_ms_per_token": med(r["spec"]), "prefill_ms": med(r["prefill"]),
                         "draft_ms": med(r["draft"]), "verify_ms": med(r["verify"]), "commit_ms": med(r["commit"])} for a, r in rep.items()}
        for a in report[p]:
            x = report[p][a]
            x["spec_vs_plain"] = x["plain_ms_per_token"] / x["spec_ms_per_token"] if x["plain_ms_per_token"] and x["spec_ms_per_token"] else None
        gains[p] = {}
        for a in ARMS:
            if a == "off":
                continue
            g = [1 - t[a][k] / t["off"][k] for k in range(1, ROUNDS + 1) if k in t[a] and k in t["off"]]
            gains[p][a] = {"per_round": g, "median": statistics.median(g) if len(g) == ROUNDS else None}
    passing = [a for a in ARMS if a != "off" and all((gains[p][a]["median"] or -1) >= GAIN for p in PROMPTS)]
    geo = {}
    for a in ARMS:
        v = [report[p][a]["spec_ms_per_token"] for p in PROMPTS]
        geo[a] = math.exp(sum(math.log(x) for x in v) / len(v)) if all(v) else None
    default = None
    if passing:
        best = min(geo[a] for a in passing)
        tied = [a for a in passing if geo[a] <= best * (1 + TIE)]
        default = max(tied, key=lambda a: ARMS[a][1])
    st = text(os.path.join(q, "STATUS"))
    lines = re.findall(r" ((?:K selftest|K kb\d|R p\d|S \w+ \w+ r\d)) rc=(\d+)", st)
    runs_ok = rcs == "0" and sorted(x for x, _ in lines) == sorted(run_names()) and all(v == "0" for _, v in lines)
    res.update({"errors": {"kernel": kerr, "regression": rerr, "output": oerr}, "gains": gains, "report": report, "geomean_spec_ms": geo,
                "passing_arms": passing, "default": default and "8:%s" % default,
                "runs": {"rcs": rcs, "lines": len(lines), "want": len(run_names()), "nonzero": [x for x, v in lines if v != "0"], "ok": runs_ok}})
    exact = not kerr and not rerr and not oerr and runs_ok
    res["verdict"] = ("PASS" if passing else "NO_BENEFIT") if exact else "FAIL"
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
    out = json.dumps(res, indent=1, sort_keys=True)
    if opt.get("--out"):
        tmp = opt["--out"] + ".tmp"
        with open(tmp, "w") as f:
            f.write(out + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, opt["--out"])
    print(out)
    print(res["verdict"])
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
