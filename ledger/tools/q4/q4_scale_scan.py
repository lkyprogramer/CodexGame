import json, struct, sys, os, re, collections
d = sys.argv[1]
files = sorted(f for f in os.listdir(d) if f.endswith('.safetensors') and not os.path.exists(os.path.join(d, f + '.aria2')))
s2 = {}; inp = {}; bad_scale = collections.Counter(); sampled = 0; hist = collections.Counter()
for f in files:
    p = os.path.join(d, f)
    with open(p, 'rb') as fh:
        n = struct.unpack('<Q', fh.read(8))[0]; h = json.loads(fh.read(n)); base = 8 + n
        for k, v in h.items():
            if k == '__metadata__': continue
            a, b = v['data_offsets']
            m = re.match(r'model\.language_model\.layers\.(\d+)\.mlp\.experts\.(\d+)\.(gate|up|down)_proj\.(weight_scale_2|input_scale|weight_scale)$', k)
            if not m: continue
            L, e, pj, kind = int(m[1]), int(m[2]), m[3], m[4]
            if kind == 'weight_scale':
                if e < 4:  # sample the block scales of 4 experts per layer
                    fh.seek(base + a); raw = fh.read(b - a); sampled += len(raw)
                    for x in raw:
                        if x & 0x80 or x == 0x7f: bad_scale[x] += 1
                        hist[x >> 3] += 1
                continue
            fh.seek(base + a); val = struct.unpack('<f', fh.read(4))[0]
            (s2 if kind == 'weight_scale_2' else inp)[(L, e, pj)] = val
pairs = [(k[0], k[1]) for k in s2 if k[2] == 'gate' and (k[0], k[1], 'up') in s2]
diff = [(L, e, s2[(L, e, 'gate')], s2[(L, e, 'up')]) for L, e in pairs if s2[(L, e, 'gate')] != s2[(L, e, 'up')]]
ratios = sorted(s2[(L, e, 'gate')] / s2[(L, e, 'up')] for L, e, *_ in diff) if diff else []
layers = sorted({k[0] for k in s2})
iv = collections.Counter(round(v, 6) for v in inp.values())
print(json.dumps({'files': files, 'layers': layers, 'scale2_count': len(s2), 'gate_up_pairs': len(pairs), 'gate_up_scale2_differ': len(diff),
  'diff_examples': diff[:5], 'ratio_min_max': [ratios[0], ratios[-1]] if ratios else None,
  'scale2_min_max': [min(s2.values()), max(s2.values())] if s2 else None,
  'input_scale_distinct': len(iv), 'input_scale_top': iv.most_common(3),
  'block_scale_sampled_bytes': sampled, 'block_scale_bad': dict(bad_scale), 'block_scale_exp_hist': sorted(hist.items())}, indent=1))
