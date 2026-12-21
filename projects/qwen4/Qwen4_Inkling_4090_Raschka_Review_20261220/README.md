# `inkling-4090-engine` 深度技术复盘与下一阶段演进反馈报告

2026-12-20 核实修订。Qwen4 的主验收入口是 **Mac 上实际使用的 Pi，默认 `xhigh`**。29 提供推理引擎和历史实验，`high` 用作对照。以下把正确完成一次 Pi 任务的总耗时、单流 decode、一次冷预填和多会话排队分别计量。[Raschka 原文][article-web] · [文章归档][article] · [台账 v3.0.483][ledger] · [引擎源码][engine]

## 结论与探索顺序

| 问题 | 核实后的判断 | 下一项值得投入的工作 |
|---|---|---|
| Qwen4 推理到天花板了吗？ | [事实] 8K 无草稿约 4.29–4.39 ms/token，200K 为 4.85 ms/token。同一张卡上的 NInfer 在 8K 为 3.785 ms，双方权重格式有差异。已上线的六位流水 V1 在标准集省了 2.6% 的投机轮耗时，长文子集只省约 1%。 | [推断] 单流引擎先做 V2，保留 BF16，分别测 HC 多行投影和四流混合。宽 3–7 逐档测，按 Pi 实际轮数加权。§2.3 建议的合入线是 Mac Pi `xhigh` 每个成功任务总耗时至少少 2.0%，且配对区间上界低于 1。[同卡归因][dig] · [V1 门][v1] |
| Pi 用户的时间花在哪里？ | [事实] Qwen4 的 `xhigh` 公开读改夹具中，引擎占墙钟 93.3%。G3 的 8 道较重编码题、24 次 `xhigh` 尝试，模型占 3,337/6,924 s（48.2%），其余 3,587 s 在工具与客户端。 | 在同一 `xhigh` 档分别验收。轻量编辑测采样和追加预填。重任务同时计入失败和工具时间，按每次正确完成的总耗时排序。[Pi 采样明细][pi-r3] · [G3][g3] |
| Loop Qwen4 是否还值得测？ | [事实] 现有 v2.2 是无 LoRA 的 46 张量循环控制器。R03 的思考变短、墙钟变长。Q1 按预注册规则在第一段判 `NO_SIGNAL`。 | [推断] 现有权重与机制到此停线。保留参考实现作负控。新机制先在独立题源证明比等预算单遍及升档思考多做对题，再谈 T2/T3 的工程成本。[R03][r03] · [Q1][q1] |
| 原生 Inkling 还有哪些空间？ | [事实] VarLoop 已有深教师增益，LPW07 的主结果在**三遍评测**得到。固定三遍 Mini 直接改两遍则明显损伤 PPL。二者都没有给出可部署的 R2 加速幅度。 | [推断] 模型研究优先验证真 R2 的质量。执行器研究优先按长冷预填与长生成分桶。二维投机、KV 压缩和专家量化各自有重开条件。[逐遍对照][ink-depth] · [LPW07][lpw] · [Base 方案][base] |

### Mac 上实际用的 Pi

[事实] Mac 的 `pi` 入口运行 `@earendil-works/pi-coding-agent` 1.10.0，使用 `~/.pi/agent/settings.json` 和 `models.json`。默认 provider 为 `qwen4-4090`，默认模型为 `openclaw/Qwen4-35B-A3B`，`defaultThinkingLevel=xhigh`，模型将 `xhigh` 映射到 `xhigh`。客户端声明窗口 **204,800**、最大输出 **32,768**。`subagents.defaultModel` 指向 `qwen4-4090-bg` 下的同一模型。29 上实验用 Pi 的默认 `high` 只解释旧夹具的来源。

[事实] 在 Mac 用同一 Pi 可执行文件、相同模型公开字段和默认设置，向本机临时 HTTP 端点发两条合成请求。前台请求未加 `--thinking`，第二条显式选择后台 provider。两条均走 `/v1/chat/completions`，实际请求字段均为 `reasoning_effort=xhigh`、`max_completion_tokens=32768`、`temperature=1`、`top_p=0.95`、`top_k=20`，均未带显式 `thinking_token_budget` 或 `thinking_budget`。前台无优先级头，后台带 `x-astral-priority: background`。这次检查覆盖客户端请求生成，没有调用模型。服务配置含输出夹紧和默认思考预算 16,384。`xhigh` 描述思考档位，渲染后的可用位置、请求输出上限和思考预算分别起作用。[抓包方法][pi-capture] · [服务预算解析][api-budget] · [服务配置][serve-script]

### 核查基线与 29 现场

[事实] 工作树在 `4090-report@eb3bd81f`（v3.0.468）。另行读取远端 `4090-report@a5c85f90`（v3.0.483）补齐同卡诊断、V1 部署和 Glimmer 对照。引擎 `main@45822e9` 更新的是文档和示例。Qwen4 最近一次有回执的生产二进制来自 `9f075d4`。G3 的决策是继续以 Qwen4 为默认，Glimmer 的原生移植没有过门。[部署回执][deploy] · [G3 判定与盲评修正][g3]

[事实] **29 的只读现场回执，2026-12-20 02:44–02:46 UTC（北京时间 10:44–10:46）。** `nvidia-smi` 返回 RTX 4090、24,564 MiB、驱动 610.57.04。采样时全卡占用 20,290 MiB、利用率 99%。随后计算进程列表中的 `muse_glimmer_batching_worker` 占用 20,280 MiB。Qwen4 生产单元为 `inactive/dead`、MainPID 为 0。磁盘二进制 SHA-256 前缀 `b68e685583c2206c` 与部署身份文件相符，启动脚本哈希也相符，配置中有一处 `ASTRAL_Q4_Q6MMA_PIPE=1`。部署配置的上下文容量为 206,848，预填块上限 4,096。这些是指定时刻的进程与磁盘状态。该 worker 的吞吐、实验结果以及生产服务何时恢复均未测。[部署身份与开关][deploy] · [启动参数][serve-script]

[事实] 在 29 上按 `request_end` 的 boot 首次出现顺序从 0 编号，读取 Qwen4 生产请求日志末四个启动组。表中 tok/s 为服务端入队的输出数（`worker_enqueued_tokens`）除以 decode 秒数，ms/轮为 decode 毫秒数除以轮数，decode 占比的分母为 `begin_ms + prefill_ms + decode_ms`。复用率按复用 token 总数除以提示 token 总数，冷请求指复用为零。这四组全是采样投机，没有逐轮明细，也没有足够信息标识 Pi、门控或对比试验。各组分别列出，供判断计算成本。[历史聚合脚本][prod-agg] · [请求字段定义][req-fields]

| 启动组 | 请求数 | decode 占比 | decode tok/s | 输出 token/轮 | ms/轮 | prompt 复用率 | 冷请求 |
|---|---:|---:|---:|---:|---:|---:|---:|
| #26 | 1,330 | 95.6% | 339.1 | 2.76 | 8.13 | 97.9% | 2 |
| #27 | 298 | 96.9% | 342.8 | 2.72 | 7.95 | 98.4% | 2 |
| #28 | 595 | 96.9% | 348.9 | 2.73 | 7.84 | 98.4% | 3 |
| #29 | 69 | 55.0% | 345.4 | 2.86 | 8.29 | 71.3% | 33 |

[事实] v3.0.470 留档的 #19、#21 分别为 49、110 个请求，311、290 tok/s，其中 #19 有 1 个 greedy spec。新旧启动组的输入、复用率和输出轨迹不同，不能用前后两组之差估算 V1 的收益。#29 有 44 个 `length`，其中 15 个输出至多 1 token，44 个的输入都不足 190,000 token。这个样本不能用来认定长上下文尾部发生过 44 次空答。[历史聚合原始行][prod-raw] · [思考预算门][budget]

## 1. Raschka 的观察如何用于本项目

