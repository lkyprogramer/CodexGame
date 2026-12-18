#!/usr/bin/env bash
# Q4-17Q pre-download (no GPU): one first file of ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF @44ffdcf via hf-mirror (the 4090
# does not reach huggingface.co), plus the README and the four allocation lists. Sizes and sha256 from the Hub API at that
# revision; the file keeps a .part name until both match. Waits for another q4_qm_dl.sh to end (one download at a time).
# usage (from $LAB): (setsid bash scratch/q4_qm_dl.sh IQ3_S|IQ3_XXS > /dev/null 2>&1 < /dev/null &)
set -u
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
V=${1:?variant}
case $V in
  IQ3_S) n=16613949728; want=4177fa7433d4f4d98a079d2520ae85316151ed883b2a2f2fd1ab05d18c2d73c6 ;;
  IQ3_XXS) n=15537914144; want=6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033 ;;
  *) echo "variant: IQ3_S or IQ3_XXS" >&2; exit 1 ;;
esac
D="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf"; mkdir -p "$D/tensor-allocation"
U="https://hf-mirror.com/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/resolve/44ffdcf79f095f919c39039aec829d7591813fe9"
log() { echo "$(date -u +%FT%TZ) $*" >> "$D/DL_STATUS"; }
for _ in $(seq 1 360); do pgrep -f "scratch/dl_ista[.]sh" > /dev/null || break; sleep 30; done
exec 9> "$D/.dl.lock"; flock 9
[ -f "$D/README.md" ] || curl -sfL --retry 3 -o "$D/README.md" "$U/README.md"
for a in IQ3_S IQ3_XXS IQ2_S Q2_K_XL; do
  t="$D/tensor-allocation/Qwen4-35B-A3B-GSQ-RCO-$a.rco-allocation.txt"; [ -s "$t" ] || curl -sfL --retry 3 -o "$t" "$U/tensor-allocation/$(basename "$t")"
done
f="Qwen4-35B-A3B-GSQ-RCO-$V-00001-of-00002.gguf"
[ -f "$D/$f" ] && { log "$f present"; exit 0; }
df -B1 --output=avail "$MODELS" | tail -1 | awk -v n="$n" '{ exit !($1 > n + 40e9) }' || { log "less than the file + 40 GB free: not downloading $f"; exit 1; }
log "start $f"
for i in 1 2 3 4 5 6; do
  ionice -c3 nice -n 19 curl -sfL -C - --retry 5 --limit-rate 60M -o "$D/$f.part" "$U/$f" && break
  log "curl attempt $i rc=$?"; sleep 30
done
s=$(stat -c %s "$D/$f.part" 2>/dev/null || echo 0)
[ "$s" = "$n" ] || { log "size $s, want $n"; exit 1; }
h=$(ionice -c3 nice -n 19 sha256sum "$D/$f.part" | cut -d' ' -f1)
[ "$h" = "$want" ] || { log "sha256 $h, want $want"; exit 1; }
mv "$D/$f.part" "$D/$f" && log "DONE $f sha256 ok"
