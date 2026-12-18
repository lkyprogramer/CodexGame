# Qwen4 / RTX 4090：基于当前源码的后续探索与改造执行方案

**版本：2026-12-14 · 源码审计版 v1.0**  
**目标：**在现有 Astral / Qwen4 / DFlash2 路径上，找到可独立实现、可被测试否定、能计入真实端到端收益的改动。  
**执行基线：**引擎 `88984c84c25528bdfd07db185b579766779545eb`；台账 `462b9d4d95e50273ff4dcd20c1c131f0635beb46`，v3.0.427。  
**本次完成范围：**实际读取源码、当前计划、历史失败记录与 SoloSpec 官方实现；交付实现设计和 CPU 契约参考。未修改推理引擎、未运行 4090、未改变生产服务。  
**阅读约定：**“现有”表示已在上述源码中核实；“拟新增”表示本文设计，尚未实现；“推算”不是实测收益。后文 PR 名称只是文档内的工作拆分，不占用现有台账编号。

> 执行者：逐项完成复选框，每个提交只改变一个可归因的机制。可使用 executing-plans / subagent-driven-development 辅助执行；以项目当时的 AGENTS、用户授权、当前台账和本文明确的验收条件为准。不要把本文当成启动云 GPU、停止生产或部署候选的指令。

---

## 0. 结论与实际执行次序

**值得做，但近期工作应收窄为三个增量：修正测量边界、验证 DFlash2 剩余候选能否复用、测清 QSA 能否在不改数学顺序的条件下共享读取。** 暂不建立通用树状态引擎，不重写已经可用的 PrefixCache / Parked，也不把 SoloSpec 的训练方案直接塞入现有 drafter。

本次源码审计改变了几项重要判断：

1. **首拒点的 correction / bonus 已经被使用。** `run_tokens` 的 greedy 分支取 `choice[acc]` 作为下一 anchor。“把验证器正确的下一个 token 再利用起来”没有新增收益空间。
2. **存在可以便宜重用的草稿数据。** DFlash2 已计算完整的 7 行 Top16 候选、unary logits 与 gate；即使 floor 只返回一小段，其余行仍在设备缓冲中。成功 commit 的 `ingest_rows` 不覆盖这些数组。可以只重跑现有 selector，用纠正后的 anchor 重选尾部，跳过下一次完整 draft forward。接受率是否足够，必须测。
3. **QSA 已有共享读取，但共享维度不同。** `sparse8_g` 在大行数路径共享同一 query 的 GQA heads；当前 verify 的 1–8 行走 scalar reader。新机会是相邻 query 的相同完整 split 共享原始 KV 读取，必须保留每行原来的顺序。
4. **“打开 GDN 分块”已经试过。** v3.0.291 的 `GDN_C8` 和 `GDN_R16` 都更慢。v3.0.427 再提“分块递推”时，必须说明新实现与旧失败实现的区别。
5. **性能测量存在容易误读的边界。** profiler 的 verify 包含 full-logits readback 和 rollback；它不是 HTTP 的 `verify_greedy`。旧 sweep 未输出 gate，不能据此准确重选候选。诊断日志还会增加同步和拷贝成本。

依据：[引擎 API][S-api]、[事务与 Session][S-session]、[DFlash2][S-draft]、[QSA dispatch][S-qsa-rs]、[当前台账][S-ledger]。

### 0.1 不打断当前计划的排期

| 阶段 | 具体工作 | 是否需 GPU | 进入下一阶段的条件 |
|---|---|---|---|
| 现有主线 | 完成已安排的 HX35 判定；统一生产配置下的 cold / append 基线 | 现有窗口 | 使用实际结果；本文不把 NVFP4 head 提前视为上线 |
| PR-0 | 固定身份与计时口径，修 profiler 两处误读，扩充 sweep 数据合同 | CPU 开发；随后短采集 | 缺数据会明确报 BLOCKED，旧输出兼容 |
| PR-1 | DFlash2 候选尾部重选的离线重放 | 已有完整数据可纯 CPU；当前旧 sweep 不足 | 在保留集上，收益上界足够覆盖额外复杂度和波动 |
| PR-2 | 设备 view + 原 selector 的一次尾部重选 | 本地 4090 的短验证窗口 | greedy 与 plain 一致，生命周期及完整 round 成本通过 |
| PR-3 | HTTP greedy 接入和服务回归 | 本地 4090 | 既有多回答速度门与服务正确性门通过 |
| PR-4 | QSA 真实 verify 选块日志 + MoE multiplicity 诊断 | 短诊断窗口 | 有真实可共享 split，且对应时间值得优化 |
| PR-5 | QSA 双 query reader，小范围 opt-in | 本地 4090 | partial 与输出逐位一致，端到端有净收益 |
| 条件研究 | GDN C32 资源受限原型、采样模式候选重用 | 后排、独立立项 | 不重复旧实现；先完成资源/数值合同 |
| 暂缓 | 目标模型树验证、self-draft LoRA、packed one-pass、浅 loop | 不申请云算力 | L 阶段退出，且新训练/状态语义有独立证据 |

**投入控制：**PR-0/1 先做；PR-2/3 与 PR-4/5 是两个可独立停止的分支。不要一次开发全部。下文人日是工程估算：PR-0/1 约 1–2 人日；PR-2/3 约 2–4 人日；PR-4 约 1–2 人日；PR-5 约 2–4 人日。熟悉代码程度、GPU 排队和失败定位都会改变耗时，不是交付承诺。

---

## 1. 基线、证据与已完成事项

### 1.1 固定版本，分清仓库与运行现场

| 对象 | 本次核实版本 | 用途 |
|---|---|---|
| `lkyprogramer/inkling-4090-engine` / `q4-m0` | `88984c84c25528bdfd07db185b579766779545eb` | 所有函数、结构和分派结论的源码基线 |
| `lkyprogramer/CodexGame` / `4090-report` | `462b9d4d95e50273ff4dcd20c1c131f0635beb46` | v3.0.427 台账、w18/w20 记录和 HX35 契约 |
| `NVlabs/SoloSpec` | `8df81c4fbe374c7015f9e648edcc5218da423d43` | Carry、树 oracle、one-pass 的官方参考 |
| GPU / 部署 | 本次未连接 4090 运行现场 | 不声称当前进程、环境或二进制等于仓库 HEAD |

引擎提交时间是 2026-12-14 09:49:29，台账提交时间是 10:15:04，均为北京时间。当前主线以最新 `07_tasks.md` 为准；旧 README 顶部版本号和计划中的历史“现在”表格不能覆盖后来的实验结论。[S-engine] [S-lab]

执行前再读取现场 `IDENTITY`、实际二进制 SHA256 和规范化环境。**代码已经支持某开关，不代表生产已经开启。** 同样，`ExecutionPlan::fingerprint()` 只覆盖 visits 与 taps 等计划字段，不足以唯一标识权重、词表、量化、tokenizer 或 sampler。[S-plan]

### 1.2 已完成或已有失败结论，避免重复立项

| 项目 | 当前证据 | 本方案处理 |
|---|---|---|
| MOE_GROUP 宽度 A/B | v3.0.420 已测，分组路径在各档更快 | 不重新提出“先开 MOE_GROUP” |
| IQ_MRX / TOPK_SEG / DRAFT_ATTN2 / 64K 词表 / PAR | 已进入前序部署门 | 作为基线，不重复累计收益 |
| IQ_DQ | B 类质量和多回答速度门后上线 | 成本模型按真实 DQ dispatch 建立 |
| ROUTER_FUSE=2、AHEAD_V=16、VMAX=3 | HX34 已通过并上线记录 | 不与旧配置混测 |
| DRAFT_S8 | propose 约 1.02→1.08 ms，NO_BENEFIT | 不再建议直接开启 |
| GEMV NARROW / ILP | NO_BENEFIT | 不再参数扫描 |
| AHEAD_VHC | 200K verify_4 8.66→8.72–9.01 ms；不上线 | 从近期候选删除 |
| GDN_C8 / GDN_R16 | v3.0.291 两版均更慢 | 只有新的资源/算法切分才可能重开 |
| persistent kernel | 边界成本上限不足以支持投入，现计划已降级 | 不以“融合更多 kernel”重开 |
| NVFP4 LM head | w20 自测通过，进入 HX35；本固定快照未见 HX35 结果 | 候选数值配置，不能提前作为唯一基线 |

这些结论来自台账与具体结果；不是本次重新实测。[S-ledger] [S-w20]

### 1.3 当前时间账能说明什么

w20 在 H0 数值配置下：

| 指标 | 8K | 200K |
|---|---:|---:|
| verify_1，ms | 5.350 | 5.841 |
| verify_4，ms | 8.251 | 8.692 |
| verify_8，ms | 11.380 | 11.857 |
| propose，ms | 1.004 | 1.009 |
| doc spec 每轮，ms | 7.67 | 9.52 |
| doc spec 每轮 token | 1.82 | 2.98 |

前四行来自 `qwen4-prof`，后两行来自 `qwen4-spec`，**不能直接拼成无缝的 phase 总和**。w20 的 verify 取第二次完整宽度扫描，并对两种运行顺序求平均；这些 shape 已在第一次扫描出现。§4 修正 CLI 的一般计时语义，不是在断言此表仍含首次 capture。H0 以生产数值配置为基础，这些仍是实验室 CLI 数字，不是 HTTP 线上延迟。[S-w20] [S-cli]

