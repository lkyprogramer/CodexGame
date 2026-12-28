# MFlashKV / Qwen4：RTX 4090 超长上下文与分层 KV 技术储备探索方案

**调研日：2026-12-25｜状态：技术储备 / 未实施｜适用：Astral（inkling-4090-engine）Qwen4-35B-A3B 生产分支、RTX 4090 SM89 24 GiB**

> **目的**：保留一个确有同模型实证的超长上下文路线，解决未来 512K–1M 或多个长会话真实容量不足的情况。把它拆成预测、准入、存储、计算顺序、质量与事务五个可独立验证的部件，先低成本求证，之后再决定是否做。**当前 200K 常驻及主会话优先的生产路径不动，现有性能和论文计划不变。** 本文仅研究与提案，非执行授权；不安装任何内核模块，不接管用户 SSD，不读取私人生产日志、不切换生产或运行 GPU。

## 0. 决策摘要

| 技术储备 | 可能解决的问题 | 优先级 / 触发条件 |
|---|---|---|
| MF00 页几何与 trace/replay CPU oracle | 判断 host/SSD tier 到底能容纳多少，确定安全的事务身份和上界 | P0，先做低成本 CPU 合成验证；不改引擎 |
| MF01 L−3 预测 + L 重排序 + cache bonus | 未来稀疏 KV miss 的 critical path；即使不使用 SSD，也可用 host memory 把最慢缺页推迟/重叠 | P0 离线模拟，真实容量/拷贝缺口才启动 GPU |
| MF02 固定预算的 host-tier exact baseline | 单 4090 内存紧时保持现 target 行为，明确 lossless 上界 | P1；先证实 C2/C3a 的确不足 |
| MF03 只训练 index query 的双阶段蒸馏 | 提前猜测未来相关 KV 块并在实际层纠正，减少昂贵 miss | P2；必须先证实无需训练的弱基线有足够差距可修复 |
| MF04 按层组 prefill（layer-major） | 超大离线历史写入时避免反复重新读取 SSD | P2；只在 MF02 真实冷 prefill 受冷页重读影响时 |
| MF05 SSD 文件式 tier（未来选择） | 真实 1M 或多个大请求 host RAM 也塞不下 | P3、独立项目；须独立存储、严格回滚与用户单独授权；不复用 raw partition 安装方式 |

**推荐路线：** 若将来有真实的多路长会话容量缺口，优先通过现有 host memory 和原生 QSA 的精确选块完成安全迁移，再跑“软件预取模拟”；唯一可形成真实增量的部分是预测自适应调度与分组执行，而不是重新发明 FP8 KV、改造 4090 GPU I/O 驱动或盲目扩大 batch。MFlashKV 的发布版本对同一 Qwen4 架构给出高并发证据，但单路接近原版，且当前可下载运行包专为 RTX 5090。不挪用 9.2× 为 4090 性能承诺。

## 1. 来源与工程身份

### 1.1 固定外部/本地证据

