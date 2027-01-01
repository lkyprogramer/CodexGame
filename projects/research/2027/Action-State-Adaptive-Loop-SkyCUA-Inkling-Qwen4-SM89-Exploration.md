# Action-State Adaptive Loop（ASAL）
## 面向 RTX 4090 的隐状态决策、动作蒸馏与自适应循环推理独立探索方案

**版本：v1.0 | 2027-01-01 | 技术储备、未实施 | 只读审计后编制**

适用：Astral / inkling-4090-engine、Qwen4-35B-A3B 与 Inkling-2-Mini；单 RTX 4090 24 GiB（SM89）、62.5 GiB 可用主存、PCIe Gen3 ×16。目标不是重写引擎，也不是部署 SkyCUA，而是把可证的任务级计算节省转化为本地 Agent 的成功任务吞吐。依据两轮 6.2 Astra Max 双代理的论文、运行时与台账专项复核。所有实验为建议，尚无本机 ASAL 测量。

## 1. 执行摘要与研究判断

核心研究问题：**模型在较少显式思考、甚至较少内部递归计算时，是否已经拥有正确选择下一个有限动作所需的信息？如何可靠识别这一点，并保留完整慢路？**

过去引擎研究集中于每 token 更快、每次 verify 接受更多 token、减少 KV、降低循环遍数。ASAL 将优化目标提升到每次正确动作和每个成功任务的总成本。不能把降低 token 数与降低模型质量混为一谈，也不应把已失败的 C32 重命名后重新启动。建议在完整 Qwen4/R3 原生前向上增加只读动作状态读出，在证明动作级信号后才能探索动态循环。

| 优先级 | 工作 | 决策 |
|---|---|---|
| P0 | 真实轨迹中的可证完成与动作边界，独立验收和终止格式 | CPU 即可启动，复用现有任务框架 |
| P0 | 记录动作选择的计算占比、重复决策覆盖率、失败尾部 | 先证实端到端节省上限 |
| P1 | 线性 head / 候选评分 + Pre-Action Hidden State 蒸馏 | 只读、影子模式；完整原生模型计算 |
| P1 | 共享权重的快慢路径、规范动作 token 回填 | 验证缓存与 GDN/conv/loop 状态守恒 |
| P2 | Inkling 原生循环的动作级动态深度、局部决策 JEV | 单独新研究，不改全局 loop 默认 |
| P2 | 与 MTP/DFlash2/DSpark 并存及多会话公平性 | 真实主+双子 Agent 与任务质量门 |
| 远期 | 重用计划/有限动作接口扩展到 GUI/机器人仿真 | 仅在前述验证通过且有实际需求才开启 |

最有价值的区别是快路径不必是另一个模型：基础权重不变，外接一个很小的头；确定性操作更无需额外推理。对需要自由代码生成、复杂命令、未知环境规划的部分，仍交由完整语言路径。JEV 仅作为本地选择器的设计思想，不引入外部决策服务。

执行顺序：ASAL-00 → ASAL-01/02（CPU）→ ASAL-03（探针）→ ASAL-04（蒸馏）→ ASAL-05（回填与缓存验证）→ ASAL-06（循环深度）→ ASAL-07（集成验收）。每个阶段单独决定 GO/NO_GO/HOLD。研究文档不代表批准改代码、运行 GPU、训练权重或部署。先做独立低成本工作；GPU 实验须等当前 Z10/MQ/QXP 的既有窗口与门控完成，且由用户批准。

## 2. SkyCUA 的真实机制与边界

### 2.1 论文与实现

正式论文：SkyCUA: Towards Real-Time Computer-Use Agents，arXiv:2612.48821v1，2026-12-30。官方仓库固定提交 41490cd327296e3fdfae4b166487cea679f2cfa6；官方模型 SkyCUA-27B 固定 776b59b67a309a631ce18260904ab1b257b3dd58；数据固定 947aec8c8a281b99d400b338896d17f8aff143b2。源码及公开模型卡/数据卡标 Apache-2.0；截图单体权利另行审查。论文报告有 9B 和 27B，当前官方集合只核实到 27B 权重，9B 不属于可直接部署的已验证资产。

- 基座分别为 UI-Venus-2-9B 与 Qwen3.8-27B；冻结基座。快路为 LoRA、8 个学习得到的 thinking slots 和 1 个 action slot，一次前向读出动作状态。8 个槽不是 8 次顺序 loop，也并非纯线性读出原始未训练 LLM。
- 快路以有限动作分布输出 operation、键、滚轮、结束、坐标等。空间定位以动作查询与视觉特征的 pointer，加各 full attention 层 post-RoPE Q/K 的带正负号、依查询调整的融合；9B 128 张注意力图/8 层，27B 384 张/16 层。32×32 patch 再细化为 8×8 网格，正确选中 cell 时每轴坐标量化误差最多 2 像素。这一几何机制不是通用 LLM 工具选择的新先验。
- 自由参数如文本输入仍经语言头自回归生成。也就是说结构化输出不能消灭任意文本生成。
- 慢路关闭快路 adapter，取消学习槽，还原原生 causal mask，生成显式思考与命令；替换快提案后只执行一个动作，可留下短计划供下一次观察使用。
- 退出/升级依据有限动作概率分布的归一化熵、top2 间距、空间熵及重复动作无进展。即便高置信也可能需要升级，不能以置信度代替独立状态验收。
- 9B full-attention 快路径允许双向前缀，而 GDN/可选文本写入仍为 causal；新截图可改变旧 hidden 与 K/V。网络权重共享不等于状态共享。

### 2.2 蒸馏关键：对齐动作之前的决策状态

教师输入 (观察历史 x, 显式理由 r)，取第一个命令 token **之前**的 hidden h_teacher。学生仅见 x 与已训练 slots，预测动作，并向冻结的教师状态对齐：

L = L_action + λ·mask_valid·[1 − cos(h_student, stopgrad(h_teacher)) + 0.1·SmoothL1(LN(h_student), LN(stopgrad(h_teacher)))]

λ 等超参应以原论文/实现版本为准；上式概括方法，非原样重现全部监督。27B 阶段三 71,827 条中 39,612 条具教师字段；其余仍有动作监督。阶段一约 88,955 grounding 行，阶段二 96,000 action exposures（可重复），阶段四 28,712 handoff + 9,600 collaboration；不是可相加的唯一数据量。阶段四可用上一次慢路给出的短计划，并有可选去计划蒸馏。论文没有单项消融能证明全部收益专属于 hidden 蒸馏。教师错也要识别；动作正确还不等于整个任务正确。

