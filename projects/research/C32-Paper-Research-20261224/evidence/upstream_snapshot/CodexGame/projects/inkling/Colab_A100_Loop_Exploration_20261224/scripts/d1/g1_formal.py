#!/usr/bin/env python3
"""Formal G1 evaluation on formal_dev.jsonl for one model (B or M) in an isolated subprocess.

Usage:
  python -B g1_formal.py --model B --data formal_dev.jsonl --out g1_formal_B.json.gz
"""
import argparse
import gzip
import hashlib
import json
import math
import pathlib
import sys
import time

import tokenizers
import torch
import torch.nn.functional as F

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L

EXPECTED_SHARD_SIZE = 19526019168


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, choices=["B", "M"])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    model_dir = root / "models" / args.model
    pins = json.loads((root / "pins.json").read_text())
    pin = pins[args.model]
    fast_verify_model_dir(model_dir, pin)

    torch.manual_seed(4090)
    tok = tokenizers.Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids

    data_path = root / args.data
    data_sha = hashlib.sha256(data_path.read_bytes()).hexdigest()
    items = [json.loads(line) for line in data_path.read_text().splitlines() if line.strip()]
    for it in items:
        a, b = enc(it["prefix"]), enc(it["target"])
        assert a and b and len(a) + len(b) <= 512, (it["case_id"], len(a), len(b))
        assert a + b == enc(it["prefix"] + it["target"]), it["case_id"]
        it["_a"], it["_b"] = a, b

    # Load model once at R=3; verify in-process loop_num_passes switching against pilot cases.json
    t_load = time.monotonic()
    m = L.load_text_model(str(model_dir), passes=3).eval()
    torch.cuda.synchronize()
    load_s = time.monotonic() - t_load
    assert not any(p.requires_grad for p in m.parameters())
    assert len(m.model.layers) == 24

    pilot_cases = json.loads((root / "cases.json").read_text())[:2]
    pilot_check = {}
    with torch.no_grad():
        for r in (3, 2):
            m.config.loop_num_passes = r
            vals = []
            for pfx, tgt in pilot_cases:
                a, b = enc(pfx), enc(tgt)
                x = torch.tensor([a + b], device="cuda", dtype=torch.long)
                h = L.forward_hidden(m, x)
                logits = m.logit_softcap(m.lm_head(h[0, len(a) - 1 : -1]).float())
                loss = F.cross_entropy(logits, x[0, len(a) :], reduction="none")
                vals.append(loss.tolist())
            pilot_check[str(r)] = vals
    print(f"PILOT_SWITCH_CHECK {args.model}", pilot_check, flush=True)

    # Save R=3 FP32 log_probs on CPU to compute exact full-vocab KL(P3 || P2) and KL(P3 || P1)
    r3_logp = {}
    results = {"3": [], "2": [], "1": []}

    torch.cuda.reset_peak_memory_stats()
    t_score = time.monotonic()

    for r in (3, 2, 1):
        m.config.loop_num_passes = r
        layer17 = m.model.layers[17]
        captured = []

        def hook_l17(mod, inp, out):
            hs = out[0] if isinstance(out, tuple) else out
            captured.append(hs.detach().float())

        handle = layer17.register_forward_hook(hook_l17) if r == 3 else None
        try:
            with torch.no_grad():
                for idx, it in enumerate(items):
                    a, b = it["_a"], it["_b"]
                    x = torch.tensor([a + b], device="cuda", dtype=torch.long)
                    captured.clear()
                    h = L.forward_hidden(m, x)
                    logits = m.logit_softcap(m.lm_head(h[0, len(a) - 1 : -1]).float())
                    assert logits.shape == (len(b), 200058) and torch.isfinite(logits).all().item()

                    logp = F.log_softmax(logits, dim=-1)
                    nll = F.cross_entropy(logits, x[0, len(a) :], reduction="none").tolist()
                    top1_ids = logits.argmax(-1).tolist()

                    l0 = logits[0]
                    top2 = torch.topk(l0, 2).values
                    margin0 = float((top2[0] - top2[1]).item())
                    rank0 = int((l0 > l0[b[0]]).sum().item())

                    cos_d21_d32 = None
                    if r == 3:
                        assert len(captured) == 3, f"expected 3 passes on L17, got {len(captured)}"
                        s_pos, e_pos = len(a) - 1, len(a) + len(b) - 1
                        z1 = captured[0][0, s_pos:e_pos]
                        z2 = captured[1][0, s_pos:e_pos]
                        z3 = captured[2][0, s_pos:e_pos]
                        d21 = z2 - z1
                        d32 = z3 - z2
                        cos_vals = F.cosine_similarity(d21, d32, dim=-1, eps=1e-8).tolist()
                        cos_d21_d32 = [float(v) for v in cos_vals]
                        r3_logp[it["case_id"]] = logp.cpu()
                        kl_from_r3 = [0.0] * len(b)
                    else:
                        lp3 = r3_logp[it["case_id"]].to(logp.device)
                        p3 = lp3.exp()
                        kl_vec = (p3 * (lp3 - logp)).sum(dim=-1)
                        kl_from_r3 = [float(v) for v in kl_vec.tolist()]

                    # Greedy teacher-free multi-token generation (len(b) steps)
                    gen_ids = [int(top1_ids[0])]
                    if len(b) > 1:
                        cur = list(a) + [gen_ids[0]]
                        for _ in range(len(b) - 1):
                            xg = torch.tensor([cur], device="cuda", dtype=torch.long)
                            hg = L.forward_hidden(m, xg)
                            lg = m.logit_softcap(m.lm_head(hg[0, -1:]).float())
                            nxt = int(lg[0].argmax(-1).item())
                            gen_ids.append(nxt)
                            cur.append(nxt)

                    results[str(r)].append(dict(
                        case_id=it["case_id"],
                        group_id=it["group_id"],
                        family=it["family"],
                        variant=it["variant"],
                        prefix_len=len(a),
                        target_ids=b,
                        top1_ids=top1_ids,
                        gen_ids=gen_ids,
                        nll=[float(v) for v in nll],
                        mean_nll=float(sum(nll) / len(nll)),
                        exact_tf_match=(top1_ids == b),
                        greedy_exact_match=(gen_ids == b),
                        margin0=margin0,
                        rank0=rank0,
                        kl_from_r3=kl_from_r3,
                        cos_d21_d32=cos_d21_d32,
                    ))
                    if (idx + 1) % 16 == 0:
                        print(f"[{args.model} R{r}] {idx + 1}/{len(items)} done", flush=True)
        finally:
            if handle is not None:
                handle.remove()

    torch.cuda.synchronize()
    score_s = time.monotonic() - t_score
    out = dict(
        model=args.model,
        revision=pin["revision"],
        data_file=args.data,
        data_sha256=data_sha,
        n_items=len(items),
        chunk=L.CHUNK,
        load_s=load_s,
        score_s=score_s,
        elapsed_s=time.monotonic() - t0,
        peak_allocated=torch.cuda.max_memory_allocated(),
        peak_reserved=torch.cuda.max_memory_reserved(),
        pilot_check=pilot_check,
        results=results,
    )
    payload = gzip.compress(json.dumps(out, allow_nan=False, sort_keys=True).encode())
    out_path = root / args.out
    out_path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (root / (args.out + ".sha256")).write_text(digest + "\n")
    print(f"G1_FORMAL_DONE {args.model} {digest} load_s={load_s:.2f} score_s={score_s:.2f} peak_alloc_GiB={out['peak_allocated']/2**30:.2f}", flush=True)


if __name__ == "__main__":
    main()
