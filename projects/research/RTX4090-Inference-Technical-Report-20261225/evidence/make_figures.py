"""Draw the report figures as static SVG from the evidence files. No third-party packages.
usage: python3 -IB make_figures.py <evidence dir> <output dir>"""
import json, sys, os
ev, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
INK, INK2, GRID, SURF = '#191919', '#666666', '#e6e6e6', '#ffffff'
BLUE, ORANGE, AQUA, YELLOW = '#257de0', '#f47230', '#00b894', '#f2a600'
FONT = "system-ui,-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei','Noto Sans CJK SC','WenQuanYi Micro Hei',sans-serif"
def T(x, y, s, size=13, fill=INK, anchor='start', weight=400):
    s = s.replace('&', '&amp;').replace('<', '&lt;')
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{s}</text>'
def L(x1, y1, x2, y2, c=GRID, w=1):
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{c}" stroke-width="{w}"/>'
def dot(x, y, c, r=4.5):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{c}" stroke="{SURF}" stroke-width="2"/>'
def hbar(x0, x1, y, h, c):
    r = min(4, abs(x1 - x0))
    if x1 >= x0: return f'<path d="M{x0:.1f},{y:.1f}H{x1-r:.1f}q{r},0 {r},{r}V{y+h-r:.1f}q0,{r} -{r},{r}H{x0:.1f}Z" fill="{c}"/>'
    return f'<path d="M{x0:.1f},{y:.1f}H{x1+r:.1f}q-{r},0 -{r},{r}V{y+h-r:.1f}q0,{r} {r},{r}H{x0:.1f}Z" fill="{c}"/>'
def save(name, w, h, title, desc, body):
    s = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" font-family="{FONT}">'
         f'<title>{title}</title><desc>{desc}</desc><rect width="{w}" height="{h}" fill="{SURF}"/>' + ''.join(body) + '</svg>\n')
    open(os.path.join(out, name), 'w', encoding='utf-8').write(s)

# Figure 1: 204,800-token cold prefill, same gate and same quantisation for every point (Q043-Q055)
steps = [('改写前', 54.7), ('P2b', 31.3), ('P3', 29.5), ('P4', 26.2), ('P5b', 24.0), ('P6b', 23.06), ('P7', 20.06), ('P8', 18.48), ('P9', 18.18), ('P10', 17.76), ('P12', 17.486)]
W, H, l, r, t, b = 760, 380, 56, 28, 64, 48
X = lambda i: l + 24 + i * (W - l - r - 48) / (len(steps) - 1)
Y = lambda v: t + (60 - v) / 60 * (H - t - b)
g = [T(16, 26, '204,800 token 冷预填：54.7 s → 17.5 s', 16, weight=600), T(16, 46, '秒，命令行正式门，2026-12-09 至 12-11，每点是一次过门的合并', 12, INK2)]
for v in range(0, 61, 10):
    g += [L(l, Y(v), W - r, Y(v), '#bdbdbd' if v == 0 else GRID), T(l - 8, Y(v) + 4, str(v), 12, INK2, 'end')]
g.append('<polyline fill="none" stroke="%s" stroke-width="2" stroke-linejoin="round" points="%s"/>' % (BLUE, ' '.join(f'{X(i):.1f},{Y(v):.1f}' for i, (_, v) in enumerate(steps))))
for i, (n, v) in enumerate(steps):
    g += [dot(X(i), Y(v), BLUE), T(X(i), H - b + 20, n, 12, INK2, 'middle')]
for i, dy in ((0, 0), (1, -12), (3, -12), (6, -12), (7, -12), (10, -12)):
    n, v = steps[i]; g.append(T(X(i) + (12 if i < 2 else 0), Y(v) + (5 if i == 0 else -8 if i == 1 else dy), f'{v:.1f}', 13, INK, 'start' if i < 2 else 'middle', 600))
save('fig1_prefill.svg', W, H, '204,800 token 冷预填随版本下降', '由 54.7 秒经十步降到 17.5 秒', g)

# Figure 2: the same fine-tuned draft on three kinds of traffic (S006-S008)
rows = [('与训练同类的真实会话（12-22）', 3.536 / 2.741 - 1, '2.741 → 3.536'), ('公开数据', 2.903 / 2.679 - 1, '2.679 → 2.903'), ('另一组 Pi 任务', 4.120 / 3.872 - 1, '3.872 → 4.120')]
W, H, l, r, t = 760, 214, 232, 150, 72
X = lambda v: l + v / .30 * (W - l - r)
g = [T(16, 26, '同一份微调草稿，流量越像训练数据，增益越大', 16, weight=600), T(16, 46, '离线每轮 token 数相对发布版草稿的增幅', 12, INK2)]
g.append(L(X(0), t, X(0), t + 126, '#bdbdbd'))
for i, (n, v, raw) in enumerate(rows):
    y = t + 12 + i * 40
    g += [hbar(X(0), X(v), y, 22, BLUE), T(l - 12, y + 16, n, 13, INK, 'end'), T(X(v) + 8, y + 16, f'+{v*100:.1f}%', 13, INK, weight=600), T(X(v) + 60, y + 16, raw, 12, INK2)]
save('fig2_draft.svg', W, H, '同一份微调草稿在三种流量上的离线增益', '同类会话 29%，公开数据 8.4%，另一组任务 6.4%', g)

# Figure 3: predicted range against measured value, scaled so that the middle of the prediction is 100% (P records)
p = os.path.join(ev, 'history_method.jsonl')
if os.path.exists(p):
    rec = [e for e in map(json.loads, filter(str.strip, open(p, encoding='utf-8'))) if e['id'].startswith('P') and e.get('in_figure')]
    rec.sort(key=lambda e: e['ratio'])
    RH = 22; W, l, r, t = 760, 236, 64, 92; H = t + RH * len(rec) + 44
    lo, hi = 0, 170
    X = lambda v: l + (max(lo, min(hi, v)) - lo) / (hi - lo) * (W - l - r)
    g = [T(16, 26, '多数改动的实测收益低于事前预测', 16, weight=600), T(16, 46, '把每条预测区间的中点记为 100%；实测落在 100% 左侧就是预测偏乐观', 12, INK2),
         f'<rect x="16" y="59" width="22" height="8" rx="4" fill="{GRID}"/>', T(44, 67, '预测区间', 12, INK2), dot(116, 63, BLUE), T(126, 67, '实测', 12, INK2)]
    for v in (0, 50, 100, 150):
        g += [L(X(v), t - 6, X(v), H - 36, '#8c8c8c' if v == 100 else ('#bdbdbd' if v == 0 else GRID)), T(X(v), H - 18, f'{v}%', 12, INK2, 'middle')]
    for i, e in enumerate(rec):
        y = t + RH * i + RH / 2; mid = (e['pred_lo'] + e['pred_hi']) / 2
        a, c = X(100 * e['pred_lo'] / mid), X(100 * e['pred_hi'] / mid)
        if c - a < 4: a, c = (a + c) / 2 - 2, (a + c) / 2 + 2
        g += [T(l - 12, y + 4, e['short'], 12, INK, 'end'), f'<rect x="{a:.1f}" y="{y-4:.1f}" width="{c-a:.1f}" height="8" rx="4" fill="#cfcfcf"/>', dot(X(100 * e['ratio']), y, BLUE), T(W - r + 10, y + 4, f"{100*e['ratio']:.0f}%", 12, INK, weight=600)]
    save('fig3_prediction.svg', W, H, '事前预测与实测', '每行一项改动，灰条为预测区间，圆点为实测', g)
print(sorted(os.listdir(out)))