- **Qwen4 与混合注意力。** [事实] 文章在 DGX Spark 用 llama.cpp、Q4_K_M、8K 配置测得约 55 tok/s。30 层 Gated DeltaNet（GDN）和 10 层 Qwen Sparse Attention（QSA）是此模型的结构。文章关于全注意力的趋势来自作者的架构图谱样本。20B 是额外 n-gram 表的参数量。在 Spark 上按需读取省了 10.9 GiB，512/4,096 输入、各生成 256 token、6 次热跑的中位掉速约 5%/3.5%。4090 有独立显存、PCIe 和主机页缓存，本机的取舍应由压力门决定。[文章归档][article] · [本机表驻留压力试验][hostpark]
- **循环遍数与能力。** [事实] 文章用 VarLoop 研究权重、vLLM 0.35.0、4,096 输入、128 输出、B1、无草稿，每档 5 次中位。R1/R2/R3 是 14.7/20.6/26.4 ms/token。Saunshi 等的等算力训练实验中，12 层×2 遍与 24 层×1 遍的数学应用题为 34.3%/29.3%，推理原语为 51.2%/47.5%，闭卷问答则由单遍模型领先。论文研究的是训练过的模型。文章对 Model 7 的内部结构和未来 CoT 节省量保留了假设，无法据此确定 Qwen4 控制器的训练机理。[文章归档][article] · [Saunshi 等原论文][saunshi]
- **Harness 与任务评分。** [事实] 文章引述 AA 的 DeepSeek 在 Terminal-Bench-Science 约 41% 尝试撞上 1M 上限，30.48% 与 46.5% 来自不同 harness。原生 Coding Agent Index 又是另一组测试。压缩、工具和任务分布同时变化，独立的压缩收益未知。对本项目，可迁移的是同版 Pi、同一组题、同一工具、相同预算的配对方法。比模型吞吐时也应固定硬件、目标权重、采样和草稿。[Raschka 原文][article-web] · [本机 Pi 对比][g3]

## 2. Qwen4 的单卡余量

### 2.1 无草稿、采样投机和用户墙钟的分母

[事实] 生产格式的 plain 每步估算读 **2.666 GB 权重**，另有约 0.126 GB 的 GDN 状态读写。QSA 只取 2,048 个位置，所选 FP8 K/V 约 0.021 GB/步，F32 索引键扫描随上下文由 8K 的 0.010 增至 204,800 的 0.262 GB/步。仅 QSA 的 K/V 加比例因子占 10,400 B/token，在 204,800 约 2,031 MiB。整条会话还包含索引、循环状态、草稿和工作区。每卡可用容量取决于这些项的同时峰值。[逐项字节账][census] · [显存规划与多会话计价][multi]

| 负载 | 已观测结果 | 怎样解读余量 |
|---|---|---|
| Qwen4 B1、greedy plain，GPU argmax | 8,192 三种文本 4.285–4.392 ms/token。204,800 单文本 4.849 ms/token | [推断] 按该格式、上述字节量和实测顺序读 945.9 GB/s，理想单步为 2.985/3.251 ms，约 335/308 tok/s。实际约为理想吞吐的 68–70%/67%，分别约 228–233/206 tok/s。这是字节模型的乐观参照，忽略依赖、访存利用率和图外时间。[W59][w59] · [字节账][census] |
| 同卡 NInfer，无草稿、每档 3 次、各 256 个输出 | 8K/32K/128K 为 3.785/3.851/4.078 ms。8K 与 Astral 热身后 4.284 ms 差约 0.50 ms。三档相对 Astral 较快一次的吞吐领先 12.3–13.3% | [事实] NInfer 实际权重为 **2.340 GB/步**，HC 用 Q8_0。两边取同一文档前缀，NInfer 的模板多 23–46 个 token，使用不同格式的 n-gram 表。按 CUPTI 分项估算，约 0.20 ms 来自 HC 格式差异、0.17 ms 来自内核结构及效率净差、0.10 ms 来自图外主机往返。追平这组计时还要同时过质量门。[同卡三次测量][ninfer] · [逐 kernel 归因与修正][dig] |
| DFlash2、单流 | HX53 的 32K/200K 文档各 12 问×2 轮，greedy 为 297/274 tok/s。短合成集合为 680 tok/s，另一次 Pi 主会话中位为 299 tok/s | [事实] 这些数字跨任务、跨版本，文档问答早于 Lookup 上线。投机每轮可提交多个 token，因此 plain 的 335/308 也不限制同路径的投机输出数。[HX53][hx53] · [历史基准口径][qbench] |
| V1 小矩阵四级流水，同一套服务器标准集 | 两臂各 549 个请求、94,291 轮。8.807 → 8.579 ms/轮，配对比 0.9741，95% 区间 [0.9738, 0.9745]。贪心 420、思考 105、长文 24 个输出均逐 token 相同 | [事实] 32K/200K 子集只省 1.0%/0.8%。宽 8 的 kernel 时间总和少了 448 µs，图内跨度只少了 256 µs，共享专家与路由专家有重叠。V1 的增益已经计入当前部署基线。[V1 原始门][v1] · [HTTP 与部署][deploy] |

[事实] 改精度时还要保留任务质量门。HX37 的 think 是 97→92，未过 EQ2。HX40 是 greedy 356→342 未过 EQ1，其 think 94→92 过门。低 NLL 差异不能代替这两项。[HX37][hx37] · [HX40][hx40]

[推断] 对 **8.0 ms/轮、每轮提交数固定** 的负载，decode 吞吐提高 5%/10%/20% 分别需要从关键路径净省约 **0.38/0.73/1.33 ms/轮**。这些数值给出了达到相应吞吐增幅所需的节时量。若模型用时减少 10%，工具工作量及任务结果不变，G3 `xhigh` 的整组墙钟约少 **4.82%**（3,337/6,924 s），`high` 是 **3.15%**（4,804/15,239 s）。两组题目范围不同。原稿给出的“还有 10%–50% 端到端”没有本机依据。[G3 时间拆分及方法][g3] · [verify 分项][verify]

### 2.2 优化顺序与停止条件

[事实] Glimmer G3 完成后仍以 Qwen4 为默认，已达到原方案重新评估 V2 的条件。是否进入部署由 Pi 任务和服务器门决定。[重开条件 §7][gap-plan] · [G3 结论][g3]

| 顺序 | 已有证据 | 下一次怎样判定 |
|---|---|---|
| **V2，BF16 HC 多行投影和混合** | 8K 固定形状下，HC 宽 1/4/8 为 0.93/1.37/1.50 ms。已有 W56 的通用双缓冲 `NO_GO`。V1 改进的是六位小稠密矩阵。 | 按 §2.3 分测 dz 投影与四流混合，逐档测宽 3、4、5、6、7，以宽 1、2 检查回归，宽 8 检验计划估算的 0.3–0.6 ms/轮。按真实 Pi 轮数加权后，须同时过逐位等价、549 请求服务门和 Mac Pi `xhigh` 每成功任务总耗时门。[V2 计划 §7][gap-plan] · [W56][w56] · [当前 CUDA 实现][hc-kernel] |
| **V3，路由专家** | 宽 1/2/4/8 每层平均访问 8/14.2/24.4/36.9 个不同专家。宽 8 已按并集读取，约 1.890 GB，实效约顺序读的 74%。 | 固定真实路由，测不同重叠度、gate/up/down 的字节与耗时。宽 8 达到 90% 效率才可能接近计划的 0.4 ms，代码/工具样本的路由和宽度决定实际收益。与 V2 每项单测后再测组合。[verify 分项][verify] |
| **S4 设备侧选 token，随后才考虑 V4 QSA、S2 GDN** | v3.0.477 固定形状测得 verify 图外约 0.27 ms，包括 argmax、回滚和同步。采样还有候选回传、主机建分布和少数整行回退。单步 greedy 的多块 argmax 在同卡只省 0.026 ms。 | 先拆 Pi 采样的候选拷贝、同步和回退时间，保证停止、随机状态、流式工具输出与拒绝提交一致。0.27 ms 是该次测量中整段可动的上界。QSA 先分离宽度增长中的额外 KV 读取。GDN 再测 conv/prep/state 合并。维持 BF16 HC 为默认，通用 Q8 组合臂曾让 verify 慢 1.5–2.1%、冷预填慢约 10%。[图外归因][dig] · [A0 反证][a0] · [采样候选回读][cand] |
| **长上下文索引和冷预填，按 Pi 任务占比开启** | `IDX_K16` 两次 200K 服务门 ms/token 约少 2.1–3.7%，HX54b 在 32K 慢 1.8%，也没过短请求门。W59 的 0.27 ms 来自固定形状。服务路径同二进制开关是 4.781 → 4.665 ms，输出已有差异。204,800 冷预填 GPU 15.79 s，HTTP 首 token 16.19 s。 | 索引为 B 类，等 100K+ 占主要代价再评估。跨长度须定义历史块格式、回退、停放恢复与重建。冷读或大追加占主导时才试 GDN 的 C16×V32 单形状，含状态回写的 4,096 块目标 ≤0.463 ms。6-bit 解包重叠、QSA Union8 各自测数值和关键路径，再看全请求。Seppia 的 224K 数字是作者条件下的数据。[HX54b][idx] · [W59][w59] · [冷读剖析][w60] · [单形状准入门][prefill-plan] |

