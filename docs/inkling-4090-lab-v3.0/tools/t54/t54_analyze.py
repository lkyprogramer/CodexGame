"""T54 CPU analysis of one group's dump: compact per-round records, then the verify rows can go.

For each round of each case: the target distribution of verify row 0 at the case's temperature and
top-p (the engine's nucleus rule), its probability of each DFlash2 candidate and of each drafted
token along the drafted prefix, the engine's Gumbel noise of the candidates, the CPU replay of the
selector (positive check against the exported drafts and chances, negative control with a wrong
predecessor) and of the sampler (positive check with the run's seed, negative control with
another seed).

usage: t54_analyze.py RUN_DIR GROUP CODEBOOK_SAFETENSORS CONTRACT
"""
import gzip
import json
import struct
import sys
from pathlib import Path

import numpy as np

M32 = np.uint64(0xFFFFFFFF)


def philox_np(c0, ids, k0, k1):
    """astral_ink_sample's Philox word for counter (c0, id) and key (k0, k1), over an id array."""
    c1 = ids.astype(np.uint64)
    a0 = np.full(c1.shape, c0, dtype=np.uint64)
    c2 = np.zeros_like(c1)
    c3 = np.zeros_like(c1)
    k0, k1 = int(k0), int(k1)
    for _ in range(10):
        a = np.uint64(0xD2511F53) * a0
        b = np.uint64(0xCD9E8D57) * c2
        a0, c1, c2, c3 = ((b >> np.uint64(32)) ^ c1 ^ np.uint64(k0)) & M32, b & M32, ((a >> np.uint64(32)) ^ c3 ^ np.uint64(k1)) & M32, a & M32
        k0 = (k0 + 0x9E3779B9) & 0xFFFFFFFF
        k1 = (k1 + 0xBB67AE85) & 0xFFFFFFFF
    return a0


def gumbel(pos, ids, seed):
    """-log(-log1p(-v)) in float32, v as the kernel forms it."""
    bits = philox_np(pos, ids, seed & 0xFFFFFFFF, seed >> 32)
    v = (bits.astype(np.float32) + np.float32(0.5)) * np.float32(2.3283064365386963e-10)
    v = np.minimum(v, np.float32(0.99999994))
    return -np.log(-np.log1p(-v))


def scaled(x, temp):
    it = np.float32(1.0) / np.float32(temp)
    return (x - x.max()) * it


def nucleus_cut(y, top_p):
    """The engine's cutoff: the highest y whose retained mass reaches top_p, ties kept."""
    if top_p >= 1.0:
        return -np.inf
    e = np.exp(y.astype(np.float64))
    order = np.argsort(-y, kind="stable")
    cs = np.cumsum(e[order])
    at = min(int(np.searchsorted(cs, np.float32(top_p) * cs[-1], side="left")), len(y) - 1)
    return y[order[at]]


def probs(y, cut):
    e = np.where(y >= cut, np.exp(y.astype(np.float64)), 0.0)
    return e / e.sum()


def sample(y, cut, pos, seed):
    k = y + gumbel(pos, np.arange(len(y)), seed)
    k = np.where(y >= cut, k, -np.inf)
    return int(np.argmax(k))


