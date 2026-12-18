# Perence × LoopedWSP：RTX 4090 Qwen4 / Looped-Qwen4 后续探索计划

**文档版本：1.0｜研究日期：2026-12-06｜时间口径：北京时间（UTC+8）**

**适用项目：** lkyprogramer/inkling-4090-engine 的 Astral Rust/CUDA 分支，RTX 4090 24GB、主机内存 64GB，Qwen4 NVFP4 与固定深度 Looped-Qwen4 路线。  
**文档性质：** 独立研究与后续实验设计。本文不修改当前代码、正式台账、任务状态、执行队列或生产配置；文内 PW 编号只是本文件的索引，不构成第二份任务台账。  
**当前任务唯一事实来源：** CodexGame/4090-report 的 docs/inkling-4090-lab-v3.0/docs/07_tasks.md，固定至 v3.0.210。[E1]

**阅读导航：** §0–3 看结论与最新基线；§4–6 看两篇文章和本次复现；§7–8 看最直接的工程方案；§9–16 看后续路线与验收；§17 是20张工作卡；§18 明确与当前计划的衔接；附录保留证明、接线点与来源。

---

## 0. 决策摘要

### 0.1 建议采用的方向

**在已经通过的正确性基座上，优先把多行计算与低成本状态提交做成可验证的快路径；用 LoopedWSP 补充可观察内部状态的算法参照；固定 T 的能力评估继续按原台账推进。**

这份结论由本项目实际瓶颈决定：

1. **执行与事务基础已经存在。** ExecutionPlan 已驱动真实 GPU Session；Q4-12/LQ-F02 已通过设备快照、回滚及接受前缀重放；固定 T1/T2/T3 已通过 R01 的修订合同；DFlash2 的 GPU 草稿和贪心端到端正确性已通过 Q4-13。后续不需要再建一套执行计划、状态管理或 Graph 框架。[E1][E2][E3][E4]
2. **投机解码的主要问题已经从“是否正确”转向“是否划算”。** Q4-13 的四条提示中，一条吞吐提高约 30%，另外三条吞吐分别下降约 9%、33%、17%；典型轮次的草稿约 9 ms、8 行 verify 约 30 ms、部分接受后的 commit 约 9–11 ms。最新台账已明确：先做多行 GEMV 与低成本 commit，再进入 Q4-14 对照卡。本文承接这个顺序。[E1][E5]
3. **LoopedWSP 的近期价值在独立参照和故障检测。** 它提供“算法含义已知、逐轮状态可解释”的小型网络，适合验证循环缓存、状态恢复、精度与停止规则。它没有提供可直接用于 Qwen4 的循环适配器，也没有证明无训练重复 Qwen4 层可以提升通用能力。[W1][W2][W3]
4. **Perence 的机制可以拆开研究，性能数字不能迁移。** 本项目可以验证多行权重复用、Graph、状态提交、融合、草稿成本控制等想法；RTX 5090 的绝对吞吐、原生 FP4 路线及 PDL 不属于 RTX 4090 的已验证能力。[P1][H1][H2][H4]
5. **显存余量已经限制实现选择。** Q4-13 长提示实验峰值为 23,628 MiB；按项目实际容量 24,564 MiB 计算，仅剩 936 MiB，低于既有 1,024 MiB 预留。增加完整状态轨迹、图池或第二个草稿前，必须补齐全峰值账本。[E5][E6]

### 0.2 后续优先级

| 层级 | 内容 | 与当前计划的关系 |
|---|---|---|
| 当前计划内的下一步 | 多行 GEMV、低成本 commit、P1 profile 的受控落地；R02/R03 按原顺序继续 | 承接 v3.0.210，使用原任务和原 GPU 窗口 |
| 可独立准备 | 固定证据身份、成本分析、WSP 小型 CPU 参照与负控、实验合同草案 | 不占用用户 4090，不增加主线前置门 |
| 条件性工程优化 | GPU greedy 紧凑回传、Qwen4 Graph 接线、HC/PLE/MoE 局部优化 | 只有真实 profile 指向热点时启动 |
| 条件性模型研究 | 固定 Loop target 上的投机；请求级深度路由；独立训练 pilot | 沿用 S/D/T 线原有门，继续后置 |
| 低优先级探索 | L2 留存策略、WSP 算法模块工具化、预打包冷启动 | 有需求和测量信号才开展 |
| 本轮不采用 | 4090 PDL、照搬 Blackwell FP4 kernel、无训练循环 Qwen4、直接共享不同 pass 状态 | 不具备硬件或模型语义依据 |

这里的优先级是**候选工作选择规则**，不是对现有 GPU 队列的重新排期。

---

## 1. 调研方法、版本与证据边界

### 1.1 固定审查截点

| 对象 | 本次采用的身份 | 用途 |
|---|---|---|
| 引擎 main | 2231cb1a2d38bac0dd187bf34268f11dc9258e96 | 确认主线与实验分支分离 |
| 引擎 q4-m0 | 23f1c4b2e79a842aa1cb94e589c0841490ff3181 | 实际源码审计；2026-12-06 15:16:36 提交 |
| Lab 4090-report | 2f1953b3a99a56ab2189041af46f2ca321c20246 | v3.0.210；2026-12-06 15:31:28 提交 |
| LoopedWSP | eaf9d7023ebcf00a848e05a754792b647ff801fb | 代码、配置、NPZ 权重与小型 CPU 复现 |
| Perence | 2026-12-05 原文 | 外部工程经验；未取得完整可复测实现 |
| 历史方案 | 2026-12-04 接入基础、12-05 Loop 演进、12-06 SM89/ISA 方案 | 继承命名、约束与已登记路线 |

固定 commit 表明本次“核查到哪里”，不表示这些 commit 就是当前生产进程加载的二进制。本次没有连接用户 GPU、检查线上进程或重新运行用户的 GPU 实验。

证据标记：

- **源码事实**：由固定版本代码直接确认。
- **既有实测**：读取台账及原始 JSON 回执；本次未复跑。
- **本次复现**：隔离 CPU 环境中的小型 LoopedWSP 验证。
- **外部自报**：作者文章中描述的性能或行为，未独立验证。
- **推导 / 假设 / 建议**：本文计算或实验设计，不能登记为已有 PASS。

### 1.2 对历史方案的继承与修正

| 既有方案 | 继续采用 | 按最新代码修正 |
|---|---|---|
| 12-04 Qwen4 接入基础 | 先正确性、再性能；Q4-11～14；不改驱动；显存与身份合同 | M1、设备事务和 GPU DFlash2 已完成，不再按“尚未接线”规划 |
| 12-05 Loop 基础与演进 | F/R/P/S/T/D/V/A 路线；独立 pass 状态；固定 T 先行；训练后置 | F01、F02、R00、R01 已有通过记录；R02/R03 仍未完成 |
| 12-06 SM89/ISA | 实际 binary→cubin→symbol 证据；KernelContract；独立负控 | NISA-01 与首批 F04 已通过；不重复搭建工具；以实际命中热点选优化 |
| 本文新增 | WSP 独立算法参照；多行求和不变性；状态更新记录方案；新成本合同 | 作为现有任务的设计材料，避免新增全局阻塞条件 |

Lab 的部分总表行保留了较早的 NOT_RUN 摘要；本文以同一固定版本中**后续带版本号的完成记录与对应回执**为准，不用旧摘要否定新结果。[E1][E7][E8]

### 1.3 本次研究实际完成的工作

- 阅读 Perence 原文、LoopedWSP 项目页、官方 runner、缓存、模型配置与权重。
- 审查引擎的 Session、ExecutionPlan、MemoryPlan、Loop 参考、DFlash2、GraphExec、Kernel 与 CLI 热路径。
- 核对 v3.0.210 台账及 Q4-13、F03、R01 的实际回执。
- 阅读既有三份方案及其 Lab 评审，识别重复立项与已否定路线。
- 在 CPU 上执行小规模 WSP 算法验证及独立 causal 重算 / 增量缓存对照，保存源码身份与结果。
- 没有启动用户机器上的 GPU 任务、变更任何仓库或发布服务。

---

## 2. 当前工程基线：哪些已经具备，哪些仍然缺失

### 2.1 能力与状态矩阵

| 能力 | 当前真实状态 | 后续含义 |
|---|---|---|
| Qwen4 普通推理与 M1 | Q4-10 / M1 PASS，v196 | 可以作为性能和投机参照 |
| 按 visit 执行 | LQ-F01 PASS，T1 与旧 Session 逐位一致 | 复用现有 ExecutionPlan |
| GPU 混合状态事务 | Q4-12 = LQ-F02 PASS，v202 | 优化实现成本，保留原回放路径作 oracle |
| GPU DFlash2、tap 与 greedy E2E | Q4-11 / Q4-13 PASS，v210 | 开展收益研究；不能直接扩展到随机采样 |
| 按 visit 的状态账本 | F03 子门 PASS，v204 | 仅覆盖已列举状态分配，不等于完整进程峰值闭合 |
| binary / sm89 / symbol 身份 | NISA-01 PASS，v203 | 新 kernel 沿用清单与命中证据 |
| 首批 KernelContract | KC01～03 PASS，v205 | 新快路径补合同，避免重复造框架 |
| Loop 资产与数学参考 | R00 PASS，v206 | 继续沿用已折叠 sidecar 语义 |
| 固定 T1/T2/T3 GPU | R01 修订合同 PASS，v208 | 是实现复现门，不是能力提升门 |
| 循环量化保真与状态组合 | R02 NOT_RUN | 需要独立保真、路由和事务检查 |
| 通用任务能力增益 | R03 NOT_RUN | 当前没有足够证据宣布 Loop 提升任务能力 |
| P1 / P2 | 有 profile/预算，当前 Qwen4 Session 仍是 P0 | 接线、正确性、质量和实测容量都要验收 |
| Q4-14 对照卡与动态 draft | NOT_RUN；已有两项性能前置 | 本文不插入第三个主线前置 |
| 原生 MTP | Q4-13M 尚未实现，DEFERRED | 后续使用现有 verify/txn；不要写成已可比较 |
| Looped + DFlash2 | attach_draft 明确拒绝 looped Session | S00 需明确 target、tap visit、draft 适配 |
| Qwen4 LoopCD | 非零 omega 被拒绝 | 既有 T58 研究不等于当前 Qwen4 已接入 |
| Qwen4 CUDA Graph | 当前 P0 eager；共享层已有 GraphExec | 做接线与生命周期验证，不再造 Graph 系统 |

来源：[E1][E2][E3][E4][E6][E9][E10]。

### 2.2 当前实际计算与存储精度

| 对象 | 当前 Qwen4 P0 路径 |
|---|---|
| routed experts | NVFP4 weight-only，scale 已校验 |
| 其余 trunk 大矩阵 | BF16 |
| GEMV activation / accumulator | **FP32 / FP32** |
| QSA K/V | FP16 |
| indexer raw / block key | FP32 |
| GDN recurrent state | FP32 |
| embedding、PLE n-gram 表 | 主机保存、按行读取；PLE 表有自己的存储格式 |
| draft 权重 | BF16 |
| draft activation / accumulation / KV | 当前实现为 FP32 路线 |
| target 接受决策 | verify 完整 logits 回主机后做 greedy 判断 |

历史 profile 名称 Q4-W4A16-REF 不能代替实际 kernel 类型审计。NVFP4 权重也不表示正在使用原生 FP4 Tensor Core 运算。[E2][E10][E11]

### 2.3 现有底层结构应如何复用

| 现有结构 | 已负责的事情 | 本文建议的最小增量 |
|---|---|---|
| ExecutionPlan | 物理权重引用、逻辑 visit、状态槽、tap | 明确 cache/target 身份，不另建执行 IR |
| StateTxn + Session | anchor、verify、commit、rollback、设备状态 | 增加可选状态更新记录与 fail-stop 提交边界 |
| MemoryPlan / state_ledger | 按计划计算并核对状态分配 | 加权重额外分配、完整 scratch、draft、Graph 池及高水位 |
| KernelContract | 数学、布局、资源、不变量 | 多行逐位、状态重放、融合边界合同 |
| RunReceipt v1 | 运行身份与结果 | 兼容扩展或导入 Q4 JSON，避免另起观测协议 |
| GraphExec | CUDA Graph 基础 | Qwen4 的有限 bucket 与稳定地址接线 |
| 既有 Policy | draft 深度 / 回退策略基础 | 接入 Qwen4 成本，不复制整套控制器 |

---

## 3. 性能与资源证据：当前最值得解决的问题

### 3.1 Q4-13 的结果说明了什么

以下是 v210 的既有实测：P0 eager、单请求、greedy、每条生成 192 个 token。速度只报告，不是该轮 PASS 门。[E5]

