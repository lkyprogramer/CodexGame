# INTELLECT-4 对照 Astral 4090：草稿分布审计与长上下文并发探索方案

2026-12-29 · Qwen4-35B-A3B / RTX 4090 24 GiB / SM89 / 64 GB RAM · 供实验负责人直接执行

**建议先给录制数据加完整性检查，再判断重训值不值得。** 同时遵守 v3.0.533 的安排，把 GPU 实验窗口优先留给 2–3 路长上下文。I4-01、02 可先在旧文件上用 CPU 跑，I4-03、04 并入已有 A1，避免另开一次停产窗口。

| 审计项 | 已核实 | 还缺什么 | 决策 |
|---|---|---|---|
| I4-01 分布完整性 | 原版预处理在合成输入上能静默裁掉概率、重复覆盖后留下旧值、忽略破损尾部 | 私有原始分片中各情形的次数及对应概率质量 | 先查原始记录，有损才改格式 |
| I4-02 硬标签与关联 | 缺失行在训练时变成单点分布。首枚生成 token 不作目标，后续位置权重不同。正常录制串行 | 哪些行确实是 greedy、漏录、终止或错位 | 统计真正参与损失的行，隔离原因不明者 |
| I4-03 跨实现对账 | 现有 parity 发生在载入微调权重和模拟 Q6 之前。CUDA 抽样与 Rust 判定重建 Q 的精度路径不同 | 实际部署二进制和同输入、同前缀、同候选的逐行对比 | 新增实验导出，先复用现有 16 个候选 |
| I4-04 接受率上限 | 76.5% 是拒绝后最终 token 在回放候选内的占比。原评估已有重叠公式和轨迹估计 | 真实可达位置的主模型分布、提议路径和各合批形状成本 | 按概率质量分解，先估可实现收益，再决定 A2 |
| M 长上下文 | 台账刚把 2–3 路 Codex 负载提到首位，原先等流量的条件已取消 | 长会话共存时的常驻、停顿与吞吐 | 沿用 M0–M4，只增补采样归因与统计 |

## 1. 版本、证据和适用边界

