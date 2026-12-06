#!/usr/bin/env python3
"""LQ-P00 profile ledger (v3.0.212): one `astral qwen4-prof` run under nsys, split into its phases and booked by class.

Inputs: the run's <out>.json (its phases in order, wall ms, tokens, launches) and nsys's CUDA GPU and API traces as
CSV (`nsys stats --report cuda_gpu_trace,cuda_api_trace --format csv`). qwen4-prof idles gap_ms before each phase,
so the device timeline (kernels, copies and memsets) splits wherever it idles longer than half of that; its last
len(phases) segments are the phases, in order (earlier ones belong to the load). A phase's host calls are the CUDA API
calls that start from half a gap before its first device event to its last device event's end (so the teardown after
the last phase, which starts only after its final synchronisation returns, is not booked). Per phase:
  busy      the union of the device intervals (one stream: kernels and copies do not overlap, the union is checked)
  classes   device time per class (CLASSES, first match; astral_gemv_bf16 with a grid of at least LM_HEAD_BLOCKS
            blocks is the LM head), with counts
  api       host time per CUDA API call name, with counts (launches, copies, synchronisation)
  idle      wall - busy: the device waits on launches, host work and synchronisation
and per token (tokens) and per launch (launches) where they apply. Wall times under the profiler are its own; the
production numbers come from runs without it.
Exit 1 when the segments do not match the phases: fewer segments than phases, or a phase whose device span exceeds
its wall time by more than 5% + 1 ms (the split went wrong).
usage: lq_p00_ledger.py RUN_JSON GPU_TRACE_CSV API_TRACE_CSV [--out FILE]
"""
import csv, json, os, re, sys

LM_HEAD_BLOCKS = 200000 // 8  # astral_gemv_bf16: 8 rows per block; the LM head has 248,320 rows
CLASSES = (
    ("gemv_nvfp4", r"^astral_gemv_(nvfp4|mx)"),
    ("gemv_bf16", r"^astral_gemv_bf16"),
    ("gemv_f32", r"^astral_gemv_f32"),
    ("moe_other", r"^astral_q4_(router|swiglu|moe_combine|rep_rows)$"),
    ("hc", r"^astral_q4_hc_"),
    ("loop", r"^astral_q4_(loop_|rms_match)"),
    ("norm", r"^astral_q4_(rms_groups|gated_norm)$"),
    ("gdn", r"^astral_qw_(gdn_|conv_)"),
    ("qsa", r"^astral_(q4_attn_|q4_idx_|qw_attn_|q4_mul_sigmoid)"),
    ("ple_embed", r"^astral_q4_(ple_|embed_streams|fp8_rows|add$)"),
    ("draft", r"^astral_(q4d_|q4_copy_cols|df2_)"),
    ("memcpy", r"^\[CUDA mem(cpy|set)"),
)


KINDS = {"devicetohost": "dtoh", "hosttodevice": "htod", "devicetodevice": "dtod", "peertopeer": "ptop"}  # nsys 2024+ spells them out


def cls(name, grid_x):
    for c, pat in CLASSES:
        if re.search(pat, name):
            if c == "gemv_bf16" and grid_x >= LM_HEAD_BLOCKS:
                return "lm_head"
            if c == "memcpy":
                if name.startswith("[CUDA memset"):
                    return "memset"
                kind = re.sub(r"[^a-z]", "", name[len("[CUDA memcpy"):].split("]")[0].lower())
                return "memcpy_" + KINDS.get(kind, kind)
            return c
    return "other"


def read_csv(path):
    """Rows of an nsys stats CSV as dicts (a header line naming Start and Name; earlier lines are notes)."""
    with open(path, newline="") as f:
        lines = f.read().splitlines()
    head = next(i for i, l in enumerate(lines) if l.startswith("Start") and "Name" in l)
    return list(csv.DictReader(lines[head:]))


def col(row, prefix):
    return next(v for k, v in row.items() if k and k.startswith(prefix))