| 提示 | 轮数 | 平均接受 draft 数 | 台账每轮 token 数 | plain ms/token | spec ms/token | plain/spec | draft / verify / commit 中位 ms |
|---|---:|---:|---:|---:|---:|---:|---|
| a1 数学 | 33 | 4.94 | 5.94 | 10.04 | 7.75 | 1.30 | 8.98 / 27.18 / 0.17 |
| a2 代码 | 43 | 3.49 | 4.49 | 10.23 | 11.21 | 0.91 | 8.98 / 30.14 / 9.20 |
| a3 中文 | 56 | 2.41 | 3.41 | 10.23 | 15.19 | 0.67 | 8.99 / 30.85 / 9.24 |
| l，6,144 输入 token | 45 | 3.36 | 4.36 | 9.82 | 11.90 | 0.83 | 9.25 / 29.73 / 10.67 |

准确结论：

- 四条提示的 spec / plain 生成 token 全部相同；a1～a3 的 GPU draft 与 CPU f64 参照在每条 185 个锚点上全部一致。
- 共有 40 个全接受轮次、137 个回放轮次，覆盖了两种提交路径。
- a1 确实已经提速；不能沿用早期冒烟推测，写成“P0 投机一定更慢”。
- 其余三组的成本尚未被接受长度抵消；不能由 Q4-13 PASS 推出“投机普遍提速”。
- 6,144 token 是该轮稀疏 QSA 与 draft 环回绕覆盖点，不代表已验证 65K 或 200K。
- 四条提示样本很小，且没有为速度设计置信区间；适合定位假设，不适合决定全局默认策略。

### 3.2 成本模型

每轮应记录实际 wall time 与实际对用户可见的新增 token 数：

**round_cost = draft + target_verify + state_commit + draft_ingest + host/control + 同步及等待的净贡献。**

**spec_cost_per_output = 所有有效轮次的实际总耗时 / 实际新增输出 token 总数。**

不得把重叠阶段直接相加，也不得把各项中位数之和当作整轮中位数。最后一轮截断、EOS、已采样但未消费的 anchor，以及 bonus，必须按实际日志去重计数。

粗略看，9 + 30 + 9 ≈ 48 ms，相对约 10 ms 的 plain 单步，需要每轮约 4.8 个 token 才接近持平。这个数只解释现有观察，不是新实验的验收门。把 verify / commit 降低后，最佳 draft 长度和切换策略都可能改变。

主要优化目标应是：

1. 降低多行 verify 和 draft 投影中的重复权重读取。
2. 降低部分接受时的完整网络重放。
3. 在真实交替执行序列中测草稿成本，再决定量化、Graph 和控制策略。
4. 用已提交 token 的净收益决策，不能单看接受率或 GPU kernel 吞吐。

### 3.3 实际 profile 给出的排序

NISA-01 的一条既有 trace 中，BF16 GEMV 占 GPU kernel 时间约 64%，NVFP4 GEMV 约 15%。F04 的另一份组合 trace 中，BF16 / NVFP4 GEMV 累计约 10.71 s / 8.51 s，GDN 约 0.30 s、indexer 约 0.11 s。不同 trace 不应拼成统一性能结论，但它们一致提示：先研究投影和多行计算，比先建设完整的 L2 状态管理器更有依据。[E1]

执行测量时保留：

- CUDA Events、既有 nsys CUDA 活动 trace、静态 cuobjdump 资源检查。
- 不要求 NCU 硬件计数器；当前环境的权限限制已知，不变更驱动或系统权限以获得计数器。
- profiler 用于定位；最终速度回执使用 profiler 关闭后的独立运行。
- 同时测“连续 warm draft”和真实“target→draft→verify→commit”；后者才包含权重和状态相互挤出的缓存环境。

### 3.4 显存事实与缺口

| 项目 | 已知数值 | 解释 |
|---|---:|---|
| 项目容量常量 | 24,564 MiB | 采用实际设备口径，不用 24,576 替代 |
| 既有预留 | 1,024 MiB | 生产采用门的组成部分 |
| Q4-13 短提示峰值 | 23,466 MiB | 采样峰值，非完整瞬时峰保证 |
| Q4-13 长提示峰值 | 23,628 MiB | 剩余 936 MiB，未满足上述预留 |
| 挂 draft 增量 | 822 MiB | session→draft 标记差 |
| 当前事务 snapshot | 66,158,592 B = 63.09375 MiB | GDN、PLE 等当前实现的快照 |
| 权重目录与分配差 | 约 251.7 MiB | F03 尚需解释的实际额外分配 |
| tmax=128 的账本外项 | 约 159.3 MiB，原估计约 33 MiB | 表明 workspace 简单估算仍偏小 |
| 既有 57,344 容量探针峰值 | 23,646 MiB | 该特定配置结果，不可外推 draft/Loop 组合 |

来源：[E5][E6][E12]。

当前 T1 的 GDN 主 recurrent state 约 60 MiB；T3 为 108 MiB，尚未计入卷积、KV、draft 与其他热点。即使按 4090 的总 L2 量级考虑，也不能预设全部状态可优先留存；可用 persisting set-aside 还要在设备上查询。

**资源闸门：** 增加状态记录、Graph 池、第二个草稿或长上下文前，用该实际组合的完整峰值重新核算。若不能满足原 reserve，则缩短实验容量或等待已经规划的 P1 空间释放，不降低既有预留来让新方案通过。

---

## 4. 两篇文章分别能提供什么

### 4.1 Perence：外部工程假设的来源

原文自报 RTX 5090、Qwen4-35B-A3B-NVFP4、五层 FP8 草稿，端到端约 1,083 tok/s，8 行 verify 约 4.96 ms。它讨论 Graph、PDL、L2 留存、专家归组、HC 融合与状态快照。本次未取得足以独立复测这些数字的完整源码、权重身份和原始运行包，因此只把这些作为机制线索。[P1]

需要保留的口径限制：

- 有效 prefill 数字包含 prefix cache 命中；不能作为冷 prefill。
- 服务端与客户端 TTFT 计时边界不同。
- 冷启动估算不是完整模型启动的实测证明。
- 64K 部署上限不等于 16 个并发请求各自跑满 64K。
- “lossless”必须限定同一量化 target、KV 与采样规则；不能扩大为与原始 BF16 模型完全等价。

以下判断是结合本项目的工程推导：

| 机制 | 本项目处理方式 |
|---|---|
| 多行共享权重读取 | 高价值，直接对应 verify 与 draft 投影成本；先保持逐行算术不变 |
| 状态快照 / 提交 | 已有正确基线，研究小型记录与状态更新重放 |
| CUDA Graph | 复用 GraphExec，先证明 launch/host 是值得优化的部分 |
| HC / MoE 局部融合 | 以实际命中与路由重复率为前提 |
| L2 留存提示 | 小范围可选实验，不承诺硬驻留 |
| PDL | CUDA 要求 CC≥9.0，4090 为 8.9；排除 |
| Blackwell 原生 FP4 kernel | 不能照搬到 sm89；继续以现有 weight-only 路线评估 |
| 大吞吐或并发数字 | 不设为本项目验收目标 |

硬件边界来自 NVIDIA 官方资料，而非文章宣传。[H1][H2][H3][H4]

### 4.2 LoopedWSP：让算法状态成为可检查的对象

LoopedWSP 让编码 LLM 构造任务专用 Transformer 权重，再通过重复前向执行算法步骤。公开项目提供代码、配置和权重；项目引用将其标为 blog post。无梯度训练指的是这些构造网络的生成过程，不包括产生程序的基础 LLM 训练，也不适用于直接改造 Qwen4。[W1][W2][W5]

最值得借鉴的是官方代码中可具体检查的机制：

| 代码事实 | 可以转化为的工程检查 |
|---|---|
| causal runner 缓存按 loop、layer 分开 | 权重 alias 与状态所有权必须独立 |
| noncausal 模型整段重算 | 不同 attention mask 不能共用未经证明的缓存策略 |
| runner 默认 FP64 | 精度是算法正确性条件，需要独立降精度实验 |
| grid runner 比较完整 hidden state 精确相等 | 停止规则要有明确状态与不变量 |
| maze 具有局部传播结构 | 稀疏执行只能在存在依赖证明的任务中使用 |
| 配置区分单 token 的 loops 与总生成长度 | 不把总运行步数误写为单 token 内部推理深度 |

来源：[W3][W4][W6]。

它不能直接证明：

- 共享 Qwen4 的权重就可以共享跨 pass KV/GDN 状态。
- 通用 LLM 的 hidden delta 很小就等价于任务完成。
- 算法网络能 FP64 精确运行，所以 NVFP4/FP8 循环也稳定。
- 巨型迷宫的特化执行方式可以迁移到 Qwen4 的全局注意力与动态 MoE。
- 反复执行任意一个预训练 block 会增加有效推理能力。

### 4.3 两篇文章结合后的统一问题

Perence 给出的启发是“怎样更便宜地执行一次推理过程”；LoopedWSP 给出的启发是“怎样知道重复执行过程中状态和停止条件仍然正确”。

在本项目中可以统一为：

> 对一个身份固定、状态语义明确的目标模型，能否用更少的权重读取、launch、拷贝和重算，得到合同要求的同一结果；如果改变了模型精度或深度策略，则重新证明任务收益与资源价值。

这里的共同点是**执行成本和状态可验证性**。Perence 的 SSM 时间递归、LoopedWSP 的算法迭代、Qwen4 的层深度循环是三个不同概念，不能混为一种 recurrence。

---

## 5. 统一语义：权重、三种时间轴与正确性等级

### 5.1 三种坐标必须同时存在

| 坐标 | 含义 | 出错的典型方式 |
|---|---|---|
| token 位置 | 已消费输入的时间位置 | anchor / bonus 多计或少计一行 |
| 逻辑 visit / pass | 同一物理层在有效深度中的第几次执行 | 共享权重时误共享 GDN / KV |
| speculative branch / transaction | 哪条候选后缀尚未正式提交 | 拒绝分支残留污染下一轮 |

建议在既有 receipt / debug trace 中明确：target_identity、plan_fingerprint、visit_id、weight_layer、state_slot、committed_position、transaction_id、draft_identity、sampler_identity。

这些字段是调试和缓存身份，不要求把全部字段都塞进每个 CUDA 指针或热路径对象。先明确语义，再选择最小运行时表示。

### 5.2 当前固定 Loop 的实际结构

当前 core 为物理层区间 [12,28)，trunk 共 40 层：

- T1：执行 [0,28)，再执行 coda [28,40)，共 40 visits。
- T2：增加一次 [12,28)，共 56 visits。
- T3：增加两次 [12,28)，共 72 visits。
- T1：GDN 30、QSA 10、PLE 1 个状态槽。
- T3：GDN 54、QSA 18、PLE 1 个状态槽。
- 额外 pass 共享物理权重，使用新的状态槽；PLE 放入 repeat core 当前会被拒绝。[E3]

Loop sidecar 的门还与 pass / remaining 条件相关，改变 T 需要匹配已折叠资产或重新从原始表折叠。它不是始终执行同一个固定函数 F，因此不能直接套用 WSP 的固定点推理。[E4][E7]

### 5.3 anchor、accepted 与 bonus 的精确定义

设当前已消费边界为 b，anchor 是已经采样、但尚未被 target 消费的 token。提出 k 个 drafts，验证块为 B=k+1 行。

- verify 消费“anchor + k 个 drafts”，产生临时状态。
- 接受 j 个 drafts 时，commit 的保留行数为 **n=j+1**。
- 新边界为 **b′=b+j+1**。
- 当前轮得到的 bonus 是下一轮 anchor；它尚未被本轮 target 消费。
- 所有已提交 taps、PLE 历史、GDN、QSA 可见边界及 draft context 必须对应同一个 b′。[E2]

```mermaid
flowchart TD
    A["已提交边界 b"] --> B["快照并验证 anchor 和 drafts"]
    B --> C{"接受全部 draft?"}
    C -->|是| D["保留 verify 的最终状态"]
    C -->|否| E["恢复 b 的快照"]
    E --> F["重建 n=j+1 行的状态"]
    D --> G["写入已提交 taps 和 draft context"]
    F --> G
    G --> H["发布新边界 b+j+1"]
    F -->|失败| X["会话不可继续，要求 reset"]
    G -->|失败| X
```

图中“成功后发布边界”的 fail-stop 边界是本文建议加严的目标。当前 commit 内部先推进 StateTxn，再执行 restore/replay/feed_draft；故障分支需要单独核查，不能把建议误写成已实现行为。

### 5.4 三类变更不能混用验收门

