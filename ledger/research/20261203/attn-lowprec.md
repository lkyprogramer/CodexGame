# KV8 全局注意力的低精度 QKᵀ / PV：SageAttention 系列核实（v3.0.145）

**结论**：K22-A 第 2 步（低精度注意力）要做的话，QKᵀ 选 INT8，不选 FP8：

- 文献在 4090 上的实测是：INT8 QKᵀ 精度最好、速率最高（f32 累加 f16 的 4 倍）。
- FP8 e4m3 的 QKᵀ 用 f32 累加时只有 2 倍，与 K22-N4 的 f16 累加同速，精度还明显更差。
- PV 可以进一步改成 FP8 输入加 f16 累加（4 倍），SageAttention 的实测比 f16 累加的 PV 快 32–48%。

这两步都要改 kernel 结构，先等 K22-N4（QKᵀ 改 f16 累加，queue b）的数据。

标注：**[读]** 表示原文 / 源码直接读到；**[推]** 表示推断；**[待验证]** 表示要实测。

## 1. 来源与阅读范围

精读由子代理完成，读的是 arXiv LaTeX 源码的最新版：

- SageAttention（2410.02367 v9）
- SageAttention2（2411.10958 v7）
- SageAttention2++（2505.21136 v3）
- INT-FlashAttention（2409.16997 v2）
- FlashAttention-3（2407.08608 v2）的 FP8 一节
- `thu-ml/SageAttention` main @ `cd00653e84f8ad2e456c71d8ce1a915b13a960f3`
- PTX ISA 9.5 的 mma 一节

所有来源都能访问。我按 commit 抽查了下列仓库引用，行号与内容都对得上：

| 位置 | 内容 |
|---|---|
| `csrc/mma.cuh:335`、`:376` | `mma.sync.aligned.m16n8k32.row.col.s32.s8.s8.s32` |
| `:535`、`:636` | `m16n8k32.row.col.f32.e4m3.e4m3.f32` |
| `:577` | `m16n8k32.row.col.f16.e4m3.e4m3.f16` |
| `:44`、`:50` | 编译守卫 `__CUDA_ARCH__ >= 890` |
| `csrc/qattn/attn_utils.cuh:30` | `S_FP8_OFFSET 8.807f`，即 log₂448 |
| `sageattention/core.py:148-149` | sm89 默认走 `sageattn_qk_int8_pv_fp8_cuda(pv_accum_dtype="fp32+fp16")` |

## 2. 与本引擎相关的事实

- **QKᵀ 的精度** [读]
  - SA1 Table 17 单看 QKᵀ（per-token，Unidiffuser 第 24 层）：INT8 的 cos 为 99.54%，E4M3 为 92.83%，E5M2 为 77.95%。
  - SA1 Table 2（Llama2-7B 与 Unidiffuser 平均），PV 都用 E4M3 时，INT8-QK 的相对 L1 为 0.0345，E4M3-QK 为 0.0607。
  - SA1 §4.3 选 INT8 有两个理由：精度更高；在 4090 上 INT8 matmul 比 FP8 快 2 倍。
- **K smoothing** [读]（SA1 §4.2）：K 减去沿 token 的均值向量后，每行 softmax 不变，开销小于 0.2%。不做的话，部分模型掉得很厉害（Table 18：per-token 62.24% → 99.47%）；Llama2 对此不敏感（Table 1）。
- **f16 累加的 PV** [读]（SA1 §4.4、Table 4/5）：与 f32 累加的结果相同。在 4090 上快 2 倍。这一条就是 K22-N3L 已经做的事。
- **FP8 PV** [读]（SA2 §3.3–3.4，代码 `attn_utils.cuh`）：
  - P 乘以 448 后转成 e4m3（用 `S_FP8_OFFSET` 在 exp2 里加偏移）。V 用 per-channel scale，并转置成 dim-major，每 16 个 token 内置换一次。
  - FP8 mma 的 f32 累加器在 Ada 上实测只有 13 位尾数（“FP22”）。所以每个 64-key tile 内先累加，再加到 f32 上（两级累加）。
  - SA2++ 在 64 个 key 内直接用 f16 累加。
