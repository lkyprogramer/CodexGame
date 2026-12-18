# 06 · 循环研究

v3.0.7 按用户提交的研究评审（仓库 `docs/Inkling-4090-Lab-v3-Research-Review-2026-11-26.md`，下称“评审”）核实后重写：R1–R7 补全实验设计，新增 R8–R10。v3.0.14 按方案 10（仓库 `docs/10_molt_loomformer_inkling4090_plan.md`，S32；MoLT S33、LoomFormer S34）新增 R11–R13，迁移边界见 §6。任务依赖以 [07](07_tasks.md) 为准。

前提：G2（T19 复核后）通过，T15（探针）完成；R1 另需 T18。所有实验在 Astral fork 上进行，数据按 [05](05_validation.md) §7 的格式写入 `$LAB/runs/<任务>/<UTC 时间戳>/`。分析在 4090 主机的 CPU 上做，不在本地开发机上做。

## 1. 语义约定（所有实验共用）

### 1.1 坐标

探针和结论统一使用 `(token_position, physical_layer, pass, logical_visit, stage)`。固定三遍时：prelude 物理层 0–5，core 6–17 跑 3 遍，coda 18–23，共 6 + 12 × 3 + 6 = 48 个 visit（HF `core_start: 6, core_end: 18`，开区间；S21）。物理层表示共享的参数，pass 表示遍次，visit 表示执行顺序，三者不能互相替代。

slot 编号与 visit 不同（fork 代码，v3.0.14 核实）：

| 阶段 | 物理层 | pass | visit | slot |
|---|---|---|---|---|
| prelude | 0–5 | — | 0–5 | 0–5 |
| core 第 1 遍 | 6–17 | 0 | 6–17 | 6–17 |
| core 第 2 遍 | 6–17 | 1 | 18–29 | 24–35 |
| core 第 3 遍 | 6–17 | 2 | 30–41 | 36–47 |
| coda | 18–23 | — | 42–47 | 18–23 |

每遍 core 都从 prelude 的输出和本遍的块状态开始；第二遍起才通过 controller 读取上一遍的消息，不是把上一遍末尾的一个 residual 原样往下跑。每个 pass 的 KV 和 conv 历史分别存放（HF 实现对每个 pass 深拷贝一份 cache 层，S21 已核实）。

### 1.2 状态表

| 对象 | 参数跨遍共享 | 状态跨遍共享 | 实验时必须记录 |
|---|---|---|---|
| core 投影与专家权重 | 是（同一物理层） | 不适用 | 物理张量身份、量化格式 |
| core 注意力 KV | 不适用 | 默认按 pass 独立 | 读哪一遍的历史、当前 token 写进哪一遍 |
| K / V / 注意力输出 / FFN 输出的短卷积 | 是 | 按 visit 独立 | ring 指针、有效长度、回滚版本 |
| 注意力残差（块 mix） | 按定义使用 | 当前块与跨遍消息分别管理 | 块编号、归一化前后 |
| controller | 是 | 输入来自不同 pass | 输入、消息、gain、forget |
| DSpark 特征 | — | 按 feature stash 位置读取，不按物理层取 | slot 约定（`[5,23,41,48]` 要对照代码中的实际 stash 位置解释） |
| CUDA graph | 固定执行结构 | 依赖稳定的地址和形状 | 遍数、capacity、verify 长度 |

controller 的 gain 和 forget 都是 **tanh**（HF 实现，S21 已核实），不是概率：keep = 1 − forget 可以大于 1，gain 可以为负。不能把它们解释成“保留百分比”。

### 1.3 四类变化

| 类别 | 例子 | 评价方式 |
|---|---|---|
| 表示 / 状态的等价变换 | 无损打包、同值重排 | 逐位往返与状态不变量 |
| 同一数学的实现变化 | 融合、不同 reduction、不同 MMA | 数值误差（[05](05_validation.md) §6）与回归 |
| 推理策略变化 | 跨遍共享 KV、LoopCD、早停 | 新策略的质量 / 成本权衡 |
| 模型变化 | 换 checkpoint、微调 controller | 新模型对照，不算原模型的无损加速 |

