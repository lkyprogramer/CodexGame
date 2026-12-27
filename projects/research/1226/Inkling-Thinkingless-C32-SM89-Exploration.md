# Inkling-2-Mini Thinkingless × C32：循环感知权重编辑与等任务成本优化专项探索方案

> 版本：2026-12-27 · 独立探索文档 · 供后续独立 Agent 直接派发、执行与验收\
> 研究对象：RTX 4090 / Ada SM89，Inkling-2-Mini 原生循环模型；不是 Qwen4 生产替换方案。\
> 本文为只读调研及实验设计。未执行 GPU 实验、未下载完整模型、未修改任何仓库或生产配置。所有新增阈值均为建议预注册门，不是已经通过的验收结果。

## 0. 执行摘要与决策

**核心判断：优先验证 Thinkingless 的小适配器，暂不更换模型。** 它可能解决 Inkling 反复生成思考文本导致的任务级耗时问题；与已经探索的 C32（降低每个 token 的循环计算量）作用于不同的计算轴。最有价值的结果不是将两个宣传倍率相乘，而是经任务级配对实验确立：在固定模型能力、相同上下文和合法工具交互下，模型是否以更少的生成 token 完成同一任务，以及这种改变是否能在 R2 上保留。

本方案建议四道关：

1. **IT00–01：CPU 优先**：锁定原版、编辑版、正交对照；验证真实权重格式、低秩因子、方向、尺度、BF16 合并和 Q8 量化误差，以及模板和循环拓扑不变。
2. **IT02–03：最小独立 R3 对照**：复用已有原版 Mini，加载约 106 KiB 的 GGUF 编辑或等大小正交对照，在同量化下测 high/xhigh、真实正确率、生成量、秒/成功、截断；再拆 L0/四个循环层和各遍次的因果贡献。
3. **IT04–05：引擎移植与草稿验证**：只有前述实验达标，才在 Astral fork 的 Inkling 路径增加限定五矩阵的离线补丁或可选低秩叠加；分别测 DSpark、已有 R3 DFlash2 的候选接受率与真实吞吐，保留原模型回退。
4. **IT06–07：C32 × Thinkingless 因子设计与论文拓展**：先验证 C32 R2 的真实多 token 行为，再做完整 R3/R2、控制器与编辑因子交互。若原适配器不能迁移到 R2，才考虑无梯度的针对 R2 重新拟合，而不是盲目迁移或缩减循环次数。

优先级依据：用户现有 C32 A100 结果显示 R3→R2 可把 48 次物理层访问减至 36 次，但自由生成质量尚待验证；LoopQuant 找到 Pass 1 与 o_proj 是激活量化敏感源；Thinkingless 恰好选择这类投影，且编辑文件极小，故应先用最便宜的实验验证真实普适性。

**副结论：不要求留出固定 4 GiB 空闲显存；以实际稳定运行、完整上下文、主/子会话容量和峰值预算为准。** 但必须遵守当前用户实验纪律，任何需要占用 4090、停生产、额外云 GPU 或大文件下载的步骤须由后续执行者按台账规则申请窗口，不得在本文交付时自动启动。

---

## 1. 版本锁定与证据等级

