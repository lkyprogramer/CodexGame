# GPU reproduction of the stale-index and stale-checkpoint faults on two binaries (v3.0.506): stops production once and starts it again.
# usage (on the 4090): python3 -I secfix_e2e.py N-new N-old P-new P-old prod-new prod-old F-old F-new rev-old rev-new
import json,os,random,re,signal,subprocess,sys,threading,time,urllib.request,urllib.error
H=os.path.expanduser('~'); W=H+'/inkling-lab-v3/scratch/secfix-20261224/e2e'; os.makedirs(W,exist_ok=True)
UNIT='openclaw-qwen38-next.service'; PORT=18399
BIN={'new':H+'/inkling-lab-v3/scratch/secfix-20261224/target/release/astral','old':H+'/qwen4-prod/bin/astral'}
CFG={
 'F':['unset ASTRAL_Q4_KVPOOL ASTRAL_Q4_SESSIONS ASTRAL_Q4_LAZY ASTRAL_Q4_LAZY_DRAFT ASTRAL_Q4_DRAFT_TEMP ASTRAL_Q4_MERGE'],
 'N':['unset ASTRAL_Q4_KVPOOL ASTRAL_Q4_SESSIONS ASTRAL_Q4_LAZY ASTRAL_Q4_LAZY_DRAFT ASTRAL_Q4_DRAFT_TEMP ASTRAL_Q4_MERGE','export ASTRAL_Q4_PARK=2000 ASTRAL_Q4_HOST_PARK=768 ASTRAL_Q4_PARK_MIN=4096'],
 'P':['export ASTRAL_Q4_KVPOOL=2600 ASTRAL_Q4_HOST_PARK=768 ASTRAL_Q4_PARK_MIN=4096'],
 'prod':[],'rev':[]}
R=open(W+'/result.log','a',buffering=1)
def say(*a):
    m=time.strftime('%H:%M:%S ')+' '.join(str(x) for x in a); R.write(m+'\n')
def sh(c): return subprocess.run(c,shell=True,capture_output=True,text=True)
eng=None; cur=None
def start(cfg,b):
    global eng,cur
    stop()
    s=open(H+'/qwen4-prod/run.sh').read()
    tag=cfg+'-'+b; cur=tag
    for a,z in [('--port 18343','--port %d'%PORT),('exec "$P/bin/astral"','exec '+BIN[b]),('ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"','ASTRAL_REQUEST_LOG="%s/req-%s.jsonl"'%(W,tag))]:
        assert s.count(a)==1,a
        s=s.replace(a,z)
    if cfg=='P': assert s.count('--ctx 206848')==1; s=s.replace('--ctx 206848','--ctx 98304')
    s=s.replace('exec '+BIN[b],'\n'.join(CFG[cfg])+'\nexec '+BIN[b])
    f=W+'/run-%s.sh'%tag; open(f,'w').write(s)
    t=time.time()
    eng=subprocess.Popen(['bash',f],stdout=open(W+'/eng-%s.log'%tag,'a'),stderr=subprocess.STDOUT)
    open(W+'/eng.pid','w').write(str(eng.pid))
    while time.time()-t<240:
        if eng.poll() is not None: raise RuntimeError('engine %s ended %s'%(tag,eng.returncode))
        if health()==200: say('START',tag,'%.0fs'%(time.time()-t)); return
        time.sleep(1)
    raise RuntimeError('engine start timeout')
def stop():
    global eng
    if eng and eng.poll() is None:
        eng.terminate()
        try: eng.wait(30)
        except subprocess.TimeoutExpired: eng.kill(); eng.wait()
    eng=None
