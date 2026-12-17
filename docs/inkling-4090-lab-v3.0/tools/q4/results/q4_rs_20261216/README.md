# Codex App 接入：原生 `/v1/responses`（v3.0.456，2026-12-16）

**结论**
- **已实现**：fork 0e7e070（已推送）新增 `POST /v1/responses`（无状态子集）和 `GET /v1/codex/models`，由 `ASTRAL_RESPONSES=1` 开启，默认关闭。引擎和 kernel 没有改动。
- **工具参数边界补丁一并完成**（Chat 与 Responses 共用 `parse_call`）：真实流量 2,983 个工具调用，新旧解析结果逐个相同。
- **自测全部通过**：
  - CPU 单测 53 个（新增 7 个）；fmt=0，clippy=0，诊断数与 009a130 相同；
  - Codex 0.178.0-alpha.5 端到端 A2（读文件 + 追问）、A3（修 bug + 隐藏测试）、A4（取消 / 输出上限 / 拒绝 / 队列满）、A5（18 万 token 长会话 + 自动压缩）全部通过。
- **前缀复用**：会话内续写 97.6–99.9%，与 pi 相当。
  - 例外是 Codex 的压缩请求：它不带 tools，模板开头就变了，只能冷 prefill（17.6 万 token 用 13.7 s）。
- **部署与上线**：先只更新生产文件。A1 通过后，用户于 12-17 同意恢复生产，经 nginx 28343 验证通过，Chat 与 Responses 共存（见文末"A1 与恢复生产"）。实验室服务已停。

## 实现（fork 0e7e070，`crates/api/src/responses.rs` 等）

- **输入转换**：input 先转成 Chat 请求会发送的 messages，再走同一个模板和 parser。这样同一段对话不论走哪个接口，prompt 都相同，已有的前缀复用和 park 直接生效。
  - reasoning 条目带着 `reasoning_text` 原文返回，并作为 `reasoning_content` 重新渲染。
  - namespace 里的函数在模型侧显示为 `<namespace>__<name>`，再映射回去；名字冲突返回 400。
  - 只有加密内容的 reasoning（来自其他模型）返回 400。
- **拒绝的字段**（明确报错，不静默忽略）：
  - 有状态的请求：`store: true`、`previous_response_id`、`conversation`、`item_reference`、`background`；
  - 其他：`tool_choice` 不是 auto、`text.format` 不是 text、非 function / namespace 的工具、图片输入。
- **默认值**：
  - 没有采样字段时，用发布方推荐的 1.0 / 0.95 / 20；
  - 没有 `max_output_tokens` 时，上限为 `ASTRAL_RESPONSES_MAX_OUTPUT`（32,768）与剩余上下文中的较小值；
  - effort 支持 low / high / xhigh / off。
- **事件状态机**：
  - reasoning 和 message 流式输出；
  - 工具调用要等整批都能解析，才发出 `output_item.done`。Codex 在这个事件上立即执行工具，所以解析失败的批次不会执行任何工具。
  - 失败返回 `response.failed`，错误码为 `invalid_tool_call` 或 `server_error`；
  - 输出被截断时返回 `response.incomplete`，原因为 `max_output_tokens`；
  - 队列满返回 503 `server_is_overloaded`；超出上下文返回 400 `context_length_exceeded`；
  - 每 15 s 发一次 `response.in_progress`，用于保活；
  - usage 包含 cached_tokens 和 reasoning_tokens。
- **catalog**：`ASTRAL_CODEX_CATALOG` 指向的 JSON 文件，启动时校验一次（slug 必须等于服务名）。由 `codex/codex_catalog.py` 生成：
  - base_instructions 用 Codex 同版本的 `models-manager/prompt.md`（20,903 字节，sha 前缀 ac8ae107…）；
  - 上下文窗口 206,848；`auto_compact_token_limit` 设为 170,000，这样压缩时剩余上下文还能放下默认输出上限；
  - 不提供 freeform apply_patch（Codex 仍会拦截 shell 中的 apply_patch）。
- **parse_call 规则**：
  - 一个值在 `\n</parameter>` 处结束，条件是其后紧跟正文结尾，或下一个声明过的键的块；
  - 以下情况整个调用无效，不再截断或注入参数：
    - 闭合行后紧跟未声明键的块；
    - 值里出现已声明键的开头行；
    - 块之间夹杂文字；
    - 键重复；
  - 值保留 `\r\n`；
  - 没有 schema 的工具接受任意键。

## 核对与自测

