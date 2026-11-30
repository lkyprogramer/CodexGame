# Inkling × RTX 4090：后续探索与优化最终方案（融合核验版）

> 2026-11-30 后续排期、29 实机核对及任务质量采用条件统一见[单卡研究总方案](inkling-4090-lab-v3.0/STRATEGY.md)。本文保留专题分析与原始假设。

## 基于 Astral 专用引擎、Lab v3.0.38、Gemini 实机调查与原始研究的完整决策

**日期：2026-11-30（北京时间）｜版本：2.0，融合核验完整版**  
**对象：单张 RTX 4090 24GB、约 64GB 系统内存、Inkling-2-Mini 专用 Astral Rust/CUDA fork。**  
**交付性质：方向决策与实验准入文档；不是本轮已经实现的优化，也不包含未经实测的性能承诺。**

> **核心决策：继续当前专用引擎，保留成本驱动的推测决策、K18注意力计算、K1/K13量化算术三条工程方向；GPU队列对齐M1 → T53 → T52前置探针。补入SWA空split、标量token写入、草稿shortlist、K16容量交换及合法局部融合的窄实验；2DSD与新表示保留条件入口。撤回没有当前实测支撑的绝对上限和组合提速承诺。**
>
> 本版可独立阅读和执行方向裁决，完整保留此前论文与项目的取舍。Gemini提供的新线索逐项吸收；其机器观测与性能预测按证据分级，未经验证不进入默认配置。

---

## 阅读导航

