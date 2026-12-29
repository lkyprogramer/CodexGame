#!/usr/bin/env python3
"""rules_confirm.txt: confirm.py check | run | sum"""
import json, random, sys
import tl
from tl import L, E, MT, O, brief, grade
G = tl.mod('make_mt_probe', L / 'runs/q4/r28/c32/eval/make_mt_probe.py')
def items():
    q = []; old = {r['prompt_chat'] for r in map(json.loads, open(L / 'runs/q4/r28/c32/eval/mt_pilot.jsonl'))}
    for s in (20261301, 20261302):
        G.PILOT_SEED = s
        for r in G.generate_split('pilot'):
            if r['domain'] == 'code_patch' or r['prompt_chat'] in old: continue
            q.append(dict(id=f"{s}/{r['case_id']}", world=f"{s}/{r['world_id']}", kind=r['domain'], prompt=r['prompt_chat'], mt=r))
    for s in range(910, 930):
        for k, g, d in (('F1.perm', E.gen_f1_perm, 32), ('F1.reg', E.gen_f1_reg, 32), ('F2', E.gen_f2, 8), ('F3', E.gen_f3, 6)):
            it = g(s, d); q.append(dict(id=it['id'], world=it['id'], kind=k, prompt=it['prompt'], ev=it))
    new = len(q); G.PILOT_SEED = 20261226
    for t in (1, 2):
        q += [dict(id=f"again{t}/{r['case_id']}", world=r['world_id'], kind='code_patch', prompt=r['prompt_chat'], mt=r) for r in G.generate_split('pilot') if r['domain'] == 'code_patch']
    return q, new
if __name__ == '__main__':
    c = sys.argv[1]; q, new = items()
    if c == 'check':
        print(new, 'new', len(q) - new, 'again', len({x['id'] for x in q}), 'ids', len({x['prompt'] for x in q[:new]}), 'different new prompts')
        for x in q:
            ref = x['mt']['reference_output'] if 'mt' in x else 'ANSWER: ' + E.format_answer(x['ev']['answer'], x['ev']['meta']['atype'])
            assert grade(x, ref, 'stop') and not grade(x, '', 'stop'), x['id']
        print('check ok')
    if c == 'run':
        tl.items = lambda _: q
        # tl.arms runs high and xhigh; here only high
        import hashlib
        for m in tl.M:
            with tl.Server('confirm_' + m, m, 'dflash2', 40960), open(O / f'confirm_{m}_high.jsonl', 'w') as f:
                tl.ask('Say hello.', 32, 'high', 1)
                for x in q:
                    r, a, th = tl.ask(x['prompt'], 16384, 'high', int(hashlib.sha256(x['id'].encode()).hexdigest()[:8], 16) % 1000000007)
                    f.write(json.dumps(dict(id=x['id'], world=x['world'], kind=x['kind'], ok=grade(x, a, r['finish']), **r)) + '\n'); f.flush()
            print(m, brief(tl.load('confirm', m, 'high')), flush=True)
        tl.guard()
    if c == 'sum':
        R = {m: tl.load('confirm', m, 'high') for m in tl.M}; rnd = random.Random(31)
        for name, cut in (('new', slice(0, new)), ('code_patch again', slice(new, None))):
            X = {m: R[m][cut] for m in R}; W = sorted({r['world'] for r in X['stock']}); by = {m: {w: [r for r in X[m] if r['world'] == w] for w in W} for m in X}
            def fig(m, ws):
                t = lambda n, k: sum(r[k] for w in ws for r in by[n][w]); n = sum(len(by[m][w]) for w in ws)
                return t(m, 'out') / t('stock', 'out'), (t(m, 's') / max(1, t(m, 'ok'))) / (t('stock', 's') / max(1, t('stock', 'ok'))), 100 * (t(m, 'ok') - t('stock', 'ok')) / n
            draws = [[rnd.choice(W) for _ in W] for _ in range(10000)]; print('==', name)
            for m in R:
                f = fig(m, W); s = [sorted(v) for v in zip(*(fig(m, d) for d in draws))]; b = brief(X[m])
                meets = f[0] <= .92 and f[1] <= .92 and s[0][9749] < 1 and f[2] >= -2 and b['cut'] <= brief(X['stock'])['cut']
                print(m, b, '| tokens %.3f [%.3f, %.3f] | s per pass %.3f [%.3f, %.3f] | passes %+.1f points [%+.1f, %+.1f]' % tuple(v for i in range(3) for v in (f[i], s[i][250], s[i][9749])), 'MEETS' if meets and m != 'stock' else '')
                print('    ', {k: '%d/%d %d' % (sum(r['ok'] for r in X[m] if r['kind'] == k), sum(r['kind'] == k for r in X[m]), sum(r['out'] for r in X[m] if r['kind'] == k)) for k in sorted({r['kind'] for r in X[m]})})