| 项 | 结果 | 回执 |
|---|---|---|
| CPU 单测 | 53/53 通过：Responses 6 个（与 Chat 渲染逐 token 相同、拒绝表、流式事件顺序与 usage、工具调用回放的前缀性质、失败与截断不执行工具、catalog / 超长 / 路由关闭）；parse_call 1 个 | `unit_tests.txt`、`build.txt` |
| 真实工具调用 | 9 份日志共 2,983 个调用，新旧 parse_call 参数全部相同。实验室 2,896 个调用用请求自带的 schema 检查；生产 87 个调用的日志没有 prompt，没做 schema 检查 | `callscan.txt` |
| R0 请求指纹 | 字段只有 model、stream、input、tools、tool_choice、parallel_tool_calls、reasoning、store、include、prompt_cache_key、client_metadata。工具是 4 个 function 加 3 个 namespace（message_user、multi_agent_v1、goals）。message 条目带 id。catalog 请求带 client_version | `r0_capture.jsonl` |
| 原始 HTTP | 流式事件齐全；17×23=391；非流式工具调用正确；`previous_response_id` 返回 400 | `smoke.txt` |
| A2 | nonce 读回一字不差；追问后反转正确；续写复用 8,453/8,527 和 8,585/8,618 | `a2.txt` |
| A3 | 读代码 → 跑测试 → apply_patch → 复测，用时 12 s。隐藏测试 7 项通过，可见测试未改动。首个请求之后复用 97.6% | `a34.txt` |
| A4 | 断开流：日志记为 `cancelled`（生成 4,090 个 token 时停止），下一请求正常。上限 40：返回 incomplete，reasoning 标记为 incomplete。web_search 工具：400，param 为 `tools[0].type`。70 个请求同时到达：65 个 200，5 个 503 `server_is_overloaded` | `a34.txt`、`a4_cancel_log.txt` |
| A5 | 第 1 轮 179,759 token，冷 prefill 13.9 s，答对。第 2 轮先自动压缩（175,885 token，冷，13.7 s），压缩后 23,024 token（冷，1.8 s）。第 3 轮复用 23,044/23,070，prefill 38 ms，压缩后仍答对 | `a5.txt` |
| Mac 式配置 | 不配 env_key，重试用默认值：codex exec 正常 | `maccfg.txt` |

- [事实] 第一次 A2 在 4090 上失败：Codex 的 Linux 沙箱需要 bubblewrap，系统和 Codex 发布包里都没有。模型照实报告拿不到文件，没有编造（`a2_first_run_no_bwrap.txt`）。
  - 处理：下载同一 release 的 `bwrap-x86_64-unknown-linux-musl`（sha256 与 GitHub 公布的 digest 一致），只放进 Codex 用的 PATH；同时设 `approval_policy = "never"`，命令只在沙箱内执行。
  - Mac 用 Seatbelt，不受影响。
- [事实] 两个包都在本机下载后传到 4090，都核对过 GitHub digest：Codex 二进制 tar.gz 为 1234f32d…，bwrap 为 9e0b8919…。在 4090 上直连 GitHub 只有约 24 KB/s。

## 已知限制

1. [事实] **压缩请求无法复用前缀**：Codex 的压缩请求不带 tools（`codex-rs/core/src/compact.rs` 构造 `Prompt` 时 tools 为空）。
   - Qwen4 模板把工具声明放在 system 段开头，所以从第 0 个 token 起就不同。
   - 每次压缩多一次冷 prefill：17.6 万 token 约 13.7 s；压缩后的第一个请求也是冷的（2.3 万 token，1.8 s）。
   - [推断] 压缩大约每增长 17 万 token 才触发一次，摊下来影响小。服务端补救需要记住上次的 tools，与无状态设计冲突，暂不做。
2. [推断] **view_image 会导致请求失败**：catalog 只声明了文本输入，但 Codex 仍提供 `view_image` 工具。模型一旦调用它，下一个请求的工具输出里带图片，服务端返回 400。实测中没有出现。
   - 建议的修法：把工具输出里的图片换成一段文字说明。需要重新构建，等 A1 之后再定。
3. [事实] **无状态子集**：同一个线程中途从 GPT 切到 Qwen4 时，加密 reasoning 返回 400，需要新开线程。effort 的 medium / minimal / none 也返回 400，catalog 里只列了 low / high / xhigh。
4. [事实] **保活没有实测**：200K 以内的 prefill 都不到 15 s。保活只在排队时起作用，Codex 的空闲超时是 300 s。

## 部署（`codex/q4_deploy_rs.sh`，`deploy_rs.txt`）

- [事实] 生产文件：
  - 二进制 665c8abb…（fork 0e7e070）；
  - run.sh 在 `ASTRAL_Q4_LOOKUP=8` 之后加了 `export ASTRAL_RESPONSES=1 ASTRAL_CODEX_CATALOG="$P/codex_catalog.json"`，sha 前缀 ad91650e…；
  - catalog af5835df…，IDENTITY.json 同步更新；
  - 生产仍是 inactive，驱动检查前后一致。
- **回滚**（在 `~/qwen4-prod` 下）：`cp bin/astral.009a130a bin/astral; cp run.sh.pre-rs-20261216 run.sh; cp IDENTITY.json.pre-rs-20261216 IDENTITY.json`
- 恢复生产后，nginx 28343 的 `location /v1/` 已经覆盖这两个路由（带 bearer 校验），不需要改 nginx。届时 Mac 端需要通过 `experimental_bearer_token` 或 `auth` 命令提供 key（GUI 应用读不到 shell 的环境变量）。

