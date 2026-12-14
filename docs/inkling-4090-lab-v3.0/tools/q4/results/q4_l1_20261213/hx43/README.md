# HX43：HX42 在 fork c7791ea 上重跑（v3.0.435）→ HOLD（仍只差 HS3）

- 脚本：[q4_hux43_gate.sh](../../../q4_hux43_gate.sh)。设计与判据同 [HX42](../hx42/README.md)，只有二进制换成 fork [c7791ea](https://github.com/lkyprogramer/inkling-4090-engine/commit/c7791eae084d1af29c954a081b51b8535d5882ec)（sha 前缀 58c132c0731da138）。这个 fork 做了两处改动：
  - 解包 workspace 在加载时就分配好；
  - f16 prefill GEMM 直接读 6 位打包行。
- 前置窗口 35（[q4_l4_w35.sh](../../../q4_l4_w35.sh)，结果只记在本 README）：
  - selftest 822/0；
  - B6P 与 B6 的 token 在 32K 和 200K 都相同；
  - CLI 32K 上，selftest 之后第一个进程（B6P）的 plain prefill 是 2,934 ms，同进程的 spec prefill 是 2,647 ms，B6 是 2,437 ms。这次 +500 ms 只出现一次，HTTP 门上没有复现。
- 文件：[verdict.txt](verdict.txt)、[STATUS.txt](STATUS.txt)、dec_*.jsonl。

## 结果 [事实]

- EQ1、EQ2 通过。EQR：greedy 420/420、think 105/105 与 HQ42 T6 相同。HS1a（每轮 ms T/A 0.9895）、HS1b（0.9913）、HS2 通过。
- dec 粗界：32K 3.664 → 3.662 ms/token，200K 4.127 → 3.895（0.944）。
- HS3 **FAIL**：
  - 32K 首个请求 2,533 vs 2,492 ms（+1.6%）；
  - 200K 首个请求 16,316 vs 16,172 ms（+0.9%）；
  - 追加请求 32K 346 vs 337 ms，200K 77 vs 79 ms。
- 结论：**HOLD**。

## 解读

- [推断] 两处修复都没有改变 HS3，说明 HX42 的原因不是 workspace 增长，也不是 f16 路径。剩下的开销是 int8 GEMM（s8_lw，生产中 rows ≥ 256 的 prefill 路径）每次 launch 前的解包：32K 有 8 个 chunk，约 +40 ms；200K 有 50 个 chunk，约 +144 ms。
- 修复：fork [169dedd](https://github.com/lkyprogramer/inkling-4090-engine/commit/169dedd15af0cfc4504f4f225ad54964fe408441) 的 `astral_gemm_q6_s8_lw` 在流水线里提前一个 stage 把 6 位数据读进寄存器，算完当前 stage 后再解包写进同一个 int8 tile，所以结果逐位相同。之后再跑 HX44。
