#!/usr/bin/env bash
# Queue 2026-12-06a (v3.0.196): Q4-11 step 2, which target tensor the DFlash2 draft reads, on real weights (contract:
# docs/07_tasks.md, Q4-11 row, v3.0.196). F = fork $2 (attention-input dump, qwen4-draft-ab).
#   R. Q4-08's three prompts with F as queue 2026-12-05f ran them (teacher, 32 greedy steps): logits, layers, stepwise
#      and teacher-layer files must have the same sha256 as runs/q4/gpu_20261205T071812Z (the tap hook is bit-neutral);
#   G. three chat prompts (scratch/q4ab_prompts.py): one trace, then 192 greedy steps; ids = prompt + generated;
#   D. each id list dumped at layers 19-21, 23-25, 27-29, 31-33, 35-37 (--tmax 128): every L(l).in must equal L(l-1).out
#      byte for byte, no run may fail or write a non-finite value;
#   A. qwen4-draft-ab per prompt from the first generated position, every anchor (CPU, nice 10).
# Verdict by the rule frozen in 07; the dump f32 files are deleted after (sha256 kept). RESULT line, then QUEUE_DONE.
# usage (from $LAB): setsid bash scratch/queue_20261206a.sh <package commit> <F commit, full>
set -u
source "$HOME/inkling-lab-v3/env.sh" >/dev/null 2>&1
Q="$LAB/runs/queue_20261206a"; [ -e "$Q" ] && { echo "queue dir exists" >&2; exit 1; }; mkdir -p "$Q"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$Q/STATUS"; }
PC=${1:?package commit}; FC=${2:?F commit}
F="$LAB/runs/q4/bin/astral-q4-${FC:0:8}"
R8="$LAB/runs/q4/gpu_20261205T071812Z"; RD="$LAB/runs/q4/refd_20261204T222613Z"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"; DR="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
PY="$LAB/venv-convert/bin/python"; TK="$LAB/scratch/q4tok/tokenizer.json"
LAYERS=19,20,21,23,24,25,27,28,29,31,32,33,35,36,37
for x in "$F"; do [ -x "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
for x in "$R8/p1.logits.f32" "$RD/p1.ids" "$TK" "$DR/model.safetensors"; do [ -s "$x" ] || { log "missing $x"; log "RESULT not run"; exit 1; }; done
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
res = {"rcs": rcs, "r": {}, "d": {}, "a": {}, "pooled": {}}
r_ok = True
for p in ("p1", "p2", "p3"):
    for e in ("logits.f32", "layers.f32", "stepwise.f32", "teacher.layers.f32"):
        a, b = sha(os.path.join(q, "r_%s.%s" % (p, e))), sha(os.path.join(r8, "%s.%s" % (p, e)))
        res["r"]["%s.%s" % (p, e)] = a is not None and a == b
        r_ok &= a is not None and a == b
d_ok, pooled = True, {}
for p in ("a1", "a2", "a3"):
    pre = os.path.join(q, "d_" + p)
    files = {"L%d.%s" % (l, k): sha("%s.L%d.%s.f32" % (pre, l, k)) for l in layers for k in ("in", "out", "attn_in")}
    chain = {"L%d.in==L%d.out" % (l, l - 1): files["L%d.in" % l] is not None and files["L%d.in" % l] == files["L%d.out" % (l - 1)] for l in layers if l - 1 in layers}
    try:
        nf = json.load(open(pre + ".json"))["nonfinite"]
    except (OSError, ValueError, KeyError) as e:
        nf = repr(e)
    res["d"][p] = {"sha256": files, "chain": chain, "nonfinite": nf}
    d_ok &= all(chain.values()) and nf == 0 and all(v is not None for v in files.values())
    try:
        ab = json.load(open(os.path.join(q, "ab_%s.json" % p)))
    except (OSError, ValueError) as e:
        res["a"][p] = repr(e)
        continue
    arms = {a["arm"]: a for a in ab["arms"]}
    res["a"][p] = {n: {"config_layer_ids": a["config_layer_ids"], "visits": a["visits"], "mean_accepted": a["mean_accepted"], "hist": a["hist"], "anchors": len(a["accepted"])} for n, a in arms.items()}
    res["a"][p]["best"] = max(arms, key=lambda n: arms[n]["mean_accepted"])
    for n, a in arms.items():
        s = pooled.setdefault(n, [0, 0, [0] * len(a["hist"])])
        s[0] += sum(a["accepted"]); s[1] += len(a["accepted"])
        s[2] = [x + y for x, y in zip(s[2], a["hist"])]
res["pooled"] = {n: {"mean_accepted": s[0] / s[1], "tokens_per_round": 1 + s[0] / s[1], "anchors": s[1], "hist": s[2]} for n, s in pooled.items() if s[1]}
pm = {n: v["mean_accepted"] for n, v in res["pooled"].items()}
a_ok = len(res["a"]) == 3 and all(isinstance(v, dict) and v.get("best") == "next_attn_input" for v in res["a"].values())
nx = pm.get("next_attn_input", 0.0)
margin = nx - max([v for n, v in pm.items() if n != "next_attn_input"] or [0.0])
a_ok &= nx >= 1.5 and margin >= 0.5 and len(pm) == 4
res["checks"] = {"R_bit_neutral": r_ok, "D_dumps": d_ok, "A_next_attn_input_best_each": a_ok, "pooled_next": nx, "pooled_margin": margin}
res["verdict"] = "PASS" if (rcs == "0" and r_ok and d_ok and a_ok) else "FAIL"
json.dump(res, open(os.path.join(q, "s2.json"), "w"), indent=1)
print(res["verdict"], json.dumps(res["checks"]), json.dumps(pm))
E
log "S2 $(tail -1 "$Q/s2.out")"
rm -f "$Q"/d_a?.L*.f32 "$Q"/r_p?.*.f32
log "dump and R f32 files deleted (sha256 in s2.json)"
g after
log "RESULT Q4-11 step 2 verdict $(head -c 4 "$Q/s2.out")"
log "QUEUE_DONE"