同一专家在多遍被选中只说明参数被重用；输入变了，专家输出仍要重算。KV 历史相似也不等于可以直接别名共享。

### 1.4 三种读出

| 名称 | 定义 | 用途 |
|---|---|---|
| raw lens | 中间表示直接过 output norm + head | 便宜，快速定位变化 |
| coda lens | 对指定深度的完整块状态跑 coda（6 层、块 mix、norm、head、softcap），注明 coda 的历史从哪来 | 中间表示的可读出性 |
| native-r | 整个 prefill / decode 都执行 r 遍 | 真实的 r 遍模型 |

对一个 token 复用最终深度的 coda 缓存，与整个前缀都按浅深度重算，是两个不同的实验。coda lens 有真实成本（6 层 + 大词表 head），估算早停收益时必须计入。

## 2. 研究项

| ID | 问题 | 方法要点 | 指标 | 模型 |
|---|---|---|---|---|
| R1 | 额外的循环解决什么问题 | 主实验是 A4 在 1–5 遍（训练分布内：varloop 在中训练后段按 1:2:6:2:1 抽样 1–5 遍，之后以 3 遍做 post-training，S02 已核实）；A1 只测 3 遍和少量 1、2 遍作截断敏感性对照；6、10 遍单列为外推。每个深度从同一前缀**重建**自己的历史，不跨深度复用缓存。任务加三类小集：可生成的 N-hop 查找（按 hop 数和干扰分桶）、有确定答案的代码 / 数学题、多位置长依赖查找 | NLL / PPL、任务正确率、生成长度、截断率、整题用时、正确任务 / 秒。与三遍的 KL 变大不等于变差 | A4，A1 对照 |
| R2 | 每一遍在做什么 | 先落实 §1.4 的三种读出；看正确 token 的 log-prob 是否随遍次改善、哪些位置最后一遍才修正、块消息权重与异常激活是否提前预示修正；专门找“相邻遍余弦高但答案变了”的反例 | 每遍的正确 token log-prob、修正位置分布、反例 | A1、A4 |
| R3 | 跨遍的专家选择 | 记录 top-8 集合与选择分数、第 8 / 9 名的 margin、同一专家输入的变化、专家耗时与权重读取估计、同一物理专家的访问距离。A1 全驻显存，研究对象是 DRAM / L2 局部性和小批分组，不是 CPU offload。复用专家**输出**属于新的近似策略，要单独评估 | Jaccard、路由翻转率与 margin 的关系、访问距离 | A1 |
| R4 | 跨遍共享 KV（v3.0.46：臂 C 对应 CDB 的 first-then-shared，Ouro 78.09 → 72.40%；加消融“只复用 K，V 按遍算”；未训练的共享先验低，见 [核实](../research/20261201/review.md)；v3.0.48：MELT 的未训练共享在 32K 长生成上全 0，验收必须含长生成；ResidualQuant 是有损备选，DEFERRED，见 §8.2） | 三臂，在 8K 内做，不等 T17：**A** per-pass（基线）；**B** last-history，仿 PR51161：核心全局层的历史只由末遍写入，前面的 pass 只读末遍的历史、自己算出的当前 token K/V 不持久化，conv 按 pass 独立（S25 已核实；这是借鉴 PR 的新实验臂，不称为原样复现）；**C** first-pass，仿 prototux：后续 pass 的**全局层**直接读首遍存下的 K/V，自己不存，并跳过这些层的 K/V 投影和 K/V conv；SWA 层和 conv 状态仍按 pass 独立（S15 已核实）。prototux 仓库 README 报告 C 在 3000 token 贪心生成中出现复读，这不能直接否定 B；PR 的短样本一致也不能证明 B 普遍无损。每臂写明 `scope、history_source_pass、current_token_source、write_pass、conv_policy、prefill_chunk_policy`，v3.0.40 加 `window_W`（含 query 自身，cut = pos − W + 1，W ≥ 最大在途行数；B 臂必须按固定窗口定义：PR 51161 的 B 在同一 chunk 内读自己的 K、chunk 外读末遍 K，推断目标分布随 chunk 划分变化，待最小复现）与 verify 行归属 | 与 A 的 KL（[05](05_validation.md) §6 口径）、2K token 长生成的 n-gram 复读率、显存节省 | A1、A4 |
| R5 | controller 的因果作用 | 分开六种：原始；只去 gain 项；只去 forget 项；gain = forget = 0（恒等合并）；替换消息内容但保留 reader / gate；恢复某个 block 或 pass 的正确消息。先做单点干预（一个 token、一个 block、一个 pass），再考虑整遍消融；大范围置零会让表示离开训练分布，只能说明依赖性 | 正确答案概率、局部 winner-gap、后续路由、任务结果（不只看 PPL） | A1 |
| R6 | 早停是否值得做 | 三步：① 在完整深度的 trace 上做离线 oracle，得到乐观上界；② 计入 coda / head、探针、状态保存和补算的成本，上界都不够就停；③ 只选一种历史策略（整请求固定深度 / 提交前补齐 / 延后补齐 / 近似历史）。第一版只做“按请求固定 1–5 遍”的质量—延迟曲线；逐 token 动态深度放到后面。不能把 R2 的 raw-lens KL 阈值直接写成循环 break | oracle 上界、计入成本后的净收益 | A4 |
| R7 | 草稿器 | 先优化原生 DSpark（T21），再评估 DFlash2（A5）或 2DSD 的 loop-conditioned drafter。v3.0.21：DFlash2 拆为 [07](07_tasks.md) T43（taps 与 DSpark 相同，verify 路径不变；S44）。每个草稿器固定：目标权重与量化 hash、遍数与 cache 策略、feature tap 到 stash 位置的映射、embedding 归一化 / head / softcap / correction 顺序、词表范围与 mask、anchor 与 block 长度、接受 / 拒绝 / 状态恢复规则。有效吞吐 = 提交 token ÷ 真实轮次 wall time（重叠部分不重复相加）。平均接受长度提高不保证加速 | `draft_ms、verify_ms、rollback_ms、committed_tokens、accepted_prefix、bonus_tokens、expert_union_size`。树推测（DFlash2，mlx-serve #1331 的实现，S35）进入本引擎前至少要有：node / parent / depth 与祖先可见性（兄弟、后代不可见），4-tap conv 沿 parent 取输入，接受后沿路径按逻辑时间提交；先证明单链树退化为现有 chain verify；采样时在可穷举的小词表上核对 builder → verify → accept 的输出分布 | A1 + A3 / A5 |
| R8 | 量化误差经循环是放大还是被修正 | A1 是 NVFP4、Q8_0、BF16、F32 混合，不是单一 4 位。分开研究：权重表示误差（同一原始资产转换前后，按物理层）、算术误差（固定权重，切换局部累加 / 舍入路径）、路由不连续（第 8 / 9 名 margin 附近的专家集合变化）、跨遍传播（只在一个 pass 的一个算子注入或恢复误差）、coda 敏感性。“只给第二遍升 Q8”需要第二份权重或运行时转换，先证明某阶段确实敏感再考虑 | 高 margin token、异常激活坐标、块选择与专家选择的变化（不只看平均 KL） | A1、A4 |
| R9 | 收益来自当前 token 的深度还是历史的深度 | 明确标为反事实的 2 × 2：历史浅 / 深 × 当前 token 浅 / 深。先定义浅 / 深历史的映射（首遍是否锚定、后续 pass 读哪个源缓存、conv 边界如何接续），不得把缺失的 cache 当零或复用最后一个 slot。先在固定 teacher-forced 前缀的少量位置离线做（参考 LoopBridge S14、Late Entry、Loop Behind；后两者不是 Inkling 实验，部分需要训练） | 正确 token 概率、coda 输出、路由；若“深历史 + 浅当前”接近 D，才继续 | A4、A1 |
| R10 | （可选）局部稳定性 | 固定输入、历史与路由策略，在一个消息或 block 状态上加若干方向、若干幅度的小扰动，比较下一遍和最终读出的变化；按路由是否改变分组。局部增益 `‖δout‖ / ‖δin‖` 只是局部量，不是全局收敛证明（状态不止一个向量，top-k 路由不连续） | 局部增益分布、放大位置 | A1 |
| R11 | 上一遍的信息经哪个 port 改变哪个头、再影响哪个读出（方案 10 §9） | 在 T15 的 trace 上加 port / head / intervention_id；三类干预：局部 port patch（固定本层输入，只重跑本 token 下游）、W_O 前的头输出 patch（原值 / 零 / 对照样本 / 另一遍同位置，后面的投影、post conv、残差和 coda 照常执行）、持续干预（从干预点重建自己的 KV 与 conv 历史）。K / V 干预写明影响的 3 个 Q head（GQA）。低成本的 probe 或梯度近似只用于筛选，因果结论要有真实 patch 与同数量、同范数的随机对照。Inkling 的显式 sink 与 Loom 讨论的 sink token 不是同一对象 | 任务类型 × pass × layer × port / head 的持续干预代价与答案影响；找不到稳定结构就记否定结论 | A1 |
| R12 | 严格前缀能否替代同 token 的跨遍消息（方案 10 §10） | 候选 m̂ = G(e_t, H_<t, r)：e_t 只能是当前 token 不依赖被删循环的信息（如 prelude 输出），H 只含已提交前缀；当前 token 的上一遍 bank、未来 token、被拒绝分支不得进入特征，这条边界写进数据 schema 和特征代码。先预测 64 维半投影 W_m RMS(m)（ridge / 小 MLP 作下界），稳定后才重建完整消息。四臂：teacher、oracle、prefix predictor（teacher-forced）、free-run student（KV、conv、草稿特征都由 student 自己产生）；只有最后一臂能支持部署判断。按文档 / 任务拆分数据，长样本切片不跨集合 | 半投影的相对误差与门变化、最终 KL、任务得分；长生成误差持续放大或计入状态维护后无净收益即停 | A1（冻结主干，只训练小预测器） |
| R13 | 小模型上的 2 × 2：跨遍反馈（同 token / 严格前缀）× 深度内容接口（向量块消息 / Loom 式矩阵）（方案 10 §11） | 四臂共用 tokenizer、数据顺序、上下文、优化器与读出；起点约 8 个物理层（prelude 2 / core 4 × 3 / coda 2）、D 384、dense FFN，参数量按实际计算（200K 词表的 embedding 本身约 77M）。Loom 侧先试静态写基 + 动态 gate + 动态 reader，MShift 单独消融。先做短序列的因果证明测试：稳定展开、按 token 递推、分块 prefill 与逐 token decode 一致；故意接入跨遍同 token 反馈必须让严格前缀检查失败 | token / FLOP / GPU-hour 三种匹配分别报告的质量；长生成稳定性；完整显存与真实成本 | 新的小模型（不是原模型的加速） |
| R14 | 浅遍能否作深遍的草稿（方案 12（S40，仓库 `docs/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md` §16） §16.2） | 第 p 遍只读同 token 的上一遍和自己那一遍 slot 的历史，所以 d 遍起草、补算剩余遍做 verify 是无损的。先在 eager 诊断模式测接受率（coda 读三遍历史，不是 T18 的 R = d 模型），再按 T21 的成本表估算 | 逐位置接受率、估算与实测的 tok/s、与 A4 + DSpark 对比 | A4，A1 对照 |
| R15 | 前向标量编辑能否改善循环模型的任务表现（v3.0.21，Self-Rewriting，S46） | 只改少量标量旋钮：controller 的 gain / forget、输出门 bias、router bias、相对位置 bias 的 τ。协议照搬论文：编辑者看不到的 held-out 集、配对置换检验、不显著即撤回；每次只改一个旋钮，先在 T46 的 top-k KL（k = 2048）上筛 | held-out 正确率、p 值、gencheck 的截断率与复读率、每个正确任务的 token 数（截断减少即吞吐杠杆，接 R1 的“正确任务 / 秒”）；论文是 Qwen 27B 的 dt_bias，迁移到 Inkling 的幅度未知 | A1；A4 |

