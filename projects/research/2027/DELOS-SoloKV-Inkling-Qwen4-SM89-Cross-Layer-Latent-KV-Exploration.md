# DELOS × SoloKV：面向 Inkling / Qwen4 的跨层共享潜在 KV 探索方案

**版本：v1.0｜日期：2027-01-01｜硬件：RTX 4090 SM89 / 24 GiB，主机 RAM 62.5 GiB，PCIe Gen3 ×16**

**定位：独立技术储备与后续实验合同。** 本文整合两路 Astra 6.2 Max 的论文与源码审计，依据截至本轮核查的实验台账 v3.0.561。只提供后续方案，不启动 GPU 实验、不更改生产、模型权重、已有台账或原计划。本文的所有预测均为计算值或待验证目标，不是实测结果。

## 1. 执行摘要与方向选择

DELOS（Depth-Independent KV Caching for Pretrained Language Models）最值得研究的不是把 KV 从 FP8 改成 INT4，而是改变 KV 的组织维度：把一个 token 在各注意力层生成的 K/V 编入一个共享低秩潜在向量。当前 token 仍使用精确 K/V，已完成的历史 token 使用共享编码。

对已有循环引擎而言，最有价值的第一步是 **在现有 Inkling R4-B 跨 visit KV 容量实验中加入联合编码对照**：只尝试同一物理全局注意力层的不同循环 visit，保持原生 R3 计算、位置语义、卷积和 recurrent 状态不变。它和 LastKV 的最后一层 donor 不同，能让每个循环贡献信息，可能修复单 donor 丢失早期循环 K/V 特征的问题。此为新假设，而不是已证明的修复。

| 优先级 | 研究点 | 交付结果 | 触发条件 |
|---|---|---|---|
| P0 DL00 | R4 证据补齐、KV 采样接口、模型身份 | 可重放的原始 K/V/Q 轨迹与字节账 | 先完成原 R4 A/B/C 的准备及 A4 对照 |
| P0 DL01 | K/V 分离归因、查询漂移对照与联合低秩编码 | 等字节下 donor/联合编码质量对照 | 有真实 KV 轨迹；无需 GPU kernel |
| P0 DL02 | 固定精度尾、跨 visit 历史行的封存与读取合同 | 分段/投机/恢复不改变同策略语义 | CPU oracle 能通过所有边界测试 |
| P1 DL03 | Inkling 同物理层的联合 latent PoC | 最小精确参考与容量、质量收据 | DL01/DL02 均过门 |
| P1 DL04 | SM89 码域 attention 与显存池接入 | CUDA 原型、显存及端到端消融 | 确有可用容量收益和质量余量 |
| P2 DL05 | Qwen4 共享层潜在表示诊断 | 10→5→2→1 分组的等容量数据 | 当前 Qwen4 计划收口且确有容量压力 |
| P2 DL06 | 可选 codec 校准和长期服务验收 | 独立训练、真实 agent 质量门、回滚 | 无训练版本质量差距可修复，且有批准的独立资源 |

**推荐顺序**：DL00 → DL01 与 DL02 → DL03 → DL04。DL05/DL06 是条件分支，不并行占用当前 Qwen4 的 GPU 窗口。

论文和项目都没有为用户当前 SM89、混合精度模型、DFlash2/DSpark2、200K 多 agent 负载提供无损证明。本方案不以论文的 10× 压缩比作为本地吞吐承诺；能否释放显存且不损害实际编程任务，是第一性问题。

## 2. 固定证据与现有系统基线

### 2.1 可复核的上游版本

