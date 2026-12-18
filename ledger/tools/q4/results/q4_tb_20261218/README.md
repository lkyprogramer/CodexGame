# 服务端思考预算（v3.0.465，2026-12-18）

来源：三份外部材料调研后的第 3 项（第 1、2 项见 [q4_ds_20261218](../q4_ds_20261218/README.md)），用户确认后按建议执行。已上线，生产默认预算 16,384 token。

## 为什么

- v3.0.454 的贪心 pi 验收里有 1 个任务思考写不完：思考到 32,768 token 上限，两次都没闭合。
- 采样解码下，实验室运行里最长的思考是 9,202 token，超过 8,192 的只有 1 个请求；生产日志里最长 5,679。
- [推断] 默认采样（v3.0.464）之后绕圈已经很少。预算是兜底：万一绕圈，16,384 token 后强制收尾，不会写到 `max_tokens` 才停。
- pi 的 `compat.supportsThinkingTokenBudget` 会发 `thinking_token_budget`（与 vLLM 同名），按档位给 1,024 / 2,048 / 8,192 / 16,384。之前服务端不认这个字段。

## 实现（fork q4-m0 cc8ebbd，基于 549a92a）

- **字段**：chat 请求可带 `thinking_token_budget`（pi / vLLM 的名字）或 `thinking_budget`，正整数，否则返回 400。
- **默认**：`ASTRAL_Q4_THINKING_BUDGET=<n>` 给不带字段的请求（chat 和 Responses）一个默认预算；值不合法时服务不启动。
- **生效条件**：只在 prompt 以 `<think>` 结尾时生效，即思考没有被关掉（effort 不是 off）。
- **计数**：思考段里模型生成的 token 逐个计数，模型自己写出 `</think>` 就停止计数。
- **到达预算时**：
  - 用完预算的那个 token 照常发出。
  - 接着发出 Qwen 的收尾文本："\n\nConsidering the limited time by the user, I have to give the solution based on the thinking directly now.\n</think>\n\n"，约 25 个 token。
  - 把这段文本接在那个 token 后面一次 prefill 算完（贪心直接取 argmax；采样仍按原来的方式抽），然后正常生成回答。
  - 收尾文本计入 `max_tokens`。
- **投机轮**：如果用完预算的 token 落在某轮接受的草稿里，这一轮只保留它之前的草稿（与 stop 的处理相同），状态里只有已发出的 token。会话续接（parking、前缀池）不受影响。
- **日志**：带预算的请求在 `request_end` 里记 `think_budget`、`think_tokens`、`think_forced`。
- **单测**：astral-api 67 个全过（新增 2 个：字段解析、投机轮在预算处截断），clippy 0（`unit_and_build.txt`）。

## GPU 门

脚本 `q4_tb_gate.sh`，跑四次全新 lab 服务器，带生产开关（含默认采样），文件见 `gate.txt`、`gate_sum.txt`、`drivers.txt`。四次分别是：

- **off**：新二进制、不带预算；
- **old**：现部署的二进制（549a92a）；
- **bud**：新二进制、请求带预算；
- **env**：新二进制，`ASTRAL_Q4_THINKING_BUDGET=64`。

题目是一道需要推理的计数题，预算 64。贪心与采样（seed 11）各一组，投机与 plain 各一组。结果 [事实]：

| 检查 | 结果 |
|---|---|
| 不带预算：新二进制与现部署二进制输出相同（G、S、GP、SP） | 4/4 逐位相同 |
| 预算 64：前 64 个 token 与不带预算时相同 | 4/4 |
| 预算 64：随后是收尾文本，四种模式里完全相同；`</think>` 只出现一次；思考内容以收尾句结尾 | 4/4 |
| 预算 64：日志记 `think_tokens` 64、`think_forced` true，收尾后正常回答（finish stop） | 4/4 |
| 预算 100,000（不会用完）：与不带预算逐位相同，`think_forced` false | 通过 |
| `reasoning_effort: off` 带预算：不生效（不记预算） | 通过 |
| 预算 1：第一个 token 后直接收尾 | 通过 |
| 环境默认 64：不带字段的 chat 请求等于带 64 的；请求自带的预算优先 | 通过 |
| 环境默认 64：`/v1/responses` 请求同样被收尾（`think_tokens` 64） | 通过 |

