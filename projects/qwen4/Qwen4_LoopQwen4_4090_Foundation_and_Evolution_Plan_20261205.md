# Qwen4 → 自有 Loop Qwen4：4090 推理引擎基础架构与融合优化探索计划

**版本：** v1.0 · 2026-12-05 · Asia/Shanghai  
**适用项目：** `lkyprogramer/inkling-4090-engine`，现有 Astral Rust/CUDA 技术栈。  
**目标设备：** 单张 RTX 4090 24 GiB、64 GB 主存；容量与性能以实际运行回执为准。  
**定位：** 对 `Qwen4_4090_Integration_Foundation_Plan_20261204.md` 的独立补充与完善，覆盖普通 Qwen4、忠实 Looped-Qwen4、自有循环改造、长期实验基础。  
**证据截点：** Lab v3.0.188；报告分支 `df8317ed59c936d5ba6c5291d9eee2b153ff8ac1`；Qwen4 分支 `afaa8f789030997a8b4359a8dedff6891016c998`；主分支 `2231cb1a2d38bac0dd187bf34268f11dc9258e96`。读取截点为北京时间 2026-12-05 11:06 左右；后续原始来源核查仍在同一编写会话内完成。  
**交付边界：** 本文是可执行的后续探索设计。已核查附件、源码、台账和公开来源；未修改仓库、台账、队列、服务或 GPU 现场，未运行新的模型实验。

> **总决策：** 先让当前 Qwen4 M1 按冻结合同完成，随后把已有的执行计划、状态事务、精度和回执合同接到真实 Session。以短上下文、固定请求级 T、独立 pass 状态完成 Looped-Qwen4 复现，再逐步加入容量优化、推测解码、自有通道训练和深度策略。Loop 的正确复现不等待所有性能工程完成；长期框架也不以重写现有引擎为前提。

## 阅读导航

- **先看路线与调整：** 第 1—3 章、第 16 章。
- **底层架构与循环语义：** 第 4—7 章。
- **容量、性能和推测解码：** 第 8—10 章。
- **自有 Loop、训练与持续探索：** 第 11—13 章。
- **验证、任务卡与交接：** 第 14—18 章。
- **可直接采用的合同模板、来源及附件映射：** 附录 A—F。

本文使用三种证据标记：**事实**是源码或台账能直接支持的内容；**作者报告**是外部项目自行公布、尚未在本机复现的结果；**设计/推算**是本方案建议或按明确公式计算的结果。所有新增接口、文件、任务和门槛都属于设计，除非明确注明“现有”。

正式任务状态、执行顺序和回执继续只写入 Lab `docs/07_tasks.md`。本文的 `LQ-*` 是待映射的工作分解编号，不是一份新执行队列。原有 `Q4-*`、`QX-*`、`XM-*`、T/K/R/LPW/JU 编号继续保留，不重复立同一任务。[L01] [L02] [L04]

---

## 1. 最终目标与完成标准

### 1.1 最终要形成的能力

最终成果是一个可以持续演进的自有 Qwen4/Loop Qwen4 后端，具备以下五项能力。

1. **完整的模型执行能力。** 能在自己的 Rust/CUDA 引擎运行发布 Qwen4 文本主干，以及明确版本的 Looped-Qwen4；T1、T2、T3 都有自己的目标身份、状态、数值和质量证据。
2. **可替换但受约束的执行实现。** 权重容器、量化格式、GDN/QSA/HC/MoE kernel、eager/graph、draft 可以各自替换；替换时知道改动的数学对象和必须重验的范围。
3. **可靠的状态基础。** 同时覆盖沿 token 的 GDN 递推、沿深度的循环、QSA 索引、PLE 历史、推测验证和后续前缀恢复；拒绝、取消、reset 后不会留下隐蔽污染。
4. **可闭合的训练与导出链。** 能在资源允许时训练小型通道/adapter，导出回自己的引擎，并证明训练前向与部署前向对应；不把 Python 训练器的输出直接当可部署模型。
5. **可复用的研究闭环。** 每个候选都有假设、固定 reference、预算、负控、原始回执、采用或停止理由；下一篇论文只引入新的机制与证据，不再复制一整套引擎和评测系统。

默认使用 T1 还是 T2/T3，由真实任务的质量、延迟和资源决定。研究完成不要求所有请求都循环，也不要求所有优化同时开启。

### 1.2 将“融合”拆成三个可验收目标

| 层次 | 具体含义 | 需要证明什么 |
|---|---|---|
| 工程融合 | Qwen4 与循环拓扑共用权重加载、状态合同、kernel 能力与回执设施 | 同一语义的实现正确，资源有界，能复现与回退 |
| 算法融合 | Looped-Qwen4 通道、低精度状态、draft、深度策略在一个目标身份下组合 | 单项和组合的质量/状态/成本都过门，收益没有被重复归因 |
| 训练融合 | 在 Qwen4 上训练自有循环通道、蒸馏或草稿适配 | 新数据上的能力提升与保留率成立，匹配对照能排除训练预算等混淆 |

跨模型共享 KV、让 Inkling 直接给 Qwen4 提供 token 草稿、混合两者 logits，都不是当前“融合”的必要步骤。两者 tokenizer、状态与模型语义不同；已有 XM E5 可以先分析互补性，是否路由或蒸馏另按证据推进。[L03] [L06]

### 1.3 成果分级，避免一个总 PASS 掩盖缺口

| 交付点 | 完成内容 | 不能提前宣称 |
|---|---|---|
| 原 M1 | 普通 Qwen4 正确性、真实稀疏 QSA、chunk/reset、实际资源、Inkling 必要回归 | DFlash2、循环和 200K 已可用 |
| F：可扩展基础 | 真实 Session 消费 plan；状态、精度、资源、证据合同覆盖实际执行 | 仅 CPU 类型定义就完成设备事务 |
| L1：忠实循环 | 固定 T1/T2/T3、原版通道数学、独立状态、逐层对照、短任务基线 | 作者 H100 提升已在 4090 复现 |
| L2：效率与容量 | 至少一组经过验证的权重/KV/执行/draft 配置形成有效质量—时间—显存选择 | 微基准快即端到端快；理论可装即长文质量通过 |
| L3：自有改造 | 自有 adapter 或蒸馏候选通过训练/导出/独立任务验证 | 单次 seed、开发集胜出即成立 |
| L4：真实工作流采用 | 用户目标任务、服务协议、故障恢复和默认配置有完整证据 | 所有可选研究分支都必须成功 |

原计划 M2（DFlash2）和 M3（薄 API）定义保持有效。L1 可以在其独立前置满足后推进；不必等 M2 所有性能工作、M3 全部服务工作或超长上下文完成。[L02]

---

## 2. 当前实际状态：本方案从哪里开始

### 2.1 固定快照

| 对象 | 版本/位置 | 本轮确认的意义 |
|---|---|---|
| Lab 唯一台账 | v3.0.188，`07_tasks.md` blob `e17395a5556141523417ecc34da13c43888e60ee` | 执行状态以条目后部最新记录为准，不能只看早期汇总行 |
| 引擎 main | `2231cb1a2d38bac0dd187bf34268f11dc9258e96` | K22-A3 已合入；主二进制摘要前缀 `d94cf6f9` |
| Qwen4 分支 | `afaa8f789030997a8b4359a8dedff6891016c998` | 在此前 `67b537b4` 上增加 dump `--tmax`，用于 Q4-10a；默认值不变 |
| 既有接入计划 | blob `5a64b457fefae1bf1e4cb6b036a830166b2e0a63` | 原始里程碑与任务定义保留，旧状态和已修正估算以新台账覆盖 |
| Qwen4 审查补充 | `research/20261204/qwen4-review.md` | 已包含 v187 的 Tandem、P1 与 tap 修订 |
| GPU 现场 | 本轮没有登录读取进程或运行实验 | 下文是台账状态，不能当作实时占卡观测 |

来源：[L01] [L02] [L03]。所有缩写 binary hash 仅供阅读定位，执行合同必须使用现有回执中的完整 SHA256，不能把摘要前缀当完整身份。

### 2.2 已完成、已实现、尚未验收的区别

| 模块/工作 | 当前事实 | 对新计划的影响 |
|---|---|---|
| 多 shard loader、typed config、catalog、NVFP4 转换 | 已有实现与 CPU 用例，资产 header 已核对 | 扩展其合同，不另写加载器 |
| HC/PLE/GDN/QSA CPU reference | 已有小模型 fixture、负控及真实权重短序列参考 | 作为 Loop 数学与 GPU 首差定位的底座 |
| Qwen4 P0 Session | 完整文本路径已构建，M1 台账仍为 RUNNING | 完成冻结 GPU 验收前不把它记为生产基线 |
| `ExecutionPlan` | 已分物理层、visit、state slot、tap 阶段；只构造 trunk pass0 | 增加循环拓扑，并让 Session 实际消费 plan |
| 实际 Session 执行 | `weights.layers` 与 `states` 按物理层 zip 顺序运行 | 目前不能只改 plan 就获得多 pass 运行 |
| `StateLayout/StateTxn` | 已有 CPU 状态描述、anchor/consumed 协议及测试；不操作 device memory | Q4-12 仍需实现设备快照、恢复、回放与索引修复 |
| `RunReceipt v1` | 已有身份、时间、显存、spec、NLL/bpb 字段与拒收规则 | 增量扩展版本，保留 XM 历史回执可读 |
| P1/P2 | 账本与规划存在，当前 Session 仍是 P0 | 不能把可估算的档位称为已实现的 fast path |
| DFlash2 | Qwen4 tap 两种定义已进入 plan；现有 draft 实现仍有 Inkling 绑定 | 先接 target view 与 Qwen4 路径，再按真实复用提取公共部分 |
| Q4-LN | 离散不变量任务已登记，NOT_RUN | 新形式验证建议归入此线，不建立第二条重复任务 |

依据：[E01] [E02] [E03] [E04] [E05] [L01]。

### 2.3 当前冻结验证链继续执行

台账记录的后续顺序为：XM-01（u）→ XM-02 llama（v）→ Strata E3（w）→ Q4-08（x）→ 2026-12-05a（Q4-09、09b）→ 2026-12-05b（Q4-10a）。是否已运行到某项，执行交接时再读取当时回执。本方案不重新安排这些任务。[L01]

必须保留这些具体合同：

- **Q4-08** 的三条提示只有 12/26/8 token；capacity=8192 是分配容量，不能当作已验收 8K。必须先排除 token、尺寸、非有限值和缺失 stepwise 文件，再判逐层与 logits 误差。
- **Q4-09** 使用固定 XM 字节窗口与 token 化结果，容量初始 16384，内存探针失败只降一次至 8192；最长保留任务为 13918 token。28 KiB 与 4 KiB 是上下文字节窗口，不能写成 28K/4K token。
- **Q4-09b** 在 6144 token 上检查第 1/3/39 层，覆盖真正开始丢块的 QSA；G7 比较 raw ring/score 分组改动与重复噪声。
- **Q4-10a** 对相同 6144 ids，比较 launch 128 与 1/171/1000/1026；包含首个稀疏边界、非压缩块对齐 launch 和逐 token reader。G2 聚合相对误差≤1e-2，G3 单 token 归一误差≤0.1，G4 kept 集相同比例≥99.5%、每 token 对称差≤2，且确实丢块。
- 现有 Q4-10a 队列条件是 Q4-09b PASS 且 Q4-09 非 FAIL；它允许某些参考缺项情形下继续做独立正确性工作，**不代表参考缺项时 M1 可宣布完整 PASS**。
- graph 可保持关闭，以 eager 完成 M1。合入候选按 v188 的共享文件审查范围执行 selftest 和指定 f16/KV8 logits 对照，不无理由重跑全部历史 G2。

`QUEUE_DONE` 只表示流程结束。`RESULT`/比较器 verdict 与正式任务状态分开：INCOMPLETE、BLOCKED、FAIL 都不是 PASS；台账正式状态仍遵循其既有枚举。[L01] [L04] [L07]

### 2.4 既有研究结果必须继承

| 既有工作 | 最新结论 | 在本方案中的约束 |
|---|---|---|
| K22-A3 | G2 PASS，已合入 main | 新基线从当前合格 main 起，不回退到旧 binary |
| K22-P | NO_BENEFIT | 分组思想可参考；不能写成已经采用的普遍加速 |
| K22-T | 更大 chunk 有速度收益但 200K 超显存门，NO_FIT | 不以更大 chunk 必然更好；memory/latency 联合选档 |
| T58 | LoopCD 近似 R3 失败；A4 early exit HOLD | 新 Qwen4 需新假设与证据，不能换名称重新宣称已证明 |
| R17 | A1 用浅层状态填深层 NO_GO；A4 诊断不同 | 禁止默认跨 pass 复制 GDN/QSA 状态；训练兼容性单独研究 |
| LPW07 | H1 CONFIRMED；主指标在 R_E=3，W31−S11 +4.86pp，95% CI [2.44,8.42] | 支持深教师轨迹有价值；尚非单 pass 部署速度/能力保留结论 |
| LPW 后续/JU | 保留能力、R_E2、W33、草稿/长文等仍需后续证据 | 继续遵循 Qwen4 M1 后的安排，不自动重新启动 |

LPW07 的 768 题确认集继续隔离，不进入 Qwen4 调试、量化校准、教师生成、训练、checkpoint 选择或新的 XM 套件。可以复用评分方法，必须使用新数据身份。[L01] [L05] [L06]

---

## 3. 对原接入计划的具体补充与调整

### 3.1 哪些保留，哪些需要扩展

| 原计划内容 | 本文处理 | 原因与新增落点 |
|---|---|---|
| Q4-00—10、M0/M1 | 保留当前任务与已冻结验收 | 不在活动验收中改测试对象；F 系列接在合格基线后 |
| Q4-11 tap 语义 | 保留两种显式 TapStyle，补充外部证据和真实 feature 对照 | 接受率实验能决定可用 proposal，单凭 AL 高低不能证明训练端真语义 |
| Q4-12 状态事务 | 扩为普通 Qwen4 与固定 T Loop 共用的完整设备状态合同 | 尽早设计多 pass 所有权，但按 T1→T2/T3 验收 |
| Q4-13/14 DFlash2 | 保留；拆开目标正确性、草稿忠实性、净收益 | 可用 draft 不必等于训练实现已完全查明；宣称范围要明确 |
| Q4-15 薄 API | M1 后可接 plain；固定 Loop 正确后加明确模型配置 | 为真实任务建立入口，不把服务框架重构设为 Loop 前提 |
| Q4-16 总交接 | 保留原 M2/M3 完成定义 | 新增 Loop 能力证据单独附入，不能顶替原未完成项 |
| QX-01 长上下文 | 变为 T×权重×KV×indexer×draft 的资源阶梯 | T1 的 128K/200K 预算不能复制给 T3 |
| QX-02 推测净加速 | 增加 all-pass snapshot/replay、恢复和切图成本 | 循环 target 的事务成本不同 |
| QX-03 MTP | 保留，作为后续独立 proposal 选项 | 不要求先实现 MTP 才能完成 DFlash2 或 Loop |
| QX-05 kernel/量化 | 收敛为 KernelContract + shape family + 实际命中回执 | 让后续融合/自动搜索有稳定入口 |
| QX-06 adapter 训练 | 分训练资源 pilot、通道训练、导出等价与确认实验 | 小 sidecar 不等于小训练开销 |
| QX-07 训练后循环 | 提升为明确主目标：先公开 checkpoint 忠实复现，再自有训练 | 避免一开始同时改拓扑、精度和训练 |
| QX-04/08/09/10 | 继续条件触发 | prefix、树、视觉、多请求不堵塞当前主线 |
| Q4-LN/T63/XM | 扩展既有能力与字段 | 不新建通用平台或权威台账 |

### 3.2 四条准备线、一条 GPU 执行线

```mermaid
flowchart TD
    A["当前冻结队列与 M1 验收"] --> B["合格 Qwen4 基线"]
    B --> C["F01/F03：执行与资源基础"]
    C --> D["固定 T 的 Loop 忠实复现"]
    C --> E["原 M2：草稿与设备事务"]
    C --> F["profile 与最小容量优化"]
    D --> G["Loop 质量与容量配置"]
    F --> G
    E --> H["固定 Loop target 的推测加速"]
    G --> H
    G --> I["训练资源 pilot 与自有通道"]
    I --> J["独立确认与真实工作流采用"]
    H --> J
```

图表示依赖，不表示 GPU 并行。文献/资产核查、CPU oracle、合同设计、离线数据准备可在控制机并行；GPU 仍由当前窗口拥有者串行分配。即使不用 GPU，远端大量下载、NVCC 编译、全量哈希和转换也可能干扰当前计时，不自动视为无影响。[L04]

### 3.3 第一轮应主动避免的范围膨胀

首轮只做单卡、单请求、文本、固定请求级 T、独立 pass 状态、一个明确数值档、一个可核查 sidecar。多轴循环、token 级变深、跨 pass 共享 KV、全模型 persistent kernel、全自动 PTX 优化、跨请求 paging、同时驻留多个 drafter，都保留明确后续入口，按证据触发。

长期扩展能力来自正确的身份、所有权和可替换边界。一次性实现所有未来调度形式会扩大未验证状态空间，反而延迟模型闭环。

---

## 4. 底层基础：在已有框架上补齐真实合同

### 4.1 十项职责，先放现有模块

| 合同 | 已有落点 | 新增最小内容 | 首个实际使用者 |
|---|---|---|---|
| ModelSpec | `qwen4/config.rs` | effective config、norm/gate/位置语义、未知字段拒绝 | T1 与 sidecar 基座匹配 |
| TensorCatalog/WeightSource | loader + `weights.rs` | adapter schema、tensor 角色、转换来源、scale/轴/packing | Loop adapter 与 P1 |
| NumericsProfile | memory/profile 与算子参数分散存在 | 按语义 tensor/算子列权重、激活、累加、KV、indexer、GDN 精度 | P1 敏感矩阵白名单 |
| SemanticPlan | `plan.rs` | pass、horizon、entry/mixer/core-exit/CD、HC/tap 时点 | 普通 T1 与固定 T2/T3 |
| KernelPlan | 现有能力分派 | 同语义下的 tile/warp/chunk/graph、命中与 fallback | 两三个真实热点 |
| StateLayout/StateTxn | `kvcache` | typed owner、generation、有效区间、组件历史、设备恢复适配 | Q4-12 与 Loop 状态 |
| MemoryPlan/Arena | `qwen4/memory.rs` + mem | 按 visit 计状态、liveness 峰值、事务/graph/draft 与主存 | 24 GiB 准入 |
| DraftTargetView | 现有 draft 与 target 绑定处 | feature 契约、head/embedding view、verify/commit 能力 | Qwen4 DFlash2 |
| KernelContract | 现有 kernel wrapper | requires、读写集合、数值等级、资源、artifact 与验证证据 | 局部融合/自动候选 |
| Receipt/Evidence | `obs` + XM/T63 | plan/adapter/kernel/预算/数据/判定版本 | 所有新实验 |

