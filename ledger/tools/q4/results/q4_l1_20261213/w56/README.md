# L4 窗口 56：张量核 GEMV 的行经共享内存分段（ASTRAL_Q4_MMA_STAGE，v3.0.446，2026-12-15）→ NO_GO

- 脚本 [q4_l4_w56.sh](../../../q4_l4_w56.sh)、[q4_l4_w56n.sh](../../../q4_l4_w56n.sh)（nsys），fork [ac68913](https://github.com/lkyprogramer/inkling-4090-engine/commit/ac689131c69c663fe71e3166ca94b7b56b0f4439)。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)、[STATUS_n](STATUS_n.txt)）。
- `astral_gemv_q6_mma_st` / `astral_gemv_bf16_mma_st`：block 的 16 行用 cp.async 分段拷进共享内存（每段每线程一次 16 字节拷贝，双缓冲，行距填充避免 bank 冲突）。每个 warp 取的块、片段、mma 与求和顺序都不变。
- 臂：O = 生产二进制 4fdf4bf + 生产环境；P = 新二进制 + 同一环境；S = P + `ASTRAL_Q4_MMA_STAGE=1`。

## 结果 [事实]

- selftest 855/0，两种分段写法逐位相同（[S_staged.txt](S_staged.txt)）。qwen4-spec：P、S 与 O 在 4 个提示上 token 全同（[summary.txt](summary.txt)）。
- 逐宽度（[V_widths.txt](V_widths.txt)，ms）：

| 文本 | 臂 | w3 | w4 | w6 | w8 |
|---|---|---|---|---|---|
| doc_204800 | O | 7.13 | 7.73 | 8.72 | 9.78 |
| doc_204800 | S | 6.95 | 7.73 | 8.74 | 9.95 |
| doc_8192 | O | 6.60 | 7.28 | 8.30 | 9.26 |
| doc_8192 | S | 6.41 | 7.29 | 8.33 | 9.46 |

- nsys（窗口 56n）：分段后 12288 行的 launch 宽度 3 为 20.2 µs、宽度 8 为 27.8 µs；2048 行 8.1 / 11.1 µs。耗时随 token 数增长。

## 结论

NO_GO：宽度 3 −0.18 ms，宽度 8 +0.17–0.20 ms，真实流量以宽 verify 为主。开关保留，默认关闭。
- [推断] 与 token 数相关的部分是每个 16 行 block 都重读全部 token 的 x（宽度 8、K=2048 时 64 KB，多于该 block 的权重）。这一假设在[窗口 57](../w57/README.md) 没有得到支持。