另外 [事实]：贪心投机与贪心 plain 收尾后的回答不同。原因是两种模式的数值本来就不逐位相同，不带预算时同样不同（G 472 个 token，GP 476 个）。

## HTTP 门

脚本 `q4_sched_http.sh`，`PI_WRAP=pi-pa`，带生产开关。为了让真实客户端真正走到强制收尾，预算设得比生产小，跑了两次 [事实]：

| 预算 | 原 7 项 | X3 子代理 | X4 review | 11 步 rc | 强制收尾 | 思考 token 中位 / 最大 |
|---|---|---|---|---|---|---|
| 1,024（`http_1024/`） | 全过 | 通过 | **失败**（rc 1） | 10/11 | 0 / 44 | 33 / 788 |
| 128（`http_128/`） | 全过 | 通过 | 通过 | 11/11 | 10 / 38 | 49 / 128 |

- **预算 128**：10 次强制收尾全部正常结束（finish stop），分布如下（`http_128/think.txt`）：
  - pi 的 chat 请求 7 次；
  - Codex 的 Responses 请求 3 次，其中 review 2 次。
  - 客户端照常解析，任务全部答对。
- **预算 1,024 时 X4 失败**：模型在 review 里调用了不存在的工具 `exec`，服务端按规则拒绝（`http_1024/x4_error.txt`）。
  - 那次请求只思考了 124 token，没有触发预算，且这一轮没有任何强制收尾。
  - [推断] 这是采样的偶发错误，与预算无关；同一二进制在预算 128 的那轮里 X4 通过。
- 两次各有 2 个 `length` 结束，都是门控开头、p1 之前的两个 Responses 请求（日志里的第 1、2 个）。上一版的 HTTP 门（v3.0.464）同样如此，不是本次引入的。

## 上线

见 `deploy_tb.txt` [事实]：

- 生产换成 cc8ebbd，run.sh 的 PARK 行加 `ASTRAL_Q4_THINKING_BUDGET=16384`，停机约 45 s；服务进程环境里有这个开关，驱动指纹未变。
- 部署脚本第一次运行时，经 nginx 的检查脚本路径写成了旧的 `scratch/codex`（rc 127），部署本身已完成。路径已改为 `scratch/rs`，检查用 `q4_tb_prodchk.sh` 单独补跑，全部通过：
  - 无 key 401；
  - 模型目录正常；
  - chat 流、responses 流的答案都是 '391'；
  - codex exec 读到 nonce。
- 检查请求都记 `think_budget` 16384，没有触发收尾。
- **回滚**：`cp bin/astral.549a92a9 bin/astral; cp run.sh.pre-tb-20261218 run.sh; cp IDENTITY.json.pre-tb-20261218 IDENTITY.json`，然后重启。只关预算时，去掉 PARK 行上的开关重启即可。

## 影响

- [事实] 不带预算的请求输出不变，GPU 门里与现部署二进制逐位相同。
- [推断] 生产上 16,384 很少触发：实验室采样运行最长 9,202，生产最长 5,679。触发时多一次约 26 token 的 prefill（几十 ms）。
- **客户端**：
  - 要更紧的预算，可以按请求发 `thinking_token_budget`。pi 打开 `compat.supportsThinkingTokenBudget` 后会按思考档位发送。
  - 预算超过 16,384 的请求以请求自带的为准。
- **实验室工具**：`hp_serve.sh` 同样会去掉生产 PARK 行上的这个开关，逐位门不受影响。

## 文件

- GPU 门：`gate.txt`、`gate_sum.txt`、`drivers.txt`。
- HTTP 门：`http_1024/`、`http_128/`，每个目录含 `http.txt`、`steps.txt`、`http_sum.txt`、`think.txt`；`http_1024/x4_error.txt`。
- 单测与构建：`unit_and_build.txt`。
- 部署与经 nginx 的生产检查：`deploy_tb.txt`。
- 新增脚本（`tools/q4/tb/`）：
  - GPU 门 `tb_gate.py`、`q4_tb_gate.sh`，汇总 `tb_sum.py`（另有 `http` 模式）；
  - 按端点统计 `tb_kind.py`；
  - 部署 `q4_deploy_tb.sh`，补跑生产检查 `q4_tb_prodchk.sh`。
- 修改脚本：`hp/hp_serve.sh`，也去掉新开关。