def codebooks(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        hdr = json.loads(f.read(n))
    mm = np.memmap(path, dtype=np.uint8, mode="r")

    def get(name):
        t = hdr[name]
        if t["dtype"] != "BF16" or len(t["shape"]) != 2:
            sys.exit(f"{name}: expected a 2-D BF16 tensor, got {t['dtype']} {t['shape']}")
        a, b = t["data_offsets"]
        return mm[8 + n + a:8 + n + b].view(np.uint16).reshape(t["shape"])

    return get("candidate_selector.predecessor_codebook"), get("candidate_selector.successor_codebook")


def bf16(u):
    return (u.astype(np.uint32) << np.uint32(16)).view(np.float32).astype(np.float64)


def select(pred, succ, prev, cand, cand_v, gate, cap):
    """The selector's capped scores, its pick (first maximum) and the pick's softmax chance."""
    vocab = pred.shape[0]
    prev = min(max(prev, 0), vocab - 1)
    rows = bf16(succ[np.clip(np.asarray(cand), 0, vocab - 1)])
    s = (rows * bf16(pred[prev]) * np.asarray(gate)).sum(axis=1) + np.asarray(cand_v, dtype=np.float64)
    if cap > 0:
        s = cap * np.tanh(s / cap)
    best = int(np.argmax(s))
    return s, best, float(1.0 / np.exp(s - s[best]).sum())


def num(x):
    return float(f"{x:.9g}")


def main():
    run, group, cb, contract = Path(sys.argv[1]), sys.argv[2], sys.argv[3], json.loads(Path(sys.argv[4]).read_text())
    k, rtol, wrong_seed = contract["draft"]["k"], contract["numbers"]["chance_rtol"], contract["control_seed"]
    cases = {c["name"]: c for c in json.loads((run / "cases.json").read_text())["cases"] if c["group"] == group}
    prompt = [int(t) for t in (run / "inputs" / f"{group}.ids").read_text().split()]
    pred, succ = codebooks(cb)
    rows_dir = run / "dump" / group / "rows"
    out = run / "compact"
    out.mkdir(exist_ok=True)
    tally = {}
    with open(rows_dir / "rounds.jsonl") as fr, open(rows_dir / "df2.jsonl") as fd, gzip.open(out / f"{group}.jsonl.gz", "wt") as fo:
        for lr, ld in zip(fr, fd, strict=True):
            r, d = json.loads(lr), json.loads(ld)
            name, p = r["case"], r["pos"]
            if (d["case"], d["pos"]) != (name, p):
                sys.exit(f"rounds and df2 lines disagree at {name} {p}")
            c = cases[name]
            ids = prompt + c["gen"]
            temp, top_p, seed = c["T"], c["top_p"], c["seed"]
            inputs, outputs = r["inputs"], r["outputs"]
            rank, cap = d["rank"], d["cap"]
            if len(inputs) != k + 1 or len(d["chance"]) != k or len(d["cand_i"]) != 16 * k or len(d["gate"]) != rank * k:
                sys.exit(f"{name} {p}: unexpected shapes")
            # Target rows: row j predicts position p + j + 1.
            pd, row0 = [], None
            for j in range(k):
                x = np.fromfile(rows_dir / f"{name}_r{p}_{p + j + 1}.verify{k}.f32", dtype="<f4")
                y = scaled(x, temp)
                cut = nucleus_cut(y, top_p)
                pr = probs(y, cut)
                pd.append(num(pr[inputs[j + 1]]) if inputs[j + 1] < len(pr) else 0.0)
                if j == 0:
                    row0 = (x, y, cut, pr)
            x, y, cut, pr = row0
            P = p + 1
            cand = d["cand_i"][:16]
            pc = [float(pr[t]) if 0 <= t < len(pr) else 0.0 for t in cand]
            g = gumbel(P, np.asarray(cand, dtype=np.int64), seed)
            # Selector replay, rows 1..k.
            sel, score1 = True, None
            for t in range(1, k + 1):
                s, best, ch = select(pred, succ, inputs[t - 1], d["cand_i"][(t - 1) * 16:t * 16], d["cand_v"][(t - 1) * 16:t * 16], d["gate"][(t - 1) * rank:t * rank], cap)
                if d["cand_i"][(t - 1) * 16 + best] != inputs[t] or abs(ch - d["chance"][t - 1]) > rtol * d["chance"][t - 1]:
                    sel = False
                if t == 1:
                    score1 = s
            selw = None
            if p >= 1 and ids[p - 1] != inputs[0]:
                _, _, ch = select(pred, succ, ids[p - 1], cand, d["cand_v"][:16], d["gate"][:rank], cap)
                selw = abs(ch - d["chance"][0]) <= rtol * d["chance"][0]
            tok = ids[P]
            s42 = sample(y, cut, P, seed) == tok
            s43 = sample(y, cut, P, wrong_seed) == tok
            rec = {"case": name, "pos": p, "c": len(outputs), "tok": tok, "d": inputs[1:], "am": int(np.argmax(x)), "cand": cand,
                   "score": [num(v) for v in score1], "p": [num(v) for v in pc], "pout": num(max(0.0, 1.0 - float(sum(pc)))), "pd": pd,
                   "g": [num(float(v)) for v in g], "sel": sel, "selw": selw, "s42": s42, "s43": s43, "ch1": d["chance"][0]}
            fo.write(json.dumps(rec) + "\n")
            t = tally.setdefault(name, [0, 0, 0, 0, 0, 0])
            t[0] += 1
            t[1] += sel
            t[2] += s42
            t[3] += s43
            t[4] += selw is True
            t[5] += selw is not None
    for name, (n, sel, s42, s43, sw, swn) in sorted(tally.items()):
        print(f"{name}: {n} rounds, selector {sel}/{n}, sample seed {cases[name]['seed']} {s42}/{n}, seed {wrong_seed} {s43}/{n}, wrong prev {sw}/{swn}")


if __name__ == "__main__":
    main()