尾部重选每个 fresh bank 最多使用一次。额外假定 profiler 的约 1 ms propose 可代表真实 spec 的 fresh 成本、每个 fresh 后都有一次有效重选、轮数和接受长度不变，则省一半 fresh 的代入结果约为 5.3%–6.5%。这只是跨接口的乐观量级示例，**不是实测收益或已证明的端到端上界**。真正预算要用同一 spec 运行中的 draft_ms、整轮墙钟及 bank 触发率。它值得一个小实验，不值得预先搭建大型调度系统。

---

## 2. 真实调用链与必须保留的状态边界

### 2.1 代码定位

| 文件 | 现有关键入口 | 后续用途 |
|---|---|---|
| `crates/api/src/qwen4engine.rs` | `run_job / run_tokens / emit_round / judge` | 请求边界、停止语义、服务接入 |
| `crates/model/src/qwen4/session.rs` | `verify_launch / commit / recompute / feed_draft / propose` | target 事务与 draft 上下文推进 |
| 同上 | `reset / load_checkpoint / unpark / rollback` | 候选失效入口 |
| `crates/model/src/qwen4/draft.rs` | `GpuDraft::propose / propose_kernels / ingest_rows / set_vocab` | 候选银行及尾部 view |
| `crates/model/src/qwen4/draft_ref.rs` | `walk / block_at / DraftSpec` | CPU 选择器参考、配置核对 |
| `crates/gpu/src/lib.rs` | `DeviceBuffer::view / view_mut` | 有边界检查的设备指针切片 |
| `crates/kernels/src/dspark.rs` | `DsparkOps::df2_select` | 复用已有 1×512 线程 selector |
| `crates/kernels-src/cu/dspark.cu` | `astral_df2_select` | 原选择器数学顺序，不改 ABI |
| `crates/kvcache/src/lib.rs` | `StateTxn::commit` | 线性接受前缀；不扩成树事务 |
| `crates/model/src/qwen4/plan.rs` | `ExecutionPlan / Visit / DraftTaps` | visit / 权重层 / 状态槽分离 |
| `crates/cli/src/main.rs` | `cmd_qwen4_spec / cmd_qwen4_prof` | 实验与 trace 接入 |
| `crates/kernels/src/qwen4.rs`、`cu/qwen4.cu` | `attn_sparse8 / sparse8 / sparse8_g / sparse_merge` | QSA reader 增量实验 |

源码链接见文末，均锁定 SHA，不依赖未来 main 的行号。[S-api] [S-session] [S-draft] [S-draft-ref] [S-dspark-rs] [S-dspark-cu] [S-plan] [S-qsa-rs] [S-qsa-cu]

### 2.2 位置约定与正确性

设已提交的上下文是位置 `[0,P)`，位置 `P` 的 anchor 已由 target 产生、尚未消费。一次 verify 的输入是：

| 项目 | 位置 / 作用 |
|---|---|
| verify 输入行 0 | 位置 P 的 anchor |
| verify 输入行 i | 位置 P+i 的草稿 di，1≤i≤k |
| verify 输出行 0 | 预测位置 P+1 |
| verify 输出行 j | 预测位置 P+j+1 |

若接受 `j` 个草稿，提交消耗 `anchor + d1..dj`，新的 committed boundary 为：

\[
C = P + j + 1
\]

`choice[j]` 是位置 `C` 的下一 anchor，已经由现有代码使用。首拒后的后续 logits 依赖错误草稿前缀，不能直接成为真实 target 的未来输出。[S-api] [S-txn]

当前 state-only commit 会在部分接受时恢复边界，再用已记录的行重算 GDN recurrence / conv、PLE history，随后将真实提交的 taps 喂给 draft ring。后续优化必须保留这条路径。[S-session]

### 2.3 accepted、kept、committed、sent 不能混用

| 名称 | 意义 | 谁决定 |
|---|---|---|
| `accepted` | 验证器通过的草稿前缀长度 | target verify |
| `kept` | API 因 EOS / 长度 / 取消最终要求提交的草稿数 | `emit_round` |
| `Commit.committed` | 实际成功提交后的边界 | `Session::commit` |
| `sent` | 实际发送给客户端的 token | emitter |
| `produced` | CLI 完成整轮后累计产生的 token | spec CLI |

新增票据只能取**成功 commit 返回的 `committed`**，不能用原始 accepted 推算。请求结束时不发布复用票据。现有取消分支的 kept 可能包含尝试发送但未成功发送的 token；原调用链随后忘记 PrefixCache。本文不夹带修改该语义，新银行也必须清除。[S-api]

---

## 3. SoloSpec 哪些内容可以借鉴，哪些不能直接接入

官方 Prediction Carry 确实会使用首拒之后、原错误分支上的 verifier suffix logits，将其转换为 top-k 加权 embedding，作为下一轮 draft 的近似提示；训练流程也包含这种输入。它没有把错误分支的 logits 当成真实 target 结果直接提交。[S-solo-rollout] [S-solo-train]

因此需要区分三件事：

| 机制 | 是否新增 target 正确结果 | 是否需要重算 draft | 当前接入判断 |
|---|---|---|---|
| 已有 correction / bonus | 已在正确前缀上产生 | 下一轮原本仍起草 | 已实现 |
| 本文 DFlash2 候选尾部重选 | 否，只重选未经验证的候选 | 跳过一次完整 forward，仅重跑 selector | 可做小型免训练实验 |
| 官方软提示 Carry | 否，是下一轮 draft 的输入 | 仍需相应 draft forward | 要匹配输入接口与训练分布 |

本文候选重选**不是 SoloSpec Carry 的复现**。它来自本项目现有 cand/gate 缓冲和低秩 predecessor / successor scorer 的具体条件。

官方已公开 Qwen3.8 的 two-pass 与 one-pass 配对资产。LiteTree、adapter、embedding、词表与 block layout 有匹配要求，不能拿 Qwen3.8 head 直接装到 Qwen4。外部 DFlash2 和目标模型也不是共享同一套主体权重，不能仅合并调用就得到同权重 one-pass 的收益。[S-solo-root] [S-solo-head] [S-solo-onepass]

当前最值得直接采用的是官方的**拒绝后下一轮状态回放**和**五节点分支 oracle**。前者进入本轮测试，后者留作未来真正做树时的前置条件。[S-solo-best]

---

## 4. PR-0：先修数据合同与测量口径

### 4.1 需要改的文件

| 文件 | 改动 |
|---|---|
| `crates/cli/src/main.rs` | 扩充 sweep 输出；修 profiler phase 名称查找；分别报告 warmup / total / steady |
| `crates/model/src/qwen4/draft.rs` | 保留轻量路径；仅诊断时输出完整 ProposalDetail |
| 台账仓库拟新增 `tools/q4/candidate_tail_replay.py` | 校验 trace、重放策略、给出缺数据原因与成本区间 |
| 台账仓库拟新增 `tools/q4/candidate_tail_contract.json` | 冻结数据版本、身份字段、判断阈值和请求集合 |

### 4.2 两处具体计时修正

**第一处：append 模式的 stderr 误标。** `cmd_qwen4_prof` 末尾通过 `phases[1]` 计算 decode ms/token。当存在 append 时，第二个阶段是 append。改成按 `name == "decode"` 查找；若不存在就不输出 decode，不默认为零。

**第二处：verify 首轮与稳态混合。** 当 reps>1 时，profiler range 排除当前 phase 的首个 repetition，JSON `wall_ms` 则覆盖全部 repetitions；reps=1 时 range 包含唯一一次运行。只有首次遇到尚未缓存且符合 graph 条件的 shape，首轮才可能额外包含 capture；decode、kmax warm 或此前宽度扫描可能已热身。保留旧字段语义，新增：

```text
first_rep_wall_ms
steady_wall_ms
steady_reps
total_reps
first_rep_excluded_from_steady
timing_scope = "verify_full_logits_plus_rollback"
```

first_rep 只表示单独记账的首个 repetition，不保证有热身。不要把总墙钟除以稳态 repetitions，也不要用 capture 范围的 kernel 时间冒充 HTTP 单轮总延迟。`commit` profiler phase 同样包含前面的 verify，不是独立 commit 成本。spec CLI 已在计时前调用 warm_graphs；这里的 profiler 边界不能外推为 spec / HTTP 每轮重复 capture。[S-cli]

### 4.3 旧 sweep 缺了什么

现有 `qwen4-spec --sweep first` 输出 `anchor_pos / anchor / path / cands / logits / scores`。其中 scores 仅针对旧 path 中的 predecessor 计算；虽然 ProposalDetail 取到了 gate，JSON 没有保存 gate。

**结论：旧 sweep 无法在 corrected anchor 改变后准确重选。** 没有 gate、codebook 身份或必要 predecessor/successor 行时，返回 `status=BLOCKED, reason=INSUFFICIENT_DATA`，不能复用旧 scalar scores 假装重新计算。[S-cli] [S-draft]

### 4.4 新 trace 的最小字段

