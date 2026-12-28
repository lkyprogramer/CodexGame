"""Offline, paired 55-task intervals. Cumulative cost includes all attempts."""
from pathlib import Path
from random import Random
import json
import sys

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
rows = json.loads((root / "live-tasks.json").read_text())
keys = list(rows)
rounds = sum(k.startswith("default_A") for k in rows[keys[0]])
assert rounds in (2,4)
fields = ('n','ok','timeout','wall_s','model_s','tool_s','out_think')
print("attempts, solved, timeouts, pass%, wall/model/tool/think per solved")
def vector(task, label):
    record = rows[task]
    group = [record[label]] if label in record else [record[label+str(i)] for i in range(1,rounds+1)]
    return tuple(sum(r.get(k, 1) for r in group) for k in fields)

def stats(sample):
    n, ok, timeout, *cost = (sum(col) for col in zip(*sample))
    return n, ok, timeout, 100*ok/n, *(x/ok for x in cost)

def diff(a,b):
    return [b[3]-a[3]] + [100*(y/x-1) for x,y in zip(a[4:],b[4:])]

def rnd(data):
    return [round(v,3) for v in data]

def report(a,b):
    print(b, "minus", a, "pp, then %")
    pairs = [(vector(t,a),vector(t,b)) for t in keys]
    for tier in ('all','A','B','C','P'):
        x,y = zip(*(pair for t,pair in zip(keys,pairs) if tier=="all" or tier==rows[t]['tier']))
        u,v = stats(x),stats(y)
        print(tier,u[1],v[1],rnd(diff(u,v)))
    rng = Random(1)
    boot = []
    for _ in range(10000):
        x,y = zip(*rng.choices(pairs, k=len(keys)))
        boot.append(diff(stats(x),stats(y)))
    print("paired task intervals",*[rnd([s[250],s[9750]]) for s in map(sorted,zip(*boot))])

for label in ['v1','priorA','priorB']:
    print(label,rnd(stats([vector(t,label) for t in keys])))
for mode in ['default','paired']:
    left,right = mode+'_A', mode+'_B'
    for label in (left,right):
        print(label,rnd(stats([vector(t,label) for t in keys])))
        for rep in range(1, rounds+1):
            s=label+str(rep)
            print(s,rnd(stats([vector(t,s) for t in keys])))
        print("same-version split passes",
              [sum(vector(t,label+str(i))[1] for t in keys for i in pair) for pair in [(1,2),(3,4)][:rounds//2]])
    for a,b in [(left,right), ('v1',left), ('v1',right)]:
        report(a,b)
    down,up=0,0
    for task in keys:
        x,y=vector(task,left)[1],vector(task,right)[1]
        if abs(y-x)>=2: print(task,x,y)
        for i in range(1,rounds+1):
            d=vector(task,right+str(i))[1]-vector(task,left+str(i))[1]
            down+=int(d<0)
            up+=int(d>0)
    print("one-sided graded pairs (A only, B only)", down,up)
# Descriptive reference, not a significance test. Each simulated arm samples three
# independent attempts per task from the same version's four observed defaults.
if rounds == 2:
    sys.exit()
for label in ('default_A','default_B'):
    rng=Random(1)
    ok=[vector(t,label)[1]/4 for t in keys]
    differences=sorted(sum((rng.random()<p)-(rng.random()<p) for p in ok for _ in range(3)) for _ in range(10000))
    print(label,"within-version empirical 3-pass difference, solved counts",
          [differences[250],differences[9750]],"absolute >= 10",sum(abs(d)>=10 for d in differences),"/10000")
