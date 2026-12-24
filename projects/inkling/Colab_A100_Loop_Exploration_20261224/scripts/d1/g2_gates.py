#!/usr/bin/env python3
"""G2 Gate Diagnostics & Controlled Ablations on formal_dev.jsonl.

Runs:
  --phase ab  --model {B,M}  : G2a identity negative control + G2b 48-gate telemetry
  --phase c   --model {B,M}  : G2c R1 negative control + half-core & single-layer scaling ablations at R2
  --phase d                  : G2d whole-controller swap B <-> M (144 matrices) at R2 and R3

All outputs are written as JSON.gz + .sha256 in the script directory.
"""
import argparse
import collections
import gzip
import hashlib
import json
import pathlib
import sys
import time

import tokenizers
import torch
import torch.nn.functional as F
from safetensors import safe_open

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L

EXPECTED_SHARD_SIZE = 19526019168
PORTS = ("q", "k", "v", "mlp")
CORE_LAYERS = list(range(6, 18))


def fast_verify_model_dir(root: pathlib.Path, pin: dict):
    shard = root / "model-00001-of-00001.safetensors"
    assert shard.is_file() and shard.stat().st_size == EXPECTED_SHARD_SIZE
    for name in ("config.json", "tokenizer.json"):
        p = root / name
        meta = pin["files"][name]
        assert p.stat().st_size == meta["bytes"]
        if meta.get("lfs_sha256"):
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            assert h == meta["lfs_sha256"], f"{name} lfs sha mismatch"
        else:
            h = hashlib.sha1(f"blob {meta['bytes']}\0".encode() + p.read_bytes()).hexdigest()
            assert h == meta["oid"], f"{name} oid mismatch"


def load_items(root: pathlib.Path, tok, data_file: str):
    items = [json.loads(line) for line in (root / data_file).read_text().splitlines() if line.strip()]
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids
    for it in items:
        a, b = enc(it["prefix"]), enc(it["target"])
        assert a and b and a + b == enc(it["prefix"] + it["target"])
        it["_a"], it["_b"] = a, b
    return items


def eval_logits_batch(m, items, batch_size=1, return_logits=True):
    nlls, exacts, logits_list = [], [], []
    with torch.no_grad():
        if batch_size <= 1:
            for it in items:
                a, b = it["_a"], it["_b"]
                x = torch.tensor([a + b], device="cuda", dtype=torch.long)
                h = L.forward_hidden(m, x)
                logits = m.logit_softcap(m.lm_head(h[0, len(a) - 1 : -1]).float())
                loss = F.cross_entropy(logits, x[0, len(a) :], reduction="none")
                nlls.append(float(loss.mean().item()))
                exacts.append(logits.argmax(-1).tolist() == b)
                if return_logits:
                    logits_list.append(logits.cpu())
        else:
            for s_idx in range(0, len(items), batch_size):
                chunk = items[s_idx : s_idx + batch_size]
                seqs = [it["_a"] + it["_b"] for it in chunk]
                max_len = max(len(s) for s in seqs)
                x = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
                am = torch.zeros((len(chunk), max_len), device="cuda", dtype=torch.long)
                for j, s in enumerate(seqs):
                    x[j, : len(s)] = torch.tensor(s, device="cuda", dtype=torch.long)
                    am[j, : len(s)] = 1
                h = m.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
                for j, it in enumerate(chunk):
                    la, lb = len(it["_a"]), len(it["_b"])
                    logits = m.logit_softcap(m.lm_head(h[j, la - 1 : la + lb - 1]).float())
                    target = x[j, la : la + lb]
                    loss = F.cross_entropy(logits, target, reduction="none")
                    nlls.append(float(loss.mean().item()))
                    exacts.append(logits.argmax(-1).tolist() == it["_b"])
                    if return_logits:
                        logits_list.append(logits.cpu())
    return nlls, exacts, logits_list


