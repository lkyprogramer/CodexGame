import json, hashlib, shutil, os
P = "/home/hhtele/qwen4-prod"
NEW = "/home/hhtele/inkling-lab-v3/runs/q4/bin/astral-q4-a82adce6"
h = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
assert h(P + "/bin/astral") == "5318890bd266bdf87a8d19ca238df4c6a31923109a29b0b91ec8ee1587bedbea"
shutil.copy2(P + "/bin/astral", P + "/bin/astral.805bf505")
shutil.copy2(P + "/run.sh", P + "/run.sh.pre-park-20261213")
shutil.copy2(P + "/IDENTITY.json", P + "/IDENTITY.json.pre-park-20261213")
shutil.copy2(NEW, P + "/bin/astral.tmp"); os.replace(P + "/bin/astral.tmp", P + "/bin/astral")
r = open(P + "/run.sh").read()
r = r.replace("# openclaw nginx proxy (port 28343 -> 127.0.0.1:18343). Binary: Astral fork q4-m0 805bf50 (copy in ./bin, sha256 in IDENTITY.json).",
 "# openclaw nginx proxy (port 28343 -> 127.0.0.1:18343). Binary: Astral fork q4-m0 a82adce (copy in ./bin, sha256 in IDENTITY.json).\n# 2026-12-13 (v3.0.417, Q4-22): + ASTRAL_Q4_PARK=3400 (conversations parked on the device: the pi main session survives subagent\n# requests) and ASTRAL_CLAMP_MAX_TOKENS=1. Rollback: cp bin/astral.805bf505 bin/astral; cp run.sh.pre-park-20261213 run.sh; restart.")
assert "a82adce" in r
r = r.replace('export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"\n', 'export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"\nexport ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1\n')
assert "ASTRAL_Q4_PARK=3400" in r
open(P + "/run.sh", "w").write(r)
idj = json.load(open(P + "/IDENTITY.json"))
idj.update({"updated": "2026-12-13 (v3.0.417, Q4-22 parking)", "fork": "lkyprogramer/inkling-4090-engine q4-m0 a82adce", "binary_sha256": h(P + "/bin/astral"),
 "run_sha256": h(P + "/run.sh"), "env_added": "ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1",
 "previous": {"fork": "q4-m0 805bf50", "binary_sha256": "5318890bd266bdf87a8d19ca238df4c6a31923109a29b0b91ec8ee1587bedbea", "rollback": "cp bin/astral.805bf505 bin/astral; cp run.sh.pre-park-20261213 run.sh; cp IDENTITY.json.pre-park-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service"}})
json.dump(idj, open(P + "/IDENTITY.json", "w"), indent=1)
print(json.dumps(idj, indent=1))
