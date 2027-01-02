# Rootstock-1B × CART：面向 RTX 4090 的循环模型训练、有效计算与质量门控探索方案

> 版本：2027-01-01 · 独立研究设计 v1.0  
> 对象：Astral / inkling-4090-engine、CodexGame 实验台账、Qwen4-35B-A3B 与 Inkling-2-Mini  
> 状态：**研究方案，全部新增实验 NOT_RUN**。不修改生产代码、权重、部署配置或历史实验结论，不启动训练、不申请云 GPU。  
> 证据基线：本次两路 Astra 6.2 Max 原文及台账审计；本地历史结果以 2027-01-01 已核查的提交为准，而非线上部署证明。

## 1. 执行摘要与工作包

这次研究的真正价值不是另训练一个通用 1B 模型，而是把小预算实验设计得更有鉴别力：分离「额外计算有没有被使用」「使用后能否解决真实任务」「收益是否抵销额外计算成本」。Rootstock 的扩深及 CART 的固定锚循环提供了互补的实验参考。针对当前 Qwen4/Inkling，优先在现有轨迹上验证，不污染已经结案的 C32 与低收益草稿实验。

| ID | 方向 | 产出 | 优先级/前置条件 |
|---|---|---|---|
| RS-01 | Agent 语义验收、奖励与数据泄漏审计 | 可独立复判的执行回执及独立测试集 | P0，CPU 离线 |
| RS-02 | 循环计算旁路与因果有效性 | 同检查点正/反事实回放，计算—质量曲线 | P0，先已有轨迹；新 GPU 验证另批 |
| RS-03 | 恒等初始化逐轮残差适配器 | 小模型控制实验、可恢复训练、逐轮行为差异 | P1，仅 RS-02 出现可复现缺口 |
| RS-04 | CART 固定上下文锚及循环训练分布 | 相同数据/预算下的固定锚与独立 KV 对照 | P1，独立小模型技术储备 |
| RS-05 | 草稿器任务分布与训练目标 | xhigh 真轨迹的边际有效提交率；训练前成本上界 | P1，须超过现有同路线约 1.4% 收益 |
| RS-06 | 单卡训练工具链与可复现实验基础 | 可续跑、小步预算、混合精度和保护门 | P1，依附获准训练项目，不独立开大训练 |
| RS-07 | 真实任务最终验收与上线边界 | 配对质量、秒/成功任务、显存/并发、可回滚 | P0，任何候选必须通过 |

**建议执行次序：RS-01 → RS-02 → 以证据选择 RS-03 或 RS-05；RS-04 保留为原生循环模型独立研究线。** RS-06 提供工具，不代表批准 GPU 时间。RS-07 是所有候选共同门槛。

## 2. 外部证据、可复现范围和限制

### 2.1 Rootstock 的真实规模与成本

