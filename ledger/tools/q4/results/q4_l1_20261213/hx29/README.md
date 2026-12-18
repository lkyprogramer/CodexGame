# HX29：L1 部署候选的 HTTP 门与上线（v3.0.423，2026-12-13）

脚本 [q4_hux29_gate.sh](../../../q4_hux29_gate.sh)、[q4_deploy_hx29.sh](../../../q4_deploy_hx29.sh)。两臂用同一个二进制 fork [c5e0b31](https://github.com/lkyprogramer/inkling-4090-engine/commit/c5e0b3193ee3eb2f5685296b0397f45ff6fc1f2d)（sha256 871f3d4e…）。A = 生产 run.sh 的环境（v3.0.418），T = A + `ASTRAL_Q4_IQ_MRX=1 ASTRAL_Q4_TOPK_SEG=1 ASTRAL_Q4_DRAFT_ATTN2=1 ASTRAL_Q4_DRAFT_VOCAB=<64K 词表>`。轮次 A1 T1 T2 A2 A3 T3，每轮 think 32K / 200K 与 greedy 32K / 200K 四组（q4_http_ux2.py，--grow 4）。生产停机 18:15–18:24 UTC，guard unchanged。

## 门 [事实]（[verdict.txt](verdict.txt)）

| 门 | 结果 |
|---|---|
| HT1 每个请求 200 且检查全部通过，各轮记录数相同 | PASS（每轮 36 条） |
| HT2 greedy 解码 ms/token，T/A 几何平均 ≤ 0.97 | PASS：32K 0.899，200K 0.803 |
| HT3 首个有效输出 T ≤ 1.02 × A + 10 ms | PASS，无超出 |
| HT4 greedy 各请求的 content / reasoning / 工具调用摘要两臂相同 | PASS（54 对） |

- 解码：32K tool 4.70 → 4.23 ms/token，200K tool 5.11 → 4.31，200K followup 5.86 → 4.48。
- 请求总时长（中位数）：200K tool 1187 → 973 ms，think 32K followup 700 → 465 ms。冷启动的首个输出不变（prefill 没改）。

## think 组的摘要 [事实 + 推断]

- 同轮 A/T 的 think 摘要：第 1 轮 18/18 相同，第 2 轮 17/18，第 3 轮 8/18（第一个不同是 32K tool：A 180 个 token，T 173 个，两者都正常回答）。HX28 三轮都是 18/18。不同轮之间提示带轮号，不可比。
- [事实] 采样用按位置取的 Gumbel 噪声（Philox）：每个位置取 argmax(logit / T + g)，草稿的 token 与此相同才被接受。所以只要目标的 logits 逐位不变，草稿换了也不改变采样结果。
- [推断] DRAFT_VOCAB 改变了草稿，接受的长度跟着变，同一位置会落在不同宽度的 verify 里。不同宽度的 logits 在低位上有差别，T = 1 时偶尔会让 argmax 翻转。greedy 54 对全部相同，与“只在低位”一致。
- [待验证] 同一配置下 verify 宽度对 logits 的影响，以及 think 模式的答对率，放到 E 阶段题集定标（窗口 5）里验证。

## 上线 [事实]

- [deploy.txt](deploy.txt)：备份 bin/astral.4dfa4c4c、run.sh.pre-hx29-20261213、IDENTITY.json.pre-hx29-20261213；新二进制与词表（draft_vocab_freq64k.txt，sha256 c6eef9bf…）先写临时文件再 rename；在 PARK 那一行后面加一行 export。18:26:33 UTC 重启，30 s 后 /health 正常，guard unchanged。
- 运行中进程的环境里有四个变量，/proc/PID/exe 的 sha256 是 871f3d4e。
- [prod_check.json](prod_check.json) 9/11：两个 FAIL 与 v3.0.416/417 相同（multi_turn 的 max_tokens=50 被思考用完；too_large 得到 200，是 CLAMP 的有意行为）。
- [prod_run.sh](prod_run.sh)、[prod_IDENTITY.json](prod_IDENTITY.json)：IDENTITY 的 previous 链为 4dfa4c4 → a82adce → 805bf50，每层都有回滚命令。
- 回滚：`cp bin/astral.4dfa4c4c bin/astral; cp run.sh.pre-hx29-20261213 run.sh; cp IDENTITY.json.pre-hx29-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service`（在 /home/hhtele/qwen4-prod 下执行）。