def check_batch_isolation(m, items, batch_size, tag):
    m.config.loop_num_passes = 2
    # 1. Strict isolation check: 4 identical copies must produce bit-identical rows
    dup4 = [items[0]] * 4
    nd, _, ld = eval_logits_batch(m, dup4, batch_size=4, return_logits=True)
    dup_nll = max(abs(nd[0] - nd[k]) for k in (1, 2, 3))
    dup_log = max(float((ld[0] - ld[k]).abs().max().item()) for k in (1, 2, 3))
    # 2. BF16 batch-size drift telemetry: batch=1 vs batch=batch_size on items[:4]
    sub = items[:4]
    n1, _, _ = eval_logits_batch(m, sub, batch_size=1, return_logits=False)
    nb, _, _ = eval_logits_batch(m, sub, batch_size=batch_size, return_logits=False)
    mean_diff = sum(nb) / len(nb) - sum(n1) / len(n1)
    max_nll = max(abs(a - b) for a, b in zip(n1, nb))
    print(
        f"BATCH_ISOLATION_CHECK {tag} bs={batch_size}: dup4_nll={dup_nll:.6g} dup4_logits={dup_log:.6g} "
        f"b1_vs_bs_mean_nll_diff={mean_diff:+.6f} b1_vs_bs_max_abs_nll={max_nll:.6f}",
        flush=True,
    )
    assert dup_nll == 0.0 and dup_log == 0.0, f"Cross-batch isolation failed: dup_nll={dup_nll} dup_log={dup_log}"
    assert abs(mean_diff) < 0.25, f"Extreme batch-size mean NLL drift: {mean_diff}"
    return dict(
        batch_size=batch_size,
        dup4_max_abs_nll=dup_nll,
        dup4_max_abs_logits=dup_log,
        b1_vs_bs_mean_nll_diff=mean_diff,
        b1_vs_bs_max_abs_nll=max_nll,
    )


def make_scaled_gate_forward(mod, f_scale=1.0, g_scale=1.0, stats=None, layer_idx=None, port=None, pass_counter=None):
    def custom_forward(hidden_states: torch.Tensor, message: torch.Tensor) -> torch.Tensor:
        hs_f, msg_f = hidden_states.float(), message.float()
        gh = torch.cat([mod.norm(hs_f), mod.norm(msg_f)], dim=-1)
        gh = mod.down_proj(gh.to(mod.down_proj.weight.dtype)).float()
        fg = torch.tanh(mod.forget_gate_proj(gh))
        mg = torch.tanh(mod.message_gate_proj(gh))
        if stats is not None:
            pidx = pass_counter["i"]
            pass_counter["i"] += 1
            stats.append((pidx, fg.detach(), mg.detach(), hs_f.detach(), msg_f.detach()))
        return (1.0 - f_scale * fg) * hs_f + (g_scale * mg) * msg_f
    return custom_forward


