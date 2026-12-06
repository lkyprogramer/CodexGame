# Qwen4／Looped-Qwen4：RTX 4090 原生指令、内核与验证基础探索方案

**版本：** v1.0  
**日期：** 2026-12-06，Asia/Shanghai  
**适用工程：** lkyprogramer/inkling-4090-engine，Astral Rust＋CUDA，单张 RTX 4090 24 GB、64 GB 主存。  
**文档性质：** 独立后续探索方案；补充既有 Qwen4 接入、Looped-Qwen4 和 kern／Lean 方案。  
**当前审计截点：** Lab v3.0.195；CodexGame:4090-report @ 2dadbff4a9aef161b13da1afcdf350c0fce65d24；引擎 main @ 2231cb1a2d38bac0dd187bf34268f11dc9258e96；q4-m0 @ 34027b223578d4ead76ed6d2e6813b345c6a7d00。  
**本轮完成范围：** 读取当前源码、台账、既有方案、部分原始回执及六个外部项目的关键实现；未登录 4090 现场，未运行 GPU 实验，未修改引擎、正式台账、队列、服务、驱动或模型资产。

> **决策：在现有 CUDA／PTX 执行链上增加“真实编译产物审计、内核合同、指令证据和分层验证”，先用它改进一个有实测依据的热点。SM89 直接 SASS 改写作为条件触发的实验，不成为 Qwen4 M1、DFlash2 或固定深度 Loop 的前置。**

这一轮的重点不是再搭一个通用编译器。你的项目已经有真实执行计划、类型化 CUDA launcher、SASS 静态门、微基准、数值对照、回执和局部 Lean 证据。应把这些连起来，降低下一次底层优化的判断成本；只有收益确实需要时，才继续向机器指令生成和调度推进。

## 阅读导航

- 第 1—3 章：当前真实状态、代码接入点、已有计划的约束。
- 第 4—6 章：Cubit 与相关项目的核查结果，以及哪些先前判断需要修正。
- 第 7—9 章：增量架构、合同与产物审计。
- 第 10—12 章：热点选择、SM89 微测、受限机器码实验。
- 第 13—15 章：正确性、形式验证、性能和质量验收。
- 第 16—18 章：任务分解、非干扰排期、预算及停止规则。
- 第 19—20 章：长期扩展边界、交付和采用规则。
- 附录 A—F：可复用合同样例、检查表、旧计划映射、来源与执行摘要。

### 证据和状态的约定

**[源码事实]** 表示本轮实际读到的实现；**[台账／已有回执]** 表示仓库保存的历史运行结论；**[上游报告]** 表示外部作者发布、未在本机复验的结果；**[设计]** 表示本方案提出的接口、实验或阈值；**[推算]** 表示有明确前提的估计。

源码存在、编译成功、测试定义存在、历史测试通过、当前候选通过，是五种不同的状态。本文不把它们合并成一个 PASS。

正式状态继续只由 Lab 的 docs/07_tasks.md 维护。本方案的 **NISA-00～NISA-18 是待映射工作包，不是第二份执行队列**，也不代表已经批准占用 GPU。状态仍使用现有 NOT_RUN／RUNNING／PASS／FAIL／BLOCKED／NO_BENEFIT／DEFERRED；NO_FIT 等既有结果标签原样保留在结果字段。[L01] [L03]

---

## 1. 当前工程的真实起点

### 1.1 三类版本必须分别记录

| 对象 | 本轮固定身份 | 含义 |
|---|---|---|
| 实际引擎 GitHub main | 2231cb1a2d38bac0dd187bf34268f11dc9258e96 | K22-A3 合入后的 Inkling 主分支；Lab v3.0.186 记录主机树已快进到这一版本 |
| Qwen4 工作分支 q4-m0 | 34027b223578d4ead76ed6d2e6813b345c6a7d00 | 包含 P0 Session、launch-invariant GEMV、visit executor、DFlash2 CPU 夹具 |
| Lab／计划／回执仓库 | CodexGame:4090-report @ 2dadbff4a9aef161b13da1afcdf350c0fce65d24，v3.0.195 | 当前 Inkling Lab 仍在此仓库；其中的历史 Strata/NInfer 目录不能当作当前引擎 |
| 历史指定实验基线 | 23b9c11757ab7dd3e213a7dc0aa132608d764f7d，现存 k22n2c-main | K22-N2c 默认 FP16 分段累加开关对应的历史身份；不能覆盖其后 main 的事实，也不能用新 main 偷换旧回执 |
| Q4 launch 不变性修复基线 | 129614c75cbf968f14ce0ce6494a3349daf8e81d | Q4-10a 重跑和后续 F01 对照的 B0 |
| F01 冻结候选 | 230f5adc4150d1ee781b48382110f71624ebd635 | visit executor 的专门 GPU 回归对象；不能自动改成较新的 q4-m0 HEAD |

GitHub 对 main 与 q4-m0 的比较显示两者已分叉。Q4-10c 已有专门的合并树回归合同，因此新研究不应假定工作分支就是当前主二进制。执行时必须使用完整 commit、tree ID、binary SHA256；本文展示的二进制摘要前缀只用于定位。[L01] [L02] [E01] [E16]

本轮没有读取现场进程、显存占用或未推送修改。这里的“当前”是上述固定仓库快照，不是实时 GPU 状态。

### 1.2 相比 12 月 5 日旧方案，哪些已经推进

| 项目 | v3.0.195 可确认的状态 | 本方案如何处理 |
|---|---|---|
| Q4-08／09／09b | 核心 GPU 实现和数值／稀疏选择对照 PASS | 继承现有证据，不重建基础 reference |
| Q4-10a | 首轮 FAIL，修复后 PASS；kept 比较器漏洞修复后又做了离线复核 | 把已有 chunk 不变性作为优化必须保护的资产 |
| Q4-10 整体 | 仍 RUNNING；10b 长文和 10c Inkling 回归尚无本快照的完成结案 | 不宣称 M1 已完全收口 |
| LQ-F01 | 代码和 CPU／构建检查完成；GPU 逐位回归排在 queue 2026-12-05f | 不再安排“首次实现 visit executor”；等待已有合同结案 |
| LQ-F02／Q4-12 | 设备 StateTxn 仍待接线 | 不因为 CPU StateTxn 已存在就宣称 GPU rollback 已完成 |
| LQ-F03 | 身份、回执、visit 账本的增量工作 NOT_RUN | 新 artifact 证据归入此线 |
| LQ-F04 | KernelContract NOT_RUN，首批三项已有明确证据来源 | 新机器码合同扩充此线，不另造同名体系 |
| Q4-11 | CPU reference 与 SpecForge 夹具第 1b 步 PASS，41 个 Qwen4 单测通过 | 下一步仍是 5 路 tap A/B，随后 GPU 和 verify |
| GPU Tap | plan 已有两种 TapStyle；当前 Session 尚无完整 5 路实际导出链 | 不能因枚举存在就认为 tap 已落地 |
| P1／P2 | 有预算和白名单设计，当前 Q4 Session 仍是 P0 | 不把规划中的 fast path 当作当前性能基线 |
| LQ-R00 | 公开 sidecar 资产检查部分 PASS；数学参考尚未完成 | 固定 T 循环仍按原计划推进 |
| LQ-R01／R02／R03 | 固定 T、保真和能力验证尚未完成 | SASS 支线不阻塞它们 |
| Q4-LN | NOT_RUN | 新证明义务合入既有离散不变量任务 |
| T63-A | 已有 CPU 配方、清单、回执、离线复算与负控 | 扩展配方，避免新建研究控制台 |

以上状态来自任务条目后部的最新记录，并与 CHANGELOG、Session、plan、StateTxn 和原始 kept 回执交叉核对。表格前部旧文字中残留的“尚未编译”“等待批准”等，不覆盖 v3.0.195 已完成记录。[L01] [L02] [L07] [E01] [E02] [E06]

### 1.3 必须保留的当前执行顺序

当前已冻结的 queue 2026-12-05e 等待 05d 的指定结果，通过后先做 Q4-10c，再做 Q4-10b；queue 05f 的 F01 回归排在 e 后面，驱动守护触发时也停止。随后 M2 的 Q4-11～14 和 LQ 固定深度工作按原台账串行交替。[L01]

本方案只增加三个接续点：

1. **现在即可准备：** 控制机上的源码研究、合同设计、已有证据复算、已归档 cubin 的只读审计。
2. **合格基线及窗口明确后：** 一个热点的 profile 和 CUDA／PTX 候选实验。
3. **取得额外证据后：** 小范围 SM89 机器码实验和后续 Loop／spec 重新资格验证。

完成 SASS、完整 ISA 数据库、自动寄存器分配，都不是上述原计划继续执行的条件。

---

## 2. 源码审计：应该接在哪里

### 2.1 已有执行链

当前链路是 CUDA C++ 源码经 nvcc 生成每个文件一个 fatbin，Rust 构建代码把它们嵌入二进制。KernelRegistry 调用现有 Module::load，通过 cuModuleLoadData 加载，随后由 typed launcher 传入参数并提交到既有 stream。[E03] [E04] [E05]

```mermaid
flowchart TD
    A["模型合同与 ExecutionPlan"] --> B["Qwen4 Session：visit 与 state slot"]
    B --> C["类型化 kernel launcher"]
    C --> D["KernelRegistry 与 Module"]
    D --> E["已固定的 CUDA fatbin／cubin"]
    E --> F["SM89 GPU"]
    G["构建与产物审计"] --> E
    H["现有数值、状态和性能验证"] --> B
    G --> I["RunReceipt 附件"]
    H --> I
```

新增研究主要落在图右侧的产物审计与证据附件；只有某个候选完成独立验收，才触及中间的 dispatch。模型的 ExecutionPlan 继续决定模型语义，机器指令 IR 只描述某一个 kernel 内部实现。

### 2.2 已存在的资产与增量落点

| 当前文件／模块 | 实际已有能力 | 本方案的增量 |
|---|---|---|
| crates/kernels-src/build.rs | nvcc、架构目标、编译宏、fatbin 嵌入；无 nvcc 时允许 host-only 空列表 | 保存 compiler/ptxas 完整身份、构建参数和每个产物 hash；审计明确区分 host-only 与 GPU build |
| ci/check_fatbin.sh | 逐架构检查 ELF、SASS、symbol 和 opcode；独立构建目录 | 增加资源、ABI、覆盖范围及与实际运行二进制的绑定 |
| ci/sass_expectations.txt | 已有 SM89 IDP、IMMA、SHFL、F2FP 等断言 | 按真实 Q4 选路新增断言，不能只检验一个未执行的 symbol |
| crates/core/src/arch.rs | Sm89→F80，原生 FP4 路径为 None | 保留设备能力判断，另加候选产物支持域 |
| crates/kernels/src/lib.rs | KernelRegistry、按 module/symbol 查函数 | 后期受限候选选择；首期只导出身份 |
| crates/gpu/src/lib.rs | Module／Function／Context／Stream、CUDA Driver API；Function 用 Arc 保持 Module | 沿用现有所有权，不导入外部自建 context/default-stream runner |
| crates/kernels/src/ops.rs | Gemv 与 launch_invariant 等已有分派 | 将 shape／precision／实现身份显式进入合同和运行证据 |
| crates/model/src/qwen4/session.rs | 当前 P0、visit executor、各类状态和 scratch | 记录真实 visit／算子／symbol 映射；候选不得绕过状态和 tap 语义 |
| crates/model/src/qwen4/plan.rs | visit、weight layer、state slot、stage、tap 及 check | 复用；不再创建第二套模型执行 IR |
| crates/kvcache/src/lib.rs | CPU StateLayout／StateTxn，明确不操作设备内存 | 设备实现仍归 Q4-12／F02，机器码研究只声明 read/write effects |
| crates/obs/src/lib.rs | astral.run_receipt.v1、身份及有效性检查 | 首期增加外置 kernel 附件，后期兼容升级 schema |
| crates/testing/src/kbench.rs | events 微基准、NVFP4 参考和 nibble 错位负控、交替测量 | 增加 Q4 ModelOpt 实际格式夹具与候选比较 |
| Lab tools/t63 | manifest、负控、hash、离线复算 | 增加 native-kernel 配方，无第二份权威队列 |

依据：[E01]—[E12] [L06]。

### 2.3 一个会直接改变选题的重要事实：Q4 P0 不是 Inkling K25 路径

当前 Qwen4 P0 的普通矩阵由 Session::mm 调用 Gemv::launch_ids。MoE gate/up、down 也沿 launch_ids → raw → 对应类型的普通 GEMV 函数执行。当前 Q4 路径没有因为用了 NVFP4 权重就自动进入 K25 的 launch_items1 或 Inkling 的 IMMA prefill 路线。[E01] [E08]

因此：

- **不能把“工程里有 IMMA symbol”写成“当前 Q4 已用 Tensor Core 做专家矩阵”。**
- **不能把 K25 的既有微基准结果直接当作 Q4 的结果。**
- P0 激活与累加为 FP32；权重专家为 ModelOpt NVFP4，其余主要矩阵 BF16；QSA KV 为 FP16，indexer 部分状态 FP32。
- 原计划中 W4A16 的路线名称、P1/P2 目标，以及当前 P0 的具体计算精度必须分开记录。
- FP4 存储、反量化值、计算指令和累加精度是不同字段。

未来引入原有 items／MMA 路径，首先是新的实现／数值资格问题，再谈其性能价值。

### 2.4 审计工具通过，不等于真实请求用了被审计的产物

check_fatbin.sh 会重新编译一个独立产物，它证明的是那个构建的架构和指令断言。生产二进制若由另一组编译宏或工具链产生，不能自动继承这个结果。

新链路应建立：

**engine commit／dirty diff → build 参数 → binary hash → 内嵌 fatbin hash → sm_89 cubin hash → symbol → 本次 launch 命中 → 对应验证回执。**

源码中 build.rs 默认目标为 80，正式 SM89 实验必须明确记录 ASTRAL_CUDA_ARCHS=89；不能因机器是 4090 就假定构建里一定有 SM89。纯 CPU 构建成功也不等于存在 GPU kernel。[E03] [E09]

---

## 3. 必须继承的既有成果和否决记录

### 3.1 Q4-10a 是本次底层探索最重要的现实教训

[台账／已有回执] 同一 6,144-token 输入，在旧 P0 上仅把 launch 长度从 128 改成 1，第 39 层 QSA kept 集合相同率就降到 **34.7%**。诊断定位到 F32／BF16 小矩阵在 n×slots<2048 时换成另一种归约 kernel；早期约 10⁻⁷ 量级差异经 MoE 路由和 GDN 递推放大。[L01] [E08]

修复后，Qwen4 显式启用 launch_invariant。1、128、171、1000、1026 五种 launch 长度的第 3／39 层输入、输出和 kept 全部一致；本轮读取的 q410a_kept_recheck.json 进一步记录了：

- 每个文件的 kept 合法；
- 八组候选对照的 kept 相同率为 1；
- 每个相关序列有 4,093 个 token 实际发生丢块；
- 五次运行退出码均为 0；
- 输入／输出的历史 SHA256 对照一致。[L07]

