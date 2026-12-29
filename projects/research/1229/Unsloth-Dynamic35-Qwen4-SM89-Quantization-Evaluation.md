# Unsloth Dynamic 3.5：Qwen4-35B-A3B / RTX 4090 量化升级评估与独立探索方案

评估日期：2026-12-29 北京时间。范围：Unsloth 官方 Dynamic 3.5 发布、HF 实际文件版本、公开基准、自己的 Astral fork 与 4090-report 台账。本文是只读调查及待执行方案，不代表已经在 4090 上测过新版。未下载整模、未启动 GPU 实验、未更改生产、权重或实验台账。

## 1. 决策摘要

**建议：值得做受限的专家权重 A/B，不直接换生产，也不为 UD-IQ3_S 重写引擎。** 源码和 GGUF 头实读表明，UD-IQ3_S 有 64/120 个路由专家张量使用目前 loader 未支持的类型，因此不作为首个完整候选。优先试实际基线逐位置、同类型、同字节的 27 个 UD-IQ3_S 专家张量（质量臂）；UD-IQ2_XS（比现专家少 2.734 GiB）作为次级容量臂，质量未证实。UD-Q2_K_XL 最接近当前专家预算，但 16 个 down 张量仍不兼容，先做离线参照。只在保持 Swift、dense、PLE、draft、200K 与现有 GPU 路径不变时评估增量。

理由：
- 3.5 的真正新增公开技术证据是面向真实 Agent 行为的校准数据（含未用于训练集的 agentic coding 场景、推理、多语言、指令与 JSON）。这比单纯优化量化 KL 更贴近日常 Pi/Codex 编程。其精度分配算法细节与完整新校准语料并未公开到足以重现。
- 当与同叫 IQ3_S 的 GSQ-RCO 对照时，厂商 DeepSWE 高 5.76pp，TB2.1（保留思考）高 3.53pp，32K KL 低 33.2%；但 TB4.1 低 0.55pp，报告的主权重预算增加约 1.8 GB。这不是严格等字节升级。
- 对自己的引擎，权重不是单一 GGUF：当前主干专家由 GSQ-RCO 加载，Swift 和其余张量来自独立来源。必须按专家 payload 而非 GGUF 文件大小计算增量。最有价值的是专家质量修复，而非采用整个 Unsloth 推理栈。
- 已有 F2 近似名查表归因指出 IQ3_S 专家是主要退化来源（见第 5 节）。新校准恰好可能对这个缺口有意义；但这只是可检验假设，不能由厂商编程榜单推定修复。
- 新版推出晚于目前独立 QuantMark 数据截面。先用同一参考分布、同 PLE、同模板、同上下文长度复测；用真实任务秒/成功衡量，而不把 5090 速度或 1M 上下文当作 4090 实测。

## 2. 版本身份与真实更新：不能把整个仓库称作 3.5

