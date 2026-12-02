# 12 月 2 日后续方案核实：状态提交、KV4、块扩散与同模型 kern（v3.0.81）

对象是 GPT 的 [后续方案](../../../Inkling_4090_State_Kernel_and_Diffusion_Followup_20261202.md)（报告提交 `316b683`）及其批次 [20261202_new1](../corpus/snapshots/20261202_new1/manifest.json)。两个只读子代理分别通读了下表的固定版本。我抽查了关键条目：社区 runner 的 `use_cache=False`、kern-inkling 的 18 项优化表、模型的头数配置，以及 Astral 预填注意力的 cp.async 用法。本轮没有下载权重，没有占用 GPU。复算脚本 [recompute.py](recompute.py) 只读本包文件，输出见 [receipt.json](receipt.json)。

## 1. 阅读范围

| 来源 | 固定版本 | 读到的范围 |
| --- | --- | --- |
| DiCALM | arXiv 2611.33919v1 | 全文 HTML：方法 §2、训练 §3.1 与附录 A、PARD 解码、表 1–3、附录 B、局限 |
| 社区块扩散 checkpoint | `summerAIO/Diffusion-Inkling-2-mini` `a9a1e96` | README、NOTICE、config、权重索引（只读大小）、`run_diffusion.py`、`block_diffusion.py`、`generation_limits.py`、requirements |
| KV4 | arXiv 2611.30027v2 | 全文：§3 指令预算、§4 设计、§6–8 内核与 vLLM、§9–10 与附录 G 的质量、附录 F |
| kv4-hopper | `37d7174` | README、L40S 与 A5000 的 FlashInfer CSV、`store_fp4.cu`、`decode_fp4*.cu` |
| kern / kern-rsi-demo | `c037bb1` / `1700a53` | `verify.rs`、`replay.rs`、`diff.rs`；`loop/check` |
| kern-inkling-2mini | `959c4ca` | README、`results/optimization-history.md`、`precision.toml`、`workload.toml`、`loop/score.py` |
| CUDA-Oxide proofs preview / Proofline | `32b93c1` / `d464f10` | README；`llm_moe.py` 的 GGML 类型表与 FP8 scale 计数 |

## 2. GPT 文档的数字核对

| 条目 | 结论 |
| --- | --- |
| DiCALM 的设置、平均 1.43× / 1.42×、最大 1.79×、IFBench 18.78 → 16.16 | 属实（表 1、表 3；平均复算 1.4257 / 1.4214）。补充：每次前向提交的 token 数（TPF）为 1.17–1.87（表 1），阈值 0.9 / 0.7 / 0.5 时为 1.60 / 1.83 / 2.25（表 3）。基线是不带投机的 HF eager AR。 |
| 社区 checkpoint 49.195 GiB、96 个 future_taps | 49.195 GiB 是索引的 `total_size`，13 个分片实际合计 52,818,433,728 B（49.191 GiB）。96 = 24 层 × 4（`post_attention_convolution`、`post_mlp_convolution`、`k_proj.sconv`、`v_proj.sconv`）。 |
| “精确底座 revision 缺证据” | 部分不对：NOTICE 写明上游 revision `fcd43a4…`，README 说只合并了 q 投影的 LoRA 并加入 future taps。训练数据、步数、LoRA 秩和任何任务质量数字确实没有。 |
| 社区按置信度跳位提交，论文取左侧连续前缀 | 属实。runner 用 `confidence_order=True, guarded=True`，跳位只在最左掩码右侧 12 位内且相邻猜测不重复时发生。全都不过阈值时，社区提交置信度最高的一位，论文提交最左一位。 |
| 社区 runner 是否复用前缀 KV | 不复用：每个去噪步整段重算（`block_diffusion.py:78`，`use_cache=False`，已抽查）。`BlockPrefix` 路径存在，但 runner 没有启用。 |
| KV4：1.22–1.76×、B1 1.01–1.05×、L40S 1.562–1.690×、0.2611 / 0.1596 ms、44 / 31 / 29、16 对 1 | 属实。补充：作者 CSV 的 L40S B=1 行中，NVFP4 对 FP8 为 1.26 / 1.52 / 1.59×（8K / 32K / 128K），这组数字不在正文里。v2 已撤回持续吞吐结论。 |
| kern 的 Verified 与差量检查 | 属实，但 sha256 只查格式（`verify.rs:505`）。“部分 ABI”只是参数个数和逐位 kind / dtype。 |
| kern-inkling 的 3.000× | 属实：加权 GPU 秒 33,093.2 → 11,032.1。workload 是 33 个场景，即 DSpark 8 行轮在 1 / 2 / 4 / 8 条序列下，加上 2048 token 的预填块。 |
| CUDA-Oxide v0.5.0、SM89 编译到 NVVM IR | 固定版本的 README 与 Cargo.toml 里都查不到（引用自旧回执 `20261202_cuda_rust`），**待核**。 |
| Proofline 把 GGUF 类型 40 按 F16 估算 | 属实。NVFP4 每 64 值占 36 B，按 F16 估会高估 3.56×，A1 的专家正是这个类型。 |

