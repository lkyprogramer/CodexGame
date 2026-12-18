# DMTP 草稿模型前向规格（Qwen4-35B-A3B，SGLang PR #55468 @ af9c2053）

> v3.0.224 存档：由子代理只读整理，主代理核对了其中引用的引擎符号存在。Q4-13D 暂缓（见 [dmtp-review.md](dmtp-review.md) 第 6 节），重开时以此为 D0 的 CPU 参考依据；文中的 OPEN 项先行确认。

目的：让工程师不读 Python 即可写出独立的 CPU float64 参考实现（Rust）。只覆盖文本、greedy 路径；采样路径只在必要处提一句。

## 0. 约定

标记：**[F]** = 在所引源码中直接观察到；**[I]** = 基于证据的推断（所依赖的文件不在下载源码内或需跨文件拼接）；**[OPEN-n]** = 未决问题，见第 8 节。

源码缩写（均在 dmtp_src_1796567513116/ 下）：
- D = pr55468_models__dflash.py.txt，Q = pr55468_models__qwen4_exp.py.txt，M = pr55468_speculative__dmtp_worker.py.txt
- W = pr55468_speculative__dflash_worker_v2.py.txt，U = pr55468_speculative__dflash_utils.py.txt，S = pr55468_speculative__spec_info.py.txt
- fork:xxx = Sylvan820/sglang-dmtp main 22dd0b18 的对应 fork_* 文件（仅作交叉核对）
- Rust 路径相对 q4wt/crates/model/src/qwen4/
- 行号写作 D:L1209-1281。

记号：S=4（HC 流数），H=2048，R=256（HC lowrank），B=8（block 行数），nh=16，nkv=2，d=256（head_dim），rot=64（RoPE 维数），G=128（conv 组数，每组 16 通道），K=2（conv taps），V=248320。
p = 当前已提交长度（target 已算过 KV/特征的 token 数 = batch.seq_lens）。行号 t∈[0,8)。

关键配置（hf_config.json）：architectures=DFlash2DraftModel；5 层，layer_types=[sliding×4, full]；is_causal=false；sliding_window=2049，dflash_config.swa_window_size=2048；rope_theta=1e7，partial_rotary_factor=0.25，mrope_section=[11,11,10]，mrope_interleaved=true，rope_is_neox_style=true；mask_token_id=248280；target_layer_ids=[0,10,20,30,39]，target_hidden_source=post_next_hc_mix；use_hc，hc_count=4，hc_lowrank=256，hc_per_branch_norm=true，use_final_hc_mixer=true，has_final_layernorm=false；zero_centered_gamma 全为 true；use_attn_output_gate=true；clip_attn_output=null，clip_mlp_output=1000；conv_kernel_size=2，conv_group_size=16；selector_rank=256，selector_top_k=16；mtp_t1_residual_type=frozen_t1_lowrank_rmsnorm，rank 256，eps 1e-6，norm 非零中心。

入口：S:L327-338 在 dflash_config.mtp_t1_residual=true 时选 DMTPWorkerV2（DFlashWorkerV2 子类，M:L78）。M._validate_draft（M:L136-170）强制 [A, T1, MASK×6] 布局且 --speculative-num-draft-tokens 8。

## 1. 每轮输入

### 1.1 Block 布局与位置
- [F] block_ids 先全部填 mask id，row0 = bonus token（即 anchor A），W:L3264-3265；row1 由 M._fill_draft_block 写成每请求保存的 T1，M:L244-251（调用点 W:L3282）。
- 布局：[A, T1, M, M, M, M, M, M]，M = 248280（config 给出的 id 直接使用，W:L1791-1813；HF 仓库只有 config.json 与 model.safetensors，无 mask_embedding.pt，故 W:L1709-1724 不生效 [I]）。注意与 RadixArk DFlash2 的 248077 不同。
- [F] 位置：positions = prefix_lens + block_pos_offsets，prefix_lens = batch.seq_lens（W:L3224, L3266-3270）。block_pos_offsets 来自 build_block_pos_offsets(length=8)（W:L717，函数体不在源码内）[I] = arange(8)。即第 t 行位置 = p + t（绝对 1-D 位置）。A 在 p，T1 在 p+1，MASK 在 p+2..p+7。
- MRoPE：[F] PR 把 1-D positions 直接传给草稿（W:L3298, L3353-3363 → D:L1577-1618 → DFlashAttention.forward D:L601）。文本输入下 MRoPE 三个分量相同，交错 MRoPE 退化为普通 partial NeoX RoPE（见 3.4）[I]。fork 在有 forward_batch.mrope_positions 时改用 target 的 mrope 位置（fork:models__dflash L1080-1086），只影响多模态输入 [OPEN-6]。

