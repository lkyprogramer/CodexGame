# HX37：prefill 残差流 BF16 的 B 类部署门（v3.0.431，2026-12-14）

- 门脚本：[q4_hux37_gate.sh](../../../q4_hux37_gate.sh)；部署脚本 [q4_deploy_hx37.sh](../../../q4_deploy_hx37.sh) 已备好，因为 HOLD 没有执行。
- 二进制：fork [937b211](https://github.com/lkyprogramer/inkling-4090-engine/commit/937b211db4250170e62b0f61c328c8dfa1dcdcd6)，sha256 d6f8fe23b866e5f1…。
- 两臂：A = 生产 run.sh 环境（v3.0.428）；T = A + `ASTRAL_Q4_PF_BF16S=1`（[窗口 25](../w25/README.md)）。
- 判据与 [HX36](../hx36/README.md) 相同，只有两处改动：HS1 改为 T/A ≤ 1.02（decode 没改）；HS3 首请求改为 T ≤ 0.99 A（改动必须在冷 prefill 上看得到）。
- 生产 05:46:29–06:23:05 UTC 停机；每步 guard 都 unchanged。

## 结果 [事实]（[verdict](verdict.txt)，[STATUS](STATUS.txt)）

| 门 | 判据 | 结果 |
|---|---|---|
| HS1 | decode ms/token T/A ≤ 1.02 | 32K：3.802 → 3.694（0.9715）；200K：4.157 → 3.990（0.9597）。PASS |
| HS2 | 96 个请求都是 200 | 96 / 96。PASS |
| HS3 | 冷 prefill 首请求 T ≤ 0.99 A；追问 ≤ 1.02 A + 10 ms | 32K 首请求 2604 → 2523 ms（−3.1%），追问 358 → 347；200K 首请求 17,173 → 16,579 ms（−3.5%，−0.59 s），追问 82 → 81。PASS |
| EQ1 | 420 道 greedy 题 | A 349、T 351；b 23、c 25（上限 11.36）；73 题答案完全相同。PASS |
| EQ2 | 105 道 think 题，T ≥ A − 3 | A 97、T 92；12 题答案相同。**FAIL** |
| A 复现 | 与 HX36 T 臂（v3.0.428 生产）对比 | greedy 420 / 420、think 105 / 105 相同 |

**HX37 判定 HOLD**：只有 EQ2 不过，生产保持 v3.0.428。

## think 题的翻转 [事实]

- 共 13 题结果不同：A 过 T 不过 9 题，反过来 4 题。
- **F1.perm 7 : 0**（深度 4 一题，16 三题，32 两题，64 一题）。其中 2 题 T 用满 4096 token 没收尾（finish length）。
- **F3 2 : 4**。
- 合计 finish length：A 5 题、T 7 题。生成 token：A 113,034、T 117,750（+4.2%）。

## 解读

- [推断] 翻转全部落在 F1.perm（7:0）。双侧符号检验 p ≈ 0.016，不像纯噪声。
- 但 greedy 的 F1.perm 没有变差（A 53 → T 56）。所以无法区分"BF16 的 prompt KV 损害长链置换追踪"和"think 的长推理链对任何数值改动都混沌"。
- [事实] think 输出 105 题里只有 12 题与 A 完全相同，greedy 也只有 73 / 420 相同。BF16 流在 2–61 个 token 内就让输出分叉（窗口 25）。
- [推断] f16 的尾数比 BF16 多 3 位，字节数相同，速度应该一样，数值离 f32 更近。前提是流的幅值装得下：窗口 26 实测 |x| 最大 2475，f16 上限 65504。
- 下一步：HX38 用 f16 流（`ASTRAL_Q4_PF_F16S=1`，fork bfbf945），判据不变。