这是已有回执，不是本轮新跑 GPU 的结果。它意味着同一精度档下的调度优化必须保护 chunk 不变性；不能只拿“平均误差很小”放行。

### 3.2 已有验证器缺陷不能再次出现

Q4-10a／09b 的旧比较器曾把缺 kept 文件、空集合或非法块号漏成 PASS；v3.0.193 已修复，并对保留证据重算。[L01] [L02]

新的二进制／调度比较器必须把下列情况作为独立负控：

- 基线缺失、候选缺失、全空输出；
- 数值全零但实际应有输出；
- 负控未运行或未失败；
- 指令解析跳过未知项后仍报告 100%；
- 工具只输出 warning、进程却退出 0；
- 统计字段缺失时给默认 true；
- 使用同名旧文件或同名 kernel 但内容 hash 已变；
- 候选没有实际被 dispatch 命中。

“验证器真的能拒绝错误”与“候选通过”同样重要。

### 3.3 保留原有判定

| 已有工作 | 继承的结论 | 这次的约束 |
|---|---|---|
| K22-A3 | 已合入 main | 不能退回旧主线后把差异算成新优化收益 |
| K22-P | NO_BENEFIT | 分组本身不是收益证据 |
| K22-T | 更大 chunk 有局部速度收益，但 200K 超显存门，结果 NO_FIT | 不用大 workspace 换微基准数字后忽略容量 |
| K25 | NVFP4 one-row 已有采用记录 | 不再立“首次实现 one-row GEMV”；Q4 需单独验证格式和选路 |
| K20 | 局部布局及证明资产存在，性能方向 NO_BENEFIT | 证明成立不自动重开性能任务 |
| K18 旧 cp.async 方向 | 已有计算占比较高、单做搬运优化价值不足的分析 | 只有新 Q4 profile 支持才能重开相似机制 |
| T58 | LoopCD-Hidden 近似 R3 未过原门；A4 early exit HOLD | 不能改称“底层优化”绕过模型质量结案 |
| R17 | A1 的浅状态替代深状态 NO_GO | 共享权重不推出共享状态 |
| LPW07 | H1 CONFIRMED，但部署／保留能力仍有后续门 | 768 题确认集继续隔离，不用于选 kernel 或新模型校准 |
| Proofline／K20Layout／SM89 cp.async 正反例 | 已有局部证明及归档 | 不重复安排“首次跑通 Lean”，也不扩大其证明对象 |

来源：[L01] [L04] [P03] [P04]。新 kernel 证据只能证明相应实现，不能改写旧模型／算法的质量结论。

---

## 4. 外部项目核查：价值与可用性分开

### 4.1 固定版本和复用决策

| 项目 | 本轮冻结 commit | 真正有价值的部分 | RTX 4090 直接可用性／限制 |
|---|---|---|---|
| Cubit | f8d6288cca46e96dfa662f90efe66b2e995116d4 | ISA／IR 分层、冻结往返、hazard 报告、scoreboard 调度、证据化时序规则 | 当前只有 Blackwell 编码表；RA 更只支持 SM120；MIT |
| nvidia-sass-document／sass-dec | 7158a2639554d797f5efd5e9799f7ac2efd54ad2 | SM89 编码与 ABI、4090 标量微测方法、控制码分析 | 有 SM89 assembler；自动调度仅 SM120；本轮未找到明确许可证 |
| nv_isa_solver | 3640363b7d7f3ddd4a65b67502687d2d5f147d92 | 用 nvdisasm 推导编码规格、位域与 operand 结构 | 有 SM89 资料；不证明硬件时序；MIT |
| CuAssembler | 96a9f72baf00f40b9b299653fcef8d3e2b4a3d49 | 编译产物局部修改、控制码展示、ELF／roundtrip 处理 | 版本枚举认识 89，但预置编码表到 SM86，无现成完整 SM89 表；MIT |
| qwentin | 8a626374912fe1e24649403423c1120ff58d8522 | 投机 commit replay、图缓存、低比特 staging、重现实验脚本 | 主要 SM120／固定 Qwen3.6/3.8-27B；标准 nvcc／ptxas，非 Cubit 直接案例；MIT |
| vLLM-Moet | fc029b952b238a5ade5452b2acbda2a0fcaf3023 | Qwen4 SASS MoE 的形状专门化、预载、fallback、BF16 小矩阵、QSA KV 测试 | Qwen4 线是 SM120＋EXL3；不能直接换到 SM89／NVFP4；Apache-2.0 及依赖声明 |
| NVIDIA 官方工具 | 实施时冻结本机版本 | 实际 cubin 提取、SASS／资源／CFG、timeline、硬件指标、诊断 | 第一阶段主体；不为获得新版功能升级驱动 |

源码与文档来源：[C01]—[C09] [S01]—[S09] [Q01]—[Q05] [M01]—[M07] [N01]—[N05]。

### 4.2 对前一轮判断的四项修正

**第一，sass-dec 不是现成的 4090 自动调度工具链。** 其调度器在目标非 sm120 时直接拒绝；部分依赖知识、profile 和 simulator 也绑定 SM120。SM89 汇编、SM89 时序验证、SM89 自动调度不能混写。[S01] [S02]

**第二，不能默认它的代码和数据库可以直接并入工程。** 本轮固定树中没有发现 LICENSE／COPYING／NOTICE，仓库元数据也未给出许可。当前采取公开方法研究和独立实现；授权问题不阻塞官方工具路线。[S01]

**第三，qwentin 当前不是 Cubit 落地证明。** 架构文档明确由 inline PTX 配合标准 CUDA 编译链生成机器码。它可以证明“保留 nvcc／ptxas 也能做深入工程优化”，并提供状态与图管理参考。[Q01] [Q02]

**第四，不把性能宣传当成普遍收益。** Cubit 的特定 sparse-MLA 调度收益、vLLM-Moet 的 5090 联合优化，以及把 5090 限成 24GB 的实验，都不是这台 4090 上的测量。[C03] [M01] [Q05]

### 4.3 不再用项目规模替代成熟度

提交次数、star、测试文件数量不进入采用标准。对每项能力只问：

1. 固定什么源码与外部依赖；
2. 哪些输入与 ISA variant 被覆盖；
3. 是否能重建具体产物；
4. 是否在目标硬件运行；
5. 是否覆盖真实数值与状态边界；
6. 是否存在未解释的未知项；
7. 是否优于当前工程的合格基线。

---

## 5. Cubit 的底层机制：值得吸收什么

### 5.1 把六种知识拆开保存

Cubit 的实现区分指令编码表、operand、控制字、调度／时序、合法性报告和 ELF 容器。对你的工程，最值得借鉴的是这种分离。[C01] [C02]

[设计] 一个 SM89 规则条目应分别记录：

| 维度 | 要回答的问题 |
|---|---|
| Encoding | 这些 bit 如何编码 opcode、modifier、operand |
| Footprint | 真正读写哪些 GPR／UR／predicate／寄存器组及隐式资源 |
| Control flow | guarded write、分支、回边和重汇合怎样影响活跃值 |
| Timing | 在什么 operand／资源条件下，需要多少等待 |
| ABI／container | 参数偏移、资源、符号、元数据与 kernel 地址如何对应 |
| Evidence | 规则来自官方说明、反汇编观测、实卡测量还是保守推断 |

某条编码被 nvdisasm 接受，只能支持 Encoding 层；不能同时给 Timing 与硬件执行盖章。新规则默认为未知，不用 SM120 常数填空。

### 5.2 Scoreboard 优化的可迁移问题

Cubit 的 scoreboard 分享、长延迟操作保留和已耗尽等待分析，本质上是在避免“某个短依赖把本来可继续隐藏的长访存提前等完”。这种问题可能存在于权重解包、scale 加载、gather 与计算流水中。[C03]

但 SASS 的 wait mask、stall 字段只能提示候选，实际瓶颈必须通过硬件和时间线确认。以下推断均不成立：

- 看到较大 stall 字段，就认定 GPU 实际在该处浪费同样多周期；
- 看到 LDG 很多，就认定受显存带宽限制；
- 静态寄存器更少，就认定 occupancy 和端到端更好；
- scoreboard finding 更少，就认定数学或模型状态正确。

应记录关键依赖、硬件 stall／吞吐信息和当前形状，再决定是否需要更低层控制。

### 5.3 验证开关不等于失败即停止

当前 CUBIT_VERIFY／CUBIT_DEP_VERIFY 存在仅输出诊断、随后继续汇编的路径。legality-diff 对新增或更危险的 finding 做相对比较，但不是完整的绝对安全证明。[C04] [C05]

特别需要额外处理：

- 同样指令数不表示相同 opcode／operand 序列；
- baseline 自身可有未解释的 finding；
- flow、blind spot、未解析控制边并未都成为统一的硬拒绝项；
- calls／returns／间接跳转等仍有模型覆盖缺口；
- 未文档化 memory ordering、跨 CTA 协同和浮点语义不是该报告的保证对象。

[设计] 我们的准入器应输出覆盖率和拒绝原因；不只读取进程退出码。机器码改写范围内有未知 operand footprint 或未解析依赖边，即记 BLOCKED，不作乐观默认。

### 5.4 寄存器分配不是“越少越好”

Cubit 的 RA 是有约束的符号寄存器放置器，当前不做一般意义上的 split／spill，目标也仅 SM120。共享寄存器可能新增 WAR／晚读取等待；少几个编号未必跨过硬件资源分配粒度。[C06]

对本项目先做：

- 收集真实 register／local spill／shared／block 资源；
- 确认是否处于 occupancy 台阶；
- 观察减少 live range 是否引入额外指令或同步；
- 只在资源边界确实限制热点时研究重命名。

完整 SM89 RA 不应成为首轮目标；高层 CUDA／PTX 与编译器生成代码的局部改善通常更便宜。

### 5.5 Cubin 元数据是独立正确性层

模板重建不仅涉及 text。某些 .nv.info 记录保存指令位置或由编译器分析生成的信息。Cubit 文档明确：指令移动会影响这些记录，一般的旧地址→新地址完整翻译尚不能假定存在。[C07]

因此，第一阶段应保持 compiler-produced 容器；后续受限改写也要冻结：

- text 长度与指令地址；
- 参数顺序、大小、对齐和偏移；
- symbol／relocation／constant／shared sections；
- 寄存器、stack、local、shared 资源声明；
- 位置相关元数据及实际依赖的语义。

“等长”只减少部分风险；控制字、寄存器或 operand 修改仍可能破坏程序。

### 5.6 上游证据的正确使用

Cubit 报告了大规模指令往返与 cubin 重建；这是编码／重建覆盖的有价值证据，不能替代新 kernel 的数学、状态和硬件验证。README 与测试 pin 在部分统计上有漂移，本方案不把汇总数量当准入条件。[C01] [C09]

严格的 sm120-silicon 时序证据文件在本轮版本中，cells／resources／holds／witnesses 均为空，尚没有该严格 edition 自己可用于降低等待的完整证据条目；最近 probe 也属于指定 SM120 设备。可以借鉴“规则携带证据”的结构，不能据此声称 SM89 时序已知。[C08]

---

## 6. SM89 工具路线与真实推理案例

### 6.1 第一阶段以官方工具为主

使用本机兼容的 cuobjdump、nvdisasm、Nsight Systems／Compute，提取实际产物、资源、控制流和热点。新版文档提供的选项不一定存在于用户现有 CUDA 12.8 工具中，因此先保存 --version／--help 和能力探测结果。[N01] [N02]

[设计] 适配器能力可分为：

- basic_sass：可反汇编、保留原始编码；
- resources：可读取资源；
- symbols_and_abi：可读取参数及符号元数据；
- cfg_or_liveness：可输出受支持的控制流／活跃信息；
- json：可用结构化输出。

缺少 json 可以用经过夹具验证的文本 parser，不需要为此升级工具链。无法解释的字段保留原文和 UNKNOWN。

### 6.2 sass-dec：参考 SM89 经验，保留边界

其 SM89 arch 配置包含独立参数布局；作者标量实验在 RTX 4090／CUDA 12.8 上进行。但部分微测没有完整可追溯 probe，Tensor Core 文档与标量实测的证据等级不同。[S01] [S03] [S04]

它的普通依赖检查默认 warning；自动调度和更完整的调度 profile 并不因此支持 SM89。runner 默认 stream=0 并自行管理 context，与现有 Astral 的 stream 修复和所有权链不应混用。[S02] [S05] [S10] [S11]

ABI 的具体常数只是该工具所观察的版本事实，不写成永久规范。若做最小 patch，优先保留当前 nvcc 生成的参数、符号和资源信息。

### 6.3 nv_isa_solver：小范围补知识

MIT 项目，可用于对热点实际出现的指令形态做编码研究。它以 nvdisasm 为 oracle，默认目标和架构编码不是 SM89，缓存也需要按 target 和工具版本分开。[S06] [S07]

[设计] 不先 fuzz 全 ISA；只对当前热点必要的 form 做：

1. compiler-produced word 的解码核对；
2. operand／modifier 位域见证；
3. 严格 roundtrip；
4. 已知错误编码的离线拒绝；
5. 与原始字节的对应和未知项记录。

两个工具若都依赖同一 nvdisasm，不视为两份独立硬件证明。

### 6.4 CuAssembler：参考局部修改模式

它维护 cubin 容器和可扩展编码规则的设计值得阅读，但内置表并不构成完整 SM89 支持。架构枚举里有 89，与实际能正确重编码目标指令集不是同一能力。[S08] [S09]

本方案不安排“安装后直接用 SM86 表跑 4090”，也不为了第一例实验承担完整补表工程。

### 6.5 vLLM-Moet：借形状专门化，保留格式身份

Qwen4 专线把 SASS 作为局部算子后端，仍由 slot 构造、转换、gate/up、activation、down、gather 等多个 kernel 组成。初始化预载、按 T／shape 分派、BF16 小矩阵专门化和减少临时转换，都可以先在现有 CUDA 路线上学习。[M01] [M02]

但 EXL3→NVFP4 不是接口名改动：编码、scale、误差、重打包和数据依赖都不同。不能用 EXL3 的精度／速度对照给当前 ModelOpt NVFP4 直接背书。

构建脚本还依赖仓库外生成器；提交了 cubin 与 SHA256 不等于单仓可以完整重建。我们的采用门必须包含生成器、ISA 表、assembler 和输入 SASS 的完整身份。[M03]

### 6.6 qwentin：事务与 graph 的经验比汇编更相关

其 verify／commit replay、精确 staging 与压缩存储分离、图缓存 generation 等机制，适合映射到已有 Q4-12 与 Graph／MemoryPlan。[Q01] [Q03] [Q04]

不要复制第二个状态事务管理器。正确接法是：kernel 声明读写的 StateView，提交权留在现有 StateTxn；图键与 buffer／module 的有效期对应。24GB 显存限制实验来自 SM120 平台，不能作为 4090 的实测。[Q05]

### 6.7 两项值得主动吸收的反面经验

