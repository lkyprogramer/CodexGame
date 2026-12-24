#!/usr/bin/env python3
"""Fine-tunes the DFlash2 draft on the target's own output (prep.py's files). The target model does not change.

usage: train2.py <data dir,...> <records.bin,...> <draft dir> <target dir> <vocabulary ids> <out dir> [--steps n] [--lr x] [--eval-only] [--init dir]
A data set's records may be several files joined by '+' (its data dirs too). --direct <w> adds the expected number of drafts kept
(drawn at --temp from the 16 candidates, cut at --cut) to what is maximised: along the target's own text x the chance to keep draft i is the
product of the ratios q(x_s) / p(x_s), each at most 1 (--judge block: the running minimum over j <= i of the product of the ratios, at most 1).
A segment is a stretch of a generated answer: its context rows once, and a block of 8 rows for every anchor in it (as in the engine: the anchor and
7 mask rows; row t predicts the token t after the anchor and never sees the drafts before it, the selector does). The loss is the cross entropy
against the target's distribution of the selector's scores, and a smaller one of the head's alone (it picks the candidates), each row weighted by
the chance that a round gets that far. --eval-only measures the draft as it is; with --parity <request log> also against the drafts it proposed.
"""
import argparse, json, math, os, struct, threading, queue, time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.checkpoint import checkpoint

BL, W, BACK = 8, 2048, 2056
dev = os.environ.get("DEV", "cuda")


def tensors(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        return json.loads(f.read(n)), 8 + n


def load(path, names=None):
    h, base = tensors(path)
    mm, out = np.memmap(path, np.uint8, "r"), {}
    for k, v in h.items():
        if k != "__metadata__" and (names is None or k in names):
            a, b = v["data_offsets"]
            assert v["dtype"] == "BF16", k
            out[k] = torch.from_numpy(np.array(mm[base + a : base + b])).view(torch.bfloat16).reshape(v["shape"])
    return out


def save(path, t, meta):
    h, at, order = {"__metadata__": meta}, 0, sorted(t)
    for k in order:
        n = t[k].numel() * 2
        h[k] = {"dtype": "BF16", "shape": list(t[k].shape), "data_offsets": [at, at + n]}
        at += n
    b = json.dumps(h, separators=(",", ":")).encode()
    b += b" " * (-len(b) % 8)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(b)) + b)
        for k in order:
            f.write(t[k].detach().to(torch.bfloat16).contiguous().cpu().view(torch.uint8).numpy().tobytes())


def rms(x, w):
    x = x.float()
    return x * torch.rsqrt(x.pow(2).mean(-1, keepdim=True) + 1e-6) * w


class Fq(torch.autograd.Function):
    """Rows in blocks of 32 as the engine stores them (integers of at most n, a scale a block), the gradient passed on as it is."""

    @staticmethod
    def forward(ctx, w, n):
        if n < 0:  # NVFP4: blocks of 16, a scale each
            b = w.float().unflatten(-1, (-1, 16))
            d = b.abs().amax(-1, keepdim=True).clamp(min=1e-12) / 6
            x = b / d
            t = torch.tensor([0, 0.5, 1, 1.5, 2, 3, 4, 6], device=w.device)
            i = torch.bucketize(x.abs(), (t[1:] + t[:-1]) / 2)
            return (t[i] * x.sign() * d).flatten(-2).to(torch.bfloat16)
        b = w.float().unflatten(-1, (-1, 32))
        d = b.abs().amax(-1, keepdim=True).clamp(min=1e-12) / n
        return ((b / d).round() * d).flatten(-2).to(torch.bfloat16 if n < 127 else w.dtype)

    @staticmethod
    def backward(ctx, g):
        return g.float(), None


KIND = {"q_proj": "qkv", "k_proj": "qkv", "v_proj": "qkv", "o_proj": "o", "kernel_projection": "conv", "gate_proj": "gu", "up_proj": "gu", "down_proj": "down", "hidden_projection": "sel"}


