# ZipSR AdamW / MLX / Silicon 三仓源码级审计与 4090 循环模型后续探索方案

**日期：2026-12-28｜独立研究方案｜RTX 4090 24GB + 64GB主机、M1 Pro 32GB｜不改变生产、模型、台账和现行计划**

## 0. 执行摘要

三者是同一低显存**训练优化器**思想在 CUDA/Triton、MLX/Metal、近 SRAM 硬件的实现，不是新 LLM 推理引擎、GGUF 权重量化、KV cache 压缩或循环模型。它们优化的是参数更新及 optimizer state，而普通推理根本不保存 AdamW 的 m/v 状态。因此不可能把 3.0625 B/p、4-bit moment 或 0-DSP 的数字直接套到当前 Qwen4 decode。

三位 Astra 6.2 Max 分工审计实际源码，我同时下载三仓固定 SHA、读取当前引擎和 v527 的训练脚本与最新回执，并执行了独立 CPU 数学反例与分块目标函数验证。在用户已有工作的基础上，本报告推荐：

| 优先级 | 探索包 | 真正值得借鉴的内容 | 判断 |
|---|---|---|---|
| P0 | Z00 训练资源/语义清册 | 精确统计实际可训练 FP32 参数、冻结 HF 权重、梯度、m/v 与 logits peak；明确物理参数 ID/别名/精度规则 | CPU 可做，不改生产 |
| P0 | Z01 跨后端 rounding / negative oracle | 独立数值契约、有限极值与 NaN 策略、确定性随机字消费、故障注入必须命中正确断言 | 对 CUDA/Rust 量化验证与未来训练都有用 |
| P1 条件 | Z02 低比特 m/v，FP32 参数保留 | 仅在下一次已授权 N24/QAT/draft training 中，先保持原优化目标、FP32 权重、裁剪；只减少合格叶动量 | 先盘点真实峰值，若无瓶颈不做 |
| P1 条件 | Z03 masterless BF16-SR | 若 Z02 受容量限制且保持质量，再单独改权重存储；M1 Pro 上可做公开小模型 smoke，但不能将 M4 速度外推 | 收敛/任务质量，非只看显存 |
| P1 条件 | Z04 分块双分数、精确全支持 logp | N24 已分 token rows 512 并 checkpoint 重算；只研究额外词表轴分块与严格 top16、teacher 尾质量，不能换成普通硬标签 CE | 已执行独立 FP64 math oracle；真实训练待量测 |
| P2 储备 | Z05 版本化 reversible training artifact | 基于真实权重 bits 的 diff/checkpoint、hash、atomic publication、replay rollback，而非替换生产模型或重写 Context Engine | 仅下次训练有 artifact/传输痛点时 |
| P2 储备 | Z06 参数生命周期、step-in-backward 与公平 hardware roofline | tied/循环共享参数 update once、global clip 语义、capacity/traffic/speed 单列 | 先证明当前训练场景适用，P1b不能直接替换 |
| 收口 | Z07 验收与回滚 | 固定原数据和强基线、训练收敛、真实任务、生产安全 | 不重开已关闭 C32 |

**我个人建议：**先做 Z00/Z01 与 Z04 的 CPU 正确性验证；只有确认下次草稿重训受到 optimizer state 或评分内存限制，再选择 Z02/Z03。在你已经取得很高性能的 Qwen4 上不为“新优化器”写 CUDA 推理内核。这个方向能让未来研究的训练资源用得更好，却不是当前生产加速捷径。

## 1. 固定证据与审计范围

实际在云端独立研究目录 shallow clone 三仓，到达下列确切提交；Git 跟踪文件数为358/160/84，总602个文件。另只读浅克隆实验仓 4090-report，读取相关训练文件。没有安装外部项目依赖、执行第三方训练脚本、运行用户 Mac/4090 或任何硬件电路。相应 GPU/Metal/RTL 实测均指作者报告，不是我们的实机复现；本文新增 CPU 参考运算明确单列。