这里不是要求新增十个 crate。模型语义和特定前向留在 `model::qwen4`；设备无关的状态描述和回执留在已有公共 crate；真正有第二个使用者之后才抽取共享执行组件。Inkling 热路径在这个阶段继续保持稳定。[E01] [E02] [E03] [E05]

### 4.2 语义计划与硬件计划分开

**SemanticPlan 回答“模型算什么”。** 包括物理层访问、深度条件、前态来源、PLE 注入、HC 物化、tap 和持久状态。

**KernelPlan 回答“同一语义如何运行”。** 包括 eager/graph、GEMV/GEMM、tile、warp、批长、合法算子融合和经过批准的精度配置。

改 tile 不应改变模型身份；改 T、LoopCD、KV 精度、mixer 来源、QSA 选择规则则必须改变相应目标/数值身份。HC 延迟物化即使在实数上等价，也可能改变浮点次序，必须登记为数值实现变化，不能自动视为逐位保持。

第一版 plan 可以直接编译成静态 visit 数组和边界操作，继续调用当前 Rust/CUDA 函数。无需引入解释器、通用 IR 编译器或运行时插件系统。

### 4.3 身份不是一个 model_name

建议 `TargetIdentity` 至少由以下部分组成：

```text
base_asset_manifest + effective_model_spec
+ numerics_profile + state_layout
+ loop_adapter_manifest + loop_math_version
+ semantic_plan + fixed_horizon_T + slot_clamp_policy
+ LoopCD_config + tokenizer + template + target_sampling_contract
```

资产和语义身份使用规范化序列化后的 SHA256；当前 plan 的 FNV64 可继续用于进程内快速查找，不能代替实验身份。文件顺序、浮点数的规范编码、默认值展开及 schema 版本也要固定。[E01] [E05]

graph、prefix、成本表、训练导出和特征缓存分别引用这一身份。指针地址不变不意味着模型语义不变；adapter 原地 copy 后，同名 graph 仍可能引用了不匹配的状态或配置。

### 4.4 最小新增接口示意

以下是职责示意，不是仓库已存在的 API，也不要求逐字照此拆分。

```rust
struct LoopSpec {
    core: Range<LayerId>,
    fixed_horizon: u16,
    mixers: Vec<MixerSpec>,
    source: MixerSource,
    conditioning: PassConditioning,
    math: LoopMathContract,
    adapter_digest: Digest256,
}

struct Visit {
    id: VisitId,
    physical_layer: LayerId,
    pass: PassId,
    state: StateHandle,
    boundary_ops: BoundaryOps,
    taps: Vec<ResolvedTap>,
}

struct StateHandle {
    component: ComponentId,
    owner: StateOwner,
    layout: LayoutId,
    generation: Generation,
}

struct KernelContract {
    semantics: SemanticOpId,
    numerics: NumericsId,
    requires: LaunchRequirements,
    effects: StateEffects,
    artifact: KernelArtifactId,
    fallback: Option<KernelId>,
}
```

高层身份放在 host；device hot path 使用已验证的紧凑索引和地址，不每次 token 动态解析 JSON、分配字符串或做虚调用。组件类型、布局与 owner 的检查在加载、plan 构造、事务打开和 dispatch 边界完成。

### 4.5 当前代码应按什么顺序接线

1. 冻结已通过的 T1 eager 路径，保存其 binary、资产、输入和关键中间态。
2. 让新的 visit executor 在 T1 上调用同一批函数、同一算术和同一状态，先证明重构不改变行为。
3. 将 memory/state 分配从物理层计数改为经过验证的逻辑访问表；T1 布局先保持不变。
4. 引入 LoopSpec 与 extra-pass state，保持 base weights 只加载一份。
5. 接设备 StateTxn，先 snapshot/replay，再优化提交路径。
6. 增加有限 graph bucket、kernel 替换与 draft；每个阶段独立提交、独立回退。

不能先重写执行器、换 P1、加 T3、接 DFlash2，再用一个最终 NLL 解释所有变化。

### 4.6 数值合同必须能描述实际执行

当前 P0 名称含 `W4A16`，实际 Session 大量激活/累加使用 f32，QSA K/V 为 f16，非专家 BF16，专家是 NVFP4 weight-only；不能从档位名字推断每个 buffer 的精度。[E02] [E04]

每个 profile 应输出可读的有效表：

- 资产 dtype、驻留 dtype、计算操作数 dtype、累加 dtype、输出 dtype。
- NVFP4 block scale、matrix scale、input_scale 是否使用及轴映射。
- HC、GDN gate/norm、router、shared gate 的独立精度。
- QSA KV 与 indexer 分别的格式、scale 和 rounding。
- GDN SSM 的存储与更新精度。
- FP reduction/FMA 顺序允许变化的范围与误差门。

P1 按 tensor 白名单转换，不能再用“整个 HC/GDN/shared group 的二维矩阵统一 Q8”代替 v187 的精度要求。当前 memory 代码仍体现旧 P1 规则，必须与实现同一次更新、输出新 profile 版本。[L01] [L03] [E04]

---

## 5. Looped-Qwen4：先锁资产与数学，再执行

### 5.1 公开方案的目标拓扑

作者 Qwen4 专用资料描述：40 个物理层、hidden=2048、4 条残差流；prelude `[0,12)`、core `[12,28)`、coda `[28,40)`；mixer 在物理层 15/19/23/27 前注入，前态来源为上一遍 core exit。PLE 位于物理层 1，属于 prelude，只执行一次。[R04]

因此逻辑 visit 数为：

\[
V(T)=12+16T+12=40+16(T-1).
\]

| 固定 T | visit 数 | GDN 状态槽 | QSA 状态槽 | PLE 执行次数 |
|---:|---:|---:|---:|---:|
| 1 | 40 | 30 | 10 | 1 |
| 2 | 56 | 42 | 14 | 1 |
| 3 | 72 | 54 | 18 | 1 |
| 4 | 88 | 66 | 22 | 1 |

状态数量由实际 Qwen4 三 GDN/一 QSA 的周期与 core 范围推算。不同 adapter 若改变拓扑，重新生成表，不靠固定常量继续运行。[E06] [R04]

### 5.2 导入时必须消除的版本歧义

`loopedqwen-next` 的通用默认值面向另一种 48 层、hidden=2560 的模型，默认 source、core 范围、mixer 和 `delta_rms_match` 也不保证符合 Qwen4。不能因为类名带 Qwen4 或目录叫 v4 就采用默认值。[R01]

| 合同 | 导入器必须记录/校验 |
|---|---|
| 基座 | config、权重/量化、tokenizer、PLE、GDN effective gate、norm 约定 |
| 拓扑 | prelude/core/coda、mixer 层、层前/层后、core_exit/layer_tap |
| 通道数学 | rank、s_hat_mode、delta_rms_match、eps、per-stream/global、cast 边界 |
| 参数格式 | raw gate 或预折叠 tanh；norm 保存 w 还是 1+w；tensor 列表、shape、scale |
| 深度条件 | 总 T、pass/rem 索引、训练深度、槽位 clamp 规则 |
| LoRA | core/coda/router 的层集合、rank、scale、启用条件、zero-B 检查 |
| LoopCD | omega、first/penultimate reference、RMS 模式、施加位置 |
| 参考 | 与该 checkpoint 匹配的完整 forward 与导出器版本 |

作者说明 winning checkpoint 为 step40 Phase A，layer LoRA B 为零，剥离后 sidecar 约 22.8 MB。本次未下载实际张量验证，这些仍是**作者报告**；首个资产任务需实际检查。即使 layer LoRA 全零，entry/mixer 仍有低秩运算，不能写成“没有新增 GEMM”。[R04] [R06]

Sushi 文档中的 GDN SiLU 描述需要结合实际配置理解：固定 parser 允许显式 `output_gate_type=sigmoid` 覆盖默认。它不构成修改自有 Qwen4 sigmoid 的依据。此外，折叠 tanh 的兼容 sidecar 能加载，也不自动证明 runtime 已实现 v4 的 delta RMS matching。以 effective config 和逐算子输出为准。[R04] [R08]

### 5.3 v4 数学参考

定义每个 token、每条流、D=2048 维的：

\[
\operatorname{RM}(u,v)=u\frac{\sqrt{\operatorname{mean}(v^2)+\epsilon}}{\sqrt{\operatorname{mean}(u^2)+\epsilon}}.
\]

`depth_anchor` 表示 prelude 输出，`previous_exit` 表示上一遍 core exit；二者与 speculative decoding 的 `token_anchor` 不同。文档、代码和 trace 使用不同名字，避免把两个 anchor 混在一起。

一种 v4 entry 表达为：

\[
e=a+\tanh(g_s)(\hat s-a)+\tanh(g_m)\operatorname{RM}(BA[N_s(s),N_a(a)],a).
\]

第 i 个 mixer 表达为：

\[
x'=x+\tanh(d\kappa_i)x+\tanh(g_i)\operatorname{RM}(B_iA_iN_i(s),x).
\]

`s_hat` 的具体构造、norm 参数的 1+w 约定、训练时 RMS reference 是否 detach、pass/rem gate 的合成都必须按固定代码实现。上述公式解释结构，不授权改乘加次序；`x+tanh(dk)*x` 改为 `(1+tanh(dk))*x` 需独立数值检查。[R01]

首批 CPU fixture 必须包含非零通道、不同 stream RMS、非均匀 gate、极小 delta、各 mixer 单独启用、raw/folded 参数、最大/最小合法 pass/rem、NaN/Inf 与 shape 错误。只检查零 gate 或全零 tensor，可能完全漏掉未接上的分支。

### 5.4 T 是模型语义的一部分

当前代码额外 pass 的条件索引包含 `p_raw=p-1` 与 `remaining_raw=T-1-p`，再按配置 clamp。同一个 p 在 T2 与 T3 下可能使用不同 gate。[R01]

因此首版有以下合同：

- 每个请求在 prefill 前确定 T，全请求固定。
- prefix/state/graph/cost identity 含 T、remaining 条件和 clamp 规则。
- 用 Tmax 条件执行到第 k 遍退出，叫 **Tmax 条件下的提前退出**，不能标成独立固定 T=k 模型。
- 后续 token 升深不仅缺少深 pass 历史；若 horizon 改变，已生成的额外浅 pass 历史也可能不匹配。
- 深度变化的合法路径先限定为新请求或完整重放。专门训练的历史补全、共享缓存和近似升级另外立研究合同。

### 5.5 固定深度执行顺序

对一个 chunk 或 token：prelude→保存 depth_anchor→第一遍 core→保存 previous_exit→每个额外 pass 执行 entry→逐层遍历 core（该层有 mixer 时先注入，再执行该物理层）→保存出口；全部 pass 完成后执行可选 LoopCD→coda→最终合流/head。

权重属于物理层；GDN、conv、QSA KV/indexer 属于逻辑 visit。token position、RoPE 与 PLE token history 沿真实 token 走，不随 visit 编号增加。所有 pass 的 prompt 历史都必须实际构建。

原始 vLLM 实现保留中间层延迟 HC 组合，在 mixer 和 pass 出口物化；next 实现在额外 pass 中逐层物化。选择与 checkpoint 对应的一套完整参考作为主 oracle，另一套作交叉检查；不能混用其各自看起来更快的片段后声称忠实复现。[R02] [R03]

### 5.6 第一版必须通过的对照

1. T1 bypass adapter 时，与已冻结 T1 路径逐位一致；如果接线重构改变算术，必须先单独解释并验收，不能藏在 Loop 误差内。
2. 相同量化资产的独立顺序参考与自有 T2/T3，在 entry、每个 mixer、core exit、coda 与 logits 上逐级对照。
3. 两个 extra pass 故意共用 GDN/QSA 状态的负控必须失败。
4. step、多个 chunk 切法、reset→重放→fresh session、至少两轮连续 decode 后缀都一致到既定数值合同。
5. adapter 零化/禁用、非零启用、错误 norm/gate/remaining 的负控可分别被检出。

公开参考在 H100 FP8 上的输出与本机 NVFP4 weight-only 不是同一数值对象。若缺完全同 profile 的外部运行环境，应使用独立小算子参考和按同资产实现的慢顺序参考先关闭工程问题，再单列跨精度质量迁移。不能把跨量化的差异写成 kernel 误差或忠实性 PASS。[L03] [R06]

---

## 6. 完整状态基础与设备事务

### 6.1 状态清单和生命周期

| 状态 | owner / 生命周期 | 恢复要求 |
|---|---|---|
| 权重、adapter、PLE 表 | 模型/资产身份；不可变 | 不随 pass 复制；切资产使旧 session 无效 |
| GDN SSM | 每个 GDN visit，跨 token | snapshot/replay 或经证明的接受边界选择 |
| GDN conv raw history | 每个 GDN visit，跨 token | 独立历史窗口；不可只恢复 SSM |
| QSA K/V/scales | 每个 QSA visit，逻辑位置 | 截断可见性；provisional 写入不得毁掉已提交前缀 |
| QSA raw-key ring | 每个 QSA visit，chunk/未满组 | 恢复未满组及仍需读的历史 |
| 压缩 block keys/元数据 | 每个 QSA visit，完整历史块 | 回滚跨过组边界时使污染块失效并重建 |
| PLE token/conv history | prelude 的真实 PLE 层 | token、EOS 语义与 9 行卷积历史共同恢复 |
| HC streams、core exits | token/chunk、pass 边界 | 一般为临时激活；被 probe/draft 保存时显式登记生命期 |
| draft KV/context/features | 指定 draft 与 target 身份 | 仅导入已提交 target 前缀，维护 catch-up 边界 |
| RNG、processor、stop/parser | 请求/逻辑输出位置 | 与实际发布前缀一致；draft 与 target RNG 域分离 |
| 异步 gather/event | run/session/transaction generation | 旧完成事件不能写到新请求或重用的 buffer |

“所有 HC 激活永久存下来”不是要求；要求的是任何会影响后续输出的数据都能从明确 owner、有效范围和恢复策略中找到。纯性能缓存可用不同命中顺序，语义状态必须一致。[E02] [E03]

### 6.2 扩展 StateLayout，而不另建事务系统

现有 `Component{name,bytes,rollback}` 继续作为基础，增加类型化元数据：物理层/visit/pass、kind、格式与布局、有效区间、组件自己的历史跨度、恢复方式和 generation。[E03]

当前 `check_rings` 使用一个全局 history 参数；实际 GDN、PLE、draft 和 indexer 的历史不同。改为逐组件计算：

\[
\text{ring rows}\ge H_{component}+W_{provisional},
\]

并核对真实写入算法是否还需要 alignment/guard。`W_provisional` 包含 anchor 与草稿行；不要少算 +1。对于已覆盖的 committed history，回拨指针无法恢复，必须使用更大 ring、私有 suffix 或显式备份。

所有容量、偏移和字节数采用 checked add/mul；对超大参数、负值转换和非法 head/expert 数在 host 拒绝，不让溢出绕过准入。

### 6.3 事务唯一消费边界

定义 `consumed_end=p`：target 已消费 `[0,p)`；`token_anchor` 位于 p，已输出但尚未被 target 消费。verify 输入是 `[token_anchor,d1,…,dk]`，接受 j 个 draft 后：

\[
\text{consumed_end}'=p+1+j.
\]

replacement/bonus 是下一枚尚未消费的 anchor，不能提前写入 target 状态。草稿接受数 j、消费数 j+1、本轮发布输出数与 EOS 截断必须分别记录。Loop target 要对全部 visits 使用同一个事务边界。[E03] [L02]

### 6.4 第一版设备事务采用保守恢复

1. 保存会被原地覆写的 SSM、conv、partial index block、PLE/history、processor 等边界状态；QSA 已提交长前缀保持只读。
2. 对候选在临时状态中验证；每个 query 只能读到自己的因果前缀。`StateTxn.visible()` 的事务可见范围不能代替逐 query 的 causal mask。
3. 得出接受前缀后恢复起点，只回放 anchor 与已接受 token，得到与顺序 target 一样的状态。
4. 完成必要写入与索引修复后，原子地发布新边界；新消费者等待相应完成事件。
5. sampler、输出、日志和 draft import 由提交路径单点发布，回放不能再次采样或重复输出。

首版可能比 plain 慢，其价值是可靠 reference 与故障回退。随后才研究 GDN 边界 state 选择、delta 更新、缩小快照和批量 commit。

### 6.5 QSA 压缩组是最容易漏掉的回滚点

compress=4，候选执行可能刚形成一个包含被拒绝 token 的完整块。仅把 KV 长度改短，仍可能留下错误 block key、RoPE/池化结果或有效标记。恢复必须覆盖受影响的开放块和相关派生数据，并从正确 raw key 重建。

至少覆盖：开始于组内 0/1/2/3，接受 j 停在每一种余数，chunk 恰好补满组，首个稀疏组前后，ring wrap 后拒绝，连续两轮部分接受。不同 verify 行、不同 pass 不能默认共享选择集合。为减少计算复用上一个 query 的 QSA 选块属于近似模型变更，不能放入 exact 路径。

### 6.6 失败、取消与恢复规则

事务 handle 绑定 session generation、target identity、起点与 open epoch。reset、adapter/T/profile 变化后拒绝旧 handle；重复 commit/abort、跨 session handle 必须失败。

guard 尽量在写入前检查。若已经发生无法证明可恢复的 device 写入，session 标为 poisoned，丢弃并从干净 prompt 重建同一 target；不能在污染的 state 上“回退 plain 继续”。取消、EOS、stop、工具边界只发布合法前缀，未发布 token 不进入可复用 checkpoint。

### 6.7 深度探针也会改变状态

为了观察中间 pass 的 logits 而临时执行 coda，会写 coda 的 GDN/QSA 状态。正确做法是 shadow state、完整 snapshot，或为不同固定 T 建独立 session；不能反复试跑 coda 后仅保留最后 logits。此规则同样适用于 LoopCD shadow、early-exit oracle 和 transport 诊断。[R02] [R03]

---