固定版本：
- [HF 3.1 前最后版本 3260a77](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad)（2026-12-09）。
- [3.5 权重发布完成 61e125a](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/61e125a455b30ec3f2c024c3dc241c12587fad19)（12-28 14:21:26 UTC）。
- [HEAD b068eec](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/b068eeccbecff93347583944ec4d42bca763b8ce)（12-28 15:43:36 UTC，README 更新）。HF 显示 Apache-2.0。
- 本次用 HF API revision + blobs=true 对比逐文件 LFS SHA256，不仅看文件名与卡片文字。[当前 API](https://huggingface.co/api/models/unsloth/Qwen4-35B-A3B-GGUF/revision/b068eeccbecff93347583944ec4d42bca763b8ce?blobs=true) / [旧 API](https://huggingface.co/api/models/unsloth/Qwen4-35B-A3B-GGUF/revision/3260a77d6f04ad2a5b227b1915b6a1d148140fad?blobs=true)。

21 个 UD 档实际有 11 档的第一分片 LFS SHA 变化，而第二分片均不变。下表是通过 API 的真实文件字节换算，不是发布页归一化的 benchmark GB；1 GiB=2^30 B。两个分片加总不含独立草稿和视觉投影。

| 型号 | 第一分片 GiB | 两片总 GiB | 第一片较旧 MiB | 文件变化 |
|---|---:|---:|---:|---|
| UD-IQ1_M | 10.677 | 21.406 | +608.500 | 是 |
| UD-IQ1_S | 9.661 | 20.391 | +593.000 | 是 |
| UD-IQ2_XS | 12.107 | 22.836 | +43.594 | 是 |
| UD-IQ2_XXS | 11.545 | 22.274 | +496.000 | 是 |
| **UD-IQ3_S** | **17.104** | **27.833** | **+72.656** | **是** |
| UD-IQ3_XXS | 16.114 | 26.843 | +82.875 | 是 |
| UD-Q2_K_XL | 15.052 | 25.781 | 0 | 是 |
| UD-Q3_K_XL | 18.031 | 28.760 | 0 | 是 |
| UD-Q4_K_XL | 23.373 | 34.102 | +359.961 | 是 |
| UD-Q6_K | 27.182 | 47.449 | 0 | 是 |
| UD-Q8_K_XL | 38.791 | 59.057 | +1068.984 | 是 |

未改权重的十档：IQ2_M、IQ2_S、IQ4_NL、IQ4_XS、Q4_K_M、Q4_K_S、Q5_K_S/M/XL、Q6_K_XL。若已用这些旧文件，重新下载等于浪费时间。特别是 Q5_K_S 出现在厂商 3.5 图表中，但文件未更新；图表命名不等于权重版本。

另外，旧版/新版的 MTP、DFlash2 独立文件、两片模型中的第二分片以及视觉投影文件未变。低位公共第二片为 11,520,258,240 bytes，SHA256 419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4。历史台账 12-08 已记录用 Unsloth 此 SHA 作为 IQ3_S 专家方案的 PLE 来源；不应再把相同 PLE 当作 3.5 更新收益。公开 imatrix_unsloth.gguf_file (389,173,984 bytes，SHA 前缀 47db5944ed37) 也没有更新，不能据此声称已下载新版校准数据。参考 [历史哈希台账](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/qm_f0_20261208/IQ3_S_assets.sha256)。

## 3. 技术演进：3.0、3.1、3.5 到底改在哪里

| 技术维度 | 3.0 / 3.1 | 3.5 的已公开增量 | 对引擎的意义 |
|---|---|---|---|
| 按张量选择量化精度 | 已有；不将所有矩阵按统一 bits 压缩 | 新文件的 tensor 类型分配与数值可能不同，需查头和内容 | 无须为了 Dynamic 名称新增量化数学；要确认支持的 GGML type 和真实内存 |
| 重要性矩阵（imatrix） | 已使用校准统计 | 针对 Agent coding/推理/十余语言/指令/JSON 的新混合校准集 | 优先借鉴真实任务分布，不只是通用文本 perplexity |
| 评估目标 | KL、编码、推理和 Agent 质量 | 加长 Agent context、保留历史 reasoning、关注输出长度与成功率 | 本地任务效率和工具正确率是主门控 |
| 模型结构 | Qwen4 原生 MoE + GDN/QSA + PLE + MTP | 未宣布训练出新架构；同基座量化 | 现有 Swift、KV、session parking 不用重做 |
| GPU backend | 由具体格式与推理实现决定 | 未证明一种新 SM89 内核 | 4090 不自动获得 5090 的吞吐 |

参考：[Dynamic 3.0](https://unsloth.ai/docs/basics/dynamic-3.0-ggufs)、[3.1 官方说明](https://unsloth.ai/docs/basics/dynamic-3.0-ggufs/dynamic-3.1-ggufs)、[3.5 原始说明](https://unsloth.ai/docs/basics/dynamic-3.0-ggufs/unsloth-dynamic-3.5-ggufs)。3.1 宣称的增益有其他模型和不同基准，不能与 3.5 对 Qwen4 的数字拼接成连续增益。3.5 厂商图中的旧 3.1 KL 曲线不等于成套同条件 Agent A/B；旧 Qwen4 报告的平均 KL 和新版 32K KL 不可直接相除。需要固定相同语料、教师权重、token、PLE、归一化协议，重跑旧/新版本。

## 4. 厂商基准：数值、反例与真实可解释范围

来源：[完整原表](https://unsloth.ai/docs/basics/dynamic-3.0-ggufs/unsloth-dynamic-3.5-ggufs#all-benchmarks)。下表只提取与决策相关的臂；GB 是厂商表的口径（非真实 HF 下载量／本机 GPU 峰值）。分数为百分比，KL 越低越好。

| 模型 | 厂商 GB | TB4.1 | TB2.1 on | DeepSWE | LCB v6 | Aider | KL 32K |
|---|---:|---:|---:|---:|---:|---:|---:|
| FP8 参考 | — | 22.58 | 84.71 | 65.49 | 72.57 | 69.71 | — |
| UD3.5 IQ2_XS | 12.5 | 17.74 | 79.61 | 58.85 | 72.76 | 65.14 | .0547 |
| UD3.5 Q2_K_XL | 15.7 | 16.40 | 81.73 | 64.60 | 71.32 | 65.43 | .0271 |
| UD3.5 IQ3_XXS | 16.8 | 16.39 | 82.75 | 62.83 | 71.45 | 66.86 | .0191 |
| UD3.5 IQ3_S | 17.9 | 15.85 | 83.92 | 65.49 | 72.32 | 65.14 | .0181 |
| UD3.5 Q3_K_XL | 18.9 | 16.67 | 82.53 | 64.60 | 72.00 | 67.14 | .0158 |
| UD3.5 Q4_K_XL | 24.5 | 19.11 | 82.91 | 64.52 | 72.52 | 66.81 | .0096 |
| GSQ-RCO IQ3_S | 16.1 | 16.40 | 80.39 | 59.73 | 71.56 | 61.14 | .0271 |
| GSQ-RCO Q3_K_XL | 18.3 | 14.52 | 83.14 | 65.49 | 71.89 | 62.86 | .0204 |

厂商 Recovery 96.08% 的实际算法可以由表复算：UD-IQ3_S 五项（TB4.1、TB2.1 on、DeepSWE、LCB、Aider）总分302.72 / FP8 315.06 = 96.08%，GSQ 为289.22/315.06 = 91.80%；并非任务成功率96.08%，按单项相对 FP8 再等权平均仅92.47% vs89.01%。

四种不同对照，不应混成一个结论：
1. 同名 IQ3_S：UD 付出 1.8 GB（+11.2%）换来 DeepSWE +5.76pp、TB2.1 +3.53pp、LCB +0.76pp、Aider +4.00pp，KL .0271→.0181（−33.2%），但 TB4.1 −0.55pp。
2. 近等体积：UD IQ3_S（17.9 GB）对 GSQ Q3_K_XL（18.3 GB），DeepSWE **相同**，TB2.1 +0.78pp，TB4.1 +1.33pp，KL −11.27%。说明新版有潜力而非全面碾压。
3. 近原预算：UD Q2_K_XL 15.7 GB 对 GSQ IQ3_S 16.1 GB；KL .0271 和 TB4.1 16.40 恰好相同，DeepSWE +4.87pp，LCB −0.24pp。KL 相同不代表 Agent 成功率相同。
4. 高精度：Q4_K_XL KL 低，但第一片已 23.373 GiB（即使第二片完全在 CPU 端，仍须留 KV 和工作区）；对当前目标不是默认首选。低 KL 也没有保证 DeepSWE 超过 IQ3_S。

### 4.1 思考 token：不要把 10–20% 宣传写成自身加速预测

同名 IQ3_S 在厂商数据中的每次调用输出长度：
- TB4.1：1,199→1,085（−9.5%）
- TB2.1 保留思考：1,533→1,512（−1.4%）
- DeepSWE：504→482（−4.4%）
- 三项每轮长度相对 FP8 的平均比率 1.06→1.00。TB2.1 不保留历史思考时，整题 token 反而相对 FP8 .98→1.19。它不能证明每种 Agent workload 都省 10–20%。
- 厂商指出在 TB2.1 关闭 interleaved thinking 时，历史残留空 think 标签会改变下一回合行为。应先检查自己的 Chat Completions 和 Responses/Pi 历史序列化结果，再判断量化是否影响思考。不要仅测单轮或缩短 reasoning_effort。

### 4.2 测试边界与公平性

TB4.1 用 62 题×3（500 步、最长 8h、1M context），TB2.1、DeepSWE 为 512K，后者 113×3，Aider 175 题，Agent 采用 xhigh、T=1、top_p=.95。大多数 TB4.1 成功尝试需要很长序列，作者称半数成功尝试超过 289K；本机约 200K admission 不可能直接继承该结果。厂家为所有任务统一 BF16 PLE，KL 用 IQ4_NL PLE，不能等同自己的混合 IQ 权重、GPU kernel、PLE 与采样路径。厂商修改评分基础设施并重判部分任务，取消大部分任务的时间限制、排除无法运行的题；不同 harness 历史保留、工具超时、状态和缓存命中都可能改变得分。可用于选候选，不能用作独立 SOTA 或生产秒/成功证明。厂商 5090 单流 450 tok/s 属不同显卡和推理实现，不是 SM89 所能继承的数字。

## 5. 与你的实际系统对账

固定源：[engine main 37de801](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10)；[ledger v3.0.527 a5bf823](https://github.com/lkyprogramer/CodexGame/tree/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger)，远端分支已经重新核对。最后已确认部署版本 52f00d6；[12-28 交接](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_takeover_20261228/README.md) 记录用户同意停止生产至测试全部完成；不把最新 main 当已部署，也未探测生产实时状态。4090 24 GiB SM89、约 62.5 GiB 主机内存、PCIe3 x16 pinned H2D 约8.1 GB/s（历史实测）。模型保持 Qwen4-35B-A3B、Swift overlay、FP8 KV、PLE、当前 DFlash2/训练后的 draft。主会话约 200K，并发与 session parking 是现实约束；不强制机械保留固定 4 GiB，但不为了装模型牺牲已验收的上下文或安全水位。

### 5.1 已有直接证据，比外部榜单更重要

[12-25 F2 归因](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_qattr_20261225/README.md)：192 道近似名查表新题，无思考时 NVFP4 专家178/192，仅换 IQ3_S 为164/192（−7.29pp，预设单侧 p=.0047）；完整部署165/192。单独 Swift overlay 180/192，没有发现损失；关闭 Swift 的完整方案163/192且 token 变多。开启思考部署183/192 vs R0 186/192，不是统计上证明等价，也不像无思考那样有明显下降。回到 NVFP4 要额外约4.7 GiB，不能直接装回当前配置。此处是最明确的质量优化锚点。注意：只测专家的 E 臂与完整生产 A 不等同；比较必须在实际部署设置下另外验证。

[Taskbench 12-25](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_taskbench_20261225/README.md)：55 题×5 通过249/275，高思考（high，非 xhigh），每成功任务墙钟86.7s、模型28.7s；固定回放 A/A .998。即使证实模型时间缩短10%，全任务理想墙钟也仅省2.87秒（3.3%），且未计入成功率变动。低 tokens 但任务失败不是有效优化。新任务 v2 候选已有[外部审题与修订](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_taskbench_extreview_20261227/README.md)，尚未完成冻结与难度测量；不得把开发集当最终独立结果。

[并发与质量 v523](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_p23_20261226/README.md)：固定回放几乎没有速度下降，但真实任务157/165→147/165。后续复核并未证明稳定同向下降，也未证明非劣；提醒必须用完整任务、采样和多 session 验收。不要借量化升级重新打开 C32 整题已结案的探索方向。

### 5.2 实际加载器约束：GGUF 标签不是张量格式

源码：[session/weights.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/weights.rs#L355-L389) 以及 [专家读入](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/weights.rs#L846-L859)、[专家替换开关](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/weights.rs#L955-L966)。H-S 混合读取只替换 40 个 trunk 层的 120 个 routed gate/up/down；实际 gate/up 类型必须同层一致（融合堆叠），down 可另选。主干 MTP、router、shared、dense、Swift 不从此 GGUF 读。专家张量形状 2048×512×256，物理块尺寸包括 scales。[矩阵类型分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/ops/matrix.rs#L43-L67) 只支持 IQ1_M、IQ2_XXS、IQ2_XS、IQ2_S、IQ3_XXS、IQ3_S 的此类路径；不能因为 llama.cpp 支持 IQ4_XS/Q4_K 而认定本引擎支持。

源码审计员读取 HTTP Range 返回 206 的 GGUF 首片头部（前 12 MiB），实际完整 header 截止 11,006,548 bytes，911 个张量，主干 40×3 专家计入；无完整权重下载。对实际 dtype 逐块计算，结果如下。

| 专家来源 | routed payload GiB | 与基线差 GiB | 当前六型符合 | 判断 |
|---|---:|---:|---|---|
| 当前 GSQ-RCO IQ3_S | 12.21875 | 0 | 120/120 | A 基线 |
| UD3.5 IQ2_XS | 9.484375 | −2.734375 | 120/120 | 容量臂，静态兼容 |
| UD3.1 IQ2_S | 10.671875 | −1.546875 | 120/120 | 未更新，仅旧对照 |
| UD3.1 IQ2_M | 11.609375 | −0.609375 | 120/120 | 未更新，仅旧对照 |
| UD3.5 Q2_K_XL | 12.359375 | +0.140625 | 104/120 | 16 个 IQ4_XS down 不支持 |
| UD3.5 IQ3_XXS | 13.375 | +1.15625 | 96/120 | down 有 IQ4_XS、Q4_K |
| UD3.5 IQ3_S | 14.453125 | +2.234375 | 56/120 | gate/up 各16 IQ4_XS、down 16 IQ4_XS+16 Q4_K |
| UD3.5 Q3_K_XL | 15.03125 | +2.8125 | 不兼容 | down 全40 Q4_K |
| 旧 UD-Q4_K_M | 18.765625 | +6.546875 | 不兼容 | 不应换 |

基线的 120 张量分布：91 IQ3_S、16 IQ3_XXS、5 IQ2_S、4 IQ2_XXS、2 IQ1_M、2 IQ2_XS，合计 13,119,782,912 bytes。UD-IQ2_XS gate/up 各24 IQ2_XS+16 IQ2_S；down 24 IQ2_S+16 IQ3_XXS。UD-IQ3_S gate/up 各8 IQ3_XXS+16 IQ3_S+16 IQ4_XS，down 8 IQ3_S+16 IQ4_XS+16 Q4_K。**同叫 IQ3_S 却不是相同量化类型分布**，3.5 的 GGUF 总量差也不是本机需要增加的专家字节。数据来源：[现版模型文件树](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/b068eeccbecff93347583944ec4d42bca763b8ce)，旧 GSQ 资产 SHA 见 2 节。此表只代表静态格式，不保证专家排列、scale、旋转、逻辑张量语义正确；必须过 CPU 解包和 GPU selftest。

### 5.3 新旧同名 IQ3_S 的头部与码字：真正改了什么

独立复核旧/新 UD-IQ3_S +1 片（各首 16 MiB 返回 HTTP206），911 个张量中 220 个由 Q6_K→Q8_0：120 个 shared expert gate/up/down（40层×3）、20 个 QSA K/V、80 个 HC attn_up/ffn_up；其余 691 个类型不变。新旧尺寸增加 76,185,600B（72.65625MiB）恰好为这部分变化。这个升级集中在 H-S 现有路由专家读取以外，并不会随专家 donor 自动带入。

同时对同 dtype 的 L0/L11/L23/L39 routed gate/up/down 每个 tensor 首4096B 做定位抽样，12/12 旧新 SHA 不同，output.weight（仍 Q6_K）亦抽样不同；token_embd.weight 和 L23 ffn_gate_inp F32 首4096B相同。例 L11 gate 两版绝对偏移 2,234,713,184，哈希前16 hex 4509d340ec269d0c→9bf89c22424c0434。L0 down 偏移10,258,416,736，def37121b5f45420→08a6b98459cd36dd。它证明有实际同格式重编码，不只是文件头升级；不证明全部码字改变，也无法断定校准独立贡献。两者 imatrix metadata 均为632 entries/93 chunks，公开 imatrix 文件没改。独立新校准集没有可复现完整证明。

由此得到最干净的研究臂：固定同一物理层、投影、专家顺序和格式，对 3.1→3.5 的兼容权重只变化码字，其他部分保持一致，再用 F2 归因。这个臂与 v526 仅重拟合尺度不同，不能混淆。

更进一步，第三方 GSQ-RCO 原始 44ffdcf 与 UD3.5 逐位置 type 交集已核对：**与实际现网类型完全相同的 UD-IQ3_S 只有 27/120 个张量**，而不是按假设全 IQ3_S 算出的 40 个。gate/up 配对层号为 L10、14、15、32、33、34、35、36、38、39（20 张）；down 为 L0、1、3、4、5、6、7（7 张）。没有任一整层三个张量全部同现网类型，L0–7 虽然三个类型均在 loader 支持集合里，却不全等型。UD-IQ3_XXS 等型交集62/120（24对 gate/up+14 down），但本身旧到新有80张类型改变，机制归因较难，只列后备。3.5 新增档中仅 IQ2_XS 同时满足120/120类型支持及全部 gate/up 配对；IQ1_M/IQ2_XXS 分别40/32层 gate/up 类型不一致。

对这27中的5个 tensor 跨旧新首4096B 独立 HTTP Range 复核，L0 down 989 字节改变，L14 gate 1255，L14 up 1127，L35 gate 1167，L39 up 1221；例如 L14 gate SHA256 前16 205995dcd1aec41f→6befe8629ad08b5a。样本证明至少部分等类型等字节 payload 确实更新，不代表所有27个或质量已获益。

### 5.4 预算：真实峰值必须实测，不根据 4GB 余量口算上线

专家总量是静态数据增量，GPUMem_new = GPUMem_baseline + Δrouted + Δpacked/cache/workspace + Δdraft（如果保持其他组件不变，后两项仍可能因 kernel/布局改变）。200Ki tokens 的既有 FP8 原生 K/V+scale+pool index 静态约 2281 MiB，另有递归状态、草稿、临时工作区、停放/缓存池。不能简单把完整文件相加或把第二分片算 GPU；已有 64GB RAM，仍须记录 PLE RSS、page fault、SSD I/O、pinned bytes，不能把 BF16 PLE 随意作为对照。

[引擎既有四槽 5120MiB 池记录](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/docs/benchmarks/qwen4_35b_a3b_rtx4090.zh-CN.md#L78-L88) 的历史池压测最低余 1543MiB，小于全部 UD-IQ3_S 增量 2288MiB，静态缺口745MiB。早期4610MiB余量随后被会话池使用，不可二次计入。例如历史三会话峰值曾 23,874/24,564 MiB，则若其余完全不变，IQ3_S 全量 +2288 MiB 将达 26,162 MiB，明显越界；IQ2_XS −2800 MiB 的理想峰值约21,074 MiB，不能保证实际更低。Q2_K_XL 全量 +144 MiB 只是静态账，未支持格式仍是阻塞。单会话也不能以旧 4GiB 余量假设新版本完全能装。以当前基线真实 profile 同时重跑 8K/32K/128K/200K、主+双短 session，校验 admission、安全余量、暂停恢复和工作区；不能缩上下文、移除草稿、降低质量目标换取通过。

## 6. 独立榜单与既往量化研究

[QuantMark 49bf68d](https://github.com/kindlingai/quantmark/blob/49bf68d19b2446725bb8f8e7ba9b16562fafce01/site/api/v1/models/qwen4.json)，生成时间 12-28 14:06:44Z，168 条（150 verified/18 community）。前述 UD3.5 第一批文件发布时间14:15:16Z，晚于这次快照；8 条 Unsloth 都是旧 HF 3260a77，没有新版 UD3.5 或 UD-IQ3_S 的独立行。

| 独立榜单旧条目 | KL | GPU GiB | 主机 PLE GiB |
|---|---:|---:|---:|
| 旧 UD-Q4_K_XL | .037645 | 22.972 | 10.768 |
| 旧 UD-Q3_K_XL | .054494 | 17.982 | 10.768 |
| Xylolabs IQ3_S | .090726 | 15.423 | 20.305 |
| Morrowmake FITQ2 3.75 | .050250 | 15.857 | 38.148 |
| EXLR8 v3 24G | .048418 | 15.960 | 38.148 |

不同 PLE、软件与格式、榜单所度量的常驻组件，使它们并非可直接比较的本机 peak。用相同 fast_core 公共70行/72,743 tokens 的三份 receipt 核查，旧 UD-Q4_K_XL macro KL .03702 / top1 92.73%（L4）；FITQ2-3.75 .05005 /91.83%（DGX GB10）；Xylolabs IQ3_S .08874 /88.52%（RTX PRO6000 G4）。这是 dequant_ref_only 的参考模型评分，非本机服务速度。[UD receipt](https://github.com/kindlingai/quantmark/blob/49bf68d19b2446725bb8f8e7ba9b16562fafce01/public_receipts/qwen4-unsloth-ud-q4-k-xl/scores/summary.json)、[FITQ2 receipt](https://github.com/kindlingai/quantmark/blob/49bf68d19b2446725bb8f8e7ba9b16562fafce01/public_receipts/qwen4-fitq2-morrowmake-3.75bpw/scores/summary.json)、[IQ3_S receipt](https://github.com/kindlingai/quantmark/blob/49bf68d19b2446725bb8f8e7ba9b16562fafce01/public_receipts/qwen4-xylolabs-gsq-rco-iq3-s/scores/summary.json)。

因此分清三条线：
- Unsloth 更值得研究的是校准行为与按模块分配标准 GGML 类型，不是设计一种新 Trellis。
- Morrowmake FITQ2 与 FIT17 Flexible Trellis 并非同一技术；既往 FTQ/FITQ2 报告关注码本/状态解码与等字节精度分配。未证明 UD3.5 在同预算下优于已研究的格式全部，亦无理由为了比较新增 Trellis GPU kernel。
- QuantMark 的等字节专家精度分配方案已存在。复用其证据收集和参考 KL 协议，避免再立一套通用榜单工程。对本地 F2，优先检验新码字与计算输入的精确性，再决定是否扩大精度类型。此前 [F0 量化迁移复核](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/research/20261208/quant-migration-review.md#L124-L143) 比较 GSQ 整模与旧 UD-Q4_K_M，同 llama.cpp、同 IQ4_NL PLE 的299项 E1 NLL ratio 1.00764 [1.00569,1.00994]；这既不是现网 H-S 也非3.5或Agent得分，该档权重此次未更新。当前 [v526 专家 scale-only](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_plan1228_a_20261228/README.md) 已发现主体类型留出 MSE 只改善0.1–0.3%，明确关闭；不重开旧路径。

## 7. 候选筛选与可直接派发的探索方案

将这份报告作为独立探索备忘，不改变现有任务台账执行顺序。在当前质量/系统验收完成前只做 CPU 准备。下面 U35-00~06 为建议实验 ID，不冒充已登记或执行的任务；如加入台账，由负责工程 Agent 核对现有任务、依赖和编号。

| 优先级 | ID | 内容 | 开始条件 | 决策 |
|---|---|---|---|---|
| P0 | U35-00 | 固定版本，导出精确 dtype/shape/offset/hash 清单，CPU 数值/语义对照 | 仅元数据和小范围读取 | 先做 |
| P0 | U35-01 | 等字节的27张量 A/B/C | U35-00 通过 | 唯一首轮质量候选 |
| P0 | U35-02 | F2v2 开发/留出，区分 off 与 xhigh | 01 通过 | 质量修复归因 |
| P1 | U35-03 | IQ2_XS 全 routed 容量臂 | 有额外窗口，或01有实际结果 | 只判断容量/质量边界 |
| P1 | U35-04 | 真实任务+草稿接受率+200K/并发 | 02/03 至少一臂过开发筛选 | 部署前必做 |
| P2 | U35-05 | 扩展等字节捐赠至 IQ3_XXS 或近预算 Q2_K_XL 部分张量 | 01 明确有效且仍有质量缺口 | 有证据再做 |
| P2 | U35-06 | Agent 校准分布和非均匀分配 | 候选实证优于现网、可合法获得基座和语料 | 技术储备 |

### U35-00 CPU 接收与身份门控（不占 GPU）

产物：manifest.json、tensor-diff.csv、selected-tensors.json、bytes.json；每个候选记录 repo、revision、LFS SHA、实际读取张量 SHA256、绝对 offset、shape、type、行/block、专家 ordinal 对应、expected_bytes。记录脚本版本与来源。只 Range 读取完整 header 和需要的张量，检查 Content-Range；如果返回200 又超出预算，立即关闭响应，不能无意识读整片。先验证首块和末块，最终下载需要的完整 payload 时才计算完整 SHA256。

- [ ] 文件 revision 旧 3260a77、新 61e125a / b068eec、现网 GSQ 44ffdcf 与实际 weight identity 一致；不要用远端 main 漂移替代。
- [ ] 逐位置比对真实当前 manifest，而不是以 IQ3_S 名字假设三投影都110B/256。对27张量同 shape、同 dtype、同 payload bytes；清单之外的张量不应被暗自加入。gate/up 必须成对，down 单独时保留对应 expert 顺序。
- [ ] 源权重确定是同基座/同专家 index；如果 RCO 实际重排或做基变换，必须证实 router→expert 映射、矩阵转置、输入/输出通道与缩放约定相同。仅形状相同不能通关。比较高精度同源参考的逐专家 dequant 样本、随机输入的 gate/up/down 计算和全层路由输出，必要时参考 llama.cpp CPU 解包结果。
- [ ] 只保留 donor 的专家 payload，其他 tensor、metadata 和 MTP 不受替换影响。生成新独立 artifact/manifest，不覆盖现有权重。只允许受审计的兼容 API；不要把未支持的 dtype 强制标记为 IQ3_S，不实施偷偷反量化再量化。
- [ ] 完整 SHA 对比证明 B、C 选中 block 确有差异；差异为0的单元标记，无证据则取消。每个选中 tensor 的 bits/layout、checksum 可审计；异常偏差转 BLOCKED。
- [ ] 语料、哈希、所有实验产物落在台账规定 LAB；不公开私有任务、服务原始请求或 token trace，不下载新 >30GiB 未批准大文件。
- [ ] 适用现有 AGENTS.md：驱动、服务、时钟、生产目录和 config 不动；未授权不得启动实际 GPU window。

### U35-01 最优先：27张量零额外驻留专家字节的三臂

A：现网 H-S 完整基线。B：同一27处替换为旧 UD-IQ3_S（3.1）。C：同一27处替换为新 UD-IQ3_S（3.5）。A vs B 表示旧 provider donor 效应；B vs C 归因同格式重编码（非完整模型升级）；A vs C 才是针对现网的选择依据。

保留当前 Swift、GDN/QSA、PLE、shared/dense、HC、router、MTP、外部草稿、量化 KV、scheduler、模板、API、上下文上限、权重映射；使用同一二进制和开关。已有 GGUF 专家覆盖读取入口，而非新 CUDA 实现。为定位可先在 L0 down、L14/L35/L39 的完整 gate/up 配对小样本做 CPU 核验；确认无结构差异，再一次性冻结全部27处。不要根据 holdout 结果挑层。后续如有正收益，仅开发集分解 20 个 gate/up 和 7 个 down 的两臂；无收益就停。

- [ ] 同字节总量 A=B=C，与生产专家总13,119,782,912B一致；记录实际 loader 分配字节和 GPU 运行时峰值。
- [ ] 现有 selftest、GEMV/GEMM/verify path、CPU oracle 正常；已有同版本自检契约不变。量化改变本身不要求不同臂 token 逐位一致，要求各臂独立的 plain/spec 符合自己的正确性协议。
- [ ] 第一阶段关草稿（各臂一致）做因果归因，确定 target 本身真实质量／logit；第二阶段开原草稿（target 与 draft 分别固定）测真实使用。不要因接受率下降便自动重训或调整采样。
- [ ] 8K/32K 离线参考 KL、top1、正确答案 logp/rank；使用同一 teacher、同一 vocab、同 PLE、相同采样位置。只可读取已有授权参考 pack，不能把厂商 KLD 直接设为目标绝对值。
- [ ] 记录逐层/投影命中、F2 tuple 混淆和模型日志聚合；检查 B/C 相对 A 的错误分布而非平均漂亮数字。
- [ ] 如果只有换 provider 的 A/B 差而 B/C 不改善，注明不是 UD3.5 的增益；没有明显加值则停止扩展。

### U35-02 复用现有 F2v2 生成器与模板核验

已存在 [nearnames.py 与交接回执](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_takeover_20261228/README.md)，开发集摘要 38905ac34de7d673，留出 222c0537291aa10e；交接只做 CPU 自检，无新模型成绩。直接复用，不再造同类题。F2 off 是敏感性诊断，xhigh 是真实默认使用；高/低不得混算。

- [ ] 先 CPU 检查每条 oracle、近似实体、深度、正确答案和重复问题。开发/留出严格隔离，复用版本哈希。修题必须在观察结果之前按现有规则。
- [ ] 本机历史192道归因结果仅作参考；新 dataset 每臂同提示、seed、顺序交叉，记录 off 与 xhigh 的 paired success、truncation、wrong entity、格式、工具错误，进行配对精确检验/按题 cluster bootstrap。不能无显著差异便声称非劣。
- [ ] 建议进入确认集的门槛（新增预注册阈值，不替代台账）：开发 F2 off 至少 +4pp 或错误量减少≥25%，且 xhigh 没有明显退化。留出用预定单侧 p<.01（沿用 F2 归因阈），有方向一致并显著改善才称修复；若不显著，标为不确定，不循环换种子。
- [ ] 保持 reasoning_effort=xhigh 默认，history 保留与否独立变量。实际服务 [qwen4chat.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4chat.rs#L94-L112) preserve_thinking 默认 true，读取顶层或 template kwargs；[L921-L954](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4chat.rs#L921-L954) 关闭时旧 reasoning 裁剪有特定边界；[responses.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/responses.rs#L450-L468) 仅在收到 reasoning 项时构建 reasoning_content。客户没传历史、server preserve=false、effort=off 是不同情形。用合成三轮工具轨迹哈希检查 Chat/Responses，不能读取实际生产私有对话。
- [ ] 固定 prompt 编码/模板、工具定义、思考预算、温度、top_p 和有效最大上下文；完整 UD 模型外部对照若使用 llama.cpp，必须另报引擎、相同 budget 与 template，不拿它替代 H-S 归因。

### U35-03 低成本容量臂：UD-IQ2_XS

这不是质量升级的首推。厂商 DeepSWE58.85%（比同名基线 GSQ IQ3_S 低0.88pp）、TB2.1 on79.61（低0.78pp）、KL .0547（接近基线 .0271 的2倍）；但 TB4.1 和 LCB 较高。若需要更大的 KV、真正的并发或未来更高精度其他模块，可将省出的2800MiB纳入预算。当前历史2331请求无重叠，容量不应凌驾质量。先独立小样本，若 off/xhigh、长任务、draft 接受率明显恶化立即结案。不能把预期 2.73GiB 节省当成真实显存测量，也不能立即把省下的全部容量转成新的复杂架构。

- [ ] 原生格式通过 U35-00 全120张量，旧/新 IQ2_XS 逐位置相同 dtype；范围抽样确认实际重编码。
- [ ] A 对同样 H-S 的新 IQ2_XS，baseline 其余完全不变；GPU 内存、模型质量和 per-round verify 同时测。
- [ ] 只有原始质量门通过、实际额外 admission 或有明确提升质量的补偿路径时，才使用节省字节。任何补偿是第二因素，须独立 A/B。
- [ ] 如果当前真实负载不需要容量、秒/成功无收益且质量无改善，结束，不追求更低 bpw。

### U35-04 真实服务全链路验收（只测过筛的一个候选）

严格按 [Taskbench 执行合同](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/taskbench/README.md) 行为改动类：真实 3 遍，同样条件基线，若不明再5遍；每遍约1.3h（历史经验，不是承诺）。保留 high 基线用于可比性，另独立默认 xhigh 真实任务与长对话确认，不混合两者。固定回放仅辅助分离纯计算时间，不作为行为变化的最终质量合同。等待当前台账原有测试和 GPU 空闲窗口，不擅自安排停服。

判定指标和建议新增门槛（预注册，可按台账更严格标准执行，不能看结果后降低）：
- [ ] 正常 8K/32K/128K/204800 长度，实际 context admission 不少于 A；记录 cold TTFT、warm TTFT、plain decode、spec target verify、平均 accept/round、candidate coverage、P50/P95/P99，分离工具时间。
- [ ] 主长会话+2短子会话交错，最长 pause、总完成时间、主恢复 TTFT、各会话失败与一致性；真并发模式独立于串行；原有停放/缓存身份、取消、隔离全部保持。内存安全水位采用当期真实合同，不缩水上下文以过门。
- [ ] 同一 target 下 plain/spec 质量契约满足；贪心对齐与随机分布验证分别做，不能要求两个不同量化输出 bit-identical。现有草稿在 C 上接受率、模型时间不得发生未解释的大幅退化。
- [ ] 真实任务通过率配对或按题聚类的95%置信区间；建议非劣下界≥−3pp，F2诊断显著改善或任务成功率显著增益其一。3/5轮样本不足时保持 HOLD，不宣布非劣。多种子重复不是独立题目。
- [ ] 任务级秒/成功 = 所有尝试（含失败/超时）的总墙钟 / 成功数，同时汇报各层通过率、P95成功任务耗时、deadline miss、无效工具调用、重复回合、最终输出长度。质量通过后若以速度为目的，建议相对基线≤0.95（95%上限<1）；若 F2质量显著恢复、速度不退化（95%上限≤1.03），可作为质量升级另审。不要仅报 tokens/s。
- [ ] 服务配置仍验证 Chat、Responses、Pi/Codex 客户端、thinking map、max_tokens截断、自动压缩、长 context 回迁，并确认模型与 draft 文件身份可回滚。
- [ ] 任何 CUDA 错误、driver fingerprint 改变、OOM、质量门失败或不能解释的 silent mismatch，立即终止，保留原始结果、恢复现网既有身份，不调整驱动、时钟与权限。

### U35-05/06 条件技术储备：等字节重分配 + 面向 Agent 校准

如果27处真的改善 F2，且基准质量还不够，第二轮研究不必导入 IQ4_XS 或 K quant kernel。先按当前可支持类型和真实 route-conditioned 敏感度，选更大的 UD-IQ3_XXS 同型子集（62/120），或 Q2_K_XL 中符合六型的104/120部分；保持 gate/up 对、down独立、等总字节预算，配 equal-byte random control。Q2_K_XL 的16个 IQ4_XS down 保留原值会形成自定义混合，而不是厂商完整量化；必须独立命名和重新测量实际 bytes。只有质量上限有清晰证据，且 CPU/offline 实际候选足以支付开发成本，才考虑新增 K quant 路径；不因 README 推荐值重开 kernel 优化。

校准策略从现有公开/授权的 Agent 训练语料中提取可复现分布：真实工具 JSON、patch、Java/TS、长依赖查找、近似实体、错后纠正、多语输入；按 session/date 隔离开发和留出，拒绝把 Taskbench/F2 holdout 内容回流校准。与等量通用代码/文本的 imatrix 比较，同 teacher、等 token、等字节、相同精度映射与随机种子；先少量专家，确认跨路由和层的平均/尾部误差，必要时特别保护 down 与 router-critical 路径。若要获取未公开校准集，不能声称复制作者方法，须自行构造并记录。保留当前 Swift 和 PLE，绝不因为模型量化更新而重新打开 v527 C32 的 R2 部署。

## 8. 阶段交付、停止与回滚

CPU 阶段预期只涉及清单与独立 artifact；文件体积和单一具有效益的小实验优先。全量权重不可变，给任何新候选单独文件路径/hash/tag；预设的实际开关从当前代码和台账读取，不编造已存在的 Feature Flag。现有生产 entrypoint 不改，候选仅使用独立端口和实验目录。每一臂有构建登记、模型权重哈希、采样参数、版本和 GPU 驱动检查。输出目录的状态只选 NOT_RUN/RUNNING/PASS/FAIL/BLOCKED/NO_BENEFIT/DEFERRED。

当前研究态：U35-00 的公开源码、远端文件身份、有限 header/payload 样取部分已完；本机实际权重、完整 tensor 校验和 GPU 评测均待执行，U35-01~06 为 NOT_RUN/DEFERRED。若 U35-01 的 B/C 不能证明新量化价值，最多在预注册条件下开展一次更广同字节候选，不反复扫大量量化档。U35-03 独立容量方向在真正出现 KV/并发压力和质量门通过后才升级。

**最终建议顺序：先保留 GSQ-RCO+Swift+现有草稿；做等字节 27 tensor 小实验，而不是把 UD3.5 整个装上；若它补到 F2 并通过真实 Agent 门，再决定扩大。** 这种做法具有很好的收益／成本比：不开发新 CUDA 类型，不增加静态专家显存，也不破坏已有的引擎优化；有可能从新一代量化获取实际质量价值，还能清晰回答这份新发布对自己项目有没有用。