[事实] W63 在特定 plain graph 中测到设备并集空闲约 75 µs，W61 的窄 verify 暂未发现单项超过 0.2 ms 的逐位等价机会。这限制了靠删 launch、做全模型 persistent kernel 的收益。权重预读已存在，图级 DRAM 计数也未显示预读增加字节。Inkling K19 只验证过 L1 no-allocate。Qwen4 的 L2 驱逐策略需要独立 miss/DRAM/墙钟证据。GDN 快照部分复制在旁流，固定地址的 graph、部分接受和拒绝恢复都会约束双缓冲方案。两项均排在 V2/V3 之后。[W61][w61] · [W63][w63] · [同卡计数][dig] · [K19][k19]

### 2.3 Qwen4 V2 验证方案（Mac Pi 默认 `xhigh`）

[待验证] **建议合入线为每个成功 Pi 任务的总墙钟至少减少 2.0%。** 用下述 8 道 G3 `xhigh` 题裁决，要求 V2/V1 耗时比 ≤0.980、配对 95% 区间上界 <1、通过数不降。两条 CPython 会话另验短编辑和长读入，两类任务各自出数。2.0% 是本次提出的工程取舍，现有回执尚未测过 V2。

**基线与候选。** A 为已部署的 V1 配置（`9f075d4`、`ASTRAL_Q4_Q6MMA_PIPE=1`）。在候选二进制上先验证 V2 关闭时与部署版输出及计时相符，再用同一二进制只切 V2，关为 A、开为 B。两臂固定权重、DFlash2 + Lookup、服务预算、调度、GPU 时钟与功耗设置。Pi 走 Mac 的默认前台与后台 provider，沿用 `xhigh`、温度 1、top-p 0.95、top-k 20、输出上限 32,768、自动压缩。对照前核对父请求和 `scout` 子请求的实际档位及后台优先级。真实任务保留 Pi 不发 `seed` 的行为，只有数值回放固定种子。[部署身份][deploy] · [服务配置][serve-script] · [Pi 采样回执][lookup]

#### 宽 3–7 怎样逐档测

[事实] 宽度是送入目标模型的一轮 verify 行数（1 个 anchor 加已提议的草稿数）。§3.2 的历史 `a_xhigh` 有 95 个请求、16,837 轮，其中宽 3–7 合计 **7,282 轮，占 43.25%**。现有配置把适用的 BF16 投影与四流混合在宽度大于 2 时送入 tensor-core 路径。[历史夹具][pi-fixture] · [BF16 分派][v2-proj] · [四流分派][v2-mix]

| verify 宽度 | 1、2（回归） | 3 | 4 | 5 | 6 | 7 | 8（对照） |
|---|---:|---:|---:|---:|---:|---:|---:|
| 历史 `xhigh` 轮数 | 1,241、3,211 | 2,716 | 1,879 | 1,226 | 822 | 639 | 5,103 |

1. **固定形状。** 用 v3.0.477 的 8,192-token 文档和一段另行冻结的公开 Pi 代码／工具前缀（约 32K），两臂复用相同 token IDs、anchor 和草稿。`qwen4-prof` 显式传 `--verify 1,2,3,4,5,6,7,8 --decode 256 --reps 128 --capacity 206848 --tmax 4096`，加载同一 DFlash2。`ASTRAL_PROF_VERIFY=greedy` 下以 `steady_wall_ms / steady_reps` 计一次 verify + rollback，剔除首次捕图。每个前缀做 4 对独立运行，两对 A→B、两对 B→A，宽度正反序平衡，两臂串行且使用同样的预热。逐宽记录 A、B 的 ms/轮、配对差值及区间，128 次循环只用于稳定单次计时。[profiler 参数][v2-prof] · [计时边界][v2-prof-time] · [历史形状回执][verify]
2. **定位与等价。** 分别测只改 dz 投影 `gemv_bf16_mma`、只改四流混合 `hc_mix_s4r256_tc`、两者都改。用 CUPTI 记录各 kernel 时间与整个 verify 图的起止跨度，关闭追踪后复测稳态墙钟。对同一输入逐位核对投影、混合与目标 logits，保留现有运算顺序和精度。用固定种子的采样回放覆盖全接受、部分接受和拒绝，核对提交 token、回滚后的下一 anchor 及 logits。某宽度稳定变慢就保留该宽度的原实现，冻结最终分派后重跑全宽和后续两道门。[CUDA 实现][hc-kernel] · [逐轮提交记录][roundrec]
3. **换算到 Pi。** 以各宽在 A 的固定轮数 `n_w` 加权，预估每轮节时为 `Σ n_w × (A毫秒_w − B毫秒_w) / Σ n_w`，列出宽 3–7 的贡献，也计入宽 1、2、8 的正负差值。先用上表，再用同题 `xhigh` 诊断轮的 A 分布重算。诊断轮记录两臂各宽轮数、Lookup 命中、接受率、提交 token/轮、`propose_us` 和 `verify_us`（含 emit、commit）。正式任务关闭逐轮追踪，记录服务 `decode_ms/轮` 与 Pi 总墙钟。[轮记录口径][roundrec] · [历史任务墙钟][pi-ab]

[推断] 以这条 164.0 s 的旧轨迹为例，若宽 8 每轮省 0.3–0.6 ms，5,103 轮合计只省 1.53–3.06 s。若希望该夹具的总墙钟省 2%（3.28 s），且宽 1、2 和其余开销不变，宽 3–7 还需平均省约 **0.03–0.24 ms/轮**。这个数给逐宽测量一个参照，正式合入仍看 G3。[旧夹具墙钟][pi-ab] · [宽 8 估算来源][gap-plan]

#### 用哪些 Pi 任务配对

[待验证] 每道 G3 题、每条 CPython 会话均预先排 **4 对**，每项各 2 对 A→B、2 对 B→A。相邻两臂用同一题面、起始仓快照、工具版本、离线依赖和缓存初态，各开干净工作区与 Pi 会话。每条 CPython 链内依次续聊，保留工具和前缀历史。用 Mac Pi 作为客户端，复用台账的题面与判分，旧脚本给长读链写死的 `high` 在本轮统一改用 Mac 默认 `xhigh`。固定配对表后跑完，慢题、失败和超时都保留。[CPython 任务与续聊顺序][pi-fixture] · [夹具与校验器][v2-pa-check] · [G3 逐题原表][v2-g3-tasks]

| 配对单位 | 任务与成功条件 | 在 V2 中的用途 |
|---|---|---|
| CPython 短编辑链 A1→A4 | `textwrap` 加类型并跑 `test_small.py`，写 `wrapcli.py` 与 subprocess 测试，调用 `scout` 清点 `shlex`/`fnmatch` 并生成 `symbols.json`，最后提取 `fnmatch._translate_class`。A3 后立即跑 `check_symbols.py`，A4 后验改动、基础测试与 CLI 测试。 | 4 步全部完成算一次成功。保留工具参数、后台子请求和逐步墙钟。 |
| CPython 长读链 B1→B5 | 依次读全 `email`、`http`，给 `email/quoprimime.py` 加类型，写 `eml_stats.py --selftest`，用 `scout` 找 `http/client.py` 全部 `raise IncompleteRead` 所在行和方法。核对完整读入、`check_b.py`、selftest、定位结果。 | 5 步全部完成算一次成功。记录首次大追加、首个有效输出、自然压缩次数及压缩后首次续写。32K/200K 冷请求另走服务器门。 |
| G3 的 8 道 `xhigh` 编码题 | `s01-payment-module`、`s04-order-notify`、`s07-pay-close-race`、`s08-retry-500`、`s12-data-migration`、`t03-create-entry-leak`、`t05-query-deadline`、`t08-query-pool`。每题每臂 4 次，共 **32 次/臂**，单次限时 1,800 s。主评分在冻结的隐藏测试上加 s12 已披露的 MySQL 写法补查，两臂相同，同时保留原评分供复核。 | 主指标按通过的题次计数。历史 `t03` 在 Qwen4 为 0/3，仍全数计时。s12 补查只覆盖已知不兼容写法。[G3 评分与局限][g3] |

