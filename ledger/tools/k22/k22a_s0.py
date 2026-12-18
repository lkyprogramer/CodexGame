#!/usr/bin/env python3
"""K22-A step 0: prefill attention kernel time from an eager nsys trace (k22a_s0.sh), zero extra GPU.

usage:
  k22a_s0.py analyse SQLITE CONFIG_JSON LENGTH [KV8]   prints the per-length summary (CPU only)
  k22a_s0.py decide SUMMARY_DIR                         applies the rule frozen in k22a_s0_contract.json

Attention launches are the kernels named astral_ink_attn_prefill*. Each 2,048-token chunk launches the same number of
them; launch i of a chunk belongs to layer i mod num_hidden_layers (the loop repeats the layer stack), so a launch is
global when its layer is not in local_layer_ids and sliding-window otherwise. A launch's FLOPs count the causal
(query, key) pairs it covers: 4 x heads x head_dim per pair, keys pos0 + t + 1 for global and min(window, pos0 + t + 1)
for sliding-window layers. Shares are of the summed kernel time (busy GPU time), not of the wall clock.
"""
import json
import sqlite3
import sys
from pathlib import Path

CHUNK = 2048
PEAK_TFLOPS = 165.2  # RTX 4090 FP16 tensor core with FP32 accumulate, dense (from memory, to be checked)


def kernels(db):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute("SELECT k.start, k.end, s.value FROM CUPTI_ACTIVITY_KIND_KERNEL k JOIN StringIds s ON k.shortName = s.id "
                       "ORDER BY k.start").fetchall()
    con.close()
    return [(name, (end - start) / 1e6) for start, end, name in rows]  # ms


def pairs(pos0, n, window):
    if not window:
        return n * pos0 + n * (n + 1) // 2
    full = sum(min(window, pos0 + t + 1) for t in range(n))
    return full


def analyse(db, config, length, kv8=False):
    cfg = json.loads(Path(config).read_text())
    t = cfg.get("text_config", cfg)
    layers, local, window = t["num_hidden_layers"], set(t["local_layer_ids"]), t["sliding_window_size"]
    heads, hd = t["num_attention_heads"], t["head_dim"]
    ks = kernels(db)
    total = sum(d for _, d in ks)
    attn = [d for name, d in ks if name.startswith("astral_ink_attn_prefill")]
    names = sorted({name for name, _ in ks if name.startswith("astral_ink_attn_prefill")})
    nchunks = -(-length // CHUNK)
    if not attn or len(attn) % nchunks or (len(attn) // nchunks) % layers:
        sys.exit(f"{len(attn)} prefill attention launches do not split into {nchunks} chunks of whole layer stacks ({layers})")
    per = len(attn) // nchunks
    g = {"global": [0.0, 0.0], "swa": [0.0, 0.0]}
    chunk = {"global": [], "swa": []}
    for c in range(nchunks):
        pos0, n = c * CHUNK, min(CHUNK, length - c * CHUNK)
        cm = {"global": 0.0, "swa": 0.0}
        for i in range(per):
            d = attn[c * per + i]
            kind = "swa" if (i % layers) in local else "global"
            g[kind][0] += d
            g[kind][1] += 4.0 * heads * hd * pairs(pos0, n, window if kind == "swa" else 0)
            cm[kind] += d
        for kind in cm:
            chunk[kind].append(cm[kind])
    by = {}
    for name, d in ks:
        by.setdefault(name, [0, 0.0])
        by[name][0] += 1
        by[name][1] += d
    top = sorted(by.items(), key=lambda x: -x[1][1])[:12]
    out = {"length": length, "kv8": kv8, "kernels": len(ks), "kernel_ms": round(total, 1), "attention_kernels": names,
           "launches_per_chunk": per, "chunks": nchunks}
    for kind in ("global", "swa"):
        ms, fl = g[kind]
        out[kind] = {"ms": round(ms, 1), "share": round(ms / total, 4), "tflops": round(fl / (ms / 1e3) / 1e12, 1) if ms else None,
                     "peak_fraction": round(fl / (ms / 1e3) / 1e12 / PEAK_TFLOPS, 3) if ms else None}
    # first / last chunks (the last, possibly partial chunk is left out when there are more than two); a correct
    # global / SWA split makes the global time grow with the chunk index while the SWA time stays flat
    k = max(1, nchunks // 16)
    full = list(range(nchunks - 1)) if nchunks > 2 else list(range(nchunks))
    for kind in ("global", "swa"):
        first = sum(chunk[kind][i] for i in full[:k]) / k
        last = sum(chunk[kind][i] for i in full[-k:]) / k
        out[kind]["chunk_ms_first_last"] = [round(first, 3), round(last, 3)]
        out[kind]["growth"] = round(last / first, 2) if first else None
    out["top"] = [[name, n, round(ms, 1), round(ms / total, 4)] for name, (n, ms) in top]
    return out


def decide(sdir):
    rule = json.loads((Path(__file__).resolve().parent / "k22a_s0_contract.json").read_text())["rule"]
    s = {}
    for f in sorted(Path(sdir).glob("summary_*.json")):
        x = json.loads(f.read_text())
        s[x["length"]] = x
    lines = []
    for L, x in sorted(s.items()):
        lines.append(f"{L}{' KV8' if x['kv8'] else ''}: kernel {x['kernel_ms']} ms; global attention {x['global']['ms']} ms "
                     f"({100 * x['global']['share']:.1f}%, {x['global']['tflops']} TFLOP/s, {100 * x['global']['peak_fraction']:.0f}% of peak); "
                     f"SWA attention {x['swa']['ms']} ms ({100 * x['swa']['share']:.1f}%, {x['swa']['tflops']} TFLOP/s); "
                     f"per chunk first / last: global {x['global']['chunk_ms_first_last']} ms (x{x['global']['growth']}), "
                     f"SWA {x['swa']['chunk_ms_first_last']} ms (x{x['swa']['growth']})")
    key = s.get(rule["length"])
    if key is None:
        lines.append(f"K22-A step 0: INCOMPLETE (no {rule['length']} summary)")
        print("\n".join(lines))
        return 1
    share = key["global"]["share"] + key["swa"]["share"]
    if not (key["global"]["growth"] and key["swa"]["growth"] and key["global"]["growth"] > 2 * key["swa"]["growth"]):
        lines.append("K22-A step 0: INCONCLUSIVE (global time does not grow over the chunks relative to SWA; launch-to-layer mapping wrong)")
        print("\n".join(lines))
        return 1
    go = key["global"]["share"] >= rule["min_global_share"] and key["global"]["peak_fraction"] <= rule["max_peak_fraction"]
    lines.append(f"rule at {rule['length']}: global share {key['global']['share']:.4f} >= {rule['min_global_share']} and peak fraction "
                 f"{key['global']['peak_fraction']} <= {rule['max_peak_fraction']} -> {'step 1 GO' if go else 'step 1 NO_BENEFIT'}"
                 f" (all prefill attention {100 * share:.1f}%)")
    print("\n".join(lines))
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "analyse":
        print(json.dumps(analyse(sys.argv[2], sys.argv[3], int(sys.argv[4]), len(sys.argv) > 5 and sys.argv[5] == "KV8"), indent=1))
        return 0
    if cmd == "decide":
        return decide(sys.argv[2])
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
