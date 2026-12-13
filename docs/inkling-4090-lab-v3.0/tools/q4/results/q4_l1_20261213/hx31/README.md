# HX31：ASTRAL_Q4_IQ_DQ 的 B 类门（质量 + HTTP）与上线（v3.0.425，2026-12-13）

脚本 [q4_hux31_gate.sh](../../../q4_hux31_gate.sh)、[q4_deploy_hx31.sh](../../../q4_deploy_hx31.sh)。两臂用同一个二进制 fork ae8b942（sha256 fc84c773…）：
- A = 生产环境（v3.0.424，含 PAR）；
- T = A + `ASTRAL_Q4_IQ_DQ=1`。

轮次 A1 T1 T2 A2 A3 T3，与 HX30 相同。每臂第 1 轮另跑 E 阶段题集：greedy 420 题、think 105 题。生产在 20:18–21:00 UTC 停机，guard unchanged。

## 质量 [事实]（[verdict.txt](verdict.txt)）

- **EQ1 PASS**（greedy 420 题）：A 352、T 350。
  - 只有 A 对 b = 10，只有 T 对 c = 8；b − c = 2 ≤ 1.64 √(b + c) = 6.96。
  - 137 题答案逐字相同。各任务、各深度的通过数相差都不超过 2。
- **EQ2 PASS**（think 105 题）：A 96、T 96，16 题答案相同。
- **A 臂可复现：** 420 题 greedy 和 105 题 think 的答案哈希与 v3.0.424 定标（[q4_e_cal](../../q4_e_cal_20261213/README.md)）全部相同。所以 T 臂的差别来自 DQ，不是运行间波动。T 臂答案见 [eq_greedy_T.jsonl](eq_greedy_T.jsonl)、[eq_think_T.jsonl](eq_think_T.jsonl)。
- **题集上的速度**（附带）：
  - greedy 合计 A 769 s / 387,957 token（1.98 ms/token），T 724 s / 384,422 token（1.88）；
  - 137 题相同答案的耗时 T/A = 0.954；
  - think 2.10 → 2.00 ms/token。

## HTTP 门 [事实]

- HT1 PASS：每轮 36 条记录，检查全部通过。
- **HT2 FAIL**：greedy 解码 T/A 几何平均 32K 1.041、200K 0.934（门限 ≤ 0.99）。
- **HT3 FAIL**：32K tool 总时长 541 vs 468 ms，200K followup 227 vs 193 ms。
- HT4（只报告）和 think 摘要：两臂不同，符合 B 类预期。
- 结论 **HX31 HOLD**。

## 为什么速度规则不适用 [推断]

- HT2 和 HT3 是按 A 类设计的：两臂文本相同，逐条请求比较。B 类的两臂文本不同，每条请求的长度和接受率都跟着变。
- 32K 面板里只有 tool 一条请求超过 64 个 token。这一条在 A 自己的三轮里就是 3.59–4.48 ms/token，波动比要测的差别大。
- 因此另设按多条不同回答汇总的速度门：HX32（[结果](../hx32/README.md)），重跑为 HX33（[结果](../hx33/README.md)）。质量门 EQ1/EQ2 不变，沿用本次结果。

## 上线（HX33 DEPLOY 之后）[事实]（[deploy.txt](deploy.txt)）

- 21:15:48 UTC 重启，21:16:19 /health 正常。进程 exe sha256 fc84c773，环境里有 DQ=1，guard unchanged。
- 备份：bin/astral.74b45fe7、run.sh.pre-hx31-20261213、IDENTITY.json.pre-hx31-20261213。
- [prod_check.json](prod_check.json) 9/11，两个 FAIL 与之前相同（multi_turn、CLAMP）。
- 当前生产配置见 [prod_run.sh](prod_run.sh)（已去掉密钥行）和 [prod_IDENTITY.json](prod_IDENTITY.json)。回滚链：ae8b942 → 74b45fe → c5e0b31 → 4dfa4c4 → a82adce → 805bf50。
- 回滚：在 /home/hhtele/qwen4-prod 下 `cp bin/astral.74b45fe7 bin/astral; cp run.sh.pre-hx31-20261213 run.sh; cp IDENTITY.json.pre-hx31-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service`。
