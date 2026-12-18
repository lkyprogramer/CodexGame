#!/usr/bin/env bash
# Queue 2026-12-05e (v3.0.193): closes M1 (contracts: docs/07_tasks.md, Q4-10 row, v3.0.193).
#   1. waits for queue 2026-12-05d; its RESULT line must report Q4-08 3/3 PASS and Q4-09 PASS on the repaired build;
#   2. Q4-10c, Inkling regression of the M1 candidate: main $3 merged with fork $2 (git merge-tree --write-tree, no
#      commit and no identity needed; the merged tree id is the identity), checked out in the worktree src/m1c with
#      read-tree, built under nice; astral selftest; prefill logits
#      (dump-final-logits on the XM-01 manifests: f16 2048 / 4097 / 32768 / 65536, kv8 65537 / 130944 / 200704)
#      byte-identical to the main executable's (d94cf6f9, src/astral/target/release/astral);
#   3. Q4-10b (tools/q4/q4_10b_run.sh) with the repaired q4-m0 binary.
# Tools come from the lab package at commit $1 ($LAB/pkg_<commit>). Needs an idle GPU after queue d. QUEUE_DONE only
# says the queue ended; the outcome is the RESULT line.
# usage (from $LAB): setsid bash scratch/queue_20261205e.sh <package commit> <fork commit, full> <main commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261205e"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?fork commit}; MC=${3:?main commit}
P="$LAB/pkg_$PC"; B="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; MAIN="$LAB/src/astral/target/release/astral"
MAINSHA=d94cf6f9c86c0bd6e8a14239aef5ac54f962fd785d7b6bbf6157144492705a96
A1="$MODELS/unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf"
for f in q4_10b_run.sh q4_10b.py q4_09.py; do [ -f "$P/tools/q4/$f" ] || { log "missing $f in $P"; log "RESULT not run"; exit 1; }; done
[ -x "$B" ] || { log "missing $B"; log "RESULT not run"; exit 1; }
[ "$(sha256sum "$MAIN" | cut -c1-64)" = "$MAINSHA" ] || { log "main executable is not d94cf6f9"; log "RESULT not run"; exit 1; }
log "package $PC, fork $FC, main $MC"
while pgrep -f '^bash scratch/queue_20261205d[.]sh' > /dev/null; do sleep 60; done
D=$(grep ' RESULT ' "$LAB/runs/queue_20261205d/STATUS" | tail -1)
log "queue d: $D"
case "$D" in *"Q4-08 3/3 verdict PASS; Q4-09 verdict PASS"*) ;; *) log "RESULT not run (queue d did not pass)"; exit 1;; esac
cd "$LAB" || exit 1
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }

# --- Q4-10c: merged candidate ---
W="$LAB/src/m1c"
[ -d "$W" ] || git -C src/astral worktree add -q --detach "$W" "$MC" || { log "worktree failed"; log "RESULT not run"; exit 1; }
TREE=$(git -C "$W" merge-tree --write-tree "$MC" "$FC" 2> "$Q/merge.log") || { log "merge of $FC into $MC has conflicts: $(head -3 "$Q/merge.log") $TREE"; log "RESULT not run"; exit 1; }
git -C "$W" reset -q --hard && git -C "$W" clean -fdq && git -C "$W" checkout -q --detach "$MC" && git -C "$W" read-tree -u --reset "$TREE" \
  && [ "$(git -C "$W" write-tree)" = "$TREE" ] || { log "checkout of the merged tree $TREE failed"; log "RESULT not run"; exit 1; }