### 1.2 T1 的产生（greedy）
- [F] M._propose_t1（M:L347-374）：mixer = MTP 模型的 hyper_connection_mixer；head_hidden = mixer.mix(mtp_hidden)[0]；(candidate_ids, logits) = candidate_topk(head_hidden, target lm_head, 16)（D:L252-322）；greedy 时 choice = argmax(logits)（M:L355, L361-366）→ T1 = top-1 候选 = 全词表 argmax(lm_head·head_hidden)（并列规则见 [OPEN-3]）。
- mtp_hidden = MTP 块（target 的原生 MTP 层）在"预测 T1 的那一行"的输出 HC 流（8192 宽，因为 mixer 吃 S·H）[I]。该行的输入 = (target 在位置 p−1 的最后一层输出流, embed(A))，预测位置 p+1。详见第 6 节。
- 同一时刻算出并按请求槽保存：T1、16 个候选 id、q（greedy 为 one-hot）、T1 残差（第 4 节），M:L367-374，缓冲 M:L213-224。

### 1.3 Target 特征（context）
- [F] target 前向输出的 hidden_states = cat(aux[5×2048=10240], HC 流[8192])，当 capture_hc_with_aux=true（Q:L2637-2640，M:L102）。M._split_target_hidden 前 10240 列给草稿 context，后 8192 列给 MTP（M:L236-242，_aux_width M:L103-105）。
- 五个特征，按 target_layer_ids 顺序拼接（fc 输入列 [0:2048]=L0, [2048:4096]=L10, …, [8192:10240]=L39）[I：AuxHiddenStateList 按捕获顺序拼接，类本体不在源码内；fork 按层序 append、最后 append final mix，fork:qwen4_exp L2226-2262, L2295-2300，OPEN-11]。
- L∈{0,10,20,30}（"post_next_hc_mix"）：取第 L+1 层 attention 子层的 HC 读出 mixed = layers[L+1].attn_hyper_connection.mix(streams)[0]，2048 宽；streams = 第 L 层完成后的流，若第 L+1 层是 PLE 层则先加上该层 PLE embedding（Q:_attn_mix L1905-1917；捕获点在 attn_boundary.prepare 之后 Q:L1968-1984）。fork 的同一规则：在 i 层且 (i−1)∈ids 时把 _attn_mix 的 mixed 写入 sink（fork:qwen4_exp L1736-1752, L2226-2233）。
- L=39（最后一层）："capture id num_layers"：Q.set_dflash_layers_to_capture 若 40∈ids 则 capture_final_mix=true，其余 id 交给父类（Q:L2334-2340）；最终 mixer 输出（即喂给 lm_head 的 2048 向量）被捕获（Q:L2489-2496）。PR 描述原文："Capture id num_layers captures the final stream mix, which is the 'post next HC mix' of the last layer"。
- [I] config id → capture id 的 +1 平移发生在 model runner（不在源码内）；依据：只有平移后 39 才会变成 40 命中 num_layers 分支，且与 fork 的 (i−1) 规则、引擎 TapStyle::NextAttnInput 一致 [OPEN-4]。
- dtype：target 的 bf16 激活 [I]。fc 前无任何 norm（use_pre_fc_norm=false，pre_fc_norm_units=0；D.project_target_hidden L1509-1535 只做 fc 再 hidden_norm）[F]。
- ctx_j = hidden_norm(fc · feat_j)，fc.weight [2048,10240] 无 bias；hidden_norm 为 GemmaRMSNorm（x·rsqrt(mean(x²)+1e-6)·(1+w)），因为 _hc_draft_config 令 use_gemma_norm = zero_centered_gamma.block_norms = true（D:L1157-1168, L1330-1331, L1450）[F]。

### 1.4 Context 的 K/V 与缓存
- [F] 每层 l：K_l(j) = RoPE_j( k_norm_l( k_proj_l · ctx_j ) )，V_l(j) = v_proj_l · ctx_j。k_norm 按头（256）做 GemmaRMSNorm(1+w)。context 不经过 HC、conv、gate（W:L2397-2441 与 L2566-2608；D.kv_proj_only L621-647，apply_k_norm L649-652，apply_k_rope L654-658；prepare_context_hidden_for_kv 恒等 D:L1504-1507）。HC 草稿禁用 fused 路径（D:L1403），故顺序路径即准。
- [F] 写入一次、跨轮缓存：prefill 后为所有 prompt 位置写（W:L3087-3102）；每次 verify 后只为已提交行写（W:L3753-3779，commit_lens 前缀写入 store_prefix W:L2419-2441）。从不重算。
- [F] 草稿 block 自身的 K/V 也在草稿前向时写到 p..p+7 的槽（save_kv_cache=True，D:L507），verify 后已提交行被 context K/V 覆盖，未提交行下一轮被新 block 覆盖。参考实现中 block K/V 视为临时量即可。
- context 只含位置 [0, p)：A 在 p，尚无 target 特征，只以 block row0 出现。

