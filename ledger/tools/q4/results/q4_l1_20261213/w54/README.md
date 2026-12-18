# L4 窗口 54：宽 verify 的 HC dz 投影走张量核（ASTRAL_Q4_BF16_TC_MIN，v3.0.445，2026-12-15）

- 脚本 [q4_l4_w54.sh](../../../q4_l4_w54.sh)，fork [4fdf4bf](https://github.com/lkyprogramer/inkling-4090-engine/commit/4fdf4bf09efcdef0a29370d95a1e8812d3e603d6)。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)）。
- `astral_gemv_bf16_mma`：t ≤ 8 的 bf16 GEMV 用 m16n8k16。
  - 一个 block 管 16 行，32 个 warp 切 K。
  - lane t4 读一个 16 列块里相邻的 4 列（每行一次 8 字节权重读、一次 16 字节 x 读），同时作为 A 和 B 的 k 对 2t4 与 2t4+8。
  - bf16 转 f16 无损，激活转 f16，f32 累加，warp 间按序相加，输出与宽度无关。
  - `mm()` 对 ≥ 4096 列的 bf16 矩阵（HC dz，260 × 8192）在宽度 m+1 到 8 时使用。
- selftest 853/0（[S_bf16_mma.txt](S_bf16_mma.txt)）：相对 bf16 GEMV 的相对 RMS 误差 1.9e-4；宽度不变，含不满 16 行的块。
- 臂：P = v3.0.444 生产环境；B2 = P + `ASTRAL_Q4_BF16_TC_MIN=2`；B1 = P + `ASTRAL_Q4_BF16_TC_MIN=1`。

## 结果 [事实]（[V_widths.txt](V_widths.txt)，两种顺序平均，ms）

| 文本 | 臂 | w3 | w4 | w5 | w6 | w7 | w8 |
|---|---|---|---|---|---|---|---|
| doc_204800 | P | 7.16 | 7.80 | 8.31 | 8.87 | 9.42 | 10.07 |
| doc_204800 | B2 | 7.13 | 7.73 | 8.22 | 8.71 | 9.21 | 9.77 |
| doc_8192 | P | 6.61 | 7.34 | 7.86 | 8.43 | 8.98 | 9.55 |
| doc_8192 | B2 | 6.59 | 7.29 | 7.78 | 8.30 | 8.77 | 9.25 |

- 宽度 8 −0.30 ms（两个长度相同）。B1 与 B2 在宽度 2 上无差别，部署值取 2。
- qwen4-spec（[summary.txt](summary.txt)）：plain 各臂相同，spec 输出不同（B 类）。

## 结论

GO，立 B 类门 [HX53](../hx53/README.md)。
