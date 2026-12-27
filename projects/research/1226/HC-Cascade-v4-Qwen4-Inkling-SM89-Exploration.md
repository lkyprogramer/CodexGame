# HC-Cascade v4 × Qwen4-35B-A3B × Inkling：SM89 独立后续探索方案

> **交接对象：** 后续负责推理引擎研究与验证的 Agent。以本文件为独立研究合同，逐项完成勾选、保存可复跑回执。执行工程任务时使用分任务开发、TDD、独立审查与验证后收口的流程。
>
> **版本：** 2026-12-26 / v1.0（探索提案，NOT_RUN）。
> **目标：** 判断仅增强 MoE 路由与专家第二跳，能否在 RTX 4090 上，以原有上下文容量和原生 DFlash2 为约束，获得更多真正成功的任务，而不是把完整 Transformer 循环改名后重新投入。
> **架构：** 保持 Qwen4 原生 40 层一次执行；仅在认定的思考位置启用独立适配器。先确认路由修正是否自身有收益，再评估依赖第一跳结果的第二跳专家计算。缓存历史及投机验证均以实际写入语义为准。
> **技术栈：** Rust/Astral fork、CUDA SM89、现有 IQ3_S/HC/MoE/DFlash2 基础设施、Python CPU f64 数值参考、safetensors、现有台账和 TaskBench。
> **规范：** 本文第 1–7 节是设计与证据，第 8 节为独立实验卡，第 9–12 节为验收、成本和研究后续。实验未开展；本文未修改引擎、生产配置、台账或模型，也未申请 GPU。

---

## 0. 执行摘要：研究目的与决策

| 优先级 | 要回答的关键问题 | 预期用途 | 下一步 |
|---|---|---|---|
| P0 | 原版 Qwen4 哪类真实失败是因为思考用尽预算？ | 避免针对不存在的瓶颈优化 | HC00，CPU-only |
| P0 | 四路 HC 状态提供的路由修正自己能否改善任务质量？ | 不额外执行第二次专家、保持一次 Attention/GDN | HC01–03 |
| P0 | 二跳能否提供独立于路由修正的增益？ | 判断额外专家计算是否真正有价值 | HC02–03，消融 |
| P0 | 思考相位与历史缓存能否在 DFlash2、冷重放、停放、混批中精确一致？ | 未来可用，而不仅是离线模型 | HC04–06 |
| P1 | 同一基础模型、同预算／等墙钟下，哪个层集合值得增加计算？ | 建立成本与能力的 Pareto 曲线 | HC07 |
| P2 | 拓宽专家教师能否启发 Inkling C32？ | 独立的机制和训练研究，不混入主论文 | HC08（条件触发） |

**结论：保留 HC-Cascade v4 作为短预算能力增强的专项，不将其当作免费加速器。** 上游最高价值是改变计算拓扑：额外计算加在 stateless MoE 路径，而非重复所有注意力和时序状态。同时，四卡实验表明短预算下的正确率可能提升，但每成功任务的系统墙钟并未降低；在更接近用户默认 xhigh 的宽预算测试上，当前公开权重出现反向信号。故先做**路由修正单独消融与固定预算能力曲线**，若没有明确收益就停，不复刻整套 AMD 引擎。

**执行纪律：** 新开隔离 worktree/研究分支，模型资产单独 hash，原版启动不被实验默认值影响。GPU 窗口需要另行批准；不得自动停生产、覆盖权重、改变默认 thinking、修改 4090 VRAM/驱动、使用 Colab 或推进既有 C32 台账。用户已经完成原主线相应决策，研究不阻塞其计划。文中新增开关与路径均为建议，不声称已存在；正式实施前按最新 HEAD 重新定位和冻结。

---

## 1. 已核实的版本与资料

### 1.1 外部资产固定点