| 等级 | 含义 | 典型变更 | 门 |
|---|---|---|---|
| C0：同一计算的执行改写 | 保持实际算术与状态语义 | 多行读取复用、Graph、状态-only replay v0 | 逐位或已有同等级严格合同；greedy token 一致 |
| C1：数值 profile 改变 | 模型计算的数值近似变化 | P1 Q8、KV FP8、改变归约树 | 新 profile 身份；数值、路由、NLL、任务保真 |
| C2：目标或策略改变 | 条件分布 / 模型行为变化 | LoopCD、动态 T、共享 pass 状态、新训练 | 新 target 身份；独立能力与成本评估 |

C1/C2 的吞吐收益不能描述为“与 P0 完全无损的优化”。C0 如果不能满足逐位要求，应停止该 C0 候选，或明确转入独立 C1 实验；不在看到结果后悄悄放宽原门。

---

## 6. LoopedWSP：本次复现与后续验证用途

### 6.1 本次实际完成的小型验证

环境：Python 3.12.16、NumPy 2.3.5、CPU、FP64。官方来源固定于 eaf9d702…；15 个代码/配置/权重文件的 Git blob 与本地 SHA256 已核对。

| 样例 | 本次结果 | 不能外推的内容 |
|---|---|---|
| 7×7 maze | 独立 BFS checker 确认为合法最短路；98/196/392 loops 输出一致；局部 runner 在第 22 轮检测完整状态相等 | 不代表所有迷宫或 GPU 稀疏执行正确 |
| 6 盘 Hanoi | 63 步合法且到达目标，达到最短步数；每动作 2/4/8 loops 输出一致 | 不代表百万步长期稳定已复现 |
| 32 bit parity | 输出与独立 bit 计数一致 | 单个输出不足以覆盖所有缓存错误 |
| 依赖链 | 输出 9，与独立求值一致 | 不能作为通用推理能力指标 |

这里使用的 checker 是独立算法，而非把网络自身输出再当标签。

### 6.2 更有价值的缓存故障试验

额外实现了**带完整 causal mask 的全序列重算参照**，与官方按 (loop,layer) 缓存的增量执行比较：

| 任务 | 前缀数 | loops | logits 最大绝对误差 | K/V 最大绝对误差 |
|---|---:|---:|---:|---:|
| 3 盘 Hanoi | 15 | 2 | 0 | 0 / 0 |
| 8 bit parity | 9 | 8 | 0 | 0 / 0 |

故意让不同 loop 共用 cache bank：

- Hanoi 有 6/15 个前缀的 argmax 偏离。
- 这个 parity 样例仍然通过输出比较。

因此，**测试最终答案正确，不等于缓存实现正确**。需要多任务、内部状态检查、故障注入同时存在。

还有一个直接影响测试设计的源码细节：官方 forward 在 caches=None 时不会自动补 causal mask。不能直接把这条路径当“因果完整重算 oracle”；本次参照显式构造了 causal mask。[W3]

### 6.3 建议形成的最小夹具集合

第一阶段仅保留四个小任务，不扩展成大 benchmark 平台：

1. **缓存坐标夹具**：相同物理权重，多 loop、多前缀；比较 logits、K、V 与完整重算。
2. **状态生命周期夹具**：固定边界 snapshot、执行分支、rollback、恢复后续；对错误边界和错误 pass 使用负控。
3. **停止夹具**：可达/不可达 maze、固定点、周期、预算耗尽、NaN；区分算法收敛与成功完成。
4. **精度夹具**：从 FP64 起，分别改变权重、activation、accumulator、KV、持久状态；定位首次偏离与阈值余量。

建议 trace 至少包含 input_hash、model_hash、mask、loop_index、layer_index、position、state_hash、readout、invariant_result、stop_reason。

这些夹具可以检查通用缓存与状态合同，也可以为 F04 的负控提供思路；它们不能代替 Qwen4 的真实 GDN/QSA/PLE 验证。不得为了接入 WSP，把当前 Qwen4 专用执行路径改造成通用 Transformer 编译器。

### 6.4 停止规则的严格边界

允许的终止原因分别记录：

- solved_verified：独立 checker 证实任务完成。
- exact_fixed_point：完整相关状态在同一确定性转移下精确不变。
- budget_exhausted：预算用尽；不能标成成功收敛。
- cycle_detected：重复状态形成周期；不是成功。
- numerical_failure：NaN、Inf、阈值失效或不变量破坏。

固定点证明需要把会变化的控制变量纳入状态，例如 pass embedding、剩余深度、位置、RNG、mask、读写游标。仅比较 hidden 或最终答案不够。若每轮转移是 F_t 而非同一个 F，即使本轮 hidden 相同，也不能推导下一轮不变。

Qwen4 上的 hidden delta、logit KL、margin、答案稳定性可以作为 D00 诊断信号，不能未经训练和闭环验证直接控制早停。

### 6.5 参数、精度和超大规模宣传的核对

对官方 NPZ 独立统计：

| 网络 | 完整 shape 参数数 | 非零参数数 |
|---|---:|---:|
| maze | 19,936 | 922 |
| hanoi | 427,654 | 3,686 |
| parity | 24,766 | 8,227 |
| chains | 4,763 | 698 |

非零参数数、dense 存储参数数、实际打包字节、激活/KV 与 FLOPs 应分别报告。Hanoi 的 3,686 是 nnz，不能与常规 dense 模型总参数量直接比较。

公开基础 runner 默认 FP64；扩展实现的 FP32 路径也对计算方式作了约束。部分 attention 分数可很大，低精度时需考虑相消和 softmax 饱和，不能从参数少推断 NVFP4 合适。[W3][W6]

超大迷宫采用特化执行方式，不能代表基础 dense runner。按 35 维状态计算，100,000×100,000 格仅一份 FP32 hidden 就约 1.4 TB；公开基础 run_grid 的位置表又有限制。本次没有审计或复现文章的大规模 frontier 执行器，不把其容量或时间转成 4090 承诺。[W1][W4]

---

## 7. 首要工程实验 A：多行 GEMV 的权重读取复用

### 7.1 问题与假设

当前 launch-invariant 路径让每一行维持相同求和方式，解决了 launch 长度改变结果的问题，但多行输入没有充分共享大矩阵读取。Q4-13 的 B8 verify 成本是直接证据入口。[E1][E2][E11]

假设：**让一个执行单元同时计算数个独立行，复用权重 tile；每行保持原来的归约分组、遍历顺序、FMA 与缩放语义。** 这样可能减少带宽需求，同时保留 C0 合同。

“一次读权重”是优化目标，不应在没有实测前理解为每个权重全 kernel 恰好只读一次。实际访问受 tile、CTA、cache 与矩阵形状影响。

### 7.2 最小实现顺序

1. 选择 profile 中真实占比最高的 BF16 GEMV shape。
2. 固定 B=2/4/8 的有限行数，尾行使用确定的 mask。
3. 在相同 lane 的累加序列中增加多个独立 accumulator；不改变每行输入维度的累加顺序。
4. 在 BF16 结果通过后，单独适配 NVFP4 的解码与 scale 顺序。
5. 接入 target verify；再验证相同算子能否帮助 draft，分别记录收益。
6. 完成后才讨论与 P1 Q8 路径结合。P1 量化不属于这个 C0 实验本身。

应检查：多行寄存器增加、占用率、shared memory、越界 mask、对齐、路由 id、weight id、零尾行与非连续 row。

**同矩阵是复用前提。** BF16 稠密投影的各行读取同一矩阵；routed-expert 的不同 (token,slot) 可能命中不同 expert_id，只有同一专家的行才能共享权重 tile。先测重合度和分组成本；若采用归组，scatter 回原 token/slot 后仍按原 route order 合并。仅保持每行点积顺序，还不足以证明整层 C0。

### 7.3 验收

- 与当前逐行 kernel 比较每行输出的原始字节；覆盖真实 shape、极值、随机输入及实际抓取输入。
- B=1 与原路径一致；B=2/4/8，以及最后不足 bucket 的尾块一致。
- P0 普通推理、Q4-12 的 j/k 矩阵、Q4-13 greedy E2E 都保持合同。
- 编译产物存在 sm89 cubin，运行 trace 命中新 symbol，资源不超限，无意外 LOCAL spill。
- 端到端独立确认：报告 verify、draft、整轮和输出 token 的净变化；只改善 microbench 不登记为系统收益。
- 最多两次有 profile 或错误定位依据的修正；若仍不划算，保留原路径并记 NO_BENEFIT。

与 P1 的关系：P1 的存储压缩可能同时降低读取量；将“行复用”与“权重量化”分两步测，才能知道收益与误差来自哪里。

---

## 8. 首要工程实验 B：用状态更新记录替代全网络重放

### 8.1 现有正确基线

Q4-12 当前方法：

1. 保存 GDN conv/SSM、PLE conv 与主机 PLE token history。
2. 验证 anchor + drafts。
3. 全接受直接保留结果。
4. 部分接受恢复 snapshot，然后把保留的 n=j+1 个 token 重新经过完整 target。
5. 从最后一次 launch 的前 n 行取 tap，写入 draft context。
6. QSA KV 与 indexer 通过边界可见性及后续覆盖规则保持语义。[E2]

这条路径已有通过和负控证据，应保留为参照及可回退实现。

### 8.2 不能只用两份状态交换

A/B 双缓冲只能保存验证前状态和整块验证后状态。若接受前 3 行、拒绝后 5 行，正确边界在块中间；两份端点状态不能自动恢复该边界。

完整保存每行全部状态可以解决问题，但会增加显存和写流量：

- 当前 snapshot 为 63.09375 MiB。
- B8 若保存 7 份额外完整前缀状态，约 441.66 MiB。
- B16 若保存 15 份，约 946.41 MiB。
- 这些只是状态 checkpoint，不含额外 scratch、metadata、Graph 池。
- 当前长提示实验只剩 936 MiB，且已不满足 1 GiB reserve；B16 全轨迹显然不适合直接加入该配置。

### 8.3 建议的保守 v0：保存状态更新所需输入

不首先重写 GDN 数学。每个 GDN visit、每个 verify 行记录：

- wqkvz 投影输出中供 conv_silu 读取的 pre-conv Q/K/V 三段：即 s.qkvz 每行前 8,192 个 FP32，不含 z。这是投影结果、卷积输入，不是送入投影矩阵的 s.inp。
- 原始 a/b 投影结果：当前共 64 个 FP32。
- 必要的 visit、行号、布局与 token 位置身份。

部分接受时恢复原 snapshot，用前 n 行记录复用当前 conv_silu → gdn_prep → gdn_recur 顺序。这样重新产生相同的卷积尾部和 recurrent state，但不用读取大投影、MoE、HC 和其他权重来重建这些输入。

PLE 记录其状态更新所需的 line 输入，调用现有 conv_state；主机 token history 按真实保留 token 推进。保留 verify 得到的前 n 行 draft taps，供最终 ingest 使用。

在当前 30 个 GDN + 1 个 PLE 的 trunk 下，按源码维度推导，紧凑记录约 **0.976 MiB / anchor-inclusive 行**：

| 验证块 | 状态更新记录推导 | 完整前缀 checkpoint 额外开销 |
|---|---:|---:|
| B8（当前 k=7） | 约 7.81 MiB | 约 441.66 MiB |
| B16（仅设计对比） | 约 15.62 MiB | 约 946.41 MiB |

前一列不含 metadata、对齐、可能新增的 QSA 边界记录和实现 scratch；draft taps 当前已有，但其生命周期必须延长到提交完成。**这只是容量推导，尚未实现或测得速度。**

### 8.4 充分性需要逐项证明

状态记录可行的理由，是 causal verify 中保留前缀的每个 visit 输入与逐 token 正确执行相同；若保存这些输入，再按原数学重做状态更新，应得到同一前缀状态。但这个推理只覆盖已证明的因果路径，以下全部要验收：

| 状态 | v0 的处理与证明义务 |
|---|---|
| GDN conv tail | 记录 pre-conv 输入，恢复旧 tail 后按 n 行更新 |
| GDN recurrent matrix | 使用相同 prep/recur 顺序、精度与初态；不是只存最终矩阵 |
| PLE conv | 记录实际 line 输入，按原 conv_state 更新 |
| PLE 主机 token history | 恢复 b 的历史后只追加保留 token；不能残留拒绝 token |
| QSA K/V | 保留前缀行的值必须未被覆盖；拒绝行由 visible length 遮挡 |
| QSA raw ring / block key | 检查 wrap、压缩块边界、后续覆盖前读取；若现有不变量不足，补最小边界记录 |
| DFlash target taps | 保存 verify 前 n 行，不依赖已经被 state replay 覆盖的 scratch |
| DFlash context ring | 只 ingest 保留前缀一次，记录正确起始位置 |
| 位置及事务元数据 | n 包含 anchor；bonus 尚未消费；边界一致 |
| 异常状态 | 任何恢复、更新、ingest 失败不得返回可继续使用的半提交会话 |

