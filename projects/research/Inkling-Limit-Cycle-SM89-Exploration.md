# Inkling 循环状态奇偶振荡、中点读出与深度一致 KV：RTX 4090 独立探索方案

> 2026-12-23 | 状态：研究提案，未实施、未运行 GPU 实验 | 适用对象：Inkling A4（TML-d24-varloop-research）  
> 相关路线：T58、R4、R17、T32、T34、LPW；不修改既有判定，不插入 Qwen4 当前生产任务。  
> 审计快照：引擎 [ef90d896](https://github.com/lkyprogramer/inkling-4090-engine/commit/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)，台账 [44ddfe22 / v3.0.504](https://github.com/lkyprogramer/CodexGame/commit/44ddfe22cfee4e95f9e17901f2263b234d25c0b8)。历史实验基线另按各自合同固定，不能用当前 Qwen4 数据代替。
>
> 研究输入：Kumar Krishna Agrawal, [Breaking the Limit Cycle in Looped Transformers](https://people.eecs.berkeley.edu/~krishna/kernel/limit-cycle.html)，2026-12-03；[Manthan](https://github.com/skylight-org/manthan)；[vLLM PR #69028](https://github.com/vllm-project/vllm/pull/69028)。两路 Astra 6.2 Max 并行审查原文、公开实现与本项目历史实验，以下综合为单一执行方案。

## 0. 执行摘要：真正值得投入的是什么

这不是再提出一次泛泛的“动态 loop、共享 KV、提前退出”。本项目 12 月 4 日已经测到一个极强的反向更新现象，并据此关闭了正向外推。外部研究提供了恰好相反的可检验干预，即在已经计算 R1、R2 后，把进入 coda 的两个 core block 状态分别归一化、混合、恢复到正确的尺度，再产生预测，不增加第三次 core 执行。它有机会解释旧实验为何失败，并在 A4 上修复较浅的读出，同时不必重新训练。

| 优先级 | 独立问题 | 新增实质 | 第一步 | 继续条件 |
|---|---|---|---|---|
| P0 / LC0 | 是否能用历史数据确定局部奇偶振荡与可接受浅出口？ | 旧 T58 的负更新证据与外部现象交叉验证；单独审查 R1/R3 子策略 | CPU 盘点、固定合同、旧逐位置记录重评分 | 数据身份完整；否则标 BLOCKED，不编造分数 |
| P0 / LC1 | R2 的中点 coda 读出能否代替 R3？ | 与旧 LoopCD 正外推相反，归一化后混合；无需 R3 才能构造 | A4 影子出口、R3 完整历史不变 | 继承 T58 的 ≥96.7% 一致率、KL≤0.005；另测真实任务 |
| P1 / LC2 | shared-KV 是否不仅省容量，还能提高读出质量？ | 既有 R4 的新质量假设，独立的同深度对照 | A4 逻辑 CPU oracle，随后 R2/R3 × 独立/共享 × 读出消融 | 因果/状态事务全过，目标任务质量不劣，容量实测 |
| P1 / LC3 | R1 或 R3 的奇数遍出口是否比现有 DSpark 更值？ | 单报奇数出口、事务回滚、真实生成成本，补 T58 的乐观假设 | 原始 T58 数据（若尚在）重算，测 coda 重复成本 | ≤1% 失配，平均遍数≤1.6，成本门与任务门双通过 |
| P2 / LC4 | 混合深度 KV 是否造成长上下文证据竞争？ | 逐针注意力/证据偏差诊断，与既有 R17/R4 同控制 | 8K/32K 多值、多跳；只在通过后扩 128K | 满证据质量与实际冷 prefill/恢复墙钟改善 |
| 条件 / LC5 | 循环推进推理和奇偶读出校准能否分离？ | 难度阶梯、轨迹与因果干预；为已有 LPW 后续训练提供可信指标 | 合成图遍历，不解封 LPW07 | 中间状态的因果效应可重复，而非仅准确率或低 KL |

**首选是 LC1，先用小预算拿到可信的正反结果。** LC2 和 LC3 是有条件的独立后续，不是必须合并的一个大改造。LC4 的重点是验证注意力偏差及修复，而非追逐 1M 上下文跑分。LC5 仅在继续做循环模型机制研究或微调时启动。当前没有授权执行 GPU 或生产改动。

## 1. 为什么现在值得重新审视 T58，而不是推翻它

### 1.1 模型身份与平台

A4 与原文采用同系列的研究 checkpoint：24 个物理层，6 层 prelude、12 层重复 core、6 层 coda；R 次执行总访问层数 V(R)=12+12R，R=1/2/3/4/5 对应 24/36/48/60/72。中训练按 1:2:6:2:1 抽样 1–5 遍，后训练固定 3 遍。6 遍及以上是分布外探索。A1 为正式 Inkling-2-Mini 固定遍版本，与 A4 的训练历史、格式不同，不能把 A4 上的结果作为 A1 的预期收益。

本地 A4 @91a57fe 原生混合精度权重，部分 MXFP8 在引擎装载时转换为 Q8_0；NVFP4/BF16 等具体身份见 [模型合同](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/01_model.md#L1-L40)。当前 HF main 有 [官方模型卡](https://huggingface.co/thinkingmachines/TML-d24-varloop-research)；原文称在 BF16 权重、确定性 grouped_mm 和 H100 80GB 上实验。没有核实作者的精确 BF16 来源或全部重现脚本；不得把两者称为完全同数值、同权重序列化的实验。若做外部复现，应另记实际 tensor dtype、权重来源、hash、PyTorch/CUDA/attention/MoE 聚合实现和 batch size。

本机为 RTX 4090 24GB SM89、Xeon Silver 4216、约62.5 GiB 可见主机内存、PCIe3×16，现有 Qwen4 生产环境独立。实验只能在明确授权的离线 GPU 窗口和独立构建路径中运行，不能通过减少 Qwen4 会话池、改模型主配置等腾资源，也不能用原文 H100 的速度倍数作预算依据。

### 1.2 历史台账（以执行回执优先）

| 已有实验 | 实测/冻结判定 | 与本提案的关系 |
|---|---|---|
| T32 | A4 R1/R2/R3 plain 272.7/184.5/139.3 tok/s；A4 原生 DSpark 200.2 tok/s。浅遍与 R3 在同历史下 top1 一致率 90.2%/93.5%；A1 70.6%/76.4% | 性能基线与早退下限；不重做同样的自推测 |
| T34 | 预测约 180 tok/s，对已优化 DSpark 不足，NO_BENEFIT | 保留结论；本提案不做重复的浅遍自草稿 |
| T58 v3.0.159 | A4/A1 各40提示、9256位置，诊断有效。正外推 FAIL，早退 HOLD。旧总表 NOT_RUN 与后续具体回执矛盾时，以后者为准 | 唯一新方向是 normalized midpoint，负权重不是已测候选；旧早退子策略应单报 |
| R4 | 已审 vLLM shared KV、因果性窗口与 KV8 布局，先导限定 A4；NOT_RUN | 继承任务，不另建重复引擎或复制任务；新增质量因子 |
| R17 v3.0.156 | A1 8K/32K/130944 KL=.0280/.0621/.0636，分别超门4.6/12.4/11.2倍；p99=.41/.86/.59，失败。A4 8K/32K KL .00187/.00161，与噪声 .00187/.00146 接近，均过诊断门；A4 128K f16 未测，容量不足 | 不是“跨 pass KV 全部无效”；只说明固定 A1 的整批 R2→R3 KV+conv 移植不合格，A4 尚需任务实测 |
| LPW07 | 3 seeds，R3 深教师 W31 vs S11 +4.86pp，CI[+2.44,+8.42]；W31 vs B0 +4.56pp；R1 次要判据 W31 vs S11 +3.34pp | 说明较深教师轨迹能提高浅学生在深/浅推理中的部分能力，不证明奇偶振荡被训练修复；保留旧封存测试规则 |

证据：[T32 实验行](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L283)、[T58 原始 verdict](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t58/results/20261204T062834Z/verdict.txt)、[R17 原始 verdict](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt)、[R4 合同](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L72)、[联合优化审计](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/research/20261204/loopjoint.md)、[LPW07 执行记录](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L393-L399)。

### 1.3 T58 中最关键的数据

| 指标 | A4 | A1 |
|---|---:|---:|
| R1 top1 对 R3 | 89.24% | 70.43% |
| R2 top1 对 R3 | 92.90% | 75.91% |
| R2 KL 均值 | .0325 | .4823 |
| cos(Δ21, Δ32) 中位数 | −.456 | −.029 |
| cos<0 的位置 | 99.7% | 57.4% |
| 最小二乘 w* 中位数 | −.410 | −.060 |
| 仅 bank 部分 cos 中位 | −.253 | −.111 |
| cur 部分 cos 中位 | −.649 | +.024 |
| 旧正外推 w=.1/.2/.3/.5 的一致率 | 92.82/92.42/91.99/90.59% | 75.80/75.63/75.44/74.65% |

T58 的候选 x_hat = (1+w)x2 − wx1，w>0 为沿 R1→R2 的方向向外推进。其校准候选 w=.1 在留出集 top1=.9268、KL=.0330，未达 .967 和 .005。A4 的负 w* 指向从 x2 回拉，但只靠一个平均方向和未来真实 R3 计算出来的 w* 并不能形成可在线使用的门控。原文提供的新假设是用无需 R3 的固定中点读出。旧失败仍然有效，不需要修改旧 verdict。

与原文 R4 的平均连续更新余弦 −.453 非常接近，不过 T58 是量化引擎上 R2/R3 的 raw bank+cur、多个 decode 位置的中位数，原文是 BF16 模型对归一化双 block、1000 条多跳提示 R4 的均值。不是同统计、同轮次、同向量、同任务；不能将数值相近上升为已经识别同一 Jacobian 特征值，更不能证明严格数学意义的稳定二周期。

## 2. 外部证据的底层机制与适用边界

### 2.1 两个不同的计算分量

令 c_r 为一 token 在 r 次 core 执行后的双 block workspace 状态，Δ_r=c_r−c_(r−1)。可将状态变化假设性地分为：(1) 推进任务的成分；(2) 奇偶交替、影响 coda 读出校准的成分。在线 w 不应使用尚未计算的 Δ3。局部线性模型仅用于启发：
  
- 若原始映射 Jacobian 某方向有负特征值 λ，沿该方向会发生交替；阻尼平均的线性映射可写为 μ=(1−α)+αλ。
- α∈(0,1) 也会将正特征值推向 1，可能减慢有效任务进度。不能简单把所有状态变化都归为噪声。
- 连续更新负余弦是几何指标，不等于 Jacobian 的 λ。λ=−.45 的线性迭代本身为衰减交替，不是非零振幅的周期轨道。
- 原文以 D1=.152 和半个 D2=.087 对照；未除2的 D2≈.174。不能反推 D2<D1 或断言稳定周期收敛。实验记录 D1、D2、D2/2、cos、状态均方根、输出 KL/任务指标，保留定义。

因此本方案采用“有限轮奇偶振荡”作为可证伪工作假设。真正要得到的是浅读出能否在任务质量不下降的前提下提高效率，而不是为了做出漂亮的收敛曲线去人为抑制推理。

### 2.2 中点读出不是继续循环的 relaxation

对两个 core block k∈{1,2}，u_k^r=RMS(b_k^r)，定义：

    h_k = (1−β) u_k^(r−1) + β u_k^r
    b̃_k^r = RMS(h_k) · sqrt(mean((b_k^r)^2) + eps)

eps 与实际 RMSNorm 语义核对；若原模型 RMS 定义带 epsilon、缩放系数或其他张量，应先用单位向量/近零向量等 CPU oracle 验证；β=1 原路径直接 bypass，避免数值舍入造成伪差异。这里是 coda 的输入替换，不改变已经算出的 R2 KV/conv，不改变 prelude 或其他已完成 bank、不要求算 R3。文章中 α 是未来 core pass 输入的阻尼，β 是最终 coda 切换，不能混为一个 Feature Flag。P≥4 的 α 研究原文从 R4 才干预，保持 P1–3；不作为 R2 加速实验的一部分。

### 2.3 原文实测结果（以作者数据为外部证据，并非本机保证）

| 外部对照 | 结果 | 解释 |
|---|---|---|
| GSM8K direct greedy n=200，独立 KV，R1–5 | 85.5/84.0/89.0/83.0/88.0% | R4 较 R3 −6pp，偶数波动 |
| R3 shared KV | 91.5% | 文章的同实验条件，非本机实测 |
| R2 shared KV plain → midpoint coda | 86.5→90.5% | 36 vs 48 layer visits，R2 仍需真实运行时间 |
| R4 damping 原输出→midpoint | R3/R4 分布 KL .0449→.0089 | 输出校准收益，不等于任务准确率或端到端快五倍 |
| 长多跳到 R8 | 未阻尼57.3 vs 阻尼55.9% | 一维阻尼会损失任务推进；不建议默认多个 pass 全部平均 |
| MATH n160，奇数停止 | R1/3 1.57× vs plain R3，任务同为77.5% | H100 batch1，低 effort，不能跨硬件、采样协议、DSpark 对照 |
| GSM8K odd-stride | 1.39–1.47×，R1 出口60.8–66.9% | 对 H100 plain R3，额外 coda 已计入 |
| {1,3,5} 混合深度 | 89.5→82.5% | 即使固定 R5 尚可，混深度缓存导致偏差 |

作者的一小部分模式（GSM direct、MATH thinking、GPQA sampled）不能替代 Pi/Codex 工具调用、真实编码、中文、多轮、采样质量。官方 A4 model card 的 DeepSWE R1/2/3/4/5 为 0.7/28.3/47.4/46.9/48.2，正提示复杂软件任务远比简单算术敏感。以上为原文和模型卡数据的摘要，具体定义见 [原文 §2–5](https://people.eecs.berkeley.edu/~krishna/kernel/limit-cycle.html) 与 [官方 A4 卡](https://huggingface.co/thinkingmachines/TML-d24-varloop-research)。原文的 batch1 固定 R3 GSM 为89.5%，另一个 eager batch配置为91.5%，不得跨图拼接差值。

### 2.4 源码可复用性与许可证

- [Manthan 固定 commit 12e78f4b](https://github.com/skylight-org/manthan/commit/12e78f4bbdd1d1db77e149ea14521106a0492de6)：公开 MIT 仓库现阶段可见 FBT/v0.1 的 feedback caching 实现；两路核查未定位文章所声称的 A4 midpoint、odd-stride、JIT 完整实验 harness 与逐题原始结果。正文描述足以写独立参考实现，但不可宣称已复现作者代码或直接移植。依赖/子模块许可证另核。
- [vLLM #69028 合入 ab18334a](https://github.com/vllm-project/vllm/commit/ab18334a4f60da74db7de89fe95594e5ed0cda36)：[configs.py L143–155](https://github.com/vllm-project/vllm/blob/ab18334a4f60da74db7de89fe95594e5ed0cda36/vllm/models/inkling2/configs.py#L143-L155) 禁止 fixed-loop 权重切换深度与 shared-KV；[attention.py L262–278](https://github.com/vllm-project/vllm/blob/ab18334a4f60da74db7de89fe95594e5ed0cda36/vllm/models/inkling2/nvidia/attention.py#L262-L278) KV 共享但 conv 使用每 pass 索引。已有 PR 的烟测不是 SM89 性能/质量实测。vLLM 上游 Apache-2.0，借用概念时按独立实现，若实际复用代码应保留合法许可证、版权和 NOTICE。
- 本地 [T58 修复 9f081cb](https://github.com/lkyprogramer/inkling-4090-engine/commit/9f081cb97e6d2d02745e8f27506af03e79d79907)，[inkling.rs L1780–1922](https://github.com/lkyprogramer/inkling-4090-engine/blob/9f081cb97e6d2d02745e8f27506af03e79d79907/crates/model/src/inkling.rs#L1780-L1922)，核心 pass 管理、bank slot 列表、cur 流和 LsDiag 影子 coda；[修复提交](https://github.com/lkyprogramer/inkling-4090-engine/commit/9f081cb97e6d2d02745e8f27506af03e79d79907) 解决 host stream synchronization 在捕获图期间失败。应将历史诊断机制移到实验 worktree，而非把 eager 路径设成新生产默认。

## 3. LC0：证据恢复、状态观测与冻结合同（零 GPU 优先）

### 3.1 输入与输出清单

1. 独立 worktree，从能重现 A4 旧语义的固定 commit 或已验证新主分支建立；先确认所需 A4/A1 模型在磁盘、文件 SHA、原始 T58 manifest、二进制、运行参数是否仍可读。不要读取生产日志的私密 prompt/response；仅使用公开合成题、冻结数据集。
2. 读取 [T58 合同](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t58/t58_contract.json)、[判定器](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t58/t58_sum.py#L119-L186)。公开分支未找到旧 a4.jsonl 或其压缩副本，不能从聚合 verdict 反推每个 token 预测，不得填造历史数据。若 4090 已删原始文件，则将重评分标 BLOCKED_MISSING_TRACE。新数据只能称新实验。
3. 对旧 40 提示沿用校准偶号、留出奇号的 split。新的真实任务另生成 dev/holdout，按任务族和模板/签名聚类隔离。LPW07 封存768题不得用于挑阈值，只有真正冻结的确认实验才可开启，且优先独立新任务集。
4. 数据读取与评分实现至少测试：缺行、重复位置、错身份、多层记录维度错误、NaN、norm≈0、哈希不符、错误答案、采样超时；这些判 INVALID，不是性能 FAIL。
5. 输出 run_manifest.json、identity.json、trajectory.jsonl（仅实验合成文本 ID）、risk_coverage.csv、decision.json。输出写入独立实验目录；如后续采用才按现有 manifest/check_package/CHANGELOG 管理。不得改变旧 T58 的合同和裁决。

### 3.2 不增加 GPU 的既有数据复用

T58 评分网格已经允许 t2=∞（关闭 R2 早停，实际为 {1,3}），所以该子策略不是完全没有探索过，只是没有单报。原 jsonl 可得时：

    for gamma in preregistered_margin_grid:
        p = 1 if margin1 >= gamma else 3
        wrong = (p == 1 and pick1 != pick3)
        record(q1, mismatch_per_all_tokens, mismatch_among_exits, conditional_P95, task_id)
    choose gamma on calibration only
    evaluate exactly once on holdout

旧平均遍数门要求 3−2q1≤1.6，即 q1≥70%。≤1% 指全位置失配；另报告已退出位置的条件错率及按提示 cluster-bootstrap 区间，不可把几个连续 token 当独立统计样本。已有结果 1.03% / 1.606遍（margin），1.03% / 1.596遍（margin+状态）；均为 HOLD，不能因为接近1%而改门。若缺数据，先做 LC1，从新诊断拿统一样本，再行复算，不单独大量重跑。

### 3.3 有限轮振荡的状态观测合同（LC1 同一批取得）

写入 A4 两个 core block 各自的 raw norm、normalized L2/RMS、逐阶 cos、D1、D2 和 D2/2、两步位移方向、logits entropy/top1/margin/KL。先测 R1–R5（A1 只诊断 R1–R3，不扩成可变部署）。逐 block 统计优先，不能把 raw bank 与不同尺度 cur 拼接后当成归一化状态。保留 A1/随机替换/原始 R3 对照。若要验证持续振荡才另加 R6–R8 的分布外诊断，不能将外推深度列为推荐运行档。不要将 teacher-forced 数据当作自由生成的质量。

## 4. LC1：R2 Normalized Midpoint Coda（第一优先级）

### 4.1 具体实现锚点

历史 forward 在 prelude 后保存 s.prelude，后续 core pass 重置 cur 并以 bank 与 bank_out 读取上一轮；coda 消费实际 blocks 和 cur。T58 已经复制实时状态给 LsDiag.states，影子出口从空闲 bank 行运行，保存/恢复 conv，真 coda 覆写当行。关键是检查两个真正的 *completed core block* 与 cur/stream 的映射：原文写两枚 block，并不等于对所有现有 bank 行一律平均。用 tracing, CPU 单步 reference、张量尺寸和规范明确映射。原 T58 把 raw bank+cur 同时外推；改成分别 RMS-normalized blend 后还原尺度，保持 prelude blocks 和其它未相关行不变。coda 影子临时行不得覆盖真实消息 bank、KV、conv、scratch、下一 token 的历史；若测试发现任何写回无法完全回滚，则先建设完整 state txn，不进行质量测量。

建议拟议 flags（未存在，命名可按实现约定调整）：

- ASTRAL_INKLING_LC_DIAG=1：只观察，缺省关闭。
- ASTRAL_INKLING_LC_BETA=0.5：只在实验的 R2 coda shadow 生效，β=1 为显式 bypass。
- ASTRAL_INKLING_LC_ALPHA=1：在本阶段锁 1，不调整 core；另做 R≥4 研究时才允许改变。
- ASTRAL_INKLING_LC_COMMIT=0：默认禁止提交候选输出。
- 对模型标志、模型 fingerprint、深度、shape、draft compatibility 作 fail-closed 校验。A1 禁用提交。所有 flags 不得通过 Qwen4 环境泄漏。

历史修复 9f081cb 的 host readback 使用 eager。第一阶段仍 eager，不为诊断去追 CUDA Graph 优化；性能最终用无 profiler 且关闭 trace 的独立二进制测量，避免 host synchronization 污染。保留完整 R3 基线用同一套 kernel/数值路径，并核验原版 graph 与 eager 诊断的输出差异。

### 4.2 实验矩阵 A：同历史影子读出（必要但不充分）

| 臂 | Core 执行 | Coda/候选 | 注意事项 |
|---|---|---|---|
| A0 | 真实 R3 | R3 | 参考输出、历史完全正常 |
| A1 | 真实 R3 | R2 原样 shadow（β=1 bypass） | 复核旧 T58 R2 分数 |
| A2 | 真实 R3 | R2 raw midpoint（只把 x1/x2 线性混合） | 负 w 的简化对照，不冒充原文 |
| A3–5 | 真实 R3 | R2 normalized midpoint β=.25/.5/.75 | 原文为 .5；其它仅校准选择 |
| A6 | 真实 R3 | 归一化混合但 x1 来自错误 prompt 或错误 pass（仅安全合成样本） | 负控，验证改进来自正确状态身份 |
| A7 | 真实 R3 | 若使用 H100 原文的状态位置，额外按其可核口径诊断 | 不把 raw/归一化统计混合 |

所有候选的 logits 用真正经过全部 coda 及 model final norm/head 的版本，不能直接 unembed 中间层。A0 同一个 prefix 的 R3 logits 做 oracle（但任务正确答案是第二个独立 oracle）。对 softcap、有效词表、EOS、thinking/tool tokens 一致。平均 KL 方向明确采用 KL(P_R3||P_candidate)，以全词表 FP64 或稳定 logsumexp 在 CPU 计算，报告均值/中位/p99 与 top1，避免截断采样集合。每个独立提示做 reset。

冻结原 T58 的局部筛选门，不降低旧标准给新方法放行：
- A4 留出 top1≥.967 且 KL 均值≤.005，报告相对 R2 原样的配对提升；若只有简单 subset 过门，不算整体 GO。
- R3 基线 tokens/logits 与 β=1 的同身份路径要一致；至少旧合同 6 序列 diag-off、2 独立会话重复，扩充到 EOS、例外/取消时回滚。对支持的精度运行对应 selftest/G2。
- β 在 calibration 选，留出只测锁定 β（其他结果仅 signed 探索附录）；如果 β=.5 送到新任务才调过门，另冻结新 holdout。
- A1 用相同诊断作负控，不能因为 A1 局部改善 就绕盲测/支持门。

建议预算：复用 T21 40×(128–256 generated positions)，首轮约0.5–1 GPU·h 上限，先10提示 smoke 检查 oracle，再按合同补齐；如果每个 β 的 coda 导致耗时大于预算，拆相同 prompt 配对试验，不改变分母或旧门。

### 4.3 实验矩阵 B：真实 R2 生成

只有 A3–5 至少一项过影子门（或历史 contract 不可重现时另冻结且通过新等价门）才运行：
- B0 R3 plain；B1 A4 真实 R2 plain；B2 A4 R2 midpoint；B3 A4 R3 native DSpark（同模型、相同任务/精度），以成功任务时间为部署对照。
- 第一轮 full separate KV，无 shared KV，归因只限读出；R2 真实生成时历史 R2 K/V 正常保留，coda 输出/conv 必须来自已提交的实际 R2 midpoint 分支。不能拿 A 阶段全 R3 历史结果冒充。
- 独立 dev 64–128 项的算术、代码、结构化输出、短多值检索、中文任务、工具 JSON；严格一题一 Session；预注册 temperature/seed，greedy 与采样分开。再做独立真实 Pi 任务（含工具失败、恢复、并发切回），预算限制和重试不得在不同 arm 偷换；模型适配与工具调用必须是相同 harness。
- paired task success、实际 output tokens（包括 reasoning）、完整工具执行时间、TTFT、ITL、prefill、decode、p95 wall、失败/超时成本全部记录。短任务输出截断与未完成计失败；固定同上下文和输出预算。
- 进入下一阶段的质量门：独立新任务配对正确率下界不低于预先约定的 −1.5pp 非劣界（样本量不足仅 SIGNAL，不作 PASS），关键工具/结构化安全子集不得新增确定性损坏；逐题报告修复与破坏。性能门见 §7，另报 R3 plain 机制收益，不用该弱对照替换 DSpark。
- 若 B2 优于 B1 但仍输给 R3/DSpark，结论限定机制信号；不默认采用，也不扩大工程投入。

## 5. LC2：Shared-KV 因子消融（归入现有 R4）

### 5.1 需要严格区分的三类对象

| 状态 | 每遍独立历史 | 文章语义 | 本方案要求 |
|---|---|---|---|
| 全局 K/V | 每逻辑 pass 有 slot；同 token pass 各自写入 | 当前 chunk/step 最终 pass 的 KV 成为下一 chunk/step 的历史 | 独立 oracle，绝不错误 alias 不同物理层 |
| SWA ring | 按逻辑 slot，W=有效窗口，批内暂存 | 随实际共享模式保留合法窗口和因果关系 | 先 T=1 oracle，batch 必须验证 ring wrap、W 与在途行 |
| conv（短卷积） | 各遍时序状态独立 | 不共享，不像 R17 整块复制 | conv per-pass 的选择与回滚不能错 |
| message / bank / prelude / coda state | 同一 token 的层间、遍间数据 | 仍按原调度存在 | 不能把 core workspace 当 KV 复用；明确分离 persistent/session vs scratch |
| DSpark taps/KV/accepted anchors | 原先要求固定 R3 的48 visits | 不保证任意浅深度支持 | 第一阶段禁用草稿；扩展需单独身份与验证 |

已有 R4 固定窗口 W（含 query 本身，cut=pos−W+1），不能照搬另一实现的 chunk 可见性。设每个 core 物理层 l 的历史共享缓存 H_l，当前 pass p 的写入临时段 C_l,p。读取同 pass 当前 chunk 内因果合法行与已经提交的共享前缀；完成当前 chunk R 次后将最终 pass 的合法行原子发布。单 token 时下一位置可读上一 token 的最终 pass KV。不同 chunk sizes 可能引起语义差，不得声称 chunk-invariant。conv 始终 per pass。

对于 prefill、decode、verify，先各自写 reference 逻辑；固定 prefill chunk 大小作为实验身份单独记录。特别是 verify 的候选扩展未被接受时不可发布最终 K/V；本方案不为此先改 DSpark，先实现 plain 参考，若未来支持 spec，需严格回滚/accept subset 处理。R4 的已有 CPU oracle、KV8 数据格式检查沿用，不另起重复储存布局。

### 5.2 2×2 核心因子与锚定

固定 R2，分别运行独立/共享 KV × plain/midpoint coda 四臂；另有固定 R3 separate 与 R3 shared 两个锚。先 8K 和 32K，均以相同 A4 checkpoint/量化/seed/请求形式。同样的真实生成、任务判定和容量记录。若 R3 shared 本身改变结果，这是一个新目标分布，不能继续用旧 R3 做“同位无损”的绝对标准；对照应同时包含原目标与共享目标，并单报分布差异和任务正确率。

2×2 的计算量：
- S-mid−S-plain 为 shared 内的读出效应；
- P-mid−P-plain 为 separate 内的读出效应；
- 差分之差用于判断共享历史是否是修复 R2 的条件，报告 paired CI，不把两者效果相乘。
- R3 shared 需要独立任务质量门；不要只看 R2 相对 shared R3 的一致性更高就放过整体质量下降。

### 5.3 容量计算：不能把“KV 减半”说成总显存减半

4090 历史 Inkling 全局 KV f16 32 KiB/token（R3），共享 16 KiB/token 为文章及同几何理论的数量级。对于 KV8（本地格式以实际布局/scale/对齐为准），200K=204800 时历史粗算全局 3.239 GiB→1.619 GiB，约节省 1.62 GiB；这不包含 SWA 固定缓存、conv、snapshot、scratch、allocator padding、上下文/graph、权重和草稿。严格核对 [本地显存合同](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/01_model.md#L25-L40)。如果实现并非各逻辑 pass 全部共享（例如只共享 core 全局层），按实际物理 slot 逐项求和，不直接套表。A4 128K f16 基线曾不 fit，需要先有 KV8 同身份质量通过及真实峰值测量。

测量每种配置：实际分配字节、peak VRAM、工作区、ring 占用、host locking、平行 session 可入住/恢复次数；每个 cold/warm run 明确上下文容量与实际已用长度。R4 本来是容量候选，不承诺减少 kernel 计算，也不把节省显存等同 decode 加速。

### 5.4 强制 correctness suite

- W=1/8/16 toy oracle、原生 SWA W=1024；不同偏移、已满窗口、wrap、非满/满 chunk、跨 chunk 边界；1×T 与 T×1 用各自合法 oracle 对比。不同 chunk schedule 仅在设计声明等价时要求相同。
- prefix cache namespace 含 model_fingerprint、R、KV 策略、β/α、量化、chunk/cut 语义、tokenizer/template；不允许把新旧不同物理历史混用。读只读前缀并分支时 copy-on-write、restore/reset、截断/truncate 后再续写。
- cancellation、rollback、错误请求、同 prefix 重试、两 session A/B/A；每次归档所有实际提交 K/V/conv 的 digest 或选定行校验，状态泄漏为 INVALID。
- no-flag 完全等价于原路径；CPU reference 与 GPU same schedule 对拍，误差门按已有 TF/KV8 合同。真正逐位无损的术语仅用于相同模型/目标分布和正确数值契约；shared KV 更改了历史，本身不是对原 separate 目标的无损优化。

采用门：任务非劣、无状态错误、实测容量收益确实有用（建议至少节省500MiB或使原本不能放入的目标长度稳定运行，并记录总显存/回滚预算）才考虑下一步。否则留作已测试的 R4 研究结果，不改变 A1/Qwen4 生产。

## 6. LC3：Odd-stride Halting 与真实 4090 策略门

### 6.1 为什么只允许 R1/R3

偶数步可能是中间工作区，不是 coda 校准的最终流。R1 完整经过 prelude→core→coda→head 得到 margin（最大与第二大合法 logit 之差，以同一 softcap 和 vocabulary 口径）。若 margin≥γ，允许该候选在实验目标下提交；否则：
1. 撤销 probe 对 coda K/V/conv、scratch、RNG/stop/tool parser 等一切可见状态的写入。
2. 保持已经计算的 R1 core 结果；R2/R3 接续，最终 coda 再输出。
3. 只有 final coda 提交，避免 probe 自身影响下一步。禁止未计算 R3 时伪造 R3 私有历史；只有已合法定义并验收的 shared-KV/conv 机制才让不同深度进入自由生成。

退出是更改目标行为的近似策略，非 DSpark exact speculative acceptance。静态 γ 不可照抄作者 2.5/3.5，因为量化、softcap、词表、任务的 calibration 不同。若采样路径支持，margin 仅作决策特征，输出仍按本模型合法采样规则，记录 seed 与 tape 语义；不声称跟原 R3 相同 seed 输出或分布。

### 6.2 实际成本门，推翻论文中仅按层数计的乐观预期

T32 A4 短上下文普通 R1/2/3 单 token 时间 3.67/5.42/7.18 ms；普通 R3 139.3 tok/s、native DSpark 200.2 tok/s（4.995 ms/token）。设 q1 为 R1 提交比例，C 为拒绝后重复 coda/head+回滚净开销，F 为每 token 的额外决策固定成本，则乐观成本：

    T(q1)=3.67*q1+(7.18+C)*(1−q1)+F
    target_time(S) = 1000/S
    q1_min(S,C,F) = (7.18+C+F−target_time(S))/(7.18+C−3.67)

| 额外拒绝探测 C (F=0) | 打平200.2所需 q1 | 超过220.2（+10%）所需 q1 |
|---:|---:|---:|
| 0 ms（不现实的最乐观上界） | 62.3% | 75.2% |
| 0.2 ms | 64.3% | 76.5% |
| 0.5 ms | 67.0% | 78.3% |
| 1.0 ms | 70.6% | 80.7% |

公式是旧测量的算术推断，不是当前新策略性能。实际 C 可能大于以前 T58 估算 exit_check=.2ms，因为论文的失败 token 必须真正多运行 coda；用独立无 profiler microbench 测完整 state rollback/coda/head/决策流水，报告 F。把文章 GSM q1=60.8–66.9% 套入零成本公式仅约198–207 tok/s，即使能搬到4090也不证明值得部署。长上下文历史 100K T32 R1/R2/R3 6.06/9.02/11.96ms，DSpark97.7 tok/s；可按同式算出可能更低的 q1 门槛，但依赖 A4 当前实际容量与质量，不能把历史外推当采用门。不得因长上下文收益看似更大而跳过 LC2。

### 6.3 试验执行

1. LC0 若有原始记录，做 {1,3} restricted policy 复算；否则从 LC1 影子记录产生，不重新训练阈值。mismatch ≤1%、平均遍数 ≤1.6 和成本门均通过，才考虑真钱 GPU 生成。影子观测是乐观上界。
2. 限制共享/混深度只能在 LC2 通过后使用；固定 R3 shared 为主 oracle，另在同题记录原 R3 separate 与 DSpark。
3. 测强制全拒绝 γ=∞，必须与同 shared 模式固定 R3 逐位一致（含 prefill、greedy、采样状态、snapshot、rollback）。强制全接受 γ=−∞ 需与既定 R1 模式一致。构造连续拒绝、长接受后拒绝、首词、最后 token、EOS、取消及恢复，测试错误路径不提交半成品。不能用16 token 的单一 smoke 代替长链。
4. 阈值只在校准集锁定。自由生成独立留出上报告真实 q1、同历史 mismatch、自由生成任务成功、超时/截断、tokens per success、实际 wall。不要为获得大 q1 选特定题材或减少思考预算。
5. DSpark 的固定 48 visit taps 是真实限制：若想把动态 early exit 与 DSpark 叠加，必须重定义 tap/训练/verify 的精确目标；它不是 LC3 首轮目标。先同现有 DSpark 进行可比 A/B，性能不赢即停止。

## 7. 统一部署性能与质量门（用于所有能产生新行为的候选）

### 7.1 基线与合同

阶段性质必须明确：
- 机制筛选（T58）：教师强制 top1/KL、状态指标，无部署主张。
- 自由生成（B/LC2/LC3/LC4）：独立任务质量和端到端墙钟，允许不同输出长度但要正确记录。
- 等价错误检查：同身份/no-flag、强制回退、相同 oracle 和调度的位一致；不是用不同目标模型强制逐位一致。
- 生产候选：须在同一张 4090、相同模型版本/quant、独立的完整前后端走 Pi 请求。R3 DSpark + 当前最优 historical Inkling 路径为部署基准；R3 plain 只提供机制对照。Qwen4 是当前生产成本参照，不能拿不同 tokenizer 的 raw tok/s 代替实际任务比较。

建议候选继续门（冻结到新合同才生效，不回填过去的门）：
1. 新独立代表性任务质量差（候选−基线）的配对95% CI 下界 ≥−1.5pp；若统计效能不足，SIGNAL/HOLD，不推进采用。重点任务族不得系统性下降；所有工具编解码/事务正确性用确定性硬门。
2. 温度、system prompt、tools、reasoning effort、output limit、上下文、seed、harness 均匹配；greedy 与 sampled 分开报告。所有失败和 cap 都计入，不能只统计成功样本的速度。
3. 成功任务效率建议以 S = Σ成功 / Σ全部墙钟 衡量，达到 ≥10% 增益，配对或 cluster-bootstrap 95% CI 下界 > 0；单请求 decode mid speed 仅辅助。预先固定测试的任务族权重，对比 cold/warm 和 32K/128K，后者需 fit。不以降质、减少上下文或取消工具为提速。
4. 主任务 p95 端到端和 TTFT/ITL 不退化（建议 ≤基线1.03×，有差异应复测），内存分配峰值不超过当前可用卡容量且保留真实峰值验证所需裕量，不强制虚设4GiB。无 OOM、回滚或崩溃。有意义的额外容量应转化为能跑的真实会话，不只报理想字节。
5. 先按 T21 等协议交替至少5轮，冷/warm 同身份，记录 driver guard、GPU clocks、编译信息和所有特征开关。后续再补代表性多轮 Pi 成功任务曲线。若已测的质量或速度门未过，不能通过换基线、重调 holdout、修改阈值或只报告最快长度来升格。

建议报告字段：model_sha、quant、engine_sha、flags、context_alloc/actual_prompt、loop_schedule、cache_policy、chunk_size、session_reset_id、seed、temperature、effort、generation_token_count、reasoning_token_count、tool_steps、task_success、failure_reason、ttft_ms、prefill_ms、decode_ms、wall_ms、q1、candidate_KL、peak_vram、host_peak、accepted_spec_tokens、receipt_sha。提交到现有 ledger 的 research/external 或独立候选目录只在用户日后授权实现时进行。

## 8. LC4：长上下文深度匹配与查询引导提升

### 8.1 原文为何发现局部提升反而变差

原文在128K、3类 RULER 各25提示做长文检索，发现把部分 chunk 提升为 R3、其余保留 R1，会让深度不同的归一化 K 向量产生方向偏差，而不仅是范数不同。在多值任务的417 decode steps，L17 平均因混深度出现约+2.72 logits 的相对优势；三条深针、一条浅针时，浅针相对于四条真实针的注意力份额由19.6%降至3.6%。这些份额不是整段130K全部 KV 的绝对注意力；98→92是多值评分而非25题全部正确的计数。这个错误比简单单针的准确率更值得观察。

原文作者在 H100 的 R3 shared 全预填约38.37s、统一 R1 haystack+R3 tail 约18.78s（平均98%）；查询引导 top10 chunk 提升约24.59s（98.7%），额外花5.81s仅多0.7pp；与 odd-stride 一起用反而约94%。它说明优先保持相关证据的深度一致，不能将 JIT 当成无条件提速神器。与用户 R17 的整批 R2 KV+conv 复制不是一个方法。

### 8.2 诊断先于 JIT 重算

仅在 LC2 A4 通过后开展，先8K、32K。用冻结的人工合成多值、2/4/6-hop、变量追踪、同名实体/相近 UUID、冲突事实权威和纠正顺序、跨块引用、中文及无关键词语义匹配任务。对同一题预先知道 gold evidence 行、query、每个中间节点。无检索数据泄漏。采用 2K chunk 初始（与既有 R4 合同的实际 chunk 对齐后记清），保持输入 token 数一致、不同位置/块排列用对称随机。
 
| 对照 | Haystack 处理 | Query/tail | 目的 |
|---|---|---|---|
| K0 | 全 R3 shared | R3 | 时间与任务准确度参考 |
| K1 | 全 R1 shared | R3 | 统一浅前缀 |
| K2 | 等预算随机挑 chunk 提升 | R3 | 混深度负控制 |
| K3 | 已知 gold evidence 全部同深度提升，等预算 filler | R3 | 实验 oracle，不作为可部署方法 |
| K4 | 部分 gold 提升、另一些浅，保持位置随机 | R3 | 验证注意力深度偏置，而非只看缺证据 |
| K5 | 只在 LC4a 过门后，按 query 与合法历史 K 的真实分数选全部相关块 | R3 | 真实可部署候选，不能使用答案 |
 
为了控制更深计算本身的收益，比较相同 gold 证据位置/输入/总提升块数的 K2/K3/K4；逐 evidence 记录 pre-softmax score、相对 gold attention share、全可见域真正 attention mass、选择 recall、正确中间节点、最终多值全部正确率和单值准确率。可在 CPU 对导出的相同 Q/K 重算 score，加入错误方向/同 norm 对照。不要输出现实用户的私密 prompt/日志。

若 K1 已性能和质量满足需求，不再做 JIT 复杂实现。只有 K4 的遗漏有明确、可重复的 K 深度偏置（与 K3/K1 区分），且 128K 检索需要修复才进行 query-guided。先扩展32K→64K→128K，同身份 KV8 与实际, 非仅配置长度。200K 需要另行容量、质量、安全窗口确认；不压缩上下文或省略多跳证据假装更快。

### 8.3 Query-guided promotion 的工程边界

参考论文的 chunk max query-key dot、层5/11、前缀 R1、tail R3、256 token halo。是否适合本地 SWA/attention residual 以本地实测和 oracle 为准，不能直接照抄摘要中 chunk 算法：
- 可重用 R1 前缀是不可变基线；新 query 才能得出 promotion set，不能把某 query 修改的 prefix 全局发布到另一聊天。cache key 包含 query/promotion_set/version，使用 fork/copy-on-write 或只读 prefix+私有补丁。
- 只读 query 从合法前缀计算，不能读取未来答案；被提升块必须按指定因果窗口重算对应层/遍状态。window halo 不保证任意长依赖一致；记录重算的边界、邻块依赖、conv、短卷积、bank/coda 是否已同步。若无法重建完整语义，保留 K1 或完整 R3，禁止偷偷读取未来。
- 不自动合并 LC3 的 odd-stride。两种机制分别独立通过后才允许新预注册 2×2（固定深度 vs odd；统一 R1 vs JIT）。因文章明确组合质量下降，默认保持独立。
- 性能统计必须包含 query extraction、score、promotion replay、必要重建、cache miss、请求切换恢复成本。基线为最佳合格统一深度策略（K0或K1），不是只比最慢的 K0。建议需净改善真实成功任务/秒≥10% 或同预算显著提高完整多证据正确率（预注册≥3pp，CI lower>0），短请求不能额外回放。
- 未通过则记录真实检索偏差观察与停止条件，不增加长期缓存架构负担。

## 9. LC5：与“什么时候 loop 才是推理步骤”研究结合

用户此前提出：相对任务难度决定 latent loop 是否逐步计算。这里可做低成本独立机制证伪，不把浅读出修复和真正多步推理混为一谈。

### 9.1 任务集和数据协议

随机有向图64节点，各节点单一出边。固定图、终点、输入 token 长度/编号分布，每张图构造 1/2/4/6/8/10-hop 任务（避免环捷径，oracle 检查所有节点序列并验证终点唯一；同终点不同起点，随机重命名、反事实图、跳数改变的配对）。严格要求输出一个合法节点 token；使用实际 tokenizer 检查答案每个都是单 token，候选集合等大小，无隐含位置/编号提示，禁止显式 CoT。另建一组 withheld 相同结构但不同 seed/图形签名的样本。zero-shot 短 direct 与 thinking/tasks 分开。

LC1 的 R1/R2/R3/R4/R5 轨迹，同图同输入/样本对；R6–R8 仅分布外诊断。每轮取完整 coda 读出的节点概率、正确结果首次 top1 的遍数、熵/候选置信度变化、逐深度准确率；并在真实 workspace 和 core 内部层上独立训练最小容量 linear probe 预测每个中间 hop，跨图/重命名 holdout 评估，报告 chance、目标标签频率、位置/图的可解码性（避免探针从原输入记忆 gold 而非隐藏态进度）。仅有 probe 可读不是 causal reasoning。

### 9.2 因果干预（条件实验，不直接改推理算法）

在同图、同 token/position/深度、不同起点的 donor/recipient 配对，选择中间节点不同而后续路径已知的样本。同一 pass 的正确 block/消息状态做受控 activation patch 或投影替换（先做 CPU oracle 的合法路径）；比对匹配范数随机/错深度/错图负控制，严格区分试图改写计算中的中间结果与直接把最终答案嵌入状态。记录后续每一步 probe 读出和最终节点是否沿反事实路径改变、成功比例及干预大小；观察其它技能是否被普遍破坏。
 
对照 raw 递归、中点 coda-only、若已有机制证据才另做 α damping（R≥4，固定预先 α=.5 或 2/3；保留 R1–3 原路径）：
- 若读出稳定改善但反事实路径推进未改变，支持“校准和任务推进份额可区分”的解释，但不是严格正交分解。
- 若稳定状态改善却降低复杂跳数成功/干预传播，说明 scalar damping 抹掉了真实计算，不能默认上线。
- 若简单题置信度提高、中等题中间表示跨轮推进且因果干预成立、过难题又失败，则支持用户提出的难度分区假说。不能仅凭倒U曲线或准确率提升下“每轮必然等于一步推理”结论。

预算建议 LC5a 合成任务每难度100，逐步扩张；probe 使用独立正负控制，按图簇 CI。只在有稳定信号、用户再次启用 LoRA 训练路线时进入 LC5b。复用 LPW07 的三种子、题组隔离、相同真实 token×pass 计算量与冻结参数协议。新训练假设是分别监督中间/奇偶读出或对混合深度进行校准，固定 R3 teacher 不变，比较固定单深度学生与随机 R1/2/3 学生，保持训练预算和长度 bins 一致；保留原冻结的 Q/O LoRA 参数 1.032M 规模作为低风险起点。先用新 dev 数据，不改已确认 W31/S11 结果；既有 LPW07 768题不是阈值调参集。不做自动部署。

## 10. 实施路径、资源和停止线

所有下列任务为建议的未来研究；本文件没有改代码或执行实验。预先冻结候选合同、数据集与身份；通过后由可审阅的独立 PR/台账更新触发下一阶段，不自动运行生产。

| 阶段 | 交付物 | 建议预算上限 | 明确停止/继续 |
|---|---|---:|---|
| LC0 | 样本/模型 manifest、旧轨迹可用性、risk-coverage 脚本、CPU RMS oracle、约束 | 0 GPU | 原始数据缺失只标 BLOCKED；无可取模型不下载/不删旧权重 |
| LC1a | normalized midpoint 独立影子, T58 原门，真实状态写入负控 | 1 GPU·h | T58 门不过则停止本轮读出采用；有机制信号也不能绕过门 |
| LC1b | R2 自由生成，R3 plain/DSpark 任务对照 | 1–2 GPU·h pilot | 无质量信号或显著性能机会即 HOLD；功效不足再决定扩张 |
| LC2a | R4 T=1 / chunk oracle、事件日志、共享模式四臂 | CPU + 1–2 GPU·h pilot | 混历史/状态不等价 bug 先修；质量或容量用途不成立不扩大 |
| LC3a | 固定 R1/R3 margin 真实成本与事务测试 | LC0/LC1 复用；最多0.5 GPU·h cost probe | 未过1%、平均遍数、对 DSpark 的可达成本门则不写新部署分支 |
| LC3b/LC4 | 真实生成；同深度长上下文 8K→32K→128K；长文质量门 | 各2 GPU·h pilot，先32K | 组合实验只在单项通过且有实际需求后安排 |
| LC5 | 差分诊断/图实验与因果干预；若立项再独立训练合同 | ≤2 GPU·h 初筛，训练另议 | 无稳定因果信号不扩大；不触及 Qwen4 当前生产 |

先完成 LC0+LC1a，再依据结果选择 LC1b 或 LC2a；不能假设每条都要做。LC3、LC4 一律按前置门；LC5 是科学研究旁路。单独模型与独立构建、实验 flags OFF 为正常路径。若当前 GPU 仍执行生产，则只做 CPU 准备和文档，不停止服务、不调用新模型、不用生产真实私密记录进行微调。不在原台账删除/回填任何过去的 FAIL/NO_BENEFIT/HOLD；将新证据链接至原行。隔离产物使用固定 hash 当回滚锚，恢复原 binary/config/model、清空实验缓存及新 namespace；不修改驱动、不卸载原模型。

### 10.1 实验 PR 拆分建议（未来获批后执行）

- PR-LC0：测试数据、身份 manifest、纯 CPU oracle、T58 restricted policy 评分；不改 engine hot path。
- PR-LC1：在历史 LsDiag 上构建 normalized midpoint shadow，仅测试入口；同步/numeric 与真实路径隔离。
- PR-LC2：继承 R4 CPU 逻辑/事务接口；先 T=1/KV8，之后 chunk 和环形 SWA；共享模式只 A4 feature gate；不改 Qwen4。
- PR-LC3：只在上游 gate 通过后实现 genuine rollback 和状态提交；no-flag/force-reject parity 测试必须先于性能。
- PR-LC4：数据和 attention evidence 诊断先独立，JIT promotion 必须独立 PR，不能把效果与 scheduler/quant 差异绑一起。
- PR-LC5：纯 research eval/hook；LoRA 参数/训练与推理运行时分别提交。所有 PR 使用已有 CI 规则，真实 fix/test 通过才合入，由用户授权，不以取消检查解决错误。

### 10.2 决策记录最小模板

    experiment_id:
    base_sha / candidate_sha / model_fingerprint:
    contract_sha / dataset_sha / calibration_split_sha / holdout_sha:
    hardware / driver / quant / kv / pass_policy / flags:
    correctness:
    quality: paired delta, CI, breakdown, truncations
    perf: full wall, tokens, q1, C, F, TTFT/ITL P95, peak VRAM
    result: INVALID | BLOCKED | NO_BENEFIT | HOLD | SIGNAL | PASS
    reason: precise failed/passed preregistered gate
    next: specific independent gate or stop
    rollback: known-good ref + cache namespace identity

## 11. 结论与优先顺序

**第一项值得实际验证的是 R2 的归一化中点 coda，而非盲目增加 loop 或重开旧外推。** A4 历史数据对更新反向有直接证据；外部研究提出无需第三遍即可构造的干预。收益的第一目标是修复浅读出质量；只有真正赢过现有 DSpark 的成功任务/墙钟合同，才具备工程价值。

第二项是让 R4 的共享 KV 容量探索多出一个需要独立证伪的质量因子。第三项是廉价验证 R1/R3 gate 的风险覆盖及实际成本。第四项长上下文深度匹配，先用原有台账可用的 8K/32K 检测多证据竞争，再考虑查询驱动的提升。科学价值上，LC5 与用户“相对任务难度决定潜在逐步推理”的研究相连，可以检验读出校准与真正任务进度是否分开；但必须有因果干预，不单凭一条奇偶曲线。

总目标不变：质量优先，真正解决实际瓶颈，不将外部 H100 跑分或一次数学短题结果包装成 4090 产品收益。A1 的既有失败继续有效；A4 是特定研究 checkpoint，Qwen4 生产保持不变。

## 12. 可审计来源索引

1. [Breaking the Limit Cycle in Looped Transformers](https://people.eecs.berkeley.edu/~krishna/kernel/limit-cycle.html)（具体图2/4/5/6/7/8，原始外部实验）。
2. [Running Transformer Feedback Loops in Parallel](https://people.eecs.berkeley.edu/~krishna/kernel/fbt.html)（跨 token 反馈，与跨深度递归不混用）。
3. [TML-d24-varloop-research](https://huggingface.co/thinkingmachines/TML-d24-varloop-research)（模型、训练与官方深度评测）。
4. [Manthan @12e78f4b](https://github.com/skylight-org/manthan/commit/12e78f4bbdd1d1db77e149ea14521106a0492de6)（公开 MIT 项目，未定位本文完整 A4 harness 的限制）。
5. [vLLM PR #69028](https://github.com/vllm-project/vllm/pull/69028)、[ab18334a configs](https://github.com/vllm-project/vllm/blob/ab18334a4f60da74db7de89fe95594e5ed0cda36/vllm/models/inkling2/configs.py#L143-L155)、[attention](https://github.com/vllm-project/vllm/blob/ab18334a4f60da74db7de89fe95594e5ed0cda36/vllm/models/inkling2/nvidia/attention.py#L262-L278)。
6. [本地模型规格](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/01_model.md)，[T32](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L283)，[T58 合同和实测](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L381)，[R17 实测](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L382)，[R4](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L72)。
7. [T58 verdict](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t58/results/20261204T062834Z/verdict.txt)，[R17 verdict](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt)，[T58 scorer](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t58/t58_sum.py)。
8. [引擎 LsDiag 修复](https://github.com/lkyprogramer/inkling-4090-engine/commit/9f081cb97e6d2d02745e8f27506af03e79d79907)，[历史 forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/9f081cb97e6d2d02745e8f27506af03e79d79907/crates/model/src/inkling.rs#L1780-L1922)，[联合优化核实](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/research/20261204/loopjoint.md)。

