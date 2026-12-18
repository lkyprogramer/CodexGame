# L4 HX54：ASTRAL_Q4_IDX_K16 的 B 类部署门控（v3.0.448，2026-12-15）→ HOLD

- 脚本 [q4_hux54_gate.sh](../../../q4_hux54_gate.sh)。二进制 fork [427567e](https://github.com/lkyprogramer/inkling-4090-engine/commit/427567e9208d174e0d78eb175eb8b99921b69ea4)，两臂共用。
  - A = v3.0.445 的生产环境；T = A + `ASTRAL_Q4_IDX_K16=1`。
- 判据沿用 HX53，运行前已声明。生产停机，guard 前后为 0（[STATUS](STATUS.txt)）。完整输出见 [verdict.txt](verdict.txt)。

## 结果 [事实]

| 项 | 结果 |
|---|---|
| EQ1 | PASS：greedy 420 题，A 366 / T 365，b 1 c 0，396 个答案相同 |
| EQ2 | PASS：think 105 题，A 94 / T 95 |
| HS1a | **FAIL**：输出完全相同的 396 个请求（evalset，短提示），ms/round T/A 0.9937，判据为 ≤ 0.99 |
| HS1b | PASS：0.9932 |
| HS2 | PASS |
| HS3 | PASS |
| 24 个回答的 decode ms/token | 204800：0.9631；32768：0.9969 |
| 服务器 spec ms/round | 204800：7.822 → 7.610；32768：7.536 → 7.501 |
| A_REPRO | 420/420、105/105 |

## 读数

- [推断] 收益只在长上下文出现，这一点与[窗口 59](../w59/README.md)一致。
- [推断] HS1a 只覆盖短提示的请求，衡量不到这个改动。它的 0.99 门槛是为每轮 verify 成本都下降的改动设计的。
- 因此另声明一组判据，完整重跑一次，见 [HX54b](../hx54b/README.md)。
