"""Draw the 8 report figures as static SVG from the verified evidence files. No third-party packages.
usage: python3 -IB make_figures.py <evidence dir> <output dir>"""
import collections, json, math, os, sys

ev, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
INK, INK2, GRID, SURF = '#191919', '#666666', '#e6e6e6', '#ffffff'
BLUE, ORANGE, AQUA, YELLOW, SLATE, PURPLE = '#257de0', '#f47230', '#00b894', '#f2a600', '#607080', '#6c5ce7'
FONT = "system-ui,-apple-system,'Segoe UI','PingFang SC','Microsoft YaHei','Noto Sans CJK SC','WenQuanYi Micro Hei',sans-serif"

def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def T(x, y, s, size=13, fill=INK, anchor='start', weight=400):
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{esc(s)}</text>'

def L(x1, y1, x2, y2, c=GRID, w=1, dash=''):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{c}" stroke-width="{w}"{da}/>'

def R(x, y, w, h, fill, rx=0, stroke='', sw=1, opacity=1.0):
    st = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ''
    rc = f' rx="{rx}"' if rx else ''
    op = f' fill-opacity="{opacity}"' if opacity < 1.0 else ''
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(0.0, w):.1f}" height="{max(0.0, h):.1f}" fill="{fill}"{rc}{st}{op}/>'

def dot(x, y, c, r=4.5):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{c}" stroke="{SURF}" stroke-width="1.8"/>'

def diamond(x, y, c, r=5.0):
    pts = f'{x:.1f},{y-r:.1f} {x+r:.1f},{y:.1f} {x:.1f},{y+r:.1f} {x-r:.1f},{y:.1f}'
    return f'<polygon points="{pts}" fill="{c}" stroke="{SURF}" stroke-width="1.5"/>'

def hbar(x0, x1, y, h, c):
    r = min(4.0, abs(x1 - x0) / 2.0, h / 2.0)
    if abs(x1 - x0) < 1.0:
        return R(min(x0, x1), y, max(1.0, abs(x1 - x0)), h, c)
    if x1 >= x0:
        return f'<path d="M{x0:.1f},{y:.1f}H{x1-r:.1f}q{r},0 {r},{r}V{y+h-r:.1f}q0,{r} -{r},{r}H{x0:.1f}Z" fill="{c}"/>'
    return f'<path d="M{x0:.1f},{y:.1f}H{x1+r:.1f}q-{r},0 -{r},{r}V{y+h-r:.1f}q0,{r} {r},{r}H{x0:.1f}Z" fill="{c}"/>'

def vbar(x, y0, y1, w, c):
    top, bot = min(y0, y1), max(y0, y1)
    r = min(3.5, (bot - top) / 2.0, w / 2.0)
    if bot - top < 1.5:
        return R(x, top, w, max(1.0, bot - top), c)
    return f'<path d="M{x:.1f},{bot:.1f}V{top+r:.1f}q0,-{r} {r},-{r}H{x+w-r:.1f}q{r},0 {r},{r}V{bot:.1f}Z" fill="{c}"/>'

def save(name, w, h, title, desc, body):
    s = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" font-family="{FONT}">'
         f'<title>{esc(title)}</title><desc>{esc(desc)}</desc><rect width="{w}" height="{h}" fill="{SURF}"/>'
         + ''.join(body) + '</svg>\n')
    open(os.path.join(out, name), 'w', encoding='utf-8').write(s)

# ---------------------------------------------------------------------------
# Figure 1: Full 204,800-token cold prefill trajectory (Q027, Q029, Q036, Q043-Q055)
# ---------------------------------------------------------------------------
pre_steps = [('M2a 块128', 127.3), ('块512', 89.0), ('IQ3_S 块1024', 57.9)]
gate_steps = [
    ('改写前', 54.7), ('P2b', 31.3), ('P3', 29.5), ('P4', 26.2), ('P5b', 24.0),
    ('P6b', 23.06), ('P7', 20.06), ('P8', 18.48), ('P9', 18.18), ('P10', 17.76), ('P12', 17.486),
]
all_steps = pre_steps + gate_steps
W, H, l, r, t, b = 860, 412, 56, 40, 82, 58
X = lambda i: l + 28 + i * (W - l - r - 56) / (len(all_steps) - 1)
Y = lambda v: t + (140 - v) / 140 * (H - t - b)
div_x = (X(2) + X(3)) / 2
g = [
    T(16, 26, '204,800 token 冷预填全链路：127.3 s → 54.7 s → 17.5 s', 16, weight=600),
    T(16, 46, '秒；左段为量化腾出工作区放大分块（Q027/Q029/Q036），右段为同一 H-S 底座命令行正式门 11 步改写（Q043–Q055）', 12, INK2),
    R(l, t, div_x - l, H - t - b, '#f7f9fb'),
    T((l + div_x) / 2, t - 10, '容量与分块解锁', 11.5, SLATE, 'middle', 600),
    T((div_x + W - r) / 2, t - 10, '同量化底座内核改写序列（54.7 s → 17.5 s，3.13×）', 11.5, BLUE, 'middle', 600),
]
for v in range(0, 141, 20):
    g += [L(l, Y(v), W - r, Y(v), '#bdbdbd' if v == 0 else GRID), T(l - 8, Y(v) + 4, str(v), 12, INK2, 'end')]
g.append(L(div_x, t - 18, div_x, H - b, '#c8c8c8', 1, '4,3'))
g.append('<polyline fill="none" stroke="%s" stroke-width="2" stroke-dasharray="5,4" points="%s"/>' % (
    SLATE, ' '.join(f'{X(i):.1f},{Y(v):.1f}' for i, (_, v) in enumerate(all_steps[:4]))))