```json
{
  "schema": "q4-candidate-bank-v1",
  "identity": {
    "engine_commit": "...",
    "binary_sha256": "...",
    "target_assets_digest": "...",
    "draft_assets_digest": "...",
    "selector_codebooks_digest": "...",
    "tokenizer_and_template_digest": "...",
    "draft_vocab_digest": "...",
    "numeric_profile_digest": "...",
    "plan_fingerprint": "...",
    "sampling_profile": {"mode": "greedy"}
  },
  "request_id": "...",
  "generation_start_pos": 100,
  "max_tokens": 256,
  "stop_ids": [],
  "source_pos": 100,
  "source_anchor": 42,
  "bank_id": 17,
  "block_size": 8,
  "raw_rows": 7,
  "selector_rank": 256,
  "top_k": 16,
  "floor": 0.35,
  "returned_path": [],
  "raw_path": [],
  "raw_chance": [],
  "candidate_ids": [],
  "candidate_unary": [],
  "gate": [],
  "teacher_tokens_digest": "...",
  "probe_enabled": true
}
```

这是**字段示意**，不是可分析样本；空的必要数组与占位 digest 必须拒绝。此示例的候选/分数/gate 为 `[7,16]`、`[7,16]`、`[7,256]`；解析器实际按 raw_rows×top_k 与 raw_rows×selector_rank 校验。raw_path/raw_chance 保存全部 B−1 行 GPU selector 原始结果；returned_path 才是 floor 后结果。请求级 manifest 还需 teacher 文件定位及摘要。运行配置应从加载后的 DraftSpec 读取，不能仅凭 release 示例硬编码。

codebook 有两个选择：在本机使用锁定 checkpoint，只读需要的 token 行；或采集紧凑的 token→pred/succ 字典。succ 覆盖所有候选；pred 还必须覆盖 source_anchor 与可能成为 corrected anchor 的 teacher token，它们可能从未进入任何 Top16。统一字典按这三类 ID 的并集去重。实际访问缺行返回 BLOCKED / MISSING_CODEBOOK_ROW。保留原始有限值、候选顺序和 tie 规则。

真实 replay 还需要**每个可能 fresh anchor 的 bank**及同一 target 数值配置下的 plain greedy token 流。只采 baseline 实际走到的 rounds 不够，因为新策略会落到不同 fresh 起点。缺任一位置就报告覆盖率和缺项，不插值。

### 4.5 CPU replay 算法

1. 用同一份 teacher token 流和完整 sweep bank，模拟 always-fresh。
2. always-fresh 使用保存的 GPU 原始路径和 chance，按现有 floor 截断，再比较 teacher 的最长匹配前缀。
3. 用初始生成位置、剩余输出预算和 stop IDs 重放 emit_round，得到 kept/finish；推进 `C=P+kept+1`。只有 finish=None 且 teacher 含位置 C，才读 teacher[C] 并发布票据；结束轮只计成本与输出。teacher 不足则 BLOCKED / INSUFFICIENT_DATA。
4. 对可用旧 bank 重选尾部；再次重放验证和停止语义，随后强制 fresh。取消/发送失败属于独立契约故障用例，不混入正常性能 replay。
5. 比较三个臂：always-fresh；原 GPU raw_path[offset:] 直接平移；corrected-anchor 重选。平移臂取原 raw_chance[offset:]，从乘积1重新执行 floor，但这些 chance 仍来自旧前驱；重选臂重新计算。第三臂与第二臂的差别用于判断低秩重选是否真有贡献。
6. 输出每请求的 fresh / reuse / anchor-only 次数、接受长度、实际宽度、首拒位置、触发率和成本估计区间。
7. 开发集只选一个候选策略；保留集冻结参数。不能按每个样本事后选择最佳臂再当成可部署策略。

teacher 只用于离线验证，不进入在线选择器。CPU f64 scorer 只用于算法和边界检查；GPU fp32 reduction 在接近并列时可能选不同 token，最终以 GPU selector 为准。

### 4.6 验收

- [ ] append stderr 与 JSON 中名为 decode 的阶段一致。
- [ ] total / first_rep / steady 次数和时间满足记录的分母定义。
- [ ] 旧 trace 缺 gate、缺 codebook、缺 anchor 时明确 BLOCKED。
- [ ] identity 改动一个关键字段就拒绝混合分析。
- [ ] 诊断开关不会改变 token 或接受路径；诊断耗时不用于提速结论。
- [ ] replay 的 always-fresh 可复现所对应的真实基线轮次；否则不进入 PR-2。

---

## 5. PR-1 / PR-2：一次 DFlash2 候选尾部重选

### 5.1 核心机制与精确偏移

fresh bank 在 `P` 建立。第 `e` 行候选对应位置 `P+1+e`。成功提交后的新 anchor 位于 `C`，下一候选应预测 `C+1`，因此：

\[
\mathrm{offset}=C-P,\quad
\mathrm{available}=\max(0,(B-1)-\mathrm{offset})
\]

| P | 原接受草稿 j | C | 尾部起始行 | B=8 时剩余行 |
|---:|---:|---:|---:|---:|
| 100 | 0 | 101 | 1 | 6 |
| 100 | 1 | 102 | 2 | 5 |
| 100 | 5 | 106 | 6 | 1 |
| 100 | 6 | 107 | 无 | 0 |
| 100 | 7 | 108 | 无 | 0 |

常见错误是零接受时仍使用 row 0。row 0 预测的是旧 `P+1`，而这个位置现在已经成为 corrected anchor；下一候选必须从 row 1 开始。实现先 checked_sub(C,P)，验证 C>P、offset<raw_rows、limit>0 和 n>0；全接受时返回 None，不能用 usize 直接相减造成下溢。元素乘法与整数转换也要检查上界。

floor 不改变原始 bank 的行数。fresh 返回零个或一个 draft，也可能有后续完整候选行可供实验。重选后必须从概率乘积 1 开始，重新应用 floor。

### 5.2 最小数据结构

建议新增纯 host 模块 `crates/model/src/qwen4/candidate_tail.rs`，在 `mod.rs` 注册。以下是**拟新增接口设计**：

```rust
struct CandidateMeta {
    bank_id: u64,
    source_pos: u64,
    raw_rows: usize,
    request_epoch: u64,
    assets_epoch: u64,
    used: bool,
}

struct TailTicket {
    bank_id: u64,
    request_epoch: u64,
    assets_epoch: u64,
    anchor_pos: u64,    // 来自实际 Commit.committed
    anchor: u32,        // target correction / bonus
}

enum ProposalSource { Fresh, TailReselect }

struct ProposalMeta {
    source: ProposalSource,
    bank_id: u64,
    raw_rows: usize,
    offset: usize,
    returned_rows: usize,
}
```

候选设备数组继续由 `GpuDraft` 独占。Session 持有票据，成功 commit 后由调用者确认请求还会继续，才发布下一票据。assets_epoch 在 attach / vocab / 数值资产变更时推进；请求 epoch 每次 HTTP job 开始时推进，即使 PrefixCache 命中。

不把 bank 或 ticket 放进 `Checkpoint / Parked / PrefixCache`。没有跨请求收益证据，首版也不做跨请求复用。

### 5.3 复用现有 kernel，不改变 CUDA ABI

现有 `DeviceBuffer::view(offset,len)` 返回实现 `Dev` 的设备 view；`DsparkOps::df2_select` 已接受这些输入。因此首版只需在 `GpuDraft` 增加方法，调用模式如下：

```rust
// 设计示意：放在 GpuDraft 的新方法内，边界和 epoch 已验证。
let n = (meta.raw_rows - offset).min(limit);
let ci = self.cand_i.view(offset * DF2_TOPK as usize,
                          n * DF2_TOPK as usize)?;
let cv = self.cand_v.view(offset * DF2_TOPK as usize,
                          n * DF2_TOPK as usize)?;
let gt = self.gate.view(offset * rank, n * rank)?;

// 用现有 copy_prefix_from_slice 写入 token[0] corrected anchor。
// 用原 pred/succ、cap=0、c1k=None、原 1×512 线程 selector。
// 同步后用 token.to_vec_range(1,n)、chance.to_vec_range(0,n)，重新按 floor 截断。
```

必须复用实际 `df2_select` 调用，保留候选顺序、warp 求和、同分取先项规则。首版不需要新 CUDA 函数、position-offset ABI、tree scorer，也不需要第二套 codebook。[S-gpu] [S-dspark-rs] [S-dspark-cu]

现有 `ingest_rows` 会改 draft 的 `pos / ctx_raw / ctx_n / kv / ring`，但不写 `cand_i / cand_v / gate`。新方法不能依赖 ingest 后的旧 `pos` buffer 表示 source_pos，位置必须来自 host metadata；本次 selector 关闭 C1K，避免混入错误的随机位置。[S-draft]

### 5.4 精确行为，不隐藏 fallback 成本

拟新增开关：`ASTRAL_Q4_DRAFT_TAIL=off|one`，默认 `off`，会话创建时解析。它在当前源码不存在。