### 1.5 每层可见的 context 数
- [F] 两类层都是 AttentionType.ENCODER_ONLY（is_causal=false → D:L329-335, L338-363），即 block 内双向。
- [F] sliding 层（0-3）：sliding_window_size = config.sliding_window − 1 = 2048（U:L338-355，"HF sliding windows include the current token; SGLang stores window_left"）。full 层（4）：-1（无窗口）。
- [I] 非因果 + window_left 的精确语义由注意力后端决定（flashinfer / trtllm_mha 源码不在下载内）。按 sglang/flashinfer 的 window_left 语义（kv_pos ≥ q_pos − window_left，无右界）：
  - sliding 层 row t（q_pos = p+t）可见 context j ∈ [max(0, p+t−2048), p)，数量 min(p, 2048−t)；外加全部 8 个 block 行。
  - full 层 row t 可见全部 context [0,p) + 全部 8 个 block 行。
  - Rust 写法：lo = (p + t + 1).saturating_sub(2049)，即用 config.sliding_window=2049，而非 swa_window_size=2048（draft_ref.rs:L434 用的就是 HF 的 sliding_window 语义）。2048 与 2049 不矛盾：2049 含 query 自身，2048 是 query 之前可见的 key 数。
  - 旁证：PR 描述说 flashinfer 与 trtllm_mha 草稿后端 greedy 输出逐 token 一致；fork 的 QSA 路径同样不构造 mask、交给原生 SWA（fork:dmtp_qsa_worker L251-253）。反例：fork 旧导出契约写的是 anchor-relative 窗口（所有行都看 [p−W, p)，fork:mtp_prefix_contract L8-48 的 context_window_boundary="anchor_relative_not_query_relative"；fork:mtp_first_controller L287-309）。两者仅在 p ≥ 2042 时不同 [OPEN-1]。

## 2. 权重张量映射（按前向顺序）

safetensors：121 个张量，全部 BF16，合计 358,857,216 参数（与 README "≈359M" 一致）。无 norm.weight、input_layernorm、post_attention_layernorm、embed_tokens、lm_head（embedding 与 lm_head 借用 target，D:L2106-2108，W:L281-289）。名称直接对应模块（无 "model." 前缀）；q/k/v 堆叠成 qkv_proj，gate/up 堆叠成 gate_up_proj（D.load_weights L1639-1749）；HC/DMTP 草稿缺任何权重即报错（D:L1751-1758）。

| 顺序 | 张量 | 形状 | 用途 |
|---|---|---|---|
| C1 | fc.weight | [2048,10240] | ctx = fc·feat（1.3） |
| C2 | hidden_norm.weight | [2048] | GemmaRMSNorm(1+w)，eps 1e-6 |
| C3 | layers.l.self_attn.k_proj.weight | [512,2048] | context K（同时用于 block） |
| C4 | layers.l.self_attn.k_norm.weight | [256] | 每头 GemmaRMSNorm(1+w)（context 与 block 共用） |
| C5 | layers.l.self_attn.v_proj.weight | [512,2048] | context V（同时用于 block） |
| E1 | （target embed_tokens） | [V,2048] | block 行 embedding |
| E2 | mtp_prefix_conditioner.norm.weight | [2048] | T1 残差的普通 RMSNorm（w，非 1+w） |
| E3 | mtp_prefix_conditioner.down_proj.weight | [256,2048] | W_down |
| E4 | mtp_prefix_conditioner.proj.weight | [2048,256] | W_up |
| Lx1 | layers.l.attn_hc.hc_norm.weight | [8192] | 每流 GemmaRMSNorm(1+w) |
| Lx2 | layers.l.attn_hc.input_mix_weight_down.weight | [256,8192] | HC 门控 down |
| Lx3 | layers.l.attn_hc.input_mix_weight_up.weight | [8192,256] | HC 门控 up |
| Lx4 | layers.l.attn_hc.block_inject_weight.weight | [4,8192] | 每流 inject 系数 |
| Lx5 | layers.l.attention_conv.kernel_projection.weight | [512,2048] | conv 系数，行 = side·(K·G)+tap·G+g |
| Lx6 | layers.l.attention_conv.base_kernel | [2,2,2048] | [side][tap][channel]，原样使用 |
| Lx7 | layers.l.self_attn.q_proj.weight | [4096,2048] | 16 头 × 256 |
| Lx8 | layers.l.self_attn.q_norm.weight | [256] | 每头 GemmaRMSNorm(1+w) |
| Lx9 | (C3,C4,C5) | | block 行的 K/V |
| Lx10 | layers.l.self_attn.output_gate_proj.weight | [4096,2048] | sigmoid 输出门 |
| Lx11 | layers.l.self_attn.o_proj.weight | [2048,4096] | 输出投影 |
| Lx12 | layers.l.mlp_hc.{hc_norm, input_mix_weight_down, input_mix_weight_up, block_inject_weight} | 同 Lx1-4 | MLP 子层 HC |
| Lx13 | layers.l.mlp_conv.{kernel_projection.weight, base_kernel} | 同 Lx5-6 | MLP 子层 conv |
| Lx14 | layers.l.mlp.gate_proj.weight / up_proj.weight | [512,2048] ×2 | SiLU 门控 |
| Lx15 | layers.l.mlp.down_proj.weight | [2048,512] | |
| F1 | hc_mixer.hc_norm.weight | [8192] | 最终 mixer（无 inject） |
| F2 | hc_mixer.input_mix_weight_down.weight | [256,8192] | |
| F3 | hc_mixer.input_mix_weight_up.weight | [8192,256] | |
| F4 | （target lm_head） | [V,2048] | 候选 logits |
| S1 | candidate_selector.hidden_projection.weight | [256,2048] | 选择器隐状态投影 |
| S2 | candidate_selector.predecessor_codebook | [248320,256] | 前驱码本 P |
| S3 | candidate_selector.successor_codebook | [248320,256] | 后继码本 Sc |