## 3. 能迁移到单卡单会话的部分

以下收益都是推断，依据见各条；数字来自 [receipt.json](receipt.json)。

### 3.1 长上下文预填的注意力（提前，并入 K22）

- **事实**：
  - T53 预填中位：2,048 为 314.3 ms，32,768 为 5,574.8 ms，130,944 为 30,030.4 ms（[prefill.txt](../../tools/t53/results/prefill.txt)）。
  - 32K 各 2048 块的 sync 为 311–366 ms（[trace_summary.txt](../../tools/t53/results/trace_summary.txt)）。
  - fork `43de30f` 的 `inkling.cu:1890–1891` 在 cp.async 提交后立刻 `wait_group 0`，即预填注意力没有流水。K13 / K22 早就记过这一点，仍未做。
  - 模型配置为 24 个 Q 头、8 个 KV 头，头维 128。
- **推断**：
  - 把块耗时超出首块的部分全部算作全局注意力，130,944 的平均块 469.2 ms，其中增长部分 154.9 ms，占 33%。线性外推到 204,800 约占 43%（按 f16 等价，没算 KV8 的解码开销）。
  - 折算全局注意力的吞吐，32K 约 103 TFLOP/s，130,944 约 86 TFLOP/s。4090 的 FP16 张量核（FP32 累加）稠密峰值按记忆为 165 TFLOP/s，待核。
  - 若注意力快 1.4×，130,944 的预填墙钟约 −9.4%；快 2× 约 −16.5%。
  - 长上下文请求由预填主导：K20 的 200K / 256 token 冷请求里，decode 收益被约 60 s 的预填淹没。所以这一项比任何 decode 注意力改动更直接影响长请求的整请求时间。
- **同模型参照**：kern-inkling 的 18 项改动里，预填注意力占 3 项，即 #2 两段 bulk+tail（−20.44%）、#8 SWA 预填 BF16 MMA 双缓冲（−10.79%）、#12 三级 FP8 SMEM 流水（−9.61%，SM120 上 246 TFLOP/s）。三项合计是其总降幅的约 40%。百分比是它自己的 workload 加权口径，不能搬到 4090。
- **处置**：K22 的“注意力流水”提前，并纳入 kern-inkling 的两段 bulk+tail 与多级流水作为参照设计。
  - 第 0 步：eager 加 nsys 测 32K 与 130,944 的预填，分出全局与 SWA 的注意力 kernel 时间及实际 TFLOP/s，约 15 min GPU。
  - 第 1 步：多级 cp.async 流水。累加顺序不变时，最终 logits 应逐位一致。
  - 门：130,944 的无探针预填墙钟 −5% 以上，且预填末位 logits 逐位一致，否则走 G2。
  - FP8 的 QK / PV（Ada 有 FP8 `mma.sync`）会改变数值，另列为第 2 步，第 1 步不做。

### 3.2 短上下文 decode 的小 kernel（K23 重定范围）

- **事实**：
  - K25 的 1K nsys（预填加 63 步 decode 的全部 kernel）里，`ink_mix` / `rms*` / `ctrl_*` 类共 11 种 kernel、17,232 次启动，占 GPU 时间 13.2%。
  - kern-inkling 的 #6（逐位一致的单遍、寄存器缓存 norm / AttnRes，−8.21%）、#11（单遍 loop controller 加双流小 T RMSNorm，−1.25%）、#14（投影权重拼接加双流成对 GEMM，352 → 132 次 GEMM / 步，−0.98%）、#18（4 流小 T cross-pass，−0.45%）都针对同一类开销。
- **推断**：这类 kernel 若减半，短上下文 decode 约 +3% 到 +6%。上界要用只含 decode 步的统计重算。
- **处置**：K23 第 0 步（零 GPU）改为以这四项为参照，用现有 K25 trace 列出 decode 步内可合并的链、每条链的启动次数与字节，算上界。达到 3% 才写原型，逐位一致的方案优先。

### 3.3 长上下文 decode / verify 注意力的张量核版（K18 后续，保持 DEFERRED）

- kern-inkling 的 #9（transposed-MMA 的 split-KV verify）与 #15（两段 bulk+tail、按 wave 定 split 数）可以在 SM89 上用 `mma.sync`、`ldmatrix`、`cp.async` 实现。PDL 与 Blackwell 的单指令 FP8→BF16 转换不可用，改用 `cvt.rn.f16x2.e4m3x2`。
- KV4 的位放置、写时重排与 FP8 `mma.sync m16n8k32` 都不依赖 Hopper。只有 TMA 生产者、mbarrier 与 wgmma 那部分需要 Hopper。
- 重开条件不变，另加一条：3.1 把预填降下来，或 KVX-01 的前缀复用、长输出任务让长上下文 decode 的份额足够大以后再开。理由是 K20 的教训。

### 3.4 KV4（保持 DEFERRED）