- 无合法 bank、ticket 不匹配、尾部不足：调用原 fresh propose，记录 fallback reason。
- 合法重选产生非空 path：正常 target verify。
- 合法重选被 floor 截成空 path：**本轮只验证 anchor**；银行仍计为已使用，下一轮强制 fresh。
- CUDA / 拷贝 / session 错误：返回 Err，沿现有故障路径处理；不能吞错并静默 fallback。
- 同一 fresh bank 最多被 take 一次。不得连续多轮复用同一旧 gate。
- v0 保留原 `committed + block > capacity` 停止规则；不能顺便修改接近容量末端时的语义。
- `DFlash2` 之外的 `MTP / none / loop` 路径保持原调用；不假定这些路径也存在相同 bank。

不在重选为空后偷偷重新跑 fresh；那样成本结构会变成“额外 selector + 原 draft”，应另设独立实验臂才能比较。

### 5.5 生命周期：不能在通用 restore 里清银行

| 事件 | bank / ticket 行为 | 原因 |
|---|---|---|
| fresh 开始，任何设备覆写之前 | 撤销旧 bank/ticket，新 generation 暂无效 | 防止失败后旧身份指向部分覆写的数组 |
| fresh 完整执行、同步与必要读回成功 | 发布新 bank，used=false；失败不恢复旧 bank | 只有完整结果可重用 |
| 成功 commit + 请求继续 | 用实际 C 与下一 anchor 发布票据 | 只有此时才可消费尾部 |
| 尾部 take | used=true，清票据 | 最多一次 |
| reset / checkpoint load / rewind / unpark | 失效 | 状态时间线改变 |
| 新 HTTP job，包括 cache hit | 失效并增 request_epoch | 防止相同长度的不同请求串用 |
| 普通 step / prefill | 外层入口失效 | 新上下文推进不是旧票据的提交链 |
| public rollback / error / cancel / EOS / length | 失效 | 请求或事务未按继续路径结束 |
| set_vocab / 新资产 / attach | 失效并更新资产身份 | old bank 的 token / score 语义不再匹配 |
| commit 内部 restore / recompute / feed_draft | **保留 bank，暂不发布票据** | 正常部分提交本来就调用 restore |

最后一行很关键：把失效钩子放进通用 `restore()`，会使每次部分接受后的 bank 被清空，实验表面可运行却永远没有命中。[S-session]

### 5.6 接入顺序

1. `candidate_tail.rs`：纯 host 的身份、offset、一次消费和失效状态机。
2. `draft.rs`：成功 fresh 后发布 metadata；新 tail 方法使用 view 重跑 selector。
3. `session.rs`：新增 `try_propose_tail(...) -> Result<Option<...>>` 与发布/失效入口；原 `propose` 保持兼容。
4. `main.rs::cmd_qwen4_spec`：增加实验 arm 与新 round 字段。先在 CLI 跑正确性和性能。
5. `qwen4engine.rs`：仅 greedy 分支选择 tail/fresh；`emit_round` 后根据 `fin` 与 commit 结果决定是否发票。
6. 最后才启用 HTTP 的 opt-in；采样路径首版继续 fresh。

### 5.7 显存与 graph

发布配置示例 B=8、K=16、rank=256：

- cand_i + cand_v：`7×16×(4+4)=896 B`；
- gate：`7×256×4=7168 B`；
- chance 和 token：`7×4+8×4=60 B`；
- 总共约 8 KiB，**这些设备缓冲已经存在**。新机制只增加小量 host metadata。
- 不复制完整 logits，不新增完整 KV，不复制 pred/succ 词表。

首版 tail selector 用一个 eager launch；fresh graph 不变。eager 的 launch、同步与读回全部纳入 proposal_ms。只有实测证明 launch 成为瓶颈后才考虑 capture；若 capture 按 offset / n 建图，key 必须含这些形状，且地址与资产 epoch 一致。不要为了一个小 kernel 先建立复杂 graph cache。

### 5.8 正确性验收

- [ ] off 模式与基线 token、轮次、accepted、bonus 全部相同。
- [ ] 所有 width=1..8、所有 accepted 前缀；P 不为零。
- [ ] 零接受从 offset=1 开始；全接受无尾部。
- [ ] floor 截短不丢弃 raw bank 行；重选 floor 空时 anchor-only。
- [ ] corrected anchor 会改变 scorer 路径；同分仍取原候选顺序。
- [ ] 每个 bank 最多重选一次；重复票据拒绝。
- [ ] EOS 在接受前缀内、EOS bonus、max_tokens 小于 block、cancel 和发送失败。
- [ ] reset / rewind / park-unpark / cache-hit 新请求 / set_vocab 后不命中旧 bank。
- [ ] 部分 commit 后 draft ingest 正常发生；下一轮 fresh 与从实际前缀重建的 fresh 一致。
- [ ] 比较 GPU 原 selector 与 view-offset selector，包含 offset=1..6、非整数量级 logits、近同分输入。
- [ ] 在 graph=0 与 graph=2 中验证 target 与后续若干 token，不只检查本轮。
- [ ] 对每一目标数值配置分别满足 greedy spec==plain；遇到宽度引起的排序变化，记录为失败并定位，不能把“理论上 lossless”当豁免。

---

## 6. PR-3：成本判定、HTTP 接入与采样边界

### 6.1 用整轮成本评判

对每请求记录：

\[
R=\frac{\sum T_{\text{round}}}{\sum \Delta C},
\qquad
\Delta C=C_{\text{after}}-C_{\text{before}}
\]

完整 round 包含 proposal、verify、commit、所有 host 控制与同步。另报服务指标：

\[
R_{\rm HTTP}=
\frac{\sum (t_{\rm end}-t_{\rm first\ valid})}
     {\sum(\mathrm{completion\ tokens}-1)}
\]

短输出的过滤只用于速度统计，不能在服务成功率中删除它们。CLI 的 `produced`、截断后的返回数量及 committed advances 分别保留；不能把超出请求预算但已计算的最后一整轮丢进分子、又声称只做了请求 n 个 token 的工作。[S-cli] [S-hx35]

如果 baseline 与候选的平均 round 成本分别为 `C_b / C_t`，平均推进长度为 `μ_b / μ_t`，候选要更快，至少需要：

\[
\frac{\mu_t}{\mu_b}>\frac{C_t}{C_b}
\]

这就是停止依据：省了 draft 但接受长度下降更多，应判 NO_BENEFIT。

### 6.2 未来的宽度策略只做一层简单校准

只有 PR-2 已证明有效，才考虑用历史数据选择“fresh / reuse / 减短 path”。当前 `chance` 是 Top16 局部分数归一化后的指标，不是 target 接受概率；直接乘积不能当成已经校准的概率。

拟议离线模型：

- 用开发集估计 `S_j=P(A≥j | context_bucket, proposal_source, chance_prefix, rejection_history)`。
- 估计 `E[ΔC]=1+ΣS_j`，结合真实 context×width 成本表。
- 保留当前 floor=0.35 为对照，不再穷举一长串 floor。
- 低样本桶回退基线；在保留请求上检查，不按同一请求挑最佳参数。
- 不使用本轮 verify 之后才知道的真实 routes 选择本轮宽度。
- 没有可重复的增量就停止，不引入在线学习或新调度框架。

### 6.3 采样模式是独立阶段

现有 HTTP `judge` 对确定性草稿 d，以 target `p(d)` 接受；否则从排除 d 后的残余 target 分布采样。在目标分布与随机数条件成立时，任意确定性提案都可以维持该输出分布：

\[
P(X=d)=p(d),\qquad
P(X=x\ne d)=(1-p(d))\frac{p(x)}{1-p(d)}=p(x)
\]

所以“新候选仍可验证”在数学上成立；但**更换 proposal 后，相同 seed 不必给出相同文本**。真实实现还需验证数值路径、sampler 过滤、随机数位置与状态隔离。[S-api]

后续启用采样时：

- 固定 `c1k=None`，不读取未来位置的 target 随机数来决定 proposal。
- 保留现有 judge 接受/纠正算法及绝对 position 约定。
- 做固定小词表的解析分布与多 seed 统计，再做真实题集质量门。
- 在请求之间插入不同请求，检查同请求结果不依赖进程级残留状态。
- 不把“同 seed 与 plain 不同”自动判错，也不把“质量看着差不多”当成分布证明。

配套 CPU 参考已验证单点提案的解析分布，但没有验证 CUDA 或生产 PRNG。v0 不开启这一阶段。


---

## 7. PR-4 / PR-5：QSA 在相同 split 内共享 KV 读取

### 7.1 当前形状与真正的缺口

release 配置中，QSA 为 16 query heads、2 KV heads、head_dim=256；压缩 block=4 token；indexer budget=2048，因此每行最多保留 512 个完整 block，另有最多 3 个尚未闭合的尾 token。每个 attention split 处理 16 blocks，即 64 个位置；最多 33 splits。[S-config] [S-qsa-rs]

当前 dispatch：

- `ntok≤8`：scalar `astral_q4_attn_sparse8`；
- 较大行数：已有 `sparse8_g`，在同一个 query 内共享 GQA heads；
- `ntok>16` 且相应开关/形状满足时：已有 MMA 变体。

**新工作只针对 verify 小行数。** 不能把已有 GQA 共享、prefill MMA 或 ATTN_VT 再算一次新增收益。

### 7.2 先采真实 verify，不能沿用旧 kept dump