**质量统计：** vLLM-Moet 的 Qwen4 yardstick 默认 teacher top-64，再归一化并计算一个 proxy；它不是严格全词表 KL。其 PASS 也更接近“未检出显著变差”，不是预先设 margin 的非劣证明。应复用成对语料和 hash 思路，沿用本项目已有完整 NLL／bpb，并为新增质量指标冻结明确的界限。[M04] [E07]

**状态测试：** Inkling attention 测试把不可见 KV／padding 等区域用 NaN 污染，能帮助发现错读。可扩展到 visit 隔离、拒绝草稿和 reset，但需同时核对写域、哨兵和原始非有限值，不能假定 NaN 一定传播到最终输出。[M05]

---

## 7. 增量架构：三份附件、一个选路入口

### 7.1 最小建设范围

[设计] 新增能力优先以 Lab 离线工具和现有模块的少量扩展实现：

1. **KernelArtifactManifest：** 说明具体加载的机器码是什么。
2. **KernelContract 附件：** 说明该实现对 shape、精度、状态、ABI 的承诺。
3. **KernelEvidence：** 说明在哪些输入、硬件与门槛上被验证。
4. **现有 dispatch 的单一入口：** 只有后续候选过门后，选择合格实现。

它们连接已有 LQ-F03、LQ-F04 和 T63。初版不要求新增 crate，不要求给整模型建立另一套 JSON 执行图。

### 7.2 需要分别固定的身份

| 身份 | 至少包含 |
|---|---|
| ModelSemanticId | base／adapter／tokenizer／template、循环 T、PLE／HC／GDN／QSA 语义 |
| NumericsProfileId | 权重存储、反量化、激活、累加、KV、舍入／FTZ／fast-math 等模式 |
| ExecutionPlanId | visits、weight layer、state slot、tap、T、相关状态布局 |
| KernelContractId | 输入输出形状／dtype／layout、alias、精度类别、读写效果和 launch 前提 |
| KernelArtifactId | cubin 内容 hash、target、symbol、ABI hash、toolchain、生成规则 |
| RunId | 实际二进制、输入集、设备／驱动、dispatch 命中、计时条件、结论 |

改变任何一层都不能只凭同样的“Qwen4”显示名继承资格。多层身份也不必全部塞进 kernel cache key；完整记录用于证据，实际 cache key 使用影响语义和资源有效性的子集。

### 7.3 当前已有生命周期应继续利用

Function 已持有 Arc<Module>，Module 已持有 Arc<Context>；这部分无需重写。当前 GraphExec 持有 Context，buffer 和 module 的持续有效性仍需要上层对象保证。[E05] [E13]

未来支持外部候选时，应：

- ModuleCacheKey 至少包含 context 身份和 artifact 内容身份；
- GraphKey 包含 plan、数值档、实际 kernel 集、shape bucket 和 buffer generation；
- session／graph 引用的 module、scratch 和状态在运行完成前保持有效；
- 候选变化在新 Session 或明确的重建边界生效；
- 在 stream 完成、graph 已释放后才允许卸载旧 module；
- capture 之前预载并分配，避免隐含装载和分配混入 replay。

这是未来换代需要补的契约，不是断言当前固定内嵌模块已发生生命周期错误。

### 7.4 候选选择和回退

[设计] 使用明确的条件分支：

1. 未请求候选：使用当前默认的已验证 CUDA kernel。
2. 显式请求且 shape／SM／ABI／数值档等资格全部匹配：使用该候选。
3. 加载前发现不匹配：记录原因并使用默认路径；实验模式可直接拒绝该用例。

实验模式应拒绝“请求了候选却悄悄 fallback，然后把默认路径的速度算给候选”。身份在初始化和诊断阶段绑定，命中计数轻量汇总；纯性能运行不得逐 launch 做字符串日志、同步 I/O、重复 hash 或额外设备同步。诊断与计时回执分开。

一旦候选执行产生非法访问、非法指令或设备上下文错误，不能在同一个受损状态中静默重试。实验 worker 停止，按现行 runbook 处理；只在新的干净上下文和请求中恢复已验证路径，不自动重置整张 GPU。

---

## 8. KernelContract：把数值和状态边界写清楚

### 8.1 三类变更

| 类别 | 典型改动 | 验收原则 |
|---|---|---|
| C0：同一数值实现的等价变更 | 不改变算术依赖顺序的调度、无损布局、相同算术的加载／胶水调整 | 对支持域中的输出和有效持久状态要求逐位一致；保护 plain／chunk／verify 的既有等价 |
| C1：数值路径变更 | Tensor Core 替代、归约顺序、FP16/BF16 累加、fast-math、量化／codec 变化 | 新 NumericsProfile；对旧参考与独立 oracle 做算子、模型和任务验证，阈值提前冻结 |
| C2：模型／执行语义变更 | 改循环 T、跨 pass 复用状态、减少计算、早退、改变 draft／PLE 语义 | 进入原 LQ／QX／模型研究任务；不能以“kernel 优化”名义验收 |

C1 不意味着自动放宽同一候选内部的 chunk／verify／replay 一致性。若新数值档需要另定义这些关系，必须在原任务中明确裁决，并重新通过事务／采样验收。

C0 也不只是“数学上同一个公式”。例如把两次 FP32 rounding 合成一次 FMA 可能改变结果；省掉中间存储、向量化或融合时都要检查这个边界。

### 8.2 每个合同的最小字段

- op、supported shapes、dtype／strides／alignment；
- packed weight 格式版本、nibble 顺序、block scale 与 per-matrix scale；
- 输入 alias／输出覆盖范围／padding 规则；
- scratch 大小、初始化要求、生命周期和 graph 是否兼容；
- 实际寄存器／shared／local／stack 与 block 约束；
- C0／C1／C2 分类、对应 reference、容差或逐位门；
- 读取和写入的 request／visit／state slot／token 区间；
- 允许的执行阶段：prefill、decode、verify、commit replay；
- 同步与 stream 前提；
- 失败与 fallback 行为、已覆盖和未覆盖区域。

首批合同直接复用 F04 已安排的三项：GEMV launch 不变、GDN 动态共享内存上限、QSA score 分组不变。机器码字段作为它们的附件，不另做三个平行任务。[L01] [L08]

### 8.3 不同层次的 barrier 不能混为一谈

指令 scoreboard barrier、warp／CTA 同步、cp.async group、CUDA stream event、StateTxn commit 是不同层次的机制。

调度器消除某个 instruction wait，不能据此省掉状态提交；CUDA event 已完成也不证明特定 kernel 内部依赖控制正确。合同必须说明每种等待保护的对象。

### 8.4 Tap 与融合的界面

未来 HC／GDN／MoE 融合如果跨过 NextAttnInput 或 OutputStreamMean 的采样点，必须仍能提供完全相同阶段和 layout 的特征；不能因为最终 hidden 接近就认为 draft 输入等价。

当前 plan 已定义 tap，实际 GPU 导出还在 Q4-11。新融合只能根据已冻结 tap 合同推进；不能让优化路径先行定义训练语义。[E02] [L01]


## 9. 从实际产物到热点：审计流水线

### 9.1 先取得真正被执行的二进制

[设计] 对每个审计对象保留四种身份：

| 对象 | 用途 |
|---|---|
| 现行已验收二进制 | 性能／数值事实的来源 |
| 同一冻结源码与配置的重建二进制 | 识别环境、依赖、编译器造成的差异 |
| 原始提取 cubin | SASS／ABI／资源审计主体 |
| 无语义改动的往返产物 | 仅在机器码实验阶段验证解析／重建链 |

构建日志、源码身份、模型 revision 不足以替代 binary hash。若无法取得当前实际产物，输出“源码级分析／待产物核验”，不预测该产物的寄存器或真实指令。

同源码重建不一定整文件字节一致；任何差异都需归因。机器码实验的无改动往返则要求对应代码和容器满足已冻结的精确标准，不能把不可解释差异略过。

### 9.2 只读命令模板

以下是未来实施时的模板，**本轮未在用户机器运行**。先核实本机帮助和兼容选项；路径使用实验副本。

```bash
cuobjdump --list-elf <actual_binary_or_fatbin>
cuobjdump --dump-resource-usage <actual_binary_or_fatbin>
cuobjdump --dump-sass <actual_binary_or_fatbin>
nvdisasm <extracted_sm89_cubin>
```

提取具体 ELF／指定 SM／CFG／liveness 的选项由能力检测决定。输出需保留工具版本、stdout、stderr 和退出码；parser 不支持某一版本时明确拒绝形成机器可采信报告。[N02]

### 9.3 静态与动态指标分别记录

| 指标 | 静态审计能提供什么 | 还需要什么 |
|---|---|---|
| 指令数量／类型 | 指定 symbol 的指令流和分类 | 分支频率与真实执行次数 |
| register／spill | 资源声明、局部访存指令、支持时的活跃估计 | 动态 occupancy、瓶颈和工作负载 |
| stall／wait | 显式控制字段和建模依赖 | 实际 stall 原因与延迟分布 |
| Tensor Core | 是否存在相关指令 | 是否实际命中、利用程度和精度 |
| 访存 | load/store 宽度、地址表达式、cache hint | 合并效率、命中率、流量和带宽 |
| barrier | 指令 barrier 使用模式 | 等待成本、隐藏程度和互相干扰 |
| Roofline | 已知形状的工作量／数据量估计 | 实测设备上限、真实流量、关键路径 |
| graph／host gap | 无法从 SASS 独立确定 | timeline 和未插桩端到端计时 |

不把静态审计包装成“自动测出 Tensor Core 利用率／内存合并效率”。这两类证据应在报告中有独立来源。

### 9.4 每个热点都要有可复算的 shape 频率表

[设计] 记录模型、精度档、阶段、context、launch_tokens、循环深度、visit、symbol、N／K／M、expert 数、route 分布、动态 shared、调用次数、时间贡献及 artifact hash。

Q4 当前矩阵投影沿普通 GEMV 路径执行，未来若新增 GEMM／spec 分派，必须能区分：

- 同一 token 在 prefill 与 decode 走了什么；
- 路由 ID 是否合法、计数是否为预期；
- target verify 与 commit replay 是否用相同算术档；
- tiny／tail／满块各自命中什么实现；
- graph capture 中是否固定了与当前请求一致的函数。

设备端 expert ID 的 clamp 能避免部分越界，不证明路由合法；新的实验夹具必须在边界检查里验证原始 IDs、top-k 数量和权重，而非只观察“没有崩溃”。[E08]

### 9.5 选择热点的经济性

设目标 kernel 在当前请求关键路径上的时间占比为 p，局部加速为 s，新增装载／选择／同步成本占原总耗时的比例为 o，则：

```math
S_{request} = 1 / ((1-p) + p/s + o)
```

[推算示例] p=0.40、s=1.30、o=0 时，端到端约 1.102×。这只说明如何估算，不是本项目收益预测。

“把该 kernel 无限加速”的理想上限为 1/(1-p)。若即使理想上限也低于维护成本所需的收益门，就不进入 SASS 原型。已被 overlap 隐藏的时间不能直接加到 p；CPU gap、图回放和 H2D 也不能被重复计算。

---

## 10. 候选实验：从 Q4 实际路径选对象

所有优先级都是**待当前 profile 排序的建议**。表中“首先检查”可以现在做源码／离线分析；GPU 实验仍按第 17 章安排。

### 10.1 总体排序

| 候选 | 首先检查 | 可能的收益机制 | 首选实现层 |
|---|---|---|---|
| A：P0 小矩阵 GEMV | HC、GDN a/b、router 等实际 symbol、warp 利用、访存和归约 | 保留归约顺序的资源／加载优化 | CUDA／inline PTX，C0 |
| B：NVFP4 专家 GEMV | 当前普通 GEMV 的解包、scale、重复输入、访存 | 减少解包和中间搬运，改善权重读取 | CUDA／PTX；C0 与 C1 分开 |
| C：QSA score／top-k／reader | 真正稀疏位置的三个阶段分别耗时 | 分组、cache、选择算法、计算路径 | 先高层算法／CUDA，再评估指令调度 |
| D：HC／MoE 胶水 | rep_rows、SwiGLU、combine、inject 的占比与临时张量 | 省无效写读和 launch | CUDA 小融合，保护 tap |
| E：GDN 递推 | sm_89 shared 上限、递推序列、每 token 调用 | 改善局部访存／调度，或独立数值 fast path | 优先既有 QX-05 候选 |
| F：PLE／embedding 供给 | host 行读取、同步 H2D、上传与 GPU 的关系 | 复用 staging、批量读取、正确预取 | host／stream／memory；不先 SASS |
| G：固定 Loop 的重访 | T2/T3 的真实 shape、权重缓存和状态开销 | 跨 visit 合同内的局部实现复用 | R02 通过后独立重新资格 |

### 10.2 A：保护 launch 不变性的小矩阵 GEMV

**现状：** launch_invariant 关闭了 F32／BF16 矩阵随 n×slots 改变归约方法的分派；当前 Q4 依靠这一修复获得逐位一致。[E08]

**第一假设：** 相同 warp 归约顺序下，加载宽度、独立指令安排、只读 scale／权重访问或 shared 使用仍有改善空间。

**实验设计：**

- 冻结真实 n、k、stride 和矩阵分布；覆盖 n=64 等曾触发 rowblock 的形状，但以实际 catalog 为准；
- 每个 token 的算术依赖顺序保持；
- 1／128／171／1000／1026 及短尾块逐位对照；
- 同时看低 n 下的 SM 利用、register 和全请求耗时；
- 将原 rowblock 行为作为已知敏感负控，不重新作为默认优化候选。

**停止条件：** 若只有改变归约算法才有潜力，转 C1 的独立数值档；不得在 C0 下放宽 Q4-10a 门。

### 10.3 B：NVFP4 专家 GEMV 的四个分离实验

**B1：格式与转换审计，零 GPU 可先做。** 明确 ModelOpt 的 payload、block scale、weight_scale_2、gate/up 共享尺度和实际转置／planes。用真实发布格式的微型切片建立独立解码参考；不能只拿 GGUF／MXFP4 的随机块测试代替。[E01] [E12]

实际普通 NVFP4 核按每 lane 一个 16 元素子块处理：8 字节 packed 权重加 1 个 scale，低 nibble 对应子块前 8 项，高 nibble 对应后 8 项；FP32 FMA 形成子块和，再乘块 scale 参与累加，warp 归约后乘 matrix scale。它和文件中其他 dp4a／MMA 核是不同路径。加载格式、解码公式和算术次序三者应分别验证，不能只看最终 dtype 标签。[E17]

**B2：输入复制与选专家。** 当前 layer_forward 有 rep_rows，将每 token 输入复制到多个 expert 行。研究能否在 launcher／索引层表达等价读法，减少中间写读。若修改 stride 或 alias，先证明地址范围；不能让一个 expert 写覆盖另一个 expert 的输入。

**B3：解包与 scale 的局部执行。** 保持乘加顺序，比较 vector load、scale 复用、解包与计算的独立安排。用冷路由、局部重复路由两种负载区分显存与 L2；固定 route trace。

