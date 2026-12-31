"""rules_qx3.txt. usage: qx3_sum.py DIR (…/qx3) — DIR/<name>.jsonl and DIR/<name>.mem"""
import glob, json, os, random, re, sys
D = sys.argv[1]; R = {}; mem = {}
for p in glob.glob(D + "/*.jsonl"):
    n = os.path.basename(p)[:-6]
    if n == "jobs": continue
    R[n] = {x["item"]: (sum(x["kl"]), len(x["kl"]), sum(x["top1"])) for x in map(json.loads, open(p))}; mem[n] = float(re.search(r"memory ([0-9.]+) GiB", open(f"{D}/{n}.mem").read()).group(1))
items = sorted(R["EG"]); assert all(sorted(v) == items for v in R.values()); rng = random.Random(3); B = [rng.choices(items, k=len(items)) for _ in range(4000)]
kl = lambda n, s: sum(R[n][i][0] for i in s) / sum(R[n][i][1] for i in s)
g0 = kl("EG", items); base = [kl("EG", s) for s in B]; bn = [kl("EN", s) for s in B] if "EN" in R else None
for n in sorted(R, key=lambda n: (len(n), n)):
    k = kl(n, items); b = [kl(n, s) for s in B]; q = sorted(x / y for x, y in zip(b, base)); line = f"{n:6s} extra {mem[n] - mem['EG']:+.3f} GiB  KL {k:.5f}  top1 {sum(v[2] for v in R[n].values()) / sum(v[1] for v in R[n].values()):.4f}  of EG {k / g0:.3f} [{q[100]:.3f}, {q[3900]:.3f}]"
    if bn and n not in ("EG", "EN"): r = sorted((y - x) / (y - z) for x, y, z in zip(b, base, bn)); line += f"  recovery {(g0 - k) / (g0 - kl('EN', items)):.3f} [{r[100]:.3f}, {r[3900]:.3f}]"
    print(line)
G = sorted(((g0 - kl(n, items)) / (mem[n] - mem["EG"]), n) for n in R if re.match(r"[NU]\d$", n)); G.reverse()
print("gain per GiB:", " ".join(f"{n}:{v:.5f}" for v, n in G))
for cap in (1.0, 2.2):
    pick, used = {}, 0.0
    for v, n in G:
        x = mem[n] - mem["EG"]
        if v > 0 and x > 0 and n[1] not in pick and used + x <= cap + 0.05: pick[n[1]] = n[0].lower(); used += x
    print(f"MIX {cap}", ",".join(["g:0-39"] + [f"{s}:{int(k) * 5}-{int(k) * 5 + 4}" for k, s in sorted(pick.items())]), f"extra {used:.3f}")