现有 `dump_kept` 针对 plain prompt，拒绝带 drafter 的 session。`kept_blocks` 在 `SCRATCH_ALIAS=1` 时拒绝读取，因为 MoE 会复用 indexer scratch；它还会在返回前排序。当前 indexer 契约本来就是升序，这次排序通常不改变有效结果，但该接口无法独立验证原始 buffer 顺序，也不能提供实际 spec verify 的采样。新日志直接保存当轮原始 ordinal。[S-session] [S-qsa-rs]

拟新增诊断开关 `ASTRAL_Q4_QSA_LOG=1`，仅在专门采集进程中开启：

1. 按 `plan.visits` 建立 QSA visit→日志槽映射，不能只按物理层去重。
2. 在 `layer_forward` 的 `idx_select` 之后、后续 MoE 覆写前，**同一 stream** 将原始 `kept / nkept` 复制到独立 buffer。
3. 保留原 ordinal，禁止排序；分别记 `visit / weight_layer / state_slot / pass`。
4. CLI 于 verify 后、commit 前读取。读取数据属于 verify 的暂态候选，不是 commit 后真实路径的持久状态。
5. 首版只采 `t≤min(lmax,8)`；不支持的形状标明 omission reason，不静默缺行。
6. 统计：相邻 query 的集合交集、同 ordinal 比例、**完整 16-block split 逐 ID 相同率**、不完整 split 和尾 token 比例。

日志空间为：

\[
4\times Q_{\rm visits}\times D\times(512+1)\ {\rm bytes}
\]

trunk 的 Q=10、D=8 时是 **164,160 B，约 160.31 KiB**。独立分配且不加入 scratch alias；不缓存 KV，不积攒整段生成的 GPU 日志。采集完成后拷回并复用同一日志区。

graph 中增加 D2D nodes、主机读回都会改变性能；关闭日志的另一次运行才能用于速度判断。

### 7.3 首版 kernel：只做两个 query 的完整相同 split

拟新增 `astral_q4_attn_sparse8_qpair`，放在 `crates/kernels-src/cu/qwen4.cu` 的现有 reader 旁。Rust 改 `Qwen4Ops` Function 加载、开关及 `attn_sparse8` 分派。

拟新增开关 `ASTRAL_Q4_ATTN_QPAIR=1`，默认关闭，会话创建时固定。接管条件：

```text
enabled && 2 <= ntok <= 8 && compress == 4 && FP8 KV path
```

其他形状继续原 dispatch。kernel 显式接收 `ntok`，不能只靠 `ceil(ntok/2)` 的 grid 推断奇数尾行。

**launch：**`grid=(heads,max_splits,ceil(ntok/2))`、`block=256`。每 CTA 负责同一 head/split 的两行；每行使用原来的 4 warps。

CTA 内：

1. 计算两行各自的合法性、pos、nkept、split 数、tail 和 slot 数；无效行不能访问输入，也不能提前退出使另一行卡在 barrier。
2. 两行都存在、该 split 对两行都是完整 16 blocks，且 16 个 block ID 逐项完全相同，才启用 shared path。
3. shared path 将原始 FP8 K/V bytes 与原始 f32 scales 装入共享内存，供两行读。
4. 任一条件不满足，仍在同一 CTA 中执行两行各自的原 global loads；不另发 fallback kernel。
5. 每行保持原 slot 次序 `warp_in_row, +4, +8...`、每 lane 的 8 个维度次序、fmaf、scale、online softmax、4-warp merge 顺序。
6. 两行计算完并同步后，共享 raw slab 可复用为各自 warp accumulators；写入原有 partial 地址布局。
7. `astral_q4_attn_sparse_merge` 不改；target mask、选块、KV 布局、checkpoint 都不改。

集合重叠高并不够：如果 ordinal 或 split 不同，首版不能重排来凑共享，否则会改变归约顺序。不同 ordinal 的 gather 是另一项设计，暂不做。

### 7.4 内存和资源预算

| 项目 | 数值或约束 |
|---|---|
| 8 行 verify 使用的 partial | `8×16×33×258×4=4,359,168 B`，约 4.157 MiB |
| tmax=128 时已有 reader workspace 容量 | `128×16×33×258×4=69,746,688 B`，约 66.516 MiB |
| qpair 新增 global workspace | 0，复用原 partial |
| 单 CTA raw K/V shared slab | `2×64×256=32,768 B` |
| scales + warp m/l | 约 576 B，加少量标志和对齐 |
| fallback 成本 | 多一行合组、比较、barrier、较大的 CTA；必须实测 |

4.16 MiB 是一次 8-row 使用区间，不能写成 Session 只分配这么多。已有 workspace 可能归属于 alias group；新方案不得增加一个同容量副本。[S-qsa-rs] [S-memory]

约 33.4 KB shared 不保证 occupancy。寄存器、spill、奇数尾行、shared load 与原 L1/L2 命中都会影响结果。共享一次原始读取也不意味着 DRAM 流量减半。

### 7.5 何时值得实现

先用 PR-4 的实测数据回答：

- small-verify reader 在整个 round 中占多少时间？
- 完整相同 split 在实际 width / context / 请求类别中占多少？
- 重叠是否集中在很少出现的宽度？
- 即使可共享原始读取完全消除，能支付多少额外控制/同步成本？

若收益上界接近现有运行波动，停止在诊断阶段。若有信号，PR-5 只做上面的一个小 kernel，不先开发 union、排序、跨层索引缓存。

### 7.6 验收矩阵

现有 `q4_sparse_group_cases` 已比较最终输出和完整 partial 的 `f32::to_bits()`。新增 `q4_sparse_qpair_cases` 复用这一标准。[S-selftest]

- [ ] ntok=1..8，特别是 3/5/7；n=1 fallback；9/16/17 不抢原路径。
- [ ] 全相同、全不同、部分相同 split；同集合不同 ordinal。
- [ ] 不同 nkept、非 16 整倍数 K、零完整 block。
- [ ] tail token 数 0/1/2/3，跨 compress=4 边界。
- [ ] 非 NaN FP8 数据、零 scale、原始尺度值完整保留。
- [ ] 输出和 partial 逐位一致；sentinel 检查无越界、多写、漏写。
- [ ] eager / graph=2；图 warm 后变换位置、选块和请求内容。
- [ ] 同一数值配置下 spec 的 token、accepted、bonus、后续状态回放一致。
- [ ] 无日志版本的端到端解码有稳定净收益；kernel 快但整轮不快，记机制结果，默认仍关闭。

---

## 8. MoE 只补完整诊断，不凭 distinct experts 决定新算法

### 8.1 当前诊断有两个缺口

`ROUTE_LOG_VISITS=64` 会把更长执行计划截断。当前 trunk 40 visits 不受影响，但 core=12..28、T3 的计划有 72 visits；不能把前 64 个的和称为全模型结果。`route_distinct` 会同步 stream，将整个 log 拷回 host 后去重；spec 又只保存总和。[S-session] [S-plan]

改动：

- 按实际 `plan.visits.len()` 分配容量，使用 checked_mul。
- 记录 `planned_visits / logged_visits / rows / slots`，遗漏即 BLOCKED。
- 保留旧输出字段，新增每 visit 的 multiplicity histogram 与最大 multiplicity。
- 分别记录 gate_up / down 的 dtype 和实际 dispatch，不能只记录环境开关。
- 诊断仅在独立采集进程启用，不进入在线 proposal 决策热路径。

40 visits×8 rows×8 slots 的 i32 日志是 10,240 B；72 visits 是 18,432 B。小空间可以修正覆盖率，但不能据此忽略 DtoH 和同步成本。

### 8.2 真实权重扫描代理

`iq_grouped_mrx<F,R,P>` 与 `iq_grouped_dq<F,R,P>` 每次处理同 expert 的 P 个 slots，然后再次扫描该 expert 的权重。令 `m_e` 为某 expert 的出现次数：

\[
\mathrm{passes}=\sum_e \left\lceil \frac{m_e}{P}\right\rceil
\]

distinct experts `U` 只是粗特征。当前 IQ_DQ 使用 P=2；相关 MRX 分支在 slots≤8 时 P=1，之后为 P=2。支持 IQ_DQ 的矩阵会绕过相应 MRX 分支，两个开关的收益不能简单相加。[S-gemv] [S-ops]

例如同样 U=2、slots=4，分布 `(2,2)` 对 P=2 需要 2 passes；`(3,1)` 需要 3 passes。即使 U 一样，代码层面的重复权重工作也不同。

这个 passes 仍不是精确 DRAM 字节数：cache、按输出行并行、量化解码和指令吞吐都影响实测。它用于解释成本残差，不能代替 ncu。

### 8.3 不进入当前 scope 的事项

- 不强制 target 多行共享 expert IDs。
- 不以“专家并集小”推导接受率高。
- 不使用本轮已经算完的 routes 伪装成同轮可用的在线特征。
- 不重开已通过的 MOE_GROUP 或已失败的同类参数扫描。

如果历史 multiplicity 相比 context×width 成本表没有稳定预测增量，保留诊断即可，不增加策略分支。

---

## 9. prefill 的实际急需与 GDN 后备原型

### 9.1 先统一生产配置

