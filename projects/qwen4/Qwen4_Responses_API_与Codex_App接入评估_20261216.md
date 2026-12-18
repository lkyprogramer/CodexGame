# Qwen4 / RTX 4090：Responses API 与 Codex App 接入评估

2026-12-16｜目标：让 Mac 上的 Codex App 在**本地工作区**选中自研 Qwen4，跑完真实的多轮编码工具任务。范围是评估和实施方案，不是已经部署。

## 一、决策

**值得做。推荐在引擎 Rust API 层原生增加 `POST /v1/responses`，保留现有 Chat Completions，先交付 Codex App 所需的无状态 HTTP/SSE 子集。** 不换权重，不改 CUDA、DFlash2、采样、队列或会话停放。Codex App 不用自己的 GPU：Mac 发请求、执行本地工具；4090 负责文本生成。目的是增加可用的客户端，不是加速模型，也不保证 Qwen4 具备 OpenAI 模型同等的编码能力。

| 里程碑 | 交付物 | 一位熟悉项目工程师的累计人日 |
|---|---|---:|
| R0：锁定客户端 | 按实际 App 版核对目录、认证、HTTP 请求；合成流回放 | 0.5–1 |
| R1：原生私测版 | 无状态文本、函数和实际 App 的命名空间工具、SSE 及错误；CPU 合约测试 | 4–7 |
| R2：App 可用 | 模型选择器、真实修改＋测试、长会话/重连/负面回归；实验入口可回滚 | 6–10 |
| 条件增量 | 真有客户端需求才做远程 compact 或服务端状态 | compact 另计约 2–4；持久状态另计约 3–6 |

估算不是已消耗工时。估算已纳入 App 实测所需的命名空间工具归一化。若必须启用 freeform 编辑或 code mode 等高级工具，再追加约 2–4 人日做透明桥接与夹具；如果实际请求进一步超出范围，重新排期，不靠假成功兜底。R1 的文本通不能代替 R2。首期不承诺 OpenAI 云工具、视觉、Responses WebSocket、后台任务、Conversations、通用完整 JSON Schema 保证或云端加密推理重放。

## 二、Codex App 接入是两个不同的关卡

