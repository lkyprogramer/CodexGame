#!/usr/bin/env bash
# Q4-21 step 10 (exploration only, no verdict): the full P1 prefill set at tmax 4096 (binary ba6f4a3c, no draft): ATTN_MMA, HC_MMA,
# P1_ROUTER, IDX_MMA, GDN_R8, GEMM_L, MOE_NOREP. T: plain prefill ms of doc 32,768 / 131,072 / 204,800 (x2, peak memory);
# A: nsys kernel attribution of the 32,768 and 204,800 prefills, as q4_pf_attr.sh's A part.
# usage (from $LAB): (setsid bash scratch/q4_pf_attr3.sh > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/pf_attr3"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
F="$LAB/runs/q4/bin/astral-q4-ba6f4a3c"; QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
while pgrep -f "q4_(nr|gl)_smok[e].sh" > /dev/null; do sleep 30; done
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_V ASTRAL_Q4_AHEAD_MB ASTRAL_Q8_WARP_ROWS ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_Q4_HC_Q8 ASTRAL_GEMV_NARROW ASTRAL_GEMV_ILP ASTRAL_Q4_FAST_SMALL ASTRAL_Q4_AHEAD_UP ASTRAL_Q4_GRAPH ASTRAL_Q4_ATTN_MMA ASTRAL_Q4_HC_MMA ASTRAL_Q4_P1_ROUTER ASTRAL_Q4_IDX_MMA ASTRAL_GDN_R8 ASTRAL_Q4_GEMM_L ASTRAL_Q4_MOE_NOREP
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF=$IQ ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=4096 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2 ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 ASTRAL_Q4_MOE_NOREP=1"
free_ok() { [ "$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)" -lt 1024 ]; }
g before
for r in 1 2; do for f in "$QG/doc_32768.ids" "$QG/doc_131072.ids" "$QG/doc_204800.ids"; do
  n=$(basename "$f" .ids); free_ok || { log "T $n GPU busy"; continue; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/T_${n}_$r.mem" 2>/dev/null & S=$!
  env $E timeout 1800 "$F" qwen4-spec "$M" none "$Q/T_${n}_$r" --n 2 --capacity 206848 --tmax 4096 @"$f" > "$Q/T_${n}_$r.log" 2>&1
  c=$?; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "T $n $r rc=$c peak $(sort -n "$Q/T_${n}_$r.mem" | tail -1) MiB: $(grep -E '^qwen4-spec' "$Q/T_${n}_$r.log" | tail -1 | cut -c1-150)"; g "T_${n}_$r"
done; done
for f in "$QG/doc_32768.ids" "$QG/doc_204800.ids"; do
  n=$(basename "$f" .ids); free_ok || { log "A $n GPU busy"; continue; }
  nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -lms 200 > "$Q/A_$n.mem" 2>/dev/null & S=$!
  env $E timeout 3600 nsys profile --trace=cuda --sample=none --cpuctxsw=none --export=sqlite --force-overwrite true -o "$Q/A_$n" "$F" qwen4-spec "$M" none "$Q/A_$n" --n 2 --capacity 206848 --tmax 4096 @"$f" > "$Q/A_$n.log" 2>&1
  c=$?; kill $S 2>/dev/null; wait $S 2>/dev/null
  log "A $n rc=$c peak $(sort -n "$Q/A_$n.mem" | tail -1) MiB: $(grep -E '^qwen4-spec' "$Q/A_$n.log" | tail -1 | cut -c1-150)"; g "A_$n"
  rm -f "$Q/A_$n.nsys-rep"
done
g after
python3 -IB - "$Q" > "$Q/attr.txt" 2>&1 <<'PY'
import glob, json, os, re, sqlite3, sys
q = sys.argv[1]
for p in sorted(glob.glob(os.path.join(q, "T_*.json"))):
    j = json.load(open(p)); pl = j.get("plain") or {}
    m = re.match(r"T_doc_(\d+)_(\d)", os.path.basename(p))
    n = int(m.group(1)); ms = pl.get("prefill_ms", 0)
    print("T %7d r%s prefill %9.0f ms  %6.0f tok/s" % (n, m.group(2), ms, n / ms * 1e3 if ms else 0))
def cat(name):
    for c, pat in (("moe_mma", r"gemm_(iq|nvfp4|mx|q4)|mma5|moe_sort|moe_scatter|moe_gather|moe_combine"), ("dense_mma", r"gemm_(q8|bf16|f16)|tf32"),
                   ("gdn", r"gdn|conv_silu|conv_state|gated_norm"), ("attn", r"attn"), ("indexer", r"idx_"), ("hc", r"hc_|rms_groups"),
                   ("router", r"router|rep_rows|swiglu"), ("gemv", r"gemv"), ("ple", r"ple|fp8_rows")):
        if re.search(pat, name): return c
    return "other"
for n in ("doc_32768", "doc_204800"):
    p = os.path.join(q, "A_%s.sqlite" % n)
    if not os.path.exists(p): print(n, "MISSING"); continue
    c = sqlite3.connect(p)
    rows = c.execute("""select s.value, count(*), sum(k.end-k.start) from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.shortName = s.id group by s.value""").fetchall()
    tot = sum(r[2] for r in rows); ra = c.execute("select min(start), max(end) from CUPTI_ACTIVITY_KIND_KERNEL").fetchone()
    print("== A", n, "kernels %d, kernel ms %.0f, span ms %.0f" % (sum(r[1] for r in rows), tot / 1e6, (ra[1] - ra[0]) / 1e6))
    cs = {}
    for name, cnt, s in rows: cs[cat(name)] = cs.get(cat(name), 0) + s
    for k, v in sorted(cs.items(), key=lambda x: -x[1]): print("  %-10s %8.0f ms %5.1f%%" % (k, v / 1e6, v / tot * 100))
    for name, cnt, s in sorted(rows, key=lambda r: -r[2])[:30]:
        print("  %-36s %-9s calls %7d total %8.1f ms avg %8.1f us" % (name[:36], cat(name), cnt, s / 1e6, s / cnt / 1e3))
PY
log "PF_ATTR_DONE"