- **容量**：200K 上限是用户 2026-11-28 的决定，KV8 已覆盖到 205,824。
- **速度**：
  - 全局 K / V 改 4 bit 后，每行约 130 B 降到 72 B。推断 200K plain decode 上界 +20% 到 +25%。
  - 代价一：作者 120Ki 检索中 BF16 → KV4 掉 15 分。
  - 代价二：作者代码不支持投机。
  - 代价三：我们的 KV8 kernel 受在途加载数限制（K18 第 0 步），不是受解码指令限制，所以字节减半不会自动变成时间减半。
- **处置**：保留 GPT 的三步重开路径（先 K-only，再写时重排，最后跨 token 的 V scale），重开条件不变。

### 3.5 块扩散（DEFERRED，按代价模型预期无收益）

- **事实**：
  - T55 W 的短桶：plain 6.45 ms / token；DFlash2 k=7 一轮 14.60 ms（含起草）；burst 260.9 tok/s，即 3.83 ms / token。
  - 独立均匀 top-8 / 128 路由下，每个 visit 触达的专家数：8 行 51.6 个，32 行 111.8 个，128 行 128.0 个。
- **推断**：
  - 块扩散目标模型的一次去噪前向，至少相当于同行数的 verify。8 行前向约 11.7–14.6 ms，所以 TPF 要达到 3.06–3.81 才追平现在的 DFlash2。32 行块更贵。
  - DiCALM 在稠密小模型上报告的 TPF 最高 2.25，阈值降到 0.5 时 IFBench 也降分。
  - 它还改变输出分布，需要独立的任务质量证据，而社区 checkpoint 一个数字都没有。
- **处置**：DEFERRED。重开条件二选一：
  - 某个 checkpoint 有可信的任务质量，并且在 8 行以内的块上实测 TPF ≥ 4。
  - 作为草稿时接受长度超过 DFlash2（我们实测 k7 平均接受 2.64–5.19）。
- **真要做时可复用的规则**：左侧连续提交；活动块的 K / V 放 scratch，提交时因果重编码写入 KV8 / F16 / SWA ring。k / v 的短卷积带 future taps，块内 K / V 依赖未提交的行。每个 visit 记录专家并集。

### 3.6 状态提交（KVX-03a，并入 T55 的合入构建）

- **事实**：
  - GPT 的 CPU 回放验证了 35 组 (k, j) 的下标代数。
  - `astral_dsp_conv_commit` 只有 15 行（`dspark.cu:325–341`），fork 的 selftest 里没有它的设备级用例。
  - 端到端的 V8 / T45 对拍已经覆盖了自然草稿的部分接受。
- **推断**：T55 的 chance 截窗让每轮验证的 k 变化更频繁，在同一构建里补一个设备用例，成本最低。
- **处置**：fork 的 selftest 新增 `dsp_conv_commit` 用例。
  - 范围：k = 1…7、j = 0…k、两种通道宽，对照独立的后缀 oracle，另测连续两轮。
  - 负控：漏 anchor、整轮提交，两者都必须失败。
  - 成本：零额外窗口，selftest 只要几秒。
- **不做**：Lean / CUDA-Oxide 的新证明。Oxide 只覆盖它自己 Rust 方言写的 kernel，我们的是 nvcc C++；本轮的风险由 CPU oracle、设备用例与 V8 共同覆盖。

### 3.7 工具

- kern 的两个做法并入 T63-B 的设计备注：用基线 span 的输入回放候选，按 cubin 内容哈希做差量。我们的回执已经按二进制 SHA 绑定身份。
- Proofline 在支持类型 40 之前不用于 A1 的估算。

## 4. 排期（v3.0.81）

**当前计划不变**：T54k（运行中）→ T55c（队列 d）→ LPW03 T0 的 HF 重跑（队列 e）→ 记录与合入。合入包括 C1K，以及 chance 加 KVX-03a 的 selftest，各自先过 `t16_g2.sh`。

**之后的次序**：

1. **K22-A 第 0 步**：预填注意力的 eager nsys，约 15 min GPU，插在 LPW03 正式运行之前。
2. **T52 LPW03**：按 T0 选出的分支。
3. **K22-A 第 1 步**：过第 0 步的门才做。
4. **K23 第 0 步**：CPU，随时可做。

**合并关系**：

- K22 的注意力流水并入 kern-inkling 的 #2、#8、#12，以及 KV4 的 FP8 MMA 思路（列为第 2 步）。
- K23 并入 kern-inkling 的 #6、#11、#14、#18。
- K18 的张量核版并入 kern-inkling 的 #9、#15 与 KV4 的布局。
- KVX-03 并入 GPT 的状态提交卡。
- T63-B 并入 kern 的回放与差量做法。

**保持 DEFERRED**：K18 张量核版、KV4、块扩散。**不做**：Lean / CUDA-Oxide 证明、Proofline 估算。

全量语料库的批次同步按用户安排由 GPT 提交。本文用到的来源版本都已在 `20261202_new1` 登记，新增的只是本包内的 CPU 复算。