特别要注意：GDN 的局部充分性并不能证明整个 Session 充分。仅跳过 full replay，会顺带跳过 PLE host history、QSA 边界更新或 tap 重建；这才是这个优化最容易出错的地方。

### 8.5 全接受快路径和故障原子性

每轮 verify 记录状态输入也有成本。优化必须同时报告：

- 所有轮次的记录写入开销。
- 全接受轮次是否因额外记录明显退化。
- 部分接受各 n 的恢复时间。
- full replay 与 state-only replay 的总均值、P95 和最终 ms/token。

当前 commit 的代码先推进 StateTxn，再恢复/重放，最后 feed_draft。静态审计发现：draft ingest 若中途写入 context 后失败，外层未见覆盖整个提交过程的统一 poison guard。**这是需要增加验证的故障边界，不是已复现的线上 bug。**

建议使用覆盖 target 状态恢复、PLE 历史、draft ingest 的 fail-stop 提交范围：开始后先标记不可继续；全部成功后才对外发布成功并清除故障标记；失败则 reset 后恢复使用。异步 CUDA 错误也要由合适的完成检查进入相同边界。无需在热路径复制整份 draft 来伪装强回滚。

### 8.6 有区分力的负控与采用门

继续复用 Q4-12 的 k=1..7、j=0..k、显式 rollback、后缀比较，再增加：

- 错误地把 n 写成 j，漏掉 anchor。
- 使用错误 visit 的记录或共享不同 pass 的记录。
- 记录 post-conv 替代 pre-conv，而恢复路径仍按 pre-conv 使用。
- PLE history 保留拒绝 token。
- tap 前缀使用最后一行或旧轮数据。
- QSA c=4 所有余数、稀疏边界 6,144、raw ring wrap、跨 block 后拒绝。
- draft ingest 第一步 / 中途 / 最后一步故障，验证会话不可继续。
- reset 后恢复原确定性结果；错误会话不能偷偷继续输出。

门：状态与后缀满足 C0；峰值符合原 reserve；端到端净收益在独立样本中成立。若 QSA 边界无法证明，则局部保留必要重算或维持完整 replay，不用未经证明的游标截断替代状态恢复。

## 9. P1 与显存：把数值变化和执行优化分开

### 9.1 P1 白名单已经存在，缺的是 Session 落地与验收

当前 memory.rs 中 P1 的 Q8_0 白名单包括 GDN qkvz/out、QSA、shared expert gate_up/down、PLE 投影、LM head 等指定矩阵；router、shared-expert gate、GDN a/b、全部 HC 保持 BF16。这个规则已经修正过，不能按早期“整组全部 Q8”的方案重做。[E6][E7]

建议落地顺序沿用 P01 的风险原则：

1. 固定当前 NVFP4 experts、tokenizer、base revision 和其余计算。
2. 按明确 tensor 白名单接入已存在的 Q8 路径。
3. 分别核对存储布局、scale、加载转换、实际命中 kernel。
4. 比较 P0 与新 profile 的数值、路由、NLL 和任务；新 profile 使用独立身份。
5. 在新 profile 内重新验证 plain/spec 的同目标正确性。
6. 实测释放空间能否覆盖 draft、状态记录、Graph 或更长上下文；不把理论字节差直接视为可用显存。

多行 GEMV 可以先在 P0 证明执行等价；P1 是独立数值路线。只有两项分别过门，才测组合。

### 9.2 完整峰值账本

现有状态账本已通过，继续补齐以下分项：

| 分项 | 要记录的量 |
|---|---|
| CUDA context / module | 初始化、模块加载增量；注明已计入总峰 |
| 权重 | 目录逻辑字节、实际 device allocation、padding、scales、转换临时峰 |
| embedding / PLE 主机表 | RSS、mmap、page cache、pinned bytes、行缓存 |
| 固定 plan 状态 | 各 visit 的 KV、indexer、conv、SSM、PLE |
| 事务 | snapshot、tape、临时 logits、pending/taps |
| draft | 权重、context ring、workspace、target feature buffers |
| 图执行 | 实例数量、私有池、地址保留、捕获临时空间 |
| scratch / allocator | shape-dependent workspace、对齐、碎片与生命周期重叠 |
| 运行高水位 | prefill、首次 verify、steady state、reset / recapture / load 的最大值 |

总量应由分项加和与 cuMemGetInfo 阶段差交叉检查；nvidia-smi 采样只提供辅助峰值，可能漏掉短暂高水位。既然实际峰值已含 context，就不能再重复扣一次估计的 context reserve。

新 B8 状态记录约 7.81 MiB；用当前 936 MiB 剩余对比 1,024 MiB reserve，至少需要先释放约 **95.81 MiB + 对齐 / 波动余量**，才能在相同口径下维持原门。不是“只增加 8 MiB 就可以忽略”。

### 9.3 Loop 额外状态的容量阶梯

按现有代码，仅 T3 相对 T1 的额外 KV/block key/GDN 状态为：

| context capacity | 额外状态推导 |
|---:|---:|
| 8,192 | 186.25 MiB |
| 16,384 | 322.25 MiB |
| 32,768 | 594.25 MiB |

这不包含完整 sidecar、scratch、Graph、draft 和运行分配差。R01 的 16K T3 峰值约 23,302 MiB，较大 tmax 的记录约 23,384 MiB；这些是对应无 draft 组合的既有结果，不证明 T3 + DFlash + 长上下文可用。[E1][E6][E13]

主机侧也要独立预算：64GB RAM 不代表可以同时常驻完整 BF16 大模型、NVFP4 副本、训练 optimizer 和所有 CPU 参考。需要参考高精度权重时，优先按层/捕获输入流式检查或使用已有合格输出；完整加载必须先算实际 RSS。

---

## 10. 条件性工程优化：按实际成本选择

### 10.1 GPU greedy 决策与紧凑回传

当前 target verify 的完整 logits 回主机，CPU 决定最长接受前缀。可以在 greedy 语义下研究 GPU argmax、前缀比较与紧凑结果回传；这是较小的执行优化，不需要先完成随机 rejection sampler。[E2][E10]

门：

- argmax tie-breaking 与当前 CPU 完全一致。
- NaN/Inf 的拒收方式明确。
- 比较每行 token、接受位置、bonus 和边界。
- 只回传 compact 结果时，保留可开启的完整 logits 诊断路径。
- CUDA Events / host wall 拆出 D2H 与同步成本，收益不足则不增加常驻复杂性。
- 将 sampler 或 selection 计算移到 GPU 后，仍把状态提交失败处理作为同一轮结果发布条件。

### 10.2 Qwen4 的 CUDA Graph 接线

复用 crates/gpu/src/graph.rs 和 Inkling 的既有图管理经验。先确认 launch/host 开销占比，再接 Qwen4；不把 Graph 当所有问题的默认答案。[E14]

实现约束：

- snapshot、tape、taps 和工作区在捕获前分配完成，避免捕获期间的 lazy allocation。
- 先固定少量 bucket，例如 plain decode 与当前 B8 verify；需要时再增加 B2/B4。
- host PLE 查表和 token 依赖不能假装消失。可把 host gather 放在图外，写入生命周期固定的 staging buffer；GPU 图读取稳定地址。
- 指针、capacity、layout、kernel ABI、plan、dtype、draft/tap geometry 变化时正确失效。
- token position 等动态标量可以通过稳定地址更新，不必为每个位置建图。
- full-accept 与 partial-commit 路径分清；不无限扩张“B×T×capacity×sampler×profile”的笛卡尔积。
- 既有异步、跨 stream 和 capture 限制继续有效；遇到不支持的操作回退 eager，不为捕获改变状态语义。

验收：eager/graph C0；reset、重新绑定、取消、错误回退后正确；图池纳入 peak；最终按 profiler 关闭后的实际任务比较。

### 10.3 MoE 归组：先问有没有可复用的权重

当前 MoE 以 token-major 的 (token, top-k slot) 展开行，再按 route order 合并。专家归组只有在多个行命中相同 expert 时才能复用该专家的矩阵。[E2]

最小观测：

- 每轮路由总数、unique expert 数、每个 expert 的行数直方图。
- 不同 B 与提示类型的重合度。
- grouping、gather、scatter、combine 的净成本。
- kernel 有效矩阵尺寸、资源与实际 DRAM 行为的可得代理指标。

第一版仅在当前 verify 块内归组；scatter 回原 token/slot 后仍按原 route order 合并。不得跨尚未满足依赖的 Loop pass 或未来 token 排序。若排序开销抵消复用收益，维持原布局。

### 10.4 HC、PLE 与局部融合

HC 当前包含 rms_groups、低秩投影、hc_mix、sublayer、hc_inject。可以融合已证明可合并的局部算子，但需保留：

- residual stream 的物化语义与精度。
- draft 读取的 attention-input taps。
- dump / teacher / probe 的观测点。
- 相同的 scale、norm、gate 计算与 FMA 顺序。
- sm89 寄存器、shared memory 和 occupancy 约束。

PLE 的主机供给只有在 trace 证明 PCIe、缺页或同步是热点时才启动 P05。优先比较页缓存命中、pinned staging、有限预取，而非先把整个大表搬到 GPU。

这里有三种容易混淆的“n-gram”：

1. **PLE n-gram 表**：目标模型的一部分，变化会改变 target。
2. **n-gram proposal**：候选生成器，必须经过 target verify。
3. **未来可编辑记忆 / retrieval**：改变输入或模型架构的独立研究。

三者不能共用“替换 n-gram”这个模糊任务名。

### 10.5 L2 留存提示：后置的小实验

NVIDIA 文档中的 persisting access policy 是优先留存提示，不能保证把指定状态永久锁在 L2。[H3]

实验前查询并记录 l2CacheSize、persistingL2CacheMaxSize、accessPolicyMaxWindowSize，设置后读回实际值。对 Graph 使用相应 kernel-node 属性或验证 stream 捕获语义，不假定普通 stream 设置自动覆盖所有图节点。

建议只比较：

- off；
- 一个明确的连续热点窗口；
- 两三个由容量约束支持的 window / hitRatio 组合。

hitRatio 是策略参数，不是测得的 L2 命中率。无 NCU 权限时用端到端 wall、CUDA Events、可得 trace 和关闭/开启消融作判据，不以改驱动获取计数器为前提。若收益小于噪声、伤害真实 target→draft 序列或长上下文 P95，结束该实验。

---

## 11. 投机解码后续：先改善成本，再决定控制策略

### 11.1 Q4-14 对照卡沿用原计划

现有对照卡的 arm 是无草稿、MTP、DFlash2，长度为 1K / 4K / 32K / 65K。MTP 还需要 Q4-13M 的实际实现；任何 arm 容量不足应诚实记 BLOCKED 或该档不可用，不通过换 target 或换精度制造表面可比性。[E1]

对照固定：

- 同一 target、tokenizer、输入字节与输出上限。
- 同一量化 / KV / sampler 身份。
- 冷 prefill、prefix-cache 命中与 warm decode 分开。
- TTFT、decode ms/token、总 wall、byte/s、峰值、每轮 verify、平均有效提交长度。
- DFlash2 用同一长提示按上下文位置分段，分离“窗口效应”和“内容变化”。

原台账已有动态 draft 深度候选；本文只补充成本依据，不现在确定默认 k、4K 切换阈值或默认草稿。

### 11.2 控制策略的目标函数

对于候选长度 k：

**净收益(k) = plain 执行相同已提交 token 的成本 − 本轮实际总成本(k)。**

控制器要考虑：

- 接受长度分布，而不是单一平均值。
- draft、verify、状态提交、ingest、host 同步各自成本。
- context 长度、target profile、draft 身份。
- 连续负收益后的回退、再探测成本与迟滞。
- EOS/输出上限导致的截尾观测；不能把截尾当真正拒绝。
- workload 漂移与数据量不足时的保守选择。

先对照固定 k 和 plain；既有 Policy 可复用，但不能把其他模型上已实现的 Policy 写成 Qwen4 已接通。控制器独立确认没有净收益，就继续使用固定策略。

### 11.3 草稿量化与词表选择

先测完整草稿成本，尤其 target→draft 后的冷权重读取。量化 head、压缩 draft 或候选词表分别做消融，记录：

- 提议路径和接受长度的变化。
- draft 本身加速及 target verify 次数变化。
- 显存释放是否使更好的 target / context 成为可能。
- 代码、中文、JSON 和稀有 token 的失败模式。

仅改变 proposal，且 verify 精确正确时，可以保持同一 target 的生成语义；如果改的是 target 共享 LM head，就属于新的 target 数值 profile，必须一起更换 plain 参照。

### 11.4 随机采样：单独的正确性工程