#### 每个成功任务省多少才合入

[待验证] 对每臂计算 **`T = 全部尝试的墙钟秒数之和 / 正确完成数`**。从发起 Pi 任务计到返回或超时，包含模型排队、prefill、decode、工具、任务内测试及重试。父子并行只记一次经过时间。独立隐藏评分在计时后统一执行。失败和超时照计耗时，分母只计成功，禁止剔除慢例或单边补跑。G3 以同题同轮为对，固定随机种子做 10,000 次配对 bootstrap，先抽题再在题内抽成对重复，每次重算两臂的 `T` 和 `T_B/T_A`，取 2.5% 和 97.5% 分位。CPython 每条链只在本链的 4 对完整会话上重采样。另报每题通过数、最慢任务、模型与工具时间。[历史统计定义][v2-g3-score] · [计时拆分][g3time]

| 必须同时满足的条件 | 放行标准 |
|---|---|
| 数值与服务器 | 逐位回放通过。复跑 V1 同一套 **549 请求**的 HS2、EQ1/EQ2 与输出等价检查。服务 decode 的 ms/轮比 ≤0.985 且配对 95% 区间上界 <1。32K、200K 各自首次有效冷 prefill 比 ≤1.03，525 请求的 evalset prefill 比 ≤1.02。任一项未过即停，省下后续任务测量。[V1 完整门限][v1] |
| Mac Pi 真实任务 | G3 完成所有评分，B 通过数 ≥A，**`T_B/T_A ≤ 0.980` 且配对 95% 区间上界 <1**。两条 CPython 链分别要求成功数不降、无可复现的新功能回归。某链每成功任务墙钟明确变慢（配对区间下界 >1）也暂缓合入。 |

[推断] 历史 G3 的 Qwen4 `xhigh` 是 6,924 s / 18 次成功，约 **385 s/成功**。按此量级，2% 相当于**每成功一次省约 7.7 s，降至约 377 s**。其中模型占 48.2%，若工具耗时和通过数不变，单靠模型需节省约 4.15% 的模型时间。历史按重复批次拆开，三批是 331、435、405 s/成功，单批波动足以掩盖 7.7 s。正式判定用同期配对 A 和预定样本量。只过 kernel 或服务门、任务点估计未到 2%、区间跨 1、缺评分或任一臂零成功，均暂缓合入。本节给出下一次实验的判据，本次未在 29 上执行这些测试。[逐次墙钟][v2-g3-runs] · [逐次判分][v2-g3-grades] · [模型与工具时间][g3-time-data]

## 3. Pi 主路径与引擎改造

### 3.1 已经证明影响 Pi 的三件事

1. **采样对任务成败的影响大于单 token 速度差。** [事实] v3.0.454 用真实 Pi 客户端驱动公开 CPython 读、改、测及子代理任务，并发 1。三批共 91 次任务尝试、1,325 个请求。可比的 r2/r3 各 39 次，greedy 有 2 次失败，含一次 742 请求的工具循环。采样 39/39 通过。仅在正常结束的任务中，各组采样 decode ms/token 比 greedy 高 11–15%。计入两次失败的 558.7 s（其中工具循环在 505.8 s 后人工停止），两组总墙钟分别为 905.0 和 454.4 s。样本不足以估计日常失败率。历史抓包确认 Pi 的 high/xhigh/off 均显式发送 `temperature=1, top_p=0.95, top_k=20`。服务端默认仅填缺项，显式 0 仍走 greedy。后续候选以 Pi 的采样配置和当前 DFlash2 + Lookup 为基线。[Pi 任务与失败][pa] · [成功与失败分母][pi-pair] · [采样字段及 Lookup A/B][lookup] · [默认采样合同][sampling]
2. **长读入和编辑是两种开销。** [事实] r3 的 prompt 复用率 95.7%，真正算过的 548,991 个 token 中，531,945 个是服务此前没见过的内容。44 次一次追加至少 4,096 token 的续写占该组预填时间的 68.2%，首 token 中位 856 ms。额外前缀锚点救得回重复前缀，节省不了首次工具读回的新文件。与 Mac 配置最接近的 `a_xhigh` Lookup 开关对照，两臂各 12 次任务、0 失败、9/9 功能检查通过。开后 decode 吞吐高 5.1%，墙钟 173.7→164.0 s，输出 58,059→56,046 token，含轨迹变化。历史 `high` 长读组的两次采样对照，decode 吞吐分别提升 7.1%/7.3%，按等量输出折算的墙钟改善为 3.1%/3.8%。128K 以上 decode 桶只提升 0.2–1.8%。[r3 分母][pi-r3] · [Lookup 配对回执][lookup]
3. **重任务要把工具和失败算进去。** [事实] G3 用同版 Pi、相同工具，在断网容器跑 24 道编码题，各模型 high 3 次，另取 8 题跑 xhigh，总计 192 次。先看日常档位的 8 道难题。`xhigh` 下 Qwen4 为 **18/24、约 385 s/成功**（6,924/18），Glimmer 为 **20/24、约 328 s/成功**（6,561/20），耗时比 0.85 [0.58, 1.30]。每题各 3 遍，选题少，无法据此换默认。冻结规则下，24 道题的 high 对照中 Qwen4 成功 57/72、267 s/成功，Glimmer 65/72、281 s/成功。补查 s12 的 MySQL 写法后成功率差的区间包含零。首轮后四题改过题面或评分。Qwen4 high 的 25 次长工具调用占 6,148 s，其中仅 t10 的三次就约 2,975 s。这里的“工具时间”按墙钟扣除模型请求归集，也含客户端等其余开销。[G3 任务、敏感性与限制][g3] · [按档拆分的秒数][g3-time-data] · [计时算法][g3time]

[推断] Pi 优先的验收分两组。**两组都先固定 Mac Pi 的 `xhigh`**，保持同一模型、采样、常用工具和后台 provider。`high` 跑同题作成本对照。公开读改夹具测读文件后的第一段有效输出、完整工具参数、续写恢复、采样 decode 和正确结束。较重任务固定版本、题目、工具和测试环境，以**全部尝试墙钟之和 / 正确完成数**为主指标，同时报通过数、最慢任务和失败时间。先对已观察到的长工具调用比较“依改动运行相关测试、按需要扩展”与现行策略，最终隐藏验收相同。避免靠少做验证或改低思考档取得表面节时。Codex 保留协议回归，单列测试结果。[Pi 实测][pa] · [配对任务回执][g3]

### 3.2 用已开 Lookup 的 Pi 轮次核验两个候选

[事实] 本次在 29 上只读重算 v3.0.455 的 `ab_s_on` 与 `ab2_s_on`。两组均由 Pi 发送模型发布方推荐的采样参数、开 Lookup。v3.0.455 早于 V1，也早于 v3.0.465 的默认 16,384 思考预算。历史子集匹配 Mac 的档位和采样，服务端预算及版本与当前部署有差异。`ab_s_on` 含短任务 `high/xhigh` 和长读 `high`，`ab2_s_on` 只跑长读 `high`。按任务清单和请求顺序可单独识别 `a_xhigh`。这两组没有 128K–200K 的 `xhigh` 长读轮次样本。原始行在 `~/inkling-lab-v3/runs/q4/pa/<组名>/requests.jsonl`。只取 `spec-sampled` 请求的 `round_log`，每轮宽度为 **1 个 anchor + 提议草稿数**。逐请求轮数均与回执字段相符。下表是旧轨迹上的计数，和 #26–29 的引擎日志独立。[夹具实际传参][pi-fixture] · [全任务组汇总][pi-ab] · [长文组汇总][pi-ab2] · [轮记录和 Lookup 实现][roundrec]