| 仓库 | 固定 SHA / 版本 | 来源 |
|---|---|---|
| ZipSR-AdamW | 714508a322e6e0736d22a7006489084f48d55faa / 0.2.9.1 | [仓库](https://github.com/a2o-labs/zipsr-adamw/tree/714508a322e6e0736d22a7006489084f48d55faa)，[README](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/README.md) |
| ZipSR-MLX | 8a2222bd8f52c3b423ecce415f7bf4ad7679ffac / 0.2.3 | [仓库](https://github.com/a2o-labs/zipsr-mlx/tree/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac)，[README](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/README.md) |
| ZipSR-Silicon | ce86c05c9e948e795b66f192aa35c42bfc01140e / 0.1.0 | [仓库](https://github.com/a2o-labs/zipsr-silicon/tree/ce86c05c9e948e795b66f192aa35c42bfc01140e)，[README](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/README.md) |
| 论文 | arXiv:2612.32866v2（2026-12-22修订） | [全文](https://arxiv.org/html/2612.32866v2)；版本主要到0.2.7，不能把更晚 README 功能当作论文已验收 |
| 本地引擎 | main 37de801c00985a90e1bd973797a61365aad85c10 | [固定源码](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) |
| 实验台账 | 4090-report v3.0.527 a5bf823a335aa79f7391ac3831e08f0b2b67fedd | [台账](https://github.com/lkyprogramer/CodexGame/tree/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger)、[CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/CHANGELOG.md) |

三仓自有源码 Apache-2.0（[CUDA](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/LICENSE)、[MLX](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/LICENSE)、[Silicon](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/LICENSE)），第三方 codebook、论文、模型与依赖仍按其自身条款处理。本文是专项抽查与独立分析，不声称对602文件全部逐行编译验证。

## 2. ZipSR 原理与真实内存收益

### 2.1 为什么 masterless 有意义

训练 AdamW 每一步维护参数 W、一阶动量 m、二阶动量 v、梯度以及激活/临时 buffer。标准 FP32 trainable 参数加两份FP32 moments 是12 B/p，不含梯度，混合精度若另有 BF16 参数副本需额外计入。ZipSR 并不是把所有 W 量化成4bit：合格大矩阵由 BF16 保留参数，更新时转FP32算术，直接 stochastic rounding 回 BF16，不保存 FP32 master。m 与 v 各4bit，block128 两份 FP32 scale 加起来8B。对于无 padding 的128参数：

- W =256B（BF16），m=64B，v=64B，scale=8B，合计392B=3.0625 B/p。
- optimizer state 独立为136B/128=1.0625 B/p；若仍保持 FP32 参数，则理论5.0625 B/p；另有 BF16 gradient 时 masterless 5.0625 B/p，FP32 gradients 则7.0625 B/p。两种5.0625 B/p 含义不同，切勿混淆。
- norm、embedding、router、小矩阵、特殊结构 fallback 的实际占用高于理想值，padding、状态对象、workspace/activations、checkpoint 缓存均额外算。
- BF16 权重靠 SR 避免小增量永远向最近值舍入。有限范围内选择左右邻点的概率按距离决定；均值理想等于 FP32 更新，但单次轨迹不相同，长期有效性必须实证。

### 2.2 与常规低位训练的区别

[Kernels step_device.py L66–75](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/step_device.py#L66-L75) 对 FP32 bitcast 加随机低16位再取高16位，finite overflow 具有保护；special/NaN 有规范化策略。计算核心 [L340–507](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/step_device.py#L340-L507) 解码、Adam、可选 Cautious mask 与写回，[L625–679](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/step_device.py#L625-L679) 重新压 m/v。m NF4 默认是最近舍入（m_nf4_sr=False），v Dyn4 用 preconditioner space SR，不应笼统写成所有4-bit states 都 stochastic rounding。

若 d=√(v/bias correction)+ε，其左右端点 d_l,d_r，取左概率 p=(1/d−1/d_r)/(1/d_l−1/d_r)=d_l(d_r−d)/(d(d_r−d_l))。ZipSR [L218–263](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/step_device.py#L218-L263) 预计算 inverse sqrt 差并复用 inv_den，避免桶内重复除法，边界/退化分母保护与 clamp。这里保持的是期望 preconditioner，不等于 m/v 每次无损，更不等于原 AdamW 收敛保证。

Cautious mask、Kahan residual、embedding row-v、Muon、EMA、step-in-backward 均是不同变量。第一次对照要关闭 Cautious、EMA、Kahan 与额外权重衰减，维持原超参数，只更换 m/v format，之后再单独分析某项。

### 2.3 论文与仓库数字的适用边界

| 作者实测或报告 | 实际结论 | 对4090的含义 |
|---|---|---|
| A100 1.5B / 3.5B 对 torchao 4bit，6.49× / 3.29× | isolated opt.step 微基准，不是端到端训练，更不是 inference | 小训练参数下 launch/optimizer 本就可能不占关键路径 |
| A100 124M 三seed与 torchao，循环内 opt.step 2.24× | D1不启Cautious相对torchao loss差+0.032nat，启 Cautious 的D2有不同优化目标 | 优化器格式和算法行为必须拆臂 |
| RTX PRO6000 SM120 6.74B CPUOffload+step-in-backward，17.791GiB reserved、8.07GB pinned、1280tok/s | 实际物理卡96GB上的24GB容量压力口径；seq512、mbs=1、ga=1、无 clip/compile，另有 PCIe 代价 | 不是用户4090已实测；当前源码 offload API 还需核查 |
| RTX PRO6000 Gemma-4-E2B GRPO 两seed均值85.5% vs FP32 85.5% | 单次 seed 可85% vs89%，样本量不足以广泛证明质量等效 | 可作训练对照，不代表 Qwen4/Inkling agentic quality |
| A100 0.8B 400 step，peak 71.55→66.48GiB | 使用 swa 方案，不能将所有改善归于 optimizer state | 质量指标分样本、训练长度、额外平均策略 |
| Qwen3.5-4B preflight、FP32与ZipSR不同 mbs | 论文/README有复杂对照，非一变量同batch结论 | 重新测同batch/同有效tokens/clip和显存 |

依据[论文 §4 Table 3/4、§6](https://arxiv.org/html/2612.32866v2)，[当前 README benchmarks](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/README.md)。新版项目展示覆盖很多后端，但实际当前 CUDA 环境与原作者各卡不同。尤其历史 CPUOffloadZipSR 与 async DCP 实现有 archive 移动，不直接假设新版公共 API 可用，[__init__.py L28–46](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/__init__.py#L28-L46) 导出 LayerPagedZipSR 等，二者不可等同。先确认 wheel/source ABI、runtime path、真实 state byte 与本地兼容，无权自动安装。

### 2.4 绝对容量账本

下表纯理论，以所有参数都恰好合格，二进制 GiB；12 B/p为 FP32 parameter+m+v，不是额外 BF16副本的14B/p。395M 是 DFlash2 名义模型规模的情景，不是当前训练叶精确计数。C32 28.42M 来自既有实验，不建议重启。

| 可训练参数规模 | 12 B/p | 理想3.0625 B/p | 理想+BF16 grad 5.0625 B/p | BF16 W alone |
|---:|---:|---:|---:|---:|
| 28.42M C32 |0.3176|0.0811|0.1340|0.0529|
| 395M draft 情景 |4.4145|1.1266|1.8624|0.7357|
| 3B dense |33.5276|8.5565|14.1445|5.5879|
| 6.74B dense |75.3254|19.2237|31.7779|12.5542|
| Inkling 26.4B |295.043|75.2974|124.4713|49.1738|
| Qwen4 35B（暂不含PLE） |391.1555|99.8261|165.0187|65.1926|

对 C32 原 FP32 deltas：全部合格时保持 FP32 param、只压 m/v 理论节省188MiB；全部转 masterless 则相对FP32+moments 约242MiB。这点空间不会解决循环质量问题。实际控制器 shape/保护角色和 tensor padding 会缩小收益；C32 状态不等于现有 A1 主干。395M 全可训练时只压状态约2.55GiB、masterless 理想约3.29GiB，需确认 trainable fraction。Inkling/Qwen4 整模型 BF16 权重单独已超24GB，Qwen4还没算PLE；所以不把低比特 optimizer 称为在你4090上完整微调这两模型的直接方案。

## 3. 对照当前真实训练项目：N24、QAT 与 C32

### 3.1 项目已经有的东西

[当前 N24 train2.py L94–107](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/n24/train2.py#L94-L107) 可训练 d 张量转 float32、identity map 单独参数。nn.ParameterDict 键把点换成斜杠，不构建标准 Linear/Norm/Conv 模块树；冻结输出头/embedding 在 [L255–269](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/n24/train2.py#L255-L269) 读取并对 target head 精确 scope 限制。BF16 autocast 不是 BF16 trainable storage。

[L283–318](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/n24/train2.py#L283-L318)：两个 logits 分数，lm 与 lm+selector ds；top16 基于 lm，soft teacher 概率、支持内权重、最小概率重叠/TV、reach等目标；[L419–443](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/n24/train2.py#L419-L443) 按512 valid token rows 分块并 checkpoint，fused AdamW 原参数为 beta=(0.9,0.98)、weight_decay=0；loss.backward 后全局 clip_grad_norm=1 再 optimizer.step、scheduler.step。**所以 ZipSR 的普通 chunked CE、step-in-backward、默认AdamW hyperparams都不能直接替换。**

当前正式重训流程 [retrain README](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/retrain/README.md#L7-L46) 有触发机制：至少7日与2000新Pi请求，或上线后至少1000请求且每轮接受<1.85；训练+离线评估约20分钟，整窗口1.5–2h。即使把整段训练完全消掉，窗口只省16.7–22.2%，optimizer 更只是其中部分；不能用 isolated opt.step 的倍数推算总任务。下轮实际 [retrain.sh L63–72](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/retrain/retrain.sh#L63-L72) 使用 --qat 6、batch8、direct1、ce0.3。离线低于0.5%不部署，公开数据不能恶化>1%，现有真实回放、HTTP、用户批准流程保留。绝不为了测试外部优化器自动发起重训。

### 3.2 当前训练方向已经收口/未过门的实验

v526 的 [12-28短实验回执](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_plan1228_a_20261228/README.md)：3001次拒绝中2296候选内分布不合、505候选外、200词表外；不是优化器内存导致的主要拒绝，也不代表2296次可以全部靠新训练修复。专家不换码只调尺度已关闭，不能以 stochastic rounding 重新挂牌。当前主要目标仍是真实任务吞吐和质量，不能把候选草稿训练速度当 deployed inference 加速。

C32 [v527 整题回执](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/c32_whole_question_20261228/README.md)：R2/R2+C32/R3 正常思考48题分别0/7/48对、940/442/143s；直接作答144题0/2/135。C32 关闭、不重新训练或适配草稿。历史 [g3_train.py L68–84、L136–146](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d1/g3_train.py#L136-L146) 主要可训练控制器 delta 为 float32，AdamW beta2=.95，grad accumulation+clip。其短答案局部改善不能借 optimizer 换代重新声称全序列有效；本文只保留数值、精度保护与未来合法新模型研究的技术储备。

**再核实一个重要口径：** [RFC 原始三种子对照 L49–78](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/docs/upstream_prs/pytorch_ao_rfc.md#L49-L78) 明确所谓 循环内 optimizer.step 2.24× 是在真实训练循环内测量的 optimizer.step：torchao C 6.67ms → ZipSR D1 2.98ms，端到端 A/C/D1/D2 都约78k tok/s。D1 反而比同 B/p 的 C peak 高0.30GiB；FP32 A step 2.09ms 更快，代价显存更大。因此**不能承诺训练全程 2.24×**。同一原始资料也说明 isolated microbench 17.8× 包含尚未解释的 cold/state/dispatch 差异。这是最重要的真实收益约束。

## 4. Z00—Z03：对本机真正可执行的低比特训练探索

### 4.1 Z00：全量参数来源清单、生命周期和峰值归因

优先在计划允许的 CPU/离线研究做，不自动重训。读本地 trainer 源码和训练模型 metadata，以真实 parameter 对象去重，而不是模型宣称全部395M。建立 manifest：

| 字段 | 要求 |
|---|---|
| 参数 UID、原 safetensors 完整名、所有 alias、真实 shape、storage bytes | 物理参数唯一，不将循环访次乘参数量 |
| requires_grad、weight dtype、grad dtype、optimizer role、m/v dtype和格式 | 冻结对象不进入 optimizer，记录actual state |
| semantic role | 普通可训练二维 projection、selector、map、norm、conv、PLE/embedding、GDN/router、HC/controller、其它；未知 fail-closed |
| 数值契约 | train/eval、autocast、QAT fake quant、seed、clip、β/ε、学习率、权重衰减、loss分项、effective batch |
| 生命周期 | 物理层/循环visit、共享数据、gradient accumulation次序、更新版本、checkpoint step |

从 N24 原 safetensors 名与 tensor shape 生成显式 allowlist；不要依赖 ZipSR 名称正则或模块自动识别。CUDA 的 [grouping_policy.py](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/core/grouping_policy.py#L235-L266)、[grouping_helpers.py](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/core/grouping_helpers.py#L190-L246) 对名字分段、模块识别有假设；本地 slash ParameterDict 可能不匹配。map、norm、conv、selector 的保守原精度先保留；只有 eligibility 明确且同等目标验证通过才压缩更多叶。

在既有合法训练窗口的原步骤记录 peak allocated/reserved、初始化 state first step、forward、checkpoint/recompute、backward、clip、opt.step、scheduler、save/eval，按信号拆当前非训练共存显存；optimizer 部分占比 f，若仅其加速 k，总训练速度上界 1/[(1-f)+f/k]。例如 f=0.05、k=2.24，总训练速度约1.0285×，不是2.24×。内存也要与全任务实际 peak 相关，不能只测状态字节。

- [ ] Z00-1 锁定真实 trainer、权重、teacher 数据和 frozen split hash；不读取私有会话原文，不跨服务发送训练数据。
- [ ] Z00-2 完整叶 UID 去重、物理重复引用、role、eligibility 和实际冻结比例。禁止未知参数进入低位组。
- [ ] Z00-3 单步记录实际 optimizer state keys/dtype/numel/storage、显存峰分项，重复 alias 不双计。
- [ ] Z00-4 CPU/Mac/SM89 环境能力和库版本记录；不自动安装，不动驱动/生产。
- [ ] Z00-5 若原训练时间与显存均满足计划且 optimizer 不是瓶颈，直接留储备，不为变更而变更。

### 4.2 Z02：保留 FP32 参数仅更换 4-bit m/v

这一臂比直接转 BF16 更适合你当前 N24。源码中 mode="fp32_master" 有**配置摘要与实际路径的差别**。[builder.py L62–84](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/runtime/builder.py#L62-L84) 跳过 BF16 cast、summary 将该 mode 统计为 FP32 state，但真实决策在 [optim.py L459–486](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/optim.py#L459-L486) 按 group flag、shape、DTensor alignment 和 min_numel 等，不直接依据 mode；[dispatch.py L450–489](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/dispatch.py#L450-L489) 合格时分配 m_q/v_q 及 scale。[step_device.py L487–496](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/step_device.py#L487-L496) mode0 是 FP32 写回，末尾依旧压状态。这是源码支持的独立 A/B 假设，但本轮无 torch/GPU、未运行实际优化器。第一步必须做公开合成单步核实 actual state bytes，不能以 builder 输出判断成功。若实际不能进入兼容的 4-bit state 路径，标 BLOCKED，不强制 hack 私有 API。

[SM89 backend profile L105–123](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/backend.py#L105-L123) 有明确 cuda_sm89 1 warp/2 stages、BPP8、PDL=false；Blackwell 原生 BF16 SR 指令不适用。Torch/Triton 版本用独立环境锁定，不装生产环境。

| 实验臂 | 参数存储 | m/v | Cautious | 目的 |
|---|---|---|---|---|
| A | 原FP32 | 原FP32 | baseline原 AdamW | 最强当前同轨迹基准 |
| B | FP32 | 仅合格叶 NF4/Dyn4 4bit | false | 隔离 state 量化影响，default精度岛不可盲信 |
| C | BF16-SR | 同 B | false | 隔离 remove master / weight SR 影响 |
| D（可选，非默认） | 胜者布局 | 同胜者 | true 或其它 | 单独算法变更；若质量已不过门不做 |
| E（参考） | FP32/BF16 autocast | 现有可信8bit状态实现（若已有） | false | 对同显存竞争方案判断，不必新安装替代库 |

控制 β=(.9,.98)、wd=0、eps 原值、学习率曲线、原 clip、loss、checkpoint 分块、effective batch、种子和训练 split；梯度/clip 仍在全部 backward 后，不启 step-in-backward。原目标 soft target、teacher分布、TV/direct 完全不变。先单 tensor/公开随机、小块及保护叶 smoke，再在既有 DUE 重训的授权窗口中做短 held-out。

执行建议：同版本原代码作为独立 A；候选依既有训练脚本增加 optimizer_kind 和显式 role manifest（本次不修改）。每一实验从同初始 checkpoint 独立训练，不从已结束的 C32 接着训。两个分支用同一数据顺序、相同数量有效训练 tokens，存 state hash、sample IDs hash、step、RNG 与 scheduler。只保存合规摘要，不上传用户私有训练语料。

- [ ] B01 单步后实际状态为2×uint8集成 nibble、FP32 scales 与合法FP32参数，保护叶仍原 dtype；若只摘要显示变化而实际没压，FAIL。
- [ ] B02 FP32岛、未知叶、小tensor、tie aliases 全数正确路由，frozen target head、embedding、controller SHA不变。
- [ ] B03 近零、极端、NaN/Inf、梯度为空/None、重复 step、checkpoint resume，step_index 与 RNG 状态一致；非有限拒绝不写参数、m/v、step。
- [ ] B04 公共同 shape 的小批次，分项训练 loss 与梯度（allow quant 状态造成合理轨迹差，不假装逐位等价），监控更新 RMS、clip率、val loss、防崩溃。
- [ ] B05 原训练/候选相同 tokens、公开 holdout 与按日期/会话隔离本地 holdout；成对重复seed，实际 peak/step time、optimizer fraction与质量区间。
- [ ] B06 只有在保持现有离线重训门和真实回放质量的前提下，释放实测显存/改变可运行 batch 或总训练时间有明确价值才 GO；建议真实峰减少≥0.5GiB或整训练墙钟改善≥10%，低于门或用户当前无容量问题则封存。
- [ ] B07 保留原 optimizer + 原训练 checkpoint，压缩 optimizer state 不可伪称可以精确恢复原完整FP32 moments；回滚重新从原 checkpoint 开始。任何候选草稿仍须走已有部署批准，不能自动上线。

### 4.3 Z03：masterless BF16-SR 和 CPU offload 的严格二阶段

只有 Z02 验明状态压缩需求而容量仍不足，才在独立 C 臂降低参数存储，启用软件 BF16 SR（逐张量实际 dtype 审计），不自动将敏感参数强制 cast；近零 delta、细小更新的 expected SR 与失效概率必须测。C32 的 zero-initialized delta 若直接 cast/demote 可能改变训练动力，不进行 C32 重启验证。未来新的循环研究需要重新审题、合法训练目标、matched-cost 对照。

注意 8bit Kahan residual、embedding row-v、Muon 都不默认启用。原仓 [core/config.py L24–43](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/core/config.py#L24-L43) cautious=True，m_nf4_sr=False；选择 C 必须先锁为与用户 B 相同的数学更新。

LayerPagedZipSR 当前真实导出，[distributed/layer_pager.py L40–89](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/distributed/layer_pager.py#L40-L89) 有 MemAvailable×85% 防护与共享层限制。旧 CPUOffloadZipSR/AsyncZipSRCheckpointAdapter 代码在 extras/distributed_archive，不能将历史论文数字视为当前安装后现成功能。对用户 Gen3 pinned H2D≈8.1GB/s，1GiB 单方向理论约133ms，动量及权重来回搬运、grad、event、pin headroom成本必须独立测，不能用其他卡的PCIe速度。若真采用 paging，首要是跨所有 visit/微批的梯度一次提交，以及安全 rollback；不能用训练 pager 重构生产 KV parking。用户实际RAM 62.5GiB，无须强行留4GiB VRAM，但需实测 MemAvailable/peak/RSS/pinned/swap-in/out。

## 5. Z04：真正的新增内存优化是词表轴，而不是再实现 token chunked CE

### 5.1 上游实现与当前项目差异

[CUDA chunked CE 实现 L302–357](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/losses/chunked_ce_impl.py#L302-L357) 自定义 autograd，forward 在 no_grad 分块算 F.linear，backward 分块重算与 addmm 梯度；普通 linear 路径能省整段 logits materialization。wrapped/quantized head fallback 另有图约束，不能当一样的内存峰。CPU测试[ L65–117 ](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/tests/cpu/unit/test_chunked_ce_and_logps.py#L65-L117) 有 dense CE、loss/gradient/bias 对齐，但未覆盖用户两分数组成、soft teacher、TV/reach/direct/cumprod。

MLX [optim/_chunked_ce.py L21–54](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/optim/_chunked_ce.py#L21-L54) 同时沿 token/词表切块，让本地可以在更小内存上精确计算 full-vocab logsumexp。N24 已按512行 token chunk，故先原实现只改 512→256/128 作为控制；若实际 peak 不受两个 score 面支配，停止，不写新内核。若存在瓶颈，再评估词表 tile 对现有 target shortlist 全支持分母的 exact 计算。

每个512×65536 FP32 score 是128MiB，lm 与 lm+ds 两个是256MiB（实际同时 live 的 buffers、logsoftmax、grad 及 allocator workspace需测，不能简单承诺省256MiB）；若128行×8192 vocab tile，单 FP32 面4MiB。但 teacher 分母实际是现有65K合法草稿支持，不是248320整 target vocab；不可暗中扩大或缩小 shortlist，也不可把之前 top64 teacher 条件归一化改变成新的目标并称等价。

### 5.2 数学合同：保留目标函数、分母和全局 top16

对单行 hidden h，head logits a_i=W_i·h，selector score b_i=a_i+g_i(h,prev)。既有代码对两个面分别计算 log_softmax，且 top16 基于 a_i。设稀疏 teacher 概率 p_i，可能因支持外而有效质量 P=Σp_i<1。weighted CE = P·logsumexp(z)-Σp_i z_i。词表轴流式计算 m 与 s：每 tile 更新 m'=max(m,max z_tile)，s'=s·exp(m-m')+Σexp(z_tile-m')，最后 LSE=m+log(s)。两路独立积累，精确保留 p 各行质量，不能为了方便把支持内教师强制重新归一化。梯度 dL/dz_i = P·softmax(z_i)-p_i；可在 backward 重算 tile 累加 h、selector 梯度。对于冻结 head 不算其 dW，但 h 的梯度不能丢。

全局 top16 从每 tile 取候选并合并；稳定 tie 需复现当前 engine/train 合同（含 target IDs、排序、temperature、top_p、top_k、mask）。TV 和 direct 依赖实际支持和候选，上游 hard CE 不能替代，逐项追踪 losses#296-309、reach/direct#429-439；选择 detached 的边界仅按原有 detach，不能不经评审改变梯度。

### 5.3 已实际执行的独立 CPU 验证

NumPy FP64 toy 11行×257词、17 hidden，8个 teacher ID/row，允许重复ID和质量小于1。dense 直接 softmax 与 vocabulary chunk 1/17/64/256，在线 logsumexp、weighted CE、dH、dW 对照最大绝对差分别 4.44e-15、2.33e-15、1.78e-15、5.55e-17；断言<1e-10。脚本见附录。这证明**数学方法**，未验证 N24 两个 score、top16 tie、TV/direct 或真实 BF16 CUDA accumulation，也不代表省显存的百分比。必须先将 toy 扩充为实际两路目标函数 oracle。

### 5.4 Z04 实验卡

| 臂 | 同一冻结样本与目标 | 预期 |
|---|---|---|
| A | 现有512行 + checkpoint | baseline |
| B | 256/128行 + 完全现有 loss | 最小调参控制 |
| C | A/B 中较强者 + 单独 vocab tile | 比较峰值和重算额外 GEMM |
| D | 两路 logsumexp + global top16 + existing soft teacher/TV/reach/direct | 所有分项逐步对齐才可做；不是只报CE |
| E | exact frozen-head chosen-token logp for 扩展评测 | 作为未来合法的教师/草稿质量测量器；不再训练已结案 C32 |

- [ ] L01 2/8/17 小词表、重复 target ID、mask、空有效行、极端 logits、P<1、不同 tile boundary；loss、gradient、global candidates 分支相同。
- [ ] L02 BF16/FP32 matmul 的实际 shift、bias、softcap、精度/accumulator/rounding 与 dense reference 对齐，比较 dH 和所有可训练 selector/映射叶梯度。
- [ ] L03 验证位于 tile 边界、tie 和错过 top16 的反例，固定排序与 target token identity；QAT STE、梯度裁剪 timing 不变。
- [ ] L04 固定 seed 对现有 N24 的所有 loss 分项、离线 acceptance、step delta/trajectory；若都无吞吐/显存收益 NO_BENEFIT。
- [ ] L05 实际 profile 记录 A/B/C/D 的 workspace、峰值、每阶段墙钟，与 B=最强行分块 baseline 比较。建议peak净省≥256MiB且不明显变慢，或能承载必要的 real training batch；不因 toy 通过上线。
- [ ] L06 完整重训仍通过现有 gate，明确训练省内存和草稿 inference acceptance 的因果区别；目标采样、输出一致性与真实调用另测。

---

## 6. ZipSR-MLX：M1 Pro 能否用，和用户循环模型有哪些直接关系

### 6.1 MLX 的实际架构

[Metal kernel L101–137、713–837](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/kernels/zipsr_metal.metal#L713-L837) 也是 BF16 parameter bitpacked、FP32计算、SR写回。block128 的4bit两动量与 scale 相同；m 默认 RTN（[policy](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/core/policy.py#L46-L68)）。另有 INT8-RTN+UE8M0 Muon：动量一字节/值+每128值1字节的 exponent scale，理想1.0078125 B/p 状态；[Metal L304–323、402–425](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/kernels/zipsr_metal.metal#L304-L323) 先恢复动量，Polar Express 再做正交更新。这不是 INT8 inference 权重。row_v_int8_m 是每行 v 标量+int8 m与 scales；[memory_plan](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/core/memory_plan.py#L90-L121) 计每行4B，16KiB page取整，不能按统一1.03125B/p对任意 shape。

Path B C++26 primitive 的主要价值是张量 donation/避免 CoW、批量 dispatch，Metal_py fallback 更易部署但作者实测不同精度 math mode。M4 单次optimizer 1.5B 158.96 ms/6.700GiB（C++ extension）对 legacy metal_py364.94ms/7.108GiB，是 isolated step。M4 16GiB 作者测 Qwen2.5 1.5B seq64：single graph unclipped 405.93ms/6.479GiB；逐层 P1b 599.35ms/5.369GiB，节约1.11GiB但+47.6%迭代时间。作者 E2E 的短序列训练及验证由重复一段短文本或算术 ID 构造；[脚本 L310–336](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/scripts/bench_e2e_offline.py#L310-L336)，不能作为充分的长期模型质量证明。

### 6.2 M1 Pro 硬件与部署契约

用户 M1 Pro 32GB unified、200GB/s理论，不是作者 M4 16GB 或 CUDA4090。Apple M1是Apple7（[官方GPU family表](https://developer.apple.com/metal/Metal-Feature-Set-Tables.pdf)），通用 MLX 支持 native Apple Silicon、需合适 macOS/arm64 Python（[MLX 安装文档](https://ml-explore.github.io/mlx/build/html/install.html)）。项目纯Python/Metal_py路径 MLX≥0.30.1；Path B C++ extension要求 MLX≥0.31，预编译 wheel macOS15+、Python/MLX 精确 ABI。M3+ direct_l1 仅 arch_gen≥15 且合适 shape≤4096，[backend 实现](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/kernels/cpp_primitive/zipsr_muon_ext_primitive.cpp#L167-L181) M1 不采用此路；不能用 M4 的优化系数外推 M1。

可保留 M1 做公开 microbench/数值探针，若未来用户授权可单独 smoke：native arm64、系统版本、Metal compile、backend_info、精确 ABI、一次相同 seed update、实际 active/peak + swap + 完整梯度、独立验证集。避免强改 wired limit，不启动新的重型训练服务；推理工程不是训练引擎，用户也未要求把 Pi/Codex 迁到 Mac。

### 6.3 关键真实风险：有精度保护名册不等于实际路由

已核实 [policy.py L263–280](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/core/policy.py#L263-L280) 和 [arch_tokens.py](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/core/arch_tokens.py#L87-L108)。开启 row_v_int8_m 后，类似 model.ple_embedding.weight 的名字可能因为后缀 _embedding、BF16且≥32000行而匹配；[实际 leaf runner L51–70](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/optim/_mlx_leaf_runner.py#L51-L70) 先 row-v 再 island；[现有测试 L47–71](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/tests/cpu/core/test_multiarch_routing_contracts.py#L47-L71) 对此主要测 is_fp32_island、not Muon，而未覆盖最终 optimizer 路由。这是源码审计发现的**上游静态风险**，未在用户产品实际触发；默认 embedding FP32 不启用 row-v。禁止据此声称你的生产引擎有漏洞。

借鉴的正确方向是 Z00 semantic manifest 和独立最终执行分支的测试：保护 PLE/N-gram、GDN recurrent、norm、router、HC、controller、vision、tie/head；强制 frozen hash、实际 role 优先级，不以名字猜测。可导出一份空白 param_manifest schema，未来 optimizer/fine-tune 与推理 loader 的混合精度分配都可借用这一原则；不再改变已经 v518 归因的 IQ3_S expert 或 Swift overlay。

### 6.4 循环共享权重和逐层更新为什么冲突

[MLX _layerwise_trainer.py L46–63](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/optim/_layerwise_trainer.py#L46-L134) P1b 不支持全局 clip 或 grad_accum≠1；[L285–309](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/optim/_layerwise_trainer.py#L285-L309) 倒序逐物理 layer 求梯度、立即改写参数。一旦循环共享物理层、跨 visit 调用或 tied embedding/head，所有对同一物理 W 的梯度必须在相同旧 W 下聚合。若前一 visit 的反向提前改变 W，后续反向不再对应原 forward，也无法正确全局裁剪。严格 Z06：

~~~text
old_version：一次 forward 全部 repeat visits 使用同一物理参数版本
g_total(param UID) = sum(all visits, all microbatches, all tied usages)
global clip(g_total) 及非有限检查必须完成
每个参数 UID optimizer update once，版本原子递增
失败不得留下半个训练 step 的状态，checkpoint resume 可复现
~~~

这也是 CUDA step-in-backward 与本地 N24 全局clip 1.0 的冲突。用户已明确保持 v527 终止；此处只做玩具 shared-layer regression，不重开训练。若新模型确实采用层不共享、没有全局 clip/ga 的算法，可另立试验，不用 C32 结果替代。

## 7. ZipSR-Silicon：实际硬件证据、近存计算与可迁移边界

### 7.1 392-bit / SRAM 形式化布局，不是可用 4090 推理 kernel

[位布局 word392.py L63–98](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/core/word392.py#L63-L98)：392bit=49B/16个参数，其中32B W、8B m、8B v、1B均摊scale；8拍构造block128、两FP32 scale。512bit padding到64B时比49B多15B，节约23.4375%。这是训练 optimizer word，并非新的推理 FP4 checkpoint。

[顶层 RTL 范围 L3–15](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/rtl/nearsram_zipsr_hardip_top.sv#L3-L15) 和[数据通路 L140–188](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/rtl/nearsram_zipsr_hardip_top.sv#L140-L188) 显示16路地址/冲突控制器与单通道392-bit pack/unpack，一条 BF16 SR，一条16周期 Dyn4 判位。实质演示每拍只改 lane0 权重，其余15个权重 lane 和 m/v 透传；FP32 EMA、rsqrt完整 Adam 更新和49MiB storage macro 不在这片零DSP合成范围。0-DSP 是局部 RTL 综合性质，不代表真实芯片功耗、面积、Fmax 或完整 optimizer吞吐。1GHz、12.544TB/s为假设工作点，不是 silicon measured 或 physical place&route。

16×16 bank ×4096 words×49B=49MiB，可存16,777,216 trainable positions。带BF16梯度的5.0625 B/p 与8.125 B/p R/W throughput 分别是不同口径，不能相加或直接作为完整模型内存。C32 28.42M 参数即便全部符合理想布局也需要83.0MiB persistent、137.2MiB含BF16 grad；历史4090 L2 72MiB不是可独占配置的近存 SRAM，甚至理想 C32 也放不下。不能将其直接映射到现有 CUDA VMM 池。

### 7.2 XOR checkerboard BRAM

作者仿真将每16×16坐标映射成 256 bank，bank_y = row低4位，bank_x 由 row/col 高低2位 XOR，color = r0 XOR c0。对 row/column transpose，16-wide aligned tile 及分别使用 black/white 的两工作流，报告低冲突；无 XOR、未分色、单端口有明确负结果。4×4 tile必须4-word对齐。它说明“排布＋访问模式＋真实端口数”的数学模型，但4090 的 shared memory、warp、SMEM bank mapping、L2/DRAM、TMA/warp scheduling 与此完全不同。用户已做多种 SM89 kernel 和 L2 预读，并关闭预读宽度>3/专家scale-only；因此不因 checkerboard 宣称新的专家权重或 QSA KV 读写优化。只有真实 SASS/transactions 显示未解决 conflict 且新 lane 布局符合原数值门，才独立开具体问题，而不是新建 RTL 项目。

真正可借鉴：用冲突负对照说明结果来自硬件约束而非测量偏差；把容量、off-chip bytes、写回、实际读写 port、计算、FLOPs、重算分离。[roofline.py L158–216](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/sim/roofline.py#L158-L216) 的公平基线要求两方案都能 fit 时才报告同口径 speedup；不 fit 时报告可执行性转折。对用户 4090 按实际 945.9 GB/s 显存带宽、Gen3 有效8.1GB/s H2D、真实总峰与 Amdahl 拆分。训练优化器阶段耗时占比和 inference 为零的事实要明确，不能把 LPDDR5X/HBM 模型的加速比移植到用户 GPU。

### 7.3 Z01：跨后端 stochastic rounding 合同不是一个“bit-exact golden”能解决

这是三个仓库横向复核最有意义的发现。Silicon [core/bf16_sr.py L44–57](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/core/bf16_sr.py#L44-L57)、[bf16_sr_unit.sv L32–65](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/rtl/bf16_sr_unit.sv#L32-L65) 对正向位串用 remainder>r 进位；CUDA [step_device L66–75](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/kernels/step_device.py#L66-L75) 与 MLX [zipsr_metal.metal L101–119](https://github.com/a2o-labs/zipsr-mlx/blob/8a2222bd8f52c3b423ecce415f7bf4ad7679ffac/src/zipsr_mlx/kernels/zipsr_metal.metal#L101-L119) 采用 bitwise u+r 后截断，特值处理也有差异。

| 独立枚举测试 | Silicon | CUDA/MLX | 结论 |
|---|---|---|---|
| 0x3f808000 midpoint，全部65536种 uint16随机字 | 32768次进位 | 32768次进位 | 同一r输出65536/65536不同；用65535-r对照才同位 |
| 0x7f7fffff FP32最大有限 | 65535次可向Inf | 保护阈值令截断为最大有限BF16 0x7f7f | 有限极值政策不同 |
| 0xffa01234 负NaN | quiet、保留符号 0xffe0 | CUDA canonical 0x7fc0；MLX 0xffe0 | NaN representation 不一致 |

中点测试由主审独立 NumPy整数枚举实际执行（附录脚本）；后两组子代理用独立整数等价式枚举/核对代码。不是对运行中的三种 GPU/RTL 做过比对。不能因为同 seed 的结果不同就判断后端错误，也不能因为相同进位概率就宣称同 checkpoint 逐位一致。需要分成三个等级：
1. 统计无偏/误差有界；对输入分布与随机字明确离散化。
2. 同一后端、同一版本、同一 seed、step、参数UID/time order可重放。
3. 跨后端位级一致只有在明确统一 random word mapping、NaN/Inf/overflow、subnormal/FTZ 等规则后才能要求，否则报告不同合同。

Dyn4 [core/dyn4_sr.py L40–72](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/core/dyn4_sr.py#L40-L72) 定点判位式 x·65536>span·r；均匀16bit random下进位比例 ceil(65536x/span)/65536（例如1/3→21846/65536），误差小于1/65536，非任意实数严格连续无偏。CUDA 实际 v SR 随机字用24bit概率空间，不能用 Silicon 16bit黄金测试逐位判CUDA错。

### 7.4 将形式化思路转化为低成本软件验证

本地已有 CUDA selftest、bitwise replay、v525 2700采样分布枚举、Graph恢复改进等。无需另造一套庞大形式化平台。可借鉴 [packer_formal.sv L97–116](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/formal/packer_formal.sv#L97-L116) 对 ready/valid、丢拍、重复、逐字段、scale顺序及整块commit 的 assertion 模板；[packer_formal.sby L1–11](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/src/zipsr_silicon/formal/packer_formal.sby#L1-L11) 实为20步有界 BMC，不意味着所有任意时长协议或完整芯片被证明；[run_rtl_formal_mutants.py L27–53](https://github.com/a2o-labs/zipsr-silicon/blob/ce86c05c9e948e795b66f192aa35c42bfc01140e/scripts/run_rtl_formal_mutants.py#L27-L53) mutation 测试设计有价值，但部分 BF16 mutant 只匹配失败文件名，本地应以精确标签提高证据质量。

- [ ] V01 半ULP、零、异号、次正规、最大有限、±Inf、quiet/signaling NaN、精确可表示值的数学 oracle 和实测不同策略边界。
- [ ] V02 选定低16位全集穷举，进位次数准确；Dyn4 边界的离散概率与最大误差，不将180组默认测试等同全域。
- [ ] V03 同 backend 同版本固定 RNG counter+UID+seed+step，单步/续跑/异常跳过bitwise合同；不要复用跨后端随机字未经转换。
- [ ] V04 人为反转比较符、交换 nibble、错移scale、丢/重复拍、错误 generation/offset；负例必须命中预期 assertion，不将 OOM/编译失败/任意非零返回算正确检测。
- [ ] V05 训练前 fail-fast 非有限 policy 与恢复测试，避免坏梯度引发半参数更新；采样和推理数值保持已有合同，不对在线权重、KV 注入随机误差。
- [ ] V06 复用当前 Rust/CUDA/CPU oracle组织，将未来权重 packing、量化 recode 和 draft training 引入算法独立负对照，不新建大工程。必须遵守 v526 的单核0.10ms已关闭结果；形式化可靠性不要求用吞吐提升来证明价值。

---

## 8. Z05：可逆训练权重差分、版本完整性和回滚

CUDA [sync/delta_artifact.py L244–280](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/sync/delta_artifact.py#L244-L280) BF16 位序映射后模65536差值，FP32 exact mode模2^32；[export L413–444](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/sync/delta_artifact.py#L413-L444) 支持 safetensors delta、密集或 sparse block；[apply_ L470–495](https://github.com/a2o-labs/zipsr-adamw/blob/714508a322e6e0736d22a7006489084f48d55faa/src/zipsr_adamw/sync/delta_artifact.py#L470-L495) 对 FP32 mod32 合并与 alpha=1 复原、BF16 sparse signed ULP+逆转。与普通浮点差加回后可能舍入不同，模整数位平面能构造 exact 等价恢复。

这一技术可作为详细训练 artifact 去重/回滚的储备，而不是运行时 speculative KV 回滚（不是同一对象），更不能在 production decode 正在读权重时原地热改。UPSTREAM exact 名称也必须约束实际参数：min_ulp=1、不能阈值丢更新、topk_frac 不截断、alpha=1、所有目标 tensor keys 与 dtype/shape/基线身份真正匹配；若改变 min_ulp/topk 或 alpha 混合则是有损近似/新模型。有稀疏度 p 时索引额外成本可能超过密集完整权重，不能只报 delta payload。源工具使用 FNV fingerprint，对用户项目版本发布建议额外用 SHA256 完整 base/target/manifest，包含 tokenizer、quant、shape、optimizer schema、step、seed；训练私密样本不落入 artifact。

如果未来某轮草稿微调需要多个模型候选、传输或恢复多次，先离线比较现有 safetensors + manifest、普通压缩/hash 与可逆差分：相同文件实际 bytes、CPU time、SSD 写入、peak RAM、完整还原 hash，随机损坏或 base不匹配必须拒绝。对 790MB 草稿现有完整文件可能已经足够小，无真实成本/可归因收益不改发布。任何训练 delta artifact 都不代替 optimizer state checkpoint；恢复模型权重并不自动恢复 m/v、RNG、scheduler。不要将新版本模型和旧 version KV/Graph 混用，已有独立部署与 prefix salt 机制应继续保护。

- [ ] D01 只针对相同参数版本的 exact BF16/FP32 位平面 roundtrip、正反方向、原始量化格式不变；先 CPU 公共fixture。
- [ ] D02 基线hash、dtype、shape、缺/多键、alias、truncation、重复index、损坏metadata等负例精确拒绝。
- [ ] D03 下次真实草稿保存若有明显容量/时间压力，只有 exact artifact 的 byte和恢复时间显著低于原有完整 checkpoint 与普通压缩才保留；建议至少25%实际轻量化且无恢复延迟退化。
- [ ] D04 staging 完整还原、所有 tensor/model hash 一致之后原子发布给独立测试进程；推理 cache identity 必须换代，用户已有生产上线门与审批不绕过。
- [ ] D05 rollback测试包括取消/磁盘不足/半文件和错误基底，原模型文件原样保留。Z05 当前只是技术储备，不自动搬运生产权重和私有数据。

---

## 9. Z07：正式实施计划、实验矩阵、质量门与停止规则

### 9.1 独立实验步骤与依赖

所有编号是本方案局部名称，正式接入应挂原 Q4重训/N24/真实任务合同及先前闭案原因，不创建重复台账号。用户已停止 Colab GPU 抢占，不发起任何租卡或队列。不运行用户本地设备或 GPU、不改配置、模型、代码；随后若明确授权，按现有合同隔离工作区执行。

| 任务 | 独立交付 | 资源、依赖 | 停止条件 |
|---|---|---|---|
| Z00a | 读取最新 ledger、冻结 commits、参数与 state manifest、实际训练成本阶段 | CPU，现有权重 metadata | 无权重/数据授权则 BLOCKED；不能臆测精度路径 |
| Z01a | 独立 bit oracle、指定断言 mutation test；现有 sampling/quant兼容 | CPU，不触碰训练图 | 若已有相同覆盖，仅补新增反例 |
| Z04a | 现有目标函数 toy 双 head+global top16+TV分量与梯度；现有512缩小control | CPU，Z00 | 不保持数学合同，立即停 |
| Z02a | 公开合成单步/精度route proof，state storage bytes | 授权 SM89 小测试，Z00/Z01 | 不是压state模式、冻结对象改变、NaN/clip冲突 |
| Z02b | 实际下一次 DUE草稿重训，原FP32 vs FP32+4bitstate | GPU 窗口另获授权 | 质量降级、训练实用收益不足，不部署 |
| Z03 | 可比 Z02 胜组 vs masterless BF16-SR；只变weight state | Z02过门且容量需求持续 | 任何重要质量下降、灾难性输出/任务回退 |
| Z04b | 真实 shape 与既有行分块A/B、谱和grad的词表tile | Z04a全过且profile指明确有峰值 | 目标不同/Top16错/峰值或训练成本没实际收益 |
| Z05 | 可逆 delta checkpoint/rollback 小fixture，必要时真实 artifact | 仅有源版本完整且真实传输痛点 | 不可精确恢复、与已有工具无增量 |
| Z06 | shared parameter accumulate-once与clip的负对照；硬件roofline 独立记账 | CPU，未来新模型/新训练 | 不重启 C32，不默认启step-in-backward |
| Z07 | 原结果+新单项、累计质量、实际VRAM/秒、rollback | 仅实际启动的胜者 | 任何原合同不通过即停止 |

### 9.2 实验公平性与端到端发布

将当前 trainer 的原始β、wd、eps、scheduler、clip、effective microbatch、数据/teacher、QAT、冻结层作为不可随意改的合同。在 A/B 优化器比较时禁止同时改变梯度累积、clip、loss、target head、量化词表、自动混合精度；Cautious/EMA/Kahan/Muon 等独立臂。按现有 private-on-device 数据规则固定日期/会话分组；不能将真实用户 Pi 轨迹、prompt及模型权重泄露到云端。

对照先在当前原参数环境用同版本自比，冷/热 optimizer init及稳态分开，重复三组不同种子（正式更多样本按质量门决定），训练相同 token/step预算，记录全部失败/超时；CPU参考 bit/概率/gradient；训练收敛、holdout loss/accuracy、draft candidate/final接受率、NF4/Dyn4 state distribution、梯度范数/裁剪比例、nonfinite、parameter freeze SHA；真实引擎采用验证不改变 target sampler、有效tok/s、每轮acceptance、模型时间TTFT/ITL、Pi/Codex成功率、seconds/success 的完整回放。质量/速度不得混同：

- [ ] Q01 同后端状态持久化与恢复，Same seed/step counter；跨格式若无法位级恢复完整 moments 明示，原checkpoint独立存。
- [ ] Q02 任何训练变体不得直接宣称推理速度提升。candidate draft 必须由原 target verify，随机 p/q 保持严格分布，原有固定 greedy/token回放与状态hash过门。
- [ ] Q03 用户既定重训离线提升≥0.5%、公开集退化≤1% 等现有合同优先；保留训练失败与拒绝分母、真实HTTP/Responses接口、工具调用回放及 xhigh/high 分开。
- [ ] Q04 量化模型或 selector 有行为变化按现有 AGENTS.md 档位跑质量门，配对区间不充分标 unresolved，不能用单 seed 平均接收数晋级。
- [ ] Q05 实际 allocator peak、RSS/pinned host、PCIe、swap-in/out、GPU时钟与 thermal；max显存未超合同比较，不将权重节省与state、激活、workspace重复计。
- [ ] Q06 若三仓各自结果冲突，优先比较固定参数/状态、真实后端、同形状和同算术；统计SR、同backend determinism、跨backend bitwise分三档。
- [ ] Q07 独立审批后仅部署已验候选，保留原草稿/权重、bin/preset、原optimizer checkpoint；现有 driver_guard 不变，实际服务状态不探测、不擅自切换。

### 9.3 交付与回滚

每个结果用既有台账实验合同记录：冻结源码 SHA、模型与训练参数 hash、trainer配置、数据分割/数量、seed、真实字节记账、actual backend/profile、state keys/dtype/size、opt.step versus全步time/训练窗口、阶段性 peak、OOM/nonfinite、回滚、入选/否决。只生成文本与可信统计，绝不删除原始失败 evidence。若性能无关瓶颈、质量没够或训练成本不值得，标 NO_BENEFIT/DEFERRED。

最终最值得做的不是追逐4-bit optimizer跑分，而是**使下一次既定 DFlash2 重训能用相同目标与质量在更少的激活/状态显存下运行，并通过正确的数值与生命周期门**。这些能力可未来复用于循环模型研究的新课题；不把 C32 单 token改善作为重启理由，也不写一套新的推理栈。当前 Qwen4 inference backend 没有 optimizer states，ZipSR 无直接速度收益。本文件不承诺训练速度或未来模型质量。

---

## 10. 附录：本次独立 CPU oracle（已运行）

云端无 PyTorch，使用 NumPy 做数学检查，未导入三仓项目库。示例脚本不包含用户数据或模型权重。运行输出：

~~~text
weighted_sparse_ce_vchunk 1 max_abs_err 4.440892098500626e-15
weighted_sparse_ce_vchunk 17 max_abs_err 2.3314683517128287e-15
weighted_sparse_ce_vchunk 64 max_abs_err 1.7763568394002505e-15
weighted_sparse_ce_vchunk 256 max_abs_err 5.551115123125783e-17
BF16 midpoint: equal distribution, same-r differences 65536
C32 FP32param_m_v_GiB 0.3176 zip_ideal_GiB 0.0811 zip_withBF16grad_GiB 0.134 BF16weight_alone_GiB 0.0529
draft_assumption FP32param_m_v_GiB 4.4145 zip_ideal_GiB 1.1266 zip_withBF16grad_GiB 1.8624 BF16weight_alone_GiB 0.7357
3B_dense FP32param_m_v_GiB 33.5276 zip_ideal_GiB 8.5565 zip_withBF16grad_GiB 14.1445 BF16weight_alone_GiB 5.5879
6.74B_dense FP32param_m_v_GiB 75.3254 zip_ideal_GiB 19.2237 zip_withBF16grad_GiB 31.7779 BF16weight_alone_GiB 12.5542
Inkling_26.4B FP32param_m_v_GiB 295.043 zip_ideal_GiB 75.2974 zip_withBF16grad_GiB 124.4713 BF16weight_alone_GiB 49.1738
Qwen4_35B_excl_PLE FP32param_m_v_GiB 391.1555 zip_ideal_GiB 99.8261 zip_withBF16grad_GiB 165.0187 BF16weight_alone_GiB 65.1926
~~~

~~~python
import numpy as np
from fractions import Fraction
# Independent arithmetic checks, NOT upstream kernel parity or model training.
rng=np.random.default_rng(4090)
n,h,v=11,17,257
H=rng.normal(size=(n,h)); W=rng.normal(size=(v,h))
y=rng.integers(v,size=(n,8)); p=rng.uniform(size=(n,8)); p=p/p.sum(axis=1,keepdims=True)*rng.uniform(.55,1,size=(n,1))
P=np.zeros((n,v)); np.add.at(P,(np.arange(n)[:,None],y),p)
Z=H@W.T; zmax=Z.max(axis=1)
lognorm=zmax+np.log(np.exp(Z-zmax[:,None]).sum(axis=1))
loss=(P.sum(1)*lognorm-(P*Z).sum(1))
dZ=P.sum(1)[:,None]*np.exp(Z-lognorm[:,None])-P
dH=dZ@W; dW=dZ.T@H
for chunk in (1,17,64,256):
    m=np.full(n,-np.inf); a=np.zeros(n); weighted=np.zeros(n)
    for start in range(0,v,chunk):
        end=min(v,start+chunk); z=H@W[start:end].T
        next_m=np.maximum(m,z.max(1))
        a=a*np.exp(m-next_m)+np.exp(z-next_m[:,None]).sum(1)
        m=next_m; weighted+=(P[:,start:end]*z).sum(1)
    lp=m+np.log(a); l=P.sum(1)*lp-weighted
    nh=np.zeros_like(H); nw=np.zeros_like(W)
    for start in range(0,v,chunk):
        end=min(v,start+chunk); z=H@W[start:end].T
        d=P.sum(1)[:,None]*np.exp(z-lp[:,None])-P[:,start:end]
        nh+=d@W[start:end]; nw[start:end]=d.T@H
    err=max(np.max(abs(l-loss)),np.max(abs(nh-dH)),np.max(abs(nw-dW)))
    assert err<1e-10
    print('weighted_sparse_ce_vchunk',chunk,'max_abs_err',err)
# SR comparison: two integer laws for interior finite value.
r=np.arange(65536,dtype=np.uint32); u=np.uint32(0x3f808000)
a=((u+r)>>16); b=(u>>16)+((u&65535)>r)
assert int((a==0x3f81).sum())==int((b==0x3f81).sum())==32768
assert np.array_equal(a,b[::-1])
print('BF16 midpoint: equal distribution, same-r differences',int(np.sum(a!=b)))
# Model memory arithmetic; numbers only for qualification, no real allocator or training.
for name,pcount in [('C32',28420000),('draft_assumption',395000000),('3B_dense',3000000000),('6.74B_dense',6740000000),('Inkling_26.4B',26400000000),('Qwen4_35B_excl_PLE',35000000000)]:
    print(name,'FP32param_m_v_GiB',round(pcount*12/2**30,4),'zip_ideal_GiB',round(pcount*3.0625/2**30,4),'zip_withBF16grad_GiB',round(pcount*5.0625/2**30,4),'BF16weight_alone_GiB',round(pcount*2/2**30,4))

~~~

实际执行范围：三个源码仓引擎下载与固定SHA、指定源码和论文/台账读取、独立CPU公式与随机字枚举。未安装或运行三仓代码、未使用用户GPU/本机或修改任何项目。
