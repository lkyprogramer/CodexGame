# Inkling 4090 × gr8：独立融合研究与后续优化方案

> **版本：1.0｜日期：2026-11-30（北京时间）｜交付：源码核验、规划去重与可执行研究设计。**
> **执行 Agent**：按单个实验包实施，可使用 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans`。开始前读取届时最新的实验室 `AGENTS.md`、`STRATEGY.md`、`docs/07_tasks.md`。本文不替代这些文件，不自动创建任务或改变任务状态。
> **本次没有修改引擎、实验室或生产配置，没有运行 RTX 4090 实验。除明确标为已有证据的内容，所有新候选均为 NOT_RUN 或 DEFERRED。**

12 月 1 日的执行顺序与现场证据见[引擎优化评估](Inkling_4090_Engine_Optimization_Assessment_20261201.md)。另一份独立计划见[KV 独立探索计划](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md)。

**v3.0.56 核实（2026-12-01）。** §1 / §19.3 / §20 建议的首个原型 G8-01 已判 NO_BENEFIT（时间；导入 ≤ 0.65% 预填）。容量数字已由源码形状、A1 / A5 元数据与 T53 峰值复算，一致；唯一补充是 `attn_work` 默认路径只用 ≤ 3.05 MiB（§13.1 按 38.28 MiB 列出）。详见 [Lab 核实记录](inkling-4090-lab-v3.0/research/20261201/platform_eval.md) §6。

**目标**：在现有 Astral Rust/CUDA fork、单张 RTX 4090 和 Inkling 专用路线内，将 gr8 中可验证的机制转化为小范围、可归因、可停止的实验，提高完整任务的交付效率，或在同一 200K 工作范围内减少实际显存压力。

**架构**：保持当前 A1/R3 目标及既有验证器。先处理 DFlash2 的有限窗口上下文导入和独立临时缓冲，再按证据选择草稿压缩、已有 T57 的候选筛选、K13/K22 的分阶段计算表示、K18/K20 的注意力变体。改变目标权重的 EXLR8/循环感知量化另用资产身份，不能混入 A1 等价加速。

**技术栈**：现有 Rust workspace、CUDA C++/PTX SM89、CUDA Graph、FP16 SWA 与 FP8 global KV、A5 DFlash2/原生 DSpark、现有 Lab v3 运行器。

**设计依据**：第 1–7 节说明取舍和共同约束；第 8–16 节定义实验；第 17–20 节定义实施、验证、资源和交接。文内的“拟新增”路径、参数、接口是实施规格，不代表当前仓库已有这些能力。

## 目录

- [1. 重新研究后的结论](#1-重新研究后的结论)
- [2. 本轮固定的源码、资产与计划](#2-本轮固定的源码资产与计划)
- [3. 当前项目实际：哪些能力已经存在](#3-当前项目实际哪些能力已经存在)
- [4. 对上一轮 gr8 评估的具体修正](#4-对上一轮-gr8-评估的具体修正)
- [5. gr8 新近实现中真正可借鉴的部分](#5-gr8-新近实现中真正可借鉴的部分)
- [6. 与现有方案的逐项归属](#6-与现有方案的逐项归属)
- [7. 共同的内存、数值与成本合同](#7-共同的内存数值与成本合同)
- [8. G8-00：准备来源、归属和预算附件](#8-g8-00准备来源归属和预算附件)
- [9. G8-01：跳过 DFlash2 永远不可见的早期 context ingest](#9-g8-01跳过-dflash2-永远不可见的早期-context-ingest)
- [10. G8-02：独立缩小 DFlash2 导入临时缓冲](#10-g8-02独立缩小-dflash2-导入临时缓冲)
- [11. G8-03：压缩现有 A5 草稿，而不是重新引入一个草稿](#11-g8-03压缩现有-a5-草稿而不是重新引入一个草稿)
- [12. G8-04：将 Head2 作为 T57 的一个具体候选](#12-g8-04将-head2-作为-t57-的一个具体候选)
- [13. G8-05：具体生命周期与有界 prefill 转换](#13-g8-05具体生命周期与有界-prefill-转换)
- [14. G8-06：从 gr8 attention 中选择一个 SM89 对照](#14-g8-06从-gr8-attention-中选择一个-sm89-对照)
- [15. G8-07：循环感知量化与 EXLR8 格式研究](#15-g8-07循环感知量化与-exlr8-格式研究)
- [16. G8-08 与 KV：保留储备，不扩展当前范围](#16-g8-08-与-kv保留储备不扩展当前范围)
- [17. 后续实施的具体产物与最小改动范围](#17-后续实施的具体产物与最小改动范围)
- [18. 验证矩阵、计时与判定](#18-验证矩阵计时与判定)
- [19. 不影响当前计划的执行安排](#19-不影响当前计划的执行安排)
- [20. 可直接交给后续 Agent 的任务简报](#20-可直接交给后续-agent-的任务简报)
- [21. 来源索引](#21-来源索引)

## 全局约束

- 固定当前工程研究范围：**RTX 4090 24GB、约 64GB RAM、A1、R=3、单活跃会话、最长 200K 工作负载**。目标主要计算权重常驻 GPU。
- 保留现有 GPU 队列：**M1 有效筛选结束或有界结案 → T53 当前二进制重测 → T52 前置/LPW02**。本文的 GPU 实验只使用不冲突的独立窗口，不给 T53 增加必须重建引擎的前置条件。[P01] · [P02]
- 现有 T55、T57、K18/K20、K13/K22/K23、Prefix/KVX、PX 等保持原所有权；同一问题只保留一个任务入口。
- 保留原负结果、数值与停止门。T26/T27/T28、T34、K12/K14/K15、T47 等不因 gr8 的外部成绩自动重开。
- 不更换底座，不移植通用多租户服务器，不自行把 256K/512K/1M、多卡或磁盘 KV 池变成本期目标。
- 按既有合同使用窗口、驱动保护与原始证据记录；不改驱动、功耗、时钟或生产目录。本文不要求新增高权限工具。[P03]
- 所有上游与本项目代码锁定 SHA；二进制、模型、草稿、模板、数值配置另行绑定。源码 HEAD 不能冒充现场正在执行的产物。

## 审阅重点

1. DFlash2 尾窗下界是否来自本地实际 reader，是否覆盖 capacity 截断、固定 block=8、首个 anchor 和窗口回绕。
2. 优化草稿后目标输出相同，是否掩盖了草稿 KV/提案损坏、接受率下降或额外废算。
3. 共享缓冲是否覆盖了 CUDA Graph、跨流异步操作和拒绝后继续所需的活跃状态。
4. 文件体积、逻辑权重、稳态驻留与加载/图捕获峰值是否被混为同一指标。
5. 新格式或新精度是否保留目标身份、采样合同与可回退路径，是否把上游 5090 数字误当 4090 收益。

上述各项在实验包和第 18 节均有具体反例与验证责任。

---

## 1. 重新研究后的结论

**gr8 最适合成为当前引擎的实现参考和对照样本。当前最有价值的增量，不是重做 DFlash2、FP8 KV 或 CUDA Graph，而是把已经接入的组件做得更省、更可测。**

本轮建议按以下顺序考虑，顺序指研究准备和条件选择，不改变现有 GPU 排期。

| 实验包 | 本轮补充的具体内容 | 与已有计划的关系 | 当前状态 |
|---|---|---|---|
| G8-00 | 固定来源、归属、字节预算和可比执行身份 | T53/T51 的附件，不另建测速体系 | 可做 CPU 准备；新产物 NOT_RUN |
| **G8-01** | DFlash2 冷 prefill 中，跳过永远不可见的早期整块 context ingest | T43 的实施增补；TensorFold/CIRU 已有相关线索，本次补本地精确合同 | **首个建议原型，NOT_RUN** |
| **G8-02** | 仅将 DFlash2 导入临时缓冲从 2048 行改为独立 512 行 | 不改变 target tmax；区别于通用 target arena | **容量候选，NOT_RUN** |
| **G8-03** | Q8/Q4 body × BF16/Q4 selector 的分离试验 | 草稿资产实验，保留 A1 和现有验证器；不是重新接入 DFlash2 | 离线先筛，GPU DEFERRED |
| G8-04 | 2-bit 全词表筛选、原目标 head 重评分的具体子候选 | **归已有 T57**，原 5%/3% 门保持 | 随 T57，不单独排期 |
| G8-05 | 指定缓冲的生命周期打包；有界 tile/expert 计算表示 | **归 K13/K22 及总方案 §8.2** | 有实际内存/计算需求再做 |
| G8-06 | gr8 新 attention 实现的同语义、同形状对照 | **归 K18/K20/K22/K23** | 等 T53 选定热点 |
| G8-07 | 固定字节的循环感知位宽对照、EXLR8 v2 编码 oracle | 接现有目标量化/T31 研究；不重开已结案 T39 | 条件性模型研究 |
| G8-08 | 固定 16 候选的离线序列选择、冷启动计划缓存 | 储备，只在收益对象成立时选择一项 | DEFERRED |

**先验证 G8-01 最合理。** 当前源码确实对每个 prompt chunk 调用 DFlash2 的上下文导入；该导入按 token 独立，而草稿实际只看有限历史。这里有完整代码依据，且首版可以不改目标权重、注意力算法、chunk 大小、采样或 verify。[E02] · [E04] · [E05]

但这不是已证实的巨大提速。它只省掉草稿准备成本，目标的 48 次 visit 和完整 prompt 前向仍然执行。最终收益由这部分工作在当前 TTFT 中的份额决定。

## 2. 本轮固定的源码、资产与计划

### 2.1 源码身份

| 对象 | 固定身份 | 北京时间及说明 |
|---|---|---|
| `lkyprogramer/inkling-4090-engine` main | `22aaababb46fd1619f4fefba6ba6746933f5f797` | 11-30 21:29:08；HEAD 是格式修正，不能视为新 GPU 测试 |
| `lkyprogramer/CodexGame` / `4090-report` | `b5e8b9584195946478d72d2bdb660eeb707f6166` | 11-30 21:27:53；Lab **v3.0.43** |
| `kindlingai/gr8` main | `8a6c3df7b539910335c14ff77de295faa6b0e39c` | 11-30 05:50:30；release 1.8.0 |
| gr8 旧 decode 基准 | `6b8748038bc74cd746c2f83075b0fbb6ba5aa99e` | 11-25，PR #615 |
| gr8 共享/流式 prefill | `2c221e984112e9f1081b4f5a9555600239072f19` | 11-27，PR #640 |
| EXLR8 通用格式说明 | `94f7b9e887f505b40afa16499cab475ad9ad99da` | 文档已经包含 v4；本次资产按 exlr8-v2 文件标签/pmcgx 解读，详见 §15.3 |

来源：[E00] · [P00] · [G00] · [G02] · [G03] · [Q01]。本轮核对了固定源码和归档证据，没有登录目标主机确认现场工作树、GPU 队列或二进制。

### 2.2 模型和草稿身份

| 资产 | 固定 revision | 使用边界 |
|---|---|---|
| 当前 A1 GGUF | 以 Lab `docs/01_model.md` 和执行现场 SHA-256 为准 | 是本期固定目标；不能用 EXLR8 的质量数字代替 |
| A5 `incoai/Inkling-2-Mini-DFlash2` | `4f9088ea66c21f2b99ed657d1941c306b03e84d2` | 已接入引擎；本地转换为 Q8 body 等表示 |
| `kindlingai/inkling-2-mini-exlr8-k2-k3-k4` | `3037e66b3f01003ddf2c62b7e1d9469c59104609` | 多 bank、exlr8-v2 标签/pmcgx；本文上游 bit225/bit325 数字的身份 |
| 后发独立 `kindlingai/inkling-2-mini-exlr8-bit225` | `13a7cf934dfa21be1c3bc897c76a3bc967bee98f` | 不同 set，部分同名张量哈希不同，不能混用 KL/文件清单 |

`bit225` 是变体名称，不是唯一模型身份。多 bank 的 0.041282 KL 与后发独立版的 0.03658 KL 属不同发布；本文不把二者拼成一个更优“组合配置”。[Q02] · [Q03] · [Q04]

### 2.3 已读取并比对的既有方案

重点对照最新的 KV 独立方案、PDL/PTX 融合方案、最终综合方案、架构方向、任务质量、PR2、Last Kernel、CIRU、GN 数据搬运、词表压缩、DCA、量化上下文和 Mirage/TileLang/Basalt 文档，以及 Lab 中循环模型研究记录。[L01]–[L14]

去重范围是这些明确版本和固定仓库；不声称覆盖未归档的现场修改、所有历史聊天或私有实验。特别是旧量化稿里的扩容路线，服从 11-30 STRATEGY 的当前 200K 范围。[P01]

### 2.4 证据等级

- **源码事实**：固定 SHA 的实现、分配和调用关系。
- **已有实测**：仓库归档的特定二进制、资产、输入和参数；本次未复跑。
- **上游实测**：gr8 作者在指定硬件和配置上的数据。
- **静态推导**：由明确 shape、dtype、分配公式计算的字节或工作量。
- **待验证设计**：本报告的新增接口、实验、阈值和预期；没有自动 PASS。

## 3. 当前项目实际：哪些能力已经存在

### 3.1 已有机制与剩余问题

| 领域 | 当前实际 | 对本方案的约束 |
|---|---|---|
| 模型循环 | 24 物理层、48 visit；共享权重，按 visit 独立 KV/卷积 | 不跨 pass 合并状态 |
| 局部 KV | 40 个 FP16 SWA ring；默认每 ring 3072 行 | 不能简单改成窗口 1024 行 |
| 全局 KV | T44 已支持 FP8；每 row/head 有 FP32 scale | 不是“首次加 FP8”；上游 FP16 scale 布局不能直接替换 |
| 草稿 | DSpark/DFlash2 已接入，支持请求开始时选源 | 不重开接入任务；运行中换源仍有状态成本 |
| 数值 | T45 plain 单行与 verify 共用算术；T50 C1 随机采样已入源码 | 每个新实现仍须在候选内重验这些合同 |
| 注意力 | K18 四行共享 KV 等已合入 | warp 协作与 KV 复用并非本次新方向 |
| MoE/prefill | K19、DM-02、K13 step0 已进入基线 | 按实际 expert count 和当前 profile 继续 |
| 工作区 | 同一个 target `Scratch` 服务 prefill/plain/verify；已有局部 alias | 不按“每层一整份 scratch”计算现项目节省 |
| Graph | plain、各草稿、verify 已捕获图；prefill 默认 one-off 图 | 新内存/形状必须考虑图绑定和捕获成本 |
| Prefix | 服务每请求 reset，精确单会话追加已有计划 | 新草稿尾窗不替代 Prefix 状态合同 |
| 服务与任务 | T59/T60 已拥有协议、真实轨迹和闭环验收 | 不新建平行服务治理项目 |

代码：[E01]–[E09]；正式状态：[P02] · [P04]。

### 3.2 可报告的历史性能

| 证据 | 结果 | 必须保留的条件 |
|---|---|---|
| T50/G2 短服务请求 | plain / DSpark **150.5 / 209.1 tok/s**；TTFT p50 **68.5 / 68.7 ms** | release SHA-256 `060ebc51318a5049e7b0ca0f389da4c95dd04db0c61d3e68cde312a3f6e041db`；32 prompt × 5；固定生成量 |
| 历史 200K 长请求 | plain / DFlash2 / DSpark **84.2 / 181.0 / 139.0 tok/s** | `6ae0d2b` 对应产物；204800 输入、256 输出；两种草稿分别驻留；单文段 |
| 同组长请求显存 | DFlash2 **23566 MiB**；DSpark **24050 MiB** | 是历史峰值，不是最新 HEAD 当前可用显存 |
| T43 历史混合负载 | **257.6 tok/s** | `d586fec`，早于 T45 等变更；逐轮日志不完整，不能扩展逐桶结论 |

历史 192.5 tok/s 是另一组 64 输出 token 测量，不与 181.0 混用。旧通过“两次不同 prefill 的差”估计 decode 的数值已被纠正。最新 HEAD 的 CI 成功只说明其 format/host tests；当前完整 GPU 矩阵仍归 T53。[P01] · [P05] · [P06]

当前还有未合入的 top-p cutoff PR #1。它不是本文已采用的采样基线；若之后合入，重新绑定二进制/采样身份并沿原 T50 条件验证。[E10]

## 4. 对上一轮 gr8 评估的具体修正

| 先前容易形成的理解 | 本轮核查后的结论 |
|---|---|
| 279 MB 草稿可直接给现引擎省约 666 MB | 原 BF16 文件是 989975616 B；melded 文件是 278580720 B。当前 Astral 早已量化为 Q8，且运行布局不同，不能从原 BF16 文件推实际节省 |
| 共享 scratch 能在本项目也缩约 19 倍 | gr8 旧版逐虚拟层工作区、logits 和 TP1 冗余有特定问题；Astral 已共用 target Scratch，必须逐 buffer 证明剩余不重叠生命周期 |
| 5090 prefill 翻倍可归因于双缓冲 | 翻倍比较同时改了 chunk、转换表示、矩阵后端和工作区；同配置双槽相对单槽仅有约 3% 的上游局部数据，另多约 0.98 GiB |
| 128K 的 6257.5 可与 bit325 单槽直接相除 | 该双槽 128K 点是 **k2**；不是 bit325 同资产单变量对比 |
| 8/8 exact 说明新 prefill 和旧数值路径完全相同 | 主要是同配置 MTP7 对 MTP0 的贪心 token 检查；不能证明跨算法 logits 逐位或随机采样正确 |
| Head2 的 BF16 rescore 是全词表精确结果 | 只重算 shortlist 内的候选；直方图 cut bucket 还有 token-ID 选择规则，表外最大值可能漏失 |
| `bit225` 的“0 extra bytes”意味着比 k2 不增显存 | 指复用已发布 bank 或同字节 scale 更新等口径；bit225 实际 routed trellis 比 k2 多约 0.712 GiB |
| Ada 支持 FP8，所以可直接运行 MXFP8 内核 | 普通 FP8 MMA 和 Blackwell block-scale MMA 是不同指令合同 |
| GLM INT4 MLA 的 Hadamard 折叠可直接迁入 Inkling | 当前目标是 GQA、相对位置、sink、卷积、循环状态；没有同一个 MLA 吸收权重结构 |
| 研究 gr8 就应先建整引擎 sm89 移植分支 | 当前最小价值来自局部机制；整引擎移植会增加第二套格式、状态和服务维护负担 |

依据：[G01]–[G09] · [Q01]–[Q04] · [N01] · [N02]。上轮的主观打分不作为工程优先级证据，本轮用当前成本、内存与既有计划决定入口。

## 5. gr8 新近实现中真正可借鉴的部分

### 5.1 分清版本与实验

| 实现/提交 | 可确认的内容 | 不可据此断言 |
|---|---|---|
| #615，11-25 | Inkling DFlash、低位 head、混合位宽及旧 decode 基准 | 最新 HEAD 或 4090 的性能 |
| #640，11-27 | 共享 prefill 工作区、按层转换、单/双 slot | 任一子项单独贡献全部约 2× |
| #682/#684，11-28 | Inkling 量化 KV 与运行时改进、早期草稿导入跳过 | 旧 5090 基准已经用相同 KV dtype |
| #692/#693，11-29 | 新 prefill attention 与 grouped decode 候选 | 已有可迁移到 4090 的吞吐提升 |
| #695，11-29 | 尾窗导入切片、DFlash 新 kernel/多会话路径 | 单会话 Ada 可以照用 Blackwell 多会话收益 |

gr8 旧 5090 decode 是短 prompt、DFlash K7 的有效输出吞吐；例如代码 328.1 tok/s，不能与本项目 204800-token 输入下的 181.0 tok/s 相减。#640 的 bit325 冷 prefill 在 4K/128K 从约 5034/3032 提升到 10076/6057 tok/s，但改变了多项变量。[G01] · [G02] · [G03]

容量与冷 prefill sweep 也要分开：`65536 × 4` 的四会话池不意味着一个会话可同时输入 128K。旧容量示例的 28.75 GiB、后来约 0.9 GiB 的 graph 增量，都不能直接作为 Astral 的峰值预算。[G01] · [G03]

### 5.2 按阶段保存“继续计算需要的状态”

gr8 的 compact prefill 只在单 slot 连续 chunk 上启用：覆盖层临时缓冲前保存必要卷积尾巴、局部 KV 尾部；全局 KV 已进入其页面。小批 verify 另保留部分接受所需状态，compact commit 不接受任意接受掩码。[G04]

可借鉴的是逐个 reader 定义需要保留什么。不能把 prefill 的“最后几行足够”推广到 verify 回滚、target residual bank、循环消息或另一草稿的状态。

### 5.3 计算表示是有成本的临时产物

gr8 流式 MoE 转换发生在 GPU：压缩专家仍常驻 GPU，解码成适合该卡 Tensor Core 的表示，再计算。它不依靠 CPU/SSD 专家卸载。单槽由 `done → unpack → ready → GEMM → done` 形成完整事件链；双槽增加重叠机会，也增加内存和带宽争用。[G05]

当前 Astral 已有融合解包算术。候选必须击败“现有融合路径”，不能只击败一个人为很慢的全层解压基线。

### 5.4 草稿与目标分开优化

gr8 的 Head2、Q4 body 等主要改变提案；目标仍验证全部实际候选。这个边界适合本项目现有 T45/T50。其 fast preset 又可能独立开启目标 MXFP8 dense/head，应排除在首次草稿单变量试验之外。[G06] · [G07]

## 6. 与现有方案的逐项归属

| 方向 | 原归属或状态 | 本文只补什么 |
|---|---|---|
| DFlash2 接入、双草稿 | T43 已完成相应阶段 | 有限上下文导入、独立缓冲、草稿量化子实验 |
| 动态 k/草稿源/plain | T21 基础、T55 NOT_RUN | 成本定义需区分固定 B 草稿与实际 verify 行；不抄 GB10 系数 |
| 草稿 head shortlist | T57 NOT_RUN；T26 旧路线 NO_BENEFIT | gr8 Head2 的具体数据、近似召回和额外常驻预算 |
| target coda 裁剪 | T27 NO_BENEFIT | 不重开；DFlash2-only ingest 不改变 target 前向 |
| FP8 global / SWA ring | T44、现行实现 | 精确字节和生命周期约束 |
| 精确 Prefix、checkpoint、草稿恢复 | STRATEGY、KVX-01/02/03 | 尾窗优化仅提供一个受控草稿准备方式 |
| RoCoKV、跨遍候选、KV Replay | T61/R4/KVX 等条件门 | 不新增同类稀疏或共享实现 |
| KV4、扩容、RAM/SSD 池 | 旧稿研究；当前不排期 | 不借 gr8 成绩解除原门 |
| 多行/GQA attention | K18/K20 | 对特定 shape/存储布局比较一项 kernel |
| Prefill 算术/异步搬运 | K13/K22、DM 系列 | 有界转换与一组 gr8 实现细节 |
| phase scratch | 综合方案 §8.2 | 具体别名冲突和 DFlash2 的五个独立缓冲 |
| Depth residual/层内融合 | K23；K14/K15 原案结案 | 按 T53 的机会成本选择一个有界融合 |
| PTX/编译产物/图身份 | PX-00–05、T51 | 使用原产物身份和验证，不建新编译器 |
| 低位目标权重 | 既有 PTQ/T31/量化稿；T39 保持 NO_BENEFIT | 固定容量分配实验、v2/pmcgx oracle；不插队实现完整 EXLR8 |
| Host embedding | K16 | 保留条件容量项，不重复计算其收益 |
| 任务/协议/停止/取消 | T59/T60、PR2/质量补充 | 采用门复用，候选负责自己的状态反例 |
| 动态深度、LPW、自蒸馏 | M1/T35/T52/T58 及独立稿 | 不与草稿压缩混成同一个实验 |

这里的 G8 编号是本文件中的实验包索引，不是替代 Lab 的新 T/K 任务系统。[P01] · [P02] · [L01] · [L02] · [L03] · [L06] · [L08]

## 7. 共同的内存、数值与成本合同

### 7.1 当前 200K 的真实计量单位

以下为 `tmax=2048`、capacity=205824、R3 的静态分配推导，不是当前 GPU 峰值。[E02] · [E03] · [E04] · [E05]

| 项目 | 字节或 MiB | 解释 |
|---|---:|---|
| Global KV8 每 token | `8×2×(8×128+8×4)=16896 B` | **16.5 KiB**，包含 FP32 scales |
| Global KV8，204800 token | 3300 MiB = 3.22265625 GiB | 逻辑长度对应数据 |
| Global KV8，205824 capacity | 3316.5 MiB | 实际容量对应数据 |
| 40 个 SWA ring | 480 MiB | `40×3072×2×8×128×2` |
| Target conv | 3.65625 MiB | 按 48 visit 保存 |
| Target Scratch 固定形状数组 | 约 1099.983 MiB | 不含动态 kdyn/vdyn、可选诊断与 allocator/driver 开销；不是全部可回收 |
| Gemv split workspace | 16 MiB | 上一行之外 |
| 每个 Spec 的四路目标特征 | 72 MiB | `[4,2048,2304]` F32 |
| k7 target verify conv history | 9.75 MiB/Spec | 拒绝后继续依赖 |
| DFlash2 五个 context 导入缓冲 | 176.3125 MiB | G8-02 的具体对象 |
| 当前 DFlash2 逻辑权重 | 618.532 MiB | 含重复 K/V 矩阵；不含共享 target head、KV/工作区/图 |

上述表不能直接与权重文件大小相加推“剩余显存”，因为加载器可持有不同表示，Graph/allocator 的峰值随实际运行变化。历史硬件总量记录为 24564 MiB；对历史 DFlash2 峰值 23566 MiB，差值是 998 MiB，但它仅是**那一次测量的差**，不是新候选可消费的保证。[P01] · [P07]

### 7.2 单层转换为何先做有界版本

Mini 的一物理层专家量为：

\[
128\times3\times2304\times1152=1,019,215,872\text{ 个权重值}.
\]

| 临时表示 | 单层数据预算 | 结论 |
|---|---:|---|
| BF16 | 1944 MiB = 1.8984375 GiB | 当前 200K 不应默认添加 |
| 普通 FP8 数据，不含 scales | 972 MiB | 已接近历史余量，真实编码还需尺度/临时状态 |
| gr8 MXFP8 含每 32 值 1 B scale | 约 1002.375 MiB = 0.979 GiB | Blackwell 专用表示，单槽也不是免费 |
| 8 experts 的 BF16 数据 | 121.5 MiB | 有界候选的一个预算示例，不代表最优分组 |
| 8 experts 的 FP8 数据，不含 scales | 60.75 MiB | 数值及分派成本另测 |

全层 BF16 双缓冲约 3.797 GiB。它与本项目的当前 200K 工作负载不匹配。优先考察不复制权重或仅使用一个小 tile/expert staging 区的实现；先证明串行转换加 GEMM 已胜过原路径，再考虑重叠。[G05]

### 7.3 沿用现有数值分类

| 合同 | 本文实例 | 判定要求 |
|---|---|---|
| N0 | 跳过永不读取的草稿导入、等价数据重排 | 目标及所有后续可读状态相同；被证明永久死掉的缓冲字节可不同 |
| N1 | 新归约、FP8 激活、改变计算精度 | 对旧版的数值/质量门；候选内部重新建立 T45 |
| N2 | 新 target 量化资产、scale 微调、拓扑/深度改变 | 独立权重和任务质量/成本比较，不能叫 A1 无损加速 |
| P | 固定 A1 目标下改变 draft body/selector/head | 明确目标 p、C1 RNG 和验证/提交；同 seed 输出验收与草稿接受变化分别报告 |

草稿量化改变提案，不必然改变目标输出；前提是目标 row 数值、随机数、接受与状态合同全部成立。不能用一组 greedy token 相同证明 C1/top-p 全域正确，也不能因为提案改了就把它称作 target 新模型。

### 7.4 成本必须按实际交付计算

对固定 k 和请求桶，记录：

\[
C=\frac{T_{draft}+T_{verify}+T_{commit}+T_{host}+T_{other}}{N_{delivered}}.
\]

各项须是互斥阶段，other 只容纳尚未计入的必要成本；废算是已计入 draft/verify 等阶段的子量标签，不再额外相加。跨流重叠区间按墙钟并集统计，不重复相加。`N_delivered` 是实际交付、未超 stop/length 的 token；生成了但丢弃的候选不计产出。微基准可另报 emitted/accepted，但要保留定义差异。

当只改草稿，设 `r_T=T_new/T_base`、`r_N=N_new/N_base`，只有 `r_T < r_N` 才降低每产出 token 成本。例如轮耗时减少 10%、产出减少 15%，仍是退化。这个例子是算术说明，不是项目测量。

gr8 当前 DFlash2 固定 B=8、head 可算满 7 个候选；自适应 k 主要改变目标 verify 宽度。不能把时间模型写成 `draft_time ∝ k`，更不能抄其 GB10 六参数成本值到 4090。[G08]

## 8. G8-00：准备来源、归属和预算附件

**目标**：把本文件中的候选接到现有证据，不为了研究新建另一套性能框架。

**拟新增位置**：Lab `research/gr8/20261130/` 下的 `sources.json`、`ownership.csv`、`memory.csv`、`decisions.md`。这些文件尚未创建到用户仓库。

**输入**：本报告的固定来源；届时现行 SSOT；T53 已计划采集的二进制身份、shape、时段和原始结果。

**输出**：每个候选的唯一 owner、依赖、状态、可用证据、仍缺字段和停止理由。

- [ ] 再核对当前 HEAD/SSOT；有新提交时只对相关差异补审，保留本文件的原快照。
- [ ] 记录 `engine_sha`、`binary_sha256`、`kernel/module hash`、A1/A5 本地哈希、tokenizer/template、KV/loop/tmax/k、目标及草稿精度。
- [ ] 直接复用 T53/T51/PX 的现有字段；没有的字段以附件扩充，不能把补齐本文附件变成 T53 的阻塞。
- [ ] 按逻辑权重、workspace、KV、图和峰值阶段拆分字节；为新增缓存登记“释放哪一项、供哪一项使用”。同一份余量不能重复分配给两个候选。
- [ ] 在 `decisions.md` 中将 G8-04/05/06 映射到原 T/K 项；G8-01/02/03 先作为研究子实验，不自动改正式任务表。
- [ ] 任何来源只有外部速度而没有本地成本或可操作机制时，标为 DEFERRED。

**完成判据**：后续 Agent 能明确回答“改哪个文件、相对哪个二进制、保持什么合同、由哪个原任务裁决”。这是一份证据准备成果，不是 GPU PASS。

## 9. G8-01：跳过 DFlash2 永远不可见的早期 context ingest

### 9.1 问题与代码入口

当前 `Session::prefill()` 每个 chunk 都执行：

1. 完整 target `forward`，同时采集四路特征。
2. 构造 `MmaWork`，上传草稿导入描述。
3. 捕获、执行并同步 `sp.store_ctx`。

`Spec::store_ctx` 在 DFlash2 分支调用 `Df2::store_ctx`。后者为每个 token 做 `gather4 → quant → fc → RMSNorm → 五层各自的 K/V projection → K norm/RoPE → ring 写入`。[E02] · [E04] · [E05]

Lab 已记录 TensorFold 的尾窗导入直接先例；CIRU 文档也登记了窗口外局部 context KV 裁剪线索。本文的新增价值在于对照 Astral 实际 reader、容量、图捕获和冷请求合同，并非声称首次发现这一方向。[P08] · [L08]

**关键事实**：这里不是将 prompt 顺序跑过五层草稿 Transformer。每层的 context K/V 都独立从同一行 target features 产生。五层 attention/动态卷积属于随后 `Df2::draft` 对当前 anchor+mask block 的前向。因此 context ingest 不需要五倍窗口预热，也没有该路径的跨 token 卷积 halo。[E04] · [E06] · [G06]

### 9.2 首版范围必须足够窄

首版只覆盖：

- 请求刚 reset，单活跃 A5 DFlash2；在 prompt 结束之后才首次起草。
- 目标仍完整执行每个 chunk、每层和每遍；目标 chunk、tmax、KV、卷积、四路 tap 采集全部保留。
- 只省略已证明无未来 reader 的**整个 context ingest 图**，跨越边界的 chunk 仍整块执行。
- 保留原有 verify、接受、conv commit、下一轮 draft 逻辑。
- DSpark、活动中换草稿、Prefix restore/append 首版都走原路径。

冷启动资格应在 spec_begin 完成选源后、spec_begin_as_is 确认起始位置为 0 时决定，以私有 prefill 模式参数下传。通用 Session::prefill 保持原行为，避免仅凭 pos=0 和加载了 DF2 就改变 speculative:false 的驻留草稿对照。

gr8 自己的初始 early-chunk 优化也保留 target/tap 计算。本方案先采用这一最容易归因的范围；省略 tap 复制或 final norm 是后续独立变体。[G09]

### 9.3 必须使用本地 reader 的下界

定义：

- P：完成本次 prompt 后，第一个 DFlash2 block anchor 的**绝对位置**，冷请求时等于 prompt token 数。
- B：草稿实际计算 block 大小，A5 当前为 8；不是本轮请求的 k+1。
- W：A5 滑窗，当前为 2048。
- C_d：传给 reader 的 **Df2::capacity**，与 target Session capacity 分开。

本地 astral_dsp_attn 对 block 第 r 行使用：

\[
L=\min(P+B,C_d),\qquad
lo_r=\max(0,L-(W+B-1)+r).
\]

故所有 query 行可能读取的旧 prompt 历史并集，始于：

\[
keep\_from=\max(0,\min(P+B,C_d)-(W+B-1)).
\]

为保守多留一行，首版采用：

\[
safe\_cut=\max(0,keep\_from-1).
\]

只有 chunk 半开区间 [a,b) 满足 b≤safe_cut 才跳过其 DFlash2 context ingest。位置运算使用 checked arithmetic；target 没有剩余输出预算、配置不合法或身份条件不满足时，不启用优化。[E04] · [E05] · [E06]

**当前构造器保证 C_d=target_capacity+B+8。** 因此合法冷请求的首块有完整 B 行空间，不触发上述 clamp，此时 safe_cut=max(0,P-W)。通用公式仍按真实草稿字段编写，防止将来容量合同变化时误用目标容量。[E02] · [E05]

| 输入 | 正确计算 | 首版行为 |
|---|---|---|
| P=204800，target_capacity=205824，故 C_d=205840；W=2048，B=8 | keep_from=202753，safe_cut=202752 | 2048 行对齐时可跳前 99 个导入块，最后一块保留 |
| P=4096，target_capacity=4097，故 C_d=4113 | keep_from=2049，safe_cut=2048 | 可跳结束于 2048 的首块；输出预算仍由 target 单独控制 |
| **合成 reader 反例**：P=4096，C_d=4097 | keep_from=2042，safe_cut=2041 | 公式不能跳结束于 2048 的首块 |
| P≤2048 且有完整 block 空间 | 安全边界为 0 | 不跳过 |

第三行不能由当前合法 Session 构造触发，仅用于纯 CPU reader 边界函数的防御性测试：故意仅用 P-W 的函数应在该例失败。它不证明新紧容量配置下的写入/推进同样合法，更不能把 target_capacity=4097 误说成 reader 的 C_d=4097。

### 9.4 为什么不改变未来的可读历史

在本节限定的单序列路径中，第一轮需要的旧历史全部位于 `keep_from` 及以后；后续 block 的绝对位置前进，reader 下界不会后退。新生成和验证行仍按原实现写入。故早于安全边界的旧 context KV 永远不再是 reader 输入。

还须检查物理覆盖：正常 A5 ring 长 R=W+B=2056，首 block 写入 [P,P+B) 覆盖的旧绝对行最大为 P+B−1−R=P−W−1，小于首 reader 下界 P−W+1。验证器按绝对位置 tag 加 modulo 映射检查跨 wrap，而非只检查一个连续的物理地址段。

此结论依赖“同一连续序列、有效位置覆盖无洞”。reset、换源、Prefix restore 或新请求不能复用这条证明，必须重新建立状态身份和有效域。

### 9.5 拟修改文件与接口

| 文件 | 责任 |
|---|---|
| `crates/model/src/inkling.rs` | 在本次 prefill 开始时计算 prompt_end；仅在 DF2 冷路径选择是否执行每个 `store_ctx` |
| `crates/model/src/dspark.rs` | 暴露已加载草稿类型和必要配置，不按文件名猜测 |
| `crates/model/src/dflash2.rs` | 提供窗口/block 配置；首版不改投影 kernel |
| Lab `tools/gr8/ingest_contract.py`（拟新增） | 纯 CPU 枚举 reader/跳过区间、输出反例 |
| Lab `tools/gr8/tests/test_ingest_contract.py`（拟新增） | 边界与故意错误算法的负控制 |

建议 Rust 纯函数规格（拟新增，不表示已实现）：

```rust
fn df2_ingest_safe_cut(
    prompt_end: u32,
    draft_capacity: u32,
    window: u32,
    block: u32,
) -> Result<u32>;
```

该函数只处理 reader 下界；target 输出预算和冷请求资格由调用者单独验证，不引入通用调度器。优化开关在实验分支默认关闭。`sp.last_rows`、最后一块特征位置、first-draft anchor/信息数组必须与原路径保持一致。

### 9.6 可执行步骤和测试

- [ ] CPU 枚举 `P` 在 `W±1`、chunk 边界±1、合成 `C_d-P=1..B`、不同 B/W 的集合；断言跳过行与每个 query 的 reader 集合无交集。
- [ ] 加一个故意只用 `P-W` 的坏判定器，在合成 `P=4096,C_d=4097` 等例子必须失败；正确判定器必须通过。
- [ ] 用旧版本导出一段相同 target taps/有效 draft K/V/初始提案，作为同资产 oracle。
- [ ] 只加 host 侧整块 guard，保留 target/tap 和原 chunk 算术；不同时省 `MmaWork` 的其他无关步骤。
- [ ] 对 retained window 的 K/V、首轮所有 proposal/selector 分数、后续接受谱和有效状态做比对。整个旧 ring 的死数据不要求相同，但任何 reader 可见行必须满足合同。
- [ ] 在隔离回放中按绝对位置 tag 模拟 ring；只在不会覆盖保留尾窗的物理槽放哨兵。再故意跳掉第一条有效行，构造能够检出读取丢失的反例。
- [ ] 覆盖 `k=1/3/6/7`、ring wrap、全拒绝/部分接受/全接受、合法 stop/length、reset 后复用同地址。
- [ ] 沿 T45/T50 验证目标序列与状态；只比较 emitted token 不足以证明草稿等价。
- [ ] 分别记录 target prefill、草稿导入的 capture/launch/sync、总 TTFT、第一轮及后续成本、实际峰值。

**性能解释**：204800 对齐例可省掉 99/100 个草稿导入块，是该组件的工作量推导，不是 TTFT 减少 99%。若完整 prefill 中可移除部分仅占 `f`，即使完全省去它，理想总加速也只有 `1/(1-f)`。

**继续条件**：有可重复的 TTFT/首轮成本收益，且不削弱 target 和 draft 的正确性合同。若当前所选长请求使用 DSpark，或者该部分占比不足以超过测量噪声，保留报告，不强行改变 T55 的选源策略来制造收益。

### 9.7 与 Prefix/KVX 的接口

当前无跨请求复用，故首版限定 cold。未来精确追加可选择保留有效 DFlash2 ring，或从**完整目标历史计算得到的尾部四路特征**重建草稿。

只截取最后 2048 个原始 token 重新运行 target，不等于得到相同 target taps：全局注意力、target 短卷积和循环消息依赖完整历史。不能以此替代 Prefix 的完整状态恢复。[L01]

gr8 的 prefix stash 并未一并保存 DFlash2 ring，恢复时可能缩短草稿可见历史；目标验证会兜住输出，却可能改变提案和接受率。本项目若已经建立忠实草稿恢复，应保留自身合同，不复制这一策略。[G10]

## 10. G8-02：独立缩小 DFlash2 导入临时缓冲

### 10.1 具体容量对象

当前 DFlash2 为 target tmax=2048 配置以下五个缓冲：[E04]

| 缓冲 | 当前 MiB | 512 行 MiB |
|---|---:|---:|
| `cat`：四路拼接 F32 | 72 | 18 |
| `qa_cat`：量化值/scales/F16 plane | 56.25 | 14.0625 |
| `ctx`：fc 输出 F32 | 18 | 4.5 |
| `qa_ctx` | 14.0625 | 3.515625 |
| `kv`：当前一层 K/V 投影输出 | 16 | 4 |
| **合计** | **176.3125** | **44.078125** |

理论差为 **132.234375 MiB**。target `tmax=2048`、target SWA ring、已有 72 MiB 四路 feature 容量保持不变。这是明确可定位的局部容量候选，不是把整个 target Scratch 缩成 512 行。

### 10.2 实施边界

引入独立 `ctx_tile_rows=512`，从原 `[4,tmax,H]` 特征分片导入。gather 必须保留原 `tap_stride=tmax×H`，每片位置使用原始绝对位置；不能把四路数组误认为每片连续交错存放。

首版先保持 G8-01 关闭，单独验证分片，随后才做两者组合。verify 小批的 `store_ctx` 不经此重分块，避免改变拒绝提交路径。

| 拟修改文件 | 内容 |
|---|---|
| `crates/model/src/dflash2.rs` | 五缓冲按独立容量分配；context 导入分片及源偏移 |
| `crates/model/src/dspark.rs` | 携带原 feature stride 与片内行数 |
| `crates/kernels/src/dspark.rs`、`crates/kernels-src/cu/dspark.cu` | 仅当现有 gather 不支持 offset 时补一个明确参数 |
| Lab `tools/gr8/tests/test_context_tiles.py`（拟新增） | 四 tap 地址、绝对位置和尾块映射 oracle |

### 10.3 CUDA Graph 与绝对位置必须同时闭合

当前 Spec::work_pf 在 capture 前通过 DevWork::upload 同步上传。分片后，不能在同一 capture 内同步改写它；更不能让多个 graph node 指向反复覆盖的同一地址，导致重放时都读最终 work list。

首版为 full/tail 分片在 capture 前准备不可变的 xidx/yidx/work items，或用已验证的纯设备方式生成独立列表，且使其存活到图执行完毕。各片的 K norm/RoPE、KV 写入必须使用 base_pos + tile_start + local_row。通过明确 launch scalar 或预先上传的稳定位置表传递偏移，不能在 capture 期间反复 host 写同一个位置参数。[E02] · [E04] · [E07] · [E06]

### 10.4 不把“按行独立”误当逐位相同

当前满 512 与 2048 行的 FC/KV GEMM 均可不启 split-K，但小尾块会改变 work items、kernel 分派或归约。例如原 513 行拆成 512+1，1 行子块可能启用更多 split。数学上逐行独立不保证任意 chunk 具有相同有限精度结果。[E07]

- [ ] 先比单矩阵、RMS、K norm/RoPE、ring 字节，再比首轮提案。
- [ ] 覆盖行数 `1/7/8/9/63/64/65/511/512/513/1024/2048` 及安全窗口边界。
- [ ] 如尾块改变算术，先保持旧 kernel/归约或采用明确定义的 padding；不能只让 tolerance 变宽。
- [ ] 实在需要不同算术时，转为草稿数值候选，按 P 合同分别测接受与目标序列，不再宣称草稿逐位等价。
- [ ] 单独测分片新增 launch/capture/sync、首次请求和峰值；省 132 MiB 不自动等于加速。

**采用条件**：实际高水位降低，并为一个已登记需求提供空间；或同等内存下缩短实际 TTFT。若现有配置没有内存压力，而分片造成稳定延迟回退，保留为条件模式，不默认开启。

## 11. G8-03：压缩现有 A5 草稿，而不是重新引入一个草稿

### 11.1 当前基线与 gr8 文件的差异

核对 A5 的 tensor shapes 和当前 `Df2::load` 后，当前逻辑权重为：[E04] · [E07] · [Q04]

| 分项 | 字节 |
|---|---:|
| Q8 body，含额外保存的 `wkv` | 440875008 |
| 其中重复 `wkv` | 25067520 |
| Selector hidden projection，F32 | 2359296 |
| 两张 selector codebook，BF16，已裁至有效词表 | 204859392 |
| Norm/conv base 等 F32 | 484352 |
| **逻辑总计** | **648578048 B = 618.532 MiB** |

当前 `Df2.bytes` 字段未包含最后那一小组向量，不能把它当完整峰值。目标 head 已共享，不能在草稿压缩收益中再算一遍目标 head。

上游 melded pack 的真实文件是 **278580720 B = 265.675 MiB**。它还省掉了当前布局中的重复 `wkv`，压缩了 hidden projection；其运行时又增加 BF16 FC、Head2、ring、工作区和可选副本。因此该文件不是直接可兑现的 VRAM 目标。[G06] · [Q02]

### 11.2 2×2 单因素设计

统一从同一个 A5 原始 revision 派生，避免先 Q8 再 Q4 的二次量化成为隐藏变量。首次保留 hidden projection 和 norm/conv 为当前 F32，保留 target 完整 Q8 head，固定 k/采样/目标数值。

| 臂 | Body | Selector codebook | 当前布局下逻辑权重推导 | 主要问题 |
|---|---|---|---:|---|
| D00 | Q8 | BF16 | 618.532 MiB | 现行对照 |
| D01 | Q8 | Q4 | 478.111 MiB | 约省 140.42 MiB；稀疏候选 gather 解码是否廉价？ |
| D10 | Q4 | BF16 | 420.673 MiB | 约省 197.86 MiB；body 算术/接受变化是否划算？ |
| D11 | Q4 | Q4 | 280.251 MiB | 两者交互；不直接从单因素收益相加 |

这里 Q4 采用每 32 权重 16 B 编码加 2 B scale 的预算。**它是候选编码合同，不意味着当前 Gemv 已支持 Q4_0。**当前 `GemvType` 只有 F32、BF16、Q8_0、NVFP4；gr8 的 `.qs/.sc` 包也不是本地可直接加载的 GGUF。[E07] · [G06]

### 11.3 首先筛 selector-only

BF16 selector 两张 codebook 占约 195.37 MiB，但每轮只访问候选/前驱相关行。它更可能带来容量收益，不能按整表字节缩小比例预测每轮加速。

建议顺序：

1. CPU/离线回放先检验 D01：冻结同轮 draft hidden（或已经计算的 gate）、现有 Top16 ID/基础分数、anchor、softcap 与 tie 规则；每臂按自己的前驱递推，比较 selector 分数与路径。目标验证从相同已提交前缀开始；离线共用目标轨迹只统计到首次不匹配，分叉后的 target logits 不得继续沿用。
2. 若信号可接受，做只读 Q4 row decode 的最小 SM89 路径。保留按有效 token ID 索引，不改 tokenizer，不重开 R16。
3. 再评 D10：先单层/单矩阵真实输入，包含 FC、QKV、FFN 和 context K/V 两类行数，不只测一个 GEMV。
4. D01/D10 各自通过后才做 D11。

### 11.4 必须保存的质量与成本信息

- 每轮 `k_requested`、实际 block 行数、候选 ID、selector 分数、接受长度、生存曲线 `Pr(A≥i)`。
- 首位拒绝与后位拒绝分别统计；代码/中文/JSON/数学/工具字段按冻结 prompt 家族分层。
- 原始 A5 → Q8/Q4 的量化误差、敏感张量和有效词表；padding 201024 行中的非法采样 ID 不得进入 200058 的有效域。
- 相同 A1、相同 seed/position 的最终序列和 target 状态；草稿不同不允许改变 target 采样实现。
- 实际 resident/peak、head 额外副本、KV/工作区/graph、加载时间和重新打包缓存全部计入。

### 11.5 修改与验证步骤

| 路径 | 责任 |
|---|---|
| `crates/model/src/dflash2.rs` | 每个 tensor 族的精度清单、资产哈希和 loader 分派 |
| `crates/kernels/src/dspark.rs` / `crates/kernels-src/cu/dspark.cu` | Selector 候选行解码/点积，小范围先行 |
| `crates/kernels/src/ops.rs` / `crates/kernels-src/cu/gemv.cu` | 仅在 D10 进入后提供所需 Q4 算术闭包，不顺便重构所有格式 |
| Lab `tools/gr8/draft_quant_replay.py`（拟新增） | 固定候选/taps 的离线筛选和接受谱 |
| Lab `tools/gr8/tests/test_draft_pack.py`（拟新增） | pack/decode、行顺序、符号、scale、极值、NaN/非法 ID 负控制 |

- [ ] 先让错误 scale、错行或 nibble 顺序在 pack 测试中失败。
- [ ] 独立比较同精度重打包臂，避免把布局 bug 当量化退化。
- [ ] 留出集筛选不使用正式质量集调 clipping 或 tensor 族精度。
- [ ] 固定 k 做端到端后，才把胜出候选交给 T55 重新估最优 k；不能一边换草稿一边调策略归因。
- [ ] 两轮有数据支撑的修改仍无净收益或容量用途，结束该臂。

**完成的意义**：可以得到“同 A1 输出合同下，某草稿精度少占多少显存、每交付 token 成本变化多少”的结论。它不是 target 量化质量提升，也不是整个模型变成 280 MiB。

## 12. G8-04：将 Head2 作为 T57 的一个具体候选

### 12.1 保留原入口

T57 已规定：先在 T53/同身份记录中测 DFlash2 head 的整轮占比；**低于 5% 即 NO_BENEFIT**。达到入口后再做副本/shortlist，接受率和 tok/s 各至少三次，要求净收益达到原 **3%** 门。[P02]

本文不因为 gr8 有现成代码就绕过这些门，也不重开 T26 已失败的 DSpark head 路线。

### 12.2 上游机制与需要修改的地方

gr8 从 target BF16 LM head 派生全有效词表的 2-bit 筛选表，筛到 64 个后用原 BF16 head 行重评分，再给 16 候选和 selector。`k_df2_top_sl` 使用直方图，cut bucket 内按 token ID 截断，因此既不是保证全词表真 Top64，也不是保证筛选近似分数的精确 Top64。[G07]

在 Astral 中应从**当前 A1 的 Q8 head 所定义的权重**派生筛选表，重评分也使用当前 head 的参考数值路径，绑定实际命中的 mm_small 分派、ops.quant 生成的输入/scale、尺度应用和归约顺序。mm_small 可选 small MMA、multi-T 或 fallback；候选 gather 若改变归约，须把数值误差与 shortlist 漏召回分开报告，直接 decode 成 F32 后做点积不自动保留 near-tie 行为。不能为了照抄上游把整个 target head 换成 BF16，或偷偷开启 target MXFP8。

### 12.3 容量与收益

同上游 64-value 分组预算：

\[
200058\times36\times(16+4)
=144041760\text{ B}\approx137.37\text{ MiB}.
\]

这是**额外**表；原 target Q8 head 仍驻留并被验证器使用。该表相当于本地有效词表 Q8 head 逻辑字节的约 29.4%，不同于上游对 BF16 头约 15.6% 的比例。读取比例也不是耗时比例，需包含筛选、histogram、rescore 和 selector。[G07] · [E04]

例如只压 selector 省约 140.42 MiB，再添加约 137.37 MiB Head2，净余量只剩约 3.05 MiB，尚未计工作区。不能把“压草稿”和“加 Head2”各自列为独立大幅省内存。

### 12.4 最小实验

- [ ] 固定现行 target head、真实 draft hidden 和 16 候选预算，离线测全 head 的 Top16、最终 selector winner 及其在 shortlist 的召回。
- [ ] 固定 64 shortlist 起步；只有错误机制明确时比较一个 128 候选臂，不做无界 K 搜索。
- [ ] 比较直方图截断与精确小规模排序在 cutoff 附近的差异，加入同分数、近同分、padding ID 和极端分值反例。
- [ ] 在小原型中将 `enabled=false` 定义为**不分配额外表且不建图**；gr8 HEAD 的关闭执行并不自动关闭建表，不能照搬这种内存口径。
- [ ] 先 fixed-k、同 head；满足 T57 后再与 G8-03 胜出草稿组合。
- [ ] 若使用候选重排序/动态支持，仍保留 C1 验证；未来 C2 需要完整真实 q，不可把 shortlist logits 直接当未经条件化的原分布。

## 13. G8-05：具体生命周期与有界 prefill 转换

**归属**：K13/K22、最终综合方案 §8.2。这里包含两个可分离子实验：A 是不改变计算的内存生命周期；B 是改变临时计算表示。不能在一个提交中混测。[P02] · [L03]

### 13.1 G8-05A：先证明哪一块确实可以复用

gr8 #640 的收益部分来自旧版逐虚拟层分配、TP1 中不必要的中间结果、logits 大小和临时权重表示调整。其每行约 5.06 MiB 降到约 0.27 MiB 是组合工作区口径，不是可以照搬的一个 arena 优化。[G03] · [G04]

Astral 已经只有一份 target Scratch。其 bank、messages、层间输入、激活量化和 attention 工作区的存活期不同。尤其 bank 保留前面 visit 的信息供后续深度混合/循环消息读取，不能因当前层 GEMM 结束就覆盖。[E02] · [E03]

先为占比最大的数组登记：

| 项目 | tmax=2048 的静态大小 | 必须查清的 reader / writer |
|---|---:|---|
| bank | 180 MiB | 跨 visit 的深度混合和循环输入；不是层内短命缓冲 |
| gu | 144 MiB | gate/up 写入后，激活/专家路径读取；已有部分复用 |
| y | 144 MiB | 同 visit 的 MoE combine / legacy residual 消费；conv_commit 读另存的 history |
| messages | 72 MiB | 当前 visit 的 mix 写入，供该 visit 的 Q/K/V/FFN controller 消费；跨 visit 留存另属 bank/bank_out |
| mixed、inputs、normed 合计 | 162 MiB | 逐 buffer 核对本 visit 的 norm/controller/后继消费；普通 draft taps 实际读 cur 与末尾 mn，不把它们记为这三者的直接 reader |
| qa_ff | 56.25 MiB | 对应量化激活直到 GEMM 消费完毕 |
| qa3 | 42.1875 MiB | 多路量化输入的共享/并存关系 |
| attn_work | 约 38.276 MiB | split partial 与 reduce 完成之前不可覆盖 |

表内是分配推导，不代表全部可回收。未来若新增跨流，活跃区间以 GPU 最后一次访问完成为终点，不能只看 Rust 变量作用域。

**实施规格：**

1. 从固定 shape 的真实 kernel 调用序列导出“首次写、最后读、别名、视图偏移、流/事件、图绑定”表。
2. 只选择一对已证明不重叠的缓冲，保留 alignment、元素类型和最长分支容量。已有 attn/o 等 alias 单独标为基线，不能再计一遍收益。
3. 保留 debug 实验模式：在预期失效的区域填哨兵，并选择会走长分支/拒绝恢复的测试，证明新 reader 不会访问旧内容。
4. 分开记录 steady resident、加载峰值、首次图捕获峰值和最大 shape。仅减少静态声明、实际 cudaMalloc 峰值不变时，不能宣称已释放对应 VRAM。
5. 收益先服务现有 200K 下的具体需求，例如给草稿安全余量；没有容量压力、没有能退出关键路径的分配时，不为“更整齐”重构全局 arena。

### 13.2 G8-05B：先小块转换，后考虑重叠

当前 A1 以 Q8_0/NVFP4 等权重表示运行，已有融合解码和多行算术。gr8 的 MXFP8 全层 slot 适合其 Blackwell 路径，而本项目 BF16 全层约 1.90 GiB、双槽约 3.80 GiB，超过历史 200K 余量。不能靠缩小 KV 容量把一个失去原工作负载的结果称作同条件提速。[E07] · [E08] · [G05]

最小候选仅选择 T53/K22 中占比足够的一个 expert 矩阵族：

| 对照 | 目的 | 首轮是否需要第二条 stream |
|---|---|---|
| B0：当前融合解码与计算 | 真实基线 | 否 |
| B1：一个有界 buffer，串行转换后 GEMM | 判断“计算表示 + 后端”本身是否划算 | 否 |
| B2：同表示、同 tile、同 expert 顺序，事件驱动重叠 | 只测转换/计算 overlap 的增量 | 仅 B1 有信号后 |

例如 8 experts 的 BF16 数据约 121.5 MiB，只是可预算的起点；并非建议固定为 8，也不能忽略真实路由下 expert 数不均衡、尾块利用率和路由 gather/scatter 成本。必须让 B1 覆盖实际专家的行数分布。[E08]

所有表示由 GPU 上的原压缩权重生成，首轮不加入 CPU/SSD 专家卸载。压缩物理权重可在 R3 中复用，同一物理层不同 pass 的 KV、卷积、激活和路由结果仍须区分。

### 13.3 SM89 和 Graph 的硬边界

- Ada 的普通 FP8 MMA 与 Blackwell block-scale MXFP8 有不同的指令和尺度合同。删除架构 guard 不能实现等价 MXFP8。若使用普通 FP8 重新表示激活/权重，按 N1 验证；若要保持块尺度，必须明确分段累加与尺度应用顺序。[N01] · [N02] · [G05]
- 当前 prefill 默认捕获一次性图；gr8 的 streaming prefill 有意避开相关 graph 路径。不能直接把两个 stream 塞入现有单流 capture，默认认为图会处理所有依赖。[E02] · [E09] · [G04]
- 先比较当前图、相同工作量 eager、合法捕获方式三者的 setup 与执行成本。若某种形状不能稳定捕获，就明确走实验性 eager 分支，不能吞掉 capture 错误。
- 单槽事件顺序至少为：上一消费者 done → 转换写入 → ready → 消费者等待 → GEMM 完成 → done。任何提前覆盖、图重放指向已释放 buffer 都是正确性失败。
- 保留既有非阻塞 stream 修正和错误传播；不借此更换 CUDA/驱动或引入高权限 profiler。

### 13.4 通过和停止

第一轮先记录转换时间、计算时间、等待、路由搬运、图构建与总 prefill；发生重叠时使用关键路径/墙钟口径。固定 chunk、资产、dtype、输入，再改变一个参数。

只有串行候选已具备可解释的端到端潜力、真实峰值吃得下，才进入双缓冲。若优化只能在压缩 context 或关闭当前必需组件后成立，作为不同配置单列，不进入原 200K 默认路径。无可用机会或两次有依据的改动仍不过门，记 NO_BENEFIT，不实现通用流式 MoE 框架。

## 14. G8-06：从 gr8 attention 中选择一个 SM89 对照

**入口由 T53 决定。** 只有确认 global/SWA、plain/verify/prefill 的具体成本后，才从下表选择一个候选；四项不并行开发。[P02]

| 上游机制 | 对应本地 owner | 可以借鉴 | 必须重新验证 |
|---|---|---|---|
| grouped BF16 decode/verify TC | K18/K20 | 3 个 GQA query 头与多行共享 KV tile | C=1、小 M 的 occupancy、跨 query 边界 |
| BF16 prefill v2 | K22 | cp.async、shared swizzle、Q 生命周期 | Astral 的连续/环形 KV 布局及 softmax 语义 |
| FP8 global prefill v2 | K22/K20 | 普通 FP8 MMA 与独立尺度处理 | SM89 dispatch、95 KiB shared memory、数值变化 |
| depth residual/RMS 聚合 | K23 | 向量加载、减少重复读、局部融合 | 实际可消去 kernel 数、bank 生命周期、原停止门 |

### 14.1 grouped decode 不是自动更快

gr8 #693 的 opt-in 分支把 GQA=3 与 1/2/4/8 个 query row 组合，在一个 CTA 中最多处理 24 个 query，使用 SM80+ BF16 MMA、共享 K/V 和按行 mask。它当前默认关闭，PR 没有给出 RTX 4090 吞吐结果。[G12] · [G13]

本项目 K18 已有四行共享 KV。新方案要比较的是已有 K18 与一个 TC 变体，在相同 FP8/global 或 FP16/SWA 字节、相同 1/4/8 行、相同长度下的差。单会话 plain 只有一行时，强行分组可能减少 CTA 数、增加 padding 和同步；不能由“更多计算上 Tensor Core”直接推速度。

只在对应热点选择短、中、长三个代表形状及切换点附近形状。记录实际读字节、寄存器、spill、CTA 数、shared memory 和无 profiler 延迟；不先扫所有可能的 tile 组合。1/4/8 行仅是性能代表；采用前仍按 T25/T45 覆盖真实的 3/5/7 行、尾块及 fallback 分派。

### 14.2 FP8 prefill v2 有可研究的 Ada 路径，但上游未验证

上游代码里的 FP8 v2 使用普通 FP8 MMA，设备编译 guard 可接受 SM89；其约 97280 B，即 95 KiB shared memory，小于 Ada 单 block 的 opt-in 99 KiB 上限。它接近每 SM 的 100 KiB 总量，通常只能容纳一个这样的 CTA，是否更快取决于计算量、寄存器和并发。[G14] · [N01]

然而 gr8 HEAD 的调度条件复用了要求 major≥12 的 MXFP8 能力判断。**“内核包含 Ada 可用的指令”不等于“整套上游代码可以在 Ada 自动运行”。**原型应独立建立明确的 SM89 能力检测、kernel 编译和 launch 配置，不伪造设备能力，不照抄 Blackwell 预设。[G14]

BF16 v2 与 FP8 v2 分开试。本地当前相应 target operand 是 FP16；直接改成上游 BF16 MMA 时，FP16→BF16 与新归约已经属于 N1。只有保留原数据/算术路径的搬运布局变体才可按 N0。FP8 v2 另有额外的计算表示变化。上游少量 KL 和 greedy exact 例子只是候选依据，不能替代本地 num-3、T45 和任务门。

### 14.3 不能改变的 Inkling 语义

当前 target 不是普通 RoPE Transformer。候选需要逐项保留 learned relative position、sink、gate、global log-tau、局部窗口、短卷积以及循环 visit 的独立状态。[E02] · [E08]

尤其需要检查：

- 本地 global FP8 是每 row/head 的 FP32 scale；上游页面中是 FP16 scale。先保留本地存储合同，不能为了调用新 kernel 悄悄改变 KV 精度。
- 上游 page 为 64 token，页表查询优化对连续本地 KV 未必同样重要。首轮不为了内核顺便引入分页 allocator。
- prefill、plain、verify 的有效起止位置与因果 mask 一致；query row 的历史下界不能由分组最长行替代。
- partial softmax 的 max/sum/归约顺序、极端分数、全 mask、sink-only、空 split 和尾块都必须有参考。
- partial accept 后的下一轮要与参考状态一致；不能只比较新 kernel 输出的一个 attention tensor。

target 的非 RoPE 结构与 DFlash2 自己的 RoPE 是两个不同合同。调整一个不能推定另一个同步成立。

### 14.4 K23 保留原机会成本门

旧 trace 图内约 47 μs/步的间隙不是融合的全部上限。K23 当前要求结合“能删掉的 kernel 数 × 不挂 profiler 的空 kernel 固定开销 + 对应图内间隙”判断，不能把跨图回放的主机等待分摊到每个边界。[P02]

T53 已包含相关测量，不新增构建前置。只有既定机会成本达到原门才选一个 norm/residual 等局部融合。旧 K14/K15 负结果保持原身份，不因换一个 gr8 函数名重新计为新项目。

### 14.5 产物与停止

保留一个可切换候选、同输入参考、形状分派表、ptxas/SASS 证据、峰值和每请求结果。若需要改变目标归约，按 N1 建立候选内部 plain=verify，再与旧目标进行数值与任务比较。编译通过或单矩阵更快不够；若受益形状在实际负载中太少、整体收益低于门或出现长尾回退，则保持默认路径。

## 15. G8-07：循环感知量化与 EXLR8 格式研究

**性质：条件性 N2 研究，默认 DEFERRED。** 它改变目标权重身份，不能以“无损优化 A1”的名称进入当前发布。T31 原有条件及既有量化方案继续决定是否进入；T39 的同 NVFP4 权重算术补偿已经 NO_BENEFIT，本节不重开 T39。[P02] · [L12] · [L14]

### 15.1 真正值得比较的是同容量下如何分配

已发布多 bank bit225 的 3072 个物理 experts 中，2304 个使用 K2，768 个使用 K3；高位宽专家全部位于重复三次的 core 层。它的 routed 存储平均为 2.25 bpw。[Q02] · [Q05]

按每个 visit 权重相同的静态假设，core 平均 2.5 bpw、外层 2 bpw，则：

\[
\frac{36\times2.5+12\times2}{48}=2.375.
\]

这个 2.375 只是 visit 加权平均。真正的 decode/verify 读取字节还取决于路由、同一 batch 专家并集、缓存命中和侧向数据。核心精度提高会在三遍中反复支付流量，不能只优化一次存储预算。

多 bank bit225 routed trellis 约 6879707136 B，比纯 k2 多 764411904 B。所谓无需新增发布权重，是在原 bank 中换 manifest；并不等于相对 k2 无额外设备字节。[Q02] · [Q05]

### 15.2 固定预算的最小对照

先不实现 EXLR8 原生 loader。用同一底座、同一组可选精度、同样的侧向数据和 alignment 规则，提出四种分配：

| 分配 | 测什么 | 防止哪种混淆 |
|---|---|---|
| 均匀/固定基准 | 给定总字节下的参考 | 把总容量增长误当分配更优 |
| 多个固定 seed 的随机同预算分配 | 空间位置本身的偶然效果 | 只赢一次随机对照 |
| 按真实路由热度分配 | 高频权重是否优先 | 将热度等同误差敏感度 |
| 汇总各 pass 的误差敏感度分配 | 循环共享权重在多次访问中的影响 | 只用第一遍激活代表全部三遍 |

高位专家数量相同还不够；需要确认 side vectors、scale、码流、offset、alignment 等总设备字节也匹配。无法精确匹配时，报告误差并比较质量–字节曲线，不能继续宣称严格同容量。

可探索的本地统计包括按 pass 的输入二阶矩、路由次数、输出误差、router flip 和最终 logit 变化。将各 pass 的二阶矩按预先定义权重汇总，是**本报告提出的实验方法**；没有证据证明这就是 gr8 作者的完整实现。上游宣称 loop-aware Hessian/LDLQ 与 scale 细调，但原始校准语料、激活和 Hessian 未随发布资产完整提供。[Q02] · [Q03]

### 15.3 v2/pmcgx 的 CPU oracle 在 GPU 实现之前

这批 Inkling 资产使用 exlr8-v2 文件标签与 pmcgx V2 L20 codebook。这里的文件标签、codebook 版本和 FORMAT 演进编号不是同一件事：通用版本表将 pmcgx 的引入记在 v3，但文件标签仍为 exlr8-v2。它不是将普通 EXL3 解码器换个扩展名就能运行。源格式涉及 trellis 状态、符号、Hadamard、matrix 方向/重排、side scales，以及**应用侧向 scales 前的 E4M3 舍入**；该舍入使用 round-to-nearest-even 和 finite saturation。[Q01] · [G18]

建议先选 gate、up、down 各一个小片段，保存以下 oracle：

1. revision、variant、张量名、shape、码流边界、side vectors、原始字节哈希。
2. 上游解码后的逐值参考；独立 CPU 实现对照中间状态和最终结果。
3. E4M3 的边界、正负零、饱和、半单位 tie、Hadamard 符号及转置用例。
4. 错把 scale 放在 E4M3 舍入前、普通 EXL3 codebook、错 K2/K3/K4 位序、20-bit pair state 取位、down 排列或 offset 的负控制，必须被测试拒绝。
5. 同一已解码浮点权重的本地数学参考与原生 kernel 分开比较，区分资产误差 N2 和计算误差 N1。

当前通用 FORMAT 已有 v4，首轮只覆盖发布资产实际需要的 exlr8-v2 文件标签、K2/K3/K4 与 pmcgx V2 L20 子集。不可为了一个量化试验建多版本、多模型、分布式通用 loader。

### 15.4 再决定是否需要单矩阵 SM89 原型

仅 CPU 解码正确并不足以进入完整引擎。先评估：

- 一个真实矩阵的 pmcgx 译码、side-scale、Hadamard 和 GEMV/小 M GEMM 能否在 SM89 上完成正确的计算闭包。
- 相对当前 Q8/NVFP4 路径，节省的权重字节是否被译码、旋转、访存布局和额外工作区抵消。
- R3 下实际专家路由与三遍累计成本；prefill 与 decode/verify 分别度量。
- 是否出现“模型更小但草稿接受率下降、每交付 token 反而更慢”。

没有这个证据，不进入 loader、整模型和服务适配。任何完整资产都用新 ID，与 A1 并列；A1 继续提供可比较的旧目标参考。

### 15.5 Scale 微调的边界

上游的 scale-only 方案不增加参数文件数量级，但修改 scale 仍然改变目标权重。若将来进行，应先证明已有 PTQ 存在可改善的质量缺口，再在一个层/专家子集试验，固定 teacher、校准集与留出集，保存完整资产哈希。[Q02] · [Q03]

它不能复用 T39 的结论名称：T39 已测的是同一 NVFP4 权重、不同计算算术的补偿，上游描述的是量化权重校准。两者问题和 teacher 不同。也不能因区别成立就自动重开 GPU 训练；新 N2 工作仍需自己的收益和预算入口。

### 15.6 主机内存和停止线

64GB RAM 不足以随意同时保留完整 BF16 模型、原低位副本、所有层 Hessian、激活和优化器。旧现场记录还显示生产服务运行时主机仅约 9 GiB 可用，因此研究准备需在实施前确认可用量，不能把总 RAM 当独占预算。[P07]按层/张量流式采样与累计统计，记录 RSS 峰值，先采小规模真实输入。HF 多 bank 文件全量约 32.725 十进制 GB；运行一个 variant 的 device image 大小不等于下载量或 VRAM 峰值。[Q02] · [G16]

停止条件：oracle 不能复现；同字节留出质量无改善；速度被译码抵消；当前 200K/接受率/任务门退化；或者两次有依据的修改仍无信号。出现这些情况就输出完整负结果，不继续建设完整 EXLR8 支持。

## 16. G8-08 与 KV：保留储备，不扩展当前范围

### 16.1 固定候选上的序列选择

gr8 已有默认关闭的 expected-reach DP，在固定每位置 16 候选的 lattice 上计算路径。可借鉴的问题是：逐位置 greedy 是否因早期选择导致后面容易拒绝，以及多付出的选择成本能否被实际接受长度补回。[G06]

这不是现在就接入的另一套草稿策略。若将来 T57/selector 分析显示存在信号，先在同一份 candidates/unary/前驱条件记录上回放：

- 当前 greedy；
- 上游式 expected-reach 目标；
- 使用冻结校准集估计的接受概率版本。

不能用“整条路径概率最大”替代“期望被目标接受的前缀最长”，也不能用最终猜中的轨迹回填前驱分数。复杂度约为 O(K×16²)，实际 GPU scoring、同步和 host 回读必须计入。第一位候选改变后，后面的条件分数按真实前驱重新计算。

它归草稿提案 P 合同；T55 仍管理 plain、k 和草稿源，不另造在线调度器。无独立留出集优势，或者选择开销超过接受增益，即停止。

### 16.2 离线布局与加载计划缓存

gr8 loader 将 variant/张量/重排规划为设备 image；GR8_GEN_CACHE 主要缓存生成项，绑定二进制、manifest 和 checkpoint 目录身份。它不是任意格式模型一次缓存后都能零成本启动的机制。[G16] · [G21]

Astral 已有权重布局处理与草稿加载预处理。只有真实服务重启/换模型的加载时间成为主要成本，才做现有 Q8/NVFP4 布局的离线打包：

- 保留资产内容哈希、runtime layout version、对齐、字节序、shape 和架构信息。
- 缓存可重定位 offsets，不持久化 GPU 指针或不透明 graph 地址。
- 校验长度、越界、checksum 和旧版本失效；损坏时明确拒绝或重建。
- 报告冷文件缓存、热文件缓存、CPU RSS、H2D、首次建图和首 token 的完整时间。

当前没有证据表明它优先于现行 TTFT/decode 热点，故 DEFERRED。上游启动秒数不作为本项目验收值。

### 16.3 KV 只补差异，不重复已有独立方案

当前 KV 独立方案已覆盖 Prefix、精确状态、压缩、按需读取和跨遍探索，本文件将相关问题交回原 owner。[L01]

仍需澄清三点：

1. gr8 新 HEAD 已包含 Inkling 自己的 INT4/INT4A global KV；不能把它全部说成仅有 GLM MLA。但存在实现不证明它通过本项目的 200K/任务门。[G04] · [G22]
2. 上游 TP1 八个 global visit 的 BF16/FP8/INT4/INT4A 静态存储约为 32/16.25/9/10 KiB 每 token。本地当前 FP8 是 **16.5 KiB**，包括 FP32 scales。若要缩 scale，也是一项有数值影响的候选，不能当字节记账修正。[G22] · [E03]
3. 上游 SWA committed ring 约 1024 行，并另有当前 run 的 kv_new；Astral 默认 3072 行包含不同的在途写入合同。把 ring 从 3072 改 1024，既不是直接节省 320 MiB 的等价修改，也不是本报告已证明的结果。[E03] · [G22]

GLM MLA 的 Hadamard 吸收结构与本地 GQA 并不相同，不能迁入同样的零额外计算假设。KV4、稀疏读取和 200K 外扩容保持既有前置与停止门；不因为草稿省出 100–300 MiB 就自动扩大上下文。

## 17. 后续实施的具体产物与最小改动范围

### 17.1 推荐产物结构

以下均为**将来实施时拟创建**，本轮只交付本报告，不改用户仓库。

| 位置 | 内容 | 约束 |
|---|---|---|
| Lab research/gr8/20261130/sources.json | 固定来源、revision、审计日期 | 不覆盖已有来源台账 |
| 同目录 ownership.csv / decisions.md | G8 与原 T/K 映射、进入与退出依据 | 同一实验唯一 owner |
| 同目录 memory.csv | 逻辑字节、实际分配、生命周期与用途 | 不把文件大小作 VRAM |
| Lab tools/gr8/ingest_contract.py | CPU reader/ring oracle | 无 CUDA、无生产访问 |
| Lab tools/gr8/tests/ | 必要负控制、地址/格式/identity 测试 | 只覆盖真实风险，不建第二套测试框架 |
| 现有运行器的实验附件 | A/B 开关、身份、阶段计时、原始输出 | 保留 T53/T51 的执行与退出码合同 |
| 既有 runs 目录下独立实验 ID | 配对结果、失败、峰值、状态 | 不混入基准正式记录 |

G8-01 的首个引擎提交应限定在冷推测入口、private prefill mode、只读草稿配置和整块 guard。G8-02 的分片/graph 列表另一个提交。G8-03 的新资产与 kernel 分开提交。一个提交不能同时改变 k、目标精度、草稿量化、chunk 和容量。

### 17.2 实验身份示例

以下 JSON 是待实施字段示例；占位符必须替换后才能运行，不能被校验器当作合法的现成实验：

    {
      "experiment": "G8-01",
      "status": "NOT_RUN",
      "owner": "T43 research appendix",
      "engine_sha": "<full candidate SHA>",
      "baseline_binary_sha256": "<sha256>",
      "candidate_binary_sha256": "<sha256>",
      "target_asset": "A1",
      "target_sha256": "<sha256>",
      "draft_asset": "A5",
      "draft_sha256": "<sha256>",
      "tokenizer_template_sha256": "<sha256>",
      "loop": 3,
      "target_tmax": 2048,
      "target_capacity": 205824,
      "draft_capacity": 205840,
      "draft_block": 8,
      "draft_k": 7,
      "draft_window": 2048,
      "target_kv": "existing global FP8 + local FP16",
      "sampler": "<current C1/greedy identity>",
      "feature": "cold_df2_ingest_whole_chunk_skip",
      "feature_enabled": false,
      "prompt_sha256": "<sha256>",
      "seed": "<fixed seed>",
      "cuda_graph_mode": "<actual mode>",
      "metrics": null
    }

capacity 两个字段必须各自来自运行对象。启用/未启用请求、冷/热图、是否加载草稿、是否双草稿驻留均另外记录，不能隐含在实验名字中。

### 17.3 诊断字段

G8-01 的最小逐请求诊断建议为：prompt_end、reader 下界、safe_cut、原块数、跳过块数/行数、导入有效行数、原 target chunk、首轮 anchor、草稿源、实际 B/k、图捕获/执行时间、首轮与后续接受长度。

G8-02 增加 tile 行数、各片 src offset、absolute base、work-list ID、GEMM split 配置；G8-03/04 增加实际 tensor 精度、head shortlist 召回和新增表/缓存字节。

诊断只能在实验模式启用。正式计时关闭会改变同步、D2H 和日志开销的详细 trace；性能结果与详细诊断运行分开，二者绑定同一身份。

### 17.4 默认关闭与回退

- 实验特性默认关闭。关闭时不分配额外 Head2 表、不启额外 stream、不构建无关图。
- 每项维护清晰旧入口；新的 shape/精度/权重改变时失效相关图，销毁/复用前保证旧执行结束。
- 失败记录保存候选身份及原始输出。回退是恢复原 flag、资产与图/状态初始化，不是删除 T44/T45 等已通过功能。
- 同一请求中出现错误状态，不依靠下一轮修复残缺 KV；报错终止该 job，禁止复用半成状态，下一次计算按现有入口先 reset。不要把尚未实施的即时恢复语义当作基线。[P02] · [P09]
- 只有候选原 owner 完成采用门后，才另行讨论默认启用；本文件的交付本身不改变默认值。

## 18. 验证矩阵、计时与判定

### 18.1 三层验证，按候选最小必要范围执行

| 层次 | 必须回答的问题 | 典型证据 |
|---|---|---|
| CPU/静态 | 地址、容量、格式、生命周期推导是否正确？ | 枚举 oracle、坏实现负控制、shape 与字节复算 |
| GPU 状态/数值 | 相同请求的可读状态和数值合同是否成立？ | 有效 KV、taps、proposal、logits、接受和后继状态 |
| 端到端与任务 | 实际用户完成请求是否更快/更省，且不退化？ | 配对墙钟、TTFT、峰值、每交付 token 成本及原质量门 |

顺序不能倒置。CPU 失败不进入 GPU；GPU 语义失败不通过容差调整来换取吞吐；没有采用需求的微基准不升级为生产默认。

### 18.2 按实验分类的必要反例

| 实验 | 必须检出的错误 | 正确性主指标 |
|---|---|---|
| G8-01 | 错草稿源、错 target/draft capacity、漏首条有效历史、按物理槽误毒化、跨请求残留 | 活跃 reader 集与 ring tags；首轮及后继提案/状态一致 |
| G8-02 | tap stride 错、绝对位置错、graph node 共用最终 work list、尾片 split 改变 | 每片中间结果、RoPE/ring、图重放及草稿接受 |
| G8-03 | Q4 nibble/scale/行顺序错、padding ID 被采样、量化两次 | pack/decode oracle、有效域、真实 selector 和目标合同 |
| G8-04 | cutoff bucket 漏召回、near-tie rescore 改算法、flag off 仍常驻 | shortlist/winner 召回、原 head 合同、额外 resident |
| G8-05A | 覆盖活跃 bank、跨流先写、图指针失效 | 最后 reader 与存活期、长分支和拒绝恢复 |
| G8-05B | 尺度顺序错、slot 提前覆盖、非法 graph capture | 分段参考、事件依赖、目标数值与实际峰值 |
| G8-06 | query mask 共用错误、ring/page 边界、scale 类型混用 | attention 参考、极值、plain/verify 与后继状态 |
| G8-07 | pmcgx 变成 EXL3、E4M3 时序错、不同资产混比 | 字节 oracle、独立 N1/N2 误差与任务对照 |

有限 CPU 枚举可以大范围覆盖边界，但 GPU 矩阵按本次修改触及的分支选择，不能每个小改动都无限重复所有历史实验。

### 18.3 请求、图与草稿的对照口径

涉及 prefill 时，至少分清三个基线臂：

1. 没有加载草稿的 plain；
2. 已加载草稿、请求关闭 speculative；
3. 已加载并启用该草稿。

当前驻留草稿的通用 prefill 可能仍做上下文导入，所以第 2 臂不能冒充第 1 臂。G8-01 首轮只改变第 3 臂的指定冷启动入口。[E01] · [E02]

每个臂再区分进程/资产加载、首次图捕获、已加载后的冷上下文请求和图可复用请求。没有 prefix 命中不等于进程冷启动；热文件缓存也不等于热 KV。

G8-01 先选一个长上下文主桶，另加短窗口/对齐边界控制；长请求保留 200K 合法范围。G8-02 使用第 10 节行数边界。其他实验使用原 owner 的 T53/质量配置，不重新生成一组更有利的 prompt。

### 18.4 计时方式

- 采用已有修正后的 decode 计时路径；不再用两个不同 prefill 实验相减估算 decode。
- A/B 交替、同一工作负载和种子，遵守原至少三次重复要求。三次只能显示基础散布，不能据此声称精确的 p95；请求数不足时报告每次结果和范围。
- 正式速度不挂 profiler；profile 用于解释热点，另绑定运行 ID。记录温度/时钟只读快照，不主动改功耗或时钟。
- 相同输出长度不是唯一指标；真实 stop、取消和失败请求仍在 T59/T60 的完整计划分母中。T50 的固定长度性能口径单独保留。
- 精确 P/N0 候选按相同 token 序列比较；N1/N2 若改变输出，需要冻结 teacher-forced 性能与自由任务表现两条证据，不能拿更短或更容易的生成当加速。
- 所有时长使用明确定义的单位；MB/GB 与 MiB/GiB 分开。静态、resident、peak 不互相替代。

### 18.5 继续、停止与状态

原任务已有门时沿用原门，特别是 T57 的 head 份额 5%、净收益 3%，[T55](inkling-4090-lab-v3.0/docs/07_tasks.md#t55-evidence) 在有覆盖证据的域内对 burst 的 1.5% 停止线，T61/K23 的既有机会成本规则，以及 num-3/任务门。本文不放宽这些数字。[P02] · [P09]

对尚无独立性能门的 G8 子实验，建议在首次运行前登记：目标请求桶、主要指标、同配置噪声、可接受回退范围和最多两轮修订。**若要转为默认性能功能，建议至少达到约 3% 的主要端到端净收益且超过噪声；这是待原 owner 确认的本报告建议，不是已生效的新全局规则。** 容量功能则要求实际峰值降低并解锁已登记的同范围需求，不强求同时有 3% 速度提升。

| 状态 | 使用条件 |
|---|---|
| NOT_RUN | 规格存在，所需实验未执行 |
| RUNNING | 已进入登记的实验窗口，保留当前进度 |
| PASS | 仅指明确列出的门全部通过，不表示自动合入或默认启用 |
| FAIL | 数值、状态、质量、资源或执行合同失败 |
| BLOCKED | 资产/有效证据/窗口/能力缺失，不能作性能结论 |
| NO_BENEFIT | 试验有效，机会成本不足或候选未达收益门 |
| DEFERRED | 当前没有入口、需求或排期 |

在两次有依据的修改之后仍无正信号，给出负结果和退出理由。只有新的底层条件变化才讨论重开，不靠改名继续消耗 GPU。

### 18.6 组合实验只在单项成立后进行

例如尾窗跳过 A、512 行分片 B，应保留 A0B0、A1B0、A0B1、A1B1 四臂，分别看总耗时与实际高水位。尾窗先省掉大部分导入后，分片的新增 launch 成本和收益空间会变化。

草稿量化、Head2、动态 k 也有交互：更小草稿可能释放显存，Head2 又吃掉它；候选质量变化会改变最优 k。不能把各自独立百分比相乘生成总收益预测。胜出后再交 T55 调策略，并保留调策略前的单因素证据。

## 19. 不影响当前计划的执行安排

### 19.1 当前只做研究准备

本轮已完成的工作是读取、核对、预算和文档；未占用 RTX 4090。后续可以先做来源清单、CPU oracle、离线资产头解析和已有 trace 分析。这些准备不等待当前 GPU 队列，也不能反过来成为 M1、T53 或 LPW02 的必需前置。

正式队列仍是：

**M1 有效筛选/有界结案 → T53 当前二进制重测 → T52 前置及 LPW02。**

在 T53 完成之前，相关新候选没有最新热点数据就保持 NOT_RUN/DEFERRED。不得为了得到本文理想的附件字段重建 T53 二进制，不修改现行运行口径，不抢占已登记的训练/推断窗口。[P01] · [P02]

### 19.2 条件选择与建议预算

下表是未来研究的**停止预算建议**，不是新增预约或承诺排期。GPU 时间仅使用原计划之外已允许的空闲窗口。

| 阶段 | 推荐内容 | 建议预算上限/选择规则 |
|---|---|---|
| 准备 | G8-00、G8-01 CPU reader/ring、G8-03 文件/编码审计 | 0 GPU·h；缺真实输入时标记未验证 |
| 首个小原型 | G8-01 冷 DF2 whole-chunk guard | 约 0.5–1 GPU·h 方向筛选；不足以完成正式验收时明确另列 |
| 容量候选 | G8-02 分片 | 只有同范围内存需求才开；先正确性，再一个小窗口 |
| 草稿候选 | G8-03 先 selector-only | 有离线信号后一个有限 GPU 窗口；首轮不并做完整 Q4 body |
| 原任务候选 | G8-04/05/06 | 使用 T57/K13/K22/K20/K23 自己的预算与入门门 |
| 模型研究 | G8-07 | 无本地质量/算术闭包信号前，0 个整模型 GPU 原型 |
| 储备 | G8-08、额外 KV | DEFERRED |

每个包最多两轮数据驱动修改。筛选预算不是缩减 correctness 的理由；窗口不够就 BLOCKED/延期，不能把剩余测试记作通过。多个独立候选可并行读代码，单张 4090 的正式测量串行。

### 19.3 先解决最有确定性的一个问题

建议第一份后续实施任务只包含 G8-01：

1. 复核最新入口/容量合同；
2. 通过 CPU reader 与 ring 负控制；
3. 在隔离实验树做默认关闭的整块 guard；
4. 固定 A1/A5、目标 chunk、k 和数值，在一个合适长请求桶比较；
5. 形成首轮与后继状态、TTFT 和成本证据，决定继续或结案。

若它没有可测收益，下一步依据 T53 决定，不自动做 G8-02–08。若它有收益，也不要求等待 EXLR8 或 attention 移植才能独立采用。

## 20. 可直接交给后续 Agent 的任务简报

> 阅读本报告、当时最新 Lab AGENTS/STRATEGY/任务台账及相应源码。保持 A1/R3、单活跃会话、200K，沿用现行二进制/模型/数值身份合同。当前 M1→T53→T52/LPW02 队列不变，不修改生产配置，不给 T53 增加构建前置。
>
> 首个候选仅为 G8-01：从真正的冷启动 DFlash2 推测入口下传私有 prefill 模式；保留所有 target forward/taps、chunk、验证和采样；按 Df2::capacity、固定 B、W 和绝对 P 计算 safe_cut，只跳过完全落在安全范围前的整块 store_ctx。target capacity 和 draft capacity 分开验证。DSpark、loaded-but-disabled、append、Prefix restore 和活动换源走旧路径。
>
> 先给 CPU reader/ring oracle 和错误 guard 的负控制。确认可见 KV、首轮/后继 proposal、接受、目标状态与当前合同；只比最终 token 不足够。保持新特性默认关闭。在不冲突的窗口内，按相同身份做配对 TTFT、草稿导入成本、后续 ms/delivered-token 和实际峰值测量。
>
> 只交付这个候选的最小代码、必要测试、原始结果、开关/回退和继续/退出结论。不要顺便改草稿量化、目标 attention、target tmax、动态 k、词表、Prefix 或 EXLR8 loader。完整验收不足则明确 NOT_RUN/BLOCKED；有效试验无收益则 NO_BENEFIT。两轮有依据修订仍无信号即停。

### 本报告完成的核验与尚未验证的边界

- 已核对固定引擎、Lab、gr8 源码与上述 14 份既有方案，完成实现归属、内存公式和资产身份交叉审阅。
- 本轮实际运行了上游打包器的 CPU 合成自检：tools/ink2_pack_dflash2.py --self-test，退出 0，输出 q4_nmse=0.008788、synth_ratio=3.103x。它只证明该版本合成输入下的 pack 自检通过，**不证明真实 A5 接受率、目标质量、4090 kernel 或整包加载正确**。[G17]
- 历史 GPU 数据均明确保留版本和条件；未将 CI、编译、CPU oracle 或上游 5090 结果冒充本项目实机验证。
- 本轮未修改工程源码、正式任务台账、队列、模型资产或生产参数。所有新增性能、显存实测和采用结论仍待各实验按本文件进入。

## 21. 来源索引

所有固定源码链接指向本报告审阅的完整 SHA。GitHub PR 为讨论/结果来源，后续可能更新；实施时以本文固定代码为起点并核查增量。既有方案链接指向已归档文件。以下不是待办清单。

### 21.1 当前工程与正式计划

| 编号 | 来源 |
|---|---|
| [E00] | Engine 固定源码树 |
| [E01] | API engine：请求生命周期、草稿启用与服务行为 |
| [E02] | Model inkling：prefill、Spec 入口、循环和状态 |
| [E03] | Kernels inkling：KV、scratch 和 attention 调用 |
| [E04] | DFlash2：加载、逻辑权重、context 与 draft |
| [E05] | DSpark/Spec：容量、缓存、草稿分派与目标特征 |
| [E06] | Draft CUDA：reader、窗口、RoPE、selector |
| [E07] | Gemv/Gemm 类型、work items 与分派 |
| [E08] | Inkling CUDA：MoE、attention、residual 与卷积 |
| [E09] | GPU Graph 包装及捕获 |
| [E10] | 未合入 top-p cutoff PR #1 |
| [P00] | Lab 4090-report 固定源码树 |
| [P01] | STRATEGY：范围、队列和任务采用门 |
| [P02] | docs/07_tasks.md：状态、验收与负结果 |
| [P03] | Lab AGENTS：执行与 GPU 窗口合同 |
| [P04] | docs/04_astral_fork.md：已合入优化 |
| [P05] | T50 原始结果 |
| [P06] | K18 remeasure2 原始结果 |
| [P07] | docs/02_site_and_safety.md：既有硬件记录 |
| [P08] | 11-28 DFlash2/TensorFold 调研 |
| [P09] | docs/05_validation.md：数值与回归合同 |
| [P10] | docs/01_model.md：A1/A5 资产登记 |

### 21.2 gr8、格式和硬件

| 编号 | 来源 |
|---|---|
| [G00] | gr8 1.8.0 固定源码树 |
| [G01] | INKLING.md：配置、性能与内存口径 |
| [G02] | #615：早期 DFlash/量化/decode 基准 |
| [G03] | #640：compact/streaming prefill 与 sweep |
| [G04] | ink2_step：prefill、状态、dispatch、graph |
| [G05] | MXFP8 prefill：slot、事件、转换、MMA |
| [G06] | DFlash2 kernels：Q4、context、selector/DP |
| [G07] | Head2 shortlist 和候选重评分 |
| [G08] | Scheduler planner：成本与 k |
| [G09] | S2 native：冷 prefill 草稿上下文跳过 |
| [G10] | Prefix stash 与 DFlash2 context 下界 |
| [G11] | #692：prefill attention v2 |
| [G12] | #693：grouped decode attention |
| [G13] | Decode attention 实现 |
| [G14] | Prefill attention fast/FP8 实现 |
| [G15] | Depth residual / norm 实现 |
| [G16] | Inkling Rust loader、variant 与打包 |
| [G17] | DFlash2 packer 与 self-test |
| [G18] | trellis/pmcgx GPU 译码和重排 |
| [G19] | #695：DFlash 多会话与尾窗切片 |
| [G20] | #684：前缀/窗口与运行时更新 |
| [G21] | v2 loader plan |
| [G22] | Inkling KV/attention 存储结构 |
| [Q01] | EXLR8 FORMAT，固定 revision |
| [Q02] | 多 bank Inkling 权重模型卡 |
| [Q03] | 后发独立 bit225 模型卡 |
| [Q04] | 原始 A5 DFlash2 固定资产 |
| [Q05] | 多 bank bit225 manifest |
| [N01] | NVIDIA Ada Tuning Guide |
| [N02] | NVIDIA PTX ISA：MMA 指令合同 |

### 21.3 已比对的既有方案

| 编号 | 文档 |
|---|---|
| [L01] | KV Independent Exploration，2026-11-30 |
| [L02] | PDL/PTX Integrated Exploration，2026-11-30 |
| [L03] | Final Research Plan，2026-11-30 |
| [L04] | Task Quality and Reliability Supplement，2026-11-30 |
| [L05] | Architecture Research Directions，2026-11-30 |
| [L06] | PR2 Incremental Optimization，2026-11-29 |
| [L07] | Last Kernel Optimization |
| [L08] | CIRU Integration Exploration |
| [L09] | GN Data Movement Integration |
| [L10] | Vocabulary Compression |
| [L11] | DCA Integration |
| [L12] | Quantization / Context Implementation |
| [L13] | Mirage / TileLang / Basalt Integration |
| [L14] | Inkling Loop Model Extreme Research，2026-11-28 |



[E00]: https://github.com/lkyprogramer/inkling-4090-engine/tree/22aaababb46fd1619f4fefba6ba6746933f5f797
[E01]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/api/src/engine.rs
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels/src/inkling.rs
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dflash2.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/dspark.cu
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels/src/ops.rs
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/inkling.cu
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/gpu/src/graph.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/pull/1
[G00]: https://github.com/kindlingai/gr8/tree/8a6c3df7b539910335c14ff77de295faa6b0e39c
[G01]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/docs/INKLING.md
[G02]: https://github.com/kindlingai/gr8/pull/615
[G03]: https://github.com/kindlingai/gr8/pull/640
[G04]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/runtime/ink2_step.cuh
[G05]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_mxfp8_pf.cuh
[G06]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_dflash2.cuh
[G07]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_dflash2.cuh#L1810-L1954
[G08]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/scheduler-rs/src/planner.rs
[G09]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/runtime/s2/ink2_native.cuh#L524-L546
[G10]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/runtime/s2/ink2_native.cuh#L322-L365
[G11]: https://github.com/kindlingai/gr8/pull/692
[G12]: https://github.com/kindlingai/gr8/pull/693
[G13]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/attn/ink2_attn_dec_fast.cuh
[G14]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/attn/ink2_attn_tc_fast.cuh
[G15]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_norm_res.cuh
[G16]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/loader-rs/src/ink2.rs
[G17]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/tools/ink2_pack_dflash2.py
[G18]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_tr3_moe.cuh
[G19]: https://github.com/kindlingai/gr8/pull/695
[G20]: https://github.com/kindlingai/gr8/pull/684
[G21]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/loader-rs/src/v2plan.rs
[G22]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/attn/ink2_attn.cuh
[L01]: https://chatgpt.com/library?file_id=libfile_fde3_f-60d49b12acb08191b886f5014bccd51f_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L02]: https://chatgpt.com/library?file_id=libfile_fde3_f-1e81a33958988191a268fd6639c85ac6_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L03]: https://chatgpt.com/library?file_id=libfile_fde3_f-4706124705788191ab28ff358d90123a_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L04]: https://chatgpt.com/library?file_id=libfile_fde3_f-13ff18646a788191b2e0069329cc0d0c_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L05]: https://chatgpt.com/library?file_id=libfile_fde3_f-e204416723f48191b63ae84db63fd163_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L06]: https://chatgpt.com/library?file_id=libfile_fde3_f-28d9090273508191b3c78959358a95bb_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L07]: https://chatgpt.com/library?file_id=libfile_fde3_f-b1ff68af6a14819195d25f4af5110b3c_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L08]: https://chatgpt.com/library?file_id=libfile_fde3_f-fe7d97beb1ac8191adce6d85f5eae957_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L09]: https://chatgpt.com/library?file_id=libfile_fde3_f-d53f4924af748191b31ba9cbef2cebaa_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L10]: https://chatgpt.com/library?file_id=libfile_fde3_f-706f9423792c8191aaca1855e1dc616e_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L11]: https://chatgpt.com/library?file_id=libfile_fde3_f-02ec4f66791081919d69d58c5ddcb48a_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L12]: https://chatgpt.com/library?file_id=libfile_fde3_f-644a029ed0388191a091277d61143569_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L13]: https://chatgpt.com/library?file_id=libfile_fde3_f-9978da946558819189840b17c8e77e2e_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L14]: https://chatgpt.com/library?file_id=libfile_fde3_f-cc27ac1ffda88191b5535e3d9ae7f5ab_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[N01]: https://docs.nvidia.com/cuda/ada-tuning-guide/index.html
[N02]: https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#warp-level-matrix-instructions-mma
[P00]: https://github.com/lkyprogramer/CodexGame/tree/b5e8b9584195946478d72d2bdb660eeb707f6166
[P01]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md
[P02]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[P03]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/AGENTS.md
[P04]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md
[P05]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/tools/t50/results/t50.txt
[P06]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/tools/k18/results/remeasure2.txt
[P07]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/02_site_and_safety.md
[P08]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/research/20261128/dflash2.md
[P09]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[P10]: https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/01_model.md
[Q01]: https://github.com/kindlingai/exlr8/blob/94f7b9e887f505b40afa16499cab475ad9ad99da/FORMAT.md
[Q02]: https://huggingface.co/kindlingai/inkling-2-mini-exlr8-k2-k3-k4/blob/3037e66b3f01003ddf2c62b7e1d9469c59104609/README.md
[Q03]: https://huggingface.co/kindlingai/inkling-2-mini-exlr8-bit225/blob/13a7cf934dfa21be1c3bc897c76a3bc967bee98f/README.md
[Q04]: https://huggingface.co/incoai/Inkling-2-Mini-DFlash2/tree/4f9088ea66c21f2b99ed657d1941c306b03e84d2
[Q05]: https://huggingface.co/kindlingai/inkling-2-mini-exlr8-k2-k3-k4/blob/3037e66b3f01003ddf2c62b7e1d9469c59104609/manifests/exlr8-manifest-bit225.json
