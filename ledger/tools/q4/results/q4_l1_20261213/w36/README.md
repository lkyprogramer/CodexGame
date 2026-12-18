# 窗口 35 / 36：6 位打包稠密权重的 prefill 路径（v3.0.435）

- 窗口 35（[q4_l4_w35.sh](../../../q4_l4_w35.sh)，fork [c7791ea](https://github.com/lkyprogramer/inkling-4090-engine/commit/c7791eae084d1af29c954a081b51b8535d5882ec)；文件 [w35_summary.txt](w35_summary.txt)、[w35_STATUS.txt](w35_STATUS.txt)）：
  - selftest 822/0；
  - B6P 与 B6 的 token 在 32K 和 200K 都相同；
  - 之后接着跑了 [HX43](../hx43/README.md)。
- 窗口 36（[q4_l4_w36.sh](../../../q4_l4_w36.sh)，fork [169dedd](https://github.com/lkyprogramer/inkling-4090-engine/commit/169dedd15af0cfc4504f4f225ad54964fe408441)，int8 GEMM s8_lw 直接读 6 位打包行；文件 [summary.txt](summary.txt)、[STATUS.txt](STATUS.txt)）：
  - selftest 822/0；三组 B6P / B6 的 token 都相同。

## 窗口 36 结果 [事实]

| 上下文 | plain prefill B6 → B6P | spec prefill B6 → B6P | plain decode B6 → B6P（ms/token） |
|---|---|---|---|
| 32K（两种顺序） | 2,448 / 2,441 → 2,490 / 2,491 ms（+1.8%） | 2,638 / 2,639 → 2,689 / 2,694 | 4.654 / 4.662 → 4.344 / 4.342 |
| 200K | 16,001 → 16,340 ms（+2.1%） | 17,299 → 17,564 | 5.082 → 4.828 |

- 对照窗口 34（每次 launch 先解包一次）：200K plain prefill 只多 +0.4–0.6%。

## 解读

- [推断] 融合后的 s8_lw 对每个 128-token tile 都要把同一份权重 tile 解包一遍（4096 行的 chunk 解包 32 遍），解包的 ALU 开销超过了少读的字节。所以大 chunk 应该先单独解包一次，再走 Q8_0 GEMM。
- 处理：
  - 已启动的 HX44 停止，生产恢复；
  - fork [be27e83](https://github.com/lkyprogramer/inkling-4090-engine/commit/be27e83b933ae8817bfe071dca4707671201148f) 只在 ≤ 1024 行时直接读打包行（短追加），并在构建 session 时就分配主 stream 的 workspace；
  - 之后跑窗口 37（selftest）和 HX45。
