# V1 上线：稠密六位 verify GEMV 流水（v3.0.479）

日期 2026-12-19（UTC）。v3.0.478 的服务器门 GO 后，用户确认部署。

## 结论

**已上线。** 生产换成 fork `9f075d4` 的二进制（sha256 `b68e6855…`），run.sh 新增一行 `export ASTRAL_Q4_Q6MMA_PIPE=1`。真实客户端 HTTP 门通过；部署停机 45 s，服务进程环境里有开关，经 nginx 的检查全部通过。按 v3.0.478 的标准集门，服务器每个投机轮耗时 −2.6%，输出逐 token 相同，冷 prefill 不变。

## HTTP 门（pi + Codex 真实客户端）

脚本 [q4_v1_479_http.sh](../../q4_v1_479_http.sh)，内部调用 [q4_sched_http.sh](../../sched/q4_sched_http.sh)（`PI_WRAP=pi-pa`，与 v3.0.465 相同）。实验室服务器用 9f075d4 二进制、生产开关和 `ASTRAL_Q4_Q6MMA_PIPE=1`（[http/http.txt](http/http.txt)）。生产停 3 分 28 秒。结果 [事实]：

| 检查 | 结果 |
|---|---|
| 11 步（pi p1–p4，Codex x1–x4）全部 rc 0 | 通过（[http/steps.txt](http/steps.txt)） |
| 答案检查 7 项（nonce 三问、100K 文档密码两问、IncompleteRead 行号、check_b） | 7 / 7 PASS |
| X3 子代理读 nonce、X4 codex review 指出跳过的首个元素 | PASS / True |
| 服务日志 panic / error 行 | 0 |
| 请求 48 个：stop 46、length 2；思考预算 16,384，强制收尾 0 | 正常（[http/think.txt](http/think.txt)） |

- 2 个 `length` 是门脚本数 token 的请求（`max_output_tokens: 1`），以前的 HTTP 门同样如此。
- 各请求的复用、parking、首 token 时间见 [http/http_sum.txt](http/http_sum.txt)。

## 上线

脚本 [q4_deploy_v1.sh](../../q4_deploy_v1.sh)，输出 [deploy_v1.txt](deploy_v1.txt) [事实]：

- 先确认生产请求日志空闲 ≥ 120 s，再停服务、备份、换二进制、写 run.sh 和 IDENTITY.json。停机 20:32:02 → 20:32:47（4090 本地时间），45 s。
- 进程确实运行 `bin/astral`，环境里 `ASTRAL_Q4_Q6MMA_PIPE=1` 计 1；driver guard 前后 unchanged。
- 经 nginx（28343）：无 key 401；模型目录正常；chat 流和 Responses 流的答案都是 '391'；codex exec 读到 nonce。4 个检查请求都以 spec-sampled 模式正常结束。
- 开关单独成行，放在 `ASTRAL_Q4_LOOKUP=8` 之后，不在 PARK 行上。实验室的 hp_serve.sh 复制生产环境时会带上它，输出逐位相同，不影响逐位门。
- fork 文档：`45822e9`（main）更新了示例脚本、README、benchmark 页和 CHANGELOG。

## 回滚

```bash
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service
cp bin/astral.cc8ebbd4 bin/astral; cp run.sh.pre-v1-20261219 run.sh; cp IDENTITY.json.pre-v1-20261219 IDENTITY.json
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
```

只关流水、保留二进制：删掉 run.sh 里的 `export ASTRAL_Q4_Q6MMA_PIPE=1` 一行并重启。
