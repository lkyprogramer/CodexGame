#!/usr/bin/env bash
# Queue 2026-12-05f (v3.0.194): LQ-F01, the visit executor, bit for bit against its parent (contract: docs/07_tasks.md,
# LQ row, v3.0.194). F = fork $2 (the session runs ExecutionPlan visits), B0 = fork $3 (its parent, the layer loop).
#   A. Q4-08's three prompts with F, as queue 2026-12-05d ran them with B0 (teacher, 32 greedy steps): logits, layers,
#      stepwise and teacher-layer files must have the same sha256 as B0's (runs/q4/gpu_20261205T071812Z), and the json
#      reports the same values apart from timings and the plan fingerprint;
#   B. the Q4-09b prompt (6144 ids) dumped at layers 1, 3, 39 with --tmax 128 and --tmax 1, by B0 and by F: every
#      in / out / kept file of F must have the same sha256 as B0's;
#   C. F reports the trunk plan fingerprint of qwen4-inspect (76204551c81776dc).
# PASS when every run exits 0 and A-C hold; then the dump f32 files are deleted (sha256 stay in f01.json).
# Waits for queue 2026-12-05e; stops if it stopped on the driver guard. RESULT line, then QUEUE_DONE.
# usage (from $LAB): setsid bash scratch/queue_20261205f.sh <package commit> <F commit, full> <B0 commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261205f"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}; BC=${3:?B0 commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"; B0="$LAB/runs/q4/bin/astral-q4-${BC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; R9B="$LAB/runs/q4/q409b_20261205T061526Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; PY="$LAB/venv-convert/bin/python"
for x in "$F" "$B0"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$R9B/ids.txt" "$RD/p1.ids"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
log "package $PC; F $FC $(sha256sum "$F" | cut -c1-16); B0 $BC $(sha256sum "$B0" | cut -c1-16)"
while pgrep -f '^bash scratch/queue_20261205e[.]sh' > /dev/null; do sleep 60; done
grep -q 'guard rc=3' "$LAB/runs/queue_20261205e/STATUS" 2>/dev/null && { log "queue e stopped on the driver guard"; exit 3; }
log "queue e: $(grep ' RESULT ' "$LAB/runs/queue_20261205e/STATUS" | tail -1)"
gpu_idle() { local used; used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1); [ "$used" -lt 1024 ] || { log "GPU busy before $1: $used MiB used"; log "RESULT not run"; exit 1; }; }
g() { guard > "$Q/guard_$1.txt" 2>&1 || { log "guard rc=3 at $1"; exit 3; }; }
cd "$LAB" || exit 1
g before
rcs=0
for p in p1 p2 p3; do
  gpu_idle "$p"
  timeout 2400 "$F" qwen4-gpu "$M" "$Q/$p" --teacher "$RD/$p" --generate 32 @"$RD/$p.ids" > "$Q/$p.log" 2>&1; c=$?
  log "A $p rc=$c: $(tail -1 "$Q/$p.log")"; [ $c = 0 ] || rcs=1
  g "$p"
done
cp "$R9B/ids.txt" "$Q/ids.txt" || exit 1
for T in 128 1; do
  for who in b0 f; do
    x=$F; [ $who = b0 ] && x=$B0
    gpu_idle "$who t$T"
    timeout 3600 "$x" qwen4-gpu "$M" "$Q/${who}_t$T" --capacity 6144 --dump-layers 1,3,39 --tmax $T @"$Q/ids.txt" > "$Q/${who}_t$T.log" 2>&1; c=$?
    log "B $who t$T rc=$c: $(tail -1 "$Q/${who}_t$T.log")"; [ $c = 0 ] || rcs=1
    g "${who}_t$T"
  done
done
"$PY" -I - "$Q" "$R8" "$rcs" <<'E' > "$Q/f01.out" 2>&1
import hashlib, json, os, sys
q, r8, rcs = sys.argv[1], sys.argv[2], sys.argv[3]
def sha(p):
    if not os.path.exists(p):
        return None
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()
def strip(d):
    if isinstance(d, dict):
        return {k: strip(v) for k, v in d.items() if "second" not in k and "fingerprint" not in k}
    if isinstance(d, list):
        return [strip(v) for v in d]
    return d
res = {"a": {}, "b": {}, "c": {}}
ok = rcs == "0"
for p in ("p1", "p2", "p3"):
    for e in ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32"):
        a, b = sha(os.path.join(q, "%s.%s" % (p, e))), sha(os.path.join(r8, "%s.%s" % (p, e)))
        res["a"]["%s.%s" % (p, e)] = {"f": a, "b0": b, "same": a is not None and a == b}
        ok &= a is not None and a == b
    try:
        jf, jb = json.load(open(os.path.join(q, p + ".json"))), json.load(open(os.path.join(r8, p + ".json")))
        same = strip(jf) == strip(jb)
        res["c"][p] = jf.get("plan_fingerprint")
    except (OSError, ValueError) as e:
        same, res["c"][p] = False, repr(e)
    res["a"][p + ".json"] = {"same_apart_from_timings": same}
    ok &= same and res["c"][p] == "76204551c81776dc"
for t in (128, 1):
    for l in (1, 3, 39):
        for e in ("in.f32", "out.f32") + (("kept.u32",) if l % 4 == 3 else ()):
            a, b = sha(os.path.join(q, "f_t%d.L%d.%s" % (t, l, e))), sha(os.path.join(q, "b0_t%d.L%d.%s" % (t, l, e)))
            res["b"]["t%d.L%d.%s" % (t, l, e)] = {"f": a, "b0": b, "same": a is not None and a == b}
            ok &= a is not None and a == b
res["report_t1_equals_t128"] = {k: sha(os.path.join(q, "f_t1.L%s" % k)) == sha(os.path.join(q, "f_t128.L%s" % k)) for k in ("1.in.f32", "1.out.f32", "3.out.f32", "39.out.f32", "39.kept.u32")}
res["runs_rc0"], res["verdict"] = rcs == "0", "PASS" if ok else "FAIL"
json.dump(res, open(os.path.join(q, "f01.json"), "w"), indent=1)
bad = [k for s in ("a", "b") for k, v in res[s].items() if not v.get("same", v.get("same_apart_from_timings"))]
print("differ:", bad[:12], "fingerprints:", res["c"], "t1==t128:", res["report_t1_equals_t128"])
print("verdict", res["verdict"])
E
V=$(tail -1 "$Q/f01.out"); log "F01 $(head -1 "$Q/f01.out")"
[ "$V" = "verdict PASS" ] && { rm -f "$Q"/*_t*.L*.f32; log "PASS: dump f32 files deleted"; }
g after
log "RESULT F01 $V"
log QUEUE_DONE
