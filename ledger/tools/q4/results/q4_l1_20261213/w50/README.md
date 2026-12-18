# L4 窗口 50：宽 verify 的 6 位稠密走张量核（ASTRAL_Q4_DENSE_TC_MIN，v3.0.442，2026-12-15）

- 脚本 [q4_l4_w50.sh](../../../q4_l4_w50.sh)（计时）、[q4_l4_w50e.sh](../../../q4_l4_w50e.sh)（compute-sanitizer 复现）。生产全程停机，guard 每步前后为 0。
- 臂（同一个二进制）：
  - P = 生产 v3.0.439 的 run.sh 环境；
  - D3 = P + `ASTRAL_Q4_DENSE_TC_MIN=3`（宽度 4–8）；
  - D1 = P + `ASTRAL_Q4_DENSE_TC_MIN=1`（宽度 2–8）。

## 三版实现 [事实]

1. fork e923595（未推送）：verify 的 Q8_0 和 6 位稠密都走 prefill 的 `launch_tf32`。D 臂全部 `CUDA_ERROR_ILLEGAL_ADDRESS`。compute-sanitizer 定位到 `astral_gemm_q8_0_f16` 的 `tf_cp16` 读到 4 MiB 分配之后（[sanitizer_e923595.txt](sanitizer_e923595.txt)）。[待验证] 具体是哪个矩阵、为什么越界没有再查，这条路径已放弃。
2. fork 1f04e4a（未推送）：只让 6 位矩阵走 prefill GEMM（`astral_gemm_q6_f16_s`）。宽度 ≥ 2 每次 verify 慢 4–5 ms（[V_widths_1f04e4a.txt](V_widths_1f04e4a.txt)）：32 行的 tile 在 t ≤ 8 时大半空转，解包也重复。
3. fork [200be5a](https://github.com/lkyprogramer/inkling-4090-engine/commit/200be5a06c3435fd02f6b78d26af8b8e3282f320)：专用 kernel `astral_gemv_q6_mma`。
   - 一个 block 管 16 行。打包的 6 位值直接解到 m16n8k16 的 A 片段；token 作 B 的 8 列，激活转 f16；f32 累加。
   - 8 个 warp 按 Q8_0 块切 K，按 warp 顺序在共享内存里相加。所以一行的输出与宽度、与其他行都无关。
   - selftest 851/0（[S_q6_mma.txt](S_q6_mma.txt)）：相对 `launch_ids` 的相对 RMS 误差 1.9e-4；1–8 宽度下每个 token 的输出逐位相同；n=4160 和 n=1025（含不满 16 行的块）都覆盖。

## 200be5a 的结果 [事实]

逐宽度 verify 稳态，两种顺序平均（[V_widths.txt](V_widths.txt)），单位 ms：

| 文本 | 臂 | plain | w1 | w2 | w3 | w4 | w5 | w6 | w7 | w8 |
|---|---|---|---|---|---|---|---|---|---|---|
| doc_204800 | P | 5.56 | 5.14 | 6.23 | 7.33 | 8.11 | 8.97 | 9.65 | 10.42 | 11.25 |
| doc_204800 | D3 | 5.43 | 5.14 | 6.23 | 7.33 | 8.06 | 8.66 | 9.28 | 9.98 | 10.69 |
| doc_204800 | D1 | 5.44 | 5.15 | 6.31 | 7.24 | 8.06 | 8.67 | 9.30 | 10.00 | 10.71 |
| doc_8192 | P | 5.17 | 4.67 | 5.70 | 6.81 | 7.68 | 8.55 | 9.24 | 10.01 | 10.76 |
| doc_8192 | D3 | 4.95 | 4.67 | 5.70 | 6.80 | 7.61 | 8.21 | 8.85 | 9.53 | 10.16 |
| doc_8192 | D1 | 4.95 | 4.67 | 5.77 | 6.70 | 7.61 | 8.22 | 8.86 | 9.54 | 10.18 |

- 宽度 8：200K −0.56 ms（−5.0%），8K −0.60 ms（−5.6%）。宽度 5–7 −0.3 到 −0.5 ms，宽度 4 约 −0.05 ms。
- 宽度 3 走张量核 −0.1 ms；宽度 2 慢 0.06 ms。所以部署值取 `TC_MIN=2`（宽度 3–8）。
- plain 列 P 偏高是窗口里第一个 P 臂冷态，不是开关的作用（plain decode 不经过此路径）。
- qwen4-spec（[summary.txt](summary.txt)）：plain 输出各臂相同。spec 输出在第 12–99 个 token 起与 plain 不同（B 类，预期如此）。各臂输出不同，spec 总时间不能直接比。

## 结论

GO：宽度 8 省 ≥ 0.5 ms，达到立 B 类门的条件，见 [HX50](../hx50/README.md)。