def levels(cfg):
    """'6,head=8' -> the largest integer of each kind of matrix (31 for six bits, 127 for eight); '' -> none."""
    if not cfg:
        return {}
    first, *more = cfg.split(",")
    n = {"4": 7, "5": 15, "6": 31, "8": 127, "nv4": -1}
    out = {k: n[first] for k in [*KIND.values(), "head"]}
    return out | {k: n[v] for k, v in (m.split("=") for m in more)}


class Draft(nn.Module):
    def __init__(self, d, cfg):
        super().__init__()
        self.q = {}
        self.names = [k for k in d if k != "fc.weight"]
        self.p = nn.ParameterDict({k.replace(".", "/"): nn.Parameter(d[k].float()) for k in self.names})
        self.map = nn.Parameter(torch.eye(cfg["hidden_size"]))
        self.nl, self.heads, self.kvh, self.hd, self.g = cfg["num_hidden_layers"], cfg["num_attention_heads"], cfg["num_key_value_heads"], cfg["head_dim"], cfg["dflash_config"]["conv_group_size"]
        self.inv = (1.0 / cfg["rope_theta"] ** (torch.arange(0, self.hd, 2, dtype=torch.float64) / self.hd)).float().to(dev)

    def w(self, k):
        w, n = self.p[k.replace(".", "/")], self.q.get(KIND.get(k.split(".")[-2] if "." in k else ""))
        return Fq.apply(w, n) if n else w

    def rope(self, x, pos):  # x [B, n, heads, hd], pos [B, n]
        a = (pos.float()[..., None] * self.inv)[:, :, None, :]
        s, c, (u, v) = a.sin(), a.cos(), x.float().chunk(2, -1)
        return torch.cat([u * c - v * s, v * c + u * s], -1)

    def coef(self, base, x):  # [.., 8, 2, 2, hidden]
        k = F.linear(x, self.w(base + ".kernel_projection.weight")).unflatten(-1, (2, 2, -1))
        return self.w(base + ".base_kernel") + k.repeat_interleave(self.g, -1)

    @staticmethod
    def conv(c, x, side):  # x [.., 8, hidden]
        return c[..., side, 0, :] * x + c[..., side, 1, :] * F.pad(x, (0, 0, 1, 0))[..., :-1, :]

    def kv(self, l, x, pos):
        b, n = x.shape[:2]
        k = F.linear(x, self.w(f"layers.{l}.self_attn.k_proj.weight")).view(b, n, self.kvh, self.hd)
        v = F.linear(x, self.w(f"layers.{l}.self_attn.v_proj.weight")).view(b, n, self.kvh, self.hd)
        return self.rope(rms(k, self.w(f"layers.{l}.self_attn.k_norm.weight")), pos), v

    def forward(self, ctx, cpos, x, p, cmask):
        """ctx [B, L, h] raw rows at cpos [B, L] (cmask: present); x [B, M, 8, h] block rows with anchors at p [B, M] -> hidden [B, M, 8, h]."""
        B, L, h = ctx.shape
        M = p.shape[1]
        c = rms(F.linear(ctx, self.map), self.w("hidden_norm.weight"))
        bpos = (p[..., None] + torch.arange(BL, device=dev)).view(B, M * BL)
        see = (cpos[:, None, :] < p.repeat_interleave(BL, 1)[..., None]) & (bpos[..., None] - cpos[:, None, :] < W) & cmask[:, None, :]  # [B, M8, L]
        tri = torch.ones(BL, BL, dtype=torch.bool, device=dev).tril()
        for l in range(self.nl):
            ck, cv = self.kv(l, c, cpos)
            a = rms(x, self.w(f"layers.{l}.input_layernorm.weight"))
            co = self.coef(f"layers.{l}.attention_conv", a)
            y = self.conv(co, a, 0).flatten(1, 2)
            q = F.linear(y, self.w(f"layers.{l}.self_attn.q_proj.weight")).view(B, M * BL, self.heads, self.hd)
            q = self.rope(rms(q, self.w(f"layers.{l}.self_attn.q_norm.weight")), bpos).view(B, M * BL, self.kvh, -1, self.hd)
            k, v = self.kv(l, y, bpos)
            s1 = torch.einsum("bnkgd,blkd->bkgnl", q, ck.to(q.dtype)) / math.sqrt(self.hd)
            s1 = s1.masked_fill(~see[:, None, None], -1e4)
            qb, kb, vb = q.view(B, M, BL, self.kvh, -1, self.hd), k.view(B, M, BL, self.kvh, self.hd), v.view(B, M, BL, self.kvh, self.hd)
            s2 = torch.einsum("bmtkgd,bmukd->bkgmtu", qb, kb.to(q.dtype)) / math.sqrt(self.hd)
            s2 = s2.masked_fill(~tri, -1e4).flatten(3, 4)
            w = torch.cat([s1, s2], -1).float().softmax(-1).to(v.dtype)
            o = torch.einsum("bkgnl,blkd->bnkgd", w[..., :L], cv) + torch.einsum("bkgmtu,bmukd->bmtkgd", w[..., L:].unflatten(3, (M, BL)), vb).flatten(1, 2)
            o = F.linear(o.reshape(B, M, BL, -1), self.w(f"layers.{l}.self_attn.o_proj.weight"))
            x = x + self.conv(co, o, 1)
            m = rms(x, self.w(f"layers.{l}.post_attention_layernorm.weight"))
            co = self.coef(f"layers.{l}.mlp_conv", m)
            y = self.conv(co, m, 0)
            y = F.linear(F.silu(F.linear(y, self.w(f"layers.{l}.mlp.gate_proj.weight"))) * F.linear(y, self.w(f"layers.{l}.mlp.up_proj.weight")), self.w(f"layers.{l}.mlp.down_proj.weight"))
            x = x + self.conv(co, y, 1)
        return rms(x, self.w("norm.weight"))

    def export(self, fc):
        t = {k: self.p[k.replace(".", "/")] for k in self.names}
        t["fc.weight"] = (self.map.double() @ fc.double().to(dev)).float()
        return t


