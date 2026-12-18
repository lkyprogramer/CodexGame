# 外部方案核实（v3.0.32 · 2026-11-29）

这一轮核实 5 份新增方案文档，均在仓库 `docs/` 下（提交 `8e5db0b`，原件不改）：

| 简称 | 文件 |
|---|---|
| GN | `Inkling_4090_GN_Kernels_Data_Movement_Exploration_Plan_20261128.md` |
| CIRU | `Inkling_4090_CIRU_Incremental_Exploration_Plan_20261129.md` |
| DCA | `Inkling_4090_DCA_Depth_Reuse_Exploration_Plan_20261129.md` |
| LCV | `Inkling_4090_Loop_Compressed_Vocabulary_Assessment_20261129.md` |
| LPW | `Inkling_T35_LPW_Exploration_v1.md` |

**核实方式**：5 份全文通读；代码事实对照 fork `6ae0d2b`（本轮 K18 第 2 步与计时修正之后）；性能前提对照 T42、K18 的原始记录；外部材料按文档固定的 SHA 取到本机 `/root/github/inkling-research/`（gn-kernels `be171b4`、BytePiece `d09ed7c`、Unsloth `dd63efc`、CIRU Unbound `632ca1b` 的 6 个文本文件、论文 arXiv 2611.33468v1 的 HTML），未编译、未运行。4 份文档以 `b0f65b0` / `d1f4012` 为基线，K18 第 2 步、计时修正之后的状态都比它们新。

## 1. 结论

| 文档 | 主要内容 | 判定 | 去向 |
|---|---|---|---|
| GN | 数据搬运微优化；严格判定器 | **部分采纳** | K19（DM-01）、K13 附加项（DM-02）、T51（DM-00 的轻量版）；DM-03 / DM-04 不做，DM-00 的重型部分（dm-state、dm-replay、独立 JSONL 平台）不做 |
| CIRU | 随机采样：plain sampler → C1 目标采样匹配草稿 → 可选 C2 稀疏概率提案 | **采纳 C1 路线，C2 暂缓** | T50；K18 / K13 的数值门要求不变 |
| DCA | 首遍 depth mix 来源分数复用（A / B / C） | **NO_BENEFIT（上界不过门）** | 记入 K3 附注；不做 D01–D07 |
| LCV | 循环模型专用压缩词表 | **DEFERRED（仅保留 CPU 审计入口）** | R16 |
| LPW | 用深循环监督训练共享核心的少遍 LoRA（写回） | **采纳为独立任务，按 LPW00–03 分段，门限收紧** | T52（原 T35 的少遍档位） |

对原计划顺序的影响：主线仍是 K18 → K15 → K13 → K14 → T47，两项插入——K19 紧跟 K18 第 4 步（一次构建、几十分钟测完）；T50 排在 K13 之后、K14 之前；T51 与 T49 为 CPU 项，随时可做；T52 排在研究线 T39 之后、T37/T40 之前。

## 2. GN：数据搬运（K19、K13 附加项、T51）

| GN 的判断 | 核实结果 | 证据 |
|---|---|---|
| `t45-diff` 发现差异也返回成功 | **属实** | `main.rs` `cmd_t45_diff`：打印 `first difference` / `row 0 identical` 后无条件 `Ok(true)`；`cmp` 取两边较短长度比较，长度不等不会报错 |
| `t16_g2.sh` 子步失败可能被掩盖 | **属实** | 脚本只有 `set -u`，各子步返回码不汇总；目前靠人工读原始输出判定，没有 fail-closed 汇总器 |
| `gemm_items` 权重用普通 `__ldg`，旧 `gemv_fp4_smem` 用 L1 no-allocate | **属实** | `gemv.cu` 534–640 行全部 `__ldg`；1165–1180 行为 `ld.global.nc.L1::no_allocate` |
| `gemm_mma3` 的 B 激活按 64 行满块搬运，不看实际行数 | **属实** | `gemm_mma3` 的 load lambda 循环到 `MMA_TOK * 8`，行号 `min(tid, count-1)` 补齐，count ≤ 8 时 8 个 m16n8 tile 只有 1 个有效 |
| 收益 | **未测**。`gemm_nvfp4_items` 在 T42 的 verify（旧 `df7f95b`）占 GPU 时间 37.2%，`gemm_nvfp4_mma3` 在 2K prefill 占 45.5%，所以值得试；上限估计见 §7 | `tools/t42/results` |

