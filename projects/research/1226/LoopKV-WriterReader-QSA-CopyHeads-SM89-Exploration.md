# Loop KV 读写语义与 QSA 复制头专项：RTX 4090 独立探索方案

**日期：2026-12-25｜状态：探索提案（尚未执行 GPU 实验）｜适用：Astral / Inkling-2-Mini / Qwen4-35B-A3B**

**目的**：用两篇新论文补足已存在的循环模型质量研究和长上下文 QSA 验收；仅在出现可重复的因果证据、真实任务收益后进入隔离工程验证。不替换生产模型、不调整生产配置、不重新开启已被否决的 prefill 降深项目。本文件是后续 agent 可独立执行的研究合同，不是完成回执，也不授权占用生产 GPU。

> **给执行 agent**：先冻结身份、在只读状态完成源码及台账复核；随后按下面的逐阶段门控执行。仅在用户另行批准独立实验窗口时运行 GPU 原型。实验在隔离分支/独立输出目录操作，先写失败/负控用例，再写最小实现，不直接进入生产。不得把不同 target 的输出逐位相同当作有效质量目标，也不得把同一 target 的 speculative 验证错误降格为质量差异。

## 0. 决策摘要

| 方向 | 项目落点 | 建议 |
|---|---|---|
| LW-01 同深度同容量的 writer / reader 分离 | Inkling R4（容量线）、R9、R11；C32 质量研究附录 | P0 先做 CPU 因果 oracle 与小规模独立诊断；如果自建前缀和 donor 前缀排序反转，修正后续循环评估方法 |
| LW-02 前缀身份和冷恢复 | Inkling 跨遍状态；未来有证据的动态深度请求 | P1 条件性前缀共享；先证明所有持久状态等价，不仅 K/V |
| QH-01 干扰复制与索引归因 | 生产 Qwen4 原生 QSA，P-H/lret 与已有 DoSA 诊断 | P0：不改模型路径，先建立 4-token block 粒度真实任务负控；只在可重复失败时进入 QH-02 |
| QH-02 选择性 attention head 补选 | QSA shared top512 block selection；少数真正敏感的 attention head | P1：固定额外读取预算对照；若质量不改善、评分慢或破坏并发/缓存正确性，停止 |
| 联合诊断 | KV 内容误差 × 索引改变 | 统一记录冻结 query/真实 query 双轨，不在一个实验同时改变权重、KV 量化、循环策略和索引 |

**我最推荐的投入**：先做 LW00 的 CPU 合同，然后优先将 LW03 的同 R2 writer×reader 实验纳入 C32 独立机制附录；LW01 的 R4 策略臂仅按原容量线重开条件推进。它不是又一个“提高 loop 数”的项目，而是建立能区分缓存读者能力与历史写入质量的证据链；这对 C32 的发表可信度很有价值。QH-01 适合作为长上下文质量测试的独立补丁，不应该先写更复杂的 GPU indexer。两条路线不同目标，分别验收，互不阻塞。

**纠正初筛口径**：当前台账中的 R4 是研究编号，不是四遍循环；R4 的 A/B/C 共享 KV 方案已被详细定义，但目前明确为 NOT_RUN，不是三个臂均实测完成。此前已有真正实测的是 T32、R17 等不同实验。不要从已规划推断已实现，也不要把论文的 donor cache 结果直接视为本地自建历史的真实收益。

## 1. 固定来源与工程基线

### 1.1 论文与版本