g.append('<polyline fill="none" stroke="%s" stroke-width="2.4" stroke-linejoin="round" points="%s"/>' % (
    BLUE, ' '.join(f'{X(i+3):.1f},{Y(v):.1f}' for i, (_, v) in enumerate(gate_steps))))
for i, (n, v) in enumerate(all_steps):
    c = SLATE if i < 3 else BLUE
    g.append(dot(X(i), Y(v), c, 4.5))
    if i < 3:
        g.append(T(X(i), H - b + (18 if i != 2 else 34), n, 11, SLATE, 'middle'))
    else:
        g.append(T(X(i), H - b + 18, n, 11.5, INK2, 'middle'))
val_pos = [
    (0, 10, 4, 'start', SLATE),
    (1, 10, -4, 'start', SLATE),
    (2, -8, -10, 'end', SLATE),
    (3, 8, -8, 'start', INK),
    (4, 0, -11, 'middle', INK),
    (6, 0, -11, 'middle', INK),
    (9, 0, -11, 'middle', INK),
    (10, 0, 18, 'middle', INK),
    (13, 0, -11, 'middle', BLUE),
]
for idx, dx, dy, anc, col in val_pos:
    _, v = all_steps[idx]
    g.append(T(X(idx) + dx, Y(v) + dy, f'{v:.1f}', 12, col, anc, 600))
g += [
    T(X(4), Y(31.3) + 20, '八项合并 −42.8%', 11, BLUE, 'middle'),
    T(X(6), Y(26.2) - 24, 'INT8 张量核', 11, BLUE, 'middle'),
    T(X(9), Y(20.06) - 24, 'ncu 消冗余读 + 64B 合并', 11, BLUE, 'middle'),
    T(W - r - 4, t + 20, '注：首次上线 HTTP 冷首字口径为 16.24 s 〔Q076〕', 11, INK2, 'end'),
]
save('fig1_prefill.svg', W, H, '204,800 token 冷预填全链路演进', '从 M2a 127.3 秒经 IQ3_S 解锁大块到正式门 54.7 秒再到 17.5 秒', g)

# ---------------------------------------------------------------------------
# Figure 2: Fine-tuned draft across traffic regimes, v2 vs v1 (S006-S008, S022, Q136)
# ---------------------------------------------------------------------------
W, H, l, r, t = 860, 248, 236, 272, 80
X = lambda v: l + v / 0.30 * (W - l - r)
g = [
    T(16, 26, '微调草稿离线增益：流量越像训练数据，增益越大', 16, weight=600),
    T(16, 46, '离线每轮 token 数相对发布版草稿的增幅（截断 0.35、取最大）〔S006–S008 S022〕', 12, INK2),
    R(16, 58, 14, 10, BLUE, 2), T(36, 67, '第二版（私有 + 公开数据，上线候选）', 12, INK2),
    R(268, 58, 14, 10, SLATE, 2), T(288, 67, '第一版（仅私有流量；随机留出曾误报 +34% 〔Q136〕）', 12, INK2),
    L(X(0), t - 4, X(0), H - 24, '#bdbdbd'),
]
for pct in (0.10, 0.20, 0.30):
    g += [L(X(pct), t - 4, X(pct), H - 24, GRID), T(X(pct), H - 8, f'+{int(pct*100)}%', 11, INK2, 'middle')]

row_specs = [
    ('与训练同类的真实会话（12-22）', 3.536 / 2.741 - 1, '2.741 → 3.536', None, '第一版参与训练，不比'),
    ('公开数据留出集', 2.903 / 2.679 - 1, '2.679 → 2.903', None, ''),
    ('另一组 Pi 重放集（12-20）', 4.120 / 3.872 - 1, '3.872 → 4.120 (第二版)', 4.093 / 3.872 - 1, '3.872 → 4.093 (第一版)'),
]
for i, (name, v2, raw2, v1, raw1) in enumerate(row_specs):
    y = t + 8 + i * 48
    g.append(T(l - 12, y + 16, name, 13, INK, 'end'))
    if v1 is None:
        g += [
            hbar(X(0), X(v2), y + 2, 20, BLUE),
            T(X(v2) + 8, y + 17, f'+{v2*100:.1f}%', 13, INK, weight=600),
            T(X(v2) + 60, y + 17, raw2 + (f'（{raw1}）' if raw1 else ''), 11.5, INK2),
        ]
    else:
        g += [
            hbar(X(0), X(v2), y, 13, BLUE),
            T(X(v2) + 8, y + 11, f'+{v2*100:.1f}%', 12, INK, weight=600),
            T(X(v2) + 56, y + 11, raw2, 11.5, INK2),
            hbar(X(0), X(v1), y + 16, 13, SLATE),
            T(X(v1) + 8, y + 27, f'+{v1*100:.1f}%', 12, SLATE, weight=600),
            T(X(v1) + 56, y + 27, raw1, 11.5, INK2),
        ]
save('fig2_draft.svg', W, H, '微调草稿在三种流量上的离线增益（含第一版与第二版对照）', '第二版同类会话 +29.0%，公开数据 +8.4%，另一组 Pi +6.4%；第一版在另一组 Pi 上为 +5.7%', g)