采纳方式：
- **K19（新）**：`gemm_items<NVFP4>` 的 `qs` 加载改为 `ld.global.nc.L1::no_allocate`（只改 qs，不动 aux，输出逐位不变；用旧 `gemv_fp4_smem` 里的写法）；同一次构建里带上 DM-02。测法沿用 K18 的 `nsys` 测时变体，不依赖 ncu 计数器（4090 上不可用）。
- **K13 附加项（DM-02）**：`gemm_mma3` 的 B 搬运改为只搬 `ceil(count/8)` 个 tile；count 小于 64 的尾块才省。上限：按每专家平均 128 token（2K 块、top-8、128 专家）估，尾块占比有限，需先统计真实 count 分布。对 `gemm_nvfp4_mma2`、`mma` 的同类写法一并检查。
- **T51（新，CPU）**：`t45-diff` 在有差异、长度不等、slot 不一致时返回非零；G2 增加一个 fail-closed 汇总脚本（缺任一子步输出即失败），用一个故意坏掉的副本做负控制。GN 提出的严格 JSONL 平台、dm-state、dm-replay 没有相应规模的收益，不做。
- **不采纳**：DM-03 / DM-04 没有 SASS 证据；DM-01 / DM-02 先测，没有收益就不再做地址审计。

## 3. CIRU：采样（T50）

核实结果：

| CIRU 的判断 | 结果 | 证据 |
|---|---|---|
| API 接收但忽略 temperature / top_p / seed | **属实** | `crates/api/src/lib.rs` 第 10 行注释；`Job` 里没有采样字段 |
| C1 只需替换 `next_all` 的产生方式 | **属实** | `astral_dsp_accept` 只比较 `token[j+1] == next_all[j]`，不依赖它来自 argmax；`next_all` 由 `argmax_rows`（verify）与 `argmax`（decode 最后一行）产生 |
| 有效词表 200058、对齐 201024 | **属实** | `argmax` / DFlash2 的候选均已只看前 `cfg.vocab` 行，padding 行不会被选中 |
| `spec_round_logits` 会把 k 变化后的尾行当有效行 | **属实但无害** | 按 `sp.k+1` 读；唯一调用者 `dump-verify-logits` 强制 `ASTRAL_SPEC_FIXED=1`。T50 落地时一并改成实际行数 |
| DFlash2 的 softcap 在修正之后、embedding 需要 embed_norm | **已实现** | `dflash2.rs` 加载时要求 `selector_softcap_mode == "after_correction"`；mask 行与 anchor 都过 target 的 `tok_norm` |
| K18 下一步是多 query 共读；200K 场景草稿速度 133.7 / 108.3 tok/s、跨 session 波动约 9% | **部分过时 / 错误**。K18 第 2 步合入的是 verify 多行共读一次 KV 读取（q_len 部分）；1 个 KV head 带 3 个 query head 的 GQA 共读仍未做，留在 K18 后续；这些速度出自 v3.0.29 的计时，v3.0.31 已更正（DFlash2 192.5、DSpark 131.2），“9% 波动”是计时缺陷造成，已在 v3.0.31 撤回 | 07 记录、`remeasure.txt` |
| CIRU overlay 的 Coda 量化、NVFP4 KV、W8A16 GEMM | **与本项目无关**（200K 上限、SM120、KV4 排除），不引入 | — |