1. **可见、可选、鉴权成功。** [官方桌面设置](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway?gateway-auth=api-key) 支持 Settings → Model Providers & Gateways → Add → Gateway or custom provider；选择这个 provider 后开一个新的**本地**对话。按照[官方网关兼容要求](https://learn.chatgpt.com/docs/enterprise/gateway-compatibility)，这里是 `wire_api="responses"`，不是 `chat`。Base URL 填已有受保护的 HTTPS 服务的 `…/v1`，客户端追加 `/responses`，不要多加一层 `/v1` 或把完整 endpoint 填入 Base URL。让 nginx 继续做 Bearer 校验。Mac 从图形 App 启动未必继承终端的环境变量；用 App 进程实际可用的环境注入，或 App 支持时用经审查的凭据 helper。不要把密钥写进 TOML、测试日志或版本库。
2. **协议能真正驱动一轮任务。** [官方网关要求](https://learn.chatgpt.com/docs/enterprise/gateway-compatibility)要求 SSE 实时送达、工具调用和对应结果可完整重放。Mac 已核对 App 构建 **26.1212.41730 (42668)**，随 App 捆绑 **codex-cli 0.178.0-alpha.5**，与独立 CLI 0.178.0 不是同一构建。该 App 的新增网关界面实际保存 Responses，当前默认 OpenAI 未改。其**内嵌 app-server 已通过隔离的 Mac 回环实测**：携带合成 Bearer 请求专属目录时读取到 Qwen4 alias、默认 xhigh；同一 thread 的 2 个 turn 产生 3 个 POST，依次完成合成函数调用、相同 call_id 的工具结果回传、同线程追问重放。已证明这版 App 的后端能走正确线路；没证明 GUI picker 或真实 Qwen4 联调，仍是实施放行条件。

**模型目录单独做。** 现有 OpenAI 风格 `GET /v1/models` 只解决模型 ID 列表；不能假定它能驱动 Codex picker。首版优先新增 provider 专属受保护的模型目录（或者在隔离配置用本机 `model_catalog_json`），包含 `{"models":[…]}` 和经验证的 `ModelInfo`：`slug` 精确等于 `openclaw/Qwen4-35B-A3B`、真实上下文（以实际 profile 值为准，旧生产配置 206,848）、默认 xhigh、支持的思考档、工具、输入模态、上下文压缩阈值。不要用 GPT 别名或照抄 GPT 模板。先选最小工具集，不声称 Ultra / 图片 / 搜索。专属目录用官方 Codex `ModelsResponse` 格式，按 `client_version=0.178.0`（请求版本去预发布后缀）服务，但按实际 App 捆绑版本源代码验证 schema。对 API-key 自定义入口显式配置 `model_catalog_url`，不赌特定版本或 HTTPS 条件下的自动发现，也不要返回重定向；本地目录优先。标准 `/v1/models` 保持不变。[目录协议及版本约束](https://learn.chatgpt.com/docs/enterprise/roll-out-a-gateway#serve-a-catalog-to-clients)

配置示意（测试 profile，保持现有默认模型和 Pi 配置；实际 GUI 选择/配置优先级以 R0 为准）：

```toml
model = "openclaw/Qwen4-35B-A3B"
model_provider = "qwen4-4090-responses"
model_reasoning_effort = "xhigh"
model_reasoning_summary = "none"
web_search = "disabled"

[model_providers.qwen4-4090-responses]
name = "Qwen4 · 4090"
base_url = "https://<受保护的实验入口>/v1"
wire_api = "responses"
env_key = "QWEN4_4090_API_KEY"
model_catalog_url = "https://<受保护的实验入口>/codex/models"
requires_openai_auth = false
request_max_retries = 0 # 联调用，避免无声重试遮住根因
stream_max_retries = 0
supports_websockets = false
```

### 该 App 的实测协议指纹

测试只使用 App 随附二进制、临时空配置、本机回环 mock、合成数据和动态假工具，不用真实账号/仓库/4090。实测请求如下：

- 目录请求是 `GET /codex/models?client_version=0.178.0`；正式生成是 `POST /v1/responses`。首包输入含多个 developer 和 user 消息；带 `store:false`、`stream:true`、`tool_choice:auto`、`parallel_tool_calls:true`、`reasoning.effort:xhigh`、`include:["reasoning.encrypted_content"]`、`prompt_cache_key`、`client_metadata`；不含顶层 `instructions`、`max_output_tokens` 或 `previous_response_id`。负对照：只填 env_key、不给目录 URL 或本地目录时，mock 没收到目录请求，列表中也没有 Qwen4。
- **首包实际有 5 个 function（含一个夹具函数）和 3 个 namespace：`message_user`、`multi_agent_v1`、`goals`。** 即使目录已设 `tool_mode:direct`、禁用 web search、无 apply_patch 声明，仍有命名空间。只做普通函数的接口会卡在这里。命名空间是客户端工具的分组，不是要让引擎直接访问 App 的工具或托管服务。
- 又做了一次命名空间闭环，仍是 1 个目录 GET、3 个 POST、2 个完成的 turn。Codex 接受 `function_call` 中分开的 `namespace:"synthetic_box"` 与 `name:"synthetic_lookup"`，并按原样回放该调用；`function_call_output` 没有 namespace 或 name，只靠原 `call_id` 关联。不能向 App 回传 Qwen 侧拼接别名。实现上，默认域（空、缺失或 `functions`）保留裸名；非默认域用长度前缀或固定摘要生成短的稳定别名，检测碰撞/过长，不靠分隔符猜。单独维护历史映射和当前可调用白名单；同名跨域、裸名冲突、工具重排、结果乱序都覆盖。新增/完成事件及最终 output 的 `namespace/name/arguments/item_id/call_id` 始终一致。见[App 版路由实现和对应测试](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/core/src/tools/router.rs#L301-L397)。即使禁用 shell 与 multi-agent，仍观察到 `message_user` / `goals` 命名空间，不能把关闭功能当作通用规避。参见[捆绑版 item 定义](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/protocol/src/models.rs#L1224-L1333)。

## 三、项目现状与改动位置

审计的是 [引擎 q4-m0 e9619d0](https://github.com/lkyprogramer/inkling-4090-engine/tree/e9619d07475131c63f231d2b4cf8b078bc3f1c53) 及 [CodexGame 最新台账 1e7ffde](https://github.com/lkyprogramer/CodexGame/tree/1e7ffdee86df3976b9eae582a001bf8dfea326f2/docs/inkling-4090-lab-v3.0)；最近有新增复核文档，不意味着生产重启。HX53 暂存，实验和生产要分开。项目是 **`std::net` HTTP/1.1，不是 Axum/Tokio**。

| 位置 | 可复用 | 要新增或验证 |
|---|---|---|
| [`crates/api/src/lib.rs` 路由与生成](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/api/src/lib.rs#L146-L222) | `App`、连接管理、模型列表、原服务配置 | 加独立 Responses 路由、按启动开关启用；没启用时原接口不受影响 |
| [请求预处理、预算及 Job](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/api/src/lib.rs#L284-L438) | Qwen4 tokenizer/template、预算、采样、`CancelOnDrop`、队列及异常路径 | 先将 Responses 输入规范化为同一生成请求；错误回显原字段 `max_output_tokens` 等 |
| [`engine.rs` Job/Event](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/api/src/engine.rs#L32-L55) | 单 GPU worker、Token/Done/Error、队列满、取消和缓存计数 | 不另起第二个模型 worker；在 API 层输出编号和用量；不把 `resp_*` 当 GPU 会话 |
| [`lib.rs` 解析及 Chat 序列化](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/api/src/lib.rs#L450-L612) | 现有 token 解码、推理/答复/工具分区、完结前的批量校验 | 输出分流：Chat 不改编码；Responses 单独 item 状态机，流式和非流式共享终态 |
| [`http.rs`](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/api/src/http.rs#L12-L152) | 有界 Content-Length、HTTP 错误、SSE、断连检测 | 新增命名 SSE 帧；通过 nginx 测真实 Content-Length / 压缩 / 分块；现有实现不支持 chunked，不在首版先换框架 |

落点建议：加 `crates/api/src/responses/{request,events}.rs`，只抽取请求准备与已经使用的生成事件/终止事实。避免额外开进程重新解码或把 Chat 的 JSON chunk 当内部事件。**不推荐长期独立 HTTP 代理绕一圈 Chat**：短期可做合成协议夹具，但真实运行会重复 JSON/SSE、受老协议信息损失限制，工具完结、错误和用量要再猜一次。全量框架重写也没必要。R1 不把所有 Chat 协议清理掺进同一个 PR。新路由严格核验模型 alias，未知模型返回 404 `model_not_found`、不入队；现 Chat 只是回显配置名，不能照搬该行为。

## 四、R1 输入、工具与流式约定

| Responses | 归一化及行为 |
|---|---|
| `input` 字符串，或有序 `message` items（纯文本） | 字符串作 user；按次序保留 system/developer/user/assistant 与输入/已生成文本。现 renderer 把 developer 归为 system，不能再吞掉或移位置；两个 developer 连续段及多轮位置用 token fixture 验证。若有顶层 `instructions`，明确其前缀层级；同类 Chat 对照必须生成等价的 token IDs。拒绝不支持的模态，不静默转空字符串。 |
| 扁平 `tools[type=function]`、`function_call`、`function_call_output` | 显式映射成现有 nested schema、assistant 的 tool batch、随后对应的 tool message。用 `call_id` 关联，而不是 item 自己的 `id`；拒绝孤儿、重复、缺失或冲突，不换序，不吞结果。文本工具结果原样，数组只收可可靠映射的文本 part；图片/文件报明确错误。首版接受 observed `auto`；其它选择必须真能执行其语义才支持/广告。若明确 `parallel_tool_calls:false`，禁止提交多个调用；不自行截掉后面的调用骗过客户端。 |
| `tools[type=namespace]` | 首版必须接受本 App 真正送来的分组。把本轮支持的成员映射为 Qwen4 可调用的具名函数，维护可逆的（namespace, name）与内部唯一名映射；在输出 item 和下一轮工具历史恢复原身份，结果仍由 App 执行。遇到同名/不支持的成员按明确规则拒绝或经声明禁用；不可静默删除整个组，不把角色凭据和执行能力交给模型。 |
| `reasoning.effort`、`max_output_tokens` | 显式 xhigh 保留，不能误降 high；以同义 Chat 请求验证。输出上限包含实际生成的思考和可见 token；沿用预算与实验 profile 的 clip 规则，没到 EOS 的预算终止标 incomplete。若不支持其他档位，直到有映射前不在 catalog 列出。该 App 对应源码的请求类型默认不带温度、top-k、输出上限。现 Chat 漏传温度时走 greedy，漏传输出上限可用满剩余窗口；新路由必须定义可见的默认输出帽与采样策略。先固定有界 xhigh，使用台账的采样与 greedy 做配对验证，不能声称 App 自动继承 Pi 的 temperature=1/top_p=.95/top_k=20；不改旧路由默认值。 |
| `store:false`、`prompt_cache_key`、`include` | 无状态整段 replay。确切实测的 Codex 可选 metadata/cache hint 不用于正确性或命中判定；缓存仍凭真实 tokenizer 前缀。已知 include `reasoning.encrypted_content` 是请求包含项，若没有该能力不伪造密文、不伪造摘要，也不把原始思考混进可见内容；遇到需要消费的外来 reasoning 密文、item reference、上一响应 ID 明确报错并提示新会话/发全历史。依据[无状态会话文档](https://developers.openai.com/api/docs/guides/conversation-state)和[Codex 客户端源码](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/core/src/client.rs#L1346-L1484)。 |
| `store:true`、`previous_response_id`、`background:true`、`conversation`、`text.format` 的非 plain 模式 | 若未实现，给带 `param` 的明确 4xx，不伪造存储、摘要、结构保证；省略 `store` 的行为与官方默认有差异，明示这是无状态兼容子集，示例一律显式 false。 |

**不能只改 JSON 外壳的原因：工具边界。** [现有 `qwen4chat.rs` 解析](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/api/src/qwen4chat.rs#L745-L824) 会在参数正文里第一处 `\n</parameter>` 停下，后接内容可能被跳过；对 CRLF 的全局归一化也会改变正文。截断的补丁仍可能是合法 JSON，故只检查 JSON 有无语法错误不够。新协议必须完整消费工具包、严格匹配该轮工具与参数，不把还没闭合的思考段里的 tool 标记当可执行调用，对歧义整批失败，不发送可执行 `output_item.done`；如果现有 Qwen4 XML 模板不能无损表示该输入，先拒绝，不改写。加引号、Unicode、CRLF、内嵌 XML 结束标记、多工具、截断、重复键/ID、未知工具的 CPU 回归。共享解析器的修复先固定 Chat 回归；不要把严格校验冒充官方 Structured Outputs 的约束解码。

**成功 SSE**：`response.created` → `response.in_progress` → 按项 `response.output_item.added`，文本再发 `response.content_part.added` / `response.output_text.delta` / `response.output_text.done` / `response.content_part.done` / `response.output_item.done`。工具参数可以整包验证后作为一段发送对应 arguments delta/done 再关闭工具项；不要求 token 级输出参数。服务端最后发 **`response.completed`** 含一致的最终 output、usage。每个事件 JSON 有 `type`、单调 `sequence_number`，正确对应 `output_index/content_index/item_id`，命名 SSE 帧一致。依靠终止事件，不依靠 Chat 的 `[DONE]`。Codex 工具分派看完整 item，而非 parameters streaming delta；仅发 delta 可能看起来在打字，下一轮却没有历史。[官方 SSE](https://developers.openai.com/api/docs/guides/streaming-responses)／[Codex SSE 消费实现](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/codex-api/src/sse/responses.rs#L423-L588)

**失败 SSE**：进队之前的错误用真实 HTTP 状态，含 `error.type/code/param`；进流后的生成错误用 `response.failed` 和非空 `response.error`，不要再发 completed。用完上限发 `response.incomplete` 与 `incomplete_details.reason=max_output_tokens`，保留已经看到的安全可见文本、标注其未完，不派送工具。已知台账曾有 xhigh 用完 32,768 token、没有闭合思考的情况，必须作为 fixture 纳入。该 App 捆绑版本把 max_output_tokens 作为可处理的终止错误，不要改成 interrupted（后者可继续执行）；未知 failed code 可能触发重试，预检错误尽量在开流前返回。取消/断开不能报告成功；测试 FIN、RST、拥塞、预填充中的取消；nginx buffering 关闭并检查流空闲超时，SSE 注释可作传输保活，但不保证能重置 Codex 解析后的事件计时器。客户端默认流空闲约 300 秒；在长 prefill、排队、隐藏推理时测真实 App，必要时用可接受的 `response.in_progress` 帧并递增序号，或显式调试超时，不能拿保活冒充首字。确认中途断线不自动重入已执行的有副作用工具回合。

**真机配套后端的故障注入，验证了不能提前提交工具。** 模拟流先发送参数刚好能解析、但 item 已标 `status:"incomplete"` 的 `response.output_item.done`，再发送 `response.incomplete`，App 内核仍派发了假工具。去掉该工具 done 后，工具调用为 0；反过来只把工具放进 `response.completed.output` 而无 item.done，工具调用也为 0。这三组都纳入 CPU 回归和 App A4：`output_item.done` 是可执行提交点，不是只读状态提示。许多现成实现可以借共享后端的架构，但不能照搬 [llama.cpp 终片段生成逻辑](https://github.com/ggml-org/llama.cpp/blob/db1abdd89d154a3cdd3261c233529c86267b123e/tools/server/server-task.cpp#L725-L758) 的这条路径。

**用量**：`input_tokens` 用真实 tokenized prompt（包含工具/指令），`input_tokens_details.cached_tokens` 用引擎实际复用；`output_tokens` 统计已生成/提交的 token，不把 speculative propose 或 rejected token 算进去，`total_tokens` 为两者之和。若当前 parser 未准确计量思考 token，先验证分类与最后边界，不用文本重分词推算真实计数或把未知伪装成已测 0；App 源码在给出 usage 时要求输入、输出、总量三计数；提供 details 对象时对应字段必须有整数值，因此暂未可证的 reasoning details 可按版本验证后的可空性处理，需精确字段则做 parser 计数夹具。

## 五、真实 Codex 工作流：必须通过的三关

### R0：固定 Mac App 的请求和工具能力，而不是猜

- 在隔离测试配置下，用无真实项目、无秘密的本地夹具确认 picker、Base URL、鉴权加载和实际 `client_version`。记录字段名和类型，不记录用户代码、整个 prompt、工具结果或 key。收集同线程第二请求、一次普通函数、一次编辑，以及一次手动压缩。来自公开源码的默认不是用户 App 的实测。
- 把 App 确实送来的字段划为三类：须实现（如 `input`、`tools`、`stream`、真实采样/思考设置）、可明确当作提示（如只作为缓存 hint 的 key）、当前拒绝。可选字段不能全部拒绝，也不能一律吞掉。用本次回环指纹生成版本化合成夹具，并加入 namespace 首包及命名空间 round-trip。
- **一台个人设备也优先试 provider 专属 catalog**（独立实验 URL，使用现有 Bearer，`model_catalog_url` 配在新 provider 下），防止顶层本地目录整体替换 OpenAI picker；本地 `model_catalog_json` 仅用于隔离测试配置或无 catalog 服务时的回退。专属目录响应按捆绑版 schema 验证，`visibility:list`、`supported_in_api:true` 不足以替代实际 picker 验收。保留 OpenAI 默认 provider，手动切回；不改 Pi。
- 先用真实 catalog 的最小工具配置（如该版 `shell_type=unified_exec`、`tool_mode=direct`、`input_modalities=["text"]`、不宣称 summary/search/lite），禁用未验的 code mode、云工具和特殊输入。[`0.178.0-alpha.5` schema](https://github.com/openai/codex/blob/rust-v0.178.0-alpha.5/codex-rs/protocol/src/openai_models.rs#L335-L370) 的 `apply_patch_tool_type` 只有 freeform 或不配置，没有 function 枚举值。初版可不广告 freeform，经统一执行工具＋本地沙箱做真实编辑回归。Codex 原生 freeform `apply_patch` 可能是 `type:"custom"`，输出和结果为 `custom_tool_call` / `custom_tool_call_output`，不是同名 function 就会走同一个 handler。[Codex 对应测试夹具](https://github.com/openai/codex/blob/main/codex-rs/core/tests/common/responses.rs)；用 App 实际请求验证。若模型端只能处理结构化参数，而 UI/任务必须使用 freeform，做窄桥接：模型看单字符串参数的函数，客户端仍收到原生 `custom_tool_call`，下一轮输出严格按原 `call_id` 映回；参数原样、明确格式边界、不伪称支持通用语法。不能兼容则不要宣告编辑能力已通。

### R1：CPU 协议测试先行

1. 复用现有假 worker 测试入口（`lib.rs` 的 `generated_response`），对普通文本、unicode 多字节、标记跨 token、多个文本/工具项、工具结果续轮、错误/断连做 golden。对新旧输入做 prompt token ID 与有效采样参数等价检查；必要时处理 system/developer/工具批次差异，不能用正则丢内容来达成一致。
2. 使用 OpenAI Python 和 JS SDK 的 Responses create 与迭代 SSE 测试，固定版本。流式和非流式重建出同一最终 output/usage；工具项字段及顺序一致，特别覆盖模型持续思考没有可见答复、可见文本与工具混排、部分生成时限、背压/早断。SDK 通过后才进 App。
3. 原 Chat 的路由、错误、思考、流式、tool batch（包括严格修补可能造成的行为变化）都要跑回归。Rust CI 无需 4090；新 API 默认关，现有 Pi/OpenClaw 不走新路由。以 fake worker 和合成合约夹具为 CI 门槛，不让 GPU 带来的不稳定掩盖协议问题。

### R2：在真实 Mac App + 4090 上验收

| 编号 | 验收动作 | 必须留下的证据 |
|---|---|---|
| A1 | App 选择新 provider、能在模型选择器选中 Qwen4；新建本地工作区对话 | App 构建、最终 alias、一次来自该 App 的 `POST /v1/responses`；错误 key 返回 401；不会误走 OpenAI 或 Chat |
| A2 | 让 App 读取一个合成文件，回答文件里的随机 nonce；在同一线程追问 | 完整 SSE；服务端确认 client 真的回送 `function_call_output` 并按同一 `call_id` 匹配；不是模型猜对；App 线程重开后续聊一次。现 [`q4_http_ux2.py` 允许自造 ID 和从 user 注入结果](https://github.com/lkyprogramer/CodexGame/blob/1e7ffdee86df3976b9eae582a001bf8dfea326f2/docs/inkling-4090-lab-v3.0/tools/q4/q4_http_ux2.py#L205-L216)，不得拿它出具 A2 通过结论 |
| A3 | App 在一次性夹具仓库修改一处已知 bug，再运行独立断言/测试 | 真正产生正确文件 diff，隐藏断言通过；有多行/CRLF/工具名和调用关联记录，没有静默截断，没有把未完工具提交给 App |
| A4 | App 做取消、推理到输出上限、坏参数、队列满；通过实际 nginx 配置测 | 一次正确终态、可诊断错误、没有无声断流/重发工具、取消后另一个请求能顺利入队 |
| A5 | xhigh 短/长会话，主会话约 196K→短 scout→主；手动压缩后再继续 | 记录 App 自己的请求与实际前缀命中、排队、首个**可见** token、任务成功；对比同输入等价 Chat。至少覆盖一主两短串行/交错。压缩后首轮预计算与未压缩命中不能混统计 |

**长会话是项目特有的最大性能风险。** v3.0.454 的 r3 276 条里，247 次 `continue` 恰好复用上一轮 prompt+output，其中 173 次上一轮带思考。若 Responses 没有回放隐藏思考，下一轮可能只命中旧 prompt，重算几千 token；这不等于整个 196K 一定冷算，也不能套用 Pi 既有快照数字。Park 匹配的是实际 token 前缀，不是响应 ID。[会话恢复实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/e9619d07475131c63f231d2b4cf8b078bc3f1c53/crates/model/src/qwen4/session.rs#L1696-L1883) 与 [Pi 实验记录](https://github.com/lkyprogramer/CodexGame/tree/1e7ffdee86df3976b9eae582a001bf8dfea326f2/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_pa_20261216)。首轮真实 App 测到显著退化再考虑内部**进程内有界回放索引**，限定于同一身份、模型/模板、明确引用和强前缀校验；或另设计不泄露原文的自有加密 continuation，须独立验证，不能冒称与 OpenAI 密文兼容。默认不持久存 prompt。

**压缩与阈值**：不要让 Codex 用未知型号 fallback 猜成 272K。把 catalog 的上下文上限与实际 profile 对齐，把自动压缩阈值按模板/工具开销和 xhigh 输出余量实测往前留。按 206,848 位置、DFlash2 k=7 预留 9 计算，渲染后输入 204,800 时只剩 2,039 输出 token（包括思考）；如果要求保证 32,768 输出，则渲染后输入不得超过 174,071，App 自估计还得另留偏差。这不是强推大上限，而是防止把近 200K 与完整 xhigh 输出当成能同时保证。当前官方源码对非 OpenAI/Azure 命名的自定义 provider 默认无远程 compact，通常回到同一路径上的客户端压缩；是否确认只在本 App 手测后填写。发送超长提示要有 `context_length_exceeded` 的机器可读码，不能只靠 pi 能识别的句子。若目标 build 实际发出 `/responses/compact` 或要压缩时无法继续，从 A5 明确归因再纳入后续，不做空 200。[Provider capabilities](https://github.com/openai/codex/blob/3cf6869a2481f1e9cad04a09dfeea3861f29df11/codex-rs/model-provider/src/capabilities.rs#L35-L64)／[压缩任务分派](https://github.com/openai/codex/blob/3cf6869a2481f1e9cad04a09dfeea3861f29df11/codex-rs/core/src/tasks/compact.rs#L60-L82)

**放行线（拟定，不是实测达标）**：A1–A4 全过才叫“Codex App 接入”，A5 过才叫“长会话可用”。合成工具参数不得丢字节或误执行。相同 prompt/采样、已命中同一前缀时，建议在无 GPU 排队口径下确认新增 API 序列化/事件层 p95 不超过同负载 Chat 的 `max(10 ms, 3%)`（量的是额外开销，不是模型变慢）；另报实际 App 请求的缓存分组、正确完成时间和失败重试。若真实长任务落到 cold，阻断长会话放行，不掩成序列化问题。实验阈值以同源多次实测噪声再定。

## 六、执行、回滚与交付边界

- **PR 1**：协议层、假 worker 合约、Chat 回归，Responses 默认关。日志只留 request ID、终态、工具数量/解析是否成功、cached tokens、first-visible 和总耗时；不打 bearer、提示词、思考或工具文本。
- **PR 2 / 独立验证配置**：Codex 目录、nginx 的实验 /responses 路径、App A1–A5 与确认过的最小功能说明。用一次预留 GPU 时段，仍是**单个** 4090 worker，不再加载一份模型。现役入口不承载未验流量，现有 Pi 无改动。候选失败时关闭 Responses 路由/拆实验入口，Mac 切回原 provider，恢复旧配置，无模型回滚。
- 仅在真实使用表明必须减少线路流量/跨进程续接时，再立状态化任务：身份隔离、TTL/容量/删除、重启和分支并发、冲突、数据保留；有 `resp_*` 不等于有消息存储，更不等于 GPU Park。即使对话状态持久化，也不能省略 prefix 正确性校验。

**本次做了源码、台账、官方协议、本机 App 构建核对，以及该 App 内嵌后端的隔离 mock 回环。** 没改仓库、没提交 PR、没切生产、没动用户配置。尚未用真 Qwen4 端点跑通 Mac App；不能把官方支持、App 识别配置或合成输入当成交付成功。下一步先把实测合约放进 Rust 假 worker 夹具，再实现 R1，随后在 App 实测 A1–A3，通过才拉长会话。
