# LEND × Inkling：单一检索头组共享目标 KV 的长上下文投机解码探索方案

> 2026-12-31｜独立研究储备｜面向 RTX 4090 SM89 / Inkling-2-Mini 与 Qwen4-35B-A3B
>
> 本文综合两位 Astra 6.2 Max 子代理的论文、仓库和本地台账审计。它是供后续研发 Agent 执行的独立实验设计，不是已实现的改造；不改变生产配置、模型、服务和现有台账。优先接续此前 DFly2.1 方案的 Inkling ID02，不重复立项。现有 QX3 和随后 Thinkingless 任务优先，待其完成再考虑 GPU 实验。

## 1. 结论和研究价值

LEND（Learn Near, Borrow Far）的创新是：**草稿器自己学会读很短的最近上下文，对较远的内容则借用目标模型已有的一个高检索能力注意力头组，用该组冻结的 Q 投影，从目标既有 K/V 读出信息，再由每个草稿层自己的可训练门控融合。** 

真正对我们有意义的是提升长上下文真实 Agent 轨迹的草稿接受率，不是复刻作者的显存数字。因为现有 DFlash2 已使用有界短窗，目标模型仍需维护权威 KV、循环 visit 状态、conv/coda 等状态。论文的 20 GiB→2.5 MiB 是作者原来全长草稿缓存的比较，并非本机可节约的显存。

| 优先级 | 方向 | 决策 |
|---|---|---|
| P0 | LE00/01：复用历史轨迹，确认有低接受率的远程检索场景，定位稳定 reader | CPU/已归档证据先行；验证局部问题是否真实存在 |
| P1 | LE02：仅一个目标头组的冻结读取 + 轻量融合，以等预算对照证明信号 | 在此前 DFly2.1 ID02 内扩展；优先短 F16 参考，再验证 KV8 |
| P1 | LE03：真实长上下文、循环 visit、ring 和 speculative transaction 正确性 | 使用独立实验端口；先通过现有正确性合同 |
| P2 | LE04：同一已接受历史的块选择与 SM89 小型 CUDA 读取器 | 只有 dense reader 有收益且读取成本真成为瓶颈才实施 |
| P2 | LE05：专属草稿训练和真实 Agent 验收 | 依赖先前信号、授权训练预算及证据，优先第三方公开资产 |
| P3 | LE06：Qwen4 MTP/Spine2 条件适配、长期监测 | 不新开 Qwen4 加速主线；等待源码/权重与适配证据 |

**关键判断**：原始单文本 T53 在 204,800 token 下 DFlash2 每轮已产出 7.08/8 token。如果轮耗时不变，单靠提高接受数量的最大收益是 8/7.08−1≈13.0%，远没有论文 3 倍有吸引力。而真实低接受率的长代码修改、引用远端文件名、多跳工具交互可能还有更大空间，必须用同一目标、同一工作负载回放寻找。不能把单文本高接受率作为所有真实任务的上限，也不能把低接受率都归因于距离。

## 2. 固定证据和边界

