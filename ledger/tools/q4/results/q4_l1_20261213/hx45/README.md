# HX45：6 位打包稠密权重的 B 类部署门（v3.0.435）→ DEPLOY，已上线

- 脚本：[q4_hux45_gate.sh](../../../q4_hux45_gate.sh)。设计与判据同 [HX42](../hx42/README.md)，运行前定好。
- 二进制：fork [be27e83](https://github.com/lkyprogramer/inkling-4090-engine/commit/be27e83b933ae8817bfe071dca4707671201148f)（sha 前缀 b8d329299d8582f0）。
  - int8 GEMM 只在 ≤ 1024 行时直接读 6 位打包行，更大的 chunk 先单独解包，见[窗口 36](../w36/README.md)；
  - f16 GEMM 直接读 6 位行；
  - 主 stream 的 workspace 在构建 session 时分配。
  - 前置窗口 37（[q4_l4_w37.sh](../../../q4_l4_w37.sh)，[w37_STATUS.txt](w37_STATUS.txt)）：selftest 822/0，新增 1100-token GEMM 用例。
- 两个 arm：
  - A：生产 v3.0.433；
  - T：A 加 `ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple ASTRAL_Q4_DENSE_Q6=1`。
- 文件：[verdict.txt](verdict.txt)、[STATUS.txt](STATUS.txt)、dec_*.jsonl、eq_*_T.jsonl、[deploy.txt](deploy.txt)、[prod_check.json](prod_check.json)。

## 结果 [事实]

| 判据 | 结果 |
|---|---|
| EQ1 / EQ2 | PASS：greedy 356 / 356（b 22 c 22），think 94 → 96 |
| EQR | PASS：greedy 420/420、think 105/105 与 HQ42 T6 相同；A 与 HX39 T 420/420、105/105 相同 |
| HS1a | PASS：39 个同输出请求，每轮 ms T/A 0.9796，轮数 1.0091 |
| HS1b | PASS：444 个配对 spec 请求，decode ms/token 1.8061 → 1.7887（0.9904） |
| dec 粗界 | 32K 3.798 → 3.659（0.963），200K 3.934 → 3.852（0.979） |
| HS2 | PASS |
| HS3 | PASS：首个请求 32K 2,533 vs 2,509 ms（1.0096），200K 16,309 vs 16,186 ms（1.0076）；追加请求 32K 346 vs 344、200K 77 vs 76 ms |

- 结论：**DEPLOY**。

## 上线

- 2026-12-14 18:43 UTC，用 [q4_deploy_hx45.sh](../../../q4_deploy_hx45.sh)：
  - 二进制换成 be27e83；
  - run.sh 在 `ASTRAL_Q4_TOPK5=1` 之后加 `ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple` 与 `ASTRAL_Q4_DENSE_Q6=1`；
  - 进程环境 Q6=1，driver guard 不变。
- prod_check 9/11。未过的两项与以前相同：multi_turn、CLAMP 开启时过大的 max_tokens 返回 200。
- 回滚：`cp bin/astral.beb0e0fe bin/astral; cp run.sh.pre-hx45-20261214 run.sh; cp IDENTITY.json.pre-hx45-20261214 IDENTITY.json`，然后重启服务。

## 解读

- [推断] HS3 是擦线通过的：T 的 32K 冷请求在 HX42 / HX43 / HX45 三次分别是 2,537 / 2,533 / 2,533 ms，A 这次偏慢（前两次 2,487 / 2,492）。T 冷 prefill 的真实代价约 +1–2%（32K）和 +0.8%（200K）。
- 换来的收益：spec decode −1 到 −4%，plain −7 到 −10%，显存 −360 MB。按事先定好的判据，这次上线。
