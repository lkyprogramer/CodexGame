"""v3.0.455 (user chose option A on 12-16): the pi used with the production service (~/pi/agent-dir, wrapper ~/pi/bin/pi) sends the
release's thinking-mode sampling (README line 120 and generation_config.json: temperature 1.0, top_p 0.95, top_k 20, min_p 0.0, the
server's default) as pi samplingParams. Without it pi sends no sampling fields and the server decodes greedily, which the pi acceptance
collection (v3.0.454) tied to 2 of 52 failed tasks (0 of 39 sampled). Client-only: the server and other clients are untouched.
The first apply keeps the original file as models.json.pre-v3.0.455; --revert puts it back. Never prints the apiKey.
usage: python3 -IB pa_pi_release_sampling.py [--revert] [agent_dir]"""
import json, os, shutil, sys

SP = {"temperature": 1.0, "top_p": 0.95, "top_k": 20}
args = [a for a in sys.argv[1:] if a != "--revert"]
d = os.path.expanduser(args[0] if args else "~/pi/agent-dir")
f, bak = d + "/models.json", d + "/models.json.pre-v3.0.455"
if "--revert" in sys.argv:
    if not os.path.exists(bak):
        sys.exit("no backup " + bak)
    shutil.copy2(bak, f)
    print("reverted from", os.path.basename(bak))
    sys.exit(0)
if not os.path.exists(bak):
    shutil.copy2(f, bak)
m = json.load(open(f))
n = 0
for p in m["providers"].values():
    for mo in p["models"]:
        if mo.get("samplingParams") != SP:
            mo["samplingParams"] = dict(SP)
            n += 1
tmp = f + ".tmp"
with open(tmp, "w") as o:
    json.dump(m, o, indent=2, ensure_ascii=False)
    o.write("\n")
    o.flush()
    os.fsync(o.fileno())
shutil.copymode(f, tmp)
os.replace(tmp, f)
for name, p in m["providers"].items():
    for mo in p["models"]:
        print(name, mo["id"], json.dumps(mo["samplingParams"]), "changed" if n else "already set")
