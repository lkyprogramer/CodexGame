# L4 HX51：`astral_gemv_q6_mma` 展开的 A 类部署门 → DEPLOY（v3.0.443，2026-12-15）

- 脚本 [q4_hux51_gate.sh](../../../q4_hux51_gate.sh)。改动在二进制里，环境不变：
  - A = 二进制 200be5a（v3.0.442 部署）+ 生产环境；
  - T = 二进制 fork [3541145](https://github.com/lkyprogramer/inkling-4090-engine/commit/35411458b94491c28558a0f02e704a90daacadf9) + 同一环境。
- 判据同 [HX49](../hx49/README.md)，EQR 参照为 [HX50](../hx50/README.md) T。生产停机期间运行（09:16–09:48 UTC），guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQR | PASS：greedy T = A 420/420，T = HX50 T 420/420；think 105/105 |
| HS1a | PASS：444 个配对请求输出全同，轮数相同，每轮 decode T/A 0.9866 |
| HS1b | PASS：decode ms/token 1.6115 → 1.5899 |
| dec 速率 | 32,768：0.999；204,800：0.996 |
| HS2 / HS3 | PASS |

- 服务端每轮：32K 7.645 → 7.636 ms，200K 7.859 → 7.827 ms。

## 部署

- 2026-12-15 09:49 UTC 执行 [q4_deploy_hx51.sh](../../../q4_deploy_hx51.sh)（[deploy.txt](deploy.txt)）。只换二进制（sha 前缀 c127438441338ade），run.sh 只加注释，更新 IDENTITY.json。
- 生产保持停机（用户 2026-12-15 要求）。
- 回滚：bin/astral.200be5a0、run.sh.pre-hx51-20261215、IDENTITY.json.pre-hx51-20261215。