采纳方式（T50）：
- **采样器用 Gumbel-max，而不是 CDF**。每个 token 的噪声 `g = -ln(-ln(u))`，`u` 由 Philox4x32-10 按 (seed, 绝对位置, token id) 生成，`argmax(logit / T + g)` 即一次分类采样，与现有 `argmax_rows` 同结构，没有排序、没有累加顺序问题；top_p 再用二分阈值（约 30 次对 200K 向量的扫描）定核，不需要排序。
- **路径耦合是免费的**：T45 保证 decode 与 verify 的 logits 逐位一致，噪声又只取决于 (seed, 位置, token id)，所以 plain、不同 k、不同草稿器、不同 session 在相同 seed 下的输出应逐 token 相同；可以直接当门，比 CIRU 的“分布等价”更强。
- **范围**：T = 0 完全走现路径（逐位不变）；T > 0 支持 temperature、top_p、seed、min_p 可选；其他采样参数返回 400。C2（稀疏 q 的残差接受）只有在 C1 测出接受率明显不足时才开。
- **门**：①T = 0 与 G2 逐位不变；②同 seed 两次、plain 对 spec、k = 3/6/7、DFlash2 对 DSpark：token 序列逐个相同；③不同 seed 序列不同；④小词表 CPU 枚举与 GPU 采样频次的 χ² 检验，含故意坏掉的负控制；⑤每行采样耗时进 profile。

## 4. DCA：首遍 depth 来源复用

核实：代码事实全部属实（`mix` / `mix_rms_q8` 均为 `block = next_multiple_of_32(dim/4)`，D = 2304 时 576 线程；每遍 96 个 source 分数，其中 56 个固定；28 个 depth reader），工作量计数可复算。性能上界（用 T42 的原始热点表，不依赖任何新测量）：

| 负载 | depth-mix 类 kernel 占比 | A 的可消除份额上限 | 端到端上限 |
|---|---:|---:|---:|
| 1K plain decode（`dec1000`，`df7f95b`） | 379.4 µs / 8082 µs（不含跨遍消息 mix 61.9 µs） | 112/288 | 1.83%（把全部 mix 时间当作 score） |
| DSpark / DFlash2 verify 轮（T42 spec 汇总） | `mix_rms_q8` 2.0% + `mix` 1.9% | 112/288 | 约 1.5% |
| 2K prefill（T42） | `mix_rms_q8` 2.5% + `mix` 2.4% | 112/288 | 约 1.9% |

A 只省 score 阶段中 E / P 两个来源（112 / 288 = 38.9%），还要扣除缓存读写、首遍额外写出与逐位一致的测试成本；B 省 2 次 launch（约 10 µs，0.1%），C 依赖 A 且更小。三者都达不到既有 +3% 门，**按文档自己的 D00 规则记 NO_BENEFIT，不进入实现**。文档对 K3 / T24 的去重与“不改 softmax、不跳过 controller”的边界表述正确。

可复用的一点：DCA 的“用历史热点表先算 Amdahl 上界，再决定要不要写代码”正是 T42 以后的做法，继续沿用。

## 5. LCV：压缩词表（R16，DEFERRED）

- 判断正确：词表缩小不等于 token 减少；输入压缩要经过模型适配；本项目没有训练闭环，且主线收益在 KV 与 kernel。
- 核实：本机 `inkling-native` 的 `tokenizer.json` 中 `normalizer` 为 null，与文档的前提一致，所以 NFC 风险（BytePiece 会做 NFC）是真实风险，但只在采用 BytePiece 时出现；`MAX_CONTEXT=132096` 的硬限制已过时（T44：`MAX_CONTEXT_KV8 = 205824`，8 个全局 visit 的 KV8）；文档引用的 16640 B/位置是旧量化计划里的 FP8-head codec，T44 实现是每 (行, KV 头) 一个 f32 scale：每 visit 的 K+V 为 `width + 4·kv_heads` 合计 2112 B（`kv_cache_len`，与 128K 实测 264 MiB / visit、200K 412 MiB / visit 吻合），8 个 visit 合计 16896 B/位置。
- 不做的理由：200K 上限下没有容量需求；需要训练框架（可微参考）；且没有任何真实工作负载的 token 压缩率数据。
- **唯一保留的动作**：文档的“阶段 0 CPU 审计”（真实负载上原 tokenizer 与若干候选的压缩率曲线）可以在没有 GPU 的情况下做，但只有当用户提供真实 trace（API 请求日志或代码仓库样本）时才值得做；在 [07](../../docs/07_tasks.md) 研究表的 R16 行里作为重开条件（R16 只登记在 07；06 的 R 表只到 R15）。

