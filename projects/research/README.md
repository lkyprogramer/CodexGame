# 跨项目总结、深度审计与专项技术调研（2026-12-24 — 至今）

**接手先读 [4090 总览与交接](4090-Handoff-20261228.md)**。其中包含在途维护、已完成的代码与验证、原队列阻塞、18 项路线、[第五批无 GPU 开发单](1228/CPU_Fifth.md)和 [GitHub 固定版本](1228/GitHub-Branches.md)。

存放横跨 Qwen4 与 Inkling 阶段的综合技术报告、C32 循环控制器方向独立审计与 CPU 预制套件，以及面向 RTX 4090（`sm_89`）的外部论文 / 开源引擎源码专项复核。逐阶段执行记录见 [ledger](../../ledger/)。

## 综合总结与 C32 专项

| 日期 | 文档或目录 | 内容 |
|---|---|---|
| 2027-01-02 | [11 份新探索的核查结论](2027/0102/README.md) | Qwen4 / Inkling 没有值得单独立项的；[NemoChonk-95B 接入方案 v3.0](2027/0102/NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md#0-定案v302027-01-02以本节为准) 为后续重点 |
| 2026-12-31 | [六份 Inkling 与推理引擎调研的核查结论](1231/README.md) | FastLoop、LEND、LoopSync、Faster-Inkling2、GemLite、NPIR：没有一项现在开工，采纳两处小改动 |
| 2026-12-28 | [四份新增探索与现有路线的合并顺序](1228/README.md) | 按引擎 `37de801` 与四批候选复核 Kaze、LeanSonic、Tundra、Neutrino-2。列出可以直接复用的工作、下一步对照和停止条件 |
| 2026-12-27 | [单卡 RTX 4090 推理引擎后续探索路线](1226/README.md) | 对照引擎源码和台账，按架构、Qwen4、循环模型与条件研究排列 18 项探索方向。第 7 节索引本批和上一批各 12 份方案 |
| 2026-12-26 | [Inkling 4090 引擎代码评审与修复方案](Inkling-4090-Engine-Code-Review-20261226.md) | 记录引擎 `074ab8a` 的 19 项发现。后续修复见 [P1 回执](../../ledger/tools/q4/results/q4_p1_20261226/README.md)和 [P2/P3 回执](../../ledger/tools/q4/results/q4_p23_20261226/README.md) |
| 2026-12-25 | [RTX4090-Inference-Technical-Report-20261225/](RTX4090-Inference-Technical-Report-20261225/README.md) | 单张 RTX 4090 上的 200K 上下文 MoE 推理实验总结与工程沉淀（覆盖 2026-02 至 12-25，附 516 条逐字校验的证据索引与 8 张静态矢量图） |
| 2026-12-25 | [C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md](C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md) | C32 论文方向独立深度审计、原始数据重剖析与全项目发表路线建议（注：其中引用 T58 A4 余弦数字的笔误已由技术报告 v3.0.515 更正） |
| 2026-12-25 | [c32_prep_20261225/](c32_prep_20261225/README.md) | C32 零 GPU 占用 CPU 预制套件：144 门矩阵 `float64` 奇异谱审计与 12 组负控增量生成、144 对多 token 反事实探针（`mt_probe_v1`）、DraftPort 岭回归导出器及等步长 `c22_kl` 补丁 |
| 2026-12-24 | [C32-Paper-Research-20261224/](C32-Paper-Research-20261224/README.md) | C32 跨深度循环控制器对齐论文方向初版调研、假设登记与实验草案包（122 个文件） |

## RTX 4090（`sm_89`）专题探索与外部方案审计

| 文档 | 内容 |
|---|---|
| [Astral-Lightweight-Concurrency-Verification-SM89-Implementation-Plan.md](Astral-Lightweight-Concurrency-Verification-SM89-Implementation-Plan.md) | Astral / `inkling-4090-engine` 轻量并发协议与 SM89 GPU 同步验证改造方案 |
| [DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md](DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md) | DFly2.1 × Qwen4 × Inkling：目标 K/V 与稀疏索引共享专项探索 |
| [DoSA-FlashIndexer-Hyperopt-SM89-Exploration-v2.md](DoSA-FlashIndexer-Hyperopt-SM89-Exploration-v2.md) | DoSA / DoSA++ / FlashIndexer / Qwen4 Hyperopt：精确稀疏索引与长上下文专项探索方案 v2 |
| [DraftPort-2DSD-KeepL0-Inkling-Qwen4-SM89-Exploration.md](DraftPort-2DSD-KeepL0-Inkling-Qwen4-SM89-Exploration.md) | DraftPort、2DSD 与 KeepL0：循环推理引擎三篇论文深度复核与后续探索方案 |
| [GLM54-Loop-SM89-Exploration.md](GLM54-Loop-SM89-Exploration.md) | GLM-5.4 开放权重：RTX 4090 循环推理引擎独立调研与探索方案 |
| [Inkling-Coda-Mixed-Precision-SM89-Exploration.md](Inkling-Coda-Mixed-Precision-SM89-Exploration.md) | Inkling 混合精度、循环核心与 Coda 质量归因专项探索方案 |
| [Inkling-Limit-Cycle-SM89-Exploration.md](Inkling-Limit-Cycle-SM89-Exploration.md) | Inkling 循环状态奇偶振荡、中点读出与深度一致 K/V 独立探索方案 |
| [JetBrains-Strata-Qwen4-Inkling-SM89-Exploration.md](JetBrains-Strata-Qwen4-Inkling-SM89-Exploration.md) | JetBrains-Hardware/Strata 源码专项审计与 RTX 4090 可迁移性评估 |
| [KVarN-Precision-Tail-Qwen4-SM89-Exploration.md](KVarN-Precision-Tail-Qwen4-SM89-Exploration.md) | KVarN + Precision Tail：Qwen4 / Inkling 在 RTX 4090 上的独立探索方案 |
| [Radiance-Qwen4-Inkling-SM89-Exploration.md](Radiance-Qwen4-Inkling-SM89-Exploration.md) | Radiance 源码级专项审计：Qwen4 / Inkling 在 RTX 4090 的可迁移优化 |
| [Vectorware-Inkling-H128-INT8-SM89-Exploration.md](Vectorware-Inkling-H128-INT8-SM89-Exploration.md) | VectorWare 启发下的 Inkling H128 / 动态 INT8 融合优化探索方案 |
| [Zero-Entropy-Speculative-Decoding-SM89-Exploration.md](Zero-Entropy-Speculative-Decoding-SM89-Exploration.md) | Zero Entropy Speculative Decoding：RTX 4090 / Qwen4 独立探索方案 |
