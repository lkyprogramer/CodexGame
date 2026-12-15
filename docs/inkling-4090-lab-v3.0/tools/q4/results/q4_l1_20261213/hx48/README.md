# L4 HX48：REC_DIRECT 的 A 类部署门 → DEPLOY（v3.0.439，2026-12-15）

- 脚本 [q4_hux48_gate.sh](../../../q4_hux48_gate.sh)，二进制 fork [87031fb](https://github.com/lkyprogramer/inkling-4090-engine/commit/87031fba6be1d643031410ed1aba37c986cce7cb)（sha256 前 16 位 d6f221a29a543eab）。两臂用同一个二进制：
  - A = 生产 v3.0.438 的环境（TOPK5、DENSE_LOW、DENSE_Q6、IQ_DQ3、SNAP_BATCH）；
  - T = A + `ASTRAL_Q4_REC_DIRECT=1`。
- 轮次 A1 T1 T2 A2，内容与判据同 [HX46](../hx46/README.md)，EQR 对照改为 [HX47](../hx47/README.md) T。
- 生产停 04:03–04:36 UTC，guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQR | PASS：greedy T = A 420/420，T = HX47 T 420/420（pass 356）；think T = HX47 T 105/105（pass 96） |
| HS1a | PASS：444 个配对请求输出全部相同，轮数相同（67,120），每轮 decode T/A 0.9897 |
| HS1b | PASS：decode ms/token 1.7193 → 1.7016（0.9897） |
| dec 速率 | 32,768：3.729 → 3.638（0.975）；204,800：3.784 → 3.713（0.981） |
| HS2 | PASS：4 × 24 个请求全部 200 且正常结束 |
| HS3 | PASS：32K 首个 2,533 vs 2,523 ms，200K 首个 16,376 vs 16,285 ms（限 16,458） |

- 服务端 spec 每轮：32K 7.905 → 7.711 ms（−2.5%），200K 8.257 → 8.100 ms（−1.9%）。
- dec 请求的 system 行带门标签（hx47 / hx48），回答文本因此与 HX47 不同，两门的 dec 绝对值不直接可比。

## 部署 [事实]

- 04:37 UTC 部署（[deploy.txt](deploy.txt)）：run.sh 在 `ASTRAL_Q4_SNAP_BATCH=1` 之后加 `export ASTRAL_Q4_REC_DIRECT=1`。
- 服务进程的 exe 为 d6f221a29a543eab，环境里有 REC_DIRECT=1，guard 不变。
- prod_check 9/11（[prod_check.json](prod_check.json)），未过的两项与以前相同：multi_turn、CLAMP 下过大的 max_tokens 返回 200。
- 回滚：`cp bin/astral.f8b1d34e bin/astral; cp run.sh.pre-hx48-20261215 run.sh; cp IDENTITY.json.pre-hx48-20261215 IDENTITY.json`，然后重启服务。