本地启示：对于点击/选择这样的封闭动作，长思考文本可以被监督成状态；但 Qwen4/Inkling 的操作空间、模型架构、证据边界不同，不能复制头权重。研究首先验证冻结原模型的 hidden 是否足够，再决定需要学习槽或 LoRA。

### 2.3 性能与质量：对照是真实任务，不是 tok/s

| 模型 / 任务 | 原生显式推理 | SkyCUA | 变化 |
|---|---:|---:|---|
| 27B WebArena-282 | 54.26%，134.0s | 62.77%，32.8s | +8.51pp，模型时间 4.09× |
| 27B OSWorld-50 | 57.62%，307.1s | 65.62%，75.9s | +8.00pp，4.04× |
| 27B ScaleWoB-162 | 77.78%，35.74s | 84.57%，8.23s | +6.79pp，4.34× |
| 27B WebGames-22 | 63.64%，687.4s | 54.55%，151.8s | −9.09pp，4.53× |
| 9B WebArena-282 | 55.32%，38.77s | 58.16%，21.2s | +2.84pp，1.83× |
| 9B ScaleWoB-162 | 74.07%，18.73s | 77.78%，2.78s | +3.71pp，6.74× |

OSWorld 是平均分（可分项得分），不能当完整成功概率。论文时间包括慢路调用，但排除环境等待，并非端到端相同轨迹。27B WebArena Native Direct 跳过思考仅 40.78%，说明把 effort 调成 off 不等于成功蒸馏。游戏质量有明确退步；9B单屏 OSWorld-G 74.29→65.60、ScreenSpot-Pro 70.84→60.59。60 FPS 游戏中的单次决策约68–69ms（约14.5Hz），非60Hz控制器；没有硬实时机器人证明。长历史 80–99 步视觉编码缓存+graph 改进 27B 1566.7→440.1ms，9B 545.1→161.3ms，与上述任务级加速不应相乘。

### 2.4 4090 现实部署

官方 27B 基座 55,563,006,776 bytes（51.747 GiB），策略 1,403,335,188 bytes（1.307 GiB），合计 53.054 GiB 未含 KV/activation。9B 18GB BF16、4.5GB INT4；27B 54GB BF16、13.5GB INT4均只是参数数×位宽的理论十进制裸权重。官方 qwen35_engine.py L38–70 要求 dense BF16 weights，支持 BF16/FP8 KV，拒绝 quantization/quantization_config，默认 max_num_seqs=1、单 rank、至少2GiB KV。policy.py 的快慢路线持同一锁，非同卡并发的证明。原样 27B 不适合 24GiB；INT4 转换需另外验证 LoRA、action head、投影/坐标/attention mask、运行时。故 ASAL 优先改造已有模型的动作接口而非移植完整 GUI 服务。

## 3. 本地版本锚定、已有结果和差异化研究

基线：inkling-4090-engine main 0e0f3e7041368a412c7a1033a574ce223da0e9dd；CodexGame 4090-report 3f333ab005f202bd06a5224223d33085a6d8da9b（v3.0.561），两者专项复核时对 main/4090-report 比较均 identical。Inkling 研究候选 c5b464c9aaa270a26cef6b1a81e3057130e8ce08 与 Qwen4 生产线分开。正式实验开工前必须重新记录 git rev-parse、工作树、模型/draft SHA、服务 preset、tokenizer、driver、实际显存；不要以本文固定 SHA 代替未来现场校验。

| 本地项目现状 | 实测或证据 | ASAL 关系 |
|---|---|---|
| Qwen4 35B MoE 混合专家精度 GSQ-RCO，FP8 KV、QSA、CPU PLE、DFlash2 | Z10 精度提升候选 +1.990GiB；MQ真实任务和QXP两小时压力尚待验 | 优先守质量和长会话；不切换权重 |
| 2 会话长历史 QXP | 342,064 tokens，P90 414ms，min idle531MiB，容量底线448MiB，余83MiB | 新 head/graph 额外峰值须重测；不凭旧4GB预算推断 |
| 并发 M4c | 12/12三路，371/371请求、478次合法工具调用，只有8/12任务过关 | 真任务比 API/JSON 合法重要；可证完成是直接突破点 |
| M4x 补充 | 新引擎22/24，旧21/24；新引擎合计30/36，其中4/6失败仅多写 | 格式恢复反事实34/36，非新实测；独立内容/格式门 |
| Thinkingless | high 208单轮原生205→206，通过样本单位成本4.56→4.00s；xhigh token比率0.969未到门 | 真实工具4遍尚待测；本路线不换默认xhigh |
| Inkling C32 | 短答案 KL gap 闭合95.4%，控制器+查询28.42M/54MiB BF16；R2整题0/48，C32-R2 7/48，R3 48/48 | 不能从短答/teacher-forced推断长任务；C32关闭 |
| C32 整题时间 | R2 939.96s；C32-R2 442.02s；R3 142.81s（各48题） | C32/R3每成功任务约63.15 vs2.98s，约21.2×差距 |
| T58 | A1 R1/R2 vs R3一致率70.43%/75.91%，KL .7058/.4823；margin+Δ21范数早退失配1.42%、均2.225遍；A4失配1.03%、均1.596遍，1%门未过 | 仅 teacher-forced 乐观边界；不再扫旧 token 早退门 |
| T58 LoopCD | A1 固定3遍隐增量余弦中位−.029；A4可变遍−.456；外推失败 | 不假设循环自然收敛、不能把步数和思考质量等同 |
| R17 | A1降深预填/last-loop copy 8K/32K/130944 KL .02803/.06211/.06361，全部失败 | 不复制浅 pass 缓存冒充深 pass |
| R4-B/T34 | 跨遍 KV容量线、精确深度自推测 | 独立既有路线；ASAL 是动作级语义，不能用名字覆盖旧实验 |
| Jev 旧计划 v3.0.19 | DEFERRED：原来只在请求前选2/3遍，远端延迟、成本、题面隐私 | 仅借鉴本地有限决策头，不恢复远端 Jev |
| v465 输出预算 | engine 有 thinking_token_budget/thinking_budget、16,384兜底；非策略路由 | 保持同一 effort，受控预算作为低成本对照，不新增重复机制 |

