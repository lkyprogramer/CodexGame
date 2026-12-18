# HX36：混合 LM head 的 B 类部署门（v3.0.428，2026-12-14）

- 门脚本：[q4_hux36_gate.sh](../../../q4_hux36_gate.sh)；部署脚本：[q4_deploy_hx36.sh](../../../q4_deploy_hx36.sh)。
- 二进制：fork [cd56e43](https://github.com/lkyprogramer/inkling-4090-engine/commit/cd56e43a553e36edb22c149927e3b812cc9b4da8)，sha256 61aadf62…。
- 两臂：A = 生产 run.sh 环境（v3.0.426）；T = A + `ASTRAL_Q4_HEAD=hybrid`（[窗口 22](../w22/README.md)）。
- 设计与 [HX35](../hx35/README.md) 相同，另加服务端每轮统计（SPEC_SERVER）。
- 生产在 03:37:39–04:14:15 UTC 停机，每步 guard 都 unchanged。

## 结果 [事实]（[verdict](verdict.txt)）

| 门 | 判据 | 结果 |
|---|---|---|
| HS1 | decode ms/token T/A ≤ 0.98 | 32K：3.766 → 3.671，0.9748；200K：4.037 → 3.913，0.9694。PASS |
| HS2 | 96 个请求都是 200，finish 为 stop / length | 96 / 96，没有短答。PASS |
| HS3 | 首个有效输出 | 32K 首请求 2629 vs 2602 ms，追问 355 vs 357；200K 首请求 17,246 vs 17,167，追问 77 vs 77。PASS |
| EQ1 | 420 道 greedy 题 | A 350、T 349，b 1、c 0，401 题答案完全相同。PASS |
| EQ2 | 105 道 think 题 | A 96、T 97，95 题答案相同。PASS |
| A 复现 | 与 HX31 的 T 臂（v3.0.425 生产）对比 | greedy 420 / 420、think 105 / 105 相同 |

服务端每轮统计：
- 32K：ms/round 8.574 → 8.366，token/round 2.291 → 2.293；
- 200K：ms/round 8.660 → 8.390，token/round 2.158 → 2.157。

和 HX35 的对比：全 NVFP4 head 在 200K 每轮少 3.9% token，所以 HS1 只有 0.9998。混合 head 的每轮 token 与 A 相同，每轮时间少 2.4–3.1%。

## 部署 [事实]

- 04:15:07 UTC 用 [deploy.txt](deploy.txt) 部署：run.sh 在 `ASTRAL_Q4_AHEAD_VMAX=3` 之后加 `export ASTRAL_Q4_HEAD=hybrid`；二进制换成 cd56e43。
- 备份：`bin/astral.aa15285f`、`run.sh.pre-hx36-20261214`、`IDENTITY.json.pre-hx36-20261214`。
- 回滚：拷回这三份备份，再 `sudo -n systemctl restart`。
- 服务进程的 exe sha 为 61aadf62…，环境里有 HEAD=hybrid；guard unchanged。
- 客户端检查 [prod_check.json](prod_check.json)：9 / 11。两个 FAIL 是已知问题（multi_turn 的思考预算、max_tokens 截断），HX30 / 31 / 34 时就已失败。
