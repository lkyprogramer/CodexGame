#!/usr/bin/env python3
"""Direction 5 Fast Complete Suite (LoopQuant Diagnostics + SM89 Deployable Mitigations).

Follow-up to the initial M_R3 attribution log (which discovered Pass 1 & o_proj dominate
KL blowup, had128 crushes kl.max by -60.7%, and static per-pass scale is dominated by
dynamic/Hadamard quantization while STE clipping gradients are tiny ~0.001).

Runs across ALL THREE models (M_R3, B_R3, M+B_c32_kl R2):
  - Gate 0: identity check (max_kl == 0.0) & had128 orthogonality (< 1e-4)
  - Stage 5A: complete per-(layer, site, pass) telemetry + L17 trajectory drift
  - Stage 5B: full pass/site attribution + SM89 combined winners (forward-only, BLAZING fast!):
      int8_dyn_tok, int8_dyn_p1_only..pR_only, int8_dyn_qkv_only, int8_dyn_o_only, int8_dyn_moe_only,
      int8_dyn_protect_p1, int8_dyn_protect_pLast, int8_dyn_protect_o, int8_dyn_protect_o_p1,
      int8_static_shared_ptq, int8_static_per_pass_ptq,
      had128_dyn_tok, had128_dyn_g128 (block-128 per-token dynamic INT8),
      had128_dyn_protect_o, had128_dyn_protect_p1, had128_dyn_protect_o_p1,
      had128_dyn_g128_protect_o
  - Stage 5C: fast 10-step (ga=2) STE LCTC per-pass clipping check on M_R3 ONLY (both plain & had128)
              to produce exact JSON receipts verifying whether learned clipping improves over zero-param had128.
"""
import argparse
import gc
import hashlib
import json
import math
import pathlib
import shutil
import statistics
import sys
import time

import tokenizers
import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file, save_file

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L
import g3_train as T
import d5_loopquant as D5


