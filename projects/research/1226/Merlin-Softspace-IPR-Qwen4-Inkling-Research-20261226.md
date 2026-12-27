# Merlin / Aquarius Lab 专项调研：Softspace、Hyperfactored IPR 与 Qwen4-1T-Shadow

**2026-12-26｜RTX 4090 / SM89｜主线：Qwen4-35B-A3B 与 Inkling-2-Mini**

本报告覆盖用户指定推文的全部六个外链。分别由三位 Astra 6.2 Max 子代理审计运行时、模型资产与 IPR 理论/实现，再核对原始源码、回执、Zenodo 记录和本地项目最新台账。只读研究：没有下载大模型、运行第三方二进制、修改生产代码或占用 4090。所有性能数字除标注本项目历史实测外，均是作者发布的结果或本报告的算术推导，不是独立复现实测。

## 0. 决策摘要

**我的判断：这不是已经解决万亿 token Transformer 上下文的技术。其中真正有实际价值的是，将可寻址的外部记忆、有限显存的活跃 KV、CPU/GPU MoE 权重分层、以及极少量可训练权重与离线验证组合在一起。最值得你立即评估的是其中公开的 LoRA 适配器、离线可重放样本调度和容量测试方法。**

推文的三组宣传数字来自**不同试验、不同资产和不同计时口径**：

| 推文声称 | 实际证据 | 对你的意义 |
|---|---|---|
| 1 万亿 token，56.88 MiB KV | 固定 GPU 工作集；普通 CUDA 页表实际上支持约1M；1T 是 sparse mmap 文本地址域，远位置原样植入并检索 | 不是 1T 原生注意力或 1T 端到端模型能力，不能替换目前原生 QSA |
| 3070 70.95 tok/s | Q4_0 CPU/GPU 混合 B4 冷回合聚合，B1 spec4 热37.55、冷27.21 | 不是单路速度，也不是 shadow 的 E8V 权重 |
| 95.83%（23/24）SWE | 11/12 自建 SWE 类 + 12/12 terminal 类；多候选用同一24题竞争后获得23/24 | 不是官方 SWE-bench 95.83%，但适配器有可独立验证的信号 |
| 0-RAM / 1e15 地址 / 108B checkpoint | 可枚举样本 ID 的可逆调度，游标和配置；不用全量洗牌数组 | 对 C32 数据分片和重放有用，不是无损恢复未知历史 |
| 2.8T Kimi 在8GB | 作者报告权重折叠、固态存储、连续周期验证；与完整原生模型推理须分开 | 暂无可据以决定本机部署的同模型质量证据 |

**推荐顺序：**

- P0：只取公开的约26 MiB LoRA，先检查张量/目标模块与原生 Qwen4 身份，建立独立小样本质量测试；有实际收益才与 GSQ-RCO 混合量化结合。
- P0：把 1M 的真实连续 prefill、稀疏地址查询、重复/拷贝页、随机不可压缩文本的检索分为四种独立验收，补充你已有 HKV/LastKV/KVBits 计划，避免将地址空间当成模型能力。
- P1：针对将来 DeepSeek/Hy4.1/NemoChonk 等超显存 MoE，评估 CPU/GPU 专家分区以及页缓存策略；当前 Qwen4 专家已经全驻显存，不为迁入迁出专门重做。
- P1：将稀疏增量状态/可重放正确性与已存在 P1 cache ownership、TLA+、C32 机制实验对齐，只有新反例或收益才新增实现。

## 1. 六个来源、版本与证据等级

通过对帖子 ID 执行 GET 请求读取公开推文的正文及 URL facets。原文北京时间 2026-12-26 04:19:11 发出（UTC 12-25 20:19:11），正文明确包括以下六项；该条帖还附一张图，本报告以正文、实际链接以及源代码/回执为核查依据。没有单独的 X article 长正文。