- **4090 实测**（hd128，causal，32K）[读]：

  | 方案 | TOPS |
  |---|---|
  | FA2 | 161 |
  | INT8 QK + f16 累加 PV（SA1） | 322–325 |
  | INT8 QK + FP8 PV、两级累加（SA2-8b） | 432 |
  | SA2++（PV 用 f16 累加） | 476 |

- **长上下文** [读]（SA2 Table 14，H100，InfiniBench 262K）：SA2-8b 平均 43.06，全精度 43.05，FA3-fp8 41.53。
- **QKᵀ 用 f16 累加** [读]：上述来源都没有数据。K22-N4 直接测。

## 3. 映射到本引擎（K22-A 第 2 步的设计约束）

- **起点** [读]：
  - KV8 预填 kernel 每个 CTA 处理 1 个 Q 头 × 64 行，4 个 warp 各 16 行。K/V tile 每 64 个 key 反量化一次到 f16 smem；同一 KV 头的 3 个 Q 头各做一遍。
  - 相对位置偏置每行 16 个系数，放在寄存器里（`ra`、`rb`）。kernel 已用满 255 个寄存器。
  - K22-A 第 0 步在 130,944 测得 88.5 TFLOP/s，当时还没有第 1b 步的流水和 N3L。
- **INT8 QKᵀ** [推]：
  - K 存的是 e4m3，每个 (token, kv head) 一个 scale，所以要么每个 tile 把 e4m3 重新量化成 int8（第二次舍入），要么把 KV8 的 K 存储改为 int8（decode kernel 和 T44 都要重测）。
  - Q 按行或按线程组量化为 int8。K 的 per-token scale 在外轴，可以在 mma 之后乘进 logit。
  - 4 倍速率下，每条 m16n8k32 的 B fragment 读 256 B smem，16 行一个 warp 会碰到 smem 带宽上限。要像 SA 那样让一个 warp 处理 32 行来复用 B fragment；这又会和偏置系数抢寄存器，系数要改放 smem。
  - 做 K smoothing 时，每行的所有 tile 要用同一个均值向量。Inkling 有 sink logit，所以要把 q·μ 加回每个 key 的 logit，保持它与 sink 的相对关系。
- **FP8 PV** [推]：
  - V 的 scale 是 per-token 的，落在 PV 的内轴。要先乘进 P 的列，再转 e4m3，或者另存一份 per-channel 的 V（显存不允许）。
  - V tile 要在 kernel 内做字节转置成 dim-major，用 prmt 每 4×4 字节约 8 条指令，比现在的反量化便宜。
- **收益上界** [推]：200,704 时全局注意力约占预填的一半。kernel 若从现在的水平提到 SA1 / SA2 的 2–3 倍 FA2，200K 预填可省 20%–30%，130,944 省 15%–20%。这是上界，真实值取决于偏置、sink 和 KV8 解码的额外开销。

## 4. 待验证

- [待验证] Inkling 全局层的 K 有没有通道离群值，决定 INT8 是否需要 smoothing。用一次 K cache 的 dump 统计每个通道的 amax 与 rms；零 GPU 的部分可以在拿到 dump 后做。
- [待验证] e4m3 → int8 二次舍入的 KL 代价。用 T44 的长上下文 KL 方法测，门槛沿用 N3L / N4：不超过噪声的 2 倍，且不超过当前 KV8 路径的 1.25 倍。
- [待验证] FP22 累加器只影响 FP8 f32 累加的形式。若选 f16 累加的 FP8 PV（SA2++），按 SA2 的做法在 64 个 key 内回写，误差与 N3L 同量级（推断）。

## 5. 对计划的处置

