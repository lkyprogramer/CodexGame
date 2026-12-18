# Inkling 4090：KV 独立探索与改造优化方案

> **版本：1.0｜日期：2026-11-30（北京时间）｜性质：独立研究与实施计划。**\
> **供执行 Agent**：逐个实验包执行；可使用 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans`。执行前先读实验室最新 `AGENTS.md`、`STRATEGY.md` 和 `docs/07_tasks.md`，沿用已有运行器、验收合同及单卡窗口。本文不自动修改任何任务状态。\
> **本次完成的是资料核验、源码审计、规划比对与文档设计；新增代码、4090 实验、训练及部署均为 NOT_RUN。**

12 月 1 日的执行顺序与现场证据见[引擎优化评估](Inkling_4090_Engine_Optimization_Assessment_20261201.md)。另一份独立计划见[GR8 独立优化计划](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md)。

**目标**：在单张 RTX 4090、现有 Inkling 权重和 200K 工作范围内，减少重复 prefill、控制状态恢复成本，并为有条件的 KV 读取压缩、编辑复用和存储压缩建立可靠的实验基础。

**架构**：先在现有单 Session 上建立完整状态与提交边界合同，再实现精确追加和有限 checkpoint；近似后缀复用、KV Drop、稀疏目标注意力、跨遍共享分别保留独立语义与实验身份。各方向通过实测门槛后才组合。

**技术栈**：现有 Rust + CUDA / SM89、单 GPU worker、CUDA Graph、FP16 SWA + FP8 global KV、既有 DSpark / DFlash2 和 Lab v3。

**设计依据**：本文第 1–8 节构成设计说明，第 9–18 节给出具体实验合同，第 19–23 节给出执行、验收、预算与交接；与现行 SSOT 冲突时，以更近期的已核实任务合同为准。

## 全局约束

- 硬件为 RTX 4090 24GB、主机内存 64GB；本期固定 A1 / R=3，既有 200K 范围，不自行增加 256K / 512K / 1M 容量目标。
- 当前计划的 GPU 顺序为 **M1 有效筛选结束或有界结案 → T53 → T52 前置**。T59/T60 的 CPU 准备可并行，GPU 和真实 HTTP 实验申请独立空闲窗口，不抢占原队列。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [P2](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)
- T28、K14、K15、T47 等负结果保留；T29、T61 的条件门保留。新论文不自动改变任务状态。
- 精确复用、有限精度变化、语义近似、新权重训练分别验收，沿用 N0/N1/N2 与 T45/T50 合同。
- 目标模型、草稿、tokenizer、模板、采样、量化、循环数、二进制和轨迹均有明确身份；主线性能不能用历史不同身份的数值代替。
- 本方案只作独立探索。所有拟新增文件、接口、参数、命令均明确标注；不把设计草图描述为当前已有能力。

## 审阅重点

1. 输出已经送到客户端，但末 token 尚未写入 KV；或 speculative round 已提交超出 stop/length 的行。
2. token 前缀相同，但 SWA 历史已被覆盖，或者对应 conv/checkpoint 不存在。
3. target 可复用，但切入的另一草稿缺少历史；plain 期间草稿状态落后。
4. token 相同，但模型配置、位置、编辑历史或近似策略不同，导致缓存错误命中。
5. checkpoint 或压缩节约了逻辑 token，却增加显存峰值、复制开销，或未真正释放物理存储。

上述五项均在第 19 节测试矩阵中绑定实验包，不以“后面补边界测试”处理。

---

## 目录

1. [重新评估后的结论](#1-重新评估后的结论)
2. [核验基线与资料覆盖](#2-核验基线与资料覆盖)
3. [对上一轮建议的修正](#3-对上一轮建议的修正)
4. [当前引擎真正拥有哪些 KV 能力](#4-当前引擎真正拥有哪些-kv-能力)
5. [内存、位置与循环拓扑账本](#5-内存位置与循环拓扑账本)
6. [论文证据与迁移边界](#6-论文证据与迁移边界)
7. [与已有规划的去重和承接](#7-与已有规划的去重和承接)
8. [总体设计与状态合同](#8-总体设计与状态合同)
9. [KVX-00：基线、轨迹与收益上界](#9-kvx-00基线轨迹与收益上界)
10. [KVX-01/02：精确追加与 checkpoint](#10-kvx-0102精确追加与-checkpoint)
11. [KVX-03：推测解码的状态对齐](#11-kvx-03推测解码的状态对齐)
12. [KVX-04：与 pi-context 对接的成本模型](#12-kvx-04与-pi-context-对接的成本模型)
13. [KVX-05：T29 有限域编辑复用](#13-kvx-05t29-有限域编辑复用)
14. [KVX-06：全模型近似后缀复用与 KV Drop](#14-kvx-06全模型近似后缀复用与-kv-drop)
15. [KVX-07：承接 T61 / CompilerKV 的读取优化](#15-kvx-07承接-t61--compilerkv-的读取优化)
16. [KVX-08：跨遍状态、无损编码与 R4](#16-kvx-08跨遍状态无损编码与-r4)
17. [KVX-09：条件性存储回收和迁移](#17-kvx-09条件性存储回收和迁移)
18. [文件、接口与整体改动范围](#18-文件接口与整体改动范围)
19. [正确性、性能与任务验收](#19-正确性性能与任务验收)
20. [执行包、检查步骤与产物](#20-执行包检查步骤与产物)
21. [独立排期和预算](#21-独立排期和预算)
22. [组合实验、停止线与回退](#22-组合实验停止线与回退)
23. [可直接交给实施 Agent 的任务说明](#23-可直接交给实施-agent-的任务说明)
24. [参考资料与证据索引](#24-参考资料与证据索引)

## 1. 重新评估后的结论

**最值得先做的，是把既有“精确单会话追加”方向做成可测、可恢复的状态复用实验。** 当前服务每个请求重置 Session；跨轮历史重算因此有明确的代码入口。但收益大小仍取决于真实客户端是否反复发送相同 token 前缀、prefill 在任务中占多少时间，以及新增状态维护的成本。[E1](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/api/src/engine.rs) [P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)

这不是首次提出 prefix cache。最新 STRATEGY 已有相同方向；本方案补充的是状态边界、checkpoint 粒度、草稿兼容、分块数值合同和实验步骤。也不是建议现在建设完整多租户分页服务器：单会话追加可以先在现有连续 buffer 和串行 worker 上完成。

本轮研究分为三层：

| 层级             | 具体工作                                                 | 可启动范围                | 对原模型的影响                |
| -------------- | ---------------------------------------------------- | -------------------- | ---------------------- |
| 第一层：完整状态与精确复用  | 真实计量、无草稿 append、有限 checkpoint、草稿恢复                   | CPU 准备可独立开始；实机等待既定窗口 | 不主动丢弃历史或修改模型目标         |
| 第二层：有条件的 KV 优化 | T29 有限域复用、T61 读取选择、FP8 字节压缩                          | 先做只读证据和上界，达到现有条件门后实施 | 分别可能是精确、N1 或 N2，不能混称无损 |
| 第三层：改变推理语义或训练  | 全模型 suffix reuse、KV Drop、跨遍 KV Replay、SideQuest 策略训练 | 有实际负载和对照后再登记实验       | 必须有独立策略/权重身份及任务质量评估    |

**本期不承诺更大的原生上下文，也不承诺论文提速相乘。** 成功目标是同一组任务用更少重复计算完成，在明确的质量约束下减少总耗时和失败成本。

## 2. 核验基线与资料覆盖

### 2.1 本次固定的远端版本

| 对象                                       | 本次核验身份                                                                  | 用途                  |
| ---------------------------------------- | ----------------------------------------------------------------------- | ------------------- |
| `lkyprogramer/inkling-4090-engine` 默认分支  | `22aaababb46fd1619f4fefba6ba6746933f5f797`，提交时间 2026-11-30 13:29:08 UTC | 本文源码状态和修改位置         |
| `lkyprogramer/CodexGame` 的 `4090-report` | `b5e8b9584195946478d72d2bdb660eeb707f6166`，Lab **v3.0.43**              | 当前 STRATEGY、任务状态和排期 |
| `lkyprogramer/pi-context` 默认分支           | `243bd0f0d58f15d404c09da4780421467a75c571`                              | 配置、fold 边界和评测口径     |

固定 SHA 可复核：[引擎](https://github.com/lkyprogramer/inkling-4090-engine/tree/22aaababb46fd1619f4fefba6ba6746933f5f797)、[实验室](https://github.com/lkyprogramer/CodexGame/tree/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0)、[pi-context](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/README.md)。

**远端源码、29 上的工作树、实际执行二进制是三种不同身份。** 最新 STRATEGY 记录过远端工作树修改和历史二进制哈希；本次没有连接 29 执行 GPU 实验，不能据此宣布现场运行的就是上述远端 HEAD。KVX-00 必须再次绑定实际二进制 SHA-256、模型 SHA 和测试时间。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)

### 2.2 对照过的已有文档

除当前 STRATEGY、`docs/07_tasks.md`、`docs/04_astral_fork.md` 外，读取并比对了以下五份已有文档的相关正文：

- `Inkling_4090_Final_Research_Plan_20261130.md`
- `Inkling_4090_Architecture_Research_Directions_20261130.md`
- `Inkling_4090_Gemini_KV_Supplement_20261128.md`
- `11_inkling4090_new_optimization_plan_20261127.md`
- `Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md`

这些材料已经涉及 CompilerKV、无损 KV 编码、per-pass XOR/熵探测、有限域编辑复用和恢复状态。本文对**这些已列版本**完成承接比对，不声称已经遍历全部历史聊天、全部本地实验或未公开分支。旧量化稿的远历史 KV4、256Ki/512Ki/1Mi 扩容内容，不覆盖当前 200K 范围约束。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [P2](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)

### 2.3 证据标签

- **代码事实**：固定 SHA 中直接可读的实现。
- **仓库记录**：既有实验、计划或判定，属于其原始身份；本次未复跑。
- **论文结果**：作者特定模型、硬件与工作负载的测量。
- **工程推导**：由源码或明示假设计算出的预算/上界。
- **待验证假设**：本方案提出的候选，默认 NOT_RUN。

文中阈值若来自当前 SSOT，会明确注明；其余为本方案建议的筛选线，实施时需与当时的 SSOT 对齐。

## 3. 对上一轮建议的修正

| 上一轮容易产生的理解                  | 本轮修正                                              | 对实施的影响                           |
| --------------------------- | ------------------------------------------------- | -------------------------------- |
| 要先新增 Prefix Cache 研究        | 最新 STRATEGY 已有精确单会话追加                             | 细化既有方向，不重复建 T 任务                 |
| 沿 K18 → K13 → K14 → T47 推进  | 最新队列以 M1 → T53 → T52 为主；K14/K15/T47 已有 NO_BENEFIT | 不按旧聊天重排 GPU                      |
| 后缀相同就能精确复用                  | NVIDIA/CLM 都明确属于近似                                | 必须有精确重算对照和独立语义身份                 |
| Inkling 可以照搬 RoPE 修复        | 当前 target 没有 RoPE，使用相对位置项和 Q/R 长度缩放               | 重定位需重新设计，不能移植旋转 kernel 就结束       |
| SWA 只保留 1024 行，所以约 160 MiB  | 默认 ring 是 1024 + 2048 = 3072 行，40 槽预留 **480 MiB** | 区分物理 ring 容量与 checkpoint 所需的活跃历史 |
| FP8 global 恰好每 token 16 KiB | 加每 head 的 FP32 scales 后是 **16.5 KiB/token**       | 量化/压缩/迁移预算必须含 scales             |
| sparse top-k 就能释放等比例 VRAM   | RoCoKV 原系统保留完整 KV；减少访问不等于减少分配                     | 容量收益和读取收益分别测                     |
| KV Replay 可以直接给现有权重共享三遍状态   | 原论文强调训练与推理的共享拓扑匹配                                 | 直接共享进入 R4/N2 研究，不能当精确优化          |
| 语义删除会立即降低显存占用               | Session 按 capacity 预分配；mem/VMM 也不代表已接入生产 KV 回收    | 第一阶段只宣称有效长度/计算下降，真实释放要另验         |
| pi-context 的历史节省率就是本引擎收益    | 旧评测使用不同模型与服务指标；observe 在 native compact 时也可能附证据索引 | 以实际渲染 token 和本引擎请求级计数重新测         |

依据：[源码](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/api/src/engine.rs) [E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E3](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels/src/inkling.rs) [E4](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/inkling.cu)、[当前规划](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [P2](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)、[NVIDIA](https://arxiv.org/html/2611.34147v1)、[CLM](https://arxiv.org/html/2609.37725v1)、[KV Replay](https://arxiv.org/html/2611.19446v1)、[pi-context](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/docs/CONFIGURATION.md) [C2](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/eval/local/README.md)。

## 4. 当前引擎真正拥有哪些 KV 能力

### 4.1 已有实现及真实缺口

| 能力                  | 当前事实                                        | 本方案处理                     |
| ------------------- | ------------------------------------------- | ------------------------- |
| 请求间复用               | `run_job()` 对每个非空有效请求先 `s.reset()`          | 增加受条件约束的复用决策；不是简单删 reset  |
| 增量前向                | `Session::prefill()` 从当前 `pos` 继续处理 token   | 可作为 append 核心；当前空切片会报错    |
| reset               | 清零所有 short-conv 状态并将 host pos 归零；旧 KV 在后续覆盖 | 失败回退继续使用；不能把旧 KV 残留视为可用缓存 |
| SWA                 | 每 slot 独立 F16 ring，按绝对位置取模                  | 保留，补历史覆盖范围证明              |
| Global KV8          | e4m3 数据 + 每 row/head 独立 FP32 scale          | 保留，不重复实现 FP8              |
| 多行 verify           | 已有多行共享读取、专用 kernel 和图捕获                     | 承接 K18/K20，不重新标为新发明       |
| 推测状态                | 每个 Spec 有自己的上下文、特征、验证历史、图和策略                | 必须与 target 分别记录有效性        |
| `kvcache` / `sched` | 独立 crate 仍为 placeholder                     | 不以 crate 名称推断已有分页或连续批处理   |
| GPU 内存底座            | 有 slab/arena/VMM；未构成 Session 的 KV 生命周期管理    | 只有需要物理回收时才接入              |
| KV 只读探针             | `probe_report` 在 KV8 session 下拒绝 KV 读取      | T61 进入 FP8 前需扩展，并建立解码验证   |

源码定位：[请求执行](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/api/src/engine.rs)、[Session/prefill](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs)、[Spec](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)、[探针](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling/probe.rs)、[内存底座](https://github.com/lkyprogramer/inkling-4090-engine/tree/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/mem/src)。

### 4.2 三种“plain”必须分开

当前 `speculative:false` 只绕过 decode 的推测分支；如果启动时仍加载了草稿，`prefill()` 仍会提取特征并更新活动草稿上下文。随后 plain `step()` 使用 `SpecIo::none()`，不继续更新草稿历史。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E5](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)

因此至少设三个对照：

1. 真正 `--no-draft` 的服务：精确追加 v0 的基线。
2. 加载草稿但请求关闭推测：观察驻留及 prefill 的额外成本。
3. 加载并启用草稿：完整推测路径。

不能拿第 2 项当“完全无草稿”后得出草稿只影响 decode 的结论，也不能在一次 plain 生成后直接认为 draft 与 target 仍在同一状态。

### 4.3 当前缺少的是完整状态管理

精确缓存对象至少包括：有效 token 前缀、每个逻辑 slot 的 K/V 和 scales、SWA 有效历史、short-conv、host/device 位置，以及继续推测所需的草稿上下文和末 token 特征。CUDA Graph 另外持有缓冲区地址与布局假设。

跨遍 `msgs`、attention residual bank 等 scratch 必须逐项判断生命周期。它们参与单次 forward，并不因此都成为需要长期保存的对话状态；盲目备份全部 Scratch 会造成无意义的大额复制。Snapshot 首版只保存经源码审计确认跨 token 存活的部分。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E5](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)

## 5. 内存、位置与循环拓扑账本

### 5.1 R3 的 slot、visit、物理层不是同一编号

24 个物理层：0–5 prelude、6–17 core、18–23 coda。三遍 core 使总访问数为 48。全局注意力在物理层 5、11、17、23；其中 11、17 被访问三次，形成 8 个 global slot，另有 40 个 SWA slot。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [P4](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md)

| 执行阶段       | 物理层   | 内存 slot | 执行 visit |
| ---------- | ----- | ------- | -------- |
| Prelude    | 0–5   | 0–5     | 0–5      |
| Core，第 1 遍 | 6–17  | 6–17    | 6–17     |
| Core，第 2 遍 | 6–17  | 24–35   | 18–29    |
| Core，第 3 遍 | 6–17  | 36–47   | 30–41    |
| Coda       | 18–23 | 18–23   | 42–47    |

全局槽对应：`(physical, pass, slot, visit)` = `(5,null,5,5)`、`(11,0,11,11)`、`(17,0,17,17)`、`(11,1,29,23)`、`(17,1,35,29)`、`(11,2,41,35)`、`(17,2,47,41)`、`(23,null,23,47)`。表中的“第 1/2/3 遍”是自然语言序号；持久字段 `pass` 沿用实验室/代码的 **0/1/2**，非循环区域明确记为 null，不能误占 pass=0。

所有探针、压缩表和策略应同时保存四种字段。DSpark taps 取执行 visit，不能误按存储 slot 取特征。跨遍“复用候选位置表”也不等于“复用另一遍的 KV 值”。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E5](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)

### 5.2 目标 KV 的精确静态预算

当前配置 `H_kv=8`、`D_head=128`。对 R3 的 8 个 global slot：

[\
B\_{16}=8\times2\times8\times128\times2=32768;\text{B/token}\
]

[\
B\_{8}=8\times2\times(8\times128+8\times4)=16896;\text{B/token}\
]

FP8 式子后半项是每个 K/V row 的 8 个 FP32 scales。当前布局用 `DeviceBuffer<u16>` 容纳 packed 内容，Rust 元素类型不等于该 slot 的数值精度。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E3](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels/src/inkling.rs)

|         逻辑 token 数 |     Global F16 | Global KV8，含 scales |
| -----------------: | -------------: | ------------------: |
|              8,192 |      0.250 GiB |           0.129 GiB |
|             32,768 |      1.000 GiB |           0.516 GiB |
|             65,536 |      2.000 GiB |           1.031 GiB |
|            122,880 |      3.750 GiB |           1.934 GiB |
|            131,072 |      4.000 GiB |           2.063 GiB |
|            204,800 |      6.250 GiB |           3.223 GiB |
| 205,824，KV8 代码容量上限 | 6.281 GiB，算术参照 |           3.239 GiB |

以上是预算推导，不代表对应 F16 配置可运行。F16 上限仍受 `MAX_CONTEXT` 和显存约束；`205824` 包含留给输出的空间，不等于可输入 205824 token 后继续任意生成。

默认 SWA：

[\
R\_{swa}=\operatorname{roundup}\_{64}(1024+\max(2048,QITEM_ROWS))=3072\
]

[\
M\_{swa}=40\times3072\times2\times8\times128\times2=480;\text{MiB}\
]

ring 要能容纳最早 query 的窗口和本次批量写入，不能为节省内存直接改为 1024 行。checkpoint 在一个已结算边界只需保留最多最近 1024 个逻辑位置时，SWA 活跃历史上界约 **160 MiB**；这是与当前前向状态契约相配套的恢复设计预算，不等于能把运行 ring 缩小。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs)

全部 target short-conv 为：

[\
48\times3\times(2\times1024+2\times2304)\times4\
\=3.65625;\text{MiB}\
]

一个最小 target checkpoint 的新增数据，因而可能是约 `160 + 3.656 MiB + logits/metadata`，而不是只保存一个几 MiB 的 conv 数组。若全部有效 global 前缀仍在原 buffer，可用身份和有效区间引用；切换为另一独立会话时，不能只保留这个轻量 checkpoint。

### 5.3 草稿占用不能遗漏

DSpark 持久 KV 含随上下文增长的 global 层；DFlash2 的窗口型 KV 则有不同增长方式。其配置从实际 checkpoint 读取，不能一律按 target 的 16.5 KiB/token 计算。每个 Spec 还拥有四组 target features、conv history、logits、scratch、权重与图。[E5](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)

按当前 DSpark 配置估算，200K 附近其 KV 本身约 816 MiB；DFlash2 若为 5 层、8 KV heads、window=2048，则 KV 约 40 MiB，但这些值**不是草稿总显存**。默认 `tmax=2048` 的四组 features 单独就约 72 MiB/Spec。双草稿同时驻留时这些资源相加，不是取较大者。

历史单草稿长文峰值已接近设备容量，不能由“两个草稿分别跑通 200K”推出“两个同时加载仍能跑通”。本轮所有增加 snapshot、索引、临时 gather 或压缩 buffer 的方案，都要重新测峰值。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [E5](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)

### 5.4 target 的位置语义

global attention 的长度项：

[\
\tau(p)=1+\alpha\log\bigl(\max((p+1)/\text{floor},1)\bigr)\
]

当前实现将它施加在 **Q 与 R**，不是直接乘入持久 K/V；相对位置项使用 `dist=query_pos-key_pos`，在 extent 内读取学习到的 bias。SWA 还按距离判断窗口。当前 target 路径没有 RoPE。[E4](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/inkling.cu)

因此：

- 保留原位置、只改变物理存储，需要显式区分 logical position 与 storage row。
- 压紧重编号会改变 Q/R 长度项、相对距离和 SWA mask。
- K/V 没有直接乘绝对位置因子，**并不能**证明它们可在任意编辑后无损平移；其来源 hidden state 和 conv 已受原历史影响。
- 当前 dense kernel 的循环索引兼作逻辑位置，随后才 `% rows`。直接把稀疏存储下标当逻辑位置，会算错位置项和可见性。

这些是后续任何索引、KV Drop、suffix relocation 必须首先写明的语义。

## 6. 论文证据与迁移边界

下表是原始资料核验摘要。最后一列是针对本项目的工程判断，论文均未替本项目完成 4090 验证。

| 资料与版本                                                                                                                                 | 可确认的方法和限制                                                                                                | 本方案如何采用                                                  |
| ------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| **Letting Models Manage Their Own Context: Where We Stand**，2611.34147v1，2026-11-25 [R1](https://arxiv.org/html/2611.34147v1)         | NOOA 让模型选择折叠区间；Qwen3.6-27B/32K/SGLang 的 suffix 原型减少每请求 prefill 计算最高约 15%。作者明确：近似、单开放模型，未测端到端延迟/成本        | 采用“实际编辑 → 缓存失效 → 修复成本”的计量；不把 15% 当本机承诺                   |
| **RoCoKV**，2611.25433v1，2026-11-19 [R2](https://arxiv.org/html/2611.25433v1)                                                          | 按上步输出熵和近期 Key 冗余选择读取位置，三阶段扫描/选择/注意力。vLLM 路径保留完整 KV；对子集精确计算不等于 full attention 等价                          | 承接 T61 的只读 oracle、跨遍候选位置复用与整轮上界；不重开 T28                  |
| **Architectures and KV Replay for Depth-Recurrent Language Models**，2611.19446v1，2026-11-14 [R3](https://arxiv.org/html/2611.19446v1) | 按 writer/reader 拓扑跨迭代共享，训练时需匹配；仅推理改拓扑会严重退化                                                               | 为 R4 提供训练/推理身份边界；不直接合并既有 R3 KV                           |
| **Context Language Models**，2609.37725v1，2026-09-29 [R4](https://arxiv.org/html/2609.37725v1)                                         | 上下文可编辑，SCR 保留旧历史产生的 KV；hybrid 线性状态也可被原样保留，因此是近似。附录指出 request 边界 checkpoint 过粗会降低前缀命中                     | 优先研究完整状态 checkpoint 粒度；全模型 SCR 另设近似合同                    |
| **Cache Engineering for Agents / AKV**，2610.28577v1，2026-10-20 [R5](https://arxiv.org/html/2610.28577v1)                              | drop/repos 操作历史决定状态，同一最终 token 序列未必有相同 KV；恢复须重演该语义                                                       | 借鉴 revision、操作日志和恢复身份；drop 不冒充文本删除后的精确重算                 |
| **SideQuest**，2602.22603v2，2026-02-27 [R6](https://arxiv.org/html/2602.22603v2)                                                       | 训练辅助分支选择 tool-response 清理；管理 token 不进入主任务。研究包含模型适配，峰值资源和吞吐有并发因素                                          | 后置到真实失败/回取需求明确之后；先保留独立策略决策记录，不安排并发双模型常驻                  |
| **CompilerKV**，2602.08686v4，2026-11-04 [R7](https://arxiv.org/html/2602.08686v4)                                                      | 离线拟合 head/risk 表，prefill 后一次筛选；512/32768=1.56%仅是输入 KV，生成 KV 继续增长。系统实验关闭 radix、chunked prefill、CUDA Graph | 承接已有 LoopCompilerKV 研究；校准/在线选择/生成增长分别计费，不能叠乘 2.45×       |
| **LoomKV**，2611.32954v1，2026-11-24 [R8](https://arxiv.org/html/2611.32954v1)                                                          | 字节无损编码；FP8 原文存储比约 0.85–0.87。tier 恢复与 pool 自定义 attention 的数值合同不同，系统收益受容量断崖驱动                              | 先测现有 FP8 bytes/scales 的净压缩率；暂不引入完整 LMCache 或 GPU pool 后端 |

### 6.1 三条重要的推导

**论文减少的对象不同。** Prefix/SCR 主要减少重新计算；RoCoKV 主要减少精算读取；CompilerKV 改变保留集合；Replay 改变循环状态拓扑；LoomKV 改变字节表示。它们不是一个可以直接相乘的“压缩率”。

**质量合同也不同。** 字节恢复相同、相同子集上的 attention 精确、目标分布相同、任务得分没有测出差异，是四种不同结论。特别是 suffix/drop 保留的后续状态可能仍携带已移除历史的信息；它们不是“彻底忘记”操作。

**实现条件不能由论文标题推断。** RoCoKV 的完整方法官方代码与许可，本次未核实到可直接移植版本；KV Replay、SideQuest、LoomKV 的方法专属实现也不能当作现成依赖。CompilerKV 官方仓库尚未打包论文全部 serving 集成。实施前以确切 commit、文件级许可和可重现运行验证。[R2](https://arxiv.org/html/2611.25433v1) [R3](https://arxiv.org/html/2611.19446v1) [R6](https://arxiv.org/html/2602.22603v2) [R7](https://arxiv.org/html/2602.08686v4) [R8](https://arxiv.org/html/2611.32954v1)

CLM 根仓库采用 CC BY-NC 4.0；AKV 与 NOOA 根仓库为 Apache-2.0。本文以方法和独立设计为主；如直接复用代码，应核对实际来源文件，不能把论文许可证当作代码许可证。[R9](https://github.com/facebookresearch/context-language-models/blob/main/LICENSE) [R10](https://github.com/thu-nics/AKV/blob/main/LICENSE) [R11](https://github.com/NVIDIA-NeMo/labs-OO-Agents/blob/main/LICENSE)

## 7. 与已有规划的去重和承接

### 7.1 当前 SSOT 的状态

| 既有项                          | v3.0.43 状态/边界                                            | 本文的处理                                |
| ---------------------------- | -------------------------------------------------------- | ------------------------------------ |
| T44 global FP8、200K、SWA ring | 已有代码及既有验证                                                | 作为冻结基线                               |
| K18 多行 verify                | 第 1/2 步已合入，第 4 步测量后收尾；未采纳分支不等于全部完成                       | 使用当前最好路径，不把再次多行共享写成新任务               |
| K20/K21/K22/K23              | T53 后的注意力、SWA、prefill、图间隙候选                              | KV 上界与它们共用 T53 数据；避免同批改 kernel 和状态管理 |
| K14、K15、T47                  | NO_BENEFIT                                               | 保留停止状态                               |
| T28                          | 远端 64-token 块稀疏 NO_BENEFIT                               | 不以 token selector 为名重复同一负实验          |
| T29                          | DEFERRED；缺编辑类负载；仅首个 global 前 `g≤5` 个 SWA 层，guard=`1032g` | KVX-05 细化该有限域，不把全模型 SCR 塞进 T29       |
| T53                          | NOT_RUN；当前二进制重测                                          | 所有性能排序的前置                            |
| T59                          | NOT_RUN；协议、模板、SSE、预算、取消及真实 HTTP                          | 缓存实验的请求正确性前置                         |
| T60                          | NOT_RUN；依赖 T59，真实轨迹与任务闭环                                 | 缓存机会、编辑分布和采用结论的前置                    |
| T61                          | DEFERRED；T53/T60 决定；整轮乐观收益不足 3% 等条件停止                    | KVX-07 仅细化既有合同                       |
| R4                           | NOT_RUN；≤8K 三臂跨遍 KV 语义实验，conv 按遍独立                       | KVX-08 引用它，不另开重复 Replay 路线           |
| T54/T55/T57                  | 已有采样、草稿门控和草稿端改造计划                                        | KVX-03 与它们对齐状态，避免重复写另一套策略器           |
| 历史量化/存储专题                    | 已有 XOR/熵分析、无损压缩、迁移等候选                                    | KVX-08/09 补实际预算和启动门，不宣称新发现           |

依据：[当前任务台账](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)、[内核台账](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md)、[STRATEGY](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)。状态描述仅适用于固定版本；执行当天需读取更新。

### 7.2 本文编号如何使用

`KVX-00…09` 是本文件内部的实验包编号，**不是对远端台账新增十个任务**。每包结果应附到对应 T/R/K 项或 STRATEGY 条目；若执行时已经存在相同实现，先比较接口与证据，直接复用。

本轮独立增量集中在：

1. 用明确的 consumed/emitted/draft 边界定义“可复用”。
2. 把 checkpoint 完整性、存储粒度和分块数值对照写成可执行测试。
3. 分离 target hit 与 draft hit，覆盖自动草稿切换。
4. 用本机 request-level 时间与实际 token 计数衡量折叠成本。
5. 将 T29 有限域复用、全模型近似 SCR、KV Drop 三类不同语义分开。

## 8. 总体设计与状态合同

### 8.1 三种可选实施方式

| 方式                          | 好处                                        | 代价                                                       | 本方案判断           |
| --------------------------- | ----------------------------------------- | -------------------------------------------------------- | --------------- |
| A：原地单会话精确追加 + 少量 checkpoint | 可沿用现有连续 buffers、graph 和串行 worker，定位收益来源清楚 | 不能直接提供任意分支、多会话共享或分页回收                                    | **首选**，最贴合当前服务  |
| B：先完成 radix/paged KV/多会话调度  | 后续服务能力完整                                  | 一开始跨 API、allocator、kernel、scheduler，验证面大；24GB 下同时活跃会话也受限 | 真实排队与容量证据出现后再考虑 |
| C：直接启用 SCR/KV Drop/跨遍共享     | 可能更快看到较大 token/状态减少                       | 同时改变多个语义，容易把错误状态当成压缩收益                                   | 只作有条件的独立 N2 实验  |

本方案选择 A 作为最小研究路径；B、C 的进入条件在后文明确。这是工程建议，并不代表已经在主线实施。

Rendering mermaid...

### 8.2 统一术语

| 字段                    | 定义                               | 不应混淆的对象           |
| --------------------- | -------------------------------- | ----------------- |
| `prompt_len`          | 当前实际发送给 target 的 token 数         | 客户端字符数、原始历史总长度    |
| `target_consumed_len` | target 在一条已知 token 前缀上完成并提交状态的长度 | 已向用户发出的 token 数   |
| `written_high_water`  | 本轮可能写入过的最高行范围                    | 全部有效可读前缀          |
| `emitted_output_len`  | 本请求实际交付的输出 token 数               | 已被 target 消费的输出数  |
| `draft_valid_len`     | 指定 draft 身份下可证明有效的上下文长度          | target 的长度        |
| `checkpoint_pos`      | 恢复后下一次要消费 token 的绝对位置            | 下一输出 token 的索引    |
| `revision`            | 同一会话内成功提交的状态版本                   | tokenizer 版本或模型版本 |
| `operation_digest`    | 编辑、drop、position 等操作历史的摘要        | 仅最终 token 序列的摘要   |
| `allocation_epoch`    | 当前 buffer/graph 地址布局的一代          | 普通 token 追加次数     |

### 8.3 分开维护三类身份

**Target KV 身份**包括模型/权重与量化产物、R 和 slot 映射、每 slot KV 格式/scale 布局、位置规则、token IDs 及其渲染来源、影响前向算术的开关、capacity/tmax/ring 布局兼容性。

**Draft 身份**另含 draft checkpoint、类型、配置、taps、上下文有效范围和 round 重建条件。target 命中并不推导 draft 命中。

**采样状态**含 temperature、top-p、seed 及确定性位置约定。对于完全相同的已知 token 前缀，seed 改变不必使 target KV 本身失效；但不得直接沿用旧 seed 已采出的 `next`。需要相同边界的 logits 重新采样，或恢复前一合格边界后重算末 token。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs)

初版可对未知或不支持的配置变化保守 miss，保持最小验证面；后续放宽必须依据上述三个身份的语义，而不是随意增加命中。

### 8.4 必须满足的十二条不变量

1. 所有命中都在可信会话范围内成立；v0 由受信 runner 显式绑定 `cache_scope_id`，只管理一个 resident 会话条目，scope 缺失或切换时 cold。
2. 复用长度不得超过实际已消费且状态完整的 token 前缀。
3. 最长共同 token 前缀不等于可恢复边界；只从存在完整状态的边界继续。
4. 每个 global slot 的有效行及 scale 同步有效。
5. 每个 SWA slot 保存逻辑位置范围和环形映射；被覆盖的位置不会因改 pos 自动恢复。
6. 所有 48 个 slot 的四处 conv 状态对应同一个 consumed 边界。
7. 末 token 的“预测、提交、交付”分开记账。
8. 未提交 speculative 行不可参与后续 attention；输出中途停止后不得猜测可用状态。
9. 草稿缺历史、plain/spec 切换或跨 `alt_from` 时走明确 miss/重建路径。
10. graph/rollback table 的捕获地址必须属于当前 allocation epoch；换 buffer 后重建引用。
11. 近似状态带 policy/operation 身份，不能写入精确缓存命名空间。
12. 在 reset、append、restore 或分支重算首次可能写 active buffers **之前**，先将条目从 `Valid` 转为 `Mutating`，撤销命中资格；状态、账本和 GPU 同步均成功后才发布新 revision。任何失败都不能继续使用半更新状态。

### 8.5 状态与物理内存解耦，但首版不重写 allocator

首版以 host 元数据描述有效性，数据留在已有连续 buffer 中。`CacheEntry` 引用相应 epoch、token 前缀和安全边界；是否可命中由检查器决定。它不是一棵 radix tree，也不是 KV page manager。

如后续需要页映射，再将 `logical position → physical row/block` 抽成单独视图。完整状态 checkpoint 的间距不能与 KV block 大小绑定：若每 16 token 保存 3.65625 MiB conv，仅 conv 就摊销 **234 KiB/token**，已经远大于 global KV；加上 SWA 副本更不可行。这是预算推导，不是可接受的设计默认值。

## 9. KVX-00：基线、轨迹与收益上界

**承接：T53/T59/T60。状态：实施与实验 NOT_RUN。产物：同身份轨迹、请求级账本及是否值得实现的判定。**

### 9.1 先回答三个问题

1. 实际客户端每轮提交的 token IDs 与上一轮已消费轨迹，有多少是连续相同前缀？
2. 可复用前缀对应多少 prefill 秒数？模板、reasoning stripping、证据索引和 fold 各破坏多少？
3. 扣除检查、snapshot、restore、draft 重建后，整任务最多能减少多少时间？

CPU 先做 token-level replay 分析；不能仅比较消息文本。tokenizer、聊天模板和工具 schema 的改变，都可能使很长的历史从较早位置开始分叉。

### 9.2 拟新增的请求级记录

以下为设计字段，当前接口未必已提供：

```json
{
  "schema_version": 1,
  "run_id": "example-only",
  "request_id": "example-only",
  "session_id": "example-only",
  "engine_commit": "22aaababb46fd1619f4fefba6ba6746933f5f797",
  "binary_sha256": "record-at-run-time",
  "cache_semantics": "exact_prefix",
  "revision_before": 0,
  "revision_after": 1,
  "prompt_tokens": 0,
  "common_prefix_tokens": 0,
  "reused_target_tokens": 0,
  "reused_draft_tokens": 0,
  "prefill_new_tokens": 0,
  "prefill_repair_tokens": 0,
  "target_consumed_len": 0,
  "emitted_output_tokens": 0,
  "verified_rows": 0,
  "discarded_rows": 0,
  "lookup_ms": 0,
  "snapshot_ms": 0,
  "restore_ms": 0,
  "draft_rebuild_ms": 0,
  "prefill_ms": 0,
  "decode_ms": 0,
  "queue_ms": 0,
  "client_ttft_ms": 0,
  "peak_allocated_bytes": 0,
  "peak_device_used_bytes": 0,
  "cache_miss_reason": "cold_start",
  "finish_reason": "example-only"
}
```

实际记录需加模型、草稿、tokenizer、模板、容量、tmax、采样和输入/输出文件身份。原始内容按现有实验室规则保存；共享报告使用可复查的摘要和统计。

计数定义：`prefill_new_tokens` 是当前目标上下文中首次计算的 token；`prefill_repair_tokens` 是为恢复、改写或复用边界而再次计算的 token。两项都来自实际前向调用，不从 `prompt_tokens - cacheRead` 反推。fallback、失败重试也记录真实重复执行量。

### 9.3 时间上界与启动门

对冻结轨迹，设重复 prefill 在完整任务关键路径占比为 `s`，理想消除比例为 `r`：

[\
S\_{task}^{upper}=\frac{1}{1-sr}\
]

这只是在其余行为不变下的上界。实际判断使用：

[\
\Delta T = T\_{cold}-(T\_{lookup}+T\_{restore}+T\_{new_prefill}+T\_{repair}+T\_{draft_rebuild}+T\_{snapshot}+T\_{other})\
]

不能只用 prefill token 数乘固定速率；长文 attention、chunk 形状、草稿 ingest 和图构建会改变每 token 成本。以真实位置和长度桶测得的时间估算。

建议先用三组轨迹：只追加的多轮工具、发生历史折叠的长任务、长输入短输出的负对照。每组区分无草稿和已加载草稿；首次记录 baseline 两次以估计噪声。

**停止线**：若实际客户端几乎不产生可恢复前缀，或理想收益已小于测量噪声，就先修模板/轨迹或结束该负载的实现投入。存在匹配 token 但缺完整状态时，记录为 `state_boundary_miss`，不能算缓存命中。

## 10. KVX-01/02：精确追加与 checkpoint

### 10.1 KVX-01：先实现真正无草稿的原地追加

**范围：单 resident 会话、无草稿加载、固定 target 配置、原地连续 buffers。** 这一步通过后，再测试“已加载草稿但请求 plain”和正常 speculative。两者不可混为同一个 plain baseline：当前 prefill 在草稿已加载时还可能维护草稿上下文。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs)

首版需要的工作主要在 Rust 状态管理，不需要新 CUDA attention 算术 kernel：

1. 保存当前已提交 target token 序列及其完整状态身份；以服务已有身份边界确定 cache namespace，不凭任意客户端字符串跨主体共享。
2. 收到请求后，先完成 tokenization/template，再比较实际 token IDs。
3. 仅当当前已消费序列完整等于新 prompt 的前缀，且该状态仍可用时，选择 `Append(from=target_consumed_len)`。
4. 进入 `Mutating`，对新 prompt 的真实后缀调用现有增量 prefill，沿用现有 chunk 和 stream 同步流程。
5. 正常生成；每次更新同时记录 consumed、emitted、pending 及写入范围。
6. 仅在已知安全边界发布新 revision。取消或错误无法证明边界时，首版保守失效，下次 cold。

**纯追加不复制 KV，也不为每轮默认做 snapshot。** 保存 token ledger 与元数据的成本应与大块显存复制分开记录。退出请求时不 reset，并不等于实现完成：必须把当前无条件 reset 改为“已验证命中则继续，其他情况保持 reset/cold”，并保留一键关闭路径。[E1](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/api/src/engine.rs)

**会话范围的首版来源**：本次源码核验没有确认公共请求已提供可靠的稳定 session scope。v0 离线实验由受信 runner 显式绑定 `cache_scope_id`，同一条录制会话才可沿用；scope 缺失、切换或无法验证时 cold。真实 HTTP 在 T59 确定可靠来源前保持 cold，不从 prompt 内容、连接复用或任意客户端字符串推断会话。客户端字符串不能提升跨主体共享权限；若将来需要新增请求元数据，先经 T59 的协议合同验证，不为此扩建认证系统。

### 10.2 末输出 token 的处理

假设某次结束时 target 已消费 `P` 个 token，最后返回的 token 是 `x`。`x` 通常尚未消费，因此缓存只证明 `[0,P)` 的状态。

- 若下一请求的真实 token 后缀为 `x + assistant结束符 + tool/user内容`，本次 prefill 才消费这个 `x`。
- 若客户端裁掉、改写或重新编码了 `x`，不能为了“补齐上一轮”自行插回。
- 若新请求与已消费前缀不一致，即使聊天文本看起来相同，也按实际匹配边界决策。
- `stop`、`length` 不必然破坏 plain 状态；关键是 ledger 是否准确。v0 对取消保守 miss 是缩小验证面的策略，不宣称所有取消都损坏了 KV。

记录 `pending_token` 时必须同时记录其来源 revision、采样参数和输出位置；它是可核对的候选信息，不是可以自动注入下轮 prompt 的内容。

### 10.3 完整 prompt 命中与空 suffix

当前 `prefill([])` 不成立，不能直接把空数组传进去。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) 有两种合格处理方式：

| 处理方式                  | 前提                                  | 行为                       |
| --------------------- | ----------------------------------- | ------------------------ |
| 使用有效边界 logits         | logits 正好对应当前完整 consumed 前缀，来源和行号明确 | 按本请求采样参数重新 argmax/sample |
| 恢复更早 checkpoint 后重算尾部 | 存在该边界的完整状态                          | 重算真实尾 token，获得新边界 logits |

首版若尚无上述入口，完整命中可 cold；不得只将 `pos` 减一重跑末 token，因为 conv 和 SWA 仍属于原边界。

采样接口必须写清以下约定：长度为 `P` 的边界 logits 由输入位置 `P−1` 产生，下一输出位置是 `P`。现有 CUDA sampler 使用 `pos + off + row + 1` 构造采样位置；不能将 device pos 设为 `P` 后再以零 offset 采样，造成偏一位。还必须沿用 **先 argmax，再 sample** 的流程：temperature=0 时 sample 会直接返回，单独调用它可能留下旧的随机 `next`。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E4](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/inkling.cu)

plain 边界可以在验证后使用 `s.logits`。spec 的 verify 路径可能写 `sp.logits_all` 并提前返回，普通 `s.logits` 仍是旧 prefill 内容；spec 完整命中必须选最后已提交的正确行，不能选择最后 verified 行。该部分留在 KVX-03 验收。

### 10.4 必须可解释的 miss

建议至少区分：`no_resident_entry`、`namespace_mismatch`、`target_identity_mismatch`、`token_prefix_mismatch`、`state_boundary_miss`、`unsupported_full_hit`、`draft_history_missing`、`unsafe_finish_boundary`、`stale_allocation_epoch`、`capacity_limit`、`previous_mutation_failed`。

这些是拟新增原因码，不是当前 API 已有字段。miss 统计用于定位机会和错误，不为了提高命中率放宽状态条件。v0 不支持的情况应回到原 cold 路径，不能带着不确定状态继续执行。

### 10.5 KVX-02：只增加少量高价值 checkpoint

仅有末尾 resident 状态时，历史中间分叉无法靠 LCP 长度直接回退。KVX-02 的首个目标是保存**最近一个已验证的 prompt 边界**，支持从这里重放分叉或被客户端删除的生成尾段；后续才按实际命中增加少量边界。

checkpoint 内容合同如下：

| 类别      | 必须包含或可证明的条件                                               |
| ------- | --------------------------------------------------------- |
| 全局 KV   | 各 slot 的 `[0,p)` 仍在原 buffer、未被其他分支覆盖；或具有完整独立副本            |
| SWA KV  | 所有 40 个 SWA slot 的有效最近窗口、绝对位置标签和原 ring 写入映射               |
| 卷积状态    | 所有 48 个 slot 的完整 conv，属于同一 consumed 边界                    |
| 边界输出    | 若支持 full hit，保存有效 logits 或可重建它的状态，不只保存 `next`             |
| 身份与生命周期 | target 身份、namespace、revision、allocation epoch、内容依赖范围及祖先分支 |
| 草稿      | KVX-02 无草稿阶段不包含；接入时必须另有 draft 完整性证明                       |

**global 留在原地的 checkpoint 不是独立会话快照。** 例如先保存 `p₁<p₂`，再恢复 `p₁` 并写入不同分支，会破坏旧 `p₂` 引用的 `[p₁,p₂)`。即使地址和 allocation epoch 没变，旧 `p₂` 也必须失效。首版可直接撤销所有依赖被覆盖区间的后继 checkpoint，以换取清楚的生命周期。

### 10.6 SWA、conv 和复制预算

标准配置下，安全 token 边界的最近 1024 行 SWA 数据最多约 160 MiB，conv 为 3.65625 MiB，合计约 **163.65625 MiB/边界**，另加 logits、位置元数据及对齐。完整 3072 行 SWA ring 是 480 MiB，不能将两种快照预算混用。前者只在“已提交安全边界、没有未解决的 speculative 写入、后续只读相应窗口”的合同下成立。

实现时先验证每个 slot 的有效逻辑范围，再分一到两段有界 memcpy 保存 ring；恢复写回原物理索引，不能把最近窗口一律写到 ring 起点。初版不必引入 pack/scatter 算术 kernel。缺少可安全复制的 helper 时，可以增加小型复制封装，但不扩展成通用 page allocator。

首个正确性原型可以在小上下文使用 full-ring snapshot，作为容易检查的对照；采用前必须切换到合格的有效窗口保存，并实测峰值。200K 高显存场景不得自动额外分配多个快照，分配预算不足时记录 miss 或关闭该能力。

checkpoint 选择以净成本为准：

[\
p^\*=\arg\min\_{p\in{0,\text{可恢复边界}}}\
\bigl[T\_{restore}(p)+T\_{prefill}(p\rightarrow P)+T\_{draft_repair}(p)+T\_{maintenance}(p)\bigr]\
]

`p=0` 代表 cold。最长可恢复前缀不一定最便宜；snapshot 的创建成本也要按后续实际复用次数摊销。没有复用的快照是成本，不能从结果中删掉。

### 10.7 数值合同：保存完整与冷路径等价分开验证

这里有两个不同问题：

1. **保存/恢复是否逐字节保持同一状态。** 采用相同前缀执行历史、相同 suffix 调用划分时，检查 KV、scale、conv、位置和最终结果；这是 N0 保存恢复合同。
2. **复用历史与重新批量 prefill 是否达到既有数值标准。** 上轮用 `step(ntok=1)` 产生的生成 token，下轮 cold 可能走批量 prefill；前缀本身的计算划分也不同。只对齐新 suffix 的 chunk，不能证明整段 bitwise 一致。

因此需要一个“相同调用划分”的冷参考，覆盖整个已复用前缀；再与普通完整 cold 路径按现有 N1/T45/T50 合同比较。若业务要求对普通 cold 逐位一致，就必须从可证明相同的 canonical checkpoint 重放所有非规范尾段，并把这部分成本算进去。不能在看到偏差后临时放宽容差，也不能把 chunk 产生的数值差异当成后缀语义近似。

## 11. KVX-03：推测解码的状态对齐

**承接现有 speculative 正确性、T21/T25、T45/T50 和 T54/T55/T57。** 本包只处理状态生命周期，不另写一套自适应 k 或 drafter 成本控制器。

### 11.1 为什么不能直接把 reset 删掉

当前请求 reset 隐含保证了 target、当前 draft 和自动切入的 draft 都从已知初始状态建立历史。保留 target 后，这个保证消失：

- prefill 可能只对当前激活 draft 写上下文；另一个 draft 并没有同样历史。
- plain decode 用不写 draft 的路径时，target 继续前进而 draft 落后。
- `alt_from` 按总位置触发切换，新 draft 可能跨轮首次激活；源码已有中途切换缺历史的提示。
- DSpark 的全局上下文依赖 target 的历史特征；最后一个 token 的 taps 和 target KV 不足以重建整段历史。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E3](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels/src/inkling.rs)

因此必须分别回答 `target_hit` 和 `draft_hit`，并显式计量 `draft_rebuild_ms`。不能把“重新跑一轮 draft block”描述为完成了历史恢复。

### 11.2 渐进接入顺序

| 阶段 | 固定条件                             | 通过条件                                        |
| -- | -------------------------------- | ------------------------------------------- |
| S0 | 真正无草稿                            | KVX-01/02 正确性与收益明确                          |
| S1 | 单一固定 DSpark，先固定已验收 k             | draft 上下文、target taps、anchor、位置及 round 启动完整 |
| S2 | 单一固定 DFlash2                     | 按其真实上下文窗口和内部结构独立验收，不能照搬 DSpark 假设           |
| S3 | 已加载草稿但 plain 请求，以及 plain/spec 切换 | 缺历史严格 miss，或有已验证重建路径与完整成本                   |
| S4 | 原有 adaptive k / gate / alt draft | 使用现有策略；验证跨阈值、回退、采样和状态身份                     |

这不是新性能排序。S1/S2 可按实际部署中草稿的使用频率对调，但一次只增加一种状态机制。

DSpark 的每 block 重置 scratch 与长期 context KV 是不同对象；不能为了“完整”复制所有临时 buffer。应先列出跨 block 真正活跃的状态，再决定 snapshot 范围。`sp.feats` 主要服务当前 prefill chunk/verify，也不能冒充整段长期特征存储。

### 11.3 round 提交与可见输出

设本轮 anchor 在 `n`，接受 `j` 个 draft。现有 accept 会提交相应 target 行，返回接受的 draft token 和最后的 correction/bonus；最后一个返回 token 通常尚未被 target 消费。`spec_next` 返回前还可能完成下一轮 draft 准备。[E2](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs) [E8](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/dspark.cu)

API 若在返回列表中途遇到 EOS、长度预算或取消，可能只向客户端交付一个子前缀，而 GPU 已写入/提交更多内容。不能用 `emitted_output_len` 直接设置 target pos；也不能保留多出来的未公开 token 并假设下一请求会包含它们。

首版策略：

1. 只在证明 ledger、target 和 draft 均落在同一可见兼容边界时复用。
2. 遇到 round 中途停止且无法证明兼容，撤销 resident 命中资格，下轮 cold。
3. 如现有 PR/任务已经实现受控提交或精确 rollback，复用其接口和测试，不平行新增第二套提交逻辑。
4. 后续可评估“恢复 round 前安全状态，再重放实际已交付前缀”；复制与重放都计入成本。不能以单纯 `pos -= n` 代替。

### 11.4 draft 缺历史的合法处理

| 方案                  | 需要的证据                        | 首版取舍                    |
| ------------------- | ---------------------------- | ----------------------- |
| 完整 draft checkpoint | 上下文 KV、位置和启动条件全部对应 target 边界 | 有则复用                    |
| 保存必要历史 target 特征后重建 | 特征范围和精度充分；显存/主存及重建成本可接受      | 单独预算，不能假定免费             |
| 重新执行必要 target 历史    | 能重新获得全部 draft 所需特征           | 正确但可能失去 prefix 收益，实测决定  |
| 本请求改用 plain target  | target 状态仍正确，策略允许且有独立性能身份    | 可作为显式候选，不能悄悄改变 baseline |
| 原 cold 路径           | 所有条件不满足                      | 默认保守路径                  |

不在首版支持“跨草稿类型转换已有 KV”。若 alt 切换导致冷启动，应把阈值前后实际命中率列入结果，避免平均数掩盖这个断点。

### 11.5 CUDA Graph 和异常路径

内容恢复到原 buffer 一般可保持图地址；换 buffer、改变布局或生命周期会使捕获地址与 rollback 指针表失效，必须更换 allocation epoch 并重建。检查 host 元数据通过后，仍需在 GPU 完成相关写入/复制并同步成功后发布 revision。

现有 stream 依赖已经修过实际问题，首版延续同步路径。未经独立证明，不把异步 copy/compute overlap 混进同一改动。普通参数不兼容可 cold；严重 CUDA 错误后不能假装 active Session 安全，按既有引擎错误恢复合同处理。

## 12. KVX-04：与 pi-context 对接的成本模型

### 12.1 当前事实与不可直接迁移的数值

本次核验的 pi-context 为 6.1.0，Pi 0.85.1、配置 schema 6；默认 observe，balanced 默认关闭。其有限试验给过 fresh-input 明显下降，但 warm 和长任务结果并不稳定，尚未证明非劣；相关 Qwen/llamacpp 结果不能替代 Inkling 实测。[C0](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/README.md) [C1](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/docs/CONFIGURATION.md)

observe 也不是可以忽略的绝对空操作：normal applyContext 与 native compact 的行为不同，后者可能附加证据索引；工具 schema、首次保留消息、信任范围及缓存失效规则都应随轨迹记录。`cacheRead` 与实际 prefill 计数的口径不能凭名字等同。[C1](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/docs/CONFIGURATION.md) [C2](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/eval/local/README.md)

### 12.2 先做冻结轨迹矩阵，不修改配置

| 上下文策略                | 当前 cold 引擎 | 精确 append/checkpoint 引擎 | 主要回答              |
| -------------------- | ---------- | ----------------------- | ----------------- |
| 客户端原生历史              | 基线 A       | 候选 A                    | 引擎层精确复用的独立收益      |
| 现有 observe           | 基线 B       | 候选 B                    | 观察/证据路径是否破坏前缀及多少  |
| 已明确允许的 balanced 试验配置 | 基线 C       | 候选 C                    | 折叠收益是否抵消复用损失与重建成本 |

先在离线录制的真实 prompt 序列上比较，再通过 T59 后做真实 HTTP，最后才做闭环任务。不得用“固定输出轨迹”证明真实任务质量；固定轨迹只隔离引擎成本。

不在本轮修改用户 profile、全局或项目配置，也不为提高结果临时调整既有折叠参数。未来 profile 变更应有独立 trial 身份、固定配置及回退文件。

### 12.3 折叠判断使用总成本

对一次 fold，估计：

[\
G\_{fold}=\sum\_{r\in future}\bigl(T\_{before,r}-T\_{after,r}\bigr)\
-T\_{summary}-T\_{repair}-T\_{retrieval}-T\_{management}\
]

其中 `T_after` 使用折叠后实际 cache hit、位置和长度，而不是简单按删除 token 比例外推。summary 若调用另一个模型，时间与费用分开记；后续召回原文、失败重试和额外工具调用也计入。

可增加两个**只打分、不执行**的影子决策器：

- `checkpoint-aware fold score`：折叠边界是否接近已有可恢复状态，节约多少 repair。
- `reuse-aware fold score`：预计未来重复次数下，折叠减少的 attention/prefill 是否足以抵消本次精确前缀损失。

名称只是研究标签。现有“冷路径对齐折叠”等诊断不应被误写成已有生产能力。先记录预测与实际误差，再决定是否修改调度策略。

### 12.4 上下文语义与引擎缓存语义分开验收

精确缓存比较的是**同一个实际 prompt**的 cold 与 reuse。折叠策略比较的是原历史与折叠历史的任务结果。近似 suffix reuse 则比较**同一个折叠后 prompt**的 exact 与 approximate。三组对照不能合并，否则无法判断退化来自摘要丢信息还是引擎状态不一致。

初期使用已有请求/trace 扩展元数据即可，不新增一整套 context REST 操作面。将来真要支持 drop/restore，应先定义请求版本、操作顺序、幂等性、失败原子性和 operation digest，再决定公开接口。

## 13. KVX-05：T29 有限域编辑复用

### 13.1 保留现有 DEFERRED 与范围

T29 只有在 T60 找到真实编辑/插入/删除负载，并显示有可复用的长后缀时才启动。合同限定在**第一个 global 之前最多 `g≤5` 个 SWA 层**，使用现有保守 guard `1032g`；到切面后，global 及后续 core/coda 正常重算。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [P2](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)

这里的精确性来自有限依赖域及完整边界恢复，不来自“全部 attention 都是 SWA”。第一个 global 开始，早期改写可以影响整个后续轨迹，不能将前五层结论扩展到 48 次执行访问。

### 13.2 分两步验证有限域

**CPU 依赖账本**：列清每一层的 conv、SWA、skip/bank、归一化和切面输出依赖，标出编辑区间及 guard 传播。先确认源码中的实际依赖都在保守范围内；不要仅凭 attention window=1024 推导 guard。

**小规模 GPU 验证**：在同一模型、同一精度和同一位置规则下，对插入、删除、替换分别比较完整重算与有限域重算；检查 guard 外可复用区域以及切面处所有活跃张量。切面合同里的 F32 frontier 必须覆盖后续计算实际读取的接口：若除了主 hidden 还需要 bank、残差或其他状态，必须一并记录，不能只留一个向量就宣布切面完整。

### 13.3 明确收益上限

即使只看执行访问，最多省首个 global 前五次处理，后续 43 次仍执行；真实时间占比还取决于各层算术和形状，不能直接把 `5/48` 当成实测节省。

一个 dim=2304 的 F32 token 向量就是 9216 B，即 9 KiB/token。保存 50,000 token 的单个 frontier 已约 439.45 MiB；若有多路活跃接口，预算继续增加。frontier 的复制、生命周期和回收必须与减少的重算一起核算。

满足任一条件即停止该负载实验：

- guard 已覆盖几乎全部待复用 suffix。
- frontier 保存/恢复成本超过减少的前五层计算。
- 真正编辑频率太低，缓存维护无法摊销。
- 无法证明切面依赖完整，或者出现超出既有数值合同的漂移。

本包结果只回填 T29。全模型近似 suffix reuse 属于下一包，不使用 T29 的“精确”标签。

## 14. KVX-06：全模型近似后缀复用与 KV Drop

**性质：N2 独立研究，默认关闭，初次实验 ≤8K、plain、无草稿。** 不把这一方向作为 KVX-01 上线的前置；也不将论文中的位置修正写成 Inkling 上的等价性证明。

### 14.1 先固定比较对象

令原历史为 `A+B+C`，编辑后为 `A+B′+C`。exact reference 是在编辑后历史上正常计算的状态。旧 `C` 的深层 KV、conv 和 SWA 已经受旧 `B` 影响；修改位置不能消除这种依赖。目标没有 RoPE，且 Q/R 长度温度、相对距离偏置和 SWA 边界依赖位置，所以不能直接移植 RoPE rotation。[E4](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/inkling.cu) [R1](https://arxiv.org/html/2611.34147v1) [R4](https://arxiv.org/html/2609.37725v1)

首轮设置以下对照：

| 实验臂       | 行为                                   | 证明范围                      |
| --------- | ------------------------------------ | ------------------------- |
| E0        | 编辑后 prompt 完整 cold                   | 正确目标参考                    |
| E1        | 仅复用精确 A，完整重算 B′+C                    | 精确复用基线与成本                 |
| E2-shadow | 在 E0 的单个受控 slot/边界，替换映射后的旧 KV；其余状态精确 | 定位旧 KV 的局部及下游影响，不宣称完整复用提速 |
| E3-live   | 按明确定义的近似状态拼接和真实尾部重算执行                | 评估完整近似算法，须先通过合同审阅         |

E2-shadow 必须一次只改变一个 slot 或一个确定区间；之后继续执行后续网络，测最终 logits 和任务代理指标。只测局部 attention 输出差不能等同最终 KL。

### 14.2 E3 的最小状态合同

在实现前，必须给出下列每一项的确定规则：

1. 选择 `C=C_reuse+C_tail`。在任何 active-buffer 写入前，冻结旧 `C_reuse` 所需 K/V、FP8 scales、SWA 源窗口及结束处 conv 边界；源数据必须独立保存，或有可证明不会被覆盖的存储和复制顺序。随后恢复精确 A，再计算新的 B′。
2. 首轮只使用**紧凑新位置**，为所有复用 slot 组装 `A+B′+C_reuse` 的 KV 可见范围。源/目的区间可能重叠，不能把普通 DtoD memcpy 当 memmove；暂存副本保留到组装和 GPU 同步成功。
3. conv 采用旧 `C_reuse` 结束处的状态，是明确的近似来源；SWA 最近窗口按已组装序列及位置重新建立，不能遗留旧 ring 地址指向。
4. 从该近似边界计算实际 prompt 中的 `C_tail`，得到合法的当前边界 logits。不能补造 token，也不能使用旧完整历史的 logits 充当新 prompt 结果。
5. 若没有合格的旧边界 checkpoint、没有可重算的真实尾 token、位置映射超出容量或任一 slot 缺数据，本实验样本 fallback E1，不猜测缺失状态。
6. 整个候选带 `approx_policy_id + operation_digest + source_revision`；不得回写 exact resident entry。

这一定义可执行，但仍然近似：重算尾部只逐步更新局部状态，不能保证删除的旧影响从深层 global KV 中消失。`C_tail` 长度增加后的改善需要实测；它不是恢复精确性的证明。首轮只选两个尾部长度，例如 128 与 1024，再根据误差是否有下降趋势决定是否扩大网格，避免同时扫大量参数。

为简化最初实现，可在小上下文离线保留必要完整状态副本；其内存和复制成本必须报告。§10 允许 global 留在 active buffer 的轻量 checkpoint，单独不足以保护这里的旧 C 源数据。原型若靠独立副本才可执行，不能直接外推到 200K。

保留旧位置的分支后置。缩短编辑会留下空洞，扩大 B′还可能与 C 的原位置冲突；需要严格递增的 logical-position map、空洞 mask、独立的 token count/下一 query 位置、按绝对距离定义的 SWA 窗口和相应 kernel 读取路径。在这些条件没有完成前，一律不启用；不能用现有 dense 索引直接读取空洞中的旧 B。

### 14.3 KV Drop 是操作语义，不是普通文本删除

从当前可见 attention 集合里移除一段 KV，并不会让已经生成的后续状态忘掉该段信息。先计算 `A+B+C` 再 drop B，与从一开始只计算 `A+C` 是不同模型轨迹。[R5](https://arxiv.org/html/2610.28577v1)

因此分别定义：

- `ExactPrefix`：对正常 dense 模型历史做精确复用。
- `OperationReplay`：严格重放同样的 append/drop/restore 及其时点，保持该操作语义。
- `EditedApprox`：试图用旧状态近似新的普通文本历史。

“对操作历史精确”不等于“对删除后文本的冷重算精确”。即使最终 token IDs 相同，不同 drop 时点也必须有不同缓存身份。

第一阶段只修改可见性并保留数据，便于回放和误差归因；不要同步引入物理释放、SSD 迁移和多会话调度。逻辑位置有空洞时必须显式映射；不能默认当前连续 `j → j % rows` 访问路径能处理它。位置保留也不自动允许越过现有绝对位置/容量边界。

### 14.4 负载、质量和停止条件

从真实编辑轨迹抽取：重复工具日志折叠、代码版本替换、需要回查被折叠数字的任务、跨段引用、最近状态依赖旧条件的任务。强制保留会暴露错误的样本，不能只选择摘要容易的对话。

对 E3 同时报告：冷参考偏差、生成分歧、任务成功率、被删信息回查成功率、修复/检索调用、总耗时、峰值显存和 fallback 占比。若尾部重算成本耗尽收益，或错误集中于关键数字/约束，即使平均 token 指标好看也结案。

死循环或反复工具调用的恢复优先使用明确的重新构造 prompt + exact 重算；不要默认拿潜在陈旧的近似状态继续循环。SideQuest 的训练策略与零样本工具暴露分开登记，本文不启动 LoRA/QAT 训练。[R6](https://arxiv.org/html/2602.22603v2)

## 15. KVX-07：承接 T61 / CompilerKV 的读取优化

### 15.1 启动门与首轮保护范围

继续保持 T61 为 DEFERRED。只有 T53/T60 证明长生成中 global attention 是可改善的热点，且整轮乐观收益至少达到现有 3% 条件门，才进入只读采样；无留出集信号也停止。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [P2](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)

沿用当前合同：第一轮只考虑当前回答中、最近窗口之外的生成推理 token；**完整输入，包括工具返回，以及 sink、最近 1024 token、当前行全部保留**。只操作 8 个 global slot，SWA 不变。输入长、输出短的场景，能筛的 token 本来就少，不能引用 32K 输入保留 512 的论文比例。

设输入长度 `I`、已生成长度 `G`、必须保护的生成近窗 `W`，最乐观的 token 读取减少比例不超过：

[\
r\_{eligible}\leq\frac{\max(0,G-W)}{I+G}\
]

例如 `I=131072, G=16384, W=1024`，即使丢掉全部合格远端生成 token，该比例也仅约 10.42%；再乘 global attention 在整轮中的占比，并扣除评分、扫描和选择成本，才是总时间上界。这个算例不是质量可接受的稀疏率建议。

### 15.2 先验证观测工具

当前 `Session::probe` 在 KV8 模式直接拒绝 KV 观测；即使关闭 validate，report 为计算 attention mass 仍需要正确解码 K。不能靠一个布尔开关绕过后就声称拿到了有效 FP8 oracle。[E6](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling/probe.rs)

步骤如下：

1. 先用受支持的 F16 小上下文验证 probe 的逻辑位置、slot/visit、mask 和三个共享 Q heads。
2. 如需 KV8 probe，增加真实 packed FP8 和 per-head scales 解码，并与现有前向结果交叉验证。
3. 将探针采样成本与被测前向分开记录，避免把高开销 instrumentation 留在性能路径。
4. probe 尚未支持的布局直接报告 `UNSUPPORTED`，不生成可误解的“零误差”结果。

### 15.3 比较方法与公平预算

保留既有五臂：固定预算、滞后熵、近期 Key 冗余、两者结合、打乱信号负对照。按**相同平均合格远端读取预算**比较，并额外报告包括完整保护区在内的总读取量。

三个 Q heads 共享一个 KV head：仅看平均保留质量可能遮住最差 head。若策略先各自 top-k 再并集，报告并集后的真实预算；若用共同排序，报告最差 head 的 lost mass 和输出误差。不同实现不能一边按并集计收益、一边按单 head 的 k 计成本。

物理层 11/17 的前后遍可以研究“沿用候选位置索引”，但本遍 Q、K、V 和权重仍由本遍计算。这不是 R4 的 KV 值共享，也不是不执行后续 core。

### 15.4 熵信号与 speculative 的因果性

temperature=0 的实际采样分布为确定性，不能把它的熵直接用作有区分度的风险信号。可以研究原始 logits 在固定分析温度下的熵，但必须记录这是另一个统计量，并计算 softmax/reduction 的真实开销。

在多行 verify 的同一次 forward 内，不能提前拿到前一行经过本候选注意力后产生的最终 target 熵来决定后一行预算。第一阶段限定 plain。若以后扩到 spec，可在绝对位置段内冻结预算，必要时拆分跨段 verify，并仅用已提交行更新熵状态；不能按 round 长度悄悄改策略。候选 plain 是候选 spec 的语义对照，不再以原 dense plain 充当完全相同目标。

若只在 drafter 内做近似读取、target verify 保持 dense，理论上有机会保持原目标分布；仍须沿用 T45/T50 检查采样/接受实现，且草稿质量下降可能吞掉速度收益。不能仅凭“只改草稿”免除实测。

### 15.5 从局部误差走到最终任务

一次局部 probe 的 attention lost mass 或输出相对误差，不等于最终 logits KL。合格过程为：

1. 固定单个 slot/位置作干预，其他计算保持参考路径。
2. 完成该 token 剩余所有网络访问，计算最终 logits、KL/argmax flip 等既有指标。
3. 再做多 token 自回归和留出任务，报告误差累积与生成长度变化。
4. 最后测包含 full-K 扫描、score、top-k、gather、索引和 kernel launch 的整轮时间。

若策略仍需每步扫描完整 K，读取 V 减少并不等于 K/V 总流量同比减少。先测索引开销，再考虑融合；不把内核重写当成挽救无信号策略的默认下一步。

### 15.6 CompilerKV 的可用部分

可借鉴离线拟合“哪些 head/visit 更敏感”，但 Inkling 的 48 次访问和共享物理权重需要分别记录，不能从其他模型直接复制 head 表。校准集与留出集按任务分开，避免同一任务的相邻 token 泄漏到两边。

离线校准 GPU 小时、采样数据生成、在线选择和新增 generation KV 成本分别计量。第一轮优先只读离线表，先证明它优于固定预算和打乱表；没有证据就停止，不安排完整编译/serving 平台移植。T28 的负结果仍有效，CompilerKV 论文不自动重启原 64-token 远端块实验。[R7](https://arxiv.org/html/2602.08686v4) [P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)

## 16. KVX-08：跨遍状态、无损编码与 R4

### 16.1 首先研究可恢复的真实字节

本包的低风险入口是已有 loop codec 方向的 CPU 分析：对实际保存的各 `(physical, pass, slot, head, K/V, precision)` 数据，比较独立编码与跨遍差分编码。没有真实 tensor dump 时先等有界采样，不用高斯随机数组的压缩率替代结果。[P4](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md)

至少比较：raw bytes、通用无损基线、按 head 的字节/位平面编码、前一遍 XOR delta、第一遍 base 加后续 delta。FP8 的 values 与 FP32 scales 都属于原始状态；不只压 value 后忽略 scale、索引、codebook 和对齐。

XOR 是位级可逆变换，不等于 float 差值量化。无损方案必须在解码后逐字节恢复原始 values/scales/元数据，再经相同 consumer 验证。若顺便换 attention kernel 或归约顺序，数值合同单独转入相应 N1 验证。

报告净存储比：

[\
r\_{net}=\frac{B\_{payload}+B\_{scales}+B\_{index}+B\_{codebook}+B\_{padding}+B\_{required\ workspace}}{B\_{original\ resident}}\
]

不能只给离线文件压缩率。workspace 若不是按对象常驻，应另给真实峰值和并发复用条件，不以重复摊销美化数字。

### 16.2 对当前 FP8 的实际期待

LoomKV 原文 FP8 存储比约 0.85–0.87。[R8](https://arxiv.org/html/2611.32954v1) 将 0.85 仅作预算示例：200Ki global KV 含 scales 约 3.223 GiB，即使整个对象达到这一比例，毛节省也只有约 0.483 GiB；该算法对实际 scales 的表现仍需测。缓冲、codebook、临时解码与 snapshot 很容易吃掉这部分余量。

因此先回答“当前 KV8 字节还有多少净冗余”和“真正需要的是驻留、传输还是磁盘归档”，再选择 consumer。传输压缩和 GPU 上直接压缩读取，是两条不同工程路径：前者恢复原布局，后者更改每步读取及图/索引依赖。

### 16.3 三类跨遍关系不能互相代替

| 类别                  | 是否保留三遍原状态      | 目标语义                      | 归属                |
| ------------------- | -------------- | ------------------------- | ----------------- |
| 跨遍候选位置索引复用          | 保留，当前遍使用当前值    | 可能近似选择，但不替换 KV provenance | T61 / KVX-07      |
| 跨遍无损 codec          | 保留，只改变可逆字节表示   | 原张量可逐位恢复                  | KVX-08 的 codec 部分 |
| writer/reader KV 共享 | 不再独立保留/生成所有遍的值 | 改变模型计算图与状态来源              | R4 或另行训练研究        |

权重相同不是状态相同的证明。Replay 论文中训练拓扑与推理拓扑不匹配会明显退化，不能将其作为现有权重安全共享 KV 的依据。[R3](https://arxiv.org/html/2611.19446v1)

### 16.4 R4 保持原三臂合同

只复述已有方案，不替它变更参数或启动实验：[P4](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md)

- **A**：原始 per-pass 状态。
- **B**：core global 的远历史由最后一遍保存；早期遍保留局部 `W∈{1,8,16}`。要求 `W` 不小于在途行数，包含当前 self，边界 `cut=pos−W+1`；conv 按遍独立，初期 decode-only。
- **C**：后续 core global 读取第一遍 KV，包括当前 self，并跳过对应 K/V projection/conv；SWA 仍 per-pass。

实验长度保持 ≤8K，目标是暴露语义差异和质量，不是一开始追 200K 容量。若后来确有训练预算，再登记 writer/reader 拓扑匹配训练；本文不改变权重、不降低 R、不把 R4 视作精确缓存优化。

### 16.5 避免夸大容量上限

R3 中有六个循环 core global slot，加上两个非循环 global slot。假设未来某个合格新模型能让每个 core global 的三遍合为一份，global slot 总量是 **8→4**，即 global 部分减半；不是全部 KV、全部显存或整个推理时间变成三分之一。

历史有损 KV4、按 visit 混精度、扩大到 256K/512K/1M 的路线继续不做。若研究“一个 FP8 base + 两个 4-bit residual”，必须明确它是有损新表示且依赖残差范围/scale；它不属于本包无损 codec，也不能绕开当前容量规划的排除项。

## 17. KVX-09：条件性存储回收和迁移

### 17.1 三个内存数必须同时报告

1. 逻辑活跃 KV/token bytes：当前模型可见状态。
2. allocator 已提交或已映射 bytes：引擎真正占有的设备内存。
3. 设备实际 used/峰值：包括 weights、draft、workspace、graphs、外部开销。

当前已有 arena/slab/VMM 基础，但逻辑 trim 不等于物理 unmap；VMM 释放并不是已接入的运行期 KV 页回收。预分配 capacity 不变时，删除 token 或减少读取并不会自动让显存下降。[E7](https://github.com/lkyprogramer/inkling-4090-engine/tree/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/mem/src)

精确追加的首要收益是少做计算，预期仍保留现有 allocation；不要把显存曲线不下降误判为缓存无效，也不要将逻辑删除量写成释放显存量。

### 17.2 什么时候才需要升级

以下至少一个条件有真实证据才进入实现：

- 两个以上会话反复交替，导致常驻单会话策略产生显著重算/排队损失。
- 当前合法工作范围受真实容量限制，压缩或迁移能使任务从不可运行变成可运行。
- 保存/恢复相较重新 prefill 有稳定净收益，且任务质量与时延目标允许。

两个 200Ki target global 状态仅 KV8 就约 6.445 GiB，还没有各会话 SWA/conv/draft、共享权重及 workspace。不能根据单会话刚好 fit 直接规划双会话同时常驻。

### 17.3 第一个迁移实验应有界

选择一个真实高价值 checkpoint 或一个闲置会话，在小上下文验证“保存到 host → 恢复同布局 → 继续执行”。记录 D2H、H2D、序列化、同步、page pinning、分配与失败回退。只有往返字节和后续状态正确，才扩大上下文。

历史约 8.1 GB/s 的 H2D 数值若仍适用，单独搬回 200Ki global KV8 的理想耗时已约 0.43s；它只是该历史带宽下的传输下界，不含 SWA、conv、draft、D2H、排队或解压，也不是当前实机预测。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)

判断恢复价值使用：

[\
T\_{saved\ prefill}>T\_{save\ amortized}+T\_{restore}+T\_{codec}+T\_{sync}+T\_{draft\ repair}\
]

首先使用容易验证的同步有界恢复。只有这条路径有净收益，才研究异步 copy/compute overlap，并用 CUDA event 明确建立生产者/消费者依赖；CPU 发出 copy 不等于 GPU 已可读。

### 17.4 暂不建设的部分

在上述证据前，不建设 RAM/SSD 多级池，不把全部 64GB 主机内存预留成 KV cache，不引入完整 radix/paged scheduler，不为此更换驱动或改设备功耗设置。已有 K16 的输入 embedding 迁移候选独立保留，不与本包合并为大型 offload 项目。

如条件成立，先给出 allocator/页布局/graph 生命周期的单独设计审查，再实施。LoomKV 的容量断崖收益可作为寻找负载的提示，不能替代单卡实际排队与恢复数据。

## 18. 文件、接口与整体改动范围

### 18.1 分阶段影响面

下列新增路径均为**建议路径，尚未创建**；执行前应检查仓库现有同名模块与测试约定，优先复用。

| 阶段                | 现有文件/拟新增文件                                                                                             | 主要改动                                            | 刻意保持的边界                |
| ----------------- | ------------------------------------------------------------------------------------------------------ | ----------------------------------------------- | ---------------------- |
| 计量                | `crates/api/src/engine.rs`；现有 CLI/bench/testing；Lab 拟增 `tools/kvx/`                                    | 请求身份、实际 token 和分段时间、miss/finish 账本              | 不改变推理结果和调度             |
| 无草稿 append        | `crates/api/src/engine.rs`；拟增 `crates/api/src/prefix_reuse.rs`                                         | CPU 决策器、单 resident 生命周期、cold/append 分流          | 无新 attention 算术 kernel |
| target checkpoint | `crates/model/src/inkling.rs`；拟增 `crates/model/src/inkling/cache_state.rs`                             | 完整 state descriptor、ring/conv 保存恢复、边界 logits 采样 | 原 buffer 地址与现有布局       |
| spec 对齐           | 上述模块及 `crates/model/src/dspark.rs`、`dflash2.rs` 的必要接口                                                  | draft 有效历史、round 边界、fallback/受控恢复               | 复用既有接受算法和策略器           |
| T29 / E3          | 模型局部 forward 接口、实验 harness；必要时 kernel 边界                                                               | 切面状态或近似拼接                                       | 独立开关、独立语义身份            |
| T61 / codec       | `crates/model/src/inkling/probe.rs`、`crates/kernels/src/inkling.rs`、`crates/kernels-src/cu/inkling.cu` | 正确探针、选择/编码原型、真实消费者成本                            | 通过条件门后才动性能路径           |
| 真正分页/迁移           | `crates/mem/`、`crates/gpu/`、`crates/kvcache/`；调度变化另议                                                   | 生命周期、预算、回收和恢复                                   | 仅 KVX-09 条件成立后立专项      |

`crates/sched`、`crates/kvcache` 当前的占位或底座不要求首版接入。先给单 Session 明确合同，比同时重写调度、allocator 和 attention 更容易量化、定位问题和回退。

### 18.2 拟议内部接口

以下是设计草图，不是可直接粘贴编译的完整 Rust 实现：

```rust
enum ReuseDecision {
    Cold { reason: MissReason },
    Append { from: TokenPosition },
    Restore { checkpoint: CheckpointId, from: TokenPosition },
    BoundaryLogits { revision: Revision },
}

