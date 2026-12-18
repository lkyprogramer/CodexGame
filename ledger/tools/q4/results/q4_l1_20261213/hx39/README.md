# HX39：f16 prefill 残差流的确认门与上线（v3.0.431，2026-12-14）

- 门脚本：[q4_hux39_gate.sh](../../../q4_hux39_gate.sh)；部署脚本：[q4_deploy_hx39.sh](../../../q4_deploy_hx39.sh)。
- 二进制：fork [bfbf945](https://github.com/lkyprogramer/inkling-4090-engine/commit/bfbf94585ce4c62dba5686d76bfee2bb5fe06264)，sha256 669f8e75…。
- 两臂与 [HX38](../hx38/README.md) 相同：A = 生产 v3.0.428；T = A + `ASTRAL_Q4_PF_F16S=1`。
- HS1 在运行前按 HX38 README 的理由重新定义：
  - HS1a：第 1 轮输出逐 token 相同的请求，decode 时间 T/A ≤ 1.02，轮数 T/A ≤ 1.01；
  - HS1b：第 1 轮全部配对 spec 请求，ms/token T/A ≤ 1.02；
  - 24 个 dec 回答的比值作粗界 ≤ 1.06。
  - 其余判据不变。
- 生产 07:45:11–08:22:01 UTC 停机；guard 全部 unchanged。

## 结果 [事实]（[verdict](verdict.txt)，[STATUS](STATUS.txt)）

| 门 | 结果 |
|---|---|
| HS1a | 57 个相同输出的请求（19,595 token）：decode 33,112 → 32,658 ms（0.9863），轮数 2991 → 2980（0.9963）。PASS |
| HS1b | 444 个配对请求：ms/token 1.7934 → 1.7967（1.0018）。PASS |
| HS1 粗界 | 24 个回答：32K 3.725 → 3.586（0.9625），200K 4.028 → 4.017（0.9974）。旧的 ≤ 1.02 口径这次也过 |
| HS2 | 96 / 96。PASS |
| HS3 | 32K 首请求 2625 → 2504 ms（−4.6%），追问 356 → 337；200K 首请求 17,049 → 16,486 ms（−3.3%，−0.56 s），追问 81 → 81。PASS |
| EQ1 | greedy A 349、T 356；b 20、c 27。PASS |
| EQ2 | think A 97、T 94。PASS |
| 复现 | A 与 HX36 T 相同（420 / 420、105 / 105）；T 与 HX38 T 相同（420 / 420、105 / 105） |

- **HX39 判定 DEPLOY**。
- 三次门的冷 prefill 首请求合起来看（HX37 BF16、HX38 / HX39 f16）：200K 降 0.56–0.59 s（3.3–3.5%），32K 降 81–121 ms（3.1–4.6%）。

## 部署 [事实]

- 08:22:59 UTC 用 [deploy.txt](deploy.txt) 部署：run.sh 在 `ASTRAL_Q4_HEAD=hybrid` 之后加 `export ASTRAL_Q4_PF_F16S=1`，二进制换成 bfbf945。
- 新的 run.sh sha256 为 350c9eff…。
- 备份：`bin/astral.cd56e43a`、`run.sh.pre-hx39-20261214`、`IDENTITY.json.pre-hx39-20261214`。
- 回滚：拷回这三份备份，再 `sudo -n systemctl restart`。
- 服务进程 exe 为 669f8e75…，环境里有 PF_F16S=1；guard unchanged。
- 客户端检查 [prod_check.json](prod_check.json)：9 / 11。两个 FAIL 是已知问题（multi_turn、max_tokens 超限不返回 4xx），与 HX36 时相同。
