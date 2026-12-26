from pathlib import Path
import json,sys,collections
folder=Path(sys.argv[1])
d={a:{x["id"]:x for x in map(json.loads,(folder/(a+"_eval.jsonl")).open())} for a in ("A1","B1","B2","A2")}
assert all(set(rows)==set(d['A1']) for rows in d.values())
c=collections.Counter()
by=collections.defaultdict(collections.Counter)
for k in d['A1']:
    pattern=''.join('1' if d[a][k]['grade']=='pass' else '0' for a in d)
    c[pattern]+=1
    x=d['A1'][k]
    by[x["family"]][pattern]+=1
print('patterns A1 B1 B2 A2 (1 = pass)')
for name,freq in sorted(c.items()):print(name,freq)
print("A both pass and B both non-pass",c["1001"],"reverse",c["0110"])
print("family, unique items, A pass, B pass, A both pass and B neither, reverse")
for name,values in sorted(by.items()):
    print(name,sum(values.values()),sum(n*(int(s[0])+int(s[3])) for s,n in values.items()),sum(n*(int(s[1])+int(s[2])) for s,n in values.items()),values['1001'],values['0110'])
