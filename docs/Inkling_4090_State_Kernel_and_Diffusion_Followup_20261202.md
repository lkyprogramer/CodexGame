# 单张 RTX 4090 上的状态提交、4-bit KV 与块扩散探索方案

2026-12-02。适用对象为 29 的单会话 Astral / Inkling-2-Mini。本文回答下一次值得投入什么，以及什么证据足以停止。执行顺序、窗口和任务状态以 [07 台账](inkling-4090-lab-v3.0/docs/07_tasks.md) 为准。

## 1. 先投到哪里

**优先把“这一轮究竟提交了什么”做成可复核的实验，再决定是否付出新的显存、量化和训练成本。** 这是三份初稿真正共用的工程问题。投机验证可以拒绝后半轮，KV4 的共享 scale 可能改写已接受行，块扩散要多次改写活动块。三者都必须说清哪些状态已被下一轮读取，性能则取决于为最终交付的 token 和任务做了多少次无效计算。单人维护只需在现有 Lab 配方、数值门和原始回执上补这项能力。[研究总目标](inkling-4090-lab-v3.0/STRATEGY.md) · [已有 KV 状态合同](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) · [自动探索架构](Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md)

| 初稿及其核心提议 | 本轮取舍 | 进入下一步的证据 |
| --- | --- | --- |
| `Inkling_4090_Kern_Lean_Followup_Plan_20261202.md` 提出 KH-01～10、局部回放和形式证明 | 吸收到 T63、KVX-03、T45 及 K24/K25 已有合同。K25 原件已找回，greedy accept/conv 得到首个 CPU 反例集。后续第一个对象就选这一对实际调用 | 增加新的设备实现之前，先把同一候选的源码、设备产物、输入、实际行为和原始结果对应起来。下一次可以直接对拍已有 device 产物 |
| `lunwen13.md` 提出软件 FP4、写时重排、混合精度与长上下文扩容 | 并入 T44 / K18 的全局 KV 表示问题。保留 K20 的整请求负例。独立编码的 K 行优先，跨 token 的 V scale 排后 | ≤200K 的实际任务出现容量缺口，或同身份、同长度的剩余全局读取时间足以超过整请求噪声。命中其一才申请窗口 |
| `lunw14.md` 提出扩散版 Inkling、小块并行与动态循环 | 保留为改变生成分布的模型候选。沿用 T46 的数值定位、T49 的分通道评估和 T59/T60 的任务判题，独立于 T52 教师与 T54/T55 的精确验证 | 先有同一社区 checkpoint 的可信参考输出与可装入 24 GiB 的候选，再比较短任务。长上下文、工具和变循环各自需要观测 |

**优化目标按真实任务计。** 固定输入、初始文件、工具、超时与独立判题器。先报计划任务数、通过数和预算内完成曲线，再报所有尝试的总墙钟除以通过数，失败和重试照计，通过数为零时只报分母、失败类型与总用时。首 token、预填、每轮草稿与验证、工具往返、终止和峰值显存用于解释差异。固定 token 轨迹分离算子因果，自然生成检验接受长度、工具动作、EOS 和最终产物。R01 两臂都是 1/8 自主完成，各有 28 个请求，后续 20 对请求的渲染不同。裸核或一次生成变快，还需要这层证据才能成为任务收益。[R01 分题报告](inkling-4090-lab-v3.0/tools/t60/results/r01_20261201.md) · [验证合同](inkling-4090-lab-v3.0/docs/05_validation.md)

## 2. 与当前执行面的衔接

初稿所据报告为 `32728182`。本次拉取报告到 `4f23d860`、引擎到 `43de30f`。12 月 2 日 19:33 北京时间通过 `jssh 29` 读到共享源码同为 `43de30f`，可执行文件 SHA-256 前缀为 `9a4a1ca4`。卡为 SM89、24,564 MiB、驱动 610.57.04，当时一个计算进程在卡上，总显存已用 16,310 MiB。以下已完成项只引用对应合同和回执。[现场身份与时间](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/lab.json) · [报告变更记录](inkling-4090-lab-v3.0/CHANGELOG.md)