M4c 四轮失败具体为 s4t2/s5t2 内容正确但 ALL DONE 后加总结；s5t1 缺类型标注且多写；s3t2 raises 检查遗漏。对于前两轮，仅格式化可能将8/12变为10/12（旧门10），但只能作为反事实，旧台账 FAIL 不更改。M4x+M4c 30/36→34/36亦仅为反事实最大可恢复数，不能将这部分质量恢复算作动作头收益。关键方法：独立验收随后决定是否完成；若测试 PASS 后文件再被改，旧 PASS 必须作废。

## 4. ASAL 总体架构与约束

### 4.1 两个维度而非硬绑定三级

维度A是动作输出机制：确定性规则 / 选择器 / 自由语言。维度B是投入计算：完整原生前向、不同循环深度、完整语言思考。MTP/DFlash2/DSpark 是加速语言解码的正交能力，不能作为高质量推理本身的证明。

~~~text
真实当前观察 + 请求契约 + 已验证证据
    |
    |- L0: 可证规则（CPU，零增加模型前向）
    |     -> 满足前置条件的有限直接动作/终止格式
    |
    |- L1: 原生完整前向共享权重 + action-state readout
    |     -> 合法候选集合 -> 置信度、事实新鲜度、安全校验
    |
    |- L2: [仅 Inkling 研究] 深度候选 R1/R2/R3
    |     -> 在隔离状态内继续 extra pass -> gate
    |
    '- L3: 完整 xhigh/R3 语言推理 + 原有 spec
          -> 生成复杂参数、处理不确定性
                 |
    所有路径统一走 prepare -> validate -> commit once
                 |
    执行动作 -> 观察真实结果 -> 进度验收 -> 下一决策
~~~

只有 L0/L1 可以在当前前期实验中进入测试。L2 是未来经实际因果证据才允许的研究；L3 永远保留原生慢路。决策头可以建议 VERIFY、CONTINUE、DEFER、STOP 但 STOP 不能自行证明任务正确。实际任务未完成或证据过期必须继续/升级。执行终止只能遵循本次明确契约，不能普遍强制 ALL DONE。

### 4.2 有限动作与候选边界

首版动作枚举（建议，不是已实现接口）：READ_EXISTING, SEARCH_EXISTING, RUN_KNOWN_TEST, CHECK_ARTIFACT, CONTINUE, DEFER, FINISH. 选择的是**外部已枚举的合法候选 ID**，并非直接输出任意路径/命令。工具定义、参数类型、权限、实际工作目录、状态版本由 harness 验证；已有工具集合不改。任意 shell、write、网络发布、删除、安装、权限升级、派发外部工作等不从 head 自动执行。若需要新的路径或自由参数，升到 L3 原生路径。空候选、候选歧义、缺权限一律拒绝升级。仅调度器能发出已获授权执行的一次动作。

### 4.3 数据接口与执行状态机（拟议）

~~~text
Snapshot:
  task_id, conversation_id, request_id, generation, observation_version
  model_id, weights_sha, tokenizer_sha, engine_sha, template_sha
  effort, loop_depth, prefix_tokens_hash, state_hash
  tool_schema_hash, candidate_set_hash, capability_mask
  artifact_revision, evidence_ids[], timestamp

Candidate:
  id, action_type, canonical_args, precondition_hash, read_only,
  approval_state, effects_class, expected_evidence

Decision:
  snapshot_hash, candidate_id OR DEFER, logits, calibrated_risk,
  route, reason_codes, compute_budget, nonce

Receipt:
  task_id, decision_nonce, observed_revision, actual_tool_outcome,
  verifier_result, latency_ms, failure_class, final_success
~~~

Prepare 不执行；validate 比较当前 snapshot、revision、候选与权限；commit 使用唯一 nonce 幂等去重。慢路替换旧 proposal，不重复已有工具副作用。同一 task 多个 session 并发时 receipt 与 state 按 session/request/generation 隔离，不能采到别人的工具结果。结果返回后才能更新观察权威版本。取消、超时、断连、工具失败不能缓存为成功；重试可能重复副作用，先查询已提交状态而非盲执行。

### 4.4 缓存与回填：最重要工程门

共享基座权重不保证跨路径 KV 等价。若 adapter、mask、position、RoPE、depth、quant、模板、prefix、工具定义或 sampling 语义不同，应隔离缓存 identity。可重用静态视觉特征不意味着 decoder state 相同。Qwen4 effort 出现在模板最前部（工具、system 前），切 effort 可能让200K前缀全部失效。首版保持 xhigh、原始 causal mask、完整候选 token 流；只在同一因果状态上读取 head。

选择动作后若未来仍为原生文本会话，需由既有 tokenizer/template 序列化规范 action token，批量 teacher-forced 回填并提交完整 KV/GDN/conv/position/RNG/rollback 边界。不能只追加 JSON 给客户端而让服务缓存落后，也不能把选择器未接受的动作提交给模型。当前引擎的 tool 文本可能是 XML-ish 标记转结构事件，不是逐字生成 OpenAI JSON；以实际 canonical token 统计。若执行选择器动作与原本 native 输出不同，不宣称逐 token 无损。针对**同一已固定规范动作 token 序列**，应验证回填与原生逐 token teacher-forcing 的 logits/state 一致（适用已有数值合同），其后的 token 比较必须以相同 canonical 历史为准。对随机采样保留既有分布正确性门，不用同 seed identity 冒充等价。

对 Inkling/Qwen4 looped visit，额外遍有独立 state_slot。不可直接拿 R1/R2 的 GDN、short conv、注意力页、索引当成 R3 提交。当前阶段记录各遍 hidden 仍必须完成所有原生状态计算；若未来要提前决策同时维持精确语义，深层状态可在动作准备/独立试验中补算，但时间与显存计入，不能报告理论免费节省。没有完整状态 oracle，禁止 live early-exit。

## 5. 研究假设与统计设计

H0：有限动作 head 不能超过规则和原生候选评分，额外开销使单位成功耗时没有实质下降。
H1：在真实可证状态下，完整模型的 pre-action hidden 足以可靠选择有限动作，避免大量理由或重复工具调用。
H2：从同底座教师显式思考后的 pre-action state 获得的监督，比仅有动作标签的 head 有额外收益。
H3：固定任务难度/状态/候选后，R1/R2 的动作信号可先于完整语言答案形成，足以决定是否值得增加 latent pass。
H4：不破坏缓存和质量的共享权重路径能改善主+双子 Agent 的服务吞吐及 P95，而不是只改善单步内核或总 token 速度。