- 引擎 [main @ 3f492902](https://github.com/lkyprogramer/inkling-4090-engine/tree/3f4929024e407a8f64a3e86f57199b70f6982025)。当前方案标为未部署。下文的预设指这个版本的源码，线上值要用运行清单确认。
- 实验台账 [4090-report @ 8dd223ba](https://github.com/lkyprogramer/CodexGame/tree/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger)，[v3.0.533 执行计划](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/projects/qwen4/Qwen4_4090_解码与引擎后续方案_20261229.md)。与前次 v3.0.532 相比，主要变化是多会话优先级和 M 专用显存门槛。
- 外部依据为 [技术报告 v2 §2.1.2、表 1、附录 C](https://arxiv.org/html/2612.35428v2)、[官方发布文章](https://www.primeintellect.ai/blog/intellect-4)、[Prime-RL 项目入口](https://github.com/PrimeIntellect-ai/prime-rl)。三个独立审计方向分别复核录制链、引擎路径和统计估计，主审另用固定提交的原始脚本做 CPU 合成回归。
- 本次没有读取 4090 私有流量、权重、实际启动环境或本地实验标签 lab/kv3-distill，没有重新跑 GPU，没有改仓库或生产。下文“复现”只覆盖明列的合成输入。旧成绩均为台账回执，新增门槛或测试设计均属建议。

### 1.1 从论文保留什么

| 外部结果 | 本地采用的部分 | 不外推的部分 |
|---|---|---|
| 主模型截断后按实际长度记录 ID 与 logprob，64 bit/项，平均约 14 项，采集开销约 2% | 记录用于判断的最终分布、支持集和采样参数，保留边界行 | 论文 top-p 0.99、top-k 512 及吞吐净增 6% 不能作为 Qwen4 参数或收益承诺 |
| DSpark 用自有轨迹，三枚提议平均接受长度约 2.38，吞吐提高约 19% | 保留自有流量重训和跨日留出，引入 Codex 独立评测 | 本地 DFlash2 已有 T3，接受长度、bonus 和批量不同，不据此换架构 |
| 双向 KV、路由随槽记录、Host 优化合计 3.37× | 只复用已提交状态，分离排队、工具等待和 KV 搬运 | 24 张 B200，400→1300 会话且基线含 R3。单卡没有该项训练开销 |
| 只追加渲染与固定模型跨 Harness 评测 | 记录首个分歧位置、工具耗时、成功任务成本 | 不要求客户端回传隐藏推理，不改模板语义，不替换 Pi，不另造上下文引擎 |

论文记录 logprob，本地预处理把第二个 32 位字以 float32 读出，训练按**线性概率**使用。移植时必须显式带上单位、归一化状态和截断顺序。不能把外部记录直接喂给现有训练程序。

## 2. 录制到训练的真实路径

| 阶段 | 固定源码 | 关键事实 |
|---|---|---|
| 选取 | [pick_set.py 20–59](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/retrain/pick_set.py#L20-L59) | 只选成功的 pi 开头 UA、Chat 路径，保留原 body，排除固定重放集，按会话开始日分组。模型换为 Codex 子代理后存在负载迁移 |
| 重放 | [run.py 10–28](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/draftft/run.py#L10-L28) | 串行重新作答，重设 seed、关闭 stream、去掉 stream_options。原请求的采样字段可以保留。时间上限或 stop 文件可以提前退出 |
| 录制 | [retrain.sh 8–55](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/retrain/retrain.sh#L8-L55) | 专用 cbbdaa39、base-swift、Q8、单会话，移除若干合批和采样草稿开关。每约一千请求一片，检查 bad 0 后执行 prep，随后移除临时运行目录 |
| 解析 | [prep.py 14–56](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/draftft/prep.py#L14-L56) | 类型 2 为 2048 维上下文行，类型 3 每项 8 字节，类型 4 为前缀和输出。成功日志按顺序在后续最多五条记录中按输入长度找匹配 |
| 打包 | [prep.py 58–96](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/draftft/prep.py#L58-L96) | 在分片内按前缀索引找特征行。每个生成位置保存 20 组 int32 ID 和 float32 概率，缺省为 −1、0 |
| 训练 | [train2.py 168–223](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/n24/train2.py#L168-L223) | 过滤生成少于三枚的请求，按锚点展开最多七个目标，缺行退化为硬标签 |
| 选优 | [retrain.sh 63–99](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/retrain/retrain.sh#L63-L99) | 旧轮重新归为训练，新轮 hold 按奇偶拆分，训练脚本由 train2 动态生成。评估须保留生成后的脚本与配置指纹 |

**必须分清三个对象。** 录制器保存主模型的重新作答和 base-swift 特征。训练程序据此预测微调草稿。线上 Q6 则用自己的真实前缀和调度做提议。旧 rec 文件不能直接提供每次线上实际抽样的 Q，也不能证明 Responses 请求的分布。先核对本机录制器的类型 3 写出点、是否已截断、是否已归一化、greedy 行规则以及停止 token 的位置定义。

## 3. I4-01 与 I4-02 的合成复现

在临时目录运行固定版本原始 prep.py，使用 NumPy 2.3.5，未改变预处理逻辑。每个基础用例含一行 prompt、一行生成和合法类型 2 数据，专门测试解析行为。另用四枚输出测试训练可见位置。

| 输入 | 实际结果 | 诊断 |
|---|---|---|
| 20 个等概率项 | 行和 1.000000015 | 正常浮点误差 |
| 25 个等概率项 | 行和 0.799999982，退出成功 | 只留前 20，未重归一。不能假定录制顺序一定是概率降序 |
| 同位置先写 20 项再写 2 项 | 行和 1.900000013，退出成功 | 后写仅覆盖开头，旧尾部 18 项仍在 |
| 无类型 3 | 首 ID −1，行和 0 | 预处理保留空行，训练端才回退 |
| 两条相同输入长度记录，runner 仅剩一条 | 选中第一条，无法识别日志原本是否对应第二条 | 只能证明歧义，不能推断生产已错配 |
| 完整请求后拼一条 payload 不完整的类型 3 | 仍产出前一请求并退出成功 | 正常数据可保留，但整个分片不应直接被标为完整 |
| 4 枚输出，首位和末位无分布，中间含一次宽 25 后短写 | 附录脚本报 3 个监督位置、6 个展开项、1 个缺失位置影响 3 项、1 行质量异常 | 只看全局分布覆盖率会误判影响 |

另在提取出的原始 Data 类中，以生成序列 [2,20,8,9]、全部分布缺失做 CPU 测试。有效目标依次为 [20,8,9,8,9,9]，各行概率 1，磁盘数组仍为 −1。检查要在填充前保留缺失标记。

**风险校正。** 默认 k=20 且写出的是最终截断分布时，正常请求不会触发超宽。串行录制、单会话和 bad 0 降低了错配概率。重复位置是否允许、宽度上限、真实缺行比例均未取得写出端和历史原始文件的证据。首批工作只检查可达性，不能将合成样例当成线上事故。

## 4. I4-01 / 02 实施方案：先验旧数据，再决定是否重录

### 4.1 无停产检查顺序

1. 在 4090 本机对每一对 rec/*.bin 和 tr/同名目录运行附录脚本，先选一片，观察 I/O 与生产延迟，再低优先级串行扫其余分片。Pi、公开集、不同录制器版本分别汇总。只出计数和分位数，不把真实 token、上下文或权重带出机器。
2. 补齐请求守恒。逐片比较 cap 行数、实际 runner 行数、200 数、类型 4 完整请求数、req.npy 行数。额外记录未发、失败、截尾、跳过、重复和未关联数量。历史临时日志缺失时标注“不可证”，不要从 bad 0 倒推完整。run.py 的 break 在发送前，末尾打印的 sent 也可能多计一条。
3. 追踪每条类型 3 的原始宽度 b、位置、重复次数、原始概率和、前 20 质量、尾部质量、token ID 唯一性与实际生成 token 所在位置。分开统计 b>20 与漏掉非零概率。若原始记录已被裁，必须回到录制器写出点对照 P。
4. 还原训练掩码。设生成长度 g，生成位置 t 从 0 开始，g<3 不入组，t=0 不监督。完整遍历时 t≥1 出现 min(t,7) 次。分别报告“去重位置缺失率”“展开后缺失率”“训练实际到达权重下的缺失率”。最后一项还需训练 epoch 抽样、损失权重与可达性，附录只算前两项。
5. 检查 ctx.npy 中实际被读的 −1 偏移、连续块边界、分片首请求的前缀覆盖、同前缀多份特征的差异。缺上下文行会改变草稿输入，应与缺概率行分开分析。
6. 回到 cap 和本机配置还原实际 temperature、top_p、top_k、客户端、预算和结束原因。无法确定 greedy 的缺行单独列为 unknown。不要用 P 最大值很高来判断 greedy。

### 4.2 分类、判停与修复

| 观察 | 处理 |
|---|---|
| 原始行宽≤20、概率有效、已知采样行无缺失、关联可证明 | 保留定宽格式，关闭 I4-06 性能开发 |
| 原始支持完整但打包丢失质量 | 从原 bin 重建受影响分片，不必重新跑模型。不要只归一化剩下 20 项伪装成原分布 |
| 重复位置 | 先确定写出契约与已提交分支。完全相同可去重并计数，不同内容隔离；整行替换执行前先清空尾部 |
| 明确 greedy 或明确强制输出 | 分开标注；greedy 可用单点分布，强制控制 token 从一般采样评测剔除 |
| sampled 缺行、非法 ID、非有限或负概率、关联歧义、截尾 | 暂停该片进入新训练，保留旧数据，局部复查或补录。不得静默转硬标签 |
| 行和偏差超过 1e−5 | 作为 FP32 初筛告警，核对存储语义和误差基线。不得把浮点阈值直接当成质量损失 |
| 旧日志已丢失、无法证明身份 | 可用于发现异常，不作无偏验收凭据。下一次小录制加独立往返核验 |

建议新增分片级 manifest，包含 round、shard、request ordinal、独立关联 ID、录制器/权重/词表/模板/启动配置指纹、请求采样参数、有效位置范围、结束类型和每一阶段计数。ID 在发送前生成，经实验接口透传到记录结束标记，避免不同分片重用同一个 i。若旧二进制不支持，先用严格一进一出、顺序、长度和本地前缀摘要联合核验，歧义就拒收。

当前 [retrain.sh 51–55](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/retrain/retrain.sh#L51-L55) 以 dpr.npy 存在作为跳过依据。建议改为同盘临时目录写完所有数组，重新读取校验后再原子发布，最后写 COMPLETE 清单。只有数据版本、数组形状及摘要一致才能复用。保留匿名计数回执，不改生产日志策略。

若证实必须支持变长，采用 offsets[N+1]、ids[M]、prob[M] 和 flags[N]，末项 M 等于全部真实候选数。批处理时才补齐，绝不把填充当词表内 token。每百万位置定宽 20 的两列数组约 160 MB，变长每位置平均 m 项约 8m+8 字节，另加标志。m 必须本地测；大头仍可能是上下文特征，不能拿论文的均值为本地承诺节省。

## 5. I4-03：把四类差异逐个隔离

### 5.1 源码中的采样契约

| 环节 | 核实结果与入口 |
|---|---|
| API | [Responses 41–55](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/responses.rs#L41-L55) 逐字段补 T=1、p=0.95、k=20。[Chat 1334–1358](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/lib.rs#L1334-L1358) 取决于开关。[解析 113–148](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/error.rs#L113-L148) 的 k=0/−1 关闭限制，极低温或极低 p 走 greedy |
| 预设 | [settings.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/core/src/settings.rs#L389-L507) 中 4090 预设包含 Q6、草稿温度倍率 0.7、floor 0.35、lookup 和 sampled verify。先记录运行时解析值 |
| 主模型 P | [sampling.rs 92–175](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/qwen4engine/sampling.rs#L92-L175) 先按最大 logit 减 20T 的范围筛选，分数降序、同分按 ID，取 top-k，f64 计算温度权重，取累计达到 top-p 的最短前缀。**最终权重还要除以保留质量** |
| 候选 | [cands.rs 118–155](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/model/src/qwen4/session/cands.rs#L118-L155) 为主模型候选搬运路径，有 ahead、溢出与回退。这里的候选 logits 不能直接当最终 P |
| 草稿 | [dspark.cu 784–836](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/kernels-src/cu/dspark.cu#L784-L836) DFlash2 取 16 个候选，selector 依赖前一个 token，CUDA 用 FP32 快速指数和累计抽样，回传分数及 ID |
| 终止 | [draft.rs 795–805](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/model/src/qwen4/draft.rs#L795-L805) 按未缩温的最高概率连乘，低于 floor 才停。与实际抽到哪个候选的概率不同 |
| 验收 | [draft.rs 235–242](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/model/src/qwen4/draft.rs#L235-L242) 重建 f64 Q。[sampling.rs 324–339](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/qwen4engine/sampling.rs#L324-L339) 按 min(1,P/Q) 接受，拒绝从归一化正残差抽取 |
| 混合路径 | [rounds.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/qwen4engine/rounds.rs#L177-L200)、[turns.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/api/src/qwen4engine/turns.rs#L470-L590) 中的 lookup、动态分行、预算、终止、bonus 要各自计数。不能将所有轮次当成七枚抽样草稿 |

### 5.2 首先验证 Q6 的确定性差异

[train2.py 60–89](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/n24/train2.py#L60-L89) 的模拟量化按 32 个值分块，以 amax/31 作为非零块尺度，做除法、round、乘尺度，再转 BF16。[引擎装载](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/model/src/qwen4/draft.rs#L321-L327) 调用 [Rust 量化器](https://github.com/lkyprogramer/inkling-4090-engine/blob/3f4929024e407a8f64a3e86f57199b70f6982025/crates/quant/src/lib.rs#L1647-L1655)，以 FP32 倒数乘法算码字，round 后钳位到 ±31，尺度写成 FP16。

[PyTorch round](https://docs.pytorch.org/docs/stable/generated/torch.round.html?highlight=round) 中点取偶，[Rust f32::round](https://doc.rust-lang.org/std/primitive.f32.html#method.round) 中点远离零。给一个 BF16 可精确表示的 32 元素块，前五项 [31,0.5,1.5,2.5,−0.5]，后 27 项补零，尺度正好为 1。

| 语义 | 前五个码字 |
|---|---|
| 训练模拟 | [31,0,2,2,0] |
| 引擎量化 | [31,1,2,3,−1] |

这是舍入规则反例，已用 CPU 浮点等价操作复核，未编译实际 Rust/Torch 双端。它证明实现存在分歧，不证明真实模型质量受损。尺度先存 FP16、除法与倒数乘法、输入在导出前后转 BF16 也可能引入差异。全零块单列对照，避免把零尺度表示差异误判为输出错误。

**最小操作顺序**

1. 冻结同一份已导出的 BF16 草稿。按张量列出引擎实际量化范围，核对 head、selector、卷积和投影是否同种格式，不把所有参数一律视作 Q6。
2. CPU 逐块比对码字、尺度位型、解包结果。分别切换中点规则、倒数乘法、尺度 FP16 存储。统计受影响块比例、码字变化率、绝对误差分位数及最大值，按张量排序。
3. 增加仅供评估的 Rust 等价量化路径，优先直接读取真实量化器的解包结果。先证明码字、尺度逐位一致，再对比前向输出。即使码字一致，BF16 矩阵乘与 CUDA 累加路径仍须独立核对。
4. 只有该差异改变留出集候选、接受率或 checkpoint 排名才考虑更改训练模拟。保留线上量化行为。训练模拟精度提高本身不算推理提速。

### 5.3 现有 parity 为什么不够

[train2.py 391–416](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/n24/train2.py#L391-L416) 在载入 init 和执行 quant/qat 之前运行 parity，PAR 环境变量还可能直接结束流程。[旧检查 460 起](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/n24/train2.py#L460) 主要重建贪心路径。仅把 --parity、--init 和 --quant 6 放在同一命令里，不能证明当前微调草稿在 Q6 抽样下与引擎相同。

新增独立审计入口，在载入权重和量化后触发。冻结会话、请求、轮次、锚点、深度、前缀摘要、真实前一个 token、词表映射、有效温度、合批行号和结束原因。先用教师强制前缀比较数值，再独立自由运行测速度。发生分叉后，不能拿不同前缀上的分数继续做逐位归因。

| 对照组 | 只变化的因素 | 输出 |
|---|---|---|
| F → T | 同一导出权重，高精度参考 → 训练模拟 Q6 | 量化代价、top16 集合变化 |
| T → R | 训练模拟 → 采用 Rust 实际码字及尺度的参考前向 | 量化模拟差异 |
| R → E | 同一量化权重，参考前向 → CUDA，固定输入特征和 prev | 累加、selector 与 top16 差异 |
| E → J | GPU 实际抽样分布 → Rust 用相同 16 项重建的 Q | CDF 差、选中率差、验收偏差 |
| P_rec → P_live | 同一主模型、前缀、参数，录制器 → 目标部署版本 | 截断顺序、归一化、支持集差和标签漂移 |

训练的 [scores 与 accept](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/n24/train2.py#L284-L318) 先用 lm 取 16，再用 lm+ds 重排。候选集合相同仍需比较顺序、分值和上一 token。导出先复用已有回传数据，首轮只抽样少量锚点，禁用生产文本日志。GPU 概率不能只靠 Rust 重算来证明，需用实验核导出累计边界或对固定分数批量扫随机数。

**温度是单独的变量。** 引擎使用 0.7×请求温度，旧训练评估常用固定 0.7。T=1 时相等。先从 cap 统计 T≠1 的频次，按实际 T 重放，确认差异后才考虑按深度调温。覆盖 k=20、关闭 k、k>20、top-p 边界、同分 ID、低温、随机数接近 1、累计置信度在 0.35 两侧、末尾预算不足和合批。greedy 另走确定性基线。控制组应包含引擎与自身重复运行的数值波动。

## 6. I4-04：接受率上限与实际收益

### 6.1 重算旧回执的分母

来自 [原始计数](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_plan1228_a_20261228/draft_rejections.txt)、[选择脚本](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_plan1228_a_20261228/sweep_pick.py#L8-L16) 和 [汇总脚本](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_plan1228_a_20261228/sweep_sum.py#L8-L25)。

| 统计 | 结果 | 应如何使用 |
|---|---:|---|
| 有效轮次 | 5,197 | 跳过 lookup、无草稿、锚点缺失等情况 |
| 拒绝事件 | 3,001 | 每轮首次拒绝事件，不能用 1−3001/5197 当逐 token 接受率 |
| 最终 token 在回放候选内 | 2,296，76.51% | 条件事件比例，不能推出训练能回收 76.51% |
| 在词表内但候选外 / 词表外 | 505 / 200 | 分别 16.83% 与 6.66%，不足以重开扩表 |
| 被拒提议也在重放候选 | 2,986 | 15 条未对齐，先追查前缀、合批、版本和候选边界 |
| 候选内且有分数、路径符合脚本条件 | 2,137 | 159 条未计入概率分位数；中位数 0.034、第 2 名 780 条都只属此子集 |
| 第 1、第 2 枚发生的拒绝 | 1,382、754 | 合计 2,136 次，占 71.18%。前面位置曝光更多，先除以各深度实际到达数 |

抽样按 prompt 长度分层，只保留输出至少 200 枚、最多前 900 枚，末尾还要求有后续空间。新 Codex 统计输出中位数 162、P90 411，来自原服务，转 Qwen4 后要重测。旧样本对短任务和终止附近行为缺乏代表性。新回放按 Pi / Responses、1 / 2 / 3 路、短于 200 / 200–411 / 更长、上下文长度分层；对每个缺组报样本数，禁止把合成上下文与真实成功任务合并成一个均值。

### 6.2 单步精确分解

对同一有效前缀，P 是目标最终分布，Q 是实际草稿抽样分布，V 是 64K 草稿词表，C 是当前 16 个候选，C⊆V。先验证非负、归一、ID 对齐、Q 只支撑在 C 内。标准逐 token 拒绝采样且提议与判定使用同一个 Q 时：

$$
A=\sum_x\min(P_x,Q_x)=1-\tfrac12\sum_x|P_x-Q_x|
$$

$$
1-A=\underbrace{1-P(V)}_{词表外}+\underbrace{P(V)-P(C)}_{词表内候选外}+\underbrace{P(C)-A}_{候选内概率分配}
$$

固定候选下的单步理论上限为 P(C)。P(C)>0 时取 P 在 C 上的条件分布即可达到；P(C)=0 时上限为零。目标模型的答案在提议时不可免费获得，这只是上限。若 P=Q，理想验收率为 1，所以不应另扣固定的“随机拒绝率”。有限样本波动、可用信息不足、实现精度分开列。

例：P 在四项上为 [0.50,0.25,0.15,0.10]，V 覆盖前三项，C 覆盖前两项，Q=[0.8,0.2,0,0]。A=0.70，拒绝质量 0.30 拆为 0.10、0.15、0.05。若只调候选内概率，即使完美也只能多接受 5 个百分点。

若实际 GPU 提议为 G，Rust 判定用 J，抽样接受率应按 G(x) 加权 min(1,P(x)/J(x))；先检查 G>0 而 J=0 的异常。另把接受输出与拒绝后的残差输出合并，核对最终分布对 P 的偏差。不能让更高的表面接受率掩盖正确性退化。

### 6.3 整轮估计与成本偏差

[train2.py 311–389](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/n24/train2.py#L311-L389) 已有重叠公式、真实目标轨迹比率、位置累计和成本表，避免重写。当前 best pick 统计主要对应贪心，抽样评估另用路径比率。新增以下四个对照：

1. **深度到达率。** 在目标模型轨迹 x 上，对位置 i 定义前面实际 token 的比率积 wᵢ=∏ⱼ₍ⱼ＜ᵢ₎ min(1,Qⱼ(xⱼ)/Pⱼ(xⱼ))。若路径允许且没有提前结束，按 wᵢ × goᵢ × Aᵢ 累加期望接受枚数，其中 goᵢ 表示当前位置通过未缩温置信度、行预算和结束限制。与旧的逐轨迹估计并列报告。改变 Q 后重算前缀权重和截断决策，不能把各深度平均接受率直接相乘。
2. **小概率分母。** 现有脚本把实际 token 的 P 下限设为 0.001。报告 0<P<0.001 的占比、按深度影响、保留下限与使用真实正概率的差。P=0 的已生成采样 token 先查数据，禁止直接除零或用下限掩盖。训练稳定性用的截断和评估应分开。
3. **提议成本。** 旧 on 权重对前序 Q/P 连乘封顶 20。报告封顶频次、有效样本量 ESS=(Σw)²/Σw² 和 Q 在 P=0 处的质量。即使未来会拒绝，GPU 可能已经为该分支付费。P 轨迹无法覆盖这些提议分支，用真实轮次或从 Q 直接采样核准提议长度。不要由接受枚数反推已付费行数。
4. **成本模型。** 当前选优仍使用 --ms 5.3,0.46 的线性模型，传入 --cost 表不等于更改了选优返回值。用固定版本实测按上下文、合批路数、总行数、lookup、实际提交数分组校准。先报告新旧模型对候选排序是否一致。多会话通过同一个 verify 的时间只计一次，另报各路延迟。

端到端解码成本取总解码时间除以总提交 token，明确含 bonus、EOS 的口径及提前停止处理。整体任务另报工具时间、排队、TTFT、每成功任务 GPU 秒、失败率。历史 8.05 ms/轮和 2.93 token/轮在成本不变时达到 3% 的每 token 降幅需要约 3.021 token/轮，即多约 0.091。这个敏感性示例不能和另一版本 7.15 ms/轮拼成实测基线。

### 6.4 A1 的决策规则

- 先跑固定候选的理想上限，再跑可实现的单一候选，如对齐 Q6 评估后重选已有 checkpoint，或用真实请求温度还原提议。上限通过 3% 不代表真实候选通过。
- 按完整会话、跨日分组配对 bootstrap，建议 10,000 次，报点估计和 95% 区间。多路以同时运行的整组会话抽样。区间跨过决策线先补样，优先新增不同会话，不靠重复同一长请求缩窄区间。
- 旧轮 hold 已进入后续训练，当轮 hold 部分进入训练，另有一部分反复用于选 checkpoint。另建跨日、未参与调参、未进入训练的最终盲测集，按会话与任务去重。公开集保留回归用途。Codex 先用公开任务经 Responses 做评测，未经确认不把新客户端私有流量加入训练。
- 继承现有 A1 可回收每 token 至少 3% 才进入 A2。A2 依次使用 25%、50%、100% 数据，固定评估和训练预算，数据翻倍收益仍≥1% 才继续扩数据。A3 每次只选一个方向，离线每 token ≥0.5% 改善且公开数据退化≤1%。若收益小，保留定期重训。数据正确性修复独立处理，无须证明提速。

## 7. 并发与其余借鉴项如何接入 v3.0.533

[KV-3 回执](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_kv3_20261222/README.md) 已有最多八行合并验证、Lazy 状态提交和多路草稿。旧双路 216+212、三路 169+168+165 tok/s 的结果不能代表 129K–170K。按台账估算，每路 512 MiB 加每 4096 token 40 MiB，另预留一块增长。以下均为容量预算，不含所有运行时峰值。

| M0 负载 | 预算 MiB | 相对 5120 MiB 池 | 重点 |
|---|---:|---:|---|
| 2×129K | 3664 | 余 1456 | 双路吞吐基线 |
| 2×170K | 4464 | 余 656 | 前缀续写与扩容 |
| 170K+2×64K | 4616 | 余 504 | 主会话保护与短子任务 |
| 3×129K | 5496 | 缺 376 | M1 试 5632 后仅余 136 |
| 3×170K | 6696 | 缺 1576 | 5632 仍差 1064，评估停放与恢复 |

每个长度先跑同长度单路基线，再跑同步起跑、错峰工具返回、两条续写夹一条长预填。各轮追加约 2K，输出分别约 160 和 400，实际分配按每轮最新长度重算。3×129K 在 5632 池的 136 MiB 只够额外三块 40 MiB，三路各多跨一次块边界后只余 16 MiB。预留若已被消耗须重新核算，不能以首轮放得下判定稳定常驻。池内余量与 CUDA 全局空闲显存分开记录。

| 阶段 | 只增补的测量与决策 |
|---|---|
| M0 | 请求分解为工具等待、可运行排队、预填、KV 移入移出、verify、输出。采样按前台和后台及实际行预算拆分。全部达标直接做 M4 |
| M1 | 优先调整池启动值，记录高水位、扩容次数和草稿行预算。未达标再评估按需映射索引与 scale，不同时改调度 |
| M2 | 仅发现长预填导致停顿时重测 1024 / 2048 行切块，对照旧 4096。测 TTFT 和任务墙钟，不能只报停顿缩短 |
| M3 | 只有存在抢占或排队问题时，在已有合批器里试调后台行预算。工具执行中与 GPU 排队分开，固定 1/2/3 路做对照，不照搬集群控制器的三分钟窗口和取消策略 |
| M4 | Codex 主任务与两个子代理经 Responses 多步工作。验证工具参数、取消/恢复、会话隔离、无 4xx/5xx、任务均完成。记录同模板首个分歧位置和实际可复用检查点差距 |

**台账硬目标**：双路每路≥同长度单路 60%，三路每路≥45%；能复用的 TTFT P90≤1.5 s，轮间停顿 P99≤400 ms，最长≤1.5 s。3×129K 稳定后运行中零移出，3×170K 允许移出但必须完成。单路耗时比 95% 上界≤1.01。M 专项最少空闲 1024 MiB，其余仍为 1500 MiB。若混合试验难以归类，拆回两个实验。

## 8. 去重清单与停止条件

| 项目 | 既有证据 | 本轮裁决 |
|---|---|---|
| I4-05 深度调温 | [12-24 回执](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_next24_20261224/README.md) 已扫固定温度、截断、成本和整块判定 | 只有真实 T 和量化对齐后仍出现稳定的分深度失配，才测一个分段校准候选。保持主模型 P 不变 |
| I4-06 GPU 记录 | [S4-a](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_s4a_20261221/README.md) 已减少候选往返；草稿已有 16 个分数 | 先用实验端采集保留后的 P。只有证实数据损失或采集影响测量，才试变长、异步、批量复制 |
| I4-07 前缀 | 历史 96% 复用、6.6% 预填，非同口径 99% | 随 M0/M4 分开统计模板变化、真新增、压缩与检查点回退。冷预填仍以周占比≥15% 为重开条件 |
| I4-08 Host | [S4](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_s4_20261221/README.md) 已量过旧同步路径 | 只测当前 ahead 未命中、额外同步和回退。实际加权净省≥0.07 ms/轮才并入 B，禁用旧 profile 叠加估算 |
| I4-09 路由 | 无 R3 训练开销，旧专家相关优化已有关闭项 | 仅在出现路由漂移或明确复用假设时短窗抽样，优先聚合计数。避免长期占用 M1 余量 |
| I4-10 并发 | v533 已有 M0–M4 | 合并进 M，不另建调度器，不再等待旧 5% 门槛。四路以上仍按现行 10% 活跃时间条件 |
| I4-11 任务成本 | [12-28 回执](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_plan1228_a_20261228/README.md) 显示加入工具时间后优化会被稀释 | 直接扩展 M4 和 A3 的成功任务统计，固定模型、模板、工具、任务、预算和评分器 |
| 换草稿、扩词表、加候选、整块判定、成本定长度 | [首轮微调](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/results/q4_draftft_20261222/README.md) 和 12-24 已有重训与消融 | 不重开。若新负载令既有假设失效，先提交分层证据再单独立项 |

## 9. 交付顺序、验收与回滚

| 批次 | 执行位置 | 产物与继续条件 |
|---|---|---|
| 0 | 4090 本地 CPU，生产可运行 | 每分片匿名完整性表、异常分类、同一导出权重的 Q6 码字表。缺失原始数据时明确列不可证项，禁止盲目重录全量 |
| 1 | 沿用既定队列的小规模录制测试 | 检查录制器配置，取默认、非默认、短输出和异常结束的公开用例，完整走 check → record → prep → 小训练 → 保存 → 重载 → 评估。在现有 guard 下执行 |
| 2 | M0 至 M4 | 长并发基线、池和全局显存、停顿归因、各路实际提议深度成本，作为 A1 成本输入 |
| 3 | A1 对账 | 同前缀 P、F/T/R/E/J、支持质量分解、轨迹估计偏差、跨日置信区间，给出继续或关闭决定 |
| 4 | A2 / A3 或直接回到 B、C | 单一候选、公开回归、真实 HTTP 和部署建议。不得混入代码治理改动 |

**每份回执至少记录**：两个 Git SHA、运行二进制与预设、模型/草稿/词表指纹、驱动与构建配置、分片身份、留出规则、样本量及排除原因、路径与深度分桶、采集开关、每轮总行和有效提交、显存最低值、任务成功率、置信区间、是否触发停止条件。开启采集只测正确性，关闭采集再做性能 A/B，并单列采集自身开销。

**继承统一门控**：fmt、clippy、测试、自检、驱动指纹；ABBA 固定回放且同版本自比在 0.99–1.01。B 合并包耗时比 95% 上界<0.99，C 不变慢。数值变化跑两遍真实任务，行为变化跑全题三遍，真实 HTTP 门必须通过。按[现有重训流程](https://github.com/lkyprogramer/CodexGame/blob/8dd223ba17711cb09fecb9044ceb22304c561c2a/ledger/tools/q4/retrain/README.md)安排停产、排空与显存检查。新版本录制和完整训练不得仅凭 CHECK_OK 判定通过。

**回滚**：数据与数组采用新版本目录，保留旧轮、旧草稿、旧启动参数和二进制。发现跨会话污染、输出分布异常、非有限值、显存越线或质量门失败时，停止该候选，丢弃其未提交状态，按旧启动组合重新加载并验证单路和工具请求。不得跨主模型版本沿用旧 KV。部署仍需用户明确同意。

## 附录 A　可直接运行的只读初筛

将下方代码另存为 audit.py。依赖 Python 3 和 NumPy，不需要 CUDA。每次指定同一分片的一个原始文件和一个数组目录，示例中的名字按实际替换。脚本只读 mmap，输出不含 token 和文本。先跑单片，避免同时扫全盘。

```bash
python3 -I audit.py /实际路径/rec/pi_000.bin /实际路径/tr/pi_000
```

```python
# python3 -I audit.py rec/pi_000.bin tr/pi_000
from pathlib import Path
from collections import Counter
import mmap, struct, sys, numpy as np
raw, root = Path(sys.argv[1]), Path(sys.argv[2])
def arr(name):
    return np.load(root/(name+'.npy'), mmap_mode='r', allow_pickle=False)
req, seq, did, dpr = map(arr, ['req','seq','did','dpr'])
if req.ndim!=2 or req.shape[1]!=7 or did.shape!=dpr.shape or did.shape[1]!=20:
    raise ValueError('unexpected schema')
if int((req[:,2]-req[:,1]).sum())!=len(did) or int(req[:,2].sum())!=len(seq):
    raise ValueError('length mismatch')
c = Counter()
with raw.open('rb') as f:
    if not raw.stat().st_size:
        raise ValueError('empty file')
    with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        j = 0
        pos = set()
        pending = False
        while j < len(m):
            if len(m)-j < 12:
                c['tail'] += 1
                break
            k,a,b = struct.unpack_from('<III',m,j)
            j += 12
            n = {2:4096*b,3:8*b,4:4*(a+b)}[k]
            if j+n > len(m):
                c['tail'] += 1
                break
            pending = k != 4
            if k == 3:
                c['raw_rows'] += 1
                c['width_gt20'] += b>20
                c['repeated_pos'] += a in pos
                pos.add(a)
                x = np.frombuffer(m,'<f4',2*b,j)[1::2].copy()
                c['raw_bad_mass'] += int(not (np.isfinite(x).all() and
                    (x>=0).all() and abs(x.sum(dtype=float)-1)<=1e-5))
            if k == 4:
                c['raw_requests'] += 1
                c['outside'] += sum(not a<=t<a+b for t in pos)
                pos.clear()
            j += n
        c['unclosed'] = int(pending)
c['joined'] = len(req)
for bs,P,N,session,hold,bc,bd in req:
    g = int(N-P)
    if g<3:
        continue
    for t in range(1,g):
        ids, prob = did[bd+t], dpr[bd+t]
        live = ids>=0
        w = min(t,7)
        hard = ids[0]<0
        c['unique'] += 1
        c['expanded'] += w
        c['fallback'] += int(hard)
        c['expanded_fallback'] += w*int(hard)
        if hard:
            continue
        c['bad_mass'] += int(not (np.isfinite(prob).all() and
            (prob>=0).all() and (prob[~live]==0).all() and
            abs(prob.sum(dtype=float)-1)<=1e-5))
        c['dup_id'] += int(len(np.unique(ids[live])) != live.sum())
        p = prob[(ids==seq[bs+P+t]) & live].sum(dtype=float)
        c['absent_or_zero'] += int(p<=0)
        c['below_floor'] += int(0<p<1e-3)
print(dict(sorted(c.items())))
```

### 判读与限制

- raw_rows、width_gt20、repeated_pos、outside、raw_bad_mass 来自整个二进制。tail 是不足一条的尾部，unclosed 是尚未收到类型 4 的记录组。outside 可能来自推测但未提交的位置，先看写出端再归类。
- joined 与 raw_requests 应配合原始 cap 和实际 runner 行数。计数相等无法排除同长度错配。没有匹配清单时，结果只能用于初筛。
- unique / fallback 按有效生成位置计数，expanded / expanded_fallback 依全展开次数加权。示例仅遍历 g≥3、t≥1，未按 hold、epoch 抽样、置信度或真实到达率加权。raw_bad_mass 与 bad_mass 分别反映打包前和训练可见行，absent_or_zero 检查实际 token 缺失，below_floor 对应训练分母下限。
- 只适用于这里核对的 2048 维、BF16 特征、每项两个 32 位字的旧格式。异常文件可能直接报错。脚本不修复文件、不做训练放行、不验证不同版本模型的概率等价性。历史数组无法还原被丢弃的尾部。
- 合成验收例：1 枚 prompt、4 枚生成、类型 3 依次写绝对位置 2 的两个等概率项、位置 3 的 25 项再覆盖为 2 项，位置 1 与 4 无分布。预期 unique=3、expanded=6、fallback=1、expanded_fallback=3、width_gt20=1、repeated_pos=1、bad_mass=1。已用原版预处理生成数组并跑过此例。

## 附录 B　写入实验台账的简版模板

| 字段 | 本轮填写 |
|---|---|
| 数据范围 | 客户端、日期、分片、会话、请求、实际到达位置、排除项 |
| 完整性 | 原始/关联请求数、超宽及损失质量、重复/截尾、有效 sampled 缺行、未确认身份 |
| 数值 | 码字差、尺度差、候选集合差、CDF 差、主模型支持质量、终止分叉 |
| 收益 | 词表外、候选外、候选内三项，实际可回收 ms/token 与 95% 区间，成本模型校准误差 |
| 并发 | 同长度单路比、前后台各路吞吐、TTFT、P99 停顿、最大停顿、移出与显存低水位 |
| 结论 | 关闭 / 修数据 / 继续 A2 / 暂缓，注明证据路径、回滚组合和下次重开条件 |

**最终建议**：先核对数据，再把真实 Q6 量化与有效温度带入评估。若上述修正没有改变排序、实际到达率或每 token 成本，保留当前草稿和定期重训机制，把 GPU 时间用于长上下文并发与已排期的小内核。