- [DELOS Zenodo 记录](https://zenodo.org/records/25782297)，DOI 10.5281/zenodo.25782297；2026-12-30，12 页 v1，CC BY 4.0。
- [论文 PDF](https://zenodo.org/records/25782297/files/delos_preprint.pdf)，MD5 4f0b38372817a3f2b35527d349c1b94f。
- [SoloKV 源码固定提交](https://github.com/Alexios-M/SoloKV/tree/474095d8a72e53c86f44357ddf6e866a5746fc60)，许可证 Apache-2.0，移植时保留 LICENSE/NOTICE 和修改说明。
- [SoloKV Qwen4 实测报告](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/docs/BENCHMARKS.md)。这是仓库的工程测试，与论文中的六个模型实验分开解读。

### 2.2 本地引擎与台账的基准

- [inkling-4090-engine 固定 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd)。
- [CodexGame ledger v3.0.561](https://github.com/lkyprogramer/CodexGame/tree/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger)。
- [Inkling 探索候选分支](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08)。实际启动实验时应再次记录最新兼容分支，不直接将该候选当作线上版本。
- 4090：24 GiB VRAM；Xeon Silver 4216 16C/32T，主机约62.5 GiB 可用 RAM，pinned H2D 实测约8.1 GB/s。
- Qwen4-35B-A3B：30 GDN + 10 QSA，生产基线为混合精度 GGUF、Swift attention overlay、PLE、FP8 KV、DFlash2；Z10 专家候选已进入质量验收。
- QXP 新容量合同：4310 MiB pool，最低 idle VRAM 448 MiB，稳定期波动≤32 MiB，无冷启动后交换，前缀命中 P90≤1.5 s。必须注意它不同于更早的 1024 MiB 规则，不能混用。
- v561 QXP F3 两路共342,064 token（165,010+177,054），26 请求中24次前缀复用，P90 414 ms / max711 ms，最低531 MiB、零 eviction、6 MiB 波动；必做两小时真任务 soak 尚未完成。优势尚未转化为已批准部署。
- 旧 FP8 K + 4bit V 的 QX 额外 KL 短 .0065、长 .0098；FP8 K + 3bit V 短 .0174、长 .0290；Hadamard 3bit V 短 .0071、长 .0101，全都远超既有上置信门 .0016。DELOS 不得以同一套低位 V 重跑作为新发现。
- 当前 Qwen4 的关键任务仍是 Z10 质量、MQ 真实任务结果与 MX/QXP；不把新 KV 技术插入它们的对照实验。

### 2.3 Inkling 已有研究边界

[台账 07_tasks R4](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L69-L73) 明确 R4 A/B/C 为 NOT_RUN，因此不能称为已经实现、验证或失败。

[原 R4 研究合同](https://github.com/lkyprogramer/CodexGame/blob/47e5124406a909cac5eaf8a1c16d58898d6b9e48/ledger/research/20261130/loop.md#L129-L146) 的 R4-B：同一物理全局层 11/17 的历史重复 visit，使用最后一轮 donor，保留各轮近尾，8 个远历史流合并至4个。固定 W 包含当前 query，cut=pos−W+1；原来测试宽度1/8/16，后续 FastLoop 合同追加4096，必须重新核查对所有 in-flight 模式的兼容性。A4 varloop 基线优先。R4 是容量线，而非宣称加速线。

R17：A1 在8K、32K、130.9K 的 KL 已分别达到 .0280/.0621/.0636，A4 两个短样本 .00187/.00161。它同时改变前缀运行深度和复制 conv/state，不能据此孤立归因所有 KV 共享都不行。反过来也不能用 DELOS 论文宣布 R17 的失败已被修复。保持 R3、所有 conv 和 recurrent 状态，是 DL03 的核心实验控制。

C32 两轮路径在48道普通思考编程题上原生 R2 为0/48、C32-R2 为7/48、442.02s，R3 为48/48、142.81s；每成功题耗时约21.2×。这条路径仍关闭。DELOS 的 codec 不应被包装成减少循环次数的新理由。

## 3. DELOS 在数学上改变了什么

### 3.1 从独立 K/V 到联合潜在向量

令每个历史 token t 的全局注意力层集合为 G，每层预位置旋转的 K/V 展平为 k_i(t), v_i(t)。普通 KV 为每个 i 保存一对向量。DELOS 类方法构造：

    x_t = concat(k_1(t), v_1(t), ..., k_g(t), v_g(t))
    z_t = sum_i E_i^K k_i(t) + E_i^V v_i(t)
    approx k_i(t) = D_i^K z_t
    approx v_i(t) = D_i^V z_t

E/D 是 codec 的编解码投影，不是模型已有的原始 QKV 权重。实现可选拆分 K_rot、K_nonrot、V，避免把位置旋转混进一个不能吸收的线性投影。若历史 K 不需位置相关旋转，可以先变换 query，再在潜在空间做内积；V 的线性 decoder 可以在 attention 权重求和以后应用一次：

    q_lat = transpose(D_i^K) q_i
    logits_t = dot(q_lat, z_t) + positional_bias_i(t)
    o_i = D_i^V sum_t softmax(logits)_t z_t

这个等式的条件是同一套线性 decoder、正确位置语义与精度策略。若 RoPE 作用于每个不同位置的 K，它一般不能被一个 query 上的常数矩阵完全吸收。旋转部分必须单独处理。局部 tail 的 exact K/V 与远 history 的 latent contributions 必须共享同一个 softmax 归一化（结合 online-softmax 的 max/sum 归并），不能将两个 attention 输出各自归一化后相加。

当前行尚未完成所有层/visit，不能假装已经存在完整 latent。保持 exact current row 并在末层累计完成后 seal，是 DELOS 的重要工程约束。

### 3.2 不是无训练、无误差、无重构成本

论文 closed-form 路线使用64条无标签2K/4K 序列估计投影，属于标定依赖；另一条路线使用0.38–8M token，在主模型冻结时学习 E/D 和温度，不是零成本的“直接开启”。
不同层之间相关不等于可丢弃所有低能量成分。源码代码和论文都强调任务相关敏感度。论文附录 Table C1：普通 SVD 保留99.29%能量，rollout ΔCE+.1832；敏感度加 sink 特征的方案只保留97.49%能量，但 ΔCE 降至+.0895。由此，必须以实际预测和任务质量而非 PCA explained variance 判定 rank。

对 Inkling，物理层共享权重只意味着投影矩阵相同，不意味着不同 visit 激活、K/V 或位置 bias 相同。联合编码应显式拟合每个 visit 的分布，并按同一物理层分组。不能把两个 visit 指向完全相同的物理 slot 然后宣称等价。

### 3.3 论文最值得复用的因果诊断

论文 p7 Fig5 在 Llama3.2-1B 8K 多键检索的反事实：全压缩12.5%，仅末尾短查询恢复 exact 68.8%，全压缩后标定56.2%。总体 ΔCE 归因中 V 占70.4%，但特定 MK2 retrieval 的损失归于 K。这说明失败既可能源于历史表示损失，也可能是后续查询位置漂移，不能概括成“永远只压 V”或“只保存最后一层就足够”。

本地要同时采集 exact teacher Q 和在线生成 Q；前者用于区分存储误差，后者才是实际使用时的滚动效应。固定历史、单改末尾短问题是否 exact，配对比较原始/压缩历史及 query 漂移：这是一个有独立价值的研究方法，即使联合 latent 最终不适合部署也能改善未来各类 KV 研究。

## 4. 外部论文与运行时结果的可迁移性

### 4.1 论文结果

论文涉及 Qwen3.5 4B/9B/27B/35B-A3B 及 Llama 两个模型，不涉及 Inkling 或 Qwen4。

| Qwen3.5-35B-A3B，论文 p5 Table1 | 原始 | DELOS closed-form 10× | 差值 |
|---|---:|---:|---:|
| RULER 8K | 95.07 | 87.91 | −7.16pp |
| LongBench | 70.37 | 67.16 | −3.21pp |
| GSM8K | 89.08 | 86.73 | −2.35pp |
| HumanEval | 87.80 | 85.37 | −2.43pp |

Llama3.1-8B 4M-token 标定后，RULER 92.52 vs native92.16，但 HumanEval56.10 vs66.46，检索恢复不代表编程无损。p6 Table3 Qwen3.5-27B 1×128K 原始60GB/18.9 tok/s，32×FP8 DELOS 52.3GB/16.5 tok/s；价值主要在原始不能容纳的并发规模，而非每个 token 更快。带宽、容量、模型质量三个指标必须分开。

### 4.2 SoloKV 官方 Qwen4 工程报告

固定提交报告为 RTX PRO 6000 96GB Blackwell、Qwen4 FP8 权重、vLLM 0.36；不是 RTX4090 混合 GGUF。

| 原始 KV / FP8 shared / INT4 shared | Native | shared FP8 | shared INT4 |
|---|---:|---:|---:|
| Plain B1 output tok/s |159.7|122.5|120.6|
| Plain B16 |952.3|839.2|828.9|
| Plain B32 |1427.1|1474.8|1474.2|
| Plain B64 |2099.7|1954|1937.4|
| MTP2 B1 |276.9|223.6|212.8|
| MTP2 B4 |762.1|617.1|568.9|
| MTP2 B8 |1175.2|1027.5|1005.6|
| 256K 冷 prefill tok/s |25634|23368|23232|
| 256K TTFT 秒 |9.49|10.41|10.47|

Native 同样本 teacher-forced 1024-token prefix +1024个单步环境下，报告 BF16/FP8/INT4/extreme shared KL 分别 .0247/.0273/.0292/.0369；top1 93.55/93.16/92.97/91.89%。这说明 shared BF16 本身就有模型偏移，低位码的增量不是全部损失。PPL 3.0573/3.0202/3.0548/3.0845 对原始3.0807也不能证明任务更好。25项 NIAH 为五个长度与五个深度的六位数检索，不等于工具调用或 200K 模型质量。

作者24GiB AWQ hard-cap 显存推算 native40,256 token，INT4 166,531，extreme398,022；32GiB native418,565、INT4约3.8M、extreme约5.7M。该表不是24GB 4090 实测。本地实际342,064 token 双会话已经超过其24GiB INT4 数值，且权重、runtime、固定开销完全不同。

结论：可借鉴的直接证据是跨层表示与容量弹性，而不是其 B1、MTP 或短请求速度能胜过现有引擎。

## 5. 源码级审计与引擎映射

| 组件 | 上游实现证据 | 本地落点及必要改造 |
|---|---|---|
| 编解码矩阵 | [codec.py 504–755](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/codec.py#L504-L755)，两遍流式敏感度、第一 token sink、PCA、64 对齐 rank | 先在真实 visit 轨迹 CPU/offline 拟合；区分 K/V、层/visit 与 token 位置，保持 float oracle |
| 编码 | [codec.py 184–210](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/codec.py#L184-L210) | 单 token per-visit contribution 累加，不能丢失某轮或重复累加 |
| 可选标定 | [calibrate.py 320–455](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/calibrate.py#L320-L455)，codec-only，KL top64+tail、attention、Frobenius anchor | 冻结主权重；训练集与 held-out 编程/工具题独立；无独立验证时不能晋级 |
| 封存 | [engine.py 400–540](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/engine.py#L400-L540)，stage/最后层 seal | 每 token、visit mask、generation、session；事务提交晚于完成所有 visit |
| QSA | [vllm_plugin.py 2050–2096](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L2050-L2096)，独立索引/keys/topk+tail | Qwen4 原来的 QSA indexer、因果 topk、tail 及 GDN 不动；不能压缩索引再把收益归功于 DELOS |
| stage/commit | [2171–2207](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L2171-L2207)、[2666–2699](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L2666-L2699) | 对齐 speculative kept 而非 accept count；reject/EOS 不污染历史 latent |
| prefill 路径 | [2414–2456](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L2414-L2456)，宽≥32 重构历史、16K tiles | 不可照搬大 scratch 到24GiB；待验证历史重构流 vs 码域 attention 的代价 |
| scratch | [1270–1317](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L1270-L1317)，max(decode,prefill) pool | 按峰值而非平均值核算 scratch，禁止在压力状态瞬时扩容 OOM |
| abs pos 与 exact 当前行 | [742–755](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L742-L755)、[894–912](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L894-L912)、[1151–1181](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L1151-L1181) | 绝对位置、同策略 fixed W，独立记录 exact 和 latent 候选集合 |
| codec identity | [1723–1763](https://github.com/Alexios-M/SoloKV/blob/474095d8a72e53c86f44357ddf6e866a5746fc60/src/solokv/vllm_plugin.py#L1723-L1763) | 上游形状键不足以区分模型权重与 overlay；本地用完整 fingerprint |

Inkling 关键文件：[模型说明](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/01_model.md#L6-L12)、[visits.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling/visits.rs#L10-L48)。全局物理层5/11/17/23，无 RoPE，使用 relative pos bias/sink，每 visit 唯一 KV 与四类 conv 流。先分别测试物理11、17，不跨物理层与 conv 状态合并，保持所有 R3 visit。

Qwen4 关键文件：[显存布局 state.rs 175–247](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/state.rs#L175-L247)、[need 计算](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/state.rs#L285)、[GDN/PLE restore](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session.rs#L1481-L1513)、[投机轮 commit(kept)](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/api/src/qwen4engine/rounds.rs#L193-L224)、[prefix salt](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/prefix.rs#L101-L122)。上述路径为固定提交定位，实际开工按最新 checkout 核对符号与行号。

## 6. 最重要的正确性难点：固定窗口与跨循环因果性

### 6.1 为什么不能直接移植上游 chunk policy

上游先用 exact 当前 chunk，然后使用此前已封存的历史 latent。于是 token t 对 t−1 的读取可能因 prefill chunk 是否断开而改变：同 chunk 为 exact，跨 chunk 为 latent。这不是违反 causal mask，但不满足生产所需的**同策略分段不变性**。现有上游短块 CPU 测试偏重 top1 阈值，并不足以证明 width1/8/32、prefix cache、draft verify 共同保持同一模型分布。

用固定 W 定义 exact/latent 分界：

    cut(t) = max(0, t - W + 1)
    exact(t) = [cut(t), t]
    latent(t) = [0, cut(t))
    eligible(s,t) = (s <= t) and policy_defined(s,t)

每个 token 的分界只由其绝对位置与固定 W 决定，与请求分段、并发调度、缓存命中无关。必须在同一 chunk 的 exact 路径显式屏蔽 W 以外的旧行，不能仅用 chunk begin。

但还有一个 layer-major prefill 根本约束：对于 chunk 宽度 C>W，早期 token 可能已变为远历史，却尚未执行最后 visit，latent 未封存。此时没有合法读取。候选办法：
1. CPU oracle 使用 token-major 完成所有 visit 再处理下一 token，最容易证明。
2. GPU 第一版使用 microchunk C≤W；同 microchunk 中任意可见旧 token 尚在 exact 窗内，chunk 末 seal；之后按同固定 W mask。
3. 如果未来非要 C>W，必须允许每 visit 单独 spill 中间表示，或改执行顺序并计入显存/带宽/launch，不允许悄悄将 unsealed 行当成完整历史。

W 候选 16/64/256/1024/4096，依据最大真实 verify、prefill microchunk 与 R4 合同选择。4096 不必强制为首个 prototype 的 W，才不会因极大精度尾吞掉容量；若实际原计划需要宽4096，则必须通过 microchunk 或保留兼容尾部并测冷 prefill 代价。

### 6.2 事务状态、前缀和循环执行

建议逻辑状态机（设计草案，不表示已实现）：

    EMPTY -> ACCUMULATING(visit_mask)
          -> SEALED(staged, all_visits_checked)
          -> COMMITTED(kept range)
          -> PARKED/RESTORING -> COMMITTED
          -> INVALIDATED / FREED

每 token 的各层贡献必须恰好一次；任何 unsealed/staged row 不对其他请求开放。token n 的 commit 只能推进已实际 kept 的前缀，拒绝的后缀全部丢弃。EOS、max_tokens 截断可能使 emitted/kept 少于草稿 accepted 数。不要将两个变量等同。读取 exact/state 也应按照同样逻辑切割。保持 R3 的全部卷积、relative bias、sink、KV/visit identity。

Prefix key 至少包含模型及实际 tensor hash（含 Swift overlay、Z10、draft 若相关）、codec E/D hash、rank/group/precision、layout 版本、W、固定 visit plan、absolute position schema、session salt；不跨不同 KV policy 共享前缀。切换 policy 发生在新会话或清缓存后重新 prefill，禁止将已有压缩历史“升级为原始 FP8”并继续，原始信息一般不可恢复。

## 7. 显存与性能预算：只计算真正能释放的字节

### 7.1 Qwen4 本地容量模型

已知原始10层 QSA FP8 K/V raw = 10,240 B/token；native BF16 raw=20,480 B/token。上游共享行有不同精度/rank 档位，实际对齐后的行字节分别4096、2256、1200、592。单纯按本地当前 FP8 raw 比例计算：

| 对齐共享行 B/token | 对本地 raw 压缩倍率 | 342064 token 理论节省 MiB |
|---:|---:|---:|
|4096|2.500×|2004.3|
|2256|4.539×|2604.5|
|1200|8.533×|2949.0|
|592|17.297×|3147.3|

计算方式：(10240 − b_shared) × 342064 / 1048576。只针对主 K/V payload，不能作为总显存或实际 CUDA 结果。QSA index、各 head FP8 scales、GDN、PLE、draft、parking、页对齐、codec matrices 与 scratch 均需另算；共享 rank 与压缩造成的质量差距不同。上游约65MB 投影档位和 prefill scratch 需要独立核实，严禁将 96GB 系统的余量假设在 4090 成立。

QXP F3 最低531MiB 对448MiB floor 仅余83MiB；新矩阵或 staging/scratch 常驻即可消耗这一安全边际。不能先装下大 codec 再看能释放多少。使用不改变现有 allocator 的账外 CPU route，取得准确的净显存正收益以后才申请 GPU 试窗。

### 7.2 Inkling R4 同物理层分组模型

设全局层 visit 流集合大小 m，原始每 visit 每 token 的 K/V 与 scales 实占 b_i，联合 latent 行字节 b_z，冻结 tail W，长度 L，剩余固定缓存 B_fixed。

    baseline = L * sum_i b_i + B_fixed
    candidate = min(L,W)*sum_i b_i
              + max(0,L-W)*b_z + B_fixed
              + B_codec + B_stage + B_scratch + B_align
    net_save = baseline - candidate

若只做物理层11、17，其他物理层及所有 conv/state 都在 B_fixed 中保留。R4-B 的 donor 和 latent 必须按实际相同 b_z（含 scale、alignment、metadata）或总显存等预算比较；不能用一个极小的 int4 donor 对比 BF16 大 rank，然后把精度改善全归于联合编码。每种 rank 先使用实际轨迹推导 payload，再从 rank/grid 的离散集合选同字节点。双会话按各自独立 L、W 合计，共享 codec 矩阵仅计一次，staging 和 scratch 按实际并发峰值计。

### 7.3 吞吐预期与收益上限

若历史 KV 读取占 critical path 比例 f，payload 减少比为 r，新增投影/编码/合并占基线时间 e，则理想上界 speedup = 1/(1−f+f/r+e)。这是 Amdahl 近似，不包含 cache locality 改变。假设 f=10%、r=4、e=5%，上界仅1.026×；f=20%、r=4、e=5%，约1.111×。所以不把小显存 footprint 直接换算为 decode 倍数。

每个新算子必须分别测 Q 预投影、latent gather/read、K score、softmax merge、V decode、encode+seal，以及 tail 写出。报告 8K、32K、128K、200K，verify 宽1/4/8/16以及合法的实际 chunk width；设备事件与无 profiler 端到端不同文件，不把 profiler case 当部署速度。

预期技术价值：长上下文多 session 的容量、停放/恢复成本；不是确保提升短 context B1。若当前容量已足够，只有 ≥3% 真实端到端或更好 seconds/success、或显著更少交换且质量非劣，才值得后续工程投入。

## 8. 分阶段可执行实验包

下列 DL 编号仅为本文工作包，不写入或改写原有 ledger。所有路径和 flag 名是建议，需在隔离分支核实现有命名后落地。

### DL00：基线冻结和原始轨迹采集（P0，先 CPU，估计半天至1天）

- 冻结引擎、ledger、每个模型和量化文件 SHA256、实际 R3 visit plan、tokenizer/chat template、draft、sampling policy、prompt hashes。
- 盘点 R4 A/B/C、A4 varloop 与 R17 是否实际存在完整 KV/Q 轨迹；已有 logits 无法反推 K/V。缺失即 BLOCKED，等待原 R4 合同采集，不能凭相似模型生成虚拟轨迹。
- 从真实基线记录物理11、17各 visit 的 pre/post K/V、Q、位置、mask 与 relative bias/sink，保存 teacher forced 和 free rollout 两种。先采极小固定样本验证格式，然后采分层任务数据。
- 采用 tile/chunk streaming：主机 RAM 不够时逐 prompt/层计算协方差和误差统计，不同时常驻全部历史张量；每块写 manifest + hash；不依赖新 Colab GPU。
- 产物：baseline.json、trace_manifest.jsonl、kv_footprint.csv、prior_experiments.md、heldout_ids.sha256。提案目录 research/delos_r4/，不覆盖原收据。
- Gate DL00：完整 tuple identity、训练集/验证集/测试集隔离、关键状态与模型数值可重放；缺原始 trace 不能推进 DL01。

### DL01：等字节 codec 与反事实归因（P0，CPU/offline，估计1–2天）

首轮每个物理层分别进行单物理层 visit 联合 PCA。设 G 是同一物理层的所有有效重复 visit，独立拟合；对 rank 采用64对齐，并报告非对齐 padding。先 FP32 oracle/BF16 latent，不引入新低位格式。

| 组 | 历史 K | 历史 V | 近尾 / query | 目的 |
|---|---|---|---|---|
| A0 | 原始独立 | 原始独立 | exact | teacher/control |
| A1 | 原 R4-B donor | 原 R4-B donor | exact fixed W | donor 对照 |
| A2 | 联合低秩 K | 原始 V | exact fixed W | K-only 误差 |
| A3 | 原始 K | 联合低秩 V | exact fixed W | V-only 误差 |
| A4c | 联合低秩 K/V | 联合低秩 K/V | exact fixed W | 联合 codec，同预算 |
| A5c | 同 A4c | 同 A4c | 固定 exact teacher Q | 仅 cache 表示误差 |
| A6c | 同 A4c | 同 A4c | 在线 evolving Q | 真实传播误差 |
| A7c | 同 A4c | 同 A4c | 提问短尾恢复 exact | 末尾查询漂移反事实 |

A4c、A5c 标签只为本实验，区别于原 ledger A4。敏感度 weighting 至少比较 unweighted PCA、上游的 query RMS/逆 V RMS、带 sink 特征的加权 PCA。控制 same W、same rank/实际行 bytes、same input token、same visits；降低精度的 codec 放到第二轮，不同时改变 rank 和 bits。按 K/V、物理层、visit、位置区间报告重构误差、attention score/topk一致性、KL/ΔCE/答案正确率；对失败样本记录首次分歧点、top2 margin、被破坏的长距离证据。不要仅用总体平均 KL 遮住长尾。

拟合时保存每个组输入轴定义、中心化参数（若采用）、rank、scale/decoder、singular spectrum；对按 prompt held-out 的分布漂移做测试。比较敏感度和 energy 的相关，只在 held-out rollout KL、真实题质量不劣时胜出。至少对 rank/token bytes 面做 Pareto：低于 donor 同字节的误差，或在相同误差下减少字节。

Gate DL01：候选相对原始 R3 通过原 R4 合同既有质量门，且优于等字节 donor；只有 K-only/V-only 某一项胜出亦可保留为下一步候选。这不是对已关闭 Qwen4 低 V 的复验。若 exact query 恢复仍无法修复质量，优先提高 rank、保留独立高敏感 visit；若无容量优势，停止。

### DL02：Causal oracle、事务与分段不变性（P0，CPU，估计1–2天）

编写纯参考实现，以 float softmax 和独立 K/V 为基线，并提供固定策略 latent 解码；用极小随机张量与人工可构造 token 路径验证。

建议测试集 DL02-01~DL02-16：
- 单 token、第一 token sink、W−1/W/W+1、边界最后一个完整 sealed row；
- 同一序列 prefill [1,8,31,32,33] widths，含非整除尾部；
- width1 与 width8 speculative 保留相同序列后的 K/V 与 next-step logits；
- mixed C≤W、显式拒绝 C>W 读取 unsealed；
- W 边界 exact 与 latent 不重复、不遗漏，和完整 softmax oracle 比较；
- 绝对位置与 topk causal mask、tie 顺序，重复位置与不同 segment；
- 丢失一个 visit、重复一个 visit、错误 generation、错误 session、提前 seal：必须显式失败；
- reject 0/部分/全部、EOS、max_tokens truncate、abort；
- parked/resumed 与 uninterrupted，cold vs prefix hit 同策略；
- prefix hash 改动 rank/W/权重/visit 任一项后必须 miss；
- 真实 main + 两 scout 的 interleave，不跨会话共享临时 accumulator；
- 循环不同 visit 的 sink/relative bias 与 conv/state 一致；
- FP32 scalar 与候选融合 kernel 在规定容差内；
- 故意注入不兼容的 codec weights，检查明确拒绝；
- 同一逻辑请求在不同 verify width、不同调度下分布一致；
- stochastic target 使用正确 accept/reject 与 residual，不要求不同采样算法同 seed 逐字相同，改用目标分布等价检验。

Gate DL02：同一策略、相同确定性配置下所有参考等价用例通过；任何 bit-exact fastpath 必须按该路径原有精确性合同验收。潜在压缩近似模型本身与 native 不逐位相同，不以降低 tolerance 掩盖错误。GPU 的数值门使用前先按原始基线的 float roundoff 冻结，不事后修改。

### DL03：Inkling R4 的联合跨 visit 原型（P1，估计2–4个隔离实验日）

1. 在原 R4 A/B/C 合同位置建立可选 codec 策略，整合原有 R4-B，旧 R3 参考路径不动。
2. 一次只替换物理层11或17的远历史 K/V；同一物理层共享 latent row，各 visit 使用自身 decoder / query projection。
3. 先以较高 rank、BF16 latent 的重构参考路径运行，原生 R3 全部 visit、conv、relative pos bias 和 sink 保持。
4. 比较 layer11-only、17-only、11+17，固定 W 与 exact tail；rank 格点由 DL01 确定。不要将不同精度的完整模型混作同一个消融臂。
5. 先运行 A4 短上下文基线，再进入8K/32K/128K/200K或原模型支持的合同长度。若 A4 不符合预登记阈值，不继续长上下文。
6. 与 donor 在等字节/等误差两个轴比较，记录每个物理层的 coding utility。仅当联合表示比 donor 有独立收益，才引入吸收投影 CUDA。
7. 如果 gap 可被小 codec 校准修复，转 DL06；如果要改变 trunk、减少循环或重训大模型，停止本方案。

建议 flag：默认 native；R4_KV_POLICY=donor|latent_reference|latent_fused，R4_KV_GROUP=physical11|physical17|both，R4_KV_CODEC=明确文件 hash，R4_KV_TAIL=W。实际命名必须先查现有 R4 实现与环境变量，避免冲突。

Gate DL03：先完成现有 R4 验收门，保持原始 R3 的真实编程能力，不因 latent 多输出 reasoning tokens 降低成功效率。按等字节 donor/latent 对照证明净容量或质量优势；在实际 4090 峰值记录中包含 codec 与 scratch。

### DL04：SM89 码域计算与可恢复显存池（P1，估计3–6个隔离实验日）

当前 SoloKV 为 Python/Triton + vLLM plugin，不是可加载现有 GGUF 的 Rust/CUDA 后端。移植以数学/测试合同为主，不重写引擎、不依赖 Blackwell 专属指令。CUDA 先构建小型独立 kernel harness：

- reference reconstruct 只用于正确性，与 stream tile 的 fused dequant latent dot 对照；
- 利用 Inkling 无 RoPE 特性预投影 Q，保留每 visit 相对位置 bias、sink、exact tail，可尝试归并 softmax 状态，不保存每层完整历史重构；
- V decode 在 weighted latent sum 后执行一次；若旋转/center/scale 不满足线性等式，必须保持明确的额外项/位置路径；
- 编码 projection 与每 visit 累积的 stage buffer 分开测；对齐 latent row，先 BF16 或 FP8，低位仅在质量门后；
- CUDA graph 捕获固定指针和 layout version；不在 capture 中临时分配；单、双会话运行时验证 stream/event 顺序及每行 generation。
- allocator：设计独立 latency/ownership schema 后接入既有 page/parking/host prefix 池，逐行映射 byte offsets、VMM allocation、resident accounting、restore 校验。先实测未融合 scratch 后才规划常驻池。
- CPU scalar / GPU fused / reference reconstruct 三端比对。修正 near-tail 混合 softmax、pos、round commit 优先于性能。
- 评估 SM89 支持的 FP8 转换及低精度 load/dequant，避免声称支持原生 FP4 Tensor Core。Triton 的 CC≥8.9 支持并不等于 4090 的 kernel 实测可达同样速度。

性能消融：同 trace、同 model、同 precision/rank/W、同 seed policy，A=独立 baseline，B=donor原合同，C=latent重构，D=latent吸收 score+V late decode，E=D+低位数值（仅若独立通过）。逐项记录 CUDA event 时间、实测有效读带宽、read/write bytes、SM 占用、scratch high-water、TTFT、输出 tok/s、P95 stall。核验 speculative plain/verify width 及 prefix 命中率；真实 agent 秒/成功题作为最终指标。

Gate DL04：净容量或服务稳定性明确增益；普通 B1 不出现不可接受的回退（建议预登记≤3%，并同步检查不同上下文）；如果以速度为目标则真实工作负载至少3%端到端收益，重复 ABBA 排除温度/时钟影响；容量目标不得以质量下降换取。具体停止阈值与原 R4 合同不一致时采用更严格者。

### DL05：Qwen4 跨物理层的离线分组（P2，按真实容量触发）

10个 QSA 层初始按 10→5→2→1 组比较；全层共享作为激进压力臂，而不是默认选项。先冻结当前精确模型权重/overlay/Z10 版本，重新采真实 Q/K/V。保持 30 GDN、PLE、QSA indexer、原 sparse top-k、spec draft KV、position、session 和采样算法不变。

先以 per-group high precision latent 的本身损失排查上游 BF16 shared KL，随后才考虑格式。按 QX 定义的配对统计、短/长独立 CI，既有额外 KL 上置信门≤.0016；不能用外部 teacher-forcing KL 替代。若高精度联合编码都超门，减少跨物理层分组或结束，不重跑已关的 V-only 量化线。

触发条件：MQ + MX/QXP 现有计划结束后，实际出现主 session+两子代理、两个长上下文或所选更高专家精度不能在新容量合同内稳定运行。当前 F3 已满足阶段性容量，因此本工作包不抢占 GPU。

### DL06：codec-only 校准与质量回归（P2，有条件）

仅在 DL01/DL03 显示小且可定位的质量 gap、容量收益足够，且闭式拟合不能解决时执行。上游 loss 组成参考：

    L = lambda_kl * KL(teacher || student)
      + lambda_attn * attention_alignment
      + lambda_anchor * projection_regularization

冻结所有 backbone、router、专家、原始 QKV、conv 和原生循环；仅更新 codec 投影及必要温度。先小规模 fixed trace / 64 序列校准，进行 held-out 独立检查后再决定扩大 token budget；不直接复用论文 8M token 作为 4090 任务预算。训练与验证语料不允许共享 prompt/题目族，采样策略与源模型锁定。先建立无训练版本、等字节以及原 R4-B 对照，禁止训练后修改测试问题以过门。
交付：codec artifact、训练 recipe/seed、训练与测试清单、独立 validator 报告、模型 hash。低位 latent 若要继续，作为 codec 精度的单独因素与全精度训练结果配对，不能混入多项改造。

## 9. 统一验收矩阵与停止条件

原台账已有阈值优先。以下列出本计划新增的实验收据，不宣称已经通过。真实任务采用当前项目冻结的脚本和门槛，禁止因新论文调整问题、采样或通过标准。

| ID | 维度 | 必测内容 | 晋级条件 |
|---|---|---|---|
| G01 | 来源完整 | 固定上游 PDF hash/commit、本地 commit、模型 hash | 全部可追溯 |
| G02 | 原 R4 状态 | A/B/C、A4 varloop 及 R17 合同 | 区分 NOT_RUN 或实测 |
| G03 | 数据证据 | 原始 K/V/Q 和完整 visit 信息 | 缺失 BLOCKED |
| G04 | 同字节公平 | scales / align / codebook / tail / scratch | 比较同 budget |
| G05 | 归因 | K-only/V-only/联合、teacher Q/rollout | 可解释首个分歧 |
| G06 | 精度尾 | W−1/W/W+1 与 C>W | 无 unsealed read |
| G07 | 分段 | 1/8/31/32/33 + 原合同 verify | 同策略结果一致 |
| G08 | 任务质量 | A4→R4原合同、短/长、真实题 | 原有门全部过 |
| G09 | 长程检索 | 单/多 key、不同 depth、短查询反事实 | 不被平均值掩盖 |
| G10 | Coding | 真实编程、隐藏测试、tool schema | 现有成功率合同不降级 |
| G11 | Agent | 主+两子交错、复用 prefix、异常 | 无新隔离或状态错误 |
| G12 | Spec | accept/reject/kept/EOS、下一轮 logits | 全部边界通过 |
| G13 | Sampling | target distribution 与同策略 | 不误用不同算法同 seed |
| G14 | Cache identity | 任一 model/codec/policy 参数改变 | 必须 miss 或拒绝 |
| G15 | 业务效率 | 每成功任务耗时、token 数、实际调用 | 不能只报 tok/s |
| G16 | P95 体验 | TTFT、输出断续、恢复 latency | 对照预登记门 |
| G17 | 净显存 | 实际峰值 MiB、state/index/draft/codec/scratch | 保证安全边际 |
| G18 | 运行稳态 | 两路342K及实际目标会话，2h soak | 若 Qwen4 则遵守 QXP 新合同 |
| G19 | 性能归因 | encode/decode/score/V late decode 消融 | ≥3%真速度门或容量收益 |
| G20 | 回滚 | 现有 native baseline、失败后恢复 | 恢复复测 PASS |
| G21 | 数值覆盖 | SM89 kernel ABI、GGUF identity、错误输入 | 无静默错误 |
| G22 | 校准隔离 | 训练/验证/测试 prompt hash | 无泄漏 |
| G23 | 资源限制 | 24GiB VRAM、62.5GiB RAM、PCIe 带宽 | 无生产抢占 |
| G24 | 授权 | 只读研究→隔离运行→上线 | 生产改变另行批准 |

Qwen4 真任务额外必须按当前 MQ/MX 口径报告 success、tool correctness、model seconds/success、P95，原 MQ 中 M 与 A 不是相同模型及预算时不得混合。后续实验需五轮275独立 attempts 等现有合同如实执行，绝不以同一轮重复计数。新方案与老低 V 门均应独立记录。Inkling 要保留真实 R3 成功题，不把 R2 失败用少量 easy 数据掩盖。

**必须停止/暂停：**
- 没有本地真实 K/V/Q 轨迹或 A4 参考未过。
- 联合编码在同预算并没有超过 donor，或需要修改原生循环语义方能提升。
- 获益只来自更大的 rank/更短 context/关闭 thinking/草稿变化/更有利样本。
- 每 token 分段依赖、跨 session 状态污染、rejected token 残留。
- Qwen4 当前容量无实际压力，或新 codec/scratch 吃掉安全余量。
- 真任务质量不满足原始合同。若损失无法归因到可修复 codec，不启动训练。

## 10. 实验记录、实现隔离及回滚

每次 run 产出独立 receipt，字段建议：

    run_id / parent_work_package / utc_time
    git_commit_engine / git_commit_ledger / upstream_commit
    GPU UUID / driver / clock / power / build_hash / SM
    tensor_manifest_hash / tokenizer_hash / model_overlay_hash
    visit_plan / group / codec_hash / codec_format / rank / W
    chunk_width / verify_width / precision / sampling_policy
    prompt_hash / context_length / session_id_hash / expected_result
    native_bytes / compressed_bytes / scales / metadata / codec_bytes
    scratch_peak / total_vram_peak / idle_vram / cpu_rss / swap_events
    exact_logits_check / KL / delta_CE / top1 / first_divergence
    wall_seconds / model_seconds / first_token / reuse / stall_p95
    true_task_success / tool_valid / accepted / kept / emitted
    status / stop_reason / raw_receipt_hash

该 schema 是建议；真实数据签收需包含可从日志复核的记录，安装/编译/实测/上线分别标记。沿用原 ledger 的 check_package/manifest 和结果路径，新增文件通过独立 PR 或用户指定的流程更新；不重写旧实验。隔离 build 与服务，不修改系统 driver 或正在使用的客户端。GPU 窗口必须在当前工作允许时安排。

回滚不是直接把压缩 latent 解码回 FP8 后继续对话。新 latent policy 的信息损失不可逆，禁用 flag 或旧 binary 之后应：
1. 停止接入 latent 新请求，等待当前请求完成或正常取消；
2. 使 prefix/parking/graph layout identity 失效，释放新池；
3. 恢复原模型、原 build、原 policy，重新 prefill token 历史或从兼容的原始快照恢复；
4. 复跑单会话 short、128K、spec truth、真实工具调用、并发恢复 smoke test；核对原 baseline 和 driver fingerprint；
5. 标记回滚生效且所有日志完好；必要时保留压缩实验结果仅用于离线诊断。

## 11. 与已有 LastKV / InvariKV / Dory / FastLoop 的协作关系

| 已有方向 | 应继承的实验边界 | DELOS 增量 |
|---|---|---|
| 原 R4-B | 同物理11/17、保留 exact tail 与独立 conv/state、A4先 | 将单 donor 变为等字节多 visit 联合表示 |
| LastKV | last-visit donor 与 reader，远历史容量线 | 多 visit 共同贡献，显式 rank/group 与 K/V attribution；可作为不同 reader 的对照 |
| InvariKV | 同压缩 policy、固定 capacity/确定性 sampling 的正确性 | fixed W、所有 visit seal、分段一致性；不能声称与 native 等价 |
| Dory2.0 | 衡量真实任务成本、完整有效循环深度 | 仅缓存结构试验，不改变 R3 reasoning compute |
| FastLoop | 保持 mixed-depth speculative commit 和错误回滚 | 如果将来配合，必须先证明所有必要 visit 完整后 latent 才可 seal |
| 当前低位 V 探索 | QX3 已关闭 | 只在 genuinely different joint latent 与真实容量需求下再次考虑 |

共享优化与低位编码是正交因素。先高精度 latent 证明近似结构有益，再决定是否低位存储。已被否决的 R17/C32/QX V-only 不因一篇新论文自动重开。

## 12. 最终交付清单与实施顺序

### 12.1 给后续执行 agent 的任务指令

- [ ] DL00：冻结基线、校验 R4 状态、原始轨迹与实际字节账；不要先写 CUDA。
- [ ] DL01：实现 CPU 低秩 codec reference 并产生 equal-byte donor/联合对照与4类反事实。
- [ ] DL02：完成 token transaction / fixed-W oracle 及16项边界；用错误例证明测试真能失败。
- [ ] DL03：将最优联合候选放在原 R4 的隔离实验分支，分别测11、17、both；A4先，原合同优先。
- [ ] DL04：只将有用的 reference 移入 SM89 kernel，测 overhead 与峰值显存，跑完整真实任务及并发回归。
- [ ] DL05：待 Qwen4 现有计划结案且实际有容量压力，再启动离线 cross-physical-layer grouping。
- [ ] DL06：只为基本能过门、且收益可观的 codec 批准小规模校准；质量未过停止。
- [ ] 每个阶段提交明确 PASS/NO_GO/BLOCKED/NOT_RUN，禁止把预测当成结果。
- [ ] 最终报告同时给原始 receipts、脚本、hash、baseline/candidate diff、回滚办法和下一阶段建议。

预估 DL00–02 不依赖新 CUDA kernel，主要消耗 CPU/offline 分析；后续 GPU 原型视 R4 可用窗口而定。本文不规定实际执行日期，也不改变用户已有计划。

### 12.2 我最看好的研究结果

如果同一物理层多个 visit 的联合潜在表示，在跟 LastKV/donor 相同的实际远历史字节下，显著降低 long-context rollout 误差，同时保留完整 R3 编程能力、fixed-W 分段语义和 speculative 恢复，那么它是真正可以独立记录的创新：**循环权重共享不等于缓存相同，但不同循环的 K/V 可以在可验证的共享子空间中编码，且保留每 visit 的读取器。**

如果结果不成立，最有价值的保留物仍是 query drift 与历史信息丢失的反事实实验、严格的固定窗口 oracle，以及跨 visit/session 的事务正确性测试。这些同样能支持后续循环缓存研究，却不要求在 Qwen4 当前服务中引入新架构。

**决策：** 准备 DL00–02，排在原 R4 证据与现有 Qwen4 队列之后。以实际字节、真实任务质量与容量压力决定是否进入 GPU 阶段。无条件修改生产为 NO；本报告不构成部署批准。

