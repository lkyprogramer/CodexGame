# CASS × Inkling：RTX 4090 关键路径感知的跨循环自投机解码探索方案

**2027-01-01｜研究合同 v1｜主目标：Inkling-2-Mini 原生 R3｜补充方向：Qwen4-35B-A3B 投机宽度调度**

> 本文为独立可执行的后续探索方案，综合两名 Astra 6.2 Max 对 CASS 正文、消融实验、Astral 源码与 4090 实验台账的审计。所有新实验均为 NOT_RUN。既不改生产环境，也不修改已有模型、量化、驱动、实验结论或正在执行的 Z10/MQ/QXP 计划。
>
> 核心目标：保持原生完整 R3 的推理语义与任务质量，利用真正可恢复的跨 token、跨循环候选状态，以及基于真实 GPU 延迟的依赖闭包调度，验证能否超越目前最强的原生 R3 + DSpark/DFlash2。

## 1. 执行摘要：做什么、先做什么

最有研究价值的不是论文摘要的 6.48×，也不是让 Inkling 在浅层直接输出，而是把投机计算的决策单位从“固定 k 个草稿 token”扩展为“带状态和因果前置依赖的候选子树”，只执行能带来净时间收益的候选。原生目标模型继续做最终裁决。

| 工作包 | 优先级 | 内容 | 最小交付 |
|---|---|---|---|
| CASS-00 | P0 | 固定本机强基线、查重与成本合同 | 数据源、身份、既有路线退出依据 |
| CASS-01 | P0 | CPU 关键路径/终止概率质量分配器 | 穷举 oracle、bitmask 算法、闭包负控 |
| CASS-02 | P0 | 现有回放与反事实上界筛选 | 按完整 R3、真实图宽的净收益判定 |
| CASS-03 | P1 | Inkling 最小可暂停状态树 | 双分支、逐 visit 隔离的可恢复原型 |
| CASS-04 | P1 | 跨轮候选 DAG + 图宽联合定价 | 恢复复用 vs 丢弃重算的独立消融 |
| CASS-05 | P2 | 延迟 suffix retrieval 与常规草稿联动 | 只在真实存在无效查找时试验 |
| CASS-06 | P1 | Qwen4 单卡多会话候选宽度分配 | 不引入循环权重的影子决策器 |
| CASS-07 | P0（发布前） | 全链等价、真实 Agent、容量、回滚合同 | 仅过门的候选可提出 PR |

建议首先完成 CASS-00/01/02，默认仅 CPU；确认保守成本下仍有过门潜力才安排 GPU 窗口。真正独立工程是 CASS-03/04：不是重复 T34 的 R1 起草 + R2/R3 逐段补算成本模型，也不是重开已经关闭的 C32 蒸馏或 R17 降深预填。

## 2. 论文事实与可复现性

