#!/usr/bin/env python3
"""Q1 statistics and verdict (v3.0.450; rules fixed before the run, docs/07_tasks.md v3.0.450).

usage: q1_stats.py <q1 run dir>
Reads items_<setting>.jsonl and <setting>_<arm>_r<rep>.jsonl (evalset_run.py output) for settings nothink and low.
Per item, an arm's accuracy is the mean over its reps (S: 3, T2 / T3: 2). Controls: S; V3 = S's plurality answer over its three
reps (unparseable replies do not vote; ties go to the earlier rep); E = P at the next effort (nothink items at low, low items at
xhigh), rep 0. Families: F1 = F1.perm + F1.reg, F2, F3; NEG is the negative control (T - S reported, not judged).
Costs per (setting, family), averaged over items:
  compute view: output tokens; T_k costs k x its tokens (a loop pass priced as a stock token: the optimistic engineering case);
                V3 costs the sum of S's three replies;
  wall view:    measured seconds for T_k and E; S and V3 priced at the deployed rate (tokens / E's tokens per second in that
                setting).
For each (setting, family, T_k) and view: the eligible controls cost no more than T_k; the best is the one with the highest
accuracy (S when none is eligible). D = acc(T_k) - acc(best), paired by item; percentile CI from 10,000 item-cluster bootstrap
resamples (seed 12345) at the Bonferroni level 1 - 0.05 / 12 (2 settings x 3 families x 2 loop arms).
Verdict (compute view): SIGNAL if D >= 0.03 and the CI's lower end > 0; PROMISING if D >= 0.03 otherwise; else NONE.
Overall: SIGNAL if any SIGNAL (go to Q2); else EXTEND if any PROMISING (Q1b: those cells at seeds 100025-100124, same arms);
else NO_SIGNAL (the adapter line stops, plan section 5). The wall view is reported beside it.
--futility (after phase 1: direct and nothink only): CONTINUE if, in nothink, some (family, T_k) is SIGNAL or PROMISING by the
rule above (D against the best eligible control, compute view, >= 0.03), or, in direct, some task among F1.perm, F1.reg, F3, F2c.chain has a T2 or T3 - S 95% CI whose lower end is above 0;
else STOP (phase 2, the low setting, is skipped and Q1 is NO_SIGNAL by futility).
Direct setting (diagnostic only, not part of the verdict): accuracy per task and depth for S, T2, T3; T - S per task with a
95% item-bootstrap CI; and the composition contrast (T - S on F2c.chain) - (T - S on F2c.indep), paired by (seed, depth), which
share one table: a loop that composes hops in its passes raises chain more than indep.
"""
import collections, json, os, random, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import evalset  # noqa: E402

FAM = {"F1.perm": "F1", "F1.reg": "F1", "F2": "F2", "F3": "F3", "NEG": "NEG"}
LEVEL = 1 - 0.05 / 12


def load(path):
    if not os.path.exists(path):
        return {}
    return {r["id"]: r for r in map(json.loads, open(path, encoding="utf-8"))}


def vote(item, recs):
    at = item["meta"]["atype"]
    tally, first = collections.Counter(), {}
    for i, r in enumerate(recs):
        v = evalset.extract_answer(r["tail"]) if r else None
        if v is None:
            continue
        try:
            k = json.dumps(evalset.parse_value(v, at))
        except ValueError:
            continue
        tally[k] += 1
        first.setdefault(k, i)
    if not tally:
        return 0.0
    best = max(tally, key=lambda k: (tally[k], -first[k]))
    return 1.0 if json.loads(best) == json.loads(json.dumps(evalset.norm_ref(item["answer"], at))) else 0.0


def boot(diffs, b=10000, seed=12345):
    r = random.Random(seed)
    n = len(diffs)
    ms = sorted(sum(diffs[r.randrange(n)] for _ in range(n)) / n for _ in range(b))
    lo = ms[int((1 - LEVEL) / 2 * b)]
    hi = ms[min(b - 1, int((1 + LEVEL) / 2 * b))]
    return lo, hi


def boot95(diffs, b=10000, seed=12345):
    r = random.Random(seed)
    n = len(diffs)
    ms = sorted(sum(diffs[r.randrange(n)] for _ in range(n)) / n for _ in range(b))
    return ms[int(0.025 * b)], ms[int(0.975 * b)]