## 3. 探针设计（T15 的研究需求）

第一版只在选定 token 和块边界记录，不全层、全 token、全词表落盘：

| 探针 | 回答的问题 | 记录 |
|---|---|---|
| prelude / core block / coda 输出 | 信息在哪个阶段改变 | RMS、最大值、分位数、少数异常坐标的能量占比 |
| 注意力残差（块 mix） | 当前输入读取哪些块 | softmax 权重、reader score、来源块 |
| 跨遍消息 | 上一遍哪些信息传到下一遍 | 消息范数、reader 权重、输入与消息的相关性 |
| controller | 放大、抵消还是保留 | gain、forget、keep 的分布与输出贡献 |
| MoE 路由 | 是否走不同的专家路径 | top-8、选择分数、第 8 / 9 名差距、实际专家权重 |
| 注意力 | 近处还是远处取信息 | near / far / sink 概率质量，抽样熵 |
| 读出 | 中间信息能否用于预测 | raw / coda / native-r 分别标记 |

完整 logits 只为重算 KL、定位分歧或读出校准而保存；**top-k 日志不能代替完整归一化的 KL**。探针不能改变被研究的行为：按位置批量取回小数据，不在每个算子后同步；d17a519 加的同步不能在加探针时顺手删掉。

**实现状态（v3.0.12，T15）**：fork `astral trace` 已覆盖上表除 coda lens 以外的探针，只在 decode 步启用，schema 见 fork `docs/trace.md`；coda lens 和 prefill / verify 路径的探针在 R2 需要时再加。

