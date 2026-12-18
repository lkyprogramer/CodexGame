#!/usr/bin/env python3
"""Q4-11 step 2 (queue 2026-12-06a): strict check of the receipts, prompt by prompt (v3.0.198).

The inline verdict of the first run only looked at pooled numbers. A prompt could lack a control arm while the other two
had it and the pooled check still passed. This check recomputes everything it can from the receipts that stay on disk:

  per prompt (a1, a2, a3):
    - prompt ids + the target's greedy ids (g_<p>.json) == <p>.full.ids == the tokens in ab_<p>.json;
    - first == prompt length, block == 8, step == 1, anchors == first .. n - block;
    - exactly the four arms, each with the raw config ids [19, 23, 27, 31, 35], the visits its style implies
      (+1, +0, +0, +2) and its tensor; no two arms read the same (tensor, visits);
    - every arm has one path of block - 1 ids per anchor; accepted is recomputed from the paths as the common prefix
      with tokens[a + 1 .. a + block] and must equal the recorded counts, histogram and mean;
    - next_attn_input has a strictly higher recomputed mean than each other arm;
    - the dump receipt: no non-finite value, the token count, the layer list.
  pooled: next_attn_input >= 1.5 and at least 0.5 above every other arm (same anchors in every arm).
  R and D (s2.json): R as recorded (sha256 pairs when the receipt has them, else the recorded booleans, flagged);
    D recomputed from the recorded sha256: every file present, L(l).in == L(l-1).out.
  run receipts: s2.json rcs == "0" and every R / G / D / A line of STATUS has rc=0.
  thresholds as frozen in 07 (v3.0.196): pooled mean >= 1.5, margin >= 0.5; a tie with next_attn_input is not "best".
  --ref DIR (optional): the R step's run receipts r_p<n>.json must equal DIR/p<n>.json in every deterministic field
    (generated ids, layer RMS, stepwise, teacher, kept positions, ...); a second witness when R has no sha256 pairs.

usage: q4_06a_check.py QUEUE_DIR [--ref DIR] [--out FILE]; prints the json, then PASS or FAIL as the last line.
"""
import json, os, re, sys

RAW = [19, 23, 27, 31, 35]
BLOCK = 8
ARMS = {"next_attn_input": ("attn_in", 1), "output_stream_mean": ("out_mean", 0),
        "attn_input_at_k": ("attn_in", 0), "attn_input_at_k_plus_2": ("attn_in", 2)}
