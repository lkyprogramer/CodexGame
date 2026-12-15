# L4 窗口 53：宽 verify 的 HC mix 走张量核（ASTRAL_Q4_HC_MIX_TC，v3.0.444，2026-12-15）

- 脚本 [q4_l4_w53.sh](../../../q4_l4_w53.sh)，fork [70f425a](https://github.com/lkyprogramer/inkling-4090-engine/commit/70f425a48ddd7d97bf68d894f2f47f77041b1ff9)。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)）。
- `astral_q4_hc_mix_s4r256_tc`：点积 up[k H + i] · silu(dz[t] / 4) 写成 m16n8k16 GEMM。
  - 一个 block 管 4 条流各 16 行；warp 2k + h 算流 k 的 K 半段 h。
  - up 是 bf16，转 f16 无损；SiLU 表 8 token × 256 存 f16 于共享内存；f32 累加。
  - 之后每个 (i, t) 先把两个半段相加，再按流的顺序混合（与逐 token kernel 相同）。inject 系数逐位相同。
  - 一个 token 的输出与宽度无关。
- selftest 852/0（[S_hc_tc.txt](S_hc_tc.txt)）：相对逐 token kernel 的相对 RMS 误差 3.4e-5，1–8 宽度逐位一致。
- 臂（同一个二进制，v3.0.443 生产环境）：
  - P；
  - H2 = P + `ASTRAL_Q4_HC_MIX_TC=2`（宽度 3–8，与稠密一致）；
  - H1 = P + `ASTRAL_Q4_HC_MIX_TC=1`（宽度 2–8）。

## 结果 [事实]（[V_widths.txt](V_widths.txt)，两种顺序平均，ms）

| 文本 | 臂 | w2 | w3 | w4 | w5 | w6 | w7 | w8 |
|---|---|---|---|---|---|---|---|---|
| doc_204800 | P | 6.22 | 7.27 | 7.98 | 8.57 | 9.20 | 9.85 | 10.58 |
| doc_204800 | H2 | 6.22 | 7.17 | 7.79 | 8.31 | 8.86 | 9.41 | 10.06 |
| doc_204800 | H1 | 6.19 | 7.16 | 7.79 | 8.31 | 8.86 | 9.42 | 10.06 |
| doc_8192 | P | 5.69 | 6.72 | 7.52 | 8.12 | 8.78 | 9.41 | 10.06 |
| doc_8192 | H2 | 5.68 | 6.61 | 7.33 | 7.86 | 8.42 | 8.96 | 9.53 |
| doc_8192 | H1 | 5.66 | 6.61 | 7.34 | 7.86 | 8.43 | 8.99 | 9.56 |

- 宽度 8 −0.52 / −0.53 ms（200K / 8K），宽度 4 −0.19 ms，宽度 3 −0.1 ms；宽度 2 走张量核只差 0.03 ms，部署值取 2。
- qwen4-spec（[summary.txt](summary.txt)）：plain 各臂相同，spec 输出在第 7–163 个 token 起不同（B 类，预期如此）。

## 结论

GO，立 B 类门 [HX52](../hx52/README.md)。
