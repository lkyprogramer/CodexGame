"""Compare qwen4-ref next-token NLL (NVFP4 release, f64) with xm-llama-score token_nll (UD-Q4_K_M) on the same ids.

Gate first (v3.0.183): per prompt the token sequence of the qwen4-ref report, of <p>.ids and of the llama.cpp job
must be identical, every NLL on both sides finite (and the no-PLE control's), and <p>.logits.f32 (the f64 logits
converted to f32) finite with tokens x vocab values; max() would skip a NaN, so nothing is compared until this
holds. cmp.json records the sha256 of every input file; the last line is "gate PASS" or "gate FAIL".
"""
import array, glob, hashlib, json, math, os, re, sys
d = sys.argv[1]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def bad(xs):
    return sum(1 for x in xs if x is None or not math.isfinite(x))


ll = {}
for line in open(os.path.join(d, "llama_out.jsonl")):
    r = json.loads(line)
    ll[r["receipt"]["workload"]["case_id"]] = r
jobs = {j["item"]: j for j in (json.loads(l) for l in open(os.path.join(d, "llama_jobs.jsonl")) if l.strip())}
out = {"prompts": [], "inputs_sha256": {f: sha(os.path.join(d, f)) for f in ("llama_out.jsonl", "llama_jobs.jsonl")}}
gate_ok = True
def mean(x):
    return sum(x) / len(x)
for f in sorted(glob.glob(os.path.join(d, "p*.json"))):
    b = os.path.basename(f)[:-5]
    if not re.fullmatch(r"p[0-9]+", b):
        continue
    for suf in (".json", ".ids", ".logits.f32", "_nople.json"):
        if os.path.exists(os.path.join(d, b + suf)):
            out["inputs_sha256"][b + suf] = sha(os.path.join(d, b + suf))
    r = json.load(open(f))
    ids = [int(x) for x in open(os.path.join(d, b + ".ids")).read().split()]
    ref = [p["next_nll"] for p in r["positions"][:-1]]
    lt = ll[b]["token_nll"]
    lg = array.array("f")
    with open(os.path.join(d, b + ".logits.f32"), "rb") as fh:
        lg.frombytes(fh.read())
    gate = {"tokens_equal": r["tokens"] == ids == jobs[b]["ids"], "scored_equal": len(lt) == len(ref) == len(ids) - 1,
            "nonfinite_ref_nll": bad(ref), "nonfinite_llama_nll": bad(lt),
            "logits_values": len(lg), "vocab": len(lg) // max(1, len(ids)), "nonfinite_logits": len(lg) - sum(map(math.isfinite, lg))}
    gate["logits_shape_ok"] = len(lg) > 0 and len(lg) % len(ids) == 0
    nf = os.path.join(d, b + "_nople.json")
    nr = json.load(open(nf)) if os.path.exists(nf) else None
    if nr is not None:
        nn = [p["next_nll"] for p in nr["positions"][:-1]]
        gate["nople_tokens_equal"] = bool(nr["no_ple"]) and nr["tokens"] == ids
        gate["nonfinite_nople_nll"] = bad(nn)
    gate["pass"] = (gate["tokens_equal"] and gate["scored_equal"] and gate["logits_shape_ok"] and not gate["nonfinite_ref_nll"]
                    and not gate["nonfinite_llama_nll"] and not gate["nonfinite_logits"]
                    and (nr is None or (gate["nople_tokens_equal"] and not gate["nonfinite_nople_nll"])))
    gate_ok &= gate["pass"]
    row = {"prompt": b, "scored": len(ref), "gate": gate}
    if not gate["pass"]:
        out["prompts"].append(row)
        print(b, "gate FAIL", gate)
        continue
    top1 = [p["top"][0][0] == r["tokens"][i + 1] for i, p in enumerate(r["positions"][:-1])]
    diff = [a - c for a, c in zip(ref, lt)]
    row.update({"ref_mean_nll": mean(ref), "llama_mean_nll": mean(lt), "mean_abs_diff": mean(list(map(abs, diff))), "max_abs_diff": max(map(abs, diff)),
                "ref_top1_hits": sum(top1), "ref": [round(x, 4) for x in ref], "llama": [round(x, 4) for x in lt]})
    if nr is not None:
        row["nople_mean_nll"] = mean(nn)
        row["nople_mean_abs_diff_vs_llama"] = mean([abs(a - c) for a, c in zip(nn, lt)])
        row["nople_mean_abs_diff_vs_ref"] = mean([abs(a - c) for a, c in zip(nn, ref)])
        row["nople"] = [round(x, 4) for x in nn]
    out["prompts"].append(row)
    print(b, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if k not in ("ref", "llama", "nople", "gate")})
    print("  ref  ", row["ref"]); print("  llama", row["llama"])
    if "nople" in row:
        print("  nople", row["nople"])
out["gate"] = "PASS" if gate_ok and out["prompts"] else "FAIL"
json.dump(out, open(os.path.join(d, "cmp.json"), "w"), indent=1)
print("gate", out["gate"])