**B4：引入 items／MMA 等新 fast path。** 只有独立合同成立时才做。激活量化、累加或求和顺序改变，按 C1 验证。即便代码可复用 Inkling 的成熟函数，也要补 ModelOpt scale、Q4 shape、route 和端到端门。

**验收重点：** 专家 ID／计数／排序准确；gate/up/down 的误差分开；不能只比较 combine 后输出以掩盖错误抵消；dequant 中间张量不能大到破坏专家常驻和 context 预算。

### 10.4 C：QSA 分成 score、selection、reader 三个对象

QSA 已有明确稀疏边界和 kept 合法性验证，适合作为对照良好的热点；也正因离散选择敏感，不能把三阶段一次替换。[L01] [L07]

1. **Indexer score。** 同一 score 公式的缓存和分组属于潜在 C0；Tensor Core 重写通常需要 C1。边界 margin、NaN／Inf、精确可见性同时记录。
2. **Top-k。** 比较排序／选择实现时冻结 tie-break、块编号、有效数量。不能只要求输出近似。原计划已有“两遍 radix top-512”等候选，这次复用该任务，不重复命名立项。
3. **Sparse reader。** 固定同一 kept 集，单独测 reader 的加载、分裂和 softmax／PV；隔离“选块不同”和“相同块上的计算不同”。

原计划中 Tensor Core 打分、radix 选择、L2 分块 reader 已登记于 Q4 性能候选。这份方案只为它们补实际 cubin、资源与微架构证据。[L02] [L08]

**停止条件：** 若主要瓶颈是选择算法或大量 host 等待，就优先原候选；若 reader 接近实测带宽上限，SASS 微调需要清楚的剩余空间。

### 10.5 D：HC 与 MoE 胶水的小范围融合

可考察的实际函数包括 hc_mix、hc_inject、rep_rows、swiglu 和 moe_combine。[E01] [E10]

**先做成本表：** 每次调用读写多少字节、是否被下一算子立即消费、是否跨越 tap／状态边界、寄存器活跃会增加多少，以及当前 eager 的真实 launch 成本。graph 本身取得资格后，再补 capture／replay 场景。

**允许的第一例：** 一个无持久状态的窄胶水区间，保留 FP32 舍入顺序和输出布局。先做普通 CUDA 融合，对比原 split kernel。

**不得混入：**

- 将四残差流提前压成平均值；
- 将 NextAttnInput 替换成输出均值；
- 重排 routing top-k 或改变 shared-expert gate；
- 跨 visit 缓存会变的中间值；
- 为省 launch 增加大 scratch，导致原容量不成立。

只减少 kernel 数不是成功标准；融合后更高 register 或资源台阶可能抵消收益。

### 10.6 E：GDN 的资源和递推边界

当前 sm_89 使用能满足设备 shared 限制的 recurrent 路径，较大 chunk kernel 不是任意可用。[E01] [L02]

可以开展两类独立工作：

- **C0：** 同一递推顺序的加载、寄存器 lifetime、无关标量运算安排。
- **C1：** 原计划已登记的分块 WY／bf16x3 等计算变体，按独立数值合同推进。

内核合同明确 GDN 状态是持久状态；每个 token 和 visit 的更新顺序不能由机器码调度器跨越。共享内存需求以实际每块上限和动态属性为准，不能只看每 SM 的理论总量。[N01]

### 10.7 F：PLE 与 embedding 可能是指令优化之前的瓶颈

当前 Session::upload 从 host 资产按行读取 embedding／PLE 数据，再执行拷贝；这条路径已经明确存在。[E01]

先用 timeline 区分：

- host 文件／内存读取；
- 分配及序列化；
- H2D；
- GPU decode；
- 是否存在不必要的全 tmax 上传或同步。

这只是可测的假设，不能在没有 profile 时断言它是主瓶颈。若成立，优先 staging 和批量化；不把 NVMe→VRAM、UVA 或新驱动作为依赖。

任何异步预取必须绑定 token history、request／transaction generation、完成事件和 buffer 生命周期；reject／reset 后不能让旧任务覆盖新状态。相关接口归原 MemoryPlan／Q4-12，不另建一个 PLE 状态真源。

### 10.8 G：固定 Loop 的放大效应

T2/T3 会重用权重、增加 visits 与状态，可能放大某个 kernel 的收益，也可能因新增状态流量降低缓存收益。整个模型／专家工作集未必驻留 L2；不能直接推断“同一权重循环，所以全部缓存命中”。

固定 T 的 kernel 资格需要：

- 由实际 plan 展开得到 visit 次数，避免按物理层数估工作量；
- 每个 visit 有独立逻辑状态槽；
- 相同 artifact 可多次使用，但带 pass 的数值、adapter 与状态身份不混用；
- 保留 LQ-R02 以循环改变量为分母的误差判断；
- T1／T2／T3 分别记录时间、显存和能力；
- 没有 R02 的合格基线，不把 Loop 结果作为 kernel 成功证据。

已有公开 checkpoint 的循环修正很小，数值误差吞掉改变量的风险已在原评估中提出；这次不能因为局部 kernel 的相对误差小就忽略。[L08] [P02]

---

## 11. SM89 微架构测量：只测支持当前假设的规则

### 11.1 微测不是一次完整 ISA 逆向项目

[设计] 首轮仅在 profile 明确指向指令／资源限制后，从下列对象中选 1—2 类：

| 对象 | 测什么 | 避免的错误解释 |
|---|---|---|
| 整数解包／移位／转换 | 依赖链延迟和独立流吞吐分别测 | 吞吐不等于单条依赖延迟 |
| FP32/BF16 转换与乘加 | 相同 operand／精度下的真实依赖 | 不把不同 rounding 的结果混为同语义 |
| load→consumer | 不同 cache 条件下依赖与隐藏能力 | 长延迟访存不能仅用一个固定周期概括 |
| register pressure | 在真实 block／warp 配置上的资源台阶 | 更低 register 不必然更快 |
| shared／bank | 真实访问模式和冲突敏感性 | 不复制另一 SM 的 bank 假设 |
| Tensor Core fragment | 仅对计划使用的实际 shape／指令做测量 | 不按 opcode 名称推断 FP4 硬件能力 |
| async copy | 合法完成等待下的 overlap | 不用故意欠等待／挂卡探针扫描“最快” |

4090 上可支持的硬件能力和工程实际使用的能力分开。SM89 支持的 FP8 等格式不意味着当前 P0 已用相应 Tensor Core；没有原生 FP4 路径不能靠 SASS 创造出来。[E11] [N01]

### 11.2 测量协议

每条结果保留 target、GPU 型号、driver、toolchain、源代码／机器码、shape、launch、温度／实际 clocks／power 观测、计时方法、重复序列和原始结果 hash。

依赖延迟测量应有空计时器／循环开销对照，并用多种链长判断稳定斜率；时钟计数包含调度和等待时，不能直接解释为纯指令 latency。吞吐实验要提供足够独立工作，且报告 occupancy 和 compiler 是否消掉了计算。

**不改变 power limit／时钟，不使用 nvidia-smi 的设置／reset 选项。** 微测在独立进程里运行仍会占用同一 GPU，因此只有现行窗口交接后才执行。[L03]

### 11.3 规则证据模型

[设计] 每条 InstructionRuleEvidence 包含：

- target_sm 与精确 variant／modifier；
- producer／consumer operand role；
- read/write footprint、predicate 和隐式资源；
- rule_type：encoding、latency、throughput、resource、ordering；
- provenance：official／compiler_observed／silicon_measured／inferred；
- probe hash、原始结果 hash、支持／反例数量；
- applicable shapes／clocks／occupancy／cache 条件；
- confidence 和 unresolved 字段；
- conservative_fallback；
- 失效条件：换 GPU 型号、driver／toolchain、操作数模式或相关 ISA 表。

保守默认值不伪装成实测值。降低等待所用规则必须有适用条件和见证；未知时保持原控制码或退出机器码路线。

### 11.4 首轮停止原则

有以下任一情况，停止扩展微测集：

- 目标在端到端中占比不足；
- 性能噪声大到无法判断预设效应；
- 需要改驱动、锁频或执行高风险非法指令；
- 只能在合成小核看到收益，实际形状不成立；
- 新规则无法稳定复现；
- 到达预算仍没有能够支撑候选的结论。

保留结果为未确认／BLOCKED／NO_BENEFIT 的相应证据，不用更多随机搜索代替归因。

---

## 12. 受限 SASS 实验：何时值得进入，怎样限制范围

### 12.1 四项必要前提

机器码改写必须同时满足：

1. 有当前合格 binary 和明确热点；
2. CUDA／PTX 对照表明存在有价值、尚未被编译器表达的瓶颈；
3. 目标 SM89 指令、operand footprint、ABI 与依赖区域可解释；
4. 可在隔离 worker 和现有窗口完成差分／恢复。

只有 assembler 能吐出 cubin 不满足这些条件。sass-dec 的许可或 SM89 调度覆盖未解决时，继续官方工具和 CUDA／PTX；不把整个计划挂起。

### 12.2 首轮只开放最小变更面

[设计] 第一类候选仅修改指定 kernel、指定直线区域的允许控制位，保持 opcode、operand、指令地址、text 长度、数学依赖、memory 操作和 ELF metadata 不变。

允许位必须按 SM89 的 opcode／control class 建白名单，分别辨认 stall／yield、read／write barrier、wait mask、reuse 和隐藏 mode bits；禁止用一个通用高位 mask 批量改写。SM120 的 OPEX 等知识只能作为研究提示，不能迁移为 SM89 的规则。没有明确映射的位不修改。

第一轮不开放：

- 寄存器重新分配或增加 register count；
- 分支／函数调用／间接跳转；
- 跨同步、cp.async group 或 convergence 边界移动；
- 变更参数、符号、重定位或资源声明；
- cache descriptor 的未验证位域；
- 跨 kernel／跨 visit 融合；
- 异步 launch protocol 或直接命令提交。

控制位变更仍可能造成 RAW／WAR／WAW、store 晚读取或 scoreboard 错误，因此“没有改指令”不能豁免验证。

### 12.3 基线与对照

每次至少保留：

| 对照 | 作用 |
|---|---|
| B0：现行合格实现 | 实际数值与性能对照 |
| B1：同源码／配置的固定重建 | 排除 build 漂移 |
| R0：不做语义变更的 roundtrip | 排除 decoder／encoder／ELF 处理本身的问题 |
| C：唯一修改的候选 | 检验假设 |
| N：离线或安全输出负控 | 确认比较器会拒绝错误 |

不能以同源 encoder／decoder 自我一致作为全部证据。原始 bytes 与官方反汇编、容器 metadata、真实执行三者都要保留。负控不要求故意提交会挂卡的控制字；缺文件、未知 variant、破坏 manifest、在安全计算中制造已知错误都能检验 gate。

### 12.4 严格往返与 raw 透传

冻结重建若依靠 raw bytes／residue 透传保持位一致，只证明容器复制能力，没有证明理解该指令。

[设计] 审计模式允许未知部分以原始字节保留并标明；改写模式要求 **变更区及其完整依赖闭包** 无未知 operand／未解析控制边／不明资源效果。首个小核要求整个核都可解释；若以后只改局部，须证明边界有明确 drain、没有跨界 pending 资源。未知操作可能影响闭包时，不能先假定它无关再把它排除，应记 BLOCKED。不得为了通过覆盖率把未知项排除出分母。

### 12.5 对 legality 报告的二次准入

相对报告之外，必须显式检查：

- baseline 与 candidate 的 semantic-stream 身份；
- 指令映射一致且没有偷改 operand；
- sync／latency 数据库版本相同；
- 必要 coverage 非空；
- 没有未知 defs／uses、未解析 CFG 边；
- 没有新 hazard，也没有缩短未解释 hazard 的安全距离；
- 所需 flow／memory／store-path 检查确实运行；
- 所有 stderr／warning 已归类；
- metadata 不变量通过。

工具没有对应能力时，报告 BLOCKED；不能把缺检查当作空结果。[C04] [C05] [C07]

### 12.6 何时才讨论寄存器重映射或指令移动

只有一个受限候选已证明有真实端到端收益，且瓶颈明确与 register allocation／调度有关时，才另开第二级研究。额外要求：

- guarded definition 与 loop liveness；
- 多寄存器 operand span、fragment 对齐；
- bank／reuse／晚读取模型；
- 新 WAR／WAW 关系；
- resource granule 和 occupancy；
- 全部位置 metadata 的准确翻译；
- 图／ABI 资格与资源重新计量。

若为一个热点不得不从头写完整编译器，首轮应止于 NO_BENEFIT／DEFERRED 的投入判断，保留更便宜的 CUDA／PTX 候选。

---

## 13. 验证体系：每一层有自己的证明对象

### 13.1 九道门

| 门 | 对象 | 通过条件 | 缺失／失败的处理 |
|---|---|---|---|
| G0 身份 | source、工具、模型、binary、cubin、case | 可复算且实际命中对应 artifact | 缺失 BLOCKED |
| G1 编码／容器 | text、ABI、symbol、resource、metadata | 所有候选绑定实际产物；直接机器码改写另要求严格无改动往返及元数据边界 | 改写所需信息不可解释则拒绝加载 |
| G2 指令模型 | defs／uses、依赖、CFG、store／async | 直接机器码改写须支持域明确、必要覆盖非空、相关未知为零 | 改写 BLOCKED 或 FAIL；普通编译器产物按影响范围审计 |
| G3 单算子 | 输出、有效写域、padding | C0 逐位；C1 预冻误差门；安全负控被拒 | FAIL |
| G4 状态／执行 | visit、chunk、reset、stream、graph | 与相应 Session／StateTxn 合同一致 | FAIL |
| G5 模型保真 | logits、NLL／bpb、QSA、routing、taps | 现有冻结合同＋新增候选合同通过 | FAIL／BLOCKED |
| G6 任务质量 | 固定 T／数值档的独立任务 | 对 C1／C2 的预注册非劣或改进门成立 | 未确认不采用 |
| G7 性能／资源 | 未插桩运行、显存／RAM、尾延迟 | 真实目标负载达采用门 | NO_BENEFIT／NO_FIT 等结果 |
| G8 发布／回退 | loader、graph、实例生命周期、证据 | 可重建、可选择、可退出，资格可追溯 | 保持实验产物 |

普通 CUDA／PTX 候选不要求先完成 SM89 编码器或自建 ISA 模型。它们复用现有编译和动态正确性门，新增实际产物、ABI、资源、命中与证据绑定。G1 的严格重编码和 G2 的相关未知归零，仅是直接机器码改写的前置。

G6 不要求对每一个 C0 控制字候选重新训练或重跑全部历史能力评测。按改动影响范围：C0 先硬差分，进入最终采用时补目标工作流；C1 必须覆盖受影响数值与任务质量。变更边界决定验证范围，避免既漏测又无限复测。

### 13.2 必需的负控

