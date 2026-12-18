# HX34：A 类 HTTP 门与上线（`ROUTER_FUSE=2` + verify 预读至 3 个 token）（v3.0.426，2026-12-14）

- 门脚本：[q4_hux34_gate.sh](../../../q4_hux34_gate.sh)。规则在运行前写进脚本头。
- 上线脚本：[q4_deploy_hx34.sh](../../../q4_deploy_hx34.sh)。
- 二进制：fork [aa15285](https://github.com/lkyprogramer/inkling-4090-engine/commit/aa15285f34c026c843902477d1129ad711a96073)，两臂相同。
- 对照臂：A = 生产 run.sh 环境（v3.0.425）；T = A + `ASTRAL_Q4_ROUTER_FUSE=2 ASTRAL_Q4_AHEAD_V=16 ASTRAL_Q4_AHEAD_VMAX=3`。
- 轮次：A1 T1 T2 A2 A3 T3，每轮跑 think 和 greedy 两组，长度 32K 与 200K。
- 生产在 00:32–00:41 UTC 停机，guard 全部 unchanged。

## 结果 [事实]（[verdict.txt](verdict.txt)）

| 规则 | 结果 |
|---|---|
| HT1 全部 200、检查通过、每轮记录数相同 | PASS（每轮 36 条） |
| HT2 greedy 解码 ms/token 的 T / A 几何均值（32K ≤ 0.985，200K ≤ 0.995） | PASS：32K 0.959，200K 0.973 |
| HT3 首个有效输出与 greedy 总时长 ≤ 1.02 A + 10 ms | PASS（200K 冷启动 17025 对 17030 ms） |
| HT4 greedy 的 content / reasoning / tool-call 摘要逐条相同 | PASS（3 轮各 18 条） |
| think 摘要 | 全部相同 |

结论：HX34 DEPLOY。

## 上线 [事实]（[deploy.txt](deploy.txt)）

- **生效：** 00:41:33 UTC 重启，00:42:04 health 正常。
  - 进程 exe 的 sha 以 `6b4bec38` 开头；环境里有 `ROUTER_FUSE=2`、`AHEAD_V=16`、`AHEAD_VMAX=3`。
  - guard unchanged。
- **run.sh：** 只在 `ASTRAL_Q4_IQ_DQ=1` 之后加了三行 export 和一条注释（[prod_run.sh](prod_run.sh) 已滤掉密钥行）。`AHEAD_V=16` 覆盖前面的 `AHEAD_V=0`。
- **IDENTITY：** 见 [prod_IDENTITY.json](prod_IDENTITY.json)。
- **客户端检查：** 9/11，仍是 multi_turn 和 too_large_max_tokens 两个已知 FAIL（[prod_check.json](prod_check.json)）。
- **回滚：**

  ```bash
  cp bin/astral.ae8b9426 bin/astral; cp run.sh.pre-hx34-20261214 run.sh; cp IDENTITY.json.pre-hx34-20261214 IDENTITY.json
  sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
  ```
