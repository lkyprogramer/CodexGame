# DUNNO Engine / TensorFold 对标 RTX 4090：两份源码审计整合修订版（v2）

日期：2026-12-28（Asia/Shanghai）｜状态：只读研究与待执行实验设计｜目标：Qwen4-35B-A3B GSQ-RCO K-quants / Astral fork / RTX 4090 24GB + 64GB RAM / 204,800 token 主会话。另设 Inkling 原生循环模型研究支线。**不修改生产、不启动或停止服务、不安装驱动、不提交代码。**

**修订说明：**以用户上传的 348 行全补丁审计文档作底稿，与管家已交付的 469 行独立报告合并，沿用两位 Astra 6.2 Max 子代理进行第二轮独立审阅对关键主张进行交叉核验。保留底稿全部补丁索引与 QSA、三路投机、splice、KV、循环等专项；将 BF16X 真实权重抽样、Graph 事务缺陷与 GPU 物理页模型嵌入对应章节，统一实验编号、状态、排序、停止门。附录保留原始来源链，不重复堆叠两套计划。未上 GPU；未改生产。

## 0. 执行摘要：先砍掉重复项

DUNNO 的价值是 TensorFold/Mia 特化与服务治理的组合。综合两份审计，真正值得优先研究的新增路径是 **BF16X 可逆权重表示（D2X）、Graph 捕获失败事务化（D0c）、不可变 QSA KV 物理页共享（D1c）**。D2 的 QSA 小核仍有量化边界需要 CPU/现有 profile 核对，但 v526 已明确未找到可净省0.10ms的单核，不得称已获准重开；只有发现此前未覆盖的真实依赖闭包才转 GPU。D3–D7 为条件性储备，保留底稿技术证据，避免重复已关闭工作。

| 排序 | 探索包 | 裁决 | 真正新增的假设/证据门 |
|---|---|---|---|
| P0 | D0 身份、门控、真实任务基线 | 先做 | 以 37de801 与最新 v3.0.527 回执为基础，不用旧生产数据代替当前候选 |
| P0 | D0c Graph 捕获失败事务原子性 | CPU 故障注入优先 | 已核实 plain recording 提前退出风险；lazy 不同；不是已复现生产故障 |
| P0 | D2X BF16X 无损权重表示 | CPU 全扫描优先 | 官方主干五矩阵 1280 tile/33 escape、实际格式净省21.64%，全量648MiB条件省140MiB；不动现有 HC 算术 |
| P0 | D1a Host prefix/同轮锚点与 GPU 物理共页 census | CPU shadow，分开归因 | 本地已有 Q4-26、KV-1/2/3；仅检验真实共驻留、对准入的影响与双锚点压力 |
| P1 | D2 QSA attention/index 小核联合提交 | HOLD：已复核小核上界，暂不跑 GPU | v526 0.63ms/verify 是 kernel self-time 加权，须找到非重复闭包和实际净≥0.10ms才启动 |
| P1 | D1c GPU 只读完整页共享 | 条件 | 双子4K仅80MiB；20K共页理论400MiB才可能跨旧376MiB缺口；实际 scope 与准入变化先证明 |
| P1 | D3 suffix 影子 replay + native MTP 候选 | 有条件，先 CPU | 已有 Lookup 与 LP-5 负结果；只在新的全 prompt 真实轨迹由 oracle 证实收益后才实现仲裁 |
| P1 | D4 splice 近似语义实验 | 先 CPU；生产禁止 | Metal Inkling 的 zero-RoPE 不能直接迁移 Qwen4 的 QSA/GDN/PLE/位置；先证明误差边界 |
| P1 | D5 mixed KV 敏感度/冷页格式 | 差量研究 | 已有 FP8 KV、冷热/分层方案及低位负结果；先逐状态分类，不能把 BF16 ring 直接套 QSA |
| P2 | D6 draft FP8/低位与 shortlist | 暂不重做 32K | 已有 q6、64K、TC、并行与重训；新收益来自不同 selector 路径或条件扩展而非整体降表 |
| P2 | D7 动态预算与循环状态 | 两轨分离 | DUNNO 是输出预算梯阶，不是模型循环深度动态切换；C32 整题已关闭 |
| 不做 | SM120 PDL/native NVFP4/宽 9–16 行/旧 MoE V2/单纯降 top-k | NO_GO / DEFERRED | 架构不匹配或既有停止证据，不进入默认配置 |

首轮只推荐 **D0a + D0c + D2Xa（BF16X全扫描）+ D1a（物理共页/锚点 shadow）**，D2a 已核对现成回执，最易合并两核仅0.045ms总self-time，HOLD。若没有新增真实 full-prompt trace，不重启 D3；D4 仅 CPU 反例或技术储备，D5 不与已交付 KV 精度/BC5 方案重复。D2X、D1c 的 GPU 试验独立授权并分别过门。不要把 5090 397 tok/s 或 Metal 89× 当成 4090 预测。

## 1. 审计版本、方法及证据边界