| Pi 样本 | 请求 / 输出 token / 轮 | 宽 1 至 8 的轮数，依次排列 | 宽 8 占轮数 |
|---|---:|---|---:|
| `ab_s_on` | 291 / 131,470 / 40,662 | 3,071 · 7,982 · 6,508 · 4,671 · 3,054 · 2,125 · 1,553 · 11,698 | 28.8% |
| `ab2_s_on` | 148 / 52,257 / 17,290 | 1,267 · 3,430 · 3,135 · 2,284 · 1,513 · 1,069 · 762 · 3,830 | 22.2% |
| 其中 `ab_s_on/a_xhigh`（首组子集，不重复计总数） | **95 / 56,046 / 16,837** | 1,241 · 3,211 · 2,716 · 1,879 · 1,226 · 822 · 639 · 5,103 | **30.3%** |

[推断] 与 Mac 默认档位匹配的 `a_xhigh` 里，宽度 ≥3 占 **73.6%**，宽 8 占 30.3%。若 V2 只在宽 8 兑现 0.3–0.6 ms，其余宽度收益为零，预计该子集平均省 **0.09–0.18 ms/轮**。两组合计 439 个请求、57,952 轮，宽 8 占 26.8%，按混合样本加权是 0.08–0.16 ms/轮。宽 3–7 的实际收益决定它能否给 Pi 带来更明显的改善。新配置仍需重新测量。

**编辑型 DraftBridge。** [事实] 原稿设想在 DFlash2 的短提案末尾查 8-gram，把原文后缀填入余下的 verify 槽。本次在以上两组逐轮按这个提案核对。对根部未走 Lookup、草稿长 1–6 的轮次，用“已发出的 anchor 与草稿”末 8 个 token 查**该轮开始时已经可见**、且带后继的最近历史位置。只取原草稿全接受、全提交且还有下一轮的命中。对比后缀与原采样输出连续一致的长度，最多看到当时已经提交的位置，最多补 `7 − 草稿长` 个。[A/B 轮次格式][roundrec] · [原始日志留存位置][lookup]

| 样本 | 可试探短轮 | 历史命中 | 命中且原草稿全保留的非末轮 | 至少 1 个后继相符的轮数 | 连续相符的额外 token 总数 |
|---|---:|---:|---:|---:|---:|
| `ab_s_on` | 25,893 | 359 | 270 | 186 | 484 |
| `ab2_s_on` | 12,193 | 130 | 104 | 88 | 223 |
| 其中 `ab_s_on/a_xhigh` | 10,493 | 137 | 95 | 62 | 187 |

[推断] 38,086 次可试探中命中 489 次，沿原轨迹多匹配 707 个 token，相当于两组 183,727 个输出的 **0.385%**。单看 `a_xhigh` 为 **187/56,046＝0.334%**。计算未计查找、加宽 verify、提前结束和新采样路径，不能换算为上卡接受率或节时率。原稿对这两类 Pi 任务给出的 5–12% decode 预期缺乏支持。这项先停在 CPU 验证。若新的编辑轨迹表现出显著更高的连续命中，再重估单卡收益。试探索引须与已提交历史隔离。

**多候选采样。** [事实] 当前 DFlash2 产生 Top-16 候选，选择器还使用上一步 token、gate 与 pred/succ 修正分数。目标端 `judge` 按确定性提案接受或从剩余质量重采。旧 Pi 轮日志保存提案、接受数、提交数和时间，缺少逐位置修正后的草稿概率和目标分布。TVP 的语料回执是 Qwen3.8-27B。A0 否定的是改 PF_F16S/HC_Q8 后的普适接受率跃升。[草稿选择][draft] · [选择器内核][selector] · [目标端判定][judge] · [TVP 复核][corpus] · [A0][a0]

[待验证] 先在公开 Pi 留出夹具采到同前缀的真实条件分布，分别验证随机提案的接受/残差校正，或共享随机数的目标直采。以小词表枚举覆盖拒绝、零质量、截断 top-k/top-p、bonus 和后续位置，再比较有效提交数、每轮额外成本及相同质量下的 Pi 墙钟。一次卡方检验不能证明全路径等价。`ASTRAL_Q4_SPEC_SAMPLE_LEAD` 已可配置，默认 4，前置迭代发生在首 token 发出之后。可独立比较 0/4 在 high/xhigh 下的首个思考、正文、工具输出和总时延。换策略也可能改变相同 seed 的轨迹。先测再决定，四个 token 的计算不会凭空消失。[采样入口][sample-path]

### 3.3 主机查表、停放、上下文与并发

| 原稿的建议 | 核实结果与处置 |
|---|---|
| 用 `mmap` 消除每轮 136 次 `pread` | [事实] `prepare` 为每 token 读取一个 embedding 行和 16 个 PLE 行。热页的普通单步对应 17 次逻辑行读，满宽 8 才到 136。不能从源码数出实际系统调用、物理读盘或串行等待。embedding 一行 4,096 B。现有 `host_rows` 记整次 prepare 的调用数、总时长和最大时长，含预填与可重叠部分，未记录逐次 P99。#26–29 的 prepare 总时长除以上表三阶段总时长依次为 4.46%、2.82%、1.39%、12.60%，还包含行组装。应先区分冷页、热页与 H2D，量出不可重叠部分，再决定是否做映射或复用线程。早期 HP-P 的 21.98→14.92 GiB 是**模型分片页缓存**。最后通过的压力轮保住 20.02 GiB 表、读盘为零，采用 registered 锁页块等改动。映射本身不保证页驻留。[行准备][prepare] · [计时器][row-timer] · [压力门][hostpark] |
| Mac Pi 自动压缩 | [事实] Mac 已开 `compaction.enabled`，预留 16,384、近期保留目标约 20,000 token，该模型沿用这些全局值。安装版 `dist/core/compaction/compaction.js` 的 `shouldCompact` 在用量超过 **188,416**（204,800 − 16,384）时触发阈值路径。Mac 上直接调用该判定函数，188,416 返回 false，188,417 返回 true。上下文溢出另有恢复逻辑。单独摘要使用新系统提示和序列化对话，内置 `buildSummarizationContext` 未带原工具清单。保留量是切消息边界的目标，摘要后提示仍含系统、工具、摘要与近期历史。[待验证] 用 `xhigh` 公开长会话在阈值前后各做一次编辑和工具续调，分别量摘要调用、随后首轮、再次续写的首字、已复用 token、工具参数及最终正确性。此项优先于 Codex A5，后者的 13.7 s 不能代入 Pi。[服务端上下文约束][budget] · [缓存回执][pool] |
| 为 Pi 增加新锚点 | [事实] 共享池在 139K 人工公共前缀命中时首字 11.252→0.492 s，未命中存池有成本。不同工作目录的 Codex 只复用过 4,046 个工具 token。Pi 先按实际渲染 token 找最长公共前缀、可恢复检查点、命中频次和存储成本。中段被改写后，GDN 需要从**首个差异之前**的可用状态重算后缀。Pi r3 的重复计算仅占已算 token 的 3.1%，不足以把第三锚点列为通用优先项。[共享池][pool] · [Pi 追加明细][pi-r3] |
| 为逼近上下文上限的思考请求保留正文 | [事实] 服务已经支持默认 16,384 和请求级预算，并有强制收尾路径。`max_tokens` 可先触发，收尾序列本身也占输出空间。原稿所引 17/19 条截断来自 Q0b 的能力定标题。Pi 的主要证据是一例早期 greedy 截断，采样 r3 的 39 次任务均通过。[待验证] 只在实际出现思考未闭合、缺正文或工具 JSON 截断时优先。按 Mac 实际发送的 `reasoning_effort=xhigh`、`max_completion_tokens=32768` 和服务端默认思考预算复现，再补有显式预算的兼容请求，校验 Chat 与 Responses 的夹紧、收尾串真实 token 数及投机块余量，覆盖连收尾串都放不下、取消和工具尚未闭合的情况。预留位置不能保证模型给出有效答案。[Pi 失败案例][pa] · [预算与实测][budget] · [收尾实现][force] |
| Decode 让出与双后台 B2 | [事实] 当前单 worker 一次推进一条序列，已有后台 prefill 边界让出。60K 后台加 2K 前台的三组配对把前台首字从 3.39–3.55 s 降到 0.228–0.259 s，后台完成稍慢。Mac 的 `subagents.defaultModel` 已指向显式带后台头的 `qwen4-4090-bg`，主会话无头按交互处理，角色和单次调用可以覆盖默认值。旧 Pi 夹具把子代理并发设为 1。主机层开启时 86 ms 是主会话首字 p50，135 ms 是命中主机停放的子会话首字 p50。[调度门][scheduler] · [停放门][hostpark] |
| Codex 自动压缩时保留工具头 | [事实] A5 的一次压缩轮不带 tools，175,885 token 冷预填 13.7 s。压缩后新提示 23,024 token 又冷算 1.8 s，随后续写复用成功。当前 Responses 只接受 `tool_choice:auto`。把上一请求的 tools 补回会改变提示、工具可见性和摘要语义。此项列入 Codex 兼容观察。有频繁复现时，先由客户端明确压缩意图与工具权限，复算 token 公共前缀、检查点和摘要正确性。[A5 回执][responses] · [协议实现][tool-choice] |