# ---------------------------------------------------------------------------
# Figure 3: Predictions vs measurements — performance (29) + memory sub-panel (9)
# ---------------------------------------------------------------------------
hm_path = os.path.join(ev, 'history_method.jsonl')
hm_records = [json.loads(line) for line in open(hm_path, encoding='utf-8') if line.strip()]
perf_rec = sorted([e for e in hm_records if e['id'].startswith('P') and e.get('in_figure')], key=lambda e: e['ratio'])
mem_labels = {
    'P017': 'Inkling 开草稿最大上下文 (P017)',
    'P030': '200K 无草稿显存余量 (P030)',
    'P031': '权重连续区节省 (P031)',
    'P032': '草稿改 Q8_0 节省 (P032)',
    'P033': '200K 带草稿显存余量 (P033)',
    'P034': '预填每 token 工作区增量 (P034)',
    'P035': '循环三遍多占会话显存 (P035)',
    'P036': '路由专家换 IQ3_S 省显存 (P036)',
    'P037': '统一 KV 池每 4K token 成本 (P037)',
}
mem_rec = sorted([e for e in hm_records if e['id'].startswith('P') and e.get('kind') == '显存'], key=lambda e: e['ratio'])

RH = 21
W, l, r, t = 820, 248, 98, 96
perf_h = RH * len(perf_rec)
gap_h = 54
mem_h = RH * len(mem_rec)
H = t + perf_h + gap_h + mem_h + 42
lo, hi = 0.0, 165.0
X = lambda v: l + (max(lo, min(hi, v)) - lo) / (hi - lo) * (W - l - r)

g = [
    T(16, 26, '事前预测与实测对比：性能预测中位数仅 58%，显存账本集中在 100%', 16, weight=600),
    T(16, 46, '每行把预测区间中点（或声明的理论上界）记为 100%；圆点 / 菱形落在 100% 左侧表示预测偏乐观', 12, INK2),
    R(16, 58, 22, 8, '#cfcfcf', 4), T(44, 66, '预测区间 / 单值', 11.5, INK2),
    dot(150, 62, BLUE, 4.5), T(160, 66, '常规性能实测 (25)', 11.5, INK2),
    R(282, 58, 22, 8, '#fde3cf', 2), diamond(312, 62, ORANGE, 4.8), T(322, 66, '声明为上界的性能项 (4)', 11.5, INK2),
    dot(476, 62, AQUA, 4.5), T(486, 66, '显存预测实测 (9)', 11.5, INK2),
    T(l, t - 10, 'A · 29 条性能预测（中位数 57.8%，去掉 4 条上界后为 53.3%）', 12, INK, 'start', 600),
]

mem_top = t + perf_h + gap_h
for v in (0, 50, 100, 150):
    stroke = '#8c8c8c' if v == 100 else ('#bdbdbd' if v == 0 else GRID)
    g += [
        L(X(v), t - 4, X(v), t + perf_h + 4, stroke),
        L(X(v), mem_top - 4, X(v), mem_top + mem_h + 4, stroke),
        T(X(v), H - 14, f'{v}%', 11.5, INK2, 'middle'),
    ]
g += [
    L(X(57.8), t - 4, X(57.8), t + perf_h + 4, BLUE, 1.3, '4,3'),
    T(X(57.8) + 4, t + 10, '中位数 58%', 11, BLUE, 'start', 600),
]

for i, e in enumerate(perf_rec):
    y = t + RH * i + RH / 2
    mid = (e['pred_lo'] + e['pred_hi']) / 2
    g.append(T(l - 12, y + 4, e['short'], 11.8, INK, 'end'))
    if e.get('stated_as_upper_bound'):
        g += [
            R(X(0), y - 3.5, X(100) - X(0), 7, '#fde3cf', 2),
            L(X(100), y - 6, X(100), y + 6, ORANGE, 2),
            diamond(X(100 * e['ratio']), y, ORANGE, 4.8),
            T(W - r + 10, y + 4, f"{100*e['ratio']:.0f}% (上界)", 11.2, ORANGE, 'start', 600),
        ]
    else:
        a, c = X(100 * e['pred_lo'] / mid), X(100 * e['pred_hi'] / mid)
        if c - a < 4:
            a, c = (a + c) / 2 - 2, (a + c) / 2 + 2
        g += [
            R(a, y - 4, c - a, 8, '#cfcfcf', 4),
            dot(X(100 * e['ratio']), y, BLUE, 4.3),
            T(W - r + 10, y + 4, f"{100*e['ratio']:.0f}%", 11.5, INK, 'start', 600),
        ]

g.append(T(l, mem_top - 12, 'B · 9 条显存预测（5 条误差 ≤ 3%；唯一离群点为漏算稀疏 reader 工作区）', 12, INK, 'start', 600))
for i, e in enumerate(mem_rec):
    y = mem_top + RH * i + RH / 2
    mid = (e['pred_lo'] + e['pred_hi']) / 2
    lbl = mem_labels.get(e['id'], e['id'])
    g.append(T(l - 12, y + 4, lbl, 11.8, INK, 'end'))
    pct = 100 * e['ratio']
    if e.get('stated_as_upper_bound'):
        g += [R(X(0), y - 3.5, X(100) - X(0), 7, '#fde3cf', 2), L(X(100), y - 6, X(100), y + 6, ORANGE, 2)]
    else:
        a, c = X(100 * e['pred_lo'] / mid), X(100 * e['pred_hi'] / mid)
        if c - a < 4:
            a, c = (a + c) / 2 - 2, (a + c) / 2 + 2
        g.append(R(a, y - 4, c - a, 8, '#cfcfcf', 4))
    if pct <= hi:
        col = ORANGE if e.get('stated_as_upper_bound') else AQUA
        g += [
            diamond(X(pct), y, ORANGE, 4.8) if e.get('stated_as_upper_bound') else dot(X(pct), y, col, 4.3),
            T(W - r + 10, y + 4, f'{pct:.0f}%' + (' (上界)' if e.get('stated_as_upper_bound') else ''), 11.5, col if e.get('stated_as_upper_bound') else INK, 'start', 600),
        ]
    else:
        x_end = X(hi)
        g += [
            L(X(100), y, x_end - 4, y, ORANGE, 1.8, '3,2'),
            f'<polygon points="{x_end:.1f},{y:.1f} {x_end-8:.1f},{y-4.5:.1f} {x_end-8:.1f},{y+4.5:.1f}" fill="{ORANGE}"/>',
            T(W - r + 10, y + 4, '492% →', 11.5, ORANGE, 'start', 600),
        ]