class Data:
    """Segments: context rows from the first anchor less BACK, up to M anchors, the 7 tokens after each and the target's distributions of them."""

    def __init__(self, dirs, files, hold, M, seed, frac=None, half=False):
        self.M, self.rng, self.parts, self.frac = M, np.random.default_rng(seed), [], frac or [1.0] * len(dirs)
        of = []
        for i, (dd, ff) in enumerate(zip(dirs, files)):
            for d, f in zip(dd.split("+"), ff.split("+")):
                z = {k: np.load(f"{d}/{k}.npy", mmap_mode="r") for k in ("seq", "req", "ctx", "did", "dpr")}
                r = np.array(z["req"])
                h = r[:, 4] == 1
                if half and i == 0:  # of the first data set's held-out sessions every other one is trained on
                    h &= r[:, 3] % 2 == 1
                r = r[h == hold]
                self.parts.append((z, np.memmap(f, np.uint8, "r"), r[r[:, 2] - r[:, 1] >= 3]))
                of.append(i)
        self.segs = []
        for i, (_, _, r) in enumerate(self.parts):
            for j, q in enumerate(r):
                n = q[2] - 1 - q[1]  # anchors p in prompt .. length - 2
                self.segs += [(i, j, s, min(M, n - s)) for s in range(0, n, M)]
        self.segs = np.array(self.segs)
        self.of = np.array(of)[self.segs[:, 0]] if len(self.segs) else np.zeros(0, int)  # each segment's data set

    def epoch(self):
        """The segments in a random order; of each data set the given share (a new one every time)."""
        return self.rng.permutation(np.nonzero(self.rng.random(len(self.segs)) < np.array(self.frac)[self.of])[0])

    def seg(self, i, j, s, n):
        z, raw, r = self.parts[i]
        bs, P, N, _, _, bc, bd = r[j]
        M, L = self.M, BACK - BL + self.M
        p0 = P + s
        lo = max(0, P - BACK)
        a = max(lo, p0 - (BACK - BL))
        off = np.asarray(z["ctx"][bc + a - lo : bc + p0 + n - 1 - lo])
        ctx, cm, cp = np.zeros((L, 2048), np.uint16), np.zeros(L, bool), np.zeros(L, np.int64)
        k, m = 0, len(off)
        while k < m:  # runs of rows next to each other
            e = k + 1
            while e < m and off[k] >= 0 and off[e] == off[e - 1] + 4096:
                e += 1
            if off[k] >= 0:
                ctx[k:e] = raw[off[k] : off[k] + 4096 * (e - k)].view(np.uint16).reshape(-1, 2048)
                cm[k:e] = True
            k = e
        cp[:m] = np.arange(a, a + m)
        seq = np.asarray(z["seq"][bs : bs + N])
        p, bm = np.zeros(M, np.int64), np.zeros(M, bool)
        p[:n], bm[:n] = p0 + np.arange(n), True
        t = np.minimum(p[:, None] + np.arange(BL), N - 1)
        tok = seq[t].astype(np.int64)
        g = t[:, 1:] - P
        ok = bm[:, None] & (p[:, None] + np.arange(1, BL) < N) & (g >= 0)
        g = np.maximum(g, 0)
        did, dpr = np.asarray(z["did"][bd : bd + N - P])[g], np.asarray(z["dpr"][bd : bd + N - P])[g]
        hard = did[..., 0] < 0
        did[hard, 0], dpr[hard, 0] = tok[:, 1:][hard], 1.0
        return ctx, cp, cm, p, tok, ok, did, dpr

    def batches(self, B, order):
        q = queue.Queue(6)

        def go():
            for k in range(0, len(order) - B + 1, B):
                x = [self.seg(*self.segs[o]) for o in order[k : k + B]]
                q.put([torch.from_numpy(np.stack(v)) for v in zip(*x)])
            q.put(None)

        threading.Thread(target=go, daemon=True).start()
        while (b := q.get()) is not None:
            yield [t.to(dev) for t in b]