def direct(q):
    p = os.path.join(q, "items_direct.jsonl")
    if not os.path.exists(p):
        return ["== direct: no items"]
    items = [json.loads(l) for l in open(p, encoding="utf-8")]
    runs = {a: load(os.path.join(q, "direct_%s_r0.jsonl" % a)) for a in ("S", "T2", "T3")}
    out = ["== direct (answer only, greedy; diagnostic)"]
    cell, task_rows = collections.defaultdict(list), collections.defaultdict(list)
    for it in items:
        rs = {a: runs[a].get(it["id"]) for a in runs}
        if any(v is None for v in rs.values()):
            continue
        g = {a: float(rs[a]["grade"] == "pass") for a in rs}
        cell[(it["meta"]["task"], it["depth"])].append(g)
        task_rows[it["meta"]["task"]].append((it["seed"], it["depth"], g))
    for (t, d), v in sorted(cell.items()):
        out.append("%-10s d=%-2d n=%2d S %.2f T2 %.2f T3 %.2f" % (t, d, len(v), *(sum(x[a] for x in v) / len(v) for a in ("S", "T2", "T3"))))
    for t, rows in sorted(task_rows.items()):
        for a in ("T2", "T3"):
            dd = [g[a] - g["S"] for _, _, g in rows]
            lo, hi = boot95(dd)
            out.append("%-10s %s - S %+.3f [%+.3f, %+.3f] n=%d" % (t, a, sum(dd) / len(dd), lo, hi, len(dd)))
    ch = {(s, d): g for s, d, g in task_rows.get("F2c.chain", [])}
    ind = {(s, d): g for s, d, g in task_rows.get("F2c.indep", [])}
    keys = sorted(set(ch) & set(ind))
    for a in ("T2", "T3"):
        if keys:
            dd = [(ch[k][a] - ch[k]["S"]) - (ind[k][a] - ind[k]["S"]) for k in keys]
            lo, hi = boot95(dd)
            out.append("composition contrast %s: %+.3f [%+.3f, %+.3f] n=%d" % (a, sum(dd) / len(dd), lo, hi, len(dd)))
    return out


