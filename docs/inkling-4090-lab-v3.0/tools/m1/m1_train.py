#!/usr/bin/env python3
"""M1 training run. usage: m1_train.py OUT.json [--arm none] [--opt muon|adamw] [--lr] [--seed] [--steps] ..."""
import argparse, json, math, time, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import torch
import torch.nn.functional as F
import m1_data as D
from m1_model import ARMS, M1, config, revisit

SHAPES = {
    "r3": {},                                                         # 2 / 4 / 2, three passes
    "r1": {"passes": 1},                                              # same parameters, no revisit
    "deep16": {"pre": 2, "core": 12, "post": 2, "passes": 1},         # same visits / KV / FLOPs, nothing shared
    "deep16s": {"pre": 2, "core": 12, "post": 2, "passes": 1, "experts": 16},  # same visits, about r3's parameters
}


def zeropower(g, n=5):
    x = g.float()
    t = x.shape[-2] < x.shape[-1]
    x = x.mT if t else x
    x = x / (x.flatten(-2).norm(dim=-1)[..., None, None] + 1e-7)
    for _ in range(n):  # quintic Newton-Schulz
        a = x.mT @ x
        x = 3.4445 * x - 4.7750 * (x @ a) + 2.0315 * (x @ a @ a)
    return x.mT if t else x


class Muon(torch.optim.Optimizer):
    """Muon on the last two dimensions (each expert of a 3-D tensor is its own matrix)."""

    def __init__(self, params, lr, momentum=0.95, wd=0.0):
        super().__init__(params, dict(lr=lr, momentum=momentum, wd=wd))

    @torch.no_grad()
    def step(self):
        for grp in self.param_groups:
            for p in grp["params"]:
                if p.grad is None:
                    continue
                s = self.state[p]
                b = s.setdefault("m", torch.zeros_like(p)).mul_(grp["momentum"]).add_(p.grad)
                u = zeropower(p.grad + grp["momentum"] * b)
                p.mul_(1 - grp["lr"] * grp["wd"])
                p.add_(u.to(p.dtype), alpha=-grp["lr"] * max(1, p.shape[-2] / p.shape[-1]) ** 0.5)


def is_matrix(name, p):
    return p.ndim >= 2 and min(p.shape[-2:]) >= 16 and not any(
        s in name for s in ("embed", "lm_head", "conv", "query", "scale", "gate.weight", "static_weight", "position_bias.proj"))


def evaluate(model, dev_seed, device, size, batches, ks, split="dev"):
    out = {}
    model.eval()
    with torch.no_grad(), torch.autocast("cuda", torch.bfloat16):
        for k in ks:
            hit = n = 0
            ce = 0.0
            for b in range(batches):
                ids, pos, _, _, ans = D.batch(split, dev_seed, b, size, device, (k,))
                lg = model(ids, logits_to_keep=pos).logits
                hit += (lg.argmax(-1) == ans).sum().item()
                ce += F.cross_entropy(lg.flatten(0, 1).float(), ans.flatten(), reduction="sum").item()
                n += ans.numel()
            out[k] = {"acc": hit / n, "ce": ce / n, "n": n}
    model.train()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--arm", default="none", choices=ARMS); ap.add_argument("--shape", default="r3", choices=list(SHAPES))
    ap.add_argument("--opt", default="muon", choices=("muon", "adamw")); ap.add_argument("--lr", type=float, default=0.02)
    ap.add_argument("--adam-lr", type=float, default=1e-3); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--steps", type=int, default=800); ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--warmup", type=int, default=50); ap.add_argument("--eval-every", type=int, default=200)
    ap.add_argument("--eval-batches", type=int, default=2); ap.add_argument("--split", default="dev", choices=("dev", "test"))
    ap.add_argument("--aux", type=float, default=0.01)
    a = ap.parse_args()
    dev = "cuda"
    torch.manual_seed(a.seed)
    torch.backends.cuda.matmul.allow_tf32 = True
    model = M1(config(**SHAPES[a.shape]), a.arm, a.seed).to(dev)
    mats = [p for n, p in model.named_parameters() if is_matrix(n, p)]
    rest = [p for n, p in model.named_parameters() if not is_matrix(n, p)]
    if a.opt == "muon":
        opts = [Muon(mats, a.lr), torch.optim.AdamW(rest, lr=a.adam_lr, betas=(0.9, 0.95), weight_decay=0.0)]
    else:
        opts = [torch.optim.AdamW(mats + rest, lr=a.adam_lr, betas=(0.9, 0.95), weight_decay=0.0)]
    base = [[g["lr"] for g in o.param_groups] for o in opts]
    res = {"args": vars(a), "params": sum(p.numel() for p in model.parameters()), "muon_params": sum(p.numel() for p in mats),
           "torch": torch.__version__, "gpu": torch.cuda.get_device_name(0), "log": [], "evals": []}
    torch.cuda.reset_peak_memory_stats()
    t0 = t1 = time.time(); done = 0; train_s = 0.0
    for step in range(a.steps):
        ids, pos, look, _, ans = D.batch("train", a.seed, step, a.batch, dev)
        f = min(1.0, (step + 1) / a.warmup) * (0.5 + 0.5 * math.cos(math.pi * step / a.steps))
        for o, b in zip(opts, base):
            for g, lr in zip(o.param_groups, b):
                g["lr"] = lr * f
        with torch.autocast("cuda", torch.bfloat16):
            lg = model(ids, logits_to_keep=torch.cat([look, pos])).logits
        tgt = torch.cat([ids[:, look + 1], ans], 1)
        ce = F.cross_entropy(lg.flatten(0, 1).float(), tgt.flatten())
        (ce + a.aux * model.aux_loss()).backward()
        gn = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        for o in opts:
            o.step(); o.zero_grad(set_to_none=True)
        if step % 20 == 0 or step == a.steps - 1:
            c = ce.item()
            res["log"].append([step, c, float(gn), model.aux_loss().item(), time.time() - t0])
            if not math.isfinite(c):
                res["diverged"] = step; break
        if (step + 1) % a.eval_every == 0 or step == a.steps - 1:
            torch.cuda.synchronize(); train_s += time.time() - t1
            e = evaluate(model, 0, dev, 256, a.eval_batches, D.TRAIN_K, a.split)
            acc = sum(v["acc"] for v in e.values()) / len(e)
            res["evals"].append({"step": step + 1, "acc": acc, "by_k": e})
            print(a.arm, a.shape, a.opt, a.seed, step + 1, "loss %.3f acc %.4f" % (res["log"][-1][1], acc),
                  " ".join("%d:%.3f" % (k, v["acc"]) for k, v in e.items()), "%.0f tok/s" % ((step + 1) * a.batch * D.LEN / train_s), flush=True)
            t1 = time.time()
    res["ood"] = evaluate(model, 0, dev, 256, a.eval_batches, D.OOD_K, a.split)
    res["revisit"] = revisit(model, D.batch(a.split, 1, 0, 32, dev)[0]) if SHAPES[a.shape].get("passes", 3) > 1 else None
    res["train_seconds"], res["tokens"] = train_s, a.steps * a.batch * D.LEN
    res["peak_mib"] = torch.cuda.max_memory_allocated() / 2**20
    res["B_norm"] = {n: l.B.norm().item() for n, l in model.ledgers.items()}
    json.dump(res, open(a.out, "w"), indent=1)
    print("DONE", a.out, "ood", {k: round(v["acc"], 3) for k, v in res["ood"].items()}, "peak %.0f MiB" % res["peak_mib"])


if __name__ == "__main__":
    main()