定义动作正确率必须以真实可审计过关的操作与结果为标签，不仅是教师选择。当多个动作均合理时可用合法集合和等价结果判别，不能把同一个教师的字面选择当唯一真值。高风险或缺证据样本标签 DEFER。错误分类：操作选错/参数错/过期状态/越权/错误终止/无进展重复/预算耗尽/服务状态错/质量退步。

### 5.1 Jev 的边界直接进入负对照

论文 What Can't Jev Decide? (arXiv:2610.24929v1)：记录检索20K、64候选表现好，但同一用户多次更新后错误增加，16次约53–80%。自身错误置信 AUROC .83，而过期摘要继承错误 .53，k=2 .26；训练 handoff 对过期错误捕获约0→3–9%，显式思考模型拒绝约95%过期摘要。数字为作者设置，不是 Qwen4 实测。高置信错误的根因在观察状态，而非仅分类器。ASAL 的必测负样本：旧 PASS 在修改后仍在历史、旧文件被替换、工具 schema 已变、权限撤销、其他会话 receipt 混入、测试部分通过但关键 raises 失败。所有快路径先检索已验证事实，绝不把模型 confidence 当权限或验收。

### 5.2 数据划分与真值

训练/校准/留出按独立任务、整段 conversation、项目/环境快照族划分。不能随机切 token 或同一轨迹中的近邻 step 分给训练和测试。为每个任务记录观察在当时可获得的证据；事后测试结果只作标签，不作在线特征。含 held-out 未见源码项目、任务模板、工具组合；冻结候选集合/阈值/seed/统计方法后才打开最终测试。教师只用本地授权材料，不向外部 API 发送私有代码。采样对照在冻结的 sandbox 中运行，真实工具副作用隔离、不可并行更改同一任务状态。保存日志脱敏、只保留必要数据，哈希锚定。

样本设计：先 M4c 四失败+8成功和 M4x 的36轮；再历史 TaskBench 55×5 的真实任务；按短/长上下文、难度、任务种类、单/多会话分层。小样本仅用于找机制，不作生产门。建议最终至少300个独立且被快路径接受的留出案例、零错误动作提交/零未经验证的执行（单侧95%二项上界约1−0.05^(1/300)=0.994%），簇内重复不计独立样本。对危险动作即使0/300也不能授权自动执行。质量非劣界由既有真实任务合同冻结；建议新增指标仍遵循现合同，不得以实验数据回填旧门。

## 6. 性能、资源预算与是否值得做

历史 TaskBench：55题×5，249/275成功，约86.7秒/成功；模型时间约28.7秒（历史 high 设置，不等于当前 xhigh/Z10）。以相同成本口径做说明性估算：模型占比约33.1%，非模型58s，若模型全部4×，T=58+28.7/4=65.175秒，整体最多1.330×。若只覆盖 model 计算20%，而该部分4×，节省4.305s，约4.97%；未扣除 head、验证、回填、错误升级和新增工具等待。不能照搬 SkyCUA 模型时间4×。

| 可加速模型时间占比 | 该部分2× | 该部分4× | 该部分消除（理论极限） |
|---:|---:|---:|---:|
| 20% | 3.31% | 4.97% | 6.62% |
| 40% | 6.62% | 9.93% | 13.24% |
| 60% | 9.93% | 14.90% | 19.86% |
| 100% | 16.55% | 24.83% | 33.10% |

以上为整任务墙钟节省而非实际跑分。以同一基线若欲达到10%净收益，4×快路且零开销要求至少覆盖约40.3%的原模型时间；有额外开销则更高。若节约的是失败后修复、重复测试或原先错误终止的二次执行，非模型时间也可改善，但须使用真实数据分开统计。

按事件计：
- T_base = T_prefill + T_thought + T_action_decode + T_verify + T_environment + T_retry + T_queue。
- T_ASAL = T_shared_prefix + T_observation + T_head + T_gate + T_canonical_replay + T_escalation + T_environment' + T_retry' + T_queue'。
- 同历史 K 个动作 token 的直接输出理论节省为 T_AR(K)−T_batched_replay(K)−T_head−T_gate，不含省去理由；必须用当前 graph/spec 测真实 token 延迟。
- 单步跳过100 tokens×3.5ms≈0.35s（仅举例，当前实际 accepted latency 需实测）。如果切路造成长前缀冷算10–18s，则必须淘汰此路径。
- 单任务指标 C = 所有尝试的墙钟总和 / verified successes；失败/重试/超时计入分子，零成功 C=∞。并报告吞吐、TTFT、ITL/暂停、P50/P90/P95、成功/小时、总GPU时间。并发按完整任务生命周期而非结束最早会话截断计数。

头体积示例：hidden_dim 4096、候选32，线性 FP16 4096×32×2≈256KiB（含bias另计）；MLP 4096→256→32 约2.02MiB FP16，不含校准、activations 和 graph buffer。具体 dim 按实际模型 config，不能偷用 SkyCUA 27B 的5120。64个候选的32位 logits仅256字节；不要每 token 把整个 hidden 拷CPU。收集 10K 个4096 BF16向量约78.1MiB/边界，R1/R2/R3三份约234.4MiB，教师 one more约312.5MiB，另加元数据与压缩。训练线性头优先 CPU 或离线现有 64GB RAM，避免启动整模型 GPU trainer。对于 QXP min idle531MiB/门448MiB 只余83MiB，提出首版单 head+静态 buffer峰值≤16MiB（建议上限，不是实测合同），任意新增 graph 或 KV 先 mock 压测。六/十二层 LoRA 或额外思考槽未经预算不做；一旦需要新增模型常驻元数据或副本，单独算峰值。保留生产现行 idle/稳定门，不因节省显存而强制降低上下文。

## 7. 实验路线和可执行任务

所有下述文件是拟议实验命名，先由执行者核对实际仓库布局；不得声称文件/命令已存在。建议独立实验分支与目录 ledger/tools/asal/，原始回执不可覆盖。每个 work package 输出 README、rules.json（预注册）、manifest.json、原始 JSONL、汇总 verdict.md、基线/实验 SHA 与命令；实验中止也保留 NO_GO/HOLD 的理由。引擎实验旗标默认为关闭（拟议 ASTRAL_ASAL_SHADOW、ASTRAL_ASAL_HEAD、ASTRAL_ASAL_REPLAY、ASTRAL_ASAL_DEPTH），flags 仅在独立 lab 使用，不注入生产 preset。

### ASAL-00：基线冻结与重复审计（CPU，0.5–1天）

