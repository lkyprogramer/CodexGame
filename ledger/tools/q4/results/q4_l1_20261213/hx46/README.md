# L4 HX46：IQ_DQ3 的 A 类部署门 → DEPLOY（v3.0.436，2026-12-15）

- 脚本 [q4_hux46_gate.sh](../../../q4_hux46_gate.sh)，二进制 fork [b5d4f4b](https://github.com/lkyprogramer/inkling-4090-engine/commit/b5d4f4b5d8c92c74b9d56319987448fa6cde9ea3)。两臂用同一个二进制：
  - A = 生产 v3.0.435 的环境（TOPK5、DENSE_LOW、DENSE_Q6）；
  - T = A + `ASTRAL_Q4_IQ_DQ3=1`。
- 轮次 A1 T1 T2 A2：
  - 每轮 `q4_http_dec.py`，32,768 和 204,800 各 12 问；
  - 第 1 轮两臂都跑 greedy evalset（420 题）；
  - T2 跑 think evalset（105 题）。
- 生产停 01:02–01:37 UTC，guard 每轮前后为 0（[STATUS](STATUS.txt)）。
- 判据在运行前写入脚本头：EQR、HS1a / HS1b、dec 速率 ≤ 1.01、HS2、HS3（首个请求 ≤ 1.01 A + 10 ms，后续 ≤ 1.02 A + 10 ms）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQR | PASS：greedy T = A 420/420，T = HX45 T 420/420（pass 356）；think T = HX45 T 105/105（pass 96） |
| HS1a | PASS：444 个配对请求输出全部相同，轮数相同（67,428），每轮 decode T/A 0.9754 |
| HS1b | PASS：decode ms/token 1.7950 → 1.7509（0.9754） |
| dec 速率 | 32,768：3.607 → 3.607（1.000）；204,800：4.118 → 4.016（0.975） |
| HS2 | PASS：4 × 24 个请求全部 200 且正常结束 |
| HS3 | PASS：32K 首个 2,530 vs 2,538 ms，200K 首个 16,358 vs 16,255 ms（限 16,428） |

- 服务端 spec：200K 每轮 8.452 → 8.243 ms（−2.5%），32K 8.212 → 8.208 ms。
- 32K 的 dec 问答几乎没变，原因未查 [待验证]。evalset（短上下文）和 200K 都是 −2.5%。

## 部署 [事实]

- 01:37 UTC 部署（[deploy.txt](deploy.txt)）：run.sh 在 `ASTRAL_Q4_DENSE_Q6=1` 之后加 `export ASTRAL_Q4_IQ_DQ3=1`。
- 服务进程的 exe 为 54c62ab9b56b5ed4，环境里有 DQ3=1，guard 不变。
- prod_check 9/11（[prod_check.json](prod_check.json)），未过的两项与以前相同：multi_turn、CLAMP 下过大的 max_tokens 返回 200。
- 回滚：`cp bin/astral.be27e83b bin/astral; cp run.sh.pre-hx46-20261215 run.sh; cp IDENTITY.json.pre-hx46-20261215 IDENTITY.json`，然后重启服务。