w18 的 200K 实验是 50 个 4096-token chunks，GPU 忙 17.904 s，空闲不足 1.3%。它包含完整 draft ingest 的 1.191 s；生产配置已用 `DFEED_TAIL / DFEED_LAST` 裁剪这部分。**不能把这 1.191 s 再列为新收益。** “生产约 16.7 s”是结果文档的推断，不是本次或该窗口的直接生产测量。[S-w18]

需要补齐同一数值配置下的：

- 200K cold prefill；
- 100K 以上前缀追加 512 / 2K / 8K；
- PrefixCache 命中与 checkpoint mark 切分；
- 相同 DFEED、tmax、词表、overlay、head、graph 环境。

indexer 是 w18 中随上下文增长最明显的部分：总计 1.426 s，最后四分之一 chunks 占其总时间约 41%。不过 TOPK_SEG、IDX_G、MMA 等已有实现必须保留为基线；没有进一步的具体指令/数据流证据，本方案不虚构一个“换更快 top-k”任务。[S-w18] [S-ledger]

### 9.2 GDN 为什么不能再写成开关优化

真实调用链在：

```text
session.rs::layer_forward / recompute
→ kernels/src/qwen.rs::QwenOps::gdn
→ kernels-src/cu/qwen.cu
```

注意是 `qwen.cu`，不是 Qwen4 专用 reader 所在的 `qwen4.cu`。

源码已有 C64 WY、C64 two-pass、C8、R8/R8V/R8U2/4/5、R16。部署 u5 已经过前序门。旧 C8 测过 651 对 617.5 μs、200K +0.5%；R16 同样更慢。[S-qwen-rs] [S-qwen-cu] [S-ledger]

| 现有路径 | 动态 shared memory | 当前 sm89 条件 |
|---|---:|---|
| C64 chunk | 203,264 B | 超过项目上限 |
| C64 prep2 | 102,400 B | 超过项目上限 |
| C64 scan2 | 143,872 B | 超过项目上限 |
| C8 | 93,056 B | 能派发，但已有负结果 |

项目采用的 sm89 合同上限是 101,376 B；代码通过实际设备 opt-in 属性判定。不能把上表前三项理解为仅缺一个环境变量。

### 9.3 唯一保留的具体新原型：C32 two-phase FP32

**状态：DEFERRED；先做离线资源与数值设计，不进入本轮 GPU。**

把已有 C64 的 W/U/P 准备与 scan 重新切成 32-token chunk，是区别于旧 C8 的新假设。按现有 padding 推算：

\[
S_{\rm prep}=4(2\cdot32\cdot132+32\cdot68+32\cdot33+3\cdot32)
=47{,}104\ \text{B}
\]

\[
S_{\rm scan}=4(128\cdot32+3\cdot32\cdot132+32\cdot36+32\cdot33+32)
=76{,}032\ \text{B}
\]

但 T=4096、VH=32 时，全局 scratch 是：

\[
32\lceil4096/32\rceil(32\cdot128\cdot2+32^2+32)\cdot4
=151{,}519{,}232\ \text{B}
\]

即 **144.5 MiB**，必须计入实际 arena 峰值和 park 同驻条件；不能只报 shared 能装下。这是从代码布局推导的候选预算，尚未编译验证。

**不能只把 `G2_CH` 从 64 改成 32。** 当前 cumsum、Gram、D/O 线程映射仍写 64 行；直接减常量会越界。新设计必须逐项修改行映射、M/P stride、scratch offsets 以及 Rust 大小计算。S 的 128 key rows / 32 value columns 不缩小。

| 文件 | 真正需要改什么 |
|---|---|
| `cu/qwen.cu` | 新 C32 prep / scan symbols，独立合法线程映射 |
| `kernels/src/qwen.rs` | 新 symbol 加载、capability gate、scratch 计算，诊断显式调用 |
| `testing/src/selftest.rs` | output + final state + split 后续递推；非零初态与尾块 |
| `model/src/qwen4/session.rs` | 筛选通过后显式区分 prefill execution kind；recompute/verify/decode 不变 |
| `model/src/qwen4/memory.rs` | 新 scratch 生命周期、峰值和回执 |

这不是 Tensor Core 方案。它增加全局 scratch 流量，scan 仍有顺序 chunk 链，未必比 u5 快。

### 9.4 数值、状态与停止条件

C32/WY 改变更新顺序，即使都是 f32 也属于数值变化，不能按 A 类逐位优化批准。

保留现有顺序：原始投影记录→causal conv→conv history 更新→q/k normalize 与 gate prep→recurrence→gated norm。不得重复 normalize；conv 历史保存的是原始输入，不是卷积输出。强衰减使用差值指数，尾块 padding 不推进状态。[S-qwen-cu]

只允许显式 long-prefill 使用候选，不能仅靠 `ntok>16`：未来宽 verify 与部分接受 replay 可能跨阈值，选到不同数学路径。`recompute` 强制保留当前递推；checkpoint 的 f32 state 布局不改。若新路径以后进入 graph，execution kind 也要进入 graph 身份。

候选在不同 prefill launch / checkpoint mark 切分下不承诺逐位相同；cold、split、restore 后继续 decode 的差异，按预先冻结的数值合同验收。资源检查覆盖 static + dynamic shared memory、寄存器和 spill，不能只核对动态布局常量。

进入 GPU 之前：

- [ ] C32 全部行/线程索引经审查，独立顺序递推 oracle 能检出错误。
- [ ] 输入、输出和 final state 的误差合同已冻结，不只给一个短例阈值。
- [ ] scratch 峰值及资源合格；按部署 u5 做成本对照。
- [ ] 不混入 BF16 / TF32、conv 融合或其他变量。

最多两轮：第一轮测完整 prep+recurrence，覆盖 31/32/33、63/64/65、37/300/2048/4096、强衰减和非零状态；有稳定优势才做第二轮 32K/200K 真实 prefill 与非整块 prefix mark。通过冒烟后仍需既有数值质量门；无稳定总体收益即 NO_BENEFIT。

当前可回收的“递推”池只有约 1.17 s，不是整个 GDN 类的 2.087 s。以 w18 的 17.9 s 为分母，即使递推快 2×，算术节省也约 0.585 s / 3.3%。这个量级支持后备探索，不能支撑确定的巨大收益承诺。


---

## 10. 实现提交与可执行命令

### 10.1 提交顺序与评审重点

| 提交 | 改动范围 | 必交产物 | 评审最应检查的错误 |
|---|---|---|---|
| 0a | CLI phase 名称、steady 计时字段 | 旧 JSON 兼容样例、分母说明 | append 被当 decode；首轮混入稳态 |
| 0b | sweep gate / identity / raw_rows | schema 与缺项失败样例 | 旧 scores 冒充 corrected scorer |
| 1 | CPU replay 与 host bank 状态机 | 开发/保留集分离、负对照 | 未来信息泄漏、缺 anchor 被插值 |
| 2a | GpuDraft tail view + selector | offset/边界 GPU 自测 | 读旧 path 尾部、重复使用 bank |
| 2b | Session tickets 和失效 | reset/rewind/park/error 回归 | 在内部 restore 失效，或跨请求残留 |
| 3 | HTTP greedy opt-in | 完整服务与多回答 A/B 记录 | accepted 代替 kept、结束后仍发票 |
| 4a | QSA pre-alias logs | 原始 ordinal 样本、覆盖率 | MoE 后读已覆写 scratch；日志排序 |
| 4b | routes 动态 visits/multiplicity | 完整 visits 与 dispatch 字段 | 64 截断；用 U 当读权重次数 |
| 5 | qpair reader | partial/output bitwise、资源、性能 | 奇数行 barrier、顺序改变、spill |
| 后排 | C32 FP32 原型 | 映射证明、内存预算、数值合同 | 仅改常量；长 prefill 误进 verify |

每一项都能单独回滚；默认开关关闭。诊断与实验代码可先合入开发分支，开关默认值变更必须依据独立验收结果。当前任务仅交付文档，没有向任一仓库推送。

### 10.2 本次已经可以运行的 CPU 附件

解压配套 `Qwen4_4090_SoloSpec_CPU_Kit_20261214.zip` 后：

```bash
python3 -m unittest discover -s carry_reference -p test_carry_reference.py -v
```

只需 Python 标准库；无模型、无网络、无 GPU。实际归档结果为 22 项 PASS、exit code 0。它验证抽象 target 与候选银行契约，不是引擎单元测试或性能验证。

### 10.3 在工程机上的环境准备

下列命令是**未来实现后的执行步骤，本次未执行**。不要运行旧 gate 脚本以隐式停止服务，也不要 `source run.sh`；run.sh 可能包含服务动作。

事先由执行者确认并填入这些变量：

```bash
: "${PLAN_ENGINE_CHECKOUT:?独立引擎工作树绝对路径}"
: "${PLAN_LAB_PACKAGE:?当前台账包绝对路径}"
: "${PLAN_GUARD_BASELINE:?既有driver指纹文件绝对路径}"
: "${PLAN_OUT:?本任务独立证据目录}"
: "${PLAN_MODEL_DIR:?现有已批准的Qwen4模型目录}"
: "${PLAN_DRAFT_DIR:?现有已批准的DFlash2目录}"
: "${PLAN_INPUT_IDS:?冻结的输入token文件}"
: "${PLAN_CAPACITY:?与本轮上下文匹配的容量}"
```