| 现有工作 | 拉取后能确认的事实 | 本方案消费什么 |
| --- | --- | --- |
| K24 / K25 | 满块 prefill 图复用与 decode 的 NVFP4 单行专家已通过各自合同，K25 默认开启。其 gate_up 微基准改善 4.87%，未过原定 5% 门。另行冻结的复现实验在 1K 和 64K 的 decode 分别提升 2.93% 和 2.18% | K25 作采用实例，K20 作局部改善却未过整请求门的反例。verify 八行、Q8 尾层、wo 仍需各自证据。[K25 原始汇总](inkling-4090-lab-v3.0/tools/k25/results/e2e2_20261202T061855Z/summary.txt) |
| T54 / T55 | T54 的 C1K 首位匹配离线为 1.072×，设备分支 `fd43051` 已有端到端合同。T55 W 的按深度 EMA 策略判 NO_BENEFIT，DFlash2 的 chance 截窗离线估计较实测 burst 高 4.5%～16.4%。第二步 `572d9de` 已实现，贪心 τ=0.65，收益待实测 | 直接复用逐轮成本、桶和已冻结的 A/B。草稿改变时重算整个请求。不能将模拟收益计入共享 main。[T54 合同](inkling-4090-lab-v3.0/tools/t54/t54k_contract.json) · [T55 W 原始汇总](inkling-4090-lab-v3.0/tools/t55/results/20261202T094837Z-w/summary.txt) · [T55 第二步合同](inkling-4090-lab-v3.0/tools/t55/t55c_contract.json) |
| T52 / LPW03 | LPW02 已带偏差结案。T0 首跑中引擎计时和 token 记录有效，HF 把空 DynamicCache 传给循环模型，先前据此选 E 教师的判断作废。现行修订在 T55c 后只补 HF 与报告 | 保留 T52 自己的教师选择、预算与 held-out 监测。扩散样本或模型不混入原训练臂。[教师合同](inkling-4090-lab-v3.0/tools/t52/teacher_contract.json) · [07 执行记录](inkling-4090-lab-v3.0/docs/07_tasks.md) |
| T59 / T60 / T63 | 真实客户端与任务按相同身份验收。T63-A 已能离线复跑 T53、T62。T63-B 的三个独立来源条件已满足，状态为 NOT_RUN，URL 自动分析尚待实现 | 保留现有队列。三个新输入先走本地来源查重、机制匹配与人工确认，下一次用同一清单接入 T63-B。[T63-A 的可执行命令](inkling-4090-lab-v3.0/tools/t63/README.md) · [平台评估](inkling-4090-lab-v3.0/research/20261201/platform_eval.md) |

## 3. 核心基建只做一条闭环

