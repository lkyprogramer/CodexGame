# RL 后训练综述：Inkling C32 循环深度压缩与 Qwen4 草稿概率校准专项研究

**研究报告与独立后续探索方案｜2026-12-28｜RTX 4090 SM89 / 24 GiB**

## 1. 决策摘要

原文 [A Primer on RL-Post-Training for LLMs !](https://x.com/gauravisnotme/status/2135783379501240609) 是从 RLHF、DPO、GRPO 到 DAPO、CISPO、Agentic RL 和 Kimi K3 的后训练综述，不是一篇新的推理内核论文。通过帖子 ID 获取完整长文及实体链接，三个独立 Astra 6.2 Max 分别核查基础 RL、八篇 Agentic RL 原论文与项目实际源码/台账；以下为交叉审计后的综合方案。

**最重要的发现：原文最有价值的部分，恰好命中你刚发布的 v3.0.526，但已有实现比文章概述更靠前。** 需要在已有实验上做定向增量，而不是另起一个 GRPO 或训练框架项目。

- **Qwen4：优先解决现行草稿与目标的实际概率分布失配。** v526 在 32 个真实请求、5197 轮的 3001 次拒绝中，候选内概率失配占 76.5%。但已有 n24/train2.py 实现 CE、top16 overlap/TV、深度可达加权和 direct objective。真正的新试验是部署路径的概率对账、针对分布失配的残差校准与机会门，而不是重发“最大化接受率”建议。先冻结目标、候选、词表、量化与行数。只有优于已微调 T3 的真实每解耗时才推进。
- **Inkling：Kimi K3 式 sampled-token on-policy distillation 最有研究价值。** 原先 C32 是固定前缀的单 token 蒸馏、top64 归一教师；已有 DAgger 研究计划解决学生状态分布偏移。新问题是：在同一学生自身轨迹和真实错误状态上，R3 教师能否给出可验证的逐 token 优势信号，而不仅仅重现一个正确答案？若能，控制器小参数训练才有资格继续；若不能，训练更复杂的 RL 也无用。
- **可验证 Agent 任务：先把奖励本身做可靠。** 历史 55 题各 5 次，其中 43 题五次全过，只有 12 题组有二元成功差异。直接照搬 GRPO 的组内奖励，78.2% 组没有相对成功信号。应对训练组测信息量，而不是从评估里删除全成功/全失败；真实验收以任务成功、完成成本和失败/超时为准。

| 优先级 | 工作包 | 首个交付 | 实施边界 |
|---|---|---|---|
| P0 | RL00 身份、评分器及真实概率合同 | 合成负控和日志回执检查 | CPU，不触碰生产 |
| P0 | RL01 Qwen4 草稿概率对账与失配上界 | T3 当前实测支持与概率分层 | 离线，不扩大词表/候选 |
| P1 条件 | RL02 残差校准/同预算目标消融 | 真正胜过 T3 的独立 holdout 证据 | 冻结目标；改草稿小头必须过门 |
| P1 | RL03 C32 原生 R2/R3 自有历史 | 第一错之后的 R3 可救性、真实 R2/C32/R3 整题 | 增量权重可用后，先无草稿 |
| P1 条件 | RL04 sampled-token 逐 token 教师反馈 | 与已有 DAgger/CE/top64 的等预算因果对照 | 只训原28.42M控制器 |
| P2 | RL05 可验证奖励、难度分层、偏好对照 | 种子独立的混合组率与 RFT/DPO 对照 | 不做大规模通用 RL |
| P2 | RL06 任务级 effort 成本和状态信用 | high/xhigh/R2/R3 Pareto、合法状态重复率 | 不自动降默认 xhigh |

本次仅源码、论文与 CPU 数学诊断，未执行用户 GPU、模型训练、仓库写入或生产变更。

## 2. 当前真实项目基线与旧结论的修正

- 引擎 main [37de801c00985a90e1bd973797a61365aad85c10](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10)；台账 [87f0c5b555313ddb291628ff7ea667eaee28e271](https://github.com/lkyprogramer/CodexGame/tree/87f0c5b555313ddb291628ff7ea667eaee28e271)，v3.0.526。最近部署版本记录为 52f00d6；台账明确生产仍按用户安排停止，未独立探测当前服务。
- 4090 24,564 MiB，SM89，Xeon 4216 16C/32T、62.46 GiB，PCIe Gen3×16 H2D 历史约8.1GB/s。Qwen4 GSQ-RCO 混合 IQ3_S 等专家、Swift attention overlay、FP8 KV+FP32 block keys、Q6 DFlash2、PLE 独立，容量206,848；Inkling 24物理层、6+12×3+6=48 visits，R2=36 visits。训练 RL 不等于提升 GPU 带宽或减少 kernel 次数。
- [v525 接管回执](https://github.com/lkyprogramer/CodexGame/blob/e5b2496fb6988d8586d979431f8775e16704d037/ledger/tools/q4/results/q4_takeover_20261228/README.md)：原 157→147/165 回退没有重现；两版各220，默认203→206、同种子196→196（默认差的95%区间−3.18～+5.91pp，尚非等价证明）。328ms停顿旧版也存在、单块4096 prefill约315ms。2331真实请求无重叠，排队累计1.3秒，decode占模型时间91.5%。多会话扩大不是当前线上负载主因。
- [v526 最新回执](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_plan1228_a_20261228/README.md)：776请求×ABBA，main/52f00d6模型时间比0.9916［0.9882,0.9945］，同版本自比1.0072/0.9963过门；加工具时间的整题墙钟差仅−0.32%。三窗口2062采样轮，稠密2.15ms、专家1.77ms、HC1.46ms、attention/index0.63ms、head0.45ms、router0.30ms、GDN0.29ms/轮；未找到现成单kernel净省0.10ms方案。预读行上限3维持；专家固定码字只调尺度失败关闭。
- prefill 切块2048/1024把停顿350ms降至210/140ms，同时28K新会话首字3188→3545/4199ms，切块逐位等价未验，分支 q4-pfsplit 未合并。
- **C32 整题尚未开始：v526 说增量权重只在用户网盘，4090 上缺失。** 此处不得推断模型已经有完整可用的 R2+C32 版本，也不自主访问或下载权重。先核资产与授权。

### 2.1 历史实验的真正缺口

| 历史结果 | 已解决/已规划 | 仍缺 |
|---|---|---|
| [C32 方向1](https://github.com/lkyprogramer/CodexGame/blob/f97906f28e52e227c30115ac8c2b5b6bb0718768/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md) Base R2 NLL3.2050→2.2463 vs R3 2.2001，三 seed 95.4% gap | 冻结主干，控制器/查询28.42M约54MiB BF16，单 token、教师 R3 top64 | 自有历史、整题、行为分布而非单点 NLL |
| Base→Mini R2 3.2636→2.2391 vs R3 2.0877；单token +15.62pp | 同族转移，严格双题全对4→9/32 vs R3 11，5修0退，p=.0625 | 扩独立世界；不能宣称等效 R3 |
| [g3_train.py#183–215](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d1/g3_train.py#L183-L215) | 只取答案前位置，学生自身前向 use_cache=false，教师 Top64 重归一、学生 full-vocab denominator | 同深 R2-soft、尾桶/full-vocab、真实学生采样 token 的 logp |
| [LPW07](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt) A4 R1学生，779 train、768封存三seed，深教师对自教 R3执行+4.86pp、R1执行+3.34pp | 已证明此设置深教浅，不要重复发明 | C32 固定共享控制器在真实多步行为的特殊作用 |
| DAgger/WriterReader/C32预注册 | 优先自己的 KV/shortconv、首错状态同状态接管、盲测与反事实世界；R2≠借 R3 KV | 新增 chosen-token 稠密反馈与原硬/软目标对比，不能另起重复方案 |
| [Qwen4 F2归因](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_qattr_20261225/README.md) NVFP4→IQ3_S 178→164/192，p=.0047；去Swift不改善；v526只调尺度关闭 | 保留Swift，隔离近名/选块/专家误差；思考开时未显著退化 | v525 48世界×4变体CPU评分器，有模型结果才归因 |
| [Taskbench](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_taskbench_20261225/README.md) 249/275, 86.7s/成功题，其中模型28.7s | 真实耗时、失败入账。旧草稿比微调草稿模型+5.7%，含工具+2.1% | 新的草稿误差分类和同端点概率校准 |
| [既有 DFlash2 再训练](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/retrain/README.md#L36-L65) | 5053 Pi与1701公开样本，139万+73万token、6000 CE+2000 direct，整天/会话留出，T3 d2f2892f | 不能重复 warmstart、同目标蒸馏、TV 或0.5/0.7温度网格；先验证真实部署偏差 |
| RSI/Unbound/Thinkingless | 已有抑制重复、过程纠错、压思考 token 的技术储备；Thinkingless固定R3五个wo_ud改动 | 不把抗重复、缩短思考或其它checkpoint的数字当 C32 R2 证据 |

## 3. 对文章主要论文的技术核查与实际借鉴

RL 的 action 是模型实际采样的 token/工具动作。一个 Inkling token 内的 R1/R2/R3 latent visit 没有分别独立采样的可见动作与环境奖励。不能把一个模型内部 loop 直接当作一个 RL 时间步，也不能把终局 reward 随意分摊到每个内部 pass。必须通过同权重、同前缀、不同深度和独立状态建立因果对照。

### 3.1 经典 RLHF、偏好学习与可验证奖励

| 方法、原始来源 | 核实到的机制 | 本项目应用 |
|---|---|---|
| [InstructGPT](https://arxiv.org/abs/2203.02155)、[PPO](https://arxiv.org/abs/1707.06347)、[Policy Gradient](https://spinningup.openai.com/en/latest/spinningup/rl_intro3.html) | 人类先排序4–9个候选以训练奖励模型，再用该奖励模型优化 policy；原文这里顺序简化不严谨。PPO只在有利更新方向裁剪梯度，而非任意越界必为0。 | 使用明确的 reward/behavior/version/参考策略记账，但不搭建额外大模型 critic |
| [DPO](https://arxiv.org/abs/2305.18290)、[Llama3](https://arxiv.org/html/2407.21783#S4.SS1.SSS6) | DPO 固定偏好对和冻结参考，不需显式 RM/critic；Llama3 多轮刷新偏好数据和SFT，而非无限重复一次旧数据。其 header/termination mask 和 chosen NLL 有实际边界。 | 同世界正确/错误轨迹可作为 controller-only 偏好对，对照等样本和 token 的成功轨迹监督 RFT；模型产生的工具参数、调用/终止动作必须计质量 |
| [Tülu3](https://arxiv.org/html/2411.15124) | PPO+程序可验证奖励；仅改变 MATH 答案抽取最多可改约10分，作者使用数学和明确格式约3万训练提示，并非任意 agent 自动奖励。 | v524评分器已暴露30漏放4误判及6参考解错误；应先做独立 verifier 变异、反事实 oracle 和盲测 |
| [DeepSeekMath](https://arxiv.org/abs/2402.03300)、[RLOO](https://arxiv.org/abs/2402.14740) | GRPO组内基线省critic，原 DeepSeekMath G64且有7B RM；R1-Zero G16和规则奖励不同。未标准化均值与leave-one-out仅在iid等条件下有常数比例。 | 先观察组内信息密度，不能把R2/R3、high/xhigh或同seed复制混成 iid 组；完全不必直接训练 GRPO |
| [DAPO](https://arxiv.org/html/2503.14476v1#S4.T1) | 逐项叠加 AIME24 avg@32 30→36→38→41→42→50，最后一项动态采样42→50；并非 pass@1、无成本或4090提速。剔除同奖组已产生这些 rollout。 | 仅在训练数据分层采样有价值，验证集仍保留全过/全败。量每单位生成token的有效组 |
| [MiniMax-M1/CISPO](https://arxiv.org/html/2506.13585v1#S3.SS2) | 对 stop-gradient IS权重设上界，仍有logp梯度；M1自己的训练/生成核漂移造成奖励不再升，修输出头FP32是该架构结果。相较DAPO训练步数非推理速度。 | C32 已实测 batching/chunk BF16失配，先做 A/A logp 校验、同版本数据身份，才谈新反馈信号 |

补充而非文章原有内容：[Dr.GRPO](https://arxiv.org/html/2503.20783v1#S3.SS2) 去长度/组内标准差偏差；[GSPO](https://arxiv.org/abs/2507.18071) 以序列长度归一重要性权重，主要是 Qwen3/MoE 训练，不能直接修量化或调度问题。它们用于设计控制，不应成为当前单卡新主线。

### 3.2 Agentic RL、Kimi K3 及 MiMo

| 原始论文 | 核实结果 | 能移植的最小单元 |
|---|---|---|
| [Kimi K2 2507.20534v2](https://arxiv.org/pdf/2507.20534v2)，[k1.5 2501.12599v4](https://arxiv.org/pdf/2501.12599v4) | 万级沙箱并发是训练系统基础设施；允许长轨迹中途停住并续接。 | 固定学生/老师版本的同状态重评与自有历史，不是增加 GPU session 数 |
| [AReaL 2505.24298v5](https://arxiv.org/pdf/2505.24298v5) | 完全异步 rollout generator/trainer，最高2.77×为同GPU数训练速度；存在staleness。 | 如果将来小头训练才有价值，先生成/训练串行分阶段；不复制大系统架构 |
| [K2.5 2602.02276v2](https://arxiv.org/pdf/2602.02276v2) | Toggle 的预算机制仅在该题达到正确率条件下施加短预算、与无限预算交替；作者的25–30%是在其 K2 Thinking 训练上。 | 先做同题 high/xhigh 真实成本/成功曲线，难题不能统一截短 |
| [SAO 2607.07508v1](https://arxiv.org/pdf/2607.07508v1) | 单轨迹可避免慢组，但需单独价值模型、critic:actor更新2:1、大规模 value pretrain；Qwen3-30B-A3B SWE-Bench 23.0 / GRPO+DIS27.0 / SAO29.8。 | 注意组内慢样本和错误信号，先 CPU 计量；单 4090 不引入新 critic |
| [GiGPO 2505.10978v3](https://arxiv.org/pdf/2505.10978v3) | 自然完成的同初态全轨迹，按共同 state 后验分组，轨迹/step advantage复合；Qwen2.5-1.5B G8三seed ALFWorld72.8→86.1、WebShop56.8→67.4。 | 同一个合成世界、同可见历史、同环境/剩余预算的可重复状态；先测非根重复覆盖及动作结果差异，别把 F2近名相似文本当同状态 |
| [K3 2607.24653v2](https://arxiv.org/pdf/2607.24653v2) | 51,219,741是训练+评估累计创建的沙箱，133/49ms是 microVM最低快照/恢复延迟，不是KV或TTFT；partial rollout在同步迭代内，同一道题所有K条齐备才能训练。九政策是3域×low/high/max教师，不是MoE专家、不是九生产会话。 | 公式15的 sampled-token teacher/student logp feedback，采用学生实际访问历史；不必九教师或异步训练 |
| [MiMo-V2-Flash 2601.02780v2](https://arxiv.org/pdf/2601.02780v2) | MOPD多教师在学生生成前缀上对实际采样token打分；表7存在负迁移：学生SWE-Bench73.4 vs最佳老师74.2；BrowseComp45.4 vs51.7；Creative Writing86.2 vs90.1；LCB83.2 vs82.6。 | R3作为条件教师须先证明当前状态/域有优势；chosen-token稠密反馈不是最终任务因果贡献 |

K3 提到同边界 hybrid prefix 同时 pin 所有状态组、完成复制才可见、驱逐兄弟命中原子失效（§5.4.1），与本项目已有 Kaze/HorizonKV 状态身份测试一致。可作为已有回归控制的证据，不建立新缓存系统。K3 §4.1.4 的草稿 overlap 目标与本项目已有 n24 直接重叠，尤其不能宣称新原创。

## 4. 独立 CPU 数学核验（实际执行）

### 4.1 比例匹配、支持集覆盖与拒绝

[src: sampling.rs 287–328](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/sampling.rs#L287-L328) 已有两条路径。贪心草稿 q=delta(d)，接受 p(d)，拒绝后取目标其他token；按 q 抽样时，以 min(1,p(d)/q(d)) 接受、残差 (p−q)+ 取样。这里 p 必须是请求温度、候选筛选、top-k/span 等实际约束后的目标分布；q 必须是真实抽样的草稿分布。

单位置且同一合法前缀、q真实用于提案时，E[accept]=Σmin(p,q)=1−TV(p,q)；固定草稿支持 S 时上界 p(S)，q=p|S 可达该单步上界。不能直接外推多步接受串长、并行行数、拒绝后历史或吞吐。独立 CPU 使用 Fraction 精确枚举 p=(.5,.3,.2)：

| q | 期望接受率 | 接受+残差最终分布 |
|---|---:|---|
| (1,0,0) | .50 | p |
| (.625,.375,0) | .80 | p |
| (.2,.6,.2) | .70 | p |
| p | 1.00 | p |

观察：全支持也可失配；只有先消除概率误差才能判断扩候选的价值。不是 CUDA/模型结果，不能把76.5%拒绝看成可完全回收。

### 4.2 GRPO 有效组与奖励门

CPU 枚举 G4 个 iid Bernoulli 结果、组奖励 R∈{0,1}。混合组率 1−p^4−(1−p)^4，p=.05/.5/.95 时18.54875%/87.5%/18.54875%。含自身组均值未标准化梯度期望为 (G−1)/G 普通梯度，leave-one-out则恢复期望（toy）。p=.5 三路梯度 .25/.1875/.25。现实标准差、裁剪、动态过滤及stale policy条件不同，不是证明 RLOO 一定更好。

更有说服力的是你自己的 v518：55 题各5次，按逐题成绩复算43/55五次全过，12/55有成败差异，0/55全败。**只有21.8%的组在该历史 high 任务试验里有二元相对优势**。这不是新的独立 xhigh 或 C32 rollout估计，其他KL/辅助梯度不必全为零；但足以否决无条件对所有轻题做大组 RL。历史长题19/30，值得开发集分层，同时最终评估全量保留。

## 5. RL00：建立可验证的行为、奖励、资产合同（CPU先行）

这里不是建议替换已有 taskbench，而是补充训练数据与实际推理概率之间的桥梁。两个模型保留彼此独立的合同。

### 5.1 生成器和判分

- 复用 [v525 nearnames.py](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/evalset/nearnames.py) 与 C32 已有图遍历、结构化提交、生成代码等 CPU oracle。固定世界ID、随机种子、可见历史、环境状态摘要、正确终止条件、最大步骤。训练、开发、先导、确认按世界/模板族先切分；不要只按不同句子切分。
- 重用 [v524 评分器外审](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_taskbench_extreview_20261227/README.md) 的对抗机制：标准错误变体、参考解边界、独立合理解。同实体错数值、错实体对数值、两个答案均输出、缺失工具权限/状态没改变、完成后又破坏、伪造测试通过、超限、截断，均须有负控；合法等效动作和可恢复中间错误应有正控。
- 训练 reward 优先 0/1 可执行终局成功。早期的长度和时间只作为受约束的次级目标，不能奖励错误的短轨迹。禁止把“思考看上去很漂亮”代替正确性。最终报告将每个失败、工具错误、超时、格式错误列入任务分母。
- 训练难度分层可以利用开发集混合组率；盲测不按结果筛，固定每世界权重，宏平均与微平均都列。预先冻结问题和验证器哈希、seed、预算、原模型/量化/模板/工具版本。

### 5.2 动作身份和概率合同

建议加入独立合成 trace schema：model_sha、weights_sha、adapter_sha、R depth、quant/kernel/build fingerprint、prompt/world_id、tokenizer/template、temperature/top_k/top_p/span、policy_version、step、causal prefix hash、actual sampled token、action_mask、EOS/truncation、oracle reward、elapsed、状态端点摘要。在合成环境可保留原 token/logp，现实用户请求只用经过授权的汇总及脱敏验证；不向生产增加私人 token 记录，不收集密钥/用户文件。

工具返回、系统和用户输入只作为模型下一步上下文，不直接计 policy gradient。模型生成的工具调用名称、参数、assistant 最终 token 是行为，强制注入的格式 token 单列。有效策略分布应对应实际动作约束；完整原始分布与采样后分布分开记录。停止条件是动作和结果真实性，而不只是 mask 数量。

[HTTP error.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/error.rs#L187-L195) 和 [Responses](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/responses.rs#L228-L235) 并不提供任意服务 logprobs；因此用离线隔离 CLI/参考模型的真实 logits、输出层的分块归一，不能用 top64 重归一结果假冒 full-vocab logp；本轮不改 API。C32 原始报告 batch/chunk 的变化导致 L0 最大差0.171875，经Top8路由放大，NLL漂0.01–0.07。必须对冻结同 checkpoint 同拓扑做 A/A：同模板、量化、shape、logit softcap、温度/掩码、采样策略和 token index。若 A/A 的 logp/排名误差与教师改善同量级，暂停归因。用独立合成分支和已批准 CPU 负控，不误称 GPU 逐位一致。

通过条件：①评分器有故意错误和多合法解；②资产/构建身份校验、训练表不能包含封存数据；③实际动作 logp 可复算，A/A可信；④每条轨迹成功/失败/截断的状态一致。任何一项失败就仅诊断。

## 6. RL01/02：Qwen4 现用草稿 T3 分布对账与残差校准

### 6.1 已做过什么，新的是什么

[v526 拒绝记录](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_plan1228_a_20261228/draft_rejections.txt) 32 请求/5,197 轮：总拒绝3,001，候选内2,296、候选外505、词表外200。草稿最终 token 的概率中位 .034 来自 **2,137 个路径对齐且有 score 的候选内拒绝**，温度0.7之后候选内归一，不是目标概率、不是全词表 KL，也不是所有轮的平均。更严格地说，76.5% 是根据离线 sweep 对拒绝后的 replacement token 做候选成员归类，并不直接测得实际 p/q 的可修复误差；属于诊断线索，不是反事实估计。见 [sweep_sum.py](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_plan1228_a_20261228/sweep_sum.py#L13-L21)。

最重要的去重：[n24/train2.py](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/n24/train2.py#L296-L318) 已实现顶级16候选的 target/draft CE、Σmin(p,q)及按到达深度加权；[L428–439](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/n24/train2.py#L428-L439) 已有 --tv/--direct。因此 Kimi K3 给我们的新增是严格对齐训练近似与部署真实 q、p，找到分布错配的具体来源，**不重复直接 TV 或简单温度网格**。之前 [target DFlash2 微调回执](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/ledger/tools/q4/results/q4_draftft_20261222/README.md#L13-L20) 已做 CE、直接目标、温度0.5/0.7等对照。

### 6.2 离线 oracle 与回放

1. 固定当前 T3 权重、选题版本、目标混合模型、Swift、QSA和PLE、温度和 top-k、seed、草稿候选 16、实际部署 64K 草稿词表、现有行宽≤8、预读上限3。先在开发合成任务/授权评估任务上收集真实 anchor 处所有合法位置的 q、p，不只收拒绝样本。按码生成、代码编辑、数学、结构化工具、长文本、copy/near-name、8K/32K/128K/200K、行深 1..7、B1/B2 等分层。B>1仅用于已有协议的正确性回归，不扩大用户线上并发计划。
2. [judge_targets](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/sampling.rs#L41-L66) 与 [rounds.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/rounds.rs#L184) 记录真实走的是 greedy 点质量、drawn 还是其它 lookup/spec 分支。对 drawn 记录 p(S)、Σmin(p,q)、TV、尾质量、q在真实 selector 前后变化、预测与实测的 first rejection、已接受与实际 kept、EOS/预算/取消。用每个独立 anchor 重建候选路径，不能用仅原策略走过的位置估计未走轨迹上的全局上界。
3. 分解：候选外 p 质量是理论上限；候选内失配为 p(S)−Σmin(p,q)，未拒绝轨迹也要统计；对于 q=δ 仅有 p(d) 上限；其他 draft 路径按实际 verifier 回放。对同合法前缀固定候选，oracle q=p|S 只是理想单步参考；在多步完整 replay 中，候选依赖新前缀时标未知，不假装吞吐可相乘。
4. 先比较训练预处理的 p、q 与实机路径分布（含实际量化、候选排序、selector码本、采样温度/过滤、logit softcap）。若主要是可校准温度/offset，但旧温度网格已经足够，或者差异来自随机性和支持上限致使实际加速空间小，则停止。统计所有样本、近似尾桶和不可对齐比例，不选最漂亮一组。

晋级建议（实验门槛，不是作者实测）：至少两类真实任务的可验证 replay 对当前 T3 有稳定≥5% 每提交 token 模型时间机会；对全任务固定流量权重的上界不足3%则停止。必须按每轮成本及覆盖加权，不能把 δ接受案例乘到 drawn。至少有95%配对区间或固定足够样本证明，不以任意单位置统计推导端到端。

### 6.3 另一个严格条件下的新候选：多前缀目标聚合

补充阅读 [MDraft arXiv:2610.37778v1](https://arxiv.org/html/2610.37778v1)（不是 X 文章原有引用）。其问题非常具体：one-step 并行草稿预测后续多个位置时不观察之前草稿 token，目标模型却以草稿真实前缀为条件；同一个草稿输出会遇到不同的 verifier 条件分布。论文在同一上下文生成多条候选块，以各前缀 verifier 分布作 log-prob 空间插值，平衡平均支持和条件一致性。K=1、第一行或目标条件一致时该聚合不带来新信息；原论文也讨论等验证预算的对照。Qwen3-4B，T=.6，关闭思考、2048新token上限、相同seed、六评测均值的接受长度（含 correction/bonus token）DFlash 5.892、Draft-OPD 6.041、MDraft 6.321（相对原DFlash +7.3%）；T=0 为6.432→6.685，T=1为5.274→5.903。不是真实 Qwen4 xhigh 的端到端性能。

**新方案只做条件性投影诊断，不重复 n24 直接目标。** 本机 draft.rs 的 target taps 和并行预测只提供部分相似性，selector 又可能根据前驱 token/codebook 改变后续候选/概率，不能假定“同一 q 对多前缀共享”。先冻结共同 anchor 和每个到达行，确定哪些真实 predictor 表征/输出确实在不同合法前缀共享；在这些位置上以严格相同实际可达状态比较 p 的条件间变异、训练损失的冲突程度。若每个前缀已有独立 q 或实际差异比 A/A 噪声还小，立即关闭。本地已有 reach-weighted CE/TV，不准以多前缀作为同一目标换名；只在确认共享、存在不一致且实际模型时间机会过门后，等 verifier token/预算比较 K1 与 K2/K4 聚合，按实际训练支持和采样保持概率合法性。此诊断不扩大在线候选、行数或缓存，不必采用论文16行/相同训练步数。

### 6.4 最小校准阶段（条件触发）

| 实验臂 | 目的 |
|---|---|
| A 现用T3不改 | 强基线，现有CE+direct |
| B 现有有效温度/概率变换 | 重现历史强控制，不重复重跑整套 |
| C 只用开发数据学行深/任务无泄漏的轻量校准（同支持、相同 q）；冻结验证、主干、草稿 taps/码本 | 检验实际部署分布的最小拟合增量 |
| D 同一草稿小头/参数预算、匹配训练token、目标在学生候选自身前缀上评分的条件蒸馏 | 只在 C 仍有剩余、teacher能可靠给真 p 时启用 |
| oracle 仅离线参考、不得部署 | 同前缀 p|S；检查上界与实际串长 |

若 C/D 涉及新抽样 proposal，必须校验 effective q 与 verifier真正使用的 q 一致。任何截断/温度/行数策略在抽样后筛掉已抽 token，都会改变行为分布；复用 q4-b5 枚举与负控，不擅改 sampler。exact greedy 必须保持规定输出，spec采样分支验证目标分布、回滚状态、kept和 seed 合同；不同有效 q 不必强求相同 seed 逐token但必须保持合同及统计分布。训练时有效 q/P 保持记录始终一致；不允许为以前未通过的 q4-b5 候选声称已部署。

测试：被批准的设备窗口只跑隔离同模型、温度、请求、缓存、量化与版本；ABBA 自比0.99–1.01；真实 Agent paired seeds、失败全部入账；同时报 acceptance/round、kept/round、ms/round、token/ms、P95 ITL、TTFT、peak MiB、seconds/success、真实成功率。相对当前 T3 建议先过模型固定重放至少3% 实测收益，再进入真实任务门；真实任务成功非劣后，seconds/success的改善才是上线依据，不可用单核指标替代。若只有 acceptance 增而墙钟不增益、分布偏差、质量退化或峰值超预算，回滚小头至旧 T3，原目标永远不动。

## 7. RL03/04：C32 从固定答案蒸馏到自有历史上的 R3 教师反馈

### 7.1 为什么不是直接训练 RL

既有 [C32 预注册](https://github.com/lkyprogramer/CodexGame/blob/87f0c5b555313ddb291628ff7ea667eaee28e271/projects/research/C32-Paper-Research-20261224/docs/04-Preregistration-Experimental-Protocol.md) 和 DAgger IG01–03 已定义原生 R2、C32 R2、R3 自有历史完整生成。文章新增的是在学生访问到的同一前缀上，R3 的完整词表 chosen-token log probability 与 R2 学生行为概率的相对信号，独立于原来的 top64 单 token CE。不能把 top64 的重归一概率当成完整概率。旧 Top64 loss 等于 conditional teacher CE 加支持集漏质量惩罚；教师尾质量平均约14.8%，不同题族差很多。用 sampled-token 目标并不自动证明深老师更有能力。必须隔离深度、标签目标、访问分布三个因子。

**先验新颖性：** LPW07 已有 deep→shallow 写回；DAgger 已有访问学生状态，埋点也已规划。可发表的增量若有，是“固定循环 MoE 中，跨遍 controller-only 适配是否能从深教师的真实学生轨迹反馈转化为多步自主生成的能力和单卡收益”；不是发明 OPD、DPO 或 DAgger。

### 7.2 RL03：无需重新训练的诊断

资产检查：原权重、C32 delta 哈希、Base/Mini 同族版本、原 native R3 能正确执行，R2/C32 独立构造 global FP8/SWA/shortconv 与 coda/状态，按原研究方案。v526 缺 donor，先把数据合同准备好，待提供后再测。不能为了等权重而改动本轮 Qwen4。

1. 原有 CPU-first 48新世界/96配对 prompt 或已冻结先导任务：R2、R2+C32、R3等预算、plain、同 sampling/版本，完整生成到终局。复用既有 DAgger 同状态接管，并扩展日志为“首个错误前、首错后仍可救、不可救对照、正常路径”；三位模型都从同可见历史各重建状态，不能直接拷 R3 KV、residual bank、coda/shortconv。
2. 同合法决策状态下，CPU oracle 给全部等价合法动作；从完整词表归一的 R2/R3 logp 求合法动作概率质量，并在同学生实际已采样 token 上计算教师相对 logp。先从等长、单token动作去除长度偏差，再做多token及真正工具动作。记录学生自己首错后有无 R3 可救、oracle能救却R3不能、R3更偏好正确但没完成、R3实际完成四类。只有可验证的完成率变好和概率信号方向一致，才对该域使用 R3 教师。
3. 复用独立世界 pair，严禁训练校准确认题。旧报告结构任务强、多跳同深教师反而曾好，不能只选有利题族。至少按原 IG01 条件：可救暴露率太低则止，少于24独立世界只报案例，R3相对D2完整恢复点估≥10pp、世界簇配对CI下界>0且解释至少两类重复错误才有进一步标签资格。既有 H1–H4 不变；诊断不代替整题验收。
4. R3 若不优于同深 R2 或 oracle 的可验证偏好，**不要做 OPD**。温度、数值或缓存出错先修诊断路径；如果两者正确但 C32 下降，先检查 adapter、teacher tail 或数值，而不是引入更多训练。

### 7.3 RL04：在已存在的 controller-only 训练上新增一个轴

K3 §4.1.3 的示意：当学生在自己访问状态 s 抽样 token a，teacher T 在同 s 给 log p_T(a|s)，behavior student给 log p_S(a|s)，用 stop-gradient 的 log-ratio r=log p_T−log p_S（按事前阈值截幅）作为逐token反馈。对 on-policy student 采样时，它与 reverse KL 梯度有关；teacher frozen，不保证每一 token 的长程因果贡献。MiMo/K3 的训练细节、约束和模型不同，不能直接把其数字移植给 C32。

先做“教师深度×标签目标”原来缺失的2×2（R2-hard / R3-hard / R2-soft / R3-soft，tail bucket/fullKL 对照），不把 OPD 同时改变多个变量误归因。随后在相同开发组中按同一模板、预算和 teacher版本对照：

| 组 | 访问状态来源 | 标签/反馈规则 | 回答的问题 |
|---|---|---|---|
| A | 固定/教师前缀 | R3 hard 或已冻结soft | 已有最强等参监督 |
| B | 学生自身新前缀 | 与A完全相同的R3标签 | 只改变 DAgger 分布 |
| C | 与B完全相同学生访问前缀 | 同深 R2 或可验证oracle（保持loss） | 深老师的增量 vs 来自任务监督 |
| D | 与B完全相同前缀和版本 | sampled-token R3/student logp 反馈；完整真实概率 | 新 loss 是否比既有软/硬标签好 |
| E | 同D、同深R2 teacher或teacher标签打乱/独立正控 | sampled-token反馈 | 深度/误差归因，防止只是噪声正则化 |

第一轮不做完整异步 RL，只固定采集版本；若使用静态学生采样的数据，它叫 student-collected/offline 反馈，不应标成严格 on-policy。真 on-policy 意味每一轮按当时学生新 fingerprint 采集，再训练，记录 rollout/train版本/实际采样概率及 stale ratio；训练更新后必须用独立自身分布测试。允许先用静态证伪，不给未跑过的循环训练开需求。

预算：从原28.42M controller/query参数起步，主干/专家/输出头冻结；同 update 次数、实际训练token、老师token、生成token、GPU秒，报告 cost。可分批串行运行 teacher 和 student，不能要求两个完整模型同时进24GB；A100/Colab prior results 不等于4090 BF16训练能放下。冻结参数和只存54MiB权重增量并不意味着训练只耗54MiB，Adam状态、完整学生前向反传激活、长序列与临时张量须另算。先短文、梯度检查点、微批、预检；不自动启动 Colab/GPU。教师概率采集可序列化于独立合成数据，但不混用跨遍KV。

验收：C32 原合同 H1独立整题相对 native R2 ≥+3pp且CI下界>0、H2胜过等参最强 R2 校准、H3对 native R3 非劣界>−3pp、H4对最强 R3+spec 秒/成功95%上界≤0.90且完成P95比≤1.03；同时单 token/NLL、反事实、系统格式、工具动作及失败分布公开。先确认 R2/C32/R3 plain质量，再按固定R2真实tap适配草稿；未过 H3，不用短输出或高接受率包装。若新D与B等价/更差，不修改 C32 研究主张；若D优于B且R3老师相对于同深E有优势，再进入确认。384世界起的确认规模依 paired discordance预注册估算，不能因48先导样本够看就宣称非劣。

## 8. RL05/06：低成本可验证奖励与预算路线，不新建大训练系统

### 8.1 可验证奖励与动态组采样

训练阶段新合成独立世界，按领域、难度、成功概率分层。在同一个行为配置内 G=4独立种子，小样本先冻结每组总token/episode budget。统计分层 pass@1、pass@4（只作上界）、混合组率、有效梯度密度、生成开销、评分器拒错、误伤正确。对历史轻题高饱和不要增组；若开发集某域连续全败，则先查教师/oracle适配、SFT初始能力和奖励正确性，而不是增加GRPO更新步数。对独立封存题维持完整分母。

只有 RL03/04 表明教师/学生轨迹差异但硬/软反馈无法带来可验证收益时，候选训练臂为成功轨迹 RFT、相同 rollout 的正负 DPO、RLOO/GRPO 的小控制器实验，在同样采样token/同参数、同更新步数/学习率和正则强度，对照 oracle、同深教师和长度对。对同一正确任务的长/短轨迹不要直接按长度标偏好，性能与质量分开；部分正确中间动作不等于最终成功。无混合组/无 teacher优势/新策略未胜 RFT 即终止，不开在线异步训练和额外 critic。

CPU 对照 1：故意将奖励基线包含自己、排除自己、std为零、缺标签、空 action mask、tool observation 被误标、EOS 截断、max budget、invalid/NaN logp。CPU 对照 2：环境状态必须包含世界、工具副作用、可见文本历史、剩余预算和工具版本；GiGPO 仅当非根重复状态存在真实多动作及不同终局回报才有价值。不要把“文本相似”当成状态等价；在近似名表格反事实世界尤其危险。

### 8.2 Effort / compute 的质量–成本边界

K3 训练九种 domain/effort 教师适用于工业数据规模；本项目不必复制。现有 Qwen4 xhigh 默认保持，high/xhigh 是本地协议而非 K3 low/high/max 等价；Inkling R2/R3 是内部深度，不是思考 token 参数。分别对同固定真实任务/合成轨迹的 high 与 xhigh，报告四格（均成、仅高成、仅xhigh成、均败）、可验证工具结果、思考与动作token、长度截断、模型/工具耗时、P95、总壁钟/成功数。对相同 prompt/同配对种子保持工具状态与语义，禁止在长会话中途随意更改 effort，避免 prefix cache 重算。只有独立开发集学到的、事前可预测的选择规则在 blind holdout 通过质量非劣，才考虑新策略；不事后挑最低成本成功的那条当实际收益。

如果 R2/C32 真实质量已非劣，可以将 R3作为高计算参考，R2/C32作为低计算方案，先做离线可验证任务难度曲线；未通过原门槛以前，不允许把 R2的计算预算优势当生产能力。对于难题必须有继续高 effort 的路径。短输出不是目标，完成正确任务的成本才是目标。

## 9. 任务派发、验收矩阵与停止/回滚

所有工作均独立于现有 v526 计划，不启动生产窗口。先做无需设备的 RL00 和脚本/诊断设计。权重可用后 C32 重建优先；Qwen4 只做当前草稿误差归因及原台账既定路径，不将本报告变成另一套 RL 系统。

| ID | 检查 | PASS / 停止 |
|---|---|---|
| V01 | 最新 main+ledger、目标/草稿/C32资产和模板哈希 | 身份不明停止，不能用旧产物冒充 |
| V02 | 评分器故意错名、正确替代解、反事实、超时 | 错误拦截且合法解不误拒 |
| V03 | 世界/模板划分和留出隔离 | 零跨集合泄漏，训练/确认证据明确 |
| V04 | tool/user/system/action mask | 仅真实行为参与loss，工具结果只输入 |
| V05 | 同策略 A/A 完整logp与行为logp | 数值噪声小于所称增量，否则停止 |
| V06 | teacher tail质量/样本token的真logp | 不能用重归一topK替代完整p |
| V07 | 组全零/全一、std零、RLOO负控 | 不丢评估失败、不产生NaN/虚假收益 |
| V08 | proposal q与实际抽样/验收一致 | greedy/lookup/drawn分开，target不变 |
| V09 | 候选外/词表外/概率失配分层 | 全anchor分母、非仅拒绝，报告缺测 |
| V10 | 真实 q 归一、尾、分布残差支持集 | 同预算 oracle 上界可复算 |
| V11 | accepted、kept、EOS、budget、取消、回滚 | 更新和输出语义匹配 |
| V12 | 实际部署校准与旧T3比 | 机会门通过再训，低于门停止 |
| V13 | ABBA 自比/单纯解码/投机真实回放 | 自比0.99–1.01、同身份、统计意义 |
| V14 | Qwen4 Taskbench真实结果 | 秒/成功、质量NI及P95，不只tok/s |
| V15 | C32权重/拓扑/visit/状态 | 原生R3参考可信，两深度各自KV |
| V16 | C32自有历史整题 | 不必用teacher KV/正确前缀强制 |
| V17 | R3首错恢复、oracle合法动作 | 通过已有IG01门，否则不OPD |
| V18 | 同深/深教师、hard/soft teacher tail | 2×2因子识别、不混变量 |
| V19 | 学生自采静态 vs 每轮新rollout | 真实policy_version/Lag记账 |
| V20 | sampled-token teacher深度和loss消融 | D优于匹配B、同深E控制；不过停止 |
| V21 | 冻结trunk、参数/训练token/GPU秒 | 同预算并记录完整反传内存 |
| V22 | C32 H1/H2/H3 | 严格质量门，不以旧单tokenNLL替代 |
| V23 | C32 H4与最强R3+draft | wall/success CI上界≤.90、P95≤1.03 |
| V24 | 预算策略冻结且外部盲测 | 不默认降effort，不事后择优 |
| V25 | 失败、截断、内存、峰值与rollback | 全分母、错误保守、独立flag默认关闭 |

派发建议（只用于后续授权工作）：
- A：评测与行为概率合同，CPU验证器、A/A、seed/环境/状态和身份记录；维护当前 v526 底层设计。
- B：Qwen4草稿真实支持/校准机会证据，使用合成独立数据，固定T3与部署抽样；如果没有明确可校准残差直接收口。
- C：C32资产恢复后按照既有预注册完成普通整题、同状态接管，加真实 chosen-token 评分；无教师优势即止。
- D：只在C通过后准备小参数反馈目标的独立控制实验与统计功效。维持现有模型和代码版本，GPU训练须另批。不准通过大量在线尝试隐瞒失败。

每个独立实现使用临时分支/工作树、冻结 artifact 和 manifest，feature flag 默认关闭，不触碰生产。旧权重/草稿/采样策略与评测均保留；失败仅关闭候选，不覆写历史实验。应申请独占 GPU 窗口才设备测试。此报告没有实施任何 flag、未触及私人日志或模型权重。

## 10. 最后的判断

我认为文章最有价值的是它解释了“实际行为分布的反馈”与“静态老师示范”的区别。C32 的核心问题是少一遍以后还能否在自己产生的错误历史上完成复杂任务；OPD 的密集信号是可能有用的一个新因子，不是换一个大优化器就解决。当前 C32 缺权重，先解决资产与整题质量，再做该因子，正好能接续你的论文方向。

Qwen4 更直接：你已经有先进的草稿拟合和最大耦合目标，不缺原理；v526 首次把现实拒绝原因定量讲清楚，所以下一步先用真实 p/q 对账定位能够校准的误差。没有足够的增益上界就不动代码。相比更复杂的强化学习系统，**把评分器、实际采样概率及整题成功成本接通，会提高每一次后续模型改造的可信度。**

原始资料、项目路径均嵌入对应章节；外部性能结果均按论文条件标识，全部候选是拟议实验，非本机结果。CPU 合成数值测试已实际完成；其结论只适用于注明的理想模型。本文不要求推翻当前 v526 的计划和停止生产决定。
