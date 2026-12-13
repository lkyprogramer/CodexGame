# openclaw/Qwen4-35B-A3B 部署与使用文档

2026-12-13 · RTX 4090 24 GiB（sm_89）· Astral 引擎（fork `q4-m0` 4dfa4c4）· 对应台账 v3.0.406（配置）、v3.0.415（总验收）、v3.0.416（生产切换）、v3.0.417（会话停放、接入 pi）、v3.0.418（usage 报告缓存命中）

## 1. 概览

| 项 | 值 |
|---|---|
| 服务名（systemd） | `openclaw-qwen38-next.service`（unit 名沿用旧的，内容已是 Qwen4） |
| 对外入口 | `http://<4090>:28343/v1/...`，nginx，Bearer API key |
| 引擎监听 | `127.0.0.1:18343`（只监听本机，不直接对外） |
| 模型名（`/v1/models`） | `openclaw/Qwen4-35B-A3B` |
| 上下文 | 206,848 token（输入加输出合计；长上下文按 204,800 档验收） |
| 推理 | 单 GPU，单引擎线程，请求排队逐个执行；每个请求都走 DFlash2 投机解码 |
| 多会话 | 会话停放（`ASTRAL_Q4_PARK=3400`）：切到另一个会话时，把当前会话的状态拷到显存预留区，切回来时拷回，不必重算。一个长主会话加若干子代理时，主会话在子代理之后约 0.1 s 恢复 |
| 接口 | OpenAI 兼容：chat/completions（支持流式和工具调用）、completions、models、tokenize |

### 1.1 架构

```text
客户端 ──HTTPS/HTTP──▶ nginx :28343（校验 Bearer key，proxy_buffering off，读超时 1800 s）
                          │  /v1/*、/metrics
                          ▼
             astral serve-qwen4 127.0.0.1:18343
               ├─ 目标模型：Qwen4-35B-A3B（dense Q8_0 + Swift attention overlay，专家 IQ3_S 系 GGUF，KV FP8）
               ├─ 草稿：DFlash2（Q8_0，block 8，floor 0.35）
               ├─ 会话复用：前缀/检查点复用（REUSE），同一会话的后续轮次只算新增部分
               └─ 会话停放：其他会话的状态停在显存预留区（最多 3,400 MiB），切回时拷回
```

### 1.2 组件与路径（4090）

| 组件 | 路径 |
|---|---|
| systemd unit | `/etc/systemd/system/openclaw-qwen38-next.service`（ExecStart 指向下一行的交接脚本） |
| 交接脚本 | `/home/hhtele/strata-0.2.3/run-iq3_xxs.sh` → `exec /home/hhtele/qwen4-prod/run.sh` |
| 生产目录 | `/home/hhtele/qwen4-prod/`：`bin/astral`、`run.sh`、`IDENTITY.json`、`logs/requests.jsonl` |
| 二进制 | `bin/astral`，sha256 `53a673873a0cd6f2781737e4321d178b71efeedea55d26c1ed36ff016839bdb7`（fork 4dfa4c4）；上一版保留为 `bin/astral.a82adce6`，再上一版为 `bin/astral.805bf505` |
| 目标权重 | `/home/hhtele/inkling-lab-v3/models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac`（结构、tokenizer、PLE/embedding；dense 在载入时转成 Q8_0） |
| 专家权重 | `…/models/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-0000{1,2}-of-00002.gguf` |
| attention overlay | `…/models/qwen4/swift-attn-overlay@b4be5d4`（130 个 BF16 attention 投影，sha256 `422657f1…`） |
| 草稿 | `…/models/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2` |
| 服务输出 | `/home/hhtele/strata-0.2.3/run-iq3xxs.out`（unit 的 stdout/stderr，追加写） |
| nginx | `/etc/nginx/conf.d/openclaw-28343.conf`（API key 在这里，**不要复制到别处**） |

**注意**：权重放在实验室目录 `inkling-lab-v3/models` 下，清理实验室时不能删这些文件。二进制在 `qwen4-prod/bin` 有独立副本，实验室删除自己的二进制不影响生产。

## 2. 运维

### 2.1 启停与状态

```bash
sudo -n /usr/bin/systemctl start   openclaw-qwen38-next.service
sudo -n /usr/bin/systemctl stop    openclaw-qwen38-next.service
sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
systemctl is-active openclaw-qwen38-next.service
curl -s localhost:18343/health          # 进程在 → ok
curl -s -o /dev/null -w '%{http_code}\n' localhost:18343/ready   # 200 = 现在提交会立即入队；503 = 队列满
tail -f /home/hhtele/strata-0.2.3/run-iq3xxs.out
```

