#!/usr/bin/env python3
"""M1 training run. usage: m1_train.py OUT.json [--arm none] [--opt muon|adamw] [--lr] [--seed] [--steps] ...

Exit 0 and status "ok" only for a complete, finite run. A failed run (non-finite loss, gradient,
weights or evaluation; any exception) leaves a record with status "failed" and exits 2. Loss and
gradients are checked every step before the weights change. Tokens are counted three ways: planned,
processed (batches that went through the forward pass, the failing one included) and updates
(optimizer steps done). Accept results with m1_check.py only.
"""
import argparse, json, math, time, sys, os, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import torch
import torch.nn.functional as F
import m1_data as D
from m1_model import ARMS, M1, config, revisit

SHAPES = {
    "r3": {},                                                         # 2 / 4 / 2, three passes
    "tiny": {"hidden": 32, "experts": 4, "ffn": 16, "heads": 2, "kv": 1, "head_dim": 16, "gate_rank": 4, "d_rel": 4},  # tests
    "r1": {"passes": 1},                                              # same parameters, no revisit
    "deep16": {"pre": 2, "core": 12, "post": 2, "passes": 1},         # same visits / KV / FLOPs, nothing shared
    "deep16s": {"pre": 2, "core": 12, "post": 2, "passes": 1, "experts": 16},  # same visits, about r3's parameters
}


class NonFinite(RuntimeError):
    pass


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


def step_logits(model, ids, look, pos):
    """Logits at the look positions and at pos: 1-D pos via logits_to_keep, per-sample pos (vlen) by gather."""
    if pos.dim() == 1:
        return model(ids, logits_to_keep=torch.cat([look, pos])).logits
    lg = model(ids).logits
    return torch.cat([lg.index_select(1, look), lg.gather(1, pos[..., None].expand(-1, -1, lg.size(-1)))], 1)


def answer_logits(model, ids, pos):
    if pos.dim() == 1:
        return model(ids, logits_to_keep=pos).logits
    lg = model(ids).logits
    return lg.gather(1, pos[..., None].expand(-1, -1, lg.size(-1)))


def gate_probe(model, ids, device):
    """Mean |tanh| of the loop message / forget gates, per call index (one call per pass), averaged over modules."""
    calls = {}

    def hook(kind, name):
        return lambda m, i, o: calls.setdefault((kind, name), []).append(torch.tanh(o.float()).abs().mean().item())
    handles = [m.register_forward_hook(hook(n.rsplit(".", 1)[-1], n)) for n, m in model.named_modules()
               if n.endswith(("message_gate_proj", "forget_gate_proj"))]
    model.eval()
    try:
        with torch.no_grad(), torch.autocast(device, torch.bfloat16, enabled=device == "cuda"):
            model(ids)
    finally:
        model.train()
        for h in handles:
            h.remove()
    out = {}
    for (kind, name), v in calls.items():
        out.setdefault(kind, []).append(v)
    return {kind: [sum(x) / len(x) for x in zip(*v)] for kind, v in out.items()}


def offsets(pred, names, start):
    """(pred - start) mod N as the cycle offset of the predicted node; last bucket = not a node of this cycle."""
    size, n = names.shape
    inv = torch.full((size, 256), -1, device=names.device).scatter_(1, names, torch.arange(n, device=names.device).expand(size, n))
    p = pred.clamp(max=255)
    i = inv.gather(1, p)
    i = torch.where((pred < 256) & (i >= 0), (i - start) % n, n)
    return torch.bincount(i.flatten(), minlength=n + 1).tolist()


def evaluate(model, dev_seed, device, size, batches, ks, split="dev", hist=False):
    out = {}
    model.eval()
    with torch.no_grad(), torch.autocast(device, torch.bfloat16, enabled=device == "cuda"):
        for k in ks:
            hit = n = 0
            byq = None                # hits per query index: later queries see earlier answers (teacher forcing)
            ce = 0.0
            hh = None
            for b in range(batches):
                ids, pos, _, _, ans, names, start = D.batch(split, dev_seed, b, size, device, (k,), meta=True)
                lg = answer_logits(model, ids, pos)
                pred = lg.argmax(-1)
                if hist:
                    o = offsets(pred, names, start)
                    hh = o if hh is None else [x + y for x, y in zip(hh, o)]
                ok = pred == ans
                hit += ok.sum().item()
                byq = ok.sum(0) if byq is None else byq + ok.sum(0)
                ce += F.cross_entropy(lg.flatten(0, 1).float(), ans.flatten(), reduction="sum").item()
                n += ans.numel()
            out[k] = {"acc": hit / n, "ce": ce / n, "n": n, "by_query": (byq / (n / len(byq))).tolist()}
            if hist:
                out[k]["offset_hist"] = hh    # N buckets of (pred - start) mod N, then "not a node of this cycle"
    model.train()
    return out


