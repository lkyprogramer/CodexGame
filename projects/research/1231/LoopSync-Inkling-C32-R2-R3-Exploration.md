# LoopSync × Inkling-2-Mini：跨循环层内增量监督与 R2→R3 能力恢复探索方案

2026-12-31（北京时间）｜独立技术研究与执行手册｜状态：技术储备，NOT_RUN

> 本方案根据两路 Astra 6.2 Max 独立审计、原博客、当前引擎和实验台账整理。实施者应先复核最新台账、已批准的实验队列与冻结合同，再按任务执行；本文件不授权启动训练、申请计算资源、修改生产或自动部署。本文中的实验编号和新增门槛均为建议草案，非既有台账任务或已获准执行的合同。

**核心目标**：检验原生 Inkling 的第二遍可训练跨遍控制器，能否借助原生第三遍的同物理层中间计算信号，真正改善多 token 自由生成、终止行为、编程和工具任务效率；不是再靠单 token NLL、相似度或 token/s 证明 R2 等同于 R3。

**核心判断**：原版 LoopSync 的 R1→R3 辅助损失对旧 C32 可训练参数严格无梯度，已由用户此前 A100 实测独立佐证。对于用户当前的模型，建议新假设为 **R2 ← stop-gradient (原生 R3) 的层内增量监督**。先通过已有轨迹的独立诊断和小型可达性验证；只有预计能够弥补真实任务差距才另行立项。保持 R3 原生部署路径，不重开失败 C32，不动 Qwen4，不打断 Thinkingless 队列。

## 1. 决策摘要

| 优先级 | 工作包 | 是否需要训练/GPU | 进入条件 |
|---|---|---|---|
| P0 | LS-00 版本、旧实验和依赖收口 | 无 | 只读核对 |
| P0 | LS-01 明确层内更新并核对既有轨迹 | CPU优先；现有合法 full-state 轨迹不足时需另批准 capture | 数据有效、非重复 |
| P0 | LS-02 证明辅助梯度非零/负控为零 | 小型CPU或同模型最小 smoke，真模型需单独批准 | LS-01定义成立，现有 GPU 队列收口 |
| P1 | LS-03 固定 R3 teacher 与长生成数据合同 | 生成/训练窗口需要批准 | 有可靠训练数据和预算 |
| P1 | LS-04 等参等预算 C32-style 与 LoopSync 变体消融 | 需要训练 | 梯度、显存、评价门均成立 |
| P1 | LS-05 全任务验证与停止门 | 模型测试 | LS-04 有预注册显著收益 |
| P2 | LS-06 4090 量化/加载状态与投机验证 | 需要独立已批准 GPU 窗口 | 全任务过门；没有自动部署 |
| P3 | LS-07 原式 R1 共享层小适配器正交对照 | 额外训练，仅技术储备 | 前述路径不足、另有明确依据和授权 |

如果需要在一个 GPU 窗口内取舍，优先 LS-02 单步验证 + 两臂同预算消融；不在二次研究前扩张适配器数量或反复完整训练。**仅有更高 cosine 或更低 BPB/NLL，不进入真实客户端。**

## 2. 外部证据与版本