PROMPTS = ("a1", "a2", "a3")
R_KEYS = ["%s.%s" % (p, e) for p in ("p1", "p2", "p3") for e in ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32")]
LAYERS = [19, 20, 21, 23, 24, 25, 27, 28, 29, 31, 32, 33, 35, 36, 37]
MIN_MEAN, MIN_MARGIN = 1.5, 0.5
R_FIELDS = ("capacity", "layer_rms", "nonfinite", "positions", "profile", "qsa_kept", "stepwise", "teacher", "tokens", "weight_bytes")


def ids(path):
    with open(path) as f:
        return [int(x) for x in f.read().split()]


def jload(path):
    with open(path) as f:
        return json.load(f)


def accepted(path, target):
    n = 0
    for a, b in zip(path, target):
        if a != b:
            break
        n += 1
    return n


def check_prompt(q, p):
    errs, sums = [], {}
    try:
        prompt, full = ids(os.path.join(q, p + ".ids")), ids(os.path.join(q, p + ".full.ids"))
        gen = jload(os.path.join(q, "g_%s.json" % p))["generate"]["ids"]
        ab = jload(os.path.join(q, "ab_%s.json" % p))
        d = jload(os.path.join(q, "d_%s.json" % p))
    except (OSError, ValueError, KeyError, TypeError) as e:
        return ["receipts: %r" % e], sums
    if full != prompt + list(gen):
        errs.append("full ids are not prompt + generated")
    toks = ab.get("tokens")
    if toks != full:
        errs.append("ab tokens differ from the full ids")
        toks = full
    if not str(ab.get("dump", "")).endswith("/d_" + p):
        errs.append("ab reads dump %r" % ab.get("dump"))
    if ab.get("first") != len(prompt) or ab.get("block") != BLOCK or ab.get("step") != 1:
        errs.append("first / block / step: %r / %r / %r" % (ab.get("first"), ab.get("block"), ab.get("step")))
    anchors = list(range(len(prompt), len(full) - BLOCK + 1))
    if ab.get("anchors") != anchors:
        errs.append("anchors are not %d .. %d" % (anchors[0] if anchors else -1, anchors[-1] if anchors else -1))
    arms = ab.get("arms") or []
    names = [a.get("arm") for a in arms]
    if sorted(map(str, names)) != sorted(ARMS):
        errs.append("arms %r, expected the four %r" % (names, sorted(ARMS)))
    seen = set()
    for a in arms:
        n = a.get("arm")
        if n not in ARMS:
            continue
        tensor, shift = ARMS[n]
        if a.get("tensor") != tensor:
            errs.append("%s: tensor %r" % (n, a.get("tensor")))
        if a.get("config_layer_ids") != RAW:
            errs.append("%s: config ids %r" % (n, a.get("config_layer_ids")))
        if a.get("visits") != [k + shift for k in RAW]:
            errs.append("%s: visits %r" % (n, a.get("visits")))
        sig = (a.get("tensor"), tuple(a.get("visits") or ()))
        if sig in seen:
            errs.append("%s: reads the same tensor and visits as another arm" % n)
        seen.add(sig)
        paths, acc = a.get("paths"), a.get("accepted")
        if not (isinstance(paths, list) and isinstance(acc, list) and len(paths) == len(acc) == len(anchors) and anchors):
            errs.append("%s: %s paths / %s counts for %d anchors" % (n, len(paths) if isinstance(paths, list) else None,
                                                                    len(acc) if isinstance(acc, list) else None, len(anchors)))
            continue
        if any(not isinstance(x, list) or len(x) != BLOCK - 1 for x in paths):
            errs.append("%s: a path is not %d ids" % (n, BLOCK - 1))
            continue
        re_acc = [accepted(x, toks[c + 1:c + BLOCK]) for c, x in zip(anchors, paths)]
        bad = sum(r != c for r, c in zip(re_acc, acc))
        if bad:
            errs.append("%s: recorded accepted differs from its paths at %d anchors" % (n, bad))
        hist = [re_acc.count(i) for i in range(BLOCK)]
        if a.get("hist") != hist:
            errs.append("%s: histogram differs from the paths" % n)
        m = sum(re_acc) / len(re_acc)
        if not isinstance(a.get("mean_accepted"), (int, float)) or abs(a["mean_accepted"] - m) > 1e-9:
            errs.append("%s: mean %r, paths give %r" % (n, a.get("mean_accepted"), m))
        sums[n] = (sum(re_acc), len(re_acc), hist)
    if len(sums) == len(ARMS):
        mean = {n: s / k for n, (s, k, _) in sums.items()}
        others = [v for n, v in mean.items() if n != "next_attn_input"]
        if not all(mean["next_attn_input"] > v for v in others):
            errs.append("next_attn_input is not the strictly best arm: %r" % mean)
    if d.get("nonfinite") != 0 or d.get("tokens") != len(full) or d.get("layers") != LAYERS:
        errs.append("dump receipt: nonfinite %r, tokens %r, layers %r" % (d.get("nonfinite"), d.get("tokens"), d.get("layers")))
    return errs, sums


def r_json_witness(q, ref):
    out = {}
    for p in ("p1", "p2", "p3"):
        try:
            a, b = jload(os.path.join(q, "r_%s.json" % p)), jload(os.path.join(ref, "%s.json" % p))
            diff = [k for k in R_FIELDS if k not in a or a.get(k) != b.get(k)]
            if a.get("generate", {}).get("ids") != b.get("generate", {}).get("ids") or not a.get("generate", {}).get("ids"):
                diff.append("generate.ids")
        except (OSError, ValueError, AttributeError) as e:
            diff = [repr(e)]
        out[p] = diff
    return out


def check(q, ref=None):
    res = {"prompts": {}, "pooled": {}, "r": {}, "d": {}, "runs": {}, "notes": []}
    ok = True
    pooled = {}
    for p in PROMPTS:
        errs, sums = check_prompt(q, p)
        res["prompts"][p] = {"errors": errs, "mean": {n: s / k for n, (s, k, _) in sums.items()},
                             "hist": {n: hh for n, (_, _, hh) in sums.items()}, "anchors": max([k for _, k, _ in sums.values()] or [0])}
        ok &= not errs and len(sums) == len(ARMS)
        for n, (s, k, hh) in sums.items():
            t = pooled.setdefault(n, [0, 0, 0, [0] * BLOCK])
            t[0] += s; t[1] += k; t[2] += 1
            t[3] = [x + y for x, y in zip(t[3], hh)]
    pm = {n: s / k for n, (s, k, c, _) in pooled.items() if c == len(PROMPTS) and k}
    res["pooled"] = pm
    res["pooled_detail"] = {n: {"anchors": k, "hist": hh, "tokens_per_round": 1 + s / k}
                            for n, (s, k, c, hh) in pooled.items() if c == len(PROMPTS) and k}
    if len(pm) != len(ARMS):
        ok = False
        res["notes"].append("pooled means need all four arms in all three prompts")
    else:
        nx = pm["next_attn_input"]
        margin = nx - max(v for n, v in pm.items() if n != "next_attn_input")
        res["pooled_margin"] = margin
        ok &= nx >= MIN_MEAN and margin >= MIN_MARGIN
    try:
        s2 = jload(os.path.join(q, "s2.json"))
    except (OSError, ValueError) as e:
        s2 = {}
        res["notes"].append("s2.json: %r" % e)
    r = s2.get("r") or {}
    rsha = s2.get("r_sha") or {}
    if rsha:
        r_ok = sorted(rsha) == sorted(R_KEYS) and all(isinstance(v, list) and len(v) == 2 and v[0] and v[0] == v[1] for v in rsha.values())
        res["r"] = {"from": "sha256 pairs", "ok": r_ok}
    else:
        r_ok = sorted(r) == sorted(R_KEYS) and all(v is True for v in r.values())
        res["r"] = {"from": "recorded booleans (raw files deleted before this check; no sha256 pairs in the receipt)", "ok": r_ok}
    if ref:
        w = r_json_witness(q, ref)
        res["r"]["json_witness"] = {"ref": ref, "differing_fields": w, "ok": not any(w.values())}
        r_ok &= not any(w.values())
        res["r"]["ok"] = r_ok
    ok &= r_ok
    for p in PROMPTS:
        dd = (s2.get("d") or {}).get(p) or {}
        files = dd.get("sha256") or {}
        want = ["L%d.%s" % (l, k) for l in LAYERS for k in ("in", "out", "attn_in")]
        present = all(isinstance(files.get(k), str) and len(files[k]) == 64 for k in want)
        chain = {"L%d.in==L%d.out" % (l, l - 1): present and files["L%d.in" % l] == files["L%d.out" % (l - 1)] for l in LAYERS if l - 1 in LAYERS}
        d_ok = present and len(chain) == 10 and all(chain.values()) and dd.get("nonfinite") == 0
        res["d"][p] = {"files_present": present, "chain": chain, "ok": d_ok}
        ok &= d_ok
    rc_ok = s2.get("rcs") == "0"
    try:
        with open(os.path.join(q, "STATUS")) as f:
            st = f.read()
    except OSError:
        st = ""
    lines = re.findall(r" (R p[123]|G a[123]|D a[123]|A a[123]) rc=(\d+)", st)
    res["runs"] = {"lines": len(lines), "nonzero": [k for k, c in lines if c != "0"], "rcs": s2.get("rcs")}
    rc_ok &= len(lines) == 12 and not res["runs"]["nonzero"] and sorted(k for k, _ in lines) == sorted(
        ["R p1", "R p2", "R p3"] + ["%s %s" % (x, p) for x in "GDA" for p in PROMPTS])
    ok &= rc_ok
    res["verdict"] = "PASS" if ok else "FAIL"
    return res


def main():
    args = sys.argv[1:]
    opt = {}
    for k in ("--out", "--ref"):
        if k in args:
            i = args.index(k)
            opt[k] = args[i + 1]
            del args[i:i + 2]
    out = opt.get("--out")
    res = check(args[0], opt.get("--ref"))
    text = json.dumps(res, indent=1, sort_keys=True)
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