当前 Q4-13 证明的是 greedy，不自动覆盖温度采样。若采用标准 speculative rejection，真实条件 proposal 为 q，目标为 p，候选 x 的接受概率为 min(1,p(x)/q(x))；拒绝后从归一化的正部 max(0,p−q) 采样。[S1]

实现前必须明确：

1. p/q 都是实际采样用的分布，包括 temperature、top-k、top-p、penalty、grammar 和处理顺序。
2. 并行 draft 需要给出真实 proposal 过程在已提议前缀下的条件 q；不能用不相干的 raw softmax 代替。
3. **Top-16 shortlist 可以定义合法 q。** 前提是在这 16 个候选上按真实概率归一化，其他位置 q=0，并保留完整目标分布的 residual。不能偷偷把 p 也截断到 shortlist。
4. 确定性 n-gram 候选可以视为 delta proposal，但必须使用对应算法；“候选等于 target sample 就接受”的耦合方法和标准 rejection 分开实现、分开命名。
5. q(x)=0、极小概率、p=q、浮点残差与归一化失败要有明确处理，不能任意加 epsilon 改变分布。
6. RNG 分为 draft、accept、residual、bonus 等命名空间，绑定请求与位置；回滚不得产生错误的随机数相关性。
7. 两种分布等价的算法不一定在相同 seed 下输出相同 token；只有约定相同随机耦合的两条实现，才以同 seed 字符串一致作门。
8. LoopCD、动态深度或 target KV 精度变化后，p 的身份也变化，必须更新参照。

**当前实现的特别边界：** DFlash2 的 df2_select 是确定性的 greedy selector walk；在固定条件下，当前实际 proposal q 是所选 token 的 delta 分布。给 top-16 的候选 logits 另做一次 softmax，并不会把它变成当前算法实际使用的 q。若未来采用 shortlist 概率 proposal，必须真的按包含 selector / 已提议历史条件的 q 抽样和记录，再用该 q 验证。[E9][E10]

验证顺序：小词表穷举概率关系 → 带约束的合成分布 → 随机统计补充 → 真实模型质量与状态事务。统计吻合只能提供额外证据，不能替代实现分布恒等式和状态正确性的检查。

此线继续后置，不成为当前多行 GEMV / commit 优化的新依赖。

---

## 12. Looped-Qwen4：从实现复现走向可信能力结论

### 12.1 如何准确理解 R01

R01 的初始 S5 门在 v207 失败，v208 用修订的路由翻转判定重新检查后 PASS。必须同时保留原始失败、修改理由、修订合同和完整数据。[E1][E13]

已观察到某些 router 专家分数差仅约 2.8e−5 或 5.4e−6。局部微小误差可能触发不同专家，再在自由运行中放大。修订合同利用 teacher-isolated 误差等证据辨别这类情况。

正确表述是：

- T1 的 trunk bypass 有逐位门。
- T2/T3 有参考、launch 不变与状态覆盖证据。
- R01 的修订 PASS 不等于全体自由运行轨迹逐位一致。
- 小 teacher-forced 误差支持“局部实现误差很小”，不能单独证明每一个后续偏离都由某次 router tie 导致。
- 这不构成任务质量提高的证据。

### 12.2 R02：分开执行误差、量化误差和循环信号

定义三种对象：

- 同一已量化权重 / 同一计划下，高精度或独立参考与 GPU 的差异：**执行保真**。
- 相同模型结构下 P0/P1 或 BF16/base 的差异：**数值 profile 误差**。
- 同一 profile 下 T3−T1 的差异：**循环信号**。

先在独立 pilot 上测这些量，再冻结正式门，避免看到正式结果后调整阈值。

建议记录：

| 层面 | 指标与用途 |
|---|---|
| 局部算子 | 相同输入下的绝对/相对误差、finite、margin |
| router | 同一输入的完整路由集合、分数差、第一次翻转位置 |
| 循环 | 每 pass hidden / coda / logits 改变量与噪声底 |
| 概率 | 全词表或精确目标 token NLL；不要用 top-k 近似冒充精确 NLL |
| 状态 | 独立 pass 的 GDN/QSA/PLE；chunk、launch 和事务边界 |
| 闭环 | 固定输入后缀与自由生成分别比较；保留完整样本 |

“误差 / 循环信号”的分母很小时，不报告夸大的无穷比值，也不删样本。设定事先冻结的噪声底；信号低于可辨别范围时标为不可辨识，并同时报告绝对值。

若 profile 误差已经与循环信号同量级或更大，不宜继续宣称“作者的微小 Loop 增益被保真迁移”。应先检查敏感矩阵、sidecar、norm、gate 精度与实际任务，不用扩大 T 掩盖问题。

新增路由日志只服务未来 R02 合同；不追改已冻结的 R01 结果。

### 12.3 R02 的事务与状态组合门

固定 T 的 plain 正确性只是第一层。计划按现有 R02 范围验证：

- 同一固定 T 下 prefill / decode / 不同 chunk 切分。
- 所有重复 visit 的状态槽独立，reset 后无旧 pass 残留。
- T2/T3 的接受 / 拒绝边界与前缀恢复。
- QSA sparse、ring wrap、PLE 单次注入等边界。
- 不同 T、不同 sidecar 或 plan 的状态不得互相恢复。
- WSP 小夹具可以辅助查错，但真实模型门仍由 Qwen4 参照承担。

Looped + DFlash2 目前被入口拒绝。R02 的状态合同与 S00 的 draft 接线是不同门，不能通过取消 guard 跳过后者。

### 12.4 R03：能力基线应回答三个问题

1. **同一 target profile 下，T2/T3 是否提高任务成功率？**
2. **增加的能力是否值得额外 wall time、TTFT、显存和能耗？**
3. **在相同时间预算下，Loop 是否优于 T1 的多次尝试、反思或工具使用？**

评估复用 XM / 现有任务合同，不另造大平台。建议按阶段：

- 12～24 题 smoke：检查题目格式、评分器、超时、资源、输出截断。
- 24～48 个开发样例：定位哪类题可能出现修复或破坏，仅用于筛选假设。
- 新的独立确认集：事先冻结题目、hash、评分规则、预算与比较方式；规模按需要检测的效应和实际预算确定。
- 数学、代码、中文和长上下文分别报告，不只看 macro 平均。
- 代码包含用户关心的 Java / Python，使用实际编译或测试通过率；固定工具环境。
- 同题成对比较，给出 bootstrap 或适当配对区间；保留失败、超时与无效答案。
- 小规模确认集不能可靠区分很小的百分点差异；区间跨零就报告“不足以判断”，不宣布稳定提升。

现有 LPW07 的 768 题封存确认集不用于开发、挑参数或新路线的反复筛选。[E1][E7]

成本至少给两张表：

- 固定输出/尝试次数：看增加深度的直接效果。
- 固定总 wall / 预算：看真实使用价值。

R01 导出和 dump 过程的 27.9 / 40.2 / 51.1 秒不能当生产 T1/T2/T3 延迟；新性能卡要在关闭 dump/probe 后独立运行。

---

## 13. 动态深度、LoopCD 与训练：保留路线，避免重复失败

### 13.1 请求级选 T 比 token 级早退更适合第一步

在请求开始前选择 T1/T2/T3，固定 plan、sidecar、cache 身份，再做完整 prefill。这可以复用已有合格档位，容易计量和回退。

token 级早退则存在历史问题：某些深度未处理先前 token，之后恢复更深层时缺少该深度的 KV/GDN 历史；T 变化还可能改变 pass/rem 门。可选方案包括：

- 始终维护最大深度状态，只选择读出位置：通常省不了主要计算。
- 补算缺失历史：必须把补算时间计入。
- 训练显式支持缺失 / 共享 / 压缩状态的新模型：属于 C2。
- 定义新的动态目标：重新验证质量和投机 target，不称为固定 T 的无损优化。

WSP 的精确固定点不能替代这些历史语义。先做 D00 shadow 诊断，确保 probe 不污染状态；再评估请求级路由。只有明确价值后才进入 D02 的 token 级闭环。

### 13.2 LoopCD 的历史必须保留

用户已有 T58 的 LoopCD / shallow extrapolation 实验。v159 的浅层 hidden 外推实验为 FAIL；独立的 token 级早退实验为 HOLD。两者不能混写成同一个“早退失败”。不能再次把同一个外推假设当全新路线。R17 的浅态复制 NO_GO 也不能通过改名重开。[E1]

同时，旧失败针对具体模型、具体深度与外推方法，不证明所有完整深度后的 contrastive readout 都无价值。未来 D01 应区分：

- 完整 T3 后的 LoopCD：改变最终 target 分布，主要考察质量。
- 用浅层估计更深层输出：试图省计算，需要预测误差与闭环历史门。
- 跨 pass 复制 recurrent / KV：改变状态语义，需要独立模型和训练证据。

当前 Qwen4 loop_ref 非零 loop_cd_omega 会报错。若以后接入，定义公式、参考 readout、omega、应用位置、norm、target identity 和 sampler；不得沿用 trunk 或 LoopCD-off 的正确性回执。[E4]

### 13.3 训练路线的触发条件

沿用 T00→T01→条件性 T02/T03：

- R03 给出明确能力缺口或迁移失败信号。
- T00 先做 tiny 梯度、真实几何短序列单步、device/host 峰值、导出前后对照。
- GPU 资源 pilot 仍使用既有 **2–4 GPU·h 上限**，只在原计划轮到该阶段时执行。
- Phase A 优先维持 zero layer-LoRA 的 clean 设计；不能因增益不显著直接扩大 rank、全模块 LoRA 和数据量。
- 当前 loader 拒绝未折叠的非零 LoRA B；Phase B 必须明确 per-pass 适配器的执行与导出方式，不能把“先 fold”理解为当前 Session 已支持任意 per-pass folding。
- 训练峰值包含激活、optimizer、梯度、checkpoint、重计算与 host offload，不能按 adapter 文件只有几十 MB 估算。
- 自有数据与独立确认集重新冻结；不污染既有 LPW07。

**per-pass LoRA 的工程选择：** 当前 checkpoint 结构允许 core 各 pass 的适配器不同，Session 却仍按 weight_layer 复用同一个物理 W；一个 W 无法同时表示不同的 W+ΔW_p。未来只能明确选择运行时 LoRA、按 pass 独立物化权重并扩展映射/显存账本，或约束所有 pass 共用同一增量。折叠到量化权重还涉及重新量化与保真门；这些都不是当前 zero-B 资产验证已经覆盖的能力。[E2][E4]

LoopedWSP 可以启发小型可验证任务或辅助课程，但其“写权重”过程不替代 Qwen4 的适配训练，不是绕过 T00 的理由。

---

## 14. 长上下文与精度阶梯

### 14.1 保持原 200K 目标和阶段门

沿用 QX-01 / P04 的容量路线，先合格的短档，再逐级扩展 32K、64K、128K、200K；Q4-14 的 65K 对照按其自身合同执行，不因本文强行统一两种标记。具体 token 数以每份冻结合同为准。

每一步分别回答：

- 配置能否装入并满足 reserve？
- prefill / decode / verify / restore 的实际峰值是否一致？
- QSA 选择和 block 边界正确吗？
- NLL、检索、长后缀与实际任务是否保持？
- 同一长度下 draft 的成本与收益如何变化？
- T1 通过能否迁移到 T3？答案必须由对应组合验证。

不尝试一次跑完 T×profile×KV×indexer×draft×context 的全组合。先固定其余维度，找到单项可行档，再测最有价值的组合。

### 14.2 KV / indexer 精度分开变更

P2 的 KV 与 indexer 低精度仍是计划能力。建议按现有 P04：

1. 保持 target 权重与 plan 固定。
2. 先做单独 KV 精度变化，核对 scale / format / 读写。
3. 再单独改变 indexer，观察选块差异及边界。
4. FP8 合格后才判断 NVFP4 是否值得。
5. 独立测 T3 和事务恢复，不用 T1 结果代替。
6. 如果必须接受近似，登记独立 profile 和质量影响。

Perence 对某种 KV 精度的宣传性判断不构成取消本项目既有路线的证据。

### 14.3 不同精度 / 深度的状态不能隐式混用

prefix cache、恢复点和 Graph 生命周期至少受到以下身份约束：权重与量化、adapter、plan / T、KV/indexer 布局、位置编码、target sampler 所需状态、实现 ABI。

出于容量切换 T3→T1 或 P0→P1，应在新请求 / 明确重建边界完成。不得同一会话中静默换配置后继续消费旧状态。

---

## 15. 低优先级方向及明确的停止条件

### 15.1 WSP 作为工具模块

可以探索“Qwen4 识别结构化任务→专用算法模块→独立 checker→自然语言整理”的工具路径，但先用普通 CPU 算法作为基线。

