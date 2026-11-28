# t25_judge 缺口与 API 协议（U1 / U2）核查

> v3.0.28 外部方案核实（2026-11-28 下午）：子代理只读核查报告，原文保存。文中 scratchpad 路径是本机临时目录，可能已清理；仓库路径与行号对应当时的 fork 工作区（`d1f4012` 加未提交的 KV8 改动）。

## 核查结论（只读，未改动任何仓库文件）

四条结论都成立，第 3 条已经实际跑过，但用的是 numpy shim，不是真 numpy。另外两点：9.2 里"174"的写法不准确；第 7 节说的问题，工作区里未提交的改动已经修了一部分。

---

### 1. U2 请求映射：成立

- `crates/api/src/lib.rs:108` 先取顶层 `reasoning_effort`，取不到再取 `chat_template_kwargs.reasoning_effort`。顶层只要有这个 key，哪怕值是 `null`，也会得到 `Some(Null)`，`or_else` 就不会执行。所以顶层写 `null` 会盖住 kwargs 里的值。
- `chat.rs:22-41` 的处理规则：
  - 缺省或 `null` 按 0.9 处理（:24）。
  - 字符串按 none/minimal/low/medium/high/xhigh/max 映射，未知字符串直接报错，最终返回 400（:25-32）。
  - 数字超出 [0, 0.99] 报错（:37）。
  - bool 或 object 报错（:35）。
- effort 系统消息插在第一条非 system/developer 消息之前（:104-107）；如果全是 system 消息，就追加到末尾（:179-181）。`/tokenize` 和 generate 走的是同一个 `prompt_ids`（lib.rs:122, 141）。
- `crates/` 里搜不到 `enable_thinking`，只在 `bench/results` 下 Qwen 的 sglang 日志里出现。`docs/serving/openai_compatible_server.md:45` 只写了 `reasoning_effort`，没提 `chat_template_kwargs`，也没提 `enable_thinking`。所以文档 6.2 表里"顶层 null + kwargs low → 0.9"和当前行为一致。
- 补充一点：`crates/api` 目前没有任何 `#[test]`，6.5 说的测试位置需要新建。

### 2. U2 输出通道：成立

- `Specials`（chat.rs:197-219）只认这几个 token：message_model、content_text、content_thinking、end_message、end_sampling、invoke_tool_json（类型是 Option），以及 endoftext。
- `push`（:246-256）只有上面这些 token 会切换 Part，其他 token 返回 `None`。处在 Header 状态时直接 `return None`，不进缓冲（:267-269）。
- 因此对 `message_model → content_tool_error/content_invoke_tool_text → payload → end_message` 这样的序列，payload 会被完全丢掉。非流式响应用的是 `parser.content`（lib.rs:288），SSE 只发 delta，两条路径都受影响。`/v1/completions` 是直接 decode，不受影响。
- 少见情况：如果这两个标记出现在 Content 或 Reasoning 段中间，且前面没有 `end_message`，payload 会被并入当前段，结果是归错类，而不是丢失。
- 本地没有 Inkling 的 tokenizer 文件（fork 和 `/root/github` 里只有无关的 qwen38 文件）。我只下载了 `tokenizer_config.json`（13,235 B）。固定 revision `1fb4134…` 和 `main` 两个版本的 sha256 相同，都是 `bf09342d…`。从中确认：
  - `200022 = <|content_tool_error|>`，`200057 = <|content_invoke_tool_text|>`，两者 `special: true`。
  - 其他相关 ID：text 200004、thinking 200008、invoke_tool_json 200049、message_model 200001、end_message 200010。
  - `response_template.fields.content.open_pattern = (?:<\|message_model\|>[^<]*)?<\|content_(?:text|tool_error|invoke_tool_text)\|>`，close 是 `<|end_message|>`。
- fork 自己的 spec 里写着 "Astral's parser is driven by this schema"（`docs/design/spec/06-model-inkling2-mini.md:87`、`07-api-serving-observability.md:26`），实现和自己的 spec 不一致。
- 文件位置：`/tmp/claude-0/-root-github-CodexGame/eb0b1500-b6f7-437d-a6f6-b160af6d9a48/scratchpad/agentA/dl_tokcfg/tokcfg_pinned.json`

**修复草案（未实施）：**
```rust
const CONTENT_TOOL_ERROR: &str = "<|content_tool_error|>";
const CONTENT_INVOKE_TOOL_TEXT: &str = "<|content_invoke_tool_text|>";
// Specials: pub content_extra: Vec<u32>
content_extra: [CONTENT_TOOL_ERROR, CONTENT_INVOKE_TOOL_TEXT].iter().filter_map(|s| t.token_to_id(s)).collect(),
// push():
} else if tok == sp.content_text || sp.content_extra.contains(&tok) { Some(Part::Content) }
```
启动时，如果 Inkling 的 tokenizer 里缺这两个 ID，打 warning 或报错。

### 3. 9.2 判定器缺口：成立，有一处措辞不准确

**代码层面：**
- `t25_judge.py:36-38` 只拿 JSON 里声明的 `positions` 和 `n-1-first` 或 nsamp 比较。对 NPZ 只检查数值是否有限（:43）和位置是否重复（:45）。
- 下面这些都没有检查：
  - NPZ 行数和 JSON 是否一致；
  - pos 的值是否等于 FIRST..n-2，或等于采样长度减 1；
  - cand 和 ref 的位置集合是否相同；
  - case ID 和输入哈希（case 列表只来自 glob（:25）加 `--cases` 的计数（:49））；
  - vocab 宽度。judge 根本看不到这个信息，而 `t25_kld.py:77-78` 用 `nv=min(...)` 静默截断。