def quant_had_g128(x: torch.Tensor, had: torch.Tensor, alpha: torch.Tensor | None = None) -> torch.Tensor:
    """Exact block-128 Walsh-Hadamard rotation + per-group-128 symmetric dynamic INT8 + inverse H128."""
    orig_dtype = x.dtype
    xf = x.float()
    shape = xf.shape
    xr = torch.matmul(xf.reshape(*shape[:-1], shape[-1] // 128, 128), had)
    amax = xr.detach().abs().amax(dim=-1, keepdim=True).clamp_min(1e-6)
    clip_val = amax if alpha is None else (amax * alpha)
    scale = (clip_val / 127.0).clamp_min(1e-8)
    qr = D5.ste_round((xr / scale).clamp(-127.0, 127.0)) * scale
    out = torch.matmul(qr, had).reshape(shape)
    return out.to(orig_dtype)


class FastLoopQuantController(D5.LoopQuantController):
    """Extends LoopQuantController with per-(site, pass) overrides & group-128 Hadamard quant."""

    def __init__(self, model, had):
        super().__init__(model, had)
        self.use_g128 = False
        self.protect_o_p1 = False  # if True, skip o_in on pass 0 too

    def _register(self, li: int, site: str, mod: nn.Module):
        def hook(m, args):
            p = self.counters.get((li, site), 0)
            self.counters[(li, site)] = p + 1
            self.total_calls += 1
            x = args[0]
            if (li, site) not in self.hook_widths:
                self.hook_widths[(li, site)] = int(x.shape[-1])
            if self.mode == "bypass":
                return None
            if self.mode == "telemetry":
                self._record_telemetry(li, site, p, x)
                return None
            if self.active_passes is not None and p not in self.active_passes:
                return None
            if self.active_sites is not None and site not in self.active_sites:
                return None
            if self.protect_o_p1 and site == "o_in" and p == 0:
                return None
            key = (li, site, 0 if self.shared_params else p)
            had = self.had if self.use_had else None
            if self.quant_kind == "dyn":
                alpha = self.params[key] if key in self.params else None
                if self.use_g128:
                    xq = quant_had_g128(x, self.had, alpha=alpha)
                else:
                    xq = D5.quant_dyn_tok(x, alpha=alpha, had=had)
            elif self.quant_kind == "static":
                xq = D5.quant_static(x, self.params[key], had=had)
            else:
                raise ValueError(self.quant_kind)
            return (xq,) + args[1:]

        self.handles.append(mod.register_forward_pre_hook(hook))


def run_suite(tag, model_dir, passes, delta_path, calib_seqs, eval_seqs, had, is_primary, eval_bs=4, calib_steps=10, mb=2, ga=2):
    print(f"\n==================== SUITE: {tag} (R={passes}) ====================", flush=True)
    t_m = time.monotonic()
    model = L.load_text_model(model_dir, passes=passes).eval()
    if delta_path is not None:
        named = T.attach_scope(model, "ctrl_all")
        sd = load_file(delta_path, device="cpu")
        with torch.no_grad():
            for k, p in named.items():
                p.copy_(sd[k].to(device=p.device, dtype=p.dtype))
        model.config.loop_num_passes = passes
        print(f"Loaded delta {delta_path} onto {tag} at R={passes}", flush=True)
    for p in model.parameters():
        p.requires_grad_(False)

    ctrl = FastLoopQuantController(model, had)
    refs_eval = D5.capture_ref_hidden(model, ctrl, [d["ids"] for d in eval_seqs], bs=eval_bs)

    suite = dict(tag=tag, passes=passes, arms={})

    if is_primary:
        ctrl.mode = "bypass"
        id_res = D5.compute_eval_metrics(model, ctrl, eval_seqs[:eval_bs], refs_eval[:1], bs=eval_bs)
        exp_calls = len(D5.CORE_LAYERS) * passes * len(D5.SITES)
        assert id_res["max_kl"] == 0.0 and id_res["flip_rate"] == 0.0 and ctrl.total_calls == exp_calls
        widths_bad = {f"L{li}|{s}": w for (li, s), w in ctrl.hook_widths.items() if w % 128 != 0}
        assert not widths_bad, widths_bad
        x_t = torch.randn(16, 128 * 18, device="cuda", dtype=torch.float32)
        h_err = (torch.matmul(torch.matmul(x_t.view(16, 18, 128), had), had).view_as(x_t) - x_t).abs().max().item()
        assert h_err < 1e-4
        suite["gate0"] = dict(identity_max_kl=0.0, total_calls=ctrl.total_calls, widths=sorted(set(ctrl.hook_widths.values())), had128_err_fp32=h_err)
        print(f"  GATE0 PASS: max_kl=0.0 calls={ctrl.total_calls}/{exp_calls} widths={suite['gate0']['widths']} had_err={h_err:.2e}", flush=True)

    # Telemetry + trajectory drift
    ctrl.clear_telemetry(); ctrl.mode = "telemetry"
    with torch.no_grad():
        for i in range(0, len(calib_seqs), eval_bs):
            chunk = calib_seqs[i : i + eval_bs]
            x, am = D5.pad_batch(chunk)
            ctrl.reset_counters(am)
            model.model(input_ids=x, attention_mask=am, use_cache=False)
    tel = D5.summarize_telemetry(ctrl, passes)
    traj = D5.measure_trajectory_drift(model, ctrl, calib_seqs, passes, bs=eval_bs)
    suite["telemetry"] = tel
    suite["trajectory_drift"] = traj
    print(f"  TEL agg={json.dumps(tel['aggregate'])}", flush=True)
    print(f"  TRAJ drift={json.dumps(traj)}", flush=True)

    def eval_arm(name, quant_kind="dyn", use_had=False, use_g128=False, shared=True, params=None, active_passes=None, active_sites=None, protect_o_p1=False, meta=None):
        ctrl.mode = "quant"
        ctrl.quant_kind = quant_kind
        ctrl.use_had = use_had
        ctrl.use_g128 = use_g128
        ctrl.shared_params = shared
        ctrl.params = params or {}
        ctrl.active_passes = active_passes
        ctrl.active_sites = active_sites
        ctrl.protect_o_p1 = protect_o_p1
        res = D5.compute_eval_metrics(model, ctrl, eval_seqs, refs_eval, bs=eval_bs)
        if meta:
            res["calib"] = meta
        suite["arms"][name] = res
        print(f"  ARM {name:<30}: kl_mean={res['mean_kl']:.5f} p95={res['p95_kl']:.5f} p99={res['p99_kl']:.5f} max={res['max_kl']:.4f} flips={res['flip_rate']*100:>5.2f}% dNLL={res['mean_nll_q']-res['mean_nll_ref']:+.5f}", flush=True)
        return res

    all_p = set(range(passes))
    non_p1 = all_p - {0}
    non_last = all_p - {passes - 1}

    # Baseline + attribution
    eval_arm("int8_dyn_tok")
    for p in range(passes):
        eval_arm(f"int8_dyn_p{p+1}_only", active_passes={p})
    eval_arm("int8_dyn_qkv_only", active_sites={"q_in", "k_in", "v_in"})
    eval_arm("int8_dyn_o_only", active_sites={"o_in"})
    eval_arm("int8_dyn_moe_only", active_sites={"moe_in"})

    # Selective FP16 protection
    eval_arm("int8_dyn_protect_p1", active_passes=non_p1)
    eval_arm("int8_dyn_protect_pLast", active_passes=non_last)
    eval_arm("int8_dyn_protect_o", active_sites={"q_in", "k_in", "v_in", "moe_in"})
    eval_arm("int8_dyn_protect_o_p1", protect_o_p1=True)  # keeps ONLY o_in on p1 in BF16 (cheapest possible protection!)

    # Static PTQ (shared vs per-pass)
    st_sh_raw = D5.init_static_scales(tel["per_site_pass"], passes, shared=True)
    eval_arm("int8_static_shared_ptq", quant_kind="static", shared=True, params={k: v.detach() for k, v in D5.materialize_params(st_sh_raw, "static").items()})
    st_pp_raw = D5.init_static_scales(tel["per_site_pass"], passes, shared=False)
    eval_arm("int8_static_per_pass_ptq", quant_kind="static", shared=False, params={k: v.detach() for k, v in D5.materialize_params(st_pp_raw, "static").items()})

    # SM89 Hadamard-128 & Group-128 & Combined Winners (ALL zero-param!)
    eval_arm("had128_dyn_tok", use_had=True)
    eval_arm("had128_dyn_g128", use_had=True, use_g128=True)
    eval_arm("had128_dyn_protect_o", use_had=True, active_sites={"q_in", "k_in", "v_in", "moe_in"})
    eval_arm("had128_dyn_protect_p1", use_had=True, active_passes=non_p1)
    eval_arm("had128_dyn_protect_o_p1", use_had=True, protect_o_p1=True)
    eval_arm("had128_dyn_g128_protect_o", use_had=True, use_g128=True, active_sites={"q_in", "k_in", "v_in", "moe_in"})
    eval_arm("had128_dyn_g128_protect_o_p1", use_had=True, use_g128=True, protect_o_p1=True)

    # Fast 10-step STE LCTC clipping check ONLY on primary M_R3
    saved_calib = {}
    if is_primary and calib_steps > 0:
        refs_calib = D5.capture_ref_hidden(model, ctrl, calib_seqs, bs=mb)
        ctrl.use_g128 = False; ctrl.protect_o_p1 = False
        print(f"  -> Fast STE calib ({calib_steps} steps, ga={ga}) int8_dyn_clip_per_pass ...", flush=True)
        cl_pp_raw = D5.init_clip_thetas(passes, shared=False)
        cl_pp, m = D5.calibrate_params(model, ctrl, calib_seqs, refs_calib, "dyn", False, False, passes, cl_pp_raw, steps=calib_steps, mb=mb, ga=ga, lr=8e-2)
        eval_arm("int8_dyn_clip_per_pass", shared=False, params=cl_pp, meta=m)
        saved_calib["dyn_clip_per_pass"] = cl_pp

        print(f"  -> Fast STE calib ({calib_steps} steps, ga={ga}) had128_dyn_clip_per_pass ...", flush=True)
        hcl_pp_raw = D5.init_clip_thetas(passes, shared=False)
        hcl_pp, m = D5.calibrate_params(model, ctrl, calib_seqs, refs_calib, "dyn", True, False, passes, hcl_pp_raw, steps=calib_steps, mb=mb, ga=ga, lr=8e-2)
        eval_arm("had128_dyn_clip_per_pass", use_had=True, shared=False, params=hcl_pp, meta=m)
        saved_calib["had128_dyn_clip_per_pass"] = hcl_pp
        del refs_calib

    suite["elapsed_s"] = time.monotonic() - t_m
    ctrl.remove()
    del model, refs_eval
    gc.collect(); torch.cuda.empty_cache()
    return suite, saved_calib


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calib-steps", type=int, default=10)
    ap.add_argument("--eval-bs", type=int, default=4)
    ap.add_argument("--mb", type=int, default=2)
    ap.add_argument("--ga", type=int, default=2)
    ap.add_argument("--max-len", type=int, default=128)
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    calib_seqs, eval_seqs, data_sha = D5.build_datasets(root, tok, max_len=args.max_len)
    src_counts = {}
    for d in eval_seqs:
        src_counts[d["src"]] = src_counts.get(d["src"], 0) + 1
    print(f"DATA_OK sha={data_sha[:16]}... calib={len(calib_seqs)} eval={len(eval_seqs)} src={src_counts}", flush=True)

    had = D5.make_hadamard(128, device="cuda")
    out_dir = root / "d5"
    out_dir.mkdir(parents=True, exist_ok=True)
    results = dict(data_sha=data_sha, calib_n=len(calib_seqs), eval_n=len(eval_seqs), eval_src_counts=src_counts, args=vars(args), suites={})

    for tag, mdir, passes, dpath, is_prim in (
        ("M_R3", str(root / "models/M"), 3, None, True),
        ("B_R3", str(root / "models/B"), 3, None, False),
        ("M_c32_R2", str(root / "models/M"), 2, str(root / "g3_out/g3b_ctrl_c32_kl_best_delta.safetensors"), False),
    ):
        suite, calib_tables = run_suite(tag, mdir, passes, dpath, calib_seqs, eval_seqs, had, is_prim, eval_bs=args.eval_bs, calib_steps=args.calib_steps, mb=args.mb, ga=args.ga)
        results["suites"][tag] = suite
        if is_prim and calib_tables:
            tensors = {f"{tn}.L{li:02d}.{s}.p{p+1}": v.detach().cpu().float().contiguous() for tn, td in calib_tables.items() for (li, s, p), v in td.items()}
            sp = out_dir / "d5_calib_M_R3.safetensors"
            save_file(tensors, str(sp))
            ssha = hashlib.sha256(sp.read_bytes()).hexdigest()
            (out_dir / "d5_calib_M_R3.safetensors.sha256").write_text(ssha + "\n")
            results["calib_M_R3_sha256"] = ssha

    results["elapsed_s"] = time.monotonic() - t0
    results["peak_alloc_GiB"] = torch.cuda.max_memory_allocated() / 2**30
    res_bytes = (json.dumps(results, indent=2, sort_keys=True) + "\n").encode()
    res_path = out_dir / "d5_fast_results.json"
    res_path.write_bytes(res_bytes)
    res_sha = hashlib.sha256(res_bytes).hexdigest()
    (out_dir / "d5_fast_results.json.sha256").write_text(res_sha + "\n")

    drv = pathlib.Path("/content/drive/MyDrive/colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/d5")
    if drv.exists():
        for f in out_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, drv / f.name)
        print(f"MIRRORED_TO_DRIVE {drv}", flush=True)
    print(f"D5_FAST_DONE {res_sha} elapsed_s={results['elapsed_s']:.1f} peak_GiB={results['peak_alloc_GiB']:.2f}", flush=True)


if __name__ == "__main__":
    main()