比较时包含解析、编码、模型 / 程序生成、验证、数据搬运、GPU 唤醒和回传成本。若 BFS、Hanoi 或约束求解器已能更便宜可靠地完成任务，就使用普通算法；WSP 的存在本身不是部署理由。

只有出现可重复的部署需求，例如统一神经执行环境、可打包的微型规则网络、可验证的模型程序生成，才继续投入。此项不接入当前 Qwen4 forward，也不占用主线 GPU 窗口。

### 15.2 权重预打包与冷启动

若实际服务重启频率、权重转换或 H2D 是明显成本，再研究预打包。缓存身份含 checkpoint hash、量化/scale、架构、kernel ABI、tile/layout 和版本；错配必须拒绝。

报告总冷启动、IO、转换、H2D、draft boot、cache hit 分项。热 decode 路线未稳定前，不为文章的冷启动估算投入大量工程。

### 15.3 局部形式验证与搜索

沿用 Q4-LN、V00/V01 的可选定位：

- 一次只针对一个小算子/状态转移。
- 写清 shape、精度、溢出、host 前置条件和可信计算基。
- WSP 的已知算法轨迹提供测试参照，不自动等于形式证明。
- 已有独立 checker 优先；不把构建通用证明系统作为主线门。
- 搜索候选仍受原预算与真实端到端确认限制；不能以自动生成很多 kernel 绕过“每个假设最多两次有依据修正”的纪律。

---

## 16. 实验合同、观测与采用规则

### 16.1 冻结与身份

新实验在跑正式数据前冻结：

- 对应原任务 ID、目标假设与变化项。
- engine / lab commit、binary hash、实际命中 symbol、编译与硬件环境。
- 权重、量化、adapter、tokenizer、plan、draft、sampler 身份。
- prompts / token ids / 数据集 hash、输入长度、输出限制、seed。
- correctness 门、性能门、资源门、停止门、最大尝试数。
- 计时边界、warmup、重复方式、异常 / OOM 处理。
- 原始产物、检查器及报告的保留位置。

沿用 RunReceipt v1 与现有 Q4 JSON。需要统一时做兼容 importer 或增量字段，不让历史回执因新 schema 无法读取。[E15]

### 16.2 推荐的回执增量字段

以下为设计清单，不表示当前 schema 已有这些字段：

| 字段组 | 建议内容 |
|---|---|
| identity | source / binary / weights / tokenizer / plan / state schema / draft / sampler |
| execution | eager/graph、kernel profile、B、固定 T、capacity、tmax |
| token accounting | anchor、proposed、accepted drafts、consumed rows、bonus、实际输出计数 |
| timing | wall、draft、verify、snapshot、restore、state replay、ingest、D2H、host gap |
| memory | context、weights、state、snapshot、tape、draft、scratch、graph、measured peak |
| correctness | bytes / state / route / output 比较、首个差异、负控是否命中 |
| outcome | PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED，及证据路径 |

正式台账状态只使用既有词汇，不新增含糊的“基本通过”“准 PASS”。

### 16.3 性能实验设计

先分离变化，再组合：

1. 原始 baseline。
2. 仅增加记录但仍 full replay：测 logging 税。
3. logging + state-only replay。
4. 仅多行 GEMV。
5. 两项分别通过后组合。
6. P1、Graph、GPU selection 分别加入，不一次混入多个变化。

对同一提示做配对、交错顺序运行；有可得 thermal/power 只读记录，但不改功耗墙、时钟或驱动。重复次数用 pilot 方差决定；可从至少 5 个配对重复起步，区间仍不清楚则报告无法区分，不无限跑到出现显著结果。

**尾延迟口径：** 下述采用门的 P95 默认指冻结负载上的请求级端到端延迟；若要考察 TTFT 或单 token 延迟，另列门与样本单位。每轮 / 每 token 观测不是独立请求样本，不能用它们虚增尾部置信度。5 个配对重复只适合初始筛选，通常不足以支撑 P95 变化5%的判断；样本不足时仅描述观测值，不据此宣布尾延迟门 PASS。区间估计保留同一提示内的相关结构。

指标：

- 主要：整任务 wall、实际新增 token / wall、正确完成任务数 / wall。
- 次要：TTFT、P50/P95、byte/s、接受分布、stage timing、峰值。
- 分组：全接受 / 部分接受、短 / 长、代码 / 中文 / 数学。
- 每条失败与超时保留；不只汇总最快提示。

### 16.4 建议采用门

以下是**未来实验的建议初值**，不是修改任何已冻结门：

| 变更 | 正确性门 | 收益 / 资源门建议 |
|---|---|---|
| C0 小改动 | 对应逐位与状态合同，所有关键负控命中 | 端到端中位收益≥3%，配对区间支持正收益；P95 不恶化超过5% |
| 新复杂 kernel / 融合 | C0 或明确 C1；实际 symbol 命中 | 目标负载净收益≥5%才考虑维护；资源不超限 |
| state-only replay | 三方前缀状态、后缀、draft context 一致 | 包含日志税后整轮有净收益；满足既有 reserve |
| P1 / KV 数值 profile | 冻结数值、路由、NLL、任务门 | 在质量边界内提供明确容量或速度价值 |
| 自适应 draft | 同一 target 正确 | 胜过固定策略与 plain；不是仅高接受率 |
| Loop 能力 | 新独立集、成对区间、无数据污染 | 明确任务增益及等时间预算价值 |
| L2 / 冷启动 / WSP sidecar | 对应正确性 | 没有真实使用收益就保持关闭 |

小于阈值并非“代码错误”，可以登记 NO_BENEFIT；复杂度和维护成本也是采用决策的一部分。正确性失败不能用速度抵扣。

### 16.5 停止与回退

- 出现未解释的状态污染、错误 target 身份或回执缺失：停止该候选。
- 首次出现非预期数值差异：定位最早差异；不继续扩展性能实验。
- 两次有因果依据的修正仍未过门：结束当前假设，保留失败证据。
- 显存 reserve 不足：缩小允许实验档位或等待已规划的空间优化。
- 未证明价值：保留旧路径作为默认，不让试验开关悄悄变成默认能力。
- 当前主线推进不依赖本文件的 WSP 或远期实验是否完成。

## 17. 后续工作卡：映射现有台账，不增加第二套队列

### 17.1 使用方式

PW 编号仅用于讨论本文。实际执行时，把选中的合同与设计挂到对应原任务下，继续由 07_tasks.md 记录状态和原始证据。**本次只完成研究文档，不登记这些卡为正式任务、不修改它们的原优先级。**

下列资源数字都是未来 pilot 的建议上限，用于防止开放式探索；不是已批准的新增 GPU 时间，也不是要求抢占现有窗口。单卡实现工期受代码差异影响，先完成 CPU 合同和容量审查，再由原队列安排有限 GPU 验证。

### 17.2 全部工作卡索引

| 本文索引 | 原台账归属 / 对应路线 | 首要目标 | 激活时点 |
|---|---|---|---|
| PW-00 | F03、P00、NISA-01、T63/XM | 成本与完整峰值账本 | 沿用当前性能阶段 |
| PW-01 | F04 / V00 的可选参照材料 | WSP 独立小型 oracle | 可在控制环境独立准备 |
| PW-02 | F02 / F04 / V00 的可选负控 | 缓存与状态生命周期 | PW-01 后，不阻塞主线 |
| PW-03 | V00、D00 的方法参考 | 精度与终止条件 | PW-01 后，可选 |
| PW-04 | Q4-14 既定性能前置、P00/F04/QX-05 | 多行权重复用 | 按 v210 原顺序 |
| PW-05 | Q4-12/F02 的优化、Q4-14 既定前置 | state-only commit | 按 v210 原顺序 |
| PW-06 | P01/QX-05 | Q8 白名单 Session | 原 P1 阶段 |
| PW-07 | P03、F04、Q4-14 性能材料 | GPU greedy 与 Graph | 观测到相应成本后 |
| PW-08 | P02/P03/P05、QX-05 | 选择一个真实热点做局部优化 | P00 指向该热点后 |
| PW-09 | P00/P03 的可选实验 | L2 留存策略 | 硬件能力和热点同时成立 |
| PW-10 | Q4-14、Q4-13M、S01～03 | 对照卡与 draft 控制 | 既定性能前置完成 |
| PW-11 | R02 | Loop 保真与状态 | 按现有 R 线继续 |
| PW-12 | R03、XM | Loop 能力与等预算价值 | R02 对应门满足后 |
| PW-13 | S00 | 固定 Loop target 的 draft | T1 spec 与 R02 Txn 之后 |
| PW-14 | S00 / Q4-14 之后的采样扩展 | 精确随机投机 | 合格 greedy 成本基础之后 |
| PW-15 | P04、QX-01 | KV/indexer 与长上下文 | 有实际容量需求时 |
| PW-16 | D00～03、T58/R17 历史约束 | 动态深度与 LoopCD | R03 后，有诊断信号 |
| PW-17 | T00～03 | 训练资源与适配 | 原训练阶段 |
| PW-18 | V00 / A00 的远期研究材料 | 算法模块工具化 | 有具体业务需求时 |
| PW-19 | P00 / A01 的可选交付材料 | 冷启动与预打包 | 真实启动成本显著时 |

“对应路线”不表示原任务原文已经包含全部新设计。若未来需要扩展范围，按既有台账流程增补合同，不靠本文件自动改变原任务定义。

### 17.3 具体工作卡

#### PW-00：成本与完整峰值账本

- **假设：** 当前主要成本可以由实际 stage、symbol 与内存分项解释，后续优化可在同一口径比较。
- **进入：** 使用最新合格 binary / profile / prompt；复用 NISA 和 RunReceipt。
- **最小工作：** 导入 Q13 / F03 原始回执；增加缺失分项；精确区分 verify、replay、ingest；保留现有数据。
- **交付：** 一份成本瀑布表、全峰值对账、未解释差额与固定身份 manifest。
- **pilot：** CPU 整理优先；若需要新增 GPU trace，放在原窗口，首轮≤30分钟；最终速度关闭 profiler。
- **停止：** 有无法解释的 target 身份或分母差异时，不进行后续收益比较；不因缺 NCU 而改驱动。

#### PW-01：WSP 独立算法参照

- **假设：** 独立算法标签和逐轮 trace 能发现仅看最终答案会漏掉的运行时错误。
- **进入：** 固定已审查的 commit 与权重 hash。
- **最小工作：** 整理本次四个小例及 cache/full-causal 对照；使用独立 BFS、Hanoi、parity、chain checker。
- **交付：** 输入、逐轮状态、checker、源码 manifest、运行环境、失败样例。
- **pilot：** CPU-only；本次基础复现已完成，未来扩展上限半天工程整理，不使用用户 4090。
- **停止：** 不扩展为通用编译器或大规模 benchmark；出现 oracle 共享同一 bug 的风险时先重做独立参照。

#### PW-02：缓存与状态生命周期负控

- **假设：** loop alias、旧 epoch、错误边界和分支残留能被专门夹具稳定发现。
- **进入：** PW-01；无需等待 Q4 性能任务。
- **最小工作：** snapshot/restore/fork/reset；正确 cache 与错误共享 cache；固定点与最终输出分开比较。
- **交付：** 故障→预期失败信号的矩阵；哪些负控会被 parity 等单例漏掉。
- **pilot：** CPU-only，≤半天准备；不移植整个 WSP 模型到 Qwen4。
- **停止：** 某类故障检测不出来时，不能把通过率写成完整正确性；补有区分力输入，不堆重复样本。

#### PW-03：精度与停止规则

- **假设：** 已知算法的不变量可以指出“精度改变”和“过早停止”首次导致错误的位置。
- **进入：** FP64 oracle 与明确任务终止定义。
- **最小工作：** 一次只改变一种精度；记录 margin、首次偏离、是否 fixed point / cycle / exhausted。
- **交付：** task×precision×scale 的失效边界及解释。
- **pilot：** 先 CPU FP64/FP32；任何 GPU 移植另行满足原窗口与 kernel 合同。
- **停止：** 找到边界后结束；不把有限例子升级为任意规模稳定性证明。

#### PW-04：多行 GEMV

- **假设：** 在保持每行归约的条件下，跨行共享同一矩阵 tile 能降低 verify/draft 成本。
- **进入：** 当前 P0、实际 shape、KC01、完整资源预算。
- **最小工作：** 一个高占比 BF16 shape，B1/2/4/8；通过后再扩展其他 shape 和同 expert 的 NVFP4 行。
- **交付：** 逐位合同、资源/symbol 命中、微基准和独立 E2E 回执。
- **pilot：** 首个 GPU 对照≤60分钟；每个假设最多两次有证据修正。
- **采用 / 停止：** C0 必须通过；收益需覆盖整体 verify；寄存器或 gather 成本吞掉收益则 NO_BENEFIT。

