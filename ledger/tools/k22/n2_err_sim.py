#!/usr/bin/env python3
"""N2 error estimate (control machine, pure Python): relative error of one GEMM output under
(a) f16 inputs + f32 accumulation (the mma4 default), (b) f16 accumulation flushed to f32 every 64 k,
(c) f16 accumulation over all of K, (d) int8 activations per 32 values (the N1 / mma2 path, which failed G2).
Activations: Gaussian body times a log-normal factor plus a few fixed outlier channels; weights f16.
Tensor-core f16 accumulation is modelled as one round-to-nearest f16 per m16n8k16 step (16 products summed exactly).
usage: python3 -I n2_err_sim.py [K ...]"""
import math
import random
import struct
import sys


def f16(v):
    return struct.unpack("e", struct.pack("e", v))[0]


def f32(v):
    return struct.unpack("f", struct.pack("f", v))[0]


def run(K, n_out=96, seed=1, outlier_scale=20.0):
    rnd = random.Random(seed)
    out_ch = set(rnd.sample(range(K), max(2, K // 400)))
    errs = {"f32acc": [], "f16acc_flush64": [], "f16acc_fullK": [], "int8_act": []}
    refs = []
    for o in range(n_out):
        x = [f16(rnd.gauss(0, 1) * math.exp(rnd.gauss(0, 0.6)) * (outlier_scale if i in out_ch else 1.0)) for i in range(K)]
        w = [f16(rnd.gauss(0, 0.03)) for _ in range(K)]
        p = [a * b for a, b in zip(x, w)]
        ref = math.fsum(p)
        refs.append(ref)
        s = 0.0
        for c in range(0, K, 16):
            s = f32(s + math.fsum(p[c:c + 16]))
        errs["f32acc"].append(s - ref)
        s32, sh = 0.0, 0.0
        for c in range(0, K, 16):
            sh = f16(sh + math.fsum(p[c:c + 16]))
            if (c // 16) % 4 == 3:
                s32, sh = f32(s32 + sh), 0.0
        errs["f16acc_flush64"].append(f32(s32 + sh) - ref)
        sh = 0.0
        for c in range(0, K, 16):
            sh = f16(sh + math.fsum(p[c:c + 16]))
        errs["f16acc_fullK"].append(sh - ref)
        s = 0.0
        for b in range(0, K, 32):
            m = max(abs(v) for v in x[b:b + 32])
            d = f16(m / 127.0) if m > 0 else 0.0
            q = [max(-127, min(127, round(v / d))) if d else 0 for v in x[b:b + 32]]
            s += d * math.fsum(qi * wi for qi, wi in zip(q, w[b:b + 32]))
        errs["int8_act"].append(s - ref)
    rr = math.sqrt(sum(r * r for r in refs) / len(refs))
    return {k: math.sqrt(sum(e * e for e in v) / len(v)) / rr for k, v in errs.items()}


if __name__ == "__main__":
    for K in [int(a) for a in sys.argv[1:]] or [2304, 6144]:
        r = run(K)
        base = r["int8_act"]
        print(f"K={K}: " + ", ".join(f"{k} {v:.2e} (int8/x {base / v:.0f})" for k, v in r.items()))