def events(rows, gpu):
    ev = []
    for r in rows:
        s, d = int(float(col(r, "Start"))), int(float(col(r, "Duration")))
        g = int(float(col(r, "GrdX") or 0)) if gpu and (col(r, "GrdX") or "").strip() else 0
        ev.append((s, s + d, col(r, "Name"), g))
    ev.sort()
    return ev


def segments(ev, gap_ns):
    segs, cur, end = [], [], None
    for e in ev:
        if cur and e[0] - end > gap_ns:
            segs.append(cur)
            cur = []
        cur.append(e)
        end = e[1] if end is None or not cur[:-1] else max(end, e[1])
    if cur:
        segs.append(cur)
    return segs


def union(ev):
    tot, s0, e0 = 0, None, None
    for s, e, _, _ in ev:
        if s0 is None or s > e0:
            if s0 is not None:
                tot += e0 - s0
            s0, e0 = s, e
        else:
            e0 = max(e0, e)
    return tot + (e0 - s0 if s0 is not None else 0)


def ledger(run, gpu_rows, api_rows):
    phases = run["phases"]
    gap_ns = run["gap_ms"] * 1e6 / 2
    gs, hev = segments(events(gpu_rows, True), gap_ns), events(api_rows, False)
    errs = []
    if len(gs) < len(phases):
        return {"errors": ["%d device segments for %d phases" % (len(gs), len(phases))]}
    out = []
    for ph, g in zip(phases, gs[-len(phases):]):
        end = max(e for _, e, _, _ in g)
        h = [x for x in hev if g[0][0] - gap_ns <= x[0] <= end]
        busy, span = union(g), end - g[0][0]
        wall = ph["wall_ms"] * 1e6
        if span > wall * 1.05 + 1e6:
            errs.append("%s: device span %.1f ms over wall %.1f ms" % (ph["name"], span / 1e6, wall / 1e6))
        classes, api = {}, {}
        for s, e, n, gx in g:
            c = classes.setdefault(cls(n, gx), [0, 0])
            c[0] += e - s
            c[1] += 1
        for s, e, n, _ in h:
            a = api.setdefault(n, [0, 0])
            a[0] += e - s
            a[1] += 1
        tok, lau = ph.get("tokens") or 0, ph.get("launches") or 0
        out.append({"name": ph["name"], "rows": ph.get("rows"), "tokens": tok, "launches": lau, "wall_ms": wall / 1e6, "busy_ms": busy / 1e6,
                    "span_ms": span / 1e6, "idle_ms": max(0.0, wall - busy) / 1e6, "busy_share": busy / wall if wall else None,
                    "kernels": sum(1 for x in g if not x[2].startswith("[")),
                    "classes_ms": {k: v[0] / 1e6 for k, v in sorted(classes.items(), key=lambda kv: -kv[1][0])},
                    "classes_count": {k: v[1] for k, v in classes.items()},
                    "api_ms": {k: v[0] / 1e6 for k, v in sorted(api.items(), key=lambda kv: -kv[1][0])[:12]},
                    "api_count": {k: v[1] for k, v in sorted(api.items(), key=lambda kv: -kv[1][1])[:12]},
                    "per_token_ms": wall / 1e6 / tok if tok else None, "per_launch_ms": wall / 1e6 / lau if lau else None})
    return {"errors": errs, "phases": out, "load_segments": len(gs) - len(phases)}


def main():
    args = sys.argv[1:]
    out = None
    if "--out" in args:
        i = args.index("--out")
        out = args[i + 1]
        del args[i:i + 2]
    with open(args[0]) as f:
        run = json.load(f)
    res = ledger(run, read_csv(args[1]), read_csv(args[2]))
    res["run"] = {k: run.get(k) for k in ("prompt_tokens", "capacity", "loop", "visits", "plan_fingerprint", "reps", "gap_ms", "host_rss_kb")}
    text = json.dumps(res, indent=1, sort_keys=True)
    if out:
        tmp = out + ".tmp"
        with open(tmp, "w") as f:
            f.write(text + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, out)
    print(text)
    print("OK" if not res["errors"] else "FAIL")
    return 0 if not res["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
