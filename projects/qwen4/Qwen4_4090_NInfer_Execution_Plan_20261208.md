# Qwen4 / RTX 4090 后续探索执行方案

## 基于真实工程状态、H-S 研究底座与 NInfer-all 的增量改进

**版本：1.0｜编制日期：2026-12-08｜版本复核截至：2026-12-08 19:16（北京时间）｜主线范围：单 RTX 4090 24GB、主机 64GB、普通 Qwen4 最大 204800 token，随后比较 Inkling，再进入 Loop。**

> **执行结论：先兑现 H-S 释放显存带来的大块 prefill 收益，再处理最新瓶颈和投机轮成本，完成同会话复用与总验收；Loop 的能力验证与 Loop+DFlash2 接入排在普通模型主线之后。**
>
> 本文依据固定版本的代码、正式台账、原始回执及外部实现编制。文中的历史 PASS 来自已有记录；新增任务均尚未执行。本文没有修改引擎、正式台账或运行 GPU 实验。本文是后续工作的执行方案，不是新一轮性能报告，也不把研究底座准入解释为默认部署已批准。

---

## 目录

1. [决策摘要与范围](#1-决策摘要与范围)
2. [固定版本与真实起点](#2-固定版本与真实起点)
3. [为什么需要重新排序](#3-为什么需要重新排序)
4. [优先级与依赖关系](#4-优先级与依赖关系)
5. [第一阶段：基线、大块 prefill 与 C0 改进](#5-第一阶段基线大块-prefill-与-c0-改进)
6. [第二阶段：投机策略与有条件的计算路径改进](#6-第二阶段投机策略与有条件的计算路径改进)
7. [第三阶段：同会话复用与普通模型总验收](#7-第三阶段同会话复用与普通模型总验收)
8. [条件支线：PLE、草稿来源与其他热点](#8-条件支线ple草稿来源与其他热点)
9. [普通主线之后：Loop](#9-普通主线之后loop)
10. [内存、容量与资源合同](#10-内存容量与资源合同)
11. [正确性、质量与统计合同](#11-正确性质量与统计合同)
12. [实验设计与性能判定](#12-实验设计与性能判定)
13. [执行窗口、交付物与回执规范](#13-执行窗口交付物与回执规范)
14. [台账整合、配置切换与回滚](#14-台账整合配置切换与回滚)
15. [立即执行清单与最终完成定义](#15-立即执行清单与最终完成定义)
16. [证据索引](#16-证据索引)

## 1. 决策摘要与范围

### 1.1 当前项目真正需要解决什么

项目已经跨过“Qwen4 能否在 4090 跑起来”“普通 200K 能否装下”“DFlash2 能否接入”“IQ 专家能否原生执行”这些阶段。接下来要解决的是：

1. **把显存节省转成用户可感知的收益。** H-S 在正式 H3 配置下结束余量达到 5300.5 MiB，原先阻挡更大 prefill 分块的约束已经改变。首先补齐同一 H-S、同一 DFlash2、同一 200K 输入下的 `tmax=512/1024` 实测，再决定默认配置。
2. **按最新成本结构优化。** H2c step3 已明显压低 IQ 解码成本。现有短负载剖析中的 Q8 稠密 GEMV 累计时间高于 IQ3_S；进一步工作需要按调用位置、形状和阶段归因，不能继续只盯 IQ3_S。
3. **让投机解码按实际净收益运行。** 当前 Qwen4 固定块起草，尚未落地基于完整轮成本的动态 k 和 plain 回退。需要测 `draft + verify + commit + host + 未隐藏的 PLE`，而不是只优化接受率。
4. **完成能稳定使用的普通模型闭环。** Q4-18 同会话增量复用、Q4-16 总验收、任务能力证据仍不能由 H3 替代。
5. **用任务收益决定是否投入 Loop。** 固定 T 的加载与正确性基础已有，缺口是 R03 能力收益；Loop+DFlash2 目前还被 API 明确拒绝，需要独立接通。[S01][S06][S08][S10]

### 1.2 本轮采用什么，不改变什么判断基准

**研究底座采用当前 H-S/H2c3。** 保留 R0 作为累计质量参照，保留当前 H-S 作为增量性能和数值参照。H-S 是“只替换 routed experts 的混合资产”，不是完整 NInfer 模型，也不是全模型统一 IQ3_S。

**工程主干继续使用现有 Astral fork。** 继续复用加载器、执行计划、StateTxn、VMM、QSA/GDN、服务入口及实验工具；借鉴 NInfer 的局部实现与设计边界，不启动整引擎替换。

**两项比较分别完成。** 同一 Qwen4 候选内部以固定 token、相同数值配置核对实现；Qwen4 与 Inkling 以相同任务文本、相同使用约束比较质量和请求总成本。两个 tokenizer 的 token/s 不能单独作为跨模型优劣结论。

**普通主线结束有明确定义。** 对具有至少约 3% 端到端收益可能的候选做有证据的小试或明确结案，随后进入 M5/M6。这个 3% 来自既有收敛规则中的暂定门槛；应在第一阶段根据 XB-01 与测量噪声冻结，不为继续调优而不断降低门槛。[S01]

### 1.3 本文中的状态、优先级和数值分类

- 状态只使用项目已有枚举：`NOT_RUN / RUNNING / PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED`。证据不足写 `BLOCKED`，原因可写 `INCONCLUSIVE`，不新增一个“似乎通过”的状态。
- 优先级 `P0/P1/P2/P3` 是本文的排期标记；与引擎中的数值 profile P0/P1、Q4-18 的同名一致性级别没有对应关系。
- **C0**：保持当前目标数值与运算结果的实现/调度变化。必须有数值不变论证及相应位一致验证。
- **C1**：目标权重、激活、累加或近似计算发生变化。必须有独立数值质量门及累计质量检查。
- **C2**：本文用于标记 Loop、LoopCD、动态 T 等改变目标模型或执行语义的探索；它是本文件的解释标签，不替代台账既有分类。
- 纯 proposal 来源变化可以保持 target 输出合同，但前提是验证器、接受/提交和目标算术仍正确；“草稿可错”不意味着可以省略目标验证。

## 2. 固定版本与真实起点

### 2.1 本次核对的版本

| 对象 | 分支 / 版本 | 固定提交 |
|---|---|---|
| 当前引擎 | `lkyprogramer/inkling-4090-engine / q4-m0` | `1f4237a20ad439c011729cd3847366ac5e43e0b5` |
| 正式台账 | `lkyprogramer/CodexGame / 4090-report`，Lab v3.0.256 | `86cd0799da273361ab9a79b6e85a8faba38ff4d0` |
| 外部实现 | `iamwavecut/ninfer-all / master` | `7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18` |
| H3 原正式验证二进制对应引擎 | H2b / H3 | `9cc7ea350f32b566dc379628a899110540664289` |

当前引擎提交是 H2c step3：用位构造浮点网格值替换 IQ 解码中的 I2F。台账截至 v3.0.256。后续执行应从这些固定版本建立实验分支；若项目继续推进，先检查差异再合并计划，不能把分支名当作不可变实验身份。[S01][S02][S03][S04]

### 2.2 已完成、已探索、仍缺什么

| 领域 | 代码 / 台账的实际状态 | 本方案如何处理 |
|---|---|---|
| 普通 Qwen4 200K | M2a PASS | 不重做首次贯通；新配置补容量与性能验证 |
| 200K + DFlash2 | M2b PASS | 不重做接入；扩大 tmax 和优化轮成本 |
| H-S 研究底座 | H3 PASS，H2c3 保数值改进 | 作为研究起点；任务非劣与默认切换仍独立 |
| 六种 IQ 格式 | CPU oracle、GPU ids/grouped/sorted/MMA 已有 | 扩展现有路径，不新建一套加载/解码体系 |
| IQ 多列复用 | 最多四 slot 共享解码已实现 | 八列只有寄存器和真实形状证据支持才试 |
| 稠密 / head 多列共享 | Q8/BF16 x2/x4/x8 已有，Qwen4 默认最多八列 | 做形状选择与局部指令优化，不重复“实现 x8” |
| GPU argmax / 紧凑回传 | Q4-14a PASS | 仅评估剩余 accepted-prefix 与 Host 边界 |
| StateTxn / state-only commit | 已有，相关 T2/T3 事务回归通过 | 继续复用；不等于 Loop+DFlash 已支持 |
| M4-A1/A2/B/B2/D | 实际行上传、工作区压缩、indexer、稀疏 reader 已做 | 不重复列为新项目 |
| M4-E | 分片定位、多线程 PLE 读取已做 | 异步重叠根据新关键路径决定 |
| M4-C | f16 dense 原型及 D0 已有，默认关闭 | H-S 上正式 C1 组合验证 |
| prefill 中间块 head | 当前 `prefill_chunks` 每块仍传 `nl=1` | 确实存在的 C0 增量任务 |
| 动态 k / plain 回退 | 当前 Qwen4 未形成完整策略 | 独立测成本、诊断并实现 |
| 同会话增量复用 | Q4-18 / M5 NOT_RUN | 普通主线必要交付 |
| 普通模型总验收 | Q4-16 / M6 NOT_RUN | 普通主线必要交付 |
| 真实 Loop adapter | R00/R01/R02/R02b 已有 | 不重新实现 loader；补当前底座验证与身份绑定 |
| Loop 能力收益 | LQ-R03 NOT_RUN | 普通里程碑之后执行 |
| Loop + DFlash2 / MTP | 当前 attach 明确拒绝 Loop | R03 有价值后独立立项 |

本表以当前源码和台账后续结案为准，不能按台账较早段落中的“待做”清单机械重复排期。[S01][S06][S07][S08][S09][S10][S11][S12]

### 2.3 H-S 到底是什么

H-S 只将 routed experts 替换为 ISTA GSQ-RCO GGUF `44ffdcf` 对应张量。当前统计的 120 个专家张量分布是：

| GGUF 类型 | 张量数 |
|---|---:|
| IQ3_S | 91 |
| IQ3_XXS | 16 |
| IQ2_S | 5 |
| IQ2_XXS | 4 |
| IQ1_M | 2 |
| IQ2_XS | 2 |
| 合计 | 120 |

专家 payload 从 `18119475200 B` 降为 `13119782912 B`，约从 16.88 GiB 降至 12.22 GiB，节省约 4.66 GiB。稠密 Q8/BF16、FP8 PLE、FP8 QSA K/V、F32 block keys、Q8 DFlash2 等按当前组合保留。因此任何 IQ 内核替换都要覆盖六种格式或明确回退；不能把文件名“IQ3_S”解释成所有张量都使用同一种 decoder。[S01]

H-XXS 相比 H-S 只再省约 0.94 GiB，已有质量选择没有支持将其优先替换为研究底座。本方案不重开低位资产搜索；只有后续容量目标确实无法满足，且有新的质量证据时才另立候选。[S01]

## 3. 为什么需要重新排序

### 3.1 最新 H2c 已改变起跑线

以下均来自既有冒烟回执；不是本次新测，也不是充分重复后的正式性能区间。

| 负载 | H2c step3 前 | H2c step3 后 | 可支持的结论 |
|---|---:|---:|---|
| 短文 a1 plain，第 2 次，输出 128 | 7.677 ms/token | 7.113 ms/token | 该次同 token 对照改善 |
| 65536 plain，tmax1024，第 2 次，输出 128 | 8.110 ms/token | 7.507 ms/token | 该次同 token 对照改善 |
| a1 spec，输出 192 | 2.703 ms/token，28 轮 | 2.315 ms/token，28 轮 | 单轮计算成本下降 |
| a3 spec，输出 192 | 5.880 ms/token，62 轮 | 5.125 ms/token，62 轮 | 单轮计算成本下降 |
| 204800 spec，tmax128，输出 256 | 5.953 ms/token，74 轮 | 5.209 ms/token，74 轮 | 同 token、同轮数改善 |
| 上一行伴随的 prefill 记录 | 110.17 s | 99.25 s | 仅限该脚本、该分块口径 |

原始回执、脚本与版本可追踪。[S03][S04] `spec_ms` 的现有统计分母为输出 token 数减一；后续报表保持可比，并同时给出总 decode 时间和实际 emitted token 数。

**不能把 99.25 s 与早期 tmax1024、无草稿的 200K prefill 约 60.6 s 直接比较。** 两者分块和草稿配置不同。当前最重要的缺失点正是“最新 H-S/H2c3 + DFlash2 + 200K + 大 tmax”的实测，而不是再讨论小权重能否装下。

H2c3 的 selftest 为 288/288，相关 token 保持一致，正式台账按 C0 继承 H3 的质量结论。H2c3 脚本明确是 smoke，没有新增 H3 verdict；文档不能将其写成“H3 全量重新 PASS”。[S01][S03][S04]

### 3.2 剩余瓶颈不能由旧推断决定

在最新特定短负载 trace 中：

| trace | 相关 kernel 累计时间 | 占该 trace kernel sum |
|---|---:|---:|
| P_s3：Q8 GEMV | 323.9 / 871.2 ms | 约 37.2% |
| S_s3：Q8 单列 + x8 | (512.0 + 290.2) / 2210.6 ms | 约 36.3% |
| S_s3：IQ3_S 单列 + grouped | (168.4 + 229.9) / 2210.6 ms | 约 18.0% |

这只是 P/S trace 的 kernel 汇总，不是 200K 全请求墙钟占比。Q8 相同 kernel 名会服务 target head、draft head、PLE、GDN、QSA、shared expert 等；**在补调用归因前，不能把 36% 直接称为 LM head 占比。**[S05][S06]

IQ3_S 单列均值已经从约 19.9 μs 降到 13.8 μs；grouped 从 79.9 μs 降至 57.9 μs，同份对照的 NVFP4 grouped 为 62.1 μs。继续做 IQ 优化有价值，但它不再自动压过稠密计算和分块配置。[S05]

台账中的长文 H-S/R0 spec 还存在 74/68 轮差异。该差异包含目标量化后轨迹和接受行为的变化，不能把 5.21 与 4.83 ms/token 的全部差距归因于 IQ 内核；应拆开每轮成本和所需轮数。[S01]

### 3.3 PLE、Graph 和 DP4A 的优先级边界

**PLE：** M4-E 已把 65536/tmax1024 的块间设备空闲从 8.8% 降到 2.0%；台账对继续重叠的旧估计仅约 0.5%，已经暂缓。新 tmax 和 H-S 下可以复核，但不能把“完整 PLE 异步流水线”继续当作确定的大收益项目。[S01]

**Graph：** Qwen4 仍有逐 launch 同步和 Host 接受前缀判断。它可能受益，但收益必须来自新的 Host/launch gap 数据；已有 GPU argmax 与紧凑回传不能再算成未完成收益。[S06][S08]

**DP4A：** NInfer 的 IQ×Q8 路径会量化激活、改变 scale/累加合同。对当前 F32 激活和 FMA 路径，它属于 C1。H3 的 Java 分组 ratio 已为 1.02773，距离 1.030 只有约 0.221% 相对余地；先做有余量的 C0 和已有 M4-C 正式验证，通常比直接铺开全部 DP4A 更合理。[S02][S09][S14][S15]

## 4. 优先级与依赖关系

### 4.1 总排序

“顺位”表示选择优先级，不能理解为所有条目都要逐项实现。前十项给出普通主线的建议队列；NX-10～12 是条件支线，有触发证据时并入 M4，无触发则 DEFERRED，不在 M6 后重新打开 M4、继续阻塞 Loop。P0 必须交付的 M5/M6 虽然排在性能探索后，重要性并不低；它们是普通主线的完成门。

| 顺位 | 编号 / 优先级 | 工作包 | 对应现有任务 | 进入条件 / 核心交付 |
|---:|---|---|---|---|
| 1 | NX-00 / P0 | 冻结基线、补完整性检查和成本归因 | H2c、H3、M4、XB-01 | 可复现的当前基线与真实热点 |
| 2 | NX-01 / P0 | H-S 下 200K+DFlash2 的大块 prefill | M4-A3、Q4-17Q 后续 | tmax512/1024 的质量、容量、TTFT 档案 |
| 3 | NX-02 / P0 | 剩余 C0：中间块 head、Q8 归因后优化 | M4、H2c | 最少改动获得稳定收益；不改数值 |
| 4 | NX-03 / P1 | 固定 k、plain 回退与动态 k | Q4-14 / M4 DFlash2 | 全成本模型、留出集净收益、目标一致性 |
| 5 | NX-04 / P1 | H-S + 已有 M4-C 的正式验证 | M4-C | 累计质量门通过后再考虑启用 |
| 6 | NX-05 / P1 条件 | IQ×Q8 DP4A | H2c 后续 | 热点收益上界足够、Java 等紧门可通过 |
| 7 | NX-06 / P1 条件 | 按每专家命中数做 vector/matrix 分路 | M4 MoE | 先 prefill；包含分桶和转换的净收益 |
| 8 | NX-07 / P1 条件 | Graph 与 GPU accepted-prefix 增量 | Q4-14 / M4 | Host gap 足够；普通 greedy 输出等价 |
| 9 | NX-08 / P0 完成门 | 同会话前缀增量复用、取消与恢复 | Q4-18 / M5 | 状态身份正确、复用合同和稳定性完成 |
| 10 | NX-09 / P0 完成门 | 任务能力、XB 刷新、普通总验收 | Q4-16 / M6、XM-01 E4 | 最终配置和可审查的采用/保留决定 |
| 11 | NX-10 / P2 条件 | PLE 去重、缓存、跨块/投机预取 | M4-E 增量 | 新剖析证明 I/O 仍在关键路径 |
| 12 | NX-11 / P2 条件 | BF16 PLE 独立质量对照 | PLE 格式探索 | 有明确质量问题或业务收益假设 |
| 13 | NX-12 / P2 条件 | copy proposal、MTP 更新、草稿 head | Q4-13M / Q4-14 | 草稿成本或可复制负载有实证 |
| 14 | NX-13 / P2 后续主线 | 同底座 T1/T2/T3 能力与成本 | LQ-R03 | M6 完成；先证明 fixed-T 有价值 |
| 15 | NX-14 / P2 后续条件 | Loop+DFlash2 接入与容量 | R03 后独立兼容任务 | 明确 pass/visit taps、全状态提交 |
| 16 | NX-15 / P3 | LoopCD、动态 T、非零 LoRA 等 | 后续新能力 | fixed-T 收益成立，另立目标分布合同 |

NX 编号仅用于本方案交接。正式实施时应挂接已有任务，不建立第二份独立状态台账。

### 4.2 关键依赖图

```mermaid
flowchart TD
    A["NX-00 基线与归因"] --> B["NX-01 大块 prefill"]
    B --> C["NX-02 C0 改进"]
    C --> D{"热点与收益上界"}
    D --> E["NX-03 投机策略"]
    D --> F["NX-04 至 07 条件计算改进"]
    D --> G["NX-10 至 12 条件支线"]
    E --> H["M4 有限收敛"]
    F --> H
    G --> H
    H --> I["NX-08 同会话复用"]
    I --> J["NX-09 普通总验收"]
    J --> K["NX-13 Loop 能力"]
    K --> L{"能力与成本值得采用"}
    L --> M["NX-14 Loop 投机兼容"]
    L --> N["NX-15 后续模型策略"]
```

条件支线可以“有证据地延期”后汇入 M4 收敛，不要求把所有外部机制实现一遍。CPU 源码分析、数据集准备、报告工具可以并行；4090 实验仍串行。

### 4.3 任务立项的统一判断

每个性能候选在写核心代码前回答四个问题：

1. 它影响当前哪一个真实负载和阶段？
2. 它在关键路径上占多少，消除全部成本的收益上界是多少？
3. 它是 C0、C1，还是改变目标模型？需要付出哪种验证成本？
4. 两次有证据的尝试后仍没有收益，如何关闭并留下可复用结论？

若某部分在全请求关键路径只占 2%，不能用它的局部“两倍加速”承诺整请求改善 10%。如果改善目标是长文 TTFT，应对 prefill 墙钟计算；如果是短问答，应对完整请求计算。多 stream 下的 kernel sum 还可能重叠，更不能直接作为 Amdahl 的占比。

## 5. 第一阶段：基线、大块 prefill 与 C0 改进

### 5.1 NX-00：冻结当前基线与完整成本证据

**目的：** 给所有后续任务提供可复现起点，同时补齐当前报表不能区分的成本。

**现有入口：** `q4_h2c3_smoke.sh`、`q4_h2c_kab.sh`、`q4_h3_gate.sh`、`q4_nll_compare.py`；代码侧 `Session::launch/plain/propose/verify_greedy/commit`、`GpuDraft::propose` 与 API `run_tokens`。[S03][S04][S06][S07][S08][S13]

**步骤：**

1. 冻结两条参照：`B_R0` 为 H3 使用的 R0 质量资产/结果；`B_H` 为当前 H-S/H2c3。再定义候选 `C_i`。历史性能数字只能作线索，正式速度对照使用同一窗口的可执行参照。
2. 建立 manifest：完整代码 SHA、二进制 SHA256、编译器/SM89、所有模型分片 hash、tokenizer/template、PLE 格式与 scale、量化配方、draft、capacity/tmax、环境开关及数据集身份。
3. 补 NLL 输入完整性验证：两侧 item 集合精确一致、无重复、E1 恰为 283 项、8 个约定分组、token 数/window/first byte 对齐、有限数值；身份分别匹配各自 manifest。该增强不追溯修改旧 H3 的 PASS。
4. 为 Q8 调用补可关闭的阶段/模块/矩阵归因，至少分 target head、draft head、PLE、GDN、QSA、shared expert；保存 N/K/slot、格式和 dispatch 路径。
5. 为投机每轮保存 draft、verify、commit、Host/传输/PLE 时间，以及 accepted、emitted、context、EOS/截断原因、tmax 与数值路径。
6. 重型 profiling 仅用于归因。正式配对时关闭重型采样，检查轻量计时的开销；profile 与计时结果分别存放。
7. 记录 GPU 温度/频率/功耗和显存、主机 available/RSS/page fault、读取量及运行期其他活动。预热规则在实验前写定，不在看到结果后删掉“不好看”的首轮。

**最小实验：** a1/a2/a3/l 的既有覆盖；65536 与 204800；plain/spec 分开；先维持 tmax128/1024 的已有口径，再进入 NX-01。短负载用 3–5 对交错 A/B；昂贵长负载先少量筛选，入选候选再完成预登记的配对重复。

**交付：** `baseline_manifest.json`、`baseline_summary.md`、`shape_histogram.json`、`round_costs.jsonl`、原始回执和当前热点排序。文件名是建议新增交付物，不表示仓库现已存在。

**完成门：** 数据身份可追溯；基线输出与既有合同相符；环境和方差能支持后续比较。无法复现时记 BLOCKED 并定位原因，先不继续叠加候选。

### 5.2 NX-01：用 H-S 完成 200K+DFlash2 的大块 prefill

**为什么优先：** 原先 R0 的显存余量使带草稿的大 tmax 很受限；H-S 已改变这一约束。这项主要复用现有实现，潜在 TTFT 收益和实现风险的比例优于新建激活量化路径。

**前置：** NX-00；当前 A1 实际行上传、A2 工作区压缩、B2/D、M4-E 保持启用。首先不同时启用 M4-C、DP4A 或新缓存。

**扫描顺序：**

| 阶段 | 输入 / 配置 | 目的 |
|---|---|---|
| 容量预检 | 当前静态账 + 实际分配账；带 DFlash2 | 排除明显超预算配置 |
| 小覆盖 | 短文 + 65536；tmax128/512/1024 | 发现尾块、取消、路径与状态问题 |
| 主试验 | 204800，capacity206848，DFlash2 Q8；tmax128/512/1024 | 测完整 prefill、spec 和内存 |
| 补档 | tmax256 | 当 512 不稳定或调度需要折中时 |
| 后续档 | tmax2048 | 仅 1024 之后仍有收益趋势且容量账允许时 |

**指标：** TTFT、prefill 墙钟、prompt tokens/s、plain/spec decode、请求总时间、轮数/接受长度、加载/prefill/verify/稳态的峰值分配、结束余量、主机页缓存与 I/O。容量按真实 allocation capacity 计算，不只按 prompt 长度。

**正确性：** 同一个 tmax 内候选 spec/plain 必须保持该候选合同；跨 tmax 先检查实际数值路径。分块变化若改变归约或 prefill 算术，按既有 P1/C1 口径解释，不靠“参数调优”四个字自动宣称 C0。固定输入、强制前缀与尾块边界都要覆盖。

**容量门：**

- 原 H3 的 `tmax128 + 204800 + DFlash2` 结束余量 ≥4096 MiB 保留为参照。
- 本方案建议所选普通 H-S 默认档也保留结束余量 ≥4096 MiB，另记录全过程峰值与最低余量；这是新配置的拟定门，执行前写入合同，不能声称 H3 已经验过。
- 若高档只满足“无 OOM”而达不到余量目标，保留为单独实验档，不自动取代稳健默认。
- 第一阶段不为了追求 2048 而顺带新增 FP8 block keys、磁盘卸载或改变 PLE 资产。

**停止/采用：** 在质量、容量满足时选择对目标任务有稳定 TTFT 收益且 decode 无实质退化的最小必要档；若 1024 对 512 的收益落入噪声，就选 512。这里不预先承诺“200K 必到 50 秒”；现有不同配置的数据不能支撑该承诺。

### 5.3 NX-02：只做仍然存在的 C0 工作

#### A. 中间 prefill 块跳过 final mixer / LM head

当前 `prefill_chunks` 每个块调用 `plain(chunk, 1, ...)`，而 `launch` 已有 `if nl > 0` 控制 final mixer/head。可利用现有接口，让中间块传 0、最后块传 1。[S06]

实施时必须确认：

- 中间块的 GDN/QSA/PLE 状态、draft taps、MTP 所需 trunk 特征仍完整更新。
- 最后块的 logits 与 greedy 结果一致。
- 尾块不足 tmax、单块 prompt、取消发生在块边界、重新 reset 后继续请求均正确。
- 中间 logits 不被服务、调试路径或草稿上下文错误消费。

先对状态和最终 logits 做等价验证，再测实际 TTFT。旧台账“约省 1–2 秒”的估计对应 tmax128、约 1600 块；换成 1024 之后必须重测，不能沿用旧收益。

#### B. Q8 稠密路径的剩余 C0 空间

先通过 NX-00 确定占时矩阵，再选一两个覆盖最高的形状：

1. 查看最终 SASS，确认 int8→float 是否仍有值得处理的 I2F。
2. 可试精确的字节位构造转换，但不改变原八项 FMA 链、scale 顺序和 warp 归约树。
3. 针对 1/2/4/8 slot 选择共享宽度；记录寄存器、spill、占用与真实端到端时间。
4. 保留原路径和 dispatch 回退。已经存在的 Q8_x8 不作为新增成果重复计数。[S09][S10]

最低验证包括所有 256 种 byte、实际 scale 范围、单列/多列/尾 slot、真实权重形状与强制前缀。编译器可能已生成更佳代码，位操作也可能增加寄存器压力；这只是有针对性的候选，不是保证加速。

#### C. IQ 解码的剩余精确优化

H2c 已有位构造、四列共享、MMA，不重做。仅对新 profile 仍占成本的格式/形状尝试查表加载、pack 提取、寄存器生命周期等局部改进。共享内存整行 staging 已有变慢记录，应保留失败证据；不能既重做相同尝试，也不能从这一次失败推导“以后所有 IQ 路径都不受访存限制”。[S01][S09]

**共同完成门：** 同配置位一致或已明确证明的逐项等价；风险对应的状态/输出覆盖通过；真实负载收益超出测量噪声。每个独立假设最多两次有剖析依据的实现尝试，仍无可重复收益记 NO_BENEFIT。低于全局 3% 收敛阈值的简单 C0 修正可以单独保留，但不得以此拖延 M5/M6。

## 6. 第二阶段：投机策略与有条件的计算路径改进

### 6.1 NX-03：先测固定 k 和回退，再实现动态策略

**现状：** Qwen4 当前固定计算完整 draft block；`chance` 设备 buffer 已存在且被写入，但没有作为 Qwen4 提案结果导出。API 当前在 Host 执行 `propose → verify_greedy → take_while → commit`。采样请求走 plain；本任务首先限定 greedy。本文的 k 表示 anchor 之后的 proposal token 数，verify 宽度为 k+1；k=0 在这组实验中表示 plain 回退。[S07][S08]

**成本目标：**

```text
每轮总成本 = draft + verify + commit + Host 调度 + 未隐藏的 PLE/H2D
长期每输出 token 成本 = 所有轮总墙钟 / 实际 emitted token 数
```

以每轮实际墙钟为主指标。上述求和只适用于互斥且未重叠的关键路径区间；若 draft/verify/commit 采用 API 墙钟，内部 Host、PLE/H2D 与同步等待已包含其中，额外分项只能作嵌套归因，不能再加一次。snapshot、draft feature ingest 也必须落入对应 span。

评估策略使用“成本总和 / 输出总数”，不对每轮的 `cost/emitted` 简单平均。EOS、max_tokens、capacity 处少输出的 token 必须按真实行为计入。

**步骤：**

1. 在 `context=短/65536/204800`、至少编码/中文/推理三个开发任务族中，采集固定 k=0…7 的成本、接受长度及必要负载特征。
2. 区分两种控制：**起草前决定是否 plain**，可以避免整轮 draft；**起草后截短 verify**，通常只减少 verify/commit，不能凭 k 变短把 draft 时间按比例缩小。
3. 先建立离线可达上界与简单固定规则，再设计动态策略。完整块轨迹中的 oracle 只作筛选上界；首次拒绝后的深位接受情况有条件与截尾问题，不能把不可观察概率记为零，也不能把各位置概率未经校准直接相乘。当前 full-block draft 若不能按 k 真正少算，应在报告中明确成本下限。
4. 只导出策略必要的少量诊断数据。候选置信度不是经过校准的接受概率；需用本项目数据验证，不沿用 Inkling 系数或外部模型阈值。
5. 以 prompt/任务为单位划分训练与留出数据，避免同一请求的相邻轮次泄漏到两边。留出集同时比较 plain、当前 fixed-7、开发集选出的最佳固定 k 和动态策略。
6. 优先实现可解释的小策略：低收益上下文/任务族走 plain，或在少数固定 k 中选择；证明有稳定收益后才增加复杂模型。
7. 最终将本轮 accepted、bonus、拒绝位置、剩余 capacity 和 output 限制纳入同一状态机；不为了多发一个 token 破坏已提交边界。

**正确性门：** 同一 target、同一数值配置下逐 token 等于 plain；覆盖 0 接受、部分接受、全接受、EOS 位于接受前缀/bonus、max_tokens 截断、取消及容量尾部。政策只改变提案与执行成本，不得改变验证器目标。

**收益门：** 在留出任务上完整请求或目标 decode 阶段有预注册的净收益，最差任务族退化不超过预设容限；接受率上升但墙钟变差不采用。若新的 kernel 使轮成本发生明显变化，应重标定策略，而不是永久固定第一轮阈值。

**交付：** 固定 k 表、阶段成本表、离线策略上界、留出验证、策略版本/特征/阈值与 fallback。全量采样投机不在这项 greedy 工作中顺带实现。

### 6.2 NX-04：先把已有 M4-C 在 H-S 上正式判定

**为什么排在全新 DP4A 前：** 现有 f16 dense 原型已经有 D0 证据：65536 稠密 kernel 3.47→2.67 s，200K prefill 58.30→55.96 s，约 4% 改善；但当时是旧底座，属于探索，当前默认仍关闭。[S01]

**动作：**

- 固定 NX-01 选出的 tmax，用同一个 H-S、同一场景比较当前 TF32 与 f16 dense。
- 先跑小规模数值诊断和紧张分组，再运行正式 C1 合同。
- 分别计算 `C_i/B_H` 的增量与 `C_i/B_R0` 的累计质量；不能把旧 M4-C 的 D0 探索结果与 H3 PASS 相加成组合 PASS。
- 将转换、布局、工作区和所有相关 dense 调用计入总成本。
- 对 verify/plain 是否仍走一致路径做显式验证；prefill 优化不能悄悄扩大到小 batch 并改变投机语义。

**判定：** 累计质量任一硬门失败，默认关闭并定位；收益被转换或缓存成本吃掉则 NO_BENEFIT。若采用，它成为新的数值配置身份，并触发最终组合的任务能力与长上下文确认。

### 6.3 NX-05：IQ×Q8 DP4A，只在收益与质量条件满足时启动

**需要借鉴的内容：** NInfer 的打包整数查表、sign 处理、DP4A 累加、对应 CPU oracle 和格式边界；不是把其整套激活合同不加区分地搬过来。[S14][S15]

**现有可复用部分：** Astral 已有 `QAct`、`astral_quantize_x_q8`、`Gemv::launch_q`、Q8/NVFP4 DP4A。新增工作是 IQ 格式的整数执行与 dispatch、独立 oracle、混合回退和质量验证。[S09][S10]

**必须先冻结的数值合同：**

| 问题 | 当前差异 / 要求 |
|---|---|
| 激活来源 | 当前 decode 为 F32；不能自动使用只对 BF16 成立的优化证明 |
| 舍入 | Astral 现有量化为 ties-to-even；NInfer 相关实现用 ties-away |
| scale / sum | Astral 使用 F32 scale；NInfer Q8_1 有 half2 scale/sum |
| 零向量 | 明确 zero block 的 q、scale、sum；禁止除零/NaN |
| 极端值 | 冻结 clamping、非有限输入处理与溢出检查 |
| IQ 子块语义 | 六格式 scale、sign、IQ1_M 等偏移修正不能遗漏 |
| 累加与归约 | INT32 分块范围、缩放位置、F32 累加顺序写入 oracle |

**最小路径：**

1. 只选择实测最值得做的 IQ3_S 投影及真实矩阵，先做独立 CPU/GPU 小算子对拍。
2. 每个共享输入向量在合适粒度量化一次，供相同输入的专家和投影复用；不要每个输出行/CTA 重做整段激活量化。
3. 度量 `量化 + 整理 + matmul + 合并` 总成本，以及额外 scratch。不能只报 DP4A 主核时间。
4. 不支持或没有收益的格式保留原 F32 路径；混合六格式的真实模型必须能运行。
5. 首轮质量诊断优先 Java、代码长窗和已知敏感分组；无明显越界才进入完整 C1。
6. plain 与 verify 必须使用定义一致的目标算术。不能 plain 仍走 FMA、verify 因 batch 大走另一套近似算术，然后用接受率掩盖输出不一致。
7. 最终候选与 B_R0 的累计质量直接比较，且重新测 DFlash 的轮数和净成本。

**停止条件：** 紧门失败、量化成本抵消收益、出现 batch 依赖导致 spec/plain 不一致，或两次有证据尝试仍无净收益，均关闭该候选。修复实现 bug 与调整量化配方要分开记录；不能把 decoder 错误统称为“正常量化损失”。

**范围限制：** 第一轮不把全部 dense、所有 IQ 格式、INT8 tensor core 和 Q8 激活一起重写。先回答最小路径是否值得扩展。

### 6.4 NX-06：以每专家实际命中数驱动 vector / matrix 分路

**外部真实规则：** NInfer 在整次调用 ≤8 token 时走 vector；9～64 token 时，支持 matrix 的格式按每专家 pair 数分路，≤8 pair 留 vector、更多 pair 走 matrix；>64 token 的支持格式走 matrix，仍需 device-resident bank 等条件，IQ1_M 另有配置与收益条件。其四列切片还有避免寄存器 spill 的现实原因。不能把它概括成“DFlash2 的八行 verify 一律该上 GEMM”，也不能说外部在 tmax512/1024 时仍原样采用上述9～64分路阈值。[S14][S16][S32]

**适用位置：** 优先大块 prefill。当前已有 routed experts 的 grouped/sorted/MMA；探索的是减少长尾专家 padding 和不合算的 MMA 调度，不是第一次实现 MoE batching。

**步骤：**

- 从 NX-00 采集实际每层专家 pair 直方图、去重专家数、均匀/集中/长尾分布与 padding 比例。
- 对 `format × gate_up/down × K/N × pair_count` 建立少量阈值，不只用全局 token 数。
- 以实际直方图回放为主，人工均匀/集中分布作为边界覆盖。
- 将 sort、prefix sum、分桶、量化、转换、MMA/GEMV、scatter/combine 和新增 workspace 一起计时。
- 分别评估“维持同一算术的调度变化”和“不同算术分路”；前者尝试 C0，后者必须按 C1。
- 小 verify 的矩阵分路最后考虑；先解决同一 token 不应因同批其他 token 改变目标结果的问题。

**采用门：** 在目标大 tmax 的真实长文 prefill 稳定获益，且尾块、小输入、混合格式不退化；阈值写入版本化配置并保留保守回退。若收益只有人工均匀分布成立，则不采用为默认。

### 6.5 NX-07：Graph 和 GPU accepted-prefix，按剩余 Host 成本决定范围

**当前边界：** GPU argmax 和小结果回传已有；剩余路径是 Host 计算 accepted prefix、调 commit、发下一轮以及每 launch 的同步。普通 Qwen4 不是已经完成整轮 Graph 的路径。[S06][S08]

**先做诊断：** 在选定 tmax 与 k 策略后，测短上下文、长上下文各自的 launch gap、同步时间、CPU 调度、H2D/D2H 和取消响应。计算可消除成本的上界。若上界不足收敛门，记录 DEFERRED。

**实施层次：**

1. 从固定 shape 的 trunk plain/verify 子图开始，明确 stable pointers、capacity、workspace、输入更新和错误路径。
2. 再将 accepted-prefix 判定放到设备，输出长度、拒绝位置、bonus/EOS 等紧凑描述。
3. 最后评估减少轮间 Host 往返；保留可观察的 commit 边界、取消点和服务流式输出。
4. Graph key 至少包含数值配置、执行 plan、capacity/shape 档、draft/tap policy 和相关 workspace 布局。资产变更或指针重分配时必须失效。
5. k 变化先使用少数固定宽度图。不要一开始让动态图、动态 k、异步 PLE 和新事务优化同时进入。

**风险与验证：** 地址稳定不等于状态正确。必须覆盖 rewind、0/部分/全接受、EOS、max_tokens、取消、异常、图缓存失效和 eager fallback；重新核对整请求 wall time，不以 launch 数减少作为成功标准。

**4090 的明确排除项：** NInfer 的 PDL 被限制为 SM90+；本项目编译目标是 SM89。PDL 不计入本轮收益预算，普通 CUDA Graph 是另一项能力，不需要以 PDL 成立为前提。[S17][S18]

## 7. 第三阶段：同会话复用与普通模型总验收

### 7.1 NX-08：Q4-18 同会话增量复用必须完成

这一项直接决定多轮对话、代码连续修改和长上下文复问的可用性。它对真实使用的价值可能高于继续把单个 kernel 压低几个百分点，但按已冻结顺序在 M4 有限收敛后进入 GPU 主队列；CPU 设计与 fixtures 可以提前准备。[S01]

**复用对象：** 已真正提交的 token 前缀及与之匹配的全部状态。不是字符串前缀，也不是“看起来相同”的消息列表。服务模板插入、thinking 开关、特殊 token、工具返回格式都可能改变实际 token。

**复用身份至少包括：**

- base、专家资产、稠密/PLE/KV 精度和数值路径；
- tokenizer、chat template、特殊 token 与有效词表；
- 执行 plan、固定 T/core/adapter、tap policy；
- state layout 版本、capacity 与兼容的分块/算术策略；
- draft 资产及上下文 ring 的对应状态；
- 已提交 token 序列和位置、事务 epoch、当前是否存在未提交 verify。

**实现步骤：**

1. 先只支持单会话、单所有者、完整公共前缀匹配后的 append；不引入跨用户全局 KV 缓存。
2. 请求进入时按实际 token 验证已提交前缀。身份不符、公共前缀缩短或发生修改时默认冷重算。当前事务快照不是任意历史前缀的 checkpoint；GDN recurrence、conv 与 PLE history 不能跟随 KV 长度直接截断。只有该边界拥有完整且匹配的状态快照，才允许 rewind。
3. 明确 GDN recurrence、conv tail、PLE history、QSA K/V/raw/block keys、draft context 在 commit 后的边界。
4. 当前服务先输出 anchor/bonus，下一轮才 consume，请求末尾可能有“已输出、尚未提交”的 pending token。显式保存它的身份，下一请求匹配真实 token 序列后恰好消费一次，不能漏算或重复算。
5. 当前代码先 `commit(acc)`，再逐 token emit；若 EOS/max_tokens/取消发生在接受块中途，状态可能领先于可见输出。实现复用时应在 commit 前确定允许保留的前缀，或保留足够恢复点；无法完整恢复则 reset/重算。仅记录三个计数不够。[S08]
6. 完全命中还要持有该边界有效的 next-token 结果/logits，不能复用拒绝后缀残留的输出。取消、错误或中途失败后，将状态标为可恢复或需要 reset，禁止静默复用半完成事务。
7. 输出命中长度、复用 token 数、增量 prefill 时间、重算原因与状态身份，便于审计。

**验证分两种合同：**

| 合同 | 比较对象 | 要求 |
|---|---|---|
| Q4-18 P0 | 相同 launch 划分、相同数值路径的冷重放 | 逐位状态/输出一致 |
| Q4-18 P1 | 增量 decode/prefill 与普通冷重算 | 按既有 KL/NLL、token 一致率等合同；明确不同算术可能产生差异 |

不能因为 P1 允许数值差异，就放松 P0 的状态错误检查。相关阈值直接沿用/补齐 Q4-18 正式合同，不能从别的模型拿一个 tolerance。

**覆盖：** 追加、完全命中、部分前缀修改、模板变化、清空、长短交替、capacity 末尾、取消后复问、连续 spec 请求、sampling plain 请求、错误资产拒收。按实际使用路径覆盖即可，不为无需求的多租户缓存扩张范围。

**完成门：** 正确性合同满足；复用请求的 TTFT 净收益稳定；长会话反复使用无显存/RAM持续增长、无跨请求状态串扰；失败后可以明确恢复。

### 7.2 NX-09：Q4-16 总验收与采用决定

**H3 回答的是研究底座数值准入，不是完整任务能力。** 目前不能把 E1、28/28 needle 或少量短生成当作编码、工具使用、中文指令和真实长任务已经“无损”的证明。[S01][S02][S22]

最终确认只对选定的一到两个候选执行，避免对每个 tile 反复跑大规模能力集。

**必须交付四张表：**

1. **质量表：** 累计 R0 比较、当前 H-S 增量、各分组、长上下文、任务能力、失败分类和区间。
2. **性能表：** 短任务、65K、128K、200K，TTFT、完整请求耗时、plain/spec、acceptance 与轮数、峰值和余量。
3. **服务表：** 启停、健康/就绪、容量拒收、取消、EOS/stop、sampling plain、同会话复用和异常恢复。
4. **收敛表：** 每个可能有实质收益的方向是 PASS、NO_BENEFIT、BLOCKED 还是 DEFERRED，附证据与剩余触发条件。

**与 Inkling 的比较：**

- 沿用 XB-01 的同口径框架，冻结两侧完整配置。
- 同任务文本、同输出约束和判题；各模型独立 tokenizer，保留实际输入/输出 token 数和字节数。
- 分开报告“固定输出长度的性能回放”和“自然完成任务的总耗时”。后者输出较长可能是行为差异，不是单纯内核慢。
- 普通 Qwen4 同时报告能力与成本；不能因其中一侧某个子项领先就宣布全面优于另一侧。
- sampling、thinking/effort、模板和截断规则必须显式相同或说明无法相同的原因。

**结束条件：** 普通最大 200K 目标完成；M4 有限收敛；Q4-18 满足合同；任务质量证据足以支持相应采用范围。证据不足可以保留 H-S 研究档、R0 稳定参照，并明确 BLOCKED/INCONCLUSIVE；不能为了进入 Loop 而把未知写成 PASS。

## 8. 条件支线：PLE、草稿来源与其他热点

### 8.1 NX-10：PLE 优先做低成本去重/缓存，再考虑重叠

**启动条件：** 在新 tmax 与目标负载下，未隐藏的 PLE/Host 准备仍对关键路径有足够份额，或真实冷启动/低命中场景明显拖慢服务。旧的 8.8% 空闲已被 M4-E 改善，不能继续用于新方案收益估计。[S01]

**候选顺序：**

1. 批内 row 去重与 scatter、复用 staging buffer，减少重复系统调用。
2. 小而有界的已读取行缓存；借鉴 NInfer 的 set-associative/CLOCK 思路，但按本机命中和锁成本选容量。
3. 对已知 prompt 的下一块准备输入。
4. 对已产出的 draft 候选做只读 PLE hint。
5. 只有确认仍有收益，才实现多阶段队列、双缓冲和跨轮重叠。

**依赖不能画错：** 当前 verify 使用的 PLE 是 verify 的输入依赖，不能和这次 verify 自身天然并行。可隐藏的是下一块，或下一轮已经可确定的一部分输入。NInfer 为不同候选前缀使用独立 context；本项目也不能把完整草稿链当作已经提交的历史。[S19][S20]

**建议接口边界：**

```text
prepare_rows(history_snapshot, token_candidates, artifact_identity)
    -> immutable PreparedRows(epoch, row_ids, owned_buffers)

prefetch_hint(PreparedRows) -> optional cache warming
demand_read(PreparedRows)   -> complete validated rows or explicit error
commit_history(accepted_prefix) -> only the transaction owner may call
```

这是建议接口，不是当前代码已有 API。

缓存 key 包含 table/artifact、格式、scale 与 row 身份。仅成功完整读取后 admission；hint 可以失败，demand 失败必须按正常错误处理。队列有容量、epoch、取消和 drain；reset 后迟到的读取不得污染新会话。

**主机预算：** 64GB RAM 不是全部可供 PLE cache 使用。文件页缓存、模型 mmap、构建/服务进程、pinned staging 都会占内存。先测命中与 available，再选小预算；不预设一个 40GiB 应用层缓存并假装它不挤占 page cache。

**停止线：** 仍按两轮尝试后 prefill 墙钟改善不足约 3% 的现有专项规则结案；若任务是冷启动可靠性，可单独定义目标，不能借“缓存命中率很高”替代墙钟收益。不得通过 drop_caches 或驱动修改制造不符合实际窗口的环境。

### 8.2 NX-11：BF16 PLE 是独立格式与质量探索

Catalog 能识别 BF16，并不代表 GPU Session 已能使用；当前 Session 对非 `F8_E4M3` 明确拒绝，随后按单字节行准备数据。[S06][S12]

因此该任务不只是换一个文件路径，应包含：

- 先核对同源 revision、table 行顺序、hash multipliers/primes/offsets、tokenizer 与词表；再定义格式枚举、row bytes、分片定位与边界检查；
- BF16 读取、staging、GPU 转换/注入，或者受控 CPU 转换路径；
- FP8/BF16 的 table 身份、scale 身份和缓存失效；
- RAM、SSD 读取、页缓存、H2D 与峰值显存的完整差异；
- 同底座、只改变 PLE 的能力/数值对照。若外部 BF16 与当前 FP8 的表内容或映射不同，它就是新的资产候选，不能把结果只归因于精度。

**启动理由必须具体：** 例如某类长任务对 PLE 精度敏感，而非“精度越高总是更好”。先用开发集和局部诊断证明有值得投入的方向，再安排大资产和长测。外部 WaveCut PLE 仓库可用于结构与可用资产核对，不自动替代本项目现有 PLE 质量参照。[S24]

BF16 对照即使质量改善，也可能因 I/O 变大而不适合默认；结果应落在质量/延迟/RAM 的取舍表中。现有资产可用时不提前申请或下载无关的大模型文件。

### 8.3 NX-12：草稿来源、更新 MTP 与草稿 head 的有条件探索

将这些工作统一在“可替换 proposal 来源”边界内，target verifier 和 StateTxn 继续共用。首先用实际成本决定选择哪一项，不能三项一起开。

| 候选 | 适用证据 | 最小实现与验收 |
|---|---|---|
| prompt / suffix copy proposal | 代码编辑、重复上下文中有连续可复制 token | 有界检索、位置/长度约束、目标完整验证，测检索成本与净收益 |
| 更新后的官方 MTP | 小规模接受率/每轮成本优于现有 MTP 或 DFlash | 固定 revision，仅替换相关 MTP 资产，记录所有变化；target 合同不变 |
| 草稿 head 缩小候选空间 | draft head 真实占比足够 | 仅改变 proposal，完整 target head 继续验证；接受率和总时间一起看 |
| DFlash 与 copy 来源选择 | 两种负载有互补收益 | 简单先验规则或留出验证，不先做复杂混合搜索 |

DFlash2 的公开配置是 anchor+7 候选的八宽块，具有自己的 selector 和 target taps。WaveCut 文档中的 MTP proposal head 裁剪属于另一条路径，不能将两者概念合并。外部在 GB300、大并发等环境给出的平均接受长度也不能作为本机 200K 的吞吐或质量承诺。[S23][S25]

**共同正确性门：** 同 target greedy 输出等于 plain，所有接受/拒绝/取消边界正确。草稿 head 改动只要仍完整验证，不需要冒充 target 精度改动；如果同时裁剪 target head，则升级为独立 C1/C2 质量项目。

### 8.4 其他候选的明确触发条件

| 方向 | 当前处理 | 何时再启动 |
|---|---|---|
| FP8 block keys / 近似 indexer | DEFERRED；现实现仍 F32，H-S 普通容量暂有余量 | 新容量目标必须节省该项，或 indexer 已成新瓶颈；作为 C1 |
| top-k 分层选择 / sparse gather | 候选备选，不与已完成 B2/D 重复 | 新 tmax 下真实 kernel/关键路径占比足够 |
| verify 多行共享可见集 | 高正确性敏感度，暂不默认 | 证明不同 query 的可见性与选择语义可保持；不错误共用 top-k |
| GDN chunked / WY / V 分块 | 按热点启动 | GDN 在目标 prefill 成主要成本；改变运算顺序按 C1 |
| HC / BF16 小矩阵融合 | 先测 launch 和读写成本 | 可复用输入、保持顺序，或有明确近似合同 |
| target LM head 近似筛选 | 暂缓 | 归因确认 target head 成本大，且能建立全词表目标质量合同 |
| 全量 F 资产替换 | 当前不走 | H-S 不能满足能力/容量目标，且完整资产的验证成本合理 |
| 扩大专家解码缓存 | 暂缓 | 实测复用距离与容量支持；不能把全专家 int8/f16 展开到显存 |
| NVMe/KV 卸载、分布式、512K/1M | 不纳入本轮普通 200K 完成条件 | 用户目标变化后另立容量、吞吐与稳定性计划 |
| SM90 PDL / Hopper 专用路径 | 排除 4090 收益预算 | 更换硬件后再评估 |

这些方向不是永久否定，而是把“有实现可参考”和“当前项目值得做”分开。主线收敛表记录触发条件即可，无需为了完整性先写代码。

## 9. 普通主线之后：Loop

### 9.1 NX-13：先做 R03 的能力收益，复用现有 adapter

本项目已有 `LoopRef::open`、`LoopWeights::upload`、`Session::new_looped`，以及公开 checkpoint 的 R00/R01/R02/R02b 验证。当前支持范围是该 checkpoint 的 zero LoRA B 与 entry/四个 mixer；非零 LoRA B 和非零 Qwen4 LoopCD 会被加载器拒绝。[S01][S11]

因此下一步应是：

1. 在普通主线最终选定的相同 base、相同量化下重建必要的 Loop 保真覆盖。
2. 固定 adapter hash、core、T、gate folding、数值配置和 tokenizer。
3. 同一任务成对比较 T1/T2/T3，报告逐题差异及能力/成本区间。
4. 先小上下文证明价值，再按容量逐档扩展长上下文。
5. 保留能力、代码/数学/中文/长任务分别看，不能让某组提升掩盖关键组退化。

不得拿 T1/R0 对 T3/H-S，然后把量化和循环的混合变化全部归因于 Loop。现有 logits 变化证明循环确实执行，不证明任务更好；R03 才回答后者。沿用现有 R03 的数据边界：**LPW07 的 768 题封存确认集不纳入 R03**，另备独立能力集。[S01][S21]

**收益合同建议：** 执行前选定主要任务簇和最小有用效应，例如在给定请求延迟预算下显著提高可验证任务成功率，或在相同成功率下减少重试成本。效应阈值由真实任务价值决定，不以“所有任务都更快”作为不现实前提，也不在看到结果后挑选成功组。

**停止线：** T2/T3 没有达到预登记能力/成本收益，或关键能力明显退化，则记录 NO_BENEFIT/DEFERRED，停止 Loop 性能大改与动态策略。区间过宽最多按预设预算补样，不反复改测试集。

### 9.2 当前 Loop 的状态数量，不能算错

core 为物理层 `[12,28)`，共 16 层：12 GDN、4 QSA。物理权重仍是 40 层；每增加一遍 core，增加 16 次 visit 和独立状态槽。PLE 注入点在 core 外，当前仍为一份历史。[S27][S28]

| 固定 T | 物理层 | visits | GDN 状态槽 | QSA 状态槽 | PLE 槽 |
|---:|---:|---:|---:|---:|---:|
| T1 | 40 | 40 | 30 | 10 | 1 |
| T2 | 40 | 56 | 42 | 14 | 1 |
| T3 | 40 | 72 | 54 | 18 | 1 |

“共享权重”只意味着不复制参数；每个 visit 的 QSA K/V、raw/block keys、GDN recurrence/conv 必须独立。也不能因为权重相同就把不同 pass 的同一层任意相邻执行，前一遍 core 的输出仍构成后一遍的依赖。

### 9.3 NX-14：Loop+DFlash2 是独立兼容任务

当前 `attach_draft` 和 `attach_mtp` 在 `self.lw.is_some()` 时拒绝，looped plan 没有 draft taps。T2/T3 的事务测试通过不等于已经可以带 DFlash2 运行。[S06][S28]

**硬前置：** NX-13 找到有实际价值的固定 T 档。否则不投入这项接入成本。

**设计必须回答：**

- 草稿特征明确绑定 `(weight_layer, pass, visit, TapPoint, feature_slot)`。
- 相同物理层在多个 pass 出现时，选哪个特征、哪个 HC 输入点，必须有清晰语义；不能“最后一次覆盖”后就视为正确。
- 草稿训练时的 trunk 特征与 Loop 特征分布可能不同。可以验证 target 一致性，但不能预先保证接受率。
- target 是固定 T 的 verifier；plain 与 verify 采用一致数值路径。
- commit/rollback 覆盖所有 visit 的 GDN/QSA、PLE、draft ring、accepted prefix、bonus 和容量边界。
- session identity 新增 Loop plan、T、adapter 和 tap policy，避免跨配置复用。

**验证顺序：** 小上下文 T2/T3 全状态正确性 → 接受边界/取消 → 32K/65K/128K 容量 → 200K 若预算允许 → k/width/tmax 的净收益。不得直接从普通 H3 的余量推导 T3+draft 可用。

**采用门：** 全部正确性满足且完整请求净收益成立。若 draft 接受率低或额外状态/计算成本抵消收益，保留 fixed-T plain，不强推投机。

### 9.4 NX-15：动态 T、LoopCD 和通用 overlay 的进入条件

**优先顺序：** 先固定请求级 T 选择，再研究逐 token 动态 T；先复用当前公开 adapter，再研究非零 LoRA 和通用 overlay。所有方向都在 fixed-T 能力收益成立后开展。

逐 token 动态 T 有一个实质难点：跳过某个 pass 后，这个 pass 的 KV/GDN 历史没有更新。后续 token 恢复高 T 时，必须补状态、重算，或定义允许该历史缺项的新模型策略；补算成本必须计入收益。只写“简单 token 少跑一遍”不能构成正确执行方案。

LoopCD 改变目标分布，当前 Qwen4 loader 明确没有接入。需独立 oracle、能力合同和状态身份；不能把其他模型已做的 LoopCD 记录当作 Qwen4 完成证据。

跨 pass 权重缓存同样先证明复用距离与缓存容量。可以借鉴单次调用内共享解码，但不承诺跨 pass 权重始终驻留 L2，更不能把解码成 int8/f16 后的膨胀空间忽略。[S11][S21]

## 10. 内存、容量与资源合同

### 10.1 三本账同时维护

1. **静态字节账：** 权重 payload、格式 metadata、每状态槽和 workspace 的公式。
2. **实际分配账：** `memory::session_state` 与 `Session::state_ledger`，加所有新 buffer、VMM arena 和分配器影响。
3. **运行峰值账：** 加载、prefill、verify、steady decode、取消/重建阶段的真实显存/RAM峰值及结束余量。

静态模型只是预估；nvidia-smi 的低频采样也可能漏短暂峰值。优先结合分配事件/内部 high-water 与外部采样，不仅看运行结束一行。[S06][S27]

### 10.2 当前状态的可复算公式

令 `C` 为实际 capacity，`t` 为 tmax，`l` 为 state-only 记录最大行数，`G` 为 GDN 槽数，`Q` 为 QSA 槽数。当前实现中：

| 项目 | 字节公式 |
|---|---|
| FP8 QSA K/V | `Q × C × 2 × 2 × (256+4)` |
| F32 block keys | `Q × ceil(C/4) × 128 × 4` |
| F32 raw ring | `Q × min(C,t+3) × 128 × 4` |
| GDN state + conv tail | `G × (2 MiB + 96 KiB)` |
| PLE history | `9 × 8192 × 4 = 294912 B` |
| 事务 snapshot | `G × (2 MiB + 96 KiB) + 294912` |
| state-only record | `4l × [G × (12288+64) + 8192]` |
| indexer scores | `r × ceil(C/4) × 4`，r 由 score cap 和 t 约束，跨 visits 复用 |
| LoopScratch | `4t × (6×8192+128)`，当前 rank128 |

K/V 每槽每 token 为 1040 B，其中包含每个 position、KV head、K/V 各自的 F32 scale。Block keys 和 raw 仍是 F32；`ASTRAL_Q4_KV=fp8` 只改变 K/V。静态 `Profile::P2Fp8` 中一字节 index key 的估算不能替代当前实际分配。[S06][S27]

这些公式尚未包含全部权重、一般 activation workspace、adapter、draft、graph、排序/量化 scratch 和 allocator 开销，不应把小计当作整卡占用。

### 10.3 Loop 200K 的纸面增量

按 `C=206848、t=128、l=8`，含 snapshot 和 state-only record，T2/T3 相对普通 trunk 的已知增量：

| 项目（MiB） | T2 | T3 |
|---|---:|---:|
| FP8 QSA K/V | 820.625 | 1641.250 |
| F32 block keys | 101.000 | 202.000 |
| raw ring | 0.256 | 0.512 |
| GDN state + tail | 25.125 | 50.250 |
| snapshot | 25.125 | 50.250 |
| state-only record | 4.523 | 9.047 |
| LoopScratch | 24.063 | 24.063 |
| 已知小计 | **1000.717** | **1977.371** |

这是源码公式推算，**不是 GPU 容量 PASS**。还要加实际 adapter 与其他差异。Loop T1 本身也分配 LoopScratch；若以已加载 adapter 的 Loop T1 为比较基线，就不再把相同 scratch 重复计入。

tmax1024 时 LoopScratch 已为 192.5 MiB。tmax 增大、draft 接入、graph 固定缓冲都可能继续占空间。因此 H3 的 5300.5 MiB 余量不能直接继承为 T3 的 ≥4096 MiB，更不能证明全过程安全。[S06][S27]

### 10.4 64GB 主机的预算

- 固定模型和 PLE 的 mmap/page cache、进程 RSS、pinned buffers、应用层 cache 分开记录；文件驻留页与 RSS 不能简单相加成“独立内存”。
- 定时阶段不并行编译、大下载、模型复制或无关压力任务。
- 缓存从小容量按命中/墙钟收益增长；达到稳定收益即停止。
- BF16 PLE、大规模临时展开权重或磁盘卸载需要重新做主机内存和 I/O 账。
- 不将历史窗口中“当时 GPU 空闲”视作未来执行授权或当前状态；每次窗口按最新 guard、运行手册和现场状态检查。

## 11. 正确性、质量与统计合同

### 11.1 保留 H3 已冻结的真实门

| 门 | H3 合同 | 已有结果 |
|---|---|---|
| E1 pooled | 283 items；NLL 总和比的 95% 上界 ≤1.020 | ratio1.00640，upper1.00886 |
| E1 分组 | 8 组各 ratio ≤1.030 | 最大 Java1.02773 |
| 长文 | 5 个 bin 与 200704 各 ratio ≤1.040 | 5 bin 约0.99375–1.01770；200704 为1.01205 |
| needle | 规定 28 例全部通过 | 28/28 |
| selftest | 所有对应格式/路径通过 | 当时288/288 |
| greedy 投机一致性 | S a1/a2/a3/l，输出192；L204800，输出256 | spec/plain逐 token相同 |
| 容量 | 204800+DFlash2+tmax128结束余量≥4096 MiB | 5300.5 MiB |

来源是 H3 正式脚本和 verdict。[S02][S26] 较早方案中“长文≤1.020、待确认”等文字已被之后的正式 H0/H3 合同覆盖；本方案使用已生效的 ≤1.040。这里的 4096 MiB 是**结束余量**，不是全过程最小余量。

### 11.2 双基线和增量预算

每个新的 C1 候选同时报告：

- `C_i / B_R0`：最终组合的累计质量，必须满足 H3 的适用研究门，以及本轮正式任务合同。
- `C_i / B_H`：本次改变带来的额外损失与收益。

建议新 C1 的开发准入增加一个较紧的增量筛选：pooled 95% 上界 ≤1.005、关键分组不出现超过预先冻结容限的退化。它是**待执行前冻结的新筛选规则**，不是已授权放宽后的正式 H3 替代物。旧任务若有更严格的两侧范围或 ΔNLL 门，仍按它自己的合同执行。

最终累计比较必须直接计算，不能将多个 ratio 或各自置信上界简单相乘后宣称过门。Java 当前相对余地约 `1.030/1.02773−1=0.221%` 只说明紧张程度，不是新的统计阈值，也不能据此给某条路径固定分配误差额度。

### 11.3 不同一致性问题分别处理

| 比较关系 | 验收方式 |
|---|---|
| 同配置 C0 前后 | 数值不变论证 + 风险覆盖的位一致/状态一致 |
| 同 target greedy spec/plain | 逐 token 相同；不一致先按正确性错误处理 |
| IQ H-S 与 R0 | 允许自然生成分歧；按累计 NLL、长文和任务能力合同 |
| 同会话 P0 复用与相同 launch 重放 | 逐位一致 |
| 同会话 P1 增量与冷重算 | 按Q4-18近似合同执行，具体阈值在运行前冻结，不能混为P0 |
| T2/T3 与 T1 | 目标模型变化；能力、保留能力与成本比较 |
| LoopCD / 动态 T 与固定 T | 独立目标语义及能力合同 |

不为精确 C0 的每个 tile 反复跑完整数千题能力集；验证范围跟随实际风险。反过来，C1 不能借用 C0 标签免掉质量门。

### 11.4 NLL 统计与数据完整性

当前比较器以共同 item 集合计算，并用字典载入 item；重复项可能覆盖，缺项可能因取交集而被隐藏。新增 wrapper 应先检查完整集合，再调用既有统计，保持历史数值口径。[S13]

正式 E1 统计保持：

```text
pooled_ratio = sum(candidate token NLL) / sum(reference token NLL)
bootstrap 单位 = 成对 item
默认历史实现 = 2000 次，seed17，95% percentile interval
```

这是 NLL 比值，不是 PPL 比值。若另报 PPL，应计算相应平均 NLL 差的指数，不能把 1.00640 直接叫“PPL 增加0.64%”。

新增长任务集合按独立文档/任务聚类统计；同一文档相邻窗口不能当作大量独立样本。forced prefix 上的 logits/NLL 才能作同位置数值比较；自由生成分叉后不要把不同语义位置的 logits 当成配对误差。

### 11.5 任务非劣与能力评估

沿用前一份项目方案中的建议业务合同：关键编码/工具任务的配对成功率差 `candidate−R0`，95% CI 下界 ≥−1 个百分点；关键协议回归零新增失败。该业务门是待正式预注册的采用标准，**不是 H3 已经通过的内容**。[S22]

| 维度 | 判题与主要关注 |
|---|---|
| 编码 / 修复 | Java、Python、SQL、配置、跨文件修改；编译/测试；问题解决率 |
| 工具使用 | schema、参数、工具结果后续执行；协议错误与任务完成 |
| 中文 / 指令 | 多约束、结构输出、引用和信息抽取；固定可评分条件 |
| 数学 / 推理 | 可验证答案；不以该组改善抵消编码退化 |
| 长上下文 | 多证据、多跳、跨文件关系、冲突事实与尾部持续生成 |
| 稳定性 | 复读、截断、无终答、空回复、异常控制输出 |

开发 pilot 建议 200–500 个配对任务，并覆盖 32K/65K/128K/200K。长桶每桶约 24 个独立任务可作覆盖起点，但不等于能够证明 1pp 非劣。正式样本量由 pilot 的 discordance 和要求的区间宽度决定；可能需要上千配对任务。

在简单正态精度近似下，discordance 为2%/5%/10%时，95%区间半宽约1pp需要约769/1921/3842对；这是规划估算，不是正式功效保证。必须同时考虑关键分组和最终统计方法。预算不足导致区间宽时，写 BLOCKED、原因 INCONCLUSIVE，保留现有默认/研究边界。

开发集用于诊断和选择候选；正式保留集用于最终确认。不得反复在同一保留集调量化配方、阈值或 Loop 策略，再把它当未见数据。

## 12. 实验设计与性能判定

### 12.1 分层扩大，不跑无意义的全组合

| 层级 | 输入 / 配置 | 回答的问题 |
|---|---|---|
| L0 格式 / 算子 | 六 IQ 格式、真实块、byte/scale 边界、CPU oracle | 实现是否正确 |
| L1 真实矩阵 | 已归因的 N/K，slot1/2/4/8，尾组 | 局部是否值得继续 |
| L2 路由 / 状态 | 真实专家直方图、固定 token、commit 边界 | 调度与事务是否正确 |
| L3 短系统 | a1/a2/a3/l；plain/spec；固定输出预算 | 是否改善真实轮成本 |
| L4 长系统 | 65536→131072→204800；选定 tmax | 长上下文收益、容量与稳定性 |
| L5 正式质量 | 冻结 E1/长文/needle + 任务确认集 | 是否达到准入与采用条件 |
| L6 服务 | 多轮、取消、边界、恢复、长短交替 | 能否稳定交付 |

算子明显失败就不跑 200K；小上下文没有收益也没有长上下文专属机制，就不继续昂贵全矩阵。一个配置选择只改变一个主要因素；最终组合再直接验证，避免把多个单项收益相加。

### 12.2 两条性能轨迹

**固定轨迹回放**用于解释计算成本：相同输入 token、相同必要状态和输出步数，必要时 forced prefix，分清 kernel、路由与量化差异。

**真实任务生成**用于解释实际体验：自然 EOS、真实 max_tokens、完整工具任务或代码测试，报告请求总耗时、任务成功率、输出长度、轮数与资源。

这两条都需要。仅用真实生成可能把输出长度变化误认为内核变化；仅用固定回放又看不到 acceptance、任务失败和复读导致的额外成本。

### 12.3 配对方式与报告

- 筛选阶段先少量 A/B；正式性能候选建议 3–5 对交错顺序，预先固定 warmup、timed run 和异常判定。
- 同窗口比较，记录每次原始结果；环境有异常的试次只能按预先规则剔除，并保留原始记录和理由。
- 大规模正式任务不与编译、下载、压缩、外部服务测试并行。
- 报每对差值、median、分布/区间；p95 只在样本量足够时报告，三次长跑不能包装成可靠 p95。
- 区间和最小值得采用的效应在基线方差明确后冻结。约 3% 的收敛线不代替统计可信度。
- 新旧组合同时改变了质量或输出长度时，给每请求总耗时和成功率，不只给 ms/token。

### 12.4 接受长度的正确用途

令第 r 轮实际发出的 token 数为 `e_r`，总成本为 `c_r`。聚合成本为 `Σc_r/Σe_r`。接受率高不保证收益，因为 draft 可能更贵；接受率低也不能单独证明 target 质量下降。

比较 H-S 与 R0 时，其不同目标 token 轨迹可能自然造成不同 round count。要说明内核收益，使用相同候选前后或固定轨迹；要说明实际部署收益，则保留这些行为差异并完整报告。

EOS、截断、capacity 尾部的无效计算必须计入。若策略为避免溢出直接停止输出，应同时报告是否违反用户的可生成长度预期，不能用“更早结束”获得虚假的加速。

### 12.5 采用与结案规则

| 情况 | 结案与后续 |
|---|---|
| 正确性失败 | FAIL，定位并回滚；不进入性能宣传 |
| C1 累计质量越界 | FAIL 或保留诊断分支；默认不启用 |
| 实现正确但端到端无收益 | NO_BENEFIT，保留原始 profile 和原因 |
| 触发条件不成立 | DEFERRED，写清再启动条件 |
| 缺数据/环境/权限/足够统计证据 | BLOCKED，写原因；不伪装 PASS |
| 收益稳定且合同全部满足 | PASS，进入组合与最终确认 |
| 只有 microbenchmark 获益 | 继续有限筛选或 NO_BENEFIT，不直接合入默认 |

每个独立候选最多两轮有依据的实现尝试。两轮指“两个有证据的设计迭代”，不是限制只能测两次；每轮仍需足够配对来判断噪声。

## 13. 执行窗口、交付物与回执规范

### 13.1 按窗口安排，避免给出虚假的日期承诺

以下是执行顺序与资源安排，不是已经预约的日程。GPU 时间以最新基线实测和正式任务规模估算；没有足够数据时不编造“某日必完成”。

| 窗口 | 主工作 | 可并行 CPU 工作 | 退出条件 |
|---|---|---|---|
| W0 准备 | 不占 GPU；NX-00 manifest、完整性校验、归因设计 | 任务集/协议 fixtures、内存账、源码/SASS准备 | 实验合同和输入齐备 |
| W1 首个基线窗口 | 当前 H-S、必要 R0参照、短/长成本归因 | 整理回执和形状表 | 基线可复现，确定下一热点 |
| W2 容量兑现 | NX-01 tmax512/1024 + 必要补档 | NX-02小改动与状态覆盖设计 | 选定分块档或明确阻塞 |
| W3 C0 与轮成本 | NX-02，NX-03固定k/回退筛选 | M4-C组合合同、DP4A oracle设计 | 有收益候选和已关闭分支 |
| W4 条件改进 | NX-04优先；NX-05/06/07按证据选一个 | 后续方案、正式保留集准备 | M4有限收敛 |
| W5 服务复用 | NX-08、边界和稳定性 | 最终配置说明、回滚演练文档 | Q4-18合同满足 |
| W6 普通总验收 | NX-09，最终能力/性能/XB | 完整审阅与剩余事项交接 | M6完成或明确BLOCKED |
| W7 Loop能力 | NX-13 | tap/状态兼容设计 | R03值得继续或结案 |
| W8 后续Loop | NX-14，再按证据决定NX-15 | 无需提前占用GPU | 独立合同判定 |

NX-10/11/12 只在触发条件成立时插入相应 M4 窗口。任何一项 BLOCKED 都要说明是否阻挡主线；可选优化阻塞不应让必要验收无限延期。

**角色分工建议：** 实验负责人冻结合同并串行管理 GPU；内核负责人处理算术与热点；模型/状态负责人处理 plan、事务与复用；评测负责人维护数据身份和统计。一个人可以兼任，但正式候选应至少经过一次独立源码/证据复核。并行的是准备与审查，不是在一张 4090 上同时跑相互干扰的实验。

### 13.2 每个工作包的最小交付物

| 工作包 | 必须留下的证据 |
|---|---|
| NX-00 | 两条基线 manifest、完整性报告、形状与轮成本、环境回执 |
| NX-01 | 每档容量/峰值、TTFT/decode、选档理由、配置身份 |
| NX-02 | C0论证、源码差异、位一致/状态覆盖、配对收益或失败结论 |
| NX-03 | 固定k表、策略特征/阈值、留出划分、净收益与边界覆盖 |
| NX-04/05 | 新算术合同、oracle、增量/累计质量、组合性能 |
| NX-06 | 真实专家直方图、阈值表、完整dispatch成本、回退覆盖 |
| NX-07 | eager/graph对照、key与失效规则、状态/取消回归 |
| NX-08 | 前缀身份与状态协议、命中/失效原因、pending token处理、长会话稳定性 |
| NX-09 | 四张总验收表、采用范围、未解决项与回滚说明 |
| NX-10/11 | PLE身份/格式、I/O关键路径、缓存/预取边界或质量对照 |
| NX-12 | proposal来源身份、target一致性、检索/起草成本、净收益 |
| NX-13 | 同底座T1/T2/T3逐题结果、能力/成本区间、容量事实 |
| NX-14/15 | 新plan/tap/策略合同、完整状态证据、收益与停止判定 |

### 13.3 建议的实验 manifest

以下为新增回执的建议结构，不要求已有历史产物补出并不存在的字段。无法提供的字段明确 `null` 并说明原因，不能伪造。

```json
{
  "experiment_id": "NX01_HS_DF2_200K_T1024",
  "status": "NOT_RUN",
  "purpose": "Freeze a larger prefill chunk on the current H-S base",
  "engine_commit": "1f4237a20ad439c011729cd3847366ac5e43e0b5",
  "ledger_commit": "86cd0799da273361ab9a79b6e85a8faba38ff4d0",
  "binary_sha256": null,
  "build": {
    "cuda_arch": "sm89",
    "cuda_toolkit": null,
    "compiler_versions": null,
    "build_flags": []
  },
  "asset_manifest_sha256": null,
  "tokenizer_sha256": null,
  "chat_template_sha256": null,
  "target": {
    "recipe": "H-S",
    "expert_manifest_sha256": null,
    "dense": "current Q8/BF16 recipe",
    "ple": "current FP8 table and scale",
    "qsa_kv": "fp8",
    "block_keys": "f32",
    "math_profile": "current H2c3 baseline"
  },
  "draft": {
    "kind": "DFlash2",
    "asset_manifest_sha256": null,
    "precision": "q8",
    "tap_policy": "current trunk",
    "proposal_policy_version": "current fixed block"
  },
  "execution": {
    "input_tokens": 204800,
    "capacity": 206848,
    "tmax": 1024,
    "requested_output_tokens": 256,
    "mode": "greedy-spec",
    "state_commit": "state-only",
    "arena": true
  },
  "input_manifest_sha256": null,
  "environment_overrides": {},
  "comparison_baselines": ["B_R0", "B_H"],
  "contract_sha256": null,
  "warmup_policy": null,
  "raw_receipts": [],
  "memory": {
    "peak_allocated_mib": null,
    "minimum_free_mib": null,
    "free_at_end_mib": null
  },
  "result": null
}
```

实际资产 manifest 应列全部相关 shard，不只记录第一个 GGUF 文件。代码 SHA、资产 SHA、数值配方和执行配置分别标识，避免“同模型名”掩盖不同模型。

### 13.4 既有脚本怎样复用

| 已有脚本 / 入口 | 用途 | 复用时注意 |
|---|---|---|
| `tools/q4/q4_h2c3_smoke.sh` | H2c3与H2b冒烟/输出比较 | 固定旧二进制和路径；新实验先复制为明确候选runner |
| `tools/q4/q4_h2c_kab.sh` | P/S kernel归因 | 短trace不是200K全负载，新增调用归因 |
| `tools/q4/q4_h3_gate.sh` | 已冻结H3合同 | 历史二进制/阈值不能被静默改写 |
| `tools/q4/q4_nll_compare.py` | NLL统计 | 外层新增完整性校验，保留统计方法 |
| `tools/q4/q4_m4e_smoke.sh` | PLE读取对照 | 旧环境和旧tmax收益不能直接继承 |
| `qwen4-spec / xm-score / serve-qwen4` | 实际CLI/服务验证 | 记录完整argv/env和退出码 |

正式脚本另起明确 ID 和输出目录，不覆盖历史 PASS/FAIL 回执。手工改 shell 环境后要清理所有影响本实验的 `ASTRAL_*` 开关；仅打印本任务必要的配置，不导出可能包含凭证的完整环境。

### 13.5 首个 200K+tmax1024 的命令形状

下面只展示当前 CLI 的核心参数与已存在资产目录命名。执行者需先在实验机初始化现有 `LAB/MODELS` 环境、冻结 runner/contract、检查当前窗口与 `guard`，并确认二进制和所有资产 hash。它不是已执行命令，也不是完整 gate 的替代。

```bash
Q4_BIN="$LAB/runs/q4/bin/astral-q4-1f4237a2"
Q4_MODEL="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
Q4_DRAFT="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
Q4_IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
Q4_IDS="$LAB/runs/queue_20261207g/doc_204800.ids"
Q4_OUT="$LAB/runs/q4/nx01_hs_df2_t1024_trial01"

test -x "$Q4_BIN" || exit 1
test -r "$Q4_IQ" || exit 1
test -r "$Q4_IDS" || exit 1
test ! -e "$Q4_OUT.json" || exit 1
sha256sum "$Q4_BIN"

# 正式 runner 在此之前清理全部相关旧开关，完成预热及 guard。
env \
  CUDA_MODULE_LOADING=EAGER \
  ASTRAL_P1_PREFILL=all \
  ASTRAL_Q4_DENSE=q8 \
  ASTRAL_Q4_KV=fp8 \
  ASTRAL_Q4_ARENA=1 \
  ASTRAL_Q4_DRAFT=q8 \
  ASTRAL_Q4_EXPERTS_GGUF="$Q4_IQ" \
  "$Q4_BIN" qwen4-spec "$Q4_MODEL" "$Q4_DRAFT" "$Q4_OUT" \
    --n 256 --capacity 206848 --tmax 1024 @"$Q4_IDS"
```

相同 runner 下只改变 tmax，先 128 参照，再 512/1024；依照分配账决定是否进入下一档。运行前后 guard、峰值采集、退出码、token/轮数校验都由正式 runner 完成。不要把旧脚本直接运行后得到的旧 SHA 输出登记成当前实验。

运行环境沿用项目最新手册：单 GPU 作业、构建与计时分离、禁止为了 profiling 改驱动或时钟/功耗设置、不清系统页缓存。旧 `lab_window` 是否会自动恢复其他进程须按最新运行手册确认，不能套用早期流程。[S29][S30]

## 14. 台账整合、配置切换与回滚

### 14.1 对旧建议的处置

| 旧建议主题 | 本次处置 |
|---|---|
| 从头接入 IQ / CPU oracle | 已完成，不重复立项 |
| 第一优先全面上 DP4A | 改为 NX-05 条件 C1，排在显存兑现和C0之后 |
| 实现多列 IQ / Q8共享 | 四列IQ与八列Q8已有，改为形状/寄存器调优 |
| 全面上 PLE 异步流水线 | 改为 NX-10；先看M4-E之后的残余关键路径 |
| GPU argmax / 小结果回传 | 已完成；仅补剩余接受前缀与Host边界 |
| 用NInfer八行verify直接改GEMM | 不采用该推论；NInfer≤8仍vector |
| 把所有Q8 kernel当LM head | 先按真实调用位置归因 |
| BF16 PLE直接替换路径 | 改为独立格式与质量任务 |
| 实现Loop adapter loader | 现有公开checkpoint路径已完成；补身份与能力验证 |
| T2/T3事务通过即Loop投机可用 | 明确否定；另立NX-14兼容任务 |
| 权重共享就能跨pass省带宽 | 只作为待验证假设，不列收益承诺 |
| 直接动态T / LoopCD | 排到fixed-T能力收益之后，独立状态与分布合同 |
| 先做分布式/卸载/超200K | 不进入当前单卡普通200K完成条件 |

### 14.2 可登记到现有台账的文字

以下是拟议增量，状态均为待执行；本文件不直接写入正式台账。

```text
M4 / H2c 后续（基线 Lab v3.0.256，engine 1f4237a2）：

- NX-00 NOT_RUN：冻结 B_R0 / B_H、补数据完整性与阶段/矩阵归因。
- NX-01 NOT_RUN：H-S + DFlash2 + 204800，在 tmax512/1024 复测容量与 TTFT。
- NX-02 NOT_RUN：中间 prefill 块跳过 final mixer/head；Q8 与 IQ 剩余 C0 按热点小试。
- NX-03 NOT_RUN：固定 k0..7、plain 回退、留出集轮成本策略。
- NX-04 NOT_RUN：已有 M4-C 在当前 H-S 的独立 C1 组合门。
- NX-05/06/07 DEFERRED：DP4A、专家分路、Graph/设备接受闭环；由新剖析触发。
- NX-10/11/12 DEFERRED：PLE、BF16 PLE、其他 proposal 支线；保留明确触发条件。

M5 / Q4-18：
- NX-08 NOT_RUN：同会话已提交前缀、pending anchor、完整状态身份与失败恢复。

M6 / Q4-16：
- NX-09 NOT_RUN：最终质量/性能/服务/收敛四表，刷新 XB-01 和任务能力证据。

普通里程碑完成后：
- NX-13 NOT_RUN：LQ-R03 同 base 同量化 T1/T2/T3 能力与成本。
- NX-14 DEFERRED：Loop+DFlash2 当前未兼容，R03有用后接通。
- NX-15 DEFERRED：LoopCD/动态T/通用非零LoRA，独立目标与状态合同。
```

### 14.3 配置切换的边界

**研究配置采用**与**默认服务切换**分开判定。H3 足以支持既有授权范围内的 H-S 研究；默认部署需满足实际采用范围的任务、性能、服务合同。

最终配置至少固化：

- 资产与数值配方、代码/二进制；
- tmax/capacity、draft/k策略、graph key；
- PLE/cache预算、环境开关；
- 会话状态版本、prefix复用策略；
- 适用最大输入/输出、是否支持sampling/Loop；
- 正确性与质量回执、性能区间和已知限制。

默认切换应是显式配置变更，不能通过更新模型同名路径、悄悄变默认环境变量或复用旧 session 实现。本文交付执行方案，不声称执行了部署。

### 14.4 回滚动作

| 触发 | 动作 |
|---|---|
| token/state一致性失败 | 禁用新路径，回到冻结B_H；定位事务/算术/身份问题 |
| 新C1累计质量失败 | 回到上一个已验证数值配置；新profile保持实验状态 |
| 任务能力证据不足 | 保留研究档；不扩大默认采用范围 |
| 大tmax峰值/余量不满足 | 回退已验证tmax；保留更高档回执 |
| graph/cache身份错误 | 失效缓存/图；新建正确session，不复用不兼容状态 |
| 动态k不稳定 | 回到已验证固定k或plain |
| Loop无收益 | 固定普通模型主线；记录R03结论，停止后续投入 |
| 当前H-S不满足实际关键能力 | 保留/恢复R0参照或已验证部署配置，另立资产修正候选 |

回滚不删除失败证据，不重写历史门槛。同一代码回退但资产/状态身份不同仍需新建 session。

## 15. 立即执行清单与最终完成定义

### 15.1 控制机现在可以准备的工作

1. 将本方案映射到现有 H2c/M4/Q4-18/Q4-16/R03 条目，保留唯一正式状态来源。
2. 固定当前三份提交、资产 manifest、两条质量基线和实验输入。
3. 准备 NLL 完整性 wrapper 与 Q8/投机轮成本归因字段。
4. 逐项核对 memory ledger，给 tmax512/1024 预分配账；不以静态估计直接判 PASS。
5. 准备 NX-02 的中间块 head 小改动与对应状态覆盖。
6. CPU侧准备 Q4-18 边界 fixtures、任务pilot和正式保留集划分。

### 15.2 下一个 GPU 窗口按这个顺序

1. **先复现 B_H 并取得全成本剖析。**
2. **再测 200K+DFlash2 的 tmax512/1024，选择合理档。**
3. **验证中间块跳过 head，并对真实 Q8 热点做最多两轮 C0 小试。**
4. **用新轮成本做固定 k/plain 回退筛选。**
5. **安排 H-S+M4-C 正式 C1；其余路径由新证据决定进入或延期。**

不要在同一轮把 tmax、PLE、dense精度、IQ激活、动态k、Graph同时改变。结果需要能回答“收益来自哪一项”。

### 15.3 普通主线完成的定义

普通主线完成需同时满足：

- 最大204800目标配置、服务边界和资源余量已有直接验证；
- 当前累计数值质量与任务能力达到相应采用合同；
- 性能候选已按实际收益有限收敛；
- Q4-18 的状态复用、pending token、取消和恢复合同闭合；
- 与Inkling的比较同口径、结论限定到实际任务；
- 最终配置、回滚方式、证据和剩余事项可由另一位执行者复现。

达到这些条件后进入 R03。若 R03 证明 fixed-T 有价值，再投入 Loop+DFlash2 和动态策略；这样每一步都有前一阶段的事实支撑，不把后续工程建立在尚未证明的收益上。

## 16. 证据索引

### 16.1 项目一手证据

| 编号 | 来源 | 本文使用范围 |
|---|---|---|
| [S01] | Lab v3.0.256 `07_tasks.md` | 主线顺序、M4/H3/H2c、Loop状态、已有回执 |
| [S02] | `q4_h3_gate.sh` | H3真实阈值、运行配置、结束余量判定 |
| [S26] | H3 `verdict.txt` | H3结果数值与PASS |
| [S03] | H2c3 smoke `cmp.txt` | 最新plain/spec和prefill对照 |
| [S04] | `q4_h2c3_smoke.sh` | 输出数、tmax、资产、二进制和smoke范围 |
| [S05] | H2c kernel A/B `cmp.txt` | kernel均值和P/S累计时间 |
| [S06] | 引擎 `qwen4/session.rs` | 加载、workspace、head、状态、attach约束 |
| [S07] | 引擎 `qwen4/draft.rs` | 固定block、chance与proposal输出边界 |
| [S08] | 引擎 `api/qwen4engine.rs` | plain/sampling/spec、Host接受与emit/commit |
| [S09] | 引擎 `kernels-src/cu/gemv.cu` | IQ、Q8多列、MMA、激活量化与DP4A |
| [S10] | 引擎 `kernels/src/ops.rs` | QAct、dispatch和shared rows |
| [S11] | 引擎 `qwen4/loop_ref.rs` | 真实adapter与LoopCD/非零LoRA范围 |
| [S12] | 引擎 `qwen4/weights.rs` | 资产格式识别与加载契约 |
| [S13] | `q4_nll_compare.py` | NLL、bootstrap、item交集和完整性边界 |
| [S27] | 引擎 `qwen4/memory.rs` | session状态的实际字节公式 |
| [S28] | 引擎 `qwen4/plan.rs` | visits、独立状态槽、core和draft taps |
| [S22] | 既有量化迁移完整方案 | 业务非劣、任务集和默认采用边界；后续正式H3优先 |
| [S29] | Lab `08_runbooks.md` | 实验窗口与当前运行约束 |
| [S30] | Lab `AGENTS.md` | 状态枚举、正确性优先、有限尝试与资源约束 |
| [S31] | `q4_h2c_kab.sh` | 短P/S profile负载及采样范围 |

### 16.2 外部一手实现与资料

| 编号 | 来源 | 可以借鉴 / 不能直接继承 |
|---|---|---|
| [S14] | NInfer `ggml_bridge_vec.cuh` | IQ整数向量实现、复用/spill边界；不能直接继承目标数值 |
| [S15] | NInfer `q8_1_value.cuh` | 激活量化合同、BF16专用优化条件 |
| [S16] | NInfer `moe_experts_gguf.cu` | 按调用宽度和专家pair分路 |
| [S32] | NInfer `moe_experts.h` | ≤8 vector与宽调用前置的公开契约 |
| [S17] | NInfer `pdl_arch.cuh` | SM90+编译/运行条件 |
| [S18] | NVIDIA PDL官方文档 | PDL硬件和依赖条件，不作为4090收益 |
| [S19] | NInfer `ngram_table.cpp` | 有界缓存、读取与hint/demand边界 |
| [S20] | NInfer `ngram_draft_prefetch.cpp` | 候选前缀独立context与预取时机 |
| [S21] | NInfer `looped-qwen.md` 的Qwen4章节 | adapter、固定T、外部包装方式 |
| [S23] | RadixArk DFlash2模型卡 | 架构/块宽/selector/tap与外部评测条件 |
| [S24] | WaveCut PLE模型卡 | 外部PLE资产结构与格式 |
| [S25] | WaveCut UD-IQ4_XS模型卡 | 外部资产组成及MTP proposal head范围 |

GitHub 证据均锁定第2节的SHA；HF与NVIDIA页面是2026-12-08查阅的资料，未来资产下载仍须固定实际revision与文件hash。外部基准只用于提出候选，不直接迁移为本项目性能或质量结论。若后续直接移植代码，保留来源和适用许可信息，并将数值合同与SM89适配单独审查。

[S01]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[S02]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/q4_h3_gate.sh
[S03]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/results/h2c_20261208/h2c3_smoke/cmp.txt
[S04]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/q4_h2c3_smoke.sh
[S05]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/results/h2c_20261208/h2c_kab3/cmp.txt
[S06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/model/src/qwen4/session.rs
[S07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/model/src/qwen4/draft.rs
[S08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/api/src/qwen4engine.rs
[S09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/kernels-src/cu/gemv.cu
[S10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/kernels/src/ops.rs
[S11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/model/src/qwen4/loop_ref.rs
[S12]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/model/src/qwen4/weights.rs
[S13]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/q4_nll_compare.py
[S14]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/src/ops/linear/gguf/ggml_bridge_vec.cuh
[S15]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/src/ops/linear/gguf/q8_1_value.cuh
[S16]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/src/ops/moe_experts/moe_experts_gguf.cu
[S17]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/src/core/pdl_arch.cuh
[S18]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html
[S19]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/src/models/qwen4_exp/ngram_table.cpp
[S20]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/src/models/qwen4_exp/ngram_draft_prefetch.cpp
[S21]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/docs/looped-qwen.md
[S22]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md
[S23]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2
[S24]: https://huggingface.co/WaveCut/Qwen4-35B-A3B-ngram-table-NInfer-v3
[S25]: https://huggingface.co/WaveCut/Qwen4-35B-A3B-UD-IQ4_XS-NInfer-v3
[S26]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/results/h3_gate_20261208/verdict.txt
[S27]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/model/src/qwen4/memory.rs
[S28]: https://github.com/lkyprogramer/inkling-4090-engine/blob/1f4237a20ad439c011729cd3847366ac5e43e0b5/crates/model/src/qwen4/plan.rs
[S29]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md
[S30]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/AGENTS.md
[S31]: https://github.com/lkyprogramer/CodexGame/blob/86cd0799da273361ab9a79b6e85a8faba38ff4d0/docs/inkling-4090-lab-v3.0/tools/q4/q4_h2c_kab.sh
[S32]: https://github.com/iamwavecut/ninfer-all/blob/7ca9e879ab27ce3bc2067d202ec1e0bc444c4f18/include/ninfer/ops/moe_experts.h
