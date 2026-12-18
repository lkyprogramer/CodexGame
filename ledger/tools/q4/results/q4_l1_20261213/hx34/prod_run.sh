#!/bin/sh
# Qwen4-35B-A3B production (2026-12-13, CodexGame lab v3.0.416): the v3.0.406 deployment (HX28 PASS, Q4-16 PASS v3.0.415) behind the
# openclaw nginx proxy (port 28343 -> 127.0.0.1:18343). Binary: Astral fork q4-m0 4dfa4c4 (copy in ./bin, sha256 in IDENTITY.json).
# 2026-12-14 (v3.0.426, HX34 PASS): fork aa15285 + ASTRAL_Q4_ROUTER_FUSE=2 (router GEMV, top k and quantize in one launch) and
# ASTRAL_Q4_AHEAD_V=16 (overrides the AHEAD_V=0 above) with ASTRAL_Q4_AHEAD_VMAX=3 (L2 read-ahead for verify launches of at most
# 3 tokens); same output bits. Rollback: cp bin/astral.ae8b9426 bin/astral; cp run.sh.pre-hx34-20261214 run.sh;
# cp IDENTITY.json.pre-hx34-20261214 IDENTITY.json; restart.
# 2026-12-13 (v3.0.425, HX31 EQ1/EQ2 PASS + HX33 PASS): fork ae8b942 + ASTRAL_Q4_IQ_DQ=1 (B class: IQ3 routed experts with int8
# activations at up to 8 tokens). Rollback: cp bin/astral.74b45fe7 bin/astral; cp run.sh.pre-hx31-20261213 run.sh;
# cp IDENTITY.json.pre-hx31-20261213 IDENTITY.json; restart.
# 2026-12-13 (v3.0.424, HX30 PASS): fork 74b45fe + ASTRAL_Q4_PAR=1 (independent layer work on a second lane, same bits): decode
# about 3% faster. Rollback: cp bin/astral.c5e0b319 bin/astral; cp run.sh.pre-hx30-20261213 run.sh; cp IDENTITY.json.pre-hx30-20261213
# IDENTITY.json; restart.
# 2026-12-13 (v3.0.423, HX29 PASS): fork c5e0b31 + IQ_MRX, TOPK_SEG, DRAFT_ATTN2 (same output bits) and DRAFT_VOCAB (the draft
# scores 65,569 LM head rows; output unchanged): decode about 10-20% faster. Rollback: cp bin/astral.4dfa4c4c bin/astral;
# cp run.sh.pre-hx29-20261213 run.sh; cp IDENTITY.json.pre-hx29-20261213 IDENTITY.json; restart.
# 2026-12-13 (v3.0.418): 4dfa4c4 adds usage.prompt_tokens_details.cached_tokens. Rollback: cp bin/astral.a82adce6 bin/astral; restart.
# 2026-12-13 (v3.0.417, Q4-22): + ASTRAL_Q4_PARK=3400 (conversations parked on the device: the pi main session survives subagent
# requests) and ASTRAL_CLAMP_MAX_TOKENS=1. Rollback: cp bin/astral.805bf505 bin/astral; cp run.sh.pre-park-20261213 run.sh; restart.
# Weights stay in the lab tree (/home/hhtele/inkling-lab-v3/models; do not delete): RadixArk NVFP4 dir (dense Q8_0 at load) + ISTA
# GSQ-RCO IQ3_S experts + Swift attention overlay + DFlash2 draft (Q8_0).
# Rollback to Strata: cp /home/hhtele/strata-0.2.3/run-iq3_xxs.sh.pre-qwen4-20261213 /home/hhtele/strata-0.2.3/run-iq3_xxs.sh
#   then sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
set -e
P=/home/hhtele/qwen4-prod
MODELS=/home/hhtele/inkling-lab-v3/models
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
OV="$MODELS/qwen4/swift-attn-overlay@b4be5d4"
cd "$P"
for v in $(env | sed -n 's/^\(ASTRAL_[A-Z0-9_]*\)=.*/\1/p'); do unset "$v"; done
export CUDA_MODULE_LOADING=EAGER
export ASTRAL_P1_PREFILL=all ASTRAL_Q4_DENSE=q8 ASTRAL_Q4_KV=fp8 ASTRAL_Q4_EXPERTS_GGUF="$IQ" ASTRAL_Q4_DENSE_MMA=f16 ASTRAL_Q8_WARP_ROWS=4 \
  ASTRAL_Q4_AHEAD=16 ASTRAL_Q4_AHEAD_V=0 ASTRAL_Q4_FAST_SMALL=1 ASTRAL_Q4_AHEAD_UP=1 ASTRAL_Q4_GRAPH=2