| ID | 仓库与版本 | 用途 |
|---|---|---|
| D | [lotar/dunno-engine 00379209b5710963666e3f4680123bc44a95e4b5](https://github.com/lotar/dunno-engine/tree/00379209b5710963666e3f4680123bc44a95e4b5) | 12-28 11:23 UTC 最新查询到的 main；版本 1.1.0，最近提交是 Colab 恢复验证/回滚，不是新 GPU kernel |
| E | [inkling-4090-engine 37de801c00985a90e1bd973797a61365aad85c10](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) | main，PR #32–#55 合并后；注意它不等于已经部署的二进制 |
| L | [CodexGame 4090-report a5bf823a335aa79f7391ac3831e08f0b2b67fedd](https://github.com/lkyprogramer/CodexGame/tree/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger) | 12-28 10:58 UTC，v3.0.527 C32 整题关闭 |
| T | [TensorFold 48f873a12](https://github.com/ashhart/TensorFold/tree/48f873a12) | DUNNO 1.1.0 的公开 comparator；非 DUNNO 编译底座 |
| TB | [jschmied/TensorFold dc2ca8a1](https://github.com/jschmied/TensorFold/tree/dc2ca8a1) + [Mia 43aa991](https://github.com/MiaAI-Lab/Inkling-2-Mini-RTX-PRO-6000-TensorFold/tree/43aa991) | D CUDA 底座和 0001–0050；D 0054–0087 按顺序覆盖 |
| TM | [TensorFold 40c4595f9](https://github.com/ashhart/TensorFold/tree/40c4595f9) | Metal 0001–0006 的当前基线 |
| B | [Basalt 2fefceb0dcd50710da6e6532f25b6755dd2859f3](https://github.com/jesdga95/basalt/tree/2fefceb0dcd50710da6e6532f25b6755dd2859f3) | D 的 BF16/Q8 对照；MIT 词表来源及独立 suffix 实现 |

审计通过 GitHub 只读连接器读取 D 全部 33 个 CUDA 补丁（0054–0087 中 0064 故意省略）及 6 个 Metal 补丁；其中 0087 通过分段读取至 36,719 行；其余按文本读取，扫描变更文件及关键符号，并重点核对本文涉及的状态路径、调度与采样。读取 D README、BENCHMARKS、PATCH_ORDER、LICENSE-MITNC、代理源码；对 E 选定 17 个文件及目录树；对 L 的 README、AGENTS、STRATEGY、CHANGELOG、07_tasks 与六份近期专项回执进行了定向阅读；对 T/B 关键实现核对。并非将整套上游补丁重新应用、编译和逐指令验证；未穷举 L 全部数千个原始文件，未验证每条历史记录。TB 旧版 mini_dflash 文件接口读取返回 404；用补丁本身和 T comparator 中重构后的 cuda_dflash2 文件比较。所有 GPU 结果来自原作者报告和用户台账，未实机复测。本文凡收益区间均为假设或预算，非性能承诺。GitHub 链接以锁定版本为准。

修订版说明：上段全补丁逐段读取是上传底稿所记录的审计范围；本次不冒充重新对每个 hunk 编译或逐行验证。新增复核针对 D0c/D1/D2/D2X/D3/D4/D5/D6/D7 的关键主张、源文件、账本以及两个报告间的冲突。原底稿完整证据索引保留。

### 1.1 许可（实施硬门）

[D LICENSE-MITNC](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/LICENSE-MITNC) 是 MIT + NO CLAUDE 许可（不是通常所说的非商业许可），对 12-19 之后的原创内容包含针对特定公司、其关联方/系统的排除及再分发约束。README 明确区分早期 Apache-2.0、后续 source-available 贡献和第三方 MIT 内容。不能简单把新补丁并入用户 Apache-2.0 仓库后称其完全 Apache。独立用户使用其选择的工具的条款不等于向排除方授予留存/训练权。建议只使用 Apache 上游与 Basalt MIT 原实现作为可复用代码来源，保留 NOTICE；D 新补丁用于技术分析与独立实现的设计输入，不复制正文/代码，不发给受排除的自动化服务。若将来需要直接移植，请先核查每文件/每 hunk 的版权与授权并由用户决定，不在本方案中作法律保证。

## 2. DUNNO 实际性能及对照口径

来源：[D BENCHMARKS §0](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/BENCHMARKS.md#0-release-110-rtx-5090-sm_120-opt-c41-verification-00860087)。单 5090、Inkling Mini Derisked、context 262144、parallel=8、native direct、38 GiB pinned Host、PACK_VRAM=1、SHARE_HOST_PREFIX=1、B_ring KV，默认 Compose 其实 parallel=4、vision on、PDL=0、共享 host prefix 默认关。每格 2 次，非同一用户负载。以下只摘录必要的比较指标。

| 指标 | TensorFold | D rc0 | Basalt BF16 | Basalt Q8 | D Tier1 | D Tier2 |
|---|---:|---:|---:|---:|---:|---:|
| C1 short tok/s | 146.21 | 246.70 | 306.37 | 380.66 | 337.75 | 397.34 |
| C1 64K tok/s | 133.84 | 191.64 | 267.76 | 336.46 | 283.44 | 348.76 |
| C8 short agg tok/s | 485.19 | 954.85 | 624.05 | 1024.17 | 1265.77 | 1332.85 |
| C8 4K agg tok/s | 207.99 | 387.04 | 398.29 | 554.52 | 498.88 | 583.94 |
| 4K prefill tok/s | 6088.28 | 12283.39 | 19405.43 | 19842.97 | 14183.79 | 22087.91 |
| peak MiB | 31178 | 24936 | 30030 | 24626 | 23838 | 23466 |

Tier 1 相对旧 fork 1005/1005 greedy token、5/5 SHA；并不等于相对原始 FP32 或任意 checkpoint 逐位无损，且 target trunk BF16 并不意味着权重、KV、drafter 都 BF16。Tier 2 对旧 fork 匹配前缀 292/1005、相同位置 316/1005、文本 SHA 2/5、平均 |d_sgPPL| 0.033107；Basalt Q8 277/1005 前缀、362/1005 位置、3/5 文本 SHA、0.064412。不同指标相互不支配，不能宣传 Tier2 全面精度更好。Basalt BF16 comparator prefill 实际用 Q8_0 projection。D 64K 之后没有同表 decode 数据，不能借 262K 容量宣称 200K 稳态性能。Tier2 相对 Basalt Q8 短 +4.4%、64K +3.7%、8 流短 +30.1%，8 流 4K 只约 +5.3%，并发高度依赖上下文和负载。

HARD-51 41/51 对 Claude Sonnet 5.5 36/51，报告给出的 McNemar p=0.7266，命令 timeout 300s vs 60s，harness、effort、compaction 也不同。不能推出智能或权重质量超过。可学习独立 sandbox 重判、保留失败分母、任务级耗时和 prefix 命中遥测，不应新增重复 harness（台账已建 taskbench）。历史 89.45× splice 是 Metal 压缩事件的 TTFT 中位值，非全程吞吐；10.89× SSD restore 是 160K 冷恢复对冷 prefill，用户当前零 SSD 写/Host 热恢复不需要再跑。

### 2.1 自有引擎真正基线

[L q4_final_20261225](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_final_20261225/README.md)：535540a + qwen4-rtx4090@1 + T3 草稿，单会话、容量 206848、输出 512、每格两次；此表不是此刻生产的 live 测量。

| 输入 | 冷 prefill ms | plain ms/token / tok/s | spec ms/token / tok/s |
|---:|---:|---:|---:|
| 8192 | 641 | 4.32 / 231.5 | 2.31 / 432.9 |
| 32768 | 2470 | 4.36 / 229.4 | 2.26 / 442.5 |
| 131072 | 10098 | 4.66 / 214.6 | 2.43 / 411.5 |
| 204800 | 16106 | 4.87 / 205.3 | 2.42 / 413.2 |

对应 NInfer plain 200K 4.30 ms/token，Astral 多 13.2%；prefill 19.413→16.106s。NInfer HTTP 与 Astral CLI 口径存在模板差异。Spec 没有做 NInfer 同条件对比。当前 Qwen4 单卡已达到相当高水平；DUNNO Inkling 数据不能横向判输赢，模型激活规模、QSA、KV、权重和采样均不同。

[L q4_plan1228_a](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_plan1228_a_20261228/README.md)：52f00d6 vs 37de801，776 请求 × ABBA，模型时间比 0.9916 [0.9882,0.9945]，输出长度和状态相同，加入录制工具时间墙钟约 −0.32%；待 v2 门。记录的生产保持停止，只是台账历史信息，本次未探测实时状态。2,062 完整轮的 kernel-only 分类：稠密 q6 2.15、专家 1.77、HC 1.46、attention/index 0.63、输出头 0.45、路由 0.30、GDN 0.29 ms。nsys 第三窗结束附近 double free 未定位，必须记录为缺陷，不能因报告推断 profiler 导致就忽视。预读宽度 3 最优，4 慢约 1%，8 慢 3–4%。

质量红旗：12-25 F/R0 不思考 346/365（分母 416），近似名 F2 79/94（各 96），后续 v3.0.518 归因 IQ3_S 专家；思考 225/222（各 240），不能等同无质量风险。新优化必须同时对当前 preset 与 R0 做累积门，尤其近似名、中文查表、工具调用。

## 3. 对照架构与真正的可迁移边界

| 层 | TensorFold / DUNNO | Basalt | 用户 E 主线 | 结论 |
|---|---|---|---|---|
| 模型 | Inkling 48 visits：40 SWA + 8 full；循环/conv 与专门 drafter | Inkling 与 Qwen4 专用路径、不同量化 | Qwen4 混合 QSA/GDN/PLE/HC，独立 visit/slot，另外支持 Inkling | 不能用同一 KV ABI |
| 缓存 | VMM shared pages、host columns、hot slot、NVMe opt-in、Metal splice | 有自身状态和 selector host mapping；不以 D 的文件名推断相同 | E 已有 FP8、host park、共享 prompt、统一池、lazy txn、分块搬运 | 研究页而非重新设计 session |
| 草稿 | Suffix 替代 DFlash2，DFlash2 通过 target 验证；Metal Qwen4 原生 MTP 是独立模型路径 | suffix index、DFlash2 与词表、Qwen4 selector | Lookup 已接入 Qwen4 round，q6 DFlash2、MTP 加载/提议接口 | 混合三路不是 D 已完成的功能，只能设计增量 |
| kernel | FP8 w16、SM120 NVFP4、PDL、glue、TC attention | 精度谱系、专用 CUDA | SM89 IQ3_S experts、Q6 dense、分离 index/attn、lazy merge≤8 | 仅复用算法与 layout，不照抄 kernel |
| 服务 | budget ladder、两阶段采样、代理 compaction、guard | 对照实现 | 已上线思考 budget、样本采样、Responses、共享 token prefix、任务级评测 | 不增额外大代理层；上下文 compaction 不是新通用 Context Engine |

源码对照（锁定文件）：
- [T cuda_round_costs.zig L1–94](https://github.com/ashhart/TensorFold/blob/48f873a12/zig/src/families/inkling2/cuda_round_costs.zig#L1-L94)：启动时计时 shared-round，按 width/streams/block 生成成本；D 0061 是设备特定 profile，不是理论原创。T [cuda_dflash2.zig](https://github.com/ashhart/TensorFold/blob/48f873a12/zig/src/families/inkling2/cuda_dflash2.zig) 已有 tap absorption、held blocks 与 scratch/stream bytes；[cuda_kv8_pages.zig](https://github.com/ashhart/TensorFold/blob/48f873a12/zig/src/families/inkling2/cuda_kv8_pages.zig) 64-row tile；[dflash2_tree_coupled.zig](https://github.com/ashhart/TensorFold/blob/48f873a12/zig/src/families/inkling2/dflash2_tree_coupled.zig#L1-L35) 已有 keyed Gumbel sampled tree；[small_fuse_plan.zig](https://github.com/ashhart/TensorFold/blob/48f873a12/zig/src/families/inkling2/small_fuse_plan.zig#L1-L30) 已有融合 ABI、hidden=2304/rank=64/expert=128/topk=8 的 Inkling 特化。
- [B suffix_drafter.cpp L55–215](https://github.com/jesdga95/basalt/blob/2fefceb0dcd50710da6e6532f25b6755dd2859f3/src/spec/suffix_drafter.cpp#L55-L215)：sync/append、短长 key 分表、历史候选 recency、periodic 合法 continuation；相比 D 0062 逆向查找，增量索引更适合 200K 内 CPU 路径。 [B draft_vocab.cpp L27–82](https://github.com/jesdga95/basalt/blob/2fefceb0dcd50710da6e6532f25b6755dd2859f3/src/spec/draft_vocab.cpp#L27-L82) 校验 n_vocab、ID 范围及重复；[B qwen4 DFlash2 load L193–260](https://github.com/jesdga95/basalt/blob/2fefceb0dcd50710da6e6532f25b6755dd2859f3/src/models/qwen4exp/decode/dflash2_load.cpp#L193-L260) selector codebooks 只把 shortlist 行放 device，全量表在 mapped host。与 D Inkling 的 LM head shortlist 不是完全同一个算子。
- [E rounds.rs L127–205](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/rounds.rs#L127-L205) 已有 Lookup、draft 抽样、target 验证、commit；[E draft.rs L90–193](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/draft.rs#L90-L193) q8/q6、draft vocab、lazy rows、parallel feed；[E session/drafts.rs L17–34,L88–164,L254–314](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/drafts.rs#L88-L164) native MTP attach 与 feed；不要误认 MTP 已接入同一 HTTP 三路仲裁。

## 4. 专项 D1：共享 Host Prefix、同轮锚点与显存页面

### 4.1 D 源码机制

0054 增加 VMM 物理页 API；0057 mini_host 的 Col、blocks、slot 持有/释放与 decode snapshot；0059 copy stream、event、warm/hot slot，防止 save in flight 时槽复用。0085 `findSameTurnAnchor`（patch L22–62，`lane_cache_queue.zig`）在保存新条目且容量竞争时 pin 同轮可续接的旧锚点，尝试双 fit，保护原始 prompt anchor 及 decoded tail；不是简单扩大缓存。0086 `shareHostPrefixFor`（L611–642）默认关；共享情况下 `slotPagesMapped` 取代只检查 `slotPagesPrivate`（L381）。0087 重构 `mini_pages_shared.zig`、`mini_host_pin.zig`、`mini_snap_copy.zig`、`mini_share_prefix_harness.zig`；根据共享页的生命周期和 committed 边界选择映射/私有化。BootPack 将启动时可规划分配集中，减少峰值与碎片；不能理解为可无条件减少模型权重字节。

### 4.2 E 已完成及重复实验

[E residency.rs L18–91](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/residency.rs#L18-L91) Park 已含 device/host tier、共享 prefix pool、quarantine、稳定 Shelf key、salt 与 marks。
[E hostpark.rs L3–79](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/hostpark.rs#L3-L79) 256MiB chunks、4K alignment、Extent with serial；[prefix.rs L9–141](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/prefix.rs#L9-L141) Held/Chain、salt、checkpoint、prefix marks、host checkpoint；[rounds.rs L16–109](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/rounds.rs#L16-L109) prefill 各共享锚点。

台账：Q4-24 pinned host 30720MiB、Q4-26 PREFIX_POOL=12、KV-1 池 5120MiB、KV-2 4MiB/round、KV-3 lazy merge 8 rows 均已做。12-24 PREFIX_FIRST=1 把 360 请求中无可复用前缀 111→8，新会话 TTFT 中位 277→78ms，prefill 总 −37%（[q4_next24](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_next24_20261224/README.md)）。不再提出“实现共享 prefix”“增加异步 DMA”作为新项目。

### 4.3 设计增量：锚点优先 + 页账本，而非上下文引擎

阶段 A（CPU）：根据冻结的任务 trace 计算旧策略与双锚点的实际 hit token、restore bytes、额外驻留及淘汰代价；复用 E 现有 Park/Shelf/Extent，元数据扩展 `PrefixNode {parent, token_range, model_id, tokenizer_id, schema_id, salt, page_refs, recurrent_checkpoint, generation}`，不改协议；按用户/tenant salt 等价类隔离，不能因 hash 相同而跨界。Hash 命中须逐 token/full key 核实。pin 当前已承诺的回退锚点；新锚点必须满足实际剩余容量及两份并存的上界，失败使用旧缓存；不得先删旧再建新。记录不同会话同一工具前缀与独立 cwd 的分叉。 Host-only 锚点保留与 host 数据块去重不等于减少 H2D：同一物理宿主页可能仍被多个 device slot 分别复制。两个收益分别记账。D 0085 的 9.8M miss 减少是 compaction min-yield 与同轮 pin 的联合结果，不能归因 solely 给 pin。

阶段 B：先旁路统计 host immutable snapshot identity 的复本、donor co-resident 唯一物理页与实际准入压力；DUNNO [0086 L2592–2669](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0086-v110-cuda-base-moe-override-and-gumbel-clamp.patch#L2592-L2669) 和 [L3748–3808](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0086-v110-cuda-base-moe-override-and-gumbel-clamp.patch#L3748-L3808) 基于相同不可变 Col 身份，而非任意相同 token LCP。E [VMM L369–407](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/gpu/src/vmm.rs#L369-L407) 当前独立 RW、清零与 quarantine；[state L1128–1133](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L1128-L1133) [L1188–1208](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L1188-L1208) 仅 QSA K/V 动态页。首版只共享已完整提交的同代 QSA raw K/V 物理页，scale/index/bkeys、GDN/PLE、HC scratch、draft ring、开放尾页保持私有。Host-only A/B 可以独立验证容量/淘汰，不以 Host H2D 降低作为 device alias 必需前提。

阶段 C：对 3 会话 A/B/C 的父子共享和相邻轮 cache anchor 保留做差量 A/B；host page 边界、短 prefix 重复、重试、突然 disjoint prompt、tool 大输出、eviction burst。关键指标：unique vs logical bytes、H2D bytes、restore p95、TTFT p95、pool high-watermark、anchor victim hit、copy wait、max stall、主会话 decode。门：新路径至少降低实际 Host 重复占用 20%，或命中路径 TTFT p95 降低 15%（且每成功任务墙钟改善≥2%），单流≤1%回退、主会话滚动延迟不变差超过5%、跨 salt 误命中 0。若只是元数据命中率提高而 bytes/TTFT 无改善，NO_BENEFIT。 **修订：**上述 Host 比例/TTFT 门不是唯一采用门。device alias 只有在真实 co-resident 共享物理页足以改变准入、重算或实际恢复延迟时才进入 GPU；仅 host 容量改善且不增加 H2D 也可独立评估。不强制容量类优化马上满足≥2%任务速度；必须兑现可验证容量转折且性能/质量非劣。v525 2331请求无实际 overlap，当前工具共享约4K，因此不能把理想并发作为生产事实。

### 4.4 D1a/c 补充：GPU 不可变物理 KV 页共享与独立容量门

#### 4.4.1 真正架构差别与现有能力

共享逻辑前缀、共享宿主快照和共享 GPU 物理页是三种不同能力。本地 Q4-26 已有 salted prefix、host snapshot、恢复与 VMM；DUNNO 再让不同槽的 GPU VA 映射同一物理页。其 [0086 donor 源码](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0086-v110-cuda-base-moe-override-and-gumbel-clamp.patch#L3748-L3808) 从相同的不可变 host Col 标识找到仍在 device 的 donor，完整页 alias，边界、scale/尾单独处理。不是拿 token 文本相似度强行复用。

本地 [state.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L104-L218) StateSlot 独立 PagedRange，动态 K/V、固定 scales/bkeys/GDN/PLE/draft ring；[vmm.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/gpu/src/vmm.rs#L369-L407) map_spans 分配新物理块，RW+清零，错误 quarantine；[residency.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/residency.rs#L1372-L1407) 已有最长可用前缀选择，[pin](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/residency.rs#L548-L587) 与 fallback 保护已存在。保留这些路径，新增真正的只读 page alias 才是不同技术。

#### 4.4.2 显存预算与准入转折

10 QSA layers×2(K/V)×2 KV heads×256 dim×1B raw FP8 =10240B/token，另约160B/token scale、1280B/token 已池化FP32索引。首版只共享动态 raw K/V，固定 metadata 不计入收益。每层每方向 512B/行，2MiB page 对应4096行，20页/组=40MiB/4096 token。如果两个子会话与同一个主会话完全共享合法、封存的同一前缀，节约：

| 完整共享长度 | 每个重复槽 | 两重复槽 |
|---|---:|---:|
| 4Ki | 40 MiB | 80 MiB |
| 16Ki | 160 MiB | 320 MiB |
| 20Ki | 200 MiB | 400 MiB |
| 32Ki | 320 MiB | 640 MiB |
| 64Ki | 640 MiB | 1280 MiB |

以上对完整可借页向下取整，实际还受 donor 生命周期等条件限制。旧 5120MiB 池预算采用每槽固定408MiB+checkpoint104MiB, 动态40MiB/4K组并保留一组提前空间：

| 场景 | 原估算 | 池余量/不足 | 仅两份4K共享 | 两份20K共享（若存在） |
|---|---:|---:|---:|---:|
| 主200K+两×8K |3816MiB |余1304 |3736 |子不足20K，不能算 |
| 主200K+两×32K |4296MiB |余824 |4216 |3896 |
| 主200K+两×92160 |5496MiB |缺376 |5416，仍缺296 |5096，理想余24 |

旧估算不是当前真实运行显存或批准对池增容。共享容量是预分配池内部少占唯一物理页，并不会自动降低 nvidia-smi；BF16X 节约的全局权重容量也不会自动追加进既有页池，不得双算。先核实完整峰值与固定空间。仅共享 4K 工具段的既有 Codex 场景，即使节省80MiB也不值得立即重写 allocator。

#### 4.4.3 D1a：真实 workload + CPU shadow census

在不改变 GPU 分配器的前提下，记录测试环境中的 cache 匿名身份、page span、完整边界、slot/generation、donor 驻留时间、准入/排队/重算原因及相同 token prefix 的合法页数。不得读取/导出私密历史请求内容与 token IDs。v525 的2331实际请求未重叠；新的多会话机会必须用真实主子任务重新量化而非推测。

1. 对主200K＋1/2短子、不同前缀、4K/16K/20K/32K/64K共同前缀构造对照；固定 open-loop 到达时间、同时做现有 closed-loop Pi workflow；记录 queued/dropped/expired。
2. 每次候选 borrow 模拟 distinct physical page set，输出合计 available slots、实际有 donor 的合法共享长度分布、是否减少冷 prefill 与 H2D。
3. 证明“共享能改变失败或重算”而不是累计理论字节；若实际只4K重复且无容量压力，NO_GO，不重构。若持续出现20K+两份合法共享、或明确跨准入压力点，再进入 D1c。

#### 4.4.4 D1c：先 CPU 协议模型，再做最小 CUDA VMM alias

提案开关 ASTRAL_Q4_EXP_SHARED_SEALED_KV=0，默认关闭。实验仅 QSA raw K/V 封存完整页，scale/bkeys/open tail/GDN/PLE/draft ring/RNG 等仍各自真实恢复。不共享跨语言/模型/量化/tenant/salt/different previous state 的页，不用相同文本 hash 替代因果等价。

物理页对象应含 allocation handle、generation、引用与在途reader、publish/retire event；逻辑 mapping 含 VA、page_ref、access、session generation；封存 identity 包含权重/模型/精度、tenant/salt、有效 token/position digest、layer/direction、page index/committed boundary。CPU 先实现与现有 simulator 对齐的 oracle。

- Publish：KV 写入完成、GPU event 确认，immutable 完整页才发布；open tail 不可 seal。边界 index/scale/recurrent checkpoint 含其完整语义。
- Borrow：验证所有者和 identity，增加引用，创建 alias 并设置只读访问。部分页、旧 generation、未结束 writer 均拒绝。失败回滚任何新映射并保留原 donor。
- Append：只写私有页；rollback 或编辑进入共享页则复制到私有 COW，恢复真实 checkpoint。不能继续复用错误老 suffix。
- Read：Graph VA 范围保持合法，同步 publish event；物理页重映射也要等待原在途使用完成，验证 generation 避免 ABA。
- Retire：先解除某槽映射，再释放引用；物理页只有最后引用与在途 DMA/reader 完成才回池，失败 quarantine。donor 先消失不影响合法 borrower。
- Fallback：原有 host copy/完整 cold path 保留，不修改模型文件及当前 serving preset。不引入 SSD 持久化，不因容量不足突破原精度合同。

| 位置 | 修改责任 |
|---|---|
| crates/gpu/src/vmm.rs | 只读 alias + 物理 handle 生命周期及唯一物理页统计；原 map_spans 保留 |
| crates/model/src/qwen4/session/state.rs | sealed page identity、metadata 与写尾独立、真实 checkpoint |
| crates/api/src/qwen4engine/residency.rs | donor eligibility、pin/unpin、准入与 fallback；不能重复已有前缀缓存 |
| crates/api/src/qwen4engine/sim.rs 及 park_tests | CPU 模型、随机事件、错误恢复；先通过 |
| ledger/tools/q4/results/独立目录 | 合成与真实多会话对照、内存账与原始回执 |

- [ ] V01 同一页映射两个 VA，读出与 donor 相同字节，旧布局独立会话对照完整；唯一物理 pages 计一次。
- [ ] V02 不同 tenant/salt, model、quant、position、generation、开放块等安全拒绝。
- [ ] V03 4095/4096/4097、8191/8192/8193 边界；scale/bkeys 与私有 tail 验证。
- [ ] V04 borrower 分叉/append/rollback 与编辑共享页内部 COW，donor 不变，三会话逐 token 和状态一致。
- [ ] V05 donor 先取消、停放、退出，borrower 仍可运行；末引用和在途 event 均完成才释放。
- [ ] V06 map/access/H2D/graph/unmap 任意步骤失败，故障注入检查单一归属、合法 fallback、不泄漏、不重复提交。
- [ ] V07 旧 slot reuse、ABA、取消、dirty state、错误 max_tokens；保留 v525 的采样状态与 RNG 合同。
- [ ] V08 复用原模拟器，3000+ seeds、不同 trace 长度与故障，零跨会话泄漏、错误复用、双释放。
- [ ] V09 GPU 真机多场景：真实唯一物理页、设备与 host 峰值、H2D bytes、queue、TTFT/ITL、主最长停顿、秒/成功任务。
- [ ] V10 真实负载与合成固定到达时间都验证；合成 64K 相同前缀的收益不能替代实际应用门槛。

门槛：数值/完整 state 合同保持，至少重复兑现一项真实容量转折、减少冷重算或缩短真实等待，且不损害其它任务。仅逻辑节省或理论吞吐 NO_GO。回滚关闭 flag，重建原独立槽；任何实验缓存不可直接跨布局复用，从完整 checkpoint/合法 cold replay 恢复。

---


## 5. 专项 D2：Small-M、QSA 小核与 SM89

D 0066 loop gate 1 warp/32-col，0071 sliding attention，0074 norm/QKV/conv 融合，0076 RingWS cp.async 只把 W/S 放 SMEM、X 读取，默认关闭的变体说明较低 SMEM 不必然更快。0077 combine；0087 `qmmf_w16.cuh` FP8 W16 (`tf_qmmf_kernel_fp8_w16_b8_swiglu` patch L9697)；`experts_ef_comb.cuh` down projection + combine；`decode_mix_768.cu`、`decode_glue_fast.cu`、`decode_prefetch.cu`、`dflash_pdl.cu`，`tf_ink2d_attn_merge_32_pdl`（L5488），`mini_visit_moe.zig` DOWN_COMB_CHECK 比较（L35756）。PDL scanner 扩展权重先读白名单并检查 wait 路径，target kernel 0 spills。其 TF_INKLING2_* 名称经过 DUNNO env bridge，不说明开关在所有硬件都有效。

SM89 迁移矩阵：

| 能力 | 4090 | 策略 |
|---|---|---|
| warp shuffle、shared memory、cp.async | 支持 | 可研究地址布局与流水；实际 occupancy/寄存器/带宽门 |
| FP16/BF16/INT8 Tensor Core | 支持 | 参考小 M tile，权重必须按现有 IQ/Q6 解码语义 |
| FP8 Tensor Core | Ada 具 FP8 能力，但具体 MMA 形状/布局/累加与工具链需实编译 | 仅做 SM89 指令探针与实际数值门；不可照抄 sm120 fragment |
| Native NVFP4 / Blackwell block-scaled MMA | 不支持同一原生路径 | 不移植，软件 unpack/现有 q6/IQ 路线 |
| PDL `griddepcontrol`/dependent launch | SM90+ 路径，SM89 不采用 | graph + 标准 stream/event、数据依赖明确；不用跨 CTA 无保证 spin |
| VMM | 驱动/设备 capability 查询后可用；E 已有 | 不改驱动，不按 SM 数判断架构（4090 128 SM 也可能误命中 >=96） |

E [experts.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/experts.cuh) 和 [lazy.rs L7–89](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/lazy.rs#L7-L89) 已有专家路径、GDN_FUSE、IDX_FUSE、ATTN_FUSE；[draft.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/draft.cuh) 已有 TC merge、remap 与预读核。台账 12-21 V2 HC 宽度加权 −0.033ms / dz +0.050–0.073；V3 专家 compact layout 更慢，grid 重配仅省 0.066ms 低于 0.1ms 停止线；12-28 仍无单 kernel 0.1ms 增益，预读 3 最优。KV-3 wide 9–16 关闭（9 行成本跳至约 23ms）。**不再重新跑通用优化**。

D2 仅候选：重构 12-28 现有 2062 轮 profile 的 attention/index DAG（score→topk→gather→QK/PV→merge→gate），定位在 E 已有 IDX_FUSE、ATTN_FUSE、宽度特化后的真正未覆盖数据依赖闭包。0.63ms/轮是三个 nsys 窗口的 kernel self-time 加权，不是同一 round wall time；0.1–0.2ms 只是台账的粗略字节下限，不能直接相减得到必得的0.43–0.53ms，更不能用 profiler self-time 除以非同期 7–8ms round/span 当真实收益。作为纯算例，假设无 profiler 的同一回放7.8ms/轮、3.2token/轮，则实际净省0.10ms对应约1.28%轮时间/0.031ms/token。严格要求控制 arm 的相同 round 边界、并行 stream 重叠及原先融合门。当前 v526 已否定可现成净省0.10ms的单核；D2a仅 CPU/现有 trace 验证非重复闭包，找不到独立机会即保持 NO_BENEFIT；不重新采集或重跑闭案。若证明 producer-consumer 可同 CTA 合并，须保持 global top-k 与排序；局部近似禁止冒充 exact。

实验步骤：基线 nsys graph-level 与 node-level 不混用；以 kernel self time 和 event round time 双报；核输入回放 width 1/2/4/8、真实 QSA index 分布、204800、空/满页、尾行、不同并发；`compute-sanitizer` 在允许窗口，错位指针、top-k tie、NaN/inf、k>valid、跨 slot 隔离；编译 -arch sm_89，cuobjdump SASS 和 ptxas spill 记录，不要求 SM120 指令存在。无法获取 ncu 计数则记录权限限制，不改管理员设置。门：两轮内 weighted kernel >=0.10ms/轮且端到端 CI 支持 ≥1.5%，无 exact 退化，速度不被 graph capture 或 scratch 增长抵消；否则关闭。

**复审追加的实际 QSA self-time 分解（决定 D2 降级）**

来源：[v526 rounds.txt L4–45](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_plan1228_a_20261228/rounds.txt#L4-L45)。2062完整轮、6类×10调用，不是同一 kernel 60次重复启动。

| 核 | ms/round 加权 self-time | 调用数 |
|---|---:|---:|
| attn_sparse8_fused_l |0.356|10|
| idx_topk_fused_l |0.114|10|
| idx_score_sp_l |0.093|10|
| attn_prep8_l |0.024|10|
| idx_blocks_l |0.022|10|
| idx_store（约数，由分类总额差推） |约0.021|10|
| 合计 |约0.630|60|

前三项约0.563ms（89.4%），并非一组尚未融合的小算子。[E launch.rs L334–366](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L334-L366)、[qwen4_rows.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4_rows.rs#L366-L399) 已实现 segmented top-k+merge，attention split merge+sigmoid gate；[index.cuh L944–969](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L944-L969) 和 [attn_mma.cuh L1007–1038](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/attn_mma.cuh#L1007-L1038) 存在跨 CTA / last-CTA counter 全局依赖，不能伪装成普通同 CTA 局部融合。

唯一较低风险新候选是 attn_prep8 与 idx_store 同读 qkvi、写入独立 Q/KV 与 qi/raw，假设采用 tagged-grid CTA 角色，idx_blocks 仍单独。两准备核**合计约0.045ms**，即便其 self-time 完全消失仍低于0.10ms；重叠理想可少较小者约0.021ms，不可当实际可节约值。10次少启动的 wall-time 另需实测，当前没有跨门证据。尤其 [index.cuh L11–24](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L11-L24) idx_store_b 128线程使用 block_sum 和同步，[attn.cuh L109–145](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/attn.cuh#L109-L145) prep 256线程；合并为256线程时不能让后128个线程随意 return，需显式子组归约及一致 barrier 行为。

**最终 D2 判定：HOLD / 不安排 GPU。** 除非已有 trace 显示新的可归因独立≥0.10ms/round窗口，且唯一起点不是已有融合或全局依赖，才允许重开。

### 5.1 新增 D0c：CUDA Graph 捕获失败事务与可靠性

优先在 CPU/host 测试实现，不写 persistent megakernel。此前 L3 已经有真实负结果，本节不重开那个路线。

#### 5.1.1 已发现实际代码差异

[DUNNO 0075](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0075-v6l-fix-graph-not-permitted.patch#L288-L327) 调整了 Graph 拒绝处理：仅对资源/GraphNotPermitted 与 OOM 类限制退让，先驱逐再捕获、必要时降额并短暂冷却；真实错误应继续上抛。外部默认 wide graph cap 48 是作者平台经验参数，不是这里的默认值。

本地 [session/launch.rs 854–869](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L854-L869) plain capture 中，recording 被替换后调用 begin_capture()，若该调用返回错误会提前返回，未执行后续 recording 恢复。只在原 recording 与 key.2 不同的形状上可见，因此不是“所有生产请求有 bug”。body/end 错误目前让 graph.level=0；[plain replay](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L814-L835) 也受该值控制，可能停止此前成功捕获的形状。

区别：[lazy.rs 538–580](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/lazy.rs#L538-L580) 只有新 capture 受 level 限制，已热 lazy 图可继续 replay，且保存 run/last 后恢复再返回。不要误称它存在相同提前退出，也不要把 v526 profiling 双释放错误归因于这个静态发现。

#### 5.1.2 建议设计

- 修复 plain 标志生命周期：调用 begin 之前不改变 recording，或用 scope guard/事务恢复；任何返回路径都恢复旧 recording。
- 捕获状态与执行状态分开。begin 成功后保证 end/abort 正确配对，若 stream 无法安全结束，标记有毒状态，禁止继续 eager 或 publish 结果。
- 只有明确资源类失败且 capture 已确保无实际提交才可 eager fallback；其它错误按原错误传播。完成一轮 decode 前不推进 pos、不提交 KV、accept count 或 RNG。
- 先保留现有 global level 策略以获得最小 bug fix；只有真实故障/压力证明同一 session 多形状缓存被全局禁用产生额外成本，才另独立试验 per-shape disabled 状态，保留已热图。
- Shape key 包含已存在的 tokens、logits、state-only 模式及 lazy 多 slot 维度；还要维护 weight/config/地址生命周期。GraphExec 未完成或在 stream 上仍被使用时不可销毁。
- 新增 counters：capture_begin_fail、capture_body_fail、capture_end_fail、recoverable_resource_fail、fatal_fail、hot_graph_replay、eager_fallback、disabled_shape_count；不记录实际用户 prompt 或生成 token IDs。

#### 5.1.3 实施与测试

建议位置：session/launch.rs 内最小修复；新增直属 unit tests（实际测试组织依仓内规范），以 mock/fault injection 捕获器隔离 CUDA 请求。若需要公共 Graph capture guard，先查 crates/gpu 中已有 Stream RAII，不重复造轮子。候选开发旗标 ASTRAL_Q4_EXP_GRAPH_RECOVERY 为实验标识，使用现有 ASTRAL 命名规则，默认关闭 per-shape 策略；纯 bug fix 单独评审。

- [ ] G01 begin 失败，recording 原值 true/false 与目标形状不同；assert 原值恢复、pos/RNG/accept 不动。
- [ ] G02 body 失败、end 成功；保留最初错误分类，确保不泄漏已创建图，未提交任何 decode。
- [ ] G03 body 与 end 同时失败；仅安全路径允许继续，不能吞掉失败，stream/GraphExec 归属唯一。
- [ ] G04 end 资源拒绝时 eager 最多执行一次；加入 canary 检查 state commit、token 和计数无二次提交。
- [ ] G05 fatal CUDA error、取消、shutdown、旧 slot 被回收时，不执行 fallback 的重复工作，不复用旧地址图。
- [ ] G06 plain 形状1/4/8、lazy multiseq 1/2/4分别测试，旧热图与新失败图的行为合同显式区分。
- [ ] G07 GPU 可用后再做 shape churn、graph disabled、故意资源不足 A/B；随机形状与 slot 生命周期无泄漏，单/多会话逐 token 对应 baseline。

**门槛：**CPU 新回归全部通过；已有 host tests、GPU selftest、固定回放及服务 HTTP 契约无变化；不要求吞吐改善，不宣称已有生产故障。只观测到失败率而无确定因果，不能进入复杂 LRU/动态切换。回滚：单独 PR / commit revert，停用 per-shape 试验开关，不触碰权重或持久缓存。

---

### 5.2 新增 D2X：BF16X 无损权重压缩（D2Xa CPU → D2Xb microbench → D2Xc 模型）

#### 5.2.1 技术来源与关键原理

BF16X 并非 DUNNO 原创。原始 Andy Shu MIT 实现：[dsgb10 gemv16.cu 51–91](https://github.com/blaesus/dsgb10/blob/bc46ad23a3293aa681623b51c74ee0d02e57bcd8/ds41f-4xgx10-switchless/engine/kernels/gemv16.cu#L51-L91)、[MIT LICENSE](https://github.com/blaesus/dsgb10/blob/bc46ad23a3293aa681623b51c74ee0d02e57bcd8/LICENSE)、[Mia 归因](https://github.com/MiaAI-Lab/Inkling-2-Mini-RTX-PRO-6000-TensorFold/blob/43aa991e943862881d1c68549bb3be52c5966210/CREDITS.md#L63-L72)。Mia 早期用于 Inkling head，DUNNO [0087 L17435–17500](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L17435-L17500) 扩展了 BF16 projection 和多线程 pack 的策略。外部 head 的压缩率不能用来证明当前 Qwen4 HC 全量压缩率。

BF16 16bit = 1 sign + 8 exponent + 7 mantissa。权重绝对值的 exponent 经常呈窄跨度；固定 8×32 的256值 tile 原始512B。

| 分量 | normal tile |
|---|---:|
| sign + mantissa，每值8bit | 256B |
| exponent delta，相对于 tile base 每值4bit | 128B |
| header（base 或 raw 索引） | 4B |
| 固定总额 | 388B |
| 指数跨度 >15 的 raw escape | 除固定额再加512B |

这里的 raw escape 保留预分配 normal planes；不能错误地用 388(1-f)+512f 低估实际存储。令逃逸比例为 f：

- 原始 bytes = 512N。
- 编码 bytes = align256(388N) + 512N_raw（每独立 tensor 对齐与元数据另算）。
- 忽略对齐的净节省 = 1 - 388/512 - f = 24.21875% - f。
- f ≥24.21875% 时容量反而膨胀。此时应保留原 BF16，不编码。header/raw offset 为独立 stripe，不复制整张 BF16 再称节省。
- 最强的保证是还原 16bit 原值，包括 signed zero/special bit patterns；实际 compute 若改变 FMA 顺序，仍可能改变结果，需要独立门控。

这是**无损表示压缩**，不是 INT4 量化，也不是低秩/剪枝。它把部分显存带宽转化为整数解码和索引代价。

#### 5.2.2 对本地 HC 形状的容量对账

本地 [qwen4/weights.rs 110–138](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/weights.rs#L110-L138) 的 hc_tensors 使用 BF16 input_mix_weight_down/up，模型 [config.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/config.rs) 描述 hidden=2048、HC streams=4、rank=256（实际加载 header 再核对）。40 层每层 attention 和 MLP 两组，另全局 mixer 一组，共 81 组两个投影矩阵。

- 每组两个矩阵：2×256×(4×2048)×2B = 8 MiB。
- 81 组：648 MiB，包含 down/up，不含 norm、inject、其他 dense/head，也不含 speculative workspace。
- 绝对理论最大空间节省：648×24.21875% = **156.94 MiB**，前提无任何 raw escape。
- 这是相对当前仍为 BF16 的投影；不要再对现有 IQ3_S/Q6 权重应用 BF16X 并声称等质量。把量化值先解回 BF16 再压会改变存储空间及计算路径，无法得到同样收益。

#### 5.2.3 已真正执行的公开权重抽样

Astra CUDA 审计使用官方固定 c93e56b weights index、safetensors header（dtype、shape、data_offsets），只读取有限 HTTP 206 字节区段；一分片 Range 超时。严格排除可能与附带 MTP 名称重叠的层0样本，保留主干 20、39 层的五个小区域，每区域从矩阵中央取 256 个 8×32 块。不是全部矩阵，未读取用户的私有权重文件。

| Main HC 矩阵 | 样本 tile 数 | raw escape | 原始 bytes | 编码 bytes（对齐恰好） | 净压缩 |
|---|---:|---:|---:|---:|---:|
| L20 MLP up | 256 | 2 | 131072 | 100352 | 23.4375% |
| L20 MLP down | 256 | 7 | 131072 | 102912 | 21.4844% |
| L20 attn up | 256 | 10 | 131072 | 104448 | 20.3125% |
| L39 attn up | 256 | 9 | 131072 | 103936 | 20.7031% |
| L39 attn down | 256 | 5 | 131072 | 101888 | 22.2656% |
| **合计** | **1280** | **33** | **655360** | **513536** | **21.6406%** |

640 KiB →501.5 KiB，raw escape 约2.5781%。若用户真实完整 648 MiB BF16 HC 分布完全相同，预计净省 **140.23 MiB**（约0.137GiB），不是已测全量数据，也不是可部署改善。样本局部没有覆盖所有层、up/down 以及分布远端的稀有值，必须完成 D2Xa 全量扫描。

对原理另做了独立 CPU 标量 reference oracle：算出 base+4bit delta，sign/mantissa 原样保留；跨度≥16 采用 raw。回环测试结果：

~~~text
ROUNDTRIP {'all_bf16_bit_patterns': 65536, 'coded_span_le_15': 1000, 'raw_escape_span_ge_16': 1000}
observed_sample_bytes 655360 513536 reduction 0.21640625000000002
projected_MiB 140.23125000000002 absolute_upper 156.9375
~~~

说明：遍历全部单一 BF16 位型的 tile，加1000个随机 normal tiles 和1000个边界 escape tiles。reference codec 的顺序是独立标量布局，并非声称与上游 warp layout 二进制兼容，也未在 CUDA 或完整模型上运行。只用于核验算法和数字，后续真正生产 packer 必须另测跨端实现和布局。

#### 5.2.4 D2Xa 工程任务：全量 CPU 扫描

建议新增独立实验目录，沿台账已有工具布局：ledger/tools/q4/results/dunno_bf16x_probe_YYYYMMDD/。实验工具建议 tools/q4/bf16x_probe.py（新提案名称，先确认现有命名及数值规范，不在主线引擎目录导入第三方代码）。

输入：本地实际被加载的同 SHA BF16 HC tensors（不上传权重，不下载完整外部模型作替代，不以模型卡名称推算）。输出每 tensor：完整名字、shape、dtype、源权重 hash、块数、span histogram、raw 数、实际 byte count、alignment、编码及复原 SHA256、按 layer/role 分组统计；只有摘要/合规元数据可以进入回执。不保存用户任务内容。

推荐扫描 81×2 张主投影矩阵，分别报告 attn_down/up、mlp_down/up、global mixer。可选 4×64、8×32、16×16 布局只做 CPU 容量对照，必须考虑 GEMV 实际 coalescing，不为了更好压缩率扭曲 CUDA load 顺序。

- [ ] B01 完整 shape、dtype、字节数、核实当前 loader 实际驻留的格式，不把已经压低精度的 tensors 统计为 BF16。
- [ ] B02 独立参考编码/解码，对每个正式 tensor 比较逐字节、sha256；正确性必须100%，不比较 float 容差来替代。
- [ ] B03 exponent min=0/255、span15/16、raw 混合、tail/padding、NaNs/subnormals/signed zero 全位模式和异常 header；拒绝缺块及越界。
- [ ] B04 压缩器总实际文件/设备布局 bytes，包含 header、escape、padding、alignment，未压缩原文件不进入候选 GPU 常驻。
- [ ] B05 散点图/直方统计，不可只报告平均：按角色、最差层、weight offset、不同 tile shape。达到可落地门槛的 tensor 自动 allowlist；不达标自动 fallback BF16。
- [ ] B06 计算单 tensor 单次 GEMV 的 DRAM saving、整轮 HC 总量及 4090 带宽边界；输出压缩与命中率、加载成本的独立预算。

**Gate D2Xa：**全量 bitwise roundtrip 且真实净节省达到约128MiB并存在明确容量准入转折，或高频角色的实测/有界候选足以支持≥0.10ms/轮，才有理由进入 D2Xb；若低于该容量门，但某一高频 HC tensor 存在独立可核实的 0.10ms/轮机会，可记录独立例外，不为凑空间写完整新 backend。若 full scan 失败或权重无法访问，标 BLOCKED；若空间节省不足，NO_GO 并封存数据，不重新训练或牺牲质量。

### 5.3 D2Xb/c：SM89 BF16X load/decode 与实际 HC 路径

#### 5.3.1 真实收益上限、实现边界

若完整 HC 权重按抽样省 140.23 MiB，按 945.9 GB/s 理想带宽，单次完整遍历的字节时间差约 0.155 ms。仅是理论模型，不能当作 GPU 实测。v526 HC 1.46ms 包含多个操作及状态混合，不都是可压缩 BF16 读取；L2、权重复用、指令、寄存器和 escape 的额外负担都会抵消收益。必须测独立的 kernel 与整轮时间，不把 21.64% 压缩比直接写成加速率。

前序 D2Xa 达门后，优先基于 [MIT 原始 GEMV loader](https://github.com/blaesus/dsgb10/blob/bc46ad23a3293aa681623b51c74ee0d02e57bcd8/ds41f-4xgx10-switchless/engine/kernels/gemv16.cu#L51-L91) 的宽负载/warp-uniform header 思路独立适配：Ada 支持 BF16 MMA 与整数 bit operations，但不支持 Blackwell 专属 FP4、PDL；保留原 accumulator、FMA/reduction 顺序、真正恢复的 BF16 bits。第一版只做 HC 实际高频 down/up projection，不做通用量化 backend。独立候选文件 gemv/bf16x.cuh、对应 Rust binding 与权重布局选择，具体调用链在 DU00 冻结，先查看当前 qwen4 HC dispatch 避免再造重复 kernel。

建议试验开关（提案，均非现有变量）：ASTRAL_Q4_EXP_HC_BF16X=0；ASTRAL_Q4_EXP_BF16X_ROLES=空；ASTRAL_Q4_EXP_BF16X_LAYOUT=ref；ASTRAL_Q4_EXP_BF16X_AUDIT=0。开启时按角色和 tile 实测 allowlist；原 BF16 文件保留，独立 metadata 包含 magic/version/shape/dtype/source hash/stride/raw offsets。长驻 GPU 不保留两份完整权重却声称省显存。state/graph identity 与 weight layout 一起冻结。

进一步缩小 BF16X 上界：v526 trace 里的全部 gemv_bf16_mma 0.446ms + gemv_bf16 0.313ms =0.759ms/round，且未证实均属于 HC 被压缩矩阵。即便全属 HC 且100%带宽受限，按21.64%容量比例，理论比例时间差≈0.164ms；真实可压部分、L2和计算开销均使这一模型过于乐观。与0.10ms门槛距离较小；这进一步支持 CPU-first，不直接实施全后端。

#### 5.3.2 微基准及全模型试验矩阵

| ID | A/B | Shape、操作 | 验收 |
|---|---|---|---|
| K0 | BF16 vs BF16X 解码 | 完整 81×2 矩阵 | byte-identical、SHA 相同 |
| K1 | BF16 vs 先 unpack 再原 kernel | 256×8192 与8192×256 | 正确性控制，计入额外中间缓冲，不能当最终优化 |
| K2 | BF16 vs fused decode+load | M=1/4/8，原 HC down/up | 无 profiler 延迟、DRAM bytes、L2、SASS、寄存器、spill、occupancy |
| K3 | raw 比例 0/2.58/10/24.22/50/100% | 同 shape，另含真实权重 | 逃逸布局与 branch 代价，超门限保留原 BF16 |
| K4 | 仅 down/仅 up/两者；attn/mlp/global 分开 | 不跨模型 | 特化有效工作，优先单个收益最大的角色 |
| K5 | 原版 vs fused 真模型 | 8K/32K/128K/204800，plain、verify、spec 分开 | 固定轨迹 bitwise、每轮有效 tok 与 ms、峰值显存、TTFT |
| K6 | 双/多会话，独立/merged verify | 主200K+双短子，分别同前缀和独立前缀 | 主 P95 ITL/最长停顿、aggregate useful tok/s、真实 seconds/success |

一律同窗口 warmup、ABBA、同采样同 draft、记录时钟/温度和后台负载；ncu 权限若不可用不修改驱动，使用 CUDA events/ptxas/cudaobjdump 作可核实补充。不把静态 SASS 当实际 DRAM 计数。

- [ ] K01 CPU 与 CUDA raw/normal/tail 恢复的位模式全等，非有限位型与异常 header 拒绝/保留按原语义。
- [ ] K02 同 valid shape 无越界、未初始化 padding、raw index 溢出、重复写入。
- [ ] K03 编译 sm_89 并检查指令、寄存器、spill；不得误入 SM90/SM120 专属路径。
- [ ] K04 原 BF16 accumulator/reduction 保持；输出不等则不得宣称无损计算，按数值变化另案门控。
- [ ] K05 高频 HC 单 kernel 明显超出自比噪声，再扩到全 model；收益与新增位操作成本分解。
- [ ] K06 全模型净省至少 0.10ms/verify（明确配对置信区间）或实际跨过一个可复现容量准入阈值；否则停。
- [ ] K07 所有长短 context 的真实 bitwise 回放、状态、采样、draft acceptance 与 HTTP 合同通过。
- [ ] K08 若只特定 shape 有益，静态 allowlist；8K/200K、主会话 P95 和任务正确率不能成为平均收益的代价。

**回滚：**关闭 feature flag，独立环境重载原 BF16，保证不再使用旧地址/旧 graph。未通过 D2Xb 不得上全量 D2Xc；显存高水位或不稳定，立即停止，保留试验文件和失败证据。

---


## 6. 专项 D3：Suffix-Lookup + DFlash2 + MTP（不要把三个草稿都执行一遍）

### 6.1 已存在的机制与不同之处

D 0062 `mini_dflash.zig` `suffixLookup`（patch L54–95）min_k 默认4（可配置 clamp 2..8）、最长8的 n-gram key 匹配、同长度优先最近、跳过 period-1；`observeSuffix`（L188）、`heldFn` 与 absorb 路径（L283）根据是否命中读草稿，不是同时跑两个模型。0061 shared/hold cost profiles、0072 增加 suffix draft depth（5090 11、6000 15）及 pread；0087 `mini_dflash_suffix.zig` 拆分。报告 codebase edits 446 mean/630 peak、+40.7%，是重复代码负载。Metal 0003 是另一个路径的 Qwen4 MTP KV resume 与 Inkling DFlash2 GPU verify，不存在可直接拿来用的「Suffix+DFlash2+MTP 三路 CUDA Qwen4」实现。 Metal 0003 L4347–4372 的 MTP 恢复设计实为清空 drafter 并从新 absorbed 位置重启，完全命中且无新 token 的第一轮 depth0，不能描述为完整无损恢复 MTP KV。

E rounds.rs L149–150 初始化 Lookup，L177–205 先 lookup，命中构造 Guess，未命中才走 sampled/greedy DFlash2，然后统一 verify/commit。已存在 hybrid 二路入口。E `Session::attach_mtp`、`feed_mtp`、`propose_mtp` 提供实验基础；是否在当前生产权重具有可靠 MTP 以及是否会重建 MTP state 必须先从模型目录、预设和实际加载日志确认，不能假定三路常驻可用。L 12-15 LP-5 / T56 DEFERRED：文档 oracle +11–44%、对话 0–3%，可实现门控范围 −5.9% 至显著变慢。LP-5b 修正 anchor-only；12-16 cap7 修正后用 839 请求仅输出上下文，实际替换慢 0.9–20%；P1 建表 200K 4.9ms 已测（07_tasks L3293–3299、L3370–3375、L3535）。不重新跑同样的脚本、同样的只含 output 轨迹或简单历史命中率。

### 6.2 新实验只解决现有证据缺口

用合成与授权本地实验室 prompt 的完整 token ID（禁止打开生产日志记录私密 prompt；只对冻结任务集离线保存，0600/隔离），覆盖 diff、重复样板、工具 schema、文件读取后复述、低重复数学、中文、随机 seed。每轮记 committed prefix length、anchor、候选来源、草稿和目标 token/必要的分布、接受长度、proposal/verify/kernel/H2D/CPU 时间、正文 rolling hash、cache warmth、width/streams；禁止使用未来信息作在线 selector。采样轨迹按 session+seed+position 做 keyed RNG，不能用离线的最终 token 概率当作在线特征。对每个来源独立计算条件成本。

定义 `A` 为额外接受 drafts 数（不含 anchor/bonus），`Y=1+A` 为理想每轮新增 token（遇 EOS/stop/budget 时使用真实 kept）；`C=C_lookup+C_propose+C_verify(width,ctx,batch)+C_commit+C_switch`，每输出 token 成本 `C/E[Y]`。基线 q6 T3 的真实 round cost 和 acceptance 按 bucket，非统一常数。如果 neural baseline `C=7.8ms, E[Y]=3.2`，约 2.44ms/token；suffix 路径省 0.7ms，若 verify 等成本则至少需要 `Y>7.1/2.44=2.91` 才不慢。若仅有 1.5% 任务收益门，还要计索引、维护、尾延迟及选择失误。这个算例只说明阈值为何苛刻，不是实测模型。

仲裁候选：A0 当前 production preset；A1 已有 Lookup 开启（只作必要的同版本参照，非再开发）；A2 仅在匹配长度、匹配源类型、多次命中且重复熔断未触发时选 suffix，否则 neural；A3 MTP 只作 first-draft 或在 DFlash2 低置信/低收益 bucket 替代（前提模型有匹配 MTP）；A4 组合提议，只允许来自同 committed boundary 且按 target verify 容量 ≤8 含 anchor，共享 target 验证；不能把两个不同条件分布下的后缀硬拼成独立样本。优先 A2、A3，A4 仅在 oracle 明显过门。主 session 与后台的草稿状态不得相互串入；MTP 若每轮需额外 feed 成本，必须计入。不要因命中时省掉 draft compute 而忘记下轮 drafter taps/ring 更新。 A3/A4 必须先证明具有匹配的 MTP 权重、实际 SM89 服务 attach/feed/restore 合同与切换成本；DFlash2 状态已有 checkpoint restore，不重复套入 Metal MTP 空状态修复。

### 6.3 随机采样正确性（最重要的失败模式）

贪心：验证逐位置 argmax，首个不匹配后 commit 已接受前缀与正确 fallback，目标模型状态和 plain 一致。随机：确定性 lookup 候选可用 target-only draw-and-match/明确点质量分布；采样 DFlash2 使用与目标分布一致的拒绝/剩余分布逻辑或经过证明的 coupled sampler。不能对截断筛选后的概率使用未经归一化的原分布；不能把 MTP greedy 当作未知分布后错误地使用 p/q；温度、top_p、top_k、min_p、tie-break、logit processors、工具 grammar、RNG draw count 全部版本化。EOS/stop/cancel/forced thinking close 按 `StateTxn` 提交真实 kept，不能缓存被拒绝状态。测试 2–8 token 玩具词表穷举条件分布、500k 样本频率置信区间、seed parity（仅对宣称同 RNG 合同的实现），再做 102 Pi + 长上下文。拒绝样本不因草稿置信度不同就允许目标概率改变。

重开门：CPU replay 真实完整 prompt 轨迹（至少 102 现有任务及 100 条独立任务/轮级 trace）保守估计模型时间 ≥3%，held-out 主要桶非负，且可复现；不足直接维持 DEFERRED。GPU A/B 端到端 spec ms/token 降≥3%、真实任务 GPU 墙钟≥2%、成功率不向下、主流 p95 ITL≤1.05×；仅重复片段受益则按 workload gate 默认关，不推广全局。MTP 缺权重/驻留空间则 BLOCKED，不购置或自动下载大文件。

## 7. 专项 D4：Zero-RoPE delete-only KV Splice 的安全边界

### 7.1 D 源码具体做法

Metal 0003 新增 `prompt_splice.zig`（patch L1429 起）和 `prompt_cache_splice.zig`（L1032 起）。`trySplice` 对非过期、已有 exact fallback、salt 等约束的候选做 delete-only alignment；`materialize` pin source 与 exact fallback（L1122），调用 family vtable `.splice`（L1149），失败正常 prefill；spliced entry `shared=false`，后继也不跨对话共享、不落盘（L905、L925、L991–1022）。0-hole test（L1056）只检验复制与映射路径；真正非零洞采用架构专用 snapshot。

`snapshot.splice`（Metal 0003 L3127–3262）全局 KV 保留行按删除区间移位；sliding rows 按 `(old_pos-delta)%ring_size` 恢复正确相位；48 conv state 原样保留（L3129–3130）；最后一个 hole 后至少保留 1027 token（L1418），保证局部窗口和 conv tail。DFlash2 snapshot 对有删除的目标重置对应草稿状态；不要把这当普通 RAG 的任意文本拼接。Metal 0005 修复 snapshot vtable 生命周期（static 编译期分支而非局部暂存指针）；0006 针对 idle unload 与 vision/tokenize 的 request drain 生命周期修 UAF。代理 `proxy/dunno_proxy.py` L917–919、L2170、L2336–2567 有结构化压缩、最小 yield、delete-only option；默认 delete-only=False（不可保证产生 splice 可匹配的 token 序列），210K 是应用侧压缩 watermark，不是 engine 的物理最大容量。D 日常代理 compaction 与 Metal KV splice 不应混淆。

### 7.2 为什么 Qwen4 不具备相同成立条件

即使某层没有 RoPE，删除过去输入也会改变后续 hidden：`h_t=f(x_t, h_{<t}, state)`；新序列的 K/V 不是旧 K/V 删除对应行就相等。对于 RoPE，重相位只能修复位置旋转，无法修复 K/V 所编码的旧因果上下文；有 QSA 的 index/top-k 可能变化；GDN 递推从删除边界开始每个 state 都依赖旧历史，PLE/conv 与滑窗在足够尾长之后只保证有限窗口的输入仍相同（上游 hidden 仍可能不同）。HC 多 stream、loop visit 的中间状态进一步放大偏差。由此：0-hole exact 不等于非零 hole exact；D 报告更低 KL 与速度只是近似复用的证据。删除后的文本语义变化也不能被模型状态继承成“无损”。

精确路径：只复用删除前最长公共前缀 LCP 及该边界 exact checkpoint，从首个不同 token 重放后缀；若旧状态存在可证明不依赖删除内容的块，才能进一步重用。E `PrefixCache` 已有 mark/grid restore 机制，优先使用，不改语义。

### 7.3 三臂设计（原生 Inkling 与 Qwen4 分开）

S0 fresh full prefill（已压缩后的 token 序列，金标），S1 LCP/最近前缀 checkpoint + exact suffix replay，S2 COW delete-only shadow（仅 Inkling 首轮；实验分支，explicit approximate 标记，不共享/落盘，不写入原状态）。Qwen4 先 CPU 对 qsa_ref/gdn_ref/model_ref 做非常小的玩具反例；如非零洞必然偏差，不再做 exact splice 声称。S3 可选 Qwen4 近似 variant，强制重建 QSA index/recurrent/PLE + replay tail 的成本核算；若必须重建全后缀，通常不会比 S1 快，维护复杂度没有必要。任何保留原递推状态的方案必须独立通过质量门；若失败永不进入生产，不用“相位已对”解释失败。

测试矩阵：hole=0/1/32/128/1024/8192/32768，单洞/多洞、跨页/跨 visit、首/中/尾、最后保存 1027/2048/4096/8192 tokens、8K/64K/128K/200K；插入/替换、非等 token、跨 salt、模型 revision 变化是拒绝负例；UTF-8 拼接可能改变 tokenizer 边界，要逐 ID 验证而不是字符 delete-only。比较每层/visit state checksum、QSA top-k recall（tie 单独报）、GDN state norm delta、logits KL、top1/2 margin、输出 SHA、needle 及 near-name/tool JSON、失败率；记录 compaction 后 TTFT p50/p95、copy bytes、峰值内存、每次节约与发生频率。不得把压缩质量和 KV 近似误差混为一谈（同一压缩文本 S0/S1/S2）。 非零 hole 新实验先构造对被删历史有可观测因果依赖的反例，0-hole oracle 要逐 visit/checkpoint + QSA/conv/draft schema 校验，而不止输出。只要否定 exact，不能靠某个 KL 阈值自动升级为生产；同压缩文本的 fresh oracle 永远独立。

生产采用门：只允许 S1 exact 或有严格语义证明的子状态复用，S0 对 S1 同复用算术路径 greedy/token 严格 parity。不满足 exact 只能标记 research-only，不能通过近似阈值变成默认。另设探索门：S2 在独立样本的 mean KL ≤0.005，p99≤0.03，近似名/工具/needle 不出现集中退化、配对任务成功率置信下界≥−2pp、TTFT至少快 2×，并且任务墙钟≥2%；这是建议预注册阈值，非已有基准；可用于判断是否保留研究，不授权生产。压缩事件少时 Amdahl：假设任务 300s、原 compaction 16.1s、发生一次，即使完全消除也只省 5.4%；普通 exact 热命中基线若只 200ms，再做 splice 未必值钱。

## 8. 专项 D5：混合精度 KV 与 200K 容量

D 0058 起支持 full BF16 / sliding FP8（8 full visits/40 sliding visits），0083 可单独设置 ring BF16（约额外 86 MB/slot）；v1.0.2/1.1 5090 B_ring 反过来保留 SWA BF16、full FP8。PRO6000 R/B_both all BF16。不是 attention-less cache，也不自动跨层共享索引。E 当前 Qwen4 QSA 使用 typed KV、FP8 路径，GDN/PLE 等固定状态不能当 full KV 缩成 4bit；E 源码 `lazy.rs` 明确要求 `ASTRAL_Q4_KV=fp8` trunk plan 与 verify row 上限，改变 KV 类型可能破坏已部署合批路径。台账 Q4-21 KV1 已有 K/V smem 共享；T44/Inkling 的全局 FP8 与 K18 多行也已做；Qwen4 低位 KV 与 200K 的若干臂曾 DEFERRED，不能同义重开。

设计按结构分类：1) QSA score/index 与 K/V 数据分开计量、保留 indexer/位置敏感层原精度；2) 最近 token/高频页保持现有 FP8 或精度尾，冷页候选低位仅存储，读取时解码，量化 scale 绑定 visit/page；3) 固定 GDN recurrent、PLE conv、MTP/DFlash ring 初期不量化；4) cross-loop 各 visit 的 KV 身份不同（禁止因为同一 weight layer 而去重）；5) 只读 host-spilled pages 先测试解码/PCIe 交换，不统一重写现有 cache ABI。候选压缩只在工作集而非容量上有收益才继续；以 K/V bytes/token、host→device bytes、QSA gather p95、TFLOPS/带宽及质量误差分解。

| 试验 | 控制 | 变体 | 门 |
|---|---|---|---|
| K0 原始 | FP8 baseline、R0 | 无 | 8/32/128/200K state byte ledger |
| K1 精度敏感度 | 同 token trace/visit | 单独换局部状态、index 或 KV | 仅定位误差，不改 production ABI |
| K2 冷页压缩 | 热/实际访问轨迹 | FP8 host vs INT4 / per-block scales + lossless metadata | 节省≥20%冷页空间，恢复 p95 不慢>5%，质量门 |
| K3 高精度尾 | FP8 全部 | 最后 128/512/2048 rows BF16或其他更高精度 | 质量证据足以弥补额外 VRAM；不为容量而声称提速 |
| K4 多 session | 1 主 +2 worker | D1 胜者叠加 K2 胜者 | 先分别过门，不一次加多个变量 |

### 8.0 复核逐项字节口径

[E config.rs L365–387](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/config.rs#L365-L387) 和 [memory.rs L289–311](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/memory.rs#L289-L311) 给出10层 QSA，2 KV heads，256维，FP8+4B scale；pool4 index 每块128 float。

| 204800 positions | bytes/token | 体积MiB |
|---|---:|---:|
| FP8 K/V payload |10240|2000|
| K/V scale |160|31.25|
| 已封存 FP32 pooled key |1280|250|
| 合计（不含 GDN/PLE、draft、raw/tail/scores 等）|11680|2281.25|

历史40MiB/4096是 pool 动态 K/V payload 口径而非全部KV字节。理想 INT4 payload 全换仅省1000MiB（metadata/scale/index及热尾另算），并非整个session减半。精度尾 FP8→BF16 不含旧 scale 的保守净差10080B/token；128/512/2048 rows约额外1.23/4.92/19.69MiB，实际还看scale/ABI/padding。当前 lazy.rs 受统一FP8布局约束，mixed-type 需独立 shadow ABI，host-only低位也不能冒充无损。D5 仅在真实容量/质量新证据出现时重开，优先复用此前 KVBit/BC5/KVarN 调研，不再新建同义课题。

### 8.1 实际容量模型（以台账实测而非猜模型参数）

[L KV-2 回执](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_kv2_20261222/README.md) 更正：每 4096 token 40 MiB、固定 408 MiB+快照 104 MiB。因此一个会话 `B(T)=512+40*ceil(T/4096)` MiB。该式为旧版本测得的 pool accounting，当前版本须逐组件实测校准，不代表整个模型或所有草稿设备分配。

| Session 组合（token 为十进制或明确值） | 池预算 MiB | 对 5120MiB 池的情况 |
|---|---:|---|
| 主 204800 | 2512 | 2608 余量（池内部） |
| 主204800 + 2×32768 | 2512 + 2×832 = 4176 | 余944 |
| 主204800 + 2×65536 | 2512 + 2×1152 = 4816 | 余304，增长准入很紧 |
| 主204800 + 2×90112 | 2512 + 2×1392 = 5296 | 超176，不宜三路全驻 |
| 主204800 + 2×204800 | 7536 | 超2416，需 host park / 冷页与 admission |
| 主204800 + 3×90112 | 6688 | 超1568 |

以上不包含额外生成增长、专用草稿 arena 或抓图 scratch 的重复分配；5120 池和 device global free 是两本账，不能相加。举例每 session headroom 2048 token 已可能占一个额外 40MiB block；若计划 8192 额外需 80MiB/stream。D1 理想共享一个完全同构的 32768 token 前缀，可对每个后续会话少 320MiB 页数据，2 个分支理论少640MiB，但固定 recurrent snapshot 512MiB/stream 不计入共享收益，实际共享受 whole-page、安全 visit、mask、salt 限制。现实公共工具前缀远小于32K 时收益更小。 按旧模型若每槽额外保留一组4Ki页面，主204800+双92160：固定1536、主及子动态3840、三槽增长120，总5496MiB，对5120缺376；双子共同4K的80MiB仍缺296，双20Ki理论400MiB才跨门，剩24MiB仍需动态预算。页共享增加预分配池内部的可用物理块，不等于 nvidia-smi free；BF16X 权重节省不能自动计入池扩容。

GPU 设备全局与池内准入两套账：设备 total 减 weights、GPU resident PLE、shared pool、draft、graphs/context、temp/transfer 与实际失败余量。参考 12-25 最低 free1691 MiB、12-24 1703MiB、KV3 1533MiB；冻结现有真实验收硬门，试验缓冲先单独测峰值，不并行开第二套生产。用户不要求固定留4GiB。Host 实际可用约62.5GiB，历史 pinned30GiB；示例30+12 OS/page cache+12 staging/service+4 trace/scratch+4.5 headroom=62.5GiB，必须实测 MemAvailable、locked pages、RSS 和 swap-in/out；禁止 drop cache 或无限 pinned。用户 PCIe Gen3×16 实测 pinned H2D约8.1GB/s：1GiB理论约133ms，一写一读按相同速率算约265ms（实际 D2H 需单测）；KV2实际恢复300–440ms不能用理论带宽替代。外部5090的38GiB pinned不照搬。

## 9. D6：草稿 FP8 和词表剪裁——先接受现有负结果

D 0087 `mini_dflash_load.zig`（patch L22600–22627）拆分 hotIds, per-tensor FP8 layers/ingest、NVFP4 draft head 与 FP8 TC attention。`mini_hotvocab32.zig` 覆盖约200,058 ID 的 bitmap（约24.4KiB，其中32,768 bits置位）（patch L26770）；按 token ID 映射，来源为 Basalt MIT `data/draft-vocab/inkling2-dflash2.txt`，`TF_INKLING2_DFLASH2_HOTVOCAB_32K=0` 退回 64K，作者报告 −50 MiB boot。它适配 Inkling 的 tokenizer 和 drafter，不能将 bitmap 用于 Qwen4。目标分布必须仍由未剪裁 target 验证。

用户已在 v3.0.422 64K（实际频率集合 65,569 IDs）/32K 进行对比：propose 1.58→1.00ms，64K 在 200K 多1轮，32K 多5轮抵消收益（07_tasks L3059–3069）；在 v3.0.507 已上线组合 q6，原 q8 留出接收 3.648→3.646，TC attention+DRAFT_FUSE+DRAFT_PAR 加六位 propose 中位 1.05→0.70ms。直接四位下降 1.2–1.5%，未实施；成本门控、block judge 关闭。12-28 5197轮/3001拒绝：76.5% 概率失配、16.8% 不在候选、6.7% 不在 64K 词表。大多数瓶颈不是 vocab 计算量；盲目裁 32K 会放大拒绝，不重做、不扩全局 shortlist（台账结论重训不扩表）。 2296候选内、505候选外、200词表外是离线拒绝原因分类，不等于都能通过改稿恢复，尤其随机采样固有拒绝；后续需真实 p/q、实际选择和归一化契约。

允许的新增假设：不同 Qwen4 selector codebook 在 host 与 device 的摆放可使空间/热路径分离；按任务语言/工具 schema 做一个离线条件 shortlist upper bound，不改变 target vocab，64K 为 fallback。如果动态名单需要上传/重排权重，成本纳入；禁止用当前答案频率构表，名单固定由训练 split 生成、holdout 不参与。优先复用 E `DraftVocabBuilder::finish`、`GpuDraft::set_vocab` 与已存在 remap、全/空表校验；位图是否更省只是 metadata（200K bits 约24.4KiB），不是 50MiB head 权重节省的主体。FP8 per-tensor vs q6 存储成本不一定更低：每参数 FP8=8-bit 不含 scale，q6=6-bit+元数据；只有 FP8 TC 对不同 shape 产生充分降低 proposal 关键路径或改善精度，才值得。 **新增硬约束：**[E draft.rs L803–835](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/draft.rs#L803-L835) split/hybrid head 明确检查 sp.rows==ids；缩/改名单可能改变 target Q8 热行精度（不是纯 draft 优化）。只有严格固定 target hot rows/precision/mapping，独立 draft-only selector view 仍能保持概率与映射合同，才允许四臂消融。否则维持64K，不破坏现有校验。

开门：先 CPU byte/replay 对 q6 baseline 测新特化的 traffic，能明确指出未测试过的 shape/编码或选择器布置，预期 ≥0.10ms/轮或额外空间 ≥128MiB 并改善并发准入；否则 HOLD。GPU 最小四臂 q6 baseline、q8 参考、FP8 方案、条件 shortlist（分别跑）；同 target、同 seed、同 checkpoint；报告接受数/轮、分布质量、词表外率、head bytes、proposal/verify 总成本、200K + 首尾压缩。gate：greedy parity、sampled 合同、propose+verify 每 token ≥2% 提升并不减任务成功率，至少保留 q6 回滚。不要再做仅权重大小或 accept-rate 单指标优化。

## 10. D7：推理强度、循环模型与停止条件

D 0055 两阶段 thinking wrap/warn，0069 两阶段 answer temp，0070 auto landing（0078 修不必要 answer_max cap），0079 `maybePromoteThink`（patch L229）根据 cue、diversity、draft acceptance/NLL、预算阶梯调整 `reasoning_effort=auto`；0081 `shouldKeepDecoded`（L24）和 first_forced_at，把强制生成的边界标记与缓存复用关联；0084 PGMD 与 answer-phase loop guard 默认谨慎。99.97% live auto/max prefix invariance 是模板+budget 的 token prefix 兼容，不是不同 loop count 的隐藏状态相同，更不是 99.97% KV 任意重用。

E 已在 Q4-21/服务预算上线，现有 force_close/emit_round 逻辑，重建独立的推理代理不符合用户当前方向。必要的差量：把预算级别请求元数据与 token template/cache identity 解耦（仅当 token IDs 完全相同），将 forced boundary / sampling regime / model plan 纳入 cache key；只允许 continuation 状态真相同才保持。用现有 raw call 解析、长输出无进展诊断、max_tokens clamp、任务级门做预算梯阶的离线仿真；无须搭建新的 Context Engine。预算/温度变化会影响生成分布，单列质量 experiment，不标 exact。

循环支线：E `session/looped.rs` 存在不同 pass/visit state 逻辑，[lazy.rs L89](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/lazy.rs#L89) 限 trunk；必须区分 Qwen4-35B-A3B base（无任意 R 切换的语义保证）与 loop adapter、Inkling。L [C32 整题回执](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/c32_whole_question_20261228/README.md)：原生 R2、R2+C32、R3 正常思考48题 0/7/48，对应940/442/143秒；直接作答144题 0/2/135，对应222/138/86秒。R2 token/s 198 vs R3 147 并不提高任务完成；C32 关闭，不做草稿适配/新训练。4096上限正常思考截断分别45/48、18/48、0/48；940/442/143s为48个开发题各臂总计时间，不是单题/均值；直接作答144题另计，未做同深度等成本对照，不证明所有跨深度迁移都无效。先前短输出 KL 的高闭合不能推翻此次整题负结果。

仅保留循环状态协议研究：`CacheIdentity={model,weights,quant,tokenizer,template,loop_plan,visit,pass,state_schema,precision,salt,position}`，KV state 不能以权重 layer ID 替代 visit ID；pass 切换若不等价，则从 exact boundary 重放；shadow 对比 full depth 小型 fixture，不试图提高 R2 通过率。若出现新的原生动态循环模型/训练方式且用户指示再开独立专题；本期不重开已结案的 C32。

## 11. 实验计划（按台账既有合同，不另造重复任务 ID）

本文 D0–D8（含新增 D0c、D2Xa/b/c） 为方案局部标记，正式立项时挂到原 Q4-24/26、KV-1/2/3、T56/LP-5、L1/L3/V3/Q4-21、T44/K18、LQ/R17 的已有 task item，关联所有 close reason。状态只用台账合同中的 NOT_RUN/RUNNING/PASS/FAIL/BLOCKED/NO_BENEFIT/DEFERRED；本文的 NO_GO/HOLD 是文字裁决，不创建额外状态。

| ID | 依赖 | 控制/变体 | 资源 | 主要 gate | 当前判定 |
|---|---|---|---|---|---|
| D0a | 无 | 锁版本、preset、草稿、模型 hash，现有回执复算 | CPU | 证据身份完整，v2 冻结前不部署 | NOT_RUN |
| D0b | D0a | 52f00d6 vs 37de801，ABBA、现有 776 轨迹与任务 V2 | GPU 需独立授权 | 已有 12-28 replay，只补未做的同口径任务门；不重复现有测量 | DEFERRED |
| D0c | D0a | plain Graph事务恢复，begin/body/end失败注入，lazy对照 | CPU优先 | flags/state/RNG/commit一致、无泄漏/吞错；不以速度门拒绝真bug | NOT_RUN |
| D1a | D0a | 原Q4-26 vs anchor、host去重与device co-resident page census三路单列 | CPU | 真实独立容量/淘汰/准入证据，故障模拟与实际共同页完整 | NOT_RUN |
| D1b | D1a host容量证据 | Host-only immutable块计数/淘汰隔离 | CPU + 必要GPU shadow | physical/logical bytes与restore不混同，host容量收益、错误隔离 | DEFERRED |
| D1c | D1a device共驻留压力证据（不依赖D1b H2D收益） | GPU只读完整QSA K/V VMM alias+COW | CPU simulator→授权GPU | 页真实省量跨准入/减少重算，完整状态、无泄漏与性能非劣 | DEFERRED |
| D2a | 已有v526 profile + 本次源码复审 | 2062轮 trace DAG 与实际已有fuse | CPU已核 | 最易合并两核合计0.045ms不足门槛；待新源证据，不重跑V2/V3 | NO_BENEFIT（现候选） |
| D2b | D2a | QSA index+consumer 联合提交 vs 当前 fused 路径 | GPU | weighted ≥0.10ms；端到端≥1.5%；exact | DEFERRED |
| D2Xa | D0a | BF16X实际HC全扫描及位级回环 | CPU | 完整字节与escape分布，≥128MiB且容量转折机会或独立热点≥0.10ms；已有5矩阵抽样仅先导 | NOT_RUN |
| D2Xb | D2Xa GO | 原BF16 vs fused BF16X load+同算术，width1/4/8 | 授权GPU | sm89真实SASS/计时、无bit改变、净收益门 | DEFERRED |
| D2Xc | D2Xb GO | 原HC vs allowlist编码HC，8K..200K replay | 授权GPU | 整轮净≥0.10ms或实际容量准入，完整质量及峰值 | DEFERRED |
| D3a | D0a | LP-5c full-prompt replay、current T3、oracle 只做上限 | CPU | held-out 模型时间可实现≥3%，全量成本 | NOT_RUN |
| D3b | D3a | suffix-gate/单独 MTP 候选 | GPU | 目标采样等价、≤8 rows、≥3% token time 与任务≥2% | DEFERRED |
| D4a | D0a | 0-hole 和 GDN/QSA 反例 | CPU | exact state 与近似单列 | NOT_RUN |
| D4b | D4a | Inkling S0/S1/S2 | GPU/Mac 可分别执行 | 研究门；不得部署 Qwen4 approximate | DEFERRED |
| D5a | D0a | 当前 typed KV byte accounting / 敏感度 | CPU | 证明新的量化或页分类假设 | NOT_RUN |
| D5b | D5a | K2/K3 小样 stress | GPU | 质量、容量和关键路径实际收益 | DEFERRED |
| D6 | D0a+新证据 | FP8 / 条件 shortlist 对 q6 | CPU优先 | 未满足重开门不跑 | DEFERRED |
| D7 | D0a | budget metadata & exact cache identity | CPU | 无新模型/数据不重启 C32 | DEFERRED |
| D8 | 至少一个胜者 | all winners incremental integration | GPU | 当前预设+每个赢家依次 A/B；累计质量对 R0 | DEFERRED |

### 11.1 统一测试矩阵

- 输入：8,192 / 32,768 / 65,536 / 131,072 / 204,800 tokens；冷、热完全相同 prefix、工具系统 prompt 共享、相差1 token、超长拒绝；固定输出512（性能微基准），另测真实 EOS/tool/stop（业务）；生成长度 1/128/512/4096 或冻结任务真正输出。
- 单会话 no draft/plain greedy、原有 spec greedy、固定 seed sampled（真实 temp=1/top_p=.95/top_k=20 按 preset，显式参数优先），语法约束/工具 JSON 负控制；每臂同 tokenizer、模型 hash、容量、输入、采样、工具、deadline。
- 并发：C=1/2/3/4；主 200K＋后台 8K、32K、64K、90K（超池时应拒绝/停放，不能 OOM）；相同父前缀和 disjoint 两组；完全重叠与真实异步任务切换分别报。主会话最慢轮、TTFT/ITL p95/p99、后台完成时刻、aggregate throughput、成功任务/GPU 小时分开。
- Seed 至少 5（已有冻结 seed 优先）；每格先热身后 ABBA 或随机平衡顺序，至少三组独立 repetition；任务按 case 聚类 paired bootstrap，避免把同一题几千 token 当独立样本；报告中位/尾部、效应和 CI。两个修正轮的停止规则不放宽。以固定生成基准解释机制，以真实任务作采用门。出现进程 crash/请求异常/超时，不删除样本。

### 11.2 通用质量门

| 层 | Exact 声称 | Approx/行为改变（仅实验） |
|---|---|---|
| G0 | cargo fmt/clippy/test、既有完整 CUDA selftest 全过；失败即停 | 同左 |
| G1 | same model+tokens+算术合同下逐轮 logits/状态/commit、greedy token checksum 全一致；有意变更归约顺序要改归类 | 预注册 max error/KL、分位数与置信区间，不能只报 mean；单独记录 R0/candidate 对照 |
| G2 | 固定 seed 同 RNG 合同逐 token；或形式证明的 target distribution parity + 玩具概率穷举 | 同 target sampler 的语义不被破坏；预算/量化导致输出变化明确说明 |
| G3 | 8K..200K needle、near-name、中文、工具 schema、stop/EOS/cancel、context overflow、multi-session exact path 隔离 | paired 质量非劣；建议下界−2pp，现有更严格门优先；不足够样本判定不充分而非 PASS |
| G4 | 原始任务 V2 冻结、真实 Pi/Codex 102 replay、taskbench 现有 165（历史题集 v1 有缺陷只作辅助），success per wall hour | 与 R0 累计质量对比，F2 near-name 必须重点、按类别分层；不得以总分掩盖严重集中退化 |
| G5 | device free≥既有硬门，建议实验≥1024MiB；host/RSS/pin budget；OOM/crash/double-free/泄漏=0 | 同左 |
| G6 | 主流 ITL、TTFT 与长尾门；单流回退≤1%，任何功能失败回滚 | 同左，至少一个实用指标达到各专题预注册阈值 |

质量口径注意：KV3 历史合批与单独跑末位差异且聚合真实 replay 仅 1.108/1.305×（原门 1.2/1.4），并非所有门严格达到；报告时保留其偏差和不同 overlap，不能以理想完全重叠替换。如果新 variant 改变浮点求和顺序，不得用 token 级少量测试直接宣称 bitwise。12-28 profiler double-free 要复现/隔离，未定位之前不运行压力型图重用方案。 D0c CPU故障注入可先独立执行；不得将 nsys double-free 归因于 recording 的提前退出（没有复现因果关系）。Graph unknown capture 状态 fail closed，不盲 retry；旧有效 lazy graph 仍可能继续重放。

### 11.3 任务级指标与收益计算

`S = passed_tasks / all_planned_tasks`，`effective_throughput = passed_tasks / total_wall_time`，对失败按 deadline D 计 `L_D = mean(T if valid_success and T≤D else D)`（提前失败仍为 D）；保存实际资源消耗、工具墙钟、模型占用、等待、预填、草稿、verify、恢复、SSE 与独立验收。采用台账 v3.0.518 taskbench 体系，不另建一套泡沫分数。旧回执已发现 v2 candidates 的错误参考解，需完成外部审题与冻结，不允许在见到候选成绩后替换题。性能收益以置信区间和独立重复证明；对 exact 变体允许先小 GPU 再扩大任务集，对近似 variant 不可用小集作为部署准入。

## 12. 实施、工具与回滚（明确不执行）

1. 静态阶段：在独立 checkout 使用锁定 commit，不 reset 现有生产目录；核对 upstream LICENSE 与 NOTICE。将实验标记、二进制 hash、预设 hash、模型/drafter hash、输入 manifest、命令、运行环境、原始日志、对照与先验阈值写进 task 条目。只生成 CPU mock/replay，不运行 GPU。
2. 选择实验：先 D0a、D0c、D2Xa 与 D1a 的 CPU 路径。D2a 仅复核现有回执；D3a、D4a、D5a 已有新证据时才打开。仅满足 CPU gate 的两个优先项进入 GPU。GPU 实验窗口必须另获用户授权，按 `ledger/AGENTS.md` 合同：不动 driver、不用 root、安装构建前后 `tools/driver_guard.sh check`，变化立即停止；不擅自 stop/start、不改 systemd、预设、功耗、时钟、日志或生产模型目录。禁止使用旧 lab_window.sh（当前合同说明不适用）。若 GPU 单卡与服务冲突则保持待验证，不抢资源。
3. 代码实现：新增独立 experiment branch（这里只是计划），保留当前 main 与 archive tag；默认 off、明确读开关、启动前验证。每个 commit 一个可归因变体；TDD 先在旧逻辑触发 bug 再修；回归用已有 test harness、CI 的 SM89 目标和 driver guard。不能把未经许可的 D 原创 hunk 直接复制入 E。候选标志名称仅建议 `ASTRAL_Q4_PAGE_SHARE_EXP`、`ASTRAL_Q4_ANCHOR_PIN_EXP`、`ASTRAL_Q4_QSA_FUSE2_EXP`、`ASTRAL_Q4_LOOKUP_POLICY_EXP`，不声称当前存在。D3/D4/D5 有独立 schema version。
4. 失败处理：超内存/未完成 DMA/lookup miss/CRC/identity mismatch 均 fail closed → 旧 exact prefix restore 或 cold prefill；清理新增临时对象，旧快照在成功前必须保留；图捕获失败释放候选 exec 后 eager 或旧 graph，不能在 stream capture 连接失败后继续使用不明状态。对 UAF/double free，保全原始日志（隐私保护），修复后重测，不做自动重试掩盖。
5. 回滚：未部署时直接关闭 experimental flags 或弃实验二进制；不需要修改生产目录。未来如另有部署授权，预先备好已验旧 binary/preset/model/草稿校验、旧 cache schema。热切换不能共享不兼容 KV；新进程启动失败恢复旧完整版本，不只回滚单个配置；使用隔离的实验 endpoint 做 health、/v1/responses、stream cancel、工具调用、200K、host park 检查。历史生产台账最后上线版本 52f00d6 需核实现场；不推断当前在线状态。
6. Merge/adopt 规则：先单独验证赢家，然后依次叠加重新测；如果集成收益小于单项或质量变差逐项撤回；纯性能变体每成功任务收益不足 2%且控制复杂度高时归档 NO_BENEFIT；D0c 已证明的可靠性修复、D1c/D2X 实际容量准入改善单设合同，不因稳态提速为零而拒绝，不将近似/试验型开关加入默认 preset。产出回执路径建议 `ledger/tools/q4/results/q4_dunno_delta_YYYYMMDD/`，但本次不编辑该仓库。

### 12.1 建议四阶段排期（时间为规划参考，非自动执行）

- 第一轮 CPU：D0a + D0c；D2Xa 全量权重扫描与 D1a 真实共页 census 并行；把此前已有结案写入去重清单。
- 第二轮 CPU：D2a 已关闭当前低风险合并候选；未来仅在新的 profile 证明未覆盖依赖时复查；D3a/D4a/D5a 仅在新证据触发时做，不抢当前主线资源。
- 获授权短 GPU 窗口：D2Xb/c（独立 BF16X CPU GO 后）、D1c（实际共页压力 GO 后），D2b 只有独立闭包证据时排序。每项单独 A/B，不同时改多个机制，每项至多两次证据驱动修正。
- 收尾：逐项 gate、累计质量对 R0 与当前模型、实际 peak 及回滚。保守看待速度：BF16X已知是CPU局部21.64%压缩，非GPU提速；D1容量、Graph可靠性，D2仅目标不是已证实收益；不能将外部数字线性相加。

## 13. 补丁逐项索引（按应用顺序，路径均锚定 D 的提交）

以下为逐补丁变更范围与迁移裁决；完整补丁可点开原文件复核。静态审计不等于逐 pull request 上机验证。0064 按官方 PATCH_ORDER 明确 omitted，不补做。0054–0061 基础栈、0062–0087 上层增量与 Metal 0001–0006 将分别标记。文件路径显示均为原补丁内相对路径。
| 编号 | 变更文件示例（非全部） | 作用和裁决 |
|---|---|---|
| [0054](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0054-shared-kv-stack-on-v35-think-guard.patch) | 29 个 diff 段；`zig/build/cuda.zig`、`zig/kernels/cuda/inkling2/attention.cu`、`zig/kernels/cuda/inkling2/ops.cu` | VMM + shared KV 基础：E 已有统一池、Host 分层；只评估页级共享。 |
| [0055](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0055-v6e-two-stage-think.patch) | 5 个 diff 段；`zig/src/core/engine_api.zig`、`zig/src/core/lane_stream.zig`、`zig/src/core/lanes/stream.zig` | 两阶段思考告警：改变生成语义；已有 thinking budget，D7 仅差量。 |
| [0056](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0056-v6f-kv-warn-logprobs.patch) | 9 个 diff 段；`zig/src/core/lane_host_ledger.zig`、`zig/src/families/inkling2/mini_backend.zig`、`zig/src/native/cuda_drafted.zig` | logprobs/警告：日志质量门；引擎已具 usage/采样，避免日志隐私问题。 |
| [0057](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0057-v6g-paged-host-kv-decode-snap-v2.patch) | 9 个 diff 段；`zig/src/core/lane_cache_queue.zig`、`zig/src/core/lane_job.zig`、`zig/src/core/lane_stream.zig` | host column 引用与 decode snapshot：D1 生命周期参考。 |
| [0058](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0058-v6h-mixed-kv-full-bf16.patch) | 3 个 diff 段；`zig/src/families/inkling2/mini_model.zig`、`zig/src/families/inkling2/mini_native.zig`、`zig/src/families/inkling2/mini_snap.zig` | full BF16 与 ring FP8 分拆：D5，非 Qwen4 相同结构。 |
| [0059](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0059-v6h-async-dma-hot-slot-kv.patch) | 6 个 diff 段；`zig/src/families/inkling2/mini_backend.zig`、`zig/src/families/inkling2/mini_host.zig`、`zig/src/families/inkling2/mini_model.zig` | async DMA/hot slot：E 已有后台 4MiB/轮，研究事件与锚点，不重跑。 |
| [0060](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0060-v6h-decode-graph-lru-and-sm120-zcap.patch) | 2 个 diff 段；`zig/src/families/inkling2/kernels.zig`、`zig/src/families/inkling2/mini_model.zig` | wide graph LRU/Zcap：容量与失败 fallback 思路，E 已有 graph/lazy。 |
| [0061](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0061-v6h-dflash2-sm120-cost-profiles.patch) | 3 个 diff 段；`zig/src/families/inkling2/mini_backend.zig`、`zig/src/families/inkling2/mini_dflash.zig`、`zig/src/families/inkling2/mini_native.zig` | DFlash2 cost table：不复制 SM120 profile；D3 重采 SM89。 |
| [0062](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0062-v6i-suffix-lookup-spec.patch) | 1 个 diff 段；`zig/src/families/inkling2/mini_dflash.zig` | suffixLookup hybrid：E 已有 Lookup；LP-5 负结果，D3。 |
| [0063](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0063-v6i-nvme-kv-cache.patch) | 6 个 diff 段；`zig/src/families/inkling2/inkling2.zig`、`zig/src/families/inkling2/mini_backend.zig`、`zig/src/families/inkling2/mini_disk.zig` | NVMe content-addressed KV：可选，用户本期 Host 优先；不重做。 |
| [0065](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0065-v6j-sm120-op-profiler.patch) | 5 个 diff 段；`zig/src/families/inkling2/inkling2.zig`、`zig/src/families/inkling2/mini_dflash.zig`、`zig/src/families/inkling2/mini_model.zig` | op profiler：事件计时会 bypass graph，须同时报正常 graph 关键路径。 |
| [0066](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0066-v6j-sm120-loop-gate-decode.patch) | 2 个 diff 段；`zig/kernels/cuda/inkling2/loop.cu`、`zig/src/families/inkling2/loop.zig` | loop gate 1warp：SM120 实测，0076 默认 off，不重开。 |
| [0067](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0067-v6j-sm120-auto-occupancy.patch) | 5 个 diff 段；`zig/kernels/cuda/inkling2/dflash.cu`、`zig/src/cuda/qmmf.zig`、`zig/src/families/inkling2/mini_dflash.zig` | occupancy/draft chunks：不能按 SMS≥96 单独选择硬件。 |
| [0068](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0068-v6j-prompt-rows-dynamic.patch) | 5 个 diff 段；`zig/src/families/inkling2/kernels.zig`、`zig/src/families/inkling2/mini_backend.zig`、`zig/src/families/inkling2/mini_model.zig` | dynamic prompt rows：E 已有 tmax 与 prefill split，12-28 分支关闭合入。 |
| [0069](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0069-v6j-two-phase-answer-temp.patch) | 3 个 diff 段；`zig/src/core/lanes/stream.zig`、`zig/src/families/inkling2/mini_backend.zig`、`zig/src/server/chat.zig` | answer temp：改变采样，现有采样基线不动。 |
| [0070](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0070-v6j-auto-think-landing.patch) | 1 个 diff 段；`zig/src/server/chat.zig` | auto landing reserve：D7，注意 0078 修正。 |
| [0071](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0071-v6k-sm120-sliding-attn-decode.patch) | 2 个 diff 段；`zig/kernels/cuda/inkling2/attention.cu`、`zig/src/families/inkling2/kernels.zig` | SWA 专用 decode：Inkling 路径；不是 QSA indexer。 |
| [0072](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0072-v6k-suffix-depth-and-nvme-pread.patch) | 5 个 diff 段；`zig/src/families/inkling2/mini_backend.zig`、`zig/src/families/inkling2/mini_dflash.zig`、`zig/src/families/inkling2/mini_disk.zig` | suffix depth + multithread pread：E cap7 含 anchor，不复制 11/15 草稿。 |
| [0073](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0073-v6l-sm120-moe-decode.patch) | 7 个 diff 段；`zig/kernels/cuda/inkling2/ops.cu`、`zig/kernels/cuda/moe_glue.cu`、`zig/kernels/cuda/nvfp4_experts.cu` | MoE decode V2：0076 默认关闭；V3 既有负结果。 |
| [0074](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0074-v6l-sm120-norm-qkv-conv.patch) | 8 个 diff 段；`zig/kernels/cuda/inkling2/attention.cu`、`zig/kernels/cuda/inkling2/ops.cu`、`zig/kernels/cuda/qmmf.cu` | norm/QKV/conv fusion：E GDN/IDX/ATTN FUSE 已上线，D2 只找剩余小核。 |
| [0075](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0075-v6l-fix-graph-not-permitted.patch) | 2 个 diff 段；`zig/src/families/inkling2/mini_dflash.zig`、`zig/src/families/inkling2/mini_model.zig` | graph capture refusal -> evict/eager：通用可靠性参考。 |
| [0076](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0076-v6m-moe-glue-and-defaults.patch) | 6 个 diff 段；`zig/kernels/cuda/nvfp4_experts.cu`、`zig/src/cuda/experts.zig`、`zig/src/cuda/moe_glue.zig` | MoE glue、RingWS cp.async：默认关/负结果，E 维持 V3 停线。 |
| [0077](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0077-v6n-clean-defaults-and-oproj.patch) | 4 个 diff 段；`zig/kernels/cuda/inkling2/loop.cu`、`zig/src/cuda/moe_glue.zig`、`zig/src/families/inkling2/loop.zig` | combine、oproj：仅作已特化小核对照。 |
| [0078](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0078-v6o-fix-auto-answer-max.patch) | 1 个 diff 段；`zig/src/server/chat.zig` | 修正 answer_max 上限：服务协议回归，不再发明 budget。 |
| [0079](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0079-v6p-adaptive-effort-budget.patch) | 9 个 diff 段；`zig/src/core/engine_api.zig`、`zig/src/core/lane_stream.zig`、`zig/src/core/lanes/engine.zig` | adaptive effort ladder：不是动态 loop depth；D7。 |
| [0080](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0080-v6p-fix-stream-test-slice.patch) | 0 个 diff 段；特殊测试补丁格式 | 测试 slice 类型修复：非性能优化。 |
| [0081](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0081-v6p1-clean-auto-kv-and-nll.patch) | 5 个 diff 段；`zig/src/core/lane_cache_queue.zig`、`zig/src/core/lanes/engine.zig`、`zig/src/core/lanes/stream.zig` | auto KV/NLL/forced boundary：D7 cache identity。 |
| [0082](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0082-dunno-rebrand.patch) | 70 个 diff 段；`build.zig`、`packaging/grafana/tensorfold-engine.json`、`zig/build/cuda.zig` | 品牌/env bridge：非性能优化；E 已治理 versioned preset。 |
| [0083](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0083-exact-ring-bf16-and-fouroversix.patch) | 11 个 diff 段；`zig/kernels/cuda/nvfp4_experts.cu`、`zig/kernels/cuda/nvfp4_moe_v3.cuh`、`zig/kernels/cuda/nvfp4q.cuh` | ring BF16、fouroversix：D5 敏感度，后者作者弃用，不移植。 |
| [0084](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0084-pgmd-and-answer-loop-guard.patch) | 9 个 diff 段；`zig/kernels/cuda/sample.cu`、`zig/src/core/lanes/long_loop.zig`、`zig/src/core/lanes/long_loop_test.zig` | PGMD、answer loop guard：采样语义变化，独立质量门。 |
| [0085](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0085-v101-eviction-anchor-and-env-hygiene.patch) | 2 个 diff 段；`zig/src/core/lane_cache_queue.zig`、`zig/src/server/dunno_env.zig` | dual-fit same-turn anchor：D1 候选。 |
| [0086](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0086-v110-cuda-base-moe-override-and-gumbel-clamp.patch) | 25 个 diff 段；`zig/build/inkling2.zig`、`zig/kernels/cuda/inkling2/ops.cu`、`zig/kernels/cuda/sample.cu` | VMM shared prefix、BootPack、Gumbel clamp、top-k/eq4：D1/D3 correctness；top-k 默认 off，不改模型 routing。 |
| [0087](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch) | 112 个 diff 段；`LICENSES/basalt-MIT.txt`、`tools/pdl_early_loads.py`、`tools/test_pdl_early_loads.py` | SM120 opt-c41：逐文件看 D1/D2/D6；BF16X、FP8 W16、PDL、32K bitmap，不能整体移植。 |
| [m0001](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0001-dunno-metal-unified-v6p1-qwen4.patch) | 58 个 diff 段；`CHANGELOG.md`、`zig/build/inkling2_host.zig`、`zig/build/qwen4.zig` | Metal unified 基础（Inkling/Qwen4）：不同 backend 和硬件，仅状态语义作参考。 |
| [m0002](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0002-dunno-metal-rebrand.patch) | 101 个 diff 段；`build.zig`、`packaging/grafana/tensorfold-engine.json`、`zig/build/cuda.zig` | Metal 品牌/env：非性能。 |
| [m0003](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0003-dunno-v101-metal-speed-kv-safety.patch) | 48 个 diff 段；`zig/build/inkling2_host.zig`、`zig/inkling2_gpu_tokens_host.zig`、`zig/kernels/metal/inkling2/dflash2.metal` | MTP resume、GPU verify、delete-only splice、合批：D4 与 D3，不能将 89× 外推。 |
| [m0004](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0004-dunno-v102-qwen4-metal-chip-projection.patch) | 10 个 diff 段；`docs/environment.md`、`zig/src/core/weight_only_wide_metal_impl.zig`、`zig/src/families/qwen4/metal_gpu.zig` | 上游同步、chip-aware projection：Max/Pro scalar，Ultra wide；不能由 M5 推断 M1 Pro 性能。 |
| [m0005](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0005-dunno-v110-t127-metal-vtable-lifetime.patch) | 4 个 diff 段；`zig/build/inkling2_host.zig`、`zig/src/inkling2_v6p_metal_host_test.zig`、`zig/src/native/inkling2.zig` | snapshot vtable 静态生命周期修复：Rust owner/shelf 可借鉴故障 fixture。 |
| [m0006](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0006-dunno-v110-t128-idle-unload-vision-uaf.patch) | 10 个 diff 段；`docs/api.md`、`zig/src/server/control_tokens_http_test.zig`、`zig/src/server/idle_unload.zig` | idle-unload + vision/tokenize UAF 与 drain：E 纯文本路径仍需取消/生命周期负控制。 |

## 14. 关键证据导航及实施时的追加核查

- D [0087 L30380–30534](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L30380-L30534) VMM Page retain/release 与 zero page；[L30751–30911](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L30751-L30911) 共享页复制、sole-owner 原地提升 RW、partial rows 由 caller copy；[L31458–31508](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L31458-L31508) `rangeHeld`、`slotPagesPrivate`、`slotPagesMapped` 检查每个 plane 的页和权限。无法提供 RO mapping 的 driver 存在 writable-zero fallback，因此 E 独立实现需要显式写保护/禁止写共享页，不应默默假设权限由硬件保证。
- D [0087 L22600–22627](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L22600-L22627) 32K/64K ID 文件；[L26741–26785](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L26741-L26785) MIT attribution、bitmap；[L9697–9760](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L9697-L9760) FP8 w16/Tensor Core shape；[L1–150](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/0087-v110-inkling2-5090-opt-c41.patch#L1-L150) SASS/PDL checker。
- D [Metal 0003 L1032–1183](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0003-dunno-v101-metal-speed-kv-safety.patch#L1032-L1183) splice materialization 与失败 fallback；[L3127–3344](https://github.com/lotar/dunno-engine/blob/00379209b5710963666e3f4680123bc44a95e4b5/patches/metal/0003-dunno-v101-metal-speed-kv-safety.patch#L3127-L3344) native state copy 与测试、边界 1027。 [TM lane_cache_queue](https://github.com/ashhart/TensorFold/blob/40c4595f9/zig/src/core/lane_cache_queue.zig#L15-L117) 原始 queued cache already protects admitted prefix，D 双锚点保护专门处理同一轮的替换边界。
- E [memory.rs L33–52](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/memory.rs#L33-L52) 24564MiB、context reserve 512、free margin 1024、indexer score cap 32MiB；[L161–250](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/memory.rs#L161-L250) visit state count、MTP state、snapshot；[L289–311](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/memory.rs#L289-L311) QSA FP8 E4M3 per-position/head f32 scales 与 session state。预算试验要从这些函数输出逐项 actual bytes，区分历史池估算、reserved VMM VA、physical committed、allocator reserved 与 nvidia-smi peak。
- E [chat_cache.rs L31–221](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/chat_cache.rs#L31-L221) tokenizer LRU 与固定 stride prefix index，是 CPU tokenization 缓存，不等于 KV physical page 共享；D1 必须分别记录。E [draft_vocab.rs L11–140](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/draft_vocab.rs#L11-L140) 现有 corpus vocab builder、default65536、valid range；与 B 直接比较时注意 tokenizer 版本。
- L [07_tasks L3059–3069](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/docs/07_tasks.md#L3059-L3069) 32K/64K；[L3293–3299](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/docs/07_tasks.md#L3293-L3299)、[L3365–3377](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/docs/07_tasks.md#L3365-L3377) LP-5/LP-5b/cap7；[L3530–3539](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/docs/07_tasks.md#L3530-L3539) V2/V3/S4/P1/KV-1；[KV3](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/tools/q4/results/q4_kv3_20261222/README.md) 8-row merged verify、9–16 行结案、实际并发收益。
- L [CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/CHANGELOG.md) v3.0.505/507/517/518/522/526/527， [实验合同](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/AGENTS.md) 与 [任务清单](https://github.com/lkyprogramer/CodexGame/blob/a5bf823a335aa79f7391ac3831e08f0b2b67fedd/ledger/docs/07_tasks.md) 优先于本文建议阈值。若后续台账的新回执否定某项假设，则在立项时直接关闭该项，不用保留本文优先级。

### 最终决策

综合裁决：DUNNO 是消费卡/Inkling 工程参考而非生产替代。优先 D0c Graph 可靠性、D2Xa BF16X 全扫描、D1a 真实共页 census；D2a 只有真正未覆盖依赖闭包才重开 GPU；D3 保持 LP-5 既有停止门，D4限研究，D5/6/7不得复制已结案。以真实任务成功、质量、主会话 P95 与容量准入为采用依据。

### 附录：独立 BF16 位型回环 CPU 验证

下列是已执行的独立标量 oracle（不是上游 CUDA layout 兼容实现）；65536 种同值 BF16 bit-pattern tile、1000随机 span≤15、1000 escape span≥16 全过。仅作为算法及数字证明，不代表4090 kernel实测。

~~~python
import struct, random, collections
# Independent scalar reference; not a CUDA port and not binary-compatible with the upstream layout.
def encode(words):
    exps = [(w >> 7) & 255 for w in words]
    base = min(exps)
    if max(exps)-base > 15:
        return (None, struct.pack("<256H", *words))
    sm = bytes(((w>>8)&128)|(w&127) for w in words)
    deltas = bytes((exps[i]-base)|((exps[i+1]-base)<<4) for i in range(0,256,2))
    return (base, sm+deltas)
def decode(item):
    base, data = item
    if base is None:
        return list(struct.unpack("<256H", data))
    return [((data[i]&128)<<8)|(data[i]&127)|((base+((data[256+i//2]>>(4*(i%2)))&15))<<7) for i in range(256)]
r = random.Random(4090)
cases = collections.Counter()
for w in range(65536):
    words=[w]*256
    p=encode(words)
    assert decode(p)==words
    cases["all_bf16_bit_patterns"]+=1
for i in range(1000):
    base=r.randrange(241)
    words=[(r.randrange(2)<<15)|((base+r.randrange(16))<<7)|r.randrange(128) for _ in range(256)]
    p=encode(words)
    assert p[0] is not None and decode(p)==words
    cases["coded_span_le_15"]+=1
for i in range(1000):
    base=r.randrange(240)
    words=[(r.randrange(2)<<15)|((base+r.randrange(17))<<7)|r.randrange(128) for _ in range(256)]
    words[0]=base<<7
    words[1]=(base+16)<<7
    p=encode(words)
    assert p[0] is None and decode(p)==words
    cases["raw_escape_span_ge_16"]+=1
print("ROUNDTRIP", dict(cases))
n=1280; esc=33; original=512*n; packed=388*n+512*esc
print("observed_sample_bytes",original,packed,"reduction",1-packed/original)
print("projected_MiB",648*(1-packed/original),"absolute_upper",648*(1-388/512))
for k in [4,16,20,32,64]:
    print("prefix_KiTokens",k,"two_replicas_MiB",2*(k//4)*40)
~~~


**第二轮复核完成说明：** 本轮再次直接查询 DUNNO、E main、L 4090-report，三个 SHA 不变；两位 Astra 6.2 Max 最终均完成。Colab G4 的 RTX PRO 6000 Blackwell 96GB 不是 L4 Ada24GB 或 SM89 测试。D 静态 checker 60/60 对 sm80/sm90/sm120，不表示独立 SM89 编译与运行已通过。