[事实] 在 29 的采集网关留存中，将 12 月 18/19 两个文件内成功的生成请求按 `[ts, ts + times.end)` 做区间扫描，分别是 174/25 条。前者同时在途峰值 1。后者峰值 2，合计相交约 15 ms。这些留存记录中均未读到显式子代理/后台标记，且两天可见请求的活跃时间分别只有 14.366/17.953 s。网关覆盖面与引擎日志不同，无法据此估计日常 Pi 的并发或双后台已就绪比例。[网关边界与采集门][gateway]

[待验证] Pi 并发可直接用已配置的主、后台 provider 做配对。先用父子关系、客户端到达、工具完成及 GPU 阶段确定“前台被后台 decode 挡住”和“两条后台都已做完 prefill”各有多久。确有前台阻塞时，在 commit、预算强制收尾都结束且下一 anchor 确定后再挂起，续接需保留 RNG、GDN/QSA/PLE、草稿、流式工具解析及取消状态。双后台需独立的 slot、位置、KV 和事务。同一序列的多行 verify 不能直接拼出 B2。基线为相同让出策略下两个独立 B1 的生产采样投机，复用原 1 主＋2 子的到达与依赖。在已有建议门中，整组 makespan 和成功任务吞吐各改善 ≥10%，共同就绪区间有效吞吐 ≥15%，前台 P95 增量 ≤max(10%, 20 ms)，另用 196K/200K 主会话作引擎驻留压力测试，这些长度已高于 Mac Pi 常规压缩阈值。Mac 的交互验收测压缩前后两轮。当前没有 Qwen4 B2 的实测收益。[并发调研与验收设计][multi] · [独立分支的配对回放补充][b2]

### 3.4 引擎工程项

[推断] 首先固定 Pi 服务与实验使用的**有效配置**。Q0a 在 28 条回答中曾有 24 条不一致。两臂都关 PF_F16S 后，Q0c 才恢复 28/28。已有服务示例和 HTTP 门，可以复用启动时解析出的开关、权重/overlay/模板身份及覆盖项来对齐实验，遇到不支持的组合显式报错。记录摘要可复算，旧环境仍可复现负例。工具解析已覆盖字面结束标签等用例，新增测试应针对观察到的流式分片、截断和端口差异。[Q0a/Q0c][q1] · [服务示例][serve-script] · [解析与既有用例][parser]

[待验证] `build.rs` 在触发重建后逐个编译 CUDA 源文件。若编译已限制算子迭代，可按源文件及传递 include、架构、编译参数和 nvcc 身份做缓存，与干净构建对拍。复用 `kbench` 测实际 HC/专家形状。先量一次单文件冷/热构建和设备端验证，原稿的“60 s→5 s”没有回执。部署基线已使用 Swift 的 130 个 BF16 注意力张量。新的 Agent overlay 应按权重和模板隔离缓存，在未参与调参的 Pi 任务测成功率、输出及总耗时。[构建逻辑][build] · [Swift 权重身份][qbench] · [现有性能夹具与 overlay 限制][nefon]

[推断] 原稿建议封存的近似预填也要看负载。按 PHOTON 现有阈值，r3 的 276 个 Pi 请求中只有 2 段未命中输入符合条件。即使省去这两段全部预填，整组 454.4 s 最多减少 3.243 s（0.71%）。一次性大文件冷读应单独评估，保留精确检索与工具参数的对照。[按 Pi 未命中段复算][nefon]

## 4. Loop Qwen4 的退出依据与重开条件

[事实] 这次评的是 Qwen4-35B-A3B 的 v2.2。40 层中的第 12–27 层（从 0 编号）可重复访问，T1/T2/T3 共访问 40/56/72 层。46 个控制器张量由入口的 10 个和 4 个 mixer 各 9 个组成。该权重没有 LoRA。参考实现读取上一遍核心出口，为每次访问保留各自的 QSA KV/索引、GDN 和卷积状态。现有路径尚未接通 CUDA Graph、草稿与生产会话复用。语料库中合并了 LoRA 的 `loopedqwen-next` 用的是另一款 48 层的 Qwen3.8-Flash-Next 底座。[另一底座的定义][loop-other] · [v2.2 权重清点][v22] · [循环参考][loop-ref] · [执行分派][loop-gpu]

| 要核实的问题 | 本机证据 | 对后续投入的约束 |
|---|---|---|
| 实现和基线可靠吗？ | V22a 的 3 个提示 × 2 个深度 × 4 项正确性检查全部通过。T3 在容量 32,768 下跑成本 profiler 时 OOM，记录 24,020 MiB。16K 成本补测完成，原合同总判 FAIL。Q0c 对齐 PF_F16S 后 28/28 一致，Q1 起跑前 12/12 一致。 | 128K–200K 的循环能力尚未验证。Q0 的 20 道 greedy / 8 道 think **含预填**，部署 659/613、无草稿 stock 231/229、T2 155/154、T3 121/121 tok/s。72/40 的层访问比和这组墙钟都推不出一个固定的带宽倍数。[V22a 门][v22a] · [逐项回执][v22-json] · [Q0/Q1][q1] |
| 思考变短能否省时？ | R03 四臂、244 题、每题 3 轮。80 道 agentic 题 stock/T3 正确率为 96.67%/93.75%，T3 思考少 16.0%，墙钟多 71.7%。164 道 HumanEvalFix 为 98.37%/97.76%，思考少 8.9%，墙钟多 75.0%。T2 墙钟也分别多 28.3%/22.7%。 | R03 的旧合同 PASS 反映其当时的判据，不能推出统计非劣或优于 Pi 生产配置。即使专用 graph 和草稿能够提速，也需先找到值得购买的能力增量。[R03 四臂原始判定][r03] |
| 有无等成本的能力增益？ | Q1 第一段 F1/F2/F3 为 50/25/50 题，另有 25 道负控。stock 跑 3 种子，T2/T3 各跑 2 种子。部署配置只升为 low（E）就领先 T2/T3 **14–47 个百分点**。5.0 s 对 T3 的 20.3 s 是 F1 每题。direct 的 F2c 每种变体每个跳数 50 题，2/3/4 跳的配对组合差 T3−stock 为 **+0.7 个百分点，95% 区间 [−4.7, +5.3]**。 | nothink 仍会在正文推演，direct 的 F1.perm 有 199/250 条无法判分，F3 也有截断。六个主比较均未达门槛，按预注册规则提前停止，第二段 low 没有执行。证据足以停当前 v2.2，不能据此判定隐状态未改变或所有训练路线为零收益。[逐题设计与停止规则][q1] |

[推断] **当前权重、数据和控制器组合不再花卡时**。不补 Q2/Q3、不为它先写专用草稿或 graph。重新立项需要新的训练权重、教师或可证伪的跨遍机制，在独立题源上比较同训练预算的无循环孪生、相同时间预算的 stock、部署模型升档思考。沿用配对提升 ≥3 个百分点且多重比较调整后的区间下界 >0，再在 Pi 的同任务墙钟、显存和长文上复验。这样能区分“多花算力答对了题”和“循环本身有价值”。[冻结门槛][q1] · [Loop 任务与同墙钟折算][limit-plan]

## 5. 原生 Inkling 的模型与引擎空间

### 5.1 哪些结果能跨遍数比较