export ASTRAL_Q4_ATTN_MMA=1 ASTRAL_Q4_HC_MMA=1 ASTRAL_Q4_P1_ROUTER=1 ASTRAL_Q4_IDX_MMA=1 ASTRAL_GDN_R8=1 ASTRAL_Q4_GEMM_L=1 \
  ASTRAL_Q4_MOE_NOREP=1 ASTRAL_Q4_HC_FUSE=1 ASTRAL_Q4_BF16_L=1 ASTRAL_Q4_HC_IRMS=1 ASTRAL_Q4_PF_OVERLAP=1
export ASTRAL_Q4_DENSE_S8=1 ASTRAL_Q4_IQ_S8=1 ASTRAL_Q4_TOPK2=1 ASTRAL_Q4_IQ_T128=1 ASTRAL_Q4_BF16_M=1 ASTRAL_Q4_ATTN_NS=4 ASTRAL_Q4_SWQ8=1 \
  ASTRAL_Q4_SCRATCH_ALIAS=1 ASTRAL_Q4_TMAX=4096
export ASTRAL_Q4_IQ_RAW=1 ASTRAL_Q4_S8_SC=1 ASTRAL_GDN_R8V=1 ASTRAL_Q4_ATTN_KV1=1 ASTRAL_Q4_HC_MIX2=1 ASTRAL_Q4_HC_LAZY=1 ASTRAL_Q4_IQ_W8=1 \
  ASTRAL_Q4_PREQ=1 ASTRAL_Q4_IQ_SWQ=1 ASTRAL_Q4_COMB_INJ=1 ASTRAL_Q4_QX_SHARE=1 ASTRAL_Q4_MIX_Q=1 ASTRAL_Q4_S8_LW=1 ASTRAL_Q4_IDX_G=1 \
  ASTRAL_Q4_TOPK3=1 ASTRAL_Q4_IQ_LB=1 ASTRAL_Q4_ATTN_VT=3 ASTRAL_Q4_BF16_MW=1
export ASTRAL_Q4_ARENA=1 ASTRAL_Q4_DRAFT=q8 ASTRAL_Q4_DRAFT_FLOOR=0.35
export ASTRAL_Q4_REUSE=1 ASTRAL_Q4_REUSE_CK=8192 ASTRAL_Q4_TOK_CACHE=1 ASTRAL_Q4_DFEED_TAIL=1 ASTRAL_Q4_TOK_PAR=1 ASTRAL_Q4_REUSE_TAIL=2 \
  ASTRAL_Q4_GPU_SAMPLE=1 ASTRAL_Q4_SPEC_SAMPLE=1 ASTRAL_Q4_PLE_WARM=1 ASTRAL_Q4_TOK_PAR_MIN=16384 ASTRAL_Q4_TOK_PREFIX=1 \
  ASTRAL_Q4_REUSE_END=256 ASTRAL_Q4_PF_NL0=1 ASTRAL_Q4_REUSE_END_IN=1 ASTRAL_Q4_REUSE_END_IN_MIN=65536 ASTRAL_Q4_DFEED_LAST=1
export ASTRAL_Q4_OVERLAY="$OV" ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1
export ASTRAL_REQUEST_LOG="$P/logs/requests.jsonl"
export ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1
export ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB="$P/draft_vocab_freq64k.txt"
export ASTRAL_Q4_PAR=1
export ASTRAL_Q4_IQ_DQ=1
export ASTRAL_Q4_ROUTER_FUSE=2
export ASTRAL_Q4_AHEAD_V=16
export ASTRAL_Q4_AHEAD_VMAX=3
exec "$P/bin/astral" serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --host 127.0.0.1 --port 18343 --name openclaw/Qwen4-35B-A3B
