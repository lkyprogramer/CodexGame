# Magnitude Elastic 量化与 Qwen4 4090 推理引擎：独立后续探索方案

> 2026-12-26 · 技术储备 / 待实验授权 · 中文独立研究与工程执行计划\
> 审计对象：Magnitude EQ1–EQ4 / RHT256 / QAD、Qwen4-35B-A3B、RTX 4090 SM89、现有 GSQ-RCO 混合精度生产模型。\
> 执行原则：按实验卡逐项验证，先测试后改造；使用独立工作树、TDD、固定版本、单卡串行测量、独立复核。现阶段仅整理方案，未运行新模型、未改生产代码或配置、未占用 GPU。

## 0. 执行摘要与决策

**优先做 EQ3 原版交叉验证，EQ4 作为质量上沿。更值得长期投入的方向是：把冻结离散量化码、训练/校准尺度的思路用于现有 IQ3_S 混合专家，修复已知质量损失而不增加显存。** 两条方向完全可以分开执行。不能将全部模型的换型收益误认作一种编码算法的收益。

| 优先级 | 项目 | 为什么现在有价值 | 完成后决策 |
|---|---|---|---|
| P0 | ME00/01 资产及原版运行时验证 | EQ 独立格式不兼容现引擎，先证明 SM89 确实跑通且不暗中 offload | 建立固定版本、真实 GPU 配置、准确容量和性能收据 |
| P0 | ME02 EQ3/EQ4 与生产 GSQ-RCO 对照 | 已有 F2 量化归因，真实 Agent 质量比排行榜更重要 | 判定质量改善、每成功任务耗时、200K 多会话体验 |
| P0 | ME03 现有专家固定码尺度修复 | 不需要新量化内核，直接瞄准 IQ3_S 的已知损失 | 用原格式验证点状修复和相对质量收益 |
| P1 | ME04 RHT256 / Trellis 单层 CPU 与 SM89 微基准 | 真实 CUDA 源码、Apache-2.0 授权，可验证迁移，不等同新后端 | 若净收益上界和质量均成立，才立项适配 |
| P1 | ME05 EQ 目标权重的受控集成 | 只有原版结果证明足够收益才值得承担全路径改造 | 独立实验模型 ID；受控影子验证 |
| P1 | ME06 EQ 低精度与多会话/草稿联合预算 | EQ3→EQ2 的容量差可用于额外上下文和并发，而非只看 tok/s | 确立 1主+2短会话的容量、响应时限与吞吐平衡 |
| P2 | ME07 分层/多档弹性编码及 Inkling 研究储备 | 优先保证正确模板、独立档位身份和训练一致性 | 仅在可重现训练及硬件验证后开启 |

本方案没有把 EQ1 作为主力 Agent 的目标，也不承诺 EQ3 可以直接取代生产。作者 xhigh 三项宏平均虽有竞争力，但当前没有同一 4090、同一生产任务的公平 A/B；需要用实际结果闭环。各实验卡先后有依赖关系，CPU 工作可并行，单卡性能评测禁止并行干扰。

## 1. 证据快照、版本与范围

以下链接是 2026-12-26 审计时实际使用的固定证据。再次执行时先读取最新 HEAD 和发行版本，若发生变化，把新版本作为新候选而不是覆盖本快照。

