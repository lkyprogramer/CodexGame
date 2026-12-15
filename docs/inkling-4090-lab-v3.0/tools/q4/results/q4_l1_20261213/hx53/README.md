# L4 HX53：宽 verify HC dz 张量核的 B 类部署门 → DEPLOY（v3.0.445，2026-12-15）

- 脚本 [q4_hux53_gate.sh](../../../q4_hux53_gate.sh)，二进制 fork [4fdf4bf](https://github.com/lkyprogramer/inkling-4090-engine/commit/4fdf4bf09efcdef0a29370d95a1e8812d3e603d6)：
  - A = 生产 v3.0.444；
  - T = A + `ASTRAL_Q4_BF16_TC_MIN=2`。
- 判据同 [HX50](../hx50/README.md)。生产停机期间运行（11:28–12:02 UTC），guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQ1 | PASS：greedy 420 题，A 358、T 366；b 12、c 20；相同 145 |
| EQ2 | PASS（恰在下限）：think 105 题，A 97、T 94 |
| HS1a | PASS：145 个输出全同的请求，轮数 T/A 1.0005，每轮 decode T/A 0.9700 |
| HS1b | PASS：444 个配对 spec 请求，decode ms/token 1.5110 → 1.4709（0.9734） |
| dec 速率 | 32,768：1.017（T 答案短：2724 vs 3539 token）；204,800：0.992 |
| HS2 / HS3 | PASS |

- A 与 HX52 T（生产 v3.0.444）greedy 420/420、think 105/105 相同。

## 质量 [推断]

- EQ2 −3 恰在预定下限。HX52 同一题集为 94 → 97（+3），这次 97 → 94，属同一幅度的反向摆动。
- greedy 的 F1.perm 各深度在 ±2 内。

## 部署

- 2026-12-15 12:02 UTC 执行 [q4_deploy_hx53.sh](../../../q4_deploy_hx53.sh)（[deploy.txt](deploy.txt)）：换二进制（sha 前缀 fc6badfb65797734），run.sh 加 `ASTRAL_Q4_BF16_TC_MIN=2`。
- 生产保持停机。
- 回滚：bin/astral.70f425a4、run.sh.pre-hx53-20261215、IDENTITY.json.pre-hx53-20261215。