- 如果某个 check pair 缺 NPZ，会抛 `KeyError`，退出码是 1，和 FAIL 相同，而不是 INCOMPLETE。

**执行：** 本机没有 numpy。我写了一个纯 Python 的 numpy shim，用 `tests/test_t25_judge.py::make` 生成 fixture，跑的是未修改的 judge。先用仓库测试本来的预期验证 shim：clean→0、nan→2、dup→2、r2_scale=1→3、只有一个负控→3，全部吻合。

| 场景 | 退出码 | 判定 | 实际参与评分的位置数 |
|---|---|---|---|
| 所有 pos 加 100000 | 0 | PASS | [174,174,174,18,18] |
| 每个 NPZ 截成 1 行（JSON 仍写每 case 87） | 0 | PASS | [2,2,2,2,2] |
| 只把 cand 对 1、3 平移，与 ref 无交集 | 0 | PASS | — |
| 删除 e0 的 pair-1 NPZ | 1 | 无 JSON，`KeyError '1'` | — |

- **措辞问题：** 每个 JSON 里声明的是 87（N=600，first=512）；174 是两个 case 汇总后的数，不是单个 JSON 的计数。不影响结论。
- **对真实流水线的风险判断（推断）：** JSON 计数和 NPZ 都由同一个 `ps` 写出（kld:98, 114），要出现计数和行数不一致，需要写到一半或被篡改。更现实的漏检是数量相同但整体偏移一位的位置集合，当前 judge 同样发现不了。文档说"不证明历史 E 数据有问题"，这一点是对的。

**修复草案（未实施）：**
- 每个 pair 检查：NPZ 存在；四个数组长度都等于 JSON 声明的数；`sort(pos)` 对 dense 对（0-4 和负控）等于 `arange(first, n-1)`，对 prefill 对（5-7）等于 sample.tsv 里的长度减 1。
- 每个 check 检查 `array_equal(z[c].pos, z[r].pos)`，负控和 pair 0 也做同样比较。
- 新增 `--ids` manifest：case 序号要对得上；`ids.txt` 的前缀要等于 `ids[i]`；sha256 要和 identity.txt 一致。
- `t25_kld.py` 把两侧 vocab 宽度写进 JSON，不相等就 assert 失败，不再静默截断。
- `main` 外面包 try/except，异常时退出码 2。
- `test_t25_judge.py` 增加 5 个预期为 2 的用例：平移、截断、cand/ref 不一致、偏移一位、缺 NPZ。

### 4. U1 生成区域：成立

- `t25_judge.py:79-82` 把 `pos >= prompt_len-1` 算作生成区，也就是目标 index ≥ prompt_len 的全部 GEN=64 个 llama.cpp greedy token（`prompt_len` 来自 t25_run.sh:36, 46）。只在 dense check 里计算，而且 rule 把它列为 `recorded_not_judged`，只记录不判定。没有按通道拆分。
- prompt 由 `t20_ids.py` 调 `/tokenize` 生成：一条 user 消息，不带 effort，所以用默认 0.9。render 不会追加 generation prompt（chat.rs:74-182）。因此这 64 个 token 从 `<|message_model|>` 开头，然后是通道标记。
- **推断，未用数据验证：** 在 effort 0.9 下，这 64 个 token 大部分是 thinking，很可能根本还没到 final。所以"生成区"基本等于消息头加思考内容，不是终答。
- `t46.py`：`kl` 的行 key 只是 `name_L.kind`（:33, 118-136）；`gencheck` 只看截断（没有 EOS）和尾部复读（:172-185）。两者都没有 role/channel/final 维度。整个 lab 里唯一涉及通道的是 `t17_util.py:126`，它把 content 和 reasoning 拼在一起找 passkey，和量化文档 9.1 的说法一致。

### 附：第 7 节（顺带核查）

- 文档说负控只设了 `ASTRAL_DECODE_DP4A=1`，这在已提交的版本上成立。但工作区里**未提交**的 `t25_e.sh:23` 已经改成 `ASTRAL_DECODE_LEGACY=1,ASTRAL_DECODE_DP4A=1`，`t25_run.sh` 也加了按逗号拆分多个变量的逻辑（`IFS=, read -ra`）。
- fork 侧确认：`decode_mt()` 判断的是 LEGACY 未设置（inkling.rs:1525-1527），DP4A 只在旧路径里读取（:1507-1509），分派位置在 :521、:1787。
- 还没解决的部分：`negs_expect.json` 把 dp4a 标为 `below_resolution`，judge 无法区分"负控确实没扰动"和"负控根本没生效"，需要另外核对实际走的分派路径。

### 文件位置

全部在 `/tmp/claude-0/-root-github-CodexGame/eb0b1500-b6f7-437d-a6f6-b160af6d9a48/scratchpad/agentA/` 下：
- 复现脚本：`scripts/repro_judge.py`
- numpy shim：`shim/numpy/__init__.py`
- 读取 tokenizer 配置的脚本：`scripts/tokcfg.py`