每层 22 个张量（l=0..4）。conv_base_kernel_identity_folded=true：PR 直接加载 base_kernel，不再加 1（D:L955-959 只是初始化值，随后被 checkpoint 覆盖）[F]；建议实测 base_kernel[:,0,:] 是否≈1 作为 sanity check [OPEN-12]。

## 3. 草稿前向（逐步）

### 3.1 输入与 HC 展宽
~~~
for t in 0..8: e_t = Emb[block_id_t]                    # target embed_tokens 行，bf16，noise_embed_scale = 1.0 [I, OPEN-7]
e_1 += r_T1                                              # 第 4 节；只加到 row1，且在展宽之前（M:L253-256）
X_t = [e_t | e_t | e_t | e_t]  (8192, stream-major)      # D:L1596-1598 hidden_states.repeat(1, hc_count)
~~~
[F] 与 target 的 _widen_streams 相同（Q:L1896-1903）。

### 3.2 每层结构（l = 0..4）
[F] DFlashHCDecoderLayer.forward / _run_sublayer（D:L1242-1281）；fork 同构（fork:models__dflash L1112-1176）。HC 层没有 input_layernorm / post_attention_layernorm（HC mix 自带归一化）。
~~~
X = sublayer(X, attn_hc, attention_conv, ATTN_l, clip=None)    # clip_attn_output = null
X = sublayer(X, mlp_hc,  mlp_conv,       MLP_l,  clip=1000.0)  # clip_mlp_output = 1000

sublayer(X, hc, conv, block, clip):
  for each row t: (m_t, inj_t) = hc.mix(X_t)          # m_t: 2048, inj_t: 4
  for each row t: c_t = conv.kernel_projection · m_t  # 512 -> reshape [side=2][tap=2][g=128]  (D:L1016-1018)
  u = CONV(m, c, side=0)                               # D.prepare L1001-1022
  o = block(u)                                         # 8 行一起（注意力跨行）
  y = CONV(o, c, side=1)                               # D.finish L1024-1025，系数仍取接收行 t 的 c_t
  if clip: y = clamp(y, -clip, +clip)                  # D:L1251-1252，在 conv finish 之后
  for each row t, stream k: X_t[k] += inj_t[k] * y_t   # hc.combine
~~~

### 3.3 GatedResidual（"gated_residual_simple"，per-branch norm，lowrank 256）
[I] sglang 的 hyperconnection.py 不在下载源码内；草稿用的是与 target 主干同一个 GatedResidual 类、同一组 HyperConnectionConfig 字段（D:L1171-1180 vs Q:L1843-1850, L2372-2381），故以引擎已对齐主干的 reference.rs:GatedResidual::forward（L73-85）为公式源 [OPEN-2]：
~~~
x = X_t 视为 4 段 x_k (各 2048)，γ = hc_norm.weight 同样分 4 段
n_k   = x_k * rsqrt(mean(x_k^2) + 1e-6) * (1 + γ_k)          # 每流单独 RMS，零中心 gamma（hc_norm=true）
a     = silu( (W_down · n) / 4 )                               # W_down = input_mix_weight_down [256,8192]，n 拼回 8192
g     = sigmoid( W_up · a )                                    # W_up = input_mix_weight_up [8192,256]
m[i]  = (1/4) * Σ_k g[k*2048+i] * n_k[i]                       # 子层输入 / mixer 输出
inj_k = 2 * sigmoid( (W_inj · n)_k / 4 )                       # W_inj = block_inject_weight [4,8192]；mixer 无此项
combine: x_k ← x_k + inj_k * y        # 加到未归一化的流上
~~~
hc_prev_mix=false、hc_rmsnorm_bias=false：无跨层 mix 记忆、无 norm bias。

### 3.4 Grouped conv（kernel 2，group size 16）
[F] D._grouped_conv L905-919；DFlashGroupedConv L935-1045。base 为 [side][tap][channel]，系数 = base[side][tap][c] + c_t[side][tap][c div 16]：
~~~
CONV(x, c, side)_t[ch] = Σ_{tap=0}^{min(1,t)} ( base[side][tap][ch] + c_t[side][tap][ch / 16] ) * x_{t-tap}[ch]
~~~
t 为 block 内行号（行索引 mod 8，D:L910-914）；row0 无左邻；不读 context、不跨 block。与 draft_ref.rs:conv（L239-255）逐项一致。