def run_phase_ab(root, args, pin, items):
    model_dir = root / "models" / args.model
    m = L.load_text_model(str(model_dir), passes=3).eval()
    labels_path = root / "g1_formal_labels.json"
    labels = json.loads(labels_path.read_text())[args.model] if labels_path.exists() else {}

    # G2a: Identity hook negative control on first 8 items across R1/R2/R3
    g2a = {}
    sub8 = items[:8]
    for r in (1, 2, 3):
        m.config.loop_num_passes = r
        _, _, ref_logits = eval_logits_batch(m, sub8)
        counts = collections.Counter()
        saved = {}
        try:
            for i in CORE_LAYERS:
                for p in PORTS:
                    gate = getattr(m.model.layers[i], p + "_message_gate")
                    orig_fn = gate.forward
                    saved[(i, p)] = (gate, orig_fn)
                    def mk(g, key):
                        def wrapped(hs, msg):
                            counts[key] += 1
                            return make_scaled_gate_forward(g, 1.0, 1.0)(hs, msg)
                        return wrapped
                    gate.forward = mk(gate, (i, p))
            _, _, hook_logits = eval_logits_batch(m, sub8)
        finally:
            for (i, p), (gate, orig_fn) in saved.items():
                gate.forward = orig_fn
        max_diff = max(float((a - b).abs().max().item()) for a, b in zip(ref_logits, hook_logits))
        expected_calls_each = len(sub8) * (r - 1)
        all_ok = all(counts[(i, p)] == expected_calls_each for i in CORE_LAYERS for p in PORTS)
        if r == 1:
            all_ok = (sum(counts.values()) == 0)
        g2a[f"R{r}"] = dict(max_abs_logits_diff=max_diff, total_calls=sum(counts.values()),
                            expected_calls=48 * expected_calls_each, ok=all_ok)
        print(f"G2a {args.model} R{r}: max_diff={max_diff:.6g} calls={sum(counts.values())}/{48*expected_calls_each} ok={all_ok}", flush=True)
        assert all_ok and max_diff <= 1e-4, f"G2a failed on R{r}"

    # G2b: 48-gate telemetry at R2 and R3 on all 64 dev items
    g2b = {}
    for r in (2, 3):
        m.config.loop_num_passes = r
        agg = {}  # (cat, layer, port, pass_idx) -> list of stats
        saved = {}
        try:
            for it_idx, it in enumerate(items):
                cat = labels.get(it["case_id"], "all")
                a, b = it["_a"], it["_b"]
                s_pos, e_pos = len(a) - 1, len(a) + len(b) - 1
                buffers = {}
                counters = {}
                for i in CORE_LAYERS:
                    for p in PORTS:
                        gate = getattr(m.model.layers[i], p + "_message_gate")
                        if (i, p) not in saved:
                            saved[(i, p)] = (gate, gate.forward)
                        buf = []
                        ctr = {"i": 0}
                        buffers[(i, p)] = buf
                        counters[(i, p)] = ctr
                        gate.forward = make_scaled_gate_forward(gate, 1.0, 1.0, buf, i, p, ctr)
                with torch.no_grad():
                    x = torch.tensor([a + b], device="cuda", dtype=torch.long)
                    _ = L.forward_hidden(m, x)
                for (i, p), buf in buffers.items():
                    for pidx, fg, mg, hs_f, msg_f in buf:
                        fg_s = fg[0, s_pos:e_pos]
                        mg_s = mg[0, s_pos:e_pos]
                        hs_s = hs_f[0, s_pos:e_pos]
                        ms_s = msg_f[0, s_pos:e_pos]
                        f_mean = float(fg_s.mean().item())
                        f_abs = float(fg_s.abs().mean().item())
                        f_sat = float((fg_s.abs() > 0.9).float().mean().item())
                        g_mean = float(mg_s.mean().item())
                        g_abs = float(mg_s.abs().mean().item())
                        g_sat = float((mg_s.abs() > 0.9).float().mean().item())
                        inj = float(((mg_s * ms_s).norm(dim=-1) / (hs_s.norm(dim=-1) + 1e-6)).mean().item())
                        vec = (f_mean, f_abs, f_sat, g_mean, g_abs, g_sat, inj)
                        for bucket in ("ALL", cat):
                            key = f"{bucket}|L{i}|{p}|p{pidx + 2}"
                            agg.setdefault(key, []).append(vec)
        finally:
            for (i, p), (gate, orig_fn) in saved.items():
                gate.forward = orig_fn

        summary = {}
        for k, vals in sorted(agg.items()):
            n = len(vals)
            means = [sum(v[j] for v in vals) / n for j in range(7)]
            summary[k] = dict(
                n=n, f_mean=means[0], f_abs=means[1], f_sat=means[2],
                g_mean=means[3], g_abs=means[4], g_sat=means[5], inj_ratio=means[6]
            )
        g2b[f"R{r}"] = summary
        print(f"G2b {args.model} R{r}: recorded {len(summary)} buckets", flush=True)

    return dict(phase="ab", model=args.model, g2a=g2a, g2b=g2b)


