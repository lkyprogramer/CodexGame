# Inkling 2 Mini 在单张 RTX 4090 上的后续实验补充

初版 2026-12-01，补充更新 2026-12-02（上海时间）。适用对象为 Astral 的 A1 固定三遍推理和 A4 VarLoop 研究模型。本文记录候选方向与重开条件。执行顺序、实验预算和通过标准以实验室 07 台账为准。[07 任务台账](inkling-4090-lab-v3.0/docs/07_tasks.md) · [自动探索平台方案](Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md)

本报告的清单、原始回执和最小数值输入已随 `4090-report` 发布。只检出本仓库即可核对来源与复算主要数字。论文、上游代码和原始评测包的固定地址保存在各批清单。[证据目录与复算命令](inkling-4090-lab-v3.0/research/corpus/README.md)

12 月 2 日的后续评估用同一套状态提交与任务墙钟标准，重新检验了 KV4、kern/Lean 和社区块扩散模型，并补齐 K25 复算原件。[状态提交、4-bit KV 与块扩散后续方案](Inkling_4090_State_Kernel_and_Diffusion_Followup_20261202.md)

## 一、先回答哪两个问题

**优先查清真实任务为什么失败，以及哪段重复工作确实拉长了整请求。** 第一项复用 T59/T60 的输出阶段、客户端和隐藏判分，第二项复用 T53、KVX-00 和 K20/K24 的配对回执。R01 的 56 个请求全部声明了工具，MiaAI 的无工具修复解释不了这批失败。K20 已在 4090 跑完，局部收益可观，仍有一种冻结负载的整请求收益落在噪声内。第八节把九份新初稿按这两个问题整理为可继续、待证据和暂缓的方向。

| 方向 | 接入已有工作 | 何时值得用 29 | 停止条件 |
| --- | --- | --- | --- |
| 无工具回复的代码交付 | T59 固定原始 token 回放，T60 独立任务判分 | 找到真实的无工具客户端，且同一闭合回复经新读法能从判错变为判对 | 只有围栏计数改善、工具权限或既有协议回归 |
| 思考终止与目标量化 | 先重读 LPW01 和 R01，分别按模型和任务计数 | 同一权重、预算、深度下有可重现的失败簇，再申请最小 router 采样 | 延长预算已解释问题、路由信号在留出题上消失，或受保护专家与随机保护等效 |
| 长上下文 KV 与 kernel | T44 已有 FP8，K20 原型按原门结案为 NO_BENEFIT，K22 单看 prefill | 真实长文容量或全局注意力耗时限制了任务，且预估整步收益能越过原有噪声门 | 显存收益被暂存抵消、回滚破坏已提交前缀，或长程检索下降越过原质量门 |
| Proofline 的成本模型 | T53 实测与 T63-A 文件回执 | 校准所缺数据刚好属于已排的同形状采样时补取 | 层数、字节或时间窗口任一负控算错，就停止用该输出排序 |
| CUDA-Oxide 的 Lean 4 预览 | 与 Proofline 共用候选卡，复用 K20 的布局反例，检查 K22 的同步次序 | 有实际 SM89 候选、同形状基线和有效负控时，随原任务窗口测 | 证明对象与待测代码不同则仅保留规格证据，超出工具覆盖则转现有对拍 |
| TVP 的草稿目标 | 先用 T54/T55 的同前缀验收与轮耗时 | 实际验收器的首位匹配、后续接受长度与整轮墙钟均显示可兑现的空间 | 同算力下纯 TV 或原草稿已持平，或 T45/T50 的输出合同回归 |

## 二、当前的引擎、任务和证据

原始研究回执固定在报告分支 `9a1689d4`（CHANGELOG v3.0.73，另有已提交的 K24、LPW02 新验收门）、引擎 main `37e3d91`。12 月 1 日对 29 只读核实为 RTX 4090、SM 8.9、24,564 MiB、驱动 610.57.04。A1 为混合 NVFP4/Q8_0/BF16/F32 的 GGUF，A4 为另一套 VarLoop 原生权重。24 个物理层中核心层 6–17 复用权重，三遍展开有 48 次访问，包括 8 个全局 slot、40 个 SWA slot。Q/KV 头数 24/8、头维 128。每个 slot 保留自己的 KV 和卷积状态。这些数决定了跨卡、跨模型结果的可比范围。[模型与容量表](inkling-4090-lab-v3.0/docs/01_model.md) · [引擎逐遍状态](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/model/src/inkling.rs)

- **协议和真实任务。** 候选二进制 `41a38c57…` 来自引擎 `0457bc1`。G2 全项通过，T59 的矩阵 12 格及 2 个追加协议格得到预期结果。Claude 已补完此前暂停的 SSE、T50 采样和 DFlash2 请求模式。SSE 输出一致，解码差异在波动内，32K 首 token 差 41 ms 只有三对样本。07 仍记 T59、T60 为 RUNNING。R01 是两个模式各 8 题的诊断。R02 已预登记每次模型请求最多 4,096 token，每题给 agent 180 秒、verifier 30 秒。需要装有 Pi 的控制机，尚无运行回执。[候选与补测交接](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/docs/design/inkling-4090-review-and-validation-20261201.md) · [R01 分题结果](inkling-4090-lab-v3.0/tools/t60/results/r01_20261201.md)
- **模型与训练。** T52 仍为 RUNNING，LPW02 已在 v3.0.76 结案为 PASS（带偏差）。LPW00 已冻结 1,024/128/256 的训练、开发、筛选切分，教师合同和采集仍缺。LPW01 在沙箱内复判冻结键，R1/R2/R3 为 94/114/117，R3 重跑为 117。LPW02 已用 32 条完整短样本跑通 R1/R3 训练与新进程重载，R1 累积 8 在 256/512/1,024 token 各为 34.78/36.67/39.27 秒每步。v3.0.75 中 gap3x 第二次按预登记的 G2 通过，G1 与原 bf16 门仍为 FAIL，分块 CE 的偏差保留。gap4 接受 eps 1e-4 的重测，原门结果保留。R2/R3 的 256/512 累积 8 步时属于未测项。LPW03 仍待教师合同，首轮需跟踪留出集 loss。[T52 回执和缺口](inkling-4090-lab-v3.0/tools/t52/README.md) · [gap3 新实验的预登记](inkling-4090-lab-v3.0/tools/t52/gap3x_contract.json)
- **内核与平台。** T44/T45/T50/T53 已通过，T54 为 NOT_RUN，T55 完成 CPU 覆盖复算后为 RUNNING，T57/T62 对应候选为 NO_BENEFIT。K20 原型二进制 `4a12c4a8…` 和 K24 的 `ee3e9451…` 各自基于独立补丁。K24 在 32K/128K/200K 的冷 prefill 中位各省 0.078/0.367/0.628 秒，超过三轮的臂内极差。上述时间属于旧原型。v3.0.75 的生命周期、长前缀 T45 与 G2 验收已通过，K24 结案为 PASS。合入 fork main 的版本为 `8e8c033`，共享检出已更新到 G2 验证的 `c07c59e2…`。K25 第 0 步已按台账通过，约 0.32 ms/步属于估算。T63-A 已交付 T53/T62 的文件回执与负控，T63-B 的来源条件见第九节。[任务台账及执行记录](inkling-4090-lab-v3.0/docs/07_tasks.md) · [原始时间复算回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/lab-replay.json)

## 三、MiaAI-Lab v3.5 与 Kintsugi 的回复交付实验

### 3.1 0050 改了什么，3/384 又代表什么