## A1 与恢复生产（v3.0.457，2026-12-17）

- **A1**：[事实] 用户确认 Mac 上的 Codex App 接入成功。实验室服务改为监听 4090 的局域网地址（`codex/rs_serve_lan.sh`），Mac 直连，不需要 SSH 隧道。
- **App 的首个请求有 13.9 万 token**（`a1_usage.txt`）：
  - [事实] 用户只发了"你好"。服务端日志：第一个请求 138,669 token，冷 prefill 10.8 s；第二个 138,757 token，复用 138,745，prefill 35 ms。App 显示的 139K used / 277K in / 189 out 与日志一致，统计没有错。
  - [事实] 对照：Codex CLI 0.178.0-alpha.5 的首个请求是 8,402–8,413 token。
  - [推断] 多出来的部分最可能是 App 带的插件 / MCP / Apps 工具定义：catalog 的 `supports_search_tool` 是 Codex 的默认值 false，工具不走按需检索。
  - [待验证] 用户随后在 App 侧做了调整。抓包代理（`codex/rs_capture_proxy.py`、`rs_capan.py`、`rs_cap_start.sh`）架好后没有再收到 App 的请求，组成没有拆。
- **恢复生产**（`codex/rs_restore.sh`，`restore.txt`）：[事实] 按 PID 停掉抓包代理和实验室服务，删除抓包目录，`systemctl start` 后 45 s 就绪，驱动检查前后一致。
- **经 nginx 28343 验证**（`codex/rs_prodchk.sh`，`prodchk.txt`）：[事实]
  - 不带 key：`/v1/responses` 和 `/v1/codex/models` 都返回 401；
  - catalog：1 个模型，low / high / xhigh，上下文 206,848；
  - Chat Completions 流式（pi 的路径）：16 个 chunk，以 `[DONE]` 结束，答 391；
  - Responses 流式：事件序列完整，completed，答 391；
  - codex exec（key 由 `env_key` 提供）：读 nonce 一致，执行 2 次命令，11 s。拉 catalog 没有 401，说明 catalog 请求带了 provider 的 key。首个请求 8,413 token 冷 prefill 685 ms，第二个复用 8,505 / 8,581。
  - 第一次运行全部 401：pi 配置里的 apiKey 是一条输出 key 的命令（以 `!` 开头），脚本把它当成了 key。改为从 nginx 的 map 读取后通过。[推断] pi 本身会执行这条命令，不受影响。
- **nginx 不需要改**：[事实] `location /v1/` 已覆盖新路由，`proxy_buffering off`、`proxy_read_timeout 1800s`、`client_max_body_size 256m`。
- **Mac 的生产配置**（`~/.codex/config.toml`，先备份）：

```toml
model = "openclaw/Qwen4-35B-A3B"
model_provider = "q4"
model_reasoning_effort = "xhigh"
web_search = "disabled"

[model_providers.q4]
name = "Qwen4 4090"
base_url = "http://<4090 局域网地址>:28343/v1"
wire_api = "responses"
model_catalog_url = "http://<4090 局域网地址>:28343/v1/codex/models"
experimental_bearer_token = "<客户端 key>"
stream_idle_timeout_ms = 300000
```

- key 要直接写进配置：App 是 GUI 程序，读不到 shell 的环境变量。
- [待验证] pi 与 Codex 同时使用时共用一个引擎队列；来回切换会话可能丢掉前缀复用（13.9 万 token 冷 prefill 约 11 s）。

## 文件

- `codex/`（在 `tools/q4/codex/` 下）：
  - catalog 生成 `codex_catalog.py`；
  - R0 抓包 `codex_capture.py`、`rs_r0.sh`；
  - 实验室服务 `rs_serve.sh`；
  - 冒烟 `rs_smoke.sh`；
  - A2–A5：`rs_a2.sh`、`rs_a2b.sh`、`rs_a34.sh`、`rs_a5.sh`；
  - Mac 式配置 `rs_maccfg.sh`；
  - 部署 `q4_deploy_rs.sh`；
  - 迭代测试 `q4_rs_iter.sh`；
  - 调用核对 `rs_callscan.py`；
  - 取消日志 `rs_cancel_q.py`；
  - v3.0.457：局域网直连 `rs_serve_lan.sh`，抓包诊断 `rs_capture_proxy.py`、`rs_capan.py`、`rs_cap_start.sh`，恢复生产 `rs_restore.sh`，经 nginx 验证 `rs_prodchk.sh`。
- 本目录：上表中的各项回执，以及 v3.0.457 的 `a1_usage.txt`、`restore.txt`、`prodchk.txt`。4090 上的 `runs/q4/rs/`（原始请求日志和 Codex 会话，内容是生成的夹具，未发布）已在 12-17 删除。