不覆盖既有树，不自动 pull。先记录 `git rev-parse HEAD`、工作树状态、权重/词表/输入 digest。若当前基线已前进，先把新提交与本文涉及文件的差异复核并更新 identity，不能仅换 SHA 就声称本文仍完全适用。

将运行环境整理为显式键值表，重复变量按最终有效值归一化。当前 HX35 脚本的 H0 构造可作为核对来源，但最终以现场有效配置为准；A/B 只允许变更被测机制及为其所需的显式实验字段。[S-hx35]

### 10.4 构建与测试命令

真实 crate 名是 `astral-cli`。4090 构建必须明确 arch=89；没有 nvcc 的 host-only 占位构建不算 GPU build 成功。[S-build]

```bash
set -euo pipefail
cd "$PLAN_ENGINE_CHECKOUT"
mkdir -p "$PLAN_OUT"

bash "$PLAN_LAB_PACKAGE/tools/driver_guard.sh" check "$PLAN_GUARD_BASELINE"

build_rc=0
ASTRAL_CUDA_ARCHS=89 cargo build -p astral-cli --release \
  > "$PLAN_OUT/build.txt" 2>&1 || build_rc=$?

bash "$PLAN_LAB_PACKAGE/tools/driver_guard.sh" check "$PLAN_GUARD_BASELINE"
test "$build_rc" -eq 0

cargo fmt --all -- --check
```

新增纯 host 模块后，针对性测试命令：

```bash
ASTRAL_CUDA_ARCHS=89 cargo test -p astral-model --lib candidate_tail
ASTRAL_CUDA_ARCHS=89 cargo test -p astral-api --lib
```

上述 cargo test 也可能触发构建，执行时套用相同 driver guard 前后检查。`candidate_tail` 是拟新增模块过滤名，当前基线没有这些测试；不能因为筛选出“0 tests”就判 PASS。

GPU selftest 使用：

```bash
"$PLAN_ENGINE_CHECKOUT/target/release/astral" selftest
```

当前 selftest 没有 `--filter`。所有 GPU 操作在项目既有窗口规则和最新授权内执行，同卡串行；不改 driver、时钟、power limit，不清系统 page cache。本文不会恢复已停止的云 GPU 申请。

### 10.5 真实 CLI 入口与拟新增开关分开写

**当前存在的端到端入口：**

```bash
"$PLAN_ENGINE_CHECKOUT/target/release/astral" qwen4-spec \
  "$PLAN_MODEL_DIR" "$PLAN_DRAFT_DIR" "$PLAN_OUT/fresh" \
  --capacity "$PLAN_CAPACITY" --tmax 128 --n 256 "@$PLAN_INPUT_IDS"
```

该命令必须在显式的目标数值/运行配置环境下执行，不能用空 shell 默认值冒充生产。`tmax=128` 是短实验的示例值；若比较部署 prefill，则保持部署 tmax，例如 4096，并把显存差异写进回执。

**PR-2 实现之后才存在的实验开关：**

```bash
ASTRAL_Q4_DRAFT_TAIL=one \
"$PLAN_ENGINE_CHECKOUT/target/release/astral" qwen4-spec \
  "$PLAN_MODEL_DIR" "$PLAN_DRAFT_DIR" "$PLAN_OUT/tail" \
  --capacity "$PLAN_CAPACITY" --tmax 128 --n 256 "@$PLAN_INPUT_IDS"
```

CLI 必须实际接入同一 policy，输出 source / bank / offset 字段；只设置未被程序读取的环境变量不能算启用。记录 `candidate_rounds>0`，同时给出应当触发却未触发的原因。

**现有 profiler 入口：**

```bash
ASTRAL_PROF_PHASES=verify_2,verify_4,verify_8 \
"$PLAN_ENGINE_CHECKOUT/target/release/astral" qwen4-prof \
  "$PLAN_MODEL_DIR" "$PLAN_OUT/prof" \
  --capacity "$PLAN_CAPACITY" --tmax 128 --decode 32 \
  --verify 1,2,4,8 --reps 20 --gap-ms 300 \
  --draft "$PLAN_DRAFT_DIR" "@$PLAN_INPUT_IDS"
```

它用于形状/组件归因，不代替 spec / HTTP 整轮比较。当前 DFlash2 spec CLI 没有通用 `--k`；不能写一个不存在的参数假装已固定宽度。

**现有 sweep 入口，在 PR-0 后导出完整 bank：**

```bash
: "${PLAN_SWEEP_FIRST:?teacher流中初始prompt的token数}"

"$PLAN_ENGINE_CHECKOUT/target/release/astral" qwen4-spec \
  "$PLAN_MODEL_DIR" "$PLAN_DRAFT_DIR" "$PLAN_OUT/banks" \
  --capacity "$PLAN_CAPACITY" --tmax 128 \
  --sweep "$PLAN_SWEEP_FIRST" "@$PLAN_INPUT_IDS"
```

这里输入必须是冻结的“prompt + 同数值配置生成的 teacher stream”，不能拿任意语料序列冒充模型实际生成。现有 sweep 对末端要求有足够完整 block；采集 teacher 时应附加足够尾 token，或在 replay 明确限制到完整覆盖区域，不能在末端缺 bank 时默认生成成功。

### 10.6 实验窗口与退出码

项目当前文档要求生产停启通过 `tools/lab_window.sh`；历史脚本存在直接 systemctl 的实现细节，不能照抄覆盖最新现场约束。执行新任务时复用现有受控窗口入口，把单次实验脚本放在独立目录；若用户最新指令要求保持服务停止，则按该指令处理恢复行为。[S-agents]

新 runner 必须保证：

- 记录完整命令数组、显式环境和返回码。
- 发现质量 / 正确性失败即非零退出；“打印 HOLD 但 exit 0”不能让上层自动进入部署。
- `PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED` 是不同结果，不能用单个布尔混掉缺数据。
- 最多两轮有证据支持的修正；失败后保留原始输出，不换简单样本过门。
- 不需要改变现有实验目录或历史记录；新增证据按任务自己的目录保存。

---

## 11. 验收、收益和停止规则

### 11.1 四层验证，不能互相替代

| 层 | 能证明什么 | 不能证明什么 |
|---|---|---|
| 本次 CPU 契约参考 | 偏移、一次消费、终止、wrong-prefix 与线性状态规则可被检查 | 真模型、CUDA 数值、性能 |
| 新代码 unit / GPU selftest | 接口、边界、显存访问与局部数值路径 | 真实请求的接受率与总收益 |
| CLI 配对运行 | 同资产下完整生成的 token、轮次与成本 | HTTP 缓存、取消、TTFT、客户端行为 |
| HTTP 与质量门 | 服务生命周期、真实采样/质量、端到端成本 | 对所有未来任务的普遍保证 |

### 11.2 配对性能面板

在冻结结果前确定请求集和门限：

- 上下文：8K 为短路径防回退；32K 与 200K 沿用主要服务面板。
- 请求类别：代码、中文、普通问答，保留未参与策略开发的文本。
- greedy：同 target 数值配置，必须逐 token 对齐；报告 raw rounds、产出和停止原因。
- 采样：v0 完全 fallback；将来启用时另走质量与分布验证。
- 顺序：AB/BA 交替至少 5 对作筛选，按原计划安排留出文本复验。
- 无 profiler、无 QSA_LOG / ROUTE_LOG / ProposalDetail 完整读回的版本作最终判定。
- 记录时钟、功耗、温度与 GPU 使用情况，不锁频，不以人为降负载方式制造收益。

source 机制只在部分 rounds 触发时，报告 hit-rate、hit 上的收益和全请求收益。不能只发布命中子集。

### 11.3 与现有 HTTP 门衔接

固定快照中的 HX35 沿用 HX33 式多回答门：[S-hx35]

- HS1：32K 和 200K 各 12 个问题×2 次回答，按 A1/T1/T2/A2 交错；聚合 decode ms/token 的 T/A≤0.98。completion_tokens<32 的请求只从速度分母中排除。
- HS2：所有请求 HTTP 200、finish 为 stop/length、无错误；短答案仍计入服务状态。
- HS3：首个 cold 首有效输出的中位数 T≤1.02A+50 ms，后续请求 T≤1.02A+10 ms。
- 对 B 类数值候选，EQ1 使用 420 greedy 题，要求通过数 T≥A−8，且 `b−c≤1.64√(b+c)`；b 是 A 通过/T 失败数，c 是反方向数。EQ2 为 105 think 题，T≥A−3。

本文不替换已有 EQ 题集，也不把 HX35 的阈值扩大成所有微优化必须独立达到 2%/5%。QSA 等低风险逐位项可按 L 阶段的**累计类别缺口**整合，但仍要证明单项没有拖累；新增状态策略则应先单独证明其复杂度值得承担。

对 C32 等数值研究，局部数值合同与当前项目原有 E1 / 长上下文 / needle 等要求应先冻结；只通过 CPU oracle 或 short selftest 不足以进入 HTTP 部署门。

### 11.4 必须停止的情况