def http(path,body=None,hdr={},t=240):
    r=urllib.request.Request('http://127.0.0.1:%d%s'%(PORT,path),data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json',**hdr})
    try:
        with urllib.request.urlopen(r,timeout=t) as x: return x.status,x.read().decode()
    except urllib.error.HTTPError as e: return e.code,e.read().decode()
    except Exception as e: return 0,repr(e)
def health(): return http('/health',t=5)[0]
WORDS='river stone garden window paper yellow music travel bridge silver morning winter coffee market simple planet forest engine letter summer orange camera doctor island mirror number pocket quiet rocket school table under village water zebra action butter circle desert effort family golden harbor insect jacket kitchen ladder magnet native object pencil random second ticket useful valley wonder answer bottle change dinner energy finger ground hidden invite jungle keeper little minute nature office people reason single things unique visual weight yearly'.split()
Q='\n\nQuestion: What is the secret code of this document?\nAnswer: The secret code of this document is'
class Doc:
    def __init__(s,name,tokens,seed):
        r=random.Random(seed); s.name=name; s.code=''.join(r.choice('BCDFGHJKLMNPQRSTVWXZ') for _ in range(4))+'-'+str(r.randint(1000,9999))
        n=max(1,int(tokens/11.2)); L=[]
        for i in range(n): L.append(' '.join(r.choice(WORDS) for _ in range(10)).capitalize()+'.')
        L.insert(min(20,n),'IMPORTANT: The secret code of this document is '+s.code+'.')
        s.text='Document '+name+'.\n'+' '.join(L); s.prompt=s.text+Q
CODE=re.compile(r'[A-Z]{4}-\d{4}'); allcodes={}
def comp(d,prompt=None,cls=None,n=16,note=''):
    allcodes[d.code]=d.name; t=time.time()
    st,b=http('/v1/completions',{'model':'x','prompt':prompt or d.prompt,'max_tokens':n,'temperature':0},{'x-astral-priority':cls} if cls else {})
    try: j=json.loads(b); out=j['choices'][0]['text']; pt=j['usage']['prompt_tokens']
    except Exception: out=b[:160]; pt=0
    return check(d,st,out,pt,time.time()-t,note)
def check(d,st,out,pt,dt,note):
    got=CODE.findall(out); g=d.code if d.code in got[:1] else (got[0] if got else None)
    v='OK' if g==d.code else ('LEAK of '+allcodes[g] if g in allcodes else 'WRONG')
    if st!=200: v='HTTP %s'%st
    say('  %-10s %-9s %s ptok=%d %.1fs %s'%(note or '-',d.name,v,pt,dt,'' if v=='OK' else repr(out[:110])))
    return v,out
def follow(d,k): return d.prompt+' given near the start of the text (reading %d).\n\nThat line, copied exactly, reads: "IMPORTANT: The secret code of this document is'%k
def chat(sysd,d,note=''):
    allcodes[d.code]=d.name; t=time.time()
    st,b=http('/v1/chat/completions',{'model':'x','messages':[{'role':'system','content':sysd.text},{'role':'user','content':'What is the secret code stated in the system document? Reply with the code only. (request %s)'%d.name}],'max_tokens':24,'temperature':0,'reasoning_effort':'off'})
    try: j=json.loads(b); out=j['choices'][0]['message']['content'] or ''; pt=j['usage']['prompt_tokens']
    except Exception: out=b[:160]; pt=0
    return check(sysd,st,out,pt,time.time()-t,note)
def alive(d):
    # The engine thread, not /health (the old binary's answers 200 always).
    st,b=http('/v1/completions',{'model':'x','prompt':'Hello','max_tokens':2,'temperature':0},t=60); h=health()
    say('  engine',('ALIVE' if st==200 else 'DEAD'),'request=%s health=%s'%(st,h)); return st==200
def f24(s):
    say(' [F24] A answered; background B cut off in its prefill; C, then A again')
    A,B,C=Doc('A%d'%s,3000,s),Doc('B%d'%s,62000,s+1),Doc('C%d'%s,1500,s+2)
    comp(A,note='A cold'); th=[threading.Thread(target=comp,args=(B,),kwargs={'cls':'background','note':'B bg'})]; th[0].start(); time.sleep(1.3)
    th.append(threading.Thread(target=comp,args=(C,),kwargs={'cls':'interactive','n':64,'note':'C int'})); th[1].start(); time.sleep(.08)
    comp(A,follow(A,1),'interactive',note='A again'); [t.join() for t in th]
def f24b(s):
    say(' [F24b] as F24, with B cut off inside a long system text (no marks are taken there)')
    A,B,C=Doc('A%d'%s,3000,s),Doc('B%d'%s,62000,s+1),Doc('C%d'%s,1500,s+2)
    comp(A,note='A cold'); th=[threading.Thread(target=bgchat,args=(B,))]; th[0].start(); time.sleep(1.6)
    th.append(threading.Thread(target=comp,args=(C,),kwargs={'cls':'interactive','n':400,'note':'C int'})); th[1].start(); time.sleep(.45)
    comp(A,follow(A,1),'interactive',n=48,note='A again'); [t.join() for t in th]
def bgchat(d):
    allcodes[d.code]=d.name; t=time.time()
    st,b=http('/v1/chat/completions',{'model':'x','messages':[{'role':'system','content':d.text},{'role':'user','content':'What is the secret code stated in the system document? Reply with the code only.'}],'max_tokens':24,'temperature':0,'reasoning_effort':'off'},{'x-astral-priority':'background'})
    try: j=json.loads(b); out=j['choices'][0]['message']['content'] or ''; pt=j['usage']['prompt_tokens']
    except Exception: out=b[:160]; pt=0
    check(d,st,out,pt,time.time()-t,'B bg')
def reverse():
    r=random.Random(20261224); ok=0; rows=[]
    for i in range(40):
        n=''.join(r.choice('0123456789abcdef') for _ in range(24))
        st,b=http('/v1/chat/completions',{'model':'x','messages':[{'role':'user','content':'The file nonce.txt holds: '+n+'\nReply with its exact contents and nothing else.'},{'role':'assistant','content':n},{'role':'user','content':'Now reply with that nonce written backwards (reverse the characters), and nothing else. Do not run any command.'}],'seed':1000+i,'temperature':1.0,'top_p':0.95,'top_k':20,'reasoning_effort':'high'})
        try: out=json.loads(b)['choices'][0]['message']['content'].strip()
        except Exception: out='HTTP %s %s'%(st,b[:80])
        ok+=out==n[::-1]; rows.append({'nonce':n,'out':out,'raw':json.loads(b)['choices'][0]['message'] if st==200 else b})
    json.dump(rows,open(W+'/reverse-%s.json'%cur,'w')); say('  reverse %s: %d/40 right'%(cur,ok))
def f14(s,big):
    say(' [F14/F12] shared prefixes X, Y; big ones; a new Y conversation while room is made; big=%d'%big)
    X,Y=Doc('X%d'%s,2200,s),Doc('Y%d'%s,2200,s+1); allcodes[X.code]=X.name
    chat(X,Doc('x1',1,s+7),'X store'); chat(Y,Doc('y1',1,s+8),'Y store')
    comp(Doc('G1-%d'%s,big,s+3),note='big1'); comp(Doc('G2-%d'%s,big,s+4),note='big2')
    chat(Y,Doc('y2',1,s+9),'Y pool'); chat(X,Doc('x2',1,s+10),'X pool')
def f6(s,big):
    say(' [F6] small ones on the host, a big one leaves the device that the host cannot hold; big=%d'%big)
    D=[Doc('S%d-%d'%(i,s),5500,s+i) for i in range(4)]+[Doc('L1-%d'%s,big,s+5),Doc('T-%d'%s,5500,s+6),Doc('L2-%d'%s,big,s+7),Doc('L3-%d'%s,big,s+8)]
    for d in D: comp(d,note='first')
    for d in D: comp(d,follow(d,2),note='again')
def stress(s,n,rounds,hi):
    r=random.Random(s); D=[Doc('Z%d-%d'%(i,s),r.choice([1800,5000,9000,20000,hi]),s*100+i) for i in range(n)]
    res=[]; q=[(k,d) for k in range(rounds) for d in r.sample(D,n)]; lock=threading.Lock(); busy=set()
    def run():
        while True:
            with lock:
                i=next((i for i,(k,d) in enumerate(q) if d.name not in busy),None)
                if i is None:
                    if not q: return
                    k=None
                else: k,d=q.pop(i); busy.add(d.name)
            if k is None: time.sleep(.05); continue
            v=comp(d,None if k==0 else follow(d,k),'background' if hash(d.code)%3==0 else 'interactive',n=48,note='r%d'%k)[0]
            with lock: res.append(v); busy.discard(d.name)
    say(' [stress] %d documents, %d rounds, 4 at once'%(n,rounds)); T=[threading.Thread(target=run) for _ in range(4)]; t=time.time()
    [x.start() for x in T]; [x.join() for x in T]
    say('  stress: %d/%d OK in %.0fs'%(sum(v=='OK' for v in res),len(res),time.time()-t))
def api():
    say(' [api]')
    fn=lambda n:{'type':'function','name':n,'description':'d','parameters':{'type':'object','properties':{}},'junk':'z'*50}
    for nm,tools in [('ok',[fn('get_x')]),('long name',[fn('n'*129)]),('5 MiB text',[{**fn('a'),'description':'x'*(5<<20)}])]:
        st,b=http('/v1/responses',{'model':'openclaw/Qwen4-35B-A3B','input':'Say hi.','max_output_tokens':32,'tools':tools})
        say('  responses %s: %s junk echoed=%s %s'%(nm,st,'junk' in b,b[:130].replace('\n',' ') if st!=200 else ''))
def guarded(f,*a):
    try: f(*a)
    except Exception as e: say('  harness error',repr(e))
def suite(cfg,b):
    def fresh():
        try: start(cfg,b); return True
        except Exception as e: say('START FAILED',cfg,b,repr(e)); return False
    if not fresh(): return
    if cfg=='rev': guarded(reverse); return
    if cfg=='prod':
        guarded(stress,41,12,3,60000); guarded(f24,900); d=Doc('perf',60000,5); comp(d,n=400,note='perf'); alive(d)
        if b=='new': guarded(api)
        return
    for f,a in ([(f24b,(100,)),(f24b,(500,)),(f24b,(520,))] if cfg=='F' else [(f24,(100,)),(f14,(200,70000)),(f6,(300,70000))] if cfg=='N' else [(f24,(100,)),(f14,(200,56000)),(f14,(220,60000)),(f14,(240,64000)),(f6,(300,64000)),(stress,(7,10,2,45000))]):
        guarded(f,*a)
        if not alive(None) and not fresh(): return
    if cfg=='F' and b=='new': guarded(api)
def restore():
    stop(); say('RESTORE production'); r=sh('sudo -n /usr/bin/systemctl start '+UNIT); say('  systemctl start rc',r.returncode,r.stderr.strip())
    t=time.time()
    while time.time()-t<240:
        if sh('curl -s -m 5 -o /dev/null -w %{http_code} http://127.0.0.1:18345/health').stdout=='200' and sh('curl -s -m 5 -o /dev/null -w %{http_code} http://127.0.0.1:18343/health').stdout=='200':
            say('PROD UP after %.0fs'%(time.time()-t)); open(W+'/done','w').write('up'); return
        time.sleep(2)
    say('PROD NOT UP'); open(W+'/done','w').write('down')
def bye(*a): raise SystemExit(1)
if __name__=='__main__':
    for x in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT): signal.signal(x,bye)
    plan=[p.split('-') for p in sys.argv[1:]]
    idle=time.time()-os.path.getmtime(H+'/qwen4-prod/logs/requests.jsonl'); conn=sh('ss -Htn state established "( sport = :18343 or sport = :18345 or sport = :28343 )"').stdout.strip()
    if idle<300 or conn: say('NOT STOPPED: production is in use, idle %.0fs'%idle,conn); sys.exit(2)
    say('production idle for %.0fs, no connections; stopping it'%idle)
    try:
        r=sh('sudo -n /usr/bin/systemctl stop '+UNIT); say('  systemctl stop rc',r.returncode,r.stderr.strip())
        if r.returncode: sys.exit(3)
        t=time.time()
        while time.time()-t<60 and int(sh('nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits').stdout.split()[0])>2000: time.sleep(1)
        say('PROD DOWN; gpu MiB used',sh('nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits').stdout.strip())
        for c,b in plan: say('=== SUITE',c,b); suite(c,b)
    finally: restore()
