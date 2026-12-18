#!/usr/bin/env python3
"""v3.0.475: per-step weight bytes of an NInfer .ninfer artifact, read from its JSON header only (no weights loaded).

Usage: python3 -IB q4_dig475_ninfer_census.py <artifact.ninfer> [--experts-per-token 8 --experts 256]
Prints, per class, the bytes one plain decode step reads (every text-layer matrix once, the routed experts at
experts_per_token / experts of their stored bytes, no token-embedding table, no MTP / drafter / vision), and per
tensor kind its stored megabytes and GGUF formats. Class names follow q4_byte_census2.py where they overlap."""
import argparse, collections, json

ap = argparse.ArgumentParser()
ap.add_argument("artifact")
ap.add_argument("--experts-per-token", type=int, default=8)
ap.add_argument("--experts", type=int, default=256)
a = ap.parse_args()
raw = open(a.artifact, "rb").read(16 << 20)
hdr, _ = json.JSONDecoder().raw_decode(raw[raw.index(b"{"):].decode("utf-8", "replace"))
objs = {o["id"]: o for o in hdr["objects"]}
bind = hdr["bindings"]

def parts(v):
    return v["parts"] if "parts" in v else [{"object": v["object"], "range": None}]

def cls(p):
    if "embedding" in p: return "embedding_row"
    if "/moe/experts/" in p: return "experts_top8"
    if "/moe/shared" in p: return "shared"
    if "/moe/router" in p: return "router"
    if "_hc/" in p or "final_mixer" in p: return "hc"
    if "/gdn/" in p: return "gdn"
    if "/attention/" in p or "/indexer/" in p: return "qsa"
    if "output_head" in p: return "lm_head"
    if "/ple" in p: return "ple"
    return "other"

# a binding's share of its object: binding ranges count elements (an expert's gate is [0, 512 * 2048)), so a ranged
# binding takes the object's bytes in proportion to its elements; an unranged one an even split among the object's bindings
used = collections.Counter(); users = collections.Counter()
for p, v in bind.items():
    for q in parts(v):
        users[q["object"]] += 1
        if q["range"]: used[q["object"]] += q["range"][1] - q["range"][0]
step = collections.Counter(); stored = collections.Counter()
kind = collections.defaultdict(collections.Counter); kfmt = collections.defaultdict(collections.Counter)
for p, v in bind.items():
    if not p.startswith("text/"): continue
    c = cls(p)
    for q in parts(v):
        o = objs[q["object"]]
        b = o["bytes"] * (q["range"][1] - q["range"][0]) / used[q["object"]] if q["range"] else o["bytes"] / users[q["object"]]
        stored[c] += b
        if c == "embedding_row": pass
        elif c == "experts_top8": step[c] += b * a.experts_per_token / a.experts
        else: step[c] += b
        if p.startswith("text/layers/") and "/moe/experts/" not in p:
            k = "/".join(p.split("/")[3:5]); kind[k]["bytes"] += b; kfmt[k][o.get("format", "?")] += 1
print("per-step GB:", json.dumps({c: round(v / 1e9, 4) for c, v in sorted(step.items(), key=lambda x: -x[1])}), "sum %.4f" % (sum(step.values()) / 1e9))
print("stored GB:", json.dumps({c: round(v / 1e9, 3) for c, v in sorted(stored.items(), key=lambda x: -x[1])}))
for k in sorted(kind, key=lambda k: -kind[k]["bytes"]):
    print("%-24s %8.1f MB  %s" % (k, kind[k]["bytes"] / 1e6, dict(kfmt[k])))