def run_phase_c(root, args, pin, items):
    model_dir = root / "models" / args.model
    m = L.load_text_model(str(model_dir), passes=3).eval()

    batch_eq = None
    if args.batch_size > 1:
        batch_eq = check_batch_isolation(m, items, args.batch_size, f"phase_c_{args.model}")

    # Stratified 16-item subset (4 families * 2 groups * orig+cf)
    by_fam_grp = collections.defaultdict(list)
    for it in items:
        by_fam_grp[(it["family"], it["group_id"])].append(it)
    sub16 = []
    for fam in ("arith_code", "state_track", "multihop", "struct_json"):
        fgrps = sorted([g for (f, g) in by_fam_grp if f == fam])[:2]
        for g in fgrps:
            sub16.extend(by_fam_grp[(fam, g)])
    assert len(sub16) == 16

    # R1 negative control: scale L6 k_message_gate forget by 0.9 at R1 -> MUST be 0.0 diff
    m.config.loop_num_passes = 1
    _, _, r1_ref = eval_logits_batch(m, sub16[:4], batch_size=1, return_logits=True)
    g6k = m.model.layers[6].k_message_gate
    orig_g6k = g6k.forward
    try:
        g6k.forward = make_scaled_gate_forward(g6k, f_scale=0.9, g_scale=1.0)
        _, _, r1_mod = eval_logits_batch(m, sub16[:4], batch_size=1, return_logits=True)
    finally:
        g6k.forward = orig_g6k
    r1_diff = max(float((a - b).abs().max().item()) for a, b in zip(r1_ref, r1_mod))
    print(f"G2c R1_NEG_CTRL {args.model}: max_diff={r1_diff:.6g}", flush=True)
    assert r1_diff == 0.0

    def sweep(configs, dataset, tag):
        m.config.loop_num_passes = 2
        base_nlls, base_ex, _ = eval_logits_batch(m, dataset, batch_size=args.batch_size, return_logits=False)
        base_mean = sum(base_nlls) / len(base_nlls)
        base_acc = sum(base_ex) / len(base_ex)
        rows = []
        for name, layers, port, f_sc, g_sc in configs:
            saved = []
            try:
                for i in layers:
                    g = getattr(m.model.layers[i], port + "_message_gate")
                    saved.append((g, g.forward))
                    g.forward = make_scaled_gate_forward(g, f_scale=f_sc, g_scale=g_sc)
                nlls, ex, _ = eval_logits_batch(m, dataset, batch_size=args.batch_size, return_logits=False)
            finally:
                for g, fn in saved:
                    g.forward = fn
            mean_nll = sum(nlls) / len(nlls)
            acc = sum(ex) / len(ex)
            d_nll = mean_nll - base_mean
            abs_d = sum(abs(a - b) for a, b in zip(nlls, base_nlls)) / len(nlls)
            rows.append(dict(name=name, layers=layers, port=port, f_scale=f_sc, g_scale=g_sc,
                             mean_nll=mean_nll, delta_nll=d_nll, mean_abs_delta_nll=abs_d,
                             acc=acc, delta_acc=acc - base_acc))
            print(f"G2c {tag} {args.model} {name:<18} dNLL={d_nll:+.4f} abs_dNLL={abs_d:.4f} acc={acc:.3f}", flush=True)
        return dict(base_mean_nll=base_mean, base_acc=base_acc, rows=rows)

    # Half-core port blocks on sub16: 16 blocks * 2 branch perturbations (0.9, 1.1) = 32 sweeps
    half_cfgs = []
    for hname, ls in (("L06_11", list(range(6, 12))), ("L12_17", list(range(12, 18)))):
        for p in PORTS:
            for sc in (0.9, 1.1):
                half_cfgs.append((f"{hname}_{p}_f{sc}", ls, p, sc, 1.0))
                half_cfgs.append((f"{hname}_{p}_g{sc}", ls, p, 1.0, sc))
    half_res = sweep(half_cfgs, sub16, "half16")

    # Single-layer probe on L6, L11, L17 x (k, v) x (f, g) x (0.9, 1.1) = 24 sweeps on sub16
    single_cfgs = []
    for li in (6, 11, 17):
        for p in ("k", "v"):
            for sc in (0.9, 1.1):
                single_cfgs.append((f"L{li:02d}_{p}_f{sc}", [li], p, sc, 1.0))
                single_cfgs.append((f"L{li:02d}_{p}_g{sc}", [li], p, 1.0, sc))
    single_res = sweep(single_cfgs, sub16, "single16")

    # Confirm top-4 most sensitive single-layer configs + 1 lowest-sensitivity control on all 64 dev items
    ranked = sorted(single_res["rows"], key=lambda r: -r["mean_abs_delta_nll"])
    confirm_picks = ranked[:4] + [ranked[-1]]
    confirm_cfgs = [(r["name"], r["layers"], r["port"], r["f_scale"], r["g_scale"]) for r in confirm_picks]
    confirm_res = sweep(confirm_cfgs, items, "confirm64")

    return dict(phase="c", model=args.model, r1_neg_ctrl_diff=r1_diff, batch_eq_check=batch_eq,
                half16=half_res, single16=single_res, confirm64=confirm_res)


def load_controller_tensors_from_safetensors(model_dir: pathlib.Path, rules):
    """Read only the 144 message-gate controller matrices from safetensors on CPU."""
    shard = model_dir / "model-00001-of-00001.safetensors"
    out = {}
    with safe_open(shard, framework="pt", device="cpu") as st:
        for key in st.keys():
            if ".visual." in key:
                continue
            name = L.hf_name(key, rules)
            if "_message_gate." in name and name.endswith(".weight"):
                out[name] = st.get_tensor(key)
    assert len(out) == 144, f"expected 144 controller tensors, got {len(out)}"
    return out


