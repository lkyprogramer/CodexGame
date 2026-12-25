#!/usr/bin/env python3
"""G3-0: Generate paired R2 and R3 teacher targets on formal_train.jsonl.

Uses right-padded batching with explicit attention_mask and fixed LPW_CHUNK.
Saves compact top-64 log-prob summaries + top-1/top-2/margin/KL per item.
"""
import argparse
import collections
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

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import lpw_model as L

EXPECTED_SHARD_SIZE = 19526019168
TOPK = 64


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


def run_depth(m, items, batch_size):
    out = []
    with torch.no_grad():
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
                la = len(it["_a"])
                gt_id = it["_b"][0]
                logits = m.logit_softcap(m.lm_head(h[j, la - 1]).float())
                lps = F.log_softmax(logits, dim=-1)
                top_vals, top_ids = torch.topk(logits, k=2, dim=-1)
                tk_lps, tk_ids = torch.topk(lps, k=TOPK, dim=-1)
                top1_id = int(top_ids[0].item())
                top2_id = int(top_ids[1].item())
                margin = float((top_vals[0] - top_vals[1]).item())
                gt_nll = float((-lps[gt_id]).item())
                tk_lps_list = [float(v) for v in tk_lps.cpu().tolist()]
                tk_ids_list = [int(v) for v in tk_ids.cpu().tolist()]
                tk_mass = float(tk_lps.exp().sum().item())
                out.append(dict(
                    top1_id=top1_id,
                    top2_id=top2_id,
                    margin=margin,
                    gt_nll=gt_nll,
                    gt_correct=(top1_id == gt_id),
                    top64_ids=tk_ids_list,
                    top64_lps=tk_lps_list,
                    top64_mass=tk_mass,
                    _lps_cpu=lps.cpu(),
                ))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="B", choices=["B", "M"])
    ap.add_argument("--data", default="formal_train.jsonl")
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--out", default="g3_teachers_B.json.gz")
    args = ap.parse_args()

    t0 = time.monotonic()
    root = pathlib.Path(__file__).resolve().parent
    pins = json.loads((root / "pins.json").read_text())
    fast_verify_model_dir(root / "models" / args.model, pins[args.model])

    data_path = root / args.data
    data_bytes = data_path.read_bytes()
    data_sha = hashlib.sha256(data_bytes).hexdigest()
    items = [json.loads(line) for line in data_bytes.decode().splitlines() if line.strip()]

    tok = tokenizers.Tokenizer.from_file(str(root / "models/B/tokenizer.json"))
    enc = lambda s: tok.encode(s, add_special_tokens=False).ids
    for it in items:
        a, b = enc(it["prefix"]), enc(it["target"])
        assert a and b and a + b == enc(it["prefix"] + it["target"]), f"boundary merge on {it['case_id']}"
        assert len(b) == 1, f"expected single-token target on {it['case_id']}, got len={len(b)} ({it['target']!r})"
        it["_a"], it["_b"] = a, b

    m = L.load_text_model(str(root / "models" / args.model), passes=3).eval()
    m.config.loop_num_passes = 2
    r2 = run_depth(m, items, args.batch_size)
    m.config.loop_num_passes = 3
    r3 = run_depth(m, items, args.batch_size)

    rows = []
    for it, a2, a3 in zip(items, r2, r3):
        # Exact KL(P3_top64_renorm || P2_full_vocab)
        idx3 = torch.tensor(a3["top64_ids"], dtype=torch.long)
        l3 = torch.tensor(a3["top64_lps"], dtype=torch.float32)
        p3 = F.softmax(l3, dim=-1)
        log_p3 = torch.log(p3.clamp_min(1e-12))
        log_q2 = a2["_lps_cpu"][idx3]
        kl32 = float((p3 * (log_p3 - log_q2)).sum().item())

        e2 = {k: v for k, v in a2.items() if k != "_lps_cpu"}
        e3 = {k: v for k, v in a3.items() if k != "_lps_cpu"}
        rows.append(dict(
            case_id=it["case_id"],
            group_id=it["group_id"],
            family=it["family"],
            gt_id=it["_b"][0],
            gt_text=it["target"],
            prefix_len=len(it["_a"]),
            disagree=(e2["top1_id"] != e3["top1_id"]),
            kl_r3_r2_top64=kl32,
            R2=e2,
            R3=e3,
        ))

    n = len(rows)
    disagree_n = sum(r["disagree"] for r in rows)
    assert disagree_n > 0, "No R2 vs R3 top-1 disagreements found!"

    def summarize(subset, tag):
        m2 = statistics.mean(r["R2"]["gt_nll"] for r in subset)
        m3 = statistics.mean(r["R3"]["gt_nll"] for r in subset)
        acc2 = statistics.mean(r["R2"]["gt_correct"] for r in subset)
        acc3 = statistics.mean(r["R3"]["gt_correct"] for r in subset)
        dis = sum(r["disagree"] for r in subset)
        fix = sum((not r["R2"]["gt_correct"]) and r["R3"]["gt_correct"] for r in subset)
        brk = sum(r["R2"]["gt_correct"] and (not r["R3"]["gt_correct"]) for r in subset)
        kl = statistics.mean(r["kl_r3_r2_top64"] for r in subset)
        mass3 = statistics.mean(r["R3"]["top64_mass"] for r in subset)
        print(
            f"  {tag:<12} n={len(subset):3d} dis={dis:2d}({100*dis/len(subset):4.1f}%) "
            f"L2={m2:.3f} L3={m3:.3f} G={m2-m3:+.3f} "
            f"Acc2={acc2:.3f} Acc3={acc3:.3f} Fix={fix:2d} Brk={brk:2d} "
            f"KL32={kl:.4f} mass64={mass3:.4f}",
            flush=True,
        )

    elapsed_s = time.monotonic() - t0
    peak = torch.cuda.max_memory_allocated()
    print(f"G3_TEACHERS model={args.model} rev={pins[args.model]['revision'][:8]} data_sha={data_sha[:12]} bs={args.batch_size} chunk={L.CHUNK}")
    for fam in sorted({r["family"] for r in rows}):
        summarize([r for r in rows if r["family"] == fam], fam)
    summarize(rows, "ALL")

    out = dict(
        model=args.model,
        revision=pins[args.model]["revision"],
        data_file=args.data,
        data_sha256=data_sha,
        batch_size=args.batch_size,
        lpw_chunk=L.CHUNK,
        topk=TOPK,
        n=n,
        disagree_count=disagree_n,
        elapsed_s=elapsed_s,
        peak_allocated=peak,
        rows=rows,
    )
    payload = gzip.compress(json.dumps(out, allow_nan=False, sort_keys=True).encode())
    out_path = root / args.out
    out_path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    (root / (args.out + ".sha256")).write_text(digest + "\n")
    print(f"G3_TEACHERS_DONE {args.out} {digest} elapsed_s={elapsed_s:.1f} peak_alloc_GiB={peak/2**30:.2f}", flush=True)


if __name__ == "__main__":
    main()
