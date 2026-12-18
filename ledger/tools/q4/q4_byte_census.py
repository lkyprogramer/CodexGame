#!/usr/bin/env python3
"""Q4 decode byte census (read-only): weights each plain decode step streams, from tensor headers only.

Reads the GGUF expert shards (GSQ-RCO IQ3_S) and the safetensors headers of the dense checkpoint, groups tensors by
class, and prices each class in the dtype the deployed engine uses (dense Q8_0 at load, HC and router BF16, experts as
stored). No weights are loaded. Usage: q4_byte_census.py <models/qwen4 dir>
"""
import collections, glob, json, os, re, struct, sys

# GGUF ggml types: (block elements, block bytes)
GG = {0: (1, 4), 1: (1, 2), 30: (1, 2), 8: (32, 34), 12: (256, 144), 13: (256, 176), 14: (256, 210), 10: (256, 84),
      11: (256, 110), 16: (256, 66), 17: (256, 74), 18: (256, 98), 19: (256, 50), 20: (32, 18), 21: (256, 110),
      22: (256, 82), 23: (256, 136), 29: (256, 56)}
SZ = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
Q8 = 34 / 32  # Q8_0 bytes per element
EXPERTS, TOP_K = 256, 8


def rs(f):
    n, = struct.unpack('<Q', f.read(8))
    return f.read(n).decode('utf-8', 'replace')


def skip(f, t):
    if t == 8:
        rs(f)
    elif t == 9:
        at, = struct.unpack('<I', f.read(4))
        n, = struct.unpack('<Q', f.read(8))
        if at == 8:
            for _ in range(n):
                rs(f)
        else:
            f.read(SZ[at] * n)
    else:
        f.read(SZ[t])


def gguf(p):
    with open(p, 'rb') as f:
        assert f.read(4) == b'GGUF'
        f.read(4)
        nt, nk = struct.unpack('<QQ', f.read(16))
        for _ in range(nk):
            rs(f)
            t, = struct.unpack('<I', f.read(4))
            skip(f, t)
        for _ in range(nt):
            name = rs(f)
            nd, = struct.unpack('<I', f.read(4))
            dims = struct.unpack('<%dQ' % nd, f.read(8 * nd))
            t, = struct.unpack('<I', f.read(4))
            f.read(8)
            yield name, dims, t


def header(p):
    with open(p, 'rb') as f:
        n, = struct.unpack('<Q', f.read(8))
        return json.loads(f.read(n))


def dense_class(k):
    if k.startswith('model.visual') or k.startswith('mtp') or 'ngram_embedding' in k or 'embed_tokens' in k:
        return None  # not streamed per decode step (vision, MTP head, embedding gathers)
    if k == 'lm_head.weight':
        return 'lm_head'
    if 'hyper_connection' in k and k.endswith('.weight') and 'norm' not in k:
        return 'hc'
    if k.endswith('mlp.gate.weight'):
        return 'router'
    if 'shared_expert' in k:
        return 'shared'
    if 'linear_attn' in k and 'norm' not in k and not k.endswith(('A_log', 'dt_bias')):
        return 'gdn'
    if 'self_attn' in k and 'norm' not in k:
        return 'qsa'
    if '.ple.' in k:
        return 'ple'
    return 'small'


def main():
    root = sys.argv[1]
    ex = collections.defaultdict(lambda: [0, collections.Counter()])
    for p in sorted(glob.glob(root + '/ista-gsq-rco-gguf@*/*.gguf')):
        for name, dims, t in gguf(p):
            if '_exps' not in name:
                continue
            layer = int(name.split('.')[1])
            n = 1
            for d in dims:
                n *= d
            be, bb = GG[t]
            ex[layer][0] += n // be * bb
            ex[layer][1][t] += 1
    main_layers = sorted(ex)[:-1] if len(ex) == 41 else sorted(ex)  # the 41st GGUF block is the MTP layer
    expert_step = sum(ex[l][0] for l in main_layers) * TOP_K / EXPERTS
    el = collections.Counter()
    for p in sorted(glob.glob(root + '/radixark-qwen4-35b-a3b-nvfp4@*/*.safetensors')):
        for k, v in header(p).items():
            if k == '__metadata__' or ('experts.' in k and 'shared' not in k):
                continue
            if k.endswith(('_scale', 'scale_2', 'input_scale', 'weight_scale')):
                continue
            c = dense_class(k)
            if c is None:
                continue
            n = 1
            for d in v['shape']:
                n *= d
            el[c] += n
    price = {'gdn': Q8, 'qsa': Q8, 'shared': Q8, 'lm_head': Q8, 'hc': 2, 'router': 2, 'ple': 2, 'small': 4}
    rows = {c: dict(params_M=round(n / 1e6, 2), bytes_GB=round(n * price[c] / 1e9, 4)) for c, n in sorted(el.items())}
    rows['experts_top8'] = dict(layers=len(main_layers), bytes_GB=round(expert_step / 1e9, 4),
                                types={l: dict(ex[l][1]) for l in main_layers})
    weights = sum(r['bytes_GB'] for r in rows.values())
    gdn_state = 30 * 32 * 128 * 128 * 4 * 2 / 1e9  # f32 recurrent state, read and written once per step
    out = dict(classes=rows, weights_GB=round(weights, 4), gdn_state_rw_GB=round(gdn_state, 4),
               note='qsa uses the checkpoint shapes; the Swift overlay replaces values, not shapes. ple: one layer, small.')
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == '__main__':
    main()
