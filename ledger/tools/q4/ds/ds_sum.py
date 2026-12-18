"""v3.0.464 gate summary: compares the phases of q4_ds_gate.sh (answers.json of each) and prints one line per check, then PASS or
FAIL. With 'http <dir>' instead: the sampling fields filled and the modes of the requests in an HTTP gate's lab request log.
usage: python3 -IB ds_sum.py <gate out dir> | python3 -IB ds_sum.py http <http gate out dir>"""
import collections, json, sys

if sys.argv[1] == "http":
    filled, modes, pairs = collections.Counter(), collections.Counter(), collections.Counter()
    pend = {}
    for l in open(sys.argv[2] + "/requests.jsonl"):
        x = json.loads(l)
        d = x.get("data") or {}
        if x["event"] == "request_prompt":
            pend[x["request_id"]] = d.get("sampling_filled")
            filled[d.get("sampling_filled")] += 1
        elif x["event"] == "request_end":
            modes[d.get("mode")] += 1
            api = "responses" if x["request_id"].startswith("resp") else "chat"
            pairs[(api, pend.get(x["request_id"]), d.get("mode"))] += 1
    print("request_prompt sampling_filled:", dict(filled))
    print("request_end mode:", dict(modes))
    for k, v in sorted(pairs.items(), key=str):
        print("  api %-9s filled %-4s mode %-13s %d" % (k[0], k[1], k[2], v))
    sys.exit(0)

O = sys.argv[1]
A = {}
for ph in ("off", "old", "on", "exp", "zero"):
    try:
        A[ph] = {a["name"]: a for a in json.load(open("%s/%s/answers.json" % (O, ph)))}
    except FileNotFoundError:
        print("missing phase", ph)
ok = True

def check(what, cond):
    global ok
    ok = ok and cond
    print("%-4s %s" % ("ok" if cond else "FAIL", what))

for ph, v in A.items():
    print("%-4s %s" % (ph, "  ".join("%s:%s/%s/%s/%d" % (n, a["mode"], a["filled"], a["finish"], a["n"]) for n, a in v.items())))
N4, N5 = ("R1", "R2", "R3", "R4"), ("R1", "R2", "R3", "R4", "C1")
if {"off", "old"} <= set(A):
    check("off (new binary, switch off) equals the deployed binary on all five (G1)", all(A["off"][n]["sha"] == A["old"][n]["sha"] for n in N5))
    check("off: R1-R3 and C1 greedy, R4 sampled, nothing filled", all(A["off"][n]["mode"] == "spec" for n in ("R1", "R2", "R3", "C1")) and A["off"]["R4"]["mode"] == "spec-sampled" and all(A["off"][n]["filled"] == 0 for n in N5))
if "on" in A:
    check("on: R1-R3 sampled with 3 fields filled, R4 with 2, C1 greedy with none", all(A["on"][n]["mode"] == "spec-sampled" and A["on"][n]["filled"] == 3 for n in ("R1", "R2", "R3")) and A["on"]["R4"]["mode"] == "spec-sampled" and A["on"]["R4"]["filled"] == 2 and A["on"]["C1"]["mode"] == "spec" and A["on"]["C1"]["filled"] == 0)
if {"on", "exp"} <= set(A):
    check("exp (fields sent) equals on (fields filled) on all five", all(A["on"][n]["sha"] == A["exp"][n]["sha"] for n in N5))
    check("exp: nothing filled", all(A["exp"][n]["filled"] == 0 for n in N5))
if {"zero", "off"} <= set(A):
    check("zero (temperature 0, switch on) equals off's greedy R1-R3 and C1", all(A["zero"][n]["sha"] == A["off"][n]["sha"] for n in ("R1", "R2", "R3", "C1")) and all(A["zero"][n]["mode"] == "spec" for n in N5))
if {"on", "off"} <= set(A):
    print("info on differs from off (greedy) on R1-R3: %d/3" % sum(A["on"][n]["sha"] != A["off"][n]["sha"] for n in ("R1", "R2", "R3")))
print("PASS" if ok and len(A) == 5 else "FAIL")