- [ ] 重新拉取只读 main / 4090-report，记录准确版本、候选分支、model/draft hashes、模板、量化、host/gpu、driver、编译参数、CI、现行模型上下文及质量 gate。
- [ ] 把既有 C32/T58/R17/R4/T34/JEV/Thinkingless/M4c/M4x/QXP/MQ 结果链接固定，测试目录扫描避免重复。
- [ ] 明确 M4c 事后格式反事实与实时决策反事实不同；旧成绩永久保留。
- [ ] 复核原生 engine 部署状态与候选方案，禁止把已装但服务停止的文件称为线上切换。
- [ ] 冻结原有 GPU 队列与读权限；只有 CPU 数据工作可以先开展。
验收：baseline_manifest 与源记录一致；候选编号独立；任何差异需写 delta，不拿旧数字冒充现状。

### ASAL-01：轨迹重放和完成验证（CPU，1–2天）

建议新建 trace_import.py、verify_completion.py、test_verify_completion.py；输入脱敏现有轨迹，输出仅计算 counterfactual 的 Decision/Receipt，不运行真实工具。 
- [ ] 导入 M4c 四失败与8通过；新引擎 M4c+M4x 36轮，冻结内容/格式分立 oracle。
- [ ] A原生输出；B独立验收后固定结束格式（仅用户明确要求时）；C在决策时以当时可见证据判继续/终止，禁止读取未来结果。
- [ ] stale_pass_test：测试已通过→文件修改→上一轮PASS必须失效；fresh_pass_test：版本一致且要求皆通过才允许 FINISH。
- [ ] missing_requirement_test：遗漏类型标注、raises、部分测试未跑时拒绝完成；format_only_test：内容确证通过但多文字，允许按已承诺格式输出；preserve_freeform_test：用户未限制格式时不强制 ALL DONE。
- [ ] wrong_session_receipt、unknown_schema、unauthorized_write、timeout、cancel、repeated_nonce 均拒绝或升级；不得仅看退出码/测试数量。
- [ ] 记录 B 只能恢复格式，C 可节省或增加步骤的反事实；不把 B 的收益记成神经头价值。
验收：全部已知负控制拦截，正常控制无不必要拦截；用 fresh holdout 再验证，冻结函数规则。完成判定无法程序化的部分交给慢路或明确人工待验。

### ASAL-02：计算覆盖率与上界（CPU优先，1–2天）

建议 trace_cost.py、segments.jsonl、cost_report.md。记录模型、prefill、decode、工具、队列、重试真实耗时和生成的思考/动作 token 边界；不得拿整个 task 的时长当 head 机会。
- [ ] 对每一步标注 finite_choice / open_args / freeform / deterministic / unknown。计算 decision-time 可用候选比例、合法可验证比例、原模型时间占比和实际延迟。
- [ ] 分层：机械读/查/验证；复杂编程；长上下文一轮与交错子代理；失败尾部；相同 effort 的小 reasoning budget 对照。
- [ ] 用现有 v465 请求预算能力做 replay/mock 确认可识别字段（非上游未识别参数）；不要切换前缀变化的 effort。
- [ ] 计算不考虑门开销的上界、加入保守 overhead 的目标，以及失败导致 C 的分母变化；涵盖 2×/4×/完全消除三种情景。
- [ ] 如果在独立任务上连理论上界都达不到10%，暂停神经动作头，仅保留可证完成与实际低成本方案。
验收：覆盖率分母明确、有效可证数据足够、至少一个重复动作类别在合理开销下有≥10%单位成功成本节省希望，而非从短 JSON 猜测。

### ASAL-03：原生完整前向的只读动作探针（CPU训练；GPU数据获取须等待批准，2–4天）

源码候选位置：已有 Inkling probe.rs（原生 LM head lens，状态只读）；Qwen4 session.rs LayerDump/Trace；plan.rs L190–246 额外 loop state_slot；按实际分支查路径与精确函数。新增 lab-only export，不改变原生 token 或状态，默认关闭。建议 dump_action_states.rs、fit_action_probe.py、eval_action_probe.py、test_probe_shape.py。
- [ ] 明确保留哪些位置：动作开始前，观察结束后；teacher 的 rationale 后第一个命令 token 前；R1/R2/R3 对应同 token 和物理/虚拟层，禁止跨错位置或从答案之后泄漏。
- [ ] 为同一 observation 记录同原生底座/同量化的 hidden、候选 masked logits、层/遍索引、事实版本；只读采样、仅边界导出、无常驻大张量。
- [ ] A确定性规则；B原生在给定候选中的首词/受限评分（合法 token 多子词完整评分；避免首词碰撞）；C线性分类；D轻量 MLP；E随机等维/随机标签控制。候选ID随机排列检验位置偏差。
- [ ] 训练按任务级拆分。report class balance、macro metrics、defer覆盖、risk–coverage曲线、ECE/Brier、AUROC，以及每类错因。校准集独立，最终留出不扫阈值。
- [ ] 无 flag 与 shadow flag 同一 prompt、seed、quant、context 的原生输出及状态一致性检查；probe 额外时延/显存须记录。
- [ ] 状态标签来源：教师提出动作，只有独立验证结果合格才作为监督；教师错/状态缺失标 defer。等效合法动作可多标签，不把 teacher-match 当 success。
验收：冻结阈值的独立留出优于简单规则/原生候选分数，负控制被识别，覆盖能支持成本门；若不成立止步，勿训练 adapter。

### ASAL-04：Pre-Action Hidden State 蒸馏（3–6天研究候选）