### 3.5 注意力 ATTN_l(u)
[F] DFlashAttention.forward（D:L548-614）+ DFlashHCAttention（D:L1183-1206）；_hc_draft_config 使 q_norm/k_norm 为 GemmaRMSNorm（D:L419-422），因而走 apply_qk_norm + rotary_emb 的非 table 路径（D:L455-461, L590-601）。
~~~
q = W_q · u_t → 16×256;  k = W_k · u_t → 2×256;  v = W_v · u_t → 2×256      # 无 bias
q_h = q_h * rsqrt(mean(q_h^2)+1e-6) * (1 + q_norm)       # 每头
k_h = k_h * rsqrt(mean(k_h^2)+1e-6) * (1 + k_norm)
RoPE(pos = p + t) 作用于每头前 64 维（NeoX 半分：i 与 i+32 配对），后 192 维不变：
  inv_i = 1e7^(-2i/64), i = 0..31;  θ = pos * inv_i
  x'[i]    = x[i]*cosθ - x[i+32]*sinθ
  x'[i+32] = x[i+32]*cosθ + x[i]*sinθ
keys/values = {context j 按 1.5 的可见集} ∪ {block 行 t' = 0..7 全部}
score = (q_h · K_{h div 8}) / 16                         # scaling = head_dim^-0.5，GQA 16/2（每 kv 头服务 8 个 q 头）
w = softmax(score);  out_h = Σ w * V_{h div 8}           # 无 sink、无 v_scale（配置无 attention_sink_bias / attention_value_scale）
gate = sigmoid( W_gate · u_t )   (4096，按 head-major 与 out 逐元素对应)   # output_gate_proj，D:L1200-1206
o_t = W_o · (out ⊙ gate)
~~~
- rot=64 的依据：partial_rotary_factor 0.25 × 256；mrope_section 之和 32 = rot/2；与 target 主干同（config.rs 测试 rotary_dim 64）。文本输入三段位置相同，故交错 MRoPE = 上式普通 RoPE [I]。
- 门控输入是 conv 之后的 u_t（与 q/k/v 同源），不是 HC mix 原值 [F]（D:L612 传入 hidden_states=x=u）。

### 3.6 MLP_l(u)
[F] DFlashMLP（D:L844-902），hidden_act=silu：MLP(u_t) = W_down · ( silu(W_gate·u_t) ⊙ (W_up·u_t) )，中间 512。之后 conv finish → clamp(±1000) → combine。

### 3.7 输出与 logits
- [F] 层后：h_t = hc_mixer.mix(X_t).m（无 inject；无 final norm：norm=None，D:L1399-1403, L1620-1622）。
- [F] 只用 rows 1..6：pred_hidden = hidden[:, 1:-1]（M._tail_lattice L32-44）。row0（A）与 row7（最后一个 MASK）不产 proposal，但作为 key 参与所有行的注意力（双向）。
- [F] logits_t = lm_head · h_t，限制在 org vocab（D._project_candidate_logits L152-185）；top-16（radix_topk，D:L302-309）。unary 变换：float()，output_multiplier=1.0，final_logit_softcapping=None → 恒等（D:L2118-2125；U:L718-722）。
- row t（1..6）预测位置 p+t+1 的 token：row1 → T2，…，row6 → T7。

### 3.8 精度说明
权重全 BF16；sglang 的 RMSNorm/GemmaRMSNorm 在 fp32 算后转回 bf16，GEMM 为 bf16 输入 fp32 累加，候选 logits 为 bf16（lm_head dtype）再转 float，选择器 einsum 在 bf16（D:L1925-1932）。f64 参考不会逐位一致；对拍时 hidden/logits 用容差，token 只在 margin 显著时断言 [OPEN-10]。

## 4. T1 残差（mtp_prefix_conditioner）
~~~
head_hidden = MTP.hyper_connection_mixer.mix(mtp_out_streams)[0]      # 2048，M:L348-349
r_T1 = W_up · ( W_down · RMSNorm_plain(head_hidden) )                   # D.DMTPT1Residual L1284-1292
RMSNorm_plain(x) = x * rsqrt(mean(x^2) + 1e-6) * w,  w = mtp_prefix_conditioner.norm.weight   # 不是 1+w
E(T1) ← E(T1) + r_T1      # 只在 block row1，展宽为 HC 流之前
~~~
- h_mtp 精确指：MTP 层输出 HC 流经 MTP 自己的 head mixer（checkpoint 中 mtp.hyper_connection_mixer）后的 2048 向量 = MTP 的 lm_head 输入。Qwen4 在 mixer 之后没有 final norm（Q:_MixStreams 文档 L1672-1674："no final norm after it"），故"final norm 之前/之后"在此合一 [F 主干 / I MTP：M:L348-352 把 mixer 输出直接送 candidate_topk(lm_head)]。fork 契约同义："T1 embedding requires the H-wide MTP head input, not HC"（fork:dmtp_qsa_contract L139-140, L146-180）。
- eps = mtp_t1_residual_eps = 1e-6；零中心 gamma 被显式拒绝（D:L2092-2105）；无 SiLU（README 与 D:L1291-1292）。
- 计算时机：在上一轮 verify（或 prefill）之后，与 T1 同时算出并按请求槽保存（bf16，M:L219-223, L372-374）；下一轮草稿前向时加到 row1（M:L253-256）。
- 引擎注意：SGLang 的 MTP 对 pre_fc_norm_hidden 取全流单一 RMS（mtp_ref.rs 文档：HNorm::Global 对应 SGLang/vLLM/llama.cpp），复现 PR 应选 HNorm::Global [I, OPEN-5]。

## 5. 候选选择器（rows 1..6，起点 T1）
[F] M._tail_lattice（L32-44）→ CandidateSelector.build_lattice / _score_edges（D:L1977-2003, L1911-1932）→ sample_path greedy 分支（D:L2005-2064，L2043-2048）→ _follow_maps（D:L1936-1942）。
~~~
for e in 0..6 (对应 row e+1):
  cand[e][c], unary[e][c]  = top-16(lm_head · h_{e+1})          # c = 0..15
  g[e] = W_hp · h_{e+1}                                          # hidden_projection [256,2048]，无 bias
  prev[e][p'] = (e == 0) ? T1 : cand[e-1][p']                   # e=0 时对所有 p' 都是 T1
  score[e][p'][c] = unary[e][c] + Σ_r P[prev[e][p']][r] * g[e][r] * Sc[cand[e][c]][r]
