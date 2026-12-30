# KVarN + Precision Tail v2：Tundra PR #46 与 Qwen4 / Inkling 单卡 4090 后续探索方案

**日期：** 2026-12-30（北京时间）  
**类型：** 独立技术调研、可交付实验合同草案。替代 12-24 的 KVarN 方案中的旧容量与优先级数字，保留其有效设计，不是生产变更申请。  
**目标：** 在 Qwen4-35B-A3B 现用混合量化和 xhigh Agent 质量不退化的前提下，探索把主会话及两个长子会话更多地留在同一张 24 GiB RTX 4090，减少 host restore、首字延迟与停顿。  
**证据：** 两路 Astra 6.2 Max 独立只读源码审计（PR / 本地引擎和台账），主审逐项复查；没有运行用户 GPU，没有修改引擎、台账、模型、配置或服务。  
**标记：** [事实] 已有源码、原始报告或台账；[推算] 有公式的理论估计；[待测] 未验证假设；[拟议门] 本方案提出、须冻结在实验之前的判据。

---

## 0. 执行摘要与决策

**建议保留当前 FP8 作为生产默认，先完成已排定 M4。** 真正值得探索的是 KVarN6（K6V6）+ FP16 PT1024，作为容量受限时的可选目标 KV 后端；K7V7/PT0* 为更保守的对照，K6V5/PT1024、K5V5 仅在容量缺口明确且前一档质量门通过时才升级研究。不为 3×129K 或日常单路 decode 重新打开已经收尾的内核大规模优化。

| 工作包 | 要回答的问题 | 优先级 | 启动门 |
|---|---|---|---|
| KP0 | 3×170K 实际缺哪些物理页？是否真有可消除的换入等待？ | P0，CPU/回执 | M4 原计划不被打断；可先只读核算 |
| KP1 | 新格式 CPU oracle、按 K/V 位宽与 tail 拆分精度效果 | P0，CPU 优先 | KP0 有容量缺口或精度研究价值 |
| KP2 | 封组、StateTxn、VMM、深回退和投机语义是否严格一致？ | P0 | KP1 至少一个候选过筛 |
| KP3 | SM89 单、双 query 融合读 + 封组写，实际代价多大？ | P1 | KP2 事务测试通过 |
| KP4 | 3×170K、200Ki+2×129Ki 等真实负载是否有价值？ | P1 | KP3 通过数值/性能筛选 |
| KP5 | 更低 K/V 位宽、Inkling 全局缓存的独立研究 | P2，条件性 | 现有候选仍无法满足明确需求或 Inkling 研究有新合同 |

关键发现：

1. PR #46 确实把 KVarN + Precision Tail 从此前同类实现扩展到 Tundra 的 Qwen4、Flash-Next、Glimmer 和 Nano。算法可以在 SM89 上实现，不依赖 SM120 FP4 Tensor Core；不能因为 CUDA 代码可编译就宣称 4090 加速。
2. 宣传的 Qwen4 平均 KL 降 28.8% 是 KVarN5 对 K8V4；同一矩阵对 FP8 实际 KL **高 20.5%**，缓存少 31.8%。KVarN7/PT0* 比 FP8 的 KL 低约 9.0%，但仅是 16K 单段 256 个强制预测位置；它与 KVarN6/PT1024 的 152.5 MiB 等价仅成立于这个 16K 测试容量。
3. 当前 v539 合成 3×129K 已通过首字和停顿；v541 已安装候选 7d786405 + @3，服务仍停止，真实 Codex M4 尚未跑。3×170K 的 warm P90 仍 2.461s，但现行合同允许换出。不要把新项目插入 M4，也不要把该测试写成已经部署、已上线。
4. 以 170,000 token 每会话计算，三路 K6V6/PT1024 的主 KV 存储理论净省 **1,029 MiB**；K7V7/PT0* 约 **466 MiB**。物理页估算下三路 170Ki 的现有缺口约 477 MiB，K6 候选有机会翻转 admission，K7 未必。额外工作区、快照和实际输出增长必须实测。
5. 这次审计发现一个具体的正确性风险（并非已证实的 bug）：上游跨封组测试将批量和单行参考置于同一个冻结提交边界，不能排除真实逐 token 提交的差异。必须增加独立单行提交参考、强反例、全拒绝/部分接受/全部接受、跨组和跨 slot 测试；PT1024 的首个真实跃迁在 **q=1151→1152**，不只是 PT128 的 255→256。

---

## 1. 固定证据、适用边界及最新主线

### 1.1 原始来源