| 项目 | 审计基线 |
|---|---|
| 论文 | [arXiv:2612.45079v1, 31页](https://arxiv.org/pdf/2612.45079v1) |
| 官方仓库 | [TUDa-HWAI/LEND @ 47655c1d1d79da6afc04d98bf4d73a1b7a002238](https://github.com/TUDa-HWAI/LEND/tree/47655c1d1d79da6afc04d98bf4d73a1b7a002238) |
| 引擎 | [inkling-4090-engine @ 92f063c3bfd64de4d0ec0cfb8399351e79082cea](https://github.com/lkyprogramer/inkling-4090-engine/tree/92f063c3bfd64de4d0ec0cfb8399351e79082cea) |
| 台账 | [CodexGame 4090-report v3.0.552 @ 8fba6c8cf5f1aebd3c4a43eea099606e0edb0388](https://github.com/lkyprogramer/CodexGame/tree/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388) |
| 主机 | RTX 4090 SM89 24GB、约62.5GiB可用 RAM、PCIe3×16 pinned H2D约8.1GB/s，设备带宽曾实测约946 GB/s |
| 既有探索 | [DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/projects/research/DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md) ID00–03，尤其 ID02 |
| 当前约束 | Qwen4 完成既有 QX3 同容量专家质量比较，仍为生产模型；Inkling 四遍 Thinkingless 在 QX3 之后；禁止为本文改变队列/部署 |

目前 LEND 仓库仅有 README、CITATION、4张图片、论文 PDF，无实现、训练脚本、评测脚本、权重、仓库代码许可证或 release。作者说服务器暂时关闭、随后才上传，[原帖说明](https://github.com/TUDa-HWAI/LEND/issues/1#issuecomment-8219277515)。预印本是 CC BY 4.0，不能据此推断尚未发布代码/权重授权。Qwen4-35B-A3B 仅预告 LendMTP/LendSpine2，未给出可下载实现，且不是现有 RadixArk DFlash2 的权重升级。短期源码监测已安排；有实质发布后按固定版本重新审计。任何执行者必须更新三个仓库 SHA、确认许可证和模型来源，再写可运行实验。

## 3. 论文技术细节：正确理解何谓 one reader

### 3.1 识别一个能远程检索的目标头组

作者并未预先指定所有模型都用第19层。用128K RULER 三个 multi-key needle 任务，让目标处理输入与正确输出；统计每个 query head 在预测答案位置时对证据句的 attention mass。每个 KV group 取排名最高的四个 query head 的均值，挑选组排名第一者。Qwen3.5 4B/9B 每任务7题（共21题），MiniCPM5每任务10题（30题），只统计目标本身答对的问题。

结果：Qwen3.5 目标 L19/KV3（0-index），4B/9B 多钥匙128K mass 0.67/0.63；约1M为0.49/0.51。MiniCPM5 L20/KV1 的四个 Q head 为21/23/25/26，128K 约0.89。这仅在选定任务和条件下有效；对复杂开发、长会话、多跳依赖、失败任务或者不同 loop 深度，不能假设同一读者仍优。详见 [Appendix C.1 / 表7](https://arxiv.org/pdf/2612.45079v1#page=13)。

### 3.2 草稿普通 near attention 与冻结 far attention

每个草稿层先处理其自己的最近 W=128 token（含当前草稿块所需位置）。论文 5 个草稿层、块内预测7个草稿位置、目标验证后可能额外发出1个 token，因此理论一轮上限8。所有草稿层共享同一个冻结目标 W_Q(s,g) 与同一个目标缓存 donor (K,V)，但 query 由该层自己的 draft hidden Z_l 投影得到，**不是直接复制目标的 query，也不是所有草稿层计算相同的 attention 输出**。

```text
near_l = attention(Q_draft,l(Z_l), K_draft,l, V_draft,l)
far_l  = attention(Q_target,s,g(Z_l), K_target,s,g, V_target,s,g)
mix_l  = near_l + repeat_heads(far_l) * sigmoid(W_G,l · near_l)
out_l  = W_O,draft,l(mix_l) + residual，然后 FFN
```

远程投影冻结，原目标缓存保持不动；W_G,l 是新可训练门，W_O 仍为草稿自己的输出投影。repeat_heads 在原实验条件 H=16、G=4 时重复4次，其他模型须适配。首草稿层输入 mask embedding，远程 query 接近均匀；作者发现2–5层才明显命中远端证据。原版每层都有 far read；仅在后层插入是后续消融假设，不能当成论文原算法。

```text
目标模型 authoritative KV [所有 logical visits]
              │
              ├── native verifier 写入并提交真实 token
              │
              └── 已提交 donor visit + one KV group
                         ├── 草稿层1 frozen Q → far1
                         ├── 草稿层2 frozen Q → far2
                         ├── ... 各层 Q 由自身 hidden 得出
                         └── 草稿层5 frozen Q → far5

各层独立 near ring 128 + gate(far_l) → draft token block
                 ↓ target verifier
            只提交接受的前缀 + 合法 correction/bonus
```

“one reader” 意味着同一组权重、同一组目标 KV、一次远端选点，不意味着整轮只做一次 attention 或只从 HBM 读取一次。对于5层顺序依赖，远程读最多重复5次，每层 query 都不同；多 head 多 query 的内核真实 traffic 要实测。参考 [正文 §4 Eq.2–4 / 图3](https://arxiv.org/pdf/2612.45079v1#page=5) 与 [Algorithm 1](https://arxiv.org/pdf/2612.45079v1#page=14)。

### 3.3 训练 dense，推理可选 sparse

训练时所有远端位置均可读，长度只到4K；同一组权重推理可 direct 或 selection：

1. 目标执行普通 verifier 时已经计算 donor 组注意力。
2. 收集前一轮最近8个**实际已接受**位置（不包括 rejected proposal）的 query 对64-token block 的 attention mass，跨组 query head、跨这8个位置求和。
3. 固定保留最后两个 block，再选其余分数最高14个 block，最多1024 token（16×64），按确定性规则处理少块、部分块和 tie；相关未来位置不得进入候选。
4. 所有草稿层使用同一集合、原始位置，不重新排列 RoPE position，也不重复对每层做 top-k。在原论文 H100 用改过的 FA3 verifier 融合统计目标 attention，选点并非假定零成本。
5. direct 对照复用同一权重、不做选块。论文在128K的 direct/selection 每输出 token 实测反而接近（1.55/1.56ms）。到1M才由5.27降到4.56ms。因此我们的128–200K先证明 reader 本身有效，再讨论编写专用 SM89 选块内核。

这条路径与 DFly2 的复用目标稀疏索引不同。DFly2 让各层从对应 target layer 的原生稀疏选择读 cache；LEND 只用一组固定读者，选择的是目标 attention mass，目标可不是稀疏模型。Qwen4 的 QSA indexer top-k 是另一种 score，不能说等同 LEND 的 head attention。对于 Inkling 无现成 QSA，若为了选点重新全长度扫描，每轮可能抵消收益。参见 [Appendix D.2/D.3](https://arxiv.org/pdf/2612.45079v1#page=15)、[表15](https://arxiv.org/pdf/2612.45079v1#page=22)。

### 3.4 不是免训练方案

训练保持 DFlash/DSpark 原始训练目标，但注意力与 gate 已变，需要重新训练草稿权重。训练使用 Open-PerfectBlend prompts，各目标 thinking off 生成 response，约135万序列，截断4096，三轮约18亿 token。每序列最多512随机 block，每block七位置；矩阵用 Muon、其他参数用 AdamW；原始 DSpark 自适应 confidence scheduling 禁用、固定七个 proposal 验证以可比。论文长输入 acceptance greedy，短一般任务另测温度1；原目标 thinking off，与本机 xhigh 工具任务不同。

训练资料规模明显超出消费级单4090短期任务范围。本文不要求重训完整18亿 token；先做小样本冻结 reader 诊断与等预算门控实验，只有强信号或可用上游资产才进入训练阶段。原论文训练参数不是本机默认生产配置。[Appendix E.1/E.2/E.3](https://arxiv.org/pdf/2612.45079v1#page=16)。

## 4. 论文实测复核：与强基线比较而非只看 3× 

### 4.1 长输入平均每轮产出（含目标 correction/bonus）

表5，Qwen3.5-4B，20 个长输入测试集/长度单元， greedy、最长约1M。数字表示实际每轮产出的平均 token 数，不应写成接受概率。

| 方案 | 32K | 64K | 128K | ~1M | 全部平均 |
|---|---:|---:|---:|---:|---:|
| DFlash | 2.21 | 1.39 | 1.12 | 1.14 | 1.53 |
| DFlash + LongAlign 64K补训 | 3.99 | 3.70 | 2.69 | 2.46 | 3.35 |
| DFlash 4K read window | 2.71 | 2.70 | 2.49 | 2.40 | 2.61 |
| LendFlash | 4.50 | 4.79 | 4.73 | 3.71 | 4.53 |
| DSpark | 2.71 | 1.75 | 1.31 | 1.38 | 1.87 |
| DSpark + LongAlign 64K补训 | 4.35 | 4.12 | 3.09 | 2.79 | 3.73 |
| DSpark 4K read window | 2.94 | 2.92 | 2.65 | 2.69 | 2.83 |
| **LendSpark** | **4.88** | **5.18** | **5.10** | **4.13** | **4.91** |

- 相对 DSpark 普通全长度平均是2.63×产出/轮；相对更强的64K补训练 DSpark 则1.316×，仍是有意义的增量。
- 单组 vs 双组（1 epoch、表1）：128K 4.74→4.75，额外一组增益很小；五不同组4.30/4.53低于单最强组；无 far read 训练3.19。冻结 reader 比同时训练其投影更稳。不能只看 attention mass 来保证模型成功。
- 在 MiniCPM5-15B-A2.5B（full attention target）LendSpark vs DSpark 长输入平均3.94 vs1.34，短输入二者接近且后者有更快例子。说明长输入优势非只靠 GDN 体系，但模型/硬件差异不可外推。
- 表14中 Qwen3.5-4B 的128K RULER目标自身621/650正确，1M仅147/195正确。1M LendSpark 对全体4.31，正确样本5.02，目标答错样本3.43：接受更多 token 不等于解决了目标模型认知错误。禁止用草稿接受率替换真实工具成功率。

来源：[表1](https://arxiv.org/pdf/2612.45079v1#page=4)、[表5](https://arxiv.org/pdf/2612.45079v1#page=7)、[附录表12–15](https://arxiv.org/pdf/2612.45079v1#page=20)。

### 4.2 速度/容量口径

单H100、SGLang、Qwen3.5-4B、RULER、单请求 greedy 表23；计时分解版本和未插 timer 的 ms/token 是不同观测，不能混作同一个精确等式。

| 方案 | 4K draft ms | 128K draft ms | 1M draft ms | 128K ms/output | 1M ms/output |
|---|---:|---:|---:|---:|---:|
| target only | — | — | — | 5.66 | 15.80 |
| DSpark | 1.63 | 2.44 | 8.66 | 7.58 | 21.37 |
| LendSpark direct | 1.86 | 2.15 | 3.69 | 1.55 | 5.27 |
| LendSpark selection | 1.89 | 1.94 | 1.97 | 1.56 | 4.56 |
| LendFly2 selection | 4.49 | 4.58 | 4.60 | 2.03 | 5.12 |

长输入平均 decode 为无草稿目标的3.1–3.4×；1M特定长输出表24为4.43× decode，但 prefill 约94s，加4096 output 后仅1.42×端到端，加8192输出则1.76×。并发64K 4096固定输出（EOS忽略），1→16请求，decode报告3.73→4.25倍，计入prefill/排队吞吐倍率3.15→2.37；这些是同卡的不同请求数、不是用户主/子Agent异长依赖真实工具任务，也不等于每个会话时延改善。

表23细分 scoring+block pick 比例从4K的0.6%到1M的1.1%，这是特别优化的 Hopper FA3 路径。SM89不能直接移植 FA3/TMA/WGMMA；实际 target QSA/Inkling 全局 attention 改统计时，需同时测额外 bytes、launch、同步、P95 及目标不变性。

内存（BF16）：原 Qwen3.5-4B target 8 full attention层×4 KV heads×256D×K/V×BF16 =32KiB/token；其24个线性attention层为固定状态。原五层草稿20KiB/token，128K是2.5GiB，1Mi token是20GiB；LEND 只自己的128个token=2.5MiB。目标 KV、权重、门控及运行 workspace 都不计入2.5MiB。不存在原地让整个模型在1M只占几MiB。原论文报告：[表23–24](https://arxiv.org/pdf/2612.45079v1#page=28)、[表25–29](https://arxiv.org/pdf/2612.45079v1#page=29)。

## 5. 与现有台账的区别和去重

### 5.1 本地项目状态

- v552 QX2-K 已发现 Unsloth UD-IQ3_S 整文件 KL 比值0.635、GSQ-RCO Q3_K_XL 0.753；QX3 专家单变量比较正在进行，四遍 Thinkingless 推迟到之后。不得为 LEND 变更该次实验。 [CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/CHANGELOG.md#L3-L18)
- M4c 371/371请求成功、478有效工具调用、12/12三会话请求交叠，正式任务仍8/12<10，生产文件未更新。真实任务质量优先于回放 TPS。 [M4c结果](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/q4/results/q4_codex_client3_20261230/README.md)
- Inkling v547 的同会话续接平均首字9.721→0.968s、968/968 token一致、+4MiB，四个 checkpoint 是同一序列的历史位置。不能当成四会话 GPU batch；本研究复用现有 prefix 机制，不重写 cache 管理器。
- IR0/IR1 多行专家内核/布局收益不足，已有结论；LEND 与它们不是同一机制。 C32 R2 训练 controller 研究与草稿目标不同；冻结目标循环深度、不混用 R3 teacher KV 来让 R2 偷得额外计算。

### 5.2 必须排除重复试验

| 机制 | 已有工作 | 本文真正增量 |
|---|---|---|
| DFlash2 私有窗口 KV | 有 bounded ring，已存在短窗、verify/correction | 单组目标 far reader 与 per-layer 的 near/far 门控；其有效性与新结构训练 |
| DFly2.1 ID02 | 已提出 Inkling R3 L23 full/selected global reader，recent+sparse、随机/未来 oracle 负控，避免另扫全长 | 将 donor 从一个全层粗粒度拆成 logical visit × 单 KV group；冻结 target Q；目标 attention 按最近8已接受 query 统计、所有 draft 层同组选点；与原 ID02 的单 query 控制对比 |
| DFly2.1 ID00 | 已有 shisuiki Inkling DFly2 公开对照资格门 | 若合规 checkpoint 可用，先用作强基线；不为 LEND 再从头移植 DFly2 |
| LastKV/R4 | 研究跨循环 KV 权威表示、donor/consumer | LEND 只改变草稿读者，权威目标的全量 K/V 与 visit identity 均保留 |
| C32、LoopSync、自投机 | R2/controller 质量与跨 pass 动力学；selfspec 在固定 target 下运行 | reader 作为 draft-side 独立假设，不把 target 减深度、换 Thinkingless 权重与 reader 同测 |
| Qwen4 QSA | 已用 target sparse index / DFlash2 现有环状布局 | 稳定 head group 是否改善提议；QSA 现成 selector 只是对照，不视作原版 LEND 选择规则 |

特别参考[既有 ID00–03](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/projects/research/DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md#L300-L328)。本文作为其进一步细化的独立储备，无须重跑已经有明确结果的短窗/布局/长上下文原始矩阵。

## 6. 本机真实收益、阻点与可选架构

### 6.1 T53 历史强基线和接受率上界

[T53 原始同次矩阵](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/t53/results/matrix.txt#L60-L64)。204800 token，同文本，历史记录（不代表当前生产模型在所有真实任务的速度）：

| 方案 | tok/s | 每轮产出 | 显存峰值 MiB |
|---|---:|---:|---:|
| 无草稿 | 84.5 | 1 | 22496 |
| DSpark k6 | 138.3 | 5.80 | 24050 |
| DFlash2 k7 | 181.4 | 7.08 | 23566 |

以 DFlash2 181.4、7.08为例，估算历史每轮 7.08/181.4≈39.03ms。固定 k=7 的最理想8产出、时间不变约205.0 tok/s（13.0%）。若目标≥5%（190.47 tok/s），满8时最多允许42.00ms/轮，即约2.97ms额外开销（7.6%）。若实际只到7.5，最多39.38ms/轮，仅约0.35ms额外开销；若仍7.08，必须直接缩短轮时间才可能提高5%。

这也是为什么先从真实轨迹区分远端低接受问题。对于本机已有很高 acceptance 的 workload，加5层远程 attention 不一定划算。不能将论文的全长草稿劣化当本机基线，也不能因为39ms不是纯 kernel 时间便分割出不存在的可优化开销。模型/草稿更新后必须重新测该分布。

### 6.2 草稿真实物理环，而不是论文全长度缓存

[Inkling DFlash2 allocation](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/dflash2.rs#L265-L275) 构造 `rows=min(capacity,max(window+block,tmax))`；tmax 支持一次完整 context write。以台账所列 Inkling 5层×2(K/V)×8 KV heads×128D×FP16、W2048、block8、tmax2048、容量足够为例，每行合计20KiB。

| 方案 | 物理rows | 纯草稿KV |
|---|---:|---:|
| W2048 + B8，tmax2048 | 2056 | 40.15625MiB |
| W128 + B8，仅改变逻辑窗 | 2048 | 40.00000MiB |
| W128 + B8，若证明可重构安全小环 | 136 | 2.65625MiB |

仅改 W 省0.15625MiB；小环重构毛省37.5MiB（未计额外 staging、graph、rollback/donor状态）。如果沿用论文全门 5×(32×128)^2=83,886,080参数、BF16约160MiB，净持久容量反而比原来多约122.5MiB。不能为会话池宣称腾出论文20GiB。低秩或对角门是本地新设计，必须消融；现有环若非瓶颈不改其物理大小。 [原预算](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/projects/research/DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md#L265-L279)。

Qwen4 [draft.rs allocation](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/qwen4/draft.rs#L249-L264) 也取 max(tmax,W+B)，本地 F32 ring、tmax4096的实例40MiB/slot，单降逻辑窗无物理容量收益。RadixArk 公布的 BF16 2K草稿工作集10MiB（5120B/token）并非本地F32 ring，不能混算。缓存的分配身份、scratch 及 draft weights 实测实际峰值。

### 6.3 Inkling 搭桥必须处理的几何/位置语义

目标 [Inkling spec](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/docs/design/spec/06-model-inkling2-mini.md#L23-L35) 为24Q/8KV，每组3Q；现有 DFlash2 草稿为32Q/8KV、D128。原论文的 repeat H/G 不能把3个目标 query head 整重复成32个草稿 head；另有 native attention 无RoPE而采用 learned relative bias/softcap，不能直接套 Qwen3.5 positional fallback。候选变体如下：

| 变体 | 方针 | 可验证风险 |
|---|---|---|
| B1 | 同一个目标 KV group 内取1个冻结 Q head，广播/固定映射到草稿 | 最小读取开销，信息量可能不足 |
| B2 | 同组2个 Q heads 与32头整除固定映射 | 提高表达，保持原 donor不变 |
| B3 | 保留3个 Q heads，通过显式固定32索引映射或低秩输出 bridge | 不是原版 repeat，可能改变分布，必须同预算对照 |
| G1 | channel-wise diagonal gate（远端尺度随近端隐藏变化） | 参数约5×4096，最小改造，不保证 full gate 表达能力 |
| G2 | 低秩 W_G=U·V（r=8/16/32候选，先r8） | 额外2×4096×r×5 参数，r8 BF16约0.625MiB；冻结目标 |
| G3 | full-matrix 门 | 仅作为小型实验参考，不默认部署，160MiB及每轮计算计入 |

注意 gate 也会带来 per-token 矩阵乘、activation、读写和 graph 占用。图片中的“冻结”是 reader，不是所有草稿参数迁移。建议只改变 reader+bridge+门，草稿其余权重冻结作为轻量正/负控制；若训练失败不能说整个 LEND 思路无效。用同参数量近窗控制、同训练数据和步骤比较；全量新草稿训练另需证据和授权。

Qwen4 目标 [官方 config](https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/main/config.json) QSA head_dim256（indexer_dim128）；RadixArk [DFlash2 config](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/main/config.json) draft head_dim128。因此只能定义新目标256 D reader→128 D draft bridge 或重新设计草稿头宽再训练，不能将128维 indexer 当作真实 K/V 代替256维。等待已公告 LendMTP/LendSpine2 型号、授权与实测，不启动本线。 [RadixArk模型卡](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/162f0a55c9d0649a91eaf7d4514df15f6c5c95c8/README.md)。

### 6.4 读取带宽下界与 KV8 探针约束

以 Inkling 单 donor group global E4M3 K,V（2×128B +2×FP32 scale=264B/位置）为条件口径：

| 远程位置数 | 单次/每层至少读取 | 5层理论冷流量 |
|---:|---:|---:|
| 204800 dense | 51.5625MiB | 257.8125MiB |
| 131072 dense | 33MiB | 165MiB |
| 1024 selected | 0.2578MiB | 1.2891MiB |
| 512 selected | 0.1289MiB | 0.6445MiB |

这只是每个唯一 K/V 单元读一次的 payload 下界，不计多 query/head、未合并/随机 transaction、score/top-k、Q projection、softcap/positional bias、临时空间、cache line、内核启动/同步/graph。用本机实测946GB/s估算，204800 dense五层冷 HBM 读下界约0.286ms，不能说实际只需0.286ms；若重复读、L2 cache污染、warp occupancy低实际会更高，而选1024还要付统计代价。测完整轮，在需要真实200K之前先32K验证。

特别注意：当前 [Inkling KV访问入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L1514-L1528) 在 KV8 时明确拒绝按F16读取（`KV8 caches are not readable as f16`）。[现有探针](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/probe.rs#L481-L548) 先仅在短窗F16参考测数学；长 context/KV8 须先实现测试专用的 (logical visit, absolute pos, head, K/V scale) 诊断 fixture 或设备端统计分块，不复制完整历史到 CPU，也不可把所有 KV8 强转 F16 挤爆显存。

## 7. 设计契约：权威目标不动、草稿读取可撤销

建议新实验组件只提供只读 donor 接口，名称是设计中的新接口，并非现有源码已有 API。先通过现有模块布局和 AGENTS.md 审查。未经授权不改生产。

```rust
struct ReaderId { model_hash: [u8;32], loop_depth: u32,
                  visit_id: u32, kv_group: u32 }
struct CommittedView { session_epoch: u64, generation: u64,
                      first_pos: u64, committed_end: u64,
                      reader: ReaderId, codec: KvCodec }
struct PriorAcceptedQuery { pos: u64, session_epoch: u64,
                            generation: u64, reader: ReaderId }
struct SelectionReceipt { generation: u64, committed_end: u64,
                         source_positions: Vec<u64>, selected_blocks: Vec<u32> }
```

1. 目标模型唯一权威 KV 与 conv/coda/recurrent state；草稿不得写入或改变它。不改变 target 的 RoPE/bias/softcap/precision/kernel数学/采样强度。目标验证接受算法仍原样执行。
2. reader_id 以 logical visit 为单位。Inkling 重复物理层的权重可以同源，但不同 loop pass 的 K/V 不同；R3/R2/C32/A4 必须是不同 manifest。不能访问其他 session、陈旧 generation 或未来/未提交位置。
3. 每轮选择源严格来自最近8个已接受 token 的目标 query；如实记录不足8时的定义、部分 block 和 EOS。目标 correction/bonus 必须确认是否已有该 query 的实际 KV/注意力统计，只有已完成提交且有真实记录才进入 ring。没有结果时降级 direct 或 near-only 并记录 reason，不伪造过去 query。
4. 分块使用真实绝对 pos/donor bias；未满64 token block 按真实可见掩码计分，不补读越界。最新两块和最高14块去重、确定性 tie-break（建议 score相同按绝对块编号），按实际mask读取。不得重编号选块造成距离语义变化。
5. 允许在每轮 commit boundary 建立 selection receipt。验证接受a位置只发布对应合法状态；拒绝候选产生的临时统计、near KV不泄漏到下一轮。取消/异常 restore 回到最后有效 checkpoint，并维持原 cache ID。
6. 多会话前缀共享前要验证真实 allocation identity，不能按名称或物理地址判为同一 session。不把主会话80K的 reader 状态用于子会话短窗；ctx compaction 后 invalidate selector 和 reader cache，选择须重算。
7. 未来小环必须先证明 bulk prefill 的 tmax 写入不会覆盖仍需读取的历史或草稿行。允许先用原大环实现功能，再把尺寸缩小作为独立 feature flag。用户既有 v547 prefix 机制不变。
8. 训练目标始终与部署目标相同的 model identity/量化/loop depth；不同 teacher 结果作为独立实验，而非直接移植。Greedy 必须与相同目标无草稿逐 token 一致，采样走既有合法接受和 RNG 合同，不能只检查 greedy。
9. 建议离线 runner flags（暂定）：`LEND_EXP=0|1`、`LEND_MODE=native|near_only|dense_reader|selected_reader`、`LEND_READER=visit:group:headmap`、`LEND_GATE=diag|rank8|rank16`；只实验端口消费，默认关闭，有误立刻退回原草稿。

## 8. 分阶段实施计划（不与既有工程重复）

### LE00：基线与可行性止损（P0，CPU / 已归档数据）

- [ ] 固定当前 engine、ledger、上游 commit，核对 README、license、checkpoint/训练资产；记录最近任务门控、配置、权重标识与 hash、实际 GPU 负载状态。只读，无新权重下载或代码执行。
- [ ] 读取 ID00–03 现有进展、T53矩阵、DFlash2/DSpark/selfspec、Inkling C32/R3、prefix 回执、QX3 状态；建立 coverage.tsv（机制、prior id、是否已执行、数据/门槛、为何有增量）。若等价实验已通过/关闭，引用不重跑。
- [ ] 从已有合法轨迹提取 accepted_len、emitted_len、round_us、context_bucket、模型/草稿/verify_width、tool 任务类型、成功/失败。必须实际 emitted，不用 draft 数或 HTTP 200 代替。
- [ ] 按8K/32K/64K/128K/200K和不同工具任务分桶，统计是否与远端依赖相关。识别高接受率与低接受率：仅在存在真实低接受率及可预测远证据时继续；如各桶接近满8，理论剩余不足门槛则封存。
- [ ] 计算每个样本的最大可增加 token 数和额外轮 ms 预算（公式第6章），用已有计时做 sanity check。数据缺少时列明需补的 counters，不虚构当前接受率。
- [ ] 记录 A/A reproducibility；等效输出、同 model/loop/draft/config、热身/冷启动区分。按台账既有 self ratio 0.99–1.01，与用户实际 xhigh/Thinkingless 配置分开。

产物：manifest.json、coverage.tsv、round_headroom.csv、baseline.md。若没有相关信号，LE00 即最终 NO_GO，不继续新任务。

### LE01：检索头组稳定性探针（P0，短F16优先）

目标：复制论文有价值的“读者挑选”思路，扩展为真实代码/工具任务及循环 visit 的可验证诊断，无需先训练草稿。 

- [ ] 复用 [probe.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/probe.rs#L481-L548) 的现有 attention probe；从实际模型配置列出 R3 的全部 global logical visits（审计为8个）×8 KV groups×每组Q heads，确认真实运行顺序。SWA、本地conv不能作为全文 donor。
- [ ] 构造独立校准与留出数据：公开合成 RULER multi-key、代码相似命名/跨文件依赖、远端文档参考、历史工具输出、有干扰项/多跳证据，以及无远程依赖负控；按repo/session/任务族分割，不能同一个 prompt 轻微改写跨 split。固定随机种子、排序和 token hash。
- [ ] 在已提交目标的逐位置 query 中只统计真实证据 spans 的 attention mass、rank、recall@k及边界margin；目标答对和答错均报告、同时按证据长度和位置分桶。纸面原方法只选择正确样本，我们额外保留失败样本作为泛化诊断。
- [ ] 增加对照：同位置随机组、排名末组、按旧多层/tap 读取与全组平均、近期窗口、无远端的零读者。检索准确不等于草稿 acceptance；此阶段仅检验 donor 是否有稳定信息。
- [ ] 短F16 reference 先核实 head layout、bias/softcap/pos semantics。对 KV8 增加测试专用正确性 fixture：原 E4M3 raw bytes + K/V scale独立 decode，CPU reference vs 设备端数值与分块分数；不要把整段 KV 搬过 PCIe，优先设备端输出少量统计。
- [ ] 在32K、64K、128K可访问后再逐级增加幅度；现有探针对 KV8明确报错，不假装已经测到200K。报告样本规模、目标成功数、留出跨上下文/visit 变化。
- [ ] 预拟 signal gate：最优组对随机/末组的 heldout evidence recall 有稳定正差，至少在不同长度、代码/工具两类任务中方向一致，配对CI及失败案例公开；若最优组在留出严重不稳定，关闭单组路径或仅保留多个合格组的研究假设，不能事后换指标。

产物：reader_rank.csv、head_identity_manifest.json、evidence_spans_hashes、rank_holdout.md。即使成功，尚不能宣称能提速。

### LE02：冻结目标 reader 的最小适配（P1，LE01过门后）

目标：用最小新参数证明远端读取能改变草稿提议；不重新造完整草稿架构或迁移 NPIR/其他引擎代码。

- [ ] 检查上游许可证/资产；优先符合目标模型及loop topology的已训资产（既有 ID00 shisuiki DFly2 对照条件仍适用），不得执行未知外部安装/脚本。上游目前没有 LEND 代码；依据论文独立实现参考。
- [ ] CPU/短 F16 oracle 单个 draft layer：验证 Q_target frozen projection、K/V group layout、位置/相对 bias、repeat/bridge、gate output 数学。用 B1 一头、B2两头、B3显式三头映射对照，锁住 target LM head、draft 其余部分、权重精度。
- [ ] 基本实验臂先锁定 A=现有DFlash2，B=等预算W128 near only，C=B+随机/末组，D=B+最优 frozen group dense，E=D固定 gate 或低秩gate；参数量、训练样本/steps与数据split匹配，必要时用等参数 near-only桥接控制。上游 full gate仅作 reference，不能把额外160MiB当免费的。
- [ ] 训练前计算参数/显存上界、实际 gradient reachability；目标参数 requires_grad=false，保存权威 target 校验和前后完全一致。建议轻量 r8 gate 先验证有梯度，再少量固定序列探索；预算以独立研究批准为准，不默认启用长GPU训练。
- [ ] 验证 layer scatter/shape/softcap/position（同位置不同 pass）、短窗边缘、mask vs prefix、全零 gate、随机 shuffle K/V 等负控。零 gate 应回到 near-only；错误reader应拒绝而非偷读未来。
- [ ] 使用真实目标 teacher-forced prefix 测 logits、rank、第一草稿正确率、每轮 acceptance survival、每个 token 位次收益，特别分远端引用/新生成任务。进一步用 greedy 自由生成和完整验证器，防止 teacher-forced 信息泄漏。
- [ ] 仅当 D/E 在同预算的 heldout 条件相比 B/C 明确有提升，且相对 A 的实际净收益潜力达到既有 ID00 的≥5%门槛时，才申请 LE03；如果只增加 logits相似但接受率无提升则停止。

建议新文件位于隔离实验目录 `research/lend-sm89/ref_reader.py`、`reader_cases.jsonl`、`train_gate.py`；Rust 临时 adapter 根据现有 dflash2.rs/spec 模块审查，不先改共享生产接口。

### LE03：长上下文状态事务与现有环（P1）

- [ ] 先保留现有 W/tmax 物理分配，只改变逻辑读取；按原 dflash2 ring 规则，SWA/global/conv/cache 的现有 offsets/生命周期独立。制定 read-only view 与 versioned receipt。
- [ ] 协同现有 `ASTRAL_INK_PREFIX` checkpoint 实现，测试 0/1/127/128/129、63/64/65、2047/2048/2049 等边界及绝对位置同余、上一pass的相同物理层、不同模型和不同session。无需重复现有已覆盖正常路径；目标是特殊 reader/selection 负例。
- [ ] 测实际接受长度0、1、≥2、满接受，reject尾部、EOS、取消、上下文压缩、verify宽度1/2/4/8，确保只读已提交 K/V；统计上一轮真实最近8 accepted 的不足、重复及跨轮情况。不要因为 candidate拒绝的 query 已算过就把它计入选择。
- [ ] 加 session_epoch、alloc_generation、logical_visit、absolute_block、codec及committed_end 断言与 path_hits，非对应 reader 立即 fallback；从相同目标 checkpoint 后续至少64 greedy token 等价。Sampling 按原合法协议和固定 RNG 测试；不可只用ppl证明正确。
- [ ] 循环R3/A1先跑，只有当前目标整体质量过门才单独评估 A4、C32 R2。不得将 donor L23来自R3的状态补给R2。LastKV 或 KV压缩分别独立变量，不混合 rollout。
- [ ] 如果确有容量压力，另做物理小环：先在CPU按 tmax chunk 写入轨迹模拟覆盖，判断 W+B=136 行是否足够或需要更多余量（不能预先保证）；用分段写入、graph、prefill及恢复测正/负例。比较实际 allocation、park/restore 时间、小环峰值，不能以逻辑窗宣布显存节省。
- [ ] 每一阶段 ABBA、原 selftest 与 CI，不改现有生产服务；若质量/状态不一致优先查归因，退回现有 ring/reader flag。

### LE04：选一次、读多层的 SM89 实现（P2，LE03 有真实 dense 瓶颈后）

目标：不是照搬 FA3，而是按本机真实约束设计轻量 selector。从 CPU reference 到 CUDA 小型微基准再进现有验证路径。

- [ ] direct dense reader 与现有 baseline 做真实 cuda event timing，分出 projection、far read、gate、near read、verify、commit、selection、同步、L2/DRAM流量；没有真正内核瓶颈不继续。
- [ ] 固定已有合法 target attention 计算。通过测试版 native 内核或只读设备端 trace 输出每个64-token block 的分数（目标原输出、累积顺序、目标 logits不动）。不能为草稿重新计算 target 全部 attention；不能引入新的 target token/状态。
- [ ] CPU reference 按目标归一化 attention mass 和前8个 accepted query 累加，最后2块始终保留，其他 top14，去重、稳定 tie-break、partial block mask。无 future row；比较 ID02 单 query、last8、不同预算、随机块、理想未来 oracle（offline only, 不能部署）。
- [ ] 上游选1024/512/256的消融：512相对1024每集至多下降0.09 token/轮；256下降0.12–0.53；128只保留最近两块时会退化。对本机先 direct 与1024，明确 recall、接受每轮与工具成功率；512/256只有同模型、同权重条件独立后测。
- [ ] 设备端输出 block scores、独立 top-k 和 compact indices；baseline native vs side statistics A/B 必须目标 bitwise same。每轮统计新增 kernel/traffic/SMEM/reg、scratch、同步；ncu 不可用时现有 CUDA events/Nsight Systems/ptxas；不可改驱动权限。
- [ ] 使用 SM89 编译独立 read kernel，FP8 K/V 的 bytes、per-group scale、相对 bias、mask、softcap参考一致；不要外推 FA3 或用 SM120 NVFP4/WGMMA。排序/gather只应改变草稿读取，目标原有 index 继续用原路径。
- [ ] 选点必须只一次/round供所有草稿层使用，但多层 read 不合并不同 query 的数值；计数 selection_runs=1（when enabled）和 far_reads_per_layer。shared mask stale、不同 generation、回滚都触发拒绝。
- [ ] 容量和 latency gate：本方案选择路径真实整轮比 dense 更优（建议 ≥5% 净整轮改善或既有更严格门）；不能以独立 kernel 加速代替端到端改善。无净收益保留 dense 或原DFlash2。

### LE05：专属草稿训练与真实 Agent 总验收（P2）

- [ ] LE00–04 过对应门后才提出训练范围和时间/GPU预算；优先上游发布且许可证兼容的模型做真实对照。现有单4090训练可从小型冻结 target hidden/reader reference 和低秩门开始，训练资产处理遵守来源许可，不用未授权的闭源输出或用户私有代码上传外部。
- [ ] 训练/验证按任务、仓库、会话独立划分；每种改动保持相同训练样本和步数，报告 seed、optimizer、梯度、训练 token、peak RAM/GPU。纸面全训18亿 token非本机承诺；合理预算内先小样本/多个 seed，若收益不可重复立即结束。
- [ ] 真实工作负载至少包含现有 TaskBench、真实 Thinkingless 工具任务、长程代码定位、同名文件/变量、近头干扰、跨文件多跳、JSON参数、长历史来回子代理；目标权重、量化、reasoning effort/提示模板、草稿宽、token预算、EOS规则固定。
- [ ] 试验矩阵 C1 4/8/32/64/128/200K；近/远低接受样本分别统计；C2/C3使用独立主session+2子代理，真实 thread ID、GPU批次rows/actual overlap分开，不能让同源checkpoint伪装三会话。真实GPU并发未支持路径则标 not applicable，仅交错恢复。
- [ ] 使用既有质量合同：bitwise replay ABBA、小数值变更加 real2、行为变更加 real3（以最新台账为准）；原 target 输出及 verifier语义不变，候选不影响最终贪婪或合法采样。重复任务的 paired CI 按任务cluster进行，不按数百万 token假装独立样本；失败/未结束全计入时延。
- [ ] 关键指标：committed tokens/round（含合法补token）、draft proposal/survival沿位置、GPU propose/verify/commit 分段ms、TTFT、TPOT、中途最长stall、P95/P99、end-to-end wall、time per successful task、成功数/总数、tool名称/格式/参数、真实峰值和 OOM/park次数。
- [ ] 最小继续门：沿用 ID00 ≥5% 真实 committed tok/s 或已在等精度条件证明实际准入收益；成功任务耗时/尾延迟不退、任务通过率不低于原合同，0新增工具/会话状态错误。实质新增质量风险需通过严格配对非劣测试，样本不足=未证实。不能调整思考级别/缩短context来使候选赢。
- [ ] 验证全部 case、回退原 runner 配置、旧cache不被误读、现有实验留档。若训练门或任务门失败，停止，不替换已部署草稿。通过也不自动部署，另需审查与用户许可。

### LE06：Qwen4 条件验证与上游发布（P3）

- [ ] 短期核查已安排：目前 main 47655c1 仅论文；等有实际代码、训练/评测、明确授权以及 LendMTP/LendSpine2 对应权重/配置再复核版本，停止只因 README更新重复汇报。
- [ ] 核查 geometry、实际 MTP/Spine2 与当前 DFlash2 的差异；现有 Qwen4 128/256 head-width 不兼容，不默认转权重。目标仍 GSQ-RCO 混合精度不变，不在已有 QX3 中加入变量。
- [ ] Qwen4 若出现可用官方 checkpoint，可在未来用户认可的评估窗口做同目标推理语义/实际工作负载资格检查；除非有决策级新证据，否则 HOLD，不建立新的 Qwen4 加速路线。

## 9. 最小实验矩阵与指标

| 编号 | 实验 | 控制变量 | readout | 验收或下一步 |
|---|---|---|---|---|
| A00 | 历史接受+轮耗时分析 | 同目标/草稿/任务 | headroom/低接受长依赖场景 | 有信号才做probe |
| P01 | reader排名 | logical visit×KV组、目标权重固定 | evidence recall/margin/mass/正确失败分开 | 留出稳定 |
| P02 | KV8 probe reference | scale/codec/abspos/f16 | bytes、误差、分块 score | 无读取错位 |
| R01 | frozen Q 单头/双头/显式三头映射 | same donor、near only | reference输出/shape/position | 无未来数据；先数学 |
| R02 | gate diagonal/low-rank | A/B/C/D等数据/参数预算 | gradient、accept survival/holdout | 真实净潜力≥5% |
| R03 | ring/commit | R3固定、0/1/≥2/全部接受 | next-token/active state/path counters | exact target，无脏状态 |
| S01 | dense/selected | same learned weights | actual round ms/selector/scan/bytes | no gain→保持dense |
| S02 | last1 vs last8 vs random/1024/512 | same budget、tie/mask | recall→accepted→ms/commit | 不重复读整目标 |
| C01 | C1长文 | 4–200K，真实任务固定 | e2e、time per success、peak | 过既有质量/收益门 |
| C02 | 主+2子 | 独立 thread、相同/不同前缀 | per-lane TTFT/stall/成功率 | 三路不串状态 |
| T01 | 专属草稿受限训练 | 冻结目标、多个seed | 显存/质量/正确率 | 训练预算获准才执行 |
| X01 | Qwen4官方release候选 | 版本/许可/目标匹配 | 新结构与强基线差异 | 未公开HOLD |

所有数值区分论文作者结果、本机历史结果、条件估算、本文未执行的实验。性能比较前固定输出token/length/是否忽略EOS，既报短输出实际 TTFT 又报长输出 decode。GPU测量可用事件与壁钟分段；不要混用独立 kernel theoretical FLOPs 和整个请求。用 ABBA、固定随机 seed/任务集、至少原台账要求的重复次数。记录 p50、p95、p99、所有请求失败、超时与排队；线程同时 in-flight 不等于 GPU 真并发。

关键代价方程：
```text
goodput = total_committed_tokens / total_wall_seconds
round_throughput = emitted_tokens_per_round /
                   (near + far + gate + selector + propose + verify + commit + sync)
seconds_per_success = total_wall_of_all_attempts / num_successful_tasks
```
其中各耗时如已经包含在 propose 内不可重复相加；应使用实际非重叠时间线或临界路径。真实输出质量受验证器保证并不自动证明任务正确率高，若模型本身答错依然答错；所有任务失败都计入 time/success（零成功定义无穷/FAIL）。

## 10. 测量与资料保存、任务派发顺序

建议独立实验路径（不覆盖现有台账，待结果过门再按原流程归档）：

```text
research/lend-sm89/
  README.md
  manifest.json           # commits, model/draft hash, loop/get config, seed
  coverage.tsv           # 历史去重、已做/未做、门控来源
  fixtures/              # 合成数据或脱敏引用、split及hash
  ref_reader.py         # 独立短窗数学reference
  probe_results/
  cuda_micro/            # SM89 小型实验，如获准
  train/                 # 可选，有预算才使用
  results/rounds.jsonl
  results/reader_rank.csv
  results/quality.csv
  results/memory.csv
  results/paired_summary.md
  decision.md            # GO/HOLD/NO_GO，明确下一步与回滚
```

机器可读回执建议字段：engine_sha、ledger_sha、source_version、target_hash、draft_hash、loop_depth、logical_visit、kv_group、headmap、codec、session_epoch、generation、abs_pos、committed_end、accepted_n、emitted_n、prefill_tokens、context_len、candidate_count、selector_runs、far_reads_per_layer、near/far/gate/verify/commit_us、cache_peak_bytes、real_batch_rows、TTFT/TPOT、stall、task_success、tool_valid、fallback_reason、seed、data_hash、artifact_hash。不记录密钥、私有原始prompt、未经授权代码；任务数据只按原权限本地回放。

| 阶段/Agent | 任务 | 前置 | 工程预算（估计，不是运行承诺） |
|---|---|---|---|
| A | LE00 历史证据与接受率上界 | 无 | 0.5天CPU |
| B | LE01 读者探针、负例、KV8诊断 | A证据 | 0.5–2天，GPU需独立获准 |
| C | LE02 参考 bridge/gate A/B | LE01信号 | 1–2天探索，不默认全训 |
| D | LE03 StateTxn审计与回归 | reference可验证 | 1–2天 |
| E | LE04 CUDA选择及读性能 | LE03正确且dense有瓶颈 | 1–3天 |
| F | LE05 独立验收与受限训练 | 先前通过/预算同意 | 按审批和实际资源安排 |
| G | LE06官方资产复查 | 上游变化 | 先只读 |

A 与 B 的资料准备可以并行，但同一GPU不可未经协调并发抢占；每个变更独立 worktree/commit，test-first、review、verification 与台账归档按现有 AGENTS.md。候选只要失败即停止，不建议为了跑完表格继续消耗训练/JIT时间。用户当前 QX3 和随后 Thinkingless 的真实任务先行；本报告不发起硬件实验。

## 11. 风险、验收与回滚决策

| 风险 | 识别办法 | 止损 |
|---|---|---|
| 128K needle最佳头无法泛化真实代码 | 按任务族/会话切分heldout，正确与错误样本分开 | 关单组方案；记录是否需新假设 |
| 目标头/草稿形状不兼容 | B1/B2/B3 reference固定映射，bias/softcap | 不直接载入原版权重 |
| 训练门大于节省的缓存 | 真实权重、scratch和分配对照 | 优先低秩；不承诺容量 |
| KV8误按F16读取 | raw/scale诊断 fixture、路径计数 | 不读长缓存，停在F16诊断 |
| rejected/未来 token 污染选择 | receipt、partial accept、cancel、prefix/session负例 | 立即native回退，清理不合法状态 |
| 增加目标统计导致目标误差 | bitwise verifier、原合同 | 撤掉selector，direct/原草稿 |
| 选块代价高于节省 | 整轮 ABBA、逐分项实际时间 | 不移植稀疏内核 |
| 质量不变但接受收益不足 | 真实 committed tok/s、s/success | NO_GO，不训练大模型 |
| 上游代码许可不明/权重缺失 | pin license、资产来源、checkpoint header | 仅研究原理，不下载/执行不明资产 |

每阶段必须记录 GO/HOLD/NO_GO；未执行=NOT_RUN。原缓存/二进制/配置保持可用，feature flag 默认 native；错误时停止新reader，丢弃其私有未提交缓存和 selection receipt，基线目标按原合法状态继续，必要时由有效checkpoint恢复或冷prefill。任何缓存格式/布局变化必须版本隔离，旧代码不能读取候选状态。

**最终推荐**：LE00 与 LE01 是当前最有研究价值的低成本验证，因为它们可识别本机真实瓶颈，并利用已有计划而不消耗额外训练资源；如果最优 donor 只在合成 needle 有效果或历史接受率已经很高，关闭主线。LE02之后只在真实低接受长上下文负载有改善的证据下推进。LEND 若证明有效，主要贡献是让一个稳定的目标检索头负责草稿远程读取，而不是追求论文中的1M/20GiB宣传数字。Qwen4新草稿权重先等官方明确匹配后再判断。

## 12. 参考索引（固定版本可回溯）

1. [LEND arXiv:2612.45079v1](https://arxiv.org/pdf/2612.45079v1)
2. [§3/table1 读者消融](https://arxiv.org/pdf/2612.45079v1#page=4)
3. [§4 Figure3/Eq4](https://arxiv.org/pdf/2612.45079v1#page=5)
4. [表5 与长训/短窗基线](https://arxiv.org/pdf/2612.45079v1#page=7)
5. [C.1 reader排名](https://arxiv.org/pdf/2612.45079v1#page=13)
6. [Algorithm1](https://arxiv.org/pdf/2612.45079v1#page=14)
7. [D.2/D.3 内存/选择定义](https://arxiv.org/pdf/2612.45079v1#page=15)
8. [E 训练架构/训练参数](https://arxiv.org/pdf/2612.45079v1#page=16)
9. [长输表12](https://arxiv.org/pdf/2612.45079v1#page=20)
10. [表14目标答对/答错](https://arxiv.org/pdf/2612.45079v1#page=21)
11. [表15选点消融](https://arxiv.org/pdf/2612.45079v1#page=22)
12. [表23/24实际轮时间和完整请求](https://arxiv.org/pdf/2612.45079v1#page=28)
13. [表25–29并发/短长输出](https://arxiv.org/pdf/2612.45079v1#page=29)
14. [上游固定仓库](https://github.com/TUDa-HWAI/LEND/tree/47655c1d1d79da6afc04d98bf4d73a1b7a002238)
15. [上游README支持列表](https://github.com/TUDa-HWAI/LEND/blob/47655c1d1d79da6afc04d98bf4d73a1b7a002238/README.md#L80-L89)
16. [作者暂不能上传权重的说明](https://github.com/TUDa-HWAI/LEND/issues/1#issuecomment-8219277515)
17. [本引擎固定提交](https://github.com/lkyprogramer/inkling-4090-engine/tree/92f063c3bfd64de4d0ec0cfb8399351e79082cea)
18. [本台账固定提交](https://github.com/lkyprogramer/CodexGame/tree/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388)
19. [Inkling DFlash2环](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/dflash2.rs#L265-L275)
20. [Inkling spec](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/docs/design/spec/06-model-inkling2-mini.md#L23-L35)
21. [Inkling probe](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/probe.rs#L481-L548)
22. [KV8读取约束](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L1514-L1528)
23. [本地 prefix state](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/prefix.rs#L3-L12)
24. [本地 Qwen4 draft环](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/qwen4/draft.rs#L249-L264)
25. [T53历史实机矩阵](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/t53/results/matrix.txt#L60-L64)
26. [既有 DFly2.1物理预算](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/projects/research/DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md#L265-L279)
27. [ID00–03 参考](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/projects/research/DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md#L300-L328)
28. [RadixArk DFlash2配置](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/main/config.json)（执行时固定HF revision）
29. [Qwen4官方配置](https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/main/config.json)（执行时固定HF revision）
30. [当前v552质量和计划](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/CHANGELOG.md#L3-L18)

> 本文最终状态：调研与实验设计完成，所有新增 LE00–06 实验为 NOT_RUN/条件储备。没有执行外部代码，未使用用户GPU，未修改生产环境或原始项目台账。