**Goodfire 的结果作为第一个复现目标**（S26 已核实）：他们在 Inkling-2-Mini 上发现少数巨大的异常激活决定跨遍读哪些块（坐标 2027 / 2304，RMS 归一化后约 +32.4，占平方范数 46%），并比较了 logit lens、tuned lens、coda lens。两步走：① 在 A1（量化后）和自己的输入上重新找异常坐标与块读取行为，2027 只作线索；② 单点干预（替换一个 token、一个 block、一个 pass 的消息或坐标），加同范数随机方向作对照。相关性消失时先查采样位置和量化影响；相关存在但干预无效，就记录为因果解释不成立。

## 4. KV 压缩的定位

v3.0.21 更新：用户把目标改为极致定制、可以有损之后，全局层 KV 的 FP8 / INT8 有损量化进入主线，作为 [07](07_tasks.md) T44（参考 TensorFold 的 per-(token, kv head) e4m3 与 Basalt 的 64 通道 INT8，S43、S45）；下面两个小实验仍然保留，作为 T44 之外的补充。原文：

KV 压缩不进主线，先等 T17 的 SWA ring 给出结构性的容量收益（[01](01_model.md) §3）。之后若仍需要，只做两个小实验：

- **无损编码**（参考 LoomKV / GAAC / SplitZip）：Astral 的 KV 是 **F16**，LoomKV 的 0.71 压缩比针对 BF16（FP8 为 0.85–0.87，S27 已核实），不能直接继承；先在实际写入点采样 K/V，按层 / pass / head / K、V 统计位模式和 XOR delta 的熵，计入 metadata 和工作区后再算净收益。
- **模型特定的有损量化**（参考 Inkling SRFT KV，S28）：在 Apple M6 / Metal 上做，SRFT + Lloyd–Max 量化是有损的（2.06 bit 时 ΔPPL +0.130）；质量只测了 WikiText-2 PPL 和 32K 以内的 passkey；256K–1M 的计时用的是合成 K/V（已核实 `bench_lm2_1m.py`）。可迁移的点：Astral 的 V 写入路径是 short conv → 无可学习 gain 的 per-head RMSNorm → F16 存储，支持研究不带 scale 的 V 量化，但先实测存储后的范数分布。量化误差与 kernel 误差分开测：量化后的 attention 先对“解码回同一组量化 K/V 的参考 attention”，再对原 F16。