- 启动约 35–45 s：载入 15.93 GB 权重、读入 20 GiB 的 embedding/PLE 表（PLE_WARM）、捕获 9 个 CUDA graph、预留 29 个主机检查点块。日志里出现 `astral: serving openclaw/Qwen4-35B-A3B on http://127.0.0.1:18343` 即可用。
- 稳态显存约 20,062 MiB。204,800 上下文带草稿时峰值 19,954 MiB（另一次实测），余量 4,610 MiB。
- **开机不自启**：unit 当前是 disabled。要开机自启需 root 执行一次 `sudo systemctl enable openclaw-qwen38-next.service`（需要密码）。
- **GPU 独占**：4090 只有一块 GPU。实验室要跑 GPU 任务，必须先 stop 生产，跑完再 start。不要同时运行两个推理进程。
- 驱动：不升级、不改功耗或频率。需要时执行 `bash ~/inkling-lab-v3/pkg/tools/driver_guard.sh check ~/inkling-lab-v3/evidence/driver-baseline.txt`，应输出 `driver fingerprint unchanged`。

### 2.2 日志

- `qwen4-prod/logs/requests.jsonl`（`ASTRAL_REQUEST_LOG`）：每个请求 3 行左右的 JSON（`request_prompt`、`request_queued`、`request_end`），记录 prompt token 数、prefill_ms、decode_ms、finish、模式（spec/plain）、复用路径（`reuse`、`reused_tokens`）、停放动作（`park`、`park_ms`、`parked`）等。**不记录提示，但 `request_end` 的 `tokens` 字段是生成回答的 token id，可以解码出回答内容**（v3.0.416 版本的这句说明有误，已更正）。不想保留回答时在 `run.sh` 里加 `ASTRAL_REQUEST_LOG_TOKENS=0`。日志没有轮转，量大时按需截断或归档。
- `run-iq3xxs.out`：启动信息和错误。排查问题先看这里，再看 nginx 的 `/var/log/nginx/openclaw_28343_error.log`（需要 root 才能读）。

### 2.3 回滚

回到上一版（a82adce，usage 里没有 cached_tokens，其他相同）：

```bash
cd /home/hhtele/qwen4-prod
cp bin/astral.a82adce6 bin/astral; cp run.sh.pre-cached-20261213 run.sh; cp IDENTITY.json.pre-cached-20261213 IDENTITY.json
sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
```

回到 805bf50（无会话停放）：

```bash
cd /home/hhtele/qwen4-prod
cp bin/astral.805bf505 bin/astral; cp run.sh.pre-park-20261213 run.sh; cp IDENTITY.json.pre-park-20261213 IDENTITY.json
sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
```

只关掉停放：在 `run.sh` 里删掉 `ASTRAL_Q4_PARK=3400`，然后 restart。

回滚到 Strata Qwen3.8：

```bash
cp /home/hhtele/strata-0.2.3/run-iq3_xxs.sh.pre-qwen4-20261213 /home/hhtele/strata-0.2.3/run-iq3_xxs.sh
sudo -n /usr/bin/systemctl restart openclaw-qwen38-next.service
```

Strata 的目录和状态（`/home/hhtele/strata-0.2.17`）原样保留。回滚后模型名变回 `openclaw/Qwen3.8-next`，上下文为 128K。

### 2.4 升级流程（换二进制或配置）

1. 新配置先在实验室通过内核门和 HTTP 门（HX 系列：冷启动、工具、追问、改写，greedy 逐位一致和 think 任务检查）。
2. stop 生产，把新二进制拷到 `qwen4-prod/bin/astral.<短 sha>`，改 `run.sh`，更新 `IDENTITY.json`（sha256、来源版本、回滚方式）。旧二进制保留，用于回滚。
3. start，然后执行第 5 节的验证。
4. 记入台账（`docs/inkling-4090-lab-v3.0/docs/07_tasks.md`）。

## 3. 配置说明（`run.sh`）

启动命令：

```bash
astral serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096 --host 127.0.0.1 --port 18343 --name openclaw/Qwen4-35B-A3B
```