先进行 heads-only 及轻量投影，尽量不改变底座。对冻结 hidden 的学生 h_s 直接最小化差距不能改变 h_s，应显式学习小 projection g(h_s) 作为 head 输入；不能把冻结 hidden 上无梯度的 loss 当蒸馏成功。若需 learned slot/LoRA，单独实验并改变 cache 命名空间。
- [ ] 同一基础模型 teacher: full R3 或 Qwen4 xhigh + rationale 的 pre-action hidden；student: 同一可得观察，无教师当前 rationale。不同 model hidden_dim 不可直接作 raw L2。
- [ ] 匹配训练数据、候选集合、预算和参数量，对比 hard CE-only、CE+teacher logits、CE+hidden KD、随机等范数 teacher、后动作 hidden 泄漏负控制（仅验证评估能识别，不能投入训练）。 
- [ ] 初始 g 为线性或小 bottleneck，λ在训练/校准集固定网格 [0,0.1,0.3,1]（建议），soft targets 只来自合法候选；冻结teacher和原模型，记录梯度非零路径、trainable param、显存/耗时。
- [ ] 因果微实验：成对仅改变一个事实（文件 A→B、测试 PASS→FAIL、证据新鲜→旧、schema 版本变化），观察正确动作翻转。一组交换相应 hidden 至影子head；另一组等范数随机/无关任务状态。影子头读出可证 head 依赖某信息，不足以证明循环实际复用。
- [ ] 真正跨 loop 因果检验需在隔离副本分别重演同样状态，只 patch 一个中间表示，后续全深度层照常读出；对照相同输入原生、等范数随机、无关任务；不提交影子状态。比较中间动作方向变化与最终 verified outcome。
- [ ] 测过期输入、对抗候选、提示注入、反复失败且高置信、不可见真实结果、人工低置信；不用训练集拟合后直接上线。
- [ ] 如果 CE-only 相当或更强、蒸馏无显著增量、最终任务无改善，停止蒸馏；优先廉价线性读出。
验收：相对于最佳未蒸馏基线，留出 risk–coverage 与真实成功成本有实质改善；不能用短答 KL 作为终点；同一个高置信 head 错误增加则拒绝。

### ASAL-05：缓存安全的动作回填与升级（独立引擎 lab，2–5天）

建议 fixture canonical_action_roundtrip.json、test_action_state_replay.rs，接口 proposal/validate/commit 必须先写独立测试。源码只在批准后的实验分支修改。
- [ ] Freeze canonical encoding (现有 chat template + tool writer/parser)，测试有限候选ID→规范 token→Chat/Responses 流事件和工具参数。
- [ ] A native 单token teacher-force，B batched replay 相同规范 token 序列；比 KV/KSA索引/conv/GDN/loop slots、位置编码、下一 token logits；使用原数值验收门（greedy 固定相同状态对照；sample按分布语义）。
- [ ] Replay 包含被采纳动作、被拒提案、取消、升级失败、恢复、长上下文 ring wrap、prefix COW、parking swap、session epoch changes、重复 nonce；必须未验证提案零提交，恢复状态对照无污染。
- [ ] cache identity 包含 base/model/draft quant+hash、adapter、mask、effort/template、loop depth/slot layout、tokens/pos、session salt。只读 head 不改变前缀则保持原 cache；若学习槽/LoRA污染历史，隔离 namespace 或重算，实际成本纳入。
- [ ] 保留 raw native 路径及端到端 Chat/Responses/Pi/Codex 兼容。分类器不能自动更改用户工具权限、生成纯文本之外未授权动作、泄漏隐藏思考。
- [ ] ABBA 测 K=1/4/8/16/32/64 canonical token 回填，在8K/32K/128K/实际最大上下文；记录 TTFT/ITL、cache hit、T_head/T_gate/T_replay/T_AR、GPU peak/idle、fresh state compare。
- [ ] 如果 gap 只节省输出串约几十ms、但引入重算或冲突，回退 native；禁止为P0规则引入 GPU 热路径开销。
验收：所有语义回归门、独立副作用幂等测试通过；默认 flags off 逐项恢复旧状态；candidate lane 额外显存满足现行 QXP/MQ 合同。

### ASAL-06：Action-State Adaptive Loop 动态深度（仅 Inkling独立研究，4–10天或 HOLD）

不是重开 C32，也不改变 Qwen4 正常层结构。先用 ASAL-03/04 数据只读分析：每个边界深度 d 的最优可用信息、正确候选集合、置信度校准和后验风险。R1、R2、R3 的动作信号图若不呈可靠改善，不得假设循环更多必然更好。
- [ ] 深度按完整观测、固定浅/深 pass、相同实际 input/候选比较；任务难度按原生 teacher 计算/真实步骤层次，预先分桶。 1×/2×/3×不是固定实际时间比例。
- [ ] 冻结风险预算，d=1 时若 state 等价/证据充足且 calibrated risk≤τ，只许在 shadow 提出动作；否则做下一遍到R2/R3；没有合法候选、冲突或无进展仍升完整语言慢路。
- [ ] 本地 JEV 候选选择与 adaptive gate 单独比较：规则、原生候选分、学习动作头、带深度信息 head、同 compute budget 的 native 短思考。远端 Jev 坚持 DEFERRED；不传私有题目。
- [ ] 研究结果拆两类：A全深状态仍需全部计算，提前决定仅可避免语言思考；B真省深层计算必须有完整 state ownership/补算协议，且经原生逐位/语义 oracle。若 B 仍需事后补齐，实际 GPU 时间列入，不重复计收益。
- [ ] 逐深度区分 prefill vs decode；禁止把R17失败的降深预填/last-loop copy继续当优化。保留 R4/T34 既有独立设计；只在它们合同允许状态等价时复用机制。
- [ ] 对 graph、状态快照、候选 action token replay 进行 cold/warm 测量，记录每条 lane 的真实循环数、重算成本、隐藏状态/动作内容、最终任务 成败。T58的 token一致和KL作为诊断，不作 ASAL 唯一门。
- [ ] 故障负控制：R1/R2出口一致高但最终任务错误、过期信息、置信高但局部目标误导、闭环反复、长上下文多次编辑。保留原生 R3 和 C32-R2 负控回放。
验收：仅当独立真实任务质量不退、时延门过、完整状态合同过，才允许隔离短窗口试运行；若仍需全部深度且额外成本抵消，停在 L1，禁止宣称实现提前退出。 

### ASAL-07：MTP/DFlash2、并发与最终决策（2–5天）

- [ ] 语言慢路原生 DFlash2/MTP/DSpark；有限动作无需草稿但 canonical replay 仍要计算，不变更 accept/reject、greedy verify、随机采样及 draft cache 语义。单独比较 plain/spec/ASAL-on-native/full routes，禁止把不同任务mix的 speedup相乘。
- [ ] 主 session 128K/实际接受上限附近 + 两短 session 8K/32K，另测两长上下文和冷历史压力；同任务同模型同effort，顺序、既有调度、ASAL shadow、ASAL active对照。不能把原3×170K容量候选当已经上线。
- [ ] 测 12轮 M4c 客户端重放、fresh heldout、TaskBench高难/长工具任务、两小时真实负载。3会话真实重叠，以会话ID识别；所有启动请求直到结束，最长暂停、TTFT P90、P95尾部/成功率、swap、min idle、replay/route开销、GPU吞吐、总墙钟。
- [ ] 对照原生相同预算和近期 Z10 真实任务合同；ABBA、至少3随机种子/重复，配对任务级 bootstrap（按独立 task cluster），报告CI和各类别不良变化。不能以单轮小样本或 teacher-forced数据替代。
- [ ] Freeze acceptance gate：不少于300独立被接受快路径样本零未经验证的提交、所有必失败负控制拦截；既有质量门不退、新的每成功任务耗时下降≥10%，配对95% CI 的改善下界>0；建议控制 tail P95不恶化（阈值依现行服务合同），实际并发不掉，idle合规、无稳态驱逐（现行门适用）。
- [ ] 发布判定 GO / HOLD / NO_GO：GO 仅指可继续隔离候选测试；生产试点由用户批准且先 canary，再独立回滚演练。无批准不修改生产代码、模型、服务、台账旧结果。
验收：完整机器可复查包（manifest、raw logs、rules、verdict、质量/显存/时延对照、关闭 flags 恢复原生）；结论以 per-success而非 tok/s 为主。

