import sys, http.client, json, pathlib, time, threading, math, concurrent.futures
now=time.monotonic
def call(path,body=None,priority='interactive',stream=False):
    conn=http.client.HTTPConnection("127.0.0.1",18355,timeout=90)
    h={"Content-Type":"application/json","x-astral-priority":priority}
    conn.request("GET" if body is None else "POST",path,json.dumps(body) if body is not None else None,h)
    r=conn.getresponse()
    if stream:
        assert r.status == 200, r.status
        return conn, r
    b=r.read()
    conn.close()
    if r.getheader("Content-Type","").startswith("application/json"):
        return r.status, json.loads(b)
    return r.status, None
model=call("/v1/models")[1]["data"][0]["id"]
path="/v1/completions"
def workload(tag,n,words=40,stream=False):
    req=dict(model=model,prompt=tag+" "+("alpha beta gamma "*words),temperature=0,seed=3781,max_tokens=n,ignore_eos=True,stream=stream)
    if stream: req["stream_options"]={"include_usage":True}
    return req
def drain():
    marker=pathlib.Path(sys.argv[2])
    assert not marker.exists()
    def state():
        code,v=call("/drained")
        assert v["recording"] is False
        return code,v
    initial=state()
    assert initial[0]==503 and not initial[1]['requested']
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        start=now()
        fut=pool.submit(call,path,workload("active",4096))
        while True:
            st=state()[1]
            if st["dispatched"] and st["handlers"]: break
            if fut.done(): raise AssertionError(("early end",fut.result()[0]))
            assert now()-start < 10
            time.sleep(.01)
        marker.touch(exist_ok=False)
        try:
            busy=state()
            assert busy[0]==503 and busy[1]["requested"] and not busy[1]["drained"] and busy[1]["dispatched"]>0
            assert call("/ready")[0]==503 and call("/health")[0]==200
            assert call(path,workload("held",1))[0]==503
            assert call("/tokenize",dict(prompt="held"))[0]==503
            code,v=fut.result(timeout=8)
            elapsed=now()-start
            assert code==200 and v["choices"][0]["finish_reason"]=="length"
            tokens=v["usage"]["completion_tokens"]
            assert 0<tokens<4096 and 0.95<elapsed<6,(elapsed,tokens)
            end=now()+5
            while True:
                last=state()
                if last[0]==200: break
                assert now()<end,last
                time.sleep(.025)
            assert last[1]["drained"] and all(last[1][k]==0 for k in ['dispatched','queued','handlers'])
        finally:
            marker.unlink()
    assert call("/ready")[0]==200 and state()[0]==503 and call(path,workload("resumed",2))[0]==200
    print(json.dumps(dict(active=busy[1],after=last[1],elapsed_s=round(elapsed,4),tokens=tokens,rejected=2,resumed=True)))
    print("DRAIN_OK")
def request(label,klass,n,words,evt):
    start=now()
    origin=time.time_ns()//1000
    conn,r=call(path,workload(label,n,words,True),klass,True)
    stamps=[]; usage=None; reason=None; done=False
    for line in r:
        line=line.strip()
        if line==b"data: [DONE]": done=True;break
        if not line.startswith(b"data: "): continue
        v=json.loads(line[6:])
        if v.get('usage'): usage=v["usage"]
        for choice in v.get("choices",[]):
            if choice.get("finish_reason"): reason=choice["finish_reason"]
            if choice.get("text"):
                stamps.append(now())
                if len(stamps)==15: evt.set()
    conn.close()
    assert done and reason=="length" and usage["completion_tokens"]==n and len(stamps)>3,(label,reason,len(stamps))
    times=[(y-x)*1000 for x,y in zip(stamps,stamps[1:])]
    return dict(origin_us=origin,first_us=origin+round(1e6*(stamps[0]-start)),second_us=origin+round(1e6*(stamps[1]-start)),ttft_ms=(stamps[0]-start)*1000,finish_ms=(now()-start)*1000,usage=n,gaps=times)
def mix():
    assert call(path,workload("warm",64))[0]==200
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for trial in range(12):
            skew=[0,-0.02,0.02][trial//4]
            start=now()
            e1,e2=threading.Event(),threading.Event()
            a=pool.submit(request,"main%d"%trial,"interactive",520,33,e1)
            b=pool.submit(request,"bg%d"%trial,"background",480,46,e2)
            assert e1.wait(10) and e2.wait(10)
            time.sleep(.65)
            large=lambda: pool.submit(request,"large%d"%trial,"background",64,1728,threading.Event())
            short=lambda: pool.submit(request,"short%d"%trial,"interactive",96,39,threading.Event())
            if skew<0:
                d=short()
                time.sleep(-skew)
                c=large()
            else:
                c=large()
                if skew: time.sleep(skew)
                d=short()
            records=[f.result() for f in [a,b,c,d]]
            print(json.dumps(dict(trial=trial,skew=skew,elapsed_s=now()-start,roles=records)),flush=True)
    print("MIX_OK")
def fault():
    def sampled(seed, n=400):
        body=workload("fault %d"%seed,n)
        body.update(temperature=0.7,top_p=0.95,top_k=20,seed=seed)
        return call(path,body)
    def healthy(result,n):
        code,v=result
        assert code==200 and v["choices"][0]["finish_reason"]=="length" and v["usage"]["completion_tokens"]==n,code
    def invalid(result):
        code,v=result
        assert code==500 and "invalid target distribution" in v['error']['message'],code
    normal=workload("recovery",48)
    original=call(path,normal)
    healthy(original,48)
    for seed in [9366101,9366102,9366104]:
        invalid(sampled(seed))
        follow=call(path,normal)
        healthy(follow,48)
        assert original[1]["choices"][0]["text"]==follow[1]["choices"][0]["text"]
        print("invalid rejected; recovery exact",seed,flush=True)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        a=pool.submit(sampled,9366105)
        time.sleep(.04)
        b=pool.submit(sampled,9366103)
        invalid(b.result())
        healthy(a.result(),400)
    assert call("/ready")[0]==200
    healthy(call(path,normal),48)
    print("FAULT_OK")
if sys.argv[1]=='mix': mix()
elif sys.argv[1]=='drain': drain()
elif sys.argv[1]=='fault': fault()
else: raise ValueError(sys.argv[1])

