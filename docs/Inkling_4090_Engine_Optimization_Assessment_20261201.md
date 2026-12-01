# 单张 RTX 4090 上的 Inkling 循环推理引擎评估

2026-12-01。面向维护 Astral、安排 29 的单卡窗口、决定是否训练或发布新模型的研究者。基线为 CodexGame `4090-report@14701ca8`（Lab v3.0.45）与引擎 `main@d735c914`。现场数据取自北京时间 09:36–09:38 的只读检查，论文结果、历史实测、本文复算和待测假设分别注明。[实验台账](inkling-4090-lab-v3.0/docs/07_tasks.md) · [固定引擎源码](https://github.com/lkyprogramer/inkling-4090-engine/tree/d735c9142a87a45aa081e96b56c0d5b4dd019db1)

## 1. 决策与优先级

**近期保留固定三遍的 A1 和单会话 Astral 作为基准。第一笔研究投入应回答两个问题：同一任务究竟花时间在哪里，以及模型能否用更少的轮数和 token 正确完成它。** 29 已经能在历史样本上跑通 204,800 token 输入和投机验证，却还没有当前候选二进制的全套分桶性能，也没有真实多轮任务的本机成功率与时间曲线。此时最有价值的组合是 **T53 重测、T59/T60 任务基线、pi-adapted 同量化配对**。具体的 CUDA 与 KV 方案按这三者揭示的耗时和显存选择。[总策略](inkling-4090-lab-v3.0/STRATEGY.md) · [任务质量与可靠性方案](Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md)

| 实际负载出现的信号 | 第一项可证伪的改动 | 决定是否继续的结果 |
|---|---|---|
| 多轮工具任务超时，生成冗长或重复调用 | 同 harness、同量化的 base / pi-adapted，先 plain | 既看全计划任务的预算内完成率，也看失败计费后的完成时间。成功题子集用于解释原因 |
| 会话下一轮再次处理大量相同 token | KVX-00 记真实可复用边界，再试 KVX-01 单会话精确追加 | 重复 prefill 的可移除墙钟占比、状态一致性和实测任务节省均成立 |
| 冷长输入的 DFlash2 首 token 慢 | G8-01 只跳过首轮草稿不会再读取的前缀导入 | T53 证明确有关键路径耗时，草稿首轮、后续提案、接受和目标输出与基准一致 |
| 长生成的 global attention 占主导 | plain 先试同 KV 头的三个 Q 复用。多行 verify 单独试算术布局 | 分别比较每次 global visit 与整轮交付耗时。相同长度的 plain 和 verify 允许得出不同结论 |
| 短输出在 Graph 回放之间等待，或长输入集中在 MoE | 分别做设备 token 小循环的归因对照、按专家实际行数的 prefill 对照 | 前者要证实可移除的同步，后者要把转换、padding 与工作区计入整次 prefill |
| 有任务因显存无法运行，或新模型侵蚀质量 | 优先从草稿临时缓冲、selector 以及同体积混合精度寻找空间。再考虑新 KV 拓扑或权重格式 | 报告新增可运行的负载、峰值和对应质量。已有容量足够时，单纯少分配的字节记为容量结果 |

**单卡安排**沿用 M1 有效筛选或有界结案 → T53 → T52 前置。T59 的 CPU 夹具、T60 任务与轨迹清单、候选模型张量账和 KV 边界 oracle 可先准备。真实 HTTP、任务对照与训练各占独立串行窗口。T53 之后选一个时间热点做小改，另选一个任务行为候选做盲测。T61 保持条件研究。CDB 跨请求调度、整套 GR8 移植和 26B 全参 RL 缺少当前负载或内存依据。原有方案仍提供细节，本评估更新它们的执行顺序、证据身份与外推上限。[11 月总方案](Inkling_4090_Final_Research_Plan_20261130.md) · [底层架构方案](rtx4090_extreme_inference_architecture_plan.md) · [GR8 独立计划](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md) · [KV 独立计划](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md)

## 2. 29 上实际有什么

| 身份与时间 | 可核对事实 | 使用边界 |
|---|---|---|
| 29 的硬件与软件现场 | RTX 4090，SM89，24,564 MiB，驱动 610.57.04。PCIe 实际 Gen3 ×16，设备支持 Gen4。Xeon Silver 4216，宿主内存约 62.46 GiB。09:36 占用 14,504 MiB，计算进程为 M1 seed 13，生产推理服务 inactive | 单点 GPU 利用率 72% 反映当时训练。72 MiB L2、1008 GB/s 是显卡规格，pinned H2D 约 8.1 GB/s 是历史现场值。[Ada 白皮书](https://images.nvidia.com/aem-dam/Solutions/geforce/ada/nvidia-ada-gpu-architecture.pdf) |
| 29 的常驻 release，SHA-256 前缀 `060ebc51` | 历史 G2 PASS。短请求 plain / DSpark 为 150.5 / 209.1 tok/s，TTFT p50 为 68.5 / 68.7 ms。现场文件仍为此哈希 | 工作树 `df7f95b` 带 15 项 tracked 修改和 3 项 untracked。重建、Git HEAD、磁盘二进制、实际在服是四种身份 |
| 09:36 快照时的主线 `d735c914` 与 29 上隔离验证的候选 `b50ac2d5` | PR #1 修复 top-p 边界，T59-A 修复工具 ID 唯一与历史就近关联。候选 selftest 102/102，同源码配旧 kernel 的两项负控失败。T45、T50 有记录，台账记录两轮 HTTP 通过 | 候选未全跑 G2，核查路径未找到其二进制原件。新 HTTP 原始请求也未定位。短测 top-p 0.9 旧/新为 139.5/138.1 tok/s，不能作为性能提升。当时 T59-B `cbfeb12` 位于独立分支，后续 HTTP 验证与合入见表后补记。[主线](https://github.com/lkyprogramer/inkling-4090-engine/commit/d735c9142a87a45aa081e96b56c0d5b4dd019db1) |
| 历史长文 `6ae0d2b`，二进制 `bb9ca099` | 同一 204,800 输入、256 输出样本，plain / DFlash2 / DSpark 为 **84.2 / 181.0 / 139.0 tok/s**。两种草稿分开驻留，各 256/256 贪心一致。峰值 23,566 / 24,050 MiB | 当次余量仅 998 / 514 MiB。现场核查范围未找到旧二进制原件。其他短请求、不同输出长度、早期混合负载 257.6 tok/s 都应单列。[长文原始记录](inkling-4090-lab-v3.0/tools/k18/results/remeasure2.txt) |
| M1 与队列 | 8/8 vlen 基线完成预算，7/8 学会 k3/k4，seed 13 是有效学习失败。新 T37-A 预注册 8 个配对种子约 2.4 GPU·h。09:38 时 10–12 完成、13 到 1400/2500，尚无 A 最终判定 | A 过门才跑 B 的 5 个 stateless 种子约 1.5 GPU·h。T38 单独预注册。seed 11 的 k5 为 27.4%、k6 为 0，只作诊断。此次活动脚本没有同时排入 T53 或 T52。[变更记录](inkling-4090-lab-v3.0/CHANGELOG.md) |

截至快照，T53 与 T60 均为 NOT_RUN。T25 旧 D 组失败与独立 E 组 num-4L 通过并存，T49 的 final/tool 分桶缺实测。生产质量、长文多任务吞吐和推理能耗均无新的本次观测。复测时先检出可复现构建，记录 git、dirty diff、可执行文件、CUDA module、模型及草稿哈希、编译参数、tokenizer/template、上下文容量、采样与图开关。历史身份缺原件时保留历史行，新建基准行。[验证合同](inkling-4090-lab-v3.0/docs/05_validation.md) · [现场与运行条件](inkling-4090-lab-v3.0/docs/02_site_and_safety.md)

**同日台账补记（CodexGame `2e9989b3`，Lab v3.0.50）。** T37-A 完成 8 对，筛选结论为 NO_BENEFIT，阶段 B 按预注册停止。T59-B 在 29 完成 HTTP 基线负控与候选验证并合入 fork `main@cbfeb12`，部署树的 `060ebc51…` 二进制仍为旧版。T53 的基准队列已启动，当前臂 `ae02000b…` 与重建对照臂 `1a3563c3…` 限同窗比较。逐块建图拆解与真实热点快测尚待验收。T62 已通过第 0 步 CPU 读窗 oracle、72 组压力检查及逐行块边界负控，GPU 路径仍为 NOT_RUN。下文保留快照期的实验设计，排程与产物以台账为准。[变更记录](inkling-4090-lab-v3.0/CHANGELOG.md) · [实验台账](inkling-4090-lab-v3.0/docs/07_tasks.md)

**v3.0.56 核实补记（2026-12-01）。** §5 的“跨回放 0.87–1.10 ms / 步”在 T53 的 node 级 trace 中为 1,094–1,101 µs，其中 launch 调用被 profiler 放大到 1,047 µs；graph 级主机侧时间为 157 µs / 步（T42 的 0.87 ms 推断同因，未单独核）；G8-01（T62）已判 NO_BENEFIT（时间）。容量、SWA 3,072 行与 200K 峰值（22,496 / 23,566 / 24,050 MiB）已复核一致。详见 [Lab 核实记录](inkling-4090-lab-v3.0/research/20261201/platform_eval.md) §6。

## 3. 用任务关键路径和真实字节决定优化对象

从任务开始计到外部 verifier 确认产物，记录排队、每轮 prompt 渲染和 token 化、prefill、每个已交付 token 的生成、流式传送、工具执行与回传、失败重试、最终验证。对投机的一轮，分解 draft、verify、commit、host 和交付 token 数，GPU 有重叠时取关键路径时间。丢弃的草稿 token 属于已付出的工作。GPU 的活跃时间除以成功任务数，以及全任务墙钟，是两种成本。这样能判断一次优化是在减少每步工作、减少步数，还是只把工作移给 CPU。

在工作量不变、其余阶段不变时，局部阶段占原墙钟比例为 `s`，局部提速 `v`，整任务可节省原耗时的 `s × (1 − 1/v)`。例如局部做快 1.4×，至少要占原时间的 35%，才有机会令整任务时间下降 10%。对于行为模型，分别测新旧的实际输出长度、调用数和失败率。对于 Graph 与并行拷贝，使用时间区间并集。两项消融共享同一段时间时只记一次。

**模型决定访存形状。** A1 的 24 个物理层执行 `6 + 12×3 + 6 = 48` 次访问，8 次 global、40 次 SWA，24 Q 头对应 8 KV 头。跨遍复用权重，同时保留独立的 visit 历史、短卷积和残差消息。target 有 attention sink、相对位置偏置及 global 的缩放逻辑。草稿自己的 RoPE 不能搬进 target 路径。真实 API 是一个 engine thread 持有一个 Session，`run_job` 对请求 reset。当前 prefill/verify 的多行来自同一序列。[请求生命周期](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/api/src/engine.rs#L98) · [模型、分配与 forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/inkling.rs#L571)

| 对象 | 单卡容量账或工作量 | 对架构的含义 |
|---|---|---|
| A1 工作权重 | 本地同档 UD-Q4_K_XL 文件 17,629,760,736 B，含 40 个 NVFP4 张量、154 个 Q8_0，另有 BF16/F32。权重存一份，core 每 token 访问三遍。一次激活约 3.4B 参数，全模型约 26.4B | 按真实专家并集、量化 scales、加载及解包后的暂存测。文件大小、每步物理读字节、可训练显存是不同量 |
| Global KV8 | 每次 global 的 K/V 各 1024 B 配 8×4 B scales，合计 2,112 B/位置，8 次为 16,896 B/token。204,800 个逻辑位置为 3.223 GiB。按 205,824 分配行为 3,316.5 MiB | 理想读一遍逻辑 KV 的 `3.46 GB × 84.2/s ≈ 291 GB/s` 只给字节量级。缓存复用、多 Q 头、verify 合批和多次读取都可能改变 DRAM 流量 |
| SWA 与辅助状态 | 40 个 F16 ring，各 3,072 行（含在途空间），合计 480 MiB。短卷积历史约 3.66 MiB。四路草稿 tap 在 2,048 行 × 2,304 维的 F32 缓冲共 72 MiB | 1,024 有效窗和 GPU 分配长度不同。应分别报 load、Graph capture、prefill、steady decode 峰值及 NVML 观测边界 |
| PCIe 与 CPU | 按历史 H2D 8.1 GB/s，把 3.46 GB global 数据搬回卡的估计传输时间约 0.43 秒，尚未计同步、SWA、草稿和页表 | 多轮常驻精确追加优先。冷存储或主机 offload 只有在目标负载上比重算便宜，或解锁必需容量时才成立 |

架构上维持四个可独立验证的接口边界：API 层持有渲染后 token、工具关联和实际预算。Session 持有提交位置、按 visit 的 KV/conv 与取消后的所有权。draft 和 target 用同一位置及采样合同做验证。CUDA 层按真实行数、精度与布局选择 kernel。训练产生带新身份的模型、adapter 或草稿。任务评测在这些接口之外，以同一 verifier、时限和全体任务给分。近期只需在现有入口附实验记录与对照，待多会话负载确立后再改调度所有权。[实验室引擎设计](inkling-4090-lab-v3.0/docs/04_astral_fork.md)

## 4. pi-adapted 应优先验证任务收益

发布者在 **pi 1.7.0、vLLM runtime LoRA、high、temperature 1、131K 上下文、每轮最多 32K 输出、最多 100 步**下做过真实闭环。同一 89 个 Terminal-Bench 2.1 任务各跑三次，一小时时限的 avg@3 从 **44.2% → 56.9%**，差 +12.7±6.4 个百分点，超时从 124/267 降至 67/267。pass@3 从 56.2% → 70.8%，表示三次取一次成功，不能作单次成功率。作者暂定的四小时 avg@3 为 58.1% → 61.0%（+3.0±4.7），另一组暂定的 256K/64K、四小时配置为 56.6% → 54.3%。SWE-bench Pro hard51 两小时时限、单次 66.7% → 70.6%（+3.9±14.5）。**时限和任务分布能改变选择**，本机首先验证“在给定时限内完成更多任务”。[作者评测与协议](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted/blob/14b5b5ad446a7686eb9cc9f0accfc4e7e4cb0ec2/README.md)

四小时实验中，双方三次都成功的 **33 题**平均工具调用 26 → 21、输出 15.8k → 9.8k token。它提示可以通过减少工作量节时，但筛选掉的失败题必须回到本机总分母。作者的公开轨迹 bucket 在本次匿名读取中未列出所指的 `inkling-2-mini/` 路径，这些汇总来自模型卡，未独立复算逐次成绩。训练以 531 个 coding 任务和 900 个领域任务做 AsyncGRPO，四张 B300 分给 rollout 和训练。奖励以 verifier 成功为先，另有调用和长度项。在 4090 上先检验已发布权重的外部效度。[固定模型卡](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted/blob/14b5b5ad446a7686eb9cc9f0accfc4e7e4cb0ec2/README.md) · [发布者轨迹入口](https://huggingface.co/buckets/harness-hub/harness-adapters-trajectories)

| 资产与实读证据 | 单卡用途 |
|---|---|
| 官方 PEFT 的 192 个 F32 张量为 24 个物理层 × Q/K/V/O × A/B，rank 32、alpha 64。GGUF F16 LoRA 为 26,752,000 B。独立于 tokenizer、router、专家和草稿 | 从固定 base 取 tokenizer。先在 SM89 小样本确认同版 llama.cpp 能加载该 ggml-org NVFP4 base 并实际应用外挂 LoRA，再仅切换 LoRA 做配对。核对渲染 token、模板、EOS 与真实输出预算。[PEFT](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted/tree/14b5b5ad446a7686eb9cc9f0accfc4e7e4cb0ec2) · [正式 GGUF](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted-GGUF/tree/610e917bb610be98cbfd0873ad1f28c56775cea5) |
| 正式 merged Q8_0 为 **27,820,099,264 B，即 25.91 GiB**，仅权重就超过 29 总显存。发布路径是从 GGUF BF16 base 合入 F16 LoRA 再量化。转换前的部分专家已是低精度 | 作为注意力张量与数值参考。Astral 当前全目标权重驻 GPU，无动态 LoRA，关键路径也不支持 IQ4_NL。主试验避免用 Q8 CPU offload 混入时延差异。[正式转换说明](https://huggingface.co/harness-hub/Inkling-2-Mini-pi-adapted-GGUF/blob/610e917bb610be98cbfd0873ad1f28c56775cea5/README.md) · [转换工具版本](https://github.com/ggml-org/llama.cpp/tree/33aeb17f85869279e3821f746bc645357139bc2c) |
| 第三方 metazero NVFP4 为 **17,627,963,488 B**。实读完整 GGUF 头与对应 ggml-org base 一致，6 个适配注意力张量各抽查 4 KiB 与正式 merged Q8 一致，4 个控制张量抽样与 base 一致。另有 **17,629,760,736 B** 的 UD-Q4_K_XL，与实验室 A1 大小及量化类型分布匹配 | NVFP4 对应 ggml-org base，UD 对应本机 A1，建立两对独立身份。UD 优先回答“替换当前基线是否值得”，NVFP4 优先回答“受到严格控制的权重拼接是否保留适配效应”。发布者 WikiText KL .0035/.0033 为代理指标。两者本次均未全量下载或在卡上加载。[第三方固定树](https://huggingface.co/metazero/Inkling-2-Mini-pi-adapted-GGUF/tree/22aa54b05963fa19632c02f0354f2c0dba48cb72) · [ggml-org base](https://huggingface.co/ggml-org/Inkling-2-Mini-GGUF/tree/0bdc580634ceac4c4d921f452777bf44228de9af) |

**落地顺序。** ① 校验发布的全文件 SHA、96 个目标张量、所有未修改权重及 scales、tokenizer 与模板。若 UD 存在额外差异，只判定整套候选的效果，干净归因转用已核对张量的 NVFP4 配对。② 在真实 pi 客户端复演工具请求、历史关联、流式停止和取消。`high` 是模板参数，R3 是执行深度，两者分别固定。③ 在同一 Astral 版本做 A1 / adapted 的 R3 plain，先小样本，再用一个冻结候选盲评。④ 在各自同一 target 内分别启用 DSpark、DFlash2，重做 T45/T50、长序列接受谱与任务时间。target 变化会改变 hidden states，base 的最佳草稿或 k 未必适合 adapted。⑤ 只有现成候选不满足归因时才自制 GGUF，按固定映射流式处理每个张量，在验证过的矩阵方向上用 FP32 累加 `ΔW=(α/r)BA` 后按对应配方量化，并逐张量对齐官方 reference。宿主仅约 62.46 GiB，避免同时展开多份 26B 权重。

## 5. CUDA、Graph 与 GR8 的可移植部分

**先用 T53 区分三类时间。** 旧 T42 trace 重分组后，图内 kernel 间隙约 **38.6–47 μs/步**，跨回放约 **0.87–1.10 ms/步**。图内 copy/memset 按操作节点计，已从间隙排除。29 上旧 `t53_gaps.py` 为 `6b17fb03…`，仓库新版为 `6f999a24…`。应在实验目录运行固定新版，逐 launch 分组。K23 的可移除量包括确能合并的 kernel 固定成本和对应空隙。跨回放区间还可能含同步、传回 token、CPU 决策、输出和 profiler 扰动。单凭 trace 不能将两者都计为可消除时间。[新版分析工具](inkling-4090-lab-v3.0/tools/t53/t53_gaps.py) · [T53 设计与台账](inkling-4090-lab-v3.0/docs/07_tasks.md)

**最小测量。** 在同一 hash 上采短请求、32K、64K、120/128K、204,800 输入，固定输出长度、实际 prompt、冷热状态、草稿身份和 k。各长度按显存可行性运行。短 plain 的 T53 ⑤用无 profiler 的约千个串行空 kernel 图估计每个可删节点的固定成本。⑥对比 Graph/node trace 和无 profiler 的逐步墙钟。跨回放成本达步时 5% 才另开后续实验，用固定 token 的设备循环拆分回读、逐步 host 派发与实际可移除时间，另测流式输出和取消粒度。长文将 prefill、draft ingest、每次 global/SWA、draft、verify 与提交拆开。候选和基线至少三次交替，无 profiler 的墙钟做结论，给逐次值、散布、温度/时钟与功耗快照。请求或 token 观测量足够时另报分位数和分母。K23 单一融合要求整步可省时间上界 ≥3%。

29 的 `nsys` 为 2023.3.3，历史 CUDA timeline 可查。`/usr/local/cuda-12.3/bin/ncu` 为 2023.3.1，驱动限制普通账户读取硬计数器。先用 nsys、CUDA event、ptxas/SASS、真实形状微基准和单变量消融做决策。在 29 保持现有配置。只有真实热点的两种解释会改变下一步实现、计时和消融又无法区分时，才按[Lab 计数器条件](inkling-4090-lab-v3.0/docs/02_site_and_safety.md#ncu-on-demand)申请短窗口，以 R610 按账号的最小权限核查所需指标。采集时记录分母、回放模式和 cache control。Nsight kernel replay 会改变缓存和测时条件。`lunwen2.md` 的 4060 Laptop FP32 1024³ GEMM 为 1.005 ms 对 cuBLAS 0.360 ms，示例 compute 85.1%、FMA 22.1%、DRAM 4.7%、no eligible 51.8%。一个聚合 throughput 可由某条管线主导，MIO stall 也有多个成因。缺原始 report 时仅采用诊断方法。[Nsight Compute Profiling Guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html) · [计数器权限](https://developer.nvidia.com/nvidia-development-tools-solutions-err_nvgpuctrperm-permission-issue-performance-counters) · [Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html)

GR8 源码核至 `8a6c3df7`。#615 的测量来自 `6b874803`，在单张 **RTX 5090、SM120a、EXLR8 bit325、MTP7** 上，Code/Math 单流为 328.1/424.5 tok/s，四并发合计为 764.6。#640 的 4K prefill 5,033.5 → 10,076.1 tok/s 同时改变 chunk 512→4096、MoE 计算和工作区。相同设置的 64K 单/双缓冲为 7,636.6 → 7,882.8（+3.2%），多占约 0.98 GiB。#684 的草稿前缀跳过仅验证一个 32-token 贪心样本。#693 的 grouped kernel 改变数值，需独立分档。本机借鉴内存生命周期、布局和评测方法，性能数值留在原机型。[GR8 性能原表](https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/docs/INKLING.md) · [#615](https://github.com/kindlingai/gr8/pull/615) · [#640](https://github.com/kindlingai/gr8/pull/640) · [#684](https://github.com/kindlingai/gr8/pull/684) · [#693](https://github.com/kindlingai/gr8/pull/693)

| 方向 | 本地证据、原型与停止条件 |
|---|---|
| **G8-01，冷长请求 DFlash2** | target 完整 prefill 和四路 tap 保留。只对 reset 后已明确选择 DFlash2 的冷路径跳过不再可读的整块草稿导入。设 P 为前缀长度、B 为草稿 block、W 为草稿窗口、C 为实际草稿容量。首行最早读取位置为 `a=max(0,min(P+B,C)−(W+B−1))`，保守跳过终点（右开界）≤`max(0,a−1)` 的整块。P=204800、B=8、W=2048、常用容量充足时，100 个 2048 行块中有 99 个草稿导入满足条件，**target 的 100 个块全部执行**。本次 CPU 枚举 280 组长度/窗口/容量，保守界均未越过首行读界，直接用 P−W 在 38 组紧容量边界失效。这些是合成边界。未测 TTFT。验证绝对行号、首轮 proposal/score、接受与回滚，并加入故意漏首个有效行的负控。若预注册以 TTFT 下降 3% 为目标，可删阶段占比不足 3% 即停。[草稿导入](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/dflash2.rs#L315) · [CUDA 读窗](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/kernels-src/cu/dspark.cu#L161) |
| **K18/K20，global attention** | 老 128K 单行 FP8 的 GK4→GK8 已从 530.14 降到 403.50 μs/global visit。去反量化消融仅到 509.89。先验证三 Q 共同读取，维持 per-head 归约顺序。64K 八行 verify 的 base/noload/nocomp 为 896.6/626.9/239.0 μs，提示另验计算路径。消融时间不可加和。先和当前四行 SIMT 比一个 SM89 多行 MMA 候选，形状含 1/4/8 行和 3/5/7 尾块。R4/R8 历史占 168/218 regs，128 线程 CTA 粗算受寄存器限制至多 3/2 CTA。候选每个 global visit 约 ≥10% 且整请求超噪声才深入。[单行原表](inkling-4090-lab-v3.0/tools/k18/results/step0.txt) · [多行消融](inkling-4090-lab-v3.0/tools/k18/results/step4.txt) |
| **G8-05/06、K13/K22，MoE 与布局** | 针对真实 prompt 记录每专家 M、激活专家并集、padding、token 分组与访存。同一路由比较原 fused 路径、小 tile（如 8 专家）单缓冲转换+GEMM、相同 tile 的事件重叠。整层 BF16 约 1,944 MiB，双槽约 3.8 GiB，已超历史 200K 余量。scratch 逐缓冲查生命周期，Graph 捕获后地址必须有效。GR8 的 block-scaled MXFP8 指令依赖 SM120，Ada 可借布局研究原生 BF16/FP8，但其某 FP8 attention 配置约 95 KiB/CTA、384 线程，SM89 的 100 KiB/SM 至多 1 CTA、12/48 warps。先查 registers、spill 与实际发射。[GR8 kernel](https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/attn/ink2_attn_tc_fast.cuh#L623) |
| **G8-02，DFlash2 导入缓冲** | 五个缓冲 2,048→512 行理论上从 176.31 降至 44.08 MiB，另有 72 MiB tap。需要指出这约 132.23 MiB 能解锁的具体负载，再核同形状的实际峰值、分片开销和正确性。容量门单独判定。[GR8 缓冲预算](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md#10-g8-02独立缩小-dflash2-导入临时缓冲) |
| **G8-03/04/08，草稿资产与 head** | G8-03 固定 target，分开筛 Q8 body 与低位 selector，核提案链、接受率及净驻留。selector 理论省 140.42 MiB，另加 137.37 MiB head 表时净余约 3 MiB。G8-04 的全词表筛选归 T57，head 占整轮 <5% 即停，达到才测净 ≥3%。G8-08 的固定 16 候选 reach-DP 与冷启动缓存分别等待离线信号或启动归因，候选外 token 仍可能影响选择。[GR8 草稿头](https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_dflash2.cuh#L1810) |
| **G8-07，权重量化与新模型** | EXLR8 多 bank bit225 `3037e66b` mean KL .041282，独立 bit225 `13a7cf93` 为 .03658，属两个资产。前者相对纯 k2 多占约 729 MiB 的 routed trellis。保持 DEFERRED，按下列条件重开。[多 bank 资产](https://huggingface.co/kindlingai/inkling-2-mini-exlr8-k2-k3-k4/blob/3037e66b3f01003ddf2c62b7e1d9469c59104609/README.md) · [独立 bit225](https://huggingface.co/kindlingai/inkling-2-mini-exlr8-bit225/blob/13a7cf934dfa21be1c3bc897c76a3bc967bee98f/README.md) |

<a id="reopen-exlr8"></a>

**EXLR8 重开条件（G8-07，N2）。** 先取得以下任一项本机证据。其一，明确哪组真实任务、上下文或并发数受当前峰值限制，并用实际设备字节预算说明新格式有机会让该负载可运行。其二，同身份 T53 或专项剖析显示，专家权重读取有足够大的可删关键路径份额，扣除额外工作后仍有机会跨过预注册的整轮收益门。读取占比需用真实路由、每步专家并集与 core 三遍的累计成本估计。两项均无证据时维持 DEFERRED。[G8-07 独立设计](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md#15-g8-07循环感知量化与-exlr8-格式研究) · [现有处置](inkling-4090-lab-v3.0/research/20261201/review.md#gr8-kv-disposition)

达到上述任一条件才固定单一资产的 revision、variant、张量、原始码流与侧表哈希。先用上游逐值参考验证一个真实专家矩阵的 CPU oracle，涵盖 EXLR8 v2 文件标签实际使用的 pmcgx、位序、矩阵重排、Hadamard、侧 scale 及缩放前 E4M3 舍入与饱和，并验证错误位序、码本或 scale 顺序的负控。oracle 通过后，在原任务的单卡窗口内用 SM89 对相同解码权重验证 GEMV/小 M GEMM 的计算误差与时间，再与当前 NVFP4/Q8 真形状比较。净账含侧表、对齐、额外常驻与临时工作区、译码/旋转及转码的时间和峰值。固定源模型、路由/输入、设备、运行合同与留出集。若比较位宽分配，均匀、多种子随机、路由热度和逐遍误差敏感度四臂用相同实际设备字节，报告 router flip、逐遍残差和最终质量。完整候选用独立资产 ID，按同一任务质量门比较当前 A1，并复验目标长度及草稿接受率。[格式与 SM89 验证顺序](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md#153-v2pmcgx-的-cpu-oracle-在-gpu-实现之前)

固定资产的参考解码无法复现或 SM89 计算误差越界时，停止并归档。后续按重开理由验收。容量路线须让指定负载在峰值预算内运行，带宽路线须扣除译码等开销后达到预注册的时间收益，两条路线均须守住既有任务质量门。如果另行主张同字节增质，才要求独立留出集显示质量改善。单矩阵结果达到对应门槛后再提议 loader 或整模型适配。

## 6. KV 的四个问题分别结算

**A. 同一会话能省多少重算。** 先从真实 pi 多轮轨迹抽取渲染后的 token IDs、模型与模板身份、target 已消费位置、已发给客户端的 token、pending/correction、停止与取消原因。对相邻请求计算能从安全状态继续的前缀，以及在相应长度桶重做那段 prefill 的时间。字符串相似度、输入 token 降幅及缓存命中率均不能直接换算节时。分三种模式实测：完全未加载草稿的 plain、草稿已加载但本轮 plain、正常 spec。当前已加载草稿可能在 prefill 时维护其上下文。[API reset](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/api/src/engine.rs#L147) · [KVX 原计划](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md)

若机会够大，KVX-01 先在受信 runner 的同一会话试一个常驻 target，原地继续完整 consumed 前缀，只计算新增 suffix。记录 slot、绝对位置、SWA ring、conv、边界 logits 和采样位置。异常写入边界未知则丢弃该状态，重新冷算。完整命中时必须有对应已提交行的 logits 或能恢复并重算尾部，简单把 pos 减一会留下错误的 conv 历史。用逐 token 以及相同 chunk 的冷算做精确参照，另测普通冷 prefill 因 batch 形状变化产生的数值差。覆盖模板变化、共享文本但不同会话、停词、首 token、取消后重开、窗口回卷。KVX-02 只在恢复能摊薄成本时保存 checkpoint，仅复制有效 SWA 历史就约 160 MiB，另有 conv 和 global 状态。KVX-03 再加 spec 的 draft ring、最后提交行、未接受尾部、草稿源切换和 RNG。token 已发送、target 已消费、verify 已算到三者可能不同。

pi-context 会改变提交给模型的输入，pi-adapted 会改变模型的输出决策。对 KVX-04 先在固定模型上做 **原始历史 / 上下文折叠 × cold / 同输入精确复用** 四格：同一行比较 cache 实现，两行比较缺失信息与任务正确性。折叠决策、旧后缀重算、工具结果引用和冷/热节省均落在真实任务时间上。最后才组合权重适配，并单列 pi 客户端及插件版本。编辑后复用沿用 T29 的有限域，只在首个 global 前最多五个 SWA 层、保守 guard 为 `1032g` 时检验，后续 global/core/coda 完整重算。[pi-context 固定版](https://github.com/lkyprogramer/pi-context/tree/243bd0f0d58f15d404c09da4780421467a75c571) · [NOOA 上下文管理](https://arxiv.org/abs/2611.34147) · [AKV](https://arxiv.org/abs/2610.28577) · [CLM](https://arxiv.org/abs/2609.37725)

**B. 长生成能少读多少。** RoCoKV 值得保留为 **T61**。它用滞后的输出熵和近期 key 冗余决定精算候选，执行扫描、选择、子集 attention。原 serving 方案保留完整 KV，所以主收益对象是读取及算术。选择集合也会改变数值。针对 Inkling，先固定 A1/R3 plain，仅筛当前回答近窗以外的生成 token。完整输入及工具返回、sink、最近 1024 个位置与当前行受保护，40 个 SWA visit 照常。先以 F16 核验全读重建。现有探针在 KV8 会拒绝读取，扩展后逐头逐位置校验 bytes、scales、解码值与输出。全读作质量参照，按可筛的读量及关键路径估计整轮节时上界。在相同平均远端预算下比较固定选择、随机负控、熵/冗余、自适应逐遍重选，以及物理层 11/17 只传候选索引但读取本遍 K/V 的版本。按任务、层、遍、位置、头区分漏失质量、top token 改变、额外扫描和每轮真实时间。贪心温度下采样分布熵退化，预先固定推理时可获得的统计量，并与固定预算比较。T28 在 128K、保留一半远端 64-token 块时最坏漏失量 0.3688，不能当作已解决。只有 T53/T60 证明整轮乐观节时至少 3%、留出数据有信号才做一个 slot 的 kernel。CompilerKV 的 prompt 保留集合与生成区增长另记，SideQuest 需要训练及单列模型身份。[RoCoKV 原文](https://arxiv.org/abs/2611.25433) · [T61 与 T28 台账](inkling-4090-lab-v3.0/docs/07_tasks.md) · [CompilerKV](https://arxiv.org/abs/2602.08686) · [SideQuest](https://arxiv.org/abs/2602.22603)

分享讨论提出先复用上一遍的候选索引，再根据 query 变化或集合稳定性决定是否重选。它给 Inkling 增加了一个比“开稀疏注意力”更具体的实验：在固定 token 上比较第 1→2 与 2→3 遍，用当前遍的全量分数求最佳集合，再分别测上一遍索引的召回、当前遍保留的注意力质量和输出误差。Jaccard 可做诊断，启用阈值只能用线上当时可得的量，在未见轨迹上验证。三 Q 头共表时报告各头尾部损失。若触发重选或为判定稳定性已付出一次全扫，要从节省的选择时间中扣除。论文 AIME25 的 1.27× 延迟加速与 38% 吞吐提升来自另一模型和服务环境，两指标的生成分母也应分别复核。[分享讨论](https://chatgpt.com/share/6b0d457e-13d8-83ea-b9e4-7ab166e8bfbe) · [论文及附录](https://arxiv.org/html/2611.25433v1)

**C. 循环遍是否能共享值。** 固定 R3 的 R4 三臂先限 ≤8K：A 保留每遍真实历史，B 用末遍写远历史、保留本遍近窗，C 后遍读取首遍的 core-global K/V。B 的分界为 `cut=pos−W+1`，考察 W=1/8/16，窗口必须覆盖同时在途行，逐个比较合法 chunk 划分。明确 prefill 是否照常逐遍存，比较逐位置读者、写者、conv 与 chunk 边界。理想条件下将八个 global slots 减为四个，204,800 位置最多省约 **1.61 GiB** global KV8。若只改 decode 后缀或物理分配未改，实际释放远低于此值，可能为零。近窗、映射、COW 和暂存另外计。每遍 Q、attention 与 SWA 仍要执行。训练与推理都采用共享拓扑可独立研究，必须用相同训练预算的 per-pass 模型做对照。[R4 三臂与原边界](inkling-4090-lab-v3.0/docs/06_loop_research.md) · [KV Replay](https://arxiv.org/abs/2611.19446)

**D. 是否值得换编码或迁移。** LoomKV 的可逆字节编码可在 CPU 用现有 FP8 payload *连同 FP32 scales* 验证。若 3.223 GiB 的实际对象可达原文示例 0.85 存储比，毛节省约 0.48 GiB。再扣索引、缓冲、解码工作区。存储恢复后逐字节相同与 kernel 直接读压缩页是两次独立验证。先测 encode/decode+搬运 vs 冷算，找到会跨过容量边界的真实任务再改 allocator。对于全模型编辑后沿用旧 suffix 的 SCR，以及 learned KV Drop，另列近似模型质量。只有实际任务负载证明精确方案覆盖不足才进入。[LoomKV](https://arxiv.org/abs/2611.32954) · [KV 计划的容量与迁移实验](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md)

<a id="reopen-batching"></a>

### 普通连续批处理的重开条件

**固定证据。** 引擎 `feature/continuous-batching@e922641` 尚未合入。其跨请求路径每个活跃请求独占 sequence slot，多请求 decode 用 plain。分支记录的 teacher-forced `batch-check` 在 1–64 条序列的 plain 贪心对拍中最大 logits 差为 0。服务压测用单卡 H100 PCIe 80 GB、`UD-Q4_K_XL`、`--ctx 2048 --max-seqs 64`、随机 512 输入 / 128 输出、`ignore_eos`。Astral plain 在并发 1/8/32/64 时聚合输出为 147.8/410.6/594.2/646.3 tok/s，同时 TTFT p50 从 112 增至 4,822 ms。分支在有其它请求加入时将单流 DSpark 切换到 plain。长上下文、SM89、多请求采样和投机跨请求的数值、容量及延迟仍需独立验证。[固定分支设计与原表](https://github.com/lkyprogramer/inkling-4090-engine/blob/e922641816f5cce4b0f1603c9937362674f3e600/docs/serving/continuous_batching.md#L19-L76)

**本机准入。** 先用真实请求到达与工具等待轨迹回放现有串行路径。按长度和任务族记录排队时长、各时刻可立即推进的独立 ready rows 数及重叠时长，并估计等待合批的代价。只有经常出现至少两个可同时推进的独立请求，且串行队列等待有可测代价，才算有负载依据。另按目标长度桶核算每个活跃 sequence 的 global/SWA KV、卷积状态及相应工作区，计入跨请求 prefill 高水位、Graph capture、模型及需保留的草稿。至少两个目标状态有峰值余量才可提议原型。固定分支按配置上下文为每个 slot 预留 KV，容量用 SM89 候选的实际布局核算。[当前串行入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/api/src/engine.rs#L98) · [T53/T60 台账](inkling-4090-lab-v3.0/docs/07_tasks.md)

**验证与停止。** 在原有单卡窗口内，用同一构建、模型、tokenizer、冻结请求和到达序列比较串行 plain 与小并发 plain，另将当前串行投机作为实际服务成本参考。分别报告并发 1 与目标并发的 p95 TTFT、p95 ITL、排队、已交付 token 吞吐、任务完成和池峰值，预先锁定单并发回归容差和目标负载延迟门。验证单请求贪心对拍、slot 隔离、停词、断连取消与 slot 回收重用。默认保留串行，覆盖明确关闭、未知或不支持形状、多状态超预算时的串行回退，并验证回退后首个请求状态。ready rows 或余量不足时继续 DEFERRED。原型一旦出现语义或隔离失败、单并发或目标并发 p95 越门、吞吐净收益无法覆盖排队和损失的投机收益，或回退不可靠，停止晋级。[服务与任务验证](#8-让正确性速度和任务质量落在同一条验证链上)

## 7. 循环深度、训练与草稿模型

### CDB 的两种收益需要两个前提

单活跃会话可因少做一遍而获益。CDB 的 refill 还需要其他独立请求有 ready rows，才能用同一核心权重让不同深度的 token 合批。论文在单 H100 80 GB 上，Ouro 1.4B（0–24–0、R4）refill 为 1.32–1.53×，Huginn 3.5B（2–4–2、R16）no-refill 为 1.30–1.37×，后者达论文端到端估计上界的 **83–96%**。无早退时约为基准吞吐的 95–99%。复现 tag 按真实长度构造固定随机 token，重放 exit trace，保留 gate 的计算和 D2H 成本，长度上限 16,384。Inkling 是 MoE，必须用真实 token 或冻结真实路由，另在自由生成中评价 gate 的质量。Loop-SGLang 的现行代码和论文复现 tag 各有身份，vllm-rlt v0.2.0 对推测解码也有固定深度、greedy、状态策略等限制。[CDB v2](https://arxiv.org/html/2608.09444v2) · [论文复现代码](https://github.com/kschwethelm/continuous-depth-batching/tree/9b96d920be3539da5cfe21d4b1221d57cfbfd268) · [Loop-SGLang](https://github.com/kschwethelm/loop-sglang) · [vllm-rlt v0.2.0](https://github.com/InferMatrixLab/vllm-rlt/releases/tag/v0.2.0)

**先与当前最强无损路径竞争。** A4 VarLoop 是单独的研究权重，后段 midtraining 以 1:2:6:2:1 选 R1–R5，后训练 R3。模型卡的固定深度 DeepSWE v1.1 分数 R1/R2/R3 为 0.7/28.3/47.4%，已有显著任务风险。T32 短样本 A4 R1/R2/R3 plain 每 token 为 3.67/5.42/7.18 ms，R3+DSpark 为 200.2 tok/s（4.995 ms）。想比它快 1.10×，预算约 **4.54 ms/提交 token**，按这三个点线性估算，未计 gate/history 时平均只能用约 **1.50 遍**。论文两种异步 lookahead 最早分别在 R2/R3 退出。全 R2 的 184.5 tok/s 在这个桶已落后。若按 R2 占 70%、R3 占 30% 的等层模型，decode 理想上界为 48/39.6=1.212×。固定 prefill 占 20% 时整次仅 1.163×，额外输出还会吞掉收益。这个限制按长度和任务重算。[A4 模型卡](https://thinkingmachines.ai/model-card/tml-d24-varloop-research/) · [T32/T58](inkling-4090-lab-v3.0/docs/07_tasks.md)

**先解状态语义再做调度。** A4 先用请求级固定 R1/R2/R3 建立同题质量、长度和成本曲线。T58 依次检查 L0 的 cos²≥0.25、最优 ω≥0.1，L1 的 A4 一致率≥0.967、mean KL≤0.005，再看 ≤1% 错放、平均深度≤1.6 的离线筛选。真正逐 token 早退先试一个 R3→R1→R3 的强制轨迹，对比深历史补算、last-exited 近似和 mask 负控。需要定义每遍 KV 和 K/V/attention-out/FFN-out 四处短卷积最近三行的来源，保留跨遍 residual/message bank。CDB last-exited 填充缺失深 slot 仍占这些 slot。single-slot 是另一种拓扑。论文固定深度 GSM8K 上 Ouro per-pass 78.09% → single-slot 0.23%，Huginn 30.93% → 32.52%，说明共享质量依赖模型。A4 原生草稿 tap 对应 48 visits，现行末 tap 与 slot 总数校验会拒绝 R1/R2。先以全 R3 对照原图与分段执行的逐 token 一致性、无退出开销。混深接受验证需另行实现其语义。只有单会话先达到任务门、真实并发确有等待且容量可容纳多个状态，才做固定 trace 下 B=2/4 的普通按 token 合批、no-refill 与 refill 配对，测试所有权、抢占、取消、公平性、p95 TTFT/ITL。[跨遍 forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/inkling.rs#L1403) · [CDB 的模型与系统实验](https://arxiv.org/html/2608.09444v2)

### PocketRL 与 T52 各自回答什么

PocketRL 的 ActGRA 用输入激活的随机线性组合做 QR，以低秩保存梯度和优化器状态，再回写稠密权重。论文常用 rank 128、每 8 个 update 刷新。1.5B 部分矩阵测得保留平方梯度范数 45.5%，随机基为 7.3%。7B 的 BF16 权重另配 4-bit 舍入余项。113→18 GiB 是常驻训练状态估算。Qwen2.5-Math-7B 的主实验是 **一张 5090、峰值 22.5 GiB、500 步 7.3 小时、估算 $4.71**。1.5B/27B 主实验峰值为 15.8/31.1 GiB，27B 用四卡。短 benchmark 表才是 14.3/27.6 GiB。开源包的 native rollout 与论文的 colocated vLLM 有区别，4090 的实际峰值、速度、长输出和收敛均需重测。[PocketRL v1](https://arxiv.org/html/2611.37942v1) · [固定源码与配方](https://github.com/dualverse-ai/pocketrl/tree/82ffdcc5b8bc4f02975c4c824c2bd1ea92448a09)

对 Inkling，26.4B 仅 BF16 权重下限就约 49.2 GiB，稀疏激活和低位 optimizer 无法免掉全权重驻留。T52 先固定 LPW00 的数据与资产合同，再过 LPW01 原生深度信号、LPW02 真实 packed 专家反向梯度与峰值两项技术门。对 B0 无训练锚和 S11、W31、W33 三个训练臂，先按等有效目标 token 筛，再按同题 ID、顺序及更新数做确认，分别报告步数和 token 预算。R3 下 W31/S11 判断深教师效应。W33 区分相同教师下学生深度。128 题只筛方向，确认按既有至少 512 题与首轮最多 10 GPU·h 约束。只有 T60 找到可重复失败、可验证奖励与独立留出集，才从冻结主体的监督 gate/LoRA 或 1.5B RLVR 小试起步。训练奖励先核验交付是否正确，再把工具次数和 token 成本作为次项。过早停止、短而错、绕过任务约束均计失败。[T52 实验设计](inkling-4090-lab-v3.0/STRATEGY.md) · [PocketRL 配方差异](https://github.com/dualverse-ai/pocketrl/blob/82ffdcc5b8bc4f02975c4c824c2bd1ea92448a09/docs/recipes.md)

### SpecZip 适合草稿再训练的哪个阶段

SpecZip 缓存并压缩**训练草稿模型的 target hidden states**。PCA 配反向注水分配位数，极端 token 可保留 BF16，训练后可将合适的投影折入草稿输入层。DFlash 的 16× 压缩在作者四个 target 上保留 BF16 草稿接受长度的 98.96–101.46%。把投影直接套到已用 BF16 训练的草稿，作者的 MoE 草稿实验下降 4.48 个百分点。部署直接输入原生 hidden states，无需在线 codec 或解压。1.35M prompts 大实验缓存 34.44→2.16 TB，比值另未计 655.6 MB codec 和每 token 5 B 的 ID/loss mask。训练用 8×H200，服务测量用单 H200。2.27–3.51× 的服务加速分母是 AR，对同配方 BF16 训练的 drafter 差异 <1.5%。一个十轮训练设置计入首次采集后约 1.39×。论文指向 DeepSpec/Speculators，本次未定位到可直接复现整套方法的作者实现。[SpecZip v1](https://arxiv.org/html/2611.35534v1) · [DeepSpec](https://github.com/deepseek-ai/DeepSpec) · [Speculators](https://github.com/vllm-project/speculators)

本地四路 × 2,304 维若按 BF16 离线采集，每 token 18,432 B，10 万/100 万 token 为 1.72/17.17 GiB。这和在线 F32 tap、草稿 KV、目标 KV 各有独立预算。先看新 target 下的分桶接受率，T55 用现有记录比较 plain/k/草稿源，T57 测 head 占比，T54 的共享采样噪声先过 CPU 对照，T56 的旧短提示未建立相对 DSpark 的同轮收益。若剩余损失来自草稿与 target 不匹配，先比较现成草稿、BF16 原始特征同配方重训、简单 FP8/INT4 训练三类基准，固定 dense target verify、训练题与 held-out。确有磁盘或重复采集瓶颈再加 PCA-RWF，同总字节比较不同量化分配。重训后复跑 T45/T50。DFlash2 的四路 concat→FC 与 DSpark 的分层混合不同，应逐个验证 tap 对应的逻辑 visit、归一化与投影顺序。记录含采集与转码的总训练时间、分位接受长度、每轮交付、峰值和最终任务时间。[本地 DF2](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/dflash2.rs#L221) · [本地 DSpark](https://github.com/lkyprogramer/inkling-4090-engine/blob/d735c9142a87a45aa081e96b56c0d5b4dd019db1/crates/model/src/dspark.rs#L48)

## 8. 让正确性、速度和任务质量落在同一条验证链上

| 验证层 | 对照与产物 | 什么结果足以做决定 |
|---|---|---|
| 构建与数据身份 | 同 build 重跑，记录二进制、模块、目标/草稿/LoRA、tokenizer/template、实际请求、seed、绝对位置、KV 格式与容量。独立标示 cold/warm、已加载草稿、capture/replay | 缺身份的历史数据只用来选择要复测的桶。每个候选有关闭开关或可选择的独立模型 |
| 数值与状态 | 原实现作 reference，逐位置对照 logits、greedy 和固定 seed 的 token、全部接受/首处拒绝、conv 恢复、停止后下一次请求。N0 保持承诺的可见状态与采样结果。改变归约或精度的 N1 重跑 num-3、长文 num-4L 与 G2。N2 新模型和有损 KV 单列 | T45/T50 检查同一 target 下 plain/spec 一致。改变草稿策略可改变接受谱，须同时考察目标输出和每交付 token 耗时。负控必须能触发失败 |
| 真实服务与协议 T59 | 旧版与候选用固定 tokenizer 回放两轮工具、同名/乱序、畸形 JSON、跨 token/Unicode 停词、截至预算时半个工具块、SSE 和非流式断开。检查副作用、结束原因、GPU 真正结束的时间 | 复现旧问题，并证明候选在真实 HTTP/pi 下处理正确。缺关键 fixture、仅有 selftest 或离线模板对齐不算闭环 |
| 工作负载归因 T53 / T60 replay | 真实短代码、长输入短答、长推理生成、重复工具历史、低可复用新输入各成桶。固定输出的 replay 定位执行差，真实停止记录新旧首处分叉。冻结的上轮工具响应可复现 | 每桶记录 TTFT、prefill tok/s、已交付 tok/s、每轮有效提交与废弃、队列与工具墙钟、峰值显存。报告单流与聚合吞吐的各自分母 |
| 自主任务 T60 | 先用“读文件→修改另一个文件→运行测试→修正→交付”通一条真实链，再按代码修复、检索、多跳和工具状态任务分层。各臂独立干净快照、相同工具和预算，隐藏验证器先用正确解、空解和可信错误解校准 | 防止输出短却未交付、虚报成功、重复调用和错误停止。记录全部计划、实际启动、成功、失败、取消、未启动及原因，另报实际占用和每成功任务 GPU 秒 |

设全部计划任务数为 `N`，时限为 `D`。在时间 `t` 前已由独立 verifier 确认成功的比例记为 `F(t)`。用 `L_D` 表示平均有上限的完成时间：按时成功计实际耗时，超时、错误交付或未成功计 D。资源消耗另外记实际值。统一截止口径下，`L_D = ∫₀ᴰ [1−F(t)]dt`。报告双方都成功、仅 base 成功、仅候选成功、双方均失败四格，附失败轨迹。相同任务的多 seed 视为相关样本，按 task/family 保留配对区间，开发筛选与最终盲评使用独立题组。分不同 D 时预先确定主桶或归一化权重。

沿用质量补充方案的**待预注册采用门**。性能候选要求自主完成率差的单侧 95% 下界 ≥−2 个百分点，且 `L_D` 改善至少 10%、区间支持改善。可靠性候选看点估计 ≥+5 个百分点且配对 95% 下界 >0，并检查关键约束。若结果不足以证明非劣，保留“不确定”。30 个独立零失败样本仍对应约 9.5% 的单侧失败率上界。三次内核交替、30 题筛选和最终采用需要不同的证据。对于显存优化，另列“新增可运行的任务/上下文”与该任务的质量和时间。[原评测定义、区间与门槛](Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md) · [实验室验证规范](inkling-4090-lab-v3.0/docs/05_validation.md)

## 9. 下一批实验及其交付物

| 窗口与依赖 | 做到哪里即可交付 | 决策 |
|---|---|---|
| 现在，CPU 工作 | 复用 T59-B 已归档的 HTTP 正例和负控、T62 已验证的 CPU 读窗与越界负控。补齐 T60 任务清单/oracle、真实渲染 token 与 KVX-00 账本，固定 adapted 对照资产和 tensor 清单 | 得到能判错的 runner、逐项身份与预注册候选。此阶段不修改服务默认行为 |
| M1 收尾 | T37-A 的 8 对与配对分析已归档，按预注册停止 B。T38 独立设计或有界结案 | 明确通过、无收益或不确定。有效失败 seed 保留，避免把探索训练的 OOD 指标当成 26B 模型证据 |
| 已启动的性能窗口 T53 | 依台账约 2 GPU·h 的估算，先产出当前可执行文件的长度×草稿×采样表、prefill/生成分解、回放间隙和峰值。按[台账⑦–⑧](inkling-4090-lab-v3.0/docs/07_tasks.md#t53-attribution)分解逐块建图耗时，由实测结果选一个热点交给 kbench。旧二进制缺失时单列不可比 | 输出以“每任务最多可省秒数”为单位的候选排序。长 cold 的 DF2、长 verify、多轮重复 prefill、短 host 等只挑有信号的一项 |
| T52 前置与 T59/T60 独立串行窗口 | T52 先拿真实 packed backward 正确性、峰值和原生深度信号。T59 冻结通过 HTTP 的 build，再做 T60 base 与一个同量化 adapted 的筛选和独立盲评 | 输出可行训练配方或止损记录，以及 base/adapted 的四格、`F(t)`、`L_D`、失败分类和资源账。论文或离线 KL 不代替此报告 |
| 选中一个系统候选后 | 对照同身份的 baseline、单开候选、关闭回归。两个单项通过才做 2×2 组合。保留模型、运行配置、轨迹、逐次原始 timing 与 verifier 结果 | 通过哪一桶就标哪一桶，按新关键路径重算其他项。最终维护由任务质量、时限、GPU 秒和峰值显存组成的可选配置表 |

**本次证据范围。** 阅读了既有三份总案/质量方案、两份独立计划、Lab 台账与历史提取记录，对照 Git 更新、29 运行现场、固定版模型头、论文正文与作者项目源码。三份外部输入位于 `/Users/luo/Documents/codexPlans/`：`lunwen1.md`（SHA-256 前缀 `fd65d563`）对应 §7 CDB，`lunwen2.md`（`ae82856b`）对应 §5 profiling，`lunwen3.md`（`1175534a`）对应 §7 PocketRL。两份独立计划在本次调研时的原稿 SHA-256 前缀分别为 GR8 `9f7a6670`、KV `3631efc0`。已取得分享对话正文，跨遍索引复用按讨论中的研究建议处理，RoCoKV 的算法与性能数值以论文原文为准。仅下载论文、源码和模型元数据/局部权重作研究，未启动新的推理、训练、GPU profiler 或部署。

**可复核的本地检查。** 在 Lab 目录执行 `python3 -B -m unittest discover -s tests -p test_t53.py` 与 `python3 -B -m unittest discover -s tests -p test_m1_screen.py`，分别通过 11、7 项。G8-01 的 280 组算术检查取 W∈{4,16,128,2048}、B∈{1,4,8}，P 从 {0,1,W−1,W,W+1,2W,2W+1,4096,204800} 去重，容量取 P+δ，δ 从 {1,B,B+8} 去重。计数条件分别是保守 cutoff 或直接 `max(0,P−W)` 是否大于首读行 a。它验证边界算式，GPU ring 写入、提案一致性和 TTFT 仍需新实验。现场可复查路径包括 `runs/t50/g2-queue-20261129T194417Z.out`、`runs/t45/20261130T155459Z/identity.txt`、`runs/t50/queue-20261130T155229Z.out`、`runs/k18/20261129T014114Z-remeasure2/` 及 M1 队列脚本 `q_m1_1796084728720.sh`（SHA-256 前缀 `c7565854`）。[T53 工具](inkling-4090-lab-v3.0/tools/t53/t53_gaps.py) · [实验室归档](inkling-4090-lab-v3.0/docs/07_tasks.md)