save('fig3_prediction.svg', W, H, '事前预测与实测（性能 29 条与显存 9 条）', '性能预测中位数 58%，区分常规预测与上界预测；显存预测集中在 100%', g)

# ---------------------------------------------------------------------------
# Figure 4: Dual-pool 24,564 MiB VRAM & 62.46 GiB No-Swap Host budget
# ---------------------------------------------------------------------------
W, H, l, r = 860, 372, 184, 54
g = [
    T(16, 26, '单机双池容量账本：24,564 MiB 显存演进与 62.46 GiB 主机内存耦合边界', 16, weight=600),
    T(16, 46, 'PCIe Gen3 x16（8.1 GB/s）决定每 token 权重必须常驻显存；无交换分区主机上锁页池与只读表共享同一物理内存 〔S001 S002 S026〕', 12, INK2),
    T(16, 76, 'A · 显存（VRAM，上限 24,564 MiB）三阶段配平 〔Q005 Q014 Q075 Q130 S023–S025〕', 12.5, INK, 'start', 600),
]
XV = lambda mib: l + mib / 24564.0 * (W - l - r)
for mib in (0, 5000, 10000, 15000, 20000, 24564):
    stroke = ORANGE if mib == 24564 else ('#bdbdbd' if mib == 0 else GRID)
    dash = '4,3' if mib == 24564 else ''
    g += [
        L(XV(mib), 86, XV(mib), 222, stroke, 1.3 if mib == 24564 else 1, dash),
        T(XV(mib), 236, '24,564 上限' if mib == 24564 else f'{mib:,}', 11, ORANGE if mib == 24564 else INK2, 'middle', 600 if mib == 24564 else 400),
    ]

vram_bars = [
    ('参照态 R0 (v3.0.196)', '无草稿短预填即触顶', [
        (22671, SLATE, '主干权重 22.14 GiB (22,671 MiB)'),
        (1223, YELLOW, ''),
        (670, '#edf2f7', ''),
    ]),
    ('首次上线 H-S (v3.0.415)', '余 4,610 MiB（后划 3,400 停放）', [
        (16434, BLUE, 'IQ3_S 专家 + Q8 稠密/草稿 16,434'),
        (2494, AQUA, '状态 2,494'),
        (1026, YELLOW, ''),
        (4610, '#e6f7f2', '余 4,610'),
    ]),
    ('终态统一池 (v3.0.495+)', '多会话 2 MiB 块池，零拷贝切换', [
        (17669, BLUE, '6 位稠密/草稿 + 专家 + 工作区 ~17,669'),
        (232, PURPLE, ''),
        (5120, AQUA, '统一 KV 池 5,120'),
        (1543, '#e6f7f2', '1,543'),
    ]),
]
for idx, (title, sub, segs) in enumerate(vram_bars):
    y = 94 + idx * 42
    g += [T(l - 10, y + 13, title, 12, INK, 'end', 600), T(l - 10, y + 27, sub, 10.5, INK2, 'end')]
    cur = 0
    for val, col, txt in segs:
        x0, x1 = XV(cur), XV(cur + val)
        g.append(R(x0, y + 2, max(1.0, x1 - x0 - 1.2), 26, col, 2, '#cccccc' if col.startswith('#e') else '', 0.8))
        if txt:
            tc = INK if col.startswith('#e') or col == YELLOW else SURF
            g.append(T((x0 + x1) / 2, y + 19, txt, 10.8, tc, 'middle', 600 if tc == SURF else 500))
        cur += val

g.append(T(16, 266, 'B · 主机物理内存（62.46 GiB，无 swap）稳态驻留与锁页挤压边界 〔Q004 Q105 S026〕', 12.5, INK, 'start', 600))
XH = lambda gib: l + gib / 62.46 * (W - l - r)
for gib in (0, 20, 40, 62.46):
    stroke = ORANGE if gib > 60 else ('#bdbdbd' if gib == 0 else GRID)
    g += [
        L(XH(gib), 276, XH(gib), 320, stroke, 1.3 if gib > 60 else 1, '4,3' if gib > 60 else ''),
        T(XH(gib), 334, '62.46 GiB 上限' if gib > 60 else f'{gib:.0f} GiB', 11, ORANGE if gib > 60 else INK2, 'middle', 600 if gib > 60 else 400),
    ]
host_segs = [
    (20.02, BLUE, 'PLE + 词嵌入页缓存 20.0 GiB'),
    (18.0, SLATE, '模型分片页缓存 15–22 GiB'),
    (14.5, AQUA, '检查点 + L2 锁页池'),
    (9.94, '#edf2f7', 'OS 余量'),
]
y = 284
g += [T(l - 10, y + 13, '主机内存分区', 12, INK, 'end', 600), T(l - 10, y + 27, '锁页与文件页缓存互斥', 10.5, INK2, 'end')]
cur = 0.0
for val, col, txt in host_segs:
    x0, x1 = XH(cur), XH(cur + val)
    g.append(R(x0, y + 2, max(1.0, x1 - x0 - 1.5), 26, col, 2, '#cccccc' if col.startswith('#e') else '', 0.8))
    tc = INK if col.startswith('#e') else SURF
    g.append(T((x0 + x1) / 2, y + 19, txt, 10.8, tc, 'middle', 600 if tc == SURF else 500))
    cur += val
