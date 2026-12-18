# HX41：ASTRAL_Q4_TOPK5 的 A 类上线门（v3.0.433，2026-12-14）

- 脚本 [q4_hux41_gate.sh](../../../q4_hux41_gate.sh)；二进制 fork [b8d4f0b](https://github.com/lkyprogramer/inkling-4090-engine/commit/b8d4f0bf9e3961faebbcd2c949e08524e170dcf6)（sha256 前 16 位 d17deddc269f06f4），A、T 同一个二进制。
- A = 生产 v3.0.431（HY + `ASTRAL_Q4_PF_F16S=1`）；T = A + `ASTRAL_Q4_TOPK5=1`（[窗口 30](../w30/README.md)）。
- 轮次 A1 T1 T2 A2 A3 T3，每轮 q4_http_ux2.py 的 think / greedy 面板 × 32768 / 204800。判据运行前写在脚本头：HT1–HT4 同 HX34（HT2 改为"不变慢"：decode T/A 几何均值 ≤ 1.02），新增 HT5：200K 冷请求首个有效输出 T ≤ 0.995 A。
- 生产停 13:51:38–13:59:35；driver guard 每轮前后为 0。

## 结果 [事实]（[verdict.txt](verdict.txt)）

| 判据 | 结果 |
|---|---|
| HT1 | 6 轮 × 36 条请求全部 200、检查通过。PASS |
| HT2 | greedy decode T/A：32K 1.0001，200K 0.9892。PASS |
| HT3 | 所有首个有效输出和 greedy 总时间都在 1.02 A + 10 ms 内。PASS |
| HT4 | greedy 的内容 / 推理 / 工具调用摘要每轮都相同；think 面板摘要也全部相同。PASS |
| HT5 | 200K 冷请求首个有效输出：greedy 16362 → 16116 ms（0.985），think 15659 → 15477 ms（0.988）。PASS |

**HX41 DEPLOY。**

## 上线（[deploy.txt](deploy.txt)）

- 14:24:55 UTC：二进制换成 fork [beb0e0f](https://github.com/lkyprogramer/inkling-4090-engine/commit/beb0e0fef40d0124924dba70e480684a79328080)（sha256 前 16 位 156f6c4e3b72ad39），run.sh 在 `ASTRAL_Q4_PF_F16S=1` 后加 `ASTRAL_Q4_TOPK5=1`。
  - beb0e0f = b8d4f0b + Park 的三处修复（切换准入加查设备空闲显存、`save_ring` 先分配齐再发布、`park_bytes` 用草稿 ring 实际字节）。这三处只改停放准入，不改输出，由 [park 回归](../pk_regress/README.md) 验证。
- 进程环境 TOPK5=1，driver guard 不变；prod_check 9 / 11（[prod_check.json](prod_check.json)，未过的两项与以前相同：multi_turn 的 50 token 预算被思考用完、CLAMP 开启时过大 max_tokens 返回 200）。
- 回退：`cp bin/astral.bfbf9458 bin/astral; cp run.sh.pre-hx41-20261214 run.sh; cp IDENTITY.json.pre-hx41-20261214 IDENTITY.json`，再重启服务。