| 对象 | 固定版本 / 证据 | 用途 |
|---|---|---|
| HF 模型 | [b4cfb3cf22711821c17ac72e336adafa63b1277a](https://huggingface.co/magnitudedev/Qwen4-35B-A3B-Magnitude/tree/b4cfb3cf22711821c17ac72e336adafa63b1277a) · [API](https://huggingface.co/api/models/magnitudedev/Qwen4-35B-A3B-Magnitude) | 原始卡、文件清单、模型身份 |
| 上游基础模型 | [Qwen/Qwen4-35B-A3B c93e56b](https://huggingface.co/Qwen/Qwen4-35B-A3B/tree/c93e56b88723044caa5fb44d752795e41f7a0cc8) | BF16 参考 |
| 上游草稿 | [RadixArk DFlash2 cb9d9b2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/tree/cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7) | 核对草稿结构、目标 tap |
| Magnitude | [0.3.53 对应源码 8b6591442d](https://github.com/magnitudedev/magnitude/tree/8b6591442db6e67d87e57b5a942e85048f3dd058)；审计时 [main e8926059](https://github.com/magnitudedev/magnitude/tree/e8926059200095d25e197f01714d1f71896df97d) | 可读源码及实现方差；测试用可重现 build |
| 核心变更 | [981173d Elastic 与 fused RHT](https://github.com/magnitudedev/magnitude/commit/981173dcd2a89fc7d6c4723b0640b2632fb02bd1) | 审计依赖及内核边界 |
| 用户引擎 | [main a997255ad1c8ed9b116d2f94a075ead7f23f3378](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378) | 当前源码；P1 修复候选 |
| 用户台账 | [4090-report 8ad9cf9dba1b552e9431b95542a03affc3baf6d3，v3.0.522](https://github.com/lkyprogramer/CodexGame/tree/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger) | 历史正、负结果与验收合同 |
| 质量归因 | [q4_qattr_20261225](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md) | F2 已证实专家量化代价 |
| 真实任务 | [q4_taskbench_20261225](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_taskbench_20261225/README.md) | 任务墙钟、失败与草稿归因 |
| 验收与规则 | [ledger AGENTS.md](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/AGENTS.md) · [CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/CHANGELOG.md) | 回放、质量门、版本包与生产状态 |

事实分级：A＝静态源码/固定数据可复核；B＝作者公开测量或本地已记录历史；C＝基于尺寸/公式的估算；D＝本地新实验尚待验证。不得把 C/D 写成实测；不得用第三方引擎的新排行榜直接替代本地生产数据。原版核实已由 Astra 6.2 Max 独立审计，整合源代码、HF 数据和台账；本文件是后续实验计划，不是新的性能测量。

## 2. 模型究竟是什么

### 2.1 全模型而非 0.4B

HF API 的 gguf 摘要 total = 395,255,588、architecture = dflash、totalFileSize = 281,891,808 bytes，指的是五层 EQ4 草稿器。目标模型仍然是 40 层 Qwen4-35B-A3B，包含 256 个路由专家、每 token 选 8 个，保留原有 QSA、GDN、mHC、PLE 等结构；嵌入的 MTP 层为 MXFP4。不存在把 35B 模型蒸馏成 0.4B 的结论，亦不是训练后的新循环拓扑。

资产按目标档区分；共享 n-gram（per_layer_token_embd.weight，IQ4_NL）与独立 DFlash2 文件另算，BF16/F32 视觉投影约903 MB（纯文本研究不加载）。主模型磁盘文件包含 MTP 与可能非 GPU 常驻内容，不能直接当显存占用；以下 GB 均按十进制，GiB 是 bytes/2^30。

| 变体 | 模型卡活跃权重 GB | 主 shard GB (GiB) | 主 shard+n-gram GB（约） | 路由专家编码 | 非专家核心 | 作者逻辑权重流量 GB/token |
|---|---:|---:|---:|---|---|---:|
| EQ4 | 19.2 | 19.80 (18.44) | 31.32 | 4.188 bpw | EQ6 | 2.35 |
| EQ3 | 15.1 | 15.65 (14.57) | 27.17 | 3.156 bpw | EQ6 | 2.22 |
| EQ2 | 10.6 | 11.05 (10.29) | 22.57 | 2.125 bpw | EQ4（head EQ6） | 1.64 |
| EQ1 | 6.5 | 6.90 (6.43) | 18.42 | 1.094 bpw | EQ4（head EQ6） | 1.51 |

模型卡给的 total disk 是近似主模型加共享 n-gram；计入外置草稿再加0.282 GB，视觉加0.903 GB。下载 EQ3+EQ4 加共享 n-gram 和一个草稿共约47.252 GB（44.01 GiB），另预留下载/临时文件/运行日志的磁盘空闲，禁止自动重复下载同内容。实际 size/hash 从 HF LFS/下载回执获取，不使用表格小数作为完整文件验证。

### 2.2 真正不同的压缩和训练设计

| 格式 | ggml_type | 256 权重 block 字节 | effective bpw | 结构 |
|---|---:|---:|---:|---|
| EQ1 | 10101 | 35 | 1.09375 | UE4M3 尺度 1 byte + 初态2 byte + 32 byte 平面 |
| EQ2 | 10102 | 68 | 2.125 | 尺度1 + 初态3 + 64 |
| EQ3 | 10103 | 101 | 3.15625 | 尺度1 + 初态4 + 96 |
| EQ4 | 10104 | 134 | 4.1875 | 尺度1 + 初态5 + 128 |
| EQ6 | 10106 | 197 | 6.15625 | EQ2 68 + 相对尺度1 + 4bit 残差128 |

上述只计算 block 本身，不包括每行 FP16 scale、每 tensor F32 scale、GGUF 对齐、索引等。EQ6 不是 EQ4 再加两层平面的简单延伸，而是 EQ2 基底 + 4bit 对称零 LUT 残差。标准 IQ3_S 常见 110B/256（3.4375 bpw），相对 EQ3 101B 节省约 8.18% block bytes；但生产 GSQ-RCO 混合了 IQ1/IQ2/IQ3 不同张量，所以不能拿该比例乘 12.22 GiB 当真实节省。

EQ1–EQ4 的 8:4:2:1 嵌套二元 Trellis 平面来自同一编码流程；随后作者联合 QAD（quantization-aware distillation）：BF16 教师下锁定离散码，各档独立调 FP16 row scale、Norm 和 Router 等连续参数，低精度 EQ1/2 还用了 on-policy 蒸馏。**共享编码不是共享完整模型。同一编码截断为较低档，不能复用高档的 Router/Norm/scale 并保证作者质量。** 当前四个目标文件分别提供，动态每层降档/单下载切档/从 SSD 补平面属于将来的设计设想，不是已发布的运行功能。没有找到可复现作者完整训练数据、逐题原始输出、训练脚本及 4090 这四档的全套性能日志；QAD 的影响不能与 RHT、码本、混合精度分别归因。

RHT256 是确定性分块正交旋转。令 R = D H256 /16，其中 D 为 ±1 对角系数、H 为 Walsh–Hadamard，RᵀR=I；行向量 x'=xR，权重 W'=WR 时 x'W'ᵀ=xWᵀ。准确的布局、符号、方向、block 编号、padding 和权重尺度必须按离线编码 ABI 复现，有限精度误差需要测量。旋转把异常值分散到更多维度，量化的统计误差可以更均匀，但不能保证任意数据都变成高斯，不能把“均匀旋转”视为质量保证。在线转换属于输入基底的一部分，不能把旋转插到现有未旋转的 IQ 权重前然后期待等价。

## 3. 公开质量与性能结果的可信边界

作者称采用 xhigh、相同服务提示和 seed，AIME2025 30题×4、GPQA-Diamond 198题、LCB v6 175题。分数和近似计数如下。

| 档位 | AIME | GPQA | LCB v6 | 三项宏平均 | 相对 BF16 宏均 |
|---|---:|---:|---:|---:|---:|
| BF16 | 94.17% (113/120) | 87.37% (173/198) | 66.29% (116/175) | 82.61% | 100% |
| EQ4 | 93.33% (112/120) | 88.38% (175/198) | 70.86% (124/175) | 84.19% | 101.9% |
| EQ3 | 90.83% (109/120) | 85.35% (169/198) | 67.43% (118/175) | 81.21% | 98.3% |
| EQ2 | 88.33% (106/120) | 83.33% (165/198) | 60.00% (105/175) | 77.22% | 93.5% |
| EQ1 | 41.67% (50/120) | 51.01% (101/198) | 37.71% (66/175) | 43.46% | 52.6% |

计数按卡上样本数和四舍五入比例反推，不是下载到了每题结果；AIME 120 次 rollout 具有 30 道题的聚类相关。没有 paired disagreements/每题结果，不能计算有效配对显著性或声称 EQ4 优于 BF16 已证实。工具调用、多轮和长上下文小检查作者宣称全档100%，但未提供足以替代本地 F2 及 200K 真实工具轨迹的详细样本、通过标准和上下文分布。

| 档位 | Forward KL | Assistant KL | Top1一致 | EAR |
|---|---:|---:|---:|---:|
| EQ4 | .1300 | .0356 | 91.11% | 91.28% |
| EQ3 | .1677 | .0581 | 89.32% | 89.48% |
| EQ2 | .2620 | .1222 | 85.61% | 85.73% |
| EQ1 | .4670 | .2868 | 80.03% | 79.86% |

Fidelity 基于作者 held-out 约400K tokens，EAR=1−TV(p_BF16,p_quant)。它是目标模型相对 BF16 的概率分布重合度，**不是当前 DFlash2 drafter 对 EQ 目标的实测接受率**。Forward/assistant KL 也只反映该采样分布，不是 long-context state quality。量化可能改变路由、思考长度、罕见标识符、工具语法和输出概率，即使三测试分数不下降也必须实际测。

官网[性能榜](https://magnitude.dev/benchmarks)截至审计标题 v0.3.40（12月18日），Qwen4 5090 710 tok/s、3090 277 tok/s 的行是 NVFP4、44GB 磁盘、DFlash2、4K 单路 coding prompt、关闭 prompt cache，版本 v0.3.20，绝非本次 EQ 测试。作者[X 发布声明](https://x.com/tomgreenwald/status/2136535383135436929)“4090 比 Unsloth 4bit 快64%”的对手不是 GSQ-RCO 当前生产；缺乏公开同场的绝对速度、实际推理强度/上下文/接受长度/内存预算。不得将 64% 应用到用户的约 400–470 tok/s spec 基线。

由卡上每 token 逻辑权重流量和本机实测约945.9 GB/s DRAM 带宽计算，只在假定每次读取来自 DRAM、不计计算/缓存、没有草稿时得到带宽敏感度参考：EQ4 约402、EQ3 约426、EQ2 约577 tok/s。不是吞吐预测或严格上界（L2 命中可改变 DRAM bytes），也没有将权重逻辑字节之外的 KV/activation/临时张量与出 token 数的模型复杂性计入。EQ3 和 EQ4 单这项流量仅差约5.5%，不能承诺 EQ3 权重减少4.1GB 就能使速度提高同一比例；只有实际 NCU/trace 或可用 CUPTI/计时与 kernel traffic 证据鲁棒时才作归因。

## 4. 自研引擎基线及非重复探索

### 4.1 当前软硬件状态

- RTX4090 24,564 MiB（约23.99 GiB），SM89，DRAM 本机历史约945.9 GB/s；Xeon Silver4216 16C/32T、约62.46 GiB 可用物理内存；PCIe Gen3×16，pinned H2D 实测约8.1 GB/s。不同于官网 PCIe4/5；不能承诺 SSD 异构专家搬运同等效率。
- Qwen4 现用 GSQ-RCO 混合专家、Swift attention overlay、部分 Q6 稠密层、BF16 HC、混合输出头、Q6 DFlash2 T3、FP8 QSA KV；全专家常驻（约12.22 GiB，非全部目标权重）。120组专家张量中 IQ3_S 91、IQ3_XXS 16、IQ2_S 5、IQ2_XXS 4、IQ1_M 2、IQ2_XS 2。以实际启动回执/权重哈希为准。
- 206,848 token 已接受上下文，不等于 HF 宣称 1M；主会话停放可恢复，支持跨 session 批量验证但存在收益上限和准入条件；VMM 状态池历史5120 MiB。Pi/Codex xhigh，真实工具链长 prompt，不以短 coding prompt 代替。
- 台账 v522：P1 candidate a997255 固定回放 3,104 次，耗时比0.9995，95%CI [0.9987,1.0002]；压力容量失败 11→0/512；真实任务157/165（历史非配对249/275），两次超时保留；生产恢复旧版 52f00d6，未安装候选。新研究须分别锁定实际生产与实验候选，不将后者当作生产现状。

| 历史测量（v517） | 8K | 32K | 128K | 200K |
|---|---:|---:|---:|---:|
| 冷 prefill s | .641 | 2.470 | 10.098 | 16.106 |
| plain ms/token | 4.32 | 4.36 | 4.66 | 4.87 |
| spec ms/token | 2.31 | 2.26 | 2.43 | 2.42 |

相应 spec 约433/442/412/413 tok/s，不能直接与官网短4K对照。Pi102 T3：80,763 committed tokens / 23,341 rounds =3.4601 tokens/round，2.103ms/token，7.2755ms/round；width8 verify 历史中位8.032ms。55任务×5 的真实 taskbench（high，非 xhigh）249/275，成功每道墙钟86.7s，模型时间28.7s；原 draft 导致模型时间增加5.7%、总墙钟增加2.1%。所以最终目标是 xhigh 真实任务 seconds/success、P95，而不是最高短输出 tok/s。

### 4.2 已定位的真实质量问题

v518 近似名查表 F2（深度3/5/8，每组合独立 seed，192题）：

| 设置 | 通过 | 解释 |
|---|---:|---|
| NVFP4专家，无遮盖 overlay，off（R0） | 178/192 | 历史基线 |
| 只换 IQ3_S 专家（E） | 164/192 | −7.29pp，事先单侧 p=.0047 |
| 当前完整部署 off（A） | 165/192 | 与 R0 p=.012 未过事先 .01，方向一致 |
| 去 Swift overlay off | 163/192 | 无充分修复证据；输出较长 |
| R0 thinking | 186/192 | 思考开启 |
| 当前部署 thinking | 183/192 | p=.25，不是等效证明 |

NVFP4 全专家恢复多约4.7 GiB，不能无代价保留原上下文和草稿。局部、固定码、同容量的尺度校准是这次最直接的切入点；也可用原版 EQ3 / EQ4 验证新的量化方案是否恢复罕见标识符能力，避免泛化到所有任务或所有长上下文。

### 4.3 排除重复试验，保留已有门槛

- 不重启 persistent megakernel（历史 L3 994 kernels/step，约0.7ms空闲；比较 grid sync/atomic vs Graph 后 NO_GO）。RHT 可以尝试 fused producer，不以减少 kernel 数本身宣称获益。
- 现有 IQ grouped、IQ_MRX、integer MMA/DP4A、DFlash2、QSA TOPK_SEG、跨槽 verify 已经在项目中；不要把上游存在类似功能当作新工作。C3a≤8 rows 已测 2/4并发总速度提升1.108/1.305，低于1.2/1.4；C3b 9/12/16 rows 未得到收益。新量化留出内存不等于已经突破调度上限。
- 现有 FP8 KV、会话停放与可伸缩 pool 不替换；本方案没有更改 sparse selector、截短上下文、关闭思考或擅自降低模型质量。
- 已有 Refract 探索中“按路由收集激活矩、冻结码只校准尺度”与 ME03 共享实验基础设施与同一归因目标，合并为一个实验族，禁止复制训练集/脚本/跑同样负结果。Magnitude 新借鉴点是多档联合训练思路、独立 row scale/Norm/Router、RHT256 + Trellis ABI；尚无证据支持另造完整量化训练器。
- Inkling 早期 LoRA/C32（共享控制器修复 R3→R2）属于另一研究方向；这个 Qwen4 EQ 资产不是 Loop adapter，不能直接当 C32 或 Inkling draft。

## 5. 显存、CPU、SSD 预算及并发收益上限

文件大小不是 VRAM 读数。为做保守初筛，用主 shard 文件全算进显存，另加0.263 GiB DFlash2（约282MB）与历史5GiB 状态池；未计算 CUDA context/allocator/graph/kernels scratch/对齐，也未扣除 mmap/CPU 常驻张量与嵌入但未用 MTP。它既不是必要下限也不是实测上限，目的只是避免先承诺装得下。

| 档位 | 主 shard GiB | +draft | +5 GiB 状态池 | 从23.99 GiB减余（尚未扣其他开销） |
|---|---:|---:|---:|---:|
| EQ4 | 18.44 | 18.70 | 23.70 | .29 |
| EQ3 | 14.57 | 14.84 | 19.84 | 4.15 |
| EQ2 | 10.29 | 10.55 | 15.55 | 8.44 |

因此 EQ4 适合先 8K/32K 质量对照，再渐增上下文，200K+并发有明显峰值风险；EQ3 更有希望保留完整 QSA residency + 200K 多会话；EQ2 只有在 xhigh 和 F2 门槛过关时才为容量而考虑。用户并不强制保留4GiB，实际配置应基于峰值（prefill, verify, parking, rollback, graph warmup, 恢复）和运行安全余量；任何减少安全缓存来跑一次成功的结果需标为不同容量合同。

本引擎 10层 QSA、2 KV heads、D256，FP8 K/V 裸值10,240B/token，加每 token/head 规模约160B，合约总10,400 B/token（不含 index、分配器、SSM、graph 和 draft），约200Ki tokens 为2.13GB（1.98GiB）。当前状态池经验容量模型约：

M_session(L) ≈ (408+104) MiB + 40 × ceil(L/4096) MiB。

204,800 主+2×8192 ≈3696MiB；主+2×32,768≈4176MiB；主+2×90Ki≈5376MiB（超过5120池约256MiB；实际必须加安全与增长）。这是本引擎历史模型（包含固定 checkpoint 预算等），不能直接假定 Magnitude 使用同一 state ABI 或同一 KV 精度。EQ3相对 EQ4 的主 shard差约3.87GiB，可作为多会话潜在容量，但 EQ3 相对生产的实际空间差尚求启动 GPU 回执；当前 12.22GiB 仅专家，不可直接与 EQ3 整体活跃权重对减。

注意 n-gram 表（11.52GB恰约10.73GiB）是按 token/层取 PLE embedding 的模型表，不是用于提示查找的 n-gram speculative cache，两者独立。64GB RAM 理论可容纳表的一部分或全部，但 Magnitude 采用自身 SSD 读路径，不能假设系统 page cache 有效，更不能将 10.73 GiB当作 GPU 权重。若发生 SSD/PCIe transfer，按实际每步 D2H/H2D/host I/O bytes、冷暖延迟、排队时间、prefill 批量 repeated row 去重测；不为模仿上游强迫切当前 CPU/PLE 路径。简单传输下界：1GiB/8.1GB/s≈133ms，若每 round 频繁搬回大量权重，不可能用纯 decode 快跑数字解释尾延迟。健康快路应先证明所有目标专家 GPU resident，CPU/SSD仅服务经确认的 n-gram/必要 offload；如需动态专家冷热分层应单列为不同部署配置。

## 6. 源码适配审计：哪些可以迁移

### 6.1 上游真实实现

1. [上游 CUDA rht.cuh](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/kernels/cuda/lib/core/rht.cuh#L41-L110)：fwht_256_warp_mode、fwht_256_warp，每32 lane处理256个数，每 lane 8个 float。前三层蝶形在寄存器内，后五层 XOR shuffle，最后按1/16归一化。静态固定符号 mask 路径避免动态 SplitMix64，支持 identity/WHT/RHT 的不同基底模式。需以实际权重 metadata 确认选哪个，而非仅按模型名判断。
2. [routed/decode.cuh](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/kernels/cuda/lib/routed/decode.cuh#L23-L63)：trellis K-stage 大小决定 paired/unpaired 双缓冲与寄存器配置；需要核对各 EQ 档、shape、动态批量的使用路径，不能把源码出现的优化等同 4090实测。
3. [fused RHT 变更](https://github.com/magnitudedev/magnitude/commit/981173dcd2a89fc7d6c4723b0640b2632fb02bd1)覆盖 dense/attention/GDN/HC/routed/shared/readout 的静态基底前置融合，共享约4KiB trellis 解码表、每行FP16 scale。由于这些算子广泛消费旋转量化的输入，不是只在专家路径加一个 RHT 函数就可以全模型跑通。
4. [CPU oracle 和向量](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/tests/support/gguf_reference.py#L40-L110)包含自定义 GGUF 格式 block 及参考解码逻辑。使用其格式测试、码表指纹、已知向量核对，而非让模型自己生成随机量化码再用同一错误实现作 oracle。上游 Apache-2.0 [LICENSE](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/LICENSE)，保留版权/NOTICE、来源与修改声明；模型许可同卡 Apache2，外部训练材料权限未核实，禁止假设可以重用所有训练集。
5. Warp shuffle 和寄存器蝶形在 SM89 基本支持，不依赖 SM120 原生 FP4；但具体 EQ 解码的 CUDA 编译架构、tensor-core fallback、编译选项与 shape dispatch 必须实测确认。检查二进制 SASS、实际 GPU capability、profiler 可用性、编译寄存器数及 local spill。SM89 不能借用 Blackwell 的原生 FP4 峰值作为估算依据。

### 6.2 本引擎缺口和接口边界

[weights.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/weights.rs#L304-L338)专家加载现有 GemvType::from_iq 检查、gate/up 同 dtype，且 dense 从 Safetensors / Q8/Q6/特殊 NVFP4 head 等内部布局产生；Swift overlay 采用同名称、dtype、shape 的加载替换。Magnitude 的 qwen4exp，EQ types 10101…、magnitude.input_basis.version=1、kind=rht256、每 tensor F32 scale 与每行 FP16 scale 不满足现有接口。GGUF 容器格式兼容不意味着 tensor ABI 兼容，不能改后缀或枚举值就加载。源模型与 Swift overlay 不同（作者训练改变连续参数），叠 Swift 可能改变分布、破坏 QAD 配合；原版 EQ 先保持发布身份不混配。

| 模块 | 自有现状 | 以后迁移时的最小新增接口 | 必须验证 |
|---|---|---|---|
| 资产/格式 | IQ GGUF + BF16/q6等 | EQ tensor meta + block bytes + basis version；校验形状/scale 关联 | 非法 type/version/stride/截断拒绝，产品原模型路径完全不变 |
| 旋转 | 自有普通输入基底 | 显式 InputBasis::Rht256；每 tensor/role 固定变换；可共享同一原始输入的 gate/up | 不在 QSA/GDN 已存 state、残差或 Router 上偷换基底 |
| 解码 / GEMV | IQ grouped/MMA | 独立 trellis CPU oracle 与 CUDA 矩阵矩乘布局，兼容单 row/多 row | codebook、scale、负值符号、尾块、半精度路径 |
| MoE routing | IQ routed & grouped | 保持 stock Router 接收原状态；按权重元数据选 EQ expert matrix；route 记录 | top-k/权重/同 expert 多 slot、排序与 sum 正确 |
| 稠密 / mHC / GDN / QSA | Q6/BF16/NVFP4 混合 | 可先脱离生产逐层验证；完整目标再覆盖 EQ6、head 与非旋转的特殊张量 | SSM/conv、HC 多流、index、QSA K/V、每层输出 |
| MTP / DFlash | Q6 draft T3 / target tap | 上游草稿同目标 BF16 provenance，但 EQ4 draft ABI 新；只在一致目标 tap 下验证 | target tap [19,23,27,31,35] 层号与取样边界，commit 和 rollback |
| cache/session | FP8 QSA、VMM parking、分槽 verify | cache identity 包含目标/scale/adapter/draft 的 hash 及 basis/schema | 禁止把旧 GSQ-RCO KV/SSM prefix 注入 EQ target；档间缓存禁止共享 |

不能先把所有 EQ 解压成 BF16 再宣称“兼容+节省”，这会丧失主要收益。CPU 参考解码只用于小切片 oracle；生产需要压缩权重常驻 + 原地解码或可证明等价布局。本阶段不添加 XPU/Metal/Vulkan 等全平台支持。可将 RHT 特化以独立 feature 实验，默认禁用，未有收益即停。已固定版本可作为来源，代码复用范围由后续实现 Agent 对照 license/header 确认。

## 7. 统一实验合同、评价与任务级门槛

### 7.1 先固定环境和随机性

实验机为用户4090，只有用户批准的独立 GPU 窗口才执行；CPU 可以离线准备。记录所有 git/HF revision、binary SHA256、模型/草稿/overlay/量化表 sha256（manifest）、driver、CUDA toolkit、GPU clock/power/thermal、PCIe/link、CPU/RAM、OS和运行时实际 flags。每个 arm 启动前记录无旧进程占用且生产状态不变；在同实验窗口一项一项跑，顺序 ABBA/BAAB，重复时同一 seed/workload；不得通过生产接口抢占并发显存。生产无需为本次文档停机。

- tokenizer/vocab、聊天模板、工具 schema、max context、max_tokens、stop、系统提示、reasoning_effort、seed/temperature/top_p/top_k/presence_penalty 均固定。系统 token 数、工具序列、实际 token ids、版本标签记录，禁止默默打开/关闭 thinking、改变工具定义、缩短输出上限。
- greedy 固定 token 工作量，测计算路径；xhigh 照真实 Pi/Codex agent task 运行，输出长度自然变化，截断/超时/解析失败算失败。跨量化或跨引擎不要求 bitwise logits 相等；**同一个固定目标模型、同一个 runtime 的 spec/plain greedy**必须 token 一致（并排除模板差），采样采用明确验证规则和固定 seed 复现协议，不能以不同 sampling RNG 顺序的逐 token 差异来误判正确性。
- 质量组合：F2 192题归因复现 + 全新冻结 holdout（建议≥384，不以调参题作为最终声明），off 与 xhigh 分开；F2 depth、字符近名难度分层；LCB/AIME/GPQA 固定版本的同一题/seed，区分原作者规模和本地数据；55真实 agent task×5 仅作可比合同，另准备新 held-out，覆盖多轮工具、文本、代码、长上下文检索、失败/超时。严禁收集真实私密工具日志或上传其到外部。
- 性能矩阵如下。每一臂至少取得5次短/长固定回放，实际任务建议同 seed 3～5次（先根据 pilot 方差与 GPU 预算决定）；记录95% CI 和分布，不能只记录最好值。

| 维度 | 取值 |
|---|---|
| prompt length | 8K / 32K / 128K / 196–200K（含输出 reserve） |
| 冷/暖 | 冷 start、warm prefix、主会话恢复、双短子会话已park |
| decoder | plain greedy；原版/本地同目标 native draft；where feasible target-only |
| 流量形态 | C1短任务，主196K+子2×8K，主196K+子2×32K，多用户固定到达时间；闭环 worker replay 单独报告 |
| 输出预算 | fixed 256 / 512 tokens（performance）；任务自然完成（xhigh）；不删超时 |
| 指标 | prefill s、TTFT p50/p95、ITL/TBT、spec round accepted/committed、proposal/verify ms、decode ms/token、GPU wall/调用数、总吞吐、per-session公平性、queue/drop、GPU peak 与 process/allocator/resident、host RSS/SSD读量/PCIe bytes、任务正确与秒/成功 |

重复独立请求触发 rate 时钟采用固定 arrivals，而非仅“完成才发下一单”的闭环，以捕获排队；分别计 wall-clock 内所有任务（包含失败、重试、超时、排队）除成功数及模型 compute 时间，失败不可丢弃，per-success 统计不把失败耗时从分子删掉。对外 benchmark 的 median tok/s 和本地 token/s 只在相同 tokenization/工作量时对比。

### 7.2 决策阈值（提案，执行前在实验 manifest 冻结）

沿用台账 AGENTS.md 的实际必要门控优先，同时增加以下量化替换的实用要求。历史 A-class bitwise 优化不可用 B/C 量化的宽松标准替代。新配置质量不是 bit-exact 项，必须按项目真实2/真实3合同行为验证；固定 self baseline ratio 0.99–1.01 的历史检查要保存。

| Gate | PASS 建议门槛 | FAIL / INCONCLUSIVE |
|---|---|---|
| G0 资产和兼容 | 确认全部模型、档位、字节、哈希、license、SM89 native 路径；无未知 CPU fallback | 源码/权重 schema 不匹配，停止该配置 |
| G1 正确性 | 参考解码已知向量完全符合格式；FP32/FP16/GPU 对照满足从格式有限精度预注册的绝对/相对误差界；greedy spec/plain 同目标相等；zero crash/OOM/corrupt commit | 任一破坏回退，不能通过少量随机测试放行 |
| G2 Task quality | 真实同题 xhigh 成功率差的单侧95%下界 ≥−3pp（对重要 slice 单列，不以均分抵消）；工具语法/关键身份检索无新增系统性失败；off F2 单列 | 小样本只能 pilot，配对 CI 宽＝INCONCLUSIVE，不写“无显著差异即等效” |
| G3 端到端 | 作为性能换型，wall sec/success ratio 单侧95%上界 ≤0.90，且 p95 E2E ratio 上界≤1.03；总并发吞吐提升有同等质量和公平性 | 测吞吐快但任务慢/输出更长则不得替换 |
| G4 容量 | 200K 主+2×短子、最大 verify/restore/parking 尖峰无 OOM，留实测 allocator 安全预算；完整 pref/replay 不降上下文 | 若仍 offload 或需缩短容量，该臂只作其他 deployment profile |
| G5 工程 | 新内核在 ≥3% 可兑现端到端上界前不立项；实际整合达到 G2–4；已有路径无回归，selftest+fmt+tests+clippy按 repo gate | 新 backend 维护成本与收益不成比例则关闭 |

配对差按题/世界/seed cluster：同题多 rollout 不能独立当样本。若真实成功差为0，但 discordance10%，单侧 95% 非劣界 −3pp 的粗略正态数量级至少约301个独立配对（1.645²×.1/.03²），还需 power、聚类和多重比较调整；若要80% power，同条件约688，实际依据 pilot 方差，CI不足必须扩样或不做声明。F2 off 的 192 原题用于预先锁定基线，新 holdout 只验证，调参数据与最终评价严格隔离；深度3原净损失较集中，可以先作为训练/机制定位的假设，不能用它单独作为放行统计。

## 8. ME00：只读资产收据与实验准备（P0）

**目的**：消除错误模型、混档、旧 benchmark、配置失真；仅 CPU/文件工作。预计半天（视下载速度和上游构建而定，不承诺时长）。

**建议独立目录**（均为未来新文件，不声称当前已存在）：ledger/tools/q4/experiments/magnitude/manifest.json、asset_audit.py、compare_receipts.py、tests/test_asset_audit.py；不要修改生产的 env/preset。输出目录 ledger/tools/q4/results/q4_magnitude_<date>/。使用项目现有 runner、package/check_package 规则，路径以执行时实际 repo AGENTS 为准。

- [ ] 固定 repo/weight revisions 和 SHA，检查 Magnitude release 是否支持 SM89 + EQ。资产下载前做磁盘预算；只下载 EQ3+共享 PLE+草稿（质量阶段再添 EQ4），不装视觉；不使用未经审查的网络 install pipe。
- [ ] 从 HF metadata/分片 header 只读提取 architecture、全部 dtype/shape、tensor count、layout/offset、basis、row scale 数量与 hash；核对 ID/dim 和全文件 hash。读取小 header 足够，避免巨型权重在内存全展开。
- [ ] 写 tests：0.4B dflash 不被识别为主模型、declared EQ3 与 type bytes 不一致拒绝、unsupported basis version / 缺 scale / 重复或越界 offset / 截断块拒绝、未匹配档位的 MTP/draft/PLE 不默默混入。
- [ ] 按上游参考向量与字节布局建立 golden fixtures；记录模型卡作者自测声明与自己的 receipt 区别。
- [ ] 盘点本地生产 flags、启动权重 VMM 配置、历史 gate、taskbench fixture、F2 seeds，只保留必要不敏感元数据；记下实际服务状态和授权窗口，不调生产。

交付 asset_receipt.json + SHA256 清单 + 确认文件短表。任何 missing/truncated hash 或未知 ABI，NO_GO；加载验证未完成保持 WAIT。不要供应私有访问凭据或用户日志。

## 9. ME01：Magnitude 原版 SM89 smoke 与独立容量验收（P0）

**关键决策**：先以原生运行时证明可跑、性能是否值得，不做引擎 patch。该步需未来独立 GPU 实验授权。

- [ ] 用固定 release/源码构建可复现的原版 CLI；审查依赖、确认使用 CUDA SM89、native device—not 软件模拟；独立服务端口/临时配置、保持生产身份和数据不动。读取官方 [CLI 文档](https://docs.magnitude.dev/installation/cli-only) 校准命令/flags，拒绝假定参数。禁用自动外部联网或遥测如该版本支持，并检查实际 bind。
- [ ] 先 EQ3 + plain 8K，简单 math/copy/JSON/中文/工具格式任务各一组；同模型 warm/cold 固定 prompt，短生成256 token。记录实际专家/其它 tensor GPU residence、draft 是否加载、KV 实际精度、RHT basis、CPU/RAM/SSD走向和真实启动显存。
- [ ] 相同 EQ3 用作者 DFlash2 EQ4 282MB，根据实际 runtime 提供 width 8 路径（不是强行配置本地T3名义）。用同一 greedy prompt 比对 spec/plain，记录接受的 token、bonus、rejections、每轮 verify/propose 和上下文续接；失败不允许从失败样本里挑 pass。
- [ ] 逐升32K、128K、196–200K；分别 warm prefix，forced cold 与上下文边界。每次检查峰值、真实 admission、driver OOM、意外 fallback；接近限额停止增长，不以尝试 OOM 为目标。EQ4 只在启动和低上下文 smoke 通过后走同逻辑，当前状态池5GiB仅做估算。
- [ ] 模型双方相同 code context、no draft 时确认 tokenization/模板 output；日志列出元数据 + resident bytes，而不是仅 GPU 总量。若原版没支持“禁 draft”或“实际 context/effort 可控”，标该比较不可做，不能拿不同 workload 冒充。

交付与验收：smoke_receipt.jsonl、mem_timeline.csv、ABBA基线/候选初测。至少所有核心基本行为无 crash、DFlash greedy parity、若 EQ3 在目标上下文 fit 且任务质量有希望则进入 ME02；否则保留 CPU研究 ME03，停止新后端方向。无须此时移植。

## 10. ME02：真实 Qwen4 质量与速度 A/B（P0）

**目标**：证明 EQ3/EQ4 是不是比现有混合模型更好的 4090 本地 Agent。拆清不同编码、runtime、Swift、草稿、模板影响。

| 实验臂 | 目标配置 | 作用 |
|---|---|---|
| A | 实际生产 GSQ-RCO+Swift/Q6 等权重及生产 draft/flags | primary control |
| A0 | 同一 A 目标，关闭草稿且保留其余设置（若需解除依赖显式展开 preset） | plain 控制；上次 Ad 未成功启动，不能引用为已测 |
| A1 | 同一 A 目标，生产思考 xhigh / off 两个子臂 | F2 探索边界 |
| B3 | Magnitude EQ3 原版，无 draft / 自带 EQ4 draft | 测主候选，区分草稿影响 |
| B4 | Magnitude EQ4 原版，同上 | 质量上沿及容量代价 |
| B2 | Magnitude EQ2，只有研究容量目标且 pilot 不退化时 | 压缩极限，用于未来并发容量 |
| C（可选） | Magnitude 跑完全等效的 A 目标权重同 template/draft | 只有全张量/overlay/配置均匹配才可解释为 backend-only；否则另标不同模型 |
| R0（参考） | 本引擎历史 NVFP4专家基线，无 overlay/草稿 | 仅适合能装下的短场景和质量归因；不与200K换型混为一谈 |

步骤：
- [ ] 冻结 matched task ids、seed、判题、模板和超时边界；复核 192 F2 题源、深度3/5/8 与历史 R0/E/A，新增盲化近名替换 paired cases；把生成器/判分器先做正确性测试（oracle 使用真值，不使用被测模型做 judge）。
- [ ] 先跑小 pilot（如24–48配对，覆盖全部深度；真实 Agent 各类型3题）。EQ4/EQ3 对 R0 或 A 的 off/think 结果、输出长度分别报告；避免用一个 F2 slice 宣称普遍改善。
- [ ] 逐步扩大至全锁定 F2 192及新增 heldout，subject-level paired CI、exact McNemar；高难代码/工具正确性和多轮任务按第7节；本地原 xhigh 与作者 xhigh 的 prompt/tokenizer/source 差异明确标注。不要把其他引擎官方 100% 工具 check 当本地通过。
- [ ] 8K/32K/128K/200K fixed256+512，ABBA同卡重复；加 warm prefix、冷 TTFT 与实际 Pi/Codex 客户端独立到达。保存每 arm 每题完成/timeout/格式失败、完整 wall、model time、输入/输出、特殊 thinking、自动压缩触发、缓存命中、spec rounds。
- [ ] 比较 B3/B4 的真实每成功耗时、P95、能力、Peak、context admission；以用户日常 xhigh 为主。EQ3若更快且不退化，进入 ME04；EQ4若更准但显存过限，仅作为质量参考或短场景候选；EQ2额外容量只有在 G2 过关才进入 ME06。

交付：paired_results.parquet/jsonl、盲化评分表、质量差/CI、时延对照、硬件资源曲线、manifest。作为生产候选的硬门 G1–G4 全过；若只有质量更优而速度未满足 G3，记录质量修复线的价值，不将其包装成性能换型。

## 11. ME03：冻结 IQ3_S 离散编码的尺度质量修复（P0，独立路线）

### 11.1 研究假设和可落地边界

Magnitude 的 QAD 用冻结离散 trellis 码 + 独立连续参数来修复量化误差。我们不必先实现 EQ。当前 IQ3_S 的 codeword/sign/subscale 固定、block 级 d（FP16）仍能微调，保持 block 格式、原有 kernels、字节数和 GPU ABI ；最终用重新生成的 GGUF 产物验证。此方向与既有 Refract route-conditioned scale proposal 合并，同一次对照保留全部原始臂和归因，避免重复开题。

固定某 IQ3_S block 解码的标准向量 u（不含全局 block d），原始目标 BF16 向量 w。在给定输入激活的二阶矩 H = E[x xᵀ] 下，预激活输出误差为 E(d) = (w−du)ᵀ H (w−du)。若 a = uᵀ H u >0 且均有限，b = uᵀH w，非负尺度合法域下 d* = max(0,b/a)。这是理想连续尺度最优点，**不是经验上的模型级最优**，也不能用对原量化权重反解的 w 作为真实教师。对每个 block，本地合法 d 是有限 FP16；按真实 decoder 在 d* 的上下邻接合法 FP16 和原 d 中评估实际误差，选择不劣于原 d 的值，零、非有限、异常或支持不足留下旧尺度。若 H 为 PSD，理想目标对 d 为凸二次，但真实 CUDA 解码舍入/饱和及耦合可能破坏简单排序，需真实 decoder 再验证。禁止直接写超范围 FP16、NaN 或负 d。

第一阶段使用 diagonal H（按输入通道二阶矩）减少内存/计算，忽略跨 block 协方差；下一阶段仅对小规模 evidence block 尝试 block H 或跨块残差坐标下降，不能直接把局部 E(d) 下降当作自由生成收益。对于 MoE gate/up 与 down，route 条件不同：gate/up 统计实际该专家所接的 activation；down 统计真实 quantized gate/up 后的 SwiGLU activation，分开标记，不用全局输入统计代替。每 token 的 top-k expert incidence 与 gated 概率是不同统计；先用归一化条件二阶矩，再实验是否概率加权，不偷偷改变目的函数。

现有每层 gate/up 共享 dtype、down 独立的限制意味着逐 expert 提升格式需要新 ABI；ME03只改原合法尺度，不扩大每 tensor 实际格式。Magnitude 带每行额外 FP16 scale 与 tensor F32 scale，本引擎现有 IQ 格式没有该外置尺度；先使用已有 block scale，不添加新元数据或每 row 运算。健康路由/Norm修改属于后续独立臂，而不是第一次实验。

### 11.2 最小执行和数据隔离

建议使用 ledger/tools/q4/experiments/magnitude/scale_refit/{collect.py,iq_scale_oracle.py,fit.py,patch_gguf.py,eval.py}（拟新增；执行时对齐现有量化工具，不复制 Refract 实验目录）及 tests/test_iq_refit.py。输出模型放独立实验路径，不覆盖任何原始 GGUF 文件。BF16 原权重需要与当前 base/overlay provenance 完全对应；若可读原始 shard 不充足，仅做已获许可的目标层，禁止凭量化误差猜缺失 donor。先核对历史 quant-migration 审查中的 L0/1/2/39 BF16 donor 是否实际存在；早期格式选择和高 MSE 只是假设，不代表 F2 因果。

- [ ] ME03a: CPU oracle。逐个 block 校验当前 ggml/astral IQ3_S decoder 真实 block layout、d 字节范围和端序；用已知向量、零激活、zero denominator、负 b、非有限输入、溢出、极小/最大 scale 模拟。遍历少量合法 FP16 d 的小例子验证候选；在真 decoder 下不劣才替换，tie 保留原 bit。测试 patch 改动掩码：除允许的尺度 byte 外其他字节 bit-identical，文件长度及 tensor metadata 不变。
- [ ] ME03b: 先记录 F2 错误的 expert activation/route hist、teacher-forced prefix 和预测 token。记录正确答案 token 的 logprob/margin、第一处分叉位置，定位问题层或专家；更换局部专家权重时保持 Swift、dense、KV、template、草稿等其它身份不变。先用实际同一 prompt 的 teacher-forced 序列，禁止直接使用 holdout 正确答案训练。优先按低支持、高误差、深度3近名错题的机制证据抽样，但最后必须控制随机层/随机专家。
- [ ] ME03c: Calibration train 与盲验证拆分。训练用重新生成的近名表、代码、工具、中文与长文本（不输入真实用户数据），不同 seed/name/template/family；记 tokenizer token 数、层/route 计数；多数 top-k 频率尾重，分层统计 support。参考 Refract min support=64/route 的先验可做 pilot；8 of 256 的平均 support64 至少2048 tokens/layer，但真实不均匀。以实际 count 和有效样本量控制；局部/全局矩混合比例先定 .75/.25，可从 train/validation 选择 .25/.5/.75 但禁止 holdout 选择。
- [ ] ME03d: 按下表生成实验臂；选择一小组确证存在可修复的专家/层，先1层或少量 experts，扩到 S3 在前一 gate通过后，避免重训35B。记录 d 变动直方图、FP16舍入、支持低的回退比例、真实 activation MSE/logits。
- [ ] ME03e: 只替换改过 scale 的 GGUF，保持所有模型其他 tensor hash 相同、dtype/尺寸一致、load flags 不变。模型身份加 checksum，清空旧目标的 prefix/parked KV（仅实验会话）。跑 CPU格式验证、GPU fixed replay、F2 及真实任务；改动数值后按 B/C class 门槛，不要求与旧模型输出 bit-identical，也不能因为正确率提高就省略 GDN/QSA/长上下文及 spec parity。
- [ ] ME03f: 如果 freeze-scale 有收益，下一阶段才考虑少量连续参数 QAD（如 per-layer/expert norms/router，新增参数必须统计显存与使用路径），需要 teacher scoring 真实自己生成轨迹的补充对照。单纯做 offline fitting 是 PTQ calibration，不等同复现作者联合 QAD。不要直接上全模型 4-tier 蒸馏；训练资源超出单4090时停在 CPU/分层校准和小样本，单列后续授权需求。

| 臂 | 意图 | 控制 |
|---|---|---|
| S0 | 原始混合专家、原 d | 基线 |
| S1 | frozen codes，全局 H 对角尺度 refit | 量化尺度校准主效应 |
| S2 | 同 codes、同 layer/expert、route-conditioned H | S2−S1 是条件统计增益 |
| S3 | S2，指定支持规则和混合系数；扩大确证层 | 先验实验，不挑 holdout |
| Sneg | 同数量/频率匹配的随机层/专家或 shuffled route assignment | 测随机改动、统计强弱和选择偏差 |
| R0-local（可选） | 同一少量敏感层恢复对应 NVFP4/BF16（容量允许） | 测局部修复 oracle 上限，不当最终方案 |
| S4（后续） | 单独少量连续 router/norm 或行尺度设计 | 与 S2 固定码比较，不与多个改动叠加 |

**统计门**：先证实格式不变和 calibration loss 单调不劣，然后在未见 F2 paired off 上较 S0 至少恢复例如≥5pp（192题约10题，最终样本看 CI）且单侧95%配对下界>0，关键任务 xhigh NI −3pp、工具正确性无退化、显存格式 byte count 不变、fixed compute 0.99–1.01 或原 repo 门。5pp 目标基于历史7.29pp差距，仅建议，需预注册；未过不能无限搜索直到通过。若只 MSE/KL 降低但真实任务不恢复，报告 NO_GO；停，不开展 QAD 后续。

**回报**：直接节约重换后端的工程，且可能避免恢复全 NVFP4 专家所需约4.7 GiB。但不能承诺去掉量化损失、提高速度或达到 BF16 质量；实际收益必须靠 ME03e。原始权重 hash 保留，环境恢复使用 S0，实验模型独立。

## 12. ME04：RHT256/Trellis CPU oracle 与 SM89 可迁移核（P1，条件开启）

开启条件：ME02 证明 EQ 真实任务/质量具有足够优势，或 ME03 明确无法用当前格式获得相同质量且 EQ 候选满足相应质量门。

**设计范围**：独立小库/bench；不改变现有 Gemv backend 的默认模型或任何生产宏。不试图先加载全 35B。只验证压缩 block→row scale→计算闭环以及 RHT 的一致性。候选源码可基于 Apache2 上游（固定参考、保留 LICENSE/NOTICE）或独立实现 CPU oracle。

拟接口（新模块名称供执行者确定，优先复用现有 kernels-src 结构）：Rust/Python CPU 函数 decode_eq_block(type, bytes, codebook, tensor_scale, row_scale)->256 floats，rht256(input, basis_id, role, layer, block)->256 floats；CUDA 实验内核 eq_gemv/multirow、rht staging fused-input。future feature flag ASTRAL_EXP_EQ_CODEC=0/1 和 ASTRAL_EXP_EQ_FUSED_RHT=0/1（拟新增，现未支持）；默认0，不将新格式误选进原分支。

- [ ] 先基于上游已知 EQ1/2/3/4/6 测试向量复现 oracle。测试 35/68/101/134/197 严格 block size、边界初态/码表、符号、输出范围、EQ6残差和 per row scale，非法 type、未知 scale/stride 必须报错；用独立 decoder 对同文件切片复核。
- [ ] 单元测试 RHT：给定 basis 元数据与实际 seed/固定 mask 验证源码版本；单位矩阵/随机向量/极端浮点/数值溢出测试，在 FP64 验证 RᵀR≈I、参考 x·W 与同时旋转后内积一致，在 FP32/FP16 与 upstream CPU oracle 比较，禁止拿未旋转权重跑旋转激活；padding/块编号、lane 顺序、最后一行规则有明确误差门。
- [ ] 选择真实 Qwen4 的 routed gate/up/down、shared FFN、GDN/QSA、readout 等 representative shape，记录源权重和 GPU kernel 形状。B=1、B=2/4/8 以及项目真实 prefill chunk；专家 top8 多 slot 同 expert、稀疏路由、多组32位遮罩。独立 GPU 窗口按相同 input/weight/dtype CPU reference A/B；比较 current IQ grouped 作为资源指标（输出数值不同不能跨模型 bitwise）。
- [ ] 3路微基准：X0 compressed EQ解码+独立 RHT 比正确解码的 reference；X1 compressed EQ+融合 RHT，与 X0 用相同权重/数学；X2 本地 IQ/DP4A/MMA 在同形状 same workload 作为当前性能参照，区别编码影响。测 fused overhead、实际 dram bytes、occupancy/reg/spill（ncu权限不足则用 ptxas -v、可用的 CUDA events/CUPTI）、workspace。优先一个 warp 256元素 RHT 的寄存器复用，而非扩大 warp 数或创建新 persistent graph。
- [ ] 检查 SM89 编译 targets 及实际 SASS，禁止偷偷仿真或靠 SM120 专属 FP4 instructions；只用于被测 EQ矩阵。确认 paired/unpaired trellis KStage 对 B变化的 occupancy seam。不要靠转换整模型成 BF16做成绩。
- [ ] 代入实测占比 s 和新旧该算子时间比 r 来做 Amdahl：T_new/T_old=1−s+s·r；端到端节省 s(1−r)；需用无 profiler 固定工作量确认；例如该块占10%、快1.5倍时仅3.33%整体（假设其它不变）。对真实200K spec 中 verify/propose 另算，不把解码速率等于吞吐；r 可能大于1，必须允许失败。

**验收**：全部 oracle 对照 + 多 row/tails 正确、无超大 scratch/SPILL 退化、有效 DRAM量/延时有证据且 full model 可兑现≥3%净收益，或 EQ质量已证明值得兼容且性能模型可过 G3。否则只保留 RHT/格式 oracle 和研究结论，不迁移。

## 13. ME05：受控全目标 EQ 兼容（P1，升级门）

ME02 质量/端到端和值得接入、ME04 oracle与微核同时通过才启动。不要因一条 kernel 快而重构所有 Qwen4 模块。优先测试将上游的整个已验证原生目标交付为独立运行时候选是否足以满足 API 与 session 合同；如果原版已经在 A/B 达成目标，是否移植要额外考虑维护成本。任何源码变更都在独立 worktree、分阶段 review 和小 commit；禁止更改当前主生产 flags。

- [ ] 新 loader: 严格识别 qwen4exp 版本并逐 tensor map；维持现有旧格式 fail-before-allocation，支持 scale shape 对应；存储压缩 block 与 scales，不展开整个模型。新目标档的模型 ID 明确、完整 cache identity 包含目标、basis、overlay、draft、KV schema、tokenizer hash。测试 swap EQ3/EQ4 时不命中旧目标KV，即使嵌套码相同。
- [ ] 层输出验证：同一目标小块对 upstream model runtime，按 layer/role 输入旋转、专家路由 logits/top8、HC 投影/残差、QSA index/KV、GDN recurrence/conv、LM head logits、MTP 独立输出对比。同 teacher-forced prefix 逐步扩大 1/8/128/8K，记录最大/RMS/相对误差及首次 divergence；实际有限精度 pre-registered gate（FP32 reference 小误差；累积模型差异以 token/logit/真实2/3质量规则处理）。
- [ ] 先完整 EQ3 plain（不加载视觉、保持发布资产无 Swift mix），目标 logits/greedy decode 与已通过 ME01 的 upstream 对比；不直接从单个专家 loader 跳到全模型 speed demo。prefill、decode和重入 session 的全部数学路径都必须具备；输入旋转只针对元数据需要的 projection，而 state buffer 保持各自的正确 layout/语义。
- [ ] EQ3 + Magnitude EQ4 draft（或者按经过验证的同目标 ABI 外置原本 Q6 drafter）分别测。上游五个 target feature tap [19,23,27,31,35] 与本地对 layer index/NextAttnInput 定义的差异逐项对齐，同时核对 vocab selector Q8_0/shape、K/V 的 scale、草稿 fork/verify/accept/reject/rollback / lazy commit settle；不要因名称同叫 DFlash2 就共享 draft 状态。spec/plain 同目标合法输出对照独立，采样分布/边界遵循本地真实合同。
- [ ] 复用本引擎 QSA FP8、VMM parking、真实 HTTP Chat/Responses、工具/xhigh、prompt cache、session scheduler；测试冷启动、prefix hit、park/restore、context truncate/rejection、cancel、overlong/auto-compaction、两个子 session 独立、8/32/128/200K。Response strict schema 拒绝行为必须保持，不能未经实现声明支持。
- [ ] 走 G1–G5 + fmt / repo tests / clippy / GPU selftest / package manifest + check_package（具体命令阅读 ledger AGENTS 与 CI，不盲跑旧脚本）；独立 reviewer 审计错误处理、缓存身份、dtype 和显存，不损坏已有 production。A-class 未开启 feature 的 bitwise replay 同原版，B/C 量化需真实任务验收。
- [ ] 只有用户单独允许部署且实际任务质量、速度、资源与回退同时过门才申请切换。部署前形成启动命令/构建 hash/权重 SHA/当前服务状态及已知回退命令。原默认模型保留，不改生产权重、配置文件和版本号；实验端口停止即可回退原状。未通过任何 gate 立即停止该臂。

预计工程规模取决于 EQ3 是否需全套 nonexpert 和 head/draft 适配，以及现有 graph/grid ABI 复用程度。独立 codec/loader + fixed shape microbench 是数天级研究，完整 target + multi-row/cuda graph + draft/session/API 合同则可能是多周级工程；不能把前者的时间当后者交付承诺。若口径无法兑现，优先拿 ME03 的轻量质量修复做成果。

## 14. ME06：容量收益与主会话＋两个子代理（P1）

用户的核心痛点是真实 Agent 并发，而不是显卡必须保留固定4GiB空闲。新量化仅在容量是限制因素时改善 admission，在专家/权重读取已饱和时不会自动提高吞吐。若 ME02 的单路质量未过，不得因容量改善把该模型作为部署候选。

### 14.1 预注册请求轨迹

- 主 session 长度196K（保证剩余输出预算，记录实际 tokenizer）+ 每个子 session 8K/32K 两档。主先建立状态；两个子 request 分别在固定 wall-clock 到达，例如主稳定解码后第2秒、第3秒；不等待彼此完成。短输出256/512 固定和真实 Agent session 两组。
- A：生产默认可用的 FIFO/parking/跨槽verify策略（按实际版本，不能笼统称全部串行），B3：EQ3 原版，B4：EQ4 原版；B2只在通过 quality 时加入。各自 native scheduler 路径，若一个不能配置同等并发/同等模板则标差异，不宣称纯量化收益。
- 同一个本地 target/runtime 做 scheduler A/B 是第二类消融：C1基线，C2/C3a≤8，prefill chunk size/available slots 和 draft width 分开，禁止把原已 NO_GO 的宽9–16重复实验当新技术。若 B3 有更大可用 pool，可增 pool，但实际 admission、尾 latency 和公平性先验一致。
- 拟检查组：两 short 子各≤8192 / 32768、不同 prefix；每组独立冷/暖，主中断恢复、小子退出、大子重入，过期/淘汰、双子 cancel，长上下文 verify max rows。连续生成/单请求保持 baseline 验证；state owner、KV/generation、logical positions 保持隔离且实际恢复输出合法。

- [ ] 先只读/模拟 admission：按实际测得 P4/P3/P2 fixed/state/per-block数据，以峰值窗口 max(memory(charge)) 而非平均值，结合状态池、tail、park copies、graph工作区建立每个 arm 的 capacity oracle。
- [ ] 运行独立固定到达轨迹，记录每请求 enqueue/admission/prefill/first-token/finish、实际 GPU 队列、公平性、恢复字节及时长。统计 total success throughput、主 session p95 ITL/TBT、p95恢复时间、小 session 完成尾、reject/eviction、peak VRAM、host/SSD读量。
- [ ] 同一实际目标相同输入的不中断 vs 中断/重新续写做 greedy 一致性（包含 cancel/reject 边界），xhigh真实任务输出/安全和错误；不能把量化跨目标不同输出误判为 scheduler corruption。
- [ ] 若新显存供给明显增加合格 slot，评估真实任务 seconds/success；若码本计算/解码成为主瓶颈，容量增加但主会话延迟/每任务耗时不改善，不启用更重并发。
- [ ] 对短会话、主200K、强工具请求分别设 quota/safety reserve，通过 G2–4；提议主会话恢复 p95 不高于旧版实际同期1.03倍，聚合吞吐至少提高20%（需同一队列到达率及任务质量）或主+2子的 p95总完成时间显著降低。历史停车73–83ms是早期196K恢复测量，不当最新版比较门槛的实测值。G3 的全任务成功耗时门仍保留。

ME06 输出独立 traces、capacity 对账、P95/CDF、原始失败记录和推荐 admission 配置；任何切换由用户审批，不在此文档执行。

## 15. ME07：弹性位宽、QAD 与 Inkling 技术储备（P2）

只有证据达到相应门槛才开研究，且不干扰当前 Qwen4/C32 计划。

**A. 多档位/分层精度。** EQ3/EQ4 编码平面可共享一部分物理信息，但每档具有独立校准参数，不能将 EQ4 的最后平面按需移除后仍宣称 EQ3 质量。若未来发布可验证的单资产/分层模式，先做 CPU格式检查：prefix code bytes 是否逐块一致，独立 scale/norm/router 配置与合法组合，逐档输出 oracle；然后测 layer-level residency/读量与 QAD 匹配优化。按档拆层会引入不同权重/路由和缓存身份，不允许同 session 中随意切档后复用旧 KV。冻结档位每 session，切换必须新 cache identity 与重建可验证历史；如果是同一请求内动态精度，须作为专门训练与语义改造而非不改变输出的优化。

**B. 冻结码 + 轻量蒸馏。** ME03 若达到质量和容量门，使用短真实轨迹/小教师信号进一步试验。训练四档相同代码、数据、温度、更新预算的 loss 对比，每档独立 scale；不直接训练全模型。控制 RHT only、Trellis only、QAD only（可行才做，其他组合因 ABI不兼容不强制）；保留 OOD/词表、工具和近名挑战集。 on-policy 训练须从学生自己产生的轨迹上由教师评分，不能把教师序列监督误称 on-policy。35B BF16教师超单4090显存，先重用授权的冻结参考 logits（完整尾部分桶或记录概率质量）、小模型/局部层 offline，并核算资源；若需要多卡/云训练，独立审批。用户已停止 Colab G4，不自动重试或启动。

**C. 与 Inkling 原生循环的关联。** 本地 C32 是固定 R3→R2 控制器 28.42M 参数移植，量化研究是不同问题。既有 LoopQuant A100 fake activation H128+pass1保护显示不同 pass 敏感，不证明 SM89 实际低精 weights 或 RHT256 更优。可重用 ME04 CPU oracle 和固定码校准，将 H 分 pass 统计；同一 shared expert 的 d 在不同 pass 必须共享，所以 H_total = Σ α_p H_p（固定可解释 α，按 actual pass 分布/质量目标预注册）。对 native R1/R2/R3 比较每 pass MSE/KL、门控输出和多步任务；先固定 topology，再讨论与 C32 组合；禁止把 Qwen4 的 EQ模型当作 Inkling 训练权重。若出现不同 pass 的质量冲突，在相同编码/显存约束下优先混合统计或保留敏感层精度，不能擅自改变循环次数或 KV writer/reader。作者没有发布 Inkling-specific EQ QAD 证明；仅作储备。

## 16. 工作分解、验收包和回退

建议路线图：ME00 → ME01 → ME02 （设备可用且经批准）；与 ME00/ME01 并行进行 ME03a–c 的 CPU准备，待允许 GPU 后 ME03d–e 单独测；ME04/ME05 按 gate 条件顺序执行，ME06 仅合格档；ME07 暂存。任何阶段 FAIL/INCONCLUSIVE 记录在本研究目录，不改生产状态、不回填为 PASS。

| 任务 | 估计成本（工程计划，不含资源等待） | 依赖 | 直接交付物 |
|---|---|---|---|
| ME00 | 0.5–1 天 CPU/下载准备 | 无 | 资产/配置 manifest、type/oracle tests |
| ME01 | 独立 GPU 窗口约2–4小时初筛，视构建/下载 | ME00，用户授权 | 原版 GPU/容量 smoke、弱门性能 |
| ME02 | 1–3个实验窗口，真实任务规模扩样按预算 | ME01 | matched task scores/CI、性能和内存对比 |
| ME03 | CPU pilot 1–2天；GPU验证按窗口，训练仅小修复 | donor、F2/runner、CPU校准 | 同字节 scale候选+配对质量报告 |
| ME04 | 2–5天初核 | ME02正证据、ME00 oracle | 单层 kernel/性能与正确性收据 |
| ME05 | 多阶段，可能数周 | ME02–04关键门 | 独立实验 backend/模型ID 与完整验收 |
| ME06 | 1–2个独立实验窗口 | G2 合格模型、实际容量模型 | 主+双子 p95/吞吐/排队/显存 |
| ME07 | 技术储备，未立项 | 上述实验证据、独立训练资源 | 研究假说/要件，不开生产路径 |

**最小交付结构（未来路径，按项目 AGENTS 实际规则调整，不编辑当前台账）：**

- manifest.json：trial_id、arm、目标/草稿/overlay/PLE checksum、GGUF dtype list/size/basis, git/hf revision；host/GPU/driver/build/env、template、sampling、source、test_set_id、seed/timeout、flags、task arrival schedule。
- asset_receipt.json、oracle_report.json：CPU/vector测试结果；EQ解析、校准候选码不变、合法尺度 mask/精度；硬件是否 SM89 路径。
- results.jsonl/parquet：case_id、world/cluster、arm/run_id、seed、success、first_bad_token/error_type、timeout、wall/queue/prefill/model/proposal/verify、in/out/context/prompt_hit、committed/round/accept、peak/RSS/SSD/PCIe、context actual/flags/thermal。
- aggregate.md 与 paired_ci.csv：预注册的 G0–5、原始对照、含失败的统计、分层、性能与资源曲线，区分作者数字和本机实测。
- negative_results.md：未投资/不适用/收益不足、scope、commit、why、重开条件；相关旧实验（L3/C3b/Refract/F2）引用不再重跑。
- README.md：复现步骤、命令来自实际版本 help/AGENTS、实验授权/隔离方式、版本回退、模型接入/限制；人工验证与代码审查签字。
- package manifest/check_package，按项目现有规范提交独立实验分支，PR 审阅和 CI，生产合并另行决定。

**全局风险检查与具体测试归属**

| 风险 | 对应 |
|---|---|
| 0.4B 资产/4档混淆、自定义 GGUF layout、scale缺失/版本错误 | ME00 asset audit, ME04 known vectors |
| RHT 错误符号/role/布局导致前几层错误；RHT后未对应权重或双旋转 | ME04 CPU/SM89 oracle；ME05 per-layer tap |
| 同一个 draft/旧 KV 被错误用于 EQ3/4，park/verify 回滚破坏 | ME05 identity, greedy parity；ME06 不间断vs重入 |
| 量化质量微降伴随更长思考/工具错误；F2只测训练种子 | ME02/03 盲验证 xhigh/off、pair CI、timeout |
| 数据泄漏、调参数之后重用 holdout | ME02/03 冻结 manifest、训练/验证/确认分割 |
| 单次 tok/s 利好但 P95、seconds/success恶化；上下文缩水或 SSD fallback | ME01/02/06 实际上下文/资源/到达时间、G3/G4 |
| 下载占磁盘、GPU OOM、驱动/生产状态变化 | ME00/01/06 资源预检、隔离窗口、每臂退出检查 |
| 旧 flag/cache 路径被新类型污染、许可证或第三方训练素材权限不清 | ME04/05 feature default off、license receipt、旧路径 G1/G5 |

回滚机制：原权重原二进制原启动配置只读，包括原 hash；实验使用独立模型文件、缓存 namespace、服务端口、工作树。出现 OOM、上下文不满足、错误/质量门失败、CUDA不支持或非预期内存/温度时停止该实验臂并释放本臂资源，不自动重启或停止生产。若以后明确授权切换，先创建原版本回滚回执，经用户确认后执行；失败按该回执恢复原版本并通过服务健康与原工作负载检查。实验未合并时不必用 git reset 工程目录，不删用户未提交内容。所有被拒方案保持可追溯，禁止重标为通过。

## 17. 最终立项标准与我的建议

从决策价值看，优先投入三项：第一，短 GPU 窗口运行 Magnitude 原版 EQ3/EQ4 匹配本机任务，证明新量化是否实际修复 v518 的近名缺陷；第二，独立开展 ME03 的 frozen-code scale refit（它不需要更换 IQ 内核、也是实际解决问题的低维护成本路线），优先从 CPU oracle 和现有路由归因开始；第三，只有 EQ 在真实 xhigh 质量与长上下文性能双门通过，才考虑将 RHT/Trellis 源码作为 SM89 专项迁移。

EQ3 是目前最值得测试的外部完整档位，因为在作者数据上它保留大部分质量，又比 EQ4 少约3.87GiB 主文件；但并不证明相对目前 GSQ-RCO 更省显存，必须实测。EQ4 是精度上沿，不等于200K多会话可装下。EQ2 可作为质量合格后的容量档，不是替代高质量主 Agent 的默认建议。

**探索成功不要求一定替换生产。** 若 ME03 能在相同权重占用和现有 kernel 下恢复质量，已经是明确收益；若 EQ3 实现更好的每成功任务耗时且不损害200K主+2子，则值得更深入兼容；若只是原版 benchmark 好看，记录边界，停在独立技术储备。不改变已经完成的工作计划。

## 18. 参考链接与事实追踪

- [模型原始 README 固定版本](https://huggingface.co/magnitudedev/Qwen4-35B-A3B-Magnitude/blob/b4cfb3cf22711821c17ac72e336adafa63b1277a/README.md)：资产、格式、QAD、任务表和 fidelity 的作者声明。
- [HF 文件清单](https://huggingface.co/magnitudedev/Qwen4-35B-A3B-Magnitude/tree/b4cfb3cf22711821c17ac72e336adafa63b1277a) 和 [模型 API](https://huggingface.co/api/models/magnitudedev/Qwen4-35B-A3B-Magnitude)：0.4B 预览与真实目标区分依据。
- [Magnitude Benchmarks](https://magnitude.dev/benchmarks)：旧 NVFP4 测量和 methodological limits；不能算作 EQ。
- [发布者关于 Elastic 的 X](https://x.com/tomgreenwald/status/2136535383135436929)：4090 对 Unsloth 的作者 speed claim，非独立验证。
- [Magnitude 核心源码](https://github.com/magnitudedev/magnitude/tree/8b6591442db6e67d87e57b5a942e85048f3dd058)，[实现变更](https://github.com/magnitudedev/magnitude/commit/981173dcd2a89fc7d6c4723b0640b2632fb02bd1)，[CUDA RHT](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/kernels/cuda/lib/core/rht.cuh)，[routed decode](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/kernels/cuda/lib/routed/decode.cuh)，[CPU GGUF reference](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/tests/support/gguf_reference.py)。
- [本地 weights.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/weights.rs)，[本地台账 changelog](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/CHANGELOG.md)，[F2 归因](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md)，[真实任务基线](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_taskbench_20261225/README.md)。
- [历史量化迁移评审](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/research/20261208/quant-migration-review.md)：BF16 donor/早期专家量化误差，仅作候选层参考。
- [Refract 固定版本路由校准源码](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/convert.zig#L3456-L3587)：与 ME03 共用基础设施的参考，不另外重复开题。

本文所有新实验是候选方案，并未执行、未得新 GPU 测量。执行时须刷新证据版本、遵循仓库约束和用户授权。