| 负控 | 应检测的缺陷 |
|---|---|
| 模块 hash 与 manifest 不一致 | 同名替换、陈旧缓存 |
| target 改为错误 SM | 架构误用 |
| symbol／参数布局错配 | ABI 未绑定 |
| 省掉一个 case 或复制同 ID | 覆盖不完整 |
| 空 hazard／coverage 文件，适用于直接机器码改写 | 只读退出码 |
| 改写相关的未识别指令／边 | 乐观默认 |
| nibble 顺序／scale 故意错误 | 量化 layout 检查空过 |
| routing ID 非法、同一 token 的 top-k 槽出现非合同允许的重复、有效计数错误 | clamp 掩盖问题；跨 token 重复专家合法 |
| 不可见 KV／其他 visit 哨兵 | 状态读写越界 |
| reset／reject 后残留 generation | 状态回滚不完整 |
| 候选开关打开但没有候选命中 | fallback 被算作候选 |
| 回执中的时间或 hash 改动 | 离线复算链断裂 |

已有 T63 和 kept 比较器的负控优先复用；新增测试要覆盖新风险，不写仅复述实现的镜像测试。[L06] [L07]

### 13.3 C0 的浮点和状态要求

C0 对支持域中的输出、已定义有效状态和后续可观察行为逐位一致。未初始化 padding 不能拿来比较后误判，也不能被候选偷偷写入；padding 写域由合同明确。

尤其覆盖：

- 同一 token 序列的不同 chunk 切分；
- prefill→decode；
- 稀疏边界前后和不同 context；
- reset→重放；
- 将来 Q4-12 完成后的 verify→partial accept→commit／reject；
- 同一状态的 eager／graph；
- 固定 T 下独立 visit 槽。

对 persistent state 的比较可用 hash 加必要抽样／完整导出；hash 只支持身份一致，失败时必须能保留足够原始输出定位。

### 13.4 C1 的容差不能照搬 Inkling

C1 先确定算子级误差、离散选择变化和模型指标，再冻结候选门。允许参考已有工具，不直接复制 Inkling 的 KL 数字或外部项目的 top-K proxy。

至少分开报告：

- 权重解码误差；
- 算子计算误差；
- QSA kept 与 MoE route 的离散差异；
- logits／完整 NLL／bpb；
- 长链递推和多 pass 误差；
- 目标任务质量；
- 时间与资源。

遇到近似同分翻转，记录 margin 和影响；不能用“大多数位置一致”自动豁免有系统性失配的边界。

### 13.5 Sanitizer 的作用与边界

在代表性小输入上按适用范围运行内存、初始化、同步及共享内存竞争诊断；随后仍要跑未插桩差分。Racecheck 不能证明所有全局 KV／事务 race，插桩也可能改变调度时序。[N05]

不使用“sanitizer 无报错”替代 ISA hazard、数学正确性、状态完整性或模型质量。若只有插桩时正确，候选不能通过。

官方文档中的 error-exitcode 默认值为 0。接入自动 gate 时必须按本机能力指定非零错误码，并检查检查器确实覆盖目标 kernel；不能只看应用 rc=0 就判 PASS。[N05]

### 13.6 结果状态的精确语义

- **PASS：** 本次工作包规定的检查全部通过，仅限对应范围。
- **FAIL：** 有明确违约、错误或负控未检出。
- **BLOCKED：** 缺参考、产物、权限或支持能力，尚不能判断。
- **NO_BENEFIT：** 在足够证据与冻结预算下没有所需收益。
- **DEFERRED：** 依赖／收益／维护成本不足以安排。

缺数据不能记 NO_BENEFIT；样本太少导致区间过宽也不能记“非劣 PASS”。执行脚本结束、进程 rc=0 或 QUEUE_DONE 与实验 verdict 分开。

---

## 14. 与 Lean、kern、Proofline 的衔接

### 14.1 继承已经完成的工作

既有方案记录了 Proofline 下界定理、K20Layout 的映射／覆盖／范围性质，以及 CUDA-Oxide 指定 SM89 cp.async 正反例及独立 replay。已有样例产物范围包含 NVVM IR 等，不能扩大为“真实 Astral cubin 已被证明”。[P03]

这次不安排重新介绍 Lean、不把首次安装环境作为成果，也不把 Cubit 的 hazard checker 称为 Lean 证明。

### 14.2 适合新增的局部证明义务

| 对象 | 可证明的有限性质 | 仍需其他证据 |
|---|---|---|
| visit→state slot | 唯一所有权、编号有效、无错误别名 | 真实 device buffer 接线与运行 |
| packed NVFP4 索引 | payload／scale 地址在界内、布局映射一一对应 | 解码数值及实际字节身份 |
| QSA block visibility | 选择域、可见块、合法计数、ring 更新 | 浮点 score、top-k 差异和真实读写 |
| ABI 参数布局 | 大小／对齐／偏移和 host 声明一致 | Driver 对具体 cubin 的接受与执行 |
| 有限 IR 的寄存器替换 | 给定语义模型下的值保持、无活跃冲突 | 未文档化 operand、晚读取、硬件时序 |
| 调度约束 | 给定 dependency／latency 假设下满足偏序与最小间隔 | 假设是否真实、SM89 硅片验证 |
| 成本／内存模型 | 给定工作量、真实打包字节和带宽下的界限 | 实际流量、overlap、资源峰值 |

Q4-LN 的 L1—L6 已覆盖若干离散问题，新增内容映射进去或作为明确的后续 V 线，不再创建一套重复证明工程。[L01]

### 14.3 证明与真实产物的绑定

[设计] ProofReceipt 应记录 theorem 清单、源码／模型 hash、Lean／依赖版本、实际检查退出码、公理列表、负控、产物 hash 和适用前提。

只导出 Lean 文件、命中旧缓存、证明一个镜像 Rust 函数，都不能自动给当前 CUDA C++ kernel 授权。若证明模型与待运行 cubin 之间没有已验证映射，应明确写“结构模型已证明；实现对应由差分／审计支持”。

时序数据库中的微测事实也不能包装成数学公理已经被硬件证明。硬件和驱动属于信任边界；不确定性留在报告中。

### 14.4 Proofline 成本模型的输入必须来自实际路径

采用实际 visits、实际 weight pack 字节、当前 KV／indexer／scratch 账本、真实执行指令和 pipeline。不得因存储为 FP4 就给 SM89 套一个原生 FP4 FLOPS 峰值。

区分理想下界、经验模型和实测，记录时间区间的真实交集和 GPU busy 并集。局部 Roofline 接近上限可以帮助停止无价值搜索，但不是模型质量或整请求最优性的证明。[P03]

### 14.5 kern 的思想放在候选和裁决边界

可借鉴声明式 shape／effects、实现与裁决分开、可回放输入和候选身份，但本项目已有 T63、RunReceipt 和 typed launcher。

新候选的 artifact 内容变化必须触发验证，不能只依据 op 名称和参数未变就跳过。自动研究器可产生候选／摘要；冻结的 gate、负控和留出验证器不由候选自行改写。[P03]

---

## 15. 负载矩阵、统计和采用门

### 15.1 先按已有基线验证，不做全排列爆炸

| 维度 | 首轮必须覆盖 | 何时扩展 |
|---|---|---|
| 模型／精度 | Qwen4 P0、T1 | P1/P2 已有独立 Session／资格后 |
| stage | 一个目标 op 的 prefill／decode 支持域 | Q4-12～14 完成后加入 verify／commit |
| launch_tokens | 1、128、171、1000、1026 及必要尾块 | 37 等已有长文合同按影响选择 |
| context | 短 fixture；首个稀疏边界；6,144 的既有输入；8K／16K 容量配置中已有回执的具体输入长度 | Q4-10b 结案后按其真正支持的 job 扩展 |
| routing | 固定真实 trace、冷路由、局部重复、边界 IDs | 多请求／更多专家分布有真实需求时 |
| state | reset、重放、独立 visit | 固定 T2/T3、spec 在原合同通过后 |
| 执行模式 | 当前 eager | graph 本身合格后验证候选 capture／replay |
| 设备 | 当前 SM89 4090 | 新设备单独资格，不借 SM 编号泛化 |

8K／16K 容量分配不等于所有长度已完整验收；具体输入长度以回执为准。原始 XM 的 KiB 字节窗口也不能写成同数值 token 长度。[L01] [P01]

### 15.2 先检验最敏感边界

短 fixture 包含 0／1／少量有效行的合法／非法输入边界；真实 QSA 部分使用现有比较器对零基 position 的定义，覆盖首个丢块点附近、压缩块对齐／非对齐、tail 和 raw ring 回绕。

对 kernel launch 的 0 行，合同可以规定拒绝或空操作；不能为了“测试 0”绕过 launcher 前提去执行未定义路径。

对 Layer／Visit／Pass 和 launch_tokens 采用明确字段名；原 Loop 计划的 T 与 Q4-10a 文档中的 launch T 是两件事，回执中不得共用一个含糊的 t。

### 15.3 分离性能计时与 profiler

**计时运行：** 不插桩，真实输入、真实数据布局和已固定 cache／warm-up 条件，记录 wall time、CUDA events、峰值资源、实际执行的 token／step 数。

**解释性运行：** Nsight Systems 定位关键路径，Nsight Compute 仅采目标核的少量指标。重放、cache 控制、序列化和插桩可能改变行为，指标回执与性能回执分开。[N03] [N04]

项目禁止修改时钟。使用 NCU 前确认本机选项，显式禁用工具的 clock-control；无法保证时跳过该采集，不以 profiler 默认设置改设备。对于修改持久状态的 kernel，确认 replay 语义与输入恢复方式，必要时用独立小 harness 或 application replay。

不在同一窗口并行跑外部作者 benchmark、全量编译、hash 大模型或其他 GPU 任务。

### 15.4 配对与噪声

[设计] 先测 B0/B0 噪声，再冻结采用门和重复数。候选采用交替、随机化或 ABBA 顺序；保留每轮原始结果，不只保留最佳值。

一个可供首轮冻结的起点是：

- 至少 5 组配对测量；若已知方差要求更多，应在看候选结果前定好；
- micro-kernel 中位改善建议达到 5% 才值得承担直接 SASS 维护成本；
- 目标请求中位总耗时改善建议达到 3%，且配对置信区间支持正收益；
- 关键负载 p95、峰值显存和 host 内存不得越过原合同；
- 原合同有更严格或不同要求时，以原合同为准。

这些是**新候选建议门槛**，不是对 K22／Q4 冻结门的修改。重复样本不足以估计 p95 时只报告观测范围，不能宣称尾延迟已证明无退化。

容量收益可独立成立：若同质量条件下减少实际峰值、使原本 NO_FIT 的目标负载可用，应另设容量采用门，不硬凑 3% 加速。

### 15.5 质量采用不是“没有发现变差”

对 C1 使用预注册 margin。若目标是限制 Δloss，要求相应置信区间上界小于允许损失；若目标是保留 accuracy，要求差值下界高于负 margin。区间宽、样本不足，只能记未确认。

对同一模型／tokenizer，可使用完整词表 KL 或精确目标 token NLL；若只保存 top-K，则清楚命名为 proxy，或者用已知归一化质量构建显式 tail bucket。tail 聚合仍有信息损失，不能称完整 KL。[M04] [E07]

跨模型比较继续使用 XM 的 byte-normalized 指标和各自参考，不用不同 tokenizer 的 tok/s 或不同分布的 KL 直接排名。LPW07 确认集不参与本研究。

### 15.6 投机与循环的归因

一个 kernel 候选先在固定 token 流和固定状态下测；再测完整 plain；最后才测已有合格 spec／Loop 模式。

必须同时记录：

- draft 提议数、accepted 数、bonus 与实际提交数；
- target 执行、verify、rollback／replay、draft、host 的分项；
- prefill／TTFT／TPOT／总请求；
- 固定 T／adapter／numerics／KV 身份；
- 输出 token／字节和实际任务结果。

接受率或输出长度改变时，不能把所有 tok/s 增益归因于指令级优化。


---

## 16. 工作包：增加可审查附件，不增加第二份台账

以下均为 **[设计／尚未执行]**。NISA 编号仅便于本文讨论。将来启动某项时，先映射到现有任务或在正式台账登记一个从属实验；只由正式台账记状态、依赖和 GPU 顺序。

### 16.1 十九个工作包

| 编号／工作包 | 最小交付 | 前提与验收 | 与原计划的关系 |
|---|---|---|---|
| NISA-00 快照与事实表 | engine／Lab／旧计划／外部项目身份及证据等级 | 本文已提供仓库研究快照；执行前补实际 binary、dirty diff、设备和当前队列 | 只读接续，不替换历史基线 |
| NISA-01 实际产物清单 | binary→fatbin→SM89 cubin→symbol 清单，资源与 ABI 摘要 | 从真正运行的二进制提取；不能只重建一个“看起来相同”的文件 | 扩展现有 check_fatbin 与 F03 |
| NISA-02 合同与回执附件 | 三份最小 schema、内容 hash、兼容读写与失败样例 | 先接一个 kernel；不要求修改所有 op 或创建新 crate | F03／F04，复用 T63-A |
| NISA-03 验证器负控 | 缺文件、重复 case、空覆盖、坏 hash、未命中候选等负控 | 负控被拒绝且退出码向上传递；复用已有 kept／T63 验证 | 属于验证器补强，不重做已 PASS 基础 |
| NISA-04 热点与 shape 表 | 一个请求的时间分解、实际 symbol 命中、shape／频率／资源 | 合格基线、独占窗口；无探针计时与 profiler 分开 | 接已有性能分解；不插入当前 e／f |
| NISA-05 CUDA／PTX 对照候选 | 一个热点、一种机制、一个可退出的实现 | NISA-04 显示余量；先 C0，C1 另立数值合同 | 首选落点；可独立结束整个探索 |
| NISA-06 有限 SM89 规则 | 热点实际需要的编码／operand／时序规则与证据 | 仅补“阻碍当前候选”的缺口；无对应微测则保持 UNKNOWN | 可选研究附件，不建全 ISA 库 |
| NISA-07 工具与 roundtrip 资格 | 固定工具、合法来源、严格解码／重编码、ELF 差异报告 | 只对拟直接改写的 symbol；缺元数据理解即 BLOCKED | 直接 SASS 路线专用 |
| NISA-08 受限控制字候选 | 一个最小 patch、旧／新字段、相关依赖闭包 | 第 12 章前提全部成立；保持数据指令／位置／ABI 边界 | 可选；不调寄存器、不做全局调度 |
| NISA-09 单算子与状态差分 | 输出、有效写域、chunk、reset、visit、负控回执 | 按 C0／C1 分类；GPU 错误立即停止该 worker | 继承 Q4-10a、F01、F04 |
| NISA-10 模型与质量资格 | 冻结输入上的 logits／NLL／离散决策及必要任务结果 | 原合同不放宽；LPW07 封存集不参与 | 复用 Q4／XM／R02 适用门 |
| NISA-11 配对性能与容量 | 每轮原始数据、噪声、置信区间、资源与归因 | 正确性先过；真实目标负载达到冻结的采用门 | 无收益即结案，保留否定证据 |
| NISA-12 现有 Registry 接入 | opt-in 选择、支持域检查、实际命中证据、明确 fallback 原因 | 仅 NISA-09～11 已过的候选；默认仍由当前合格实现承担 | 无第二 loader、无新默认切换 |
| NISA-13 stream／graph 资格 | capture／replay、buffer generation、module 生存期检查 | 先有合格 eager 候选和本身合格的 graph；不用 graph 时标不适用 | 扩充现有 GPU／Session 契约 |
| NISA-14 固定 Loop 再资格 | T1／T2／T3 分别的保真、状态和性能回执 | LQ-R02 相应深度先通过；权重共享不共享 state slot | 不阻塞 R00～R03，不改 Loop 定义 |
| NISA-15 spec 再资格 | verify、partial accept、reject、replay／commit、接受率归因 | Q4-12～14 对应基础先通过；有真实五路 tap 合同 | 继承设备 StateTxn，不借外部实现另起事务层 |
| NISA-16 局部证明附件 | 有范围的定理、实现对应、公理／工具身份、变异负控 | 挑一项能消除实际风险的离散性质；不把性能当定理 | 归 Q4-LN 或原 Lean 后续线 |
| NISA-17 受限候选搜索 | 有界参数域、冻结 gate、预算、候选和失败全量记录 | 手工候选可复现且验证器已成熟；搜索器不可改裁判 | 接 T63-B 的后续能力，不提前建平台 |
| NISA-18 采用／停止回执 | 采用域、证据索引、未解风险、维护责任、退回条件 | 可判 PASS、NO_BENEFIT、BLOCKED、DEFERRED；结论必须对应证据 | 正式结案仍回写原台账；本文本身不执行回写 |

