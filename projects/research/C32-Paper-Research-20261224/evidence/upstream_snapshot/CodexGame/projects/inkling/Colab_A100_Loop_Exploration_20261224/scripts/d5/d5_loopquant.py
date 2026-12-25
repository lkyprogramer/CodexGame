#!/usr/bin/env python3
"""Direction 5: LoopQuant Cross-Pass Activation Calibration & Drift Diagnostics.

Diagnoses cross-pass activation drift inside Inkling-2-Mini's 12 shared loop-core
layers (L6..L17) across 5 heavy GEMM entry sites (q_in, k_in, v_in, o_in, moe_in),
and evaluates SM89-deployable dynamic/static INT8 mitigations across:
  - M (R3, primary — 15 arms incl. pass/site attribution, selective FP16, PTQ & KL-calib static/dyn-clip, had128)
  - B (R3, cross-model check — 6 core arms)
  - M + B_c32_kl (R2, distilled 2-pass check — 6 core arms)

All model weights stay strictly frozen; only 60 (shared) or 60*R (per-pass) scalar
quantization parameters are calibrated via STE against exact full-200,058-vocab
KL(p_bf16 || p_quant).
"""
import argparse
import gc
import hashlib
import json
import math
import pathlib
import random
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

CORE_LAYERS = list(range(6, 18))
SITES = ("q_in", "k_in", "v_in", "o_in", "moe_in")


def set_seed(seed: int):
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def make_hadamard(n: int = 128, device="cuda") -> torch.Tensor:
    H = torch.tensor([[1.0]], dtype=torch.float32)
    while H.shape[0] < n:
        H = torch.cat([torch.cat([H, H], dim=1), torch.cat([H, -H], dim=1)], dim=0)
    H = H / math.sqrt(n)
    return H.to(device)


def ste_round(x: torch.Tensor) -> torch.Tensor:
    return x + (torch.round(x) - x).detach()


