# HX42：6 位打包稠密权重的 B 类部署门（v3.0.435）→ HOLD（只差 HS3）

- 脚本：[q4_hux42_gate.sh](../../../q4_hux42_gate.sh)。同一个二进制 fork [69f27b4](https://github.com/lkyprogramer/inkling-4090-engine/commit/69f27b4203e4e887e72b3c34bd8e451beeff211a)（sha 前缀 924d3fde5c013f48）：
  - A：生产 v3.0.433；
  - T：A 加 `ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1`。
- 判据在运行前定好，写在脚本头部：EQ1、EQ2、EQR（T 的答案与 HQ42 T6 逐题相同）、HS1a/HS1b（decode 必须有改善）、HS2、HS3（冷启动首个有效输出 T ≤ 1.01 A）。
- 文件：[verdict.txt](verdict.txt)、[STATUS.txt](STATUS.txt)、dec_*.jsonl、eq_*_T.jsonl。

## 结果 [事实]

| 判据 | 结果 |
|---|---|
| EQ1 | PASS：greedy A 356、T 356，b 22 / c 22 |
| EQ2 | PASS：think A 94、T 96 |
| EQR | PASS：greedy 420/420、think 105/105 与 HQ42 T6 相同。打包没有改变数值，A 也与 HX39 T 420/420、105/105 相同 |
| HS1a | PASS：39 个同输出请求、7,697 token；decode ms 13,409 → 13,281（0.9905），轮数 1,204 → 1,215（1.0091），每轮 ms T/A 0.9815 |
| HS1b | PASS：444 个配对 spec 请求，decode ms/token 1.8069 → 1.7856（0.9882） |
| dec 粗界 | 32K 3.702 → 3.564 ms/token（0.963），200K 3.991 → 3.941（0.988） |
| HS2 | PASS |
| HS3 | **FAIL**：32K 首个请求 2,537 vs 2,487 ms（+2.0%，限值 1.01）。200K 首个请求 16,369 vs 16,225（+0.9%）；追加请求 32K 347 vs 336、200K 77 vs 76 ms |

- 结论：**HOLD**，生产没有改动。

## 解读

- [推断] 32K 首个请求是服务启动后的第一次 prefill。q6 解包 workspace 按需增长，每次增长都要先 synchronize 再重新分配，这笔一次性开销落在了这个请求上；200K 是第二个文档，workspace 已经够大，只剩解包本身的约 +0.9%。
- [推断] 短追加请求走 f16 GEMM 时，每次 launch 都要把整个矩阵解包一遍（每个值约 1.75 B 的额外流量），所以追加请求多出约 3%（32K 347 vs 336 ms）。
- 修复：fork [c7791ea](https://github.com/lkyprogramer/inkling-4090-engine/commit/c7791eae084d1af29c954a081b51b8535d5882ec)
  - workspace 在加载时就按最大 6 位矩阵的 n·k 定好大小；
  - f16 prefill GEMM（astral_gemm_q6_f16{,_s}）在 tile 加载时直接解包，不再经过解包 kernel。
- 判据不变，在修复后的 fork 上重跑，即 HX43（[q4_hux43_gate.sh](../../../q4_hux43_gate.sh)），由窗口 35 在 selftest 和 CLI 复核通过后接着启动。
