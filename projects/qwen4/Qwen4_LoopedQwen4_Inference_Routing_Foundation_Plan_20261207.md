# Qwen4 → Looped-Qwen4：Inference Routing × Dynamo × decodrs × Quasar × Infernix 底层架构与运行时后续优化方案

**文档版本：1.3 · Quasar 与 Infernix 源码联合调研完整修订版 · 2026-12-07（Asia/Shanghai）**  
**适用项目：** `lkyprogramer/inkling-4090-engine`，RTX 4090 / SM89，64 GB 主存。  
**定位：** 在 v1.2 完整方案上直接修改补充，保留 Qwen4、Loop、ISA、Perence × LoopedWSP、Inference Routing、Dynamo 与 decodrs 的有效结论；新增 Quasar 和 Infernix 固定源码审查，并将本项目执行依据更新到 Lab v3.0.228、已采用 daa294e4 与 Q4-14d 候选 540838b5。  
**执行属性：** 本文是设计和后续实验输入，不是新的执行台账，不改变现有任务顺序、默认参数、生产服务或 GPU 队列。本文没有运行新的 4090 实验。  
**核心结论：** 当前已经具备普通 Qwen4 和固定 T 循环的执行地基。后续建设重点是：**可核验的配置与协议身份、真实资源准入、完整混合状态复用、可取消且有界的请求生命周期、受所有权保护的搬运、可校准的成本决策，以及自有循环模型的质量验证。** decodrs 提供 verify 记录、融合与 Graph 的局部实现参照；Quasar 补充按阶段和硬件分派、依赖补丁治理与多平面缓存搬运；Infernix 补充完整状态镜像、请求提交、成本反馈、持久恢复和 Loop adapter 的具体边界。最优先的增量是把这些机制落入已有合同，并用当前阶段成本决定实施顺序。

---

## 阅读导航

- **先看决策：** 第 0–3 节。
- **架构与依赖：** 第 4–7 节。
- **成本、资源与服务：** 第 8–10 节。
- **缓存、搬运、专家驻留：** 第 11–12 节。
- **投机与循环：** 第 13–14 节。
- **内核、Graph 与验收：** 第 15–16 节。
- **不干扰当前计划的实施顺序：** 第 17–18 节。
- **状态合同、实验清单和来源：** 第 19–22 节。
- **保留的 Dynamo 增补：** 0.4、3.3–3.4、4.4、7.6、8.6–8.7、9.7、10.5–10.7、11.8–11.9、12.7–12.8。
- **保留的 decodrs 核心修订：** 0.5、1.5、2.4、3.5、5.7、6.7、7.7–7.8、8.8、9.8、10.8、11.10–11.11、12.9、13.7、14.9、15.6–15.7、16.8。
- **本版 Quasar / Infernix 核心修订：** 0.6、1.6、2.5、3.6–3.7、4.5、5.8、6.8、7.9、8.9、9.9、10.9、11.12–11.15、12.10、13.8–13.9、14.10–14.12、15.8–15.9、16.9–16.10。
- **完整工作卡与验收：** IR-01—IR-48；本版实施窗口、增量卡、合同、实验矩阵与 ADR 见 17.8、18.9、19.9、20.8、21.7，新增固定来源见 22.9–22.10。所有 IR 编号均为方案索引，不是新增执行队列。

## 0. 决策摘要

### 0.1 需要调整的判断

前一轮文章解读提出了性能模型、统一资源管理、逻辑上的 Prefill/Decode 分工和自适应策略。这些方向仍有价值，但对照最新代码后，应收紧为以下六项具体决定：

1. **继续扩展已有基础，不另造一套引擎框架。** `ExecutionPlan` 已驱动真实 Session；设备事务、固定 Loop、性能账本和首批 KernelContract 已有验证。新的工作必须落在这些接口上。
2. **Q4-14a/b/c 均已 PASS，当前已采用 daa294e4；Q4-14d 的 P1 prefill 已完成 D0，正式验收 RUNNING，候选为 540838b5。** GPU greedy、verify 归组和 prefill 排序均不再是新待办。v228 推荐先运行 Q4-14d 再开展 R03，同时明确 R03 不依赖 14d；动态 k 沿现任务推进。MTP 保持可选，默认 DFlash2；DMTP 维持 DEFERRED，D0 不开工。[L18] · [L19] · [L20] · [E32]
3. **先把测量与资源约束变成执行前的规则。** 目前“有 MemoryPlan”还不等于“每次分配都经过预算”；“有性能账本”也不等于“有可用来选策略的最新成本表”。
4. **状态管理优先于跨层存储。** Qwen4 的状态包括 QSA、GDN、PLE、投机状态和循环 visit 状态；只保存 KV 不能恢复会话。
5. **先做请求边界的固定配置选择。** 普通 Qwen4、T2、T3、不同精度、不同草稿分别有自己的合法组合。逐 token 改深度与会话中途切模型，需要额外的状态转换和质量证据。
6. **最终目标是自有 Looped-Qwen4 的质量与成本优势。** 已跑通固定 Loop 并不等于更会解题；LQ-R03 仍未执行。训练、动态深度、LoopCD 和跨 pass 状态共享要分别验证，不以 TPS 替代能力结论。[L01] · [E01] · [E02]

### 0.2 推荐的后续投入顺序

| 顺序 | 工作 | 主要解决的问题 | 挂靠 |
|---|---|---|---|
| 第一批，零 GPU 准备 | 配置与制品身份、能力表、完整峰值公式、回执兼容扩展 | 无法准确判断“运行了什么、能不能放下” | LQ-F03、F04、NISA-01、`obs` |
| 当前队列自然推进 | Q4-14d 冻结验收及 Q4-14 剩余工作；R03 按 v228 推荐顺序推进 | prefill 算术的质量/收益、更新后的策略成本与循环价值 | Q4-14、LQ-R03 |
| 随既有优化落地 | P1-Q8D 容量路线、已有 P1 prefill 后续热点、必要 Graph 与小范围内核优化 | 资产容量与每阶段实际成本分别核算 | 既有 PW-06 / PW-07、LQ-P |
| 服务基础 | 薄 Backend + ProtocolAdapter、单活跃会话、多轮增量、有界输出 | 从 CLI 正确性进入真实使用 | Q4-15 / LQ-A00 |
| 状态复用基础 | 完整 checkpoint、前缀索引 | 避免重复 prefill，支持会话恢复 | F02/F03、P05/QX-01 |
| 条件性容量优化 | RAM 状态恢复、NVMe 冷缓存、专家 paging | 真实会话重算或容量压力 | 既有状态/存储方向的子任务 |
| 循环融合 | Loop-aware draft、训练与固定深度选择 | 让循环收益转为可交付收益 | LQ-S、T、D |
| 当前策略与后置扩展 | Q4-14 同 target 策略按现队列推进；跨 T/profile/驻留的统一选择后置 | 减少手工配置，避免策略超出支持域 | Q4-14、LQ-D02、A00 |

“零 GPU”只表示不占加速卡；若在同一台主机执行 CPU 参考、解包、压缩或构建，也可能影响 GPU 计时。因此仍需与正式性能窗口隔离。

### 0.3 本文不把哪些东西列为近期前置

跨机全局 Router、物理 PD 分离、Dynamo/Mooncake/MoRI 整套依赖、直接 SASS 工具链、跨模型隐状态映射、所有资源同时自适应，以及一个全新的通用编译器，都不作为 Qwen4 或 Loop 接入的前置条件。它们可独立研究，但必须由本项目的瓶颈和验证结果触发。

### 0.4 v1.1 的主要修订：Dynamo 的协议价值落到本地引擎

v1.1 修订时完整阅读七页 Dynamo 架构 PDF，并对照官方 v1.7.1 文档、固定版本源码和本项目最新台账。原有 0–22 节与 IR-01—IR-24 全部保留、按最新证据更新；IR-25—IR-32 只是原工作卡的细化索引，不建立第二条执行队列。

**最值得增加的不是一个分布式部署，而是五项运行保证：**

1. 模型协议、执行目标、请求尝试和 Session generation 能对上；
2. 排队、输出、取消和 drain 有明确边界，慢客户端不会困住唯一 GPU owner；
3. 缓存目录只提供候选，状态 owner 在执行前确认完整镜像并授予 lease；
4. 预测命中可以降低成本评分，真实准入仍由资源预留决定；
5. 搬运完成、混合状态安装完成和对外可用分别确认，失败时不暴露半成品。

正文中的 Backend、ModelProtocolAdapter、RequestContext、StateCatalog、TransferTicket 都是**建议合同**，不是本次已经新增的 crate 或 API。第 3.3–3.4 节解释 PDF 的价值与错误；第 4–12 节给出集成设计；第 17.6、18.7、20.6 节给出挂靠、工作卡和故障验收。原有 Loop 质量、训练、草稿和数值验证前置继续有效。[D01] · [L01]

---

### 0.5 v1.2 的增量决定：借鉴 decodrs 的局部实现与验证方法

**值得借鉴，而且比 Dynamo 更接近本项目执行层；但其发布结果不足以支持整体替换。** 固定源码中可以确认 Qwen4、HC/GDN 专用内核、DFlash2 验证回滚、Graph 路径、混合状态调度和专家缓存的实现；这些功能存在于不同模式，不能合并成一个已经验证的全功能组合。[C01] · [C12] · [C13] · [C25]

本次新增八项细化决定：

1. **把 verify record 当作正式输出布局。** 在已有 PW05 上研究投影直接写入每个 visit 的记录区，减少当前 GDN 两次中间 D2D；不重新实施 state-only。
2. **融合先守住本项目的算术。** HC/GDN 的可借鉴点是减少重复读写、launch 与临时量；decodrs 的 Q8/int8 路径不能替代当前 BF16/f32 合同而仍称 C0。
3. **Graph 同时记录命中和未命中原因。** 资源地址、shape、record 生命周期、计数器复位、paging 模式都进入合同，避免开关开启却没有实际 replay。
4. **前缀复用增加一个较小的起步方案。** 可先做同 Session、同配置、上一条已提交前缀的复用；它必须覆盖 QSA/GDN/PLE，以及已启用且需要保存的 draft 状态；未保存的派生状态须有确定重建合同，不能靠截短长度恢复。
5. **专家缓存以容量净收益立项。** CPU LRU、专家上传、槽位重映射和关闭 Graph 的机会成本一并计入，不能只报告释放了多少 GiB。
6. **采样保证拆开写。** greedy 一致、目标分布一致、同 seed 逐 token 一致、独立模型参考一致是四项不同结论；deterministic draft 的验证算法不是任意 proposal 的通用证明。
7. **把终止原因提升为类型化状态。** EOS、用户 stop、取消、输出上限、上下文不足与普通继续必须区分；只有上下文不足以容纳完整投机块时才允许进入单 token tail。
8. **把外部项目的局限变成自己的验收项。** GPU 测试可能跳过、配置指纹不等于准确性、Qwen4 外部参考仍 provisional、HTTP 输出未全链路有界，都不作为降低本项目门槛的理由。

IR-33—IR-40 只细化既有 IR-02/08/09/14/16/17/18/24/25/26，不改当前 Q4-14d 的冻结合同，不重开已结案的 PW04/PW05/Q4-14a/b/c，不新增 R03/T00/S00 的前置。decodrs 的 3090 吞吐不能与本项目约 318 tok/s 的 a1 结果直接排名。每个候选均先写清受影响的路径、数值类别、资源增量、退出条件，再进入原任务的合适窗口。[L14] · [L15] · [C02]

### 0.6 v1.3 的联合修订决定：两套实现，八项可落地增量

**Quasar 的价值主要在阶段化执行、数值/硬件分派和部署证据；Infernix 的价值主要在完整会话状态、资源事务、成本反馈和 Loop 的具体实现约束。** 两者都不适合作为当前 4090 引擎的整体替换：Quasar 主优化面向 Blackwell SM12x，24 GB Qwen4 配置在其规划器中不满足容量条件；Infernix 的公共 Engine 入口直接拒绝非 SM120 设备。本版吸收机制，在现有 Rust/CUDA、ExecutionPlan、Session、F02/F03、NISA/KC 和薄服务之上增量实现。[Q04] · [Q08] · [I02]

| 决定 | 本版新增的实质内容 | 现有挂靠 |
|---|---|---|
| 执行身份从一个 profile 扩展为正交事实 | 权重/状态格式、prefill 算术、实际 kernel、shape selector、phase/历史来源分别记录 | IR-01/02/18/40；新增 IR-41 |
| 完整状态可分块搬运，整体才可发布 | KV codes/scales/index 与 GDN/PLE/QSA tails、visit、draft frontier、输出/RNG 状态有独立描述和共同提交点 | F02/F03、IR-09/10/27/28；IR-42 |
| 缓存收益按可恢复 frontier 衡量 | 语义边界快照、MTP continuation 的 COW、热恢复与冷重算的数值合同 | IR-36、IR-27/28；IR-43 |
| 自适应策略先确定统计是否合法 | proposal/verify/accept/commit 长度分开，未观察后缀不计拒绝，成本按路径校准，当前样本条件化的宽度选择独立审计 | Q4-14、IR-05/08/38；IR-44 |
| 临时内存和 Graph 真正归 owner | 分段 shape 的最坏 workspace、跨 stream 独占、capture/retired generation 联合预算 | IR-03/16/35；IR-45 |
| 启动与持久化也进入资源合同 | 按 feature 只加载必要资产、bounded staging、manifest 与校验、写入完成后原子发布 | IR-02/10/22/40；IR-46 |
| Loop 优化按数学变化拆开 | 固定 T、非零 adapter、Loop-aware draft、PromptSplit 分别评估；普通 Loop 正确性不替代质量 | R03、T00/T01/T02、S00；IR-47 |
| 缺证据不能被比较器判为收益 | 必需实验 cell、兼容 manifest、实际返回 token、冷暖/阶段时间、质量与失败样本完整性 | IR-24/30/40；IR-48 |

**近期重点仍是当前 14d 合同、R03 的价值证据，以及可独立准备的身份/资源/服务合同。** 缓存、Graph、非零 LoRA、NVFP4 KV、DMTP 和多请求调度都不是这些任务的新前置。IR-41—48 是原工作卡的细化索引，不是八个立即执行的新项目。

## 1. 调研截点与证据规则

### 1.1 本次固定审查版本

| 对象 | 本次读到的版本 | 用途 |
|---|---|---|
| 主体源码审查基线 | `inkling-4090-engine/q4-m0 @ ccdbc53ee24b0534f90afd88686648845e86b879` | 首轮完整关键路径审查 |
| 上一版定稿源码 | `q4-m0 @ b2af17071102e6aba862d6109e48124925393304` | GPU greedy的首轮增量审查基线 |
| 当前采用的 Qwen4 二进制 | `astral-q4-daa294e4`，源码 `daa294e45b8816b88498872dcf9d858de5add12e` | Q4-14c 正式 PASS 后的采用默认 |
| 本次 Qwen4 源码候选 | `q4-m0 @ 540838b51ddc4e471d352ecb7a9392ea9222e174` | Q4-14d P1 prefill D0 已实现，正式验收运行中，开关默认关闭 |
| 引擎主分支 | `main @ 2231cb1a2d38bac0dd187bf34268f11dc9258e96` | 确认开发分支与现主线不同 |
| 权威台账 | `CodexGame/4090-report @ 6a61908a406e67d8e76e03259c744a1bf8ec8502` | 当前任务、合同、结果、queue 2026-12-06r |
| Lab 版本 | README 标记 `v3.0.228` | v1.2 的 v226 截点之后补读 v227–v228 |
| 最新已确认 CI 修复 | PR #2，合入 `q4-m0`；2026-12-06 12:21:25 +08:00 | 已修复格式检查，不应重复建议删除 CI |
| 当前公开循环资产 | `sliderforthewin/Looped-Qwen4-35B-A3B @ 7b08957d` | R00 已核验的复现对象 |

本次台账提交时间为 **2026-12-07 07:55:36 +08:00**；已采用的 daa294e4 提交于 05:55:11，Q4-14d 候选 540838b5 提交于 07:37:14。包内版本标题仍写 2026-12-06，本文保留其标识。v1.2 的 f0aa87cf/v226 是历史截点；这里的“当前”仅指本次固定版本，不预测后续分支变化。实现、探索数据、正式 PASS、实验采用与二进制默认分开记录。[L18] · [L19] · [L24] · [E26] · [E32]

### 1.2 本次实际审查范围

上一版读取了 Qwen4 的 `session / plan / memory / weights / loop_ref / draft / mtp_ref`，以及 `kvcache`、`obs`、`gpu`、`mem`、`api`、`runtime`、`sched`、构建配置与 CI 的关键文件，并核对PW04、PW05、R02b、Q4-13M结构化结果、P00性能账本、GPU greedy增量和DMTP暂缓依据。v1.2 已补读 v225–v226、Q4-14a/b 结果与 verify/prefill 归组；本次补读 v227–v228、14c 正式结果及 STATUS、14d 检查器/队列/测试和 540 的 Session/ops/CLI/CUDA 增量。此前四份方案继续用于边界与依赖对照。[L14] · [L15] · [L16] · [E25] · [E26] [L18] · [E32]

本次没有连接用户的 4090 主机，没有检查机器上的运行进程，也没有重跑性能或质量测试。以下区分始终有效：

- **代码事实：** 固定 SHA 下能够看到的实现、入口限制、类型和依赖。
- **已有测量：** 本次读到的台账及归档回执；不是本次重新测量。
- **设计推导：** 基于当前实现提出的增量方案。
- **待验证：** 性能、质量、容量或状态兼容性尚无本机合格回执。
- **外部证据：** 其他作者、模型和硬件上的结果，只用于提出假设。

### 1.3 与既有四份方案的关系

| 已有方案 | 继续保留 | 本文增量 |
|---|---|---|
| 12-04 Qwen4 接入基础方案 [P01] | 自有 Rust/CUDA 后端、NVFP4 主线、独立参考与薄服务 | 以 M1 已收口更新状态；补配置能力表与服务接线 |
| 12-05 Qwen4→Loop 基础演进方案 [P02] | visit/state 分离、固定 T、训练与动态深度的先后关系 | R00/R01/R02/R02b 已完成；重点转向 R03 与合法切换 |
| 12-06 SM89/ISA 方案 [P03] | 制品可追溯、实际 kernel 命中、资源合同 | 复用 NISA-01；把有效算术、预算和图身份接到运行配置 |
| 12-06 Perence×LoopedWSP 方案 [P04] | C0/C1/C2、state-only、性能与模型实验分开 | PW04/PW05 已完成；刷新成本，补混合前缀恢复与资源准入 |

本文不会把这四份文档中的全部候选重新编号为“新发现”。后面的 IR 编号只是本文工作卡索引，正式实施时仍归入 `07_tasks.md` 已有条目。

### 1.4 台账中的历史文字如何处理

最新台账有三处需要按版本记录理解：

- Q4-13M 行仍有“目前没有 MTP 实现”的历史句子，但v220记录实现与运行合同，v222正式判 **PASS**；有效状态是“正确性通过、保持可选、不改默认”。
- LQ-F03 大标题仍是 NOT_RUN，但其 NISA-01 与状态分配对账子门已经 PASS；正确描述是**部分基础已完成，完整资源闭环尚未完成**。
- Q4-14 保留早期候选与冒烟文字；v225/v226/v227 已分别判 14a/b/c PASS，当前采用 daa294e4，RUNNING 的是 v228 Q4-14d。应按最新 verdict 和采用记录取状态，不能从旧段落倒退。[L18] · [L19]

今后可为每个任务增加机器可读的最新 verdict 索引，并保留历史段落。这样检索旧句子时不会误判，不需要删除 FAIL 或改写历史。[L01]

---

### 1.5 decodrs 的固定版本、审查范围和证据等级

| 对象 | 固定值 / 本次处理 |
|---|---|
| 外部项目 | `lingster/decodrs`，默认分支 `main` |
| 本次 SHA | `4606b8310fb4013035fc9767050d6e68d9fe1b99` |
| 提交时间 | 2026-12-07 01:45:48 +08:00；该提交更新 serving engines 比较文档 |
| 实际审查 | Rust crate 边界、CUDA/PTX 构建、Qwen4 batch/arena/rollback、DFlash session、HC/GDN/GEMV/QSA、scheduler allocator/tree、专家 paging、sampler、chat/parser、HTTP 生命周期、关键测试和 benchmark/converter |
| v1.2 当时的项目截点 | `daa294e4` 候选、`43125264 / v3.0.226`、采用 `f0aa87cf`；本版当前状态已按 1.1 更新，保留此行为研究历史 |
| 没有执行 | 未构建/运行 decodrs，未下载模型权重，未连接 4090、启动 benchmark 或修改项目仓库 |

外部数据分别标为：**源码可确认**、**作者报告**、**静态风险推断**、**本项目建议**。作者自述的 sanitizer、数值测试、吞吐与内存结果不提升为本次复现；仓库中存在测试文件不等于所有测试在该 SHA、该模型和该设备上实际运行。文档中的历史 kernel/launch 数据还要保留它自己的模型和提交条件。[C02] · [C03] · [C36]

本次借鉴定位是“实现参照与独立对照来源”。decodrs 不能充当本项目唯一 correctness oracle；它自己的 Qwen4 路径与 llama.cpp 外部参考尚有未通过项。也不将其普通 Qwen4 能力外推为 Looped-Qwen4、LoopCD、非零 LoRA 或 Loop-aware draft 的验证证据。[C03]

### 1.6 Quasar / Infernix 的固定版本和审查边界

| 对象 | 本次固定版本 | 已审查的核心范围 |
|---|---|---|
| Quasar v0.17.0 | `d48a36b6f713c8df7323cf09805e6561825546ab`，2026-12-07 08:40:43 +08:00 | 20 个顺序补丁中的模型/内核/状态/服务路径、原生 CUDA 与 Triton、依赖/启动、HiCache、Adaptive DFlash2/DMTP、CLI/bench/测试 |
| Quasar 固定的 SGLang | `3f85a4d36a7c8ba06847b25a3ed042e4479e9699` | 作为补丁基底；定向核对 DFlash worker 的采样与实际 Q 处理 |
| Infernix main | `ec64030886d223e953c2d341a74235d3805271d0`，2026-12-07 06:36:16 +08:00 | Engine/Program 边界、Qwen4Exp 的 prefix/state/persist、在线成本与 spec、Loop/adapter/PromptSplit、量化/Graph、质量与复现测试 |
| 用户项目增量 | `540838b51ddc4e471d352ecb7a9392ea9222e174` / v228 | 与 daa/v226 对照：14c 正式结果、14d 实现和冻结合同、MemoryPlan 未覆盖的增量 |
| 保留研究 | Inference Routing、Dynamo、decodrs | 原文有效内容全部保留；不把旧截点称为当前新测量 |

上述来源均为作者仓库、固定代码或原始台账。Quasar 的 ARCHITECTURE 仍有“17 patches”历史文字，但本次树中是 0001—0020 共 20 个；个别 Docker 注释/示例版本也落后于 pyproject。这类差异要求以固定 source manifest 和实际入口为准。[Q01] · [Q02] · [Q03] · [Q47] · [I01] · [E32]

本次没有构建外部项目、应用整套 SGLang 补丁、下载权重或运行 GPU。源码存在、静态接线可确认、作者报告、仓库测试存在、本机正式通过，分别是不同证据级别。Infernix 的 `qwen4_exp` 同时承载不同模型配置，不能从目录名推断每项结果都是 Qwen4-35B；Quasar benchmark 的 `C1/C4` 是并发数，`T=0/0.7` 是温度，均不同于本文 C0/C1/C2 分类和 Loop 的 pass 数。[I03] · [Q45]

## 2. 项目实际进度：已经有什么，尚缺什么

### 2.1 能力与验证矩阵

| 能力 | 截点状态 | 本文判断 |
|---|---|---|
| Qwen4 M1，Q4-10a/b/c | PASS，v196 | 不再把普通主干接入当作未开始 |
| ExecutionPlan 驱动 Session | LQ-F01 PASS | 复用 visit executor，禁止另建循环执行器 |
| 设备级事务 | Q4-12 = LQ-F02 PASS | 已覆盖快照、回滚、接受前缀恢复 |
| 设备状态逐项账本 | F03 子门 PASS | 状态精确，完整峰值仍有缺口 |
| 制品与实际 symbol | NISA-01 PASS | 扩展清单，不重复搭建 |
| 首批 KernelContract | KC01–03 PASS | 新内核需补合同，不沿用旧 kernel 的全部证明 |
| DFlash2 取点和端到端贪心 | Q4-11 / Q4-13 PASS | P0 eager 的已验证路径 |
| 固定 Loop 资产与数学 | R00 PASS | 已有公开 Qwen4 循环资产，不能误写成尚无模型 |
| 固定 T1/T2/T3 | R01 复核 PASS | 已具备执行正确性基础 |
| Loop 状态与故障检测 | R02 PASS | 含循环事务，不等于任务能力通过 |
| 路由近并列的因果证据 | R02b PASS，v218 | 不能再把异常都泛称为“正常路由翻转” |
| 分阶段性能账本 | P00 复核 PASS | 历史成本需要随PW04/PW05及Q4-14a/b的采用更新 |
| BF16 多行 GEMV | PW04 PASS，默认 `8:2048` | 已解决的收益不再预测一遍 |
| state-only commit | PW05 PASS，默认开启 | 部分接受不再回放整个网络 |
| 原生 MTP | Q4-13M PASS，v222 | v222对照未胜DFlash2；采用状态仍为可选 |
| DMTP | Q4-13D DEFERRED，v224 | D0不开工；满足重开门才恢复原合同 |
| GPU greedy与token-ID回传 | Q4-14a PASS，v225 | 已正式采用，不再重复安排实现或验收 |
| verify NVFP4 专家归组 | Q4-14b PASS，v226 | 已包含在 daa294e4 采用路径 |
| prefill 专家排序 | Q4-14c PASS，v227，62 条正式运行 | daa294e4 已采用，三条长提示 prefill 正式降时约 14.8% / 15.1% / 15.0% |
| P1 prefill 算术 | Q4-14d D0 完成，v228 正式 RUNNING | 540 opt-in，BF16 权重不变；TF32 dense / f16 MoE 不等于 Q8D 容量路线 |
| Q4-14动态k | 沿既定依赖，基于优化后成本确定 | 旧轨迹模拟不是当前策略实测 |
| 固定 Loop 能力基线 | R03 NOT_RUN | 是迈向自有 Loop 的关键研究门 |
| P1-Q8D / P2 容量方案 | 静态规划和部分基础仍待实际 Session 接通 | 与已实现的 P1 prefill 算术选择分开，不能凭同名宣称容量完成 |
| Qwen4 CUDA Graph | 通用 Graph 原语存在；Qwen4 Session 仍 eager | 后续接线与资源验收 |
| Qwen4 HTTP 服务 | 现 API 仍绑定 Inkling | Q4-15 薄适配有实际必要 |
| Qwen4 continuous batching | 未建立 | `sched` 仍为占位，不能沿用泛型原型宣称已支持 |
| Loop + DFlash2 / MTP | 当前 attach 入口明确拒绝 | 独立接口与状态验证任务 |
| LoopCD 非零参数、非零 LoRA B | 当前受限制或拒绝 | 不能通过解除检查宣称支持 |

依据为固定源码与当前台账；其中 PASS 的覆盖范围沿用原合同，不扩展到未测长度、采样模式、并发、精度或服务场景。[L01] · [E01] · [E07] · [E08] · [E09] · [E10]

### 2.2 最新已验证性能改变了优化排序

以下先保留PW05在v219的正式历史对照：四条提示、每臂五轮交替、单请求、贪心、P0 eager、DFlash2 k=7，并按**实际返回 token**计时。该表解释state-only的独立收益，不代表采用Q4-14a/b后的当前耗时。[L04]

| 提示 | 完整回放 ms/token | state-only ms/token | 耗时降低 | state-only 相对 plain 的速度 |
|---|---:|---:|---:|---:|
| a1 | 4.51 | 3.79 | 16.1% | 2.49× |
| a2 | 6.41 | 4.86 | 24.2% | 1.94× |
| a3 | 8.73 | 6.28 | 28.1% | 1.50× |
| l，6,144 token | 7.32 | 5.33 | 27.2% | 1.81× |

部分接受时 commit 中位数已降至约 0.69–0.72 ms；verify 增加约 0.08–0.12 ms。新增记录占用使峰值增加 12–14 MiB。四提示证明这条执行改写有收益，但不是完整 Coding Agent 或 100K+ 长上下文成绩。

**因此：**

- 旧的 9–11 ms commit、约 9 ms 草稿和 27–30 ms verify 是历史瓶颈解释，不能继续当成当前成本。
- 旧 sweep 得出的最佳 k 不能直接设为默认；PW05 后必须重新测量。
- 后续采用基线包含 PW04/PW05 与 Q4-14a/b/c，即 daa294e4；14d 只有正式 PASS 后才按 v228 的条件采用规则更新实验配置。已完成的 argmax、verify 归组与 prefill 排序不重复计为未来收益。
- `ccdbc53e` 的state-only默认切换当时没有单独重跑PW05 S段；v222的Q4-13M已用同一二进制覆盖DFlash2/StateOnly S臂并PASS。历史待测项已闭合，不再写成当前缺口。[L01] · [L02] · [L10]

v225/v226又完成两项正式对照。下表的Q4-14a比较b2af1707与ccdbc53e，Q4-14b比较同一f0aa87cf二进制的grouped off/on；每个提示都是五轮交错的耗时降低中位数。两列不能相加，也不构成一次新的组合实验。[L14] · [L15]

| 提示 | Q4-14a spec耗时降低 | Q4-14b spec耗时降低 | f0aa87cf grouped-on的spec ms/token |
|---|---:|---:|---:|
| a1 | 14.9% | 2.9% | 3.142 |
| a2 | 13.2% | 2.6% | 4.133 |
| a3 | 11.5% | 2.9% | 5.379 |
| l，6,144 token | 12.2% | 2.5% | 4.565 |

Q4-14a的54条、Q4-14b的50条运行均rc=0，错误列表为空，逐位/逐token要求通过。前者plain降时约5.3%，后者verify降时约3%、plain基本不变；当时 f0aa87cf 的 a1 约 318 spec tok/s；当前采用已推进到 daa294e4。这些结果仍只覆盖各自冻结负载。[L01] · [L14] · [L15] [L18] · [L20]

当前决策还需保留四项限制：

- **MTP通过但不改默认。** 在ccdbc53e、v222的历史对照中，最佳固定depth=2的MTP/DFlash2每返回token耗时几何均值为1.364；6,144-token提示为6.62对5.33 ms/token。它不是 daa294e4 或 540838b5 下重新测出的性能比，也不能据此判断≥32K未测场景；MTP的采用状态仍为可选。[L10] · [L01]
- **动态k余量缩小。** v222用state-only实测成本和旧接受轨迹模拟出最佳固定k预计改善0–6.7%、动态策略空间约5%。它们不是当前策略实测；Q4-14a/b已改变成本，应沿Q4-14原任务刷新，原10–16%预测不能沿用。[L01] · [L02]
- **GPU greedy与verify归组已闭合，剩余同步仍需证据。** 接受前缀比较仍在CPU，完整GPU logits buffer与同步保留；这些才是后续候选，不重做已通过的argmax。[E23] · [E25] · [L14] · [L15]
- **14c 的正式速度收益不等于容量改善。** v227 已通过约 15% 的 prefill 降时，12K 峰值仍为 23,730 MiB。P0+DFlash2 的 54,422-token OOM 保留为该组合的事实；新 14d 不压缩权重或 KV，moe/all 还增加 scratch，不能宣称解决该 OOM。32K/65K 投机桶仍先做对应组合预算。[L18] · [L20] · [L21] · [E33]

### 2.3 当前最明确的六个架构缺口

1. **配置事实分散。** 权重、plan、draft、精度、环境开关、实际 kernel、回执字段之间还缺少一个可核对的完整配置对象。
2. **预算没有完全接管分配。** `MemoryPlan::fits()` 能判断静态计划，Session 仍直接创建多个 `DeviceBuffer`，attach 草稿和首次事务还会新增分配。
3. **已有事务主要解决单次执行的正确性。** 跨请求 checkpoint、状态镜像、前缀索引和持久化的完整协议尚需建设。
4. **草稿与目标的组合约束不够集中。** 当前使用多个Option和入口检查；现有两条草稿路径就值得统一拒绝逻辑，未来若DMTP重开再扩展合法组合。
5. **Qwen4 的服务入口没有和 CLI 统一。** 现 API 的Session、模板和输出parser绑定Inkling，泛型runtime是另一条原型；输入排队虽有界，输出通道仍无界。先补薄Backend/协议适配与生命周期，不急于统一框架。[E27] · [E29]
6. **Loop 能力和策略证据不足。** T1/T2/T3 正确执行已经成立，实际任务收益、成本互补和动态选择仍须 R03 及后续实验回答。[E01] · [E03] · [E04] · [E07] · [E08] · [E09]

---

### 2.4 decodrs 与本项目的能力对照：识别增量，避免重复立项

| 方向 | decodrs 固定源码中的事实 | 本项目实际 | 本次应吸收的增量 |
|---|---|---|---|
| state-only rollback | 备份 recurrent/conv 状态，部分接受只恢复/重放 PLE、GDN | PW05 已 PASS | record 直写、布局和 Graph 合同；不重复做 state-only |
| verify 记录 | 部分投影直接写专用 rollback buffer，其他记录仍需 copy kernel | GDN `qkvz / ab` 目前先落 scratch 再复制到 visit record | 减少确定存在的复制，其他 copy 分项量测 |
| HC 专用融合 | 支持格式/形状内合并 down epilogue、up post | P0 的 BF16/f32 算术、已通过数值合同 | 先保持原算术做融合；量化/FP16 路径进入独立数值合同，沿用既有 C1/C2 分类 |
| 小批量 GEMV / Split-K | 基于特定量化格式和 int8 激活的专用 dispatch | PW04 已优化多行 BF16；专家归组已采用 | 针对剩余形状研究资源与复用，不能重复计 PW04/Q4-14b 收益 |
| QSA Tensor Core | two-part FP16 近似路径，默认关闭 | 当前敏感路径与 R02b 有明确合同 | 作为独立数值候选；不设为默认、不套用其 auto 阈值 |
| target Graph | 小形状 pass replay；capture/profile/paging 等影响可用性 | 有通用 Graph 原语，Qwen4 Session 尚 eager | 明确实际 capture/replay 边界、资源所有权和回退原因 |
| DFlash 与 scheduler | 开 DFlash 时使用单个 `Mutex<DFlashSession>`；普通 Qwen4 才走 scheduler | 单活服务尚待薄适配，batching 未建立 | 证明先做单活服务可成立，不把两条外部路径拼成一个能力 |
| 前缀缓存 | DFlash 最近前缀缓存；普通调度器另有页/slot 树 | 完整镜像和自动 prefix cache 尚未建立 | 先小范围 committed-prefix 复用，再做目录/树 |
| 专家 paging | 可选 host 预打包 + GPU LRU slots；会停用相应 target pass replay | 先完成已有容量与 P1-Q8D 路线 | 用完整关键路径评估条件性容量方案 |
| HTTP 与协议 | 分层清楚、有 fixture；事件通道仍有无界部分 | 当前 API 绑定 Inkling，输出无界 | 借协议分层与 fixture，继续落实 v1.1 的有界输出/取消 |

这些是源码对照和设计判断，不是双方性能测评。相同模型名字并不确保权重、量化、dense trunk、LM head、草稿或采样语义相同。[E01] · [L09] · [L04] · [C06] · [C08] · [C11] · [C12] · [C13] · [C14] · [C16] · [C21] · [C25] · [C27]

### 2.5 v227–v228 的真实增量：14c 已采用，14d 仍在原合同验收

**Q4-14c 已完成 62 条正式运行且 PASS。** K/X/R/M/S/P 各错误列表为空，采用二进制更新为 daa294e4，`moe_sort=true`。三条长提示的结果如下；统计量是逐轮降时比值的中位数，不用两列耗时中位数重新计算替代。[L18] · [L20] · [L21]

| 提示 | off prefill 中位耗时 | on prefill 中位耗时 | 正式中位降时 |
|---|---:|---:|---:|
| l，6,144 tokens | 7,988.06 ms | 6,799.53 ms | 14.837% |
| e3_8k，8,539 tokens | 11,237.90 ms | 9,537.45 ms | 15.075% |
| e3_12k，12,000 tokens | 15,844.27 ms | 13,475.21 ms | 14.978% |

plain/spec decode 的每返回 token 降时范围为 −0.154% 至 +0.246%，通过原 ≥−1% 门；12K 峰值仍为 23,730 MiB。14c 与此前 14a/b 的不同阶段收益不能相加成新的组合成绩。[L20]

**14d 是已有工作，不再新立“接入 Tensor Core prefill”任务。** 540 保留 BF16 dense 权重：dense 的 f32 activation 进入 TF32、f32 累加；MoE 复用 14c 排序生成 work items，以 f16 activation 和解码后的 f16 expert 值进入既有 GEMM。router 自身仍用 P0 GEMV，但上游 activation 变化仍可能改变路由。入口 `ASTRAL_P1_PREFILL=dense|moe|all` 默认不设置/0 时关闭；回执的 `off` 不是合法环境变量取值。[E33] · [E34] · [E35] · [E36]

其启用阈值是 **launch 行数 >8**，dense 路径另须满足 `tf32_fits`，并非语义化的 `Phase::Prefill`。当前 DFlash2 verify 为 8 行，其他不超过 8 行的调用也保持原路径；以后扩大 verify 宽度、拼 batch 或改变 chunk，必须核对实际 selector。D0 报告 selftest 180/180，TF32 15 项、P1 专家 6 项，并有内部 launch 不变性证据；这些不是全模型 C0 证据。[L18] · [L22] · [E33] · [E38]

D0 的 l 和 12K prefill 探索约为 1.91×、1.92×，只是候选动机。P0/P1 在部分提示的 greedy 输出已分叉，因此 14d 不比较两 arm 的 spec decode 速度；每 arm 内 spec==plain、原 P0 回归和完整质量门仍要通过。v228 的正式质量要求是 8 组 summed NLL 比各在 [0.99,1.01]，283 项配对 bootstrap 的中央 95% 区间上端点 ≤1.0025，三条长提示各自 prefill ≥1.7×，指定 plain decode 不退化超过 1%。截至固定截点仍为 RUNNING。[L18] · [L22] · [L23]

**这里有两个不同的“P1”。** 旧 `MemoryPlan::Profile::P1` 是 dense Q8_0/Q8D 的容量路线；14d 是 P0 权重/持久状态格式上的 prefill 算术选择。540 未修改 memory.rs，也未压缩 QSA KV/GDN/PLE。后续回执应分别写 `weight_state_profile` 与 `prefill_numeric_mode`，并追踪实际 selector 和 kernel；不修改当前冻结检查器。[E33] · [E37]

## 3. Inference Routing 对本项目的实际启发

### 3.1 借鉴内容及边界

| 原文方向 | 本项目可迁移的内容 | 必须保留的限制 |
|---|---|---|
| 实测性能曲线 | 按 context、k、T、profile 建成本表 | 单卡低并发不等于集群负载曲线 |
| 缓存感知路由 | 选有可复用状态的执行配置，计算恢复与重算成本 | 同名模型或相同 shape 不等于状态兼容 |
| PD 分离 | 明确 prefill/decode/verify/commit 的接口与预算 | 单卡不会凭逻辑分工获得第二份算力 |
| GMSR / DLB | 根据边际成本、排队和状态做选择 | 理论最优性不能搬到离散的 loop/draft 联合控制 |
| Model routing | 请求开始前选择已验收的 T/profile | 改 T 可能改变目标模型及全部前缀状态 |
| 分层缓存与专家 paging | 同一预算下权衡驻留、恢复和容量 | 权重与可变状态必须有不同生命周期 |

文章是系统综述，非本项目的实现方案。本文借其问题定义，具体接口、顺序与验收来自实际代码和既有台账。[W01] · [W04] · [W05]

### 3.2 上一轮解读需要收紧的三个判断

**NVMe 的“与 DRAM 相差约 1%”不能作为单卡性能预期。** 原实验是16×MI355X、分离P/D、多并发的Kimi-K3，吞吐包含缓存输入，投机接受长度是合成设定；还关闭校验并使用relaxed durability。主对照约80GB的write/staging buffer超过本机全部主存；原文也测试了缩小write buffer的配置，因此80GB不是采用NVMe的最低内存要求。对本项目只保留“冷状态恢复可能胜过重算”的假设。[W02]

**专家paging不应自动升级为默认部署。** 原测试主要是5070 Ti/PCIe5的暖态单请求。值得借鉴的是repack后的kernel-ready布局、稳定GPU slot和重映射；但prefill分块可能反复触达大量专家。应先在本项目测miss、搬运成本与波动，再决定是否替换当前常驻方案。[W03]

**GMSR 不应包装成统一控制器的最优性保证。** 其模型依赖凹服务率等条件；本项目有离散动作、图构建、状态迁移和质量门。DLB 也指出完成样本偏差与策略反馈会使在线估计失真。因此先固定配置、离线成本、旁路预测，最后才启用保守选择。[W04] · [W05]

Plato’s Key 一类表示迁移研究不构成本项目完整状态迁移的前提。跨模型、跨 T 或跨精度的 KV/循环状态，仍需单独证明或重新计算。

### 3.3 Dynamo PDF 的完整覆盖与可迁移范围

这份 PDF 是架构说明，作者标注为 yuro-py / softmaxxer101，共七页；文件没有冻结 Dynamo commit，也没有给出可用于本机收益预测的实验。文档元数据生成于 2026-12-06。下面按页说明读到的内容和采用位置；具体保证以官方版本及源码为准。[D01]

| 页 | 文章主要内容 | 对本项目的实际价值 | 本文落点 |
|---|---|---|---|
| 1 | 请求、预处理、prefill/decode 分工 | 把协议准备与计算阶段分开计时、验证 | 4.4、10.1、10.3 |
| 2 | runtime 层级、发现与请求传输 | 明确 owner、生命周期和失败归属 | 5.6、10.5–10.7 |
| 3 | 事件面与总体架构图 | 索引/遥测异步化，但不把事件当数据所有权 | 11.8–11.9 |
| 4 | P/D 编排图与后端传输元数据 | 描述符、数据、就绪状态分别管理 | 12.7 |
| 5 | P/D 配比、chunk、容量与负载 | 用实测成本限定动作，单卡先做逻辑阶段 | 8.7、9.7、17.6 |
| 6 | 缓存影子视图、路由打分、可观测性 | 可重建索引、缓存/排队联合判断、关联回执 | 8.6、9.7、11.8 |
| 7 | 被动状态和主动健康检查 | 区分进展、请求完成和服务可接新任务 | 10.7 |

在本项目中，**模型选择、执行策略选择、状态放置是三个不同决策**。选 T2/T3 可能改变目标语义；选同 target 的 k 或已验收 kernel 是执行优化；从 RAM 恢复还是重算是状态放置。Dynamo 的 worker 路由不能替代 R03 的质量证据，更不能授权把不兼容 T 的状态接到一起。

### 3.4 不能照搬的表述与本次纠正

以下是对原 PDF 的核查，不将作者的概述当作实现承诺：

| PDF 表述或容易产生的理解 | 核查结论 | 对本项目的设计影响 |
|---|---|---|
| 第 2 页将 NIXL GPU→GPU 传输泛称为不依赖网络 | 跨节点仍依赖实际网络/互联；绕过 frontend 搬数据不等于没有网络 | 传输成本、链路能力和失败必须入账 [D02] |
| 第 2 页把 local inhibition 说成让故障 worker 保持可用 | 实际是本地暂时排除故障 worker，发现服务仍决定成员状态 | 本地 cooldown 不能使 poisoned Session 自动恢复 [D02] |
| 第 2 页暗示 NATS 不可用会自动落回 TCP | 请求面未配置时默认 TCP；显式非法配置会失败，配置的 NATS 连接失败也会传播 | 选择和回退策略必须显式、可观测 [D02] · [D16] |
| 第 4 页文字把 KV 注入 decode 请求与图中元数据混说 | 编排层携带 transfer metadata，数据由后端路径搬运 | API 对象只带类型化描述，不能序列化裸设备指针充当状态 [D02] |
| 流程图看起来要求 P 全部完成才选择/启动 D | 稳定版存在先交付 bootstrap 元数据、再完成 prefill 的后端；P 完成与 D 派发分别跟踪 | 分开 metadata-ready、source-ready、installed，不把图的顺序写成唯一协议 [D14] · [D15] |
| 第 6 页的 shadow view 被理解为实时准确的目录 | 事件可丢失；官方恢复实现也可能暂时缺项或留有过期提示 | 索引只是建议，owner 确认和 lease 才能授权恢复 [D13] |
| 第 3 页非阻塞搬运被理解为不影响 forward | 不阻塞提交线程不等于不争用 PCIe、主存、copy engine 或 GPU 资源 | 衡量真实关键路径，不预先假定 overlap 免费 |
| prefill 总是算力瓶颈、decode 总是带宽瓶颈 | 只能作为初始假设；本项目还有 MoE、GDN、PLE host 准备和 launch 开销 | 以当前阶段账本确定 chunk、Graph 和搬运的优先级 [L06] · [E01] |

PDF 的 ZMQ 默认事件面、主动 canary 默认关闭等描述，与此次核对的官方 v1.7.1 相符，但它们不是本项目必须采用的默认值。[D02] · [D04]

另一个与旧材料选型直接相关的变化：**Dynamo v1.7.0 已弃用 KVBM，停止随发布构建和交付；v1.7.1 没有撤回这一决定。** 源码或遗留 connector 仍能找到，不等于适合新增依赖。第 7.6 节据此调整底层依赖建议。[D11] · [D12]

---

### 3.5 三类材料应当共同服务于本项目，而非形成三套系统

| 材料 | 最有用的层次 | 本项目落点 |
|---|---|---|
| Inference Routing | 以实际负载、缓存与成本选择合法执行配置 | 原 Q4-14 成本表、请求级固定 T/profile 选择、shadow 校准 |
| Dynamo | 请求、状态、资源、搬运与故障的运行协议 | v1.1 已定义的 Backend/ProtocolAdapter、Reservation、StateCatalog、TransferTicket |
| decodrs | 单进程 Rust/GPU 的具体内存布局、内核、混合状态与服务实现 | 现有 Session、KernelContract、Graph、record、loader 和薄服务的局部增量 |

三者之间的连接点是同一个不可变执行描述和同一份回执：**配置能做什么、状态属于谁、分配是否足够、实际执行了哪条路径、结果与成本如何验证。** 保留自己的 `ExecutionPlan / visit executor` 和既有台账，比同时接入三个外部框架更符合当前阶段。decodrs 可作为特定算子和状态机制的差分对象；一旦其数值路径不同，就必须把差异隔离到候选 profile，而不能污染采用基线。[E01] · [E02] · [C12]

### 3.6 五个来源在同一方案中的分工

| 来源 | 提供的最有用视角 | 在本项目中的具体落点 | 不能继承的结论 |
|---|---|---|---|
| Inference Routing | 以端到端成本选择执行方式 | 合法配置集、阶段成本、离线策略表 | 未校准模型自动优于固定策略 |
| Dynamo | 目录、owner、lease、取消与转移协议 | 本机 StateCatalog、TransferTicket、RequestContext | 单卡必须引入多机控制面 |
| decodrs | 小粒度 kernel、verify record、Graph 和 rollback | IR-33—40、既有 PW05/KC | 其量化/批处理结果等同本项目 P0 |
| Quasar | 硬件/shape 专用执行、patch manifest、packed KV、采样/服务组合 | 有效精度身份、workspace、状态多平面搬运、兼容矩阵 | SM12x 性能、所有组合可叠加、smoke 等同质量 |
| Infernix | 单 GPU 完整请求执行、混合 prefix、成本反馈、Loop adapter | Program/Session 所有权、frontier、COW、恢复事务、训练导出约束 | 默认 request-invariant、4090 可直接运行、PromptSplit 无损 |

这些层次可以共同指导自有底座，而无需把五套工程的依赖拼接在一起。[W01] · [D02] · [C12] · [Q29] · [I03] · [I07]

### 3.7 优先学哪些，哪些只保留为条件性研究

优先吸收的机制具有一个共同点：能在本项目现有接口上明确指出“谁拥有状态、哪段计算生效、何时可以发布、资源由谁保证”。例如 Quasar 的 payload+scale 搬运和 Infernix 的 StateImage/ready fence，正好补全已有 TransferTicket；Infernix 的 actual Q 与 accept 统计，则补强既有 Q4-14，不能独立变成一套新 scheduler。[Q29] · [I05] · [I09] · [I29]

按当前条件，直接复制 Blackwell FP4 MoE、CUDA PDL、完整 SGLang/PyTorch 服务栈、Infernix 的 SM120a kernel 或并发 1–8 调度器都没有采用理由。NVFP4/VQ KV、CPU expert、SSD tier、idle next-turn prefill 与 PromptSplit 保留为独立候选：先出现容量、重复 prefill、访存或质量瓶颈，再按对应合同打开。[Q08] · [Q10] · [Q48] · [I02]

## 4. 目标架构：把现有组件接成一个可验证的运行过程

### 4.1 最小结构

```mermaid
flowchart TD
    A["API / CLI / 实验 harness"] --> B["配置解析与能力检查"]
    B --> C["资源准入与会话准备"]
    C --> D["现有 Qwen4 Session / visit executor"]
    D --> E["GPU 内核与有界搬运"]
    D <--> F["StateTxn 与完整会话状态"]
    C <--> G["MemoryPlan 与分配账本"]
    F <--> H["前缀 checkpoint / RAM / NVMe"]
    D --> I["RunReceipt 与分阶段遥测"]
    I --> J["离线成本表 / 旁路预测"]
    J -. "通过实验后提供建议" .-> B
```

图中的框是职责，不要求一框一个 crate。第一阶段以现有模块增量实现，避免在数值基线还变化时同时大规模搬迁源码。

### 4.2 已有模块与最小改造位置

| 现有位置 | 现有职责 | 建议增量 |
|---|---|---|
| `qwen4/config.rs`、`weights.rs` | 配置、资产目录与权重载入 | Model/Adapter/Draft manifest 交叉检查 |
| `qwen4/plan.rs` | visit、物理层、state slot、tap、指纹 | 扩展计划语义身份及支持的操作集合 |
| `qwen4/session.rs` | prefill、launch、事务、draft、MTP、Loop | 薄 phase 接口；草稿枚举；准入 token；状态导入/导出 |
| `qwen4/memory.rs` | profile 与容量估算、状态精确账本 | scratch/权重额外分配闭环、峰值生命期、附加组件预算 |
| `crates/kvcache` | StateLayout / StateTxn | 语义身份、checkpoint descriptor、恢复能力声明 |
| `crates/mem` | Arena、Slab、BudgetArbiter | 先接影子计账，再接实际有界分配 |
| `crates/gpu` | stream、event、buffer、graph、VMM | 带完成事件的搬运票据、图池预算、取消后回收规则 |
| `crates/obs` | RunReceipt v1 | 可选扩展字段、schema版本、决策依据与覆盖域 |
| `crates/api` | 单请求队列、流式输出与取消 | Backend + ModelProtocolAdapter；补输出/连接上限与生命周期 |
| `crates/runtime/sched` | 泛型原型 / 占位 | 暂不强制接管现服务；有多会话需求再统一 |
| lab `tools/q4` | 冻结合同、检查器、结果 | 成本表生成、故障矩阵、结构化最新状态 |

来源：[E01]–[E09] · [E15]。推荐先保持 crate 边界，等多个真实后端稳定复用后再抽取公共代码。

### 4.3 三条必须清楚的边界

**模型语义边界：** 哪些计算、哪些权重、哪些状态产生目标 logits。

**执行策略边界：** 如何分块、使用哪个已验证 kernel、是否 capture、如何搬运；此类策略不能随意改变目标。

**研究策略边界：** T、LoopCD、共享状态、量化 profile、训练 adapter 等可能改变行为，必须进入独立的能力与保真评估。

将这三条边界分开，可以避免“加了一个性能开关，实际上换了模型”的问题。

### 4.4 借鉴 Dynamo 的职责边界，先在一个进程内实现

Dynamo 的通信面划分是 discovery / request / event；下表是本项目按职责划分的本地路径，两者不能简单同名对齐。我们借鉴隔离关系，保留当前单 GPU、单 Session owner 的执行方式。[D02]

| 本地路径 | 负责什么 | 第一版落点 | 扩展边界 |
|---|---|---|---|
| 请求与执行 | 协议校验、准入、排队、执行、输出、取消 | 现有 `api` owner thread + 薄 Backend/ProtocolAdapter | 之后有实际多活需求再统一 runtime/sched |
| 状态与搬运 | 状态身份、镜像、lease、预算、复制完成 | `kvcache + mem + gpu` 的小接口 | RAM 先行；外部传输适配器条件性加入 |
| 观测与策略 | 回执、成本估计、候选建议、漂移检测 | `obs` 与离线工具 | 先 shadow，不获得 Session 写权限 |

可在内存中保存本地 worker 注册信息，通过现有有界队列或函数调用交互；这里没有引入 etcd、NATS、ZMQ 或 Kubernetes 的必要。控制路径只产生不可变建议，执行 owner 决定是否仍合法。

```mermaid
flowchart TD
  A["协议适配与目标身份"] --> B["候选评分"]
  B --> C["Owner 确认与预算预留"]
  C --> D["单 owner 执行"]
  B -. "读取提示" .-> E["可重建 PrefixIndex"]
  C --> F["权威 StateCatalog"]
  F --> G["Lease 与 TransferTicket"]
  G --> D
  D --> H["提交边界与有界输出"]
  D --> I["RunReceipt"]
  I -. "离线校准" .-> B
  F -. "状态事件" .-> E
```

该图的关键约束是：**路由器不能直接写 Session，事件消费者不能决定设备内存何时释放，HTTP 回调不能直接 reset GPU 状态。** 即使后续换成异步 runtime，这三个所有权关系也不变。现有 runtime 与真实 API 并未接成同一路径；先统一语义合同，之后再决定代码是否归并。[E07] · [E08] · [E09]

---

### 4.5 从 Infernix 借鉴职责边界，继续复用自己的 Session

Infernix 将 Gateway、Frontend、EngineCore、Scheduler、HybridResourceManager、Model/Program 分开；模型只读参数与请求运行状态分离，request、lane、state slot、compact batch row 也不是同一个身份。这些边界能解释暂停/恢复、取消与输出提交，但本项目近期仍先保持一个 GPU owner 和一个活跃 Session。[I03] · [I20]

建议把已有对象接成以下关系，**以下均为建议合同，未声明新增 crate 已实现**：

```mermaid
flowchart TD
  A["协议适配与 PreparedPrompt"] --> B["RequestContext 与输出预览"]
  B --> C["单 GPU owner"]
  C --> D["既有 Session / ExecutionPlan"]
  C --> E["资源预留"]
  D --> F["状态记录与提交"]
  E --> F
  F --> G["完整镜像目录"]
  G --> H["RAM / NVMe 搬运"]
  H --> E
  F --> B
```

`PreparedPrompt` 固定 token、template、tool schema 和输入身份；`Session` 继续执行模型数学和 visit；资源预留只承诺可以取得的 buffer/page/slot；状态目录提供候选，不私自改 Session。未来如有多活需求，lane 是临时设备位置，request ID 仍在请求层持有，不能把“释放 GPU lane”解释为“用户请求已结束”。

这样可以沿 Q4-15 的薄 Backend 先把协议、终止和取消闭合，再逐项增加缓存/搬运。无需为了借鉴 Infernix 先重做 EngineCore、实现连续批处理或引入另一套 CUDA Graph 框架。

## 5. 配置身份、状态身份与能力合同

### 5.1 从零散配置到完整执行描述

建议解析出一个不可变的 `ResolvedExecution`，在 Session 分配前形成。以下是接口草图，并非已实现或已编译代码：

```rust
struct ResolvedExecution {
    model: ModelArtifactId,
    adapter: Option<AdapterArtifactId>,
    target: TargetSemanticsId,
    plan: ExecutionPlan,
    numerics: NumericsProfile,
    draft: DraftSpec,
    device: DeviceCapabilities,
    resources: ResourceEstimate,
    compatibility: CompatibilityEvidence,
}
```

职责不是再解析一遍模型，而是把已有解析结果和环境配置收敛到一个可打印、可比对、可散列的描述里。数值实验不再依赖“某个环境变量大概打开了”。

### 5.2 四种身份不要混成一个 hash

| 身份 | 必须覆盖 | 解决的问题 |
|---|---|---|
| 资产身份 | base权重/config/tokenizer/template、adapter、PLE/n-gram、draft的revision与hash | 实际加载了哪份东西 |
| 目标语义身份 | T/核心范围/剩余遍索引、有效精度、QSA和位置规则、状态共享方式 | 什么计算定义了目标输出 |
| 状态布局身份 | 分量、visit与slot映射、codec、页/环大小、ABI版本 | 如何解释和恢复缓存字节 |
| 执行制品身份 | binary/cubin/symbol、构建参数、Graph变体、kernel合同 | 哪份实现产生了结果 |

不要简单要求“引擎 commit 必须相同才能复用状态”：纯文档提交不会改变数学含义。可以通过明确的兼容声明允许同一语义和 ABI 的实现版本复用；没有证据时采用保守隔离。

同样，`ExecutionPlan` 现有指纹已覆盖一部分结构信息，但不能把它当成权重、adapter、精度、状态布局和整个运行环境的总身份。[E02] · [E05]

### 5.3 目标状态与草稿状态分开命名

- **TargetStateKey：** 目标资产与语义、token前缀及位置、各state slot、codec/ABI。
- **DraftStateKey：** 草稿资产、特征取点与布局、对应目标状态身份、草稿窗口、hnorm、采样/提案规则。
- **GraphKey：** kernel制品、phase、形状桶、plan/layout、缓冲地址代际、草稿模式与实际执行参数。

只改变草稿时，目标状态未必需要重建；但新草稿依赖的历史 taps 或 HC 流可能并未保存。第一版应选择“重算所需前缀 / 只在新请求创建草稿”，不能假定已有目标 KV 就足以初始化任意草稿。

### 5.4 能力表必须包含验证域

不能只有 `supports_loop = true`。建议按组合记录：

| 字段 | 示例含义 |
|---|---|
| target/profile | trunk-P0、T2-P0、T3-P1 等 |
| phase | prefill、decode、verify、commit、snapshot、restore |
| proposal | none、DFlash2、NativeMTP、DMTP |
| sampling | greedy；其他模式单独登记 |
| capacity/shape域 | 已验的长度、chunk、verify宽度、边界情况 |
| evidence | 合同hash、回执hash、运行制品、原始结果索引 |
| status | 沿用正式台账状态，不自创PASS含义 |
| fallback | 仍在相同目标语义下的合法回退 |

**已实现、通过数值检查、通过任务评测、进入默认服务是四种不同结论。** 能力表应能表示这四层，不用一个布尔值压平。

### 5.5 一个值得单独修正的现有草稿入口

当前 `attach_mtp` 会拒绝已有 DFlash2，而 `attach_draft` 只检查 Loop 和已有 DFlash2，没有对已有 MTP 做同样检查。现 CLI 使用互斥分支，尚无证据表明真实用户路径触发了这个组合。因此这是一处**接口约束不对称**，不能直接认定是已发生的线上故障。[E01]

建议随 Q4-13D D1 的草稿槽枚举化统一为：

```rust
enum DraftSlot {
    None,
    DFlash2(DFlash2State),
    NativeMtp(MtpState),
    Dmtp { mtp: MtpState, parallel: DmtpState },
}
```

现阶段先表达None/DFlash2/NativeMtp并修正双向拒绝；示意中的DMTP组合仅为将来重开后的类型预留，不要求现在实现。后续attach/detach/reset/restore经过同一转换表，未支持的组合在分配前拒绝。

### 5.6 补齐协议身份、尝试身份与 owner 身份

已有模型/状态/布局/制品身份之外，服务化还需要下面三层：

| 身份 | 最小内容 | 防止的错误 |
|---|---|---|
| ProtocolIdentity | tokenizer、chat template、特殊 token、reasoning/tool parser 版本及输入规范 | 用 Inkling 的模板或输出语义解释 Qwen4 |
| ExecutionAttempt | request_id、attempt_id、已冻结 ResolvedExecution、deadline | 重试结果混入原请求，目标在执行中途悄悄改变 |
| OwnerIdentity | 进程/worker 实例、启动 epoch、Session generation | worker 重启或 Session 复用后，旧取消/完成事件影响新状态 |

Owner epoch、Session generation、allocation generation、状态 completion generation 分别表示不同生命周期，不能共用一个含义模糊的整数。Graph 还要检查地址、context、shape 和实际 kernel 路径；语义相同不保证 Graph 可重放。

`NormalizedRequest` 应保存实际输入 token、模型历史规则、采样/停止参数与请求的合法能力。身份计算采用最终 token 序列及明确版本；不能先偷偷删空白、改模板或对文本做语义归一化再认定 prefix 命中。协议影响后续 token 流时，需要参加会话恢复合同；纯展示格式是否进入 target state key 则按语义影响决定，避免把无关 UI 字段塞进 GPU 状态 key。

Backend 与 ProtocolAdapter 必须配对验证。入口若接受温度、tool choice 或某种 stop 语义，而当前 backend 只支持贪心或尚未验证该能力，应在执行前拒绝或报告明确的已支持配置。不能接收参数后无声忽略。[E07] · [E16] · [E27]

---

### 5.7 能力表增加“组合可用性”，不能按功能标签求并集

decodrs 的实例说明，`graph=true`、`paging=true`、`dflash=true`、`batching=true` 四个布尔值不足以描述真实能力：DFlash 服务与普通 scheduler 是分开的入口，专家 paging 又会使相应 target pass replay 暂停。[C14] · [C25]

建议每个候选 profile 同时声明：

- `supported_modes`：plain、verify、固定 T、采样模式与已验证长度；
- `required_layouts`：权重、record、state、scratch 与输入表 ABI；
- `incompatibilities`：paging/trace/profile/动态分配等组合限制；
- `actual_execution`：实际 symbol、eager/graph、graph break reason、target/draft 各自路径；
- `evidence_id`：支持这个**组合**的回执，不能继承孤立单项的 PASS。

配置解析先拒绝不支持的组合；合法但当前无法 capture 的形状可显式回退 eager，并报告原因。数值目标不能因为 fallback 改变：精确路径不能静默退成另一种量化或近似 QSA。用于 Loop 的 key 必须包含固定 T、visit-to-slot 映射和 tap schema，而不只是模型文件名。

### 5.8 执行身份拆成六个正交维度，防止同名 profile 错配

| 维度 | 最少记录内容 | 新证据说明 |
|---|---|---|
| 模型/制品 | checkpoint、adapter、tokenizer/template/工具 schema、转换版本与文件摘要 | 非零 Loop adapter 的 site、row reorder 和 pass gate 影响数学 |
| 权重/状态格式 | W、KV、GDN、PLE dtype；codes/scales/布局/scale epoch | NVFP4 W、NVFP4 A、NVFP4 KV 是三件事 |
| 有效算术 | `prefill_numeric_mode`、A/accum、实际 kernel、规约/tie policy | 14d 与旧 P1-Q8D 两轴；BF16 存储不等于 BF16/F32 计算 |
| 运行策略 | proposal family/width、verify width、Graph bucket、fast-path/reproducible policy | env 开关、预设、实际 selector 可能不同 |
| 状态来源 | prefill/decode/restore 来源、chunk/grid、已处理 frontier、必要 provenance | byte-exact restore 不保证等于全量重算 |
| Loop 语义 | 固定 T、adapter hash、visit layout、PromptSplit/phase policy | 同 T 的普通 Loop 与 PromptSplit 也不能混用状态 |

配置只解析一次，生成不可变的 `ResolvedExecutionConfig`；模型、cache key、GraphKey、回执消费同一结果。记录 requested 与 effective 两套值以及 fallback reason，不让各模块重新读取环境变量后自行推导。Quasar 的 online-FP8 helper 有 auto 表述，但 patch 入口要求显式 true，CLI/Docker 又可预设开启；Infernix 的默认快速路径与 reproducible 路径也不同。最终是否生效以实际调用为准。[Q12] · [Q13] · [Q33] · [E33] · [I28]

状态 key 至少绑定会改变已保存数值的维度。纯实现变化若经本项目合同证明状态逐位兼容，可以用明确 compatibility class 复用；未经证明不得只因 dtype/shape 一样而复用。温度/top-p 通常不改变已完成 prefill 数值，但会改变生成历史和请求采样状态；应按组件依赖分别绑定，避免“一切入 key”降低复用率，也避免漏掉实际语义。

## 6. 状态体系：从事务正确扩展到会话可恢复

### 6.1 现有地基应保留

`StateTxn` 已定义 anchor、draft、accepted、bonus 和 committed boundary。PW05 又在设备端保存 GDN/PLE 的状态更新输入，做到 state-only commit。后续无需再提出“统一事务”作为空白基础。[E04] · [E01] · [L04]

真正的增量是：把每种状态的**语义、所有者、保存边界、可见长度、恢复方式和设备生命周期**表达完整。

### 6.2 Qwen4 / Loop 的状态清单

| 分量 | 主要性质 | 前缀恢复需要什么 | 后续设计注意 |
|---|---|---|---|
| QSA K/V | 按位置增长，越界行不可见 | 有效行、位置、dtype/scale、slot | 物理buffer存在不代表行有效 |
| QSA indexer block keys | 由历史key聚合 | 完整块、部分块状态或可重建输入 | 截断点落在开放块内部必须处理 |
| QSA raw-key ring | 有界循环覆盖 | 环指针、绝对位置、必要尾部 | 只保存block key可能不够续写 |
| GDN recurrent state | 原地更新 | 边界上的完整递推状态 | 不能靠截短KV长度恢复 |
| GDN convolution history | 有限历史 | 尾部输入、布局与顺序 | 与GDN递推状态必须同一边界 |
| PLE token history | 哈希/查表输入历史 | token尾部和绝对位置 | 表版本与hash规则绑定 |
| PLE convolution history | 原地有限历史 | 注入visit自己的历史 | Loop新增visit不可误共享 |
| Loop visit states | 按visit独立 | 所有pass的GDN/QSA/PLE | 权重共享不推出状态共享 |
| Loop当步临时流 | 同token内的执行中间态 | 第一版不持久化，在完整token边界保存 | 不必把所有临时buffer写成长期缓存 |
| DFlash2 context/taps | 草稿特定 | ring、位置、特征语义 | 可选择恢复或显式重建 |
| MTP carry/state | 草稿特定 | carry、位置、QSA状态、hnorm | propose后的暂存行不可当已提交行 |
| RNG/采样信息 | 可重复执行所需 | seed、绝对位置、算法版本、策略状态 | greedy当前路径与将来采样分开验证 |
| Txn snapshot/record | 未提交步骤暂存 | 第一版禁止在open txn时导出 | 不把provisional数据发布给缓存 |

这是设计清单，不代表所有分量当前已有导出接口。[E01] · [E02] · [E04] · [E10]

### 6.3 推荐的第一版持久边界

第一版只允许在以下条件全部成立时导出：

1. 没有 open transaction。
2. 已提交token边界已明确；最后一个已输出但尚未consume的anchor单独记载。
3. 所有改变该状态的GPU工作已经完成，或导出流程持有对应完成事件。
4. 所有组件引用同一个 `state_generation` 和 `committed_boundary`。
5. 导出的对象是不可变镜像，之后的Session更新不会覆盖镜像内容。

不在任意kernel中途做“透明checkpoint”。这样可以先复用已验证的事务边界，减少第一版复杂度。

### 6.4 checkpoint 与事务快照不能混用

事务快照只需支持短程回滚；前缀checkpoint需要在任意后续请求中完整恢复。二者可能共享拷贝原语，但不能共用一个不加说明的 `Snapshot` 类型。

例如，QSA事务可能通过可见长度和有限raw ring恢复；持久checkpoint若脱离原Session后，原buffer已不存在，就必须保存真正需要的数据。不能仅序列化事务里的位置整数。

### 6.5 失败与取消的语义

建议保持现有 poisoned 思路，并补齐故障注入：

- state-only记录失败、target已更新但draft ingest失败、异步copy失败、导出缺少一个分量，都不能发布完整状态镜像。
- 取消可以停止后续工作，但不能在GPU仍引用buffer时释放或改作其他用途。
- transport票据和Session代际一起校验；旧事件回调不得把新会话标成ready。
- 恢复失败可选择丢弃cache并重算；若Session已被部分写入，应先重置或重建，不能直接继续。
- PW05已经补了draft ingest失败进入poisoned的处理，但台账注明该路径尚无故障注入回执；应补验证，不把它重复列成未实现。[L01] · [E01]

### 6.6 StateTxn、可恢复镜像与用户可见历史的三个边界

`StateTxn` 记录消费和提交关系，不持有完整可序列化设备状态。当前 Qwen4 snapshot 依赖原 Session 的 buffer；下一轮 bonus/pending anchor 还由 CLI 调用循环持有。因此“序列化 StateTxn”无法恢复完整请求。[E01] · [E04] · [E16]

建议 worker 持有统一的逻辑状态记录，分别保存：

- target 已消费并提交的位置；
- 已选定的输出 token 序列和下一轮 pending anchor；
- 已成功入输出队列、已由 frontend 发布的位置；
- reasoning/tool 等协议 token 所属的完整模型历史；
- 当前 draft/MTP 对齐状态、是否存在未关闭事务和资源 generation。

**不能简单断言 target 消费位置总是大于已输出位置。** 投机轮的 bonus 可以已经交付，却尚未作为下一轮 anchor 被 target 消费。第 19.3 节原有边界例子继续适用；新增 StepOutcome 必须保留这个差异。

EOS、stop string、输出上限和取消还可能截断一轮多 token 输出。后续会话应使用协议确定的真实 token 历史；若混合递推状态含有不应保留的尾部，又没有合格的裁剪/回滚路径，就舍弃该状态，从合法 checkpoint 重算。只裁输出数组、继续使用含隐藏尾部的状态不可接受。

镜像导出只允许在一致边界进行。等“此前 GPU 工作已结束”仍不够：导出过程中源状态也不能被下一轮覆盖。第一版可以暂停 owner 写入；以后有实测需求再采用受事件排序保护的不可变镜像。target 已提交、draft ingest 却失败时，不发布可续跑镜像，按现有 poisoned/重建规则处理。以上是状态协议的设计约束，不表示当前代码已经具有持久恢复能力。

---

### 6.7 在 PW05 上细化 RecordLayout，区分“少复制”与“换回滚算法”

本项目当前 GDN 计算将 `s.qkvz` 和 `s.ab` 复制到每个 visit 的 record；decodrs 在 verify 路径把部分投影输出直接指定为持久到 commit 结束的 rollback buffer。这个区别提供了具体的 C0 候选：**保持投影算术和逐行数据不变，改变输出目的地址和后续 view。** 其他 PLE 输入、合并流、feature capture 仍可能需要 copy，不能声称 verify 的全部 D2D 都可删除。[E01] · [C12] · [C13]

建议 RecordLayout 显式包含 `visit_id / txn_generation / row_capacity / valid_rows / strides / dtype / destination_offsets`。同一个物理层在 T2/T3 中被多次访问时，各 visit 的 record 区独立；只读权重可以共享，尚未 commit 的投影结果不可被后一个 visit 覆盖。

| 阶段 | 必须成立的不变量 |
|---|---|
| reserve | 验证宽度、记录字节数及 alignment 预留完成；无动态扩容进入 capture |
| write | producer 直接写所属行/visit；消费者使用同一布局；padding 不视作有效记录 |
| verify 完成 | 仅 GPU 已完成写入的 `valid_rows` 可交给 commit；generation 与当前事务相同 |
| commit 部分前缀 | 先恢复基准状态，再按既有 PW05 规则重放已接受的状态更新；不改变投影结果 |
| commit 全部 / abort | 按明确的所有权顺序释放或复用 record；事件未完成前不得覆盖 |
| 恢复 / capture 复用 | 重新校验 layout、容量、地址 generation 与 Graph lease |

decodrs 所称 O(1) rollback 指固定验证块、特定缓存条件下不随完整历史长度重跑网络；部分接受仍需要状态恢复和对接受前缀的 PLE/GDN 更新。它既不是任意长度零成本回滚，也不是可序列化 checkpoint。Loop 的工作量还与 recurrent visits 数和记录宽度相关。本文不把作者约 0.25 ms 或其他版本注释中的耗时作为本机目标。[C13]

### 6.8 完整状态从“单一快照”细化为组件清单与 frontier 关系

Infernix 的 Qwen4Exp StateImage 将 GDN recurrent/conv、PLE history、QSA raw-key tail、部分 codec 的 exact-window planes，以及 MTP saved residual/tail 或 DFlash context ring 分组；KV page 另带 K/V payload、scale 与 pooled index key。它将每层所需组件排成可分层恢复的布局，恰好说明“StateImage 对象”与“全部 KV”和“完整请求”仍是不同边界。[I05] · [I06]

本项目后续镜像应由已有状态账本生成 descriptor，避免手工维护第二套字节公式：

| 组件族 | 必需身份/边界 | ready 条件 |
|---|---|---|
| QSA | codes/value、scales、index keys、raw tails/window、逻辑长度 | 所有需要的 plane 到齐；不能只安装 block table |
| GDN / PLE | 每 visit 的 recurrent/conv、PLE history 与输入 frontier | 所有本轮消费者所需状态同代，未混入 speculative suffix |
| Loop | visit map、固定 T、adapter/phase policy | 每个可执行 visit 的镜像有效，不能复制一份当全部 |
| Draft / MTP | cache/ring、captured features、draft_frontier、pending/continuation token | 与 target 的接受前缀对齐，落后部分有显式 rebuild/catch-up |
| 请求层 | 已提交 token、RNG、grammar/parser、stop/budget、可见长度 | 与模型已提交前缀相同；禁止重复发送可见 token |
| 控制元数据 | generation、snapshot ID、layout/codec、origin、校验 | 身份验证完成且所有 lease 有效 |

字节复制保持了源镜像的值，不证明源镜像本来完整，也不证明与别的数学路径兼容。特别是 DFlash 的 ring 可能只覆盖 tap 前的 frontier，MTP 的最后一个 cell 可能编码下一 token；前者需要追平，后者可能需要 COW，不能都用一个 `cache_len` 表示。[I05] · [I07]

如果只实现同 Session 的最近前缀复用，可暂不持久化 grammar/RNG，前提是请求层继续保留它们；如果宣称“进程重启恢复完整生成”，这些组件就必须保存或有确定重建合同。两种产品能力不能混用同一个 PASS 标记。

## 7. 底层依赖与构建体系

### 7.1 保持当前技术主线

继续使用 Rust 主机层、CUDA Driver API、手写 CUDA 与现有量化/loader；不为了引入路由理念而把 Python、PyTorch、SGLang 或 vLLM 加入在线进程。

它们可以是参考实现、离线训练或资产转换工具，版本与许可证独立记录。参考环境不应通过包升级改变线上数值路径。

### 7.2 依赖分层与建议

| 层 | 当前事实 / 已有机制 | 后续改造 |
|---|---|---|
| Rust | workspace edition 2024，toolchain 1.100.0 | 保持固定版本，构建回执记录实际rustc与依赖锁hash |
| CUDA编译 | build.rs接受NVCC与ASTRAL_CUDA_ARCHS；默认80 | 4090发布构建显式要求89，复用NISA-01检查 |
| Host-only构建 | 无nvcc可生成空kernel列表 | 合法用于CPU开发；标记build_flavor，不能冒充GPU制品 |
| CUDA运行 | 自有stream/buffer/graph封装 | 记录driver/runtime实际能力，支持域在运行前校验 |
| 模型资产 | safetensors/catalog/reference | manifest绑定base、量化、PLE、adapter与draft |
| 内核布局 | 具体kernel使用具体权重布局 | 预打包资产必须记录layout ABI、转换器版本、校验hash |
| 实验工具 | nsys、静态反汇编、CPU检查器 | profiler与正式计时分开；沿用既有权限边界 |
| I/O | 当前loader与按需读取 | 先标准有界线程/文件I/O+pinned staging；io_uring为可选后端 |
| 外部高速存储 | 尚无本项目收益证据 | cuFile/GDS/nvdriver只留适配口，不成为默认依赖 |
| 训练 | 独立研究环境 | 锁定teacher与训练代码，输出受检查的adapter manifest |
| 形式验证 | Q4-LN已有规划 | 先证明有限状态/整数边界，浮点与模型能力仍靠实验 |

源码事实：[E11] · [E12] · [E13] · [E14]；项目执行环境约束：[L08]。

### 7.3 不要把 NVFP4 名称当作运行算术

本项目 P0 的核心是低位专家权重与相应解码/计算路径。建议每个性能回执明确记录：

`checkpoint_format → packed_layout → actual_kernel → activation_dtype → accumulator_dtype → numerical_contract`

SM89与Blackwell的原生低精度支持不同；NVIDIA的TE支持表也明确将Ada的NVFP4 recipe列为不支持。这个事实并不否认低位权重通过其他执行格式在4090运行；它要求报告实际路径，而非借格式名称宣称原生W4A4。[W06]

原生MTP还有一层重要区别：checkpoint专家是BF16，但当前加载过程将其量化为NVFP4。MTP与BF16参考的差异、与NVFP4参考的实现误差必须分开。[L01] · [E01]

### 7.4 制品与兼容清单的最小增量

复用NISA-01，增加：

- `build_flavor = host_only | gpu`；
- `rust_toolchain / nvcc_version / target_sms / compile_defines`；
- `kernel_contract_set_hash` 与实际symbol覆盖；
- `model_manifest / adapter_manifest / draft_manifest`；
- `effective_numerics_profile`；
- `state_abi / layout_abi / plan_semantics_version`；
- `compatibility_evidence`，区分静态可加载、GPU数值、任务质量和默认服务。

对静态清单已PASS的部分，只补字段和一致性检查，不重新跑无关GPU项目。

### 7.5 CI的后续定位

PR #2已经修复q4-m0格式问题。CI继续承担host格式、CPU测试、脚本与检查器负控；GPU正确性和性能依旧使用实验窗口与冻结合同。[E20] · [E21]

建议后续分三层展示结果：

1. **host检查：** 可以在没有GPU的机器上通过。
2. **GPU制品检查：** 包含正确架构、symbol和资源信息；仍不等于运行正确。
3. **GPU实验回执：** 精确关联模型、二进制、合同、负控和性能结果。

不因为第三层暂不可用而删除前两层，也不把绿色host CI宣传成4090验收完成。

### 7.6 Dynamo 调研后的依赖决策

此次外部基线采用 **Dynamo v1.7.1**；实现差异另以明确 commit 标注。官方栈的依赖服务于多 worker、多节点及多后端，不能据此推导单卡自有后端也需要同样依赖。[D12]

| 组件/能力 | 本项目当前决定 | 允许改变决定的证据 |
|---|---|---|
| Rust/CUDA 自有执行路径 | 继续保留；扩展现有 crate | 既有执行合同与项目目标不变 |
| 本地注册、请求上下文、取消传播 | 借鉴语义，以小对象/有界通道实现 | 无需外部服务即可覆盖当前单 owner |
| Dynamo runtime/frontend | 暂不直接集成 | 已有明确外部部署/互操作对象，薄 adapter 总成本低于维护第二条服务路径 |
| etcd / NATS / ZMQ / Kubernetes | 不进入近期在线依赖 | 实际跨进程/跨机成员发现、事件分发或运维需求 |
| NIXL / UCX | 保留未来 TransferBackend 适配位置；当前用本地 CUDA/文件路径 | 实际设备和链路可用、数据格式可互操作、端到端净收益通过 |
| KVBM | 不作为新增基础依赖 | v1.7.0 已停止构建/交付；若研究遗留源码需单独承担版本和维护责任 |
| Prometheus / OTLP exporter | 可选导出；JSONL + RunReceipt 先行 | 当前日志不足以回答具体运行问题，且开销有边界 |
| 完整分布式 Planner / DynoSim | 不作为上线前置 | 真实多 worker 容量规划；当前优先用本机回执做有限离线回放 |

**NIXL 还存在版本敏感的释放语义。** Dynamo v1.7.1 的后端依赖分别涉及 NIXL 1.5.0/1.5.2，不能把 NIXL 当前 main 的 API 当作全部稳定后端已有能力。核对到的 1.5.2 `releaseXferReq` 对 active 请求尝试取消、无法 abort 可报错；该 main 快照改为独立 `cancelXferReq`，取消后仍须通过 `getXferStatus` 确认终态，`releaseXferReq` 不再隐式取消 active 请求，而是返回错误，由调用方继续持有资源。状态查询/轮询本身并非 main 新增。两者共同要求是：**请求超时或销毁上层 future，不足以证明底层不再访问 buffer。** 真正接入时必须冻结所用版本、后端插件及完成/取消合同，不能靠一个通用 Drop 假定安全。[D10] · [D19] · [D11]

KVBM 的退出也说明，应优先稳定本项目自己的 StateImage/TransferDescriptor 和资源接口，把外部库限制在适配层。这里不是重写一个通用存储平台：第一版只支持实际需要的本地 GPU/RAM 路径，NVMe和远端传输仍按原触发条件后置。[D11]

---

### 7.7 decodrs 的依赖与构建：借鉴可追溯性，保持现有编译主线

decodrs GPU crate 通过 CUDA Driver API 使用手写 PTX，crate 自身没有常规 Rust 第三方依赖；其构建脚本展开 PTX 模板，再尝试用 `ptxas -arch=sm_86` 生成 cubin。找不到 assembler 时可嵌入 PTX 交给 driver JIT；assembler 已执行但返回编译错误则失败。server 仍依赖 Axum/Tokio 等组件，因此不能称整个系统“零依赖”。[C04] · [C05] · [C39]

对本项目建议：

1. **保留 Rust 2024、当前固定 toolchain、CUDA 源码与 NISA-01。** 不因外部项目采用 PTX 模板就全面重写 CUDA 或引入自定义编译器。
2. **把少量手写 PTX 视作可替换 kernel 后端。** 只有实测证明编译器生成路径存在确定瓶颈，且维护与验证成本可接受时再采用；原 CUDA 实现继续提供独立基线。
3. **记录实际编译路径。** 对任何新后端记录原始/展开源 hash、编译器版本、目标 SM、编译选项、cubin hash、实际加载 symbol、是否 JIT 和 driver 版本；不允许不同机器静默走不同代码却拥有同一个制品身份。
4. **按 SM89 建资源合同。** registers、spill、shared memory、launch shape 与实际 SASS 可帮助判断结果；作者在 3090 上的资源数字只是比较线索。

**SM86 并非不能在 4090 运行。** NVIDIA 明确支持 8.6 cubin 在 8.9 设备上的前向兼容。需要区分“二进制可加载”“数值/同步正确”“SM89 性能合格”三层；兼容性不能替代后两项，本项目发布仍按自己的 SM89 合同验证。[C41]

若后续实际移植代码，按 decodrs 的 Apache-2.0 与 NOTICE 中相关来源保留对应声明；这项只是制品归属记录，不构成新的运行时依赖。模型权重与转换工具依赖分别固定版本。[C40] · [C64]

### 7.8 把转换器当作数值边界：NVFP4 repack、量化与元数据分别验收

decodrs 的 Qwen4 转换器对 routed experts 重排 NVFP4 nibble/scale 布局，但对 dense trunk、shared expert、LM head 等使用 Q8_0，对其他小矩阵使用 BF16/F32；DFlash2 转换也包含 Q8_0 投影。因此“NVFP4 权重可以无损重排”不等于“整个模型转换保持原值”，更不等于与本项目 P0 的全部路径等价。[C33] · [C34]

本项目现有 loader/资产路线继续保留。可增补一个 tensor 级转换清单：

| 字段 / 检查 | 用途 |
|---|---|
| 源 snapshot、tensor 名、shape、dtype、hash | 证明读取了哪份权重，不仅保存模型仓库名 |
| 操作类型 | `bitwise_repack`、维度置换、归一化偏移、显式量化分别记录 |
| 格式参数 | nibble 次序、子块 scale 编码、全局 scale、group size、行/专家 stride |
| 模型变换 | GDN value-head 置换、norm 的 +1 约定、QKV/HC 拼接、PLE shard 身份 |
| 共享假设 | gate/up 共用 scale 等前提必须检查；不能只从一个张量取值后假定另一张量相同 |
| 输出一致性 | 元数据/tokenizer/template 与当前 checkpoint 对应，引用 PLE 文件也绑定内容身份 |
| 完成标记 | 临时输出、完整校验、manifest 发布；中断产物不可被当作可加载制品 |

对于严格 repack，用独立 scalar decoder 比较转换前后表示值；对于 Q8/其他量化，单独报告误差、目标质量与 draft 接受变化。CPU 参考尽量不复用同一段转换逻辑，防止双方犯同样的位序错误。以上设计可并入 IR-02/18/24，无需现在转换整套权重。

decodrs 的分块 sidecar 校验适合借鉴为**可选的加载/异常定位工具**：校验权重、PLE 行和 staging 数据时区分制品错误、传输错误与计算错误。其 sidecar 打开时校验格式/长度，但不是每次重新计算整文件 SHA；`O_DIRECT` 诊断也可能退回普通读取，故不能仅凭日志文字断言物理介质根因。我们的回执应区分“未校验、局部校验、完整校验”，校验失败停止使用对应资产，不自动替换模型或继续发布状态。[C35]

### 7.9 依赖治理：学可追踪组合，不把两套服务运行时带进主路径

Quasar 的 `pyproject dependencies=[]` 只是自身包的安装元数据，不能理解为零底层依赖。其 Docker 固定了 SGLang SHA、CUDA 13.0.3、PyTorch 2.14.1/cu130、FlashInfer 0.7.6.post1 与同版 jit-cache、TileLang 0.1.12，并依序应用 20 个 patch；AOT 扩展面向 SM120a/121a。`uv:latest`、基础镜像标签和 apt 包仍未形成完全内容寻址的锁定环境。[Q02] · [Q03] · [Q11]

本项目继续使用既有 Rust/CUDA 依赖结构，只在以下三处补强：

1. **构建清单**：Rust、nvcc/PTX ISA、实际 sm target、host compiler、依赖锁、fatbin/symbol、可选 feature、来源 commit、patch 顺序与摘要形成一个 manifest；保留原 NISA-01/CI 成果。
2. **运行清单**：将 driver/device、有效配置和 selector 结果加入回执；诊断的模拟硬件档位必须标 simulated，不能用于实际 fit verdict。
3. **候选隔离**：外部实现仅作为源码参考或隔离对照器；如确需 FFI，先证明 API/stream/allocator/error/cancel 的边界，不能从一个内核收益推导整套 Python/C++ 服务依赖有净收益。

Quasar 的 patch-apply、语法检查和 CLI dry-run 值得用于发现版本漂移，但并不证明模型正确。Infernix 也将转换器、物理 binding、只读参数与执行 Program 分开；可以吸收其“资产描述驱动装载与规划”的思路，而不要求把现有 safetensors 资产一次迁移成另一种容器。[Q06] · [Q07] · [I03]

本次固定的两个仓库标示 Apache-2.0；如果实际移植代码，按具体文件保留作者、许可证和 NOTICE/来源差异，并检查引用的上游片段。该记录随 patch manifest 完成，不另建阻塞当前计划的审批流程。[Q51] · [Q52] · [I01]

## 8. 性能体系：从已有 profile 到可用于决策的成本模型

### 8.1 目标函数先区分执行优化与模型选择

对同一目标语义下的执行优化，先要求正确性合同成立，再最小化实际返回 token 的成本：

\[
c(a,x)=
\frac{
T_{\mathrm{prepare}}+T_{\mathrm{draft}}+T_{\mathrm{verify}}+
T_{\mathrm{commit}}+T_{\mathrm{ingest}}+T_{\mathrm{host}}+
T_{\mathrm{transfer,critical}}
}{
N_{\mathrm{returned}}
}.
\]

其中 \(a\) 是候选动作，\(x\) 是当前长度、形状、状态与驻留条件。各时间必须采用不重叠的端到端定义，不能把已经含在verify墙钟里的传输再加一次。

做周期级预测时，可在未截断的常态轮次使用“平均每轮成本 / 平均每轮提交数”。最后一轮、EOS、输出上限截断和客户端取消都应使用实际返回数，不能一律按 \(1+\mathrm{accepted}\) 记收益。

对 T1/T2/T3 或训练后模型的选择，则使用任务级 Pareto 比较：

\[
\min_a\; \mathbb{E}[T_{\mathrm{task}}(a)]
\quad \text{subject to}\quad
Q(a)\text{通过预先冻结的质量门},
\; M_{\mathrm{peak}}(a)\le B,
\; a\in\mathcal{A}_{\mathrm{validated}}.
\]

**正确性与质量不是可以用更低延迟抵消的任意罚分。** 改变模型拓扑或目标语义的候选按C2评测；数值近似按C1，并同样通过预先冻结的质量门。路由策略只能在被允许的质量与资源域内选择。

### 8.2 第一版成本表的维度

从当前任务自然产生的数据构建，不一开始跑全笛卡尔积：

| 维度 | 第一版取值 / 处理 |
|---|---|
| 长度 | 先用已有正式提示与长度；32K/65K保留为原计划候选桶，先过容量检查，不能视为当前P0+DFlash2已支持域 |
| 任务类型 | 短问答、代码、长文续写、工具轨迹；同一内容的不同位置也分桶 |
| 目标 | trunk-P0先行；T2/T3与P1通过各自门后增加 |
| 草稿 | none、DFlash2、MTP；DMTP暂缓，重开并过原D0/D1后才加入 |
| k / depth | 按实际支持与合同，覆盖少量代表宽度 |
| commit | 当前state-only；replay保留为诊断/回退对照 |
| 缓存 | cold、GPU已存在、RAM恢复；NVMe后置 |
| 执行 | eager；Graph验证后加入 |
| 资源 | 实际可用显存、暂存峰值、host准备和搬运等待 |
| 状态身份 | 绑定binary/profile/plan/draft，变更后模型失效或重新校准 |

缺测域返回 **unknown**，用已经验收的固定配置；不要把最接近的一个测量点外推到200K、不同T或不同草稿。

### 8.3 遥测应复用现有 RunReceipt

建议在v1兼容扩展或新schema中加入以下字段；已有字段继续保留：[E05]

| 类别 | 建议字段 |
|---|---|
| 身份 | plan、target、adapter、draft、state ABI、effective kernel profile |
| 工作量 | 输入token、真正重算token、恢复token、返回token、丢弃token、已提交但未返回token |
| 周期 | k、accepted、bonus、各phase墙钟、GPU事件时间、host等待 |
| 内存 | 计划字节、allocator高水位、NVML/CUDA观测、graph、txn、draft、staging |
| 状态 | committed boundary、generation、缓存匹配边界、restore/recompute原因 |
| 决策 | 候选、拒绝原因、预测值、置信度、实际值、fallback原因 |
| 任务 | 完成/失败/取消、评分版本、工具成功、重复/死循环标记 |

“GPU忙碌时间并集”和“kernel时间求和”需要分开。多stream重叠时，求和可以大于墙钟；把它误当GPU使用时间会错误指导调度。

### 8.4 推进顺序

1. **静态表：** 从PW04/PW05、Q4-13M、Q4-14新回执生成成本表。
2. **离线回放：** 在未用于拟合的轨迹上比较固定策略与候选策略，计入切换代价。
3. **旁路预测：** 线上仅记录“如果选另一动作会怎样”，不改执行。
4. **受限启用：** 先在请求开始前选草稿/固定profile；同一草稿内的k变化单独验证。
5. **漂移回退：** 数据过旧、误差超域、频繁切换或预算不足时回到固定基线。

第一版不需要强化学习。查表、分桶、插值和保守阈值已足以暴露架构问题。

### 8.5 拟合和评价不能只看完成的快请求

记录在途请求、超时与取消；不要只拿成功完成的短请求训练成本表。策略未被选中时，标记其测量过期，后续用离线窗口重新采样，不在生产会话随意探索。DLB的反馈偏差教训对这里有直接参考价值。[W05]

策略验收使用配对轨迹，报告策略选择后相对固定基线的 regret、最坏退化桶和切换次数。一个总体均值更好的策略，若持续拖慢用户主要的长文/代码桶，不应成为默认。

### 8.6 观测补三种进展，回执保留证据等级

Dynamo 把 metrics、trace、log 分成各自的传输路径，并明确高频 trace 可因有界队列拥塞而丢弃。这适合诊断，不等于可靠实验记录。本项目继续以 RunReceipt 和冻结合同为主，外部 exporter 可选。[D04]

建议新增的不是一套大监控平台，而是能串起请求的最小观测：

| 进展 | 记录内容 | 不能证明什么 |
|---|---|---|
| 计算进展 | phase、forward/round 完成、GPU event、实际 graph launch/fallback | 不证明有 token 已发布，也不证明请求成功 |
| 状态进展 | target committed boundary、draft 对齐、pending anchor、state generation | 不等于全部生成输出都已给客户端 |
| 输出进展 | 生成/入队/服务端发布的序号、输出队列字节、阻塞时间、终态 | socket 写成功不等于客户端确认，更不等于下一轮 prompt 已包含它 |

`request_id / attempt_id / session_generation / plan_fingerprint / profile_revision` 关联日志与回执；request ID、prompt hash 等高基数字段不要作为常驻 metrics label。默认记录形状、数量、hash 和原因即可，完整 token 轨迹只在已有合同要求时保留。

当前 `model/src/request_log.rs::verify_round` 中存在 `graph_launches: 1` 的 Inkling 假设；Qwen4 仍 eager，接服务时必须改由实际执行路径报告，不能直接复用这个常量。未知字段写 unknown，不用推测值填成“已验证”。[E28] · [E01] · [E06]

诊断 trace 允许采样和丢弃，但必须报告 dropped count。正式实验的必需字段、逐轮边界或输出证据若缺失，结果标为 **evidence incomplete**，不能依赖采样日志给 PASS。历史合同不追溯追加字段；当前 Q4-14d 仍按 v228 已冻结检查器判定。[L22]

用户体验增加 TTFT 的分解、后续工具轮 TTFT、服务端发布的最大/高分位间隔、取消信号到 owner 观察/设备回收的间隔。投机一轮可突发多 token，平均 TPS 不能代替流式停顿；客户端实际接收间隔由 harness 另测，并注明计时位置。

### 8.7 借鉴 Planner 的校准和旁路机制，限制控制范围

官方稳定版的 throughput/latency/load 与 sla 模式不同，不能把它统称为默认按 TTFT/ITL 自动求最优。可借鉴的是模型就绪状态、配置有效域和 advisory 模式；不照搬副本扩缩容算法或控制周期。[D08]

本项目建议采用两个不同频率的过程：

- **离线或低频校准：** 从正式回执提取每 phase 成本、恢复成本、误差和有效域；配置/二进制变化时生成新 revision，缺少数据的桶保持 unknown。
- **执行边界的快速判断：** 在已验证动作集合中检查 deadline、预算、队列和状态是否仍有效；不重新拟合模型，不在 token 热路径跑全局优化。

每个建议都记录 `proposed → validated → applied/rejected`。滞回、最小收益阈值、有限切换次数和静态回退防止策略来回摆动；阈值先通过真实轨迹定，不从 Dynamo 默认值复制。CPU 模拟只能回答“在所用成本假设下是否值得试”，不能产出本机加速 PASS。

当前 Q4-14 同 target 动态 k 继续按原任务推进，不等待新控制框架。跨 T 的动作仍须 R03 质量门，跨 profile 仍须各自数值/质量门；第一版在请求开始前冻结。真实并发出现后才扩充公平性和 chunk 调度，遵守现行 STRATEGY 的重开条件。[L01] · [L17]

---

### 8.8 decodrs 的性能证据如何使用：保留条件，统一计时边界

作者报告的 3090 成绩值得作为“该方向可能有效”的线索，不能直接作为本项目目标或引擎排名。Qwen4 表格涉及 UD-IQ4_XS、NVFP4 routed experts + Q8 dense 等不同资产；输入经模板处理后长度不同；DFlash、普通 scheduler、多卡副本也不是同一个组合。[C02] · [C33]

| 外部材料 | 可以得到的结论 | 不能得到的结论 |
|---|---|---|
| Qwen4 单流，实际提示约 98/2,081/8,225 tokens，生成上限 200、greedy | 在作者配置下 DFlash 有吞吐收益；UD-IQ4_XS 短提示表中约 155.7→257.8 tok/s | 4090 一定有同等百分比收益，或一定优于本项目当前采用配置 |
| NVFP4 项目与 llama.cpp UD-IQ4_XS 的比较 | 两个具体部署方案的作者测量 | 同权重、同精度的内核实现胜负 |
| Qwen4 普通 scheduler 的 Agent trace | 多请求、共享前缀与持续批处理可能降低总完成时间 | DFlash 也已共享同一 scheduler 收益，或单活负载必然受益 |
| Agent benchmark 中 best-of-two / 单轮结果 | 可用于寻找候选与构造 trace | 本项目五轮交错、按预注册门判定的正式 PASS |
| 外部 Qwen4 与自己 plain 的 greedy 一致 | 作者两条路径在给定样本上对得上 | 已与独立模型参考完全一致 |

作者表格也有长提示 prefill 不占优的区间；不能只取 decode 最好的一格。部分 raw log 只指向作者本地路径，本次没有取得可独立重算的完整运行归档。与本项目比较时，仍先使用冻结 token IDs、同权重/量化、相同 context 与输出规则，区分客户端和引擎计时。[C02] · [C03] · [C38]

源码还揭示四个应补进自己的回执合同的细节：

1. **首 token 与 decode 口径。** decodrs DFlash 的首 token 在 prefill 计时内选出，decode 计时从首 token 回调之后开始，而 generated count 包含首 token。短输出不能简单用 generated/decode_ms 得出可比较的 TPS。
2. **恢复与保存不是免费。** 该路径的 prefix restore 在 prefill timer 之前，cache save 在 decode timer 结束之后；Mutex 排队也不在这两段中。`prefill_ms + decode_ms` 不代表请求端到端成本。
3. **接受率不是每轮实际产出。** generic server 的 `1 + accept_ratio` 不适合直接解释七个 draft 的验证块；记录 `proposed / accepted / committed / new_output / delivered / verify_rounds`，首 token、tail、EOS/取消截断分别统计。
4. **SSE chunk 不等于 token。** 一个事件可以携带多个 token 或只含协议内容；客户端 fragment 时间可反映体验，但不能冒充逐 token ITL。使用模型 token 计数与客户端 wall 双口径，并保留错误和取消请求。[C16] · [C27] · [C38] · [C53]

正式端到端成本至少包含排队、状态恢复、host 准备、prefill、verify/draft/commit、输出背压与必要状态保存。若为了分析另报稳态 GPU 时间，应明确排除项。缓存命中次数、Graph 命中率与接受率都只是解释变量，最终看实际返回成本、TTFT/尾延迟和有效质量。

launch census 的另一项启发是剔除测量自身的扰动。decodrs 文档中逐 op 同步与无同步 wall 有明显差额，且示例来自历史 FlashNext，不是当前 Qwen4。我们的优化预算先基于当前采用路径的低扰动计时，再用 profiler 解释；不能把人为插入的同步耗时当作自然可消除的 kernel 成本。[C36]

### 8.9 成本反馈要分路径：统计只能选策略，不能承诺资源

Quasar 0019 用位置 survival 与固定屋顶模型选择 verify 宽度；base/draft/knee 等参数来自其环境。Infernix 提供了另一种可借鉴组合：prefix 恢复使用传输成本加剩余 prefill 模型，H2D 从足够大的实际恢复测量中平滑更新，prefill 在单独运行的完整提示上校准倍率。它还明确说明成本模型只用于 source 排序/保留价值，不决定可行性。[Q31] · [I13] · [I14]

对于本项目，可将已有 P00 账本扩展为三类成本，分别采样和失效：

- **执行成本**：以实际 `weight_state_profile/numeric_mode/phase/rows/context/T/draft` 为 key；记录完整 round 的 proposal、verify、commit/catch-up、采样、host/D2H/同步，不仅是单核事件。
- **恢复成本**：固定开销 + bytes/bandwidth + 解压/校验/安装/catch-up；把共享 PCIe、PLE 和专家流量单独标记，不将重叠事件简单相加。
- **保留价值**：预计复用减少的重算时间，扣除 capture/write/restore 与占用其他资源的机会成本；命中率和 reused tokens 只是输入指标。

初期只做 shadow 记录，不改变默认选择。每条成本有 sample_count、年龄、有效域、测量来源与误差；稀疏桶回退到保守固定方案。Infernix 的默认 H2D 约 50 GB/s 系作者机器先验，不能作为 4090 本机数值；其 online 方法也不要求照搬 64 MiB 最小样本、0.25 新样本权重或 3 次起效阈值。[I13] · [I14]

不要概括为“全路径在线学习”。Infernix 的单行 MTP 和多行 DFlash2 有不同在线计时/拟合，而单行 DFlash2 auto 仍保留固定成本先验，源码说明先前在线拟合曾带来回退。候选研究应先比较固定、shadow、有限自适应，按真实任务完整耗时决定是否采用。[I29] · [I30]

## 9. 资源体系：从 MemoryPlan 到真正的准入

### 9.1 先修完整账本，而不是立即换 allocator

F03已经证明设备状态的公式与分配可以对账；仍明确有以下未解释部分：[L01]

- 权重实际分配比catalog大约多 **251.7 MiB**；
- 某个tmax=128的事务配置中，账本外部分159.3 MiB，而workspace估计33.0 MiB，差约126 MiB；
- 首次verify、draft attach、Loop scratch、Graph捕获、转换/repack都可能产生不同时间点的峰值。

因此先把当前分配点登记完整，再把适合的分配接到 `BudgetArbiter/Arena/Slab`。如果一开始同时更换所有地址和生命周期，会给已通过的状态合同带来无谓风险。

### 9.2 完整峰值公式

用分配生命期计算峰值，而非只算长期对象的总和：

\[
M_{\mathrm{peak}} =
\max_t\left[
W_{\mathrm{shared}}(t)+W_{\mathrm{experts}}(t)+W_{\mathrm{draft}}(t)+W_{\mathrm{adapter}}(t)
+S_{\mathrm{target}}(t)+S_{\mathrm{draft}}(t)
+A_{\mathrm{workspace}}(t)+R_{\mathrm{txn}}(t)
+G_{\mathrm{graph}}(t)+I_{\mathrm{staging}}(t)
+C_{\mathrm{context/modules}}(t)
\right].
\]

这里shared weights与experts是互不重叠的分类；不能把“全部weights”与“experts”再加一次。被多个请求共享的只读权重只记一次；每个Session的可变状态单独记。

主机侧同时记录：

- 应用真正分配的pageable与pinned字节；
- RSS与可用主存；
- 文件页缓存、映射和显式缓存的区别；
- adapter/量化转换临时副本；
- staging队列在途字节；
- CPU reference和正式服务是否同时占用内存。

### 9.3 已发现的容量口径冲突

源码静态常量是 **24,564 MiB**，默认free margin为 **1,024 MiB**；v221的DMTP评估使用 **24,110 MiB** 作为板卡总量，并为D0另设 **256 MiB** 余量。这些数值存在口径或采集时点差异，本次没有连接主机，不能替用户选一个作为真实容量。[E03] · [L01] · [L07]

后续每份容量回执必须记录：

1. `cuMemGetInfo total/free`；
2. NVML total/free及进程占用；
3. context建立前后的差值；
4. 稳定服务、显示或其他进程占用；
5. 本实验冻结的reserve值及其来源；
6. 已解释/未解释的差额。

**DMTP的256 MiB是该候选的冻结门，不自动取代原1,024 MiB规划余量。** 在新容量合同冻结前，两者均如实保留；无法解释的组合只做报告，不据此自动分配到极限。

### 9.4 资源准入分两级落地

**第一级：事前估算 + 全部分配观察。**

- 构造Session前评估目标容量、tmax/lmax、T、draft和必需snapshot/record；
- 新draft、Graph、事务buffer的lazy allocation提前登记；
- 超预算返回结构化原因和已验证的替代配置；
- 不能静默减少T、改KV精度或截断用户输入。

**第二级：Reservation实际约束分配。**

- 先申请预算票据，再分配buffer；
- 分配失败时释放本次取得的资源，不能留下半个可服务Session；
- attach、restore、capture都使用增量票据；
- 设备异步操作结束后才归还票据；
- 记录reserved、committed、used、high-water和fragmentation。

当前 `BudgetArbiter` 已有floor与高水位，空闲块主要按相同尺寸复用；不能认为“账面used较少”就一定有连续容量可分配。fragmentation应纳入拒绝原因。[E15]

### 9.5 在当前4090上如何排容量优化

推荐顺序：

1. 修正完整峰值统计和未解释分配；
2. 让既定 P1-Q8D 容量白名单真正接入 Session，按对应冻结数值/质量合同验收；14d 的 P1 prefill 单列算术路线；
3. 优化无效scratch、有效行上传和必要缓冲复用；
4. 按Q4-13M/Q4-14证据选择草稿；DMTP当前暂缓，重开后仍需D0显存门；
5. 有明确长上下文需求后推进KV/indexer低精度；
6. 仍不满足目标时再评估专家paging或冷状态卸载。

当前采用 P0 的 routed experts 为 NVFP4，其他主干权重主要 BF16，activation/累加含 F32，QSA KV 为 F16。540 的 P1 prefill 仍使用这些权重/状态格式，但可改变 >8 行 launch 的算术；P1-Q8D/P2 的容量后端不能仅凭静态 profile 名称启用。[E01] · [E03] · [E33] · [E37]

### 9.6 资源价值不等于“命中率越高越好”

后续可以用“每额外驻留一MiB减少多少任务时间”比较缓存份额，但初期只做离线估计。KV、专家、draft和Graph的价值受任务与时间影响，不是可直接相加的常数。

例如保留更多专家可以减少H2D，却可能挤掉整个有价值的前缀；保留第二草稿可能提高某桶吞吐，却使长会话无容量可运行。应比较**完整任务成本与可服务容量**，不是分别最大化命中率。

### 9.7 将评分、负载预约与真实内存预留分开

Dynamo router 的缓存 credit 可以降低排序分数，但可远端获取的块仍计入 booked prefill，因为实际获取可能 miss。这揭示了本项目必须保留的边界：**预测能省下计算，不等于已经拿到状态或资源。**[D03] · [D17]

建议使用三份不同的数据：

| 对象 | 表示什么 | 谁负责释放/更新 |
|---|---|---|
| CostEstimate | 某个观测版本下的预计排队、恢复/重算、执行成本 | 无资源所有权；过期就失效 |
| WorkBooking | 已分配请求的预计剩余工作、排队占位 | request attempt 生命周期，对失败/取消幂等结算 |
| ResourceReservation | 真正保留的 GPU/RAM/staging/graph 资源额度 | 资源 owner；最后设备引用结束后释放 |

后续候选流程为：**能力/状态身份过滤 → 可达性过滤 → 成本比较 → owner 确认并取得 lease → 增量资源预留 → 复核 generation → 执行。** 单 owner 实现可把确认和预留做成短临界区；跨 owner 时定义固定锁顺序/释放重试，不能持目录锁等待 I/O。

本机的排序成本可以用同一单位表示：

\[
\widehat L(a)=\widehat W_{\rm queue}(a)+
\widehat T_{\rm restore/recompute}(a)+
\widehat T_{\rm remaining\ work}(a).
\]

这是建议模型，不是 Dynamo 公式的原样移植；其 block 权重并非毫秒。若为 TTFT 和后续间隔分别建模，应先施加各自服务约束，再比较候选，避免一个混合分数掩盖长尾和质量。

预测命中尚未确认时，有两种合法做法：预留命中失败后的最坏合法路径；或命中失败就结束本次恢复，重新准入后再重算。不能只按理想命中预留，再在同一票据下临时全量 prefill。预算按生命期峰值计算；互斥的恢复/重算路径取相应峰值，不机械相加，但确实共存的新旧状态、源 lease、staging 必须计入。

队列容量、等待首 token 的占位和完整请求的活跃占位也应区别。收到 bootstrap 元数据或首 token，不代表全请求资源已归还。Dynamo 的本地 admission 文档同样区分等待结束和完整流结束；本项目保持一个活跃 Session，先补正确结算即可。[D06]

新增 Q4-14c 排序 scratch 为 `4*(tmax*top_k + experts + 1)` 字节，应列入 scratch 对账。这是全驻留专家计算的临时索引，不是专家 paging 或缓存目录。对新 restore/attach 先加增量预留，不要求全仓 DeviceBuffer 一次迁移。[E26] · [E01]

---

### 9.8 页与 recurrent slot 共用预算值得借鉴，仍须补全进程峰值

decodrs scheduler 将 KV pages 与 recurrent-state slot 放进同一份可比较的 byte/unit budget，并对 prompt 与一段 decode 未来增长做预约。这对 hybrid 模型比只统计 KV pages 更合理；但它并不自动包含模型常驻、arena、Graph、临时 counter、rollback record、草稿和 host pinned buffer 的全进程峰值。[C17] · [C18]

本项目 F03 可以吸收这种统一计费方式，同时维持第 9.2 节的完整账本：

- **常驻池：** 权重、布局转换副本、长期 state 与 graph 引用的缓冲区；
- **容量增长：** QSA pages、每个 Loop visit 的 recurrent/conv state、prefix 镜像和 draft ring；
- **本轮工作区：** expert sort、Split-K partials、QSA partials、record、临时 metadata；
- **重叠峰值：** capture warmup、旧新 buffer 共存、COW 尾页、异步 staging、恢复安装；
- **主存：** mmap 活跃工作集、预打包专家、页锁定 staging、CPU oracle 与文件缓存竞争。

外部内核的 scratch 也不能漏算。例如其 Split-K partial buffer 按输出 tiles、rows、K 分组和分片宽度相乘；QSA partial buffer 按 rows、heads、attention tiles 与每 tile 累积量相乘，往往远大于计数器本身。迁移时从实际 launch shape 推导字节数，不直接照抄外部常量。[C08] · [C11]

预算可复用只在**生命周期不重叠且地址不再被 Graph/event 引用**时成立；不能在两个名字不同的字段中重复计费，也不能因它们“通常不同时用”就只计最大值。先为当前 Session 增量登记真实分配与 lifetime，后续确有共享需求再接统一 arena。

`decode_reserve` 一类预约只是有限前瞻，不是保证整个输出一定有空间。到预约边界前要再次准入；本项目首版单活服务可保持简单的总容量检查，不必为吸收这一机制立即实现 eviction/preemption scheduler。

### 9.9 完整峰值新增三类差额：14d scratch、codec plane、Graph 代次

**14d 的增量必须归入现有 F03。** 令 `s=tmax×top_k`、`h=hidden`、`i=inter`、`e=experts`；moe/all 的新增 QAct 同时持有 int8、每 32 元素的 f32 scale 和 f16 副本，另有 work items 与索引。仅 payload 的静态增量为：

```text
QAct pair    = (1 + 4/32 + 2) × s × (h+i)
             = 25/8 × s × (h+i)
work items   = 12 × (e + ceil(s/64))
slot indices = 4 × s
Δscratch     = QAct pair + work items + slot indices
```

原 xr/act、14c sort 缓冲仍在；以上未含分配粒度、allocator/CUDA 开销与其他峰值，dense-only 不分配这一组 P1Moe。540 未修改 MemoryPlan 的 workspace 公式，因此不能从 F03 状态子门 PASS 推出整机峰值已精确。[E33] · [E34] · [E37]

**codec 容量**计入 payload + block/global scales + QSA index/tail/exact window + codec workspace + fallback；RAM 镜像还要算 pinned slab、对齐、double buffering 与 checksum staging。NVFP4 KV 的有效节省率不能只写“4 bit 对 16 bit = 4×”，更不能从一类 KV 比例推导全部 Session 容量。

**共享工作区容量**按互斥 selector 分段的最大需求配置，前提是确实共享同一分配，且没有仍在执行的异步使用；**Graph 总驻留容量**另计全部存活 executable、不可共享的 captured buffers/私有池、并发 stream workspace，以及仍被旧 graph 引用的 retired generations，并按真实共享关系去重。Quasar 的 direct QSA 在不同 rows 使用不同 tile，最大行数未必给出最大 scratch；mc_topk 扩容后保留旧地址以保护已捕获 graph，故“当前最大 buffer”不是总占用。[Q18] · [Q22]

对 24 GB GPU / 64 GB 主机，最终约束仍由真实 allocator/reservation 决定。压缩格式的平均容量、Quasar 的 fits 建议、Infernix 的成本评分和 SSD 写入策略都是不同层次，不能替代硬资源预留。新字段先以兼容方式补入观察，不增加正在验收的 14d 门。[L22]

## 10. 服务与调度：把CLI能力变成可用的会话能力

### 10.1 Q4-15应当采用薄适配

当前API使用Inkling专用Session/Weights，chat模板、特殊token和输出parser也绑定Inkling；Qwen4主要在CLI运行。建议同时抽取薄Backend与ModelProtocolAdapter，复用现有owner thread、输入队列、取消和SSE。输出通道及旧request log的特定假设另按10.6、8.6节修正，不能仅替换Session就宣布服务接入完成。[E07] · [E16] · [E27] · [E28]

职责应包括：

- 解析并检查请求能力；
- 准备Session；
- prefill；
- plain step或speculative round；
- 提交并交付token；
- reset/cancel；
- 生成receipt；
- 查询当前容量和合法动作。

不要要求先完成通用continuous batching才给Qwen4提供服务。

### 10.2 第一版仍保持单活跃会话

单卡显存接近上限时，并发执行不是无成本扩展。Q4-15第一版先支持**有界待处理队列、一个活跃Session及其合法多轮增量**，把排队时延、取消和反压测清楚。冷Session保存/恢复属于后置扩展，等待完整checkpoint合同通过，不作为薄API交付的新增前置。

若后续需要多会话交错：

- 先把只读Weights从Session所有权中分离为共享模型资产；
- 状态每会话独立；
- workspace采用独占lease或明确串行复用；
- 不为第二请求复制全部专家权重；
- 用实际prefill/decode竞争数据决定chunk大小。

`astral-runtime`的泛型原型可以作参考；是否合并到真实API线程是后续清理，不能仅为统一名字先替换已工作路径。[E01] · [E08] · [E09]

### 10.3 逻辑PD的具体落点

建议将执行拆为三个阶段：

1. **prepare_inputs：** 文件行读取、PLE查表、token与position准备；
2. **enqueue_compute：** 已就绪输入上的GPU操作；
3. **collect_outputs：** 必要logits或token回传、完成事件、receipt。

这个拆分同时服务Graph、异步staging、取消与profile，不要求把prefill和decode放到不同进程。

后续有两个以上活跃会话时，再评估有限prefill chunk与decode deadline；同一GPU上的计算时间不会因为逻辑拆分而消失。

### 10.4 服务验收应覆盖真实使用问题

复用T59/T60、XM和Pi实际harness，但按Qwen4 tokenizer/template重新建立输入身份：

- 输出长度、EOS、stop字符串与token边界；
- thinking/final/tool通道；
- 断开连接后不继续长时间消耗；
- 相邻请求不混入前次状态；
- prompt超限不隐式截断；
- 显存不足给明确拒绝，不在中途OOM后返回半个“成功”结果；
- 指定T/profile必须实际生效；
- 首轮和后续工具返回的TTFT分别记录；
- 并发排队不改变同一目标的输出语义。

这项工作使后续路由优化有真实任务负载可衡量，比独立开发一个Router服务更接近用户目标。

### 10.5 请求上下文与 StepOutcome：补语义，不急于统一 runtime

现有 API 已有队列、取消标志和单 GPU worker；泛型 runtime 则是另一条原型路径，其 `StepModel::step` 每序列返回单 token。它不足以表达 prefill 无输出进展、投机一轮多输出及 target/draft 的提交后处理。建议先让薄 Backend 表达真实执行结果，再决定是否合并 runtime。[E07] · [E08]

`RequestContext` 至少携带执行尝试身份、协议/目标身份、总 deadline、取消信号、输出 credit 和终态。子阶段继承总预算，不能每到 prefill/restore/decode 都重新获得完整 timeout；排队期限、执行期限、输出阻塞期限可以分别统计，但必须受总期限约束。

`StepOutcome` 至少区分：

- Progress：计算完成但暂不产生可发布 token；
- Committed：target/draft 一致边界、可交付 token batch、下一轮 pending anchor；
- Finished：完成原因与最终边界；
- Failed/Cancelled：状态是否仍可续跑、资源是否仍有在途引用。

这里是逻辑结果集合，不要求机械写成一个巨型 enum。每轮最大输出 burst 必须可估计；交付成功不能早于所需的 target commit 和 draft/MTP ingest。旧 attempt 的完成、取消或输出回调只能处理自己的资源，不得改变复用后的 Session。

### 10.6 有界输出与可取消背压

**当前缺口很具体：** API 等待队列有界，但每请求输出用无界 `mpsc::channel()`；HTTP 每连接创建线程，runtime 输出也无界。所以“入口队列有界”并不能证明 CPU 内存、输出积压和连接资源都有界。[E07] · [E08] · [E29]

服务第一版补以下限制即可，不需要连续批处理：

1. 入队同时限制请求数、累计输入 bytes/tokens 和已取消项；拒绝原因分清超限、暂时拥塞与不支持能力。
2. 每请求限制输出 bytes/token 数、未发送批次数和阻塞时间；连接数/线程数也设置总上限。
3. 投机轮前取得输出 credit，或使用一个有界的待发 batch；不能因队列满静默丢 token、改变顺序或退回无界缓冲。
4. owner 不在无限阻塞的 `send()` 里等待慢客户端。使用可检查取消/deadline 的 credit 或受控等待；不持有目录/预算锁等待外部消费。
5. 取消信号通过独立原子状态到达 owner，不能只放在同一条已拥塞的普通命令队列里。
6. HTTP writer 负责网络发送，Session owner 负责 GPU 状态；断连回调只能发取消，不能直接释放 Session buffer。

若背压使执行暂停，暂停点必须是已有安全边界。新 chunk 级取消承诺需要 prefill 内部实际检查点；只在整段 `prefill()` 前后检查，不能宣称任意 chunk 都能立即中断。

### 10.7 取消、健康与 drain 的完整语义

Dynamo 将取消上下文向下游传播，但官方明确：引擎必须主动观察并停止；收到取消信号的计数不代表 GPU 已停止。这一点应直接进入本项目服务合同。[D05]

| 情形 | 应有行为 | 资源处理 |
|---|---|---|
| 入队前校验失败/容量不足 | 明确拒绝，保留可重试信息 | 不创建半个 Session，不影响 worker 健康 |
| 排队时取消/过期 | 移除等待项，终态只发一次 | 释放队列/工作预约 |
| 正在计算时取消 | owner 停止新增工作，在合法边界结束或使会话失效 | 等已提交 kernel/copy/replay 完成后释放 |
| 已有 token 向外发布 | 不做透明重试来替换已发布前缀 | 明确部分输出/中断；工具副作用不自动重复 |
| 状态/设备错误导致 poisoned | 退出 ready，拒绝新准入，保留错误证据 | 依现有恢复或重建规则处理；计时 cooldown 不能治愈 |
| 服务 drain | 先停新准入，再按约定完成/取消已接收请求 | 等在途资源回收后关闭，不先销毁 context |

终态 Done/Error/Cancelled 对同一 attempt 只发布一次；终态之后不再输出其 token。输出前的重试也需要可辨认的失败阶段、有限次数、未执行外部副作用、旧资源处理完成和新 attempt 身份。单卡没有可接管的另一副本，不能把本地隔离描述成自动 failover。

进程活着、能接新任务、计算有进展、请求已完成分别观测。drain 时进程可以仍 live，但不再 ready。主动推理 canary 只在有需求时开启，不能混入正式计时窗口；对长 prefill 应识别真实进展，但不能无限延长用户 deadline。Dynamo 的 shutdown/health 机制提供这种分层思路，具体超时由本机合同决定。[D04] · [D07]

---

### 10.8 借鉴薄协议层，同时补上 decodrs 暴露的生命周期边界

decodrs 将请求格式化、tokenization、forward/generate、UTF-8 解码、stop 匹配、reasoning/tool parser 和 SSE 输出分开。这与第 10.1 节薄 Backend/ProtocolAdapter 的方向一致；可参考它的 fixture 与逐片段 parser 验证方法，无需引入其整个 HTTP/runtime 依赖。[C29] · [C30] · [C31] · [C54]

但其 HTTP token channel、scheduler 的部分 submit/event channel 仍无界，deadline/client-gone 主要在 token callback 观察。因此本项目继续要求：排队时可取消、prefill chunk/verify 边界检查、输出 channel 有容量、GPU 安全完成与客户端断开分离。不能把缓存或内存 credit 当作输出消费背压。[C27] · [C28] · [C25]

**本次发现的具体静态风险：** 固定 SHA 的 `DFlashSession::generate_with_sampler` 中，主 speculative loop 因 accepted EOS、replacement/bonus EOS 或 callback=false 而 break 后，仍可进入后续只检查输出长度与 context 的 tail loop；局部 stopped 没有成为 tail 的条件。普通中途停止且输出未满时，该路径可能再次 eval 旧 anchor、采样或回调。本次只做了控制流核对，未运行复现；不能将它写为本机实测失败，也不能将该实现当成已经验收的 drop-in。[C16]

由此补充请求级 `ExitReason`，并要求 terminal 状态不得启动新的生成轮次、重复消费 anchor 或新增 token 回调；本轮合法接受前缀所需的 commit、state-only 恢复和设备 drain 仍按既有事务合同完成，或明确将 Session 置为不可复用：

| 原因 | 是否可以继续 token tail | 状态与输出处理 |
|---|---|---|
| 完整投机块放不下，但仍有合法单 token 容量 | 可以 | 使用当前合法 pending anchor，继续检查 deadline/输出上限 |
| target/draft 继续且资源充足 | 不需要 tail | 开始下一合法轮 |
| EOS、stop string、输出上限 | 不可以 | 固化真实模型历史与可交付边界，执行必要的裁剪/重建 |
| cancel、deadline、client gone | 不可以 | 停止新增工作；已有 GPU 工作安全结束后回收 |
| 数值、设备或状态错误 | 不可以 | 标记失败；按恢复证明决定 poison/reset，禁止发布新镜像 |

同一张表适用于 CLI、API、plain、DFlash、MTP 和将来的 Loop speculative 路径。仅在 HTTP 层丢掉多余 token 不够，底层混合状态也必须停在可解释的边界。

协议方面，fixture parity 只证明所测模板案例。固定版本的 forced-function tool choice 存在当作 auto 处理的路径，格式识别也有启发式 fallback；本项目应显式拒绝尚未实现的选项，不能静默降级后宣称支持。template/tokenizer/format/effort 与规范化请求共同进入身份；UTF-8 任意切分、stop 前缀、工具参数跨片段和 reasoning 标记的输出必须重组一致。[C31] · [C50] · [C51] · [C52]

### 10.9 将模型提交、协议提交与资源退休分成明确步骤

Infernix 的请求模型先 preview 输出语义，再提交模型已接受前缀，随后提交 OutputSession 并发事件；Quasar 的 grammar flush 补丁尝试将可见输出与 retire 分离，但基类开关默认关闭，只有满足调用链前提的子类才能提前发送。二者都提示：是否“已经生成”不能只看 token buffer 已写入。[I03] · [Q39]

本项目在既有 StepOutcome/RequestContext 上补充：

1. `produced_count`：本轮执行得出的候选输出。
2. `accepted_draft_tokens`：本轮算法接受的 draft 数，不含 replacement/bonus；单独保留终止裁剪前的算法统计。
3. `committed_output_tokens`：经过 stop/EOS/请求预算处理后，提交到请求逻辑状态的输出数，可包含合同允许的 replacement/bonus 或 pending token；与 accepted draft 数没有通用的相等或大小关系。
4. `visible_count`：已交给客户端、不可再重复发送的输出。
5. `model_finished / output_finished / resources_retired`：三个不同事实，关闭连接或发现 EOS 不立即释放仍在 GPU 使用的 buffer。

正常请求的可见输出必须已完成逻辑请求事务；该事务可以包含原合同允许的 pending anchor/bonus，不要求它已经再次作为模型输入被消费（见 19.9）。stop 在投机块中间时，仅提交并公开合法前缀，同时完成所需的 state-only 恢复与异步 drain。取消后的未提交候选不得作为缓存端点发布；已经提交且符合缓存政策的前缀是否保留，由 owner 在清理边界决定。不能用“停止所有 kernel”描述实际无法中止的在飞工作。

单活服务阶段先实现这些边界、有界队列和终止 fixture。request/lane 分离、资源增量准入可在类型上预留；Infernix 的抢占、公平调度、下一轮空闲 prefill 只在以后出现真实多活/等待证据时再启用。[I03] · [I04] · [L17]

## 11. 前缀状态复用与分层存储

### 11.1 先做完整checkpoint，再做自动前缀树

建议顺序：

**同Session合法多轮增量 → 显式save/restore → 单分支前缀checkpoint → 跨会话前缀索引 → RAM分层 → NVMe冷缓存。**

同一Session继续消费追加token不依赖跨会话持久化；本节“先做完整checkpoint”只针对后续自动索引与存储扩展。

这样每一步都有独立正确性检查。不要把“保存几个KV buffer”直接宣传为自动prefix cache。

前缀索引键必须包含完整前缀依赖。token中间有变化时，其后的状态通常需要重算；混合递推模型还要求命中点对应可恢复的递推checkpoint。vLLM当前的hybrid prefix设计也体现了这类边界要求。[W07]

### 11.2 推荐的StateImage结构

第一版用显式manifest和独立数据段：

```text
StateImageManifest
  schema_version
  target_state_key
  committed_boundary
  pending_anchor
  component_list
    component_kind / visit / state_slot
    logical_position / valid_length / ring_cursor
    dtype / scales / layout_version
    byte_length / checksum / segment_reference
  optional_draft_state_key
  completion_generation
  checkpoint_contract_hash
```

此处是格式草图，不是已经实现的接口。

保存全部恢复所需的状态，而不是所有分配的buffer。可以重建的scratch不持久化；但“可重建”必须写清输入和计算成本。缺少一个GDN/PLE分量时，镜像不完整，不能退化成仅导入attention KV继续执行。

### 11.3 同一前缀也未必有相同状态

以下变化默认进入不同namespace：

- base/adapter/PLE资产变更；
- T、核心访问顺序、remaining-pass条件变更；
- QSA可见集、position/RoPE规则变更；
- 影响目标计算的KV或激活精度变更；
- 不同state ABI；
- prefill/decode采用不同循环计划但没有已验证的转换。

明确证明等价的特例可复用。例如现有T1 bypass与trunk的相同plan指纹和逐位回执可成为兼容依据；不能把这个特例推广到T2/T3。[E02] · [L01]

### 11.4 恢复与重算的比较

第一版使用保守串行估算：

\[
T_{\mathrm{restore}} =
T_{\mathrm{lookup}}+T_{\mathrm{read}}+T_{\mathrm{verify}}+
T_{\mathrm{decode}}+T_{\mathrm{H2D}}+T_{\mathrm{state\_fixup}}.
\]

只有在依赖DAG与实测事件已证明I/O/compute重叠后，才用实际critical path替代时间之和。不能一开始就取各阶段最大值，假定所有成本都能隐藏。

比较基线是**从最近可用checkpoint开始重算的成本**，不是总prompt重算成本。命中80K状态、仍需重算几百token，与完全冷启动是不同问题。

对单用户低并发，NVMe延迟更可能直接暴露在TTFT里；只有恢复节省足够大才值得保留。先测真实回访间隔和prefix长度，不把集群95–99%命中率当成用户常数。

### 11.5 RAM与NVMe的先后关系

**RAM阶段：**

- 受64GB主存和真实RSS/页缓存约束；
- 设有限额checkpoint池及有限额pinned staging；
- 常驻只读表、参考程序和文件页缓存不能在不同账本重复忽略；
- 不把全主存pin住；
- 保存/恢复与活跃decode争用PCIe，需限流。

**NVMe阶段：**

- 面向长间隔回访的冷会话；
- 先单个完整checkpoint文件，再考虑分块与按层读取；
- 使用临时文件、完整manifest发布和校验；坏块作为cache miss重算；
- 缓存可采用“崩溃后允许丢失”的持久性，数据正确性仍需验证；
- 按checkpoint增量写、去重与淘汰减少重复写，不每token强制落盘；
- 记录每次会话保存字节、恢复字节、有效命中、写放大和保留时间。

NVMe是容量和重算成本的工具；本方案不把每一步活跃KV从SSD读取设为默认。

### 11.6 按层异步恢复的后续门

完整镜像恢复通过后，才拆成ready事件：

- 权重与状态布局一致；
- 当前visit所需的全部状态已完成传输；
- 对应尺度、有效长度和ring边界已安装；
- 前驱计算与copy事件满足；
- 后续visit的预取不会挤掉当前working set；
- 取消时仍持有buffer直到最后引用完成。

按层恢复不是只看“copy已发出”。QSA visit须等KV、raw ring与block keys就绪；GDN visit须等递推状态与convolution尾部就绪；包含PLE阶段的visit还须等PLE历史。恢复合同必须覆盖该visit的全部依赖。

### 11.7 工具返回和上下文压缩的影响

Pi/context engine对历史做压缩、重排或模板变更，会改变token前缀。未来缓存回执应报告最长**逐token相同**前缀，而非文本看起来相同或语义相似的段落。

可在harness侧保持稳定system prompt和append式消息格式，提高复用机会；但这应是明确的接口约定，不要求用户为了缓存放弃必要的上下文管理。

### 11.8 StateCatalog 与 PrefixIndex：一个管所有权，一个给提示

建议把自动复用分成两个对象，第一版仍可放在一个进程内：

| 对象 | 权威性 | 最小职责 |
|---|---|---|
| StateCatalog | 对所管理对象的 ready、generation、lease、失效有权威 | 接收完整镜像发布，确认兼容与存活，决定是否可 pin/恢复 |
| PrefixIndex | 可丢弃、可重建的候选索引 | 根据完整 token 前缀和状态身份返回候选位置、边界、估计成本 |
| LoadTracker | 工作预约视图 | 记录等待/执行工作；不是内存引用计数，也不由缓存事件直接替代 |

`PrefixIndex.lookup()` 不能返回可直接执行的裸地址。它返回 hint；owner 的 `try_pin()` 才能形成带 generation 的稳定 handle/lease。候选可能已淘汰、传输未结束或仅拥有部分组件，此时按 miss/重新选择处理，不能“尽量恢复后继续跑”。

Qwen4 的可复用对象是**某个提交边界的完整 hybrid bundle**。连续 QSA 前缀、该边界 GDN 递推状态、convolution 尾部、PLE 历史、每 visit 状态和必要 pending anchor 必须对齐。几个不相邻的 KV 命中块不能相加成一个完整前缀，某段 recurrent 状态更不能从另一个长度补上。没有合格恢复合同的分量，目录不得宣称 ready。

淘汰分两步：先禁止新 lease，再等现有读/传输/Graph 引用结束后释放。重启或 owner epoch 变化使旧句柄、旧事件和旧 registration 失效；可持久化镜像只有经过完整重验证、重新注册和新目录发布后才能恢复使用，不必因此删除所有磁盘数据。

Dynamo 的 replay/snapshot 机制很有参考价值，但其 v1.7.1 索引恢复可能短暂暴露部分重建结果，恢复尾部也可能仍有缺口。本文的 owner-confirmed handle 是为执行正确性增加的约束，不能写成 Dynamo 已提供的强一致保证。[D13]

### 11.9 事件一致性：先简单本地目录，再条件性引入恢复日志

同进程、单 owner、直接同步更新目录时，先维持简单顺序关系即可。只有出现异步消费者、索引重建或跨进程消费，才增加以下协议；不为了复刻架构图先建事件总线。

每个 owner 的事件含 `owner_id / owner_epoch / seq / object_id / object_generation / state_key / committed_boundary / kind`。kind 第一版用 Stored、Removed、Cleared；状态位置改变可表达为旧位置失效和新位置完整发布。只为完整已提交镜像发 Stored，事务中的暂存 KV/递推尾部不进入可复用目录。

建议恢复规则如下：

1. 单个 owner/epoch 内 seq 单调递增，重复事件可幂等忽略；不同 owner 的 seq 不相互比较。
2. 检测缺口后标记该视图 dirty，暂停使用其乐观命中 credit；owner 的直接确认仍可独立工作。
3. 小缺口尝试有界 replay；历史不足则获取完整 catalog snapshot 与明确 high-watermark。
4. snapshot 在 owner 定义的一致切点生成；消费者先构建新视图，再接续水位后的有序事件。
5. 追赶缓冲溢出或仍缺序号时，继续保持降级，有限重试后重建/作为 miss；不把“收到一批事件”当作恢复成功。
6. 原子切换本地视图，或让查询显式识别重建中的版本；之后仍执行 owner 确认，避免快照切换与真实淘汰之间的竞争。
7. 重启使用新 epoch；不能仅复用 endpoint 字符串并继承旧 watermark。Dynamo 的 standalone 文档也专门提示了同 endpoint 重启的水位陷阱。[D18]

这些是本项目建议采用的较强发布规则，不是对 Dynamo 一致性的原样描述。测试先在 CPU 上注入事件丢失、重复、乱序、重启和并发淘汰；设备 round-trip 只在对应缓存功能进入实施时开展。事件恢复失败最多损失复用收益，不能让错误状态继续生成。

---

### 11.10 第一个可落地的复用场景：同 Session 的最近已提交前缀

decodrs DFlash 路径维护一份最近前缀缓存：target recurrent slot、相关页、已提交 token 历史与 draft KV/ring snapshot 配套保存；仅当缓存 tokens 是新 prompt 的严格前缀且容量满足时复用，分叉的尾页需要独立可写副本。完全相同 prompt 不命中，内部公共前缀也不命中；普通 scheduler 的 radix cache 是另一套机制。这证明 hybrid prefix reuse 可以在完整分布式目录之前实现，但不是任意历史截点可恢复，也不是跨进程持久 checkpoint。[C16]

本项目可在 Q4-15 的多轮增量与 IR-09 之间增加一个较小的实现台阶：

1. **先仅支持一个 Session / 一个 target identity / 一个最近合法边界的严格扩展。** 新请求渲染后的实际 token 序列必须完整包含缓存前缀，且至少有一个合法新 token 用于继续计算；消息文本相似不能命中。
2. **缓存对象以 committed boundary 为准。** 输出中的 pending bonus、被 stop 屏蔽的尾部、正在 verify 的 provisional 行不混入；若最后一个可见 token 还未 consume，则显式保存 pending anchor 或下次重算它。
3. **目标与草稿分别声明是否可恢复。** target 可复用但 draft snapshot 不兼容时，只在存在已验证的重建路径时恢复；否则完整回退，不能伪造草稿进度。
4. **部分尾页采用 COW，recurrent/conv 状态采用真实快照。** 共享不可变完整页不能被后一个请求修改；GDN/PLE 不能靠修改长度“退回前缀”。
5. **缓存保存失败是受控 miss。** 若 live state 已部分损坏则不是普通 miss；先重建 Session。保存/恢复、COW、再建 draft 和显存机会成本全部计时。

首版以严格扩展为支持域。完全相同 prompt 若没有同时保存经过验证的 next-logits/head-input，就按 miss 处理；不能从最后一项 recurrent state 再消费同一个末 token 来“补算 logits”。若新请求在缓存末尾之前分叉，而没有该较早位置的 recurrent snapshot，就从更早合法点或头部重算；不能沿用更晚的 GDN 状态。上下文压缩和工具返回改变 token 前缀时同理。

这项可减少真实 Coding Agent 多轮的重复 prefill，但本项目没有该路径的收益回执。先测固定输入的 2–3 轮场景和缓存 miss/cancel，再决定是否进入自动树索引；不把原本单活薄服务挂在完整 StateCatalog 后面。

### 11.11 页树、copy-on-write 与驱逐：保留成本模型，后置复杂调度

decodrs 的普通 scheduler 将完整页共享、尾页 COW、recurrent checkpoint 与前缀树关联，驱逐优先级参考相对祖先 checkpoint 可省的重算 token。这比简单的最长前缀/LRU 更接近计算价值，适合第 9.6 节与 IR-10 的后续细化。[C19] · [C20]

迁移到本项目时，“省多少 token”还应经固定 T/profile、context、cached components 和状态重建成本换算为本机时间。T3 的一次重算、不同 KV/state 格式的镜像字节、draft 重建与 RAM 恢复成本都可能不同；不能把外部 token credit 直接当毫秒或容量授权。

建议只有在确实保存多个可复用状态时引入树；多个 checkpoint 产生容量压力时先只做冷状态驱逐。只有真实多活请求与排队 trace 满足原 STRATEGY 的重开条件，才评估活跃请求抢占及其重算、数值和公平性成本。每个共享页/slot 都带 owner generation 与明确引用关系；只读 checkpoint 可被引用，活跃 recurrent/conv state 必须私有或经真实复制安装，引用计数不能使可变 slot 自动可共享。复用任意前缀必须同时找到合法 recurrent checkpoint。树删节点、资源回收、旧事件到达和同地址重分配由 owner 协议兜底，而不是假设索引永远同步。[L17]

### 11.12 用“块索引 + 稀疏完整状态点”处理混合模型前缀

Infernix 没有把每个 token block 都当成可独立恢复的模型状态：块树复用 KV，完整 recurrent/PLE/QSA/draft StateImage 只在选定 frontier 保存。一次命中必须同时找到 token 路径、可恢复状态点与完整可用的块；`cached_tokens` 可能远大于真正的 `resumable_frontier`。[I05] · [I07] · [I08]

这与本项目现有 IR-36 的起步方式一致。建议继续分三步：

1. **最近一次同 Session 严格扩展**：只复用上一轮已提交状态，记录 token 前缀、有效配置和 frontier，不先建通用树。
2. **少量语义状态点**：系统/工具定义边界、assistant generation opener、用户显式证据边界；由真实模板产生 token 位置，不能从字符串字符数猜。
3. **有复用证据后再扩展块树和 RAM tier**：新增状态点时按 capture 字节、split 额外计算和预计复用价值决定；再考虑几何历史梯子和跨请求共享。

Infernix 的 tap planner 区分 Exact 与 Flexible：前者在语义边界切 prefill，后者靠现有 chunk 边界，降低额外计算；对多模态区域设 exclusion，避免恢复到半张图或仅靠 token key 混淆媒体。可借鉴这些规则，不能照搬 max_taps=8、4096-token ladder 等作者参数。[I17] · [I18]

Exact tap 也可能改变 prefill 算术分段。当前 14d 的 >8 行 selector 使最后短 chunk 与主 chunk 走不同路径；保存位置与恢复 grid 因此属于执行合同。近期默认只在已验证的 chunk 边界保存，其他切点独立验证，而非为了命中率任意切分。

### 11.13 多平面缓存格式：数据、scale 和 ready fence 必须同行

Quasar 0017 新增 FP4 host pool：packed K/V bytes、K/V block scales 是不同物理 buffer，host 页大小必须与 device 一致，按每 token scale 宽度计量。它提供 multi-buffer 页描述，明确拒绝将其当作单一 flat page；FastFile 也只有支持相应 vector/direct I/O 时才接受。普通“复制 KV 内存”接口无法自然覆盖这一对象。[Q29]

本项目若以后采用压缩 KV，应在现有状态镜像中加入：

```text
StatePlane {
  component / visit / layer
  encoding + codec_version + layout
  logical_extent + physical_bytes + alignment
  code_plane + block_scale_plane + global_scale_identity
  source_generation + destination_generation
  completion_fence
}
```

其中全局 scale 若作为模型只读参数保存，镜像至少绑定其内容与 epoch；若允许运行时变化，则旧 codes 必须同步重编码或原镜像作废。QSA raw tail、index keys、exact window 仍是独立必需组件，不能因“KV codec”字面只保存 K/V。[Q17] · [I05]

传输可按层提前准备，但 `Ready` 发布以目标恢复计划所需所有 plane、状态组、元数据与后续 catch-up 完成为准。失败时回收本次目的 reservation，保持源镜像有效；不能先在目录发布长度，再等待 scale 或 recurrent 状态到齐。

### 11.14 MTP continuation 与恢复来源：细化已有事务，不另造缓存系统

Infernix 的 MTP anchor 最后一个 cell 可能编码 prompt 后续 token。复用同一 token block 而 continuation 不同，不能直接共享最后一页：插入 twin 时检查 continuation，恢复分叉时对 anchor 做 COW。DFlash ring 也有独立 frontier，可能需要先补齐特征。[I07]

这两点对现有设计意味着：

- 缓存对象除 `prefix_token_hash` 外，需要记录那些依赖下一 token/特征的边界语义；不是所有组件都具有“只依赖前缀”的同一范围。
- 源目录给候选之后，owner 验证组件有效性、pin 源、预留目的、执行 COW/restore，再原子安装。
- 原地恢复、COW、重算最后边界三种方式需要各自成本与状态合同；未实现某种方式时明确 miss/rebuild，不静默共享。
- 初期只验证当前已支持的普通 trunk + MTP/DFlash 路径；本项目 Loop attach 仍拒绝，不能从通用镜像接口推导已开放。

Infernix 对 paused resume 优先最深状态，避免因暂时无 room 就回到很浅的前缀重算；新请求只允许有限浅退。可借鉴“恢复等待”和“重算”的成本区分，但我方单活阶段无需实现全部抢占策略。[I15] · [I16] · [E33]

### 11.15 持久化要能失效、能拒绝坏条目、能保住上一版

Infernix 持久格式 v8 保存 magic/version、fingerprint、geometry、块/状态索引、header 和 slab hash；写临时文件，先数据后表头校验，flush 后 rename；失效或损坏条目不作为合法 prefix，读取失败时清掉半恢复索引。源保存要求无在飞转移，SSD 引用先完成持久化。这比仅 mmap 一段 buffer 更接近可维护的缓存生命周期。[I10] · [I11] · [I12]

可吸收的最小合同是：**明确版本 → 验身份和边界 → 验数据完整性 → 在隐藏目的区恢复 → 原子发布 → 失败保留旧缓存或退回重算**。资源限制先检查文件声明的长度、条目数和总字节；每个缓存失败返回可诊断的 miss/invalid，不变成无依据的模型输出。

不照搬 raw C++ struct 序列化：该实现的部分 meta 按 `sizeof/memcpy` 写入，不能据此承诺跨 ABI/编译器/字节序互通。本项目格式用固定宽度字段、规范字节序、section 长度与 schema 版本；内容 hash 用于损坏检测，制品来源身份用已有摘要合同。持久 prefix cache 仍是可丢弃的推理加速数据，不是训练权重/优化器 checkpoint。

在 RAM 命中价值确认前不引入 NVMe tier；SSD 写入按有界字节、并发 I/O、价值和当前任务优先级调节。Infernix 的 hourly budget 有“完整桶允许单个超大候选”例外，不能当严格每小时字节硬上限；本项目若需硬限制，应对全部写入计费，超大对象分段或延期。[I21]

## 12. 专家驻留、PLE行读取与统一搬运

### 12.1 统一预算，保留不同对象语义

| 对象 | 是否可变 | 淘汰后如何恢复 | 推荐策略起点 |
|---|---|---|---|
| trunk专家权重 | 推理中不可变 | 从可信已打包资产读入 | 当前全驻留；有容量压力再paging |
| PLE/embedding行 | 不可变 | 文件行读取 | 有界行缓存、去重与预取 |
| 已提交前缀状态 | 不可变镜像 | 从RAM/NVMe或重算 | 按复用收益保存 |
| 活跃GDN/PLE/Loop状态 | 可变 | 需一致checkpoint与重放 | 默认设备驻留 |
| draft状态 | 随接受前缀变化 | 恢复或重建特征 | 绑定目标边界 |
| workspace/txn暂存 | 临时 | 重分配/重计算 | 按生命周期复用 |
| Graph依赖buffer | 运行期地址受约束 | 重新绑定/capture | lease与generation管理 |

统一的是容量、传输在途字节和观测；不是让所有对象都通过同一个LRU实现。

### 12.2 PLE/embedding是当前真实可优化的host路径

源码通过bounded positioned reads读取大表行，未承诺整表常驻，也不是mmap实现。Session按token读取embedding/PLE行、准备host buffer，再上传GPU。[E17] · [E01]

建议先采集：

- 每次prepare的CPU时间；
- 行数与去重后行数；
- 文件读取字节与调用数；
- 热/冷页缓存下的尾延迟；
- pinned staging等待与H2D；
- 与当前token计算能否实际重叠。

若成本显著，再分步加入：

1. Session复用固定大小host buffer；
2. 只处理有效行；
3. 同chunk重复行去重、连续范围合并；
4. 有界行cache；
5. 下一chunk的host预取。

去重后scatter回原顺序，PLE hash与token历史不变。源码中的表被称作host table，不应据此估计“64GB已经全部容纳模型表”。

### 12.3 专家paging的进入条件

至少满足一个真实需求：

- 同质量profile的目标上下文放不下；
- 有明显收益的draft/loop状态缺容量；
- 更高质量权重方案需要少量额外驻留空间。

同时先在明确验证域内确认paging开销可接受，并用保守搬运量预算处理未覆盖负载。用实际trace计算每层、每pass、每token的专家集合与复用距离；观察到的miss分布不是所有负载的成本上界，不能从其他模型0.8% miss直接外推Qwen4。[W03]

第一版仅RAM→GPU，保留现有专家选择与执行算术，使用kernel-ready布局。静态专家裁剪改变模型，不属于这项C0搬运实验。

### 12.4 搬运成本估计和竞争

用trace实数估算：

\[
T_{\mathrm{copy,ideal}} =
\frac{\sum_{\ell,p} \mathrm{misses}_{\ell,p}
\cdot \mathrm{bytes\_per\_expert}_{\ell,p}}
{B_{\mathrm{PCIe,measured}}}.
\]

这是相同传输粒度和并发条件下的理想搬运时间估计，不是严格数学下界；实测带宽不一定等于可达带宽上界。控制、页错误、排队与链路竞争需要另测。Loop增加visit可能改变专家复用；verify多行的专家并集也可能更大，应分别统计。

专家H2D、前缀恢复、PLE行上传共享带宽。建议定义简单的transfer队列与优先级：

- 当前step必须的数据最高；
- 已承诺的会话恢复其次；
- 下个chunk或下一层的预取更低；
- 冷checkpoint写回最低。

第一版采用有界队列与显式优先级，不引入复杂在线最优化。

### 12.5 chunked prefill与paging联合实验

大chunk可能增大临时状态和阻塞时延；小chunk可能重复搬运大量专家。实验至少联合扫描：

`chunk × expert_slots × T × verify_width × cache_hit/delta`

先用trace回放剪枝明显不可行区域，只保留少量候选上GPU。报告cold/warm TTFT、每返回token耗时、实际搬运字节、显存/主存峰值和任务总时长；禁止只报某个hit rate最优。

### 12.6 Graph与专家slot

如果后续paging和Graph结合，可保持GPU slot地址稳定，通过expert→slot映射复用图。但必须保证：

- 所需专家copy完成后才执行；
- scale和权重是同一版本；
- gather/scatter及route合并顺序满足原合同；
- slot被图引用期间不可回收；
- slot数量或布局变更使相应图失效；
- 一次prefill触达专家数超过slot时，有明确waves或失败策略。

不可在图回放中把“不在GPU”误当作“这个专家可以不算”。

### 12.7 TransferDescriptor / TransferTicket：数据到了，还要证明状态可用

描述符和票据是本项目的建议对象，首版用已有 GPU/RAM 路径实现：

| 对象 | 保存内容 | 生命周期 |
|---|---|---|
| TransferDescriptor | state key、layout/ABI、组件与长度、逻辑边界、owner/对象 generation、源位置与目标能力 | 不持持久化裸设备地址；用 owner 能验证的句柄 |
| SourceLease | 源内存/镜像、必要 registration、不可变读取边界 | 最后读取完成前不覆写、不释放 |
| DestinationReservation | 目标分配、安装暂存、必要双缓冲和错误回滚空间 | 安装成功后转为状态所有权；失败待设备引用结束释放 |
| TransferTicket | 提交状态、producer/copy/consumer 顺序、完成事件、取消状态及两端资源 | 上层超时/drop 不自动结束底层生命周期 |

必须区分 **元数据可用、源数据已准备、字节传输完成、全部状态安装完成、对外 ready**。Dynamo 的 SGLang bootstrap 先行和 P/D 两腿管理，正好说明这些不是同一时刻；NIXL 负责搬数据，也不会替引擎安装 GDN、PLE、ring cursor 或 Loop 状态。[D14] · [D14b] · [D15] · [D10b]

```mermaid
stateDiagram-v2
  [*] --> Prepared
  Prepared --> InFlight: 资源和依赖就绪
  Prepared --> Aborted: 未提交即取消
  InFlight --> BytesReady: 后端确认完成
  InFlight --> Retiring: 取消或结果不明
  BytesReady --> Installing: 校验身份和组件
  Installing --> Ready: 一致边界原子发布
  Installing --> Retiring: 安装失败
  Retiring --> Aborted: 已确认不再访问资源
  Ready --> [*]
  Aborted --> [*]
```

Retiring 不承诺一定立即完成。提交状态不明或 backend 无法确认终止时，保持资源隔离并按设备故障流程处理，不能为了归还预算提前 free。Dynamo 的 handoff 源码也区分“确定没有接收方的准入拒绝”和“接收方可能已开始读取的传输错误”。[D14b]

本机实现时，先完成单对象同步、有界的恢复基线；真正做异步后需要 producer → copy → consumer 的显式事件顺序、受保护的 pinned staging、迟到完成的 generation 检查和取消后延迟回收。当前 H2D/D2H 的同步与 legacy-stream 等待承担真实保证，不能直接删去。GraphExec 本身不拥有所有引用 buffer，ticket/Graph lease 需共同覆盖最后使用点。[E06] · [E30]

若校验或某个 hybrid 组件安装失败，未发布的目标 Session 要回到明确空状态或直接销毁重建；不能将半恢复状态留作 cache miss 后续算。checksum、schema 或 stale-generation 错误不是允许忽略的性能事件。

### 12.8 后续跨设备扩展：拓扑和状态兼容先于评分

当未来确有第二设备、跨进程服务或外部后端互操作需求时，再增加 TransferBackend adapter。候选源与目的端联合检查：

- 模型/plan/状态语义和布局能否合法恢复；
- 内存类型、注册能力和传输 backend 是否匹配；
- 当前链路是否实际可达，是否仍健康；
- 源 lease 与目的端容量是否同时满足；
- 传输、安装、排队加总是否优于本地重算。

Dynamo 的 topology-aware fetch 限制源和目标属于可传输范围，fetch hint 也允许 miss 后重算。可借鉴这种可行性过滤，不能把同机、同模型名或检测到某个插件当成已可零拷贝。[D09]

对当前单 4090，先把 GPU/RAM/文件位置视作不同成本的存储层。缓存卸载可降低闲置会话占用，却不会自动解决活跃 prefill 的峰值；54K OOM 需要解释真实工作集并沿 P1/F03 等已有路径处理。只有同步恢复有净收益、实际流量出现争用后，才实验 overlap、chunk 与调度，不以 NIXL API 存在推导本机加速。

---

### 12.9 decodrs 专家缓存的实际成本：容量、同步与 Graph 一起计算

该项目的专家 paging 是真实可选实现：host 保留预打包专家，GPU 保留有限 slots；逐层取得 route IDs 后在 CPU 决定命中/驱逐，对 miss 上传，再把专家 ID 映射到 slot。默认路径不开启 paging；target pass 检测到 paged experts 后会暂停相应的 Graph replay。[C21] · [C22] · [C14]

启用配置还不等于实际命中：有效 slots 要满足 `n_expert_used <= slots < n_expert`，各层 gate/up 格式与 scale 也需满足融合条件，否则会走全驻留；server auto placement 仍按完整 device weights 估算，不随 slots 自动缩减权重需求。回执应同时记录 requested slots、effective paged layers 和实际 placement，不能只记环境变量。[C25] · [C63]

因此不能把“专家少驻留几个 GiB”和“全常驻 Graph 的吞吐”拼成一个预计结果。一次命中率很高的请求也可能增加逐层 D2H、CPU 调度、H2D 和 launch 等待；多个输出/verify 行的专家并集还会改变 miss burst。

本项目沿 IR-14 的原进入门，先记录下列 trace，再决定是否实施：

| 必须记录 | 影响的判断 |
|---|---|
| 每层/visit/轮的专家集合与复用距离 | 是否存在可稳定减少驻留的工作集 |
| prefill chunk 与 verify k 下的专家并集峰值 | slots 是否足够，是否出现抖动与串行上传 |
| route IDs 下传、CPU 选择、上传与重映射时间 | 命中之外的固定开销是否抵消收益 |
| 实际 PCIe bytes、staging 峰值、pinned RAM | 64 GB 主存能否容纳且不挤压 PLE/系统工作集 |
| Graph break reason 与重捕获次数 | paging 相对已优化常驻路径损失了什么 |
| T1/T2/T3 各 visit 轨迹 | 权重复用是否真的形成局部性，不能先验假定循环必然高命中 |

第一版若实施，先用同步、单 owner 的可解释 miss 处理；slot 只有在引用它的 GPU 工作完成后才能回收，mapping 版本与 Graph generation 绑定。预取或共享 slot 多 stream 化只有在事件/lease 已成立且 trace 支持时再加。最后按“能容纳的目标长度/会话 + 端到端尾延迟 + 质量”判净收益，不把 paging 设为 P1、R03 或 Loop 训练的前置。

还有一个可转为设计验收的静态错误路径：其 `resolve_and_upload` 在两段专家权重上传成功前已更新 LRU 映射，失败返回处未见对应撤销/Invalid 标记。本次未做故障注入，不能声称正常推理已观测到错误；但本项目应明确 slot 状态为 `Empty → Loading → Ready`，内容与 scale 全部完成后才发布 Ready，失败则使对应 generation 失效。host map 命中不能替代设备数据可用确认。这与第 12.7 节 TransferTicket 保持同一语义。[C21]

### 12.10 启动、PLE 与缓存流量共享同一主机预算

Quasar 0015 对未共享 lm_head 的 token embedding 使用 pinned host gather，避免先在 GPU 分配整表再卸载；MTP 可共享 host table。它拒绝 tied embedding 和与通用 layer offload 冲突的组合。另以实际 owner 引用判断共享 FlashInfer workspace 是否可释放。这些是“只构造需要的驻留对象”的例子，不是本项目能无条件获得一笔固定 MiB 节省。[Q28]

0018 则按需要的 MTP weight 名和 shard 读取，用约 4 MiB chunk 做 expert-scale 重排，并在本地磁盘、剩余 host headroom 足够时后台预热 page cache；共享文件系统、已有 overlap loader、缓存 daemon 等条件会跳过。它默认 8 个读取线程和每线程 16 MiB buffer，这些都来自外部场景。[Q30]

对 64 GB 主机更合适的增量是：

- 在既有 loader 中先形成 feature closure：plain 不载 draft 专用资产，选中 MTP/DFlash 后才装其必需共享/私有部分；各 loader 共同使用同一内容身份。
- 明确 pageable、pinned、mmap resident、page cache、专家热集、状态镜像和 I/O staging 的预算，避免各模块按“剩余内存”分别抢占。
- 先去掉重复读/重复转码和过大临时量，再评估并行预热；预热必须可取消、有上限，并避开正式计时窗口。
- PLE、专家、prefix restore 与 checkpoint load 共用 PCIe/SSD 时，记录链路占用和排队；允许恢复/当前生成优先，后台 cache write/warmup 可退让。

Infernix 的等待请求预取仅使用 spare capacity、避免丢掉源的最后副本，也提供按 queue hold 保护即将复用状态的思路。当前先保持单活和确定预算，多请求优先级由实际业务压力再触发。[I20]

## 13. 投机解码：接住当前MTP/DMTP计划

### 13.1 当前计划已经定义的顺序

Q4-13M 已 PASS，MTP 可选，默认 DFlash2/global hnorm；Q4-14a/b/c 已 PASS，采用 daa294e4。当前 queue 2026-12-06r 验收 14d P1 prefill，候选 540、开关默认关。动态 k 按原任务与更新成本推进；v228 推荐 14d 后 R03，同时明确 R03 不依赖 14d。DMTP 维持 DEFERRED，D0 不开工，MTP-fold 不独立开展。[L18] · [L19] · [L22] · [L23] · [L07] · [L10]

本文增加的是共同基础：

- DraftSlot及特征schema；
- 实际运行精度与资产身份；
- 完整资源准入；
- state-only与已采用Q4-14a/b之后的新成本；
- 可恢复draft状态与合法切换；
- 统一统计实际返回token。

### 13.2 DMTP暂缓与重开门

v224的暂缓依据是趋势与情景估算，并非本引擎DMTP实测失败。跨框架模型卡的接受长度不能直接横比；本机首位率结合“后续条件接受率等于DFlash2”的假设，得到约1.052倍情景估计，低于模型要求的1.18–1.22倍。原文未计后续移位收益，本文不将它称为严格数学上界。[L07]

只有以下任一条件满足才重开：

1. 新Qwen4 DMTP checkpoint在同框架下的接受长度≥DFlash2的1.15倍；
2. 本Lab在≥32K实测DFlash2首位明显低于MTP，使该长上下文目标的估计收益上界达到≥1.25。

第二项沿用台账的重开指标名称，仍是条件估计。重开后继续执行原D0合同：

- 相对DFlash2与MTP中较快者，D0按实测成本推算几何平均至少快10%；
- 没有提示变慢；
- 长文目标下满足该D0合同的余量要求；
- 没有达到则NO_BENEFIT，不开始GPU内核实现。

这个门是筛选，不是最终实测承诺。DMTP参考结构、HC特征与取点不同于当前DFlash2，不能当成“先用MTP首token再串现有DFlash2”即可实现。[L07]

### 13.3 Q4-14可执行动作的边界

| 动作 | 首版允许时机 | 前提 |
|---|---|---|
| plain或某一草稿 | 新请求/新Session创建前 | 该组合通过能力与资源检查 |
| 同一草稿的验证宽度k | 已提交轮次边界 | anchor加草稿共k+1行，须满足k+1≤lmax、k+1≤tmax及剩余capacity；MTP还受attach时最大depth限制 |
| global/stream MTP hnorm | 当前接口仅重置后、首token前 | 同一草稿历史不能混合hnorm |
| DFlash2↔MTP | 第一版请求边界 | 状态重建/加载成本计入；DMTP暂缓，不进入可选集合 |
| T1↔T2/T3 | 新目标Session，完整prefill | 固定T质量通过；状态不能隐式共用 |
| 数值profile变化 | 新Session或已证明转换 | 独立C1合同 |

当前draft只能在第一个token前attach；应尊重这个实际能力边界，而不是在策略层生成执行器无法兑现的动作。[E01]

还要区分**提案生成宽度**和**target验证宽度**。NativeMTP的`propose_mtp(depth)`可在attach最大深度内选深度；当前DFlash2的`GpuDraft::propose()`没有k参数，始终生成完整`spec.block`。首版若只截短送去verify的前缀，减少的是verify/record/commit工作，草稿生成仍按完整block计费。缩短草稿实际计算宽度需要独立实现与验证。[E01] · [E22]

### 13.4 动态k优化的正确目标

最大接受率不等于最快。k变小可以减少verify和记录成本，也可能降低每轮提交数；改草稿还可能引入较大的加载、feature ingest和缓存损失。

推荐先比较：

- 最好的全局固定k；
- 按长度的固定k；
- 使用最近若干轮接受/成本的简单策略；
- 一个离线oracle上界。

只有简单策略显著落后于可达到上界，才值得加复杂预测。窗口大小、最小k和初始k应来自Q4-14数据；recipe中的参数只作候选。

### 13.5 LM head、候选选择与采样

PW04已经显著降低BF16多行LM head成本。b2af1707实现GPU greedy及token-ID回传，并接入qwen4-spec的plain、DFlash2与MTP臂；Q4-14a已正式PASS，四提示spec降时11.5–14.9%，相关路径已包含在当前 daa294e4 采用默认中。D2H字节和CPU扫描已减少，完整GPU logits和同步仍存在；接受前缀比较、bonus提取仍在CLI CPU循环。后续只针对剩余的比较/同步开销提出增量，不重复安排argmax实现或验收。[E23] · [E24] · [L01] · [L14] · [L15]

草稿侧量化可以降低占用或提案成本，但会改变接受分布，应重新测。目标LM head与最终目标采样不得因为草稿shortlist而无声明地截断。

目前Qwen4重点是greedy验证；不能继承Inkling已做过的采样实验就宣称Qwen4+任意draft同seed等价。采样RNG、目标分布、提案机制、拒绝后续写要独立验收。

### 13.6 Loop-aware draft的真正工作量

按S00原定前置（T1对应投机门与R02事务）准备特征映射、同目标差分和事务接线；不新增R03为全部准备工作的硬前置。R03结果用于决定是否扩大Loop draft实验、训练及实际采用。具体逐步建立：

1. 明确固定T下每个特征来自哪个visit、stage和HC stream；
2. 先用同一Loop目标做teacher-forced feature对照；
3. 验证目标的state-only、full replay、逐token三方一致；
4. 用固定T的真实trajectory测提案有效性；
5. 若旧draft接受过低，再考虑特征适配或训练。

不同T可以共享目标权重，并不代表它们共享草稿训练分布。解除 `attach_draft` 的Loop拒绝检查远远不够。

---

### 13.7 随机采样的后续合同：明确 proposal、target support 与 RNG 语义

decodrs 的 DFlash verifier 处理的是**确定 draft**：在给定历史上提案 token 为 \(d\)，即 \(Q(x)=\mathbf{1}[x=d]\)。若 \(P\) 是经过该引擎规定的过滤和温度处理后的有效 target 分布，则：

\[
\Pr(\text{accept }d)=P(d),\qquad
R(x)=\frac{P(x)}{1-P(d)}\quad(x\ne d).
\]

接受和拒绝分支组合后的输出分布为 \(P\)。\(P(d)=1\) 时没有拒绝分支；\(P(d)=0\) 时直接按剩余 target 质量输出。这是数学上的分布分解，并不保证相同 seed 与普通 categorical sampler 逐 token 相同。[C23]

一般随机 proposal 必须使用实际条件分布 \(Q\)，接受概率为 \(\min(1,P(d)/Q(d))\)，拒绝后分布正比于 \((P-Q)_+\)。不要求 Q 覆盖 P 的全部 support，但 residual 不能丢掉 Q 候选之外的 target 概率质量。decodrs CandidateSelector 返回确定的 token 序列，不提供通用随机 Q 的完整概率合同；将来随机 MTP 或随机 draft 不能直接复用这一特例的证明。[C23] · [C55]

本项目的后续采样方案应冻结下列独立事项，当前 greedy 默认不变：

| 合同 | 要明确什么 |
|---|---|
| target 身份 | base/quant/profile/T/adapter/plan 一致；跨 T 不能共用目标分布的证明 |
| 过滤与温度 | 操作顺序及归一规则；decodrs 是 top-k → top-p → min-p → temperature，不能假定与所有框架相同 |
| proposal 与验证法 | proposal 是确定映射还是条件随机分布 Q；验证采用 sample-then-match、确定 proposal 的 residual 特例，还是一般 P/Q rejection，各自独立验收 |
| sparse logits | 真实 target top-k、ID 唯一合法、logits 与 dense 相同、tie-break 一致；需要 full support 时回传完整目标分布 |
| CandidateSelector | 仅限制 draft 候选，不授权截断 target LM head 或拒绝 residual |
| RNG | 算法、seed、draw 顺序/计数与恢复状态；分布等价和同 seed 轨迹等价分别判 |
| 错误 | NaN、未约定的 +Inf、全部候选被屏蔽、空候选、非法参数或无有效概率质量时显式错误或已验证的完整路径；允许合同规定的 −Inf mask，禁止静默接受损坏 draft |

外部普通 Session 使用 sample-then-match 的测试，不能证明 DFlash verifier 的同 seed 轨迹；decodrs RNG 也不同于 llama.cpp。Sparse top-k 可能减少传输/host 选择，不自动省掉全词表 LM head 的计算。是否改变目标 head、draft 精度或支持集合，要分别进入本项目的数值与质量合同。[C23] · [C24] · [C54]

采样验收先用可精确枚举的小词表检验分布与边界，再做真实 target 的状态/停止/恢复验证；统计容差与样本量预先规定。与当前 greedy 的 token 一致性、R02b 因果门和未来任务质量分别结案。若当前任务没有启用随机采样，不为这项研究推迟现有 Q4-14、R03 或服务基础接入。

### 13.8 自适应投机：分清 proposal、verify、真实收益与抽样选择

| 机制 | 固定源码实际行为 | 我方如何借鉴 |
|---|---|---|
| Quasar Adaptive DFlash2 | draft 仍生成完整 block，只裁 target 的矩形 verify 宽度；默认 MIN_BS=2，单活不裁；特定 run preset 设 4/6/8 | 把 proposal_width 与 verify_width 分开；单活策略不借中高并发成绩抢优先级 |
| Quasar MAX_TOKENS | 所有候选超限时可选最小宽度；低 batch 可返回全宽 | 只当策略参数，硬资源准入另做 |
| Infernix spec auto | 依据 artifact、companion 与历史测量选择启动预设；不是本机在线竞赛 | 输出 resolved backend 与 why，保留显式选择 |
| Infernix acceptance calibration | 10 个 confidence 桶，仅观察接受前缀和首拒；新请求以 process 统计初始化，周期性探测 | 区分未观察与拒绝，成本按路径/上下文/Loop-T 分桶 |
| 完整 round 评分 | 提议已花掉的时间在 K=0 时也不能忽略；commit/host/同步影响最优宽度 | 目标用有效推进 token / 完整耗时，并约束质量和资源 |
| 采样能力不足 | Quasar 固定上游有 warning 后从随机采样退回 greedy 的分支 | 我方显式拒绝不支持组合或清楚返回降级状态，不冒充原请求分布 |

[Q31] · [Q33] · [Q41] · [I29] · [I30] · [I40]

**宽度控制还要审计选择偏差。** “在 target logits 之前选 K”本身不够。Infernix 某条路径用本轮实际抽中 rank 的 confidence 选择 K，标准 P/Q rejection 不能不加条件地证明整个自适应策略无偏；Quasar 的非默认 sync confidence 也需要核对所用信息与当前 proposal/RNG 的关系。[I31] · [I30] · [Q31] · [Q41]

一个一般反例可以说明要求的来源：P=(0.5,0.5)，Q=(0.9,0.1)；若抽到 A 才按原 Q 验证，抽到 B 则跳过 draft、直接从 P 抽样，输出分布为 (0.55,0.45)，已不同于 P。这是本版用于设计审查的数学反例，**没有实测宣告 Infernix 在真实模型上的偏差**；target-draw Gumbel equality 是另一合同，不能直接套用此反例。

因此后续优先使用历史统计、对当前未承诺采样独立的信息，或已证明的 target-draw 耦合；使用当前 proposal 结果裁宽则必须给出条件化 Q/校正与分布证据。greedy、自适应、同 seed、分布正确四项分开验收，当前 Q4-14 的既定任务与默认不因此重开。

### 13.9 DMTP、FR-Spec 与 Loop-aware draft 的兼容矩阵

Quasar 的 DMTP 是 native MTP 先产生 T1，再交给专门训练的 dual-anchor DFlash2 conditioner，保存真实 T1/tail proposal Q 与对应状态；不是普通 MTP 增大 k。该版本显式拒绝 HiCache、PD disaggregation、adaptive verify controller、若干 compact/ring draft 模式等组合。[Q32]

| 组合 | 外部事实 | 本项目决定 |
|---|---|---|
| 普通 DFlash2 + Adaptive verify | Quasar 有入口，收益域与 batch/成本有关 | 借长度/统计合同，沿 Q4-14 后续节点评估 |
| DMTP + Adaptive / HiCache | Quasar 当前明确互斥 | 能力表标 unsupported，不能规划为默认组合 |
| FR-Spec proposal shortlist | 可只限制实际 Q，target P 仍按完整请求支持域计算 | token map、Q、缺失概率和权重更新身份必须验证 |
| Loop + DFlash/MTP | Infernix 有受限 fixed-T 接线；我方 attach 仍拒绝 | S00 按原前置独立接线，不能解除检查即称支持 |
| PromptSplit + Loop draft | 外部有 phase 特征映射，数学与 uniform Loop 不同 | 只有独立策略立项后才研究，不作为 S00 必需项 |

[Q38] · [I23] · [I27] · [E33]

Q4-13D 的 DEFERRED 与原重开门完整保留：同框架新 checkpoint 或原规定长上下文接受率/收益证据，满足后再恢复原 D0。Quasar 在 B300 的小规模 smoke、Infernix 的 auto 预设或本轮源码审查均不构成重开依据。[L07] · [L18] · [Q44]

## 14. 从已能执行Loop到自己的Looped-Qwen4

### 14.1 当前不是从零开始

已经确认公开资产 `sliderforthewin/Looped-Qwen4-35B-A3B @7b08957d`。R00记录202个LoRA B全零、T3 sidecar为36个张量，101项折叠核对通过；R01/R02/R02b进一步验证了执行和状态。其当前核心重复区间是[12,28)，trunk共40层，T2/T3分别增加一/两次16层核心访问。[L01] · [E02] · [E10] · [W08]

这说明用户的引擎已经具有运行这个公开循环方案的基础。剩下的关键不是“让循环次数能填3”，而是证明它在自己的量化底座、任务和资源预算上值得使用。

### 14.2 Loop的四层验收

| 层 | 当前进度 | 后续问题 |
|---|---|---|
| 资产与数学 | R00已通过 | base/quant/adapter来源的完整绑定 |
| 执行与状态 | R01/R02/R02b已通过 | 更长上下文、新精度、draft组合各自扩展 |
| 任务能力 | R03未跑 | 多遍是否修复真实错误、是否制造新错误 |
| 部署收益 | 尚未形成完整结论 | 同时间/同显存/同输出预算下是否更好 |

这四层不能互相替代。数值忠实不保证模型有用；任务分数提高也不保证延迟和长文可用性达到目标。

### 14.3 R03应回答的核心问题

R03仍按已登记合同执行，以相同base/profile/tokenizer/template比较T1/T2/T3。以下是后续能力体系应覆盖的方向；新增任务族须另列补充合同，真实多轮工具和更长上下文按各自可用能力后置，不扩大当前冻结验收：

- 真实代码修复与不误报；
- Java/Python任务；
- 中文、数学、长文检索；
- 多轮工具调用；
- 高上下文中的复读、重复工具调用和未完成；
- 输出长度、思考长度与截断比例。

逐题报告：T2/T3修复了多少T1错误，又破坏了多少T1正确题。均分相同可能有显著互补，也可能只是随机波动。

后续补充比较建议包含：

1. 固定输出预算下的能力；
2. 固定墙钟/总GPU时间下的能力；
3. 同等任务成功目标下的耗时；
4. 显存与可达上下文。

不要只给“多遍更慢但分高”或“token/s低所以没用”。需要确定是否存在用户可接受的Pareto点。

### 14.4 请求级固定T是首个自适应出口

若R03显示某些任务受益于T3：

- 先根据任务类别、输入长度、已验证质量档位在请求开始前选T；
- 被选T对应完整prefill和自己的状态namespace；
- 明确低置信度默认策略；
- 将路由开销与选错成本计入；
- 使用独立验证集校准，不能用评测答案选择T。

工具会话中间想从T1切到T3时，第一版重新prefill或从同T的checkpoint恢复。即使权重不变，旧历史的各visit状态与remaining-pass条件也可能不同。

### 14.5 token级动态T为什么应后置

从较浅历史突然增加pass，深层pass缺少之前token的状态；反过来减小T也会改变训练时的剩余遍条件、mixer和最终输出。不能只增加一个for循环次数。

可研究的合法路径有：

- 为不同T各自维护完整历史，付出显存和计算成本；
- 在切换点重算；
- 训练支持缺失/共享状态的明确新模型；
- 设计有证据的StateBridge并单独测质量。

这些都是独立设计。hidden state收敛、较低熵或置信度只能作为特征，不能单独保证正确答案或合法状态。

### 14.6 自有训练的先后步骤

**T00：小规模可微参考和资源pilot可提前。** 沿用原前置R00与R02 Plain，校验前向、梯度、混合精度、路由、损失mask、重载与导出；tiny CPU参考不等待R03。资源pilot沿既定首轮2–4 GPU·h上限与队列安排执行，不把推理器重写成训练框架。

**T01：正式训练承接R03基线及资源门。** 使用逐visit诊断和任务基线判断循环信号、收益与互补。如果额外pass只增加成本，没有改善也没有明确可训练信号，暂不扩大训练。公开未训练循环模型的成绩不是全部训练潜力的证明或否定，但训练投入需要可检验假设。

**T01的训练范围：零layer-LoRA，仅控制通道。** 从entry/mixer/gates等低参数模块开始。对照至少包括无训练、同预算单遍适配、不同教师深度、取消循环支路、错误pass/rem索引。收益不能仅来自额外训练数据或输出变长。

**T02：条件性支持非零LoRA。** 原门为“T01提示明确适配瓶颈，或有单独证据”，保留二选一，不把T01完成另设成唯一硬前置。当前loader拒绝非零LoRA B是明确边界。要支持它，应实现对应adapter算术并计入显存/带宽。把每pass adapter直接fold进NVFP4专家可能产生多份权重和重新量化，破坏共享权重的优势；不能只删检查。

**阶段E：训练和部署共同冻结。** adapter导出包含base revision、量化profile、训练代码/数据、核心范围、T、特征与状态合同，进入Rust加载、CPU/GPU对照和真实任务评估。

T00/T01/T02以各自既有计划的精确前置为准，控制通道、非零LoRA与导出分别验收。所有训练预算沿既有计划单独冻结；本方案没有安排或启动GPU训练。

### 14.7 P3D1、MoLT、LoopCD与共享状态的定位

这些仍可研究，但各自改变的语义不同：

- **P3D1：** prefill/decode计划不同，需要明确哪份状态交接；即便T3状态复制到T1能运行，也不能视为等价。
- **跨pass共享KV：** 减少容量可能牺牲不同visit的历史表达，必须有共享拓扑和训练/推理一致性实验。
- **LoopCD：** 当前非零omega被拒绝；Inkling历史上的失败不能抹去，也不能用“Qwen4新模型”直接重开无限尝试。
- **Selective recompute：** 只有依赖和状态不变量明确时，才能跳过部分计算；不是看到hidden变化小就默认跳层。

它们归入C2研究或独立数值合同。初期保留每visit独占状态的正确基线。

### 14.8 明确的最终目标定义

“自己的Looped-Qwen4”至少应交付：

- 自有引擎可加载、执行、导出和评测的固定版本循环模型；
- 明确来源与训练配置的自有adapter/控制参数，或明确说明仍使用公开adapter；
- 固定T与可选策略的能力、延迟、容量证据；
- 长上下文与多轮状态正确；
- 与draft、量化、服务协议可组合的已验证配置；
- 遇到超出支持域时有明确拒绝/回退；
- 可重复的制品、任务合同和原始回执。

达到这些标准后，才适合把它作为持续迭代的模型与运行时平台。


### 14.9 decodrs 对最终 Looped-Qwen4 的帮助与边界

decodrs 为普通 Qwen4 提供了执行机制参照，没有提供本项目固定 T 的质量基线、自有 Loop 训练收敛或 Loop-aware draft 的直接证据。真正可以迁移的是**让每个 visit 的状态和成本可核对**：

| 可迁移机制 | 进入 Loop 时需要增加的约束 |
|---|---|
| record 直写与短块 GDN | 按 visit 分配记录/状态；共享物理权重不共享 recurrent history |
| 固定 arena 与 Graph | key 含 T、visit plan、state layout、tap schema；跨 T 不直接复用 |
| prefix checkpoint | 保存所有 visit 的完整历史；T1 状态不能作为 T2/T3 的已算前缀 |
| 专家驻留 | 权重可以共用；是否有更高命中由实际各 visit route trace 决定 |
| draft verifier | target 必须是同一固定 T/profile；中间 tap 的训练/推理定义一致 |
| 协议与采样 manifest | base、adapter、模板与用户可见行为可回溯；不同 Loop 配置分别有验证域 |

Loop 会重复执行部分层，因此降低单 visit 开销有潜在放大效应；但额外 state、record、Graph bucket 和驻留压力也可能扩大。应使用 R03 的真实成本与质量数据决定资源分配，不用普通 Qwen4 的外部速度乘 T 估算收益。

T00 的 tiny reference/资源准备、T01 的原定训练实验、T02 的条件性非零 LoRA，以及 S00 的原接口准备顺序都保持第 14.6 节和原台账约束。本文不增加“先接 decodrs、先完成 Graph/分页/连续批处理”之类门。自有 Loop 最终仍以能力—成本 Pareto、训练/推理一致性与可复现资产结案。[L01] · [E02] · [E10]

### 14.10 固定 Loop 的可迁移内容：数学 manifest、visit 状态和精确 feature site

Infernix 的 Qwen4 fixed-T 与本项目已有分层思路相符：物理层参数共享，状态按 visit 分离。其 Qwen4 示例 core 为 12–27，40+16(T−1) 次 visit；T1/T2/T3 分别为 30/42/54 个 GDN 状态槽和 10/14/18 个 QSA 槽。该例说明成本随执行图增长，不能只按 adapter 参数量估内存。[I23] · [I24] · [I42]

更有价值的是把 adapter 公式写成 schema：版本、core/coda、entry/mixer rank、norm gain 解释、RMS-match、pass/rem gate、trained/max passes、site 名单都显式化。Qwen4 的 version1 与 Flash-Next version3 在 gain、delta/RMS 处理上不同，维度接近也不能共用未声明的公式。T 改变还可能改变 remaining-pass gate，不能认为相同物理层对应的状态总可继承。[I24] · [I25] · [I48]

Infernix Qwen4/Flash-Next 固定服务器 T，拒绝请求改 T 和非零 LoopCD；27B 的请求级深度和 LoopCD 属另一条实现。它对本项目的启发是补能力表与拒绝理由，不能提前把 D02、LoopCD 或非零 adapter 标为已完成。

其 DFlash2 把 physical-layer tap 映射到 core 的末 visit，且区分 residual/input/next-mixer 等位置；StateImage 另保存 ring 与 frontier。S00 可吸收这个具体合同，但当前 `attach_draft/attach_mtp` 对 Looped Session 仍拒绝，即使 T1 数学 bypass 也不自动开放。[I27] · [I05] · [E33]

### 14.11 非零 adapter 的借鉴应落在 T02 的导出与注入合同

Infernix 本次新增的非零 low-rank 更新是 **LoopAdapter 专用有限白名单**，不是任意 Qwen4 PEFT。明确有 13 个 site：GDN 5、QSA 4、router 1、shared expert 3；统一 rank，为 4 的倍数且 ≤32。Qwen4 公共 zero-B adapter 不覆盖这些非零支路；普通 `--lora` 入口也没有因此向 Qwen4Exp 全面开放。[I24] · [I25] · [I40]

| site | 未来本项目导出/执行合同要明确 |
|---|---|
| GDN qkv/z/a/b/out | 投影前后、conv/gate 前后的位置；哪个输入能复用 A(x) |
| QSA q/k/v/o | query 与 output gate 行顺序、head 维和 transpose；norm/RoPE 前后的边界 |
| Router | FP32 logits 上注入，top-k 之前；评估 near-tie 和专家集合变化 |
| Shared gate/up/down | SwiGLU 前后分别注入；不能被 fused bank 路径静默吞掉 |
| pass/coda | 哪些 pass 生效，pass/rem gate、alpha/r、coda 是否 ungated |

其 loader 对 q_proj 的 B 有明确 query/gate 行重排；非零更新还会拆 GDN 投影卷积融合、encoded-input producer、shared SwiGLU 等路径。因此未来要测的成本包括 **失去的融合、额外暂存和同步**，不能只看“LoRA 参数很少”。遇到无法取到中间量的 QAD bank 布局，外部实现选择拒绝，而不是省略更新。[I24] · [I27] · [I42] · [I44]

对我方仍遵循：T00 独立可微参考与资源 pilot；T01 先控制通道；T02 只有出现明确适配瓶颈或独立证据才启用。T02 要有非零 A/B、site 单点扰动、FP64/CPU 参考、导出重载、same-LoRA 对照和真实成本，zero-B PASS 不代替这些门。外部 synthetic/GPU 测试可作为案例来源，本次没有运行。[I26] · [I45]

### 14.12 PromptSplit 单列为未来模型策略，当前不加入执行队列

该机制对“最终形成自己的 Looped-Qwen4”有研究价值，但必须准确命名：**T_prefill=1、T_decode=T，配合特定后 pass 状态初始化**。Infernix 在合法的单行 eager prompt 调用中只执行 pass0；GDN conv/recurrent 复制到后续 visit，QSA 以首 pass 的同一 mixer input 对各 visit 重写 KV/index/tail；decode/verify 执行全 T。后 pass 的完整状态槽仍然分配，所以它不等于跨 pass 状态压缩。[I27]

该路径还要求 T≥2、无非零 low-rank updates，实际 selector 涉及 eager_chunk、batch=1、无 ForwardTap。单 token、显式调试 tap 与分块边界可能走另一条路径；故我方未来应定义显式 phase policy，不仅添加启动布尔值。[I24] · [I27] · [I44]

**它属于模型策略研究，沿 C2/原模型质量合同处理。** 对用户所用 sliderforthewin adapter，外部文档没有提供 PromptSplit 质量测量；其 TTFT 示例不能代替质量证据。全 prompt 的 causal NLL 还可能主要测到 base/单 pass，不能证明后续 full-T 生成质量。[I23] · [I47]

若在原计划后独立立项，最小比较应为同 checkpoint/数值模式下的 uniform-T 与 split1→T，明确 prompt/continuation 分界，teacher-forced continuation 真正走生成 phase，另测任务质量、TTFT 和整体时间。状态验收覆盖最后单 token、chunk 切换、plain/spec、state-only 与完整峰值。

还需明确含历史生成段的 endpoint 复用：full-T 生成状态与“相同历史重新作为单 pass prompt”的状态并非自动等价。实际源码没有对 Loop 强制关闭 FreeCacheResume；effective free=true 时该来源在控制流上可达，free=false 时才过滤 generated Endpoint 并限制恢复 grid。相关外部文档存在笼统限制与实际接线不一致；应按有效选项解释。FreeCacheResume 本就标为 request-coupling，本版不据此宣称已证实的等价性 bug；而是要求我方未来采用时明确 execution-origin/phase/lineage 合同，并取得真实回执。[I07] · [I41] · [I49]

默认保持 uniform fixed-T；R03、T00/T01/T02、S00、D03 的原前置和否决结论都不受本候选改变。

## 15. Kernel、CUDA Graph 与热点优化：只优化已经证实的关键路径

### 15.1 以已采用优化后的形态重新定位热点

PW04改变多行GEMV的执行方式，PW05把部分接受的重放改为状态恢复；Q4-14a减少GPU结果回传和CPU选择，Q4-14b已共享verify中重复专家的权重读取。后续热点以 daa294e4 为已采用起点；540 的 14d 探索剖析单列，只有正式结论后才升级相应实验基线，不能从旧剖析图直接推定。[L18][L14] · [L15] · [L16]

Q4-14的正式成本表应先回答：

- 随输入长度和 k 改变，时间主要增长在 QSA、专家计算、共享投影、草稿，还是同步？
- 接受率低时，成本来自无效 verify，还是草稿本身？
- 全接受与部分接受分别还有多少可消除开销？
- Loop 的额外 visit 主要增加计算、状态读取还是 host launch？
- 新 profile、首次事务和模型附加是否引入未计入稳态的延迟或峰值？

优化对象应由“阶段耗时 × 实际发生频率 × 可消除比例”排序。单个 kernel 微基准的提升只用于解释端到端变化，不能直接换算整体 TPS。

### 15.2 三个值得小步验证的代码级候选

| 候选 | 当前依据 | 可能收益 | 必须验证的边界 |
|---|---|---|---|
| 中间 prefill chunk 不计算无用最终 head | 当前分块路径计算最终logits，只读取末块输出 | 减少长prefill的head计算；原路径本就只回传末块，不能再计传输收益 | 保留完整主干状态、DFlash taps、MTP carry；最后块和一步生成语义不变 |
| 重用输入准备与上传缓冲区 | Session 路径存在按容量构造/填充的 host buffer | 减少 CPU 分配、清零和无效传输 | padding、position、batch/visit stride 不读取旧数据；页锁定内存有配额 |
| 已有GPU argmax之后的接受前缀比较/同步优化 | b2af1707已回传token IDs，但accepted/bonus仍在CPU且同步保留 | 是否减少往返与关键路径开销待测 | tie-break、NaN、EOS、输出上限、accepted length、bonus token完全遵循合同 |

表中剩余增量是源码导出的候选，**没有本机收益回执**；GPU argmax本身已通过Q4-14a正式验收，其收益不计入这些后续候选。若中间head只占极小比例，或所需feature使其不可跳过，应关闭该项而不是扩大重构。[E01] · [E23] · [L14]

CPU 选择与 GPU 选择必须比较同一份 logits；如果上游计算顺序也改变，要拆成两个实验。R02b 已说明近并列边界需要因果诊断，不能仅凭 token 差异就把所有变化归因于归约误差。[L05]

### 15.3 CUDA Graph 必须与内存生命周期一起设计

已有通用 Graph 封装可复用，但 Qwen4 Session 并未获得 Graph 能力。建议第一版只做：

- 固定 target、固定 T、固定精度、固定内存布局；
- decode 或少量 verify shape 的显式 bucket；
- capture 前完成 workspace、事务快照、record 和必要 kernel/module 初始化；
- CPU 文件读取、PLE 取行、动态索引准备留在 capture 外；
- GPU 计算内部用稳定地址，输入更新通过明确的 staging 协议完成；
- eager 保留为正确性基线与不支持形状的回退。

当前 Graph 对象持有上下文和可执行图，不等于持有所有被图引用的 buffer。需要新增一个有生命周期的绑定对象，例如：

```rust
struct CapturedStep {
    graph: GraphExec,
    key: GraphKey,
    allocation_generation: u64,
    leases: Vec<BufferLease>,
    input_contract: InputContract,
}
```

这里的 `BufferLease` 是拟新增接口，不是当前已存在的类型。它至少保证：buffer 不被提前释放、重用或移动；Graph 销毁前相关 GPU 工作完成；generation 改变后旧图不可 replay。[E06]

图缓存必须设置内存上限。每个 T、k、chunk、draft、profile 都建图，会形成乘法规模；若全部 shape 只出现一次，capture 还可能亏损。首次部署先覆盖高频形状，记录：

\[
N_{\text{break-even}}
=
\frac{C_{\text{capture}}}
{C_{\text{eager-step}}-C_{\text{graph-step}}}
\]

当分母不为正时，不启用该图。端到端结论同时报告首次请求和稳态，不只展示 replay 时间。

`reset` 是否使图失效取决于它是否改变地址、容量、实例身份或分配代次；不要机械地每次 reset 重建，也不要默认永远可复用。附加/卸载 draft、精度切换、repack、增容、checkpoint 恢复造成的地址变化，必须检查 key 与 leases。

### 15.4 专家归组、融合和数值敏感区

专家归组已分为两项具体工作：**Q4-14b 的 verify 归组和 Q4-14c 的 prefill 排序均已 PASS 并采用。** 前者用于2–64个路由槽，后者在多于8个token的launch上先排序再计算；每槽保持原算术与归约顺序。它们不再作为本文新建的泛化“专家归组”待办。[L01] · [L15] · [L16] · [E25] · [E26] [L20]

进一步的分桶、融合或内核替换仍须区别两件事：

- 只改变相互独立工作的排列，保持每个输出的算术与规约顺序：可争取 C0。
- 改变规约树、混合精度、去量化路径或累加方式：进入明确的数值合同，不能以“还是同一张权重”宣称严格等价。

HC、GDN 递推、QSA 的索引/压缩、router near-tie 都是不能随意推广的区域。P1-Q8D 容量路线可先采用已约定的白名单和敏感模块保留策略；P2 的 FP8 若需要激活统计、校准和新的 accumulate 路径，要把这些列为真正的接入工作。

SM89 上能够存储和解码 NVFP4 权重，并不表示使用 Blackwell NVFP4 Tensor Core。制品记录必须说明权重格式、实际激活 dtype、accumulator dtype、kernel symbol 和执行硬件。NVIDIA Transformer Engine 的支持矩阵可帮助识别硬件能力边界，但不能替代本项目 kernel 审计。[E01] · [E11] · [W06]

### 15.5 不撤掉已证明必要的同步

此前的 legacy stream 同步修复是正确性证据。将来要做传输重叠，应为每个缓冲区明确：

1. host 生产结束；
2. H2D copy 已入队；
3. 消费 stream 等待哪个 event；
4. 消费结束后何时可以覆盖 host/device buffer；
5. 取消与错误时谁负责等待和回收。

“减少同步次数”不是删除同步语句的理由。只有 event、所有权和生命周期已经覆盖原先的 happens-before 关系，才能移除相应同步。

---

### 15.6 decodrs 内核候选按“机制、差额、数值合同”分别处理

**统一前提：** decodrs 的量化 `QMat` 路径会将 activation 按块量化为 int8，再按规定 group 顺序累计；本项目已采用 P0 的 BF16/NVFP4 GEMV 不采用同一套 activation 量化；540 的 opt-in MoE prefill 引入 f16 激活路径，也仍不是 decodrs 的同一套 int8 QMat 合同。即便模型都叫 NVFP4、输出都是 f32，直接移植也不是 C0。其 dense HC 还存在 BF16 存储、two-part FP16 MMA 的分支，不能只从权重 dtype 推断执行算术。[C09] · [C56] · [C57] · [E01] · [E31]

| 候选 | 外部实际机制 | 本项目剩余差额 / 建议 | 分类与采用门 |
|---|---|---|---|
| GDN verify record 直写 | 投影目标直接是本轮 rollback buffer | 当前每个 GDN visit 的 qkvz/ab 仍各有一次 D2D；先限这两类目标 | 保持算术/布局可争取 C0；状态与后续 logits 逐项对照 |
| HC epilogue | 支持格式/形状内把 lo/post 合入 projection；两者均适用时少两次 launch，1–2 行典型路径为 5→3 | 本项目已有 `hc.dz / hc_mix`；先列剩余 kernel 与内存边界，不能照搬 5→3 收益 | 原 BF16/f32 下融合为 C0 候选；量化/FP16 分支沿原数值门 |
| batch-1 GEMV | 按 plane 流式处理，缩短解码中间值活跃期 | 本项目已经按 lane 流式 FMA；先看真实寄存器/溢出/occupancy，避免盲目改写 | 保序寄存器优化争取 C0；直接 int8/dp4a 为数值候选 |
| skinny dense Split-K | 保存 canonical group partial，由最后到达 CTA 按固定 group 顺序合并 | 少输出 tile、长 K 是否使 SM 不饱和需实测；该外部路径没有 NVFP4 Split-K 入口 | 改本项目规约时至少走数值合同；不与 Q4-14b/c 归组合并 |
| 短 span GDN 融合 | 特定 head/conv 形状、每 sequence span≤16 时合并 conv/recurrence/norm | 借鉴少读写和减少 launch；长 prefill、commit replay 和 Loop visits 分开 | 只有保持现有每步算术/状态更新才能按 C0 验证 |
| QSA head/CTA 包装 | 固定 partial 结构，改变每 CTA 承担的 heads/span | 可先探索相同归约下的调度包装；外部部分分组阈值只是类推 | 先验证当前 reduction 不变，再测实际 SM89 形状 |
| QSA Tensor Core | opt-in 的 two-part FP16 与 f32 MMA；当前默认 Off | 单列 profile；不把它称 TF32，不沿用 3090 auto 阈值 | 数值、routing margins、长上下文与质量门；不抢当前 Q4-14d |

HC 外部 epilogue 的 down/inject 支持 Q8_0、Q5_K，up/post 支持 Q8_0、Q6_K、Q5_K，并有 hc=4、few-row 和对齐等限制。较多行还需计入独立 activation quantization，只有一个 epilogue 适用时只少一次 launch；不能将阶段数当成所有形状的总 launch 数。超域走 fallback，是有边界的专用实现；不能将其“逐位一致”解释为对本项目所有形状/格式一致。[C06] · [C58] · [C65]

当前 trunk 若包含 30 个 GDN visit，两次记录复制对应 **60 个 D2D 操作**。这只是从调用点推导的操作数量，不等于 60 次等价耗时的 kernel，更不是已测可消除的百分比。先在既有 PW05 记录上比较 copy bytes、阶段时间与 Graph split，再判断是否值得采用。[E01]

Split-K 的保序思想值得保留：先保存原规约单位的结果，再按逻辑顺序合并，而非按 CTA 到达顺序做浮点 atomicAdd。但“外部按自己的 group 保序”不自动等于“保持本项目当前 reduction tree”；若无法证明原运算序列，就按 C1 或台账更严格分类。此前将 dense BF16 weight-only 降精度记为 C2 的正式口径继续有效。[C08] · [C59] · [L01]

短块 GDN 的最后 reader/arriver 机制避免所有 CTA 自旋等待，仍依赖精确的读完、写入、到达和最终 norm 顺序。共享 q/k history、每 value head 的 recurrence quarter、卷积尾部更新必须覆盖所有分块切点；只比较最终文本不足以发现隐藏状态错误。[C07] · [C48]

### 15.7 Graph 分段、资源预算与 counter：把隐含运行假设显式化

decodrs 的 pass replay 是**记录 kernel launch 段并构建 Graph 节点链**，不等同于直接对整请求做 stream capture。它在有顺序意义的 copy/memset/event/sync/free 前 flush；相同 shape 再次出现才建图，更新改变的参数，缓存有界，并记录 `builds/replays/updated_nodes/direct/evictions/mem_splits`。这些观测比单一 `graph_enabled` 更有用。[C60]

本项目可吸收如下设计，不需要更换已有 Graph 封装：

1. **先实现已规划的少量固定 bucket。** 为 decode/verify 选择少数高频 shape；只有真正遇到频繁分段需求时再引入通用 recorder。
2. **把 allocation 与 metadata 更新放在可控边界。** record、arena、pool 和 meta 预分配；position/slot/page 等动态信息进入有版本的输入表。固定 allocation 不代表所有 view offset 永远不变。
3. **Graph 持有 lease。** 外部 GraphChain 不拥有 buffer，释放/扩容依赖 context 同步；本项目显式 nonblocking streams 继续用 owner、generation、event 与 lease 保障存活。
4. **记录每次不能 replay 的原因。** 不支持 shape、paging、trace/profile、临时分配、地址变化、capture 失败和主动 fallback 分项计数；target/draft/rollback 子图分开。
5. **计入维护成本。** capture、参数更新、LRU 淘汰、安全 drain、首次 warmup、Graph 资源占用进入对应回执；不只展示 replay 热循环。

外部“长度至少 4、同形状第二次出现、最多 64 图”等是它的策略参数，不是本项目默认值。缓存 key 包含实际 operation sequence、shape、参数 ABI 和制品/分配身份，hash 只做索引；命中仍校验完整结构。不能照搬默认 stream 假设或以 driver-call 名称字符串作为唯一的同步边界。[C60] · [C61]

**自复位 counter 的新增约束。** 外部若干内核的 counter 只在首分配/扩容时清零，正常串行完成后由 kernel 复位；因此它是“一次执行域专用工作区”，不是可随意共享的全局变量。[C47]

- 同一 partial/counter 不允许重叠 stream、Graph replay 或 Session 使用；若要并发必须有独立槽和 generation。
- producer 写 partial、CTA barrier、设备范围 fence、atomic arrival 和最后 consumer 读取之间要有完整的可见性链；`.cg` 是缓存策略，不替代内存一致性。
- 失败后的 counter 不默认归零；等设备安全结束后重新初始化或重建，禁止把异常中途的工作区直接投入下一轮。
- 取消停止新增提交，不能提前释放已经被 kernel 引用的 scratch；`cp.async` 的完成也需自己的 wait/完成机制，普通 barrier 不自动替代。[C48] · [C59] · [C62]

资源回执在已有 KC/NISA 上增加实际 regs、static+dynamic shared、stack、local/spill、launch shape 与 scratch bytes。stack 非零不必然等于 spill，不能混用术语。decodrs 的 cubin 资源测试在 PTX fallback 时会跳过；本项目需要把“未取得资源证据”与“预算通过”分开，不沿用其寄存器阈值作为 4090 普适最佳值。[C46]

### 15.8 Quasar：借数据流边界，逐项重验 SM89 与算术

| 外部实现 | 可借鉴之处 | 不可直接继承之处 |
|---|---|---|
| native 小行 MoE | 固定支持域、实际 fallback reason、分阶段资源 | W 与 A 都量化 FP4，含中间 BF16/FP4 舍入；不是本项目 P0 weight-only |
| native 中行 FP4 TC | route→quant→GEMM→activation→GEMM→combine 数据流 | SM12x `mxf4nvf4` 指令与专用 shape；SM89 无原样路径 |
| HC pending combine | producer 延迟 materialize，下一 consumer 直接消费 | 必须在 PLE、feature tap、输出/状态可观察点前完成；FP8 权重/激活不是 C0 |
| GDN planes/record | producer 直写连续 Q/K/V 或已有 visit record，减少拷贝 | 不能把 half/BF16 tiled commit 的证据用于我方 F32 GDN state |
| direct NVFP4 QSA | 读 packed 数据、减少 gather scratch 的设计 | 实际软件解码后 BF16 dot；global scale 外提改变舍入顺序，不是原生 FP4 attention |
| multi-CTA top-k | 进度、workspace、bounded fallback 的实现案例 | “任意等值项、输出无序”不等于原 tie/顺序/attention 规约合同 |
| PDL | 明确依赖消费与完成条件的思想 | CUDA 官方要求 CC≥9.0；SM89 保持普通 stream 依赖 |

[Q08] · [Q09] · [Q10] · [Q16] · [Q23] · [Q24] · [Q17] · [Q18] · [Q21] · [Q48]

两处源码尤其适合作为我方的验收教训：HC deterministic guard 在该文件中硬编码为 false；direct QSA 调用没有传入 batch_invariant 参数。不能从注释、函数参数存在或“exact”标签继承整条路径的确定性。先验收实际 selector、tie、规约与 supported domain，再判断能否归 C0。[Q14] · [Q19]

以 14d D0 的阶段剖析看，dense/MoE prefill 成本已下降，HC 占比相应升高；这只是后续热点候选证据。当前仍先结案 14d，不把 record 直写、HC fusion、QSA codec 和 Graph 合成一个难归因的大改动。[L18]

### 15.9 Infernix：让资源规划沿真实执行路径走，并守住压缩域

**可优先借鉴的是 layout dry-run。** Infernix 的 WorkspaceLayoutBuilder 与 WorkspaceArena 提供同形接口，forward plan 与实际 run 经过同一模板化执行路径及嵌套 scope，用 allocation trace 求峰值。比在旁边手写另一套近似公式更容易跟上 selector 变化。[I62] · [I27]

本项目可分步做：先给现有分配点登记 tag/phase/lifetime，比较 MemoryPlan 与实分配；再让新增 scratch/record/codec 路径通过共用的 plan/allocate 描述。计划 key 要绑定模型、数值模式、shape、Loop 与 feature；不能只缓存 rows 而遗漏 immutable 配置。driver、Graph private pool、多 stream 同时存活仍须额外计量，不把 dry-run 当物理容量担保。

Infernix QSA 也在 ≤8 列和更宽 prompt 路径间分派，并取各分段 workspace 的最大值；其确定 tie/order 的选择合同更适合作为案例。Graph capture 会避开临时 wide arena 与未完成 per-layer waits，避免把短命地址或恢复事件烘焙进图；这可并入 IR-16/35 的 lease 规则。[I30] · [I35] · [I36] · [I63]

**bf16p 不能当通用无损压缩。** 该 codec 对每 256 值设置有限 escape 容量，超过域会记录失败，并在 Program 层转为请求失败；其适用输入/格式必须证明。外部普通 `BFloat16` KV 还可能是 K BF16/V FP16，lossless route 才是另一组合；本项目当前 F16 KV 不能直接替换后称 C0。若研究精确压缩，应先定义自己的 F16/BF16 目标域、可表示性、fallback 预算和强制 fault-word 消费。[I37] · [I38] · [I30]

其 canonical W4A16 也需限定：用按 exponent 对齐的有限位整数表达 activation，再以 DP4A/int-MMA/int64 归约，可使其 CPU/GPU/宽窄路径遵循同一自有合同，但不是我方 F32 activation/FMA 的天然等价。借统一算术参考与可复现分派，移植实际算术仍单列数值变更。[I64]

## 16. 验证体系：让每条性能结论都有合法适用范围

### 16.1 沿用 C0/C1/C2，不利用改名绕过合同

| 层级 | 本文沿用的含义 | 典型工作 | 必须证明 |
|---|---|---|---|
| C0 | 不改变目标语义的执行优化 | state-only、缓冲复用、部分 Graph/搬运 | 状态、token、边界行为遵循已冻结等价标准 |
| C1 | 数值路径或精度改变 | P1/P2、规约或低精度 kernel | 数值证据、路由诊断、任务质量与收益 |
| C2 | 模型、深度或策略研究 | 自有 Loop 训练、动态 T、跨 pass 状态共享 | 能力、成本、失败模式和训练/推理一致性 |

这是跨方案的评审坐标。**已有任务的正式分类仍以其冻结合同为准**：旧方案将P1量化归C1，而v222把新“稠密BF16 weight-only降精度”候选记为C2；本文保留这种历史口径差异，不自行改写标签或质量门。DMTP也不能因target未变而自动降级。可同时记录`target_semantics_changed`、`numeric_profile_changed`与`implementation_novelty`，避免一个C标签承担所有含义。[P04] · [L01] · [L07]

已冻结收益门保持各自原值：Q4-14a要求每提示spec中位降时≥3%且plain不变慢；Q4-14b预先登记的是spec≥2%、plain≥−1%；Q4-14c要求指定长提示prefill≥10%、指定decode负载≥−1%。此前复杂内核项的5%、DMTP重开后D0的10%也只适用于各自原合同，不构成全仓库统一阈值。本文的新工作卡若没有冻结阈值，应先写明统计量、允许回退和停止条件，再实施；不能看完结果再降低门槛。[L01] · [L14] · [L15] · [L16]

### 16.2 正确性验证围绕不变量，不堆实现镜像测试

后续适合补充的高价值验证包括：

- **身份失配：** 同尺寸但不同 base、T、template、pass/rem、量化 profile 的状态，能否在恢复前拒绝。
- **事务：** 从零接受到全接受、EOS、截断、cancel、异常，提交后可见状态与参考前缀一致。
- **资源：** reserve 失败不发生部分 attach；首次 lazy allocation、Graph capture、恢复双缓冲仍不越预算。
- **异步：** 延迟 copy、event 未完成、复用 buffer、取消时的跨 stream 生命周期。
- **缓存：** 边界外修改前缀、损坏 chunk、旧 schema、不同 kernel layout，是否误命中。
- **服务：** 请求中断、反压、长工具回合、模型装载失败后，Session 能否安全继续或明确置为 poisoned。
- **执行路径：** 声称 Graph/P1/MTP 的回执能否证明实际命中，避免静默回退仍记为成功。

对纯文档、字段透传和可逆小改动，不需要为了覆盖率制作逐行镜像测试。CPU property tests 适合状态机与索引；GPU 只承担必须由设备执行回答的合同。

### 16.3 性能结论采用同条件配对与实际返回口径

每次性能实验至少冻结：

- 引擎 commit、二进制与 fatbin 身份、驱动/工具链；
- 模型及 draft revision、实际数值 profile；
- 输入 token hash、长度、模板、输出预算、停止规则；
- `T / k / chunk / tmax`、cache 状态、cold/warm；
- 实际返回 token、真正消费 token、draft/verify token；
- 每臂顺序、重复次数、失败和被取消的请求；
- 显存峰值、主存/pinned 峰值、负载干扰。

优先交替运行基线与候选，报告逐提示比值、几何均值和最差项；若计时窗口温度/时钟变化明显，保留运行顺序并调查。不要把四条提示的五次重复称为生产 p95 保证。尾延迟需要相应样本量和真实请求分布。

回执必须包含失败、OOM、超时和未完成任务。若只对成功完成者统计，慢请求更容易被排除，成本模型会产生幸存者偏差；动态负载均衡研究也指出反馈存在完成偏差和饥饿问题。[W05]

### 16.4 质量与速度分开判，再做组合决策

- C0 首先证明等价，再判速度；不能用任务均分相近代替状态正确。
- C1 先证明质量在约定范围内，再判速度/容量。
- C2 用真实任务成本和成功率衡量，不要求与 T1 token 完全相同。
- 拒绝/失败率、过度思考、输出截断、工具循环和错误自信分别列出。
- 长上下文可运行只是容量结果，能否正确检索和推理是另一份质量结果。
- adaptive policy 不能在评测时偷偷使用 ground truth，也不能用同一数据集同时调路由和报告最终成绩。

`quality × speed` 这类单一乘积容易掩盖质量损失。推荐保留 Pareto 表，先筛满足质量/SLO的配置，再最小化成本。

### 16.5 账本、回执和代码之间建立机械关联

继续扩展现有 `RunReceipt v1`，新增字段采用兼容方式，并明确缺失意味着“未知”，不默认填成成功：

- `resolved_execution_id` 与完整配置摘要；
- `validation_domain`：长度、T、k、采样和精度范围；
- 分配 ledger、预留与实际峰值；
- checkpoint/Graph/cache 命中身份；
- 各阶段 critical-path 与重叠说明；
- 任务合同版本、原始回执位置、verdict。

建议台账增加小型最新状态索引，指向不可变的历史回执。历史 FAIL 与复核 PASS 同时保留，并明确哪些条件改变导致复核成功。本文不批量改写既有台账。

### 16.6 Lean 与发布门保持有限范围

已有 Lean/Q4-LN 方向可以用于纯整数索引、visit 映射、区间边界、预算算式和状态机不变量；浮点误差、CUDA 行为与任务能力仍靠相应参考和实测。不要把形式证明列成全部优化的前置。

沿用现有有限重试规则；对新研究项建议采用“首次实验 + 一次有证据的修正”后评估，继续尝试需给出新的因果证据。不得通过反复更换提示、改变验收标准或删除失败把研究项推进到 PASS。

### 16.7 Dynamo 派生机制的验证边界

新增合同分三层验证，避免把软件状态机测试与设备正确性、性能收益混成一次结论：

| 层 | 验证内容 | 证据能覆盖到哪里 |
|---|---|---|
| CPU 合同 | 身份不匹配、事件缺口、重复取消、预约回收、背压和迟到回调 | 证明逻辑边界；不证明 CUDA 顺序或恢复数值 |
| 设备正确性 | 完整 hybrid save/restore、异步依赖、Graph/lease、注入失败后可重建 | 只覆盖测试过的 plan/profile/shape/草稿组合 |
| 端到端采用 | 真实多轮、长短请求、慢客户端、缓存 miss/恢复失败、尾延迟与内存峰值 | 判断是否值得启用；不能只报缓存命中率或总 TPS |

对 IR-25/26，先按 Q4-15 的原服务合同增加必要案例；不要求先完成设备镜像。对 IR-27—29，只有该缓存/异步功能进入实施时才启动设备门。对 IR-30，新字段兼容扩展，历史缺字段为未知，不修改已结案判定或当前 Q4-14d 冻结检查器。

第 20.6 节列的是新功能需要覆盖的故障集合，实施时按真实变更选择必要子集，不为一处小改动重跑全矩阵。停止条件仍是相关正确性与既定采用门充分满足，或有明确证据不值得继续。

---

### 16.8 decodrs 的验证体系：吸收诊断方法，不降低独立准确性门

其 Qwen4 准确性文档将 next-token 结果记为 17/17，但该结论依赖作者采用的自定义参考容差；对 1,717 个 greedy 步骤的检查仍有 3 个未被其规则接受的差异，文档明确保持 provisional。这个事实限制了它作为唯一参考实现的资格，不否认局部机制有研究价值。[C03]

尤其不能将“另一套参考在 near-tie 处也会改变 token”推广为任意漂移均可接受。对本项目，R02b 已有自己的因果证据，继续沿用。可借鉴的诊断是：teacher-forced 输入、首个分歧层/visit、路由 margin、QSA selected set、分块边界、固定 one-op 替换和重复运行；不能事后放宽阈值让候选通过。

| 验证层 | 借鉴方法 | 本项目必须保留的边界 |
|---|---|---|
| 模板/流式协议 | reference fixture、UTF-8 任意切分、deltas 重组一致 | 固定模板/tokenizer/格式；不将有限 fixture 宣传为全部 API 支持 |
| 状态机 | 能通过完整历史/递推 hash 检测错误页、slot、fork 的 fake backend | fake time 不作为 GPU 性能；与 production 共用 sampler 仍需独立分布 oracle |
| 单 kernel | 独立 scalar/reference、fused/composed、poison register、NaN 输出预填充 | 同一错误代码的两个包装不是独立参考；按实际算术划 C0/C1 |
| 组合状态 | 所有接受前缀、跨 chunk、record direct/copy、恢复后继续生成 | 覆盖 target/draft/PLE/QSA/GDN 与 pending anchor；Loop 按 visit |
| 设备执行 | required GPU、明确 selected/executed/skipped、实际 backend/symbol | GPU 缺失或 fixture 缺失不可伪装 PASS；双卡可跳过不证明双卡能力 |
| 真实模型 | 同资产、冻结 token、路由与状态轨迹、任务质量 | 微基准和 tiny model 不替代 35B/长上下文/Loop 质量 |
| 性能 | 配对运行、冷/热分开、失败保留、客户端 wall | 继续用本项目合同；不移植 best-of-two 和不完整 server timing |

源码中 required=1/2 对单卡/双卡的要求不同；一些测试在没有可用 GPU 时直接返回。资源测试也存在 PTX fallback 跳过。正式回执应标明真正执行的验证清单、所需设备与实际设备、资产和 fixture hash、backend fallback、阈值与结果，而不只显示一个总测试数。[C42] · [C45] · [C46]

状态 fake 与 parser/算子测试的实现参照分别见 [C43]、[C44]、[C49]、[C52]、[C65]；它们提供有价值的覆盖方式，不替代本项目执行回执。

Fingerprint 的用途是发现配置或运行结果变化。它可以在一个稳定但错误的实现上完全一致，所以要与独立参考、数值边界和状态不变量并用。C0 若受影响应保留现有逐位/逐 token/state 合同；C1/C2 则分别按既有数值、质量和模型研究门结案。

本次源码审查发现的 stop/cancel→tail 和专家 slot 提前发布风险，转为新功能实施时的有界错误路径用例；不追溯宣布本项目已 PASS 的 PW05、Q4-14a/b 失效，不修改正在运行的 Q4-14d 检查器。[C16] · [C21] · [L16]

### 16.9 当前 Q4-14d 冻结门：本版只准确引用，不追加条件

| 范围 | v228 已冻结要求 |
|---|---|
| 实验身份 | 同一 `astral-q4-540838b5`；p0 不设 P1 开关，p1 显式 `all`；48 次运行清单 |
| K | argmax 2、grouped 15、sorted 12、TF32 15、P1 expert 6 类项通过，无 FAIL |
| X/R/M | P1 关闭，按原 PW05/R8/Q4-13M C 的 sha/token/轮次合同回归 |
| S/P | a1/a2/a3/l 与 e3_8k/e3_12k，三轮每 arm；greedy GPU、group/sort、StateOnly、shared [8,2048]、off/all 身份 |
| 输出 | P0 S 与 Q13 一致；各 arm 内三轮相同、spec==plain；不要求 P0==P1 |
| E | Q409 E1 全部 283 项，窗口/字节重建/NLL 长度和有限性正确；P0 逐 token 对齐参考，P1 至少一处不同 |
| 分组质量 | 8 组 summed NLL(p1)/summed NLL(p0) 各在 [0.99,1.01]；超过任一侧均不通过 |
| 合并质量 | item 配对 bootstrap 2,000 次、seed 1414，中央 95% 区间上端点 ≤1.0025 |
| prefill 收益 | l、e3_8k、e3_12k 各自三轮 t(p0)/t(p1) 中位数 ≥1.7 |
| decode 收益 | a1/a2/a3/l 的 plain 每返回 token 降时中位数 ≥−1%；spec decode 不跨 arm 比较 |
| verdict / 采用 | 严格项或质量失败为 FAIL；仅速度失败为 NO_BENEFIT；全部通过才 PASS。PASS 后未来相关实验显式 all，二进制默认仍关 |

[L18] · [L22] · [L23] · [L25]

14d 明确是 C1 算术候选。它与历史 dense weight-only C2 候选、P1-Q8D 容量计划分别有自己的合同；本版不调整门、不把新缓存/Graph/采样测试塞进正在进行的验收。

### 16.10 从两个项目补强证据分层，避免“总测试绿”掩盖缺项

**supported、numerically-qualified、performance-adopted 是不同字段。** Infernix 的 qualification 表同时包含直接测量、共享 kernel 推定、owner policy 和未独立运行的配置；Quasar 仓内 CI 主要验证 patch/语法/CLI。建议每个能力格保存 source_commit、reference、tested_shape、device、actual_run_id、inheritance_basis 和 verdict；没有对应回执的格保留 inferred/untested。[I49] · [Q06] · [Q07]

两种测试设计可吸收：

- Infernix 真实采样测试使用逐位置及前两 token 联合分布、足够 trial、负对照检验检验力，并区分 plain/MTP/DFlash。它以 `fast_paths=false` 为基础，再逐项启用待测候选；只覆盖对应执行配置，不能整体背书默认快速路径，也不能直接证明单行 DFlash2 默认 P/Q 验证与 proposal-dependent auto 裁宽的组合无偏。缺 artifact 返回 77、缺 companion 跳过相应部分；本项目以后把必需路径缺失标成 incomplete，而不能仅凭总 CTest/CI 状态通过发布门。[I32] · [I41] · [I50]
- QSA/codec/Graph 测试覆盖 tie/near-tie、shape 阈值、untouched rows、escape 域和 upload 不执行状态等边界。只在实际改动影响该路径时补相应案例，不安排所有组合重跑。[I65] · [I66] · [I67] · [I68]

Quasar benchmark 比较器在没有匹配 metric rows、候选缺功能项等情形可以不报失败；因此只借其 JSON scorecard 形式，不直接拿来当采用 gate。自己的比较器先验证**必需 cell 完整、实验身份兼容、数值有限、样本足量、计数口径相同**，再计算收益。不同模型/精度/输出/冷暖状态不匹配，结论应是不可比，而非“提升”。[Q34]

服务回放也要与任务能力分开：Infernix agentic_ab 固定工具观察与发送结构，各 arm 会反馈自己的模型输出，测的是服务负载；其公开跨引擎结果包含旧模型/不同推荐量化，并不是当前 Qwen4 或 Loop 成绩。可借输入形状、取消、retry、compaction 和 client clock，不把缓存命中率替代 coding agent 成功率。[I54] · [I55] · [I56]

## 17. 实施路线：保护正在运行的队列，按依赖增加能力

### 17.1 当前执行链保持原状

**Q4-13M、Q4-14a/b/c 已 PASS；当前 Q4-14d 按 queue 2026-12-06r 验收，采用基线 daa294e4，候选 540838b5。** 剩余工作按既定依赖和更新成本推进。**LQ-R03 保留原前置；v228 推荐 14d→R03 的队列顺序，但明确 R03 不依赖 14d。** Quasar/Infernix 候选不插入两者之间成为新门。[L18] · [L19] · [L22] · [L23]

Q4-14c 的 62 条正式运行已 PASS，daa294e4 已采用。Q4-14d 的冻结清单为 48 次运行，包含 P0 旧回归、各 arm 内一致性、283 项 E 质量门和三条长提示 prefill ≥1.7×；不比较两个 arm 的 spec decode 速度。即使 14d PASS，二进制开关仍默认关闭；后续速度/prefill 实验显式设置 `ASTRAL_P1_PREFILL=all`，P0 回归保留。详见 2.5 与 16.9，不另建验收合同。[L18] · [L20] · [L22] · [L23]

Q4-13D仍DEFERRED，D0和单独MTP-fold均不开展，只有第13.2节的重开门满足后恢复原流程。MTP结论仍为可选而非默认。本文不把新增manifest、allocator、API、缓存或Dynamo方向工作插入已冻结实验的前置列表；之后若台账变化，只更新受影响卡，不重开已结案任务。[L01] · [L07] · [L10]

### 17.2 六个后续阶段与退出条件

| 阶段 | 主要工作 | 进入条件 | 退出条件 | 对当前队列的约束 |
|---|---|---|---|---|
| A：证据与合同准备 | 配置 manifest、能力表、完整峰值草图、回执 schema | 现有源码和账本即可 | 关键字段和拒绝路径可评审，旧回执仍可读 | 只做独立文档/CPU工作，避开计时窗口 |
| B：稳定普通 Qwen4 | 承接 Q4-14d 及更新后的成本、P1-Q8D 容量、资源准入与薄 API | 各自既有前置满足 | 选择的单请求配置在真实会话中可复现 | 新GPU工作排在当前合同允许的位置 |
| C：复用与容量 | 完整RAM checkpoint、prefix，必要时异步传输/NVMe | 状态格式、预算与生命周期明确 | 多轮恢复正确，净收益成立；失败可重算 | checkpoint/NVMe/paging不是薄API前置 |
| D：固定Loop价值 | R03、固定T服务、任务/成本Pareto | 已有R00–R02b + R03合同 | 明确什么任务值得T2/T3，什么任务不值得 | R03不等全部基础重构完成 |
| E：自有Loop模型与组合 | 可微参考、训练控制通道、条件性非零LoRA、Loop draft | 分别沿T00/T01/T02/S00已有前置 | 自有资产、导出、推理和质量闭环 | 小参考/接口准备可提前；正式训练预算独立 |
| F：受限跨配置自动选择 | 请求级T/profile，后续动态深度研究 | 合法动作与成本/质量证据齐全 | 离线→shadow→限域上线，超域静态回退 | Q4-14同target策略不等待此阶段 |

这些阶段表达后续建设层次，不是新的串行瀑布。A 的多数 CPU 准备可与现队列并行；R03 不等待 API、NVMe 或统一 allocator；T00、S00 按各自既有前置准备，R03决定后续采用价值和研究投入。

### 17.3 关键依赖图

```mermaid
flowchart TD
  A["现有 Qwen4 与固定 Loop 基线"] --> B["MTP 与 Q4-14"]
  A --> C["R03 任务能力"]
  A --> D["身份与资源合同"]
  D --> E["后续完整 checkpoint"]
  A --> F["薄服务与单会话"]
  E --> G["按需 prefix 与冷缓存"]
  B --> H["合法同目标策略"]
  C --> I["固定 T 的质量与成本"]
  H --> J["跨配置请求级选择"]
  I --> J
  F --> J
  C --> K["决定正式训练和扩大研究"]
```

图中箭头是信息或能力依赖，不授权改排正式队列。D/E不作为已开始的B/C新增阻塞条件；训练参考与Loop草稿准备按原任务前置执行。

### 17.4 第一批最值得形成的五个可评审增量

1. **一份真实配置 manifest 与 capability 表。** 统一当前 CLI、回执和未来 API 的事实来源。
2. **一份覆盖真实峰值的分配清单及 F03 差额解释。** 先把251.7 MiB等具体差额定位，再接准入控制。
3. **Q4-14 的新成本表。** 复用 Q4-14a/b/c 正式回执，以含 PW04/PW05 的 daa294e4 为采用起点；14d 结果按原合同条件更新。MTP 历史成本保留自身二进制身份。[L18] · [L20]
4. **Qwen4 薄 API 设计与单会话生命周期。** 让同一 Session 进入真实多轮请求，不等待持久化。
5. **完整 hybrid checkpoint 格式与恢复不变量。** 先 RAM round-trip，之后才谈 prefix/NVMe。

这五项给后续优化提供可验证的共同基础；不要求一次合并，不要求一次完成一个“大平台”。

### 17.5 采用小改动、稳定回退和独立候选

实现时按仓库现有开发规范使用独立分支或工作树；每次只引入一种可观察变化。默认路径在相关合同通过前保持不变。

- ABI/回执扩展先兼容旧数据；
- 跨配置控制器先只记录建议，不改变执行；
- 新缓存可整层关闭并回到重算；
- 新 allocator 先记录与校验，再逐项接管已知分配；
- Graph 与低精度保留 eager/参考路径；
- 模型研究与执行优化分别提交证据。

这里的渐进迁移是后续实施策略，本文没有创建分支、修改仓库或启动上述工作。

### 17.6 Dynamo 增量如何挂入现计划

| 可自然进行的窗口 | 这次新增内容 | 进入实施的条件 | 不增加的阻塞关系 |
|---|---|---|---|
| 文档/CPU 准备 | 身份表、StepOutcome、状态与票据状态机、源版本清单 | 现有源码可核对；CPU工作避开正式计时 | 不等待 Q4-14d 结束才可写设计，也不占其 GPU 队列 |
| 原 Q4-15 / A00 服务工作 | Backend + ProtocolAdapter、有界输出、取消/drain | 沿原服务任务前置 | 不等完整 checkpoint、目录、NIXL 或 allocator 全接管 |
| 原 F03 / P1-Q8D 容量工作 | 完整峰值、排序 scratch、增量 Reservation | 原任务进入合适窗口 | 不重开已 PASS 的 F02/NISA 子门，不阻塞 R03 |
| 原状态复用方向 | RAM StateImage、owner-confirmed handle、必要索引 | RAM镜像沿F02与完整状态清单开展；自动复用及索引在镜像round-trip通过后 | 同 Session 增量不等持久目录；不整条重开旧 KVX 链 |
| 原搬运优化方向 | 同步有界基线，再局部 TransferTicket/异步 | 已观察搬运热点或恢复净收益 | 不同时混入专家 paging、Graph、scheduler 与多 stream |
| 原成本/策略方向 | 新成本 revision、离线回放、shadow建议 | 数据域足够，动作合法 | Q4-14 同 target 策略不等新控制器 |
| 条件性外部扩展 | Dynamo/NIXL adapter、多 worker、物理 P/D | 实际部署需求、硬件路径、完整状态互操作和净收益 | 当前不立项，不成为自有 Loop 训练或服务的前置 |

当前台账未登记 Dynamo/NIXL/KVBM 为新的执行任务，本次只把机制映射到已有工作。历史 KVX-00 是机会计量、实际跳过 prefill 的时间为 0；KVX-01/02 等后续不能被误写为 Qwen4 已有自动 prefix cache，也不成为新的整套强制依赖。[L01] · [L17]

连续批处理仍沿 STRATEGY：先有实际多活且互相等待的会话，再在可共驻留容量内用真实到达/长度/共享前缀回放，证实降低排队并保住尾延迟；之后才重开实现。Dynamo 的多 worker 调度能力不会自动改变本项目的这个门。[L17]

---

### 17.7 decodrs 增量的实施窗口：先补合同，再按当前热点选择小改动

| 窗口 | 可形成的增量 | 采用前必须回答 | 保持的现有边界 |
|---|---|---|---|
| 文档/离线准备 | 组合能力矩阵、record layout、终止状态、资源/采样/制品字段 | 与真实调用点是否对应；是否只是改名重复已有机制 | 不占当前 GPU 队列，CPU 重工作避开正式计时 |
| 原 Q4-14/PW 后续热点窗口 | 按 decode / prefill 分别刷新热点，再选择 record 直写或 HC/GDN 等单项候选 | 是否实际减少关键路径；算术与状态是否保持 | 不修改 14d 冻结合同；14a/b/c、PW04/05 不重开 |
| 原 Graph 工作 | 稳定 record/arena、少数 bucket、实际 replay/break 观测 | eager 对照、地址 lifetime、动态参数和预算是否成立 | Graph 不是 R03、T00 或 S00 的新前置 |
| 原 Q4-15/A00 | 模型协议 fixture、ExitReason、有界输出、排队/边界取消 | 首 token、draft 中途、replacement/bonus、tail 是否正确终止 | 先单活服务；不等 speculative batching 或持久目录 |
| 原 IR-09/10 状态复用 | 最近已提交前缀的严格扩展；随后按需求拓展 checkpoint 树 | 完整状态、同配置、恢复后续写与保存/恢复净成本 | 普通增量运行不被新缓存能力阻塞；plain 不强制接 draft snapshot |
| 原 F03/P1-Q8D 容量路线 | scratch/Graph/record 差额、实际有效 paging 配置 | 目标长度能否放下；host/PCIe/Graph 机会成本 | paging 条件性；不作为 P1 或训练前置 |
| 未来随机采样需求 | deterministic/general proposal、target support、RNG 合同 | 分布、停止/恢复与错误输入是否满足定义 | 当前 greedy 默认与既有 PASS 不变 |
| 后续 Loop 研究 | 将已验证的局部优化推广到固定 T/visit 域 | 新状态/资源/质量证据是否齐全 | R03、T00/T01/T02、S00、DMTP 原门保持 |

推荐第一批评审材料只选三组：**record 直写的内存与调用图、NISA/KC 的资源/执行回执扩展、Q4-15 的协议与终止状态表。** 它们都能从现有代码明确定位，也不依赖先引入新的调度器。之后按数据选择最多一个执行候选做独立对照，避免同时修改 record、GDN、Graph、精度与分页后无法解释收益。

新候选的阈值由所属正式任务在实验前冻结；本文没有为它们擅自指定统一的 2%、3% 或 5% 门，也不会让外部 benchmark 推翻已登记的验收条件。若分析表明阶段占比小、数值改动过大或资源机会成本抵消收益，则保留研究结论并结束该候选。

### 17.8 v1.3 增量实施窗口：只扩原工作，不插新强制队列

| 窗口 | 现在应形成的具体产物 | 实施触发 | 退出/回退 |
|---|---|---|---|
| 当前可完成的文档准备 | 六轴身份表、phase/shape 对照、P1Moe 差额、源版本/证据分层、候选兼容矩阵 | 无新 GPU 任务；重 CPU 工作避开正式计时 | 只保留可对应实际调用点的字段 |
| 当前已授权任务 | 按 v228 结案 14d，再依现推荐顺序做 R03 | 各自原合同；R03 并非依赖 14d PASS | FAIL/NO_BENEFIT 保留原采用配置，不降低门 |
| 下一个实际 F03/KC 改动 | plan/allocate 共用描述、分段峰值、workspace/capture lease | 新增 buffer/Graph/codec 的已有任务实施时 | 预算不能闭合则禁用该新路径 |
| Q4-15/A00 | 终止原因、逻辑提交/可见输出/资源退休、单活多轮 fixture | 原服务任务 | 保持 CLI/已验证路径回退，缓存不成为服务前置 |
| IR-36/F02 后续 | 最近前缀→少量状态点；typed plane 与可恢复 frontier | 多轮重复 prefill 已有测量价值 | 捕获/恢复净成本不合算，保留重算 |
| Q4-14 后续策略 | proposal/verify 字段、成本 shadow、观察范围和选择独立性 | 当前策略窗口及实际热点 | shadow 无收益/证据不足，固定 k |
| 条件性容量工作 | Q8D/P2、精确或量化 KV、RAM/SSD/专家缓存各单项 | 原容量目标仍不能满足 | 质量/峰值/恢复不达门即禁用 |
| 条件性 Loop 工作 | T02 site/schema、S00 tap/frontier、PromptSplit 独立研究输入 | T/S/D 原有前置；PromptSplit 另立模型合同 | uniform fixed-T、无非零更新、plain target 均可独立保留 |

当前最值得先评审的三份小产物调整为：**两轴 P1 与实际 selector 的配置表、包含 14d 增量的完整峰值差额、Q4-15 的提交/终止表。** record 直写、HC fusion、Graph 和缓存仍按各阶段热点决定先后，不因外部项目实现丰富而同时开工。

后续如评估一次新内核，只改变一个可归因因素；如评估模型策略，则固定实现与精度，单列质量/成本。这使 Qwen4 稳定运行、循环价值验证和工程完善可以按原计划前进，而不是互相等候。

## 18. 后续工作卡：映射到既有台账，避免形成第二套排期

**IR 编号仅供本文讨论和交叉引用。** 下面每张卡在实施前应归入现有任务的子项，或由既有流程决定是否立新项；它们当前全部是“建议”，不是台账新增的 NOT_RUN/RUNNING/PASS。

### 18.1 工作卡总览

| 卡 | 后续增量 | 既有挂靠/关联 | 首次GPU需求 | 优先级 |
|---|---|---|---|---|
| IR-01 | ResolvedExecution 与 capability | LQ-F01/F04、obs | 合同设计无 | 高 |
| IR-02 | 依赖与制品可复现 | NISA-01、CI | host无；发布验证有 | 高 |
| IR-03 | F03完整峰值差额闭合 | LQ-F03 | 需现有合适窗口 | 高 |
| IR-04 | 分配准入与预算预留 | LQ-F03、mem | 接管验证有 | 高 |
| IR-05 | PW05与Q4-14a/b后的成本表与观测 | Q4-14、LQ-P00 | 沿既有实验 | 高 |
| IR-06 | 成本校准与shadow选择 | Q4-14、LQ-D/A | 离线无 | 中 |
| IR-07 | 草稿拒绝逻辑与类型化 | 现有草稿接口；DMTP扩展暂缓 | CPU合同无 | 中，独立小修 |
| IR-08 | Qwen4薄API与单活会话 | Q4-15、LQ-A00 | E2E有 | 高 |
| IR-09 | 完整RAM状态镜像 | F02/F03、P05/QX-01 | round-trip有 | 高 |
| IR-10 | hybrid prefix索引 | 状态复用方向 | 命中恢复有 | 中 |
| IR-11 | PLE/embedding行读取优化 | loader、LQ-P | trace可CPU | 中 |
| IR-12 | 有界异步传输 | gpu、mem、LQ-P | 设备验证有 | 中 |
| IR-13 | NVMe冷状态缓存 | 状态/存储方向 | 条件满足后 | 条件性 |
| IR-14 | 专家驻留trace与paging | P1-Q8D 容量、LQ-P | profiling有 | 条件性 |
| IR-15 | chunk/驻留/k联合离线选择 | Q4-14、LQ-P | 分阶段有 | 条件性 |
| IR-16 | 有生命周期的Graph | 既有Graph规划 | 有 | 中 |
| IR-17 | 已采用GPU决策后的比较/同步与prefill剩余增量 | Q4-14a/b/c 既有证据、PW-07；prefill 承接当前 14d，关联P02/PW-08 | 有 | 随既有热点 |
| IR-18 | P1-Q8D / P2 容量后端实际接入 Session | PW-06、LQ-P01/QX-05及既有精度路线 | 有 | 原容量路线，P2条件性 |
| IR-19 | 固定Loop任务与成本Pareto | LQ-R03 | 沿既有合同 | 高 |
| IR-20 | 自有Loop训练/导出ABI | LQ-T | 沿T00/T01/T02各自原前置 | 参考可先准备 |
| IR-21 | Loop-aware草稿 | LQ-S | 沿S00原前置 | 接线与采用分开 |
| IR-22 | 请求级跨配置选择 | LQ-D02、A00 | shadow后有 | 后置 |
| IR-23 | 动态T/StateBridge等 | LQ-D、P3D1等研究 | 有 | 后置 |
| IR-24 | 失败证据、回执与发布门 | F04、NISA、Q4-LN | 按变更选择 | 贯穿 |
| IR-25 | Backend与模型协议配对 | IR-01/08、Q4-15/A00 | 服务E2E有 | 随薄服务 |
| IR-26 | 输出背压、取消与drain | IR-08、现API | 设备取消验证有 | 随薄服务 |
| IR-27 | 权威状态目录与索引恢复 | IR-09/10、F02/F03 | 镜像门有 | 随状态复用 |
| IR-28 | 命中确认与增量资源预留 | IR-04/10、F03 | 新路径验证有 | 随恢复/attach |
| IR-29 | 本地TransferTicket生命周期 | IR-12、gpu/mem | 真正异步验证有 | 条件性 |
| IR-30 | 三种进展与可信回执 | IR-05/24、obs/F04 | 沿对应原合同 | 兼容扩展 |
| IR-31 | 受限校准与shadow策略 | IR-06/22；不接管现Q4-14排期 | shadow无 | 后置采用 |
| IR-32 | 外部Dynamo/NIXL适配门 | IR-02/12/22 | 条件满足后 | 当前不立项 |
| IR-33 | verify 投影直写逐 visit record | IR-05/16/17；PW05 后续热点 | 受影响路径需设备验收 | 后续热点优先候选 |
| IR-34 | 剩余 HC 与短 span GDN 融合 | IR-17；改算术时 IR-18 | 有 | 按新剖析选择 |
| IR-35 | SM89 shape/资源合同与局部 dispatch | IR-02/05/17/18；NISA/KC | 静态准备无，采用有 | 证据优先 |
| IR-36 | 最近 committed-prefix 严格扩展复用 | IR-08/09/10/27/28 | round-trip/服务有 | 随多轮需求 |
| IR-37 | 专家 slot READY 协议与 paging 总成本 | IR-14/29；F03/P1-Q8D 容量方向 | 条件满足后 | 条件性 |
| IR-38 | proposal、target support 与采样合同 | IR-01/07/24；后续采样方向 | 小分布可 CPU，模型验证有 | 按真实采样需求 |
| IR-39 | 终态、模板与流式协议验证 | IR-25/26/30；Q4-15/A00 | host 先行，服务 E2E 有 | 随薄服务 |
| IR-40 | 转换资产与可比较 benchmark 回执 | IR-02/05/18/24；NISA/F04 | 清单无，变更验证按需 | 贯穿 |

挂靠写“方向”的卡没有擅自假定已有正式编号。PW-xx、QX-xx和部分远期LQ编号来自此前方案的工作包，表示设计关联，不代表最新台账全部已登记。是否登记新任务，以`07_tasks.md`的维护流程为准。

### 18.2 IR-01—IR-04：配置和资源基础

**IR-01｜可解析的执行配置**

- 输入：现有 CLI 参数、`ExecutionPlan`、模型元数据、实际 dtype 和环境开关。
- 产物：一个不可变 `ResolvedExecution`，target/draft/graph 各自 key，以及带验证域的 capability registry。
- 改动位置：`model/qwen4/{config,plan,session}`、CLI、`obs`；避免先拆成多个新 crate。
- 验收：同一有效配置得到稳定身份；非法组合在分配前拒绝；现有合法入口行为不变。
- 停止条件：若抽象不能解释现有组合，先缩小为当前已支持枚举，不提前做开放插件系统。

**IR-02｜依赖和制品可重现**

- 输入：锁定的 Rust/CUDA/驱动与现有 fatbin 检查。
- 产物：运行时依赖锁定策略、构建 manifest、CPU-only 与 SM89 GPU 制品的显式分类、可回退制品。
- 改动位置：Cargo/工具链、`kernels-src/build.rs`、CI 与发布脚本。
- 验收：同一输入可追溯到实际 kernel；缺 NVCC 的 host 构建不被标记为 GPU 发布成功。
- 停止条件：不引入能显著扩张在线依赖的构建框架，不把外部引擎作为新运行时基础。

**IR-03｜完整峰值对账**

- 输入：F03状态精确账本、PW05峰值、权重与workspace差额。
- 产物：生命周期分配图、差额归因、cold/load/prefill/decode/verify/capture/restore各峰值。
- 改动位置：`memory.rs`、`weights.rs`、`session.rs`、`gpu/DeviceBuffer`、`obs`。
- 验收：未解释项缩小到预先定义的采样/驱动误差，不能简单塞入“其他1024MiB”。
- 停止条件：如果采样把共享/异步释放算错，先修口径，不据此削减安全余量。

**IR-04｜准入与预留**

- 输入：IR-03实测峰值和生命周期。
- 产物：request/attach/capture/restore前的 reservation，失败回滚和预算证据。
- 改动位置：复用 `mem::BudgetArbiter`，逐步接入 Session 分配。
- 验收：拒绝发生在不可恢复部分分配前；residual和workspace lease有归属；释放及取消后账实一致。
- 停止条件：若allocator迁移扰动既有路径，先仅覆盖新增能力，保留已测路径并分批替换。

### 18.3 IR-05—IR-08：成本、草稿和服务

**IR-05｜刷新可决策的成本表**

- 输入：含 PW04/PW05 与 Q4-14a/b/c 的 daa294e4 采用路径和正式回执、MTP 历史 verdict、现有四提示与 Q4-14 合同；540 候选成本独立登记，等待 14d 原合同结果。[L18] · [L20][L14] · [L15] · [L16]
- 产物：按实际返回token计费的plain/DFlash2/MTP表、接受长度分布、阶段关键路径与容量。
- 改动位置：现有性能驱动和 `obs`；不另建新的benchmark体系。
- 验收：字段能重算端到端指标；不重复叠加重叠阶段；cold/warm与首次事务分开。
- 停止条件：若某臂未过质量/事务门，只报告排除原因，不送入自动选择。

**IR-06｜离线校准与shadow**

- 输入：IR-05原始回执和后续真实请求trace。
- 产物：分桶静态表、误差区间、选择日志和超域回退。
- 验收：独立样本上报告选错造成的额外成本；记录超时/取消，避免只看完成请求。
- 停止条件：样本过少或最优项差异小于不确定性时，保留稳定默认；不启用在线探索。

**IR-07｜草稿合法组合**

- 输入：DFlash2、MTP、DMTP冻结合同与attach限制。
- 产物：先集中现有None/DFlash2/MTP的拒绝逻辑和reset/attach状态机；DMTP+MTP变体仅在重开后实现。
- 改动位置：Session、CLI、能力表。
- 验收：两个attach方向对非法组合都拒绝；允许的双draft组合按合同持有状态。
- 停止条件：当前不开展DMTP；重开后仍须先过D0。不能为通用性提前实现所有组合。

**IR-08｜Qwen4进入真实服务**

- 输入：现有API流式行为、Qwen4 Session、tokenizer/template与停止规则。
- 产物：薄 backend 接口；单活跃请求的排队、取消、反压、reset与错误归属。
- 改动位置：`api/engine.rs`、必要的 `runtime` glue、Qwen4适配器。
- 验收：API与CLI在同配置同输入下行为一致；工具回合、长会话和中断后恢复可用。
- 停止条件：第一版不加continuous batching，不要求先实现冷Session持久化。

### 18.4 IR-09—IR-12：状态和数据搬运

**IR-09｜完整RAM镜像**

- 输入：F02事务与所有target/draft状态清单。
- 产物：有版本、checksum、长度/位置和语义身份的 `StateImage`；committed边界导出/恢复。
- 验收：恢复后续写匹配连续运行；不同T/profile/asset拒绝；丢弃可重建draft状态后按协议重建。
- 停止条件：任何隐含状态未纳入前，不发布prefix缓存能力。

**IR-10｜hybrid prefix**

- 输入：IR-09完整镜像和真实多轮前缀trace。
- 产物：内容寻址前缀链、合法checkpoint边界、命中长度与重算成本选择。
- 验收：修改第i个token使其后所有前缀身份失效；只恢复完整边界；未消费输出不进入已消费缓存。
- 停止条件：命中收益低于维护成本，或内存压力挤掉更高价值状态时关闭。

**IR-11｜PLE与embedding读取**

- 输入：当前按行文件读取与页面缓存/延迟trace。
- 产物：有界行缓存、去重与连续读合并，必要时pinned staging。
- 验收：实际系统调用、字节数与host关键路径下降；RAM峰值在配额内；收益包含冷/热差异。
- 停止条件：若瓶颈不在host行读取，不为“统一I/O”重写loader。

**IR-12｜异步传输生命周期**

- 输入：已知copy/compute重叠机会、buffer所有权。
- 产物：少量固定stream、event依赖、buffer lease、取消与错误清理。
- 验收：跨stream读写与复用正确；端到端收益大于调度开销；保留必要的legacy同步证据。
- 停止条件：仅微基准有提升而实际请求无收益，则保留简单同步路径。

### 18.5 IR-13—IR-18：条件性容量与执行优化

**IR-13｜NVMe冷缓存**

- 只有RAM状态复用已正确且trace显示冷恢复频繁时进入。
- 输入：完整镜像大小、实际设备带宽、反序列化及重上传成本。
- 产物：有限磁盘配额、完整性校验、原子发布、版本淘汰、队列与重算回退。
- 验收：恢复的关键路径小于从最近合法checkpoint重算；主存staging不超64GB机器预算。
- 停止条件：收益仅依赖未拥有的直连链路/DRAM容量，或损害前台tail latency。

**IR-14｜专家驻留与paging**

- 先trace专家访问、复用距离、每轮字节、miss与stall；P1-Q8D 可解决容量时优先比较该容量路线。
- 产物：kernel-ready host布局、稳定GPU slot、dirty/generation与event协议。
- 验收：数值不变的权重搬运、真实容量收益和端到端代价，分别报告prefill与decode。
- 停止条件：PCIe所需带宽明显超可达或prefill扫描导致反复换入，保留常驻。

**IR-15｜联合离线选择**

- 前置：chunk、驻留或k至少两项独立证明有收益。
- 产物：少量合法组合的离线表，不穷举所有状态。
- 验收：包含host读取、H2D、verify、commit和state峰值；没有把不同baseline提升相乘。
- 停止条件：组合收益不稳定或出现容量尖峰，退回单项已验证配置。

**IR-16｜Graph**

- 按第15节实现 `GraphKey + lease + generation`，先一个高频shape。
- 产物：capture/replay/eager回退、首次成本、图缓存预算。
- 验收：资源变化和取消后无悬空地址；实际hit可证明；稳态收益达到预冻结合同。
- 停止条件：capture摊销不足或shape爆炸。

**IR-17｜已有GPU决策之后的小范围增量**

- 输入：刷新后的热点证据。
- 产物：复用 Q4-14a/b/c 正式证据，prefill 算术承接当前 Q4-14d 冻结合同；只对后续仍有关键路径占比的CPU接受比较、同步或中间head形成单项补丁与整体对照，不重复实现已完成的argmax和verify专家归组。[L14] · [L15] · [L16]
- 验收：near-tie、EOS、截断、MTP/DFlash feature全部适配。
- 停止条件：没有足够关键路径占比，或需要混入未约定数值变化。

**IR-18｜P1-Q8D / P2 容量执行后端**

- 输入：已有精度合同与敏感算子白名单。
- 产物：真实加载/算子/累加路径、weight_state_profile、质量与峰值证据；540 的 P1 prefill 已单独实现，不在本卡重复立项。
- 验收：不能仅因 `ExecutionPlan` 写P1就标记完成；必须证明Session实际dtype和kernel命中。
- 停止条件：质量门失败或节约空间不足以带来目标上下文/组合能力。
- P2单独冻结激活校准与数值合同，不把P1 PASS自动扩展到FP8。

### 18.6 IR-19—IR-24：Loop和工程闭环

**IR-19｜R03价值证据**

- 直接复用现有R03合同，不重排GPU任务，不把新增任务族塞入当前冻结验收。
- 产物：按原合同的T1/T2/T3证据，后续扩展固定时间预算与能力互补表。
- 停止条件：收益不稳定就保持研究模式；不先对外宣称Loop增强。

**IR-20｜自有Loop训练与导出**

- 输入：T00/T01/T02各自原定前置与既定训练计划；T01只训控制通道，T02非零LoRA按“明确适配瓶颈或单独证据”门。
- 产物：小规模可微参考、控制模块训练、必要时非零LoRA、版本化adapter manifest。
- 验收：数据/代码/权重可重现，导出与Rust算术一致，提升不能只由更多训练或更长输出解释。
- 停止条件：参考梯度或导出不一致时不扩训练；等预算无收益时暂停扩大模型。
- T00的CPU参考和资源pilot可先准备；T01承接原计划R03/资源门，T02保留原二选一门，各阶段扩规模分别论证。

**IR-21｜Loop-aware草稿**

- 输入：原S00前置，即T1对应投机门与R02事务基础。
- 产物：各visit特征、carry、事务和接受校正合同，随后才是训练或适配。
- 验收：targetLoop状态恢复准确、成本净正；明确固定T验证域。
- 停止条件：加上草稿后超过显存或接受率不足，保留plain Loop。
- R03影响是否扩大实验和采用，不新增为所有接口准备的硬前置。

**IR-22｜请求边界跨配置策略**

- 输入：质量合格配置集、成本误差界与服务SLO。
- 产物：有默认/拒绝/回退的静态→shadow→受限策略。
- 验收：按真实任务成功成本优于固定策略，超域不会尝试未验证动作。
- 停止条件：预测收益小于切换/误判成本，或路由本身成为显著开销。

**IR-23｜动态T与StateBridge**

- 输入：固定T收益与明确状态缺口。
- 产物：选择一种合法迁移策略的小实验；不同时开展所有桥接方法。
- 验收：历史状态完整、训练/推理一致、真实任务质量与节约时间均有证据。
- 停止条件：靠未经证明的跨pass复用才能获得收益，或重算吞掉全部节约。

**IR-24｜证据与发布**

- 输入：各工作卡原始回执。
- 产物：机械关联的task/contract/commit/artifact/verdict，精选故障用例和发布manifest。
- 验收：能回答“这份二进制支持什么、在哪些范围测过、失败怎样回退”。
- 停止条件：没有实际新增风险时，不为形式上的测试数量扩张GPU验收范围。

### 18.7 IR-25—IR-32：Dynamo 研究形成的补充工作卡

这八张卡细化已有 IR 工作；每张都可独立评审，**全部是建议索引，未在台账中登记新状态**。

**IR-25｜Backend 与 ModelProtocolAdapter 配对**

- 归属：IR-01/08，Q4-15 / LQ-A00。
- 产物：输入规范、tokenizer/template/parser 身份、支持参数表、Progress/Committed 等结果语义；先接现有 owner。
- 验收：CLI/API 同输入得到同目标/计划；不支持采样与工具语义明确拒绝；协议 token、EOS、stop 与多轮历史一致。
- 回退：保留现有 Inkling 路径和已验证 Qwen4 CLI；无需目录、远端 backend 或通用 runtime 重写。

**IR-26｜有界输出、取消与 drain**

- 归属：IR-08；复用当前 API 取消标志、队列和 writer。
- 产物：输入/输出/连接资源上限、输出 credit、总 deadline、单一终态和 owner 状态转移。
- 验收：慢客户端、满输出队列、排队取消和计算中取消不会死锁；停止新增 GPU 工作与最终资源回收分别可观测。
- 回退：新服务功能可关闭；取消路径不解除既有同步、不假装能抢占已提交 kernel。

**IR-27｜权威目录与可恢复索引**

- 归属：IR-09/10，F02/F03/P05/QX-01 的新增子合同。
- 产物：先实现完整 RAM 镜像与 owner 管理；有异步消费者后再加 epoch/seq、replay/snapshot。
- 验收：只有完整 committed bundle 能发布 ready；事件丢失或重建只影响命中，不能影响生成正确性。
- 进入门：既有 F02 不重开；完整镜像 round-trip 是自动复用的门，同 Session 追加不等待此卡。

**IR-28｜评分后确认与增量预留**

- 归属：IR-04/10；先覆盖新增 restore/attach 等边界。
- 产物：CostEstimate / WorkBooking / ResourceReservation 分离；owner lease、generation 复核和幂等结算。
- 验收：评分后被淘汰、同时准入、fetch miss、部分分配失败均无双重占用、无预算泄漏；重算前重新确认容量。
- 边界：不要求当前全部分配先迁入新 allocator；全量 F03 仍按原任务逐项闭合。

**IR-29｜本地 TransferTicket 与延迟回收**

- 归属：IR-12，gpu/mem 与原 P05 搬运方向。
- 产物：描述符、源/目的 lease、明确提交状态、完成/安装/发布边界；同步基线先行。
- 验收：取消后迟到 DMA、源覆写、安装失败、地址复用和 Graph 引用均不产生 use-after-free 或半恢复状态。
- 进入门：真实异步实现要有搬运/恢复收益证据；NIXL 接入和异步 overlap 是两个另行判断的问题。

**IR-30｜三种进展与可信回执**

- 归属：IR-05/24，obs/F04；字段向后兼容。
- 产物：计算/状态/输出进展，attempt 关联，实际 graph launch/fallback，诊断 drop 和正式证据完整性。
- 验收：Qwen4 eager 不误报 Graph；取消信号不误报设备已停止；采样缺失不生成新的 PASS。
- 边界：历史回执缺字段保留 unknown；不改 Q4-14d、R03 或训练任务已冻结的完成门。

**IR-31｜受限策略的校准与 shadow**

- 归属：IR-06/22；同 target 动态 k 仍属现有 Q4-14。
- 产物：成本有效域、ready/unknown、建议/应用差异、滞回与回退；离线和旁路先行。
- 验收：未用于拟合的真实轨迹上解释预测误差、失败样本、最坏桶与切换成本；不能以模拟输出替代性能采用证据。
- 进入门：跨 T 沿 R03/LQ-D02，跨 profile 沿原质量门；固定配置 API、T00 和 S00 不等待此卡。

**IR-32｜外部适配的条件性决策**

- 归属：IR-02/12/22 的远期接口说明，当前不形成执行项。
- 产物：需要时再冻结 Dynamo/NIXL/后端插件版本，确认模型状态 ABI、拓扑、注册与取消合同。
- 立项门：存在明确外部消费者/第二设备/多 worker需求；本地基线、互操作、维护成本和净收益均可评估。
- 退出条件：需求不成立或收益无法覆盖复杂度就保持本地实现；KVBM 不因遗留源码存在而自动引入。

---

### 18.8 IR-33—IR-40：decodrs 研究形成的细化工作卡

这八张卡是对原卡的实施说明；正式实施时优先作为原任务子项，不建立第二份排期，也不表示八项都应开展。

**IR-33｜verify record 直写**

- 输入：当前 `session.rs` 的 GDN qkvz/ab 投影、visit record、PW05 commit 合同。
- 最小改动：producer 接收明确目的 view，当前 forward 和后续 state-only 读取同一记录；先限当前支持的普通 trunk / P0 + DFlash2 验证域，布局仍按 visit 命名，为未来 Loop 接线留合法边界。T1 数学 bypass 不等于 looped Session 已可 attach draft。[E01]
- 证据：复制次数/字节、verify/commit/返回 token 成本、record 峰值、后续状态与 logits；零/部分/全部 draft 接受、事务错误和有效行边界。
- 采用门：原算术与冻结 C0 合同不变，收益和回退门在所属任务预先登记；没有净收益则保留旧路径。
- 不做：重开 PW05、解除 Loop+draft 拒绝、同时改精度或强行接 Graph。

**IR-34｜剩余 HC / 短 span GDN 融合**

- 输入：采用基线最新 launch/访存剖析、现有 `hc_mix` 和 GDN 状态更新顺序。
- 最小改动：一次只消除一个有实测价值的边界，完整保存旧 kernel fallback；分开短 verify/decode 与长 prefill。
- 证据：逐操作数值、conv/recurrent 尾部、分块切点、未触碰 visit、counter 正常复位与失败回收、实际资源和端到端成本。
- 采用门：保持原算术才可按 C0；量化/规约/MMA 变化沿 C1 或原任务更严格 C2 门。
- 不做：把外部“5→3”“3→1”的组合数字直接记成本项目收益。

**IR-35｜SM89 shape 与资源合同**

- 输入：本项目编译后实际 symbol、regs/static+dynamic shared/stack/spill、shape 分布与已有 NISA/KC。
- 最小改动：为当前热点补资源清单；低寄存器 batch-1、skinny Split-K、QSA head 包装各自作为独立候选，仍使用已有 dispatcher。
- 证据：编译路径与制品身份、eager 实际命中、对应数值合同、scratch/lifetime、当前 SM89 的运行结果；JIT 或未测 shape 明确标记。
- 采用门：收益覆盖真实高频 shape，必要 fallback 不改变目标数值；表中阈值由本机数据产生。
- 不做：移植 3090 tuning table 作为默认、全面 PTX/SASS 重写、把 NVFP4 专家归组改名为 Split-K 新成果。

**IR-36｜最近已提交前缀复用**

- 输入：单活多轮 trace、完整状态清单、同配置 identity、committed/pending/output 边界。
- 最小改动：一个最近 checkpoint，仅允许严格扩展；先支持一个明确 profile，draft 按启用状态保存或确定重建。
- 证据：完整状态 round-trip、尾页 COW、缓存 miss、同 prompt/中途分叉、取消后复用、缺组件与代次失配；恢复/保存/重建计入客户端成本。
- 采用门：与 fresh prefill 的后续状态/输出满足所属合同，容量可承受，实际多轮净受益。
- 不做：自动跨 T/profile 命中、任意 recurrent rewind、先建完整 radix/持久化目录。

**IR-37｜专家 slot 发布与 paging 成本**

- 输入：容量缺口、实际 route trace、resident baseline、host/pinned/PCIe 预算。
- 最小改动：同步单 owner 的 `Empty/Loading/Ready/Invalid` slot 状态；内容与 scale 完成后发布，记录 requested/effective 配置。
- 证据：miss burst、逐层同步成本、Graph 损失、slot generation、上传错误、覆盖时仍在使用的旧槽、真实显存和主存峰值。
- 采用门：保持 IR-14 原条件；解决真实容量目标且端到端/尾延迟净收益合格。
- 不做：无容量需求先接 LRU、把 mmap 等同 NVMe paging、只用命中率承诺速度。

**IR-38｜采样 proposal 与 target support**

- 输入：未来实际需要的采样参数、target identity、确定或随机 proposal 定义。
- 最小改动：SamplingPolicy manifest、required-support 检查、明确 verifier 选择；先实现一种可完整验证的机制。
- 证据：小词表可枚举分布、target 过滤掉 draft、\(P(d)=0/1\)、合法 −Inf mask、非法质量/候选、拒绝 residual、RNG 恢复与终止。
- 采用门：分布等价、同 seed 耦合要求分别写明；再做真实模型/状态/质量验证。
- 不做：以 draft shortlist 代替 target support、用确定 Q 的证明覆盖一般随机 Q。

**IR-39｜请求终态与模型协议 fixture**

- 输入：Q4-15 规范化请求、模板/tokenizer/format、输出通道与 owner 生命周期。
- 最小改动：统一 ExitReason，token callback 之外可传递取消；terminal 禁止新增生成轮次/anchor/token 回调，本轮必要的 commit/state-only 恢复与 drain 仍按事务合同收口，context-tail 只由合法容量原因触发。
- 证据：首 token、接受 draft 中途、replacement、bonus、真正 tail 各位置停止；慢消费者/断线/超时、UTF-8、工具参数与 reasoning 分段。
- 采用门：没有停止后新增生成或 stale 状态发布；device drain 与客户端完成分别闭合。
- 不做：照搬宽松参数静默退化、将普通 Session 的测试视为 DFlashSession 自动通过。

**IR-40｜转换资产与比较证据**

- 输入：现有 loader、转换脚本、NISA/RunReceipt、当前正式 benchmark 合同。
- 最小改动：区分 repack 与量化、记录 tensor/layout/scale/tokenizer 身份，补 first-token/cache/queue/Graph 与测试执行清单字段。
- 证据：严格 repack 独立 decode 对照、量化单独质量门；GPU required/executed/skipped；客户端 wall 与实际 token 对账。
- 采用门：每一项结论能定位到同一资产、二进制、硬件、输入与采样/停止策略，旧回执兼容且不改历史 PASS。
- 不做：以 fingerprint 替代正确性、以资源测试跳过伪装 GPU PASS、以跨量化/跨硬件表格宣称胜出。

### 18.9 IR-41—IR-48：Quasar / Infernix 增量工作卡

以下八张卡均是**原任务细化索引**，不是独立排期；不要求先完成全部卡才能继续 Q4-14d、R03、T00 或 S00。

**IR-41｜有效执行身份与 phase 合同**

- 挂靠：IR-01/02/18/40，NISA/KC、F04。
- 最小产物：区分 weight_state_profile / prefill_numeric_mode；requested/effective/fallback；W/A/accum、shape 阈值、codec、Loop/phase policy 和来源摘要。
- 增量验收：同名 P0 中能区分 14d off/all；shape 跨阈值如实显示 kernel；不把 env 请求值当实际命中。
- 回退/边界：只做兼容扩展，旧回执缺字段为 unknown，不重判历史 PASS 或改 14d checker。

**IR-42｜StatePlane 与全组件恢复**

- 挂靠：IR-09/10/27/28、F02/F03。
- 最小产物：从既有账本导出 per-visit component descriptor，KV payload/scales/index 与 recurrent/PLE/draft 分组；同代 lease 和 ready fence。
- 增量验收：遗漏 scale/尾部/visit/draft component 不能 Ready；wrong generation、取消、部分 I/O 失败不发布半镜像；恢复后按原数值合同续写。
- 回退/边界：plain 只需要自身必需组件；未启用 draft 不强制保存 draft；不重建已通过的 StateTxn。

**IR-43｜可恢复前缀与有界状态点**

- 挂靠：IR-36、IR-27/28、P05/QX-01。
- 最小产物：先最近前缀，再少量合法 tap；cached_tokens 与 resumable_frontier 分开；MTP continuation/COW 与 origin policy。
- 增量验收：同策略 cold/warm/continued；stop/cancel 后续聊；不合法 grid/媒体边界/续接 token 返回 miss 或重建；净收益包含 capture。
- 回退/边界：没有复用价值就不保留额外状态；暂不引入多请求抢占和 NVMe 树。

**IR-44｜投机长度与成本 shadow**

- 挂靠：Q4-14、IR-05/08/38。
- 最小产物：proposal_tokens、verify_rows、accepted_draft、committed_output、完整 round 时间；未观察尾部标 censored；成本按路径记录。
- 增量验收：先离线/shadow；涉及随机采样时审计当前 proposal 条件化选择，有限分布反例/枚举和真实试验分别记录；资源仅从准入集合中选。
- 回退/边界：固定 k 与原 greedy 默认保留；不借 Quasar 并发收益重开 MTP/DMTP，不将同 seed 等价与分布等价混为一谈。

**IR-45｜共用分配描述与 capture lease**

- 挂靠：IR-03/16/35、F03/NISA/KC。
- 最小产物：对下一个新增 workspace 复用 plan/allocate helper，记录嵌套生命周期与分段峰值；graph 地址/retired generation 有 owner。
- 增量验收：planned peak 对 arena high-water 和驱动差额；跨 stream 复用有 event；临时 arena/pending restore 不允许非法 capture；fault word 必须被消费。
- 回退/边界：无需全仓重写；资源变化退 eager/禁用新 kernel，不能静默减少 T 或精度。

**IR-46｜资产闭包、启动资源与持久格式**

- 挂靠：IR-02/10/22/40、loader 与原存储任务。
- 最小产物：feature 必需资产清单、shard/转换摘要、bounded staging、规范缓存 schema、校验和原子发布；后台 I/O 预算。
- 增量验收：不载无用 draft、不出现 GPU 先全量分配再卸载峰值；冷/暖启动分开；坏头/坏 slab/中断保存回到有效旧缓存或重算。
- 回退/边界：持久 prefix 是可丢弃缓存；RAM 价值未证明前不启 NVMe；不新增 SGLang/PyTorch 在线依赖。

**IR-47｜Loop adapter / draft / PromptSplit 的分离合同**

- 挂靠：IR-19/20/22/24、R03/T02/S00/D02/D03。
- 最小产物：adapter 数学 manifest、有限 site/row layout/pass gate、末 visit feature site；PromptSplit 单列研究说明。
- 增量验收：T02 非零参考与训练条件；S00 同 target 接受/回滚/续写；若以后立项 PromptSplit，独立测混合 phase 质量、状态容量和缓存兼容。
- 回退/边界：不直接解除 attach 拒绝；27B 的能力不外推 Qwen4；PromptSplit 不算 D03 状态压缩、不作 T00/R03 前置。

**IR-48｜完整实验身份与证据缺项门**

- 挂靠：IR-24/30/40、现有台账与 benchmark。
- 最小产物：必需 cell 集合、实际 switch/kernel、首 token 计数、cold/warm、质量/性能/容量的独立 verdict，以及 skip/inherited/untested 字段。
- 增量验收：空结果、缺 arm、缺 artifact、负/NaN 时间、身份不兼容不能给性能 PASS；外部作者结果只登记来源。
- 回退/边界：仅扩未来合同的明确缺口；不把所有研究项目测试集合搬入现正式验收。

## 19. 附录A：关键接口与状态合同示例

以下代码和数据是**设计草案**，不表示仓库已经具有同名类型。字段名可按现有风格调整；需要保持的是不变量。

### 19.1 ResolvedExecution manifest草案

```json
{
  "schema_version": 1,
  "engine": {
    "commit": "<full-engine-sha>",
    "binary_sha256": "<binary-digest>",
    "build_flavor": "sm89-gpu",
    "kernel_manifest_sha256": "<manifest-digest>"
  },
  "target": {
    "base_revision": "<immutable-model-revision>",
    "weight_catalog_sha256": "<catalog-digest>",
    "tokenizer_sha256": "<tokenizer-digest>",
    "template_sha256": "<template-digest>",
    "effective_profile": {
      "expert_storage": "nvfp4",
      "shared_weight_storage": "bf16",
      "activation_rules": "<per-operator-rules>",
      "accumulation_rules": "<per-operator-rules>",
      "qsa_kv_storage": "f16"
    },
    "plan": {
      "kind": "fixed_loop",
      "passes": 2,
      "core_start": 12,
      "core_end_exclusive": 28,
      "adapter_revision": "<immutable-adapter-revision>",
      "state_topology": "per_visit"
    }
  },
  "draft": {
    "kind": "none"
  },
  "execution": {
    "backend": "eager",
    "sampling": "greedy",
    "capacity": "<resolved-integer>",
    "tmax": "<resolved-integer>",
    "lmax": "<resolved-integer>"
  },
  "validation": {
    "contract_ids": ["<applicable-contract>"],
    "domain": "<tested-length-shape-profile-domain>"
  }
}
```

数值占位符故意不填虚构值。这个示例选择fixed Loop+无草稿，避免把当前不允许的Loop+draft写成现有支持。实际资产不支持该配置、内存不足或超出验证域时，resolver应给出明确理由；manifest本身不是能力证明。

环境变量在解析时折叠进这个对象，后续执行不应每步重新读取未记录的环境开关。影响结果、布局、资源或成本的选项，不能只存在于shell历史中。

### 19.2 三类key各自回答什么问题

| key | 核心问题 | 必含信息 | 不应混淆 |
|---|---|---|---|
| TargetStateKey | 这份target历史能否继续使用 | 资产、数值语义、plan/adapter、position与状态schema、token前缀 | draft变更通常不直接改变target语义；需单独重建draft |
| DraftStateKey | 这份草稿历史与目标边界是否匹配 | target key、draft资产、feature ABI、hnorm、boundary、carry layout | 相同草稿名字不保证feature取点相同 |
| GraphKey | 这张图能否在这些地址上重放 | 计算路径、shape、layout、kernel ABI、allocation generation | 状态语义兼容不等于物理地址仍合法 |

Cache key不必把所有与状态无关的观测字段都哈进去，否则每次升级日志就全部失效。与此相反，Graph key必须覆盖buffer地址和布局代次，不能只哈模型名称。

### 19.3 一个投机事务边界例子

假定Session已经消费n个token，pending anchor为a；草稿提案为d1、d2、d3。verify在临时路径消费：

```text
a, d1, d2, d3
```

若接受d1，在d2处分歧，则提交的target状态应等价于从原边界消费：

```text
a, d1
```

所以target已消费边界是n+2。目标在分歧位置选出的bonus b作为下一轮pending anchor，**尚未因为“返回给调用方”而自动被target消费**。草稿carry/context也必须指向同一语义边界。

这个例子说明三个计数不能混用：

- verify临时消费了多少行；
- 最终提交到target状态的多少行；
- 本次向调用方交付了多少token。

若输出上限只允许返回部分已计算token，服务层应采用明确的回退/截断规则。不能把未向用户暴露、也不属于后续prompt的尾部永久混入会话。持久缓存只发布相应合法边界，pending输出单独记载。

### 19.4 资源预留的提交协议

1. 解析配置。
2. 检查能力与验证域。
3. 加入实测差额，估计峰值。
4. 预留容量。
5. 分配并初始化。
6. 核对实际分配账本。
7. 发布ready Session。

上述步骤是事务式准入流程。失败时按已分配对象释放，预留归还；GPU仍使用的对象延后到完成事件。不要在Session部分初始化后，才询问“还剩多少显存”。

attach draft、Graph capture和checkpoint restore都是增量资源事务，必须有独立预留。某个请求最初能放下，不保证它之后附加草稿或抓图也能放下。

### 19.5 状态镜像的发布协议

1. 选定合法committed boundary和generation，持有状态读租约并暂停源状态写入；也可在有序依赖下先复制出不可变设备镜像。
2. 等待此前写入完成，在租约或镜像保护下读取全部必要分量。所有分量成为同一边界的一致镜像后才允许Session继续更新；随后可异步写盘。单个完成事件只覆盖此前工作，不能阻止后续decode改写源状态。
3. 写入临时对象，计算分量checksum。
4. 写完整manifest，检查长度、布局和总字节。
5. 原子发布索引引用；只有已发布对象参与命中。
6. 失败或取消的临时对象不进入索引，稍后清理。

恢复顺序是“验证身份与完整性 → 预留资源 → 拷贝/安装 → 检查边界 → 发布可执行”。若中途失败，目标Session保持不可见或置为poisoned，不能把部分恢复当作cache miss后直接继续计算。

### 19.6 配置转换矩阵

| 变化 | 已有target状态可否直接沿用 | 第一版处理 |
|---|---|---|
| 同一配置继续追加token | 在合法边界可以 | 正常增量执行 |
| 同一草稿改变verify宽度 | target语义通常不变 | 限于已验证capacity/shape；proposal实际成本另算 |
| DFlash2改MTP | target可能兼容，draft不兼容 | 现入口按新请求；未来重建draft并计成本 |
| trunk改固定T2/T3 | 不可默认兼容 | 对新目标重新prefill |
| T2改T3 | 不可默认兼容 | 同T checkpoint或重算 |
| P0改P1/P2 | 数值状态不默认兼容 | 新Session；转换需独立合同 |
| kernel优化但算术等价 | 逻辑上可能兼容 | 仍检查layout/ABI；Graph常需重新绑定 |
| tokenizer/template变化 | token前缀通常不同 | 重算实际相同前缀之后部分 |
| 原始权重改adapter | 状态语义改变 | 新目标身份和新状态 |

“可能兼容”表示可以研究明确迁移，不表示当前实现已支持在线切换。

### 19.7 请求、状态与搬运之间的最小接口草图

以下为设计示意，不是当前源码 API，也不是要求一次新增的完整类型系统：

```text
ResolvedRequest
  protocol_identity
  resolved_execution
  exact_input_tokens
  stop_and_sampling_contract
  total_deadline

RequestAttempt
  request_id / attempt_id
  owner_epoch / session_generation
  cancel_signal / output_credit
  terminal_status

StepOutcome
  execution_progress
  target_committed_boundary
  draft_alignment_status
  output_batch / output_sequence
  pending_anchor
  state_reusable / in_flight_resources

CacheLocationHint
  state_key / prefix_boundary / location
  observed_owner_epoch / object_generation
  estimated_cost / observation_revision

StateHandle
  owner_confirmed_identity
  complete_component_manifest
  committed_boundary / pending_anchor
  lease / generation

TransferTicket
  descriptor
  source_lease / destination_reservation
  submission_status / completion_event
  installation_status / cancellation_status
```

关键调用关系：

- `resolve` 只形成经验证的目标与协议，不分配大块设备状态。
- `lookup_hint` 只用于候选排序；`owner.try_pin` 检查并授予稳定资源引用。
- `reserve` 由资源权威方执行；失败就排队、拒绝或重新选择已验证动作。
- `submit_transfer` 后无论调用方是否还等待，ticket 都要由明确 owner/reclaimer 跟踪至可安全回收。
- `install_and_publish` 只在组件完整、状态边界一致和 generation 未过期后发布 ready。
- `step` 由唯一 Session owner 调用；控制面与 writer 不直接修改模型状态。

`request_id` 是追踪标识，不能独自当幂等键、权限凭据或设备句柄。第一版在进程内部执行上述合同即可，不需要网络 RPC 或通用注册中心。

---

### 19.8 decodrs 补充合同：保持小接口，让状态边界可检查

以下字段为设计示意，复用已有类型或回执扩展即可，不要求新建 crate。

| 合同对象 | 最小新增内容 | 保护的不变量 |
|---|---|---|
| `RecordLayout` | visit、txn generation、容量/有效行、stride、dtype、producer destination | verify 与 commit 读写同一批、尚未覆盖的记录 |
| `SpecRoundExit` | `NextRound / ContextTail / Terminal(reason)` | tail 不由普通 break 隐式触发；终态不新增生成，允许本轮合法事务收口 |
| `SamplingPolicy` | target key、过滤顺序、support 要求、proposal/verification、RNG | exact 声明有明确数学对象和合法输入域 |
| `PrefixHandle` | 完整身份、committed boundary、pending anchor、组件位图、lease/generation | 缺状态/错位置/错 target 拒绝恢复 |
| `ExpertSlot` | expert/layout ID、slot generation、Loading/Ready/Invalid、完成 event | 映射命中不先于内容/scale 可用 |
| `KernelEvidence` | source/build/code hash、SM、symbol、资源与 shape、数值合同 | 编译成功、可加载、实际执行、验收通过分开 |
| `GraphReceipt` | key、实际 segment、build/replay/update/break/evict、资源代次 | enabled 不冒充实际 replay，失效后不复用旧地址 |
| `RequestReceipt` | queue/restore/prepare/prefill/first/decode/save/drain、token 进展、终止原因 | 单阶段时间不冒充端到端成本 |

`SpecRoundExit` 与 `StepOutcome` 的职责不同：前者表达本轮后应该走哪个控制分支，后者表达本轮推进了哪些状态/输出。终止后不得启动新的生成轮次、重复执行 anchor 或新增 token 回调；已验证本轮必要的 commit、state-only 恢复与设备 drain 仍按既有事务合同完成，无法收口则将 Session 明确置为不可复用。已经发出的 GPU 工作仍须等待 owner 的安全完成事件；清理和状态安装不计作“继续生成”。

建议的回执扩展保持向后兼容，新增字段缺失时为 `unknown/not_measured`，而不是补零。例：旧回执没有 restore_ms 不能推定恢复免费；没有 graph_breaks 不能推定全部命中；没有 executed_tests 不能推定所有测试实际运行。任何 schema 升级都保留旧证据的原始语义。

### 19.9 v1.3 建议合同示例：避免让一个整数表示所有前缀

以下是设计草图，不是已新增的可编译 API，也不替换当前类型。应在现有对象中逐项添加所需字段。

```rust
struct EffectiveExecutionIdentity {
    artifact_digest: Digest,
    adapter_digest: Option<Digest>,
    weight_state_profile: ProfileId,
    numeric_mode: NumericMode,
    selector_class: SelectorClass,
    codec_schema: CodecSchemaId,
    loop_policy: LoopPolicyId,
    phase_policy: PhasePolicyId,
    compatibility_class: CompatibilityId,
}

struct RoundExtent {
    proposal_tokens: usize,       // 不含输入 anchor
    verify_rows: usize,           // 实际 target 行数，可能包含 anchor
    accepted_draft_tokens: usize, // 不含 replacement / bonus
    committed_output_tokens: usize,
    visible_output_tokens: usize,
    target_consumed_frontier: Position,
    draft_consumed_frontier: Position,
    pending_token: Option<PendingToken>,
}
```

**必须保留已有 pending anchor/bonus 语义。** 已可见或已逻辑提交的 token 不一定已作为下一次模型输入被消费；因此 `visible_output_tokens` 不能直接等同 target KV/GDN 的 consumed frontier。请求事务可以提交“状态前缀 + 明确 pending token”，无需为了计数相等多跑一次网络。恢复时先核验这组关系，再决定 catch-up/下一输入；不能靠截短一个 len 修复全部状态。[E01] · [I05] · [I07]

用于资源与图的合同可写为：

```text
WorkspacePlanKey =
  resolved_execution_identity
  + phase / shape_class / verify_rows / max_context
  + feature_closure + stream_overlap_policy

CaptureLease =
  stable_addresses + owner_generation
  + all_required_workspace_reservations
  + allowed_event_dependencies + no_temporary_borrows

RestoreReady =
  complete_required_planes
  + valid_layout_and_numeric_identity
  + committed_frontier_and_pending_relation
  + required_draft_catchup
  + completion_fences + atomic_owner_install
```

`RestoreReady` 是谓词而非单个 DMA event；`WorkspacePlanKey` 的数值模式不能只来自权重 dtype。缓存数据采用版本化 fixed-width schema；若某 metadata 可由制品确定重建，应保存其制品摘要与重建版本，不重复持久化不可移植内存地址。

## 20. 附录B：有界实验矩阵与资源口径

### 20.1 避免把所有维度一次做全组合

第一层先使用现有合同，第二层针对新假设选择代表点，第三层才测组合：

| 层 | 目的 | 输入选择 | 结论范围 |
|---|---|---|---|
| 原合同复用 | 保持现有baseline和任务证据 | 当前正式prompt、长度、k、T、profile | 仅原验证域 |
| 单项增量 | 判断某项机制是否有效 | 一个常用点、一个边界点、一个明确负样本 | 该机制与所测域 |
| 组合验收 | 识别相互影响 | 已单独通过的少量候选 | 具体组合 |
| 真实会话 | 检查服务净收益 | 后续工具轨迹、排队、中断、复访 | 相应使用场景 |
| 长期统计 | 校准成本与尾部 | 代表性请求分布和足够样本 | 已观测分布 |

这不是缩减已有冻结测试的授权。对新卡才使用最小能回答问题的实验设计。若必须扩长上下文，先过容量估算和质量合同，不直接按“32K/65K都有一行”排GPU运行。

### 20.2 每个实验先写清楚的七件事

1. **假设：** 哪段关键路径会减少，为什么。
2. **基线：** 哪个commit和默认配置，是否已含PW04/PW05及当前已通过优化。
3. **变化：** 一次只改变哪些机制。
4. **正确性域：** strict/C1/C2，长度、shape、T、draft、采样范围。
5. **指标：** 每返回token、TTFT、任务成功成本、峰值、最差提示。
6. **采用门与预算：** 沿既有门或提前冻结新门；允许几次有证据的修正。
7. **停止和回退：** NO_BENEFIT、质量失败、超资源、证据不完整分别怎么处理。

模型选择、kernel选择和训练超参数不得用封存评测的答案调优。尤其历史LPW07等盲测资产的隔离继续遵守原计划。

### 20.3 显存口径示例：只算一个分量，不能冒充整机容量

假设某个已解析plan的QSA K/V斜率是每token 20,480字节，则额外32,768个token对应：

\[
20{,}480\times32{,}768
=
671{,}088{,}640\text{ bytes}
=
640\text{ MiB}.
\]

这只是该plan下的K/V线性分量。QSA索引器、GDN、PLE、事务、草稿、workspace、Loop新增visit、Graph和安全余量仍需计入。不同T或profile必须重新读取实际plan，不能把这个示例当所有配置的统一每token成本。

因此，“降低权重500 MiB就多支持约25K token”也只是粗略的某项上界。真实容量还受shape、transaction record和workspace跳变影响。最终应由带生命周期的峰值模型和设备对账给出可用capacity。

### 20.4 CPU与GPU资源同样需要隔离

本项目64GB主存还要承担模型加载/repack、文件page cache、CPU参考、训练准备、pinned staging和冷状态。后续每个候选应报告：

- host RSS与可归因page cache；
- pinned内存；
- 磁盘读写与I/O队列；
- GPU同步/传输的关键路径；
- 模型加载与稳态的分别峰值。

不能因为任务标为“CPU-only”就与正式计时同机并行。大型CPU oracle、解压、safetensors扫描和NVMe缓存写入都可能改变缓存、PCIe与调度状态。当前队列环境约束继续有效。[L08]

### 20.5 故障矩阵建议

| 故障 | 预期反应 | 核验点 |
|---|---|---|
| checkpoint少一块数据 | 当作无效缓存 | 不发布半恢复Session |
| 相同shape、不同T/profile | 恢复前拒绝 | semantic key优先于字节大小 |
| async copy迟到 | 消费等待event | 不靠偶然stream同步通过 |
| 旧generation完成回调 | 忽略/拒绝 | 不唤醒新Session |
| 草稿附加后资源不足 | attach原子失败 | target仍可安全使用或明确重建 |
| target提交后draft ingest失败 | poisoned或受控重建 | 不继续使用错位draft历史 |
| 客户端取消时Graph仍运行 | 停止后续、延迟回收 | buffer不提前复用 |
| prefix中间token变化 | 后缀miss/重算 | 递推状态不能截取冒用 |
| 未支持的精度/草稿组合 | 执行前拒绝 | receipt不记录成静默成功 |
| policy选到超域动作 | 固定已验证回退 | 不做临场自动实验 |

新增故障只针对对应改动验证；不要求每次文档或日志改动全量跑GPU矩阵。

### 20.6 新机制的有界故障矩阵

这里只列能揭露具体正确性问题的故障。每项在相应功能进入实施时选择，不要求当前队列追加全部案例。

| 注入场景 | 必须观察到的行为 | 首次验证方式 |
|---|---|---|
| 协议版本、T/profile 或 tokenizer 不匹配 | 执行前拒绝；不按显示模型名复用状态 | CPU 合同 |
| 输出队列满，同时断连/取消 | owner 能观察取消；无无限 send 等待、无丢 token/双终态 | CPU fake backend + 服务测试 |
| prefill 长段中到达 deadline | 在实际支持的检查边界停止新增工作；记录响应延迟 | 对应服务/设备门 |
| 投机一轮遇 EOS/stop/输出上限 | 模型历史、pending anchor、target/draft 边界可解释 | 现有事务样例扩展 |
| 旧 attempt 完成晚于 Session 复用 | 旧回调不能发布新状态或释放新对象 | CPU generation 测试 |
| 索引命中后对象被淘汰 | lease 失败或保护已持对象；安全 miss/重新选择 | CPU 目录竞态 |
| 事件重复、乱序、缺口、回放溢出 | dirty/降级；有界恢复，不能错误宣称同步完成 | CPU 事件回放 |
| snapshot 期间 Stored/Removed/Cleared | 一致切点和水位可验证，不丢失边界后变化 | CPU 目录测试 |
| 源 epoch 变化、同 endpoint 重启 | 旧 watermark/handle/registration 无效 | CPU 生命周期 |
| 恢复预留成功后某次分配失败 | 未在途资源归还；在途资源延迟归还；不暴露半 Session | allocator 故障注入 |
| copy 已提交后取消或传输结果不明 | buffer/registration/lease 保留到确认安全 | 受控设备测试 |
| bytes-ready 后 checksum/组件安装失败 | 不发布 ready；目标丢弃或恢复到明确空状态 | RAM 镜像 + 设备 round-trip |
| Graph 仍引用待淘汰 buffer | lease 阻止释放，或先使 Graph 失效并完成在途 replay | Graph 功能门 |
| trace writer 丢记录/正式回执写失败 | 诊断 drop 可见；正式证据不足不作采用结论 | CPU/harness |
| drain 时已有排队、计算、输出中请求 | 新准入停止；既有请求按约定结束；GPU资源最后回收 | 服务生命周期测试 |

性能比较另外覆盖 cold、真实命中、过期 hint、miss 后重算、慢客户端和容量拒绝。报告端到端时间、尾延迟、GPU/RAM峰值和失败比例；不能只展示命中的快样本。故障处理优先证明正确回退，不要求失败路径也更快。

---

### 20.7 decodrs 增量的最小实验矩阵：按变更触发，不做全组合扫场

下表是未来实施相应功能时的验证入口；本次没有执行这些实验。先固定一个受支持 profile 和少数能触发边界的 shape，再按实际风险扩展，避免 T×k×context×precision×paging×batch 的盲目笛卡尔积。

| 变更 | 最小正例与边界 | 必要负控 / 失败路径 | 结果口径 |
|---|---|---|---|
| record 直写 | 当前普通 trunk / P0 + DFlash2，0/部分/全 draft 接受，后续继续生成 | wrong visit/generation、少一行、覆盖未 commit record | copy bytes/时间、全部受影响 state、logits/token、峰值 |
| HC 局部融合 | 高频受支持 shape 与一个 fallback shape | 错格式、stride、padding、poison 输出 | 原数值合同 + 阶段/端到端成本 |
| 短 span GDN | 1 行、常用 verify 宽度、短长路径切点 | 共享 history 提前覆盖、counter 残留、未触碰 slot 改写 | recurrence/conv 每步及最终状态 |
| Split-K / QSA 包装 | 最小/典型/最大有效 partial 布局 | last-arrival 次序扰动、错阈值、并发共享 scratch | 规约合同、scratch 峰值、真实 occupancy/时间 |
| Graph | cold build、重复 replay、参数变化、合法 eager fallback | 地址/代次变更、eviction 时仍 in-flight、捕获中分配 | build/update/drain 成本及 actual replay |
| 最近 prefix | 严格扩展、尾页非整页、draft 可恢复/重建 | 同 prompt、内部岔路、错 T/profile、缺组件、保存失败 | fresh 对照、真实 TTFT、restore/save/内存 |
| experts paging | 高命中、miss burst、较大 prefill 专家并集 | upload 中途失败、旧映射、in-flight slot 被覆盖 | effective 配置、字节/同步/Graph 损失及净容量收益 |
| 确定 proposal 采样 | 可枚举小 P、P(d)=0/1、draft 被过滤 | 支持集缺项/重复 ID、全 mask、NaN/非法质量 | 分布检验与 seed 轨迹要求分别记录 |
| 终态与 tail | 首 token、draft 中途、replacement、bonus、context-tail | 每位置 cancel/deadline/stop；下一请求继续 | 终态后无新增生成/用户 token 回调，本轮状态收口与回收闭合 |
| 协议 | 多轮工具调用、reasoning、UTF-8 多片段 | 未实现 tool_choice、截断 JSON、stop 前缀 | tokenized prompt 与 typed 输出重组 |
| 制品/required gate | 正确 SM89/资产/fixture、预期 backend | 缺 GPU、缺 fixture、PTX fallback、换 tokenizer/layout | executed/skipped/unknown 明确，不能伪 PASS |

新内核的 microbenchmark 用来解释瓶颈；采用仍需要该任务要求的真实模型对照。只读设计与普通 schema 透传不必新增设备测试。Loop 的推广测试只在原 Loop 支持域开放后开展，不能为了验证本文候选提前解除 attach 限制或启动模型训练。

### 20.8 新候选的定向验收矩阵：触发时执行，不提前占队列

| 候选触发 | 最小有意义对照 | 核心故障/反例 | 必需报告 | 挂靠 |
|---|---|---|---|---|
| 新 selector / numeric mode | 实际阈值两侧与原支持域 | 请求 flag 与实际 kernel 不同、隐式环境覆盖 | W/A/accum、kernel、来源与数值门 | IR-41 |
| 新 workspace helper | 同路线 plan/allocate | 小 bucket 比最大 bucket 更占空间、并行 stream 重叠 | planned/high-water/driver 差额 | IR-45 |
| 新压缩状态搬运 | 同格式 byte round-trip + 续写 | codes 到齐而 scale 未到、wrong epoch/visit、取消在飞 | 分组件字节、fence、输出与峰值 | IR-42 |
| 最近前缀 / 语义 tap | cold/warm/continued 同策略 | grid 改变、MTP 下一 token 分叉、draft frontier 落后 | 可恢复 tokens、TTFT、保存/恢复净成本 | IR-43 |
| 新持久 prefix | 保存/重启/恢复 | 断电模拟边界、坏 header/slab、文件过大、版本不符 | 完整/部分失效、旧缓存保留、重算结果 | IR-46 |
| 新 adaptive sampling | 固定策略、历史驱动、待测策略 | selected-proposal 决定 K、复用 RNG key、漏 residual | 有限分布与真实分布分别、成本、有效输出 | IR-44 |
| 新 Graph bucket | eager/capture/upload/replay | upload 意外改状态、临时 arena、retired 地址、pending waits | 实际 replay、首次/稳态时间、图内存 | IR-45 |
| 非零 Loop adapter | site 单点与完整非零参考 | q/gate 行重排错、pass/rem/coda 错、融合绕过 | reference、导出重载、质量、lost-fusion 成本 | IR-47 |
| PromptSplit 被正式立项 | uniform-T vs split1→T | prompt/continuation、singleton、cache lineage、tap 改路径 | 混合 phase 质量、TTFT、仍有的 visit 状态 | IR-47 |
| 服务 replay 扩展 | 脱敏真实请求形状、多完整 run | slow consumer、abort/retry、工具观察/历史分化 | client TTFT/尾延迟、取消、goodput 与任务能力分开 | IR-48 |

14d 继续用 16.9 的冻结清单；上述矩阵只用于相应新候选真正进入原计划时的差额，不建立全组合回归要求。

性能统计沿原合同。后续探索可借 Infernix 的 ABBA/noise arm、确认实际开关、固定语料 offset、paired ratios 及完整原始回执；正式阈值必须先冻结。Quasar 整批 HTTP completion_tokens/wall 与 Infernix 排除首 token 的 decode 速率不能直接互比；输出 token、停止原因、温度、上下文、硬件与实际精度全部对齐后，才解释收益。[I51] · [I52] · [I53] · [Q34]

## 21. 决策记录与完成定义

### 21.1 建议形成的架构决定

| 决定 | 状态 | 理由与重新评估条件 |
|---|---|---|
| 保留自有Rust/CUDA主线 | 继续 | 当前已有正确性与性能积累；无证据支持重写收益 |
| 扩展ExecutionPlan/StateTxn/RunReceipt | 采用方向 | 避免并行的第二套plan/事务/账本 |
| 配置身份与能力检查集中化 | 优先增量 | 组合数量正在增长，需防止“字段存在即支持” |
| 预算先可观测，再逐步接管分配 | 优先增量 | 减少错误拒绝与中途OOM，同时控制迁移风险 |
| 薄服务不等持久化或通用调度器 | 采用方向 | 尽快获得真实会话负载与闭环 |
| 完整混合状态先于自动prefix/NVMe | 采用方向 | KV不足以表达Qwen4全部历史 |
| P1-Q8D 与专家 paging 做容量收益比较 | 条件性 | 精度质量合格、分页访问代价与容量收益都需证据 |
| Graph绑定buffer lease和generation | 条件性实现要求 | 稳定地址与生命周期是正确性前提 |
| 同target动态策略按Q4-14推进 | 沿现计划 | 不等待更大的统一控制器 |
| 跨T/profile选择先在请求边界 | 后续方向 | 状态语义明确，切换成本可量化 |
| token级动态T、共享pass状态 | 独立研究 | 需要训练/状态迁移/质量证据 |
| 多机调度、全栈PD框架、跨模型隐状态转移 | 暂不列近期 | 单4090当前未证明收益；有实际扩机目标再重审 |

### 21.2 普通Qwen4的“可持续使用”完成定义

不是仅有一个成功CLI，而是：

- 选择的一组合法配置在构建、资源与质量上可核验；
- API使用同一Session语义，能完成真实多轮任务；
- 请求失败、中断、超限不会静默污染后续会话；
- 真实returned-token成本与内存峰值可追溯；
- 默认有相应正式合同，通过的配置和候选实现区分清楚；
- 核心制品能重建、回退，依赖升级不会悄悄改变数值路径。

checkpoint、NVMe、paging、Graph分别可以带来增量收益，但不是把所有候选都实现后才允许普通Qwen4交付。

### 21.3 固定公开Loop与自有Loop分别结案

**公开固定Loop交付：** 资产、执行、状态、任务能力和服务使用范围都有证据；清楚说明其adapter来源及已支持T/profile。

**自有Loop交付：** 增加自有训练/控制参数、可重复导出、等预算对照和真实任务增益；不能仅改项目名或解除loader检查。

**自动Loop策略交付：** 再增加合法动作、可恢复状态、质量约束、成本校准、决策日志与静态回退。它是第三层交付，不用于掩盖固定Loop本身尚无能力收益的问题。

### 21.4 投入原则

下一阶段最有价值的是，把已经存在的优化连接成一条可解释、可恢复、可核验的执行路径。基础建设的每个增量都应能回答一个具体问题：

- 这份二进制究竟执行哪种模型与算术？
- 这次请求在加载、verify、restore的任何时刻能否放下？
- 这份状态属于哪个目标、哪条前缀和哪个提交边界？
- 选择这个draft、k、T或profile，净成本为何更低？
- 这项循环策略是否真的提高了任务完成质量？

能回答这些问题，Inference Routing才从文章中的系统趋势变成该项目可用的工程能力。

### 21.5 本次补充的五项架构决定

| 决定 | 理由 | 实施判定 |
|---|---|---|
| 保留本地单 owner 执行，先补职责接口 | 目前不存在需要集群发现/扩容才能解决的执行需求 | 薄服务可独立交付，不以整套 runtime 替换为门 |
| StateCatalog 权威，PrefixIndex advisory | 事件恢复和缓存存在信息不足以证明可恢复 | 执行前 owner 确认与 lease；失败回到合法重算 |
| 成本评分与真实 Reservation 分开 | 乐观 cache credit 和在途预约不能替代内存所有权 | 新恢复/attach 路径先闭合预算 |
| TransferTicket 跨越取消直到安全回收 | 上层取消、网络结束和 GPU 完成不等价 | 安装/发布分阶段，不删除原同步来假装异步 |
| 外部依赖有明确触发门 | KVBM 退役和 NIXL API 变化体现维护成本 | 当前不引入整套 Dynamo；未来逐适配器冻结版本 |

这些决定完善的是工程承载能力。自有 Looped-Qwen4 的完成仍取决于第 14 节和原 T/S/D 线的质量、训练、导出及推理证据；请求路由和状态基础设施不能替代模型本身的能力提升。

---

### 21.6 v1.2 的架构决定与采用定义

| 决定 | 直接理由 | 何时重新评估 |
|---|---|---|
| decodrs 作为局部实现参照，不引入整个在线依赖 | 与当前 P0 数值、visit/state、stream 和服务合同并不相同 | 出现明确外部复用需求且适配净收益成立 |
| PW05 后先查 record 直写 | 有具体调用点与可检验数据移动差额 | 新基线显示 copy 已不在关键路径时结束候选 |
| 保留现有 HC/GEMV 已有融合成果 | 外部 composed 基线与本项目不同 | 当前 profile 证明有新的剩余热点 |
| Graph 与 lifetime/资源共同评审 | buffer owner、counter、paging 和 stream 决定图的合法性 | 新并发/新 allocator 产生真实需求时扩展 |
| prefix 首版限制为一个合法尾部的严格扩展 | 可用较小实现验证 hybrid 多轮价值 | 多历史/分支 trace 证明树与驱逐值得投入 |
| 随机采样单列数学与实现合同 | 确定 Q、一般 Q、same-seed 不同 | 有实际采样需求和正式验证窗口 |
| 精度改动与执行优化分开 | 相同存储名称不代表相同算术 | 仅按原质量门开放新 profile |
| 新建议不更改当前权威台账 | 第三方代码/文档不是本项目执行结果 | 既有流程正式登记并形成回执后更新 |

“吸收 decodrs 完成”不是实现它所有特性，而是：选定的局部改造能够定位到本项目当前缺口；接口、状态、资源与数值合同清楚；在所属验证域通过自己的采用门；失败可回退；完整成本与原始证据可复核。没有本机净收益或不符合当前目标的候选，可以明确结束，不积累为无限后续待办。

### 21.7 v1.3 新增 ADR：机制采纳与组合边界

| 决策 | 原因 | 何时重审 |
|---|---|---|
| 保留自有 Rust/CUDA 核心，外部实现作固定源码参照 | SM89 与两者主硬件不同，数学/状态/依赖合同不同 | 某个明确模块的集成净收益有本机证据 |
| 将 P1-Q8D 与 P1 prefill 分开命名和记账 | 前者改变容量，后者改变算术且可增 scratch | 未来统一配置 schema 时保留这两条轴 |
| 完整状态镜像分组件，Ready 整体提交 | payload/scales/混合状态/请求 frontier 不能单独成立 | 新状态组件或 codec 加入时更新 required set |
| 缓存兼容由有效算术与来源合同决定 | byte-copy 精确不等于 cold recompute 等价 | 某些路径经证据归入同一 compatibility class |
| plan/allocate 共用描述分步落地 | 减少公式漂移，避免重写全仓 | 下一个实际新增 workspace 或 Graph 任务 |
| adaptive 只在合法且已准入候选集中选择 | 策略预算不等于硬资源；proposal 条件化会影响概率合同 | 新校准、数学证明和本机收益成立 |
| DMTP 保持 DEFERRED；组合能力显式互斥 | 外部实现/数字不满足原重开门 | 原台账门满足后，恢复原 D0 |
| PromptSplit 为独立研究策略，默认不立 GPU 任务 | 改目标、未证明用户 adapter 质量、不减少 state slots | 固定-T 价值基线后按原流程提出独立合同 |
| 不直接采用外部 default fast-path 治理 | 默认启用、源码可调用、已验收三者不同 | 每个本机配置单独达门 |
| 所有 IR 卡只是归属索引 | 保证当前计划持续推进 | 正式台账有必要的新增条目时再登记 |

## 22. 来源、固定版本与复核入口

### 22.1 权威层级

1. **最新任务合同与正式回执：** 决定任务状态、采用门和默认切换；本文当前按 v3.0.228 截点读取；v226 来源保留为历史。
2. **固定版本源码：** 决定实现是否存在、入口实际支持什么，不以任务名称代替代码事实。
3. **既有四份方案：** 提供已接受的方向和边界；被最新台账完成/暂缓的项按新状态更新。
4. **外部原文：** 提供研究动机和条件，不替代本机证据。
5. **本文新设计：** 所有尚未实现的接口、工作卡和实验均明确作为后续建议。

正文中的引用可直接跳到固定GitHub文件或原文。引擎引用默认固定到定稿SHA；未改文件与主体审查SHA内容一致，变化文件已补做增量审查。历史性能回执仍保留自身记录的二进制与合同，不因为链接位于较新台账SHA就变成新二进制实测。

### 22.2 台账与原始结果

| 引用 | 材料 | 本文用途 |
|---|---|---|
| [L01] | `docs/07_tasks.md`，v226 固定快照 | v1.2 历史任务/合同和容量依据；本版当前状态见 [L18] |
| [L02] | `CHANGELOG.md` | v196–226的实现与判定变化 |
| [L03] | Lab README | 当前版本、环境和总览 |
| [L04] | PW05正式`pw05.json` | state-only事务与四提示性能 |
| [L05] | R02b正式`r02b.json` | near-tie与故障因果证据 |
| [L06] | P00 `ledger.md` | 历史阶段成本及计时分类 |
| [L07] | DMTP核实，含v224暂缓理由 | D0合同、重开门、证据限制 |
| [L08] | Lab `AGENTS.md` | 执行与证据规范 |
| [L09] | PW04正式`pw04.json` | 多行GEMV既有收益 |
| [L10] | Q4-13M正式`q13m.json` | v222/ccdbc53e下的MTP结果与可选结论 |
| [L11] | Q4-14a检查器 | 正确性/3%性能门与运行记录约束 |
| [L12] | DMTP草稿前向规格存档 | 与现有DFlash2不同的前向合同 |
| [L13] | Q4-14a队列脚本 | OLD/NEW、矩阵与执行顺序 |
| [L14] | Q4-14a正式`q14a.json` | v225 PASS、54条运行与各提示耗时；采用记录见L01 |
| [L15] | Q4-14b正式`q14b.json` | v226 PASS、2%门与grouped off/on；采用记录见L01 |
| [L16] | Q4-14c 冻结合同及检查器 | 原 62 条运行合同；正式 PASS 另见 [L20] / [L21] |
| [L17] | STRATEGY | 连续批处理与后续服务重开条件 |

### 22.3 代码证据导航

| 引用 | 代码入口 | 用于核对 |
|---|---|---|
| [E01] | Qwen4 `session.rs` | 事务、state-only、MTP、GPU greedy、专家归组/排序与入口限制 |
| [E02] | `plan.rs` | visit、状态slot、固定T、结构指纹 |
| [E03] | `memory.rs` | 当前估算、固定容量常量与精度计划 |
| [E04] | `kvcache/src/lib.rs` | 事务与提交边界 |
| [E05] | `obs/src/lib.rs` | RunReceipt与观测字段 |
| [E06] | `gpu/src/graph.rs` | Graph现有原语和所有权 |
| [E07] | `api/src/engine.rs` | Inkling绑定与服务线程 |
| [E08] | `runtime/src/lib.rs` | 泛型StepModel原型 |
| [E09] | `sched/src/lib.rs` | 调度占位与未接线边界 |
| [E10] | `loop_ref.rs` | 循环参考、adapter与拒绝条件 |
| [E11] | `kernels-src/build.rs` | GPU构建、arch与host-only行为 |
| [E12] | `ci/check_fatbin.sh` | 实际制品检查 |
| [E13] / [E14] | Cargo / Rust toolchain | 在线依赖与固定工具链 |
| [E15] | `mem/src/arbiter.rs` | 现有预算机制 |
| [E16] | CLI入口 | 真实Qwen4执行、接受前缀比较、模式回执 |
| [E17] | safetensors集合loader | 按需文件读取 |
| [E20] / [E21] | PR #2 / CI | 已完成CI修复与现有host门 |
| [E22] | Qwen4 `draft.rs` | DFlash2固定proposal宽度 |
| [E23] | `b2af1707`增量commit | GPU greedy新增5文件的精确diff |
| [E24] | `qwen4.cu` | 实际argmax与其他CUDA实现 |
| [E25] | `f0aa87cf`增量commit | 已采用的verify NVFP4权重读取共享 |
| [E26] | `daa294e4`增量commit | Q4-14c 已正式 PASS 并采用的 prefill 路由槽排序与 sorted kernel |
| [E27] | `api/src/chat.rs` | 模型模板、特殊token与输出parser绑定 |
| [E28] | `model/src/request_log.rs` | Inkling的Graph计数假设 |
| [E29] | `api/src/lib.rs` | 输出channel、连接线程、SSE与取消 |
| [E30] | `gpu/src/lib.rs` | 本地copy/event与buffer生命周期 |

### 22.4 继承的四份方案

- [P01]：《Qwen4 4090 接入基础方案》，2026-12-04。
- [P02]：《Qwen4 → Looped-Qwen4 基础与演进方案》，2026-12-05。
- [P03]：《SM89 GPU Native / ISA 探索方案》，2026-12-06。
- [P04]：《Perence × LoopedWSP Qwen4 4090 探索方案》，2026-12-06。

上述材料用于继承任务边界，不替代本次 v228 固定截点的任务状态与正式回执。

### 22.5 外部一手资料

| 引用 | 原始资料 | 在本方案中的角色 |
|---|---|---|
| [W01] | Eric Zhang，Inference Routing | 系统问题与路由视角 |
| [W02] | vLLM，Skip the DRAM Tier | NVMe实验条件、混合状态与容量效应 |
| [W03] | SGLang/LMSYS，Paged Experts | 专家分页、布局与prefill陷阱 |
| [W04] | GMSR论文，arXiv:2411.17103 | 服务率模型与理论适用边界 |
| [W05] | DLB论文，arXiv:2609.21079 | 动态反馈与完成样本偏差 |
| [W06] | NVIDIA Transformer Engine支持矩阵 | SM89与NVFP4执行能力的区分 |
| [W07] | vLLM Automatic Prefix Caching文档 | 前缀身份与hybrid checkpoint边界 |
| [W08] | 公开Looped-Qwen4模型卡 | 公开循环资产来源；固定revision由R00回执核实 |

外部网页读取于2026-12-07。动态文档后续可能更新；采纳到代码或实验时仍应冻结具体版本。

### 22.6 定稿复核记录

本版核对 v227–v228 与 daa294e4→540838b5 增量：14c 正式 PASS 并采用；14d D0 已实现、正式 RUNNING；P1 prefill 与 P1-Q8D 容量路线分别描述。既有 PW05、Q4-13M、14a/b/c 与动态 k 模拟保留原二进制和证据身份。Quasar/Infernix 的源代码、作者测量和本项目建议分开记录，未运行外部项目或新的 GPU 测试。[L18] · [L19] · [L20] · [L22] · [E32]

本文交付的是上一版方案的完整修订版。v1.1 的 Dynamo 机制继续保留；v1.2 的 decodrs 机制与限制已并入配置、状态、依赖、测量、资源、服务、前缀、paging、采样、Loop、内核、Graph、验收和工作卡章节。没有修改项目仓库、台账、服务默认或 GPU 队列，也没有把新增建议标记为项目已通过任务。后续实施以当时 `07_tasks.md` 的最新合同和执行记录为准。

### 22.7 本次 Dynamo / NIXL 来源与版本边界

| 引用 | 材料 | 本文用于核对 |
|---|---|---|
| [D01] | 用户提供的七页 PDF | 逐页覆盖与原文表述；二手概述，无冻结 release |
| [D02] | Dynamo v1.7.1 architecture | runtime、通信面、metadata 与默认值 |
| [D03] | v1.7.1 router design | 缓存 credit、负载跟踪、评分与 booked work |
| [D04] | v1.7.1 observability | signal 分工、trace 丢弃、health/progress 区别 |
| [D05] | v1.7.1 cancellation | 取消传播与引擎实际停止的边界 |
| [D06] | v1.7.1 admission | bounded queue、等待与完整请求生命周期 |
| [D07] | v1.7.1 graceful shutdown | 停准入、drain、终止和状态上报 |
| [D08] | v1.7.1 planner guide | 模式区别、model readiness、advisory |
| [D09] | v1.7.1 topology-aware transfer | source/target 联合选择与 fetch hint 边界 |
| [D10] / [D10b] | NIXL v1.5.2 API / BackendGuide | 注册、排序、非阻塞、取消/释放合同 |
| [D11] / [D12] | Dynamo v1.7.0 / v1.7.1 release | KVBM 退役、发行依赖和稳定版本 |
| [D13] | v1.7.1 event replay comparison | bounded replay、snapshot 及 advisory 局限 |
| [D14] / [D14b] | v1.7.1 prefill admission / handoff 源码 | bootstrap 与 P 完成分离、两腿取消与清理 |
| [D15] | v1.7.1 SGLang prefill handler | bootstrap metadata 先行的实际路径 |
| [D16] | v1.7.1 distributed runtime 源码 | 显式 NATS 初始化失败传播 |
| [D17] | v1.7.1 default scorer 源码 | 实际评分分支，不把 block 权重当毫秒 |
| [D18] | v1.7.1 standalone selection | 同 endpoint 重启与 watermark 限制 |
| [D19] | NIXL main API 固定快照 | 仅用于与稳定版取消/释放语义比较 |

Dynamo 稳定源码固定到 `c3420db28514c60335e7bb1dc514f084bf2c51c3`（v1.7.1，2026-12-04 发布）；NIXL v1.5.2 固定到 `e72c52c78478d2e1ca9e9c57b872114e113ad767`。NIXL main 比较快照为 `11772f2bd85263d233a4ef475382ae2339af461f`，只在第 7.6 节说明版本差异，不能视作 Dynamo 稳定发行保证。各后端实际依赖版本不同，实施前还要冻结对应发行组合。

PDF 下载件 SHA-256：`745f11ceecfb4c4ac1372dd10dc97fcce0149ec33e11577cfcb9310492f4ff88`，7,034,018 bytes，七页；元数据创建/修改时间为 2026-12-06 13:12:25 UTC。正文、两幅架构/编排图均已核对。该时间用于识别文件，不替代作者的正式版本号。

全文对“当前代码存在”“正式验收通过”“默认已采用”“外部机制”“本文建议”分别标注。本次新增设计没有相应的本机性能回执，因此没有给出 Dynamo 机制在 4090 上的加速百分比承诺。

### 22.8 decodrs 固定来源与本次复核

本次外部源码全部定位到 `4606b8310fb4013035fc9767050d6e68d9fe1b99`，tree 为 `433f02f0a981b740511c75d72cd2d3aed648d079`。调研以仓库目录树、关键调用链、内核与对应测试为范围，没有将 README 的功能列表作为实现证明，也没有声称运行全部测试。项目文档中的历史性能、硬件和准确性条件保留各自口径。

| 来源组 | 固定引用 | 用于复核 |
|---|---|---|
| 总览、性能与准确性 | [C01] · [C02] · [C03] | 作者结果、provisional、对比条件与外部证据边界 |
| 构建、依赖与来源声明 | [C04] · [C05] · [C39] · [C40] · [C64] | PTX/cubin/JIT、真实依赖、许可证/NOTICE |
| HC / GEMV / 数值 | [C06] · [C08] · [C09] · [C56] · [C57] · [C58] · [C59] · [C65] · [C68] | 支持格式、activation 算术、融合与资源活跃区 |
| GDN / QSA | [C07] · [C10] · [C11] · [C48] · [C49] · [C69] | 短 span、counter、partial 布局、TC 默认与实际算术 |
| Qwen4 执行与记录 | [C12] · [C13] · [C14] · [C15] · [C63] · [C66] | record 直写、commit、arena、RowTable、有效配置 |
| Graph 与资源 | [C46] · [C47] · [C60] · [C61] | 参数更新、分段、缓存边界、资源 gate 与生命周期 |
| DFlash2 | [C16] · [C42] · [C55] | prefix cache、有限 k 回滚、停止分支、selector、测试支持域 |
| scheduler / 状态树 | [C17] · [C18] · [C19] · [C20] · [C43] · [C44] | 预约、页/slot、COW、checkpoint 深度、驱逐、fake 验证 |
| expert paging | [C21] · [C22] · [C25] · [C63] | route IDs、LRU、实际 placement、上传与映射发布 |
| sampler / 服务 | [C23] · [C24] · [C25] · [C26] · [C27] · [C28] · [C54] | target support、RNG、两条 engine 路径、取消/计时 |
| 模板与流式协议 | [C29] · [C30] · [C31] · [C32] · [C50] · [C51] · [C52] | oracle fixture、parser、typed 输出与未实现参数 |
| 资产与数据校验 | [C33] · [C34] · [C35] · [C67] | repack/量化、scale/位序、PLE/元数据、完整性诊断边界 |
| 方法与 benchmark | [C36] · [C37] · [C38] · [C45] · [C53] | 历史 census、测量扰动、trace、测试执行/跳过与客户端计时 |
| NVIDIA 一手语义 | [C41] · [C62] | Ampere→Ada 兼容与 PTX 内存/异步完成语义 |
| 同仓库对其他引擎的概述 | [C70] | 只作为作者比较视角；没有将未独立核验的第三方描述写为事实 |

本项目新增内核对照入口为 [E31]，与 [E01] 一起核对现有 BF16/NVFP4 算术和 HC/record 调用。v1.2 没有变更引擎、模型资产、Lab 台账或实验队列。

复核重点包括：DFlash 与普通 scheduler 分路、strict-prefix 支持域、记录复制差额、HC 实际 launch/格式门、Split-K 不含 NVFP4 入口、QSA two-part FP16 默认关闭、SM86/SM89 兼容、counter/Graph lifetime、确定 proposal 的采样数学、计时边界，以及 stop/cancel 和上传错误的静态风险。所有这些结论都没有被写成本项目新的 PASS 或性能承诺。

### 22.9 本版新增来源：项目增量与 Quasar

本版继续保留 [L01]—[L17]、[E01]—[E31] 等历史来源；当前状态由以下固定来源覆盖。新引用 [Qxx] 为 Quasar/其上游和必要硬件资料，[Ixx] 为 Infernix。每个代码链接固定 commit；PR 状态/作者描述属于读取截点信息，不作为已合并能力或本机 PASS。

| 来源组 | 引用 | 证明范围 |
|---|---|---|
| v228 台账与变更记录 | [L18] · [L19] · [L24] | 当前状态、采用规则、原前置 |
| 14c 正式结果 | [L20] · [L21] | 62 条运行与正式收益 |
| 14d 冻结合同 | [L22] · [L23] · [L25] | 门禁、运行清单、检查器测试存在 |
| 540 引擎增量 | [E32]—[E38] | opt-in 算术、分派、scratch、MemoryPlan 未变 |
| Quasar 依赖/装配 | [Q01]—[Q07]、[Q11]、[Q46]—[Q47] | 基底、patch、有效入口与测试范围 |
| Quasar CUDA/HC/QSA/GDN/Graph | [Q08]—[Q27] | 具体算术、硬件和资源限制 |
| Quasar host/cache/startup | [Q28]—[Q30] | 多平面格式、offload、加载生命周期 |
| Quasar speculation/服务/benchmark | [Q31]—[Q45] | 宽度、Q/P、组合拒绝、计时与验证边界 |
| 硬件与授权 | [Q48]—[Q52] | PDL/ISA 官方资料与仓库许可 |

### 22.10 本版新增来源：Infernix 与事实使用规则

| 来源组 | 引用 | 证明范围 |
|---|---|---|
| Engine/资源体系 | [I01]—[I04]、[I20] | 硬件入口、职责与资源所有权 |
| prefix/state/persist | [I05]—[I12]、[I15]—[I22] | 完整状态、frontier、source、tap、恢复和持久化 |
| 成本模型 | [I13]—[I14]、[I29]—[I30] | 排序与准入分离，实际策略统计来源 |
| Loop / adapter | [I23]—[I27]、[I40]—[I48] | 有限能力域、数学、visit、非零 site、PromptSplit |
| 采样/默认与测试 | [I28]—[I34]、[I49]—[I50]、[I57]—[I61] | P/Q、RNG、fast-path 与 reproducible、skip 边界 |
| 资源/Graph/codec | [I35]—[I39]、[I62]—[I71] | layout dry-run、capture、数值和格式合同 |
| benchmark/replay | [I51]—[I56] | 实际计时、实验控制与任务能力边界 |

对重要结论采用以下证据次序：

1. 当前项目的固定台账与正式回执决定执行状态及采用门。
2. 固定源码的实际入口/selector 优先于外部 README 的宽泛默认描述；矛盾本身注明，不能择有利文字。
3. 作者测量保留模型、设备、资产、时间和负载，不能换成我方收益承诺。
4. 静态风险、数学反例和未来设计分别标注；没有执行测试不写“已复现”。
5. 新建议写入既有章节与工作卡，均以原计划窗口、原前置及对应正式合同为实施依据。

本版交付的是一份可继续维护的完整优化方案；没有实施其中的新 kernel、缓存、服务、训练或 GPU 实验，也没有修改引擎、正式台账和默认配置。

[L01]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/CHANGELOG.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/README.md
[L04]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_pw05_20261206/pw05.json
[L05]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_r02b_20261206/r02b.json
[L06]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_p00_20261206/ledger.md
[L07]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/research/20261206/dmtp-review.md
[L08]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/AGENTS.md
[L09]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_pw04_20261206/pw04.json
[L10]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_13m_20261206/q13m.json
[L11]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/q4_14a_check.py
[L12]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/research/20261206/dmtp-draft-spec.md
[L13]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/q4_14a_queue.sh
[E01]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/model/src/qwen4/session.rs
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/model/src/qwen4/plan.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/model/src/qwen4/memory.rs
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/kvcache/src/lib.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/obs/src/lib.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/gpu/src/graph.rs
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/api/src/engine.rs
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/runtime/src/lib.rs
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/sched/src/lib.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/model/src/qwen4/loop_ref.rs
[E11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/kernels-src/build.rs
[E12]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/ci/check_fatbin.sh
[E13]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/Cargo.toml
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/rust-toolchain.toml
[E15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/mem/src/arbiter.rs
[E16]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/cli/src/main.rs
[E17]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/loader/src/safetensors_set.rs
[E20]: https://github.com/lkyprogramer/inkling-4090-engine/pull/2
[E21]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/.github/workflows/ci.yml
[E22]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/model/src/qwen4/draft.rs
[E23]: https://github.com/lkyprogramer/inkling-4090-engine/commit/b2af17071102e6aba862d6109e48124925393304
[E24]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/kernels-src/cu/qwen4.cu
[P01]: https://chatgpt.com/library?file_id=libfile_fde3_f-04318436821c8191a2f1792c2b26664c_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[P02]: https://chatgpt.com/library?file_id=libfile_fde3_f-f039e2e0a2c48191a3960b11242dc80e_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[P03]: https://chatgpt.com/library?file_id=libfile_fde3_f-3199afe8ac70819191472dd2b8539f5c_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[P04]: https://chatgpt.com/library?file_id=libfile_fde3_f-48568b72d50081918280390971611c9a_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[W01]: https://ss.ekzhang.com/p/inference-routing
[W02]: https://vllm.ai/blog/2026-11-23-skip-the-dram-tier
[W03]: https://www.lmsys.org/blog/2026-12-02-paged-experts
[W04]: https://arxiv.org/abs/2411.17103
[W05]: https://arxiv.org/html/2609.21079v1
[W06]: https://docs.nvidia.com/deeplearning/transformer-engine/support_matrix.html
[W07]: https://docs.vllm.ai/en/latest/features/automatic_prefix_caching/
[W08]: https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B

[L14]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_14a_20261206/q14a.json
[L15]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_14b_20261206/q14b.json
[L16]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/tools/q4/q4_14c_check.py
[L17]: https://github.com/lkyprogramer/CodexGame/blob/431252642b15f93e0c278e31837f72ee6db86328/docs/inkling-4090-lab-v3.0/STRATEGY.md
[E25]: https://github.com/lkyprogramer/inkling-4090-engine/commit/f0aa87cf42a9a70d9f383d7c1eed25571e577e3a
[E26]: https://github.com/lkyprogramer/inkling-4090-engine/commit/daa294e45b8816b88498872dcf9d858de5add12e
[E27]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/api/src/chat.rs
[E28]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/model/src/request_log.rs
[E29]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/api/src/lib.rs
[E30]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/gpu/src/lib.rs
[D01]: https://yuro-py.github.io/distributed-inference/blog/dynamo-architecture.pdf
[D02]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/concepts/system-architecture/architecture.md
[D03]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/modular-components/router/router-design.md
[D04]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/concepts/observability-architecture.md
[D05]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/concepts/fault-tolerance/request-cancellation-architecture.md
[D06]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/concepts/fault-tolerance/admission-control-architecture.md
[D07]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/concepts/fault-tolerance/graceful-shutdown-architecture.md
[D08]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/modular-components/planner/planner-guide.md
[D09]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/modular-components/router/topology-aware-kv-transfer.md
[D10]: https://github.com/ai-dynamo/nixl/blob/e72c52c78478d2e1ca9e9c57b872114e113ad767/src/api/cpp/nixl.h
[D10b]: https://github.com/ai-dynamo/nixl/blob/e72c52c78478d2e1ca9e9c57b872114e113ad767/docs/BackendGuide.md
[D11]: https://github.com/ai-dynamo/dynamo/releases/tag/v1.7.0
[D12]: https://github.com/ai-dynamo/dynamo/releases/tag/v1.7.1
[D13]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/modular-components/router/kv-event-replay-comparison.md
[D14]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/lib/llm/src/kv_router/prefill_router/admission.rs
[D14b]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/lib/llm/src/kv_router/prefill_router/handoff.rs
[D15]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/components/src/dynamo/sglang/request_handlers/llm/prefill_handler.py
[D16]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/lib/runtime/src/distributed.rs
[D17]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/lib/router-plugins/builtin/src/default/scorer.rs
[D18]: https://github.com/ai-dynamo/dynamo/blob/c3420db28514c60335e7bb1dc514f084bf2c51c3/docs/fern/pages/developer-guide/knowledge-base/modular-components/router/standalone-selection.md
[D19]: https://github.com/ai-dynamo/nixl/blob/11772f2bd85263d233a4ef475382ae2339af461f/src/api/cpp/nixl.h

[E31]: https://github.com/lkyprogramer/inkling-4090-engine/blob/daa294e45b8816b88498872dcf9d858de5add12e/crates/kernels-src/cu/gemv.cu
[C01]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/README.md
[C02]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/docs/model-benchmarks.md
[C03]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/docs/qwen4-35b-accuracy.md
[C04]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/build.rs
[C05]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/Cargo.toml
[C06]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/q4_hc_epi.rs
[C07]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/q4_gdn.rs
[C08]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/qmv.rs
[C09]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/qmat.rs
[C10]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/q4_attn.rs
[C11]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/q4_attention.rs
[C12]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/block.rs
[C13]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/spec.rs
[C14]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/pass.rs
[C15]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/arena.rs
[C16]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/dflash/session.rs
[C17]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-sched/src/alloc.rs
[C18]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-sched/src/sched.rs
[C19]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-sched/src/tree.rs
[C20]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-sched/src/tree/evict.rs
[C21]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/paged_exp.rs
[C22]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/paged.rs
[C23]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-engine/src/sampler.rs
[C24]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-engine/src/session.rs
[C25]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-server/src/sched_q4.rs
[C26]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-server/src/dflash_q4.rs
[C27]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-server/src/generate.rs
[C28]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-server/src/limits.rs
[C29]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-chat/src/qwen4.rs
[C30]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-chat/src/parser.rs
[C31]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-chat/tests/qwen4_35b_fixtures.rs
[C32]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-server/tests/http.rs
[C33]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/tools/convert_qwen4_nvfp4_gguf.py
[C34]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/tools/convert_dflash2_gguf.py
[C35]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gguf/src/integrity.rs
[C36]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/docs/launch-census.md
[C37]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/docs/kernel-optimisation.md
[C38]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/bench/agentbench.py
[C39]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-server/Cargo.toml
[C40]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/NOTICE
[C41]: https://docs.nvidia.com/cuda/ada-compatibility-guide/index.html
[C42]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/tests/qwen4_dflash.rs
[C43]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-sched/src/fake.rs
[C44]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-sched/tests/equivalence.rs
[C45]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/tests/require_gpu.rs
[C46]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/tests/resources.rs
[C47]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/ink_glue.rs
[C48]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/kernels/q4_gdn_fused.ptx
[C49]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/tests/q4_gdn_bits.rs
[C50]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-chat/src/request.rs
[C51]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-chat/src/format.rs
[C52]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-chat/tests/parser.rs
[C53]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/bench/throughput.py
[C54]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-api/src/lib.rs
[C55]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/dflash/mod.rs
[C56]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/qmat/arith.rs
[C57]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/q4_glue.rs
[C58]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/qnames.rs
[C59]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/kernels/q_mv.inc
[C60]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/replay.rs
[C61]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/src/nv/graph.rs
[C62]: https://docs.nvidia.com/cuda/archive/12.0.1/parallel-thread-execution/index.html
[C63]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/weights.rs
[C64]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/LICENSE
[C65]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/tests/q4_hc_epi.rs
[C66]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-model/src/qwen4/batch/memory.rs
[C67]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gguf/src/nvfp4.rs
[C68]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/kernels/fp4_mv.inc
[C69]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/crates/decodrs-gpu/kernels/q4_attn_tc.ptx
[C70]: https://github.com/lingster/decodrs/blob/4606b8310fb4013035fc9767050d6e68d9fe1b99/docs/serving-engines-compared.md

[Q01]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/README.md
[Q02]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/docker/Dockerfile
[Q03]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/pyproject.toml
[Q04]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/runtime/hardware.py
[Q05]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/docs/PORTING_MATRIX.md
[Q06]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/.github/workflows/ci.yml
[Q07]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/tests/test_quasar_repo.py
[Q08]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/runtime/moe.py
[Q09]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/csrc/qf_moe.cu
[Q10]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/csrc/qf_moe_tc.cu
[Q11]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/csrc/build.py
[Q12]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/sm120_online_fp8.py
[Q13]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0005-quasar-sm120-online-fp8-wide-verify.patch
[Q14]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/hc_mix2_triton.py
[Q15]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/hc_mix_prefill.py
[Q16]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0013-quasar-fp8-hc-boundary-fusion.patch
[Q17]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/nvfp4_kv.py
[Q18]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/qsa_fp4_sparse_decode.py
[Q19]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0009-quasar-sm120-inplace-qsa-decode.patch
[Q20]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0014-quasar-sm120-sparse-prefill-router.patch
[Q21]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/csrc/mc_topk.cuh
[Q22]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/mc_topk.py
[Q23]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0010-quasar-gdn-prefill-ple-fix.patch
[Q24]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0011-quasar-gdn-verify-wave.patch
[Q25]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/w8a16_gemv.py
[Q26]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/_pdl.py
[Q27]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/runtime/qfuse/linear.py
[Q28]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0015-quasar-vram-reclaim-embed-offload-fi-workspace.patch
[Q29]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0017-quasar-hicache-nvfp4-kv-host.patch
[Q30]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0018-quasar-fast-startup-warmup.patch
[Q31]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0019-quasar-dflash-adaptive-verify.patch
[Q32]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0020-quasar-dmtp-speculative.patch
[Q33]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/runtime/cli.py
[Q34]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/runtime/bench.py
[Q35]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/scripts/verify-quasar.py
[Q36]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/block_verify.py
[Q37]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/kernels/fused_draft_sample.py
[Q38]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0007-quasar-dflash2-frspec.patch
[Q39]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0012-quasar-dflash-aux-graph-grammar-flush.patch
[Q40]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/patches/sglang/0016-quasar-qsa-mtp-draft-extend-opts.patch
[I01]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/README.md
[I02]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/engine/engine.cpp
[I03]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/docs/maintainer/engine-architecture.md
[I04]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/docs/maintainer/resource-scheduling-and-context-cache.md
[I05]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefix/state_image.h
[I06]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefix/state_image.cpp
[I07]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefix/prefix_program.cpp
[I08]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefix/prefix_cache.h
[I09]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefix/prefix_cache.cpp
[I10]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefix/persist.cpp
[I11]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/persist_file.cpp
[I12]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/persist_file.h
[I13]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/cost.h
[I14]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/engine/context_cache/online_cost.h
[I15]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/source_policy.h
[I16]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/source_policy.cpp
[I17]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/tap_planner.h
[I18]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/tap_planner.cpp
[I19]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/prefix_holds.h
[I20]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/engine/context_cache/hybrid_resource_manager.h
[I21]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/prefix_cache/ssd_write_budget.cpp
[I22]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/models/qwen4_exp/test_prefix_state_image.cpp
[I23]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/docs/looped-qwen.md
[I24]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/loop.cpp
[I25]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/loop.h
[I26]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/models/qwen4_exp/test_loop_adapter.cpp
[I27]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/execution/forward.cpp
[I28]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/docs/qwen4-35b-a3b.md
[I29]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/speculative/draft_length.h
[I30]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/program_impl.h
[I31]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/candidate_selector/bf16/candidate_selector_path.cu
[I32]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/models/qwen4_exp/test_speculative_sampling_real.cpp
[I33]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/docs/quality.md
[I34]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/model-cards/Qwen4-35B-A3B-NVFP4-Dense8-Infernix/README.md
[I35]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/core/decode_graph.h
[I36]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/graph_set.cpp
[I37]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/kv_cache/bf16p_codec.cuh
[I38]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/core/paged_kv_storage.h
[I39]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/kv_cache/append/nvfp4_kernel.cuh
[I40]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/engine/model_instance.cpp
[I41]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/runtime/engine/qwen4_exp_instance.cpp
[I42]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/execution/parameters.cpp
[I43]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/include/infernix/ops/loop.h
[I44]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/load.cpp
[I45]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/ops/test_loop.cpp
[I46]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/prefill_walk.cpp
[I47]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/score.cpp
[I48]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/config.h
[I49]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/fast_paths.cpp
[I50]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/models/qwen4_exp/tests.cmake
[I51]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/bench/inference/infernix_bench.cpp
[I52]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/bench/inference/infernix_bench_support.cpp
[I53]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tools/bench/abba.py
[I54]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/bench/agentic_ab/README.md
[I55]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/bench/agentic_ab/analyze.py
[I56]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/bench/agentic_ab/runner.py
[I57]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/kernel/speculative_round.cuh
[I58]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/launcher/speculative_couple_drafts.cu
[I59]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/models/qwen4_exp/program/dflash2_program.cpp
[I60]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/docs/maintainer/dflash.md
[I61]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/product/speculative_options.h
[I62]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/core/layout.h
[I63]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/qsa/qsa.cu
[I64]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/common/canonical_math.h
[I65]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/ops/test_qsa_select.cu
[I66]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/ops/test_qsa.cpp
[I67]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/ops/test_kv_cache_bf16p.cpp
[I68]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/tests/test_decode_graph.cpp
[I69]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/kv_cache/nvfp4_group16_codec.cuh
[I70]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/common/score_id_order.cuh
[I71]: https://github.com/Wallawalla47/Infernix/blob/ec64030886d223e953c2d341a74235d3805271d0/src/ops/qsa/qsa_select.cu
[Q41]: https://github.com/sgl-project/sglang/blob/3f85a4d36a7c8ba06847b25a3ed042e4479e9699/python/sglang/srt/speculative/dflash_worker_v2.py
[Q42]: https://github.com/sgl-project/sglang/blob/62bb021a3b5d3770c26714578574c942d29dd0a4/test/registered/unit/spec/test_dflash_adaptive_verify.py
[Q43]: https://github.com/sgl-project/sglang/pull/55442
[Q44]: https://github.com/sgl-project/sglang/pull/55468
[Q45]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/docs/BENCHMARKS.md
[Q46]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/quasar/runtime/boot/sitecustomize.py
[Q47]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/docs/ARCHITECTURE.md
[Q48]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html
[Q49]: https://docs.nvidia.com/cutlass/latest/media/docs/pythonDSL/cute_dsl_api/cute_nvgpu_warp.html
[Q50]: https://docs.nvidia.com/cutlass/4.8.0/media/docs/pythonDSL/cute_dsl_api/cute_nvgpu_tcgen05.html
[Q51]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/LICENSE
[Q52]: https://github.com/Lesilva/quasar/blob/d48a36b6f713c8df7323cf09805e6561825546ab/NOTICE
[L18]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L19]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/CHANGELOG.md
[L20]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_14c_20261206/q14c.json
[L21]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_14c_20261206/STATUS
[L22]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/tools/q4/q4_14d_check.py
[L23]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/tools/q4/q4_14d_queue.sh
[L24]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/README.md
[L25]: https://github.com/lkyprogramer/CodexGame/blob/6a61908a406e67d8e76e03259c744a1bf8ec8502/docs/inkling-4090-lab-v3.0/tests/test_q4_14d_check.py
[E32]: https://github.com/lkyprogramer/inkling-4090-engine/commit/540838b51ddc4e471d352ecb7a9392ea9222e174
[E33]: https://github.com/lkyprogramer/inkling-4090-engine/blob/540838b51ddc4e471d352ecb7a9392ea9222e174/crates/model/src/qwen4/session.rs
[E34]: https://github.com/lkyprogramer/inkling-4090-engine/blob/540838b51ddc4e471d352ecb7a9392ea9222e174/crates/kernels/src/ops.rs
[E35]: https://github.com/lkyprogramer/inkling-4090-engine/blob/540838b51ddc4e471d352ecb7a9392ea9222e174/crates/cli/src/main.rs
[E36]: https://github.com/lkyprogramer/inkling-4090-engine/blob/540838b51ddc4e471d352ecb7a9392ea9222e174/crates/kernels-src/cu/gemv.cu
[E37]: https://github.com/lkyprogramer/inkling-4090-engine/blob/540838b51ddc4e471d352ecb7a9392ea9222e174/crates/model/src/qwen4/memory.rs
[E38]: https://github.com/lkyprogramer/inkling-4090-engine/blob/540838b51ddc4e471d352ecb7a9392ea9222e174/crates/testing/src/selftest.rs
