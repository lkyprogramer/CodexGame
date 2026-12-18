# L4 窗口 52：`astral_gemv_q6_mma` 展开与 16 / 32 warp 变体（v3.0.443，2026-12-15）

- 脚本 [q4_l4_w52.sh](../../../q4_l4_w52.sh)，fork [3541145](https://github.com/lkyprogramer/inkling-4090-engine/commit/35411458b94491c28558a0f02e704a90daacadf9)。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)）。
- 改动：
  - K 循环展开 2，每个 warp 同时有两个块的加载在途；求和顺序不变，应与 HX50 逐位相同。
  - `ASTRAL_Q4_Q6MMA_WIDE=1`：行块少于 512 / 128 的矩阵用 16 / 32 warp，求和顺序不同（B 类）。
- 臂：
  - O = 二进制 200be5a（v3.0.442 部署）+ 生产环境；
  - P = 新二进制 + 同一环境；
  - W = P + `ASTRAL_Q4_Q6MMA_WIDE=1`。

## 结果 [事实]

- selftest 851/0，两种写法都在内（[S_q6_mma.txt](S_q6_mma.txt)）。
- qwen4-spec（[summary.txt](summary.txt)）：P 与 O 在 4 个提示上 spec token 全同，所以展开是 A 类。W 与 O 不同。
- 逐宽度 verify（[V_widths.txt](V_widths.txt)，两种顺序平均，ms）：

| 文本 | 臂 | w4 | w6 | w8 |
|---|---|---|---|---|
| doc_204800 | O | 8.06 | 9.29 | 10.72 |
| doc_204800 | P | 7.98 | 9.22 | 10.58 |
| doc_204800 | W | 7.90 | 9.14 | 10.54 |
| doc_8192 | O | 7.61 | 8.87 | 10.18 |
| doc_8192 | P | 7.52 | 8.77 | 10.04 |
| doc_8192 | W | 7.42 | 8.70 | 10.01 |

## 结论

- 展开：宽度 8 −0.14 ms，输出不变，经 [HX51](../hx51/README.md)（A 类）上线。
- WIDE：在 P 之上只多 −0.04 ms，不值得一个 B 类门，保留为默认关闭的开关。block 少的小矩阵占比不大，瓶颈不在这里。