[事实] Inkling 2 Mini 的 **26.4B 是总参数量**。Base 在 384→128 专家剪枝与约 1T token 恢复训练之后、助手后训练之前。Base 与固定三遍 Mini 使用固定 R3，研究版 VarLoop（A4）训练时见过 R1–R5。本机固定 Mini 的混合 GGUF 称 A1。6 层前导、12 层共享核心、6 层结尾共 24 个物理层，R3 访问 48 层。每遍从前导输出重新起步，经门控读取前遍消息。门有符号，形如 `(1−tanh(f))·x + tanh(g)·m`，每次访问有独立的 KV/卷积状态。Base 与 Mini 的 144 个控制器张量相对 L2 变化中位数为 54.95%，可用来选干预位置，无法单独定位能力的成因。[模型结构][ink-model] · [逐遍执行器][ink-loop] · [门控实现][ink-gate] · [Base 检查][base]

| 4090 对照 | 已有量化结果 | 能回答的问题 |
|---|---|---|
| 固定 Mini 与 VarLoop，深度扫描 | 固定 Mini 的 R3/R2 为 PPL 3.536/6.380、143.4/190.5 tok/s。A4 的 R1→R5 依次为 PPL 3.667、3.626、3.563、3.552、3.543，吞吐 280.6、189.8、143.3、115.8、96.8 tok/s。PPL 用文档语料 c512 × 8、2,040 个位置。 | 固定模型直接减一遍损失很大。A4 提供了测试质量与深度折中的起点。这些 PPL 无法给出 Pi 或代码任务的正确率。[逐深度回执][ink-depth] |
| 同一固定 Mini GGUF，8,192 容量 | 32 个提示、各 5 次、greedy 每次 512 个输出。更新后的 Astral plain/DSpark 为 142.0/206.3 tok/s。同文件先前测的 llama.cpp plain/DSpark k=3 为 74.7/90.5。后者作为历史参照，两个实现的草稿文件格式不同。 | 同机同目标权重可比较实现。用 DGX Spark 上另一种权重、不同前缀、无草稿的 37.8 tok/s 相除，无法把所谓 3.8–5.4 倍归给引擎。[同卡协议及历史对照][ink-bench] |
| 长文，固定 Mini A1 | 历史 fork `cbfeb12` 的同一固定 token 流，204,800 个输入、256 个输出、greedy，plain/DFlash2/DSpark 分别 84.5/181.4/138.3 tok/s，逐 token 匹配 plain。 | 长文有草稿与无草稿应各报一行。接受率随文本变动。此处版本和输入也与下面的 K22 不同。[长文分桶][ink-bench] |

### 5.2 能力改造先验证实际 R2

[事实] LPW07 在 A4 上训练 **R1 学生的 Q/O LoRA**，用相同题目比较 R3 与 R1 教师的硬目标轨迹。768 道封存题、3 个种子，主评测在 **R3** 运行，深教师 W31 比浅教师 S11 高 **4.86 个百分点 [2.44, 8.42]**，比未训练 B0 高 **4.56 [2.66, 7.05]**。次评测在 **R1** 也有 W31−S11 **+3.34 [1.78, 5.49]**。主结果的增量主要出在代码、结构化题。它支持继续测教师深度，还缺 R2 实际运行和 Pi 部署收益。[LPW07 原始统计][lpw]

[待验证] 现有 Base/Mini 方案首轮上限为 6 小时 G4，验证**只改一层的一个跨遍门时，R3 教师能否让同一模型的 R2 多答对题**。同一底座锁任务及划分，B0 保持原 R2，F3 保持原 R3。C22/C32 使用完全相同的 R2 单支门控增量、题序、步数和预算，分别从 R2/R3 学习。隔离 LPW07 的 768 题，先证恒等初始化、R1 负控及重载，再看独立留出集上 C32−B0、C32−C22 的配对 95% 下界是否都 >0，检查 R3 保留和跨域退化。若只降训练损失便停止。若跨过质量门，再以原 R3 加同负载最佳草稿比较每个正确任务的 GPU 秒。报告核到的是方案，尚无这组 G4 结果。[最小对照与停止条件][base]

[事实] 减遍有三种不同语义。**整请求固定 R2** 有完整的 R2 状态，但 T32 上 A4 的 R2 plain 184.5 tok/s，已经慢于 R3+DSpark 的 200.2。**逐 token 提前退出**会留下后续位置需要的深层状态。T58 的 A4 留出失配 1.03%、平均 1.596 遍，未同时过 ≤1% 和 ≤1.6 遍。**R2 预填后复制状态供 R3 解码**在 R17 的 A1 上也不成立，8K/32K/130,944 的平均 KL 为 0.02803/0.06211/0.06361。A4 的 8K、32K 两项逼近自身噪声，值得作为定位对照。若有新机制，先在 8K 分换 K/V/卷积定位，算上真实补算、拒绝回滚和历史改写成本，同口径再扩长文。[T32 与 T58][base] · [R17 逐长度判定][r17]

### 5.3 引擎还能试什么，怎样决定上卡

| 方向 | 已测到的尺度 | 进入下一步的条件 |
|---|---|---|
| **长冷预填与显存** | 已合入的 K22-A3 用 5 对样本测得，130,944 的冷预填 19.819→19.224 s，200,704 为 33.956→32.583 s，logits 逐位相同。K22-T 改为 4,096 分块后，200,704 时峰值 23,808 MiB，超过 23,500 MiB 门，logits 也不同。 | [推断] 长冷读还有可量的小幅空间。剖析剩余 attention、专家 GEMM 和 chunk 工作区，同时测首字、峰值和数值。提高单核吞吐但挤掉草稿/长会话时，用整请求重新定价。[K22-A3 五对计时][k22a3] · [K22-T 容量门][k22t] |
| **KV 的位宽或跨遍共享** | T53 的旧 204,800 冷输入、255 输出下，decode 占预填加 decode 的比例，plain/DFlash2/DSpark 仅为 5.17%/2.49%/3.22%。K20 的 200K decode 快约 8.3%，换算为一次该类冷请求只少 0.181 s，低于 0.229 s 散布。 | [待验证] 若 ≤200K 的目标请求真的放不下，或 ≥128K 的目标任务 decode 占比达到既有 30% 重开线，再按冷、复用和长输出分桶。按遍、层分别量化，先测增量容量、随机重写、verify 与 rollback，再测任务质量和全程时间。外部 LoopKV/ResidualQuant 的模型不同。[KV 复算与容量账][sealkv] · [重开条件][kv-plan] |
| **2DSD 二维投机** | 公开实现针对 VarLoop R3–R5，保留每遍独立 KV。H100 NVL 上 plain/MTP/2DSD 报 92.5/257.2/344.7 tok/s，缺同引擎、同草稿的常规 DFlash2 臂，A4 的配套草稿也不匹配 A1。一次物理层调用的专家并集、KV 读和分支状态仍有成本。 | [待验证] 用 A4 的 T32 轨迹给每行、并行遍数、额外出口和回滚计价。乐观上界先过 `200.2 × 1.15 ≈ 230.2 tok/s` 再做 8K 原型。到时并列 plain、现有 DSpark、普通 DFlash2 与用同一草稿的二维合批，比较最终提交的 token 和目标输出。这条线目前没有 4090 加速回执。[固定源码][two-dsd] · [匹配身份与上界合同][spec] |
| **EXLR8 / gr8 的 tr3 专家量化** | 语料快照有 SM89 可分析的内核和打包实现。k4 相对官方 NVFP4 的 KL 降 27.4% 是外部 Spark 报告。bit325 是专家名义位宽，还涉及 scales、码表、索引和运行时临时区。 | [待验证] 同一专家先做 CPU 反量化参考，固定总字节拆分格式与精度差异，检查 router top-k、专家输出、解包带宽。只有 4090 热形状过门才测完整模型、长文峰值、草稿接受率和任务质量。[gr8 固定版本][gr8] · [tr3 实现][tr3] |

[推断] 下一次 Qwen4 单卡窗口优先给 V2 的多行 HC 和 **Mac Pi `xhigh`** 配对，先看宽 3–7 能省多少，再决定是否扩大到 V3。Inkling 能力方向保留真 R2 的教师对照，长冷读方向以 K22 的整请求秒数作基线。当前 v2.2、这两条 Pi 轨迹上的 DraftBridge 和缺双后台样本的 B2 都已有明确停止或重开条件。

### 核查范围与可复核性