#### PW-05：state-only commit

- **假设：** 小型 raw tape 能保留充分的状态更新输入，避免 full target replay。
- **进入：** Q4-12/Q4-13 oracle；全状态写集合；原 reserve；先固定 P0 trunk。
- **最小工作：** logging-only → 前缀不变 → 三方状态对照 → draft context → 故障 fail-stop → 性能；步骤见 §8 和附录 A。
- **交付：** tape ABI、内存账本、状态充分性论证、负控、旧路径/记录路径/重放路径三组结果。
- **pilot：** 正确性首轮≤60分钟 GPU；性能独立确认≤30分钟；不因空间紧张降低 reserve。
- **采用 / 停止：** 状态一致且净收益成立才采用；无法证明 QSA 边界则保留所需局部重算或 full replay。

#### PW-06：P1 实际 Session

- **假设：** 已规定的敏感权重保留规则能在可接受质量下释放空间并减少读取。
- **进入：** 现有白名单与 P0 参考；不重新扩大 HC/router 量化范围。
- **最小工作：** 分组接线，独立 profile，实际 symbol、数值、NLL、任务与容量对账。
- **交付：** tensor 白名单、资产与 layout hash、P0/P1 差异、合格容量表。
- **pilot：** 沿用原 P01 合同；首个短序列 / 小任务探针≤60分钟 GPU。
- **停止：** 误差盖过 Loop 信号或任务门失败时保留 P0；不为了容量把失败样例删掉。

#### PW-07：GPU greedy 与 Graph

- **假设：** host 往返 / launch 是值得单独降低的成本。
- **进入：** trace 能解释对应成本，buffer 与输入生命周期稳定。
- **最小工作：** GPU argmax/compact result 与 Graph 分成两个独立实验；先一个 B8 bucket，再考虑其他。
- **交付：** eager/graph/CPU-selection 交叉对照、GraphKey、失效与 reset 测试、图池账本。
- **pilot：** 每个子假设≤45分钟 GPU；最多两次有依据修正。
- **停止：** 只有 kernel event 改善、整任务无改善时不默认采用；捕获问题直接回退 eager。

#### PW-08：MoE / HC / PLE 的热点实验

- **假设：** 某个已测热点有可证明的冗余读取、launch 或 host 阻塞。
- **进入：** P00 指向一个具体热点；一次只选一项。
- **最小工作：** MoE 路由重合度与分组税，或 HC 合法融合边界，或 PLE staging 供给。
- **交付：** 因果消融、原序语义、资源 / 显存、端到端贡献。
- **pilot：** 每个被选中的假设≤60分钟 GPU；不同时开展三条实现。
- **停止：** 排序、spill、tap 物化或 pinned memory 代价抵消收益则结束。

#### PW-09：L2 留存策略

- **假设：** 一个小型连续热点能受益于 persisting policy。
- **进入：** 设备支持、set-aside 可用、真实热点清晰。
- **最小工作：** off + 有限窗口/参数，真实 target→draft 序列与一个长档回归。
- **交付：** 能力查询和读回、净 wall 变化、干扰与重置语义。
- **pilot：** ≤30分钟 GPU，不要求硬件计数器权限。
- **停止：** 不显著或跨负载退化即默认 off；不建设独立 residency manager。

#### PW-10：Q4-14 对照与控制

- **假设：** 改善 verify/commit 后，不同 draft 与 k 有可复现的适用区间。
- **进入：** v210 既定前置；MTP arm 还需真实 Q4-13M。
- **最小工作：** 原 arm/长度对照卡；同长提示位置分段；固定 k 对比现有 Policy。
- **交付：** 场景选择表、容量上限、plain fallback、独立确认。
- **pilot：** 先每个可行 arm 的 1K/4K 代表点，再扩长档；首阶段≤90分钟 GPU，长档另用原窗口。
- **停止：** 无胜过 plain 的收益就保留 plain；不强行设一个所有场景通用的草稿。

#### PW-11：R02 保真与状态

- **假设：** 本地计算/量化误差可以与微小循环信号区分，重复 visit 的状态在真实边界正确。
- **进入：** R01 已有结果；沿用原 R 线，不能等待 WSP 完成才启动。
- **最小工作：** 同输入 router 日志、相对循环信号、固定后缀、状态事务；保留 full-set 结果。
- **交付：** 执行误差/量化误差/循环信号三表，原始失败定位与正式冻结门。
- **pilot：** 原 R02 合同控制规模；先短档与必要 sparse 边界，不做完整笛卡尔积。
- **停止：** 信号不可辨识就报告该结论；不把所有自由运行偏离都自动归为 harmless route flip。

#### PW-12：R03 能力与等预算价值

- **假设：** T2/T3 在某些真实任务上提供值得额外成本的提升。
- **进入：** R02 对应 plain 门及合格 profile。
- **最小工作：** smoke → 开发筛选 → 全新确认集；T1/T2/T3 配对；同时间预算控制。
- **交付：** success、修复/破坏矩阵、区间、wall/TTFT/peak、失败类型。
- **pilot：** smoke 预算≤60分钟 GPU；确认预算按检测效应预注册，不承诺小样本能发现微小提升。
- **停止：** 区间不支持收益则 NO_BENEFIT/证据不足；不因已投入工程就继续扩大实验。

#### PW-13：固定 Loop target 的投机

- **假设：** 对同一个固定 T target，合适的 draft 能抵消额外深度成本。
- **进入：** 原 S00：T1 spec 相应门 + R02 Txn；不是仅删除 attach_draft guard。
- **最小工作：** 定义五个 tap 的 logical visit/pass/位置；确认训练特征一致性；固定 T greedy 对照；再测迁移接受率。
- **交付：** 新 target/draft 身份、tap manifest、plain/spec 状态与输出合同。
- **pilot：** 先一个 T 和短档，≤60分钟 GPU；低接受率先分析分布，不同时尝试多个 draft。
- **停止：** draft 不适配则回退该固定 T 的 plain；不得降成 T1 验证来伪造收益。

#### PW-14：精确随机采样

- **假设：** 实际 q 和 p 能以明确的 sampler 语义实现精确投机。
- **进入：** 有效 greedy 工程基座、完整条件 proposal 定义。
- **最小工作：** CPU 小词表枚举与 residual；RNG 合同；真实约束顺序；再 GPU 接线。
- **交付：** p/q 定义、独立概率 oracle、随机数映射、状态恢复与统计补充证据。
- **pilot：** CPU 合同优先；首个真实 GPU 采样探针≤45分钟。
- **停止：** 拿不到实际 q 就不能声称标准 rejection 正确；保留 greedy 或明确的其他采样算法。

#### PW-15：长上下文与 KV/indexer

- **假设：** 在可接受质量下，精度调整能提供原目标范围内的可用容量。
- **进入：** 原 P04/QX-01，实际 profile 与完整峰值。
- **最小工作：** 单轴改动、逐档扩容、长后缀与事务边界、固定 T 组合。
- **交付：** 每个合格配置的最大实测容量与质量/成本表。
- **pilot：** 使用原长上下文窗口，不新加 256K/1M 目标；不可行档记 BLOCKED。
- **停止：** 资源或质量任一失败就退回最后合格档。

#### PW-16：深度路由与 LoopCD

- **假设：** pass 差分包含可利用的修复信号，且控制代价小于收益。
- **进入：** R03 与 D00 诊断；保留 T58、R17 历史结论。
- **最小工作：** 先请求级固定 T 路由；完整深度 CD 与浅层外推独立；token 级提前退出另立历史合同。
- **交付：** fit/dev/test 分离、target 身份、等预算对照、全部反例。
- **pilot：** 诊断先短档≤60分钟 GPU；不直接重开大规模浅层外推。
- **停止：** 预测噪声、历史补算或 probe 成本抹平收益即结束。

#### PW-17：训练资源与适配

- **假设：** 已定位的迁移/能力缺口可以通过预算内适配改善。
- **进入：** 原 T00/T01 条件，R03 基线；CPU tiny 梯度准备可独立做。
- **最小工作：** 资源与梯度 pilot → clean Phase A；有证据才进入非零 LoRA 或蒸馏。
- **交付：** 真实 step 峰值、训练预算、数据身份、导出一致性、独立能力确认。
- **pilot：** 原 2–4 GPU·h 硬上限，不在本次研究中执行。
- **停止：** 本机不适配就 BLOCKED 训练但继续推理路线；两次有依据修正无信号不扩大训练规模掩盖问题。

#### PW-18：WSP 算法工具模块

- **假设：** 某个具体工作流确实受益于权重程序而非普通 CPU 工具。
- **进入：** 明确用户任务与现有工具基线。
- **最小工作：** 一个结构化任务、一个普通算法参照、端到端解析与验证。
- **交付：** 功能、可靠性、开发/运行成本；保留普通工具回退。
- **pilot：** CPU-only 概念验证优先；没有业务场景就保持 DEFERRED。
- **停止：** 普通算法更可靠便宜时直接采用普通算法，不继续追求模型化表达。

#### PW-19：预打包与启动

- **假设：** 重复转换/加载是实际工作流中显著成本。
- **进入：** 已记录启动频率与各阶段耗时。
- **最小工作：** 一个 profile 的打包与错配拒收，完整冷/热启动计时。
- **交付：** cache key、hash、ABI/layout 版本、空间占用、失效与回退。
- **pilot：** 优先 CPU/IO；GPU H2D 验证借用后续原窗口。
- **停止：** 日常收益不足或破坏资产可追溯性，则不采用。

---

## 18. 不影响当前计划的实施边界与里程碑

### 18.1 双通道推进

| 通道 | 可以做的工作 | 资源与顺序 |
|---|---|---|
| 当前 Q4 / LQ 主线 | 已登记的多行/P1/commit、R02/R03、后续 Q4-14 | 原任务、原窗口、GPU 串行，不被本文重排 |
| 独立研究材料 | WSP CPU fixtures、源码分析、合同草案、已有回执分析 | 控制环境执行，不占用户 4090，不作为主线门 |
| 后置候选 | Graph、MoE/HC/PLE、L2、S/D/T、工具模块 | 等原入口条件和明确收益信号，不自动启动 |

正式实现时使用隔离实验分支或既有 worktree 流程，默认开关维持合格路径。进入主线采用前完成对应证据；本文件自身不触发 merge、部署或服务切换。

### 18.2 以证据为终点的里程碑

| 里程碑 | 应得到的结果 | 无收益时的有用结论 |
|---|---|---|
| M-A：成本可解释 | 清楚知道每轮时间与显存花在哪里 | 排除无关热点，避免错误优化 |
| M-B：快路径可信 | 多行或状态重放至少一项有 C0 证据与净收益 | 保留可靠基线，关闭无效分支 |
| M-C：投机可选择 | 得到场景/长度/草稿选择依据 | 确认哪些场景应 plain |
| M-D：Loop 可评价 | R02 保真与 R03 能力/成本证据 | 判断是否值得继续训练/动态深度 |
| M-E：远期可决策 | S/D/T/V/A 各自有清楚的进入或停止条件 | DEFERRED / NO_BENEFIT 也是完整成果 |

没有设置固定日历截止，避免与现有 GPU 排队和其他任务冲突。先完成当前已经承诺的计划，新的研究卡按其现有归属衔接。

### 18.3 当前最小行动包

未来轮到相关阶段时，最小有价值的动作只有五件：

1. 使用 v210 之后的实际合格版本刷新 PW-00，不把本文固定截点误作永远最新。
2. 按原顺序推进 PW-04、PW-05；P1 数值变更独立验收。
3. R02/R03 继续使用原 GPU 交替安排，不等待 WSP。
4. 把本次 WSP 的 cache 负控与独立 oracle 作为可复用材料存档。
5. 只有实测指出后续瓶颈，才选 Graph、GPU selection、MoE/HC/PLE 或 L2 中的一项。

---

## 附录 A：state-only replay 的充分性与分阶段合同

### A.1 状态更新的归纳论证

对每个有状态 visit v，记状态为 S(v,t)，状态更新输入为 U(v,t)，更新函数为 F_v：

**S(v,t+1) = F_v(S(v,t), U(v,t))。**

若满足：

1. snapshot 的初态、请求、plan、profile 与边界完全一致；
2. verify 保存的前 n 行 U 与只执行保留前缀时的 U 逐位一致；
3. replay 复用相同 F_v 的算术与精度；
4. 所有持久状态均被覆盖，位置型状态遵守可见性/覆盖合同；

则从相同初态按 token 归纳，每一步 S 相同，第 n 步状态也相同。

第二条是**前缀不受拒绝后缀影响**，不是单纯确定性。一个确定但非因果的计算也可能让第 1 行依赖第 8 行。必须固定前 n 行、替换后缀并直接比较 tape/taps。