- [Qwen4-35B-A3B-MFlashKV 模型与实现 @440f90085538b38930a887e8146c03d71d37760e](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/tree/440f90085538b38930a887e8146c03d71d37760e)；[原作者实验博客](https://saladday1-qwen4-mflashkv.static.hf.space/)（2026-12-24）。
- [MFlashKV 基础 I/O 库 @752f8fef93dd637f163ed78709604aada715d284](https://github.com/MiniMax-AI/MFlashKV/tree/752f8fef93dd637f163ed78709604aada715d284)（安装包所钉版本）；[文档](https://github.com/MiniMax-AI/MFlashKV/blob/752f8fef93dd637f163ed78709604aada715d284/README.md)。基础库与上层 Qwen4 runtime 不可混淆。后来的[上游 dd5f953 README](https://github.com/MiniMax-AI/MFlashKV/blob/dd5f95365746e640d414a53e303b31dc27c28cdf/README.md#L47-L52) 才区分 Ampere+ local transport 与 Hopper+ PureLRU；下文不列出 NVMe 启用操作。
- [Qwen4 安装兼容条件及风险](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/setup/README.md)。
- 作者模型资产固定 RadixArk/Qwen4-35B-A3B-NVFP4 [b5e5f103...](https://huggingface.co/RadixArk/Qwen4-35B-A3B-NVFP4/tree/b5e5f103d0413640b83981af5b9cb932fd0e6d53)，运行包装载后准备 FP8 投影、加载 index overlay。须核对真正已运行的专家/矩阵 dtype，而非根据 NVFP4 名字或博客一句话断言所有实际权重均 FP8。
- 本地引擎 [535540a4550d3e91683be1c195aefe964ae66a66](https://github.com/lkyprogramer/inkling-4090-engine/tree/535540a4550d3e91683be1c195aefe964ae66a66)，台账 [4090-report f977abe645978bd391c4a609a7cb4698f1647dfa](https://github.com/lkyprogramer/CodexGame/tree/f977abe645978bd391c4a609a7cb4698f1647dfa/ledger)，[v514 生产回执](https://github.com/lkyprogramer/CodexGame/blob/f977abe645978bd391c4a609a7cb4698f1647dfa/ledger/tools/q4/results/q4_sec_deploy_20261225/README.md)。当前二进制 535540a、预设 qwen4-rtx4090@1、草稿身份不变，12 项 HTTP 和经 nginx/Codex 验收通过。新研究应钉最新实际 benchmark version 并复制隔离环境，不直接更改该服务。

### 1.2 当前实际与研究去重

单卡 RTX 4090 SM89，24 GiB 显存，Xeon Silver 4216、62.5 GiB 可用 RAM（PCIe Gen3×16 pinned H2D 曾测 8.1 GB/s，GPU 实测显存带宽 946 GB/s），SSD 曾有约433 GiB空闲。Qwen4 采用 GSQ-RCO 混合精度，主要 routed experts IQ3_S 约12.22GiB、host FP8 PLE 约19.07GiB，Swift attention overlay，FP8 attention KV / FP32 index，六位 DFlash2 T3 草稿。生产 206,848-token 上限，在204,800档已验收；不是模型标称1M。高优先级主 session 与短/长子 session 同时工作，C3a 总 verify row ≤8。C2 已有 host park/restore 和后台按层拷贝，C1 unified pool 5,120 MiB / 2MiB 页。把**会话整体恢复**与正在 decode 会话的**逻辑 QSA 页迁移**严格区分：后者每轮可能有缺页，成本与正确性完全不同。

- [DoSA-FlashIndexer-Hyperopt v2](https://github.com/lkyprogramer/CodexGame/blob/f977abe645978bd391c4a609a7cb4698f1647dfa/projects/research/DoSA-FlashIndexer-Hyperopt-SM89-Exploration-v2.md) 的 DS1 是原精确 QSA score→top-k 等价性与减少中间物化，DS3 是有 overlap 后的跨行 gather。MF 不重复其目标；若改了最终选中块，是新的 target 质量问题。旧 W60 200K cold prefill score+top-k 1.0873s / 16.5177s，6.58%；相对当前 kernel 已优化，省一个索引不是数量级速度。
- 12 月 25 日交付的 LoopKV-WriterReader-QSA-CopyHeads-SM89-Exploration.md（QH）：按真实 attention head/source blocks 和同预算 gold/sham 归因；MF 与它共用独立长上下文质量和索引选择诊断，不复制测试生成器。尤其要记录 Jaccard 与真正任务指标可能分离。
- 既有 [Coda: Efficient Long-Context LLM Serving via Lossless KV Cache Offloading](https://arxiv.org/abs/2612.22688) 的 lossless offload 核查（不是 Inkling coda 层混精度文档）表明把整个远端 KV 在每轮传回来并不可行；历史 200K 两 thirds K/V 约127–175ms，远大于一轮约7.93ms。MF 的新意只是少量动态页和跨层提前预取（改变条件），并不是否定既有结论。
- Sneo/Strata/Radiance/KVarN/Precision Tail 等已研究 host copy、候选、缓存身份及压缩。现在仍保留 FP8，只有实际容量压力触发，不能只因外部项目的新名字重开旧实验。

## 2. 原项目架构及核心机制

Qwen4 40 层，每三 GDN 后一 QSA（十层 QSA）。对每个 query，原 indexer 从可见的完整四-token blocks 中挑 top512，随后实际 attention 读取对应 K/V。历史中一次选择只访问一小部分真实 KV，但相邻 token 的候选可能高度重合。MFlashKV 用 SSD 存完整历史，用 HBM 存全部小 index 以及共享热页；利用**稀疏性**减少每轮必要字节，利用**时间局部性**避免反复 I/O。

### 2.1 核心数据流

1. **Page storage**：以 4 KiB 逻辑页组织历史，作者文中单 QSA layer 四 token 的 FP8 K/V payload 正好 4096 B（其 scale 和 index 格式须单独核实）。每层保存完整紧凑索引（文中128 B/block），候选评分在 GPU；LRU 管理物理 page cache slots。同一层不同请求共享物理池，但 page identity 必须包括会话/绝对位置。
2. **L−3 prefetch**：当第 L−3 层 attention/GDN 已执行、送入其 MLP 之前，取四流 residual，用目标 L 层 HC gate 与 norm 混合并提前调用其 indexer query projection；与前一 token 的真实 query 等权融合（训练 replay 中先 FP8 舍入），以估计将来相关块。固定预取 top512（最终再选），在独立 stream 中排队缺页。实际 overlap 是 L−3 剩余的运算与后继两层等，不是三个完整 GDN 层的平均时间。
3. **L reselection**：当前层真正 hidden state 到达后，同一 indexer 计算真 query，仅给已 resident/prefetched 的本会话、本层合法页重新打分，去掉 cache bonus，选择最终 top512。可纠正预取漏项（若该页原先已缓存），但如果真正需要的页既不 resident 又未预取，就无法恢复。故这是改变目标注意力的近似策略，不是 exact/lossless。
外部的 late score_resident [CUDA #L123–L172、#L606–L612](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/src/mflashkv_qwen4_local.cu#L123-L172) 仍遍历 batch×完整 candidate width，通过目录查驻留，missing 设为−∞，跳过其 FP8 key dot；并非只扫描512个已驻留 ID。精确变体的 L 仍对完整原生 FP32 index 打分并同步补真正缺页。
4. **Index Q distillation**：冻结同一 checkpoint，其 key projection 与原 index 状态不变，只更新十层 index query，早/晚分支共享投影；教学样本复现在线 eviction 与 reselect。作者通过原 teacher attention 在 early/teacher 两个选择的 union 上重新计算，获得“漏掉某块到底有多重要”的概率目标，然后对早、晚分支各做 KL。早期错取会被训练修复，但需要检验它对真实 L 的 selector quality 是否有害。公开资产 68,160,040 B（约65 MiB）打包20个 BF16 替换张量；10,485,760 个 index Q 可更新数中 9,546,991 个实际改变，K 行和10个 attention input mixer 改变为0，并非整65 MiB都训练或新增参数。
5. **Cache bonus**：早期阶段为已 resident pages 的 score 加分，后期真 query 重排序取消 bonus。每层依据上一轮 SSD fetch count 相对目标动态调节 bonus，带宽紧的层倾向使用已有页；若过于偏向 resident 则会漏掉新重要页，必须看质量门，而不是仅追逐 hit rate。
6. **Layer-group prefill**：长 prefill chunk×layer 通常按 chunk-major，所有十层 KV cache 被平均分割，长历史重读可能产生超量 SSD read。改成 8 层一组（两 QSA），一个 group 处理全部 chunks，再将中间 hidden states 放 host，下一 group 处理全部 chunks。理论上同层全部历史更可能留在 GPU，减少读回；需要独立保证 GDN/PLE/HC、位置、草稿 tap、提交及 chunk 语义。和 decode 优化无直接关系。

一句话：先预测“等会儿可能读取的页”，提前准备；实际计算时仍重新选，但不能保证所有真正最佳候选都在准备集合内。只有在允许同步补齐精确选中块的变体中才能称同一 target。

### 2.2 作者实测：明确条件，不外推

单张 RTX5090 32GB，单本地 NVMe，模型索引改造后，每路独立文档，各场景选择每请求 median TPOT≤25ms 的最佳 aggregate throughput；SGLang 两组同 Index weights、FP8 KV，关闭 speculation。表中的括号为并发请求数。

| 输入长度 | MFlashKV FP8+SSD | GPU-only SGLang FP8 | 实际对比 | Basalt NVFP4+RAM+DFlash2 | NInfer NVFP4+DFlash2 |
|---|---:|---:|---:|---:|---:|
| 256K | 1953 (48) | 421 (3) | 4.64× | 1536 (16) | 1376 (6) |
| 512K | 1548 (28) | 168 (1) | 9.21× | 1028 (16) | 905 (3) |
| 1M | 905 (16) | OOM | 无相对倍率 | 575 (6) | 438 (1) |

平均每路 1M 的输出速度 905/16≈56.56 tok/s；512K 1548/28≈55.29；256K 1953/48≈40.69。它们**不是**相对单路 4090 的提升；同一单请求、4K–512K 的 GPU-only 对照，作者仅声称≥98% 的吞吐（不超过以后台读取为代价的近似不退化），这是最重要的适用边界。1M 的 GPU-only OOM 不是无限倍加速；另两款 engine 精度/缓存路径/spec 不同，只能作为可用性对比。

在 56×256K：动态 per-layer bonus 相比固定 bonus，SSD read 250.0→36.9 MiB/step，aggregate 552→2051 tok/s。16×1M 的 1.5GiB page cache 不到所有 KV 的1%，prefetch selected hits 96.8%，miss 3.2%。这里 hit rate 的分母是**提前选择的集合**，不是 native target 真正最优 top512 的 recall；可能高 hit 但错过重要页。质量必须用实际目标真选集合和任务去衡量。

8×1M group prefill：SSD reads 1523→2.37 GiB，约60% setup time 下降。极大收益来自避免容量过小的 scratch cache 来回读取，不能外推当前从头 prefill 仍完全在 HBM 的引擎。作者的 SSD 读取数也不能当作本机 PCIe3 流量预测。

| 作者任务基准 | 原 Qwen4 | MFlashKV | 差 |
|---|---:|---:|---:|
| GPQA-Diamond (198) | 86.2 | 85.7 | −0.5pp |
| DeepSWE v1.1 (113) | 62.3 | 63.2 | +0.9pp |
| APEX Agents v1.1 (240) | 59.3 | 59.3 | 0pp |
| Chartography (100) | 27.2 | 27.1 | −0.1pp |

作者报告四项差均小于1pp；未给逐样本配对非劣区间、实际 QSA miss 场景下失败子集与原始 model/target 的完全独立复现结果。不能称为“无损”。例如 GPQA 约200题的1个答错变化就是约0.5个百分点，并不能排除实际数个百分点差距。用户的真实任务是带工具、高推理强度、长期修改代码；仍要用本地质量合同。

### 2.3 硬件风险与边界

上层作者 [setup requirements](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/setup/README.md) 明确要求单 RTX5090 32GB SM120、driver≥580、特定 Linux NVMe/BTF/poll queue、训练六张5090。作者钉死的底层 MFlashKV 752f8fe [README#L35–L40](https://github.com/MiniMax-AI/MFlashKV/blob/752f8fef93dd637f163ed78709604aada715d284/README.md#L35-L40) 明列 CUDA local 和 PureLRU 都要求 Hopper 或更新。当前上游更新的某些 CUDA local 非TMA路径宣称支持 Ampere/Ada，但不得倒灌到作者已测组合；不能将库某个组件可指定 sm89 当成整个运行包可支持。GPU 对 raw NVMe I/O 的机制也不等同 GPUDirect HBM→SSD；原5090作者使用 4 MiB pinned host staging，SSD DMA至 host，GPU再拷到页池。PCIe拓扑、NVMe控制器、队列权限、地址映射、驱动和错误恢复都影响性能。

**本机技术储备不包含任何 raw-device 操作。** 原项目裸分区会覆写数据，即使所谓 Shared mode 仍是 raw I/O，绝非普通文件缓存。当前没有理由更改生产 SSD 的设备/内核/权限；未来也应优先从普通测试文件、可撤销的 host software tier 开始。只有另获授权、独立可丢弃测试存储时才另行评估 I/O 技术路线，不提供本机原始分区启动、绑定、卸载命令。这个隔离条件不能因为了复现速度而放宽。

## 3. 本机架构的源码级对照与容量预算

### 3.1 哪些已经存在，哪些才需要设计

| 部件 | 外部 MFlashKV/Qwen4 | 当前本机 | 适配判断 |
|---|---|---|---|
| QSA 稀疏读 | 10 层、4 token block、512 选择 | 已实现，普通/多行每 row 一个 kept list | 复用原 indexer 与 QSA；不要重写稀疏计算 |
| Attention K/V | FP8，作者 4KiB payload/block | E4M3 + 每 K/V、每 KV head FP32 scale；4,160B/block（含 scales） | 数据页不能当即严格4KiB完全匹配；定义 scale sidecar 与生命周期；作者 [attention 实际调用](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/mflashkv_runtime.py#L694-L705) k_scale/v_scale=1.0，与本机逐 token/head scales 不同 |
| 索引 | 128B/块 | FP32 128维，512B/block，另有 raw tail ring | FP32 保留是精度基线；索引量化需独立质量门 |
| HBM 组织 | 全历史索引、LRU 热页 | C1 统一 VMM pool，2MiB 物理 granules，slot 固定虚址，按连续有效 token 增长 | 不能用物理 VMM page 当成 QSA block；先软件逻辑 page table |
| 状态恢复 | 并发页池、早选/晚选 | C2 整会话 park/host copy/checkpoint；未来活跃冷页才需按 QSA 取回 | 保留原稳定句柄与事务 fence，现有 host copy 不等于 per-layer paging |
| 并发 | 大 batch 16–56 路 | C3a ≤8 verify rows，加权公平，主会话第一优先 | 禁止提升 batch 上限来伪造 MF 收益；单路、1+2 separately |
| Graph | 静态 graph 内 I/O 及目录更新 | per-shape/slot 固定地址 graph，row table 多 session 边界 | 稳定固定容量 scratch；不能动态重捕获 graph 每步或裸指针 |
| 低位表 | 公开 Index overlay only | Swift 注意力、GSQ-RCO target 不同，FP32 index | 用原生 baseline 测预测上界；不直接加载外部 query overlay 改权重 |
| Pre/decode 调度 | layer-group、GPU stream 直接请求 I/O | chunk prefill→所有层，已做主会话优先和有限分片 | group-major 只在容量压力证据成立时另行探索 |

源码入口：

- [release config 40层/10 QSA/16 true Q heads/2 KV heads ×256 和 4 index heads/1 key×128](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/config.rs#L365-L386)。
- [当前 index store、block pooling 与 score](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels-src/cu/qwen4/index.cuh#L1-L107)。完整块为实际学习的 index key，四行 mean→RMS→RoPE；四 index Q 对同一个 block key 的正分数求和；并非实际 attention 16Q head 的平均。现有 reduce-scatter 换算顺序已被验证，不在本任务修改。
- [QSA GPU 调用链](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/launch.rs#L334-L400)，[CPU reference](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/qsa_ref.rs#L87-L189)，[FP8 K/V and scales](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels-src/cu/qwen4/attn.cuh#L82-L108)，[rows dispatch](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/kernels/src/qwen4_rows.rs#L403-L458)。QSA 已经只读选中的块，开发 offload 不应让原有 kernel 全历史扫描实际 K/V。
- [StateSlot & map_rows](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/state.rs#L100-L174)：当前 K/V 逐区间映射到 slot 稳定地址，FP8 scales / index / GDN / PLE / draft 固定区映射。真实分配由 max capacity、2MiB 向上取整、snapshot scratch 决定，不是下文理想随长度连续缩放。
- [Checkpoint](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/state.rs#L65-L86)：GDN conv/recurrence、PLE conv/history、draft ring、未完成 QSA raw tail 均是已提交边界状态。只迁移 K/V 不等于完整 cache 句柄恢复。现有 [checkpoint_on](https://github.com/lkyprogramer/inkling-4090-engine/blob/535540a4550d3e91683be1c195aefe964ae66a66/crates/model/src/qwen4/session/state.rs#L606-L614) 拒绝某些 loop/native MTP/open transaction；绝不因 MF 放宽。

### 3.2 逻辑 page、实际 bytes 与 2MiB VMM 的区别

固定假设当前 FP8 KV：每 token 每 QSA 层 2 KV heads×256 ×（K+V）=1024 B 载荷，另两种 K/V ×2 groups×4B 微尺度=16 B，所以每 token 每层1040 B，10层10400 B。四 token 一块 KV=4160 B，其中 4096 payload +64 scales。Index FP32 key =128×4=512 B/block，10层每 token1280 B。下面不含固定其他 state、allocator granularity、临时缓冲、模型权重、草稿/PLE、KV graph。

| context（实际 token） | 原始 FP8 KV（GiB） | FP32 index（GiB） | 两者合计（GiB） | 若粗暴每4160 B块占8KiB：仅KV文件（GiB） |
|---:|---:|---:|---:|---:|
| 8,192 | .0793 | .0098 | .0891 | .1563 |
| 32,768 | .3174 | .0391 | .3564 | .6250 |
| 131,072 | 1.2695 | .1563 | 1.4258 | 2.5000 |
| 204,800 | 1.9836 | .2441 | 2.2278 | 3.9063 |
| 262,144 | 2.5391 | .3125 | 2.8516 | 5.0000 |
| 524,288 | 5.0781 | .6250 | 5.7031 | 10.0000 |
| 1,048,576 | 10.1563 | 1.2500 | 11.4063 | 20.0000 |

这些是算术可核下界（1GiB=2^30 B）；尤其 1M 16 并发，KV 162.50GiB + FP32 index20GiB。即使把所有 KV 移出 HBM，**只有索引就占20GiB**。作者使用128B 紧凑 index，不可把其“16×1M”套用到 24GB 本机。若换 index 精度，原精度与两种候选必须独立评估，不得同时更改 FP8 KV 和 selector；精确 FP32 index 若需要 host 分层，还得解决每步扫全 index 的数据搬运成本，另立方案。

建议两种无信息损失的软件布局对照：
- A：K/V 4096 B 合页，scale 64 B sidecar 分离（逐行 FP32 exact，保留同逻辑 version；例如 1M 全层 scale 160 MiB，可按需留下在 HBM）。同一个 page handle 绑定唯一 scale range；payload 与 scale 都完成且通过一致性检查才 publish ready。
- B：多个 logical blocks 连续聚合为较大普通文件记录，覆盖非对齐 scale，减少 padding 和小 I/O；先评估额外读入无关 blocks 的放大，再决定读取粒度。连续布局本身不修改选中的集合。不能把 VMM 2MiB 映射直接变成 4KiB 精细物理映射。

当前 C1 的固定区按 max capacity 分配，与上表的“逻辑当前长度”不同。比如同一 1M capacity 下短 session 的 idx/scales 若依然按 cap 预留，要付出全额 1.25 GiB index，而不是按实际长度；技术储备应拆分逻辑有效数据和物理承诺，报告实际页映射、page table、fixed-per-slot、scratch、每任务峰值。不能虚计其他空余内存。

### 3.3 真实工作负载的容量场景

| 场景 | Raw KV（GiB） | Raw index（GiB） | 解释 |
|---|---:|---:|---|
| 主会话 204800 | 1.984 | .244 | 原生产基线，不迁移 |
| 主204800 + 2×92160 | 3.769 | .464 | 合计4.233GiB 原始数据，仍须核查每 slot 固定408MiB、snapshot104MiB等实际预算 |
| 主204800 + 3×92160 | 4.662 | .574 | 合计5.235GiB，未计固定/粒度；旧台账实际6808 MiB vs5120MiB 有1688MiB缺口（不是单个原始 KV 数） |
| 单512Ki | 5.078 | .625 | 单 KV 就接近现池上限，须新容量合同 |
| 单1Mi | 10.156 | 1.250 | 完整 KV 上 system RAM 仍可考虑；避免 raw SSD 是合理首选 |
| 2×1Mi | 20.313 | 2.500 | host 还需约19GiB PLE、OS、草稿、复制 staging，不能忽略内存带宽与 NUMA |

优先判断容量需求：当前生产 204800 + 子代理恢复已经接近最终用户实际。如果实际 admission/park/prefill 重算没有问题，**不启动 active KV paging**。若未来单个 1M：模型 positional/rope/分配配置、mask、API max context、cache identity 必须另做真正长文质量，不是简单提高 cap；32K→128K→200K→512K→1M逐档实测。本项目既有 FP8 质量仅至当前已验收档（更大不推断无损）。

[原始 C1 台账](https://github.com/lkyprogramer/CodexGame/blob/f977abe645978bd391c4a609a7cb4698f1647dfa/ledger/tools/q4/results/q4_kv1_20261222/README.md#L13-L18) 明确 2MiB 映射只计 K/V payload，FP8 scales 已与 index/GDN/PLE/draft ring 同计每 slot 约408MiB 固定区；[C2 admission](https://github.com/lkyprogramer/CodexGame/blob/f977abe645978bd391c4a609a7cb4698f1647dfa/ledger/tools/q4/results/q4_kv2_20261222/README.md#L15-L22) 的历史近似式 M=512N+40Σceil(tokens/4096) MiB，不含动态增长 reserve：主204800+2×8192=3696MiB、+2×32768=4176、+2×92160=5376（缺256）、+3×92160=6808（缺1688）；两等长子会话静态理论容量上限各77,824 tokens（20档合计5136MiB），真实因增长 reserve 更早到顶，按实际驱逐/等待触发。不要把每 slot 已计的 FP8 scale 再加一遍。若保留 GPU scales、仅分页4096B原始 payload 是最保守的精确首选。

### 3.4 Miss 流量预算：每轮、每层、跨并发分别算

单 query row，每层选择至多512 blocks，10层总上限5120次逻辑页访问。在 4160 B/page（含 scale）的简化条件，不计同 layer/group/row 的去重与物理页读取放大，若 p 为实际需要从慢层补齐的 miss ratio：

bytes_per_row = 512 ×10×4160×p；理想 pinned H2D 时间 ms=bytes / (8.1e9) ×1000。

| p | 缺页数/row（期望） | MiB/row | H2D 理论 ms/row |
|---:|---:|---:|---:|
| 1% | 51.2 | .203 | .0263 |
| 3.2% | 163.84 | .650 | .0841 |
| 5% | 256 | 1.016 | .1315 |
| 10% | 512 | 2.031 | .2630 |
| 20% | 1024 | 4.062 | .5259 |
| 100% | 5120 | 20.312 | 2.6295 |

单层单 row 无驻留的512-block上界 2,129,920 B/8.1GB/s≈0.263 ms；8 verifier rows 若同物理层与同身份全重合到不重合，union 为 0.263–2.104 ms 理想拷贝，且还没计 host gather、等待等。这是按行 union 的冷读取范围，不是实测 3 层窗口或 8 路必然分散。

这些只是**全层累计 payload/理想传输**，实际还有 SSD random-read IOPS/服务时间、提交/完成队列、额外 scorer、设备 DMA、row grouping、等待最慢缺页、预取错误、拷贝跨 NUMA、PCIe contention。作者96.8%命中不是当前场景的已测 p。假设 8 verify rows/7.36 ms、p=.032 且完全无去重，则约1311页/轮→178k 页/s、约0.74 GB/s 加 overhead；不声称用户 SSD 能做到。对于实际合批必须取 (layer, slot generation, block) union 计真实 bytes、按各 row 自己可见性使用。不同会话绝不能因为相同 block index 而复用页。已有的跨行 selected overlap 不等于降低真实 DRAM 或 PCIe 流量，须实际 timeline。

L−3 的有效覆盖窗口由真实同一 row group 从提前取样点（该层 attention/GDN 已完成、MLP 尚未）到目标层消费 K/V 的所剩计算时间决定：W_l = t_need(l)−t_enqueue(l)；观测 fence 结束时间 F_l；暴露等待 max(0,F_l−t_need(l))。把 predictor/selector 额外 GPU kernel 耗时、CPU调度和 fallback 都计入关键路径。不用总轮次/40粗算每层窗口，更不能用理论峰值作为可隐藏时间。只有 P95 的 exposed stall 显著缩小且质量门过，才能说预取有实际价值。如果使用未来真实选块（仅 oracle）按同 deadline、真实 union 和软件服务时间模型都无法及时完成，则不训练索引、不实现真实 host/SSD paging。先把这个停止判断作为 trace-only gate。

### 3.5 作者的源码薄层与训练证据（固定 revision）

- [weights/models.json](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/weights/models.json#L8-L23)、[权重 NOTICE](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/weights/NOTICE#L7-L13)：准确的可训练张量/变更数量如上。不要把 65MiB 文件大小称为参数开销。
- [engine/scripts/lookahead.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/lookahead.py#L53-L71)、[engine/scripts/early_index.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/early_index.py#L28-L46)：提前 query 依赖目标层 HC/norm，不能直接把任意 earlier hidden state 传入原精确 QSA。具体采样点取 L−3 attention/GDN 后的 four-stream residual，早于 MLP。
- [training/joint/replay.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/training/joint/replay.py#L29-L76) 模拟 sealed pages、前一真实 query 和当前 early query 各一半，FP8 rounding；当步刚封页只作为 late 候选（[#L103-L119](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/training/joint/replay.py#L103-L119)），不能把新封页偷给 early branch。
- [training/joint/model.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/training/joint/model.py#L68-L86) 在 teacher 集合 ∪ student 提议 ∪ 当步新封页上重算真实 teacher attention 质量，构建 routing target，不是简单要求 student 复制 teacher 旧 top512。[fit.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/training/joint/fit.py#L176-L190) + [更新项](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/training/joint/fit.py#L217-L224)：只更新 Q，并联合 language KL 与 routing KL；early/late 两个 routing 项各0.5。它的真正创新是使用同一 projection 适应两个输入时刻，而非只计算预测 overlap。

## 4. 未来技术储备路线 1：先软件 oracle，保留原目标行为

### MF00：CPU 事务、布局与 cache simulator

[待验证] 补入 [HKV 容量反例](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#budget)。把 4,160 B 完整逻辑块、K/V 各自的 VMM 页、固定尺度及索引区域分开计。按每层每次消费同时输出逻辑去重字节、整页回填字节、紧凑暂存峰值和页归还后可新增的会话。2 MiB 粒度下一片 K 或 V 页跨 1,024 个逻辑块，稀疏需求也可能打到所有页。若整页均需保留，不把逻辑选块率当成池容量收益。

建议新实验目录 ledger/tools/q4/mflashkv_reserve/（不代表当前存在），文档 contract.json、oracle.py、fixtures.json、test_mflashkv_reserve.py、report.md。复用原 T63-A manifest/receipt 规范；不覆盖现有 C1/C2/C3a、DS1/QH 或已登记质量结果。

**输入合同**：每 layer、session stable ID + generation、已提交 absolute position、block id、K/V payload 与 scale version、index_key identity、state/target identity、tail length、row ancestor/transaction ID。每条 trace 记录 before-cache set、早选 set、真实 native top512、late set、缺页/evict 状态；host tier 只取已提交页，tentative verify rows 管理在独立 shadow slots，最后 accepted prefix 提交。

**CPU minimal functions（建议接口）：**
- logical_page_id(session, gen, policy, layer, block, commit_epoch) -> PageKey；
- pack/unpack(payload[4096], scale[64], metadata) -> checked payload 和 FP32 scales；validate_fp8_shapes 带 exact bytes；
- select_topk(scores, visible_blocks, stable_tie_rule, k) -> per-row list；引用原 CPU qsa_ref 的比较与 mask，真实 shape 再扩；
- reserve(cache, PageKey) -> Hit/LoadToken/Fallback（只有 physically READY 才算 hit）；
- complete(loadToken, generation, epoch, payload_version, scale_version) -> READY/Drop，并保留 I/O fencing；
- pin/unpin/release/evict：禁止 eviction of active/verified/in-flight/pages read；取消/rewind 必须 drain 或等待 fence 后复用；close 回收；
- replay(rows, policy, capacity, io_service_model) -> per-layer miss, bytes, selected recall, wait distribution, corruption_count。

**状态机：** ABSENT→RESERVED→COPYING→READY→PINNED（可多 reader）→READY→EVICTING→ABSENT；未提交页 PRIVATE 不加入全局目录。目录 reservation != 内容已正确到达；只有 payload+scales 完整并 fence 已完成的同 epoch 才可读，乱序返回用 token/version 检查拒绝。单卡多 session 也不共享未证明相同的 writer/cache。出错要保留现有 baseline 或 clean fallback，不把指向未映射 VMM 地址的 stale pointer 交给 kernel。

**正负控最小集：**
- 同一逻辑页 2 次请求，ready 后才合并；相同 block number 不同 session/layer/gen 不合并；两个同形状但内容完全不同的 fixture；
- payload先到 scales晚到、scales version错、旧复制在 cancel/reuse 后完成、eviction at pin、双请求同页重复 miss、池满无 evictable page、失败 copy、重复 completion/release；每项应拒绝/安全 fallback；
- 0..3 tail，cross 4-token boundary，2051/2052、4095/4096/4097；不同 shape/offset 的同分排序；accepted 0/1/k、reject、EOS、回退再 append。所有合法页均来自真实可见 causal prefix；early branch 不读取尚未封页，late 加入当步合法新封页。
- CPU oracle 做 deterministic hand-check + 随机 seeds（建议 3000，沿现有随机操作验证思想）。故意破坏状态转移/scale identity/slot generation 的版本必须失败，不以 0 mismatch 的空负控通过。记录用例总数及覆盖分支、首次异常和 trace。

**通过门：** 原生精确 selector 在全 resident 模式与 qsa_ref 相同；业务状态全通过，错误故意注入均被检出。仅 CPU PASS 表明合同自洽，不是 CUDA、实际 I/O 或绕开数据保护的证明。先保存小型结果，不执行实际存储或 GPU。

### MF01：预取能力模拟（不增加新权重）

[事实] [第三批 CPU 回放](CPU_Third.md)已用同一历史短前缀的两层验证旧选集代理。即使每行更新，第 3、39 层也仅覆盖 86.862%、86.847% 的当前完整块引用。每 32 行更新且另保最近 256 个完整块时，冷需求覆盖降至 70.848%、69.701%。本组没有时序或带宽，不能替代 E0、E2 和 E3。

[待验证] E1 增加按 1/8/16/32 个已提交行更新的对照。先固定快照、预测列表、实际需求、传输预算和缓冲上限，只改同相发起、按层错峰、错峰加异步。层内必须按当前行的完整精确索引补缺。单列截止前到达的有效字节、过期结果、等待后才拿到的字节、误读间隙和补读暴露，不能用 future 返回次数作命中数。再独立试用高分块的后继和近期块**仅作预取**，在同字节预算下和 E1 比较。若它们直接参与注意力，转入 A 类对照。[HKV 的三种近似及验证边界](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#path)说明了为何即使每步刷新也要检查选集。

**第一要回答的问题不是“hit rate 能达到96.8%吗”，而是实际当前 query 需要的页是否来得及进入现有池，且当前任务没有掉质**。

模型：同一原生 target 的真实 index / target probability；在仿真里不改变 weights，用来源完全可控的合成任务建立 trace，必要时在另获批准的非生产 ordinary diagnostic 中读取少量 QSA layer、几个指定 query 位置、提供 raw selected list/early/last-true query。禁止读取现存生产请求原文和已保留训练数据；初始只用合成/公开 prompt，旧 q4_kept_recall.py/needle/QH gold-sham 工具可复用。使用现有 --dump-layers/--kept-only 时，限制返回量，探针开销不得计为部署 throughput。

矩阵如下，优先 CPU 模拟 cache list/residency，无实际 SSD：

| Arm | early proposal | actual consume 行为 | 估计意义 |
|---|---|---|---|
| N（理想全 resident） | 无 | native full-index top512 | 精确性能/质量基线 |
| E0 exact-demand | 不提前 | L 层准确 top512；缺页同步完成再消费 | lossless 的上界成本 |
| E1 previous-only | 前一个 committed token 的真实 top512；无历史则 cold fallback | 真实 L full-index top512，同步补缺 | 不训练，不改变目标 |
| E2 overlap predictor | 前一真实 q、L−3 shadow query、两者平均（各分臂，实际 HC/norm）；同一 k | 同 E1，缺页仍同步补齐 | 测提前选择能隐藏多少精确 I/O |
| E3 oracle | 提前知道 L 真 top512（未来数据 oracle，严禁上线） | 精确 consume | 最乐观上界；如果它也不能降低等待则停止 |
| A1 cached-only reselect | 同 E2 | 仅在合法 resident/prefetched pages 重排序512，不补外部 miss | 近似性质与质量风险，与 exact E2 严格分表 |
| A2 adaptive bonus | 候选使用 resident bonus，按每层实际 reads 反馈调节 | 同 A1，late 不加 bonus | 量化“高 hit 但少召回”的风险 |
| A3 budget matched | 调整预取 k 或同 bytes baseline，不改变 L 的预算512 | exact or approximate 分别定义 | 公平比较 I/O、score、quality |

L−3 query 对未就绪 next hidden 的预测是可复用设计；本机四流 HC 接口不同、Swift overlay 不同，先从原目标层映射出 early operand 参考，不推测同 shape 即同 distribution；若无法安全读取正确 early representation，先用 previous-only 和 oracle 上界，不能伪造真实数据。

**固定工作量：** 8K/32K（排除小场景额外 overhead）、128K/200K（原生已验收范围），不同 prompt（代码、重复函数/符号、变量依赖、多轮公开工具、长检索和重干扰等）。先 32 independent worlds×2 variants，少量先导；Cache pool 0.25/0.5/1/1.5/2 GiB 热页（按实际 payload 和 sidecar 重新核算），capacity ratio 与 page count separate；单 session、主1+2 child，total verify rows1/2/4/8；短子代理到达时主请求不能 starvation。对每次模拟同时保留 current-trajectory native truth 和 hypothetical changing trajectory 两种口径（后者需真实模型重新 prefill/自由生成才能确定质量）。同一 row 的多个 query/head 不作为独立统计单位。

**核心指标：**
1. Prefetch hit rate=early selection already resident / early selection count；
2. 真值覆盖率=|native top512 ∩ ready at deadline|/|native top512|，以及 miss 的 teacher attention mass（真实内容 head，不等于 4 index heads）；
3. 候选 precision、重复预取和无用 load、cold/warm cache、eviction/reload、region bytes、组内 unique misses；
4. decode ready deadline 暴露等待、每层/主会话 P95、I/O 队列 backlog，预测、实际 score、同步 fallback 是否增加原路径 wall time；每层首个 consumer 前的精确唯一块 ready bytes、late/wasted bytes、每 row 丢失真块数，同时报真实 critical-path stall。
5. 目标 logit NLL/KL / 首次错误 / 真实正确率、QH gold/sham，低概率但关键源的缺失不能被整体 hit rate 淹没。

量化 gate（建议实施前冻结）：oracle E3 相对 exact-demand E0 无法减少 ≥0.25ms/round（参考旧每轮成本量级）或 ≥5% 实际预期端到端时间，且没有容量目标，则停预取；prediction E2 需在独立数据上至少达到 80% 的 oracle 可隐藏字节比例、P95 exposed wait 明显少于 E0、主 P95 不变；**即使达成仍不能证明实际 GPU 延迟改善**，只选择有希望进入 MF02 的组合。对近似 A1/A2：先把 miss mass/长上下文错误及 hard retrieval 的 recall 当筛选，只有配对完整任务相对 exact 基线非劣（95% lower≥−3pp，任一域点估下降>5pp停止）且真正有吞吐收益才可讨论部署。不能以预测 hit 98% 作为质量通过门。CPU 负控：已驻留 A1…A512，early 又选这 512 个，hit=100%；真晚 Q 用冷页 X 替换 A512，假定 X 承载该行35% attention mass。cached-only 漏 X，集合 recall 511/512≈99.80%，但仅保留65% mass；exact 必须补 X。这是构造逻辑反例非实测，作为 oracle 单测。

### MF02：条件性 host-memory exact paging（先不使用 SSD）

前提：C2/现有统一池出现实际容量缺口、重算/等待已有原始回执，MF00 CPU 合同通过，MF01 的 exact-demand E0 预估成本在允许范围内。原目标质量不能牺牲。更保守的首个物理原型是每层 host-backed logical page cache（pin staging，受控容量、事先分配固定地址），真实 L 先做 exact index，不在 GPU graph 外发明大 LRU 框架；缺页才搬对应原始 FP8 payload/scales，完成后用原本 attention 读取正确逻辑列表。初始不改生产 scheduler、不改 selector 分值、不量化 index、不增加上下文上限。

架构：
- layer resident directory 映射稳定 PageKey→payload slot (device pointer + scale_id + ready_epoch)，每 query row 指定强身份，实际页写入只在 committed token 满一块时转移，raw tail 一直本 session 保存。
- Host memory 是权威 backing store（只对 committed 历史）；不得将只有在 GPU 的活跃块提前 evict。写页和 H2D 都显式完成 fence 后 publish，双缓冲只在明确所有权时复用。与既有 C2 host park 不是同一对象，复用其 transaction/ownership 测试思想；不能让二者同时迁移同一内存而没有唯一 owner。
- 4KiB/4160B 逻辑 page 的聚合与 host pinned staging 避免每 block 一次昂贵 API 调用；先模拟/测带宽 deadline，比较 contiguous 批量拷贝与 scatter-gather。若没有测到成片 stall，不引入 device-side I/O。
- 现有 K/V FP8 tensor 和 index scales 在固定虚址上，当前 graph 直接以 block IDs 寻址，active paging 要新增页表/gather 适配，否则未 resident block 指向无效/未映射地址；禁止重映射已捕获 graph 正在读取的指针。F32 scale sidecar exact；尾部使用原合法存储和 rollback contract。
- 代价归因：只改变 backing & transfer 的 E0；在完全相同的 bytes/capacity/fixture 上加 previous-only E1，再加 L−3 E2，是否有足够可以隐去的窗口。先单请求 plain：8K/32K/128K/200K；只有单路与现路径精确一致和恢复正确才加真实 multi-row verification；不要一次开 1M、树草稿和多个长 session。
- 由于当前主+子 C3a 最大8行，并非作者 batch 数，必须把 prefetch 绑定每 row 的 absolute logical position 与 session generation，不能把全部 row 的上一 query 混为同一序号。动态合批、重排前后 canonical PageKey 一致；不同 session 的相同位置绝不命中同一条。

**正确性与代价标准**：
- 对 E0/E1/E2，无论 hit/miss，L 最终用原生真实全索引 top512，精确保持原模型。若所有确定性条件一致，plain/spec greedy 相同（按本机既有核 bitwise 合同和已知 shape rounding 噪声处理）；随机采样需遵守精确 target 分布合同。任何错误结果、未完成 page、被拒草稿写入泄漏、错误 session 复用，均 hard FAIL。
- 真实 200K 容量压力复现：记录正常原 target 的 park/wait/rebuild 成本，再比较 host tier。若原路径无需迁移，不为展示速度而人为减 baseline GPU 容量；可另设相同 capped pool 压力测试明确属于未来条件模拟。主、子工作量和 arrival pattern 固定，main P95 ITL/TTFT 不退化>3%（实效合同），总体 failure-inclusive time/success 质量非劣，真实容量节省≥512MiB 或可准入过去不可能的主+2/3子组合（上下文与输出预算不能缩水）。
- 研究原型保守限制 host 主存、pinned bytes、scratch，按实际剩余62.5 GiB RAM 扣除 PLE约19.07GiB、模型、服务、OS及 allocator，建议首档 host tier 2–4GiB、staging 4–64MiB、容许容量按测量逐级批准。不是固定保留 4 GiB 显存的规则；如果实际不足，停止或回原路径。

### 4.1 一个不能遗漏的移植风险：作者并非动态多 session runtime

[外部 mflashkv_runtime.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/mflashkv_runtime.py#L236-L250)、[prev query 存储](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/mflashkv_runtime.py#L558-L571)、[decode 调度](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/mflashkv_runtime.py#L637-L661) 明确假设 batch 行从 prefill 到 decode 不换序；prev 真实 Q 存在 [layer,:bs] 位置，不是 request ID。作者 [serve.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/serve.py#L25-L61) 按批一次 prefill→generate→整批返回 Unix socket，不能据其吞吐推断 Pi/Codex 流式、持续入场、主 session 优先、取消与停车。外部 offload 分支只 .is_decode()（[源码](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/mflashkv_runtime.py#L620-L621)、[#L675-L679](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/mflashkv_runtime.py#L675-L679)）；它没有本机 DFlash2 multi-row verify 的证据。

因此本机 prev-query table 需要 (session stable id, generation, layer, committed_position, target_id, optional pass) 作为身份，**只在 commit 时推进**。speculative 各 row 的 q 可以暂存在事务 shadow，不允许 rejected row 写回上一 query；会话恢复后如果没有合法该层上一真实 query，退化 current-only / no prefetch / exact-demand，绝不沿用其他 session 的同 row 槽。一次验证 8 行不能简单预测 8 个未来 row 的真实 q，target/DFlash2 的状态依赖要另行构造受严格祖先约束的候选。先 plain、后 spec 单行、最后 multi-row，遇到模型/会话身份不明时 fail closed。

## 5. 未来技术储备路线 2：双时刻索引蒸馏与 cache bonus

### MF03a：训练前先取得有价值的失配样本

只在 MF01 发现早期预测对目标真的重要（且 previous-only / 原生 shadow baseline 差距可修）时才启动。外部 overlay 面向其 RadixArk 路径；用户的 Swift HC、FP8 scale、target mixed precision 及 DFlash2 T3 权重可能使 early/late query distribution 不同。公开 65MiB 资产可作为参考实现，不能直接更新生产索引。若要复现需明确原始底座和适配器身份，另在合法兼容权重/训练环境上测试；本任务不下载模型和训练。

**最小离线对照**：
- T = 原 native target，完整 history exact index；
- U0 = 未训练原生 indexer，previous-only/current early predictor；
- U1 = 早期轻量 ridge / low-rank remap（保持晚期原模型不改）；
- U2 = 两个时间点共享 Q projection，仅早期 route KL；
- U3 = 共享 Q projection，early+late route KL，匹配算量/训练数据预算；
- U4 = U3 加 LM output KL，近似作者合同；另设晚期-only control、原生 indexer exact baseline，不按训练集最佳挑选；
- U5 = 如果共享头造成真实 late 功能损害，才比较独立早期 query head 的等参版本；额外参数/存储、GPU latency 必须计入。

冻结 teacher 全部权重、tokenizer、原始 K index bytes、HC/norm，若改了 key projection 就改变缓存格式，不在这条路线内。Teacher 通过完整真实 query / full history 的 native top512 评估；student 模拟 early prefetch、有限快层、cache eviction、late reselect、当步新封页。将 teacher 选中与 student 候选、合法新封页并集，在相同 token/合法位置重新计算 teacher attention mass。teacher 是多个实际 attention head 的信号源，学生是 4 query index projection，不能把两个 heads 的逻辑混用。可以利用 QH 对少数真实内容头漏选的已冻结诊断，防止只学平均 attention mass 而牺牲 copy 任务。新损失若显式按 head 重加权，另归为新变体，匹配预算、不在主对照悄悄加入。

建议先 CPU/saved synthetic feature 小规模 ridge 检查（64→256→1024 独立 clips，按 world split）；当信号成立、数据能合法通过激活 reference 取得，用户再决定是否训练真实 10.49M query 参数。64/1024 个 clips 与作者的六卡训练规模不同，不能声称“少量校准即可达到原论文”。对所需 GPU 周期先小样本测训练每步时间；没有合适训练资源不自动借用 Colab 或停产。

**质量**：每个 checkpoint 与各个策略 Own prefill 后独立自由生成，单凭 frozen teacher replay NLL 不支持实际部署。至少覆盖已验收 8/32/128/200K（只有长档均能运行才向上扩），QH 干扰复制、源位置跨 block、两跳/多轮工具、更正/不可答、现实代码隐藏用例和普通聊天，按 prompt/world 配对和置信区间。训练、超参、cache budget、threshold dev、holdout 严格分离；不读取 private production retained data。权重身份轻微变化也让 cache/response target identity 改变；同新 target 的 plain/spec 一致性另验。失败或真实非劣不成立则不向后扩。

### MF03b：Cache bonus 的受控闭环（必须与训练分开）

作者 [qwen_pack.cuh](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/src/qwen_pack.cuh#L29-L69) 的归一化 cache bonus 近似写为 (0.15+price_L)×max(mean_valid_score,0.1)；在线 price 根据缺页数相对 min(16B,D−1) 的目标，按 512B 归一化累加并截断为非负（这里 B 为 batch，D 为 I/O queue depth，具体定义见[控制更新](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/src/mflashkv_qwen4_local.cu#L578-L586)）；训练 replay 只有固定0.15，无在线动态 price。因此本机应将“训练适应缓存”与“按层反馈控制”各自单变量消融；**不要照搬16B预算**，改由实测 deadline 与给主/子会话的公平资源决定。

设计安全控制：每 layer 以真实 I/O backlog / fetch bytes / exposed stall 为反馈，设独立上限、anti-windup，给缺失必需页保留同步 fallback；exact 组 bonus 只影响 earlier prefetch，不改变 L 真选，近似组独立明确。但当误选严重时，不能靠price无限提高到 100% hit 并丢掉重要 token。依据每个 world 的关键源 recall/任务门约束，而不是只看全局均值。冷启动/reset/slot reuse 必须 reset 或按明确 identity 恢复，不能用其他 session 的动态参数改变新 session。

实验等预算组合：固定0、固定 dev 选定低 bonus、adaptive；每个 baseline 使用同 cache capacity 和实际允许 bandwidth；比较同 predictor、同权重、相同 arrival schedule。分别报告 KV 实际读取 MiB、候选 recall、主尾延迟、总吞吐、质量；先 exact 模式验证不会改变 target；若启用 cached-only 近似，必须独立新 target 质量门。作者 price[layer] 和 cache 跨请求共享，可能令相同请求的支持集因邻居/取消而变化。本机同盐同输入需跨单独/乱序/高压邻居对照 token、tool 和 sampling；不同 salt 即使物理前缀相同也不能绕过已有缓存隔离合同。真 exact fallback 让命中状态仅改变等待，不改变输出。Per-row 和 per-layer budget 对齐，动态 row 数不能让固定预算误伤主会话。

## 6. 未来技术储备路线 3：Layer-group prefill 的真实成本

### MF04 触发条件与依赖

作者 [page_window.py](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/page_window.py#L140-L168) / [group schedule](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/scripts/page_window.py#L189-L221) 的关键要求：组内至少容纳一请求一个完整 QSA 层（具体 group-size 受池容量约束），PLE 只允许在前4层范围，组边界仅一块 pinned BF16 four-stream residual 缓冲反复使用。不是完全无代价打乱循环顺序。

等价性条件：
- layer-major prefill 在第 ℓ 层处理所有 chunk 后，下一层可以消费完整按 token order 的输出；但 GDN 递归状态必须按**每一层、每一个请求、真实顺序**推进，不能让另一个 session 或 later layer 的 state 替换它。
- 每组的 QSA 完整 block index pooling、尾部 raw keys、RoPE 相位/绝对位置、mask 都按原始 logical positions；任何新封页未 finish 不允许进入 ready list。需要在当前层的 chunk 内、跨 chunk 因果合法，未来组的缓存不能提前泄漏。
- PLE ngram/conv、GDN/SSM、HC 四流、FP8 scale、后续 draft features 必须保持严格相同语义。DFlash2 tap/hidden 读出不能因 last group shortcut 漏掉；spec tap 若 runtime 不能逐组正确存储，只用 plain 实验，不宣布已经支持生产 DFlash2。
- coda 最终 logits 和输出只在所有组完成后返回，HTTP cancel、限额、停车会话仍遵守现有 service time 约束。group-major 可能长时间占用主任务，引入公平性退化；不得通过迫使其它会话等待来提高统计吞吐。

**成本模型**：假设作者 H=2048×4 streams，BF16 边界输出每 token=16,384 B。容量 N 时：
- 200Ki-token：pinned 边界缓冲 3.125GiB；
- 1Mi-token：16 GiB；
- 5组有4个边界，每边界 D2H+H2D（仅单块 buffer 反复复用，不是每组留一份）。200Ki 累计 25GiB，1Mi累计128GiB；已测 pinned H2D 8.1GB/s 仅算四次 H2D 下界，200Ki 约1.66s、1Mi 约8.48s。若两个方向均8.1且串行，约3.31s/16.97s（D2H 实际未测，不能当预测）。若本机实际 HC 中间保存是 FP32，单 buffer 至少翻倍；降至 BF16 会改变数值，需独立质量门，不能被当 exact control。
- 主存 62.5GiB 中 PLE约19GiB、模型/allocator 与系统已经占用大量；1Mi 额外16/32GiB pinned 可能吃掉 host KV 的分层空间。实际内存规划以 GPU/host RSS、pinned residency、memop bytes、高峰并发与真实边界吞吐为准。不要按作者 128GiB 累计传输误写为常驻128GiB buffer。
- 非满容量场景的 existing chunk-major 不发生 SSD reads（KV 全驻）。此时新增边界传输净增秒数，是负增益；**只有冷页反复重读导致 setup cost 大于跨边界传输+调度成本，group-major 才可能有优势。**

### 6.1 CPU 与隔离原型

先用小 H/小序列的 deterministic per-layer recurrent+attention toy 模型，执行 chunk-major 与 group-major：6/8/16层、group 4/8/16、chunk 1/3/4/7/8，校验 fixed logical positions、conv/GDN state 和每层输出；故意交换两块、漏最后一块、用低精度 boundary buffer、跨 session 交换 residual，负控必须产生不一致。将实际模型必要的 tap/辅助持久状态列清。模型内存足够时两种调度只作为等价性测试，不能声称改善。

GPU isolate（仅另行批准）先 short 8K 全驻，比较真实 FP32/BF16 合法 boundary 的 same-shape 数值，必要时分层诊断首次偏差；再使用一致、受控的小页池和**普通 host memory**模拟大量慢层容量压力，先测当前 chunk-major 已知重读次数及关键路径，再测 group-major。在未出现重复读取前停止，不加入生产；若出现缺口再调 group=4/8/12（必须与实际 QSA/GDN/PLE 结构相容），控制 buffer 上限并比较 cold/warm。每个候选保持相同权重/精度、相同逻辑/实际预算和输入，trace 写入/readback bytes、boundary bytes、TTFT、GPU span、peak host/pinned、foreground fairness。

**采用门：** 原目标行为与原生同调度的质量/并发门一致；实际省的 prefill wall time 至少≥10%、CI lower>0 且算完整 boundary transfer/CPU/GPU 同步与 scratch；主请求 P95≤+3%，取消和恢复正确；实际业务已有需要更长的 cold setup，不能从作者16M总 KV场景直接外推。若没有重读热点或者跨边界开销更大，正式记录 NO_BENEFIT，继续原 chunk-major。

## 7. 未来储备路线 4：仅在主存不够时才研究普通文件 tier

用户问的是技术储备而非部署。单 1M 的原始 KV≈10.16GiB，现主存可能足够放一份；先用 host memory（考虑其他模型/PLE/工作区）。只有真实业务目标使主存/PCIe 都不够（例如多路1M，而非当前200K+短子代理），才进入 MF05 独立评估：

- 默认后端只用**普通测试文件**模拟：文件内顺序写、逻辑 block offset 的 metadata、受控异步读、性能计数；采用现有文件系统、可删除隔离目录，不接触 device node/分区/驱动。cache slots 先通过 CPU 模型和普通 host-copy baseline 验证。
- 选定持久格式必须显式记录 endianness、checkpoint/policy、precision、page format version、session/generation/layer/cap、payload/scales checksum、commit marker。旧 target/cache 文件不可在新 policy 下继续使用。错误或中断只重算受影响 prefix，设备失效不读未验证片段。
- 设 disk_space、文件 size、每请求写入 budget 和磁盘寿命估算：若写出全部 KV，单 1M 约10GiB raw；多路长 session 或频繁 eviction 的累积 writes 取决于真实新增 token 及 recompute，不从“只读96.8%命中”推断低写入。实际 SSD read/write IOPS、队列时延、带宽与共享 PCIe/OS 带宽必须测，若主机已有其他服务则禁止使用其生产存储做压力试验。
- 若必须研究 GPU 发起 I/O，可作为另立硬件 feasibility 文档（具体卡、拓扑、库版本、许可证、隔离盘、故障安全与回滚），仅当普通文件/host tier 证明显著 bottleneck 且真实用户需求出现。不要改驱动、不要对任何裸设备做读取或写入实验；本文不附 destructive commands，也不尝试越过原 upstream 的环境检查运行 SM89。
- 在软件后端必须观测主请求 P95、deadline 失败的 safe fallback、内存/I/O 的高水位；failure-inclusive seconds/success 与成功率一起比较。cache hit rate 高却无法按时消费或技术不可运维则结束。

## 8. 全局验收、性能合同与回滚

### 8.1 可执行的研究目录与产物（只建议，不修改仓库）

建议实验在隔离 worktree 新建 ledger/tools/q4/mflashkv_reserve/，按阶段建立 mf00_cpu、mf01_trace、mf02_host、mf03_index、mf04_prefill、mf05_file 的子目录，不更改主线计划和旧实验的 verdict。可复用当前 loader/CLI dump + T63 manifest 脚手架。真正实现前先检查最新源码 path、AGENTS.md、preset、GPU窗口和证明其需要；本文的函数和 flag 名为接口提案，不是已有命令。

| 文件 | 最少内容 |
|---|---|
| run_identity.json | git engine/build/ledger SHA；target+overlay/quant+tokenizer+DFlash2 SHA；精度和 ABI；GPU/driver/clock/host/PCIe；preset；block大小、tail、ctx、slot/generation |
| prereg.json | hypothesis、baseline、candidate、工作负载/预算、主要效应、seed、样本数、通过和停线阈值 |
| synthetic_worlds.jsonl | world_id、family、split、prompt seed、source token/block位置、真实答案和判题；仅新合成/公开数据 |
| pages.jsonl | layer、session pseudonym、generation/epoch、absolute block & pos、row ancestor、prefetch/actual sets、ready/pin/evict、K/V+scale版本、missing/late/wasted/deadline |
| timing.jsonl | prefill/input、TTFT、ITL、draft+verify+rollback、稳定 state、capacity rejects、copy bytes/host pin/GPU峰值、cache miss停顿、完整端到端、失败原因 |
| manifest.sha256 + verdict | CPUs/fixtures/raw receipt hash、通过数/总数、未执行/缺失、GO/HOLD/NO_GO/INCONCLUSIVE、与上期比率；明确作者数据、本机已测、模拟、估计 |

未来 feature 设置拟为 research-only CLI，例如 --research-qsa-tier={resident,host-exact,host-lookahead,host-approx}，--research-qsa-prefill-groups（尚未实现，不可直接用于启动现有二进制）。默认 resident、cache identity 版本化；当前 preset 的未知 ASTRAL_* 行为 fail start，不新增不明环境变量。OFF 在原 scale、draft、context、seed、batch schedule 下必须和当前产线一致。一个候选要通过单独 build/profile，不交叉组合多个新的优化而无隔离消融。

### 8.2 工程完整性测试与真实任务

- CPU：数据几何、layout roundtrip、FP8/FP32 scale 精确、page directory 与引用计数、缓存身份、tail 新封页、mask、同分排序、late/wasted bytes、预算/不足；错误注入和序列化重放。
- GPU fixture：另获批准后，用小模型/小数据 shape 先证明状态机制，生产实际模型先 1 row plain，再 width1/2/4/8、多个 session 同一或不同 prefix、cache_salt 隔离、slot reuse、checkpoint/park/restore、cancel、copy fail/out of memory、no alias 危险。每 arm 固定 graph shape、采样 seed、精度、position 和 mask；图捕获时不得引用可重新分配的不稳定地址。
- 尤其 DFlash2 target verify：测试 accepted prefix 0/1/k−1/k、anchor/bonus、同 token 的 4-token block 新封页、reject 重新覆盖、EOS/stop、stream cancellation、speculative stale Q / draft ring、next logits。plain/spec 必须验证同新 target 的正确语义；近似 selector 不许叫“相对原 target 无损”。跨不同 batch 形状，参照已有 C3a 数值允差并先测 same-policy 噪声。
- 质量套件：既有 lret/120K–190K P-H、QH source-block gold/sham、模型常用代码、工具解析、JSON、重复干扰以及多轮状态、长生成至 EOS；full history 对照 vs 当前 resident baseline。扩容后新的 1M 必须加入公开 512K/1M 多位置、多跳、不可回答、文本推导和真实高熵干扰的新任务，不以重复拼接单针通过视同原生1M正确。
- 测试策略：每个 world/seed 搭配对照，按 world cluster bootstrap（建议10000次、固定随机种子）。不同 query/attention head/多个 token 不当独立样本。质量预锁主要任务成功率和非劣界（建议95% lower≥−3pp、任何预注册域点估下降>5pp 停）；长尾失败、工具及安全语义不可用平均值遮掩。若样本量功效不够，则记 INCONCLUSIVE。若借鉴 MFlashKV 的目标 training，留独立 test set，禁止根据 test 调参或按 miss 样本删分母。
- 性能：至少30配对重复/主要 workload（先小 pilot 估计方差后锁样本数），固定真实 arrivals、同 model/draft/ctx/seed/preconditioning；cold/warm/park/resume 单列，prefill/append/TTFT、ITL P50/P95、verify/propose、每轮 commit 数、real retries、总吞吐、主会话 deadline、失败时长，报告 percentile 与 paired CI。总吞吐不是单会话 ITL，E2E 请求重叠不可重复计为 GPU 时间。最终评价 wall seconds/success（所有尝试时间 / 成功数；0 成功 = ∞）和任务成功率。

### 8.3 工程采用判定

| 类别 | 条件性最低门 |
|---|---|
| 安全与正确性 | 完整页面内容、scale、身份、mask、逐行 rollback；任何错页/跨会话/旧版本可见 hard NO_GO |
| 技术储备推进 | trace-only exact-oracle 的真实 lead-time 问题可被隐藏；不存在真实 capacity pressure 或 oracle 不能达 deadline，即不做实现 |
| 纯容量方案 | 实际存在容量瓶颈，节约 ≥512MiB pool 或达到原不能准入的真实主+子长会话配置；原生产容量无缺口则不采用 |
| 预取性能 | exact 下减少临界等待；不得退化 main P95>3% 或吞吐>2%；如声称整体提速，需 failure-inclusive seconds/success 配对95% upper≤.90 或事先锁定更恰当的容量/SLO指标 |
| 近似重选 | 质量配对非劣、hard retrieval/QH/工具门、实际 bytes/time 回报全部过，才讨论是否值得新 target；不通过退 exact |
| graph/scheduler | 保留 C3a≤8 总 verify rows 与主会话优先；别用原生大 batch 数据证明当前正确性；所有未支持 shape 回原合法路径 |
| 1M/多路扩容 | 每档实际 peak GPU/host/pinned/SSD 都在预算且真实质量合格；未执行不声称支持 |

回滚：默认 feature off；研究 cache namespace 分离且不能进入生产，失败时停止实验，drain/cancel in-flight、安全释放，不用潜在错误状态续推。关闭新路径并从原同身份冷建；生产若以后获单独批准 gray rollout，保留最新已部署二进制、preset、模型、草稿/ROPE identity，一同回原版。不能只换二进制、留下不同 cache layout 的旧 backing 文件。主程序不知悉实验时，不该触碰任何备份、已部署版本或现有 SSD 数据。

## 9. 时间、资源和派发顺序

| 阶段 | 优先级 | 最小执行范围 | 转下阶段的必要条件 |
|---|---|---|---|
| MF00 软件页/事务与精确 CPU oracle | P0、0 GPU | 合成夹具、算术容量表、deadline oracle | 全正确性、负控检出、报告不确定 |
| MF01 原生 trace/replay | P0（需求触发） | previous-only、L−3原生、oracle、exact fallback，先8/32K再200K；必要时独立只读诊断窗口 | 真实容量或 deadline 压力；oracle 上界有用 |
| MF02 host-exact | P1 | 实际热/冷小池，真实主+子，普通 pinned RAM、隔离二进制，限定2–4 GiB tier起步 | 旧状态/质量/回滚/真实容量与尾延迟门 |
| MF03 指数 Q 小样蒸馏 | P2 | 仅 E2 与 E3 差距显著、质量可修复时；训练预算匹配、holdout | 训练+控制分别证明，先 exact 成本，再近似质量门 |
| MF04 分组 cold prefill | P2 | 确认反复重读（可先普通 host replay），toy→小模型→真实组边界 | 净 prefill收益≥10%，主会话不退化 |
| MF05 文件 tier | P3 | 内存真的不够，另行批准普通测试文件实验 | 安全/性能/运维需求均成立 |

建议先准备 MF00/01 的技术设计和合成回放合同，预计 CPU 夹具小范围实现为半天至一天级别（估计，未作工时承诺）。任何 GPU 时间预算须先用 8K pilot 记账再估计，不自动抢 Colab、不与生产并发、不新开模型训练。后续 agent 可在新独立研究窗口按门控逐项执行，不强制完成后续所有阶段；失败直接结案并留证据。

## 10. 许可证与资料清单

- [模型仓库根 LICENSE](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/LICENSE)：MIT；[Index 权重许可](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/weights/LICENSE) Apache 2.0 + NOTICE；[runtime/NOTICE](https://huggingface.co/saladday1/Qwen4-35B-A3B-MFlashKV/blob/440f90085538b38930a887e8146c03d71d37760e/engine/runtime/NOTICE) 披露 FlashInfer 等 Apache 授权适配，不能按根 MIT 一概推断。第三方 checkpoint 另看原模型许可。
- [底层 MiniMax-AI/MFlashKV LICENSE](https://github.com/MiniMax-AI/MFlashKV/blob/752f8fef93dd637f163ed78709604aada715d284/LICENSE) MIT。可参考接口和数据流而独立实现小块 CPU oracle、页表与软件 trace；若复用任何实现，保存该文件版权/许可、固定 commit、NOTICE 和改动说明。不能为了重用 code 放宽原项目对 driver/SSD 的安全要求。
- 本次仅公开资料与源码审计，未试运行作者模型或命令、未测用户 GPU，未修改 repo/台账/生产。原作者性能和质量为报告数据，无本地独立复现；上表容量与带宽均根据固定几何和用户已测 H2D 算术复算，非本地 MFlashKV benchmark。
- 主代理结合独立 Astra 6.2 Max 源码审计、V514台账、既有 exploration 与另一个针对 layer deadline 的验证建议综合成此方案。所有先前研究的否决和条件仍有效。

**最终建议：** 以软件精准预取为原生 QSA 的容量储备，存下可核的页 ABI 和 deadline oracle，不开 SSD 项目。未来确实需要更多长会话时先 host-exact，再看 L−3 的预测是否有足够 overlap；双任务蒸馏与分组 prefill 只在原型证据支持下向前。这样不会把已达到目标的 200K 常驻场景拖回不必要的重构，也保留了未来 1M/多 session 的清晰技术路线。
