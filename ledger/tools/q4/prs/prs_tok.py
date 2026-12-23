"""Token ids of every prompt of the given sets through /tokenize: only a hash and a count are written.  usage: tok.py <host> <port> <out> <set.jsonl> ..."""
import hashlib, http.client, json, sys
host, port, out = sys.argv[1], int(sys.argv[2]), open(sys.argv[3], "w")
for p in sys.argv[4:]:
    for l in open(p):
        x = json.loads(l)
        c = http.client.HTTPConnection(host, port, timeout=300)
        c.request("POST", "/tokenize", json.dumps(x["body"]), {"Content-Type": "application/json"})
        r = c.getresponse(); b = r.read(); d = json.loads(b)
        out.write(json.dumps([x["i"], r.status, d.get("count"), hashlib.sha256(json.dumps(d.get("tokens")).encode()).hexdigest()]) + "\n")
out.close(); print("prompts", sum(1 for _ in open(sys.argv[3])))