def quant_dyn_tok(x: torch.Tensor, alpha: torch.Tensor | None = None, had: torch.Tensor | None = None) -> torch.Tensor:
    """Symmetric per-token dynamic INT8 activation quantization with optional H128 rotation & clipping ratio alpha."""
    orig_dtype = x.dtype
    xf = x.float()
    if had is not None:
        shape = xf.shape
        xf = torch.matmul(xf.reshape(*shape[:-1], shape[-1] // 128, 128), had).reshape(shape)
    amax = xf.detach().abs().amax(dim=-1, keepdim=True).clamp_min(1e-6)
    clip_val = amax if alpha is None else (amax * alpha)
    scale = (clip_val / 127.0).clamp_min(1e-8)
    q = ste_round((xf / scale).clamp(-127.0, 127.0)) * scale
    if had is not None:
        shape = q.shape
        q = torch.matmul(q.reshape(*shape[:-1], shape[-1] // 128, 128), had).reshape(shape)
    return q.to(orig_dtype)


def quant_static(x: torch.Tensor, scale: torch.Tensor, had: torch.Tensor | None = None) -> torch.Tensor:
    """Symmetric static per-tensor/per-pass INT8 activation quantization."""
    orig_dtype = x.dtype
    xf = x.float()
    if had is not None:
        shape = xf.shape
        xf = torch.matmul(xf.reshape(*shape[:-1], shape[-1] // 128, 128), had).reshape(shape)
    s = scale.clamp_min(1e-8)
    q = ste_round((xf / s).clamp(-127.0, 127.0)) * s
    if had is not None:
        shape = q.shape
        q = torch.matmul(q.reshape(*shape[:-1], shape[-1] // 128, 128), had).reshape(shape)
    return q.to(orig_dtype)


def get_site_module(layer, site: str):
    if site == "q_in":
        return layer.self_attn.q_proj.linear
    if site == "k_in":
        return layer.self_attn.k_proj.linear
    if site == "v_in":
        return layer.self_attn.v_proj.linear
    if site == "o_in":
        return layer.self_attn.o_proj
    if site == "moe_in":
        return layer.mlp.experts
    raise ValueError(f"Unknown site: {site}")


class LoopQuantController:
    """Manages forward_pre_hooks on the 12 core layers x 5 sites."""

    def __init__(self, model, had: torch.Tensor):
        self.model = model
        self.had = had
        self.handles = []
        self.mode = "bypass"  # bypass | telemetry | quant
        self.counters = {}
        self.hook_widths = {}
        self.cur_am = None  # (B, L) bool valid token mask
        self.cur_shape = None
        self.total_calls = 0

        # Quant config
        self.active_passes = None  # set[int] or None (all)
        self.active_sites = None   # set[str] or None (all)
        self.quant_kind = "dyn"    # dyn | static
        self.use_had = False
        self.shared_params = False
        self.params = {}           # (li, site, p) -> Tensor scalar (already transformed: alpha or scale)

        # Telemetry store: (li, site, p) -> dict of lists
        self.tel_stats = {}
        self.tel_ch_energy = {}  # (li, site, p) -> running sum of x^2 per channel

        for li in CORE_LAYERS:
            lyr = model.model.layers[li]
            for site in SITES:
                mod = get_site_module(lyr, site)
                self._register(li, site, mod)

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

            # mode == "quant"
            if self.active_passes is not None and p not in self.active_passes:
                return None
            if self.active_sites is not None and site not in self.active_sites:
                return None

            key = (li, site, 0 if self.shared_params else p)
            had = self.had if self.use_had else None
            if self.quant_kind == "dyn":
                alpha = self.params[key] if key in self.params else None
                xq = quant_dyn_tok(x, alpha=alpha, had=had)
            elif self.quant_kind == "static":
                xq = quant_static(x, self.params[key], had=had)
            else:
                raise ValueError(self.quant_kind)
            return (xq,) + args[1:]

        self.handles.append(mod.register_forward_pre_hook(hook))

    def _record_telemetry(self, li: int, site: str, p: int, x: torch.Tensor):
        with torch.no_grad():
            xf = x.detach().float()
            # Mask valid tokens
            if xf.dim() == 3:
                if self.cur_am is not None:
                    valid = xf[self.cur_am]
                else:
                    valid = xf.reshape(-1, xf.shape[-1])
            elif xf.dim() == 2:
                # moe_in: (B*L, H)
                if self.cur_am is not None:
                    valid = xf[self.cur_am.reshape(-1)]
                else:
                    valid = xf
            else:
                valid = xf.reshape(-1, xf.shape[-1])

            if valid.numel() == 0:
                return
            av = valid.abs()
            amax = av.amax().item()
            flat = av.reshape(-1)
            # Sample up to 65536 values for fast exact-ish quantiles
            if flat.numel() > 65536:
                stride = max(1, flat.numel() // 65536)
                flat_s = flat[::stride]
            else:
                flat_s = flat
            p99 = torch.quantile(flat_s, 0.99).item()
            p999 = torch.quantile(flat_s, 0.999).item()
            m2 = valid.pow(2).mean().item()
            m4 = valid.pow(4).mean().item()
            rms = math.sqrt(max(m2, 1e-12))
            kurt = m4 / max(m2 * m2, 1e-12)
            crest = amax / max(rms, 1e-8)

            # Channel energy (for top-1% outlier share & cross-pass channel mask cosine)
            ch_e = valid.pow(2).sum(dim=0)
            k = (li, site, p)
            if k not in self.tel_ch_energy:
                self.tel_ch_energy[k] = ch_e.cpu().double()
            else:
                self.tel_ch_energy[k] += ch_e.cpu().double()

            # Track per-token stats in batch too
            rec = self.tel_stats.setdefault(k, dict(absmax=[], p99=[], p999=[], rms=[], crest=[], kurt=[], n_tok=0))
            rec["absmax"].append(amax)
            rec["p99"].append(p99)
            rec["p999"].append(p999)
            rec["rms"].append(rms)
            rec["crest"].append(crest)
            rec["kurt"].append(kurt)
            rec["n_tok"] += int(valid.shape[0])

    def reset_counters(self, attention_mask: torch.Tensor | None = None):
        self.counters.clear()
        self.total_calls = 0
        self.cur_am = attention_mask.bool() if attention_mask is not None else None

    def clear_telemetry(self):
        self.tel_stats.clear()
        self.tel_ch_energy.clear()

    def remove(self):
        for h in self.handles:
            h.remove()
        self.handles.clear()


def build_datasets(root: pathlib.Path, tok, max_len: int = 128):
    """Build strictly disjoint calibration (n=24) and held-out eval (n=40) sequences."""
    tr_obj = torch.load(root / "d2/d2_taps_train.pt", map_location="cpu")
    te_obj = torch.load(root / "d2/d2_taps_test.pt", map_location="cpu")

    calib = [it["ids"][:max_len].tolist() for it in tr_obj["items"][:24]]
    eval_seqs = [dict(src="d2_test", ids=it["ids"][:max_len].tolist()) for it in te_obj["items"]]

    # Add 8 formal_confirm items (2 per family)
    fc_lines = [json.loads(l) for l in (root / "formal_confirm.jsonl").read_text().splitlines() if l.strip()]
    by_fam = {}
    for row in fc_lines:
        fam = row.get("family", "unk")
        by_fam.setdefault(fam, []).append(row)
    for fam in sorted(by_fam.keys()):
        for row in by_fam[fam][:2]:
            txt = row.get("prefix", row.get("prompt", "")) + row.get("target", "")
            ids = tok.encode(txt, add_special_tokens=False).ids[:max_len]
            if len(ids) >= 8:
                eval_seqs.append(dict(src=f"confirm_{fam}", ids=ids))

    # Add 8 cases.json items (list of [prefix, target] pairs)
    cases_path = root / "cases.json"
    if cases_path.exists():
        cases = json.loads(cases_path.read_text())
        if isinstance(cases, dict):
            cases = cases.get("cases", list(cases.values()))
        for c in cases[:8]:
            if isinstance(c, (list, tuple)) and len(c) >= 2:
                txt = str(c[0]) + str(c[1])
            elif isinstance(c, dict):
                txt = (c.get("prefix") or c.get("prompt") or c.get("text") or "") + c.get("target", "")
            else:
                txt = str(c)
            ids = tok.encode(txt, add_special_tokens=False).ids[:max_len]
            if len(ids) >= 6:
                eval_seqs.append(dict(src="cases", ids=ids))

    # Also validate on d5_loopquant.py: ensure cases/confirm eval_bs divides or handles short tails cleanly (pad_batch handles arbitrary len <= bs)
    # Wait: score_span uses seq_len - 1, safe for len >= 2.
    digest = hashlib.sha256(json.dumps(dict(calib=calib, eval=eval_seqs)).encode()).hexdigest()
    return calib, eval_seqs, digest


def pad_batch(seqs: list[list[int]], device="cuda"):
    B = len(seqs)
    L_max = max(len(s) for s in seqs)
    x = torch.zeros((B, L_max), device=device, dtype=torch.long)
    am = torch.zeros((B, L_max), device=device, dtype=torch.long)
    for b, s in enumerate(seqs):
        x[b, : len(s)] = torch.tensor(s, device=device, dtype=torch.long)
        am[b, : len(s)] = 1
    return x, am


def score_span(seq_len: int, max_score: int = 64):
    """Return (start_logit_pos, end_logit_pos_excl) predicting ids[start+1 : end+1]."""
    k = min(max_score, seq_len - 1)
    return seq_len - 1 - k, seq_len - 1


def capture_ref_hidden(model, ctrl: LoopQuantController, seqs: list[list[int]], bs: int, max_score: int = 64):
    """Capture exact BF16 last_hidden_state slices at scored positions on CPU (tiny RAM!)."""
    refs = []
    ctrl.mode = "bypass"
    with torch.no_grad():
        for i in range(0, len(seqs), bs):
            chunk = seqs[i : i + bs]
            x, am = pad_batch(chunk)
            ctrl.reset_counters(am)
            h = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
            chunk_refs = []
            for b, s in enumerate(chunk):
                st, en = score_span(len(s), max_score)
                chunk_refs.append(h[b, st:en].detach().cpu())
            refs.append(chunk_refs)
    return refs


def compute_eval_metrics(model, ctrl: LoopQuantController, seqs: list[dict], refs: list[list[torch.Tensor]], bs: int, max_score: int = 64):
    """Evaluate exact full-vocab KL(p_bf16 || p_quant), NLL delta, and top-1 flips per sequence."""
    per_seq = []
    all_kl = []
    all_flips = 0
    all_pos = 0
    si_global = 0
    with torch.no_grad():
        for bi, i in enumerate(range(0, len(seqs), bs)):
            chunk = [d["ids"] for d in seqs[i : i + bs]]
            srcs = [d["src"] for d in seqs[i : i + bs]]
            x, am = pad_batch(chunk)
            ctrl.reset_counters(am)
            h_q = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
            for b, s in enumerate(chunk):
                st, en = score_span(len(s), max_score)
                ref_h = refs[bi][b].to("cuda")
                q_h = h_q[b, st:en]
                tgt = torch.tensor(s[st + 1 : en + 1], device="cuda", dtype=torch.long)

                logits_ref = model.lm_head(ref_h).float()
                logits_q = model.lm_head(q_h).float()
                log_p_ref = F.log_softmax(logits_ref, dim=-1)
                p_ref = log_p_ref.exp()
                log_p_q = F.log_softmax(logits_q, dim=-1)

                # KL(p_ref || p_q) = sum p_ref * (log_p_ref - log_p_q)
                kl_tok = (p_ref * (log_p_ref - log_p_q)).sum(dim=-1).clamp_min(0.0)
                nll_ref = -log_p_ref.gather(-1, tgt.unsqueeze(-1)).squeeze(-1)
                nll_q = -log_p_q.gather(-1, tgt.unsqueeze(-1)).squeeze(-1)
                flips = (logits_ref.argmax(dim=-1) != logits_q.argmax(dim=-1))

                kl_list = kl_tok.cpu().tolist()
                n_pos = len(kl_list)
                n_flips = int(flips.sum().item())
                all_kl.extend(kl_list)
                all_flips += n_flips
                all_pos += n_pos

                kl_sorted = sorted(kl_list)
                p99_i = min(n_pos - 1, int(0.99 * n_pos))
                per_seq.append(dict(
                    seq_idx=si_global,
                    src=srcs[b],
                    n_pos=n_pos,
                    sum_kl=sum(kl_list),
                    mean_kl=statistics.mean(kl_list),
                    p99_kl=kl_sorted[p99_i],
                    max_kl=max(kl_list),
                    n_flips=n_flips,
                    sum_nll_ref=nll_ref.sum().item(),
                    sum_nll_q=nll_q.sum().item(),
                ))
                si_global += 1

    all_kl.sort()
    n = len(all_kl)
    return dict(
        n_seqs=len(per_seq),
        n_pos=all_pos,
        mean_kl=sum(all_kl) / n,
        p95_kl=all_kl[min(n - 1, int(0.95 * n))],
        p99_kl=all_kl[min(n - 1, int(0.99 * n))],
        max_kl=all_kl[-1],
        flip_rate=all_flips / all_pos,
        n_flips=all_flips,
        mean_nll_ref=sum(d["sum_nll_ref"] for d in per_seq) / all_pos,
        mean_nll_q=sum(d["sum_nll_q"] for d in per_seq) / all_pos,
        per_seq=per_seq,
    )


def summarize_telemetry(ctrl: LoopQuantController, passes: int):
    """Aggregate cross-pass drift metrics and outlier channel energy statistics."""
    rows = {}
    summary_by_pass = {}
    for li in CORE_LAYERS:
        for site in SITES:
            ch_vecs = {}
            for p in range(passes):
                k = (li, site, p)
                rec = ctrl.tel_stats[k]
                ce = ctrl.tel_ch_energy[k]
                tot_e = ce.sum().item()
                k_top = max(1, ce.numel() // 100)
                top1_share = torch.topk(ce, k_top).values.sum().item() / max(tot_e, 1e-12)
                ch_vecs[p] = ce

                entry = dict(
                    width=ctrl.hook_widths[(li, site)],
                    absmax_max=max(rec["absmax"]),
                    p99_mean=statistics.mean(rec["p99"]),
                    p999_mean=statistics.mean(rec["p999"]),
                    p999_max=max(rec["p999"]),
                    rms_mean=statistics.mean(rec["rms"]),
                    crest_mean=statistics.mean(rec["crest"]),
                    crest_max=max(rec["crest"]),
                    kurt_mean=statistics.mean(rec["kurt"]),
                    top1pct_ch_share=top1_share,
                    n_tok=rec["n_tok"],
                )
                rows[f"L{li:02d}|{site}|p{p+1}"] = entry
                sb = summary_by_pass.setdefault(f"p{p+1}", dict(p999=[], crest=[], kurt=[], top1pct=[]))
                sb["p999"].append(entry["p999_mean"])
                sb["crest"].append(entry["crest_mean"])
                sb["kurt"].append(entry["kurt_mean"])
                sb["top1pct"].append(entry["top1pct_ch_share"])

            # Cross-pass ratios & channel energy cosine similarity
            p1_v = rows[f"L{li:02d}|{site}|p1"]["p999_mean"]
            pl_v = rows[f"L{li:02d}|{site}|p{passes}"]["p999_mean"]
            cos_1l = F.cosine_similarity(ch_vecs[0].unsqueeze(0), ch_vecs[passes - 1].unsqueeze(0)).item()
            cos_12 = F.cosine_similarity(ch_vecs[0].unsqueeze(0), ch_vecs[1].unsqueeze(0)).item() if passes >= 2 else 1.0
            cos_23 = F.cosine_similarity(ch_vecs[1].unsqueeze(0), ch_vecs[2].unsqueeze(0)).item() if passes >= 3 else None
            rows[f"L{li:02d}|{site}|xpass"] = dict(
                p999_ratio_last_to_p1=pl_v / max(p1_v, 1e-8),
                ch_energy_cos_1_2=cos_12,
                ch_energy_cos_2_3=cos_23,
                ch_energy_cos_1_last=cos_1l,
            )

    agg = {
        pk: {mk: statistics.mean(mv) for mk, mv in md.items()}
        for pk, md in summary_by_pass.items()
    }
    ratios = [rows[f"L{li:02d}|{s}|xpass"]["p999_ratio_last_to_p1"] for li in CORE_LAYERS for s in SITES]
    coss = [rows[f"L{li:02d}|{s}|xpass"]["ch_energy_cos_1_last"] for li in CORE_LAYERS for s in SITES]
    agg["xpass_summary"] = dict(
        p999_ratio_mean=statistics.mean(ratios),
        p999_ratio_max=max(ratios),
        p999_ratio_min=min(ratios),
        ch_cos_1_last_mean=statistics.mean(coss),
        ch_cos_1_last_min=min(coss),
    )
    return dict(per_site_pass=rows, aggregate=agg)


def measure_trajectory_drift(model, ctrl: LoopQuantController, seqs: list[list[int]], passes: int, bs: int = 4):
    """Measure relative L2 error and cosine similarity of post-pass core outputs under int8_dyn_tok vs BF16."""
    # Capture residual exiting layer 17 at each pass
    captured = {}
    pass_i = {"p": 0}
    def mk_hook():
        def fn(m, a, out):
            t = out[0] if isinstance(out, tuple) else out
            captured[pass_i["p"]] = t.detach().float()
            pass_i["p"] += 1
        return fn
    h_out = model.model.layers[17].register_forward_hook(mk_hook())
    stats = {f"p{p+1}": dict(rel_l2=[], cos=[]) for p in range(passes)}
    try:
        with torch.no_grad():
            for i in range(0, min(len(seqs), 16), bs):
                chunk = seqs[i : i + bs]
                x, am = pad_batch(chunk)
                am_b = am.bool()
                # BF16 ref
                captured.clear(); pass_i["p"] = 0
                ctrl.mode = "bypass"; ctrl.reset_counters(am)
                model.model(input_ids=x, attention_mask=am, use_cache=False)
                ref_p = dict(captured)
                # INT8 dyn tok
                captured.clear(); pass_i["p"] = 0
                ctrl.mode = "quant"; ctrl.quant_kind = "dyn"; ctrl.use_had = False
                ctrl.active_passes = None; ctrl.active_sites = None; ctrl.params = {}; ctrl.shared_params = True
                ctrl.reset_counters(am)
                model.model(input_ids=x, attention_mask=am, use_cache=False)
                q_p = dict(captured)
                for p in range(passes):
                    r = ref_p[p][am_b]
                    q = q_p[p][am_b]
                    rel = (q - r).norm() / r.norm().clamp_min(1e-8)
                    cs = F.cosine_similarity(q, r, dim=-1).mean()
                    stats[f"p{p+1}"]["rel_l2"].append(rel.item())
                    stats[f"p{p+1}"]["cos"].append(cs.item())
    finally:
        h_out.remove()
    return {pk: dict(rel_l2_mean=statistics.mean(v["rel_l2"]), cos_mean=statistics.mean(v["cos"])) for pk, v in stats.items()}


def init_static_scales(tel_rows: dict, passes: int, shared: bool, device="cuda"):
    """Initialize static scales from calibration p99.9 / 127 (shared=60 scalars, per-pass=60*R scalars)."""
    raw_params = {}
    for li in CORE_LAYERS:
        for site in SITES:
            if shared:
                p999 = max(tel_rows[f"L{li:02d}|{site}|p{p+1}"]["p999_mean"] for p in range(passes))
                s = max(p999 / 127.0, 1e-6)
                raw_params[(li, site, 0)] = nn.Parameter(torch.tensor(math.log(s), device=device, dtype=torch.float32))
            else:
                for p in range(passes):
                    p999 = tel_rows[f"L{li:02d}|{site}|p{p+1}"]["p999_mean"]
                    s = max(p999 / 127.0, 1e-6)
                    raw_params[(li, site, p)] = nn.Parameter(torch.tensor(math.log(s), device=device, dtype=torch.float32))
    return raw_params


def init_clip_thetas(passes: int, shared: bool, device="cuda"):
    """Initialize learnable clipping ratio alpha = 0.25 + 0.75 * sigmoid(theta) at ~0.97."""
    # sigmoid(3.2) ~= 0.961 -> 0.25 + 0.75*0.961 ~= 0.971
    raw_params = {}
    for li in CORE_LAYERS:
        for site in SITES:
            ps = (0,) if shared else tuple(range(passes))
            for p in ps:
                raw_params[(li, site, p)] = nn.Parameter(torch.tensor(3.2, device=device, dtype=torch.float32))
    return raw_params


def materialize_params(raw_params: dict, quant_kind: str) -> dict:
    if quant_kind == "dyn":
        return {k: 0.25 + 0.75 * torch.sigmoid(v) for k, v in raw_params.items()}
    else:
        return {k: torch.exp(v) for k, v in raw_params.items()}


def calibrate_params(
    model, ctrl: LoopQuantController, calib_seqs: list[list[int]], refs_calib: list[list[torch.Tensor]],
    quant_kind: str, use_had: bool, shared: bool, passes: int,
    raw_params: dict, steps: int = 30, mb: int = 2, ga: int = 4, lr: float = 5e-2, max_score: int = 64,
    seed: int = 4090,
):
    set_seed(seed)
    ctrl.mode = "quant"
    ctrl.quant_kind = quant_kind
    ctrl.use_had = use_had
    ctrl.shared_params = shared
    ctrl.active_passes = None
    ctrl.active_sites = None

    param_list = list(raw_params.values())
    opt = torch.optim.Adam(param_list, lr=lr)
    n_mb = len(calib_seqs) // mb
    history = []
    t0 = time.monotonic()

    for step in range(steps):
        lr_now = lr * (0.1 + 0.9 * 0.5 * (1.0 + math.cos(math.pi * step / max(1, steps - 1))))
        for pg in opt.param_groups:
            pg["lr"] = lr_now
        opt.zero_grad(set_to_none=True)
        step_loss = 0.0
        for g in range(ga):
            bi = (step * ga + g) % n_mb
            chunk = calib_seqs[bi * mb : (bi + 1) * mb]
            x, am = pad_batch(chunk)
            ctrl.params = materialize_params(raw_params, quant_kind)
            ctrl.reset_counters(am)
            h_q = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
            kl_all = []
            for b, s in enumerate(chunk):
                st, en = score_span(len(s), max_score)
                ref_h = refs_calib[bi][b].to("cuda")
                with torch.no_grad():
                    logits_ref = model.lm_head(ref_h).float()
                    log_p_ref = F.log_softmax(logits_ref, dim=-1)
                    p_ref = log_p_ref.exp()
                logits_q = model.lm_head(h_q[b, st:en]).float()
                log_p_q = F.log_softmax(logits_q, dim=-1)
                kl_tok = (p_ref * (log_p_ref - log_p_q)).sum(dim=-1).clamp_min(0.0)
                kl_all.append(kl_tok)
            kl_cat = torch.cat(kl_all, dim=0)
            kt = max(1, int(math.ceil(0.05 * kl_cat.numel())))
            loss = (kl_cat.mean() + 0.15 * torch.topk(kl_cat, kt).values.mean()) / ga
            loss.backward()
            step_loss += loss.item()
        gnorm = torch.nn.utils.clip_grad_norm_(param_list, 5.0).item()
        opt.step()
        if step in (0, 9, 19, steps - 1):
            history.append(dict(step=step, loss=step_loss, gnorm=gnorm, lr=lr_now))
            print(f"    step {step+1:>2}/{steps}: loss={step_loss:.5f} gn={gnorm:.4f}", flush=True)

    # Return detached materialized params + summary
    final_mat = {k: v.detach() for k, v in materialize_params(raw_params, quant_kind).items()}
    vals = [float(v.item()) for v in final_mat.values()]
    return final_mat, dict(
        n_params=len(param_list),
        steps=steps,
        elapsed_s=time.monotonic() - t0,
        history=history,
        param_min=min(vals),
        param_mean=statistics.mean(vals),
        param_max=max(vals),
    )


def run_model_suite(tag: str, model_dir: str, passes: int, delta_path: str | None, calib_seqs, eval_seqs, had: torch.Tensor, is_primary: bool, calib_steps: int, mb: int, ga: int, eval_bs: int):
    print(f"\n==================== MODEL SUITE: {tag} (R={passes}) ====================", flush=True)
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

    ctrl = LoopQuantController(model, had)
    refs_eval = capture_ref_hidden(model, ctrl, [d["ids"] for d in eval_seqs], bs=eval_bs)
    refs_calib_eval = capture_ref_hidden(model, ctrl, calib_seqs, bs=mb)

    suite = dict(tag=tag, passes=passes, arms={})

    # Gate 0 (run strictly on primary model!)
    if is_primary:
        print("--- Gate 0: Identity, H128 orthogonality, STE gradient & VRAM ---", flush=True)
        # 1. Identity check
        ctrl.mode = "bypass"
        id_res = compute_eval_metrics(model, ctrl, eval_seqs[:eval_bs], refs_eval[:1], bs=eval_bs)
        exp_calls = len(CORE_LAYERS) * passes * len(SITES)
        assert id_res["max_kl"] == 0.0 and id_res["flip_rate"] == 0.0 and ctrl.total_calls == exp_calls, (id_res, ctrl.total_calls, exp_calls)
        widths_bad = {f"L{li}|{s}": w for (li, s), w in ctrl.hook_widths.items() if w % 128 != 0}
        assert not widths_bad, f"Non-128-multiple hook widths: {widths_bad}"
        print(f"  GATE0 identity PASS: max_kl=0.0 calls={ctrl.total_calls}/{exp_calls} widths={sorted(set(ctrl.hook_widths.values()))}", flush=True)

        # 2. H128 orthogonality check
        x_t = torch.randn(16, 128 * 18, device="cuda", dtype=torch.float32)
        xr = torch.matmul(x_t.view(16, 18, 128), had)
        xb = torch.matmul(xr, had).view_as(x_t)
        h_err_f32 = (xb - x_t).abs().max().item()
        assert h_err_f32 < 1e-4, f"H128 error too large: {h_err_f32}"
        print(f"  GATE0 had128_ortho PASS: max_abs_err_fp32={h_err_f32:.2e}", flush=True)

        # 3. STE gradient & 1-step VRAM probe
        tp = init_clip_thetas(passes, shared=False, device="cuda")
        # Set theta slightly lower so some tokens clip right away
        for v in tp.values():
            v.data.fill_(2.0)
        torch.cuda.reset_peak_memory_stats()
        ctrl.mode = "quant"; ctrl.quant_kind = "dyn"; ctrl.use_had = False; ctrl.shared_params = False
        ctrl.active_passes = None; ctrl.active_sites = None
        x_p, am_p = pad_batch(calib_seqs[:mb])
        ctrl.params = materialize_params(tp, "dyn")
        ctrl.reset_counters(am_p)
        h_q = model.model(input_ids=x_p, attention_mask=am_p, use_cache=False).last_hidden_state
        loss_p = 0.0
        for b, s in enumerate(calib_seqs[:mb]):
            st, en = score_span(len(s), 64)
            with torch.no_grad():
                lr_ref = F.log_softmax(model.lm_head(refs_calib_eval[0][b].to("cuda")).float(), dim=-1)
                pr_ref = lr_ref.exp()
            lq = F.log_softmax(model.lm_head(h_q[b, st:en]).float(), dim=-1)
            loss_p = loss_p + (pr_ref * (lr_ref - lq)).sum(dim=-1).clamp_min(0.0).mean()
        loss_p.backward()
        gn = math.sqrt(sum((p.grad.item() ** 2) for p in tp.values() if p.grad is not None))
        peak_gb = torch.cuda.max_memory_allocated() / 2**30
        nz = sum(1 for p in tp.values() if p.grad is not None and abs(p.grad.item()) > 0)
        print(f"  GATE0 ste_grad PASS: grad_norm={gn:.5f} nonzero={nz}/{len(tp)} peak_GiB={peak_gb:.2f} (mb={mb})", flush=True)
        assert gn > 0.0 and peak_gb < 38.0, f"STE gate fail: gn={gn} peak={peak_gb}"
        suite["gate0"] = dict(identity_max_kl=id_res["max_kl"], total_calls=ctrl.total_calls, widths=sorted(set(ctrl.hook_widths.values())), had128_err_fp32=h_err_f32, ste_grad_norm=gn, ste_nonzero=nz, ste_peak_GiB=peak_gb)
        del tp, x_p, am_p, h_q, loss_p, lr_ref, pr_ref, lq
        gc.collect(); torch.cuda.empty_cache()

    # Stage 5A: Cross-pass activation drift telemetry (on calibration split!)
    print("--- Stage 5A: Cross-pass activation telemetry (calib split) ---", flush=True)
    ctrl.clear_telemetry()
    ctrl.mode = "telemetry"
    with torch.no_grad():
        for i in range(0, len(calib_seqs), eval_bs):
            chunk = calib_seqs[i : i + eval_bs]
            x, am = pad_batch(chunk)
            ctrl.reset_counters(am)
            model.model(input_ids=x, attention_mask=am, use_cache=False)
    tel = summarize_telemetry(ctrl, passes)
    traj = measure_trajectory_drift(model, ctrl, calib_seqs, passes, bs=eval_bs)
    suite["telemetry"] = tel
    suite["trajectory_drift"] = traj
    print(f"  TEL agg={json.dumps(tel['aggregate'])}", flush=True)
    print(f"  TRAJ drift={json.dumps(traj)}", flush=True)

    def eval_arm(name: str, quant_kind: str, use_had: bool, shared: bool, params: dict, active_passes=None, active_sites=None, meta=None):
        ctrl.mode = "quant"
        ctrl.quant_kind = quant_kind
        ctrl.use_had = use_had
        ctrl.shared_params = shared
        ctrl.params = params
        ctrl.active_passes = active_passes
        ctrl.active_sites = active_sites
        res = compute_eval_metrics(model, ctrl, eval_seqs, refs_eval, bs=eval_bs)
        if meta:
            res["calib"] = meta
        suite["arms"][name] = res
        print(f"  ARM {name:<28}: kl_mean={res['mean_kl']:.5f} p95={res['p95_kl']:.5f} p99={res['p99_kl']:.5f} max={res['max_kl']:.4f} flips={res['flip_rate']:.4f} dNLL={res['mean_nll_q']-res['mean_nll_ref']:+.5f}", flush=True)
        return res

    # Always run core uncalibrated arms
    eval_arm("int8_dyn_tok", "dyn", False, True, {})

    if is_primary:
        # Pass attribution
        for p in range(passes):
            eval_arm(f"int8_dyn_p{p+1}_only", "dyn", False, True, {}, active_passes={p})
        # Site attribution
        eval_arm("int8_dyn_qkv_only", "dyn", False, True, {}, active_sites={"q_in", "k_in", "v_in"})
        eval_arm("int8_dyn_o_only", "dyn", False, True, {}, active_sites={"o_in"})
        eval_arm("int8_dyn_moe_only", "dyn", False, True, {}, active_sites={"moe_in"})
        # Selective-pass / site FP16 protection
        eval_arm("int8_dyn_protect_p1", "dyn", False, True, {}, active_passes={1, 2})
        eval_arm("int8_dyn_protect_p3", "dyn", False, True, {}, active_passes={0, 1})
        eval_arm("int8_dyn_protect_o", "dyn", False, True, {}, active_sites={"q_in", "k_in", "v_in", "moe_in"})

    # Static PTQ (shared vs per-pass)
    st_sh_raw = init_static_scales(tel["per_site_pass"], passes, shared=True)
    st_sh_ptq = {k: v.detach() for k, v in materialize_params(st_sh_raw, "static").items()}
    eval_arm("int8_static_shared_ptq", "static", False, True, st_sh_ptq)

    st_pp_raw = init_static_scales(tel["per_site_pass"], passes, shared=False)
    st_pp_ptq = {k: v.detach() for k, v in materialize_params(st_pp_raw, "static").items()}
    eval_arm("int8_static_per_pass_ptq", "static", False, False, st_pp_ptq)

    # Hadamard-128 dynamic INT8 (zero-param SM89-native!)
    eval_arm("had128_dyn_tok", "dyn", True, True, {})

    saved_calib = {}
    if is_primary:
        # Calibrated static (shared vs per-pass)
        print("  -> Calibrating int8_static_shared_kl ...", flush=True)
        st_sh_kl, m = calibrate_params(model, ctrl, calib_seqs, refs_calib_eval, "static", False, True, passes, st_sh_raw, steps=calib_steps, mb=mb, ga=ga, lr=5e-2)
        eval_arm("int8_static_shared_kl", "static", False, True, st_sh_kl, meta=m)

        print("  -> Calibrating int8_static_per_pass_kl ...", flush=True)
        st_pp_kl, m = calibrate_params(model, ctrl, calib_seqs, refs_calib_eval, "static", False, False, passes, st_pp_raw, steps=calib_steps, mb=mb, ga=ga, lr=5e-2)
        eval_arm("int8_static_per_pass_kl", "static", False, False, st_pp_kl, meta=m)
        saved_calib["static_per_pass_kl"] = st_pp_kl

        # Calibrated dynamic clipping (shared vs per-pass LCTC)
        print("  -> Calibrating int8_dyn_clip_shared ...", flush=True)
        cl_sh_raw = init_clip_thetas(passes, shared=True)
        cl_sh, m = calibrate_params(model, ctrl, calib_seqs, refs_calib_eval, "dyn", False, True, passes, cl_sh_raw, steps=calib_steps, mb=mb, ga=ga, lr=8e-2)
        eval_arm("int8_dyn_clip_shared", "dyn", False, True, cl_sh, meta=m)

    print(f"  -> Calibrating int8_dyn_clip_per_pass ({tag}) ...", flush=True)
    cl_pp_raw = init_clip_thetas(passes, shared=False)
    cl_pp, m = calibrate_params(model, ctrl, calib_seqs, refs_calib_eval, "dyn", False, False, passes, cl_pp_raw, steps=calib_steps, mb=mb, ga=ga, lr=8e-2)
    eval_arm("int8_dyn_clip_per_pass", "dyn", False, False, cl_pp, meta=m)
    saved_calib["dyn_clip_per_pass"] = cl_pp

    print(f"  -> Calibrating had128_dyn_clip_per_pass ({tag}) ...", flush=True)
    hcl_pp_raw = init_clip_thetas(passes, shared=False)
    hcl_pp, m = calibrate_params(model, ctrl, calib_seqs, refs_calib_eval, "dyn", True, False, passes, hcl_pp_raw, steps=calib_steps, mb=mb, ga=ga, lr=8e-2)
    eval_arm("had128_dyn_clip_per_pass", "dyn", True, False, hcl_pp, meta=m)
    saved_calib["had128_dyn_clip_per_pass"] = hcl_pp

    suite["elapsed_s"] = time.monotonic() - t_m
    ctrl.remove()
    del model, refs_eval, refs_calib_eval
    gc.collect(); torch.cuda.empty_cache()
    return suite, saved_calib


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calib-steps", type=int, default=30)
    ap.add_argument("--mb", type=int, default=2)
    ap.add_argument("--ga", type=int, default=4)
    ap.add_argument("--eval-bs", type=int, default=4)
    ap.add_argument("--max-len", type=int, default=128)
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    calib_seqs, eval_seqs, data_sha = build_datasets(root, tok, max_len=args.max_len)
    src_counts = {}
    for d in eval_seqs:
        src_counts[d["src"]] = src_counts.get(d["src"], 0) + 1
    print(f"DATA_OK sha={data_sha[:16]}... calib={len(calib_seqs)} eval={len(eval_seqs)} src={src_counts}", flush=True)

    had = make_hadamard(128, device="cuda")
    out_dir = root / "d5"
    out_dir.mkdir(parents=True, exist_ok=True)

    results = dict(
        data_sha=data_sha,
        calib_n=len(calib_seqs),
        eval_n=len(eval_seqs),
        eval_src_counts=src_counts,
        args=vars(args),
        suites={},
    )

    configs = [
        ("M_R3", str(root / "models/M"), 3, None, True),
        ("B_R3", str(root / "models/B"), 3, None, False),
        ("M_c32_R2", str(root / "models/M"), 2, str(root / "g3_out/g3b_ctrl_c32_kl_best_delta.safetensors"), False),
    ]
    for tag, mdir, passes, dpath, is_prim in configs:
        suite, calib_tables = run_model_suite(
            tag, mdir, passes, dpath, calib_seqs, eval_seqs, had, is_prim,
            calib_steps=args.calib_steps, mb=args.mb, ga=args.ga, eval_bs=args.eval_bs,
        )
        results["suites"][tag] = suite
        if is_prim:
            tensors = {}
            for tname, td in calib_tables.items():
                for (li, site, p), val in td.items():
                    tensors[f"{tname}.L{li:02d}.{site}.p{p+1}"] = val.detach().cpu().float().contiguous()
            st_p = out_dir / "d5_calib_M_R3.safetensors"
            save_file(tensors, str(st_p))
            st_sha = hashlib.sha256(st_p.read_bytes()).hexdigest()
            (out_dir / "d5_calib_M_R3.safetensors.sha256").write_text(st_sha + "\n")
            results["calib_M_R3_sha256"] = st_sha

    results["elapsed_s"] = time.monotonic() - t0
    results["peak_alloc_GiB"] = torch.cuda.max_memory_allocated() / 2**30
    res_bytes = (json.dumps(results, indent=2, sort_keys=True) + "\n").encode()
    res_path = out_dir / "d5_results.json"
    res_path.write_bytes(res_bytes)
    res_sha = hashlib.sha256(res_bytes).hexdigest()
    (out_dir / "d5_results.json.sha256").write_text(res_sha + "\n")

    # Copy to Drive ONLY if dir already exists (never mkdir on VM to avoid DriveFS duplicates!)
    drv = pathlib.Path("/content/drive/MyDrive/colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/d5")
    if drv.exists():
        for f in out_dir.iterdir():
            if f.is_file():
                shutil.copy2(f, drv / f.name)
        print(f"MIRRORED_TO_DRIVE {drv}", flush=True)
    else:
        print(f"DRIVE_D5_NOT_VISIBLE_YET {drv} (outputs saved locally in {out_dir})", flush=True)

    print(f"D5_DONE {res_sha} elapsed_s={results['elapsed_s']:.1f} peak_GiB={results['peak_alloc_GiB']:.2f}", flush=True)


if __name__ == "__main__":
    main()
