# Qwen4 权重量化迁移方案评估（GPT 20261208）

v3.0.248 · 2026-12-08。评估对象：[Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md](https://github.com/lkyprogramer/CodexGame/blob/15e8bfc2c06c54998a5000ff5c11a7a4950e0a34/docs/Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md)（下称"方案"）。用户要求：优先评估这个方案，先测 IQ3_S；质量没有问题或没有明显下降，就作为后续测试基础。

本文第 4 节的质量门写于 F0 试点出结果之前（本提交时 IQ3_S 仍在下载），F0 的数字见第 8 节，后补。

## 0. 结论

1. **方向成立。** 只换 routed experts（方案的 H 路线）是目前唯一能释放多 GiB 显存的手段：IQ3_S 版专家 payload 12.22 GiB，比 RadixArk NVFP4 的 16.88 GiB 少 4.66 GiB；IQ3_XXS 版少 5.60 GiB [事实，按 GGUF 头与分配表计算，与方案一致]。作为对比，FP8 block keys 只省约 0.18 GiB，M4-A2 已省约 0.5 GiB。
2. **H 路线的来源前提基本成立，不需要走完整 GGUF 导入（F 路线）。** 理由：
   - GSQ 逐个张量量化，RCO 只选类型 [事实，模型卡与 GSQ / RCO 代码]；
   - 公开历史中专家只有一个 BF16 版本 [事实，Qwen 仓库专家 shard 的 LFS sha256 未变]；
   - layer 5 数值抽查方向、编号、gate / up 顺序都对得上，负控制有效 [事实，子代理 Range 抽查]。
   4090 上覆盖 layer 0 / 1 / 2 / 39 的正式核对正在运行。
3. **质量是唯一的真未知数。**
   - IQ3_S 逐权重误差约为 NVFP4 的 2.8 倍 [事实，抽查]；同类模型上 IQ3 级的 KLD 约为 4-bit 的 2.5 倍 [事实，Unsloth Qwen3.5-35B-A3B 表]。
   - 上游五项任务的噪声约 ±2 分，分不出 1–3 分的真实下降。
   - 所以必须本地测：llama.cpp 上的 F0 试点已排队，引擎内 H-S 实现后再按第 4 节的门判定。
4. **主要收益是显存余量，不是单 token 速度** [推算]：
   - decode 每 token 读的权重中，稠密约 2.5 GB、专家约 0.56 GB；换成 IQ3_S 后专家约 0.41 GB，带宽上限约省 5%。IQ 解码的 ALU 更重，实际可能持平。
   - 余量的用处：200K 带草稿可用 tmax 1024–2048（现在 tmax 512 只余 256.5 MiB），能放下 CUDA Graph、更宽的 verify，以及 Loop 的额外状态。
5. **方案的质量门要改。**
   - 方案 §8.4 照搬 E1 的 C1 门：pooled NLL 比值上界 ≤ 1.005、分组 ±1%、每 token ΔNLL ≤ 0.02。这组门是为 kernel 数值变化设计的；3-bit 权重即使任务分数不变，NLL 也几乎必然超出 [推断]。
   - 建议改用第 4 节的门。**需要用户确认。**

## 1. 核实范围

- **方案**：全文 976 行通读。
- **ISTA 模型卡与分配表**（`44ffdcf`）：
  - Hub API 给出的文件大小与 sha256：IQ3_S 16,613,949,728 B，`4177fa74…`；IQ3_XXS 15,537,914,144 B，`6c9edd5e…`。
  - IQ3_S 第一个文件头（自写只读解析器 [gguf_head.py](../../tools/q4/gguf_head.py)）：911 个张量，`split.tensors.count` 912。routed experts 共 120 个张量：IQ3_S 91、IQ3_XXS 16、IQ2_S 5、IQ2_XXS 4、IQ1_M 2、IQ2_XS 2。同层 gate 与 up 同类型。MTP 层另有 3 个 Q4_K 专家张量。
  - 头中带 imatrix 元数据（`calib_qwen4-35b-a3b.tokids`，1000 chunks）。
- **GSQ / RCO**（子代理）：论文 arXiv 2604.18556、2605.00649，代码 IST-DASLab/GSQ `03fc164`、RCO `9a1e09c`。
  - GSQ 用 Gumbel-Softmax 学每个权重的格点与分组 scale，目标是层或块的输出重建；逐层顺序校准。
  - RCO 只在 bpw 预算下为每个张量选类型，目标是对 BF16 teacher 的 KL。
  - 两者都没有 Hadamard、旋转、置换、缩放迁移或 norm 折叠。
  - 生成 i-quant 的生产流水线没有公开 [未核实]。
- **qwen4_fast `3b5085ec`**（子代理）：
  - 没有 4090 数据，没有 IQ3_S 数据，用的是第三方 Uncensored IQ3_XXS。
  - 3090 上 240K（INT8 KV）prefill 4,305 tok/s，T=1 step 6.32 ms。
  - 质量只有 HumanEval-164（149–150）与 GSM8K-200（196）。
  - QSA top-k 是 256 桶近似；部分稠密 prefill 用 FP16 累加；"512K / 1M" 两行实为 32K prompt。
  - 可借鉴：IQ 解码表放全局内存而非 `__constant__`；verify 分组让 spec 与 nospec 逐位一致；prefill 按 64 token 工作表配合 INT8 tensor core。
- **本 Lab 已有资产**（这些方案都没提到）：
  - llama.cpp `1579b02` 与 `xm-llama-score`（XM-00c），可直接给官方 GGUF 打逐 token NLL。
  - XM-02 已在同一批 E1 job 上给 UD-Q4_K_M 打过分。
  - 官方 BF16 checkpoint 的 5 个 shard 在本地，含 layer 0 / 1 / 2 / 39 的专家，可作数值锚点。
- **本引擎代码**（`q4-m0` `3d74c59`）：
  - `ExpertFormat` 只有 `Nvfp4PerExpert` 与 `Bf16Fused`；`GemvType` 只有 F32 / BF16 / Q8_0 / NVFP4。
  - `GgmlType::layout` 不认识 6 种 IQ 专家格式，`dequantize` 也不支持它们。
  - `Load::experts` 只读 `weight`、`weight_scale`、`weight_scale_2`，不读 `input_scale`。所以 R0 在本引擎里是 NVFP4 权重配 f32（decode）/ f16（P1 prefill）激活，不是 RadixArk 原设的 W4A4 [事实]。

## 2. 方案中站得住的部分

- 字节账：R0 18,119,475,200 B，H-S 13,119,782,912 B，H-XXS 12,108,955,648 B，6 种专家格式与张量数都与 GGUF 头一致。
- "GSQ-RCO 不是运行时格式"；官方分数用 BF16 PLE；IQ3_S / IQ3_XXS 的 98.4% / 100.2% 处于噪声内。
- 不能把量化权重展开成 FP16 常驻；只替换专家内部，保留路由、排序、工作表、StateTxn。
- 暂停 NVFP4 专属的新调优；FP8 block keys 降为次要。
- qwen4_fast 的近似 top-k 与 FP16 累加不能照搬。
- 研究底座的余量目标 ≥ 4096 MiB。按推算，200K 带草稿、tmax 128 时可余约 5.3 GiB，tmax 1024 时约 4.7 GiB [推算]。

## 3. 需要纠正或补充的地方

1. **F0 几乎零成本。**
   - 方案假设要新建 llama.cpp 并下载 41 GB 的 BF16 n-gram 表。
   - 实际上可以直接用现有的 `xm-llama-score`，并借用 UD-Q4_K_M 的 IQ4_NL n-gram 表：两个资产的分片布局相同，两边用同一张表，对比只差第一个文件。
   - 这比方案的 F0 更适合做第一步质量信号，并且不需要先写任何 IQ kernel。
2. **跨引擎偏差已经量过。** UD-Q4_K_M（llama.cpp）对 R0（本引擎，arm k）在 283 个 E1 item 上的 pooled NLL 比值为 0.9975，95% 区间 0.9961–0.9989。跨引擎、跨资产的偏差小于 0.3%，E1 有足够分辨力。
3. **质量门**：见第 0 节第 5 条与第 4 节。
4. **来源门可以前移结案**：前提已有直接证据（第 0 节第 2 条），4090 上的 [qm_lineage.py](../../tools/q4/qm_lineage.py) 只是补全覆盖面。
   - 覆盖：IQ2_XXS（L0、L2）、IQ1_M（L1）、IQ2_S（L2 down）、IQ3_S（L39）。
   - 本地 BF16 没有的格式：IQ3_XXS、IQ2_XS。由 CPU oracle 对 gguf-py 的逐块比对补齐。
5. **激活数值要单独控制。**
   - R0 在本引擎是 NVFP4 权重配 f32 / f16 激活。H 的第一版应沿用同样的激活处理（decode f32，P1 prefill f16），让 H 对 R0 的差别只来自权重。
   - llama.cpp 与 qwen4_fast 用 Q8_1 / INT8 激活，那是之后单独立项的 C1 优化。
6. **M4-C D0** 方案登记为"`c1ab288` 未见结果"。实际是第一次构建失败（`mma_f16` 重复定义），`3d74c59` 已修复，正在跑。

## 4. 建议的质量门（写于 F0 结果之前；2026-12-08 用户确认，含 §8 的长文档修订，已冻结为 H0）

**用途**：决定 H-S（或 H-XXS）能否成为后续测试和优化的底座，即"研究底座"。服务默认切换另需任务级非劣（方案 §8.5），后做。

**参照**：R0 arm k（M2a 的 E_k、N_k、N200_k）。H 的二进制先重跑 R0 臂，与 M2a 逐 item 相同，再作参照，做法同 D0 的 N0。

| 项 | 门 | 说明 |
|---|---|---|
| E1（283 item） | pooled NLL 比值（H / R0）的 95% bootstrap 上界 ≤ **1.020**；8 个分组的比值各自 ≤ **1.030** | 比值不是 PPL 比；继承 `q4_nll_compare.py`，2000 次，seed 17 |
| 长文档 NLL | 5 个 bin（到 126,976）与 200,704 各自 ≤ **1.020**（v3.0.250 建议修订为 ≤ 1.040，见 §8） | 真正的长上下文 |
| needle | 现有 28 个 H 用例（32K–200K）全部找到 | |
| 正确性 | 6 种格式 × 4 条路径（decode、verify 分组、P0 排序、P1 mma）对 CPU oracle 的 selftest；a1 / a2 / a3 / l 与 204,800 的 spec 与 plain 逐 token 相同 | CPU oracle 先对 gguf-py 逐块相同 |
| 容量 | 200K 带 DFlash2、tmax 128 的结束余量 ≥ **4096 MiB**；报告实测值 | 方案 §4.3 |

- **阈值含义**：1.02 指每 token 平均多 2% nats，大致相当于 Q4_K_M 对 BF16 的量级；E1 的分辨力约 ±0.15%。
- **备选**：严格选项 1.010（相当于"和 4-bit 一样"），宽松选项 1.030。**我推荐 1.020**：比 C1 门宽，以容纳 3-bit 的固有损失；又能拦住"明显下降"。
- **失败时的处理**：
  - 差得不多（≤ 1.03）：先看 H-XXS 是否更好；再看把最敏感的层恢复为 NVFP4（H-protected，新的资产身份，只在开发集上选层）。
  - 差得多：结案，保留 R0。
- **F0 的继续条件**：F0 只探索、不判定，用来决定要不要投入实现。官方完整 GGUF 的稠密层也是低位（IQ4_XS–Q6_K），所以门放宽：F-S 对 R0 的 E1 pooled 比值 ≤ 1.03 即开始实现 H-S。

## 5. 实施计划（H 路线）与工作量 [推算]

| 阶段 | 内容 | 位置 |
|---|---|---|
| H0 | 冻结第 4 节的门（用户确认后） | 控制机 |
| H1 | CPU oracle：从 ggml（MIT）移植 6 种格式的解码与码表，fixture 由 4090 上的 gguf-py 对真实张量生成，要求逐块相同；GGUF 专家加载，新的 `ExpertFormat`，每层 `gate_up` / `down` 的类型描述，arena 上传，显存账本 | 控制机写，4090 测 |
| H2 | GPU：解码模板加 4 条路径。decode 用 f32 激活、每行固定的 f32 加法顺序；verify 分组与 P0 排序沿用同一顺序，保证 spec 与 plain 相同；P1 把 tile 解码成 f16（码值乘子块 scale 前都是精确整数），f16 mma 加每子块 f32 scale | 4090 构建与 selftest |
| H3 | 第 4 节的质量运行；容量；速度对 R0-C0 | 4090 GPU |
| H4 | 用释放的显存：tmax 1024–2048 带草稿、CUDA Graph、更宽 verify（M4-A3 及以后） | 之后 |

H1 + H2 估计 2–4 个工作日，主要耗在远端构建与测试的往返上；H3 约半天 GPU。IQ1_M、IQ2_S、IQ2_XS 有双 scale 或偏移，需要单独的样本和负控制。

## 6. 性能预期 [推算]

- **decode**：专家读取从约 0.56 GB 降到 0.41 GB。当前 7.4 ms/token 约占 41% 的峰值带宽，并非纯带宽受限，预期变化在 0 到 −4% 之间。
- **prefill**：MoE 占 65K（tmax 1024）kernel 时间的 16%。tmax 1024 时每个专家每块平均只有约 32 个 token，IQ 解码不易摊薄，初版可能比 NVFP4 慢；tmax 2048 时每块约 64 个 token。
- **主要收益**：200K 带草稿时能从 tmax 128（prefill 103 s）或 tmax 512（余量不足）升到 tmax 1024 以上。不带草稿的 tmax 1024 实测为 58.3 s。

## 7. 风险与未覆盖

- 本引擎内 H 与 llama.cpp 内 F 的权重不同，稠密精度也不同，F0 不能当作 H 的 oracle。
- 6 种格式中任何一种解码出错都会污染每个 token；IQ1_M 只出现在 L1，但每个 token 都经过它。
- R0 的 PLE 是 FP8，ISTA 测分用 BF16，F0 用 IQ4_NL，三者不同；F0 内部两个资产共用同一张表。
- 任务级质量（代码、工具、中文、长上下文任务）尚无本地数据，是服务默认切换的前置，不是研究底座的前置。

## 8. F0 试点结果

- 来源核对（v3.0.249）已完成，结果见 07 的 Q4-17Q 一节与 [lineage.txt](../../tools/q4/results/qm_f0_20261208/lineage.txt)：router 逐位相同，专家编号与 gate / up 顺序一致。前 3 层的 gate / up 是 IQ2_XXS / IQ1_M，对 BF16 的相对误差为 0.38 – 0.53。
- QE（haschka/qe）调研的结论与对 H 路线的输入见 [qe-review.md](qe-review.md)。
- **IQ3_S 的 NLL 结果**（v3.0.250；[cmp](../../tools/q4/results/qm_f0_20261208/IQ3_S_cmp.txt)；llama.cpp `1579b02`，官方完整 IQ3_S GGUF + UD-Q4_K_M 的 IQ4_NL n-gram 表；只探索，不判定）[事实]：

| 对照 | E1 pooled（95% 区间） | E1 分组范围 | 长文档 5 个 bin pooled | 200,704 |
|---|---|---|---|---|
| F-S 对 R0（283 item，跨引擎） | **1.00558**（1.00349 – 1.00786） | 1.0008 – **1.0202**（e1s/java），e1s/en 1.0101 | 1.00572（单个 bin 0.9946 – 1.0227） | 1.01570 |
| F-S 对 UD-Q4_K_M（299 item，同引擎、同 n-gram 表） | 1.00764（1.00569 – 1.00994） | 0.9997 – 1.0231（e1s/java） | 1.00345（单个 bin 0.9912 – 1.0252） | – |
| 参照：UD-Q4_K_M 对 R0 | 0.99753（0.99614 – 0.99889） | 0.9946 – 1.0015 | 1.00227（单个 bin 0.9913 – **1.0255**） | – |

- **读法**：
  - 完整 IQ3_S GGUF 比 R0 每 token 平均多约 0.56% nats，比同引擎的 UD-Q4_K_M 多约 0.76%。
  - 代码最敏感（Java +2.0%），中文几乎不变（0.1 – 0.5%）。
  - F-S 的稠密层也是低位（IQ4_XS – Q6_K），而 H-S 保留 R0 的 Q8_0 稠密层，所以 H-S 预计更接近 R0 [推断]。
- **对照第 4 节**：
  - F0 的继续条件（E1 ≤ 1.03）满足，开始实现 H-S。
  - E1 的建议门（上界 ≤ 1.020、分组 ≤ 1.030）F-S 本身已满足。
  - 方案 §8.4 继承的 C1 门（上界 ≤ 1.005）F-S 不满足；H-S 能否满足待 H3 实测。
- **长文档门的修订**（v3.0.250，在 F0 结果之后，已公开标注）：
  - 第 4 节原写"5 个 bin 与 200,704 各自 ≤ 1.020"。修订依据是两个与 IQ3_S 无关的事实：
    - 同口径的 UD-Q4_K_M 对 R0 单个 bin 就达到 1.0255；
    - 5 个 bin 是同一篇文档 `t17` 截到不同长度，每个 bin 实际只有 1 个样本。
  - 每个 bin 1.02 的门连两个 4-bit 资产之间的差都放不下，起不到判别作用。
  - 修订为：长文档只作灾难性失效的防护，5 个 bin 与 200,704 各自 ≤ **1.040**，并加 needle 28 / 28。精度判别由 E1 承担，E1 的门不变。
  - 是否接受这次修订，与第 4 节的门一起由用户确认。

## 9. H-S 实现与 H3 结果（v3.0.254）

**结论**：只换专家为 ISTA GSQ-RCO IQ3_S 的 H-S 在 Astral 中实现完成，H3 正式门 PASS。它可以作为需要显存余量的后续探索（200K 带草稿、tmax 扩大、M4-A3 等）的研究底座。代价是 decode 比 R0 慢约 12%、200K 带草稿的 spec decode 慢约 24%，H2c 正在定位。

**实现**（fork `q4-m0`，已推送到 `9cc7ea3`）[事实]：

| 步骤 | 内容 | 与前一步的关系 |
|---|---|---|
| H1 | 6 种 IQ 格式的 CPU 解码（ggml 运算顺序） | 与 llama.cpp 逐位相同 |
| H2a | 每行一个 warp 的通用 IQ GEMV；`ASTRAL_Q4_EXPERTS_GGUF` 原样载入 GGUF 专家块 | — |
| H2b 第 1 步 | IQ 的 grouped 与 sorted kernel（每单元解码一次供 ≤ 4 个 slot） | 与 H2a 逐 token 相同（C0） |
| H2b 第 2 步 | P1 prefill 下 IQ 专家走 tensor core：f16 码值精确，每 16 元单元一个 k16 mma，部分和乘单元 scale | E1 对 H2a 为 0.99964（C1，可忽略） |

**H3 正式门**（契约 v3.0.253 运行前冻结；二进制 `9cc7ea3`，arm k + H-S；[判定](../../tools/q4/results/h3_gate_20261208/verdict.txt)）[事实]：

| 门 | 阈值 | 结果 |
|---|---|---|
| G1 E1 | 上界 ≤ 1.020，8 组各 ≤ 1.030 | pooled 1.00640，上界 1.00886；最高 java 1.02773 |
| G2 长文档 | 各 bin 与 200,704 ≤ 1.040 | 0.9938 – 1.0177；200,704 为 1.0121 |
| G3 needle | 28 / 28 | 28 / 28 |
| G4 selftest | 全过 | 288 / 288 |
| G5 spec == plain | S a1 a2 a3 l、L 204,800 | 全部相同 |
| G6 200K + DFlash2 余量 | ≥ 4096 MiB | 5300.5 MiB（R0 为 534.5） |

**性能**（同一二进制，背靠背或同一天的 R0 A/B）[事实]：

| 场景 | R0 | H-S |
|---|---|---|
| 权重字节 | 20.93 GB | 15.93 GB |
| prefill 65,536 / 204,800（tmax 1024） | 16.32 / 55.22 s | 17.72 / 60.62 s |
| plain decode（a1，短上下文） | 6.93 ms | 7.83 ms |
| L 204,800 带 DFlash2：prefill / plain / spec | 100.1 s / 8.16 / 4.83 ms | 109.2 s / 9.11 / 5.99 ms |
| S a1 spec（轮数） | 2.99 ms（36 轮） | 2.72 ms（28 轮） |

[事实，v3.0.255] 同一会话背靠背测时 plain decode 只慢 6.9%（65,536）和 2.8%（204,800），上表的 a1 与 L 两行是跨会话的数，偏大；IQ3_S decode GEMV 每次 20.0 µs，NVFP4 为 11.6 µs。[事实，v3.0.256] H2c 第 3 步（去 I2F，逐位相同）后，IQ3_S decode GEMV 13.8 µs，grouped verify 57.9 µs（快于 NVFP4 的 62.1）；200K 带草稿 spec 5.21 ms（R0 4.83）。下面是第 3 步之前的分析。[推断] decode 的差距来自通用 IQ GEMV（解码时逐字节读块、每单元查表）对比 R0 优化过的 NVFP4 decode kernel；第 1 步的 grouped kernel 只在 verify（2 – 64 slot）时共享解码。H2c 先用 nsys 量化各 kernel 的占比再定方案。

**容量换速度**（v3.0.258）[事实]：H-S 在 200K 带 DFlash2 时把 tmax 提到 1024，prefill 57.9 s（R0 在 tmax 128 为 100.2 s，余量只有 532 MiB），结束余量仍有 4,664 MiB，输出不变。这是 H-S 相对 R0 最明显的实际收益。

**主要剩余风险**：
- java 分组 1.0277 离门 1.030 只有 0.2%，后续任何数值改动（如 decode kernel 改用 f16 或 int8 激活）都要重跑 E1。
- 质量门只覆盖 E1、长文档 NLL 和 needle；对生成质量没有任务级评测 [待验证]。
- H-S 的 spec 接受率在短提示上更高、在 a3 上更低（62 对 53 轮），差异来自量化本身，未单独分析。