g.append(T(16, 356, '注：黄色块为 tmax 工作区（H-S 为 1,026 MiB），紫色窄块为 4 会话 CUDA 图（232 MiB）。HP-P 事故：锁页涨 18.4 GB 回收 15.7 GB 页缓存，读表 71→706 ms 〔S026〕。', 10.8, ORANGE, 'start', 600))
save('fig4_memory_budget.svg', W, H, '24,564 MiB 显存三阶段预算与 62.46 GiB 主机内存布局', 'R0 23,894 MiB 到首次上线 19,954 MiB 再到统一 KV 池 5,120 MiB，以及主机 62.46 GiB 无交换分区页缓存边界', g)

# ---------------------------------------------------------------------------
# Figure 5: 200K Coding Agent first-token / recovery latency across 3 orders of magnitude
# ---------------------------------------------------------------------------
lat_rows = [
    ('200K 冷请求全量预填（首次上线 HTTP）', 16240, SLATE, '无前缀可复用 〔Q076〕'),
    ('子代理再次进入（无主机停放，冷算对照）', 1595, SLATE, '显存停放区被挤出后重算 〔Q105〕'),
    ('200K 深处改写：8,192 网格检查点回退', 1138, BLUE, '无检查点时 19,149 ms (−94.1%) 〔Q058〕'),
    ('子代理再次进入：L2 主机内存停放恢复', 135, BLUE, '惰性降级 + 锁页拷回 p50 〔Q105〕'),
    ('200K 改写提问：末尾前 256 锚点 + 切分', 108, AQUA, '未切分 launch 时为 292 ms 〔Q066 Q067〕'),
    ('200K 增长型会话改写末段：末尾检查点', 89, AQUA, '仅网格检查点时为 663 ms 〔Q060〕'),
    ('被子代理打断的 196K 主会话：L1 显存恢复', 78, AQUA, '73–83 ms 中点（原冷算 16.3 s）〔Q077〕'),
    ('新会话命中公共前缀前锚点（工具定义后）', 78, AQUA, '原锚点 277 ms，未命中 111→8 〔Q141〕'),
    ('200K 追加工具结果或追问：分词缓存命中', 53, '#009e73', '未缓存分词时 379 ms (−86%) 〔Q059〕'),
]
W, H, l, r, t = 860, 356, 276, 286, 74
lmin, lmax = math.log10(30.0), math.log10(22000.0)
XL = lambda ms: l + (math.log10(ms) - lmin) / (lmax - lmin) * (W - l - r)
g = [
    T(16, 26, '200K 编码代理会话的首个有效输出延迟：从 16.2 秒到 53 毫秒（对数坐标）', 16, weight=600),
    T(16, 46, '毫秒（对数刻度）；针对 GDN 线性递推状态不可原地截断回退的分层检查点与会话停放体系 〔Q058–Q060 Q066 Q067 Q076 Q077 Q105 Q141〕', 11.8, INK2),
]
for tick in (50, 200, 1000, 5000, 20000):
    g += [
        L(XL(tick), t - 6, XL(tick), H - 30, '#bdbdbd' if tick == 1000 else GRID),
        T(XL(tick), H - 12, f'{tick:,} ms' if tick >= 1000 else f'{tick} ms', 11, INK2, 'middle'),
    ]
for i, (name, ms, col, note) in enumerate(lat_rows):
    y = t + i * 28
    g += [
        T(l - 10, y + 15, name, 12, INK, 'end'),
        hbar(l, XL(ms), y + 2, 18, col),
        T(XL(ms) + 7, y + 15, f'{ms:,} ms', 11.8, INK, 'start', 600),
        T(W - r + 62, y + 15, note, 11, INK2, 'start'),
    ]
save('fig5_agent_latency.svg', W, H, '200K 编码代理首个有效输出与恢复延迟阶梯（对数刻度）', '冷请求 16,240 ms，8K 网格 1,138 ms，L2 恢复 135 ms，末尾改写 89-108 ms，L1/公共前缀 78 ms，追加工具 53 ms', g)

# ---------------------------------------------------------------------------
# Figure 6: Qwen4 decode scaling (verify row width cliff & throughput comparison)
# ---------------------------------------------------------------------------
W, H = 860, 350
g = [
    T(16, 26, 'Qwen4 解码物理边界：校验行数扩展跳变（左）与各口径吞吐对照（右）', 16, weight=600),
    T(16, 46, '左：200K 单次校验随行数 T 的耗时演进与 >8 行悬崖 〔Q015 Q078 Q095 Q129〕；右：不同上下文与引擎吞吐 〔Q109 Q110 Q112 Q114〕', 11.8, INK2),
]
ll, lr, lt, lb = 52, 392, 86, 296
XW = lambda idx: ll + 20 + idx * (lr - ll - 40) / 4.0
YW = lambda ms: lt + (25.0 - ms) / 25.0 * (lb - lt)
g.append(T(ll - 6, 72, 'A · 200K 单次校验耗时 vs 总行数 T（ms）', 12.5, INK, 'start', 600))
for ms in (0, 5, 10, 15, 20, 25):
    g += [L(ll, YW(ms), lr, YW(ms), '#bdbdbd' if ms == 0 else GRID), T(ll - 8, YW(ms) + 4, str(ms), 11, INK2, 'end')]