DGX Spark、RTX 5090、RTX PRO 6000 三套配方在 11 月 30 日都已收录 0050。三份补丁的 SHA-256 相同，以 `31b4d80d` 开头。因此公告中的两份 RTX 配方现已发布。5090 仓库明确写明其 A/B 在 **PRO 6000 限到约 31 GiB** 的环境执行。PRO 6000 有本机服务验证。两份 RTX 报告都没有重跑 DGX 长会话实验。整版二进制还含多项内核改动，版本间吞吐变化无法归给 0050。[DGX 配方及逐轮数据](https://github.com/MiaAI-Lab/Inkling-2-Mini-DGX-Spark-TensorFold/blob/3c1c460cc9e0d1aeee97060f99c76ea45c8de92d/docs/patch-0050-stray-call-rescue.md) · [5090 的代理硬件](https://github.com/MiaAI-Lab/Inkling-2-Mini-RTX-5090-TensorFold/blob/23771656b7e89b01cdaa937fffe074fb4e22337a/README.md) · [PRO 6000 验证范围](https://github.com/MiaAI-Lab/Inkling-2-Mini-RTX-PRO-6000-TensorFold/blob/43aa991e943862881d1c68549bb3be52c5966210/README.md)

默认打开的 `TF_INKLING2_STRAY_CALLS` 工作在 Inkling chat 的回复读出层。请求的 `tools` 缺省、为 null 或空数组时，模型有时已把代码写入工具频道。补丁把可识别的代码写回文本围栏，其他动作可作为带说明的文本返回，客户端才能读到。它也启发式识别一类没有 content 标记的后续消息头。非空工具表即使指定 `tool_choice="none"` 也走已声明分支。另一个开关 `TF_INKLING2_IMPLICIT_CODE_TOOL` 会改变提示，默认关闭，作者的小样本中打开它改变了 30 个普通回复中的 22 个。默认读出修复、提示干预和权重量化应各做一组实验。[0050 请求入口、渲染与测试](https://github.com/MiaAI-Lab/Inkling-2-Mini-DGX-Spark-TensorFold/blob/3c1c460cc9e0d1aeee97060f99c76ea45c8de92d/patches/0050-inkling2-stray-tool-calls-on-requests-with-no-tools.patch)

| DGX Spark 作者实验 | 能核实的范围 |
| --- | --- |
| 每轮 8 个会话 × 24 个检查点，关闭、打开、打开、关闭四轮 | 各轮通过 3、66、64、0 个，分母均为 192。每臂合计 384 个检查点，0.78% → 33.85%，增加 33.07 个百分点。打开时仍有 254 个失败 |
| 无工具 Python REPL，最多约 47K 历史，温度 0.85、top-p 0.95，每个检查点最多回复三次 | 同时检查库存系统的精确状态与最终答复。检查点在同一会话内相关，轮间也复用任务。应按会话配对，不能作为 384 道独立题计算显著性 |
| 作者报告普通交互与速度检查无明显变化 | 公开仓库给出分轮汇总，且明示不含长会话 harness。6.66 s → 6.57 s 是贡献者另一工作负载的回复中位数。逐检查点结果、该长会话的成对延迟分布及 4090 实测均缺失 |

在控制机上按配方固定的 TensorFold `dc2ca8a` 依次应用 50 个补丁，以 Zig 0.17.0 编译测试。回复模块及依赖 42/42 通过，包含无工具围栏、保留已声明调用、无 stray 时字节一致，以及逐字节送入时的只追加流式输出。另用上游测试服务和桩引擎运行按 0050 名称筛选的服务测试目标，包括导入检查在内的 31 项均通过。其中一项明确比较了同一闭合调用的整包和 SSE 结果，两组测试存在重叠。DGX 的长会话通过率仍属作者结果。[固定 TensorFold 基线](https://github.com/jschmied/TensorFold/tree/dc2ca8a1785df6ee5c8489ee7cd18e29cf7b4568) · [解析器回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/zig-reply-test.log) · [整包及 SSE 路由回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/zig-route-test.log)

### 3.2 本项目的归因与最小验证

Astral 当前只在 chat 正常 `stop` 时发布已解析的工具帧，收尾处没有按请求是否声明工具区分。完整合法的未声明调用可能以 `tool_calls` 返回。达到 `length` 时抑制工具批次。一个只消费 `content` 的 REPL 因此有真实的兼容缺口。**R01 是另一条路径**。逐份重读记录得到 plain、DSpark 各 28 次请求，全部声明 `read/grep/find/ls/edit/bash`。两臂各 7 题先成功发出两轮工具调用，第三轮写满 1,024 token，以 `length` 结束，分别仅 AT002 通过。现有 SSE 无法重建所有被截断的原始 token。两臂失败题本身耗去 66.230/43.027 s，因此任务耗时应包含失败和重试。R02 继续使用其预登记预算。[Astral 响应收尾](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/api/src/lib.rs#L374) · [R01 机器回执](inkling-4090-lab-v3.0/tools/t60/results/r01_20261201.json) · [本次重数](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/cpu-result.json)

后续以 T59 的一个夹具开始。固定同一份生成 token，分别重放无工具、显式空表、已声明、声明后选 none 四种请求，并对照整包与 SSE 累积。正例用**已闭合、合法 JSON、在指定代码参数中**的 Python/bash 调用。负例用正常文本、思考未闭合、嵌套说明字段含 `code`、含反引号的源码、自定义 stop、触及长度上限和错误帧。逐字节跨界分片，检查 Unicode、content、reasoning、finish、usage 及工具调用 ID。上游宽松扫描能从非参数位置取出字符串，移植时应以本项目消费者的明确合同为准。服务只返回内容，已有客户端决定如何执行。只有相同 token 的候选既保留协议又能让真实任务的文件或状态判分改善，才值得安排 T59 的服务 A/B 与独立无工具任务集。

### 3.3 Kintsugi 最新更新给出的反例

该项目查到的最新正式版为 v1.4.0，其后 main 的 `594e540` 补充复现入口与 MiaAI 案例，README 把 0050 列为后续论文 v1.5 的内容。它同时研究量化位宽分配、回复读出和客户端提示。三种干预各有自己的对照组。[固定 README](https://github.com/professorpalmer/kintsugi-method/blob/594e54074788f4fa8dc98c5bcaba5c474c3b1548/README.md) · [复现索引](https://github.com/professorpalmer/kintsugi-method/blob/594e54074788f4fa8dc98c5bcaba5c474c3b1548/REPRODUCE.md)

- **能返回代码与能完成任务之间确有差距。** 重数 E8.3 公开 CSV，2-bit 对照和 M2 的首轮无代码分别从 178/417 降至 7/417、62/417 降至 3/417。在 40 项整任务里，无有效动作的轮数 72 → 4，任务通过却是 29 → 26。0050 文档另报 40 项 27 → 29，属于不同试验。声明原生工具的 BFCL 又是另一口径，官方与 M2 都是 889/1,000。后续回执应串起“产生代码 → 客户端读到 → 执行成功 → 状态正确 → 在时限内完成”。[公开逐项数据](https://github.com/professorpalmer/kintsugi-method/tree/594e54074788f4fa8dc98c5bcaba5c474c3b1548/data/habits) · [重算结果](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/cpu-result.json)
- **权重方面最值得复用的是等字节负控。** M2 在 W2-D 的成绩为 598/672，同预算的 uniform 为 596/672。更难的 W2-I 中为 638/834，对照为 649/833。支持继续检验“哪些投影对关键动作敏感”，还不足以把 M2 定为 A1 的替代品。若日后评估新量化，先以本引擎可载入的固定身份，在相同文件字节、相同 KV、相同提示与独立留出题上比较。记录关键 token 的 teacher-forced margin、自然生成是否改变，以及独立任务结果。仅改善平均 KL 的候选停止在离线阶段。[量化方法](https://github.com/professorpalmer/kintsugi-method/blob/594e54074788f4fa8dc98c5bcaba5c474c3b1548/evidence/ALGORITHM.md) · [预登记及反例](https://github.com/professorpalmer/kintsugi-method/blob/594e54074788f4fa8dc98c5bcaba5c474c3b1548/evidence/EVIDENCE.md)

## 四、Hopper 4-bit KV 的访存与容量取舍

论文 v2 的诊断是在 H200 上同时数指令、估每字节可用发射预算、看加载/解码/矩阵乘是否重叠。其 CUDA 实现用 SM90a 的 TMA 和 WGMMA，格式布局让解码后的值可直接作为寄存器操作数。H200 的 11 个裸核形状中，基础 4-bit 相对各形状较快的 XQA/FA4 FP8 为 1.10–1.48×。但在 Llama-3.1-8B 的 vLLM 完整 decode step，B1 的 16K/32K 只有 1.01×/1.05×，B≥8 才达 1.12–1.64×。同为 Ada 的 L40S 在 B≥8 有 1.56–1.69×，对照是另一条 FlashInfer FA2 风格的 FP8 路径。作者报告的 1.63× 是该栈的可容纳 token 数，600 s 突发请求率也不能外推到稳态。[论文表 2–7、附录](https://arxiv.org/html/2611.30027v2) · [公开 CUDA、插件与复现数据](https://github.com/thomaszhang2661/kv4-hopper/tree/2ea92850eb15ff7d1a5c31d1e1d2acbb5d093575) · [NVIDIA Ada 硬件边界](https://docs.nvidia.com/cuda/ada-tuning-guide/)

**K20 已给出无损读复用的实际边界。** 全局 KV 为 E4M3，每个 token、每个 KV 头、K 和 V 各用一个 FP32 scale，SWA 使用 F16 ring。K20 的单步 KV8 原型让三个 Q 头共读，167 个寄存器，无 spill，T20/T45 的既定输入逐位一致。128K/200K 全局 visit 时间下降 16.8%/18.3%，解码速率提高约 6.2%/8.3%。本次重算了 30 行冷请求，核对三轮、五种长度组合、开关标记和 token 哈希。200K 生成 1,024 token 时整请求省 0.873 秒，生成 256 token 仅省 0.181 秒，小于 0.229 秒散布。冻结门要求四个 KV8 格全部超过散布，因此判 **NO_BENEFIT**。这也是后续评价新 kernel、融合和有损编码的对照。K22 另测 prefill 流水，K24 另测图复用，两者的收益不能相加作承诺。[K20 冻结矩阵](inkling-4090-lab-v3.0/tools/k20/k20_v2.sh) · [K20/K24 时间复算](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/lab-replay.json) · [K18/K20/K22/K24](inkling-4090-lab-v3.0/docs/04_astral_fork.md)

**第二阶段只对 8 个全局 slot 算容量账。** head_dim=128 时，每头每行每份 K 或 V 的现有负载为 132 B。若采用每 16 个值一个 1 B scale 的 4-bit 格式，变成 72 B。在 204,800 token 时，理论节省为 `2 × 8 slots × 8 heads × (132−72) × 204800 = 1.465 GiB`。这只覆盖持久全局 KV，实际峰值还包括对齐、元数据、暂存、草稿与权重。现有 T44 在这个长度已能运行投机，历史峰值为 DFlash2 23,564 MiB、DSpark 24,048 MiB。只有明确需要额外余量，或同形状的剩余访存成本仍能影响整请求，再测写入成本、进程峰值、TTFT、每输出 token 时间及任务完成时间。[KV 分配代码](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels/src/inkling.rs#L180) · [T44 容量记录](inkling-4090-lab-v3.0/docs/01_model.md)

两个负控决定有损方案能否进入 GPU。其一，论文用真实 BF16 sink tokens 和 K 去均值稳住质量，Inkling 却有独立的虚拟 sink、相对位置 bias 与全局缩放。最小例中一个真实 token 和 sink 的 logit 都为 0，真实权重是 0.5。只将真实 logit 减 1 就变为 0.269。先验算每个 visit 的 softmax 和 logits。其二，论文 C2 的 V scale 跨 32 个 token。追加极大值若重编码已提交行，拒绝投机后恢复位置也恢复不了原字节。以“接受前缀 → 大值拒绝 → 再续写”对照全新前缀，逐 slot 比较已提交 payload、scale、logits 和生成，另测 SWA 回绕与取消。优先试独立行编码，通过后才讨论跨行 scale。质量门增加已有长检索/needle 的真实 120K/200K 位置、生成质量及任务判分。论文在 Llama 120K 多键检索为 BF16 44%、4-bit 29%，短评测会漏掉这类损失。本地已跑通其 67 项 CPU 格式检查，SM89 性能和 Inkling 的数值质量仍待测。[作者写入代码](https://github.com/thomaszhang2661/kv4-hopper/blob/2ea92850eb15ff7d1a5c31d1e1d2acbb5d093575/kv4/cuda/store_fp4.cu) · [论文长上下文结果](https://arxiv.org/html/2611.30027v2) · [格式测试回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/kv4-format-test.log)

## 五、RTAQ 的思考终止诊断与等字节量化

RTAQ 对 routed experts 学习逐矩阵标量码本和逐行仿射参数，用激活统计初始化，再按 Fisher 成本分配位宽并做曲率校正。对频繁参与结束思考的少量专家提高精度。公开脚本从高精度锚点和未保护的量化模型收集路由，筛选关闭位置选中率 ≥0.8、普通思考位置 <0.3 的专家。Qwen3.6 主例为 223/10,240 个专家受保护，8 个码字对应 3 bit。论文表中的约 2 bit 是 **routed expert 逻辑平均位宽**，模型其余张量和打包开销需要另计。作者确实发布了三份 packed checkpoints，源码也支持物化 BF16。HF 成品采用打包码和逐行查值表，需要对应 loader/kernel。此处已归档三份固定版本的卡片、manifest 和文件大小，没有下载权重。[论文及表 5–6](https://arxiv.org/html/2611.37751v1) · [作者实现](https://github.com/kaist-flexml-lab/RTAQ/tree/61dbd6b43b9dcb75acc25a8c931f19a862c2ed0d) · [模型集合](https://huggingface.co/collections/minjaechoi/rtaq) · [本机模型资料](inkling-4090-lab-v3.0/research/corpus/papers/2611.37751_RTAQ/model-cards)

Qwen3.6-35B-A3B 的 LiveCodeBench v6 对比，100K 输出上限、每题三次采样。在表 5 的 2.022 逻辑 bpw 下，无保护 → 针对性保护的终止率是 85.2% → 90.1%，末段循环占比 14.0% → 9.4%，**全部样本**准确率只从 69.7% 到 70.2%。更激进的 1.63 bpw 提升 11.9 个百分点后，绝对准确率仍只有 34.6%。RTX PRO 6000 的 batch 48 吞吐和 BF16 比较属于另一硬件与负载。对 Inkling，最有价值的是同时报告终止、终止后的正确率、全部题正确率和超时成本。[论文附录 G–I](https://arxiv.org/html/2611.37751v1)

1. **先做离线归因。** LPW01 的 A4 在原 1,536 token 预算下，R1 有 7 道代码题只写思考。事后在 16 道截断子集提高到 6,144，R1 对 6 道，R2/R3 各对 14 道。应按本模型频道标记识别思考中的 `end_message`、真正进入最终文本、闭合工具帧、正常结束、预算截断、重复和答错。只存了可见文本的记录把缺失状态标为未知。冻结评分存在 4 道错键，检索也有“地点正确但引用不全”的差异。v3.0.68 已在沙箱内复核，三档均未截断的 112 题在检索只判地点时，R3 比 R1 多 4 题，与 R2 持平。该组结果支持调查深度和终止，量化致因尚未建立。[LPW01 结果及更正](inkling-4090-lab-v3.0/CHANGELOG.md) · [现有 T52 原件](inkling-4090-lab-v3.0/tools/t52/results/20261201)
2. **出现可重现的失败簇，再采路由。** 固定同一模型、遍数、tokenizer、提示、温度、输出预算，比较自然关闭思考前、普通思考、工具或最终答案转换处的 top-8。按物理层、遍、专家记录曝光。留出整类题或种子，以同频随机专家和普通位置作为负控。先前的“8.6% 的 top-k 条目不同”已因算法有误撤回。v3.0.67 只计前向、重算 64 token 的 top-8 专家集合，3,072 行中有 625 行发生变化（20.35%），按条目约为 2.8%。这是 A4 的精度对拍。后续还要按位置、精度、分块和路由身份检查终止位置是否真的富集。LPW03 已选 `LPW_CHUNK=4`。A1 与 A4 权重和训练历史不同，二者直接对比无法识别量化效应。对官方已经量化的权重反量化也只能得到其存储值。[模型身份和原始精度](inkling-4090-lab-v3.0/docs/01_model.md) · [作者筛选脚本](https://github.com/kaist-flexml-lab/RTAQ/blob/61dbd6b43b9dcb75acc25a8c931f19a862c2ed0d/src/stage2_pins.py)
3. **只有留出集的信号稳定，才讨论新模型。** 在同一可获得的参考权重上做原格式、等总字节均匀分配、等字节随机保护、目标保护四臂。将物理专家跨遍只计一次存储，另计其多遍误差暴露。预算含所有权重、码本、scale、对齐、加载暂存。按相同 native 路径检验 W1/KL、按位置 margin、自然终止、隐藏判题、TTFT 和含失败的任务耗时。若只有逻辑 bpw 收益而 loader 膨胀到 BF16，或等字节对照持平，就存档。此方向使用 Inkling 资产，对 Qwen 的数据只作为外部参照。

## 六、Proofline 的适用范围与成本估算负控

12 月 1 日的 v1.2.0 增加了稀疏 MoE 和分级 offload 分析。更早的更新加入循环共享参数的 L2 复用及 Chrome trace 归因。调研期间，作者于上海时间 23:28 发布 main 提交 `94b15a1`，项目版本升至 **1.3.0**，新增训练分段估算和多程序并发成本模型。其 Z3/Lean 工作可验证给定 DAG、字节、吞吐和有限改写假设下的不等式。实际 CUDA dispatch 与模型头文件解释位于证明之前。先在 v1.2.0 上构造两个按 Inkling 键名写入的微型 GGUF 和三份有已知时间窗的 trace，再用 v1.3.0 重跑。两次输出逐字节一致，结果见下表。[Proofline 固定版本](https://github.com/kongtou20070406/proofline/tree/94b15a1bd9a936edf0567275ff882b5288efcc1f) · [本地可重放脚本](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/replay_cpu.py) · [实跑数值](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/cpu-result.json)

| CPU 负控 | 工具结果 | Inkling 可独立核对的结果 |
| --- | --- | --- |
| 128 Ki tokens，F16 KV，同物理层数、核心各运行 1 或 3 遍 | 两次都识别出 24 个全局层，各估 12.0 GiB | 结合全局与 3,072 行 SWA ring，R1 为 2.234375 GiB、R3 为 4.46875 GiB，仅含 KV |
| GGUF type 40 的 64 个 NVFP4 值 | 估算 128 B，使用 F16 回退 | Astral 格式定义为 36 B |
| 10 µs 的测量窗，区内 4 µs 或区外 8 µs 的 kernel | 前者正确给出 busy 4，后者仍报 busy 8。所有类别均未知时给出 0/0 | 区外工作与该 step 的交集是 0，无法识别的记录应是缺证 |
| RTX 4090 配置 | 标记不支持原生 FP4，同时查询 FP4 吞吐返回 330.3 TFLOP/s，给出 128 KiB shared/SM | Ada 可供 shared 使用的上限为 100 KiB/SM。推理中须按实际解码后的算术指令计数 |

**v1.3.0 对 T52 的价值是提供成本拆分。** 可按前向、反向、保存激活/重算、梯度裁剪、优化器和 H2D 对照 LPW02 的实测。它会区分可训练参数，但参数存储仍按选定 dtype 建模，重算节省按阶段数估计，L2 拥塞按容量比例判定。新增并发模型在共享进程的前向模式以同名条件推定两份静态权重可共享。CPU 负控声明两份各 16 GiB 的不同权重，每份另需 2 GiB。只改显示名，同名时工具估 20 GiB 且判能放下，异名时估 36 GiB 且判溢出。实际能共享多少由物理权重分配及模型身份决定。A4 的 1,024-token 单微步训练回执余 2,588 MiB，当时 R3 累积 8 的完整优化步余 2,350 MiB。并行设想先对照这些实测和实际权重分配。新工具可辅助 T52 否决明显不可行的设想，单卡性能对照仍串行。[v1.3.0 新增源码](https://github.com/kongtou20070406/proofline/blob/94b15a1bd9a936edf0567275ff882b5288efcc1f/proofline/training_and_concurrency.py) · [并发负控实跑](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/proofline-concurrency.json) · [LPW02 实测余量](inkling-4090-lab-v3.0/tools/t52/README.md)

接入条件是已有 T53 任务确实需要比较两个设计的理论上界。先由 Astral 给出各 visit、KV 格式、读写字节和 kernel 身份，跟同一请求的 nsys 区间、kbench 时间及进程内显存关联。对错层、错 dtype、错窗口至少各注入一个负控。把未覆盖的阶段列入缺测。若复算可复用，在 T63-A 的文件回执旁加一个可选分析结果即可。v1.3.0 上运行了覆盖本次使用范围的 9 项上游 CPU 测试，全部通过。12 月 1 日未选 2 项平台专用用例。K24 继续用 capture/instantiate/drop 原始耗时。KVX-00 的每臂 12 个完整前缀块约对应 3.73/3.77 s 历史耗时，已观测的跳块节省为 0。理论带宽、缓存压缩和跨请求前缀重用各自需要自己的证据。[Proofline trace 归因](https://github.com/kongtou20070406/proofline/blob/94b15a1bd9a936edf0567275ff882b5288efcc1f/proofline/recurrent_and_gap.py#L268) · [NVIDIA Ada 指南](https://docs.nvidia.com/cuda/ada-tuning-guide/) · [R01 前缀记录](inkling-4090-lab-v3.0/tools/t60/results/r01_20261201.md)

### 6.1 CUDA-Oxide 的 Lean 自动证明怎样接到 K20 和 K22

**值得接入的环节是 AI 生成候选之后、占用 29 之前的筛选。** Proofline 用经过校准的字节和耗时回答“即使实现成功，最多能省多少”。NVIDIA 的 CUDA-Oxide 可以从候选 Rust kernel 的实际中间表示证明指定的访存和同步性质。两份结果用同一个候选 ID 关联，再在 4090 上检验数值、整请求耗时与任务质量。[Proofline 定理](https://github.com/kongtou20070406/proofline/blob/94b15a1bd9a936edf0567275ff882b5288efcc1f/proofs/ConcurrencyAndTrainingBounds.lean) · [NVIDIA 发布说明](https://github.com/NVIDIA/cuda-rust/releases/tag/cuda-oxide/v0.5.0)

**发布与验证边界。** 上海时间 12 月 1 日 20:37 发布的 `cuda-oxide/v0.5.0` 固定在 `32b93c10`，Lean 4 验证仍为预览功能。对受支持的 Rust kernel，安全的主机视图负责指针有效性与别名约束，`#[launch_contract]` 在启动时检查块形状、长度等前提，`#[verify]` 根据声明从 `PostMem2Reg` MIR 生成证明义务。正常构建调用 Lean，通过后才删除已证明冗余的边界断言。单独运行 `cargo oxide lean-export` 只导出 MIR 和 Lean 文本。MIR 导入、变换、导出和下游 LLVM/PTX 仍属于信任边界。Astral 用 nvcc 将 CUDA C++ 编成 cubin，给一份手写 Rust 对照体加注解，证据只属于该对照体。若将来直接加载 Rust 候选的设备二进制，Astral 的启动器也须核对同一组形状、缓冲区长度、对齐及别名约束。B200 示例使用的 TMA、TMEM 和 `tcgen05` 超出 SM89 的硬件能力。[官方验证指南](https://github.com/NVIDIA/cuda-rust/blob/32b93c104dc6e6445a9884f8e16f4862f2da951f/cuda-oxide/oxide-proofs-preview/README.md) · [导出、验证和删除断言的实际顺序](https://github.com/NVIDIA/cuda-rust/blob/32b93c104dc6e6445a9884f8e16f4862f2da951f/cuda-oxide/crates/lean-exporter/src/runner.rs#L474) · [Astral 的构建入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels-src/build.rs#L56)

这版还增加 Windows/MSVC、OptiX 和 Rubin `sm_107a` 支持，适用负载与 29 的 Linux/Ada 推理不同。小局部数组的自动展开与 K20 的寄存器压力有关。若以后试 Rust 实现，可在相同形状下比较展开前后的寄存器、spill 和 SASS，沿用 nvcc 基线。[发布变更和编译器改动](https://github.com/NVIDIA/cuda-rust/releases/tag/cuda-oxide/v0.5.0) · [小数组展开改动](https://github.com/NVIDIA/cuda-rust/pull/1841)

| 控制机上已验证的对象 | 结果和适用范围 |
| --- | --- |
| Proofline 1.3.0 的并发与训练成本定理 | 同一套 Lean 4.33.1 通过 4 条定理，涉及并发工期下界、互补工作负载能重叠的构造例、显存溢出的充分条件和权重共享。以同一串行基线除以工期下界，可估计加速比上界。上表中 R1/R3 都被估为 12 GiB 的反例仍成立。用 T53 的真实形状、字节和测量窗校准后才能给候选排序。 |
| K20 的 GQA 与 KV8 规格 | 按 Astral 的 24 Q / 8 KV 头、头维 128、每行每头一个 FP32 scale，4 条定理验证了每组 3 个 Q 头的双向映射、环形行号在界、单份 K 或 V 的 payload 与 scale 区域互不相交且末字节在界。将 Q 头步长 3 改成 2 或把 scale 末字节从 +3 改成 +4，Lean 都报错。这是自然数索引规格，实际整数宽度、启动参数、分配字节数与候选实现还需核对。 [规格原件](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_cuda_rust/K20Layout.lean) · [分配公式](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels/src/inkling.rs#L182) · [行号和 scale 地址](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels-src/cu/inkling.cu#L339) |
| K22 的 Ada 异步拷贝 | 用上游 64 线程、4 个 tile 的原始 Rust 正反例，指定 `sm_89` 运行实际编译器和 Lean。消费 V 前 `wait_group(0)` 通过共享内存边界、竞争及屏障验证，移除 5 个已证边界断言。只把这个等待改为 `wait_group(1)`，V 的最新拷贝可能仍在途，Lean 拒绝。Mac 原生封装不支持 Mach-O，改用 Linux x86-64 的宿主目标交叉编译，正例退出 0 并生成 SM89 NVVM IR，反例在 Lean 阶段退出 1。该样例只声明 KBUF/VBUF 的共享内存性质和屏障，输入全局缓冲区长度、输出覆盖及数值仍需各自的合同。Astral 当前在 f16 分支用 `cp_async16`，KV8 分支用 `kv8_tile8` 解码。两支随后都执行 commit/wait。须从实测 trace 确认候选改中了哪一支。 [上游正反源码](https://github.com/NVIDIA/cuda-rust/tree/32b93c104dc6e6445a9884f8e16f4862f2da951f/cuda-oxide/oxide-proofs-preview/sync-bugs/pairs/cp-async-wait-group-leaves-consumed-tile-in-flight) · [Astral prefill 拷贝与等待](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels-src/cu/inkling.cu#L1875) |

该 tag 的上游 CI 通过了同步用例集，脚本固定目标为 `sm_100a`。45 对中有 41 对要求正确版通过、错误版被拒，另 4 对因超出建模范围而要求两版都被拒。控制机另外跑过原版 Lean 模型检查，28 个反例全数被拒。MIR 导出器夹具中 21 项正例通过、39 项按预期被拒。一次证明失败要保留错误义务或未支持的操作，自动探索据此修候选或改走数值对拍。只有实际编译正常、Lean 确认目标性质且错误变体按预期被拒，才能把该候选的性质标为已验证。[上游 CI](https://github.com/NVIDIA/cuda-rust/actions/runs/46638726533/job/142612346024) · [正反例及目标架构](https://github.com/NVIDIA/cuda-rust/blob/32b93c104dc6e6445a9884f8e16f4862f2da951f/cuda-oxide/oxide-proofs-preview/check-sync-bugs.py#L32) · [本机版本、命令与回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_cuda_rust/receipt.json)

**如何交给下一位执行者。** 复用第九节的候选卡，在现有目录附一份可选回执，记录源码或规格哈希、所证性质、启动前提、输入形状、工具链与架构、正反例和退出原因。Rust 候选另存实际 MIR 哈希。本次已从归档独立重放正反两个证明，单用 `lake env lean` 就能复核，退出码分别为 0 和 1。相同源码、工具链、目标与启动合同可以复用回执，其中任一变化就从源码重新出证。沿用 T53 的同形状基线。若候选进 29 的原定窗口，再记录实际 cubin 哈希、SASS、寄存器/spill 和 kbench 事件。K20 的已归档反例表明，即使逐位对拍和全局 visit 降时至少 10% 两项通过，整请求仍可达不到门槛。K22 的流水沿用 128K KV8 prefill 至少改善 2% 的门槛，并分开记录 f16 分支的时间。

模型数值按 T45 检查 FP8、注意力归约和 greedy 输出。动到 KV 写入或投机时，以“已接受前缀 → 拒绝大值 → 继续生成”、取消和 SWA 回绕为例，与全新前缀比较已提交字节、scale 和 logits。影响采样时走 T50 的同种子对拍，整任务收益用 T60 的判分和完成时间衡量。单人维护先保存一份可复算结果，有第二个实际复用者时再固化为 T63-A 配方。[K20/K22 原门槛](inkling-4090-lab-v3.0/docs/04_astral_fork.md) · [T63-A 当前 CLI](inkling-4090-lab-v3.0/tools/t63/README.md)

## 七、TVP 与当前 verifier 的接受条件

TVP 从单 token 的 maximal rejection sampling 出发。固定前缀时，草稿按分布 q 提案，目标按 p/q 决定接受或从残差补采，期望接受率为 `Σ min(p,q) = 1 − TV(p,q)`。完整块还取决于之前每个位置是否都被接受。训练目标在前期加强对草稿低估 token 的梯度，后期趋近纯 TV。论文在 Qwen3-8B DSpark 微调中，平均每次验证产出的 token 数 τ 从 CE 的 4.083、纯 TV 的 4.415 到 TVP 的 4.482。后两者的单流加速 2.90× 与 2.94×，区间重叠。DFlash2 的原生 top-16 微调反而是 TV 3.849、TVP 3.827，从零训练的 TVP 为 3.599，低于公开原草稿 3.741。论文与作者材料中查到公开的基础草稿和训练参照，未核实到 TVP 自身可直接运行的训练发布件。[论文表 1、3、14](https://arxiv.org/html/2611.00588v1) · [作者技术笔记](https://aaryam.info/articles/42_02_11_2026_TVP%20Paper.html)

当前 Astral 的 DSpark、DFlash2 都生成确定性草稿。DFlash2 先取 top-16 再由 selector 走一条路径。目标在 T=0 取 argmax，在 T>0 以固定 seed/位置的 Philox-Gumbel 采样，再逐 token 等值验收。对于确定候选 d，首位匹配概率为实际目标分布的 `p(d)`。只有把草稿视为点质量才是上式的特例。拟议 T54 C1K 的共同 Gumbel 也不自动成为最大耦合。例如 p=(0.6,0.2,0.2)、q=(0.2,0.6,0.2)，共享 Gumbel 匹配概率为 `1/5+1/5+1/7≈0.543`，最大耦合为 0.6。用软分布 TV 直接预报本引擎的 tok/s 会遗漏这一差异。[Astral 草稿及目标验证](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/model/src/inkling.rs#L1676) · [等值接受实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels-src/cu/dspark.cu#L301)

先用 T54/T55 已有同前缀轨迹检验 greedy 命中、经过实际温度/top-p 的首位匹配、top-16 遗漏的目标质量、接受到第 j 位的存活比例、每次验证实际提交数和完整轮毫秒。缺 logits 或同前缀就登记缺测，再判断短采样是否值得。按思考、工具、最终文本和上下文分层，含拒绝、回滚、尾块及失败成本，沿用 T54 的首位准入门（相对 C1 至少 1.05×，且至少 2/3 提示组为正）。按 T55，在一个域相对 burst 的收益上界或配对区间上界低于 1.5% 时裁剪动态 k。这个阈值只用于 T55 的裁剪决策。若轮数确能下降，下一轮才冻结同一个 A1/R3 目标、同初始化及训练预算，对照已有 head、CE、纯 TV、TVP。过 T45 greedy 及 T50 固定 seed 的 plain/草稿逐 token 合同后，再验 T60 的完成时间和质量。T57 所测 DFlash2 head 内核仅占 3.3%–3.8%，限制单纯优化这个 kernel 的收益。改善接受长度能否少跑目标轮需要单独实测。草稿训练与 T52 的目标 LoRA 各用自己的数据身份和预算。[T54/T55/T57 合同](inkling-4090-lab-v3.0/docs/07_tasks.md) · [T57 归因](inkling-4090-lab-v3.0/research/20261201/platform_eval.md)

<a id="dec02-mechanisms"></a>

## 八、九份初稿如何接入单卡研究

本节覆盖 `lunw4.md` 和 `l5.md` 至 `l12.md`。同一来源可以提供多种证据。例如 tqLLM 的请求前缀复用可用于 KVX，投机轮长策略可用于 T55，两者各有自己的对照。论文固定到版本，源码固定到提交。模型仅核对公开的卡片、配置、脚本与作者评测记录。逐份初稿的哈希、来源、所属任务和回执已编入[本次语料清单](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/manifest.json)。

| 单人维护的投入次序 | 现在就能用的证据 | 值得占用 29 的条件 |
| --- | --- | --- |
| 先把搜索接到真实热点 | 复用 T53 的 NVFP4 路由形状与基线，为 kbench 补正确性和错误布局对照 | 先过对拍，并能指出整步可节省多少时间 |
| 再判断前缀是否值得保留 | KVX-00 对 R01 已有可复用块与历史价格。下一批从 R02 取真实 token | 预计扣除恢复成本后能超噪声，再做单会话无草稿追加 |
| 质量与量化先测失败样本 | 用已有分题记录核对截断、修好与改坏。用同字节反例排除错误 scale 或状态复用 | R02 和 T52 按冻结预算执行。低位 KV 另需质量通过，且有容量用途或整请求收益空间 |
| 有新负载再开连续批处理或大范围融合 | 记录同时就绪的请求、排队代价、两会话显存峰值，或整步可省的 launch / 访存时间 | 相应原任务的重开条件满足后单独比较 |

### 8.1 先给自动搜索一个能判输赢的真实热点（lunw4、l11）

**HF Kernels 适合找对照实现，也展示了同一算子何时会慢。** 开发版 0.20.0.dev0 的 RTX 4090 示例测的是 FP16 合成张量的 `silu_and_mul`。在 32B 形状、单行 decode、CUDA Graph 模式下，PyTorch 参照用时 0.0023 ms，候选 0.0065 ms，表中 0.35× 表示候选更慢。比较时要绑定函数、形状、精度、GPU、graph/eager 和计时口径。公开 loader 对普通 SM8.0 cubin 可以接受同主版本更高次版本，仍需匹配驱动、ABI 和布局。核对的两个 ggml 包只列 Metal，DeepGEMM 和 NVFP4 GEMM 的发布架构也不含 Ada。即便标有 SM89，旧 paged-attention V1 在 128K 需要至少 512 KiB 的单块 logits 暂存，超过 SM89 每块 99 KiB 的上限，分区 V2 须另验。[HF 固定版测试方法与表](https://github.com/huggingface/kernels/blob/eb898cf16fb0fc1367ce9781941117e6f395f1c2/docs/source/cli-benchmark.md) · [架构匹配代码](https://github.com/huggingface/kernels/blob/eb898cf16fb0fc1367ce9781941117e6f395f1c2/kernels/src/kernels/_internals/archs.py) · [十张算子卡和负控](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/hf-vibesys.json)

同一项目的稳定版 0.19.1 文档给的是 M3 Max 均值。两版都有 Rust CUDA 编译和装载链路，可以借用其分架构产物、设备和流的接口设计。HF 固定的是带借用 Torch 流补丁的 CUDA-Oxide 分支 `d9d4e379`，该链路没有调用 Lean。若 Astral 有实际 Rust kernel 候选，按第六节固定 NVIDIA 预览版、候选源码、生成产物与 Astral 启动参数，再检验证明覆盖哪次调用。[稳定版示例](https://github.com/huggingface/kernels/blob/a7d7093ce2185dcc8da4c7dd11f7ed646f1f565f/docs/source/cli-benchmark.md) · [HF 的装载与 ABI 适配](https://github.com/huggingface/kernels/blob/eb898cf16fb0fc1367ce9781941117e6f395f1c2/kernels-cuda-oxide/src/lib.rs) · [编译器来源](https://github.com/huggingface/kernels/blob/eb898cf16fb0fc1367ce9781941117e6f395f1c2/nix-builder/pkgs/cuda-oxide/default.nix)

**VibeSys 最适合复用的是独立判分和未插桩的整步对照。** 作者用真实形状、随机输入和权重，LLM 条目是 batch 1、KV 长 128、生成一步。B300、MI350X、Trainium2 六个负载的几何平均是 1.69×、2.20×、1.65×。第七个 Waypoint 为 0.92×、1.02×、0.77×，将其计入后约为 1.55×、1.97×、1.48×。控制机重算 B300 的 14 个原始中位数，CUDA event 的结果与作者表一致，改用 host 墙钟则无一匹配。候选应保留相同输入的正确性、输入未被修改、分阶段用时、寄存器和 spill，最后由候选不能修改的判分器测无插桩整步。CUDA-Oxide 的证明可作为第六节的额外证据。[作者方法](https://syfi.cs.washington.edu/blog/2026-11-30-megakernels/) · [各平台的逐项分母](https://github.com/vibesys-playground/vibesys-megakernels/blob/3eb197ed0ad1ff9bc77c4b26c7bc299445cf55e5/README.md)

Together 在 H100 的 Llama 1B 用 Inductor、CUDA Graph 和 PDL 取得 975 tok/s，手写 megakernel 为 990 tok/s。这给 K23 提供了一个有竞争力的对照思路。PDL 要求计算能力至少 9.0，29 上能实际比较的是 SM89 支持的 graph replay 和局部融合。[作者对照](https://www.together.ai/blog/road-to-together-compiler) · [NVIDIA 的 PDL 架构要求](https://docs.nvidia.com/cuda/archive/13.4.3/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html)

RightNow 的两个算子项目也有可直接借的做法。AutoMegaKernel 对数值和执行次序分别判分，区分预测时间与设备实测。autokernel 先用 reference 验结果，再用现有快速实现作计时基线，并用原版对原版估计噪声。这正适合长 attention，逐元素高精度对照和有竞争力的基线各司其职。[AutoMegaKernel 验收方法](https://github.com/RightNow-AI/AutoMegaKernel/blob/884534c4d2dbed4381576f81a79ae97feca53c34/HARNESS.md) · [autokernel 两类对照](https://github.com/RightNow-AI/autokernel/blob/49302f8b0ec97afc6f087e082e67766f556471fd/README.md)

**Astral 的入口是 T53 ⑧ 已登记的缺口。** `astral_gemm_nvfp4_items` 占 1K/64K plain 步时约 30%/23%，现有 kbench 的相关路径只覆盖 MXFP4。随原任务先补一个使用真实 NVFP4 布局和路由形状的标量/现路径参照、错误布局负控和候选，再比较 kbench、实际 kernel 与无 profiler 请求。若探索 K23 的 launch 融合，同分母的旧空核测量约 0.53 µs/个，要达到整步节省 3% 的门槛，按 1K 的约 6.78 ms 步时需去掉约 380 个，按 64K 的约 9.1 ms 步时需约 515 个，整图内间隙在 T53 约为 0.5%–0.6%。只融合几个 launch 要另有可测的访存或同步收益。保留已有 T62 的停止决定和 K24 的独立归因。[T53 ⑧ 与 T62 判据](inkling-4090-lab-v3.0/docs/07_tasks.md) · [T53 中的 K23 和间隙分解](inkling-4090-lab-v3.0/research/20261201/platform_eval.md)

### 8.2 精确前缀值得验证，连续批处理取决于实际到达（l6、l9）

tqLLM v1.9.4 的变化是多卡 Flash-Next 同步。Inkling 的前缀与多请求数据来自更早版本。作者的 RTX 3090 第二轮 TTFT 在 2K 历史为 1.25→0.32 秒，21K 为 8.07→0.45 秒。另一组 32 个绘图请求、每个最多输出 4K，整批 273→184 秒、暂停 240→16 次，同时扩大了 KV 池并改变准入策略，两项贡献未经消融。源码中的动态投机、专家驻留和图稳定地址值得分别检验。A1 当前能驻卡，专家卸载只在确有新容量用途或专家流量成为瓶颈时重开。T55 比较 plain、burst 和按置信度选 k 时，按草稿源与上下文分桶，计入切换成本。旧 T21 四域最优固定 k 相对 burst 从 −2.47% 到 +1.56%，无法代替当前版本同前缀的成对成本和原有 1.5% 裁剪阈值。例如只执行过 k=2 且两个都接受时，k=6 的后四位仍未知，应在相同起点补测。[tqLLM 1.9.4](https://github.com/turbo-tan/tqllm/releases/tag/v1.9.4) · [1.8.0 的 3090 前缀实验](https://github.com/turbo-tan/tqllm/releases/tag/v1.8.0) · [1.9.2 多请求实验](https://github.com/turbo-tan/tqllm/releases/tag/v1.9.2) · [固定的投机策略源码](https://github.com/turbo-tan/tqllm/blob/a1c66137c50452d665bb222a3abdfdd7215110d2/src/spec/spec_depth_policy.hpp)

GuyOnWifi 的 RTX 3060 / Qwen3-0.6B 结果也依赖请求分布。384 公共 token 加约 128 个不同 token、8 请求/秒时，前缀复用使 TTFT p99 从 97.9 降至 30.8 ms，输出吞吐 601→619 tok/s。随机前缀的峰值则为 1,315→1,296 tok/s。98.5% 是最终调优版和 vLLM 各自峰值的比，作者的进程内和 HTTP 路径有差异。对其真实准入代码做 CPU 夹具，页长 2 时，追加、完整重复、改第二页、改第一页分别复用 4、2、2、0 个 token，完整命中还要留下生成首个 logits 的边界。[分阶段基准](https://easonhuang.dev/blog/llm_inference_engine) · [固定源码](https://github.com/GuyOnWifi/scheduler/tree/94621b348442bbf46ed738a544de6bb1a280d1e2) · [本机回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/tq-scheduler.json)

**先走 T60/KVX-00，再决定是否实现 KVX-01。** R01 两臂各有 20 个相邻请求、12 个合格整块。按历史价格折算 3.732/3.772 秒，分别是各臂记录总时间的 4.70%/7.22%，实际已省均为 0。这个比例只描述这批完整块的机会，尚未扣除恢复、末 token 重算及草稿重建。R02 可在固定工具初态、固定模板下保存真实 token 的最长共同前缀。容量按全局 KV、SWA、卷积和草稿状态分别记实占、已预留和可回收字节。vLLM 的短卷积窗口预留案例可作准入负控。若净收益能超噪声，KVX-01 先做单个驻留会话、无草稿的精确追加，覆盖空后缀、前段编辑和取消后再用。KVX-02 验无草稿 checkpoint。整个前缀有相同调用历史和分块时，逐字节对照恢复状态、首 logits 及贪心序列。与普通冷预填比较时，沿用 N1/T45/T50 数值合同。推测拒绝和草稿恢复留给 KVX-03。连续批处理须同时满足三项条件。真实轨迹经常有至少两个独立请求同时就绪，且串行排队有可测代价。计入工作区、prefill 峰值、graph 和草稿后，两个目标状态仍有实测显存余量。串行投机的 p95 延迟有同负载基线。T53 的 plain graph 轨迹里，1K/64K 等待完成后的主机处理仅占步周期约 0.41%/0.31%，异步调度另需混合负载上的空闲证据。[R01 分母复算](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/lab-replay.json) · [KVX-01/02 合同](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) · [批处理的重开条件](Inkling_4090_Engine_Optimization_Assessment_20261201.md#reopen-batching) · [vLLM 的卷积预留案例](https://github.com/vllm-project/vllm/issues/54703)

### 8.3 把不同循环结构转成状态与数值的反例（l5、l7、l12）

Gated DeltaNet-2 用独立的擦除门和写入门更新跨 token 矩阵。v2 表 3 的部分检索项到 8K，多键项到 4K。表 5 在分别训练的 31.6B-A3.2B 混合模型上，GDN-2 综合分 62.67、KDA 61.25。底层 Triton 有保存矩阵状态的钩子，公开 layer 没有接通投机调用，不能据此推断已有可移植的 ReplaySSM。其源码采用 NVIDIA Source Code License-NC。Recurrent Looped Transformer 的反馈来自上一 token 的最终 decoder 状态，改变反馈频率会改模型。64 步 swaps-S5 上，每 token 反馈与每四个 token 反馈的两臂按各自间隔从头训练，准确率为 100% 与 19.6%。已取得作者静态项目站，正文另指的训练实现未能取得。另一篇 The Recurrent Transformer 用每层输出产生未来 KV，当前 token 的对角项仍来自输入投影，精确分块降低理论 HBM 交通，attention 配对仍是二次方。其训练实现要求 `use_cache=False`。三者都与 Astral 同一 token 跨遍复用物理权重、每 visit 各留 KV 与短卷积历史有别。[GDN-2 论文](https://arxiv.org/html/2605.22791v2) · [GDN-2 源码与许可](https://github.com/NVlabs/GatedDeltaNet-2/tree/de8476de0fecae08fc16f0bf3154900244c61c73) · [RLT 论文](https://arxiv.org/html/2610.07591v2) · [Recurrent Transformer 论文](https://arxiv.org/html/2604.21215v1)

对 Inkling，先检验哪些状态必须随 checkpoint 一起恢复。在同权重的合成算例中，两次 visit 分别存 KV，分段续跑与整段一致。错误地指向同一 KV 后，最大输出差 0.044344。固定反馈间隔时正确的部分块可无差续跑，编辑后沿用旧 checkpoint 得到 0.130005 差异。这些数只检验证例有辨别力。映射到 KVX-01/02 时核对已消费边界、各 visit 的全局 KV、SWA 环和短卷积，再按第 8.2 节的两类冷参照判分。到 KVX-03 才把对应草稿、taps 与拒绝后的恢复边界纳入对拍。每 token 的临时消息仅在确需跨恢复边界时才持久化。谁能少存一项，由同输入删掉该项的负控和真实对拍决定。[三种结构的固定实现与 CPU 反例](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/gdn-rlt.json) · [Astral Session](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/model/src/inkling.rs#L585)

低精度综述、Four Over Six 和 FLoPS 分别回答格式设计、同字节选择 scale 和数值语义的问题。T44 的全局 KV 每头每行每份 K/V 是 128 B E4M3 加 4 B scale，8 个全局 visit 合计 **16,896 B/位置**。4/6 在每 16 个 E2M1 值共享 E4M3 scale 的条件下选 M=4 或 6，另有 tensor scale。可先比同为 132 B 的两种 KV8 布局（128 个值配一个 FP32 scale，或每 64 个配一个 FP16 scale），再单独测 4-bit 的容量和误差。保持张量级 scale 一致，另设固定 M=6 的对照，隔离换 scale 与选码的贡献。低位格式在 4090 的实际代价包含解码、转换、寄存器和读带宽。FLoPS 是对 P3109 草案的 Lean 数值规格，数值编码、舍入、饱和须与实际格式逐项对应。Proofline 约束成本，CUDA-Oxide 验 kernel 边界，三类证明分别登记。[低精度综述 v2](https://arxiv.org/html/2611.00301v2) · [4/6 v5](https://arxiv.org/html/2512.02010v5) · [FLoPS v3](https://arxiv.org/html/2602.15965v3)

一个同字节 CPU 反例说明为什么不能按均方误差选冠军。16 个值为 `[6,5,1,0,…]` 时，M=4 让块误差从 0.0625 降至 0.01953125，却让查询唯一关注的坐标从准确的 1 变为 0.75。另一个反例先写 1、再追加 8，只改全局 scale 会把旧行的 1 读成 8。因此先用固定高精度输入离线验逐遍 QK、V 输出、router margin，以及拒绝/续写之后旧字节和 logits。仅有已量化权重时注明参照的精度。只有留出长程任务过门、回滚成立，且容量有实际用途或整请求存在收益空间，才比较 SM89 kernel。[脚本、输入、输出与原表勘误](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/low-precision.json)

### 8.4 把节省的 token 换算成通过题数和墙钟（l8、l10）

RightNow-Mini 的同卡 vLLM 测试有四个不同的对照。无草稿、DSpark、保持原 cap 的 DFlash2、关闭草稿 cap 的 DFlash2，单流首 token 之后分别为 257.7、548.0、650.3、729.6 tok/s。关闭 cap 相对保持 cap 快 12.2%，TTFT 却从 40.8 增至 47.8 ms。200 题 greedy 全 token 与重复采集的 stock 对照，stock 为 200/200，三条草稿线为 6/200、7/200、6/200。同一节点上每条引擎用一张卡，已核对的本组资料没有给出可绑定的 GPU 型号。Astral 已逐 token 取 embedding 做归一化、按真实 visit/末端归一化取 taps，并在校正后执行 DFlash2 的 softcap。沿 T45/T50 的逐位和同种子合同检验候选，先保留这些既有语义。[作者分臂结果及逐 token 对照](https://huggingface.co/RightNowAI/RightNow-Mini/blob/7c3bd43e96c3a03e2d0a63182c910d842aceed62/results/speed.md) · [上游草稿资料](https://huggingface.co/incoai/Inkling-2-Mini-DFlash2/tree/4f9088ea66c21f2b99ed657d1941c306b03e84d2) · [Astral 的校正顺序](https://github.com/lkyprogramer/inkling-4090-engine/blob/37e3d91f4401b41e8dbca979a26f804a02b1903f/crates/kernels-src/cu/dspark.cu#L561)

同一项目的 Deep Mode 是系统级候选。用 100 道题的公开结果复算，32 次单臂成功数的中位为 75，规则 A 选 N=2/4/8/16/32 时各解出 **81/86/90/90/92**。N=8 时有正确候选的题共 94 道，选中解 90 道，对比第一次尝试修好 16 道、改坏 1 道。五个单题独占样本中，顺序跑八次耗时中位 4.87 分钟，一题耗 8.17 分钟仍未产生补丁。`deep/select.py` 的补丁选择与 chat 服务对单次文本回复聚合使用不同输入，92/100 只属于前者。若 T60 的 R02 有真实任务仍在预算内可挽回，可先在独立诊断中比较一次作答、同总预算重试及 N=2 选择。固定模型、总输出/时间预算与未提供给选择器的隐藏测试，记录无补丁、选错、超时和整题耗时。R02 的原始基线保持单次尝试。[作者 Deep 实验](https://huggingface.co/RightNowAI/RightNow-Mini/blob/7c3bd43e96c3a03e2d0a63182c910d842aceed62/results/deep.md) · [逐题复算与反例](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/cards-loop-recompute.json)

Looped-Qwen 的 H200 配对资料提供了更直接的时间反例。十份分臂文件合计 731 个题目/模式条目，T1 是原版，T2 是冻结底座加已训练的循环适配器。两臂的通过数为 619→626，生成量 8,099,925→5,327,600，少 **34.23%**，作者记录的各组墙钟合计仅少 **2.08%**（13,455.88→13,175.37 秒）。这组差值同时包含适配器和循环深度变化。达到长度上限 37→16，HumanEval Direct 同题修好 1 道、改坏 8 道。卡片和记分板对 Think 采样有不同描述，逐题文件不足以消除此差异。3090 + RAM offload 的 90.5–92.1 tok/s 属于另一套权重与运行时，GGUF 配套仓也不是这组 H200 数字的来源。可迁移到 A4 的是按 R1/R2/R3 统计总量、截断、修好/改坏和计入失败的墙钟，并同时保留全体和按任务类型的结果。从 Strata 的实现还可借一个回归样例。每遍分别分配 GDN 和 QSA 状态，验证接受前缀后，各遍按同一边界提交。可用这个样例检验 Astral 每 visit 的 KV/短卷积恢复。Qwen 模型支持继续作为范围外资料。[固定版卡片和评测文件](https://huggingface.co/alesha-pro/Looped-Qwen3.8-Flash-Next/tree/6dd1db3e9e66ae80e29cfc816f604cc0960e0cec) · [作者 Strata 分支](https://github.com/alesha-pro/Strata/tree/aebf1cfa9b408e11e967a2c99fe2da5440665908) · [模型资料与口径核对](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/cards-loop.json)

## 九、如何单人接续

先选与失败匹配的度量。无工具案例要记录接收的原 token、转换后的回复、程序退出及隐藏判分。终止案例需要输出上限、阶段退出和全题分母。性能案例由 kernel 事件关联到同一请求的整轮及独立判题墙钟，报告完成数、含失败与重试的总用时，另列成功题耗时。更换 KV 格式后应重新量同前缀的 verify 成本与接受长度，再比较草稿策略。这样每次实验只需解释一个发生了变化的机制。

新 URL 先在仓库内的语料清单按论文版本、仓库提交或补丁哈希查重。命中后直接复用论文表号、源码位置、反例和本文件的接入任务，只有版本或机制变化才补读。一张候选卡写清来源身份、对应任务、一个可否证假设、固定对照和负控、已有回执、下一项缺失观测。T63-A 当前的 `plan / run / verify / replay` 只支持已登记的 T53/T62 配方。新来源先保留这张卡，真正需要固定重复执行时再给所属任务添加小配方。优先交付一个能在控制机重复运行的结果。已有数据无法区分假设且下一步会改变采用决策时，才申请该任务的 29 串行窗口。12 月 1 日在控制机实际跑完 T53 配方的四个命令，208 个用例（含 10 个负控）通过，离线重放逐例一致。现有 Markdown、JSON 和日志已能承载这一环。是否采用候选由 07 记录。[T63-A 可执行入口](inkling-4090-lab-v3.0/tools/t63/README.md) · [12 月 1 日 T63 回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/t63-t53-replay.log) · [单人自动探索方案](Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md)

**T63-B 的来源数量重开条件现已达到。** 按首次进入本地来源索引的日期，本周的 HF Kernels、tqLLM 和 UW VibeSys 已构成三个独立一手来源。同一来源、同一 revision 的重复链接只计一次。07 已依据本仓库的清单与独立复算将 T63-B 移回待执行（NOT_RUN）。本次已验收来源查询，自动 URL 导入、机制抽取与计划生成仍待实现。单人维护可以先接一个本地查询。同一 URL 和版本直接返回已匹配任务、源码位置与回执。版本变化只复查受影响的机制。本轮已用普通 JSON 查询这三项及一个重复的固定 URL，并验证未知版本返回空结果。自动提取机制、生成计划与执行仍分别需要自己的验收。后续由 07 按实现回执登记进度。T63-A 已有执行配方继续承担 T53/T62 的离线复算。[台账原定触发条件](inkling-4090-lab-v3.0/research/20261201/platform_eval.md) · [九份输入及归属](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/manifest.json) · [固定 URL 查询回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/source-lookup.json)

12 月 1 日归档新增 **3 篇固定版本论文、8 个源码检出、3 份 RTAQ 模型发布资料**。每篇有 PDF、可检索文本、原始 e-print、展开 LaTeX 和校验值。8 个检出包括两篇论文的实现、Proofline、Kintsugi、三套 MiaAI 配方及其指定的 TensorFold 基线。本机快照还保存上游 CPU 测试与可重算的反例。12 月 2 日先归档 NVIDIA CUDA-Oxide 源码及 CPU 证明回执，随后按第八节补齐 6 篇论文、13 个源码检出及 4 个模型发布仓的公开资料。后者只保存文本、脚本与评测数据，九份初稿的复算在控制机完成。12 月 1 日对 29 仅做只读核实，长会话复现、SM89 的 4-bit kernel、目标或草稿训练及 R02 都没有新增实测。[共享一手语料索引](inkling-4090-lab-v3.0/research/corpus/README.md) · [固定版本和回执清单](inkling-4090-lab-v3.0/research/corpus/snapshots/20261201_sources/manifest.json)