论文：[CASS: Critical-Path-Aware Scheduling for Self-Speculative Decoding in Looped Language Models](https://arxiv.org/abs/2612.46493)，Xinpei Gao，USTC，2026-12-29，v1。[完整 HTML](https://arxiv.org/html/2612.46493v1)。

### 2.1 实验实际测了什么

- 两个模型家族、五个 checkpoint：Ouro 1.4B/2.6B 及其 Thinking 版本（D=4），Huginn-3.5B（D=32）。没有 Qwen4 或 Inkling。
- RTX 4090 与 RTX A6000。主表 BF16 权重及 KV，单请求贪心（batch size 1），上下文 4096，最多生成 256 token。Main Suite 2,414 请求，Spec-Bench 560。吞吐分母为预填之后解码墙钟，包含 host 调度与 GPU 执行，不包含冷启动/TTFT。
- Main Suite 包含 GSM8K 300、MATH-500 300、HumanEval 164、MBPP 300、BBH 1,350；数字首先说明执行性能不是模型榜单。另有 AIME2024/2025 长推理（60 题、上下文 17,408、输出上限 16,384），Ouro-2.6B-Thinking 的 4090 长评测各臂为 FP8 KV。
- 33 retained nodes、额外行预算 3、每行 penalty 40μs，Ouro 图宽 1–17 整数，Huginn 桶 1/2/4/8/12/16/24/32；这些是作者超参，不是本机适用默认。
- 正文未提供作者可直接运行的代码仓。可检出的 [LyLyTM/cass-lab](https://github.com/LyLyTM/cass-lab/tree/e5c57418b95efc75aab89792a4944195fca30385) 是第三方摘要比例核算，未验证模型、CUDA 或作者实现，未见可用代码许可证。文章 CC BY 4.0 不等于任何实现亦获同样许可。后续按论文算法独立实现，保留出处；不照抄来源和许可证未明的代码。

### 2.2 真实 4090 结果

同一模型 Main Suite（tok/s）：

| 模型 | Full-depth AR | 最强同类 | CASS | 相对最强 |
|---|---:|---:|---:|---:|
| Ouro-1.4B | 75.93 | 267.52 | 300.08 | +12.2% |
| Ouro-1.4B-Thinking | 75.83 | 212.02 | 248.26 | +17.1% |
| Ouro-2.6B | 38.60 | 161.74 | 190.96 | +18.1% |
| Ouro-2.6B-Thinking | 38.47 | 136.60 | 158.02 | +15.7% |
| Huginn-3.5B | 8.31 | 45.85 | 53.87 | +17.5% |

Main Suite 与 Spec-Bench 合计十个面板，较各自最快对手增长 4.8%–18.1%；2.64–6.48× 是对完整深度逐 token AR，不是额外收益。Ouro-1.4B 的 HumanEval 甚至是 LoopSkim 384.69、CASS 374.22，不能说每一项都赢。A6000 7.15× 是 Huginn Main Suite 对该卡原生 AR，不可套入 4090。

### 2.3 更公平、最重要的消融

| 4090 held-out 160 请求 | 固定最大宽度 | CASS | 吞吐变化 | 实际 Core 行变化 |
|---|---:|---:|---:|---:|
| Ouro-1.4B | 294.86 tok/s | 297.92 | +1.04% | −39.7% |
| Huginn-3.5B | 52.22 | 54.69 | +4.73% | −40.9% |

核心启发：真实 Core 行数不是 GPU wall time。昂贵权重读取、已捕获图的 padding、batch 与内核 launch、CPU 选择开销都会改变收益。以 main-chain-only 为参照，加 3 行的净提升 4.6%/8.0%；同时与 prob-only 已经比较接近（跨 GPU +1.7%–3.5%）。Huginn 的 terminal-mass vs reachability 约 +1.30%、联合枚举 vs greedy closure 约 +1.54%。推迟 suffix 使用的查询数 127137→73238（−42.4%），吞吐 267.13→275.84（+3.26%）；不是缓存命中率本身的提升。Ouro 的 scheduler 经 upper-bound pruning 后仍耗约 176.3μs/step（约 5.20ms step 的 3.4%）。

本文选择这些受控数据作为复杂度收益的参照，并不把任何上游增益当成本机的测量。

### 2.4 质量边界

完整深度 argmax 在算法上保留贪心目标，两模型×两卡×50 请求的 FP32、禁 TF32 对照 200/200 完全相同；BF16 不同 batch width 会改变浮点归约，可能使近似并列 logits 翻转，不能推导 BF16 全序列逐位一致。

AIME 对 CASS 和 LoopSkim 任一侧发生持续重复的问题成对排除后，仅余 33/60 与 38/60；吞吐分别 −1.77% 和 +5.92%。作者的准确率增益 +5.26pp/+9.38pp 仅在 AR 和 CASS 共同完成的 19/60、32/60 子集上。**不是对全体 60 题的质量提升，更不证明实际长工具任务提质。** 原文明确未验证随机采样、多请求连续批处理。用户的 xhigh / 129K–200K / 1 主 2 子代理不能直接外推。

来源：[第 5 节实验](https://arxiv.org/html/2612.46493v1#S5)、[第 4 节方法](https://arxiv.org/html/2612.46493v1#S4)、[本文含附录 B/C/D](https://arxiv.org/html/2612.46493v1)。

## 3. 本机对比：先证明不重复历史

### 3.1 冻结身份

| 对象 | 版本 |
|---|---|
| Astral main | [0e0f3e7041368a412c7a1033a574ce223da0e9dd](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd) |
| Inkling candidate | [c5b464c9aaa270a26cef6b1a81e3057130e8ce08](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08)（源码审计参照，不能当部署版本） |
| 实验台账 | [4090-report a8bc605d8f4f169d8883047b7889ef3bf4c3b556](https://github.com/lkyprogramer/CodexGame/tree/a8bc605d8f4f169d8883047b7889ef3bf4c3b556)；v3.0.561，新增 FlashInfer 文档非新测量 |
| 硬件 | RTX4090 24 GiB SM89，Xeon Silver 4216 / 64GB RAM（约62.5GiB可用），PCIe Gen3 x16，pinned H2D ~8.1GB/s |

所有性能须在隔离环境复测当时同一模型/量化、草稿、KV 精度、上下文、采样配置、工具前缀和设备身份；以下历史数据用于筛选并非现时部署保证。

### 3.2 T32/T34：不是未探索过

[原始 T32 回执](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/07_tasks.md#L283)：

| 40 prompt 的历史测量 | A1 原版 | A4 可变循环对照 |
|---|---:|---:|
| R1 对 R3 top1 一致 | 70.6% | 90.2% |
| R2 对 R3 top1 一致 | 76.4% | 93.5% |
| R1/R3 前 18 visits 前缀对拍 | 360 条记录 0 差异（两 checkpoint 同类检查） | 同左 |
| A4 单 R1 / R2 / R3 | — | 272.7 / 184.5 / 139.3 tok/s |
| A4 + 自带 DSpark burst | — | 200.2 tok/s |

A4 起草 R1 单行 3.67ms；R2 5.42ms，R3 7.18ms。100K 单提示处 R1/R2 一致率 97.5%/99.0%，成本升至 6.06/9.02/11.96ms，A4+DSpark 97.7 tok/s。旧 T34 v1 浅遍复用成本模型约 180 tok/s（强草稿 200.2 的 0.90×），未达 1.05× 门；超出 DSpark 当时容量区间的 1.17–1.28× 外推跨 1.20× 门，证据不足。**T34 的 NO_BENEFIT 是既有线性方案的前置估算门，不是对 CASS 子树联动做过实测。**

举例：若仍以 180 tok/s、200.2 tok/s 这组旧配对为筛选，过门应达 210.21 tok/s；要求旧候选自身吞吐再提高 16.78%，或每 token 时间再减 14.37%。论文同框架智能分配在 4090 只有 +1.04%/+4.73% 的受控增益，这让默认先验偏谨慎。A1 的浅层命中更低，不能拿 A4 替代生产 A1。若 CASS 的跨位置依赖调度确实改变旧成本分解，新测试允许摆脱旧线性预测，但必须用新证据，不改旧门。

### 3.3 相关台账与去重策略

| 既有探索 | 现状 | 本计划的边界 |
|---|---|---|
| T45 固定算术的 decode/verify | PASS，贪心等价 | 直接继承，不降低为论文 FP32 特例 |
| T53 DFlash2/DSpark 强对照 | 204800 DFlash2 181.4、DSpark 138.3 tok/s、plain 84.5（历史同身份） | 复测当前最佳策略，不能只比 AR |
| T55 逐轮自适应窗口 | chance 乘积、按实际成本，已实测过；深度 EMA 无收益 | CASS CPU 新增祖先闭包/终点质量，而非再调固定 k |
| T58 / LoopCD / 早退 | A1 signal 差；A4 未过阈值 | 不用置信度代替 R3 最终裁决 |
| R17 降深 prefill | A1 KL 0.0280/0.0621/0.0636 失败 | 全部 prefill 维持原生 R3 |
| C32 whole-question | R2 0/48；C32-R2 7/48；R3 48/48 | 不重开；CASS 不训练或替代完整推理 |
| R4 / Loop KV sharing | 既有容量方向；FastLoop 附 N 有 Inkling KV 窗口短答/32K NLL 证据 | 不混用不同 visit KV，保持历史容量合同 |
| R7 树 verify | 已有父链 4-tap conv、兄弟不可见、逻辑 commit 的研究规范 | 继承其 invariant；新点是暂停跨轮、状态回收与净收益调度 |
| LP-5 suffix/lookup | Qwen4 真实范围多无收益/负，已有门 | 只在新树确有提前查询浪费时做延迟检索 |
| IR0/IR1 expert rows/layout | v548 低于 3% 整轮，关闭 | 不重新调专家布局；仅利用已测 row cost |
| Q4-C0 / KV3 / Q4-26 | 合批、统一 KV 池、停放、前缀复用已经实现 | 只探索真正的新宽度机会，不把已实现的机制当建议 |
| Z10 / MQ / QXP | v561 容量方向过部分门，真实质量/持续压力待验 | CASS 非当前计划前置，不修改模型与显存池 |

链接：[07_tasks 任务表](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/07_tasks.md)、[循环研究 R7](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/06_loop_research.md#L70)、[C32 回执](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/tools/q4/results/c32_whole_question_20261228/README.md)、[R17 判据](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt)、[T58 判据](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/tools/t58/results/20261204T062834Z/verdict.txt)、[IR0/1](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md)。

## 4. CASS 算法与 Inkling 适配

### 4.1 为什么关键路径不是普通 confidence 排序

候选树每个节点 v 表示拥有具体父链、绝对位置、token id 的假设，s(v) 为已有完整循环次数，D 为最终裁决深度。单轮每节点最多推进一遍。必选主链 S0 保证稳定进展；额外节点仅当可全部满足因果前置依赖、未暂停、未结束、没被淘汰时进入可执行集。

对于待推进 v，如果其父 p 已持有 v 下一遍所需状态，closure A(v)={v}；如果父子同深度且 p 可执行，则 A(v)=A(p)∪{v}；若祖先欠更多深度或不可执行则 v 等待。必需共同祖先只算一次，在同批次按因果前序计算并通过受控映射读新 KV/状态。选择额外目标 U 时 S=S0∪∪A(v)，实际额外行数、图宽、显存以并集计，不以目标节点数量计。

论文将单步 predicted finish f(v)=release_offset(v)+D−s(v) 的最大值作为一个候选路径的完成时间。如果沿真实树 s 非递增、release_offset 非递减，终点是该路径关键节点之一；其他同样关键的节点必在 closure 内。因此在这些假设、每节点一步推进且固定终点分布下，“覆盖该路径全部关键节点”可等价为“选择终点”。**这不是一般 DAG 或任意循环系统的永远成立定理。** Inkling 若加入额外 prelude、bank/conv 依赖导致假设失效，就必须退回通用 critical-set 检查，不允许凭公式硬剪枝。

概率计价：各路径互斥，以终点概率质量 m(v)（包含剩余未知/退出质量）计算，禁止把父节点和子节点的 reachability 简单相加。若节点进入质量 a，保留的子边权重 q_i，按 q_i/max(1,Σq_i) 分配，余量留在此处为退出质量；叶子/窗口截断点接收全部进入质量。总质量为 1。把未经观测的未来词汇分布或被永久删除分支假设成确定命中会夸大收益。

作者用如下单步近似（符号重新说明）：

**score(S) = t_ref × Σ m(v)（v∈S\S0） − [C(S)−C(S0)] − λ×新增行数。**

C(S) 取实际 Pre/共享 Core/Coda 三种角色的行数和上下文分桶所对应 CUDA Graph 时间，用联合宽度定价而不是每行相加；t_ref 为参考推进一遍所需时间（完整 token 的前后端按深度摊销）；λ 防止非常便宜的图 padding 区域引入大量低价值额外行。真实执行还要扣 scheduler、状态映射、pause/resume、回收、lookup、graph 重捕获等成本。若最优非正，保持 S0。

示例（仅演示）：参考推进 4ms，某候选束覆盖终点质量 0.40，新增成本 0.8ms、状态维护 0.2ms，则期望净收益 0.6ms；若同时跨到更宽图使新增成本变成 2.0ms，净收益为负，不执行。即便两个候选各自都不值，若共享昂贵的祖先闭包，合并后也可能为正，必须按并集比较。

### 4.2 本机原生状态不等于 Ouro/Huginn

Inkling 源码参照：
- [spec_begin_as_is](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L1390-L1416)：原图 forward → accept → conv_commit → store_ctx → draft。
- [spec_next](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L1440-L1481)：现有策略已按真实轮更新；所选 proposal 日志并不包含所有未执行分支。
- [前向循环](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L1775-L1810)：每遍从 prelude 重走，消费上一遍 bank/output 与 msg；不能将论文一次 Pre 和一次 Coda 的角色假定直接译成 Inkling。
- [R7 约束](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/06_loop_research.md#L70)：4-tap conv 读真实父链、兄弟不可见、逻辑位置提交，单链退化测试。

因此 CASS 在 Inkling 本机的 C_r 应按实际访问计划记录：每遍 prelude/controller/bank reads、core visits、coda/head 读出、attention/KV/conv、draft 初始化与回滚。在尚未确认可拆分接口时，先用组合成本表 C(s, role mask, width, L, dtype)，不要假设 Pre 只执行一次。若 readout R1/R2 要额外走 coda/head，必须全部计入，包含 guard 与 conv 保存/恢复。R3 的 native DSpark taps 需要完整 visit（T32 记录 48）；原草稿不可直接当浅层 head 使用。

### 4.3 状态机与目录

~~~text
Committed R3 prefix (owner + generation)
   |  proposal from shallow readout or current draft
   v
Retained tree (token × depth × parent identity)
   |  main chain S0; eligible extra closures
   v
Cost-aware selector + GPU role plan
   |  execute eligible rows; await completion fence
   v
Screen / pause / resume / finish predictions
   |  full-depth target decides exact accepted prefix
   v
Atomically commit kept state -> reroot -> reclaim rejected subtree
   |  optional suffix lookup only next executable main chain
   v
Continue main chain or fallback native R3
~~~

节点状态建议：Fresh、Ready、Running、ScreenedPaused、FullDepthReady、Committed、Rejected、Reclaimed。显式 transition，Paused 的已完成 depth 不回退，Running 不可回收；Rejected 不得重新入队，重新产生需新 identity。有效状态以 (boot,session_id,request_id,generation,model_hash,plan_hash,parent_chain_hash,token_id,absolute_pos,depth,visit_id) 唯一标识。缓存 slot generation 与 completion event 单独记录；不能因同 token id 而复用另一父链或另一 loop visit 状态。

## 5. CASS-00/01/02：先做低成本可行性

### CASS-00 冻结数据、成本与准入（CPU）

建议实验输出位于独立的 ledger/tools/q4/results/cass_<date>/，新文件 contract.json、identity.json、manifest.json、shapes.json、cost.csv、decision_replay.jsonl、README.md。真实私有 prompt 和 hidden/KV 原始 trace 保留在实验机，不上传第三方。以下均为未来建议路径，不代表已存在。

- [ ] 固定 A1/A4 模型 hash、R3 plan、quant、GPU/toolkit/driver fingerprint、engine commit、当前最强 draft hash/flags 和上下文合同。A1 是最终目标，A4 是外部机制正对照。
- [ ] T32/T55/T58、现有 R3/DSpark/DFlash2、T53 原回执按 prompt/任务身份配对。标明数据生成版本、原日志是否包含候选 top-k/概率、是否仅 greedy、是否有准确 GPU 时间；不合身份则不拼接。
- [ ] 同文本、同 seed、同上下文、同 R3 的基线分短对话/代码、长文档/代码、真实工具任务；选择当前同桶最强已验 draft，而非假定 DSpark 永远最好。
- [ ] 在之前的真实回放中读取 width/k、accept、kept、verify、draft、graph、token 数；只把已经观察到的反事实用于证据，新增未观察候选标注 UNKNOWN。
- [ ] 预注册通过门：对 T34 类短任务，完整 R3 + 最强 draft 的生成吞吐比至少 1.05（历史门）；长上下文按该桶既有合同，原长容量特区 1.20× 门不能自动降低；真实工具任务须通过质量、成功墙钟和容量门。

### CASS-01 数学、闭包和概率 oracle（CPU）

实现两个独立 solver：小树暴力枚举所有可执行 S，直接由路径 critical-set 定义算分；候选 bitmask 实现由 closure union、terminal mass 算分，只有满足论文 reduction 假设方可使用。建议接口：

~~~text
snapshot: nodes, preferred_chain, actual_ready_states, D, graph_buckets
closure(v, next_depth) -> valid node set | Ineligible(reason)
terminal_mass(tree, calibrated_edges, horizon) -> mass per endpoint
cost(batch, context, shape, role_mask) -> latency_ms + metadata
choose(snapshot, cost, Bmax, lambda) -> dependency_closed batch + receipt
~~~

- [ ] 单链、双分支、共享祖先、不同深度、同深度但父未合法 ready、空树、完整/停止/暂停节点的手算 fixture。
- [ ] 穷举小树、随机生成受约束树；逐批比较 terminal reduction 与直接 critical-set，容差明确（有理数 oracle 优先）。故意破坏 depth monotonicity/release monotonicity/因果条件，必须拒用 shortcut 或回到一般 oracle。
- [ ] 校验概率总和 1、退出质量保留、重合前缀不重复计数、全部质量未知时不得当作可执行收益。使用深度、当前 top1/top2 ratio、margin、历史 RSS/命中按提示隔离拟合校准，不能把 T32 的 top1 agreement 当作终点概率质量。
- [ ] bitmask AND/OR/popc 加速，集合并集付费；可执行集合计算含所有祖先而不是只把 target node count 计入 Bmax。图桶跳跃、零行、任何 invalid cost 分支均有负控。
- [ ] 条件：不选额外节点时等于 mandatory S0；平分优先更少额外行、稳定 ID tie-break；所有 score ≤0 直接 baseline。裁剪只在严格上界不超过成本下界时启用并逐策略对拍。
- [ ] 测 CPU selector 单决策 P50/P95/max 与真实步预算（作者 176.3μs/step 仅参照）；超过预期节省就停或采用廉价近似。报告 exact solver 与近似的 gap。

### CASS-02 反事实回放与经济性（CPU 为主）

现有单链日志只有真实被选分支的观察，不能直接评估另一条未执行枝。分三级：

1. **历史冻结 replay**：复现当时实际选择、accepted/kept 数、step cost；检验解析器和现有 selector 复算匹配。按真实任务/请求分组，不能随机打散同一条连续轨迹进行训练测试。
2. **保守/乐观上界**：对未观察枝的终点概率、状态恢复成本、图宽效应分别区间化。乐观假定可立即接受且无额外 state 写就更有利，但仅作为淘汰依据：连乐观都过不了门便终止。无证据不可用乐观值立项。
3. **可识别新数据（独立 GPU 窗口，条件触发）**：只在阶段 1/2 通过筛选时，从同一原生 R3 前缀采集少量候选 off-policy counterfactual：执行真实前置状态、逐枝完整 R3 验证；记录深度 topk、最终 argmax、margin、状态身份/哈希、实际读出和图成本。保持完整状态与截断合同。未被采集的分支仍标 UNKNOWN。

性能模型：对一整段生成，令 N=真实 committed tokens、C=所有逻辑调用次数、T=真实 decode wall。比较 T/N 而非只看 N/C。单轮 expected cost 包含 prelude/controller、Coda/readout、实际 bucket、草稿/检索、复制或回滚、scheduler 及恢复的额外耗时；CPU 与 GPU overlap 只按测得的实际重叠减计。

示例（非实测）：若调度优化了 10% 的整轮时间，但增加 3% scheduler/state 成本，净减 7%，吞吐约 1.075×；若只减少 40% Core rows，GPU kernel 时间因带宽/占用率只省 2%，新增成本 3%，则净减速。

- [ ] 回放臂 baseline/native R3+最强 draft、旧线性 LS/T34 成本模型（仅作对照）、main-chain-only、static max-width、prob-only、cost-only、CASS joint、oracle 上界。
- [ ] 以 Bmax=0/1/2/3 为首轮扫描，真实 width 1/2/4/8（以及本机证实支持的其他桶）。模型的真实 root/s0 尺寸、prelude/Core/Coda 计费另定；不照搬 33 节点或 40μs/row。
- [ ] 每个上下文桶的实现收益/乐观收益、百分比误差、额外行、rejected work、true committed tokens、预计 ms/token；标注估算、观测、无法识别。若保守预估基线差异受未观察分支主导，标 NEED_TRACE，不宣称 GO。
- [ ] 旧算例要填 16.8% 吞吐缺口，判定是否有新跨 token 重叠和恢复能填平，不以“论文最快”替代本机判断。
- [ ] 固定校准/留出与反事实抽样，保留同题不同输出的两种统计：全请求 wall/质量不能丢，exact-output 配对时间只作为机制分析；不把 exact-match 子集当总体。
- [ ] 如果乐观也无 ≥1.05×（或原桶更严格的合同），关闭 CASS-03/04；仅当有具体可验证收益且可观察数据支持时申请受控实验，不无限重试。

## 6. CASS-03：最小状态树实现建议

### 6.1 先继承 R7，再扩展跨轮暂停

首原型限制一个 request、原生 R3 完整 prefill、一个 root、最多双分支（如两个候选孩子及各一后继），固定 2–3 个额外节点，使用已有 native pass kernels；不立即尝试 33 树节点、不混用 Qwen4、无需新的 model weights。保留 A1/A4 开关和独立实验 worktree。新代码路径默认关，先以 eager debug 获得数值证据，然后才录 graph。

状态应按 per-visit 拆分，内容至少包括：
- 真实父链、position、token identity、completed depth/visit；
- 本遍 hidden/bank/output/message 和必须保留的下一遍输入；
- 每 attention visit 的 K/V（FP8 时原 bytes/scale + 可见长度），SWA ring slot 与覆盖保护；
- 4-tap conv 因果历史：按父链回溯至窗口，不从其他候选或重用后的 slot 读；
- 现有 controller/路由及其它有状态记录，cross-layer bank 与边界；
- 如保留 draft 状态，draft cache/position/taps 与目标分支 identity 一致，不能把目标与草稿 KV 混用；
- transactional completion event、page/slot generation、引用计数、状态所有权及 mismatch/stop/cancel 状态。

关键原则：不得通过重用 R2 KV 冒充 R3，不能因共享权重而共享不同 visit 的可写状态；兄弟节点不能看到对方；只有目标 R3 的最终决策可推进 committed root。整棵 tree 在提交前均为 speculative ownership。Root promotion 后仅与被确认父链一致的状态存续，其余在 GPU fence 后回收。被暂缓的合法分支保留完整、版本正确的候选状态；过期、不可恢复、超池预算时直接丢弃并回到安全原生路径。

### 6.2 事务与数值合同

- [ ] 先用 CPU mock 状态验证分叉、相同 token 不同父链、跨 visit、1/2/3 depth、兄弟不可见、祖先准备顺序。构造缺祖先状态、假深度、错误 absolute position 负控。
- [ ] 实现最小 slot allocator/lease：每次分配持有 generation；只有先前 GPU event 完成且引用清零才能回收。禁止用 slot 地址当 identity；pause 不等于可回收。
- [ ] 双分支分别在 R1/R2 暂停，恢复后与相同 token 前缀 native 完整 R3 的逐 visit hidden/bank/KV/conv/最终 logits 比较；完整 R3 逐 token 贪心相同。
- [ ] 中间 coda/head 探针不得污染真实 coda KV/conv（T32 ls-diag 已有保存恢复范例）；加故意省略恢复、错父链、兄弟 conv 污染负控。
- [ ] Stop/EOS/max_tokens/取消/首次 reject、多 token accept、根替换/重根、多分支同时 ready、memory pressure、reclaimed slot 重用；验证只 commit 真正被 kept 的 R3 rows。
- [ ] 先比较 eager native baseline，再测 graph width1..8。T45 原有逐位门、state digest、同 prompt token SHA 不放宽。
- [ ] 证明 speculative tree 深度/节点为 1 时退化成现有无草稿/单链 verify，开关关时完全回到旧行为；任一失败立即关闭本候选。

## 7. CASS-04/05：独立消融和成本控制

### 7.1 GPU 窗口矩阵

若 CASS-02/03 都过门，独立 GPU 窗口优先 60–90 分钟小样本；预算/批准属于此后执行，不在本次文档中自动启动。先固定 8K/32K，随后有收益的形状加 128K/接近现有实际容量上限，不能冒充此前全模型 200K 必然支持每种草稿。每个 arm 记录实际命中 kernel/graph、full prompt lengths 与完整模型身份。

| 臂 | 内容 | 所回答问题 |
|---|---|---|
| A | 当前最强 R3+draft | 真正基线 |
| B | 新执行器 main chain only（无 extra） | 新状态树本身 overhead |
| C | 同执行器 static extra/max width | 无智能分配的成本 |
| D | 概率/admission only | 只排序、不考虑真实 GPU 宽度 |
| E | cost-only | 只选便宜节点的差异 |
| F | joint closure/terminal mass，不 pause | 调度算法贡献 |
| G | F + pause/resume/retained state | 跨轮管理贡献 |
| H | G + deferred suffix（条件） | 减少无效 lookup 的边际贡献 |

每臂包括短 prompt、长文档、代码生成、真实工具利用；试 0/1/2/3 extra rows、真实 width/bucket 1/2/4/8、pause 节点占用预算；报告 failure、rollback 和 retained/memory peak，量化 early readout 额外调用、graph width 跳跃、L2/HA/HBM 计时。不允许强行规定某个 upstream graph width 在 4090 大 MoE 高效。

- [ ] profile 实际 serial per-depth/role 与混合深度 batch 时间；持相同 model/shape，重复 warmup 与 ABBA/BAAB，保留 timing 分布，测额外 Coda/head probe 与非同步 device readback。
- [ ] 记录每次 unique GPU launch/round ID、执行深度行、可见位置、graph padded width、CPU selector P95、memory allocations、状态 copy/restore/fence、proposal retrieval 及 commit。
- [ ] 使用已合法 branch label 做 exact-output 单决策干预：把 G 选择换成 S0 一次后恢复原策略，比较相同后续 token 的累计 decode cost；完整全任务对照另报，不能只统计匹配输出。
- [ ] 进展等于 N/C；吞吐 N/T；Core Work =实际执行核心行/(D×N)，Graph Work=padding 后核心行/(D×N)。另报重算、保留状态被复用比例、paused 被丢弃比例，不混同 accepted 与 output。
- [ ] 过门以真实 R3+draft 比值≥1.05×（各现有桶严门优先）且质量、容量和尾延迟通过。若只有工作量降而墙钟不降，NO_BENEFIT；若没有出色 retained use，默认不保存分支。

### 7.2 延迟 suffix：单独小实验，禁止重新开整套 LP-5

作者 CASS 的 defer 是在浅层提案时只记 pending lookup，在完整确认、提交多 token、re-root 后只给下一条可运行主链检索，把同一 anchor 的请求合并。它减少的不是已提交路径的 lookup，而是本来对落选分支提前查询的动作。用户引擎旧 suffix/lookup 已有真实 replay 不值的结论。

- [ ] 先确认新树实际出现 pending 未兑现、root 连续 promote、重复 lookup（命中率、SSD/内存触达、耗时）。当前没有树或提前查找数为零时，关闭本项。
- [ ] 只用同请求内已经确认的 token 前缀作为 lookup key；不会因跨用户/会话历史引入隐私泄露或 cache 污染。跨请求历史必须另经数据授权和真实评估，不作为本实验假设。
- [ ] Immediate vs deferred 同查询预算与同 provider、同强 draft，16/32/64 actual samples 或任务集合规模严格对齐；对比最终接受、查找取消、生成长度、完整 wall/成功率。未测跨会话 reuse 不承诺收益。
- [ ] 首 reject 后清理不再合法的 pending，重复/取消/旧 generation 触发全部无效；只有完整 R3 确认 anchor 可以提交。
- [ ] 没有真实 wall 改善则关闭，不因查询数下降或高速重复文本而标优胜。

## 8. 显存和状态成本：24GB 单卡专项

不要把上游小模型 retained 33 nodes 的容量直接搬来。Inkling 是共享权重的混合架构，R3 的 visit 数、SWA ring、全局 KV、controller、conv、bank 与现有 draft workspace 都要计入。48 visits 是历史 A1/A4 R3 记录；实际 slot 状态以当前 model plan 与 build 为准。

对 B 个活跃/暂停节点，额外显存上界按下式盘点：
- Σ 节点 × 每未提交 position 已算出的各 visit 的 KV K/V bytes、scale 和元数据；
- Σ 节点 × 该 depth 完成边界的 hidden/bank/msg/必要 readout bytes；
- conv/history：优先父链共享只读 token rows + 独立 dirty delta；若不能证明安全则按每枝完整快照计入，避免少报；
- graph bucket 输入表、partial/scratch、reorder、Coda/logit workspace、free-list、allocator 对齐；
- shared canonical prefix 只读共享，不重复复制 200K 完整历史；真实容量以当前 span/page allocator 实测为准；
- 异步复制、未完成 event、迟延回收、异常时可能同时保留两代 root 的高水位。

只作成本示例：若有效每额外节点完整 R3 的独立 dirty row/state 1 MiB，3 节点约 3 MiB；若不得不复制 50 MiB 的 per-branch conv/recurrent bank，3 枝可多 150MiB。两种是假设不是 Inkling 实测。先要求分阶段实际 bytes receipt，再固定 node cap。不能将每一 branch 完整 129K/200K KV 复制至 VRAM，也不能把暂停状态随意丢到 PCIe 主机后假装免费；8.1GB/s H2D 下搬 100MiB 单向约 13ms（理论），可能超过一整轮收益。

- 初始实验预算：额外 persistent GPU 工作区先要求不超过 32MiB，必要扩大须重新核算当前 baseline idle/合同；不为上限牺牲 KV 或模型质量。
- 恢复成本包含等待 fence、重新 mapping、copy/GPU graph 重绑等；如果保留分支造成 main chain 失去容量的机会成本，立即降级到零额外行。
- A1/Inkling 容量指标继承自己的 T53/新 baseline；不能将 Qwen4 Z10 的余量照搬。若 CASS-06 Qwen4 借鉴，v561 QXP 双路 342064 tokens、池4310MiB、minimum idle 531MiB 相对 448MiB floor 只有 83MiB slack；不改变池、低位 V 或 Z10 精度，真实压力测试待验。

- [ ] 产生逐 visit/type/shape/node count 内存账单，与实际峰值对照（包含 allocator rounding、pending async 和关旗标后的释放）。
- [ ] paused retention 设高水位/低水位与年龄上限，预算内读取；超预算只清 speculative 非必需节点，永远不回收 canonical state 或 GPU running 节点。
- [ ] 正常/全部拒绝/取消/异常/反复 root promotion 多代测试，证明无泄漏；容量、显存 floor、swap 和上下文不劣于当前实际合同。
- [ ] 若当前强基线无法容纳候选，不降精度或缩上下文绕过门，判 NO_FIT。

## 9. CASS-06：Qwen4 的独立、低风险借鉴

Qwen4 当前主线不是 CASS 论文所述原生多循环网络，不能把 Ouro D4/Huginn D32 的终点 reduction 直接套用。真正能借鉴的是 **现有 draft/verify 宽度和跨 session 的 marginal value per GPU millisecond**。

本机历史 C0：8 行内跨会话合批成本约平缓，4×2 行 8.52ms 对单会话8行 8.10ms；9 行起约23ms。[C0 回执](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/tools/q4/results/q4_c0_20261222/README.md)。这些是 12 月22日旧配置，只用于提出图宽 cliff 假设，当前 Z10/内核/草稿组合需重测。台账已有 1 主2子真实合批与驻留，不再设计全新 scheduler。该工作独立于 Inkling 的树执行器，CPU shadow 可早做，但不能取代当前计划。

最简单思路：对每个 ready session 的 anchor 保有 mandatory 单行或已有基线 verify，根据已观测草稿概率/历史接受、真实宽度与队列候选，选择额外草稿行。代价从同一 launch 的 joint graph cost 读取；主会话 tail latency 与后台最大等待为硬约束，不能只把全部宽度给最高 throughput 的请求。随机采样仍使用原有 per-request/position RNG 与 acceptance-residual 合同；不以“相同 seed 一定产生同样序列”的错误假设约束分布等价；greedy 则继续原有逐 token 一致 gate。

- [ ] 参考 [q4_round_coverage](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/bench/serving/q4_round_coverage.md) 增补唯一 batch_id 与实际 session/member/kept 记录；目前 member rounds 不能还原 unique GPU batch。
- [ ] 使用 1 主+2 子真实任务的完整请求、相同 model/draft/temperature/xhigh，重放 queue/verify 竞争与当前 fallback；独立评估实际 width 到 8 的 cost，禁止假定 9 行永远 23ms。
- [ ] CPU 比较当前、固定每 session k、只按概率、只按 cost、joint cost+任务 latency 的政策；不把不能观测的 counterfactual 接受率当 oracle 事实。
- [ ] 若同任务 full time / 首字/最长 pause 有真实好处且过质量与容量门，才做轻量独立 shadow/实验 flag；否则停止。单 GPU 真实并发不是简单将每个 session tok/s 相加。
- [ ] 保持当前 scheduler 的饥饿保护、队列年龄上限、主从公平、prefix 复用、swap 和 COW 生命周期；不动生产。

## 10. 统一验收：质量优先于速度

| 门控 | 合同 |
|---|---|
| 身份 | 同一模型、量化、tokenizer、R3、draft、上下文、采样、engine/toolchain、flags；若不同只分组报告 |
| A类精确 | greedy token SHA、teacher-forced logits、每 visit 状态/commit 后下一 token 通过 T45/G2、T20 和对应原合同 |
| 隐式计算 | 任何被 commit 的 token 必须有完整 native R3；不改变 prefill、思考预算、R3 语义 |
| Heterogeneous depth | 不同父链/visit 的 conv/KV/bank 不能互读；resume 后与从头重算相同；未知状态一律 fallback |
| Sampling | 论文仅 greedy；单独验证本机原合同，per-request RNG 位置/accepted prefix/target distribution；不默默改为 greedy |
| 性能 | 相对同桶最强 native R3+draft 实测 ≥1.05×（按既有更严格门优先），配对 CI 方向可靠；CPU overhead 与 workspace 全计费 |
| 真实 Agent | 不减少上下文或输出繁度；任务成功不退，seconds/success 和 P95/P99 不能恶化；工具执行实际成功 |
| 资源 | 现有 context、eligible sessions、idle floor、显存峰值与 2h pressure 合同，无新增未授权 swap/OOM |
| Merged | 主会话+双子代理按真实 request/thread ID 统计，尾延迟、公平、被拒绝/取消/跨 deadline 请求全部报告 |

统计规则：以同题同 prompt 的配对 ABBA/BAAB 或随机轮换顺序，锁定硬件身份，至少三组独立重复，按任务/request cluster bootstrap，而非把每个 token 当独立样本；原始数据和失败不得删除。所有任务墙钟相加 / verified successful tasks = seconds_per_success；0 成功时无穷。报告 prefill、queue、停放恢复、decode、工具执行、重试、总墙钟。AIME 的循环输出与截断在完整任务集合算失败/单列诊断，不能先过滤难例再报“质量提升”。任何版本如错误提交、跨会话状态污染、状态缺失、无法复制 native R3、非法采样、降低模型质量换性能，立即 FAIL。

特别需要负控的事务：接受了草稿但因终止 token 或 budget trimming 最终只提交较少 rows；兄弟枝持相同 token 不同父链；旧 generation 被重新分配；暂停后 GPU event 尚未完成；取消导致尚未提交 row 被读；R2 coda readout 污染 R3 cache；多 session 同 slot；永久 reject 后 stale pending suffix。每个负控应能被测试实际抓到，而不是只记录错误信息。

## 11. 落地、执行顺序和停止条件

建议未来由后续 Agent 在独立 worktree 逐个包实现；本文不修改现有文件。建议新研究路径：

| 组件 | 建议目标路径（待 checkout 确定） |
|---|---|
| 离线 selector/fixture | bench/serving/cass_replay.py、test_cass_replay.py 或者独立 ledger/tools/q4/cass/ |
| 原生执行器 | crates/model/src/inkling.rs 现有 spec_begin/spec_next，必要新增独立 inkling_cass 模块 |
| 事务测试 | crates/model/src/ 下原 state txn/selftest 加专用 fixture，原 R7 原则纳入 |
| GPU role profiling | bench/serving/cass_cost_* 与既有 q4/Inkling receipts |
| Qwen4影子 | crates/api/src/qwen4engine/turns.rs 与 telemetry，默认不影响实际调度 |
| 实验开关 | ASTRAL_INK_CASS=0/1、ASTRAL_INK_CASS_MAX_EXTRA、ASTRAL_INK_CASS_RETAIN_LIMIT、ASTRAL_Q4_CASS_SHADOW 等均为提案，不是现存变量 |

1. CASS-00/01（CPU，约 0.5–1 人日估算）冻结合同、闭包 oracle、概率分配、负控。
2. CASS-02（CPU，约 0.5–1 人日估算）复算现有回执；无反事实分支则明确 NEED_TRACE；如果理论上不可能过门就 NO_GO。
3. 有成本依据时申请第一小 GPU 窗口采样真实候选；不能暂停正在运行的 Z10 或生产。通过后 CASS-03 树原型及 correctness，可能需要 2–5 人日，是最高工程风险。
4. CASS-04 只对最有潜力的形状先做小矩阵（候选状态通过后首窗约60–90min预算提案）；未过吞吐/质量/显存门就结案，不因已投入开发而继续。
5. CASS-05 条件执行，CASS-06 独立 CPU 影子监测可并列技术储备，但都不阻塞当前计划。
6. CASS-07：通过完整 G2、现实任务质量、真实一主两子和 2h 压力后，单独 PR + review + CI。用户未要求实施、合并或发布，故本次不启动任何操作。

- [ ] 每个阶段只引入一项候选，记录 flags off baseline、实际命中路径、失败样例和退出门。
- [ ] 定义 BEFORE/AFTER 环境：旧二进制与原配置/权重/原 normal graph 保留；新 cache/plan identity 独立，不跨版本复用。
- [ ] 任何故障停掉候选实验，不修改生产配置、驱动或模型。不把关安全检查/回归门作为修复。
- [ ] 关 CASS 旗标恢复 native R3+当前最强草稿，验证原状态、逐 token 和任务结果；退场前确保 GPU 异步事件完成、私有节点全部回收。
- [ ] 每个工作包提交自己的 contract/proofs/receipts/manifest/hash/README，已存在台账保持，只追加新结果且先经审核；失败如实登记 NO_GO/NO_BENEFIT/NO_FIT/FAIL/BLOCKED。
- [ ] 通过门后才提出合入建议；默认保持原生生产。决定“是否发布”属于用户后续授权。

## 12. 研究价值与最终优先级

最重要的科学区分是 **latent computation quality** 与 **execution scheduling**。CASS 的浅层分布只用于预测下一步计算是否值得投入，不承诺 latent reasoning 本身变强。保留完整 R3 让其能与很多已经失败的“少跑一遍即回答”路线分开。与 FastLoop、LoopAhead、LoopFill 等先前工作相比，CASS 的独到之处是将跨轮候选生命管理和硬件成本定价结合、在依赖闭包成立时用终点质量简化目标；暂停状态及深度 speculative 本身已有前人。

对本机而言最具潜力的研究问题是：**以每 visit 的卷积与 bank/跨 loop 状态语义为约束，在 SM89 真实 graph width cliffs 和严格显存限制下，跨位置的候选状态续算是否能优于成本已高度优化的 DSpark/DFlash2，并在真实编程 Agent 中节省成功任务墙钟？** 这个问题若通过严格对照可能成为工程研究成果，但尚未证明新颖性或可发表。若 CPU 反事实证据不支持，最有价值的产出是精确的负结论、可复用的闭包/事务验证器和成本回放工具。

**优先级：CASS-00/01/02 > CASS-03/04（有门才做） > CASS-06 独立影子 > CASS-05 条件消融。** 不需要部署新模型，不改变用户当前 Qwen4 Z10 的任务，不为重现论文牺牲 context、xhigh 或任务质量。

### 关键来源索引

- [论文元数据及 v1](https://arxiv.org/abs/2612.46493)
- [方法：候选管理、因果闭包、终点概率及成本](https://arxiv.org/html/2612.46493v1#S4)
- [实验与消融](https://arxiv.org/html/2612.46493v1#S5)
- [完整原文（含 Appendix A–D）](https://arxiv.org/html/2612.46493v1)
- [第三方 cass-lab 摘要核算（非官方代码）](https://github.com/LyLyTM/cass-lab/tree/e5c57418b95efc75aab89792a4944195fca30385)
- [当前 engine main](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd)
- [Inkling 分支候选源码](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs)
- [T32/T34 历史成本与判定](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/07_tasks.md#L283)
- [T45 精确性门记录](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/07_tasks.md#L294)
- [T53 复测](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/07_tasks.md#L326)
- [T55 adaptive draft 宽度](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/07_tasks.md#L352)
- [R7 循环树状态要求](https://github.com/lkyprogramer/CodexGame/blob/a8bc605d8f4f169d8883047b7889ef3bf4c3b556/ledger/docs/06_loop_research.md#L70)
- [最新台账](https://github.com/lkyprogramer/CodexGame/tree/a8bc605d8f4f169d8883047b7889ef3bf4c3b556)

**研究状态：方案完成，新实验 NOT_RUN，不修改生产。**

