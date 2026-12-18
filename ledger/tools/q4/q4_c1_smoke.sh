#!/usr/bin/env bash
# C1 smoke (exploration only, no verdict): h5 vs h5 + ASTRAL_Q4_HC_Q8=1 (HC down / inject stacks in Q8_0). F = fork $2.
#   P   plain a1 (--n 256) and 65,536 (--n 256), draft none
#   S   spec a1 a2 a3 l (--n 512) x2 rounds, 65,536 and 204,800 (--n 256)
#   E   xm-score E1 / lb / lb200 with HC_Q8, NLL vs R0 (q4_nll_compare.py) and vs H5's hf
# usage (from $LAB): (setsid bash scratch/q4_c1_smoke.sh <package commit> <F commit, full> > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/q4/c1_smoke"; [ -e "$Q" ] && { echo "dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; F0="$LAB/runs/q4/bin/astral-q4-94122c59"
QG="$LAB/runs/queue_20261207g"; R="$LAB/runs/q4/q417f_smoke"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
cd "$LAB" || exit 1
log "package $PC; F $FC; starting"
git -C src/astral fetch -q "$LAB/scratch/q4r_c1.bundle" +q4-m0:refs/heads/q4-m0; sleep 2
bash scratch/q4_precheck.sh "$LAB/scratch/q4r_c1.bundle" "$FC" "$Q/precheck" > "$Q/precheck.out" 2>&1
log "precheck rc=$?: $(grep -E '^(fmt|clippy|diag)' "$Q/precheck/precheck.txt" 2>/dev/null | tr '\n' ' ')"
bash scratch/safe_io.sh || { log "timing phase: not building"; exit 1; }
B() { CARGO_TARGET_DIR="$LAB/build/q4m0-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" \
      CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH" nice -n 19 "$@"; }
( cd src/q4m0 && [ "$(git rev-parse HEAD)" = "$FC" ] && B cargo build --release -j 2 -p astral-cli > "$Q/build.log" 2>&1 \
    && cp -p "$LAB/build/q4m0-target/release/astral" "$F" ) || { log "build failed (build.log)"; exit 1; }
log "built $(sha256sum "$F" | cut -c1-16)"
t0=$(date +%s); ionice -c3 nice -n 19 cat "$M"/*.safetensors "$IQ" > /dev/null; log "page cache: read in $(( $(date +%s) - t0 )) s"
export CUDA_MODULE_LOADING=EAGER
unset ASTRAL_SHARED_ROWS ASTRAL_STATE_COMMIT ASTRAL_GPU_GREEDY ASTRAL_MOE_GROUP ASTRAL_MOE_SORT ASTRAL_P1_PREFILL ASTRAL_HC_TILE ASTRAL_Q4_DENSE ASTRAL_Q4_KV ASTRAL_Q4_TMAX ASTRAL_Q4_PROFILE ASTRAL_Q4_DENSE_KEEP ASTRAL_Q4_ARENA ASTRAL_Q4_DRAFT ASTRAL_SPEC_LOG ASTRAL_SAMPLE ASTRAL_Q4_IDX_ROWS ASTRAL_Q4_SPARSE_G ASTRAL_GDN_TWOPASS ASTRAL_Q4_DENSE_MMA ASTRAL_Q4_PLE_READERS ASTRAL_Q4_EXPERTS_GGUF ASTRAL_Q4_IQ_MMA ASTRAL_Q4_AHEAD ASTRAL_Q4_AHEAD_MB ASTRAL_Q4_AHEAD_V ASTRAL_Q8_WARP_ROWS ASTRAL_Q4_DRAFT_FLOOR ASTRAL_Q4_REUSE ASTRAL_Q4_HC_Q8
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
E="ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_ARENA=1 ASTRAL_Q4_EXPERTS_GGUF=$IQ"
run() {  # tag, stem, binary, extra env, astral words...
  local tag=$1 stem=$2 bin=$3 xe=$4 used c; shift 4
  used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1)
  [ "$used" -lt 1024 ] || { log "$tag rc=98: GPU busy ($used MiB used)"; return; }
  env $E $xe timeout 3600 "$bin" "$@" > "$Q/$stem.log" 2>&1; c=$?
  log "$tag rc=$c: $(grep -E '^qwen4-spec|rror' "$Q/$stem.log" | tail -1 | cut -c1-200)"
  g "$stem"
}
X="ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=12 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_DRAFT=q8"
X="ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q4_TMAX=1024 ASTRAL_Q8_WARP_ROWS=4 ASTRAL_Q4_AHEAD=12 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35"
E7="$LAB/runs/queue_20261207e"; H5="$LAB/runs/q4/h5_gate"; PY="$LAB/venv/bin/python"
g before
for v in 0 1; do
  run "P a1 $v" "P_a1_$v" "$F" "$X ASTRAL_Q4_HC_Q8=$v" qwen4-spec "$M" none "$Q/P_a1_$v" --n 256 --tmax 1024 @"$QG/a1.ids"
  run "P 65536 $v" "P_L_$v" "$F" "$X ASTRAL_Q4_HC_Q8=$v" qwen4-spec "$M" none "$Q/P_L_$v" --n 256 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
done
for r in 1 2; do for v in 0 1; do
  for p in a1 a2 a3 l; do run "S $p $v $r" "S_${p}_${v}_$r" "$F" "$X ASTRAL_Q4_HC_Q8=$v" qwen4-spec "$M" "$D" "$Q/S_${p}_${v}_$r" --n 512 --tmax 1024 @"$QG/$p.ids"; done
done; done
for v in 0 1; do
  run "S 65536 $v" "S_L_$v" "$F" "$X ASTRAL_Q4_HC_Q8=$v" qwen4-spec "$M" "$D" "$Q/S_L_$v" --n 256 --capacity 67584 --tmax 1024 @"$R/doc_65536.ids"
  run "S 204800 $v" "S_SL_$v" "$F" "$X ASTRAL_Q4_HC_Q8=$v" qwen4-spec "$M" "$D" "$Q/S_SL_$v" --n 256 --capacity 206848 --tmax 1024 @"$QG/doc_204800.ids"
done
( export ASTRAL_Q4_PROFILE=P0 XM_ENGINE=astral XM_MODEL=qwen4-35b-a3b/radixark-nvfp4 XM_PROFILE=qwen4/astral/P0 XM_MODEL_ID=qwen4-35b-a3b/radixark-nvfp4 \
    XM_ENGINE_COMMIT="$FC" XM_BINARY_SHA256="$(sha256sum "$F" | cut -d' ' -f1)" \
    XM_ASSET_SHA256=b3251d9a02dbf8b02fafffc9debc92ee461a46841d4d5330f7834834cdd9aedf \
    XM_TOKENIZER_SHA256=acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e
  run "E E1" E_c1 "$F" "$X ASTRAL_Q4_HC_Q8=1" xm-score "$M" "$E7/e1.jobs.jsonl" "$Q/E_c1.jsonl"
  run "E N" N_c1 "$F" "$X ASTRAL_Q4_HC_Q8=1" xm-score "$M" "$E7/lb.jsonl" "$Q/N_c1.jsonl"
  run "E N200" N200_c1 "$F" "$X ASTRAL_Q4_HC_Q8=1" xm-score "$M" "$E7/lb200.jsonl" "$Q/N200_c1.jsonl" )
for p in "E_k E_c1" "N_k N_c1" "N200_k N200_c1"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$E7/$1.jsonl" "$Q/$2.jsonl" > "$Q/cmp_$2.json" 2> "$Q/cmp_$2.err"; log "cmp $2 rc=$?"
done
for p in "E_hf E_c1" "N_hf N_c1" "N200_hf N200_c1"; do
  set -- $p; nice -n 19 "$PY" -I scratch/q4_nll_compare.py "$H5/$1.jsonl" "$Q/$2.jsonl" > "$Q/cmpH5_$2.json" 2> "$Q/cmpH5_$2.err"; log "cmpH5 $2 rc=$?"
done
g after
python3 -IB - "$Q" > "$Q/cmp.txt" 2>&1 <<'PY'
import itertools, json, os, sys
q = sys.argv[1]
def ld(s):
    try: return json.load(open(os.path.join(q, s)))
    except (OSError, ValueError): return None
for s in ("P_a1", "P_L"):
    a, b = ld(s + "_0.json"), ld(s + "_1.json")
    if not a or not b: print(s, "MISSING"); continue
    ms = lambda j: j["plain"]["decode_ms"] / j["plain"]["steps"]
    same = sum(1 for _ in itertools.takewhile(lambda x: x[0] == x[1], zip(a["plain"]["tokens"], b["plain"]["tokens"])))
    print("%-8s plain_ms %.3f -> %.3f (%+.1f%%) common prefix %d/%d" % (s, ms(a), ms(b), (ms(b) / ms(a) - 1) * 100, same, len(a["plain"]["tokens"])))
for s in ["S_%s_%%s_%d" % (p, r) for r in (1, 2) for p in ("a1", "a2", "a3", "l")] + ["S_L_%s", "S_SL_%s"]:
    a, b = ld(s % "0" + ".json"), ld(s % "1" + ".json")
    if not a or not b: print(s, "MISSING"); continue
    ms = lambda j: j["spec"]["decode_ms"] / (len(j["spec"]["tokens"]) - 1)
    print("%-12s spec_ms %.3f -> %.3f (%+.1f%%) rounds %d -> %d equal_to_plain %s %s" % (s % "x", ms(a), ms(b), (ms(b) / ms(a) - 1) * 100, len(a["spec"]["rounds"]), len(b["spec"]["rounds"]), a["spec"]["equal_to_plain"], b["spec"]["equal_to_plain"]))
for pre in ("cmp_", "cmpH5_"):
    for s in ("E_c1", "N_c1", "N200_c1"):
        j = ld(pre + s + ".json")
        if not j or j.get("errors"): print(pre + s, "MISSING", j and j.get("errors")); continue
        r = j["result"]
        print(pre + s, "pooled %.5f" % r["pooled_ratio"], "ci95 %s" % r.get("pooled_ci95"), "groups", ", ".join("%s %.5f" % (k, v["ratio"]) for k, v in r["groups"].items()))
PY
log "cmp: $(tr '\n' ';' < "$Q/cmp.txt" | cut -c1-600)"
log "SMOKE_DONE"
