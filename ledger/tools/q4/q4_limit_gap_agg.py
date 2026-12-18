#!/usr/bin/env python3
"""Aggregates of the production request log for the limit-gap review (v3.0.470). Run on the 4090 only.

Prints per-boot counts and ratios: no prompt, answer, token id or boot id leaves this script. The log has no wall
clock, so boots are numbered in file order. Boots with fewer than --min requests (health checks) are skipped.
Usage: q4_limit_gap_agg.py [log] [--min 20]
"""
import argparse, collections, json, os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('log', nargs='?', default=os.path.expanduser('~/qwen4-prod/logs/requests.jsonl'))
    ap.add_argument('--min', type=int, default=20)
    a = ap.parse_args()
    order, S = [], collections.defaultdict(collections.Counter)
    with open(a.log) as f:
        for line in f:
            r = json.loads(line)
            if r.get('event') != 'request_end':
                continue
            b = r['boot']
            if b not in order:
                order.append(b)
            d, s = r.get('data') or {}, S[b]
            t = d.get('tokens')
            tok = len(t) if isinstance(t, list) else (t or 0)
            pre = (d.get('begin_ms') or 0) + (d.get('prefill_ms') or 0)
            s['n'] += 1
            s['pre_ms'] += pre
            s['dec_ms'] += d.get('decode_ms') or 0
            s['tok'] += tok
            s['ptok'] += d.get('prompt_tokens') or 0
            s['reused'] += d.get('reused_tokens') or 0
            s['cold'] += (d.get('reused_tokens') or 0) == 0
            mode = str(d.get('mode'))
            s['mode:' + mode] += 1
            if mode.startswith('spec'):
                s['sdec_ms'] += d.get('decode_ms') or 0
                s['stok'] += tok
                for k in ('rounds', 'lookup_rounds'):
                    s[k] += d.get(k) or 0
    print('boot  n  modes  gpu_s  decode_share  decode_tok_s  spec_tok_per_round  spec_ms_per_round  lookup_round_share  '
          'prompt_reuse  cold  prefill_tok_s')
    for i, b in enumerate(order):
        s = S[b]
        if s['n'] < a.min:
            continue
        gpu = s['pre_ms'] + s['dec_ms']
        modes = ','.join('%s=%d' % (k[5:], v) for k, v in sorted(s.items()) if k.startswith('mode:'))
        r = max(s['rounds'], 1)
        print('#%d%s  %d  %s  %.0f  %.1f%%  %.0f  %.2f  %.2f  %.1f%%  %.1f%%  %d  %.0f' % (
            i, ' (last)' if i == len(order) - 1 else '', s['n'], modes, gpu / 1e3, 100 * s['dec_ms'] / max(gpu, 1),
            s['tok'] / max(s['dec_ms'], 1) * 1e3, s['stok'] / r, s['sdec_ms'] / r, 100 * s['lookup_rounds'] / r,
            100 * s['reused'] / max(s['ptok'], 1), s['cold'], (s['ptok'] - s['reused']) / max(s['pre_ms'], 1) * 1e3))


if __name__ == '__main__':
    main()