def run_phase_d(root, args, pins, items):
    rules = L.renames()
    res = {}
    batch_eqs = {}
    for host_tag, donor_tag in (("B", "M"), ("M", "B")):
        m = L.load_text_model(str(root / "models" / host_tag), passes=3).eval()
        if args.batch_size > 1:
            batch_eqs[f"{host_tag}"] = check_batch_isolation(m, items, args.batch_size, f"phase_d_{host_tag}")

        entry = {}
        # Matched-batch native baselines BEFORE swapping controllers
        for r in (2, 3):
            m.config.loop_num_passes = r
            nlls, ex, _ = eval_logits_batch(m, items, batch_size=args.batch_size, return_logits=False)
            entry[f"R{r}_native"] = dict(
                mean_nll=sum(nlls) / len(nlls),
                tf_exact_acc=sum(ex) / len(ex),
                nlls=nlls,
                exacts=ex,
            )
            print(f"G2d {host_tag} native R{r} (bs={args.batch_size}): mean_nll={sum(nlls)/len(nlls):.4f} tf_acc={sum(ex)/len(ex):.3f}", flush=True)

        donor_tensors = load_controller_tensors_from_safetensors(root / "models" / donor_tag, rules)
        orig_backup = {}
        swapped = 0
        for name, dt in donor_tensors.items():
            parent, leaf = name.rsplit(".", 1)
            mod = m.get_submodule(parent)
            old_p = mod._parameters[leaf]
            assert tuple(old_p.shape) == tuple(dt.shape), f"shape mismatch {name}"
            orig_backup[name] = old_p.data.clone()
            mod._parameters[leaf].data.copy_(dt.to(device=old_p.device, dtype=old_p.dtype))
            swapped += 1
        assert swapped == 144

        for r in (2, 3):
            m.config.loop_num_passes = r
            nlls, ex, _ = eval_logits_batch(m, items, batch_size=args.batch_size, return_logits=False)
            entry[f"R{r}_swapped"] = dict(
                mean_nll=sum(nlls) / len(nlls),
                tf_exact_acc=sum(ex) / len(ex),
                nlls=nlls,
                exacts=ex,
            )
            print(f"G2d {host_tag}<-{donor_tag} R{r} (bs={args.batch_size}): mean_nll={sum(nlls)/len(nlls):.4f} tf_acc={sum(ex)/len(ex):.3f}", flush=True)

        # Verify restoring original controllers gives exact original score on first 4 items
        for name, orig_t in orig_backup.items():
            parent, leaf = name.rsplit(".", 1)
            m.get_submodule(parent)._parameters[leaf].data.copy_(orig_t)
        m.config.loop_num_passes = 3
        rest_nlls, _, _ = eval_logits_batch(m, items[:4], batch_size=1, return_logits=False)
        entry["restore_check_4"] = rest_nlls
        res[f"{host_tag}_with_{donor_tag}_ctrl"] = entry
        del m, donor_tensors, orig_backup
        torch.cuda.empty_cache()

    return dict(phase="d", batch_eq_check=batch_eqs, swaps=res)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True, choices=["ab", "c", "d"])
    ap.add_argument("--model", choices=["B", "M"])
    ap.add_argument("--data", default="formal_dev.jsonl")
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    pins = json.loads((root / "pins.json").read_text())
    for tag in ([args.model] if args.model else ["B", "M"]):
        fast_verify_model_dir(root / "models" / tag, pins[tag])

    torch.manual_seed(4090)
    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    items = load_items(root, tok, args.data)

    if args.phase == "ab":
        assert args.model
        out = run_phase_ab(root, args, pins[args.model], items)
    elif args.phase == "c":
        assert args.model
        out = run_phase_c(root, args, pins[args.model], items)
    else:
        out = run_phase_d(root, args, pins, items)

    out["elapsed_s"] = time.monotonic() - t0
    out["peak_allocated"] = torch.cuda.max_memory_allocated()
    payload = gzip.compress(json.dumps(out, allow_nan=False, sort_keys=True).encode())
    (root / args.out).write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (root / (args.out + ".sha256")).write_text(digest + "\n")
    print(f"G2_DONE {args.out} {digest} elapsed_s={out['elapsed_s']:.1f} peak_alloc_GiB={out['peak_allocated']/2**30:.2f}", flush=True)


if __name__ == "__main__":
    main()