### A.2 QSA raw ring 的当前边界推导

设压缩块大小 c、raw ring 长 R、验证块 B、最大块 tmax。当前源码实际分配：

**R = min(capacity, tmax+c−1)，B ≤ tmax，start+B ≤ capacity。**

分两种情况：

- 若 R=tmax+c−1，verify 最后写入 start+B−1，覆盖的旧位置不晚于 **start+B−1−R ≤ start−c**；边界附近构造未完成 block 所需的最近 c−1 个 raw key 仍保留。
- 若 R=capacity，合法位置从0开始且不越过 capacity；整个会话内不存在绕过 capacity 的 ring alias，因而上述近期位置也不会因容量取 min 被覆盖。

两种情况下，跨越提交边界生成的 block key 都必须被 complete-block mask 隐藏，直到后续真实 token 重写并重算该块。[E2][E6][E17]

这不是任意 ring 大小的普遍结论。改变 tmax、ring 公式、压缩比例或 mask 时重新验收。

比较时，要求有效 KV/raw、可见 block key、GDN/PLE 与未来行为一致；无效尾部允许保留不同字节。给无效尾部加 sentinel 是负控，不应误伤仍需读取的有效 raw。

### A.3 建议实施门序列

| 门 | 比较对象 | 通过条件 |
|---|---|---|
| G0 范围与预算 | 身份、持久写集合、buffer | 固定 P0 trunk；内存满足原 reserve |
| G1 记录无副作用 | logging off/on | verify logits、状态、tap 逐位相同 |
| G2 前缀不变 | 同前缀、不同拒绝后缀 | 保留行 tape/taps 相同 |
| G3 提交三方对照 | full replay / state-only / 逐 token plain | 每个 accepted 位置的有效状态与边界一致 |
| G4 后续行为 | 固定后缀与真实生成 | logits、draft context、下一次 proposal 一致 |
| G5 故障与过期数据 | 错行、错 slot、错 epoch、中途失败 | 预期拒绝或检测；会话 fail-stop |
| G6 算子组合 | 多行 GEMV 单独通过后组合 | 重新通过 G1～G4 |
| G7 净收益 | 无日志 / 有日志 full / state-only | 计入记录税与真实接受分布后有收益 |

G4 建议先固定 64 个后续 token，覆盖 GDN/PLE 历史与多个 QSA block，再复用 Q13 四例。通过设置边界附近的起点覆盖 wrap，不需要为每个微例跑完整长序列。

### A.4 净收益的上限与判据

令记录成本为 L、部分接受概率为 α、full replay 成本为 R_f、state replay 成本为 R_s：

**平均每轮收益成立需要 α×(R_f−R_s) > L + 其他新增成本。**

全接受轮次原本不 replay，却仍要支付记录税。只报告“partial commit 加快多少倍”不足以决定采用。

以 9+30+9～11 ms 的代表成本估算，即使 commit 完全消失，理想轮次加速也只有约 1.23～1.28 倍；还没有扣记录税。原 0.67 倍的场景仍不能靠这一项自动变为正收益。因此多行 verify/draft 与低成本 commit 是互补工作，不能互相替代。

---

## 附录 B：源码接线点与评审清单

| 文件 | 本文涉及的实际接线点 |
|---|---|
| qwen4/session.rs | verify/commit/rollback、snapshot/restore、upload、feed_draft、visit loop、mm、HC、MoE |
| qwen4/plan.rs | physical weight / logical visit / state slot / tap；固定 T 结构 |
| qwen4/memory.rs | profile 白名单、StateCounts、snapshot/tape、workspace 与实际分配 |
| qwen4/loop_ref.rs | sidecar、pass/rem、zero-centered norm、LoopCD 与非零 LoRA 限制 |
| qwen4/draft.rs | target taps、context ring、propose、ingest、真实 proposal 定义 |
| kernels/src/ops.rs | launch_ids / GEMV dispatch 与 shape |
| kernels/src/qwen.rs | GDN wrapper、sm89 recurrent dispatch |
| kernels-src/cu/qwen.cu | conv_silu、conv_state、gdn_prep、gdn_recur |
| kernels-src/cu/qwen4.cu | PLE、QSA raw ring/block key、HC/MoE/tap kernel |
| gpu/src/graph.rs | GraphExec 复用 |
| cli/src/main.rs | full logits 回传、CPU greedy、Q4 运行与回执 |
| obs/src/lib.rs | RunReceipt v1 兼容扩展 |

这张表用于评审定位，不表示本次已经修改这些文件。

每个候选评审时回答：

- 它改变的是 C0、C1 还是 C2？
- 谁拥有 weight，谁拥有 state，谁负责提交边界？
- 它依赖哪个已经通过的门，是否新加了不必要的主线阻塞？
- 原路径与独立 oracle 是否还存在？
- 能否用负控证明 checker 真能抓住目标错误？
- 实际 symbol、内存峰值和整任务收益是否有对应回执？
- 未通过时能否直接回到最后合格配置？

---

## 附录 C：本次证据包与复核方式

随文提供独立证据包，包含：

- LoopedWSP 固定 commit、源码/配置/权重 hash 清单。
- 本次四个 CPU 小例的结果。
- 独立全序列 causal 重算与官方缓存对照脚本及 JSON。
- 明确共享 loop cache 的负控结果。
- 已读取的 Q4-13、F03、R01 原始 JSON 回执副本。
- 运行说明和文件 SHA256 清单。

证据包不包含用户完整仓库、模型大权重或网页全文。官方 WSP 小文件随原许可证保留，主方案中的事实和结论已经完整写出，不依赖打开证据包才能理解。

复核时注意：

- WSP 结果属于本次 CPU 研究；不是用户 4090 的新实验。
- Q4/F03/R01 是既有用户 GPU 回执；不是本次重新测得。
- raw tape 容量、性能上限等属于源码推导；不是实现完成。
- 本文引用的来源固定于研究截点；以后若代码变化，先重做相关身份与差异核查。

---

## 附录 D：来源索引

### D.1 本项目的一手源码与台账

| 编号 | 来源 | 主要支撑内容 |
|---|---|---|
| E1 | [v3.0.210 正式任务台账][E1] | 最新状态、原计划顺序、历史失败与实测摘要 |
| E2 | [Qwen4 Session][E2] | 事务、visit、taps、精度、实际执行 |
| E3 | [ExecutionPlan][E3] | 固定 T、独立 state slot、PLE 限制 |
| E4 | [Loop CPU 参考][E4] | pass/rem、sidecar、LoopCD/LoRA 入口边界 |
| E5 | [Q4-13 原始回执][E5] | greedy 一致、接受分布、耗时、显存 |
| E6 | [MemoryPlan][E6] | P1 白名单、状态计数、容量与 reserve |
| E7 | [12-05 Loop 方案核实][E7] | 原任务映射、资产与路线约束 |
| E8 | [12-06 SM89/recipe 方案核实][E8] | 工具能力与实际环境限制 |
| E9 | [GPU DFlash2][E9] | draft 数据类型、ring、提议和 ingest |
| E10 | [CLI][E10] | 当前 greedy loop、主机判定与运行命令 |
| E11 | [共享 GEMV/算子入口][E11] | 实际算子调用与复用基础 |
| E12 | [F03 recheck 回执][E12] | 状态账本、分配差与峰值缺口 |
| E13 | [R01 recheck 回执][E13] | 修订门的实际结果与限度 |
| E14 | [GraphExec][E14] | 已有 Graph 基础 |
| E15 | [RunReceipt][E15] | 既有观测协议 |
| E16 | [GDN CUDA kernels][E16] | 状态更新输入与原始算术顺序 |
| E17 | [Qwen4 CUDA kernels][E17] | QSA / PLE / HC / tap 边界 |

私有仓库链接需要相应 GitHub 权限。完整 commit 已在 §1 列出；不把未验证的外部引擎成绩当成本项目成绩。

### D.2 外部原始来源

| 编号 | 来源 | 使用范围 |
|---|---|---|
| P1 | [Perence 原文][P1] | 作者工程描述与自报性能，非独立复测 |
| W1 | [LoopedWSP 项目页][W1] | 项目目标、演示与外部报告 |
| W2 | [LoopedWSP 固定版本仓库][W2] | 可检查实现与资产 |
| W3 | [基础 runner][W3] | FP64、缓存、mask、循环执行 |
| W4 | [grid runner][W4] | 局部注意力、完整状态相等、基础位置限制 |
| W5 | [CITATION.cff][W5] | 项目引用类型 |
| W6 | [扩展 looped runner][W6] | 精度与执行约束 |
| H1 | [NVIDIA PDL 文档][H1] | CC≥9.0 的硬件条件 |
| H2 | [NVIDIA GPU Compute Capability][H2] | 4090 / 5090 架构边界 |
| H3 | [NVIDIA L2 cache control][H3] | persisting window、set-aside 与策略语义 |
| H4 | [NVIDIA NVFP4 技术说明][H4] | Blackwell 原生 FP4 能力 |
| S1 | [ICML 2023 Speculative Decoding][S1] | 精确接受与残差采样的理论依据 |

本文没有把外部博客、源码、局部复现和用户实测合并成同一种证据。对每个采用决策，最终依据仍是**对应 target、对应硬件、对应工作负载的独立合同与回执**。

[E1]: https://github.com/lkyprogramer/CodexGame/blob/2f1953b3a99a56ab2189041af46f2ca321c20246/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[E2]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/model/src/qwen4/session.rs
[E3]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/model/src/qwen4/plan.rs
[E4]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/model/src/qwen4/loop_ref.rs
[E5]: https://github.com/lkyprogramer/CodexGame/blob/2f1953b3a99a56ab2189041af46f2ca321c20246/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_13_20261206/q13.json
[E6]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/model/src/qwen4/memory.rs
[E7]: https://github.com/lkyprogramer/CodexGame/blob/2f1953b3a99a56ab2189041af46f2ca321c20246/docs/inkling-4090-lab-v3.0/research/20261205/qwen4-loop-plan-review.md
[E8]: https://github.com/lkyprogramer/CodexGame/blob/2f1953b3a99a56ab2189041af46f2ca321c20246/docs/inkling-4090-lab-v3.0/research/20261206/sm89-isa-recipe-feedback-review.md
[E9]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/model/src/qwen4/draft.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/cli/src/main.rs
[E11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/kernels/src/ops.rs
[E12]: https://github.com/lkyprogramer/CodexGame/blob/2f1953b3a99a56ab2189041af46f2ca321c20246/docs/inkling-4090-lab-v3.0/tools/q4/results/f03_ledger_20261206/f03_recheck.json
[E13]: https://github.com/lkyprogramer/CodexGame/blob/2f1953b3a99a56ab2189041af46f2ca321c20246/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_r01_20261206/r01_recheck.json
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/gpu/src/graph.rs
[E15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/obs/src/lib.rs
[E16]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/kernels-src/cu/qwen.cu
[E17]: https://github.com/lkyprogramer/inkling-4090-engine/blob/23f1c4b2e79a842aa1cb94e589c0841490ff3181/crates/kernels-src/cu/qwen4.cu
[P1]: https://business.pcific.ai/blogs/perence
[W1]: https://mbzuai-oryx.github.io/LoopedWSP/
[W2]: https://github.com/mbzuai-oryx/LoopedWSP/tree/eaf9d7023ebcf00a848e05a754792b647ff801fb
[W3]: https://github.com/mbzuai-oryx/LoopedWSP/blob/eaf9d7023ebcf00a848e05a754792b647ff801fb/weights/run.py
[W4]: https://github.com/mbzuai-oryx/LoopedWSP/blob/eaf9d7023ebcf00a848e05a754792b647ff801fb/weights/run_grid.py
[W5]: https://github.com/mbzuai-oryx/LoopedWSP/blob/eaf9d7023ebcf00a848e05a754792b647ff801fb/CITATION.cff
[W6]: https://github.com/mbzuai-oryx/LoopedWSP/blob/eaf9d7023ebcf00a848e05a754792b647ff801fb/weights/more_networks/runner/looped.py
[H1]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html
[H2]: https://developer.nvidia.com/cuda/gpus
[H3]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/l2-cache-control.html
[H4]: https://developer.nvidia.com/blog/nvfp4-trains-with-precision-of-16-bit-and-speed-and-efficiency-of-4-bit/
[S1]: https://proceedings.mlr.press/v202/leviathan23a.html

---

**最终建议：** 保留已经建立的正确性和证据体系，先完成台账已确定的成本优化与固定 Loop 评估。Perence 用来提出可测的执行假设，LoopedWSP 用来增强可解释的状态验证；两者都不构成改写当前主线、跨越硬件边界或跳过能力验证的依据。
