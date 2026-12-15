# L4 HX52：宽 verify HC mix 张量核的 B 类部署门 → DEPLOY（v3.0.444，2026-12-15）

- 脚本 [q4_hux52_gate.sh](../../../q4_hux52_gate.sh)，二进制 fork [70f425a](https://github.com/lkyprogramer/inkling-4090-engine/commit/70f425a48ddd7d97bf68d894f2f47f77041b1ff9)：
  - A = 生产 v3.0.443；
  - T = A + `ASTRAL_Q4_HC_MIX_TC=2`。
- 判据同 [HX50](../hx50/README.md)。生产停机期间运行（10:20–10:55 UTC），guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQ1 | PASS：greedy 420 题，A 351、T 358；b 13、c 20；输出相同 135 |
| EQ2 | PASS：think 105 题，A 94、T 97；相同 13 |
| HS1a | PASS：135 个输出全同的请求，轮数 T/A 1.0013，每轮 decode T/A 0.9402 |
| HS1b | PASS：444 个配对 spec 请求，decode ms/token 1.6029 → 1.5070（0.9402） |
| dec 速率 | 32,768：0.936；204,800：1.010（B 类粗判 ≤ 1.02） |
| HS2 / HS3 | PASS |

- 服务端每轮（≥ 20K 提示）：32K 7.696 → 7.596 ms，200K 8.093 → 7.784 ms（−3.8%）。
- 200K 的 dec 速率 1.010 来自 T 输出更长（5391 vs 5287 token），token/轮 2.23 → 2.13。B 类输出不同，接受率跟着变；全部配对请求的 ms/token 是 −6.0%。
- greedy F1.perm 16 / 32 为 8→12、5→7，与 HX50 的下降方向相反，印证那次是噪声 [推断]。
- A 与 HX51 T（生产 v3.0.443）greedy 420/420、think 105/105 相同。

## 部署

- 2026-12-15 10:56 UTC 执行 [q4_deploy_hx52.sh](../../../q4_deploy_hx52.sh)（[deploy.txt](deploy.txt)）：换二进制（sha 前缀 5ff1dca7bfe70ada），run.sh 加 `ASTRAL_Q4_HC_MIX_TC=2`。
- 生产保持停机。
- 回滚：bin/astral.35411458、run.sh.pre-hx52-20261215、IDENTITY.json.pre-hx52-20261215。
