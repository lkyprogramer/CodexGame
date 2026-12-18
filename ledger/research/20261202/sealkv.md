# SealKV 在 RTX 4090 上的探索方案

**建议在既有 KV4 路线上用等字节实验验证块均值消除。取已提交的连续 16 行历史 K，逐通道求均值并量化残差，V 继续用 KV8。** 首先验证循环模型在相同存储预算下能否提高长历史检索和任务质量。只有这个收益在留出样本上成立，且容量或整请求时间触发现有重开条件，才值得给 4090 写内核。

适用范围为单卡 RTX 4090、Inkling-2-Mini A1/R3、单会话、最多 200 Ki 输入。12 月 2 日的论文与项目评估以 `4090-report@15e94934` 和引擎 `main@1a143d1` 为基线。**KV4 在现行计划中为 DEFERRED，Inkling BMS 的真实数值与 GPU 实验为 NOT_RUN。** 文中 4090 数据来自已归档的历史运行，本次新增的是论文核对和 CPU 复算。[KV4 既有决定](review.md) · [07 执行台账](../../docs/07_tasks.md) · [批次清单](../corpus/snapshots/20261202_sealkv/manifest.json)

## 为什么值得试块均值

SealKV 将首尾 token 保持高精度，对已完成的旧块分别存 K、V 的通道均值和低比特残差。块均值消除（BMS）利用同一小段文本的局部偏移，推理仍然访问全部可见历史。算法上可以把均值补偿并入已有 attention 计算。作者的等预算实验把这个机制和增加元数据带来的收益区分开来。[方法与公式 6、7](https://arxiv.org/html/2612.02036v1#S3.SS3)

| 作者的实验 | 结果与适用范围 |
| --- | --- |
| **同字节的局部均值对照** | Qwen3-8B、WikiText-2，固定编码器、旋转、保护区和 BF16 均值记录。4-bit 在同为 5.125 bit/value 时，因果累计均值与 16-token 局部均值的 KL 分别为 **1.880 和 1.532**（×10⁻³）。2-bit 同为 3.125 bit/value 时分别为 32.79 和 19.17。GPT-OSS-120B 的 32K 检索中，NVFP4 加 BMS 从 48.2 升到 80.4，BF16 为 83.9，后者对照额外支付了均值元数据。[表 21](https://arxiv.org/html/2612.02036v1#A5.T21) · [表 13](https://arxiv.org/html/2612.02036v1#A2.T13) |
| **单请求解码与并发峰值** | Qwen3-8B、H100，以扣除共同 prefill 的 512 个 decode step 计。固定 B1 时，16K / 32K / 64K 的 K4V4 是 BF16 的 **0.78× / 0.82× / 0.91×**。64K 固定 B4 为 1.45×。64K 的 **2.81× / 3.44×** 来自 K4V4 / K2V2 分别扫并发后对 BF16 峰值的比较。单 attention 核在 B1 的 32K / 64K / 128K / 256K 是 0.68× / 0.92× / 1.32× / 1.64×，对照为 H100 上的 BF16 FA3。Inkling 的对照应使用本机融合读取的 KV8。[表 14](https://arxiv.org/html/2612.02036v1#A3.T14) · [表 15](https://arxiv.org/html/2612.02036v1#A3.T15) |
| **首 token 和自治任务** | H200 单请求 K4V4 的 64K / 128K TTFT 从 3.56 / 10.38 秒增到 4.53 / 12.92 秒。Qwen3-Coder-30B-A3B 在 500 题 SWE-bench Verified 上的 BF16 / K4V4 通过率为 23.2% / 22.6%，337 对轨迹的平均生成长度增加 13%、p90 增加 31%。这些长度数据要求实际测量任务时间。[表 17](https://arxiv.org/html/2612.02036v1#A3.T17) · [表 2](https://arxiv.org/html/2612.02036v1#S4.T2) · [表 19](https://arxiv.org/html/2612.02036v1#A4.T19) |

64K RULER 五项各 100 个提示，BF16 / K4V4 / K4V2 / K2V2 均分 86.5 / 85.9 / 85.5 / 85.6。τ²-airline 的 BF16 / K2V2 分数为 43.0 / 35.5。两类任务的结果提示，Inkling 应分别评估检索、工具进展、复读、到上限截断和独立完成。初稿提到的 70K 后退化，目前缺少把该现象归因到 KV 量化的配对证据。[检索分项](https://arxiv.org/html/2612.02036v1#S4.T3) · [工具任务分项](https://arxiv.org/html/2612.02036v1#S4.T2) · [原表数值与分母](../corpus/snapshots/20261202_sealkv/paper.json)

## 4090 上能省多少

24 个物理层展开为 48 次逻辑访问。全长历史仅在 8 个 global slot 上分配，物理层 11、17 各有三份独立的循环 KV。每个 slot 为 8 个 KV 头、头维 128，24 个 Q 头按三对一读取 KV。其余 40 个 SWA slot 在默认 `tmax=2048` 下使用 3,072 行 F16 环，共 480 MiB。当前每头每位置 K+V 是 `2 × (128 + 4) = 264 B`，含 E4M3 数据和 FP32 行 scale。论文密封布局计入两份 residual scale 和均值后，K4V4 / K4V2 / K2V2 为 141 / 109 / 77 B。常见的 6.6× 对应 BF16 与 K2V2 的密封区。[引擎分配公式](https://github.com/lkyprogramer/inkling-4090-engine/blob/1a143d195b1f4af701f329e0cfacd0917982d8df/crates/kernels/src/inkling.rs#L171-L188) · [论文布局](https://arxiv.org/html/2612.02036v1#A8)

| 逻辑位置数，仅计 8 个全局 slot | KV8 | K4V4 | K4V2 | K2V2 |
| --- | ---: | ---: | ---: | ---: |
| 131,072 | 2.063 GiB | 1.110 GiB | 0.861 GiB | 0.612 GiB |
| 204,800 | 3.223 GiB | 1.730 GiB | 1.340 GiB | 0.950 GiB |
| 205,824（含 1,024 回复余量） | 3.239 GiB | 1.738 GiB | 1.346 GiB | 0.955 GiB |

三行长度均对齐 32，按论文读区保护头 128、尾 256 行，每个保护值占 2 B。**在 204,800 个位置，完整 K4V4 比 KV8 理论省 1.493 GiB。与已有 group16 K4V4 在相同保护区比较，只多省 37.4 MiB。** 旧计划的 group16 预算未设保护区，直接对那一行的差值为 28.8 MiB。上述数字针对 K、V 均压缩的紧凑持久布局。第一轮只动 K，要单独算其均值、scale 和真实分配。实际峰值还包含 SWA、环内重叠副本、草稿、图及临时区。容量方向最终要能指出哪一个原先装不下的真实任务现在可以完成。[既有 group16 容量账](https://github.com/lkyprogramer/CodexGame/blob/15e94934e7137fdbab56b1fb7b0c8ef1f5d4cdac/docs/Inkling_4090_State_Kernel_and_Diffusion_Followup_20261202.md#L48-L61) · [容量复算](../corpus/snapshots/20261202_sealkv/cpu-output.txt)

**时间预算取决于任务。** T53 旧二进制的一条 204,800 输入、255 输出的 plain 冷请求，prefill 55.352 秒、decode 约 3.018 秒。固定预填和输出长度，即使省去全部 decode，也只节约两段总时间的 5.17%。K20 的历史原型让 200K decode 快约 8.3%，冷请求只省 0.181 秒，低于 0.229 秒散布。K22-A 后来在 130,944 KV8 的 eager trace 中测得全局预填 attention 占 **kernel 时间 33.0%**，足以提醒新方案要计入预填编码和读取的代价。这个百分比的分母与前述冷请求不同。正式比较时分别测冷前缀、真实可复用前缀、短输出和长输出。[T53 原始行](../../tools/t53/results/matrix.txt) · [K20 复算](../corpus/snapshots/20261202_lunwen/lab-replay.json) · [K22-A trace](../../tools/k22/results/s0_20261202T151204Z/report.txt)

## 需要落实的 KV 读写合同

1. **按逻辑 visit、头和绝对位置编码。** 每个块属于一个会话和逻辑 slot。三次循环访问各算各的 K 均值。首轮保持 V、SWA、残差编码、旋转开关和保护区相同。均值若也被量化，编码残差要减去实际存储时可恢复的均值。完整提交的旧块可以发布，近期块和仍可能被拒绝的写入保持可改写。[循环 slot](https://github.com/lkyprogramer/inkling-4090-engine/blob/1a143d195b1f4af701f329e0cfacd0917982d8df/crates/model/src/inkling.rs#L1584-L1660) · [论文方法](https://arxiv.org/html/2612.02036v1#S3.SS3)

2. **按相同的 softmax 合并均值。** Inkling 的真实 logit 为 `q·K/√d + 相对位置偏置 − 动态 sink`。K 的块偏移 `q·μK/√d` 加在共同 softmax 前。进入 V 压缩阶段时，每个块对 V 均值的贡献等于该块可见行的注意力概率和乘 `μV`。在线归约改变最大值时，分子、分母及之前的块贡献一起重标定。logit 为 0、V 为 0 的虚拟 sink 在所有 split 合并时计一次，保留的前 128 个真实 token 则各自参与注意力。先显式还原 K、V 做数值参考，再进 T44/K18 的融合路径。[引擎注意力参考](https://github.com/lkyprogramer/inkling-4090-engine/blob/1a143d195b1f4af701f329e0cfacd0917982d8df/crates/model/src/inkling/probe.rs#L481-L539) · [论文公式](https://arxiv.org/html/2612.02036v1#S3.SS3)

3. **一条 query 读哪种精度，由它的绝对位置决定。** 论文 serving 布局在 `N ≥ 384` 时取 `M(N) = 32 × ceil(N/32) − 256`，密封区是 `[128,M)`。从 `N=416` 到 `417`，M 从 160 变成 192，绝对行 160 切换表示。Inkling 一轮 verify 会预写 anchor 加 k 个草稿，接受 j 个后仅 `[p,p+j]` 已消费，返回的下一 anchor 仍未提交 KV。如果整轮沿用第一行的 M，后行可能与同候选逐 token 解码读取不同精度。CPU 构造里，同一 query 按位置取值得 **0.5**，沿用旧边界则得 **1.0**。先验证 plain，投机原型可以在跨界时切开 verify。若需同时保留两种表示，按每条 query 选读，并验证下一轮 anchor、草稿及回滚。prefill 中亦须避免把未来 token 纳入当前可见的均值。[论文读区](https://arxiv.org/html/2612.02036v1#A8) · [投机提交路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/1a143d195b1f4af701f329e0cfacd0917982d8df/crates/model/src/inkling.rs#L1233-L1322) · [CPU 反例](../corpus/snapshots/20261202_sealkv/replay.py)

`main@1a143d1` 已包含 C1K 和 KVX-03a 的 `dsp_conv_commit` 设备用例，历史 selftest 110/110、T45 和 G2 均通过。它验证已消费的卷积后缀。上述 416/417 反例验证历史 KV 的读取精度，应复用现成的 anchor/拒绝轨迹，在同一有损候选上补验证。[合入回执](../../tools/t54/results/merge_1a143d1/STATUS)

## 单人执行顺序与停止条件

首轮使用无 LoRA sidecar 的 A1/R3。已合入报告的 LPW03 候选会对每遍 Q/O 投影加增量。将来评估该训练产物时应两臂使用同一 sidecar，重新采集对应的真实 query。[LPW03 评测合同](../../tools/t52/lpw03_contract.json)

| 阶段 | 最小动作 | 继续或停止的依据 |
| --- | --- | --- |
| **1. 取真实向量** | 先找同次前向的 Q 和存储前 K/V。在 F16 短上下文，沿用 T28 的每头块均值逻辑，先取 1–2 条提示、1K/8K，在物理层 11 或 17 的三次访问单独取样。记录模型、二进制、token、slot、绝对位置和 prompt/decode 阶段。已有 T28 回执是汇总，T46 的 top-k logits 无法还原 K/V，当前 `probe_report` 拒绝按 F16 读取 KV8。需要新取样时留到已安排的测量窗口 | 得到一份可复用的配对样本后即可离线回放。缺少向量时，记录缺项，不能以合成数据决定质量。[T28 回执](../../tools/t28/results/summary.txt) · [T28 块统计](https://github.com/lkyprogramer/inkling-4090-engine/blob/1a143d195b1f4af701f329e0cfacd0917982d8df/crates/model/src/inkling/probe.rs#L571-L635) · [探针限制](https://github.com/lkyprogramer/inkling-4090-engine/blob/1a143d195b1f4af701f329e0cfacd0917982d8df/crates/model/src/inkling.rs#L1343-L1372) |
| **2. 同预算，只动 K** | 同一 F16 参考和相同前缀，比较 KV8、简单逐行 K4、K4 加因果累计均值、K4 加 B16 真实块均值。四臂共用同一份 KV8 的 V，后两臂的残差编码、均值元数据、保护行和舍入完全相同。逐 visit 看注意力输出，单 slot 替换后测最终 logits 和长检索。先冻结输入、重复噪声、留出提示和采用门。T46 top-k KL 只作初筛，正式判断用全词表 KL、num-3、num-4L、生成结束行为 | 同预算收益须在独立提示上重现。只降低重建误差、最终 logits 和长检索未见稳定改善时，结束 BMS 分支。若个别循环遍敏感，才单测保留该遍 KV8 的代价。[数值合同](../../docs/05_validation.md) |
| **3. 有重开依据才上 29** | 在 ≤200K 真实任务遇到显存缺口，或同身份负载可节约时间上界超过整请求噪声。先做单 slot、plain 默认关闭的候选。边界测 16/32、416/417、预填 2047/2048/2049、graph/eager 和 reset。接入 DSpark/DFlash2 后覆盖全拒绝、部分及全接受、同位重写和下一 anchor。T45 greedy、T50 同 seed 均在同一有损候选内对拍。B1 用 KV8 交替配对，128K/200K × 256/1,024 输出，记录 TTFT、预填/密封、decode/verify、接受率、无 profiler 墙钟和真实峰值 | 数值门通过且新容量能完成原先失败的任务，或整请求收益稳定超过同负载噪声，才扩到 K4V4。再按独立证据评估 K4V2、K2V2。两种草稿分开报告。[现有 KV4 路线](https://github.com/lkyprogramer/CodexGame/blob/15e94934e7137fdbab56b1fb7b0c8ef1f5d4cdac/docs/Inkling_4090_State_Kernel_and_Diffusion_Followup_20261202.md#L48-L61) · [KV 独立计划](https://github.com/lkyprogramer/CodexGame/blob/15e94934e7137fdbab56b1fb7b0c8ef1f5d4cdac/docs/Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) |
| **4. 用真实任务裁决** | T60 固定工具初态、模板、采样和预算，同时报自主完成率、隐藏断言、输出 token、复读和工具无进展。`所有尝试总墙钟 / 自主成功数` 包含失败耗时，成功数为零时记为不可估 | R01 历史两臂各完成 1/8。吞吐、轨迹变长或一次成功都需与独立任务结果一起解释。[T60 原始回执](../../tools/t60/results/r01_20261201.md) |

**后置到有证据时再做的工作。** CPTC（Computed Permutation Trellis Coding）的 `L=16→10` 将理论搜索工作量缩小 64 倍。H100 原实现的共享查表布局每 CTA 就需 128 KiB，按其 12 warp、双缓冲和 32 行 K4V4 推算，另需约 99 KiB staging。Ada 每个 CTA 可申请的共享内存上限为 99 KiB。只有普通低比特解码已显露出指令瓶颈，才值得设计较小查表和 staging 的 SM89 微核。作者在 v1 声明将于发表时提供完整复现代码，本次固定的原件是论文和 LaTeX。T61/CompilerKV 选择远端位置、R4 跨遍共享、LoomKV 字节无损编码、KVX 前缀复用各有独立分母，继续沿用各自重开条件。[论文内核设计](https://arxiv.org/html/2612.02036v1#A8.SS1) · [作者复现声明](https://arxiv.org/html/2612.02036v1#S7.SSx1) · [NVIDIA Ada 上限](https://docs.nvidia.com/cuda/ada-tuning-guide/#occupancy)

## 可复算的交付

从 Lab 根目录 `docs/inkling-4090-lab-v3.0` 执行。首条只用 Python 标准库和仓库内的 T53 原始行，复算容量、5.17% 时间上界、64 组注意力补偿对照和逐行读区反例。本次 CPU 双精度对照最大绝对误差为 `2.22 × 10⁻¹⁶`，通过门为 `< 10⁻¹²`。原始论文数字可在数值回执中定位到固定 LaTeX 成员、行和列。RTX 4090 上 BMS 的质量、净显存和整请求性能均待验证。[脚本](../corpus/snapshots/20261202_sealkv/replay.py) · [本次输出](../corpus/snapshots/20261202_sealkv/cpu-output.txt) · [论文数值回执](../corpus/snapshots/20261202_sealkv/paper.json) · [原件 SHA-256](../corpus/papers/2612.02036_SealKV/source-info.json)

```sh
python3 -IB research/corpus/snapshots/20261202_sealkv/replay.py
python3 -IB tools/corpus_evidence.py
```
