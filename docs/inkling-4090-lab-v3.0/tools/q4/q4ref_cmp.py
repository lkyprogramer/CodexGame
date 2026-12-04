"""Compare qwen4-ref next-token NLL (NVFP4 release, f64) with xm-llama-score token_nll (UD-Q4_K_M) on the same ids."""
import glob, json, os, re, sys
d = sys.argv[1]
ll = {}
for line in open(os.path.join(d, "llama_out.jsonl")):
    r = json.loads(line)
    ll[r["receipt"]["workload"]["case_id"]] = r
out = {"prompts": []}
def mean(x):
    return sum(x) / len(x)
for f in sorted(glob.glob(os.path.join(d, "p*.json"))):
    b = os.path.basename(f)[:-5]
    if not re.fullmatch(r"p[0-9]+", b):
        continue
    r = json.load(open(f))
    ref = [p["next_nll"] for p in r["positions"][:-1]]
    top1 = [p["top"][0][0] == r["tokens"][i + 1] for i, p in enumerate(r["positions"][:-1])]
    lt = ll[b]["token_nll"]
    assert len(lt) == len(ref), (b, len(lt), len(ref))
    diff = [a - c for a, c in zip(ref, lt)]
    row = {"prompt": b, "scored": len(ref), "ref_mean_nll": sum(ref) / len(ref), "llama_mean_nll": sum(lt) / len(lt),
           "mean_abs_diff": sum(map(abs, diff)) / len(diff), "max_abs_diff": max(map(abs, diff)),
           "ref_top1_hits": sum(top1), "ref": [round(x, 4) for x in ref], "llama": [round(x, 4) for x in lt]}
    nf = os.path.join(d, b + "_nople.json")
    if os.path.exists(nf):
        nr = json.load(open(nf))
        assert nr["no_ple"] and nr["tokens"] == r["tokens"]
        nn = [p["next_nll"] for p in nr["positions"][:-1]]
        row["nople_mean_nll"] = mean(nn)
        row["nople_mean_abs_diff_vs_llama"] = mean([abs(a - c) for a, c in zip(nn, lt)])
        row["nople_mean_abs_diff_vs_ref"] = mean([abs(a - c) for a, c in zip(nn, ref)])
        row["nople"] = [round(x, 4) for x in nn]
    out["prompts"].append(row)
    print(b, {k: (round(v, 4) if isinstance(v, float) else v) for k, v in row.items() if k not in ("ref", "llama", "nople")})
    print("  ref  ", row["ref"]); print("  llama", row["llama"])
    if "nople" in row:
        print("  nople", row["nople"])
json.dump(out, open(os.path.join(d, "cmp.json"), "w"), indent=1)
