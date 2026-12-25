"""Rebuild evidence/INDEX.md from the four evidence JSONL files.
usage: python3 -IB build_index.py <evidence dir>"""
import json, os, sys, urllib.parse

ev = sys.argv[1]
groups = [
    ('Q', 'Q · Qwen4 阶段', 'qwen4.jsonl'),
    ('I', 'I · Inkling 阶段与循环模型', 'inkling.jsonl'),
    ('H', 'H · 早期与旁支阶段', 'history_method.jsonl'),
    ('N', 'N · 负结果', 'history_method.jsonl'),
    ('P', 'P · 预测对实测', 'history_method.jsonl'),
    ('C', 'C · 更正与事故', 'history_method.jsonl'),
    ('S', 'S · 环境与补充', 'site.jsonl'),
]
cache = {}
def load(fn):
    if fn not in cache:
        p = os.path.join(ev, fn)
        cache[fn] = [json.loads(l) for l in open(p, encoding='utf-8') if l.strip()]
    return cache[fn]

total = sum(len([e for e in load(fn) if e['id'].startswith(pfx)]) for pfx, _, fn in groups)
lines = [
    '# 证据索引',
    '',
    f'共 {total} 条。来源是仓库内的原始文件；逐字摘录、备注和预测字段见同目录的 JSONL。标签为空表示 [事实]。',
]
for pfx, title, fn in groups:
    recs = [e for e in load(fn) if e['id'].startswith(pfx)]
    lines += ['', f'## {title}（{len(recs)}）', '', '| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |', '|---|---|---|---|---|---|']
    for e in recs:
        lbl = '' if e.get('label', '事实') == '事实' else f"[{e['label']}]"
        p = e['path']
        parts = p.split('/')
        disp = '/'.join(parts[-2:]) if len(parts) >= 2 else p
        url = '../../../../' + urllib.parse.quote(p, safe='/._-ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789')
        claim = e['claim'].replace('<', '&lt;').replace('|', '\\|')
        lines.append(f"| {e['id']} | {e.get('date', '')} | {e.get('version', '')} | {claim} | {lbl} | [{disp}]({url}) |")

out = os.path.join(ev, 'INDEX.md')
open(out, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
print('wrote', out, 'records', total)