## 6. LPW：深循环监督的写回（T52）

论文核实（arXiv 2611.33468v1，OLMo-2-1B 改循环模型，4 / 8 / 32 平均深度）：

| LPW 引用 | 结果 |
|---|---|
| 4 遍 GSM8K 56.18% → 62.70%（深监督、1 遍训练） | **属实**（表 1 / 3） |
| 同条件 1 遍教师仍有收益 | **属实但更小**：59.29%（表 6） |
| 仅后续遍使用新块能恢复全部收益（011） | **属实**：56.25 / 62.47 / 62.70（§3.2） |
| 深度训练（4 遍反传）不如 1 遍训练 | **属实**：56.86 vs 62.70；末遍截断 56.63 |
| 无固定输入注入的模型上优势消失 | **属实**：Ouro（不重复注入固定表示）写回后 m = 4 从 79.68 降到 77.18；消融组（无注入模型、注入的轨迹）1 遍 54.74 对 4 遍 54.81，优势消失 |

Inkling 属于“每遍从 prelude 重启并读上遍消息”，介于“固定输入注入”与“无注入”之间，是推断而非事实，列为首轮要验的假设。

核实的工程事实：
- **可微参考的最大障碍已降低**：v3.0.21 记录“缺的是 NVFP4 反向 GEMM”。Unsloth `dd63efc` 的 `inkling2_packed.py` 已在 `UNSLOTH_INKLING2_PACKED_EXPERTS=1`（`load_in_4bit=False`）下保留专家的 NVFP4 / MXFP8 原始字节，冻结专家的输入梯度应由 `unsloth_zoo` 的 `Nvfp4ExpertParam` 提供（这个包在本机没有读，需要在 4090 的 venv 里实测，是 LPW02 的第一个检查项）。AGPL-3.0，只能当工具用，不能抄进 fork。
- 该路径拒绝 varying-loop GGUF（`gguf_packed_archs.py` 411 行），只支持 native checkpoint，符合 LPW 的选择（A4 `varloop-native`）。
- `o_proj` 别名会同时选中 `o_proj.gate_proj`（`inkling2.py` 52 行），LPW 的“显式叶子名单”要求是必要的。
- `enable_spec` 在 R2 会因 `taps[3] != n_slots` 直接报错（`inkling.rs` 897 行），LPW 的“少遍首轮用 plain target”正确。
- LPW 引用的 200K 草稿速度来自旧计时，以 v3.0.31 为准；A4 `varloop-native` 已在 4090 上（80 GB 可用磁盘）。
- AD-G0 门未过只约束 T35 的自适应深度部分；LPW 是“固定深度写回”，不重开 T33 / T34。

采纳（T52，研究线，T39 之后）：LPW00–LPW03，每段都有停止条件，GPU 预算总计 ≤ 10 小时，先做 LPW00（合同）、LPW02（4090 上的 venv、packed 加载、梯度与成本探针，约 2 小时，需要先确认 CUDA 版本兼容，不动驱动）与 LPW01（128 题深度信号，R1 / R2 / R3，复用 T32 的 `ls-diag` 记录）；LPW03 首轮（3 遍教师 / 1 遍教师两臂）放在这两个都通过之后。sidecar 与 Rust 接入（LPW06）不在首轮范围内，等 H1（深监督有额外收益）成立再谈。

## 7. 对收益判断的补充估算（推断，未测）

- K19：`gemm_nvfp4_items` 占 verify 37.2%（T42 旧数据），decode 同路径；若 no-allocate 使该 kernel 快 5%–10%，端到端上限约 2%–3.7%。
- DM-02：2K prefill 的 `gemm_nvfp4_mma3` 占 45.5%；若尾块浪费占 B 搬运的 1/5，且 B 搬运是主要等待，prefill 上限约 4%；这是上界，通常更低。
- T50：每轮多一次 200K 词表的 Gumbel 扫描 × 行数，估计几十 µs，占 11–20 ms 的一轮不到 1%。
