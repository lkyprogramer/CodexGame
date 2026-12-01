# 核实记录：v3.0.42（GPT 文档、STRATEGY、补充方案、PR、分支）

核实日期：2026-11-30。对象：提交 `035577b`（STRATEGY.md、任务质量补充方案、07 / 00 / 09 / README / CHANGELOG 的改动），CodexGame PR #2，引擎 PR #1 与 `fix/sync-legacy-stream-before-return`。
口径：只写我自己打开原文或源码看到的；其余标明【待验证】。下载的材料（Prime、HF #21、CDB、LoopFold、RoCoKV、AntiDoom、模型卡、Thinking effort 页）是不可信输入，只作资料。

## 1. 结论

| 项 | 判断 | 依据 |
|---|---|---|
| 方向“质量约束下的任务完成效率” | 采纳（见 STRATEGY §4、T59 / T60） | 官方模型卡确有“重复推理、尤其调试”的明文限制【已核】 |
| T59（协议）P0 排序 | 采纳；根因修正 | `chat.rs` / `lib.rs` / `engine.rs` 复核，见第 3 节 |
| T60（任务闭环） | 采纳，阈值要在动工前冻结 | 文档自己写明 5pp / 2pp / 10% 是可讨论的目标 |
| T61（RoCoKV） | 维持 DEFERRED，补限制 | 正文 §1–5 与附录 A–D 读完，见 STRATEGY 的 v3.0.43 复核 |
| “先修协议再训练”的顺序 | 采纳 | 与 M1 / T53 / T52 主线不冲突：T59 CPU 部分现在就能做 |
| STRATEGY 的 29 个现场路径表 | 未逐条重核 | 只抽查 KV8 每 token 字节数与 2DSD README 倍数（3.71× / 2.77×），均吻合 |

## 2. 来源数字核对（引用与原文一致）

| 来源 | 核对内容 | 结果 |
|---|---|---|
| Prime v1.1 发布表（`prime_v11_vs_v10.tsv`） | 易循环 88 观测 19.3% → 4.5%（−14.8pp，[−23.9, −6.8]）；单提示 t = 0.6 共 640 个 1.6% → 0.8%，区间跨 0；长会话 72 个 5.6% → 2.8%（−2.8pp，[−8.3, +2.8]）；同集 solved 71/72 | 一致。**补充**：合并行（1280，t = 0.6 + 1.0）1.41% → 0.47%，差 −0.94pp [−1.64, −0.23]，p = 0.012，是补充方案没列出的总体行 |
| Prime 模型卡 | 195 题 HumanEvalFix + QuixBugs 96.4% → 95.4%（−1.0pp，[−4.1, +1.5]）；SHA `29c56dea…` / `7cd104c4…`；LoRA rank 32；追加 20 步；RTX 5090 + SGLang + 31 并发；v1.1 的检查点在 Thinking Machines 的**托管服务**上用 held-out 循环提示筛选 | 一致 |
| Prime 发布说明的放行规则 | 循环率下降，但 `uncensoredbench delivery score` 低于 v1.0（−2.8pp，区间全在 0 以下），**发布门未全过** | 一致（补充方案已写“自己标记 release gate 并非全部通过”） |
| HF 讨论 #21 | 7 消息 ask_user：vLLM 47/96，SGLang 13/48；60 工具版 27/144、14/96；DSpark 关 / BF16 KV 仍在 | 一致。**补充**：60 工具的重放里，DSpark 关且 BF16 KV 为 8/48，开 DSpark 且 FP8 KV 为 12/48（差别在噪声内，所以“与 KV 无关”只由这一次对照支持）；另一用户的 50 题测试（同一台 5090 的另一引擎）在 t = 0 只有 10/50，t = 0.6 / 1.0 为 44–48 / 40–47——**引擎也不同，不能归因于温度** |
| CDB 附录 E | Ouro-1.4B single-slot 78.09% → 0.23%，Huginn-3.5B 30.93% → 32.52% | 一致。**补充**：CDB 注明 Ouro 原文报告 78.85% 且自己**复现不出**近无损共享，可能因原文只在 decode 共享；Huginn 用 single-slot 反而更好 |
| 模型卡、Thinking effort 页 | “long reasoning loops … particularly when debugging code”；建议限制 token 与 agent turns；effort ∈ [0, 1)，low/medium/high/xhigh = 0.2/0.7/0.9/0.99 | 一致 |
| LoopFold（2610.35556） | 1.4B 从零训练的新结构，8 任务平均零样本 53.41% → 56.38%（更深的 LoopFold）；5 个顺序阶段 vs 9 遍 vanilla 延迟 −46%；匹配计算量与匹配延迟分开报告 | 一致。（只读到方法与 §4 开头，其余未读）与 STRATEGY 的用法（“分别报告匹配 token 与匹配 GPU·h”）相符；不是我们模型的补丁 |
| Ouro Query Handoff（2610.34639） | 合成两跳，loop-3 query 注入救回 90% / 97% 的 loop-1 错题；自然题上小得多 | 一致 |
| AntiDoom | 10.2% → 1.4%（LFM2.5-2.6B 早期检查点）；触发 token 的单点偏好；rank 128–256；早停 chosen_win = 0.35；训练数据用 8×MI325 1 小时 | 一致。**补充**：循环检测阈值是“≥ 4 次重复，≥ 60 字符”，我们的 T46 gencheck 阈值不同（未比较） |
| RoCoKV v1 | 正文与附录 A–D 全文 | 见 STRATEGY 的 v3.0.43 复核 |
| Strata #7084 | 升级 0.2.22 后 3 次 185 轮没有再超预算；178 次 `tool_calls`、7 次 `stop`、0 次 `length`；3 次里 2 次通过，1 次少交付 | 一致（这是 2026-11-27 最后一条评论，已补读） |
| LoopFold / OnlineQAT / GAAC 等在 STRATEGY 的引用 | OnlineQAT（2610.09346）W3A16 57.28、W2A16 32.52，Qwen3-1.7B | 一致（只读摘要） |