### 16.2 两条路线的验收范围必须不同

**CUDA／PTX 路线：** NISA-00～05 → 09～11 → 18。达到采用门后再安排 12／13。它不依赖 06～08，也不要求先做完原生指令语义库。

**直接 SASS 路线：** 在已有热点和 CUDA／PTX 对照上，额外通过 06～08，再走同一套动态和模型验证。它需要的“严格往返、相关依赖零未知、元数据闭包”不能反向成为普通 nvcc 编译的前置。

第 13 章 G0～G8 是按变更风险选择的门目录。只读静态审计可以报告未解析指令；这会限制解释结论，但不自动否定当前 nvcc 产物。**直接改写涉及的指令、控制字段和依赖闭包有未知项时，才必须阻塞该改写。**

14／15／16／17 都是条件触发的后续项，不要求为了结束第一轮研究而完成全部工作包。

### 16.3 第一项实现建议

先做 NISA-01 的一个小工具：**对现行二进制生成一个指定 symbol 的可复核产物清单，并证明这个 symbol 确实在一个 Q4 请求中命中。**

随后将 F04 已规定的第一条 launch 不变性合同附到这个 symbol。这样第一份交付就能连接已有实机证据、源码和机器码。相比先移植调度器，这个步骤更容易发现“优化对象根本没运行”或“验证的是另一份产物”这类真实问题。

零 GPU 阶段只复用已有 binary 和 launch 回执。若缺少实际命中证据，该部分暂记 BLOCKED；新增命中验证计入 NISA-04 的正式 GPU 窗口，不因清单工具写完就自行启动请求。

---

## 17. 不干扰当前计划的执行方式

### 17.1 原主线的顺序继续由现有台账决定

```mermaid
flowchart TD
    A["既有 queue d 指定结果"] --> B["既有 queue e：10c → 10b"]
    B --> C["既有 queue f：F01 GPU 回归"]
    C --> D["后续 Q4 M2 与固定 Loop：按原台账串行"]
    R["独立 CPU 研究与已有产物审计"] --> E["一个热点的实验合同"]
    D -. "基线合格且有独立窗口" .-> F["可选 GPU 探索"]
    E --> F
    F --> G["采用或停止证据"]
```

图中的 D 不表示必须等全部 M2／Loop 做完才研究；它表示**这些任务的既有相对顺序和准入条件不被本方案改写**。具体探索窗口只能从当时的正式排期取得，不能因 CPU 文档已经写好就占用单卡。

反向依赖一律不成立：Q4-11 不等 SASS，F02 不等 SASS，R01／R02 不等 SASS。SASS 候选要覆盖 spec 或 Loop 时，才依赖对应基础实现和合格基线。

### 17.2 资源隔离不只是一条分支

| 资源 | 本研究的使用规则 |
|---|---|
| 源码 | 独立分支／worktree 或离线快照；当前 main、q4-m0 和冻结候选不做就地替换 |
| 构建目录 | 专用 target／输出目录；明确 artifact ID；避免污染当前二进制 |
| 模型资产 | 只读复用已列清单；不重打包原资产，不默认新增大模型下载 |
| 数据 | 冻结开发夹具和独立验证输入；不打开 LPW07 768 题确认集调 kernel |
| GPU | 串行、明确窗口所有者；不另开 watcher 或自动搜索占卡 |
| CPU／磁盘 | 在控制机准备；4090 主机计时期间不做大规模编译、模型 hash 或数据转换 |
| 服务／驱动 | 沿用当前实际 runbook 与 driver guard，不改驱动、时钟、功耗或复位策略 |
| 产物 | 每次独立 run 目录；保留失败和回执，不覆盖历史结论 |

这些规则延续 Lab 的既有运行约束。[L03] [L05] [L09] [L10]

### 17.3 现有 lab_window.sh 有一个需要正视的并发边界

[源码事实] 当前脚本限制 1～90 分钟窗口，在收尾中按 Lab 的 src／runs／toolchains 路径模式清理实验进程，并恢复指定服务；源码没有提供跨窗口互斥锁。[L09]

因此，**单独建目录或 worktree 不能保证两个窗口互不影响**。新研究不能嵌套调用该脚本，也不能在旧实验尚未退出时平行开窗口。其广泛匹配的清理逻辑可能结束另一项仍在运行的实验。

这是执行前必须辨认的既有行为，不是本轮要求修改窗口脚本。将来的实验应核对当时的服务状态与该队列采用的具体 runbook；不把早期通用脚本的“总是恢复服务”机械套到后来已经另有安排的场景。

### 17.4 版本漂移时如何继续

下一次执行前重新读取 07 和 CHANGELOG，生成一份 delta：

- 新完成的 Q4／F／R 任务是什么；
- 哪些基线仍被冻结，哪些已正式替换；
- 当前实际运行树和 GitHub HEAD 是否相同；
- 数值档、状态布局、tap、权重 pack 是否改变；
- 旧候选的支持域还是否成立。

有漂移时更新实验卡身份，不悄悄重写历史回执。若当前实现已经消除了本文所述热点，重新测上限后可以直接将该候选记 DEFERRED 或 NO_BENEFIT；无需为了执行方案而保留旧问题。

---

## 18. 预算、停止规则与风险边界

### 18.1 首轮预算建议，不是已排定的资源

下表是 **[设计／待对应合同冻结]**。既有 Q4-10、F01、M2 和 Loop 验收时间不计入本研究，也不从它们的预算中挪用。

| 阶段 | CPU 工作量建议 | 新增 GPU 预算建议 | 输出 |
|---|---:|---:|---|
| 产物清单、合同、负控 | 1～2 个工作日 | 0 | 一个 kernel 的静态链及现有回执关联；缺命中证据明确标出 |
| 热点与噪声摸底 | 0.5 个工作日 | 累计 30～45 分钟 | shape、占比、余量、候选选择 |
| 一个 CUDA／PTX 候选 | 1～2 个工作日 | 累计 60～90 分钟 | 小域差分与初步配对结果 |
| 必要的 SM89 微测／roundtrip | 1～3 个工作日，按需 | 累计 30～60 分钟 | 当前候选需要的少量规则 |
| 候选复验和目标请求 | 0.5～1 个工作日 | 累计 60～90 分钟 | 采用或停止报告 |

全部触发时，首轮探索约 **3～4.75 GPU 小时累计**；每次窗口仍不超过现行合同上限。这不是完整长文、任务能力或 spec／Loop 全覆盖验收的估时。若最终采用需要更长的既有回归，单列合同与预算，不能用首轮预算不足为由缩小原门。

上述工时只是规划量级。工具许可、编码覆盖、现行排期或基线不合格，都可能使某阶段不启动。研究也可以在零 GPU 的产物审计之后，以明确的 BLOCKED／DEFERRED 结案。

### 18.2 限制搜索宽度

首轮只选一个热点、最多两个有证据支持的机制修正；不做数百个参数全排列。

同一候选两次失败后，只有获得新的可检验原因才重开。改个名字、换一条随机指令顺序或更换统计窗口，不构成新证据。小样本噪声和缺数据分别按未确认、BLOCKED 处理，不能伪装成已经排除收益。

自动搜索以后若启动，也必须：

- 限定合法参数域、总候选数、总 GPU 时间和单候选超时；
- 将有效／无效／超时／未跑候选都保留在分母；
- 只在开发集选择，冻结后才接独立验收；
- 禁止搜索器改变验证器、阈值、参考、任务清单和计时边界；
- 发生设备错误后停止该轮，不依靠无限重试筛出偶然成功。

### 18.3 明确的退出条件

| 观察 | 判定与动作 |
|---|---|
| 当前请求根本未命中拟优化 symbol | 修正对象；禁止继续宣称该候选有端到端收益 |
| 热点占比或可改善上界不足 | 记录上界；DEFERRED／NO_BENEFIT，优先处理更大成本 |
| CUDA／PTX 已达到采用门，SASS 缺少额外可证余量 | 采用可维护候选；直接 SASS 支线结束 |
| 直接改写涉及未知 operand、时序或元数据 | BLOCKED；保留官方工具和源码路径 |
| 只有改变归约／量化才更快 | 转 C1 独立合同；原 C0 门不松动 |
| QSA／路由／递推状态失配 | FAIL；保存首个分歧和上下游证据 |
| micro 更快、整请求无改善 | NO_BENEFIT，或只在已证实的专门支持域保留 |
| 只有 profiler／sanitizer 下通过 | FAIL 或未定位的 BLOCKED，不采用 |
| 构建或外部依赖不可复现 | 不进入默认路径，记录完整依赖缺口 |
| 设备异常／driver guard 失败 | 终止当前实验，按原 runbook 处理，不继续新任务 |
| 模型主线已变更使候选不适用 | DEFERRED；更新身份后另行资格，历史结果不改 |

### 18.4 控制证据体积

优先保留固定输入 hash、实际产物、逐轮指标、必要 logits／状态摘要和**首个失败位置的可重放原始数据**。大规模中间张量使用合同规定的选层／选 token 导出；不能先删失败文件再只留下平均误差。

全词表 KL 若无法保存全量 logits，可在固定输入上在线精确归约并保留足够校验数据；若只能算 top-K proxy，则如实降级指标，不改名字冒充完整 KL。原始证据的清理依已有归档规则执行，本方案不授权删除旧资料。

---

## 19. 长期价值与扩展边界

### 19.1 这条线的复利来自证据可复用

| 能力 | 短期用途 | 后续扩展 |
|---|---|---|
| 实际 artifact 与 symbol 身份 | 防止优化错对象、检查错二进制 | 新编译器版本、量化档、模型都能复用 |
| shape／effects／numerics 合同 | 防止路径切换改变 chunk 和状态语义 | 自动选择候选、graph、spec 和 Loop 的资格边界 |
| 分层指令知识 | 解释某个热点的依赖与资源限制 | 新架构独立补表，不复制旧时序常数 |
| 原始配对回执与负控 | 区分收益、噪声和验证器失效 | 受限自动研究可调用的裁判 |
| 局部证明与实现绑定 | 减少索引、布局、状态映射错误 | 在具体需求出现时扩充可信范围 |

即使最终不采用直接 SASS，这些成果仍有用。它们会让后续 Qwen4 P1、QSA、DFlash2 和固定 Loop 的实验更容易判断因果，也能保留失败路径的知识。

### 19.2 多架构设计要分清不变项与变动项

可跨架构保留：模型语义、状态所有权、合同 schema、候选和裁决分离、统计协议、证据身份。

必须按目标重新建立：指令编码、operand 角色、pipeline／latency、寄存器与 shared 粒度、容器／ABI、工具兼容、真实 shape 性能。

SM120 的 NVFP4 路径、SM89 的解包与混合精度路径，可以共享上层数学合同，但具体数值实现和合格域未必相同。不要用一个架构编号参数把所有规则泛化。

### 19.3 何时才考虑更大的编译与搜索基础设施

只有同时出现以下事实，才重开通用 scheduler／allocator 或较完整 native backend：

1. 至少两个真实热点重复暴露相同的 compiler 调度限制；
2. 独立、可复现的受限候选在整请求上达到采用门；
3. 所需指令与元数据范围已经明确，未知项不会被默认放行；
4. 维护成本低于每个 kernel 单独修补的累计成本；
5. 原 Q4／Loop 主线没有被研究基础设施拖延。

单个 micro-kernel 的漂亮数字，不足以建立一条长期 native compiler 产品线。

### 19.4 与模型研究的边界

更快的 kernel 可以降低训练／推理实验成本，但不能证明更多循环必然提高推理质量。共享权重不等于共享动态状态；节省 KV 不等于降低单请求耗时；固定 T 的通过也不能推出动态深度策略成立。

保留原 Loop 计划的数学参考、循环改变量、能力对照和固定深度优先顺序。底层研究只负责让给定模型语义更可靠、可解释、可衡量地执行。[P02] [P04]

---

## 20. 本方案的交付、验收与采用规则

### 20.1 本轮已经完成什么

- 核查当前 Lab v3.0.195、main／q4-m0／历史实验基线及它们的不同用途；
- 阅读 Qwen4 Session、plan、CUDA kernel、Gemv 分派、loader／graph、StateTxn、观测与构建审计代码；
- 交叉核对 Q4-10a 失配、修复、比较器负控和保存的原始复核结果；
- 阅读四份已有方案，映射 F03／F04／Q4-LN／QX／T63，保留历史否决结论；
- 固定核查 Cubit、sass-dec、nv_isa_solver、CuAssembler、qwentin、vLLM-Moet 的关键实现与适用边界；
- 形成可独立评审的工作包、接口草案、候选实验、负控、采用门和退出规则。

**没有完成、也未声称完成：** 现场二进制提取、实时性能剖析、SM89 时序复验、候选编译／GPU 测试、生产接入或新版本加速结果。

### 20.2 第一轮研究怎样算完成

下列三种都可以是有效结案：

1. **采用一个候选：** 真实热点、完整身份、正确性和目标负载收益均过门，支持域和退出机制明确。
2. **不采用候选：** 有充分证据说明当前收益不足、维护成本过高或已有路径接近可解释上限。
3. **定位一个阻塞：** 具体指出缺少的产物／工具覆盖／参考／硬件证据，以及解锁需要什么。

“搭了工具但没有接真实 kernel”“跑过微测但无法对应原请求”“缺数据却判没有收益”，都不构成完整结案。

### 20.3 进入工程的最小采用包

一个实现的采用包应包含：

- 可复现的 source／toolchain／binary／cubin／symbol 身份；
- 具体 KernelContract 和支持域；
- 正反例、原始运行回执及可复算结果；
- 数值档、状态、stream／graph 资格；
- 真实目标负载性能、资源、边界和未覆盖项；
- 默认路径和新候选的选择规则；
- 对原计划与当前版本的影响说明。

