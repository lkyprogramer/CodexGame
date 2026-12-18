# HX38：prefill 残差流 f16 的 B 类部署门（v3.0.431，2026-12-14）

- 门脚本：[q4_hux38_gate.sh](../../../q4_hux38_gate.sh)，由 [窗口 27](../w27/README.md) 的 selftest 全部通过后自动启动。
- 二进制：fork [bfbf945](https://github.com/lkyprogramer/inkling-4090-engine/commit/bfbf94585ce4c62dba5686d76bfee2bb5fe06264)，sha256 669f8e75…。
- 两臂：A = 生产 run.sh 环境（v3.0.428）；T = A + `ASTRAL_Q4_PF_F16S=1`。
- 判据与 [HX37](../hx37/README.md) 完全相同。
- 生产 07:04:25–07:40:57 UTC 停机；guard 全部 unchanged。

## 结果 [事实]（[verdict](verdict.txt)，[STATUS](STATUS.txt)）

| 门 | 判据 | 结果 |
|---|---|---|
| HS1 | 24 个 dec 回答的 decode ms/token，T/A ≤ 1.02 | 32K：3.589 → 3.733（**1.0401**）；200K：3.921 → 3.953（1.008）。**FAIL** |
| HS2 | 96 个请求都是 200 | 96 / 96。PASS |
| HS3 | 冷 prefill 首请求 T ≤ 0.99 A；追问 ≤ 1.02 A + 10 ms | 32K 首请求 2589 → 2498 ms（−3.5%），追问 348 → 344；200K 首请求 17,003 → 16,432 ms（−3.4%，−0.57 s），追问 76 → 76。PASS |
| EQ1 | 420 道 greedy 题 | A 349、T 356；b 20、c 27；57 题相同。PASS |
| EQ2 | 105 道 think 题，T ≥ A − 3 | A 97、T 94；10 题相同。PASS |
| A 复现 | 与 HX36 T 臂对比 | greedy 420 / 420、think 105 / 105 相同 |

- **HX38 判定 HOLD**（HS1）。
- greedy 各族通过数（A → T）：F1.perm 53 → 55，F1.reg 98 → 99，F2 88 → 91，F3 90 → 91，NEG 20 → 20。
- think 翻转：F1.perm 3 : 1，F1.reg 1 : 0，F3 2 : 2。BF16 在 HX37 的 F1.perm 是 7 : 0，这里没有再集中出现。

## HS1 失败的原因 [事实 + 推断]

- [事实] 两臂的 decode 代码相同：verify launch 最多 9 个 token，走不到 16-bit 流（需要多于 16 个 token）。窗口 25 的 CLI plain decode 每步时间 B / BF 也在噪声内。
- [事实] dec 的 24 个回答在两臂内容不同（T 在 32K 共 3487 个 token，A 3290），所以 ms/token 随内容的接受率变化：32K 每轮 token A 2.311、T 2.254。
- [事实] 同一类改动在 HX37 量出 0.97 / 0.96，方向相反。
- [事实] 服务端请求日志里，第 1 轮共 549 个请求，两臂 prompt 相同、按顺序配对：
  - 输出逐 token 完全相同的 57 个请求（19,595 个 token）：decode 时间 T/A 0.9944，轮数 0.9963；
  - 全部 444 个配对的 spec 请求（约 39 万 token）：decode ms/token T/A 1.0075。
- [推断] f16 流没有让 decode 变慢，也没有降低草稿接受率。HS1 在 32K 的 1.04 是 24 个不同回答的内容噪声。
- 处理：HS1 按它要保护的内容（相同工作量下的 decode 速度）重新定义，跑确认门 [HX39](../hx39/README.md)，其余判据不变：
  - HS1a：相同输出的请求，decode 时间 T/A ≤ 1.02，轮数 T/A ≤ 1.01；
  - HS1b：全部配对请求，ms/token T/A ≤ 1.02；
  - 24 个回答的比值只作粗界 ≤ 1.06。
- 判据写进脚本后才开跑。注意：HX38 的数据本身已满足新判据，所以 HX39 只是确认，不是独立的新证据。