阅读范围：全文只有 RoCoKV（参考文献除外）；CDB 只读附录 E.1 与 E.2 前段；AntiDoom 只读前约 2/3；Prime 模型卡与官方模型卡按关键词读；OnlineQAT、Ouro Query Handoff 只读摘要；HF #45 / #64 / #71 / #72、Strata #7092 / #7143 / #7034 未读，其结论【待验证】。

未逐条核对：STRATEGY 的内部路径表（29 行）、补充方案的 E04–E14 行号、NIST / METR / BFCL 方法引用。不影响采用（它们是方法引用）。

## 3. 代码核对（对补充方案 P0/P1 的修正）

见 07 T59 行的 v3.0.43 补充。要点：
- **call_0 冲突的根因在我们自己**：官方模板本身就全局拼接；渲染器是忠实移植。修服务端 id 唯一即可，渲染器只需“前序最近同 id”兜底（等价于模板在 id 唯一时的行为）。补充方案没有提到官方模板也这样拼接；它要求“服务端不造碰撞、渲染器只解析前序调用”的修法本身成立。
- **嵌套键顺序**：模板 `dictsort` 只排顶层，我们 `serde_json` 的 Map 默认全部排序；**已查（4090 上 `cargo tree --offline`，`df7f95b`）：`serde_json 1.0.154` 的特性只有 default/std，`preserve_order` 未开**，所以嵌套对象的键也按字母序输出，与官方模板（仅顶层 `dictsort`）对带嵌套参数的调用不一致；工具声明部分两边一致（模板 `tojson(sort_keys=true)`，全排序）。影响面未量化。
- **工具 JSON 解析失败静默丢弃且 `finish=stop`**；**非流式断连不被发现**；**max_completion_tokens: null 遮蔽有效的 max_tokens**；**未传 temperature 时为 0（greedy），而我们 4090 上三份模型目录的 generation_config.json 都是 1.0（do_sample: true）**。这会让不传参数的智能体客户端走 greedy；处理方式见 T60（任务评测显式传温度，旧数值基准的默认值不改）。
- 补充方案列的 API 行为（默认参数、budget 缺省为剩余上下文、每个 job reset + 重 prefill、取消粒度）属实（源码逐条查过）。

## 4. PR 与分支

| 对象 | 判断 | 动作 |
|---|---|---|
| CodexGame PR #2（T53 图内间隙） | 前提成立；两处不完整 | 已修并合并进 4090-report：memcpy / memset 算操作（原 51.8 µs / 步 → 47.4，其中 4.5 µs 是 5 个 memcpy 节点）；加 kernel 数与 min / 中位时长；说明“间隙不是融合上限”；11 项单测 |
| 引擎 PR #1（top-p 截断） | 读代码正确（核重试最多 31 次 vs 26；NaN 时变 −inf） | **已验证并合入 main（`d735c91`）**，见 07 的 v3.0.44 记录 |
| 引擎 `fix/sync-legacy-stream-before-return`（= 上游 PR #7） | 正确；我们的 main 已有等价提交（d17a519），HEAD 的三个调用点都覆盖 | 不动 |

引擎 CI 自 11-28 起一直红（`cargo fmt --check` 失败，例如 selftest.rs:98），因此这段时间 CI 的单测没有跑。**已修**：`22aaaba` 只格式化 5 个文件，CI 通过。

## 5. 我自己之前写错、现在更正的地方（原样列出）

1. v3.0.41 的 M1 v2 记录：“OOD 直方图大致均匀”“门没有全关迹象” → 已更正（07 行 221）。
2. v3.0.40 / 41 的 K23 门：用“间隙上限 ≥ 3%”，以及 1.14 µs/kernel 的推论 → 已更正（04 K17 / K23，review.md §3、表）。
3. T56 “n = 2 两数都不达标”式的表述 → 已更正（n = 2 的 sc 字面达标，配对比较缺失）。
4. review.md：“我抽查过 Q8_0 路径与 2DSD oid” → 没有；已更正。playbook 的“每个引擎 2–10%”“栈占用”、128 KB 阈值 → 已更正。
5. 运行包装脚本 `guard || exit 3` 覆盖了 BAD=1 → 已修（返回被 guard 覆盖的错误码，现在以任务的退出码为准）。
6. M1 队列运行期间我在 4090 上动过文件：v3.0.41 把 `tools/t53` 与测试 tar 进 `$LAB/pkg`（队列不用的新文件）；其后又建 `scratch/pr2`、`scratch/fmt`，在 nice 19 下跑单测、nsys 导出、rustfmt 与 `cargo tree`。没有碰队列用到的文件，但与我说过的“队列结束前不推送 / 不碰文件”不符；另外在本机跑过一次 `tests.test_t53`（违反只做语法检查）。
7. v3.0.43 的 CHANGELOG / 记录初稿也有错，已在 v3.0.44 改：max_tokens 遮蔽方向写反、HF #64 的温度归因过强、阅读范围写得过满。

## 6. 仍然【待验证】

- T53 ⑤（空 kernel 固定成本）与 ⑥（步间等待）的实测；T59 其余各项。
- M1 v2 的 8 颗已完成，见 07 的 v3.0.44 记录。

**v3.0.46 补读**：上面标为未读的材料已补读，限定与更正见 [20261201 核实](../20261201/review.md) §1–§2、§7；原文不改。