| 参数 | 含义 |
|---|---|
| `--ctx 206848` | 会话容量（KV、QSA 索引和状态按它预分配）。每个请求满足 prompt + max_tokens ≤ ctx |
| `--tmax 4096` | 一次 prefill launch 的最大 token 数（影响 prefill 速度和 scratch 显存） |
| `--draft` | DFlash2 草稿；不用草稿时改为 `--no-draft` |
| `--queue`（默认 64） | 排队上限；超出时 `/ready` 返回 503，新连接返回 503 "server busy" |

环境变量分组（全部是 v3.0.406 部署配置，与 HX28 门测时逐项相同，不要单独改动）：

| 组 | 变量 | 作用 |
|---|---|---|
| 权重与精度 | `ASTRAL_Q4_DENSE=q8`、`ASTRAL_Q4_KV=fp8`、`ASTRAL_Q4_EXPERTS_GGUF`、`ASTRAL_Q4_OVERLAY` | dense Q8_0、FP8 K/V、IQ 专家、Swift attention overlay |
| prefill 内核 | `P1_PREFILL=all`、`*_MMA`、`*_S8`、`IQ_*`、`TOPK3`、`ATTN_*`、`HC_*`、`GDN_R8*`、`BF16_*`、`SCRATCH_ALIAS`、`TMAX=4096` 等 | tensor core 与 int8 路径；这些优化与基线逐位一致 |
| decode 内核 | `Q8_WARP_ROWS=4`、`AHEAD*`、`FAST_SMALL`、`GRAPH=2`、`GDN_R8U=5`、`HC_MIX64` | GEMV 预取与 CUDA graph |
| 草稿 | `ARENA=1`、`DRAFT=q8`、`DRAFT_FLOOR=0.35` | 草稿权重量化为 Q8_0，按概率下限截断草稿长度 |
| 会话复用 | `REUSE=1`、`REUSE_CK=8192`、`REUSE_TAIL=2`、`REUSE_END=256`、`REUSE_END_IN(_MIN=65536)`、`DFEED_TAIL`、`DFEED_LAST` | 同一会话的后续请求跳过已算前缀；改写历史时从最近的检查点重算 |
| 分词 | `TOK_CACHE`、`TOK_PAR(_MIN=16384)`、`TOK_PREFIX` | 长文本分词缓存与并行 |
| 采样 | `GPU_SAMPLE=1`、`SPEC_SAMPLE=1` | 采样在 GPU 上做候选，采样请求也走投机解码 |
| 预热 | `PLE_WARM=1` | 启动时把 PLE/embedding 表读入页缓存，避免首个请求读盘 |
| 会话停放（v3.0.417） | `ASTRAL_Q4_PARK=3400`（MiB）、可选 `ASTRAL_Q4_PARK_MIN`（默认 8192） | 新请求不是当前会话的延续、并且会丢掉当前会话至少 8192 个 token 时，先把当前会话停到显存；之后它的请求到来时拷回再续写，结果与不中断时逐位一致。预留区放满时先丢久未使用的、再丢最短的会话 |
| 输出预算（v3.0.417） | `ASTRAL_CLAMP_MAX_TOKENS=1` | `max_tokens` 超过剩余上下文时截到剩余量，而不是返回 400 |

回滚其中最后两个开关（`GDN_R8U=5`、`HC_MIX64`）即回到上一部署（v3.0.396）。

## 4. API 使用

### 4.1 鉴权与地址

- 对外：`http://<4090 地址>:28343/v1`，请求头 `Authorization: Bearer <API key>`。key 由管理员提供，在 nginx 配置里，不要写进代码仓库。缺 key 或 key 错误返回 401。
- 本机调试：`http://127.0.0.1:18343`（不需要 key）。

### 4.2 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/models` | 返回 `openclaw/Qwen4-35B-A3B` 和 `max_model_len` |
| POST | `/v1/chat/completions` | 对话；支持 `stream`、`tools`、思考控制 |
| POST | `/v1/completions` | 原始续写；`prompt` 可以是字符串或 token id 数组（不支持批量） |
| POST | `/tokenize` | `messages` 或 `prompt` → `tokens`、`count`（只能走 18343，nginx 不转发此路径） |
| GET | `/health`、`/ready` | 只能走 18343 |

`/metrics` 没有实现（nginx 转发后得到 404）。

### 4.3 请求参数