log "merged tree $TREE (main $MC + $FC, not committed)"
export CARGO_TARGET_DIR="$LAB/build/m1c-target" ASTRAL_CUDA_ARCHS=89 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" CUDA_PATH="$LAB/toolchains/cuda-12.8" PATH="$LAB/toolchains/cuda-12.8/bin:$PATH"
(cd "$W" && nice -n 19 cargo build --release -j 2 -p astral-cli) > "$Q/build.log" 2>&1 || { log "build failed: $(grep -m1 -E '^error' "$Q/build.log")"; log "RESULT Q4-10c FAIL (build); Q4-10b not run"; exit 1; }
MB="$LAB/runs/q4/bin/astral-m1c-${TREE:0:8}"; cp -p "$CARGO_TARGET_DIR/release/astral" "$MB" || exit 1
log "built merged tree: $(sha256sum "$MB" | cut -c1-64)"
guard > "$Q/guard0.txt" 2>&1 || { log "guard rc=3"; exit 3; }
gpu_idle selftest
"$MB" selftest > "$Q/selftest.out" 2>&1; src=$?
log "selftest rc=$src $(tail -1 "$Q/selftest.out")"
guard > "$Q/guard_selftest.txt" 2>&1 || { log "guard rc=3 after selftest"; exit 3; }
"$LAB/venv/bin/python" -I - "$LAB/runs/t17/inputs/ids.json" "$Q" <<'E'
import json, sys
ids = json.load(open(sys.argv[1]))
def line(name, lens, n):
    return name + "\t" + ",".join(map(str, lens)) + "\t" + " ".join(map(str, ids[:n]))
open(sys.argv[2] + "/m_f16.tsv", "w").write(line("f16", [2048, 4097, 32768, 65536], 65536) + "\n")
open(sys.argv[2] + "/m_kv8.tsv", "w").write(line("kv8", [65537, 130944, 200704], 200704) + "\n")
E
U=(env -u ASTRAL_F16ACC -u ASTRAL_ATTN_F16ACC -u ASTRAL_ATTN_QK -u ASTRAL_ATTN_Q -u ASTRAL_KV8 -u ASTRAL_TMAX -u ASTRAL_Q8_GROUP -u ASTRAL_Q8_MMA4 -u ASTRAL_Q8_MMA4_MIN -u ASTRAL_SAMPLE)
idv=""
for mode in f16 kv8; do
  m=X=1; [ $mode = kv8 ] && m=ASTRAL_KV8=1
  for a in main m1c; do
    b=$MAIN; [ $a = m1c ] && b=$MB
    gpu_idle "logits $mode $a"
    mkdir -p "$Q/as_${mode}_$a"
    "${U[@]}" $m ASTRAL_DUMP_KINDS=prefill timeout 1200 "$b" dump-final-logits "$A1" "$Q/m_${mode}.tsv" "$Q/as_${mode}_$a" > "$Q/as_${mode}_$a.log" 2>&1
    log "logits $mode $a rc=$?"
  done
  n=0; bad=0
  for f in "$Q/as_${mode}_main"/*.f32; do [ -e "$f" ] || continue; n=$((n + 1)); cmp -s "$f" "$Q/as_${mode}_m1c/$(basename "$f")" || bad=$((bad + 1)); done
  log "ident $mode: $n files, $bad differ"; idv="$idv $mode:$n/$bad"
done
guard > "$Q/guard_logits.txt" 2>&1 || { log "guard rc=3 after logits"; exit 3; }
find "$Q" -mindepth 2 -maxdepth 2 -path "$Q/as_*" -name '*.f32' -delete; rmdir "$Q"/as_f16_* "$Q"/as_kv8_* 2>/dev/null
V10C=FAIL
[ $src = 0 ] && grep -q '^.* ident f16: 4 files, 0 differ$' "$Q/STATUS" && grep -q '^.* ident kv8: 3 files, 0 differ$' "$Q/STATUS" && V10C=PASS
log "Q4-10c $V10C (selftest rc=$src;$idv)"

# --- Q4-10b ---
gpu_idle Q4-10b
bash "$P/tools/q4/q4_10b_run.sh" "$B" "$FC" > "$Q/q410b.log" 2>&1; c=$?
R=$(cat "$LAB/runs/q4/LATEST_Q410B" 2>/dev/null); log "Q4-10b rc=$c $(tail -1 "$R/STATUS" 2>/dev/null)"
[ $c = 3 ] && { log "guard rc=3: stopped"; exit 3; }
V10B=$(tail -1 "$R/cmp.out" 2>/dev/null || echo none)
guard > "$Q/guard_end.txt" 2>&1; log "guard rc=$?"
log "RESULT Q4-10c $V10C; Q4-10b $V10B"
log QUEUE_DONE
