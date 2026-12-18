#!/usr/bin/env python3
"""LQ-R00: fold Looped-Qwen4 ckpt_best's raw per-pass tables for a pass count T and compare with the author's exported
sidecars, value by value, in float32 (pure Python; reads only the tensors it needs).

What is folded (the exporter's rules, read from the release code; this script checks them against its outputs):
  pass p = 1 .. T-1 uses slots (p_eff, r_eff) = (clamp(p - 1), clamp(T - 1 - p)), clamp to [0, max(0, max_trained_passes - 2)];
  entry:  gs = g_state_base + g_state_pass[p_eff] + g_state_rem[r_eff]; gm likewise from g_mix_*;
  mixer:  g = gamma + gamma_pass[p_eff] + gamma_rem[r_eff]; dk = delta_kappa + dkappa_pass[p_eff] + dkappa_rem[r_eff];
  sidecar conventions (delta_rms_match): sushi stores tanh(gm), tanh(g), 1 + tanh(dk); mlx stores the raw gm, g, 1 + dk
  plus *_tanh keys; both store tanh(gs) as gs_tanh. Norm weights are copied; entry / mixer A and B are BF16, transposed.
Every sum is rounded to float32 after each addition, as torch adds float32 tensors. tanh is compared within 2 float32
ulps (libm vs torch); everything else must be equal.
usage: python3 -I lq_r00_fold.py CKPT_DIR   (ckpt_best.safetensors, ckpt_best.json, sushi/default_t{2,3}/, mlx/default_t3/)
"""
import json, math, os, struct, sys


