# Inkling 4090 引擎代码评审与修复方案

2026-12-26 · 单卡 RTX 4090 · [引擎 074ab8a](https://github.com/lkyprogramer/inkling-4090-engine/tree/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014) · [台账 v3.0.519](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/CHANGELOG.md)

## 1. 决策摘要

**[推断] 建议保留当前单卡架构、8 行合批上限、混合精度头与微调草稿。下一批改动先修会话正确性和工具协议，再评估性能。** 当前应优先阻止三种可复现的错误。第一种发生在拷贝同步失败之后，另外两种分别由缓存恢复时空间不足、模型生成的参数不符合 schema 触发。

| 优先级 | 问题和证据 | 建议先做的改动 |
|---|---|---|
| P1 · R01 | 模拟器注入一次检查点同步失败，种子 29 出现两个请求同时持有当前状态，种子 6 出现 2 MiB 模拟主机内存差额 | 先完成可失败的同步，成功后一次交接。失败时显式回收或隔离，禁止继续使用归属不明的状态 |
| P1 · R02 | 同一模拟池剩 16 块，短请求需 9 块。不命中可进入运行集，命中旧长回答的检查点反而报容量不足 | 准入和恢复共用同一容量计算。完整恢复放不下时保留旧副本，允许冷启 |
| P1 · R03 | 本机 Responses 的流式与非流式测试都接受 `strict: true`，缺少必填字段仍返回已完成调用 | 实现完整约束前明确拒绝严格模式，错误精确到工具路径 |
| P2 · R04–R15 | 推理转场、合批公平性、VMM、采样、时限、模型能力、配置与矩阵布局、性能统计、慢读超时 | 分成可独立验证的修复，保持其他模型、数值路径与默认预设稳定 |
| P3 · R16–R19 | 小池上限、就绪判断、错误提交重试、请求日志与运维信号 | 补边界测试，明确可恢复和不可恢复状态 |

**共 19 项，其中 P1 有 3 项、P2 有 12 项、P3 有 4 项。** P1 建议在下一个部署候选前解决，P2 按启用范围安排，P3 是局部边界或运维兼容问题。另列三项性能实验建议与质量取舍，不计入缺陷数。没有证据表明生产上已发生串话、显存错误或任务结果污染。模拟器的字节数和时间模型不能外推成生产事故规模。

**阅读路径**　[版本与现场](#scope) · [架构](#architecture) · [P1](#p1) · [P2](#p2) · [P3](#p3) · [性能与质量](#performance) · [修复顺序](#plan) · [验证与复现](#validation)

<a id="scope"></a>

## 2. 版本、范围与 4090 现场

### 2.1 哪份代码在跑

| 对象 | [事实] 核对结果 | 用途 |
|---|---|---|
| 本地引擎 | `main@074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014`，评审前工作区干净 | 全部源码链接固定在这里。对比[上游基点 `49a0a2b`](https://github.com/lkyprogramer/inkling-4090-engine/compare/49a0a2bee3270ad7518cebe7a059496b250180d1...074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014)，`crates/` 变动 160 个文件，+68,109 / −5,949 行 |
| 运行版本 | `52f00d60cbf94809dc3edf6795528c9b71170357`。从该提交到本地 HEAD 的 `crates/` 无差异 | [上线回执](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_usage_deploy_20261226/README.md)与实机一致。`074ab8a` 更新了文档和配图 |
| 上一版 | `535540a4550d3e91683be1c195aefe964ae66a66` → `52f00d6`，`crates/` 内三个 API 源文件 +48 / −1 行 | [usage 门控](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_usage52_20261225/README.md)的 30/30、Pi 102/102 和 HTTP 14 步已通过。只有 Chat 思考用量统计是本次代码增量，R04 中的 Chat 计数涉及这次增量，其余发现涉及既有路径 |
| 台账 | 本地 `4090-report@733685a2` 截止 v3.0.516，远端核到 `e9b46e4b` 的 v3.0.519 | 补读远端 517–519 的最终面板、归因、任务基线和上线回执。未移动本地分支 |

**[事实] 审阅范围。** 按 `git ls-files crates/` 统计，14 个 crate、116 个 Rust 文件 64,851 行、8 个 `.cu` 和 22 个 `.cuh` 共 17,201 行，均含注释、空行和测试。沿真实入口追踪 Qwen4 的请求、采样、调度、前缀、状态、量化、图执行和统计，交叉检查 Inkling 及 Qwen3.8 的能力边界。对 GPU 驱动封装、模型加载、量化格式、内核与 CI 选取关键路径深读。未逐行形式化证明所有 CUDA 分支，也未评审未合入的实验分支或私有权重内容。

### 2.2 现场快照

**[事实]** 只读核对了服务管理器、进程可执行文件、已安装文件、部署身份、启动参数、显卡和系统内存。只请求健康与就绪探针，未发送生成请求。下表时间均为 UTC。

| 时间 | 观察 | 解释边界 |
|---|---|---|
| 01:00:30 | 服务进程已存在，显存使用 19,154 MiB，ready 连接尚未建立 | [上线记录](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_usage_deploy_20261226/README.md)写明 00:59:49 开始，01:00:40 就绪。第一次采样在启动期 |
| 01:01:08 | 同一进程，自动重启计数 0，health 和 ready 均为 200。RTX 4090，驱动 610.57.04，PCIe Gen3 ×16，总显存 24,564 MiB，使用 22,394 MiB，空闲 1,717 MiB，进程占 22,376 MiB，GPU 利用率 0% | 使用、空闲、进程占用分别取自驱动的不同字段。空闲快照无法代表运行峰值，也不能全部计入可分配 KV |
| 01:01:08 | 系统总内存 65,492,932 KiB，可用 52,436,620 KiB。SwapTotal 1,000,444 KiB，SwapFree 312 KiB | 历史报告中的无 swap 条件已变。仅凭系统交换空间接近用尽，不能认定服务正在换页 |
| 01:04:23 起 | 服务进程 VmSwap 为 0，系统 3 秒内换入、换出和主缺页增量均为 0。显存空闲仍为 1,717 MiB | 只覆盖低负载短窗口 |
| 同一窗口 | 日志文件 61,974,808 字节、权限 0600。仅在 4090 上汇总文件末尾 12 MiB 中属于本次启动的 worker 结束事件，17 条均正常结束，0 条多会话，0 条合批 | 包含可能的部署探测，样本不支持生产分位数、接受率或并发性能结论。没有下载原始日志 |

运行进程、安装文件与部署身份记录三方的二进制 SHA-256 均为 `eca7f6b879f4974ab5bdd0d49b3094cad23887d6e29634693f513d3d4506d79b`。启动脚本与记录一致，摘要以 `ff3eef3a` 开头。进程使用 `qwen4-rtx4090@1`、微调草稿 `d2f2892f`，专家、overlay 和词表路径均有值。未重新散列权重，未对比全部进程环境。历史基准仍按原始二进制和配置引用。

<a id="architecture"></a>

## 3. 架构与代码质量判断

### 3.1 五个需要守住的边界

| 层 | 核心职责与现有设计 | [推断] 最需要守住的约束 |
|---|---|---|
| CLI / 配置 | [入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/cli/src/main.rs#L477-L550)合并参数与预设，[配置表](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/core/src/settings.rs#L374-L495)提供 114 个值，另有 ctx 206,848、tmax 4,096 | 最终生效值决定文件依赖、矩阵格式和可执行的内核。单个变量合法不能推出组合可执行 |
| HTTP / 协议 | [Chat](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L861-L948)、[Responses](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L738-L809)转成同一种 Job，复用队列和 Qwen4 parser | 请求承诺、worker 的结束条件、流式事件和最终 usage 必须一致 |
| 调度 / 驻留 | [队列](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/engine.rs#L284-L315)负责排队，[Turns](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L39-L112)决定谁运行，[residency](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L922-L953)管理设备和主机间移动 | 一个 Session 至多对应一个 Here。每份状态和每块主机内存恰有一个所有者，取消、失败、换出均需闭合 |
| 模型 / 状态 | [StateTxn](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kvcache/src/lib.rs#L130-L195)管理位置，[StateSlot](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/state.rs#L104-L150)承载实际状态，[Lazy](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L379-L490)记录待提交行 | 已接受边界、KV、GDN、PLE 历史、草稿环和待补行要一起切换。仅回拨 KV 长度不足以恢复混合模型 |
| GPU / 内核 | [VMM](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/gpu/src/vmm.rs#L165-L205)将固定地址与物理块分离，[矩阵表示](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/matrix.rs#L85-L111)与[按行分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L30-L47)决定计算路径 | 地址已映射、可读写、已初始化是不同条件。权重编码、分块、行距和缩放因子必须成套匹配 |

**[事实] 值得保留的设计。** 零拷贝会话切换使用 [exchange](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/state.rs#L1248-L1278) 交换状态，配合 [稳定句柄](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/shelf.rs#L1-L55)避免列表压缩后旧下标指向其他对象。GPU legacy stream 的初始化有[显式同步](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/gpu/src/lib.rs#L425-L435)。在 Rust 源中检索字面量 `unsafe {` 只命中 gpu 和 kernels。该统计仅说明边界集中。底层异步拷贝的对象寿命仍要由调用路径共同保证。

**[事实] 治理已经带来可验证的价值。** [治理三期](../../ledger/tools/q4/results/q4_gov3_20261225/README.md)删除 28 个无收益变体、拆分 7 个大文件，核对了 321 个函数的反汇编。[后续回执](../../ledger/tools/q4/results/q4_sec_20261225/README.md)补测了隔离和合批补齐。历史种子覆盖过拷贝失败，这次发现的是另一处同步失败。已解决的旧问题不再计入发现。

**[推断] 下一步按状态所有权和配置消费点拆分。** 仍有 17 个 Rust 文件超过千行。较大的维护成本来自一个行为有多个决定者，例如 parser、worker 和 usage 各自决定何时结束思考，加载器和 launcher 各自推断矩阵布局。优先把这些决定收敛到现有模块内的单一函数或类型。保留 Qwen4 和 Inkling 各自的前向实现，现阶段引入统一模型执行框架会增加热路径分支，也不能消除上述不一致。

### 3.2 单卡容量和模型通用性的真实边界

- **[事实]** 预设将 KV 物理池设为 5,120 MiB，主机停放上限 30,720 MiB，共享前缀上限 12，最多 4 个运行会话、合批不超过 8 行。[pool_need](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/state.rs#L1109-L1127)按检查点、固定状态和各层 K/V 的分块取整计费。单条 206,848 的容量不意味着四条可以同时驻留到这个长度。
- **[事实]** 主机预算有两个时点。[增长](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/hostpark.rs#L257-L269)看 MemFree 能否同时容纳新块和保底，[压力回收](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L601-L630)看 MemAvailable，阈值包含主机表大小，见[初始化](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine.rs#L382-L415)。剩余页缓存、已锁页和待回迁的 extents 会改变可用容量。不能将 30 GiB 当作常驻物理承诺。
- **[事实]** [权重加载](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/weights.rs#L712-L723)限制 GDN 和 QSA 的具体头维、卷积与索引形状。预填快速路径还有 4 路残差、宽度 2,048 等条件。[硬件探测](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/hw/src/lib.rs#L114-L168)与[构建目标](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels-src/build.rs#L42-L85)分别处理设备与镜像。无 nvcc 的主机可成功编译空内核表，不能由此推出 sm_89 或其他架构可用。
- **[推断]** 通用性应该首先体现为每个模型明确列出并验证接受的形状、格式、功能与回退。优先让错误配置在分配大块设备内存前失败，再按确有需求的模型扩展。对其他 GPU 只承诺实际编译、载入、数值和显存验证过的组合。

### 3.3 热路径的设计取舍

**[事实] 一轮解码分两步更新状态。** [Lazy 的约定](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L7-L28)让 verify 先保留本轮的中间结果，提交仅记下应保留的部分，下一轮再补 GDN 与 PLE 的更新。多个请求共享一轮时，[调用方](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L473-L506)先校验，再逐成员计算实际保留量并提交。流式输出的结束位置、被接受的草稿数、已提交的位置和已真正写回的循环状态可能分别处在不同边界。

[推断] 对这条路径最有价值的回归是“中断后接着写”。固定前缀和下一段强制输入，在零接受、全接受、预算截断、停止标记和切换请求后分别继续一轮，与同形状的连续执行对比下一行 logits、已提交位置、PLE 历史和草稿起点。只检查上轮文本相同，会漏掉下一轮才出现的偏移。R01、R04、R18 应共用这组续写样本。

**[事实] 图复用依赖稳定地址和按行状态表。** [合批](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L449-L459)上传行表后，用行数、双缓冲写侧和分段参数选择[已捕获的图](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L509-L539)。内核体或结束捕获失败会将图级别置零，但已经存在的键仍可命中。开始捕获直接失败则走错误返回。

[推断] 不应仅用图开关判定实际执行路径。评估 E1–E3 或改变地址分配时，分别记录首次捕获、已有图重放和直接启动的轮数。若优化会改变捕获时使用的地址或算子序列，应在创建图前固定选择，或在选择变化时使受影响的图失效。先验证相同形状下的输出，再做时间对比。

### 3.4 代码质量上值得做的两处小改动

| [事实] 接口 | [推断] 维护风险与改法 | 验证边界 |
|---|---|---|
| [候选返回类型](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/cands.rs#L33-L84)中，内部数组的外层 None 表示还未完成，行内 None 表示回读全行，空向量表示候选数为零 | 让未完成状态仅在收集阶段存在。对采样方明确区分候选有效、需要整行回读和整行无效。让 R07 的失败处理走同一个出口 | 保留原有固定缓冲和批量读回，对比不同 top_k 下的回退次数与结果 |
| [Inkling 的调用者](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/inkling.rs#L2132-L2142)与 [ctrl_multi](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/inkling.rs#L677-L699)通过六元组传两组矩阵、输入和输出，三对同类型参数均依赖位置 | 在主机端把任务定义为具名借用字段，保持设备端 Ctrl3 布局不变。用方向和角色区分参数，无需引入通用张量框架 | 先测 1–3 路不同值输入的逐路输出，确认未增加分配。此处没有发现现成的错序结果 |

以上两项属于改动相关代码时可顺手降低的维护成本，不单列缺陷。Clippy 指出的枚举体积差异也不直接说明推理变慢。先分清按层常驻的元数据和每轮都会复制、分配的对象，再决定是否增加间接寻址。

<a id="p1"></a>

## 4. P1 · 优先修复的三个问题

### R01　停放失败时，状态所有权已转移一半

**范围**　线上预设可达的异常路径。**证据**　[异步 go_out](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L1391-L1424)、[同步 set_aside](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L1106-L1130)、[chain_of](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/prefix.rs#L275-L280)、[settle](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/prefix.rs#L482-L490)。

[事实] 异步换出时，B 的设备状态仍是 `Leaving(k)`，主机副本由 `park.out` 持有。拷贝完成后代码先取走 `out`，再以 `Here` 替换 B 的状态，然后才调用可能失败的 `pc.chain_of(k.held)?`。该调用会等待共享检查点流，另一会话 A 的 [mark](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/prefix.rs#L439-L456) 也可能留下 pending。同步出错时，B 已被标成 Here，A 并没有退出。`move_along` 只打印错误。[activate](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L1080-L1101) 遇到 Here 就直接成功。同步换出路径也在取走状态后执行可失败的等待。`settle` 用 `mem::take` 先清掉 pending，`chain_of` 在传播错误前已将 marks 的缓冲区放回池。仅把 `Here` 改回原值，仍无法证明流上的数据已经安全可用。

| 临时模拟器实验 | [事实] 原有不变量断言的结果 |
|---|---|
| `World::play(29, 0, 1500)`，仅在 go_out 的 chain_of 实际等流时注入一次错误 | `two requests on the session's state` |
| `World::play(6, 0, 1500)`，改在 set_aside 等流时注入一次 | `host memory held, and taken`，可追踪持有 25,165,824 字节，分配器记账 27,262,976 字节 |

[推断] 后果包括错误激活、错误续写或主机额度逐步丢失。真实驱动错误也可能让后续 GPU 调用直接失败。这里证明了状态机在错误返回后失去一致性，未证明线上已把 A 的内容返回给 B。原 [sim::Stream](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/sim.rs#L47-L59) 的 synchronize 恒返回成功，扩大原测试的种子数量不会覆盖这个失败点。

**修复方案。** 在仍持有原始 place、slot、held 和出站对象时完成检查点同步。将可失败的等待从消费 Held 的函数中分离，确保后续将 Held 转成 Chain 的步骤不会再次等待。仅在准备成功后提交 `Aside/Leaving → Host`。同步失败时禁止把 Here 当作占位值，已确认拷贝完成的副本显式归还。若无法确认流已结束，隔离受影响的状态并停止复用，直到安全回收。同步和异步两条路径共用同一交接规则。

**验收。** 固定上面两个种子，再覆盖 A 已取消、B 已取消、出站拷贝完成与 mark 同步失败交叉的情况。每轮检查 Here 数量 ≤ 1、已复用前缀归属、每个请求恰有一次终态、主机已分配量与全部持有者相等。正常路径不得多一次无条件设备同步。

### R02　短分支请求命中长历史时，准入与回迁使用了两套容量

**范围**　多会话、主机停放、旧 prompt 后长回答、从旧 prompt 分叉。**证据**　[命中判定](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/prefix.rs#L102-L109)、[准入与挑选](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L1255-L1316)、[回迁](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L1323-L1368)、[可腾挪对象](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L1152-L1175)。

[事实] 准入使用 `pool_need(new_prompt + 4096)`。命中 prompt-end checkpoint 后，回迁需要先映射 `max(old_pos, new_prompt) + 4096`，之后才可以回退旧回答。后台请求不能驱逐正在跑的交互会话。成功分配 slot 后若拷贝规划失败，有冷启动分支。分配 slot 本身就失败时会释放取出的副本并返回错误。

**[事实] 在引擎自带驻留模拟器做了配对实验。** 模拟池 38 块，固定状态 2 块、检查点 1 块、每块 1,024 行，容量 24,576。正在运行的交互提示长 16,384。旧主机会话含 1,024 个提示和 17,408 个回答位置，保留提示末检查点。新后台请求在旧提示后追加一个不同的符号。两个实验仅切换新请求的缓存域。

| 缓存条件 | 空闲块 | 准入估算 | 调用 admit 后的结果 |
|---|---:|---:|---|
| 不命中 | 16 | 9，允许 | 运行数从 1 到 2，无错误 |
| 命中旧提示 | 16 | 9，允许 | 仍为 1，新增请求以 `the KV pool has no room for the request` 结束 |

命中时单算设备固定状态与完整回迁行就需 2 + 22 = 24 块，超过 16 块。这里验证的是**有无进入运行集**，没有模拟生成后的完整回答。模拟器的块大小与 4090 不同，不能套用同一块数预测实机并发。

**修复方案。** 在取走 lane 前算出同一份命中计划，含可复用边界、完整恢复长度、是否需要检查点和峰值块数。完整恢复放不下且冷启放得下时，保留旧 lane 并冷启。两者都放不下则继续排队。只在确认为容量不足时降级，设备故障继续按故障处理。后续若需提速，再验证只传到恢复点所需的行和对应的循环状态。

**验收。** 同一输入命中和未命中必须都能完成或按同一资源规则等待。测试可用量刚低于、等于和高于恢复阈值，校验原 lane 仍能续写、无主机泄漏、交互会话不被后台抢占。记录降级次数和额外预填耗时。

### R03　Responses 接受严格工具声明，却交付缺少必填字段的调用

**范围**　`/v1/responses` 普通函数和命名空间函数。**证据**　[转换与回显](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L295-L389)、[参数解析](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4chat.rs#L1596-L1648)、[最终发送](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L950-L974)。

[事实] `echo_tools` 保留 `strict`，`chat_function` 仅转发名称、说明和 parameters。解析器检查出现过的键，空参数体仍可得到空对象，没有验证缺失的 required 字段。工具名和并行数量通过后，响应可报告完成。

**本机复现。** 使用仓库的 `toy()`、`app(None)` 和 `exchange`，在模拟 worker 中直接从思考发出空参数的 `f` 调用。工具要求对象必须包含字符串字段 `x`，同时设 `additionalProperties=false` 和 `strict=true`。

| [事实] 模式 | HTTP | 回显 strict | 最终状态 | 函数 arguments | reasoning_tokens |
|---|---|---|---|---|---:|
| 非流式 | 200 | true | completed | `{}` | 1 |
| 流式最后事件 | 200 | true | completed | `{}` | 1 |

[推断] 依赖这个约束的调用方可能启动参数不全的任务，或在工具端失败后重试。该结果证明了服务端转换行为，无法估算模型实际生成无效参数的频率。

**修复方案。** 短期在普通函数和命名空间成员入口明确拒绝暂不支持的 `strict: true`，返回 400 并标明具体字段。先对现有客户端做回放，评估从接受变为拒绝的影响。若必须支持严格模式，保留原始 schema，限定支持的关键字，在任何可执行调用发出前验证整个批次。校验失败不能发送已完成的函数项。仅补一个 `required` 判断不足以宣称完整支持。

**验收。** 缺必填、错类型、多余字段、嵌套对象、同批一好一坏、普通函数与命名空间，交叉验证流式和非流式。`strict:false` 或未传时保留已有合法工具行为。上线前用真实客户端协议门检查兼容性。

<a id="p2"></a>

## 5. P2 · 默认路径、可选功能与模型适配

### R04　直接进入工具时，思考计数与预算没有一起停止

[事实] [Qwen4 parser](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4chat.rs#L1475-L1496)遇 `tool_open` 会离开 Reasoning，而[关闭标记](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4chat.rs#L1519-L1527)、[Chat 计数](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L121-L126)、[Responses 计数](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L874-L899)和 [worker 预算](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine.rs#L737-L779)只把 `think_close` 当作终点。Chat 的新增统计来自 `52f00d6`，预算与 Responses 路径在此前已存在。

[事实] R03 的模拟调用在第一个 token 就进入工具，实际推理文本为空，两种 Responses 都报 1。直接调用 Chat 的计数谓词，`tool_open=true`、`think_close=false`。给 worker 预算 1，首个符号为工具开始标记，`emit_round` 得到 `finish=budget` 和 `think_tokens=1`。

[推断] 如果模型跳过显式思考闭合，后续工具参数可能继续消耗预算，触发 `force_close` 向工具段插入收尾文本。尚未在真实模型上复现插入后的输出。

**修复与验证。** 使 parser、usage 和 worker 共用同一转场判定，由 Qwen4 构造预算时带入所有终止标记。覆盖直接进工具、正常闭合后进工具、预算刚好耗尽、合批已接受草稿中出现标记和普通无工具回答。要求控制标记不计为推理，不强制截断工具，Chat 与 Responses 的两种传输结果一致。

### R05　跨类合批累积的虚拟时差会在拆批后集中兑现

[事实] [选班和计费](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L39-L70)按默认 65% / 35% 份额推进虚拟时钟。[同伴选择](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L212-L237)在没有 prefill 等待时允许跨类一起执行，出现 prefill 后收回到同类。[计费](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L315-L333)仍按各自占用行数分摊。两类长期一起跑时，下一轮选中的类别可能完全不改变实际组成。

[事实] 直接使用 `Turns::next/charge`，模拟 1,000 轮，每轮 8 ms，各 4 行。两个虚拟时钟为 6,153.85 和 11,428.57 ms。再加一个后台预填，假设交互 decode 持续可运行、每轮仍为 8 ms，连续 429 轮、3,432 ms 后才第一次选中后台。计算式为 `(4000/0.35 − 4000/0.65) × 0.65`，再向上取整到整轮。

**限制。** 这里人为固定了 4∶4 的行分布。两个请求初始接受率估计都为 0.75 时，实测 `block_rows(6, …)` 分配额外行 [4, 2]，加锚点得到 5∶3。3,432 ms 是调度函数的条件反例，不能当作线上 P95。行数偏差反向时，受影响的也可能是交互类。现有[份额测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/tests.rs#L44-L75)未模拟合批转拆批。

**修复与验证。** 在两类都被同一批服务、选班无法改变分配时限制类间累计欠账，保留同类请求的时间记账。先在 CPU 重放 4∶4、5∶3、7∶1、类暂时为空和新增长 prefill，比较连续未获执行的最长时间及长期份额。随后在卡上测主会话 P95、后台最长停顿与合计完成时间，防止改善一侧却让另一侧饥饿。

### R06　VMM 在完成访问授权和清零前就把块登记为已映射

[事实] [PagedRange::map](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/gpu/src/vmm.rs#L262-L297)逐块映射后立刻写入 `blocks[i]=Some(h)`，循环结束再做访问设置、清零和 legacy stream 同步。若中途某次映射失败，先前成功的块没有走完初始化。若后续步骤失败，已登记的块也没有撤销。对相同范围重试，`missing` 会排除它们，全部登记时可直接返回成功。[map_rows](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/state.rs#L153-L170)则只在所有区域完成后更新行数。

[推断] 如果失败后仍复用同一个地址范围，块表与可用行状态可能不一致。某些上层会销毁状态，驱动也可能已经不可继续。**未通过 CUDA 错误注入确认生产恢复路径。** 现有“空闲块不足则返回 false”预检本身成立，问题集中在驱动报错后的 Err 路径。

**修复与验证。** 记录本次新增块并区分“占有”和“可用”。访问、清零、同步都成功后才允许消费者使用。失败时仅撤回本次新块，不能证明回收安全时将范围标为不可用，禁止重试命中快速成功路径。在驱动替身注入第 N 次 Map、SetAccess、Memset、Sync 错误，核对旧映射、空闲计数和二次调用结果。上卡验证无故障路径的映射耗时和固定地址图复用。

### R07　目标行全非有限时仍返回普通 token

[事实] [候选筛选](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/sampling.rs#L239-L266)过滤非有限值后可为空，[首行和投机判定](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/sampling.rs#L50-L91)继续使用零概率总量。[judge 与 judge_drawn](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/sampling.rs#L269-L311)的回退结果也不同。CPU 探针输入全非有限行后，候选数 0、总质量 0，普通路径返回 0，单点提议返回传入的草稿值，抽样提议返回 0。已有[非有限测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/tests.rs#L354-L369)只断言空候选和单个有效值。

**修复与验证。** 在所有分布构建出口统一拒绝空集、非有限或非正总质量，走现有请求失败和状态作废路径。全无效时不得发送普通结果，也不得将该步写入可续写历史。补 CPU、GPU 候选命中与整行回读、lookup、抽样草稿、首行及中间行用例。仅一个有限值时仍应确定性返回该值。[待验证] 没有发现线上曾出现该类行的证据。

### R08　同秒并发请求可能取得相同的默认随机种子

[事实] [Chat](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L861-L920)与 [Responses](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L738-L787)先读取 `next_id` 计算默认种子，分词后才 `fetch_add`。使用的 [now](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L394-L396) 精确到秒。两个并行请求在任一方递增之前读到相同编号和秒值，就会获得相同种子。[抽样](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/sampling.rs#L63-L70)再按种子和位置确定随机数。

[推断] 同提示、同参数、同执行路径的重复采样可能高度相关，降低多候选或重复评测的有效差异。带显式 seed 的固定回放不受这个分配问题影响。

**修复与验证。** 通过一次原子递增预留编号，同时供默认种子和响应 ID 使用，允许校验失败留下编号空洞。或使用单独的请求种子计数器。冻结时钟，在分词前设置测试屏障，检查多个 Job 的缺省种子不同，用户显式相同 seed 时仍相同。

### R09　请求时限只在又收到 token 时检查

[事实] [服务配置](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/docs/configuration/environment_variables.md#L45)定义从首 token 到结束的最长时间，默认未设。[Chat/Completions](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L1015-L1095)和 [Responses](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L862-L922)在接收超时时直接继续，遇 Done 先退出。[halted](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L796-L810)等 worker 收尾也没有截止点。

[事实] 在隔离副本使用 `/v1/completions` 和模拟 worker，配置 1 s，发出首 token 后静默 1.4 s，`halt=false`，再发 `Done(stop)`，响应仍为 `stop`。现有[零时限测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L1842-L1857)在首个事件就命中，覆盖不到这条路径。

**修复与验证。** 首个 token 建立单调时钟截止点，接收超时取剩余时间与原轮询周期的较小值。处理任何新事件前判断到期，触发 halt 并为确认收尾设置有限等待。明确客户端超时与 GPU 仍在执行的区别。补静默、迟到 Done、客户端半关闭、恰好达限、未开启限制的双协议测试。

### R10　Inkling 接受 top_k 但没有传入采样器

[事实] [接口说明](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/docs/serving/openai_compatible_server.md#L49)给出先 top_k 后 top_p 的约定。[请求构建](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/lib.rs#L875-L949)将 top_k 放入 Job，[Qwen4](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/rounds.rs#L127-L133)读取它。[Inkling worker](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/engine.rs#L560-L571)只传递 temperature、top_p、seed，[模型入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/inkling.rs#L891-L905)也没有 top_k。该差异影响 Inkling，当前 Qwen4 服务不受影响。

**修复与验证。** 短期按模型能力在请求入口对有效的正 top_k 明确报不支持，并修订文档。若要实现，使用相同的截断顺序和并列值规则，覆盖普通解码与投机解码。用两个有限候选、温度 1 和 top_k=1 验证必取最大项，另测 0、−1、null 和未传。

### R11　预设值已冻结，依赖检查和启动示例仍有两条断链

[事实] [设置表](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/core/src/settings.rs#L39-L54)含 277 个变量，测试覆盖变量名与版本指纹。[组合检查](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/core/src/settings.rs#L584-L609)使用声明的 NEEDS 和 given。以下两条路径在进入模型前均能通过当前配置检查。

| 条件 | 到达的代码与后果 | 最小修复和验证 |
|---|---|---|
| 执行 [README 示例](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/README.md#L112-L116)，仅传 MODELS | [脚本](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/examples/qwen4_rtx4090_serve.sh#L13-L33)先清空 `ASTRAL_*`，将 DRAFT_VOCAB 视为可选。预设指定 `HEAD=hybrid`，启动依赖检查仅强制 GGUF 和 overlay。[加载器](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/weights.rs#L905-L927)在各层读完后才检查并拒绝缺词表 | 在最终 HEAD 为 hybrid 时要求词表，脚本同步给出必要参数与可复现的生成方式。测试缺失、不可读、越界、与分块头不一致和显式 dense/nvfp4 覆盖。现场已有词表 |
| 在预设上只开启 `ASTRAL_Q4_HC_Q8=1`，保持 `PF_F16S=1` | [HC 投影](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/weights.rs#L789-L809)改为 Q8。[流选择](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L950-L971)在满足其他条件且 T>16 时启用半精度流，但 [lazy_ok](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L142-L186)要求下一投影为 BF16。进入该路径后会报 `16-bit streams … off the lazy inject` | 启动时拒绝不兼容组合，或让流选择和 lazy 路径使用相同的资格判断并显式回退。测试 T=16/17/4096 和 dump、trace 等例外路径 |

[事实] 临时探针向 `settings::problems` 提供两个存在的路径作为占位，不提供词表，分别令 HC_Q8 为 0 和 1，两次均返回空问题列表。这里只验证配置层，未实际加载模型。[历史 HC_Q8 实验](../../ledger/tools/q4/results/q4_a0_20261218/README.md)同时关过 PF_F16S，不支持单独打开 HC_Q8 的结论。

**架构建议。** 先解析预设和覆盖，再结合轻量模型头确定依赖，输出一份最终配置交给已有加载器。把 R11 的两个规则和 R12 的物理布局要求放在实际消费者旁定义并由启动路径调用。不要修改已发布的 `@1` 数值来隐藏组合错误。

### R12　自定义六位 LM head 走了普通 Q8 取行路径

**范围**　切换 `HEAD=dense`、`DENSE=q8`、`DENSE_LOW` 包含 `lm_head`、`DENSE_Q6=1`，并给草稿设置词表。生产 hybrid 走分块头分支，未触发这里的普通取行。

[事实] [低位组加载](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/weights.rs#L187-L217)调用 [upload_q6](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/matrix.rs#L162-L182)，用 Q8_0 类型加 `q6=true` 表示打包格式，每行值区 `3K/4` 字节。[草稿取行](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/draft.rs#L811-L857)在非 split 头上使用 [ty.row_bytes](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/matrix.rs#L32-L41) 的 K 字节步长，随后按普通类型重传。

[推断] K=2,048 时正确行距为 1,536 字节。若 N=248,320，值区大小只够错误步长的 186,240 行。低位索引也会取错值，满足词表上界但从 186,240 起的 ID 会让切片超出实际值区。未在真卡用该配置加载。

**修复与验证。** 短期明确拒绝这组不支持的配置。支持时使矩阵提供按**物理布局**取行的接口，Q6 用 3K/4 值区和 K/16 缩放字节，并继续以 Q6 上传。至少取合法词表所需的最少行数，含首行、中间行和末行，对照原矩阵各行 GEMV。保持 hybrid、TC head 与普通 Q8 的独立测试。

### R13　Qwen3.8 的权重表示与实际可选计算路径不完全匹配

[事实] [MXFP4 转换](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/quant/src/lib.rs#L728-L773)会对超出 NVFP4 标度窗口的块重编码。发生重编码时，[加载器](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen35.rs#L174-L186)把原 MX 重排值和转换后 NV 标度放入同一普通矩阵，另存原始 MX 标度，只有 frag 使用转换后的值。[解码分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/items.rs#L920-L945)在 `ASTRAL_MX_VIA_NVFP4` 存在时改用 NV 标度，[预填分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen35.rs#L398-L412)关闭 frag 或选择其他实现时也需核对值区。

**[事实] CPU 数值反例。** 对 1×64 合成矩阵，32 个打包字节均为 `0x77`，两个块标度码为 127 和 109。引擎转换函数重编码 1 个块。低尺度块在原始重排值中是 6，转换后应为 3。给两者配同一新标度，该元素贡献相差两倍。**[待验证]** 未取得真实模型的重编码块数或这些分支的 GPU 输出，不能声称常用的原生 MX 解码有同等误差。

另一个同类边界是 [BF16 主投影](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen35.rs#L189-L207)可被加载器接受，但单行 [launch_q](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/items.rs#L919-L928) 和多行 [launch_mma](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/items.rs#L342-L356) 都没有对应类型。[支持表](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/docs/models/supported_models.md#L7-L10)只标注 safetensors，无法区分容器与实际支持的编码。

**修复与验证。** 让每条执行路径只能选到配套的值与标度。资源紧张时可在含重编码块时禁用缺少匹配表示的回退，避免常驻两份完整矩阵。对主投影和辅助层分开做能力检查，未实现的 BF16 主投影在加载前明确拒绝。用上述矩阵验证转换，再对齐真实形状的单步、普通预填与 frag 预填，记录逻辑值和 GPU 输出误差。

### R14　并发时主机读表、磁盘读取和合批时间不能直接按请求归因

[事实] [HOST_ROWS](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session.rs#L665-L673)是进程级计数器，[取行](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L785-L805)累加调用次数、总耗时和最大值。[Active::new](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine.rs#L538-L550)清零，[finish](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine.rs#L629-L642)再次取走并清零。A 先读表，B 加入，A 再读，B 先结束，A 最后结束。A 的前段被丢弃，B 拿到两者中段，A 最终可能报告零。`/proc/self/io` 的时间窗也包含重叠请求。

[事实] [合批统计](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L315-L333)给每个成员的 `own_ms.1` 都加完整轮时，调度使用的却是按行分摊的 `part`。四个成员共同等待 8 ms，按请求求和会得到 32 ms，不能将其解释为设备实际忙了 32 ms。[first_ms](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine.rs#L735-L743)从 worker 接到任务计至首次发送，不含入队前处理、排队及客户端网络。

**修复与验证。** 按请求在 prepare 或取行阶段累计调用、总时长与最大值。无法准确拆分的进程 IO 只保留窗口语义。分别记录合批耗时、各成员经历的时间和调度分摊时间，旧字段先标注口径。用 A1→B1→A2→结束 B→结束 A 验证归属。每轮各成员分摊之和应等于轮时。该问题不推翻独立墙钟、客户端 TTFT 或固定回放对照。

### R15　慢读连接的总写入时限在 macOS 上可失效

[事实] [send](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/http.rs#L200-L229)先做阻塞 `write(rest)`，仅在出现部分写后读取原超时并缩短剩余预算。首次调用若长时间持续前进且最终写完，代码会直接返回成功。[既有慢读测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/http.rs#L612-L632)设置 300 ms 超时，客户端每 50 ms 读取最多 256 KiB，服务端发送 256 MiB。本机并行和单独串行两次均在第 626 行拿到 `Ok(())`，测试预期超时。

[事实] 同文件的[半关闭探针测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/http.rs#L634-L680)也连续两次在第 668 行读取探针时遇到 `WouldBlock`。实现要观察到 FIN 才写探针，测试在客户端半关闭后只立即检查一次。其余两个 HTTP 半关闭集成测试通过。**[待验证]** 尚未分离内核调度时序和实现因素，不能把第二个失败直接定性为 Linux 断连故障。

**修复与验证。** 总时限需覆盖一次大写，可使用非阻塞写与按剩余时间等待可写的循环，或先验证有界分块方案能否满足误差要求。所有退出路径恢复原套接字设置。探针用有界等待观察 FIN，仍需断言字节内容、阻塞模式恢复和完整断开。先在 Linux 与 macOS 分别重跑原用例，再对比小型 SSE 事件吞吐，不能只放宽超时。

<a id="p3"></a>

## 6. P3 · 小范围但有明确影响的边界

| 编号 | [事实] 触发与结果 | 修复与验收 |
|---|---|---|
| R16　共享前缀上限 | [store](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/residency.rs#L539-L567)满池逐出失败后仍能插入。模拟器种子 5 增加 `len ≤ pool_max` 断言，得到 2 > 1。所有条目都被回迁固定时可达。线上预设 12 大于并发 4 | 满且无可逐出项时返回 `Ok(false)`，保留本次分段预填，跳过缓存。测试 pin→store→unpin→store，核对数量和主机额度 |
| R17　ready 假满 | [ready](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/engine.rs#L469-L479)看原始长度，[submit](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/engine.rs#L298-L313)先清理取消项。容量 1，提交后取消，尚无新出队时本机得到 `ready=false` 且后续提交成功 | 两处共用“有效等待数”判断，探针不触发日志或批量回收。用同一队列验证活跃满、取消后、引擎停止三态 |
| R18　错误提交无法安全重试 | [commit_share](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L464-L486)在核对长度、accepted 和事务提交前就通过 `mem::take` 取走 PLE 历史。传错参数返回 Err 后再用正确参数提交，原历史已丢。服务正常调用方会限制 accepted | 先借用校验元数据和提交条件，成功后再消费历史。若失败后禁止重试，应显式作废该步。测试错误后重试与一次正确提交的状态一致，另测重复提交 |
| R19　日志停写后文件时间不能证明空闲 | [日志实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/request_log.rs#L25-L40)按剩余容量计费，[写满或写失败](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/request_log.rs#L55-L80)即停止记录。历史[部署脚本](../../ledger/tools/q4/results/q4_sec_deploy_20261225/sec_deploy.sh)曾以日志修改时间作为停机前的空闲条件。当前文件约 59 MiB，未到默认 1,024 MiB。v3.0.519 启动前服务已停 | 未来热切换若继续沿用该判断，先区分“无请求”和“无记录”。以受控排空后的运行数、排队数确认空闲。日志不可用时禁止仅凭文件时间判定。模拟写满和长请求静默，不能据此授权停机 |

**[推断]** R19 属于引擎和旧运维流程之间的兼容问题。现有日志上限应保留。若后续处理记录性能，先计量同步 JSON 序列化、互斥等待和每次 flush 对 worker 的影响，不能为了微小收益丢失既有任务回放所需信息。

<a id="performance"></a>

## 7. 推理性能、质量与底层优化

### 7.1 用同一面板看清优化空间

[事实] 下表取自 [v3.0.517 最终面板](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_final_20261225/README.md)。F 为 `535540a` 加预设与微调草稿，每格两次平均、单会话、生成 512。NInfer 使用 12 月 18 日测过的同一构建，未开投机。F 为 CLI，NInfer 经 HTTP 且多 31–82 个提示 token，计时边界不同。

| 提示长度 | F 冷预填 ms | NInfer 冷预填 ms | F 普通 ms/token | NInfer 普通 ms/token | F 投机 ms/token |
|---:|---:|---:|---:|---:|---:|
| 8,192 | 641 | 739 | 4.32 | 3.79 | 2.31 |
| 32,768 | 2,470 | 2,879 | 4.36 | 3.88 | 2.26 |
| 131,072 | 10,098 | 12,010 | 4.66 | 4.11 | 2.43 |
| 204,800 | 16,106 | 19,413 | 4.87 | 4.30 | 2.42 |

- **[事实]** 与 12 月 13 日 `805bf50` 加公开草稿的组合相比，F 的四档冷预填耗时降低 7.5%–11.5%，投机解码每 token 用时降低 27.4%–52.9%，其中包含更换草稿的贡献。与表中 NInfer 相比，F 冷预填耗时较低，普通解码每 token 多用 12.4%–14.0%。两边没有在这次面板上同时开启投机。204,800 行的 2.42 ms/token 只适用于该文档和生成条件，不可以直接写成真实代理吞吐。
- **[事实]** [KV-3 历史回执](../../ledger/tools/q4/results/q4_kv3_20261222/README.md)里，合批后主会话在 1/2/3 个后台旁为独跑的 0.91/0.81/0.82 倍。真实轮次重放的 4 路合计 decode 为 1.305 倍，低于原定 1.4 倍。最终面板同一批 30 个请求在 1/2/3/4 个客户端分别用 34.8/33.9/33.6/33.7 s。一个衡量重叠解码，另一个衡量整批请求，不能互相替代。
- **[事实]** [v3.0.507 组合候选](../../ledger/tools/q4/results/q4_next24_20261224/README.md)在 102 个 Pi 请求上的每 token 耗时比为 0.904，每轮耗时比为 0.970，每轮留下的草稿 token 数 2.230 → 2.466。平均轮时与有效产出都改变，不能把全部收益归给一个融合核。
- **[事实]** [任务级基线](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_taskbench_20261225/README.md)为 high 档 55 题 × 5 遍，249/275 通过，每解决一题墙钟 86.7 s、模型 28.7 s。切回公开草稿，固定轨迹模型时间增加 5.7%，加回录制的工具时间后每题增加 2.1%。`52f00d6/535540a` 的模型时间比为 1.0011，自比 0.998。回放涵盖 54 题、776 个请求，缺 1 道 Java 题。原基线经历过看失败记录后的修题与剔题，不能把该比值解释为所有生产请求的性能变化。
- **[推断]** 在任务数、成功率、其他开销都不变时，模型耗时缩短 5%，任务墙钟最多按该构成下降约 `0.05 × 28.7 / 86.7 = 1.66%`。长任务仅 19/30 通过，轻任务已达 119/120。对于编码代理，减少一次错误工具调用或一次长上下文冷重算很可能更值得做，具体收益仍需真实任务验证。

**建议的计时口径。** 分别保留端到端首字、排队、恢复、实际新增预填、首 token 后解码、每轮时间、每轮有效输出和每解决一题墙钟。投机比较使用 `总 decode 时间 / 首 token 后实际交付数`，另外记录 accepted、因 stop/预算未保留的草稿和 lookup 占比。不要把 `accepted + 1` 在所有末轮都视为已交付数。合批按批次记录设备时间，按成员记录等待和输出。

### 7.2 质量代价与数值合同

[事实] 质量对照 R0 使用同一引擎二进制、NVFP4 专家、原始注意力、FP8 KV，不带草稿。它与速度对照中的 12 月 13 日版本不同。

| 对照 | [事实] 结果 | 建议 |
|---|---|---|
| [最终配置对 R0](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_final_20261225/README.md) | 无思考 346/416 对 365/416，差 −4.57 个百分点，95% 区间 [−8.65, −0.72]。F2 近似名多跳查表 79/96 对 94/96，占净差 19 中的 15。带思考 225/240 对 222/240，未触发告警 | 将近似标识符、相邻配置名、相似 API 名纳入独立保留集。先分开统计思考开关，不能把合成题比例直接映射为编码任务损失 |
| [新 192 题逐项归因](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/results/q4_qattr_20261225/README.md) | R0 178，只换 IQ3_S 专家 164，单侧 p=0.0047。只加 overlay 180。完整配置 165，p=0.012，未过预设的 0.01。完整配置移除 overlay 为 163。开思考完整配置 183 对 R0 186 | 保留 overlay。专家量化有明确的单因素代价，完整生产臂的证据需按原门槛解释。恢复 NVFP4 约多占 4.7 GiB，远超现场空闲预算 |
| 同一归因中的交互效应 | 仅 IQ3_S 加 overlay 的 EO 为 141，完整配置为 165。去草稿臂未完成。模型行为随其余开关变化 | [待验证] 先构造能关闭依赖项的无草稿对照，再测试高敏感层保留精度。固定内存和上下文上限，不直接全量换回专家 |

**[事实] 文档中的一致性保证过宽。** [投机解码说明](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/docs/features/speculative_decoding.md#L3-L18)对贪心逐 token 一致和宽度不变给出无条件表述。但预设的 `DENSE_TC_MIN` 和 `BF16_TC_MIN` 均为 2，[实际分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L30-L47)允许 3–8 行切换到 tensor core，源码已注明精度变化。[合批接口](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L379-L386)也允许末位差异。KV-3 记录了合批与单跑的差异。不能将某次固定条件 102/102 逐位一致推广到所有宽度和调度。

**[待验证] 抽样草稿的概率重建。** [CUDA 抽取](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels-src/cu/dspark.cu#L832-L865)使用单精度指数和累加，[Rust 重建 q](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/draft.rs#L234-L242)使用 f64 指数归一化，再做 [残差重采样](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/sampling.rs#L301-L311)。算法使用的 q 应与实际提议分布一致。目前只有实现精度不同的证据。建议固定 16 个候选、近并列与极端差距，检查边界随机数、实测频率和拒绝后的最终分布。没有证据支持把 F2 的下降归因于该细节。

**建议将验证分成三档。** 仅移动数据或改变调度实现时，以同批形状逐位一致作为第一道门。发生形状、舍入或量化变化时，另看 logits 差异、近并列、贪心分歧和配对质量。影响采样、工具语义或预算时，用分布检验和任务通过率补足。三个层次不能互相担保。

### 7.3 有源码依据的三个性能实验

以下按实施风险和验证成本排序。**[待验证] 没有在本次评审中测出任何新加速。** 所有字节数均为逻辑访问量，缓存、合并写、别名区峰值、计算与传输重叠都会影响最终结果。

#### E1　整块跳过草稿喂入时，省去无消费者的五路特征复制

[事实] [prefill_next](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/prefill.rs#L133-L168)在启动前已经算出 `dfeed_skip`。[摄入入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session.rs#L1386-L1399)据此提前返回。但[特征选择](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L1038-L1044)仍创建 Device 目标，[hc_step](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L127-L136)照常执行 copy_cols。[草稿计划](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/plan.rs#L345-L362)有五个特征位置，[窗口](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/draft.rs#L477-L482)由 window + block 决定。

[推断] 每个 4,096 行满块的目标写入量为 `5 × 4096 × 2048 × 4 = 160 MiB`。按[发布形状](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/draft_ref.rs#L851-L860)窗口 2,048 加块 8，若单段 204,800、无 marks、每次 4,096，则前 49 块可跳过，共 245 次复制、7,840 MiB 目标写入。真实带锚点的分段需要逐块重算。

**方案与停止条件。** 先只覆盖整块跳过、非捕图、无 trace 和无需补前一轮草稿上下文的预填。保留部分尾块与回退路径。按无标记、8K 网格、尾部重写、切换后恢复分组，比较复制次数、草稿的第一轮提议、整段输出、接收率与冷预填 P50/P95。若发生状态差异或端到端时间未超自比噪声，停止。

#### E2　合批含贪心成员时，把 argmax 和回读提前排入同一条流

[事实] [merged_round](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/qwen4engine/turns.rs#L473-L489)先执行 verify_shares，[合批实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L449-L460)已同步。只要一名成员是贪心，还会走 [choices](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L504-L508) 和 [greedy_rows](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session.rs#L1633-L1650)，在默认 GPU 贪心路径再排 argmax 和回读、再次同步。[单会话实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/lazy.rs#L181-L191)已有同步前排入的模式。

**方案与停止条件。** 由实际成员决定 `need_greedy`，复用已有 pinned 目标，在第一次等待前排入。混合批仍需保留 sampling candidate 结果。对 2/4 路全贪心、混合及全抽样分别统计同步次数、CPU 间隙、每轮 P50/P95、分歧位置。全抽样无该收益。先确认真实任务中这类合批占比，再决定是否实施，不能凭少一次同步推算收益。

#### E3　IQ 专家只读 int8 平面时，去掉不消费的 FP16 写入

[事实] [P1Moe 分配](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session.rs#L932-L953)为 qx 和 qa 都建 FP16 副本。[IQ 资格判断](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/dense.rs#L115-L134)满足时，[融合 gate_up](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/items.rs#L286-L321)和[普通 MMA](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels/src/ops/items.rs#L351-L417)仍以 h 存在作为进入条件，int8 内核读 q、d。生产分派需要结合[路由与共享专家](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/model/src/qwen4/session/launch.rs#L453-L557)核对。对应写点见 [HC mix](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels-src/cu/gemv/hc_mix.cuh#L122-L132) 和 [IQ GEMM](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/kernels-src/cu/gemv/iq_gemm.cuh#L398-L408)。

[推断] 对实际走该路径的满块，按 norep、隐藏维 2,048、每 token 8 个专家、中间维 512，两个平面每层合计 `4096 × (2048 + 8 × 512) × 2 = 48 MiB`。40 层为 1.875 GiB，50 块为 93.75 GiB。这个上界描述累计逻辑写入，**不等于释放 93.75 GiB 显存，也不等于实测 DRAM 写流量**。

**方案与停止条件。** 先对每个实际矩阵和所有消费者确定是否需要 h，使 int8 分派不依赖伪造的 h。仅当所有消费者都允许时改分配，保留小批、混合格式、非融合与回退路径。先做 T=8/9/16/17/256/4096 逐位核对，再测访存计数、峰值分配、冷预填和真实代理任务。若只减少逻辑写入却增加分派开销或引入回退，不推进。

### 7.4 保留既有否决结论

- [事实] [HC_Q8 联合实验](../../ledger/tools/q4/results/q4_a0_20261218/README.md)未复现接受率收益。普通单步读得少，并不保证 verify 或预填更快。
- [事实] [KV-3](../../ledger/tools/q4/results/q4_kv3_20261222/README.md)已关闭 9–16 行宽验证。[后续组合实验](../../ledger/tools/q4/results/q4_next24_20261224/README.md)也没有支持把整块校验、按成本动态选草稿数作为当前默认方案。
- [推断] 不把早期按单 kernel 测得的百分比相乘，不因文档中的峰值重开大核重写。只有新的分项计时、请求构成或硬件条件改变，才重新评估对应结论。

<a id="plan"></a>

## 8. 修复顺序、验收与回退

| 顺序 | 建议交付边界 | 必须看到的结果 | 回退边界 |
|---|---|---|---|
| 1 | R01、R02 分开修，R16 独立补测 | 固定种子和 A/B 反例不再失败。补状态流错误、取消、切换、恢复。完整随机回归检查每轮持有者和容量 | 保留原二进制和部署身份配对。发生未完成拷贝时先隔离现场，不把未知状态重新挂回缓存 |
| 2 | R03、R04，随后 R08–R10、R17 | 双协议双传输和客户端兼容测试。严格工具处理策略有明确版本说明。预算不进入参数。默认种子、停止原因符合约定 | 严格模式的 400 是可见行为变更，单独提交和验收。回退时告知调用方原有约束缺口 |
| 3 | R06、R07、R11–R13、R18 按矩阵或资源各自落地 | 异常返回无部分成功，布局不匹配在加载前失败。模拟矩阵与 GPU 参考对齐，基准预设可完整预热 | 不改已冻结预设，逐个撤回对应分派或配置校验改动 |
| 4 | R05、R14、R15、R19 | 先校准指标和系统差异，再改调度。检查混合负载最长等待、合计完成时间、慢读和正常小流 | 调度与计量分别可回退，保留原字段语义与对照样本 |
| 5 | E1 → E2 → E3，每次只改变一个因素 | 数值、容量、任务与 HTTP 均过相应门槛，时间差能超出噪声。重新组合后再做整体验收 | 未达标即停，不给预设长期增加无收益分支 |

**[事实] 候选门控依据。** 按远端[仓库规则](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/AGENTS.md)和[任务级说明](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/taskbench/README.md)，在测试前固定判据，同一窗口做 A B B A，先看自比是否在 0.99–1.01。输出逐位相同的候选跑固定回放，数值变化再加真实任务两遍，行为变化跑全题三遍。回放只有在模型时间 B/A ≤ 0.99 且 95% 区间上界 < 1 时才计为提速。真实任务的五遍对五遍自比中，模型时间波动约 ±7%，通过率约 ±3.3 个百分点，不将这个范围直接套到两遍或三遍。保留对应内核与 HTTP 门。报告每解决一题墙钟、模型时间、通过数、思考 token 和对 [v1](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/taskbench/v1.json) 的差异。这里列的是后续修复的验收计划，本次没有执行这些部署候选门。

**两个容易混淆的指标。** [回放脚本](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/taskbench/tb_replay.py#L1-L6)固定长度并沿用录制的下轮提示，回放可能需要再次预填录制的回答。两臂同口径，但不能据此判断工具选择和任务成功率。[原任务统计](https://github.com/lkyprogramer/CodexGame/blob/e9b46e4bbf3c3290799f53783de7e0cc171ac4b8/ledger/tools/q4/taskbench/tb_merge.py#L54-L68)对 thinking 文本重新计数，新版 Chat usage 直接计生成 token。跨版本比较前应在同一组响应上双记，明确控制标记、强制闭合和截断的差异，避免把统计变化误读成模型变化。

<a id="validation"></a>

## 9. 本次实际验证与复现

### 9.1 现有测试

[事实] 由 `git archive 074ab8a` 建立隔离源码副本，使用 macOS arm64、Rust 1.100.0、离线依赖，构建明确提示无 nvcc、未包含 GPU 内核。下表将原始测试与后续临时诊断分开。

| 项目 | 实际结果 |
|---|---|
| Rust 单测 | **342 通过、2 失败、2 忽略**。非 API 208 通过、2 忽略。API 的 136 项中，93 项先通过，43 项因沙箱禁止回环绑定受影响，开放回环后只重跑这组，41 通过、2 失败。两项失败单独串行重跑仍失败 |
| 原始失败 | `http::tests::a_slow_reader_has_one_deadline_for_the_whole_answer` 在 `http.rs:626` 得到成功。`http::tests::client_disconnected_uses_nonblocking_peek` 在 `http.rs:668` 读取半关闭探针遇 `WouldBlock`。参见 R15 |
| 原始忽略 | `inkling_checkpoint::tests::matches_gguf_conversion`、`qwen4::session::tests::bench_qwen4_1layer_experts`，未主动启用 |
| 格式与静态检查 | `cargo fmt --all --check` 成功。按 [CI 的五项 deny](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/.github/workflows/ci.yml#L16-L22) 执行 Clippy 成功，仍有类型复杂、参数过多、枚举大小差异和重复属性等 warning。未宣称零告警 |
| Python | ci 5/5、bench/serving 13/13、bench/llamacpp_compare 27/27。默认 Python 缺 NumPy，比较套件使用已有 Python 3.12 与 NumPy 1.26.4，合计 **45/45** |
| 没有执行 | 本轮未编译 CUDA、重跑 GPU selftest / verify-model、进行生产压测、切换模型或重启服务。已有 4090 历史数据均标明回执来源 |

原始测试命令，工作目录为干净源码副本。首次沙箱中 `chat_usage_counts_the_reasoning` 因处理线程无法绑定、本端等待 Job 而挂起，终止该次临时进程后在允许回环的环境中该项通过。原始副本没有 Cargo.lock，依赖来自本机缓存，未声称与生产逐依赖一致。

```bash
cargo fmt --all --check
cargo clippy --offline --workspace --all-targets -- -D clippy::chunks_exact_to_as_chunks -D clippy::manual_is_multiple_of -D clippy::manual_div_ceil -D clippy::manual_slice_size_calculation -D clippy::manual_contains
cargo test --workspace --offline
cargo test --workspace --exclude astral-api --offline
cargo test --offline -p astral-api --lib -- --test-threads=1 --exact http::tests::client_disconnected_uses_nonblocking_peek http::tests::a_slow_reader_has_one_deadline_for_the_whole_answer
python3 -B -m unittest discover -s ci -p 'test_*.py'
python3 -B -m unittest discover -s bench/serving -p 'test_*.py'
python3.12 -B -m unittest discover -s bench/llamacpp_compare -p 'test_*.py'
```

### 9.2 定向探针与复现说明

[事实] 现有测试跑完后，另外在临时副本中增加诊断。下列结果未计入原始测试数。观察型探针输出当前行为，运行成功只代表成功观察。故障注入触发的原有断言失败是修复前反例。

| 范围 | 条件与输入 | 可观察结果 |
|---|---|---|
| R01、R16 | 模拟器原有随机负载，故障率 0，按特定位置只失败一次或仅加上限断言 | 种子 29、6、5 分别触发双 Here、主机记账差额、共享池越限 |
| R02 | 同一初始池和旧会话，仅改变新请求缓存域 | 两边均通过容量预检，仅命中方报 no room |
| R03、R04 | 合成严格函数缺 x，工具直接开始，双传输。另测 Chat 谓词和 worker 预算 1 | 已完成空参数调用、误计 1、worker 提前返回 budget |
| R05、R07 | 固定 4∶4 轮次和空目标分布 | 模拟后台等待 3,432 ms。三种空分布处理不能一致拒绝 |
| R09、R17 | 1 秒时限后停顿到 1.4 秒。队列满后取消唯一请求 | 迟到 Done 仍返回 stop。ready 为假但提交成功 |
| R11、R13 | 预设缺词表、HC_Q8 开关两种。1×64 MX 数值行 | 配置层均不报错。低尺度块值 6 与 3 分离 |

以下附最关键的模拟器复现脚本。它只需引擎 Git 仓库及可离线构建的 Rust 环境。为避免改动原仓库，命令先解出独立临时副本。脚本仅面向固定提交，复用原模拟器的会话、前缀与驻留代码，标记同步调用位置并在测试替身中返回一次错误。R02 使用合成状态。R16 仅加不变量，不注入故障。

### 9.3 可直接运行的驻留测试

[事实] 在第二份干净副本中按下述固定种子重跑，得到 **1 通过、3 失败**，Cargo 退出码 101。三个失败分别对应 R01 的两个断言和 R16 的新断言。通过的是 R02 的观察型测试。看输出中的 `hit=false … run=2` 和 `hit=true … run=1` 即可识别差异。修复时应把两者都改成准入成功断言，再补完成验证。脚本直接按固定版本的行号加探针，迁移到新版本时应按函数定位。

<details>
<summary>展开脚本，在引擎仓库根目录用 Bash 运行</summary>

```bash
set -euo pipefail
review_dir="$(mktemp -d)"
git archive 074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014 | tar -xf - -C "$review_dir"
cd "$review_dir"
python3 -IB - <<'PY'
from pathlib import Path
p=Path('crates/api/src/qwen4engine/sim.rs')
s=p.read_text()
s=s.replace("struct Stream;",'''struct Stream;
thread_local! {
    pub(crate) static POINT:Cell<u32>=const { Cell::new(0) };
    pub(crate) static WANTED:Cell<u32>=const { Cell::new(0) };
    static POOL_PROBE:Cell<bool>=const { Cell::new(false) };
}
''',1)
s=s.replace("    fn synchronize(&self) -> Result<()> {\n        Ok(())",'''    fn synchronize(&self) -> Result<()> {
        if POINT.get() != 0 && POINT.get()==WANTED.get() {
            eprintln!("REVIEW mark stream failing at {}",POINT.get());
            WANTED.set(0);
            return Err(bad("mark sync failed in isolated simulator".into()));
        }
        Ok(())''',1)
s=s.replace("        let mut states = 1;","""        if POOL_PROBE.get() { assert!(p.pool.len()<=p.pool_max,"pool entries={} limit={}",p.pool.len(),p.pool_max); }
        let mut states = 1;""")
s+='''
#[test] fn review_out(){ WANTED.set(1399); World::play(29,0,1500); }
#[test] fn review_aside(){ WANTED.set(1123); World::play(6,0,1500); }
#[test] fn review_pool(){ POOL_PROBE.set(true); World::play(5,0,1500); }
'''
p.write_text(s)
p=Path('crates/api/src/qwen4engine/residency.rs')
s=p.read_text().splitlines(keepends=True)
for line in (1123,1399):
    assert 'let mut chain = pc.chain_of(k.held)?;' in s[line-1]
    s[line-1]=f'''
        #[cfg(test)] crate::qwen4engine::sim::POINT.set({line});
        let result=pc.chain_of(k.held);
        #[cfg(test)] crate::qwen4engine::sim::POINT.set(0);
        let mut chain=result?;
'''
p.write_text(''.join(s))
PY
cat >> crates/api/src/qwen4engine/sim.rs <<'RS'
#[test]
fn review_room(){
  for hit in [false,true]{
    let mut w=World::new(6,0);
    let b=&mut w.b;
    b.turns.as_mut().unwrap().max=4;
    b.s=Session::new(38,6,b.s.faults.clone());
    b.pc=Some(PrefixCache::with_marks(4096,2048).with_cap(true));
    let pc=b.pc.as_mut().unwrap();
    let park=b.park.as_mut().unwrap();
    let ht=park.host.as_mut().unwrap();
    ht.hs.arena=Arena::new(4*CHUNK,CHUNK.next_multiple_of(ALIGN));
    let short=vec![1;ROWS]; let old=vec![2;17*ROWS];
    b.s.reset().unwrap(); assert!(b.s.reserve_rows(18*ROWS).unwrap());
    b.s.launch(&short).unwrap(); pc.prefilled(&mut b.s,&short).unwrap();
    b.s.launch(&old).unwrap(); pc.finished(&b.s,&short,&old);
    let mut chain=pc.take_chain().unwrap();
    let ck=chain.take_checkpoint();
    let h=b.s.park_host_direct(ck.as_ref(),&mut ht.hs).unwrap().unwrap();
    drop(ck);
    let salt=chain.salt;
    park.lanes.put(residency::Lane{chain,state:Tier::Host(h),used:0,at:Instant::now(),bg:true});
    b.s.reset().unwrap();
    let mut j=Job::new_for_test(vec![4;16*ROWS]);j.class=Class::Interactive;
    let mut a=new_turn(b,&[],j);begin(b,&mut a).unwrap();w.run.push(a);
    let mut branch=short;branch.push(3);
    let mut j=Job::new_for_test(branch);j.class=Class::Background;j.salt=if hit {salt}else{salt+1};
    let need=b.s.pool_need(j.prompt.len()+residency::ROWS_AHEAD);
    let ok=residency::enough(b,&w.run,j.class,need,Some(&j));
    let free=b.s.pool_bytes().0/BLOCK;
    w.rx.0.borrow_mut().push_back(j);
    admit(b,&w.rx,&mut w.run);
    eprintln!("REVIEW hit={hit} free={free} need={} enough={ok} run={} ended={:?}",need/BLOCK,w.run.len(),b.ended.iter().map(|e|&e.result).collect::<Vec<_>>());
  }
}
RS
cargo test --offline -p astral-api --lib -- qwen4engine::sim::review_ --nocapture --test-threads=1
```

</details>

### 9.4 严格工具调用的最小复现

以下是 R03 与 R04 共用的本机诊断。将测试放在一份临时副本的 [responses.rs 的 tests 模块](https://github.com/lkyprogramer/inkling-4090-engine/blob/074ab8a9bd6ef70a078eb707a37bcf9e3c3bf014/crates/api/src/responses.rs#L982-L1049)最后一个右花括号之前。允许本机回环后运行 `cargo test --offline -p astral-api --lib -- responses::tests::review_wire --nocapture`。工具和回答均为合成数据，不访问模型，不执行工具。

<details>
<summary>展开流式与非流式的测试代码</summary>

```rust
#[test]
fn review_wire() {
    for stream in [false, true] {
        let c = toy().c;
        let generated =
            [vec![c.tool_open], text("\n<function=f>\n</function>\n"), vec![c.tool_close]].concat();
        let tools = json!([{"type":"function","name":"f","strict":true,"parameters":{"type":"object","properties":{"x":{"type":"string"}},"required":["x"],"additionalProperties":false}}]);
        let body = json!({"model":"qwen4","input":"go","reasoning":{"effort":"high"},"tools":tools,"stream":stream});
        let (a, jobs) = app(None);
        let (status, wire, _) = exchange(a, jobs, &post(&body), generated, "stop");
        let obj: Value = if stream {
            events(&wire).last().unwrap()["response"].clone()
        } else {
            serde_json::from_str(&wire).unwrap()
        };
        eprintln!(
            "REVIEW stream={stream} {status} strict={} status={} reasoning={} args={:?}",
            obj["tools"][0]["strict"],
            obj["status"],
            obj["usage"]["output_tokens_details"]["reasoning_tokens"],
            obj["output"]
                .as_array()
                .map(|v| v.iter().filter_map(|x| x["arguments"].as_str()).collect::<Vec<_>>())
        );
    }
}
```

</details>

修复后的回归测试需要固定期望策略。若在入口拒绝严格模式，应改用不等待 Job 的请求助手，断言 400 且队列为空。若实现严格模式，应断言两种响应都没有向客户端交付可执行的无效函数项。R04 另用非严格工具保留直接进工具的样本，以免入口拒绝掩盖思考计数问题。