- K22-N4 照常运行（queue b）。它的结果决定 INT8 QKᵀ 的增量：N4 之后 QKᵀ 与 PV 都是 2 倍速率，INT8 / FP8 各自再把一半的 MMA 提到 4 倍。
- **K22-A 第 2 步**改为两个子步，各自先写合同：
  - **2a**：INT8 QKᵀ（K 每个 tile 重新量化，Q 按行量化，warp 处理 32 行，偏置系数改放 smem）。
  - **2b**：FP8 PV（V 的 scale 乘进 P，tile 内转置，64 个 key 内 f16 累加）。
- 2a 的第 0 步是零 GPU 的误差估算（K 统计需要一次 dump），然后才写 kernel。
- FP8 e4m3 的 QKᵀ 不做。依据是 SA1 Table 17 和 Table 2，以及 FP8 f32 累加只有 2 倍速率。

## 6. v3.0.152 补充：工具链核对与 2b 的数值约束

- **[实测] ptxas**（12-04 03:11，29 上 nice 编译，未上 GPU；cuda-12.8，sm_89）：`mma.sync.aligned.m16n8k32` 的 `.s32.s8.s8.s32`、`.f16.e4m3.e4m3.f16` 和 `.f32.e4m3.e4m3.f32` 分别生成 IMMA.16832.S8.S8、QMMA.16832.F16.E4M3.E4M3 和 QMMA.16832.F32.E4M3.E4M3。`cvt.rn.satfinite.e4m3x2.f32`、`cvt.rn.f16x2.e4m3x2` 和 `cvt.rn.satfinite.e4m3x2.f16x2` 各为一条 F2FP。29 上默认的 cuda-12.3 不用于构建，构建脚本用的是 `toolchains/cuda-12.8`。
- **[读] SageAttention 的 f16 累加 FP8 PV**（`cd00653`）：
  - sm89 默认 `pv_accum_dtype="fp32+fp16"`（`core.py:149`）。
  - 这时 V 按通道量化，`scale_max = 2.25`（`core.py:805-807`）；P 借 exp2 的偏移 log₂448 放大到 ≤ 448（`attn_utils.cuh:30`、`:379`）。
  - 一个 64-key tile 内 f16 累加的上界是 64 × 448 × 2.25 = 64,512，低于 65,504，这就是 2.25 的来历（推断）。
  - cuda 低于 12.8 时退回 fp32+fp32（`core.py:733` 的注释）。
- **[推] 本引擎的 2b**：
  - **问题**：V cache 的 e4m3 值域到 448（scale = amax / 448）。若 P ≤ 448，f16 累加会溢出。
  - **方案 A（选用）**：V tile 进 smem 时，每个字节先乘 2^-8，值域变为 ≤ 1.75，上界 64 × 448 × 1.75 = 50,176。
    - 实现：cvt 成 f16x2，hmul2，再 cvt.satfinite 回 e4m3。
    - 正规数只是指数减 8，转换精确；原值低于 4（行最大值的 0.9%）的变成次正规数，绝对误差最多为行最大值的约 0.11%。
  - **不选：把 2^-8 放进 P**（P ≤ 1.75）：P 能表示的最小值会变为约 1.1e-3，长上下文中大量小权重的 key 被冲成零。SageAttention 让 P 用满 448 的值域，正是为了避免这一点。
  - **备选：改 KV8 写入时 V 的 scale**（改为 amax / 1.75）：这会改变 decode 的数值，decode 和 T44 都要重测。
  - **V 的 per-token scale**：落在 PV 的内轴，所以先乘进 P 的列（P × vs / tile 内 vs 最大值 × 448），tile 结果再乘回。
  - **fragment 布局**：m16n8k32 的 A fragment 要求每线程有 4 个连续的 k，S 累加器给的是 2t、2t+1。按 SageAttention 的做法，在每 16 个 key 内置换 V 的 key 顺序。
  - **V 的转置**：tile 内用 prmt 把 V 转成 dim-major 字节。
- **[待验证]**：N4 与 2a 第 1 步的实测（决定 PV 的 MMA 是否还在关键路径上）；方案 A 的 128K KL。