enum CacheLifecycle {
    Invalid,
    Valid { revision: Revision },
    Mutating,
}

struct BoundaryLogitsIdentity {
    revision: Revision,
    producing_position: TokenPosition,
    next_output_position: TokenPosition,
    source: LogitsSource, // plain 或已提交 spec 行
}

// CPU 纯决策：不写 GPU buffer，不发布新状态。
fn plan_request(
    request: &RequestIdentity,
    prompt_tokens: &[TokenId],
    resident: &ResidentStateDescriptor,
) -> ReuseDecision;
```

模型侧另外提供受限 capture/restore、有效边界查询和边界重采样接口。API 层不直接操作任意 KV 指针；它只请求某个已验证的 state operation，并接收成功提交后的 descriptor。

初版使用显式 feature/config 开关，默认关闭；具体参数名在实现时与既有配置风格统一。`prefix_reuse`、`checkpoint_budget_bytes` 等仅是本文建议，不要写成当前可用 CLI。近似策略开关不得复用精确开关。

### 18.3 元数据与 CUDA Graph

身份中包含 buffer 布局与 epoch，checkpoint 还包含它依赖的内容区间。图通常依赖地址/shape，不应因普通 token 追加反复重建；修改 capacity/tmax 或替换缓冲区则不能只更新 host descriptor。

缓存策略函数可完全在 CPU 上测试；GPU state operation 必须在已有 worker 串行边界调用。CPU 预先判定可命中，不意味着异步工作已完成，更不意味着可以在多个请求间共享可变 active buffers。

### 18.4 整体改动重新定级

| 范围                    | 工程规模判断         | 主要难点                               |
| --------------------- | -------------- | ---------------------------------- |
| 仅观测 + 无草稿追加           | 小到中，集中在请求和状态账本 | 消费边界、完整命中、失效事务、真实计量                |
| 加有限 target checkpoint | 中              | SWA/conv 一致性、分支覆盖、复制峰值、数值分块        |
| 加全部 spec/alt/adaptive | 中到大            | 草稿历史、超出可见输出的提交、graph/rollback 生命周期 |
| T29 有限域复用             | 中型研究           | 完整切面依赖、frontier 容量与有限收益            |
| 全模型 suffix/drop 或目标稀疏 | 大型研究，不保证收益     | 改变语义、显式位置、质量与策略评估                  |
| GPU 压缩池/分页/多会话卸载      | 跨子系统改造         | 布局、消费者、allocator、调度和恢复共同变化         |
| KV Replay 拓扑训练        | 模型研究项目         | 训练数据/预算、权重身份和部署验证                  |

**重新评估后的关键变化是缩小第一阶段，而不是缩小研究覆盖。** 第一阶段只证明现在能省下的重复 prefill；后续每种更重方案都必须有自己的负载、上界、正确性合同和停止线。

## 19. 正确性、性能与任务验收

### 19.1 三类改动、四层证据

本文沿用已有研究稿的改动分类：N0 表示状态/表示逐位可逆，N1 表示同一数学目标下实现与舍入路径变化，N2 表示目标推理语义近似或模型变化。**这与 `05_validation.md` 中表示参考噪声底的 N0 不是同一个字段**；实验 manifest 使用 `change_class` 和 `reference_noise_id` 分开记录。[P6](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)

| 证据层   | 通过能说明什么                         | 不能替代什么         |
| ----- | ------------------------------- | -------------- |
| 状态/协议 | token、slot、conv、位置、结束语义和恢复原子性正确 | 数值与任务质量        |
| 数值    | 同路径字节一致，或达到预先冻结的实现误差门           | 自回归任务成功率       |
| 单请求性能 | 同身份情况下 TTFT/总时延/显存净收益           | 多轮任务收益         |
| 任务    | 固定预算内自主正确完成和失败成本改善              | 未覆盖任务域、另一模型/配置 |

现有 `05_validation` 的“请求之间完整 reset”是当前 cold baseline 合同。独立缓存分支只允许在本文件更严格的复用条件成立时例外继续状态；不能删除 baseline reset 回归，也不能把历史 PASS 当成新缓存路径 PASS。[P6](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)

### 19.2 必须覆盖的状态测试

不做所有参数的笛卡尔积。先以能击中风险的少量用例建立会失败的测试，再覆盖相关长文/精度。

| 风险                | 必测用例                                     | 合格行为                             | 归属          |
| ----------------- | ---------------------------------------- | -------------------------------- | ----------- |
| 字符相同、token 不同     | 模板/tool schema/特殊 token 改变；reasoning 被裁剪 | 按实际 token 身份 miss/退到合格边界         | 00/01       |
| LCP 没有完整状态        | 中间改一 token，ring 已覆盖                      | 不仅靠改 pos 复用；restore 或 cold       | 01/02       |
| pending 误消费       | 上轮末 token 被保留、删掉、重编码各一例                  | 仅消费下轮真实后缀，既不漏也不补造                | 01/03       |
| full hit 采样错误     | 相同 prompt、同/不同 seed、T=0/T>0              | 正确边界 logits、位置；先 argmax 后 sample | 01/03       |
| SWA wrap          | 1023/1024/1025，3071/3072/3073，多次绕环       | 恢复后逻辑窗口与原物理行一致                   | 02          |
| chunk/dispatch 变化 | 1023/1024/1025，2047/2048/2049，非对齐恢复边界    | 保存恢复 N0 与冷形状 N1 分开判              | 01/02       |
| speculative 截断    | 接受 0/部分/全部；列表中间 EOS/length/cancel        | 完整可证明提交，或失效 cold                 | 03          |
| 草稿历史失配            | plain→spec、alt 阈值前后、切换草稿                 | 缺历史明确 miss/有成本的重建                | 03          |
| 旧 checkpoint 被覆盖  | 保存 p₁/p₂，回到 p₁ 后改写分支                     | 依赖被覆盖数据的 p₂ 不可再命中                | 02          |
| 半恢复/异常            | 复制前、复制中、同步前注入可控失败                        | 首次写前 Mutating；失败不发布 revision     | 02/03       |
| 图地址失效             | 新 allocation epoch、capacity/tmax 变化      | 拒绝旧 graph/指针表，或完整重建              | 02/03       |
| 身份串用              | target/量化/R/namespace/近似 operation 不同    | 无错误命中；输出不污染其他会话                  | 所有          |
| scope 不确定         | 相同 token、不同 scope；相同 token、缺失 scope      | 两种负控制均必须 cold，不因内容相同而命中          | 00/01       |
| FP8 scale 漏拷      | 改一个有效 scale、K/V 分段恢复                     | 负控制必失败；实际 values 与 scales 全覆盖    | 02/08       |
| 近似拼接覆盖源           | B′扩张、源目的重叠、缺旧 conv cut                   | 独立源保护或 fallback E1               | 06          |
| 位置信息混用            | compact 与保留位置；slot 与 visit 混淆            | 策略隔离、错误映射被检测                     | 05/06/07/08 |

每条关键验证至少有一个预期失败的负控制，例如错一行 conv、错 slot、提前提交一行、漏拷一个 FP8 scale。负控制没被抓住，应判验证器无效；不能以正常例通过结案。涉及 kernel 的输入平面必须非零且有正负、幅度变化，避免旧自测那类“读到的平面全零”问题。[P6](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)

### 19.3 数值判定沿用原工具

- N0 保存恢复：先逐字节检查有效 KV/scales/conv 和 ledger，再以相同执行历史继续；出现差异先定位状态和 dispatch。
- N1 冷形状比较：复用 `dump-final-logits` / `logit_compare.py` 及现行 num-3、num-4L 的适用范围，补对应相同 token 前缀的参考形状对照。
- speculative：候选内部继续执行 T45 的逐位回归和 T50 的同 seed 采样合同；缓存与不缓存的比较还要交代前缀执行历史是否一致。
- N2：独立候选 ID，记录完整词表数值、自由生成、复读/截断和任务质量；不把筛选用 top-k KL 当正式全词表判定。
- D 组历史 FAIL 保留。新的恢复用例通过不能宣布 T25 旧问题关闭；长文 E 集门也不能替代短文、负控制和实际缓存边界测试。[P6](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)

同一 shape 下重复性失败，应先修复重复性再讨论收益。容差、样本和判定器版本必须在候选结果前冻结；缺文件、缺位置、NaN、未知 schema、未命中目标路径均不能 PASS。

### 19.4 单请求性能协议

以 T53 同身份 baseline 为前提。首次微基准先选小、中两个代表长度，证明正确和净收益后才补长文，不一开始全网格扫描。

建议矩阵：cold miss、原地 append、checkpoint restore、full hit 四类；每类包含短 suffix、跨 chunk suffix 和实际工具后缀。真正无草稿与草稿路径分开。长度覆盖沿用 T53 的 1K/32K/64K/120K/128K/200K 可行臂；F16/KV8 按合法容量运行，不强求不可能的 F16 200K。

使用现有预热、交替/随机配对和无 profiler 正式计时。T53 已要求各可行臂交替至少三次；新的受控微基准优先沿用 G3 五次中位数与配对统计，只有噪声影响结论时才增加重复。小样本的 p95 仅作描述，不伪装稳定尾延迟估计。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md) [P6](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)

每次报告：客户端 TTFT、请求总时延、queue/prefill/decode/lookup/snapshot/restore/draft repair 时间、实际新算/重算 token、命中前缀、复制字节、CPU/设备峰值、candidate/fallback 计数。GPU 事件时间和客户端 wall time 分开；并行重叠区间不重复相加。

对 cache miss 的额外 lookup/ledger 开销单独比较；无命中负载不能显著拖慢原路径。数值/容量合格后，工程候选按现有目标负载净收益门判定；若改善低于噪声或不足既有门槛，记 NO_BENEFIT，而不是只展示最好的一次。

### 19.5 完整任务采用门

沿用最新 STRATEGY，而不是只看成功样本耗时：[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)

[\
F(t)=\frac{#{\text{计划试验中在 }t\text{ 内自主正确完成}}}{N\_{planned}}\
]

[\
L_D=\frac{1}{N\_{planned}}\sum_i\min(T_i,D),\qquad\
T_i=+\infty\text{ 对失败/超时/未自主完成}\
]

提前失败也按 D 计，真实资源消耗另存。不同预算 D 分桶报告，汇总权重预先冻结。曲线达不到 90% 时，没有预算内全样本 p90 完成时间；不能只在成功子集报一个漂亮 p90。

速度候选采用要求：

1. 自主成功率差的单侧 95% 下界不低于 −2 个百分点。
2. `L_D` 至少下降 10%，且区间支持改善。
3. 原数值门、容量门和关键故障回归通过。

工程算子可按已有 ≥3% 目标负载净收益门形成阶段结论；提升为任务推荐配置仍需以上任务门。本文不将 8 题 tiny 或 30 题 screen 当作非劣性证明。

按任务配对并以任务为统计单位；相关派生题不能当独立样本。正式规模、分层权重、区间算法和停止规则先登记。指标方向符合但区间不够时标“证据不足”，不删失败或反复加样本直到显著。

## 20. 执行包、检查步骤与产物

### 20.1 总表

所有状态为本方案的**启动建议**，不写回远端台账。

| 包            | 当前建议状态                      | 前置                   | 第一产物                       | 阶段退出条件           |
| ------------ | --------------------------- | -------------------- | -------------------------- | ---------------- |
| KVX-00       | NOT_RUN，可做 CPU 准备           | 最新身份、T59/T60 接口      | trace schema、机会统计、时间上界     | 没有机会则收窄/停止       |
| KVX-01       | NOT_RUN                     | 00、独立分支与窗口           | 无草稿 append + cold fallback | 正确性和净收益成立        |
| KVX-02       | NOT_RUN，后于 01               | 有真实分叉/回退机会           | 一个安全 checkpoint、覆盖失效规则     | 恢复净收益及峰值成立       |
| KVX-03       | NOT_RUN，后于 01/02            | target 合同通过          | 单草稿状态对齐                    | T45/T50/结束边界通过   |
| KVX-04       | NOT_RUN，可先离线                | 00、真实 pi 轨迹          | 冷暖×profile 成本对照            | 决策收益有闭环证据        |
| KVX-05       | DEFERRED                    | T29 的真实编辑负载门         | 依赖账本和单 cut 原型              | 精确性及净收益成立        |
| KVX-06       | DEFERRED                    | 编辑负载、exact reference | E2 shadow 与 E3 完整合同        | 质量/时延联合通过        |
| KVX-07       | DEFERRED                    | T61 的 T53/T60 热点门    | probe、oracle、等预算消融         | 无信号或上界不足即停       |
| KVX-08 codec | DEFERRED；有现成 dump 可做 CPU 分析 | 真实 KV8 tensor/scale  | 可逆往返、净字节/成本表               | 净容量/迁移价值成立       |
| KVX-08 R4    | 沿用 R4 NOT_RUN               | 原 R4 前置和独立窗口         | A/B/C 语义对照                 | 按原任务结案，不合并 codec |
| KVX-09       | DEFERRED                    | 真实容量/排队/恢复机会         | 单对象同步往返                    | 净恢复收益成立          |

### 20.2 KVX-00 的可检查步骤

- [ ] 读取执行当日 SSOT、实验室 AGENTS、模型和验证合同，登记与本文件固定 SHA 的差异。
- [ ] 记录现场 binary hash、工作区 diff hash、模型/draft/tokenizer/template hash，以及 capacity/tmax/实际 kernel/成本表身份。
- [ ] 复用 T59 CPU fixtures，补 token ledger/finish/miss schema，建立缺字段和错计数必失败的解析测试。
- [ ] 在已有冻结轨迹上分析 LCP、可恢复边界、折叠/模板/输出裁剪造成的失效，不启动 GPU。
- [ ] 用 T53 数据只作同身份可支持的成本估算，明确尚缺的长度/模式桶。
- [ ] 输出机会报告：最佳可实现上界、最常见三种 miss、拟进入 KVX-01 的最小负载。

### 20.3 KVX-01 的可检查步骤

- [ ] 在隔离分支先加入 CPU 决策测试：`longest_token_match_without_state_is_miss`、`pending_token_is_not_injected`、`identity_mismatch_is_cold`。
- [ ] 由 runner 显式传递 `cache_scope_id`；补 `same_tokens_with_missing_or_different_scope_is_cold`，并确认 HTTP 未建立可靠 scope 前不启用命中。
- [ ] 在固定二进制/输入上建立 append、full hit 和重复性参考；如 GPU 窗口未到，状态保持 NOT_RUN。
- [ ] 实现无草稿单 resident ledger 与 `Valid → Mutating → Valid`，原 cold 分支保留。
- [ ] 为 full hit 增加正确边界 argmax/sample，或首版明确 fallback；测试名称 `full_hit_resamples_at_next_output_position`。
- [ ] 用同执行历史验证 N0，再按普通 cold 形状做 N1；错误先定位，不扩大 scope。
- [ ] 测一个代表长度的真实 append 与 miss 开销，再按风险补长度；给出默认关闭的可回退候选。

### 20.4 KVX-02 的可检查步骤

- [ ] 列出 target 持久状态字段与每个副本字节数，先做总预算，禁止隐式保存完整 Scratch。
- [ ] 加 `checkpoint_requires_uncorrupted_global_prefix` 和 `overwritten_descendant_checkpoint_is_invalid` 测试。
- [ ] 用小上下文独立参考快照核对 ring 恢复，再缩到有效窗口；保存 FP8 时验证分离的 value/scale 区域。
- [ ] 加 ring wrap、chunk 边界、可控异常和 graph epoch 负控制。
- [ ] 测 capture、restore、尾部重放和未命中维护；同时报告 snapshot 从未被复用的成本。
- [ ] 只保留有净价值的边界选择；若 200K 峰值不允许，记录关闭/容量回退，不缩小安全余量掩盖问题。

### 20.5 KVX-03/04 的可检查步骤

- [ ] 单独选择一种固定草稿，建立完整 draft 状态清单；缺历史时 cold。
- [ ] 验证 round 中途 EOS/length/cancel；与现有受控提交任务对接，不重复实现。
- [ ] 完成候选内部 T45/T50，再增加 plain/spec、alt、adaptive 各一类风险，不同时放开。
- [ ] 冻结 pi-context 配置，运行同一轨迹的 native/observe/balanced × cold/exact 矩阵。
- [ ] 分别报告目标 KV 命中、草稿命中、fold repair、额外检索和实际总耗时。
- [ ] 通过 T59 后进 tiny；只有有方向性收益且无关键错误，才选一个候选进 screen。

### 20.6 条件包 05–09 的统一检查步骤

- [ ] 先提交进入条件的实际证据；没有证据则保持 DEFERRED。
- [ ] 冻结语义身份、参考路径、最小负控制和预算；明确能被什么结果否决。
- [ ] 先只读分析或单点干预，再做最小可运行原型，最后才改热路径。
- [ ] 将临时 buffers、metadata、索引、重建/扫描和 fallback 全部纳入净成本。
- [ ] 一项修正最多两轮有 profiler/数据支撑的尝试；仍不通过按既有合同结案，不无期限扫参。[P5](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/AGENTS.md)
- [ ] 产物回填已有 T/R/K 条目；N2 不借 N0 的名字绕过任务质量门。

### 20.7 拟新增工具与命令边界

优先扩展已有 runner/judge。若确实没有相应入口，建议 Lab 下新增以下工具，均为**待实现**：

| 拟议路径                              | 职责                            | 必须拒绝的情况                             |
| --------------------------------- | ----------------------------- | ----------------------------------- |
| `tools/kvx/trace_audit.py`        | 冻结轨迹与 token/state 机会分析        | 未知 tokenizer/template、缺实际 token     |
| `tools/kvx/manifest.py`           | 生成/检查运行身份与证据列表                | 缺 binary/diff/资产/规则身份               |
| `tools/kvx/replay.py`             | 驱动同输入的 cold/append/restore 对照 | 非预登记配置、窗口未就绪                        |
| `tools/kvx/judge.py`              | 调用既有数值/性能工具并汇总                | 缺位置、负控制没失败、未知 schema、子命令非零          |
| `tools/kvx/schemas/trace-v1.json` | 明确字段、单位、计数口径                  | 混用 emitted/consumed、token/byte 单位不明 |

可将下列命令写入实施记录；**当前本次没有创建这些测试或脚本，也没有执行这些命令**。在完成对应实现、绑定实际运行目录后才可使用：

```bash
# 在独立 engine checkout；实际构建须遵守实验室 driver guard。
cargo test -p astral-api prefix_reuse
cargo test -p astral-model cache_state