def main():
    ap = argparse.ArgumentParser()
    for k in ("data", "records", "draft", "target", "vocab", "out"):
        ap.add_argument(k)
    ap.add_argument("--steps", type=int, default=3000), ap.add_argument("--lr", type=float, default=2e-5), ap.add_argument("--batch", type=int, default=8), ap.add_argument("--blocks", type=int, default=64)
    ap.add_argument("--eval-only", action="store_true"), ap.add_argument("--init"), ap.add_argument("--head", type=float, default=0.3), ap.add_argument("--floor", type=float, default=0.15)
    ap.add_argument("--every", type=int, default=250), ap.add_argument("--parity"), ap.add_argument("--tv", type=float, default=0.0), ap.add_argument("--limit", type=int), ap.add_argument("--frac")
    ap.add_argument("--direct", type=float, default=0.0), ap.add_argument("--temp", type=float, default=0.7), ap.add_argument("--cut", type=float, default=0.35)
    ap.add_argument("--ms", default="5.6,0.42", help="time of a round: this many ms and so many more per row"), ap.add_argument("--grid", action="store_true")
    ap.add_argument("--quant", default="", help="--eval-only: also with the matrices rounded as the engine stores them, such as '8;6;6,head=8'"), ap.add_argument("--cost", help="time of a round with 0 .. 7 drafts, ms: also the cut that weighs each draft's chance against it"), ap.add_argument("--half", action="store_true"), ap.add_argument("--weigh", default="", help="of each data set's hold-out in the choice of the step; default: the last alone"), ap.add_argument("--ce", type=float, default=1.0, help="weight of the cross entropies"), ap.add_argument("--judge", default="one", choices=["one", "block"], help="how --direct counts the drafts kept"), ap.add_argument("--qat", default="", help="train through this rounding")
    a = ap.parse_args()
    torch.manual_seed(1)
    torch.backends.cuda.matmul.allow_tf32 = True
    cfg = json.load(open(a.draft + "/config.json"))
    d = load(a.draft + "/model.safetensors")
    fc = d["fc.weight"].clone()
    net = Draft({k: v for k, v in d.items() if k != "fc.weight"} | {}, cfg).to(dev)
    big = {}
    for f in sorted(os.listdir(a.target)):
        if f.endswith(".safetensors"):
            big |= load(f"{a.target}/{f}", {"model.language_model.embed_tokens.weight", "lm_head.weight"})
    emb = big["model.language_model.embed_tokens.weight"].to(dev)
    ids = torch.tensor(sorted({int(x) for x in open(a.vocab).read().split()} | set())).to(dev)
    head = full = big["lm_head.weight"].to(dev)[ids].float().to(torch.bfloat16)
    del big

    def rounding(cfg):
        nonlocal head
        net.q = levels(cfg)
        head = Fq.apply(full, net.q["head"]).to(torch.bfloat16) if cfg else full
    sub = torch.full((cfg["vocab_size"],), -1, dtype=torch.long, device=dev)
    sub[ids] = torch.arange(len(ids), device=dev)
    mask = emb[cfg["dflash_config"]["mask_token_id"]]
    dirs, files = a.data.split(","), a.records.split(",")
    hold = Data(dirs, files, True, a.blocks, 5, half=a.half)
    print("held-out segments", len(hold.segs), "vocabulary", len(ids), flush=True)

    def hidden(b):
        ctx, cp, cm, p, tok, ok, did, dpr = b
        x = mask.expand(*p.shape, BL, -1).clone()
        x[:, :, 0] = emb[tok[:, :, 0]]
        with torch.autocast(dev, torch.bfloat16):
            return net(ctx.view(torch.bfloat16), cp, x.float(), p, cm)[:, :, 1:][ok]

    def scores(h, prev):
        with torch.autocast(dev, torch.bfloat16):
            lm = F.linear(h, head)
            g = F.linear(h, net.w("candidate_selector.hidden_projection.weight"))
            ctxs = net.w("candidate_selector.predecessor_codebook")[prev] * g
            ds = F.linear(ctxs, net.w("candidate_selector.successor_codebook")[ids])
        lm = lm.float()
        return lm, lm + ds.float()

    def run(b):
        tok, ok, did, dpr = b[4:]
        return (*scores(hidden(b), tok[:, :, :-1][ok]), did[ok], dpr[ok], ok)

    def losses(h, prev, true, did, dpr):
        """Of each row: the cross entropy of the scores and of the head alone, the overlap with the target, and the chance to go on past it."""
        lm, sc = scores(h, prev)
        tgt = torch.where(did >= 0, sub[did.clamp(min=0)], -1)
        w = dpr * (tgt >= 0)
        lq = sc.log_softmax(-1)
        at = lq.gather(1, tgt.clamp(min=0))
        tr = sub[true]
        pt = (w * (tgt == tr[:, None])).sum(-1).clamp(min=1e-3)
        r = (lq.gather(1, tr.clamp(min=0)[:, None])[:, 0].exp() / pt).clamp(max=1.0) * (tr >= 0)
        c = lm.detach().topk(16, -1).indices
        s = sc.gather(1, c)
        rq = ((s / a.temp).softmax(-1) * (c == tr[:, None])).sum(-1) / pt
        return -(w * at).sum(-1), -(w * lm.log_softmax(-1).gather(1, tgt.clamp(min=0))).sum(-1), torch.minimum(w, at.exp()).sum(-1), r.detach(), rq, s.detach().softmax(-1).max(-1).values

    def accept(lm, sc, did, dpr, T=None):
        c = lm.topk(16, -1).indices
        s = sc.gather(1, c)
        tgt = torch.where(did >= 0, sub[did.clamp(min=0)], -2)
        pc = ((tgt[:, None, :] == c[:, :, None]) * dpr[:, None, :]).sum(-1)  # the target's chance of each candidate
        if T is None:
            return pc.gather(1, s.argmax(-1, keepdim=True))[:, 0], s, pc, c
        return torch.minimum(pc, (s / T).softmax(-1)).sum(-1), s, pc, c

    @torch.no_grad()
    def evaluate():
        v, k = 0.0, [float(x) for x in a.weigh.split(",")] if a.weigh else [0.0] * (len(dirs) - 1) + [1.0]
        for i, name in enumerate(dirs):
            print(" held out of", name)
            v += k[i] * math.log(measure(i))
        return v  # decides which step is kept

    base, per = (float(x) for x in a.ms.split(","))

    @torch.no_grad()
    def measure(part):
        temps = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0] if a.grid else [a.temp]
        cuts = [0.2, 0.25, 0.3, 0.35, 0.4, 0.5] if a.grid else [a.cut]
        o = np.random.default_rng(7).permutation(np.nonzero(hold.of == part)[0])[: a.limit]
        s0, n, rounds, tab = torch.zeros(7, device=dev), torch.zeros(7, device=dev), 0, {}
        cost = torch.tensor([float(x) for x in a.cost.split(",")], device=dev) if a.cost else None
        cal, ctab = torch.zeros(7, 20, 3, device=dev), {}
        for b in hold.batches(a.batch, o):
            lm, sc, did, dpr, ok = run(b)
            f = lambda v: torch.zeros(ok.shape, device=dev).masked_scatter(ok, v)
            x, s, pc, c = accept(lm, sc, did, dpr)
            true = b[4][:, :, 1:][ok]
            at = ids[c] == true[:, None]
            pt = (dpr * (did == true[:, None])).sum(-1).clamp(min=1e-3)
            q1 = f(s.softmax(-1).max(-1).values).cumprod(-1)
            hit = f((ids[c.gather(1, s.argmax(-1, keepdim=True))[:, 0]] == true).float())
            walk = torch.cat([torch.ones_like(hit[..., :1]), hit.cumprod(-1)[..., :-1]], -1) * ok
            n += walk.sum((0, 1)); s0 += (walk * f(x)).sum((0, 1))
            rounds += ok[..., 0].sum()
            for t in temps:
                r = f(((s / t).softmax(-1) * at).sum(-1) / pt)
                cum = r.cumprod(-1)
                one, blk = r.clamp(max=1).cumprod(-1), cum.clamp(max=1).cummin(-1).values
                on = torch.cat([torch.ones_like(cum[..., :1]), cum[..., :-1]], -1).clamp(max=20) * ok  # the weight of the drafted path
                if cost is not None:
                    live, zero = ok[..., 0], torch.zeros_like(q1[..., :1])
                    got = torch.cat([zero, (one * ok).cumsum(-1)], -1)[live]
                    if abs(t - a.temp) < 1e-6:
                        bins = (q1.clamp(0, 0.9999) * 20).long()
                        for i in range(7):
                            m = ok[..., i]
                            cal[i].index_add_(0, bins[..., i][m], torch.stack([torch.ones_like(q1[..., i]), one[..., i], q1[..., i]], -1)[m])
                    for k in (0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4):
                        d = ((q1 >= k) & ok).sum(-1)[live]
                        ctab[t, f"cut {k}"] = ctab.get((t, f"cut {k}"), 0) + torch.stack([got.gather(1, d[:, None]).sum(), cost[d].sum(), d.sum()])
                    for pw in (0.8, 1.0, 1.25):
                        for tau in (1.7, 1.9, 2.1, 2.4):
                            d = (torch.cat([zero, (q1.pow(pw) * ok).cumsum(-1)], -1)[live] * tau - cost - 1e3 * torch.cat([zero, (~ok).float().cumsum(-1)], -1)[live]).argmax(-1)
                            key = (t, f"weighed, chance^{pw}, {tau} ms a token")
                            ctab[key] = ctab.get(key, 0) + torch.stack([got.gather(1, d[:, None]).sum(), cost[d].sum(), d.sum()])
                for k in cuts:
                    go = q1 >= k
                    v = torch.stack([(one * go).sum(), (blk * go).sum(), (on * go).sum()])
                    tab[t, k] = tab.get((t, k), 0) + v
        print("  accepted at depth, best pick  " + " ".join(f"{v:.4f}" for v in (s0 / n).tolist()))
        for (t, k), v in tab.items():
            x1, x2, d = (v / rounds).tolist()
            ms = base + per * (1 + d)
            print(f"  drawn at {t} cut {k}: tokens a round {1 + x1:.4f} one by one, {1 + x2:.4f} as a block ({(x2 - x1) / (1 + x1):+.2%}), {d:.3f} drafts; {ms / (1 + x1):.4f} / {ms / (1 + x2):.4f} ms a token", flush=True)
        if cost is not None:
            for t in temps:
                rows = sorted((v[1].item() / (rounds.item() + v[0].item()), k[1], v) for k, v in ctab.items() if k[0] == t)
                for ms, name, v in [x for x in rows if x[1].startswith("cut")][:7] + [x for x in rows if x[1].startswith("weighed")][:3]:
                    print(f"  drawn at {t} {name}: {ms:.4f} ms a token, {1 + v[0].item() / rounds.item():.4f} tokens, {v[2].item() / rounds.item():.3f} drafts, {v[1].item() / rounds.item():.4f} ms a round")
            print("  chance to keep draft i by the draft's own chance (20 bins)")
            for i in range(7):
                print("   ", i + 1, " ".join(f"{(c[1] / c[0]).item():.2f}" if c[0] > 200 else "-" for c in cal[i]), flush=True)
        v = tab[min(tab, key=lambda k: abs(k[0] - a.temp) + abs(k[1] - a.cut))] / rounds
        return (1 + v[int(a.judge != "one")].item()) / (base + per * (1 + v[2].item()))

    if a.parity:
        parity(a, net, hold, ids, emb, head, cfg["dflash_config"]["mask_token_id"])
    if os.environ.get("PAR"):
        return
    t0 = time.time()
    best = evaluate()
    print("evaluated in", int(time.time() - t0), "s", flush=True)
    if a.init:  # trained before from the same draft: its fc is the map times this one's (the records hold rows of this one's)
        i = load(a.init + "/model.safetensors")
        g, f0 = i.pop("fc.weight").double().to(dev), fc.double().to(dev)
        with torch.no_grad():
            net.map.copy_(torch.linalg.solve(f0 @ f0.T, f0 @ g.T).T.float())
            for k, v in i.items():
                net.p[k.replace(".", "/")].copy_(v.float())
        print("from", a.init, flush=True)
        best = evaluate()
    if a.eval_only:
        a.grid = False
        for c in filter(None, a.quant.split(";")):
            print("rounded:", c, flush=True)
            rounding(c)
            evaluate()
        return
    if a.qat:
        rounding(a.qat)
        print("rounded:", a.qat, flush=True)
        best = evaluate()
    os.makedirs(a.out, exist_ok=True)
    data = Data(dirs, files, False, a.blocks, 3, [float(x) for x in a.frac.split(",")] if a.frac else None, a.half)
    print("training segments", len(data.segs), "blocks", int(data.segs[:, 3].sum()), flush=True)
    opt = torch.optim.AdamW(net.parameters(), lr=a.lr, betas=(0.9, 0.98), weight_decay=0.0, fused=dev == "cuda")
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / 100) * (0.05 + 0.95 * 0.5 * (1 + math.cos(math.pi * min(1.0, s / a.steps)))))
    step, tot, t0 = 0, 0.0, time.time()
    while step < a.steps:
        for b in data.batches(a.batch, data.epoch()):
            tok, ok, did, dpr = b[4:]
            rows = [v.split(512) for v in (hidden(b), tok[:, :, :-1][ok], tok[:, :, 1:][ok], did[ok], dpr[ok])]
            ce, ch, tv, r, rq, best16 = (torch.cat(v) for v in zip(*[checkpoint(losses, *x, use_reentrant=False) for x in zip(*rows)]))
            with torch.no_grad():
                r = torch.ones(ok.shape, device=dev).masked_scatter(ok, r)
                reach = torch.cat([torch.ones_like(r[..., :1]), r.cumprod(-1)[..., :-1]], -1)[ok].clamp(min=a.floor)
            loss = ce + a.head * ch - a.tv * tv
            loss = a.ce * (reach * loss).sum() / reach.sum()
            if a.direct > 0:
                z = torch.zeros(ok.shape, device=dev)
                go = z.masked_scatter(ok, best16).cumprod(-1) >= a.cut
                keep = z.masked_scatter(ok, rq.float())
                keep = keep.clamp(max=1).cumprod(-1) if a.judge == "one" else keep.clamp(max=50).cumprod(-1).clamp(max=1).cummin(-1).values
                loss = loss - a.direct * (keep * go).sum() / ok[..., 0].sum()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step(), sched.step()
            step += 1
            tot += loss.item()
            if step % 50 == 0:
                print(f"step {step} loss {tot / 50:.4f} {(time.time() - t0) / step:.3f} s/step", flush=True)
                tot = 0.0
            if step % a.every == 0 or step >= a.steps:
                v = evaluate()
                if v > best:
                    best = v
                    save(a.out + "/model.safetensors", net.export(fc), {"format": "pt"})
                    json.dump(cfg, open(a.out + "/config.json", "w"), indent=2)
                    print("  saved", flush=True)
            if step >= a.steps:
                break


