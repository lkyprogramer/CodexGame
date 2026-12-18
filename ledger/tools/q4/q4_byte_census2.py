#!/usr/bin/env python3
"""Q4 decode byte census for the deployed configuration (read-only, v3.0.470).

q4_byte_census.py (v3.0.419) priced every dense group in Q8_0 and the LM head in Q8_0. Production has since moved to
ASTRAL_Q4_HEAD=hybrid (v3.0.428: the draft-vocabulary rows in Q8_0, the other rows NVFP4) and to ASTRAL_Q4_DENSE_LOW=
gdn,qsa,shared,ple with ASTRAL_Q4_DENSE_Q6=1 (v3.0.435: those groups packed in six bits). This script reuses the
v3.0.419 header readers unchanged, prices each class as the deployed engine stores it, and adds the context-dependent
reads of a decode step (QSA index keys in f32, the FP8 K/V of the kept positions). No weights are loaded.

Usage: q4_byte_census2.py <models/qwen4 dir> [--draft-rows 65536] [--ctx 8192,32768,204800] [--bw 945.9]
"""
import argparse, collections, glob, importlib.util, json, os

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location('q4_byte_census', os.path.join(HERE, 'q4_byte_census.py'))
bc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bc)

Q8 = 34 / 32             # Q8_0: 32 int8 values and an f16 scale
Q6 = 0.5 + 0.25 + 2 / 32  # gemv.cu (v3.0.435): K/2 bytes of nibbles and K/4 bytes of bit pairs per row, plus the Q8_0 scale plane
NVFP4 = 0.5 + 1 / 16     # 4-bit values and one e4m3 scale per 16
QSA_LAYERS, IDX_COMPRESS, IDX_DIM, BUDGET, KV_HEADS, HEAD_DIM = 10, 4, 128, 2048, 2, 256


def dense_elements(root):
    el, ple_keys = collections.Counter(), []
    for p in sorted(glob.glob(root + '/radixark-qwen4-35b-a3b-nvfp4@*/*.safetensors')):
        for k, v in bc.header(p).items():
            if k == '__metadata__' or ('experts.' in k and 'shared' not in k):
                continue
            if k.endswith(('_scale', 'scale_2', 'input_scale', 'weight_scale')):
                continue
            c = bc.dense_class(k)
            if c is None:
                continue
            if c == 'ple':
                ple_keys.append(k)
                if not k.endswith(('ple.key_proj.weight', 'ple.value_proj.weight')):
                    c = 'ple_other'  # not in the engine's "ple" dense group
            n = 1
            for d in v['shape']:
                n *= d
            el[c] += n
            if c == 'lm_head':
                el['lm_head_rows'] = v['shape'][0]
    return el, ple_keys


def expert_bytes(root):
    ex = collections.defaultdict(int)
    for p in sorted(glob.glob(root + '/ista-gsq-rco-gguf@*/*.gguf')):
        for name, dims, t in bc.gguf(p):
            if '_exps' not in name:
                continue
            n = 1
            for d in dims:
                n *= d
            be, bb = bc.GG[t]
            ex[int(name.split('.')[1])] += n // be * bb
    layers = sorted(ex)[:-1] if len(ex) == 41 else sorted(ex)
    return sum(ex[l] for l in layers) * bc.TOP_K / bc.EXPERTS, len(layers)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--draft-rows', type=int, default=65536)
    ap.add_argument('--ctx', default='8192,32768,204800')
    ap.add_argument('--bw', type=float, default=945.9)
    a = ap.parse_args()
    el, ple_keys = dense_elements(a.root)
    rows = el.pop('lm_head_rows')
    cols = el['lm_head'] // rows
    head = a.draft_rows * cols * Q8 + (rows - a.draft_rows) * cols * NVFP4
    price = {'gdn': Q6, 'qsa': Q6, 'shared': Q6, 'ple': Q6, 'hc': 2, 'router': 2, 'ple_other': 2, 'small': 4}
    classes = {c: dict(params_M=round(n / 1e6, 2), bytes_GB=round(n * price[c] / 1e9, 4)) for c, n in sorted(el.items()) if c != 'lm_head'}
    classes['lm_head'] = dict(rows=rows, q8_rows=a.draft_rows, bytes_GB=round(head / 1e9, 4))
    exp, nl = expert_bytes(a.root)
    classes['experts_top8'] = dict(layers=nl, bytes_GB=round(exp / 1e9, 4))
    weights = sum(c['bytes_GB'] for c in classes.values())
    gdn_state = 30 * 32 * 128 * 128 * 4 * 2 / 1e9
    per_ctx = {}
    for ctx in (int(x) for x in a.ctx.split(',')):
        idx = QSA_LAYERS * -(-ctx // IDX_COMPRESS) * IDX_DIM * 4 / 1e9
        kv = QSA_LAYERS * min(ctx, BUDGET) * 2 * KV_HEADS * HEAD_DIM / 1e9
        total = weights + gdn_state + idx + kv
        per_ctx[ctx] = dict(index_keys_GB=round(idx, 4), kept_kv_GB=round(kv, 4), total_GB=round(total, 4),
                            floor_ms=round(total / a.bw * 1e3, 3))
    v419 = dict(gdn=1.075, qsa=0.304, shared=0.134, lm_head=0.540, hc=0.685, experts_top8=0.410)
    out = dict(classes=classes, weights_GB=round(weights, 4), gdn_state_rw_GB=round(gdn_state, 4), bw_GBps=a.bw,
               per_ctx=per_ctx, v419_weights_GB=3.234,
               delta_vs_v419_GB={c: round(classes[c]['bytes_GB'] - v, 4) for c, v in v419.items()},
               ple_keys_sample=ple_keys[:4], ple_keys=len(ple_keys),
               note='hc and router stay BF16 (ASTRAL_Q4_HC_Q8 off); index keys f32 (ASTRAL_Q4_IDX_K16 off); '
                    'K/V FP8 for the kept positions (indexer_budget 2048). Bytes each plain step must read once; '
                    'L2 read-ahead moves the same bytes earlier and is not counted again.')
    print(json.dumps(out, indent=1, sort_keys=True))


if __name__ == '__main__':
    main()
