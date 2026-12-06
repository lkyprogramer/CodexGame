#!/usr/bin/env python3
"""Q4-13 DFlash2 greedy speculative decoding on the GPU (queue 2026-12-06h, v3.0.209): strict check, prompt by prompt.

Prompts: a1, a2, a3 (Q4-11's chat prompts, 51 / 41 / 31 ids) and l (the Q4-09b prompt, 6,144 ids: every round on the
sparse QSA path, the draft's context ring wrapped). Per prompt one `astral qwen4-spec` run wrote S_<p>.json (plain greedy
N tokens from a reset session without the draft, then the speculative rounds with it) and one `qwen4-spec --sweep`
run wrote W_<p>.json (the GPU draft's proposal at every anchor of a fixed stream: Q4-11's <p>.full.ids for a1..a3,
the prompt + S_<p>'s plain tokens for l). Everything is recomputed here from the token lists:
  output     spec tokens == plain tokens (N each); for a1..a3 the plain tokens == Q4-11's generated tokens
             (<q11>/<p>.full.ids after the prompt), so plain decoding is unchanged;
  rounds     round 0 starts at the prompt length, each next one at pos + accepted + 1; the anchor is the stream's
             token at pos; drafts are BLOCK - 1 ids; the common prefix of the drafts and the stream after pos is
             min(accepted, the stream tokens left) and, where the stream reaches, bonus = the stream token at
             pos + accepted + 1; the produced count
             is 1 + sum(accepted + 1) >= N;
  sweep      W_<p>: its ids are the stream, first = the prompt length, anchors exactly first..len - BLOCK, paths of
             BLOCK - 1 ids, BLOCK - 1 rows of 16 candidates / logits / scores each;
  rounds = sweep  every round whose anchor position is a sweep anchor drafted exactly the sweep's path there (the
             draft context built from j + 1-token commits equals the one from one-token steps);
  draft vs CPU    a1..a3: the sweep paths equal Q4-11's CPU f64 paths (<q11>/ab_<p>.json, arm next_attn_input, same
             anchors) at >= MATCH_MIN of the anchors; at every differing anchor, at the first differing row the CPU's
             token is one of the GPU's candidates and its GPU score is within TIE of the GPU pick's (a near tie);
             |mean accepted (GPU paths) - mean accepted (CPU paths)| <= ACC_DIFF, both recomputed from the stream;
  coverage   over all prompts some round accepts every draft (no replay) and some does not (replay); every l round
             lies past the ring (pos >= draft_ring) and on the sparse path (pos > SPARSE_FROM);
  regression R: Q4-08's three prompts through qwen4-gpu (teacher, 32 greedy steps) keep the sha256 of
             runs/q4/gpu_20261205T071812Z (the tap copies and draft code leave plain launches bit for bit unchanged);
  runs       rcs == "0" and an rc=0 line per run in STATUS (R p1..p3, S and W per prompt).
Report only: acceptance (mean accepted per round, tokens per round, histogram), plain vs speculative ms per token,
draft / verify / commit medians, the sweep's mean accepted, memory marks and draft bytes.
usage: q4_13_check.py QUEUE_DIR --r8 DIR --q11 DIR --rcs N [--out FILE]; prints the json, then PASS or FAIL.
"""
import hashlib, json, os, re, statistics, sys

N, BLOCK, TOPK = 192, 8, 16
PROMPTS = {"a1": 51, "a2": 41, "a3": 31, "l": 6144}
CPU_PROMPTS = ("a1", "a2", "a3")
R_FILES = ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")
SPARSE_FROM = 2050
MATCH_MIN, TIE, ACC_DIFF = 0.98, 0.02, 0.1


def jload(path):
    with open(path) as f:
        return json.load(f)


def ids_of(path):
    with open(path) as f:
        return [int(x) for x in f.read().split()]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def common(path, ref):
    n = 0
    for a, b in zip(path, ref):
        if a != b:
            break
        n += 1
    return n


def is_ids(x, n=None):
    return isinstance(x, list) and all(isinstance(t, int) and not isinstance(t, bool) and t >= 0 for t in x) and (n is None or len(x) == n)


