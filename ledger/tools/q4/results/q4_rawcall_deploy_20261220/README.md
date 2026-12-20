# Qwen4 工具调用解析失败不再中断请求（v3.0.485）

日期 2026-12-20（UTC）。v3.0.484 的报告建议修 Qwen4 引擎处理格式错误工具调用的方式，用户确认后实施并上线。

## 结论

**已上线。** 生产换成 fork `11f28ca` 的二进制（sha256 `35816a65…`），环境变量不变。模型写出解析不了的工具调用时，引擎不再返回 `invalid_tool_call` 错误、结束整个请求，而是把这次调用连同原文一起交给客户端，`arguments` 填原文，不是 JSON。pi 和 Codex 收到后不会执行，而是把解析错误作为工具结果回给模型，由模型重写调用 [事实，pi 已实测；Codex 见限制]。部署停机 46 s。

## 问题

- [事实] v3.0.484 的 144 次尝试里，Qwen4 的 t09 r2 一次请求以 `tool call 0: invalid function/parameter markup` 结束，pi 把它当作 API 错误，任务就此中断。该尝试按规则作废重跑。
- [事实] 引擎的严格解析器（`parse_call`）对有歧义的标记直接判无效，比如值里出现另一个已声明参数的开头行，或者关闭行后面跟着未声明的参数。这是为了防止文件内容里的 `</parameter>` 被切成注入的参数，属于有意设计。只要有一个调用判无效，整批调用就失败，整个请求返回错误。
- [待验证] 那次调用的原文没有被记录（引擎不回传调用原文，采集网关只记录了推理文本），所以不知道它具体错在哪一种格式。
- [事实] 生产采集网关自 12-18 起记录的 199 个真实请求里，这类错误 0 次。

## 改动（fork `11f28ca`，补丁 [`fork_11f28ca.patch`](../../rawcall/fork_11f28ca.patch)）

- `Qwen4Parser::tool_calls`：调用已闭合且严格解析通过时，输出与原来逐字相同。调用没有闭合（回答在调用中途结束），或严格解析不通过时，输出 `{"name": NAME, "arguments": 原文}`。原文必须以 `<function=NAME>` 开头，所以首字符是 `<`，任何客户端都不会把它当成 JSON。连函数名都没有的调用仍然让请求失败。
- 严格解析器一字未改：不切值，不猜参数，防注入的判定保持不变。原文只交给客户端，引擎不据此执行任何东西。
- 渲染：客户端在历史里原样送回这类调用时（Codex 会这样做），按生成时的文本渲染，所以前缀复用不受影响。pi 送回的是 `{}`，渲染成空参数调用，只在这一轮前缀复用失配，之后正常。
- `/v1/responses` 同样适用，输出 `function_call` 项。未知工具名、`parallel_tool_calls: false` 时出现多个调用，这两种情况仍然让请求失败，行为不变。
- 新增单测 2 个：`calls_that_do_not_parse_go_out_raw_and_render_back_as_generated`、`calls_that_do_not_parse_go_to_the_client_raw`。`failed_and_cut_answers_run_no_tool` 的失败用例改为“没有函数名”。fork CHANGELOG 的说明在 `c09b7db`。
- 为什么不在引擎里放宽解析：放宽就会重新引入严格解析器要防的切值和注入。交还客户端是 OpenAI 协议允许的路径（`arguments` 本来就可能不是合法 JSON），客户端已经有现成的处理，错误也交给了能修正它的模型。

## 验证

| 检查 | 结果 |
|---|---|
| fmt、clippy（[check_precheck.txt](check_precheck.txt)） | 0 / 0。api 的 2 条警告在 qwen4chat.rs 第 319、364 行，早已存在 |
| `cargo test -p astral-api --lib`（[check_run.txt](check_run.txt)） | 69 passed, 0 failed |
| pi 真实客户端对模拟服务器（[mock_pi.txt](mock_pi.txt)，脚本 [`pi_rawcall_mock.sh`](../../rawcall/pi_rawcall_mock.sh)） | pi 没有执行这次调用，回给模型 `Invalid arguments for tool "bash" … Received arguments: <原文>`，下一轮继续，退出码 0 |
| pi 的 JSON 修复对 6 种原文样例 | 全部判为参数错误、参数为空，不会误执行 |
| 真实客户端 HTTP 门（[http/](http/)，脚本 [`q4_rawcall_http.sh`](../../rawcall/q4_rawcall_http.sh)） | 11 步 rc 全为 0；答案检查 6 / 7，x1_2 FAIL（见下）；服务日志 panic / error 0 行；43 个请求：stop 41、length 2（门脚本数 token 的请求），强制收尾 0 |
| 上线后经 nginx（[deploy_rawcall.txt](deploy_rawcall.txt)） | 无 key 401；目录正常；chat 流和 Responses 流答案都是 '391'；codex exec 读到 nonce |

- **x1_2 FAIL 与本次改动无关** [事实]。这一步是 Codex 把 nonce 倒过来写，期望 `f096468fc40…`，模型答成 `f09646f8fc40…`，相邻两位写反了。这一轮没有任何工具调用；整个门里也没有一次调用走到新的原文路径（各 jsonl 里 `<function=` 计 0 次）。不含工具调用的回答执行的代码与原来完全相同。采样温度为 1，v3.0.465 和 v3.0.479 的门里这一项都通过。上线后在生产上用同一问题测了 5 次，5 / 5 正确（[prod_reverse.txt](prod_reverse.txt)，脚本 [`prod_reverse_check.sh`](../../rawcall/prod_reverse_check.sh)）。没有为重跑这一项再停一次生产。
- 没法用真实模型按需复现格式错误（v3.0.484 中 72 次出现 1 次），所以端到端的证据是单测加 pi 对模拟服务器的实测。Codex 对非 JSON 参数的处理没有实测 [待验证]，单测只覆盖到引擎输出的 `function_call` 项。

## 上线

脚本 [`q4_deploy_rawcall.sh`](../../rawcall/q4_deploy_rawcall.sh)，输出 [deploy_rawcall.txt](deploy_rawcall.txt) [事实]：

- 生产请求日志空闲 29,280 s 后停服务，备份后换二进制。run.sh 只加注释，IDENTITY.json 同步更新。停机 16:15:13 → 16:15:59（4090 本地时间），46 s。
- 进程运行 `bin/astral`，环境变量 103 个，与原来相同（`ASTRAL_Q4_Q6MMA_PIPE=1` 仍在）；driver guard 前后 unchanged。
- HTTP 门另停了一次生产，16:09:48 → 16:13:29，约 3 分 40 秒，由门脚本自动恢复。
- 构建和单测脚本：[`rawcall_check.sh`](../../rawcall/rawcall_check.sh)、[`rawcall_build.sh`](../../rawcall/rawcall_build.sh)。

## 回滚

```bash
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service
cp bin/astral.9f075d42 bin/astral; cp run.sh.pre-raw-20261220 run.sh; cp IDENTITY.json.pre-raw-20261220 IDENTITY.json
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
```