x_cats = ['T=1', 'T=4', 'T=8 (单路)', 'T=8 (4路)', 'T=9–16']
for idx, lbl in enumerate(x_cats):
    g.append(T(XW(idx), lb + 18, lbl, 11, ORANGE if idx == 4 else INK2, 'middle', 600 if idx == 4 else 400))

l_pts = [(0, 6.12), (1, 9.62), (2, 13.57)]
g.append('<polyline fill="none" stroke="%s" stroke-width="1.8" stroke-dasharray="4,3" points="%s"/>' % (
    SLATE, ' '.join(f'{XW(i):.1f},{YW(v):.1f}' for i, v in l_pts)))
for i, v in l_pts:
    g += [dot(XW(i), YW(v), SLATE, 4.0), T(XW(i), YW(v) - 9, f'{v:.2f}', 11, SLATE, 'middle')]
g.append(T(XW(1) - 6, YW(9.62) - 23, 'L 阶段起点 (+1.06 ms/行)', 10.8, SLATE, 'middle'))

opt_pts = [(0, 4.85), (2, 8.10), (3, 8.52)]
g.append('<polyline fill="none" stroke="%s" stroke-width="2.3" points="%s"/>' % (
    BLUE, ' '.join(f'{XW(i):.1f},{YW(v):.1f}' for i, v in opt_pts)))
g.append(L(XW(3), YW(8.52), XW(4), YW(22.75), ORANGE, 2.0, '4,3'))
for i, v in opt_pts:
    g += [dot(XW(i), YW(v), BLUE, 4.5), T(XW(i), YW(v) + 16, f'{v:.2f}', 11.2, BLUE, 'middle', 600)]
g += [
    dot(XW(4), YW(22.75), ORANGE, 5.2),
    T(XW(4), YW(22.75) - 10, '22.3–23.2 ms', 11.2, ORANGE, 'end', 600),
    T(XW(3) + 6, YW(16.8), '>8 行跳升近 3×', 10.5, ORANGE, 'end', 600),
    T(XW(3) + 6, YW(14.5), '合批封顶 8 行', 10.5, ORANGE, 'end'),
    T((XW(2) + XW(3)) / 2, YW(8.10) + 31, '4 会话合批仅贵 5.2%', 10.8, BLUE, 'middle'),
]

rl, rr, rt = 564, 732, 86
XT = lambda tps: rl + tps / 320.0 * (rr - rl)
g.append(T(424, 72, 'B · 单卡解码吞吐对照（tok/s，不同口径不混乘）', 12.5, INK, 'start', 600))
for tps in (0, 100, 200, 300):
    g += [L(XT(tps), rt - 4, XT(tps), lb, '#bdbdbd' if tps == 0 else GRID), T(XT(tps), lb + 18, str(tps), 11, INK2, 'middle')]
tp_rows = [
    ('200K 普通解码（本引擎）', 206, SLATE, '206 (带宽 67%)'),
    ('8K 普通解码（本引擎）', 231, BLUE, '228–233 (69%)'),
    ('8K 普通解码（同卡 NInfer）', 264.2, ORANGE, '264.2 (少 12% HC)'),
    ('200K 带草稿 HTTP 文档', 274, AQUA, '274'),
    ('32K 带草稿 HTTP 文档', 297, AQUA, '297'),
    ('真实代理日志（两段时期）', 300.5, '#009e73', '290 / 311'),
]
for idx, (lbl, val, col, txt) in enumerate(tp_rows):
    y = rt + 6 + idx * 34
    g += [
        T(rl - 8, y + 15, lbl, 11.5, INK, 'end'),
        hbar(rl, XT(val), y + 2, 18, col),
        T(XT(val) + 6, y + 15, txt, 11.2, ORANGE if col == ORANGE else INK, 'start', 600),
    ]
g.append(T(16, 338, '注：早期 R0 无共享读时 T=8 校验高达 29.7 ms 〔Q015〕；12-18 后上线的 V1、S4-a 与微调草稿未重跑完整文档面板。', 11, INK2))
save('fig6_decode_scaling.svg', W, H, 'Qwen4 校验宽度扩展与单卡解码吞吐对照', '200K 单次校验在 8 行内平缓（单路 8.10 ms，4 路合批 8.52 ms），超 8 行跳至 22.3-23.2 ms；吞吐对比含普通解码、NInfer 与带草稿', g)

# ---------------------------------------------------------------------------
# Figure 7: C32 per-family accuracy & 144-gate SVD spectrum / subspace overlap
# ---------------------------------------------------------------------------
W, H = 860, 358
g = [
    T(16, 26, 'C32 循环控制器增量：分题型得失（左）与 144 门矩阵奇异谱几何（右）', 16, weight=600),
    T(16, 46, '左：盲测 64 题分族答对数 / 16 〔I119〕；右：精确 float64 SVD 累计能量与同模板监督方向分离 〔S028 S029〕', 11.8, INK2),
]
fl, fr, ft, fb = 48, 404, 96, 294
YF = lambda cnt: ft + (16.0 - cnt) / 16.0 * (fb - ft)
g.append(T(fl - 8, 72, 'A · 盲测分族答对题数（每族 16 题，批量 16）', 12.5, INK, 'start', 600))
for cnt in (0, 4, 8, 12, 16):
    g += [L(fl, YF(cnt), fr, YF(cnt), '#bdbdbd' if cnt == 0 else GRID), T(fl - 8, YF(cnt) + 4, str(cnt), 11, INK2, 'end')]
