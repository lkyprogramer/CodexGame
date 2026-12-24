# 安全修复批次 1–3 的验证与上线（v3.0.506，2026-12-24）

**结论：已上线，检查全部通过。** 生产由 fork `ef90d89` 换成 `3926366`，只换二进制，环境变量、草稿和参数不变，停机 50 s。修了三个能在 GPU 上复现的引擎缺陷，并给请求输入加了上限；输出与旧二进制逐位相同。

## 修了什么

| 提交 | 内容 |
|---|---|
| `c080af1` | `/v1/responses` 工具名和 namespace 名最多 128 字节，名称加描述合计 4 MiB；响应只回显服务端读取的工具字段；Inkling 消息 `name` 最多 256 字节；call id 改为哈希查找；未知字段每个请求一行日志 |
| `481a1f4` | 主机层腾空间后按版本号或 token 重新找会话和共享前缀；引擎停止后 `/health` 返回 503 |
| `e25d142` | 冷启动忘掉上一个 prompt 末尾 checkpoint 对应的 prompt；别的运行的 checkpoint 不再重新生效 |

## 复现

[repro.txt](repro.txt)，脚本 [secfix_e2e.py](../../secfix/secfix_e2e.py)。文档和其中的"密码"都是随机生成的测试数据。为了触发逐出，主机层缩到 768 MiB。

| 缺陷 | `ef90d89` | 新 |
|---|---|---|
| 续写用到了别的会话的 K/V | 3 / 3 答出了另一份文档里的密码 | 0 / 3 |
| 共享前缀的旧下标（`switch`） | 引擎线程 panic，之后请求全部 503，`/health` 仍是 200 | 正常 |
| 会话移出显存时的旧下标（`demote`） | panic 3 次，其中 2 次在 KVPOOL + SESSIONS=4 下 | 正常 |

- [事实] 第一项要关掉 `SESSIONS`，并且后台请求在超过 8,192 token 的 system 段里让出才会出现。生产开着 4 会话，走轮流而不是让出，所以这条路径在当前配置下到不了。
- [推断] 第三项在生产配置下可能发生，条件是主机层（上限 30 GiB）放不下要移出的会话，例如内存紧张时。
- `switch_pool` 里的同类问题没有在旧二进制上复现；从主机取回时的两条 checkpoint 路径只有单元测试。

## 门控

二进制 sha256 `e05c3391…`，对照 `5f10f250…`（`ef90d89`）。证据：[STATUS_gate.txt](STATUS_gate.txt)。脚本是 [prs_gate.sh](../../prs/prs_gate.sh)，只改了对照的 sha 和输出目录。

| 检查 | 结果 |
|---|---|
| fmt、CI 的 clippy 门禁、workspace 测试 | 通过；GitHub CI 通过 |
| 完整 selftest | 877 / 877 |
| 单会话 30 + 12 + 102 个请求，对旧二进制 | 全部逐位相同 |
| 关合批，3 并发 30、中途断开 30、大会话 12，对单独跑 | 全部逐位相同 |
| 144 条提示词的 token id | 全部相同 |
| 每轮耗时 / prefill，新 / 旧 | 1.0054 / 1.0051（各一遍） |
| HTTP 检查 | 12 / 12 |

## 真实客户端 HTTP 门

证据：[http_steps.txt](http_steps.txt)、[http_checks.txt](http_checks.txt)。

- [事实] 第一遍 14 步 rc 全 0，但 x1_2（倒写 24 位随机串）漏了一个字符，判 FAIL，没有据此上线。
- [事实] 用 40 个随机串、固定种子对照：新旧二进制的输出 40 / 40 相同，两边都答对 36 个。这一项约一成的失误来自模型，与改动无关。
- [事实] 完整重跑一遍，14 步 rc 全 0，答案全对，panic 0 行，driver guard 未变。

## 上线

证据 [deploy.txt](deploy.txt)，脚本 [secfix_deploy.sh](../../secfix/secfix_deploy.sh)。

- [事实] 运行中的二进制与门控用的相同，113 个 `ASTRAL_` 变量不变；经 nginx 的检查通过，引擎端口 HTTP 检查 12 / 12，panic 0 行，剩余显存 1,557 MiB。
- 生产当天共停 9 次，合计约 62 分钟，每次停之前请求日志都已空闲 1.5 小时以上，均已恢复。其中第一次约 5 分钟是测试参数写错。

## 回滚

停服务后执行，再启动：

```
cp bin/astral.ef90d896 bin/astral
cp run.sh.pre-secfix-20261224 run.sh
cp IDENTITY.json.pre-secfix-20261224 IDENTITY.json
```
