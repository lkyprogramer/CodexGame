"""Offline audit of the frozen single-GPU Q4 panel and four LQ-R03 arms. No model calls."""
import gzip
import hashlib
import json
import random
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209"
INPUTS = {}


def source(name):
    path = ROOT / name
    INPUTS[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return path


def load(arm):
    rows = {}
    with gzip.open(source("lqr03_run/roll_" + arm + ".jsonl.gz"), "rt") as inp:
        for row in map(json.loads, inp):
            key = row["suite"], row["id"], row["rep"]
            assert key not in rows and row["arm"] == arm and not row["forced"]
            assert row["seed"] == 42 + 10000 * key[-1] + row["i"]
            assert row["effort"] == ("low" if arm == "lo" else "xhigh")
            assert type(row["ok"]) is bool and row["completion_tokens"] > 0
            rows[key] = {k: row[k] for k in ("seed", "ok", "completion_tokens", "wall_ms", "think_tokens")}
    assert len(rows) == 732
    return rows


def compare(data, suite, n):
    stock = data["stock"]
    items = sorted({i for s, i, _ in stock if s == suite})
    keys = [(suite, i, r) for i in items for r in range(3)]
    assert len(items) == n
    correct = {a: [d[k]["ok"] for k in keys] for a, d in data.items()}
    base = correct["stock"]
    idx = range(len(keys))
    result = {"n_items": n, "n_rollouts": len(keys)}
    for arm, d in data.items():
        win = correct[arm]
        deltas = [sum(win[j:j+3]) - sum(base[j:j+3]) for j in range(0, len(keys), 3)]
        rng = random.Random(4090)
        diffs = sorted(sum(rng.choices(deltas, k=n)) * 100 / (n*3) for _ in range(10000))
        wall = sum(d[k]["wall_ms"] for k in keys)
        ratio = wall / sum(stock[k]["wall_ms"] for k in keys)
        # Leave one repetition out. Only choose an arm on the basis of its other two repetitions.
        chosen = [j for j in idx if sum(int(win[i])-int(base[i]) for i in range(3*(j//3),3*(j//3)+3) if i!=j)>0]
        result[arm] = dict(ok=sum(win), wall_mean_ms=wall/len(keys), wall_ratio=ratio,
            correct_per_min=sum(win)*60000/wall,
            mean_tokens=mean(d[k]["completion_tokens"] for k in keys),
            mean_think=mean(d[k]["think_tokens"] for k in keys),
            token_ratio=sum(d[k]["completion_tokens"] for k in keys)/sum(stock[k]["completion_tokens"] for k in keys),
            accuracy_delta_pp=100*(sum(win)-sum(base))/len(keys),
            paired_item_bootstrap_pp=[diffs[249],diffs[9749]],
            only_arm=sum(win[j] and not base[j] for j in idx),
            only_stock=sum(base[j] and not win[j] for j in idx),
            arm_wins_all_three=sum(t==3 for t in deltas),
            arm_better_ge_two=sum(t>=2 for t in deltas),
            leave_one_out_n=len(chosen), leave_one_out_net=sum(win[j]-base[j] for j in chosen),
            leave_one_out_extra_ms=sum(d[keys[j]]["wall_ms"]-stock[keys[j]]["wall_ms"] for j in chosen))
    lo = correct["lo"]
    both_fail = [j for j in idx if not base[j] and not lo[j]]
    result["extra"] = dict(failed_both=len(both_fail),
        recovered_by_either_loop=sum(correct["t2"][j] or correct["t3"][j] for j in both_fail),
        stock_always_wrong=sum(not any(base[j:j+3]) for j in range(0,len(keys),3)),
        stock_any_wrong=sum(not all(base[j:j+3]) for j in range(0,len(keys),3)))
    # Perfect failure detection, no verifier overhead. Compare with a different recorded seed for a stock retry.
    for arm in data:
        for offset in (1, 2):
            retries = [(k[0], k[1], (k[2]+offset)%3) for k in keys if not stock[k]["ok"]]
            result[arm]["retry_offset_%d" % offset] = dict(
                rescues=sum(data[arm][x]["ok"] for x in retries),
                seconds=sum(data[arm][x]["wall_ms"] for x in retries)/1000)
    return result


def panel():
    out = {}
    for l in source("q416_panel/sum.txt").read_text().splitlines()[1:]:
        if not l.strip():
            continue
        p, rep, pf, plain, nr, accepted, draft, verify, commit, total, spec, speedup = l.replace("|", " ").split()
        out.setdefault(p, []).append(list(map(float,[pf,plain,nr,accepted,draft,verify,commit,total,spec])))
    result = {}
    assert len(out)==4
    for p, trials in out.items():
        assert len(trials)==2
        pf,plain,nr,a,d,v,c,t,s = map(mean,zip(*trials))
        result[p] = dict(prefill_ms=pf,plain_ms=plain,rounds=nr,accepted=a,draft_ms=d,verify_ms=v,
                         commit_ms=c,round_ms=t,spec_ms=s,verify_fraction=v/t,
                         min_acc_break_even=t/plain-1,extra_acc_for_10pct_less_decode=(1+a)/9,
                         verify_cut_for_10pct_less_decode=0.10*t/v)
    return result


def archived_pi():
    with source("pk_park/pi_requests.jsonl").open() as stream:
        rows = list(map(json.loads, stream))
    def counts(t):
        return {"n": len(t), "sampled": sum(r["mode"]=="spec-sampled" for r in t),
                **{k: sum(r[k] for r in t) for k in ("reused_tokens", "prompt_tokens", "decode_ms", "prefill_ms")}}
    return {"with_park_field": counts([r for r in rows if "park" in r]),
            "without_park_field": counts([r for r in rows if "park" not in r])}


def main():
    data = {arm: load(arm) for arm in ("stock","lo","t2","t3")}
    s = data["stock"]
    assert all(d.keys()==s.keys() and all(d[k]["seed"]==s[k]["seed"] for k in s) for d in data.values())
    suites = {k: compare(data,k,n) for k,n in [("agentic_state_planner",80),("humanevalfix_think",164)]}
    out = dict(r03=suites,panel=panel(),pi=archived_pi(),source_sha256=INPUTS)
    print(json.dumps(out,indent=2,sort_keys=True,allow_nan=False))


if __name__ == "__main__":
    main()
