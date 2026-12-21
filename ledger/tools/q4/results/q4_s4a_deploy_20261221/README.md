# S4-a 上线：设备侧采样候选（v3.0.491）

日期 2026-12-21（UTC）。v3.0.490 的门通过后，用户确认部署。

## 结论

**已上线。** 生产换成 fork `b0399f7` 的二进制（sha256 `be323762…`），run.sh 新增一行 `export ASTRAL_Q4_SAMPLE_SEL=1`。真实客户端 HTTP 门通过；部署停机 46 s，服务进程环境里有开关，经 nginx 的检查全部通过。按 v3.0.490 的 Pi 回放门，采样请求每个投机轮 −2.07%（7,989.8 → 7,824.6 µs），输出逐位相同；greedy 请求不走这条路径，不受影响。

## HTTP 门（pi + Codex 真实客户端）

脚本 [q4_s4a_http.sh](../../s4/q4_s4a_http.sh)，内部调用 [q4_sched_http.sh](../../sched/q4_sched_http.sh)（`PI_WRAP=pi-pa`，与 v3.0.479、v3.0.485 相同）。实验室服务器用 b0399f7 二进制、生产开关加 `ASTRAL_Q4_SAMPLE_SEL=1`（[http/http.txt](http/http.txt)）。生产停 08:40:41 → 08:44:33（4090 本地时间），约 3 分 52 秒，由门脚本恢复。结果 [事实]：

| 检查 | 结果 |
|---|---|
| 11 步（pi p1–p4，Codex x1–x4）全部 rc 0 | 通过（[http/steps.txt](http/steps.txt)） |
| 答案检查 7 项（nonce 三问、100K 文档密码两问、IncompleteRead 行号、check_b） | 7 / 7 PASS |
| X3 子代理读 nonce、X4 codex review 指出跳过的首个元素 | PASS / True |
| 服务日志 panic / error 行 | 0 |
| 请求 45 个：stop 43、length 2；思考预算 16,384，强制收尾 0 | 正常（[http/think.txt](http/think.txt)） |

- 2 个 `length` 是门脚本数 token 的请求（`max_output_tokens: 1`），以前的 HTTP 门同样如此。
- 各请求的复用、parking、首 token 时间见 [http/http_sum.txt](http/http_sum.txt)。这些请求都很短，HTTP 门只验证功能和体验，不用来测速度。

## 上线

脚本 [q4_deploy_s4a.sh](../../s4/q4_deploy_s4a.sh)，输出 [deploy_s4a.txt](deploy_s4a.txt) [事实]：

- 生产请求日志空闲 14,539 s 后停服务，备份后换二进制，写 run.sh 和 IDENTITY.json。停机 08:45:18 → 08:46:04（4090 本地时间），46 s。
- 进程运行 `bin/astral`；环境里 `ASTRAL_Q4_Q6MMA_PIPE=1` 计 1、`ASTRAL_Q4_SAMPLE_SEL=1` 计 1，ASTRAL_ 变量 104 个（原 103 个加这一个）。driver guard 前后 unchanged。
- 经 nginx（28343）：无 key 401；模型目录正常；chat 流和 Responses 流的答案都是 '391'；codex exec 读到 nonce。4 个检查请求都以 spec-sampled 模式正常结束，说明走的正是新路径。
- 上线后空闲显存 4,335 MiB，与 v3.0.490 恢复后相同。
- 开关单独成行，放在 `ASTRAL_Q4_Q6MMA_PIPE=1` 之后。
- fork：`b0399f7` 快进推送到 main；`ce70e3a` 更新了示例脚本、README、benchmark 页和 CHANGELOG。

## 仍待验证

- [待验证] v3.0.490 里 dec 32K 的 12 个 greedy 请求慢 0.95%。S4-a 不碰 greedy 路径，没有单独复测。

## 回滚

```bash
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service
cp bin/astral.11f28ca7 bin/astral; cp run.sh.pre-s4a-20261221 run.sh; cp IDENTITY.json.pre-s4a-20261221 IDENTITY.json
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
```

只关开关、保留二进制：删掉 run.sh 里的 `export ASTRAL_Q4_SAMPLE_SEL=1` 一行并重启。
