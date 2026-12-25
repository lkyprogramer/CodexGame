#!/usr/bin/env python3
"""G3 Turn 2: Frozen Blind Holdout Evaluation on formal_confirm.jsonl + OOD + M Transfer.

Parts:
  A: formal_confirm.jsonl (n=64, bs=16, LPW_CHUNK=32) on B: B0, F3, B1_8, all 10 trained arms (R2, R3, R1_8).
  B: formal_confirm.jsonl (n=64, bs=1, LPW_CHUNK=8) on B: B0, F3, B1_8, g3b_ctrl_c22_hard (R2), g3b_ctrl_c32_kl (R2, R3).
  C: cases.json (n=8 OOD, bs=1, LPW_CHUNK=8) on B: B0, F3, g3b_ctrl_c22_hard (R2), g3b_ctrl_c32_kl (R2, R3).
  D: formal_confirm.jsonl (n=64, bs=16, LPW_CHUNK=32) on M: native M (R2, R3) vs M + B's g3b_ctrl_c32_kl delta (R2, R3).
"""
import argparse
import gc
import gzip
import hashlib
import json
import pathlib
import statistics
import sys
import time

import tokenizers
import torch
import torch.nn.functional as F
from safetensors.torch import load_file

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L
import g3_train as T

CTRL_ALL_ARMS = [
    "g3b_ctrl_c22_hard",
    "g3b_ctrl_c32_hard",
    "g3b_ctrl_c32_kl",
    "g3b_ctrl_c32_kl_s4091",
    "g3b_ctrl_c32_kl_s4092",
    "g3b_ctrl_gt_ref",
]
G3A_ARMS = ["g3a_c22_hard", "g3a_c32_hard", "g3a_c32_kl"]
LORA_ARMS = ["g3b_lora_c32_kl"]


def load_confirm_items(root: pathlib.Path, tok, filename: str):
    p = root / filename
    raw = p.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    items = [json.loads(ln) for ln in raw.decode().splitlines() if ln.strip()]
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids
    for it in items:
        a, b = enc(it["prefix"]), enc(it["target"])
        assert a and b and a + b == enc(it["prefix"] + it["target"]), f"merge on {it['case_id']}"
        it["_a"], it["_b"] = a, b
    return items, sha


def load_ood_cases(root: pathlib.Path, tok):
    p = root / "cases.json"
    raw = json.loads(p.read_text())
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids
    items = []
    for idx, (pref, tgt) in enumerate(raw):
        a, b = enc(pref), enc(tgt)
        assert a and b
        items.append(dict(case_id=f"ood_{idx}", prefix=pref, target=tgt, _a=a, _b=b))
    return items


def eval_items(model, items, batch_size=16, return_logits=False):
    nlls, exacts, logits_list = [], [], []
    with torch.no_grad():
        if batch_size <= 1:
            for it in items:
                a, b = it["_a"], it["_b"]
                la, lb = len(a), len(b)
                x = torch.tensor([a + b], device="cuda", dtype=torch.long)
                h = model.model(input_ids=x, use_cache=False).last_hidden_state
                logits = model.logit_softcap(model.lm_head(h[0, la - 1 : la + lb - 1]).float())
                target = x[0, la : la + lb]
                loss = F.cross_entropy(logits, target, reduction="none")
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
                h = model.model(input_ids=x, attention_mask=am, use_cache=False).last_hidden_state
                for j, it in enumerate(chunk):
                    la, lb = len(it["_a"]), len(it["_b"])
                    logits = model.logit_softcap(model.lm_head(h[j, la - 1 : la + lb - 1]).float())
                    target = x[j, la : la + lb]
                    loss = F.cross_entropy(logits, target, reduction="none")
                    nlls.append(float(loss.mean().item()))
                    exacts.append(logits.argmax(-1).tolist() == it["_b"])
                    if return_logits:
                        logits_list.append(logits.cpu())
    return dict(
        mean_nll=statistics.mean(nlls),
        acc=statistics.mean(exacts),
        nlls=nlls,
        exacts=exacts,
        logits=logits_list if return_logits else None,
    )