greedy:
  i_0 = argmax_c score[0][0][c]
  i_e = argmax_c score[e][i_{e-1}][c]    (e = 1..5)
  T_{e+2} = cand[e][i_e]
draft = [T1, T2, ..., T7]        # M:L287；verify 块 = [A, T1, ..., T7]，位置 p..p+7（W:L3533-3542）
~~~
- 与 RadixArk DFlash2 的差别：起点从 A 换成 T1；只走 6 行（不是 7 行）；row1 的候选预测的是 T2 而非 T1。
- greedy 时 temperatures=1、greedy_mask=1（M._sampling_params L289-298）。CPU 回退用 torch.argmax（并列取首个）；CUDA 走 selector_walk_triton（不在源码内）；候选顺序来自 radix_topk（不在源码内）[OPEN-3]。引擎 draft_ref.rs:top_k 并列取小 id、walk 取首个最大，可作为确定性约定。
- 采样路径（非本规格重点）：T1 的 q 放 slot0，选择器各行的 q 放 slot1..6，用于拒绝采样（M:L258-263, L282-286, L64-75）。

## 6. Verify 之后：MTP 推进、草稿 KV 更新、跨轮状态

### 6.1 Greedy 接受
[F] W._accept_block greedy 分支（L2846-2894）与 _commit_accept（L271-278）：
~~~
tp[i] = argmax(target logits of verify row i), i = 0..7     # row i 在位置 p+i，预测 p+i+1
m = 最长前缀长度使 draft[i+1] == tp[i] 对所有 i < m 成立  (0 ≤ m ≤ 7)   # draft = [A,T1..T7]
commit_len = m + 1;  bonus = tp[m];  out_tokens = [T1..T_m, bonus]
p' = p + m + 1;  下一轮 anchor A' = bonus（位于 p'）
~~~
compute_dflash_correct_drafts_and_bonus 本体不在源码内，上式为其标准语义 [I]；PR 描述的 "per-verify accepted length" 即 commit_len。

### 6.2 草稿 context 更新
[F] verify 前向的 aux 特征（前 10240 列）按 verify 行切开，只把行 0..m（位置 p..p+m，即 A 与已接受的草稿）写成 context K/V（W:L3753-3779，_append_target_hidden_decode L2468-2541 → L2231-2466，commit_lens 前缀写）。公式同 1.3/1.4。由于 target 因果，这些行的特征与"真实提交后再算"完全相同。

### 6.3 MTP 推进与下一轮 T1
- [F] M._after_target_verify（L330-345）：以 next_token_ids = out_tokens、accept_lens = commit_lens、hidden = extra_hidden（verify 各行的 target 最后一层输出 HC 流，8192 宽，Q:L2489, L2508, L2637-2640）调用 EAGLE 一步草稿 worker 的 _draft_extend_for_decode，然后 _propose_t1(next_draft_input.hidden_states)。
- [I] 行配对（eagle_worker_v2.py 不在源码内，依据 out_tokens 定义与 fork:dmtp_qsa_contract.committed_inputs L205-218）：MTP 第 i 行（i = 0..m）输入 = (target 位置 p+i 的输出流, embed(out_tokens[i]))，即 (流@p+i, T_{i+1})，最后一行 i=m 为 (流@p+m, bonus)。MTP KV 写入这 m+1 行。第 m 行的 MTP 输出流 → head mixer → lm_head → T1'（预测位置 p'+1），同时得到 r_T1'。
- [I] prefill：W:L3009-3118 先为所有 prompt 位置写 context K/V，再 M._after_target_prefill（L317-328）→ _draft_extend_for_prefill：MTP 第 i 行 = (流@i, embed(prompt[i+1]))，最后一行用首个生成 token A（fork:dmtp_qsa_contract.shifted_prompt L191-202）；最后一行给出第一轮的 T1。第一轮 p = prompt 长度。
- 引擎 session.rs:feed_mtp（"carry"）是同一配对的延迟版本：提交时只喂到倒数第二对，(流@p+m, bonus) 留到 propose 时作为第一步；数学等价 [I]。