停止条件：ring 已解决目标容量；含工作区后净节省很小；原始模式不受 KV 带宽限制；真实代码 / 中文 / 长依赖上质量损失不可接受；需要复制整套长缓存才能读出或回滚。

## 5. 规则

- 每项研究先写假设与判据，再看数据；结论分为“支持 / 不支持 / 不确定”，注明样本量。没有性能提升不算研究失败。
- 先做 16–32 个 case 的小实验再决定是否扩大；几千个 token 的细粒度测量用于定位机制，不能代替足够多独立题目的质量结论。
- 改变模型行为的实验（R1、R4、R5、R6、R9）必须带开关，关闭时与 G2 基线逐位一致。逐位比较需要 fork `35de94a` 及以后（之前 prefill 路径两次运行不逐位相同，见 [05](05_validation.md) §6.5）。
- 每次干预只改一个因素；独立改动都有证据之后才组合，组合先做最小的 2 × 2 检查交互。
- 发现值得做成功能的结果，另立任务，经过 G2 后才能默认开启。
- 外部论文和项目（LoopCD、ARLoop、LoopSpec、LoopCache、Late Entry、PackLoop、Loop Behind、2DSD 等）只作方法参考，各自的模型和硬件条件不同，峰值数字不能套到 A1 + 4090；按 R2 / R7 / R9 的小实验结果决定是否深入。

