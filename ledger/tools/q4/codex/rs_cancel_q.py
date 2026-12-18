import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
for x in rows:
    d = x.get("data") or {}
    if x.get("event") == "request_end" and d.get("finish") not in ("stop", "length"):
        print({k: (v if not isinstance(v, list) else len(v)) for k, v in d.items() if k not in ("round_log", "marks")})