def check_rounds(spec, stream, p0):
    """Rounds against the stream (prompt + plain tokens); returns (errors, accepted list)."""
    errs, acc = [], []
    rounds = spec.get("rounds")
    if not isinstance(rounds, list) or not rounds:
        return ["no rounds"], acc
    pos = p0
    produced = 1
    for r, rd in enumerate(rounds):
        d, j, b = rd.get("drafts"), rd.get("accepted"), rd.get("bonus")
        if rd.get("pos") != pos:
            errs.append("round %d at %r, expected %d" % (r, rd.get("pos"), pos))
            break
        if not is_ids(d, BLOCK - 1) or not isinstance(j, int) or not 0 <= j <= BLOCK - 1 or not isinstance(b, int):
            errs.append("round %d: malformed" % r)
            break
        if pos < len(stream) and rd.get("anchor") != stream[pos]:
            errs.append("round %d: anchor %r, stream %d" % (r, rd.get("anchor"), stream[pos]))
        after = stream[pos + 1:pos + BLOCK]
        k = common(d, after)
        # Where the stream reaches: the drafts agree for exactly j tokens (a round near the end may accept drafts past
        # the stream's last token, which only the visible part can confirm) and the bonus is the next stream token.
        if k != min(j, len(after)):
            errs.append("round %d: accepted %d, the stream agrees for %d of %d" % (r, j, k, len(after)))
        if pos + j + 1 < len(stream) and b != stream[pos + j + 1]:
            errs.append("round %d: bonus %d, stream %d" % (r, b, stream[pos + j + 1]))
        acc.append(j)
        produced += j + 1
        pos += j + 1
    if not errs and spec.get("produced") != produced:
        errs.append("produced %r, rounds give %d" % (spec.get("produced"), produced))
    if not errs and produced < N:
        errs.append("rounds produced %d < %d tokens" % (produced, N))
    return errs, acc


def check_sweep(w, stream, first):
    errs = []
    sw = w.get("sweep") or {}
    anchors = sw.get("anchors") or []
    if w.get("ids") != stream:
        errs.append("sweep ids differ from the stream")
    if sw.get("first") != first:
        errs.append("sweep first %r, expected %d" % (sw.get("first"), first))
    want = list(range(first, len(stream) - BLOCK + 1))
    if [a.get("anchor_pos") for a in anchors] != want:
        errs.append("sweep anchors are not %d..=%d" % (first, len(stream) - BLOCK))
        return errs, {}
    paths = {}
    for a in anchors:
        pth, c, lg, sc = a.get("path"), a.get("cands"), a.get("logits"), a.get("scores")
        shape_ok = is_ids(pth, BLOCK - 1) and all(isinstance(x, list) and len(x) == BLOCK - 1 and all(isinstance(rw, list) and len(rw) == TOPK for rw in x) for x in (c, lg, sc))
        if not shape_ok or a.get("anchor") != stream[a["anchor_pos"]]:
            errs.append("anchor %d: malformed" % a.get("anchor_pos"))
            continue
        paths[a["anchor_pos"]] = a
    return errs, paths


def near_tie(gpu, cpu_path):
    """First differing row e: the CPU token among the GPU candidates, its GPU score within TIE of the GPU pick's."""
    e = common(gpu["path"], cpu_path)
    cands, scores = gpu["cands"][e], gpu["scores"][e]
    pick, want = gpu["path"][e], cpu_path[e]
    if want not in cands or pick not in cands:
        return {"row": e, "gpu": pick, "cpu": want, "cpu_in_candidates": want in cands, "tie": False}
    gap = scores[cands.index(pick)] - scores[cands.index(want)]
    return {"row": e, "gpu": pick, "cpu": want, "cpu_in_candidates": True, "gap": gap, "tie": gap <= TIE}