## 6. 方案 10 的迁移边界（v3.0.14）

MoLT（S33）与 LoomFormer（S34）提供的是新结构和训练方法，mlx-serve #1331 / #1330（S35 / S36）是同一模型家族在 Apple 平台上的工程实现；都不是本项目 4090 上的结果。

| 思路 | 原 Inkling 能否保持语义 | 去向 |
|---|---|---|
| 固定上一遍的数据源，批量算消息 | 能；重排算术时按数值变化验收 | T24 |
| 减少中间张量写入、融合读 / 归一化 / 投影 | 满足消费者与状态顺序时能 | T16、T24 |
| 跨段的统一 online softmax | 数学可等价，要保留 sink（只计一次）、bias、mask 与归约顺序 | T17 |
| 直接复用某一遍的 KV、删掉其余遍 | 改变模型语义 | R4，不算无损 |
| MoLT 式严格前缀的单遍递归 | 需要新的反馈定义与训练 | R12、R13 |
| Loom 式头到头的矩阵读写 | 需要新参数与训练 | R11 先观测，R13 再验证 |
| Loom 的 RoPE、自排除 mask | 不能套用（Inkling 无 RoPE，有相对 bias 与 sink） | 不迁移 |

研究臂的状态合同：

- **MShift**：保存的是每层进入本层前的原始矩阵 M（不是 shift / norm 之后的读视图），按逻辑 visit 各存一份；权重跨遍共享不代表状态可以共享。投机解码时与 KV、conv 一起按接受前缀提交，接受 0 个 draft 也提交 anchor；“两个槽够单步 decode”不能推广到任意回滚。
- **MoLT 条件**：同一 forward 里早层写 M、晚层读 M 是正常的深度依赖；把上一遍同一 token 的 M 反馈给下一遍，就重新引入同位置循环，不满足严格前缀条件。固定三遍、稳定递归和冻结 prompt 的 Hybrid 分别验证，不混用“等价”。
- **进入生产引擎的条件**：研究代码放 fork 的 `bench/research/`，不进默认开关；新权重用新的架构与缓存版本标识，旧 GGUF 不在新路径上“试着跑”；只有质量与真实部署成本都有优势，才写 sm_89 专用 kernel 与 loader。

## 7. 方案 13 的模型改动候选（v3.0.21，S41、S46）

T37–T40 改模型（新参数或新训练），全部是有损候选，按 [05](05_validation.md) §6.8 单独命名、单独验收。共用的合同：

