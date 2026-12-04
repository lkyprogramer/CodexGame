# 单张 RTX 4090 上的 Inkling 循环模型研究总方案

**2026-11-30，北京时间。适用于 29 上的单张 RTX 4090、Astral 专用 Rust/CUDA 引擎和 Lab v3。**

**目标是在给定时间和显存预算内，让更多任务正确交付。** 项目应维护两条可以相互检验的路线。一条固定 A1 权重和三遍循环，寻找保持输出合同的最快实现。另一条允许训练、重新量化和改变循环结构，寻找质量、用时、显存之间更好的取舍。两条路线最终都要在同一组真实任务上回答三个问题：做对了几项，用户等了多久，失败消耗了多少资源。

下一轮先完成三件事。① 核实 M1 编码 v2 的基线和配对筛选，给小模型研究一个有界的结论。② 按 T53 用现有二进制重测，建立可复查的 4090 性能基线。③ CPU 同时准备多轮工具协议（T59）、独立验收与闭环（T60），在单独窗口完成真实 HTTP 与任务基线。拿到时间分解后，只选择一个主要性能改动和一个有对照的模型假设。任务、依赖和执行状态以 [07 任务台账](docs/07_tasks.md) 为准。

[现场与基线](#evidence) · [目标与架构](#architecture) · [任务验收](#task-evaluation) · [CUDA、推测与 KV](#execution) · [模型、训练与量化](#models) · [单卡排期](#roadmap)

## 1. 今天三份方案如何使用

| 输入（位于仓库的 `docs/`） | 本轮采用的内容 | 本轮裁决 |
|---|---|---|
| `Inkling_4090_Final_Research_Plan_20261130.md` | A1/R3、单会话、200K 范围；按成本选草稿，K18、K1/K13；T52 深教师实验 | 保留原数值合同与 M1 → T53 → T52 的相对顺序。增加任务级失败成本、真无草稿对照、当前二进制身份和队列失败证据 |
| `rtx4090_extreme_inference_architecture_plan.md` | GQA 多行 verify、实际专家行数、加载期重排、局部融合和低位权重等候选 | 以当前 shape、任务关键路径和 SM89 指令为准。400–550 tok/s、多个局部倍数相乘、把 512K 当成本期交付，都没有匹配的实机证据。驱动、VFIO、功耗和时钟改动超出实验合同 |
| `Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md` | 自主完成和产物正确双标签、预算内完成曲线、失败保留分母、独立验收和无进展诊断 | 作为任务采用门。把 CPU 夹具、冻结轨迹回放、真实闭环接到台账。模型卡记录了重复检查行为；所谓统一的 70K 失效点仍待配对检验 |

保留三份专题的推导。本方案解决它们之间的目标、执行顺序和验收冲突。当前只覆盖文本、代码、工具和该引擎的单活跃会话。图像编码、多用户吞吐和超过 200K 的容量各需要独立负载证据。[实验室合同](AGENTS.md) · [参考模型卡，第 7 节](https://thinkingmachines.ai/model-card/inkling-2-mini/)

<a id="evidence"></a>

## 2. 可用基线与现场证据

| 身份 | 已观察结果 | 能支持的判断 |
|---|---|---|
| 本地引擎与实验室 | 现场调查以引擎 `main 6d735ca`（末次源码提交 `eda5256`）和 CodexGame `e32bcb10` 为起点。已核对后继实验台账 `9e0f6107`（v3.0.41） | K18 多行、K19/DM-02、K13 step 0、T50 采样已进源码。旧热点表需重新绑定二进制和负载 |
| 29 现场，只读快照 | 上海 17:17–17:18，驱动 610.57.04，24,564 MiB，使用 1 MiB，计算进程表为空。远端 `$LAB/src/astral` 在 `df7f95b`，15 个已跟踪文件有修改，另有 3 个未跟踪条目 | 该时点 GPU 空闲。所见可执行文件能以哈希识别，该工作树能否复现同一二进制待验证 |
| 最近归档的短请求 | 现场 release 文件 SHA-256 为 `060ebc51318a5049e7b0ca0f389da4c95dd04db0c61d3e68cde312a3f6e041db`，与 T50/G2 记录相同。G2 通过，T14 plain / DSpark 为 **150.5 / 209.1 tok/s**，TTFT p50 为 68.5 / 68.7 ms | 32 个 prompt、每配置 5 次、固定生成量的服务基准。绕过正常 EOS、chat 工具链和真实验收 |
| 历史长请求 | `6ae0d2b` 对应产物 `bb9ca099…`，204,800-token 输入、256-token 输出。plain / DFlash2 / DSpark 为 **84.2 / 181.0 / 139.0 tok/s**。两种单草稿与 plain 匹配 256/256，峰值分别 23,566 / 24,050 MiB | 单文本、分别加载草稿、直接圈定 decode 的记录。另一组较短输出测得的 192.5 tok/s 属于不同测量。双草稿共驻 200K、当前二进制长文表现需另测 |
| 历史混合负载 | `d586fec` 在 T43 Phase 2 沿 T21 协议测得混合负载 **257.6 tok/s**，早于 T45 等变更；round 日志有 83 条，预期 81 条，逐桶接受率分析跳过。[原始分桶输出](tools/t43/results/p1/sw_report.txt) | 可以保留历史吞吐；当前草稿选择依据需要 T53 与可完整关联的逐轮样本 |
| 正确性与任务覆盖 | T45 实现 plain 单行与 verify 相同的算术路径，T50 在测试条件下同 seed 同序列。T25 的 D 组旧门仍 FAIL，独立 E 组 num-4L PASS，T25 总状态 RUNNING。T49 的 E 分组数据只有 control、prompt、thinking | 已有数值、状态、采样与长文诊断。看过的仓库与现场实验里尚无当前引擎的真实任务成功率及总用时配对报告。final/tool 仍需真实轨迹 |

近期演进中最值得保留的经验是两次否定结果。短 decode 的 dp4a 变体曾更快，却在留出集上出现数值退化并撤回；长文投机曾用两次不同运行的差值估计 decode，改为圈定同一轮后更正了吞吐。T53 应同时记录原始输入、结果、计时边界和执行身份。[引擎提交记录](https://github.com/lkyprogramer/inkling-4090-engine/commits/6d735ca80b4798a7c7e043257e217134e8fe2225/) · [历史长文原始输出](tools/k18/results/remeasure2.txt) · [T50 原始输出](tools/t50/results/t50.txt) · [T25 判定合同](docs/05_validation.md) · [T49 实际组别](tools/t49/results/e_groups.json) · [执行记录](docs/07_tasks.md)

### M1 现场快照与后继实验

远端 `$LAB=/home/hhtele/inkling-lab-v3`。早期现场复核的是 28.82M 参数的合成图追踪基线，`none/r3`、AdamW、16 nodes、8 queries、unary 跳数编码。每个 seed 计划 2,500 次更新、21.92M token。

- **早期现场。** seed 10、13、14、17 完成全部预算，dev 准确率 62.9%–100%。seed 11、12、15、16 在 100 次更新、876,800 token 后 OOM。队列同时启动两个训练进程，失败记录显示另一个进程已占约 13 GiB。训练进程返回非零，`m1_check.py` 拒绝四份结果。外层记录 `BAD=1`，最终在驱动检查成功后却显示 `rc=0`。
- **后继 unary 队列。** v3.0.41 台账记录 `runs/m1/queue-20261130T105155Z.out` 中 8/8 个计划种子达到预算并通过 `m1_check.py`。其中 7 个 seed 的 k=4 准确率达到 0.9，seed 13 未达到。unary 在训练时第 5、6 跳槽及读出位恒为 PAD，旧 OOD 得分混有未见过的位置与 token 组合。这批结果用于估计筛选功效。
- **编码 v2。** `vlen` 用训练中已见的 STEP 与 ANS 表示更长的跳数。先导 seed 10 的 k3/k4 分别在 550/600 步首次达到 0.9，k=5/6 OOD 准确率 0.057/0.053（随机 1/16 = 0.0625）；OOD 偏移直方图有洞与峰，非均匀，成因未知（v3.0.43 更正）。前 3 颗完成：seed 10/11/12 的 k3/k4 首次 ≥0.9 步数为 550/600、400/400、400/400，k=5 OOD 0.057 / **0.274** / 0.054，seed 11 的 k=6 有 4081/4096 落在偏移 4。v3.0.41 记录全套 8 个 vlen 基线种子已排入 `runs/m1/queue-20261130T122656Z.out`，未归档完成结果。OOD 只作诊断，按题位、teacher forcing 与自由滚动分别报告。T37/T38 尚无正式配对结果。[M1 执行记录](docs/07_tasks.md) · [编码实现](tools/m1/m1_data.py)

**下一次训练窗口的入口**是归档实际脚本与数据身份，串行单卡，给外层一个可失败的负控制。保留训练和 guard 两个退出码，任一失败都向上返回非零；故意缺失一个计划 seed 时汇总也应失败。按预注册种子和臂核对逐项预算。调参臂单列，禁止只挑存活的 seed 算优势。两轮有依据的修正仍无法获得有效基线，记录阻塞原因并释放窗口给 T53。[M1 等预算验收](tools/m1/m1_check.py) · [实验室变更记录](CHANGELOG.md)

| 29 现场快照的原始位置（相对 `$LAB`） | 核查所得 SHA-256 |
|---|---|
| `runs/t50/g2-queue-20261129T194417Z.out` | `43128aff81c23739eb97e3215997ea06b307c80e023380ecc63c4505df0e9138` |
| `runs/m1/queue-20261130T063035Z.out` | `0c5a532a31ba1b48096b19b203504bd336206993d15ddb57eb86d596f8e09803` |
| `runs/m1/q_m1_1796020223741.sh`，结果同目录 `u16_s10.json` 至 `u16_s17.json` | 队列脚本 `46bd9ea4b05eefd3e53733619c8d0a8af5ee47d60566f958de6ef5a4d8328926` |
| `pkg/tools/m1/m1_data.py`、`pkg/tools/m1/m1_train.py` | data `06e0df0867dfe8292256d44edd5ab2999ac25fa84f682a0c2f3d11dae5ae37ca`，train `12bd15081919ab21c95ccec983529de4e5f7bacc340e98b7a56247084375b194` |

<a id="architecture"></a>

## 3. 第一性原理与项目边界

### 优化对象

对一个预先冻结的任务族，指定工具、可用信息、deadline `D`、生成与重试总预算。令 `T` 为任务进入客户端至交付并通过独立验收的单调时钟用时，未在合同内自主完成记为无穷大。主要报告四项。

| 指标 | 定义与用途 |
|---|---|
| 预算内完成比例 `F(t)` | 到时间 t 已自主正确完成的试验数 / 全部计划试验数。报告业务关心的时间点和 `F(D)`。曲线没到 90% 就没有预算内全样本 p90 完成时间 |
| 带失败惩罚的用时 `L_D` | 全部样本 `min(T,D)` 的平均值，提前失败仍计 D。另存真正消耗的时间。不同 D 按桶报告；汇总前冻结权重，可用加权 `L_D/D` |
| 单卡有效产出 | 自主正确任务数 / 实际占用单卡窗口小时。记录 GPU 忙碌时间、工具/校验时间、取消后的超额工作及 CPU 端开销。分别给出用户收到交付、独立验收结束两个时间戳 |
| 质量与资源 | 同报独立验收通过、完整自主交付、正常结束、失败类别、显存峰值和各任务族退化。正确产物遇到超时可以计入第一项，不能计作自主完成 |

对固定任务轨迹，关键路径含等待、渲染、每轮 prefill、生成/verify、工具、恢复、交付与验收。重叠阶段按时间区间求并集。若某 kernel 在关键路径占比为 s，核内提速 g 倍的理想整任务加速为 `1/(1-s+s/g)`。例如占 20% 的环节快两倍，整任务约快 1.11 倍。改变模型、上下文管理或采样会改变输出长度、工具次数和失败概率，此时应重跑闭环。固定轨迹只能解释执行成本。[质量指标的公开参考，τ-bench](https://arxiv.org/abs/2406.12045) · [MLPerf Edge 的多轮轨迹回放](https://mlcommons.org/2026/07/mlperf-inference-v61-edge-agentic/)

### 引擎与研究设施各自拥有什么

```mermaid
flowchart TD
    U["实际客户端：任务、历史、工具、deadline"] --> A["astral-api：模板、参数、输出和停止"]
    A --> S["单 GPU Session：reset → prefill → plain 或 draft/verify/commit"]
    W["模型身份：权重、量化、深度、tokenizer、草稿"] --> S
    S --> C["按 visit 的 KV、conv；按草稿的状态；graph 与 scratch"]
    C --> K["SM89 投影、MoE、注意力、采样 kernel"]
    S --> A
    A --> U
    U --> V["独立验收：干净快照、隐藏测试、终态和耗时"]
    V --> D["Lab 07：同身份配对、条件结论、下一项实验"]
    D -.选择实验.-> W
    D -.选择实验.-> K
```

- **目标模型语义归引擎。** A1 是 16.42 GiB 的混合 GGUF，主要计算涉及 NVFP4 专家与 Q8_0 矩阵。物理层 0–5 为 prelude、6–17 为 core、18–23 为 coda，R3 共 48 次访问。后遍从 prelude 表示起步，通过上一遍的历史和 Q/K/V/FFN 控制消息改变本遍计算。权重共享，8 个全局和 40 个 SWA visit 各有状态，短卷积也按 visit 独立。官方列 26.4B 总参数、3.4B active，三遍约 5.4B effective active/token。由此不能直接算出 DRAM bytes/token。[模型配置与资产锁](docs/01_model.md) · [模型卡](https://thinkingmachines.ai/model-card/inkling-2-mini/) · [过层执行源码](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs)
- **请求语义归 API 和实际客户端。** 服务 worker 串行使用一个 Session，每个 job 重置位置和卷积、重算整段 prompt。草稿在请求开始按长度选，动态 k 有历史。服务中 `speculative:false` 进入 plain decode，但已加载的草稿仍参与 prefill 的特征计算与 context ingest，且该分支跳过按本次长度选草稿。因此测三臂：真正 `serve --no-draft`、相同驻留草稿但请求关闭推测、开启该草稿。第一臂给出无草稿部署基线，后两臂测同一部署的增量。服务加载草稿时预留 k+2 个位置，无草稿预留 1 个；纯速度比较取三臂共同容纳的输入和输出，容量差单列。每臂登记初始草稿、k、容量和冷/热状态。[HTTP worker](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api/src/engine.rs#L149) · [prefill](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs#L815) · [草稿选择](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs#L1026)
- **任务编排和裁决归实验室。** 复用实际 chat 客户端、既有 GPU 数值测试和独立任务验证器。训练器在单独进程产出有身份的 adapter/模型，进入引擎前验证导出。任务工具、重试决策、盲测答案和模型权重各自有明确所有者。现有 worker 已足以做单请求和多轮实验，通用调度 crate 的存在不能证明服务具备连续批处理。[API 入口](https://github.com/lkyprogramer/inkling-4090-engine/tree/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api) · [验证合同](docs/05_validation.md)

### 数值与行为合同

| 改动类型 | 必须回答的问题 |
|---|---|
| N0，同一模型和算术次序的布局、搬运、精确调度 | 同输入的 logits、目标 token、可继续执行的状态是否逐位一致？覆盖 eager/graph、所有实际 k、tail、拒绝后继续、reset 和跨请求顺序 |
| N1，同一数学模型的另一种有限精度实现 | 对原实现及参考是否过既有 G2/num-3/num-4L，是否引入通道或任务退化？在候选内部再次建立 T45 的 plain/verify 一致性 |
| N2，新权重、深度、裁剪、跨遍共享或行为策略 | 新身份在相同任务、资源与期限上换来了什么？分别报告模型、策略、模板及工具条件，给出收益和退化的任务族 |
| P，固定目标分布的采样 | C1 测同 seed/同绝对位置的序列等价。若改走精确拒绝采样 C2，测声明的目标分布、真实条件提案、拒绝后的状态；另报同 seed 行为 |

沿用 T51 的完整性和负控制。V8 的历史判定允许受限 logit gap 下的非零分歧，脚本允许 `0 < checked ≤ 512`。需要宣称 T45/T50 精确时，另锁 prompt 清单、预期逐 case 位置数、合法停止、序列/状态比较，缺行或任一错 token 都失败。原 V8 继续回答原来的问题。[V8 判定源码](tools/t16/g2_judge.py) · [数值与状态回归](docs/05_validation.md)

<a id="task-evaluation"></a>

## 4. 任务质量、可靠性与测试体系

**先让错误可归因，再比较方案。** 首个真实场景选“读一个文件 → 修改另一个文件 → 运行测试 → 根据失败修正 → 正常交付”。这里每一轮的工具名、输入、输出、下一轮历史、最终 diff 和测试结果均可独立核对；它同时暴露协议、重复 prefill、错误恢复和停止行为。

| 测量层 | 最小实施 | 判据与负控制 |
|---|---|---|
| 协议与状态夹具（T59） | CPU 上固定真实 tokenizer、模板和采样配置。检查跨轮复用 `call_0` 且 tool 结果无 name、同轮多个调用乱序返回、同名工具、无效 JSON、跨 token/Unicode 的 stop、非法/null 预算、已达长度及取消。随后通过真实 chat HTTP/SSE 重放。记录请求实际采用的参数 | 当前输出解析按响应产生 `call_0` 等 ID，历史渲染扫描全部匹配，可能把两个工具名拼在一起。修复前夹具应红，修复后输出 ID/关联正确。对流式与非流式比较完整文本、工具块和结束原因；本实验建议 length 截断且同批还有未闭合调用时，整批不执行并记录截断；用“一完整调用＋一截断调用”验证实际副作用为零。该策略另记版本。测试缺 tokenizer 或跳过关键用例，要使整组验收不通过 |
| 冻结真实轨迹回放（T60 的诊断部分） | 固定原始 messages、工具响应、渲染后 token IDs、执行开关、输出 token 预算，再对同轨迹用当前与候选运行。记录模板、排队、prefill、首 token、逐轮 draft/verify/commit、客户端交付及工具时间区间。可同时测固定长度的执行 replay 和真实停止的服务 replay，分别标明 | 同一轨迹解释速度与回归位置。先用相同二进制重放两次测底噪；生成分叉应记录首处分叉。强制 token/工具结果的轨迹没有独立完成任务的含义 |
| 任务闭环（T60 的采用部分） | 实际客户端从干净固定版本出发，真工具在独立工作区运行，所有臂共用工具能力、预算和可见测试。最终产物重放到新的干净快照，由独立验证器运行隐藏测试、约束与交付检查 | 每题先验已知正确解、空解和有代表性的错误解。记录工具请求、客户端拒绝或接受、实际副作用、最终状态。每次试验只写自己的非特权任务快照；工具读取/写入能力由题面冻结，宿主目录、未知网络依赖、答案及隐藏测试排除在可见环境外。隔离跨臂缓存及 Git 历史中的参考解，控制器在工具环境外持有推理接口。可恢复重试须预先计入同一次试验。队列、取消确认、GPU 真正释放、评测环境错误都保留 |

现有 `stream_bench.py` 走预渲染 token 与 `ignore_eos`，适合比较服务生成速度。现有 HTTP 源码在缺省预算、stream stop 和无效工具块处有需要真实服务验证的行为。例如引擎因 length 结束时仍可能带出已收集的工具调用，客户端要区分完整可执行调用与截断内容。现有 T48 的一个 tokenizer 测试在环境变量缺失时直接返回。以固定 tokenizer、真实接口和错误夹具验证这些路径后，冻结修复版 SHA，保留旧 SHA 单测协议变动，不把两者的任务差全部记作 kernel 收益。[历史渲染与输出解析](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api/src/chat.rs#L108) · [预算与输出](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api/src/lib.rs#L184) · [现有测速器](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/bench/llamacpp_compare/stream_bench.py) · [BFCL 多轮状态测法](https://gorilla.cs.berkeley.edu/blogs/13_bfcl_v3_multi_turn.html)

### 数据集、对照和统计决策

1. **先冻结任务家族。** 建议沿用质量补充案的 30 题筛选规模，12 个局部或跨文件工程任务、6 个工具状态/恢复任务、8 个含证据定位与综合判断的长文变体、4 个公共校准题。若同源变体来自同一题，统计只算一个家族。保留开发集、故障回归集和未见确认集；按仓库、题目模板与派生样本分组隔离。私有新题使用可复现的离线快照。公开题取 BFCL、Terminal-Bench 或 SWE-bench 的固定版本和验收器，不照搬排行榜分数。文本检索之外，长文题要覆盖跨文件修改、证据冲突、位置变换、已有事实保持及工具结果回注。[Terminal-Bench](https://www.tbench.ai/) · [SWE-bench](https://www.swebench.com/) · [BFCL](https://gorilla.cs.berkeley.edu/blogs/13_bfcl_v3_multi_turn.html)
2. **明确每对实验只回答一个问题。** 同修复版 A1/R3 的 plain 与 spec 测执行；同一二进制开/关一个 kernel 测实现；相同引擎与权重改预算或停止测策略；A1 与训练/量化产物测模型。旧部署与新部署可比较整体体验，无法还原共同外壳时注明单项因果不可识别。跨模型业务对照可使用已有 Qwen/Strata 的冻结单卡结果或独立窗口，同一工具、任务与截止时间，各自配置及 tokenizer 分列。同模型先测足够 token 预算的能力，再测真实 deadline 下的可用性。
3. **任务级验收。** 每种子每题留完整终态，分别标记错误产物、交付遗漏、协议错误、模型重复、工具故障、预算耗尽、OOM、取消。总表列计划/已启动/缺失/失败/补跑数。漏试验不能发布采用结论。引擎、模型或策略导致的失败计入主分母。独立环境或验收器故障保留原始记录，盲审确认后按预注册规则成对补跑，同时列原始全量与补跑结果。报告两臂都成功、仅旧成功、仅新成功、都失败；由此计算净成功差。计时用配对交错顺序，质量按任务家族聚类，固定主截止时间和任务权重，重复 seed 不增加独立题数。仅在同身份同轨迹的响应延迟上沿用既有 case bootstrap。
4. **预注册采用门。** 沿用质量补充案的建议值，确认前只指定一个主目标，另一维作约束。可靠性候选要求自主成功率点估计提高至少 5 个百分点，且配对 95% 下界大于 0。速度候选要求成功率差的单侧 95% 下界至少 −2 个百分点，`L_D` 至少下降 10% 且区间支持改善。各自还需原数值门、容量门和关键故障回归通过。工程算子可先按原有 ≥3% 目标负载净收益结案；提升为任务推荐配置时再过任务门。样本不足记录证据不足。在任务对独立同分布的抽样假设下，对于退化事件，零次退化的单侧 95% 上界为 `1−0.05^(1/n)`；100 个仅能得到 2.95%，这个保守证明要低于 2% 至少需 149 个。分层配额、加权业务分布或相关派生题要另行建模。正式规模由差异、配对和预算预先决定。
5. **归因重复与假性提速。** 固定一条失败历史，先用相同渲染 token 走独立参考引擎，再只改变协议/模板，最后才比较显式采样、effort、模型或量化。对同一内容改变长度、证据位置及 history 轮数，控制输出空间与 KV 格式，避免把 70K 写成固定阈值。影子记录“相同工具和参数、相同环境状态、无新增证据”的重复；测试相似调用但文件已变化的反例。只有误中断率、救回率、净完成数与失败占用可接受，才启用一个有界恢复动作。强制结束时单列产物正确和自主完成。官方也将重复检查列为当前模型的局限。[原厂模型卡](https://thinkingmachines.ai/model-card/inkling-2-mini/)

每次实验的最小交付是四份可关联的数据：**环境与配置清单**（源码 SHA、脏补丁 hash、二进制与资产 SHA、数值/采样合同、工具版本、冷/热和驱动），**任务清单**（task/family、数据拆分、快照、预算、验收器版本），**逐轮事件**（trial/request/round、时间戳、实际路径、token 与工具结果的可校验引用），**终态及逐对报告**（自主完成、产物正确、截止、失败成本、使用的回滚版本）。同一机制每轮保留命令与原始输出。在 Lab 复用 runs 目录和现有判定器，无需先建设数据库或仪表盘。

<a id="execution"></a>

## 5. 把 CUDA、推测和 KV 放在真实关键路径上

T53 保留原长度和计时口径。plain、DFlash2 k7、DSpark k6 覆盖 1K/32K/64K/120K/128K/200K，各可行臂交替至少三次，并测 2K/32K/128K prefill 和 T21 mixed。128K/200K 使用 KV8，保留草稿容量限制。每一格记录输入长度、容量、实际产出、草稿驻留、温度和峰值。容量不足或 OOM 照实登记。v3.0.50 已启动队列。核对当前臂 `ae02000b…` 与从 `6ae0d2b` 重建的 `1a3563c3…`，只比较本次同窗共同支持的配置。旧归档 `bb9ca099…` 缺失，与历史原件的版本差单列不可比。需要当前采样或新协议的比较另用同版本两臂。[T53 合同](docs/07_tasks.md) · [长文基准脚本](tools/k18/k18_remeasure2.sh) · [旧版二进制哈希与原始测量](tools/k18/results/remeasure2.txt)

**归因补测与正式计时分开。** 采集 2K/32K prefill 分 kernel 时间（K22）、plain/verify 的全局和 SWA visit 占比（K20/K21）、64K 下 `ASTRAL_ATTN_ROWS` 1 对 4，以及 DFlash2 head 的整轮占比（T57）。K23 的间隙归因使用 `nsys --cuda-graph-trace=node`，需要按实际 launch 关联同一次 plain-decode CUDA Graph 回放，跨回放的等待单列。v3.0.41 的 `t53_gaps.py` 只按 kernel 数估算步数，无法区分回放。隔离修复见 `6a6505da`，T53 采集前需核实所用工具版本和真实 trace 是否提供所需字段。融合净收益由无 profiler 的端到端 A/B 判定。[内核任务表](docs/04_astral_fork.md) · [归因修复提交](https://github.com/lkyprogramer/CodexGame/commit/6a6505da427f73954ef8f9d121e463853f35a1c4)

T53 同时测 prefill 图的 capture、instantiate、launch、执行、同步与销毁，并用 `kbench` 复现一个实际命中的热点。图规划或复用先看可移除的关键路径成本。单 kernel 的数字用来排序候选，整请求的收益以无 profiler 的 A/B 为准。[补测与重开条件](docs/07_tasks.md#t53-attribution)

**选择顺序。** 用 T60 统计既定任务分布的失败损失与关键路径。如果大部分时间花在损坏的工具历史或重复工作，先修协议或策略。如果同一历史重复 prefill 的时间最多，优先单会话前缀复用。如果 prefill 的主体是不可复用的新输入，优先 K13。如果总时间主要是生成，先调已有草稿执行器；仅在长文多行 verify 仍占大头时做 K18。对每项候选计算最大可减少的任务秒数，再按预计实验 GPU 小时排序。同一张卡一次只验证一个主要变量，通过后重算其余项的上界。

### 推测执行和采样

短对话、长文拷贝、代码生成和高熵工具参数应分桶。对每桶比较真 plain、加载草稿的 plain、单 DSpark、单 DFlash2；在容量允许时再测双草稿静态切换。先固定 k，记录真实提交的 token 数、已向客户端交付的数、拒绝数和尾轮丢弃数。核心成本是同桶 **总轮次时间 / 实际提交 token 总数**，最后再加 prefill 和工具时间。平均接受率相同的两种方案，可能因 verify 行数、专家并集和尾轮浪费而有相反的净收益。

当前 burst 策略可根据接受长度调 k，轮次图内还会生成给下一轮用的草稿。要同时标记 `verified_k`、`drafted_next_k`、draft、verify、commit、同步和交付的时间。T55 先列出日志中已试的动作、接受数和成本，替代动作按支持范围估计。留出混合轨迹用相同前史对 burst 配对，计入切换和冷启动。裁剪动态 k 只适用于能证明收益上界或配对实测区间上界低于 1.5% 的域，缺测留待验证。[T55 判据](docs/07_tasks.md#t55-evidence) T57 先量 DFlash2 head 的整轮占比，低于 5% 则结案。通过才测草稿端 4-bit 或 shortlist，记录提案召回、接受损失和每提交 token 用时。目标 head 始终完整。[实际策略](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/dspark.rs) · [轮次图与提交](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs#L1069)

T56 的 prompt lookup 保持 `DEFERRED`。v3.0.41 在 T21 的 16 条短提示对话上做了 CPU 匹配，n=8/4 的命中轮不足 15%，未达联合门；n=2 的 sc 字面两个数值达标（19.0%、1.12），但“多于同轮 DSpark”没有配对测量（用的是全部轮平均 3.12），所以未判定；n=16 未跑（v3.0.43 更正）。代码编辑、RAG 和长文复制等负载没有留存的输出 token，收集相应轨迹后再测。[T56 执行记录](docs/07_tasks.md)

T54 先用历史输出和离线 logits 比较 C1、C1K、C2。C1K 让草稿与目标共用按 seed、绝对位置和 token 确定的 Gumbel 噪声，保留等值接受与贪心路径。离线的 Lpos 达到 C1 的 1.05 倍且至少三分之二的 prompt 组改善，才写 kernel。单改草稿温度无法改变现有贪心 argmax。C2 只有在确实从条件 `q` 抽样时才可用 `min(1,p/q)` 接受，拒绝后从归一化的 `(p−q)₊` 修正。对已选祖先、top-p ties、零概率及拒绝后的 RNG 做小词表穷举，加入错误 q 的负控制。输出分布、同 seed 序列和吞吐分别验收。[精确推测原论文](https://proceedings.mlr.press/v202/leviathan23a.html) · [T50 输出](tools/t50/results/t50.txt) · [T54 合同](docs/07_tasks.md)

### Ada SM89 内核

这张卡的标称带宽为 1,008 GB/s，72 MiB L2。可用 warp 级 `mma.sync`、INT8/FP8 路径和 `cp.async`，实际吞吐取决于 shape、寄存器、占用与数据变换。Hopper 的 TMA/WGMMA 和 Blackwell 的原生 block-scaled NVFP4 有各自的硬件目标。4090 可存 NVFP4、解码并用其支持的指令计算。按算子估计 `max(实际 DRAM 字节/有效带宽, 实际运算量/对应 shape 有效算力)`，再看依赖和重叠；权重文件大小、逻辑读取量、DRAM 流量分别列出。主机无现成计数器权限时用 nsys、CUDA events、反汇编、控制消融和无探针 wall time。[NVIDIA Ada 白皮书](https://images.nvidia.com/aem-dam/Solutions/geforce/ada/nvidia-ada-gpu-architecture.pdf) · [Ada 调优指南](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html) · [CUTLASS Ada FP8 实例](https://github.com/NVIDIA/cutlass/blob/main/examples/58_ada_fp8_gemm/ada_fp8_gemm.cu)

| 候选 | 最小可归因实验 | 进入整请求的条件 |
|---|---|---|
| K18 长文 global attention | 64K KV8、8 行的旧单 global slot 基线（每 CTA 4 行）896.6 µs，去计算变体 239.0 µs。用当前版重测 1/4/8 行、64K 与 200K；对照现有 4 行 SIMT、同一 KV head 的 3 个 Q 头协同 SIMT、一个行 tile 的 MMA。保留 scale、sink、相对位置、尾部 mask、softmax/PV；记有效行、spill、warp 和归约 | 无计算/无加载变体会改变寄存器与指令，不能把微秒差全部兑现。候选对旧版过 G2，自身过各 k 的 T45；单行和真实拒绝长度不退化，长文整轮和峰值过门才采用。[K18 原始消融](tools/k18/results/step4.txt) · [Flash-Decoding](https://pytorch.org/blog/flash-decoding/) · [FlashInfer attention 接口](https://docs.flashinfer.ai/api/attention.html) |
| K1 小行数 MoE、K13 prefill | 收集每专家实际 M、K/N、top-8 并集、padding/tile 数、group/dispatch/归约时间。既有 K19、DM-02 与 ≥1024 行的 F32 GEMM 已在基线。用同一份权重比较现路径、dp4a 和 INT8 MMA，分别覆盖稀疏小 M 与大 M | E2M1 码须正确解码，NVFP4 每 16 项有独立 scale，不能把一次 k32 整数归约后统一乘一个 scale。更换激活量化和累加顺序按 N1；冻结底层反例，测完整 prefill、TTFT、短 decode 和目标任务。[核实现](https://github.com/lkyprogramer/inkling-4090-engine/tree/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/kernels-src/cu) · [Marlin 的低位布局实现](https://github.com/IST-DASLab/marlin) |
| 图、布局与融合 | 用当前 trace 区分 CPU enqueue、graph node 与实际 GPU 间隙。K23 的上限由“去掉的 kernel 数 × 空 kernel 固定成本（T53 ⑤，未测）+ 回放内间隙”给出，间隙单独不是上限（旧 trace 仅 0.6%，另有 1.1 ms / 步的跨回放等待，见 T53 ⑥）；达到 3% 才写原型。SWA 空 split、局部融合或 scalar copy 均先定位热点，再记录实际 kernel、寄存器/共享内存和同步 | K14/K15 已有低上界，K18 的旧纯搬运分支已结案。两轮有根据的优化后仍无目标负载净收益就停止。更换驱动或锁频超出本合同。[任务及负结果](docs/07_tasks.md) · [Nsight Systems](https://docs.nvidia.com/nsight-systems/UserGuide/index.html) |

### KV 与上下文

- **容量可先复算。** R3 有 8 个 global visit。当前 KV8 每 token 为 `8 × 2 × (8×128 + 8×4) = 16,896 B`，含 K/V 和每个 KV head 的 f32 scale。204,800 token 的 global 部分是 **3.223 GiB**；默认 tmax=2048 的 40 个 F16 SWA ring 合计另占 **480 MiB**。另计权重、两种草稿各自状态、卷积、临时验证行、graph 与 scratch。两个独立长请求仅 global 就要 6.445 GiB。静态下界应与 NVML/allocator 峰值同时留档。先按当前单会话和实际输入/输出空间评估。[模型与缓存账本](docs/01_model.md) · [实测单草稿峰值](tools/k18/results/remeasure2.txt)
- **优先验证精确的单会话追加。** 用 token ID 的最长相同前缀和模型、模板、深度、KV 格式等身份匹配；checkpoint 保留各 visit 的有效 KV/SWA、位置和 conv，以及活动草稿继续需要的状态或可重算依据。一次 spec round 可能已经提交多行，而 stop、length 或取消使客户端只收到其中一部分；最后返回的 correction/bonus 也可能尚未作为输入消费。首版只复用能证明的一致边界，其余重算。比较冷全量 prefill 与复用结果，包括 chunk 算术差异、SWA wrap、拒绝后续写、跨轮工具消息、模板变化及取消。记录命中 token、节省的 prefill 秒数、重建成本和任务总用时。[引擎提交边界](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/api/src/engine.rs#L149) · [RadixAttention](https://arxiv.org/abs/2312.07104)
- **区分精确复用、压缩和遗忘。** 对提前编辑的历史，优先重算失效后缀。字节无损压缩先在真实 FP8 数据上测净容量和解码带宽。KIVI 等低位 KV、仅保留部分远块、折叠历史或跨遍共享都会影响数值、甚至改变模型目标，分别对 frozen prefix 与真实多轮任务验收。原 T28 远块稀疏和已关闭的 KV4 扩容路线仅在新工作负载和新的机制证据成立时重开。[KIVI](https://arxiv.org/abs/2402.02750) · [LoomKV](https://arxiv.org/abs/2611.32954v1) · [T28/T44 台账](docs/07_tasks.md)
<a id="continuous-batching"></a>

**连续批处理。** 若真实轨迹出现多个同时活跃且互相等待的会话，先用到达/长度/共享前缀回放比较 FIFO、分段 prefill 和实际可容纳的短长配对。用 [T53 补测](docs/07_tasks.md#t53-attribution)给回放计入各路径的建图、同步和执行成本。只有在 4090 可驻留显存内，回放仍显示可减少的排队损失，并能保住活跃会话的尾延迟，才重开连续批处理。读写状态、取消回收、长任务公平性和每会话 p95 TTFT 一起看。分页 KV、VMM 或闲置会话卸载按确认的容量需求评估。按现场历史 pinned H2D 约 8.1 GB/s，从主存恢复一份 3.223 GiB global KV 到卡上估计就要 0.43 秒。D2H 写出、其余状态与重建成本还要实测，最后对比重新 prefill 的时间。[现场与 PCIe 基线](docs/02_site_and_safety.md) · [PagedAttention](https://arxiv.org/abs/2309.06180) · [vAttention](https://arxiv.org/abs/2405.04437) · [Sarathi-Serve](https://arxiv.org/abs/2403.02310)

<a id="rocokv"></a>

### T61 · RoCoKV 与跨遍候选复用

**有条件纳入。** 值得在同一条长生成轨迹上问两个问题。第一，在平均读取的历史位置数相同时，把更多预算留给不确定的生成步，能否减少关键 token 的预测偏差？第二，在 Inkling 的同一物理层重复执行时，前一遍挑出的位置能否覆盖后一遍真正依赖的历史，从而省掉一次全历史筛选？第一个来自 RoCoKV，第二个来自分享讨论，专门检验 Inkling 的共享核心。T61 登记为 `DEFERRED`。由 T53 的整轮剖析和 T60 的长输出任务占比决定是否启用。[任务台账](docs/07_tasks.md) · [RoCoKV v1，§2–3](https://arxiv.org/html/2611.25433v1)

**论文实际测到了什么。** 算法把上一步采样分布的归一化熵做平滑，让高不确定性步骤保留更多 token。另一路用最近 8 个归一化 Key 的合成方向，降低与它相似的历史 Key 的候选分数。vLLM 插件仍保留完整 KV 页，每步先遍历历史 Key 打分，按 KV head 选位置，再对选中位置计算注意力。预算 512 的 A40 实验使用 R1-Distill-Llama-8B，AIME25 的 batch 为 16，延迟从 196.2 降到 154.5 秒，总吞吐从 247.3 升到 341.3 tok/s。独立的质量实验中，AIME25 最大报告预算下 Llama-8B / Qwen-7B 的 pass@1 仍比各自 Full-KV 低 7.5 / 5.0 个百分点。论文没有给上述 512 性能臂配对的正确率与输出长度。这些数据支持试验自适应读取，单流等质量提速和释放显存均需各自的实测证据。[原文 §2.2–2.4、图 4、表 1–2](https://arxiv.org/html/2611.25433v1)

**v3.0.43 复核（读完正文 §1–5 与附录 A–D 后的限制）。** ① 预算 512 的性能表（196.2→154.5 s、247.3→341.3 tok/s）按“延迟 × 吞吐”反推，RoCoKV 生成的 token 数约比 Full-KV 多 8.7%（推断），两边不是同一段输出；② 表 2（预算 128）里冗余项单独使用在 AIME25 上两个模型都是 0%（附录 A 在预算 256、n = 1 下为 6.67%），反向大幅变差，收益主要来自“不确定性 + 冗余”一起，附录 A 的 thought-level 变体在 GSM8K / AIME25 上更差（78.09 / 80.59、3.33 / 6.67）；③ 主表与最佳 τ 列一致且不同数据集差异大（AIME25 6.67–14.58），超参像是在测试集上选的；④ 附录 D 承认依赖少量超参；附录 C 的 CUDA 图技巧（短路、每请求预算张量）是 vLLM 的，不适用于我们的固定三遍引擎，但“同一 launch 内前缀 k 可不重排”值得借鉴；⑤ 论文采用采样熵，T = 0 时恒为零（与 STRATEGY 现有说法一致）；⑥ 附录 B 的 layer-wise 预算分配在 GSM8K（512）与 Full-KV 持平：79.15 对 79.23、85.75 对 85.22（设置与正文不同：温度 1、窗口 32）。以上都不改 T61 的停止条件。

**本机已有反例。** T28 在长输入末端的少数位置做过 F16 只读探针。128K 上即使逐查询头按真实注意力质量挑出最好的一半远端 64-token 块，平均漏失质量为 0.0163，最差为 0.3688，局部注意力输出的最大相对误差为 0.0983。固定块策略已记为 `NO_BENEFIT`。T61 改测长**生成**过程、token 粒度和按步分配预算。基线必须保留 Inkling 的相对位置 bias、sink 与逐遍 KV。[T28 原始分布](tools/t28/results/summary.txt) · [模型结构](docs/01_model.md)

**第一步，在全读轨迹上估计上限。** 用固定三遍的 A1 做单请求 plain decode。取真实长推理、代码修复和多轮工具任务，按总上下文长度配一组长输入短输出。首轮只筛当前回答中已生成、落在近窗之外的推理 token。完整输入（含工具返回）、sink、最近 1024 个位置及当前行全部保留。记录保护和实选的远端位置数，候选不足时走全读。只考察 8 个 global visit，40 个 SWA visit 沿用原窗口。先用可容纳的 F16 配置核验 dense 重建。现有探针遇到 KV8 会报错，进入 FP8 前须按位置和 KV head 校验 scale、解码值及重建的 attention 输出，随后在相同存储格式内配对。T28 汇总表不足以重建逐 token 数据。[探针读取边界](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs#L1167)

| 只读回放要回答的问题 | 对照与判据 |
|---|---|
| 理想排序能保住多少注意力？ | 用真实注意力分数计算逐 Q-head 的保留质量上界，再计算三个 Q-head 共用一份位置表时的上界（按三头总质量选，逐头报尾部）。另算选中位置重新归一化后的局部输出误差。按任务、遍数和生成阶段保留分布及反例 |
| 值得按不确定性调预算吗？ | 首个打分器按每个 Q 头绝对值最大的固定数量维度近似 Q·K，保留位置项，在 KV 头内聚合非负权重。固定打分器，比较固定预算、仅滞后熵、仅冗余降权、两者结合，以及反向或打乱熵的负对照。按任务家族拆分开发与留出集，冻结阈值，配平各臂实际选中的平均远端 token 数。贪心采样的分布熵恒为零。若改用温度 1 的原始 logits 熵，单列口径和有效词表，把归约计入耗时 |
| 后一遍能沿用前一遍的位置吗？ | 物理层 11 和 17 分开，在同一 token、同一 KV head 下对照每遍重选和沿用前遍位置，两者都用本遍 Q/K/V 重算。比较集合重合率、保留质量、局部输出误差及省去的打分工作。复用有信号后，再检验已完成遍的 hidden-state 余弦变化能否触发有效重选。预算随遍数增加或减少都交给数据裁决 |

只读探针观测的是全读模型在同一前缀下的局部敏感度。要测后续 logits KL 和首个预测翻转，另取冻结前缀，仅在一个 global slot 替换一次注意力输出，从该处跑完剩余网络，与同前缀全读配对。连续生成的误差累积和实际停止长度留到闭环实验。[探针实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling/probe.rs#L530) · [论文消融](https://arxiv.org/html/2611.25433v1#S3.SS4)

**第二步，用整轮上界决定是否写 SM89 kernel。** 从实测轨迹逐步、逐 visit 累加可省时间，除以这些任务的全部 decode 轮次总时间。跨遍复用只计层 11/17 后两遍可能省掉的筛选时间，算相对每遍重选的增益。整套候选与全读比较时要扣掉首遍筛选及剩余各遍的读取成本。长输入短输出落不到可筛区间的轮次也进入分母。即使乐观上界也达不到目标负载 3% 的整轮收益，或留出集在同预算下既没有更低误差，也没有达到既定误差范围的更便宜策略，就结案。

通过后先测一个 global slot，分别量扫描 K、打分写回、top-k、排序/gather、精算和回退的实际耗时与显存读流量，再用无 profiler 的整轮 A/B 查净收益。只有扫描主导时才试低维 Key 索引配现有 FP8 KV，计入构建、逐 token 更新、常驻字节及召回损失。候选与同机最强可用配置做闭环对照，记录真实停止长度、重复工具调用、正确交付和带失败惩罚的用时 `L_D`。采用门沿用 §4 的速度候选标准，自主成功率差的单侧 95% 下界至少 −2 个百分点，`L_D` 至少下降 10% 且区间支持改善，关键故障回归通过。[任务验收](#task-evaluation)

**推测解码另验。** 若热点在 DSpark 草稿侧，可仅改草稿、保留全读目标验证，重验 T45/T50 的同 seed 输出，再看接受率和整轮用时。若稀疏化目标验证，则另立 N2 候选。当前多行图在整批前向后才得到各行 logits，后一行的注意力取不到同批前一行的目标熵。逐 token 滞后目标熵的首版限于 plain。若要保留多行并行，须另定义与打包无关的策略，例如按固定绝对位置分段，从上一段末已提交的熵决定整段预算，跨段时拆批。拒绝行不推进状态，以采用相同分段策略的 plain 为参考，覆盖不同 k、拒绝后续写与中途停止。低熵下重复犯错另由 T60 的任务判分识别。[多行验证与提交边界](https://github.com/lkyprogramer/inkling-4090-engine/blob/6d735ca80b4798a7c7e043257e217134e8fe2225/crates/model/src/inkling.rs#L1069)

<a id="models"></a>

## 6. 循环模型研究：找出多一遍具体解决了什么

网络的遍数 R、模板里的 reasoning effort、允许的输出 token 和外部工具轮次是四个变量。减少思考文字可以改善墙钟，但不代表省掉了一次 core 计算。首要科学问题是：对于同一题目，额外一遍能修复什么错误，其贡献通过哪些状态到达输出，这些信息能否更便宜地获得？

| 假设与先验 | 可推翻它的最小实验 | 结果怎样改变决策 |
|---|---|---|
| **按题选深度。** A4 是独立的 VarLoop 权重，后段 midtraining 按 1∶2∶6∶2∶1 采样 R1–R5，posttraining 为 R3。T32 对 40 个 prompt 的浅读出与 R3 的 top-1 一致率，A4 R1/R2 为 90.2%/93.5%，A1 为 70.6%/76.4%。既有 A4 R2 plain 184.5 tok/s 低于 A4 R3+DSpark 200.2 tok/s | 复用 LPW01 的 128 题，同时做 native R1/R2/R3，各自从头建立合法历史。按任务家族记录浅错深对、浅对深错、同对同错、输出长度、资源及难度。用离线 oracle 算可选难度策略的上界，再测仅能读取请求前缀的预测器。浅读出只能做信号诊断 | 按题选深度受 T35 的 AD-G0 约束，门槛是固定 R2 至少达到最强无损配置的 1.10 倍，或叠加方案能预测至少 10% 收益；T33 继续暂缓。T34 固定 R3 的精确自推测另按接受与 verify 成本裁决，保留原 NO_BENEFIT。若深度有独立质量信号，先做固定深度实验。逐 token 改深度还要定义过去缺失的 KV/卷积如何补算或近似。[T32 原始信号](tools/t32/results/report.txt) · [任务实测与状态](docs/07_tasks.md) · [VarLoop 模型卡](https://huggingface.co/thinkingmachines/TML-d24-varloop-research) |
| **多出的遍数在重定向检索。** Ouro 的 Cross-Loop Query Handoff 在合成两跳、浅错深对的条件子集上有明确效应，自然问题的迁移较弱。Inkling 的 controller 为 Q/K/V/FFN 提供独立干预位置 | T15/R11 先在物理 global core 层 11 或 17，对同位置同头做后遍 Q→前遍替换、反向冻结；分别对 K/V/FFN 做匹配对照。设 identity、同长度错配 donor、已给桥接事实及普通代码题负控。先看固定前缀，再看自由生成，报告**全样本净修复**。v3.0.46：原文的保留率里复用首遍 K 为 0.72 / 0.54，复用 V 为 0.01 / −0.62，所以先测“只复用 K，V 按遍算”，再测 K + V | 若仅在事后挑选的“深层恰好正确”或只在单个 token 排名上显著，到此结案。若自然任务也有稳定作用，才把该端口列作训练或压缩候选。[Ouro 的原始干预](https://arxiv.org/abs/2610.34639v1) · [针对 Inkling 的可解释性研究](https://www.goodfire.com/research/interpreting-inkling-2-mini/) |
| **二维推测能复用跨遍工作。** 2DSD 的公开 Inkling varloop 在 H100、batch 1 以官方 plain 为基准报告 3.71×，表中官方 MTP 为 2.77×。Inkling 路径使用每遍独立 KV。L40S 支持说明不能给出本机倍数 | 对 R3/R7 先做同身份的一维最强草稿对照。冻结候选树与 parent/position/loop，计每专家实际行数、padding 后 tile、early-coda 成本、成功提升的节点、拒绝废算、临时 KV/conv 和显存峰值。以真实提交 token 计算乐观节省。过上界门才做 ≤8K 的有限原型 | 测兄弟节点隔离、推广节点的历史、回滚后继续、固定目标的 token/采样合同。跨遍合批若只提高占用但整轮更慢即停止。把自蒸馏草稿和修改目标 KV 分成独立实验。[2DSD 源码与结果](https://github.com/SqueezeAILab/2DSD#results) |
| **跨遍共享远历史 KV。** Continuous Depth Batching 的附录 E 在相同 GSM8K 对照中，single-slot 使 Ouro-1.4B 从 78.09% 降至 0.23%，Huginn-3.5B 从 30.93% 到 32.52%。效应依赖模型与 prefill/decode 定义（v3.0.43 补充：CDB 作者注明复现不出 Ouro 原文的 78.85%，可能因原文只在 decode 共享；Huginn 用 single-slot 反而更好。v3.0.46：同表还有 first-then-shared，Ouro 72.40%（384 KiB/token，基线 768）、Huginn 32.83%，这是臂 C 的形状；KV Replay 2611.19446 显示共享须训练与推理同拓扑，只在推理时压缩会塌，[核实](research/20261201/review.md)） | 按 R4 在 ≤8K 比较 A/B/C。A 为 per-pass 基线。B 的核心全局层由末遍持久写远历史，早遍保留本遍最近 W 个位置，含 query 自身，`cut = pos − W + 1`。W 从 {1, 8, 16} 选且至少覆盖最大在途行数。conv 按遍独立，首轮只在 decode 共享。C 让核心全局层后遍读首遍的 K/V（含当前 token），跳过相应 K/V 投影和卷积，SWA 仍按遍独立。先做逐 token 因果参考，再测 chunk、SWA 环绕、多行拒绝和兄弟隔离。按层、遍、距离比较 KL、检索及自然任务 | 两个 core global 若各三遍远历史合并，可减少唯一存储。每个 Q/attention 仍需执行。质量下降或没有实际容量/用时收益则停止共享。训练过的共享 KV 拓扑应另立权重身份。[CDB 的共享实验](https://arxiv.org/html/2608.09444v2) · [R4 的固定窗口核实](research/20261130/loop.md) |

T58 先做 LoopCD-Hidden 的 L0/L1 与早退 margin 测量，保持 decode 路径。L0 的 `cos² < 0.25` 或 `ω* < 0.1` 时暂缓。L1 要求 A4 R2 的一致率至少 0.967、KL mean ≤0.005。早退只有在失配率 ≤1% 时平均遍数 ≤1.6 才继续。即便通过，仍需与现有 R3+DSpark 比较整请求收益。[T58 合同](docs/07_tasks.md)

### 两种训练规模和一个部署出口

**M1 用来判断机制。** 串行核实 vlen 基础臂，冻结生成器、模型、初始化、数据顺序、优化器、更新数和预算。每臂至少 8 个配对种子，以 k3/k4 的 CE 学习曲线下面积和达到阈值的步数筛选。OOD 继续作诊断，另设单 query、打乱 query、自由滚动与无答案泄漏检查。T37 比较正确身份替换、错配、清零、匿名追加、同参数无状态支路。训练器有 AdamW/Muon，T38 的 Gram/diagonal-Gram 更新尚待实现。先在 CPU 小参考验证按 visit 分离的梯度及求和重建，再比较 AdamW/Muon × sum/Gram，配对 diagonal-Gram 和学习率控制。分别报告匹配 token 的样本效率与匹配 GPU·h 的计算效率。筛选信号经独立任务确认后，才考虑 A4 可行性探针。[M1 筛选合同](docs/06_loop_research.md) · [M1 训练器](tools/m1/m1_train.py) · [LoopTitan](https://arxiv.org/html/2611.34821v1) · [LoopFold](https://arxiv.org/html/2610.35556v1)（v3.0.46：没有 GPU·h 对比，1.20 ZFLOPs 处 vanilla 更好）

**T52 用来判断深教师是否值得。** 先做 LPW00、LPW02 的 packed backward/成本探针和 LPW01 深度信号，两道实验入口通过后才训练。A4 冻结，core 6–17 的 Q/O 显式叶子 LoRA r8，约 1,032,192 个参数。测 256/512/1024 token 的完整训练步、保存重载和实际峰值，建议至少留 2 GiB 设备余量。单独采集贪心教师标签，按题配平续写长度。首轮包含 B0 原底座、S11（R1 教师→R1 学生）、W31（R3 教师→R1 学生）和 W33（R3 教师→R3 学生）。先按等有效目标 token 筛，再按相同题 ID、顺序、更新次数确认，分别报告预算。正式 H1 主检验仍为 **R3 评测时 W31 对 S11**，W33 供比较相同教师在不同训练深度的结果。目标至少 512 题，128 题的先导只用于判断方向。基座重跑两次量噪声，首轮后评估只替换第 1 遍、第 2–3 遍及全部遍。S11/W31 各 ≤2 GPU·h，前置、采集、各臂与评估合计 ≤10 GPU·h。H1 成立后再做 sidecar 与 Rust 接入。[现行 T52 台账](docs/07_tasks.md) · [原实验合同](https://github.com/lkyprogramer/CodexGame/blob/e32bcb10e410d559d6a4fde5deb264e82d433241/docs/Inkling_T35_LPW_Exploration_v1.md) · [Preference Write-Back](https://arxiv.org/abs/2611.33468)

**行为训练以真实失败为入口。** T59 排除协议归因、T60 稳定复现反复检查后，先比较显式采样/effort 和影子恢复策略，再考虑一个 Prime v1.1 同机候选。其发布材料中易循环子集的降低是 v1.0→v1.1；长 Agent 结果与我们的基线、独立任务和环境均不同。先做同参数归因，再比较各自冻结的合理配置。若仍有可复现失败，可借 AntiDoom 思路，从第一个已证实的无进展分支构造偏好对，用真正修复同一任务的替代轨迹作正例；保留“重复运行测试恰好必要”的反例。若只学会早停、失败率增加或无法定位有效偏好，停止该臂。[Prime 模型卡](https://huggingface.co/nokeepai/Inkling-2-Mini-Prime) · [Prime 发布记录](https://github.com/nokeepai/inkling-2-mini-unbound/blob/d1f897b66663aec0dc9355e16851f0936b9b907c/package_v31/RELEASE_NOTES.md) · [AntiDoom 的训练方法](https://www.liquid.ai/blog/antidoom)（v3.0.46 限定：Prime 在 t = 0.6 的降幅区间为 [−27.3, 0.0]，单独不显著，发布门未全过；AntiDoom 没有 rollout 验证；T60 的第一个行为候选改为 pi-adapted，见 [核实](research/20261201/review.md)）

### 如何产出一个值得保留的新模型

| 阶段 | 具体产物与对照 | 停止条件 |
|---|---|---|
| 找到表示瓶颈 | 先由 T53/T60 定位受限阶段和长度桶，再由同版本算子剖析与逐张量抽样确认具体张量族。导出逐张量类型/字节、按遍和角色的激活/路由分布、实际专家 top-8/9 margin；校准集和盲测集按任务家族分开 | 估算释放的字节既无法支持目标长度/草稿，也无法改善实际关键路径，暂缓低位化 |
| 先做 PTQ 对照 | 固定原始 checkpoint/revision 与 tokenizer。从同源资产派生逐张量混合配置，单次改变专家、Q8 投影或 head 中的一族。比较原底座、同精度重打包、PTQ 候选。原生发布已包含 NVFP4/MXFP8，升 BF16 的副本只作算术参照。校准覆盖各遍和长短上下文、thinking/final/tool；保护 router/controller 等敏感张量并用消融检验 | GSQ-RCO 的 T31 保持 DEFERRED，明确出现容量或低位机制研究需求后，才用已有 IQ/K 类型资产在相同 llama.cpp 构建作质量/容量筛选；只有明确的时间或容量收益才投入 Astral 格式加载器和 kernel。Shifter 改表示的方案先做单矩阵同形状实测。[同模型 GSQ-RCO 资产](https://huggingface.co/ISTA-DASLab/Inkling-2-Mini-GSQ-RCO-GGUF) · [AWQ](https://proceedings.mlsys.org/paper_files/paper/2024/hash/42a452cbafa9dd64e9ba4aa95cc1ef21-Abstract-Conference.html) · [Shifter](https://arxiv.org/abs/2611.33080) |
| 选择训练与修复 | 在 PTQ 有真实收益但质量退化时，依次比较 PTQ、同数据离线蒸馏/小 adapter、必要时再做量化感知训练。记录教师与学生身份、每遍误差、router 翻转、拒绝、free-run 失败。单卡用冻结量化底座分阶段生成标签、反传和评估 | QLoRA 和 OnlineQAT 分别提供低显存适配、学生分布下修复的方法；能否在本实现穿过 packed MoE 反传，取决于全程显存、梯度、反量化和上下文长度实测。没有超出更便宜消融的独立增益就停止。[QLoRA](https://arxiv.org/abs/2305.14314) · [OnlineQAT](https://arxiv.org/abs/2610.09346)（v3.0.46：1.7B dense、8 GPU，作者不主张因果与计算效率，W3 增益主要来自 GPQA-D，W2 只 +0.44） |
| 导出与采用 | 首先保存可回放的 sidecar（底座 SHA、目标张量名/shape、rank/scale、参数、训练配置、数据拆分/许可证和转换器提交）。比较原底座重导出、无操作 adapter、训练框架 live adapter、合并/重量化文件及 Astral 重载。锁 tokenizer、模板、R、KV、采样、草稿版本和产物 SHA | 导出层、Rust 路径和任务均过门，再纳入候选模型目录；保留上一个稳定模型/二进制的精确组合以便回切。换目标后重新标定草稿接受和最优 k。记录一次性训练/校准 GPU·h；若每成功任务节省量为正，用同一资源单位计算摊销所需任务量 |

<a id="roadmap"></a>

## 7. 单卡执行顺序、预算与里程碑

> **v3.0.169**：主线重心转向 Qwen4-35B-A3B 接入。GPU 顺序和暂停项以 [Qwen4 接入评估 §7](research/20261204/qwen4-review.md#7-计划调整与排期) 和 07 的当前顺序为准；下表保留作 Inkling 线的历史排期。

下表保留原定窗口顺序与预算。v3.0.50 已登记 T37-A 的 NO_BENEFIT 和 T53 队列启动，T38 仍为 NOT_RUN，其独立预注册或结案以台账为准。CPU 准备可以并行。GPU 运行沿用实验室窗口、驱动守卫与 M1 → T53 → T52 前置探针的顺序。

| 阶段 | 交付与依赖 | 何时停止或前进 |
|---|---|---|
| 立即，CPU | 核对 M1 后继队列、脚本身份与外层负控。[T63-A](docs/07_tasks.md#t63-foundation) 只做 T62 与 T53 的清单、回执、归档与离线复算（v3.0.54）；真实 pi 的 8 题 tiny、工具初态、独立 verifier 与 KVX-00 逐轮账本归 T60。T53 准备双版本和输入锁。T54 读旧输出、T55 核查已观测动作覆盖、T56 的复制类轨迹准备也可并行 | 补齐身份并验证负控制。T53 的性能准备可独立推进 |
| 窗口一，M1 | 先确认 vlen 八种子结果，再用单 GPU 进程配对筛 T37。T38 的梯度参考和更新实现就绪后再配对。保留各臂有效预算、泛化及计时 | 以训练退出码、guard 返回码和种子验收确认完成。筛选有效结束或到停止线后交回 GPU 窗口 |
| 窗口二，T53（已完成，v3.0.54；墙钟约 4.1 h） | 约 2 GPU·h 为原估算，按第 5 节固定长度/版本交替。交付每桶重复结果、占用、当前热点和一次 K18/K13 投入判断 | 旧控制臂/当前运行不可比、某长度 OOM 或波动盖过差异，单列该桶；不借别的运行填数 |
| 后续既定模型窗口，T52 | T53 后做 LPW 前置。没有合格深度信号或 packed backward 时结束此方向。数据、教师和候选的生成与训练分时用卡 | LPW01/02 及教师采集计入 ≤10 GPU·h 首轮总额。入口通过后使用剩余额度筛选 S11/W31/W33 并测 B0 |
| 条件性性能窗口，T54–T58、K20–K25 | T53 刷新热点和各方向的收益上界后再排具体 GPU 窗口，保留 T52 LPW02 的预定顺序。v3.0.74 的次序：K24 的 G2 → LPW02 gap3x → K25 第 0 步（零 GPU，可提前）→ T54 → T55 的 W（fixed-k 成本与 32K–200K 逐轮日志）。v3.0.75：K24 PASS，gap3x G2_PASS。v3.0.76：共享检出已更新到 `8e8c033`；K25 第 0 步过门；LPW02 按合同结案为 PASS（带偏差），R2 / R3 计时按合同不跑。下一步依次是 K25 第 1 步（NVFP4 专家 kernel）、T54、T55 的 W；LPW03 的教师合同在 CPU 上并行准备。v3.0.78：K25 PASS（decode 1K +2.9%、64K +2.2%，fork main `43de30f`），wo / Q8_0 专家余量 DEFERRED；LPW03 教师合同已冻结（T0 待写）。下一步 T54 → T55 的 W → LPW03 T0。v3.0.79：T54 离线门 PASS（C1K 首位匹配 1.072×）；T55 的 W 与 LPW03 T0 已在 4090 排队，之后写 T54 的 C1K kernel（只影响采样请求）。v3.0.80：T55 W VALID，DFlash2 的 chance 截窗策略离线 +4.5% ~ +16.4%，判 IMPLEMENT；C1K 已在 fork 分支提交。下一步依次是 LPW03 T0、C1K 端到端门、T55 chance 策略的实现与实测 A/B（贪心请求，对 Pi 的 T = 0 配置有效）。 v3.0.81：当前队列后先做 K22-A 第 0 步（预填注意力，约 15 min GPU），再 LPW03；K23 第 0 步零 GPU；K18 张量核版、KV4、块扩散保持 DEFERRED（[核实](research/20261202/review.md)）。 | T56 等待复制类轨迹。T54/T55/T57/T58 及内核候选各按台账的证据门决定继续或结案 |
| 独立质量窗口，T59 → T60 | CPU 已准备好后，在不抢占已约窗口的时段做真实 HTTP、8 题 tiny，再上 30 题 screen。tiny 双臂每次 60s 执行 + 30s 验证，上限 24 分钟；screen 双臂每次 300s + 60s，上限 6 小时。装载、准备和取消清理另计 | 协议门过后冻结新基线身份。先得失败分布与完整时间分解，然后只筛一个最可能改善总用时/质量的候选。区间和样本仅够筛选时，不宣布默认配置 |
| 确认与采用 | 在开发集锁定一项候选，盲测样本数按拟证明的质量界和任务聚类预定。原案 100 题双臂的示例上限约 22 小时，含每次 60s 验证；实际效力不足可结束为证据不足 | 重算整套组合、跨关键任务族回归、端到端与资源账本。只有确认达到对应合同才发布“适用哪些负载”的推荐。训练、评测或服务变更另行执行 |

**新论文怎样进入实验室。** 每次只提一个可推翻的问题，登记论文版本和作者实现的 commit、目标模型/精度、硬件、并发、分母及最强对照。沿源码核验 Inkling 所需的张量、状态和算子；给出一个可在 CPU、小模型或单 slot 上运行的判别实验、一项反例和停止线。用原始论文结果提出假设，在 29 上以同身份配对给出结论。负结果保留可重新开启的条件，例如新任务分布、可用显存、草稿接受或合法状态定义发生了变化。

**长期工程交付**是按模型身份和负载分桶的性能/质量前沿。每个点属于可重建的一组权重、引擎、草稿、最大上下文和策略，附其质量、预算内完成率、时间分解、峰值显存和负结果。新版本每次只向前沿加入验证通过的点；旧点仍可重放。这样可以看出某个新模型是否值得为它维护 kernel，也能看出一个速度较低的配置是否因为更少返工而更快交付。

**下一轮研究问题由数据选择。** 轨迹显示 GPU 时间占主导，就继续压缩真实热点；同一证据在多轮反复重算，就推动前缀状态复用；在协议正常时仍有成簇的模型失败，就投入行为或深度训练；已经达到质量目标却放不下有用草稿，才把下一笔预算给量化/缓存。每轮保留一个低成本、可被否定的机制探针，只有在小模型、单算子或离线 oracle 的上界与因果对照都成立时才扩大。当前的 29 快照、源码审计和论文支持这些试验的排序。新的任务成功率、训练收益、组合提速和长期可靠性均待上述窗口给出结果。