| 参数 | 支持情况 |
|---|---|
| `model` | 不校验；填旧的 `openclaw/Qwen3.8-next` 也可以 |
| `messages` | system/user/assistant/tool；assistant 可带 `tool_calls` 和 `reasoning_content` |
| `max_tokens` / `max_completion_tokens` | 输出上限（**包含思考 token**）。超过剩余上下文时截到剩余量（`ASTRAL_CLAMP_MAX_TOKENS=1`）。chat 不填时默认用满剩余上下文。prompt 本身超过上下文时返回 400，消息为 `prompt of N tokens exceeds the context window of 206848 tokens`（pi 等客户端会据此自动压缩历史并重试） |
| `temperature`（0–2） | 缺省或 0 为 greedy；> 0 时启用 `top_p`（默认 1）、`top_k`（默认不启用）、`seed`（默认每个请求随机） |
| `stop` | 字符串或字符串数组 |
| `stream`、`stream_options.include_usage` | SSE 流式；最后发送 `data: [DONE]` |
| 响应 `usage` | `prompt_tokens`、`completion_tokens`、`total_tokens`，以及 `prompt_tokens_details.cached_tokens`：本次复用的前缀 token 数（多轮续写时约等于上一轮的 prompt + 回答；冷算为 0）。pi 把它显示为 cache read |
| `tools`、`tool_choice` | 支持 function tools；`tool_choice` 只支持 `"auto"`（或不填） |
| `reasoning_effort` | `xhigh` / `high` / `low` / `off`（`none`）；也可以放在 `chat_template_kwargs` 里。`medium`、`minimal` 会返回 400（pi 需要配置映射，见 4.7） |
| `enable_thinking` | `false` 等价于 effort off；与 `reasoning_effort: off` 同时设为 true 会报 400 |
| `preserve_thinking` | 默认 true：历史 assistant 消息里的 `reasoning_content` 会渲染进 prompt |
| `ignore_eos` | 测试用 |
| 不支持 | `n` > 1、批量 prompt、`logprobs`、强制指定工具的 `tool_choice` |

### 4.4 思考（thinking）与 max_tokens

- **默认开启思考**（等价于 `reasoning_effort: high`）。思考内容放在 `message.reasoning_content`（流式为 `delta.reasoning_content`），回答放在 `content`。
- `max_tokens` 同时限制思考和回答。预算太小时，思考会把预算用完，导致 `content` 为空、`finish_reason: "length"`（实测 max_tokens=50 就是这样）。建议：
  - 普通对话：不填 `max_tokens`，或填 ≥ 2048；
  - 需要短而快的回答：`"reasoning_effort": "off"`（或 `"enable_thinking": false`）；
  - 复杂推理：`high` 或 `xhigh`，`max_tokens` ≥ 8192；
  - `low`：思考 token 约减半，在 agentic 规划题上准确率下降约 5 个百分点（LQ-R03 实测）。
- 模型卡推荐的采样参数：`temperature 1.0, top_p 0.95, top_k 20`（HTTP 门的 think 面板用的就是这组）。不传 temperature 时为 greedy。

### 4.5 示例

curl（非流式，关闭思考）：

```bash
curl -s http://<host>:28343/v1/chat/completions \
  -H "Authorization: Bearer $OPENCLAW_KEY" -H "Content-Type: application/json" \
  -d '{"model":"openclaw/Qwen4-35B-A3B","messages":[{"role":"user","content":"用一句话说明 TCP 和 UDP 的区别"}],"reasoning_effort":"off"}'
```

Python（OpenAI SDK，流式 + 思考）：

```python
from openai import OpenAI
c = OpenAI(base_url="http://<host>:28343/v1", api_key=OPENCLAW_KEY)
s = c.chat.completions.create(
    model="openclaw/Qwen4-35B-A3B", stream=True, max_tokens=8192,
    temperature=1.0, top_p=0.95, extra_body={"top_k": 20, "reasoning_effort": "high"},
    messages=[{"role": "user", "content": "火车 09:40 出发、13:15 到达，共多少分钟？"}])
for ch in s:
    d = ch.choices[0].delta if ch.choices else None
    if d and getattr(d, "reasoning_content", None): print(d.reasoning_content, end="")   # 思考
    if d and d.content: print(d.content, end="")                                          # 回答
```

工具调用（两步）：

