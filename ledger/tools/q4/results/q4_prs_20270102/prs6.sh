#!/usr/bin/env bash
# rules_prs5.txt (1) to (5). usage: prs6.sh <commit>
source "$HOME/inkling-lab-v3/env.sh" > /dev/null 2>&1
cd "$LAB" || exit 1; H=$1; V=${H:0:8}; [ "$(cat runs/q4/.gpu-maintenance/owner)" = r29 ] || { echo "not mine"; exit 1; }
guard > runs/q4/conc/prs5.guard0.txt 2>&1 || { echo "GUARD STOP"; exit 3; }
(cd runs/q4/r29/gate/src && cp crates/api/src/qwen4chat.rs /tmp/r29_qwen4chat.rs && cat ../../realtok.rs >> crates/api/src/qwen4chat.rs
 export CUDA_VISIBLE_DEVICES="" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=4 NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" ASTRAL_CUDA_ARCHS=89 CARGO_TARGET_DIR=$LAB/build/ci-gate QTOK=$(realpath $LAB/models/qwen4/qwen-qwen4-35b-a3b@849378c/tokenizer-compat/tokenizer.json) ITOK=$(realpath $LAB/models/inkling-native/tokenizer.json)
 P=$(sed -n 's/^name = "\(.*\)"/\1/p' crates/api/Cargo.toml | head -1)
 nice -n 19 cargo test -p $P --lib realtok -- --nocapture > ../realtok.txt 2>&1; r=$?; cp /tmp/r29_qwen4chat.rs crates/api/src/qwen4chat.rs; rm /tmp/r29_qwen4chat.rs; grep -E 'REALTOK|panicked|^error|test result' ../realtok.txt; exit $r) || { echo "REALTOK FAIL"; exit 1; }
mkdir -p runs/q4/r29/prs5; rsync -a --delete --exclude target runs/q4/r29/gate/src/ runs/q4/r29/prs5/src/ 2>/dev/null || { rm -rf runs/q4/r29/prs5/src; cp -a runs/q4/r29/gate/src runs/q4/r29/prs5/src; }
bash runs/q4/r29/build.sh prs5 $H > runs/q4/r29/prs5/build.txt 2>&1; tail -1 runs/q4/r29/prs5/build.txt
N=astral-q4-$V; cp -p runs/q4/r29/prs5/rel/release/astral runs/q4/bin/$N || { tail -20 runs/q4/r29/prs5/build.txt; exit 1; }
S=$(sha256sum runs/q4/bin/$N | cut -c1-16); echo "$N $S"
bash scratch/conc/qxs.sh $N $S; r=$?; echo "selftest rc $r: $(tail -1 runs/q4/conc/qxs/$N/selftest.txt)"; [ $r = 0 ] || exit $r
A=runs/q4/bin/astral-q4-7e6a0ecf; P=runs/q4/bin/$N; D=runs/q4/conc/prs5_pre_$V
RUNSH=$LAB/runs/q4/r29/run.preset3.sh bash scratch/conc/gate1.prs3.sh prs5_pre_$V "A1|$A||pi" "P1|$P||check,prs2,pi" "P2|$P||pi" "A2|$A||pi" > /dev/null; r=$?; [ $r = 0 ] || { tail -5 $D/STATUS; exit $r; }
for x in "A1 A2" "P1 P2" "A1 P1" "A2 P2"; do python3 -IB scratch/gov/same.py $D pi $x | grep same; python3 -IB scratch/n24/cmp.py $D pi $x | grep ' / '; done > runs/q4/conc/prs5_$V.txt
for x in check prs2; do echo "== $x $(grep -c PASS $D/P1_$x.txt) PASS"; grep -iE 'FAIL|Traceback' $D/P1_$x.txt; done >> runs/q4/conc/prs5_$V.txt; grep -E 'panic|least|rc=' $D/STATUS | cut -c1-150 >> runs/q4/conc/prs5_$V.txt
guard > runs/q4/conc/prs5.guard1.txt 2>&1 || { echo "GUARD STOP"; exit 3; }
cat runs/q4/conc/prs5_$V.txt; echo PRS6_DONE
