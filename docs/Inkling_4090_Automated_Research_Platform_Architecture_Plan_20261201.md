# Inkling 4090 自动化优化研究平台设计（单人维护与 AI 接入）

2026-12-01，北京时间。一个维护者负责 Astral 和 29 的单卡窗口。运行记录核对至 `4090-report@6e48c60d`（Lab v3.0.51），本次修订在 07 台账登记了零 GPU 的首个交付 T63。引擎核对到 `cbfeb12f`，早先固定在 `d735c914` 的模型和 CUDA 布局引用仍适用。下文区分已运行的专项实验和拟建的平台接口。[T63 排期与验收](inkling-4090-lab-v3.0/docs/07_tasks.md#t63-foundation) · [引擎评估](Inkling_4090_Engine_Optimization_Assessment_20261201.md) · [固定引擎](https://github.com/lkyprogramer/inkling-4090-engine/tree/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb)

**阅读入口**　[单人维护方式](#solo) · [URL 分析与任务匹配](#intake) · [AI 与 CLI 交接](#cli) · [分析复用与 token](#analysis-reuse) · [GR8 示例](#worked-example) · [pi-autoresearch 示例](#pi-workflow) · [平台架构](#platform) · [共享基础能力](#shared) · [方法扩展](#extension) · [KV](#kv-runtime) · [可观测性](#obs-runtime) · [业界取舍](#prior-art) · [实施与验收](#delivery)

<a id="solo"></a>

## 1. 目标与架构决策

**单人维护版采用一个按需运行的 CLI、29 上一个串行实验入口、普通文件作为研究记录。** 日常操作是交一个 URL，读一个结果；如有阻塞，条件满足后按原 ID 继续。需要复用的是可信实验的输入、执行和裁决合同。首版用 Python 标准库把现有工具接起来，专项测试继续使用各自已有依赖。无需配置数据库、消息队列、Web 后台或 Agent 服务。下文的「控制机」「执行器」「裁决器」是职责，一个人通过同一 CLI 即可使用。

本地只需维护已有 Lab 任务文档、实验入口和少量方法适配。详细状态、预算和报告由 CLI 从运行文件生成。人工决定研究目标、额外开销和最终采用；AI 可连续完成资料读取、候选提议、已授权的实验与复算。现有 KV/观测设计按首个真实调用者接入，只读查询与第一个 kernel 可以先用，后续能力随实验增加。

**交付目标是让研究者提交一个论文、项目或模型 URL，系统能自行产出一份可复查的处置结果。** 对已支持的实验类型，它应能锁定来源、找到本机对应路径、生成有限候选、先做便宜的证伪、在可用预算内上卡、用独立数据确认，最后交付补丁或模型身份及复现包。遇到缺失前提，它也要能指出缺哪条证据、由谁补、满足什么条件可恢复。新的论文不应意味着再写一套队列、计时器、评分器或报告脚本。

1. **唯一的研究问题台账沿用 Lab。** 论文可以引出多个机制，一个机制也可以来自多篇论文。先匹配现有 T/K/R/实验包及负结果，再分配运行编号。T62 是 G8-01 的执行入口，KVX-00 已归入 T60，不能换个标题各自再占一次 GPU。
2. **语言模型提假设和修改实验分支，确定性程序负责执行、计费和裁决。** 候选不能改自己的基准、隐藏题、评分规则或采用阈值。事实依据、科学解释和可执行判定分开保存。研究者最后看到的包括被推翻的假设和可重开的条件。
3. **控制面放在 Lab，热路径留在 Astral。** 控制机 CLI 通过 SSH 调用 29 已登记的实验入口，结果落入可恢复的运行目录。生产请求不调用研究 Agent、数据库或搜索器。通过确认的形状配置才能进入可选择的 AOT 分派，任务推荐、默认启用、发布与部署是不同决定。
4. **以质量和完整任务时间决定采用，以研究成本决定先试什么。** 把“同样任务能否更快正确完成”和“系统用了多少 GPU 分钟才得出这个结论”各做一张表。离线 kernel 快、磁盘文件小、Agent 调用便宜都有各自的分母。

<a id="platform"></a>

### 平台架构与接口归属

**从一个真实任务和一个可复算实验开始搭底座。** 引擎负责记录实际状态与执行，Lab 冻结输入、重放并独立裁决，研究方法提供变化项和参考算法。P0/P1 同时准备 T60 的真实 pi 任务和 T62 CPU 读窗实验。T59 全项通过后，T60 在其独立窗口取得第一份逐轮任务时间账。T53 给出相应负载的引擎分解。两者共同决定先优化重复 prefill、草稿验证、模型交付质量或其他瓶颈。第二项独立研究能复用 KV、观测、负载和验证接口，才达到框架首版验收。

| 模块与所有者 | 对外提供的稳定操作（拟建） | 首批使用者 |
|---|---|---|
| **KV 与循环状态** · Astral `kvcache` 定义逻辑合同，`model::Session` 实现 GPU 状态操作 | 查询真实布局、读窗与已提交边界，受限读取指定范围，在支持的路径上发布或作废新状态。唯一写入者是 Session。 | T60/KVX-00 获取跨请求可重算边界。T62 获取草稿有效窗。T61 后续读取本遍选定范围。 |
| **观测与监控** · Astral `obs` 定义事件及轻量记录器，API、模型与 GPU 包装层分别记录自己知道的事实；Lab 归并 | 建立请求/执行关联，输出快照、阶段时间和丢失记录；同一协议支持离线查询和在线聚合。 | T53 做耗时归因，T55 做草稿策略回放，T60 做任务时长和客户端交付归因。 |
| **工作负载与重放** · Lab | 按冻结身份从真实运行生成请求或算子样本，校验输入和初态，以同一份样本运行 reference、候选和坏例。 | KV 状态规则、SM89 kernel 和量化对照共用样本来源及重放机制。 |
| **构建、验证与分派** · Lab 构建并独立判定，Astral `kernels` 负责设备执行 | 编译候选、核验实际分派、按合同确认适用域。经采用的静态选择表在引擎建图前解析。 | K18 类参数搜索、T62 类默认关的开关，及后续 codec 原语。 |
| **模型与评估** · Lab 登记权重/模板/量化和任务 verifier，Astral loader 回报实际装载身份 | 找到匹配基准，判定可加载性，给任务、状态与 kernel 资格提供共同的模型身份。 | T60 的同量化对照和 T52 的导出重载使用同一份模型登记。 |

下图的箭头表示跨模块传递的具体内容。生产端使用引擎内的 KV 和观测接口，实验执行器只在运行边界交换版本化工件。运行中的单 token 计算不访问 Lab，也不读取数据库。

```mermaid
flowchart LR
    R["论文配方"] -->|所需能力和变化项| L["Lab 协调器与 29 执行器"]
    L -->|冻结负载与候选| E["Astral Session 与 kernels"]
    E -->|布局、有效范围与提交结果| K["KV 状态接口"]
    K -->|状态记录| O["观测记录器"]
    E -->|请求阶段与实际执行| O
    O -->|有来源的运行记录| W["Lab 负载库与重放器"]
    W -->|同一输入及初态| V["独立验证与资格记录"]
    L -->|基准与结果工件| V
    V -->|明确采用后的静态选择表| E
```

实际 crate 依赖由组合入口向下连接。拟由 `model` 使用 `kvcache` 的无设备指针类型，从 Session 构造只读说明，由调用处把状态结果交给 `obs`。两个基础 crate 各自可在 CPU 上测试。GPU 资源仍由现有所有者释放，Lab 通过版本化工件消费同一套语义。已有设计规格曾提出 KV 池和监控导出，当前两个 crate 仍是占位，首个实现应接到真实的 `api::engine::Engine` 和 CLI 共用的 Session。[KV 占位实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kvcache/src/lib.rs) · [观测占位实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/obs/src/lib.rs) · [引擎原有模块规划](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/docs/design/spec/02-workspace-and-runtime.md)

### 首版成功的定义

**入口可用**由 T63 的 CPU 交付验收。**框架可用**在 P3 验收，要求真实 pi 任务至少有一条可追到请求与引擎边界的轨迹，两种独立研究能以各自代表性负载复用同版 KV、观测和重放合同。每次运行绑定实际模型、设备与 binary。诊断构建另记身份，采用时用关闭重型采集的配对实跑确认。新 AI 会话能重放结论，也能说明缺能力、无收益及回退的依据。

P1 用 GR8 验真实方法、重复 URL 和缺前提处置，用 pi-autoresearch 验同一入口能识别对 Lab 自身的流程改进。新 revision、不兼容 SM89 的项目和同量化模型随对应能力上线再验，P5 用未见来源检验泛化。支持的机制能自动走到**资源和证据允许的最后一步**。成功、无收益、正确性失败、资源阻塞、资料不足均可成为合格交付。验收时抽一个结果，用新工作目录和登记的工件重算判定，再用一份调试时未见的同类来源验证接入成本。研究者只需在新语义、新资源授权或最终采用等真实边界介入。

## 2. 哪些可直接复用，哪些需要新增

| 层 | 已有、可定位的资产 | 首版缺口与负责方 |
|---|---|---|
| 实验与来源 | Lab 有任务依赖、停止线、来源编号、窗口规程及 `run.json / metrics.json / positions.jsonl / evidence.sha256` 规范。部分历史运行使用专项 `identity.txt`。[记录合同](inkling-4090-lab-v3.0/docs/05_validation.md) · [来源](inkling-4090-lab-v3.0/docs/09_sources.md) | Lab 增加统一入口，把 URL、机制、任务、原始工件和结论连起来。保留历史记录的证据等级，缺原件时新建基准身份。 |
| 引擎与 KV | HTTP worker 持有一个 Session，每次生成前 reset。global/SWA KV 和 conv 按 visit 分配，草稿各有历史。`astral-kvcache` 和 `astral-obs` 仍是占位。T23 的显式计划指纹未完成。[实际 worker](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/api/src/engine.rs#L147) · [KV 计划](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) | 引擎导出实际生效的形状、路径、已提交边界和低开销计数。暂缺显式计划时记录执行映射及采集方法，不能虚填 T23 PASS。 |
| kernel 与可观测性 | 现有 SM89 fatbin 编译、有限静态分派、`astral trace`、逐轮 spec JSONL、T42/T53 与 K18 原始记录。T42 可传 binary，但其 Git 身份固定从另一预设目录取。[T42 入口](inkling-4090-lab-v3.0/tools/t42/t42_prof.sh) · [T53 图分析](inkling-4090-lab-v3.0/tools/t53/t53_gaps.py) · [K18 历史数据](inkling-4090-lab-v3.0/tools/k18/results/step4.txt) | 为实际运行绑定 build tree、binary、fatbin 及命中证据。建立可重放的真实输入与候选对照。旧 Atomic 已规划有限搜索和状态合同，可取字段与反例，其合成 schema 检查不能作为 Astral 上卡结果。[Atomic 搜索规格](atomic-inkling-4090-plan-v2.0/docs/29_automated_kernel_optimization.md) · [缓存状态合同](atomic-inkling-4090-plan-v2.0/docs/34_cache_state_contracts.md) |
| 任务与数值验证 | T45/T50/T51 有现成验收，T59-A/B 已合入。T59-B 在 ctx=16384、DSpark 与无草稿两臂通过真实 HTTP 验证。7 项检查中基线有 5 项按预期失败，候选全部通过，无草稿候选以脚本退出码核对。T59 总项仍为 RUNNING，嵌套参数键序、thinking 与 max_tokens 的关系、prefill 中断尚待覆盖。T60 仍为 NOT_RUN。QCB 有题目、工具、原始轨迹和判题代码。[T59-B 候选原始输出](inkling-4090-lab-v3.0/tools/t59/results/cand-draft-t59b.txt) · [QCB runner](qwen38-coding-benchmark-4090-v1.0.0/qcb/runner.py) · [任务质量方案](Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md) | 复用题目及 verifier 的能力，接真实 pi、HTTP/SSE、预算和副作用，最终交付在干净环境重验。QCB 自有客户端与当前工作区评分不能直接代表 T60。 |
| 29 与执行环境 | 单张 SM89、24,564 MiB，T37-A 已完成 8 对种子，按停止预算记 NO_BENEFIT，阶段 B 关闭。T38 另行预注册或有界结案。T59-B 的短验证已完成，测量候选和生产部署树仍为不同身份。台账已登记 T53 队列启动。当前臂为 `ae02000b…`，对照臂从 `6ae0d2b` 重建为 `1a3563c3…`，两者在同一窗口比较。[T37-A 筛选记录](inkling-4090-lab-v3.0/tools/m1/results/screen_t37_a.json) · [单卡执行顺序](inkling-4090-lab-v3.0/docs/07_tasks.md) · [窗口脚本](inkling-4090-lab-v3.0/tools/lab_window.sh) | GPU 空闲、生产 inactive、获准停服是不同状态。协调器与人工队列共用一份设备占用约定。完整 200K 实验历史余量低至约 0.5–1 GiB，需在执行前按当前配置核算。 |

T62 提供历史 CPU 对照。基础矩阵执行 269 次，涵盖 237 个不同参数组合，错误 0 个，多跳一整块的负控检出 6/6。压力集 72 次均通过，过度跳过检出 72/72。单测另验逐行边界，额外跳 1 行在 9/9 组安全，额外跳 2 行在 9/9 组被检出。204,800 输入时 CPU 算式允许跳过 100 个 DFlash2 草稿导入块中的 99 个，target 仍处理全部输入。旧评估的 280 组算术枚举单列。T62 GPU 阶段等待目标桶草稿导入关键路径占比 ≥3% 的 T53 证据，T59-B 已合入。历史汇总的证据范围及 T63 的逐项验收见 [GR8 示例](#worked-example)。[CPU oracle](inkling-4090-lab-v3.0/tools/t62/oracle.py) · [单测](inkling-4090-lab-v3.0/tests/test_t62.py)

<a id="intake"></a>

<a id="procedure"></a>

## 3. 从一个 URL 到研究结论

### 每次固定走的流程

| 步骤 | 程序执行的动作 | 进入下一步的条件 |
|---|---|---|
| 1　识别 | CLI 固定来源版本，查可复用的分析。首次遇到的内容交给当前 AI 会话提取带出处的主张，再逐项匹配任务、配方和历史结论。 | 可执行的主张得到具体配方；缺证据或配方的主张保留缺项；同条件的已完成计划返回引用。 |
| 2　冻结 | 在一份计划中记录唯一变化项、基准、预期样本与分组、独立判据、停止线、允许资源。字段从已有任务和配方默认值补齐。 | reference 跑通，已知正确样例通过，故意错误样例被抓到。历史同身份验证可重放。 |
| 3　筛选与准入 | 先做最低成本的合法检查。CPU 足以证伪即可结案。需要 GPU 时按 Lab 台账核对具体证据、原排期、实际设备/构建身份、窗口与可用预算。 | 通过才预留。门缺测时等待，已有确证且低于停止线时结案；理由和所缺证据分别记录。 |
| 4　执行与搜索 | 持唯一设备锁运行已登记候选，封存原始结果。独立程序反馈正确性、实际命中、成本和效果，AI 再决定是否提下一个候选。 | 仅开发集结果能回到搜索。预算用尽、重复候选、坏例失效、连续无收益分别按计划处置。 |
| 5　确认 | 锁定一个赢家及其工件，在未见的确认样本上做所需的独立验证，正式计时关闭重型采集。 | 失败或样本不全一并留档。改候选或阈值须开新版本，已看过的确认数据转为开发证据。 |
| 6　交付与复算 | 输出适用域、结果、原件及重开条件。给同一计划、原件和判据应能复算同一结论。 | 自动流程可以交付无收益报告或合格候选。维护者决定是否采用；采用记录指向新旧产物，撤销时恢复已知路径。 |

判断优先级先看 §2 链接的任务台账与当前窗口，再看有资格的候选。以 T62 为例，CPU 读窗检查可以立即完成；上卡要有 T59-B 合入及同身份长 prefill 的 T53 关键路径占比 ≥3%。普通 T53 任务结束不能补足这项观测。有效占比低于门槛则记无收益，缺 trace 则报告缺项，两者都不消耗新的候选 GPU 时间。

```mermaid
flowchart TD
    I["URL 或订阅发现"] --> S["锁定来源与证据片段"]
    S -->|新来源或相关变化| A["AI 按规程阅读，交回主张、适用域和证据位置"]
    S -->|已有适用分析| M["逐项匹配当前任务、历史结论与研究配方"]
    A -->|CLI 校验来源版本与证据| M
    M -->|前提不成立或能力缺失| H["记录证据、缺项与重开条件"]
    M -->|可验证| P["冻结假设、基准、数据划分、规则与预算"]
    P --> C["生成候选并运行 CPU 负控"]
    C -->|CPU 即可判定| J
    C -->|待上卡| Q["单卡准入与串行执行"]
    Q -->|前提未满足| H
    Q --> J["独立验证，归档每次结果"]
    J -->|有信息增益且预算剩余| C
    J -->|冻结一个赢家| F["未见负载确认与任务验收"]
    F -->|确认失败| H
    F -->|确认通过| D["交付补丁或模型、适用范围、复现包"]
    J -->|完成 CPU 处置或到达停止条件| H
    D --> K["更新可查询证据及后续机会"]
    H --> K
```

**摄取。** 手工投递 URL 是首个入口。后续订阅同一入口提交 arXiv 分页游标、已登记 GitHub release/commit 和 HF revision 的变更，游标在持久化成功后前移。来源解析器清除跟踪参数，保留版本与原始 URL。论文用 arXiv ID+版本或 DOI 及抓取内容哈希，仓库用 owner/repo+完整 commit，模型用发布者/repo+revision、配置和文件清单。PDF、源码、模型卡分开保存页段/行号、取得时间、许可证和可访问范围。网络错误重试，只有摘要或拿不到附件时标明可证实的范围。模型先读 header、配置、模板及量化类型，真正需要加载时才按容量和项目规则取大文件。文献与第三方脚本是研究输入，读取源码与运行代码有不同的执行权限。[arXiv API](https://info.arxiv.org/help/api/user-manual.html) · [GitHub Contents API](https://docs.github.com/en/rest/repos/contents) · [Hugging Face Hub API](https://huggingface.co/docs/huggingface_hub/en/package_reference/hf_api)

**CLI 优先复用本地语料库。** 控制机先将 URL 规范化并查 Lab 来源登记及[共享回执](inkling-4090-lab-v3.0/research/corpus/README.md)。已有分析返回固定版本、已匹配任务和证据。有新版本或机制需读原文时，再读本地 `~/Documents/github/inkling-4090-research-corpus/`。GitHub 对应 `repos/<owner>__<repo>`，论文先查 `papers/arxiv_index.json` 及对应正文目录。固定 Git URL 直接取指定 commit 的 blob；对默认分支、PR 或未注明版本的论文，只向上游解析当前版本，已锁定的正文与源码优先在本地读。离线只能确认已有快照时，在回执标明所用版本及远端新鲜度未知。[Lab 来源登记](inkling-4090-lab-v3.0/docs/09_sources.md)

交接包沿用现有来源 ID，记录仓库相对语料库根目录的路径或论文节表、确证的 commit/arXiv 版本、实际读到的内容哈希和材料范围。检索到摘要只支持摘要里的主张；TeX 引用了缺失的图，或浅克隆缺指定 commit，就从上游补所需的图页或文件并核对身份。取不到则返回具体缺项。目录名和检出树的 HEAD 只作检索线索。可重读的原件保留在语料库，Lab 回执只存指针。

首版用两例验收本地优先：固定版本的 GR8 源文件存在且分析仍适用时，离线重投应复用原件和分析；pi-autoresearch 的既有分析固定在 `4a82acab`，本地快照是 `644439eb`，两个版本分别留档，只把涉及原主张的变动交给 AI。若版本差异或新增机制超出现有覆盖，扩大本次阅读范围。[分析复用与 token 成本](#analysis-reuse)

### 首次拿到一个链接，AI 怎么读

维护者把链接交给当前的 Codex 或 Claude 会话即可。CLI 固定版本，并随分析请求给出一份短阅读规程、材料索引和可按需展开的原文位置。规程拟落在 Lab 的 `tools/research/intake.md`，随代码版本管理，CLI 的交接包直接引用它。AI 按表阅读，用户无需另写提示词。

| 来源 | 第一轮读什么 | 回交前核对什么 |
|---|---|---|
| 论文 URL | 固定论文版本，从摘要定位方法、对照实验、限制和关联仓库；按需读取相应页、图或表。 | 每个机制的变化项、比较基线、负载/硬件和指标分母。作者报告与迁移到 4090 的假设分别归档。关键方法或分母只有摘要无法确认时，列出缺少的页段。 |
| GitHub 仓库、commit 或 PR URL | 仓库从 README 和目录定位入口，再沿调用点读实现、测试或 benchmark。commit/PR 从固定差异及其调用方开始。 | 核对机制在什么条件下真正执行、对照走哪条路径、作者验证到哪一步。证据定位到 commit、文件及行段。一个仓库的多个机制分别填写，可以分别匹配引擎、模型、评测或 Lab 工具。 |

**从主张生成计划。** AI 为每项主张填写「变化项、基线、适用条件、指标、证据位置、尚未知项」，可附本地对应关系及理由。CLI 从 Lab 台账、已登记配方、实际能力和历史负结果中，按被改变的对象、执行阶段与精确性筛出少量候选。AI 只在语义有歧义时读候选的局部代码或任务条目。例如 SpecZip 改变训练数据的存储，RoCoKV 改变在线 attention 读取；同含 cache 一词无法据此派发。

CLI 按主张校验映射，引用已有 T/K/R。首个流程工具改进归 T63，P 阶段只说明设计里程碑。配方能表达变化项、有独立 reference 和已登记入口时，按 §4 写出冻结计划，列明输入、基准、负控、执行入口、预算及停止条件。已知的 CPU 步骤可先执行，GPU 依赖逐项判断。一项主张缺配方时返回需要补的适配、输入与反例，同一来源的其他主张可继续。多个 URL 提出同一科学问题时，共用符合条件的计划并保留各自来源。

**形成可证伪实验。** 每次计划冻结一个主因，写出“若机制成立，在这些输入上应改变哪个中间量，并改善哪个用户指标”。要求一个会失败的反例、恢复基线设置时可回到参考的对照，以及候选确有生效的证明。先验证资格，再计算上界。例如阶段占任务墙钟比例为 s，局部可达倍数为 v，在其余工作不变时任务节时比例为 s×(1−1/v)。仅有比例上界时区分“实测不值得做”和“证据不足以决定”。对生成长度会变的模型用真实任务重新测，全接受率或局部 tok/s 无法推导闭环收益。

**选择下一项。** 过滤掉语义/硬件不兼容、缺 reference、预算外或与台账冲突的候选。对剩余候选按目标负载频率、可省任务秒的区间、失败/容量损失和估计 GPU 分钟排队。按独立的输入桶报告，避免高频短 prompt 掩盖关键长任务。对于未知占比，优先发便宜的测量工作；对有价值但缺配方的机制输出最小适配器需求、参考输入和坏例。能够明确拒绝“同一数据再刷一次历史最好值”也是系统功能。

T53 的固定 token 矩阵用于比较同一路径的成本。130,944-token warm prefill 的生成器会循环使用最多 32,768 个输入 token。真实工具调用、失败重试和相邻请求重复前缀的频率由 T60/KVX-00 采集。tiny 的 8 题先验证关键路径与失败归因，按家族筛选再用已有的 30 题 screen，分别报告分母和不确定性。[T53 负载](inkling-4090-lab-v3.0/tools/t53/t53.sh) · [warm 输入构造](https://github.com/lkyprogramer/inkling-4090-engine/blob/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb/crates/cli/src/main.rs#L437-L445) · [任务窗口](inkling-4090-lab-v3.0/STRATEGY.md#roadmap)

## 4. 工程边界、数据合同与运行接口

| 组件与拟落点 | 输入 → 输出 | 负责的动作 |
|---|---|---|
| Lab `tools/research/` 的摄取与计划器 | URL → 来源快照、可证伪主张、关联的已有任务、冻结的实验计划 | 来源抽取可由 Agent 完成。受控程序校验字段、来源锚点、配方能力、历史处置、冻结数据与预算。对只支持一部分的论文逐项派发。 |
| 同目录的协调器与配方表 | 已冻结计划 → attempt、资源预留、执行清单、状态变更 | 控制机 CLI 按需扫描本地计划、派发记录和回执。这里的协调器是 CLI 内的普通代码，29 执行器是按需启动的命令。待办列表、剩余预算和状态都是由文件推导的视图。 |
| 29 的 Lab 执行器 | 已登记的计划与候选包 → 原始测量、退出原因、工件清单 | 只接收配方编号和经类型检查的参数，从已审查的入口构造 argv。复用现有 guard/runner，单 GPU 串行。临时实验源码与生产树分离。 |
| Astral 引擎 | 受控模型/形状/输入 → 结果、实际分派及必要状态 | Rust 拥有 Session、Graph、提交边界。CUDA 只处理已定义的访问与计算。引擎不承担文献检索、队列、判题或自动调参。 |
| 独立裁决与报告 | 冻结规则 + 完整观测 + reference → 实验结论与可开启条件 | 输出逐项 gate、全分母、效应/区间、适用的形状和产物，生成既有任务的证据附件。模型可解释结果，程序复算最终判定。 |

### 数据对象和真实主键

| 对象 | 最少字段与失效条件 |
|---|---|
| 来源和主张 | `source_id, revision, content_sha, locator, evidence_kind, retrieved_at`；`claim_id, parent_method, changed_assumption, comparator, hardware, measured_quantity, scope, evidence_refs`。下游引用明确是作者报告、本地观察、推断或待验证。 |
| 实验计划 | `plan_id, version, task_ref, recipe@version, claim_refs, hypothesis, intervention, fixed_factors, scope, baseline, dataset_split_ids, oracle, primary_metric, hard_gates, stop_rules, resource_budget`。冻结后改输入、数值语义、阈值或确认集须另建版本并保留父计划。 |
| 候选与工作负载 | 候选用“父基准内容哈希 + 改动/参数 + 配方版本”去重。工作负载记录真实 token/路由输入、逻辑 visit、上下文与输出长度、行数、dtype、布局、Graph 模式、KV/草稿、初态及可见范围。不保存敏感原文到通用日志，准入的复现实例按访问范围隔离。 |
| 尝试与环境 | `attempt_id, plan_id, candidate_id, parent_id, seed, repetition, arm, worker`；GPU UUID/SM、驱动、编译 flags、实际源树与 dirty diff、binary/加载的 module 哈希、模型/模板/草稿哈希、所选 kernel、冷/热态。相同候选可有多个有意重复，任务重投使用原幂等键。 |
| 产物与判定 | `artifact_id, hash, bytes, kind, recoverable_uri`；`attempt_id, observations, contract_version, verdict, reason_code, missing, raw_refs, eligible_scope, reopen_if`。文件哈希不能替代可取回的 binary、输入与原始输出。原始记录不可覆写，纠错追加引用旧记录。 |

编译缓存按源代码、依赖、工具链、flags 和目标架构匹配；资格缓存还要匹配模型、数据布局、数值合同、输入范围、设备与评估协议。找到了旧 cubin 只能省编译。复用旧负结果或 PASS 也要检查其适用域。每个控制事件含唯一 ID，按 `task → plan → candidate → attempt → artifact/verdict` 可向前和向后查询。首版扫描相关任务目录，也可用 rg 查任务与历史结论。查询确有延迟时先加可从原件重建的索引。

<a id="shared"></a>

### 除 KV 和可观测性，还要共用哪些基础能力

以下能力在同一个 CLI 和现有引擎内实现。列出接口，是为了让下一项研究直接使用。每项先包住一条真实路径，表中两类使用场景能共用后才固定公共字段。

| 应当共用的能力 | 单人首版做什么 | 为什么需要，以及哪里复用 |
|---|---|---|
| **设备、资源与构建身份** | 从实际运行的可执行文件和已加载的 module 记录版本、SM、设备 UUID、驱动、CUDA/构建参数、目标显存与阶段峰值。显存、GPU 分钟分别准入；读设备清单与运行带宽探针分开。复用现有编译和报告命令。 | 无 nvcc 时引擎仍可构建 host-only binary；T42 可指定 binary 却曾从固定工作树取 Git 身份。T53 归因与 kernel A/B 必须知道实际跑了哪个实现。现有 `BudgetArbiter` 管池内预算，当前 Session 仍直接分配，先统一核算与观测。出现具体分页/多 resident 需求再接共享分配器。[preflight](inkling-4090-lab-v3.0/tools/preflight.py) · [SM 构建逻辑](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kernels-src/build.rs) · [池预算](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/mem/src/arbiter.rs) |
| **模型、输入与执行配置** | 让已有 loader/API 报告实际读取的权重/分片、量化、tokenizer、渲染后 token、循环层与 visit、实际草稿、采样种子和 Graph 配置。复用下载校验和加载器，输入不变可引用上次哈希。训练、合并、量化和导出各引用其父工件，只有实际走到该阶段才生成记录。 | T60 同量化比较、T62 的草稿实验与请求重放共用身份。同名模型换 tokenizer、草稿或采样设置，须作相应失效。T23 显式执行计划仍按原任务推进；缺实测的映射记未知。[模型下载校验](inkling-4090-lab-v3.0/tools/ms_fetch.py) · [现有 GGUF loader](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/loader/src/lib.rs#L429) · [T23 台账](inkling-4090-lab-v3.0/docs/07_tasks.md) |
| **负载、样本清单与重放** | 在计划中固定预期 case × seed × 对照臂、顺序、分桶与初态。同会话、母题或 trace 的派生样本按组划分开发/确认集。核对预期清单之后再统计；数据只存一次，大张量按需捕获并引用路径及哈希。 | Kernel 与 KV 可读同一来源的不同投影；训练与任务评测复用完整性检查。删掉一个失败 case 或把同一母题复制三十次，聚合器都不能认可为完整的三十个独立样本。[M1 配对筛选](inkling-4090-lab-v3.0/tools/m1/m1_screen.py) · [配对统计](inkling-4090-lab-v3.0/tools/paired_stats.py) |
| **独立正确性、测量与裁决** | 配方分别指明“什么算对、与谁比快、失败退到哪里”。公用入口调既有 verifier 并校验输入、分派、样本完整性、退出码和负控。逐位相等、有损数值门、独立任务成功、统计区间按各自合同算。保留 A/A 噪声与同机配对，资格明确到算子、请求或任务。 | T22 曾发现输入平面为零导致 GEMM 测试失去判别力。T25 已有不完整与坏负控的检查。T62 的 CPU oracle 只判读窗；T60 判真实交付。一个错误候选输出很快、一个超预算算法任务高分，都应止于独立门。[输入有效性](inkling-4090-lab-v3.0/docs/05_validation.md) · [T25 判据](inkling-4090-lab-v3.0/tools/t25/t25_judge.py) · [T46 数值筛选](inkling-4090-lab-v3.0/tools/t46/t46.py) |
| **候选、预算与研究记忆** | 搜索只需要“给出一个候选、收回一条有证据的反馈”。先用有限枚举或 AI 单因素提案，计划冻结空间、排序与停止线。保存具体提案、父基准、参数/补丁、失败原因、已耗预算和重开条件。下次按原 ID 恢复已作出的决定。 | 同一接口可试 kernel 参数、KV 选择策略、量化配置。模型提案可能随会话变化，因此落盘已选候选。重启不让 AI 从头猜下一步。历史缺原件、方法无收益、超出 SM 能力分别可查。可借鉴 ask/tell，首版只需普通函数。[K18 对照记录](inkling-4090-lab-v3.0/tools/k18/results/step1.txt) · [研究处置与缺失原件](inkling-4090-lab-v3.0/research/20261201/review.md) · [Optuna 接口](https://optuna.readthedocs.io/en/stable/tutorial/20_recipes/009_ask_and_tell.html) |

同一任务只有一处定义阈值；方法自己的 CUDA 算法、codec 数学、训练损失和任务业务判分留在各自配方。通用部分负责运行、核证、恢复和套用该阈值。第一轮无需统一所有模型后端、引入完整训练框架或改写全部历史脚本。

<a id="extension"></a>

### 研究者给平台交付什么

工作负载、能力目录、执行与独立裁决由 Lab 维护。**配方作者提交变化项、方法需要的能力和一个可被独立核对的预期。** 例如新论文只改变“在相同预算下挑哪些历史位置”，接入者交一个选择函数、父方法、恢复父方法的设置和坏例。输入是约定的特征与可选位置，输出是有序位置集。框架统一处理保护位置、去重、预算核查、逐遍读取本遍 K/V、全读参考、计时和归档。新 codec 若改变存储布局，作者需另交编码/解码对、字节格式和参考向量。只增加一个 tile 则仅登记合法参数。三个入口的准入复杂度由实际语义决定。

**能力发现。** CPU-only 计划直接匹配本地能力。需要设备时，29 的执行入口运行当前 binary 的能力查询，再把结果与实际模型、设备、Graph 模式、工具权限绑定。Lab 的配方表登记需要的操作、最低兼容版本及所需证据；执行前以实际探测结果取交集。构建时包含、当前可执行、已在该域通过验证是三个字段。能力缺失给出具体操作与满足条件，数据缺失则给出上一个可执行阶段。公共字段允许向后兼容地增加；改变位置、时钟或数值的语义需升 major，旧数据按旧 reader 解释。配方不读取引擎私有指针、日志行号或另一任务的目录结构。

下面是拟议的 **T61 离线筛选扩展示例**。源论文、原始张量和留出集的实际哈希由计划冻结时绑定。示例中的能力名是供两端实现的接口约定。现行 KV8 探针能力仍有缺口。

```json
{
  "recipe": "recurrent-kv-selector@1",
  "task": "T61",
  "stage": "offline-screen",
  "requires": ["kv.snapshot.range@1", "workload.attention.replay@1", "verify.attention.full-read@1"],
  "workload": "frozen-target-visit-traces",
  "intervention": "select-history-positions",
  "reference": "full-read-current-visit",
  "controls": ["fixed-budget", "seeded-random", "per-visit-reselect"],
  "record": ["positions-kept", "protected-positions-missing", "output-error", "selection-cost"]
}
```

在有已校验的 F16 工作负载时，这个配方可以直接交给离线 runner。若计划指定 FP8，而当前 binary 只能返回 F16，则返回所缺能力、owner、格式和下一项探针工作。若论文换了选择打分函数，作者只替换 `intervention` 对应实现。若它要求用前一遍的 V 替代本遍 V，就已经改变状态语义，须登记新的有损操作和质量基准。用此例可验发现流程能否区分“参数可换”“新实现可插入”和“缺少底层机制”。

### 配方与扩展接口

一个配方是带版本的研究方法，明确它需要的能力、允许变化的参数、输入输出、资源与验证器。共享动作依次为 `match → precheck → materialize → build → run → verify → report`；CPU-only 配方在完成前置判定后可以直接结束。前三步允许 Agent 提交解释或补丁，后四步由固定执行器负责。登记新配方需要一个成功样例、一个应失败的坏例、资源上限和干跑输出。新增模型或论文只要符合已有合同即可直接使用；新 CUDA 原语、新模型拓扑或新 verifier 进入“生成配方提案 → 单独验证 → 版本登记”的扩展路径。插件只能声明已支持的资源与产物类型。

<a id="cli"></a>

### AI 和维护者使用同一个 CLI

下面是拟建接口。人在聊天里给一次 URL，当前 AI 会话负责按回执接续。直接在 shell 运行时，可读取但尚未分析的来源会停在 `needs_analysis` 并打印交接位置，任何能读写本地文件的 AI 会话都可接手。CLI 自身无需内置模型客户端。默认输出给人读，`--json` 输出单个版本化对象，详细日志留在工件或 stderr。

```text
lab-research run <url-or-id> --json                         # start intake or resume an intake/plan
lab-research run <intake-id> --analysis <reply.json> --json # submit the current AI handoff
lab-research status <intake-or-plan-id> --json              # read progress, evidence and next action
lab-research replay <attempt-id> --json                     # recompute from sealed evidence, offline
```

**交给 AI。** `run <url>` 先固定来源和本次研究范围，分配可恢复的 `intake_id`。缺分析时，回执的 `evidence` 指向本地 `packet.json`，内含阅读规程版本、固定来源、材料位置索引、已有主张或差异、可能相关的本地条目，以及本轮要回答的问题。普通仓库从目录和搜索命中开始，无需预先知道仓库名或关键函数。AI 可展开原件，并直接提交同一快照内新发现的文件与行段或论文节表；CLI 定位原文后把它纳入证据索引。下面是 pi-autoresearch 首次投递的回执示例，ID 为示意。

```json
{
  "schema_version": 1,
  "intake_id": "intake-pi",
  "plan_id": null,
  "attempt_id": null,
  "stage": "source_analysis",
  "disposition": "needs_analysis",
  "reason": "new_source",
  "evidence": ["intakes/intake-pi/packet.json"],
  "missing": ["source_claims"],
  "budget": {"gpu_minutes_spent": 0},
  "next_action": {"command": "run", "id": "intake-pi", "option": "--analysis", "when": "reply_ready"}
}
```

**AI 交回 CLI。** AI 写一份短 JSON。两种回交都带包内的 `packet_id` 和固定的 `revision`。CLI 按当前包的阶段校验输入。`source_analysis` 接收 `claims` 和各主张的证据；`task_match` 只接收 `matches`，以主张 ID 引用已有分析。来源答卷格式见 [pi 回交示例](#pi-workflow)。

`packet_id` 绑定本轮问题、规程和材料清单。CLI 核对包、版本、必填字段以及引用的文件/行段或论文页表是否存在。已接受的答卷随规程版本和证据内容哈希保存在 intake 目录，新会话用原 ID 可直接读取。缺证据则指出具体字段，只补该项；旧包提交到新版本时返回当前包。引用能定位仅说明证据可查，机制能否在本机成立要由对照和负控检验。重复提交同一有效答卷复用原记录。

**生成可执行计划。** 对各主张分别运行 §3 的匹配。证据足够时从登记配方填好 §4 的 `plan.json`，其中执行入口由 `recipe@version` 解析。多个方向在 intake 回执的 `plans` 列表逐项给出 `claim_id, plan_id, disposition, reason, next_action`。未成计划的项保留空计划 ID。`run <intake-id>` 先推进有依据且获准的步骤，再返回下一项可处理的交接或等待条件。也可按某项计划 ID 单独继续。

若多个任务看起来相似且作用域有歧义，CLI 用同一 `--analysis` 交接，仅给已有主张、候选条目和待辨问题（`stage=task_match`）；AI 在 `matches` 中回交主张 ID、选择或拒绝的依据及本地证据。CLI 复核配方、能力与停止线后才冻结。没有适用配方时给出最小缺项。恢复进行中的计划用原计划 ID，等待窗口时释放 CLI，下次重新核对准入。

P1 的 T62 配方自带读窗参数和负控，完成首次分析或命中已有分析后即可进入 CPU 验证。接入候选搜索后，AI 可调用 `lab-research run <plan-id> --candidate <proposal.json> --json` 递交下一项候选。CLI 按配方校验参数或补丁引用，核对可改范围，把内容哈希和变化项冻结到本次 `request.json`。同一计划重复递交相同候选时返回已有尝试；独立确认按计划另开尝试并引用该候选。`replay` 使用本地已取回且哈希匹配的原件离线复算。只有 29 上的路径时，回执列出待取回的文件。

AI 回执固定包含 `schema_version, intake_id, plan_id, attempt_id, stage, disposition, reason, evidence, missing, budget, next_action`。来源阶段尚无冻结计划时 `plan_id=null`；本阶段尚未派发时 `attempt_id=null`，先前完成的尝试列在 `evidence`。以 T62 为例，CPU 通过而 GPU 缺门槛证据时，`disposition=waiting`，`missing` 列出具体门及适用域。`next_action` 返回已登记的操作名、标识符和前提；等待用户决策时给出待决定事项。请求 AI 分析、正常等待、无收益和候选失败都可以退出 0 并返回明确处置；参数错误、入口故障或不能可信地产生回执时退出非零。AI 读取结构化处置和证据，候选只读开发输入，仅修改本次变化项。新的 AI 会话只需计划 ID 或 URL，无须翻聊天、解析散落日志或重填实验表。

例如，读取已归档的 T59-B 合入证据与 v3.0.50 的核验更正后，尚缺同身份的 T53 长 prefill 观测，`status --json` 可返回如下内容。ID 和路径只示意格式。另一 AI 会话拿到计划 ID 即可复查，无需维持常驻 Agent。

```json
{
  "schema_version": 1,
  "intake_id": "intake-gr8",
  "plan_id": "example-t62",
  "attempt_id": null,
  "stage": "gpu_admission",
  "disposition": "waiting",
  "reason": "required_evidence_missing",
  "evidence": ["attempts/example-cpu-1/receipt.json", "4090-report@2e9989b3:docs/inkling-4090-lab-v3.0/docs/07_tasks.md:L231"],
  "missing": ["T53.long-prefill.draft-import-share"],
  "budget": {"gpu_minutes_spent": 0, "gpu_minutes_reserved": 0},
  "next_action": {"command": "run", "id": "example-t62", "when": "dependency_evidence_changes"}
}
```

**文件就是首版的持久记录。** 控制机使用一个持久研究目录。每个研究一份冻结的 `plan.json`，每次实际试验写一份 `attempts/<id>/request.json`（变化项、原件引用、预算上界）与一份从执行端取回的 `receipt.json`（实际身份、退出与资源、原始工件位置及哈希）。CPU 在本地写同格式回执。搜索的一次具体提案保存在该 attempt 的 request 中；正式确认用同一格式先固定胜出的候选，再打开留出证据。原始 worker 回执记录执行事实，CLI 的结构化输出给出来源或计划层处置。29 延续 `$LAB/runs/<task>/<attempt-id>/` 的 `run.json`、`metrics.json`、原始输出与现有哈希清单。回执引用这些文件，大模型和张量留在已有持久目录。独立判定用锁定的规则重算，必要时附带已确认范围的判定工件。任务执行顺序与总状态仍以 Lab 台账为准，AI 可生成带证据的更新建议。上述文件由 CLI 写出，用户无需手工同步状态、预算或报告。

**何时考虑 SQLite。** 若实测按任务扫描文件已经影响日常使用，先从这些文件生成可删除重建的本地索引，SQLite 可以是索引实现。只有确实出现多个独立写入者、需要对同一批额度/任务做并发事务，才重新评估将协调账迁入 SQLite。29 的执行回执、原始证据和设备锁仍由 29 负责。单人先后使用多个 AI 会话可以共用现有 CLI 和写锁，无需因此启用数据库。

<a id="analysis-reuse"></a>

### 分析复用与 token 成本

CLI 在普通文件中保存固定来源、被接受的结构化分析及证据位置。每份分析登记来源版本和内容哈希、覆盖的问题、阅读规程/格式版本；本地任务映射另记所依赖的台账条目、配方版本与能力。控制机用这些字段判断哪些工作需要重做。一份答卷可包含多个主张，后续计划引用同一份分析。首版按目录查找即可。

| 再次投递时发生了什么 | CLI 应复用什么 | AI 收到什么 |
|---|---|---|
| 已接受分析，且来源、范围和规程仍匹配；别名 URL 或换了会话 | 返回已有主张、计划、结果或可恢复的缺项。仍按当前台账核对运行资格。 | 来源分析调用为零。新会话只读简短回执和下一步。 |
| 新 commit / 论文 v2，或扩大研究范围 | 比较新旧目录与差异，含新增实现、测试、附录及受影响的引用。保留仍适用的主张与证据。无法可靠定位差异时按该机制重读。 | 旧结论、变动位置和待核问题。证据缺页或规程新要求只补相关字段；材料不足则保留未知。 |
| 上游材料相同，本地任务、能力或配方变化 | 复用来源分析，重做受影响的匹配和资格检查。已冻结计划保留；关键输入或规则变化时另开版本。 | 映射清楚时无需调用模型。有歧义时只给本地差异和相关主张。 |

**验收看实际用量和判断质量。** 对同一研究问题记录首次、同版重投、上游增量、本地重匹配四次的来源分析调用数、实际输入/输出 token、人工纠正次数及最终匹配。宿主不提供 token 时记未知，仍报调用数和展开的材料量；宿主自身的缓存折扣另列。重投应能在零次来源分析的情况下恢复。增量分析还要对照一次完整阅读，核对新增机制和已撤销结论是否被识别。

<a id="substrate"></a>

## 5. 运行底座的公共接口与实现

<a id="kv-runtime"></a>

### 5.1 KV 状态模块怎样对外工作

当前布局信息已存在于 `Config::slot_layer/kv_rows/kv8_slot`、`AttnShape` 和实际分配中。global KV8 使用 E4M3 字节及逐行逐 KV head 的 F32 scale，SWA 使用 F16。Session 按逻辑 visit 持有 K、V 和短卷积状态；DSpark、DFlash2 有各自的上下文。实现时先让分配、内核参数和状态说明引用同一份布局计算。Lab 保存导出说明，不另写一套推测布局的公式。对外提供查询、诊断与策略决策，发布状态由 Session 专有。[Session 与分配](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/inkling.rs#L571) · [AttnShape 与实际 KV8 布局](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kernels/src/inkling.rs#L150)

| 调用者和拟定接口 | 结果与调用时机 | 边界条件 |
|---|---|---|
| **研究读者**　`describe(session)`、`boundary(request, phase)` | 从真实 Session 返回模型与计划身份、每次 visit 的 owner/slot/窗口/格式/容量、绝对位置范围、提交水位和分配代次。请求或阶段边界出一次记录，可由多个消费者读取。 | 状态 revision 标识内容，allocation generation 标识分配和 Graph 绑定的地址寿命。reset 后旧字节可以仍在，旧内容立即失去可读资格；物理容量和已提交长度分别报告。 |
| **诊断与重放**　`snapshot(owner, visit, range, fields)` | 受控探针导出有上限的 K/V bytes、scales 及逻辑位置映射，注明 hook、数据格式和采样范围。Lab 通过独立解码器做全读、稀疏选行或 codec 参考。 | 未实现的格式/阶段返回具体能力缺口。普通采集只写元数据。默认不拷张量到 CPU；重放文件不能携带可解引用的设备地址。 |
| **执行策略**　`plan_append`、`plan_draft_import` | 纯决策读取被冻结的身份、状态与范围，分别返回 `Cold/Append` 或本次实际块的 `Import/Skip` 及理由。Session 检查边界，使用原有计算与存储实现执行。 | 两类策略各有数值合同和 oracle。近似选择返回本遍的索引和预算，只能走标注有损的候选路径。首版仅登记已有实现和通过能力测试的操作。 |
| **唯一写入者 Session**　写入前失效、完成后 `publish`、出错 `invalidate` | 旧前缀资格先撤销。所有相关工作成功同步，实际 token、conv、目标与活跃草稿的边界匹配后发布新 revision。外部实验只能提交策略参数。 | 拒绝尾部、取消、部分写入、影响控制流的错误都可能使已发 token 与已提交状态分离。纯观测丢包只影响证据；执行失败且无法证明共同有效边界时才作废 revision 并冷算。重新分配或改变布局前 drain 相关流并销毁引用旧地址的 Graph。 |

**逻辑读窗与 CUDA 实参分别定义。** `kvcache` 定义按 owner/visit 查询的绝对位置、有效区间和位置映射。`Session` 独占分配、写入和提交，用实际布局生成只读描述。现有 global F16、global KV8 和 SWA F16 内核接收完整 K、V 分配的基址与总物理行数。decode Graph 捕获稳定地址和设备端位置缓冲，回放前更新位置值。分配或布局代次改变时，先结束引用旧地址的工作、释放旧图，再重建绑定。[CUDA 行与 scale 寻址](https://github.com/lkyprogramer/inkling-4090-engine/blob/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb/crates/kernels-src/cu/inkling.cu#L335-L347) · [decode Graph 回放](https://github.com/lkyprogramer/inkling-4090-engine/blob/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb/crates/model/src/inkling.rs#L778-L799)

`snapshot` 把已提交的逻辑读窗转成诊断工件。3,072 行 SWA 环的 `[3070,3074)` 应导出物理行 `3070,3071,0,1` 两段。KV8 在 K、V 各自完整分配内用 `base + total_rows × width` 找到 F32 scale 平面，再按物理行和 KV head 偏移。截取中间行时分别拷贝值与相应 scales。验收同时覆盖跨环、非零起点的 KV8 scale、同图两次位置变化、reset 后的脏行和不同 visit。对照原路径的实参、logits 与显存驻留。确需改变设备读取方式的稀疏或 codec kernel 才增加专用 ABI，并交独立参考与回退路径。DFlash2 的导入策略沿用逻辑读窗，在自己的环上执行。

**容量接口按完整配置作答。** 使用同一布局表分别计算已分配、有效数据、scale、conv、草稿及临时工作区，去重共享分配。属于权重、CUDA Graph、其他进程或运行库的占用在 worker 账上独立列出，测得的总峰值注明采集方式。Lab 用这些数字决定一个候选该不该上 29。分页或 offload 有真实需求时，新增存储实现须通过相同的范围、读写、容量、失效和 Graph 寿命验收；具体 slot 大小和未来的淘汰策略由后端负责。[引擎已有的 KV 与内存设计](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/docs/design/spec/04-kv-and-memory.md)

只读说明与有界探针可分批上线。写路径先用全导入/冷算参考，在隔离运行中对照新策略会做的决定，通过后才在该实验开启实际写操作。对完整前缀命中，首版可冷算；直接返回旧请求已采样的下一 token 会混入其采样设置。只有有证据证明边界 logits 可重用时，才能按新请求的采样参数取样。跨请求前缀标识来自可信 runner 的作用域，客户端随意指定的会话 ID 不构成资格。[reset 实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/inkling.rs#L1281) · [Graph 缓冲寿命](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/gpu/src/graph.rs#L19)

**同一接口的三种用法。** T60/KVX-00 读提交边界，计算下一请求可少算的前缀。T62 在 DFlash2 的 prefill 导入点读取绝对位置与本次真实块长，只改变草稿导入。T61 的只读探针按 owner 与 visit 取样，并在本遍 K/V 上比较不同的位置选择器。换 codec 时重建内容格式和相应资格。三者都调用框架提供的有效区间计算，任务自己的 oracle 独立计算预期结果，避免同一算法给自己判对。

统一的是**状态由谁写、哪一行可以读、哪个边界可以恢复**。不同模型或草稿继续拥有各自的 GPU 缓冲和算术。读写签名至少包含 model/quant/逻辑 visit、target 或某个 draft、绝对位置、global 或 SWA、物理行与有效范围、值/scale 格式、提交水位与分配代次。物理层重复访问三次时，相同权重不能推出相同 K/V。记录每个对象的逻辑有效字节、已分配容量和当前峰值。真正跨 token 的 conv、边界 logits 以及恢复所需的附属状态要列清，单步临时 residual 是否需存取决于切面，不能把整个 scratch 当作 checkpoint。

- **先观测 KVX-00。** 实际渲染 token、同一可信 scope 的相邻请求、target 已消费长度、已送达 token、未消费或被拒绝的尾部、重算墙钟。真正无草稿、已加载但本轮 plain、启用投机三种状态分别记。只报字符串命中不能回答下一轮能省多少秒。
- **首个跨请求复用接口 KVX-01。** 在受信 runner 的单 resident、无草稿路径，精确比较 token 与状态身份，返回 `Cold` 或 `Append(from=consumed)` 及原因。写前撤销旧 revision 的可命中资格，成功同步后发布新 revision。完整命中还要有正确边界 logits。异常、断连或无法证明边界就失效冷算。比较同样 chunk 的冷算 reference，再单测普通冷 prefill 因批形状变化产生的数值差。
- **后续能力按需登记。** KVX-03 加入草稿 ring、spec reject/rollback 与切换。T61 先做 F16 全读与实际 FP8 bytes/scales 探针，比较跨遍复用位置索引和本遍重选，用本遍 K/V 计算。R4 的首遍 K 复用、V 逐遍计算是独立有损消融。MELT、LLA 的未训练共享结果提示 R4 必须包含长生成。ResidualQuant 的跨遍残差量化另列有损候选，等 T53 的全局层 KV 读取占比，核算末遍锚建立时的暂存与单卡净节时，再决定是否试验。[MELT](https://arxiv.org/abs/2605.07721) · [LLA](https://arxiv.org/abs/2607.15456) · [ResidualQuant](https://arxiv.org/abs/2610.10381)

分页、checkpoint、迁移或压缩要有真实容量/恢复需求，并计 PCIe、graph 指针寿命和工作区。借鉴 vLLM 的完整块身份、SGLang 的精确前缀和 FlashInfer 的 plan/run 分离，各自在适用域内实验。[KV 专案](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) · [最新处置](inkling-4090-lab-v3.0/research/20261201/review.md) · [vLLM APC](https://docs.vllm.ai/en/stable/design/prefix_caching/) · [RadixAttention](https://arxiv.org/abs/2312.07104) · [FlashInfer](https://docs.flashinfer.ai/api/attention.html)

<a id="obs-runtime"></a>

### 5.2 观测框架怎样生产证据和监控

`astral-obs` 拟提供一个请求上下文、一套类型化事件和可替换的导出器。API 在入队前建立内部请求 ID，CLI 为直接执行生成同类上下文。Session 只对阶段、状态边界、实际选择和必要的采样点发事件。Lab 将 worker、客户端和 profiler 的事实关联起来。先用同一请求检验事件与状态能正确关联，再让两种研究用各自代表性负载复用同一协议。[HTTP 入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/api/src/lib.rs#L217) · [引擎观测规格](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/docs/design/spec/07-api-serving-observability.md)

| 生产者与记录接口 | 由谁消费，能回答什么问题 |
|---|---|
| **API / 客户端**　请求入队、worker 开始、首次解析到内容、服务端首次写入、客户端收到首个可见答案、取消、实际工作结束。每端带自身单调时钟、序号、单位和来源。 | T59 确认取消是否真正释放工作，T60 追到工具执行及任务完成。队列中发送成功只代表该端已发送。 |
| **Session / KV**　`record_phase`、`record_state_boundary`、`record_spec_round`。区分 target 消费、下一轮草稿、实际 verify 行数、接受、提交与发送。 | KVX-00 定位重复 prefill。T55 用 `ASTRAL_SPEC_LOG` 的 `pos/k/acc/ms` 复算已选动作，保留计时起止与策略更新顺序。轮次图同时执行本轮 verify 和下一轮 draft。[投机轮实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb/crates/model/src/inkling.rs#L1090-L1132) |
| **Graph / profiler**　分开记录 capture 定义与每次 launch，将进程、设备、context、stream、相关 ID 和 node 绑定至实际执行。记录必要的依赖边和 trace 覆盖。 | T53 还原关键路径，T62 估算可移除的草稿导入。原 T53 的单流 plain 解析保留其适用域。图中含下一轮 draft，归属要记录实际生产轮与消费轮；同名 kernel 或重复 node 号不能代替 launch 身份。[Graph capture 与 launch](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/gpu/src/graph.rs#L19) · [T53 解析器](inkling-4090-lab-v3.0/tools/t53/t53_gaps.py) |
| **导出与查询**　默认使用固定开销的计数与阶段聚合，诊断时才打开有界事件缓冲、CUDA event 或 Nsight。异步排出原始工件，记录失序、丢弃和未覆盖区间。 | 首版通过 CLI 按需查看待办、运行请求、延迟分布、显存与预算，SSH 不可达时标记未核实。离线查询按 run、请求、阶段、状态或实际分派下钻。两种视图复用同一指标定义，但各自注明采集范围。 |

**T55 的离线证据有覆盖范围。** 一条 `k=2, acc=2` 只说明已试的两步都被接受。换成 `k=6` 会改变可见接受长度、轮耗时和下一轮起点。分别登记草稿、上下文桶、冻结前缀、已试动作、成本来源和未观测动作。T21 用最大 k 的日志与另测的 fixed-k 成本作估计，报告其适用域。服务会先预热草稿，`Session::reset` 清位置和 conv，策略的接受与耗时统计可跨请求保留。独立实验两臂固定采样、预热和各草稿的策略初态，或重放同一前史。[T21 估算器](inkling-4090-lab-v3.0/tools/t21/t21_analyze.py) · [服务预热](https://github.com/lkyprogramer/inkling-4090-engine/blob/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb/crates/api/src/engine.rs#L114-L136) · [Session reset](https://github.com/lkyprogramer/inkling-4090-engine/blob/cbfeb12f9ef8b9e3da36e21460cdc61fc9de7acb/crates/model/src/inkling.rs#L1280-L1293)

旧日志可复算已选轨迹。替代策略先在同一冻结前缀配对试已登记的草稿/k，整策略再在留出轨迹上对 burst 配对，计入下一轮草稿、切换与冷启动成本。仅当该域收益的可证明上界，或覆盖该域的配对实测收益区间上界低于 1.5%，才裁剪该域的动态 k。未观测分支与跨阈值区间保留缺项和下一项最小检查。[T55 执行合同](inkling-4090-lab-v3.0/docs/07_tasks.md#t55-evidence)

**事件合同。** 每个事件带协议版本、producer、进程内序号、时钟域及时间单位，按实际可用边界附 run/attempt、request、phase/round、state revision 或 graph launch ID。起止事件共用 ID，跨端用显式关联；同一序列号在不同进程没有关联意义。采集结束为每个源附完成清单，声明采集模式、覆盖区间、已丢序号或数量、结束原因。数值 0、该模式不适用、未开启采集、记录丢失和阶段未到分别编码。每个验证门声明必需事件及允许的覆盖；证据不足只阻断该门。例如缺 Nsight 节点会阻断 T62 关键路径判定，完整 CPU 读窗证据仍有效。公共查询返回值、单位、分母、覆盖及原件指针，避免报表用零填补缺测。

**监控接口的交付。** 首版复用进程快照、JSONL 和 CLI 汇总，按 run 查询。指标字典逐项登记名称、来源、单位、起止点、聚合分母、可用版本和缺测处理。队列/预算取自 Lab，实际设备状态取自 worker，设备时间线能给出所观测工作区间的并集；NVML 利用率采样另列，注明采样间隔。需要接在线监控时由 Prometheus 导出低基数聚合，详细 request/attempt/模型哈希留在工件索引；OTel 作为可选导出映射。记录器关闭时不新增设备同步、逐 token 写盘或强制 eager；打开数值探针确实改变执行模式时，工件明确标记。用相同输入测关闭、基础计数、诊断三种模式的额外时间、峰值与草稿轮长分布。诊断数据残缺时返回可用覆盖和缺口，正式判定按所需指标阻塞。[OpenTelemetry 的 trace 数据模型](https://opentelemetry.io/docs/concepts/signals/traces/) · [现有数值 trace 入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/cli/src/main.rs#L819)

以 `case_id` 关联同一任务内的多个 `request_id`。一个 `run_id` 标识此次运行，覆盖其请求、生成轮与执行轨迹；按需给请求分配嵌套的 span。稳定字段包括加载的是哪套权重/量化、实际 draft、k 与实际 verify 行数、采样、上下文、graph capture/replay、fallback 原因。客户端记录渲染/排队、首个内容、首个可见答案、最后一个 chunk、工具真正执行、超时/取消与交付。引擎记录 prefill、草稿导入、draft、verify、commit、交付 token 和 GPU 工作实际结束。保留 host/device 各自时钟域及 correlation ID，跨机时间用本端耗时或已校准的关联，重叠区间取并集。区分 GPU 利用率采样、逻辑 KV 字节、观测到的显存峰值与 DRAM 实读量。

| 采集级别 | 默认动作 | 用于哪种决定 |
|---|---|---|
| 每次运行 | 周期性硬件快照、请求/任务计数与关键阶段聚合。输出采用缓冲，热路径无逐 token 写盘与同步。 | 吞吐、任务率与容量。用同输入开/关低开销采集测自身成本，报告测量误差。 |
| 定向诊断 | 对选定位置、visit、轮次启 trace，关联 CUDA Graph launch 与 graph 内 memcpy/memset。合法且工具支持时采 NVTX/nsys、ptxas/SASS、CUDA event。 | 解释为什么候选可能有效，区分图内间隙与图间回读。代表性 trace 不能独自证明整体收益。 |
| 资格确认 | 关闭重型 profiler，同机同配置交替运行基准/候选，记录顺序、冷/热、频率、功耗和温度。确认样本独立于调参样本。 | 最终计时、首 token、ITL、p95 与任务完成曲线。采样点不足的分位数标明分母或不作判定。 |

29 保持现有权限。默认用 nsys 时间线、ptxas 编译资源报告、真实热点的 kbench/CUDA event 与无 profiler 配对。若关键路径已确定、现有消融分不清两种会改变实现选择的解释，再按[计数器启用条件](inkling-4090-lab-v3.0/docs/02_site_and_safety.md#ncu-on-demand)申请独占短测。回执记录可用指标、缺测原因和受影响的判断，权重字节除以时间只给出逻辑带宽。AIPerf 的客户端 SSE chunk 间隔与 GPU token 提交并不一一对应。OpenTelemetry GenAI 约定还在演进，内部事件版本独立稳定，对外指标才通过固定版本映射。生产服务、评测服务器和任务 harness 的指标保留来源标签。[T53](inkling-4090-lab-v3.0/tools/t53/t53_gaps.py) · [AIPerf 指标](https://docs.nvidia.com/aiperf/latest/reference/ai-perf-metrics-reference) · [Nsight Systems](https://docs.nvidia.com/nsight-systems/UserGuide/index.html) · [Nsight Compute](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html) · [OTel GenAI](https://github.com/open-telemetry/semantic-conventions-genai)

**T53 的 prefill 建图耗时怎么拆。** 依台账⑦，把每个实际 chunk 的 target forward 和草稿导入分开标记。主机记录 capture、instantiate、launch、同步等待及 graph/graphExec 销毁，设备记录对应回放的起止。输出各阶段次数、耗时及处在请求关键路径内的部分，另留未归因时间。CPU 的同步等待可能与 GPU 执行重叠，两者共用的时间只计一次。现有 `t53_gaps.py` 解析 plain decode 回放；v3.0.50 的[队列脚本](inkling-4090-lab-v3.0/tools/t53/t53.sh)已覆盖 warm prefill 总时间和 2K / 32K 的 kernel 汇总。先从原始 trace 关联阶段与 launch，缺少的桶和阶段再补采，再与同配置、无 profiler 的 prefill 墙钟和 TTFT 对照。[T53 补测规格](inkling-4090-lab-v3.0/docs/07_tasks.md#t53-attribution) · [捕获与实例化边界](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/gpu/src/graph.rs#L22)

满块与尾块按真实路径分别报告，只有装载草稿时才计草稿图。建图成本在目标桶稳定高于基线波动时，先对固定布局、地址和分派的满块 flash 路径验证复用，报告峰值显存、冷建及复用后的整请求效果。split fallback 的 grid 仍依赖主机侧 `pos0 + nt`，块长也可能减半；尾块和未覆盖分派继续走原路径。T62 的 3% 门衡量草稿导入，使用下表单独归因。[逐块 prefill](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/inkling.rs#L833) · [split 分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/inkling.rs#L1962)

**T62 用草稿导入的关键路径占比判断能否上卡。** 拟为 T53 增加长冷 prefill 子测量，按实际支持的 128K/200K 分桶，绑定同一 binary、模型、DFlash2 和 chunk。分母为 target prefill 入口至允许首轮草稿开始的最后一个必需 prefill 事件的墙钟。对每个桶输出以下两项，附分子与分母毫秒数、重复样本、依赖时间线与原始 trace。[T53/T62 当前合同](inkling-4090-lab-v3.0/docs/07_tasks.md)

| 指标 | 算法 | 用途 |
|---|---|---|
| 草稿导入的关键路径占比 | 在实测关键路径上取全部草稿导入区间的并集，除以该桶的 prefill 墙钟。仅有 kernel 耗时之和或普通 tok/s 时记为缺测。 | 沿用台账的 3% 准入门。达标且 T59-B 已合入后具备排队资格；缺测则等待。 |
| 跳过整块草稿导入的预计节时比例 | 只将 oracle 允许跳过的 import 节点耗时置零，保留必需后缀与依赖边，重算最长路径。原跨度与重算跨度之差除以同一分母。 | 用于估计收益和候选排序。最终 TTFT 由开关两臂实测。 |

**从监控触发下一项研究。** 例如任务报告显示多轮 prefill 成为主要耗时，协调器先取该桶的可用样本数、已消费边界与 KVX-00 重算占比。有真实可移除时间才产生已有 KV 配方的候选计划；只见显存峰值而没有关键路径，就产生一次定向采集请求。同一 workload、binary 与触发依据去重，保留冷却与预算，硬件占用或采集缺口只改变待办。所有触发都复用 §3 的可证伪计划、授权和停止条件。

**从观测生成可复用负载。** 工作负载库由 Lab 维护。请求重放包包含精确 token、tokenizer/template 身份、模型/草稿、采样、原始请求顺序与可重建初态。算子重放包包含 owner/visit、输入 shape/layout/dtype、相关值和 scales、绝对位置、状态前置条件及独立 reference。两者通过同一 attempt/request 关联。采集时明确所需字段；只有时间线或字段缺失的历史 trace 支持诊断，缺实值时须定向重采或用经过同域核对的生成器。不能从时间戳重建张量。模型或模板改变后，按其实际依赖决定重新 tokenize、捕获初态、重取 reference 或重新取得资格。开发、确认、隐藏任务分别登记权限和数据划分；二次接入一个 KV 选择器时，可复用经许可的开发负载。

### 5.3 kernel 自动探索

**分派是研究结果回到引擎的接口。** Lab 分别产出构建工件、资格记录和经明确采用的静态选择表。构建绑定源码、工具链、flags、SM、fatbin 哈希。资格绑定 workload、状态合同、reference、数值门、实测覆盖与效果。选择表只引用已采用、适用域匹配的资格。Rust 在既有 kernel 调用点按设备、格式、形状与 Graph 模式选实现，Graph 建立前冻结选择。对固定 Graph，变体、布局或选表版本改变时先让旧 Graph 完成并重建，避免继续回放旧指针或旧 kernel。eager 路径同样报告实际命中。首次实现可将表编入测试 binary，运行时缺项或撤销均回原参考。相同一套接口可登记正常基准、有意错误的变体以及正确但较慢的变体。[已有 KernelRegistry](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kernels/src/lib.rs#L28) · [现有 split attention 调用点](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kernels/src/inkling.rs#L975)


1. 从 T53 的最新可复现热点选**一个**族。算子定义保存数学 reference、状态副作用、受支持 shape、dtype、布局、累加/舍入、允许误差。工作负载保存真实输入或可验证的重放生成器、分桶频率和耗时占比。prefill MoE 必须保留真实专家 count、并集与 padding；长文 attention 保留行数、绝对位置、三 Q/一 KV 头的映射、sink 与相对位置语义。
2. 同一搜索预算先跑现有最佳实现、少数手工候选及固定顺序的穷举/随机对照。第一版只开放预注册的 tile、分组、stage、行数或一处局部代码改动。Agent 读取失败原因，建议下一个点，不能同时替换量化、工作负载或 verifier。收益不足时停；有清楚机制的修正次数沿用实验室现行上限。
3. 每个候选保留可取回的源码、编译命令、目标 SM89 code object、register/shared/spill 与实际 dispatch 命中。相同 fatbin 中含某符号不能证明请求执行了它。reference 与候选比较所有有效输出/状态、尾块、绕环、拒绝；Graph 回放时复用地址但改变内容并覆盖输出哨兵，捕捉“读到上次结果”的伪速度。禁用开关也要回到基准。
4. 通过便宜 correctness 检查才进入计时。记录微基准的预热、同步、缓存条件和工作区，进入整轮后计入打包/转换、launch、回读和未命中 fallback。候选与冻结基准、上一个赢家分别比较，报告覆盖率、局部效应与请求净收益。算子试验先按既有任务门结案，任务推荐另过 T60。最终产物是“适用形状 + 可关闭的分派项 + 回退 reference + 确认报告”。[Astral 现行方案](Inkling_4090_Final_Research_Plan_20261130.md) · [GN 算子与机器码验证](Inkling_4090_GN_Kernels_Data_Movement_Exploration_Plan_20261128.md) · [CUDA Graph 测量反例的上游报告](https://github.com/flashinfer-ai/flashinfer-bench/issues/414)

**P3 用一个真实热点验收 kbench。** 现有入口用合成输入和 CUDA event 测 MXFP4 的 GEMV/MMA。按 T53 ⑧锁定同一 binary 和模型上实际命中的一个热点，连同关键路径占比、代表形状的频次和可重放输入登记到原 T/K 条目。例如 T53 若选出 NVFP4 MoE，就取真实专家行数、尾块和权重格式，在诊断构建的 kbench 只接这一项。缺少实值或命中证据时先补采。首个成功回执应包含基线、一个受限候选、一个能被独立 reference 检出的错误候选、实际分派和原始结果。[现有 kbench](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/testing/src/kbench.rs#L18) · [T53 选点与验收](inkling-4090-lab-v3.0/docs/07_tasks.md#t53-attribution)

快测报两种时间：预热后的每次设备执行时间，以及从提交一次修改到取得可复算回执的墙钟（分别记编译、装载、运行、校验）。当前构建脚本会依次处理各个 CUDA 源文件。若编译主导周转时间，再按单个编译单元缓存 fatbin，键含传递头文件、nvcc 版本、目标 SM、宏与编译参数，并验证改头文件能使受影响的缓存失效。开发快测与隐藏确认用不同输入，最终用同身份、无 profiler 的真实请求做配对。3–5 秒是待检验的周转目标，设备快测和回执周转均在获准 GPU 窗口量取。[现有构建脚本](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kernels-src/build.rs#L43)

**硬件上限用本机校准。** 在可用窗口对选定热点测同精度读写带宽或代表性 MMA、相同路由分布下有效运算量，结合寄存器、spill、共享内存、launch 间隙定位下一个可改因素。理论峰值只标上限。K18 旧记录在约 128K 的相同全局 attention kernel 上将 GK4 的 530.14 µs 降到 GK8 的 403.50 µs，GK16 又变慢。历史步 3 的转置归约只省整轮 2%–4%，没有合入。这组一胜一负可验报告能否区分 kernel、整轮与当前硬件上的新测量。[原始步 0](inkling-4090-lab-v3.0/tools/k18/results/step0.txt) · [原始步 1](inkling-4090-lab-v3.0/tools/k18/results/step1.txt) · [K18 处置](inkling-4090-lab-v3.0/docs/04_astral_fork.md)

### 5.4 模型、量化、训练与任务验证

模型工件登记 base revision、adapter 与目标张量映射、量化配方/尺度、tokenizer/template、可运行形状、草稿兼容性，分开记磁盘、load/capture 和 steady VRAM。先查能力/装载，再在同后端同量化条件下做 base/候选配对。调整 target 后每一臂内部重验 plain/spec 的采样和回滚，重新量接受谱。小模型训练写种子、数据 split、有效目标 token、更新次数、真实梯度路径、峰值和运行预算。训练与推理产物间需要已验证的导出/重新加载。T52 继续以 LPW00/01/02 和现有配对臂为准。[量化与训练路线](Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md) · [模型评估与任务采用](Inkling_4090_Engine_Optimization_Assessment_20261201.md)

**需要产出新量化模型时，配方应登记整条派生关系。** 输入锁定权重与校准样本，再冻结允许变化的张量组、位宽、scale 与打包工具。先用小矩阵、真实 MoE 专家及每遍 K/V 的敏感性排除劣化大的组合。独立解码器核对打包块和有效值，抽样全词表 KL、教师强制位置和长上下文，再评测真正导出的文件在 Astral 中的驻留、临时反量化、prefill/verify 与任务曲线。保存源模型、训练/校准、量化、转换、加载五个阶段的指纹。一个低位文件若实际被展开成较高精度常驻，报告真实峰值。若缩短推理导致少用 token，单列成功率与提前失败的损失。[模型与 KV 量化实施计划](Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md)

服务级 replay 从相同渲染输入和已录工具响应定位分叉，自主任务则给各臂独立干净环境和等价工具。冻结日期行、明确 temperature/预算、记录实际执行的工具与副作用、捕捉长周期循环和假报完成。隐藏 verifier 在新环境重放最终产物，用正确解、空解和可信错误解先校准。全计划分母 N 保留错误、超时、未启动和缺结果。成功计真实完成时长，失败按预注册时限 D 计损失，另记实际 GPU/墙钟消耗。`F(t)` 和 `L_D` 依原质量合同，不把多次尝试挑最佳当作一次成功率。模型本身质量可用固定 split/模板/commit 的黑盒题，接入仅有生成 API 时选择可计算的任务。[T59/T60 合同](inkling-4090-lab-v3.0/STRATEGY.md) · [Harbor 独立 verifier](https://docs.harborframework.com/tasks/separate-verifier) · [lm-eval 任务配置](https://github.com/EleutherAI/lm-evaluation-harness/blob/main/docs/task_guide.md)

**T59 与任务 harness 的连接点。** 现有 T59 HTTP 脚本可重放预构造的工具响应，T59-B 脚本覆盖预算、文本停止和部分断连行为。接入 T60 时，最低限度的真实路径为 pi 客户端 → Astral SSE → 有初始快照的工具目录 → 封存文件差异与实际工具回执 → 独立 verifier。正常工具调用应有正确落盘，截断或无效调用应无写入，断线要看到对应 GPU 工作结束，空解、错解应被检出。每个 case 保留事件及产物，短请求很快成功只能作为断连恢复的旁证。T62 引用 T59-B 合入证据，T60 引用完整 T59 的通过版，两种依赖分别判定。[T59-A 重放](inkling-4090-lab-v3.0/tools/t59/t59_http.py) · [T59-B 重放](inkling-4090-lab-v3.0/tools/t59/t59b_http.py) · [总验收门](inkling-4090-lab-v3.0/docs/07_tasks.md)

## 6. 单卡调度、恢复和可信裁决

**三个状态分开。** 流程阶段描述“运行到哪里”，attempt 结果描述“这次尝试怎么结束”，Lab 的七个状态描述“整个科学任务是否有结论”。例如 CPU 负控通过但 GPU 未运行，不能让总任务变为 PASS。实验工具可使用下列内部原因，只有任务适配器按原合同写状态建议；台账更新另留依据。

| 事件 | 尝试及后续处理 | 对科学结论的影响 |
|---|---|---|
| 构建失败、能力缺失、进程超时、取消、退出 0 但缺指标、身份不符 | 全部写一条尝试记录，原始退出码与恢复码各存，指标为 null。区分确定错误、瞬时故障、主动中止及预算拒绝。 | 已证实违反合同可判 FAIL。未形成有效观测只报告原因或 BLOCKED，不进性能分母当零时延。任务级全分母仍保留其影响。 |
| 局部提升、区间不足或未命中目标形状 | 记录探索值、底噪和命中率。符合预注册条件才冻结候选进入确认。 | 局部信号不覆盖整机/任务。样本不足记录证据不足，不自动判等价或开无限复测。 |
| 对照有效且用完预算，机制没有足够收益 | 保存已测试域、负控、停止原因与重开条件。 | 按原任务门记 NO_BENEFIT。若缺的是权限、输入或可用窗口则保留 BLOCKED/DEFERRED。 |
| 全部门通过 | 判定器生成带范围的资格记录，可回放，输出代码/模型及回滚路径。 | 达到哪一级只登记哪一级。自动保存候选不授权推送、合并或替换 29 的常驻产物。 |

**单人单卡的预算账。** CLI 写命令共用一把控制机本地文件锁，`status` 只读。锁内从请求与回执汇总已用和未结额度，把即将执行的 attempt ID、冻结的候选和单次上限写入临时文件后以同目录 rename 发布，再交给 29。没有这个持久请求就不能启动。已结算按回执计真实消耗，已派发未确认释放继续占预留；计划内的重试、LLM 调用和失败归回原计划，冻结前可取得的 AI 用量归 intake 一次，派生计划只引用，实际超出上限也照实记。只有涉及 GPU、付费或大工件的配方才加相应预算字段。预算、实际窗口和科学依赖都通过才能上卡。调度读取 §2 所引台账。T59-B 已验证并合入，T53 的基准队列已启动，逐块 prefill 归因与真实热点快测仍待补齐。沿用同一窗口账本，随后为 T52 前置。

29 用 GPU UUID 的共享排他锁覆盖“检查→占用→释放→确认”。工具和人工运行须能共同遵守该锁；无法协调的已有工作视为外部占用。获得锁后再次检查生产状态、驱动指纹、训练与实际空闲显存。实验室现有 `lab_window.sh` 会检查生产 idle、停服并在退出时启动服务，覆盖 1–90 分钟的生产窗口；其显存等待超时后仍能落到 payload，清理还按目录匹配进程。接入无人值守前在**原入口**修正准入失败即停、按本次进程组与 PID 启动身份清理、保留结束原因。现场生产本来 inactive 时走已授权的实验窗口约定，保留原状，不能套用会启动服务的恢复路径。所有权不明时不杀进程。设备锁和调度器是两道不同检查，前者还要防范控制机断线。[窗口源码](inkling-4090-lab-v3.0/tools/lab_window.sh) · [驱动守卫](inkling-4090-lab-v3.0/tools/driver_guard.sh) · [既有窗口约束](inkling-4090-lab-v3.0/AGENTS.md)

**断线后只核对同一 attempt。** 29 用 attempt ID 的唯一目录原子认领请求。已认领的 ID 不重复启动 payload，保留请求哈希、设备、PID/启动身份与进程组。外层执行入口在设备锁内校验工件、确认本次 GPU 工作结束并按约定恢复窗口，写临时回执后以 rename 发布，再放锁。控制机断线时，29 可继续其已获准的运行。再次 `run` 先检查原 ID：无认领可用同 ID 重送；在跑就等待；已完成就取回原回执；已认领但去向未明则保留预留并返回阻塞，直至能确认其结局。同一 ID 的重复回执对同一请求只结算一次。确认中断后保留旧目录，如需再测另开 ID。单人不必维护后台心跳或分布式租约。

**工件与执行权限。** 回执引用本次输入和原始输出的哈希、位置、返回码和资源耗用。取回前控制机崩溃可补收；原件损坏可重新判缺失，不能仅凭哈希晋级。首版自动执行已登记命令、有限参数和已审补丁，独立 verifier 核对样本、状态、实际命中和资源。AI 产出新的 CUDA 代码可以先交为待验候选。以后若要让未审代码也无人值守上卡，再验证构建隔离、隐藏 verifier 与预算不可被候选改写；这属于扩展该执行方式的前置条件。

**统计与采用。** 正式比较前冻结负载分层、主终点、完整性、门槛、样本和停止规则。用 A/A 测底噪，再以交替 A/B 或夹有基准的顺序测定漂移。只留一个赢家接触锁定确认集；看完再改阈值/形状必须开新计划和新确认数据。当前 `paired_stats.py` 只接受单分层完整正值延迟，按 case 配对，少于 30 个独立 case 不给区间，只输出统计量。小规模 T53 的 ≥3 次交替报告原始散布，T37 训练保持其配对种子判据，任务成败另算配对增益/退化和全分母时限损失。算子遵循原 K/T 的局部与净收益门。任务性能采用遵循原提案的成功率差单侧 95% 下界 ≥−2 个百分点、`L_D` 至少改善 10% 且区间支持改善。真实同时涉及显存、时延与成功率时保留各点的权衡；容量解锁与已有负载变快分别报告。[配对统计源码](inkling-4090-lab-v3.0/tools/paired_stats.py) · [任务采用门](Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md)

<a id="prior-art"></a>

## 7. 业界哪些机制值得接入

选型依据是能否减少下一项真实研究的接入成本，以及能否识别一个看起来更快、实际错误的候选。下表中的次数、用时和得分均属于原作者的实验。接到 Astral 的方式是本方案的设计判断。

| 来源与已验证的机制 | 在单卡 Lab 采用什么 | 适用边界 |
|---|---|---|
| **pi-autoresearch 与 Karpathy autoresearch**。pi 把 run 和 log 合成一次工具调用。作者用相同的三文件 Node 任务交错比较 v1.9.0 与 v2.0.0，两版本分别记录 50 和 42 次实验，记录错配 7/50 → 0/42，每次均摊费用 $0.197 → $0.114，平均 14.5 → 9.9 秒。Karpathy 的原型固定训练时长、数据准备与主要可编辑文件。[pi 对照实验](https://davebcn87.github.io/pi-autoresearch/simpler-cheaper-faster-stronger.html) · [pi 固定版本实现](https://github.com/davebcn87/pi-autoresearch/blob/4a82acab036604f48dd7f71eb4f262dca720801d/extensions/pi-autoresearch/index.ts#L2322-L2383) · [Karpathy 源项目](https://github.com/karpathy/autoresearch) | 一次工具调用接收执行请求并负责落账。Agent 掉线后仍能取回失败或成功回执。固定可修改对象与阶段预算。 | 单一历史最好标量会受噪声和约束缺失影响。这里先审有效性、再做配对和留出确认。一次 API 调用也不保证跨文件提交或崩溃恢复，须以 §6 的故障测试验证。 |
| **AutoAssumption** 从已发表方法出发，每次修改一个假设，检查变体与父方法、形式规格及实现的联系。作者的 56 次故意引入错误的评测中，26 次分数持平或更高，原因包括默默保留更多 KV、超出内存预算。[原文附录 I.2](https://arxiv.org/html/2611.14844v1#A9.SS2) | 记录父方法、唯一改变的假设、退回父方法的设置、证明改动生效的反例。由独立程序同时验保留数量、读窗、峰值或等成本条件。第一个实例就是“多跳一个草稿块必须失败”。 | 首版用 CPU 可执行 oracle、变异测试与固定输入。引入证明助手须有值得形式化的精确不变量，并能把证明的定义对应到实际运行的代码。 |
| **AIDE、OpenEvolve** 提供带父子关系的候选搜索，分别体现草拟/修错/改进与多样化、分阶段评估。[AIDE 论文](https://arxiv.org/abs/2502.13138) · [OpenEvolve 源码与 evaluator](https://github.com/algorithmicsuperintelligence/openevolve) | 先实现可重放的线性或小分支搜索，保存父候选、diff、失败原因。同一 runner 允许切换枚举、随机及策略提议，在相同预算下比较。 | 候选数量少时完整枚举就能解释结果。只有复杂形状族和真实负载上存在额外收益才引入种群、多目标搜索或更多 Agent。日志中模型对数字的解释不能替代原始测量。 |
| **PaperBench、MLE-bench** 分别提供基于 20 篇论文的分解评分和基于 75 个真实竞赛的提交/独立评分。[PaperBench](https://openai.com/index/paperbench/) · [MLE-bench 仓库](https://github.com/openai/mle-bench) | 把“作者源码可构建”“本机重现机制”“本机有效”“交付任务更好”设为不同的可判定条目。使用冻结输出格式、外部 verifier、不可见留出集。 | 外部基准的排行榜无法回答特定 GGUF、4090、200K 上下文的收益。能用确定性程序验证的条目直接用程序，主观判断单列依据。 |
| **FlashInfer-Bench、KernelBench、KernelBench-Verified** 将算子定义、输入负载、解法、评测拆开。后者展示计时与正确性验证本身会影响生成 kernel 的排名。[FlashInfer-Bench](https://flashinfer.ai/2025/10/21/flashinfer-bench.html) · [固定版本计时代码](https://github.com/flashinfer-ai/flashinfer-bench/blob/v0.1.2/flashinfer_bench/bench/timing.py) · [KernelBench](https://arxiv.org/abs/2502.10517) · [KernelBench-Verified](https://arxiv.org/abs/2607.16241) | 复用这四类对象。另存 Astral 的逻辑 visit、实际输入、分派和 capture 方式。参考输出、显存、冷/热态与隐藏形状由 runner 控制。 | 冲刷 L2 的 microbench 与 token 间热缓存的服务测量分列。拒绝以错误输入、少算输出、回退到基线或额外显存换来的“快”。 |
| **Ansor、Kernel Tuner、CUTLASS Profiler、KernelEvolve** 分别支持按算子对全图的影响分配搜索预算、受限参数空间及验证、已编译算子族对照，以及硬件相关的反馈搜索。[Ansor](https://www.usenix.org/conference/osdi20/presentation/zheng) · [Kernel Tuner](https://kerneltuner.github.io/kernel_tuner/stable/design.html) · [CUTLASS Profiler](https://docs.nvidia.com/cutlass/latest/media/docs/cpp/profiler.html) · [KernelEvolve](https://arxiv.org/html/2512.23236) | 用 T53 负载和关键路径决定试哪个算子，只为该族产生 SM89 合法配置，缓存编译结果，短测后冻结一个方案。需要扩展维度时再比较有约束的搜索器。 | 作者在其他加速器/形状上的 kernel 优势不直接迁移。每个候选必须展示实际命中、设备端收益、对全轮的净效应和回退资格。 |
| **vLLM、SGLang、FlashInfer、NVIDIA Nsight、AIPerf、Harbor** 分别提供前缀/块身份、radix、attention plan/run、分级归因、客户端测量与隔离任务验证。[vLLM](https://docs.vllm.ai/en/stable/design/prefix_caching/) · [SGLang 论文](https://arxiv.org/abs/2312.07104) · [FlashInfer](https://docs.flashinfer.ai/api/attention.html) · [Nsight Compute](https://docs.nvidia.com/nsight-compute/ProfilingGuide/) · [AIPerf](https://github.com/ai-dynamo/aiperf) · [Harbor](https://docs.harborframework.com/tasks/separate-verifier) | 吸收能与现有代码对接的接口和测量方法。请求有首个可见答案，KV 有提交边界，kernel 有设备计时，任务有工具执行与交付结果，四者由同一 run 关联。 | 需处理 Inkling 的 per-visit 状态、短卷积和两种草稿。根据测量问题选择最薄的适配器，保留未插桩的成对运行。 |

**如何选择自动搜索策略。** 迁移论文方法时先复现父方法和作用范围。离散参数少就穷举有效集合，同时留一份等预算随机/人工排序作对照。已知同一算子族需要优化时允许改 tile、归约等单一因素。需要算法创新时允许改父方法的一个假设，给出能退回父方法的设置与使两者确实不同的输入。只有两项改动各自通过开发集后才追加基准、A、B、A+B 的四臂试验，记录交互与额外资源。上述任何模式共用同一独立 verifier 和总预算。首版优先复用已有 CPU/GPU 入口，安装外部搜索框架按后续实测需求决定。

<a id="worked-example"></a>

## 8. 把新资料送进系统会发生什么

### 8.1 GR8 如何归入已有的 T62

下面两例按同一份拟建接口走读。首次投递使用空分析缓存；为便于复核，此处固定研究时的源码版本。实际投递默认分支时以当次解析的完整 SHA 为准。示例中的 ID 和待建命令不代表已有 CLI 运行记录。

1. **投递与阅读。** 当前 AI 会话调用 `lab-research run https://github.com/kindlingai/gr8 --json`。示例固定到 `8a6c3df7b539910335c14ff77de295faa6b0e39c`，首次返回 `needs_analysis`。AI 沿 #684 找到长 prefill 分块循环和提交函数，提取一个机制：草稿只读有限后缀，满足条件时可以跳过前缀的草稿导入，target forward 和 target KV 提交继续执行。PR 原测、上游代码和本机假设各有独立引用。[GR8 分块条件](https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/runtime/s2/ink2_native.cuh#L509-L546) · [提交实现](https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/runtime/ink2_step.cuh#L1677-L1722) · [上游 PR #684](https://github.com/kindlingai/gr8/pull/684)
2. **交回与匹配。** AI 用 `lab-research run intake-gr8 --analysis gr8-analysis.json --json` 交回机制、基线（逐块导入）、适用范围和上述锚点。计划器按“冷请求 / DFlash2 / 草稿导入”找到 G8-01 → T62，并核对 Astral 自己的有效读窗。换成 #684 的链接时固定 PR 的 base/head/merge，追溯到同一机制后复用 T62；该 PR 里的其他改动各自判断。[GR8 独立计划](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md) · [单卡任务台账](inkling-4090-lab-v3.0/docs/07_tasks.md)

   同版 GR8 同时返回按机制列出的处置。G8-01 复用 T62 CPU 证据，GPU 等草稿导入关键路径门。G8-02 是 DFlash2 临时缓冲容量候选，2,048→512 行的理论差为 132.23 MiB，先给出要装下的具体负载和峰值缺口。G8-04 属于 T57 的 head 时间门，需看整轮 head 占比。G8-05/06、G8-07 和储备项也逐项引用已有处置。CLI 在同一 URL 下保留可执行、暂缓、缺证据各自的理由，并标出未读范围。[GR8 各机制的现行处置](inkling-4090-lab-v3.0/research/20261201/review.md#gr8-kv-disposition)
3. **冻结与执行。** T62 的独立参考按完整导入模拟。现有 `python3 -B tools/t62/oracle.py` 提供基础矩阵、整块负控与压力集的汇总，逐行边界由 `tests/test_t62.py` 调用。下例保留已核对的源码身份和汇总范围。T63 待建配方额外交付逐项结果，才能验证样本完整性。[CPU oracle](inkling-4090-lab-v3.0/tools/t62/oracle.py) · [负控测试](inkling-4090-lab-v3.0/tests/test_t62.py)

```json
{
  "example": true,
  "source_revision": "kindlingai/gr8@8a6c3df7b539910335c14ff77de295faa6b0e39c",
  "task_ref": "T62",
  "recipe": "draft-import-window@1",
  "scope": "DFlash2 reader window after prefill, including incremental calls and reused draft rings",
  "evidence_level": "historical_summary",
  "oracle_git_blob": "11445c3a00708199c9e3696377b85ee7aec71a24",
  "tests_git_blob": "f04bac48d87f5561bca41cce138c005d85c40119",
  "cpu_result": {
    "base_executions": 269, "distinct_base_inputs": 237, "bad": 0,
    "extra_chunk_caught": 6, "extra_chunk_tested": 6,
    "stress": {"cases": 72, "bad": 0, "over_skip_caught": 72, "over_skip_tested": 72},
    "tight_test": {"cases": 9, "one_extra_row_safe": 9, "two_extra_rows_caught": 9},
    "example_shape": {"prompt": 204800, "window": 2048, "block": 8, "chunk": 2048, "draft_capacity": 206848},
    "skippable_draft_import_chunks": 99, "total_draft_import_chunks": 100
  },
  "gpu_minutes_used": 0,
  "gpu_dependencies": ["T59-B merged", "T53 long-prefill draft import critical-path share >= 0.03"],
  "gpu_observations": {"ttft_ms": null, "peak_mib": null, "first_proposal_equal": null},
  "lab_task_status": "NOT_RUN"
}
```

**逐项回执的验收。** T63 在执行前独立冻结用例清单。基础 case ID 取 `(W,B,P,capacity,chunk)`，压力和负控还区分套件、前序脏环或增量分段、实际块序列及干预方式。保留 269 次历史执行与 237 组独立基础输入的对应关系。绑定 oracle、测试及清单版本，逐项存输入、预期和观测，并核对 ID 集合、重复与负控数。复算必须拒绝两种坏回执。一种漏掉 `W=16` 后用另一组 `W=128` 补齐行数，另一种让负控实际执行零次。旧程序在第一种替换下仍能以相同三行汇总退出 0。历史 99/100 只证明该配置的 CPU 读窗。[T63 验收](inkling-4090-lab-v3.0/docs/07_tasks.md#t63-foundation)

对 204,800 输入、2048 行定宽块且中间无 checkpoint 截短的形状，按上游实现推算可跳 98 块；Astral 的本地 CPU oracle 验证了 99 块。两者分别保存边界与负控。科学前提满足后检查冻结的 GPU 额度。已有授权额度时可在原计划派发；若原计划冻结额度为零，取得额度后另开计划版本并引用 CPU 证据。GPU 尝试先用另一长请求留下脏草稿环，再跑目标请求，覆盖绝对位置和 prefill 块减半。候选开关默认关闭，配对比较开关两臂的首轮 proposal/score、T45/T50、无开关时的回归，以及 TTFT 或峰值。若 T53 给出低于门槛的有效占比，按 T62 合同停止。若缺 trace 则保留证据缺口。重复投递或复现同一 CPU 证据不会改变 GPU 资格。T59-B 已合入。当前还缺目标长度桶中草稿导入占比 ≥3% 的 T53 观测，补齐后按预算与可用窗口派发。

<a id="pi-workflow"></a>

### 8.2 pi-autoresearch 如何归入 Lab 的 CPU 验收

**投递。** 当前会话调用 `lab-research run https://github.com/davebcn87/pi-autoresearch --json`。示例固定到 v2.0.0 对应的 `4a82acab036604f48dd7f71eb4f262dca720801d`，得到 §4 的 `intake-pi` 回执。CLI 在材料包中登记工具入口（E1）、指标判定（E2）、追加记录（E3）、结构化返回（E4），供 AI 定向核对。[工具入口 E1](https://github.com/davebcn87/pi-autoresearch/blob/4a82acab036604f48dd7f71eb4f262dca720801d/extensions/pi-autoresearch/index.ts#L1956-L1976) · [判定 E2](https://github.com/davebcn87/pi-autoresearch/blob/4a82acab036604f48dd7f71eb4f262dca720801d/extensions/pi-autoresearch/index.ts#L2322-L2383) · [写盘 E3](https://github.com/davebcn87/pi-autoresearch/blob/4a82acab036604f48dd7f71eb4f262dca720801d/extensions/pi-autoresearch/index.ts#L2510-L2525) · [返回 E4](https://github.com/davebcn87/pi-autoresearch/blob/4a82acab036604f48dd7f71eb4f262dca720801d/extensions/pi-autoresearch/index.ts#L2708-L2733)

**分析与回交。** AI 核对了一个机制及其边界。一次 `run_experiment` 可以运行、检查、尝试记录并返回实验结果。缺主指标可返回 `logged:false`，而追加记录出错时仍可能返回 `logged:true`。因此本地要验证的是命令返回的结果能否从磁盘独立取回。AI 将下面的示例写入 `pi-analysis.json`，用 `lab-research run intake-pi --analysis pi-analysis.json --json` 回交。`packet_id` 从请求原样带回。

```json
{
  "packet_id": "pi-read-1",
  "revision": "4a82acab036604f48dd7f71eb4f262dca720801d",
  "claims": [{
    "claim_id": "run-and-record",
    "changed_assumption": "一次调用运行实验、判定指标并尝试记录结果",
    "comparator": "运行和登记由两个独立调用完成",
    "scope": "研究工具的一次本地尝试",
    "measured_quantity": "同一尝试的执行结果与持久记录能否对应",
    "evidence_kind": "source_code",
    "evidence_refs": ["E1", "E2", "E3", "E4"],
    "unknowns": ["本机写盘失败或调用者断线后能否恢复同一结果"]
  }]
}
```

**匹配与计划。** 按“实验执行器”和“运行与落账”匹配到 [T63](inkling-4090-lab-v3.0/docs/07_tasks.md#t63-foundation)。冻结计划写 `task_ref=T63`，设计阶段为 P1，T62 oracle 提供固定 CPU 负载。独立判据是每个已执行 attempt 都能从原件复算正确处置。此处的 pi-autoresearch 是研究流程工具，真实模型任务另用 pi 客户端。

| 冻结项 | 本地 CPU 计划 |
|---|---|
| 对照和变化项 | 在同一临时目录布局、同一 oracle、同一输入上，分别用“运行后另一步登记”的对照夹具和“一次调用完成运行与登记”的候选入口。仅改变执行与记录的衔接。各臂使用独立目录。 |
| 执行及负控 | 每臂运行 `python3 -B tools/t62/oracle.py`；再分别注入成功退出但缺主指标、回执写入失败、回执已落盘但调用者未收到三种情况。用已登记的 CPU 夹具按同一 attempt ID 恢复，核对实际启动次数、原始输出、回执与离线重判。GPU 预算为零。 |
| 输出与停止 | 报告各臂有效回执数/已执行数、错误成功数、重复启动数与调用次数。缺指标或落盘失败必须可识别，已落盘的响应丢失应可取回且只执行一次。观察到误报成功或重复执行就保留反例并停止晋级。 |

现有 oracle 可直接运行。上述两臂夹具和 Lab 回执入口属于 P1 待实现项。首版若尚未登记这个 CPU 验收配方，CLI 应返回 `waiting / recipe_missing`、所缺夹具和这份计划草案；登记并通过正反例后再冻结执行。换会话重投相同 revision 时复用同一份来源分析，配方已登记就重新匹配。作者文章中的调用成本和用时保留为上游对照，本机开销由这份计划另测。[作者的流程对照](https://davebcn87.github.io/pi-autoresearch/simpler-cheaper-faster-stronger.html)

### 8.3 新论文、项目和模型如何分流

论文也走 §4 的交接。例如投递 `https://arxiv.org/abs/2611.25433v1`，CLI 将版本固定为 v1，AI 从 §2.2–2.4 提取动态预算、冗余打分与稀疏读取，从 §3 核对原模型和实验对照，再用同一 `--analysis` 回交章节锚点。本机的“跨循环遍复用索引”单列为迁移假设。CLI 匹配 T61，把 §4 的离线配方填为全读 reference、相同保留预算和随机负控；缺少同身份的真实张量时返回所缺输入。论文与两个 GitHub 示例至此共用同一个计划入口。[RoCoKV 方法与实验](https://arxiv.org/html/2611.25433v1)

| 新输入与本机基准 | 能自动完成的最小试验 | 进入下一阶段所需的证据 |
|---|---|---|
| 新的 KV 选择论文，可用 RoCoKV 回放这一接入过程。语义匹配到 T61，论文内原机制与本项目额外提出的跨遍索引复用各建一个主张。[RoCoKV](https://arxiv.org/html/2611.25433v1) · [已有讨论与实验设计](Inkling_4090_Engine_Optimization_Assessment_20261201.md) | 冻结每遍读取自己的 K/V、保护区及相同保留预算，离线比较全读、固定、随机和自适应集合。记录 recall、实际保留数、输出误差与扫描成本。如果输入只有 F16，不出具 KV8 结论。 | 先补相同身份的 F16 与真实 FP8 byte/scale 探针，并满足 T61 的整轮乐观收益与留出信号门。候选未见数据才决定是否值得写一个 slot 的 CUDA 变体。 |
| 新 HF 模型或 GGUF。pi-adapted 的官方 merged Q8_0 单权重为 25.91 GiB，可作数值参考和全 GPU 容量拒绝样本。[原模型卡](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted) · [GGUF 卡](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted-GGUF) | 检查来源 revision、adapter、目标张量、tokenizer/template、量化配方、可获取文件及容量。复用 T60 既有同量化基准、CPU 工具夹具、错误交付的 verifier 负控。 | T59 通过、权重完整性/支持性核验且获窗口后，先测 metazero UD-Q4_K_XL ↔ 本机 A1 的 R3 plain。另一独立配对为 metazero NVFP4 ↔ ggml-org NVFP4 base，用于更干净的归因。各臂另验草稿与 effort。原作者 LoRA 的任务分只作来源证据。[候选固定版本](https://huggingface.co/metazero/Inkling-2-Mini-pi-adapted-GGUF/tree/22aa54b05963fa19632c02f0354f2c0dba48cb72) · [NVFP4 基准](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF/tree/0bdc580634ceac4c4d921f452777bf44228de9af) |
| CDB / Loop-SGLang 提出跨深度合批。映射到单请求固定深度与多请求 refill 两项。[CDB](https://arxiv.org/html/2608.09444v2) · [复现代码](https://github.com/kschwethelm/continuous-depth-batching/tree/9b96d920be3539da5cfe21d4b1221d57cfbfd268) | 自动核算所需并发和状态容量，关联请求级深度、T58 及 R4 的状态假设。对 R3→R1→R3 给出缺失深层 KV/conv 的见证输入。 | 现有单会话仍可研究减少计算。跨请求 refill 需要同时间真实 ready rows、容量与适当的状态生命周期，缺任一则登记重开条件。 |
| SpecZip 的新版本，或训练型项目如 PocketRL。[SpecZip](https://arxiv.org/html/2611.35534v1) · [PocketRL](https://arxiv.org/html/2611.37942v1) | 前者识别为训练草稿用的离线 hidden-state 数据，计算磁盘/反复训练是否值得。后者核算可训权重、optimizer、激活和 rollout 共同峰值。26.4B 的全量 BF16 权重本身约 49.2 GiB，已超过本机容量。 | SpecZip 等草稿再训练任务出现。PocketRL 的小模型、新训练拓扑可另建资产和预算，针对当前 26B 全权重训练的否定结论可作为一次完整自动处置。[T52 与原始材料对照](Inkling_4090_Engine_Optimization_Assessment_20261201.md) |
| 首次出现、现有配方不能表达的新算子。以“需要 SM120 专用的 MXFP8 block_scale 路径且没有 SM89 fallback”的项目作为验收输入。[GR8 硬件与变体分析](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md) | 按具体指令登记能力。GR8 的普通 e4m3 MMA 与 MXFP8 block_scale 的架构门不同，不能整族拒掉 FP8。保存源码位置与可用替代。可生成有 reference、坏例、能力声明、预计代价的配方草案。重复提交复用处置。 | 若存在可移植的算法，另提语义相同的 SM89 实现，用固定输入验证后登记配方版本。无法表达或核实主张时向研究者交付精确缺项，保留原始来源。 |

连续批处理和 EXLR8 首次匹配时先返回已有处置及重开条件。前者需要真实同时就绪的请求和算得过来的显存、延迟预算；后者需要具体的容量用途，或 T53 提供可节省专家读取的证据。新 URL 只新增来源，出现满足条件的新证据后才重开原条目。[连续批处理的重开条件](Inkling_4090_Engine_Optimization_Assessment_20261201.md#reopen-batching) · [G8-07 的重开条件](Inkling_4090_Engine_Optimization_Assessment_20261201.md#reopen-exlr8)

12 月 2 日实际收到的九份初稿可作为 T63-B 首次验收输入。清单用原稿哈希关联固定版一手来源、机制、已有任务及离线回执。例如 tqLLM 同时命中 KVX 的前缀复用和 T55 的投机轮长，二者各有对照。HF 的同一来源保留稳定版与开发版的计时差异。按本周首次入库、同一来源同版本去重，三个独立新来源已达到 07 的来源数量条件。共享清单在干净检出中完成复核，T63-B 已重开为 NOT_RUN，自动接入流程待实现。本次用现有 JSON 验证了三个固定来源、一个重复链接及一个未知版本。已知版本返回现有任务和回执，未知版本返回空结果。[共享清单与回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/manifest.json) · [已核对的机制与取舍](Inkling_4090_Source_Research_Supplement_20261201.md#dec02-mechanisms) · [查询回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/source-lookup.json)

遇到此前没有见过、但具有同样语义的新论文，只换来源、父方法和允许变化的参数即可触发已有配方。反之，识别不了时明确输出“哪项新读写语义/哪个 reference 未定义”。用新论文测试框架的价值，就看能否自动分清这两类情况。

<a id="delivery"></a>

## 9. 实施顺序、归属和退出条件

首个正式任务是 [T63](inkling-4090-lab-v3.0/docs/07_tasks.md#t63-foundation)，一个人可以在控制机完成 P0/P1 的最小交付，新增 GPU 预算为零。T59、T60、T53 和 T62 继续各管自己的实验与预算。P2 验收自动占卡，P3 验收框架复用，P4 扩大质量评测并验证状态写入类候选，P5 用未见来源检验扩展成本。

| 阶段 | 工作位置与负责人角色 | 完成时必须演示 | GPU 条件 |
|---|---|---|---|
| **P0　冻结第一批输入** | 冻结 T62 的逐项清单和预期负控。复用 T60 任务族选出 8 题 tiny，其中至少一题包含多轮真实工具调用，锁定 pi 版本、工具、初态、预算和独立 verifier。 | 用 T62、K18、T59 历史工件校准证据等级。在至少一题上验证正确解、空解和可信错解，明确如何关联任务、请求、工具副作用及提交边界。 | CPU，零 GPU 分钟。 |
| **P1　入口、任务基线准备与只读合同** | 用一个 CLI 接 T62 逐项回执和离线重放。T60/KVX-00 同期准备逐轮账本，T59 补协议夹具。先在 CPU 夹具验证 KV/事件字段，再接真实 Session 已有调用点。 | 新会话用 GR8 提交多项主张，重投同版复用分析，缺样本或空负控可检出。pi-autoresearch 复用同一入口。CPU 夹具区分已发送与已消费 token、同图的不同 launch。T63 的退出条件见 07。 | T63 为 CPU。T59 全项通过后，T60 用已获准的独立人工窗口先跑 tiny，记录成功和失败，P1/P2 的建设均不阻塞既有窗口。 |
| **P2　单卡调度和现场校验** | Lab 维护者完善窗口及预算账，29 执行器先以仅观察模式对照人工日程，再用获准的独占短窗口验证锁、进程组、清理和取证。 | 演示控制机断线、worker 超时、迟到回执、已有外部作业、起始 inactive 五种情况。每个 attempt 的执行次数、设备占用、费用和恢复状态一致。生产状态按约定恢复。 | 观察可只读。既有 T53 测量按原队列独立运行。P2 准入后在合适窗口补采同身份的事件与 workload，含可运行时的 DFlash2 长 prefill 子测量。缺 DFlash2 数据时 P3 可用预登记的只读备选，T62 正式门仍等待其数据。 |
| **P3　框架首版与双消费者验收** | 将至少一份真实 pi 逐轮时间账与 T53 同身份、相应桶的分解对照，选择一个有任务时间或容量依据的热点。第一个消费者用 kbench 重放真实命中的算子，第二个用自己的代表性请求独立复算 T62 草稿读窗或预登记的 target-only KV 边界。 | 保存 kernel 的实际分派、reference、候选、坏例、整轮基准与关闭回退。第二个配方复用同版 KV、事件和重放合同。两份工件各自能离线重判。完整负结果也可验收。 | 先引用 T53 ⑧ 和 T60 原有回执。新增采集、候选及无 profiler 配对按原任务实际余量核对，超范围或超余量的部分另登记短窗口与上限，保留缺口，不挤占 T52。T62 的正式 GPU 门单独生效。 |
| **P4　扩大任务与候选验证** | 沿用 T60 tiny 已接通的 pi、HTTP/SSE、verifier 和 KVX-00 账本，按家族进行 30 题 screen，再盲评一个系统或同量化模型候选。KVX-01 在可移除重算已实测后进入写路径。 | 各臂按完整任务分母报告成功、预算内用时、失败及逐轮归因。能定位吞吐变快而任务成功率下降的候选。 | 按 T60 已登记窗口和验收。pi-adapted 另核装载与身份，归因引用同身份 T53，与 T52 分窗。 |
| **P5　研究系统自身的迭代** | 用新的 AI 会话接入第二种未见配方并检索既有结果。有连续发现需求再加入来源订阅。只有已有真实调用者和测量收益的共享代码才迁入稳定接口。 | 抽取未见来源做等 GPU/Agent 预算对照，公布 §10 的覆盖率、成本、人工介入与漏判。能重放旧协议、禁用有缺陷的配方，并用旧稳定选择表恢复。 | 复用正常队列。批量发现只增加候选清单，不自动追加额度。 |

**P3 的关联测试与复用验收。** 先挑一条请求验证 `source_attempt_id/request_id` 能把生产端状态、Graph launch 与事件对齐。跨研究验收共用版本化 KV/事件语义、模型与布局身份、工作负载格式及重放入口。每个消费者选择适合本机制的请求、形状和采集模式，分别记录来源 ID、父工件哈希、实际分派、初态和覆盖区间。算子侧核对实值与 reference，状态侧核对 owner、visit、提交边界与脏环反例。诊断构建或 eager 探针另记身份和模式，设备收益用无重型采集的独立配对确认。采集器因第二个已覆盖机制才需修补时，记录接口缺口与维护工时。

选点时按模型、构建、采样/草稿、上下文和形状核对 T60 与 T53 的覆盖。能关联同一请求时给出实际阶段耗时，只能对上负载桶时作为该桶的参考成本。若主要损失来自协议失败、工具重试或生成质量，先在 T59/T60 处理该问题，kbench 回执单列为算子证据。

**单人开工次序。** 下面三个交付均可独立停下使用；先让一个方法从头跑通，再提取第二个方法确实共用的部分。

1. **先交 T63。** 在 Lab 走通 URL → AI 分析或复用 → 逐机制匹配 → 冻结计划 → T62 逐项回执 → 离线复算。同期交 T60 tiny 清单、至少一个多轮任务的正确解与错解及 KVX-00 账本夹具。新会话能复算并识别漏项即可交付 CPU 版本。
2. **并行取得真实基线。** T59 全项通过后，T60 在独立窗口跑 tiny，用成功或失败的原始账本追到请求和工具。T53 沿原排期测引擎。只为两类真实消费者接需要的布局与事件字段，自动调度要先通过 P2 的单卡准入。
3. **最后验证扩展成本。** 用一个 kernel 候选和独立状态回放做 §9 的 P3 验收。接入第二种研究若要重写调度、计时或评分，就记录具体缺口并修原入口。多机队列、通用插件 SDK、向量检索和常驻仪表盘均等到出现实际使用问题再评估。

T63 可先交付 CPU 能力。P3 需要一条真实任务基线和两个可独立复算的消费者。T59 或真实轨迹尚缺时，CPU 入口与已取得的专项测量分开验收，P3 记录所缺证据。GPU 写策略、量化和正式研究的采用分别按 T60/T61/T62 等原门判断。

**迭代中的兼容与撤销。** 每份计划锁定 schema、配方、oracle 和判定规则版本。旧记录保留原件与适用版本，必要时只读迁移索引；以新规则重评产生新结论并引用旧判定。若 verifier 缺陷造成误判，按版本和输入域反查所有受影响候选、撤销其自动选择资格、保留原始数据、修正后重放。若更换引擎、驱动或模型令资格失效，分派回到原稳定路径。只有明确的采用决策才能更新正常运行所用的配置。[当前引擎与 Lab 的总体方向](Inkling_4090_Final_Research_Plan_20261130.md) · [原底层设计](rtx4090_extreme_inference_architecture_plan.md)

## 10. 如何验收自动化是否真的节省研究时间

平台有两个独立的成绩单。候选成绩单回答“这个改动对 29 上哪些真实任务有效”。平台成绩单回答“给它新的输入，同样预算下是否能更快、更可靠地作出决定”。没有正向候选也能检验后者。

| 验收场景 | 确定性检查与可查原件 |
|---|---|
| 跨研究复用 | 先用一条请求证明事件、状态可关联，再让两个消费者用各自的代表性输入和同版合同完成算子及状态重放。查输入来源、实际分派、参考结果和两份判定，并报告第二个配方实际修改的文件、专属坏例和维护工时。 |
| KV 与观测合同 | 注入同物理层不同 visit、不同请求复用脏环、接受后仍有未消费尾部、重用 Graph 定义的两次 launch、丢一个 trace 事件。验证范围/代次、计数分母和显式关联 ID。缺记录要能阻止相应结论。观测开关不应改变 token、草稿选择或图路径；若诊断模式改变执行则单独标识。 |
| 来源别名、重复提交、新 revision | 同一版本相同问题只入一次队。内容变化后可见前后差异、关联的已失效资格；若仅说明文字变化且执行/评估输入相同，可引用旧观测并解释。固定 URL 无法解析或只有摘要时返回取得的证据与缺项。 |
| AI 交接与增量复用 | 用新会话投递 GR8、pi-autoresearch 和一篇有方法正文的论文。逐项核对来源证据和本地匹配；交回旧包或不存在的锚点须能定位错误，修正前不派发。按 §4 四种情形比较分析用量、匹配结果。P1 验已知例及交接协议，P5 另用未见来源盲验。 |
| 冻结规则、基准和负控 | 正确参考、空输出、少算一行、额外保留 KV、返回了正确结果但未命中待测路径，分别得预期裁决。逐位合同与容差合同各测边界。候选无法修改 validator、基准或计时结果。 |
| 计时与样本独立性 | A/A 噪声、冷/热态、形状桶和机会成本有原始数据。错误配对、少一个 case、隐藏集被用于再调参、GPU 同时有其他作业、服务回退均不得生成正式加速结论。 |
| 预算与中断 | 低于单次上界时不派发。重复提交、断线重连、部分工件、迟到回执、同卡第二作业均保持一次执行/结算语义。中断有失败原因和已耗额度，清理后验证外部进程与初始服务状态。 |
| 工件能否复算 | 在新目录仅用登记的计划、binary/模型、输入、输出和 verifier 重算原判定。篡改或删除一个原件后，系统应定位到对象并撤销资格。重建的新 binary 以新身份归档。 |
| 新机制与新增配方 | 盲验前冻结配方、匹配规则与有限阅读范围。留一份含多种处置的来源、一份同机制未见来源，以及一项有独立 reference 但现有配方无法表达的可行变化。可复用的机制自动执行一项独立检查。对新变化先报告缺少的适配、参考输入和坏例，再由新会话按原预算加一次适配并独立验证。保留不兼容项目的排除反例，记录额外工时、人工修改及漏掉的机制。 |

评估前冻结来源 revision、阅读范围、任务分层、输入身份、GPU 和 Agent 预算、截止时间。独立评审预先列出每个版本在该范围内值得评估的机制，并分别标注可执行、暂缓、可排除或证据不足，连同理由、资源前提与正确任务归属封存。逐项与 AI 回交的主张对照，保留遗漏、误派、无依据新增、重复派发和应等待却上卡的结果。重复 URL 可复用分析，同一研究问题只结算一次执行。样本少时直接公布对照清单。

| 平台指标 | 分母与使用方式 |
|---|---|
| URL 交付与机制评估 | URL 交付率 = 有可查回执的投递数 / 全部投递数。按 `来源版本 × 范围内机制` 另报正确处置数、漏判数、误派数及预标机制总数。可执行机制自动完成率 = 无需为该投递人工改配方且经独立检查得到有效结论的机制数 / 预标为可执行且具备资源的机制数。缺现成配方的可行机制仍计入分母，另列人工适配后的结果与工时。记录额外无依据的主张。混合来源只有部分命中时逐项计分。 |
| 得出可信结论的时间和代价 | 从首次摄取到独立复核的墙钟中位数与尾部，分开列队列等待、运行和人工工时。每个独立确认的候选计 GPU 分钟、失败成本与 Agent 实际用量/费用。零确认时直接报告总支出和零产出。 |
| 有效发现、重复劳动与可信度 | 每单位预算确认的改进与有效负结论分列。记录历史重复实验拦截数、留出复核失败数、错误采用数、工件可重放比例与新配方所需人工时间。明确失败/缺失分母，防止只优化报告数量。 |
| 用户侧收益 | 在冻结的任务族报告成功率、预算内完成曲线、时限损失、实际成本与峰值显存，并关联候选命中的负载份额。可解锁更长上下文的容量成果单列。最终选择要写明具体硬件、模型、任务和条件。 |

**本次设计的核查范围。** Git、现有方案、引擎/工具源码、论文及作者项目与 29 的只读快照用于确定起点。CPU 运行了 T62 oracle 和负控；其复现命令为在 Lab 根目录执行 `python3 -B tools/t62/oracle.py` 和 `python3 -B -m unittest discover -s tests -p test_t62.py`。平台 CLI、端到端自动处置、设备互斥、模型加载、训练、kernel 提速和真实任务收益均属于上述里程碑的待实施、待测项目。T63 验收入口、CPU 合同及真实任务夹具。P3 的交付另含真实 pi 轨迹、两个独立消费者的可复算结论和未知形状回退。
