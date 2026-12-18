#!/usr/bin/env bash
# Queue 2026-12-06a (v3.0.196): Q4-11 step 2, which target tensor the DFlash2 draft reads, on real weights (contract:
# docs/07_tasks.md, Q4-11 row, v3.0.196). F = fork $2 (attention-input dump, qwen4-draft-ab).
#   R. Q4-08's three prompts with F as queue 2026-12-05f ran them (teacher, 32 greedy steps): logits, layers, stepwise
#      and teacher-layer files must have the same sha256 as runs/q4/gpu_20261205T071812Z (the tap hook is bit-neutral);
#   G. three chat prompts (scratch/q4ab_prompts.py): one trace, then 192 greedy steps; ids = prompt + generated;
#   D. each id list dumped at layers 19-21, 23-25, 27-29, 31-33, 35-37 (--tmax 128): every L(l).in must equal L(l-1).out
#      byte for byte, no run may fail or write a non-finite value;
#   A. qwen4-draft-ab per prompt from the first generated position, every anchor (CPU, nice 10).
# Verdict by the rule frozen in 07, from the strict check q4_06a_check.py (scratch/ copy); the dump and R f32 files are
# deleted only after it says PASS and its receipt is on disk (sha256 kept). RESULT line, then QUEUE_DONE.
# v3.0.198: this tail replaces the one that ran as queue 2026-12-06a (package f3b5009), whose inline verdict pooled each
# arm over the prompts that had it and deleted the f32 files whatever the verdict; that run is re-checked strictly.
# usage (from $LAB): setsid bash scratch/queue_20261206a.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206a"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; DR="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; TK="$LAB/scratch/q4tok/tokenizer.json"; CK="$LAB/scratch/q4_06a_check.py"
LAYERS=19,20,21,23,24,25,27,28,29,31,32,33,35,36,37
for x in "$F"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$RD/p1.ids" "$TK" "$DR/model.safetensors" "$CK"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16)"
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
"$PY" -I "$LAB/scratch/q4ab_prompts.py" "$TK" "$Q" > "$Q/prompts.out" 2>&1 || { log "prompts failed: $(tail -1 "$Q/prompts.out")"; log "RESULT not run"; exit 1; }
g before
rcs=0
for p in p1 p2 p3; do
  gpu_idle "R $p"
  timeout 2400 "$F" qwen4-gpu "$M" "$Q/r_$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids" > "$Q/r_$p.log" 2>&1; c=$?
  log "R $p rc=$c: $(tail -1 "$Q/r_$p.log")"; [ $c = 0 ] || rcs=1
  g "r_$p"
done
for p in a1 a2 a3; do
  gpu_idle "G $p"
  timeout 2400 "$F" qwen4-gpu "$M" "$Q/g_$p" --generate 192 @"$Q/$p.ids" > "$Q/g_$p.log" 2>&1; c=$?
  log "G $p rc=$c: $(tail -1 "$Q/g_$p.log")"; [ $c = 0 ] || { rcs=1; continue; }
  g "g_$p"
  "$PY" -I -c 'import json,sys; q,p=sys.argv[1:3]; ids=open(f"{q}/{p}.ids").read().split(); gen=json.load(open(f"{q}/g_{p}.json"))["generate"]["ids"]; open(f"{q}/{p}.full.ids","w").write(" ".join(ids+[str(x) for x in gen])+"\n"); print(len(ids), len(gen))' "$Q" "$p" > "$Q/$p.n" || { rcs=1; continue; }
  rm -f "$Q/g_$p.logits.f32" "$Q/g_$p.layers.f32" "$Q/g_$p.stepwise.f32"
  read -r P NG < "$Q/$p.n"
  gpu_idle "D $p"
  timeout 2400 "$F" qwen4-gpu "$M" "$Q/d_$p" --dump-layers $LAYERS @"$Q/$p.full.ids" > "$Q/d_$p.log" 2>&1; c=$?
  log "D $p rc=$c ($P prompt + $NG generated): $(tail -1 "$Q/d_$p.log")"; [ $c = 0 ] || { rcs=1; continue; }
  g "d_$p"
  nice -n 10 timeout 5400 "$F" qwen4-draft-ab "$M" "$DR" "$Q/d_$p" "$Q/ab_$p.json" --first "$P" @"$Q/$p.full.ids" > "$Q/ab_$p.log" 2>&1; c=$?
  log "A $p rc=$c: $(grep -c 'mean accepted' "$Q/ab_$p.log") arms; $(tail -1 "$Q/ab_$p.log")"; [ $c = 0 ] || rcs=1
done
"$PY" -I - "$Q" "$R8" "$rcs" "$LAYERS" <<'E' > "$Q/s2.out" 2>&1
import hashlib, json, os, sys
q, r8, rcs, layers = sys.argv[1], sys.argv[2], sys.argv[3], [int(x) for x in sys.argv[4].split(",")]
def sha(p):
    if not os.path.exists(p):
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()
res = {"rcs": rcs, "r": {}, "r_sha": {}, "d": {}}
for p in ("p1", "p2", "p3"):
    for e in ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32"):
        a, b = sha(os.path.join(q, "r_%s.%s" % (p, e))), sha(os.path.join(r8, "%s.%s" % (p, e)))
        res["r_sha"]["%s.%s" % (p, e)] = [a, b]
        res["r"]["%s.%s" % (p, e)] = a is not None and a == b
for p in ("a1", "a2", "a3"):
    pre = os.path.join(q, "d_" + p)
    files = {"L%d.%s" % (l, k): sha("%s.L%d.%s.f32" % (pre, l, k)) for l in layers for k in ("in", "out", "attn_in")}
    chain = {"L%d.in==L%d.out" % (l, l - 1): files["L%d.in" % l] is not None and files["L%d.in" % l] == files["L%d.out" % (l - 1)] for l in layers if l - 1 in layers}
    try:
        with open(pre + ".json") as f:
            nf = json.load(f)["nonfinite"]
    except (OSError, ValueError, KeyError) as e:
        nf = repr(e)
    res["d"][p] = {"sha256": files, "chain": chain, "nonfinite": nf}
tmp = os.path.join(q, "s2.json.tmp")
with open(tmp, "w") as f:
    json.dump(res, f, indent=1)
    f.flush()
    os.fsync(f.fileno())
os.replace(tmp, os.path.join(q, "s2.json"))
print("s2.json written")
E
# The verdict is the strict check's alone (every prompt, every arm, counts recomputed from the paths), and the raw files
# go only after it says PASS and both receipts are on disk; on FAIL, a crash or a missing receipt they stay for inspection.
"$PY" -I "$CK" "$Q" --ref "$R8" --out "$Q/s2_check.json" > "$Q/s2_check.out" 2>&1; cc=$?
V=$(tail -1 "$Q/s2_check.out"); { [ "$cc" = 0 ] && [ "$V" = PASS ]; } || V=FAIL
sync
log "S2 strict check rc=$cc: $V ($(tail -1 "$Q/s2.out"))"
if [ "$V" = PASS ] && [ -s "$Q/s2.json" ] && [ -s "$Q/s2_check.json" ]; then
  rm -f "$Q"/d_a?.L*.f32 "$Q"/r_p?.*.f32
  log "dump and R f32 files deleted after the PASS (sha256 in s2.json)"
else
  log "dump and R f32 files kept (strict check $V)"
fi
g after
log "RESULT Q4-11 step 2 verdict $V"
log "QUEUE_DONE"