def train(a, res, hook):
    dev = a.device
    cuda = dev == "cuda"
    sync = torch.cuda.synchronize if cuda else (lambda: None)
    torch.manual_seed(a.seed)
    torch.backends.cuda.matmul.allow_tf32 = True
    model = M1(config(**SHAPES[a.shape]), a.arm, a.seed).to(dev)
    use = lambda n, p: is_matrix(n, p) and (a.muon_experts or p.ndim == 2)
    mats = [p for n, p in model.named_parameters() if use(n, p)]
    rest = [p for n, p in model.named_parameters() if not use(n, p)]
    if a.opt == "muon":
        opts = [Muon(mats, a.lr), torch.optim.AdamW(rest, lr=a.adam_lr, betas=(0.9, 0.95), weight_decay=0.0)]
    else:
        opts = [torch.optim.AdamW(mats + rest, lr=a.adam_lr, betas=(0.9, 0.95), weight_decay=0.0)]
    base = [[g["lr"] for g in o.param_groups] for o in opts]
    res["params"], res["muon_params"] = sum(p.numel() for p in model.parameters()), sum(p.numel() for p in mats)
    res["torch"], res["gpu"] = torch.__version__, torch.cuda.get_device_name(0) if cuda else "cpu"
    if cuda:
        torch.cuda.reset_peak_memory_stats()
    t0 = t1 = time.time()
    try:
        for step in range(a.steps):
            res["step"] = step
            ids, pos, look, _, ans = D.batch("train", a.seed, step, a.batch, dev, D.curriculum(step, a.steps) if a.curriculum else D.TRAIN_K)
            f = min(1.0, (step + 1) / a.warmup) * (0.5 + 0.5 * math.cos(math.pi * step / a.steps))
            for o, b in zip(opts, base):
                for g, lr in zip(o.param_groups, b):
                    g["lr"] = lr * f
            hook("forward", step, model)
            with torch.autocast(dev, torch.bfloat16, enabled=cuda):
                lg = step_logits(model, ids, look, pos)
            res["processed_tokens"] += ids.numel()
            tgt = torch.cat([ids[:, look + 1], ans], 1)
            ce = F.cross_entropy(lg.flatten(0, 1).float(), tgt.flatten())
            aux = model.aux_loss()
            (ce + a.aux * aux).backward()
            hook("grad", step, model)
            gn = torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            c, x, n = torch.stack([ce.detach(), aux.detach(), gn]).tolist()
            if not all(map(math.isfinite, (c, x, n))):  # before any weight changes
                raise NonFinite("step %d: loss %r aux %r grad norm %r" % (step, c, x, n))
            for o in opts:
                o.step(); o.zero_grad(set_to_none=True)
            res["updates"] += 1
            hook("update", step, model)
            if step % 20 == 0 or step == a.steps - 1:
                res["log"].append([step, c, n, x, time.time() - t0])
            if (step + 1) % a.eval_every == 0 or step == a.steps - 1:
                sync(); res["train_seconds"] += time.time() - t1; t1 = None
                e = evaluate(model, 0, dev, a.eval_size, a.eval_batches, D.TRAIN_K, a.split)
                finite_eval("step %d" % (step + 1), e)
                acc = sum(v["acc"] for v in e.values()) / len(e)
                res["evals"].append({"step": step + 1, "acc": acc, "by_k": e,
                                     "gate": gate_probe(model, D.batch(a.split, 1, 0, 8, dev)[0], dev) if a.gate_log else None})
                print(a.arm, a.shape, a.opt, a.seed, step + 1, "loss %.3f acc %.4f" % (c, acc),
                      " ".join("%d:%.3f" % (k, v["acc"]) for k, v in e.items()), "%.0f tok/s" % (res["processed_tokens"] / res["train_seconds"]), flush=True)
                t1 = time.time()
    finally:
        if t1 is not None:
            res["train_seconds"] += time.time() - t1 if res["updates"] < a.steps else 0.0
        res["peak_mib"] = torch.cuda.max_memory_allocated() / 2**20 if cuda else 0
    bad = [n for n, p in model.named_parameters() if not torch.isfinite(p).all()]
    if bad:
        raise NonFinite("weights after the last update: %s" % bad[:3])
    res["ood"] = evaluate(model, 0, dev, a.eval_size, a.eval_batches, D.OOD_K, a.split, hist=True)
    finite_eval("ood", res["ood"])
    res["revisit"] = revisit(model, D.batch(a.split, 1, 0, 32, dev)[0]) if SHAPES[a.shape].get("passes", 3) > 1 else None
    res["B_norm"] = {n: l.B.norm().item() for n, l in model.ledgers.items()}