[事实] 文章归档 SHA-256 为 `24c7a90f3e4fbe7335f823a5fed341c84a3c1c161d2ea188fc9fd48cdc20f97c`。完整语料库的 arXiv 索引有 71 条，磁盘有 49 个以 arXiv 编号命名的论文目录、66 个有 Git 检出的源码目录。台账发布子集的 98 个文件、7 个快照通过 `tools/corpus_evidence.py`。98 个文件与完整库同路径文件逐个校验哈希均相同，两份已发布 CPU 回放也通过。以完整库直接跑 `--compare-with` 会在额外的 `snapshots/20261207_qwen4_ir_review/manifest.json` 停止，该清单缺少检查器识别的 `receipts` 或 `files_sha256` 字段。完整库的整体比较未通过。4090 现场只读，设备端新增数字来自已有日志的 CPU 聚合。Mac 使用临时本机 HTTP 接收端核实请求格式。未启动模型推理、训练或 GPU 基准。[语料证据说明与复算入口][corpus] · [清单检查器][corpus-check]

[article-web]: https://magazine.sebastianraschka.com/p/roundup-looped-transformers-qwen4
[article]: Looped_Transformers_Qwen4_on_the_DGX_Spark_and_the_Open-Weight_Gap.md
[saunshi]: https://arxiv.org/abs/2502.17416
[ledger]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/CHANGELOG.md
[engine]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/README.md
[dig]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_dig475_20261218/README.md
[v1]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_v1_20261218/README.md
[pi-r3]: ../../../ledger/tools/q4/results/q4_pa_20261216/r3/analysis.txt
[g3]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/glimmer_g3_20261219/README.md
[r03]: ../../../ledger/tools/q4/results/q4_21f_20261209/lqr03_run/verdict.txt
[q1]: ../../../ledger/tools/q4/results/q4_q_20261216/README.md
[ink-depth]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/docs/hardware/rtx4090.md#L189-L212
[lpw]: ../../../ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt
[base]: ../../inkling/Inkling_2_Mini_Base_Exploration_20261212/README.md
[deploy]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_v1_deploy_20261219/README.md
[prod-agg]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/q4_limit_gap_agg.py
[req-fields]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L1132-L1156
[prod-raw]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_limit_gap_20261218/prod_agg.txt
[budget]: ../../../ledger/tools/q4/results/q4_tb_20261218/README.md
[hostpark]: ../../../ledger/tools/q4/results/q4_hp_20261217/README.md
[census]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_limit_gap_20261218/README.md
[multi]: ../Astral_Qwen4_4090_多会话并发调研_20261218.md
[w59]: ../../../ledger/tools/q4/results/q4_l1_20261213/w59/summary.txt
[ninfer]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_diag_ninfer_20261218/README.md
[hx53]: ../../../ledger/tools/q4/results/q4_l1_20261213/hx53/README.md
[qbench]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/docs/benchmarks/qwen4_35b_a3b_rtx4090.md
[verify]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_verify477_20261218/README.md
[gap-plan]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/projects/qwen4/Qwen4_4090_极限差距复核与诊断方案_20261218.md
[w56]: ../../../ledger/tools/q4/results/q4_l1_20261213/w56/README.md
[hc-kernel]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels-src/cu/qwen4.cu#L3950-L3969
[a0]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/q4_a0_20261218/README.md
[cand]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/session.rs#L4563-L4604
[idx]: ../../../ledger/tools/q4/results/q4_l1_20261213/hx54b/README.md
[w60]: ../../../ledger/tools/q4/results/q4_l1_20261213/w60/README.md
[prefill-plan]: ../Qwen4_4090_极限性能复核与下一步_20261216.md
[w61]: ../../../ledger/tools/q4/results/q4_l1_20261213/w61/README.md
[w63]: ../../../ledger/tools/q4/results/q4_l1_20261213/w63/README.md
[k19]: ../../../ledger/docs/04_astral_fork.md
[pa]: ../../../ledger/tools/q4/results/q4_pa_20261216/README.md
[lookup]: ../../../ledger/tools/q4/results/q4_p0_20261216/README.md
[sampling]: ../../../ledger/tools/q4/results/q4_ds_20261218/README.md
[g3time]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/glimmer/g3/g3_time.py
[pi-ab]: ../../../ledger/tools/q4/results/q4_p0_20261216/ab/ab_s.txt
[pi-ab2]: ../../../ledger/tools/q4/results/q4_p0_20261216/ab/ab2_s.txt
[roundrec]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L985-L1115
[draft]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/draft.rs#L480-L499
[selector]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels-src/cu/dspark.cu#L580-L646
[judge]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L1663-L1678
[corpus]: ../../../ledger/research/corpus/README.md
[sample-path]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L1403-L1488
[prepare]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/session.rs#L4031-L4153
[row-timer]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/session.rs#L2455-L2466
[pool]: ../../../ledger/tools/q4/results/q4_pool_20261217/README.md
[force]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L1272-L1337
[scheduler]: ../../../ledger/tools/q4/results/q4_sched_20261217/README.md
[responses]: ../../../ledger/tools/q4/results/q4_rs_20261216/README.md
[tool-choice]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/responses.rs#L277-L281
[gateway]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/glimmer_g0_g1_20261219/README.md
[b2]: https://github.com/lkyprogramer/CodexGame/blob/da4afb20e4c1598572413963c6babd3ecb1f98fb/projects/qwen4/Qwen4_B1_B2_配对回放验收补充_v3.0.472.md
[serve-script]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/examples/qwen4_rtx4090_serve.sh
[parser]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4chat.rs#L977-L1017
[nefon]: ../Nefon_与自研Qwen4_瓶颈对照_20261216.md
[build]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels-src/build.rs#L37-L90
[v22]: ../../../ledger/research/20261210/loopedqwen-v22-review.md
[loop-ref]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/loop_ref.rs#L7-L21
[loop-gpu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/session.rs#L4236-L4284
[v22a]: ../../../ledger/tools/q4/results/lq_v22a_20261210/STATUS
[v22-json]: ../../../ledger/tools/q4/results/lq_v22a_20261210/v22a.json
[limit-plan]: ../Qwen4_4090_Limit_First_Plan_20261213.md
[ink-model]: ../../../ledger/docs/01_model.md
[ink-loop]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/inkling.rs#L1670-L1710
[ink-gate]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels-src/cu/inkling.cu#L291-L301
[ink-bench]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/docs/benchmarks/inkling2_mini_rtx4090.md
[r17]: ../../../ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt
[k22a3]: ../../../ledger/tools/k22/results/a3s1_20261204T145822Z/report.txt
[k22t]: ../../../ledger/tools/k22/results/ts0_20261205T005625Z/report.txt
[sealkv]: ../../../ledger/research/20261202/sealkv.md
[kv-plan]: ../../../ledger/research/20261203/kv-and-loop-followup.md
[two-dsd]: https://github.com/SqueezeAILab/2DSD/blob/235daccf8ead396d6cb88238ad41793cac4b9d8b/README.md
[spec]: ../../../ledger/research/20261130/spec.md
[gr8]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/README.md
[tr3]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_tr3_moe.cuh
[corpus-check]: ../../../ledger/tools/corpus_evidence.py
[hx37]: ../../../ledger/tools/q4/results/q4_l1_20261213/hx37/README.md
[hx40]: ../../../ledger/tools/q4/results/q4_l1_20261213/hx40/README.md
[loop-other]: https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/README.md#L14-L20
[pi-capture]: ../../../ledger/tools/q4/pa_capture_check.py
[api-budget]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/lib.rs#L302-L319
[pi-pair]: ../../../ledger/tools/q4/results/q4_pa_20261216/compare_r2_r3.txt
[g3-time-data]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/glimmer_g3_20261219/time.txt
[pi-fixture]: ../../../ledger/tools/q4/q4_pa_run_v4.sh
[v2-proj]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/qwen4/session.rs#L4724-L4730
[v2-mix]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels/src/qwen4.rs#L896-L901
[v2-prof]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/cli/src/main.rs#L935-L956
[v2-prof-time]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/cli/src/main.rs#L1051-L1077
[v2-pa-check]: ../../../ledger/tools/q4/pa_fixtures.py
[v2-g3-tasks]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/glimmer_g3_20261219/summary.txt
[v2-g3-score]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/glimmer/g3/g3_sum.py
[v2-g3-runs]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/glimmer_g3_20261219/runs.jsonl
[v2-g3-grades]: https://github.com/lkyprogramer/CodexGame/blob/a5c85f900687c6d302ae33c358c5a9430b915829/ledger/tools/q4/results/glimmer_g3_20261219/grades.jsonl