```python
tools = [{"type": "function", "function": {"name": "get_weather", "description": "Get the current weather",
          "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]
msgs = [{"role": "user", "content": "杭州现在天气如何？请用工具查询。"}]
r = c.chat.completions.create(model="openclaw/Qwen4-35B-A3B", messages=msgs, tools=tools, max_tokens=2048)
call = r.choices[0].message.tool_calls[0]                       # finish_reason == "tool_calls"
msgs += [r.choices[0].message.model_dump(exclude_none=True),
         {"role": "tool", "tool_call_id": call.id, "content": '{"temp_c": 17, "sky": "light rain"}'}]
r2 = c.chat.completions.create(model="openclaw/Qwen4-35B-A3B", messages=msgs, tools=tools, max_tokens=2048)
```

### 4.6 多轮会话与长上下文的使用建议

- 服务端会自动复用：新请求的 token 前缀与上一请求（包括它生成的回答）相同时，只计算新增部分。所以多轮对话应**原样回传历史**（包括 assistant 的 `content`、`tool_calls` 和 `reasoning_content`），不要每轮改写前面的消息。改写历史仍可用，但要从最近的检查点重算（每 8192 位置一个）。
- 200K 级别的长文档：第一次请求（冷）约 16 s 才出首个有效输出，之后在同一会话里追问只要 40–110 ms。
- 只有一块 GPU，同一时间只跑一个请求；并发请求按顺序排队，不报错。长 prefill 会让排在后面的请求等待。
- 多个会话交替时（主会话 + 子代理）由会话停放保住各自的状态；但同一会话中途切换 `reasoning_effort` 或工具集会改变 prompt 开头（effort 行和工具声明在最前面），整段前缀要重算（200K 约 16 s）。

### 4.7 接入 pi（earendil-works/pi，v1.10.0 实测）

pi 需要 Node ≥ 22.19。在 pi 所在机器的 `~/.pi/agent/models.json` 写入（key 用环境变量，不写进文件）：

```json
{
  "providers": {
    "qwen4-4090": {
      "baseUrl": "http://<4090 地址>:28343/v1",
      "api": "openai-completions",
      "apiKey": "$QWEN4_API_KEY",
      "compat": { "supportsStore": false },
      "models": [{
        "id": "openclaw/Qwen4-35B-A3B",
        "name": "Qwen4-35B-A3B (4090)",
        "reasoning": true,
        "input": ["text"],
        "contextWindow": 204800,
        "maxTokens": 32768,
        "thinkingLevelMap": { "off": "off", "minimal": null, "medium": null, "xhigh": "xhigh" }
      }]
    }
  }
}
```

- `thinkingLevelMap` 是必需的。pi 默认的 thinking 级别是 `medium`，直接发会得到 400。按上面的映射，pi 只提供 off/low/high/xhigh，medium 自动升到 high；`off` 必须映射成字符串，否则 pi 什么都不发，服务端会按默认的 high 开启思考。
- `contextWindow: 204800` 让 pi 在约 188K 时自动压缩历史（实测压缩正常，见 5.1）。
- 可在 `settings.json` 设 `"defaultProvider": "qwen4-4090"`、`"defaultModel": "openclaw/Qwen4-35B-A3B"`、`"defaultThinkingLevel": "high"`。

子代理（pi 自带的 subagent 示例扩展）：

1. 把 `examples/extensions/subagent/` 下的 `index.ts`、`agents.ts` 复制到 `~/.pi/agent/extensions/subagent/`，`agents/*.md` 复制到 `~/.pi/agent/agents/`。
2. 在复制的 `index.ts` 里把 `MAX_CONCURRENCY` 改成 1，并在 `registerTool({ name: "subagent", ...` 中加 `executionMode: "sequential"`。服务端一次只跑一个请求，并发子代理不会更快，只会互相打断。
3. 删掉各 agent 文件里的 `model:` 行（示例写的是 Claude 模型），让子代理继承本模型。

使用习惯：长主会话中不要来回切 thinking 级别（shift+tab）或增删工具，否则整段前缀重算。实测配置和脚本见台账 v3.0.417 的 [pk_park](inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/pk_park/README.md)。

## 5. 性能与验证

### 5.1 性能（实测，v3.0.415 / v3.0.416）

