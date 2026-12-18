# L4 窗口 59：索引 block 键改成 f16 存储（ASTRAL_Q4_IDX_K16，v3.0.448，2026-12-15）

- 脚本 [q4_l4_w59.sh](../../../q4_l4_w59.sh)，fork [427567e](https://github.com/lkyprogramer/inkling-4090-engine/commit/427567e9208d174e0d78eb175eb8b99921b69ea4)。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)）。
- 依据是[窗口 55](../w55/README.md)。200K 时每个索引层有 51,712 个 f32 block 键，每个 128 维，共 26.5 MB。decode 的 score kernel（`astral_q4_idx_score_rt`）读一层要 35.8 µs，约 740 GB/s；10 层合计每步 0.36 ms。
- 改动（键为 128 维、1/2/4 个头时生效）：
  - `astral_q4_idx_blocks16` 把 block 键按 `__float2half_rn` 舍入后存进原 buffer 的前半段。buffer 长度和停放拷贝都不变。
  - `astral_q4_idx_score_rt16` 把键扩回 f32，fmaf 链不变。
  - prefill 在 IDX_MMA 下走 `astral_q4_idx_score_mma16`。原 kernel 本来就把 f32 键舍入成 f16，所以 prefill 的 score 逐位不变。
  - 只有 decode / verify 的 score 看到的是舍入后的键，属 B 类。
- 臂：O = 生产二进制 4fdf4bf；P = 新二进制，K16 关闭，应与 O 一致；K = P + `ASTRAL_Q4_IDX_K16=1`。

## 结果 [事实]

- selftest 863/0（[S_k16.txt](S_k16.txt)）：
  - blocks16 的输出等于 f32 键经 `f32_to_f16` 的结果，覆盖两次 launch；
  - 在舍入后的键上，rt16 / mma16 与 f32 kernel 逐位相同。
- qwen4-spec（[summary.txt](summary.txt)）：P 与 O 在 4 个提示上全同。K 与 O 不同，首个差异 token 在第 7–87 个（doc_8192 第 7 个，doc_204800 第 61 个）。
- 逐宽度（[V_widths.txt](V_widths.txt)，ms）：

| 文本 | 臂 | plain | w1 | w3 | w8 |
|---|---|---:|---:|---:|---:|
| doc_204800 | O | 5.49 | 5.15 | 7.13 | 9.77 |
| doc_204800 | K | 5.22 | 4.95 | 7.01 | 9.81 |
| doc_8192 | O | 5.02 | 4.67 | 6.60 | 9.28 |
| doc_8192 | K | 5.05 | 4.66 | 6.58 | 9.07 |

## 读数

- [事实] 200K 下 plain −0.27 ms（−4.9%），w1 −0.20 ms，w3 −0.12 ms。
- [推断] w8 没有变化，可能是宽 verify 时索引分支与其他 stream 的工作重叠，不在关键路径上。
- [推断] 8K 下键只有约 1 MB，收益应接近 0；w8 的 −0.2 ms 视为噪声。
- 这是 B 类改动，按 [HX54](../hx54/README.md) 门控决定是否部署。