首次接入保持显式 opt-in。将来是否合入、切默认或发布，由当时的正式工程流程决定；本文不替代该流程，也不修改当前计划。

---


## 附录 A：三份附件的最小字段草案

以下为 **[设计模板]**，不是仓库已经实现的 schema，也不是可直接准入的运行配置。尖括号是待填占位符，null 表示尚未取得证据；这些值在正式 gate 中必须拒绝。名称可按 F03／F04 的实际实现调整。

### A.1 KernelArtifactManifest

```json
{
  "schema": "proposal.nisa.artifact.v0",
  "admission_allowed": false,
  "engine": {
    "commit": "<full_commit>",
    "tree": "<tree_id>",
    "dirty_diff_sha256": "<sha256_or_verified_clean>",
    "binary_sha256": "<sha256>"
  },
  "build": {
    "nvcc_version": "<exact_version>",
    "ptxas_version": "<exact_version>",
    "compiler_binary_sha256": "<sha256>",
    "arguments_sha256": "<sha256>",
    "cuda_archs": ["89"],
    "environment_manifest_sha256": "<sha256>"
  },
  "module": {
    "input_format": "<fatbin_or_cubin_or_ptx>",
    "input_sha256": "<sha256>",
    "native_target": "<observed_target>",
    "cubin_sha256": "<sha256>",
    "jit_status": "<not_used_or_observed_or_unresolved>",
    "symbol": "<exact_symbol>",
    "parameter_abi_sha256": "<sha256>",
    "resources_sha256": "<sha256>",
    "metadata_sha256": "<sha256>"
  },
  "derivation": {
    "kind": "<nvcc_or_restricted_patch>",
    "baseline_cubin_sha256": "<sha256>",
    "tool_revision": "<exact_revision>",
    "rules_sha256": "<sha256_or_not_applicable>",
    "patch_sha256": "<sha256_or_not_applicable>"
  }
}
```

构建身份与运行身份分开。Context、stream、graph generation 属于本次运行对象，不能用跨进程无意义的地址代替 artifact 内容身份。环境清单只收集影响构建和运行的白名单字段，不导出令牌、私钥或完整进程环境。

fatbin 中存在某个 sm_89 ELF，并不能单独证明 Driver 选择了它。若实际走兼容目标或 PTX JIT，要记录真正输入、target 和可确认的 JIT 身份；无法绑定生成的机器码时，将“实际 SASS 归因”标为未解决。直接改写实验应使用身份明确的目标 cubin，不把提取到的任意 ELF 当成已经执行的代码。[E03] [E05] [N06]

### A.2 KernelContract 附件

```json
{
  "schema": "proposal.nisa.contract.v0",
  "admission_allowed": false,
  "operation": "<one_operator>",
  "variant": "<one_implementation>",
  "model_semantic_id": "<id>",
  "numerics_profile_id": "<id>",
  "execution_plan_id": "<id>",
  "artifact_id": "<sha256>",
  "change_class": "C0",
  "support": {
    "sm": [89],
    "stage": ["prefill", "decode"],
    "shape_predicate": "<explicit_predicate>",
    "layout_id": "<versioned_layout>",
    "alignment_bytes": null,
    "aliasing": "<explicit_read_write_relation>",
    "launch_constraints": "<block_grid_shared_limits>"
  },
  "effects": {
    "reads": ["<named_input_region>"],
    "writes": ["<named_output_region>"],
    "persistent_state_writes": [],
    "padding_policy": "<forbidden_or_declared>",
    "stream_order": "<required_predecessor_successor>",
    "tap_boundary": "<not_crossed_or_exact_definition>"
  },
  "numerics": {
    "storage": "<actual_weight_format>",
    "activation": "<dtype>",
    "accumulator": "<dtype>",
    "rounding_and_ftz": "<exact_profile>",
    "equivalence": "bitwise_on_defined_outputs_and_state"
  },
  "reference": {
    "artifact_id": "<baseline_sha256>",
    "case_manifest_sha256": "<sha256>",
    "validator_revision": "<commit>",
    "acceptance_contract_sha256": "<sha256>"
  }
}
```

C1 需增加独立容差、离散决策指标、长链误差和质量门，不能只把 change_class 改成 C1 就自动放行。Q4／Loop 的完整模型身份可通过关联 ID 引用，避免每个 kernel 复制一份模型配置。

### A.3 KernelEvidence／RunReceipt 附件

```json
{
  "schema": "proposal.nisa.evidence.v0",
  "status": "NOT_RUN",
  "admission_allowed": false,
  "run_id": "<run_id>",
  "lab_task_id": "<existing_or_registered_task>",
  "contract_sha256": "<sha256>",
  "baseline_artifact_id": "<sha256>",
  "candidate_artifact_id": "<sha256>",
  "device_manifest_sha256": "<sha256>",
  "case_manifest_sha256": "<sha256>",
  "expected_case_count": null,
  "observed_case_count": null,
  "negative_controls": [],
  "dispatch_receipt": {
    "requested_variant": "<variant>",
    "observed_symbol": "<symbol>",
    "observed_artifact_id": "<sha256>",
    "hit_count": null,
    "fallback_count": null,
    "context_identity": "<run_local_identity>",
    "stream_identity": "<run_local_identity>",
    "graph_generation": null
  },
  "coverage": {
    "kind": "<compiler_audit_or_direct_rewrite>",
    "required_checks": [],
    "unknowns": [],
    "unsupported_checks": []
  },
  "gates": [],
  "raw_results_sha256": "<sha256>",
  "timing_protocol_sha256": "<sha256>",
  "validator_exit_code": null,
  "payload_exit_code": null,
  "guard_exit_code": null,
  "verdict": null
}
```

零 expected_case_count、空 required_checks／negative_controls、缺 observed_artifact、空 verdict 都不构成成功。允许不适用项，但每项必须有原因；不能用一个全局“跳过检查”吞掉缺口。

文件内容 hash 应按冻结的字节串或明确版本的规范化规则计算；不同工具不得各自排序／重写后仍声称使用同一个 hash。原始附件与汇总报告都要可定位。

---

## 附录 B：一张具体的候选实验卡

### B.1 Q4 P0 NVFP4 普通 GEMV：先量输入重复搬运与解包成本

**状态：** 设计，未运行。  
**挂接：** NISA-04／05／09～11；证据归 F03／F04。  
**为什么可研究：** 当前 Session 显式执行 rep_rows，再调用普通 NVFP4 GEMV；这是真实路径，可先区分数据准备、标量解包与矩阵计算的成本。[E01] [E08] [E17]  
**是否确定优先做：** 否；先由 NISA-04 确认它比其他热点更有价值。

| 字段 | 冻结内容 |
|---|---|
| 基线 | 使用启动时已通过相应 Q4／F01 合同的固定 binary；不自动取最新 HEAD |
| 对象 | 一种实际 gate/up 或 down shape，指定 layer／visit、N、K、有效 slots、真实专家路由 |
| 原路径 | rep_rows 的时间与字节单列；普通 astral_gemv_nvfp4 的时间单列；完整 MoE 段单列 |
| 第一假设 | 一项可消除的重复读取／临时写回占比足够大，并可保持原 FP32 运算次序 |
| 候选边界 | 只改一处加载或输入索引；不同时改权重 pack、归约、激活精度和专家排序 |
| 必要对照 | 原二进制、固定重建、候选；直接 SASS 才额外要求 roundtrip |
| 格式夹具 | 真实 ModelOpt 片段和独立解码；包含正负／零／极值、不同 block scale 和 per-expert scale |
| 路由夹具 | 同 token 合法 top-k、跨 token 重复、冷专家、边界专家；非法 ID 由检查器拒绝 |
| launch 切分 | 原 Q4-10a 的 1／128／171／1000／1026，按合同加尾块 |
| 正确性 | 单算子输出；受影响阶段；L3／L39 的相关已有比较；最终模型合同按影响范围执行 |
| 状态 | 该 GEMV 本身无持久状态写，但后续 QSA／GDN 可放大小差异，不能仅做局部 allclose |
| 性能 | 先 B0/B0 噪声；每个 arm 相同 trace、缓存条件、token 数；记录完整目标请求 |
| 采用门 | 首轮阈值冻结后执行；直接 SASS 建议 micro ≥5%、目标请求 ≥3% 且区间支持收益 |
| 停止 | 热点占比低、原路径已接近上界、任何 C0 失配、整请求无收益、额外 scratch 破坏容量 |
| 结果 | 原始回执、首个分歧、未支持域、采用或停止理由；不得只有一张最快速度表 |

### B.2 这个实验最容易误判的三件事

第一，去掉 rep_rows 可能改变输入寻址，不能顺手改变专家 slot 与 token 的对应。正确的复用单位由实际输入相同关系决定，不能因为专家 ID 相同就假定 activation 相同。

具体到当前代码，rep_rows 的消除候选针对 gate/up 的 s.xr 输入；down 接收 SwiGLU 后的 s.act，不能沿用同一 token 输入共享的假设。[E01]

第二，普通 NVFP4 核的一个 16 元素子块读取 8 字节权重、一个 block scale，并按现有低／高 nibble 对应的元素顺序做 FP32 FMA；其子块和 warp 归约后还有 per-expert matrix scale。即使换一种解码公式在实数上等价，FMA 和 scale 移动也可能改变浮点结果。[E17]

第三，同一输出行换成多 warp、不同 K 分块或 MMA，属于需要重新判断数值档的改动。它可以成为有价值的下一项实验，但不属于“只减少无损搬运”的同一个候选。

---

## 附录 C：实施前检查表与建议文件落点

### C.1 每次 GPU 候选的检查表

- [ ] 已读取当时最新 07，确认没有覆盖既有 e／f 或后续冻结任务。
- [ ] baseline 与 candidate 的完整身份均已冻结，历史基线没有被 HEAD 替换。
- [ ] 当前设备／driver guard／服务状态符合实际 runbook。
- [ ] 只有一个 GPU 窗口所有者，没有嵌套或平行 lab_window。
- [ ] 目标 op 和 symbol 确实由当前 Q4 路径执行。
- [ ] weight pack、activation、accumulator、KV 与 Loop 深度明确。
- [ ] 候选 C0／C1／C2 分类已确定，参考和采用门已冻结。
- [ ] expected cases、负控和 parser 失败路径已验证。
- [ ] 错误码从工具到 wrapper 再到队列完整传递。
- [ ] 直接改写时，SM89 位域、依赖闭包、ABI 和 metadata 均已解释。
- [ ] 命中诊断与纯性能计时分开，未逐 launch 引入同步日志。
- [ ] 受影响的状态、chunk、tap、visit、stream／graph 均有适用检查。
- [ ] 未使用 LPW07 确认集调参，未把开发集当独立质量验收。
- [ ] 发生设备错误即停止 worker，不在受损 context 内静默 fallback。
- [ ] 失败证据、原始测量和最终 verdict 均可归档复算。

### C.2 建议的最小目录，不是本轮已创建的仓库文件

| 建议位置 | 内容 | 避免重复 |
|---|---|---|
| Lab tools/native_isa/ | 只读 extract／audit、一个候选配方、负控 | 调用既有 T63，不做第二 CLI 平台 |
| Lab research/日期/native-isa/ | 来源 pin、设计判断、未决问题 | 正式状态仍在 docs/07_tasks.md |
| Lab 的既有 run／evidence 目录 | 每次产物、manifest、合同、原始回执 | 不覆盖旧运行 |
| 引擎 ci/ 或现有构建工具 | 实际 binary／fatbin 身份与资源审计 | 扩展 check_fatbin，保留原断言 |
| 引擎现有 kernels／obs 模块 | 最终合格候选的选择和证据 ID | 首轮不新增通用 backend crate |

目录名称可以调整。核心约束是“候选实现、裁判、原始证据、正式状态”各有明确来源；不要求引入数据库、常驻服务或新的编排框架。

---

## 附录 D：与既有四份方案、任务线的对应

| 原方案／任务 | 已有职责 | 本文补充 | 明确不重复／不改变 |
|---|---|---|---|
| 12-04 Qwen4 接入基础方案 [P01] | ModelSpec、loader、ModelOpt、P0/P1/P2、QSA／GDN／HC／PLE、M1/M2 | 真实机器码身份、Q4 实际选路和候选数值分类 | 不重建 loader／ModelSpec，不把 P1/P2 当已实现 |
| 12-05 Qwen4＋Loop 地基方案 [P02] | visit executor、state slot、tap、设备事务、固定 T、保真和能力 | artifact 与 visit／numerics 关联，Loop／spec 的候选再资格 | F01 代码不重写；F02 仍是唯一设备事务线 |
| 12-02 kern／Lean 后续方案 [P03] | 物理上限、有限证明、布局和候选裁决、后续工具闭环 | 真实 cubin 绑定、时序假设来源、编译器与硬件信任边界 | 已有证明和负控不重做，不把模型证明扩大为 GPU 程序证明 |
| 12-04 循环联合探索方案 [P04] | 深度、KV／状态、质量、任务成本和退出门 | 相同固定模型语义下的底层实现效率和误差归因 | 不重开已否定的降深／共享策略，不许 SASS 先行阻塞 |
| LQ-F03 | 身份、回执、visit 显存账本 | 三份附件中的 artifact／run 身份 | 不创建第二权威账本 |
| LQ-F04 | KernelContract，首批已有三条证据 | 支持域、ABI、精度、effects 和编译产物绑定 | 先继承原三条，不换成更宽松的通用模板 |
| Q4-LN L1—L6 | 可见性、索引／PLE、事务、内存等离散不变量 | 必要时加入实现对应、索引布局局部定理 | 不做浮点／采样等价的泛化声明 |
| QX-01～10／既有性能线 | 各自冻结的算子和数值探索 | 根据实际热点为已有候选补证据；GDN 继续优先映射 QX-05 | 不另立一批同义 QSA／GDN 任务 |
| T63-A／T63-B | 已有离线复算；后续来源匹配与受限研究工作流 | native-kernel 配方、artifact 内容变更触发再验证 | 不提前实现大而全自动研究器 |
| Q4-10a／F01／Q4-12～14 | chunk 不变性、visit 正确性、投机事务 | 作为候选资格的既有门 | 机器码支线不得削弱原门 |
| LPW07／旧 NO_BENEFIT、NO_FIT、HOLD | 确认集和历史结论 | 原样保留，只补引用 | 不用确认集调 kernel，不用新框架洗掉旧失败 |

旧方案提供设计沿革，当前状态以 v3.0.195 台账的后部记录为准。日后有更新，则重新核查 delta，不用本文冻结快照压过新事实。

---

## 附录 E：来源目录、审计范围和未核实项

### E.1 本轮来源范围

**自己的工程：** 本轮读取当前 Lab 的 AGENTS、任务台账、CHANGELOG、STRATEGY、验证／运行说明、T63、Q4／Loop 评估和 Q4-10a 保存的复核结果；读取 q4-m0 的模型执行、计划、内存、CUDA、Gemv、构建、loader、graph、StateTxn、观测和测试等关键代码。main 的身份及合入记录单独核对。