def strip_logits(d):
    return {k: v for k, v in d.items() if k != "logits"}


def load_verified_delta(g3_dir: pathlib.Path, arm_name: str, named: dict):
    dp = g3_dir / f"{arm_name}_best_delta.safetensors"
    sha_p = g3_dir / f"{arm_name}_best_delta.safetensors.sha256"
    exp = sha_p.read_text().strip()
    got = hashlib.sha256(dp.read_bytes()).hexdigest()
    assert got == exp, f"Delta SHA mismatch for {arm_name}: got {got}, exp {exp}"
    sd = load_file(str(dp), device="cpu")
    assert set(sd.keys()) == set(named.keys()), f"Key mismatch for {arm_name}: {set(sd.keys()) ^ set(named.keys())}"
    with torch.no_grad():
        for k, param in named.items():
            t = sd[k]
            assert tuple(t.shape) == tuple(param.shape), f"Shape mismatch {k}"
            param.copy_(t.to(device=param.device, dtype=param.dtype))
    return got


def zero_named(named: dict):
    with torch.no_grad():
        for param in named.values():
            param.zero_()


def max_logits_diff(a_list, b_list):
    return max(float((a - b).abs().max().item()) for a, b in zip(a_list, b_list))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm-data", default="formal_confirm.jsonl")
    ap.add_argument("--g3-dir", default="g3_out")
    ap.add_argument("--out", default="g3_out/g3_confirm_results.json.gz")
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    g3_dir = root / args.g3_dir
    pins = json.loads((root / "pins.json").read_text())
    for tag in ("B", "M"):
        T.fast_verify_model_dir(root / "models" / tag, pins[tag])

    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    confirm_items, confirm_sha = load_confirm_items(root, tok, args.confirm_data)
    ood_items = load_ood_cases(root, tok)
    tgt_lens = sorted({len(it["_b"]) for it in confirm_items})
    print(f"CONFIRM_DATA n={len(confirm_items)} sha={confirm_sha[:16]} target_tok_lens={tgt_lens}", flush=True)

    # ===== PART A: Blind Holdout on B (bs=16, LPW_CHUNK=32) =====
    L.CHUNK = 32
    m = L.load_text_model(str(root / "models/B"), passes=3).eval()
    m.config.loop_num_passes = 2
    b0_a = eval_items(m, confirm_items, batch_size=16)
    m.config.loop_num_passes = 3
    f3_a = eval_items(m, confirm_items, batch_size=16)
    m.config.loop_num_passes = 1
    b1_8_a = eval_items(m, confirm_items[:8], batch_size=8, return_logits=True)
    print(f"PART_A BASE B0={b0_a['mean_nll']:.4f}(acc={b0_a['acc']:.3f}) F3={f3_a['mean_nll']:.4f}(acc={f3_a['acc']:.3f}) B1_8={b1_8_a['mean_nll']:.4f}", flush=True)

    part_a_arms = {}
    def eval_group(arms_list, scope, check_r1_zero: bool):
        nonlocal m
        del m
        gc.collect()
        torch.cuda.empty_cache()
        m = L.load_text_model(str(root / "models/B"), passes=3).eval()
        named = T.attach_scope(m, scope)
        for arm in arms_list:
            zero_named(named)
            dsha = load_verified_delta(g3_dir, arm, named)
            m.config.loop_num_passes = 2
            r2 = eval_items(m, confirm_items, batch_size=16)
            m.config.loop_num_passes = 3
            r3 = eval_items(m, confirm_items, batch_size=16)
            m.config.loop_num_passes = 1
            r1 = eval_items(m, confirm_items[:8], batch_size=8, return_logits=True)
            r1_diff = max_logits_diff(b1_8_a["logits"], r1["logits"])
            if check_r1_zero:
                assert r1_diff == 0.0, f"R1 shifted for controller-only arm {arm}: {r1_diff}"
            part_a_arms[arm] = dict(
                scope=scope,
                delta_sha256=dsha,
                R2=strip_logits(r2),
                R3=strip_logits(r3),
                R1_8_mean_nll=r1["mean_nll"],
                R1_8_max_abs_logits_diff=r1_diff,
            )
            print(
                f"PART_A {arm:<22} R2={r2['mean_nll']:.4f}(acc={r2['acc']:.3f}) "
                f"R3={r3['mean_nll']:.4f}(acc={r3['acc']:.3f}) R1_diff={r1_diff:.6g}",
                flush=True,
            )
        del named

    eval_group(CTRL_ALL_ARMS, "ctrl_all", check_r1_zero=True)
    eval_group(G3A_ARMS, "l06_v_forget", check_r1_zero=True)
    eval_group(LORA_ARMS, "ctrl_all_lora", check_r1_zero=False)
    del m
    gc.collect()
    torch.cuda.empty_cache()

    # ===== PART B (confirm bs=1, CHUNK=8) & PART C (OOD cases.json bs=1, CHUNK=8) =====
    L.CHUNK = 8
    m = L.load_text_model(str(root / "models/B"), passes=3).eval()
    m.config.loop_num_passes = 2
    b0_b = eval_items(m, confirm_items, batch_size=1)
    ood_b0 = eval_items(m, ood_items, batch_size=1)
    m.config.loop_num_passes = 3
    f3_b = eval_items(m, confirm_items, batch_size=1)
    ood_f3 = eval_items(m, ood_items, batch_size=1)
    m.config.loop_num_passes = 1
    b1_8_b = eval_items(m, confirm_items[:8], batch_size=1, return_logits=True)
    print(
        f"PART_B BASE (bs=1,CH=8) B0={b0_b['mean_nll']:.4f}(acc={b0_b['acc']:.3f}) F3={f3_b['mean_nll']:.4f}(acc={f3_b['acc']:.3f}) | "
        f"OOD B0={ood_b0['mean_nll']:.4f} F3={ood_f3['mean_nll']:.4f}",
        flush=True,
    )

    named = T.attach_scope(m, "ctrl_all")
    part_b_arms = {}
    part_c_arms = {}
    for arm, do_r3 in (("g3b_ctrl_c22_hard", False), ("g3b_ctrl_c32_kl", True)):
        zero_named(named)
        dsha = load_verified_delta(g3_dir, arm, named)
        m.config.loop_num_passes = 2
        r2_b = eval_items(m, confirm_items, batch_size=1)
        ood_r2 = eval_items(m, ood_items, batch_size=1)
        m.config.loop_num_passes = 1
        r1_b = eval_items(m, confirm_items[:8], batch_size=1, return_logits=True)
        r1_diff_b = max_logits_diff(b1_8_b["logits"], r1_b["logits"])
        assert r1_diff_b == 0.0, f"Part B R1 shifted for {arm}: {r1_diff_b}"
        eb = dict(delta_sha256=dsha, R2=strip_logits(r2_b), R1_8_max_abs_logits_diff=r1_diff_b)
        ec = dict(delta_sha256=dsha, R2=strip_logits(ood_r2))
        if do_r3:
            m.config.loop_num_passes = 3
            eb["R3"] = strip_logits(eval_items(m, confirm_items, batch_size=1))
            ec["R3"] = strip_logits(eval_items(m, ood_items, batch_size=1))
        part_b_arms[arm] = eb
        part_c_arms[arm] = ec
        r3_s = f" R3={eb['R3']['mean_nll']:.4f}(acc={eb['R3']['acc']:.3f})" if do_r3 else ""
        or3_s = f" R3={ec['R3']['mean_nll']:.4f}" if do_r3 else ""
        print(
            f"PART_B {arm:<20} R2={r2_b['mean_nll']:.4f}(acc={r2_b['acc']:.3f}){r3_s} R1_diff={r1_diff_b:.6g} | "
            f"OOD R2={ood_r2['mean_nll']:.4f}{or3_s}",
            flush=True,
        )
    del m, named
    gc.collect()
    torch.cuda.empty_cache()

    # ===== PART D: Zero-Shot Cross-Model Transfer (M + B's g3b_ctrl_c32_kl delta) =====
    L.CHUNK = 32
    mM = L.load_text_model(str(root / "models/M"), passes=3).eval()
    mM.config.loop_num_passes = 2
    m_nat_r2 = eval_items(mM, confirm_items, batch_size=16)
    mM.config.loop_num_passes = 3
    m_nat_r3 = eval_items(mM, confirm_items, batch_size=16)
    namedM = T.attach_scope(mM, "ctrl_all")
    dsha_m = load_verified_delta(g3_dir, "g3b_ctrl_c32_kl", namedM)
    mM.config.loop_num_passes = 2
    m_tr_r2 = eval_items(mM, confirm_items, batch_size=16)
    mM.config.loop_num_passes = 3
    m_tr_r3 = eval_items(mM, confirm_items, batch_size=16)
    print(
        f"PART_D M native: R2={m_nat_r2['mean_nll']:.4f}(acc={m_nat_r2['acc']:.3f}) R3={m_nat_r3['mean_nll']:.4f}(acc={m_nat_r3['acc']:.3f}) | "
        f"M+B_c32_kl: R2={m_tr_r2['mean_nll']:.4f}(acc={m_tr_r2['acc']:.3f}) R3={m_tr_r3['mean_nll']:.4f}(acc={m_tr_r3['acc']:.3f})",
        flush=True,
    )
    del mM, namedM
    gc.collect()
    torch.cuda.empty_cache()

    elapsed_s = time.monotonic() - t0
    peak = torch.cuda.max_memory_allocated()
    out = dict(
        confirm_data=args.confirm_data,
        confirm_sha256=confirm_sha,
        confirm_n=len(confirm_items),
        confirm_target_tok_lens=tgt_lens,
        elapsed_s=elapsed_s,
        peak_allocated=peak,
        part_a=dict(
            bs=16, lpw_chunk=32,
            B0=strip_logits(b0_a), F3=strip_logits(f3_a), B1_8_mean_nll=b1_8_a["mean_nll"],
            arms=part_a_arms,
        ),
        part_b=dict(
            bs=1, lpw_chunk=8,
            B0=strip_logits(b0_b), F3=strip_logits(f3_b), B1_8_mean_nll=b1_8_b["mean_nll"],
            arms=part_b_arms,
        ),
        part_c_ood=dict(
            bs=1, lpw_chunk=8,
            case_ids=[it["case_id"] for it in ood_items],
            B0=strip_logits(ood_b0), F3=strip_logits(ood_f3),
            arms=part_c_arms,
        ),
        part_d_transfer_M=dict(
            bs=16, lpw_chunk=32,
            donor_arm="g3b_ctrl_c32_kl",
            donor_delta_sha256=dsha_m,
            M_native=dict(R2=strip_logits(m_nat_r2), R3=strip_logits(m_nat_r3)),
            M_plus_B_c32_kl=dict(R2=strip_logits(m_tr_r2), R3=strip_logits(m_tr_r3)),
        ),
    )
    payload = gzip.compress(json.dumps(out, allow_nan=False, sort_keys=True).encode())
    out_p = root / args.out
    out_p.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (root / (args.out + ".sha256")).write_text(digest + "\n")
    print(f"G3_CONFIRM_DONE {args.out} {digest} elapsed_s={elapsed_s:.1f} peak_GiB={peak/2**30:.2f}", flush=True)


if __name__ == "__main__":
    main()
