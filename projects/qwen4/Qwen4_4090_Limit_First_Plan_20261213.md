# Qwen4 · 4090：先到硬件极限，再做 Loop

2026-12-13 · 生产 fork 4dfa4c4（kernel 环境同 v3.0.406）· 台账 v3.0.419 · 核实对象：[Qwen4_4090_Post_Iteration_20261213](Qwen4_4090_Post_Iteration_20261213/README.md)（下称 GPT 文档）

标注：[事实] 读过原文、代码或运行结果；[推断] 基于证据的估算；[待验证] 需要实测。外部来源由两个只读子代理逐条打开，作者自报的数字单独标明。

## 结论

1. **GPT 文档的数据基本可靠，但它的路线不满足"先到硬件极限"。**
   - 能复算的都对得上：LQ-R03 统计、Q4-16 面板换算、容量 2,039、代码引用和外部引用。
   - 它只安排了一个 ≤3% 的实验（MOE_GROUP 按宽度 A/B），megakernel 仍然暂缓。它没有定义什么叫"到极限"，也没有给退出条件。
2. **极限的锚点要改。** 每步实际要读 3.23 GB 权重，外加 0.13 GB GDN 状态读写。
   - 台账 v3.0.407/415 和 GPT 文档都按 2.4–2.6 GB 算，漏了 BF16 的 HC 矩阵（0.68 GB，每步 80 次）。
   - 修正后 plain 下限约 3.55 ms/步（8K）、3.65 ms（200K）。现在是 5.19 / 5.91 ms，带宽效率约 68% / 62%，不是 45–50%。
3. **最大的可回收时间在 spec 的 verify。** [推断]
   - 200K 每轮 verify 实测 9.82 ms，按字节估算下限约 4.5–4.9 ms。整轮 11.7 ms，下限约 5.6–6.0 ms。
   - plain 每步还有约 1.0–1.7 ms 可回收。
   - prefill 在 17 s 的 kernel 时间里估计还能省 5–7 s。
   - 同卡同模型的公开数据（NInfer 系，作者自报）：plain 3.7–3.9 ms、prefill 13.6–16K tok/s。我们的 prefill 是 11–12K tok/s。
4. **新计划分 L 阶段（极限）和 Q 阶段（Loop），L 退出后才进 Q。**
   - L0 先测：ncu 字节账、同卡天花板微基准、NInfer 同卡对照、spec 诊断、GPT §3.1 的 A/B。
   - 然后按测出的缺口依次做 verify、小 kernel 融合、prefill。最后才做改数值的项。
   - 收口不再用"单项 <3% 即结案"，改成每类对照可达上限的累计缺口账（§2.5）。
5. **旧测题回答不了"循环有没有用"。**
   - stock 只在 15/244 题上错过，没有一道三次全错，任何改进最多多对 2.19 pp。
   - HumanEvalFix 已公开三年多。2,928 次 rollout 没有一次撞到思考预算。
   - 作者的 p 值把同一题的 3 个种子当成独立样本。
   - 新题集在 L 阶段并行建，主要用 CPU（§4）。它先作为改数值优化的质量门，再作为 Q 阶段的主测题。

## 1. GPT 文档逐项核实