来源：[论文 v1](https://arxiv.org/html/2612.45579v1)，§2–6，特别是图 4 和表 1/2；[PDF](https://arxiv.org/pdf/2612.45579)。2026-12-28 提交、独立研究者 Chad A. Capps。

- 3090 24GB、Windows 11、未使用 torch.compile；BF16 autocast、FP32 master、分块 CE、按需 activation checkpointing。
- 681M：24 层；1.084B：40 层。宽度1536，SwiGLU中间维4096，12 Q / 4 KV heads、head dim128，RMSNorm、QK norm、RoPE、共享输入输出词嵌入。
- 自训字节级 BPE 50,304 词表，16 个预留符号中尚有 7 个未使用。与 Qwen4、Inkling 的 token ID/聊天模板不同。
- 39.85B token 训练小模型，再接 6.8B token 扩深训练，最终约 46.61B token；未把废弃训练 token 当作最终模型有效数据。
- 公开模型 [Base](https://huggingface.co/ccapps42/Rootstock-1B/tree/97d6e56b4a3507060f092b8a9004f239ca707051)、[Chat](https://huggingface.co/ccapps42/Rootstock-1B-chat/tree/ec16f9da45f3745378c844cad04e5fc35a603321)，Apache-2.0，约 1,084,034,560 参数，单个 BF16 safetensors 约 2.019 GiB。HF config 采用 Qwen3ForCausalLM 布局，不代表复用 Qwen3 权重。未核实完整 Rootstock 训练源码、681M 中间 checkpoint 或全部语料可下载；不把同作者 CART 的训练代码当作 Rootstock 源码。

| 图4阶段 | GPU小时 | 说明 |
|---|---:|---|
| 681M预训练 | 1726 | 最大成本 |
| 扩至1.084B | 687 | 含41小时算子探测 |
| SFT | 55 | 多轮试验合计 |
| RL | 56 | 包括失败 |
| 教师合成数据 | 45 | Qwen3-8B 本地生成 |
| 评测 | 98 | 非训练 |
| 丢失/重复 | 21 | 失败、意外重启等 |
| 作者总数 | **2689** | 分项取整合计2688 |

2689h = 112.04 个全天满载日；实际日历半年。整机24小时测量平均575.8W，外推1548kWh，为保守上估，并不是每一阶段逐时电表读数。论文估算模型计算量2.82e20 FLOPs，训练阶段有效约32 TFLOP/s，不是显卡理论 Tensor Core 峰值。上游 Nemotron-CC、SwallowCode、OpenMathInstruct 的大模型合成成本不计入这张3090；[Base模型卡](https://huggingface.co/ccapps42/Rootstock-1B/blob/97d6e56b4a3507060f092b8a9004f239ca707051/README.md) 标明部分数据由 Mistral NeMo、Qwen3-235B、Llama-3.1-405B 等生成。**从零指权重初始化，不等于原始数据的知识全由3090创造。**

如果4090整体速度假设是3090的1.5/2倍，则仍需1793/1345h（74.7/56.0满载日）；这是比例情景，不是预测或实测。生产服务的占用时间比电费更重要。训练数据如仅按 uint16 存一遍：46.61B×2=93.22GB（86.8GiB），且不含原始文本、预处理、缓存、重复数据、索引和 checkpoint。

### 2.2 扩深后的实际表现

论文 §4.2：在原层4–19之后分别插入一层，复制原层，再令 attention 输出矩阵与 FFN down/output 矩阵为零。在同一输入、数值精度和无随机副作用条件下，新增残差初始贡献为零；原模型函数保持。随后全部权重继续训练。不是循环共享参数，不是把模型无训练地变得更聪明。参数量增长约59.2%；执行层数+66.7%。

| Base 指标（表1） | 681M退火前 | 681M退火后 | 1.084B最终 |
|---|---:|---:|---:|
| HellaSwag | 33.9 | 39.9 | 42.3 |
| ARC-E | 51.0 | 54.2 | 55.7 |
| ARC-C | 26.8 | 29.3 | 28.4 |
| PIQA | 63.4 | 67.2 | 67.9 |
| WinoGrande | 51.8 | 54.1 | 56.4 |
| LAMBADA | 54.2 | 45.5 | 52.4 |
| HumanEval | 11.0 | 16.5 | 13.4 |
| MBPP | 7.0 | 18.0 | 14.2 |
| GSM8K | 0.9 | 26.7 | 1.5 |
| SQuAD可回答题 F1 | 33.4 | 52.5 | 61.2 |

四种生长算子只各筛选200步，PPL差异<0.5%；不能据此称零输出初始化在长训练最优。训练2000步时移除新增层，PPL上升6.7%，证明新层影响了当前预测分布，但不证明净任务收益。衰减阶段同时改变语料与上下文长度，数学语料在扩深阶段退出，因果不能隔离。匹配 token 数超过 Pythia/OLMo 八项并非八项都有统计显著性，也没有等数据/等算力对照。

### 2.3 RL、数据与能力边界

| Chat（表2；贪心，同表可比） | Rootstock SFT | Rootstock RL | Qwen2.5-1.5B Instruct |
|---|---:|---:|---:|
| BFCL 简单/实时简单子集 | 70.5 | 71.1 | 78.3 |
| IFEval | 51.9 | 54.3 | 42.0 |
| IFBench | 6.7 | 6.7 | 17.0 |
| HumanEval | 16.5 | 18.3 | 52.4 |
| MBPP | 20.0 | 19.4 | 42.4 |
| GSM8K | 17.4 | 19.1 | 65.9 |
| SQuAD可回答题F1 | 75.2 | 74.7 | 77.7 |

最终 SFT2b 一轮 324,591 样例，输入149.3M token、监督57.9M token，只在 assistant 部分计算损失；工具调用103,338、约束58,227、代码与工具任务等。混合数据改变会影响其他能力，IFEval与IFBench差距表明同类型训练约束可能掩盖 OOD 不足。最终采用50步 GRPO pilot；8 samples/task、KL penalty .02、去掉组标准差归一化、常数长度归一、截断样本不入损失。受限Python agent评测81.0%→88.9%（34题得、9题失），但不是一般软件工程能力。

- 早期 create 检查只要求运行且回答复述输出，44个通过者实际6个符合规格。
- 单任务RL曾在100步看似提升，约180步开始崩塌，247步终止。
- 另一变体165步KL>.05才停；50步时BFCL相对下降11.6%，已出现工具拒用问题。KL不是功能正确率的替代。
- 100个有奖励的数学样本人工核查，11个推理错误但答案正确（Wilson约6–19%）；均具有正优势值。不能断言 RL 增加了该比例，缺 SFT 对照。
- 单seed、用报告测试集选七个候选，代码预训练污染未完整核查；仅英语和Python，不是生产安全模型。不可把训练方法的成功归因于某个数据源，也不把其质量直接与现行Qwen4 xhigh比较。

### 2.4 同作者 CART：直接相关但独立研究

[论文 v2](https://arxiv.org/html/2606.01495v2)；[代码固定提交](https://github.com/ccapps42/CART/tree/6e49d99436abad50e450c1169481b4f865c3f73e)；MIT代码、CC BY 4.0论文及结果库（各自许可遵守）。不是Rootstock的代码/权重继承。

CART 将 context encoding 与 iterative refinement 分开：Prelude先编码固定上下文，Core共享权重循环，利用 MLA cross-attention 从不随循环重算的锚点KV读取；LTI保持门、loop index embedding、最近三轮隐藏态的超连接；Coda生成结果。固定锚注意力仍为因果注意力，不能让当前位置访问未来 token。

| 实验 | 设计或观察 |
|---|---|
| Stage1 | RTX3050；64组，约49M tokens、3000步、单seed，序列512 |
| Stage2 | RTX3090；36组，约1B tokens/组、30500步、3 seeds，序列1024 |
| d=1024最佳R6 | Wiki PPL 20.35；7层Dense 20.13 / 12层Dense 18.32 |
| 循环共享权重消融 | 解共享 core 的 Wiki PPL 改善约5.6%，代价是新增独立权重 |
| 固定KV消融 | 重算KV与固定锚差值在seed波动内 |
| 门控、LIE、超连接 | 单独去除均未显示明显PPL收益 |
| 训练时间尺度 | 早期循环次数排名在长训练时反转；d≥512的最终最佳R=6 |

论文标称参数匹配，但表内 d=1024 的存储/等效参数口径与部分消融段落不一致；实际采用代码计算唯一参数、有效执行 FLOPs，并保留原文的PPL数据作为方向参考，不复写为精确等参的质量结论。没有配对Dense下游编程/Agent能力数据。

| 同一 R6 权重，推理 R（表12） | LAMBADA正确率 | PIQA |
|---|---:|---:|
| 4 | 18.01% | 56.64% |
| 6 | 23.04% | 58.11% |
| 8 | 22.12% | 57.83% |
| 16 | 18.55% | 56.20% |

推理次数超出训练范围未带来提升。与 Inkling/Qwen4 的失败可形成独立反例，但不能推出所有循环模型或所有任务都无收益。固定上下文锚的意义是减少循环依赖和为训练特定模型提供稳定上下文，而不是对既有多层 KV 任意复制。

## 3. 与现有引擎及台账对照

快照： [引擎 main 7e6a0ec](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201)；[台账 f8c5f347 / v3.0.563](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger)。RTX4090 24GiB SM89、Xeon Silver4216、62.5GiB可用RAM；PCIe Gen3×16 H2D pinned约8.1GB/s。部署实际二进制与main可能不同，执行前重读生产版本，但此方案不改部署。

| 已有结果 | 含义 | 本次增量 |
|---|---|---|
| Inkling原生R3 24物理层/48 visits；分visit KV及卷积状态 | 权重共享不等同状态共享 | 同权重检查点因果旁路，不破坏visit状态 |
| C32整题48题：R2 0/48/939.96s，R2+C32 7/48/442.02s，R3 48/48/142.81s | R2+C32每成功≈63.15s，R3≈2.98s；约21.2倍更慢 | 保留既有结果，证明新增分支使用≠任务有效 |
| [短核心方向3](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/inkling/Colab_A100_Loop_Exploration_20261224/README.md#L17-L21)：Qwen3.5-2B zero tanh(alpha_merge) 120步仍0.0173–0.0203，已设计α_init=.55对照；原峰值31.97GiB | 零标量门梯度/激活问题与零输出矩阵不同；当前4090不能按旧设置直接运行 | 在已有开门臂加入同 checkpoint bypass/正负对照；无新旧对照证据不重开 |
| T58：A1 R1/R2一致性70.43/75.91%、KL .7058/.4823；A4早停差错1.03%略超1%门，teacher-forced偏乐观 | 仅局部分类/置信度不足以保证全题 | 新训练模型的不同R、不同难度全题配对；不单纯调阈值 |
| R17 last-loop复制 KL 0.0280/.0621/.0636（8K/32K/130944） | 现成Inkling状态复制不等于原生固定锚训练 | CART只在独立小规模原生训练比较；现行KV不变 |
| [Qwen4草稿适配](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_draft_hc_20261229/README.md#L6-L18)：845轮/3322候选；同轮Q6与训练实现每轮token差0.36%，完整精度0.45%；校正泛化0.92%、契约收益约1.4% | 既有T3全anchor+累积前缀训练；同路线低于3% | 仅新增真实xhigh分布和候选接纳/成本目标可先离线验证 |
| M4c 371/371请求、478合法工具调用、8/12整题 | 格式和内容失败不能按基础设施成功掩盖 | 语义复判与保留集、独立文件运行结果 |
| v518 TaskBench 55题×5，249/275，模型28.7s、端到端86.7s/成功（high，不是xhigh） | token/s 并非最终目标 | 以本服务任务秒/成功率为主，重新测xhigh，不改历史 |
| Z10两会话342064 token的idle余量531MiB、floor448MiB（83MiB margin）；长稳态未验收 | 新草稿常驻不能用早期4GB余量规则推断 | 运行态逐份额预算；不得侵占真实并发或改变已冻结质量门 |

核心约束：生产目标仍是原权重/现行量化、完整上下文、真1主2子会话与xhigh，质量第一。训练原型可以不同，但原型成功不等于替换主模型。C32历史状态保持结案，现有队列优先Qwen4再Inkling，禁止未经批准占用GPU。

## 4. RS-01：语义验收、数据治理和奖励审计（P0）

### 4.1 先做可独立复查的离线工具

输入为已有运行的 prompt、长会话快照/轨迹、调用参数、工具结果、目标文件前后差异、测试结果、最终消息、timeout/异常、模型版本。若既有记录缺不可补字段，标记 UNKNOWN 而不是默认成功。含个人/业务数据的日志只在授权环境使用；外部可公开训练集需单独审查授权、许可与秘密过滤。禁止将用户真实私有仓库直接上传到外部教师或训练平台。

提议在独立研究目录内编写（路径规划非已存在）：

- `research/rootstock_audit/manifest.json`：输入来源、许可、SHA256、模型/二进制/模板/量化哈希、日志schema。
- `make_cases.py`：从已批准的日志提取与匿名化，按任务族、仓库、起始会话、工具签名分组。
- `semantic_verify.py`：解析调用及参数、独立隐藏测试、文件树断言、输出契约。
- `score_paired.py`：配对成功率/损失题目、单位成功墙钟、P50/P90/P95、按类别失败率。
- `replay_receipts.jsonl`：每条证据及拒绝原因，不覆盖原实验台账。

首批选择已有M4c/TaskBench回执，明确拆开 false-positive 和 false-negative（例如内容正确但多余结束语 vs 内容本身错误）。记录四层：请求传输→工具参数→实际副作用/文件→用户任务完成。对脚本类任务用事先固定的隐藏测试，不允许模型自写验收规则后给自己打分；输出字符串正确或成功退出不够。工具名称近似、参数缺失、可选项、错误类型和边界条件生成反例。

### 4.2 划分与数据配比

建议按项目/仓库/同一模板家族分组切分 60%训练、20%开发、20%最终保留，按难度与工具类型分层；实际样本不足时优先保留完整独立 task families，不硬切比例。对历史teacher token数据做近似重复排查：规范化文本与工具schema哈希、10-gram overlap、仓库/题族ID；不同变体不能跨split。去重应以用户合法数据范围为边界，不能因匿名化破坏实际上下文。

优先复用现有任务；新构造的验证题含：复杂修改、多文件跨会话恢复、测试失败重试、工具返回恶意指令/过时结果、未知函数、格式陷阱、数学/代码正确性。教师轨迹从原生R3或同一现行Qwen4 target获取，标记教师失败，不将其当金标签。

训练候选约束：数据按 assistant、工具调用及 receipt 的实际角色模板序列化，只对应该预测的目标位置加 loss mask。禁止让模型将工具结果当自己生成答案的标签。质量门过后才考虑在线RL；优先SFT/离线监督。若做奖励学习，至少区分有效工具调用、真实任务完成、正确回滚、预算约束、错误/幻觉；仅奖励完成测试、答案数字、JSON合法会导致 reward hacking。

### 4.3 成功门

先人工双盲复核至少 50 个分层记录（建议覆盖通过、失败、超时及看似通过的反例）；对争议重新执行隔离测试。对既有报告只新增审计列，不修改原有 PASS/NO_GO。验证器必须能拒绝所有预设故障注入；保留集不参与迭代或筛选。交付语义错误分类、任务/仓库级分层指标和可复查证据，而不是给出虚假的全量准确率。

## 5. RS-02：新增计算的因果旁路与有效性（P0）

### 5.1 两个独立问题

A：新增分支是否参与了计算？B：参与计算是否改善目标任务、质量或成本？不能用 PPL 变化代替 B。

对同一 checkpoint、固定输入/模板、固定采样种子与精度，定义并缓存原生 R3、候选R2及R2+adapt 的隐状态/logits。首先 teacher-forced：仅评价同一 reference prefix，便于严格比对。随后独立 free-running 整题：不强制生成相同token，确保模型自己完成，测试真正任务语义。对于不同R或旁路，缓存键须包含循环策略、配置哈希和状态布局，不能共享不同 target 的KV。

| 臂 | 干预 | 目标 |
|---|---|---|
| A | 原生目标，固定R3 | 能力基线 |
| B | 候选原始较浅R（固定R2等） | 无新增分支的基线 |
| C | 候选完整新增分支 | 训练/探索臂 |
| D | 同C checkpoint仅将新增 branch additive output置零 | 隔离新增计算是否有用 |
| E | 同C、同大小的随机方向/置换/错位状态对照（独立实验） | 判断是否只是任意扰动带来差异 |
| F | 同C等参数但非共享或逐轮参数对照（小模型） | 分离共享权重限制与容量差异 |

D 是测试干预非产品策略。若旁路修改 target 的 recurrent/KV state，必须从同一输入重新构建并运行所有完整逻辑 visit，不允许只置零新状态却读之前生成的缓存。冻结同一R和算子类型的其他条件。E改写的是探索副本的模型激活，不污染实际会话。

### 5.2 记录与判断

逐 token/逐 visit 的 CE、KL(P_teacher||P_candidate)、top1、topk、margin、normalized residual norm ||Δh||/(||h||+ε)、cosine、异常NaN/Inf；区分 first divergence 和后续扩散。用难度分桶、原生R3 teacher置信和实际任务通过率分层。禁止拿同一长序列的几万token当几万个独立样本，置信区间按题/会话配对 bootstrap。

如果 C与D差异明显，但 C相较 B 的真实任务没有 improvement，则新分支只参与无效计算；如果 C与D几乎相同且参数/分支激活范数接近零，检查梯度和初始化。若C较B改善、D消融退化、E随机干预无法复现，才有方向性证据。对现有最终失败的C32，仅使用原日志作为历史负对照；没有新训练和预注册假设，不重新跑GPU。

### 5.3 可证伪的通过条件

建议预注册开发阈值：独立保留集上 C/D 方向一致的 CE/PPL 差至少1%（是筛查线而非通用质量线），95%配对区间排除0；真实任务成功率改善并非仅格式修复；C相对A的质量和秒/成功任务满足第9章。≥3随机种子的训练性结论，至少报告每seed数据及失败。若只是PPL变化，则止于研究结论、不能进入运行时集成。

## 6. RS-03：恒等初始化的逐轮残差适配器（有条件 P1）

### 6.1 设计原理

Rootstock 独立扩层：y=x+W_o·A(x)+W_d·MLP(x)，新增分支的 W_o/W_d=0，初始残差为零。下一阶段 W_o 等可获得梯度，上游参数初期梯度可能较小或为零，随后逐步打开。这与已有 tanh(alpha) 标量乘整个分支不同；不可以两侧低秩矩阵全零初始化，否则易阻断学习。

探索原生共享循环 core Fθ、逐轮小适配器：

```text
h_(r+1) = F_theta(h_r, context/state_r) + Δ_r(h_r)
Δ_r(h) = B_r * A_r * norm(h)
init A_r = small random; B_r = 0
```

也可实现为已有残差投影的 LoRA：W_eff,r=W_shared+B_rA_r。第一阶段冻结生产基座及目标状态逻辑，只训 A/B，尽量保持原模型在固定 R3 的初始输出。这里的表达式是候选新研究设计，不是Rootstock/CART现成实现。

- 先检查原生 Inkling physical layer/visit mapping；相同 weight layer 的各visit必须有独立的适配器身份与正确状态归属。模型参数可以共享，循环KV/GDN/短卷积状态不应错误共享。
- 优先选择少量线性投影作为实验位置，逐层位置需由RS-02诊断，而不是盲目遍历全部权重。仅在PyTorch训练原型验证；C++/Rust/CUDA runtime 集成待质量通过。
- 在生命周期初始严格测试固定R3 forward：输出、状态shape和 cache key 不变。对 BF16/量化实际容差由原baseline固定，不能声明浮点顺序不同仍 bit-exact；真正 lossless 路径则必须按原合同验收。
- 适配器导出单独 tensor/manifest，严禁直接在原量化文件中重写专家。若未来合并回量化权重，须另验量化后质量和状态行为。

### 6.2 最小矩阵

| 臂 | 初始化 | 训练参数/预算 |
|---|---|---|
| C0 | 无新增 | 原生小模型/原生完整R，等数据对照 |
| C1 | 同已有实验的零标量门 | 只在已有checkpoint或有真实必要时用作负对照，不重跑整条历史 |
| C2 | A随机+B零 | 每轮独立低秩残差，冻结base |
| C3 | 已设计α=.55开门臂 | 复用短核心旧方案，不发明第二遍 |
| C4 | 相同适配器容量、各轮共享 | 分离逐轮专门化和额外参数效应 |
| C5 | R训练分布 | 和C2相同预算，按预注册分布训练R，例如R2/R3为主；R1或R>3须明示覆盖、不能外推 |

先小模型做初始化和90/200/500步检查（步数为建议预算，实际以 packed tokens、训练 FLOPs 对齐）；只保留训练稳定且RS-02有新增计算证据的两臂进入较长训练。对固定R训练 vs variable-R 训练，必须用相同训练总token和估计有效FLOPs作两套匹配，报告两个口径，不用相同step偷换计算量。

Loss候选, 用于匹配同一teacher的 token/vocab：

```text
L = L_CE + λ_KL * KL(p_teacher || p_student)
    + λ_h * normalized_hidden_loss (仅对应层和visit)
```

隐藏态蒸馏需要相同表示语义/对齐映射，不能直接比较不同深度无关层。先λ_h=0基线、再决策是否加入。避免硬性使每轮hidden相同而损害逐步计算。记录每轮Δh及梯度、适配器范数/训练消息；固定R3教师真实生成和teacher-forced分开。若未来加早停头，须以真实后续任务收益和校准风险的holdout另验，不能以置信度推断因果正确性。

### 6.3 运行/显存

单方 rank-r 线性适配器参数 r(d_in+d_out)；多个投影、visits相加。例：宽度1536，rank8，单个1536×1536投影24,576参数，BF16约48KiB；这只是示意，实际Inkling/Qwen4 shape从训练权重读取。训练显存需加梯度、优化器、master、activation、工作区，而非只看LoRA权重。原短核心峰值31.97GiB，需降低microbatch/seq、重新checkpointing测峰值；禁止承诺24GB可直接训练。原型与生产模型不能同时占用同一GPU而破坏服务；先独立训练窗口审批。

## 7. RS-04：固定上下文锚及训练—推理循环分布（技术储备）

目的：借 CART 的「上下文表示只编码一次，循环 core 自己更新隐藏态」验证哪些依赖可以从结构上避免重算，不把此方向当作现有Qwen4/Inkling KV压缩补丁。生产模型原生 attention/KV路径保持原状。

```text
tokens, positions -> Prelude -> E_context
E_context -> K*, V* (causal, cache identity fixed)
h0 = transform(E_context)
repeat r=1..R:
    h = Core_shared(h, Q(h), K*, V*, loop_id=r)
Coda(h) -> logits
```

拟建小尺度同 tokenizer 比较：A 原生Dense；B 共享core、每轮独立K/V；C 共享core、固定锚 K/V；D C+按训练循环数分布；E B+同分布。若需门控，每个独立消融 LTI gate、cycle embedding、hyperconnection，而非将所有组件一次叠加。配置参数数与有效计算FLOPs分开记录；必须保有两组公平比较：等参数和等有效计算，另报等时间。最小128–256M只是建议scale，先估计实际上限；CART的负结果来自1B token短上下文基础训练，不代表更大或针对推理目标仍然失败。

- 训练数据取共同合法小料集/任务轨迹；不靠更高比例代码数据让C臂看起来更强。
- 测 1/2/3/4/R_train 及一档超出训练范围的R，在训练R族外的表现只作审计；不部署超出训练分布的R。
- 同一序列分别前缀、切块和流式解码，对锚点 cache 做逐位置因果检查；跨不同session、不同R、EOS和spec拒绝后 cache key/state ownership 安全。
- 稳定性检查使用逐轮 hidden norm、差分范数和 Jacobian 局部谱估计（可用 JVP 小样本），单独测 `||h_r-h_(r-1)||` 不等于全局收敛；不能以LTI保持门标量小于1证明整块非线性映射收缩。
- 任务难度梯度：先可严格验证的 graph pointer-chasing（同图/长度/答案分组，答案单token，无显式CoT），再多步代码状态追踪；其后线性probe读取中间节点，再受控激活替换、随机方向阴性对照。必须独立评估干预后的真实后续节点，区分可读出 vs 被使用。

选择门：与最强等预算baseline比较，保留集全题正确率及每成功耗时有净收益；固定锚的KV节省必须含Prelude/Coda状态和全部工作区。训练外多轮下降则记录为训练分布局限，不以更多循环硬推解决。该工作包无需现有生产 runtime 支持。

## 8. RS-05/06：草稿目标与单卡预算模型

### 8.1 草稿探索的前置数学

当前Qwen4已经有DFlash2/DSpark2、查找型草稿、按位置严格验证及采样纠正，多会话合并行。第一轮只做现有真实轨迹的离线反事实分析，不重训通用1B。Rootstock词表50304与现行target不同，8K原生dense、40层GQA，直接作为200K草稿不兼容。其BF16 KV示意40×4×128×2(K/V)×2 bytes=80KiB/token，8K约640MiB；若无验证地扩到200K，仅KV即约15.6GiB。不能当作当前草稿显存替代。

对每次proposal记录：候选token/概率、anchor位置、草稿实际耗时、verify宽度、被接受的连续前缀、实际commit/emit数、纠正/拒绝、EOS、会话与上下文长度。按已提交而非提出/接受原始计数结算，不重复anchor，不把token相同的多个session合并成一次成功。

```text
t_current = sum(T_propose + T_verify + T_commit + T_other) / sum(N_committed)
t_new     = same with candidate proposal/selection
G_model   = 1 - t_new / t_current
```

若仅改变有效前缀长度 p，成本模型可用实测每shape verify时间+新增draft时间估算最大可能gain；拒绝后未来token未知时要用离线teacher回放，标记oracle上界，不能当线上加速。现有训练同一路线1.4%低于3%；只有新数据分布的保留集预测≥3%，且质量/内存/状态条件满足，才考虑1小时级训练pilot。真实端到端收益会受工具等待、排队、prefill影响：若模型时间占比f、加速后模型时间比为q，则理想端到端时间比=1-f(1-q)，必须额外计路由/缓存成本。历史f=28.7/86.7≈33.1%（high），模型时间降10%仅约3.31%总耗时；重新测xhigh。

候选目标仅在上界过关时：保持target tokenizer及anchor合同，原有 cumulative-prefix loss 对照 vs 结合真实xhigh任务轨迹、按完整工具编辑/思考分桶、在训练目标中增加预算内前缀覆盖；保持同模型精度和固定采样规则，任何候选概率不是生产答案。严格投机验证/纠正 RNG 是旧合同，不改以获取跑分。

### 8.2 单卡训练技术组合与阶段

| 技术 | 用途 | 使用原则 |
|---|---|---|
| BF16 autocast + FP32 master | 缓解梯度与更新误差 | 先BF16 reference；别将4090推理INT4权重误认为可无损训练 |
| Muon / 8-bit AdamW | 矩阵和其他参数的分组优化 | 同数据/预算与成熟 AdamW/LoRA optimizer 对照；矩阵正交化工作区计峰值 |
| Chunked CE | 避免大词表全激活峰值 | 对全CE的小样本进行 loss/gradient 一致性测试；分块仍需全词表稳定logsumexp |
| Activation checkpoint | 用额外重算降低显存 | 计入实际forward/backward时间；长序列不能简单线性估算注意力 |
| EMA | 备选checkpoint平滑 | EMA shadow占内存；与raw权重独立比较，不默认EMA全任务更优 |
| warmup/stable/decay | 分阶段收敛 | 固定数据mix的有/无decay对照；同时换data会混淆结论 |
| checkpoint+resume | 降低单卡中断损失 | 同模型/优化器/EMA/RNG/数据cursor/梯度累积状态、原子保存，恢复后下一个batch和loss一致 |

训练配置先测训练稳态 token/s、单步wall及peak allocated/reserved，区分激活缓存与框架保留。训练成本近似 `F ≈ (6N + 12L d T) × D`（论文模型FLOP估算，D=token数；对共享循环、MoE或LoRA应按有效执行路径重新估计，不能拿存储参数代入）。给出参考：1B dense、仅6N×50M≈3e17 FLOP，假定40TFLOP/s约2.08h，另加 attention、优化器、checkpoint、评测、教师生成。此为算术下界，不是用户GPU实绩。

建议阶段预算上限（每项须等授权，未安排实际任务）：

| 级别 | GPU预算 | 内容/出门条件 |
|---|---:|---|
| L0 | 0 | 离线复判、台账/样本划分、现有日志分析 |
| L1 | 30–60min | 单候选可训练性、初始化、梯度、峰值和resume smoke |
| L2 | 2–6h总额 | 小规模不同初始化/数据目标对照，统一token/FLOP预算 |
| L3 | 12–24h总额 | 仅有证据的两臂+种子复跑，含评测/失败成本 |
| L4 | 额外单独评审 | 全目标训练、长上下文以及多session推理回归 |

不自动从L1升级L2，也不启动此前已经停止的Colab申请。GPU小时、整机能耗（若测得）、数据生成、评测、回滚和恢复分别记账，不隐去失败。每次实验开始前记录当前生产状态，若不满足独立训练窗口则不运行。简单推理显存公式：裸BF16参数2P、FP32 master4P、梯度和优化器状态另加；1.084B FP32 master约4.04GiB、BF16权重约2.02GiB、若EMA FP32再约4.04GiB，训练参数和实际数据结构不同，须以实测为准。

## 9. RS-07：质量第一、多会话、上线门

### 9.1 预注册协议

新的训练候选只能作为独立模型/适配器身份；不替换现行Qwen4权重或prod。每条case同一任务、相同提示、固定工具、相同环境/初始文件，采样条件严格配对，并分解模型生成/排队/工具/停车恢复/评测时间。失败和timeout均计入总wall，不能只算成功样本时长。主指标 `sum(all attempt wall)/n_success`（无成功时∞）。原测试仅 high（或贪心）的不得当xhigh基线。

- 开发集允许选择 checkpoint，最终保留集只在预注册选择后一次验收。训练实验独立 seeds 建议≥3；推理重复以现有55题×5为基础，并补真实xhigh。
- 质量门不只看平均成功：至少比较内容正确、工具调用语义、隐藏测试通过、指令遵循、长上下文检索与恢复、回调安全。门槛0新增严重错误和原用例失败；候选通过率点估计不得下降，95%配对置信下界不低于预注册容忍范围（建议常规任务≤1pp；放宽须用户批准）。样本不足证明1pp时标为未通过统计门，而非声称等价。
- 统计方法：按任务族/会话聚类配对 bootstrap；成功/失败McNemar；报告差异、区间、样本数、超时与删样本规则。稀有故障0/300独立任务的单侧95%上界约1%；重复同任务不能用此独立上界。
- 严格lossless的草稿或runtime工作保持同一 target、相同采样分布、位置RNG及状态合同，bit-exact/严格合同优先于非劣统计；训练适配器改变目标分布，则按非劣任务验证，不能标称无损。

### 9.2 4090推理验收矩阵

| 轴 | 范围 |
|---|---|
| 架构 | 独立Inkling原生R3、候选；Qwen4既有target+既有draft、target+候选draft |
| 上下文 | 8K/32K/128K/204800（候选本身训练/架构支持上限内；小型研究模型仅其原生范围） |
| sampling / task | 贪心用于严格numerical gate；真实xhigh T、top-p与seed按现行合同；工具调用/代码/长链 |
| 会话 | 单序列；主会话+1、+2子代理；不同长度与交错流式；同prefix与独立prefix |
| 状态一致性 | cold/warm、prefill切块边界、草稿全拒/部分接受、EOS、取消、park/unpark、旧/新模型身份隔离 |
| 资源 | GPU allocated/reserved/峰值，host pinned/SSD读写，TTFT p50/p95，流间停顿p95，长稳态 |
| 成本 | 秒/成功任务、输出长度、有效提交/round、prefill、verify、实际队列等待 |

现有两会话 Z10 仅83MiB margin，故新显存不能简单依照早期4GB余量。为每个实验profile冻结真实显存分配，复用原先两个129K histories 的 P90 prefix TTFT≤1.5s 等现行合同；不擅自改pool/牺牲上下文。只有现有模型部署合同允许时才切换。建议新草稿的同配置模型time改善≥3%并且真实任务端到端方向一致；训练改变能力的候选，应追求≥10%秒/成功任务改善而质量不下降，具体最终门槛需在执行前按票据冻结。无需强求每一候选均满足不同用途的相同加速门。

### 9.3 开关、失败与回滚

原型运行独立进程/实验端口/独立cache和模型 manifest，默认关闭；拟议flag名 `RS_BRANCH_ABLATION`、`RS_LOOP_ADAPTER`、`RS_CART_ANCHOR`、`RS_DRAFT_OBJECTIVE` 仅为设计占位，并非已实现或可配置生产。任何失败立即停止候选，不追加新训练预算、不改历史。保存checkpoint、完整logs与失败原因；回到原模型/原cache命名空间，复验单轮与交错多会话；若状态格式改变，不能尝试把候选cache直接交给原模型。在未来授权上线前单独PR、review、CI及独立GPU验收；本次文档不授予上线权限。

## 10. 工作单、验收清单与移交

为减少重复调研，每个 WP 另立实验目录和实验ID，先检查最新台账（含 NO_GO/DEFERRED/已合并）。默认不改变旧实验字段；新实验记录假设、依赖、种子、模型哈希、成本预算、预注册阈值、逐题回执、负结果和决策。若最新台账已经覆盖同一假设，直接链接原回执并关闭本票。

### RS-01（CPU事实审计）
- [ ] RS01-01 固定源码、二进制、量化、模板及日志版本。
- [ ] RS01-02 提取既有轨迹，标注缺失和授权，过滤敏感信息。
- [ ] RS01-03 题族/仓库分组去重并独立划分开发与保留集。
- [ ] RS01-04 隐藏测试与文件语义验证，注入错误参数等阴性例。
- [ ] RS01-05 至少50个分层记录人工复判，不篡改原始得分。
- [ ] RS01-06 输出按任务族、错误类别的配对回执。

### RS-02（因果使用）
- [ ] RS02-01 冻结完整R教师、少轮及新增分支定义。
- [ ] RS02-02 同prefix固定状态语义，检查不同策略不能误用cache。
- [ ] RS02-03 同checkpoint正常/旁路/随机干预对照。
- [ ] RS02-04 区分局部teacher-forced、全题free-running。
- [ ] RS02-05 汇总训练梯度/分支norm与CE、KL、任务成绩。
- [ ] RS02-06 按任务聚类统计区间，依据增量证据决定是否开放RS-03。

### RS-03（适配器训练）
- [ ] RS03-01 检查已存在α=.55实验，禁止重复。
- [ ] RS03-02 确认小模型预算和初始显存峰值。
- [ ] RS03-03 零输出初始化功能等价，排除全零梯度死路。
- [ ] RS03-04 等参数/等有效训练预算比较逐轮与共享适配器。
- [ ] RS03-05 检查阶段性旁路是否改变任务成功而非仅PPL。
- [ ] RS03-06 隔离 checkpoint、模型身份和cache。
- [ ] RS03-07 通过目标质量门再考虑原目标模型适配，另行批准。

### RS-04（固定锚）
- [ ] RS04-01 核实CART参数统计口径，复算unique参数及执行量。
- [ ] RS04-02 同数据baseline、逐轮KV/固定锚最小原型。
- [ ] RS04-03 因果/未来信息泄漏、前缀与切块测试。
- [ ] RS04-04 固定R与variable-R评估，报告训练外R。
- [ ] RS04-05 图遍历与中间状态probe及随机干预对照。
- [ ] RS04-06 等质量/等墙钟/等参数三维权衡，不更改现行KV。

### RS-05（草稿）
- [ ] RS05-01 对齐现有T3回执；区分高与xhigh、已见与未见会话。
- [ ] RS05-02 计算真commit/emit、边际候选代价和verify收益上界。
- [ ] RS05-03 保留集上界≥3%才允许申请加量训练。
- [ ] RS05-04 同训练预算比较原目标与新分布/目标。
- [ ] RS05-05 生产target、严格验证与RNG合同不变。
- [ ] RS05-06 质量、每成功耗时、主+双子显存不退化。

### RS-06/07（基础设施与最终验收）
- [ ] RS06-01 训练数据许可、来源、hash、split可重建。
- [ ] RS06-02 分块CE/梯度对照，checkpoint+resume可重复。
- [ ] RS06-03 GPU峰值、训练token/s、整机成本及失败工作分账。
- [ ] RS06-04 学习率衰减与数据mix分离消融。
- [ ] RS07-01 保留集锁定及配对统计、样本充分性判定。
- [ ] RS07-02 真实xhigh任务正确率及秒/成功不退化。
- [ ] RS07-03 前缀、拒绝、EOS、取消及会话恢复状态正确。
- [ ] RS07-04 24GiB预算、多会话及P95监测。
- [ ] RS07-05 保存失败证据与可回滚manifest；上线独立授权。

## 11. 研究可发表价值与结论

如果未来考虑发表，与其声称某个1B模型或循环架构普遍更强，更值得研究的可证伪议题是：**在预算受限、真实任务与不同相对难度条件下，如何区分循环的统计参与、因果计算与有效任务收益？** Rootstock新增层旁路、CART固定R反例、用户已有C32的整题失败构成清晰问题链。真正新贡献需要预注册任务难度、独立数据/模型、随机及中间状态干预阴性对照、多seed、等预算对照；当前只是可检验的研究假设，不是投稿所需新证据。

当前工程最优先行动是RS-01质量复判和RS-02离线因果诊断。若出现新证据，再选择低成本适配器或草稿训练。Rootstock权重本身不是生产候选，CART不是可直接复制的KV优化，现行Qwen4和Inkling主线不需要因这两篇论文改变计划。通过科学实验确认有效的额外计算，才有理由把单卡资源投入训练。

## 12. 证据索引（执行时固定版本）

- [Rootstock v1 §2 Setup](https://arxiv.org/html/2612.45579v1#S2)
- [Rootstock v1 §3 Data](https://arxiv.org/html/2612.45579v1#S3)
- [Rootstock v1 §4.2 Depth growth](https://arxiv.org/html/2612.45579v1#S4.SS2)
- [Rootstock v1 §5 Post-training](https://arxiv.org/html/2612.45579v1#S5)
- [Rootstock v1 §6 Results](https://arxiv.org/html/2612.45579v1#S6)
- [Rootstock v1 §7 Limitations](https://arxiv.org/html/2612.45579v1#S7)
- [Rootstock Base model card fixed revision](https://huggingface.co/ccapps42/Rootstock-1B/blob/97d6e56b4a3507060f092b8a9004f239ca707051/README.md)
- [Rootstock Chat model fixed snapshot](https://huggingface.co/ccapps42/Rootstock-1B-chat/tree/ec16f9da45f3745378c844cad04e5fc35a603321)
- [CART v2 full paper](https://arxiv.org/html/2606.01495v2)
- [CART variable-R table](https://arxiv.org/html/2606.01495v2#S7.SS4)
- [CART code + training/results.db snapshot](https://github.com/ccapps42/CART/tree/6e49d99436abad50e450c1169481b4f865c3f73e)
- [Engine source fixed snapshot](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201)
- [Ledger changelog fixed snapshot](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md)
- [C32 whole-question receipt](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/c32_whole_question_20261228/README.md#L2-L21)
- [Short core Colab A100 exploration record](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/inkling/Colab_A100_Loop_Exploration_20261224/README.md#L17-L21)
- [Qwen4 draft receipt](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_draft_hc_20261229/README.md#L6-L18)

> 状态声明：所有新工作包均为 NOT_RUN，所有估算和门槛均区分实测与提案。此文件可直接派发给后续研究Agent，先复核最新台账，仅执行已批准的工作范围。