def parity(a, net, hold, ids, emb, heads, cfgmask):
    """The drafts of the logged rounds against this model's walk (the engine cuts them at its floor)."""
    logs = [x["data"] for x in map(json.loads, open(a.parity)) if x.get("event") == "request_end" and "round_log" in x["data"]]
    sel = lambda k: net.w("candidate_selector." + k)
    z, _, r = hold.parts[0]
    allr = np.array(z["req"])
    same = tot = full = rounds = 0
    with torch.no_grad(), torch.autocast(dev, torch.bfloat16):
        for i, j, s, n in hold.segs[:: max(1, len(hold.segs) // int(os.environ.get("PAR", "60")))]:
            q = r[j]
            log = logs[int(np.nonzero(allr[:, 0] == q[0])[0][0])]
            assert log["prompt_tokens"] == q[1], "the log's requests are not the records'"
            rr = {x[0]: x[1] for x in log["round_log"] if not x[6] and x[1]}
            b = [torch.from_numpy(v[None]).to(dev) for v in hold.seg(i, j, s, n)]
            x = emb[cfgmask].expand(1, hold.M, BL, -1).clone()
            x[:, :, 0] = emb[b[4][:, :, 0]]
            h = net(b[0].view(torch.bfloat16), b[1], x.float(), b[3], b[2])[0]
            for m in range(n):
                d = rr.get(int(b[3][0, m]))
                if d is None:
                    continue
                prev, out = int(b[4][0, m, 0]), []
                for t in range(1, len(d) + 1):
                    v, c = F.linear(h[m, t], heads).float().topk(16)
                    g = sel("predecessor_codebook")[prev] * F.linear(h[m, t], sel("hidden_projection.weight"))
                    prev = int(ids[c[(v + (sel("successor_codebook")[ids[c]] @ g).float()).argmax()]])
                    out.append(prev)
                k = next((k for k, (u, w) in enumerate(zip(out, d)) if u != w), len(d))
                same, tot, full, rounds = same + k, tot + len(d), full + (k == len(d)), rounds + 1
    print(f"parity: rounds {rounds}, all drafts equal {full / max(1, rounds):.4f}, drafts equal {same / max(1, tot):.4f}", flush=True)


if __name__ == "__main__":
    main()