leg_arms = [(SLATE, '未训练两遍', 0), (ORANGE, '两遍硬标签', 82), (BLUE, 'C32 软标签均值', 166), (AQUA, '三遍原模型', 278)]
for col, nm, dx in leg_arms:
    lx = fl + dx
    g += [R(lx, 79, 10, 8, col, 1.5), T(lx + 13, 87, nm, 10.5, INK2)]

fams = [
    ('结构化 JSON', [7.0, 8.0, (12 + 13 + 12) / 3.0, 15.0]),
    ('多跳推理', [6.0, 11.0, (9 + 7 + 6) / 3.0, 8.0]),
    ('状态跟踪', [4.0, 4.0, (5 + 6 + 5) / 3.0, 6.0]),
    ('直接算术', [1.0, 0.0, (0 + 0 + 1) / 3.0, 0.0]),
]
gw = (fr - fl) / len(fams)
bw = 14.5
for fi, (fname, vals) in enumerate(fams):
    cx = fl + gw * (fi + 0.5)
    g.append(T(cx, fb + 18, fname, 11.3, INK, 'middle'))
    for ai, (val, (col, _, _)) in enumerate(zip(vals, leg_arms)):
        bx = cx - 2 * bw - 3 + ai * (bw + 2)
        g.append(vbar(bx, YF(val), fb, bw, col))
        lbl = f'{val:.1f}' if ai == 2 and abs(val - round(val)) > 0.05 else f'{int(round(val))}'
        g.append(T(bx + bw / 2, YF(val) - 4, lbl, 9.8, col if ai in (1, 2) else INK2, 'middle', 600 if ai in (1, 2) else 400))
g.append(T(fl - 8, 338, '增益集中在 JSON (7→12.3)；多跳上两遍硬标签 (11) 反超三遍教师 (7.3)', 10.8, INK2))

sl, sr, st, sb = 468, 826, 94, 192
ranks = [1, 2, 4, 8, 16, 32, 64]
s4090_e = [39.83, 50.31, 61.98, 73.53, 84.03, 93.22, 100.0]
ens_e = [43.11, 54.20, 66.06, 77.23, 86.94, 94.80, 100.0]
XR = lambda idx: sl + 16 + idx * (sr - sl - 32) / (len(ranks) - 1)
YE = lambda pct: st + (104.0 - pct) / 72.0 * (sb - st)
g.append(T(432, 72, 'B · 144 门矩阵奇异谱能量与监督方向分离', 12.5, INK, 'start', 600))
for pct in (40, 60, 80, 100):
    g += [L(sl, YE(pct), sr, YE(pct), '#bdbdbd' if pct == 40 else GRID), T(sl - 6, YE(pct) + 4, f'{pct}%', 10.5, INK2, 'end')]
g.append('<polyline fill="none" stroke="%s" stroke-width="1.7" stroke-dasharray="4,3" points="%s"/>' % (
    SLATE, ' '.join(f'{XR(i):.1f},{YE(v):.1f}' for i, v in enumerate(s4090_e))))
g.append('<polyline fill="none" stroke="%s" stroke-width="2.2" points="%s"/>' % (
    BLUE, ' '.join(f'{XR(i):.1f},{YE(v):.1f}' for i, v in enumerate(ens_e))))
for i, (rk, v) in enumerate(zip(ranks, ens_e)):
    g += [dot(XR(i), YE(v), BLUE, 3.8), T(XR(i), sb + 14, f'r={rk}', 10.5, INK2, 'middle')]
g += [
    T(XR(2), YE(66.06) - 8, '66.1%', 10.8, BLUE, 'middle', 600),
    T(XR(3), YE(77.23) - 8, '77.2%', 10.8, BLUE, 'middle', 600),
    T(sr - 6, sb - 10, '三种子平均稳定秩 2.55/64（delta_query 仅占 0.68%）', 10.5, BLUE, 'end', 600),
]

ol, orr, ot = 584, 756, 228
XO = lambda v: ol + v / 0.62 * (orr - ol)
g.append(T(432, 221, '与 s4090 (C32 软标签) 的参数余弦 / 前 4 左奇异子空间重叠：', 11.2, INK, 'start', 600))
ov_rows = [
    ('同 R3 硬标签 (c32_hard)', 0.5834, 0.4496, BLUE),
    ('跨种子均值 (s4091/4092)', (0.5461 + 0.5218) / 2, (0.4086 + 0.3952) / 2, AQUA),
    ('同模板 R2 硬标签 (c22_hard)', 0.3138, 0.2456, ORANGE),
]
g.append(L(ol, ot, ol, ot + 92, '#bdbdbd'))
for idx, (nm, gcos, uov, col) in enumerate(ov_rows):
    y = ot + 4 + idx * 30
    g += [
        T(ol - 8, y + 14, nm, 10.8, INK, 'end'),
        hbar(ol, XO(gcos), y, 10, col),
        hbar(ol, XO(uov), y + 12, 10, '#9bbcf0' if col == BLUE else ('#8ce0cd' if col == AQUA else '#f9be9f')),
        T(XO(gcos) + 6, y + 10, f'cos {gcos:.3f}', 10.2, col, 'start', 600),
        T(XO(uov) + 6, y + 22, f'U4 {uov:.3f}', 10.0, INK2, 'start'),
    ]