| GPT 文档的说法 | 核实结果 | 依据 |
|---|---|---|
| §1 输入 204,800 时只剩 2,039 个输出位置 | 对。带草稿时余量为 k+2=9（DFlash2 每块 8 个，k=7），206,848−204,800−9=2,039 [事实] | [request_room](https://github.com/lkyprogramer/inkling-4090-engine/blob/4dfa4c4c37263fa187fb34a348604be43c9d151b/crates/api/src/engine.rs#L224-L231) |
| §1 显存只余 690 MiB | 对（24,564−23,874）[事实] | [big.mem_peak](../../ledger/tools/q4/results/q4_21f_20261209/pk_park/pk_gate/big.mem_peak.txt) |
| §1.1 74 条请求：decode 占 68.9%；continue 占 prefill 80.3%；20% 的长输出请求占 69.2% decode；复用 90.2%；每轮接受 1.73 | 算术全部吻合 [事实]。这批请求大多是停放门和 pi 测试的流量，不代表日常分布（GPT 已注明） | [worker-aggregate.json](Qwen4_4090_Post_Iteration_20261213/worker-aggregate.json) |
| §2.1 Q4-16 表、打平接受数，以及 300 / 400 tok/s 需要的条件 | 逐项复算吻合 [事实] | [q416 sum](../../ledger/tools/q4/results/q4_21f_20261209/q416_panel/sum.txt) |
| §2.1 活跃权重 2.4–2.6 GB，下限 2.54–2.75 ms | **不对**。沿用了台账 v3.0.407 的估算，漏了 HC 矩阵（BF16，0.685 GB）和 GDN 状态读写（0.126 GB）。按头文件统计，权重是 3.234 GB，下限约 3.55 ms [事实] | [byte_census](../../ledger/tools/q4/results/q4_21f_20261209/byte_census/README.md) |
| §2.2 D2/D2b 的间隙主要是追踪开销；HX23、AV 不再扫 | 对，与台账 v3.0.408/409 一致 [事实] | 07_tasks v3.0.408 |
| §3.1 `ASTRAL_MOE_GROUP` 同时覆盖 NVFP4 和 IQ；t=2–8 走 grouped，>8 走 sorted/P1；注释只写了 NVFP4 | 对 [事实]。IQ grouped 只做过逐位检查（v3.0.252、v3.0.414），**没做过按宽度的计时 A/B** | [开关](https://github.com/lkyprogramer/inkling-4090-engine/blob/4dfa4c4c37263fa187fb34a348604be43c9d151b/crates/kernels/src/ops.rs#L1131-L1136)、[分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/4dfa4c4c37263fa187fb34a348604be43c9d151b/crates/kernels/src/ops.rs#L2923-L2934)、[调用](https://github.com/lkyprogramer/inkling-4090-engine/blob/4dfa4c4c37263fa187fb34a348604be43c9d151b/crates/model/src/qwen4/session.rs#L4109-L4187) |
| §3.1 引用的 MoE 投机解码论文 | 存在，归属准确。按专家去重的 kernel，有效带宽只有逐槽的 0.32–0.75 倍；只在每次验证 5–8 个 token 时才更快，有的配置一直不更快 [事实] | [arXiv 2610.34440](https://arxiv.org/abs/2610.34440v1) |
| §3.2 草稿按累计 chance 和 floor 截短；judge 是单点草稿下正确的投机采样 | 对 [事实] | [draft.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/4dfa4c4c37263fa187fb34a348604be43c9d151b/crates/model/src/qwen4/draft.rs#L455-L468)、[judge](https://github.com/lkyprogramer/inkling-4090-engine/blob/4dfa4c4c37263fa187fb34a348604be43c9d151b/crates/api/src/qwen4engine.rs#L649-L667)、[Leviathan 2023](https://proceedings.mlr.press/v202/leviathan23a.html) |
| §3.2 RadixArk / incoai 两个 DFlash2 草稿 | 都存在 [事实]。incoai 的 config 与 RadixArk 逐字节相同，"长上下文微调"没有给任何数字。RadixArk 的接受长度是在 GB300、NVFP4、并发 64、40,960 上下文下测的 | HF 卡片 |
| §4.1/4.2 LQ-R03：15/244 题错过、0 题三次全错、共 16 次错误、上限 +2.19 pp、平移重试表、留一选择 | 全部复现 [事实]。本机 Python 3.11 的结果与它的 replay.json 只在浮点末位不同（3.12 起 `sum()` 改为补偿求和），所以它 §7 的 `cmp` 检查在 3.11 上会报不同 | [replay.py](Qwen4_4090_Post_Iteration_20261213/replay.py) 本地复跑 |
| §4.3 作者受控复核 82.6% 对 82.0% | 对：W/L 31/28，p=0.795，作者原话"does not make Qwen 4 smarter overall" [事实] | [作者博客](https://blog.tiltastech.com/projects/looped-qwen4-controlled-reanalysis/) |
| §5.1 上游 loop_math 的 rem 门控（T2 与 T3 第一次回环不同） | 对 [事实]。发布的 v2.2 是否开启 per_pass 未确认 [待验证] | [loop_math.py L105–114](https://github.com/jasontitus/loopedqwen-next/blob/8288d80a2ae6c81ce73a7fc45cfa6f6723b5f2fe/src/looped_qwen_next/loop_math.py#L105-L113) |
| §5.1 Adaptive 版"选浅层输出却仍执行深层" | 对：`for p in range(1,T)` 对所有 token 跑完全部额外遍，只用 `torch.where` 换输出，一点计算都没省 [事实] | [modeling L1061–1097](https://huggingface.co/rapid-mlx/Adaptive-Looped-Qwen4-35B-A3B/blob/9175c630a2eb2b78c59e54e668b29fe12a184fad/vllm_looped_qwen4_exp/modeling_looped_qwen4_exp.py#L1060) |
| §5.2 引用的循环模型论文 | 全部存在 [事实]，有三处要限定：D-PACE 是动态位置权重，不是固定的"早拒位置"；2611.13378 是 encoder-decoder；Huginn 摘要里没有"以深度换推理"的说法 | arXiv 摘要页 |
| §5.3 A 用 Inkling-2-Mini-Base 做深浅教师 | 这是 26.4B 的循环 MoE，固定 3 遍，卡片建议 ≥32 GB 显存，4090 跑不了，只能在 G4 上做。它也不是 Qwen4 的对照 [事实] | [HF 卡片](https://huggingface.co/thinkingmachines/Inkling-2-Mini-Base) |
| §6.2 G4/Colab 排期 | 与既有约束冲突：未经你批准不启动 G4。本计划的 L 阶段和 Q1 都不依赖 G4 | — |

**GPT 文档漏掉或低估的四点：**

- **没有同卡的"可达上限"参照。**
  - NInfer 系引擎跑同一模型、同型号卡，作者自报：plain 3.7–3.9 ms/token，约 2.8 GB/步，带宽约 76%；prefill 13.6–16K tok/s（[文档](https://github.com/iamwavecut/ninfer-all/blob/master/docs/qwen4-35b-a3b.md)、[4090 移植](https://github.com/JGamboa/ninfer-4090-windows)）。
  - 它的镜像 `ninfer-all:cuda12.9` 和模型文件在 4090 上已经放了 9 天，从没跑过（XM-02，v3.0.192）。
- **verify 的多行稠密 GEMV 没有被当作主要缺口。**
  - 台账 v3.0.263 实测 x8 耗时是 x1 的 1.46 倍。
  - 公开实现做到 1.05–1.12 倍：llama.cpp 5 列 1.05×；3-bit 每块只解码一次、各列复用后，3 token 从 1.55× 降到 1.12×。
- **prefill 在 pi 用法里主要是 continue 追加。** 74 条中 continue 占 prefill 时间的 80%，平均每次追加约 6.4K token。应当测"追加 2–8K、上下文 100K 以上"的吞吐，不能只看 200K 冷启动。
- **每步 1,035 个 kernel 的固定开销本身就是一项。**
  - 公开测量：graph 内每个节点约 0.55 µs（RTX 3060，[NVIDIA](https://developer.nvidia.com/blog/constant-time-launch-for-straight-line-cuda-graphs-and-other-performance-enhancements)），再加 ramp 和尾部。
  - 我们每个 kernel 平均摊到约 1.6–2.5 µs 的缺口。

## 2. 修正后的极限模型

### 2.1 plain 每步读的字节

按 [q4_byte_census.py](../../ledger/tools/q4/q4_byte_census.py) 统计，只读 GGUF 与 safetensors 头 [事实]：

| 类 | 参数 | 部署精度 | 每步字节 |
|---|---:|---|---:|
| GDN 投影（30 层 qkv / z / out） | 1,011.6M | Q8_0 | 1.075 GB |
| HC 矩阵（80 个子层的 down/inject 与 up，加末端 mixer） | 342.4M | BF16 | 0.685 GB |
| LM head | 508.6M | Q8_0 | 0.540 GB |
| 路由专家（40 层 × top-8/256，GSQ-RCO IQ3_S 系） | — | IQ 混合 | 0.410 GB |
| QSA（10 层 q/k/v/o 与 indexer） | 285.7M | Q8_0 | 0.304 GB |
| 共享专家 | 125.9M | Q8_0 | 0.134 GB |
| router、PLE 投影与其余 | 42.7M | BF16 / F32 | 0.087 GB |
| **权重合计** | | | **3.234 GB** |
| GDN 递推状态（f32，读写各一次） | | | 0.126 GB |

- **下限**：按实测读带宽 945.9 GB/s，8K 约 3.55 ms/步。200K 另加索引压缩键与选中 KV 约 0.09 GB，约 3.65 ms [推断]。
- **效率**：Q4-16 面板是 5.19 / 5.91 ms，即 68% / 62%。
- **目标**：带宽效率 85% 时为 4.2 / 4.3 ms。
- **同卡参照**：NInfer 按作者自报约 76%，套到我们的字节上是 4.67 ms。

### 2.2 plain 的缺口在哪

台账 v3.0.262 的 decode 归因与 nsys11（32K，节点追踪）的数字合起来看 [推断，二进制不完全相同，L0a 用 ncu 重测]：

| 部分 | 实测 ms/步 | 字节下限 ms | 缺口 ms |
|---|---:|---:|---:|
| 稠密 Q8 GEMV（含 LM head） | ~2.55 | ~2.16 | ~0.4 |
| HC BF16（dz GEMV 只有 33 个 block，靠 L2 预读补） | ~0.62–0.77 | ~0.72 | ~0 |
| IQ 专家 GEMV | ~0.91–0.97 | ~0.43 | ~0.5 |
| 其余约 900 个小 kernel（norm、router、topk、swiglu、rep_rows、combine、GDN 递推、注意力） | ~1.0 | ~0.25 | ~0.75 |

有两个缺口靠"逐个 kernel 调参"拿不回来：

- **专家**：专家 GEMV 平均只到约 45% 带宽。down 投影的 K 只有 512，每行工作量很小；而选哪些专家要等 router 算完，没法提前预读。
- **小 kernel**：约 900 个，每个只有 1–5 µs。

对应的手段是融合、按专家权重组织的 kernel、按预测路由预读（NInfer PR 544 在 5090 上 +2–4%），最后才是 persistent kernel。

### 2.3 spec 每轮（200K）

| 阶段 | 实测 ms | 估计下限 ms | 依据 |
|---|---:|---:|---|
| draft（DFlash2，5 层 395M Q8 + 目标 LM head 读一次） | 1.57 | ~1.0 | 0.96 GB |
| verify（t=1+K 行） | 9.82 | ~4.5–4.9 | 非专家 2.82 GB 读一次，加状态和注意力，加专家并集 |
| commit | 0.32 | ~0.1 | state-only |
| 合计 | 11.72 | ~5.6–6.0 | |

- 专家并集按 NInfer 文档的 4/8 个 token 时 24/37 个专家估算，约 1.23–1.90 GB [待验证，本引擎没测过]。
- 若接受数不变，整轮到下限的 75–85% 时为 6.6–8.0 ms/轮，即 2.0–2.5 ms/token，400–500 tok/s。现在是 279 tok/s [推断，L0a/L0d 定准]。
- 这是 decode 最大的单项：每轮的绝对缺口约 4.9–5.3 ms，plain 每步约 1.6–2.3 ms。生产里 74/74 请求都走 spec。

### 2.4 prefill（204,800 冷启动）

| 类 | ncu10 实测 s | 工作量 | 可达参照 | 估计 s |
|---|---:|---|---|---:|
| 稠密 int8 | 2.97 | 5.9e14 int8 运算，约 199 TOPS | 4090 上 cuBLASLt 约 560 TOPS（[论坛实测](https://forums.developer.nvidia.com/t/ada-geforce-rtx-4090-fp8-cublaslt-performance/250737)） | 70% 时约 1.5 |
| MoE 专家 | 3.74 | 4.1e14，加 IQ 解码；约 110 TOPS，issue 51–58% | 同上，扣除解码开销 | ~1.5–2.0 |
| HC | 3.94 | f16 GEMM 1.4e14，加 f32 四流读写；combine/inject 已到 DRAM 95% | 946 GB/s | 逐位约 3.0（dz/mix 到 85% DRAM）；流改 bf16 约 2.2 |
| 稀疏注意力 + indexer | 3.28 | 约 1.2e14，受 L2 tag 限制（72%） | 未知 | L0a 测 |
| GDN | 2.40 | 串行递推（u5 后递推约 1.2 s） | FMA 下限约 128 周期/token | 逐位约 1.6；分块约 1.0 |

[推断] 逐位路线约 11 s（约 18.6K tok/s），加上改数值的项约 9.8 s（约 21K tok/s）。现在 HTTP 冷启动 16.3 s。

### 2.5 什么叫"到了极限"（替代冻结的 3% 规则）

1. **按类**：每个占比 ≥2% 的类都要达到可达上限，否则写明物理原因（串行依赖、L2 tag、并行度由问题定死）。
   - decode 的权重流：≥85% 的同卡实测读带宽。
   - prefill GEMM：≥70% 的同形状 cuBLASLt/CUTLASS。
2. **整体**：
   - plain ≤ 下限 / 0.85；
   - verify 每轮 ≤ 下限 / 0.75；
   - prefill ≥ 各类可达值合成后的 0.7。
3. **同卡外部对照**：每个指标都不差于 NInfer 在我们卡上的实测，或者差距能用字节和精度差解释。
4. **收口**：剩余候选的累计估计收益 <5% 才收口。不再"单项 <3% 就结案"，因为 1–2% 的逐位项可以叠加。

## 3. L 阶段：极限优化

**三类改动：**

| 类 | 定义 | 门 |
|---|---|---|
| A 逐位不变 | 输出 token 与改动前完全相同 | selftest 逐位 + spec 等于 plain |
| A′ 只改浮点求和顺序 | 确定性的，差异在 fp32 舍入级，例如 GEMV 改 K 切分或 split-K | E1 NLL、needle、java 门 + spec 等于 plain |
| B 改精度或算法 | 例如激活改 int8、HC 流改 bf16、分块 GDN、稠密改 K-quant | 原质量门 + §4 新题集的质量子集 |

**不变量与测量规则：**

- spec 与 plain 的 greedy 输出逐 token 相同，这是硬不变量。多行 kernel 的每一行，运算顺序必须与单行版相同。
- AB/BA 交替，至少 5 对做筛选，另找一天用留出文本复验。
- 用无探针版做判定，探针版只用来定位。
- 不锁频（不能用 `nvidia-smi -lgc`），只记录时钟、功耗和温度。
- 每次 GPU 运行：停生产，driver guard 前后各查一次，跑完恢复生产。
- 部署候选照旧过 HTTP 体验门。

| 编号 | 内容 | 预期 | 判据与依据 |
|---|---|---|---|
| **L0a** | ncu 字节与 FLOP 账：<br>• plain（8K/200K）<br>• verify（t=1…9 逐个宽度）<br>• draft、commit<br>• prefill（4096 满块，以及 100K+ 上下文下追加 512 / 2K / 8K）<br>每个 kernel 记 `dram__bytes`、时长、issue 和 occupancy | 产出"缺口账"，替代 §2 的估算 | 只测量，不改引擎 |
| **L0b** | 同卡天花板微基准：<br>• 流式读按 launch 大小扫，得到单 kernel 的固定成本<br>• 我们 GEMV 形状的理想读<br>• 我们 prefill 形状的 cuBLASLt INT8/F16 GEMM | 每类的"可达上限" | 不改引擎 |
| **L0c** | NInfer 同卡对照：用现成镜像，同一批提示（a1/a3/32K/200K），测 plain、spec、prefill | 外部锚点 | 镜像能否在现有驱动下跑 [待验证]。不碰驱动，跑不起来就记 BLOCKED |
| **L0d** | spec 诊断（GPT §3.2）：K、chance 分箱、接受前缀、首拒位置、截断原因、t。另做诊断构建 | 区分"提得短""第一个就错""早停" | 计数脱敏落盘，不逐轮拷回 |
| **L0e** | GPT §3.1：`ASTRAL_MOE_GROUP=0/1` 按宽度 A/B | 只改开关，零代码 | 部分宽度反转时，先算按 t 静态分派的上界 |
| **L0f** | 两个 DFlash2 权重在 32K–200K 上的接受率 | 只影响速度，不改输出 | 配置相同，可以直接换 |
| **L1** | verify（A）：<br>• 多行稠密 GEMV 每块只解码一次、各行复用，目标 x8 ≤ 1.15× x1（现在 1.46×）<br>• MoE 改按专家权重组织，按宽度分派<br>• verify 小 kernel 融合<br>• 在累计账里重新评估去掉快照（2–3%） | 每轮 −2.5～−4 ms [推断] | 每轮 ≤ 下限/0.75 |
| **L2** | plain 与小 kernel 融合（A/A′）：<br>• 每步 kernel 数 1,035 → ≤400<br>• HC dz 等少 block 的 GEMV 加并行度（A′）<br>• 专家 down（K=512）kernel 重写<br>• 审计 graph 里的 memset 节点和假依赖（有移植版靠这一项 +11%）<br>• 按预测路由预读专家 | plain −0.8～−1.2 ms [推断] | plain ≤ 下限/0.85 |
| **L3** | persistent kernel 决策点：L1/L2 之后，若 plain 或 verify 离目标还有 >15%，先把一个 GDN 层做成 persistent 原型（counter 同步、跨算子预读权重） | 外推 ≥10% 才继续 | 文献结论不一：Hazy 在 H100 上 78%；MPK 1.0–1.7×；也有拆回多 kernel 反而快 5.7% 的反例。sm_89 没有 PDL/TMA，smem 只有 100 KB |
| **L4** | prefill（A 优先）：<br>• 稠密 int8 重排 tile（每个输出的 K 顺序不变即逐位）<br>• IQ 专家 mma 降低解码开销<br>• HC dz/mix 增加在途加载<br>• 注意力的 L2 tag<br>• GDN 的 conv/prep/norm 融合<br>• 追加长度路径 | 200K 冷启动 ≤11 s；追加吞吐由 L0a 定 | §2.4 |
| **L5** | 改数值的项（B）：<br>• decode GEMV 的激活改 int8（Q8_1 式）。整数累加精确，多行与单行自然逐位一致，verify 也能用 IMMA<br>• HC 流改 bf16<br>• 分块 GDN<br>• 稠密改 GGUF K-quant（C1，曾测 java 1.0202）<br>• 重测 HC Q8（之前只有 −1%，受并行度限制）<br>• 草稿长上下文 | 逐项 | 原质量门 + §4.3 质量子集；收益 ≥5% 才进生产 |

**L0 窗口 1 结果与 L1 顺序（v3.0.420，[结果](../../ledger/tools/q4/results/q4_l0_20261213/w1/README.md)）：**

- **测法：** 按评审意见，第一个窗口只测预热后的 verify。输入和宽度固定，并记录每档的专家数；字节数取自 ncu（不清缓存、不锁时钟、只采一趟）；耗时取自不挂 profiler 的运行。
- **下限：** 按实测字节算，200K 宽度 2/4/8 为 4.3/4.9/5.6 ms，8K 为 3.9/4.4/4.9 ms。原先写的 4.5–4.9 ms 对常见宽度成立，200K 宽度 8 改为 5.6 ms。实测是下限的 1.9–2.4 倍：每多一行，实测加 1.06 ms，字节只加 0.21 ms。
- **缺口（200K 宽度 8）：**
  - 专家 IQ kernel 2.8 ms（只到 40% 带宽，每个专家只读一次，慢在 fp32 反量化和每行各自计算）；
  - HC 1.8 ms（dz GEMV 只有 33 个 block）；
  - 稠密多行 Q8 1.3 ms；
  - 索引 top-k 等 1.3 ms（每层每次 53–61 µs，200K decode 也要付这一项）；
  - GDN 和 MoE 小 kernel 约 0.9 ms。
- **MOE_GROUP 对照：** 宽度 ≥2 时分组 kernel 每档都更快（k=8 快 1.24–1.27 ms），保持默认，L0e 结案。
- **L1 顺序：**
  1. 索引 top-k 多 block 并行（A 类）；
  2. HC 增加并行度（A 类，做不到就 A′）；
  3. 专家 IQ kernel（先做 A 类，每 warp 多行、提高在途读；再做 B 类 int8 激活加 dp4a）；
  4. 稠密多行 Q8（A 类）；
  5. 小 kernel 融合（A 类）。
- **草稿：** propose 每轮 1.6 ms，权重 0.545 GB（下限约 0.6 ms），列为 L1 之后的项。
- **窗口 2：** decode/append 的 ncu、nsys 分相时间、NInfer 对照、轮换地址的读带宽，与 L1 的第一次 A/B 合并成一个窗口。

**L1 窗口 2a 结果与新顺序（v3.0.421，[结果](../../ledger/tools/q4/results/q4_l1_20261213/w2a/README.md)）：**

- **专家 IQ kernel（A 类）：** 每 warp 2 或 4 行、x 在寄存器里跨行复用（`ASTRAL_Q4_IQ_MRX`），逐位一致。200K verify 宽度 1/4/8 由 6.41/10.27/14.59 降到 6.27/9.70/13.25 ms，plain 每步由 5.85 降到 5.68 ms。
- **索引分段 top-k：** 在 MRX 之上，200K 再降到 plain 5.48 ms、spec 872 ms（共 −7.5%）；8K 慢约 0.6%，改成按上下文长度启用。
- **候选：** E + IQ_MRX + TOPK_SEG，12 次运行的输出 token 完全相同。上生产前过 HTTP 门。
- **改判：**
  - HC 的 mix 多 token 版和 dz 的现成 shared kernel 都没有收益：HC 缺口在每 token 的串行归约，不在重复读权重，降为后排。
  - 稠密 Q8 的现有选择在 t≤4 基本最优，只有 t=2–4 改用单行 shared kernel 有约 0.1 ms。
- **新顺序：**
  1. 草稿 propose（每轮 1.56 ms，下限约 0.84 ms）：注意力每层 60 µs，改成按 KV 头共享读取；8 行 Q8 GEMV 和小 kernel 也要压缩。只影响接受率，不影响输出。
  2. 专家 int8 激活加 dp4a（B 类，需要质量门）。
  3. HC 和稠密 Q8 的 8 token 路径。

**v3.0.471：极限差距方案第 1 项完成：** fork `94d935e` 把 README、基准页和 fork CHANGELOG 里的 plain 数字更正为服务路径的 228–233 / 206 tok/s（效率 68–70% / 67%）。第 2 项（诊断轮）等用户决定。

**v3.0.472：极限差距方案第 2 项完成，门没有通过：** 服务路径 plain 复测为 8K / 32K / 128K 下限的 65–70%。同卡 NInfer BLOCKED（镜像里的 bench 无法给模型传 n-gram 表）。ncu 显示每步有 1.27 ms 低带宽 kernel，前三个合计 0.55 ms [推断]。第 3 项不开工，建议先用 ninfer-serve 补测。

**v3.0.473：同卡 NInfer 补测，门通过：** 用 ninfer-serve 在我们的卡上测得 plain 3.785 / 3.851 / 4.078 ms（8K / 32K / 128K），比服务路径快 12.3–13.3%。第 3 项可以开，等用户确认。

**v3.0.474：第 3 项第一步，暂停 launch 融合：** 按窗口 10 的实测（每个 kernel 边界不到 1 µs）重估，HC 链融合只能省约 4%。下一步先同卡对比 NInfer 的逐 kernel 时间线。

**v3.0.475：与 NInfer 差距的根因：** 约四成是 HC 的格式（BF16 对 Q8_0），约三分之一是 GDN、稠密投影等的 kernel 结构和效率，约五分之一是每步在图外的主机往返。方案依次为 S1 HC Q8_0 窄 kernel、S2 GDN conv 融合、S4 设备侧 token 闭环，S3 稠密投影放最后，预计 8K plain 到 3.9–4.0 ms [推断]。建议先在标准集上复核接受率（A0）。

**v3.0.476：A0 不成立：** 标准集上 HC_Q8 / PF_F16S 不改变接受率；HC_Q8 的通用 q8 路径让 verify 轮慢 1.5–2.1%、冷 prefill 慢约 10%。S1 要按 verify 宽度和 prefill 设计，以服务器 ms / 轮为门。

**v3.0.477：真实流量的主要差距在多行效率：** verify 宽度 4–8 时，固定字节的几类（稠密、HC 等）比 1 行多花 1.4–1.8 ms，宽度 8 的效率只有下限的 56%。下一步依次为 V1 稠密 q6 多行、V2 HC 多行、V3 专家 kernel，预计每轮约 −2 ms（约 20%）[推断]。

**v3.0.478：V1 GO（[回执](../../ledger/tools/q4/results/q4_v1_20261218/README.md)）：** 稠密六位 verify GEMV 对行块少的矩阵用 cp.async 4 段流水（fork `9f075d4`，`ASTRAL_Q4_Q6MMA_PIPE=1`，逐位相同）。标准集服务器门：输出全部相同，ms / 轮 −2.6%，冷 prefill 不变。共享专家与路由专家并行，原来就被盖住，所以收益只有估计的约 60%；V2 HC 多行和 V3 专家 kernel 都在关键路径上。部署等用户确认。

**v3.0.479：V1 已上线（[回执](../../ledger/tools/q4/results/q4_v1_deploy_20261219/README.md)）：** 生产 fork `9f075d4` + `ASTRAL_Q4_Q6MMA_PIPE=1`，真实客户端 HTTP 门通过，停机 45 s。

**v3.0.480：Qwen4 的 kernel 工作暂缓，重点转到 Glimmer 1.5（[方案](../glimmer/Muse_Glimmer_1.5_4090_接入与对比方案_20261219.md)）：** 剩余优化点（V2、V3、S4、V4、S2、S1、S0）记在[极限差距方案 §7](Qwen4_4090_极限差距复核与诊断方案_20261218.md#7-剩余优化点清单v30480-记录暂缓)。

**v3.0.485：工具调用解析失败交还客户端，已上线（[回执](../../ledger/tools/q4/results/q4_rawcall_deploy_20261220/README.md)）：** 生产 fork `11f28ca`（环境不变）。解析不了的工具调用带原文交给客户端，由模型重写，请求不再以 `invalid_tool_call` 失败；严格解析器不变。HTTP 门通过，停机 46 s。

**v3.0.487：V2 阶段 0 / 1，按停止规则结束（[回执](../../ledger/tools/q4/results/q4_v2_20261221/README.md)）：** HC 多行流水（`ASTRAL_Q4_HC_PIPE`，fork `6ad7388`，未推送）逐位一致，但按 pi 宽度加权，mix 每轮只省 0.033 ms，dz 分块反而每轮多花 0.050–0.073 ms，不到 0.1 ms 的停止线。生产不变。Pi xhigh 回放集（102 个请求，固定 seed 可复现）和预先登记的 server 门留给 V3 / S4。

**v3.0.488：V3 路由专家 kernel，按停止规则结束（[回执](../../ledger/tools/q4/results/q4_v3_20261221/README.md)）：** 紧凑排布的 dq4 逐位一致但更慢。原版 dq3 网格换 (L,R,P) 只有 iq3_s down 每次调用省 1.2–1.6 µs，按 pi 宽度加权，kernel 时间之和每轮最多省 0.066 ms，而且路由专家和共享专家并行，跨度只会更少。V2 和 V3 都不再继续；复盘文档顺序里下一项是 S4。

**v3.0.489：S4 第一步，测量每轮 host 往返，过线（[回执](../../ledger/tools/q4/results/q4_s4_20261221/README.md)）：** 往返集中在 verify 后的采样阶段（`cand_rows`），每轮 364.5 µs，其中 `sample_cand` kernel 占 138.9 µs。这个 kernel 每行只用一个 block，带 top_k 时 host 二分要重试，47.5% 的轮次 launch 3 次；每行候选还要单独拷一次。下一步做 S4-a：一次多 block 的 launch，在设备上求 top_k 阈值，一次拷回。预计每轮省 0.25–0.30 ms（3–4%），按预登记的 server 门验收。

**v3.0.490：S4-a 设备侧采样候选，Pi 回放门通过（[回执](../../ledger/tools/q4/results/q4_s4a_20261221/README.md)）：** fork `b0399f7`（`ASTRAL_Q4_SAMPLE_SEL=1`）在设备上求范围内个数和精确的第 k 大值，一次同步加两次拷贝取回候选。102 个请求逐位相同，每轮 7,989.8 → 7,824.6 µs（0.9793 [0.9779, 0.9808]）。549 条标准集输出和质量不变，think 0.9834，greedy 1.0001。剩余的部署步骤是推送 fork、换二进制、跑 HTTP 门。

**v3.0.491：S4-a 上线（[回执](../../ledger/tools/q4/results/q4_s4a_deploy_20261221/README.md)）：** fork `b0399f7` 推送到 main，生产换二进制并加 `ASTRAL_Q4_SAMPLE_SEL=1`。真实客户端 HTTP 门通过（11 步 rc 0，答案 7/7），停机 46 s。生产现在是 v3.0.485 + S4-a。

**v3.0.492：代码评审 P0 修复、P1 测量（[回执](../../ledger/tools/q4/results/q4_p0p1_20261222/README.md)）：** fork `main` 到 `0cbfa6a`，六项正确性问题已修，未部署。性能五项（每轮同步上传、Lookup 首轮建表、稀疏注意力 PV 的 bank conflict 和 scale、indexer 打分、8 行/block 的 Q6 GEMV）逐项实测，都没到开工条件，全部关闭。生产不变。

**v3.0.493：P0 修复上线（[回执](../../ledger/tools/q4/results/q4_p0_deploy_20261222/README.md)）：** 生产换成 fork `0cbfa6a`，环境不变。Pi 回放 102/102 相同，每轮耗时比 0.9981，真实客户端 HTTP 门通过；命中 `stop` 后的下一轮能复用前缀。生产现在是 v3.0.491 的配置加 P0 修复。

**v3.0.494：多会话同时 decode，方案和第 0 步（[方案](Qwen4_4090_多会话并发与统一KV调度方案_20261222.md)、[回执](../../ledger/tools/q4/results/q4_c0_20261222/README.md)）：** 先做统一 KV 池，再做轮流 decode，最后合批。实测 8 行以内跨会话合批几乎不加成本，9 行起跳到约 23 ms；推算 4 路合计 1.12–1.51 倍。生产不变。

**v3.0.495：多会话第 1 步，统一 KV 池（[回执](../../ledger/tools/q4/results/q4_kv1_20261222/README.md)）：** 输出与生产逐条相同（102/102、43/43），每轮耗时比 1.0007；显存内切换会话由 15–46 ms 降到 0.6–0.9 ms。门全过，未部署，生产不变。

**v3.0.496：统一 KV 池上线（[回执](../../ledger/tools/q4/results/q4_kv1_deploy_20261222/README.md)）：** 生产换成 fork `4457dbb` 并加 `ASTRAL_Q4_KVPOOL=5120`，停机 46 s，检查全过。生产现在是 v3.0.493 加统一 KV 池；下一步是 2–4 个会话轮流 decode。

**v3.0.497：多会话第 2 步，轮流 decode 与后台搬运（[回执](../../ledger/tools/q4/results/q4_kv2_20261222/README.md)）：** 最多 4 个会话同时输出，与单独跑逐位一致；主会话速度为单独跑的 63–65%，合计吞吐不变；搬运期间每轮耗时比 1.0244。门全过，未推送、未部署，生产不变。

**v3.0.498：多会话轮流 decode 上线（[回执](../../ledger/tools/q4/results/q4_kv2_deploy_20261222/README.md)）：** 生产换成 fork `2a2e331` 并加 `ASTRAL_Q4_SESSIONS=4`，停机 46 s，检查全过。下一步是合批。

**v3.0.499：合批、草稿微调与抽样草稿（[合批](../../ledger/tools/q4/results/q4_kv3_20261222/README.md)、[草稿](../../ledger/tools/q4/results/q4_draftft_20261222/README.md)）：** 12-22 真实会话 decode 每 token −17.7%，12-20 Pi 重放集 −3.6%（区间跨 0）；主会话旁有 1–3 个后台会话时速度为单独跑的 81–91%；质量集不变。门控通过，未推送、未部署，生产不变。

**v3.0.500：合批、抽样草稿与微调草稿上线（[回执](../../ledger/tools/q4/results/q4_kv3_deploy_20261223/README.md)）：** 生产换成 fork `a6c44d5`，加七个开关，换上微调草稿，停机 46 s；真实客户端并发 HTTP 门和上线检查全过。

**v3.0.502：合入 fork 的 22 个 PR（[回执](../../ledger/tools/q4/results/q4_prs_20261223/README.md)）：** fork `main` = `ef90d89`，输出与生产二进制逐位相同，每轮耗时比 0.9924。未部署，生产不变。

**v3.0.503：合入 PR 后的引擎上线（[回执](../../ledger/tools/q4/results/q4_prs_deploy_20261223/README.md)）：** 生产换成 fork `ef90d89`，环境不变，停机 45 s；真实客户端并发 HTTP 门和上线检查全过。

**v3.0.506：安全修复批次 1–3 上线（[回执](../../ledger/tools/q4/results/q4_secfix_20261224/README.md)）：** 生产换成 fork `3926366`，环境不变，停机 50 s；输出与旧二进制逐位相同，门控全过。

**v3.0.507：停产窗口优化（[回执](../../ledger/tools/q4/results/q4_next24_20261224/README.md)）：** fork `2e0310c` + 7 个开关 + 六位草稿 + 重训草稿 T3，每 token 耗时对生产 0.904（Pi 重放集）/ 0.911（最新两天会话），新会话首 token 277 → 78 ms，门控全过。整块校验草稿按停止线关闭。引擎已推送，未部署；生产停机，等用户通知。

**v3.0.508：上述候选上线，草稿改为定期重训（[回执](../../ledger/tools/q4/results/q4_n24_deploy_20261224/README.md)、[流程](../../ledger/tools/q4/retrain/README.md)）：** 生产 = fork `2e0310c` + 7 个开关 + 六位草稿 + 草稿 `d2f2892f`，检查全过。真实流量上的收益待测。

**v3.0.509：会话状态改用稳定句柄，加随机操作测试（[回执](../../ledger/tools/q4/results/q4_gov1_20261225/README.md)）：** 门控通过，fork `ed958d0`，未部署。输出逐位相同，速度不变。

**v3.0.510：生产配置收成带版本的预设（[回执](../../ledger/tools/q4/results/q4_gov2_20261225/README.md)）：** `--preset qwen4-rtx4090@1`，启动时统一检查。门控通过，fork `7249239`，未部署。

**v3.0.511：清理核变体、拆分大文件、安全批次 4 和 6（[回执](../../ledger/tools/q4/results/q4_gov3_20261225/README.md)）：** 门控通过，fork `c0ab882`，未部署。预设已在这一轮真正验证，更正了 v3.0.510 的说法。

**v3.0.512：部署 v3.0.509–511 的引擎治理版本（[回执](../../ledger/tools/q4/results/q4_gov_deploy_20261225/README.md)）：** 生产为 fork `c0ab882` 加预设 `qwen4-rtx4090@1`，中断 51 秒，检查全部通过。

**v3.0.513：安全扫描遗留 20 项处理完。** fork `535540a` 与生产 102 / 102 逐位相同，重放总时长慢约 0.09%，未部署。回执：[q4_sec_20261225](../../ledger/tools/q4/results/q4_sec_20261225/README.md)。

**v3.0.514：fork `535540a` 已部署。** 中断 51 秒，上线检查全部通过。回执：[q4_sec_deploy_20261225](../../ledger/tools/q4/results/q4_sec_deploy_20261225/README.md)。

**v3.0.517：最终配置的收尾测量。** 对 12-13 验收版，204,800 投机解码每 token 少 33.5%；对 NInfer，冷预填少用 13–17%，普通解码每 token 多用 12–14%。不带思考的评测集对 R0 触发告警（346 对 365 / 416，集中在近似名查表），正在归因。回执：[q4_final_20261225](../../ledger/tools/q4/results/q4_final_20261225/README.md)。

**v3.0.518：任务级测试体系和查错归因。** 部署版本 55 题各 5 遍，通过 249 / 275，每解决一题墙钟 86.7 秒、模型 28.7 秒；工具时间占大头，解码快 5% 只换来约 2% 的任务时间。固定轨迹回放的同版本自比为 0.998，能认出微调草稿的收益（原草稿多 5.7%）。不带思考时的近似名查错来自 IQ3_S 专家，与注意力 overlay 无关；开思考时没有看到损失。引擎 `52f00d6` 门控通过，未部署。回执：[q4_taskbench_20261225](../../ledger/tools/q4/results/q4_taskbench_20261225/README.md)、[q4_qattr_20261225](../../ledger/tools/q4/results/q4_qattr_20261225/README.md)。

**v3.0.519：fork `52f00d6` 已部署，生产恢复。** 聊天接口返回思考 token 数；上线检查全部通过。回执：[q4_usage_deploy_20261226](../../ledger/tools/q4/results/q4_usage_deploy_20261226/README.md)。

**v3.0.520：题集 v2 的候选题。** 17 道较难的日常任务编好并验证，还没有让模型跑。回执：[q4_taskbench_v2cand_20261226](../../ledger/tools/q4/results/q4_taskbench_v2cand_20261226/README.md)。

**v3.0.521：候选题审题。** 按公开基准的标准重查，判分漏掉 21 / 237 个错误解法，已修好，现为 246 / 246；参考解未发现答错。回执：[q4_taskbench_audit_20261226](../../ledger/tools/q4/results/q4_taskbench_audit_20261226/README.md)。

**v3.0.522 三项 P1 修复。** [事实] `a997255` 修正停放失败、恢复容量和 Responses 严格工具声明。相对 `52f00d6` 的固定 ABBA 模型时间比 0.9995（95% 区间 0.9987–1.0002），并发标准题两版各 361/416。对历史 v1，真实任务通过 157/165，每解模型时间增加 4.58%，墙钟增加 2.78%。[推断] 受控回放未见推理减速，真实任务耗时结论保留。生产仍为 `52f00d6`。见[故障回归与分层对照](../../ledger/tools/q4/results/q4_p1_20261226/README.md)。

**v3.0.523 P2、P3 修复与验收。** [事实] `ebb983a` 覆盖评审 R04–R19。相对 P1，固定 ABBA 模型时间比 0.9997（95% 区间 0.9994–1.0000），并发标准题 350/416 → 355/416。后加入交互首段 P95 从 469.567 降至 153.992 ms，发出后最长间隔从 12.099 增至 328.266 ms。真实任务 157/165 → 147/165，每解模型时间 30.030 → 29.753 秒。未通过尝试的 346 个完整请求在原种子下两版逐 token 一致，所选四题交错复测 7/16 → 10/16。[待验证] 真实任务通过率下降未获充分解释，维持生产 `52f00d6`。见[验证与回退](../../ledger/tools/q4/results/q4_p23_20261226/README.md)。

**v3.0.524：候选题外部审查与修正。** 更正 v3.0.521：6 题的参考解在边界输入上会出错，已修或在题面排除；审查方错误变体拦住 297 / 300，原有 246 / 246。回执：[q4_taskbench_extreview_20261227](../../ledger/tools/q4/results/q4_taskbench_extreview_20261227/README.md)。

**v3.0.525：接手核对与防错工具。** [事实] 157 → 147 的质量下降没有重现（203 对 206，相同种子 196 对 196）；约 328 ms 的停顿来自一块 4,096 行的预填，P1 同样存在。后续顺序：固定回放和题集 v2 → 每轮分项耗时、草稿被拒原因 → 近似名的专家尺度 → 预填切块。容量类改造等有真实并发再做。回执：[q4_takeover_20261228](../../ledger/tools/q4/results/q4_takeover_20261228/README.md)。

**v3.0.526：固定回放与五项短实验。** [事实] `37de801` 对生产的模型时间比 0.9916（0.9882–0.9945）；草稿拒绝 76.5% 是概率失配。[推断] 每轮没有单项能净省 0.10 ms，内核工作停。专家只调尺度、合并回读关闭，预填切块留在分支。剩余：题集 v2 与部署决定，C32 等权重。回执：[q4_plan1228_a_20261228](../../ledger/tools/q4/results/q4_plan1228_a_20261228/README.md)。

**v3.0.527：Inkling C32 整题对比，关闭。** [事实] 正常思考 48 题：两遍 0、两遍加 C32 7、原生三遍 48，三遍总用时最短。回执：[c32_whole_question_20261228](../../ledger/tools/q4/results/c32_whole_question_20261228/README.md)。

**v3.0.528：任务级测试 v2 冻结，`37de801` 通过部署前测试。** [事实] 55 题各 5 遍，生产 238/275、候选 235/275，差别在波动内；固定回放 0.9916；真实客户端门控通过。部署待用户决定。回执：[q4_taskbench_v2_20261228](../../ledger/tools/q4/results/q4_taskbench_v2_20261228/README.md)。

**v3.0.529：fork `37de801` 已部署到生产。** [事实] 中断 32 秒，没有回滚，上线检查通过。回执：[q4_main37_deploy_20261229](../../ledger/tools/q4/results/q4_main37_deploy_20261229/README.md)。

**v3.0.530：近似名题组，关闭。** [事实] 不思考时专家量化使“原表与换名表都对”的比例低 17.5 个点 [−29.2, −6.7]；开思考后只低 1.2 个点 [−8.8, +5.0]。不做专家字节重新分配，精确查找相似名字时开启思考。回执：[q4_near_names_20261229](../../ledger/tools/q4/results/q4_near_names_20261229/README.md)。

**v3.0.531：解码内核与预填裁剪通过门控，引擎主线 `3f492902`，未部署。** [事实] 每轮 7.274 → 7.154 ms，200K 冷预填 −1.9%，固定回放模型时间比 0.9807 [0.9772, 0.9837]，输出不变。更正：v3.0.530 的关闭只覆盖 `high` 思考档，最常用的 `low` 档待补测。回执：[q4_kernels_prefill_20261229](../../ledger/tools/q4/results/q4_kernels_prefill_20261229/README.md)；六份新调研的取舍见 [1229 核查结论](../research/1229/README.md)。

**v3.0.532：后续工作改按[解码与引擎后续方案](Qwen4_4090_解码与引擎后续方案_20261229.md)执行。** 先做草稿接受率，再累加小内核，同时治理代码；KV、多会话和预填只列重开条件。

**v3.0.533：2–3 路长上下文并发提到第一位。** 用户决定把 Codex 多子代理的工作交给 Qwen4；目标、容量测算和步骤见[后续方案](Qwen4_4090_解码与引擎后续方案_20261229.md) M 节。

**v3.0.534：近名题组 `low` 档补测后维持关闭，草稿重训流程在 GPU 上跑通。** 回执：[q4_near_low_retrain_20261229](../../ledger/tools/q4/results/q4_near_low_retrain_20261229/README.md)。

**v3.0.535：Inkling 的 Thinkingless 改权重通过确认集，进入工具任务。** 不影响 Qwen4 主线和生产。回执：[inkling_thinkingless_20261229](../../ledger/tools/q4/results/inkling_thinkingless_20261229/README.md)。

**v3.0.536：长上下文并发基线完成，草稿重训空间约 1.4%。** 3 × 129K 首字 P90 2.25–3.0 秒，不达标，下一步把索引键改存 f16，让三路都留在显存。回执：[q4_conc_base_20261229](../../ledger/tools/q4/results/q4_conc_base_20261229/README.md)、[q4_draft_hc_20261229](../../ledger/tools/q4/results/q4_draft_hc_20261229/README.md)。

**v3.0.537：更正停顿结论。** 几个长会话同时冷启动时，先出首字的会停 4–19 秒，原因是调度，修复待 GPU 实测。回执：[q4_conc_allreq_20261229](../../ledger/tools/q4/results/q4_conc_allreq_20261229/README.md)。

**v3.0.538：引擎 18 个 PR 处理完，`main` = `10af49c0`；HC 12 位打包每轮省约 2.6%，但不逐位相同，另立一项。** 回执：[q4_prs_20261229](../../ledger/tools/q4/results/q4_prs_20261229/README.md)、[q4_hc_pack_20261229](../../ledger/tools/q4/results/q4_hc_pack_20261229/README.md)。

**v3.0.539：部署候选 `7d78640`（预设 `@3`）规则全部满足，三路约 13 万 token 达标，等用户决定部署。** 回执：[q4_cand3_20261229](../../ledger/tools/q4/results/q4_cand3_20261229/README.md)。

**v3.0.540：引擎主线 `f2c4427d`（代码清理，逐位相同）；HC 12 位打包和注意力小内核合并都没过门槛，解码内核收尾。** 回执：[q4_clean_hcpack_20261229](../../ledger/tools/q4/results/q4_clean_hcpack_20261229/README.md)。

**v3.0.541：生产文件换成 `7d78640`（预设 `@3`），服务保持停止；HC 12 位打包按新规则重测。** 回执：[q4_cand3_deploy_20261230](../../ledger/tools/q4/results/q4_cand3_deploy_20261230/README.md)。

**v3.0.542：1230 三份外部调研核查完，方案不变；KVarN 低位 KV 只在真实流量放不下、无损办法不够时才做。** 核查结论：[1230](../research/1230/README.md)。

**v3.0.566：NemoChonk 改为自研主线，其他引擎只作对照。** 方案：[NemoChonk v3.1](../research/2027/0102/NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)。

**v3.0.565：11 份新探索核查完，Qwen4 没有值得单独立项的；后续重点转到 NemoChonk-95B。** 结论：[2027/0102](../research/2027/0102/README.md)。

**v3.0.564：逐层挑更小的专家文件不成立，关闭；提高专家质量仍只有 Z10 一种。** 回执：[q4_kaggle_mix_20270101](../../ledger/tools/q4/results/q4_kaggle_mix_20270101/README.md)。

**v3.0.567：15 个引擎 PR 处理完，整体收 5 个、部分收 2 个，不部署；速度不变。** 回执：[q4_prs_20270102](../../ledger/tools/q4/results/q4_prs_20270102/README.md)。

**v3.0.563：18 个引擎 PR 处理完，合入 5 个，不部署；Q4_K 专家的两个提速改动实测不达标。** 回执：[q4_prs_20270101](../../ledger/tools/q4/results/q4_prs_20270101/README.md)。

**v3.0.562：Z10 在真实任务上 +3.1 点但证据不够，现用专家继续做默认；下一步逐层找更小的专家文件。** 回执：[q4_mx_tasks_20270101](../../ledger/tools/q4/results/q4_mx_tasks_20270101/README.md)。

**v3.0.561：低位 V 缓存的模拟不达标，关闭；省显存只走无损办法。** 回执：[q4_kv_vsim_20261231](../../ledger/tools/q4/results/q4_kv_vsim_20261231/README.md)。

**v3.0.560：Z10 在近似名题组上证实提高（不思考 +17.0 点），真实任务未判定；17 个引擎 PR 处理完，不部署。** 回执：[q4_mx_near_20261231](../../ledger/tools/q4/results/q4_mx_near_20261231/README.md)、[q4_prs_20261231](../../ledger/tools/q4/results/q4_prs_20261231/README.md)。

**v3.0.559：Z10 质量提高多少、值不值得换，判定规则已写定，结果 NOT_RUN。** 回执：[q4_mx_quality_plan_20261231](../../ledger/tools/q4/results/q4_mx_quality_plan_20261231/README.md)。

**v3.0.558：QX5 选中 Z10（v3.5 专家，30–34 层留用现在的），IQ4_XS 和 Q4_K 内核都过了 GPU 自检，MX 进行中。** 回执：[q4_q4k_kernels_20261231](../../ledger/tools/q4/results/q4_q4k_kernels_20261231/README.md)。

**v3.0.557：六份外部调研核查完，队列顺序不变；换 v3.5 专家后，两路长会话指各约 13 万 token。** 结论：[1231 核查](../research/1231/README.md)。

**v3.0.556：用 NVFP4 顶替的组合不达标，改写 IQ4_XS 内核，直接测 v3.5 的专家；QX5 决定要不要写 Q4_K 内核。** 回执：[q4_iq4_kernels_20261231](../../ledger/tools/q4/results/q4_iq4_kernels_20261231/README.md)。

**v3.0.555：用户接受只保证两路长会话，换取 v3.5 水平的专家；QX4 加入两个不写新内核的组合，选中的进引擎跑真实任务。** 回执：[q4_expert_mix2_20261231](../../ledger/tools/q4/results/q4_expert_mix2_20261231/README.md)。

**v3.0.554：生产文件换成 `92f063c` 和修好的网关，预设 `@3` 不变，服务保持停止。** 回执：[q4_tn_deploy_20261231](../../ledger/tools/q4/results/q4_tn_deploy_20261231/README.md)。

**v3.0.553：QX3 只换专家，v3.5 用 2.23 GiB 追回 NVFP4 的全部 KL 改善，部分层用 0.94 GiB 追回一半；下一步 QX4 测不写新内核的组合。** 回执：[q4_expert_mix_20261231](../../ledger/tools/q4/results/q4_expert_mix_20261231/README.md)。

**v3.0.552：v3.5 UD-IQ3_S 的平均 KL 是现用文件的 0.635 倍，过线；QX3 把专家单独拆出来，按显存比较，进行中。** 回执：[q4_file_kl_20261230](../../ledger/tools/q4/results/q4_file_kl_20261230/README.md)。

**v3.0.551：M4c 服务侧全过，但任务只有 8 / 12 轮通过，按规则不过，生产文件未更新。** 回执：[q4_codex_client3_20261230](../../ledger/tools/q4/results/q4_codex_client3_20261230/README.md)。

**v3.0.550：工具名补全通过验证，引擎进 fork main，M4c 重跑中；12 位 HC 打包重测不过，永久关闭。** 回执：[q4_tool_names_20261230](../../ledger/tools/q4/results/q4_tool_names_20261230/README.md)、[q4_hc_pack_retest_20261230](../../ledger/tools/q4/results/q4_hc_pack_retest_20261230/README.md)。

**v3.0.549：QX1 有余量，NVFP4 专家的真实任务通过率高 5.6 个点；下一步 QX2-K 比较三个 3 位文件。两份新 KV 文档不改变计划。** 回执：[q4_quant_headroom_20261230](../../ledger/tools/q4/results/q4_quant_headroom_20261230/README.md)、[1230 核查结论](../research/1230/README.md)。

**v3.0.548：M4b 不通过（模型写错工具名，引擎修复待验证）；Inkling 的多行专家内核与权重布局都没有可用收益，第 3 步关闭。** 回执：[q4_codex_client2_20261230](../../ledger/tools/q4/results/q4_codex_client2_20261230/README.md)、[inkling_expert_launch_20261230](../../ledger/tools/q4/results/inkling_expert_launch_20261230/README.md)。

**v3.0.547：Inkling 前缀复用通过 GPU 验证，已进 fork main；Qwen4 队列继续，QX1 加跑 2 遍。** 回执：[inkling_prefix_20261230](../../ledger/tools/q4/results/inkling_prefix_20261230/README.md)。

**v3.0.546：Qwen4 跑完现有队列（QX1、新引擎自检、M4b、B2r）后不再立新的提速项目，只做定期重训和缺陷修复；探索转到 Inkling，先做前缀复用。** 回执：[inkling_turn_20261230](../../ledger/tools/q4/results/inkling_turn_20261230/README.md)。

**v3.0.545：M4 每轮三个不同会话同时在途，已按会话 ID 核对；原统计只数请求，M4b 改用新脚本判定。** 回执：[q4_codex_threads_20261230](../../ledger/tools/q4/results/q4_codex_threads_20261230/README.md)。

**v3.0.544：真实 Codex 客户端实测，6 轮任务全对，但工具参数错 1 次、网关检查 1 项没过，按规则不通过；已修，重跑排队中。** 回执：[q4_codex_client_20261230](../../ledger/tools/q4/results/q4_codex_client_20261230/README.md)。

**v3.0.470：极限差距复核与诊断方案（[方案](Qwen4_4090_极限差距复核与诊断方案_20261218.md)、[回执](../../ledger/tools/q4/results/q4_limit_gap_20261218/README.md)）：**
- **锚点更正**：本方案 §2 的每步 3.23 GB 早于 hybrid head 和六位稠密。按当前格式重跑后，每步权重为 2.666 GB，下限 8K 2.985 ms、204,800 3.251 ms。服务路径 plain 为 4.29–4.39 / 4.85 ms，带宽效率 67–70%。窗口 63 的 4.95 / 5.42 ms 含工具开销。
- **外部对照**：NInfer 系在相近字节上自报约 80%，Seppia 的 prefill 自报是我们的 1.4 倍。没有到硬件极限，差距在 kernel 效率。
- **真实流量**：decode 占 GPU 时间 91–92%，接受率一侧已基本做完。
- **下一步**：先更正已发布的 plain 数字，再做诊断轮（同卡 NInfer、DRAM 时间线），按门决定 HC 链路融合。

**v3.0.466：fork 合并到 main（PR #4，`cb90d319`，[回执](../../ledger/tools/q4/results/q4_fork_main_20261218/README.md)）：** q4-m0 以 merge commit 合入 main，带上 Inkling 的 K22-A3，无冲突，CI 和 4090 GPU 构建通过，生产不变。其余 57 个分支已删除，有独有提交的 31 个留 `archive/` 标签。以后只在 main 上开发。

**v3.0.465：服务端思考预算上线（fork cc8ebbd，[结果](../../ledger/tools/q4/results/q4_tb_20261218/README.md)）：**
- **做法**：
  - 请求可带 `thinking_token_budget`（pi / vLLM 的名字）或 `thinking_budget`；不带时用 `ASTRAL_Q4_THINKING_BUDGET`（生产 16,384）。
  - 思考段的 token 用完预算后，发出 Qwen 的收尾文本（"Considering the limited time by the user, ..."，约 25 个 token），接在后面一次 prefill 算完，然后正常回答。
  - 只在思考开着时生效；投机轮在预算处截断，与 stop 同样处理。
- **门**：
  - [事实] 不带预算与现部署二进制逐位相同。带预算时截断前的输出与不带预算相同，之后是同一段收尾文本，四种解码模式都一样。
  - [事实] 真实 pi + Codex 的 HTTP 门：预算 128 下触发 10 次强制收尾，chat 和 Responses 都有，全部正常结束，所有检查通过。
- **生产**：[事实] 已上线，经 nginx 验证。[推断] 生产里很少触发（采样下最长思考 9,202，生产最长 5,679），作用是兜底防止绕圈写到 `max_tokens`。
- **调研采纳的三项（默认采样、跨请求草稿缓存评估、思考预算）全部完成。**

**v3.0.464：外部材料调研后的两项：chat 默认采样上线（fork 549a92a），跨请求草稿缓存离线评估后不做（[结果](../../ledger/tools/q4/results/q4_ds_20261218/README.md)）：**
- **调研**：looping 博客、qwen4-agentic-playbook、BigRabbit（arXiv 2612.22935）。
  - 循环：外部对照同样没有收益，与 v3.0.451 停掉 v2.2 一致。
  - 合批：我们实测几乎没有并发，维持推迟。
  - 采纳三项：默认采样、跨请求草稿缓存（先离线评估）、服务端思考预算（兜底）。
- **默认采样**：`ASTRAL_Q4_DEFAULT_SAMPLING=1`。chat 请求缺失的 temperature / top_p / top_k 填 1.0 / 0.95 / 20，与 Responses 一致；显式 `temperature: 0` 仍是贪心，`/v1/completions` 仍默认贪心。
  - [事实] GPU 门：开关关闭时与现部署二进制 5/5 逐位相同；不带字段与显式发送 5/5 逐位相同；`temperature: 0` 与贪心相同。
  - [事实] HTTP 门（pi 不发采样字段）全过，30 个 chat 请求全部按采样解码。
  - [事实] 已上线，经 nginx 验证通过。
- **跨请求草稿缓存**（qwengine 式环形缓存，65,536 个输出 token，窗口 8 / 4），在 5 组实验室 pi 运行上回放：
  - [事实] 真实范围（同会话、或不同任务）墙钟只多 0.1–1.0%；只有把重放的同一批题目也算进去，才到 +1.3–4.2%。
  - 没过墙钟 +4% 的门槛，结案。
- **下一步**：服务端思考预算。

**v3.0.463：Q4-26 共享前缀池完成并上线（fork 42ae1d4，[结果](../../ledger/tools/q4/results/q4_pool_20261217/README.md)）：**
- **上线**：生产 run.sh 加 `ASTRAL_Q4_PREFIX_POOL=12`，有备份和回滚命令。[事实] 经 nginx 验证 Chat、Responses、codex exec 都正常；生产日志里 Codex 首请求已存池。
- **做法**：
  - 渲染 prompt 时给出两个锚点：工具定义那一轮之后；开头的 system / developer 消息之后。
  - 第一次算到锚点时把状态拷进主机层的共享池（最多 12 项，最久未用先走）。之后的新会话从最长的共享前缀恢复，接着算。
  - 未命中也在锚点切开 prefill，命中与未命中跑同样的 launch。
- **门**：全部通过。
  - [事实] 从池起步与未命中的答案逐位相同（7/7，两种顺序）；顺序回归 11/11。
  - [事实] 同设置新会话首字 0.92 → 0.17 s；13.9 万 token 的工具定义 11.25 → 0.49 s。每个客户端设置第一次出现多约 0.13–0.19 s。
  - [事实] 真实 pi + Codex 的 HTTP 门两次开池、一次不开池对照都通过。p3 判分修正：期望行号里有两行是注释，改为只认代码里的 6 处 raise。
- **限制**：Codex 的工作目录在第一条 user 消息里，不在锚点内；HTTP 门里不同目录的 Codex 新线程只共享工具段（约 4K token），首字 908 → 690 ms。
- **多会话方案三步（Q4-24..26）全部完成。**

**v3.0.462：Q4-25 调度与让出完成并上线（fork 76e66c6，[结果](../../ledger/tools/q4/results/q4_sched_20261217/README.md)）：**
- **上线**：生产 run.sh 加 `ASTRAL_SCHED=1`，有备份和回滚命令。[事实] 经 nginx 验证 Chat、Responses、codex exec 都正常。
- **做法**：
  - 排队：先比档，档由请求头决定，后台等满 60 s 升档。同档等满 30 s 的先跑，否则按"没命中的 prompt token − 4096 × 已等秒数"排。
  - 让出：prefill 每个 launch 前检查一次。有更高档、或同档成本不到自己剩余量 1/4 的请求在等，就让出，最多 2 次。已算的部分照常停放，作业回到队首接着算。
- **门**：全部通过。
  - [事实] 60K 的 prefill 进行中，交互请求首字只比空闲时多 0.05–0.07 s；不开调度时多 3.2–3.4 s。
  - [事实] 让出后续算的输出与独跑逐位相同（6/6 × 2）；顺序回归 11/11。
  - [事实] 真实 pi + Codex 的 HTTP 门：原 7 项、Codex 子代理和 review 全过。Codex 子代理 header 实测为 `collab_spawn`，review 为 `review`。
- **没做**：decode 不让出；工具等待保留和 L2 预取推迟，因为续写首字已在 77–128 ms。
- **下一步**：Q4-26 共享前缀（v3.0.463 完成）。

**v3.0.461：Q4-24 分层停放完成并上线（fork 5741f72，[结果](../../ledger/tools/q4/results/q4_hp_20261217/README.md)）：**
- **上线**：生产 run.sh 加 `ASTRAL_Q4_HOST_PARK=30720 ASTRAL_Q4_DROP_LOAD_CACHE=1`，有备份和回滚命令。[事实] 经 nginx 验证 Chat、Responses、codex exec 都正常。
- **根因**：主机层的块原来用 `cuMemAllocHost` 申请。
  - [事实] 每块持有驱动锁 78–86 ms，同时进行的 CUDA 调用和 mmap 都被卡住，这就是 G2 主会话那 78 ms。
  - [事实] 用它占到 17 GiB 时，即使 MemFree 一直在 20 GB 以上，表的页缓存仍被回收 5 GiB。
  - 改为 mmap + 触页 + `cuMemHostRegister` 后：注册每块 9–13 ms，别的线程的 CUDA 调用最长 0.66 ms，表驻留不变。
- **其余两项**：
  - 扩张只看 MemFree，下限 4 GiB；
  - 加载后丢掉只在加载时用的页缓存，生产启动后 MemFree 从 16.4 GB 升到 33.2 GB。
- **门**：全部通过。
  - G1 11/11 ×2；
  - G2 主会话首字 p95 99 ms（对照 89 ms），子代理再次进入 1,595 → 135 ms；
  - G3 差 < 0.3%；
  - HP-P 同文本对照：prefill 和 decode 与对照相同，表驻留不降；
  - 真实 pi + Codex 的 HTTP 门 7/7，续写首字 77–128 ms。
- **下一步**：Q4-25 调度。先做 CPU 模拟（含持续前台流量下的跨档等待上限），再上 GPU。

**v3.0.460：核实 GPT 第二轮反馈，补进多会话方案；Q4-24 跑了三轮 GPU 门（[方案](Qwen4_多会话KV分层与调度方案_20261217.md)，[结果](../../ledger/tools/q4/results/q4_hp_20261217/README.md)）：**
- **采纳第 1 条**：把主机停放对 PLE 的影响加进验收，并且实测属实。
  - [事实] embedding 和 PLE 表共 20.02 GiB，靠页缓存逐行 pread。
  - [事实] 主机层占到 17 GiB 时：
    - 页缓存驻留 21.98 → 14.92 GiB；
    - 新文本 prefill +19.5%，decode −15%；
    - 每请求读盘 155–178 MiB。
  - 改法：主机层只用空闲内存；加载后丢掉只在加载时用的文件页缓存；压力项 HP-P 列为必测项。
- **§2 与 §4 的冲突**：冻结为默认惰性（降级时才拷），预写改为开关。
  - [事实] 同二进制对照，主会话首字 p50 / p95：主机层关 87 / 90 ms，惰性 87 / 156 ms，预写 199 / 342 ms。
- **Q4-24 现状**：
  - G1 逐位相同，三轮都过；G3 单会话与 0e7e070 的差在 0.3% 以内；30 GiB 锁页实测通过。
  - G2：子代理再次进入的首字 1,595 → 135 ms；冷算只剩首次请求。
  - 剩下两项：惰性组的 71 ms 扩块卡顿，以及 HP-P。
- **第 2 条（末块 final_hc）**：上限约 1.5 ms / 请求，只记回执。
- **第 3 条（GDN C32）**：留作 Limit Plan 的条件项。冷 200K 时递推占 GPU busy 7.40%；要省 3%，替代路径每次需低于约 463 µs。

**v3.0.459：多会话方案补充两条验收，调整写回方式（[方案](Qwen4_多会话KV分层与调度方案_20261217.md)）：**
- **来源**：用户转来 GPT 的两条建议，核查后都采纳，顺序不变。
- **Q4-24 写回**：写回源从"每轮追加活动会话的新增 KV"改为"整份写回显存里的停放副本"。停放副本不会再变，没有和计算的竞争，回退时也不用截断；代价是主会话每次重新停放都要在后台整份写回一次（20 万约 0.3 s 拷贝时间）。
- **Q4-24 验收**：主机副本只有在拷贝完成、且版本号与会话一致时才能用来恢复。CPU 测试故意让旧版本的写回在会话分叉之后才完成，确认它不会被采用。G1 增加"从 L2 恢复后再回退"一项。
- **Q4-25 验收**：加跨档等待上限，后台请求等满 60 s 升到交互档。先用 CPU 模拟持续前台流量，确认每个子代理都能开始执行，再在 GPU 上测前台首字 P95。

**v3.0.458：多会话方案定稿，写成文档（[方案](Qwen4_多会话KV分层与调度方案_20261217.md)），只做了调研，代码未改：**
- **用户决定**：主机内存上限 30 GiB，按需占用；顺序 Q4-24 分层停放 → Q4-25 调度与让出 → Q4-26 共享前缀；batching 和 NVMe 层暂不做。
- **主机层**：[事实] 现有 Q4-21 的 checkpoint 块是启动时预留的，约 2.9 GB。新层不预留：会话降级时才按 256 MiB 一块申请 pinned 内存，空块闲置 10 分钟归还，MemAvailable 低于 8 GiB 停止扩张。[事实] 服务的 LimitMEMLOCK 是 8 MiB，但驱动的 pinned 分配不受它限制。
- **主会话识别**：不依赖标识。会话身份靠前缀匹配；优先级依次取显式头 `x-astral-priority`、客户端提示、成本加等待加权。
  - [事实] Codex 0.178.0-alpha.5 的子代理带 `x-openai-subagent`（`collab_spawn` 等），body 带 `prompt_cache_key` 和 `client_metadata`。
  - [事实] pi 默认不发任何会话标识，改 compat 配置或给子代理单独配一个带 header 的 provider 才能区分。
  - [事实] 我们的 HTTP 解析目前不保留这些 header，Q4-25 要加白名单。
- **下一步**：Q4-24 先写 CPU 单测，再做实现；GPU 门要停生产，届时先通知用户。

**v3.0.457：A1 通过，生产已恢复（0e7e070 + Responses），经 nginx 验证两套接口共存（[结果](../../ledger/tools/q4/results/q4_rs_20261216/README.md)）：**
- **A1**：[事实] 用户确认 Mac 上的 Codex App 接入成功。实验室服务改为监听局域网地址，Mac 直连，不需要隧道。
- **App 的 prompt 体积**：[事实] 用户只发"你好"，首个请求就有 138,669 token（冷 prefill 10.8 s），CLI 只有 8,413；App 显示的用量与服务端日志一致。[推断] 主要是插件 / MCP / Apps 的工具定义。用户已在 App 侧调整，组成没有拆。
- **恢复生产**：[事实] 用户 12-17 同意。停掉实验室服务后启动生产，45 s 就绪，驱动检查前后一致。
- **nginx 验证**：[事实] 不带 key 返回 401；catalog、Chat Completions 流式（pi）、Responses 流式、codex exec 工具调用全部通过。nginx 配置不需要改。
- **下一步**：观察 pi 与 Codex 混用时的排队和前缀复用；view_image 的处理待定。

**v3.0.456：Codex App 接入，原生 `/v1/responses` 实现并自测通过，已部署文件；工具参数边界补丁一并完成（[结果](../../ledger/tools/q4/results/q4_rs_20261216/README.md)）：**
- **实现**：[事实] fork 0e7e070（已推送）由 `ASTRAL_RESPONSES=1` 开启 `POST /v1/responses`（无状态子集），由 `ASTRAL_CODEX_CATALOG` 开启 `GET /v1/codex/models`，默认都关闭，引擎不变。
  - input 先转成 Chat 的 messages，走同一个模板（两条路径的 prompt 逐 token 相同）；
  - reasoning 原文回放；namespace 映射为 `<ns>__<name>`；
  - 工具调用整批解析通过后才发出；
  - 有状态的字段明确返回 400；
  - 默认采样 1.0 / 0.95 / 20，默认输出上限 32,768。
- **parse_call**：[事实] 闭合标签之后必须是正文结尾或下一个已声明键的块，否则整个调用无效（不再截断或注入参数）。真实流量 2,983 个调用，新旧解析结果全部相同。
- **自测**：[事实] 单测 53/53，fmt / clippy 与基线相同。Codex 0.178.0-alpha.5 的 exec 跑以下场景，全部通过：
  - A2：读文件后追问；
  - A3：修 bug，隐藏测试 7/7；
  - A4：取消、输出上限、拒绝、70 个请求同时到达（5 个 503 `server_is_overloaded`）；
  - A5：179,759 token 冷 prefill 13.9 s，自动压缩后仍答对。
  - 会话内续写复用 97.6–99.9%。
- **限制**：
  - [事实] Codex 的压缩请求不带 tools，从第 0 个 token 起就不同，冷 prefill（17.6 万 token 用 13.7 s）。约每 17 万 token 才发生一次。
  - [推断] `view_image` 的工具输出带图片时会返回 400，实测中没有出现。
- **部署**：[事实] 生产文件为 0e7e070 加两个环境变量，备份齐全可回滚，生产停机。nginx 的 `/v1/` 已经覆盖这两个路由。
- **下一步**：用户在 Mac 上通过 SSH 隧道连实验室 18344 端口做 A1。之后再决定 view_image 的处理，以及何时恢复生产。

**v3.0.455：A 生效；P0 lookup 原型 decode 稳定 +7–8%，第二档墙钟 +3.8–3.9%，落在门槛边缘，已部署文件；核查 GPT 的 Nefon 对照文档（[结果](../../ledger/tools/q4/results/q4_p0_20261216/README.md)、[Nefon 核查](../../ledger/tools/q4/results/q4_p0_20261216/nefon_review.md)）：**
- **A**：[事实] 生产用的 pi（`~/pi/agent-dir`）在 high / xhigh / off 三档都发送 temperature 1、top_p 0.95、top_k 20，抓包验证；有备份，可撤回。
- **P0**：
  - [事实] fork 009a130 新增 `ASTRAL_Q4_LOOKUP=<n>`，默认关闭。在 anchor 处取最后 n 个 token 此前最近一次出现之后的最多 7 个 token，替代 DFlash2 的提案；采样轮保持目标分布。fmt / clippy / 12 个单测全部通过。
  - [事实] 离线扫参：最短提案长度对结果没有影响；按匹配长度收窄宽度的策略都不如"命中就给满 7 个"。取 n = 8。
  - [事实] 同一二进制只切换开关，三组 A/B（greedy 第二档 ×3、采样两档 ×3、采样第二档 ×5 先开后关）：
    - 第二档 decode 每 token +8.3% / +7.1% / +7.3%；
    - 墙钟按等量输出折算 +4.8% / +3.1% / +3.8%，合计 +3.8%（原始值 +3.9%）；
    - 0 失败，检查全部通过，首 token 时间不变；
    - 128K 及以上只有 +0.2–1.8%，16–128K 为 +13–55%。
  - [推断] 墙钟落在预设门槛（≥ +4%）边缘，差距在噪声范围内。decode 提速稳健，副作用为零，所以按授权部署，生产保持停机。
  - [事实] 部署与冒烟：生产文件为 009a130 加 `ASTRAL_Q4_LOOKUP=8`；用部署后的文件在实验室端口冒烟通过。回滚：`cp bin/astral.4fdf4bf0 bin/astral; cp run.sh.pre-p0-20261216 run.sh; cp IDENTITY.json.pre-p0-20261216 IDENTITY.json`。
- **GPT 12-16 Nefon 对照文档**：
  - [事实] 工具参数正文截断属实：Python 逐行移植复现，8 例中 4 例被静默改写。发布方的 `qwen4_detector.py` 也是"取第一个闭合标签"，所以是格式层面的歧义，不是 Astral 的回归。生产与实验室共 1,774 个工具调用中出现 0 次。
  - 外部 15 条声明：9 条成立，5 条需要更正，1 条只能部分核实。我方数字全部复算成立。PHOTON 的 0.71% 上界只对应 16,384 门槛；按代码默认的 8192 门槛，上界为 6.3%。
- **下一步（建议）**：
  - 工具参数边界补丁（CPU-only，排在 P0 之后）：歧义时拒绝，未声明的键使调用无效；
  - 恢复生产仍由用户决定，恢复时照常运行 prod_check。

**v3.0.454：pi 验收采集给 P0 / P1 / P2 排序（[结果](../../ledger/tools/q4/results/q4_pa_20261216/README.md)、[greedy 对采样](../../ledger/tools/q4/results/q4_pa_20261216/compare_r2_r3.txt)）：**
- **采集方式**：
  - 实验室日志开关 `ASTRAL_REQUEST_LOG_ROUNDS=1` 在 fork e9619d0，默认关闭，生产不开。
  - 实验室服务开在 18344 端口，生产保持停机。
  - pi 1.10.0 由脚本驱动，用公开夹具（CPython 标准库）跑三轮：r1 和 r2 走 greedy（pi 默认），r3 用发布方推荐的采样。共 1,325 个请求、91 个任务。
  - 第二档实测最长 prompt 为 156.8K。
- **排序**：
  1. [事实] **P1 的根因是 pi 默认 greedy**：greedy 下 52 个任务失败 2 个（一个工具调用绕圈 742 次，505.8 s；一个思考写满 32,768），占 r2 wall 的 62%。采样下 39 个任务 0 失败。[推断] 失败数太少，不具统计显著性，但与模型卡"思考模式用采样"的建议一致。采样的代价是单 token decode 慢 11–15%。
  2. P0 lookup（cap 7，G 8）：按实测轮次回放，引擎 decode 提速 +6.5–6.6%（偏乐观的上限）；第二档 +9–11%，≥ 128K 只有 +3–5%。折算到 wall 约 +5%。
  3. P2：重算只占服务端计算 token 的 3.1–3.2%，其余都是新内容，所以关闭。prefill 吞吐约 1.2 万 token/s。
  - 附：xhigh 的 wall 是 high 的 2.1–2.3 倍，两档检查全部通过。
- **下一步（建议，待用户决定）**：
  - 先在 pi 的 models.json 里加发布方推荐的 `samplingParams`，只改客户端；
  - 服务端在没有 temperature 时是否改为采样，会改变所有客户端的 API 行为，交给用户决定；
  - P0 做主机侧原型，门槛是同一套 pi 任务第二档 wall ≥ +4%。

**v3.0.453：更正 v3.0.452 的两处问题，核实 GPT 的复核文档，下一步做 pi 验收采集（[核实](../../ledger/tools/q4/results/q4_pa_20261216/memo_review.md)、[LP-5b 更正](../../ledger/tools/q4/results/q4_l1_20261213/lp5b/README.md)）：**
- **更正**：
  - [事实] 当前 API session 一轮最多 verify 8 行（草稿块加 anchor），v3.0.452 用的 cap 8 / 16 做不到。按 cap 7 重算：
    - 旧轨迹：根部替换 n ≥ 4 / 8 / 16 为 +9.86% / +2.49% / −0.30%，一致才延长 +3.88%，与 GPT 的独立复算一致；
    - 真实流量（窗口 59 的成本表）：n ≥ 16 为 +0.6% 到 +1.1%，n ≥ 8 为 +4.4% 到 +6.0%。
    - 结论不变，LP-5 保持 DEFERRED。
  - [事实] 窗口 63 的 0.64 ms 来自 qwen4-prof 的主机端 argmax（每个 token 读回整张 logits）。GPU argmax 路径的非 kernel 时间只有 0.06–0.08 ms。
  - 68.9% / 90.2% 有回执，见 [worker-aggregate.json](Qwen4_4090_Post_Iteration_20261213/worker-aggregate.json)：分母是引擎内时间，复用按 token 加权，共 74 个请求。
- **GPT 复核文档**：
  - 仓库内的数字复算全部成立。
  - 外部 7 项中，3 项（DraftBridge、llama.cpp PR、NVIDIA 文档）准确，4 项需要补限定条件，见核实。
  - [推断] 方向认可：不做通用 LP-5，不重开全局 persistent kernel，先量真实 pi 会话。
- **生产日志的线索**（890 个请求，多为测试流量）[事实]：
  - 16 个请求思考到 4,096 上限仍未结束，占 decode 时间 11.1%；
  - prefill 只占引擎时间 8.9%；
  - rewind 平均只重算 156 token。
- **下一步（用户 2026-12-16 同意）**：
  1. 在引擎加实验室日志开关 `ASTRAL_REQUEST_LOG_ROUNDS=1`，默认关闭，生产不开。打开后记录提示 id、max_tokens 和每轮的草稿、接受数、耗时。
  2. 在 4090 上用脚本驱动 pi 跑长会话，涵盖改写、新写、工具调用、长读，32K 和 128–200K 两档。
  3. 用同一份数据给 P0、P1、P2 排序；只有达到门槛的项才进入 GPU 窗口。

**v3.0.452：用户选"继续压性能"。L3 的边界开销上限不到 10%；按用户指出修正 LP-5 评估器并重算（[窗口 62](../../ledger/tools/q4/results/q4_l1_20261213/w62/README.md)、[窗口 63](../../ledger/tools/q4/results/q4_l1_20261213/w63/README.md)、[LP-5b](../../ledger/tools/q4/results/q4_l1_20261213/lp5b/README.md)）：**
- **L3 第 0–1 步**，只测量，不写引擎 kernel：
  - [事实] 窗口 62，每个边界的耗时：graph 0.78–0.89 µs，持久 kernel 的 grid.sync 0.63–0.73 µs，自写原子 barrier 0.94–1.05 µs，flag 交接 0.31 µs。
  - [事实] 窗口 63：部署 decode 每步 graph 内的设备并集空闲约 75 µs（1.5%）。不开 nsys 的墙钟为 8K 4.95 ms/token、200K 5.42 ms/token。
  - [推断] 去掉 kernel 边界最多拿回约 0.18 ms/token（3.5%）；即使所有边界都换成 flag（不现实）也不到 8%。都低于 10% 门槛，所以 L3 的"去同步"部分判 NO_GO。
  - "跨算子预读权重"部分需要写原型 kernel 才能测。按用户意见，暂不占 4090 写新 kernel。
- **LP-5 评估器**：
  - [事实] 用户指出的漏索引属实，已修复并加了反例自检。`--anchor-only` 逐行复现了 v3.0.440 的结果。
  - [事实] 重算 8 条旧轨迹：事后最优上限和可实现的最好结果都不变。
  - [事实] 真实流量：生产请求日志 839 个请求、65.5 万 token，只用输出本身做上下文。长输出中有 18% 的 token 处在 ≥ 8 的自重复片段里，但所有无事后信息的替换策略都比实测 DFlash2 慢 0.9–20%：DFlash2 已有约 6 token/轮。
  - [推断] LP-5 保持 DEFERRED。盲区是复述提示的片段：日志不记提示，4090 上也没有 pi 会话记录。
- **建议的下一步**：
  1. 恢复生产：按 v3.0.445 的部署文件做 prod_check 和 HTTP 体验检查。需要用户说"恢复"。
  2. 可选：LP-5c。在实验室用脚本驱动 pi 跑长会话，会话文件带完整提示，再离线评估复述提示片段和"一致时延长"。要占 GPU 起服务约 1–2 小时，不写新 kernel。
  3. L3 预读原型：写新 kernel，约 2–3 天，只在用户同意占用 4090 后做。

**v3.0.451：Q1 判 NO_SIGNAL，adapter 线停止（[README](../../ledger/tools/q4/results/q4_q_20261216/README.md)）：**
- [事实] 第一段（direct + nothink，留出种子）跑完，无效判断为 STOP，low 段按合同跳过。
- [事实] nothink 下，T2/T3 与无草稿 stock 的差都在噪声内（F1 0.49/0.52 对 0.53，F3 0.46/0.41 对 0.43，F2 0.82/0.82 对 0.75，只有 25 题）。成本更低的"部署配置 + low 思考"为 0.96/0.96/0.60，领先 T2/T3 14–47 pp。墙钟上 T3 每题 20 s，对照 5 s。
- [事实] direct 的 F2c：stock 不写推理时，组合 2/3/4 跳为 0.82/0.64/0.42，逐个查表 0.90–0.94。循环没有缩小差距（组合对比 T3 +0.007 [−0.047, +0.053]）。F1.perm 和 F3 在 direct 下不听"只写答案"，被 96 token 截断，这两项没测到。
- **结论**：按 §5，v2.2 循环 adapter 这条线停止。Q2、Q3 的条件都没有满足，不启动。这与外部的独立孪生对照（同一底座、无增益）一致。
- **建议的下一步**：
  1. 恢复生产，按 v3.0.445 的部署文件做 prod_check 和 HTTP 体验检查。需要用户说"恢复"。
  2. 如果继续压性能，L3 的持久 kernel 决策点是剩余潜力最大的一项：先做一个 GDN 层的原型，外推 ≥10% 才继续，约 2–3 天。
  3. 题集的 F4–F6 只在有新的 B 类改动需要质量门时再补。

**v3.0.450：L 阶段收口，进入 Q 阶段（用户 2026-12-16 选方案 1）；核实 GPT 的 Q 阶段备忘录后调整 Q1（[README](../../ledger/tools/q4/results/q4_q_20261216/README.md)、[备忘录核实](../../ledger/tools/q4/results/q4_q_20261216/memo_review.md)）：**
- **L 阶段收口**：两条退出线未达（宽度 8 verify 9.77 ms 对 7.47 ms，200K 冷 prefill 15.79 s 对 11 s），按"剩余每项数天、收益 1–8%"做经济性收口，缺口留在上面的 L4 收口评估里。
- **Q0（GPU，生产停机）**：
  - [事实] 生产环境下 v2.2 的 passes=1 与 stock 不一致：`PF_F16S` 只在非循环计划上启用。循环臂与其 stock 对照都去掉 `PF_F16S` 后 I0 28/28 相同。
  - [事实] 速度：部署配置（带草稿）约 640 tok/s，无草稿 stock 230，T2 155，T3 121。同墙钟下 T3 只拿到部署配置约 1/5 的 token。
  - [事实] nothink 定标：F1.perm 32 步 0.2、F1.reg 128 步 0.5、F3 深度 8/12 为 0.5/0.6，F2 到 18 跳仍是 0.8。关掉思考后模型仍在正文里写 1–4K token 推理。
- **备忘录核实**（两个只读子代理读一手来源，代码与 4090 部分由我核对）：
  - 代码说法全部成立。"loop 退回 f32 prefill"已由 Q0a 实测证实。
  - 外部数字基本都对，但有几处出处或限定写错：3/6/9 周期出自另一份文件；2612.17704 测的是参数内事实组合，不是上下文干预；LoopServe 的数字在 §6.2，而且是多请求容量。
  - 子代理补到的关键证据：一项独立的带孪生对照复现，正是在 Qwen4-35B-A3B 上做的，"No looped adapter improved accuracy over its twin"；v2.2 作者模型卡的 T3 与 stock xhigh 打平（p=0.795）；审计里 v2.2 的 NLL 增益仅 0.017 nats，74% 可由调温度复现。[推断] 先验明显偏向无收益。
- **对 Q1 的调整**：
  1. 采纳备忘录的"状态是否真被使用"对照，用最便宜的方式落地：新题族 F2c（chain / last / indep 共用一张表）和 direct 模式（只答 ANSWER 行），作为能力诊断。
  2. 臂按实际可行的方案定：S（三个种子并派生三票多数）、T2、T3、部署配置升一级思考。"验证器重试"和"错误反馈修复"在 F1–F3 上只能用判分器本身，等于泄露答案，不设。
  3. 判定用两种口径：按算力折算（一遍循环按一个 stock token 计，即乐观的工程情形）和实测墙钟。SIGNAL 和 PROMISING 的规则不变。
  4. 两段执行：第一段 direct + nothink；无效判断不过就跳过 low 段，省约 10 GPU 小时。
  5. Q2 的回本线改以部署配置为基准：同墙钟下 T3 的输出 token 要降到 stock 的约 19%，而不是备忘录写的 52.6%（那是对无草稿 stock）。
  6. 交换循环状态的诊断要改引擎（已有的 `LoopFault` 负对照只在 CLI 里），放到 Q2 归因，只在 Q1 有信号时做。
- **Q1 合同**：已冻结在运行前（T7 v3.0.450），Q0b 定标结束后自动开跑。

**v3.0.449 的结果：**
- [窗口 60](../../ledger/tools/q4/results/q4_l1_20261213/w60/README.md)：200K 冷 prefill 15.79 s，与窗口 31 相同。
- [窗口 61](../../ledger/tools/q4/results/q4_l1_20261213/w61/README.md)：真实流量以宽度 2–3 的 verify 为主，这一段没有单项超过 0.2 ms 的 A 类空间。
- **L4 收口评估** [推断]：
  - v3.0.442–445 共 4 项改动已部署：宽度 8 verify 11.25 → 9.77 ms，spec ms/token 累计约 −16%。
  - 之后的 A 类尝试（窗口 52–58）基本没有收益。B 类的 IDX_K16 只在长上下文有效，门控为 HOLD。
  - 剩下的路线都是结构性的，各需数天：
    1. decode 持久 kernel / megakernel：plain 5.0 → 约 4 ms 的潜力，最大，但风险也最大；
    2. prefill 的 GDN 分块（约 −0.7 s）、专家输出 f16（约 −0.3 s）、稠密改 128 分组（约 −1 s，有质量风险）；
    3. 状态双缓冲、topk_merge 多 block，各约 1–2%。
  - **建议**：L 阶段在这里收口，记录剩余缺口，按原计划进入 Q 阶段（Loop）。理由是剩下每一项的投入都是数天，收益只有 1–8%；用户体验的瓶颈已经从 kernel 转到流程和生产流量本身。要不要先恢复生产、按 v3.0.445 的部署文件做 prod_check，由用户决定。

**v3.0.448 的结果：**
- [窗口 59](../../ledger/tools/q4/results/q4_l1_20261213/w59/README.md)：索引 block 键改成 f16（IDX_K16，B 类），200K plain −0.27 ms。
- [HX54](../../ledger/tools/q4/results/q4_l1_20261213/hx54/README.md) / [HX54b](../../ledger/tools/q4/results/q4_l1_20261213/hx54b/README.md)：200K 回答 decode 快 2–4%，短上下文判据没过，HOLD。
- [推断] 宽度 8 verify 的剩余项大多已接近各自的字节下限：专家约为下限的 0.83 TB/s，HC dz 约 0.76 TB/s。
- 下一步：
  1. 冷 prefill（16.1 s → 11 s）：重算 200K 分类时间线（窗口 31 之后有 PF_F16S、DENSE_Q6 等改动），按 B 类候选排序：稠密改格式、GDN 分块。
  2. 200K 的 `astral_q4_idx_topk_merge`：每行 1 个 block，每次 14 µs，10 层共 0.14 ms；先测能否多 block 并行。

**v3.0.447 的结果：**
- [ncu12](../../ledger/tools/q4/results/q4_l1_20261213/ncu12/README.md)：`astral_gemv_q6_mma` 有 66 个寄存器，occupancy 49%，可调度 warp 0.61（1 token GEMV 分别为 40、80%、2.94）。
- [窗口 58](../../ledger/tools/q4/results/q4_l1_20261213/w58/README.md)：压寄存器后更慢，NO_GO。q6_mma 暂停改动。
- 下一步：
  1. 专家（宽度 8 为 3.3 ms）：测实际读的字节与不同专家数，对照字节下限。
  2. 冷 prefill（16.1 s → 11 s）：重算 200K 分类时间线。

**v3.0.446 的结果：**
- [窗口 55](../../ledger/tools/q4/results/q4_l1_20261213/w55/README.md)：宽度 8 / 200K 每步专家 3.29 ms、稠密 2.28、HC 1.49、注意力 1.23、GDN 0.70。
- 张量核 GEMV 的两种访存改写（[窗口 56](../../ledger/tools/q4/results/q4_l1_20261213/w56/README.md) 分段、[窗口 57](../../ledger/tools/q4/results/q4_l1_20261213/w57/README.md) 每 block 多行块）输出逐位相同，但宽度 8 不快，NO_GO。
- 当前部署（v3.0.445）宽度 8 verify：200K 9.78 ms，8K 9.23–9.26 ms；退出线 7.47 ms。
- 下一步：
  1. 用 ncu（`--clock-control none --cache-control none`）看 `astral_gemv_q6_mma` 12288 / 2048 行两个形状的寄存器、occupancy、stall 原因，按结果再改，不盲改。
  2. 专家（3.3 ms）：按窗口 38–41 的方法，测宽度 8 时实际读的字节与不同专家数，确认离下限多远。
  3. 冷 prefill（16.1 s → 11 s）：重算 200K 分类时间线。

**v3.0.445 的结果：**
- HC dz 投影走张量核（[窗口 54](../../ledger/tools/q4/results/q4_l1_20261213/w54/README.md)）：宽度 8 −0.30 ms。[HX53](../../ledger/tools/q4/results/q4_l1_20261213/hx53/README.md)（B 类）DEPLOY：配对 spec decode ms/token −2.7%。
- v3.0.442–445 累计：宽度 8 verify 200K 11.25 → 9.77 ms（−13%），8K 10.76 → 9.25 ms；退出线 7.47 ms。
- 部署文件已更新（fork 4fdf4bf），生产停机。
- 下一步：
  1. 重测宽度 8 分类（窗口 55），按剩余量排序。
  2. 专家（宽度 8 约 3.2 ms，最大的一类）：比较 dq3 多 token 路径与字节下限。
  3. 注意力 / 索引（200K 宽度 8 约 1.2 ms）。
  4. 冷 prefill。

**v3.0.444 的结果：**
- HC mix 走张量核（[窗口 53](../../ledger/tools/q4/results/q4_l1_20261213/w53/README.md)）：宽度 8 −0.52 ms。[HX52](../../ledger/tools/q4/results/q4_l1_20261213/hx52/README.md)（B 类）DEPLOY：配对 spec decode ms/token −6.0%，200K 服务端每轮 8.09 → 7.78 ms。
- v3.0.442–444 三步累计：宽度 8 verify 200K 11.25 → 10.06 ms，8K 10.76 → 9.53 ms；退出线 7.47 ms。
- 部署文件已更新（fork 70f425a），生产停机，恢复时生效并跑 prod_check。
- 下一步：
  1. HC dz（`astral_gemv_bf16`，33 个 block）：宽度 8 每次 11.7 µs，plain 5.9 µs。先试张量核或 split-K（B 类）。
  2. 专家（宽度 8 3.2 ms）：看 dq3 的多 token 路径还有多少超出字节下限。
  3. 冷 prefill。

**v3.0.443 的结果：**
- [窗口 51](../../ledger/tools/q4/results/q4_l1_20261213/w51/README.md) 重测宽度 8 / 200K 每步：专家 3.23 ms、稠密 2.65、HC 2.29、注意力 1.22、GDN 0.59、head 0.30、状态复制 0.26。
- 6 位 mma 展开（[窗口 52](../../ledger/tools/q4/results/q4_l1_20261213/w52/README.md)，A 类，宽度 8 −0.14 ms）经 [HX51](../../ledger/tools/q4/results/q4_l1_20261213/hx51/README.md) 上线，每轮 decode −1.3%；16 / 32 warp 变体只多 −0.04 ms，不上。
- 宽度 8 verify 现在 200K 约 10.58 ms。
- 下一步：
  1. HC mix 的张量核写法（B 类）：宽度 8 每次 14.8 µs，目标接近 plain 的 3.6 µs，上限约 −0.9 ms。
  2. HC dz（`astral_gemv_bf16` 33 个 block）：宽度 8 每次 11.7 µs，plain 5.9 µs。
  3. 冷 prefill。

**v3.0.442 的结果：**
- 宽 verify 的 6 位稠密走专用张量核 kernel（[窗口 50](../../ledger/tools/q4/results/q4_l1_20261213/w50/README.md)）：宽度 8 −0.56 / −0.60 ms（200K / 8K），宽度 5–7 −0.3 到 −0.5 ms。
- [HX50](../../ledger/tools/q4/results/q4_l1_20261213/hx50/README.md)（B 类）DEPLOY：配对 spec decode ms/token −5.5%，200K 服务端每轮 8.11 → 7.89 ms；EQ1 / EQ2 在预定范围内。
- 已部署到 ~/qwen4-prod 的文件（fork 200be5a，`ASTRAL_Q4_DENSE_TC_MIN=2`），生产按用户要求停机，恢复时生效并跑 prod_check。
- 宽度 8 verify 现在 200K 10.69 ms，退出线 7.47 ms。
- 下一步：
  1. 用 qwen4-prof / nsys 重测宽度 8 verify 的分类（稠密改张量核后），确认 HC、剩余 Q8_0 稠密、专家、注意力各占多少。
  2. 宽 verify 的 HC：照 `astral_gemv_q6_mma` 的写法做 t ≤ 8 专用的张量核 kernel（B 类，上限约 −0.5 ms）。剩余 Q8_0 稠密若显著，同一 kernel 补 Q8_0 版。
  3. 冷 prefill（16.1 s，退出线 11 s）：GDN 分块与稠密格式的上限。

**v3.0.441 的结果：**
- IQ3_XXS 的 dq3 写法（[窗口 49](../../ledger/tools/q4/results/q4_l1_20261213/w49/README.md)）字节相同，但 [HX49](../../ledger/tools/q4/results/q4_l1_20261213/hx49/README.md) 每轮 1.004，HOLD。
- A 类 decode 小项到此基本做完。当前生产（v3.0.439）200K 服务端每轮约 8.0–8.1 ms；真实流量中 ≤ 8K 提示约 6 token/轮，宽 verify 占主导。
- 剩余空间（窗口 32 的分类，之后稠密改 6 位、专家改 dq3）：
  - 宽度 8 的 verify：稠密约 2.7 ms、HC 2.27 ms，超出字节下限合计约 2 ms；
  - 冷 prefill：16.1 s，退出线 11 s。
  - 两项都要放宽 spec == plain（B 类），要过质量门。
- 建议顺序：
  1. 宽 verify 的稠密走张量核（B 类）。现有 `launch_tf32` 只支持 BF16 / Q8_0，6 位打包的稠密要先补解包或专用 kernel。先用微基准测宽度 4–8 的收益，宽度 8 能省 ≥ 0.5 ms 再接进 verify 并立 B 类门。
  2. 宽 verify 的 HC：写小 t 专用的张量核 kernel，上限约 −0.5 ms。
  3. 冷 prefill：重算 200K 分类时间线上 GDN 分块与稠密格式的上限。

**v3.0.440 的结果：**
- [LP-5](../../ledger/tools/q4/results/q4_l1_20261213/lp5/README.md)：suffix 草稿在文档复述类提示上的事后最优上限可观（+11 到 +44%），但按匹配长度门控、或在一致时延长，可实现的收益都在 ±6% 内，对话类为 0。DEFERRED，等有带提示 id 的真实 pi 轨迹再说。
- 主机往返复核：200K 每轮非 kernel 时间约 0.13 ms（1.6%），decode 已基本是设备时间。
- 目前 decode 的剩余空间都在 kernel 里：宽 verify 的 HC 与稠密（宽度 8 超出字节下限约 2.2 ms），以及冷 prefill（16.1 s，退出线 11 s）。
- 下一步：
  1. IQ3_XXS 专家补 dq3 写法（A 类，宽度 8 约 −0.05 ms）。
  2. 宽 verify 的 HC：写小 t 专用的张量核 kernel（B 类，宽度 8 上限约 −0.5 ms），先做微基准，有收益再立门。
  3. 冷 prefill：GDN 分块与稠密格式（B 类），先重算 200K 分类时间线上的上限。

**v3.0.439 的结果：**
- record 直写经 [HX48](../../ledger/tools/q4/results/q4_l1_20261213/hx48/README.md) 上线：每轮 decode −1.0%，444 个请求输出全同。
- 加上 v3.0.438 的 SNAP_BATCH，200K 服务端每轮从 8.33 ms 降到约 8.10 ms。
- [窗口 48](../../ledger/tools/q4/results/q4_l1_20261213/w48/README.md)：快照与 record 的复制提交都已去掉。剩余的快照设备复制约 1.7–2%，双缓冲要改 kernel 和 graph，暂缓。
- 下一步：
  1. LP-5（并入 T56）：在 4090 上用 CPU 离线评估 suffix / prompt-lookup 草稿，数据用 evalset、dec 和 pi 请求的贪心输出；看命中轮占比和命中后多接受的 token 数。
  2. 测 draft 与 verify 之间的主机往返（约 0.45 ms/轮，待验证）：用 CUDA event 或 CLI 计时，不靠 nsys。
  3. 测量脚本补 NVML 漂移门控和 ABBA 配对区间。

**v3.0.438 的结果：**
- spec 每轮的状态复制：
  - 快照与恢复改为各一次分块复制 launch（[窗口 46](../../ledger/tools/q4/results/q4_l1_20261213/w46/README.md)），经 [HX47](../../ledger/tools/q4/results/q4_l1_20261213/hx47/README.md) 上线。每轮 decode −1.7%（444 请求，输出全同），200K 服务端每轮 8.33 → 8.04 ms。
  - record 直写（[窗口 47](../../ledger/tools/q4/results/q4_l1_20261213/w47/README.md)）字节相同，热态约 −0.7%，HTTP 门 HX48 在跑。
- 下一步：
  1. HX48 判定；
  2. 用 graph 级 nsys 重测当前生产 spec 每轮的剩余间隙，决定是否做 GDN / PLE 双缓冲（去掉快照的设备复制）；
  3. LP-5 离线 suffix 草稿评估；测量脚本补 NVML 漂移门控与 ABBA 配对区间。

**v3.0.437 的结果：**
- [窗口 45](../../ledger/tools/q4/results/q4_l1_20261213/w45/README.md)：宽 verify 复用 prefill 的 HC 张量核路径，宽度 8 只快 2–3%，宽度 4 慢 1%，而且会改变输出。NO_GO。
- 评审 GPT Loopy 方案与 cuda-xray（详见 07 任务）：
  - 方案里最有价值的方向是 spec 每轮的状态复制。台账 D2b（v3.0.408）已测到快照 D2D 之后的主机提交空闲：200K 0.45 ms/轮。
  - cuda-xray 不引入，只借鉴测量与统计做法。
- 新顺序（decode，A 类优先）：
  1. 一个窗口，用 graph 级 nsys 测当前生产 spec 每轮的快照、record、上传间隙。
  2. 快照改一次批量提交（一个 kernel 或一个 graph），去掉 61 次主机 D2D 调用。
  3. LP-2 record 直写，去掉 verify graph 里的 61 个 memcpy 节点。
  4. 若设备侧复制仍显著，GDN / PLE 状态改双缓冲：verify 写另一份，保留 S0，不增显存。
  5. 并行：LP-5 用请求日志离线评估 suffix 草稿。
- 测量工具顺带补两项：NVML 漂移门控、配对 log-ratio 区间。

**v3.0.436 的结果：**
- 专家 IQ3_S dq 内核（[窗口 38–41](../../ledger/tools/q4/results/q4_l1_20261213/w38/README.md)）的瓶颈是整数指令，不在带宽。减指令后输出逐位相同，`ASTRAL_Q4_IQ_DQ3` 经 [HX46](../../ledger/tools/q4/results/q4_l1_20261213/hx46/README.md) 上线：
  - 每轮 decode −2.5%，444 个请求输出全同；
  - 200K dec −2.5%，32K 不变；
  - 宽度 8 时 40 层专家 dq 2.74 → 2.38 ms（微基准），gate_up 约 0.83 TB/s，已接近带宽。
- TMAX 8192（[窗口 43–44](../../ledger/tools/q4/results/q4_l1_20261213/w43/README.md)）：200K 冷 prefill −3.5%，但 196K 主会话在子代理之后无法停放，恢复从 0.08 s 变为 15 s。NO_FIT。
- 对退出条件的判断 [推断]：
  - verify 宽度 8：专家已近带宽，剩余超出主要在 HC（2.27 ms，字节只需 0.84 ms）和稠密（3.02 ms，字节 2.26 ms）。在 spec == plain 的约束下，HC 的逐位改法已经试尽（窗口 11 的 NARROW / ILP 无收益）。要到 7.47 ms，必须放宽这一约束：verify 多行改用张量核，属 B 类。
  - prefill 11 s：剩下的 A 类候选每项都 ≤3%，需要 B 类改动（稠密改格式、GDN 分块）。
- 新顺序：
  1. 宽 verify（宽度 ≥4）的 HC 与稠密改走张量核。这是 B 类：verify 行不再与 plain 逐位相同，要过 B 类质量门；宽度 8 的微基准快 26%（v3.0.426）。先在真实 verify 上测 HC dz + mix 张量核版本的收益，再决定是否立门。
  2. IQ3_XXS 补同样的 dq3 写法（A 类）：gate_up 7 层、down 2 层，预计宽度 8 再省约 0.05 ms。
  3. 可选：NInfer 对照 artifact；修正客户端检查的口径。

**v3.0.435 的结果：**
- 6 位稠密权重已上线：[HQ42](../../ledger/tools/q4/results/q4_l1_20261213/hq42/README.md) 质量、[窗口 34](../../ledger/tools/q4/results/q4_l1_20261213/w34/README.md) 打包、[HX45](../../ledger/tools/q4/results/q4_l1_20261213/hx45/README.md) HTTP 门。GDN、QSA、共享专家、PLE 四组全部改为 6 位，稠密组只剩 LM head（hybrid）。
  - 5 位 FAIL（greedy 345、think 90），不再继续。
  - plain：8K 4.77 → 4.27 ms，32K 4.69 → 4.34 ms，200K 约 5.1–5.3 → 4.77 ms。仍未到退出线（4.18 / 4.29），8K 只差 0.09 ms。
  - spec：HTTP decode −1 到 −4%。verify 每轮只省约 0.1–0.3 ms，因为多行共享内核里解包的 ALU 开销摊得少。
  - 冷 prefill 约 +0.8–1.6%：每个 chunk 解包一次。int8 GEMM 里融合解包会对每个 token tile 重复解包，反而更慢（[窗口 36](../../ledger/tools/q4/results/q4_l1_20261213/w36/README.md)）。
  - 显存 −360 MB。
  - HX42 / HX43 卡在 HS3（[HX42](../../ledger/tools/q4/results/q4_l1_20261213/hx42/README.md)、[HX43](../../ledger/tools/q4/results/q4_l1_20261213/hx43/README.md)）。HX45 的 32K 冷请求比值 1.0096，属于擦线通过。
- 新顺序：
  1. verify 多行边际成本：专家每行 0.30 ms、HC 0.16 ms，先看专家 IQ 多行 kernel 的效率，这是 verify 宽度 8 距 7.47 ms 的主项。
  2. 冷 prefill（15.75 s，目标 11 s）：专家 25% 和稠密 19% 是最大的两类。解包可以与前一层的 GEMM 重叠，或把 TMAX 提到 8192 减少解包次数（需要评估显存和数值）。
  3. 可选：NInfer GSQ-RCO 对照 artifact。

**v3.0.434 的结果：**
- 当前生产配置的时间线（[窗口 31](../../ledger/tools/q4/results/q4_l1_20261213/w31/README.md) prefill，[窗口 32](../../ledger/tools/q4/results/q4_l1_20261213/w32/README.md) decode / verify）：
  - 200K 冷 prefill kernel 15.75 s；
  - plain 4.6–4.8 ms（8K），5.13 ms（200K）；
  - verify 宽度 8 为 10.9 ms，每多一行约 +0.7 ms，按字节只需 0.21 ms。
  - 三项都未到 §2.5 的退出条件。
- 同卡对照（[窗口 33](../../ledger/tools/q4/results/q4_l1_20261213/w33/README.md)）：本地 NInfer artifact 不完整，BLOCKED。按作者自报的同源 GSQ-RCO IQ3_S 数据，NInfer plain 3.73 ms，我们 prefill 更快、plain 慢 20–25%。
  - 其中约一半来自字节：GSQ-RCO 的 GDN 投影是 Q4_K / Q5_K / Q6_K / IQ4_XS 混合，我们是 Q8_0。
- 新顺序：
  1. B 类：GDN 投影等稠密权重改用 6 位格式（每 32 个值一个 f16 scale，与 Q8_0 同样的整数点积）。
     - decode GEMV 直接读 6 位；prefill 每层先展开成 Q8_0，s8_lw 不改。两条路径的数值相同。
     - 预计 plain 与 verify 每步省约 0.35–0.4 ms（约 −8%）。5 位作为第二个臂。过 B 类质量门（含固定锚点 HX36 T）。
  2. verify 多行边际成本：专家每行 0.30 ms。
  3. 可选：下载 NInfer 的 GSQ-RCO IQ3_S artifact（17 GiB，约 11 小时），在本卡实测对照。

**v3.0.433 的结果：**
- TOPK5 经 [HX41](../../ledger/tools/q4/results/q4_l1_20261213/hx41/README.md) 上线：200K 冷请求首个有效输出 −1.5%（greedy 16.36 → 16.12 s），输出不变。
- Park 修复（fork beb0e0f）经 [park 回归](../../ledger/tools/q4/results/q4_l1_20261213/pk_regress/README.md)：交错会话 7 / 7 相同，196K 会话恢复 73 ms。
- 生产现为 beb0e0f + PF_F16S + TOPK5。
- 新顺序：
  1. 在当前生产配置上重做 200K 冷 prefill 的分类时间线（nsys），按类记录时间与可达参照，判断 L 阶段离退出还有多远；
  2. 依时间线选下一项（score 微基准只在索引仍是最大 A 类池时做）；
  3. 客户端检查 9 / 11 的口径修正（CLAMP 开关分别期望、多轮用正常预算）。

**v3.0.432 的结果：**
- MoE 输出 y 改 f16（[窗口 28](../../ledger/tools/q4/results/q4_l1_20261213/w28/README.md)，200K CLI −2.5%）：[HX40](../../ledger/tools/q4/results/q4_l1_20261213/hx40/README.md) EQ1 不过（greedy 356 → 342），HOLD；对固定锚点 HX36 T，think 已从 97 降到 94（生产），y16 再降到 92。不再重试。
- 索引 top-k（A 类，输出不变）：TOPK4（[窗口 29](../../ledger/tools/q4/results/q4_l1_20261213/w29/README.md)）200K −0.30 s；TOPK5（[窗口 30](../../ledger/tools/q4/results/q4_l1_20261213/w30/README.md)）200K plain −1.9%，进入 HTTP 门 HX41。IDX_MMA3 无收益。
- [ncu11](../../ledger/tools/q4/results/q4_l1_20261213/ncu11/README.md)：score 核约 110 TFLOPS，已在 f16→f32 张量峰值约 70%，再改最多省约 0.15 s。
- 核实 GPT 两份方案（[记录](../../ledger/research/20261214/qwen4-gpt-arch-cache-plans-review.md)）：W1 即 y16（已 HOLD）；W2（索引一次性 half 打包）降级；Park 的切换计费（F01）、ring 半分配（F03）、草稿 64 MiB 常量（F02）要修，共享 / VMM 无负载证据不做。
- 新顺序：
  1. HX41 通过则上线 TOPK5；
  2. 修 Park 的 F01 / F03 / F02（一个 fork 提交，CPU 测试 + park 回放）；
  3. 在当前生产配置上重做 200K 分类时间线，判断 L 阶段离退出还有多远；
  4. 质量门以后同时报告相对固定锚点 HX36 T 的变化。

**v3.0.431 的结果：**
- prefill 的 HC 残差流改 16 位。
  - BF16 版（[窗口 25](../../ledger/tools/q4/results/q4_l1_20261213/w25/README.md)）：[HX37](../../ledger/tools/q4/results/q4_l1_20261213/hx37/README.md) think 97 → 92，HOLD。
  - f16 版（[窗口 26](../../ledger/tools/q4/results/q4_l1_20261213/w26/README.md) 幅值 ≤ 2475，[窗口 27](../../ledger/tools/q4/results/q4_l1_20261213/w27/README.md)）：经 [HX38](../../ledger/tools/q4/results/q4_l1_20261213/hx38/README.md) / [HX39](../../ledger/tools/q4/results/q4_l1_20261213/hx39/README.md) 上线。HTTP 冷 prefill 200K −3.3%（−0.56 s）、32K −4.6%，decode 不变。
- 生产现为 bfbf945 + PF_F16S，叠加在 v3.0.428 的配置上。
- 门的改进：B 类改动的 decode 判据以后用"相同输出请求 + 全部配对请求"的服务端口径（HX39 的 HS1a / HS1b）。24 个回答的比值只作粗界。
- 新顺序：
  1. MoE 输出 y 改 16 位（combine_inject 每 token 还读 64 KB f32）；
  2. prefill 的索引（1.43 s）；
  3. 注意力 / 索引小 kernel。

**v3.0.430 的结果：** [窗口 24](../../ledger/tools/q4/results/q4_l1_20261213/w24/README.md) 草稿下限重调无收益（0.30–0.45 平坦，保持 0.35）。顺序不变：prefill 的 HC 流改 bf16 → prefill 的索引 → 注意力 / 索引小 kernel。

**v3.0.429 的结果与新顺序：**

- **无收益：DFlash2 尾部重选**（[窗口 23](../../ledger/tools/q4/results/q4_l1_20261213/w23/README.md)）。重选轮接受的草稿只有 fresh 的约 1/3，200K spec 慢 8–9%。
- **口径：** profiler verify 的整行 logits 拷回每行约 0.11 ms。HTTP 路径是 `verify_greedy`，以后报绝对值用 `ASTRAL_PROF_VERIFY=greedy`。
- **新顺序：**
  1. prefill 的 HC 流改 bf16（B 类，只改 t > 8 的 launch）：combine_inject、hc_inject 已到带宽上限，约 1.0–1.3 s [推断]。
  2. prefill 的索引（1.43 s，随上下文增长）。
  3. 注意力 / 索引的小 kernel。

**v3.0.428 的结果与新顺序：**

- **已上线：混合 LM head**（[HX36](../../ledger/tools/q4/results/q4_l1_20261213/hx36/README.md)，B 类，`ASTRAL_Q4_HEAD=hybrid`）：
  - 草稿词表的 65,536 行保持 Q8_0，其余行用 NVFP4 走 tensor core；
  - HTTP greedy 解码 32K −2.5%，200K −3.1%；每轮 token 不变；EQ1 / EQ2 通过。
- **HOLD：全 NVFP4 head**（[HX35](../../ledger/tools/q4/results/q4_l1_20261213/hx35/README.md)）：每轮 token 少 3–4%，200K 速度门不过。[窗口 21](../../ledger/tools/q4/results/q4_l1_20261213/w21/README.md) 证明原因在目标的 head，不在草稿。
- **核实 GPT SoloSpec 方案**（[记录](../../ledger/research/20261214/qwen4-solospec-plan-review.md)）：
  - 采用：profiler 计时修正；尾部重选的 CLI 原型。
  - 暂缓：QSA qpair、MoE 诊断、GDN C32。
- **新顺序：**
  1. 窗口 23：尾部重选（`ASTRAL_Q4_DRAFT_TAIL`）；profiler verify 两种口径的差。
  2. HC：verify 中 t ≥ 2 的 tensor core 路径（约占 verify_4 的 17%）；prefill 的 bf16 HC 流（B 类，约 1.3–1.5 s [推断]）。
  3. prefill 的索引（1.43 s，随上下文增长）。
  4. 注意力 / 索引的小 kernel。

**v3.0.427 的结果与新顺序：**

- **无收益：** 宽 verify 只预读 HC 权重（`AHEAD_VHC`，[窗口 17](../../ledger/tools/q4/results/q4_l1_20261213/w17/README.md)）。宽度 ≥ 4 时反而慢 0.1–0.35 ms。
- **200K 冷 prefill 时间线**（[窗口 18](../../ledger/tools/q4/results/q4_l1_20261213/w18/README.md)）：
  - GPU 忙 17.9 s，空闲 < 1.3%。这是实验室数字；生产不把全文喂给草稿模型，约 16.7 s [推断]。
  - 没有单一热点：专家 21.8%、稠密 Q8 GEMM 16.9%、HC 15.8%、GDN 11.7%、注意力 10.7%、索引 8.0%、BF16 GEMM 7.5%。
  - 索引随上下文增长最快。
- **LM head 改 NVFP4**（[窗口 19](../../ledger/tools/q4/results/q4_l1_20261213/w19/README.md)、[窗口 20](../../ledger/tools/q4/results/q4_l1_20261213/w20/README.md)，B 类，`ASTRAL_Q4_HEAD=nvfp4`）：
  - tensor core kernel 在 t = 1..8 都约 295 µs（Q8_0 是 574–613 µs）。结果与 launch 宽度无关，所以 spec == plain 保持。
  - plain −5.0% 到 −6.6%，每轮 verify −0.15 到 −0.39 ms。
  - 正在过 B 类门 HX35。
- **新顺序：**
  1. HX35 通过则上线 NVFP4 head。
  2. prefill：GDN 分块递推（递推 1.17 s）、索引（1.43 s，随上下文增长）。
  3. HC 权重降精度（B 类）。
  4. 注意力 / 索引的小 kernel。

**v3.0.426 的结果与新顺序：**

- **已上线**（[HX34](../../ledger/tools/q4/results/q4_l1_20261213/hx34/README.md)）：
  - 路由 top-k 改为 warp 归约，`ROUTER_FUSE=2`；
  - verify 的 L2 预读只给不超过 3 个 token 的 launch，`AHEAD_V=16 AHEAD_VMAX=3`。
  - 两项都是 A 类：输出逐位不变。HTTP greedy 解码 32K −4.1%，200K −2.7%。
- **nsys 真实时间线**（[窗口 13](../../ledger/tools/q4/results/q4_l1_20261213/w13/README.md)）：
  - verify 时 GPU 98.6% 的时间在跑 kernel，所以只剩 kernel 本身可省。
  - plain 的小 GEMV 靠预读已接近 DRAM 下限；宽 verify 的 HC 和稠密小 GEMV 没有预读，带宽只到 0.4–0.6 TB/s。
- **HC 走 tensor core**（[窗口 16](../../ledger/tools/q4/results/q4_l1_20261213/w16/README.md)，B 类）：只在 t ≥ 4 有利，t = 1 会变慢，不集成。
- **现在**（qwen4-prof / qwen4-spec）：
  - plain 8K 5.41 ms/token，200K 5.89 ms/token；
  - 200K verify：w4 8.66 ms，w8 11.8 ms；
  - spec 256 token：200K 789 ms（3.08 ms/token），8K 1057 ms；
  - HTTP 200K 冷启动首个有效输出 17.0 s。
- **新顺序：**
  1. 宽 verify 只预读 HC 权重（`AHEAD_VHC`，窗口 17，A 类）。
  2. 后半段 prefill 普查与 prefill 优化（冷启动目标 ≤ 11 s，是离目标最远的指标）。
  3. 注意力 / 索引的小 kernel（`idx_topk_merge` 单 block 14.7 µs、`attn_sparse8`）。
  4. B 类候选：HC 权重转 Q8、LM head 降精度。都要经过 EQ 质量门和多回答速度门。

**v3.0.425 的结果与新顺序：**

- **已上线：** 专家 int8 激活 IQ_DQ（B 类）。
  - 质量门 HX31 EQ1/EQ2 通过；
  - 速度门 HX33：HTTP greedy 解码 32K −2.8%，200K −7.6%；
  - 首个有效输出不变（[HX31](../../ledger/tools/q4/results/q4_l1_20261213/hx31/README.md)、[HX33](../../ledger/tools/q4/results/q4_l1_20261213/hx33/README.md)）。
- **B 类的速度门改为多回答汇总：** 每个长度 24 个不同回答，合计解码 ms/token。单条请求的比较对 B 类不适用，文本一变，轮数就跟着变。
- **无收益：**
  - 草稿 int8 tensor core（propose +6%）；
  - GEMV NARROW / ILP。
- **路由三合一：** 逐位一致，约 −0.4%（[窗口 10](../../ledger/tools/q4/results/q4_l1_20261213/w10/README.md)）。说明每个 kernel 边界的代价不到 1 µs，**L3 持久 kernel 不做**（最多约 0.5 ms/轮，工程量大）。
- **普查**（[v2](../../ledger/tools/q4/results/q4_l1_20261213/ncuv2/README.md)）：200K 宽度 4 的 kernel 合计 8.92 ms，下限约 4.6 ms。超出量：HC 1.08、注意力 / 索引 0.73、稠密 0.72、专家 0.68、MoE 小 kernel 0.57、GDN 0.39 ms。
- **现在**（qwen4-prof / qwen4-spec，200K）：
  - plain 5.90 ms/token；
  - verify w4 8.71 ms；
  - spec 256 token 803 ms（3.14 ms/token）；
  - 冷启动 prefill 18.0 s。
- **新顺序：**
  1. 路由 top-k 改成 REDUX 选取（A 类，约 −1%），与路由三合一一起过 A 类门。
  2. HC 的 dz / up 权重转 Q8（B 类，HC 字节减半，预计 plain −3 到 −5%），走 EQ 质量门和多回答速度门。
  3. 后半段 prefill 普查（100K 以上的追加块）和 prefill 优化（冷启动目标 ≤11 s）。
  4. 注意力 / 索引的小 kernel（idx_topk_merge 16.8 µs、attn_sparse8 0.15 TB/s）。

**v3.0.424 的结果与新顺序：**

- **已上线：** HX29（−10% / −20% 解码）与 HX30（PAR，再 −3%），输出与之前逐位相同。
- **普查（200K 宽度 4）：** 9.45 ms 对下限 4.86 ms。超出量的主体是约 1,009 个串行 kernel 的固定开销（sm_89 没有 PDL），其次是 HC mix 每个 token 的归约。
- **新顺序：**
  1. 专家 int8 激活（B 类）走 EQ1/EQ2 质量门加 HTTP 门。
  2. 草稿的 8 行 Q8 GEMV（0.49 ms，0.54 TB/s）和小 kernel，只影响接受率。
  3. MoE 路由链与小 kernel 融合（router、top-k、rep_rows、swiglu、combine，每次 verify 约 0.48 ms）。
  4. HC t = 1 的 dz_deep（plain 约 −2%）。
  5. L3 持久 kernel 的决定：前几项做完后，按剩余的固定开销决定是否做。

**L1 窗口 3–4 结果（v3.0.422，[结果](../../ledger/tools/q4/results/q4_l1_20261213/w3/README.md)）：**

- **草稿：** propose 每轮 1.58 → 1.00 ms。草稿注意力改成先读、算分 8 个 key 再按原顺序更新（逐位一致），LM 头只算 65,569 个高频 token 的行（只改变草稿）。
- **累计：** 相对部署配置 E，200K spec 约 −11%、8K 约 −9%，输出逐位不变。HX29 通过（v3.0.423，HTTP greedy 解码 32K −10%、200K −20%），已上生产。
- **专家 int8 激活（B 类）：** 微基准 −9% 到 −20%，每轮约省 2–3%，需要质量门。
- **新顺序：**
  1. 草稿的 8 行 int8 GEMV 和小 kernel 合并（propose 剩约 1.0 ms，只影响接受率）。
  2. E 阶段题集上 GPU 定标，作为 B 类改动的质量门。
  3. 专家 int8 激活，然后是多 token 的稠密 Q8 和 HC（B 类或 A′）。

**顺序**：L0（约 2–3 个 GPU 窗口）→ L1 → L2 → L4 → L3 决策 → L5。各阶段按已授权的方式停启生产。L 阶段总体约 4–8 周 [推断]。

| 指标 | 现在 | L1–L4 目标 | 下限参照 |
|---|---:|---:|---:|
| plain 8K（ms/步） | 5.19 | ≤4.4 | 3.55 |
| plain 200K（ms/步） | 5.91 | ≤4.6 | 3.65 |
| verify 200K（ms/轮） | 9.82 | ≤6.5 | 4.5–4.9 |
| spec 200K（ms/token） | 3.59 | ≤2.7 | ~1.8 |
| 200K 冷启动首个有效输出（HTTP） | 16.3 s | ≤11 s | ~6 s |

## 4. 测题质量：诊断与新题集（E 阶段，与 L 并行，主要用 CPU）

### 4.1 旧题集的问题（已核实）

- **到顶了。**
  - stock 正确率：agentic 96.7%，HumanEvalFix 98.4%。
  - 244 题中只有 15 题错过，没有一题三次全错。保持 stock 已对的答案不变，最多只能多对 2.19 pp [事实，replay 复跑]。
  - 作者公开的 SCORECARD 同样到顶：planner 97.5%、HumanEvalFix 98.2%、BFCL 92.5%、AIME25 95.6% [事实，子代理读取]。
- **只能检出损害，检不出提升。**
  - R03 的 H2 用"不显著"代表"没退步"，这不等于非劣。
  - 规划题 T3 的配对区间为 [−6.25, +0.42] pp，与约 6 pp 的损失仍然相容。
- **污染。** HumanEvalFix（2023）早已公开，median 思考只有 148 token，测的不是推理深度 [推断]。
- **深度没有压力。**
  - 规划题由一个模板生成：4–6 个服务、锁容量 1–2、DAG 每个节点最多 2 条依赖（[生成器](../../ledger/tools/q4/lq_r03_suite.py)）。
  - 我们 2,928 次 rollout 中强制截断为 0（[stats](../../ledger/tools/q4/results/q4_21f_20261209/lqr03_run/stats.txt)），思考预算从未成为瓶颈。
- **统计口径。**
  - 作者的 p 值把 861 次按种子匹配的 rollout 池化做二项检验，同一题的 3 个种子被当成独立样本，p 值偏乐观 [事实，子代理读取]。
  - 原生成器遍历字符串 set，题目随 hash 种子变化，作者的原题无法复现。我们已修复（v3.0.411）。

### 4.2 新题集设计

**题族。** 每个题族都有可调的串行深度 d，答案尽量短，都能用程序验收：

| 题族 | 内容 | 深度旋钮 | 验收 |
|---|---|---|---|
| F1 状态追踪 | 置换复合、寄存器机执行轨迹（[Merrill 2024](https://arxiv.org/abs/2404.08819)、[Saunshi 2025](https://arxiv.org/abs/2502.17416)） | 步数 4–64 | 精确匹配 |
| F2 多跳查表 | 上下文内的表加干扰项（Inkling 用过 N-hop 评测） | 跳数 2–10 | 精确匹配 |
| F3 程序执行预测 | 生成的 Python 函数，含循环和分支（[CRUXEval](https://arxiv.org/abs/2401.03065) 式） | 循环次数、嵌套层数 | 实际运行 |
| F4 规划 v2 | 扩展现有模拟器：6–14 个服务、锁容量 1、更深的 DAG、更多前置条件，多个模板 | 服务数、依赖深度 | 模拟器 |
| F5 新鲜代码修复 | 生成函数后做变异，配隐藏测试，不用公开数据集 | 变异数、跨函数依赖 | 沙箱跑测试 |
| F6 长上下文（贴近 pi） | 前后矛盾的 needle（后写的事实覆盖先写的），多文件契约变更 | 32K–200K | 精确匹配、测试 |
| 负控 | 常识短答、不需要思考的题 | — | 精确匹配 |

**测法与统计：**

- **三种思考设置**：不输出思考、短预算、充分预算。循环的"潜在计算"应在前两种下最有区分度。
- **难度校准**：每个题族先做 20 个开发原型，按深度分档；选 stock（部署配置、xhigh）通过率 30–70% 的档位，冻结生成器代码和参数。开发种子不复用，测试用留出种子。
- **统计功效**：
  - 按 [Miller 2024](https://arxiv.org/abs/2411.00640) 按题聚类，主指标在运行前登记。
  - 3 pp、80% 功效时约需 1,000 题。难度校准后不一致率更高，检出 5 pp 约需 400–700 题，按开发集实测的不一致率确定。
  - 每题 3 个种子，按题和题族做聚类 bootstrap。
- **判分器校验**：
  - 参考解 100% 通过，错误或变异解 100% 不通过。
  - 答案抽取对格式稳健。
  - 判定分三态：通过、失败、未知。未知按未通过计。
- **对照臂**（采纳 GPT §6.1）：
  - stock xhigh、stock low；
  - stock 带验证器换种子重试、stock 带错误反馈修复、stock 加大思考预算（同墙钟）；
  - T2、T3。
  - 报正确率、每分钟正确数、P50/P95 时间。

### 4.3 两个用途

- **L5 的质量门**：F1–F3 与 F6 各取固定种子的小子集，greedy 加采样，一次约 1 小时 GPU。
- **Q 阶段的主测题**：完整的校准集。

**排期**：生成器、判分器和校验都在本机或 4090 的 CPU 上完成，与 L 并行。用 GPU 跑 stock 校准安排在 L5 之前。

## 5. Q 阶段：Loop Qwen（L 退出后）

| 步 | 内容 | 继续的条件 |
|---|---|---|
| Q1 | 在校准集上重测 v2.2 的 T2/T3，对照 §4.2 的全部对照臂，同墙钟预算。预计 600 题 × 3 种子 × 6 臂，约 30–40 GPU 小时 [推断] | 至少一个题族上，T2/T3 比同时间最强对照净多 ≥3 pp，配对区间下界 >0，并且这个题族能在生成前识别出来 |
| Q2 | 有信号时：<br>• 归因（GPT §4.3）：模板对齐，H-S 与高精度的 ΔNLL，路由翻转<br>• 再决定是否给循环路径补 graph 和草稿（现在不走 graph、不带草稿、每 token 慢 1.9 倍） | 归因能定位，且工程收益能用 §2 的算术说清楚 |
| Q3 | 结构研究（GPT §5.3 A/B/C）：深教师浅执行、短核心、条件执行 | 需要训练算力，见 §6 |

没有信号就停掉 adapter 这条线，记入台账。旧的 244 题只作回归用，不再拿来报告提升。

## 6. 需要你决定的事（附建议）

1. **改数值的优化（A′/B）能否进生产？** 建议：允许，条件是过原质量门和 §4.3 的质量子集，且端到端收益 ≥5%。理由：plain 和 verify 都有一部分缺口只有改求和顺序或精度才拿得回来，比如少 block 的 GEMV 和 HC f32 流。
2. **G4 / Colab。** 建议暂不启动。L 阶段和 Q1 都不需要它；Q3 要训练时再议，到时附预算。
3. **GPU 窗口。** L 阶段要反复停生产，每次 10–60 分钟，按已授权的方式启停。建议：如果有不能停的固定时段请告诉我，其余时间我自己排。
4. **F5 的代码来源。** 建议用生成器合成加变异，不用任何私有仓库。

## 7. 证据、复算与未验证项

- **字节统计**：[q4_byte_census.py](../../ledger/tools/q4/q4_byte_census.py)，结果见 [census.json](../../ledger/tools/q4/results/q4_21f_20261209/byte_census/census.json)。4090 上只读头文件，没有动生产。
- **GPT 复算**：`python3 -IB docs/Qwen4_4090_Post_Iteration_20261213/replay.py`，在本机 Python 3.11 上数值全部吻合，只有浮点末位不同。
- **子代理读取的外部来源**：GPT 引用的 17 组全部存在。另有：
  - megakernel：[Hazy](https://hazyresearch.stanford.edu/blog/2025-05-27-no-bubbles)、[MPK](https://arxiv.org/html/2512.22219v1)、[Why Residency Can Mislead](https://arxiv.org/abs/2611.00495)、[Cohere MoE megakernel](https://cohere.com/blog/megakernels)；
  - [PDL 需要 CC≥9.0](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html)；
  - 评测方法：[Hochlehnert 2025](https://arxiv.org/abs/2504.07086)、[Reasoning Gym](https://arxiv.org/abs/2505.24760)、[LiveCodeBench](https://arxiv.org/abs/2403.07974)。
- **[待验证]**：
  - NInfer 的数字都是作者自报，测试条件不一，L0c 在我们卡上复测。
  - verify 的专家并集、spec 和 prefill 的下限都是估算，L0a 用 ncu 定准。
  - cuBLASLt 560 TOPS 来自论坛，L0b 在我们卡上复测。
  - v2.2 是否开启 per_pass。
- **排除项**：
  - 有项目声称能"解锁" 4090 的张量吞吐，需要改驱动和固件，违反"不能动驱动"，不考虑。
  - KV4 与 >200K 上下文仍不做。
