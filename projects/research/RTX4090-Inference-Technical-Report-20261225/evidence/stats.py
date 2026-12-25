"""Keyword statistics of the ledger (pinned by default to report baseline <= v3.0.514, plus live HEAD count),
and prediction-against-measurement statistics of the P records.
usage: python3 -IB stats.py <repo root> [--all]"""
import re, collections, os, sys, json, statistics
use_all = '--all' in sys.argv[2:]
r = sys.argv[1].rstrip('/') + '/ledger/'
t = open(r + 'CHANGELOG.md', encoding='utf-8').read()
all_sec = re.split(r'(?m)^(?=## v)', t)[1:]
def vtuple(s):
    m = re.match(r'## v([\d.]+)', s)
    return tuple(int(x) for x in m.group(1).split('.')) if m else (0,)
sec = all_sec if use_all else [s for s in all_sec if vtuple(s) <= (3, 0, 514)]
scope = 'all HEAD' if use_all else 'baseline <= v3.0.514'
print(f'scope {scope}: sections {len(sec)} (HEAD total {len(all_sec)}) unique versions {len({re.match(r"## (v[0-9.]+)", s).group(1) for s in sec})}')
dup = [k for k, c in collections.Counter(re.match(r'## (v[\d.]+)', s).group(1) for s in all_sec).items() if c > 1]
print('dup', dup)
def cnt(p): return sum(1 for s in sec if re.search(p, s))
PAT = {
    'prereg': '冻结|运行前提交|预登记|预注册',
    'correct': '更正|撤回|作废|不成立',
    'closed_strict': 'NO_BENEFIT|NO_GO|NO_SIGNAL|NO_FIT|REFUTED|HOLD',
    'closed_wide': 'NO_BENEFIT|NO_GO|NO_SIGNAL|NO_FIT|REFUTED|HOLD|关闭|丢弃|结案|放弃',
    'pass': 'PASS|门通过|通过全部门控|门控通过',
    'bitwise': '逐位',
    'guard': 'driver guard|驱动守卫|guard',
    'deploy': '上线|部署',
    'qwen4': 'Qwen4',
    'inkling': 'Inkling|A1|A4',
    'fact': '\\[事实\\]',
    'infer': '\\[推断\\]',
    'todo': '\\[待验证\\]',
}
for k, p in PAT.items(): print(k, cnt(p))
joined = ''.join(sec)
print('tags', {k: len(re.findall(re.escape(k), joined)) for k in ('[事实]', '[推断]', '[待验证]')})
res = [(d, len([x for x in os.listdir(os.path.join(r, 'tools', d, 'results')) if os.path.isdir(os.path.join(r, 'tools', d, 'results', x))]))
       for d in sorted(os.listdir(r + 'tools')) if os.path.isdir(r + 'tools/' + d + '/results')]
print('result dirs', len(res), sum(c for _, c in res), sorted(res, key=lambda x: -x[1])[:12])
P = [e for e in map(json.loads, filter(str.strip, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'history_method.jsonl'), encoding='utf-8'))) if e['id'][0] == 'P']
def pr(name, a):
    print(name, 'n', len(a), 'median ratio', round(statistics.median(e['ratio'] for e in a), 3),
          'below', sum(e['meas'] < e['pred_lo'] for e in a),
          'inside', sum(e['pred_lo'] <= e['meas'] <= e['pred_hi'] for e in a),
          'above', sum(e['meas'] > e['pred_hi'] for e in a),
          'under half', sum(e['ratio'] < .5 for e in a))
perf = [e for e in P if e['kind'] == '性能']
print('prediction pairs', len(P))
pr('performance', perf)
pr('performance, stated upper bounds removed', [e for e in perf if not e['stated_as_upper_bound']])
print('memory', [(e['id'], e['ratio']) for e in P if e['kind'] == '显存'])