g.append(T(432, 338, '门输出维 2,304 随机前 4 子空间重叠仅 0.00174；R3 与 R2 监督方向明显分离', 10.8, INK2))
save('fig7_c32_spectrum.svg', W, H, 'C32 盲测分族准确率与 144 门矩阵奇异谱分析', '左：盲测 64 题分族答对数；右：144 门矩阵稳定秩 2.55/64 及 R3 与 R2 监督子空间分离', g)

# ---------------------------------------------------------------------------
# Figure 8: 55 Negative Results & 35 Corrections/Incidents Taxonomy (from JSONL)
# ---------------------------------------------------------------------------
n_buckets = collections.Counter()
n_map = {
    '投机·草稿来源': '投机草稿来源、长度与缓存',
    '投机·草稿长度': '投机草稿来源、长度与缓存',
    '投机·草稿成本': '投机草稿来源、长度与缓存',
    '草稿微调': '投机草稿来源、长度与缓存',
    'prefill 精度': '预填精度、分块与投影',
    'prefill 分块': '预填精度、分块与投影',
    'prefill 投影': '预填精度、分块与投影',
    '图与 launch 边界': 'CUDA 图、融合与主机同步',
    '同步与主机开销': 'CUDA 图、融合与主机同步',
    '小 kernel 融合': 'CUDA 图、融合与主机同步',
    '长上下文注意力': '长上下文注意力与历史跳读',
    '稀疏注意力': '长上下文注意力与历史跳读',
    '稀疏历史': '长上下文注意力与历史跳读',
    '改循环结构': '循环降遍截断与循环 adapter',
    '循环 adapter': '循环降遍截断与循环 adapter',
    '多行 kernel': '多行内核与注意力访存重排',
    '注意力投影': '多行内核与注意力访存重排',
    '专家量化格式': '专家量化格式、剪枝与线程',
    '专家剪枝': '专家量化格式、剪枝与线程',
    'HC 矩阵': '超连接（HC）量化与张量核',
    '稠密权重位宽': '稠密主干与输出头低位宽',
    'L2 预读': '宽校验 L2 权重预读',
}
c_buckets = collections.Counter()
for e in hm_records:
    if e['id'].startswith('N'):
        sub = e['topic'].split('·', 2)[-1]
        if '投机·' in e['topic']:
            sub = '投机·' + e['topic'].split('投机·', 1)[1]
        n_buckets[n_map[sub]] += 1
    elif e['id'].startswith('C'):
        c_buckets[e['topic'].split('·', 1)[1]] += 1

assert sum(n_buckets.values()) == 55
assert sum(c_buckets.values()) == 35

W, H = 860, 362
g = [
    T(16, 26, '55 条关闭尝试（左）与 35 条更正及事故（右）的归因分布', 16, weight=600),
    T(16, 46, '由 history_method.jsonl 自动汇总：左为 N001–N055 技术方向分布；右为 C001–C035 错误根因（测错占 40%，门与统计自身缺陷占 10/35）', 11.6, INK2),
    T(16, 74, 'A · 55 条负结果与未立项关闭（N001–N055）', 12.5, INK, 'start', 600),
    T(432, 74, 'B · 35 条更正、撤回与运行事故（C001–C035）', 12.5, INK, 'start', 600),
]
nl, nr, nt = 204, 386, 88
XN = lambda c: nl + c / 11.0 * (nr - nl)
for idx, (cat, cnt) in enumerate(sorted(n_buckets.items(), key=lambda kv: (-kv[1], kv[0]))):
    y = nt + idx * 25
    g += [
        T(nl - 8, y + 14, cat, 11.5, INK, 'end'),
        hbar(nl, XN(cnt), y + 2, 16, SLATE if cnt < 5 else BLUE),
        T(XN(cnt) + 6, y + 14, str(cnt), 11.5, INK, 'start', 600),
    ]

c_labels = {
    '计时口径': ('计时口径偏差（测错对象）', ORANGE),
    '负载或泄漏': ('负载失真或留出集泄漏（测错对象）', ORANGE),
    '部署脚本': ('部署与队列保护脚本错误', SLATE),
    '门限设计': ('门限事后定义或统计量不等价（门缺陷）', PURPLE),
    '统计': ('统计工具漏判或接受伪造回执（门缺陷）', PURPLE),
    '引用未核实': ('引用外部数字未自测核实', SLATE),
    '实现缺陷': ('非确定性原子加或全零自测输入', PURPLE),
    '判早': ('漏跑门控过早宣布 PASS', SLATE),
}
cl, cr = 656, 816
XC = lambda c: cl + c / 8.0 * (cr - cl)
for idx, (raw_k, cnt) in enumerate(sorted(c_buckets.items(), key=lambda kv: -kv[1])):
    lbl, col = c_labels.get(raw_k, (raw_k, SLATE))
    y = nt + idx * 28
    g += [
        T(cl - 8, y + 15, lbl, 11.3, INK, 'end'),
        hbar(cl, XC(cnt), y + 2, 17, col),
        T(XC(cnt) + 6, y + 15, str(cnt), 11.5, col if col != SLATE else INK, 'start', 600),
    ]
g += [
    R(432, 322, 12, 10, ORANGE, 2), T(450, 331, '橙色：14 条（40%）属于计时或负载失真', 11, INK2),
    R(432, 339, 12, 10, PURPLE, 2), T(450, 348, '紫色：门限、统计工具或自测本身的失效', 11, INK2),
]
save('fig8_failures_taxonomy.svg', W, H, '55 条负结果与 35 条更正事故的分类统计', '55 条负结果集中在草稿、预填、图边界与注意力；35 条更正中 14 条为计时或负载错误，10 条为验证工具自身缺陷', g)

print(sorted(os.listdir(out)))
