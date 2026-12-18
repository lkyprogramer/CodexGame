# HX30：ASTRAL_Q4_PAR 的 HTTP 门与上线（v3.0.424，2026-12-13）

脚本 [q4_hux30_gate.sh](../../../q4_hux30_gate.sh)、[q4_deploy_hx30.sh](../../../q4_deploy_hx30.sh)。两臂用同一个二进制 fork 74b45fe（sha256 9a27b612…）。A = 生产环境（v3.0.423），T = A + `ASTRAL_Q4_PAR=1`。轮次 A1 T1 T2 A2 A3 T3，与 HX29 相同。生产在 19:31–19:40 UTC 停机，guard unchanged。

## 门 [事实]（[verdict.txt](verdict.txt)）

- HT1 PASS：每轮 36 条记录，检查全部通过。
- HT2 PASS：greedy 解码 T/A 几何平均 32K 0.969、200K 0.971（门限 ≤ 0.99）。例如 200K tool 4.65 → 4.51 ms/token，32K tool 4.24 → 4.11。
- HT3 PASS：首个有效输出无超出。
- HT4 PASS：greedy 摘要 54 对全同。
- think 摘要三轮全部相同。与 HX29 不同，这次草稿和 verify 宽度都没变，符合 A 类的预期。

## 上线 [事实]

- **第一次尝试失败**（[deploy_attempt1.txt](deploy_attempt1.txt)）：
  - 脚本先备份（bin/astral.c5e0b319、run.sh.pre-hx30-20261213、IDENTITY.json.pre-hx30-20261213），并换上新二进制；
  - 随后检查 run.sh 时，`"ASTRAL_Q4_PAR" not in s` 误匹配了已有的 `ASTRAL_Q4_PARK=3400`，断言失败；
  - 窗口脚本的兜底把生产按原 run.sh 启起来。新二进制不设 PAR 时与 c5e0b31 的配置等价，所以这段时间服务正常。
- **修正**：检查改为 `ASTRAL_Q4_PAR=`，并增加续跑分支。续跑先核对备份二进制的 sha256 是 c5e0b31，当前二进制是 74b45fe，run.sh 和 IDENTITY 与各自的备份完全相同，再往下走。
- **第二次**（[deploy.txt](deploy.txt)）：19:43:27 UTC 重启，30 s 后 /health 正常。进程的 exe sha256 是 9a27b612，环境里有 PAR=1，guard unchanged。
- [prod_check.json](prod_check.json) 9/11，两个 FAIL 与之前相同（multi_turn 的思考预算、CLAMP）。
- IDENTITY 的回滚链：74b45fe → c5e0b31 → 4dfa4c4 → a82adce → 805bf50。回滚：在 /home/hhtele/qwen4-prod 下 `cp bin/astral.c5e0b319 bin/astral; cp run.sh.pre-hx30-20261213 run.sh; cp IDENTITY.json.pre-hx30-20261213 IDENTITY.json; sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service`。
