# Qwen4-35B-A3B 接入评估与计划调整（v3.0.169）

2026-12-04。依据：GPT 的 [集成与基础建设计划](https://github.com/lkyprogramer/CodexGame/blob/5179a2c/docs/Qwen4_4090_Integration_Foundation_Plan_20261204.md)（CodexGame `5179a2c`，以下称"计划"），fork main `4a2d128` 的源码审计，以及两份只读核查。核查一是外部事实：按固定 revision 读取 HF config、11 个 NVFP4 shard 的 safetensors header、transformers / SGLang / vLLM / NInfer / Strata 源码。核查二是计划引用的 8 篇论文与技术说明，其中 P01–P05 全文读完，P06–P08 读了计划引用的章节。

标记约定：**[事实]** 已读源码、配置或 header；**[推断]** 由事实推出，尚未实测；**[待验证]** 写明由哪个任务关闭。

## 1. 结论

1. **计划主体成立，可作为 Qwen4 轨道的执行底稿。** 计划核心是 M0–M3、S/Q/K/X 四层参考、七项合同和 GPU 串行交接，这些与本项目 Inkling 阶段已验证的做法一致（冻结合同、负控、回执）。15 项外部事实中 12 项核实成立，3 项部分成立，没有被直接推翻的。需要修正或补充的有 14 处，见 §2；其中 4 处影响实现路径。
2. **最大的硬约束是显存，比计划估计的更紧。** 按 header 实测，文本主干的 GPU 权重为 22.14 GiB：NVFP4 路由专家 18.12 GB，其余 BF16 张量 5.65 GB。这个数不含 MTP、视觉和 20.48 GB 的 PLE 主表。24 GiB 卡扣掉 CUDA context 后只剩约 1.4 GiB 给 KV、状态和工作区 [推断]。embedding 放主存可多出约 0.95 GiB。所以数值档要分级：M1 先用忠实档跑通 8K；要上 32K–200K，需要把非专家 dense 投影改为 Q8_0，再配合 FP8 或 NVFP4 KV（§4.3）。
3. **引擎可复用的部分多，但"改配置即可"不成立。** 可复用：GDN chunk/recur kernel（`qwen.cu`）、ATTN_HD=256 的注意力、NVFP4 MoE 分组 kernel、Q8_0 mma4、PDL/graph、mem 预算、T63 回执、llama.cpp 对照工具。必须新增或改造：
   - MoE 分组 kernel 不接受 256 个专家（`n_expert > 255` 直接拒绝，见 `inkling.rs:1549/1572`）。
   - 路由要从 sigmoid+bias 改成 softmax 再重新归一化。
   - GDN 输出门要加 sigmoid 入口。
   - QSA indexer 与按块读取。
   - HC/GR 四流残差与 PLE 哈希查表、dilation 卷积。
   - 多 shard 有界读取。
   - tokenizer：官方是 tiktoken 自定义实现，引擎目前只有 HF `tokenizers`。
4. **"两个模型用同一维度对比"要先建公共评测底座（XM），再做模型本身的接入。** 建议：
   - XM-00 先冻结一套与 tokenizer 无关的测量：bits-per-byte、按字节对齐的性能负载、QCB-4090 Normalized 赛道、长文检索、统一回执 schema。
   - XM-01 用现有 A1 二进制给 Inkling 建基线。
   - XM-02 在自有 Qwen4 后端完成前，先用 NInfer `cd09a904` 加 Unsloth GGUF 给 Qwen4 建外部基线。这条基线同时作为 K 层交叉 oracle。
   - 这样 M1 完成时就有现成的对比面。LPW07 的 768 题确认集继续封存，不纳入 XM（§5.4）。
5. **基础设施补三块"共享地基"，当前只给 Qwen4 接线，Inkling 热路径不动：**
   - `kvcache`：StateLayout / StateTxn，统一描述 KV、GDN、PLE、indexer 和 draft 的状态与事务。
   - `obs`：RunReceipt / StepMetrics 的 JSONL schema，两个后端输出同一格式。
   - `loader`：多 shard 有界读取。

   Inkling 只加一个只读的描述适配，以及 CLI 里由开关控制的回执输出，不改默认行为。
6. **形式化验证只用在离散不变量上（Lean 4 core + omega，沿用 K20Layout 的做法）。** 覆盖 QSA 可见集与稠密等价边界、indexer 块的有效性与回滚、PLE 历史环和哈希表边界、StateTxn 提交语义、MemoryPlan 字节区间。浮点数值、推测采样的分布等价、CUDA 内存安全不用 Lean，各有更便宜的手段（§6）。
7. **排期调整：** 当前 GPU 队列 m→o→q→r→s 不动。Qwen4 与 XM 的 CPU 工作立即开始。GPU 顺序在 s 之后依次为：A3/P/T 的 G2/合入 → XM-01 → XM-02 → Q4 WQ-A。Inkling 新的 K 线探索在 A3/P/T 结案后暂停；T38、T60 R02、JU01 排到 Q4 M1 之后。T60 tiny 并入 XM 任务集（§7）。

## 2. 计划核实与需要修正的地方

### 2.1 核实成立 [事实]

| 项 | 结果与出处 |
|---|---|
| 主干结构 | hidden 2048，40 层（30 `linear_attention` + 10 `full_attention`），MTP 1 层独立存为 `mtp.*`；vocab 248,320；partial rotary 0.25（64 维），theta 1e7；embedding 与 head 不共享 |
| MoE | 256 个专家，top-8，intermediate 512，共享专家 512，门控为 `sigmoid(shared_expert_gate)` |
| QSA | Q/KV 头 16/2，head_dim 256。indexer 为 4/1 头、dim 128，Q 和 K 合在 `index_qk_proj [640,2048]` 里。每 4 个 token 压成一块，最多选 512 块，再加不足 4 个 token 的尾部；选择缓冲宽 2051 |
| GDN | key/value 头 16/32，dim 128，conv 4，`mamba_ssm_dtype` float32，输出门 sigmoid（`RMSNormGated`，权重直接相乘） |
| PLE | 3-gram，每种 gram 8 个头，dim 2048，128 份，每份 `[1250028,128]`。conv kernel 4、dilation 3，历史长度 9（transformers L924-925）。`ple_layer_ids=[2]` 从 1 计数，对应 `layers.1.ple` |
| NVFP4 资产 | 专家权重 U8 packing，`weight_scale` 为 E4M3 `[512,128]`（每 16 个值一个），`weight_scale_2` 与 `input_scale` 都是 F32 标量，属于静态 W4A4；PLE 为 FP8 加一个标量 scale。共 46.86 GB 张量，KV 量化算法为 null |
| DFlash2 草稿 | 5 层，taps [19,23,27,31,35]，mask 248077，395,158,784 参数，`final_logit_softcapping` null |
| 引擎现状 | `qwen35.rs` 的层类型用 bool 分派；`qwen.cu` 的 gated norm 固定乘 SiLU；`dflash2.rs` 绑死 Inkling（4 taps、mask 200056、softcap）；`add_frag` 会额外复制 NVFP4 平面；`GemvMatrix::bytes` 不含 `mat_scale`；loader 只有单文件读取；quant 里 IQ4_XS 只有元数据；API 绑定 Inkling Session；`kvcache`、`sched`、`obs` 都是占位 |

### 2.2 需要修正或补充

| # | 计划原文或假设 | 核实结果 | 落点 |
|---|---|---|---|
| C1 | 7.5 节的显存只给专家下界 16.875 GiB | header 实测文本主干 GPU 权重 22.14 GiB（[分组附件](qwen4_tensor_groups.json)）：专家 18.12 GB，GDN 2.02，embed 1.02，lm_head 1.02，HC 0.69，QSA 0.57，共享专家 0.25，router 0.04，PLE 投影 0.04。另有 MTP 1.72、视觉 0.89，PLE 主表 20.48 GB | Q4-03 账本必须以 header 为准，数值档按 §4.3 分级 |
| C2 | "HC 4 streams" | 论文 P02 称这一结构为 GR（gated residual），并说明它不是 HC：没有 H_res，替代 pre-norm。transformers 实现是：子层前对 4 条流分组 norm → 降维 → SiLU → 升维 → sigmoid 门 → **取均值**；注入为 `2·sigmoid(block_inject/4)` 乘子层输出，加到**未经 norm** 的流上；最后用 mixer 合流，**没有单独的 final RMSNorm**；embedding 复制 4 份作为初始流 | Q4-05 以 transformers 代码为准，不按通用 HC 论文实现 |
| C3 | 范数约定没写 | `hc_norm`、q/k norm、indexer norm、PLE norm 都是 `(1+w)` 零中心 RMSNorm；只有 GDN 的 `RMSNormGated` 直接乘 w | ModelSpec 每个 norm 写明类型，加负例"w 与 1+w 互换" |
| C4 | 路由归一化"独立核验" | FP32 下对 256 个专家做 softmax，取 top-8 后重新归一化（`norm_topk_prob` 未写，取默认 True）。现有 `astral_ink_router_topk` 是 sigmoid+bias | 新增 softmax 路由入口；共享专家门单独实现 |
| C5 | 复用现有 MoE 算子 | `moe_group` 系列在 `n_expert > 255` 时直接拒绝：`cur[255]` 被拿来暂存总 item 数（`inkling.cu` 约 2407–2426）。Qwen4 恰好 256 个专家 | Q4-06/08 改成独立的计数变量，并加 n_expert=256 的 selftest；Inkling 128 专家的结果必须逐位不变 |
| C6 | PLE 哈希的细节 | 3 个奇数乘子由 SplitMix64 派生，存于 checkpoint 的 `layer_multipliers` I64[3]。id = (token×乘子 按位 XOR) mod 各头素数 + offset；遇 `eos_token_id` 248044 重置上下文（不是 `<\|im_end\|>`） | Q4-05 直接读 checkpoint 常数，不在代码里重算；Lean 证明表边界（§6） |
| C7 | 计划没提 mRoPE | `mrope_interleaved` true，`mrope_section` [11,11,10]。纯文本输入时退化为 1-D RoPE [推断] | Q4-01 用 reference 做一次等价测试 |
| C8 | QSA 的测试长度 | 可见 token 不超过 2051 时，QSA 选中全部位置，等于稠密注意力。完整块数 ⌊(i+1)/4⌋ ≤ 512 ⇔ i ≤ 2050 | 数值验收集与 XM 长文集必须有 ≥4K、8K、32K 的 prompt；短测试不能代表 QSA |
| C9 | KV 数值 | 模型按 **NVFP4 KV** 训练（vLLM 博客、NInfer #400）：post-norm、post-RoPE、E2M1 + 每 16 个值一个 E4M3 scale，没有全局 scale。transformers 参考用 BF16；vLLM 和 SGLang 的 indexer 用 FP8；SGLang 示例命令把 GDN state 设为 bf16，与 config 的 float32 不一致 | NumericsProfile 显式登记 KV、indexer 和 state 的精度；跨引擎比较必须先固定 KV 格式 |
| C10 | tokenizer | 官方 `Qwen4Tokenizer` 基于 tiktoken，需要 `trust_remote_code`；`tokenizer-compat/` 下的 Jinja 只为兼容，"token IDs can be different"。模板默认插入一行"Reasoning effort is set to high."，effort 取 xhigh/high/low/off，`preserve_thinking` 默认 true；EOS 为 [248046, 248044]。NVFP4 仓库的 tokenizer 文件与官方大小不同 | 新增 Q4-TK：官方 Python tokenizer 作 oracle，Rust 实现做大语料 parity。M0/M1 的数值比较一律用固定 token ID 流 |
| C11 | DFlash2 细节 | block_size 是 **8**，不是 16；另有 `conv_kernel_size` 2、group 16、`has_embed_tokens` false、`sliding_window` 2048、selector rank 256 / top16、草稿 KV 5,120 B/token。README 要求 `radixark/sglang-day0-qwen4@e5465283`，而 config 里记的 `sglang_commit` 是 c19e9c7d，两者不一致。上游 SGLang `qwen4_exp.py` 不填 aux hidden states，不能直接当 tap oracle。tap 的定义见 §2.4（v3.0.172）：公开实现有"下一层 attention 输入"和"完成层输出流均值"两种；RadixArk 草稿较可能是前者，即实际在 20/24/28/32/36 层取值 [推断] | Q4-11 按 §2.4 的流程，在固定 token 上对照两种特征与第一轮候选；在此之前 M2 保持 BLOCKED |
| C12 | 计划要点 6："top-16 分数不能构成 q，无损 RS 还要另外的东西" | 被部分推翻。Leviathan 的证明对任意 q 都成立：只要真的从 q（selector 在给定前驱下的归一化分布，top-16 以外为 0）采样，并按位置记录 q，标准算法就是无损的。p 必须与目标采样器的处理完全一致（T、top-k 20、top-p 0.95） | Q4-14 改为"记录并从实际 q 采样"，不需要另一套算法 |
| C13 | 参考引擎的状态 | NInfer #400 已合并（`cd09a904`），但"真实权重"是 Unsloth GGUF 在 A6000 上与 llama.cpp 对照，**Ada 只在 CI 中构建，没有运行**，也没有 NVFP4 KV。Strata #7774 仍未合并，head 已到 `18d4670`（计划固定的 `ac85058` 是旧 commit），只在 V100 上用 fp16 KV 测过 | XM-02 先在 4090 上验证 NInfer 能否运行；失败则换 Strata head。**v3.0.173**：Strata 0.2.26（2026-12-04 正式发布）带了 Qwen4 引擎 `strata-q4-lite` 0.1.74，支持 Unsloth GGUF 和 `.strata` 档位。上游的 36 题质量检查在 RTX 4090 等卡上通过，但 Linux NVIDIA 包按发布形态尚未上卡 [事实，release 说明]。XM-02 改为 Strata 优先，NInfer 作第二参照 |
| C14 | 资产路线 | 官方 FP8 checkpoint 共 60.2 GB，放不下。Unsloth GGUF 文本主干（含 MTP）：UD-Q4_K_M 23.66 GB，UD-IQ4_XS 20.52 GB；n-gram 表 IQ4_NL 11.52 GB，Q8_0 21.76 GB。NInfer 报告 UD-Q4_K_M 的 GPU 权重为 21.4 GiB | 自有后端仍以 NVFP4 为首选；GGUF 只用于 XM-02 外部基线和独立对照 |

### 2.3 文献层面的补充（不改路线，记入合同）

- 论文 P02 里 PLE 只有一层（"A single N-gram embedding layer is sufficient"），计划中"逐层 PLE"的说法不准确。论文没有给出 conv 参数，参数以 transformers 代码为准。
- P02 Eq.19 有一个边界：token i 恰好补满一个块时尾部为空，这个块必须进入 top-K，i 才能看到自己所在的块。首版不要擅自"总是包含当前块"，按 reference 核对，并在 Lean 不变量里写明（§6 L1）。
- P02 多次指出 loss 与下游指标不同步，例如稀疏读取在预训练 loss 上看不出差异，post-training 后才显出退化。所以 XM 的采用结论以下游任务为准，bpb 只用于诊断（§5）。
- P06–P08 的循环与 KV 共享结论都要求按随机深度训练的模型。Qwen4 和 Inkling A1 都没有这样训练过，所以 QX-07 继续保持 DEFERRED。
- DFlash 只在 4K 上训练的 drafter 到 32K 时 τ 从约 3.6 降到 2.1（P03 Table 4）。所以 Qwen4 的 DFlash2 长上下文收益要单独测，不能沿用短上下文的 τ。

### 2.4 DFlash2 tap 的定义（v3.0.172，核实 GPT 反馈）

GPT 的反馈有三点。第一，model card 的 19/23/27/31/35 不能直接当作采样层。第二，公开实现采的是 PLE（若有）之后、attention 之前的 HC 混合结果。第三，经继承来的 +1 偏移，实际采样层是 20/24/28/32/36（zero-based）。

核实结论：**方向成立，但"公开 SGLang 代码就是这样采"不准确。** 公开代码里有两种互相冲突的定义，官方评测用的构建又不公开，所以只能当作较强的推断，由 Q4-11 实测决定。

| 来源 | 内容 | 标记 |
|---|---|---|
| 草稿 config（`cb9d9b2`） | `dflash_config.target_layer_ids` 为 [19,23,27,31,35]，没有字段说明取哪个张量、如何归约。`specforge_artifact.sglang_commit` 为 c19e9c7d。header 中 `fc.weight` 为 [2048, 10240]，即每个 tap 已归约到 2048 宽，不是 4×2048 的原始流 | [事实] |
| model card | 评测用 `radixark/sglang-day0-qwen4@e5465283`，并说明这个构建"must capture the Qwen4 DFlash taps"。该仓库在 GitHub 上不可见（API 404） | [事实]；构建内容未知 |
| SGLang main `5e64d2e`（与 c19e9c7d 相同） | 没有 `qwen4_moe` 模型类型，`qwen4_exp.py` 只服务 Qwen3.8-Flash-Next。层的 forward 把 `captured_last_layer_outputs` 收进 `**kwargs` 后不再使用，aux 列表始终为空。继承的 `Qwen3VLForConditionalGeneration.set_dflash_layers_to_capture` 会给 id 加 1（`qwen3_vl.py` 1674 行） | [事实]：main 不能当 tap oracle |
| [SGLang #38642](https://github.com/sgl-project/sglang/pull/38642)（draft，已关闭，head `b5c3d189`） | 在第 i 层运行前采样，i 是加 1 后的 id。用第 i 层自己的 `attn_hyper_connection.mix(x)[0]` 归约，得到的就是第 k+1 层的 attention 输入。它在 PLE 加入之前采样，但 Qwen4 的 PLE 只在第 1 层（`ple_layer_ids` [2] 为 1-based），对 20–36 没有影响 | [事实] |
| 同一 PR 的硬件对照（Flash-Next + PixelML 草稿，6,413 个位置） | 与参考 tap 相比，学习的 mix 的 cos 均值为 0.966–0.991，流均值为 0.697–0.877，后者没有一个位置达到 0.99。但换成 mix 后接受长度仍是 1.03，说明还有别的问题（作者疑为 anchor 布局） | [事实]，针对另一个模型和另一个草稿 |
| [SGLang #45142](https://github.com/sgl-project/sglang/pull/45142)（open，待 GPU 验证，head `c98b5d20`） | 相反的定义：第 k 层完成后按流取均值（`hc_contract`），不加 1。理由是 incoai 的 Flash-Next DFlash2 按均值训练，incoai 自带的补丁也是这样采样 | [事实] |
| [Strata #7774](https://github.com/Niko1221/Strata/pull/7774)（open，head `18d4670`） | 引擎提供 `--draft-tap output\|block-input` 两种取法。`output` 是第 k 层输出的流均值，也是 incoai pack 的默认值。`block-input` 是第 k+1 层经 HC mix 和逐流 norm 后、进入 attention 前的张量，取自第 k+1 层的 `mixed` 缓冲。PR 称 RadixArk Qwen4 DFlash2 与 SGLang 的 DFLASH tap 都按 block-input 训练，vLLM 在 layer+1 采样 | [事实]（这是它的说法）；它引用的 `qwen4_dflash2_taps.diff` 我们没看到 |
| Strata 0.2.26 正式发布（2026-12-04，v3.0.173 补充） | `--draft-tap` 已进入发布包里的 `strata` 二进制，帮助原文为 "block-input: the next layer's input after its hyper-connection mix and per-stream norm, before attention - the RadixArk/Qwen4-DFlash2 tap"。tag 中的 `docs/QWEN4_35B.md` §13 写明取第 target+1 层 verifier 的 `mixed` 缓冲，形状 [tokens, 2048]。RadixArk 草稿可用 `dflash2_pack.py` 打包（81 个张量，539.4 MB），但 `Dflash2Drafter::load` 写死 NH 32、NKV 8、HD 128、N 2560，Qwen4 草稿（16 头、2 个 KV 头、hidden 2048）会被拒，Strata 里 Qwen4 的 DFlash2 仍不能运行 | [事实]：发布二进制的 strings 与 v0.2.26 tag 的文档 |
| TandemEngine v0.20.0（`fce433f5`，2026-12-04 发布，v3.0.187 补充） | 用同一个 RadixArk 草稿跑通了 Qwen4 的 DFlash2。tap 取第 k 层完成后、进入第 k+1 层之前的 4 流残差，按流求均值（`describe.py` 2584 行注明对齐 #45142；`Qwen4Tap` 只有 `hc_mean` / `stream0` / `stream_sum` 三种，默认 `hc_mean`，发布 profile 也是它），没有 block-input。报告 AL 3.10（math）/ 2.82（code），贪心 128 个 token 与 plain 0 处差异，但没有不同定义之间的 AL 对照。它的通用 DFlash2（Qwen3.8）约定又是"进入第 L 层的残差"（第 L−1 层输出），与它 Qwen4 的约定差一层 | [事实]：源码与发布文档；AL 是它在 GB10 上的测量，我们未复现 |
| transformers `4906c77` 的 `Qwen4MoeTextGatedResidual.forward`（1406–1412 行，v3.0.173 补充） | 先对 4×2048 的输入做 `hc_norm`（`group_size=hidden`，乘 1 + w 的逐流 RMSNorm），再用 sigmoid 权重对 4 个已归一化的流求平均。attention 前没有另外的 input norm | [事实]：Strata 说的"mix 加逐流 norm"、#38642 的 `mix(x)[0]` 和 GPT 说的"HC mix 之后"是同一个张量，不存在 norm 前、norm 后两个候选 |
| SpecForge `TargetFeatureSpec` | 原文为 "Tap k is decoder layer k's output before the final norm, read as layer k+1's input"。要求 id 严格递增，且不能包含最后一层 | [事实]；对 HC 模型没有说明归约方式 |
| transformers `4906c77` | `output_hidden_states` 记录每层的 4 流输出（8192 宽），没有归约 | [事实] |

判断：

- [事实] 同一目标家族的两个草稿已经按两种不同定义训练（incoai 用输出流均值；PixelML 用 mix，RadixArk 据 Strata 的说法也用 mix，TandemEngine 则按输出流均值运行它）。所以 tap 定义属于草稿，不属于目标模型，不能写死。
- [推断，v3.0.187 减弱为待定，v3.0.190 重新上调为强推断，见 §2.6] RadixArk Qwen4 DFlash2 的定义是"下一层 attention 输入"，实际采样层为 20/24/28/32/36，张量就是这些层 attention 的输入。依据有三：#38642 的代码、Strata #7774 的说法、SpecForge 的 "read as layer k+1's input"。官方构建 e5465283 看不到，因此未证实。v3.0.173 补充：Strata 0.2.26 正式发布已把 block-input 当作 RadixArk/Qwen4 的 tap 写进帮助和文档。transformers 的 mix 本身就含逐流 norm，所以各方说的"下一层 attention 输入"是同一个张量。结论仍是推断，由 Q4-11 实测判定。v3.0.187 补充：TandemEngine v0.20.0 在同一个草稿上用输出流均值，并报告 AL 3.10 / 2.82，但两方都没有发布同一草稿上两种定义的对照，所以这一条降为待定，仍由 Q4-11 判定。Q4-11 的两种定义中，被选中的那种第一轮一致数要与它的 AL 量级相符，否则先查 anchor 布局。v3.0.190：公开代码证据补上了。SGLang PR #55182（SGLang main 的 Qwen4 cookbook 指它为 day-0 源码构建）把 config 层号加 1，在第 k+1 层的 PLE 加入和 attention HC mix 之后采样（§2.6）。e5465283 是否与它逐行相同仍无法核实，TandemEngine 又确实按另一种运行，所以 A/B 保留，默认先接 `NextAttnInput`。
- 不能据此认为 model card 写错了，也不能认为官方评测采错了层。19/23/27/31/35 是草稿 config 里的编号，"实际在哪一层取张量"是另一回事，要单独记录。
- 对引擎的影响 [推断]：
  - 若是下一层 attention 输入，tap 就是第 k+1 层已经算好的 attention 输入，只需在 FFN mix 覆盖缓冲前复制一份，没有额外计算。
  - 若是输出流均值，每个 tap 要多做一次 4 流求均值。

落点：

- **fork `q4-m0` 的 `ExecutionPlan`**（已修改，构建和单测在非计时窗口跑）：
  - `DraftTaps{config_layer_ids, style}` 与解析出的采样层分开记录。`TapStyle` 取 `NextAttnInput` 或 `OutputStreamMean`。
  - 每个 visit 的阶段顺序固定为：PleAdd → AttnMix → [Tap] → Mixer → AttnInject → FfnMix → Moe → FfnInject → [Tap]。
  - `tap_writes` 给出每个 slot 由哪个 visit 写入，以及它独占的列区间。
  - CPU 测试锁住以下几点：
    - 两种风格的映射（20/24/28/32/36 与 19/23/27/31/35）；
    - slot 的写入顺序；
    - 各 slot 的列区间互不相交且覆盖整行；
    - tap 位于 PLE 和 mix 之后、FFN mix 之前；
    - 两种风格的指纹不同；
    - 非法 id 被拒绝。
- **Q4-11 的验收顺序（修改）**：
  1. 在固定 token 流上导出两种定义各自的 5 路特征。
  2. 分别喂给草稿，比较第一轮草稿候选与目标贪心 token 的一致数。差距明显的一方就是训练时的定义，然后再定默认值。拿不到 e5465283 时，这是唯一可行的判定方法。
  3. 两者都低时，检查 anchor 布局（#38642 的硬件对照里，tap 修正后接受长度仍未改善）。
- 这项工作不插队 4090 队列，也不动 Inkling 主线。

### 2.5 TandemEngine v0.20.0 的 Qwen4 实现（v3.0.187）

**来源**：
- TandemLLM/TandemEngine tag v0.20.0（`fce433f5`，2026-12-04 发布）。许可证是 AGPL-3.0，只参考机制，不复制代码。
- 已读的部分：release notes、`docs/qwen4-35b-a3b.md`、`models/qwen4-35b-a3b/measurements/`、`ops/profiles/*qwen4*`、`ops/prices/qwen4-35b-a3b/`。
- `engine/models/qwen4_moe/` 下的 Python 和 `qwen4_sm121.cu` 由子代理逐项对照我们 fork `67b537b4` 的 CPU 参考和 kernel，关键行号已抽查。

**硬件不同**：DGX Spark 是 GB10、sm_121a，128 GB 统一内存，带宽约 273 GB/s。下面的速度数字都只作参照。

**同一份权重** [事实]：
- 它的默认 profile 用 `RadixArk/Qwen4-35B-A3B-NVFP4@7d83fac3`，与我们的 NVFP4 资产是同一个 revision。
- 草稿也是 `RadixArk/Qwen4-35B-A3B-Dflash2`（我们本地是 `cb9d9b2`）。

**语义对照** [事实]：

| 部分 | 结论 |
|---|---|
| QSA indexer | 相同。打分为 Σ_h relu(q_h·k_blk)/√128，没有逐头权重。块 key = raw key 均值 → (1+w) RMSNorm → 在块首位置做 RoPE。只有完整块参与 top-k，未满块的尾部总是保留；同分取块号小的。完整块 ≤ 512 时等同 dense。第一个稀疏位置是可见长度 2,052（0 基位置 2,051），与我们 Q4-LN L1 的 i ≤ 2050 一致 |
| QSA 注意力 | 语义相同：q 与 gate 逐头交错，(1+w) QK norm，scale 为 D^-0.5，输出 o × sigmoid(gate)。数值上有两处不同：它的 K/V 是 BF16，我们是 f16；它的 cos/sin 表是 BF16，我们按 f32 现算 |
| HC、PLE、GDN | 相同。splitmix64 哈希，遇 EOS 重置段，扩张卷积距离 9/6/3/0。GDN 的 gated norm 用 w，不是 1 + w。g = −exp(A_log)·softplus(a + dt_bias) |
| MoE 路由 | 相同。它在 f32 下做 softmax、top-k 和归一化，然后把权重舍入回 BF16；我们保留 f32 |
| 每 token 状态 | 它是 25,600 B：每层 K 1,024 + V 1,024 + raw indexer key 256 + 块 key 256，raw key 保留全部位置。我们 P0 约 21,760 B：K/V 20,480 + f32 块 key 1,280，raw key 放在环形缓冲里 |

**可借鉴并已落到计划的**（§8 和 07 按编号引用）：

1. **P1 不量化 HC 混合器、GDN 的 a/b 投影和 shared_expert_gate** [事实 + 推断]。
   - **它的实测**：96 个位置，参照是 BF16 稠密。
     - 稠密投影和 lm_head 用逐通道 FP8：KL 0.0208，top-1 96.9%。GB10 上 plain decode 从 33.8 tok/s 提到 52.5 tok/s。
     - 再把 81 个 HC 混合器量化成 int8（每 64 个值一组）：KL 升到 0.0777，约为 3.7 倍；code 的 DFlash2 接受长度减半。所以它的发布版不量化 HC。
     - router、shared_expert_gate 和 GDN 的 `ab` 也设了 `quant_ok=False`。
   - **我们原来的 P1**：把 HC、GDN、shared expert 的二维矩阵全部转成 Q8_0（`memory.rs` 第 10–11 行）。
   - **修改**：
     - P1 默认让 HC、GDN a/b、shared_expert_gate 和 router 保持发布的 BF16。
     - HC 转 Q8_0 只作为单独的 P1-HC 变体，对 P0 过了 KL 门才用。Q8_0 每 32 个值一组，比它的 64 细，损失可能小一些，未测。
   - **显存代价** [账本算术。v3.0.190 起代码已改（fork `a7a1e155`），单测在 queue 2026-12-05b 的构建里跑]：
     - P1 相对 P0 省下的显存从 2,048.7 MiB 降到 1,741.4 MiB：HC 的二维矩阵（81 处，down、up 各 256 × 8192）保持 BF16，少省 303.75 MiB；GDN a/b 少省 3.5 MiB。P2 沿用同样的范围。
     - P1 在 128K 的余量：chunk 1024 时从 299.5 MiB 变成 −7.8 MiB，chunk 128 时从 544.0 MiB 变成 236.7 MiB。P2（NVFP4 KV）在 200K、chunk 1024 时从 1,832 MiB 降到约 1,525 MiB，仍装得下。
     - 所以 P1 要上 128K，得配小 chunk，或者等 Q4-10 实测工作区。
2. **QSA 稀疏边界的回归测试**。
   - **它的做法**：加载时的自检覆盖到 L = 2,060（第 515 块的边界，比预算多 3 块）；多行 verify 和回滚之后，结果逐位一致。
   - **我们的现状**：Q4-09b 的 G6 只要求"选择确实生效"。
   - **补充**：Q4-10 的 chunk 测试加一组跨过第一个稀疏点的长度：2,051、2,052、2,055、2,056、2,060；再加 chunk 边界正好落在 2,048 和 2,052 的切法。kept 块和 logits 都与整段 prefill 对照。这些具体长度是我们自己选的。
3. **Q4-10 / P1 的 prefill 性能候选**。这些机制都能用 sm_89 的 BF16 / FP16 mma.sync 实现；收益是推断，没在 4090 上测过。
   - **indexer 打分改用 tensor core**：64 个块 key 放进共享内存，在寄存器里对各头求和，因果区之外直接跳过，不写出 [M, 头, 块] 的中间结果。这样也就不需要 v3.0.183 引入的 32 MiB 打分缓冲。
   - **top-512**：用 11 位直方图做两遍 radix，同分的候选再排序，输出升序。
   - **稀疏 prefill 注意力按 L2 切分**：每个 KV 头的 K/V 由 8 个 query 头共用；切分数让每份活跃 KV ≤ 16 MiB。这个阈值是按 GB10 的 24 MiB L2 调的，4090 的 L2 是 72 MB，要重调。我们现在每个 key 由一个 warp 做标量计算，推断这是长上下文 prefill 的主要瓶颈之一。
   - **GDN chunk prefill**：用 16×16 对角块求逆的 WY 形式；状态更新用 bf16x3，即三次 BF16 MMA 模拟 f32，约 16 位尾数。精度接近我们 P0 的 f32 口径，但不逐位一致，要按有损改动过 KL 门。
   - **融合投影**：qkv 与 index_qk 合并，router 与 shared gate 合并。
4. **DFlash2 tap**：见 §2.4 的表。它报告了 AL，但没有不同定义之间的对照，所以 Q4-11 的 A/B 不变，它的 AL 只记作参照。它自己两条管线的约定就差一层，可见 tap 层号必须由草稿合同给出，不能沿用别的模型的管线。v3.0.190 的公开代码证据见 §2.6。
5. **MTP（M2 的对照组）**：它实现了 1 层 MTP，但默认 depth 为 0，没有 AL 数据。我们实现 k = 1 对照组时按以下结构核对，尤其是 norm 的分组：
   - 输入是最终 mixer 之前的 4 流 h。
   - `pre_fc_norm_hidden` 对整行 8,192 维做 (1+w) RMSNorm，不按 2,048 分组。
   - 之后是一层 QSA + MoE 的 HC 层，共用目标模型的 lm_head。
6. **M3（Q4-15）**：
   - chat template 的思考强度只接受 `off`、`low`、`high`、`xhigh`，传 `medium` 会报错；它把 `medium` 映射成 `high`。
   - 工具调用用 Qwen XML 格式。
   - `tool_choice="required"` 时，在 `<think>` 未关闭期间屏蔽 EOS 和工具调用的起始 token（`ban_in_think`）。
7. **它的速度**（GB10，只作参照）：
   - 冷 prefill：8K 5,282 tok/s，32K 5,148 tok/s，128K 4,735–4,868 tok/s。
   - 单流 plain decode：L = 256 时 52 tok/s，128K 时 49 tok/s。DFlash2 84–89 tok/s。
   - verify 成本：一次验 8 个 token 30.3 ms，plain 一步 19.2 ms（价格表在 `ops/prices/qwen4-35b-a3b/`）。

**不借鉴的**：
- 把 19 GB 的 PLE 表放进显存：只有统一内存才可行，4090 继续放主存。
- FP32 ViT：我们只做文本。
- FP8 KV：它自己也没有发布和测量。

**需要自查的差异**（记入 §8）：我们的 K/V 是 f16，上限 65,504。K 经过 QK norm，风险低；V 没有 norm。溢出会被 G0 的非有限门拦下，Q4-10 另外记录各层的 max|K| 和 max|V|。

### 2.6 RadixArk Qwen4 DFlash2 草稿的语义与移植清单（v3.0.190）

**来源**（S72）：
- SpecForge `9d585d67`（model card 指定的 benchmark 提交）的 DFlash2 代码：`modeling/draft/` 下的 `models/{dflash2,target_features,context}.py`、`layers/decoder.py`、`layers/attention/{gqa,masks}.py`、`layers/conv/grouped_causal.py`、`heads/candidate_selector.py`，以及 `algorithms/objectives/inputs.py`、`config/draft/architecture/{features,block}.py`。
- SGLang PR [#55182](https://github.com/sgl-project/sglang/pull/55182)（"Qwen4 day-0 support"，open，head `b69214f3`）。SGLang main `5c750e67` 的 Qwen4 cookbook 第 20 行指它为 day-0 源码构建。另读了 `c19e9c7d`（草稿 config 的 `sglang_commit`）的 `models/dflash.py`、`speculative/dflash_worker_v2.py`、`speculative/dflash_utils.py`。
- 子代理读源码，并对照我们 fork 的 Inkling DFlash2。标"抽查"的行我核对过，其余行号由子代理给出。下载的源码只读，未执行。
- 没找到：model card 写的评测构建 `radixark/sglang-day0-qwen4@e5465283` 仍不公开，`sgl-project/sglang` 里也没有这个提交。

**草稿前向**（P 为已提交 token 数；未另标的都是 [事实]）：

1. **块**：`[anchor, MASK×7]`，MASK = 248077，位置 P..P+7。anchor 是上一轮的 bonus token，它自己的 tap 还没进上下文。第 1..7 行出候选。
2. **嵌入**：取目标 `embed_tokens` 的原始行，不做 norm，不缩放。这个草稿没有 `mask_embedding.pt`。
3. **上下文特征**：`ctx_j = RMSNorm(fc · [t19' | t23' | t27' | t31' | t35']_j)`。fc 无 bias，形状 [2048, 10240]，按 `target_layer_ids` 升序拼接；5 层共用。
4. **草稿 KV**：
   - 每层 `K = RoPE_j(k_norm(W_k·ctx_j))`，`V = W_v·ctx_j`，不经过 input norm 和卷积。
   - 5 层 × (K、V) × 2 头 × 128 × 2 B = 5,120 B/token（BF16，与 card 一致）。
   - 滑窗 2,048，单条序列只需保留最近 2,055 个位置 [推断，算术]。
5. **层结构**：pre-norm 残差。
   - attention 侧：`a = RMSNorm(h)`，卷积系数由 a 算出，`h += conv_out(Attn(conv_in(a)))`。
   - MLP 侧同理，SwiGLU 6144。
   - 最后做 final norm。
6. **动态卷积**（抽查 [`grouped_causal.py` L106-146](https://github.com/sgl-project/SpecForge/blob/9d585d675ad21c83adb2a33b15d74dc0aba17d85/specforge/modeling/draft/layers/conv/grouped_causal.py#L106-L146)）：
   - kernel 2，group 16。
   - 系数 = 每通道的 base + 每组的动态项。`kernel_projection` 输出 2 侧 × 2 tap × 128 组。
   - 只在 8 行块内移位，块首行没有左邻。
7. **attention**：
   - 16 个 Q 头、2 个 KV 头，head_dim 128。
   - 逐头 q/k RMSNorm 在 RoPE 之前；RoPE 为 neox 全维，θ = 1e7；scale 1/√128。无 bias、无门、无 sink。
   - 可见范围：上下文 k < P 且 q − k < 2,048；块内**因果**，第 t 行只看块内 0..t。
8. **RoPE 位置**：上下文 key 用自己的位置 j；块的第 t 行用 P + t。
9. **头**：第 1..7 行经目标 lm_head（只取原始词表 248,320），取 top-16；无 softcap，multiplier 为 1。
10. **选择器**：
    - `G_e = W_h·h_e`（2048 → 256）。
    - `score[e,p,c] = U[e,c] + Σ_r Pred[前驱 p]_r · G_{e,r} · Succ[cand_{e,c}]_r`。
    - 第 0 行的前驱是 anchor，之后是上一行选中的候选；贪心逐行取 argmax。
    - Pred 和 Succ 都是 [248320, 256]。
11. **verify 之后**：被接受的行用目标 verify 产出的 tap 按第 4 条重写草稿 KV，覆盖起草时写入的块 K/V。
12. **草稿权重**：790,326,352 B（753.7 MiB，BF16），M2 时要计入显存账本（本版未计入）。

**tap 的定义**（更新 §2.4）：
- [事实，抽查] PR #55182 按下一层的 attention 输入取 tap：
  - [`models/qwen3_vl.py` L1666-1674](https://github.com/sgl-project/sglang/blob/b69214f35e86050e9e7663fefb0836c2b630b323/python/sglang/srt/models/qwen3_vl.py#L1666-L1674) 的 `set_dflash_layers_to_capture` 把 config 层号加 1。
  - [`models/qwen4_exp.py` L1968-1984](https://github.com/sgl-project/sglang/blob/b69214f35e86050e9e7663fefb0836c2b630b323/python/sglang/srt/models/qwen4_exp.py#L1968-L1984) 的 `_prepare_attn_stage` 在 `attn_boundary.prepare` 之后采样。这个 prepare 由 L1861-1866 绑定到 `_attn_mix`。
  - `_attn_mix`（L1905-1917）先加 PLE，再做 attention HC mix；mix 自带逐流 norm（[`layers/hyperconnection.py` L238-259](https://github.com/sgl-project/sglang/blob/b69214f35e86050e9e7663fefb0836c2b630b323/python/sglang/srt/layers/hyperconnection.py#L238-L259)）。
- [事实，抽查] SpecForge [`features.py` L30](https://github.com/sgl-project/SpecForge/blob/9d585d675ad21c83adb2a33b15d74dc0aba17d85/specforge/config/draft/architecture/features.py#L30)："Tap k is decoder layer k's output before the final norm, read as layer k+1's input."
- [事实] `c19e9c7d` 里没有 Qwen4 的采样代码，所以草稿 config 的 `sglang_commit` 只说明导出版本。
- **判断** [强推断]：RadixArk 推荐的服务栈按第 20/24/28/32/36 层的 attention 输入（PLE 与 HC mix 之后）取 tap。但没有证据表明 e5465283 与 #55182 逐行相同，TandemEngine 也确实按另一种运行。所以 Q4-11 的 A/B 保留，默认先接 `NextAttnInput`。

**与我们 Inkling DFlash2 的差异**（fork 的 `crates/model/src/dflash2.rs`、`crates/kernels/src/dspark.rs`，以及 `inkling.rs` 里的 df2_* 函数）：

| 项 | Inkling 现状 | Qwen4 草稿 | 处理 |
|---|---|---|---|
| GQA 组 | `MAX_GROUP = 4`（`dspark.rs:15`，`:283` 拒绝更大的组；抽查） | 16 / 2 = 8 | 改 kernel |
| 块内掩码 | 非因果，每行上界 pos + nb | 因果，第 t 行上界 pos + t | 改 kernel，加 causal 标志 |
| tap 数 | 加载器要求 4 路（`dflash2.rs:98`），`df2_gather4` | 5 路，fc 宽 10240 | 改加载器；gather 改成 N 路 |
| tap 来源 | Inkling 的残差与 final norm | 目标侧新钩子（`ExecutionPlan` 的 `DraftTaps`） | 目标侧已建模，待实现 |
| 嵌入 | 目标 embed 加 `tok_norm`（`dflash2.rs:261,386`） | 原始 embed | 改参数 |
| MASK | 从 config 读（Inkling 为 200056） | 248077 | 照用 |
| 选择器 softcap | 从 config 读；加载器要求 `selector_softcap_mode = after_correction`（`:102`） | 无 softcap，config 里没有该字段 | 改加载器 |
| 草稿 KV 的 dtype | f16 | SGLang 配方为 bf16 | 待验证（f16 的范围够不够） |
| 维度、RoPE、QK norm、RMSNorm、卷积、top-k、上下文 K/V、verify 后覆盖 | — | 相同，或只差参数 | 照用 |

**参照数字**（SGLang cookbook，main `5c750e67` §2.5–2.8）。这些数字都不是在 4090 上测的，只作量级参照：
- RTX 5090 32 GB，NVFP4，PLE 放主机内存：
  - NEXTN（MTP）3/1/4，8K 输入 / 1K 输出，c = 1：端到端 248.7 tok/s，接受长度 3.30，TPOT 中位数 2.25 ms，峰值 27.72 GiB。
  - DFlash2 在 5090 上用 `--max-total-tokens 32768`，VRAM 约 27.9–29.6 GiB。
  - 子代理把 3.30–3.49 当作 DFlash2 的接受长度，有误：那是 NEXTN。
- RTX PRO 6000，NVFP4 + DFlash2，ShareGPT，c = 1，temp 0.6：320.3 tok/s（专家走 Marlin）。
- 16 GB 实验档：每层只常驻 30 / 256 个专家，其余放在主机内存分页；在 PRO 6000 上初测 101.6 tok/s，峰值 11.86 GiB。对 4090，这是换取 200K 容量的另一条路（降低专家常驻比例，腾出 KV 空间），**未判断**，记入 §8。

**Q4-11 实现顺序**（草案，运行前冻结合同）：
1. 按上面第 1–11 条写 CPU 参考（v3.0.191：已写，f64，fork `9f424161` 的 `qwen4/draft_ref.rs`，待编译），单测锁住以下几点：
   - 块首行的卷积没有左邻；
   - 块内因果，加逐行窗口；
   - 选择器第 0 行用 anchor 作前驱；
   - 5 路 tap 的拼接顺序；
   - 原始嵌入与 MASK。
2. 目标侧在固定 token 流上导出两种 tap（`NextAttnInput`、`OutputStreamMean`），喂给 CPU 参考，比较第一轮候选与目标贪心的一致数，据此定默认值。
3. GPU：
   - 加载器支持 N 路 tap、无 softcap、原始嵌入；
   - kernel：`MAX_GROUP` 提到 8、加 causal 标志、N 路 gather；卷积、top-k 和选择照用；
   - 逐层对照 CPU 参考。
   - 这些 kernel 是 Inkling 共用的，改动后 Inkling 的 DFlash2 输出必须逐位不变。
4. 接入 verify 循环：
   - 贪心输出必须逐 token 等于不投机的输出；
   - 再测接受长度，参照 card（GB300、block verification；贪心时 GSM8K 5.80、HumanEval 4.93、MT-Bench 3.01）和 TandemEngine（3.10 / 2.82）。

## 3. 引擎接入方式评估

### 3.1 复用与新增 [事实，fork `4a2d128`]

| 组件 | 现状 | Qwen4 的处理 |
|---|---|---|
| GDN kernel | `qwen.cu`：`astral_qw_gdn_prep`、`astral_qw_gdn_recur`、chunk 版 `astral_qw_gdn_chunk`（C=64，WY 形式），dk=dv=128 写死；value 头与 key 头的比例可配 | 直接复用（16/32 头可用）；gated norm 加 `GateKind::{Silu,Sigmoid}` 显式参数，旧入口默认 SiLU 不变 |
| 注意力 | `qwen.rs` 的 `ATTN_HD=256`，支持 partial RoPE 和任意 GQA 比例；Inkling 的注意力要求 hd=128 | QSA 的稠密部分（≤2051）可从 Qwen 注意力 kernel 起步；稀疏块读取与 indexer 新写 |
| MoE | NVFP4 分组 / items / mma kernel，n_expert ≤ 255；GemvMatrix 带 per-matrix `mat_scale` | 修复 256 专家的限制（C5）；ModelOpt 的 `weight_scale_2` 映射到 `mat_scale`，E4M3 每 16 值 scale 的布局要转换（Q4-03 用 CPU 小 fixture 验证）[推断：结构上对得上，尚未验证] |
| 路由 | sigmoid+bias top-k，n_expert ≤ 256，k ≤ 32 | 新增 softmax 加重新归一化的变体（C4） |
| Q8_0 dense | mma4 及 K22-P 的分组启动（Inkling 实测有收益） | 作为容量档 P1 的非专家投影实现（§4.3） |
| PDL、graph、mem 预算 | 已有 | 复用；graph key 加入 Qwen4 plan fingerprint |
| loader | 单文件 positioned read，`read_f32` 展开成 `Vec<f32>` | 新建 `safetensors_set`：多 shard 索引 + 有界范围读，PLE 按行取 |
| tokenizer / 模板 | `tokenizers 0.21`（HF JSON），`chat.rs` 写死 Inkling 模板 | Q4-TK（C10）；模板放在 Qwen4 专属模块 |
| DFlash2 | 绑定 `inkling::Weights` | 计划里的 TargetAdapter 方案成立，但要按 C11 修正参数，tap 定义按 §2.4 作为草稿参数传入 |
| API | 每个请求 reset，绑定 Inkling Session | M3 才加薄 backend 选择；之前只用 CLI |
| 评测工具 | `bench/llamacpp_compare`（`kld_compare`、`paired_stats`、`teacher_forced_verdicts`、`tokenizer_parity`、`stream_bench`）；Lab 侧 T63 `lab.py`、W1/W2、T59/T60；QCB-4090（48 题，含 Normalized 与 Optimized 两条赛道，配对 bootstrap、McNemar、Holm 校正） | 全部复用，统一接到 XM（§5） |

### 3.2 接入形态的判断

计划主张"独立的 `crates/model/src/qwen4/` 后端，暂不抽取共享 crate"。这是对的：Inkling 热路径仍在优化，过早抽象会同时拖慢两边。我补充的一点是：**三个已经是占位的 crate（`kvcache`、`obs`、loader 的多 shard）正好用来承载跨模型的公共类型。** 现在填进去，不涉及 Inkling 重构，又能保证 XM 和后续融合用的是同一套状态与度量语言。

## 4. 基础框架：要先打好的地基

### 4.1 七项合同的落点

| 合同 | 位置 | 先做到什么程度 |
|---|---|---|
| ModelSpec | `qwen4/config.rs` | 读取发布 config；字段缺失或标签未知一律报错。必须记录 transformers 默认值与发布值不一致的地方（`hc_lowrank` 320 对 256、`indexer_head_dim` 256 对 128、`split_ngram_parts` 512 对 128），一律以 config.json 为准 |
| TensorCatalog | `loader/safetensors_set.rs` + `qwen4/weights.rs` | 用已抓取的 11 个 header 生成 fixture，CPU 单测覆盖缺 tensor、重复、shape 错、scale 缺失、41 层误判 |
| NumericsProfile | `qwen4/precision.rs` | 列出每个算子的权重、激活、累加、输出精度，以及 KV、indexer、state 的精度；dispatch 时检查实际命中的 kernel 是否符合当前档位 |
| ExecutionPlan | `qwen4/plan.rs` | 40 条 visit 记录，含 PLE 注入位置（layers.1）和 tap 位置；MTP 单独一个 plan |
| StateTxn | **`kvcache` crate**（§4.2） | CPU oracle 先行 |
| MemoryPlan | `mem` + `qwen4/memory.rs` | 按 header 字节实算，分 device、host、pinned、staging 四类记账；用设备峰值做校核 |
| RunReceipt | **`obs` crate** + Lab T63 配方 | 两个后端用同一 schema（§5.3） |

### 4.2 KV cache 与状态事务（`kvcache` crate）

Qwen4 的跨 token 状态（容量 C，按 BF16 参考档计）[事实来自 config，字节数为推算]：

| 组件 | 每 token 或固定量 | 8K | 32K | 200K |
|---|---|---:|---:|---:|
| QSA K/V（10 层 × 2 头 × 256 维 × 2） | 20,480 B/token | 160 MiB | 640 MiB | 3.9 GiB |
| 同上，FP8 / NVFP4 | 10,240 / 约 5,760 B/token | 80 / 45 MiB | 320 / 180 MiB | 1.95 / 1.1 GiB |
| indexer 压缩块（10 层 × 128 维，每 4 个 token 一块） | 640 B/token（BF16） | 5 MiB | 20 MiB | 125 MiB |
| indexer 未满块的原始 key | ≤3 行/层 | 可忽略 | 可忽略 | 可忽略 |
| GDN state（FP32） | 60 MiB 固定，另有 conv 尾部约 3 MiB | 63 MiB | 63 MiB | 63 MiB |
| PLE 历史 | 前 2 个 token id，加 9 行 × 2048 的 conv 历史 | <0.1 MiB | 同左 | 同左 |
| DFlash2 草稿 KV | 5,120 B/token，sliding 2048 | 10 MiB | 10 MiB | 10 MiB |

设计：`StateLayout` 列出每个组件的 dtype、行数、字节、所属模块和回滚方式；`StateTxn` 提供 `begin(anchor)`、`provisional_write`、`commit(n_accept)`、`rollback` 四个操作。各组件的回滚方式：
- **QSA K/V：** 截断有效长度即可，物理行保留，可见性由 `committed_len` 决定。
- **indexer：** 最后一个跨越回滚点的块作废，从原始 key 重算。
- **GDN：** 原地覆盖写，基线方案是"verify 前快照（63 MiB 拷贝）+ 重放已接受的 token"。每步都存 state 需要 k×60 MiB，24 GiB 卡上不现实。
- **PLE：** token 历史与 conv 历史用环形缓冲，容量 ≥ 9 + k_max，回滚时移动指针。

Inkling 现有的 KV ring 和 KV8 **不迁移**，只补一个只读的 `StateLayout` 描述，用于统一显存账本和回执。等 Qwen4 的事务在 M2 通过后，再评估前缀缓存（QX-04）和两模型共用调度（QX-10）是否值得做。

### 4.3 数值档阶梯（细化计划 7.3）

| 档位 | 内容 | 权重显存 [推断] | 用途 |
|---|---|---:|---|
| **P0 `Q4-W4A16-REF`** | 专家 NVFP4 只做权重反量化（A16，FP32 累加，不用 `input_scale`）；非专家保持发布的 BF16；embedding 放主存，按行 gather；QSA KV BF16；GDN state FP32 | 约 21.2 GiB | M1 正确性基线，目标 8K |
| **P1 `Q4-W4A16-Q8D`** | P0 基础上把非专家 dense 投影（GDN 的 qkvz / out、QSA、共享专家的 gate_up / down、PLE 投影、lm_head）改为 Q8_0；v3.0.187 起 HC 混合器、GDN a/b、shared_expert_gate 和 router 保持 BF16，HC 转 Q8_0 另作变体（§2.5 第 1 条），走现有 mma4 路径（Inkling 已证明有收益） | 约 19.2 GiB | 容量与速度档，32K–128K；Q 层对 P0 设 KL 门 |
| **P2 KV 档** | 在 P1 上把 QSA KV 改为 FP8（复用 Inkling KV8 的经验）或 NVFP4（模型训练时用的格式，vLLM 有 SM89 软件路径）；indexer 用 FP8 | 同 P1 | 200K；用长文任务和 Q 层对照决定，倾向 NVFP4，因为这是训练格式 [待验证] |
| `Q4-W4A4-*` | 官方静态 W4A4 语义 | — | 研究用；SM89 没有 FP4 tensor core，不作为首选 |

**v3.0.174 按真实 header 实算**：数据来自 [`qwen4-inspect`](../../tools/q4/results/inspect_20261204T164016Z/inspect_nvfp4_7d83fac.json) 在 NVFP4 `7d83fac` 上的结果，卡总量 23.99 GiB，已扣 1 GiB 安全余量和 512 MiB 上下文预留。表中余量为正表示装得下：

| 档位 | 8K | 32K | 128K | 200K |
|---|---:|---:|---:|---:|
| P0 | 843 MiB | 348 MiB | −1,632 MiB | −3,117 MiB |
| P1 | 2,891 MiB | 2,396 MiB | 416 MiB | −1,069 MiB |
| P2 FP8 KV | 2,974 MiB | 2,727 MiB | 1,737 MiB | 994 MiB |
| P2 NVFP4 KV | 3,009 MiB | 2,867 MiB | 2,297 MiB | 1,869 MiB |

- **设备侧**：专家 NVFP4 占 16.88 GiB。
- **主存侧**：共 20.0 GiB，主要是 19.07 GiB 的 FP8 PLE n-gram 表。
- **结论**：
  - P0 只到 32K，P1 到 128K。
  - 200K 用 FP8 KV 就装得下，不需要靠 4-bit KV 换容量。NVFP4 KV 是否更好，只当作质量问题，由 Q 层对照决定。
  - v3.0.187：P1 不再量化 HC（§2.5 第 1 条），各 P1 / P2 列约少 307 MiB，P1 128K 在 chunk 1024 时不够，要用更小的 chunk。上表和 v3.0.183 的账本在实现 P1 时重算。

预算不够时的处理顺序沿用计划 7.6：先消除重复权重和大临时区，再缩小 prefill chunk，然后才考虑 P1、P2，最后才是 offload。另外，打分模式不能一次性算整段 prefill 的 logits：2048×248,320×4 B ≈ 1.9 GiB，必须按 256 token 分块。

### 4.4 metric 收集与验证（`obs` crate + T63）

- **引擎侧：** `obs` 定义 `RunReceipt` 和 `StepMetrics` 两种类型和一个 JSONL writer。
  - 身份：engine sha、binary sha、模型与资产 manifest、numerics profile、tokenizer 与模板 hash、采样、effort。
  - 负载：suite/case、prompt 字节数、prompt token 数、输出 token 数。
  - 时间：按阶段的 CUDA event，包括 prefill、TTFT、decode 分位数。
  - 显存：账本分类、设备峰值、host RSS、pinned。
  - 推测：每轮 k、接受数（含 bonus）、τ。
  - 质量：nll 总和、字节数、logprob dump 的 hash。

  只有传了 `--receipt` 才输出，不改默认行为。现有 `request_log.rs` 保留，服务侧字段并入同一 schema。
- **Lab 侧：** T63 `lab.py` 增加 `xm_*` 和 `q4_*` 配方，复用现有 `verify` 检查（缺用例、重复用例、负控未失败、hash 不符）。配对统计用 `tools/paired_stats.py` 和 QCB 自带的 bootstrap / McNemar。
- **验证：** 每个配方都要带错误对照（错 tokenizer、截断语料、KV 格式标错），配方必须能检出它们，否则不算通过。

## 5. 两个模型的公共评测底座（XM）

### 5.1 原则

1. **不同 tokenizer 不比 token 级指标。** 内在质量用 bits-per-byte：bpb = Σ nll / (ln2 × UTF-8 字节数)，对同一段文本、同一字节窗口计算。性能同时报 token/s 和 byte/s。
2. **模型差异与实现差异分开。** XM 比的是"模型 + 指定资产 + 指定数值档"。实现误差由每个模型各自的 S/Q/K/X 链负责（Inkling 用已有的 llama.cpp 参考，Qwen4 用 transformers 切片加外部引擎）。
3. **同题、同预算、同工具，各自的推荐配置单列。** 沿用 QCB 的做法：Normalized 赛道固定 system prompt、工具 schema、effort、输出上限和题序；Optimized 赛道允许各自最佳配置，两条赛道不合并排名。
4. **以下游任务为准。** bpb 和 KL 只作诊断，用于解释差异，不作为采用门（见 P02 的发现）。

### 5.2 测量集（XM-00 冻结，内容以合同为准）

| 维度 | 内容 | 两个模型的实现方式 |
|---|---|---|
| E1 内在质量 | bpb：英文长文（沿用 T17/W1 语料）、中文、Java、Python 各若干文档，外加 4K / 8K / 32K 的长窗口（用来覆盖 QSA） | Inkling 用 `astral score / dump-logits`；Qwen4 先用外部引擎，M1 后用自有后端 |
| E2 实现保真 | 各模型对自己的参考：KL、top-1 一致率、按位置的 margin | 各模型自己的链路，不做跨模型比较 |
| E3 性能 | 字节对齐的 prompt（1K/8K/32K/128K 字节档，另报各自的 token 数）；decode 256 token；prefill、TTFT、decode tok/s、byte/s、峰值显存、功耗；有推测解码时加报 τ 和墙钟加速 | 同一个 runner，按 obs 回执输出 |
| E4 任务 | QCB-4090 Normalized 赛道的 12 题套件做 smoke，27/48 题做深比；T60 tiny 8 题闭环；中文 4 题、数学 4 题（计划 10.4）；T17 长文检索 16K–128K | 同一 OpenAI 兼容端点和客户端；greedy 赛道加推荐采样赛道（≥3 个种子） |
| E5 融合诊断 | 逐题联合结果（都对 / 只有 A 对 / 只有 B 对 / 都错）、两者并集的上界、一致率、置信度校准 | 由 E4 的逐题结果计算 |

E5 正是融合的依据。如果并集上界明显高于单个模型，路由或级联才有空间。两个模型词表不同，草稿互用和 logit 融合需要 token 映射，不能直接做 [推断]；蒸馏要等确认集与教师数据隔离后另开合同。

### 5.3 身份、拆分与统计

- **数据拆分：** 开发集（可以反复看）、验收集（里程碑前冻结）、确认集（只在采用决策时跑一次）。来源与许可写进 manifest。
- **身份：** 每次运行写一份 `RunReceipt`。缺少身份字段的结果不进表。
- **统计：** 配对设计，失败和超时都计入分母，报告置信区间；采用门沿用 STRATEGY §4 的预注册方式。

### 5.4 LPW07 确认集

建议**继续封存，不纳入 XM**。
- 理由一：它的价值在于只服务一次 LPW07 确认；以后如果用 Qwen4 作教师做蒸馏（融合方向之一），一旦见过这批题就无法再隔离。
- 理由二：XM 的代码题已有 QCB 和 T60 覆盖。

LPW07 的结论出来后，如果确实需要在同一批题上比较 Qwen4，另开合同只做打分，并登记不再用于任何训练或选型。

## 6. 形式化验证（Lean）的范围

**现状 [事实]：** K20Layout.lean 用 Lean 4.33.1 core + omega 证明了 head 映射、ring 行范围和 KV8 字节区间，并做了两组变异检查，必须失败的都失败了。它是在 darwin arm64 上运行的（见 receipt）。控制机和 4090 上目前都没有 Lean 工具链。早先的决定是"不对 nvcc kernel 做新证明"，本评估保持这个决定。

**做什么：** 在 4090 的新目录里装固定版本的 Lean 4 core（不装 Mathlib，下载后校验 sha256），只在非计时阶段运行。每个定理配至少一个变异，变异必须失败。

| 编号 | 不变量 | 对应的 bug 类 |
|---|---|---|
| L1 | QSA 可见集：所有位置 ≤ i，没有重复，大小 ≤ 4·512+3；i ≤ 2050 时等于全部前缀（稠密等价）；Eq.19 的满块边界 | 读到未来 token、漏掉尾部、块重复 |
| L2 | indexer 块有效性：块 b 有效 ⇔ 4(b+1) ≤ committed_len；回滚后只重算跨越回滚点的块 | 回滚后残留脏块 |
| L3 | PLE 历史环：dilation 3、kernel 4 所需的 9 行全部在环内，环容量 ≥ 9+k_max；回滚后的历史等于从 token 前缀重建的结果；遇 EOS 重置 | 历史错位、只恢复 token id |
| L4 | PLE 表边界：16 个头的 offset_h + prime_h ≤ 总行数，换算到 128 份 × 1,250,028 行时 shard 号和行号不越界（具体常数从 checkpoint 读出） | 哈希越界、头之间重叠 |
| L5 | StateTxn：对任意确定性 step 函数 f，"verify k 个 → 接受 j 个加 bonus → 快照加重放"得到的状态，等于在接受序列上顺序 fold；consumed 边界为 anchor+j+1 | 漏掉 anchor、提前消费 bonus、把全部候选都提交 |
| L6 | MemoryPlan 字节区间：容量 ≤ 204,800 时所有区段在 u64 范围内，不重叠，满足对齐（沿用 kv8ByteRanges 的写法） | 溢出、区段重叠 |

**不用 Lean：**
- 浮点数值：用 S/Q/K/X 参考加冻结的容差门。
- 推测采样的分布等价：CPU 上用有理数精确枚举小词表的全部情况，比 Mathlib 概率论证明便宜得多，也足以支撑结论。
- CUDA 内存安全：debug 构建加边界断言，再跑 compute-sanitizer。

## 7. 计划调整与排期

### 7.1 GPU 顺序（当前队列不动）

1. m（LPW07 训练）已经 **QUEUE_DONE**，6 臂全部 PASS（14:57Z）→ o（K22-A3，14:58Z 开始）→ q（K22-P）→ r（LPW07 评测，约 9.5 h）→ s（K22-T 第 0 步）。预计 12-05 04:00Z 前后跑完 [推断]。
2. s 之后：A3、P、T 中判为 KEEP 的做 G2 和合入，按原规则执行。
3. **XM-01** Inkling 基线（A1 现行主二进制）：E1、E3，加 E4 的 smoke。
4. **XM-02** Qwen4 外部基线：NInfer `cd09a904`，资产为 UD-Q4_K_M 与 Q8_0 n-gram 表。构建和下载放在 r 期间做（r 是评测，不计时；构建用 nice；下载必须在 s 开始前完成或暂停）。如果 NInfer 在 Ada 上跑不起来，记 BLOCKED，改用 Strata `18d4670`。

   **v3.0.173 调整**：首选 Strata 0.2.26（`strata-q4-lite` 0.1.74，CUDA 12 包已下载并核对 sha256）。推荐理由：

   - 它是正式发布，不是 PR head；
   - 上游在 RTX 4090 上做过质量检查；
   - 与 NInfer 用同一份 UD-Q4_K_M；
   - 附带 MTP 草稿，可作为投机解码的外部参照点；
   - 本机生产环境本来就用 Strata，运维上最熟悉。

   限制：Linux NVIDIA 包没有按发布形态上过卡；E1 需要逐 token 的 logprob，Strata 能否提供要等审读包内容后才知道 [待验证]。所以 NInfer 保留作第二参照和 E1 的后备。Strata 在新目录解包，审读后再运行，不动生产安装、服务和 `/data/strata-data`。

   **包内容审读（v3.0.173，只做静态检查，未运行）**：

   - **包内容与环境要求**：包里有 `strata`（517 MB）、`strata-q4-lite`（386 MB）、`strata-vision`，以及随包的 cuBLAS 和 cudart 12。编译架构包含 sm_89，最低驱动 575.51（4090 为 610.57.04）。10 个文件的 sha256 与 `engine-component.json` 一致。解包在 4090 的 `ext/strata-0.2.26/unpacked`。
   - **`strata-q4-lite`**：只读 `.strata` 档位（Compact、Balanced、Ultra），这是另一份量化，不是 UD-Q4_K_M。`--jobs` 是 teacher-forced 模式（[`q4_main.cpp`](https://github.com/Niko1221/Strata/blob/v0.2.26/engine/src/q4lite/q4_main.cpp)）：
     - 每个打分位置写出 top-K 的 id、logit 和 lse，K 默认 256，可用 `--top` 调整。目标落在 top-K 内时 nll 是精确值，`--top` 设为词表大小时任何目标都精确。
     - 每个 job 的打分行数不超过 prefill chunk（`--max-tokens`，默认 256），打分区间还必须在 chunk 末尾结束。
   - **UD-Q4_K_M 路径**：由 `strata` 主二进制运行（[`docs/QWEN4_35B.md`](https://github.com/Niko1221/Strata/blob/v0.2.26/docs/QWEN4_35B.md)）。先用仓库的 `qwen4_split_gguf.py` 切出 40 层 trunk 视图，再用 `iq_pack.py` 打包，PLE 表从第 2 个 shard 读（`--ple-gguf`）。这两个脚本不在发布包里，要从 v0.2.26 tag 取并审读后再用。主二进制帮助里有 teacher-forced 的 `ppl` 模式，但相邻的报错都以 `hy4_flash` 开头，是否支持 qwen4exp 未核实 [待验证]。
   - **MTP**：发布的 Q8_0 sidecar 要用 `tools/mtp_qwen4_rt.py` 转换。官方在 V100 上的数据：`--spec 4` 接受率 40.3%，decode 快 6%–27%。

   **XM-02 的建议落法**：

   - E3（计时）用 Strata 主二进制跑 UD-Q4_K_M，与 NInfer 用同一份资产。
   - E1 的精确 nll 由 NInfer 给出；Strata 主二进制确认能逐 token 打分后再补。
   - `.strata` 档位需要比较时，在 XM-00c 新增 profile，用 q4-lite 的 `--jobs --top <词表大小>` 打分。

   **NInfer 核实（v3.0.175，[`docs/qwen4-35b-a3b.md`](https://github.com/Neroued/ninfer/blob/cd09a904/docs/qwen4-35b-a3b.md)）**：仓库是 `Neroued/ninfer`，`cd09a904` 是合并 #400（`iamwavecut/dev/qwen4-dense`）的提交。

   - **资产**：之前写的"与 Strata 用同一份 UD-Q4_K_M"需要补充：NInfer 要把 GGUF 转成自己的 artifact。矩阵块逐字节保留，只有 HC 矩阵统一成 Q8_0 行；n-gram 表即 Unsloth 的第 2 个 shard。
   - **A6000 上的官方核对**：
     - perplexity 为 6.586407，与 llama.cpp `1579b02` 的 NLL 相差 0.35%；
     - decode 115 tok/s，MTP（3 个草稿）143 tok/s，接受率 50.5%；
     - GPU 权重 21.4 GiB，workspace 2.38 GiB。
   - **对 XM-02 的影响**：
     - `ninfer-perplexity` 可以给出 E1 式的 teacher-forced NLL，逐 token 输出格式待查 [待验证]。
     - 4090 只有 23.99 GiB，大概率要用 `--expert-residency host` [推断]，所以 NInfer 的 E3 不能当作全部在卡上的速度。
     - llama.cpp 主线（`1579b02`）也已支持 Qwen4 GGUF，可作为第三个数值参照。

   **E1 的打分路径（v3.0.176，XM-00c）**：NInfer 和 Strata 都给不出计划窗口上的逐 token 精确损失。

   - `ninfer-perplexity` 按自己的 context/stride 协议打分，只报汇总值。
   - q4-lite 的 `--jobs` 只保留 top-K 加 lse。

   因此 E1 改用 `tools/xm/llama` 的 `xm-llama-score`：在 llama.cpp `1579b02` 上实现与 `astral xm-score` 相同的协议，对整个词表算 f64 log-softmax。E3 的主参照仍是 Strata；llama.cpp 的 E3 是同一 profile 的副产品，有 3 层专家放在主机内存，不代表全部在卡上的速度。
5. **Q4 WQ-A**：前提是 M0 的 CPU 部分完成。计划的 14 GPU·h 预算（WQ-A 到 F）保留，Qwen4 自用，不占 LPW07 的额度。
6. 暂停与后移：Inkling 新的 K 线探索在 A3/P/T 结案后暂停；T38、T60 R02、JU01 排到 Q4 M1 之后；K22-T 如果 GO，第 1 步排到 XM-02 之后。

### 7.2 CPU 立即开始（不占 GPU，不扰动计时）

| 任务 | 内容 | 先后 |
|---|---|---|
| Q4-00 | 新分支 `q4-m0`（从 main `4a2d128` 起）与独立 worktree；ADR；资源隔离（独立 `CARGO_TARGET_DIR`、模型目录 `models/qwen4/<repo>@<rev>`） | 第 1 步 |
| Q4-01 | ModelSpec 与 reference 清单：按 §2.2 修正；transformers `4906c77` 加官方 tokenizer 作为 S 层 oracle；冻结 gate_contract 流程 | Q4-00 之后 |
| Q4-02 | 多 shard catalog 和 inspect，用已抓取的 header 做 fixture | 与 Q4-01 并行 |
| Q4-03 | 量化 adapter（ModelOpt → 引擎 NVFP4 布局）的 CPU 小 fixture；按 header 实算 MemoryPlan，给出 P0、P1、P2 三档的分项账本 | Q4-02 之后 |
| Q4-04 | ExecutionPlan、StateTxn 的 CPU oracle（`kvcache` crate） | 与 Q4-02/03 并行 |
| Q4-TK | tokenizer：官方 Python 实现作 oracle，Rust 实现做 parity；先在 4090 的 CPU 上建 venv（新目录，`-I` 运行） | 与 Q4-01 并行 |
| Q4-LN | Lean L1–L6 | Q4-04 之后 |
| XM-00 | 冻结 XM 合同：数据、配方、`RunReceipt` schema、错误对照；`obs` crate 最小实现，Inkling CLI 加开关控制的回执输出 | 立即 |

本机只有 2 核 1G，只用来编辑代码和做轻量检查。Rust 构建与单测在 4090 上用 nice 运行，且只在非计时阶段（r 期间或各队列之间）。4090 有 234 GB 可用磁盘和 57 GB 可用内存，足够容纳 NVFP4 资产（46.9 GB）、草稿（约 0.8 GB）和 XM-02 用的 GGUF（约 45 GB）。下载放在 r 期间。

### 7.3 里程碑重估

- **M0：** 计划估 2–4 人日。加上 Q4-TK、XM-00 和 Lean，估 4–6 人日 [推断]。
- **M1：** 计划估 7–12 人日，维持不变。主要风险依次是 ModelOpt 布局适配、QSA 增量状态和显存。
- **复估节点：** Q4-03 完成后、Q4-11 完成后各重估一次。

## 8. 待验证清单

| 项 | 由谁关闭 |
|---|---|
| ModelOpt E4M3 scale 布局能否无损转换到引擎的 NVFP4 kernel（含 `mat_scale` 映射）。v3.0.181 的 `qwen4-ref` 已在真实权重上印证反量化的语义（低半字节是第 2i 个值，e2m1 × E4M3 × `weight_scale_2`），与 llama.cpp 的逐 token NLL 差均值不超过 0.11；kernel 侧的布局转换仍待验证 | Q4-03 |
| P0 档在 8K 下的实际峰值显存（含 CUDA context、工作区和 graph） | WQ-A |
| ~~mRoPE 在纯文本时与 1-D RoPE 等价~~ **已关闭（v3.0.179）**：纯文本时 4 行 position_ids 相同，`recomposition_frequencies` 从相同的行取频率，结果与 mrope_section 无关；QSA 夹具用 1-D RoPE 的参考实现逐值对上 | Q4-07 |
| QSA top-k 的同分顺序：transformers 不规定，参考实现取编号小的块（v3.0.187：TandemEngine 的 CPU 参考与 GPU kernel 也取编号小的块）；SGLang 和 vLLM 的 kernel 怎么处理同分，长上下文里切点落在 relu 后为 0 的分数上是否常见 | Q4-07 的 GPU 部分（在真实权重上统计切点处的同分） |
| RoPE 角度的舍入：transformers 用 f32(位置) × f32(inv_freq) 计算，200K 位置上约有 0.01 rad 的相位舍入；GPU kernel 是否照此舍入 | Q4-07 的 GPU 部分 |
| DFlash2 tap 的定义：下一层 attention 输入（实际在 20/24/28/32/36 取值），还是第 k 层输出的流均值（19/…/35）（§2.4） | Q4-11（在固定 token 上对照两种特征和第一轮草稿候选）。v3.0.187：TandemEngine 按输出流均值运行，AL 3.10 / 2.82，没有对照。v3.0.190：SGLang PR #55182 按 block-input 取（§2.6），上调为强推断，A/B 仍做 |
| Strata 0.2.26 包里的 `strata` 主二进制能否在 4090 上运行 UD-Q4_K_M（先用仓库脚本切出 trunk 视图并打包）；它的 `ppl` 模式能否给 qwen4exp 逐 token 打分（`strata-q4-lite --jobs` 只吃 `.strata` 档位） | XM-02 |
| NInfer `cd09a904` 能否在 4090 上运行 Qwen4 UD-Q4_K_M | XM-02 |
| NVFP4 KV 与 FP8 KV 在长文任务上的差异 | QX-01 |
| QSA indexer 的实测显存与账本之差。v3.0.183 起原始 key 为环形缓冲，打分缓冲上限 32 MiB，账本按实现计数（修复前 200K 时有约 1.2 GiB 未计入，见 07 的 Q4 M1 行） | Q4-09（16K 峰值）、Q4-10（32K 以上） |
| 社区的 MTP 数据（GPT 反馈转述，v3.0.183）：单 4090、llama.cpp、UD-Q4_K_XL、配置 32K，单 token MTP 把解码从 127.6 提到 149.6 tok/s，更深的草稿没有更快。原始链接没有随反馈给出，standard 检索也没找到，检到的只有 Qwen3.6-35B-A3B 在 4090 上不开 MTP 约 120 tok/s 的数据。release 带 1 层 MTP（`mtp_num_hidden_layers` = 1，`mtp.*` 共 1.72 GB）。处理：M2 把 k = 1 的 MTP 留在对照组，与 DFlash2 同口径测量；这组数字只作参照，不作为本引擎的目标，也不代表真实 32K 输入下的速度 | M2（Q4-11 前后的投机对照） |
| P1-HC：HC 混合器转 Q8_0 后对 P0 的 KL 和草稿接受长度（TandemEngine 的 int8、每 64 值一组使 KL 约为 3.7 倍，code 的接受长度减半；§2.5 第 1 条） | P1 的 Q 层 |
| QSA K/V 用 f16 的范围：各 QSA 层 K、V 的最大绝对值（TandemEngine 用 BF16） | Q4-10 |
| §2.5 第 3 条的 prefill 性能候选在 sm_89 上的实际收益 | Q4-10、QX-02 |
| GDN state 用 FP32 还是 BF16 对输出的影响（config 与 SGLang 命令不一致） | Q4-01 的 Q 层 |
| 草稿 KV 用 f16（我们的 Inkling 路径）还是 bf16（SGLang 配方）对接受长度的影响（§2.6） | Q4-11 的 GPU 部分 |
| 专家分页（每层常驻部分专家，其余在主机内存）在 4090 上换 200K 容量的速度代价（SGLang 16 GB 实验档，§2.6） | 未排期，M2 之后评估 |
| 官方 tiktoken tokenizer 与 Rust 实现的 parity | Q4-TK |
