#!/usr/bin/env python3
"""T52 LPW03 first-round training (lpw03_contract.json): one arm of the token-budget screen, R_L = 1.
usage: lpw03_train.py plan GEN_DIR                       budget, order and windows of both arms (CPU only, JSON)
       lpw03_train.py train MODEL GEN_DIR ARM OUT_DIR    train E-S11 (R1 teacher) or E-W31 (R3 teacher)"""
import hashlib
import json
import os
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
ARMS = {"E-S11": 1, "E-W31": 3}
WINDOW, SEED, LR, WARM, BUDGET_S = 8, 20261203, 5e-5, 0.05, 7200
FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name, detail, flush=True)
    if not ok:
        FAILS.append(name)


def records(gen, r_t):
    return {x["problem_id"]: x for x in (json.loads(l) for l in (Path(gen) / f"scored_r{r_t}.jsonl").read_text().splitlines() if l.strip())}


def order(ids):
    return sorted(ids, key=lambda i: hashlib.sha256(("lpw03|" + i).encode()).hexdigest())


def plan(gen):
    pair = json.loads((Path(gen) / "pairing.json").read_text())
    recs = {r: records(gen, r) for r in (1, 3)}
    ids = order(pair["train_ids"])
    for r in (1, 3):
        for i in ids:
            x = recs[r][i]
            if x["truncated"] or x["finish"] != "stop" or x["output_token_ids"][-2:] != [200010, 200006]:
                raise SystemExit(f"{i} R{r}: not a stopped trajectory ending 200010 200006")
    tot = {r: sum(len(recs[r][i]["output_token_ids"]) for i in ids) for r in (1, 3)}
    budget = min(tot.values())
    out = {"paired": len(ids), "order": ids, "budget_tokens": budget, "total_tokens": {"R1": tot[1], "R3": tot[3]}, "arms": {}}
    for arm, r in ARMS.items():
        windows, used = [], 0
        for a in range(0, len(ids), WINDOW):
            if used >= budget:
                break
            w = ids[a:a + WINDOW]
            windows.append(w)
            used += sum(len(recs[r][i]["output_token_ids"]) for i in w)
        out["arms"][arm] = {"R_T": r, "steps": len(windows), "samples": sum(map(len, windows)), "tokens": used, "overshoot": used - budget, "windows": windows}
    return out


class Peak:
    def __enter__(self):
        self.peak, self.stop = 0, threading.Event()

        def run():
            while not self.stop.is_set():
                o = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()
                self.peak = max(self.peak, int(o[0]))
                time.sleep(0.5)
        self.th = threading.Thread(target=run, daemon=True)
        self.th.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        self.th.join()