| 对象 | 固定版本/入口 | 可证实的范围 |
|---|---|---|
| Thinkingless 原始发布 | [96a512d68c85ebf5adeff07197b2cfc09f5cfb5d](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/tree/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d) | 模型卡、配置、适配器元数据及文件对象标识 |
| Thinkingless GGUF | [aa4c6548d0b6da0ad8a0d250276aebd72308116c](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless-GGUF/tree/aa4c6548d0b6da0ad8a0d250276aebd72308116c) | 12 种量化、两个小 GGUF 适配器和作者声明的五矩阵 BF16 保护 |
| 官方 Mini | [thinkingmachines/Inkling-2-Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) | 原版 post-trained 权重；执行前固定真正对应的 revision 和文件 SHA256，不使用滚动 main |
| 引擎 | [ebb983aea0a6ec027587de37315880430cdd9d32](https://github.com/lkyprogramer/inkling-4090-engine/tree/ebb983aea0a6ec027587de37315880430cdd9d32) | 2026-12-27 09:04 北京时间重新检查 main，对应当前源码 |
| 台账 | [13a21e3260a0677029fbbab1b5de01c92f5dfca6，v3.0.523](https://github.com/lkyprogramer/CodexGame/tree/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger) | 4090-report 当前 HEAD；既有实验、当前质量验收状态 |
| C32 原始探索包 | [Colab A100 Loop Exploration](https://github.com/lkyprogramer/CodexGame/tree/13a21e3260a0677029fbbab1b5de01c92f5dfca6/projects/inkling/Colab_A100_Loop_Exploration_20261224) | 真实 NLL、控制器/草稿/LoopQuant 原始回执及后续路线，而非已部署结果 |
| 运行纪律 | [ledger/AGENTS.md](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/AGENTS.md) | GPU 窗口、文件预算、过程验证、回执和恢复要求 |

证据等级：**F** = 可直接从固定源码、权重元数据或台账核实；**A** = 作者公开的实测、自述或发布数据，尚未在用户环境复验；**I** = 从事实推导但尚未实验的机制/收益；**P** = 本文建议的后续设计和门槛。

Astra 6.2 Max 专项审计和主审共同核对了模型卡、HF 文件树、两个 GGUF 适配器、元数据、最新引擎转换器与台账。额外后台分析复核了跨 effort 最优对比和 rank-1 文件体积疑点。没有把任何 L4/A100/H100/Tinker 数据伪装成用户 RTX 4090 实测。

## 2. Thinkingless 到底改了什么

### 2.1 模型结构与循环不变

官方 Mini 为约 26.4B 参数的 MoE，24 个物理层，循环核心为半开区间 [6,18)，每个 token 原生固定 R3：

    0..5，随后 [6..17] 第 0 遍、第 1 遍、第 2 遍，最后 18..23
    层访问数 = 6 + 12 × 3 + 6 = 48
    R2 = 36 次；R1 = 24 次

[固定 config](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/config.json) 仍为 3 遍且 is_varloop=false。配置、量化配置、模板、tokenizer、generation_config、权重索引以及 635,801,416 字节的 mtp.safetensors 的 HF 文件对象标识与对应的官方 Mini 一致。主权重分片为 19,526,019,168 字节，大小一致、对象哈希不同；不应据此声称独立逐张量验证了只有五矩阵发生变化。IT00 将对此做完整核验。

**F/A：** 作者说明仅改动五个 BF16 attention 输出投影（attn.wo_ud.weight），专家张量 NVFP4/MXFP8 不变，未执行梯度训练。发布的是合并后的完整权重和可选原始 F32 适配器。不能把它描述为动态早退出、减少 loop、MTP 改造、全模型低秩重新训练或彻底禁用思考。

### 2.2 数学解释与实际注入位置

设物理层 l、遍次 p 的注意力输出投影输入为 x(l,p)，原矩阵 W(l)。有效 rank-1 delta 可表示为：

    ΔW(l) = b(l) a(l)^T
    y_edit = W(l)x + λ_edit b(l) [a(l)^T x]

其中 a、b 的实际形状、方向、缩放与序列化格式以 IT00 检查为准；不要假定 HF 的 LoRA A/B 已经是紧凑矩阵，也不要在解析时重复乘 alpha/rank 或训练元数据 lam。λ_edit 是后续建议的实验强度，作者 scale 为 1.0，lam=0.01 是公布的拟合参数，不是推理强度。

权重在各遍共享，故虽然给定输入方向可以使不同状态产生不同幅值，实际修正并非显式 if p>0。它的状态选择性来自内积，而不是执行图上的条件分支。R3 输出长度变短可能来自提前生成答案、终止倾向变化、表达更精炼、搜索路径变化，或确实减少无效反刍；仅凭生成长度不能分辨这些原因。

[作者 meta.json](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/adapters/meta.json)：

| 物理层 | 位置 | 拟合有效秩 | 第一奇异值能量比例 | 正样本投影 | zero/positive leak | delta 范数 |
|---:|---|---:|---:|---:|---:|---:|
| 0 | 循环外前缀层 | 1 | 0.9380 | 0.9364 | 0.0000 | 0.1368 |
| 11 | 循环内，全局注意力 | 1 | 0.7572 | 0.6982 | 0.2121 | 1.9275 |
| 12 | 循环内，SWA | 1 | 0.7413 | 0.7113 | 0.0945 | 0.5859 |
| 16 | 循环内，SWA | 1 | 0.7248 | 0.6079 | 0.0393 | 0.6274 |
| 17 | 循环内，全局注意力 | 1 | 0.8291 | 0.4379 | 0.0511 | 0.8286 |

拟合 target_passes=[1,2]、rank=1、zero_weight=1.0、penalize_ans=false。用代码原生的 0-based pass 编号表示，切勿与台账 LoopQuant 中人类 1-based “Pass 1/2/3” 混淆。L0 只有一次物理访问，不是循环核心。特别是 L11 的泄漏指标 0.2121，不应称“精确隔离第一遍”。元数据语义尚无完整拟合程序公开佐证，表内统计是作者报告，不能视作新任务的实测泄漏率。

正交对照 [control_meta.json](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/adapters/control_meta.json) 报告等范数且编辑/对照方向余弦约 10^-9。它支持方向相关效应，却不能锁定“循环后期减少重复验证”这一特定解释。至少需要 L0/core 消融、按遍次轨迹观测、独立题族、干预与对照来建立机制。

### 2.3 两种压缩轴与两个误区

| 维度 | Thinkingless | C32 | LoopQuant | 自投机/外部草稿 |
|---|---|---|---|---|
| 改什么 | attention o_proj 方向 | 跨遍 controller/query delta | 激活表示和精度 | 每轮 proposal/verify |
| R3→R2？ | 否 | 是 | 不改语义深度 | target 决定 |
| 主收益 | 减少完成任务生成步 | 减少每 token 层访问 | 减少内核/带宽耗时 | 减少 target 调用 |
| 行为等价？ | 否，分布有意改变 | 否，质量需验 | 数值变更，需门 | 对同目标严格验证才可称 lossless |
| 可独立验收 | 等任务正确率及秒/成功 | 同题 NLL + 多 token | activation KL + 真性能 | accept/round、秒/成功 |

误区一：把作者 22% token 缩减说成 tok/s 加速 22%。每 token 计算深度仍 48 次，只有任务总步数可能下降。

误区二：直接把 0.78 和 0.75 相乘给出“41.5% 实际耗时下降”。这只是独立效应成立时的理想算术，而 R2 缺少原编辑拟合的最后一遍（0-based pass 2），C32 又改变各遍激活，因此独立性是待验证假设。

## 3. 公开评测完整重算

来源：[作者固定 README](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/README.md)。373 题=GPQA-Diamond 198 + LiveCodeBench v6 175；Tinker Free 的精确 F32 adapter，temperature 1.0/top_p 1.0/top_k -1/min_p 0.0，单配对种子 42，max_tokens=64,000 且按 65,536 减 prompt tokens 截断。下列总生成量经模型卡四舍五入，计算比率也为近似值。

| effort | GPQA strict 原→改 | LCB 原→改 | 总正确 原→改 | 总生成 tokens 原→改 | 截断原→改 | 总 token 变化 |
|---|---|---|---|---|---|---:|
| minimal | 76.26→79.29% | 73.71→76.57% | 280→291/373 | 2.56M→1.62M | 7→1 | −36.7% |
| low | 77.27→75.76% | 74.86→73.14% | 284→278/373 | 2.75M→1.67M | 10→2 | −39.3% |
| medium | 85.86→85.86% | 76.00→76.00% | 303→303/373 | 4.84M→3.17M | 26→9 | −34.5% |
| high | 86.87→88.89% | 76.57→76.57% | 306→310/373 | 6.63M→5.17M | 32→20 | −22.0% |
| xhigh | 82.83→87.88% | 76.57→80.57% | 298→315/373 | 7.49M→5.82M | 40→25 | −22.3% |
| none | 87.37→76.77% | 74.29→73.71% | 303→281/373 | 4.93M→3.18M | 25→12 | −35.5% |

high 正交对照：GPQA strict 85.35%，LCB 76.57%，303/373，总 6.79M、截断 34。相对于原版 high 总长增加约 2.4%，而真编辑 token 下降约 22.0%。

### 3.1 应比较最优原版，而不是只比较同名 effort

| 对比 | 正确率变化 | 原始生成量变化 | 所有题生成 tokens / success |
|---|---:|---:|---|
| edit high vs stock high | +4/373 = +1.07pp | −22.0% | 21,667→16,677（−23.0%） |
| edit xhigh vs stock xhigh | +17/373 = +4.56pp | −22.3% | 25,134→18,476（−26.5%） |
| edit xhigh vs **stock high** | +9/373 = +2.41pp | −12.2% | 21,667→18,476（−14.7%） |

stock high 是此表唯一的原版最高综合准确率，且在总量上支配 stock xhigh。因此实际使用最应核对后一行，而不是用 stock xhigh 的偶然退化夸大优势。上述 tokens/success 分子包含失败题生成量，尚未纳入 prefill、工具、超时耗时。

GPQA strict 在 xhigh 的配对失配为 12 个修复、2 个反向；精确 McNemar 双侧 p=.0129。LCB 的 xhigh +7/175，p=.167；不能声称显著提升。作者给出的高档 GPQA strict p=.455，LCB 同分；“没有显著差异”也不等于严格非劣效。没有跨 effort 的配对原始记录，无法从公开汇总求出跨 effort 的 CI 或 p。单种子数据与模型选择、样本关联产生的偏差需用独立 held-out 验证。

作者对 LCB high 的 3 个模反元素题应用相同 pow 修正，两臂均 131→134；需固定该 evaluator 版本并记录原始/修正版。当前 none 模板输出普通系统字符串 Thinking effort level: 0，官方默认模板未让模型物理上不生成思考。因此 none 不能当“同架构关掉思考”的可靠控制；先验证序列化 token 和模型实际输出。

### 3.2 对 4090 的收益上限示例（不是预测或实测）

设一次任务 stock 的绝对墙钟 T = T_prefill + T_decode + T_tool + T_wait。若只减少生成量 r，decode 单 token 成本及工具负载不变，则理想 T_edit/T_stock = 1−f_decode·r。实际可能因更短思考改变草稿匹配、工具调用、结果质量以及前缀命中，须使用完整端到端日志。

| decode 占墙钟 | 同 high，r≈22% | edit xhigh vs tuned stock high，r≈12.2% |
|---:|---:|---:|
| 30% | 6.6% 更短 | 3.7% 更短 |
| 50% | 11.0% 更短 | 6.1% 更短 |
| 70% | 15.4% 更短 | 8.5% 更短 |
| 100% | 22.0% 更短（约1.28×） | 12.2% 更短（约1.14×） |

不能直接用 Qwen4 v517/523 的 decode 比例当 Inkling 的比例；上表只是明示 Amdahl 假设。每成功任务耗时为所有任务耗时总和除以成功任务数；任何质量下降都可能吞掉速度收益。真实 Agent 的等待时长与外部工具耗时必须归因，不能把工具缓存或偶发超时的差异归给模型。

## 4. 与项目既有实验的交叉证据

### 4.1 当前 C32 基线与应保留的科研边界

[v505 CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/CHANGELOG.md#L162-L166) 与 [原始 HANDOFF](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)：

- Base 原生 R2 NLL 3.2050，C32 三种子约 2.2463，原生 R3 2.2001，闭合 95.4% NLL 差距。主要实验为单 token 续写；不能写成恢复 95.4% 通用推理能力。
- Mini 零样本迁移：R2 NLL 3.2636→2.2391，原始单样本式准确率 0.234→0.391，提升 15.62pp，CI [3.12,29.69]pp；闭合 87.1% NLL gap。不能据此假设工具调用或自由生成成功率。
- C32 训练 28.42M 参数（约54 MiB BF16）跨遍控制器与 query 增量，冻结 trunk/专家；R3→R2 48→36 访问。C32 配方以 KL/高深度teacher 为主要优化，且 Top-64 重归一化引入独立的尾部分布效应，需保留既定 C32 论文 2×2 对照，不用 Thinkingless 代替。
- 严格反事实成对任务的后验分析：原生 R2 4/32，Mini R2+C32 9/32，R3 11/32；Mini 五个修复零反转的配对精确 p=.0625。它支持继续探索而不等价于生产放行。
- 原始 C32 论文证据包已独立整理，本方案仅承接第二个因素：Thinkingless 的输出效率。在 C32 原本任务门尚未过关时，不应借组合方案跳过原 C32 验收。

### 4.2 LoopQuant 与 o_proj 对齐：真正值得借鉴的交点

上述原始 HANDOFF 的方向 5 已表明：INT8 KL 激增来自作者标号 Pass 1（86.7–104.1%）和 o_proj（93.3–107.5%）的归因指标，而非最后一遍单独造成，归因可能大于100%，不能理解为占总耗时的百分比。

| 模型 | 未缓解 INT8 mean KL | H128 动态保护首遍 mean KL | 相对下降 |
|---|---:|---:|---:|
| M_R3 | .03749 | .00981 | 73.8% |
| B_R3 | .03289 | .00808 | 75.4% |
| M_c32_R2 | .06085 | .00575 | 90.6% |

M_c32_R2 未缓解 max KL=9.105，保护后 .584。此为 A100/评测量化路径证据，非本地 SM89 已部署 fused W4A8。参照原计划的 first-pass protection 及 H128 动态校准，而非重复已经失败的静态逐遍 PTQ 或 STE clipping。

Thinkingless 则直接编辑 o_proj 的低秩方向。这证明该位置值得作为**共同观测点**：权重编辑方向是否跨量化保真、首遍是否受扰、后续遍次的消息/注意力/路由是否改变。不能推出 H128 或控制器编辑与 Thinkingless 自动互补。实验顺序应先全精度受保护路径，后量化激活，分别测交互。

### 4.3 R2 DFlash2 与真实任务验证的现有资产

方向 2 已找到 36-visit R2 tap [5,17,29,36]（零样本指标 4.175），同模板 fc_only_dpace_sel 5.0856，但 64 条合成模板对 selector.hidden_projection 过拟合，真正 OOD 的 selector 增益由 +.208 变成 −.113。保留原 DFlash2 训练路线、tap 身份和 embed_norm 校验；Thinkingless 不构成重训 selector 的理由。先做现有 draft 在固定 target 上的接受率再决定。

用户当前生产为 Qwen4，v523 候选 807/807 GPU 自检但真实任务 157→147/165，恢复至 52f00d6。最新主分支不等于当前运行二进制。这是为什么本文强调秒/成功和严格配对。如果沿用 v523 的工具实验经验，须在同窗口用相同工具环境并记录长尾等待；公开结果中单任务 t01-rg-columns 就贡献 73.2% 的总墙钟差额。不能把减少工具时间解释为 token 编辑收益。

## 5. 权重、量化与资源规划

### 5.1 已发布 GGUF（作者标注大小，非用户运行峰值）

[GGUF 固定 README](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless-GGUF/blob/aa4c6548d0b6da0ad8a0d250276aebd72308116c/README.md) 宣称 12 档均将 blk.{0,11,12,16,17}.attn_output.weight 保存为 BF16；I-matrix 量化使用 ggml-org 的 calibration-v6。BF16 保留是对**已合并 BF16** 的保存，不代表 F32 原始编辑完全无损。

| 版本 | 大小 GiB | 本项目用途 |
|---|---:|---|
| IQ3_XS / Q3_K_S / IQ3_M / Q3_K_M | 11.25 / 11.80 / 12.06 / 12.83 | 外部 llama.cpp 容量与低比特比较；不是首选 |
| IQ4_XS / Q4_K_S / Q4_K_M | 13.44 / 15.01 / 16.33 | 外部 4bit 质量参考；直接使用需核实后端类型支持 |
| **NVFP4** | **16.45** | 最有希望的本引擎参考：原生 NVFP4 专家 L0–19，其他 Q8_0，五矩阵 BF16 |
| IQ4_NL | 16.45 | llama.cpp 兼容参考，非已证实本引擎可加载 |
| Q5_K_M / Q6_K / Q8_0 | 18.58 / 21.92 / 25.94 | 更高精度参照，Q8 文件超过 4090 显存 |
| 视觉 mmproj BF16 / Q8 | 612.1 / 329.9 MiB | 文字探索首轮不加载；必要时独立测试 |
| DSpark Q8 | 385.4 MiB | 后续草稿参考，不保证是独立优化过的 draft |

**优先顺序：现有 Mini GGUF + 小编辑 / 正交对照 → 原版与编辑版匹配 tensor/dtype 的 NVFP4 → R2+C32。** 不因为模型卡写推荐就直接选择最高精度，不因为 16.45GiB 文件大小看似能放下就宣称可在长上下文启动。用户有可用的原模型时只取两个小文件，需求约 217,024 B。

### 5.2 两类适配器文件与尺寸审计

- [F32 safetensors 目录](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/tree/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/adapters)：LoRA 和 control 各 9,815,224 B。原编辑 donor SHA256 7b7dd521894d3d216e7e9872f69171c8cc94b22ea83af14d01cb5b183b0070d7（HF LFS 元数据）；真正下载后须独立哈希。
- [GGUF adapter 目录](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless-GGUF/tree/aa4c6548d0b6da0ad8a0d250276aebd72308116c/adapters)：两个各 108,512 B，约106 KiB。作者声称 rank-1 F32 LoRA，可用于兼容 llama.cpp。
- 按 5 × (3072+2304) × 4=107,520 B 计算，紧凑 rank-1 的理论因子尺寸与 GGUF 大小接近，而原 F32 文件大约大 91 倍。可能包含 padding、训练框架展开矩阵或其他 tensor；没有检查 header 和真实有效秩之前，不得假定二者数学等价，也不能因文件较大就断言虚假。

权重编辑要点：保存原始与修改后 W、ΔW 的哈希，按投影方向核验；只允许指定五个 weight 发生差异，其他权重、模型结构、专家、tokenizer、MTP 文件保持相同。合并前/后差异方向的作者余弦：L11=.9992、L12=.9926、L16=.9937、L17=.9960，L0=.9258，L0 投影=.9445。因此必须测 F32 动态编辑 vs BF16 合并（尤其 L0），不能默认 merged 在生成轨迹上与作者 Tinker 结果一致。此处余弦衡量编辑方向，并非模型输出一致率。

### 5.3 SM89 预算与长上下文

设备：用户 RTX 4090 24,564 MiB（实际约23.99 GiB），64 GB 系统内存（约62.46 GiB 可用曾核实），PCIe Gen3×16 pinned H2D 曾测约8.1GB/s；此前 433GiB 可用 SSD 是历史值，执行当天复核。与 Qwen4 的 PLE/十层 QSA/30 GDN 结构不同，Inkling 使用其原生全局历史槽与局部缓存，不能直接沿用 Qwen4 5120MiB VMM 池公式。

| 组件 | 计算/估值 | 边界 |
|---|---|---|
| NVFP4 GGUF 文件 | 16.45GiB | CUDA 实际 repack、scale、workspace 额外分配，不能等同显存 |
| C32 BF16 delta | 约54MiB | 仅作为独立存储时；FP32 或重排、临时双副本更大 |
| Thinkingless 紧凑 F32 factors | 约106KiB | 低秩外挂的份额，不含 scratch 和 graph |
| 5 矩阵若从 Q8 升 BF16 | 5×3072×2304×(2−34/32)≈31.64MiB | 假设 3072×2304 及原 Q8 block32/34 bytes，真实 tensor 形状以 header 为准；已有 BF16 则零增量 |
| DSpark | 文件385.4MiB | active draft state、workspace、图缓存另计 |
| 剩余理论额度 | 23.99−16.45≈7.54GiB | 不是实际剩余，包含 KV、草稿、工作区、驱动和分配器峰值 |

Inkling 历史已有每物理全局层/访问分开的 FP8 KV 槽（T44），R3 典型 8 个全局访问槽；不得将循环内同层不同遍的状态视为共享 KV。使用实际 state 形状、row bytes、scale、page rounding、SWA/conv/coda 元数据计算峰值。会话两两交替时，必须按同时 live 的缓存计算。上下文首轮用 8–32K，不因作者 64K cap 假定本引擎 200K 质量已通过；128K/200K 作为独立容量与正确性门，只有本机已有经过认可的原始 Inkling 基线才继续。

---

## 6. 源码落点及建议设计

当前引擎的确支持固定层结构和 BF16 投影，但不是所有 GGUF 量化都能直接加载：

1. [crates/loader/src/inkling_checkpoint.rs#L245-L254](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/loader/src/inkling_checkpoint.rs#L245-L254) 原生 HF 转换器把 attn.wo_ud.weight 对应的 attn_output.weight 和 Q/K/V/gate/rel 一并调用 q8()。直接用Thinkingless HF 目录走该路径，会把已经修改的 BF16 重新 Q8，可能削弱这类小幅编辑。其他投影应保持原路径，不能为五矩阵实验将全部 attention 改精度。
2. [crates/model/src/inkling.rs#L252-L279](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L252-L279) Loader::mat 支持 F32、BF16、Q8_0、NVFP4；其余 GEMV 类型明确返回不支持。在当前路径不要假定 Q4_K_M 或 IQ4_NL 可用。
3. [Weights::load#L340-L401](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L340-L401) 每个物理层一次 l.mat("blk.{i}.attn_output.weight")，后续共享；控制器另建 LoopLayer 结构。该分离天然支持“权重编辑与 C32 controller delta 不重叠”的结构性比较，但在激活空间存在交互。必须检查运行 GEMV 入口及图捕获，不能只给权重 loader 加字段就认定所有 token/batch 路径都应用了补丁。
4. [weight_layout.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling/weight_layout.rs) 负责权重布局验证，需纳入 BF16 指定层、形状、格式及错误类型。实际 GGUF loader 可能根据 scale 同名张量做额外乘法；解析精度补丁时必须同时核查 scale 是否适用，不能双重缩放。
5. [crates/cli/src/inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/cli/src/inkling.rs) 作为离线验证入口候选。没有确认该 fork 的 serve 已支持通用 --lora，作者 GGUF 命令是 llama.cpp b13721 或更新版本；使用前校验实际构建、架构、tensor ABI 并通过基线 smoke，不把作者命令照搬到 Astral。

### 6.1 三种接入路线

| 路线 | 改动 | 优势 | 实施顺序 |
|---|---|---|---|
| A. 独立 llama.cpp 外部 oracle | 原 Mini GGUF + 两小适配器，固定同后端 | 快；隔离原生产；无整包下载 | IT01–02，先验证行为 |
| B. 原引擎离线五矩阵 BF16 patch | 替换指定矩阵并固定 tensor manifest | 不加运行时 GEMV；Graph 形状不新增；方便稳定复现 | IT04，首选派发工程路线 |
| C. 原引擎动态低秩 overlay | GEMV 后增加低秩算子或融合，与变体绑定 | 能比较 F32 原始与 BF16 merge，便于强度/层集消融 | 仅当 B 无法复现或机制研究需要才执行 |

对照的匹配要求：A 选用同一份原版 GGUF，各臂仅变 adapter。B 先构造同一份原始 checkpoint 的五矩阵 BF16 stock、真编辑、正交对照，三者精度、其余 tensor 字节、workspace、物理 loop、模板一致。不得让 stock 的五矩阵 Q8 而 edit 的五矩阵 BF16 后将全部收益归因低秩方向。另建 stock-native 臂隔离 BF16 精度开销即可。

### 6.2 建议接口与文件结构（提案，不是已存在的 API）

在未来隔离 worktree 中新增或调整以下边界；不强制改动生产 CLI，优先离线资产和 CPU 工具：

| 新建/修改 | 职责 | 交付接口建议 |
|---|---|---|
| 实验目录 tools/inkling/thinkingless/inspect_adapter.py | 只读 safetensors/GGUF header、文件哈希、形状/类型、低秩等价核对 | inspect_adapter(path, expected_base_manifest) -> AdapterReceipt |
| tools/inkling/thinkingless/build_patch.py | 在临时副本独立构造 W+ΔW 的指定五矩阵，不改变原包 | build_patch(base, adapter, layer_mask, scale, storage_dtype, output) -> PatchManifest |
| tools/inkling/thinkingless/test_patch.py | CPU oracle 与 adversarial 形状、文件 hash、无意非目标变化检查 | pytest 独立快速测试 |
| crates/loader/src/inkling_checkpoint.rs（如需） | 实验选项仅允许映射五张 BF16 attention 输出矩阵；默认行为不变 | conversion policy: default / explicit-attn-out-bf16 |
| crates/model/src/inkling/weight_layout.rs（必要时） | 拒绝意外 tensor 类型、错层、被错误重排的 scale | validate patch manifest and tensor layout |
| crates/model/src/inkling.rs（路线 C 才需要） | optional overlay bound to immutable model identity；decode/prefill/verify 统一应用 | 注入配置只选 exact model variant，immutable per run |
| tools/inkling/thinkingless/run_matrix.py / analyze.py | 配对实验调度、收集原始 receipt、聚类 CI | run_matrix(manifest, frozen_fixture_set)；analyze(receipts) |

以上文件名是规划，实际执行前按 repo 当前约定和台账根目录映射。禁止将松散训练数据、任意模型代码或互联网生成脚本直接进入生产进程。解析器只接受白名单 tensor 名、有限值、精确维度、匹配 base SHA，验证成功才创建实验 variant。

建议显式实验配置：variant_id、native_revision、gguf_sha256、adapter_sha256、mode=stock/edit/orthogonal、layers=[0,11,12,16,17]、scale=1、storage_dtype、loop_count、controller_sha、template_hash、tokenizer_hash、draft_sha。默认 stock/no edit; 开关只在独立实验服务/CLI 启动时读取。模型/缓存标识包含 adapter/scale/层集/loop/draft 等，不允许跨身份复用 prefix、KV、conv、跨遍 query 或 draft 状态。恢复 stock 必须重新创建相容状态，不尝试混用旧的编辑缓存。

## 7. 共用实验协议与判定门

### 7.1 首轮题族与独立数据

作者 373 题可作为事实复现参考，但不能既选层/强度又报告同一份题为盲测。建议独立固定 96 个 pilot prompts（48 个独立成对世界，尽量沿用 C32 的已预注册结构，但不以同一旧 confirm 做新的选点），按以下四类各 24 个 prompt：

- 图遍历与多跳/反事实：固定输入长度、答案节点分布，控制难度，检验跨循环真正组合式计算；
- 代码与 Java/SQL：可执行验收，至少一组边界条件和隐藏测试，记录实际调试往返；
- 带工具的短多轮任务：使用无副作用沙盒工具和固定快照，验证参数、顺序、JSON 合法、真实结果与任务通过；
- 近名/长文检索与重复输出：有相似实体、写作/检索干扰、长短上下文；对重复循环设独立检测标签，拒绝把短而错误视作成功。

这 96 个仅为 pilot，不足以证明 −3pp 非劣效。正式确认集独立冻结，按真实使用任务 mix 与难度分层；C32 既定 confirm 和论文训练资料必须标明 overlap。任务实例、测试器、容器版本、题目 oracle 与额外隐藏验证均有 SHA。所有失败，包括 parser、工具、拒绝、超时、超长截断、输出不完整、OOM、调度失败，均进分母；不能丢弃慢任务。

对每个主要比较采用配对 AB/BA 或 ABBA、相同输入 tokens、同 seed、runtime/chunk/batch、temperature/top_p/top_k、context cap、停止条件。历史 A100 验证指出 BF16 GEMM 与 MoE 路由对 batch/chunk 敏感，bs=1, CHUNK=8 是 C32 精确 NLL 复验标准；不同后端跨引擎不能要求逐位相同，但同一原始引擎的 flag-off 结果应符合既有 bitwise replay 门。正式任务评测再分 native default sampling/seed 与固定种子机制对照，不将强制 seed 的结论泛化到用户日常使用。

### 7.2 指标字段与统计

主指标：

    success = 所有规定任务中满足 oracle 的数量 / 所有已计划任务数量
    sec_per_success = sum(所有任务墙钟含失败和超时) / 成功任务数
    token_per_success = sum(所有任务生成 token 含失败和截断) / 成功任务数

辅助指标：
- 输入实际 tokenizer token、生成思考/最终输出/工具 token、停止原因、截断、重复片段率（预注册 n-gram 与状态/工具重复），首次有效答案时间、TTFT、最长输出间隔、P50/P95/P99 E2E。
- prefill/new tokens/cache hit、decode 原生 ms/token、CUDA 事件、草稿 propose/verify、acceptance、每轮 committed token；模型执行时间、工具执行、工具等待、队列、传输分别记录。
- 峰值 allocated/reserved、NVML VRAM、系统 RAM/RSS、显存分页/回收、graph capture/rollback；任务失败不可被任意剔除。
- 质量机制：全词表 NLL、KL(P_stock||P_edit)、top1/排名翻转、SWA/global 边界、逐层逐遍 hidden/Δy、专家路由变化、答案阶段正确率和工具格式。
- C32 专项：固定 teacher forcing 输入和 target token，单 token NLL 与多 token 独立自由生成分开。不将 BF16 merge 的低秩权重余弦当作输出 KL。

配对 task/world 聚类 bootstrap 至少 10,000 次，成功率差值和秒/成功比值报告 95% 区间。对于确定性二元任务可附 McNemar；多 seed 在同题内聚类，不把重复 seed 当独立样本；对多臂比较冻结主要终点，探索性比较标为探索；对耗时右删失报告超时计入规则及删失敏感性。按固定任务混合报告，不为改善 headline 删除难题、截断或工具慢任务。

### 7.3 建议的逐级门（全部为 P）

- G0 资产门：哈希、tensor 白名单、形状匹配、无未解释变化、F32 adapter 等价性、模型 identity/loop count 明确。任何不一致直接 HOLD。
- G1 数值门：关闭编辑后 bitwise replay 与同版本 stock 一致；原始 F32 factors 的 CPU dense ΔW oracle、低秩 overlay 相对 L2 误差建议≤1e-5（逐张量按实际计算 dtype 订正，冻结阈值）；BF16/Q8 差异独立记录，不能把不同精度标为 bitwise 等价。
- G2 screening：held-out 96 prompts 先筛真实编辑是否同时优于正交；建议总生成量降低≥10%、实测 seconds/success 降低≥10% 的点估计，正确率点差不低于 −3pp 且关键 safety-free 功能（工具格式、隐藏测试、近名检索）不发生系统性退化；只够决定扩大测试，不够生产宣称。
- G3 正式质量/效益：相对于预注册 tuned stock，对独立真实任务主要质量 non-inferiority CI 下界≥−3pp，秒/成功比值 95% 上界≤0.90，任务 E2E P95 比值≤1.03（建议也给 CI），截断及长尾不能恶化，所有失败保留。不能确认即 HOLD，不把“不显著”视为 PASS。
- G4 引擎门：原始控制路径 bitwise/原台账回归；所有有效状态身份隔离，fault injection/恢复，真实 4090 内存和 context 门，draft off/on 的目标正确性一致于同一 target（greedy/严格抽样需按各自随机语义验）。无跨模型相同输出承诺。
- G5 组合门：C32 R2 alone 先通过其多 token合同；R2+C32+Thinkingless 相对独立 R2+C32 与最强 stock R3 同时进行质量与墙钟对比；交互不利时保留独立 R3 编辑路线。

样本量实事求是：以独立配对 binary、真实差值0、discordance 10%、−3pp margin、单侧 α=.05、80% power 粗算，约 687–688 独立 pairs；≥5% discordance 时约344。成对世界聚类、任务难度和 seed 相关会影响样本量；先用短 pilot 估计方差，不能承诺小题集足够。若只能支持 55 个任务或 48 对世界，标明 screening。Qwen4 v523 不同窗口的历史方差不能直接作为 Inkling 样本量基线；它只是提醒正式验收成本巨大。


## 8. 分阶段可直接派发的实验卡

> 下面是执行清单而非本轮已做工作。每张实验卡以独立分支、配置、回执及明确结案分类（PASS / NO_GO / HOLD / DEFERRED）为单位。未获得 GPU 窗口时只完成 CPU 门，不替用户发起 Colab 申请。

### IT00 · P0 · 资产鉴别、格式与有效秩审计（CPU）

**目标**：获得真实的两个 adapter 数学对象、原模型身份与编辑后差分；成本是小文件、CPU 张量运算，禁止开始整包下载。预计执行者 30–90min，不含网络等待。

**输入**：固定 HF 版本、已保留的官方 Mini 资产、两个 F32 safetensors 及两个 GGUF adapter、作者 meta。优先只取约106 KiB ×2 的 GGUF，确需 safetensors 对比再取两个约9.8 MB 文件。

- [ ] 00.1 从 Hub API 获取准确 revision、文件大小、LFS SHA256，检查本地原版的 model/tokenizer/template/量化配置哈希。固定 manifest，不能只用模型文件名作为身份。
- [ ] 00.2 用只读解析器查看 safetensors header 和 GGUF tensor metadata，列出所有 tensor 键、shape、dtype、bytes、offset、alpha 和 scaling，拒绝 pickle 或不可信自定义代码。
- [ ] 00.3 对五个目标投影分别计算有效 ΔW 的范数、奇异值能量或矩阵因子秩（不必物化大矩阵，使用因子 Gram 和小型 SVD）；解释原 F32 9.8MB 与 GGUF 106KiB 的差异。记录其它 tensor 是否是零 padding 或必要缩放。无法证明等价则保留两个独立 arms。
- [ ] 00.4 按实际矩阵方向核对 HF out_features/in_features 与 GGML [k,n]，用固定随机/真实短 activation 比较 dense ΔW @ x 与 B(Ax)；零输入、单 hot input、非方阵、尺度0/1、FP32/BF16 round-trip 做测试。相对误差≤1e-5 的提案仅用于 F32 CPU 计算。
- [ ] 00.5 对真/正交适配器核实范数比及编辑方向的 cos，默认 scale=1；不从作者 metadata 反推出不存在的参数。若不匹配，注明对照失效，重新构造等范数对照只作为独立实验臂，不覆盖作者文件。
- [ ] 00.6 清点实际原始模型布局；若当前无 pre-existing 原版 NVFP4 GGUF，不用未经确认的其它模型代替。读取原权重分片前后预估空间，必要时明确申请。
- [ ] 00.7 生成 receipt：asset_manifest.json、adapter_shapes.json、delta_norms.json、cpu_oracle.json、quant_error_by_layer.json、checksums.sha256、README.md。记录未获得的证据，与 raw metadata 分离。

**决策门**：G0/G1。若 HF/ GGUF 有不同 effective delta 或版本无法匹配，分别标“作者原始 F32”“二次 GGUF 转换”进行独立测试，不误称两者完全一致。若确需检查原版 vs merged 的所有 weights，首先查已缓存文件；以按 tensor 流式哈希，避免 20GB 跨设备传输和双倍峰值。未逐张量核验前，专家未变仅为作者声明。

### IT01 · P0 · BF16/Q8 保真与模板/运行协议的最小可复现控制

**目标**：在不开正式生产服务的条件下，建立精度与 adapter 的独立对照，排除模板、自带 MTP、量化误差。可先 CPU-only 进行绝大部分步骤；如需模型前向才申请短窗口。

- [ ] 01.1 用 IT00 的 5 个 ΔW 构造 W、W+ΔW_edit、W+ΔW_control。按原 W BF16、合并 BF16、合并后 Q8 再解量化三种保存/运算方式统计 delta 余弦、相对范数、投影误差、零化元素百分比，特别看 L0/L11，保留实测 per-layer 数组。
- [ ] 01.2 将真实/正交 adapter 分别在固定小 activation 和真实短 prompt 的 x 上测 y difference；对非目标层和 alpha=0 验证不变。在归因实验中冻结所有其他权重和 prompt。
- [ ] 01.3 验证模型模板 exact serialization：none/minimal/high/xhigh 的系统消息 tokens、角色分隔、thinking content、tool_call schema 和 stop tokens；检查 CLI 使用的是原版同一份模板。none 如果仍生成 thinking，以实际输出分类，不能当“关闭思考”控制。
- [ ] 01.4 对比 b13721 或更新且包含 inkling2_loop 支持的 llama.cpp 构建（作者所述最低版本，执行时锁 SHA），核验其 --lora 是否覆盖共享物理权重每次访问；不默认原 fork 支持同样的 CLI。用 5 条无工具及 5 条带工具的 smoke 证明解析和 target replay。
- [ ] 01.5 仅在对应原版资产存在时跑短模型对照：stock、true F32 GGUF adapter、orthogonal、merge-BF16 stock、merge-BF16 edit；固定输入并只观察第一个生成 token 的全词表 logits/ΔNLL，不要求编辑与 stock bitwise 一致。计划同精度比较后才解释编辑效应。
- [ ] 01.6 CPU error oracle 与真实 first-token logit/greedy 的结果对不上时，不扩大测试；定位 shape、scale、dtype、模板、pass/graph 使用位置。若量化后 delta L0 严重转向，可测试只保留 L0 高精但保留其余匹配对照，不直接改强度。

**回执**：precision_delta.json、template_tokens.json、runtime_build.json、nll_first_token.json、matrix.md。\
**通过条件**：G0/G1，无非法张量、重复 scale、错误层数；同一模型在无 adapter 与 scale=0 时满足确定性基线。若不能复现 F32 与 BF16 的机制，不将 merged 质量转引自发布卡。

### IT02 · P0 · R3 三臂/双 effort 真实任务筛选

**目标**：是否真正用更少时间解决同一个任务，且收益是特定编辑方向而非降低思考强度。阶段固定 R3，不引入 C32、LoopQuant 新内核或新草稿；原模型以同一最小后端验证，独立实验实例。

| Arm | 物理循环 | 精度 | adapter | effort |
|---|---:|---|---|---|
| S-H | 3 | 同一 Mini | none | high |
| E-H | 3 | 同一 Mini | true | high |
| O-H | 3 | 同一 Mini | orthogonal | high |
| S-X | 3 | 同一 Mini | none | xhigh |
| E-X | 3 | 同一 Mini | true | xhigh |
| O-X | 3 | 同一 Mini | orthogonal | xhigh |

额外 medium 仅在真实任务预算匹配比较有用时加入。预先声明主要比较 S-H vs E-X（最强 stock 的可比较策略）和 S-X vs E-X（用户习惯 xhigh 的同标签比较），S-H/E-H/O-H 用于方向对照。正式模型选择用 dev，盲评冻结最终选项；不在 confirm 中动态选最佳 effort。

- [ ] 02.1 冻结 96 pilot prompts、任务世界配对、oracle、seed、max_output/timeout、工具沙盒和日志字段。在预注册文件说明真实任务可用 high/xhigh 布局、哪些历史题已用于策略选择，确保近名检索、代码和多轮工具在独立评估中占有位置。
- [ ] 02.2 先跑 12–24 prompts 小冒烟，每个 arm 固定 seed=42、同一加载权重、同一 sampler/上下文；纯 plain 无草稿。所有模型变体均新会话，禁止沿用任一历史 KV。
- [ ] 02.3 无系统性回归再完整 96 pilot，随机配对 AB/BA，按题内冻结次序或 ABBA，避免顺序效应；统计模型时间、工具时间、总墙钟、生成/思考量、完成率、重复、失败与截断。
- [ ] 02.4 把截断的题标为 right-censored，报告时间、输出长度分位数、最长重复周期；重复熔断策略两臂相同，熔断记失败或按预注册 oracle 判断，不把被提前打断的无答案计作提升。
- [ ] 02.5 对过长推理和正确短答案的 paired trajectories 做标注，重点检查是否因提前停止舍弃必要中间步骤。使用校验后的最终结果作为主要成功，不用人工印象替代自动测试。
- [ ] 02.6 按世界聚类重采样估计配对差值与秒/成功 ratio，计划正式样本大小。若性能降低但正确率提升，可保存 Pareto 数据作为研究而不建议部署；所有状态记录 PASS/NO_GO/HOLD。
- [ ] 02.7 对 G2 达标候选扩大为冻结正式集，真实工具测试用同一容器与相同预热策略，另外对 native defaults 做独立重复，避免将一次 seed 的变化误判稳态效果。

**建议停止门**：第一轮 edit 明显变短但成功显著下降/长上下文近名失败，或 true 和 orthogonal 无可区分效果，先停；不要用调低 effort 或改 evaluator 救结果。若真正改版比最佳 stock 高档至少节省10%墙钟且质量筛选过关，再投入机制消融。

### IT03 · P1 · L0 / 循环核心 / 遍次机制：从行为相关走向因果

**目标**：回答用户此前“Looped LLM 是否真的跨 latent 做多步 reasoning”的相关问题。Thinkingless 变短不一定意味着 Stepwise Composition 改善。本卡将它变成可证伪的状态干预实验，行政式“加层”不是结果。

P0 先完成三臂静态权重方向。后续候选：

| Arm | 编辑层 | 可回答的问题 |
|---|---|---|
| S | 无 | 基线 |
| F | 0+11+12+16+17 | 全量效果 |
| P | 仅L0 | 是否主要由第一次输入/策略改变驱动 |
| C | 仅L11/12/16/17 | 共享循环核心是否贡献独立收益 |
| G/SWA | 11/17 或12/16 | 全局历史与局部注意力的分工 |
| O | 原正交 | 等范数方向控制 |
| Z | scale=0 | 数值控制 |

先用 F vs P/C 验证分解，只有发现明确交互才深入 G/SWA 或逐层 leave-one-out；不要全排列穷举。以上层子集为新的实验 variants，不能宣称已由作者验证。

- [ ] 03.1 在短同输入 teacher-forced trajectory 上收集各层每遍的 x、a^T x、||Δy||/||y||、cos 相对基线、RMS、expert top-k flip、logit NLL/entropy/top1；按思考状态、最终答案、工具状态分别聚合。0-based p 显式写入 receipt。
- [ ] 03.2 用同 token 的两个 output trajectories（forced prefix 固定）得到 controlled reader 观察；另让模型自己构造历史并测后续生成作为 authentic 对照。禁止把跨模型旧 KV 注入当正式服务行为。
- [ ] 03.3 先比较 L0-only vs core-only vs full；同样储存精度和 scale；使用随机配对方向和 no-op。L0 若贡献主要收益，说明不能仅归因为 loop 机制。若核心贡献确立，再比较 global/SWA、L11 单独或 L11 leave-out。
- [ ] 03.4 研究专用 pass-mask（仅受控离线机制试验，非作者实现）：0-based p0 only、p1/p2 only、全遍、正交；在同压缩配置下拆出输出 edit 是否依赖后续遍。要先确认原始 static shared weight 全遍版本能复现，且 L0 不能被误标 p0 core。pass-mask 修改需独立日志和 prefix/KV 隔离。
- [ ] 03.5 做用户的 64节点图跳转、反事实路径与中等难度门。固定图/输入/输出答案，按跳数改变难度，记录各遍/层 hidden 的中间节点线性探针、top1 emergence、正确答案置信与 entropy；训练/测试按图世界分割，不允许同一图泄漏。
- [ ] 03.6 因果干预只在研究对照：将中间节点表示变成另一节点，再检查后续路径节点和最终答案是否同时按图关系改变；随机方向/等范数干预作 sham。只在真实任务质量改善且有因果依据时说 edit 影响 stepwise composition；否则仅结论“方向相关的早终止/表达效率改变”。
- [ ] 03.7 最后再在独立 dev 做有限 scale sweep [0,0.25,0.5,1]，从 meta scale=1 出发；预注册选择准则并冻结选择，只有选点前未见过的 confirm 才用来报告。不要用整个 373 作者 benchmark 寻优。

**成果**：pass_trace.parquet 或分块 npz（仅实验生成数据）、layer_ablation.json、graph_worlds.jsonl、interventions.json、机制报告。原始 logits/隐藏状态按需保存，禁止 dump 整个真实用户会话。\
**门槛**：显著模式要在独立生成的世界、多 seeds、非模板真实任务复现；仅线性 probe 准确率提高不是因果证明；不自动将 pass-mask 变为生产新架构。

### IT04 · P1 · 4090 原引擎低风险接入与回归

**目标**：在用户原有原生 Inkling 推理引擎中保真复现 R3 编辑，保留 stock 默认路径。只有 IT02 有足够收益才做；可优先离线 GGUF patch，避免新 kernel。

- [ ] 04.1 新建独立 worktree，固定上述 engine HEAD 或更新后重新审查差异；按 weight_layout 和 Loader::mat 真实要求核验既有 GGUF 规范。对 PyTorch 的 attention output matrix orientation、scale 名称、形状与 Gguf::tensor 一一映射。
- [ ] 04.2 写失败测试：缺 tensor、错 shape、意外层、重复 tensor、NaN/Inf、错误 donor/hash、scale=0、矩阵转置、已有 scale 处理；不能修改非目标权重，更不能只改变模型名字绕过检测。
- [ ] 04.3 实现路线 B：在实验文件副本中仅保留指定 BF16 投影并应用正确 delta；stock 和正交构造完全同精度基线。原生 HF 转换器如果需要新增 dtype override，只对五层，默认旧分支不变。原始 Mini 文件不覆盖。比较两份 GGUF meta/offset/所有 tensor hash。
- [ ] 04.4 运行 loader/dtype/shape 测试、cargo fmt/check/test 和原项目的正确性自检（以当时实际项目 AGENTS/CI 合同为准）；遇 GPU selftest 必须使用已授权实验窗口，保存原始计数，不能引用 Qwen4 的807/807 作为 Inkling 的结果。
- [ ] 04.5 同一路径验证 stock-native、stock-protected-BF16、true-protected-BF16、orthogonal-protected-BF16 间的短前缀 logits/生成、循环 visit 数、物理权重共享、每层投影 y。将精度变化与编辑独立归因。
- [ ] 04.6 在 8K、32K、64K（已有基线才扩展128K/200K）运行冷/热前缀、分块 prefill、单 token decode、多轮 append、混合请求。验证 1 行与多行计算分支、Cache fingerprint、请求取消/异常/清理、会话恢复、前后不同 variant 不可复用对方的 KV。
- [ ] 04.7 若路线 B 与作者小 adapter 差异过大且原因可定位到 BF16 舍入，再考虑路线 C：模型初始化读入紧凑 a/b，独立 GPU buffers，使用 y += b*(a^Tx) 的数值路径。先 CPU/单 GEMV 与 B 对照，再检查 prefill、decode、draft verify 是否每个 target token 每次 physical visit 都正确叠加。不要在 GPU 图执行中动态改 scale；模型 variant 与 graph cache identity 一致。
- [ ] 04.8 若 overlay 的 kernel launch 边际成本显著、或需重新捕获图而复杂度不值，回到离线 patch 方案。低秩计算理论上只 O(m+n) 相对 dense O(mn)，但额外同步/launch 并非零；用无 profiler 实际耗时为准。
- [ ] 04.9 建立 manifest/回滚测试：实验开关默认 false；原二进制/权重/启动参数及校验哈希保存；恢复原配置、重建兼容 cache、health/最小真实任务 smoke 后记录 driver fingerprint。最终不自动切 production。

**质量门**：G1、G3、G4。BF16 与 F32 adapter 不一定按 token 等价；如果连正确率和行为 non-inferiority 都未达标，不能因为 bit-exact kernel 路径通过就上线。

### IT05 · P1 · DSpark / DFlash2 接受率、工作负载与并发

**目标**：判断少 token 是否导致 speculative 路径更快。Thinkingless 修改目标分布；原 MTP/DSpark/DFlash2 不必重新训练，但接受率可能变差，尤其循环深层输出变化。其 MTP shard 与官方 Mini 字节相同，不能把作者 edit 当成已更新 draft。

设总生成 N、每轮 committed K、每轮成本 C_round=C_draft+C_verify+C_overhead：

    T_decode ≈ (N/K) × C_round
    若旧→新 N↓，但 K 下降或 C_round 上升，最终可抵消收益。

- [ ] 05.1 使用已在台账验收的原版 R3 draft 配方，固定 target variant 后做 draft off/on，同样测试 seed/温度/严格抽样语义；不把编辑模型的输出变化当作 speculative 不一致。Greedy 应与同 target plain 逐 token 一致；随机路径检查既有分布正确性/合法采样合同。
- [ ] 05.2 先对同一 forced prefix 统计每轮接受分布、proposal/verify 时间、candidate depth、路由状态；再在真实自由生成测完整端到端。分别覆盖多轮工具、重复代码编辑、跨模板 OOD，禁止只用可复制文本的高命中样本。
- [ ] 05.3 比较 S-R3 plain/spec 与 E-R3 plain/spec 四臂。记录 tokens→rounds→wall 的分解。若一项收益负面，选择各 variant 的最优合法 draft 配方，并将优化配方作为预注册策略在新集重测。
- [ ] 05.4 在相同上下文容量下做 1主+2 短子会话到达测试；先按现有 Inkling 支持的会话切换路径，不强制改并发架构。固定主 prompt/cached prefix、子会话长度、请求到达时钟，报告 per-session TTFT/TPOT、最长 pause、队列、总成功率。绝不将 Qwen4 VMM 会话机制直接假定为 Inkling 同实现。
- [ ] 05.5 在实际峰值显存和上下文没有退化的条件下，再比较 2048/8192/32768 等现有支持的短子任务长度与 long main。保留所有排队/拒绝/超时请求在 denominator；系统 RAM/PCIe offload 不作为默认加速项。
- [ ] 05.6 如果 edit 目标需要重训 draft，必须先证明旧草稿导致真实 seconds/success 不达标；沿用已有 R2 DFlash2 的跨模板数据与 selector 质量纪律。切勿用作者 GPQA/LCB 数据泄漏到新的盲评。
- [ ] 05.7 保存 raw acceptance histogram、decode timing、per-model & per-session variant ID；必要时把变化归因到输出熵、草稿 proposer、verify 或工具等待，而不是以峰值 tok/s 幻觉代替总任务成本。

**门槛**：每个 variant 有自己 plain 的正确性参考；完整任务 G3，峰值显存 G4。若编辑版 plain 明显更好但 draft 后没有净收益，仅保留编辑研究变体或选择原已验收 draft 支路，不拆当前生产调度器。

### IT06 · P1 · C32 × Thinkingless 因子交互与 R2 可迁移性

**前置**：独立 C32 R2 的自由生成质量证明到位；IT02/IT04 的 R3 editing 已过门。需固定 same-family Mini checkpoint、同量化/保护策略、无 draft、固定 high/xhigh；R2 缺失编辑拟合的 pass 2，不允许直接拼两个 adapter 就下结论。

主对照矩阵：

| ID | 遍数 | controller | attention edit | 比较作用 |
|---|---:|---|---|---|
| A | R3 | stock | 无 | 最强 stock 质量/性能地板 |
| B | R3 | stock | Thinkingless | 编辑独立增益 |
| C | R2 | stock | 无 | 原生减遍代价 |
| D | R2 | stock | Thinkingless | edit 直接转移到浅循环是否成立 |
| E | R2 | C32 | 无 | controller 独立增益 |
| F | R2 | C32 | Thinkingless | 组合实际增益 |
| O | R2 | C32 | orthogonal | 组合的方向控制 |
| R3-C32 | R3 | C32 | optional true/none | 可选，确认 controller 本身在 R3 的变化（不得当主要对照） |

A/B/E/F 是主要四格；C/D 是明确“C32 作用与减遍本身”所必需的归因臂。先少量机制试验，主要 4 arms 才扩大。任何 dev 选点不得用 confirm。

- [ ] 06.1 核实既有 C32 donor SHA、144 MessageGate 及 query key 对映、原 R1/R2/R3 visit mapping；先完成原 HANDOFF NLL 复验和多 token 质量门。研究模型名称包括完整 controller 与 adapter fingerprint。
- [ ] 06.2 在相同强制 token 与 absolute position 下，逐遍记录 edit 激活强度、残差、NLL、路由和中间节点；R2 缺 pass2，引起的 state distribution shift 单独记录。对 R2/C32 中可用的 p0/p1 不硬套原 R3 拟合元数据。
- [ ] 06.3 运行 R3/R2×edit 的固定条件 paired pilot；同时记录 R2 baseline vs C32 delta，先比较 A/B 和 E/F，并用 C/D 分辨是 C32 帮助迁移还是 R2 本身。
- [ ] 06.4 对真实任务的 per-task difference 做 interaction：I_quality=(F−E)−(B−A) 的配对差值，I_time=log(T_F/T_E)−log(T_B/T_A)，分别报告等任务 sec/success 的聚类 bootstrap。I<0 的时间项表示组合额外降低时间，CI 跨0则不宣称协同效应。
- [ ] 06.5 每臂比较同预算最大 output token、同 max wall-clock 两种设计；后一种采用一致 deadline，超时保留失败，避免让减遍后的较低质量被更长输出预算隐藏。
- [ ] 06.6 在 A/B/E/F 上重复 near-name/table lookup、跨语言代码/工具、长文连续写入；加入 writer-vs-reader 诊断（只在机制工具中对不同模型构造历史做受控干预）而不仅是单 token test。原先 R17 缓存复制/跨遍 clone 已 NO_GO，不重开为正式优化。
- [ ] 06.7 只有 F 的 G5 达标才测试原 R2-DFlash2 tap [5,17,29,36]，再走 IT05；C32 activation INT8 若引入，需要先沿原 LoopQuant protect-first-pass 路线验 exact/损失，并单独证明真实 SM89 性能。
- [ ] 06.8 若 F 失败而 B 通过，结论为 R3 编辑有独立价值，C32 不自动兼容；若 D 失败而 F 通过可深入 C32 状态适配机制；若 D 通过而 F 失败，检查 controller interaction，不把所有 C32 结果推翻。选择 per-variant 最强 baseline 后重测 blind set。

**建议判定**：F 必须相对最强合法 R3 baseline 和独立 E 证明质量与真实节省，不以 25% visit count 减少乘 22% token 作为部署指标。论文可报告独立效果与交互；没有统计支持时只能提出假设。

### IT07 · P2 · 无梯度重新拟合与论文研究储备（仅有新证据才开）

若 IT06 明确原 adapter 不适于 R2，但 IT03 表明注意力投影方向确实具有可重复的任务相关效果，则可研究针对 R2/C32 的独立低秩重新拟合。作者没有完整训练/拟合脚本、校准题族或状态定义公开证据，因此以下是**自己的新研究设计**，不是复现作者未披露算法。

- [ ] 07.1 从已经许可的离线任务生成校准轨迹，冻结训练/开发/确认图世界和不同任务族，分离 thinking/answer/tool、重复验证/有效推理、pass0/1/2；R2 可用 p0/p1，不虚构 p2。
- [ ] 07.2 对预先标注的有效中间状态与多余重复状态提取 per-layer x、方向候选 r；构造有正有零约束的 ridge 最小二乘低秩拟合，例如先估候选方向 b 再拟合 a，使无效反刍状态的 Δy 接近预定目标，同时对必要推理、答案、工具状态加零响应/保真约束。所有优化目标、σ、λ、数据选择与训练成本明示。
- [ ] 07.3 预注册 rank1 为首选，rank2/4 仅当 dev 表明低秩不足，包括 equal-parameter random/orthogonal、answer-state control、原作者 adapter、纯 prompt-control。不要用奇异值能量替代真实质量验收。
- [ ] 07.4 验证闭式求解不是偷偷用测试集的答案或解题轨迹进行筛选；报告实际拟合需要的 teacher rollout token、机器时、数据标注。零梯度不等于零数据、零算力。
- [ ] 07.5 在 CPU 先验数值条件数、方向选择性、训练/未见组响应，重复 seed/采样。后续仅在同样 GPU 窗口下与原 R3 和 C32 2×2 一致协议评估。
- [ ] 07.6 生成论文可复现资产：任务生成器、冻结 manifest、评估 raw metrics、完整 paired controls、错误分类；发布适配器前确认原始权重许可、数据授权和隐私。无需把第三方完整权重打包，更不做未经授权的外部发布。

科研问题推荐表述：**Loop-aware low-rank output projection editing as an independent axis of inference-time compute reduction in fixed-recurrence MoE models.** 首要机制问题是：在保持等任务正确率的前提下，编辑是否沿真实有害的思考状态方向，是否在较浅循环/不同 controller 中仍有效。若只能观察到长度压缩，应以行为优化而不是 latent reasoning 机制论文描述。

---

## 9. 实验资源决策树与分工

    IT00 资产 / shape / hash
          |
          v
    IT01 CPU 精度与短 logits
          |
      G0/G1 通过？
      否 -> HOLD（格式或保真）
      是 -> IT02 R3 独立小样本 AB/BA
                | G2 不通过 -> 记录独立否决
                v
            IT03 机制（CPU/离线短轨迹）
            IT04 原引擎保真接入
                | G3/G4 通过？
                v
            IT05 草稿、会话与端到端
                |
     C32 原 R2 自由生成独立资格门
                |
                v
            IT06 因子交互
                |
      有证据表明可重新拟合？
                v
            IT07 专项研究

后续派发建议（每个 Agent 仅在其授权范围做工作）：

| 角色 | 输入 | 输出 | 并行/依赖 |
|---|---|---|---|
| A1 权重审计 | HF GGUF/F32/原版资产、源码 | IT00/01 manifest 和 CPU oracle | 优先，可不使用 GPU |
| A2 评测与统计 | 台账 C32 合同、冻结题族 | IT02 grader/paired schedule、统计 | 与 A1 并行准备；等待资产门 |
| A3 机制评估 | 已过 IT02 的方向 | IT03 消融和因果报告 | 可先 CPU fixture，执行依赖质量 |
| A4 原引擎集成 | CPU adapter receipt、当前引擎 | IT04 修订及测试 | 效果过门才改代码；独立 worktree |
| A5 草稿/并发 | 已验收 edit R3 | IT05 性能与正确性报告 | 依赖 A4；与 C32 CPU 准备并行 |
| A6 C32/论文 | 原 C32 实验包 + edit R3 | IT06/07 factor 结论和科研材料 | 不取代 C32 原计划 |

以上分工是建议，不表示本轮已派发六个代理，也不表示启动 GPU。现有研究代理已完成本轮源码及模型卡审计；后续接手者可直接使用此清单。预算建议先锁 1–2 小时 CPU 检查及 12–24 prompts 短 GPU screening，只有效果过门才扩大评测队列；实际需要由已授权窗口、吞吐、输出上限和任务复杂度计算，不承诺固定 wall-clock。所有 GPU 测试统一记录实际时钟、功率（可用时）、峰值、驱动 fingerprint 和程序退出状态。

## 10. 风险、验收与回退

| 风险/输入类 | 具体表现 | 对应检验 |
|---|---|---|
| 文件格式/元数据与实际不一致 | 9.8MB adapter vs106KiB；错 rank/scale；重复键 | IT00.2–5 |
| 混入不同模型身份 | stock vs editor BF16/Q8混杂；C32 误用 Base donor | IT01.1、IT04.3–5、IT06.1 |
| 不同执行遍次 | pass 0/1/2 混用；L0 不是 loop | IT03.1/03.4、IT06.2 |
| 量化抹去细小 delta | BF16 merge L0 余弦降低，HF 原生 q8 降精 | IT01、IT04 |
| 过早生成错误答案 | tokens少但求解/工具成功降低 | IT02.3–7、IT03.5–6 |
| 隐变量方向非因果 | top1更自信/探针更高，却不能干预路径 | IT03.5–6 |
| 旧 draft 不适应新 target | accept 下降、verify 成本增加 | IT05.1–3 |
| padding/cache 跨身份 | 同名模型的不同权重占用同一 slot | IT04.6–9 |
| 任务速度误归因 | 工具冷/热缓存、超长超时、回合数 | IT02.3–7、IT05.4 |
| 部署内存不足 | 文件大小不等峰值、graph scratch 长尾 | IT04.6–9、IT05.4–5 |
| 泛化或安全边界变化 | 某个能力切片下降、过早工具动作或错误参数 | IT02.3–7、IT06.6 |
| R2 不具备拟合遍次 | C32 和 edit 叠加负作用 | IT06.2/4/8、IT07 |

回滚合同：
1. 所有实验以新 variant 身份与原权重只读副本进行，关闭 edit 不修改默认配置，不更改哪怕一个正式模型字节。
2. 先记录实际运行服务/二进制/模型、repo HEAD、启动参数、health、GPU 驱动 guard，执行台账窗口申请。任何修改生产服务、重启、GPU 占用或较大下载遵守用户已有明确授权及项目规则。
3. 假设未来获得批准需要部署，先 shadow 或隔离真实客户端对照，升级以明确模型标识进行；失败回退原 binary、权重、参数、模型身份，重新建立合法 cache；不要恢复与目标不匹配的编辑状态。
4. 并发调度不更改业务默认的 success 定义。异常/OOM/格式失败保留原始回执；如果候选影响当前 Qwen4 真实任务，马上停止试验而非降级 Qwen4 生产。
5. 每个阶段验收后只提交其独立实验结果，留明确回退点。没有满足 G3/G5 不写“已实现性能提升”，只写实测结果或 NO_GO/HOLD/DEFERRED。

## 11. 回执模板与最终交付材料

以下字段是建议而非现有 schema。所有字段缺失时明确 null + reason，不填造数据。

    experiment_id / planned_arm / pair_id / world_id / fixture_hash
    engine_commit / backend_build / driver / gpu / clock_state
    base_revision / gguf_sha / adapter_sha / effective_delta_hash
    mode / layer_mask / scale / dtype_by_target_layer
    loop_count / loop_core / pass_index_base / c32_donor_sha
    draft_type / draft_sha / taps / context / chunk / batch / template_hash
    temperature / top_p / top_k / min_p / seed / native_default
    prompt_tokens / generated_tokens / thinking_tokens / answer_tokens / tool_tokens
    success / oracle_version / failure_class / timeout / truncation / repeat_count
    wall_s / prefill_s / decode_s / queue_s / tool_exec_s / tool_wait_s
    ttft_ms / tpot_ms / largest_pause_ms / verify_rounds / accepted_tokens
    peak_allocated_mib / peak_reserved_mib / peak_nvml_mib / ram_peak_mib
    nll / kl / top1_flip / pass_edit_signal / route_change / state_cache_identity
    receipt_sha / timestamp_utc

建议报告固定目录：独立实验目录的 README.md、plan.md、manifest.json、metrics.csv 或 JSONL、公用 fixtures manifest、oracle version、paired summary、原始错误分类、precision_error.csv、PASS/NO_GO/HOLD 决策与 checksum。不要将第三方大模型或用户真实交互日志打进交付包。只需匿名合成 fixtures、公开模型的 hash、独立 receipt 和可复现的脚本。若要更新用户仓库台账，后续执行者按实际目录结构与人工验收后再提交；本文不更新任何远端。

## 12. 最后建议

我会优先选 **同原始 Mini、106 KiB 真编辑与正交对照** 这一条最短路径，而不是下载十几 GiB 新模型当成一次简单模型 benchmark。它同时回答三件事：

1. 在 R3 physical compute 不变的情况下，方向选择性编辑是否真的在用户关心的 high/xhigh、代码、工具和长文任务中降低秒/成功；
2. 五个 o_proj 的低秩 delta 是否在用户当前 SM89 转换/量化链路中保真，尤其是 L0、L11 和首遍敏感性；
3. R2+C32 是否能保留这一收益，还是必须面向浅循环的状态分布重新拟合。

真正的科研价值在于把“每 token 的计算深度、任务更少 token、量化精度、草稿验证”四条轴独立控制，再找出有证据的组合。若机制和质量成立，Thinkingless 可成为 C32 项目的一条低成本扩展方向；若不成立，也能很快以少量实验精确界定不兼容原因，不影响当前 Qwen4 优化或生产使用。

## 13. 主要原始资料索引

- [Thinkingless 公开模型卡固定版本](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/README.md)：六档表、配对统计、Tinker F32与 BF16 merge 限制。
- [Thinkingless config](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/config.json)：固定循环结构。
- [Thinkingless 原始适配器目录](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/tree/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/adapters)：原适配器/正交控制。
- [作者编辑元数据](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/adapters/meta.json) 与 [正交对照](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless/blob/96a512d68c85ebf5adeff07197b2cfc09f5cfb5d/adapters/control_meta.json)。
- [GGUF 发布及12档](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless-GGUF/blob/aa4c6548d0b6da0ad8a0d250276aebd72308116c/README.md)，[小型 adapter 文件](https://huggingface.co/Ash-Eriga/Inkling-2-Mini-Thinkingless-GGUF/tree/aa4c6548d0b6da0ad8a0d250276aebd72308116c/adapters)。
- [官方 Mini](https://huggingface.co/thinkingmachines/Inkling-2-Mini) 与 [官方模板](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/main/chat_template.jinja)（执行时确定匹配 revision）。
- [原生 HF 转换器](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/loader/src/inkling_checkpoint.rs#L245-L254)。
- [Inkling Loader::mat](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L252-L279) 与 [Weights::load](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L340-L401)。
- [Inkling 权重布局](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling/weight_layout.rs)。
- [C32 / LoopQuant / R2 DFlash2 v505 记录](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/CHANGELOG.md#L162-L166)。
- [原始五方向实验包和 HANDOFF](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)。
- [R2 DFlash2 报告](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md)。
- [v523 P2/P3 真实任务验收](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/tools/q4/results/q4_p23_20261226/README.md) 与 [by-task 回执](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/tools/q4/results/q4_p23_20261226/by-task.json)；仅用于论证正确的工具/耗时归因，不作为 Inkling 本身成绩。
- [当前实验规则](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/AGENTS.md)。

**许可：** 两个 Thinkingless 发布卡标 Apache-2.0；使用实际 checkpoint、转换工具、配套脚本/数据之前逐个核实许可。此处提供技术研究计划而非直接复制未审计代码。

**文档状态：** 已提供可独立执行的实验协议与后续探索路线。实际模型验收及工程改造尚未开始。