| 场景 | 指标 |
|---|---|
| 200K 冷 prompt（HTTP，think） | 首个有效输出 16.24 s |
| 32K 冷 prompt（HTTP） | 首个有效输出 1.85 s |
| 后续轮次、工具结果续接 | 40–110 ms 首个有效输出 |
| 主会话在子代理之后恢复（会话停放，v3.0.417） | 196K 主会话 73–83 ms；pi 实测 160K 主会话 105–130 ms（不停放时 150K 冷重算 12.2 s、200K 约 16 s）。拷回 200K 状态约 48 ms |
| 生成速度（spec，按文本而定） | 对话 2.2–4.3 ms/token（230–450 tok/s）；长文档 3.3–3.6 ms/token |
| 不用草稿时（plain） | 5.0–6.0 ms/token（8K → 200K） |
| prefill 吞吐 | 约 11.2–11.9K tok/s |

### 5.2 质量门（已通过）

- 量化门：E1 NLL 比值在门限内，needle 28/28，spec 与 plain 输出逐 token 一致。
- 任务面板：28 项和 36 项任务面板（含 120K/190K 检索），相比 NVFP4 基线没有退化。
- HTTP 门 HX28：162 个请求全部通过。
- 生产切换后（v3.0.416）：11 项客户端检查过了 10 项（唯一不过的是 max_tokens=50 被思考用完，属于预期行为）；32K 和 200K 任务会话全部通过。
- 会话停放（v3.0.417）：3 个会话交错（含采样请求）与各自不中断时逐 token 一致（7/7）；196K 主会话加 3 个子会话时显存峰值 23,874 / 24,564 MiB；pi 1.10.0 实测修 bug、长主会话 + scout 子代理、并行子代理、自动压缩全部完成。

### 5.3 自检方法

- 客户端检查：`python3 -I prod_check.py out.json`（[tools/q4/prod_check.py](inkling-4090-lab-v3.0/tools/q4/prod_check.py)；在 4090 上运行，从 nginx 配置读取 key，不会打印 key）。
- 长会话任务检查：`python3 -IB q4_http_ux2.py http://127.0.0.1:18343 <corpus.txt> 204800 tag out.jsonl --think --grow 4 --answer-tokens 4096`（[q4_http_ux2.py](inkling-4090-lab-v3.0/tools/q4/q4_http_ux2.py)）。

## 6. 已知限制

- 没有 `/metrics`；监控请用 `/health`、`/ready` 和 `requests.jsonl`。
- `tool_choice` 只支持 auto；不支持 `n` > 1 和 logprobs。
- 单请求串行；不适合高并发吞吐场景。
- 开机不自启（见 2.1）。
- 不支持 KV4，也不支持超过 206,848 的上下文（政策和显存都不允许）。
- Loop（循环 adapter）路径不用于生产：LQ-R03 实测端到端反而慢 72–75%。

## 7. 故障排查

| 现象 | 处理 |
|---|---|
| 401 | key 错误或缺失；检查 `Authorization: Bearer` 请求头 |
| 502 / 连接拒绝 | 服务没起来：`systemctl is-active`，看 `run-iq3xxs.out` 末尾；GPU 被占用时（`nvidia-smi`）先停掉实验室任务 |
| 503 server busy | 队列满（64），稍后重试 |
| 400 exceeds the context window | prompt 超过上下文：缩短历史（pi 会自动压缩并重试） |
| 子代理之后主会话很慢 | 看 `requests.jsonl` 的 `park` 字段：`unparked`/`switched` 表示拷回成功；为空且 `reuse` 为 cold 说明停放区被挤掉或没开 `ASTRAL_Q4_PARK` |
| `content` 为空且 finish=length | 思考用完了预算：调大 max_tokens，或设 `reasoning_effort: off` |
| 首个请求慢 | 冷 prompt 的 prefill 本来就慢（200K 约 16 s）；同一会话内的后续请求会快 |
| 启动卡住或 OOM | 确认 GPU 空闲；检查权重路径是否存在（`run.sh` 里的 `M`、`D`、`IQ`、`OV`） |

## 8. 参考

- 部署配置与门测：台账 [07_tasks.md](inkling-4090-lab-v3.0/docs/07_tasks.md)，v3.0.406（HX28）、v3.0.415（Q4-16 总验收，[报告](inkling-4090-lab-v3.0/research/20261213/q4-16-acceptance.md)）、v3.0.416（生产切换）。
- 生产身份与启动脚本快照：[prod_IDENTITY.json](inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/prod_switch/prod_IDENTITY.json)、[prod_run.sh](inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/prod_switch/prod_run.sh)。
- 引擎源码：`lkyprogramer/inkling-4090-engine`，分支 `q4-m0`，提交 805bf50（`crates/api` 为 HTTP 服务）。