- [Haoyi Zhu，LoopSync: A Simple Trick to Improve Looped Transformers，2026-12-28](https://haoyizhu.site/blog/loopsync/)；本次核查依据为作者博客，未找到本实验专用代码、配方、权重、原始日志、多随机种子或长程工具评估。此处没有独立复现其数字。
- [NextTransformer 固定树 1f31b2526941064a3b35efd3595bd6a34370ab30](https://github.com/Interactive-Active-AI/NextTransformer/tree/1f31b2526941064a3b35efd3595bd6a34370ab30)：作者使用的基础框架，代码和 PR 检索未找到名为 LoopSync 的实现；不代表不存在私有分支或以后发布。
- [LayerSync: Self-aligning Intermediate Layers，arXiv:2510.12581](https://arxiv.org/abs/2510.12581)：扩散模型中深层指导浅层的自对齐先例。LoopSync 的新意是转为共享物理层的不同遍数的隐状态更新；并非首次提出自蒸馏。不能把扩散模型训练加速数字搬给语言模型。
- [本地引擎 main c5b464c9aaa270a26cef6b1a81e3057130e8ce08](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08)
- [台账 v3.0.549，7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175](https://github.com/lkyprogramer/CodexGame/tree/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger)
- [A100 训练与原始诊断报告](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md)
- [C32 整题验收回执](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/c32_whole_question_20261228/README.md)

硬件约束：RTX4090 SM89 24GB，64GB RAM；过去训练用 Colab A100 40GB。不要把本机单卡推理能加载与可训练的显存需求混为一谈。不重新发起此前已停止的 Colab/G4 自动申请。

## 3. LoopSync 的技术原理与实测边界

### 3.1 训练目的

模型核心共享同一组参数多次执行。原作者从头训练 1B 级 NextTransformer/Hydra 变体，选择 6+12×3+6（前6层、共享12层执行3遍、后6层）。记物理层 l、遍 r、token t 的该层局部输出增量为 Δh(l,r,t)，其规则是：

    L_total = L_LM(R3) + λ × mean_{valid t} [1 − cosine(Δh(l,1,t), sg(Δh(l,3,t)))]

sg 为 stop-gradient。λ 从0逐渐上升。两个向量必须来自**同一 token、同一物理层、各自循环的层内计算增量**，不是两遍结束后的完整残差状态，也不是同层两个遍的差值。共享主干可训练时，早期遍的计算可以通过辅助梯度学习；stop-gradient 只阻断教师目标这项分支，并不冻结整套共同权重或 LM 梯度。原式不需要新增参数，不要求修改推理代码，但权重经过训练才可能产生改变。

训练三遍、LM loss 只在三遍输出监督、辅助项只用第一和第三遍，第二遍也可能获益。未知其代码究竟采用了哪个 hook、特殊标记 mask、梯度尺度、硬件训练开销。后续实施者必须明确自己的代理定义而非冒充已复现作者。

### 3.2 实验数字

固定同一推理计算量并减少物理参数的早期对照：

| 架构 | 参数 | BPB越低越好 | CORE越高越好 |
|---|---:|---:|---:|
| Dense Full | 1.356B | .66724 |34.16|
| 3+9×2+3 | .928B | .67828 |32.71|
| 3+6×3+3 | .742B | .68568 |32.03|

这三组看49.15B tokens，训练FLOPs差<0.4%；参数减少32%/45%，分数下降。原作者说在这个实验里无法无损省参数，不应泛化为全部 loop 架构必然差。

同参数规模、相近总训练 FLOPs 的另外一组（CORE 上下文从这里使用2048，不能与上表直接横比）：

| 架构 | 参数 | 训练步数 | EFLOPs | BPB | CORE |
|---|---:|---:|---:|---:|---:|
| Hydra | 1.781B | 16151 |79.636|.75534|24.38|
| Loop 8×2 |1.793B|12500|79.632|.75460|25.66|

训练 token 16.94B→13.11B（少约22.6%），CORE 15/22 改善；BoolQ 57.40→63.61、SQuAD 37.88→44.00、COPA 62→67，CommonsenseQA 30.38→19.57。不能凭此认定所有推理或世界知识能力提升。重要的是比较**训练预算、数据、推理深度与任务成功**，而不是只看 parameter count 或 loss。

同训练结构、从头训9500步的 LoopSync 小规模消融：

| 共享层位置（作者序号） | λ | CORE @4516 | CORE @9500 | 最终 BPB |
|---|---:|---:|---:|---:|
| 无辅助 |0|22.47|25.67|.75234|
| 第9层 |.1|23.70|24.67|.75113|
| 第12层 |.1|22.57|26.28|.75237|
| 第9层 |.5|23.41|27.16|.75026|

最优 +1.49 CORE、17/22任务改善；去掉 BoolQ/COPA 后另外20项平均仍 +1.34。第9层 λ=.1 最终跌1.00，尽管 BPB优于基线；BPB低并不能替代下游质量。第一次达到 BPB<.760 7621→6915步，约少9.3%；但达到基线最终BPB 只省186/9500=1.96%步数，且没有实际 step 时间和新增计算开销，不能称训练墙钟等比例改善。

早退试验：

| 执行遍数 | 原模型 CORE | LoopSync CORE | 改善 |
|---|---:|---:|---:|
| R1 |13.96|17.39|+3.43|
| R2 |19.99|22.85|+2.86|
| R3 |25.67|27.16|+1.49|

重要的反证：LoopSync R2仍比未改造R3低2.82个百分点，比自身R3低4.31。它证明有潜力让早期遍获益，**未证明浅循环等价，也没有端到端速度、编程、工具、200K 长上下文证据**。这与本地 C32 的警示高度一致。

## 4. 本地实际与已有实验的深度核对

### 4.1 Inkling 执行契约

24个物理层：L0–5 一次（6），L6–17 共享核心分别执行三次（36），L18–23后段一次（6），R3共48次 visit。R2共36、R1共24。每个 visit 有独立 KV 和短卷积状态；跨遍 bank 和 message controller 连接前一遍的消息，并不允许因参数共享而复用未来 pass 的状态。

[当前 visit 定义](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling/visits.rs#L176-L225)；[执行路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L1779-L1807)。

R1 即 pass=0，直接 run(v,None) 并跳过后续消息处理；R2/R3 才构造旧 bank、query、run(v,Some(li))。旧 C32 仅允许144个 MessageGate 的 down/gain/forget 矩阵以及跨遍查询 delta 更新，冻结主干/专家。[实际加载提交8aa8a38](https://github.com/lkyprogramer/inkling-4090-engine/commit/8aa8a3830844d94d5d21f83f8367204774d11d54)。

### 4.2 决定性的零梯度（源码证明 + 独立实测）

设旧 C32 可训集合 θ=controller/query。Δh(1) 的 forward 根本不会读 θ，故 ∂Δh(1)/∂θ=0。Δh(3) 虽可能依赖 θ，但原式 sg 明确阻断这条分支：

    ∂ L_sync(1 ← sg(3)) / ∂ θ = 0

总语言模型损失可以对 θ 更新，唯独辅助目标不能产生贡献。即便训练日志显示总 loss/grad 很大也不能证明 LoopSync 生效，必须检查 **sync-only 梯度**。

此前 A100 G3-1 已实测 ctrl_all 在 R1 requires_grad=False、nonzero_grads=0；R2原蒸馏目标 grad_norm=.041523 是另一个目标的测量，不是 R2 sync-only 的实测。冻结 SHA 检查、resume equivalence 也已存在。真实 4090 C32 delta 增减时 R1 48/48 同结果，作为独立一致性证据。

[历史 G3-1 实测](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md#L124-L134) · [梯度脚本 g3_train.py L306–321](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d1/g3_train.py#L306-L321)。

**这就是最重要的适配判断：** 要让辅助损失有实际贡献，至少要让学生的被对齐层内增量依赖可训参数。推荐改成 R2 左支，不改变原参数集合；右支固定原生R3教师。不能靠取消 detach 把训练目标变味或谎称原式已经适配。

### 4.3 旧 C32 成功与失败要一起读

旧 28,422,144 FP32 learnable 参数（约108.4MiB，BF16 导出54.2MiB），冻结 trunk/packed expert；Top64 soft KL。Base R2 NLL3.2050→2.2463（R3 2.2001），三个随机种子平均弥补95.4% NLL 差。主seed转移到Mini R2 NLL3.2636→2.2391，准确率+15.62pp。这些是短前缀/单 token 监督，不能证明自由生成或跨架构泛化。旧 Top64 目标将 teacher top64 重归一，按全词表 denominator 学生，需要区分截断尾部概率影响与循环深度蒸馏。C32 历史确认集已开盲，后续使用只能作为历史回归，不能冒充新实验确认集。

C32 随后用4090真实循环、A1 GGUF、无草稿、greedy、正常思考上限4096测试整题（不是后来的55道真实工具任务）：

| 模型 | 开发48题正常思考通过 | 总用时 | 每成功题总秒数 | 达输出上限 |
|---|---:|---:|---:|---:|
| 原生R2 |0/48|940s|无成功，∞|45/48|
| R2+C32 |7/48|442s|63.14s|18/48|
| 原生R3 |48/48|143s|2.98s|0/48|

直接作答全部144题分别0、2、135通过，时间222、138、86s。性能：R2约198 tok/s vs R3约147 tok/s，只算 decode，R2 输出超过 R3 的198/147=1.347倍就耗尽每token速度优势；实际 R2+C32 比R3每成功题慢约21.2倍（合成题实测推算，不外推用户真实业务）。这是旧方案已关闭的依据：不再做旧 C32 草稿对齐或重复训练。

历史 A100 共享 Core Q/O LoRA +1.03M 参数亦试过，在原确认集上相对 ctrl_all 无显著收益，但 R1 logits max_diff=4.3378、训练峰值增约5GiB（31.3→36.3GiB）；旧 LPW07 R1 Q/O LoRA 在 R3 评测未闭环。因此不能说“只挂LoRA就能解决”，若探索原公式只能设独立且参数量匹配的对照，不抢主预算。

### 4.4 既有 G1 与 LoopSync 的不同

旧 G1 在 L17 取三遍 post-layer 向量 z1,z2,z3，统计 cos(z2−z1,z3−z2)，Base 98.4%负、中位−.393；Mini 100%负、中位−.409。这是**同一层不同遍的差分方向**，不是同遍的 layer update 与另一个遍的 layer update 的方向对齐。理论上二者完全可能一正一负。旧反向修正动力学不能直接作为 LoopSync 的正证据或负证据。新研究必须记录相同定义。

[G1 脚本129–138](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d1/g1_formal.py#L128-L139)。既有 probe 的 JSON 主要是 RMS/分位/top8，不是完整 hidden tensor，不能仅凭旧摘要计算新的 cosine。

### 4.5 当前依赖、重要性与停止条件

v547 真实 GPU prefix 5项已通过，续接逐位相同，12轮第2–12轮平均TTFT9.721→.968秒；IR0/IR1 multirow/布局实验关闭，Thinkingless完整工具任务4遍未见新收据（截至 v549）。旧55题 Inkling47/55、373.2模型秒/成功、434.5墙钟秒、29K输出，Qwen4候选92/110、38.4模型秒/成功、85.5墙钟秒、12.9K输出。前缀修复之前预计能把 Inkling 降到约176s，但非正式测量，不填当前值。

[转向与止损合同](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_turn_20261230/README.md)；[prefix验收](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_prefix_20261230/README.md)；[IR0/IR1关闭](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md)。

正式顺序保留。前三步结束若模型秒/成功仍超过 Qwen4 两倍（当前基线口径76.8s）且通过率不更高，则 Inkling 仅研究，不进生产。LoopSync 可作为后续独立科研假设，但无权绕过止损，也不重开 IR0/IR1、R17不可行的借用状态或旧 C32。 

## 5. 设计决策：R2-Sync 与原法的严格区别

### 5.1 推荐假设

冻结独立原生R3教师 T，在相同模型家族（Base 或 Mini）、同 tokenizer、同真实输入 token 前缀上，取其第三遍物理 l 的局部更新为 d_T3(l,t)。学生 S 执行真正 R2，只有现有 controller/query delta θ 可训练；相同物理 l 第二遍的局部更新 d_S2(l,t) 进入计算图。

    C = mean_mask(1 - cos(d_S2, sg(d_T3)))
    L(theta) = L_base(theta) + lambda(step)*C

L_base 在两个训练臂完全相同，包括若有 token CE、teacher KL、长度/终止监督、正则化及采样策略；不能把原C32仅短标签和新R2-Sync长数据混在做唯一对照。初始配置使用相同冻结 teacher、训练数据、参数、seed、优化器、训练 token/update budget。控制臂 λ=0；试验 λ>0。新增 loss 仅训练，不是推理时访问第三遍、也不是把教师 KV/conv/state 送给学生。任何部署候选必须完全独立执行 R2。

如果选项需要 R3 LM retention（尤其适配器未来仍运行 R3），单独建立同成本的双任务对照（A/B 均含同样的 R3 retention 目标），而非只给一个臂额外计算。对原版 R1→R3 训练，只能开放共享早期可达参数并设 λ=0 匹配对照，单列 LS-07。它不是 C32 默认路线，也不承诺额外参数一定带来好处。

### 5.2 选层和向量定义

原博客在共享核心第9和第12层试验；对于 Inkling core L6–17（零基），按相对顺序可映射为 L14 和 L17。映射只是启发，绝非已证明这两个层最优。旧 G2b 在 L12–14 的高注入及 L17 fixed/broken 差异提供独立定位线索；入口 L6 K/V 敏感也不是一定适合对齐 loss 的证据。

建议仅候选 L14、L17。定义精确层内 update：优先显式抓取 attention/MLP 对 residual 的贡献，或者在确定没有 residual block 重置的 layer 边界取同遍输出减同遍输入作为明示代理。Inkling AttnRes 用 residual bank，block-start 处把旧 cur 封存再用分支输出覆盖 cur；不能在不确认状态语义时通过任意相邻输出盲作差。若明确选层实际处于非 reset 边界，可用 Δ_proxy = post(l)−post(l−1) 并与 BF16 显式 hook 做对照；这不是作者的实现保证。

[现有 capture 接口](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L1761-L1775)；[residual reset/卷积的 CUDA 逻辑](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L845-L880)。

教师与学生向量比较必须在相同 token_id、完整 causal prefix、物理层、mask、各自访问遍、模型版本和 identity 的键下；不同生成历史上相同位置不是相同输入。无需且禁止跨遍共享运行时 KV。只在诊断/训练阶段读取已授权轨迹；冻结 teacher 按同一 token 历史生成特征，训练与推理明确隔离。

### 5.3 Loss 稳定性与归一化

cosine 只约束方向不约束幅值。为避免近零范数导致不稳定和过度对齐：
- detach teacher，FP32 计算点积和 L2 norm；有效 token mask 包括生成目标、padding/segment 和分析目标定义；用相同 mask 对所有臂。
- 定义有效性：双向量 finite 且 norm>ε（例如1e-8，预注册并按模型 dtype/尺度校准）。空有效位置应返回可追踪 skip/error；不能静默报告0为完美。记录零/近零、NaN、有效位置率和 teacher/student RMS。
- 对齐损失只在学生 R2 能受 θ 影响的实际路径上；若样本中 MoE 路由离散导致梯度局部静默，记录分布，不能改变目的去“制造”梯度。
- λ不是照抄作者0.5。A0固定0；小规模 dev 上先按同一辅助梯度与主损失梯度比率、更新范数进行选择，示例候选0.05/0.1/0.5，各自使用同样线性 warmup（例如前20% updates）；选1个最终层+λ 后才做三seed确认。记录额外 FLOPs、wall、GPU kernel，不把它说成纯免费。
- Norm 约束仅允许在 dev 明确发现方向变近而幅值崩坏时另做独立径向项 arm；不要把 cosine、MSE、路由、EOS loss 同时变更而无法归因。

## 6. 实验实施工作包

### LS-00：冻结基线、身份、任务以及授权

产物：research-only manifest.json、prior_evidence.md、pre_registered_rules.md（建议新隔离实验目录，例如 projects/inkling/LoopSync_<date>；保持原研究文件与台账不变）。

- [ ] 重新记录实际 engine/ledger SHA、Base/Mini 原始模型及 tokenizer 权重修订、R3 参考及本地 GGUF/LoRA artifact SHA，确认不混不同时期部署。
- [ ] 核对旧 G1/G2/G3、LPW07、R4/R17、Thinkingless 与最新 stop rule；如存在后来同类实验先去重。
- [ ] 找到明确的旧 controls（R1 zero grad、R2 grad、frozen SHA、resume、真实整题），作为已完成证据；不重跑旧整套。
- [ ] 固定任务的硬件预算和退出规则，任何真实 GPU/Colab/G4 执行单独取得批准。本文只授权文档，不授权实验。
- [ ] 冻结数据分组、评测、模型身份、阈值、采样温度/top-k、思考强度、token限制；不在确认集开盲后修改这些规则。

### LS-01：离线同层内增量诊断

产物：trace_inventory.json（只列合法可用的特征存档）、capture_contract.md、delta_compare.csv 与分桶报告。CPU 优先。

- [ ] 获取已授权的全维诊断状态是否留存。如果只有 RMS/top8 JSON，明确 NOT_AVAILABLE，不能反解完整向量。先不调用户 GPU。
- [ ] 定义同一物理层 L14/L17、R1/R2/R3 同一 causal prefix 的 layer update；校验 block-start 语义、attention和MLP贡献与显式 BF16 oracle一致。
- [ ] 每条记录必须含 model/hash、logical visit、physical layer、pass、token_id、position、prefix hashed identity、dtype、mask、sample_id；不同历史/盐/模型/层不能 join。
- [ ] 先用已有合成数据旧 train/dev 做 pipeline; 旧 confirm 仅历史 sanity；新正式确认样本必须重建并留出。
- [ ] 对 R3 修对、R3 改错、都对、都错四类，分别报告 cos(d2,d3)、cos(d1,d3)、norm比、EOS/工具失败、真实答案/精度; 同时记录旧 cos(z2−z1,z3−z2) 作为正交描述。两者不混用。
- [ ] 优先检查 R3 修正是否与局部增量方向存在稳定关系（至少两类任务、配对 bootstrap按题组、不是按高度相关 token 伪造样本量）。这是观察性分析，不能据此证明因果，若完全无证据先暂停训练。
- [ ] 任何 speculative 轨迹、前缀恢复、多个会话，都要求模型及真实 history 和独立状态所有权一致；不可把 R3 teacher state 直接注入 R2 动力学。

建议只读诊断函数接口：
    read_capture(manifest, selector) -> aligned_records
    layer_delta(pre, post, update_semantics, mask) -> delta, valid_mask
    summarize_by_outcome(records, metric_contract) -> aggregated_receipt

断言不同 token 历史的错误 join 会被拒、零范数被报告、block-start 不允许盲差、同层同token正确配对。已产生资料若不足，申请最小同历史 capture 而不是下载完整日志或新开训练。

### LS-02：梯度可达性与冻结参数接线（前置 kill gate）

目标：不能靠总 loss 或者生成图给人的错觉通过实验。产物：grad_gate.json、frozen_hash_before_after、seed/RNG 和 checkpoint 回执。

- [ ] 先在小型共享层玩具模型做 CPU 测试：pass1 不读 controller，pass2/3 读 controller；sg teacher，R1 sync-only grad 对 θ 为零；R2 在构造非共线目标且有效 mask 时 sync-only grad 有限非零；不应给 teacher grad。
- [ ] 在同样数学、同样模型版本、同样预固定 activation/量化布局下做真模型单样本测试。优先原 packed 冻结 trunk loader，先检查显存计划。fail if no GPU approval/resource。
- [ ] 单独计算 L_sync 的梯度（关闭 LM/regularization 或 autograd.grad），对 θ 汇总非零梯度数、L2 与各物理层/controller分支的比例。R1 旧负控预期0；R2 正控需在至少一个预先指定的路径和样本上可复现非零，并报告其他 θ 的断开和零值；不能为了达门修改被测计算图。
- [ ] 检查 native R1 unchanged（精确同 dtype/shape/path，适配器未读到），无 teacher grad，非目标参数 grad=None 或 zero，frozen SHA 逐位不变，zero-init恢复基座。
- [ ] 数值差分以固定 route 的平滑子图为主；真模型中心差分可能受 MoE 离散路由跳变，使用多个 epsilon 并标记边界。历史 R2 的 grad_norm 和 finite-difference 只作对照，不是新loss实证。
- [ ] 单步/两步训练同seed checkpoint连续 vs resume（optimizer、RNG、schedule、teacher、delta SHA）与原合同一致。
- [ ] 所有控制例均有效才放行 LS-03。若 R2 辅助梯度为零或 decoder hook 无语义依据，记录 NO_GO，不通过改成训练全主干来规避。

建议负控制列表：R1 student + θ controller only、teacher 未 detach、错误同层不同样本 join、把 R3 KV 当学生输入、空 mask、R3 teacher train-mode 非确定性、frozen weights 改变。每个都需对应可执行 testcase 和拒绝判据。

### LS-03：固定 teacher 与真实数据课程

原 C32 训练主要是单token synthetic 标签；它预测第一个答案 token 的概率不代表后续 free-run。新任务需要**完整轨迹上的正确监督**，尤其 EOS、工具调用及中间步骤。

- [ ] 使用 Base 与 Mini 分开定义身份：先明确主要目标是本地 Mini。Base→Mini 只作可选泛化；不能把相同系列的历史转移结论视为新模型确认。
- [ ] 三类拟议数据：A 新的短合成机理控制，避免与旧128/64/64重合；B 真实工具/代码任务中的多步正确轨迹、修复/失败反例；C 长生成和终止压力，覆盖易中难以及原R3正确、R2失败的题族。只用许可的资料；冻结 manifest，可保存本地聚合及哈希，不外发私有 prompt、tool output/源代码。
- [ ] 训练/开发/确认按 task family、world/group、模板与真实项目分离；不能只改名字就宣称 OOD。确认集全程封存，选择层/λ只能看 train/dev。
- [ ] R3教师权重冻结，无随机变化，使用相同 teacher mode/cache设置。为每条训练前缀生成监督：有效 token 上的 logits（若用 TopK 明确保留剩余质量桶或全词表逻辑）及 1–2 个指定层的第三遍更新，注意长轨迹 teacher 的开销。
- [ ] 可在 student free-run 前缀上补训（独立同配置教师 forward）：这属于 on-policy 对照，不可只给 LoopSync 臂额外训练样本或预算。预先冻结可执行方案。完全禁止使用未来 token/下一遍未生成状态影响当前学生执行。
- [ ] 终止监督用真实正确 EOS 序列与工具 grammar/校验；不靠降低 reasoning_effort、压低输出 cap 或强制停来伪造端到端速度。学生/教师的生成历史分别维持自身 KV+conv。
- [ ] 预生成或 streaming 保存 teacher feature。明确 bf16/FP32 存储量、传输负担；多轮不同前缀不共用表示，只有严格同身份的 prefix 才可能缓存 teacher 计算。
- [ ] 数据与训练代码冻结后，对该预算的所有臂保持一致。新任务验收不使用训练同题来选层/λ。

教师多步解码离线成本是新开销。建议先预注册少量合成+真实开发任务确认数据和质量，不能为构建整个教师语料库自动启动长时间训练。

### LS-04：匹配消融矩阵与训练

所有臂 teacher、student family、初始 θ、数据、batch/CHUNK、优化器、更新次数、显示/隐含 token mask一律固定。不是让旧 C32 与新数据臂比较来宣布新增 loss 胜出。

| Arm | 模型/训练 | 目的 |
|---|---|---|
| A | 原生R3（冻结） | 真实目标、教师 baseline，不训练 |
| B | 原生R2（冻结） | 低深度 baseline |
| C | 历史C32已训练delta（冻结） | 历史负控，只看旧已知问题；不重新训练 C32 |
| D | R2 controller/query θ + L_base；λ=0 | **同参数/数据/预算匹配的因果对照** |
| E | 同 D + λ>0, L14 R2←原生R3 | 新候选 |
| F | 同 D + λ>0, L17 R2←原生R3 | 小型 dev 消融候选 |
| G（可选） | 同D + same-depth/R2 target 或打乱 teacher 的诊断正交对照 | 验证跨 depth 信号非仅额外 cosine/regularization；单独等预算 |
| H（可选） | D/E 都加同等R3 retention objective | 双深度保真变体，不给任一臂额外优势 |

资源只批准少量时，主试验仅 D、E，F 作为有明确 dev 证据的备选，不全排列；A/B/C 用固定旧 artifact 重新评估新增 holdout 时也计入预算。至少3个 seed 是正式结论建议，首轮1seed仅筛选。不因为 dev 最佳就声称新一代模型普遍改善。

- [ ] 会前验证 θ 和 frozen tables 的 SHA；学习率、更新次数、token预算、计算 budget 与随机数固定。安排先 CPU、minibatch1 smoke，再已批准短训练段；同 batch/CHUNK 对照，禁止不同 M 舍入误判。
- [ ] 先在开发数据上小规模估计 loss gradient norm 比、层/λ 及训练有效位置；记录额外 compute 以及 memory，不声称与训练无辅助完全等成本。步数+具体 GPU 秒两个分母均报；若相同 update 下额外成本显著，可另报 equal wall-clock 条件。
- [ ] 真训练 A0/D 的 θ 初始相同，E 只改辅助项；若出现 OOM 或 grad gate slip，暂停并统一修改所有臂，不单独给候选降低上下文/精度。
- [ ] 每个 checkpoint 固定 eval：teacher-forced NLL/KL/cos/radial、R1 unchanged；短/中等多token free-run、EOS/撞上限、工具名/JSON/schema、运行正确性、每成功题时间；选型仅依据 dev 的预写综合门，记录全部失败。
- [ ] 对所有正式 seeds 保存模型/optimizer/checkpoint/feature manifest、冻结哈希、指纹、stdout摘要与 failure code。不能把训练单步和任务端到端共用一个速度表。
- [ ] 只有在独立 train/dev 与 holdout 结果支持 LS-05 的业务指标，且来源可验证时继续。否则关闭新假设、不再扩大模型/参数、不开 draft。

## 7. 显存、成本与 4090 可行性

### 7.1 已有实际数据比理论更重要

A100 40GB 的 ctrl_all 旧 G3 dev 峰值约31.3–31.4GiB；+Q/O LoRA 约36.3GiB。单样本诊断/评分峰值18.46GiB；旧教师生成23.47GiB。以前 A100 全探索累计20.77 CU、约2.17小时，是旧短任务与预算，不是新长轨迹的成本估算。**28.42M参数只有108.4MiB FP32，并不能认为24GB就一定可训练。** 真实的冻结专家/激活、梯度、workspace、优化器、logits和教师开销远远大于适配器文件。

以 hidden=2304、BF16 2B 估计冻结教师层内向量每 token 每层4608B；FP32 对齐只需计算时逐块转换：
| 记录量 | 一个层（BF16） | 两层 |
|---|---:|---:|
| 1024 token |4.5 MiB|9 MiB|
| 100万token |约4.29 GiB|约8.58 GiB|
| 100万token × FP32 |约8.58 GiB|约17.17 GiB|

不含 logits/token/索引、压缩、磁盘 metadata；teacher delta 可按块卸到 host/disk，训练只取当前 batch。避免同一时间加载两份完整模型权重。固定 teacher 可独立前向保存合法特征，而不是把隐状态放在 GPU 上常驻全部语料。成本单位记录有效训练 token、有效监督 token、optimizer updates、teacher rollout tokens/秒、train step wall、peak allocated/reserved、内存与 IO。

### 7.2 单卡验证方案（条件）

- CPU：先完成 LS-00/01、玩具梯度负控与独立评价脚本。真实模型没环境就保持未测。
- 4090：仅在现有队列收口并另有批准之后，先在最小模型 identity、短 context、microbatch1、现有 frozen packed loader 下测峰值；严格不干扰生产服务。若需要 GPU 不足，记录真实缺口，不通过降低模型精度、关闭 R3访问或删数据冒充相同训练。
- A100/更大 GPU：如果真需要，提交有限时长预算、明确数据安全与费用、现行用户同意；不要恢复已停止的 G4 自动重试。旧 A100 成绩可作参考，但新 hidden feature/长轨迹成本可能很不同。
- 训练采用层内 capture 与 token/vocab chunk；冻结头若仍需要 logits/KL 只在当前 chunk 消费，并报告 TopK尾部概率误差，不能无声修改 objective。单次完整 teacher 前缀的峰值与 student backward 分开测。
- 如果 peak 实际逼近显存上限，不能牺牲任务数据或把 checkpoint/offload 改成不同数学计算。可评估冻结权重量化、激活重算、外部预计算；所有臂同规则。用 warm-up 测 P95/high-water，预算尚未知时不立刻进入完整训练。

## 8. LS-05：正式验证门槛（重点解决之前 C32 的失真）

以下为**建议门**，实施者须在正式运行前写入新规则，若旧 AGENTS.md 或当前用户要求更严格，采用更严格者；不因候选未通过而下调阈值。

### 8.1 三段验证，按任务 outcome 而不是隐向量

Stage 0：机制验证（dev）。sync-only grad 可达并通过全部负控；至少两个独立题族方向差/终止行为有可见收益，记录 norm 与路由变化；训练/推理身份完整。若 cosine、NLL改善但 free-run 通过率无提升，最多作为机理记录，不晋级。

Stage 1：新的合成整题、成对世界自由生成（不是复用旧48题做新 blind evidence）。固定 output cap/思考配置、相同 prompt。先测试原R3、原R2、旧C32，再匹配对照D/E（或选定F）。要求在任务数量、EOS、schema、超时、decode仅作旁证的全面收据上，候选真实成功率改善且秒/成功下降，相对原R3不可出现类似7/48的质量崩坏。对 R2 输出超过 R3 约1.35× 的趋势，先停止而不是继续优化 kernel 或接 draft。

Stage 2：真实 Agent 工具任务确认，至少用当前已经维护的55题 TaskBench（分组/seed统计）和额外独立 held-out 多步场景；禁止用历史同题 dev 反复选择最优模型再报同题测试。查 HTTP/Codex 或 Pi 工具 schema、请求/响应一致、长会话恢复、终止和重试次数。冻结原 R3 和 Qwen4 对照。候选只在全部质量门、时间门、状态等价和安全门通过后转 LS-06，是否部署另行判断。

建议正式晋级质量门：以配对题组为统计单位，使用预先设定的双侧95% bootstrap CI；R2候选对原生R3 成功率总体非劣，下界≥−2pp，关键类别点估计不低于−5pp，工具/安全硬门无新增非法工具调用、无历史损坏。与同参数 D 相比，须证明真实任务成功率不退化且有额外收益（例如候选每成功题模型秒比例<0.90、CI上界<1；相对于 R3 亦需真实 end-to-end 改善）。若样本数不足以验证非劣，标 **INCONCLUSIVE**，而不是通过；实际 55 题少数遍不宜宣称排除2pp退化，只有明示预算允许才扩样。现有严格门与真实任务合同优先。 

### 8.2 分层指标与失败报告

| 指标类型 | 必须报告 |
|---|---|
| 主质量 | 完整任务成功/全部任务；工具成功及名称、参数、schema；正确终止/EOS |
| 主效率 | model s/success（总模型时间/成功数，包含失败时间）、wall s/success、p50/p95 TTFT、最长中段停顿 |
| 生成机制 | 每成功输出 token、thinking token、撞上限比例、loop visits、重试次数 |
| 诊断 | teacher-forced NLL/KL、cosine/norm、valid mask数、每层/遍 route top8 overlap、teacher delta质量 |
| 分组 | Base vs Mini、短/中/长、四题族、难度组、R3修对/改错、真实代码/工具 |
| 系统 | 24GB high-water、请求及恢复、KV/conv完整性、随机数、logits/逐 token replay |

分母：无成功时 model/wall s/success 记 infinity 或 not-applicable-with-zero-success，不删除失败后算成功任务均值。盲评一次，不进行大规模多超参选择后反复偷看 holdout。按题组聚类 bootstrap、报告各 seed、配对差与 CI；样本类别小不要断言显著。“CORE分数提高”不能替代当前开发任务。

停止规则：
- 与 D 同参 baseline 相比无业务改善或明显劣化，结束 LoopSync 候选；不改变门槛、不再加更多 loss 挽救该次研究。
- 质量不如 R3、输出 token 暴涨、超时率更高、R1 guard/冻结权重破坏或总 wall 更慢，即 NO_GO。
- 业务门样本太少不能排除退化，保持 research-only；延长实验需要新的成本审批。
- 即使 R2≈R3 也要评估与 Qwen4 现有 2× stop rule 关系；通过浅循环机理研究 ≠ Inkling 可上线。
- 不允许把训练内 feature similarity 自动作为生产 early-exit policy。若未来 dynamic depth 要单独验证，需要从当前 token 的可见状态推导决定，不查 R3 的未来答案，也不能把 R3 KV/conv 注入 R2；现阶段不实现。

## 9. LS-06：量化加载、推理状态及投机验证

条件：LS-05 的真实质量+效率达到预注册门且用户批准下一个窗口。先 no-draft，冻结原始R3；不要因为使用 DFlash2 获益混淆新浅循环能力。

- [ ] 保存不改变架构的 controller-only artifact（建议 safetensors 格式，含参数名、shape、FP32训练→BF16导出前后 SHA、source model、base SHA、训练 loss 定义、layer index）；禁止覆盖原模型文件。
- [ ] 独立实验 branch 重用旧 C32 delta 加载器结构 [8aa8a38](https://github.com/lkyprogramer/inkling-4090-engine/commit/8aa8a3830844d94d5d21f83f8367204774d11d54) 的配置思路；不直接复用旧失败 checkpoint，默认关闭新 artifact。检查 loader 只允许冻结合同 θ 的键、dtype、shape，并拒绝不符的 base hash。
- [ ] 同一 adapter 在 R1 理应不产生差异（逐位 gate）；R2 BF16 teacher/student Python 在相同 dtype/path/bs 各自基线对齐，之后再对照本地 GGUF FP8/Q8/量化结果、旧实测离散路由差异。不得因量化混合精度变化就要求不同数值模型 bitwise identical。
- [ ] 对同一候选模型，cold/prefix replay、spec widths 1/2/4/8、接受0/部分/全部、回滚、取消、非零前缀、短卷积边界、长上下文、不同 session/salt 的语义一致必须满足用户既有 exact 合同。R2/R3 不同模型拓扑不共享 KV 和卷积；同一物理参数也不意味着同一逻辑 visit。
- [ ] 同一原生 R3 仍是独立 fallback；若开启新 controller 会影响 R3，必须独立验证 R3 可用性，或部署时仅在 R2 且状态保持隔离，不能假设未训练R3等同已训练R3。
- [ ] no-draft 真实任务形成新基线；如确实值得生产研究，再明确新 draft 是否与36-visit R2 target 匹配。原R3 DFlash2 不能直接当准确草稿或偷共享状态；标准 verify 分布、acceptance/round 和每成功任务时间均须验证。
- [ ] 204800上下文只是部署上限候选，质量/能力验证须循序渐进；图捕获和停放状态失效处理、最大显存和真实并发实测，任何超限停下。
- [ ] 不改 Qwen4 模型或服务；只在已审批的实验分支实现和回滚。不符合门槛或出现状态不一致恢复原权重与原生R3；清空跨 artifact 不兼容的状态，重新启动实验服务，保留原始校验日志。

## 10. LS-07：原式 R1 相似性对照（最后考虑）

若确有新研究问题，允许共享 L14/L17 小 LoRA 或其他 R1 可达的参数，原式 L_sync(R1←sg(R3)) 才有非零梯度。此法会改变原本受保护的 R1，过去共享Q/O LoRA已使 R1 logits 差4.3378、峰值多约5GiB且确认集增益不显著，故**不能**以“小 LoRA 总是安全”作为理由排进当前GPU计划。

若另有独立授权，只做参数匹配最小两臂：X 共享层相同rank/target λ=0，Y 相同参数 λ>0、训练遍数和数据相同；单独量 R1/R2/R3 自由生成，以及深度不足时 EOS 和长程任务。它与 LS-04 的冻结 controller-only 是两项不同假设，不混合得分，不宣称同时证明原方法和本地新方法。一旦 R1/R3质量下滑超过预写门或预算超限立即停；未批时不执行。

## 11. 实施文件/输出清单（建议，仅供后续执行者）

隔离实验目录建议 projects/inkling/LoopSync_R2_R3_Exploration_<date>/，不得修改旧 C32 报告、训练数据、结论和 checkpoint。只在另行授权后建立。以下是文件接口契约，名字可在实际工程中按 AGENTS.md 调整但功能必须完整。

| 文件 | 责任 |
|---|---|
| rules.md + manifest.json | 预注册实验、数据/模型/teacher/代码SHA、预算、判定 |
| capture_contract.json | 物理层、访问槽、分支/位置、mask、层内增量语义 |
| scripts/inspect_existing.py | CPU 盘点合法特征，不读无关敏感记录 |
| scripts/check_grad.py | sync-only梯度、负例、frozen SHA、resume |
| scripts/produce_teacher.py | 独立 R3 同前缀特征，分块输出，停止梯度 |
| scripts/fit_sync.py | 同参 D/E/F 条件，记录 lambda schedule、grad、update成本 |
| scripts/score_free_generation.py | 完整轨迹检验、工具和真实成功分母、时间/失败 |
| scripts/compare.py | 冻结 baseline 配对 bootstrap、按seed与类别统计 |
| receipts/ | 每臂完整 hash、驱动、显存、日志摘要与 PASS/FAIL/INCONCLUSIVE |
| checkpoints/ | 试验 delta 与 provenance；不覆盖生产权重 |
| final.md | 只记录事实/推断/未测、关闭或继续建议及回滚 |

接口建议：
    capture(record, physical_layer, pass_id, token_index) -> update_tensor, valid_mask
    sync_loss(student_update, detached_teacher_update, valid_mask, eps) -> scalar_and_counts
    evaluate_free_run(model_hash, depth, frozen_taskset, frozen_settings) -> task_receipts
    judge(task_receipts, frozen_rules, baseline_receipts) -> verified_result

关键正负测试列表（执行者自行按项目测试约定实现）：
- R1 controller-only loss 无梯度（应为零）、R2 正样本辅助梯度非零，teacher detached。
- same physical layer but wrong visit / token / prefix / model identity 不能配对。
- layer reset 时不允许相邻 post blind delta；mask 全空/NaN/near-zero 不能视为 PASS。
- zero-init 原模型不变；冻结模型/packed code/scale SHA保持；resume 两步对齐。
- 错误工具名或参数、撞限、零成功、缺任务、计时无效、伪造 receipt 不能得到成功判定。
- A/B 仅辅助项有差异；不同 shape、precision、seed 记录清楚。
- 训练/开发/确认集不泄漏；同一题族高度相关记录按配对世界统计。
- 真实 R2 cache/conv state 与 R3 独立；spec 拒绝/部分接受后与 no-draft 一致。
- 量化 artifact 键/基座/形状校验、旧权重重新加载回退可用。

## 12. 里程碑与停止矩阵

| 决策 | 条件 | 结果 |
|---|---|---|
| LS-01 无可用full-vector/代理不成立 | 无法验证定义 | 不凭旧cos推断，停止/明确需新授权capture |
| LS-02 zero-grad/teacher未detach/冻结改变 | 任何一个硬门失败 | 停止，修诊断不扩张训练 |
| LS-04 cos 或 NLL 更好，free-run未改善 | 质量或效用不足 | 只记录机理，关闭 |
| LS-05 R2效率提升但质量低于R3非劣门 | 不可部署 | 研究-only 或结案 |
| LS-05 质量可比但失败/超时/每成功题耗时不优 | 不满足业务目标 | NO_GO，不接草稿 |
| LS-05 质量/效率通过但 CI 太宽 | 统计证据不充分 | INCONCLUSIVE，扩样需另批 |
| LS-06 本地量化或spec/kv/conv回滚失败 | 数值/状态合同破坏 | 回退原路径 |
| 所有通过但用户当前止损门不达 | 仍是研究模型 | 不进生产 |
| 所有通过且符合项目目标 | 具备独立部署候选的证据 | 单独评审与审批，不自动合并上线 |

## 13. 执行前最后检查清单

- [ ] 原文数值只作作者报告，没有自称已复现。
- [ ] 原 LoopSync 训练全参数/从头训练与本地冻结适配器机制不同。
- [ ] 旧 C32 R1 grad=0 与 native执行路径吻合；新 R2 sync-only 实测 gate 未被总 loss 掩盖。
- [ ] 明确物理 L14/L17 与共享层相对序号，不混入历史G1遍间差分。
- [ ] 明确解析当前层局部更新语义，尤其 residual bank边界。
- [ ] 只使用合法的特征轨迹，摘要不能反算 hidden cosine。
- [ ] 冻结 teacher 与 student 同 token 前缀，学生自由生成各自历史；绝不注入未来 R3 state。
- [ ] λ=0 等参等预算、同训练目标/数据/seed/shape 的对照。
- [ ] 短序列 CPU controls 先行；GPU 运行另批准，不自动申请 Colab。
- [ ] 预算计算包含 teacher/activation/optimizer/tmp/logits/IO，不把delta大小当训练显存。
- [ ] 3 seeds 建议与配对 bootstrap、独立 held-out 确认；不借旧已开盲题集称新证据。
- [ ] R3保留、R1 unchanged和frozen SHA、EOS/工具/任务成功、秒/成功、失败全分母。
- [ ] 同候选模型 replay 和投机事务逐位一致，R2与R3状态隔离。
- [ ] 失败后不切换阈值、不继续无限扫参数、不重开C32或IR0/IR1。
- [ ] 遵循 v546 计划、Thinkingless 先验、2×止损；全文不授权生产变更。

## 14. 总结

LoopSync 的真正价值在于提问方式变了：不是让固定深度模型“少跑一遍”就期待质量保持，也不是只蒸馏最终少量 token，而是找到模型第三遍究竟做了什么更有效的内部更新，让能够被训练的第二遍更早学会它。但旧 C32 的确切零梯度和长轨迹失败说明，这条路线需要新的监督定义、等容量与等预算消融、全任务成功与耗时共同验收。它是有明确可证伪入口的技术储备，并非现成性能提升。最先做的是利用合法历史轨迹诊断和真实梯度门，最后才考虑独立训练和4090部署候选。