## 7. graph、特征、prefix 与扩展边界

### 7.1 有限 graph bucket

先给已经通过的 eager T1、T2、T3 各提供有限 shape family。GraphKey 至少含：target/semantic plan、numerics、state layout、capacity 档、chunk/verify 行数、draft contract、kernel artifact、buffer allocation generation、设备能力和 probe 模式。

动态 position/valid length 作为图输入更新，不为每个 token 建一张图。capture 内不做 host readback、synchronize、动态分配或不受支持的 callback；T58 的历史 capture 失败说明这必须有显式诊断路径。[L01]

graph pool 的占用和冷启动成本进入 MemoryPlan/Receipt。为节省几十微秒而让图池吃掉循环所需的状态余量，不能视为成功优化。

### 7.2 FeatureTapSpec 属于 draft

现有 `NextAttnInput` 与 `OutputStreamMean` 的区分保留。对 Loop 再增加：physical layer、哪个 pass/visit、HC 物化与 norm 阶段、LoopCD 前后、输出宽度、导入位置和 producer generation。[E01]

例如配置层 27 的“下一层输入”在 Loop 中可能是最后一遍 core 之后的 coda 输入，也可能被错误映射到中间遍出口。不能只对 layer id 加 1；必须解析到具体 visit 和阶段。

五路 `[seq,2048]` 与拼接 `[seq,10240]` 是草稿特征合同；Qwen4 原始四流宽度 8192 不是可直接替代的特征。先做真实特征 dump、projection/norm 对照，再测接受长度。[L02] [L03]

### 7.3 prefix 的接口先定义，跨请求复用后触发

BoundarySnapshot 定义完整状态与身份，但首轮不要求启用跨请求缓存。未来命中必须匹配 token 前缀、模型/adapter/T/精度/计划/模板、所有 visit 的 GDN/conv、QSA 数据与索引、PLE 和 draft 导入边界。

快照还须携带产生状态的数值实现指纹，包括相关 KernelPlan/artifact/build。tile、reduction、FMA 或 HC 物化次序变化可以不改变 SemanticPlan，却可能改变持久状态。首版默认只在同一 producer 实现下恢复；跨实现复用须先通过独立状态重放与后缀误差门，登记显式兼容关系。

请求级 T 不同的 prefix 默认不共享。只有证明某个前缀子图及其状态不受 T/adapter 影响时，才可在专门任务中复用该部分；不能因 prelude 权重相同就顺带复用整个 cache。

### 7.4 为后续模型预留的最小坐标

当前固定深度模型只需 `token_position、physical_layer、visit、pass、state_kind、capture_stage`。Recurloop 的横向 pass、树验证的 branch/parent、并发请求的 request id 可在对应任务出现时扩展；不要现在把所有轴都做成通用多维调度器。

可持续扩展的验收是：新增 mixer/LoopSpec/FeatureTapSpec 只需增加模型适配与 fixtures，能够复用状态、资源、回执和验证工具；不是承诺任何架构零成本接入。

---

## 8. 4090 容量规划：按全部状态和峰值决定路线

### 8.1 先修正旧预算，再谈更长上下文

台账 v183 已修正 raw indexer key、score scratch 与压缩 block key 的漏记：raw key 改为每层 `chunk+compress-1` 行的 ring，score 按 query 分组并限制共享缓冲，P0/P1 的 block key 按实际 f32 计。[L01] [E04]

v187 又要求 P1 的 HC、GDN a/b、shared_expert_gate、router 保留 BF16。相对旧“全部可量化 dense 转 Q8”的预算，仅 HC 这一项已约多 307 MiB；其他保留项也应按真实 tensor 重算。当前代码的 P1 分组规则与这条新要求尚未完全同步。以下数字只能用于说明约束，不能作为新 profile 的准入回执。[L01] [L03] [E04]

| 旧 v183 源码账本场景，chunk=1024 | 原余量，MiB | 按 v187 仅加回约307 MiB HC 的粗修正 | 解释 |
|---|---:|---:|---|
| P0，32K | 290.7 | 不受此项影响 | 余量很窄；仍是理论账本，需实际峰值 |
| P1，128K | 299.5 | 约 −7.5 | 旧“128K 可以装下”的结论失效；先减 chunk/工作区并重算 |
| P2 FP8，200K | 957.2 | 约 650.2 | T1 候选可能有空间，但尺度元数据与真实实现仍需验收 |
| P2 NVFP4，200K | 1832.3 | 约 1525.3 | T1 估算，不是 T3/draft/graph 的预算 |

这些 headroom 已扣原账本的 512 MiB context reserve 与 1 GiB free margin，不要又把它们重复扣一遍，也不能把剩余量全部当作可自由使用的实测空间。未测 workspace、allocator、模块、图池和临时 buffer 的差额仍需校核。[E04]

### 8.2 独立 pass 状态的可复算公式

令 C 为 token capacity，T 为固定循环深度：

\[
N_Q=10+4(T-1),\qquad N_G=30+12(T-1).
\]

每个 QSA slot 每 token 的 K/V 合计 1024 个数值，因此：

\[
M_{KV}=N_Q\,C\,1024\,b_{KV}+M_{extra\ scales/metadata}.
\]

f16 的 `b=2`；纯 FP8 payload 的 `b=1`，若采用额外 scale 必须另记；当前预算中的 NVFP4 为每16值一个 E4M3 scale，`b=1/2+1/16=9/16`，已经计入该 scale，不能再按纯4bit的1/2估算。[E04]

每个 GDN slot 的 f32 SSM：

\[
32\times128\times128\times4=2\ \text{MiB}.
\]

每增加一遍 core，SSM 增 24 MiB；另加 12 层 conv 尾部约 1.125 MiB。T3 比 T1 的固定 GDN+conv 增量约 50.25 MiB。[E06] [E02]

压缩 index key 必须另计：

\[
M_{index}=N_Q\left\lceil\frac C4\right\rceil128\,b_{index}.
\]

raw ring 是每 slot 的 `(chunk+3)×128×4` 字节，score scratch 可在顺序执行的 visits 之间复用；不要错误地把同一个共享 score 缓冲乘以所有 pass，也不要反过来遗漏每个 slot 的持久 raw/block state。

### 8.3 T3 的增量不是 sidecar 大小

| 场景 | 相对 T1 多出的主 KV | 额外压缩 index key | 固定 GDN/conv 增量 | 尚未包含 |
|---|---:|---:|---:|---|
| 32K，f16 KV、f32 index | 512 MiB | 32 MiB | 约50.25 MiB | adapter、raw rings、depth_anchor/exit、graph、txn、draft |
| 128K，f16 KV、f32 index | 2048 MiB | 128 MiB | 约50.25 MiB | 同上 |
| 200K=204800，FP8 KV、FP8 index | 1600 MiB payload | 50 MiB | 约50.25 MiB | FP8额外scales及同上各项 |
| 200K=204800，NVFP4 KV、FP8 index | 900 MiB，含每16值scale | 50 MiB | 约50.25 MiB | 同上，但该项scale已计入 |

这是按发布几何和独立状态推算，未测 GPU。结论很直接：P0 32K 的旧余量不支持直接增加 T3；P1 128K 更不支持；P2 FP8 200K 的粗修正余量也不足以覆盖 T3 的主 KV 增量。

P2 NVFP4 200K 扣 T3 KV/index/GDN 后，粗余量约 525 MiB，再扣 sidecar、raw rings 和新增 activation workspace 后可能只剩约半 GiB或更少。它只是值得进一步核算的候选，无法据此承诺 T3+200K+draft+graph 同时成立。indexer FP8、NVFP4 KV 本身尚需各自的正确性和长文质量门。

### 8.4 额外工作区必须按生命期计峰值

以 f32 四流 hidden 为例，一个 token 为 8192×4 B=32 KiB；chunk1024 的一个完整 anchor/exit buffer 就是32 MiB。entry concat、多个 projection delta、HC 临时量和 trace 若无节制保留，会很快抵消量化省下的空间。

MemoryPlan 区分五个阶段：

1. **装载峰值：** source mmap/host staging、反量化/重排临时区、上传旧/新双份、非专家转换。
2. **prefill 峰值：** chunk、所有持久 pass 状态、PLE行 gather、head score 分块、投影工作区。
3. **plain decode 峰值：** 常驻状态、每步 scratch、采样及固定图池。
4. **spec verify 峰值：** draft weights/state、双 lane、特征暂存、provisional 行、GDN snapshot、replay 与 graph。
5. **训练峰值：** 冻结权重驻留/按需搬运、激活/重算、梯度、优化器和导出临时区。

共享只发生在生命期不重叠且 event 已完成的 buffer。memory-plan 中每项标记 `exact_count / estimate / measured_peak`，并输出实测峰值与账本差；不能把算术完整称为峰值精确。

### 8.5 主存、磁盘与 PLE

现有 PLE FP8 主表约 20.48 GB，另有 host embedding；64 GB 主存不能支持不受限制的全模型解量化、完整 teacher hidden、多个外部引擎和训练转换同时驻留。[L03]

使用有界 shard/range 读取、按需专家反量化、短序列参考、可重建的输入与抽样 trace。每阶段记录 host RSS、pinned bytes、page/cache 策略和临时磁盘上限。磁盘历史空闲数不能代替当时现场库存。

容量处理顺序：消除重复权重/无用 scratch → 减 chunk/限制图池 → 通过质量门的 P1 → 单独验证 KV/indexer 低位 → 必要时受控 offload。不要用静默专家 offload 把“全专家驻留”性能结果混在一起。

### 8.6 首轮上下文选择

忠实 Loop 先在 P0 可容纳的 2K/4K/8K 做闭环，并至少有超过2051位置的真实稀疏 QSA。随后按已通过档位推进 16K/32K，再评估64K/128K/200K；未通过的档位不进入能力表。

T1、T2、T3、不同 draft 各有最大已验证容量。不能将一个最高数字作为整个引擎的统一上下文上限。

---

## 9. 优化 Qwen4 与 Loop Qwen4 的实际顺序

### 9.1 profile 先回答哪里值得动

在同一冻结身份下，分别测 decode1、verify短块、prefill中块/大块，按2K/8K/32K及实际可用长档分桶。固定 token 数性能与真实任务自由生成分开。

至少拆出：host embedding/PLE gather、HC mix/inject、GDN投影/递推/输出、QSA indexer/选块/读取/attention、MoE router/gate-up/down/combine、head/sampling、draft/import、snapshot/replay/commit、主机等待与 graph。Loop 增加 per-pass 与 entry/mixer 开销。

用 Amdahl 上界筛掉低价值项目：热点份额 f、局部加速 s 时，理想总加速为 `1 / ((1-f)+f/s)`，还需扣新增同步/工作区/拷贝成本。数值是推算，不是端到端实测。

当前 P0 的定位是参考路径，SM89 的 GDN 因共享内存上限采用 recurrent fallback，不能把它的初版速度当作优化后 Qwen4 的性能上限。[E02] [L01]

### 9.2 性能候选顺序

| 优先段 | 候选 | 不变的合同 | 需要单列的新数值/资源问题 |
|---|---|---|---|
| 先完成可用容量 | P1 非敏感投影 Q8，HC/a/b/router/shared gate BF16 | target拓扑、PLE/QSA规则、固定T | 权重量化质量、真实新增/减少字节 |
| prefill 热点 | GDN小tile chunk/WY；QSA indexer打分/选块/reader | 因果可见性、每pass状态、选块语义 | bf16x3、TC舍入、近同分排序单独验收 |
| decode/verify 热点 | 小M GEMV/GEMM选择、HC局部融合、MoE共享输入/量化 | 精确路由与expert256身份 | register spill、padding与workspace |
| 循环特有成本 | source RMS统计、各mixer预投影、entry/mixer局部融合、HC延迟物化 | 参考数学、每模块norm、边界时点 | 乘加/舍入次序；额外delta缓存 |
| runtime固定成本 | 有限CUDA graph、减少小同步、受控host预取 | generation与错误恢复 | 图池、冷启动和CPU墙钟 |
| 需要更长容量时 | FP8/NVFP4 KV，独立indexer低位 | 新profile明确身份 | 长序列漂移、选块变化、scale开销 |

不要求把表中所有项目完成后才做 Loop。固定 Loop 正确性与 profile/CPU 候选可并行准备，GPU 按窗口串行验证。

### 9.3 QSA：选择器和 attention 分开优化

QSA 被选中的 value attention 有预算上限，但 indexer 对历史压缩 keys 的扫描仍随 context 增长。因此长文性能不能概括为“QSA 恒定成本”。[E02] [P01]

v187 候选包括 tensor-core indexer 打分、两遍11位 radix top512、8个 query 头共享 K/V 的 reader。先逐段测实际份额，保留正确的 causal mask、尾部、block RoPE、稳定排序/同分规则和每行选块。优化 score 的物化方式若省32MiB scratch，应同时测 reducer/register 压力，不能只计算节省显存。[L01] [L03]

从 LCP 借鉴 tile 到达即消费、减少布局中间量和受控同步，将 selected KV load/dequant/attention 接近；LCP 原方案针对多 B200 NVLink 与 FlashAttention-4，不作为单4090移植任务或收益承诺。[P02]

CPU Pass-Q、VMM/host KV tiering仅在已证明PCIe/显存成为瓶颈后研究。tqLLM的VMM host页直读与显式异步gather是不同方案，必须分别定义页生命周期、地址稳定性与p95延迟。[P01]

### 9.4 GDN：先保留状态，再优化提交

前向 chunk算法、decode recurrence和speculative commit是三个不同热点。先确保同一算子语义及SSM/conv末态一致，再选择SM89能容纳的tile/寄存器/共享内存布局。

GDN状态低位、bf16x3状态更新、减少回放或近似状态合并都是独立候选。浮点状态长期演化不能只凭一轮局部误差通过；需要跨token和pass的后缀对照。Basalt等项目的“直接写GDN状态”往往有具体的 guaranteed-kept 行前提，不能扩大成所有verify无需rollback。

### 9.5 HC 与跨 pass 投影的复用边界

同一个 previous_exit 供多个mixer使用时，可以共享其源RMS统计；每个mixer的学习norm权重不同，因此必须分别投影。将norm affine折入A属于可研究的离线转换，但需要保留原参数、转换hash和数值对照。[R01]

预计算 `B_i A_i N_i(s)` 可能节省等待，也可能增加chunk级delta驻留。按源出口产生→投影→注入→释放的生命期做计划。destination RMS只在当前x可用时计算，不能拿上一层/上一pass的RMS替代。

延迟HC优化先以原始参考路径单独复现。mixer、core出口、coda入口、draft tap和probe都是潜在物化边界；融合不能跨过尚未保存的语义观察点。[R02] [R03]

### 9.6 SM89 的约束进入 dispatch

Ada单block共享内存上限99KiB（101376B），实际设备属性与opt-in必须检查。候选记录SM要求、动态共享内存、寄存器、spill、对齐、shape、graph能力与fallback。[P10]

Hopper的TMA/WGMMA、Blackwell的TMEM/原生FP4、cluster/DSMEM路径不作为4090可用实现。Basalt源码中某些HC fused路径显式要求特定架构，作者5090/5080结果不能直接搬运。

QiMeng可借鉴“语义指令、调度骨架、reference、逐候选验证”的流程。先在2—3个真实热点上建立局部融合，证明端到端收益；再决定是否扩大persistent范围。不要假设core全部权重能留在片上，也不要把减少kernel launch数直接等同加速。[P04]

### 9.7 性能采用门建议

以下仅用于新任务，执行前冻结，不覆盖当前Q4/K22合同：

- 至少5轮交错基线/候选计时，固定输出token；预注册独立 run/pair、聚合量、配对改善估计量和95%区间方法。若采用中位时间改善门，区间也必须针对该估计量。请求/token重采样只作补充，或保留run/request层级，不能把同一run内数千token当数千次独立实验。
- 首轮默认采用目标：目标负载端到端中位时间改善≥3%，改善区间下界>0；关键p95退化不超过预注册限额（建议5%）。不满足则保留为实验实现。
- 容量导向优化可在速度持平时采用，但必须实际增加一个目标所需的可用档位、或释放达到冻结目标的峰值空间，同时满足质量和延迟门。
- 真实任务时间包括prefill、生成、draft、commit/replay、工具与重试；结果变化造成生成长度不同，另报固定工作量与完整任务两种比较。
- 不同任务可使用不同合格profile。只有微基准胜出或接受率提高而墙钟更差，判NO_BENEFIT。

最低5轮不保证CI或p95已稳定。p95须明确指TTFT、逐token ITL还是任务延迟，记录样本量和相关性处理；证据不足时采用结论为INCONCLUSIVE，台账保持NOT_RUN/RUNNING或按原因BLOCKED，不能造一个新PASS。筛选候选后的确认使用独立新计时批次，避免选出赢家后仍沿用筛选样本的乐观区间。

---

## 10. 推测解码：与固定 Loop target 组合

### 10.1 延续 Q4-11—14，先解决目标与草稿边界

现有DFlash2与Inkling的权重/工作区/四tap等绑定需要解除，但初版可以新增Qwen4 target view和对应draft实例，不要求同时迁移稳定的Inkling路径。两个调用者都明确后再提取公共projection、ring和selector，避免“大改通用后端”成为M2前置。[L02] [E01]

`DraftTargetView` 最少包含：词表和特殊token、head/embedding视图、FeatureTapSpec、有效位置、proposal能力、verify与StateTxn接口。不能假定DSpark、DFlash2、MTP在每个target上都可用。

### 10.2 tap 的证据等级

目前公开实现存在输出四流均值与下一层attention输入两种取法。Tandem使用前者报告了接受长度；Strata与Basalt提供了后者的实现/实验依据。证据应分为三层：[L03] [B01] [B02]

1. **代码事实：** 某固定实现确实取到了哪个张量。
2. **本checkpoint的经验可用性：** 同资产、同构建的A/B下，哪种特征的接受长度和净收益更好。
3. **训练语义确证：** 匹配训练/导出/capture代码，或有独立feature dump证明同一checkpoint使用该定义。

第二层足以指导实验proposal选择，但不能单独推出第三层。新的Basalt证据提升了NextAttnInput的排查优先级，不删除另一候选、不改当前M1验收。

Q4-11保存五路特征、concat、draft fc/norm与第一轮proposal。两种都差时先查anchor布局、位置、mask、norm和导入边界，不直接开始训练新draft。未确证训练语义时，能力表可标“实验proposal，target验证已过”，不能写“原版drafter忠实复现”。