### 6.4 每请求跨轮状态
1. 草稿 KV：每层每个已提交位置的 context K/V（sliding 层只需最近 2048+8 个位置，full 层需全部）。
2. MTP 自身的 KV / QSA 状态（target MTP 层），以及最后一行的 HC 流（引擎的 carry）。
3. T1 状态（M:L213-224）：T1 token、16 个候选 id、q[16]（greedy 为 one-hot）、r_T1[2048]（bf16）。
4. anchor（bonus）与 seq_len p（DFlashDraftInputV2）。
无其他循环状态：conv 只在 block 内，选择器无记忆。

### 6.5 一轮的完整参考流程（greedy）
~~~
已知: p, A, T1, r_T1, 草稿 KV (context [0,p)), MTP 状态
1. block = [A, T1, M×6] @ p..p+7;  E = Emb(block); E[1] += r_T1;  X = widen(E)
2. 5 层 HC 前向（3.2-3.6），每层 attention 读 context K/V（按 1.5 可见集）+ 8 个 block 行
3. h = hc_mixer(X); rows 1..6 → top-16 → 选择器 walk（起点 T1）→ T2..T7
4. target verify [A,T1..T7] @ p..p+7 → tp[0..7], aux 特征, 最后一层 HC 流
5. 接受 m；写 context K/V 行 0..m；MTP 推进行 0..m；从第 m 行得 T1', r_T1'
6. p ← p+m+1;  A ← tp[m];  T1 ← T1';  r_T1 ← r_T1'
~~~

## 7. 与引擎现有代码的对应

"复用"= 数学相同可直接调用；"改"= 结构可复用但需参数化/改动；"新"= 引擎中没有。

| 部分 | 引擎代码（q4wt/crates/model/src/qwen4/） | 结论 |
|---|---|---|
| target 特征 L0/10/20/30 = 第 L+1 层 attention 输入 mix（含 PLE add） | plan.rs TapStyle::NextAttnInput、DraftTaps::tap_layer_ids、TapPoint::AttnInput；session.rs attach_draft / Taps | 复用 |
| target 特征 L39 = 最终 mixer 输出（lm_head 输入） | plan.rs ExecutionPlan::trunk 拒绝 k+1 ≥ n（"must be below the last layer"） | 新：需要 final-mix tap |
| fc + hidden_norm | draft_ref.rs Draft::context；draft.rs GpuDraft::ingest（add_rms_q8） | 改：norm 从 w 改为 1+w（可用 reference.rs rms_norm_groups） |
| context K/V | draft_ref.rs Draft::kv / context_kv / push_context；draft.rs ingest（head_prep） | 改：k_norm 1+w；RoPE 改为 rot=64 |
| RoPE（partial 64，NeoX，θ=1e7） | qsa_ref.rs rope(x, pos, rotary, theta) | 复用（rotary=64；draft_ref 当前传 head_dim） |
| HC mix / inject / 最终 mixer（S=4,H=2048,R=256） | reference.rs GatedResidual::forward、inject、rms_norm_groups；GPU：q4.rms_groups / hc_mix / hc_inject（session.rs mtp_run） | 复用（主干维度相同：config.rs hc_lowrank 256） |
| grouped conv | draft_ref.rs conv | 复用（原样） |
| 注意力核心（GQA、softmax、scale） | draft_ref.rs Draft::attend；draft.rs q4.draft_attn | 改：block 双向（rows[..8] 全可见）、第 4 层无窗口、窗口用 2049、q/k norm 1+w、partial RoPE、加输出门 |
| 输出门 sigmoid | qsa_ref.rs（主干门来自 q_proj 的 [query|gate] 交错布局） | 改：数学同，草稿用独立 output_gate_proj [4096,2048] |
| MLP SiLU | draft_ref.rs block_at 中 MLP 段 | 复用 + 新增 clamp ±1000 |
| 层骨架（pre-norm 普通残差 + final norm） | draft_ref.rs Draft::block_at | 新：替换为 HC 流 + 子层 mix/combine + 最终 mixer |
| 配置解析 | draft_ref.rs DraftSpec::from_value（拒绝 gemma norm、非因果、full 层、partial RoPE） | 新：DMTP spec |
| lm_head 候选 top-16 | draft_ref.rs Draft::candidates、top_k | 改：rows 1..6 而非 1..7 |
| 选择器 walk | draft_ref.rs walk(pred, succ, g, cands, anchor) | 复用：anchor=T1，6 行 |
| 原生 MTP 块 + head mixer + lm_head | mtp_ref.rs Mtp::forward（MtpRows.hidden 即 head_hidden）；session.rs feed_mtp / mtp_run / propose_mtp | 复用（HNorm::Global 以对齐 SGLang） |
| T1 残差 | — | 新（DMTPT1Residual，普通 RMSNorm + 两个线性） |
| MTP + DFlash2 同会话编排 | session.rs attach_mtp 拒绝已挂草稿（L1397-1399） | 新：一轮内先 MTP 出 T1 再跑草稿 |
| verify / 接受 / 提交 | session.rs verify / commit；draft_ref.rs accepted | 复用（verify 宽度 8 不变） |
| block K/V ring | draft.rs（ring = window + block） | 改：窗口 2049；第 4 层需整段 context |

