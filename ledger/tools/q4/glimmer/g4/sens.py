"""v3.0.484: the main result under other rules. usage: sens.py <out dir>"""
import json,random,sys
o=sys.argv[1]; rd=lambda f:[json.loads(l) for l in open(o+'/'+f)]; k=lambda r:(r['arm'],r['task'],r['rep'])
R=rd('runs.jsonl'); G=rd('grades.jsonl')
def last(v): return {k(r):r for r in v}
V=[('qwen','t09-daemon-incidents',2),('glimmer','s01-payment-module',1),('glimmer','t04-mtime-reparse',2)]
def first(v): d=last(v); d.update({x:[r for r in v if k(r)==x][0] for x in V}); return d
def show(name,ru,ok,drop=()):
    T=sorted({t for _,t,_ in ru if t not in drop}); g=lambda a,t:[(ok[(a,t,i)],ru[(a,t,i)]['wall']) for i in (1,2,3)]; D={(a,t):g(a,t) for a in('qwen','glimmer') for t in T}
    A={x:(sum(y for y,_ in v),sum(w for _,w in v)) for x,v in D.items()}
    def st(ts):
        q,g2=[[sum(A[(a,t)][i] for t in ts) for i in (0,1)] for a in('qwen','glimmer')]; e={'qwen':q[1]/max(1,q[0]),'glimmer':g2[1]/max(1,g2[0])}
        return 100*(g2[0]-q[0])/(3*len(ts)), e['glimmer']/e['qwen'], e
    rnd=random.Random(20261219); B=[st([rnd.choice(T) for _ in T])[:2] for _ in range(10000)]; ci=lambda i:(lambda s:(s[250],s[9749]))(sorted(b[i] for b in B)); p=st(T); n={a:sum(A[(a,t)][0] for t in T) for a in('qwen','glimmer')}
    print('%-46s qwen %d, glimmer %d of %d; %+.1f points [%.1f, %.1f]; expected s %.0f vs %.0f, ratio %.2f [%.2f, %.2f]'%((name,n['qwen'],n['glimmer'],3*len(T),p[0])+ci(0)+(p[2]['qwen'],p[2]['glimmer'],p[1])+ci(1)))
ok={a:b['ok'] for a,b in last(G).items()}; ru=last(R)
show('main',ru,ok)
show('voided attempts kept as they ended',first(R),{a:b['ok'] for a,b in first(G).items()})
show('voided attempts kept, counted as failed',first(R),{**{a:b['ok'] for a,b in first(G).items()},**{x:False for x in V}})
show('t07: Qwen4 r1 r2 accepted',ru,{**ok,**{('qwen','t07-telemetry-unknown',i):True for i in(1,2)}})
show('without t07',ru,ok,('t07-telemetry-unknown',)); show('without t11',ru,ok,('t11-rg-tests',)); show('without t10',ru,ok,('t10-sql-helpers',)); show('without t10 and t11',ru,ok,('t10-sql-helpers','t11-rg-tests'))
show('Spring tasks',ru,ok,tuple(t for _,t,_ in ru if t[0]=='t')); show('TypeScript tasks',ru,ok,tuple(t for _,t,_ in ru if t[0]=='s'))