- **缩比参考 M1 / M2**（方案 13 §11）：M1 为 D256、8 层（2 / 4 / 2）、E32 top-2、字节词表；M2 为 24 层（6 / 12 / 6）、Inkling 词表，必须分块计算 CE。基线优化器用 Muon，另跑 AdamW：LoopTitan 中只换 Muon 就有 23.6 mBPB，是循环配方收益的 3.7 倍（S46，自报），不控制它就会把优化器效应算到机制上。每个机制带 LoopTitan 的三类对照（非复访、同参数更深、同 KV / FLOPs），每臂 3 个 seed，匹配 token、FLOP、GPU·h 分别报告。v3.0.40：末端准确率与 3 seed 没有功效（由 4 颗种子估计，log 步数 SD ≈ 0.44，1.5× 差异需约 19 颗），首筛改用 n = 16、每臂 ≥ 8 颗配对种子、k3 / k4 的 CE 学习曲线下面积加步数-到-阈值（log-rank），eval 每 25–50 步；OOD（k = 5 / 6）用没训练过的位置 × token 组合，结论作废，改数据版本后再测；三预算（参数、FLOPs、KV）各 ≤ 5%，并加“等参等算力、更深且不重访”的对照；门幅（message gate 的初始约 0.036，推算）用 hook 记录后再定初始化。见 [核实报告](../research/20261130/review.md) §5、[loop.md](../research/20261130/loop.md) (a)(d)。
- **数据量**：方案 13 的 2M token 太少。LoopTitan 在 0.625B token 时循环配方仍无收益（S46，自报）。筛选从 100M token 起步（推断 M1 约 1–3 GPU·h），或者改用少量 token 就能分化的合成算法任务（N-hop、图任务，R1 已有生成器）。每个机制的停止预算仍为 4 GPU·h。
- **冻结量化 A4 的可微参考**：T37 全尺寸、T40 与少遍适配器都依赖它。2K 上下文、BF16 检查点、分块 CE、每个专家临时反量化时，推断峰值约 20–21 GiB（方案 13 §9.6 设想的 coda 全展开 BF16 不必要）。缺的是 NVFP4 反向（转置方向）的 GEMM：sm_89 没有 FP4 张量核，用 `mma.sync` BF16 加 `cp.async` 把块反量化到共享内存。 v3.0.32（LPW 方案核实）：Unsloth `dd63efc` 的 packed experts 路径（`UNSLOTH_INKLING2_PACKED_EXPERTS=1`，原生 checkpoint，冻结专家保留 NVFP4 / MXFP8 原字节）可能已提供专家的输入梯度，转置 GEMM 就不必自写；`unsloth_zoo` 的实现未在本机读过，先由 T52 的 LPW02 在 4090 的 venv 里实测（CUDA 版本兼容、不动驱动）。
- **关闭时逐位一致**：新加的支路零初始化（LoopTitan 的 LoRA B = 0），关闭或初值时与 G2 基线逐位一致；训练可用截断 BPTT（LoopTitan 的 `grad_visits`）压显存。
- **先验**（S46；均为对方自报，迁移到 Inkling 未验证）：
  - T37：LoopTitan 的统一协议下，per-visit LoRA 与 EMA memory 分别比基线差 8.14 和 21.68 mBPB，“加状态”类机制先验偏负。
  - T38：各遍梯度余弦为正且逐渐变小，Muon 下降到 0.14；求和的 SNR 中位比 0.993；Muon 的输出是动量的极分解因子，范数匹配在 Muon 下不起作用。只在 M1 上做，无信号即停。
  - T39：不需要训练，G2 已在噪声地板附近通过，预期收益小；价值在于几小时内给出可证伪的结论。
  - T40：新颖性最高、工程最重，收益是能力而不是吞吐；先在 tiny 或 M1 上证明拓扑。
- **少遍档位**（推断，挂在 T35 下）：LoopTitan 的固定遍数模型在未训练的遍数上退化，所以 A1（固定 3 遍）不做降档。A4 按请求降到 R = 2 时 visits 从 48 降到 36，decode 上限约快 1.25–1.3 倍。先测 A4 原生 R = 2 对 R = 3 的 KL 与任务差距；差距大时，才以 R = 3 为 teacher 蒸馏零初始化的每遍增益、norm 或 LoRA 小适配器。 v3.0.32：T52（LPW，深循环监督写回，固定深度，首轮 3 遍教师 → 1 遍学习）作为这一档的具体实验，先过 LPW00 / LPW02 / LPW01 三段门，再做 LPW03；论文（S54）的结论建立在“每遍重复注入 prompt 状态”的模型上，Inkling 每遍从 prelude 重启并读上遍消息，是否适用是首轮要验的假设。

排序：T39 → M1 参考（筛 T37-tiny、T38）→ 冻结 A4 的可微参考（T52 的 LPW02、LPW01 同段完成，通过才往下）→ T52 的 LPW03 → T37 全尺寸与少遍适配器 → T40 → T38 全尺寸（视 M1 结果，多半不做）。
