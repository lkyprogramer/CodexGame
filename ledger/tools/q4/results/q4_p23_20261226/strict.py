import json, urllib.request as u, urllib.error as e
url="http://127.0.0.1:18355/v1"
with u.urlopen(url+"/models",timeout=5) as r:
    model=json.load(r)["data"][0]["id"]
for stream in (False,True):
    for ns in (False,True):
        fn={"type":"function","name":"f","strict":True,"parameters":{"type":"object","properties":{"x":{"type":"string"}},"required":["x"],"additionalProperties":False}}
        tools=[{"type":"namespace","name":"ns","tools":[fn]}] if ns else [fn]
        param="tools[0].tools[0].strict" if ns else "tools[0].strict"
        body={"model":model,"input":"hi","tools":tools,"stream":stream,"max_output_tokens":32}
        try:
            with u.urlopen(u.Request(url+"/responses",json.dumps(body).encode(),{"Content-Type":"application/json"}),timeout=10) as r:
                raise AssertionError("accepted "+str(r.status))
        except e.HTTPError as err:
            error=json.loads(err.read())["error"]
            print("status",err.code,"stream",stream,"namespace",ns,"param",error.get("param"),"code",error.get("code"),flush=True)
            assert err.code==400 and error.get("param")==param and error.get("code")=="unsupported_value"
print("STRICT_OK")