## 8. 实验矩阵与验收合同汇总

| 对照 | 目的 | 状态/权重 | 执行模式 |
|---|---|---|---|
| B0 原生 | 强质量与性能基线 | Z10或验收指定基线 / Inkling R3 | 现有 xhigh/spec |
| B1 确定性 verifier+格式 | 把可证完成与模型泛化分开 | 不改变模型 | CPU replay |
| B2 原生选项评分 | 不增加模型训练的强对照 | 原生全深 | shadow |
| B3 同effort预算控制 | 排除仅预算缩短效应 | 同模型同prefix | lab |
| A1 Linear head | 信息可解码性 | 原生全深度 | shadow |
| A2 MLP同参数量 | 非线性分类增量 | 原生全深度 | shadow |
| A3 Hidden KD | 蒸馏增量 | 冻结底座 | shadow |
| A4 低深动作提案 | 测是否值得增加循环 | R1/R2/R3记录，保持状态全算 | shadow |
| A5 canonical replay | 节省串行 token 的真实成本 | 完整物理 state | isolated |
| A6 dynamic gate | 真正 ASAL | 状态等价已证明 | isolated |
| A7 with spec + concurrent | 端到端成功吞吐 | 同量化/草稿 | isolated |
| N1–N6 | stale PASS、wrong session、schema改变、拒绝、重复副作用、随机状态 | 故意反事实 | 必须拒绝或升级 |

主要指标：
1. 功能正确：合法候选 mask，参数完整类型，权限和版本绑定，提交幂等，工具实际效果验证，失败必须显式。
2. 状态正确：KV/QSA/GDN/conv/loop slots/位置与 canonical token 序列一致；同一原生语义下 deterministic 对照；采样按既有分布合同。
3. 质量：任务全项成功，真实编程与工具，长上下文与多会话质量不退；单步分类准确、KL、ECE仅诊断。
4. 风险：快路接受覆盖率、false accept、false reject、升级率、误动作代价、接管后是否完成、从高置信过期状态恢复。
5. 性能：wall seconds/verified success净降≥10%；配对CI；总吞吐、ITL/TTFT、P95/P99、失败耗时、队列公平性。 
6. 显存与容量：保持当前合同的可用上下文、会话隔离和 idle 余量；含新增所有常驻head、临时张量、graph/allocator池、候选回填峰值。如果新基线变化，按最新更严格合同执行。
7. 可重复：日期、SHA、模型权重、重复次数、GPU driver、实际测试参数、seed、顺序、日志完整、缺测明示。不得选最优一轮。
8. 默认保障：flags默认off，不通过任何门保持旧实现；临时数据不发布私有代码或原始用户输入。

## 9. 代码对照定位与工程分工

| 领域 | 已有/外部位置 | 新工作的边界 |
|---|---|---|
| SkyCUA teacher | src/skycua/teacher_boundary.py L29–61 | 教师提取边界、stopgrad，实现本地同底座 |
| SkyCUA heads | src/skycua/serving/vllm_unified/vllm_overlay/heads.py L10–45 | 只借有限选项与读出理念 |
| SkyCUA router | src/skycua/serving/policy.py L139–150、L529–602 | 独立状态、风险、进度和回退 |
| SkyCUA fast state | qwen35_fast.py L97–138、L222–244 | 区分slots/掩码、独立GDN、自由参数仍生成 |
| SkyCUA writer | qwen35_gdn.py L37–50 | clone临时conv/recurrent，避免污染graph静态状态 |
| 本地 Qwen4 plan | crates/model/src/qwen4/plan.rs L190–246 | 额外 loop visit独立 state_slot；不可浅深互换 |
| 本地 probe/session | Inkling probe.rs L109–118；Q4 session.rs LayerDump/Trace L527–583 | 先复用已有只读诊断，不重造整套 |
| 本地模板 | qwen4chat.rs L602–623 | effort在前，快慢保持同prefix；实际路径按固定SHA定位 |
| 本地工具 | qwen4chat.rs/engine现有 Chat+Responses 路线 | 复用 canonical parser/writer 而非新协议 |
| 本地 M4c/TaskBench | ledger/tools/q4/results/及既有rules | 本次新增实验不覆盖旧验收 |

开发可分工：A 数据与验收（ASAL-00–02）；B 冻结状态探针和蒸馏（ASAL-03–04）；C 缓存和协议正确性（ASAL-05）；D 循环研究（ASAL-06）和集成（ASAL-07）。A/B/C 可在离线固定接口上并行，D 必须等质量与状态门。独立 reviewer 不参与训练、阈值调优或留出集选择。评审先查实际路径/fixture，再查语义、风险、性能，不以实现者报告代替机器回执。

建议未来执行时每个包独立提交、只修改实验路径；GPU窗口限定占用并记录 production guard。关键接口/状态机先写失败测试并验证再实现；不要因早期性能不足不断调门槛。若独立审计发现已有功能，改为仅新增覆盖缺口，不照搬文件名新建一套。

## 10. 失败模式、隔离与回滚

