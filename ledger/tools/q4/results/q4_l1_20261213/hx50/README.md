# L4 HX50：宽 verify 6 位稠密张量核的 B 类部署门 → DEPLOY（v3.0.442，2026-12-15）

- 脚本 [q4_hux50_gate.sh](../../../q4_hux50_gate.sh)，二进制 fork [200be5a](https://github.com/lkyprogramer/inkling-4090-engine/commit/200be5a06c3435fd02f6b78d26af8b8e3282f320)。两臂用同一个二进制：
  - A = 生产 v3.0.439；
  - T = A + `ASTRAL_Q4_DENSE_TC_MIN=2`（宽度 3–8 的 verify 走 `astral_gemv_q6_mma`）。
- 判据沿用 [HX45](../hx45/README.md) 的 B 类模板，运行前定好（见脚本头）。不设 EQR，A / T 与 HX48 T 的相同数只作报告。
- 生产停机期间运行（07:58–08:35 UTC），guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQ1 | PASS：greedy 420 题，A 356、T 351；b 19、c 14（上限 9.42）；输出相同 138 |
| EQ2 | PASS：think 105 题，A 96、T 94；相同 16 |
| HS1a | PASS：138 个输出全同的请求，轮数 T/A 1.0009，每轮 decode T/A 0.9357 |
| HS1b | PASS：444 个配对 spec 请求，decode ms/token 1.7018 → 1.6090（0.9455） |
| dec 速率 | 32,768：0.988；204,800：0.994 |
| HS2 | PASS：每轮 24/24 返回 200 且正常结束。T2 的 32K 有 1 条 26 token 的自然 stop（dec 脚本记 rc=3，不属 HS2 失败） |
| HS3 | PASS：首个请求 32K 2515 vs 2490 ms、200K 16174 vs 16112 ms；后续 345 vs 336、78 vs 77 ms |

- 服务端每轮（≥ 20K 提示）：32K 7.802 → 7.670 ms，200K 8.107 → 7.886 ms（−2.7%）。token/轮 2.24 → 2.23、2.18 → 2.13。
- A 与 HX48 T（生产 v3.0.439）greedy 420/420、think 105/105 相同，说明 A 臂复现了生产。

## 质量细项 [推断]

- greedy 分桶里 F1.perm 16 / 32 下降（13→8、9→5），perm 4 / 8 上升（17→18、15→17）。合计 perm −5，其他族 ±1。
- HX45 里同为 B 类，同一个桶也出现过 ±3 的摆动（A 10 vs T 13）；同一个生产 A 在不同版本之间也差 3。按预定判据属噪声，但 F1.perm 深层是最敏感的族，下一个 B 类门要单独看它。

## 部署

- 2026-12-15 08:35 UTC 执行 [q4_deploy_hx50.sh](../../../q4_deploy_hx50.sh)（[deploy.txt](deploy.txt)）：换二进制（sha 前缀 beab47241466cd22），run.sh 加 `ASTRAL_Q4_DENSE_TC_MIN=2`，更新 IDENTITY.json。
- 按用户 2026-12-15 的要求，生产保持停机（inactive），恢复时再跑 prod_check。
- 回滚：bin/astral.87031fba、run.sh.pre-hx50-20261215、IDENTITY.json.pre-hx50-20261215。