def finite_eval(where, e):
    if not all(math.isfinite(v["ce"]) for v in e.values()):
        raise NonFinite("evaluation at %s: ce %s" % (where, {k: v["ce"] for k, v in e.items()}))


def strict(x):
    """NaN / Inf become strings, so that a failed record is still valid JSON."""
    if isinstance(x, float) and not math.isfinite(x):
        return repr(x)
    if isinstance(x, dict):
        return {k: strict(v) for k, v in x.items()}
    return [strict(v) for v in x] if isinstance(x, (list, tuple)) else x


def main(argv=None, hook=lambda stage, step, model: None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--arm", default="none", choices=ARMS); ap.add_argument("--shape", default="r3", choices=list(SHAPES))
    ap.add_argument("--opt", default="muon", choices=("muon", "adamw")); ap.add_argument("--lr", type=float, default=0.02)
    ap.add_argument("--adam-lr", type=float, default=1e-3); ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--steps", type=int, default=800); ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--warmup", type=int, default=50); ap.add_argument("--eval-every", type=int, default=200)
    ap.add_argument("--eval-batches", type=int, default=2); ap.add_argument("--split", default="dev", choices=("dev", "test"))
    ap.add_argument("--aux", type=float, default=0.01)
    ap.add_argument("--muon-experts", type=int, default=1, help="0: the 3-D expert tensors go to AdamW")
    ap.add_argument("--enc", default="token", choices=("token", "unary", "vlen"))
    ap.add_argument("--gate-log", type=int, default=0, help="1: record the message / forget gate magnitudes at every evaluation")
    ap.add_argument("--queries", type=int, default=16); ap.add_argument("--nodes", type=int, default=32); ap.add_argument("--curriculum", type=int, default=0)
    ap.add_argument("--device", default="cuda", choices=("cuda", "cpu")); ap.add_argument("--eval-size", type=int, default=256)
    a = ap.parse_args(argv)
    D.setup(a.nodes, a.queries, a.enc)
    if os.path.exists(a.out):  # a killed run must not leave an older result under this name
        os.unlink(a.out)
    res = {"status": "running", "args": vars(a), "planned_tokens": a.steps * a.batch * D.LEN, "processed_tokens": 0, "updates": 0,
           "step": None, "train_seconds": 0.0, "log": [], "evals": []}
    try:
        train(a, res, hook)
        res["status"] = "ok"
    except Exception as e:
        res["status"], res["error"] = "failed", "%s: %s" % (type(e).__name__, e)
        if not isinstance(e, NonFinite):
            traceback.print_exc()
    with open(a.out + ".tmp", "w") as f:
        json.dump(strict(res), f, indent=1, allow_nan=False)
    os.replace(a.out + ".tmp", a.out)
    if res["status"] != "ok":
        print("FAILED", a.out, res["error"], "planned %d processed %d tokens, %d updates" % (res["planned_tokens"], res["processed_tokens"], res["updates"]), flush=True)
        return 2
    print("DONE", a.out, "ood", {k: round(v["acc"], 3) for k, v in res["ood"].items()}, "peak %.0f MiB" % res["peak_mib"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