| 情况 | 结论 |
|---|---|
| 缺 trace gate / codebook / teacher anchor / 关键 identity | BLOCKED：补数据，不估计接受率 |
| GPU selector / target 状态 / greedy 输出不一致 | FAIL：先定位；不能降低正确性要求 |
| 重选命中很低，或者接受率损失抵消 draft 节省 | NO_BENEFIT：保留工具，默认关闭 |
| QSA 同 ordinal 完整 split 很少或收益池太小 | DEFERRED / NO_BENEFIT：不开发通用 gather |
| qpair kernel 更快但完整 spec 不快 | NO_BENEFIT：不能上线“局部胜利” |
| 资源/peak VRAM 超过现场可用预算 | BLOCKED：不挤占既有 park / capacity 能力 |
| C32 仅资源能装下，未完成数值映射 | DEFERRED：不能进入性能窗口 |
| baseline/HX35/资产发生变化 | 重新定标相关成本与接受率；不混用旧新结果 |

不预设所有方向都有收益。一个明确、可复现的 NO_BENEFIT 也完成了该探索任务。

---

## 12. 架构后续：保留扩展点，但现在不建大框架

### 12.1 本轮真正需要新增的抽象

只增加：

1. 候选 metadata 与一次使用票据；
2. 统一的 proposal source / actual commit trace；
3. 明确 numeric profile / assets / request 身份；
4. 与 alias 生命周期兼容的诊断拷贝入口。

这些都可以留在 `qwen4` 模块，不新建推理调度框架或跨模型通用 crate。`ExecutionPlan` 已分开 weight_layer / visit / state_slot，不需要为了“更底层”再造一套相同结构。

### 12.2 真正做树之前的条件

当前 `StateTxn` 是线性接受前缀；future tree 需要明确 parent、逻辑位置、物理 KV slot、GDN/conv/PLE 分支状态和 commit gather。attention ancestry mask 不能代替这些状态。

先实现官方五节点 oracle：root A 分到 B/C，D 跟随 B，E 跟随 C。分别与 `prefix+A+B+D` 和 `prefix+A+C+E` fresh replay 对齐；改变 B 不能影响 E。还要在拒绝后检查下一轮、换同形状不同 parents、eager/captured 路径。[S-solo-best]

在候选离线信息量、固定小 node budget 的净收益上界以及这些状态合同通过前，不实现 target tree。现有 correction、候选重选与未来 tree 不是一个提交里的不同开关。

### 12.3 浅 loop / one-pass 的真实前置条件

SoloSpec 对 Inkling 的浅 draft 会读取深 verifier 最后一轮循环写入的 KV **和 convolution state**，并使用专门训练的 adapter。两个独立 ExecutionPlan、各自独立 cache，并不自动复现这一语义。[S-solo-paper]

One-pass 还要求配套训练的 adapter/head，以及从同一已提交前缀出发的 verify、draft 独立 recurrent 工作 lane；只有接受的 verifier 路径能写回已提交状态。[S-solo-onepass]

未来应先定义：

| 字段 | 需要明确的含义 |
|---|---|
| physical_layer | 读哪套共享权重 |
| loop_index / visit | 当前第几次执行 |
| state_slot | 本次 target 写到哪一份状态 |
| prefix_state_source | draft 从深 verifier 哪个循环状态读取 |
| state_access | draft 只读的已提交状态与临时工作状态 |
| tap_contract | 训练时看到的是何处 hidden、哪条 residual stream |
| adapter/head manifest | 训练目标、词表、精度、block、配对权重身份 |

沿用“先 L 后 Q”的用户计划；本轮不训练 adapter，不恢复 G4，不下载新的大模型。官方模型/硬件上的结果只能支持研究价值，不能替代当前 Qwen4/4090 的性能证据。[S-limit]

---

## 13. 本次交付与证据边界

### 13.1 已完成

- 固定并核查引擎与台账最新审计快照。
- 深读 HTTP、事务、draft、selector、QSA、MoE、GDN、profiler 及相关测试入口。
- 对照历史台账剔除 MOE_GROUP、DRAFT_S8、AHEAD_VHC、GDN_C8/R16 等重复方向。
- 给出按文件/函数拆分的最小实现、显存预算、正确性条件、采集字段与真实 CLI 命令。
- 编写并运行独立 CPU 契约参考：**22 tests PASS，exit code 0**。负对照主动引入丢 anchor / 保留拒绝尾部，均被断言捕获。

CPU 参考使用固定 true stream 和独立顺序校验，验证抽象提交合同。它没有模拟真实 GDN CUDA rollback；尤其 `ToyTarget` 的状态 checksum 不能代替引擎实际状态测试。selector 使用 Python f64，也没有声称与 GPU fp32 的求和逐位一致。

### 13.2 仍需实际实现和实测

- 新开关、方法、QSA reader、C32 symbols 目前均只是设计。
- 没有真实 tail 重选接受率，没有 qpair 重叠采集结果，没有新 4090 性能结果。
- 本次未连接当前生产进程；运行时身份必须在执行前读取。
- 不报告候选“提升几倍”；每一条未来收益都必须通过本文规定的配对验收。

### 13.3 配套包

`Qwen4_4090_SoloSpec_CPU_Kit_20261214.zip` 包含：

- `README.md`：运行入口与限制；
- `carry_reference/`：CPU 参考、22 项测试及真实测试输出；
- `audit/`：事务、GPU、官方来源及 GDN 的专项核查记录；
- `source_manifest.json`：固定仓库/提交、已读文件及本地快照摘要；
- 本文 Markdown 的副本。

该包是后续开发的设计与验证参考，不是可替换现有引擎的补丁包。

---

## 来源与复核入口

下列仓库链接均锁定本次审计 SHA。结果文档中的性能数字归属于原台账实验，本次没有重新测量。

[S-engine]: https://github.com/lkyprogramer/inkling-4090-engine/commit/88984c84c25528bdfd07db185b579766779545eb
[S-lab]: https://github.com/lkyprogramer/CodexGame/commit/462b9d4d95e50273ff4dcd20c1c131f0635beb46
[S-ledger]: https://github.com/lkyprogramer/CodexGame/blob/462b9d4d95e50273ff4dcd20c1c131f0635beb46/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[S-limit]: https://github.com/lkyprogramer/CodexGame/blob/462b9d4d95e50273ff4dcd20c1c131f0635beb46/docs/Qwen4_4090_Limit_First_Plan_20261213.md
[S-agents]: https://github.com/lkyprogramer/CodexGame/blob/462b9d4d95e50273ff4dcd20c1c131f0635beb46/docs/inkling-4090-lab-v3.0/AGENTS.md
[S-w18]: https://github.com/lkyprogramer/CodexGame/blob/462b9d4d95e50273ff4dcd20c1c131f0635beb46/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w18/README.md
[S-w20]: https://github.com/lkyprogramer/CodexGame/blob/462b9d4d95e50273ff4dcd20c1c131f0635beb46/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w20/README.md
[S-hx35]: https://github.com/lkyprogramer/CodexGame/blob/462b9d4d95e50273ff4dcd20c1c131f0635beb46/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux35_gate.sh
[S-api]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/api/src/qwen4engine.rs
[S-session]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/model/src/qwen4/session.rs
[S-draft]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/model/src/qwen4/draft.rs
[S-draft-ref]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/model/src/qwen4/draft_ref.rs
[S-gpu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/gpu/src/lib.rs
[S-dspark-rs]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels/src/dspark.rs
[S-dspark-cu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels-src/cu/dspark.cu
[S-txn]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kvcache/src/lib.rs
[S-plan]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/model/src/qwen4/plan.rs
[S-config]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/model/src/qwen4/config.rs
[S-memory]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/model/src/qwen4/memory.rs
[S-qsa-rs]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels/src/qwen4.rs
[S-qsa-cu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels-src/cu/qwen4.cu
[S-gemv]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels-src/cu/gemv.cu
[S-ops]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels/src/ops.rs
[S-qwen-rs]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels/src/qwen.rs
[S-qwen-cu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels-src/cu/qwen.cu
[S-selftest]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/testing/src/selftest.rs
[S-cli]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/cli/src/main.rs
[S-build]: https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/kernels-src/build.rs
[S-solo-root]: https://github.com/NVlabs/SoloSpec/tree/8df81c4fbe374c7015f9e648edcc5218da423d43
[S-solo-rollout]: https://github.com/NVlabs/SoloSpec/blob/8df81c4fbe374c7015f9e648edcc5218da423d43/pytorch/solospec/rollout.py
[S-solo-train]: https://github.com/NVlabs/SoloSpec/blob/8df81c4fbe374c7015f9e648edcc5218da423d43/train/solospec_train/train.py
[S-solo-head]: https://github.com/NVlabs/SoloSpec/blob/8df81c4fbe374c7015f9e648edcc5218da423d43/pytorch/solospec/litetree_head.py
[S-solo-onepass]: https://github.com/NVlabs/SoloSpec/blob/8df81c4fbe374c7015f9e648edcc5218da423d43/serving/sglang_qwen38_onepass/README.md
[S-solo-best]: https://github.com/NVlabs/SoloSpec/blob/8df81c4fbe374c7015f9e648edcc5218da423d43/docs/BEST_PRACTICES.md
[S-solo-paper]: https://nvlabs.github.io/SoloSpec/downloads/SoloSpec.pdf