**同一个输入要能复核读写是否合法、候选是否真的执行，以及它能否缩短整次请求。** 上游 kern 的 `Verified` 检查声明、形状及部分 ABI。其局部回放可向候选喂入基线边界的输入。同名 kernel 改了内容时，按 op 签名的 diff 可能报告无变化，RSI demo 用重命名模块触发检查。Astral 的候选直接绑定设备产物的哈希及运行路径标记。机器身份、源码、GGUF、编译选项、shape、输入/模板、草稿与采样配置沿用现有回执字段。时间戳标识一次运行，不能替代这些身份。[kern 静态校验](https://github.com/pegainfer-project/kern/blob/c037bb198996884bd6c2e052eb4111e3f14d25a7/crates/kern-manifest/src/verify.rs) · [kern 的局部 replay](https://github.com/pegainfer-project/kern/blob/c037bb198996884bd6c2e052eb4111e3f14d25a7/crates/kern-test/src/replay.rs) · [demo 的差量检查](https://github.com/pegainfer-project/kern-rsi-demo/blob/1700a53b6e078348857d72d9b09e07a11a694ce2/loop/check)

同模型的 `kern-inkling-2mini` 比 Qwen demo 更适合借鉴 workload、按 visit 的分解和固定参考轨迹。它在 RTX PRO 5000 72 GB Blackwell 上为 SM120a 编译，SWA 用 FP8、后段专家用 MXFP8。作者的 3.000× 是 18 次改动后的加权 kernel workload，总计 GPU 秒。服务测试另有并发、上下文和 KV 配方。我们的 A1 末四层专家为 Q8_0、SWA 为 F16 ring，基准是单卡 SM89 单会话。采用上游的“固定轨迹找到分歧，再独立比较全路径”，基线、设备产物和阈值由 29 的合同提供。[上游同模型版本与 benchmark 定义](https://github.com/pegainfer-project/kern-inkling-2mini/blob/959c4cad320df3cfad6306e6c7fa2e7785652a3f/README.md) · [本轮源码审计回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/kern_lean.json)

### 用 greedy accept 与短卷积提交验证第一条状态合同

设本轮 anchor 在位置 `p`，验证 `k` 个草稿，前 `j` 个匹配。输出为匹配的 `j` 个 token 加上目标给出的下一个 anchor，位置推进到 `p+j+1`。对每个卷积 site、每个 channel，已消费的是旧 anchor 加匹配草稿，故 `new = tail3(old ++ hist[:j+1])`。设备把状态排成 `[channel][3]`、本轮历史排成 `[row][channel]`。最后返回给客户端的 token 是下轮 anchor。host 准入仍以 `p+k_max+2 <= capacity` 检查空间。[实际设备实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/43de30f615b46b6fe907f3486d03e4ff56b758d1/crates/kernels-src/cu/dspark.cu#L296-L342) · [host 容量与发射位置](https://github.com/lkyprogramer/inkling-4090-engine/blob/43de30f615b46b6fe907f3486d03e4ff56b758d1/crates/model/src/inkling.rs#L1279-L1322)

本次在 CPU 用有标签的行对照标量下标翻译和按 channel 取后缀的独立定义，覆盖 `k=1…7, j=0…k` 的 35 组、两个不同宽度的 site。漏算 anchor 的负控在 35/35 组出现差异，错交整轮在 28/35 组出现差异，时间顺序反转在 28/35 组出现差异。全接受时“错交整轮”与正确状态相同，正好说明测试必须有部分拒绝。下一个有价值的步骤是在所属任务的窗口用同一输入调用真实 CUDA launcher，逐项比较 token、位置、conv 内容及边界哨兵，再测容量末端与连续两轮。CPU 代数对照的证据到此为止。[可离线运行的脚本](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/replay_commit.py) · [结果和适用范围](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/lab.json)

后续性质按实际改动选。涉及 SWA 时，用绝对位置、请求/内容代次、读者角色和有效窗口检查合法读集。拒绝后留在物理行上的旧字节可以存在，但同一位置重新生成后不可读到旧代。target verify 能读本轮因果前缀，DFlash2 的 `row_shift` 与 DSpark 的窗口各走已有 T45/T62 oracle。涉及图复用时，区分满块 prefill 的 `(active_draft_address, spec_epoch)` 和各 draft 自己持有的轮次图。只在 buffer 寿命、地址或图 key 真正变化时补断言。[KVX-03 状态合同](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) · [T62 oracle](inkling-4090-lab-v3.0/tools/t62/oracle.py) · [图 key 的实际实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/43de30f615b46b6fe907f3486d03e4ff56b758d1/crates/model/src/inkling.rs#L972-L997)

**Lean 只证明写进命题的性质。** 现有 K20Layout 的四条 Nat 定理可复用。下一条优先写 accept/conv 的序列、下标和机器整数边界，把 launcher 的合法 shape、无别名、缓冲区长度与代码 revision 放在同一回执。CUDA-Oxide v0.5.0 的预览检查来自 Rust MIR 的证明义务，已有 SM89 的编译证据到 NVVM IR。Astral 当前实际执行 nvcc 产生的 fatbin。两者的对应仍要通过生产 launcher 和候选设备产物验证。只有某个可替换的小算子确实受益时才做 Rust 设备候选。Proofline 1.3.0 的旧执行回执只适用于当时的版本。1.4.1 源码中的通用模型仍可能将 GGUF type 40 按 F16 估算、FP8 漏 scale。这里先从实际 GGUF、访问次数和流量算账，NVFP4 每 64 个值占 36 B，硬件 Roofline 只作理想下界。用 K25 与 K20 一正一负校准后才拿来给候选排序。[历史证明与编译回执](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_cuda_rust/receipt.json) · [CUDA-Oxide 的证明边界](https://github.com/NVIDIA/cuda-rust/blob/32b93c104dc6e6445a9884f8e16f4862f2da951f/cuda-oxide/oxide-proofs-preview/README.md) · [Proofline 的张量计数](https://github.com/kongtou20070406/proofline/blob/d464f10835e85aa7d2cbda86f01fb44db678ee0b/proofline/llm_moe.py)

### K25 已用来验证证据交付

固定报告提交的 K25 v2 单测在干净检出中为 7 通过、2 失败、2 错误。两次运行各缺 12 份 `gen_*.log`。本次从 29 的原始 run 只读取回 24 份，共 139,884 B，逐份核对远程 SHA-256，按原名放回原目录。原有检查器现为 11/11，两次复算均得 `receipts: VALID` 与 `verdict: KEEP`。第二次复现的汇总与 29 存档逐字节一致。第一次存档比 v2 输出少一行回执状态，保留其原始字节。额外的 `num/` 标记逐文件重计和重新执行 G2 是不同的验证范围。本次补足的是 v2 的必需输入。[首轮原件目录](inkling-4090-lab-v3.0/tools/k25/results/e2e_20261202T043439Z/) · [独立复现原件目录](inkling-4090-lab-v3.0/tools/k25/results/e2e2_20261202T061855Z/) · [逐文件 SHA 和判定器身份](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/lab.json)

## 4. KV4 先回答哪一部分值得压缩

**容量账只算能动的 8 个 global visit。** A1/R3 有 24 个物理层、48 个逻辑 visit。8 个 global slot 持有长历史，40 个 SWA slot 各用有界 F16 ring。每个全局 slot 有 8 个 KV 头，head dim 为 128。每份 K 或 V 每头每行的现有 KV8 是 128 B E4M3 加 4 B scale。若用每 16 个值配一个字节 scale 的独立行，变成 64+8=72 B。下表按 204,800 个物理位置折算。

| 压缩范围 | 理论减少的持久分配 | 解释 |
| --- | ---: | --- |
| 只压全局 K，V 沿用 KV8 | 0.7324 GiB | `8 × 8 × (132−72) × 204800` 字节 |
| 全局 K 和 V 都用独立 group16 行 | 1.4648 GiB | 两份全局分配合计 3.2227 → 1.7578 GiB。40 个 3,072 行 F16 ring 仍为 0.46875 GiB |

这是理想持久 payload 加行内 scale 的差额。实际显存须另计分配对齐、保护层/行、临时重排、草稿、图和预填工作区。T44 已在该长度运行，历史峰值 DFlash2 23,564 MiB、DSpark 24,048 MiB。初稿中 6 GiB → 3.81 GiB、128K → 约 202K 的均匀容量示例无法确定本机的容量拐点。K18 的历史探针对在途加载更敏感。K20 三头共读曾让 200K decode 快约 8.3%，但 200K/256 输出的冷请求只省 0.181 秒，小于 0.229 秒散布，保持 NO_BENEFIT。[现有分配公式](https://github.com/lkyprogramer/inkling-4090-engine/blob/43de30f615b46b6fe907f3486d03e4ff56b758d1/crates/kernels/src/inkling.rs#L180-L188) · [KV4 容量与作者 CSV 复算](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/kv4.json) · [K20 冷请求复算](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/lab-replay.json)

**一手结果给出了能迁移的想法，也给出了质量风险。** KV4 v2 的 Hopper C2 裸核对较快的 XQA/FA4 FP8 快 1.22–1.76×，Llama-3.1-8B 在 vLLM 完整 decode step 的 B1 只到 1.01–1.05×。作者后来公开的 L40S CSV 在五个 B≥8 形状上为 1.562–1.690×，用的是 FlashInfer FA2。B8×8K 各自取最快配置，FP8 0.2611 ms，NVFP4 0.1596 ms。SM89 可研究 warp 级 FP8 MMA 和写时排布，Hopper 的 TMA、WGMMA 与 fragment 布局需另做实现。120Ki 的 Llama 检索同一百题，BF16/FP8/KV4 分别答对 44/31/29，KV4 相对 BF16 有 16 题由对变错、1 题由错变对。由空缓存开始的 600 秒突发服务也不能用来估算持续吞吐。[论文 v2](https://arxiv.org/html/2611.30027v2) · [作者固定版本与原数据](https://github.com/thomaszhang2661/kv4-hopper/tree/37d71742fea18b15be9c8c247fb1a2f1369ed904) · [NVIDIA 的 warp MMA 硬件说明](https://docs.nvidia.com/cutlass/latest/media/docs/pythonDSL/cute_dsl_api/cute_nvgpu_warp.html)

重开后分三步，每步只换一个机制。第一步在 T44/T46 写入再读回同一组行，用离线对照比较逐 visit 的 attention、logits、长检索与结束行为。先测 K-only，保持 V、SWA、计算精度不变。第二步才测 SM89 写时重排、寄存器解包及 FP8 QK，分别记追加成本、读流量、寄存器与 spill、prefill、decode 和 verify。第三步才考虑跨 token 的 V 共用 scale，并测拒绝后按同前缀续写。将实际请求的 TTFT、输出长度、无探针墙钟和峰值与同身份 KV8 配对。容量目标还需展示原先装不下的那个任务能正确完成。长历史、短输出由预填主导时，同时查看冷请求收益。[KV4 已有实验设计](Inkling_4090_Source_Research_Supplement_20261201.md) · [K18 与 K20](inkling-4090-lab-v3.0/docs/04_astral_fork.md)

两个 CPU 反例可在申请 GPU 前淘汰错误实现。对 K 去均值时，若普通 token 的 logit 减 1、虚拟 sink 保持 0，普通 token 权重从 0.5 变成约 0.269。应补偿到同一 softmax 参考系。对 C2，多行共享的 V scale 由 1 升至 4 后，现有行可从 1.5 变成 2，拒绝追加后只回退位置无法修复。以“接受前缀 → 提议极值 → 拒绝 → 相同输入续写”检查已提交 payload、scale、可读位置和 logits。sink、长程质量或回滚任一失败即停。机制成立且端到端越过事前冻结的散布门，才讨论默认格式。[负例、位映射与归属](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/kv4.json)

速度门可先在 CPU 上算上界。令 `f` 为相同负载中**可替换部分占整请求墙钟的比例**，裸核加速 `s` 对应的乐观上界是 `1 / (1 − f + f/s)`，还需扣除写入、重排和同步新增时间。初稿的 1.176× 隐含了特定 `f` 和 `s`。T53 的 busy 占比可用来找热点，不能直接当作这个 `f`。用当前二进制、相同输出长度与缓存模式的时间分解代入后再决定是否写 kernel。

## 5. 块扩散先回答模型能否交付

DiCALM 是从 LFM2.5 的 350M/1.2B 卷积注意力模型转换到 masked diffusion 的论文。作者引入未来卷积、mask warm-up 与联合 AR/去噪训练，显式排除长思考训练轨迹。H100 80 GB、batch 1、eager GQA、block 32、阈值 0.9，各基准取 100 个 prompt、三次预热和三次重复，只计含输入处理的 `model.generate`。相对同底座同监督数据微调的 AR 模型，1.2B/350M 七个基准的平均加速各为 1.43×/1.42×，最大值 1.79× 属于 350M。1.2B 在 IFBench 把阈值从 0.9 降到 0.7，作者报告的分数从 18.78 降到 16.16。只有论文的训练、模型和解码规则同时成立时，这组质量/速度才有解释力。[DiCALM 原文与表 1/3](https://arxiv.org/html/2611.33919v1) · [表格复算与实验分母](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/diffusion.json)

社区 `summerAIO/Diffusion-Inkling-2-mini` 是另一套 checkpoint。固定发布的权重索引有 13 个分片、52,822,725,632 B（49.195 GiB）。24 个物理层出现 96 个 `future_taps` 条目。runner 让单 CUDA 设备加载 BF16 及部分 FP32 模块，默认 block 128、阈值 0.7、eager、关闭 prefix cache、reasoning effort 为 none，输入加输出限 1,024 tokens。源文件把前缀设为因果、当前块设为双向，用位置 `i−1` 的 head logits 预测位置 `i`。社区默认可跳过低置信位置先填后面的孔。论文 PARD 取左侧连续前缀。若三个候选置信度为 .50/.92/.80、无重复或特殊 token 干扰，阈值 .7 时社区可先填第 2、3 位，论文先填第 1 位。训练细节、精确底座 revision 和该 checkpoint 的独立任务质量仍缺证据。[社区固定 runner](https://huggingface.co/summerAIO/Diffusion-Inkling-2-mini/blob/a9a1e968000bd85233aa2237b7423e5c0edba0cd/run_diffusion.py) · [mask、提交、阈值与下标实现](https://huggingface.co/summerAIO/Diffusion-Inkling-2-mini/blob/a9a1e968000bd85233aa2237b7423e5c0edba0cd/block_diffusion.py)

**决定吞吐的是最终可见 token 与所有 forward 的成本。** 每块记录连续可见 token、去噪轮数、因果提交轮数、每个 visit 的专家并集和每专家行数，以及 head、前缀重算和 cache copy 的时间。按独立均匀 top-8/128 的玩具模型，32 行期望触达 111.77 个专家，128 行已达 127.97。实际相关性要从路由 trace 读取，默认无 cache 时还要算前缀行。旧 T14 的 plain 143.1、DSpark 173.9 tok/s 与初稿举例推得的 214.6 不能用来排序。连现有 T55 W 的短桶贪心 burst 都已记录 DFlash2 260.9、DSpark 217.5 tok/s，两者也仅是各自配方的历史观测。[T55 同期桶与实测分母](inkling-4090-lab-v3.0/tools/t55/results/20261202T094837Z-w/summary.txt) · [权重、循环层和专家计数](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/diffusion.json)

| 顺序 | 最小验证 | 通过后才投入什么 |
| --- | --- | --- |
| 参考与状态 | 优先取作者可校验的小样本 BF16 张量或同 checkpoint 的可信运行。核对块边界、未来卷积 offset、logit shift、提前 EOS 与跳位。将全前缀重算和试写/提交模式逐 visit 比较。现有 `BlockPrefix` 共享历史 K/V、复制可变 conv 与计数，去噪临时状态可丢弃，完成块须因果重算以建立下一块前缀 | 基准缺失就保留资料候选。资源条件成立后再考虑独立的参考运行。49.195 GiB 的权重已经超过 29 总显存 |
| 24 GiB 可行性 | 导出单独的量化身份，保住 future taps 和原有浮点敏感部件，实测权重、scratch、图与 KV 峰值。用固定 token/mask 对比 BF16 的 logits、置信排名、阈值翻转、提交位置与短题通过数 | 有可信配对结果、实际驻留余量且质量满足事前门限，才实现一个小块配置。任何一步无法复现，只归档原因 |
| 真实能力与速度 | 从短、可判分、无工具且 prompt+output ≤1,024 的交集开始。锁定共同 token/时间预算，用各自原生模板记录若干短块宽、每轮有效产出和整题墙钟，对照同版本 AR plain 及已验收的最佳草稿。双方均支持时再测工具/长思考 | 观察到质量、时间或显存的可重复改善，才申请更多窗口。32K+、工具 SSE、动态循环和扩散草稿接 DSpark 分别进入自己的兼容或模型评估 |

## 6. 给下一位维护者的入口

1. **在控制机取证。** 先查本批清单中的 URL + revision，再按“改变状态提交 / 改变每行字节 / 改变生成分布”匹配所属任务。相同版本与机制直接复用回执。如果只增加结果 CSV，就只复算新增行。一个来源可以有多个机制，一个机制只保留一个归属。T63-A 沿用现有两种配方，新 URL 目前以普通 JSON 记录一张候选卡。
2. **只推进一个能证伪的候选。** 第一张卡可写为“KVX-03，greedy accept/conv，`k,j` 的 35 组，基线 `43de30f`，独立 suffix oracle，负控漏 anchor，缺 SM89 launcher 对拍”。已有 `kbench` 用于选定的数值热点。状态 kernel 则走实际 typed launcher。先固定输入和负控，再最小化捕获边界。后续有热点时用真实 shape、路由、出现频率排候选，再用独立完整运行和自然请求裁决。将固定 shape 耗时加权只能给出候选排序。
3. **按 07 决定是否开窗。** CPU 工作与 T55c、LPW03、T54 可并行。GPU 实验只接所属任务的串行窗口。每轮改一个机制，保留关闭开关、原二进制和恢复记录。已有 `lab_window.sh`、driver guard、nsys、kbench 计时足以支持首轮。来源数、Lean 定理数或暂时空闲均不触发开窗。跨任务的组合验证放在各自单独通过之后。
4. **做出可复算的决定。** 回执一起保存身份、原始输入、分母、缺测、负控、恢复与判定理由。无收益、质量失败或上界不足时保留反例，关闭相应候选。T61 的读集近似、T62 的导入跳过、T33/T34 的深度、K20 性能和 T52 训练各沿用原重开条件。这套流程可用现有目录、标准库和一个工作分支维护。[台账与窗口合同](inkling-4090-lab-v3.0/AGENTS.md) · [语料更新规则](inkling-4090-lab-v3.0/research/corpus/README.md#后续更新规则)

在 Lab 根目录可直接从固定 URL 找到机制、已有任务、回执和下一项缺失证据。下例输入论文，换成清单里形如 `https://github.com/…/tree/<commit>` 的固定地址即可查询项目。未知 revision 返回空，同一输入重复查询会得到相同的卡片。

```sh
jq --arg url 'https://arxiv.org/abs/2611.33919v1' '
  ((.papers[], .repositories[]) | select(.source == $url) | .id) as $id
  | .inputs[] | select((.papers + .repositories) | index($id))
  | {input, mechanisms, receipt, next_evidence}
' research/corpus/snapshots/20261202_new1/manifest.json
```

从 `docs/inkling-4090-lab-v3.0` 可离线执行下列复核。K25 读取历史 GPU 运行原件，第二条在 CPU 上对拍状态。此次已归档 DiCALM 原始 PDF/TeX、社区发布源码和配置、固定 kern 与同模型项目、KV4 更新后的 CSV 与源码。外部项目与文章指纹、目录和版本均记在[本批 manifest](inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/manifest.json)。本轮研究未下载模型权重，未运行新的 Lean 证明、GPU benchmark 或训练。

```sh
python3 -IB tools/corpus_evidence.py
python3 -IB research/corpus/snapshots/20261202_new1/replay_commit.py
python3 -IB tools/k25/test_k25_e2e_sum.py -q
python3 -IB tools/k25/k25_e2e_sum.py tools/k25/results/e2e2_20261202T061855Z
```