def check_prompt(q, q11, p):
    errs, info = [], {}
    try:
        prompt = ids_of(os.path.join(q, p + ".ids"))
        s = jload(os.path.join(q, "S_%s.json" % p))
        w = jload(os.path.join(q, "W_%s.json" % p))
    except (OSError, ValueError) as e:
        return ["inputs: %r" % e], info
    if len(prompt) != PROMPTS[p] or s.get("ids") != prompt:
        errs.append("prompt: %d ids, S ids %s" % (len(prompt), "equal" if s.get("ids") == prompt else "differ"))
    plain, spec = (s.get("plain") or {}).get("tokens"), (s.get("spec") or {}).get("tokens")
    if not is_ids(plain, N) or not is_ids(spec, N):
        return errs + ["plain / spec tokens missing or not %d" % N], info
    info["spec_equals_plain"] = spec == plain
    if spec != plain:
        errs.append("spec differs from plain at token %d" % common(spec, plain))
    stream = prompt + plain
    if p in CPU_PROMPTS:
        full = ids_of(os.path.join(q11, p + ".full.ids"))
        info["plain_equals_q11"] = full == stream
        if full != stream:
            errs.append("plain differs from Q4-11's tokens at %d" % common(stream, full))
    else:
        full = ids_of(os.path.join(q, p + ".full.ids"))
        if full != stream:
            errs.append("%s.full.ids is not the prompt + plain tokens" % p)
    rerrs, acc = check_rounds(s["spec"], stream, len(prompt))
    errs += rerrs
    serrs, paths = check_sweep(w, stream, len(prompt))
    errs += serrs
    # Rounds against the sweep at the same anchor.
    cmp_, diff = 0, []
    for rd in s["spec"].get("rounds", []):
        a = paths.get(rd.get("pos"))
        if a is not None:
            cmp_ += 1
            if rd.get("drafts") != a["path"]:
                diff.append(rd.get("pos"))
    want_cmp = sum(1 for rd in s["spec"].get("rounds", []) if isinstance(rd.get("pos"), int) and len(prompt) <= rd["pos"] <= len(stream) - BLOCK)
    if cmp_ != want_cmp or cmp_ == 0 or diff:
        errs.append("rounds vs sweep: %d compared (want %d), differing at %s" % (cmp_, want_cmp, diff[:8]))
    info["rounds_vs_sweep"] = {"compared": cmp_, "differing": len(diff)}
    sweep_acc = [common(a["path"], stream[pos + 1:pos + BLOCK]) for pos, a in sorted(paths.items())]
    info["sweep_mean_accepted"] = statistics.mean(sweep_acc) if sweep_acc else None
    if p in CPU_PROMPTS and paths:
        ab = jload(os.path.join(q11, "ab_%s.json" % p))
        arms = [x for x in ab.get("arms", []) if x.get("arm") == "next_attn_input"]
        if len(arms) != 1 or ab.get("anchors") != sorted(paths) or ab.get("tokens") != stream:
            errs.append("Q4-11 CPU paths: arm, anchors or tokens do not match")
        else:
            cpu = dict(zip(ab["anchors"], arms[0]["paths"]))
            cpu_acc = [common(cpu[pos], stream[pos + 1:pos + BLOCK]) for pos in sorted(cpu)]
            same = [pos for pos in sorted(cpu) if cpu[pos] == paths[pos]["path"]]
            ties = {pos: near_tie(paths[pos], cpu[pos]) for pos in sorted(cpu) if cpu[pos] != paths[pos]["path"]}
            rate = len(same) / len(cpu)
            dm = statistics.mean(sweep_acc) - statistics.mean(cpu_acc)
            info["cpu"] = {"anchors": len(cpu), "equal": len(same), "rate": rate, "cpu_mean_accepted": statistics.mean(cpu_acc),
                           "recorded_cpu_mean": arms[0].get("mean_accepted"), "mean_diff": dm, "differing": ties}
            if abs(statistics.mean(cpu_acc) - arms[0].get("mean_accepted", -1)) > 1e-9:
                errs.append("Q4-11 CPU mean accepted does not recompute")
            if rate < MATCH_MIN:
                errs.append("GPU paths equal the CPU's at %.4f < %.2f of anchors" % (rate, MATCH_MIN))
            bad = [pos for pos, t in ties.items() if not t["tie"]]
            if bad:
                errs.append("differing anchors without a near tie: %s" % bad[:8])
            if abs(dm) > ACC_DIFF:
                errs.append("mean accepted GPU - CPU = %.4f" % dm)
    # Report only.
    pl, sp = s["plain"], s["spec"]
    rounds = sp.get("rounds", [])
    med = lambda k: statistics.median(r[k] for r in rounds) if rounds else None
    hist = [acc.count(j) for j in range(BLOCK)]
    info.update({
        "rounds": len(rounds), "accepted": acc, "hist": hist,
        "mean_accepted": statistics.mean(acc) if acc else None, "tokens_per_round": statistics.mean(acc) + 1 if acc else None,
        "plain_ms_per_token": pl.get("decode_ms", 0) / max(pl.get("steps", 1), 1),
        "spec_ms_per_token": sp.get("decode_ms", 0) / max(sp.get("produced", 2) - 1, 1),
        "median_ms": {"draft": med("draft_ms"), "verify": med("verify_ms"), "commit": med("commit_ms")},
        "draft_ring": s.get("draft_ring"), "draft_bytes": s.get("draft_bytes"), "memory_used": (s.get("memory") or {}).get("used"),
        "positions": [rounds[0]["pos"], rounds[-1]["pos"]] if rounds else None,
    })
    if info["spec_ms_per_token"]:
        info["speedup"] = info["plain_ms_per_token"] / info["spec_ms_per_token"]
    if p == "l" and rounds:
        ring = s.get("draft_ring")
        if not isinstance(ring, int) or any(r["pos"] < ring or r["pos"] <= SPARSE_FROM for r in rounds):
            errs.append("l: a round before the ring wraps or on the dense path")
    return errs, info


def check(q, r8, q11, rcs):
    res = {"prompts": {}, "regression": {}}
    ok = rcs == "0"
    js = []
    for p in PROMPTS:
        errs, info = check_prompt(q, q11, p)
        res["prompts"][p] = {"errors": errs, **info}
        ok &= not errs
        js += info.get("accepted", [])
    cov = {"full_accept": js.count(BLOCK - 1), "replay": sum(1 for j in js if j < BLOCK - 1)}
    res["coverage"] = cov
    ok &= cov["full_accept"] > 0 and cov["replay"] > 0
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
    lines = re.findall(r" (R p[123]|[SW] (?:a[123]|l)) rc=(\d+)", st)
    want = sorted(["R p1", "R p2", "R p3"] + ["%s %s" % (k, p) for k in "SW" for p in PROMPTS])
    runs_ok = sorted(x for x, _ in lines) == want and all(c == "0" for _, c in lines)
    res["runs"] = {"rcs": rcs, "lines": len(lines), "ok": runs_ok}
    ok &= runs_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--r8", "--q11", "--rcs", "--out"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    res = check(args[0], opt["--r8"], opt["--q11"], opt.get("--rcs", ""))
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
