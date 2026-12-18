# GPT 循环联合优化方案（20261204）的核实与并入

**结论**：方案的主线有两条，跨遍共享远历史 KV（R4）和可共享性训练（BeNice 式）。在本项目的目标下（单会话、≤200K、追求 4090 单请求极限速度），这两条只省显存，不省时间，所以不排进提速队列。方案里能直接带来时间收益或几乎零成本的部分，按下面的顺序并入：

1. T58：深度信号测量。约 30 min GPU，已在 07。
2. 逐 visit 的精度敏感性：用 queue c 的探针数据做事后诊断，零 GPU。
3. 降深 prefill：新增 R17，先离线估上界和质量。
4. T24 的算术次序约束。
5. 方法学规则：三臂草稿驻留口径、anchor / bonus 回归表、`ju_gate_*` 命名。

JU01–JU05、JU07–JU09 登记到 R4 / T52 / R8 名下，并写明重开条件。当前队列（o → a → b → c）不改。

- 原文：[方案 `2aefdf5`](https://github.com/lkyprogramer/CodexGame/blob/2aefdf52b34ddfaddf7cae12d2981a0623b4c41b/docs/Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md)，共 1897 行，已全文读完。
- 论文和源码的核实由子代理完成，原文和源码下载到控制机。我抽查了以下关键引文和行号，与子代理的报告一致：BeNice 附录 C 的原句和 §5.3 的 “simulated”、Fixed Points 的 1482 ms 和 “2+2R”、vLLM `attention.py` 的 L177–179、L276、L325–326。
  - [BeNice](https://arxiv.org/abs/2610.31633) v1，及作者仓库 [sandyresearch/parcae](https://github.com/sandyresearch/parcae) `4b86c2a`。
  - [Fixed Points](https://arxiv.org/abs/2610.06833) v1，及 [ifm-ai/xllm-loop](https://github.com/ifm-ai/xllm-loop) `755c7b3`。
  - [vLLM PR #69028](https://github.com/vllm-project/vllm/pull/69028) head `eb7981b`。
  - [Huginn](https://arxiv.org/abs/2502.05171) v2 §6。
- 标注：[读] 表示直接读到；[实] 表示在本项目代码或记录里核对过；[推] 表示推断，待验证。

## 1. 方案的快照已过期

方案以 fork main `7bdc123`、Lab `57da11e`（v3.0.133）为准。之后的变化：

| 项 | 方案写的 | 现状（v3.0.147 + queue o） |
|---|---|---|
| K22 顺序 | N2 FAIL；j(H) → l(I) → m(N3) → N2b | H 判 NO_BENEFIT。I 已 PASS 并合入（main `06a8500`）。N3 判 NO_BENEFIT，改做 N3L（只在 KV8 上开）：第 1 步 KEEP，G2 PASS，flip 检查 PASS（12-04 01:29Z），正在合入（`1c8787f`）。N2b 判 NO_GO，改做 N2c（NVFP4 每 32 个 k 回写一次）：G2 和 num-4L 都 PASS，在 queue a 合入（`23b9c11`）。N4 在 queue b。K22-A 2a 第 0 步在 queue c |
| §11.1 半精度累加 | “不默认启用半精度累加” | 已改为过门后默认启用：N3L 用于 KV8 注意力的 PV，N2c 用于 NVFP4 GEMM |
| §14.1 sidecar 移植基线 | 当前 main `7bdc123` | 若要做，应移植到 queue a 合入后的 main（`23b9c11`）。f16 累加的默认值会改变数值，所以 B0 / FT / SH 三臂必须用同一个整合后的二进制（与方案的要求一致） |

## 2. 方案中关键事实的核对

| 主张 | 核对 |
|---|---|
| probe 拒绝读 KV8 | [实] 是。`inkling.rs:1399–1400`（`06a8500`）会报错 “probe: KV8 caches are not readable as f16”。K22-A 2a 的探针（`eca061b`）也是在 f16 cache 上模拟 e4m3，没有读真实的 KV8 |
| 草稿要求 `taps[3] == n_slots` | [实] 是。`inkling.rs:1090`，R1 / R2 会被拒绝 |
| sidecar `1568a9c` 存在 | [实] 是，在 `origin/lpw-sidecar` 上（“LPW Q / O LoRA sidecar (ASTRAL_LORA)”） |
| 附录 A 的容量 | [实] 复算一致：每行 2112 B，8 份时 3.2388 GiB，4 份时 1.6194 GiB（capacity 205824） |
| vLLM shared 模式依赖 chunk | [读] 每个 pass 先把当前 chunk 的 K/V 写进同一个 cache，再做 attention（`attention.py` L177–179、L276、L325–326、L448–477）。所以同一 chunk 内读到的是第 r 遍，更早的 chunk 读到的是最后一遍。另外两点：共享覆盖全部 core 层（包括滑窗层），conv 状态按遍独立。测试（`test_model.py` L162–172）只覆盖“单 chunk、4 层 dummy 权重、prompt logprobs”。这与本项目 v3.0.40 给 R4 定的固定 W 语义一致，方案这一点是对的 |
| shared 模式的前提 | [读] 需要 checkpoint 的 `is_varloop`（`configs.py` L146–150）。[实] 本项目的 A4 就是 varloop 研究版（1–5 遍按 1:2:6:2:1 抽样中训练，再按 3 遍做 post-training，见 01 §2）。所以共享的先验应在 A4 上评估，不在 A1 上 [推] |

## 3. 核心判断：哪些是速度杠杆

### 3.1 跨遍共享 KV 不省时间

- [读] 三个来源一致：每个 pass 仍要计算当前 token 的 K/V，仍要读完整的前缀 KV。
  - BeNice 附录 C 写明每个 token 必须跑完全部 recurrence，才写入共享槽。
  - Fixed Points 的 terminal-KV 评估写明 “2+2R_dec block applications per incremental input”。
  - vLLM 每个 pass 都完整调用 attention。
- [读] BeNice 的吞吐实验是用 GLM-4.7-FP8 proxy 和 Mooncake trace 做的 **模拟** 服务负载，GPU 型号没写。收益来自内存省下后能多放请求：0.5 req/s 时与不共享持平，2 req/s 时吞吐 +23.6%。单请求没有提速证据。
- [推] 4090 单请求也不会提速。200K 的一个全局 bank 约 435 MB，远大于 72 MB 的 L2；同一 token 的三遍之间隔着整个 core 的 MoE 权重流，读同一个 bank 也复用不到 L2。
  - 唯一的计算节省是 C 臂（FirstPass）跳过 2 层 × 2 遍的 K/V 投影和卷积，量级 ≤1%–2%。
- [实] 当前也没有显存约束在拖慢速度。T44 在 200K KV8 下，DFlash2 和 DSpark 都能运行，峰值 23564 / 24048 MiB（07 T44 记录）。省下的约 1.6 GiB 只有在以下情况才有价值：容量上限放宽到 200K 以上（用户已禁止）、多会话（不在范围内），或某个新加速方案需要显存余量（目前没有）。

**结论**：R4 保留为容量和研究线，不排进提速队列。

### 3.2 可共享性训练只是共享的修补

- [读] BeNice 的效果依赖随机深度预训练：静态深度训练的模型共享后 ΔPPL 为 +1.3～+3.1。验证只做到 ≤1.3B 的 dense 模型。
  - LoRA 版（BeNice†）只调循环块第一层的 W_K / W_V，rank 8，可训参数 41K–49K，用 65M token。
  - 未训练时：Ouro 1.4B 的 Core 从 54.57 掉到 25.17，Parcae 1.3B 掉 7.40，Huginn 3.5B 近无损。
- [推] Inkling 只有 3 遍，还有逐遍的 controller message 和 conv，比论文的设定更危险。不过 A4 是随机深度训练的，满足论文的前提。

**结论**：JU07 / JU08 设为 DEFERRED。重开需要同时满足三条：
- R4 未训练的 B / C 臂在 A4 上有可修复的差距；
- 有真实的容量需求；
- LPW H1 已结案。

### 3.3 降深才是真正的时间杠杆

- [读] Fixed Points 只测了 prefill（8K，batch 8，GPU 未写）：
  - teacher R=5 为 1482 ms；R=3 为 1056 ms，平均分 −1.6；蒸馏 prefill 为 830 ms（1.79×），平均分 −4.5。
  - R_pre > 5 时对 log-PPL 的影响 ≤0.01，decode 深度更重要。
  - 前提是 terminal-KV 加 learned depth prior 的训练；固定深度训练的模型共享后，1.6B 的 GSM8K 从 50.64 掉到 21.23。
- [读] Huginn 的 early exit 用 KL < 5e-4 退出，缺失的 KV 用最深一层可用的 KV 代替。MT-Bench 5.56 对 5.66–5.69，没有墙钟数据。
- [推] 对 Inkling：prefill 降到 R2 时 visit 从 48 降到 36，约 −25%。按 T44 的 200K prefill 60.9 s 计，上界约省 15 s。是否成立取决于质量。decode 降深则要与 R3 + 草稿比较：草稿 taps 要求 48 个 visit，而 T58 已记录 “R2 plain 低于 R3 + DSpark”。

**结论**：
- **T58 提前**：作为 K22 线之后第一个非 K22 的 GPU 项。
- **新增 R17**：降深 prefill 的上界加质量估算。分三步：
  1. 零 GPU 的上界：按 visit 拆分 prefill 时间，用 K22 合入后的 profile。
  2. 构建：prefill 用 `ASTRAL_PASSES=2`，第 3 遍的 KV 和 conv 用第 2 遍的值代替（Huginn 式），decode 用 R3。
  3. 质量：在 A4 和 A1 上各做 num-4L 式的 KL 和 needle 检查。
  - 只研究，不改默认值；属于 N2 类新目标，不能冒充原目标。

## 4. JU 任务的映射（不另建平行总计划）

| JU | 归属 | 处理 | 理由 |
|---|---|---|---|
| JU00 合同与映射 | 本文 | 映射已完成（即本文）。`contract.schema.json` / `verify_receipt.py` 等第一个 JU 类 GPU 任务排上时再写 | 没有使用方的基础设施先不建 |
| JU01 CPU oracle | R4 第 0 步 | NOT_RUN，控制机空闲时做 | 就是 R4 原定的“逐 token 因果参考”；纯 CPU |
| JU02 KV8 探针 | T15 扩展（新增 R4 前置） | NOT_RUN，跟随 R4 | 只有 JU05a 需要。e4m3 解码沿用 `eca061b` 的 `probe::e4m3` 及其单元测试 |
| JU03 显式映射 | T23 | 不变 | T24 依赖它 |
| JU04 固定 W 共享 | R4 B 臂 | 不变，增加前置条件：A4 的 R4 先导质量有信号 | 容量线 |
| JU05a / b 敏感性 | R4 | 跟随 JU02 / JU04 | 同上 |
| JU06 T58 扩展 | T58 | **提前**，见 §3.3 | 唯一低成本的深度信号；v3.0.115 已加的“R2 时线上可见的隐藏态变化”列就是 JU06 的在线信号 |
| JU07 / JU08 训练 | T52 / R4 | DEFERRED，重开条件见 §3.2 | 无速度收益；H1 未结案 |
| JU09 拓扑 × 精度 | R8 / T44 | DEFERRED，跟随 JU04 | 依赖 shared runtime |
| JU10 新目标精确 spec | T45 / T50 / R7 | 有新 target 时再做 | 同上 |
| JU11 T24 | T24 | 不变，加 §5 的算术次序约束 | 速度项，≥3% 门 |
| JU12 任务采用 | T59 / T60 | 不变 | 已在执行 |

## 5. 零成本并入的方法学规则

1. **逐层 / 逐遍的精度敏感性**（方案 §9.4）：queue c 的 `qk_sim` 在每个全局 visit 都出数。2a 第 0 步出结果后，按 visit（层 5 / 11 / 17 / 23 × 遍）拆分 KL 和输出误差。
   - 这只作诊断，不改冻结判定。
   - 若整体 NO_GO 但某些 visit 明显更稳，记成 2a 的分 visit 候选，必须重新冻结合同。
2. **controller 算术次序**（方案 §11.3）：T24、K22 等融合要保持 `(cur − tanh(f)·cur) + tanh(g)·msg` 的运算次序，pair RMS 分别归一化。改了次序就按数值变化走 G2。
3. **草稿三臂口径**（方案 §12.4）：今后凡涉及草稿的速度报告，都区分三种情况：不加载草稿、草稿驻留但关闭投机、草稿驻留且开启投机。并写明共同可容纳的长度。
4. **anchor / bonus 回归表**（方案 §10.4–10.5）：任何改变 cache 提交语义的候选（R4、T61），验收都要覆盖 verify 行数 1–8、接受 0 / 部分 / 全部，以及 W−1 / W / W+1、chunk 和容量边界。只用 T45 的 `t45_sha.sh` 不够。
5. **gate 命名**：JU 类结果字段用 `ju_gate_0…5`，不与现有 G1 / G2 / G3 混用。

## 6. 未核实 / 待验证

- BeNice 的服务实验用的 GPU 型号和卡数，论文正文和 LaTeX 源里都没有。
- Fixed Points 速度实验的 GPU 型号未写（用了 FA3，可能是 Hopper）[推]。
- §3.3 的降深 prefill 上界（约 −25%）是按 visit 数推出的，没有实测。全局 visit 在长上下文里更贵，所以实际比例要按 profile 拆分 [推]。
- A4 上跨遍共享的未训练质量，没有任何 Inkling 实测。