## 8. 未决问题与歧义

- **OPEN-1（影响长上下文正确性，中风险）滑窗在非因果 block 下的语义。** PR 只给出 window_left=2048 + ENCODER_ONLY，flashinfer/trtllm_mha 源码不在下载内。本文采用逐行（query-relative）窗口：row t 看 [p+t−2048, p)。备选是 fork 旧契约的 anchor-relative 窗口（所有行看 [p−2048, p)）。两者仅在 p ≥ 2042 时不同。建议：参考实现把窗口模式做成开关；用 flashinfer 后端在 p≈2050 处抓一次草稿 hidden 对拍定案。
- **OPEN-2（中风险）GatedResidual 公式来源。** sglang/srt/layers/hyperconnection.py 不在源码内。3.3 取自引擎 reference.rs（转录自 transformers，并已用于主干）。需要确认的点：silu 与 inject 内部的 /4、hc_norm 按流分组（hc_per_branch_norm=true）、mix 是否为 Σ/4 而非 Σ。草稿与主干共用同一个类、同一组配置字段，所以主干已对齐即可视为成立，但最好用一层草稿的 dump 再核一次。
- **OPEN-3（低风险）并列/排序。** radix_topk 的候选顺序、selector_walk_triton 的 argmax 并列规则、T1 的 argmax 并列规则都不在源码内。只影响精确并列；参考实现可固定为"值降序、并列取小 id、walk 取首个最大"（与 draft_ref.rs 一致）。
- **OPEN-4（低风险）capture id 的 +1 平移位置。** 由 model runner 完成，不在源码内；由"39→40 命中 num_layers 分支"、fork 的 (i−1) 规则、PR 描述三方面推断。旁证：U:L432-444 对 Nemotron 草稿要求 eagle_aux_hidden_state_layer_ids = target_layer_ids + 1，说明 sglang 的 capture id 约定就是 config id + 1（U:L298-299 注释："SGLang captures "before layer i""）。
- **OPEN-5（中风险）MTP 推进细节。** eagle_worker_v2.py（_draft_extend_for_prefill/_decode）不在源码内：MTP 行的位置编号、只写 commit_len 行还是写满 8 行再按 accept 截断、next_draft_input.hidden_states 取哪一行，均为推断（6.3）。另外 pre_fc_norm_hidden 的 RMS 粒度：SGLang 为全流（HNorm::Global）按引擎文档，未在本次源码中直接看到。
- **OPEN-6（文本无影响）多模态位置。** PR 给草稿 1-D 序列位置；fork 优先用 target 的 mrope_positions。图像/视频输入下两者不同。
- **OPEN-7（低风险）embedding 缩放。** W:L687-691 仅当 target 定义 get_dflash_noise_embedding_scale 时才缩放；qwen4_exp.py 中没有该方法，父类 Qwen3VLForConditionalGeneration 未核对，按 1.0 处理。
- **OPEN-8（低风险）mask token。** 使用 config 的 248280（RadixArk 草稿是 248077）。若 tokenizer 把 "<|MASK|>" 映射到其他 id，PR 会在启动时报冲突（W:L1801-1812），PR 实测能跑说明不冲突；无 mask_embedding.pt，embedding 行即 target 表中第 248280 行。
- **OPEN-9（低风险）交错 MRoPE 处理 1-D 位置。** rotary_embedding.py 不在源码内；文本下三段位置相同，结果与普通 partial RoPE 相同，只有多模态才相关。
- **OPEN-10（测试设计）数值精度。** PR 在 bf16 中多处舍入（3.8）；f64 参考与 GPU 不会逐位一致，近似并列时 token 可能翻转。建议对拍 hidden/logits 的相对误差，token 只在 top1−top2 margin 超过阈值时断言。
- **OPEN-11（低风险）aux 拼接顺序。** 假定 [L0, L10, L20, L30, L39]（捕获顺序，final mix 最后）；AuxHiddenStateList 本体不在源码内。可通过 fc 列块的权重范数或一次实测确认。
- **OPEN-12（低风险）base_kernel 是否已含恒等。** PR 原样加载（conv_base_kernel_identity_folded=true）；建议加载后检查 base_kernel[side][0][:] 是否接近 1、tap1 是否接近 0。
- **配置中未被 PR 读取的字段**（仅记录，不影响前向）：mask_mode="consecutive"、kv_inject_method、feature_type、hc_method/hc_final_method（名称）、gamma、required_features、moe_* 等。sample_from_anchor 在本 PR 中只被 is_nemotron_35_draft_config 读取（U:L412-449，用于识别 Nemotron 3.5 布局），与本草稿无关；DMTP 的 _tail_lattice 固定取 rows 1..6，不看 shift_label。