| 资料 | 固定版本 | 证据/用途 |
|---|---|---|
| Radiance-Looper | 51df99a07a9acf18c63a9838824e4284fb88365c | [HC-CASCADE.md](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/docs/HC-CASCADE.md#bigcodebench-on-four-r9700s) |
| Radiance 原生级联 | 同上 | [cascade.inc.h](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/arch/qwen4exp_fp8/loop/cascade.inc.h)、[结构](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/arch/qwen4exp_fp8/loop/cascade.h) |
| 运行时相位 | 同上 | [batch.cpp L1156–1185](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/core/sched/batch.cpp#L1156-L1185)、[scheduler.cpp L3779–3786](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/core/sched/scheduler.cpp#L3779-L3786) |
| HIP kernel | 同上 | [cascade_kernels.hip](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/plugin/loopk/cascade_kernels.hip) |
| HC-Cascade v4.0 | 445767e42f985083fe0c93cc6f18ea0165af96de | [HF README](https://huggingface.co/0xBakeer/HC-Cascade-v4.0-Qwen4-35B-A3B/blob/445767e42f985083fe0c93cc6f18ea0165af96de/README.md)、[config.json](https://huggingface.co/0xBakeer/HC-Cascade-v4.0-Qwen4-35B-A3B/blob/445767e4/config.json)、[cascade_v4.py](https://huggingface.co/0xBakeer/HC-Cascade-v4.0-Qwen4-35B-A3B/blob/445767e4/cascade_v4.py) |
| GPU-RAID0 | 186b6768750a0fec65b3ccbe35f41fab6cc86930 | [BigCodeBench 协议](https://github.com/adamczhang/GPU-RAID0/blob/186b6768750a0fec65b3ccbe35f41fab6cc86930/docs/bigcodebench.md) |
| 四卡底座 | Davetha RDNA4 IQ4R-V4 DFlash2，7cec5d629cdc6d933266bef30302212e95e1ba53 | [具体模型](https://huggingface.co/davetha/Qwen4-35B-A3B-Radiance-IQ4R-V4-DFlash2/tree/7cec5d629cdc6d933266bef30302212e95e1ba53) |
| 原生 Qwen4 | 官方 | [Qwen/Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) |
| 前代 v3 | 作者独立项目 | [Loop4-HC v3](https://huggingface.co/0xBakeer/Loop4-HC-v3.0-Qwen4-35B-A3B-FP8) |

原项目代码和适配器均声明 Apache-2.0，复用代码需保留许可证、NOTICE 与来源；底座、Davetha 量化包、第三方数据各按自身许可。不能把 AMD gfx12 的 HIP kernel 当成 CUDA 可直接编译的资产。公开快照中单个 Python 参考文件还依赖未随 HF 根目录公开的相对模块（例如 losses/modules/train/eval_batch）；因此可以核对方程及已发布权重，不应声称官方训练、逐题评分已完整复现。

Radiance 当前 2.9 源码预览需要 ABI 51 的 reasoning row mask；四卡 BigCodeBench 用的是 Radiance 2.8 / ABI 50 时代构建。两个版本不能混称成同一次实测。固定快照用于科学复现，不自动跟上游 main 漂移。

### 1.2 本地引擎基线（本次复核时取得）

- [引擎 main a997255](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378)
- [台账 4090-report v3.0.522](https://github.com/lkyprogramer/CodexGame/tree/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger)
- [v522 回执](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_p1_20261226/README.md)：P1 所有回归通过，候选未部署；原生产 52f00d6 恢复，不把最新源码视为生产二进制。
- RTX 4090 SM89 24,564 MiB、Xeon Silver 4216 16C/32T、约 62.5 GiB 可用主存、PCIe 3×16（已测 pinned H2D 约 8.1 GB/s）、DRAM 带宽约 945.9 GB/s。
- 主用量化 Qwen4-35B-A3B：GSQ-RCO 路由专家 IQ3_S，约 12.22 GiB 常驻；Swift attention overlay、Q6 dense、BF16 HC、混合 head、Q6 DFlash2 T3、FP8 QSA、完整 learned indexer。它不同于作者 BF16/FP8/NVFP4 及 Radiance IQ4R。
- 常用客户端 Pi/Codex，默认 xhigh，服务已兼容 Chat 和 Responses。当前配置接受上下文 206,848，不等同于 HF 模型卡 1M 的架构上限。
- KV/GDN 会话容量、5120 MiB VMM 池与主会话停放已实现。用户明确可充分使用 24GB，不硬保留 4GB，但必须维持可服务容量及无 OOM。
- 实际部署版本、参数、草稿权重、overlay、会话容量、CUDA/驱动等于执行日再记录，任何数字不能用本文历史代替实测。

### 1.3 已有否定／正向证据，不重复做无意义的测试

| 台账 | 真实结果 | 与本研究关系 |
|---|---|---|
| LQ-R03 v3.0.413 | v2.2 整段循环 t3：agentic 思考−16%，HumanEvalFix−8.9%；墙钟+71.7%/+75.0%；t2 仍+28.3%/+22.7% | 证明旧方案不能以减少思考 token 当上线理由；不是同一 adapter |
| Q0/Q1 v3.0.450–451 | 旧 v2.2 direct/nothink NO_SIGNAL；同成本 stock low 优势 14–47 pp，T2/T3 无法弥补 | 不复跑旧循环；本次 phase gate 在 no-think 时关闭，故它不是 v4 增益主测集，而是负控 |
| F2 质量归因 v518 | 更换 NVFP4→IQ3_S 路由专家后 178/192→164/192，p=.0047；去 Swift overlay 不改善 | 保留现有量化，另测 v4 是否与量化交互；不能把 F2 退化归因于 v4 或认为 v4 会修好 |
| Q4 性能验收 v517 | 8/32/128/200K plain 约 4.32/4.36/4.66/4.87ms/token；spec 2.31/2.26/2.43/2.42；历史 Pi102 T3 2.103ms/token，3.4601 committed/round | 仅作预算锚，实验必须同模型、同 preset、重测当前基线 |
| Qwen4 C3a/C3b | 已有真多行 verify；≤8 行候选，9+ 曾因收益未过门收口 | 不以新架构名义重开原多行扩宽 |
| Inkling C32 | 固定 R2 36 visits，从 R3 48 visits 学习；冻结主干，28.42M controller；NLL gap 平均关闭95.4%，不是普适推理恢复 | C32 的目标是减少原生循环计算，HC 是增加局部 MoE 计算；可借训练思路但不替代 |

源：[历史 R03/任务台账](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/docs/07_tasks.md)、[Q 阶段](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_q_20261216/README.md)、[F2 归因](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md)、[C32 原始报告](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md)。

---

## 2. 算法拆解：HC-Cascade v4 具体做了什么

### 2.1 原生计算拓扑与差异

Qwen4-35B-A3B：40 物理层，hidden size 2048，四路 HC residual（8192 元素），256 routed experts，Top-8，10 个稀疏注意力 QSA、30 个 GDN。对于 stock，一个 token 的每层原始注意力和 FFN 按既有顺序执行。传统中段完整循环将同层的 QSA/GDN/HC/FFN 多次执行，必须分别处理各 visit 的历史状态。

HC-Cascade v4 的三个层段（编号从 0 起，区间右开）：

| 物理层 | 原始 Attention/GDN | 首跳原生 MoE | 路由修正 | 额外 routed-only hop |
|---|---:|---:|---:|---:|
| [0,12) Prelude | 1 | 1 | 无 | 无 |
| [12,28) Core | 1 | 1 | 有 | 有 |
| [28,40) Coda | 1 | 1 | 有 | 无 |

额外层段仅在思考活动行使用。不增加每层持久 KV/GDN 槽位，不重复 PLE，也不重复共享专家。由此对活动 token 的 routings 做名义算术：40×8=320 → (40+16)×8=448 个 expert assignments，+40%。这是选择槽的数量，**不等于固定 +40% FLOPs、DRAM 流量或墙钟**。不同层专家尺寸、同一专家跨行重用、grouped GEMM、量化反量化、路由翻转均影响真实成本。

### 2.2 首跳：读取 collapse 前完整 HC 状态

令 h 为 FFN HC normalizer 的四路输出，形状 4×2048；h_flat 维度 8192。原有 router 使用经过原始 HC mix/collapse 的 x（2048）得到冻结 logits z0。新增 correction：

    d = 2 · tanh(W_up · SiLU(W_down · h_flat) / 2)
    z = z0 + m · d
    experts, weights = NativeNormalizedTop8(z)

W_down: 16×8192，W_up: 256×16，m∈{0,1} 是由 token phase 确定的 mask。应保持与原版相同的 RMSNorm gain、epsilon、路由概率归一化和 tie 行为，不能随意以未经 norm 的 8192 或已 collapse 的 2048 作为 h。作者的低秩 up projection 零初始化，以便初始增量为零。对已训练 checkpoint，delta 可以翻转 8/9 名附近的专家选择，这是**模型行为变化而非无损 kernel 优化**。

单层首跳 refiner 参数 8192×16 + 16×256 = 135,168；28 层合计 3,784,704，FP32 约 14.44 MiB，BF16 约 7.22 MiB。只启用 refiner，是有实质成本优势的诊断臂：省掉第二跳专家执行与其相关投影。注意该 checkpoint 为联训，router-only 不是独立训练得到的模型，不能假设其质量等于完整 v4。

### 2.3 第二跳：顺序依赖、无新增持久历史

首先完成原始第一跳（含共享专家及 HC 写回），取得 h_post1。再：

    u4 = per_stream_RMSNorm(h_post1)
    u = sigmoid(w_u · flatten(u4) + b_u) · m
    q2 = mean_stream(u4) + W_query_up · SiLU(W_query_down · flatten(u4))
    z2 = frozen_router(q2) + bounded_low_rank_delta(q2)
    e2 = frozen_routed_experts(q2, NativeNormalizedTop8(z2))
    delta_lanes = W_out_up · SiLU(W_out_down · RMSNorm(e2))
    h2[lane 2,3] = h_post1[lane 2,3] + u · tanh(g_hop2) · delta_lanes

约束：

- q2 的输入来自已完成的第一跳，不能把两跳独立并行或重复使用第一跳专家输出。
- 第二跳仍走同一批冻结专家参数，但输入、路由及加权不同；专家参数相同不代表输出可复用。
- 注入严格指向编号 2 和 3 的 residual streams，不另外写 lane 0/1。称作“正交”是作者的结构描述，不意味着学到的特征在数学上正交。
- q rank 64、router rank 16、out rank 32；u_gate_bias 初始 −2.5，g 初始 .55，最后 checkpoint 的 learned 数值需实际读出。
- 第 2 跳不重复 attention、GDN、shared expert；但其输出进入下一层后，**下一层原生 KV/GDN 值可能改变**。
- u 为软缩放门。上游活动行先执行专家，再使用 u 缩放结果，不是硬路由早停。若另外提出动态跳过 u 小的路径，属于新有损策略，须重新训练或做独立质量门，不能当作等价优化。
- 全量 200 tensors、18,202,640 个参数；FP32 72,810,560 payload bytes = 69.44 MiB，序列化文件标称69.46 MiB；BF16 payload34.72 MiB（文件34.99 MiB，包含容器等开销）。加载时实际按 parser dtype/shape 和文件尺寸核验，不依赖宣传中的 MB 四舍五入。

### 2.4 对照：C32 与 Qwen4 的局部计算不是同一机制

| 维度 | C32 | HC-Cascade v4 |
|---|---|---|
| 基座 | 原生循环 Inkling-2-Mini Base/Mini | 非原生整层循环 Qwen4 |
| 训练目标 | 将 R3 教师能力转给固定 R2 controller | 调整首跳专家选择及增加一次 routed-only hop |
| 计算 | 48→36 visits | 40 visits 不变，16 层增加 routed FFN |
| 状态 | 每原生 loop 的历史独立，减遍减少访问/槽 | 缓存槽数量不变，写入的具体值改变 |
| 证据重点 | 单 token NLL 与置信/任务；需独立自由生成验证 | 预算约束正确率；需本地质量/成本验证 |
| 开启范围 | 固定请求 R2 模式 | 指定 reasoning 行 |
| 直接兼容性 | 独立模型拓扑 | 不应复用 Inkling 的控制器或 C32 delta |

因此不应修改 C32 主实验的研究问题，也不把 HC-v4 叫作已实现 latent 多步 reasoning 的证据。它真正提供的是**更小粒度的可重复计算单元与额外宽教师监督**。

---

## 3. 真实实验数据复算与证据边界

### 3.1 四张 Radeon AI PRO R9700

同一 500 道本地验证的 BigCodeBench v0.1.4 Instruct 子集，76 Hard、300 参考答案更长的题、124 controls。不是完整标准榜单、也不是简单随机样本。四张卡分别 TP1，32 slots/card，共 C128；单次 greedy sample，seed17，max context/slot 16,384、输出 cap 4,096 包括思考和正文；INT8 KV，adaptive DFlash2 最多 7 drafts，共享19.07 GiB pinned PLE/ngram 表。加载已结束才计时，独立 grading 不计入 elapsed request run。

| 指标 | Stock | HC-Cascade | 复算 |
|---|---:|---:|---:|
| Pass@1 | 213/500 (42.6%) | 234/500 (46.8%) | +4.2 pp，成功数+9.86% |
| Hard | 18/76 | 22/76 | +5.26 pp（仅76题） |
| 总完成 token（含 reasoning） | 921,344 | 774,377 | −15.95% |
| reasoning token/题 | 1,106 | 876 | −20.80%（作者均值） |
| 系统吞吐 token/s | 4,390 | 3,005 | −31.55% |
| 请求批墙钟 s | 209.9 | 257.7 | +22.77% |
| 输出触顶 | 54 | 21 | −33 |
| 触顶且无可见答案 | 35 | 14 | −21 |
| 成功题/分钟（系统级） | 60.89 | 54.48 | −10.52% |
| 系统总秒/成功题 | 0.98545 | 1.10128 | +11.75% |

最后两行是四卡并发批次的系统成本，绝不是单请求平均延迟。不能用 257.7/234 推断普通用户单次回答时间，更不能推算 4090 B1 3005/4 token/s。

**统计：** 只有总计数，不知道逐题交集。设 b=stock 通过且 v4 失败、c=v4 通过且 stock 失败，则 c−b=21，b 可从0至213，配对不一致 d=b+c 可从21至447。精确双侧 McNemar 在这些极端范围可从约 9.54e−7 到 0.344。没有逐题配对结果就不能报显著性，也不能说净增21与无答案减少21一一对应。可减少触顶是值得验证的机制，但不是证明 latent stepwise composition 的证据。

### 3.2 DGX Spark GB10 与宽预算

上游模型卡在不同硬件、量化和测试条件中提供了更接近本地 xhigh 方式的信号：

| 试验 | Stock | v4 | 解读 |
|---|---:|---:|---|
| BF16 AIME24，4–6K | 73.3% | 76.7% | 短预算 |
| BF16 AIME25，4–6K | 53.3% | 60.0% | 短预算 |
| BF16 LCBv6@4K | 53.3% | 55.0% | 约 120 道宏平均 +3.34 pp，不能代表长生成 |
| GB10 NVFP4 C4 AIME24+25@32K | 56/60 | 56/60 | 双向各2翻转，速度208.7→170.5 |
| GB10 NVFP4 C4 LCBv6@32K | 46/60 | 43/60 | −5 pp，181→143.8 token/s |
| tool-eval-bench 69 宗 | 93/100 | 91/100 | 减2分，不是99%严格 tool calling |
| 五个 agentic app | 8,872 s | 9,678 s | 增9.08%；token 618,660→555,139（−10.27%） |
| 单次长文件写入 | stock 16,384 token 耗尽；223.1s | 107s 成功 | 有代表性个例，不能代替总体分布 |

文档称 32K 为 uncapped，实际上仍有 32,768 上限，此处叫“宽预算”。456 次 stress、needle 或零 XML leak 是作者特定检查，不自动证明客户所有 Chat/Responses、多轮/多工具都安全。LCB 两臂各自通过的独占集合为 stock8、v4 5，两者共通过38，选两者的事后并集51/60是 oracle 上界，不是可获得的免费能力。

作者把宽预算退化归因于训练样本短（不超过约3.5k），coda 末段 L31/35/39 修正饱和，部分 late core Hop-2 弱。在已看过的13道翻转题上对 L28–39 的 refiner up projection 乘0.50，由5/13恢复到7/13（stock8/13）。属于事后定位和小样本消融，不是全60题或新盲集的确认，不可直接标最佳部署值。

### 3.3 单卡验证与边界

Radiance 自报一张 R9700（32GB、gfx1201）16并发短乘法检查，1253 completion tokens/1.53s≈819 aggregate token/s、draft accepted939/1163=80.74%、16答案正确。显存25.48 GiB（含7.39 GiB int8 KV reserved），host pinned PLE约19.07 GiB。不同于4090：模型 IQ4R、32K每槽、不同 architecture/kernels、并发。**不能将 80.7% 当本地 8K/200K、真实 coding、xhigh 或当前 T3 的接受率。**

较重要的是“原生投机验证能够正确处理按分支相位的额外 MoE”这一设计，而不是吞吐数值。HDL/HIP kernel 在 256 线程算 logits 后有串行 top8 选择（参见 cascade_kernels.hip L94–118），不宜在 SM89 原样照搬。

---

## 4. 4090 成本模型：何时性能可能有净收益

### 4.1 显存与带宽账

| 项目 | 估算 | 适用边界 |
|---|---:|---|
| 全 FP32 adapter payload | 69.44 MiB | 不含 allocator 对齐、文件 metadata |
| Refiner-only FP32 | 14.44 MiB | 28层低秩首跳独立启用，需实际 loader 支持 |
| 上游共享 scratch | 128×(8192+2048+65)×4=5,276,160 B≈5.032 MiB | 每行约40.25KiB；不含 MoE 局部临时、activation、graph |
| 额外长期 KV/GDN slot | 0 新增 | 语义内容可能变化；pool 和图本身仍消耗显存 |
| 理想每 token 全 FP32 adapter 权重读下界（若全部从DRAM读一次） | 72.81MB/945.9GB/s≈0.077ms | 只是该数据路径的理想带宽时间，不是端到端开销 |

若原常驻 expert bytes 均匀分布、每层每 token 8/256 专家、16/40 层再读一次，粗略额外 expert weights logical footprint = 12.22 GiB×(8/256)×(16/40)=0.153 GiB ≈164MB；用 945.9GB/s 得约0.173ms 的理想读取时间。不能凭此预测实际延迟：实际每 expert bytes、频繁 expert、L2 命中、融合/dispatch/quant 和两跳依赖会显著改变成本；同一专家跨行共享权重对 verify 有益但不能假定发生。

本地 24GB 需用相同 max context、同多个 session 的真实 GPU 峰值/allocator 可用测量判断。上游25.48 GiB 完整 R9700配置不能直接部署到24GB。如果需要降低上下文或驱逐长主会话才能装全量 adapter，该方案不能通过本地质量/容量合同。

### 4.2 每成功任务时间推导

定义 N = 总生成 token（含思考）；R = 完成 token /真实 decode 墙钟；W = 端到端用户观察墙钟（含 prefill、queue、工具、网络等）；S = 成功数量。主指标：

    seconds_per_success = sum(all_request_wall_including_failures) / S

对同一批并发请求，另报 batch_wall/S 和 success_per_second；不能将其与上述 per-request sum 混为一谈。每任务另保留 TTFT、decode ITL、P95、工具成功、cap-hit、输出长度。

简化仅 decode、忽略其他开销：t=N/R。上游 r_N=0.840486，r_R=0.68451，r_S=1.09859。若要求相同成功数下耗时不增加，需要 r_R≥r_N，即吞吐下降不超过约15.95%，相当于单 token 时延最多上升18.98%。若保留该实验相对成功数+9.86%，则成功成本打平条件 r_R≥r_N/r_S≈0.76506（可下降23.49%）。实际0.6845，未达到。反过来在固定 r_R=0.6845 下，要成功成本打平，N ratio≤0.6845×1.09859≈0.752，即至少减少约24.8%总 token；实测15.95%。

**示例而非测量：** 固定 token 比0.8405，成功率比=1；给不同候选 throughput 相对值：

| 吞吐保留 | decode wall 比（0.8405 / 吞吐比） | 同质量时解释 |
|---:|---:|---|
| 100% | .8405 | −15.95% |
| 95% | .8847 | −11.53% |
| 90% | .9339 | −6.61% |
| 85% | .9888 | −1.12% |
| 80% | 1.0506 | +5.06% |
| 68.45% | 1.2279 | +22.79% |

历史 Pi102 T3 单 token 2.103ms 为例，如果重测后保持这个基线、token ratio仍0.8405、质量相同，decode break-even 候选不超过2.502ms/token；要求同质量快10%则≤2.252ms/token。真实 prefill/工具/排队需完整报告，不能把该表作为4K或32K上的速度承诺。

### 4.3 目标与草稿的联合账

    effective_ms_per_committed = (draft_ms + target_verify_ms + state_commit_ms + sync_ms − overlap_ms) / committed_tokens

同样 3.4601 committed/round、2.103ms/token 的历史值：约7.276ms/round。假设 router-only/完整 cascade 改变 target logits，接受长度可能大降；现有 DFlash2 有效吞吐不再等于 stock。必须分别报告 plain B1、同目标 DFlash2 B1、混合 session 多行；不靠关闭草稿后较弱 stock 作最终对照。局部 profile 记录专家 union、实际 bytes、分组、phase masks、拒绝后的状态恢复；wall 测不挂 profiler。

### 4.4 两种成功标准不能混

- **短预算能力研究门：** 固定 4K/8K 时，配对盲集准确率有实际提升（建议≥3pp且双侧区间下界>0），输出存在率改善，但允许墙钟恶化并单列“能力候选”，不得说解决当前性能瓶颈。
- **性能部署候选门：** 相对于最强符合约束的 stock（同等任务、预算或等墙钟），质量非劣界−3pp；成功成本点估和95%CI上界均≤0.90，P95 E2E上界≤1.03；真实工具及长上下文能力不退步；容量/状态安全通过。这是探索的建议门，执行前与当前台账合同协调，不擅自放宽。

如果 router-only 同质量速度改善非常小，但在固定短 cap 有明确的质量提升，则可作为离线可选模式单列；生产默认值仍不动。

---

## 5. 本地源码落点与接口设计

### 5.1 已存在的技术资产与需要增加的狭窄接口

| 已核的代码 | 作用 | 迁移方案 |
|---|---|---|
| [plan.rs L188–232](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/plan.rs#L188-L232) | 旧 looped plan 对重复 visit 分配独立 KV/GDN，缺少 draft taps | 使用原40-visit stock plan，不调用旧 looped plan |
| [launch.rs L421–441](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/launch.rs#L421-L441) | 原生 fused router GEMV + topk | 优先新增仅实验使用的 pre-topk correction 接口；off 完全保留原快路 |
| [lazy.rs L147–151](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/lazy.rs#L147-L151) | 旧 loop weights 禁用 lazy path | 不只移除保护条件；独立证明 mask、draft taps、提交一致 |
| [prefix.rs L107–116,177–211](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/prefix.rs#L177-L211) | 基于 salt 与相同 token 前缀复用 | 新 profile/id 定位，与相位历史 provenance 一起判定 |
| [qwen4 模块目录](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4) | reference/weights/session/draft/hostpark | 最小 standalone adapter 对应模块；现有加载器、grouped expert、DFlash2 只在必要点复用 |
| [API 当前入口](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/api/src) | Chat、Responses、reasoning/tool 解析 | Phase 用生成 token IDs 及已提交状态，不由展示层 SSE 字符串猜测 |

提议研究分支名 exp/hc-cascade-sm89（创建须后续执行授权），独立目录如下。若最新源码已有相同职责，复用而非创建同名重复层。

| 提议新文件/模块 | 单一职责 |
|---|---|
| crates/model/src/qwen4/hc_cascade.rs | typed config、loader、adapter identity、layer ranges、mode |
| crates/model/src/qwen4/hc_cascade_ref.rs 或 CPU 独立参考脚本 | f64 方程与阶段输出的 oracle；仅诊断 |
| crates/model/src/qwen4/session/hc_cascade.rs | stock 40-layer execution 中的 per-row phase mask、scratch 生命周期、首/二跳调度 |
| crates/model/src/qwen4/session/launch.rs（最小改动） | 启用时 route pre-topk 与 routed-only branch；关闭时原函数原路径 |
| crates/model/src/qwen4/session/prefix.rs、hostpark/checkpoint 对应模块 | 只有 HC04/05 通过前置门才修改：cache identity/provenance、snapshot/restore |
| crates/kernels-src 对应 CUDA 子目录 | 仅当 HC07 证实数值正确且实际收益有空间才做 SM89 kernel，不在 P0 拆新后端 |
| ledger/tools/q4/exploration/hc_cascade/（独立产物目录建议） | 冻结清单、公开/合成题生成器、判分契约、统计、执行 receipt；不得覆盖旧回执 |

建议接口（设计契约，不是现存 API）：
- CascadeMode = Off | RefineOnly | Full | HopOnlyDiagnostic | CodaHalfDiagnostic；最后两项仅消融，不开放生产默认。
- CascadeIdentity = {adapter_sha256, config_sha256, base_assets_sha256, overlay_id, arithmetic_version, mode, layer_scales, phase_policy_version}。
- PhaseRow = {sequence_key, generation_epoch, absolute_pos, parent_row, input_token_id, phase_before, phase_after, active}。parent_row 只能指向同会话已合法前驱或已提交 anchor。
- PhaseHistory = 每个已提交 token 的模式或者压缩后的确定性区间＋摘要；保存来源、适配器身份和明确的逻辑时间，不存未提交枝。
- PhasePolicy 初版只支持锁定参考模式。Off 直接不加载 sidecar、不分配 scratch、不改变 cache key、不改动旧调度。
- 函数契约（建议）：resolve_phase(parent_state, token_id, row_kind, policy) -> (next_state, active)；route_refine(h_norm4, logits_fp32, params, active) -> logits_fp32；hop2(h_post1, frozen_router, frozen_routed_experts, params, active) -> h4；全部独立测试，非活动行走原路径。
- checkpoint / archive 新 schema 不认识旧 sidecar 时拒绝或按明示语义从有效前缀重建。不能模糊 fallback 到相同 token 数但不同历史值。

### 5.2 数值与 kernel 迁移原则

先正确性，后测性能。使用现有 CUDA stock attention/GDN/PLE/HC/experts/activation，无新通用 Rust GPU backend。Radiance native 在 adapter 算术中以 FP32 保存（BF16 资产也转换），复现时先使用发布的 FP32 文件作为主臂，BF16 资产作为格式/精度独立对照。中间 cast 点、SiLU、RMSNorm、tanh、TopK norm、专家加权必须按参考实现，不能因为想融合就改变舍入。router ties 以现有底座合同处理，参考端验证排名 margin。

首跳启用时如果 fused kernel 无法插入 δ，就先走可验证的 eager 独立 router logits + correction + native select；不得在已经得到 Top8 后对原选中8个专家重加权冒充完整 refiner。后续优化才尝试将低秩投影/SiLU/δ 与 router kernel 合并。

二跳复用现有 grouped IQ 的 routed-only 路径，不重新跑共享专家，不误触其他全局状态。q2 依赖第一跳 HC 写回；执行顺序必须在下一原始层开始、尤其下一次 GDN/QSA 缓存写之前完成。低秩缓冲跨层共享只有在 stream/event 生命周期明确时许可。优先测当前 group sizes 和样本的真实专家 union，不扩大 verify width 已闭合的 C3b 方向。

---

## 6. Phase、KV/GDN 和 speculative decoding：最重要的状态合同

### 6.1 “1× cache” 的真正含义

即使每层只执行一次，h2 会改变下游隐藏表示和后续缓存写入。设 S(prefix, phase_policy, adapter) 表示完整模型历史状态。相同 prefix token IDs 在全 stock prefill 与历史上部分 token 经 cascade decode 时，一般不能假定 S 相等。

上游实际 [batch.cpp](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/core/sched/batch.cpp#L1156-L1185) 不为输入 prompt 行开启 cascade；已提交 reasoning start/end 用于被 preempted 请求重放；verify tree 继承父节点相位而非兄弟。原实现只在 phase 未确定的阶段要求前一步先 commit，[scheduler.cpp L3779–3786](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/core/sched/scheduler.cpp#L3779-L3786)。批次里有 reasoning row 时 [qwen4exp_fp8.cpp L2346–2352](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2346-L2352) 回退串行层路径，cascade_ffn 又按连续相位段拆行。吞吐损失既来自额外计算，也可能来自流水失效/批次碎片化。

本地首要不变量：
1. 同一权重、token 和 phase provenance 下，cold rebuild 与 warm resume 在规定数值合同下相等。
2. 同样 token、不同相位版本的前缀不可无判断共享 cache/snapshot。
3. 被拒绝草稿不改变已提交 phase、KV、GDN、conv、draft history、RNG、position。
4. 主会话恢复、子会话、取消、抢占、park/restore 不混淆 SequenceKey/generation epoch。
5. Off mode 与旧 stock 从 fresh state 运行 bit-exact；全请求从未激活 cascade 的 no-think 测试同理。**曾有 cascade history 的“输出相位 off”不代表后续 logits 等于独立 stock 请求。**

### 6.2 明确定义两种跨轮语义，只选择一个

| 语义 | 定义 | 好处/代价 |
|---|---|---|
| A：每个 HTTP turn 以输入 prompt 全 stock 重建 | 过去 assistant reasoning 即使原生成用 cascade，作为下一次请求输入全部用 stock；上游文档的自然语义 | 比较容易复现；缓存只复用到相位首次不匹配处，之后按 stock 重建，可能增加 TTFT |
| B：持久会话逻辑相位历史 | 将以前已提交的 assistant generated segments 的相位 provenance 原样保存并按此重建 | 保持 warm/cold 一致并可保长主会话，但需要 API 明确可识别会话身份及历史证据，非默认语义 |

HC00–03 不需要选择生产语义：初期**关闭 prefix reuse / park 的实验会话**，每个样本 fresh，确认机制；进入 HC04 必须锁定 A 或 B。推荐优先 A 作为参考，B 另作需要保留原计算历史的实验。不能让 A 的 cold 和 B 的 warm 结果一起算“命中”。如果 A 的 TTFT 实测成本过高，证明是容量/状态合同问题，不凭省时强行复用。B 不能依据相同 token ID 即假定之前是同一生成事件。

### 6.3 相位状态机测试矩阵（CPU-first）

- 模型自身 tokenizer 的开/闭 reasoning tag token 序列（包含多 token 标记、特殊 token IDs、split marker），明确 token 的相位按输入行/预测下一个 token 的坐标，不把模型输出展示文本位置当成 input row。上游 anchor 行与 drafted 行 state.push 细节须用逐行黄金 fixture 核对。
- no-think、raw completion、未识别 schema、prompt 中字面出现 think tag、工具结果里包含相同字符。
- 正常进入 Think、正常退出、关闭标记落在候选第1/2/4/8行、在该标记前后拒绝、仅接受 anchor、全部接受、输出上限强制闭合、EOS、cancel。
- 多候选树若后续接入：A父节点结束思考不影响B兄弟，parent 指针跨 session/无效位置须拒绝，树单链等价原链。
- 多 session 混合：A active，B stock，C 切换；交换 row order、batch padding、同 token IDs 不同生成 epoch；提交的 phase 历史不依赖行排序。
- Prefill chunk64/256/1024（以支持范围为准）、跨 chunk 相位边界、resume 到最后已提交 token；如 A 语义必须拒绝旧活动后缀，即使 token 完全相等。
- 受系统 cap 强制闭合、工具 schema parse、不同请求格式；相位依据已提交 token 而非流式返回 event 到达顺序。当前 Responses strict:true 的拒绝契约不能被修改为假支持。
- C32 独立循环没有相同的 Qwen4 reasoning mask 假设，不将此 phase 机制无验证移植过去。

### 6.4 DFlash2 验证合同

完整 v4 对草稿而言是新 target，即便原有草稿 checkpoint 可以提出候选，也不能假定接受率、draft features 与原模型相同。target 投机协议满足：
- 固定 stock 或固定 v4 profile，各自 plain 与 speculative 对照；greedy token IDs 最少要一致，采样按既有 exact acceptance 或经验证分布检验，不要求不同随机数调用序列能逐 token 重合。
- target feature taps 仍位于原生 visit 定义的位置，但**要确认其测量的是完成所有适配器变化后的原正确 tap stage**，不能使用首跳未注入的残留数据。
- 只有接受的候选 token 及正确 bonus/anchor 顺序可提交；恢复已提交状态后的新 logits 与同模式 plain 冷重放一致。
- KV、GDN、phase history、draft cache、RNG、checkpoint 一起进提交/回滚。phase mask 有一个未知边界时，第一版可保守 host commit 后才 stage 下一 target，清晰记录因此损失的 overlap。
- mixed batch 中 stock 行关闭 adapter 的数学路径保持原生，但行分组和计算顺序可能造成 last-bit 差异；使用本地已冻结 bitwise/数值变化合同区分。不可偷换测试基线。

---

## 7. 数据、实验矩阵、统计合同

### 7.1 题集设计

不要拿旧 LQ-R03 的接近满分小题集当主要增益测试，也不要将 public leaderboard 池化为单个 iid 样本。HC00 先确定失败机制和分桶：

| 分层 | 任务例 | 评估关键 |
|---|---|---|
| Budget-stress coding | 固定 Python/Rust 合成算法任务、独立单元测试；公开 BigCodeBench 另列 | 4K/8K真实触顶、功能正确、可见答案 |
| Agentic/tool | Pi/Codex 模拟的多轮合法工具输入输出、参数校验、文件修改结果（无真实外联） | 正确调用/格式/最终任务，失败成本 |
| Long-context | 32K/128K/200K 近名实体查找、结构化复制、变更后追踪 | F2 归因与源位置，cache / phase 恢复 |
| Control | no-think、简短问答、一般 code、固定 I/O | Off / no-active 原生等价与非回归 |
| Mechanism | state tracking、N-hop、多步骤生成 | 尽可能人工可判的中间状态，配对 counterfactual；非 C32 主盲集 |

从既有 taskbench 回执聚合匿名指标确认 cap-hit/blank，而非读取不必要的实际私密交互日志。公开数据、合成数据、真实业务验证分开记录，由独立评审核对题目与 oracle 质量。参考 v521 的判分审计（旧错误解法漏21/237，修后246/246拦住），每个新增生成器必须先验：正确实现通过、错误/空答/部分正确/错误工具调用判失败、无效题面排除规则一开始冻结。不能事后删难题或把工具错误归于 harness 后排除。

### 7.2 比较臂与选择纪律

| 代码 | 实验臂 | 说明 |
|---|---|---|
| S | Stock same base, same draft config | 默认主对照；low、高、xhigh 分别记录 |
| S+ | Stock 等墙钟/等成功成本可用预算 | 只通过真实可部署的 max_tokens/effort 控制，开发集定标，不按单道题事后选择 |
| R | Router-only | 挂原 checkpoint，但仅首跳 refiner active，禁止二跳；用于机制消融 |
| H | Hop2-only | 关闭首跳 delta，保留二跳全部参数；用于归因，不默认 deploy |
| F | Full HC-Cascade v4 | 固定原始权重/层段，不改参数 |
| C | Full + coda scale 0.5 | 后验建议的预注册独立消融，仅在 dev 确认；不得在盲集调 |
| Z | 零 sidecar/Off | identity/phase negative control；并非质量竞争者 |

核心首测 S/R/F × 4K/8K/32K（可先4K/32K）。H/C 仅在 F 有信号后添加，且不以更大的候选池挑最佳制造过拟合。No-think 是必须通过的 guard，不是 F-v4 能力增益主评测。固定 greedy seed17 用于与外部协议作诊断；真实任务再用既有生产采样设置，至少 3 配对 seeds，锁 temperature/top_p/top_k、effort、same task prompt、tokenizer/template 和超时。

对于固定 token 帽与固定墙钟两类，分别报告：输出 cap 包含思考+正文，是否存在独立 thinking cap/强制结束/工具调用上限，等墙钟通过开发集 freeze 的档位得到，不能用某臂多次试跑后挑最好结果。算法题允许多个合法答案时由执行 oracle 校验，而非字符串等同参考。

### 7.3 统计和规模

- CPU pilot：48 个独立 task 或 48 对世界（96 prompts），类别均衡；仅用来找失败形态和确定可行参数。若观察到效应但样本小，标 PROMISING，不宣称显著或上线。
- GPU 开发阶段推荐 48–96 独立题，配对 AB/BA，多次重复按题聚类。先 plain 短上下文；确认可行后再扩。
- Confirm 首批 384 独立 worlds/tasks，规模依据 pilot discordance 和目标置信度冻结；pair variants 同一个 world 只能计一个聚类单元。盲集由独立人/agent 控制，选臂冻结后才揭盲。若目标质量非劣 margin3pp，基线/候选不一致率 q=.10，在近似真差0、双侧95%+80%功效下 n≈(1.96+.84)^2 q/.03²≈872 独立单元；q=.05 约436。此为样本规划近似，不是最终置信区间；实际按配对分布、聚类和更严格多重检验校正扩大样本。
- 4K/8K/32K、不同 effort、多个臂不做事后逐项淘金。先冻结主要假设 R/F 对 S 的 4K 能力 gain 或业务成功时间；其他分层为诊断，明确多重校正，必要时做新盲集。
- 任务通过率用成对差 + paired bootstrap 95%CI（独立世界聚类），greedy 二值对照同时报告 W/L 和 exact McNemar。仅边际 pass count 不够。
- 成本与质量一起统计：所有失败、空答、截断、异常、超时均计入总 wall；不要只算成功请求的平均时间。相同 arrival schedule 对比 C1 与多 session。
- 把“既有任务成功”“新增成功”“回退失败”“cap 消失但仍失败”“cap 消失且成功”作为逐题交叉表，拆解提升是否只来自截断。
- 状态契约测试自动化必须100%通过（安全性不做容忍率）；行为质量变化按统计协议，off/no-active 等价根据固定同形状路径逐位。


## 8. 独立实验卡（HC00–HC08）

以下工期为预算建议，不代表已测执行速度。每项独立 receipt，门未过时仅补该门且不向下扩大范围。所有 GPU 运行须另行授权；只有 CPU 文件级与合成 reference 检验可以主动安排后续任务。

### HC00 · 失败归因、数据冻结、成本基线（P0，CPU-first）

**问题：** 当前用户默认 xhigh 有多少真正因预算用尽导致未成功任务？能否在不改变模型的情况下提高成功率？

**输入：** v522/v518/v517 回执、v521 修订后的判分协议、已脱敏汇总；不访问私密原始消息。**产出：** baseline-lock.json、tasks.jsonl、oracle_tests.json、budget_audit.md、预注册 prereg.md。

- [ ] 读取最新 engine main / ledger 4090-report HEAD，核实生产二进制、base/overlay/draft hash、CUDA/SM89、context/packing；不覆盖已有 ledger 冻结版本。
- [ ] 从已允许的实验结果枚举 success、cap_hit、blank_after_cap、tool_error、wrong_answer、timeout、cancel、max_context 等互斥主失败原因，另记录多标签辅助因素。不能仅凭模型实际生成了长文本认定它需要额外思考。
- [ ] 将三类输入分开：工作负载常规、固定小 cap 压力、长上下文压力。对于小 cap，开发集筛出 stock 30–70% success 的格子；独立盲集按相同生成分布保留，不筛错题。
- [ ] CPU 制作题面、正确性 Oracle 与恶意/错误解法负控（这里指故意写错求解器，不进行攻击），固定 seed / template / task_id / world_id。正控全通过，负控全拦截；题面模糊者在运行前排除并保留原因。
- [ ] 登记同墙钟 stock low/high/xhigh 配置方法；明确真实 4K/8K/32K 是输出 token cap，主 context 不能缩短。
- [ ] 实施前预注册主要终点、NI margin、最小效果、时限、盲集开启条件、试验预算。若现有实际失败几乎没有 cap 类（建议阈值：在独立样本中少于5%且上界也不足以支持≥3pp 提升），标为技术储备；不自动移植全套。若缺乏可用真实任务记录，则用公开/合成 pilot 验证，不能假装已测业务占比。

**成本：** 预计 CPU 0.5–2h，无模型加载。当前台账已对旧循环做过 Q1，不再重复旧工作。**门：** 冻结任务和评分，明确短 cap 有可证伪的收益场景；否则 STOP_AT_HC00。

### HC01 · 适配器 ABI 与局部数值 oracle（P0，CPU-first）

**问题：** 发布 adapter 能否从同一公开权重产生确定、可测试的局部运算，且不会破坏原模型？

**输入：** 固定 HF config 和两份 adapter；不下载整套 BF16 底座，不执行第三方远程 Python 代码。仅后续需要时下载锁定 sidecar 与对应 JSON 并检查校验值。

| 文件 | 上游 SHA256（主文件） |
|---|---|
| hc_cascade_v40_qwen4_35b_fp32.safetensors | b2db284ee9b6d141d31fdb736df7f5498f96a9061365a9e4f2cdba25a90b4d17 |
| hc_cascade_v40_qwen4_35b_bf16.safetensors | 71142888b8cc0eb5d158621e700d70fb7d570aec026c3b1d8ac4ebde83c05e66 |
| config.json | 8a51a4fdba27e34e8d581f9e3130680146ba23561a6e13d60e30d75381e29b17 |

**接口：** lock_adapter(path,json) -> CascadeIdentity + TypedTensors；refine_f64(h,z,W) -> corrected_logits；hop2_reference(post1,expert_oracle,params) -> updated_h4。

- [ ] 解析 safetensors header，核对 200 tensors、18,202,640 scalars，layer ID、维度和 dtype；FP32/BF16 文件分别锁 hash，不误把 BF16 磁盘尺寸作为 FP32 实际 VRAM。
- [ ] 固定模型几何 40L/2048/4 streams/256 experts/T8，输入 layout、量化基座映射、refiner 数据源、两次 RMSNorm、activation/cast 次序。未知 tensor、多/缺 layer、wrong shape、NaN/Inf、非法 scale、错 base id 应阻止模式开启；不要自动部分加载。
- [ ] 在独立 CPU f64 参考中实现第2节方程。用小尺寸合成 expert deterministic 矩阵、全尺寸 adapter 轻量输入 fixture 分开验证。测试名建议：test_refiner_zero_is_identity、test_router_delta_bound、test_masked_is_identity、test_hop2_uses_post_first_hop、test_lane_01_unchanged、test_shared_expert_called_once、test_no_extra_slot_allocation。
- [ ] 测试 native normalized top8 8/9 margin、同分 tie、+/-极端 logits、饱和 gate、zero adapter、active/nonactive row interleave；补 full f64 vs fp32 预差值。若 refiner 改动了未选专家，必须仍可使其入 Top8。
- [ ] 按参考文件的算式和 tensor 名审查，记录缺失的训练模块。不直接运行不完整 HF 示例，不通过 trust_remote_code 让未验证代码介入用户环境。
- [ ] 编制 local_adapter_receipt.json：所有来源、参数、已读取而非推测的数值、实验限制。提交可复跑 CPU tests，phase oracle 可同阶段独立实现。

**成本：** CPU 1–3h；本地资产不足100MiB（只全量FP32），两版本皆取约110MB。**门：** shape/identity/finite、负控、公式单测完全通过，确定接入兼容性；否则 BLOCKED，不能先动 CUDA。

### HC02 · SM89 最小数值原型，首跳与第二跳正交消融（P0）

**依赖：** HC01 PASS，获得独立 GPU 实验窗。**问题：** 现有量化底座上的 refiner/完整 v4 是否能正确执行？先不优化 kernel。

**方案：** 固定 stock 40 visits，独立模式 Off/R/F/H。B1，plain 无草稿、fresh session 无 prefix reuse；原版对照必须同样关闭 draft。使用独立实验可执行文件与临时配置，不能替换生产。

- [ ] 以 test_off_path_exact 为首个 gate：禁用 mode 时实际使用原始 plan 和 kernel，固定 tokens/positions/shape/seed，分层 hash、logits、greedy token IDs、prefill 状态与可信 stock 一致。
- [ ] 只在 [12,40) 活动行读 norm4、计算 bounded delta 并添加在 native pre-topk logits。验证路由 ID、评分、8/9 margin、shared/routed expert 编号、专家权重 sum。小数值比较优先分层 f64/FP32 参考，完整量化模型使用同底座同 shape 的 eager/reference。明确舍入边界和 tie，不用另一量化模型的 logits 作为 bitwise 基准。
- [ ] 引入 hop2 时测 [12,28)：完整第一跳 HC write→ q2→ routed experts→ 仅 lane2/3 inject；probe 下游 attention 输入、feature tap；确认统计 attention/GDN 每层一次，新增长期 slot=0，shared expert 未第二次执行。
- [ ] 测试 H hop-only 与 R refine-only：两者均为诊断消融；同一 checkpoint 共同训练，不能把两种效应相加或据此独立归因。保留 Full 原样作为参照。
- [ ] 分开记录 delta 饱和率、Top8 Jaccard、flip×margin、u分布、各路注入范数、两跳 expert overlap、异常激活、分层耗时与实际DRAM。仅采样少量位置，避免 profiler 干扰用于性能判断的真实 wall。
- [ ] B1 8K/32K 各固定短段，zero/refine/full × active/nonactive，重复至少两组种子与同形状 ABA，比较 complete state；无显存增量的假设必须实际核 allocator 统计。
- [ ] 交付 per_layer_ref.json、selftest.txt、memory.json、eager_perf.json、profile fingerprint。新增测试失败则修最小错误，不把误差门放宽当修复。

**门：** off/no-active 全等；激活模式与显式参考数值符合冻结合同，所有不变量正确；同模型上下文无额外 persistent cache allocation；无 OOM。发现模型数值异常不得进入长生成。**预算：** 小窗预计0.5–2 GPU·h 首筛，不保证能在既有24GB窗口内完成；不足时停并重算资源，禁止挤压生产。

### HC03 · 固定 cap / 等墙钟能力实验（P0）

**问题：** 与 v2.2 不同的新拓扑有实际能力收益吗？路由修正足够吗？额外第二跳值不值？

- [ ] 在独立测试 GB/stock/model preset 下完成 S/R/F × 4K/32K，方向明确才增8K及 H/C。初期按 full FP32 adapter，base IQ3_S + Swift locked；禁止同时改 base quant、head、prompt template、草稿、KV dtype。
- [ ] 第一轮 48–96 题，随机独立题序 AB/BA；greedy 阶段与外部协议相近，之后真实 xhigh/low/high 生产采样协议单列。cap 触顶统一定义为 output budget 达上限，不手工延长 v4 的输出。
- [ ] 对每题记录 visible_answer、reason_tokens、total_tokens、passed、cap/blank、model wall、task wall、TTFT/P95、ground-truth verifier id。失败也计 cost。锁任务和模型 hash。
- [ ] 做“救回 vs 退化”的配对交叉分析，将 cap-hit 转变拆成确实新正确和仅多答了正文。用等墙钟 S+ 核查减少主动思考、提高原版 cap 是否已足够。
- [ ] 若 R 有正向增益而 F 增益不大且更慢，优先 R；如果 F 仅短 cap 提升并显著拖慢业务，标质量专项，不作为性能候选；如果宽预算出现退化，不靠短 cap 平均掩盖。
- [ ] 有明确 F 信号才预注册 H / C 消融。Coda L28–39 的0.5 scaling 是上游后验候选，不在同一盲集上多次调；记录 layer scales、应用在 pre-tanh 权重还是 post-tanh delta 的不同，必须复刻模型卡中的 up_proj×.5，不能混。
- [ ] 只有独立 holdout 确认固定预算增益（建议+3pp CI下界>0）或等预算质量 NI 且成本有前景才进入 HC04；无信号停止。样本不足得 PROMISING 则先扩确认，不跳去写 kernel。

**预算：** 初筛工作量可能随32K生成长度大幅增加。先用8–12道 dev 估时间，以2 GPU·h为第一预算（不是完整计划上限），冻结剩余任务规模；出现无信号提前停止。不能删掉长耗时失败。Artifact 示例 aggregate.csv / paired.json / cap_transitions.json / verdict.md。

### HC04 · 相位与缓存一致性/会话语义（P0，CPU-first + GPU）

**问题：** 在 real serving 中，缓存能否真正与相位/实际内容一致？这一关比任何加速更重要。

**建议默认研究实现：** A 语义，允许复用到匹配 provenance 的共享前缀，后续不匹配部分从正确的完整 checkpoint 重建。B 语义只是另一个实验 profile。不能按同一 token hash 直接复用生成后缀。

- [ ] 构建纯 CPU token state machine 独立 oracle，逐行测试第6.3节用例，生成 anchored chain、reject index、phase_before/after、commit ledger；随机种子固定，最少512个短随机 trial 并包含显式边界。
- [ ] 故意把两兄弟历史混用、交换 generation_epoch、令 closing marker 落在被拒行、冷热重放 phase 不匹配，确认 oracle/allocator 正确拒绝。测试名称如 test_rejected_close_does_not_close、test_parent_not_sibling、test_same_ids_different_phase_no_reuse、test_restore_carries_phase_provenance。
- [ ] 加载 profile identity 只在启用时改变 salt，绑定 adapter/hash/mode/phase policy/base。设计每页/每 checkpoint 确切 provenance，(tokens, phase, identity) 三者均一致才可命中；来源不清晰则保守 miss。
- [ ] 同一请求做 fresh prefill→decode→pause→restore；保存所有相关 KV/GDN/checkpoint 状态及相位。按同一合法语义逐层哈希与下一 token 对照。生成后续成为新 prompt 的 A/B 区别明确测试；切模式后严禁偷借旧 cache。
- [ ] GPU 测 8K→32K→128K（有独立授权）→204800/配置可支持的206848边界，混合1主+2短子会话、park→resume、cancel、显存不足等待、错 salt、重启。长主 cache 无损恢复是验收指标，不能重算后声称停放命中。
- [ ] 先不设计复杂跨 session phase 压缩。区间 run-length 只要与逐行 oracle 完全一致即可；migration 保守 fallback 正确，记录恢复或重算实际成本。
- [ ] Off 与历史 stock 生产路径的固定回放守住原合同（0.99–1.01 模型耗时比的自比噪声约束另重测）。测新候选 feature disabled 后无额外 allocated adapter 或 scratch，driver/config不变。

**门：** 合法同历史数值一致；不同历史不能错误命中；静态和随机测试100%通过；无串 session 状态、无死锁、无 OOM，报告实际 TTFT 和命中率。如果 A 语义导致多轮恢复成本不可接受，记录为新约束，需用户另行批准和B语义评估。没有通过前不能对外声称长会话支持。**预算：** CPU 1–2h，GPU 分段小窗先8K/32K，长会话压测再独立申请。

### HC05 · DFlash2 同目标验证和接受率（P0）

**问题：** 不牺牲 exact target 语义，能否保住现有强草稿路径？不假定80.7%接受率可迁移。

- [ ] R 与 F（只继续 HC03 胜出的臂）各自 plain greedy vs DFlash2 greedy，对固定 seed/tasks、相同 profile，w1/w2/w4/w8（以现有支持宽度为准），按每次提交的 token 比较。
- [ ] 抓取目标 adapter 活动时的 draft feature tap 位置与后续 HC 更新顺序，再做 stock off 一致性。拒绝后检查 target/draft/phase/checkpoint 复原，没有相符状态则后续一律 plain，不通过简单放开旧 lw 条件。
- [ ] 用 CPU oracle 构造 accepted prefix 0..w−1、bonus、停止标志、closing token 位于拒绝前/后、EOS/cap；在 GPU 上用人工固定的候选 token replay 逐一触发，验证 commit_after equals sequential_target。采样按已实现的接受公式做小词表穷举或配对经验分布测试，并记录 tie 和 RNG。
- [ ] GPU 性能拆成 draft, verify, commit, overlap, accepted_count, committed_count, rejection, phase transitions，按8K/32K/128K 与任务类别分桶。报告真实 ms/committed_token、verify width、accept ratio 之外的轮均 committed。
- [ ] 若 acceptance 降低造成 F/R 在 plain 有益但 spec 反而更慢，先用小样本证明 draft 特征分布漂移；不默认重训 drafter。只有 target 本身质量显著且节省前景明确才另立 aligned drafter 研究任务。
- [ ] 本地8K/长上下文的现有 T3 强对照作为最终比较；无草稿 stock 不是生产速度基准。

**门：** greedy同目标一致+采样/状态合同成立，target no-draft/with-draft 都有可解释的真实成本，不低于第4.4节主合同；安全失败直接NO_GO。**预算：** 1–3 GPU·h 估算，按开发试跑动态锁定。

### HC06 · 多会话和真实 Pi/Codex 请求（P1）

**问题：** 1 主 + 2 子代理是否仍能利用现有 GPU 批处理，而不是全局串行回退导致 P95 恶化？

- [ ] 分离 C1 和 mixed C2/C3（主会话 128K/200K + 2×8K 或2×32K）；其他配置及 context 预留一致。保留 4090 当前 VMM pool、state reserve、PLE page cache 和场景参数，实际 VRAM/host RSS/PCIe/SSD bytes 记录。
- [ ] 固定不同相位组合（全部 no-active、全部 Think、1 active+2 stock、主 stock+子 active、同时跨关闭边界），使用同 arrival trace、开环固定时间到达和闭环两种；记录 admitted、queued、cancelled、timed_out。
- [ ] 对 mixed C3 记录 group sizes、phase contiguous segments、extra expert unions、scheduler waits / commit barriers、latency per session。不要照搬 Radiance 任何一行 active 就 global pipeline 失效的假设；若本地需要保守串行，测实际比例。
- [ ] Pi 与 Codex Chat/Responses 各验证流式 reasoning、正常 tool_call、finish_reason、工具返回后继续、长上下文压缩、连续多个主/子会话切换。使用独立 sandbox fixtures，不触碰真实项目或执行外部工具。strict=true 仍按当前合同 400，不由实验适配器假放行。
- [ ] 对照 stock 原有真实 batching（C3a≤8行）和现有会话停放。禁止为提升 C3 throughput 把主 session 无限制等待，报告每类 P95 TTFT、长子短恢复、有效完成率和 aggregate goodput。
- [ ] 通过相同固定 workload 掉线、取消、restore fail 回归；CPU fault injection 的错误所有权与 R01/R02 相容。拒绝/容量暂缺不遗留 phase/draft 中间状态。

**门：** 性能候选 P95≤原同 workload 的1.03（报告CI）、无质量退步，main/children容量和恢复门通过。若只胜短 CAP 且多会话 P95 差，则仅记录受限研究模式，不改生产。**预算：** 单独批准，按实际 replay 与真实任务时长估计，不强制重做所有生产验收。

### HC07 · 成本归因与 SM89 局部优化（P1，仅前置通过）

**问题：** 哪个明确的额外操作阻止候选跨过“成功任务/秒”门？只优化实际测到的缺口。

- [ ] 在同一固定 token 流（强制 replay，用于性能隔离）做 stock、R、F 的 profile，计入 post-norm/low-rank/route-select、第一/第二 hop、scatter/gather、graph launch/commit、expert weight bytes，分 B1 和 B2/4/8。再做非 profiled wall 确认。固定轨迹只用于性能，不替代自由生成质量。
- [ ] 若 router-only 路由前拆分造成小 kernel 频繁启动且占总 decode 明显份额，设计 FP32 low-rank/tanh/topk 的融合候选；现有 TopK tie/normalize 不变。先CPU oracle、GPU 单算子逐形状，再整模；不为广告重写整个 CUDA backend。
- [ ] 若二跳 expert bandwidth/dispatch 是主瓶颈，统计 hop1→hop2 expert Jaccard 和 same-expert weight reuse，尝试在符合时序时重用权重 tile/cache、跨活动行 grouped expert。输入 activation 始终独立，不能直接复用 expert output。
- [ ] 若较大的 phase barrier/graph split 造成 wait，优先证明按合法事务 mask 的稳定 GPU row metadata，不允许未提交结果影响下一步。first pass 用精确 host commit baseline，对比优化在全部边界一致才可获得 overlap。
- [ ] 做层段/开关消融：原完整 F、R、独立 H、训练 checkpoint 原始 layer scales、half-coda。若需要仅选择少量 Hop2 层或 hard gate，则是**新模型策略**，必须设置独立 arm、盲测质量，不能归类 bitwise kernel。
- [ ] 首轮设门：单项端到端收益≥3%且误差/质量通过，或明确证明有更大的合并空间。基线同候选 target 的 kernel 比较；最终仍与生产 stock 的成功成本比较。

**收口：** 不追求所有微优化。上限未超过门就结束性能工作。输出 breakdown、roofline 实际 bytes、accepted lengths、A/B perf 及回滚脚本。GPU预算仅在前置成功后另行分配，此文件不授权实际操作。

### HC08 · Inkling C32 的同深度宽专家教师（P2，独立课题）

**科学问题：** 如果深度固定，改变每次选择/执行专家的宽度，有没有独立于循环深度的学习信号？哪类难题因更多 expert 计算获益，哪类只能通过额外 canonical loop 获益？

**借鉴对象：** HC-Cascade Python 参考实现有 stock top8 retention teacher、冻结 L12–39 top24 counterfactual teacher，在高 router entropy 的 pivot 位置加蒸馏项。它不是线上每 token 跑24专家，也不是证明 top24 一定是更好老师。源码 [forward_top24_teacher](https://huggingface.co/0xBakeer/HC-Cascade-v4.0-Qwen4-35B-A3B/blob/445767e4/cascade_v4.py) 和训练循环可核实；具体正式 checkpoint 训练配置/完整资料不可完整复现。

**必须先完成 C32 主研究原合同：** 原生 R2/R3 同 identity、教师深度×损失2×2，包括 R2-top64 vs R3-top64，保留完整/尾部概率桶对照。现有95.4% NLL closure 与单 token 64条不能说明真实自由生成能力；不将 v4 蒸馏直接写进主结果。

**设计（提案，须后续审核）：**
- [ ] 用小规模合成 MoE 或 frozen Inkling 原生 teacher 的已支持 eager path，核对 TopK 路由几何（具体 Inkling experts/top_k 以 config 为准），变宽专家数量须在原权重/合法专家数内，先作 CPU/numerical oracles；只有冻结 reference 支持且预算可控时才上实际模型。
- [ ] 与固定 same-depth teacher 对照：R2-top8（保持 native）、R2-topK（K>8 合法，先12或16，24仅在支持时）、R3-top8；有资源再 R3-topK 形成2×2。所有 teacher output 与学生数据/损失/temperature 匹配，学生固定原 R2 topology，保持 trunk frozen、controller identity。
- [ ] 先不训练，只在独立 dev pairs 上判断宽度 teacher 对 NLL、正确答案、错误修复/破坏、路由 entropy 和时间是否有价值；若更宽教师并不更好，就 STOP。
- [ ] 若有信号，新增“同深度宽教师”臂，使用与 C32 同等参数、训练步数、数据种子、选择规则。单列全量教师计算预算和 KFLOPs；高 entropy pivot 需无泄漏（仅当前 teacher state，冻结阈值），另作 matched random pivot 对照；不可在盲集后验挑 pivot。
- [ ] 用读取实际中间结果的方式验证 stepwise composition：成对世界只改变一个关键变量，读取中间节点、同范数 sham intervention，要求两个世界的输出均合法；包括多 token 自由生成试验，不能把宽教师概率更尖当成新理由。
- [ ] 仅对新课题跑最终盲集，不复用 C32 主确认集作为调参。对比相同资源预算下 native R2/R3、C32、C32+宽教师。必要时研究分解是否来自大概率锚点覆盖、expert 路由修复，还是一般 KD smoothing。
- [ ] 严禁把 HC v4 的 Qwen4 权重加载到 Inkling；两模型 hidden/stream/controller 合同不同。更不能声称两者同一个适配器或“把二跳直接移植到原生循环就会减慢/加速”。

**预算与门：** CPU-first，参考跑推理的显存先量；历史 C32 两遍训练峰31.3–31.4GiB，不意味着24GiB 4090可进行同流程训练。先冻结教师可行性和正向证据，再另行评估训练资源/quantized backward；不重启已被用户取消的 Colab 资源申请。此项不成为 Qwen4 deploy 或 C32 论文主路径依赖。

---

## 9. 汇总验收、停止和回滚

| 门 | PASS 必须具备 | 不满足 |
|---|---|---|
| G0 原因与可靠题集 | 真实预算受限任务信号，独立 oracle 正负控通过 | 储备/STOP |
| G1 ABI与数学 | hash、shape、层序、active mask、数值与路由选择已核实 | BLOCKED，先排错 |
| G2 局部真实模型 | Off/no-active 逐位；激活和参考匹配；无额外缓存槽/越界 | NO_GO |
| G3 能力 | 盲集配对改善，或非劣下实际成本前景；短 cap 与 xhigh 分列 | NO_SIGNAL/PROMISING(需新样本) |
| G4 history/phase | 同合法语义冷热/停放一致；旧 provenance 不误命中，拒绝不污染 | NO_GO，禁止 serving |
| G5 spec | same target plain vs DFlash2 正确；实际 committed/round 与净成本 | NO_GO 或技术储备 |
| G6 multi-user | 主+子会话正常，P95、峰值、队列、工具/真实任务符合合同 | 不作为生产候选 |
| G7 性能 | 成功成本 CI 上界≤.90；NI−3pp；P95≤1.03；实际容量不降 | 可选质量专项或结束 |
| G8 C32 机制 | 独立对照和教师有真实收益、盲集新数据成立 | 停止，不影响 C32 主线 |

**停止规则：**
- 确认失败因现有 stock cap/配置可解决，优先原生方式；不为了“用上循环”而上二跳。
- 任何位置信息、batch ownership、投机拒绝、工具输出语义失败，不用平均分掩盖。
- 公开 adapter 默认 xhigh 可能能力下降，预算压力优势不能作为宽预算质量非劣替代。
- 路由/二跳改变采样分布，不能通过比较 stock 的全部 tokens 是否相同来要求候选功能不变；只要求关闭路径等价、同一个候选实现 parity。
- 非激活 phase 零开销是设计目标，不代表曾经经过 cascade 的历史对后续输出无影响。若全 non-active 应实测原 baseline 等价；混合批 overhead 需单独报告。
- 输出 cap 相同但实际任务变长/工具操作更多，必须按端到端重新计账。失败/超时都不能被排除。
- 无新可复跑证据，不重复 L3 persistent megakernel、C3b 扩宽、旧 v2.2 loop 的已闭合工作。

**回滚：** 整个实验模式或 profile 关停，启动原有未改二进制/配置/资产，验证 checksum、/health、短无草稿/投机、原多轮恢复、原有工具与 strict 拒绝条件。通过标准的 feature flag 关闭原有的实验路径；不直接用新缓存对象恢复到原模式，先按原合同处理缓存版本/身份，以避免混用。若后续真的上线需用户另行批准，配备原环境快照、候选和原版二进制、原模型 hash、可验证的 rollback。当前任务不进行生产切换。

---

## 10. 交付格式与任务可派发方式

建议主 Agent 在隔离分支下以只读或小提交调度三个方向，根据依赖串行/并行：

| 工作组 | 先决条件 | 只负责 |
|---|---|---|
| A Evidence+Bench | 无 | HC00/03 题库、判分、数据冻结、统计，避免同时写核心引擎 |
| B Reference+Kernel | HC00有必要且HC01就绪 | HC01/02；只写新 reference、最小 eager；HC07 延后 |
| C Runtime/State | HC02/03成功；HC04可提前CPU oracle | HC04/05/06，phase/cache/draft，不能改 A 盲集 |

GPU 实验窗口由一位执行者独占，其他代理只做CPU参考、review或统计，不能并发跑 A/B 导致功耗/显存相互干扰。多模型权限、外部计算资源和预算均需按后续用户授权。使用独立 reviewer 对每一阶段的 correctness contract、实验设计和统计盲化逐项审阅。

每张实验卡明确状态 NOT_RUN/RUNNING/PASS/FAIL/BLOCKED/NO_SIGNAL/PROMISING/DEFERRED；技术发现与已运行结果不同标签。运行目录示例（建议，不创建既有台账记录）：

    hc_cascade/<UTC-date>/<run_id>/
      README.md                # 本次假设、scope、数据与结论
      prereg.md                # 运行前冻结版本
      assets.json              # base、adapter、overlay、draft、binary、config、tokenizer hashes
      hardware.json            # SM、驱动、温度/频率、显存/主存、PCIe同测口径
      tasks.jsonl + manifest   # task/seed/world/arm，公开或私有样本仅在授权目录内
      oracle_tests.json        # negative/positive control
      phase_oracle.json        # commit/rollback testcase ids
      layer_metrics.jsonl      # 必要的统计、不落全部实际 prompt
      generation_metrics.jsonl # token count、proposal/commit、latency、success等
      paired_summary.json      # 每题独立聚类，W/L、CI、交叉表
      profiling/               # 诊断单独记录，不能混作 wall timing
      capacity.json            # 实际 allocator peak、reserve、reclaim、cache hit
      selftest.txt
      command_manifest.json    # 复跑命令、exit code、stdout 文件 hash
      verdict.md
      SHA256SUMS

推荐每个 task/arm schema 含：schema_version, engine_commit, binary_sha, base_id, quant_manifest_hash, overlay_hash, adapter_sha, adapter_mode, phase_policy, task_id, world_id, seed, client, prompt_hash, budget, max_context, effort, n_input, n_reason, n_output, n_draft, n_accepted, n_committed, ttft_ms, decode_ms, queue_ms, tool_ms, e2e_ms, passed, failure_kind, timeout, cap_hit, blank, peak_gpu_mib, restore_path, phase_digest。独立工具任务的敏感输入不在公开回执存原文，只存必要统计/经授权的合成 fixture。view/details 不能被外部文章触发扩权访问。

**最小验证命令合同（提议，执行前据仓库 AGENTS.md 固定实际命令）：** 对新 CPU 参考使用独立 unittest/pytest；Rust 现有格式、单测、自检和回归命令原样保留。每项先写明确失败条件，再实现最小改动，再以实际命令运行，通过时保存 stdout/exit status。不要虚构当前仓库有 hc_cascade_test.sh；研究脚本创建后必须写入 command manifest 及实际入口。

---

## 11. 决策树：何时继续，何时收口

    HC00 有 cap 压力？
      否 -> 技术储备（不写 CUDA）
      是 -> HC01 适配器公式与相位 oracle
                 |
             HC02 B1 eager 数值过门？
              否 -> 修一次最小接口；仍失败 -> BLOCKED
              是 -> HC03 S / R / F，4K / 32K，等墙钟 S+
                         |
                 无能力/成本信号 -> NO_SIGNAL
                 R 单独有用 -> 保留 R，Full 另立有益证据才上
                 F 真增益   -> HC04 cache/phase
                                  |
                         HC05 同目标 DFlash2
                                  |
                         HC06 主+双子 mixed
                                  |
                         HC07 按实测缺口优化
                                  |
                         盲集确认成本&质量&稳定性，独立 reviewer
                                  |
                         合同全部过 -> 等用户批准才进入部署
                         性能没过但质量有意义 -> 可选研究 profile
                         不满足 -> 关闭/回滚，不改变现有计划

HC08 与上树独立，只有 C32 原始研究合同收口、宽教师机制有正向信号后才开展。可以在 CPU 数据整理与候选设计层面的储备并行，不启动任何新训练或申请 GPU。

---

## 12. 最终给后续 Agent 的研究建议

1. **真正新且最值得先验证的是 full-stream 路由信息。** 不依赖重新计算 Attention/GDN，理论上只需少量低秩参数即可改变专家选择；R 模式实际读约14.4MiB适配器 payload，远小于完整69.4MiB。它是一个有实验价值的机制假设，不是已证明有效的低成本变体。尤其本地 F2 的 IQ3_S 专家误差需要单列，不得假定路由修正自然消除量化质量损失。
2. **第二跳是备选的质量-时间换取机制。** 短 cap 下“更多每 token 计算、减少显式推理长度”确有外部信号，但上游当前未兑现每成功任务提速；实际等墙钟、真实工具与宽预算 xhigh 是最高优先级判断。
3. **不增加缓存槽不代表不改变缓存状态。** 设计中把 phase provenance、committed path、cold/warm、checkpoint 与 draft target identity 作为同一项正确性合同，否则无法用于已有长主会话+子代理服务。
4. **C32 受启发的是更宽专家教师，不是替换现有可证明的实验。** 先进适配器的训练还需要保留 stock 和高熵位置上的拓宽教师，但教师变宽能否改善 C32 没有本地证据。保持原研究问题和 new held-out 纪律。
5. **最终不是追求 token/s。** 要用成功率、每成功任务的 wall、P95、真实上下文容量、长会话/工具可靠性做决策。已有引擎的高速度是很强的 stock 对照，额外计算必须打败它，而非打败未优化参考。

本文件已经结合 2 个 6.2 Astra Max 进行的冻结版源码、公开实验和本地最新台账审查。所有运行/训练/移植建议仍为 NOT_RUN；无 GPU 推理结果、无编译或生产上线声明。开工前由执行方更新 commit 与证据清单，保证原生产及原论文计划不受影响。

## 附录 A. 可复核引用索引

- A01：[用户原始指定 HC-CASCADE 页面](https://github.com/adamczhang/Radiance-Looper/blob/51df99a0/docs/HC-CASCADE.md#bigcodebench-on-four-r9700s)
- A02：[锁定原生实现，包含载入、FP32 buffer、expert pass 和输出注入](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/arch/qwen4exp_fp8/loop/cascade.inc.h#L191-L235)
- A03：[native GPU 依赖 kernel](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/plugin/loopk/cascade_kernels.hip#L72-L118)
- A04：[phase parent、commit 语义](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/core/sched/batch.cpp#L1156-L1185)
- A05：[发下一步前的 phase guard](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/core/sched/scheduler.cpp#L3779-L3786)
- A06：[batch 含 reasoning row 的 serial path](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2346-L2352)
- A07：[四卡实验 commit、选题、硬件与配对设置](https://github.com/adamczhang/GPU-RAID0/blob/186b6768750a0fec65b3ccbe35f41fab6cc86930/docs/bigcodebench.md)
- A08：[完整模型卡：短/宽预算、工具、实际 app 与 saturation](https://huggingface.co/0xBakeer/HC-Cascade-v4.0-Qwen4-35B-A3B/blob/445767e4/README.md)
- A09：[参考方程及训练：top24 teacher](https://huggingface.co/0xBakeer/HC-Cascade-v4.0-Qwen4-35B-A3B/blob/445767e4/cascade_v4.py)
- A10：[Radiance Looper 发布版本](https://github.com/adamczhang/Radiance-Looper/blob/51df99a07a9acf18c63a9838824e4284fb88365c/docs/RELEASES.md)
- L01：[本地 stock vs loop plan](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/plan.rs#L188-L232)
- L02：[本地 router launch](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/launch.rs#L421-L441)
- L03：[lazy plan gate](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/lazy.rs#L147-L151)
- L04：[prefix cache key/匹配](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/prefix.rs#L177-L211)
- L05：[v522 最新回执](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_p1_20261226/README.md)
- L06：[LQ-R03 等历史任务](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/docs/07_tasks.md)
- L07：[Q1 NO_SIGNAL](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_q_20261216/README.md)
- L08：[F2 量化归因](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md)
- L09：[原 C32 实验报告](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md)
- L10：[v521 判分器审计](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_taskbench_audit_20261226/README.md)

**EOF · 独立探索计划 HC00–HC08 · 当前全部 NOT_RUN。**