### 10.3 正确性绑定到当前目标

Loop T3的target就是该固定T3、adapter、numerics、sampler下的模型。draft可以不够准确，但verify必须使用它，并恢复全部状态。不能用T1 logits替T3验证，也不能把输出与stock Qwen4一致作为Loop正确性标准。

顺序：T1完整事务→T1 greedy DFlash2→固定Loop无draft→Loop事务→同draft迁移→需要时draft适配。原始Qwen4草稿在Loop特征上接受率可能降低，这首先是proposal效率问题；target验证和状态正确时，不自动意味着输出正确性失败。

### 10.4 greedy、耦合采样与标准拒绝采样分开

- **greedy**：逐位置target argmax决定接受和replacement/bonus；与同target的顺序贪心严格核对，近同分数值情况按冻结合同说明。
- **目标耦合采样**：固定逻辑输出位置的target RNG域，processor使用该行候选前缀；与相同耦合plain序列比较。
- **标准拒绝采样**：从实际q采样并保存q，按target完整p与正确残差分布修正；分布正确不要求与另一RNG消费方式逐token相同。

截断词表或top16 proposal可以定义合法q（支持集外为0），前提是实际从这个q采样、记录概率，并正确计算残差。不能只保存若干未归一化selector分数或只对候选词算target softmax，就声称分布保持。[L03] [P11]

C1K、Chance Window等继承为候选，不能自动复用Inkling的阈值和PASS。停止、grammar、重复惩罚、tool约束也必须逐行应用，不能整批共用round起点历史。

### 10.5 扩展已有 Policy，补真实缺口

当前`dspark::Policy`已有逐位置接受率、衰减、实测round耗时、Burst和Chance Window，k下界仍至少1。新增重点是plain候选、受截断观测、恢复状态与场景成本，不重写一套CurveK控制器。[E07] [P03]

固定target身份后选择k：

\[
k^*=\arg\max_k\frac{1+\sum_{j=1}^{k}P(A\ge j)}{E[C(k,L,T,\text{profile},\text{draft})]}.
\]

成本包含draft生成、verify、snapshot、replay、commit、context导入、主机等待、切图和恢复。DFlash一次生成block8但只验证较短前缀时，draft成本不一定随k同比减少。

维护`Plain → Probe/Resync → Speculate`的状态机及cooldown/hysteresis。plain期间draft如果不持续更新，重新启用前必须补齐合法context；恢复成本记入策略。

全接受仅说明未截断接受深度`Z≥k`。CurveK将某些全接受样本更新为k+1是探索启发式，不能把未测试位置当作一次真实成功。日志分开记录`tested_k、accepted_prefix、censored、probe`，统计与探索决策分离。[P03]

### 10.6 R/T 与 k 分层决策

请求开始时的T选择改变目标能力与成本；固定T内部的k选择只改变验证效率。第一版先固定T，再调k。后续请求级路由可选择已验收T1/T2/T3；不要把每轮T和k同时扔进一个吞吐优化器，忽略目标分布变化和历史状态债务。

成本表身份含target/adapter/numerics/T、context bucket、draft backend与生成长度、verify长度、graph及kernel版本；继承既有T21的binary、GPU/driver/toolchain、功耗与频率策略、资产和布局身份。placement/expert-cache/reserve/offload/prefill-chunk策略有独立指纹，实际resident hit、restore状态和并发负载作为分桶或观测项。缺项或关键条件失配回退plain，不能套用旧模型的成本比0.08。

### 10.7 MTP、草稿量化和词表裁剪

MTP在DFlash2之外提供另一proposal，但要单独核对其HC、GDN/QSA/indexer、prompt/catch-up、hidden输入和额外显存。初期不同时驻留两种完整drafter；先离线比较再决定驻留和切换策略。

草稿量化和40K类词表裁剪只改变proposal，可能释放显存；不能改变target全词表验证。先Q8、再按SM89成本评估FP4解包/融合，分别记录draft权重、projection、双lane、ring、scratch和allocator峰值。[P01] [B03]

量化实验分两步：先匹配placement与reserve，隔离proposal误差和计算成本；再单独开放节省空间带来的expert-cache、context或parking变化，评价容量与系统净收益。gross权重节省、实际net驻留节省和阶段peak必须分别验收。Basalt #1341的双lane planner漏计尚未修复，不能照抄其容量函数作为本机oracle。

词表集合大小由覆盖/接受率/速度决定，40,960不是固定最优值。中文、代码、数字、JSON、特殊token和工具名都要覆盖；proposal分布身份包含vocab_map hash。

### 10.8 多会话 commit 后置

Basalt的`commit_window()`提供跨session集中FC/norm/KV projection再分发ring的思路，以及作者多会话ABBA报告。当前主线是单请求，先优化一个session内部的正确提交；只有QX-10明确需要多请求时，才引入batch context commit、ragged边界和公平性。[B04]

---

## 11. 自有 Loop Qwen4：训练、蒸馏与改造路线

### 11.1 原版复现与自有训练分开立结论

原版adapter在自己的量化后端上有三种可能：工程失配、迁移质量不成立、迁移成立但成本不合适。先定位属于哪一种，再决定训练。

自有训练的直接目标应选一个：提高T2/T3任务修复率、降低给定质量的所需深度、改善部署量化下的通道稳定性、或将Loop teacher能力蒸馏到T1。不要一开始同时训练通道、共享缓存、动态退出、KV4和新draft。

### 11.2 训练资源 pilot 是独立硬门

冻结35B底座、只训练约23MB通道，不意味着只额外占23MB。梯度仍需穿过后续core/coda，产生激活保存、重计算和冻结权重乘法反向；P0推理本来就接近容量边界。[R01] [R05]

先用与发布语义一致的tiny模型关闭forward/gradient问题，再做真实几何的短序列单步pilot：

- 从32/64/128等短长度逐级，batch1、gradient accumulation；T2先于T3。
- 记录各阶段device峰值、host RSS、step时间、重计算、搬运和梯度有限性。
- 验证CPU/独立autograd参考与部署算子数学，尤其RMS reference detach、gate及norm约定。
- 冻结权重反向不支持时使用受控参考/按需反量化方案，不伪装已有推理CUDA自动可训练。
- cache prelude anchor只能削减prelude，不能消除core/coda反向。

本机资源门失败，训练分支BLOCKED，继续推理与算子优化；不默认申请云卡、下载全BF16或改生产环境。若以后确需外部训练资源，再以已测的峰值和预算给出具体选择。

### 11.3 Phase A：先训练开放通道

clean Phase A从已核验layer LoRA B全零的状态开始，冻结base并让layer LoRA保持为零，只训练entry/mixer的gate、norm和低秩投影。若使用非零LoRA warm-start，另设实验身份并保留same-LoRA T1控制，不归入零LoRA Phase A。使用小型公开或自建、可确定评分的数据，观察有效注入RMS比例、gate饱和、每模块梯度、任务修复/破坏、按pass差分、retention与输出长度。

初始化、学习率和步数从tiny及短pilot确定，不复制Flash-Next的层号和学习率当保证。gate绝对值增大不是成功指标，通道被使用也不代表跨pass信息改善了答案。

当gate为零时，通过该乘法通道的A/B初始梯度仍为零；增大B初始化主要影响gate打开的信号尺度，不能声称所有投影step0就有有效梯度。训练工具应分别报告gate与projection的梯度可达性。[R01] [R05]

### 11.4 Phase B：只有明确瓶颈才增加 LoRA

Phase A若有稳定信号但能力受限，再选择少量core/early-coda投影，冻结最终读出作为一个可比较的变体。core/coda/router LoRA分开登记，新增参数与训练预算必须有matched对照。

导出器输出canonical adapter manifest、全部有效配置、tensor hashes和zero统计。Rust导入后在相同fixed prefixes上与训练前向比较entry/mixer、每pass出口及logits；这个回环通过后才做最终任务确认。

### 11.5 证明“循环有用”的最小对照

| 对照 | 回答的问题 |
|---|---|
| stock T1 | 原始基线 |
| matched T1 LoRA/低秩支路 | 同等训练资源的单遍适配能否解释收益 |
| 同adapter的单遍same-LoRA `control_t1` | 是否存在不依赖多遍的适配捷径；记录实际LoRA条件槽 |
| 固定T的`anchor_only`/通道关闭 | 相同声明深度下的干预效果；记录实际执行次数、条件槽与成本，不假定等价于单遍 |
| 正常T2/T3 | 循环配置的总体结果 |
| entry-only、mixer-only、逐mixer屏蔽 | 哪条通道在起作用 |
| matched anchor-only训练 | 低秩/self-scaling/anchor条件能否解释收益 |
| state错配/shuffle诊断 | 对真实前态内容是否敏感；仅作干预压力测试 |

v4的`anchor_only`直接返回bare anchor并跳过mixer，改变的不只是“前态清零”。因此正常与该消融的差不能简单归因为全部跨pass信息收益；shuffle又可能制造分布外输入，不能代替matched训练控制。[R01]

至少报告训练问题数、监督输出token、optimizer updates、总GPU时间、可估算计算量、seed和初始化。问题/更新匹配与token/计算匹配可以分两组实验，不能因无法同时相等就省略其中差异。

### 11.6 LPW 接回 Qwen4 的两个出口

LPW07已经支持深教师轨迹影响学生，但其主评估是R3；尚需保留能力与部署门。此结果作为研究先验，不复用其确认题。[L01]

在全新数据上按资源先screen后扩展2×2：

| teacher | student T1 | student Loop |
|---|---|---|
| stock Qwen4 | 自蒸馏/普通教师控制 | 循环学生对普通轨迹的反应 |
| 合格Loop Qwen4 | 深教师能力压缩与任务时间收益 | 保留循环结构的训练收益 |

T1蒸馏出口回答“能否把一部分深计算能力搬到单遍”；Loop学生出口回答“能否用更合适的轨迹让循环更有效”。两者分别设retention、时间和质量门，不把其中一个成功解释为另一个也成功。

教师输出长度/正确率/格式和训练token不同需如实登记。若更多token或更好的数据筛选解释了收益，应按该机制报告，不强行称为循环结构因果增益。

### 11.7 自有训练的继续与停止

新screen用开发集探索，最终确认集在选完配置后一次性使用；至少3个seed，按任务/模板聚类bootstrap，逐族报告修复与破坏。新采用门建议见第14章。

若仅训练loss改善、独立任务无增益，停止该训练变体；若同参数单遍控制等好且更省时，保留单遍出口；若提升来自一类任务，形成请求级候选而不是全局默认。

---

## 12. Loop Dynamics、LoopCD、状态共享与双轴研究

### 12.1 只读探针先于策略

只读`LoopDynamics`记录抽样位置的stream RMS、归一update、相邻update cosine、二阶差分、mixer注入比、QSA集合差、router top-k重合、coda读出与答案margin。正常运行用设备端摘要和有界buffer；少量诊断保存向量，计时关闭probe。

hidden cosine接近不是正确性、收敛或可安全退出的证明。QSA/MoE离散选择会改变后续轨迹，局部平滑误差不能覆盖所有路径。先把每个信号与任务修复/破坏关联，再以独立数据检验是否有预测价值。

### 12.2 LoopCD 与早退是不同实验

LoopCD在完整pass之后做 `s_final + omega*(s_final-s_ref)`，按配置再RMS-match，然后执行coda。它没有省去已经完成的core计算。[R01]

T58研究的是用较浅表示近似更深目标；其正omega失败和负增量相关性不能直接否定另一个模型上的post-full-depth质量修正，也不能给新LoopCD背书。先在Qwen4固定T、CD=0建立基线，再在dev冻结少量omega、ref和RMS组合，最后只确认选中的候选。[L01]

正向外推、负向阻尼、读出校正分别报告。只改善teacher-forced NLL而自由生成/工具任务恶化，不能采用。

### 12.3 表征对齐从读出诊断开始

LoopExp的公开代码针对小型视觉分类模型，在最终norm后的CLS空间拟合无标签映射，并非对Qwen4内部core状态的直接方案。可借鉴的是train拟合/dev选择/test评价和目标空间明确，而非附件准确率或一个通用“无标签校正按钮”。[P06]

候选顺序：mean-only→逐通道affine→低秩residual→per-stream block diagonal→必要时全矩阵。4×2048平坦空间的BF16全矩阵为128MiB，四个2048²块为32MiB，rank128的双矩阵约4MiB，均未含拟合和workspace。这些是预算推算。

拟合paired features不使用test标签；同时检查校正是否抹掉更深计算新解决的题。改善feature MSE不足以证明能力提高。若映射插入会影响后续KV/GDN状态，应从离线readout实验升级为新的闭环模型合同。

### 12.4 深度策略：请求级优先

先比较固定T1/T2/T3在任务族上的互补性与成本，用请求开始时可得的特征做路由。报告oracle上界与实际路由，不把测试集事后最优T当成可部署策略。

token级early exit必须额外解决horizon条件、未执行pass历史、coda probe副作用和升级重放。Two-Scale类二阶信号需要足够的连续更新；默认仅三轮时可能来不及在最后一轮前形成稳健停止依据。不得为增加信号把depth_anchor随意冒充一次core输出。[P07] [R01]

只在teacher forcing上模拟退出是诊断上界。最终采用必须是真实闭环：真的少执行、真的不写相应state、持续生成后续token，并计入恢复/补算成本。

### 12.5 跨 pass 状态共享最后研究

R17 A1结果已表明“浅层状态直接复制到深层”可能明显改变分布。Qwen4先保持独立GDN/QSA/indexer，再考虑训练后的近窗共享、选择性保留、低秩修复或历史补全。[L01] [L05]

每个候选说明共享的是K/V、indexer、GDN SSM还是conv，时间窗口如何定义，prefill与decode是否一致；不允许一个`shared_cache=true`掩盖多个近似。

需要专门训练时先tiny/短序列，匹配独立状态与同容量无状态控制，最终按质量/任务时间/显存共同判断。训练兼容性失败不通过放松fidelity门“修复”。

### 12.6 Recurloop 的正确借鉴范围

Recurloop的Parallel KV依赖当前token的某横向pass读取前一token另一pass的反馈，因此同token的一部分pass可内部batch。Looped-Qwen4额外depth pass依赖当前token上一pass出口，不能直接套用该并行方法。[P05]

可先吸收visit状态坐标、小M权重复用、边界融合和带随机状态的重放合同。完整二维feedback属于新模型训练实验，放在主线成熟后的113M级reference旁路；prefill与spec block仍有依赖，不能把token×pass全展成独立batch。400M/1.3B与130B训练数据不构成当前前置。

---

## 13. 可持续验证与自动优化体系

### 13.1 先复用已有工具链

继续使用XM、T63的plan/run/verify/replay与现有差分/配对统计；`obs`写统一回执，模型后端输出必要证据。新增`lq_*`配方和合同schema，不新建权威实验数据库或自动排队服务。[L06] [L07]

每个候选包包含：假设、代码/资产/编译物身份、适用shape、reference、阈值、负控、完整样本清单、原始回执、失败案例、资源变化、结论和回退开关。缺项直接拒收，不靠人工摘要补PASS。

### 13.2 KernelContract 是自动优化的入口

每个kernel记录数学对象、输入/输出布局、别名、写入范围、状态effects、SM/指令要求、shared/register预算、graph条件、数值等级、guard和fallback、source/PTX/cubin/fatbin/toolchain身份。

自动候选只改实现或可枚举调度参数，不能改reference、阈值、holdout、输入或评分器。修改合同属于单独任务，不能与候选一起生成“更快且PASS”。

guard在不可逆写前检查；失败后从干净输入/状态调用reference。新artifact或前置条件变更使旧证明/性能证据失效。PTX验证也不能被表述为最终SASS、驱动JIT和硬件全部已证明。

### 13.3 形式化验证采用分层范围

| 层 | 当前优先工具/方法 | 证明或检查范围 |
|---|---|---|
| 离散模型不变量 | Q4-LN，Lean core/omega或小型穷举 | visit/state唯一性、QSA可见集、ring范围、hash边界、消费边界、字节区间 |
| 数学与数值 | 独立CPU/f64、小形状精确参考 | norm/gate/量化数学、算子和adapter对应关系 |
| 实际GPU路径 | 差分、故障注入、Compute Sanitizer | 执行过的shape/路径，内存/同步/初始化诊断 |
| PTX局部形式后端 | TensorLean/LKV可行性PoC | 明确支持的指令、shape、host前提和证明物 |
| 模型与任务 | 固定前缀、状态回放、冻结任务 | 数值保真、能力保留、任务成功与端到端成本 |

TensorLean公开仓库主要提供PTX语义、规格与导出证明，不能预设任意自有SM89 CUDA输入即可得到完整证明。LKV公开README对Blackwell、case-file覆盖、CUDA adapter与其内部环境有明确限制。两者先用一个小例子确认可用边界，不阻塞M1或Loop复现。[P08] [P09]

原Q4-LN继续固定Lean core版本与SHA256，不装Mathlib，在非计时CPU窗口验证原L1—L6（QSA可见集、indexer块/回滚、PLE历史环、PLE哈希、StateTxn消费、MemoryPlan字节区间），每个定理保留一个必须失败的变异。外部PTX工具若需其他依赖，放独立PoC环境，不改这份冻结合同。[L01]

Tacit原文本轮未能完整读取；只将附件提供的“固定语义、可执行前置条件、guard/fallback、机器码绑定”作为设计启发，不使用其性能数字或假设有可直接接入的CUDA工具链。

### 13.4 从人工候选到有限自动搜索

先让两个手写候选完整经过同一流程，再开放自动搜索：静态资源/CPU筛选→小shape GPU差分与必要sanitizer→少数候选整层/状态→固定工作量性能→任务采用。

首轮建议每热点≤8个候选、最多2个进入端到端确认；预注册编译CPU时间、GPU预算和磁盘上限。失败候选保存原因和hash，避免重复生成。两轮无端到端净收益停止该热点，不扩成通用编译器项目。

### 13.5 哪些能力现在就值得建设

现在值得准备：规范化manifest、typed状态描述、可执行guard、负控目录、shape/profile能力表、实际命中trace、回执版本兼容、oracle的只读身份。

之后触发：PTX重写、全模型Megakernel、多卡通信、异构Pass-Q、跨请求paging。它们要由实际瓶颈或使用需求进入，不按论文热度排序。

---

## 14. 统一验收：正确性、能力与成本分别结论

### 14.1 保留原 S/Q/K/X 误差分解