0. [本轮融合审计与变更决策](#0-本轮融合审计与变更决策)
1. [决策总表与范围](#1-决策总表与范围)
2. [当前基线与必须继承的实验结论](#2-当前基线与必须继承的实验结论)
3. [第一性原理：究竟有什么可以省](#3-第一性原理究竟有什么可以省)
4. [方向 A：按真实提交成本完成推测决策](#4-方向-a按真实提交成本完成推测决策)
5. [方向 B：重构长上下文注意力的计算单位](#5-方向-b重构长上下文注意力的计算单位)
6. [方向 C：完成 Prefill 与量化算术的联合优化](#6-方向-c完成-prefill-与量化算术的联合优化)
7. [方向 D：循环模型的有界研究](#7-方向-d循环模型的有界研究)
8. [条件性架构实验与显存生命周期](#8-条件性架构实验与显存生命周期)
9. [论文重新融合后的取舍](#9-论文重新融合后的取舍)
10. [项目与最新分支审计](#10-项目与最新分支审计)
11. [统一验证、实验顺序与停止规则](#11-统一验证实验顺序与停止规则)
12. [最终路线与尚未解决的问题](#12-最终路线与尚未解决的问题)
13. [固定证据与来源索引](#13-固定证据与来源索引)

## 0. 本轮融合审计与变更决策

### 0.1 本版取代什么，增加什么

本版以此前的完整架构研究稿为主稿，重新核实用户提供的 Gemini 文档包，并吸收已成立的增量。它是可以独立阅读、交给后续 AI 执行者使用的完整方向文档，不要求先读旧稿或 Gemini 文件。原有论文、项目、失败记录、数值合同和实验门继续保留；具体优先级以本版为准。[G00] [G01]

**需要修改完善，但不改成 Gemini 的五条大工程同时推进。**主要变化是：

1. 对齐 lab **v3.0.38**，将已经排入仓库的 **M1 筛选 → T53 当前版本重测 → T52 前置探针**作为 GPU 队列约束。
2. 增加两个源码确认的小候选：SWA 空 split 裁减、plain decode 仅写入一个 token。第二项需要真实存在的安全局部拷贝 API，不能直接复制 Gemini 的代码片段。
3. 补充 **K16 embedding 驻主机内存**的容量实验、**draft-only shortlist**的接受成本实验，以及**层内合法融合**的同步/收益审计。它们都有明确入口，不承诺零代价。
4. 更精确地定义 **K1 小行数 MoE**与 **K13 Prefill**的整数算术路线：保留 group16 scale，按实际 expert count 选择候选，区分新数值实现与旧版本逐位一致。
5. 保留 2DSD 的跨深度合批价值，同时纠正“严格三读变一读”“Inkling 已支持末遍 KV 共享”“4090 必然比 H100 更获益”等过度推论。
6. 补上 R3/R4 的因果、状态和成本合同，以及新 M1 数据任务中的 OOD 编码混淆；不据小模型或短文 KL 直接启动大模型训练。

### 0.2 Gemini 的实机访问提供了什么证据

上传包包含四份 Markdown，总计 68,418 bytes；没有附新的 `.nsys-rep`、CUDA events 原始输出、`nvidia-smi` 输出、可执行文件 hash、训练结果 JSON 或对应运行命令，也未包含其提及的 `external-research-index.md`。文档提到的服务器路径与进程观测，属于**用户提供的实机调查转述**。其中能与仓库固定执行记录对应的部分，按该记录的身份采用；其余保留为待补证线索，均不冒充本报告独立运行过的测量。[G01]

| 材料 | 此次能够确认的内容 | 尚不能确认的内容 |
|---|---|---|
| 四份 Gemini Markdown | 原文、结构、数值、代码位置、建议、文件 hash | 报告提及的服务器端未附原始文件 |
| 两个 GitHub 主仓库 | engine main 仍为 `6d735ca…`；lab 已到 `cec3db8…` / v3.0.38 | 用户服务器工作树、临时补丁、运行中二进制是否完全同身份 |
| Gemini 的 Xeon / PCIe Gen3 / 驱动 / CUDA / 可用内存摘要 | 与其方案的硬件假设一致，可以条件性分析 | 尚未由本报告直接查询；“当时可用55GiB”不能作为长期分配额度 |
| Gemini 的 T42 热点表 | 6.853/8.009ms、30.4%/37.9%等可对应仓库v3.0.33的`6ae0d2b`汇总 | 完整新trace未随包附带；不能当成当前`6d735ca` profile |
| M1 训练 | 最新提交确实加入了训练底座与测试，台账承认仍在调基线 | 文档所见运行进程不证明收敛、训练成功或 T37/T38 获益 |

尤其要保留两个年代的证据：公开 `dec1000.kernels.txt` 是 **799 kernels、busy 7.168 ms、span 8.082 ms**，identity对应`df7f95b…`；Gemini写的 **busy 6.853 ms、span 8.009 ms、NVFP4 30.4%/37.9%**可以对应任务台账中v3.0.33的`6ae0d2b`重测摘要。其991 kernels及推算当前约1,021 graph nodes，仍需完整trace/当前图清单核对。正确结论是**旧重测有摘要依据、不同原始文件属不同版本、当前HEAD尚待刷新**，不是把这些数据全部视为不可信。T53后将二进制、宏、资产、命令、trace与计时区间一起归档。[E01] [E16] [E34] [G02]

**本轮未连接用户的 4090、未执行其 GPU 实验、未中断训练、未修改生产代码。**本轮新增的确认来自上传文件、最新公开源码、官方文档、原始论文、算术复核与代码审计。下文所有新候选保持 NOT_RUN；源码存在的改进机会不等于已获得提速。

### 0.3 逐项融合裁决

| Gemini 建议或断言 | 裁决 | 最终处理及理由 |
|---|---|---|
| T53 当前 HEAD 重测 | **采纳并对齐** | 已是 v3.0.38 任务；M1 后、T52 LPW02 前执行，不另起一套 P0 基准 |
| 4090 不同累加精度的 Tensor Core 峰值不同 | **采纳事实** | NVIDIA 白皮书确认；作为候选筛选条件，不能换算成实际 2–4 倍提速 |
| 3.78 GB/token、249 tok/s 是绝对物理上限 | **纠正** | 漏算 controller 大头；静态逻辑字节也不是 DRAM counters，941 GB/s 不是全模型通用常数 |
| 空泡 14.4%、MoE 37.9% 就是当前瓶颈 | **纠正版本归属** | 相关份额可追溯`6ae0d2b`汇总；不能跨到当前HEAD套Amdahl，busy差值也不全是可回收launch成本 |
| SWA chunk_loop 按 capacity 过度发射 | **采纳候选** | 当前源码确认；缩减空 CTA，merge 原来已只合并有效 split，不能重复计算归约收益 |
| token 从 8 KiB 改成 4 B 拷贝 | **采纳并修订 API** | 当前 `DeviceViewMut` 没有其示例中的 `copy_from_slice`；需补安全范围拷贝并保留同步语义 |
| Host embedding 白赚492 MiB且零速度损失 | **采纳容量实验，撤回保证** | 当前 Q8 数据为469.31 MiB；PCIe 事务、延迟、并发读取、prefill 和 Graph 都需测 |
| C2 + draft temperature 是低风险必赚 | **改成条件性主候选** | 精确拒绝采样理论成立；实际 conditional q、候选选择与 RNG/状态合同未完成；温度改善也非必然 |
| 32K+16K draft shortlist | **新增条件入口** | 与失败 T26、延期 R16不同；只改 proposal 可保持目标语义，但接受率/召回下降会抵消 head 节省 |
| 一次把约1,021 launches砍到约500 | **拒绝此预测，保留局部融合** | 列出的四组数目加总也不支持该目标；多 CTA 全局依赖与 verify 历史写入不能忽略 |
| 576 CTA /128 SM =4.5 waves，所以损失10% | **拒绝该推导** | 真实 resident blocks/SM、资源与尾块工作量未知；直接把 grid72改64还会漏输出 |
| NVFP4 任意k32 INT8 MMA保持原数值 | **纠正算术** | 每16权重不同scale；不能合成一个32项整数结果后乘一次scale。见第6章 |
| FP16累加、FP8输入仍属100%无损 | **重新归类** | 通常属于N1或N2，不自动满足N0逐位等价；仍须通过G2及候选内部T45，两者也不能互相替代 |
| 2DSD 将 core DRAM严格降为1/3 | **保留机制，拒绝保证** | 跨 pass 合批真实存在；tile重读、expert count、分支废算与early coda决定实际收益 |
| R3 Jaccard可直接决定2DSD生死 | **扩展探针** | 除union外须测每expert行数、tile数、有效节点与提交成本；普通生成trace只给oracle线索 |
| R4 KL≤0.02 ⇒ ≤5 GPU·h能成功蒸馏 | **拒绝该推论** | 短文KL不能证明长文质量或可训练性，更不能证明训练预算；R4仅为机制探针 |
| 末遍KV共享8→4 ⇒注意力读取减半 | **拒绝等号** | 唯一存储可减少，多个visit仍分别读取；还改变原模型语义，W=0存在因果问题 |
| T52首轮改成R3→R2 | **不采纳替换** | 保留已冻结的 S11/W31、R1训练与R3主检验；R2可作为后续明确登记的新问题 |
| 400K/512K、KV4、多流平台、Host/SSD池 | **不进入本轮** | 与既定单session、200K、专用引擎范围冲突；保留相关文献分类，不扩工程范围 |
| Magnitude非推理引擎、无需研究 | **纠正项目身份** | 当前仓库就是推理引擎；有限成本表仍可借鉴，异构卸载平台不采用 |
| Plain185–195、Spec500–700等目标值 | **撤回性能承诺** | 混用基线、算术合同与互相影响的局部收益；改为当前版本的净收益采用门 |

来源对应：原方案 [G00]，Gemini README/路线/P0/P1 [G01] [G02] [G03] [G04]；源码与官方材料详见各章。这里的“拒绝”只针对具体论断，不扩大成整个研究方向不可能。

### 0.4 最重要的架构补充：先找资源交换，再选优化

后续候选并不正交：shortlist 会改变接受长度与专家分布，C2 会改变轨迹，新的 K18/K1 会改变最优 k，K16 释放内存却增加 PCIe 读，LPW 会改变草稿适配与上下文状态。正确融合方式是让它们共享**同一个目标身份、成本记录和采用门**，逐个确认增量，再验证组合。

最终选择可以写成：在指定请求桶、固定目标/质量合同与200K内存边界内，寻找最小请求时间；如果引入训练，则另报训练摊销。对 N2 模型研究，比较相同任务质量下的时间与资源 Pareto。本文不把局部百分点相加，也不把三种硬件峰值、两种目标模型和不同请求负载合成一个“终极 tok/s”。

## 1. 决策总表与范围

### 1.1 推荐投入顺序

以下字母仅为本报告组织方式，**不新建一套与现有 T/K/R 编号竞争的任务体系**。

| 顺位 | 方向 | 与既有计划关系 | 为什么现在值得做 | 最先需要回答的问题 |
|---|---|---|---|---|
| 0 | M1后执行已排入的T53；附必要成本/shape截面 | v3.0.38原队列；T42增量 | 最近完整热点表早于K19、DM-02、K13 step0、T50 | 当前各请求桶的时间与内存是否仍支持候选？ |
| 1 | A：请求级 plain / DSpark / DFlash2 与 k 的净收益决策 | 补齐 T21；承接 T43、T50 | 计划已有 plain 候选，当前默认实现仍主要按接受长度调 k | 哪些采样、长度、任务桶开草稿反而亏？ |
| 2 | B：GQA × verify rows 的 SM89 注意力 | 提升 K18 后续候选优先级 | 已有拆分证据指向多行计算成本，单纯加强加载的空间变小 | 能否在允许的数值合同下，用更适合 Tensor Core 的计算单位降低整轮成本？ |
| 3 | C：真实专家行数驱动的MoE / Prefill / INT8 MMA | K1/K10、K13、DM-03 | 目前只完成部分F32 projection和搬运修正，整数路径仍有待验候选 | group16、低M、转换与浮点累加合起来是否有净收益？ |
| 独立研究窗口 | M1筛选与D1：T52前置 → 条件性LPW03 | M1在调基线；T52尚未运行，依现有队列 | 先分清机制信号、可微参考与真实质量；无需重开动态深度 | 同一A4底座，深教师是否比浅教师提供可重复的额外价值？ |
| 附带或条件性 | SWA split、4B token、shortlist、局部融合、K16 | 现有执行器局部候选 | 由源码确认或外部实现启发，尚无本项目新性能结果 | 上界/内存需求成立吗，是否比现有路线便宜？ |
| 条件性 | A2 / D2：C2、A1 草稿自蒸馏、2DSD 有限分支 | CIRU、T43、R7 的后续 | 理论机制成立，但当前提案概率、训练资产和状态成本未闭合 | 收益来源是否真实存在，且超过新增工作量？ |
| 低优先、先反证 | E：已知 prompt 的跨 pass wavefront | 本报告的新结构假设 | 语义上可构造，不代表硬件上划算 | 与同 pass 的持久 tile 相比，跨 pass 是否真的少读权重、少花时间？ |

**不安排多个大改造同时争用一张卡。** CPU 依赖分析、数值 oracle、数据登记、源码审查可以并行；GPU 性能、训练和长文验证串行，保持可归因。

### 1.2 本轮继续遵守的边界

生产研究对象固定为当前 **A1、R=3、单 session、最长 200K**。专家、主投影与LM head等主要计算权重常驻GPU；“GPU常驻”不代表L2常驻。第8.5节的K16仅允许输入embedding只读查表作为条件容量实验，不推广到专家offload。允许修改底层CUDA、PTX、数据布局、调用图和模型研究代码，每类修改须明确数值与质量合同。[E01] [E02] [E03]

不将以下内容作为这次性能路线：256K 及以上扩容、远历史 KV4、为容量单独换权重、多模型/多租户平台、SSD 专家调入、驱动或固件改造、重新开展未有新证据的动态循环/JEV。所有测量保持现有驱动，不要求 root，不修改时钟、电压或功耗设置。

200K 是可用性上限，不是所有优化都必须在 200K 才有意义。短请求关注 TTFT 与首轮，长请求关注全局注意力和草稿状态；二者需要不同的有限分派策略。

### 1.3 证据层级

| 标记 | 含义 | 能支持什么 |
|---|---|---|
| 仓库实测 | 固定提交下保留的原始结果 | 仅该二进制、资产、负载、计时口径的结果 |
| 源码推导 | 从实际默认调用、分配公式、控制流推出 | 可证明结构与成本项；不能替代 GPU 时间 |
| 外部报告 | 原论文或作者仓库给出的结果 | 可建立机制假设；不能当作A1/4090实测 |
| 用户提供的机器调查转述 | Gemini文档的服务器观测，原始附件缺失 | 与固定仓库记录匹配的按其身份采用；其余待补证 |
| 本报告建议 | 综合上述材料的判断 | 必须经入口实验与停止规则验证 |
| 未确认 | 链接不可读、资产不匹配或只恢复到名称 | 不作为架构立项证据 |

本版继承上一轮对论文、项目和实验记录的固定版本审计，并新增逐份Gemini文档审查、最新仓库变更核验、SM89官方规格与相关代码复核。**没有访问用户服务器、运行4090、训练模型、修改引擎或复现外部跑分。**本地整数/浮点反例仅验证理论推导；对只能核实说明页的项目保留原证据边界。

## 2. 当前基线与必须继承的实验结论

### 2.1 固定快照

| 对象 | 本次固定身份 | 提交时间（北京时间） |
|---|---|---|
| CodexGame，`4090-report` | `cec3db8876e2e80a098a4f9b47f68c0f0159f5cf`，lab v3.0.38 | 2026-11-30 11:03:09 |
| inkling-4090-engine，`main` | `6d735ca80b4798a7c7e043257e217134e8fe2225` | 2026-11-30 04:54:49 |

本轮查询确认engine主线未变；lab相对旧稿`9f914f8…`前进一个提交，新增M1底座和T53编排，没有新的训练结论或T53跑分。下文旧实验仍引用当时固定SHA，新队列与M1引用v3.0.38；实施时若版本再次前进，先做差异与身份核验。[E28] [E29]

### 2.2 可以使用的性能数字

| 场景 | 仓库记录 | 证据边界 |
|---|---|---|
| T50 后 T14 | plain **150.5 tok/s**；DSpark **209.1 tok/s**；TTFT **68.5 / 68.7 ms** | `eda5256` 对应二进制的既有 T14 协议，非通用全场景平均 |
| T43 早期 mixed serving | DFlash2 + DSpark **257.6 tok/s** | 混合请求协议；不能与上一行直接相除归因 |
| 修正计时后的 200K，256 个输出 token | plain **84.2**；DFlash2 **181.0**；DSpark **139.0 tok/s** | `6ae0d2b`；同一测试文本，投机输出各与 plain 256/256 相同 |
| 同一 200K 记录的峰值 | DFlash2 **23566 MiB**；DSpark **24050 MiB** | 原始 `remeasure2.txt`；各为单草稿配置，不能推出双草稿常驻也能容纳 |
| T50，1K plain | greedy **147.6**；T=1 **144.8**；T=1、top_p=0.9 **139.4 tok/s** | 采样增加计算；尚非 mixed sampling 评估 |
| T50的投机采样接受率 | **32%–43%** | 两个prompt，T=.7/top_p=1与T=1/top_p=.9，各一个seed；不是top_p=.95的普遍结果 |

来源：[E01] [E11] [E12] [E13]。

**计时修正必须继承。** 原 `spec-generate` 用“总时间减另一次 Prefill”估算 decode，长 prompt 的 Prefill 波动污染短 decode 窗口。旧 200K 的 215.4、133.7、108.3 tok/s 等相关值已作废。64 输出 token 的修正值 192.5 与 256 输出 token 的 181.0 也是不同实验，不能混用。旧“约 9% 会话差异”和“端到端节省无法解释”不再是有效结论。[E01] [E12]

### 2.3 已完成的机制，不再包装为新方向

当前实现已有：SM89 专用路径、物理权重共享、CUDA Graph、GPU 专家分组、verify 内 expert union、NVFP4/Q8 专用算术、SoA 与异步搬运、SWA ring、global KV8、DSpark/DFlash2、请求开始时的长度路由、T45 decode=单行 verify、K18 四行共享 KV、K19 NVFP4 L1 no-allocate、DM-02 按真实行数搬运、K13 部分 F32 GEMM、T50 真实采样。[E05] [E06] [E07] [E08] [E09] [E10]

特别注意三个“计划与源码的差异”：

- `prefill` 的部分旧注释仍说每层回 host 做 grouping；默认实际走 GPU grouping。
- 旧说明中的“decode stays tensor cores”不能描述 T45 后默认 `launch_q_multi_t` 路径。
- T21 台账为 PASS，意味着已有实验阶段通过；**并不意味着任务描述中的全部成本策略已在当前默认策略闭合**。默认 burst 不用测得的 round 时间决定 plain/草稿选择。

### 2.4 已关闭、未完成与研究保留项

| 项目 | 当前状态 | 本报告决策 |
|---|---|---|
| K12 原 Q8 宽加载/小批 MMA 方案 | NO_BENEFIT | 不重复；新的数值路线必须说明与原失败机制的差别 |
| K14 SiTU/局部融合 | 按上界停止，未实现候选 | 单项仅约 1.4%；不是“写完后失败”，也不称数学上永远不能融合 |
| K15 split merge 融合 | 上界不足 | 保持关闭 |
| T26 草稿低位 head 筛选 | NO_BENEFIT | 不再以大词表为由原样重试 |
| T27 末层 coda Prefill 裁剪 | NO_BENEFIT | 草稿要全 prompt features，适用域受限 |
| T28 远块稀疏 | NO_BENEFIT | 远端质量分散；新 selector 不自动制造可稀疏性 |
| T33 / T34 | DEFERRED / NO_BENEFIT | 不重开串行浅循环自推测 |
| T47 路由后专家剪枝 | NO_BENEFIT | 达到速度门的档位出现较大 KL；不继续启发式扫参 |
| T39 step0 | NO_BENEFIT | T39-0/A 不继续；不能外推为所有量化误差均无研究价值 |
| T23 / T24 | 尚未完成 | 只保留执行映射/消息预计算的现有入口，先算上界 |
| K13 | 部分完成 | 剩余 INT8/shape 路线是当前可继续工作 |
| T25 | RUNNING；D 组已知 FAIL 保留 | 不宣称全部数值与长文质量已经证明 |
| T49 | 分组工具 PASS | 实际角色 E 集仍缺最终证据；synthetic KL 不是任务质量 |
| T51 | fail-closed 工具修复 PASS | 不重复旧工具故障；新路线复用已修验证器 |
| T52 | NOT_RUN | 原LPW前置与主比较不变，不跳到sidecar |
| M1 | harness进入仓库，仍调基线 | 审计OOD编码与对照，不称T37/T38已验证 |
| T53 | NOT_RUN，已排期 | M1筛选后、T52 LPW02前；不新增竞争基线队列 |
| R16 词表压缩 | DEFERRED | 真实 trace 和原重开条件未满足，不启训练 |

T47 的低侵入 r6/τ0.3 只有约 +2.7%，KL mean 0.0085；top6 约 +6.8%，KL 0.0161。记录只覆盖一份语料与每档一次，足以停止这一候选，不能证明所有训练式专家压缩都无效。[E14]

T39 改用同 NVFP4 权重的 F32 down teacher，未更接近参考。其停止依据用了 llama.cpp ub1/ub512 的差异尺度，而非本引擎重复噪声（后者为零）；仓库已记录这一规则解释。保留该证据边界，不将 NO_BENEFIT 扩大为“算术误差为零”。[E15]

## 3. 第一性原理：究竟有什么可以省

### 3.1 优化目标是有效工作完成时间

固定目标模型时，应最小化：

$$
T_{\rm request}
= T_{\rm prefill}
+ T_{\rm first\ round}
+ \sum_{r=2}^{R} C_{\rm round,r}
+ T_{\rm emit/protocol}.
$$

上式将首轮与后续轮次分开，emit/protocol仅计未被计算重叠隐藏的关键路径成本；实际总请求wall time为最终依据。不同 prompt 长度、生成长度、温度与草稿有不同最优点。仅提高一个孤立 GEMM 的 tok/s，不保证请求更快；改变模型或 tokenizer 后，token 也不再是可直接比较的单位。此时使用任务成功率、成功任务/总时间、输出字节/秒与完整延迟，并保留失败、超时的成本。

对固定模型的某类 kernel，可用资源约束思考其下界：

$$
T_{\rm kernel}\gtrsim
\max(T_{\rm memory},T_{\rm compute},T_{\rm issue})
+ T_{\rm exposed\ dependency}.
$$

这不是可精确相加的性能预测器。cache 命中、搬运重叠、寄存器和 occupancy 互相影响；“去掉计算”和“去掉加载”的测时变体只能帮助定位，不能将两者节省直接相加。

### 3.2 Inkling 的共享权重没有消除状态依赖

A1 的主要形状是 D=2304、24 物理层、Q24/KV8、head_dim=128、128 个专家取 8、FFN=1152；执行为：

$$
6\ {\rm prelude}+12\ {\rm core}\times3+6\ {\rm coda}=48\ {\rm visits}.
$$

每遍 core 从已保存的 prelude 表示重新开始，读取上一遍的 depth bank / bank_out，经 controller 影响 Q/K/V/FFN；不是将上遍末端 h 简单再传入同一个 core。48 个逻辑 visit 的 KV 和四处短卷积状态各自独立。全局 visit 8 个，SWA visit 40 个；模型还有相对位置、sink、output gate 等专用语义。[E03] [E05] [E24]

因此：

- 相同 expert ID 允许复用权重，不允许复用 expert 输出。
- 相同物理层不代表三遍 KV 相同。
- “先连续算某层三次，再去下一层”通常改变函数组合顺序。
- 同一个 KV head 对应三个 Q heads，**这是合法的计算复用维度**。
- 同一轮多个 verify rows 共享已提交前缀，**这是合法的批内复用维度**，且当前已实现一部分。

### 3.3 多行 verify 为什么不是免费

对 q 个候选行，专家权重访问涉及：

$$
U=\bigcup_{i=1}^{q}{\rm Top8}(h_i).
$$

已有实现对相同专家的多行共享加载，但 q 增大也可能增大 union。在独立、均匀选专家这个**仅供说明的假设**下：

$$
E[|U|]=128\left[1-(1-8/128)^q\right].
$$

q=8 时约 51.6 个专家，而单行是 8 个；真实分布相关性很强，必须测，不能把该数当成模型实测。这解释了为什么大 verify batch 的权重复用率、Tensor Core 利用率与接受长度需要联合优化。[E06] [E07]

A1 实际是混合量化：40 个 NVFP4 tensors、154 个 Q8_0 tensors，以及 F32/BF16 控制与投影张量；每 token 有 44 次 NVFP4 expert visits 和 4 次 Q8 expert visits。单个 NVFP4 expert 的 GU+down 约 4.2715 MiB，top8 约 34.1719 MiB/visit，Q8 LM head 约 469.31 MiB。**这些是表示与逻辑访问量，不是实测 DRAM bytes**，还需考虑 cache、union、重读、scales 和格式开销。[E03] [E05] [E07]

### 3.4 当前显存预算给架构设计的约束

以下为源码分配公式，假定 capacity=205824、Prefill tmax=2048；不是替代 `nvidia-smi`/allocator 的实测峰值。

| 分项 | 静态推导 |
|---|---:|
| 8 个 global slots 的 KV8 / token | `8 × 2 × (1024 + 8 × 4)` = **16896 B = 16.5 KiB** |
| 204800 token 的 global KV8 | **3.22265625 GiB** |
| capacity=205824 的 global KV8 | **3316.5 MiB** |
| 40 个 SWA ring | 每 slot 为 3072 行，合计 **480 MiB** |
| target conv 历史 | **3.65625 MiB** |
| target scratch 与 split workspace | 约 **1116.483 MiB** |
| DSpark global cache | 约 **804.0625 MiB** |
| DSpark 两个 local rings | **16 MiB** |
| 每个 Spec 的 target features | **72 MiB** |
| 每个 Spec 的 k7 verify hist | **9.75 MiB** |

SWA ring 不是理想的 1024 行：实际为窗口加 Prefill/verify 临时空间，再对齐。模型文件大小也不是 GPU 总常驻量；加载器可能保存不同表示的 side projections，CUDA Graph/driver 还有静态公式不能完全说明的分配。[E05] [E08] [E10]

`enable_spec_alt` 会创建第二套完整 Spec：draft 权重、KV、features、history、logits 和 graph 不是免费共享。**200K 的单草稿峰值已经很高，不能以“两个草稿都分别能跑”推断双驻可行。**

这决定了新增方案优先选择：单份布局、有限 scratch、一次只驻留适配该请求区间的草稿；如果需要额外内存，先证明该内存买回了多少时间。不要默认给整个核心再复制一份 3–4 GiB 布局。

### 3.5 所有路线使用同一组收益账本

对占当前请求时间 f 的阶段，局部加速 s，增加其他开销 o：

$$
S_{\rm total}=
\frac{1}{(1-f)+f/s+o}.
$$

这里 o 按原请求时间归一化。f 必须来自同版本、同负载的当前 profile；不能使用旧 T42 的份额给新主线报收益。

以 K18 旧拆分为例，64K FP8、8 行、每全局 slot：base 896.6 µs，noload 626.9，nocomp 239.0，2 行/CTA 1065.5，GK4 890.0。它支持“计算形式值得研究”，但 noload 有不同寄存器/栈行为，nocomp 有死代码消除，**不等于硬件计数器给出的精确 70%/27% 分账**。[E01]

### 3.6 三种数值合同加一种采样合同

| 合同 | 允许的改动 | 采用要求 |
|---|---|---|
| N0：当前二进制逐位等价 | 地址计算、单份布局、搬运、保持完整算术顺序的特化 | 新旧输出/状态逐位一致；包含形状、Graph、拒绝/回滚路径 |
| N1：同一模型数学定义的新数值实现 | Tensor Core 输入转换、累加树、激活表示改变 | 对当前基线单独验收误差/质量；候选内部重新建立 T45；不得称跨版本 bit-exact |
| N2：模型或策略改变 | SQ 新权重、LoRA、LoopCD、不同深度、强制思考预算 | 独立资产、独立质量与成本 Pareto；不能算原 A1 等价加速 |
| P：固定目标分布的采样正确性 | C1 或 C2 等提案/接受机制 | 明确目标 p、真实提案 q、有限精度和 RNG；“同分布”与“同 seed 路径”分开 |

N1 通过误差门，不自动证明“原模型分布完全相同”。P 合同针对所声明的 canonical target p；若前向数值变了，p 的身份也变。这个区别是后续架构能安全演进的基础。


### 3.7 4090 的真实算力约束：采用规格，不采用峰值外推

NVIDIA Ada 白皮书 V2.02 的 RTX 4090 表明确区分累加类型。以下取**非稀疏、标称 boost 时钟下的峰值**，不是这台服务器的可持续实测：[H04]

| 操作类型 | 标称 dense 峰值 |
|---|---:|
| FP16/BF16 输入、FP32 累加 | 165.2 TFLOPS |
| FP16 输入、FP16 累加 | 330.3 TFLOPS |
| FP8 输入、FP32 累加 | 330.3 TFLOPS |
| FP8 输入、FP16 累加 | 660.6 TFLOPS |
| INT8 输入、INT32 累加 | 660.6 TOPS |

这支持把 K13 的候选扩展到不同算术路径，却不证明当前 mma3 正以165.2 TFLOPS饱和运行。低M、解包、scale、激活转换、SMEM搬运、寄存器和归约可能先成为限制。FP16分段累加再晋升F32，仍改变舍入与溢出行为；FP8激活也不是原F16激活的无损编码。把“存储权重没改”当成“模型输出逐位没变”是错误的。

若只把占总时间 f 的部分提高2倍，理想整体加速仍是 `1/(1-f/2)`。即使暂用 Gemini 的旧份额62.8%作**假设演示**，全部该部分恰好提高2倍且没有新开销，整体也约1.46倍，而非2倍；该份额本身还须由当前T53/profile确认。这只是 Amdahl 推导，不是 Prefill 预测。

硬件身份分两层登记：官方规格确认 RTX4090 的 SM89、128SM、72MiB L2、1008GB/s标称显存带宽；服务器实际 CPU、协商 PCIe 速率、驱动、编译器和时钟记录由执行窗口补齐。Gemini 转述的 PCIe Gen3 x16 若成立，会加强“权重常驻GPU、CPU只做小规模或阶段性传输”的决策，但不能从一次空闲/可用内存截图推导长期可分配内存。[G02] [H01] [H04]

### 3.8 修正权重字节账本，避免把估算写成物理定律

由当前形状和表示可复核的**主要逻辑权重访问**如下，全部使用十进制MB；这不是 DRAM 流量统计，也未包含所有 side projection、norm、conv、activation 与 KV：[E03] [E05] [E07]

| 主要分项 | 推导 | MB/token |
|---|---|---:|
| NVFP4专家 | 44 visits ×8 experts ×`3×2304×1152×9/16` bytes | 1576.600 |
| Q8_0专家 | 4 visits ×8 experts ×`3×2304×1152×34/32` bytes | 270.729 |
| Q/K/V/relative/gate/O主投影 | `48×D×(3×3072+2×1024+384)×34/32` | 1368.687 |
| 目标LM head | `201024×2304×34/32` | 492.107 |
| 跨pass controller | 24受控visits ×4控制端口 ×`[(2D×64)+(2D×64)]×4` | 226.492 |
| Router | `48×2304×128×4` | 56.623 |
| **上述部分合计** | 尚未补齐全部其他小张量 | **3991.238** |

Gemini 把 controller/router/conv/norm 合计写成约65MB，但仅 controller 就约226.49MB。因此3.78GB的表不完整。纠正后也**不能**把 `3.991GB/941GB/s≈4.24ms` 或约236 tok/s宣布为新的绝对上限：重复访问可能命中L2，kernel内存在重读和事务放大，多阶段也有不同有效带宽。941.5GB/s是其用head逻辑bytes/时间得到的有效值，未证明全模型DRAM统一达到这个数字。[G02]

可执行的后续账本应同时保留三列：

1. **语义/表示 bytes**：理论需要哪些张量及其编码大小。
2. **实际指令和事务 bytes**：由SASS、load路径、tile重读与可用计数器解释。
3. **端到端关键路径时间**：包括解包、scale、依赖、空泡、状态维护与有效提交数。

没有 counters 时，报告“静态推导/受控消融”，不要把其改名为实测带宽。对跨pass复用尤其如此：整个core放不进L2，不代表每个controller或相邻stage都完全miss。

## 4. 方向 A：按真实提交成本完成推测决策

### 4.1 这是当前最明确的架构缺口

当前 `Policy` 默认 burst：初始 k=3、默认下界 k=2，主要根据全接受或早拒绝调节长度。记录了 round 时间，却不以它决定净收益。可选 model 策略考虑接受率与成本，但缺失表项使用包含 H100 经验值的 fallback，也不能选择 plain。两个草稿在请求开始按 `alt_from` 长度阈值选择，而非按照当前硬件成本选择。[E08] [E09]

T21 文档早已要求 plain 为显式候选。因此应做的是**补齐已有设计与当前实现之间的差距**，而非建设通用 scheduler。[E01]

### 4.2 正确的目标函数

最多 k 个草稿 token、随后一个纠正/bonus token，若不考虑 EOS 和输出截断：

$$
E[N(k)]=1+\sum_{j=1}^{k}P(A\ge j).
$$

$$
\tau(k,L,m)=
\frac{E[C_{\rm draft}+C_{\rm verify}+C_{\rm commit}
+C_{\rm sample}+C_{\rm control}]}{E[N(k)]}.
$$

m 是 drafter/采样模式，L 是当前长度。实际 EOS、max_tokens、取消和协议截断以真实发出的有效 token 计数；不能永远套用上式的 bonus。

各成本项必须按互斥区间计量。当前round为 `forward → accept → conv_commit → store_ctx → draft`；forward内部已经调用sample。若verify时间包含完整forward，sample只能作为内部拆分，不能再次相加；`store_ctx`明确计入commit/state maintenance或单列draft-context ingest，不能漏掉。[E05] [E08]

选择目标是最小化 `ms/committed_token`，并考虑首轮/Prefill 成本与请求剩余长度。不能只最大化接受率；更大的 batch 可能激活更多 expert、更重的 attention、更贵的 head。也不能把每个位置的无条件平均接受率直接相乘，应用观察到的 prefix survival 或正确条件概率。

### 4.3 最小架构：有限策略表和当前执行器

只需要四个具体对象：

| 对象 | 保存内容 | 边界 |
|---|---|---|
| ExecutionIdentity | target/draft hash、binary、GPU/driver、kernel开关、cache格式、采样语义、策略版本 | 身份不符的成本不能复用 |
| CostTable | ctx、k、模式、有效专家行数等桶的 measured round cost | 没测过的桶不得用 H100 数字伪装为4090结果 |
| RequestDecision | plain / 某一草稿；使用的 k 集合；内存可行性 | 一次请求的可用执行配置有限 |
| RoundObservation | 提交数、首拒位置、各阶段时间、union、状态维护成本 | 只更新当前模式内已验证的策略 |

下图与本节的逐轮调k/单向退出首先用于greedy/C1。回路只改变当前激活草稿的k，跨模式切换另受状态条件约束；C2首版使用第4.6节的固定请求内策略。

```mermaid
flowchart TD
    I["固定资产和数值身份"] --> T["当前4090成本表"]
    T --> D{"请求级选择"}
    D --> P["Plain"]
    D --> S["选定草稿与k"]
    S --> V["验证并提交"]
    V --> O["成本与接受观测"]
    O --> K{"继续草稿？"}
    K -->|"是：调整k"| S
    K -->|"否：单向退出"| P
```

**模式切换不是免费操作。** plain `step` 使用 `SpecIo::none`，不采集草稿所需四个 taps，也不维护 draft KV；未激活的 alternate draft 同样不会自动跟进。最小实现优先采用：

1. 请求开始时选择 plain、DSpark 或 DFlash2，先检查峰值内存。候选集只包含已就绪的路径；若需要装载权重或新建草稿状态，计入TTFT。首版可按启动配置分开运行，200K保留单草稿，不为成本决策强制双驻。
2. 在同一草稿内调 k。
3. 若实测持续亏损，可单向退出到 plain。
4. 只有完整计算过补齐 taps/KV、重建草稿上下文的时间，才研究再次进入草稿或切换草稿。

不能把“target KV 还在”当成“所有 drafter 状态仍然有效”。[E05] [E08]

**当前plain还要区分两种配置。**未装载Spec的plain，与已装载Spec但`use_draft=false`的plain，Prefill成本不同：后者仍会采集taps，并逐chunk执行`store_ctx`，权重与缓存驻留也仍在。成本表和基准必须分别登记。若要让请求级plain真正跳过草稿Prefill，需要显式门控这条路径，并保留重新进入草稿时的重建成本；不能把一个API布尔值当成全部草稿成本归零。[E05] [E26]

### 4.4 先补什么观测

保留 greedy 对照，增加 T50 已支持参数的真实 mixed sampling。开发集选择至少覆盖：短/长代码、自然语言、结构化输出；1K、8K、32K、64K、128K 和接近 200K 中的代表桶。先小规模识别分界，再按准入风险扩大，不做所有参数的笛卡尔积。

每个 round 至少记录：

- draft、verify、accept/sample、commit、host exposed 时间；整体 wall time 是裁决依据。
- 实际 k、有效 rows、prefix accepted、纠正与 bonus、实际输出数。
- 每 visit 的 expert union 与 count 直方图；统计用诊断模式，不把同步日志放入正式计时。
- 上下文和采样配置、策略初态、是否复用前一请求 policy。
- 额外 drafter Prefill/首轮及内存成本。

当前 `reset` 不重置策略历史，基准必须明确是“新 policy”“固定 warm state”还是“真实连续请求”。这可以是有意设计，但不允许在 A/B 中不对称使用。[E08]

### 4.5 C1 接受率的概率上界

T50 当前使用 greedy draft 对 sampled target 做等值前缀接受。给定历史 h，草稿确定性输出 d，目标抽取 X：

$$
X\sim p(\cdot\mid h),\qquad P({\rm accept}\mid h)=p(d\mid h).
$$

最佳确定性提案上界是 `max_x p(x|h)`。因此，先测三个量：

| 量 | 解释 | 对应行动 |
|---|---|---|
| `p(d)` | 当前 C1 接受机会 | 不是单独的训练指标 |
| `max p` 与 `p(d)` 的差 | 草稿选错造成的空间 | 差大才优先考虑 A1 自蒸馏/草稿改进 |
| 真实 q 与 p 的 overlap | 随机提案可能增加的空间 | 需 q 真正定义且可计算，才进入 C2 |

如果 p 本身分散，而草稿已常命中 argmax，继续提高 greedy top-1 也无法消除随机采样的接受上限。对 draft logits 仅做正温度缩放、argmax 未变时，C1 的 d 不变，接受率也不变。Draft Calibration 的 full-q 结论不能直接套到当前 C1。[P08]

T50 纯采样自身在该 1K 测量中约多 0.13 ms/token，top_p 约多 0.40 ms/token；即使把后一项全部消除，相对该采样基线的吞吐上限也只有约 5.9%。这使“先修净收益决策”比“先重写整个采样 kernel”更有依据。这是由既有数字换算的上界，不是新的 profile。[E13]

### 4.6 C2：有理论依据，但须先通过准入审计

对真实抽样提案：

$$
D\sim q,\qquad a(D)=\min(1,p(D)/q(D)),
$$

$$
A=\sum_x\min(p(x),q(x))=1-\operatorname{TV}(p,q),
$$

$$
r(x)=\frac{[p(x)-q(x)]_+}{1-A}.
$$

接受部分的质量 `min(p,q)` 与拒绝修正质量 `[p-q]+` 相加得到 p。这是 C2 可能超过确定性 C1 的依据。[E17]

必须同时满足以下条件：

- **使用实际提案分布。** deterministic argmax 的 q 是点质量 δ_d；不能把它的 softmax(d) 当 q(d)。例如 p(d)=0.6、softmax(d)=0.9，误用比率会给出 2/3 的接受概率，而点质量提案的正确概率是 0.6。
- **逐位 conditional q 真实可计算。** DFlash2 的 pairwise walk 若按实际已抽出的前驱计算该行 scores 并抽样，可登记条件 q；先沿 greedy 前驱算完，再最后随机化，不能套同一个证明。
- **完整支持与截断。** temperature、softcap、top-k/top-p、候选筛选都属于 proposal 过程。既有 sparse-16 方案可以只存16个非零 q，但 residual 仍须覆盖全 target 支持。
- **树、best-of、anchor rewrite 有选择后分布。** 不能拿最后一次 softmax 代替最终选中 token 的生成概率。
- **拒绝后整套状态一致。** KV、conv、消息 bank、draft context、位置计数与 RNG 身份全部恢复到真实提交前缀。

CIRU 已经登记 sparse-16 C2，本报告只是提高其**诊断优先级**。先做离散小词表穷举/分布测试及离线 overlap 筛选，再做当前 A1 的 live round 验证。Trajectory replay 保留的是旧轨迹与 eligibility，不能作为新 proposal 策略的无偏速度证明。[E17] [P08] [P09]

**C2首版在一个请求内固定算法、drafter与k。**当前round尾部可能已产生下一份proposal；不能再依据该未提交proposal的IDs、q、expert union或相关timing选择k，却继续使用选择前的q ledger。后续若开放adaptive或退出，先证明决策仅依赖已提交历史、不读取未提交proposal信息，并定义outstanding ledger何时失效/重建；否则需要重新推导选择后的条件分布。这延续既有CIRU的保守入口，不把C1的动态策略自动推广到C2。[E17]

C2 保持目标分布，并不要求相同 seed 与 plain 的逐 token 路径一致。应保留 C1 作为有同 seed 合同的模式，C2 使用独立且明确的 RNG/验证合同，避免让同一 API 标志暗中改变承诺。

#### C2 首个实现必须补齐的具体接口合同

当前存储head为201,024行，**有效采样域是cfg.vocab=200,058**；padding行只能计入物理字节，不能进入softmax支持或shortlist合法ID。目标p沿用当前temperature/top_p语义，q沿用其实际候选筛选、softcap、校准与抽样顺序。[E03] [E05]

DFlash2在每一行依据**已实际抽出的前驱token**计算16候选修正分数，归一化并登记q，然后抽出本行token作为下一行前驱。DSpark相应维护实际抽样后的Markov state，top-K来自完整 `base+fold+bias` 分数。现有chance只是贪心获胜候选在稀疏softmax中的分数；当前贪心proposal的实际生成概率仍为1。[E08] [E09] [E36]

每份proposal ledger绑定：target/draft身份、已提交prefix、绝对位置、算法与校准参数、候选集合、实际条件q、RNG域、尝试/分支身份。至少分开proposal、accept、residual、bonus随机域；不同尝试/分支不得无意复用本应独立的随机量。

状态契约明确到行：接受j个候选时，当前verify已经消费并提交anchor及这j个候选对应的j+1行；输出的correction/bonus作为下一轮anchor，尚未由本轮target消费。`info`、pos、conv hist、已写未提交KV可见长度和store_ctx必须遵循这一约定。复用现有布局可以降低工程量，但不预承诺“全部零改动”。

候选依赖策略为什么危险，可用两符号反例说明：p=q=(1/2,1/2)，先抽proposal；抽到A就接受，抽到B就丢弃并重新从p输出，结果P(A)=3/4。真实系统未必采用此策略，但这个反例说明“验证器本来精确”不足以保护任意外围选择逻辑。

有限词表先用解析枚举证明概率质量守恒，再用Monte Carlo检验实现。覆盖重复ID、q=0/p=0、全接受、各位置拒绝、退化残差、top_p边界tie、NaN与故意错误q负控。χ²未拒绝只说明本次样本未发现偏差，不能代替证明；显著性、重复次数与多重检验规则提前固定。真实A1在独立live轨迹上测净成本，才决定是否替换某个C1桶。

### 4.7 当前 top_p 的精确定义不能省略

`astral_ink_sample` 用 26 次二分确定 logit 阈值，边界相同 logits 一并保留。它与某些“排序后取最短累计前缀”的 nucleus 实现，在边界 tie 或极近 logits 时不完全相同。T50 已验证的是本引擎定义下的 plain/spec 关系。[E06] [E13]

C2、外部 teacher 数据、分布 oracle 都使用这一声明后的 target p；若要更换 top_p 定义，单独版本化，并重新运行语义测试，不能视为纯性能重构。

### 4.8 A1 条件草稿：继承 T43，不新增草稿平台

值得检验的是：将当前量化 A1 的真实分布、实际使用温度、真实任务和执行成本作为草稿训练/校准对象，能否胜过当前通用资产。

第一轮不建议直接将 noisy wall time 塞进 RL。先做监督/校准与成本分桶：在相似接受率下比较 expert union、ctx、verify rows、head 与废弃节点成本，再决定是否存在稳定的成本偏好。最终 target 验证保持 A1 p，草稿本身可改变。

若两个候选都提高接受率，但一个增加训练、首轮、草稿和状态维护成本，应按部署请求的总时间裁决。训练摊销另报：

$$
N_{\rm break-even}\approx
T_{\rm train+collect+export}/\Delta T_{\rm request}.
$$

该式只用于估算时间回收，不代替质量或维护成本评估。

**方向 A 的采用门：**固定目标合同通过；heldout 请求的净时间至少达到现有项目性能门，关键长度/采样桶不出现未声明回退；不满足时保留当前实现或直接选 plain。当前的接受率数字不构成 C2 必然有益的证据。

### 4.9 采纳新线索：只缩小草稿 head 的 shortlist

这是 Gemini 值得补入旧主稿的一项**独立、可证伪的提案优化**。只改变草稿分布或确定性候选，不改 target 的完整词表与 tokenizer；因此不属于 R16 的词表/分词器改造。T26失败的是另一种低位head筛选办法，不能据此推断所有 shortlist 都无效，也不能因此免除新候选的上界计算。[G04] [E01] [E23]

Squid 的相关固定版本实际描述的是约 **32,834静态ID＋16,384动态ID**；其 Markov top-K、权重格式、原生target、硬件与当前引擎不同。没有一手证据证明这份词表在当前 A1 的所有代码、中文、数学、工具调用上“几乎100%覆盖”。不复制作者的吞吐或覆盖率保证。[R09] [R09L]

**先做离线筛选，随后才写GPU候选：**

| 阶段 | 必须产出 | 阻止继续的结果 |
|---|---|---|
| CPU/token审计 | 固定tokenizer/候选表hash；特殊token、代码/中英/工具字段覆盖；去重和动态区失效规则 | ID映射错误、数据泄漏、语言域明显缺失 |
| 当前轨迹诊断 | full-head草稿top1召回、真实target `p(d)`、条件分数分布；按任务/温度/长度分桶 | 只在训练语料高召回，heldout缺失；节省上界不足 |
| 相同精度小原型 | 同一Q8权重子集或索引读取；完整Markov/fold/bias仍计算；新增常驻和scratch账本 | 不连续gather/重复head副本吃掉收益 |
| Live A/B | 真实提案轨迹、prefix survival、head/verify/draft时间、有效输出时间 | head快而请求慢，或大幅提高错误提案成本 |

对当前Q8 head，按候选上限49,152行计算，紧凑数据约120.32MB、114.75MiB；完整物理矩阵为492.11MB、469.31MiB。有效token范围仍为200,058，不能把padded行纳入采样。这个差值只是**读取机会**，不是必然节省的时间。另存32K致密副本还会新增约76.5MiB常驻，需进入200K预算。若还将这份副本改成NVFP4，必须单独计其proposal变化与导出成本。

旧T26中head占比约4.77%，即使整段消失，其理想加速上界也只有约5.01%；若只省76%的head时间，约为3.76%，尚未扣除接受变化与索引成本。这组旧数据只用于提醒上界可能很窄；当前仍由T53相邻profile决定是否值得进入GPU实现，不能把plain的523µs直接套给任意k的spec round。[E01]

**正确性合同：**

- greedy/C1下，草稿只提供候选，最终完整target验证必须保持当前canonical输出；C1要求在既定RNG合同下与plain逐token一致。
- C2下，真实 q 就是在已声明 shortlist/support 上的完整条件提案，落在表外的 q=0；残差仍覆盖完整 target 支持。改变动态表或选择表内best-of都属于q过程的一部分。
- DSpark包含Markov state，DFlash2包含前驱相关修正；不得只对base logits取top-K后称为最终proposal概率。
- 动态词表在**已提交前缀**更新；reject/prune不应留下未提交token影响下一份q。动态区环形覆盖时同步清理membership，避免“seen为真但行已被覆盖”。

shortlist首轮只选一个草稿器、固定k与greedy/C1。通过收益门后才与C2组合；这样能分开“减少head工作”和“改变采样接受机制”的影响。

### 4.10 条件图、Prompt Lookup 与额外自精炼的投入顺序

**Conditional SWITCH 是可用的机制，不是速度目标。**官方资料确认 SWITCH 在CUDA12.8加入；在当前编译/驱动组合上仍须做最小SM89 capture/instantiate/launch测试。它不需要Hopper的PDL，但不能由“API存在”推断软件已经具备正确的可变k状态机。[H06]

当前已有按k捕获的round图，host控制的既有上界较小。先完成第4.3节有限成本表；只有新profile表明主机决策/同步成为可见瓶颈，才将同一策略迁入device。决策目标是 **期望提交数/实际整轮成本**，不是对 `chance_i` 求积后盲选最大k。后者只有在chance被校准为相关条件事件的概率时才具有相应含义。

C2仍遵守固定请求内模式的首版合同。Graph SWITCH不会消除“看了未提交proposal再选k”造成的选择偏差；要么决策只依赖合法已提交历史，要么重新定义proposal过程和概率账本。

**Prompt Lookup 可作为复制类负载的低成本条件候选。**优先限greedy，沿用现有验证器；命中时跳过的是草稿网络，target verify及必须的draft-context ingest仍需执行。现有round尾部已会产生下轮草稿，因此不能仅在host替换token就声称省掉草稿成本；必须显式处理已在途proposal、失效、重入和store_ctx。收益只在复制/编辑/引用桶统计，并保留未命中的索引开销。T>0首版关闭是缩小验证面，不意味着从数学上所有随机采样Prompt Lookup都不可能正确。[R09L] [E05] [E08]

JetSpec++的额外self-refinement、双流/SM切分也按同一账本处理：单4090上的两个任务争用显存带宽、SM、L2与workspace，不能继承第二GPU隐藏草稿时间的结果。先测整轮成本和acceptance的Pareto；在没有正上界前，不新增训练或并发执行框架。[P09]

## 5. 方向 B：重构长上下文注意力的计算单位

### 5.1 从“共享读取”推进到“共享计算组织”

当前 K18 一个 CTA 处理同一 Q head 的四个 verify rows，已经减少重复 KV 加载/解码。剩下可研究的单位是：

> **一个 KV head × 其三个 Q heads × 若干 verify rows × 一个 K/V tile。**

例如4个有效 rows形成12个 query vectors，8个rows形成24个；可以尝试映射到合适的 MMA tiles。注意这只是形状可行性：padding、causal mask、GQA head 重排、scale、softmax、PV、split merge 都有成本，不保证比 SIMT 快。[E06] [E10]

这条方向不需要删 token、改 KV 精度或改变 loop 数；它改变算术组织。它比当前引入熵解码更贴近 K18 发现的计算瓶颈。

### 5.2 合法的数据流与不能合并的部分

| 阶段 | 可以研究 | 必须保留 |
|---|---|---|
| KV8 load/decode | 三 Q heads、若干 rows 共用一份 tile；单次解码 | 每个 logical slot 的独立 K/V 与 scale |
| QKᵀ | SIMT、FP16/BF16/其他支持指令的有界候选 | 每 row/head 的 Q、相对位置规则、温度/缩放 |
| softmax | 融合、固定归约树、合法因果 tail | sink、mask、每 row 的归一化状态 |
| PV | 与概率/值布局联动，避免不必要回写 | 正确 V、每行累加次序的合同 |
| split merge | 固定分块与固定归约 | decode 与 verify 的 canonical 一致性 |

SWA 各行窗口边界不同，首轮先只做8个 global slots；不要同时把 global/SWA/prefill/decode 四条路径全改。Inkling 无 RoPE 并不意味着 attention 是普通无位置 dot product。[E03] [E06]

### 5.3 选择两个明确候选，不预设 Tensor Core 必赢

**B0：保持 N0 的 SIMT 整理。** 固定当前数学树，只消除确实重复的 decode/scale、地址或无效 live state。如果当前 SASS 没有可消除部分，结束这条，不扫大量参数。

**B1：进入 N1 的 MMA prototype。** 先选择一个全局 slot、一种 KV8 布局、固定 q/row tile，验证 F32 Q 转窄类型、scale 提前/后移、softmax/PV 累加变化各自产生的误差。权重/KV bytes 不变，不代表 logits 不变。

最重要的设计约束是：同一候选内部，对同一有效 row，不因 plain=1 行或 verify=8 行改变归约树、K 分块、scale 路径和算术类型。可以采用固定 microtile 并 mask 未使用行；但必须实测 padding 是否让单行 plain 太慢。若无法同时满足，不能用“平均误差很小”替代 T45 的 batch invariance。[E01] [E06]

如果坚持原二进制逐位不变，B1 的算术转换空间会明显收缩，不能先承诺有 TC 路线。若允许 N1，则须先过相对旧基线的数值/质量门，再建立新 canonical baseline；不能将 old plain 与 new verify 混用。

### 5.4 可借代码与不可复制的假设

LeanSonic 的真实生产 `inkling2_sm120.cu` 有 GQA Prefill TC attention，可读其 shared lifetime、近/远相对位置分段和寄存器组织；它的 decode/verify 也有四行共享 KV 的 SIMT 路径，并没有直接交付本项目所需的 exact TC decode。其 FP32 Q pack 到 F16 会更改数值。[R15]

LoomKV/ZipFusion 的“按消费者 fragment 组织压缩格式”可以转化为当前 KV8 layout 的设计方法，但不必增加熵压缩；H800/H100 的 TMA 依赖不能带入 SM89。[P02] [P05]

不能把三 Q heads 共用 KV 宣称为“三倍 DRAM 减少”：当前跨 CTA 访问可能已在 L2 命中。需要区分减少 global load 指令、减少 L2 流量和减少 DRAM 流量。

### 5.5 实验入口与停止条件

**入口：**在当前 SHA 上重新测长文 global attention 的调用加权时间、寄存器、spill、转换与矩阵/标量指令；旧 K18 拆分只用于产生候选。

**最小矩阵：**单slot pilot先覆盖1、4、8个有效行；4行是默认初始k=3的实际形状及R4 CTA边界。进入T45验收后覆盖所有实际启用的k+1行数，包括2、3、5、6、7；长文只选32K、64K、128K、200K中的代表组合，不做全部笛卡尔积。完整与不足tile、拒绝后继续、SWA边界邻接、Graph/eager均有对应case。先完成小长度oracle，再上长文，避免昂贵失败。

**裁决：**

- 比较完整 round 与请求，不只报单 slot µs。
- 若仅8行满接受时快，真实k/接受分布下无益，停止。
- 若显存增加使既有200K路径失效，除非同一候选给出通过验证的内存替代方案，否则不采用。
- 若通过数值门的最快候选仍未达到现有性能门，保留SIMT；不为“Tensor Core利用率”这个指标单独重写。
- B1改变当前热点后，才允许重新估算某些原本低上界的融合；旧K14不会自动复活。

这是最值得投入内核工程的方向之一，但目前只能承诺**机制与指令可研究**，不能承诺整个引擎再快多少倍。


## 6. 方向 C：完成 Prefill 与量化算术的联合优化

### 6.1 当前剩下的工作是什么

DM-02 已将 `gemm_mma3` activation staging 从固定搬满块改为真实 `ceil(count/8)`；K13 step0 已在 ≥1024 行使用 F32 GEMM，短形状保留旧实现。这些收益已进入基线。[E01] [E07] [E10]

当前 Prefill 默认仍消费 QAct 的 **F16 plane**，将 Q8/NVFP4 权重转成 F16，用 MMA/F32 accumulation。源码已有 INT8 `gemm_mma` 与流水变体，下一步是验证它们在当前真实 shape、scale 和质量条件下是否值得采用，而非从头开发一种通用 GEMM。

### 6.2 NVFP4 可以怎样使用整数硬件

E2M1 的数值乘二可以精确表示为 int8：

$$
u=2q\in\{0,\pm1,\pm2,\pm3,\pm4,\pm6,\pm8,\pm12\}.
$$

当前 QAct 的激活为 int8 a，对每16个元素：

$$
S_g=\sum_{i=0}^{15}u_i a_i,\qquad |S_g|\le16\times12\times128=24576.
$$

这一局部整数点积不会溢出 int32，也可精确转成 F32；正确映射的 INT8 MMA 与 dp4a 可得到同一个 `S_g`。Basalt 的 group16 helper 和当前原型都支持这一机制。[E07] [R07] [H02]

但是：

- NVFP4每16个权重的scale、QAct每32个激活的scale、per-expert scale仍在。
- 当前嵌套FMA、lane归约、split-K、requantization的顺序仍决定浮点结果。
- Prefill 从F16 activation换到int8 activation，输入数值已经改变。
- 一个E2M1 nibble不是一个有符号INT4数；直接用INT4指令会计算错误的函数。

因此首先研究**保留现有编码、优化组内整数计算与布局**，再单独判断是否接受N1激活变化。不能将“同样4 bit”当成能直接用native INT4的证明。

### 6.3 调度单位必须是每个专家的真实行数

verify总行数、Prefill chunk长度与每个专家的M不是同一个量。某个专家只有1–3行时，MMA padding、fragment装载和scale成本可能压倒吞吐优势；另一些高频专家则更适合MMA。

建议用当前路径的count直方图生成少量候选：

| 区域 | 候选 | 主要风险 |
|---|---|---|
| 极小count | 现有dp4a；cnt特化；可证明的activation共享 | shared copy/barrier成本大于节省 |
| 中小count | group16 INT8 MMA、有限row bucket | padding、scale FMA与寄存器占用 |
| 大count / dense | 当前mma3与经过数值验证的INT8路线 | Prefill质量、split-K、激活转换成本 |
| 大F32控制投影 | 保留K13已验证分派 | 不回滚为全shape统一GEMM |

Atomic Engine few-row MMQ可借格式与stage/row bucket联合选择，Basalt可借group16算术；二者的激活格式、搬运方式与当前实现不同。ManyGlue的union/dp4a本体已重叠，剩下可检查的是activation staging及cnt对应的live registers。[R02] [R07] [R08]

第一轮只选当前耗时最大的两三个真实shape桶；不建设全空间autotuner。局部样本必须由真实router输出产生，而非只给所有专家人为满M。

### 6.4 单份权重布局优先于第二份展开缓存

本项目更值得研究的组合是：

> **同一份紧凑权重布局 + 按消费者tile顺序排放 + 解包/scale/activation staging协同。**

收益必须扣除所有影响：权重预处理时间、常驻bytes、不同count路径的地址成本、draft与target共享关系、加载与导出兼容性。

LeanSonic的额外gate/up stage-cache每层约324MiB，12个物理core层约3888MiB；不能照搬到当前200K预算。可先尝试单份编码的可逆重排，或极小热点副本；如果decode和prefill偏好的布局冲突，报告两侧时间和额外内存，不能只报Prefill胜出。[R15]

### 6.5 三项有条件的小实验

这些不是三条新增大主线，均从当前profile触发。

| 小实验 | 新证据入口 | 上界/停止规则 |
|---|---|---|
| NVFP4小行数activation暂存与cnt特化 | SASS确有重复load/无效accumulator，调用加权成本足够大 | load已命中L1不等于DRAM可省；加入copy/barrier后无净收益即停 |
| DM-03地址/解包/寄存器削减 | 实际SM89 SASS有可消除IMAD/IADD/PRMT或spill | global base保持64bit；仅可证明有界的局部offset改32bit；编译后代码不变则停 |
| 小immutable热点L2保留 | 真实重用距离与重复miss，且热点可放进有限预算 | 只有人工热cache有效、挤出长KV或无重复收益则停 |

跨pass L2保留已经存在于旧专题；只补测当前K19后的空间，不新建“循环L2运行时”。不要假设整个12层core或全部激活专家能留在4090的L2。AD102完整芯片的cache上限也不能替代当前device query。[E20] [E21] [R06] [P21] [H01]

### 6.6 Shifter：保留为模型数值分支，不挤占当前闭环

Shifter Quantization v2真正有价值的洞察是：**groupwise浮点scale可能阻止整条K维使用native整数累加，存储精度不等于算术效率。**SQ/SHI通过新的编码、共享位/位移、变基及校正乘积解决这个问题；这不是将A1的NVFP4 bytes重新解释一下。[P20]

若C路线确认scale/转换仍是主要成本，而且当前N0/N1路线无法解决，可以做一个明确的N2探针：

1. 固定一两个物理矩阵及其跨pass真实activation，比较当前表示与新表示的投影误差和完整算子时间。
2. 从同一冻结权重来源拟合，区分“重新量化”与“量化矩阵再量化”；后者不等于恢复原始精度。
3. 同时报compressed file、prepared planes、activation buffer、workspace与峰值；不能用磁盘bits宣称显存bits。
4. 明确旋转只放在线性边界，不能随意穿过SiTU、clipping、router或controller非线性。
5. 只有矩阵级信号成立，才考虑极少量层的模型消融，随后重新评估draft acceptance。

当前不建议全模型转SQ；此前量化专题、T31/R16的边界仍有效。论文中4090上的Qwen收益为方向提供硬件可能性，并不证明Inkling三遍误差传播与推测接受率能接受。

### 6.7 自动化优化应该如何落地

推荐将自动化限制在现有一个kernel family里：shape签名、可解释候选空间、编译产物、正确性oracle、性能裁决五件事。候选例如少量block/stage/count buckets，而不是让Agent自由重写整个后端。

每个候选必须产出：

```text
candidate identity
→ 实际选中的 SM89 code object
→ ptxas register/shared/spill
→ SASS 差异和预期机制
→ 输出与状态 oracle
→ 配对端到端结果
→ ACCEPT / NO_BENEFIT / INVALID / BLOCKED
```

CUDA-Rust的bounds、race、barrier和async生命周期思想可以借到局部合同；已有Rust host不会因为更换kernel语言自动更快。形式证明也必须绑定真实类型、索引、指令与编译假设。Lean里证明相同括号树恒等，不能自动证明CUDA fragment映射或F32→F16转换等价。[R05] [R15] [P27]

**方向C的采用门：**当前真实shape下的TTFT/Prefill有可重复净收益，decode与草稿不出现未声明退化，N0/N1与状态门成立；达到两轮有证据的修正后仍不过门，停止该kernel候选。

### 6.8 两个源码确认的小候选：保持范围与实际收益匹配

**候选一：SWA 的空 split。**当前 `forward` 已有 `span=min(capacity,n_swa)`，但 `chunk_loop` 分支却用 `capacity.div_ceil(ATT_CHUNK).min(graph_splits())`。在默认ATT_CHUNK=64、SWA=1024、足够大capacity且graph_splits=32时，可改为按span计算，将每行24×32 CTA缩成24×16 CTA。当前默认plain的decode_mt和verify都可能受益。[E05] [E06]

有效split仍处理同样的key分组；`attn_merge`原来已经最多合并16个有效split，因此这里只删除空CTA，不能把“merge再减半”加进收益。已分配workspace也不会因发射维度变化自动释放。

首轮检查短上下文、1024边界、SWA环回绕、ntok=1..8、splits<16/16/32、Graph/eager，比较对应slot输出与T45。修改之后重新捕获图或更新合法graph key；不复用记录了旧grid的图后声称测试了新路径。只在当前profile证实净收益时登记性能结果。

**候选二：plain step只写token[0]。**当前确实分配2048个i32、写首元素后复制整个8KiB。forward(ntok=1)的embedding只消费首元素，可研究一次4B写入。Gemini的 `view_mut(...).copy_from_slice(...)` 不能原样使用：当前 `DeviceViewMut`没有该方法。[E05] [E35]

实现边界是一个带范围检查、context绑定、原有legacy-stream同步语义的局部H2D接口，或等价的专用安全方法。不得为省时间删掉同步；主执行流为non-blocking，pageable host拷贝返回也不自动证明GPU可安全消费。reset未清token尾部，因此正确性来自“这一条路径只读首元素”，不能依赖不存在的reset清零。[E35]

这两项可在CPU阶段准备并随同既有回归验证，不应单独占用一轮大研究。T30旧记录的全部host copy/launch/read只有约22.4µs/step；4B替换仍有CUDA调用固定成本，不能预报大幅提升。性能合入仍遵守项目已有门，不以“零风险修复”绕过数值或性能裁决。[E01]

### 6.9 K1 的正确扩展：实际 expert count、完整覆盖与 group16 算术

Gemini 指出的 `astral_gemm_nvfp4_items` 中对cnt逐行计算，是可以研究的局部结构。下一步应继承第6.3节的count分档，比较dp4a、activation暂存、group16整数MMA，不以“ntok>=2就必须TC”作为分派规则。[E07] [G04]

**不能直接把grid72改成64。**当前每CTA覆盖32输出行，2304/32=72正好覆盖完整输出；保持原映射改成64会漏256行。576 CTA除以128SM得到4.5，只是CTA/SM比，不能证明真实4.5个执行wave和10%尾波损失。真实并发还受resident CTAs/SM、warp、寄存器、共享内存、不同CTA时长影响。任何新row tile都先证明完整、唯一覆盖，再查编译资源和时间。

**scale的16bit load不等于非合并访问。**相邻lane可能访问相邻scale；先看实际事务合并、LSU指令与cache命中，再判断4/8B向量读是否有益。K19已有L1 no-allocate，新L2 cache hint属于不同层级的小候选；必须在当前工具链编译出预期指令，并在真实冷/暖重用条件下验证，不能把Squid的CUDA13.4语法当作当前12.8路径直接可用。[E07] [E20] [R06] [R09L]

**group16不能省略。**设相邻两个16项整数dot为S0、S1，scale为s0、s1，正确贡献为 `s0*S0+s1*S1`。单个k32累加器只保存 `S0+S1`，通常无法恢复结果。例如两组scale为1与2：`(S0,S1)=(16,0)`与`(0,16)`的合并整数和都是16，正确结果却分别为16和32。这是CPU即可验证的反例。

合法候选是保留每group独立整数结果，例如硬件支持的k16形状或等价分离方案，再按要求恢复scale与浮点累加。其局部dot可精确，但替换现有lane FMA/归约树仍可能改变最终输出。不能通过“plain和verify都换新kernel”自动得到与旧A1基线逐位一致；G2质量验收也须独立完成。也不能只在strict开关下测正确性、却对另一条未验fast路径报速度。

首轮覆盖cnt=1..8全部实际值、包括5/7和非满row tile，使用真实router行索引，加入全零/边界scale/正负极值，检查整数dot、投影输出、整层与T45。新增MMA还要报告**有效MAC/发射MAC**、padding、每group scale指令、寄存器和spill。若提高TC利用率同时使单行plain或实际k分布更慢，就保留dp4a。

### 6.10 层内融合：按同步边界筛选，不按launch目标倒推设计

可以吸收“优先融合低工作量相邻阶段”的方向，但本项目不设“必须把launch减半”的目标。即使仅按Gemini自己的F1–F4表相加，削减也约336–360个，1,021减完仍为661–685，不能直接得到480–520；而且该计数还未区分plain和verify路径。[G04]

| 候选 | 可保留的研究空间 | 必须先解决的依赖 |
|---|---|---|
| msg/attn/FFN mix与局部norm | 共享已有向量、减少中间写回 | RMS全维归约、消息bank与当前残差的完整就绪 |
| controller down/combine/norm | producer epilogue与consumer可合法重叠部分 | 多CTA down的完整rank向量与后续全向量归约；block barrier不能替代grid barrier |
| MoE combine＋post-conv/residual | 每输出通道有清晰owner时融合 | 所有expert结果已完成、token因果conv、旧history先读后写 |
| conv_res＋conv_state | plain可研究共同写回 | verify有hist时原路径本就不做相同conv_state更新，不能沿用plain削减计数 |
| router＋grouping | top-k完成后减少小阶段开销 | 跨token QItem归组依赖全部router结果；多个CTA不能靠普通SMEM实现全局同步 |

在SM89上，安全选择包括保留两个kernel、用一个CTA承担完整小任务、证明可行的协同launch，或重新分配owner；各自都要计资源代价。简单把多个kernel体放进一个函数，或让尚未驻留CTA被spin barrier等待，可能导致竞争、死锁或严重占用率下降。未经同步证明不进入GPU性能计时。[E05] [E06] [H01]

实施只选**一组**当前profile显示值得做的候选，同时记录依赖图、每个buffer的读写者、同步域、寄存器/SMEM生命周期、算术顺序与hist/commit协议。以实际kernel busy、关键路径span、整轮和请求时间裁决；`span-busy`差值不能全部归因于launch开销，还可能含图依赖、复制、同步及profiling扰动。

原K14/K15上界不足的结论继续有效。只有本轮新profile或不同融合边界给出新上界，才重开对应候选；不把四个低上界项目换成“宏融合”名称就自动获得立项资格。全模型megakernel没有进入当前队列的证据，但H100上的负结果也不是所有SM89局部融合永远无效的定理。[P22]

## 7. 方向 D：循环模型的有界研究

### 7.1 先分开两个问题

- **执行研究：**固定R3与A1分布，如何更便宜地得到正确输出？方向A/B/C、条件性2DSD属于这一侧。
- **模型研究：**是否可以训练/编辑出更有效率的共享核心或浅深度变体？T52、LoopCD、控制张量编辑、MoLT/LoomFormer式结构研究属于这一侧。

第二类有可能打开更大空间，但它不能借用第一类的“无损提速”名称。相反，第一类已接近局部上界，也不构成盲目启动大训练的理由。

### 7.2 D1：保持T52的原资产和因果合同

Learning from Recurrence支持“深度产生的偏好可以写回共享计算”的假设，但论文的架构、训练和数据不等于Inkling。现有T52已将其收敛为≤10 GPU·h的入口，这是应保留的尺度。[P07] [E18]

**底座：**首选冻结A4原生packed experts；资源/可微性不足时，才转同一A4的明确量化副本。A1仍是当前生产对照，不能将A4研究结果减去A1分数来归因训练。

**参数：**物理core层6–17，Q/O线性投影LoRA r8，显式叶子名单，期望可训练参数 **1,032,192**。通用`q_proj/o_proj`别名可能包含output gate，必须审实际张量表，不能悄悄扩大实验对象。[E18]

**首轮对照：**

| 臂 | 教师 | 训练深度 | 作用 |
|---|---|---|---|
| B0 | 无新增训练 | 无 | 同底座原模型 |
| S11 | R1 | R1 | 普通同深度自蒸馏 |
| W31 | R3 | R1 | 深教师写回共享核心 |

既有H1主比较是 **R_E=3时W31对S11**；R1/R2是次要结果。不能看到某个深度分数更好后更换主指标。效率出口的深度、checkpoint和草稿方案在看最终测试前冻结。[E18]

### 7.3 进入顺序与为什么不能跳步

1. **LPW00：身份与数据合同。**同底座、同任务、同训练预算、分组切分train/dev/screen/test。
2. **LPW02：可微参考与资源。**packed输入梯度、量化expert反向、短序列完整步骤、重载与导出误差。不是“能forward就能train”。
3. **LPW01：真实深度信号。**原生R1/R2/R3任务结果，检查深教师净修复与新增错误；不能用深历史下的浅readout一致率代替原生少遍质量。
4. 前三项成立后才 **LPW03：受限双臂训练**。采集、训练和评估一起纳入GPU预算，不仅统计SGD时间。

A4量化副本训练出的delta，如果导出时又读回原生权重做merge，会变成跨底座迁移；必须与未加delta的同一路径配对，不能称原训练模型的等价导出。Unsloth已有相关packed支持与限制，应继承既有核实，不能假设全部从零，也不能假设所有真实模型梯度已验证。[E18] [E19]

### 7.4 理论速度上限并没有看起来那么大

忽略非core成本差异，仅按visit数：

- R3：48 visits。
- R2：36 visits，理想同成本加速上界约 **1.33×**。
- R1：24 visits，理想约 **2×**。

这是结构比例，不是延迟预测；controller、全局attention数、cache量、路由和训练后的行为都会改变。更关键的是：已有草稿taps绑定R3的[5,23,41,48]，少遍不能直接沿用。**R2 plain应与当前R3+最佳草稿比较，而非只与R3 plain比较。**浅模型如果失去推测收益，可能总体更慢。[E05] [E08] [E18]

短pilot只回答“是否值得继续”；无法用128题证明2个百分点非劣。既有LPW已给出配对非劣、功效和预算条件；预算不够时记证据不足，不把“不显著下降”写为“质量不降”。

### 7.5 D2：2DSD值得研究，但先做可行性审计

本次固定2DSD main已包含Inkling路径；补读batch runner确认它确实在同一物理层批处理不同pass的节点。[R01B] 它与被否决的串行T34有实质差异：

- 训练早深度条件drafter。
- 将token×depth节点组织成有限分支。
- 浅层不一致后保留旧suffix为frozen path，允许后续promotion回收工作，或fork新路径。
- 只有完整最终深度、连续parent链才提交。

其潜在优势来自**调度并行性、候选合批与部分工作回收**，不是少算最终目标所需的遍数。一个物理层函数调用不等于一次DRAM读取；tiles、QItem拆组、early-coda与废弃分支都必须计账。公开Inkling主入口保持per-loop KV，R4共享另属模型干预。[R01] [R01B] [R01D]

#### 资产与对照问题

公开Inkling实验使用同一varloop资产家族、H100；R3的3.71×相对official plain，而official MTP已是2.77×。两者相除约1.34，且运行时不同，不能把3.71×当成相对当前4090专用引擎的增量。[R01]

资产身份还需进一步区分：2DSD锁定HF revision `657b53ba5da7baefe9ff15dca5cd25f5bd3dbaa2`，本项目固定A4为 `91a57fe2b779bbd12c0f74d1f518cbd5b84e8d0d`。未经权重/config hash对照，不能视为完全同身份；revision不同也不证明权重一定不同。用户此前提供的[HF集合][R01H]现已列出varloop DSpark/DFlash2/DFlash资产，但集合本身不提供对当前A1的兼容性证明。

固定model registry里A1没有配套drafter；公开depth-conditioned feature接口[2,7,12,17,22]与当前native taps[5,23,41,48]不同。不能直接加载公开资产就宣布A1适配完成。训练、采集和feature输出的成本先测，不能套用其他模型shared-KV训练的GPU小时。

#### 状态比一个hidden向量复杂

| 状态 | 必须保存/重建的内容 |
|---|---|
| 节点 | parent、position、已完成depth、taps、分支身份 |
| prelude与消息 | 每token起点、上遍bank、partial状态 |
| KV | 按logical slot/pass plane，前缀+自身祖先可见 |
| 短conv | 四处各自历史，兄弟不能互相污染 |
| early coda | R1/R2 readout所需独立coda历史 |
| commit/rollback | target与draft的完整状态、RNG和连续路径 |

按当前KV8每global visit 2112B/token估算，若R1/R2各增加一份early-coda全局历史，200K约额外0.79GiB；这是条件式下界，还没含local/conv、分支、features、draft与workspace。当前余量不支持把它当免费附件。[E05] [R01]

#### 首个实验只回答四个问题

1. 当前A1上，promotion能回收多少已完成loop cells？
2. 被剪掉的节点、early coda、额外head与draft多花多少？
3. 合批是否减少实际权重读取，还是更大的expert union抵消收益？
4. 与当前最强R3+DSpark/DFlash2相比，每提交token的总时间还有多大上界？

先做小规模轨迹与oracle成本审计。只有正上界、匹配资产、训练资源及状态容量都成立，才在现有Rust/CUDA执行器中做8K内有限分支原型；1D/2D对照固定同target、同精度、同kernel和drafter合同。短文原型通过不自动证明200K可用；不移植整个vLLM运行时，不重开原T34。

2DSD的神经suffix也不是普遍full-q：当前实现通常是one-hot/argmax提案，浅层review后的anchor另带概率来源。它的sampling实现再次说明“保存softmax”不等于“知道实际proposal distribution”。[R01]

### 7.6 更长期的循环机制研究：按可回答的问题组织

| 研究问题 | 适用材料 | 最小可证伪实验 | 当前归属 |
|---|---|---|---|
| 后遍贡献是否包含首遍不可恢复的新信息？ | Goodfire、Learning from Recurrence | 同前缀因果patch、port消融、预测残差与真实任务修复 | R11、T37、T52 |
| 好处来自参数共享，还是更深/更窄/更多专家？ | LoopTitan、Scaling Looped MoE | 匹配参数/FLOPs/KV/优化器的非循环对照 | T37/T38、M1 |
| depth-bank的动态读写哪些必须保留？ | Google DCA、LoomFormer | 静态/动态路由分别训练；控制memory traffic | R13、T40 |
| 限定控制delta能否修复已观测故障？ | Self-Rewriting、RSI线索 | 固定R3、独立任务、带保留项的小参数编辑 | R15，低于T52 |
| 一个新的循环架构能否获得更好的质量/硬件成本？ | MoLT、HF小模型实验 | 先在小模型验证信息流，再测完整硬件账本 | M1，不改生产A1 |

不要由异常大激活维度、cosine收敛或门值小就直接删方向/跳pass。相关性不是因果贡献，tanh controller也不自动满足收缩映射条件。缓存复用、近似更新或固定点外推若改变p，归N2并重新训练/验证。

### 7.7 RSI材料的具体证据边界

本轮找到了 `eelbaz/Recursive-Self-Improving-Loopers` 原仓库，固定提交见[R20]。它的FP-Solve阶段可以无标签做控制张量拟合；后续GSPO明确读取`r["answer"]`，所以整个流程不能称无标签。

公开结果与同提交gate规则尚未对应：当前规则允许单regime最多掉2题，但JSON中gen0→gen1的RK2约38/64→34/64仍标accepted；gen2→gen3总correct从118降到114仍标accepted。单GPU静态路径也只产生一个regime文件，后续却读取三个。没有运行该程序，不能把静态问题扩大为所有版本都不可能运行。

这些事实只说明**当前发布材料不足以认证宣传结果**，可能缺配置或运行版本；不推断作者动机。其“小参数控制编辑”可以作为R15的机制线索，但没有理由插队T52，更不构成单4090十分钟递归提升的可靠承诺。

### 7.8 M1 的新进展，以及先修正实验解释的地方

v3.0.38加入了 M1 model/data/train/tests。它是 D256、pre/core/coda=2/4/2、E32 top2的小型机制实验，包含T37的none/stateless/append/mismatch/ledger等对照、Muon/AdamW以及若干深浅/非循环shape；**没有可核实的训练结果，也没有已实现的Gram梯度合并选项**。不能把“M1代码进入仓库”写成“T37/T38均完成或有效”。[E28] [E30] [E31] [E32] [E33]

其默认数据为32节点随机重命名单环、两次打乱的边表、16个k-hop问题。序列长度193、800步、batch128对应约 **19,763,200个处理token**；这既不是已完成的训练量，也不是自然语言百兆token预训练证据。记录实际完成步数、有效监督位置、采集/评估时间；提前发散不能仍按配置上限报告完成量。

**最值得修订的混淆是OOD编码。**训练k=1..4，OOD k=5/6，输入却使用独立的 `HOP0+k` token。OOD的5/6跳控制token没有作为训练输入得到相应语义监督。因而低分可能来自“读不懂新控制符”，不能直接归因于更长链条推理失败，更不能据此否决ledger信息流。[E31]

保留当前实验与其局限，下一轮冻结新数据版本后考虑两个互补对照：

- 用训练已覆盖的可组合编码表示hop，让长路径和新符号分开；或先用已见hop测试新图/节点数/路径分布。
- 多query的teacher forcing会暴露此前query答案，加入query位置分层及单query对照，避免辅助答案成为未声明的捷径。

现有测试包含grouped-expert对照、baseline causal/cache、B=0等价、局部ledger读写与跨pass梯度检查，这些有价值；后续还需覆盖非零ledger下的因果性和cache语义。它们不替代A4 packed量化可微参考。当前审计环境缺torch/transformers，**本轮只审源文件，没有运行这些M1测试**。[E33]

执行者还要冻结其实际依赖版本：代码调用Transformers模型与私有integration，必须登记Transformers commit、torch/CUDA、args、seed、数据版本、参数/FLOPs/KV与实测成本。不能只凭`deep16s`的名字宣称预算已经匹配。M1用于判断哪个机制值得进入更贵的参考实验，不直接证明26B循环模型的质量或推理提速。

### 7.9 R3：把路由相关性探针升级为真实tile成本探针

保留现有T15 trace，统计同token跨pass和邻近token的expert Jaccard、top8/9 margin、输入差异。**额外增加每expert实际行数n_e、padding、QItem或MMA tile数与实际dispatch**，这样才与K1、2DSD相连。[E05] [E07] [E24]

当前QItem最多容纳8行。12行全部落到同一个expert时，也至少形成两个item；低union不等于一次读取。在给定row tile b下，`sum_e ceil(n_e/b)`比单独的union更接近读取组数，但实际N/K分块、cache和kernel路径仍要计入。超过8行还可能切入另一条Prefill/MMA路径，不能自动继承当前T45合同。

独立均匀top8仅作为sanity check时，k=4/6/8的理想三组union比 `U(3k)/(3U(k))` 约为 **0.790/0.713/0.651**。因此“独立路由就几乎无复用”也过强；反过来，高重合率不保证足够加速。真实结论来自实际分支、tile和请求耗时，而非任意一个Jaccard阈值。

分两级取数：普通AR轨迹提供低成本oracle线索；真实2DSD候选轨迹才能包含错误分支、early-coda、promotion、padding与丢弃工作。使用前者的报告必须标“上界/代理”，不能以“预估core bytes减少30%”代替2D原型的净收益验收。诊断模式与正式计时隔离，禁用不必要lens只降低探针成本，不使其成为零成本。

### 7.10 R4：共享KV是单独的模型干预，不能夹带进无损2DSD

本轮补读2DSD固定源码确认：公开Inkling主入口 `inkling2_kv_window` **只接受native/per-loop KV**；低层reference有实验共享参数，但要求W≥1、未提交路径受窗口限制，prompt另按不共享路径处理。论文对其他循环架构的共享实验，不能冒充当前公开Inkling路径已验证的默认功能。[R01D] [R01T]

R4仍可按原Lab合同独立研究，限定core全局物理层L11/L17，SWA与不涉及的状态继续按原合同。其slot映射确为L11的11/29/41、L17的17/35/47；这些是slot ID，不能与1-based visit混用。[E24]

| 臂 | 改变的语义 | 必须声明 |
|---|---|---|
| A：原生 | 各pass独立KV与conv | 作为当前目标对照 |
| B：末pass远历史 | 早pass读取已完成最终pass的远历史，近期候选仍独立 | 哪些位置已提交、window边界、当前token自有K/V、各pass conv、Prefill/verify调度 |
| C：首pass共享 | 后pass读取首pass的K/V，可按合同跳后续K/V计算 | pass>0条件、K/V conv是否跳过、SWA与其他conv独立、Prefill一致性 |

**因果先于KL。**对正在处理的位置t，末pass共享只能访问已经存在且合法可见的历史。Gemini的 `j<=t-W` 在W=0时包含t；早pass此时尚没有末pass当前t的KV，不能靠换指针读取。至少要将当前token与已提交历史明确分开；这也不等于公开2DSD的W≥1实现。

Prefill更复杂：若整chunk按pass执行且chunk>W，早pass的后半row可能需要本chunk尚未完成末pass的前半row。第一版应先写逐token因果oracle，再明确选择：只在decode共享并单列目标定义，或证明chunk/窗口/已完成前缀约束满足，或实现并验证新的因果排程。verify中的未提交候选同样不能伪装成已经完成的末pass历史。R4是执行新模型干预的实验，不能称“只读探针”。

两个core global物理层三份远历史改一份，在定义完整且实现正确时，可使长期唯一global存储从8份趋近4份，另加近期窗口与元数据。**但8个global visits仍有不同Q并分别执行attention。**共享存储并不自动减半查询次数、DRAM扫描或延迟；若要宣称带宽下降，另需合法并行加载复用或实际cache/counter证据。

8K内低KL、少复读只能帮助筛选。`KL<=0.02`无法推出LoRA可恢复，更不能推出≤5 GPU·h成功或400K可部署。后续仍用既有质量门、长文与任务对照，独立N2资产命名。当前200K容量已满足，所以R4的机制价值可以保留，容量收益本身不使其插队工程主线。

## 8. 条件性架构实验与显存生命周期

### 8.1 新假设：已知prompt的跨pass wavefront

Prefill拥有全部输入token，因而有一种语义上可构造的排程：

| tick | 可以就绪的cohorts |
|---|---|
| 0 | pass0(tile0) |
| 1 | pass0(tile1)、pass1(tile0) |
| 2 | pass0(tile2)、pass1(tile1)、pass2(tile0) |

每个cohort仍按原层序执行；同一pass的历史、conv连续性和上一pass的bank依赖必须先满足。只有物理权重相同且输入已就绪的matmul行可以合并。该方案不适用于未知未来token的普通自回归生成，也不允许改变48次visit的语义。

**为什么暂不建议立即实现：**

当前mma3每64行M tile重新读取权重。把三遍的行concat，tile数量没有自动减少；单pass2048行已经提供行内复用。

一个反例是为了维持现有workspace，将每cohort降为640，三份合计1920行：

- dense weight tile总数仍约`3N/64`。
- prelude/coda调用次数增至原来的约3.2倍。
- 总layer-chain数量可增加至原来的约1.6倍。

若保持每cohort2048行，live scratch显著增加，200K显存约束更难满足。上述为调度近似推导，不是执行测试。[E05] [E07]

**准入仅做CPU成本/依赖实验：**

比较原调度、同pass的weight-stationary/persistent M tile、跨pass wavefront三臂。只有第三臂在相同内存预算下比第二臂还省真实bytes或关键路径，才把收益归因于“跨pass”。否则应将成果留在普通Prefill kernel中，不建循环调度框架。

### 8.2 有条件的phase-specific scratch

现有target scratch约1.09GiB，很多数组按Prefill tmax分配后常驻。若B/C的新kernel确实需要少量额外workspace，可以审查prefill结束后哪些区域的生命周期不再重叠。

只做**固定模型、固定阶段的静态arena/alias**：

- 从真实read/write DAG证明buffer最后使用点。
- CUDA Graph捕获的是地址；重用前检查所有可能重放图及异步未完成操作。
- target bank、Spec features、conv hist、未提交KV行分别记owner与epoch。
- 不将“当前暂时没有读”当成“后续拒绝、切k、reset时不会读”。
- 若减小tmax释放ring/scratch，必须将Prefill变慢与graph数量增加一起计账。

这可以为新的局部算法腾空间，但**当前200K能跑本身不足以让arena改造成为独立P0**。不扩展成多模型显存管理器。

### 8.3 LoomKV系为何降为储备

当前A1的global缓存已是FP8，并已达到本轮200K上限。按LoomKV报告的FP8存储比例0.85–0.87粗估，对3.22GiB global部分理论只省约0.42–0.48GiB，未计码本、索引、碎片、buffer和decode。BF16约29%的比例不能直接套在这里。[P02]

LoomKV在H800上使用的TMA、约2.5GB额外Tier缓冲、DRAM/SSD历史复用场景，与本项目当前单session内存路径不同；其容量临界吞吐倍数不能解释为单路decode倍数。更重要的是，论文在部分FP8比较里已经失去kernel领先，而K18当前更偏计算成本。[P02]

因此保留以下最小价值：

- codec格式应面向实际GPU消费者；存储无损不等于attention结果逐位相同。
- 若将来出现**本轮范围内**的明确内存压力，先对真实KV8/scale做熵与净内存测量。
- 若压缩产生的解码计算大于节省的传输，不进入GPU融合。
- GPU/RAM/SSD历史层级仅在真实复用负载出现时另议，不预建本轮用不到的池。

GAAC可作BF16 codec参考，SplitZip最新已有FP8支持、偏传输，ZipFusion可读寄存器解压融合；三者均不能替代Inkling专用mask、conv、loop状态与草稿回滚验证。[P03] [P04] [P05]

### 8.4 服务合同问题保留记录，不挤占性能主线

当前每个服务请求开头reset，没有跨请求session/prefix checkpoint；GPU可能先提交一个完整投机round，host再按stop/max_tokens截断对外输出。这种“已提交历史长于实际输出”的状态问题，在**未来持久会话、保存/恢复或跨请求复用**前必须解决。[E05] [E08] [E26]

跨delta的stop前缀是另一项**当前streaming协议风险**：发现完整stop后只能截断当前delta，先前已发出的前缀不能撤回。它不依赖未来持久会话才出现，应作为独立协议问题保留记录。[E27]

当前研究不据此建设持久会话平台，也不将其算作decode提速。若实验新增跨round分支/取消/恢复，就先补相应状态合同；否则保持局部研究范围。


### 8.5 K16：为200K余量研究输入embedding驻主机内存

**此处只研究输入embedding的只读查表，专家、投影、LM head等主要计算权重仍常驻GPU。**它是一个窄的容量交换候选，不建设通用权重offload后端。Gemini补充了合理方向，但数值和实现需要修正。[G03]

当前Q8_0 embedding大小为：

`201024×2304×34/32 = 492,106,752 bytes = 469.309570 MiB`。

净回收最多接近469.31MiB，再减GPU staging/cache与新增元数据；不是492MiB。以旧200K DSpark实测24050MiB作**纯容量算例**，不增加别的内存时约为23580.69MiB；这不保证当前峰值、所有草稿配置或系统显存波动下无OOM，也不能同时把这份余量支付给shortlist副本、2DSD状态和TC workspace。[E12]

Mapped pinned在理论上可以保持原始Q8 bytes与dequant算术，稳定映射地址也可被Graph引用。但当前 `GemvMatrix`拥有的是 `DeviceBuffer`，释放路径为device free，不能将host pointer直接塞进去。需要专门的RAII类型、host/device映射指针、正确free-host、context与图生命周期、分配失败回退。建议仅扩展embedding storage接口，不泛化所有权重。[E10] [E35] [E37]

**不接受“2.45KB/PCIe带宽=0.2µs，所以零损失”。**带宽除法只估payload下限；小读事务往返、访问合并、NUMA、分页映射和并发度仍在。target与两种草稿都消费embedding，单位有效输出token可能不止一次读取。CUDA官方也把离散GPU zero-copy限定为依访问形态而定的优化。[H05]

建议先做两臂：VRAM原版、全表mapped pinned；只有后者值得进一步优化时才加入有界staging/热点行cache第三臂。固定token与草稿轨迹，测embedding kernel、TTFT、Prefill、整轮、实际峰值与锁页内存；包括短请求和200K、两种草稿、Graph/eager及重置。

采用理由应写成“用可接受的延迟代价解除某项已观测内存约束”，或“测得无可辨识退化并增加余量”。没有明确资源需求或回归过大就保持VRAM。当前服务器报告的55GiB可用RAM不作为全部可锁页额度。

### 8.6 前缀恢复为什么不能只按KV压缩字节计算

Gemini提出的LoomKV Host前缀恢复方向，在未来出现真实复用负载时有研究价值；但“100K只要约110ms、因此200倍TTFT”的计算遗漏了完整恢复合同，不能作为当前路线收益。[G02] [P02]

Inkling持久会话的最小状态不只有global KV，还涉及SWA有效窗口、四处conv、位置与cache格式、模型/loop/数值身份，以及草稿features/KV/Markov状态、最后已消费token和已发出token边界。部分target scratch可以重建，不应全量无脑保存；必须从读写依赖证明哪些可省、哪些必须恢复。若省掉drafter状态，重建时间仍要计入TTFT。[E05] [E08] [E09] [E26]

恢复时间至少分解为命中查找、状态读取/解码、PCIe传输、设备布局恢复、草稿重建及首轮；还要考虑原始保存成本与内存占用。当前每请求reset、stop/max_tokens边界与未来持续状态的差异，也必须先解决。NoRoPE不消除prefix依赖，KV逐bit恢复不自动等于整引擎可正确续算。

因此本轮维持“真实复用需求出现再立项”的结论。不新增55GiB缓存池、SSD层或连续批平台，也不以未来400万token缓存容量重排当前单session的内核研究。将来进入时，先做单前缀、单目标、完整状态的保存/恢复oracle，再考虑codec。

## 9. 论文重新融合后的取舍

### 9.1 对循环与推测的重新判断

| 来源 | 实际机制与证据 | 对当前项目的决策 |
|---|---|---|
| **LoopCD — 2610.02185v1** [P01] | logit模式为`(1+ω)z_R−ωz_b`；hidden模式经过非线性coda，与logit模式不等价。改变目标分布 | 独立质量候选。extra coda、draft失配与输出长度纳入成本；不能称原A1免费提速 |
| **2DSD最新Inkling实现** [R01] | depth条件草稿、token×depth树、promotion/fork、最终深度提交；varloop家族/H100 | 条件性D2。与串行T34不同，但资产revision、early-coda状态、废算及4090成本需先成立 |
| **Learning from Recurrence — 2611.33468v1** [P07] | 深教师生成文本，completion-only CE写回共享core；架构注入条件影响效果 | T52。保留深/浅教师等预算双臂，不用论文结论跳过A4探针 |
| **Draft Calibration — 2611.33111v1** [P08] | 对实际概率proposal调整温度，提高p/q重叠；replay是离线代理 | 先区分C1与C2；C1 argmax不变时无直接接受收益，在线验证不可省 |
| **JetSpec++ — 2610.19792v2** [P09] | 前瞻多结果、anchor修正、feature adapter；主要pipeline用第二GPU；Appendix F.3使用δ提案 | 可借成本/提案语义，不采用双GPU隐藏草稿收益，不凭softmax推导full-q |
| **LoopTitan — 2611.34821v1** [P10] | 匹配预算的深窄非循环MoE对照，分解形状、有效深度与参数重访 | 给M1设置反混淆对照；不证明所有recurrence无用，也不支持共享参数直接等于更快 |
| **Scaling Looped MoE — 2611.34276v1** [P11] | 注入、保留系数、边界归一化、prelude-coda残差和专家参数再分配共同训练 | R13/M1。与LoopTitan设定不同；不能推理时直接替换Inkling controller |
| **Training-Free Looped Transformers — 2605.23872v1** [P12] | 将冻结block残差看作更新场，添加阻尼子步；购买额外计算 | 属质量/计算交换；“免训练”不等于少计算，KV之外还需完整conv/message语义 |
| **LoomFormer — 2611.30634v2** [P13] | matrix memory上的读写与Q/K/V/O端口重接，需训练；实际推理并非普遍更快 | 已有R11/R13/T37/T40。先研究静态/动态端口必要性，不插入冻结A1 |
| **MoLT — 2611.34923v1** [P14] | 训练新的Mixture-of-Loops架构及特定KV依赖形式 | M1背景。不能删Inkling跨pass消息后宣称等价 |
| **Google DCA博客，11-23** [P15] | 深度残差混合及Q/K/V分离；明确提及Inkling相关结构 | 解释当前信息流。DCA首遍来源分数复用已NO_BENEFIT，不因博客重新立项 |
| **Self-Rewriting — 2611.21885v2** [P16] | 模型写程序编辑权重，经前向评估选择；编辑目标与编辑者更新是两回事 | R15小范围候选；无梯度不等于没有搜索/训练成本，不认证自动递归增强 |
| **Maco-RL — 2611.34703v1** [P17] | 多任务agent RL、任务配额、异步陈旧度控制、Tri-Buffer；History重跑当前policy rollout | 借数据分层与奖励审计；其万级GPU小时训练不构成4090在线RL路线 |
| **Goodfire Inkling解释，11-20** [P25] | 比较raw/tuned/coda lens、depth-routing与大幅值方向 | 用于因果patch设计；top-50概率覆盖不是推测top-1接受率 |
| **dlouapre交互实验** [P26] | 小参数模型区分多步组合计算与事实记忆，受课程/门初始化影响 | T37实验素材；不是证明大模型无限增加loop必然变强的论文 |

**融合后的研究问题应变得更窄：**一类问“怎样用更少的真实执行成本得到同一目标分布”，另一类问“深度提供的信息能否在匹配预算下写入更有效的模型”。不要让论文中的训练效率、任务质量、容量和decode吞吐混成一个“加速倍数”。

### 9.2 KV与上下文：区分四类机制

| 来源 | 机制类别 | 当前判断 |
|---|---|---|
| **LoomKV — 2611.32954v1** [P02] | 无损表示＋GPU融合＋跨层级生命周期 | 架构资料价值高；本轮FP8、200K已满足、无分层复用负载，降为条件性储备 |
| **GAAC — 2610.38210** [P03] | BF16指数冗余编码、fused attention | 可读codec与fallback；当前代码目标BF16/GB10，不能直接迁移FP8 Inkling |
| **SplitZip — 2605.01708v4** [P04] | GPU codec，主要减少KV传输；代码新增FP8 E4M3/E5M2 | 若未来有真实迁移路径可借；本轮不是decode计算加速方案 |
| **ZipFusion — 2610.33719v1** [P05] | register解压与attention消费布局协同 | 借布局原则，不搬H100性能数字 |
| **CompilerKV — 2602.08686v4** [P06] | 离线编译head可靠度/风险表，Prefill token选择，删除不可逆 | 是有损token压缩，不是一般CUDA编译器，也不是可恢复Hot/Cold缓存；当前T28负结果不被自动推翻 |
| **Letting Models Manage Their Own Context — 2611.34147v1** [P23] | 模型调用context编辑API，后缀KV复用明确允许近似 | 前缀改变会改变后缀状态；NoRoPE也不能使其自动精确。真实编辑需求出现再考虑T29 |
| **HiPerfCC-KVCache — 2611.28702v1** [P24] | 机密计算环境的KV传输、加密bounce与锁竞争优化 | H200/Blackwell特定系统问题；当前4090不存在对应证据，不套吞吐倍数 |
| **KIVI / TurboQuant / CacheGen** [P28] [P29] [P30] | 低位/向量量化或有损编码与传输 | 本轮补核原始摘要与机制身份，未重新复现；仅作有损/无损分类背景，不新增KV4任务 |

CompilerKV有两处必须纠正：最新版v4的“512/32K≈1.56%”指Prefill保留比例，生成KV仍继续增长；其局部风险界不是任意prompt与全生成过程的零质量损失保证。离线查表这个工程方法可以用于方向A的成本先验，但不能继承其KV删除算法的收益数字。[P06]

同样，LoomKV的存储逐bit恢复与Pool Mode的最终attention输出逐bit一致是不同问题。所有KV格式研究都要声明“恢复哪个张量、保留哪一种算术顺序”。

### 9.3 底层执行与硬件：逐项拆掉不成立的迁移

| 来源 | 对本项目有用的部分 | 不直接采用的原因 |
|---|---|---|
| **Shifter Quantization — 2611.33080v2** [P20] | 识别scale与整数K归约之间的矛盾；区分存储位宽与operand位宽 | 新量化/变基/激活方案，不是原A1无损kernel替换 |
| **BRAID-MoE — 2611.32572v1** [P19] | 依赖图、producer/consumer epilogue与可重叠工作 | 改router输入与残差结构，主要收益来自跨卡EP；质量训练与速度重放实验不能拼为等质量直接提速 |
| **Loop-PP — 2611.30581v1** [P18] | visit语义DAG、物理参数与逻辑状态分离、静态调度 | 多卡训练系统；不支持将每层连续执行R次替代完整pass顺序 |
| **CUDA Locality Domains — 2611.07535v2** [P21] | memory/compute绑定、错配负控、固定tile与重新调tile的因果对照 | B300双die、不同CUDA平台；不是4090驱动/NUMA优化配方 |
| **Understanding GPU Megakernels — 2611.00495v1** [P22] | release/acquire、admission、register/shared生命周期与收益归因 | H100比较中使用PDL，SM89不可用；persistent不保证优于当前Graph |
| **Provably Safe GPU Kernels / CUDA-Rust** [P27] [R05] | bounds/race/barrier/async的可检查合同，避免运行时安全开销 | preview安全证明不等于算法、浮点或最终机器码性能证明；B200 TMA/TMEM示例不可直搬 |

SM89可以使用dp4a、普通cp.async、合适的INT8/FP16/BF16/FP8 MMA；不能使用Hopper/Blackwell的TMA、cluster/DSMEM、PDL、TMEM、tcgen05、原生block-scaled FP4。PTX与SASS也不同，最后以当前工具链实际生成的SM89 code object为准。[H01] [H02] [H03]

“最底层权限”让我们能检查并修改这些细节，并不使硬件具有新指令。它提高的是研究深度，不是允许省掉验证的程度。

## 10. 项目与最新分支审计

### 10.1 与当前路线最相关的项目

下表“源码”表示读取了具体相关实现，不表示编译或跑过其全部代码。固定SHA在引用目标与第13节中给出，避免只看不断变化的main。

| 项目 | 本次核实范围与最新身份 | 借鉴结论 |
|---|---|---|
| **Atomic Engine** [R02] | `engine-development@fb69fff…`；读取few-row MMQ及Ampere config | 借有限row/stage分派。当前工程不返回Atomic底座；其few-row支持格式与A1 NVFP4不同 |
| **ghost-infer** [R03] | `main@b6cd02e…`；分支API本次仅返回main；读取Inkling GPU路径与bench说明 | 小显存offload、交接与cache测量方法可参考；2060S/8GB与A1全驻场景不同。没有发现另一条可见最新分支 |
| **Magnitude** [R04] | `efb5f4e…`；当前已有推理engine；读取spec设计、cost-model、memory ledger | 采纳有限成本表。文档“verify约一次decode”“Prefill草稿免费”依赖工作负载，MoE union不保证；不引入多模型ledger/编译底座 |
| **NVIDIA/cuda-rust** [R05] | `605955c…`；cuda-oxide与proof preview文档 | 局部安全合同。保留现有Rust host+CUDA，不因语言统一重写kernel |
| **gn-kernels** [R06] | `dd709f6…`；data_movement全文与SM80代码 | DM-03、有界offset与实际lowering；K19/DM-02已吸收，SM100的LDG.256不适用 |
| **Basalt** [R07] | `aa69624…`；Inkling专家与grouped MMA | group16整数dot、count分档可借；完整流水含SM90+bulk/PDL，先剥离硬件依赖 |
| **ManyGlue InklingEngine** [R08] | `b5bed1f…`；fused MoE/quant CUDA | activation staging与局部依赖可审；union/dp4a已有，不能冒领。PR#2另见下表 |
| **squid5090** [R09] [R09L] | `124afb8…`；本轮重读README/LEARNINGS并与现有源码交叉 | 新增draft-only shortlist、Prompt Lookup和Host embedding条件入口；其Top-K1024、数值路径与SM120a/cluster不可直接替代当前实现 |
| **zapabob/inkling2-cuda-engine** [R10] | `c6f31f7…`；Ampere head与说明 | head组织可读；expert首次使用/host/SSD路线不符合当前常驻目标 |
| **megakernel-zoo** [R11] | `95e315c…`；Inkling B200实现与playbook | 固定checkpoint、数值track与消融；不移植B200 persistent/bulk路径 |
| **TileRT** [R12] | `0ea1937…`；公开说明/目录，部分核心为binary wheel | 仅调度思想；没有确认可审计SM89实现，不作为新后端 |
| **last-kernel** [R13] | `master@74867c2…`；README与固定GEMV SASS | 借真实SASS分析；其SM120机器码和固定shape不迁移，warm-cache GEMV也并非全面胜出 |
| **nvdriver** [R14] | `master@ca94124…`；Ada unlock源与说明 | README实机范围为V100，Ada未有本任务可用验证；不采用“4090翻倍”说法，不变更驱动 |
| **LeanSonic** [R15] | `fb4dd17…`；真实host、生产kernel、模板与证明 | 生产Prefill GQA TC、单份layout思路可读；decode/verify四行共享与K18重叠，证明边界见第10.3节 |

### 10.2 PR、模型接口与相邻项目

| 项目 | 最新核实 | 对当前方向的意义 |
|---|---|---|
| **Transformers PR#51161** [R17] | open，未合并；head `b4a3371…`。last_loop KV，conv仍pass-local | A100 2048+128：dynamic 3.92→3.92 tok/s；static 3.80→3.49，KV约减半。是cache语义改变，不是已证明提速或全域等价；不替换当前per-pass |
| **TensorFold PR#4953** [R16] | 已合并；head `b6bbe11…`；GLM Metal TFQ3 | codec/精确选择/lazy初始化有方法价值；不是CUDA NVFP4 PR，不能直移 |
| **ManyGlue PR#2** [R08P] | 已合并；head `aaad3f6…`；reasoning budget与HTTP | 消除forced-boundary后重复Prefill可借；强制通道闭合改变token策略，不是原模型底层等价加速 |
| **mlx-serve PR#1348** [R19] | 已合并；head `f81746f…`；LoopCD | 公开讨论未证实质量提升，M5 adaptive配草稿吞吐下降；合并不等于值得移植 |
| **TandemEngine** [R18] | `afa079e…`；Inkling文档，GB10/sm121a | target/loop/tap/graph/cache身份绑定值得保留；改深度后不能直接复用R3草稿 |
| **2DSD** [R01] | `235dacc…`；Inkling已进main；tree、graph、sampling与训练接口 | 条件性有限分支。不要沿用旧“未合并Inkling支持”的判断 |
| **RSI / Inkblot** [R20] | `765453d…`；solver、GSPO、gate、结果JSON | 控制delta研究线索；公开结果/当前gate不一致，不认证宣传性能 |
| **Cortheon** [R21] | `8b06d65…`；README和实验说明 | 独立验证、counterexample、正确任务/秒；任务级共识不是Inkling kernel吞吐收益 |
| **Bytepiece** [R22] | `b28369c…`；当前0.8.2、BPT/BPB统计 | CPU词表审计素材；token压缩率不等于任务质量或head/draft兼容，R16维持暂缓 |
| **llama.cpp v1.1.0** [R23] | tag目标 `074f1f3…`；release | 参考执行、资产转换与混合量化工具；不自动给当前A1提速 |
| **uzu exp/ane** [R24] | 分支确认，`f196838…`；commit/说明层 | Apple ANE权重/分块方法，非SM89指令路线；未将其全源码视为已审计 |
| **ascend-ovisocr** [R25] | `5bb805b…`；项目身份/说明 | 华为Ascend OCR任务，硬件与模型不匹配；无直接性能迁移 |
| **openset-llm** [R26] | `d47281c…`；说明层 | CPU/ternary与状态测试方法参考；不搬CPU跑分 |
| **RustingStrata** [R27] | `639d4fd…`；当前main，README | budgeted calibration有思路；其主收益来自放不进显存的MoE和异构执行，本项目不扩展此底座 |
| **Mirage MPK** [R28] | `mpk@ed771bd…`；当前README，与既有Mirage专题交叉 | 保留局部superoptimization/依赖思想；公开megakernel倍数不代表当前Graph尚有同样空间 |
| **TileLang** [R29] | `20f39b9…`；README/已有专题 | 可作局部kernel原型工具，不替换执行器；生成SM89代码、数值和实际SASS仍须验证 |
| **Unsloth packed支持** [R30] | 使用既有LPW已审的固定revision；本轮不冒称最新版反向已跑通 | 服务T52可微参考；native/量化/导出合同不能混用 |

上一轮补查的RustingStrata、Mirage、TileLang主要用于核对项目现状和旧专题结论，没有把README里的全部能力当成源码验证。本轮重点复核Gemini提出的Squid、ManyGlue、Magnitude与2DSD迁移判断；Magnitude当前明确是推理引擎，不能因早期项目印象将其排为无关。工具选择仍由A/B/C具体实验决定。

### 10.3 LeanSonic案例：代码名字和证明名字不是结论

固定提交的`attn_blocklist_tc.cu`展示文件没有完整MMA/PV执行，`moe_dual_regime.cu`中的命名也不能代替实际指令；但真实host包含的是约819KB的`inkling2_sm120.cu`，其中确实有生产MMA与attention路径。因此不能只看模板就否定整个项目，也不能只看README就承认全部宣称。[R15]

可迁移的证据是具体数据布局、shared生命周期、query/KV复用；不可自动继承的是：

- 生产路径会将F32 Q转成F16，不能称当前A1逐位等价。
- 同括号树的Lean恒等证明没有自动连接实际CUDA fragment。
- 结构体里声明的DRAM bytes/spill标志不是硬件自动测量。
- 额外lossless layout虽保留权重值，但额外常驻内存可能使200K不可用。

这正是自动化后端研究应采用的审计方式：证明对象、实际调用、最终指令、真实测量四者必须相互对应。

### 10.4 历史材料的可见性边界

- `jasontitus/loop`本轮公共仓库读取和检索未确认，可能已私有、删除或改名；不拿别的同名项目替代。
- Unbound/CIRU的HF原始overlay本轮读取受限；当前可用依据为仓库11月29日的固定核实和已落地T50，不声称重新读完该外部资产。
- 历史清单中的tqllm、HyperQwen、SpecPilot、Infernix、yasakani、Strata-CacheKV-kinoyu、LoopBridge、Kolibri、anemll-forge、CoreML-LLM、omlx等，有些只有名称或旧二次总结；未全部恢复唯一原始URL/版本，因此不据名称推导新方向。
- SplitZip当前已链接到splash集成；这证明一个集成入口存在，不证明该下游在当前A1/4090的完整性能。
- NInfer是之前的比较背景，Astral是当前fork来源；本轮以实际engine SHA为执行事实，不将历史别名视作独立新实现。
- 旧文档提及的Qwen/GLM混合架构不作为当前单Inkling预算的依据。

“全面梳理”在这里意味着把可核实材料、已完成工作、失效结论和未确认材料都放在正确位置；不是为每个名字生成一个开发任务。


## 11. 统一验证、实验顺序与停止规则

### 11.1 以已排入仓库的T53对齐基线，不重复另建P0

最新队列是 **M1既有筛选 → T53 → T52 LPW02前置阶段**。T53在v3.0.38中是中优先级、NOT_RUN，预计约2 GPU·h属于计划估算；不能把新融合文档解释为立即抢占正在进行的M1。CPU源码审计、oracle、数据与候选编译准备可并行。[E28] [E29]

| T53原合同 | 必须保留的口径 |
|---|---|
| Plain、DFlash2 k7、DSpark k6；1K/32K/64K/120K/128K/200K | 当前二进制交替重复并给出三次散布；128K/200K仅KV8，原草稿容量限制照旧 |
| T21 mixed burst | 保留DFlash2＋4096起alternate的原协议，按桶报告，不把旧257.6称当前结果 |
| Prefill 2K/32K/128K、峰值显存 | 测实际TTFT/Prefill与独立峰值，不用文件大小替代运行内存 |
| 同会话旧`6ae0d2b`控制臂 | 沿用`k18_remeasure2.sh`、`t21_*`、`t43_p3.sh`口径，分开代码与会话因素 |
| 最终裁决 | 写明K18 TC是否值得排期，失败项照实列出；更新bench文档，不能以旧数字补空格 |

**两项建议增量另标身份，不伪装成原T53要求：**一是选中的当前shape/profile截面，二是T50真实采样负载下的p(d)/pmax、接受与成本分解。先小规模定位，只有其结论影响候选选择时才扩大。无须将全部上下文、k、温度、草稿和kernel做笛卡尔积。

Gemini的部分热点份额已经能在v3.0.33的`6ae0d2b`汇总中对应；当前需要刷新的是它们的**版本和工作负载身份**。如果用户服务器已有同HEAD且身份完整的原始产物，优先核对并复用，避免为报告重复跑相同实验。

硬件计数器权限不足时，使用现有nsys、events、SASS和受控消融，并降低结论精度；不为profile改驱动、获取root或改变功耗/时钟。graph node数、GPU kernel数与CPU API launch数分别记录。

### 11.2 各路线的首次决策产物

以下是建议的隔离分支名，**本轮未创建仓库分支、未实现或运行候选**；继续继承现有T/K/R编号，避免新建竞争台账。

| 建议分支 | 继承任务 | 首个产物 | 采用或停止条件 |
|---|---|---|---|
| `research/current-baseline` | T53/T42增量 | 当前身份、现有队列基准、热点shape与成本 | 缺identity则INVALID；旧结果不能填新结果 |
| `research/swa-split` | K18局部候选 | 有效split映射证明、ntok1..8状态对照、当前净时间 | 只减少空CTA；不过原性能门不包装成新加速 |
| `research/token-scalar-copy` | 现有执行清理 | 真实安全API、bounds/context/同步合同、状态切换对照 | 收益上界小，不扩为传输框架 |
| `research/spec-cost` | T21/T43/T50 | 当前成本表、策略初态、plain/草稿heldout选择 | 只保留有益桶；切换成本与Spec-loaded plain入账 |
| `research/sampling-overlap` | CIRU C2 | 条件q账本、解析oracle、固定k live净成本 | 概率或状态失败即INVALID；无净收益保持C1 |
| `research/draft-shortlist` | T26相邻但不同候选 | 完整草稿分数召回、动态ID合同、head上界 | 上界足够再写GPU；不重开R16 |
| `research/attn-gqa-sm89` | K18后续 | global单slot候选、N0/N1、内部T45、长文整轮 | 不预设TC；关键k与200K资源不满足则停止 |
| `research/moe-count-sm89` | K1/K10/DM-03 | 实际count、group16/现FMA合同、有限tile候选 | 不凭CTA/SM比宣称尾波损失，单行和多行都验 |
| `research/prefill-int8` | K13 | 当前activation/scale/shape账本、Prefill净结果 | 输入/归约改变按N1/N2验收 |
| `research/local-fusion` | K14/K15相关边界 | 新profile上界、完整同步DAG、单组原型 | 不复活同一失败候选；unsafe barrier不计速度 |
| `research/embed-host` | K16 | VRAM/mapped-host两臂、469.31MiB容量与延迟交换 | 仅为明确资源需求，不声称零代价 |
| `research/lpw-probe` | T52 | 原LPW00/02/01与S11/W31准入报告 | 不擅改R3主比较、R1训练与≤10GPU·h预算 |
| `research/2dsd-feasibility` | R3/R7/T43后续 | 资产/feature/树状态、tile成本与废算上界 | 正上界后才短文有限节点原型；1D/2D同身份 |
| `research/kv-share-oracle` | R4 | 三臂因果定义、逐tokenoracle、短段干预结果 | 容量不当吞吐；低KL不直接触发训练承诺 |
| `research/prefill-wavefront` | 条件结构假设 | CPU DAG/liveness、与同pass persistent三臂比较 | 无跨pass独立收益就结束 |

分支可以独立准备，GPU执行仍串行。以上不是全部必须实施的清单：**每项先过入口与上界门；不过门的理想结果就是及时停止。**

### 11.3 统一实验记录契约

下面是需要由执行者落实的**记录schema草案，不是仓库已存在的可运行配置**。未知字段保持null，身份缺失即不能作采用判定。

```yaml
experiment:
  id: null
  existing_task: null
  hypothesis: null
  candidate_kind: N0  # N0 / N1 / N2；采样另加 P 合同
  status: NOT_RUN
identity:
  engine_sha: null
  lab_sha: cec3db8876e2e80a098a4f9b47f68c0f0159f5cf
  binary_sha256: null
  evidence_level: null  # repository_raw / repository_summary / reported_machine / derived / proposed
  source_artifact_hashes: []
  target_asset_hashes: []
  drafter_asset_hashes: []
  tokenizer_hash: null
  compiler_and_flags: null
  gpu_name_and_compute_capability: null
  driver_fingerprint: null
  numerical_path: null
  kernel_dispatch: null
  graph_shapes: []
  policy_version_and_initial_state: null
workload:
  prompt_manifest_hash: null
  context_tokens: null
  output_limit: null
  fixed_seeds: []
  temperature: null
  top_p_semantics: null
  cache_layout: null
  active_drafter: null
  proposed_k: null
observations:
  request_wall_ms: null
  prefill_ms: null
  first_round_ms: null
  decode_window_ms: null
  committed_tokens: null
  emitted_tokens: null
  round_stage_times: null
  prefix_survival: null
  expert_count_histogram: null
  expert_union_histogram: null
  expert_tile_histogram: null
  logical_weight_bytes: null
  measured_dram_bytes: null
  proposal_ledger_identity: null
  allocator_peak_bytes: null
  device_peak_mib: null
validation:
  reference_identity: null
  numerical_contract: null
  state_contract: null
  expected_cases_and_negative_controls: null
  quality_primary_endpoint: null
  preregistered_thresholds: null
decision:
  paired_effect_and_interval: null
  upper_bound_remaining: null
  reason: null
  next_action: null
```

身份中同时保存CPU/GPU输入、缓存格式、实际命中的kernel，而不只保存git SHA。相同源码不同宏/参数，可能就是另一条算术路径。

### 11.4 按改动风险选择测试

| 改动 | 必需测试 | 不能替代它的证据 |
|---|---|---|
| N0布局/地址/搬运 | 输出及状态逐位；索引上界、对齐、tail；Graph/eager；实际形状 | 只比较top1或一个矩阵 |
| N1 TC/INT8数值路径 | 相对旧基线的logits/质量；候选内部decode=verify；稳定性与回滚 | 同一新实现自己和自己相同 |
| k选择/策略 | 每个有效k、连续切k、重置初态、合法单向fallback | 固定k单轮通过 |
| C2 | 小词表枚举、p/q支持与残差、近退化概率、tie、零概率、真实q ledger；分布与状态负控 | 只看接受率、只验greedy |
| 2DSD | 父链可见性、兄弟隔离、early-coda/conv、promotion/fork/prune、最终depth提交 | 只检查KV，没有conv/message |
| T52/N2 | 同底座双臂、可微参考、导出配对、盲测、保留能力、完整效率 | pilot分数上涨、训练loss下降 |
| arena/alias | read/write生命周期、异步完成、捕获地址、拒绝/reset/重放 | 当前一轮没有内存报错 |
| K16 host embedding | bytes相同、正确RAII/映射/释放、Graph寿命、两种草稿与全阶段净成本 | 只算PCIe payload/带宽 |
| Shortlist | 有效ID、完整条件分数、commit-only更新、动态过期、输出合同和live接受成本 | 频次表覆盖率或head孤立加速 |
| R4共享 | 当前token与已提交历史、Prefill/verify因果oracle、独立N2质量 | 换指针能跑、短文KL低 |
| M1 | 依赖/预算身份、OOD对照、非零ledger因果和梯度、匹配预算 | 进程在跑或测试文件存在 |

继续使用项目修复后的fail-closed判定：缺case、NaN、子程序非零、负控制漏检均不能PASS。T25的D组已知FAIL继续保留，不能通过改名字、删case或更换参考将其变成成功。[E01] [E02]

### 11.5 端到端测量与统计口径

- 正式计时直接圈定实际decode时间，不再次用独立Prefill相减。
- 保持同一请求/前缀、同一温度与输出限制；A/B/B/A等配对顺序，记录warmup、温度和后台负载。
- 对相同p的等价路线，尽量固定同seed路径或明确分布合同；对N2路线，不能依赖生成文本不同后的tok/s作纯kernel比较。
- 单次实验的多token不是大量独立样本；质量按问题/仓库/模板组配对，训练seed不自动增加独立问题数。
- 报median与尾延迟；样本不足时不声明可靠p99。主指标与主要桶在看结果前固定。
- correctness与诊断日志可能引入同步；正式性能路径去除探针，但保留身份。
- GPU峰值、allocator峰值、权重与workspace分开；不同来源的峰值不能简单相加，静态预算也不能替代运行峰值。
- 不把论文的模型、设备、精度、并发和计时范围混在一张排行榜里。

### 11.6 采用门与停止门

**工程路线：**沿用现有任务的性能/数值门，不能看见收益后临时降低。对没有已有门的新候选，建议起始标准为目标负载至少3%端到端净收益，并以配对重复确认超过噪声；关键保留桶无不可接受退化。3%是研究投入门，不是理论常数。K19已被项目保留的小幅收益不构成今后所有候选免门的先例。[E01]

**模型路线：**沿用LPW冻结的主比较、非劣界和成功任务/总时间。短pilot只能决定是否扩大；正式统计预算不足即BLOCKED/证据不足，不用“看起来没下降”替代非劣证据。[E18]

**停止规则：**

1. 当前阶段全部消除后的Amdahl上界都不足投入门：不实现。
2. 完整数据流有不能合法消除的依赖：停止“等价”路线，若仍研究则重新归N2。
3. 两轮有明确机制依据的候选修正仍无端到端收益：NO_BENEFIT。
4. 数值/状态负控失败：INVALID，先修正确性，不报速度。
5. 资产、训练成本、200K资源或数据隔离未成立：BLOCKED，不先建设后端。
6. 改动依赖用户未要求的新平台、驱动、远超预算训练：从当前队列移除。
7. 候选使另一个已优化阶段变贵：按全请求账本裁决，不叠加局部百分比。

### 11.7 推荐的实际工作窗口

**当前窗口：遵循M1既有队列。**执行时先核对状态；若M1仍在运行，不抢占其GPU窗口。保留已有结果及其OOD编码局限；CPU侧准备T53身份采集、SWA/标量copy证明、C2概率oracle、K1/K18形状与scale设计、LPW00数据合同。没有GPU测量就不将新候选写为PASS。

**下一既定窗口：T53。**按第11.1节原合同重测，明确当前主线短文、长文、Prefill和mixed的成本。仅附带能决定下一步的profile与采样诊断，不把一轮重测膨胀成全空间搜索。

**模型研究窗口：依原队列进入T52前置。**M1不替代A4可微参考；先LPW00/02/01，再决定是否使用LPW03训练预算。R2写回、LoopCD、R4联合训练都不夹带到首轮。

**后续工程窗口：依据T53只选一个主要执行热点。**请求成本策略使用已有执行器准备；GPU内核在K18、K1/K13之间按真实负载份额选择最有价值的一项。局部融合、shortlist、K16通过上界或资源需求门后才插入空闲实验窗口。每个候选通过后刷新成本表，再重新计算最优k与模式。

**探索窗口：有条件进入2DSD或新表示。**只有资产、完整状态、真实tile成本和废算上界成立，才做8K内有限节点2D原型；Shifter先做极少量矩阵的数值/耗时对照。原型不自动升级为200K部署方案。

这不是工期承诺，也不是同时排满所有方向。每一轮数据只批准下一项有依据的投入；不得依据尚未实现的局部收益预订下一轮大改造。

## 12. 最终路线与尚未解决的问题

### 12.1 推荐的引擎边界

保留当前四个清晰边界即可：

1. **固定模型语义与资产身份。**物理权重、48次visit、loop-local KV/conv/message、canonical数值与tokenizer。
2. **SM89执行候选。**少数attention/MoE/Prefill kernel与静态分派，不新增通用backend层。
3. **有限推测控制。**请求级模式、合法k、完整提交/回滚、采样合同与成本表。
4. **实验裁决。**当前baseline、独立数据、负结果、数值与端到端性能证据。

底层修改围绕这四个边界发生。共享状态和执行身份一旦变化，就更新对应成本和数值合同；不让A/B/C各自维护一套互相矛盾的“最快配置”。

### 12.2 为什么这比继续堆优化点更有机会

- **固定p的空间**主要是更好的算术单位、有效batch与真实成本决策。Graph、grouping、共享KV等常见收益已拿到，剩余收益更依赖整个round的协同。
- **长文与短文不同。**同一个k、同一种草稿、同一kernel布局很难同时最优；有限分派能获得差异，而不需要通用调度平台。
- **循环模型的空间**来自可验证的信息与计算关系。权重共享本身不让三遍工作消失；可训练写回或二维调度必须证明节省超过额外成本。
- **内存优化服从时间目标。**本轮容量边界已明确，腾出内存只有在能容纳有益算法、减少真实传输或改善请求时间时才有价值。
- **自动化服从机制与合同。**让AI生成少量可解释候选、验证反例、读真实SASS，比把所有论文名称放进自动搜索系统更可控。

### 12.3 仍需实测回答的关键问题

1. T50之后，真实采样负载中哪些桶应关闭草稿？C1接受差距来自p的熵还是drafter？
2. K18之后的global attention，GQA×row MMA能否在可接受数值合同下胜SIMT？
3. DM-02和K13 step0之后，Prefill的integer scale/转换/低M利用率哪个才是主要限制？
4. A1自蒸馏是否能提高每秒提交token，而不仅是接受率？
5. T52在A4研究底座上能否出现深教师特有收益；最终部署是否胜过A1+最强草稿？
6. 2DSD的promotion与合批收益能否覆盖A1的训练、early-coda、分支状态和废算？
7. 新增shortlist、局部融合、SWA与K16，哪些在当前真实请求上有净收益，哪些只减少账面bytes或launch？
8. M1在分离未见控制符和长路径泛化后，还有多少可迁移的机制信号？R4有无独立质量价值，而非仅减少存储？

融合后的证据仍不能给出可靠的“再快2倍/3倍”总承诺，也不能给出绝对tok/s上限。最终选择是：**按M1→T53→T52既有队列推进，以成本决策、K18、K1/K13为工程核心；吸收Gemini的窄候选，保留2DSD和R4的机制实验，所有组合收益重新实测。**新材料让实验更具体、错误前提更少，没有形成重建通用底座或一次实施五大分支的理由。

## 13. 固定证据与来源索引

### 13.1 主仓库与实验事实

| 编号 | 来源 | 本次用途 |
|---|---|---|
| E01 | [v3.0.37任务与执行记录][E01] | 完成/停止状态、最新G2、计时修正 |
| E02 | [runbooks][E02] | 验证与运行合同 |
| E03 | [实际模型与资产说明][E03] | A1形状、量化张量库存 |
| E04 | [lab CHANGELOG][E04] | v3.0.31–37变更关系 |
| E05 | [model/inkling.rs][E05] | 48 visits、状态、分配、实际默认调用 |
| E06 | [CUDA inkling.cu][E06] | attention、grouping、sampling与conv |
| E07 | [CUDA gemv.cu][E07] | QItem、NVFP4、mma3与scale累加 |
| E08 | [model/dspark.rs][E08] | Policy、Spec、taps与草稿上下文 |
| E09 | [model/dflash2.rs][E09] | pairwise提案及草稿状态 |
| E10 | [kernels/ops.rs][E10] | QAct、MMA与实际分派 |
| E11 | [4090 benchmark文档][E11] | 与原始记录交叉核对，旧段落不覆盖新日志 |
| E12 | [K18 remeasure2原始日志][E12] | 修正后的长文吞吐与峰值 |
| E13 | [T50原始日志][E13] | 采样正确性和有限性能数据 |
| E14 | [T47原始日志][E14] | 专家剪枝负结果 |
| E15 | [T39原始日志][E15] | arithmetic teacher负结果 |
| E16 | [T42原identity][E16] | 显示profile版本边界，不能冒充最新SHA |
| E17 | [既有CIRU方案][E17] | C1/C2概率合同与已有候选 |
| E18 | [既有LPW完整方案][E18] | A4研究底座、双臂、资源、统计与导出 |
| E19 | [11-29外部方案核实][E19] | 已采纳K19、DM-02、T50、T51、T52 |
| E20 | [GN搬运专题][E20] | DM去重与地址/搬运候选 |
| E21 | [Gemini KV专题][E21] | 小热点L2和既有缓存候选 |
| E22 | [DCA研究方案][E22] | 已有机制入口，结合最新NO_BENEFIT裁决 |
| E23 | [词表压缩评估][E23] | R16范围，不启动换tokenizer |
| E24 | [循环研究合同][E24] | pass、bank、coda与现有R/T研究映射 |
| E25 | [Mirage/TileLang/Basalt专题][E25] | 局部原型工具，避免重建底座 |
| E26 | [api/engine.rs][E26] | 当前服务reset与输出截断边界 |
| E27 | [api/lib.rs][E27] | 当前streaming stop的跨delta边界 |
| E28 | [v3.0.38提交][E28] | 最新M1/T53变更边界 |
| E29 | [v3.0.38任务记录][E29] | T53原合同、顺序与NOT_RUN |
| E30–E33 | [M1 model][E30]、[data][E31]、[train][E32]、[tests][E33] | 小模型真实实现、OOD混淆、预算与测试范围 |
| E34 | [T42原kernel表][E34] | df7f95b旧原始表，与6ae0d2b摘要分开 |
| E35、E37 | [GPU buffer API][E35]、[driver bindings][E37] | 标量H2D、mapped host与所有权边界 |
| E36 | [CUDA dspark.cu][E36] | 真实conditional selector、accept和proposal语义 |

### 13.2 外部仓库固定身份

| 编号 | 仓库或PR | 固定SHA / 身份 |
|---|---|---|
| R01 | SqueezeAILab/2DSD | `235daccf8ead396d6cb88238ad41793cac4b9d8b` |
| R02 | AtomicBot-ai/atomic-engine，engine-development | `fb69fff02101b048a0a165a3b502712dd2ca978f` |
| R03 | affifuddin-hazam/ghost-infer，main | `b6cd02e099af2453f3674e047d5f89152f8a662d` |
| R04 | magnitudedev/magnitude | `efb5f4e69f08ba4173ca3da6749e58834b14de65` |
| R05 | NVIDIA/cuda-rust | `605955c6332559fb5023d61eb8cacd305ee9fb44` |
| R06 | gau-nernst/gn-kernels | `dd709f643ee0bb75f1aca22d667ce7ae17c1fe70` |
| R07 | losingle/basalt | `aa696248103444d0507387aac3b0812ee8d60991` |
| R08 | ManyGlue0/InklingEngine | `b5bed1fe6da68f8d38b088160ad885c0ba8cb9f0` |
| R08P | ManyGlue PR#2，merged | head `aaad3f6ea98858b6f219029c714fd5031ca567d4`；merge `8d48e303c16b88df3908907db9dc2d43ba1ad325` |
| R09 | tensorfish/squid5090 | `124afb85116c89b375925606bd129ba7fc4ec1b7` |
| R10 | zapabob/inkling2-cuda-engine | `c6f31f7204f90ed9dbc949cf9e84516aa6d20eb0` |
| R11 | dangxingyu/megakernel-zoo | `95e315c808a7d935c10ef924a8fc0d901bfc3b89` |
| R12 | tile-ai/tilert | `0ea19371f120977761bfa0cf6a2d08415d8fce0e` |
| R13 | GoedelMachines/last-kernel，master | `74867c26eebf965d3fdf2d7705084e85aca278d2` |
| R14 | QuixiAI/nvdriver，master | `ca94124c0ffd89b8a67ae90a6e7c1e80c4532305` |
| R15 | tjm8874/LeanSonic | `fb4dd17bc9a6b9a584185334ebcf11e62dea1fb7` |
| R16 | TensorFold PR#4953，merged | head `b6bbe11e651407dab302af31e83fee1f1481729e`；base `6811c379db8147b3c30dedce1875a808e1756c5f` |
| R17 | Transformers PR#51161，open | head `b4a3371c034cb80730de05f0ac1cc7b69e627ac9` |
| R18 | TandemLLM/TandemEngine | `afa079e803ffd4a32fdf1131e03b4635ccad2fcf` |
| R19 | mlx-serve PR#1348，merged | head `f81746fb7b9a80333564c39006d7506d9aeeebb7`；merge `dac98d85de92257768ea75afd0bbf4b96d84d9dc` |
| R20 | eelbaz/Recursive-Self-Improving-Loopers | `765453d13878804c49876a656f39b57a4384dca4` |
| R21 | ashhart/Cortheon | `8b06d650db5a7cf71b2a3a5e7328370a64fa7b0f` |
| R22 | bojone/bytepiece | `b28369cd3bdb61b15e75ca3911c6f5f4db6db2f9` |
| R23 | llama.cpp v1.1.0 | `074f1f3f730c1d17f34645d62c1859c74bedbdd8` |
| R24 | trymirai/uzu，exp/ane | `f1968388b7e64ba45df218083c3c603b45899084` |
| R25 | ninehills/ascend-ovisocr | `5bb805b46fe6597ec619fda7bc3adbba3acaef8a` |
| R26 | opensetlabs/openset-llm | `d47281c2c63a0c95e807def18d93d6279da15aca` |
| R27 | RustingStudio/RustingStrata | `639d4fd2cd129d27798e9f0b43e78c0c1ca03c9b` |
| R28 | mirage-project/mirage，mpk | `ed771bda1b1143e660eb36d0f82e6e24e9df7b9c` |
| R29 | tile-ai/tilelang | `20f39b93c48fd98b930fac68adfe2b2ccbebebe9` |
| R30 | unslothai/unsloth，沿用已审固定版本 | `dd63efc1a26c30af99606c11d9beef08cd954b5e` |
| KV代码 | [Intelligent-Microsystems-Lab/GAAC][PKGAAC] | `a2cbcb5eb22b2bf08bb614a01189163b85c07cdd` |
| KV代码 | [Intelligent-Microsystems-Lab/SplitZip][PKSPLIT] | `f6960f1487ab4a056f8565d749d355739dc8394a` |
| KV代码 | [Chengzhi-W/CompilerKV][PKCOMP]，原仓库已迁移 | `5e2c85881e6c13f3d1278c01c00285d8ca83edc4` |

### 13.3 论文与技术材料的版本边界

正文P01–P30引用直接指向论文/作者原文。关键版本包括：CompilerKV **v4**、Shifter **v2**、Locality **v2**、LoomFormer **v2**、JetSpec++ **v2**、SplitZip **v4**，其余已标v1的按本次阅读版本。GAAC使用论文入口与固定代码互证；HF交互页面与博客没有获得不可变提交，按2026-11-30可见内容记录。

BRAID原始PDF、Locality原始HTML和Nihal精确`?v=3`页面通过原始URL的正文提取读取；不是第三方转载。部分PDF公式排版可能在提取中受损，机制判断使用正文说明、依赖图语义与源码交叉核对。KIVI/TurboQuant/CacheGen本轮仅补核原始摘要与分类，未做新的全实现审计。

所有外部性能数字均属作者报告。**最终采用证据必须来自当前A1/4090的同身份、同合同、同负载对照。**

---


### 13.4 本轮融合输入与新增核验

上传ZIP SHA256：`996d609439a16524e3ad54ea996cff0972f42fdc8d59b4c96b19de8d446af777`。

| 编号 | 文件/来源 | 固定身份与用途 |
|---|---|---|
| G00 | [此前完整主稿][G00] | SHA256 `0eec3f8f79303c4c1bdb0f7adb6d1ecf55768e9d9d88604414f0fa8511825f40`，本版继承并修订 |
| G01 | [上传包README][G01] | 2,609B；SHA256 `a94eefacfb25c11a30bb63eb13d5dfe0d55a7cd2fb40c60b01079da9762edd70` |
| G02 | [01_architecture_roadmap.md][G02] | 42,353B；SHA256 `675cc433721f4b17ae60e74c372a07c94f0ad173a0ed3ef7c19bd5e15adc9a9b` |
| G03 | [02_p0_baseline_probes_and_quickwins.md][G03] | 9,567B；SHA256 `c37b7b2f822181f9678e349e02faab3e5cbe1baf363ce5c0169c021ff9338320` |
| G04 | [03_p1_spec_upgrade_and_sm89_kernels.md][G04] | 13,889B；SHA256 `bd5aaeaaedc244b0f3c0a3d62c9ccc0ddef48432bdd11b45d71bd444641d566f` |
| H04 | [NVIDIA Ada白皮书V2.02][H04] | Appendix A，4090 dense/sparse与累加类型分别列示 |
| H05–H06 | [CUDA12.8 zero-copy][H05]、[conditional graphs][H06] | mapped pinned成本边界、SWITCH版本支持 |
| R01B/R01D/R01T | [2DSD batch][R01B]、[主入口][R01D]、[reference tree][R01T] | 同一固定SHA的跨pass合批、native KV限制与实验共享边界 |
| R09L | [Squid LEARNINGS][R09L] | 同一固定SHA的shortlist、Markov、embedding与数值合同 |

G01–G04链接指向同一上传压缩包，文件名和hash用于定位包内原文。该包提到但未附带的服务器trace、硬件输出和外部索引不被伪造补齐。本文所有新候选都只是方向与验收设计；真正采用时必须附对应代码、原始输出与身份。


[E01]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[E02]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/docs/design/spec/06-model-inkling2-mini.md
[E04]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/CHANGELOG.md
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/kernels-src/cu/inkling.cu
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/kernels-src/cu/gemv.cu
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/dspark.rs
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/dflash2.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/kernels/src/ops.rs
[E11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/docs/benchmarks/inkling2_mini_rtx4090.md
[E12]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/tools/k18/results/remeasure2.txt
[E13]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/tools/t50/results/t50.txt
[E14]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/tools/t47/results/t47.txt
[E15]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/tools/t39/results/t39_0.txt
[E16]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/tools/t42/results/identity.txt
[E17]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_4090_CIRU_Incremental_Exploration_Plan_20261129.md
[E18]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_T35_LPW_Exploration_v1.md
[E19]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/research/20261129/review.md
[E20]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_4090_GN_Kernels_Data_Movement_Exploration_Plan_20261128.md
[E21]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_4090_Gemini_KV_Supplement_20261128.md
[E22]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_4090_DCA_Depth_Reuse_Exploration_Plan_20261129.md
[E23]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_4090_Loop_Compressed_Vocabulary_Assessment_20261129.md
[E24]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md
[E25]: https://github.com/lkyprogramer/CodexGame/blob/9f914f8785ef035c634532cbd901d993a6608331/docs/Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md
[E26]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api/src/engine.rs
[E27]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api/src/lib.rs
[P01]: https://arxiv.org/html/2610.02185v1
[P02]: https://arxiv.org/html/2611.32954v1
[P03]: https://arxiv.org/abs/2610.38210
[P04]: https://arxiv.org/abs/2605.01708v4
[P05]: https://arxiv.org/abs/2610.33719v1
[P06]: https://arxiv.org/html/2602.08686v4
[P07]: https://arxiv.org/html/2611.33468v1
[P08]: https://arxiv.org/html/2611.33111v1
[P09]: https://arxiv.org/html/2610.19792v2
[P10]: https://arxiv.org/html/2611.34821v1
[P11]: https://arxiv.org/html/2611.34276v1
[P12]: https://arxiv.org/html/2605.23872v1
[P13]: https://arxiv.org/html/2611.30634v2
[P14]: https://arxiv.org/abs/2611.34923v1
[P15]: https://research.google/blog/supercharging-transformer-residual-connections/
[P16]: https://arxiv.org/html/2611.21885v2
[P17]: https://arxiv.org/html/2611.34703v1
[P18]: https://arxiv.org/html/2611.30581v1
[P19]: https://arxiv.org/pdf/2611.32572v1
[P20]: https://arxiv.org/html/2611.33080v2
[P21]: https://arxiv.org/html/2611.07535v2
[P22]: https://arxiv.org/html/2611.00495v1
[P23]: https://arxiv.org/html/2611.34147v1
[P24]: https://arxiv.org/html/2611.28702v1
[P25]: https://www.goodfire.com/research/interpreting-inkling-2-mini/
[P26]: https://dlouapre-looped-transformers.hf.space/
[P27]: https://nihalpasham.github.io/posts/provably-safe-gpu-kernels/?v=3
[P28]: https://arxiv.org/abs/2402.02750
[P29]: https://arxiv.org/abs/2504.19874
[P30]: https://arxiv.org/abs/2310.07240
[H01]: https://docs.nvidia.com/cuda/ada-tuning-guide/index.html
[H02]: https://docs.nvidia.com/cuda/archive/12.8.1/parallel-thread-execution/index.html
[H03]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html
[R01]: https://github.com/SqueezeAILab/2DSD/tree/235daccf8ead396d6cb88238ad41793cac4b9d8b
[R01H]: https://huggingface.co/collections/minseo25/2dsd
[R02]: https://github.com/AtomicBot-ai/atomic-engine/tree/fb69fff02101b048a0a165a3b502712dd2ca978f
[R03]: https://github.com/affifuddin-hazam/ghost-infer/tree/b6cd02e099af2453f3674e047d5f89152f8a662d
[R04]: https://github.com/magnitudedev/magnitude/tree/efb5f4e69f08ba4173ca3da6749e58834b14de65
[R05]: https://github.com/NVIDIA/cuda-rust/tree/605955c6332559fb5023d61eb8cacd305ee9fb44
[R06]: https://github.com/gau-nernst/gn-kernels/blob/dd709f643ee0bb75f1aca22d667ce7ae17c1fe70/docs/data_movement.md
[R07]: https://github.com/losingle/basalt/blob/aa696248103444d0507387aac3b0812ee8d60991/src/kernels/cuda/nvfp4_grouped_mma.cuh
[R08]: https://github.com/ManyGlue0/InklingEngine/tree/b5bed1fe6da68f8d38b088160ad885c0ba8cb9f0
[R08P]: https://github.com/ManyGlue0/InklingEngine/pull/2
[R09]: https://github.com/tensorfish/squid5090/tree/124afb85116c89b375925606bd129ba7fc4ec1b7
[R10]: https://github.com/zapabob/inkling2-cuda-engine/tree/c6f31f7204f90ed9dbc949cf9e84516aa6d20eb0
[R11]: https://github.com/dangxingyu/megakernel-zoo/tree/95e315c808a7d935c10ef924a8fc0d901bfc3b89
[R12]: https://github.com/tile-ai/tilert/tree/0ea19371f120977761bfa0cf6a2d08415d8fce0e
[R13]: https://github.com/GoedelMachines/last-kernel/tree/74867c26eebf965d3fdf2d7705084e85aca278d2
[R14]: https://github.com/QuixiAI/nvdriver/tree/ca94124c0ffd89b8a67ae90a6e7c1e80c4532305
[R15]: https://github.com/tjm8874/LeanSonic/tree/fb4dd17bc9a6b9a584185334ebcf11e62dea1fb7
[R16]: https://github.com/ashhart/TensorFold/pull/4953
[R17]: https://github.com/huggingface/transformers/pull/51161
[R18]: https://github.com/TandemLLM/TandemEngine/blob/afa079e803ffd4a32fdf1131e03b4635ccad2fcf/docs/inkling-2-mini.md
[R19]: https://github.com/ddalcu/mlx-serve/pull/1348
[R20]: https://github.com/eelbaz/Recursive-Self-Improving-Loopers/tree/765453d13878804c49876a656f39b57a4384dca4
[R21]: https://github.com/ashhart/Cortheon/tree/8b06d650db5a7cf71b2a3a5e7328370a64fa7b0f
[R22]: https://github.com/bojone/bytepiece/tree/b28369cd3bdb61b15e75ca3911c6f5f4db6db2f9
[R23]: https://github.com/ggml-org/llama.cpp/releases/tag/v1.1.0
[R24]: https://github.com/trymirai/uzu/tree/f1968388b7e64ba45df218083c3c603b45899084
[R25]: https://github.com/ninehills/ascend-ovisocr/tree/5bb805b46fe6597ec619fda7bc3adbba3acaef8a
[R26]: https://github.com/opensetlabs/openset-llm/tree/d47281c2c63a0c95e807def18d93d6279da15aca
[R27]: https://github.com/RustingStudio/RustingStrata/tree/639d4fd2cd129d27798e9f0b43e78c0c1ca03c9b
[R28]: https://github.com/mirage-project/mirage/tree/ed771bda1b1143e660eb36d0f82e6e24e9df7b9c
[R29]: https://github.com/tile-ai/tilelang/tree/20f39b93c48fd98b930fac68adfe2b2ccbebebe9
[R30]: https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/unsloth/models/inkling2_packed.py
[PKGAAC]: https://github.com/Intelligent-Microsystems-Lab/GAAC/tree/a2cbcb5eb22b2bf08bb614a01189163b85c07cdd
[PKSPLIT]: https://github.com/Intelligent-Microsystems-Lab/SplitZip/tree/f6960f1487ab4a056f8565d749d355739dc8394a
[PKCOMP]: https://github.com/Chengzhi-W/CompilerKV/tree/5e2c85881e6c13f3d1278c01c00285d8ca83edc4
[E28]: https://github.com/lkyprogramer/CodexGame/commit/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf
[E29]: https://github.com/lkyprogramer/CodexGame/blob/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[E30]: https://github.com/lkyprogramer/CodexGame/blob/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf/docs/inkling-4090-lab-v3.0/tools/m1/m1_model.py
[E31]: https://github.com/lkyprogramer/CodexGame/blob/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf/docs/inkling-4090-lab-v3.0/tools/m1/m1_data.py
[E32]: https://github.com/lkyprogramer/CodexGame/blob/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf/docs/inkling-4090-lab-v3.0/tools/m1/m1_train.py
[E33]: https://github.com/lkyprogramer/CodexGame/blob/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf/docs/inkling-4090-lab-v3.0/tests/test_m1.py
[E34]: https://github.com/lkyprogramer/CodexGame/blob/cec3db8876e2e80a098a4f9b47f68c0f0159f5cf/docs/inkling-4090-lab-v3.0/tools/t42/results/dec1000.kernels.txt
[E35]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/gpu/src/lib.rs
[E36]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/kernels-src/cu/dspark.cu
[E37]: https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/gpu/src/sys.rs
[H04]: https://images.nvidia.com/aem-dam/Solutions/geforce/ada/nvidia-ada-gpu-architecture.pdf
[H05]: https://docs.nvidia.com/cuda/archive/12.8.1/cuda-c-best-practices-guide/index.html#zero-copy
[H06]: https://developer.nvidia.com/blog/dynamic-control-flow-in-cuda-graphs-with-conditional-nodes/
[R01B]: https://github.com/SqueezeAILab/2DSD/blob/235daccf8ead396d6cb88238ad41793cac4b9d8b/vllm-fork/vllm/model_executor/models/inkling2_batch.py
[R01D]: https://github.com/SqueezeAILab/2DSD/blob/235daccf8ead396d6cb88238ad41793cac4b9d8b/vllm-fork/vllm/v1/spec_decode/twodsd.py
[R01T]: https://github.com/SqueezeAILab/2DSD/blob/235daccf8ead396d6cb88238ad41793cac4b9d8b/vllm-fork/vllm/model_executor/models/inkling2_2d.py
[R09L]: https://github.com/tensorfish/squid5090/blob/124afb85116c89b375925606bd129ba7fc4ec1b7/LEARNINGS.md
[G00]: https://chatgpt.com/library?file_id=libfile_fde3_f-e204416723f48191b63ae84db63fd163_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[G01]: https://chatgpt.com/library?file_id=libfile_fde3_f-f5f1045460988191920224c17565a553_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[G02]: https://chatgpt.com/library?file_id=libfile_fde3_f-f5f1045460988191920224c17565a553_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[G03]: https://chatgpt.com/library?file_id=libfile_fde3_f-f5f1045460988191920224c17565a553_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[G04]: https://chatgpt.com/library?file_id=libfile_fde3_f-f5f1045460988191920224c17565a553_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