# 在独立 Lab checkout；脚本完成后先查看具体参数合同。
python3 tools/kvx/trace_audit.py --help
python3 tools/kvx/replay.py --help
python3 tools/kvx/judge.py --help
```

package 名 `astral-api` / `astral-model` 已从当前 Cargo.toml 核实；测试过滤器和脚本为拟议。host 测试通过只说明对应 CPU 合同，不代表 GPU 模型状态恢复通过。正式 GPU 命令必须由 runner 保存完整参数，不用这里的草图代替。

### 20.8 每包的最小证据目录

沿用 Lab 原有 `$LAB/runs/<任务>/<UTC 时间戳>/` 命名；不在现有生产目录写文件。至少包含：

- `run.json`：资产/源码/二进制/配置/策略/规则身份。
- `requests.jsonl`：实际执行的请求级 token/state/time 账本。
- `positions.jsonl`：选择过的数值位置及完整判定字段。
- `metrics.json`：预算、成功率、时间、峰值、fallback 和最终状态。
- `stdout.log`、`stderr.log`：原始输出及退出码。
- `evidence.sha256`：相关文件与大对象 hash、实际路径和可恢复方式。
- `decision.md`：通过/失败/无收益的原因、未覆盖范围、是否进入下一包。

以上是未来实验产物合同，不是本次已生成这些证据。只剩 hash 但大文件和可重建条件都不存在，不算可恢复证据。[P6](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)

## 21. 独立排期和预算

### 21.1 三条轨道

| 轨道           | 现在可以准备什么                                        | 何时使用 4090      | 对现有计划的关系                |
| ------------ | ----------------------------------------------- | -------------- | ----------------------- |
| A：CPU/设计     | 轨迹 schema、token diff、状态清单、决策测试、预算、现成 tensor 的分析 | 不使用            | 可与 M1/T53/T52 准备并行      |
| B：精确状态 pilot | 独立 checkout 的 00–03 实现                          | 原窗口不受影响的空闲串行窗口 | 复用 T53/T59/T60 结果，不改主队列 |
| C：条件研究       | 05–09 的数据请求、上界和否决标准                             | 对应条件门满足后另排     | 不抢先恢复 DEFERRED 项        |

进入现场实施后遵守 Lab 原合同：工作位于用户实验室目录，版本锁定，不自动 pull；每个安装/构建步骤前后执行 `tools/driver_guard.sh check`；生产停启只走 `tools/lab_window.sh`，非 idle 不进入窗口。不以新缓存实验为由更改驱动、功耗、时钟或生产 unit。[P5](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/AGENTS.md)

### 21.2 推荐工作量预算

下面是规划估算，用于约束投入，不是已经测得的人时或完成日期；不含等待窗口、修复既有故障和正式统计扩样。

| 阶段              | 建议首次投入              | 达到预算后的必须产物                |
| --------------- | ------------------- | ------------------------- |
| 00：身份、轨迹和机会     | 1–3 工程日             | 是否存在可实现收益的 go/no-go       |
| 01：无草稿精确追加      | 3–6 工程日             | 可关闭的原型、状态测试、首个净收益结果       |
| 02：单 checkpoint | 3–6 工程日             | 完整恢复合同、峰值/复制/命中账本         |
| 03：一种草稿         | 3–7 工程日             | 正确或明确阻塞原因；不自动扩到所有策略       |
| 04：冻结轨迹与 pi 对照  | 1–3 工程日，可部分并行       | 冷暖成本和折叠收益归因               |
| 每个条件研究包         | 先限 1–3 工程日做上界/可证伪设计 | 值得原型或 DEFERRED/NO_BENEFIT |

不要把这些区间相加成一个“全部研究两周交付”的承诺。00–02 可先作为独立小阶段结束；03 会受实际提交/草稿接口影响，05–09 是可不启动的研究储备。

### 21.3 GPU 预算沿用现有小步筛选

T59 协议通过后：8 题 tiny，双臂每次 60s 执行 + 30s 验证，上限 `8×2×90s=24min`；30 题 screen，双臂每次 300s + 60s，上限 `30×2×360s=6h`。装载、准备和取消清理另外计入预约窗口。[P1](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)

先拿一个最可能有效的 exact 候选进入 tiny，不将 append、checkpoint、两个草稿、三种 profile 和多种 N2 算法全部组合。formal 质量试验另按效应、配对与统计目标登记规模；不从 tiny/screen 推算已经完成非劣性证明。

性能实验与 profiler 实验分开。发生身份变化、关键错误或预算耗尽，就保留原始输出并结案；没有新增证据支持时不延长同一个方向。

## 22. 组合实验、停止线与回退

### 22.1 只在单项成立后组合

| 组合                        | 何时值得测                  | 特别需要控制的干扰                         |
| ------------------------- | ---------------------- | --------------------------------- |
| 精确 append + 既有 prefill 优化 | 各自已有有效结果               | 复用省掉旧输入，K13 加速新输入；收益不是直接相加        |
| checkpoint + 固定草稿         | 两种完整状态合同通过             | draft 重建、额外 snapshot、实际结束边界       |
| 精确缓存 + balanced           | 折叠已有真实试验授权与冻结配置        | prefix 失效、摘要/检索成本和任务质量            |
| 精确缓存 + 无损存储 codec         | 恢复/容量确有需求且 codec 净收益成立 | decode 工作区、scale、图地址和复制成本         |
| T61 + 跨遍位置表复用             | 每个单项有留出信号              | 实际 union 预算、当前遍 QKV、三 Q-head 最差情况 |
| N2 suffix + N2 稀疏/共享      | 原则上最后才考虑               | 误差与策略互相影响，不能用单项质量门代替联合门           |

组合候选使用新 ID 和完整 manifest，保持原单项结果可回溯。同一个 kernel、同一段内存读取或同一个失败修复不能在收益表里计两次。观察到负交互时，回到各自单项基线，不继续叠参数掩盖。

### 22.2 各方向的停止线

| 方向             | 继续投入的必要证据                     | 停止/延后的具体原因                      |
| -------------- | ----------------------------- | ------------------------------- |
| 精确 append      | 真实相同 token 前缀、重复 prefill 占比足够 | 客户端频繁改模板/历史，匹配不形成可恢复状态          |
| checkpoint     | 分叉/回退命中足以摊销复制                 | 快照太大、几乎不复用、恢复比重算慢               |
| spec 接入        | 草稿历史可恢复且净收益保留                 | 重建 target 特征吞掉节省，round 结束边界仍不可靠 |
| T29            | 合格编辑 suffix 足够长，切面依赖可证        | guard 占满、frontier 太贵、后续重算占绝大多数  |
| 近似 suffix/drop | 固定策略在留出任务中质量/时间同时成立           | 数字/约束回查失败、尾部修复太重、无法定义状态         |
| T61            | 全轮上界达到门、留出信号优于负控              | 保护输入后几乎无可筛 token，scan/top-k 吞收益 |
| 无损 codec       | 真实 KV8 净字节减少且消费者成本可接受         | scales/workspace 后净收益小，解码拖慢主要路径 |
| R4/Replay      | 新语义在规定实验中仍有价值                 | 原权重明显退化；无独立训练预算与目标              |
| offload/分页     | 实际排队/容量断崖且恢复便宜                | 单会话没有需要，迁移更慢、工程跨度过大             |

FAIL、NO_BENEFIT 与 DEFERRED 含义不同：前者是合同未通过；中者是有效实验或可复核上界表明收益不足；后者是条件/证据尚未具备。未执行对应验证、也没有足以否决候选的可复核证据时，不能写 NO_BENEFIT。允许依据已归档实测和保守收益上界结案，但须注明“上界否决；未实现或未运行候选”，与候选实测无收益分开记录；程序启动成功也不能写 PASS。

### 22.3 可操作的回退合同

精确缓存开关关闭时，所有 resident/checkpoint 元数据失效，下个请求走已有 reset/cold；不保留“关闭但偶尔命中”的隐藏路径。回退只应撤掉该候选自己的代码/配置，不回滚已通过的 FP8、SWA ring、K18/K13 或草稿基础改动。

近似策略关闭时，丢弃其 policy/operation namespace 的状态，重新建立 exact 历史；不能将它伪装成 exact 命中。若原始历史已在客户端被折叠，exact 指的是**当前实际 prompt**的完整重算，不声称恢复了已经不可得的原始内容。

buffer/graph 生命周期改变的候选，回退时按现有引擎要求重建 Session 或受控重启；不能在仍有在途 CUDA 操作时释放对象。生产停启只依现有窗口规则；本研究文件不授权额外停服。

## 23. 可直接交给实施 Agent 的任务说明

以下是一份可复制的实施起点，范围只覆盖第一个有价值的实验，不会默认启动全部研究：

> **任务**：在 Inkling 4090 现有主计划之外，完成 KVX-00，并在证据支持时实现 KVX-01 的无草稿、单 resident 会话精确追加原型。
>
> **开始前**：读取实验室最新 AGENTS、STRATEGY、07_tasks、05_validation 和实际 engine 源码。核对本报告的三组固定 SHA 与现场身份差异。若已有等价实现，审阅并复用，避免重复开题。
>
> **实现范围**：请求级实际 token/state/time 账本、CPU 复用决策、首次写入前失效事务、合法完整命中的边界采样、原 cold fallback。v0 真正不加载草稿，不改 attention 算术、不接多会话分页。
>
> **核心不变量**：target 已消费长度、已交付输出、尚未消费的末 token 三者分开；匹配 token 必须同时有完整状态；不能仅改 pos；采样位置与 logits 行明确；更换身份或无法证明安全时 cold。
>
> **工作方式**：独立 checkout/分支，一次一个可归因改动。先有会失败的状态测试与负控制，再实现；CPU 准备可以并行，GPU 只用不冲突的串行窗口。现有 M1→T53→T52 顺序不变。
>
> **验证**：相同前缀执行历史下检查保存/继续的 N0；普通 cold 对照按既有形状数值门；计入 lookup/维护及所有 fallback 的真实时间。GPU 未运行就明确 NOT_RUN，不用 mock 或 CPU 测试代替。
>
> **交付**：代码差异、运行身份、完整命令与原始输出、有效命中率、客户端 TTFT/整请求时间、峰值、miss 原因、停止/继续决定及一键回退方法。
>
> **本阶段不进入**：多 checkpoint、草稿自动切换、近似后缀、KV Drop、T61、R4、KV4、扩容或 RAM/SSD 池；这些仅在对应前置证据成立后另选一个实验包。

完成该起点后，下一项由结果决定：

- append 收益明显但真实分叉频繁：进入 KVX-02。
- append 在真正无草稿下成立，部署主要依赖草稿：进入 KVX-03。
- 相同 token 前缀被折叠/模板破坏：先做 KVX-04 的归因，不急于开发近似算法。
- 重复 prefill 并非主要成本：结束 prefix 深挖，按 T53/T60 指向的热点回到现有计划。

## 24. 参考资料与证据索引

### 24.1 本项目源码

所有 engine 引用锁定 `22aaababb46fd1619f4fefba6ba6746933f5f797`。下表给出可核对的入口；正文中的预算是依据这些布局计算，非本次 GPU 测量。

| 标记  | 来源                                                                                                                                                                                                                                                                                         | 主要支撑                                           |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------- |
| E0  | [引擎固定树](https://github.com/lkyprogramer/inkling-4090-engine/tree/22aaababb46fd1619f4fefba6ba6746933f5f797)                                                                                                                                                                                 | 源码版本                                           |
| E1  | [API engine.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/api/src/engine.rs)                                                                                                                                                | 每请求 reset、prefill/emit、结束行为                    |
| E2  | [model/inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling.rs)                                                                                                                                          | 配置、slot、Session、位置、prefill/step/spec、图和 buffer |
| E3  | [kernels/inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels/src/inkling.rs)                                                                                                                                      | KV8 布局、cache 长度及 CUDA 调用接口                     |
| E4  | [CUDA inkling.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/inkling.cu)                                                                                                                                      | Q/R 长度项、位置距离、KV 写入、采样                          |
| E5  | [DSpark/Spec 状态](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dspark.rs)；[DFlash2 状态](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/dflash2.rs) | 草稿 KV、features、history 和窗口预算                   |
| E6  | [probe.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/model/src/inkling/probe.rs)，结合 E2 的 probe 入口                                                                                                                           | 观测布局、K/V 读取与 KV8 限制                            |
| E7  | [memory 模块](https://github.com/lkyprogramer/inkling-4090-engine/tree/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/mem/src)；[VMM](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/gpu/src/vmm.rs)                               | arena/slab/arbiter 与物理映射生命周期                   |
| E8  | [CUDA dspark.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/crates/kernels-src/cu/dspark.cu)                                                                                                                                        | accept、bonus、Markov reset 等边界                  |
| E10 | [4090 硬件结果页](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/docs/hardware/rtx4090.md)                                                                                                                                                   | 历史性能修正、已归档峰值，非本次复测                             |
| E11 | [当前 CHANGELOG](https://github.com/lkyprogramer/inkling-4090-engine/blob/22aaababb46fd1619f4fefba6ba6746933f5f797/CHANGELOG.md)                                                                                                                                                             | 已合入的工程变化                                       |

### 24.2 现行实验室与 pi-context

| 标记 | 来源与固定版本                                                                                                                                                                                                                                             | 使用范围                               |
| -- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| P0 | [Lab 固定树](https://github.com/lkyprogramer/CodexGame/tree/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0)，`4090-report` / `b5e8b9584195946478d72d2bdb660eeb707f6166`                                                            | v3.0.43 的核验快照                      |
| P1 | [STRATEGY](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/STRATEGY.md)                                                                                                          | 当前顺序、独立窗口、任务采用门、各研究条件              |
| P2 | [07_tasks](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)                                                                                                     | T/R 状态及任务合同                        |
| P3 | [04_astral_fork](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md)                                                                                         | K13/K18 与其他内核路线状态                  |
| P4 | [06_loop_research](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md)                                                                                     | slot/visit 坐标、循环状态、R4 和 codec 原方向  |
| P5 | [AGENTS 执行合同](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/AGENTS.md)                                                                                                         | driver guard、窗口、原始证据及最多两轮修正        |
| P6 | [05_validation](https://github.com/lkyprogramer/CodexGame/blob/b5e8b9584195946478d72d2bdb660eeb707f6166/docs/inkling-4090-lab-v3.0/docs/05_validation.md)                                                                                           | 数值规则、负控制、T45/T50、fail-closed 与性能记录 |
| C0 | [pi-context README](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/README.md)，`243bd0f0d58f15d404c09da4780421467a75c571`                                                                                  | 6.1.0 交付、试验范围与结果                   |
| C1 | [CONFIGURATION](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/docs/CONFIGURATION.md)；[plugin.ts](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/src/plugin.ts) | profile、信任范围、native compact 和失效语义  |
| C2 | [eval/local README](https://github.com/lkyprogramer/pi-context/blob/243bd0f0d58f15d404c09da4780421467a75c571/eval/local/README.md)                                                                                                                  | 旧栈计量口径与不能直接沿用的配置                   |

### 24.3 八篇论文及代码许可入口

| 标记  | 原始资料                                                                                                                | 本文主要使用章节                |
| --- | ------------------------------------------------------------------------------------------------------------------- | ----------------------- |
| R1  | [Letting Models Manage Their Own Context: Where We Stand](https://arxiv.org/html/2611.34147v1)，2611.34147v1         | §6、§12、§14              |
| R2  | [RoCoKV](https://arxiv.org/html/2611.25433v1)，2611.25433v1                                                          | §6、§15                  |
| R3  | [Architectures and KV Replay for Depth-Recurrent Language Models](https://arxiv.org/html/2611.19446v1)，2611.19446v1 | §6、§16                  |
| R4  | [Context Language Models](https://arxiv.org/html/2609.37725v1)，2609.37725v1                                         | §6、§10、§14              |
| R5  | [Cache Engineering for Agents](https://arxiv.org/html/2610.28577v1)，2610.28577v1                                    | §6、§8、§14               |
| R6  | [SideQuest](https://arxiv.org/html/2602.22603v2)，2602.22603v2                                                       | §6、§14                  |
| R7  | [CompilerKV](https://arxiv.org/html/2602.08686v4)，2602.08686v4                                                      | §6、§15                  |
| R8  | [LoomKV](https://arxiv.org/html/2611.32954v1)，2611.32954v1                                                          | §6、§16、§17              |
| R9  | [CLM 根 LICENSE](https://github.com/facebookresearch/context-language-models/blob/main/LICENSE)                      | 当前根许可，不替代逐文件审查          |
| R10 | [AKV 根 LICENSE](https://github.com/thu-nics/AKV/blob/main/LICENSE)                                                  | 当前根许可                   |
| R11 | [NOOA 根 LICENSE](https://github.com/NVIDIA-NeMo/labs-OO-Agents/blob/main/LICENSE)                                   | 当前根许可，不证明 suffix 原型完整发布 |

本文的执行顺序、状态合同、上界公式、启动/停止门与改动分级，是结合源码和现有规划形成的工程建议。论文引用只支撑其明确报告的方法与限制，不支撑尚未在本机执行的性能或质量结论。

### 24.4 既有研究稿的覆盖限制

本轮比对了 §2.2 列出的五份方案，重点读取当前事实、KV、codec、checkpoint、编辑复用、旧排期与被排除路线；不是逐字重审所有历史研究文件。既有 Task Quality、PR2、CIRU、LCV、DCA 等专题若在实施时与新接口相交，应再按具体修改点读取，不能推定本轮已经审完它们的全部合同。

本文件独立保存，不覆盖既有方案或修改远端任务状态。所有新增实现、GPU 测量、训练和生产采用仍须依各包的前置与验证结果推进。