**外部项目：** 固定六个项目的 commit，重点阅读架构支持、汇编／调度／验证边界、依赖构建、真实调用和质量评测代码。没有把 README、单测存在或上游 PASS 解释成本卡验收。

**官方资料：** Ada、二进制工具、Nsight、Compute Sanitizer 的官方文档用于解释能力与测量边界。官方文档 URL 可能滚动更新；执行时必须再记录本机工具版本和适用选项。

### E.2 未核实项

- 4090 现场的未推送代码、当前运行进程、服务、显存和排期是否已变化；
- 当前正式二进制内嵌的全部 cubin 和 Driver 实际选中目标；
- 任一新候选的寄存器、spill、stall、带宽或端到端收益；
- SM89 的新时序规则和直接机器码改写在本卡是否成立；
- 本快照尚未结案的 Q4-10b／10c、F01 GPU、五路 tap、设备 StateTxn 和 Loop 资格；
- 未读外部代码的完整依赖许可、全部测试覆盖和最新后续提交。

这些是执行入口需要补的证据，不是当前已经发现的运行故障。

### E.3 来源索引

下列引用固定到研究时的 commit；条目中的短码与正文对应。个人工程和已有文档可能需要你的仓库或文件访问权限。

#### 工程台账与既有计划

| 引用 | 来源 |
|---|---|
| [L01] | 当前任务、状态与冻结队列：docs/07_tasks.md |
| [L02] | Lab CHANGELOG |
| [L03] | Lab AGENTS.md |
| [L04] | Lab STRATEGY.md |
| [L05] | Lab docs/08_runbooks.md |
| [L06] | tools/t63/README.md |
| [L07] | Q4-10a kept 离线复核原始 JSON |
| [L08] | 12-05 Qwen4／Loop 方案核实 |
| [L09] | lab_window.sh：窗口与清理行为 |
| [L10] | driver_guard.sh |
| [L11] | docs/05_validation.md |
| [L12] | 12-04 Qwen4 接入方案核实 |
| [P01] | Qwen4_4090_Integration_Foundation_Plan_20261204.md |
| [P02] | Qwen4_LoopQwen4_4090_Foundation_and_Evolution_Plan_20261205.md |
| [P03] | Inkling_4090_Kern_Lean_Followup_Plan_20261202.md |
| [P04] | Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md |

#### 引擎源码

| 引用 | 路径／对象 |
|---|---|
| [E01] | crates/model/src/qwen4/session.rs |
| [E02] | crates/model/src/qwen4/plan.rs |
| [E03] | crates/kernels-src/build.rs |
| [E04] | crates/kernels/src/lib.rs |
| [E05] | crates/gpu/src/lib.rs |
| [E06] | crates/kvcache/src/lib.rs |
| [E07] | crates/obs/src/lib.rs |
| [E08] | crates/kernels/src/ops.rs |
| [E09] | ci/check_fatbin.sh |
| [E10] | crates/kernels-src/cu/qwen4.cu |
| [E11] | crates/core/src/arch.rs |
| [E12] | crates/testing/src/kbench.rs |
| [E13] | crates/gpu/src/graph.rs |
| [E14] | crates/model/src/qwen4/memory.rs |
| [E15] | ci/sass_expectations.txt |
| [E16] | 固定 main 与 q4-m0 的比较 |
| [E17] | crates/kernels-src/cu/gemv.cu |

#### Cubit 与 SM89 工具研究

| 引用 | 来源 |
|---|---|
| [C01] | Cubit README，目标架构与项目范围 |
| [C02] | Cubit table.rs，ISA 数据结构 |
| [C03] | Cubit KNOWN_ISSUES，调度实验与已知边界 |
| [C04] | Cubit legality.rs，相对比较范围 |
| [C05] | Cubit main.rs，诊断与退出行为 |
| [C06] | Cubit RA_SYMBOLIC_REGISTERS |
| [C07] | Cubit MERC13_COMPANIONS，容器元数据 |
| [C08] | Cubit dep_latency_sm120_silicon.json |
| [C09] | Cubit corpus_pins.rs |
| [C10] | Cubit SCHEDULER_FLAGS |
| [C11] | Cubit sb_flow.rs |
| [C12] | Cubit ir.rs |
| [C13] | Cubit roundtrip_audit.rs |
| [C14] | Cubit tables/SOURCE.json |
| [S01] | sass-dec 固定仓库树，架构与许可范围核对入口 |
| [S02] | sass-dec sass_schedule.py：SM120 调度限制 |
| [S03] | sass-dec SM89 标量流水微测 |
| [S04] | sass-dec SM89 HMMA 说明 |
| [S05] | sass-dec runner.py |
| [S06] | nv_isa_solver README |
| [S07] | nv_isa_solver instruction_solver.py |
| [S08] | CuAssembler README |
| [S09] | CuAssembler CuInsAssemblerRepos.py |
| [S10] | sass-dec 公共 API，strict_deps 默认值 |
| [S11] | sass-dec sass_depcheck.py |
| [S12] | sass-dec arch.py |
| [S13] | sass-dec SM89 MEASUREMENTS |
| [S14] | nv_isa_solver disasm_utils.py |
| [S15] | CuAssembler CuSMVersion.py |

#### 真实推理案例与官方文档

| 引用 | 来源 |
|---|---|
| [Q01] | qwentin docs/ARCHITECTURE.md |
| [Q02] | qwentin CMakeLists.txt |
| [Q03] | qwentin paged_spec.cuh |
| [Q04] | qwentin paged_graph.cuh |
| [Q05] | qwentin VARIANTS.md |
| [Q06] | qwentin bench/reproduce.sh |
| [M01] | vLLM-Moet Qwen4 SM120 README |
| [M02] | vLLM-Moet qwen4_exl3_sm120.cu |
| [M03] | vLLM-Moet build_qwen4_cubins.py |
| [M04] | vLLM-Moet kl_yardstick_qwen4.py |
| [M05] | vLLM-Moet Inkling 注意力哨兵测试 |
| [M06] | vLLM-Moet exl3_qwen4_moe.py |
| [M07] | vLLM-Moet Trellis QSA 测试 |
| [M08] | vLLM-Moet cubin SHA256SUMS |
| [M09] | vLLM-Moet exl3_qwen4_linear.py |
| [N01] | NVIDIA Ada Tuning Guide |
| [N02] | NVIDIA CUDA Binary Utilities |
| [N03] | NVIDIA Nsight Compute Profiling Guide |
| [N04] | NVIDIA Nsight Systems User Guide |
| [N05] | NVIDIA Compute Sanitizer |
| [N06] | NVIDIA Ada Compatibility Guide |

---

## 附录 F：给后续实施者的一页执行摘要

**目标：** 在不改变当前 Q4／Loop 计划的前提下，补齐“实际执行产物—kernel 合同—验证回执”的对应关系，从一个真实热点判断是否有可采用的底层优化。

**当前起点：** Lab v3.0.195；main、q4-m0、Q4-10a 基线和 F01 候选是不同身份。Q4-10a PASS 不等于 Q4-10 整体完成，F01 的 CPU 通过不等于 GPU 通过。

**先做：** 重新读当前台账 → 保留原队列 → 固定实际 binary → 提取与绑定产物 → 复用 F04 第一条合同 → 测实际 shape 与热点 → 选一个 CUDA／PTX 候选。

**研究 SASS 的额外入口：** CUDA／PTX 对照说明存在值得解决的 compiler 限制；SM89 相关位域／依赖／容器可解释；严格 roundtrip 和负控通过；有独立窗口。四项缺一，停在现有 CUDA／PTX 路线。

**保护的语义：** Q4-10a launch 不变性、独立 visit 状态、QSA 可见性／kept、GDN 递推、HC／PLE、五路 tap 的实际定义，以及后续设备 StateTxn 的提交边界。

**首轮避免：** 全 ISA 库、通用寄存器分配器、完整自动研究平台、移植 SM120 时序、借 EXL3 结论代替 ModelOpt NVFP4、改驱动／时钟／功耗、使用 LPW07 确认集。

**采用依据：** 真实路径命中、相应正确性和质量门、未插桩配对性能、实际峰值资源、完整身份、可重建和可退出。micro 加速或少几个寄存器本身不够。

**结束方式：** 有效采用、证据充分的不采用、明确且可解锁的阻塞，三者均可结案。没有必要把所有工作包跑完。

**与主线的关系：** M2 不等待 Loop L1 或 SASS；固定 Loop 不等待 SASS。新候选若要声称支持 spec／Loop，依次继承已经合格的原基础，再做自身资格。

---

[L01]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/CHANGELOG.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/AGENTS.md
[L04]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/STRATEGY.md
[L05]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md
[L06]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/tools/t63/README.md
[L07]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/tools/q4/results/kept_recheck_20261205/q410a_kept_recheck.json
[L08]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/research/20261205/qwen4-loop-plan-review.md
[L09]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/tools/lab_window.sh
[L10]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/tools/driver_guard.sh
[L11]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[L12]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/inkling-4090-lab-v3.0/research/20261204/qwen4-review.md
[P01]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/Qwen4_4090_Integration_Foundation_Plan_20261204.md
[P02]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/Qwen4_LoopQwen4_4090_Foundation_and_Evolution_Plan_20261205.md
[P03]: https://chatgpt.com/library?file_id=libfile_fde3_f-51b578451e588191908910aa45c53c06_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[P04]: https://github.com/lkyprogramer/CodexGame/blob/2dadbff4a9aef161b13da1afcdf350c0fce65d24/docs/Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md
[E01]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/model/src/qwen4/session.rs
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/model/src/qwen4/plan.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/kernels-src/build.rs
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/kernels/src/lib.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/gpu/src/lib.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/kvcache/src/lib.rs
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/obs/src/lib.rs
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/kernels/src/ops.rs
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/ci/check_fatbin.sh
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/kernels-src/cu/qwen4.cu
[E11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/core/src/arch.rs
[E12]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/testing/src/kbench.rs
[E13]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/gpu/src/graph.rs
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/model/src/qwen4/memory.rs
[E15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/ci/sass_expectations.txt
[E16]: https://github.com/lkyprogramer/inkling-4090-engine/compare/2231cb1a2d38bac0dd187bf34268f11dc9258e96...34027b223578d4ead76ed6d2e6813b345c6a7d00
[E17]: https://github.com/lkyprogramer/inkling-4090-engine/blob/34027b223578d4ead76ed6d2e6813b345c6a7d00/crates/kernels-src/cu/gemv.cu
[C01]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/README.md
[C02]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/src/table.rs
[C03]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/docs/KNOWN_ISSUES.md
[C04]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/src/legality.rs
[C05]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/src/main.rs
[C06]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/docs/RA_SYMBOLIC_REGISTERS.md
[C07]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/docs/MERC13_COMPANIONS.md
[C08]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/tables/dep_latency_sm120_silicon.json
[C09]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/tests/corpus_pins.rs
[C10]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/docs/SCHEDULER_FLAGS.md
[C11]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/src/sb_flow.rs
[C12]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/src/ir.rs
[C13]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/src/roundtrip_audit.rs
[C14]: https://github.com/kacper-daftcode/cubit/blob/f8d6288cca46e96dfa662f90efe66b2e995116d4/tables/SOURCE.json
[S01]: https://github.com/cicuvc/nvidia-sass-document/tree/7158a2639554d797f5efd5e9799f7ac2efd54ad2
[S02]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/assembler/sass_schedule.py
[S03]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/notes/sm89/scalar_math_pipelines.md
[S04]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/notes/sm89/instr/hmma.md
[S05]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/assembler/runner.py
[S06]: https://github.com/kuterd/nv_isa_solver/blob/3640363b7d7f3ddd4a65b67502687d2d5f147d92/README.md
[S07]: https://github.com/kuterd/nv_isa_solver/blob/3640363b7d7f3ddd4a65b67502687d2d5f147d92/nv_isa_solver/instruction_solver.py
[S08]: https://github.com/cloudcores/CuAssembler/blob/96a9f72baf00f40b9b299653fcef8d3e2b4a3d49/README.md
[S09]: https://github.com/cloudcores/CuAssembler/blob/96a9f72baf00f40b9b299653fcef8d3e2b4a3d49/CuAsm/CuInsAssemblerRepos.py
[S10]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/assembler/__init__.py
[S11]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/assembler/sass_depcheck.py
[S12]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/assembler/arch.py
[S13]: https://github.com/cicuvc/nvidia-sass-document/blob/7158a2639554d797f5efd5e9799f7ac2efd54ad2/notes/sm89/MEASUREMENTS.md
[S14]: https://github.com/kuterd/nv_isa_solver/blob/3640363b7d7f3ddd4a65b67502687d2d5f147d92/nv_isa_solver/disasm_utils.py
[S15]: https://github.com/cloudcores/CuAssembler/blob/96a9f72baf00f40b9b299653fcef8d3e2b4a3d49/CuAsm/CuSMVersion.py
[Q01]: https://github.com/kacper-daftcode/qwentin/blob/8a626374912fe1e24649403423c1120ff58d8522/docs/ARCHITECTURE.md
[Q02]: https://github.com/kacper-daftcode/qwentin/blob/8a626374912fe1e24649403423c1120ff58d8522/CMakeLists.txt
[Q03]: https://github.com/kacper-daftcode/qwentin/blob/8a626374912fe1e24649403423c1120ff58d8522/src/engine/paged_spec.cuh
[Q04]: https://github.com/kacper-daftcode/qwentin/blob/8a626374912fe1e24649403423c1120ff58d8522/src/engine/paged_graph.cuh
[Q05]: https://github.com/kacper-daftcode/qwentin/blob/8a626374912fe1e24649403423c1120ff58d8522/docs/VARIANTS.md
[Q06]: https://github.com/kacper-daftcode/qwentin/blob/8a626374912fe1e24649403423c1120ff58d8522/bench/reproduce.sh
[M01]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/README.md
[M02]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/exl3_vllm/qwen4_exl3_sm120.cu
[M03]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/sass/build_qwen4_cubins.py
[M04]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/kl_yardstick_qwen4.py
[M05]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/inkling2_sm120/attn/test_attn_sm120.py
[M06]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/exl3_vllm/exl3_qwen4_moe.py
[M07]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/trellis_kv_qsa/test_trellis_kv_qsa.py
[M08]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/sass/out/SHA256SUMS
[M09]: https://github.com/kacper-daftcode/vLLM-Moet/blob/fc029b952b238a5ade5452b2acbda2a0fcaf3023/tools/qwen4_sm120/exl3_vllm/exl3_qwen4_linear.py
[N01]: https://docs.nvidia.com/cuda/ada-tuning-guide/index.html
[N02]: https://docs.nvidia.com/cuda/cuda-binary-utilities/index.html
[N03]: https://docs.nvidia.com/nsight-compute/ProfilingGuide/
[N04]: https://docs.nvidia.com/nsight-systems/UserGuide/index.html
[N05]: https://docs.nvidia.com/compute-sanitizer/ComputeSanitizer/index.html
[N06]: https://docs.nvidia.com/cuda/ada-compatibility-guide/index.html