| 维度 | 本方案中的对照 | 不能混入的差异 |
|---|---|---|
| S：结构 | 独立公式与固定 Loop forward；gate/norm/mixer/remaining/可见集 | 不同 checkpoint、不同通道定义 |
| Q：表示 | 同一数学执行下 BF16/FP8/NVFP4、KV/indexer 各格式 | kernel packing 错误、状态恢复错误 |
| K：实现 | 同一实际量化字节的慢参考与自有 CUDA | 换了量化参数却仍称实现误差 |
| X：执行 | 同一 target 的 step/chunk/verify/graph/reset | T、adapter、采样语义发生变化 |

沿用原计划的分解，不用单个最终 KL 同时解释四类变化。[L02] 再按完成范围标记证据层：V0 资产/结构，V1 数学/导入，V2 单算子/单层，V3 完整状态执行，V4 模型质量，V5 真实工作流。V2 PASS 不能替代 V3；V3 保真也不能证明 V4 有提升。形式 proof、差分与任务成绩分别附在对应层，不能互相代替。

### 14.2 新 Loop fidelity 门的形成方式

当前 Q4-08—10 的冻结阈值完全沿用。新增 Loop 门按下列顺序形成，不事后放宽。

1. **离散合同精确。** layer/visit/pass/state 映射、token/position、条件槽、quant axis、选块可见范围、commit 数、ring 代际、tensor spans 必须精确。
2. **纯接线 T1 精确回归。** 同一算术、同一 binary 内旧/新执行器、adapter bypass 的输出与状态应逐位相同。若编译或算术顺序必须改变，拆成独立 K/X 任务，不能借 Loop 容差通过。
3. **浮点门校准。** 在独立开发 fixtures 上测 reference 重复波动、序列/chunk差异和预期 dtype 误差；预先冻结 max absolute、normalized-L2、logit/NLL 等必要门。只比较最终 token 一致无法定位细小但累积的状态误差。
4. **检测力负控。** wrong-rem、共用 pass state、错误 raw/folded gate、漏 mixer、错 norm、partial-block 未恢复等负控至少各有一项必失败。门宽到负控也能通过时，不能验收。
5. **完整模型验证。** 从短 prompt/decode 到能真实触发稀疏选择的长度，再到目标容量；跨 chunk、reset、后缀和图模式检查。通过的是明确的 T/profile/context 范围。

若只能获得不同精度的外部 reference，V3 的实现保真依据来自同资产的独立参考，跨精度质量差异单列为 Q/V4；回执明确外部运行条件缺口。不得将“作者 H100 分数接近”用作本机状态正确性的证明。

### 14.3 事务与首 token 的必测矩阵

最小矩阵由边界驱动，不铺开所有参数的笛卡尔积。

| 维度 | 必需覆盖 |
|---|---|
| 接受位置 | 小 k 穷举 j=0…k；实际 block 长度覆盖全拒、首/中/末拒绝、全接受、bonus |
| 因果边界 | prefill 首尾、第一轮生成、QSA 压缩块内/边界、raw ring wrap、context 接近容量 |
| 持久状态 | 每个 pass 的 GDN/conv、KV/indexer、PLE、draft ring/context、逻辑 consumed、sampler/processor |
| 连续性 | 拒绝后至少两轮继续生成；reset 后重放；fresh session 对照；中断后重建 |
| 错误路径 | 空/越界/溢出 span、错误 generation、shape/profile不支持、capture拒绝、取消/EOS/stop |
| 目标变化 | adapter、T、profile 或快照producer不匹配必须拒绝或完整重建 |

对首 token 分歧，依次保存 prefill 最终 logits、首输出决定、待消费 anchor、第一份 draft、verify 第0行、processor/RNG 域及每类状态摘要。不要先按“proposal有误差”解释：合法 proposal 改动在正确 target verifier 下不应自行改变 greedy 目标。Basalt #1379 的未决案例用于增加这条回归，不作为已知根因。[B06]

### 14.4 质量数据分层与留出隔离

建立四套带 hash 的数据：训练集、数值/量化校准集、开发选择集、最终确认集。按题源、模板族和代码仓库分组去重；记录教师生成及人工修改的来源。任何曾用于挑选深度、omega、量化参数、checkpoint、prompt 或退出阈值的数据都不能再当首次确认集。

建议首批覆盖以下任务，而非先追求总题数：

- 数学/逻辑：可执行或精确匹配的答案，区分正确→错误与错误→正确。
- Python/Java 代码：固定环境、测试及超时；编译失败、工具失败计入失败，不能只统计可评分样本。
- 中文与一般保留能力：知识问答、指令遵循、摘要和格式；避免只保留训练任务同分布题。
- JSON/工具：schema、参数正确、停止边界、恢复及完整任务完成率。
- 长文：固定字节任务和按 token 标注的容量测试，检索、多跳及自然文档；自然语料 NLL/bpb 与任务分数分别报告。
- 实际工作流：少量可复现的仓库问题/agent trace，记录工具次数、重试、生成长度和总完成时间。

LPW07 的768题确认集继续封存，不用于上述任何新选择过程。XM 的统一字节/bpb、正确性及计时工具可以复用，数据身份与结论不能移植。[L01] [L06]

### 14.5 新自有模型的质量采用建议

先用开发 pilot 估计方差与所需样本，再冻结主指标、预注册子组和等效/非劣界。以下是**起始建议**，不是已经具备统计功效的现成门：

- 主目标任务：绝对正确率改善目标≥2个百分点，配对95%区间下界>0；同时报告修复数、破坏数和净差。
- 保留任务：建议预注册−1个百分点的非劣界，并要求区间下界不越界；样本不足以证明时结论是未定，不能写“未显著下降所以保留”。
- 长文/工具的关键子组单独设不能退化的合同；平均分不能掩盖某一核心能力崩溃。
- 最终训练确认至少3个独立训练seed；同题多采样以题目为簇，同一seed多checkpoint选择需在dev完成。pilot只作筛选，不作为最终证据。
- 同时给出同token预算、同墙钟/计算预算和各自最佳可用配置的结果。难以完全匹配时公开差额，不将所有收益归因于Loop。

计时先走固定工作量轨道，隔离实现成本；再走实际任务轨道，计入更长思考、更少/更多重试的全部成本。模型答案改善但总时间上升可以形成质量档位，不能直接标成加速。

### 14.6 采用结论与台账状态

| 观察 | 合适的结论 | 后续动作 |
|---|---|---|
| 资产/必要reference不可得 | BLOCKED | 列出缺件，其他独立任务继续 |
| 离散/状态/关键数值门失败 | FAIL | 保留首差与负控，最多两轮有依据修复 |
| 正确但没有目标收益 | NO_BENEFIT | 保存证据，默认关闭 |
| 所需容量不满足 | 容量门FAIL，原因NO_FIT | 缩小目标或另立资源候选，不隐藏OOM |
| 必需观测缺失 | run verdict INCOMPLETE | 补缺失的必要证据，不算PASS |
| 样本无法支持采用 | adoption INCONCLUSIVE | 在已冻结预算内确认，或DEFERRED |
| 质量/资源/时间门按声明范围通过 | PASS，可进入采用评审 | 固定artifact、capability和回退版本 |

`INCONCLUSIVE/NO_FIT`用于采用结论或失败原因，不擅自扩展当前台账状态枚举。是否默认启用还取决于用户目标负载；实验PASS与默认采用分开记录。

---

## 15. 完整工作分解：统一映射回现有台账

### 15.1 每张任务卡的通用合同

以下是工作分解设计，均未自动排队。每张正式任务卡必须补齐：对应旧ID、输入完整hash、单一假设、修改文件范围、reference、门槛、负控、资源预算、停止条件、原始输出位置、采用/回退方式。表中“CPU可先行”不包含在计时窗口争用主机资源；GPU操作仍服从现有lab窗口。

### 15.2 F：把基础合同接到实际执行

| 编号 / 归属 | 前置 | 具体交付与验收 | 失败边界 |
|---|---|---|---|
| **LQ-F00 快照与对照**；Q4-00/原计划更新 | 当前台账与代码只读 | 更新本轮commit/blob、资产、PASS/FAIL与待跑链；输出旧任务→新分解映射、能力缺口及单一truth位置 | 信息冲突先标未知；不据新方案改动RUNNING合同 |
| **LQ-F01 visit executor**；Q4-04、QX-07 | M1 GPU验收；CPU设计可提前 | 在现有`plan.rs/session.rs`接Visit遍历、物理权重引用与state owner；T1调用同一内核并完成精确接线回归；host解析不进入token热路径 | 保留旧T1入口；重构差异独立定位，不能同时切精度 |
| **LQ-F02 设备StateTxn**；直接延续Q4-12 | 已合格T1；CPU穷举提前 | 将现有CPU协议接device；全状态snapshot/replay、checked arithmetic、per-ring历史、partial-block修复、poisoned处理；k/j穷举与跨轮后缀 | 未通过前关闭spec；plain与Loop plain不因此被阻塞 |
| **LQ-F03 身份/回执/内存**；Q4-03/04、QX-01/07 | F00；catalog可读 | SemanticPlan与KernelPlan分离；manifest SHA256；v1回执兼容扩展；按visit算KV/index/SSM，修v187P1白名单；阶段live-byte与device峰值对账 | 理论账本不得登记容量PASS；拒绝未知profile和未计组件 |
| **LQ-F04 kernel合同与能力表**；QX-05 | 现有dispatch/参考函数 | 最少为GDN/QSA/HC三类建立requires/effects/numerics/artifact/fallback；guard前置；实际命中trace；新不支持shape回退reference | 不引入通用编译器；无reference的候选不进入正式dispatch |

F01/F03构成Loop plain的最小基础；完整F02是推测、可恢复快照及相应capability的前提。这样既兑现底层基础，也不把整个M2变成Loop学习的等待链。

### 15.3 R：忠实 Looped-Qwen4 接入

| 编号 / 归属 | 前置 | 具体交付与验收 | 失败边界 |
|---|---|---|---|
| **LQ-R00 资产与数学oracle**；QX-07前置 | F00/F03 schema；CPU可先行 | 核对实际sidecar tensors、base兼容、零LoRA、raw/folded、norm、pass/rem；独立tiny非零fixture；导出/加载roundtrip；固定主reference | 下载/资产不可得则BLOCKED真实导入，tiny数学工作仍可完成 |
| **LQ-R01 固定T执行**；QX-07 | M1、F01/F03、R00；短容量先通过 | T1 bypass、T2后T3；权重共享、状态独立、entry/mixer逐层插入、有效RoPE/PLE；eager dump每个语义边界 | 不加CD/draft/graph/新KV；任一pass错配退回上一个合格T |
| **LQ-R02 保真与状态**；QX-07，txn部分接Q4-12 | R01；txn子门另需F02 | **Plain子门**：同profile独立参考、chunk/reset、真实稀疏区间、后缀与负控；**Txn子门**：循环各slot的拒绝恢复与后续轮次 | Plain可单独交付L1；Txn未过时明确loop_spec=false |
| **LQ-R03 能力基线/归因**；QX-07 | R02 Plain；新数据 | stock T1、正常T2/T3、single-pass控制、固定T通道控制、成本；小pilot后冻结确认；区分实现迁移与能力迁移 | 无质量收益仍可保留忠实后端；不得用调参污染确认集 |

### 15.4 P：以实测瓶颈推进容量和速度

| 编号 / 归属 | 前置 | 具体交付与验收 | 失败边界 |
|---|---|---|---|
| **LQ-P00 profile账本**；QX-02/05 | 合格T1，Loop项另需R02 Plain | prefill/decode、短/长、T1/T2/T3的算子、搬运、launch、状态提交时间；live/peak、host RSS；至少一份可复现实测瀑布账 | 无热点证据不启动大融合；不将profiler开启耗时当生产值 |
| **LQ-P01 敏感权重P1**；QX-05 | F03、T1正确性 | tensor白名单、HC/GDN a/b/shared gate/router BF16；逐项Q8，量化误差与任务门；测加载及运行净空间 | HC Q8另设profile；目标场景不适配就保留P0/较小context |
| **LQ-P02 GDN/QSA prefill**；QX-05 | P00、F04；原chunk门作为基线 | GDN chunk fast path与QSA score/select/read分别profile、单独替换；SM89资源合法；chunk、选择及末态门 | 最多两轮因果修复；只有microbench收益则不默认采用 |
| **LQ-P03 HC/Loop局部融合和graph**；QX-05/07 | P00、R02 Plain、F04 | 源RMS/投影复用、合法HC物化边界、有限图bucket；中间态与图回退；计入图池和预计算delta峰值 | 不跨tap/probe或混用两版Loop参考；空间代价抹平收益则关闭 |
| **LQ-P04 KV/indexer精度**；QX-01 | F03、合格目标及实际容量缺口 | KV与indexer逐项变更，FP8后再评估NVFP4；scale/format导入、选块、长后缀及实际任务；逐档扩context | 从最后合格档回退；T1通过不覆盖T3，容量通过不覆盖质量 |
| **LQ-P05 PLE/host/tiering**；QX-01/05 | P00证明host/PCIe是瓶颈 | PLE gather、受控预取、host页直读/显式搬运分别实验；pin页与buffer寿命；TTFT/p95/峰值 | 未见瓶颈继续DEFERRED；不让异构Pass-Q挤占主线 |

P01与R01的顺序由短T2/T3实际容量决定；能在现有P0短上下文复现，就先拿到语义答案。P04只在确有目标容量需求时升级，不先承诺200K。

### 15.5 S：推测与策略复用

| 编号 / 归属 | 前置 | 具体交付与验收 | 失败边界 |
|---|---|---|---|
| **LQ-S00 固定Loop target的spec**；Q4-11—14扩展 | T1 Q4-11—14相应门、R02 Txn | 显式五tap的visit/阶段；原draft迁移；greedy→目标耦合→具备q后才标准rejection；记录恢复/commit成本 | 低接受率先回退plain；不将target改回T1以提高速度 |
| **LQ-S01 k0及恢复策略**；QX-02、既有Policy | 已正确的spec与成本回执 | Plain/Probe-Resync/Speculate、k0、censored标记、迟滞；同负载下对照固定k；成本身份包含placement/功耗等 | 控制器收益不成立则固定k或plain；不重复实现CurveK整套策略 |
| **LQ-S02 MTP与drafter选择**；QX-03 | T1 M2正确、P00、容量可用 | MTP独立资产/状态/输入；prompt及catch-up；与DFlash同任务同target比较质量与净时间；先不双驻留 | 原生MTP存在不等于必快；无法抵消状态/空间成本则DEFERRED |
| **LQ-S03 草稿量化/head/vocab**；QX-02/05 | S00或合格T1 DFlash；F03 | 同placement隔离计算/proposal；再做容量释放系统实验；gross/net/peak、双lane；代码/中文/JSON覆盖及target门 | quant、head筛选、词表每次只变一项；首token/后缀失败立即退回上个draft |

Basalt batch `commit_window`归QX-10的未来分解，不新增当前S主线任务。sampled分布正确与同seed逐token相同是不同承诺，必须在capability中列明。

### 15.6 T/D/V：自有训练与研究

| 编号 / 归属 | 前置 | 具体交付与验收 | 失败边界 |
|---|---|---|---|
| **LQ-T00 训练资源与梯度pilot**；QX-06 | R00 + R02 Plain；tiny CPU梯度可先行，无需Txn/M2；新数据合同 | tiny梯度、真实几何短序列T2单步、device/host峰值、step时长、export-forward对照；给出可执行训练预算 | 不适配本机则BLOCKED训练，不阻塞推理；禁止按adapter字节估算训练空间 |
| **LQ-T01 clean Phase A**；QX-06/07 | T00资源门、R03基线 | 零layer-LoRA，仅通道；预注册gate/norm/init/数据；同预算T1及anchor控制；dev筛选、独立确认、导出到引擎 | 两轮有依据修复后无信号则NO_BENEFIT；不直接扩大rank和数据量掩盖问题 |
| **LQ-T02 条件性Phase B**；QX-06/07 | T01提示明确适配瓶颈，或有单独证据 | 选择少量core/coda/router LoRA；单项增量；非零warm-start身份和same-LoRA控制；保留能力 | 不将全模块LoRA作为Phase A未成功的默认补救 |
| **LQ-T03 LPW/蒸馏2×2**；QX-06，借鉴JU08训练合同 | 合格teacher、T00、全新数据 | stock/Loop teacher × T1/Loop student；先screen再3seed确认；匹配问题/更新和token/算力差额；部署深度独立验收 | 不重开或复用LPW07确认数据；无循环特异收益按普通蒸馏结果报告 |
| **LQ-D00 dynamics探针**；QX-07 | R02 Plain | pass差分/RMS/相似度/margin、修复-破坏；shadow coda及无副作用dump；算出probe自身成本 | probe污染状态则所有相关结论作废；只作诊断不能直接启停 |
| **LQ-D01 CD/transport**；QX-07 | D00、独立fit/dev/test | 完整深度LoopCD与readout transport分开；omega/参考位置固定；matched控制和真实解码；跨状态使用另立新模型 | 不因T58失败一概否定，也不绕过该历史失败的具体因果门 |
| **LQ-D02 深度路由/退出**；QX-07 | 合格T1/T2/T3及R03；token退出另需历史方案 | **先请求级T路由**：请求前选择并固定；**后token退出研究**：Tmax条件、探针、历史债务、重算成本和真实闭环 | 请求路由可独立采用；token退出未过时保留固定T，不能用离线oracle冒充部署 |
| **LQ-D03 训练后状态共享**；QX-06/07 | 独立pass基线、T00及明确容量需求 | 小模型先验证共享/压缩状态训练，teacher对照；新checkpoint、新target；较长历史和拒绝恢复 | 禁止把指针别名作为优化；R17浅态复制NO_GO不自动重开 |
| **LQ-D04 双轴Recurloop小模型**；QX-07远期 | D00、训练资源与使用需求；许可证确认 | 保留横向反馈/纵向展开两个坐标；previous-token依赖、prefill与verify参考；tiny→小模型单独结果 | 不直接改35B主模型；无胜过固定Loop的迹象则停止 |
| **LQ-V00 局部形式PoC**；Q4-LN后可选/QX-05 | 原Q4-LN不受影响；单kernel合同 | 一个SM89相关小case，明确指令/shape/host假设/TCB；保存artifact与proof；测公开工具能否复现 | 缺生成器/adapter或工具成本过高就DEFERRED，不阻塞M1/L1 |
| **LQ-V01 有界kernel搜索**；QX-05 | F04、P00、两个手工候选已跑通证据流程 | 每热点≤8候选、≤2端到端确认；资源裁剪、独立确认批次、失败去重、回退清单 | 不追求自动覆盖全模型；预算耗尽或两轮无净收益结束 |

