import json, os, sys
new, old = sys.argv[1:3]
K = ("pos", "anchor", "drafts", "accepted", "bonus")
bad = []
for stem in ["S_%s_kad" % p for p in ("a1", "a2", "a3", "l")] + ["L_204800_kad", "L_131072_kad"]:
    a, b = (json.load(open(os.path.join(d, stem + ".json"))) for d in (new, old))
    ra = [tuple(json.dumps(r[k]) for k in K) for r in a["spec"]["rounds"]]
    rb = [tuple(json.dumps(r[k]) for k in K) for r in b["spec"]["rounds"]]
    same = a["plain"]["tokens"] == b["plain"]["tokens"] and a["spec"]["tokens"] == b["spec"]["tokens"] and ra == rb
    print(stem, "same" if same else "DIFFERENT", len(ra), "rounds")
    if not same:
        bad.append(stem)
print("RESULT", "SAME" if not bad else "DIFFERENT " + " ".join(bad))