def train(model_dir, gen, arm, out):
    import torch
    import torch.nn.functional as F
    from torch.utils.checkpoint import checkpoint
    from safetensors.torch import load_file, save_file
    import lpw_model as L

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    p = plan(gen)
    a = p["arms"][arm]
    recs = records(gen, a["R_T"])
    dev = json.loads((Path(gen) / "pairing.json").read_text())["dev_ids"]
    dev_recs = {r: records(gen, r) for r in (1, 3)}

    def seq_of(x):
        return torch.tensor([x["prompt_token_ids"] + x["output_token_ids"]], device="cuda"), len(x["prompt_token_ids"])

    def masked_sum(model, seq, n, chunk=64):
        hidden = L.forward_hidden(model, seq)
        h, y = hidden[0, n - 1:-1], seq[0, n:]

        def piece(hh, yy):
            return F.cross_entropy(model.logit_softcap(model.lm_head(hh).float()), yy, reduction="sum")
        tot = hidden.new_zeros((), dtype=torch.float32)
        for b in range(0, h.shape[0], chunk):
            tot = tot + checkpoint(piece, h[b:b + chunk], y[b:b + chunk], use_reentrant=False)
        return tot, y.numel()

    def dev_nll(model):
        model.eval()
        res = {}
        with torch.no_grad():
            for r in (1, 3):
                s = n = 0
                for i in dev:
                    t, k = masked_sum(model, *seq_of(dev_recs[r][i]))
                    s += float(t)
                    n += k
                res[f"dev_R{r}_traj"] = s / n
        model.train()
        return res

    def full_hash(model):
        h = hashlib.sha256()
        for n2, t in sorted(list(model.named_parameters()) + list(model.named_buffers())):
            if not t.requires_grad:
                h.update(n2.encode())
                h.update(t.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
        for i, layer in enumerate(model.model.layers):
            for proj in ("w13", "w2"):
                w = getattr(layer.mlp.experts, proj)
                for t in (w.codes, w.scales) + ((w.factor,) if w.factor is not None else ()):
                    h.update(("%d%s" % (i, proj)).encode())
                    h.update(t.detach().contiguous().cpu().reshape(-1).view(torch.uint8).numpy().tobytes())
        return h.hexdigest()

    model = L.load_text_model(model_dir, passes=1)
    first = recs[a["windows"][0][0]]
    with torch.no_grad():
        base_loss = float(masked_sum(model, *seq_of(first))[0])
    torch.manual_seed(SEED)
    params = L.attach_lora(model)
    check("trainables", sum(t.numel() for t in params) == 1032192, sum(t.numel() for t in params))
    with torch.no_grad():
        zero_loss = float(masked_sum(model, *seq_of(first))[0])
    check("zero LoRA reproduces the base loss exactly", zero_loss == base_loss, "%.9g vs %.9g" % (zero_loss, base_loss))
    model.train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    before = full_hash(model)
    nll0 = dev_nll(model)
    print("dev NLL before", nll0, flush=True)
    opt = torch.optim.AdamW(params, lr=LR, betas=(0.9, 0.95), weight_decay=0.0)
    budget, done, t_start, stopped = p["budget_tokens"], 0, time.time(), False
    log = open(out / "log.jsonl", "w")
    with Peak() as pk:
        for step, win in enumerate(a["windows"]):
            if time.time() - t_start > BUDGET_S:
                stopped = True
                break
            t0 = time.time()
            wt = sum(len(recs[i]["output_token_ids"]) for i in win)
            frac = (done + wt / 2) / budget
            lr = max(0.0, LR * (frac / WARM if frac < WARM else (1 - frac) / (1 - WARM)))
            for g in opt.param_groups:
                g["lr"] = lr
            acc = 0.0
            for i in win:
                tot, _ = masked_sum(model, *seq_of(recs[i]))
                loss = tot / wt
                loss.backward()
                acc += float(loss)
            gn = float(torch.nn.utils.clip_grad_norm_(params, 1.0))
            ok = acc == acc and abs(acc) != float("inf") and gn == gn and abs(gn) != float("inf")
            if not ok:
                check("step %d finite" % step, False, "loss %r gradnorm %r" % (acc, gn))
                break
            opt.step()
            opt.zero_grad(set_to_none=True)
            done += wt
            row = {"step": step, "samples": len(win), "tokens": wt, "consumed": done, "lr": lr, "loss": acc, "gradnorm": gn, "s": round(time.time() - t0, 2)}
            log.write(json.dumps(row) + "\n")
            log.flush()
            if step % 8 == 0 or step == len(a["windows"]) - 1:
                print("step %d/%d loss %.5f lr %.2e gradnorm %.4f tokens %d %.1f s" % (step, len(a["windows"]), acc, lr, gn, done, row["s"]), flush=True)
        peak = pk.peak
    train_s = time.time() - t_start
    check("budget", not stopped, "training wall %.0f s (limit %d)" % (train_s, BUDGET_S))
    nll1 = dev_nll(model)
    print("dev NLL after", nll1, flush=True)
    check("base bytes unchanged", full_hash(model) == before, before[:16])
    total = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split()[0])
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    check("memory", total - peak >= 2048 and rss <= 49152, "device peak %d MiB of %d, RSS %d MiB" % (peak, total, rss))
    lora = {}
    cfg = model.config
    for li in range(cfg.loop_layer_index_start, cfg.loop_layer_index_end):
        attn = model.model.layers[li].self_attn
        for tag, holder in (("q", attn.q_proj), ("o", attn.o_proj)):
            lora[f"core.{li}.{tag}.A"] = holder.linear.A.detach().float().cpu().contiguous()
            lora[f"core.{li}.{tag}.B"] = holder.linear.B.detach().float().cpu().contiguous()
    lora["scale"] = torch.tensor([2.0])  # alpha / r, read by the engine sidecar (ASTRAL_LORA)
    save_file(lora, str(out / "lora.safetensors"), metadata={"rank": "8", "alpha": "16", "scale": "2.0", "arm": arm, "layers": "6-17", "targets": "q_proj.linear o_proj.linear"})
    back = load_file(str(out / "lora.safetensors"))
    check("export reloads bit-identical", set(back) == set(lora) and all(torch.equal(back[k], lora[k]) for k in lora), len(lora))
    summary = {"arm": arm, "R_T": a["R_T"], "steps_planned": a["steps"], "steps_done": step + 1 - int(stopped), "samples": a["samples"], "tokens": done, "budget_tokens": budget,
               "overshoot": a["overshoot"], "train_s": round(train_s, 1), "peak_mib": peak, "rss_mib": rss, "dev_nll_before": nll0, "dev_nll_after": nll1,
               "lora_sha256": hashlib.sha256((out / "lora.safetensors").read_bytes()).hexdigest(), "base_hash": before, "fails": FAILS}
    (out / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print("RESULT", "FAIL %s" % FAILS if FAILS else "PASS", flush=True)
    return 1 if FAILS else 0


def main():
    if sys.argv[1] == "plan" and len(sys.argv) == 3:
        p = plan(sys.argv[2])
        print(json.dumps({k: v for k, v in p.items() if k != "order"} | {"arms": {k: {kk: vv for kk, vv in v.items() if kk != "windows"} for k, v in p["arms"].items()}}, indent=1))
        return 0
    if sys.argv[1] == "train" and len(sys.argv) == 6 and sys.argv[4] in ARMS:
        return train(*sys.argv[2:6])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