- [Good Readers Can Be Poor Writers: KV Cache Reuse in Looped Language Models，arXiv:2612.41143v1](https://arxiv.org/html/2612.41143v1)；尤其 §3、§4、§5、Table 1/5/6/7、Appendix D、[E.2](https://arxiv.org/html/2612.41143v1#A5.SS2)。
- [Does Sparse Attention Fail the Heads That Copy?，arXiv:2612.40731v1](https://arxiv.org/html/2612.40731v1)；尤其 Table 1/2、§4.1–4.6、§6 limitations、Appendix D。
- [项目主线快照](https://github.com/lkyprogramer/inkling-4090-engine/tree/535540a4550d3e91683be1c195aefe964ae66a66)；[台账快照](https://github.com/lkyprogramer/CodexGame/tree/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger) 为 v3.0.513（未部署）。固定 SHA 供复核，实际执行前重取分支和资产 SHA，不要沿用旧 q4-m0。
- [生产 v3.0.512 部署回执](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/tools/q4/results/q4_gov_deploy_20261225/README.md)：c0ab882、qwen4-rtx4090@1、Q6 T3 draft d2f2892f 不变；12+5 项 HTTP/代理检查通过，1.7 GiB 可用显存。v513 不得称为已经上线的新基线。
- [循环研究项](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/docs/06_loop_research.md#L61-L77)；[任务状态](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/docs/07_tasks.md#L67-L83)。

### 1.2 硬件与当前真实路径

RTX 4090，Ada SM89，24 GiB 显存；Xeon Silver 4216、62.5 GiB 可用 RAM、PCIe3×16 pinned H2D 曾测约 8.1 GB/s，GPU 实测带宽曾为 946 GB/s。硬件不变，不能直接搬 A800/H100、NPU 或 SM120 Tensor Core 内核结论。当前 Qwen4 主用 GSQ-RCO 混合量化，IQ3_S 等专家全驻，FP8 QSA attention KV、FP32 pooled-block index，DFlash2 使用特定训练身份；200K 生产上下文（上限 206,848），Pi/Codex xhigh。采用当前验证路径，保留 1..8 total verify rows（含多个会话）和 C2 停放/恢复/事务约束。

这一轮不是要把 24 GiB 全部预留给新的研究。生产启动目前可用约 1.7 GiB；冷研究需要另外安排时段且先实测水位，不能把空闲显示值全部当可分配 tensor，也不能用降低上下文换取榜单速度。所有收益必须按真实目标精度、实际历史、实际草稿与采样合同复现。

### 1.3 历史研究的去重边界

- R4 定义 per-pass A、last-history B、first-pass C，B 固定窗口（包含 query 自身）；C 仅核心全局层跳过重复的 K/V 投影及 K/V conv，SWA 状态仍按 pass。K-only 已在原计划。T61 为跨遍候选复用，DEFERRED。
- R9 已规划历史浅/深 × 当前浅/深；R11 已区分局部和持续干预；R12 明确只有 free-run student 支持部署判断。新意不是再做一个 R2/R3 深度 2×2，而是在同深度、同容量、同 token 前缀下，将 writer 的回流效应和 reader 的即时效应分离，并验证同缓存内容的兼容类。
- R17 降深 prefill A1 真实失败：[执行回执](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/docs/07_tasks.md#L382)，A1 8K/32K/130944 mean KL .0280/.0621/.0636，超 .0061/.0050/.0057；A4 的个别短档未改变整体结论。表头 RUNNING 是历史字段，不覆盖实际 FAIL。任何论文不自动重开此时间路线。
- C32 研究包（2026-12-24）P0–P3 初始合同保持：native Inkling R3→R2，控制器 28.42M 参数 delta，原生每深度独立自建历史；H1/H2 优越性、H3 相对 native R3 的 -3pp 非劣、H4 failure-inclusive 秒/成功。之前仅 64 题 synthetic evidence，不可作为独立验证集；这篇论文补充是独立机制研究，不替换 C32 主结果、不偷看 sealed 集、不重新选 checkpoint。
- 已有 DoSA/FlashIndexer/Hyperopt 方案的 DS1 是 exact score/topk 路径，要求同一被选 block/尾部/归约；本次 QH 改变了选中集合，属于新 target 语义，必须独立质量门。既有 P-H/lret（长检索、相似伪更正、零关键词重叠多跳）及 T61 负样本可复用，不重复生成同类任务。
- 历史 W60 200K cold prefill score+topk 约 6.58% trace span，见[原始 profile](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/w60/T_doc_204800_prefill.txt)。不将修复质量的额外工作描述成 index 加速，更不引用其他硬件的吞吐作为本地实测。

## 2. 论文 A：Good Readers Can Be Poor Writers

### 2.1 机制不是普通跨层 KV 压缩

对同一 token i，loop r 可产生一组 K/V 写入 W_r(i)。注意力读取之前 token 的历史 cache，并将当前 hidden state 送往下一遍。改变第 2 遍的历史来源，即使不保存第 2 遍的 W_2，也可能改变第 3 遍的 W_3；以后在第 3 遍读取 W_3 的任意 token 将再次继承变化。**“我不保存某遍的 KV”不等于“这一遍的读取不会影响未来保存的 KV”。**

用有向依赖图描述，而非仅以 retained banks 表示策略：

- r 内层计算依赖当前 token 隐藏态、当前层的自 token K/V 和前序 token 被指定来源的 K/V；
- 计算完的隐藏态及 controller/gate 消息沿同 token 的下层/下一遍传播；
- 前缀持久写入取决于从这些节点到写入节点的全部因果祖先；
- 换 reader 只读已有 cache 是干预当前 token 的路径；换 writer 则改变所有后续历史。
- 精确兼容仅在影响所有持久状态的依赖、数据、计算顺序与 ABI 相同的前提成立。两个策略最后保存同样名称的 bank 不是证明。

论文 Ouro 四遍原生读取 1234。1133 表示四遍分别读取 1、1、3、3，同样保存两套 KV 的 1222 则读 1、2、2、2。二者不是同样的写入图，1133 以第 1 遍历史替换第 2 遍读取会污染第 3 遍的写入分布。

### 2.2 核实实验与失败边界

论文冻结 Ouro-1.4B / 2.6B、ARLoop-1.2B 权重，Ouro 通常 4 遍、ARLoop 3 遍；主实验 BF16 A800 80 GiB，MMLU-Pro 1,280 道题，逐题轮换十个选项的位置后按题聚类。不是 Inkling/GPU 低比特缓存实验。

| Table 1 条件（% accuracy） | Ouro 1.4B | Ouro 2.6B |
|---|---:|---:|
| native 全四遍 BF16 | 37.75 | 41.45 |
| 4 banks simulated INT8（反量化 BF16，非真实 INT8 kernel） | 37.82 | 41.63 |
| 1222，两 banks（依赖保证三种写者制度同一前缀） | 30.56 | 35.52 |
| 1133 reader + Native writer | 34.94 | 41.26 |
| 1133 reader + Local writer（变化不能跨 token 回流） | 27.46 | 35.38 |
| 1133 reader + Own writer（完整重复反馈） | 22.52 | 32.60 |

1.4B 上 donor 条件 1133 比 1222 高 4.38pp；自建后反而低 8.04pp。Local→Own 再跌 4.94pp，simultaneous 95% CI [3.84,6.08]；2.6B 再跌 2.77pp [1.44,4.15]。说明有两类不同风险：即时写入分布改变和后序 token 的递归反馈。换成 INT8 可保留全部四份历史的同字节思想值得作为容量对照，但作者使用的是仿真量化，不能把它外推为当前 C32 板端速度或质量；本机既有量化质量合同优先。

Table 2 (ARLoop)：保持相同 reader，单换 writer 的 value source 可以使 loss 改善 2.140 nats/target（CI [2.044,2.236]）；更换 reader 反而上升 0.046 nats。该极端合成反例适合验证实验归因，不能将 nats 大幅改善视同实际用户任务准确率。

Table 5 (vLLM 0.11.1，8K 两前缀重复进出、测六个配对 traces)：

| 相容 reads 1131 / 1133 | 小 pool（每前缀仅一份） | 大 pool（可放两份） |
|---|---:|---:|
| 8 token reply | 1.4B 2.01×；2.6B 2.03× | 1.34× / 1.34× |
| 64 token reply | 1.18× / 1.18× | 1.06× / 1.07× |
| 256 token reply | 1.04× / 1.04× | 1.02× / 1.02× |

小池 8 次 miss 中的 6 次变成 hit，速度来自避免重复 prefill，不是 decode kernel 快一倍。128K/200K 单会话已有高前缀命中率的现网不能照抄大收益；仅当不同循环 reader 的真实并发导致额外重建或内存挤兑时成立。

Table 6：强制 eviction 的仓库 agent 任务（各模型 24 组），旧 terminal overwrite（OW）一次性 cold rebuild 只有 45/48 次首动作与 resident 一致；保留原 chunk replay 才恢复 48/48。RO cold 重建仍非所有场景完全一致（1.4B 23/24、2.6B 24/24）；另三组 2.6B 驱逐试验，RO 72/72 vs OW 63/72。这里是首动作一致性，不是所有回答和任务成功的证明。

Table 7：1,679 held-out attempts，native 4 pass 65.5%，8-pass private 65.1%，OW 63.3%，RO 64.9%。RO 同额外深度优于 OW，不意味着增加 loop 优于原生 4 遍。RO 相对 OW +1.67pp，95% CI [−0.06,+3.42]，未排除零；相同 512-token 上限且 1 req/s、30 秒期限下，native 4 遍和 8 遍 RO 的限时答对数量为 724 与 546。作者的 2.97× 是 A800、Ouro、8K、12 遍 RO 只需原生 4 遍写前缀的 prefill，含 8-token 后续生成仅 1.86–1.87×；72→24 GiB 是 Ouro-2.6B、16,384 positions、两个 ranks 合计的另一项容量核算。Ouro 4 遍减少槽数的 64-output decode 仅 431→432 tok/s。不能反推本地 R3→R2 正确性或 3 倍速度。原生深度、答题时限、长生成和 cache shape 应分别报告。

### 2.3 论文新增的可复用性条件

在仅持久化 attention KV、prefill token 依赖固定的简化条件下，两种策略如不影响任何被保存的写入，才可以共享前缀。四遍例子 1131 与 1133 的前缀完成写入后才有读取差异，保存 bank 相同且祖先依赖相同；1113 同样保存 W1/W3，却在第 3 遍生成 W3 时读取 W1 而非 W3，不能按 W1/W3 相同而共享。1333 在第 2 遍提前读 W3，在无 lookahead 的策略域内本身非法，需 fail-closed。论文证明 a=0、仅两个来源的 2^R−R−1 个策略可划分为 2R−3 个 prefix classes（非普遍的任意循环架构定理）。

RTR-RO 是另一种明确定义：训练深度 T 后的额外遍，对 self 和历史都读取 W_T，不覆盖 W_T；不等价于当前 token 自己计算临时 K/V 再只读历史，也不等价于全 private 额外遍。该定理只假设持久状态为 KV，Inkling 的 global/SWA、conv、prelude/coda 状态及循环控制器带来额外依赖，不能直接用 2R−3 公式生成生产 cache key。即使数学等价，论文 935 条长回复在不同 prefill 形状下只有 610 条 BF16 贪心输出完全相同；同步浮点和真实任务测量必须同时做。

**应用在 Inkling 时最小新增价值是诊断，不是立即压缩缓存**：补一个固定模型、固定深度、固定 bank 容量的 Native/Local/Own 三阶段实验，把 R9 已有的不同执行深度研究作为独立轴，而不是混在同一张效果表。

## 3. 论文 B：Does Sparse Attention Fail the Heads That Copy?

### 3.1 为什么共享 index 会漏掉个别 attention head

实际 attention head h 的最相关位置由其 own q_h·k_group(h) 与 mask 决定。额外的 indexer 预测一份共享保留位置列表；这份列表被许多 attention head 使用。全层平均 recall 或困惑度很高，并不证明复制头需要的相似位置仍在列表中。两种误差应区分：

1. **共享容量限制**：最优共享集合也可能挤掉小部分 head 的专属重要 token。
2. **indexer 代理误差**：固定共享预算时，实际 indexer 的选择可能劣于按所有真实 head 贡献构造的 oracle。

在合成输入中放多个相似键值映射、变量重赋值和看起来几乎相同但答案不同的片段，远比单纯 needle 更容易暴露错配。GQA 一个 KV group 被多个实际 Q head 使用，按 Q head 增加不同 blocks，物理读量既可能因同组共享减少，也可能因分散访问增加；不能只数候选位置当实际字节或 GPU 时间。

### 3.2 原文关键数字与反例

作者使用冻结的 Qwen3-0.6B/1.7B dense backbone，仿 DeepSeek 的**第一阶段** DSA 训练 indexer，未进行第二阶段 backbone 对稀疏 attention 的适应。8K 实验中 D 为干扰项、k 为每 query token 数；每行 100 个新 prompt，三个 indexer seeds。

| Qwen3-1.7B 任务 | D | k | Dense | PerHead oracle | Summed oracle（共享） | Trained indexer |
|---|---:|---:|---:|---:|---:|---:|
| Induction | 0 | 256 | .967 | .958 | .945 | .915 |
| Induction | 16 | 256 | .966 | .958 | .942 | .883 |
| Induction | 128 | 128 | .926 | .771 | .405 | .189 |
| Induction | 128 | 256 | .926 | .880 | .584 | .371 |
| Induction | 128 | 512 | .926 | .912 | .850 | .702 |
| Variable tracking | 0 | 256 | .846 | .838 | .752 | .514 |
| Needle | 0 | 256 | .990 | 1.00 | 1.00 | 1.00 |

D=128、k=256 时，共享 Summed 相对 per-head 少 29.7pp（97.5% CI [24.8,34.6]），indexer 又少 21.2pp（[17.9,24.6]）。单针的良好结果没有暴露问题。

但 per-head oracle 并非等物理读取预算：每头各取 256，所有头的去重并集约 7×256，扩大共享列表到 1024 已胜每头 256；共享与 per-head union 同大小能恢复全量精度。因此**共享并不是根本错误**，实际决策应比较相同流量、同样延迟的替代方案。Qwen4 的 4-token block 和真实 attention 头数不同，不能拿论文 256 token 预算直接与本机 512 blocks 比。

§4.6：选择 24/448 个 induction/retrieval heads，每头额外 32 token（主要报告至多 11% 额外位置读取），同额外 head-read 预算共享 k=284：.562 vs .434（+12.8pp，95% CI [10.5,15.1]），随机 24 头补选 .393 vs .389 几乎无益。选择这些头要对候选 key 重新打分，论文的 head-read 数未完整计入全候选打分、topk、dispatch、局部 masks、同步与 L2/HBM 实际 traffic；不是等墙钟吞吐实验。若从 200K cache 全扫真实 q/k 来补几十 blocks，代价可能远超过原本选 512 blocks 的读取。

Table 2 另取 100 个 prompt，native indexer .387，15 随机头完全恢复候选 .377，15 induction .485，19 retrieval .501，二者并集 24 heads .514；不能与 Table 1 .371 混作基线。§6 限制：冻结小 dense 模型、模拟第一阶段 DSA；第二阶段训练可能消除此问题。另一个[完全训练 DSA 的对照研究](https://arxiv.org/html/2611.21917v2)中 DeepSeek-V3.2 MK3 32K/64K/128K 均100%，dense 为100/100/98；修答案 token 有时不足，问题所在的 prefill 区段也需要独立干预。Qwen4 原生 QSA 已共同训练，不能从此推定其共享 index 有缺陷。真正值得做的是在当前性能成果上增加**功能性归因**，不是性能优化。

### 3.3 本机 QSA 结构及精确区分

最新源码：
- [Qwen4 release fixture config](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/config.rs#L365-L386)
- [单行/合批 QSA launch](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/launch.rs#L334-L393)
- [index.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels-src/cu/qwen4/index.cuh#L1-L107)
- [CPU attention oracle](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/qsa_ref.rs#L87-L125)
- [CUDA attention](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels-src/cu/qwen4/attn.cuh#L155-L209)

| 维度 | 本机正常 Qwen4 |
|---|---|
| 物理层 | 40，10 个 QSA 层 |
| 真正 attention heads | 16 Q / 2 KV，D=256，8:1 GQA |
| 独立 indexer heads | 4 Q / 1 K，D=128，不对应 4 个真实 attention head |
| 候选单位 | 4-token 完整 block 的 mean→RMS→RoPE，不满 block 尾 0..3 token |
| 选择 | indexer 四头正内积相加 / sqrt(128)，512 blocks（2048 token）+ tail |
| 目标 K/V | FP8 attention 值与 FP32 scale；index block key FP32，不能拿 FP8 value 精度当 indexer 精度 |
| 单/多 session | 每一行独立列表，合批包含不同 slot/base 和绝对位置；≤8 total verify rows，不能混入其他会话 |
| mask | 只准可见完整 block；tail 保留实际合法 token，被拒绝 speculative rows 不得泄漏 |

现有 astral_q4_idx_score 以 4 个 index heads 对同一 block key 计算点积并汇总；优化的 reduce-scatter 已按原顺序保留 bitwise。不需要改这个 scorer 来证明上述质量缺陷，先从同一行、同一层的真实 q 和 attention K/V 读出更高成本 oracle。index head 与 attention head 不是一对一的，拆 indexer 4 头不能当作针对复制头的修复。

### 3.4 在本机的合理工作量估算（推导，不是实测）

目标 KV 的一层、一个 token、一个 KV head：K 与 V 各 256 字节 FP8 加 per-head FP32 scale，约 520 B（二者合计）；两个 KV heads、10 层，约 10,400 B/token，和现有 FP8 cache 几何一致（不含 index、SWA、state、allocator 细节）。

- 200K（204,800）每个 KV head / layer 全扫 K 单独至少约 50.78 MiB（260×204800）；两 head、10 layers 全扫约 1,015.6 MiB，按 946 GB/s 理论 DRAM 约 1.13 ms（尚未算计算、SASS、topk、缓存、同步）。仅 1–2 个真实 head、层数少才显著降低扫全 K 的量，但多 head 共用同一 KV 可能有重叠，真实 traffic 必须测。
- 对已选 512 blocks，如果某一个 Q head 在一层加 8 blocks（32 tokens），其对应一个 KV head 的独立数据载荷上限约 16.25 KiB（520×32）。额外读取看似很小，但找到这 8 blocks 可能需扫约 50.78 MiB 的 K，而不是 16.25 KiB。
- 若十层都加、每层 heads/blocks 不同，统计 per-head logical read count、每个 KV group 的 unique (block,head group) 实际字节、最终 kernel DRAM/L2 三项。共享列表多出相同的 logical positions 不意味着真实访存相同。
- baseline QSA score+top-k 在旧 200K prefill 仅 6.58% trace；新增 oracle 本身无速度收益。只有修复现存任务失败且总成本可接受，才有上线意义；若只需额外测量，应保留离线 harness，不进入生产路径。

## 4. LW：Inkling writer / reader 独立探索实施计划

### 4.1 工程结构审计与复用点

固定版本 535540a 的 [slot_layer/visit_slot](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/inkling.rs#L133-L177) 确定物理层→执行访问→状态 slot 映射。原生 6 prelude + 12 core ×R + 6 coda，R2=36 visits、R3=48 visits。T32 的 donor 读出中 A4 R1/R2 与 R3 当前贪心 token 一致率 .902/.935，A1 为 .706/.764；360 条 visit 0–17 相同仅说明所查前段。见[执行回执](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/docs/07_tasks.md#L283)。prelude/共享物理层/coda 是不同的权重区间，R2、R3 的执行 coda visits 分别为 30..35、42..47，不可直接按 execution visit index 共享。每一 slot 保存 [K/V 与四个短卷积状态](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/inkling.rs#L739-L760)，[循环 controller、coda、LS probe](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/inkling.rs#L1671-L1785) 已有现成的浅 coda trial：它在深模型调用内暂跑浅 coda，保留真正 deep coda 的历史 K/V/conv，试探后恢复并覆盖状态。它在论文的 taxonomy 中是 donor reader，不是 shallow Own。

重要：某个 global KV 可以证明相同，不代表 coda K/V、SWA ring、conv state、controller 相关中间状态或 draft tap 一致。对历史写入进行干预应保留原生 pass 内即时 computations，区别三种策略：历史读源、当前 token 自身读源、持久写源。优先只研究 core global L11/L17（物理层编号），保持所有其它状态原生。仅对 global K/V 持久化策略做分组；SWA/conv 改动另列，不把本次与 R17 整体复制混为一谈。

[既有容量复算](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/research/20261204/loopjoint.md#L34-L53)：native R3 两个 loop global ×3 + prelude/coda 各一共 8 个 global slots；若 core 每物理层只留 1 份，合计 4 slots。FP8 KV 2,112 B/token/slot，capacity 205,824 时 3.2388→1.6194 GiB，最多节约约 1.6194 GiB raw global KV；不含 SWA、conv、草稿、页或 allocator；不代表实际峰值能省同样值。对于 R3 core 两两合并成 2 banks，则只是 8→6 slots、节省约 .81 GiB raw。如果留着全份用于 Local oracle，则无任何容量收益。

R17 补充：[实际 A4 与 A1 回执](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt#L1-L6) A4/varloop 8K/32K mean KL .00187/.00161 通过相应局部门，但 130944 未测；A1/Mini 各长档失败，整体方案 NO_GO。故本次按具体 checkpoint 分层，不得把 A4 局部通过当 R17 部署，也不泛化否定所有 A4 的新诊断。

### 4.2 LW00：CPU 因果图、状态 ABI 与负控（零 GPU）

[待验证] 增加[只读前缀与私有增量的交叉续接](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#state)。先固定 R3，访问 6、18、30 物理权重相同但各自槽为 6、24、36，故意以层号代替访问槽必须被拒。分别在滑窗回绕、部分接受、分叉后关闭父分支时核对四组卷积及每槽绝对末端。丢弃只用于提前搬运的预测不得改变输出。若刷新年龄或旧选集能改变输出，须纳入独立 writer/reader 身份。

**交付物**（提议新路径，当前不存在）：ledger/tools/loop_kv_writer_reader/{contract.json,oracle.py,fixtures.json,README.md}、ledger/tests/test_loop_kv_writer_reader.py。在隔离工作区写入，不触碰已登记 R4/C32 原始结果。

协议描述：

- Model identity = checkpoint/quant/tokenizer/adapter SHA，循环次数 R，物理 visit map、rope/window、KV precision/scales、controller 身份、draft config/tap map；运行态再加 chunk 策略、graph shape、token prefix 内容/hash、position base、slot generation。
- Writer policy = 每 physical layer/pass 的 past_source, self_source, persistent_write_source, conv_policy, SWA_policy, coda_policy，固定绝对位置合法性；reader policy 单独记录。附 dependency graph 的序列化版本及 schema version。
- 写入等价语义：从每个持久状态的节点反向遍历到所有因果祖先，包括当前 token previous-loop、同一 pass 旧 token、controller、conv 和 coda。比较等价的祖先执行定义，而非只比较输出 bank 名称。遇到未知模块返回 NOT_PROVEN，不允许共享。
- 生成最小 toy：2 层、3/4 遍、4 token，标量整数/HF 模拟注意力，明确正负地址和所有读源；用简单递推保持状态区别（不需要真实模型）。固定 seed。实现函数 canonical_writes(policy, geometry) -> dependency_contract；build_prefix(cache_history, policy, ids) -> StateDigest；compatible(a,b,ids) -> bool / reason；拒绝未知/missing states。
- CPU 最小可验证用例：native≡native；仅在最后一次持久写之后变化的读源，若没有 coda/conv 等持久依赖才同类；同一 retained bank、不同前序读源不兼容（1131/1133 与 1113 toy；1333 作为非法未来 pass 源的负控）；两个不同 writer 指纹、相同 reader，故意换 prefix 应让输出或哈希变化；改变 self 源、conv_state、SWA_pos、position-base、adapter、precision 都能触发 fail-closed；缺 slot、截断、chunk 跨窗口、拒绝后清除残留分别测试。用固定的序列化字节顺序，避免运行时 map 遍历随机。
- 冷恢复夹具：A→B→A，与各自不中断相比较；prefix key 除 writer 类还要包括各段历史策略。上游 [writer_key / prefix_block_key](https://github.com/ElementQi/looped-kv/blob/d6c022a6f275657ca811d7eec72b215e9012cec2/src/looped_kv/policy.py#L69-L91) 给出双 source、无 lookahead 条件的写者等价类，并将各块 writer 类按序存入 prefix key。可借鉴接口，Inkling 先保守拒绝复杂映射；绝不把仅末块当全前缀身份。

**通过门**：每种有意错误都被拒绝；至少覆盖 2–4 遍、chunk 1/2/7/8、截断再 append、过窗口边界、2 份相同和不同 reader；报告 fixtures 数及完整分母。任何负控没有失败都视为 harness FAIL。仅有 oracle 通过并不意味着可以共享真实 KV。

### 4.3 LW01：同深度 writer×reader 因果拆分（研究窗口）

**先 A4/varloop R3、原生量化**，再用 A1/Mini R3 对照。Native R2 只作为后续跨深度 R9 轴；第一阶段不引入 C32 adapter、不改循环深度、不训练草稿、不改精度。此任务是有真实容量需求的条件性 R4 机制实验，并不比 LW03 更优先；R4 可共享性训练仍须满足原三条件（A4 有可修复差距、真实容量需求、LPW H1 已结案）。记录 R3 原生完整路径，先生成每个 prompt 同一固定 token 序列的 per-pass donor history。按相同历史逻辑位置比较，仅检查有效已提交范围、环形窗口/绝对位置和末行，不能对未初始化 arena 做 memcmp；reader 重跑最后一个 prompt token，不能直接借用 donor 的 next logits。在训练分布内先用短前缀，长窗口是后续条件，不默认占用 200K GPU。

三种 writer 的严格定义：

| Writer | 过程 | 用途 |
|---|---|---|
| Native (N) | 全部 prompt 按原生 per-pass A 完整构造，读取原生历史 | 真 baseline，donor 引用 |
| Local (L) | 对每个被处理 token 计算候选 writer 当前行，但其过去历史从同步原生 donor 的同位置、同合法 slot 取值；保存候选当前行供最终 reader 检验，不允许候选行在下一 token 被自己用作输入 | 隔离局部写入效应；需要两套历史或离线 replay，非部署模式 |
| Own (O) | prompt 从第一 token 开始使用候选策略，自然持久更新，每个 token 读取自己构建的过去；free-run 时下一 token 也按同一策略推进 | 实际策略和反馈效应，才有质量/成本采用意义 |

读者：A per-pass；B last-history（不得用未来 token，沿用 R4 已有固定窗口 W=1/8/16；W 必须≥最大在途行数；pilot no-spec W=8/16，W=1 只在单行模式）；C first-pass（先做不跳 KV 投影和 conv 的诊断版，仅替换读源，若 Own 通过才另测去投影）；D K-only/V 按遍（R4 已有，不是新发明）。不强制全组合所有臂，依赖有效性不满足（某 reader 要读缺失 bank）须拒绝或运行完全计算的独立诊断型 donor，绝不能补零或取最后 slot。

先做最小 6 格：两种候选 B、C 各 N/L/O（最终 reader 同它各自的定义），另 A/A 完整基准，A 的项目原生等价行做负对照。只有这两条有可重复差异时再做 2×2 writer B/C × reader B/C（有效来源兼容的条件下）以及 K-only/V-only 控制。区分**同一次 forward 轨迹**读者干预和**全新请求**，不要把两者的准确率相加。

主要效应：
- d_write_local=P(R_B,L_B)−P(R_B,N)，d_feedback=P(R_B,O_B)−P(R_B,L_B)；两项方向/幅度分别报告。
- 同一 writer 的 reader 对照 Δ_reader(C−B|W)；对不同 writer 差异的交互 Δ_interaction=[P(R_C,W_C)−P(R_B,W_C)]−[P(R_C,W_B)−P(R_B,W_B)]。P 是任务成功率，NLL 用同样方法但越低越好。固定相同 prompt、token 位置/采样配置。
- 固定当前 token 的 logits/历史 donor 只能说明反事实即时读出；Own 自由生成才测成功率、复读、循环熔断、上下文打断。
- 在原生 R3 的固定 query/position 上只交换 K、V 或 K+V；另一个受控臂让真实 query 重新生成，必要时 conv 同步保持 donor 或 own（仅诊断）。不能用“把 conv 也复制”擅自得出生产策略安全。
- 同一 world 的不同 hop/干扰变体不独立，按 world 成组 bootstrap，32 个可重复 world 先导（至少 64 prompt），分成 graph pointer chasing、代码变量/工具参数、多轮 retrieval 或数学。仅在有方向信号后扩到 128–384 worlds（每 world 2 个 paired prompts；依据 pilot discordance 预先锁 n），不读取 C32 sealed sets。
- 生成任务禁试验内在线挑 checkpoint；报告 correct logprob/NLL/KL、rank change、修正/破坏计数、路由改变、2K+ 长回复循环/重复/截断。固定 token 轨迹的 NLL 和 free-run success 分表。

**停止条件**：若 Native→Local→Own 无可重复影响、策略间排名不改变、Own 未有容量/任务价值，则只保存负结果。先导不以 p-value 或漂亮单例决策，正式确认用独立 worlds、预注册 main comparison、paired CI。可认为有机制信号的建议门：相对同预算替代，至少一个预注册干扰任务集 Own/N 的成功率差变化 ≥5pp 且配对 CI 排除 0；或 local/feedback 的 NLL 改变持续跨位置/独立世界并复现在真实任务。作为论文诊断允许负结果；作为部署候选需相对当前最佳合法 target 非劣（95% lower≥−3pp、任一域点估下降>5pp 停），且满足真实容量或 failure-inclusive 秒/成功的收益门。

### 4.4 LW02：真实状态身份、重复前缀与回滚

只有 LW01 确认至少一个真实 reader 策略可复用前缀并有容量/反复重建需求时才进入。新增实验性 policy key，默认关闭；优先 CPU 状态合同而非修改任何 production prefix cache key。可先在研究 wrapper 独立保存 writer digest 和状态索引。

必须对比（固定同一个 target 语义）：

1. cold build vs chunk append（1/3/7/8/64/2048；按实际 supported shape 锁定），以及一次 build 后 repeated reader ；
2. warm resident vs park/restore vs eviction-rebuild；覆盖不同长度 prefix、重复 prompt、A→B→A（共享和非共享各一）以及 1 主 2 子真实不同 writer；
3. 缓存 writer policy、adapter/depth、target weight、position、tail、conv/GDN/SWA ABI 必须一致；故意错误 fingerprint 应拒绝或重算，而不是返回相似输出；
4. speculative 验证先关闭；当 plain correctness 通过才测合法的 DSpark/DFlash2，按各 target 的正确 tap map，R2 [5,17,29,36]、原生 R3 [5,23,41,48]（第四项 final norm），见[D2 对齐](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md#L40-L51)。R2 不可直接复用 R3 features，[C32 既有协议]要求重新验证 tap mapping 与接受率。按祖先/path 的真实 committed-length 保存状态，覆盖 anchor / bonus、接受 0 / 1 / k−1 / k、EOS、cancel、短 tail 回滚、会话竞争。
5. 对数学定义应完全相同的状态，在同 kernel/chunk/schedule 下 bitwise 比较 logits、各状态有效 span 和最终输出；跨不同合法 batch shapes 时使用既有精度门与独立任务检查，不把 IEEE 归约最后几位误称逻辑错误。任何跨 writer 语义 unsafe hit 为 hard FAIL。

把实验开关拟定为 research-only CLI flag，例如 --research-loop-kv-writer-reader 和 --research-loop-kv-class-share（**建议名、尚未实现**）。当前 v512 未知 ASTRAL_* 变量拒绝启动；不要直接把假想变量加到生产配置。独立二进制 identity + manifest 固定，默认原路径，无需将任何研究 flag 合入生产 preset。

采用门：不低于当前 native target 的 Native/Own 功能门，真实并发中存在显存缺口或重建热点；同一工作负载真实峰值节省≥512 MiB 或可观测重复 prefill/首字延迟改善≥20%；foreground P95 不退化>3%、成功任务/秒不退化（且如果声称提速必须 failure-inclusive 秒/成功 CI upper≤.90）。测量 cache hit、resume TTFT（分队列、copy fence、重算、first token）、ITL、GPU wall time、state bytes、峰值和失败成本。任何冷暖不一致、状态缺失、质量未达标即关闭。此前 R17 的速度路线保持闭合。

### 4.5 LW03：C32 论文机制补充（与原实验锁隔离）

**必须纠正一个容易产生的误会**：C32 的现有旧证据不是使用 R3 donor KV 得到的。[g3_train.py](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d1/g3_train.py#L183-L237) 学生用自身 model.model(...use_cache=False) 处理完整 causal prefix，老师提供目标 token / top64 分布。历史评测主要为首 answer token、无 incremental cache；缺少的证据是同一目标引擎增量历史、多 token free-run、工具任务、自建 cache 恢复，以及究竟改善的是 writer 还是 reader。

更干净的 C32 机制实验：

- 固定同一 checkpoint、同一 R2 拓扑、同一量化/算术身份。V0=native R2；V1=加载已冻结 C32 delta 的 R2。分别完整求 H0、H1，保留真实各 slot 的 KV/conv/SWA/coda。控制器文件加载器若未来尚未接入，先在已验证参考实现离线生成，不声称现有 runtime 能直接加载。
- 比较 V0/V1 reader × H0/H1 writer：V0H0、V1H1 是真实自建历史；V1H0 与 V0H1 是显式反事实，物理 coda/slot/position 相同但参数身份不同，必须硬禁入 serving cache，不属于 prefix-compatible 类。
- 记录 V1 对角线相对 V0 的改进中，固定原生历史时能在读者端观察到多少；仅换历史可能改善或破坏多少；两轴是否交互。此解释为机制归因，不把 Δ 分解成可直接加和的独立效应。
- 首轮 48 新 worlds/96 prompts 单独随机 salt；与 C32 主训练及验证的分割严格独立。保留 C32 P0–P3 优先级（尤其 fresh R3 superiority baseline、同预算 teacher depth×hard/soft、H1–H4），不按该诊断重选主 checkpoint 或改训练合同。
- 评测四臂 fixed token 位置上的 NLL、正确 top1 首次成为第一及修复/破坏，再在两个对角线上做真 free-run，以独立 hidden tests / 多步确定答案验收。非对角线的 free-run 如果跑，也只做机制演示，不是部署候选。报告 paired world CI、不能作出因果分类的样本数和失败原因。
- 如果 V1H1 改善且 V1H0 无改善，而 V0H1 有改善，支持“改良写者历史”为主要解释；如果反过来才支持“当前读者为主”；如果两者都变或交互很大，就报告混合机制，不能强行归类。对照不一定能证明在 latent space 真正执行了可组合中间步骤；要与已规划 R11 因果干预、graph hop 任务分开。

**论文交付物**：可加入 supplementary mechanistic evidence / cache-history sensitivity，包含预注册、四臂匿名数据、配对区间、原生每深度自建的主结果，明确论文的新证据不能将 C32 已经观察到的 NLL 改进事后归因于 donor。仅在实际 R2 流式 target 通过功能/状态检查、C32 相对强 R3 基准具有真实效率收益后才考虑部署。

## 5. QH：Qwen4 复制头可归因长上下文专项实施计划

### 5.1 与台账、旧探针和真实路径的差异

[当前旧 P-H/lret 记录](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/docs/07_tasks.md#L2562-L2588)：120K/190K 长检索对照 43/48 vs 42/48，组合任务 5/6 vs 5/6；错误集中在 190K 更正与分散计数，不能说已定位到 QSA；生产 target 有 130 个 Swift attention 投影替换，不能以同名基础模型替代。M2a/28 needle、P-H 相似数字/多跳/更正已经覆盖普通检索。本次独特目标是逐实际 Q head/source block 定位原因，与原 shared-index exact kernel 优化区分。

- [既有 DoSA/Hyperopt 方案](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/projects/research/DoSA-FlashIndexer-Hyperopt-SM89-Exploration-v2.md#L179-L225)、[长检索回归](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/projects/research/DoSA-FlashIndexer-Hyperopt-SM89-Exploration-v2.md#L259-L272)、[q4_needle.py](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/tools/q4/q4_needle.py)、[q4_kept_recall.py](https://github.com/lkyprogramer/CodexGame/blob/3b1bdbb438cbdfa8576d2b99775c793076d9357d/ledger/tools/q4/q4_kept_recall.py)：可利用集合 overlap / source fixtures，不能只测 overlap 代替真正头重要性。
- [CLI probe](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/cli/src/qwen4.rs#L26-L44) 支持 --dump-layers / --kept-only；[scratch alias / dump](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/launch.rs#L1076-L1108) 可配合研究 mode ASTRAL_Q4_SCRATCH_ALIAS=0 调试（只在隔离进程，不更改生产）。避免 200K 全量 kept dump（约 0.4 GiB/层级量级）；仅保存选定答题 query、层、来源与候选摘要，绝不物化 Q×K 全历史矩阵。
- [attention kernel](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels-src/cu/qwen4/attn.cuh#L82-L108)、[actual rows dispatch](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels/src/qwen4_rows.rs#L403-L458) 同一 KV group 的多个 Q head 在部分 decode path 共享加载，不能假定所有路径物理合并。head-specific list 是新接口，需要验证实际可读性与同组共享。
- [QSA reference](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/qsa_ref.rs#L144-L189) 的 pooled key 来自单独学习到的 indexer 投影，而非真实 attention key 的四行均值。
- 保留率：8K 的 512/2048 blocks≈25%；64K 3.125%；128K 1.5625%；204,800 1%。原论文 8K k256 的 3.125% 实际更接近本机 64K，而非 8K；所以压力梯度要按相同绝对干扰量和同密度分别评估，不能只做一个易通过的 8K 场景。

### 5.2 QH00：廉价 first-pass gold/sham swap（最值得先执行）

[待验证] 同一查询先记录源块在原生本行选择、旧查询预测、截止时实际驻留和最终可见集合中的四种状态。[HKV 对比](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#experiments)表明这四项不能合为一次命中。原生选中而预测遗漏时，先补原块并复现原 logits，归因交 MF01。原生未选中才做等预算 gold/sham 取代。原生已有且读对仍答错，保留作内容、复制头或写历史的反例。额外邻块直接入 attention 会改变分母，必须单列。

**交付目标**：确认真实复制失败是否与缺失来源块有因果关系，不先做全 K scan。新独立目录 ledger/tools/q4/qsa_copy_heads/{contract.json,generate.py,oracle.py,fixtures.json,report.md}，CPU tests tests/test_qsa_copy_heads.py（建议路径，非现有文件）。复用现有 needle 与 kept 工具，不另起全量框架。

构造任务：

| 族 | 输入结构 | 隐藏判定 |
|---|---|---|
| 精确复制／近似标识符 | N 个相似 key/value；随机 target；似是而非同前缀的标识符，多段代码变体 | 输出唯一 value、首次错误 token 与原位置 |
| 变量追踪 | 变量重赋值/影子作用域、跨文件 alias、相似变量名，答案依最后有效赋值 | 独立解释器或固定映射求值 |
| 真实代码/工具 | 合成 repository 中真实接口名+参数，跨块、多次 nearly-identical 调用及更正 | 精确字段/隐藏用例，不能仅关键词命中 |
| 负控 | 0 干扰普通针、来源已在原集合、相同距离但无关 block、错误块交换 | 不应伪造质量收益，需捕捉错误替换 |

冻结 prompt tokenizer 后，保存 actual token offset、模4、完整 block IDs、answer span（不把答案注入模型的 deployed selector），来源跨两个块时两个都标记；group 一组任务共享生成 seed，split 按 world，而非 token。长上下文必须用真实独特干扰和不相似 hard cases，不能重复单段 history 冒充 200K。8K 先测 0/16/128 distractors，64K 同绝对量与同密度各一组；只有出现效应才扩 128K、204800，分布跨首/中/末，模4=0/1/2/3、跨 boundary。

每个答题 query 先冻结原生 target 从头 self-prefill 的历史；获取真实 S=512 block kept（tail 依合法位置独立）。若正确来源 block g∉S：
- A = 原生 S；
- G = gold-swap，将一个最低分合法已选块替换成 g；同数量 source blocks 必须同数量 swap；
- X = sham-swap，以相似绝对距离/模4、不含答案的合法落选块替换同一个被移除块；
- B = 共享预算对照（如必要，所有头共享加 r 个 blocks；同时报告 compute/traffic），不让 G 额外使用位置预算。

分开只干预答案位置、干预问题末段+答案两种条件；优先对单层（再单 KV group、再单头）局部 patch，保持同一 query、K/V、位置、precision，测目标 token Δlogp、首个错误类型、logit margin 和真实 head 输出；下游按正常 graph 重算。Gold 是**知道答案的 oracle**，禁止成为部署 selector 或 benchmark 作弊。来源原已在 S 的样本也进入 intent-to-treat 分母，另单列 miss subset 和足够的 paired coverage；不能只筛选失败后看起来有救的样本。假源和 random head 必须用同一抽样规则冻结。

每个世界准备成对干扰路径，训练/调参用 dev 分割，验证 use frozen hidden worlds。先 32–48 worlds×2 prompt（64–96），若 gold 对比 sham 有≥5pp 且置信区间排除0的机制差异，并在代码/变量任务有一致方向，进入 QH01；否则记录无证据并停止新增修复方向。这里的效应可在 token margin 当诊断信号，但通过修复门必须最终任务成功率复现。

### 5.3 QH01：预算匹配的 per-head oracle，归因共享与 selector

只有 QH00 有持续阳性，或现有真实 P-H 错误可被干净重现，再用高成本 oracle。

对每个选定 query t 和 QSA layer ℓ，读取真实 Q 与对应 KV group 的 FP8 K/V 及 scale，应用原 attention 的 q/k normalization、RoPE、必要 score scaling、mask 和 tail。构建 full probability p_h(j)（同一归约参考实现）；对完整 block b 定义 M_h(b)=sum_{j∈b} p_h(j)。把 past positions 的概率质量聚合，tail 不参与竞争并始终保留。

| Arm | 选择定义 | 解读 |
|---|---|---|
| A native shared | 原生 top512 | 正式参考 |
| O-dense | 所有合法历史块+tail | 仅反事实 full-attention oracle，不是已训练目标 |
| O-shared | 512 个按所有真实 Q heads 总概率质量最高块 | 同位置预算共享代理上限，非按 indexer 头求和 |
| O-GQA | 在每个物理 KV group 中按组内真实 Q head 汇总选择 | 分开两个组、显式匹配 unique KV bytes |
| O-head | 每真实 Q head 各自选择 top block list | 高预算 oracle，不宣称等流量 |
| O-unique | 将 head-wise 所需块取 union，约束真实 per-group unique reads 与 A 同等 | 辨共享位置与物理流量；需对热/冷路径实测 |
| S-target / S-shared / S-random | 少数敏感头补选；同额外读取的共享提高 topk；随机同层同物理组头补选 | 可借鉴论文的条件性修复对照 |

分开对比 A→O-shared（代理选择误差），O-shared→O-head（共享+预算差），再对齐 unique bytes/实际耗时；如果 O-dense 无法救，说明缺陷可能来自权重、GDN、模型能力或合成任务本身，不继续索引补选。

记录每行、每层、每真实头：token/块召回、true source 是否进入 S、full mass retained、topk margin、需要却未选的概率质量、替换块影响、attention output error/coda-logits、准确率和真实任务。以真实 Q head 的贡献进行选择，不是直接取 4 个 index head 各自 topk 当作 repair。只针对固定少量 query/layer 分块流式累加，输出摘要与少量 anonymized synthetic evidence；避免全 prompt 的完整 logits dump。若要选 head，必须 dev 单独完成并在 fresh held-out worlds 固定，不用测试集选。

**进一步因果验证**：同 native trajectory 做 isolated patch，再让各候选独立从头 prefill/自由生成，比较效果是否仍在；不要把 donor history 上的 oracle 分数等同实际模型质量提升。论文 A 的核心方法正适用于此：当前 query 与上游隐藏态已经受过去选择影响，自然再生成是必要。

### 5.4 QH02：最小候选修复（条件性新 target，不直接开发 per-head CUDA）

若 QH01 证明缺失来源在小候选池中存在、少数 head/group 的偏好可在独立 dev/holdout 中稳定识别，首个候选保持**原有共享列表仍是 512 blocks**，以 indexer top(512−r) 为稳定骨架；从略大的 indexer 候选池进行实际 attention query 二次评分，补回 r=4/8 个合法块（只在 dev 中选择一次 r、候选池尺寸，例如 576/640/768，记录实际候选 recall）。精确处理去重、tie-break、valid tail；如果需要的源根本不在这个 pool，先停，不用开启全面全 K scan 的性能路线。以下为候选优先顺序：

| Plan | 变更 | 对照与条件 |
|---|---|---|
| QH2a | 仍全层共享 512，预留 4/8 给 dev 固定的真实内容头/组 shortlist rerank | 不改 attention list shape 和 KV；保持原 k 值，随机头、无 rerank 原生、相同池的普通共享候选重排等对照 |
| QH2b | 两个物理 GQA group 分别 list（需要新的 ABI），按每组 unique bytes 对齐 | 只有 QH2a 无法实现但 D2 上存在明确的 group-specific 因果优势；先 CPU oracle，再少量 shape；可能损害原同组数据复用 |
| QH2c | 少量实际 Q head 独立补选，其余组内保持原 shared list | 最后候选；目标 head 是 dev 固定而非逐请求随意挑，必须证明真实 latency/quality 优势、额外 gather 和 scorer 有界。不能简单把 per-head list 硬塞当前 shared kernel |

同时加至少一个重要消融：开 scorer/rerank 但不改变最终 gather/索引，用其测新增调度成本，不允许把 scorer 开销从端到端比较删掉。另测与目标头相同层、相同物理 KV 组的随机 head；同名义访问量的共享增大 top-k；same traffic 的共享替换，以上与实际 GPU 独立采样/合批顺序保持一致。

明确三个预算：
1. 完整 block/head logical read；
2. 以同一 layer、slot_generation、KV group、block 为身份去重后的有效 K/V payload（每组每块 2080 B）；
3. 实测 GPU DRAM/L2 流量、critical path、P95/throughput。不能仅根据 #1 判公平。QH2a 默认使 #1 不变；QH2b/c 即便只增加少量位置，也可能因 layout/scheduling 破坏原 load 复用。

**质量门（建议，实施前锁）**：独立盲测较最强相同读取预算 shared 对照≥+3pp（paired CI 下界>0）；必须包括真实形态代码复制/变量任务，不只合成 needle；全体任务与普通 prompt 的真实独立自建运行达到预定非劣（主要全局 lower≥−3pp，域点估下降>5pp 则停止），工具正确率、JSON/stop、长上下文回归必须满足旧门。若证明不了功效，记 INCONCLUSIVE，不能将无统计显著差异宣称“无损”。

**性能门**：先比较 no-dump 同一生产等价启动身份，冷 prefill / append / decode / spec 分项；≥30 配对重复/主要工作负载（预锁 AB/BA 顺序、正常温度及驱动时钟，warmup 排除且单列），真实 foreground P95 ITL/TTFT ratio ≤1.03，吞吐≥.98×，无有害显存增长（建议新增 scratch≤32 MiB，实际峰值为准）。包含 scorer 与所有 fallback、预填充与decode 的额外复杂度；若只是质量更强而变慢，需另行证明包含失败/重试后的 wall seconds/success 明显下降，并由用户决定这种 tradeoff，不能改变默认。若质量不提升直接停，不为了性能而放宽选块正确性。不要尝试从论文的 12.8pp 推算实际局部/端到端速度。

### 5.5 QH03：正确性、状态事务和真实 API 回归

拟定 research-only option --research-qsa-copy-heads={off,oracle,shared-rerank,group-rerank}；默认 off，单独 ABI/index namespace；未实现。原路径完全不受影响。使用现有 CPU ref + CUDA selftest fixture，保持 exact mask 与独立行，覆盖：

- 可见上下文 0..3 tail、2051/2052（定义全部可见块刚好达到/超过512）、4095/4096/4097、8K/32K/64K/128K/204800；分块末尾、同分 tie、重复、越界、padding、半个 block、源跨界和恢复。不要去掉原 indexer 的 causal mask。
- width 1/2/4/8、8 rows across 1/2/3 sessions、不同 base/slot_generation，局部 overlap 统计、head-to-KV-group mapping；禁止 cross-session aliases。保持现有 ninth row 的路由规则，不重开 C3b。
- greedy 同新 target 的 plain/spec canonical output 核对，采样按本项目已验收 exact-distribution 合同；切换前后不同目标不要求逐 token identical，但 FLAG OFF 必须与旧路径同 identity/schedule bitwise 一致。
- draft 仍使用现有 Q6 T3 baseline，先验质量时关闭草稿，有效后再开并报告 accepted tokens/round、propose/verify/rollback；不把新 target 的 draft 验证正确性当它与原 target 质量无差别。v513 的 draft reset 修复必须独立归因，不将修复/合并变化当 QH 收益。
- accepted=0/1/k−1/k、EOS/stop、rewind、取消、HTTP streaming、断连，parking/restore、copy failure、显存耗尽、安全 fallback，跨 4-token 未完成 index block 的 raw tail 恢复和后继 logits。当前新版 [state.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/state.rs#L65-L86) 持久状态包括 GDN/SSM conv、PLE conv 与 token history、草稿 context ring、QSA raw tail；[checkpoint_on](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/state.rs#L606-L614) 与 unpark 的边界明确拒绝 loop / native MTP / open transaction 等，不允许为新实验放宽。
- 在 OFF 状态执行现有 cargo test/fmt/clippy/SM89 selftest/HTTP 已登记合同；现场查最新的有效 test command 与 preset，不虚构已通过结果。ON 独立模型身份做新鲜 cache，不能读之前不同 policy 的 cached state 以节省测试时间。
- production 若未来获批准采用，应先灰度固定版本和 model identity，单独服务端口，保留原已部署 v512/后续实际生产 baseline 与配置。关闭新 feature、丢弃实验 cache 并重启回原路径；绝不尝试把新 writer/selector 的 state 恢复到旧目标当无损 rollback。

## 6. 两篇论文的共同机制：KV 内容与候选位置切忌混淆

论文 A [Appendix E.2/Table E.8](https://arxiv.org/html/2612.41143v1#A5.SS2) 在 Ouro 1.4B ARC（n=1,165，k=16 + 最近 16 条）固定 native query 时，先换 KV 内容、再换索引分别改变 178/20 个首选；反向次序为 15/175。它们是发生改变的计数，不是准确率百分点；不同次序的两步计数也不能简单加和。这正是两个研究方向能共用一套**机制诊断**的地方，而不是共同上生产。

把状态内容 C 和选择 S 分离。对同一 fixed query、position、scale 和因果可见域：

|  | 原选择 S0 | 候选选择 S1 |
|---|---|---|
| 原内容 C0 | M00 native | M01 isolated selection |
| 候选内容 C1 | M10 isolated content | M11 joint |

- 首先冻结真实 query，求四臂局部误差，再允许 query 由自己的历史/上游层重新产生，重复计算。固定 query 的差异仅代表局部干预。
- 若同一模型族中跨遍数据结构不同，只研究显式存在/有效的映射；若 prefix 策略或 checkpoint 已变化，非对角线只能离线诊断，不进入 cache key 或 state reuse。
- 每个 world 保存原组合轨迹及两个交换次序、paired logits/目标概率/正确率、head mass、具体来源块、选择被迫淘汰的候选及 travel path。不要用 topk Jaccard 作为唯一结论（即使 Jaccard 改变大，任务可能完全相同）。
- 同样适用 C32 的 V0/V1 写者/读者四臂。NLL 的写入平均主效应 0.5×[(M10−M00)+(M11−M01)]、读出平均主效应 0.5×[(M01−M00)+(M11−M10)]，两者算术和等于 M11−M00；另报交互 M11−M10−M01+M00。**这是均衡统计分解而非证明机制相互独立**。对成功率另算同样式、使用相应符号。
- 两个方向的模型各不同；不要求 Inkling 使用 QSA 或 Qwen4 立即增加 loop。统一的是实验记录和统计、因果隔离，而不是共享 kernel 或缓存格式。

## 7. 实验台账、预算、数据与验收模板

### 7.1 共享记录约定（独立新增 ledger 研究目录）

建议每阶段只提交最小 artifact，不覆盖原始台账。正式执行前锁定：

| 文件 | 内容 |
|---|---|
| manifest.json | engine SHA/build hash/ledger SHA, checkpoint/quant/adapter/draft SHA, preset, GPU+driver/clock, tokenizer, context, seed, schema/fixture SHA, feature flag/policy |
| contract.json | 问题、可证伪假设、primary endpoint、最强对照、样本数、CI、停止门、预算、失败纳入办法 |
| fixtures.jsonl | world_id、split、task_family、prompt_seed、exact token positions、source block/mask、oracle version；合成/公开数据 |
| rows.jsonl | trial/pair_id、writer/reader/selector、cache_identity、query_layer/pass/head/group/position、native/candidate IDs、局部与最终指标、accept/reject counts、state validity |
| timings.jsonl | prefill/append/TTFT/ITL/decode/verify/rollback/copy/queue、GPU wall millis、raw bytes/peak、warmup/cold、真实失败成本 |
| verdict.md/json | 测量结果与作者结果分列；GO / HOLD / INCONCLUSIVE / NO_GO 以及实际 run receipts，记录所有遗漏/跳过的分母 |

仅用新合成/公开任务；现有 private Pi/Codex logs 不访问，不需要用户数据才能验证机制。存量公开指标只用台账汇总。版本冻结后的样本/阈值不得因成绩不佳修改；若改必须新合同、新 split、报告偏离。任何使用人工 gold 源的位置 oracle 都不进入线上 evaluate / training；测试选择头必须独立 dev。

### 7.2 工时顺序与硬件窗口（估计，不是已完成）

| 阶段 | 依赖 | 最少计划 | 停止/产物 |
|---|---|---|---|
| LW00 & QH00 的数据/CPU | 无 | 优先 CPU；两个任务可并行但各自独立 | oracle+负控、数据生成和 manifests，冻结后约半天到一天 |
| LW01 pilot（容量线） | CPU pass，真实容量需求、合法 A4/A1 资产和独立 GPU window | 先 8K/短样本，1 模型→2 模型按需求扩；所有对照顺序执行 | 若无机制效应，把负结果留存；不自动扩长或重开 R17 |
| QH00 gold/sham pilot | CPU fixture+原生 probe，授权 GPU window | 8K/64K，不用大规模全注意力 | 若不定位来源 miss 或无法救真实任务，不扩 D2 |
| LW03 C32 机制 | C32 P0 identity + 独立 pilot | 同 R2 四臂，先参考模型再引擎 | 不影响 C32 主 H1–H4、不得占用已排主实验时段 |
| QH01 | QH00 阳性 | 只标记少量 query/layer，必要时 128/200K | 真内容头稳定信号且候选池召回，才进 QH02 |
| LW02 / QH02 | 对应机制验证、容量或真实质量收益 | 隔离实现、默认关；逐阶段独立 PR/验收（需另行授权） | 任何回滚/质量/性能门失效即停止 |

不能从 freeze 的计划直接推测耗时，GPU 先用 8K 标准 pilot 记录单格成本和显存，再计算 budget。如果只有 1 张 4090 且是 production，禁止 GPU 研究并发；用户目前未批准停产/部署。没有 GPU 独立窗口，仍可完成全部 CPU 夹具和合成任务预注册，正式报告为未执行。

### 7.3 统计与效率

- 按 world 配对重采样，10,000 次 bootstrap 固定 seed；多个 token/头、同 prompt 的多次输出不是独立样本。有多域、多个臂及阈值，主假设先锁；正式确认性比较使用 Holm 或明确固定顺序；探索性结果标记。不使用调参 dev 报显著性。
- 质量为完整任务成功率，另报逐 token copy accuracy、NLL、KL、target mass、correct margin、局部因果效应；不要用 proxy 替代任务成功。adversarial copy、变量追踪、长多轮工具、长回答分别统计。
- 纯性能用相同 frozen target 与路径，几何或配对 ratio、median/P95、采样 seed、输出 tokens、accepted/round 及失败分母。两臂输出长度不同时，report model tokens 和 failure-inclusive seconds/success（所有尝试耗时和÷成功数；0成功为∞）；多会话另外报总完成 makespan/success 与主会话尾延迟，不能把重叠时间相加当真实 GPU 时间。
- 同目标比较 cold/warm/evict、prompt/decode/spec、1/2/4/8 rows 的合法 schedule；不同语义比较先通过质量门。对比最强当前可用的 baseline，不得为了展示提升弱化 DFlash2 或扩大基线负担。
- 无法达到目标样本量时清楚标为 INCONCLUSIVE，不以 CI 包零当等效。通过探索门不等于部署门，不以更好的局部 NLL/头质量替代整模型。

## 8. 交给后续 agent 的最简启动任务

1. **LW agent**：读取两处固定 ledger 研究条目（R4/R9/R17）和 Inkling visit/slot/conv/LS 源码，在隔离 worktree 写 LW00 toy oracle、三类 writer 及兼容性负控；优先准备 LW03 的 C32 同 R2 四臂，R4 容量线不擅自重开；列出实际可复用 source paths 与当前 checkpoint 资产是否具备；GPU 只规划，不执行。先输出 contract、CPU tests、显存模型、独立 C32 机制协议。
2. **QH agent**：以已存在 q4_needle + q4_kept_recall 为底座，生成匿名高干扰块复制 pair、gold/sham fixture、评测和完整负控，固定 head/group 数学口径；给出指定查询的探针代码定位和 CPU oracle。不得修改 production selector。实际 GPU 需要单独批准；先有真实失败的因果证据再讨论 kernel。
3. 研究负责人拿到两份 CPU receipts 后只决定各自下一阶段是否 GO；不做两篇论文的“大整合 kernel”，不动正在执行的 C32 或 kernel 主线。

## 9. 源码借鉴与许可边界

- [ElementQi/looped-kv @ d6c022a](https://github.com/ElementQi/looped-kv/tree/d6c022a6f275657ca811d7eec72b215e9012cec2) 公布 [MIT license](https://github.com/ElementQi/looped-kv/blob/d6c022a6f275657ca811d7eec72b215e9012cec2/LICENSE)；原论文 CC BY 4.0。更值得读的是 [writer_key 的限制和块链身份](https://github.com/ElementQi/looped-kv/blob/d6c022a6f275657ca811d7eec72b215e9012cec2/src/looped_kv/policy.py#L69-L91)、[Replay.score 对未保存源的拒绝](https://github.com/ElementQi/looped-kv/blob/d6c022a6f275657ca811d7eec72b215e9012cec2/src/looped_kv/ouro.py#L143-L175)、[RTR-RO 额外遍包含 self 读取 terminal 行的语义](https://github.com/ElementQi/looped-kv/blob/d6c022a6f275657ca811d7eec72b215e9012cec2/src/looped_kv/serving/rtr.py#L21-L34)。可借鉴 CPU 枚举、负控、显式 reader/writer 协议而非运行时实现。MIT 允许依规定复用，但要保留版权/许可及溯源；外部依赖、模型权重和数据受各自条款。
- 论文 B CC BY 4.0；本次未发现可核的对应公开代码仓库和独立代码许可。复现其设计使用独立写成的 fixture、数学 oracle、实验协议，并引用论文；不推定第三方 CUDA 内核可复制。
- 本引擎已有治理规范：研究 flag 默认关闭、未知变量 fail start、真实预设冻结；当前生产 / 研究快照区别必须保留。新文件建议名仅作为隔离研究合同，执行者须再次核对项目实际目录、已有工具和 AGENTS.md，不自动把本文件当作改生产的批准。

## 10. 总结：两项真正值得做的事情

第一，给 C32 增加同一 R2 模型的写者×读者四臂，增加其机制解释的可信度，而不是引入更多 loop 或强行跨深度共享。在已有 R4 容量任务中吸收 Native / Local / Own 的反馈归因方法，只在真实容量线的重开条件成立后才测试共享。第二，给 Qwen4 长上下文测试增加真实来源块的 gold/sham 等预算因果对照，确认是否存在共享索引漏复制头的问题。若证实，再做少量候选重排，而不是直接为 16 个 Q head 建独立大索引。这两项优先可在原有研究框架内准备，质量优先，不改变当前生产目标或主实验计划。

调研采用 2 个独立 Astra 6.2 Max 子代理，分别完成论文 A 与论文 B 的原文/源码/台账证据审计，由主代理核对、整合。本文中所有作者实测、历史本地测量、硬件算术上界、未来实验门均分别标注；没有执行 GPU、下载权重、改动项目或生产配置。