### 15.7 A：服务与采用

| 编号 / 归属 | 前置 | 具体交付与验收 | 失败边界 |
|---|---|---|---|
| **LQ-A00 工作流/API**；Q4-15扩展 | 已合格plain；spec另需对应S门 | 复用薄BackendSession/worker；请求前T/profile选择；上下文超限拒绝/显式降档；stream/tool/reasoning/取消；实际trace回放 | 无新scheduler前置；不能静默从T3降T1或换profile继续同一session |
| **LQ-A01 采用与交接**；Q4-16扩展 | 指定目标档的V0—V5和资源/时间证据 | 默认/实验capability表、完整资产与回执、恢复方法、未解决项、独立确认；只在合格范围启用 | 未通过分支继续实验/DEFERRED，保留最后通过的T1/Loop档 |

---

## 16. 后续顺序、资源预算与对原计划的调整

### 16.1 推荐依赖顺序

| 阶段 | GPU主线 | 可并行的CPU/文档工作 | 离开本阶段的具体产物 |
|---|---|---|---|
| **0 当前执行** | 原冻结XM→Q4-08→09/09b→10a链，按原门继续 | F00/F03 schema、R00源码/小fixture、Q4-11来源、Q4-LN已有合同 | 原M1回执及未通过项；不被本方案替代 |
| **1 最小基础** | M1合格后F01 T1接线回归；测F03账本 | 完整Loop manifest、负控、F04能力表 | 真实visit executor、数值/状态身份、实际容量表 |
| **2 忠实固定Loop** | R01 T2→T3，R02 Plain，R03小pilot；必要时只插入最小P1容量工作 | F02事务CPU矩阵、训练tiny梯度、profile分析 | L1：可核对的固定Loop及首份质量—成本曲线 |
| **3 独立优化与M2接回** | 按热点做P01/P02/P03；Q4-11—14原M2与Loop S00按各自前置串行 | 策略成本离线拟合、API fixtures、长文数据 | 至少一个端到端有价值的档位；正确spec能力单独登记 |
| **4 自有训练** | T00资源pilot→T01；有证据再T02/T03 | D00/transport离线分析、数据与导出检查 | L3候选、因果对照、独立确认与部署artifact |
| **5 真实采用与扩展** | A00/A01；再按需求P04/P05/D02等 | 文档/回执交接、可选形式工具 | L4默认配置及未启用分支的明确边界 |

这是依赖顺序建议，不重排已经登记的GPU任务。M2与L1在M1之后可以准备并行；具体窗口仍只有一条主机台账。若既有M2已进入RUNNING，其冻结工作先完成，再安排本方案的新GPU项。

### 16.2 和旧计划相比，真正要调整的内容

1. **提前补实物接线。** 原计划已经留出ExecutionPlan/StateTxn等合同，下一步重点是接到Session、device memory与实际回执，避免继续叠加只存在于CPU的抽象。
2. **将公开Loop复现拆到自有训练前。** QX-07先有可运行的固定checkpoint与独立pass状态，再开展QX-06训练；不把“循环模型”全部放在遥远的训练阶段。
3. **短上下文Loop提前，超长文按容量触发。** 先解决拓扑/数学是否正确，再围绕真实任务选择P1、KV、indexer；200K是可选目标，不能拖住T2/T3学习。
4. **纠正P1预算与tap证据。** v187敏感BF16白名单进入新profile；Basalt提升NextAttnInput的实验优先级，但不改当前M1、不把训练语义缺口虚报关闭。
5. **已有策略增量扩展。** CurveK只补plain/k0、截断观测与恢复成本；不新建重复控制器。
6. **LPW在Qwen4上另建训练/确认合同。** 现有LPW07结论保留，训练资料、评估深度和确认集不平移。
7. **形式验证和自动kernel优化走轻量可选线。** 原Q4-LN继续；TensorLean/LKV/Tacit各自按公开工具边界验证，不成为引擎交付的外部依赖。
8. **动态退出、共享状态、双轴模型后置。** 先有固定模型、观察与真实成本，研究结论不能靠非法cache复用获得。

### 16.3 预算按实验包冻结，不承诺日历完成日

以下为**新任务的建议预算上限起点**，是决定是否继续的资源控制，不是已测时长或授权运行指令。首次小pilot后根据实际tokens/s、step/s、编译与内存情况重估，记录到正式任务卡。

| 实验包 | 建议首轮资源预算 | 决策点 |
|---|---|---|
| 来源/合同/tiny reference | CPU为主；GPU 0 | 缺资产、数学或许可证的问题在此暴露 |
| F01/F03接线与R01短Loop | 预留8—16 GPU小时，拆成小窗口 | T2/T3能否按同profile正确运行；超预算前复盘首差 |
| R02关键状态/稀疏门 | 4—8 GPU小时起，按已有M1耗时修订 | 是否有足够状态证据进入质量实验 |
| R03开发质量pilot | 4—12 GPU小时起 | 估计确认集成本与统计功效；不先跑庞大排行榜 |
| 单个P/S热点候选包 | 4—8 GPU小时起，最多两轮因果修复 | 正确性、净收益和容量是否值得继续 |
| T00训练资源pilot | 2—4 GPU小时硬性首轮上限 | 真实单步、峰值和可负担token数，不直接启动长训练 |
| T01首轮筛选 | 仅T00通过后拟定，初始可设16—24 GPU小时封顶 | 是否存在稳定信号；最终3seed确认另算，不声称在此预算完成 |
| D/V可选研究 | 每次先限定一个问题/一个case | 资源不足时优先保留主线与最终确认 |

资源预算还包括磁盘、host RAM、pinned pages和权重转换临时空间。显存不足时依次考虑缩短context、减chunk/graph池、去掉非必要驻留draft、合格的P1/KV；每次形成清楚的profile，不在运行中悄悄改变目标。

### 16.4 执行与停止纪律

沿用现有lab合同：GPU窗口串行，构建/安装前后driver guard，不更改生产驱动、功耗/时钟或服务默认；实验位于隔离目录；每commit一个可归因改动；保留原始输入、命令、输出和verdict。[L04] 性能比较使用当前允许的功耗/频率策略记录值，不为了对齐外部论文擅自改卡。

最多两轮有证据的修复针对同一个具体失败；新机制或目标变化应立新的候选，不能把无限调参称作一次任务。两轮失败后给出FAIL/NO_BENEFIT/BLOCKED/DEFERRED的具体理由，清理临时GPU资源，继续其他已满足依赖的工作。

每阶段交接最少写：当前最后PASS、正在执行ID、下一可执行ID、冻结门路径、artifact/receipt、未解决的首差、GPU/磁盘占用、恢复到合格基线的方法。新的会话从这里继续，不重新跑已闭合结果。

---

## 17. l9 / Basalt 专项核实及纳入方式

### 17.1 版本链必须分开

本节对附件`l9.md`补充核实了PR状态、提交说明和关键源码。所有性能均为作者报告，未在本机复现。固定runtime使用`9de6226b27db59da9421bf021e37373701ac03d7`，较晚的PR另列，避免把不同时刻的实现拼成同一版本。

| 对象 | 本轮核实状态与固定身份 | 对文档的意义 |
|---|---|---|
| PR #1263 | 已合并，merge `052c8070b06a70b4288e078ddf3a7dcefef3966b` | 大型Qwen4推测/融合改动集合，不能把其整体变化归于一个kernel |
| PR #1296 | closed、未直接合并；head `087de19f80ca60b069b3c202607a8a4823823885`；同类tap改动经`891bfb62582c62ff30b5079ce71b0fde894b32db`进入main | “PR未合并”不等于tap没进入runtime；该PR的通用metadata方案也不能反推已全部进入main |
| PR #1303 | 已合并，merge `fb5945a3208863664524124014518fa8a9ec9524`；只更新1个benchmark JSON，15行增/15行删 | 它是结果更新，不是性能实现PR |
| commit 9de6226 | batch draft context commit，位于上述固定runtime | 有独立提交级ABBA作者报告 |
| PR #1341 | 已合并，merge `090fd529c97d72ca668ad8876f9cec2adb771e0a`；晚于9de | drafter projection量化证据单独评价 |
| PR #1379 | 本次查询仍open、未合并；head `7536ec03ce6bfa8cb434b67064ef6d99769c30f6` | 多卡支持与其列出的单卡既存首token问题分开；不作为已解决事实 |

来源：[B01] [B02] [B03] [B04] [B05] [B06]。这是2026-12-05本次读取的状态，未来执行应在正式任务卡重新固定实际依赖版本。

### 17.2 值得直接借鉴的内容

**一、用真实tensor位置关闭tap歧义。** 固定9de的prefill与verify都按`df_layers[k]+1==l`捕获下一层HC attention-read的FP32 mixed行；它已经经过该read的HC组合，在GDN/QSA注意力操作之前。目标层19/23/27/31/35对应读取层20/24/28/32/36。这个源码事实与#1296同build、同pack的A/B改善相互支持。接入本引擎时把它写成FeatureTapSpec并输出真实dump，不能仅复制层号，也不能把代码注释当匹配训练checkpoint的最终oracle。[B02] [B07] [B08]

**二、按“已保证保留”优化状态提交。** segmented GDN路径在段长`T_segment==1`且该行是guaranteed-kept anchor时，可以直接更新本session的recurrence state；更长段仍需要accepted-prefix replay。这个条件可作为F02完成后的局部快速路径，不能删除全状态事务，也不能把多个session的状态合并。[B09]

**三、草稿量化先作为容量候选。** #1341把projection从约510.0 MiB降至158.4 MiB，gross节省351.6 MiB；实际engine净释放约306 MiB，工作区抵消了部分节省。该实测比“量化必然稳定加速”的证据更明确。它还暴露了双lane planner旧漏计未修复的问题，所以本方案要求按双lane与阶段峰值重算。具体projection格式与selector/head保留规则属于其实现，4090须以自己的kernel和精度合同重新验收。[B03]

**四、量化与placement必须拆开归因。** 同一PR为隔离量化，将额外空间用reserve抵消、固定expert placement；这时108个顺序请求的输出一致。开放空间后，parking/restore/prefill切分会变，不能再把差异全归因于proposal。该经验已进入S03两阶段实验、成本表身份和BoundarySnapshot兼容合同。[B03]

**五、批量context projection适合真实多会话阶段。** 9de把kept rows的FC/norm/KV合批后再按slot写回ring，保留各session的序列与状态边界；作者报告5090/int8 KV、8/32/64流约+2.2%/+4.0%/+4.4%。这值得保留到QX-10，而当前单请求Loop主线无需先实现batch scheduler。[B04]

**六、严查载入时整数和shape合同。** #1341对tensor span、shape、K粒度及整型收窄的防御值得纳入loader/KernelContract。以实际格式kernel支持的条件为准，不能让metadata中的合法整数在窄化、相乘或地址计算时溢出。已有Q4 loader能力继续复用，不另建一套容器。[B03]

### 17.3 对附件判断的修订

| 容易被读成的结论 | 核实后采用的结论 |
|---|---|
| 5090总吞吐604.9→783.8可直接当作新DFlash/融合净收益 | #1303跨engine版本，pack替换provenance不完整；不同fixture有升有降，不能单因果归因，也不设4090目标倍率 |
| #1296未合并，所以NextAttnInput尚未落地 | 同类改动已进入固定runtime；但通用metadata功能是否落地逐项看源码 |
| tap A/B改善就完成训练语义认证 | 它支持proposal选择；独立训练capture/feature reference仍需Q4-11关闭 |
| GDN commit 1.44→0.23 ms意味着所有verify都不用回放 | 只有特定guaranteed-kept单行段可以直接写；较长段仍有恢复和accepted replay |
| 9de没有独立加速证据 | 提交说明有ABBA作者报告；未独立复现，且是多流负载 |
| 量化projection省351.6 MiB就等于运行时可用空间增加351.6 MiB | 作者实测净释放306 MiB，另有未修的双lane漏计；本机以实际live/peak为准 |
| #1341已证明稳定+2% | 两对ABBA的run-level 95%区间为[-4.75%,+8.74%]，不能据此确认普遍稳定增益；请求级区间不能替代run漂移 |
| #1379首token分歧由新多卡改动造成 | PR明确报告未修改base单卡也复现，根因仍未闭合 |
| Basalt已有HC融合，4090直接移植即可 | 固定源码host guard要求`major==12`；其他cluster/DSMEM路径也有架构条件，SM89另行实现 |

依据：[B01] [B02] [B03] [B04] [B06] [B09] [B10]。这些修订使附件成为可用的候选来源，而不是一组未经条件限定的性能承诺。

### 17.4 已实际合入本方案的任务映射

| 借鉴项 | 本文位置 | 原任务承接 |
|---|---|---|
| tap位置、证据分级、prefill/verify一致 | §7.2、§10.2、R00/S00 | Q4-11/13 |
| anchor状态快速提交、完整回放边界 | §6、§9.4、F02 | Q4-12 |
| 首token及跨轮回归 | §14.3、S00/S03 | Q4-13/14 |
| 草稿量化与双lane容量 | §8、§10.7、S03 | QX-02/05 |
| placement/成本/统计单位 | §9.7、§10.6、§14 | 现有T21/性能回执与Q4-14 |
| SM89局部融合与能力guard | §9.6、§13、F04/P03 | QX-05 |
| batch context commit | §10.8，本节 | QX-10，继续DEFERRED |

---

## 18. 最终交付、第一批后续动作与未决问题

### 18.1 实施后应具备的文件与能力

以下是未来实施产物设计，不表示本轮已经创建这些代码或运行回执。路径应在既有crate/工具目录内落地，优先扩展现有文件。

| 产物 | 推荐归属 | 完成含义 |
|---|---|---|
| Qwen4/Loop manifest与tensor catalog | 现有model loader、`tools/q4` | 同一资产可独立核对数学、字节和来源 |
| LoopSpec/visit executor/state map | `crates/model/src/qwen4` | T1/T2/T3真实执行，不再只有plan描述 |
| Device StateTxn/BoundarySnapshot | 现有`kvcache`及Qwen4状态适配 | 拒绝、恢复、取消和身份不匹配可控 |
| KernelContract/NumericsProfile/Capability | 现有CUDA dispatch与model配置 | 支持范围、精度与实际命中可检查 |
| Loop CPU reference/feature dumps/负控 | 现有Q4验证工具 | 独立首差定位，错误分支会被检出 |
| MemoryPlan与live allocation报告 | 现有`memory.rs`与obs | 理论、驻留、阶段峰值三者可对账 |
| Loop/训练/策略回执扩展 | `crates/obs`及现有评测工具 | 历史v1可读，新字段不靠自由文本猜测 |
| 训练导入/导出与数据manifest | 独立研究工具，Rust推理只读资产 | 前向对应、梯度可核对、确认数据不泄漏 |
| capability与默认配置表 | Q4-15/16及正式台账 | 用户能知道每个T/profile/context/spec是否合格 |

训练器可以使用Python/autograd，正式推理仍沿现有Rust/CUDA；两者通过manifest、语义tensor名、reference及导出验证连接，不需要把训练逻辑塞进token执行循环。

### 18.2 对外能力表的表达方式

至少区分以下条目：T1 plain、T1 spec greedy、T1 target-coupled sampling、固定Loop T2/T3 plain、固定Loop spec、LoopCD、各KV/profile/context档、prefix恢复、请求级T路由。每项写合格版本和上限，实验项默认关闭。

例如`Loop T3 / P1 / 32K / greedy plain`通过，不意味着`Loop T3 / P2-NVFP4 / 200K / DFlash / sampled`也通过。服务端遇到不支持组合应明确拒绝，或在请求开始前按显式策略选择另一个已经合格的目标，并把所用配置返回给调用方。

最终采用可以保留两个档：一个追求日常任务时间的合格T1/T2档，一个对困难任务有实证收益的T3质量档；具体名称和默认值等V4/V5证据，不在本方案中预先选赢家。

### 18.3 当前计划结束后的第一批后续动作

1. **读最新回执再对齐F00。** 本文截点后的PASS/FAIL必须进入新任务卡，禁止照旧快照重跑或覆盖正在执行的门。
2. **完成F03的实际账本与P1修订。** 先知道短T2/T3在现有P0能否放下，输出含实际峰值的选择。
3. **完成R00的实际资产检查。** 真正读取sidecar tensor、配置和导出版本，检查零LoRA声明与通道数学；对缺失来源给出明确BLOCKED项。
4. **只做F01的T1接线。** 让新的visit executor使用原函数并通过精确回归，再开启extra pass。
5. **运行最短可诊断的T2，再T3。** 保存entry/mixer/exit/coda/logits和状态；取得可信L1之后才扩大性能、训练和动态深度探索。

Q4-11/12的CPU准备可并行；GPU执行是否在这些新项之前，服从届时已登记的M2顺序。这里给出的是后续实施优先级，不是启动命令。

### 18.4 本轮仍不能宣称已闭合的事项

- 未读取GPU现场、未测新的峰值或吞吐；本文的容量增量是按当前几何/格式的推算。
- 未下载实际Loop sidecar tensor；约22.8 MB、step40、零layer LoRA等仍需R00资产验真。
- 公开H100 FP8参考与本机NVFP4 weight-only之间的模型质量迁移尚未完成，不能预先承诺作者分数。
- DFlash2匹配checkpoint的独立训练capture语义仍有缺口；Basalt增加了实现与经验依据，不能替代训练oracle。
- HF模型卡/部分配置、Tacit全文与部分论文正文在本轮来源通路中不可完整读取，具体见附录E；没有把附件转述升级为已独立核实。
- 训练资源、深度策略收益、状态共享和200K Loop适配均需独立实验，不能从现有Inkling/LPW或外部GPU结果直接推出。

这些缺口已有对应任务和失败出口。现在可以确定的推进方式，是把真实执行、状态、精度、资源和证据的基础合同做完整，再以固定Loop为稳定研究对象迭代。

---

## 附录 A：拟议合同模板

### A.1 Loop manifest 示例

以下是**schema设计示例**，不是现有引擎已支持的配置文件。尖括号是待填值，导入器应拒绝未填写的摘要；范围采用左闭右开，层号采用零基。实际rank、gate、norm和dtype必须从资产读取，不使用示例默认替代。