| 证据 | 固定版本与链接 | 作用 |
|---|---|---|
| [Anbeeld X 帖](https://x.com/anbeeld/status/2138058774174683162) | 2026-12-29 | 线索，非性能验收 |
| [Tundra PR #46](https://github.com/alesha-pro/Tundra/pull/46) | OPEN、未合并；85 文件，+5523/−289；head 573b646e7433bc00a64ad637a49cc525332db389 | 上游改造范围、声明、已知失败 |
| [Tundra 原始报告](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/docs/bench-results/2026-12-29-kvarn-precision-tail/REPORT.md) | 质量构建 ce688954347b65320e9e837bde90da32321073be；作者基线 707f71c93308abefd6117e05a21f1f6649328f1d；head 只更新报告 | 不用当前分支漂移替代实测构建 |
| [Maya Qwen4 #1938](https://github.com/mw00/project-maya/pull/1938) | 64K Qwen4 位宽矩阵；build a7df15f4 | 同架构历史先验 |
| [Maya Nano #2149](https://github.com/mw00/project-maya/pull/2149) / [v1.2.38 实现](https://github.com/mw00/project-maya/commit/3f853fb6b058ab1143480d56886f06f067ce59e2) | PR head b35433622744ee393df9e0e482144c59fc9d7705；closed 非 GitHub merge 不等于没采用 | 小环、冷热前缀、事务设计 |
| [本地测试候选源码](https://github.com/lkyprogramer/inkling-4090-engine/tree/7d7864051c42b94eb0f94a229b94ccfe6c775212) | 7d786405 + qwen4-rtx4090@3 | 唯一对应 v539 的运行候选 |
| [本地 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/f2c4427d8aa8443ec83c6bda3c558836932d2991) | f2c4427d，清理后 main，未用这一 SHA 完整重做候选并发门 | 源码参考，不能代替部署回执 |
| [最新台账](https://github.com/lkyprogramer/CodexGame/tree/649b6a0673e252129d13d7928561bf93d5351a56) | 4090-report v3.0.541 / 649b6a06 | 任务、固定模型、实验和部署状态 |
| [v539 候选回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_20261229/README.md) | 7d786405 + @3 | 三路容量/公平调度证据 |
| [v541 安装回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/README.md) | 已换二进制与 preset，服务 OFF | 尚未生产运行 |
| [M4 原合同](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/rules_m4.txt) | Codex 0.178.0-alpha.5 Responses | 真实主+2 子，先按原合同跑 |

开工重新固定上述分支 SHA、实际 binary SHA256、preset、模型/草稿/PLE 文件指纹、driver fingerprint、上下文与 GPU 驱动。若主线已升级，在独立分支 rebase 后重测对照，不回退当前生产，不伪造复现。这里没有实际连到服务核实 live 状态，服务停止是 v541 记录的状态。

### 1.2 最新已验证边界

- RTX 4090 24 GiB Ada SM89，64 GB 主机 RAM（此前记录可用约 62.5 GiB），PCIe Gen3×16 pinned H2D 约 8.1 GB/s；显存带宽实测约 946 GB/s。Qwen4-35B-A3B GSQ-RCO 混合 IQ3_S 专家、Swift 注意力 overlay、CPU PLE、DFlash2/既有草稿策略、FP8 E4M3 目标 KV。不要改变其中之一来证明新 KV。
- 10 个 QSA 层、2 KV heads、D=256；索引 128 维、4-token 池化、选至多 512 个池（展开 2048 个位置，加未封闭尾）；目标 KV 与索引、GDN、PLE、草稿状态不同。最高配置 206,848 token；200Ki=204,800。1M 模型声明非本地部署合同。
- 当前物理 KV 池 @3 5,840 MiB，索引封闭块键转 F16，每满槽约省 126.25 MiB；raw index ring 保留 F32，不是 KV 编码收益。早期 5120/5632 MiB 容量不能当最新默认。主机停放、共享 host prefix、合批 verify、动态 VMM、调度均已有，保留全部语义。
- [v539 原始 5 负载摘要](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_20261229/loads.txt)：182 次请求全部结束，0 失败/未开始；两组 3×129K 皆含 36 个 post-cold 样本，P90 553/735ms；全五组最长 gap 658ms，最差轮次 P99 262ms；3×170K 2461ms，最长 gap 442ms。这里没有由窗口结束过滤掉慢请求的老问题。仅合成负载，不能称真实 Codex 三路验收。
- 最少空闲 VRAM 1035 MiB，刚超过 1024 MiB 测试下限 11 MiB。不是接近真实 OOM 的观测，但表明新增额外 slab、ring 与 graph scratch 必须计入。用户已允许充分用显存，并非强制保留 4GB；应保持冻结的实际安全门。
- 真实任务候选 92/110 对原基线 238/275，差 −2.9pp [−10.5,+4.2]；原合同允许区间含零，不能将其改述成高置信度质量等价。其 Pi exact 22/102 是 F16 index 数值变化；新方案必须在该已验收候选上单独改 KV，不重复改变索引、expert、draft 或 sampling。

### 1.3 防重复探索和项目排序

[历史 Q4-17b M2a](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/docs/07_tasks.md#L1454-L1497) 已做 F16→FP8 的隔离对照：54K decode 7.505/7.481 ms/token 基本不变；E1 NLL 比 1.00032 [0.99967,1.00098]，124K ΔNLL −.0005，needle 28/28。该实验模型/版本非今日生产，但说明 QSA 压缩首要作用是容量而非自然加速。

[12-11 qsa-kv-plan-review](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/research/20261211/qsa-kv-plan-review.md#L41-L66) 及 [v414 历史评审](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/docs/07_tasks.md#L2956-L2968) 曾暂缓 KV4/D16/K8V4：没有容量需求且 G128 会改写已提交前缀、与 StateTxn 冲突。旧 4GiB 门已变化，事务冲突未消失。这不是已经实测否定本 PR。现有 ATTN_SHARE 也已经做跨 query 共享一部分读取，不重新把共享 gather 当新发现。M1b 和 M3 已解决 129K；原计划按需 mapping 不启动，仍是候选容量缺口出现时的低复杂度对照。

[现有 M 阶段合同/推进](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/projects/qwen4/Qwen4_4090_解码与引擎后续方案_20261229.md#L61-L95)：3×170K 允许换出且必须完成；本方案提出的是更高目标，不能偷换为当前必过任务。B2/B2n/ B3 关闭或按另行授权重测的 HC 问题与 KV 不混合，C32/Inkling 研究也保持独立。

---

## 2. PR #46 真正新增的技术与原始证据

### 2.1 数据格式与编码步骤

[共享 codec kv_kvarn.hpp](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/include/strata/core/kv_kvarn.hpp#L20-L157) 明确一个 128-token ×128-channel slice：

- 分块沿时间轴 128 token、沿通道 128；Qwen4 D256 拆两片，每个 KV head 独立，K/V 独立位宽 2–8。
- 行向量用归一化 FWHT（Walsh–Hadamard）变换，正交且自逆；在旋转空间以平方量拟合行列 RMS，有 clamp；CPU/CUDA 用 8 或 16 轮 Sinkhorn 交替更新。
- 768 B header：三个各 128 元素的 FP16 数组 col_scale、row_min、row_step。正的行除数在 affine quantization 中可折叠；先存半精度列尺度，按每行 min/max 和 step 做 nearest-even 整数编码。
- payload = 2048×b bytes，token-major、低位优先，每行 16×b B；这与旧 Maya 的 bit-plane 具体 layout 不是同一 ABI。不能只改 enum 后直接解读旧缓存。
- 真实平均位数 b+0.375 bits/scalar。K5V5 是 5.375，不是 5。冷块有编码损失；精度尾 FP16 是写入原始投影值时保留的半精度，不是将 FP8 或 KVarN 反量化后重新宣称精确。

[CUDA encoder](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/kv_kvarn.cu#L10-L72) 每 block 为 128 threads，(128×129+2×128)×4=67,072 B 动态共享内存，调用 cudaFuncSetAttribute opt-in；能否在 SM89 成功/occupancy 如何，必须以实际编译、设备支持及 nsys/ncu 验证。不能因 128-token 除以编码耗时就忽略第一个 token 的抖动。

### 2.2 直接在旋转空间做 attention

设 H 为归一化 Hadamard，已 RoPE 的 q、k 和 v 如下。冷块 K'≈Hk、V'≈Hv，热 FP16 环保留原坐标系。对同一个 query：

    cold score = <Hq, K'> / sqrt(D)
    hot score  = <q, K> / sqrt(D)
    m = max(所有有效冷热 score)
    Z = Σ exp(score - m)
    y = [H^(-1) Σ_cold exp(score-m)V' + Σ_hot exp(score-m)V] / Z

共享同一个 mask、index IDs、最大值和分母；**不能冷热各做独立 softmax 再相加。** 逐分区 partial 时必须正确传递 max/LSE、sum；冷 V subtotal 的逆变换可在分区输出执行，merge 要以正确归一化权重合并。非重复 ID、空分区、被 mask、近平局、跨页、不同热冷布置、不同 query 位置均是 oracle 测试。

[qsa_ext_attn_device.cuh](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/qsa_ext_attn_device.cuh#L18-L63)：unpack4 各 lane 解四个相邻 channel；hadamard 仅使用 warp shuffle 和局部加减。  
[partial 内核](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/qsa_ext_attn_device.cuh#L66-L155)：grouped query heads 共享 staged K/V，冷查询旋转一次；两个相邻 prompt query 只有相同 ID 且 storage class 相同才能共用一行。all_cold 路径批量读取 ID、staging。  
[混合冷热路径与 epilogue](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/qsa_ext_attn_device.cuh#L159-L254)：冷、热 value 分开累积，共用 online rescale，最后对 cold subtotal 逆 FWHT 并加 hot subtotal。

本地现有 grouped gather 的可复用部分：选择 ID 与 CTA/warp mapping、共同 LSE merge、state identity；新部分：压缩格式 specialized load、两种 value basis、canonical query cutoff 与封组提交。不要为了上游工程外观重写 Rust session/server，也不要用压缩 KV 改写 QSA indexer 的原始 query 决策。

### 2.3 精度尾的实际定义

定义 q 为 query **从 0 开始的绝对 token 位置**，P 为要求的 tail token。C(q)=128×floor(max(0,q−P)/128)。c<C(q) 读已经封组的冷块；c≥C(q) 且 c≤q 读原始 FP16（尚未封组及尾）。

- PT0* 并不是完全无精度尾：open group 保留 1–128 行。
- PT128：q255 时 C=0 读 256 个可见精确位置，q256 C=128，精确位置变 129。
- PT1024：q1151 C=0、精确位置 1152；q1152 C=128、精确位置 1025。169983→169984 的 C=168832→168960，同样 1152→1025。
- PT1024 的最大**逻辑可见**原始行 1152（22.5 MiB/会话），不是 nominal 1024 行。实际 ring 还需待提交/回放余量，按128对齐；原格式报告小环按 P+256 行（PT0*=256 行5 MiB，PT128=384行7.5 MiB，PT1024=1280行25 MiB）核预算。具体 draft reserve 不能硬编码，实测每槽。
- 标准 FP8+PT 走 max(0,q−P+1)，尾长度的语义不同，做对照时披露实际读 original 的位置数，而不是只比较标签。
- 上游 capability 支持线性 verify、Qwen4 MTP，代码允许 DFlash2 模式；不支持 tree verify、partial-residency，elastic grow 只能单 GPU 且不和批处理组合。已有上游测试并不构成对本地 DFlash2+多槽+VMM 联合能力的验证。

[边界/capability](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/include/strata/core/kv_ext.hpp#L32-L83) · [ring 分配](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/core/kv_ext_runtime.cpp#L21-L36) · [commit 和 append](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/kv_ext.cu#L9-L56) · [batch/grow限制](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/program/generate.cpp#L5058-L5067)

### 2.4 和此前 Maya 方案的关系

过去的 Qwen4 #1938 才是更长的同模型位宽矩阵，64K、四段 WikiText-2 后半段 teacher-forced 共 131,068 位置；RTX3090 和 UD-IQ4_XS，不是现网权重。19 组配对同时在相同 corpus 上选优，不能视为独立泛化。Nano #2149 把 codec 延伸到 8 个 DSA trunk、单 KV head，并提供当前 append workspace 直读 + 结束 retain 的重要逻辑。旧方案提出用该生命周期将 4096-chunk 的大环与 PT 解耦。

Tundra #46 的增量在于 **Qwen4 D256 QSA 的冷热 kernel、tile serializer、accepted-prefix 多 slot 代码、CPU/CUDA byte oracle、运行时能力检查及明确测试表**，改变的是工程可复核性与候选筛选证据。不能把整个 PR 当从零到一的算法原创。旧 Maya 原码许可是 Attribution License，Tundra 本次新 codec 源文件明确 SPDX MIT；复用前核查整个具体文件、原始来源和上游许可链，PR 中作者对 cleanroom 来源/逐行复审的确认仍 pending。独立实现以公开算法、格式合同和测试行为为依据，并保留适用 MIT 版权/NOTICE，不盲拷项目内其他代码。

---

## 3. 逐项复核原始数据：质量、容量、速度不是一个指标

### 3.1 Tundra 同一 Qwen4 模型同一测试矩阵

[原报告 Qwen4 35 行](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/docs/bench-results/2026-12-29-kvarn-precision-tail/REPORT.md#L187-L245)。Qwen4-35B-A3B UD-IQ4_XS，16,128 prompt + 256 frozen continuation，FP16 reference，完整词表 logits FP32，KL FP16→候选，单位 nats。作者在双 RTX3090/Windows SM86；缓存数字是逻辑/tile/ring 预算，不是 nvidia-smi 完整峰值。以下均为作者同一行，不和本地结果混算。

| 格式 | PT | Mean KL | P99 KL | Top1 同意% | PPL | KV MiB |
|---|---:|---:|---:|---:|---:|---:|
| FP16 | 0 | 0 | 0 | 100 | 4.49032 | 320 |
| BF16 | 0 | .0105579 | .10356 | 96.484 | 4.48677 | 320 |
| FP8 | 0 | .0107304 | .08664 | 95.703 | 4.51428 | 165 |
| FP8 | 128 | .0127217 | .11950 | 96.484 | 4.51544 | 170 |
| FP8 | 1024 | .0115619 | .10912 | 96.484 | 4.49205 | 187.5 |
| INT8 | 0 | .0100580 | .06807 | 96.484 | 4.53670 | 165 |
| Q4_0 | 128 | .0149401 | .15227 | 95.703 | 4.46965 | 95 |
| K8V4 | 0 | .0181608 | .12876 | 97.656 | 4.47740 | 127.5 |
| K8V4 | 1024 | .0130961 | .12774 | 95.313 | 4.42939 | 150 |
| K4V4 | 128 | .0174937 | .12957 | 94.922 | 4.51168 | 95 |
| K4V4 | 1024 | .0126314 | .12111 | 96.094 | 4.48432 | 112.5 |
| K5V5 | 0* | .0129330 | .09061 | 95.703 | 4.52702 | 112.5 |
| K5V5 | 128 | .0134891 | .09196 | 96.875 | 4.51525 | 115 |
| K5V5 | 1024 | .0128760 | .10403 | 96.875 | 4.42918 | 132.5 |
| K6V6 | 0* | .0130807 | .09117 | 95.703 | 4.50938 | 132.5 |
| K6V6 | 1024 | .0115470 | .10254 | 95.313 | 4.56548 | 152.5 |
| K7V7 | 0* | .0097661 | .07844 | 96.875 | 4.52696 | 152.5 |
| K7V7 | 1024 | .0095756 | .03941 | 97.266 | 4.47096 | 172.5 |

正确解读：

- K5/PT0*: 对 K8V4 mean −28.8% / 容量 −11.8%；对 FP8 mean +20.5% / 容量 −31.8%。不能把前两个 headline 百分比贴到生产 FP8。
- K6/PT1024：对 FP8 mean +7.61%、cache −7.58%，且 PPL、P99 都没有占优；对 K6/PT0* mean −11.73%，加 tail 的价值来自近期信息但不是每项指标改善。
- K7/PT0*: 同 16K/152.5 MiB，mean 比 K6/PT1024 低 15.42%，top1 高 1.56pp；对 FP8 mean −8.99%，PPL 略高。16K 等容量只是 fixed ring 与 bit rate 恰好交叉，相同配置在 200K 不再等容量。
- PT 的作用不保证单调：FP8/PT128 mean 反而更高，K5/PT128 也变差；Q4_0/PT128 在同样 95MiB 下 mean KL 比 KVarN4/PT128 更低。这支持先做廉价尾控制，不支持直接换 KV4。
- 一个样本的 256 个强制位置存在序列相关；top1 一致不等于多步工具调用成功，PPL 不直接对应答案质量，mean 降低也可能有严重 outlier 或远期检索退化。图中 BF16 相对 FP16 reference 也有差异，reference 算术路径需固定。
- 其他三模型的 51.6%、20.8%、16.1% 等是其各自控制，不能迁移 Qwen4 或 Inkling。Nano 的 index 与 draft 仍高精度；Glimmer 混合 SWA/全球注意力及 native_exact 对 QSA 不同。

### 3.2 历史 Maya 同架构较长证据

| Maya #1938 64K | PT | Cache MiB | Mean KL | P99 KL |
|---|---:|---:|---:|---:|
| Q8 | 0 | 786.25 | .007402 | .081395 |
| Q8 | 1024 | 826.25 | .007132 | .079078 |
| K7V7 | 1024 | 736.25 | .007204 | .079313 |
| K6V6 | 0* | 636.25 | .008628 | .092817 |
| K6V6 | 1024 | 656.25 | .007784 | .084511 |
| K7V5 | 1024 | 656.25 | .008516 | .092631 |
| K6V5 | 1024 | 616.25 | .008655 | .094452 |
| K5V5 | 1024 | 576.25 | .009226 | .099946 |
| K4V4 | 1024 | 496.25 | .011855 | .123377 |

[原始 Maya #1938](https://github.com/mw00/project-maya/pull/1938) 与 [短 MTP 对比](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/docs/qwen4moe/KV_BENCHMARKS.md#L47-L65)。K6V6 对 Q8/PT0 省 16.5%，mean +5.16%；K6V6 同价优于 K7V5，证明不应先验强制更多 K bits。Maya Q8 是 INT8 块量化，Tundra 是另一种 FP8/尺度，本地 E4M3 每 token/head FP32 scale；不同内核和精度不能跨表算改善。Nano 的同一配对原型说明工程生命周期可能可借，非本地 4090 Qwen4 性能承诺。

### 3.3 上游性能与未通过的部分

[性能和覆盖报告](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/docs/bench-results/2026-12-29-kvarn-precision-tail/REPORT.md#L24-L81)：双 3090、384/4096 prompt、64 output、PT0、ABBA 两次/arm；以标准格式为对照。

| 输入 | 候选 / 对照 | Prefill 相对差 | Decode 相对差 |
|---|---|---:|---:|
| 384 | K4 / Q4_0 | −2.32% | +1.40% |
| 384 | K6 / INT8 | +1.17% | −2.37% |
| 4096 | K4 / Q4_0 | −20.27% | −5.00% |
| 4096 | K6 / INT8 | −26.14% | −6.83% |

5.6–5.99 倍只属于上游自己早期 KVarN partial attention 两个 kernel 的改写，不含 merge、encode 与完整模型。没有 K5/K7 等条件完整 GPU 吞吐，没有单 RTX4090、真实 129K/170K/200K、xhigh、DFlash2 多槽+VMM 数据。上游 targeted CTest Qwen 每几何 6/6、每套140 CPU/CUDA byte 检查、45 注意力比较最大误差约4e-7；全仓 Qwen4 Release CTest 10 pass/25 fail/595 not run/3 skip，tools/check 超时、Windows serve access violation，Linux packaged/长检索/完整 greedy-spec parity/峰值 VRAM 未充分验证。不能整包直接移植。遇到上游以后新的合并、修复或 benchmark 要固定其新 SHA，重做差分。

---

## 4. 4090 显存模型：逻辑、物理页、完整峰值三套口径

### 4.1 逻辑主 KV（含满槽 scale 和 ring）

本地实际 [QsaKv](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session.rs#L115-L140)、[memory.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/memory.rs#L289-L304)、[PoolLayout 及固定刻槽](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/state.rs#L176-L300)。每 token 10×2(K/V)×2 heads×256=10240 标量。主 KV payload 10,240 B/token；FP32 scale 160 B/token，**现有 scale 随满槽 cap206848 固定映射 31.5625 MiB/slot**。只计有效长度 n 的 FP8 值和 scales 的逻辑公式 10400n；实际 full slot 账应使用满 cap scale。

KVarN 含 header 的历史存储：
 
    side_row(b) = 2 heads × 2 slices × (768/128 + 16b) = 24 + 64b B/layer/side/token
    row_all(bK,bV) = 10×[side_row(bK)+side_row(bV)] = 480 + 640(bK+bV) B/token
    n_round = ceil(n/128)×128
    allocation_kv = n_round×row_all + ring_rows×20480
    ring_rows = align128(P + 127 + pending_reserve)
    pending reserve: 默认估计8，实际按当前 verify/prefill/rollback contract 核实

按全长冷块预算再加真实尾 ring，**不预支“删除尾部冷存储”的收益**。上游实际可能只映射已封组 tile，出于保守 admission 要考虑输出增长直至最大合同；候选任何优化要提交实际 committed/allocated/retained 三类字节。单槽非完整页、完整容量 scale 需要分开统计。

| 配置 | History bytes/token | 170,000 token 主 KV MiB | 200Ki 主 KV MiB | 3×170,000 比 FP8 省 MiB |
|---|---:|---:|---:|---:|
| FP8（含固定满槽 scale） | 10,240 + 固定scale | 1691.72 | 2031.56 | 0 |
| K7V7/PT0*（256行） | 9440 | 1536.46 | 1848.75 | 465.76 |
| K7V7/PT1024 | 9440 | 1556.46 | 1868.75 | 405.76 |
| K6V6/PT1024 | 8160 | 1348.81 | 1618.75 | 1028.73 |
| K6V5/PT1024 | 7520 | 1244.98 | 1493.75 | 1340.21 |
| K5V5/PT1024 | 6880 | 1141.15 | 1368.75 | 1651.70 |

表使用 ceil(n/128)；两个 170K 口径必须区分。170,000 是给用户简报的理论例；台账中的 170K 物理表按 170Ki=174,080 估算。禁止把逻辑净省直接作为物理池的可用余量，也禁止计入权重、索引、草稿状态未实际释放的字节。三路 170Ki 的实际逻辑节约约 1055.63MiB（K6/PT1024）或 478.13MiB（K7/PT0*），但物理页不同。

### 4.2 v541 @3 物理页近似（必须做 KP0 校准）

[本地 PoolLayout](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/state.rs#L238-L300) 现为 20 个独立 K/V region，2MiB 页面；每 4096 tokens 主 KV 20页=40MiB；固定区与 checkpoint 按 carved_bytes 再页对齐。旧 M 表按每槽 512MiB（固定区+一个 checkpoint）；@3 索引省126.25MiB，因此粗略 385.75MiB/slot。新格式减满槽 scale31.5625，再加 ring5/25；**这不是运行时真实 fixed_blocks**，只是可复算账本旧图的现版本映射，后续要取实际数据、对齐和 growth。

下表 129Ki=132,096；170Ki=174,080；200Ki=204,800；64Ki=65,536；90Ki=92,160；32Ki=32,768。池5840MiB。每 layer 每侧独立按 ceil(whole-tile bytes/2MiB) 两次。固定区仅估一个 checkpoint，不含二次 startup checkpoint、额外原始尾 checkpoint、临时 tile、copy staging、输出 growth、graph resume state、scratch。负余量不等于 OOM，可合法换出。正余量也不自动等于通过。

| 活动长度 | FP8 估 MiB / 余量 | K7V7 PT0* / 余量 | K6V6 PT1024 / 余量 | 评估优先级 |
|---|---:|---:|---:|---|
| 3×129Ki | 5117.3 / +722.8 | 4677.6 / +1162.4 | 4257.6 / +1582.4 | 已合成达标，负对照 |
| 3×170Ki | 6317.3 / −477.3 | 5877.6 / −37.6 | 5217.6 / +622.4 | 首要容量翻转 |
| 170Ki+2×64Ki | 4157.3 / +1682.8 | 3877.6 / +1962.4 | 3537.6 / +2302.4 | 已有 mixed 负对照 |
| 200Ki+2×32Ki | 3797.3 / +2042.8 | 3597.6 / +2242.4 | 3297.6 / +2542.4 | 常见短子任务成本对照 |
| 200Ki+2×90Ki | 4997.3 / +842.8 | 4637.6 / +1202.4 | 4177.6 / +1662.4 | 旧方案边界现在大致可 fit，非首要 |
| 200Ki+2×129Ki | 5797.3 / +42.8 | 5357.6 / +482.4 | 4817.6 / +1022.4 | 输出增长/主+重子候选 |
| 3×200Ki | 7157.3 / −1317.3 | 6717.6 / −877.6 | 5937.6 / −97.6 | 不承诺全驻留，只做安全压力 |

真实 v539 三路170K 的 prompt 随 turn 追加约2K、输出160–400 token，长度不恒定，此表只帮助定位机会。实际 3×129K 已实测通过，**不为这个场景开启有损编码**。K6 净余622MiB 不是最终承诺，如果三槽额外尾快照各25 MiB+kernel scratch、增量预填、页分裂后仍有足够余量且省掉真实 swap，才进入后续 GPU 窗口。3×200Ki K6 并不满足估算，K6V5 理论余262MiB 更紧，不为宣传目标主动放宽质量。

### 4.3 可复算预算脚本（说明性伪实现，可直接转成 CPU 工具）

~~~python
from math import ceil
MiB = 1 << 20
G = 2 * MiB
CAP = 206_848
L, H, D = 10, 2, 256
POOL = 5840
SCALE_FULL = L * 2 * H * CAP * 4 / MiB
FIXED_APPROX = 512 - 126.25  # 旧 M 的一 checkpoint 预算减 @3 索引实际节省估值

def tile_len(n):
    return 128 * ceil(n / 128)

def side_row(bits):
    return 24 + 64 * bits

def ring_rows(pt, pending=8):
    return 128 * ceil((pt + 127 + pending) / 128)

def fp8_logical(n):
    return n * 10240 / MiB + SCALE_FULL

def kvarn_logical(n, k, v, pt, pending=8):
    ring = ring_rows(pt, pending) * 20480 / MiB
    return tile_len(n) * (480 + 640 * (k + v)) / MiB + ring

def pages_mib(bytes_):
    return ceil(bytes_ / G) * G / MiB

def fp8_pool(n):
    return FIXED_APPROX + 2 * L * pages_mib(n * 512)

def kvarn_pool(n, k, v, pt, pending=8):
    ring = ring_rows(pt, pending) * 20480 / MiB
    fixed = FIXED_APPROX - SCALE_FULL + ring
    return fixed + L * (pages_mib(tile_len(n) * side_row(k)) +
                        pages_mib(tile_len(n) * side_row(v)))

for n in (129*1024, 170*1024, 200*1024, 170000):
    print(n, fp8_logical(n), kvarn_logical(n, 6, 6, 1024),
          kvarn_logical(n, 7, 7, 0))
for lengths in ([129*1024]*3, [170*1024]*3, [200*1024,129*1024,129*1024]):
    old=sum(fp8_pool(n) for n in lengths)
    new=sum(kvarn_pool(n,6,6,1024) for n in lengths)
    print(lengths, old, new, POOL-old, POOL-new)
~~~

实际脚本以真实 shape、granule、fixed_blocks、checkpoint_blocks、pool free、高水位及 owner/epoch 读取替换 FIXED_APPROX。对 K≠V 必须分别 mapping；页可跨 slice 时必须确保**整个 tile**已 mapped，不可沿用 raw row 的 mapped_rows 近似。保留两级 check：申请前原子 admission 返回 on failure no change；map 后实际 mapped/free ledger 对账，错误时 fail closed。页表、尺度与 header 必须按 layout id 验证。

### 4.4 速度的物理边界

QSA 每 query 仅选择 2048 左右的历史位置；不是读完整 170K KV。压缩主要减显存和主机换入字节，不能按存储比例外推单路 decode。原本 54K FP8 vs F16 的 decode 基本不变。KVarN 引入 FWHT、按位 unpack、F16 ring 分支和封组计算；K6 与 FP8 可能减 cache 流量，但同时增加计算与 launch/同步，端到端可能慢。PCIe 约 8.1 GB/s：少搬 1GiB 理想带宽时间约 0.13s（若这一 GiB 真正在一次 H2D 上减少），并不是 2.46s 全可归还。最大的收益须来自原先第三槽换出变为可同时驻留，消除排队/restore；若没有换出，收益可能为零。

---

## 5. 本地实现设计与代码接入点（仅建议）

### 5.1 精确区分已经有的与真正新的

| 本地已有 | 目标增量 | 核心风险 |
|---|---|---|
| QsaKv::Fp8/F16 与 per-token scale | PackedKvarn + raw-tail 的格式描述符，原 FP8 路径不变 | 任何 reader 误解 layout |
| 位置映射的 VMM region / 统一 BlockPool | K/V 独立压缩 tile byte span、ring 与必要快照固定区 | mapping、alignment、部分失败回滚 |
| StateTxn / validate / commit / rollback | provisional tile 与原始尾副本、canonical cutoff | 已提交前缀不可改写，pending+seal 跨界 |
| park/unpark、host extent、prefix checkpoint | versioned sealed group + exact live suffix + frontier 快照 | 深回退、copy fencing、泄漏 |
| DFlash2 verify / sampled target residual / MTP | 只换目标 KV reader/writer，保留草稿状态及 sampling 合同 | acceptance shift，token 配对不同 |
| ATTN_SHARE、CUDA Graph、合批 8 rows | 已有共享读取与 rows table 接新 codec | graph key、混合热冷与多槽 |
| F16 sealed index keys，F32 raw ring、QSA top-k | 不动；必要时打点 cold/hot 命中率 | 把索引压缩与本文混淆 |

路径（固定候选 7d786405；开工后可能重命名，不乱建新框架）：
 
- [session.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session.rs#L29-L54) StateTxn 等价性说明；QsaKv、copy_rows/bytes；cands/drafts/launch/lazy/prefill/looped/state/prefix。读者必须覆盖全部 pattern match 和 debug path。
- [session/state.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/state.rs#L102-L300)：StateSlot、SlotMem、SlotShape、PoolLayout、map_rows、checkpoint_lens；[park/unpark](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/state.rs#L830-L910)。检查其他 active hostpark/prefix 分支也适用，不只老 Parked。
- [memory.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/memory.rs#L289-L304)：统一逻辑 bytes，另外输出物理页和完整 peak 口径。
- [session/launch.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/launch.rs)、[prefill.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/prefill.rs)、[lazy.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/lazy.rs)：writer/readers、plain/verify/prefill/mixed shape、graph capture/restore。
- kernels-src/cu/qwen4 与 crates/kernels 的原生 launch ABI：按 Qwen4Ops::attn_prep8 / attn_sparse8 及 Qwen4Rows 的 KV8/StateOff 表搜索全部 caller。新格式必须覆盖 plain、graph、prefill、batch 和保有一致 oracle，不以自动悄悄 fallback 伪装通过。
- 新型状态字段建议包含 format version、geometry、k/v bits、tile tokens/channels、scale rounding、rotation/layout、tail、pending reserve、seal frontier、valid/history count、ring head/gen、slot/run ID、model/plan/tokenizer identity、snapshot epoch；GraphExec key 包括布局与 slot 地址 generation。数据不兼容要拒绝，不做隐式转换。

### 5.2 小环和生命周期

旧 Maya Qwen4 的 [q4_plan_kv](https://github.com/Anbeeld/project-maya/blob/a7df15f49c3ddbf561047f2ad41ce70f242ea2a9/src/qwen4moe/q4_dev_step.cpp#L1017-L1026) 以 next_pow2(max_append+PT+128+128) 给原始环。4096 +1024+256=5376→8192 行=160MiB/slot；若直接全 chunk 写入这个环，三槽 480MiB。上一方案的价值是借 [Nano prepare/retain/append](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/gpu/nc_kvarn_store.cuh#L68-L107) 解耦：

1. 原始 K/V 在本层当前 append 投影 workspace 内生成，经过与现有 FP8 writer 等价的 normalize/RoPE 后先保存 FP16 原始值。不能从 FP8 byte 重建保真参考。
2. 历史已封组块通过 packed region 读，未封组历史用 exact ring；当前 chunk 的因果可见的新行直接从 workspace 读取。对 prefill query 位置 q 使用 canonical C(q)，不可用 chunk 末尾一张最终 ring 表代替所有 query 的视图。
3. 每层节段完成后 seal 合法的 full tile，retain 保留最后 snapshot/rollback 所需行，必要的旧 tail 单独版本化。长 prefill 不先把完整 4096 行覆盖到只有 1280 行的小环；若需要 staging，计入峰值和 latency。
4. 事务需要的 prior exact rows 不可被写覆盖，使用 reserve 或 non-destructive shadow；tile publish 与 StateTxn commit 原子对齐，已提交 immutable prefix 的历史版本不能被无通知覆写。
5. post-cutoff old row 可选择压缩表示；如果因 checkpoint rewind 需要同一个 token 的原始 representation，而原始 ring 已被回收，则从精确 checkpoint 重新构建或显式重算。禁止把已量化 row 反量化当成 original FP16。
6. slot 正常可见状态仅 committed; pending branch 和 speculative tile 不可被其他 session 读，快照只保存已提交 frontier；copy event 完成之前不能释放/reuse page。

上述是 25MiB 小环方案成立的条件，不是已测试的 Tundra 真实长 prefill 能力。若不能做到，应先编写安全但较大 ring 的实验 arm，并把其 135MiB/slot 额外空间记账；不要通过缩短 prefill/chunk 或历史来隐匿。

### 5.3 封组提交与 graph capture 的最关键专项（P0）

本地 StateTxn 已有重要前提：不需要复制位置索引型 KV row，因为未接受的 row 位于未来 positions，当前已提交状态不会读取，下一次覆盖即可。KVarN 的 128-row tile 跨多位置，若编码重写早于提交边界的历史，已有证明不成立。

上游 [kv_ext_rollback.hpp](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/include/strata/core/kv_ext_rollback.hpp#L8-L44) 每 slot accepted-prefix commit，拒绝只回退 end/ring_head；[snapshot](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/core/kv_ext_snapshot.cpp#L15-L77) 按 committed frontier、geometry/format/ring header 验证，保存已提交 tiles 与能够复现最后 query 的 raw suffix，不包含 rejected drafts。借其合同和反例，不照搬内存管理，当前 PR 的 VMM/合批互斥明确存在。

**新增差分问题：** [verify.cpp#L4381-L4395](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/core/verify.cpp#L4381-L4395) 在窗口内把第一步传作 committed frontier；[partial L78–83](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/qsa_ext_attn_device.cuh#L78-L83) 限制可读 cold boundary 为 min(已提交 frontier 的 cutoff, query cutoff)。[测试 L154–169](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/tests/cuda/kv_ext_qsa_test.cu#L154-L169) 批量计算后对同一个窗口的第二行用同样 committed frontier 提交单行 attention，证明同一冻结视图下几何相等，**不证明真实逐 token 推进和提交后的视图相同**。如果 P=128、q255 与 q256 在同一 verify，第一行尚未封组；而真实 sequential 提交 q255 后，q256 的 0..127 位置应为 cold。这可能改变逻辑表示、logits 和接受率。它不是已观察到的 bug，必须在适用形状真实差分验证。

拟议三种策略：

A. **安全边界切分（首版）**：verify 的 query interval 不跨越 C(q) 的跳变；动态调整宽度，让每轮在 cold frontier 跳变前结束，commit+seal event 完成再开下一轮。保留最大上限8，记录减少的候选 rows 与实测时间。以 DFlash2 固定 round trace 仿真 overhead，若损失过大则进 B。prefill 同样按层/必要 seal boundary 处理，不能把整个 chunk 强制变为单 token；按分块分段或使用已合法 staged tile。
B. **provisional immutable tile**：可预编码完全位于已提交史且恰好在后续 query 变 cold 的 group，写入 shadow、不改 published prefix。按 query position 选 cold shadow/hot original，pending tile 若含候选前缀，必须独立 ownership 并只在所有依赖均接受才 publish，否则丢弃。读时禁止未来 row 参与 128×128 拟合，必须保证 tile 在该 query 前已完整可见；拒绝后重算覆盖，带 event + epoch。
C. 保留上游冻结-window 语义当独立实验诊断，不直接上线。如果 verify 只能定义不同于 sequential 的数值路径，就无法称投机输出保持原 target，必须判本专项兼容 FAIL，不能用 KL 平均来掩饰；此路不合生产。

优先 A 做 correctness baseline，再以 B 改善性能；不是移植完整新 runtime。对 PT0* 尤其要注意 cold tile 可能含 pending 早期 rows；PT1024 下小宽 verify 的 tile 信息通常在更早 committed 历史，便于 Shadow，但不能假设所有 prefix rebuild/long append 都满足。

边界专项测试表（同一个原始输入，独立 sequential commit oracle，强制相同 token 与位置，不以同一 frozen boundary 的两条 kernel 路径互比当充分证明）：

| Case | 位置/配置 | 操作 | 必须验证 |
|---|---|---|---|
| TX01 | PT0* q127→128；再255→256 | sequential vs width2/4/8 | cold boundary 变化正确，逐 row logits |
| TX02 | PT128 q255→256 | keep0 / keep1 / keep all | 独立单行提交、reject sentinel |
| TX03 | **PT1024 q1151→1152** | width1/2/4/8, keep1/all | 头块 0..127 被封，exact count 1152→1025 |
| TX04 | PT1024 **169983→169984** | 高位绝对位置、环多次回卷 | frontier 168832→168960，不能低位 modulo 当全局 pos |
| TX05 | 两槽 PT1024 不同 residue | 合批同一 width8、一个跨封组一个不跨 | row owner/epoch，独立 oracle |
| TX06 | PT1024 near page boundary | 只保留 accepted prefix，失败注入 | 无越权访问/旧 tile 误读/泄漏 |
| TX07 | prefill 127/128/129/1024/2048/4096 chunk | 固定老师 token 比较不同 partition | 同一 query cutoff，不看未来；保留逐位或现合同误差 |
| TX08 | 1/3/7 draft reject, sentinel poison | 重新提交不同后续 | 未接受 row/tile 不影响下次 query |
| TX09 | 远期 rewind 早于 ring 起始 | park/reset/prefix restore | 从 exact checkpoint 恢复或可验证重算 |
| TX10 | projection、encode、map、copy、commit、graph capture 任一步失败 | 注入 OOM/launch error/取消 | session poison/reset；无部分 publish，释放资源 |
| TX11 | CUDA Graph 首次 capture/replay、重新换 slot | 同地址反复 unmap/map | epoch、事件 fence、graph key；旧句柄不可读新 owner 历史 |
| TX12 | forced greedy 与 sampled T0.7/T1.0 | DFlash2 提案、同 logits residual sampling | 分布正确、严禁把 raw logits 差异说成 RNG variance |

说明：引用的 PT1024 高位测试与 1151→1152 由确定性公式复算（不是实测）；对完整历史的 sorted selected IDs 可合成刻意选中刚封组 tile 的行，确保不出现 test pass 因为只选热端或未碰 boundary。构造一个故意使用 frozen frontier 的坏实现和一个忽略 rejected sentinel 的坏实现，两者必须被 oracle 抓到。只验证平均 cosine 不够。

---

## 6. SM89 内核探索：先证明不破坏质量，再测性能

### 6.1 建议最小设计

- 以 CPU f64 attention 为 ground truth（从相同 packed bytes 解码；另以旧 FP8/F16 参考来评估真实量化误差）；CPU/CUDA encode bit parity 需要明确 FP16 收敛、nearest-even、异常输入拒绝，区分 FP32 FMA、CPU 非融合与 GPU math。小随机测试先要求上游相同格式的 bit-level byte 检查；不同架构数学次序变化时限定误差、测 logits 和排序，不任意放宽。
- CUDA encoder：scope 固定 128×128；默认 16 轮，8 轮仅在质量完整独立通过后作为速度消融；动态共享内存 67KB 是真实资源约束。用 ptxas resource、sm89 SASS、occupancy 和 spill 确认。不使用 SM120 UMMA/FP4/TMEM/smem cluster 或假定 Hopper TMA。报告 launch 数、时延分布和 resident bytes；CPU 参考非生产长序列数据路径。
- Decoder：保留现有 sparse kept IDs 生成和因果，cold query Hadamard 一次；cold value inverse transform 在分区 epilogue；热精度尾直接读取。首次用独立可读 kernel，不为省几个 shuffle 破坏归一化，再加入 grouped loads 和 duplicate reuse。两 query shared only 同一个 session/run、同一 tile generation、同一 storage class，跨会话同 token id 不代表 K/V 相同。
- 试验 Q len=1,2,3,4,5,7,8；128/512/2048 selected，空/masked，全部 cold/全部 hot/混合，特意让相同 selected ID 在两 query 下 hot/cold 不同，查 merge LSE 与输出一致性。要覆盖 GDN 与 PLE 不受影响，draft backend 保持相同。
- 编码/解码 kernel 与 VMM map 不是一个性能指标。单块 8/16 iters、full tile 每层10×K/V 维度组成；记录普通轮和 seal 轮 P50/P99/max，总 encode cost/token、capture fail/retry、未命中 logit skew。吞吐报告必须包括该成本、CPU 控制和 pending clone。

### 6.2 最小 microbenchmark 矩阵（生产不中断时不得占 GPU）

| Arm | writer | reader | 要衡量 |
|---|---|---|---|
| B0 | FP8 原路径 | FP8 原路径 | 同一新版二进制 flag off 基线 |
| B1 | FP8 + 原始热环 | FP8/hot 混合 | 无复杂 encoder 额外开销和 tail 的纯作用 |
| B2 | K6V6 PT0* | scalar decode / CPU oracle | codec 的远历史误差 |
| B3 | K6V6 PT1024 | 直接压缩空间 kernel | 主候选 |
| B4 | K7V7 PT0* | 同 B3 | 保守质量对照 |
| B5 | K6V6/PT1024 | 全解压 workspace oracle，仅微基准 | 证明 direct 算法，不是生产路径 |
| B6 | B3 stage/group load | grouped cold/hot sharing | 只有 measured I/O/occupancy 改善才保留 |
| B7 | B3 boundary split vs shadow | 同读布局 | 独立验证可用 rows、peak、P99 |

记录 N=8K、32K、129Ki、170Ki、200Ki；同一有效 n、同 selected IDs/顺序、同 query/value 源和模型、冷/热同采样顺序。测显存 DRAM GB/s、SM/TEX/L1/L2、global load transactions、register/shared/local spill、kernel 排队、CPU encode 时间、host staging、每轮实际 accepted tokens。ncu 需本机许可，若 profiler 不可用，以无 profiler ABBA + nsys/已有诊断代理测量；不要改驱动安全配置。

---

## 7. 分阶段执行合同、门控、产物

**所有以下 PASS/GO 是未来的拟议实验门，不是已通过。** 用户未要求当前实施；只有授权实验时才占用计算机/GPU，禁止修改生产 run.sh 或权重。既有 gate 以仓内 AGENTS.md 最新规定为准；下面非劣效建议在首跑前冻结，不根据结果改阈值。报价式任务预算仅建议。

### KP0（P0）：容量与真实需求，先 CPU

- KP0-1：核对 M4 回执（先跑原规则，不引入任何候选参数、模型修改）；主会话每 turn 启动两个子代理且至少一次真实三路 in-flight；全部 HTTP 200/完整、无 panic/guard drift、工具 schema/type 正确，6 turn ≥5 全检查，nginx HTTP check 无 FAIL。若 M4 不通过，先解决已有问题，新 KV 不应遮掩根因。
- KP0-2：从当前 pool 布局输出**不含请求正文**的计数：每槽 actual tokens、max context/growth、valid K/V bytes、full-capacity scales、fixed/index/raw/GDN/PLE/draft/ckpt、已映射页、实际 host roundtrip bytes、evictions、queue time；已有 aggregate 允许就只读复用，不读取保留日志 token/文本。
- KP0-3：在固定 182 负载中重放 allocation trace（如只公开 summary 不足，则在授权时用公开 CPython 合成复刻 12 步）；给出 actual live lengths 高水位与提交需求，验证 `old_pool_need – exact_savings + new_ring/align/snapshot/extra_scratch`。保留 same latency measurement 窗口（count full started、cold/post-cold/crossers、所有失败与未开始）。
- KP0-4：比较原 FP8 下按需 scales/封闭索引的映射和 host checkpoint 回收的独立低成本 arm（已有 M1 决策在129K 不重开；若实际170K缺口可用它们闭合，更少数值风险）。不得因理论省了空间就预调大 pool，实测 minimum free 与 peak 必须符合合同。
- KP0-5：只有真实或合成目标 3×170K 有实际 restorage 或等待、并且有效 app 有相近需求时继续。建议物理净节省至少 512MiB 或明确跨过 admission margin 且改善至少一个真正的使用目标；不能仅靠 16K 品牌 KL。
- Deliverable：`kp0_budget.json`、`kp0_loads.csv`（去内容聚合）、`kp0_decision.md`。结论 PASS/NO_NEED/DEFERRED；NO_NEED 不分配 GPU。估时 0.5–1 人日 CPU，非 GPU 窗口。

### KP1（P0）：codec 原型 + tail 的精度试验

- KP1-1：实现独立 CPU encoder/decoder，固定 128×128，支持 bits2..8 或先对称6/7，保存每 slice/header 的 exact bytes。参数和输出类型带 manifest；CPU 逆变换、浮点 rounding、zero/min/max、NaN/Inf、overflow/invalid length。
- KP1-2：建立三类 fixtures：常数/全零/对称极端/边界 rounding；离群值与 f16 scale clamp；从公开合成 Qwen4 测试中未来可提取的 K/V（只实验场景，非生产日志）。对 128/256D、1/2 head、多 tile、非对齐最后 tile 特别检查。上游 140 byte checks 作为 testcase 数量参考，不能宣称已通过。
- KP1-3：精度矩阵先小样本 B0 FP8/PT0、B1 FP8/PT128+1024、K6 PT0*/1024、K7 PT0*/1024；加 K5/K6V5/K7V5 只在明确需要不同容量档时。先做固定 index rows 的单层注入隔离 K 与 V 误差，后做整网 attention（不能用真实生产导出内容）。验证在 K 与 V 分别压缩时哪些层更敏感，按质量选候选，而非预先规定 K 多一位。
- KP1-4：CPU/离线评估每层冷/热选中数量、softmax 权重质量和远端位置的召回；用固定位置采样看 8K/32K/128K/170K/200K early、middle、tail，needle 需覆盖远离 hot-tail 的内容，不能新格式只测最后1024。
- KP1-5：通过数值、内存筛选后冻结最多两种格式进入 KP2；K6V6/PT1024 默认首选、K7V7/PT0*保守质量 arm。如果 FP8+PT 无收益或 K6 明显失败，不为 PT 宣传继续。若两者质量 fail，保留 FP8；若 3×170Ki 预算不满足，才考虑 K6V5。
- Deliverable：`codec_oracle`、`fixtures_manifest.json`、`quality_screen.csv`、`kp1_report.md`。0.5–2 人日 CPU；需要真实模型 logits 的部分在实验窗口授权后运行。

### KP2（P0）：StateTxn、VMM、checkpoint、合批

- KP2-1：建立独立 cache format version，不更改默认 FP8；typed layout 描述、K/V 独立 stride、完整 tile map、overflow/invalid config fail closed、graph identity。
- KP2-2：实现小环生命周期，先边界切分 A，完成 TX01–TX12；必须有两个错误注入版本在拒绝路径被测试发现。对发生冷/热 representation 转换的 query 单独校验，不仅最终 token。
- KP2-3：检查 prefill 切分、普通 decode、MTP、DFlash2、两/三 slots row table；如果选择 B shadow，再做逐位或预定容差的 A/B 相同 canonical cutoff。注意 sampling 对接受策略变化会改变 seed 消耗；不能仅凭 seeded free generation 不同判定错误，也不能因此跳过 forced logits 和目标分布正确性。
- KP2-4：VMM 逐同 owner map/unmap、在仅部分页面可用时事务 rollback；park 设备到 host 目录分区快照和回迁 previous/next state；host prefix pool 与 cold groups/extent shared 时只允许同已授权 identity 且 immutable。初版保持原 host prefix 机制，禁止 cross-slot 复制新 format 无校验。
- KP2-5：深回退至原尾部外、prefix eviction、session reset、取消、超时、OOM、builder/thread/graph 错误必须合法恢复/显示失败。snapshot 中未填满 group 原始 bytes、完整 tile、metadata 和 N 等字段精确记录，版本不符/校验错必须拒绝，不伪成功。
- KP2-6：测试 multi-session 不同长度/不同 tail residue，不引入全局 mutex 把实际并发变回串行当 PASS。请求输出 token 数/模型质量/有效上下文不变。
- Deliverable：`txn_oracle_report.json`、`vmm_page_census.csv`、`fault_injection.txt`、`bitwise_compare.txt`、`kp2_decision.md`。建议 2–5 人日；没有事务 PASS 不做 GPU 性能宣传。

### KP3（P1）：SM89 kernel 可用与性能

- KP3-1：SM89 build flag、CUDA warp-shuffle baseline、ncu/SM 资源检测，B0–B7 先小 shape，再逐层全形状。encoder 对齐、actual shared、launch event trace，GPU BF16/F16 reference 路径不变。
- KP3-2：同 prefill 大小、多 seed、ABBA interleave；fixed trace A/A C/C 比 0.99–1.01；A/B open group and sealed query 混合，graph warm/cold，测完整 time per round / tokens per round 别只看 TG。
- KP3-3：保守无压缩压力负对照需单路固定回放 95% 上界≤1.01（与台账原 M 目标一致），不能通过降低质量或输出长度达成。若该严格门下任何格式都失败，但真实容量明显获益，只能作为独立 opt-in 研究由用户另决，不能自动宣称过门或改生产。
- KP3-4：注册实际工作区，打点全流程显存最低、活动槽容量增长、cold/hot ratio，device free≥1024MiB 的原 M 约束要在同条件满足；把 ring+scale+tiles+checkpoint+pending shadow+extra workspaces 全计。若超量，先查是否有可减低 lifecycle 成本，不能减少真实上下文。
- KP3-5：正式质量门通过后，固定回放必须复测 greedy/spec consistency，真实 xhigh paired harness，统计 acceptance/token 数、tool-failure 和 P95。K7 比 K6 更高位也不能默认质量合格。
- Deliverable：`kernel_abba.jsonl`、`quality_receipts`、`memory_peak.csv`、`kp3_report.md`。建议 2–4 个受控 GPU 窗口，先短再长；GPU 时长由 KP2 成本预测并另获授权。

### KP4（P1）：最终并发价值验收

以下测试使用原 M 的 @3 固定候选，待生产版本变化则同构重冻。保持 Pi/Codex、xhigh、模型、input fingerprints、草稿、采样/seed、到达时间和行为一致; 负载不能依据结果只筛成功。

| Workload | FP8 基线 | K6/PT1024 | K7/PT0* | 核心验收 |
|---|---|---|---|---|
| 单路 8/32/129/200Ki | A | B | C | 单路无回退；完整 quality |
| 2×129Ki | A | B | C | 每路相对独跑份额≥60%（原计划） |
| 3×129Ki | A | B | C | 不重新优化旧达标项，至少维持当前；P90≤1.5s |
| 3×170Ki | A | B | C | 不压缩历史；真实页驻留与 host restore 次数，P90≤1.5s 为**新目标** |
| 170Ki+2×64Ki | A | B | C | mixed 负对照、P99 gap |
| 200Ki+2×32Ki/90Ki | A | B | C | 容量容易满足的负对照 |
| 200Ki+2×129Ki | A | B | C | 主会话+重型子代理，高水位与增长后仍合法 |
| 3×200Ki | A | B | C | 压力测试，允许安全换出/等待，禁止 OOM/伪称全常驻 |
| Codex M4 + 边界扩充 | A | 最终通过者 | 有条件 | 完整 tool schema、结果、失败/取消、真实用户体验 |

固定原始 replay：M 背景/主 requests 都来自公开合成夹具；3×129K 和 3×170K 应报告所有开始、cold、warm、crossers、未开始、失败；不使用 earliest-completion cutoff 删除慢样本；首字、inter-output gap、round gap 定义一致，不把二者混用。真实客户端验收 M4 原合同先过，然后以相同 gateway/Responses 跑候选，附 p90TTFT、P99 pauses、每路 throughput share、queue/restore latency 和全完成 wall；对真实独立任务采用 pair/repeat, seed 分层。

拟议 go 条件（事先冻结）：
1. 3×170Ki 实际不发生 running-slot eviction，至少一个容量场景从不 fit 到 fit；否则实际物理节省 ≥512MiB 且显著降低真实 host restore/queue，必须明确证明有效。
2. 可复用前缀请求 P90≤1.5s；round pauses P99≤400ms、全请求最大≤1.5s；不许丢掉任一失败。若无法达到新 170Ki 门，报告并标记 HOLD；不要修改原 M4/129K gate。
3. 2/3 路每路相对独跑 ≥60%/45% 是原计划目标；如基线未严格达到，候选首先不得恶化，正式比较需按同任务确定 policy，不能利用第三路排队使前两路份额看似高。
4. 用户真正要的不是 tok/s：相同任务输出质量下成功任务/小时、墙钟每成功任务、最长停顿改善。建议在容量受限混合负载至少获得 ≥10% 端到端每成功任务收益，置信区间不跨“无收益”；短负载不得有显著回退。冻结后不得调门。
5. 未满足 quality/safety 或单路严格门，不默认开启，不把 K5 当低风险补救；保留独立研究分支，停止有损格式线。OOM/abort 正常报告而非改变模型或压上下文。
6. 实际生产 rollout 需要用户另行批准，已安装 @3 不表示 KVarN 获批。任何试验观察失败由当前配置回滚，完整状态恢复/冷重建先验证，再开启服务。

Deliverable：`kp4_all_req_summary.json`、`paired_task_results.json`、`resident_pages_by_slot.csv`、`peak_memory.csv`、`failures.md`（仅公开夹具/去内容）、`acceptance_decision.md`。若通过才形成最小 PR（只一个 format flag），保留旧默认并附复现步骤、门控及许可证明。

### KP5（P2）：条件性位宽与 Inkling

- K6V5 / K5V5 只在 K6V6 得到足够质量余量、但 3×170Ki 的真实页仍不足时进独立 CPU筛选；需要层/侧敏感性统计和相同训练场景，不先压所有 K/V。不测试 KV2/3 作为当前部署路径。
- Inkling 是原生固定/变深循环的特殊模型，过去 T44 KV8 通过、滑窗 FP16 有其语义。只允许把**相同 loop pass/visit 的全局 KV**放在该布局下，绝不能为了省空间让第1/2/3遍的 cache/hidden state 跨 pass 共享或合并。每个 visit 的写入与读取、StateTxn/rollback、raw recurrence、draft taps 全部按自身身份。循环 pass 的 K/V 分布和远端误差可不同；先获得 Inkling 的独立 teacher-forced logits、长检索、真实工具质量与 C32 训练计划隔离。
- 该 PR 没有 Inkling 证据；不以本地 Qwen4 K6 质量结果作为 Inkling 可接受门；继续保持 C32 和循环深度实验既定计划，Inkling 的 SWA tail 如果已有 FP16 局部窗口则保留，不再盲叠加 tail。

---

## 8. 质量与统计：必须明确比谁、如何证明非劣

### 8.1 三个 reference 不可混用

1. **同格式数学 oracle**：同一 packed bytes CPU FP64 解码/attention，对 SM89 direct approximate/precision 的误差。不是模型质量；
2. **现用 @3 FP8 target**：固定模型指纹、同 sampler 和工具协议，候选只改目标 KV；评估端到端增量和质量退化，不与外部 IQ4_XS 表比较；
3. **独立高精度 F16/BF16 参考**：短/可放进显存的离线测试，分离原 FP8 本身误差和候选误差；大上下文若不能 fit 不伪造，使用短样本或分层 oracle，不放大硬件要求。

### 8.2 拟议 quality gate（在正式 GPU 前写死）
 
- 数值门先是 finite logits / mask / index selection / StateTxn 边界不串槽；同一新格式在独立 sequential、verify、restore 的数学等价按现有 G 门（bitwise 或已冻结最坏误差容忍）；对生产 FP8 相同输出不作为强制 bitwise（量化是有损），但同 target 的 speculative correctness 必须成立。
- 按同一保留集计算 token KL(mean/median/P95/P99/max)、NLL、top1、argmax margin、长上下文不同段，至少 8/32/128/170/200Ki，按题/文档 cluster 而非把全部 token 当独立样本；建议候选增量 mean KL 相对基线不超过事前允许的 ≤1.25×（高精参考作为分母时）且 P99/max outliers 受控，具体阈值使用仓内 G/E1 既有协议和校准负对照，不能从 Tundra .01 推出生产限制。
- 单一 held-out KL 过门并不足够。用 TaskBench v2 既有题目和 55题×多轮（原真实任务55×5）加 F2 near-name table lookup、num/代码、长 JSON 严格工具参数、长输入多跳/检索、真正 xhigh agent success。F2 不降 reasoning_effort。现用低比特专家已有相似命名敏感性，不能把新 KV 引起的远端错误混入已知专家问题。
- 对同题多次配对并按任务 cluster 与运行 seed bootstrap CI；建议非劣效容忍下界不低于 −2pp（示例，执行前由用户/合同冻结）；如样本量不足以判定，结论 HOLD/需要扩大样本，而不是 CI 含0即等价。若预算允许先 55×5，再按实际方差与预定效应重新规划所需样本，不用同批样本既选位宽又判最终。
- 独立 holdout: 题型分层，避免只测 copy、近期 needle 或生成长度短。对远历史选中但 token 质量不佳的场景单列。Gates 记录 exact selected IDs、relative distance、hot/cold 权重份额、loop pass（如适用）、selected PPL；不能用高 hot fraction 掩盖冷区退化。
- sampled target 分布：保证相同 target logits 下 greedy 与 spec 的 token 一致、采样 residual/rejection 概率正确。用小词表 oracle(T=0,T=.7,T=1 top_p=.95/top_k20/0)、随机种子与固定 uniforms 实验; 不强制不同 draft 产生同 seeded text 但应保证同分布、失败率和质量。验证 DFlash2/lookup/MTP 的 accepted tokens/round、proposal latency；不调 temperature 改善 acceptance。
- 质量 fail 或超时/工具参数 wrong type 均算失败，不用仅“成功的任务”挑样本；公平对照 A/B/A 或 ABBA，重复同版 A/A C/C；单项极端降质优先于 aggregate。
- 实验中不读取、落盘、上传真实生产 user prompt/answer/token IDs；公开 CPython/自建 fixture/已有合规 aggregate 做输入，保存哈希和必要可复测 raw logits（仅公开夹具），并固定数据版本。

### 8.3 历史 64K 证据与本方案的结论关系

原 12-24 报告的 K6V6+PT1024 候选不是新发现：Maya 长样本已显示其比例和最近尾价值。新 Tundra 同容量 K7 结果和 4090 最新并发表改变了候选对照与实际工作重点；因此**重新使用既有 KP0–5 编号**，补充新版实际 @3、K7 质量判断和真提交边界，而非另开一套名称重复以前失败的 KV4 项目。

---

## 9. Feature flags、复现、回滚

以下是拟议接口名称，不代表现有实现：

| Flag/字段 | 实验值 | 默认 |
|---|---|---|
| ASTRAL_Q4_KV_CODEC | fp8 / kvarn | fp8 |
| ASTRAL_Q4_KV_KBITS / VBITS | 6/6、7/7、6/5 | 未开启时禁止改变 FP8 |
| ASTRAL_Q4_KV_PT | 0 / 128 / 1024（按合同限制） | 0 |
| ASTRAL_Q4_KV_KVARN_ITERS | 8/16（按 quality gate） | 16 |
| ASTRAL_Q4_KV_SEAL_MODE | split / shadow | split（实验） |
| ASTRAL_Q4_KV_ORACLE | 0/1，debug only | off |
| ASTRAL_Q4_KV_RECEIPT | aggregate-only | off 或现有等价计数 |

不支持未知 bits、geometry、loop、pending reserve、不兼容 snapshot/codec/graph/owner、跨 GPU 形态时 fail early/fail closed，不悄悄 fallback 再打印当前候选。feature flag 必须与底层实际生效状态一同记录；prefill、spec、lazy graph、host restore、普通 decode 切换一致。初期每 session 固定 format，禁会话内动态热切换，不混用不同格式 prefix、snapshot、draft 与 graph。新的压缩格式不是 lossless，无论相同位宽能否共用 physical host pages 均须字节/身份相同。

复现最小 receipt（示例字段非实际运行日志）：

~~~yaml
experiment_id: KP4-C6-3x170
status: NOT_RUN
engine_commit: 7d7864051c42b94eb0f94a229b94ccfe6c775212
ledger_base: 649b6a0673e252129d13d7928561bf93d5351a56
base_preset: qwen4-rtx4090@3
binary_sha256: TO_BE_MEASURED
weights_digest: TO_BE_MEASURED
draft_digest: TO_BE_MEASURED
ple_digest: TO_BE_MEASURED
driver_fingerprint: TO_BE_MEASURED
profile: xhigh
format: kvarn6_k6v6
pt_tokens: 1024
kv_layout_version: TO_BE_IMPLEMENTED
pool_mib: 5840
min_free_vram_mib_gate: 1024
arrival_manifest_sha256: TO_BE_FIXED
seed_manifest_sha256: TO_BE_FIXED
started: null
completed: null
failed: null
unstarted: null
resident_pages_peak_by_slot: null
restore_bytes: null
warm_ttft_p90_ms: null
cold_ttft_p90_ms: null
all_request_max_gap_ms: null
round_gap_p99_ms: null
seconds_per_success: null
single_replay_ratio_ci95: null
quality_paired_delta_ci95: null
accepted_tokens_per_round: null
verdict: NOT_RUN
~~~

回滚路线：

1. 实验只用独立分支/构建、实验端口和独立测试数据；不写生产 run.sh、模型目录、服务进程、ledger 原条目。报告输出单独文件，不自动提交 PR/部署。在实验 flag off 时必须逐位恢复 FP8 基线；验证的是候选二进制本身，而非回退后才恢复。
2. 若 format on 失败，冻结实验 arm，记录具体 gate 与原因；不在不兼容的 cache 上直接把 flag off。关闭候选 slots、释放它们 graph/host handles、确保 stream/event fence，然后以 FP8 从匹配 checkpoint 或重新 prefill 恢复。不得复用 KVarN snapshot 当 FP8，任务协议确保不重复已执行 tool side effects。
3. 若以后获准上线：先单 arm 限流 canary 至真实 M4 通过、不改变现用模型/草稿/强度；生产回滚为换回既有已验收二进制和 preset（v541 的原生产回滚资料 [deploy receipt](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/README.md)；当时备份37de801 + @1，不把这个历史回滚点写成新候选期唯一回滚）。开跑前固定真实已知健康基线并保留 backups，恢复后通过实际 nginx chat/responses、身份/driver 与原 baseline 冒烟。
4. 所有优化默认关闭。低于门槛的候选记录为 NO_BENEFIT/NO_GO，不重复尝试相同 bits/数据和合约以凑显著；重开必须有新的原始证据和不同机制。

---

## 10. 最终检查清单（全部是未来实施验收项）

### P0：来源与 baseline
- [ ] PR head、base、实验 commit、许可 provenance 固定，外部成绩正确归因。
- [ ] 生产安装/运行状态与 main commit 三者分开；M4 原合同已通过后再安排 KP4。
- [ ] 模型 GSQ-RCO+Swift、PLE、DFlash2、xhigh、FP8 @3 baseline 指纹固定。
- [ ] 旧 T44/Q4-17b/v414/M1b/ATTN_SHARE 记录已检查，排除重复。
- [ ] 合成到达与实际去内容计数、上下文、采样及工具设置冻结。
- [ ] 实际 devicefree floor 与 VMM granule/phys page budget 记录，未使用旧4GiB门。

### KP0/KP1：容量、codec
- [ ] 三套账（logical、physical page、full process peak）一致且解释差异。
- [ ] 170000 与 170Ki 单位不混淆，完整 tile 向上取整。
- [ ] 全额 scales、tail/open group/reserve、额外 snapshot、workspace、growth 单独计入。
- [ ] 开销较低的按需 mapping 控制已对账，不因追新格式先入为主。
- [ ] 仅真实 capacity 缺口进入原型；3×129K 作为负对照。
- [ ] CPU byte codec 覆盖 bits/geometry、nearest-even/极端值/溢出/错误长度。
- [ ] CPU/CUDA packed identity 或严格预定误差已验证。
- [ ] FP8 tail、K6/K7 对照，冷热/距离层级、远端 retrieval 与 KL 保留集。
- [ ] 位宽选择与最终评估用不同保留集；不只统计平均 KL。

### KP2：事务、VMM、封组
- [ ] TX01 PT0 127→128/255→256。
- [ ] TX02 PT128 255→256。
- [ ] TX03 PT1024 1151→1152。
- [ ] TX04 PT1024 169983→169984。
- [ ] 独立 sequential commit oracle，不复用冻结 frontier。
- [ ] 故意错误的 frozen frontier 实现被抓到。
- [ ] 部分接受、全拒绝、全部接受与 poisoned rejected rows 差分。
- [ ] 两/三槽不同 residue、同 ID 不等于同 KV、slot owner/generation。
- [ ] prefill chunk 127/128/129/2048/4096 的因果/冷热读取。
- [ ] 小环 pending reserve 及深 rewind：无法精确恢复时重算。
- [ ] K/V 不同 bits 分 region map，tile 不越物理未映射页。
- [ ] map/commit/encode/event failure 注入、no partial publication。
- [ ] park/unpark/host prefix/graph snapshot 版本、CRC/校验及 fencing。
- [ ] CUDA Graph 重捕获、eviction reuse 不留旧 page/read hazard。
- [ ] sampled spec 分布 oracle 正确，DFlash2/lookup 的 context/commit 语义未破坏。

### KP3/KP4：真实质量与性能
- [ ] SM89 build/SASS resources、spill、shared memory 明确。
- [ ] B0–B7 kernel ABBA，计 encode+unpack+softmax+merge+host。
- [ ] 全 cold、全 hot、mixed 及相同 selected ID 不同 storage class。
- [ ] 新格式 target sequential 与 verify 正确性，无隐藏 fallback。
- [ ] 8/32/129/170/200Ki prefill/decode，固定 trace self ratio 0.99–1.01。
- [ ] 单路固定回放 95% 上界≤1.01。
- [ ] 真实 xhigh TaskBench/F2/多轮工具，paired quality 非劣证据。
- [ ] 3×129K 当前表现维持，3×170K 容量翻转，3×200K 安全压力。
- [ ] all-started cold/warm/crossers 分开统计，失败和未开始不删。
- [ ] P90 TTFT、P99 pauses/max、每路份额、有效结束时间。
- [ ] actual resident pages、host transfer/restore、实际 growth、完整 peak 及 floor。
- [ ] 高压混合 workload wall/success/throughput 有真实收益，低压不恶化。
- [ ] 真实 M4/Responses 工具参数正确、完整响应、无新增失败。
- [ ] 同格式状态快照与 flag off 恢复验证，旧 binary/preset 回滚演练。
- [ ] 只读阶段无生产修改；预设/合并/上线均需授权。

---

## 11. 结论

这次 PR 最值得借鉴的是 **KVarN 变位宽冷历史 + 小 FP16 精度尾 + 压缩空间 attention + 可验证提交边界** 的联合契约。不是再写一个高性能 QSA 引擎，也不是把 3090 上 5.6 倍的局部 microkernel 峰值当作 4090 真正 decode 提升。当前三路 129K 首字问题已解决，M4 正在等真实验收；把研发成本用到真正容量受限的三路 170Ki/主200Ki+两个大子会话更有意义。

最小下一步是 KP0（只读取已有页和 aggregate）；有真实缺口才做 KP1，K6V6/PT1024 和 K7V7/PT0* 是两个值得保留的独立候选。重点把跨封组 **真实逐 token 提交** 的差分、K6 全流程位宽/环/快照实际显存预算、真实 xhigh Codex task quality 作为硬门。只要无法证明安全或用户端体验改善，就继续使用已验收的 FP8，不重开已有 NO_GO 内核。所有量化 arm 尚未上 RTX4090 实测。

### 附：建议开工时阅读顺序

1. [v541 + M4](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/README.md) 与 [v539 结果](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_20261229/README.md)。
2. [PR 原报告](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/docs/bench-results/2026-12-29-kvarn-precision-tail/REPORT.md)，固定 Qwen4 矩阵、kernel 性能、边界。
3. [Codec](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/include/strata/core/kv_kvarn.hpp)、[CUDA encoder](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/kv_kvarn.cu)、[QSA partial](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/kernels/cuda/qsa_ext_attn_device.cuh)、[snapshot](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/src/core/kv_ext_snapshot.cpp)、[targeted tests](https://github.com/Anbeeld/Tundra/blob/573b646e7433bc00a64ad637a49cc525332db389/engine/tests/cuda/kv_ext_qsa_test.cu)。
4. [本地事务定义](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session.rs#L29-L54)、[PoolLayout](https://github.com/lkyprogramer/inkling-4090-engine/blob/7d7864051c42b94eb0f94a229b94ccfe6c775212/crates/model/src/qwen4/session/state.rs#L238-L300)、[现有 M 阶段目标与回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/projects/qwen4/Qwen4_4090_解码与引擎后续方案_20261229.md)。
5. [历史 Maya Qwen4 #1938](https://github.com/mw00/project-maya/pull/1938)、[Nano #2149](https://github.com/mw00/project-maya/pull/2149)、[小环设计](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/docs/NEMOCHONK_KVARN_PT_PLAN.md#L118-L150)；用于补齐历史证据与独立工程实现，不从其他模型结果直接推断 Qwen4。