def setting_block(q, s):
    out, verdicts = [], []
    if True:
        items = [json.loads(l) for l in open(os.path.join(q, "items_%s.jsonl" % s), encoding="utf-8")]
        runs = {}
        for a, reps in (("S", 3), ("T2", 2), ("T3", 2), ("Pesc", 1)):
            runs[a] = [load(os.path.join(q, "%s_%s_r%d.jsonl" % (s, a, r))) for r in range(reps)]
        rate_num = sum((r.get("completion_tokens") or 0) for r in runs["Pesc"][0].values())
        rate_den = sum(r["secs"] for r in runs["Pesc"][0].values())
        rate = rate_num / rate_den if rate_den else None
        out.append("== %s (deployed rate %s tok/s)" % (s, "%.1f" % rate if rate else "n/a"))
        per = collections.defaultdict(list)  # family -> rows
        for it in items:
            i = it["id"]
            row = {}
            ok = True
            for a in ("S", "T2", "T3"):
                rs = [rr.get(i) for rr in runs[a]]
                if any(x is None for x in rs):
                    ok = False
                    break
                row[a] = sum(x["grade"] == "pass" for x in rs) / len(rs)
                row[a + "_tok"] = sum((x["completion_tokens"] or 0) for x in rs) / len(rs)
                row[a + "_sec"] = sum(x["secs"] for x in rs) / len(rs)
                row[a + "_len"] = sum(x["finish"] == "length" for x in rs)
                if a == "S":
                    row["V3"] = vote(it, rs)
                    row["V3_tok"] = sum((x["completion_tokens"] or 0) for x in rs)
            if not ok:
                continue
            e = runs["Pesc"][0].get(i)
            row["E"] = (e["grade"] == "pass") if e else None
            row["E_tok"] = (e["completion_tokens"] or 0) if e else None
            row["E_sec"] = e["secs"] if e else None
            per[FAM[it["meta"]["task"]]].append(row)
        for fam in ("F1", "F2", "F3", "NEG"):
            rows = per.get(fam, [])
            if not rows:
                out.append("%s: no complete items" % fam)
                continue
            n = len(rows)
            mean = lambda k: sum(r[k] for r in rows) / n
            has_e = all(r["E"] is not None for r in rows)
            acc = {a: mean(a) for a in ("S", "T2", "T3", "V3")}
            if has_e:
                acc["E"] = mean("E")
            comp = {"S": mean("S_tok"), "V3": mean("V3_tok"), "T2": 2 * mean("T2_tok"), "T3": 3 * mean("T3_tok")}
            wall = {"T2": mean("T2_sec"), "T3": mean("T3_sec")}
            if rate:
                wall["S"], wall["V3"] = mean("S_tok") / rate, mean("V3_tok") / rate
            if has_e:
                comp["E"], wall["E"] = mean("E_tok"), mean("E_sec")
            out.append("%s n=%d acc %s" % (fam, n, " ".join("%s %.3f" % (k, v) for k, v in acc.items())))
            out.append("   compute %s" % " ".join("%s %.0f" % (k, v) for k, v in comp.items()))
            out.append("   wall s  %s" % " ".join("%s %.1f" % (k, v) for k, v in wall.items()))
            out.append("   length stops S %d T2 %d T3 %d" % (sum(r["S_len"] for r in rows), sum(r["T2_len"] for r in rows), sum(r["T3_len"] for r in rows)))
            for t in ("T2", "T3"):
                if fam == "NEG":
                    d = [r[t] - r["S"] for r in rows]
                    lo, hi = boot(d)
                    out.append("   NEG %s - S %+.3f [%+.3f, %+.3f]" % (t, sum(d) / n, lo, hi))
                    continue
                res = {}
                for view, cost in (("compute", comp), ("wall", wall)):
                    elig = [c for c in ("S", "V3", "E") if c in acc and c in cost and cost[c] <= cost[t]]
                    best = max(elig, key=lambda c: acc[c]) if elig else "S"
                    d = [r[t] - (r[best] if best != "E" else float(r["E"])) for r in rows]
                    lo, hi = boot(d)
                    res[view] = (best, sum(d) / n, lo, hi)
                    out.append("   %s %-7s best %-2s (eligible %s) D %+.3f CI [%+.3f, %+.3f]" % (t, view, best, ",".join(elig) or "-", sum(d) / n, lo, hi))
                best, dm, lo, hi = res["compute"]
                v = "SIGNAL" if dm >= 0.03 and lo > 0 else "PROMISING" if dm >= 0.03 else "NONE"
                verdicts.append((s, fam, t, v))
                out.append("   %s verdict %s" % (t, v))
    return out, verdicts


def main(q):
    out, verdicts = [], []
    for s in ("nothink", "low"):
        o, v = setting_block(q, s)
        out += o
        verdicts += v
    out += direct(q)
    out.append("cells: " + "; ".join("%s/%s/%s %s" % v for v in verdicts))
    vs = [v[3] for v in verdicts]
    overall = "SIGNAL" if "SIGNAL" in vs else "EXTEND" if "PROMISING" in vs else "NO_SIGNAL"
    complete = len(verdicts) == 12
    fut = os.path.join(q, "futility.txt")
    stopped = os.path.exists(fut) and open(fut).read().strip().endswith("STOP")
    if stopped and not complete:
        out.append("Q1 NO_SIGNAL (futility after phase 1; phase 2 skipped)")
    else:
        out.append("Q1 %s (complete %s)" % (overall if complete else "INCOMPLETE", complete))
    print("\n".join(out))


def futility(q):
    out, go = setting_block(q, "nothink")
    go = ["nothink %s/%s/%s %s" % v for v in go if v[3] in ("SIGNAL", "PROMISING")]
    d = direct(q)
    out += d
    for line in d:
        m = line.split()
        if len(m) >= 6 and m[0] in ("F1.perm", "F1.reg", "F3", "F2c.chain") and m[1] in ("T2", "T3") and m[2] == "-":
            lo = float(m[5].strip("[,"))
            if lo > 0:
                go.append("direct %s %s lo %+.3f" % (m[0], m[1], lo))
    out.append("signs: %s" % (go or "none"))
    out.append("CONTINUE" if go else "STOP")
    print("\n".join(out))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] == "--futility":
        futility(sys.argv[1])
    elif len(sys.argv) == 2:
        main(sys.argv[1])
    else:
        raise SystemExit(__doc__)