```json
{
  "schema": "loop_manifest.v1",
  "base": {
    "config_sha256": "<required>",
    "tensor_catalog_sha256": "<required>",
    "tokenizer_sha256": "<required>",
    "quantization_manifest_sha256": "<required>"
  },
  "adapter": {
    "tensor_sha256": "<required>",
    "exporter_commit": "<required>",
    "math_reference_commit": "<required>",
    "math_reference_blob": "<required>",
    "layer_lora_status": "<verified-zero-or-nonzero>",
    "parameter_representation": "<raw-or-folded-by-tensor>"
  },
  "loop": {
    "prelude": [0, 12],
    "core": [12, 28],
    "coda": [28, 40],
    "mixer_before_layers": [15, 19, 23, 27],
    "source": "previous_core_exit",
    "depth_anchor": "post_prelude",
    "request_total_passes": 3,
    "pass_index_rule": "<required>",
    "remaining_rule": "<required>",
    "condition_clamp_rule": "<required>",
    "state_policy": "independent_per_visit",
    "loopcd": {"enabled": false}
  },
  "numerics": {
    "profile_id": "<versioned-profile>",
    "effective_dtype_table_sha256": "<required>",
    "norm_and_gate_contract_sha256": "<required>"
  },
  "provenance": {
    "license_record": "<required>",
    "training_data_manifest": "<required-for-own-training>",
    "conversion_steps": [],
    "source_to_target_tensor_map_sha256": "<required>"
  }
}
```

规范化规则需固定对象key顺序、默认值展开、数字编码、路径与内容摘要的角色；模型identity只依赖语义相关字段，实验receipt另记录文件路径与执行环境。禁止同名profile在不改版本的情况下更新tensor白名单。

### A.2 状态描述与snapshot最小字段

```text
StateDescriptor:
  component, owner(request/session, visit, pass), generation
  logical_positions, valid_range, capacity, dtype/layout, allocation_id
  rollback_kind, own_history_requirement, provisional_write_range
  partial_block_metadata, device_stream/event_dependency

BoundarySnapshot:
  schema_version, target_identity, semantic_plan_digest
  numerics_profile_digest, state_layout_digest
  state_producer_implementation_digest
  token_prefix_digest, consumed_position, next_anchor_status
  per_component_data_and_validity, sampler_processor_state
  draft_context_import_boundary, allocation_generation
  completion_event, checksum_manifest
```

`completion_event`只表示快照写入的设备依赖已完成，不替代数据有效性。snapshot中保存的pointer不能跨进程当可恢复地址；持久快照使用有界数据与重绑定信息。初版可只做进程内事务，不提前实现磁盘checkpoint。

### A.3 回执增量字段

在`RunReceipt v1`的兼容读取基础上，新增versioned extension；现有XM消费者不理解的新必需字段必须拒收该新类型，不能悄悄忽略。

| 类别 | 拟新增字段 |
|---|---|
| 目标 | base/adapter/catalog/tokenizer、LoopSpec、T/rem规则、numerics、sampler/processor hash |
| 实现 | engine binary、semantic/kernel plan、CUDA/driver/SM、PTX/cubin、实际dispatch与fallback计数 |
| 状态 | layout、slot数量、producer实现、事务snapshot/replay/commit次数、各component有效范围摘要 |
| 容量 | static/gross/resident净值、phase live-byte峰值、device实测峰值、host RSS/pinned、graph/draft/转换临时区 |
| 性能 | prefill/decode/draft/verify/replay/commit/host等待、TTFT/ITL/task、固定输出token与字节、运行pair身份 |
| 策略 | k_tested、accepted_prefix、censored、k0/probe/resync、成本表key、placement/restore条件 |
| 训练 | data split、teacher、seed、训练问题/token/更新/算力、checkpoint选择、导出前后forward差 |
| 研究 | ablation、probe副作用控制、Tmax与实际执行pass、补算/重放债务、停止理由 |
| 证明 | theorem/spec/artifact哈希、工具版本、assumptions、trusted_components、覆盖case与不覆盖范围 |
| 结论 | S/Q/K/X、V0—V5、原始证据路径、frozen gate hash、verdict、adoption及rollback |

大tensor dump独立存为有hash的二进制，receipt保存索引与摘要，避免每token JSON膨胀。平时只启低开销计数，首差诊断才打开逐层dump。

### A.4 单任务卡模板

```text
任务ID / 对应原ID:
目标假设 / 非目标:
输入身份: base, adapter, code, binary, profile, data, reference
前置PASS与允许执行窗口:
唯一主要变量 / 固定控制条件:
修改范围 / 产物:
验证层: S/Q/K/X, V0..V5
精确项 / 浮点门 / 质量门 / 资源与时间门:
必要负控与故障边界:
统计单位、估计量、CI、确认批次:
CPU/GPU/磁盘/内存预算:
最多修复轮次 / 停止条件:
实际命令、输入与原始输出:
结论 / 未覆盖项 / 默认开关:
回退artifact与恢复方法:
```

## 附录 B：状态与容量复算清单

### B.1 每个状态组件须回答的九个问题

1. 它属于物理权重、某个逻辑visit，还是请求全局历史？
2. 哪个token范围有效，哪一部分是provisional，谁会读取？
3. 它是否随pass/T变化，是否受adapter、precision、HC物化或kernel producer影响？
4. 写入前需要保留哪些历史，ring最小容量如何推导？
5. 拒绝后能否仅截断；若不能，需snapshot、undo还是replay？
6. 压缩块未满时，原始尾部、scale、索引和valid count能否一起恢复？
7. pointer、layout、allocation generation与CUDA event如何约束异步读写？
8. 取消/失败后能否恢复；不能时如何poison并从干净前缀重建？
9. 有哪一个独立reference/负控能证明本组件确实被正确管理？

任何组件缺少答案，不允许被省略出事务快照或被默认为“可重算”。可重算也需要输入仍可得，并计入重算时间与空间。

### B.2 最小增量复算示例

以下Python只复算固定几何的KV、压缩index key和GDN增量，不是完整MemoryPlan，也不是现有CLI。FP8额外scale、padding、raw ring、weights、adapter、工作区、图池、事务和draft均需另加。

```python
from fractions import Fraction

MiB = 1 << 20

def state_bytes(tokens, passes, kv_format="f16", index_bytes=4):
    assert tokens > 0 and passes >= 1
    qsa = 10 + 4 * (passes - 1)
    gdn = 30 + 12 * (passes - 1)
    kv_bytes_per_value = {
        "f16": Fraction(2),
        "fp8_payload": Fraction(1),
        "nvfp4_block_scaled": Fraction(9, 16),
    }[kv_format]
    kv = qsa * tokens * 1024 * kv_bytes_per_value
    assert kv.denominator == 1
    index = qsa * ((tokens + 3) // 4) * 128 * index_bytes
    ssm = gdn * 2 * MiB
    conv = gdn * 96 * 1024
    return {"kv": int(kv), "index": index, "ssm_conv": ssm + conv}

def extra_t3(tokens, kv_format="f16", index_bytes=4):
    a = state_bytes(tokens, 1, kv_format, index_bytes)
    b = state_bytes(tokens, 3, kv_format, index_bytes)
    return {k: (b[k] - a[k]) / MiB for k in a}

# extra_t3(32768) -> kv 512, index 32, ssm_conv 50.25 MiB
# extra_t3(204800, "nvfp4_block_scaled", 1)
# -> kv 900, index 50, ssm_conv 50.25 MiB
```

这里的NVFP4 `9/16 byte`已包括每16个值一个1-byte scale；还存在其他scale/header/对齐时须继续计入。index FP8的1 byte也只是本例给定表示，实际scale/header按实现补齐。最终程序使用checked整数运算并验证alignment，而不是把Fraction推算直接用于device地址。

### B.3 峰值分期

| 阶段 | 容易漏算的对象 |
|---|---|
| 载入/转换 | 原始与转换后权重同时在场、临时Q8、staging、host mmap/RSS、CUDA模块/上下文 |
| prefill | chunk激活、MoE分组、QSA score、raw ring、HC anchor/exit、量化scale与尾块 |
| plain decode | 全部pass持久状态、重复投影scratch、head/logits、临时归并 |
| graph capture/replay | 图私有pool、各bucket稳定地址、warmup临时区、allocation generation |
| draft/verify | 双lane、tap concat、draft context/KV、verify窗口、GDN快照、indexer undo/replay |
| restore/取消 | snapshot与新state同时驻留、重放工作区、异步未释放buffer |
| training | autograd保存、重算、冻结权重反向临时解包、optimizer状态、梯度与数据搬运 |

对共享scratch使用生命期重叠图求最大同时占用，不能把所有峰值简单相加，也不能因为“可以共享”就默认实际代码已经共享。理论预算与device实测差额保留为一项，需要说明来源或作为不可用余量。

## 附录 C：原计划与本方案的承接关系

| 现有规划 | 本文承接 | 保留的边界 |
|---|---|---|
| Q4-00—10 / M0、M1 | F00/F01/F03与当前门后增量 | 已完成项不改含义；新补全建子任务回执，冻结任务不重新解释 |
| Q4-11 | §7.2、§10.2、S00 | 两种tap与训练语义证据单列 |
| Q4-12 | F02、R02 Txn | 设备事务只建一套，Loop增加state映射和覆盖 |
| Q4-13/14 | S00/S01及首token门 | target身份、采样模式和净成本分别验收 |
| Q4-15/16 | A00/A01 | 复用薄API与worker，不提前扩scheduler |
| Q4-LN | §13与V00 | 原离散不变量合同保持；外部PTX证明只是可选后续 |
| QX-01 | P04/P05、F03 | 长文逐档，容量/质量/速度三门 |
| QX-02/03 | P00、S00—S03 | 正确DFlash、MTP与策略分别有证据 |
| QX-04 | §7.3、F02/F03 | snapshot合同先完善，跨请求缓存仍按需求触发 |
| QX-05 | F04、P01—P03、V00/V01、S03 | 单因素、有实际命中、SM89条件、有限搜索 |
| QX-06 | T00—T03、D03 | 新训练/数据/导出合同，base只读 |
| QX-07 | R00—R03、D00—D04 | 先公开固定Loop复现，再自有新模型 |
| QX-08/09/10 | 树验证、视觉、多请求继续后置 | 本次只保留必要接口；Basalt batch commit等待QX-10 |
| JU00—03 | F00—F03、D00借鉴其身份/状态/采集方法 | Inkling的visit/cache布局、数值门不能直接变为Qwen4布局 |
| JU04—09 | D03、T01—T03未来研究的协议与归因经验 | 固定窗口共享、保留集合与联合训练是新模型假设，不复用其PASS |
| JU10—12 | S00、P03、A01复用验证和采用方法 | 新target重新验收；原生草稿对R3/48 visits约束不迁移为Qwen4事实 |
| LPW/K22/T58/R17/XM既有任务 | §2.4、§11—14的历史证据 | 失败不自动重开；保留集封存；独立数据、预算和部署深度 |

原QX项的初始规划状态是DEFERRED；本文给出更细分解，不代表已自动激活。JU用于Inkling联合优化，本表只迁移方法与教训，不把两个模型的任务状态合并。[L02] [L05]

## 附录 D：九份附件的核实与取舍

| 附件 | 主题与核实范围 | 纳入方案的具体内容 | 不采信或后置的部分 |
|---|---|---|---|
| **l1.md** | tqLLM v2.0.0 release、能力判断、state/QSA/MTP关键路径；模型卡本轮不可读 | PLE/host、格式能力、按pass的状态意识、MTP/词表候选、容量与placement回执 | 3090 UD-IQ4_XS+40K MTP数据不等于TQ量化或4090性能；VMM直读不等于显式gather流水；不证明Loop状态可共享 |
| **l2.md** | LCP论文摘要与目标硬件条件 | selected KV到达即消费、局部tile流水与布局成本分析 | 原B200/NVLink/FA4多GPU方案不作为单卡4090移植清单；未核实项目站的最新代码开放状态 |
| **l3.md** | Tacit原文读取不完整 | 固定spec、前置条件、guard/fallback、artifact绑定作为待验证方法 | 性能数字、完整工具可用性、任意CUDA自动证明不写成已核实事实 |
| **l4.md** | Recurloop v1、reference/model、provenance关键代码 | 区分横向previous-token反馈与纵向展开，独立cache/初始化/数据依赖；D04小模型分支 | 不是给现有Loop的T维免费并行；prefill/spec依赖与训练需重做；直接移用代码前另核许可证 |
| **l5.md** | CurveK论文、完整controller，与现有dspark Policy对照 | k0、成本与负收益回退、受截断样本标记、恢复成本和分层T/k | 不重复已有逐位置统计/衰减/实测耗时；全接受当k+1是启发式，不是假装观测到第k+1次成功 |
| **l6.md** | QiMeng固定README和指令定义 | 语义指令/调度/候选验证分离、热点局部融合、有界自动搜索 | 作者A100/H100 BF16结果不能当SM89能力；kernel/GPU/wall时间不混报；全模型Megakernel后置 |
| **l7.md** | LoopExp transport/geometry、Two-Scale正文关键式、RLD摘要、Looped数学/运行时/指南 | D00探针、配对feature且fit/dev/test隔离、LoopCD与early exit分开、训练因果控制、未来深度路由 | 小ViT读出对齐不等于Qwen4内部状态校正；hidden收敛不保证答案正确；RLD正文/训练实现未据摘要确认 |
| **l8.md** | TensorLean论文/发布范围、LKV固定README、CUDA诊断边界 | Q4-LN延续、KernelContract、proof/TCB回执、局部SM89可行性PoC | 不保证任意PTX自动验证；LKV的Blackwell case与内部依赖不等于本机开箱可用；不阻塞M1 |
| **l9.md** | Basalt相关PR、固定9de关键代码、后续1341/1379，详见§17 | tap、guaranteed-kept提交、草稿容量/placement消融、首token回归、loader防溢出、未来batch commit | 5090倍率不搬到4090；Blackwell fused路径不直接移植；未决首token问题不虚报根因 |

对应原始来源：[P01]—[P14]、[R01]—[R06]、[R08]及[B01]—[B10]，具体链接与读取范围见附录E。

### D.1 本次输入文件的内容摘要

摘要用于核对收到的是哪一版讨论材料；附件是研究线索，不代替原始论文、源码或本机回执。

| 文件 | 字节数 | SHA256 |
|---|---:|---|
| l1.md | 19470 | `d3863213c91f9812fd75869b350601ddb74d6b056b1296e56d42d06c87c46115` |
| l2.md | 13972 | `9ca18b09f6a654e3740bbadc528dc8a22e5a2c2f70ece668484cb4bf64d96815` |
| l3.md | 11475 | `715ea71dd953653ce60b58145530be2a265002d50114310602f8b1a301da9d3e` |
| l4.md | 24937 | `846d7862c9dd90af75cbeecc4e2066a26c1fd0d2196fcfe15fb748a43dc9db43` |
| l5.md | 17952 | `5af5864f42005d22b5d6a61df7d0910381778493c6bba149ddd12efd8b73269b` |
| l6.md | 24464 | `786bb26ebf4331bc5a8bf043e582016540d42be14ea5cbfe294f31af96f0cd54` |
| l7.md | 13649 | `f4d1b6363c4d25f44f8d7793d9a6ad649bab7efad2edf3cbbef1798dcedc3a68` |
| l8.md | 15238 | `6e875af30c6793345effadd9094bd62aa0c022a3e5fbc173f46911491abbc2d0` |
| l9.md | 13530 | `b020aae4c225c4020170d42980b8ac1f4fe4ac0346863fd2199eb2168369c3a9` |

## 附录 E：来源索引、固定版本与核实边界

### E.1 本项目的一手资料

报告类文件统一固定到CodexGame `df8317ed59c936d5ba6c5291d9eee2b153ff8ac1`。代码的Qwen4文件固定到`afaa8f789030997a8b4359a8dedff6891016c998`，旧Policy固定到main `2231cb1a2d38bac0dd187bf34268f11dc9258e96`。**commit是仓库快照，blob是某个文件内容，二者不能互换。**

| 标签 | 内容 | 本次用途/文件blob |
|---|---|---|
| [L01] | Lab `docs/07_tasks.md`，v3.0.188 | 当前状态、冻结门、历史结果；`e17395a5556141523417ecc34da13c43888e60ee` |
| [L02] | 原Qwen4 Integration Foundation Plan | 既有M0—M3、Q4/QX合同；`5a64b457fefae1bf1e4cb6b036a830166b2e0a63` |
| [L03] | `research/20261204/qwen4-review.md` | v187/v188精度、Tandem、tap和执行细化 |
| [L04] | Lab `AGENTS.md` | 隔离、窗口、状态、预算和证据纪律；`b368e0edfdc084b9fa8a9ce5b5af73df718b7c7f` |
| [L05] | Inkling Loop Joint Optimization Plan | JU00—12、共享/训练/采集方法；`2a724be858e78594a8be35874e2f1fcc916574ed` |
| [L06] | `tools/xm/xm00_contract.json` | 字节、bpb、baseline与身份；`6c4f133c10278025512ddf276a4c8c01b5d8c73d` |
| [L07] | `tools/q4/README.md` | 现有Q4工具与回执入口；`f950a33f9a4ea138dc23974c9e4240f3f6ab922b` |
| [E01] | `qwen4/plan.rs` | 物理层/visit/state/tap已有结构；`f079343876d7f6fdf9081da70571c5b2d3b39758` |
| [E02] | `qwen4/session.rs` | 真实P0执行、物理层zip、dtype及状态；`2b7675009894a79dd62bce1886315ceccbd7c137` |
| [E03] | `crates/kvcache/src/lib.rs` | CPU StateTxn/布局合同及边界；`4304f345f02be0275739096017c27b036722e649` |
| [E04] | `qwen4/memory.rs` | 当前估算公式和仍需更新的P1规则；`77b2cbb57ff9dedf096a8bc710e602ce839b3fa5` |
| [E05] | `crates/obs/src/lib.rs` | v1回执已有内容；`9d570917f20121ba1b090fe1e293dd3d46961389` |
| [E06] | `qwen4/config.rs` | 真实模型几何/类型；`ced83161205de69ec92ca2b697e596de24c55ae3` |
| [E07] | `crates/model/src/dspark.rs` | 既有Policy的逐位置统计/衰减/成本；关键段400—650；`e575ac803e2782d7e734cb906c7d36b3e44d3d9f` |

这些来源证明“代码/台账里有什么”，不证明本轮在4090上重新运行过。短序列有限值、同输入数值、模型任务质量、实测容量和默认采用是不同证据层。