[原始 X 帖](https://x.com/merlin_numa/status/2136557389037949166) · [公开帖子镜像 JSON](https://api.fxtwitter.com/2/status/2136557389037949166)

| # | 来源 | 固定版本 | 角色 |
|---|---|---|---|
| 1 | [Shadow 模型与 runtime](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/tree/015795ea608e3f35e0ff18d98f7a672fa0daae8a) | 015795ea608e3f35e0ff18d98f7a672fa0daae8a | 16.953 GiB E8V 打包权重、LoRA、源码与本地回执 |
| 2 | [Softspace-local-ai GitHub](https://github.com/libdense/softspace-local-ai/tree/aafe58793d76bbd1747a5fe1aaf924da9b722cce) | aafe58793d76bbd1747a5fe1aaf924da9b722cce | Qwen4/Jolt、DeepSeek/Jolt、Kimi/Jolt+Pulsar、IPR coprocessor |
| 3 | [Softspace Zenodo DOI](https://doi.org/10.5281/zenodo.25550206) | v1.0.0，2026-12-23 | 8页技术 monograph 与源代码归档，软件说明 |
| 4 | [Softspace-1T HF](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t/tree/7dfd41a4751e29298027e4ed95617894cbff82ad) | 7dfd41a4751e29298027e4ed95617894cbff82ad | 运行时及若干小型独立 vault、Q4_0 性能回执；不是自包含权重模型 |
| 5 | [Hyperfactored IPR GitHub](https://github.com/libdense/hyperfactored-ipr/tree/ecf6b51082ae6822ab93297bc664af59eba14af9) | ecf6b51082ae6822ab93297bc664af59eba14af9 | virtual addressing、weighted sampling、结构化搜索、状态回滚及形式化验证 |
| 6 | [Hyperfactor IPR Zenodo DOI](https://doi.org/10.5281/zenodo.25549668) | v1.0.1，2026-12-23 | 24页 monograph 与源码归档，软件说明 |

本次读取时 GitHub main 已有后续 Wave D04（shared flow field）提交，所以不要把最新 main 的微基准归入12月23日 Zenodo 快照。Zenodo 两记录的元数据都是 *Software documentation*，开源许可 Apache-2.0，作者同为 Aquarius Lab / Merlin Numa。DOI 给出可固定版本与来源，并不是同行评议或独立复验。模型仓库 card 同为 Apache-2.0，原底座/PLE 权重及训练数据许可仍需分别核对。读取的 [Shadow API 元数据](https://huggingface.co/api/models/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow?blobs=true) 与 [原 1T API](https://huggingface.co/api/models/merlin-numa/qwen4-35b-a3b-softspace-1t?blobs=true) 为上述 revision。

本文证据等级：
- E1：源码逻辑、配置、文件清单及其可明确复算的结构；
- E2：作者 JSON 原始回执（不等于独立验证）；
- E3：monograph/README 声称，可能来自不同实验，尚待独立验证；
- E4：针对 4090 的估算或本报告拟议方案。

### 1.1 当前本地基线（截至本次调研）

重新解析 [引擎 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378) 和[实验台账 4090-report](https://github.com/lkyprogramer/CodexGame/tree/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger)，截至本次调研为 a997255ad1c8ed9b116d2f94a075ead7f23f3378 / 8ad9cf9dba1b552e9431b95542a03affc3baf6d3（v3.0.522）。候选 P1 修复已验证，原生产52f00d6 已恢复，不能称 a997255 已部署。硬件 RTX4090 SM89、24,564MiB、Xeon Silver4216 16C32T、62.46GiB 主机 RAM、PCIe3×16 pinned H2D 实测8.1GB/s、GPU显存带宽945.9GB/s。

[本地架构 §3.1–3.3](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/docs/design/rtx4090-architecture-and-systems-report.md#L90-L135)：Qwen4 GSQ-RCO IQ3_S 专家全驻、Swift attention overlay、Q6 dense、FP8 attention KV、FP32 pooled index、Q6 DFlash2、上限206848 token。拥有 CUDA VMM、前缀共享、host pinned parking、真多会话小批 verify。当前实际主会话 + 两个32Ki 子会话容量约4176MiB，小于5120MiB VMM pool。生产没有强制保留4GiB显存要求，但必须完整预算峰值。

## 2. 1T 上下文技术究竟是什么

### 2.1 三层架构与数据域

[预印本 §2](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/paper/SOFTSPACE_LOCAL_AI_PREPRINT.md#L33-L52) 亲自说明不是顺序 1T token forward prefill。必须分别审计三条不同数据路径：

| 层 | 工作 | 真实存储 |
|---|---|---|
| GPU cavity | 有限 sink / local / selected memory 页，4D lattice D4 或 Q4_0 KV | 56.88MiB 是作者 B1 活跃工作集统计，不是全部模型或全部历史 |
| GPU fingerprint | 每64 token 一份16B centroid；1M/10M 指纹扫描 | 256KiB / 2.50MiB；随真实页数线性成长 |
| ContextVault | 将 UTF-8 文本存储、去重、分级索引并按 query 找到块；允许高地址 sparse mmap | 1T 指逻辑位置域，实占用随存入资料与元数据增长 |

源码关键证据：
- [kv_cavity_o1.cuh L30–62](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/kv_cavity_o1.cuh#L30-L62)：64 token sink + 2048 local + 最多32×64 retrieved = 4160 active positions；128页 GPU LRU。主 CUDA 页表上限 **16,384 页 ×64 = 1,048,576 token**，10M fingerprint 常量是另外的规模测试。
- [ensure_tier1_page L1594–1601](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/kv_cavity_o1.cuh#L1594-L1601)：越过真实页表上限退出，按需分配 host 页 slab。
- [context_vault_o1.py L2684–2735](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/context_vault_o1.py#L2684-L2735)：输入是 str / UTF-8 原始内容；维护 content map 和压缩后的文本数据，不是 Qwen 每个历史位置的原始 KV/GDN 状态。
- [register_virtual_span L2849–2876](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/context_vault_o1.py#L2849-L2876)：在 sparse mmap 模式，高逻辑地址已映射，按真实文本插入时才真正写内容。
- [retrieve_top_k L3081–3117](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/context_vault_o1.py#L3081-L3117)：对文本 query 生成 sketch/weighted tokens 和候选，然后回取块。这是外部检索，不是原生 QSA 每层 q·k。

### 2.2 一个决定性问题：1M KV 测试也不是1M真实连续预填

[真实权重测例源码 L10076–10157](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/qwen4_swarm_cuda.cu#L10076-L10157) 先前向64-token sink 与512-token haystack；复制八个真实算出的背景 KV 页，将两个 needle 页分别写入；其余远位置循环复制那八份背景页，并恢复 haystack-only DeltaNet state。它可以测试远位置页定位、复制的 K/V 在稀疏 reader 中能否正确被访问，却没有真正依次处理1,048,576个任意不同 token。对所有早期历史的 hidden/GDN 状态影响也没有在完整前向中构建。

作者的实际 Shadow 质量回执包含真正的 **53,993-token 单次 needle，耗时225.12秒**，应当将它与1M合成页和1T地址域区分。[训练/实际长测试回执](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/softspace/receipts/wave_b5_overnight_exact40l_campaign.json)。

这一点非常适合增补你的实验台账：研究分层 KV 时，复制背景页的压力测试可独立用于内存/索引正确性；必须另有真实自建历史的完整 prefill、长自由生成及多轮工具检查。

### 2.3 信息量和复杂度账本

设 T=10^12、当前 Qwen4 10个 full-attention 层、2 KV heads、D256，BF16 主K/V共20,480 B/token。仅举算术推导：

| 存储 | 公式 | 规模 |
|---|---|---:|
| 原生 BF16 主 KV | T × 20480 B | 18.19 PiB |
| 原生 FP8 主 KV | T × 10240 B | 9.09 PiB（不含 scale/index） |
| Softspace Q4/D4 host 页原始容量 | T/64 × 368640 B | 5.76 PB，约5.12 PiB（全部有效不去重时） |
| 16B fingerprint，每64 token | T/64 ×16 B | 250 GB ≈232.83 GiB |
| 原始 token IDs，uint32 | T×4 B | 4 TB |
| 仅存独立随机二元信息的理论下界 | T/8 B | 125 GB |

原生 Decoder 每个旧 token 不必保存完整 BF16 主 KV（可能在将来经训练/重算/压缩改变），但一定要区分有用信息保留、外部存储、重算成本、以及允许丢失多少内容。即使仅要求无损记住一个独立随机二元值/位置，56.88 MiB 持久工作集也无法单独表示1T这些独立随机位。地址不是数据，检索指向某条记录不等价于在内存中保留全部历史。

[分级布局源码](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/context_vault_o1.h#L72-L112)：旧 flat 64B/4096 token 的1T 索引需15.625GB；v2 的顶层约465.66MiB虚拟 mmap（下层描述子按已填块分配）。稀疏文件创建快、在高地址写少量 needle 后读取它，与写入完整1T资料的物理磁盘量和真实 prefill 成本是两件事。

以你当前 200Ki cold prefill 约12,716 tok/s 的速度为不现实的全长恒速假设，1T 顺序处理仍可能需要约2.49年；实际长上下文索引和存储更复杂。作者合理地绕过全量顺序前向，使用稀疏地址。但这也正是不能称其已经验证任意1T模型上下文的理由。

以连续同样数量的真实 token 比物理量化格式，而不是 VRAM residency，20KiB BF16/position 对5760 B/position约3.56×；当地原生 FP8 主载荷10KiB/position只有1.78×。在204800 token 理论2000→1125MiB，少875MiB（未含索引、尺度差异、近期备份、scratch）。剩下几十万倍至几亿倍来自固定 GPU 工作集、移出或未写满的稀疏历史。冷页 H2D 若为32×360KiB，最大11.25MiB，按8.1GB/s理想拷贝约1.46ms，不含 SSD/同步/写回；实际需带命中率及限流。

### 2.4 位置与量化的代价

[AG07 position map 源码](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/kv_cavity_o1.cuh#L106-L115) 对长度>4160时保持前64 sink，远处映射到64..2111的对数压缩区、最后2048精确相对位置。这并非原模型 RoPE：远位置距离被压缩，位置随实际总长度调整，不能从“无映射错误”推出语言模型输出等价。Shadow 原始 config 的 max_position_embeddings=1,048,576，不是1T。Inkling 则是学习的相对位置 bias + 虚拟 sink，不是 RoPE。不能将这种位置压缩直接移植给 Inkling。

D4 对4维组合进行 lattice quantization，项目 self-test 报告0.998283 cosine 或1.964倍 MSE 改善（相应局部对照）。量化向量余弦高，不能保证近名实体检索、工具 ID、自建历史、循环路由和 speculative 与 native 的结果良好。特别是你之前的 F2 已确认 IQ3_S 专家会增加近名错误，应将表示舍入误差与选块误差分开。若测 D4，只能用同样比特与实际 K/V 数据，对照已有 FP8/D4 scalar Q4/Q4 相同 metadata 预算，重新跑独立质量门。

### 2.5 与刚调研的 HorizonKV、LastKV、KVBits 不同

| 方法 | 核心存储对象 | 重要差异 |
|---|---|---|
| HorizonKV | 原模型跨位置冷 KV / QSA 索引分层 | 真实连续1M作者 prefill 与6/8 needle；仍有近似选择、索引/I/O成本；可尝试精确 native KV paging |
| LastKV | 训练后深层反馈、跨层共享旧 K/V | 模型架构，近期原生历史保护；可借鉴同物理层跨 pass，但需要真实 writer 质量 |
| KVBits | 学习的跨层量化 latent code | 低比特编解码并在 code space attention，独立训练和许可限制；不可假定与原生 QSA 等价 |
| Softspace | 固定活跃 KV 与稀疏外部文本寻址、独立页检索 | 1T是高位逻辑域；版内原生 CUDA KV 上限1M；远资料可通过外部索引找回而非任意全历史原生 attention |

因此 Softspace 并不能推翻之前 LastKV/KVBits 的控制器和共享语义研究；它提出的是另一条外部记忆/容量方法。

## 3. Jolt 混合 MoE 与 RTX 3070 的真实速度

[主回执](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/receipts/qwen4_jolt_fusion_live_sm86.json) 指定 RTX3070 8GiB + Ryzen 5 5600X（6C AVX2），Q4_0 专家；把 GPU 热专家与 CPU cold experts 划开，CPU 就地计算冷专家，避免每次将冷权重整块传上 GPU。此方向在模型权重超过显存时有明确系统意义。

| 模式 | 作者 baseline | 优化 | 解释 |
|---|---:|---:|---|
| B4 冷，Q4_0 聚合 | 11.785 | 70.946 tok/s（6.02×） | 总生成吞吐不是单会话70.95 |
| B4 热 | 同上不作直接配对 | 69.782 tok/s | 冷/热分开，不能混用同一行 |
| B1 spec4 冷 | 4.644 | 27.210 tok/s（5.86×） | 64/64 与自身基线 token match |
| B1 spec4 热 | 24.83 旧纪录 | 37.547 tok/s（1.51×） | 非同原始底座 BF16 质量 |
| NVMe / io_uring | 启动14.3s / host 21.6GiB | 3.2s / peak host2.08GiB | 冷15.053、热23.873 tok/s，VM swap0 |

B4 原 H2D32.90GiB，优化冷6.11GiB、优化热4.37GiB；7.53×是用基线32.90 / 热4.37 的比例，不是70.946冷方案同一行的数值。作者 56.88MiB是 B1 KV；B4 声称62.51MiB。实际 [独立任务执行入口 L10957–10969](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/qwen4_swarm_cuda.cu#L10957-L10969) 仅接受 Q8 mode 提供独立 per-task KV slot，其他模式返回错误。此外 O1 的 [execute_request L10343–10374](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/qwen4_swarm_cuda.cu#L10343-L10374) 是同输入 fork。因此不能将 B4 cavity 数解释成四个独立1T会话，独立会话不同 prompt 的实测证据需要另找。对比我们目前实际 Qwen4 主会话/两个子代理应该严格用同一独立请求集。

公开 Wave Q1–Q4 [速度认证](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/receipts/wave_q1_q4_qwen4_speed_cert.json) 另报告：Q4_0 CPU cold B1 两 prompt20.45/22.08，DP4A+CUDAGraph+row sharding 30.47/34.02，B4 peak52.02；不同阈值 n3a 路线 peak B4 57.20。Q1 E8V 16.953GiB pack、相对 Q4_0 expert sample cosine0.982797、3070 GPU expert cache slots +47.1%，但 B1 14.53 tok/s（n3a17.23），spec4 accept0.697。这个结果与正文70.95不是同一权重模式。有些优化是组合更改，单独归因需 ablation。

**这里还有两个决定性的模型语义差异。** [加载器 L5225–5235、L5270–5283](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/qwen4_1t/qwen4_swarm_cuda.cu#L5225-L5235) 将原生 self_attn.indexer 权重列为 unused；ngram_heads_ 相关权重也有跳过项，但它确实仍有 PLE layer1 的执行路径。Shadow [实际前向分支 L8000–8035](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/engines/qwen4_1t/qwen4_swarm_cuda.cu#L8000-L8035) 中 O1 由第一处 full attention 的 query sketch 决定远页供后续层使用，Q8 则使用普通 GQA。它没有逐层沿用你的 native QSA。即便同系列权重和自己的64-token结果一致，也不是同一 target 的无损 KV 替换。

**4090 对比：** [v517 面板](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_final_20261225/README.md)：

| 上下文 | native cold prefill | native plain | native spec |
|---:|---:|---:|---:|
| 8,192 | 0.641s | 231.5 tok/s | 432.9 tok/s |
| 32,768 | 2.470s | 229.4 tok/s | 442.5 tok/s |
| 131,072 | 10.098s | 214.6 tok/s | 411.5 tok/s |
| 204,800 | 16.106s | 205.3 tok/s | 413.2 tok/s |

以上由同一历史回执的毫秒/每 token 取倒数，生成512 token，每档两次平均，非最近线上实时测速，也不能与不同 GPU、上下文、任务、spec、精度和 batch 的数字直接得出严格性能倍数。实际业务平均 wall/time per successful task 包含工具和失败，必须继续按本地合同比较。

我们的 Qwen4 主要专家12.22GiB驻 GPU，现有 INT8 tensor core/DP4A 类低位计算、CUDA Graph、专家分组已高度优化，所以 Jolt 最有价值的用途是**下一种超出显存的 MoE**。对未来 >24GB MoE，可让冷 expert CPU 直接执行并只搬激活/输出，再与 CPU offload 的权重搬运路径和已有 Strata/Chonk/NInfer 比较。用户 Xeon Silver4216 与 Ryzen5600X CPU 时钟、内存带宽、NUMA、AVX2吞吐不同；不按显卡代际对作者速度线性外推。

### 3.1 DeepSeek V4.1 Flash 与 Kimi K3.1 Pro

Softspace 仓库另外声明 [DeepSeek Jolt](https://github.com/libdense/softspace-local-ai/tree/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/jolt_dsv41) 的 128K batch prefill 18,374.6 tok/s、NVMe 213.8–392.2 tok/s、Kimi 2.8T 93层运行于 RTX3070 6.68GB。这些 headline 需要检查条件，不能用作你的部署预期。

- [DeepSeek 100M verifier 回执](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/receipts/jolt_dsv41_100m_sm86.json) 测的是约106.6M evals 的验证 kernel，非真实生成 tokens/s。作者存档中的其它 companion 系统指标也不能从这一回执推断。另有 [真实 DeepSeek 网关小样本回执](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/receipts/wave_w4_dsv41_zenith_v4.json#L21-L75)：该 USB HDD 条件 B1 0.132 tok/s（20输出），B4 聚合0.293（78输出），冷/热 prefill 549.85/11.20s，A/B task_count=0。不能与 NVMe 213.8–392.2 的宣传硬作同工况；需要同一真实模型完整 prefill/decode/质量/VRAM/SSD 证据。
- [Kimi 路线](https://github.com/libdense/softspace-local-ai/tree/aafe58793d76bbd1747a5fe1aaf924da9b722cce/engines/jolt_pulsar_kimi) 的作者报告：93层 backbone 202.64GB→15.06GB，专家 atlas26.58GB→1.98GB；96周期、7.79小时、381轮、90.55% semantic parity，237.6KB reversible cavity。其统计指标不是常规长上下文实测的 Qwen 类 task accuracy，也不能保证2.8T所有参数都按原始语义在每个适当 token 上有效执行。实体基座完整权重、运行路径、parity 口径、模型生成自由运行及严格任务必须逐一核对。此处仅登记研究方向，不根据 README 选购或下载权重。
- 可迁移工程思想：固定大小 I/O buffer、CPU cold expert locality、独立 host/GPU/SSD 流量账本。若面对目前全驻显存 Qwen4，这类 offload 不是加速优先项。已有 MoE 方向 Strata、chonk.cpp、QEngine 审计的基础可复用。

## 4. 两份模型的资产级审计

### 4.1 Softspace-1T（非 Shadow）

作者 HF model card 标为基于 Qwen/Qwen4-35B-A3B 的 adapter。固定 revision 的31项文件主要是 README、源码、几份 JSON/TXT 回执、两个小型专用 vault（20,481B、158,357B）、配置/下载脚本。没有常规底座权重或可直接在通用 GGUF/Transformers 加载的完整 checkpoint。不能将 HF 历史存储使用量、模型标签或地址容量当成下载体积、架构改变或训练成果。需要底座及自己的打包流程。

### 4.2 Softspace-1T-Shadow

[固定模型卡](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/README.md)、[config](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/config.json)：

| 资产 | 公开文件/配置 |
|---|---|
| 主权重 | qwen4_e8v_softspace.bin，18,203,213,824 B =16.953GiB（HF metadata） |
| 格式 | 作者称 h32-e8v-3.25b / Q4SSE8V1，E8 lattice expert slabs；860 dense tensors BF16、LM head Q8 |
| LoRA | softspace/peft_adapter/adapter_model.safetensors，27,246,088 B |
| native adapter | softspace/qwen4_exact40l_r3_075x.mlora.hwm1，27,197,504 B |
| 参数 | 13,598,720（作者），160权重矩阵/320 LoRA A/B，r16，alpha24；原40层全部多站点 |
| 上下文 | max_position_embeddings=1048576；40层、30 GDN/10 QSA、H=2048，256 experts/top8，16 Q/2 KV heads d256，indexer 2048/pool4，PLE 3-gram |
| 其他 | 12个上游 PLE shards 需另外取得；常规 safetensors index 文件存在，但无模型卡所列底座 BF16 分片 |
| tokenizer | 原 Qwen4 配套配置、本地 tiktoken 与兼容 tokenizer assets |
| 权重性质 | 原生Qwen4量化文件 + LoRA；不属于另一个已证明支持1T的训练模型，也不是原生层循环 Inkling |

模型卡宣称16.953GiB pack 能让24GB GPU 的专家全驻，速度认证中具体标记为RTX3090 24GB，并非用户4090实际长上下文报告。此体积不含额外 PLE、图、KV、运行中临时解量化、draft及模型并发状态。16.95GiB文件不是“35B全部装在8GB显存”，8GB 部分运行依赖 host/SSD和冷专家 CPU。模型本身不能直接作为你当前 GSQ-RCO 模型的 GGUF 文件替换。

原生 Shadow HF config 与[上游 Qwen/Qwen4-35B-A3B 固定版本](https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/c93e56b88723044caa5fb44d752795e41f7a0cc8/config.json)逐字节相同。据[部署指南](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/END_USER_GUIDE.md#L15-L24)，另12个 PLE shards 约40.82GiB，共约58GiB磁盘。r3_075x 指第三训练轮的 delta 缩放，不是同一层执行三遍。

**4090 默认路径和长历史限制。** [启动脚本 L104–124](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/scripts/serve_softspace_qwen4.sh#L104-L124) 对≥22000MiB GPU 默认 KV_Q8_MULTI=1，CPU_COLD=0，输入/序列设262144。[网关 L439–452](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/gateway/qwen4_openai_harbor_server.py#L439-L452) 因而选择 --kv-q8 而非 --kv-o1；[常规请求处理 L884–900](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/gateway/qwen4_openai_harbor_server.py#L884-L900) 超过 max(2048,max_prefill−256) 时保留头尾丢中段。大卡启动脚本262144对应261888输入；裸网关默认 max_prefill131072 对应130816，不应混淆启动配置。即使 strict-openevals 禁用了额外辅助分支，常规处理中的静默截断仍须独立验收。其 reasoning_effort 映射也不能当成你的 xhigh 思考合同。这个差异是部署决策的硬条件。

**LoRA 优先于引擎迁移。** 仅 adapter 大约26MiB，可通过检查每个实际 safetensors 张量名和 shape、对应 Qwen4 原始矩阵、A/B rank方向和 alpha/r=1.5、模型转换前后 norm 与 FP32 forward oracle 来评估。在真正取得同一基座和合法权重的前提下，原生 PEFT 与 FP32 merge 后重新量化两路可独立比较；不能在已经量化的 GSQ-RCO 张量上简单加低秩权重便称为相同融合。Swift 的130个 attention overlay 与 Shadow 的部分输入投影/MLP站点可能重合，不能不检查就叠加。

[Adapter 配置](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/softspace/peft_adapter/adapter_config.json)；[B6 合并回执](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/softspace/receipts/wave_b6_track_a_full_shard_merge_package.json) 显示处理33 shards、触及7 shards、160个合并矩阵，8个站点 merge oracle max误差3.427e-6、BF16 norm forward error0.000291；published=false。说明作者报告合并过程，而不是公开了可直接下载的标准 merged BF16/Q4_K_M/GGUF。旧 B5 merge 中 full shard 明确 skipped；两份回执分别反映不同阶段，不能混为一谈。

## 5. 95.83% SWE 到底说明什么

[冠军候选完整回执](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/softspace/receipts/wave_b5_overnight_exact40l_campaign.json) 与[晨报](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/softspace/receipts/MORNING_OVERNIGHT_EXACT40L_REPORT.md) 支持确有本地训练和任务记录：训练48题，eval24题，三个训练轮 AdamW 87/165/40步，训练峰值6753/6755/6774MiB，host高水位约20GiB，3.64小时包含候选、rollout、验证等。不是推文显示整个过程在56.88MiB完成。

具体任务 ID 包括 ini_parser、hunk_patcher、dijkstra_zero、cron_field、query string、event emitter、canonical_json、etag_match、natural_sort、bitset、path_norm、UTF8 count；terminal包括p95统计、git merge、CSV修复、链接、静态库、manifest、CSV join、shell排序等。这里是作者自建的短代码/工具任务面板，不是 SWE-bench Verified 的正式 issue/repository 测试，也不是 Terminal-Bench 2.1 的完整独立评估。作者自报 train/eval split_leak_count=0，不能据此确证与其他来源均无内容泄露或难度一致。

| 候选 | Thinking24 | Non-thinking24 | 备注 |
|---|---:|---:|---|
| r3_100x | 21/24 | 20/24 | 第三轮 full delta |
| soup_r2_r3 | 22/24 | 21/24 | 多 checkpoint soup |
| r3_075x 冠军 | 23/24 | 20/24 | 以同一24题筛选 |
| r3_0625x | 23/24 | 18/24 | 同样23，生成成本更高 |
| soup_r2_r3_075x | 23/24 | 20/24 | 同样23，不能认定冠军显著更好 |

冠军 thinking 11/12 SWE 类 + 12/12 terminal；nonthinking 10/12+10/12；自报 Wilson 95%区间[79.76,99.26]%（未校正择优）；本地时间414.3s、生成10,322、聚合 decode35.95、E2E24.91 tok/s。另一候选 soup_r2_r3_075x 411.42s/23成功，差距极小。训练/候选/盲确认必须分开：基于同24题择优后，其结果更像开发集，不是未接触的最终测试。冠军区间不能作为模型总体工具能力估计。

另一个 [OpenEvals smoke](https://huggingface.co/merlin-numa/qwen4-35b-a3b-softspace-1t-shadow/blob/015795ea608e3f35e0ff18d98f7a672fa0daae8a/softspace/receipts/wave_b5_champion_p5_openevals_smoke.json) 中四轮解析、4路简单 HTTP 响应、Pi SSE tool roundtrip 已验证，published=false。它证明一定的 API 路径可用，不是官方 leaderboard 成绩。thinking 设定 cap448，不是你生产默认 xhigh 的任务合同。

**这项可以借鉴的真实研究设计**：很小的 adapter、完整前传反传合同、同族原始底座的合并前/后对照、checkpoint interpolation/soup 与任务成功率筛选。C32 已有同族 Base→Mini、低秩结构和训练三 seed，不能把本项目的普通全层 LoRA 视为更先进的循环控制器。它与本项目比较时应作为“同模型轻量能力适配”的新候选，训练问题和宿主 runtime 行为各自控制。


## 6. Hyperfactored IPR：为什么虚拟寻址不能直接等同于 LLM 记忆

### 6.1 真实贡献：可枚举域中的无全量洗牌调度

对一个可枚举数据集，若其内容已经存放在某个外部源，则不必提前建立包含全部索引的巨大随机排列数组。IPR 的 libsoftdeck/softwarp 使用可逆的地址映射、加权精确配额、分片和游标记录，使下一个样本 ID 可以从状态重建；按 worker 数变化划分仍可测试无重复/覆盖。它有真实独立应用，尤其在需要可重放的大样本训练、数据生成、分层抽样中，但不是数据本身的压缩。

原始 [demo_ml_dataloader.py L21–99](https://github.com/libdense/hyperfactored-ipr/blob/ecf6b51082ae6822ab93297bc664af59eba14af9/python/demo_ml_dataloader.py#L21-L99) 的“100T”是8个预定义桶容量之和，两段各100批×256，实际抽取51,200个整数 ID，测集合重复、反向映射和断点续跑；没有读取100T个文本 token。 [softwarp_dataloader.py L122–149](https://github.com/libdense/hyperfactored-ipr/blob/ecf6b51082ae6822ab93297bc664af59eba14af9/python/softwarp_dataloader.py#L122-L149) 还包括 NumPy/PyTorch 的 batch 输出缓冲。

| 指标 | 作者回执 | 怎么正确读 |
|---|---|---|
| 9336 B≈9.12 KiB | C11 scheduler 状态 | 不是进程总 RSS，更不是样本正文/KV |
| 108 B checkpoint | seed/调度/位置的可恢复表示 | 保存从哪里继续 draw，而非当时模型所有激活 |
| 7.81B pairs/s | GPU 内生成整数样本对索引 | 不等同 token forward 或推理 tok/s |
| 379× vs torch.randperm | 特定巨大排列物化对照 | 省的是整个 shuffle 数组；不同输出语义下不能比较完整训练吞吐 |

[回执 benchmark_softdeck.json](https://github.com/libdense/hyperfactored-ipr/blob/ecf6b51082ae6822ab93297bc664af59eba14af9/receipts/benchmark_softdeck.json) 报告10K/2M draws RSS14,836/14,844 kB，表明该测试中的程序内存对虚拟域大小近似不变，而非没有 RAM；若需要实际 I/O、random corpus、sample decode、tokenizer以及训练，仍由真实存储和计算决定。

### 6.2 Iterative Prehistory Repositioning 是结构化搜索

IPR 作者将有显式转移、近可逆或可验证的组合问题分成前向路径和从目标反向寻找可达候选，并结合多阶段结构、压缩状态、局部回滚/下界/精确验证。此思想与 meet-in-the-middle、可逆计算中的 checkpoint 和搜索空间分解有交集。它适合有明确状态和转移规则、目标约束能够验证的有限问题。在无结构数据上，作者 [README 局限性](https://github.com/libdense/hyperfactored-ipr/blob/ecf6b51082ae6822ab93297bc664af59eba14af9/README.md) 与 monograph 自己承认缺少结构时没有搜索体积优势；高密度、不可压缩状态等会削弱回滚/分块优势。

与循环模型的区别：

- Inkling 每一遍更新 hidden、MoE route、conv、KV 和控制器；这些变换通常不是从目标输出到历史状态的一一对应。知道最终 token 或最终隐藏向量不能唯一反演先前的全部历史。
- 自回归不同 token 历史形成不同上下文、GDN递推和 attention state。仅知道 absolute position 或 session 句柄，无法凭算法恢复其内容。
- C32 固定 R2 的 controller delta 优化是有统计学习目标、训练样本与教师模型的近似；不等同 IPR 结构化搜索的可逆命题。
- 对推理引擎更有现实意义的是明确的所有权/提交/引用关系、确定性重放、事务恢复测试。不能把小文本 delta、XOR involution 或数学枚举性能直接当 KV 省内存和推理速度。

### 6.3 Formal verification：数学/微基准与系统证据的区别

Zenodo 25549668 与 README 将24个 Lean 模块339个 declarations、无 sorry 作为证明体系的一部分。另一个 softspace 项目列21个模块363个声明。此处都按作者报告处理，本次没有运行 Lean。原始 [SoftWarpDataLoaderProofs L39–94](https://github.com/libdense/hyperfactored-ipr/blob/ecf6b51082ae6822ab93297bc664af59eba14af9/lean/SoftWarpDataLoaderProofs.lean#L39-L94) 的解题结构是给定映射的单射、分片与恢复序列；[Qwen4JoltFusionProofs](https://github.com/libdense/softspace-local-ai/blob/aafe58793d76bbd1747a5fe1aaf924da9b722cce/lean/Qwen4JoltFusionProofs.lean) 覆盖 Q2LM 四值 codebook roundtrip、pack/unpack、索引可辨识、hot/cold count 保守、XOR involution、bits 预算等命题。

这些是有意义的局部代数性质，但必须核实它们与真正执行的系统要证明的性质是否一致。例如：

- “同一 delta XOR 两次恢复原位串”不证明实际 CUDA rollback 恰好记录了所有受影响的 tensor、页、conv、GDN、RNG、草稿、引用计数以及事件完成顺序。
- “hot + cold = routed count”不证明每个 expert 使用了正确权重/输入/数值归约。
- “量化编码能精确反解离散 code”并不证明量化前的连续真实权重无损。
- “调度器对整数坐标单射”不证明任意文本历史可从坐标反推。

作者报告的1M audits/45.91ms、21,020 LOC 验证是特定结构的 micro workload/生成和确定性检查，不是1M真实用户 repo 独立审查。对你的工程最合适的仍是此前 TokenSpeed TLA+/SASS 验证方案的理念：先针对高故障密度的所有权、rollback、页准入、语义一致性定义精确协议，并查真正代码/执行与证明模型吻合，不额外引入巨大“协处理器”。本报告仅审视软件工程验证的抽象合同，不评估或执行任何针对外部系统的攻防功能。

## 7. 对本项目的可借鉴价值、优先级与去重

| 研究工作 | 你已有基础 | 真正可增加的内容 | 建议 |
|---|---|---|---|
| Shadow LoRA 能力优化 | Swift overlay、量化质量归因、C32 小型 controller delta | 固定 Base/Swift/Shadow 的同核独立任务对照，公开约26MiB adapter 不必搬 runtime | P0 |
| 外部地址域与跨域历史 | HKV/LastKV/KVBits/PocketKV 独立研究及 Qwen4 原生 FP8 | 真实随机文本与虚拟/复制页分开验收，绝对位置、问句、可见性、首错/正确来源，跨 session 只在授权模型内做不变性检查 | P0 |
| 离线分片与随机负样本 | C32 seed/world fixture，T63 实验资源管理 | 按 world_id 可重放分片、不重复评估，盲集从选模集完全分开 | P0，只在现有实现不足时加依赖 |
| Run-to-run checkpoint | VMM、P1 所有权、session parking、spec 事务 | 记录完整状态身份+小 delta 与 full copy 的等价表，避免把小状态等价推到全部模型 | P1 |
| 超显存 MoE CPU+GPU | 当前 Qwen4 全驻；Strata/Chonk 等未作为主线替换 | 冷专家 CPU vs 权重搬运成本对比，按专家热度实测 | P1 容量触发 |
| E8V / D4 低位表示 | IQ3_S/F2、既有 FP8 、其它 trellis/FTQ 技术路线 | 统一量化强度对照的独立精度/内存预算，不换模型运行时 | P2 技术储备 |
| Lean 小不变量 / IPR | 用户既有形式化方案及 C32 | 仅为已定位高风险状态机增加最低必要 oracle；与执行的状态/事件明确对应 | P2 |

当前 v518 F2 [回执](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md) 明确同192个新题仅换专家 NVFP4→IQ3_S 178→164，p=.0047；Swift overlay 应保留，移除后需更多输出 token。我们要避免把量化差异、LoRA、检索、思考、draft 一起改变。原生模型比作者自己的候选是否更强，需要相同任务、口径、模型资产独立验证。

## 8. 建议后续探索合同（独立、可执行，不改生产）

### M00 基线冻结与证据对齐

- 固定上述所有 commit/revision、adapter hash、源模型/实际用户模型、Swift、Tokenizer/模板、有效思考档、CUDA/driver、spec asset、最大上下文及生产运行身份。
- 明确三个评测族：原生 Qwen4 自研引擎；Shadow adapter 的同底座实验；Softspace 专用 native backend。只有前两者在固定模型执行器/相同量化策略条件下才能做 LoRA 归因，第三者是总体替代性测试。
- 保留同一数据集 ID、失败/超时条目、不同 phase raw receipt。先检查已有 v517/518/521/522 与 C32 结果，不重复旧工作。
- 只读 CPU 准备，后续 GPU 独立窗口需要批准；不下载或执行外部大模型，不在当前周期重开生产计划。

### M01 P0：低成本 Shadow LoRA 试验准备

**目标**：是否能以兼容现有原生 QSA 的轻量模型适配，提高真实 coding agent 成功率或减少有效任务时间。

1. 取得适配器的实际 tensor header 与 file hash（小文件、无需原16.95GiB pack）；核对160站点、各 A/B 形状和上游模型映射，确认同一 tokenizer/template。仅有作者 metadata 或8个 merge selftest 不能代替160站点完整检查。
2. 独立训练/选模集与 held-out；不得使用 24 原作者任务同时调 scale 又宣称同面板是外部独立验证。预注册 candidate α，冻结后不根据盲测改动。
3. 固定 A：当前 production weights (GSQ-RCO + Swift)；B：同原始 base 与相同目标量化策略，无 Swift；C：同 B + Shadow LoRA；若适配器和 Swift 重合，B/C 先归因，A 是真实部署基线，D=Swift+Shadow 只在 C 有增益且核对重叠站点后进入独立实验。不能因模型标签一律叠加。
4. 采用正确的 BF16/FP32 merge 与同质量量化重建；先 CPU 低秩代数和 shape oracle、逐站点特征误差；无法获得合法同基座或量化工具未核实则记 BLOCKED，不能用现有 GGUF 近似相加替代。
5. pilot 用新任务与 F2 类配对110+独立实例（规模按实际成本冻结），覆盖工具名、近名 ID、长上下文、修复代码、中文任务；high/xhigh 分别报告，使用真实生效思考档。评估 bounded max_tokens 与任务超时，失败、截断、无效工具和不正确补丁全部计为失败。
6. 最终使用独立、盲态、未参与选择的测试；质量非劣建议 margin −3pp，单侧97.5%下界过门；速度目标 failure-inclusive seconds/success 改善≥10%且95%区间上界≤0.90，P95不增加>3%。若只有质量明显提高而耗时可控，作为质量路线独立决策。任何权重变化都要求完整重新验收，不强求与原 greedy 逐位相同。

**退出：** 独立质量没有信号、不能复现合并或缺适配资源则暂缓，保留当前模型。不因宣传23/24而切换。与 [F2归因](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md) 和 [taskbench v521 判分审计](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_taskbench_audit_20261226/README.md) 共用测试方法而非训练数据。测试器需对错实体、空输出、伪工具成功、有错误补丁的负控确实失败。

### M02 P0：超长上下文声称的统一验收，补 HKV 计划

目的不是复现1T GPU forward，而是避免未来容量报告混淆四种任务形态。

| 处理臂 | 实际操作与判分 | 独立记账 |
|---|---|---|
| A 原生 | 8K/32K/128K/200Ki真实 token 按原顺序 prefill 每个 token；正确 answer 必须来自 context | 全历史 KV、原生QSA选块、完整 wall/秒 |
| B 合成页 | 只用少量实际历史块反复复制／插桩到合法页号，测试预取/映射/回收与统计 | 明确有效独立 prefill token 数、逻辑页数，不将 copies 计为预填 |
| C 外部语料 | 1000+独立文档或记录，数据存在磁盘；检索 top-k 后在固定实际输入窗口重算 | 外部文本/索引、页缓存 RSS/disk、I/O、进入模型 token 数、质量/覆盖率 |
| D 虚拟域 | 固定大小稀疏地址空间，写少量高位记录，读回 | 真实写入记录数、实际物理占用、地址最大值、精确定位 |
| E 反事实记忆 | 同地址、同分布、同查询，仅改变一个随机独立 payload 值，正确输出应变 | 区分定位能力和记忆数据能力 |

先以 CPU mock 与独立 oracle 检查同样的记录/地址，随后有窗口才执行 A/真实 KV 测试。逐步从1、50、200、500近名随机值扩到更高密度；每个世界答案随机且不可从地址/seed 推断，配对比较不同内容，独立判分。真实模型评估中绝对位置、query token、生成预算、词表与读写 cache identity 不变；长 prompt 不可静默从中间删除。必须分别测试“完整前缀”“复制页”“外部检索”等条件，并列出全部错误，包括错抄其他实体。Mean recall、原生 QSA gold block、selected overlap、首错、完整 TTFT、per-token peak p95、总 seconds/success 是不同指标。

若未来基于 Softspace 风格 64-token page 试验，先不改变索引：当前16 Q / learned4Q index 与4-token pooled block仍决定每行读取，只以64-token page为物理传输合并单位，并保留准确4-row selector。用上一时刻欠读的候选作预取先验，miss 强制同步补读，当次输出仍与 native 同策略一致。直接使用共享的第一层 sketch / 非原生 RoPE属于替换行为，须另行质量门，不是无损优化。

200Ki 当前原生主 KV 2,000MiB与0.244GiB索引；若将真实 cold K/V 从FP8 改为Q4/D4纯包格式理论主缓存1125MiB但质量未证。先用现有 host/SSD容量方案、准确索引和 native FP8位串，不混入新的量化或位置改变。1M保存原生主KV约10GiB，不含索引、GDN、草稿；必须先证明真实容量问题，才能安排多层 offload。测试记录 host pinned 增长对PLE/page-cache的影响；本地此前增长18.4GB曾引发15.7GB page cache reclaim，不应默认将所有冷KV pin。与已交付 HKV 审计的 P0/P1 按同一实验卡管理。

### M03 P0：C32/评测样本调度与恢复

从本地已存在的可重放 world_id / fixture 出发，而非重新实现 IPR 全套。

- 为每个独立盲测世界保留 canonical key 和 manifest hash，按 seed 与子进程稳定划分。pair 中两个变体在同一独立统计单位内。
- 比较现有 seed/fixture/manifest 调度与按索引生成的固定映射，验证不同 worker 数、重启后已提交结果 + 新结果没有遗漏/重复；发生重试单独记日志。不能消除真正的资源消耗或故障成本。
- 模拟64/256 workers 的中间停止与恢复，以CPU计时/RSS；除 sampler state 外计入 batch ID、样本读取、判分、任务输出和实际 stored corpus。
- 训练/开发/confirm 按世界、文档和任务来源分区。新 seed/模型变体的选模集不得写入封存的确认集。C32 的 writer/reader 机制和已预注册统计门保持。
- 只有现有调度在规模、内存或重启后重复检查存在实际缺口，并且候选通过 CPU oracle 时，才添加极小 Rust/Python 组件；开源 IPR 可作参考，不强制引入 crates/二进制或 MCP。若原来已具备则只归档对照。

### M04 P1：超显存 MoE 的分区执行研究

前置：实际选定目标模型无法按可接受质量全驻 RTX4090，且用户授权测试环境。参考 DeepSeek/Hy4.1 Flash/NemoChonk 路线和既有 Strata/Chonk 对比，固定相同 target、量化、tokenizer，不因引擎选项改变模型。

| Arm | 方式 |
|---|---|
| A | 尽量原生 GPU hot experts，缺页同步/预取权重 H2D |
| B | GPU hot experts + CPU cold experts 就地算对应 activation，返回结果 |
| C | GPU+CPU+SSD，按真实页热度、I/O queue、请求并发带来的变化调配 |

第一次只在固定 router trace 上回放，不跑可变质量的 whole model，每个专家按真实输入形状、量化尺度和设备参考验证同样权重上的数值差；分析 CPU AVX2、现有 Xeon core/NUMA/内存带宽、PCIe 8.1GB/s 的平衡点。流量计算明确区分“权重 slab 读量”“激活/输出的 transfer”“存储压缩层”“队列等待”。考虑 decode 与 prefill 不同批量：GPU 权重可跨行复用，而 CPU cold expert 重复计算/调度可能慢。实际 forward 再检查 route、share、softmax、MTP 或 DFlash2 同 target合同。用 p95 TTFT、每 route wave、任务失败/超时与峰值、I/O bytes量测。

本项目现有 Qwen4 专家全驻，模型身份及 NVFP4 4.7GiB额外预算都不同，不开这项作为 Qwen4 200K 提速项目。若后续超大模型需选择 CPU/GPU分区，这是值得保留的工程技术。

### M05 P2：D4 / E8V 表示对照（条件性）

仅在存在显存不足、量化质量瓶颈且多个方案收益可区分时执行。对相同 K/V 位置、真实 heads、独立 scales 原生FP8做对照，取 scalar Q4 与 D4 等实际字节版本；每条候选须统计 Q/DQ 读写、MSE、cosine、outlier、F2、DFlash2 acceptance、实际 decode kernel、peak memory，不能把“同码型 roundtrip 无损”与“原分布输出无损”混淆。专家 E8V 对用户 IQ3_S 的速度/任务质量未被本地验证；仅在保持 Qwen4资产可比并确保权重转换许可和 oracle 时单独评估。不要因为 E8V 宣称 rank 或晶格数值新颖而换现有主引擎。

### M06 P2：独立状态恢复验收

复用 v522 P1 ownership/restore 准入、之前 TokenSpeed TLA+ 与 C32 writer/reader 审计的现有具体需求。先从 native/candidate 进行受控事务模拟：同一输入和种子下，状态快照+恢复后所有合法持久状态、顺序与输出应该按冻结合同相同。重点列明本来就需要保存的完整 state、delta 增长随变化行数、copy 页所有权和 context identity，按用户现有模型评估是否存在真正减少的 I/O/内存。先使用纯 CPU oracle、合法合成状态，再看必要性，不能以小 XOR 核的执行时间推导整个 cache 回滚成本。若已有 P1 修复覆盖则不新增。

## 9. 资源安排和验收优先级

| 阶段 | 独立任务 | 进入下一阶段条件 |
|---|---|---|
| CPU准备 | M00、M01 asset检查、M02 四类/反事实 fixture、M03 分片 oracle | 源身份一致，失败负控能检出，确认集封存 |
| 首个 GPU 窗口 | 仅选一个 LoRA/长历史小样本候选，按已有 ABBA 合同 | 有统计及实际质量信号才扩样 |
| 深度确认 | 独立 held-out，真实 seconds/success、prefill/TTFT、decode P95、spec接受率、VRAM/RAM/SSD | 质量非劣、性能或容量具有实际用户价值 |
| 后续技术储备 | M04 只在目标模型超显存；M05只在量化收益可证明；M06只在新反例出现 | 不阻塞现有 C32、Qwen4、长上下文项目 |

建议结果目录另起研究文档与 manifest，record fields 至少包括：
- engine/ledger/model/adapter/draft SHA、真实量化、位置语义、实际 attention backend、KV dtype/shape、SM、GPU/CPU/SSD；
- eval_id、world_id、prompt/token length（真实 prefill，不是 virtual capacity）、独立有效记录数、selected blocks、gold block/target evidence、思考强度、任务级正确/错误/超时；
- 各设备权重/state/cache/index/workspace/live/reserved/peak bytes，logical file vs allocated bytes、host RSS/page cache、读写与复用实际发生的单位；
- model token/s(单流、聚合、prefill分别)，TTFT、外部 query/refresh、tool/wall seconds、seconds/success(P95/置信区间)，失败计入总尝试；
- 测试、出错回执、代码路径、候选为什么留下/停止、同 policy 原生 vs 优化一致性等合同，区分报告、推导和实测。

质量采用门参照你现有的 [Taskbench 合同](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/taskbench/README.md)，原生内部相同 target 的验证仍遵守 bitwise/采样分布要求，而改变 LoRA/位置/索引的近似候选应单独走实际任务质量门。任务通过后也不自动部署。

## 10. 最终结论

Merlin 的两个项目并非毫无实物：有代码、有可固定 DOI 的软件报告、有量化 pack、LoRA 和具体任务回执。公开源文件和回执让部分宣传主张可以直接核查。严谨区分后，推文的四个指标并不是同一个模型、同一个上下文、同一个硬件工作负载的同时成果。

对于你当前的 RTX4090，我最推荐的是 **M01 小适配器质量筛选与 M02 真实长历史统一验收**。前者可能让现有原生 Qwen4 直接获得可验证的 coding 能力增量，而不牺牲已经很成熟的 CUDA/QSA/DFlash2；后者能避免后续所有长上下文项目把 KV 工作集、物理页数、逻辑地址域和真实模型能力混为一谈。M03 可作为非常轻量的 C32 实验基础设施改进，如果当前已经足够可靠，就不额外花时间。M04 是将来部署更大 MoE 的储备。

**不以 1T、70.95 或23/24宣传数据作为更换当前推理引擎或 C32 模型路线的依据。** 下一次实验应该用相同原生模型、真正未被截断的长输入和独立盲测来检验收益，而不是用作者已选择的面板或者逻辑地址容量证明实际业务改善。