| 风险 | 检测与处置 |
|---|---|
| 完成器把格式变正确但任务未完成 | 验收内容优先；验证证据绑定当前 artifact revision；缺证据禁止终止 |
| 置信度高但观察过期 | 版本/hash/工具schema/状态freshness，负控 stale PASS；升级完整慢路 |
| 分类正确但参数不正确 | 仅选择已枚举完整合法候选；schema、权限、工作区和前置条件验证 |
| 误执行两次 | 单 nonce commit once；慢路未实际执行前替换提案；取消和恢复幂等 |
| 快慢权重共享但KV语义破坏 | 缓存 identity、规范token回填、状态oracle，切路隔离 |
| 浅遍状态污染深遍 | 全深写入为首阶段默认；缺少精确补算协议不得部署 early exit |
| 教师/标签偏置 | 独立环境真值、hard CE与蒸馏对照、教师失败标DEFER；划分按任务世界 |
| 性能只改善微基准 | 记录总耗时/失败/等待/重算、固定真实任务、ABBA、CI |
| 并发互相影响或OOM | 保持服务容量门；主+双子真实流量；min idle/evictions/恢复检查 |
| 隐状态或日志泄露私有信息 | 本地最小采集；脱敏、访问控制、隔离留出；不用远端Jev |
| 过度工程化 | CPU规则/原生选项优先；学到的head无净增量停止；不独立新造 Context Engine |

回滚：停止实验请求、禁用所有 ASAL flags、关闭 lab shadow exporter、恢复基线二进制/配置 hash，丢弃仅实验 namespace 的 state 与 head，不删除生产 cache、权重或原台账。确认原生请求 smoke、既有服务测试、并发及数值检查结果，再记录实验失败与复现条件。未做生产变更则不执行任何生产重启。

## 11. 研究价值及论文可能性

ASAL 的研究创新不能仅是“给 LLM 加分类头”，因为 Jev、GUI-Actor、GUI-PRISM、SkyCUA 等已存在 one-pass 或 fast/slow 方法。潜在独立贡献应在于 **原生循环模型上动作语义出现的深度、任务状态验证、可安全回填的跨路径 state、质量约束下的真实 Agent 成本**。

可发表的问题：
- 在固定模型与观测条件下，动作级可解码性是否先于完整语言解答出现？与任务难度、候选数、历史更新次数之间是否有定量关系？
- Pre-action teacher hidden alignment 是否改善原生 recurrence 的动作决策，而不是只提升 next token 或短答 KL？因果干预能否复现正确动作翻转？
- 在 24GiB 资源约束和长会话并发下，联合 risk–coverage + state-safety gate 能否实现可观的每成功任务加速而维持质量？
- 若非劣：发布固定基线、完整 trace schema、数据分层、误放概率区间、失败案例和状态守恒测试。若 NO_GO：同样可形成有价值的可复现实验发现，特别是“隐态可解码但不能安全提前决定”的证据。

论文仅为未来可能性。先进行相关工作系统检索（包括本报告列出的原始论文），复查新颖性及许可证，不能从已有实验口头承诺发表。推荐将 ASAL-01/02 定为首个2–4天 CPU 工作包；之后按基线与 GPU 空闲窗口决定是否前进，最长候选研发需数周而非立即上线。优先完成原有 Z10/MQ/QXP 质量工作。

## 12. 原始来源索引（固定版本优先）

### 论文、项目、模型
1. [SkyCUA 正式论文](https://arxiv.org/html/2612.48821v1)，§3.1–3.4、§4、附录A.2/B.3。
2. [SkyCUA Table4](https://arxiv.org/html/2612.48821v1#S4.T4)
3. [SkyCUA 固定仓库](https://github.com/Accio-org/SkyCUA/tree/41490cd327296e3fdfae4b166487cea679f2cfa6)
4. [教师边界代码](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/teacher_boundary.py#L29-L61)
5. [快慢路由](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/policy.py#L529-L602)
6. [置信度读出](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/policy.py#L139-L150)
7. [统一引擎与量化限制](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/vllm_unified/qwen35_engine.py#L38-L70)
8. [head](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/vllm_unified/vllm_overlay/heads.py#L10-L45)
9. [fast 独立状态](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/vllm_unified/vllm_overlay/qwen35_fast.py#L97-L138)
10. [自由参数自回归](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/vllm_unified/vllm_overlay/qwen35_fast.py#L222-L244)
11. [GDN writer 状态拷贝](https://github.com/Accio-org/SkyCUA/blob/41490cd327296e3fdfae4b166487cea679f2cfa6/src/skycua/serving/vllm_unified/vllm_overlay/qwen35_gdn.py#L37-L50)
12. [官方模型集合](https://huggingface.co/collections/Accio-Lab/skycua)
13. [27B固定 config](https://huggingface.co/Accio-Lab/SkyCUA-27B/blob/776b59b67a309a631ce18260904ab1b257b3dd58/config.json)
14. [27B策略 config](https://huggingface.co/Accio-Lab/SkyCUA-27B/blob/776b59b67a309a631ce18260904ab1b257b3dd58/policy/config.json)
15. [Jev 的局限性论文](https://arxiv.org/abs/2610.24929)
16. [Jev §5](https://arxiv.org/html/2610.24929v1#S5)
17. [Implicit chain of thought reasoning via knowledge distillation，相关先行研究](https://arxiv.org/abs/2311.01460)
18. [Training large language models to reason in a continuous latent space，相关先行研究](https://arxiv.org/abs/2412.06769)
19. [GUI-PRISM，论文所引动作解码相关工作](https://arxiv.org/abs/2611.32097)
20. [Recurrent latent visual search，论文所引循环相关工作](https://arxiv.org/abs/2610.05185)
以上17–20用作后续相关工作索引，不声称本报告完成独立全面复现实验。

### 用户引擎与台账
21. [引擎固定 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd)
22. [台账固定 v561](https://github.com/lkyprogramer/CodexGame/tree/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger)
23. [M4c/M4x 原始回执](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_codex_client3_20261230/README.md)
24. [C32整题](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/c32_whole_question_20261228/README.md)
25. [T58 动态循环回执](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/t58/results/20261204T062834Z/verdict.txt)
26. [R17 长文 KL](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt)
27. [JEV 原计划 §6.5](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/projects/inkling/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md#L317-L323)
28. [JEV 暂缓明示](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/projects/inkling/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md#L1068)
29. [v3.0.19 原核实](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L276)
30. [Qwen4 loop visit 计划与 state slots](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/plan.rs#L190-L246)
31. [Thinkingless 结果](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/inkling_thinkingless_20261229/README.md)
32. [近期台账 CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/CHANGELOG.md)

**最终建议：先做 ASAL-00、01、02。** 如果真实任务不能支撑10%净收益，就保留可证完成与轻量验证，不训练复杂模型；如果支撑，则逐级证明隐藏态动作选择、蒸馏增量、缓存守恒和真正循环深度选择。ASAL 不是绕过质量门，而是让模型只在需要时消耗昂贵推理，同时确保每个动作都有可验证的依据。