### E.2 Loop 原始实现与资料

`loopedqwen-next`固定commit `8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe`，原`loopedqwen`固定commit `33bc0dacf2509f761767db10661c7701b78a5907`。本轮已按固定tree核对下表blob，避免动态main之后变化导致引用失真。

| 标签 | 内容 | 核实范围 / blob |
|---|---|---|
| [R01] | `loop_math.py` | 数学、norm、entry/mixer、条件槽、干预分支；`f5a066176d1262e5c6bf3590e6078ae23594af96` |
| [R02] | next Qwen4 vLLM runtime | 重点extra-pass执行段820—1110、独立runner、HC物化；`ef5ef5fbef72805e25eab2c86b8c01cff01a7f2a` |
| [R03] | 原Qwen4 vLLM runtime | 重点880—1095、延迟HC与CD门控；`b7c5ce3c9ce42c0b0b6c6910b7e087dc25a4e970` |
| [R04] | `SUSHI_QWEN4_35B.md` | Qwen4拓扑、数学兼容说明、作者checkpoint声明；`849bbb9c905d2d0d7e1efa1d546eb46015563ef8` |
| [R05] | `OPEN_CHANNEL_V4_GUIDE.md` | Phase A/B建议与局限；`51040ad6643fec2ab464219a6fde4402955d98df` |
| [R06] | `SCORECARD_QWEN4_35B.md` | H100 FP8作者评测，不是4090复现；`8473d7dad7c71201c5e462ea475320c91e425093` |
| [R08] | Sushi `qwen4_config.zig`，固定`35dc854` | 默认gate和显式覆盖；`3b2df8beaf27dc0c30d2acff0499fb8a4dc3d87c` |

公开指南中的推荐和解释也要对源码校验。例如零gate的梯度、anchor-only的归因、norm参数与gate折叠，都以实际表达式和已核对的checkpoint为准。Sushi的默认SiLU可被显式配置覆盖，本轮不能仅凭model_type断言某次实际运行用了错误gate。

继承旧计划已锁定的候选资产revision如下，仅是身份线索，不表示本轮新下载或重新验证其张量：Qwen/Qwen4-35B-A3B `849378c8db0d4537b7c6731738147378729d8920`；RadixArk NVFP4 `7d83fac3c8f038eebf69d6373e332853fb5001a7`；RadixArk DFlash2 `cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7`。实际加载以现有catalog及F00/R00固定结果为准。[L02] [L03]

### E.3 论文、工具与项目来源

| 标签 | 原始来源与固定版本 | 本轮确认的范围 |
|---|---|---|
| [P01] | tqLLM v2.0.0，commit `04ec2c90dd6ff5cff1bdf2662d8aa97a01348f5b` | release/CHANGELOG、device caps、state；QSA前220行、MTP前200行等关键段，不是全仓安全/数值审计 |
| [P02] | LCP，arXiv `2612.04363` | 摘要的B200/NVLink/FA4及通信-计算目标；局部流水建议属于本方案推导 |
| [P03] | CurveK，arXiv `2612.05252`；controller commit `cbe39e345e1dd1142846306a450c63d7f56e68b8` | 完整controller，blob `c6995f7d0e2b99a168d03b4d22d2ea3f5cc1de11`；与现有Policy逐项对照 |
| [P04] | QiMeng-MegaKernel，commit `5360bcac7ee6554ecfa80a294ae0327cf70d5bfe` | README与A100指令定义；示例硬件/精度/计时口径，不保证SM89实现 |
| [P05] | Recurloop，arXiv `2612.03907v1`；repo commit `17a6560febb9a65b420f82b9eef97ee3e427bdb3` | 双轴依赖、reference/model、发布provenance；reference blob `adb4e09d77d583e98a5eb95f50c45cef7f46f972` |
| [P06] | LoopExp，commit `869a869828143ab8856209dc0dfe09ac32a73862` | transport blob `95604a8009c2877b0fcb06d9d264b02637f19093`、geometry及小ViT边界 |
| [P07] | Two-Scale Latent Dynamics，arXiv `2509.23314v2` | 二阶更新信号/连续命中条件和模型规模限制 |
| [P08] | TensorLean，arXiv `2612.05654v1`；repo commit `8526b213a29755afd798980847c16e758acb8c29` | PTX语义/规格/导出proof、TCB及公开发布范围；proof子模块固定`bd08a97ffec877b8da0b5162ed0b47e9920fd7b2` |
| [P09] | lean_kernel_verify，commit `5cbcd8c2cb50b40285cc526fb6b87c36cff5a656` | Blackwell case、未覆盖numerics/general race-deadlock、无CUDA adapter及内部环境依赖 |
| [P10] | NVIDIA Ada Tuning Guide | SM89资源和共享内存限制；实际launch仍读device属性 |
| [P11] | Fast Inference from Transformers via Speculative Decoding，arXiv `2211.17192` | proposal、target分布与拒绝校正的原始依据，不证明某个具体实现自动满足前提 |
| [P12] | RLD，arXiv `2611.37814` | 本轮仅摘要；不据此确认训练器或部署细节 |
| [P13] | Tacit官方文章 | 原文未完整读取，保留线索与方法启发，不用其性能数字 |
| [P14] | NVIDIA Compute Sanitizer文档 | 动态内存/同步等诊断；通过不等于所有输入的形式证明 |

补充固定源码入口：

- tqLLM：[device_caps](https://github.com/turbo-tan/tqllm/blob/04ec2c90dd6ff5cff1bdf2662d8aa97a01348f5b/src/core/device_caps.hpp)、[fn_state](https://github.com/turbo-tan/tqllm/blob/04ec2c90dd6ff5cff1bdf2662d8aa97a01348f5b/src/models/qwen/qwen4exp/fn_state.hpp)、[QSA](https://github.com/turbo-tan/tqllm/blob/04ec2c90dd6ff5cff1bdf2662d8aa97a01348f5b/src/models/qwen/qwen4exp/qwen4exp_qsa.cu)、[MTP](https://github.com/turbo-tan/tqllm/blob/04ec2c90dd6ff5cff1bdf2662d8aa97a01348f5b/src/models/qwen/qwen4exp/fn_mtp.cpp)。
- CurveK：[论文](https://arxiv.org/abs/2612.05252)、[固定controller](https://github.com/Alibaba-VELLDEPTH/CurveK/blob/cbe39e345e1dd1142846306a450c63d7f56e68b8/curvek_patches/vllm/v1/spec_decode/curvek_controller.py)。
- QiMeng：[固定指令定义](https://github.com/0o0o0o0osky/QiMeng-MegaKernel/blob/5360bcac7ee6554ecfa80a294ae0327cf70d5bfe/qimeng_megakernel/models/LLM/llama/llama3_2__1b/A100/single_batch/decode_schedule/instructions/instruction_defs.py)。
- Recurloop：[论文v1](https://arxiv.org/html/2612.03907v1)、[reference](https://github.com/zgcagi/Recurloop/blob/17a6560febb9a65b420f82b9eef97ee3e427bdb3/recurloop/reference.py)、[model](https://github.com/zgcagi/Recurloop/blob/17a6560febb9a65b420f82b9eef97ee3e427bdb3/recurloop/modeling_recurloop.py)。
- LoopExp：[geometry](https://github.com/10eit/LoopExp/blob/869a869828143ab8856209dc0dfe09ac32a73862/loop_transformer/geometry.py)、[README](https://github.com/10eit/LoopExp/blob/869a869828143ab8856209dc0dfe09ac32a73862/README.md)。
- TensorLean：[论文v1](https://arxiv.org/html/2612.05654v1)、[固定proof tree](https://github.com/TensorLean/TensorLean.proof/tree/bd08a97ffec877b8da0b5162ed0b47e9920fd7b2)。

### E.4 Basalt固定代码与PR

PR正文与状态是可变资料，本轮同时保存其head/merge identity。下表B07—B10代码固定在9de；它们不包含较晚#1341新增的量化实现。

| 标签 | 对象 | 用途 / blob或commit |
|---|---|---|
| [B01] | PR #1303与唯一JSON变更 | benchmark更新；merge `fb5945a3208863664524124014518fa8a9ec9524` |
| [B02] | PR #1296与关闭说明 | tap A/B、落地主线方式；主线tap commit `891bfb62582c62ff30b5079ce71b0fde894b32db` |
| [B03] | PR #1341 | drafter量化、容量、等placement、统计与已知漏计；merge `090fd529c97d72ca668ad8876f9cec2adb771e0a` |
| [B04] | 9de提交说明 | batch context commit及作者ABBA |
| [B05] | PR #1263 | 改动集合与架构优化背景；merge `052c8070b06a70b4288e078ddf3a7dcefef3966b` |
| [B06] | PR #1379 | 多卡条件与base单卡NVFP4首token已知问题；head `7536ec03ce6bfa8cb434b67064ef6d99769c30f6` |
| [B07] | `decode/verify/record_layer.cpp` | verify真实tap；`16e9d0d973d7e534e659e360c891d9d4cc21a075` |
| [B08] | `prefill/layer.cpp` | prefill真实tap；`893aaf9f04217ed5b2670ca3e3a759c1b837f151` |
| [B09] | `decode/verify/record_gdn.cpp`及gdn_window路径 | guaranteed-kept与replay边界；record blob `9ceec49d18e03dd6733e23a4cd38d86fbc2786cd` |
| [B10] | `kernels/hc_fused.cu` | host架构guard；`3bda838209faa43c7fba1855132aa31dcfc2b6b9` |

其他同一9de关键文件已用于交叉核对：`decode/dflash2.cpp` blob `b200c877969955edab99be0f7a4922a9582e666b`；`decode/verify/commit.cpp` blob `4de55da4740eb4dbb5987daad1ed39892a627c41`；`gdn_window.cu` blob `f775973f4c667169daa67bcbdeaea3186f78d17d`；`gdn_commit.cu` blob `76443e2d4164a1e5ed910805733bbc6acff508cf`；`hc8_gr.cu` blob `3d3e8a2c62fc9e43f886a5dd0c219a8983b1aad0`；`mid_chain.cu` blob `04060bef89f9686df5a7de4f3c10e54bda963a03`。这不构成全仓或所有shape的正确性证明。

### E.5 访问限制和证据降级

HF的Loop模型卡/配置及TQ模型卡，本轮未通过当前读取通路完整取得；具体资产以继承计划的revision和后续实际tensor检查为准。Tacit原文未完整读到；RLD仅确认摘要；LCP项目主页的当前代码开放状态未重新确认。因此对应附件数字、仓库可用性或训练细节不作为已核实前提。

公开repo能够读到源码，仍不代表训练checkpoint、依赖环境、模型权重或完整测试可在本机复现。本文已经把源码事实、作者结果与设计推算分开；后续正式回执继续保持这三类证据边界。

## 附录 F：关键架构决策与交接清单

### F.1 本版建议冻结的设计决策

| 决策 | 理由 | 何时允许改变 |
|---|---|---|
| Rust/CUDA正式推理，Python参考/训练 | 复用现有实现和性能路径 | 有具体缺口与迁移收益证据，再单独评估 |
| 物理weight与逻辑visit/state分离 | 权重共享不意味着状态共享 | 新训练模型明确改变状态协议时新增版本 |
| 初版请求级固定T | horizon/rem与历史状态一致 | D02真实闭环、补算与质量门通过 |
| 独立pass的GDN/QSA/indexer | 忠实原模型与可定位误差 | D03训练兼容与完整状态门通过 |
| 先eager、后有限graph | 保留透明oracle和首差定位 | 图获净收益且池内存、指针代际可靠 |
| 原StateTxn延伸到device | 事务只保留一个消费语义 | 优化commit可换实现，合同不降级 |
| SemanticPlan与KernelPlan分离 | 调度优化不混入模型定义 | 数学/精度发生变化时更新语义身份 |
| snapshot含producer实现指纹 | 同语义不保证持久浮点状态可互换 | 独立跨实现兼容门通过后登记白名单 |
| P1按敏感tensor白名单 | v187已推翻粗粒度全部Q8预算 | 新量化profile独立质量和容量验收 |
| 目标T与draft k分层 | 前者改变模型，后者优化验证 | 联合策略也必须保留目标/状态合同 |
| train/dev/calibration/final分离 | 防止反复探索污染采用结论 | 无例外；新增数据另设身份 |
| 形式工具可插拔、非交付前置 | 公开工具成熟度和适用范围有限 | 具体PoC证明收益后扩大覆盖 |

### F.2 实施者接手时的最小清单

- [ ] 读取最新台账与正在执行任务，确认本文快照之后的变化。
- [ ] 核对main/q4分支、binary与资产完整hash，不只看分支名字。
- [ ] 把待做LQ工作映射到已有Q4/QX/JU/LPW合同，避免重复任务或覆盖旧PASS。
- [ ] 完成或继承M1冻结门；任何缺证据项保持真实状态。
- [ ] 在新任务执行前固定reference、数据、门槛、预算与负控。
- [ ] 按最小前置接线：F03/F01→R00/R01→R02 Plain；spec另经F02/R02 Txn。
- [ ] 先验证真实短T2/T3容量，再选择P1/KV/graph/draft组合。
- [ ] 对每个候选记录“改变了数学、表示、kernel还是执行”，保留一键回到合格artifact的方法。
- [ ] 训练前完成T00；每次导出重新确认forward与资产身份。
- [ ] 最终只按已通过的T/profile/context/sampler范围登记capability和默认采用。

### F.3 本文交付结论

本版提供了从当前Qwen4接入、基础架构补全、固定Loop复现、4090性能与容量优化，到自有训练和长期研究的完整依赖设计；九份附件已逐项核实、取舍并映射到任务。它不改变当前执行队列，也不把设计中的模块写成已经实现。后续的第一目标是可核对的固定T2/T3执行与状态，再由真实质量、时间和显存证据决定哪条自有Loop路线值得持续投入。

---

## 引用链接

[L01]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/Qwen4_4090_Integration_Foundation_Plan_20261204.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/inkling-4090-lab-v3.0/research/20261204/qwen4-review.md
[L04]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/inkling-4090-lab-v3.0/AGENTS.md
[L05]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md
[L06]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/inkling-4090-lab-v3.0/tools/xm/xm00_contract.json
[L07]: https://github.com/lkyprogramer/CodexGame/blob/df8317ed59c936d5ba6c5291d9eee2b153ff8ac1/docs/inkling-4090-lab-v3.0/tools/q4/README.md
[E01]: https://github.com/lkyprogramer/inkling-4090-engine/blob/afaa8f789030997a8b4359a8dedff6891016c998/crates/model/src/qwen4/plan.rs
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/afaa8f789030997a8b4359a8dedff6891016c998/crates/model/src/qwen4/session.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/afaa8f789030997a8b4359a8dedff6891016c998/crates/kvcache/src/lib.rs
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/afaa8f789030997a8b4359a8dedff6891016c998/crates/model/src/qwen4/memory.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/afaa8f789030997a8b4359a8dedff6891016c998/crates/obs/src/lib.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/afaa8f789030997a8b4359a8dedff6891016c998/crates/model/src/qwen4/config.rs
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/2231cb1a2d38bac0dd187bf34268f11dc9258e96/crates/model/src/dspark.rs
[R01]: https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/src/looped_qwen_next/loop_math.py
[R02]: https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/vllm_looped_qwen4_exp/modeling_looped_qwen4_exp.py
[R03]: https://github.com/jasontitus/loopedqwen/blob/33bc0dacf2509f761767db10661c7701b78a5907/vllm_looped_qwen38/vllm_looped_qwen38/modeling_looped_qwen4_exp.py
[R04]: https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/docs/SUSHI_QWEN4_35B.md
[R05]: https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/docs/OPEN_CHANNEL_V4_GUIDE.md
[R06]: https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/docs/SCORECARD_QWEN4_35B.md
[R08]: https://github.com/beamivalice/sushi/blob/35dc854/src/qwen4/qwen4_config.zig
[P01]: https://github.com/turbo-tan/tqllm/releases/tag/v2.0.0
[P02]: https://arxiv.org/abs/2612.04363
[P03]: https://github.com/Alibaba-VELLDEPTH/CurveK/blob/cbe39e345e1dd1142846306a450c63d7f56e68b8/curvek_patches/vllm/v1/spec_decode/curvek_controller.py
[P04]: https://github.com/0o0o0o0osky/QiMeng-MegaKernel/blob/5360bcac7ee6554ecfa80a294ae0327cf70d5bfe/README.md
[P05]: https://arxiv.org/html/2612.03907v1
[P06]: https://github.com/10eit/LoopExp/blob/869a869828143ab8856209dc0dfe09ac32a73862/loop_transformer/transport.py
[P07]: https://arxiv.org/html/2509.23314v2
[P08]: https://github.com/TensorLean/TensorLean/blob/8526b213a29755afd798980847c16e758acb8c29/README.md
[P09]: https://github.com/facebookresearch/lean_kernel_verify/blob/5cbcd8c2cb50b40285cc526fb6b87c36cff5a656/README.md
[P10]: https://docs.nvidia.com/cuda/ada-tuning-guide/index.html
[P11]: https://arxiv.org/abs/2211.17192
[P12]: https://arxiv.org/abs/2611.37814
[P13]: https://tacitresearch.com/blog/proved-faster-machine-code/
[P14]: https://docs.nvidia.com/compute-sanitizer/ComputeSanitizer/index.html
[B01]: https://github.com/jesdga95/basalt/pull/1303
[B02]: https://github.com/jesdga95/basalt/pull/1296
[B03]: https://github.com/jesdga95/basalt/pull/1341
[B04]: https://github.com/jesdga95/basalt/commit/9de6226b27db59da9421bf021e37373701ac03d7
[B05]: https://github.com/jesdga95/basalt/pull/1263
[B06]: https://github.com/jesdga95/basalt/pull/1379
[B07]: https://github.com/jesdga95/basalt/blob/9de6226b27db59da9421bf021e37373701ac03d7/src/models/qwen4exp/decode/verify/record_layer.cpp
[B08]: https://github.com/jesdga95/basalt/blob/9de6226b27db59da9421bf021e37373701ac03d7/src/models/qwen4exp/prefill/layer.cpp
[B09]: https://github.com/jesdga95/basalt/blob/9de6226b27db59da9421bf021e37373701ac03d7/src/models/qwen4exp/decode/verify/record_gdn.cpp
[B10]: https://github.com/jesdga95/basalt/blob/9de6226b27db59da9421bf021e37373701ac03d7/src/models/qwen4exp/kernels/hc_fused.cu