class St:
    def __init__(self, path):
        self.f = open(path, "rb")
        n = struct.unpack("<Q", self.f.read(8))[0]
        self.h = json.loads(self.f.read(n))
        self.h.pop("__metadata__", None)
        self.base = 8 + n

    def get(self, name):
        t = self.h[name]
        a, b = t["data_offsets"]
        self.f.seek(self.base + a)
        raw = self.f.read(b - a)
        if t["dtype"] == "F32":
            return t["shape"], list(struct.unpack("<%df" % (len(raw) // 4), raw))
        if t["dtype"] == "BF16":
            u = struct.unpack("<%dH" % (len(raw) // 2), raw)
            return t["shape"], [struct.unpack("<f", struct.pack("<I", x << 16))[0] for x in u]
        raise ValueError(name + " " + t["dtype"])


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def ulps(a, b):
    ia, ib = struct.unpack("<i", struct.pack("<f", a))[0], struct.unpack("<i", struct.pack("<f", b))[0]
    ia = ia if ia >= 0 else -(ia & 0x7FFFFFFF)
    ib = ib if ib >= 0 else -(ib & 0x7FFFFFFF)
    return abs(ia - ib)


def bf16(x):
    u = struct.unpack("<I", struct.pack("<f", x))[0]
    u = (u + 0x7FFF + ((u >> 16) & 1)) >> 16  # round to nearest even
    return struct.unpack("<f", struct.pack("<I", u << 16))[0]


def main():
    d = sys.argv[1]
    cfg = json.load(open(os.path.join(d, "ckpt_best.json")))["loop_config"]
    ck = St(os.path.join(d, "ckpt_best.safetensors"))
    cap = max(0, cfg["max_trained_passes"] - 2)
    nslots = cfg["max_passes"] - 1
    clamp = lambda i: max(0, min(i, nslots - 1, cap))
    rows = lambda name, i: ck.get(name)[1][i * 8192:(i + 1) * 8192]
    def fold(pfx, base, pas, rem, p_eff, r_eff):
        b, pp, rr = ck.get(pfx + base)[1], rows(pfx + pas, p_eff), rows(pfx + rem, r_eff)
        return [f32(f32(x + y) + z) for x, y, z in zip(b, pp, rr)]
    report, worst = {}, 0
    def cmp(tag, got, want, tanh_ulps=False):
        nonlocal worst
        assert len(got) == len(want), (tag, len(got), len(want))
        if tanh_ulps:
            m = max(ulps(a, b) for a, b in zip(got, want))
            ok = m <= 2
            report[tag] = {"max_ulps": m, "ok": ok}
        else:
            m = max(abs(a - b) for a, b in zip(got, want))
            ok = m == 0
            report[tag] = {"max_abs": m, "ok": ok}
        worst += not ok
    th = lambda v: [f32(math.tanh(x)) for x in v]
    for kind, T in (("sushi", 2), ("sushi", 3), ("mlx", 3)):
        sd = os.path.join(d, kind, "default_t%d" % T)
        sc = St(os.path.join(sd, "loop_adapter_mlx.safetensors"))
        meta = json.load(open(os.path.join(sd, "loop_adapter_mlx.json")))
        sushi = bool(meta.get("sushi_compat"))
        assert sushi == (kind == "sushi"), (kind, meta.get("sushi_compat"))
        tag = "%s_t%d" % (kind, T)
        expect = {"workspace_entry.norm_s.weight", "workspace_entry.norm_a.weight", "workspace_entry.entry_a_t", "workspace_entry.entry_b_t"}
        for nm in ("norm_s", "norm_a"):
            cmp("%s/%s" % (tag, nm), sc.get("workspace_entry.%s.weight" % nm)[1], ck.get("workspace_entry.%s.weight" % nm)[1])
        # A and B: BF16 of the F32 values, transposed; spot rows (the full matrices are large for pure Python).
        for src, dst, step in (("workspace_entry.entry_a", "workspace_entry.entry_a_t", 997), ("workspace_entry.entry_b", "workspace_entry.entry_b_t", 61)):
            (r_, c_), a = ck.get(src)
            (c2, r2), b = sc.get(dst)
            assert (c2, r2) == (c_, r_), (dst, c2, r2)
            cmp("%s/%s(spot)" % (tag, dst), [b[j * r_ + i] for i in range(r_) for j in range(0, c_, step)], [bf16(a[i * c_ + j]) for i in range(r_) for j in range(0, c_, step)])
        for p in range(1, T):
            pe, re_ = clamp(p - 1), clamp(T - 1 - p)
            report["%s/pass%d_slots" % (tag, p)] = [pe, re_]
            gs = fold("workspace_entry.", "g_state_base", "g_state_pass", "g_state_rem", pe, re_)
            gm = fold("workspace_entry.", "g_mix_base", "g_mix_pass", "g_mix_rem", pe, re_)
            cmp("%s/p%d/gs_tanh" % (tag, p), sc.get("pass.%d.workspace_entry.gs_tanh" % p)[1], th(gs), True)
            expect.add("pass.%d.workspace_entry.gs_tanh" % p)
            if sushi:
                cmp("%s/p%d/gm=tanh" % (tag, p), sc.get("pass.%d.workspace_entry.gm" % p)[1], th(gm), True)
            else:
                cmp("%s/p%d/gm=raw" % (tag, p), sc.get("pass.%d.workspace_entry.gm" % p)[1], gm)
                cmp("%s/p%d/gm_tanh" % (tag, p), sc.get("pass.%d.workspace_entry.gm_tanh" % p)[1], th(gm), True)
                expect.add("pass.%d.workspace_entry.gm_tanh" % p)
            expect.add("pass.%d.workspace_entry.gm" % p)
            for lid in cfg["mixer_layers"]:
                pfx = "cross_pass_mixers.%d." % lid
                g = fold(pfx, "gamma", "gamma_pass", "gamma_rem", pe, re_)
                dk = fold(pfx, "delta_kappa", "dkappa_pass", "dkappa_rem", pe, re_)
                k = "pass.%d.mixer.%d." % (p, lid)
                if sushi:
                    cmp(tag + "/" + k + "gamma=tanh", sc.get(k + "gamma")[1], th(g), True)
                    cmp(tag + "/" + k + "opdk=1+tanh", sc.get(k + "one_plus_dkappa")[1], [f32(1.0 + x) for x in th(dk)], True)
                else:
                    cmp(tag + "/" + k + "gamma=raw", sc.get(k + "gamma")[1], g)
                    cmp(tag + "/" + k + "opdk=1+raw", sc.get(k + "one_plus_dkappa")[1], [f32(1.0 + x) for x in dk])
                    cmp(tag + "/" + k + "gamma_tanh", sc.get(k + "gamma_tanh")[1], th(g), True)
                    cmp(tag + "/" + k + "opdk_tanh", sc.get(k + "one_plus_dkappa_tanh")[1], [f32(1.0 + x) for x in th(dk)], True)
                    expect |= {k + "gamma_tanh", k + "one_plus_dkappa_tanh"}
                expect |= {k + "gamma", k + "one_plus_dkappa"}
        for lid in cfg["mixer_layers"]:
            cmp("%s/mixer%d/norm" % (tag, lid), sc.get("mixer.%d.norm.weight" % lid)[1], ck.get("cross_pass_mixers.%d.norm.weight" % lid)[1])
            expect |= {"mixer.%d.norm.weight" % lid, "mixer.%d.mix_a_t" % lid, "mixer.%d.mix_b_t" % lid}
        extra, missing = sorted(set(sc.h) - expect), sorted(expect - set(sc.h))
        report[tag + "/tensor_set"] = {"extra": extra, "missing": missing, "ok": not extra and not missing}
        worst += bool(extra or missing)
    # The other slots must not matter: slots above the clamp are zero in every table (else T > 3 would read untrained rows).
    zero_hi = all(all(v == 0.0 for v in ck.get(n)[1][(cap + 1) * 8192:]) for n in ck.h if n.endswith(("_pass", "_rem")) and ck.h[n]["shape"][0] == nslots)
    report["slots_above_clamp_zero"] = zero_hi
    print(json.dumps({"clamp_max_slot": cap, "failures": worst, "report": report}, indent=1))
    print("verdict", "PASS" if worst == 0 else "FAIL")


main()
