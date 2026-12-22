#!/usr/bin/env python3
"""C0 timing table (aggregates only). usage: c0_table.py <c0 run dir> <c0b run dir>"""
import json, sys, collections
A, B = sys.argv[1:3]; ph = lambda f: {p["name"]: p for p in json.load(open(f))["phases"]}
T = {n: ph(f"{A}/time_{n}.json") for n in ("own", "mix1", "mix2", "long")}; X = {n: ph(f"{A}/exp_{n}.json") for n in ("own", "mix1", "mix2")}
ms = lambda p: p["steady_wall_ms"] / p["steady_reps"]
print("verify_greedy + rollback, ms; distinct routed experts per visit in brackets (separate runs with the route log)")
print("rows  12K own        12K mixed 1    12K mixed 2    150K own")
for w in (1, 2, 3, 4, 6, 8, 9, 10, 12, 14, 16):
    k = f"verify_{w}"; d = lambda n: X[n][k]["experts"]["sum"] / 40
    print(f"{w:4d}  " + "  ".join(f"{ms(T[n][k]):6.3f} [{d(n):4.1f}]" for n in X) + f"  {ms(T['long'][k]):6.3f}")
print("draft proposal ms", {n: round(t["propose"]["wall_ms"] / t["propose"]["launches"], 3) for n, t in T.items()})
D = json.loads(open(f"{B}/distinct.json").read()); F = ph(f"{B}/force.json"); g = collections.defaultdict(list)
for n, p in F.items():
    if "#" in n: g[n.split("#")[0]].append(ms(p))
print("\nforced routes: rows of b sessions x k rows each, six samples; expected distinct experts per visit over 400 draws")
for s, v in g.items(): print(f"{s}  mean {sum(v) / len(v):.3f}  min {min(v):.3f}  max {max(v):.3f}  distinct {D['distinct_per_visit'][s]}")
print("same run, the router's own experts:", {k: round(ms(F[f'verify_{k}']), 3) for k in (1, 2, 3, 4, 5, 6, 8)})
