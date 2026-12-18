# L4 HX47：SNAP_BATCH 的 A 类部署门 → DEPLOY（v3.0.438，2026-12-15）

- 脚本 [q4_hux47_gate.sh](../../../q4_hux47_gate.sh)，二进制 fork [f8b1d34](https://github.com/lkyprogramer/inkling-4090-engine/commit/f8b1d34ed9ce34e0d65adaa4a80206fccb584120)（sha256 前 16 位 f3661f450fe9fcf6）。两臂用同一个二进制：
  - A = 生产 v3.0.436 的环境（TOPK5、DENSE_LOW、DENSE_Q6、IQ_DQ3）；
  - T = A + `ASTRAL_Q4_SNAP_BATCH=1`。
- 轮次 A1 T1 T2 A2，内容与判据同 [HX46](../hx46/README.md)，EQR 对照改为 HX46 T。
- 生产停 03:11–03:44 UTC，guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQR | PASS：greedy T = A 420/420，T = HX46 T 420/420（pass 356）；think T = HX46 T 105/105（pass 96） |
| HS1a | PASS：444 个配对请求输出全部相同，轮数相同（67,449），每轮 decode T/A 0.9833 |
| HS1b | PASS：decode ms/token 1.7407 → 1.7117（0.9833） |
| dec 速率 | 32,768：3.583 → 3.493（0.975）；204,800：3.845 → 3.708（0.965） |
| HS2 | PASS：4 × 24 个请求全部 200 且正常结束 |
| HS3 | PASS：32K 首个 2,532 vs 2,518 ms，200K 首个 16,368 vs 16,252 ms（限 16,425） |

- 服务端 spec 每轮：32K 7.972 → 7.777 ms（−2.4%），200K 8.331 → 8.039 ms（−3.5%）。
- [推断] 444 个请求合计只有 −1.7%，因为 evalset 多为短上下文、每题轮数少，每轮省下的固定开销占比低。

## 部署 [事实]

- 03:45 UTC 部署（[deploy.txt](deploy.txt)）：run.sh 在 `ASTRAL_Q4_IQ_DQ3=1` 之后加 `export ASTRAL_Q4_SNAP_BATCH=1`。
- 服务进程的 exe 为 f3661f450fe9fcf6，环境里有 SNAP_BATCH=1，guard 不变。
- prod_check 9/11（[prod_check.json](prod_check.json)），未过的两项与以前相同：multi_turn、CLAMP 下过大的 max_tokens 返回 200。
- 回滚：`cp bin/astral.b5d4f4b5 bin/astral; cp run.sh.pre-hx47-20261215 run.sh; cp IDENTITY.json.pre-hx47-20261215 IDENTITY.json`，然后重启服务。
