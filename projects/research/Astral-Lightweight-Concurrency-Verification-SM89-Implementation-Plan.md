# Astral / inkling-4090-engine 轻量并发协议与 SM89 GPU 同步验证改造方案

> **交给实施 Agent：** 本文是独立设计及实施合同。按 FV00–FV06 逐任务 TDD、独立审阅和复验；推荐 `superpowers:subagent-driven-development` 或 `superpowers:executing-plans`，先冻结版本，再建立独立 worktree；每项独立提交，未通过验收不得合并。本文并未授权开始生产改造或停机。

- 日期：2026-12-24
- 目标：避免会话取消、共享前缀、状态迁移、GPU 计数器/同步和图复用中的低概率正确性问题；不是直接提高 tok/s。
- 架构：普通 Rust 不变量 oracle + 有界交错调度 + 真实协议 adapter 失败注入；可选离线 TLC；现有 SM89 fatbin/SASS gate + 定向对抗 GPU 验证。保留现有 StateTxn 合同、CI、生产调度和所有已验证模型质量门。
- 技术：Rust std / 当前 workspace、人工可读的事件序列 fixture、现有 Python unittest、nvcc/cuobjdump/compute-sanitizer（独立 GPU 或工具链审计窗口）、TLA+ TLC（可选离线 Java 工具）。不新增 runtime 依赖。
- 设计输入：[TokenSpeed RFC #5117](https://github.com/lightseekorg/tokenspeed/issues/5117)，[TokenSpeed #5039](https://github.com/lightseekorg/tokenspeed/pull/5039)，前一份 `JetBrains-Strata-Qwen4-Inkling-SM89-Exploration.md` §8.2 JB08。
- 当前状态：只读调研及计划，双方均未执行硬件复现；本文件中的候选类型、测试名、阈值和执行结果均为**拟议合同**，除明确注明台账已实测之外。

## 1. 是否值得做与风险边界

结论：**先做 FV00–FV03 的 CPU 验证，尤其是 H2D 失败退出。FV04/FV05 只在实际涉及新同步或并发协议时启用。** 不是把形式化验证栈整包加入引擎，也不把每个 CUDA kernel 变成 Lean 证明题。

RFC 12月24日提出，处于开放状态。作者的实践将控制面有限状态模型产生的反例转化为普通回归用例；[5039](https://github.com/lightseekorg/tokenspeed/pull/5039) 已合并，[5062](https://github.com/lightseekorg/tokenspeed/pull/5062)、[5063](https://github.com/lightseekorg/tokenspeed/pull/5063)、[5065](https://github.com/lightseekorg/tokenspeed/pull/5065)、[5070](https://github.com/lightseekorg/tokenspeed/pull/5070) 尚开放，分别围绕准入暂停、存储读写终止、迁移发布和 reader ownership。GPU [5082](https://github.com/lightseekorg/tokenspeed/pull/5082) 和 [5088](https://github.com/lightseekorg/tokenspeed/pull/5088) 是开放 draft；后者在 B300 的实机对抗实验发现 80/80 NaN、改后0/80，不能当作本地 4090 的复现。作者称 Lachesis/Lean 的模型未捕获实机触发的 bug，已提出将其保持可选，将模型反例以普通测试进入 CI。

本项目最有价值是**可重复的生命周期验证**。并发服务时如果一个长会话中插入两个短子代理，GPU 计算与 host parking/DMA/取消交错；单会话逐位一致、若干正常负载全过，并不覆盖错误返回和迟到的事件。反之，源码中可疑的同步模式并不证明已经存在生产故障。必须区分：模型反例、真实代码的确定性失败、静态 PTX 语义告警、实机复现、实际用户影响。

## 2. 与真实基线对照（先冻结再实施）

| 条目 | 固定身份/当前证据 |
|---|---|
| 引擎远端主线 | [ef90d89626d8](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)，2026-12-23，实际 v3.0.503 生产 binary |
| 台账 | [cad6f5be75ca](https://github.com/lkyprogramer/CodexGame/tree/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger) / 4090-report v3.0.505；505 仅 A100 循环实验归档，不改生产 |
| v503 | [上线回执](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md)；877/877 selftest（合并门），HTTP12/12，真实 Pi/Codex 14 步通过；113 个 ASTRAL 变量保持，idle1557MiB |
| C3a | [v500](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv3_deploy_20261223/README.md)；最大合计8个 verify rows，lazy draft/row map，已生产，不是单线程 FIFO；C3b>8已结案 |
| C2 | 已有 384 个交错请求逐位一致；4MiB 搬运实测比值1.0244，8MiB已失败。恢复300–440ms等属历史口径；v503 真实客户端曾有687ms恢复，未证实是 DMA 或排队哪方导致 |
| C1 | GPU 状态池5120MiB/2MiB页，固定 slot/checkpoint 与弹性行，主机停放和共享前缀；64GB RAM，PCIe Gen3 固定传输瓶颈 |
| GPU | RTX4090 SM89，24GB显存；`PDL_WAIT()`在 SM89 编译为空。B300 PDL/TMEM/mbarrier 测试不是本地直接需求 |

[07_tasks](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md)；[宿主 API 最新提交](https://github.com/lkyprogramer/inkling-4090-engine/commit/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)。Mac 当日上午 checkout 为 Dec19的45822e93、已确认落后82提交，不要用旧代码作当前实施基线。实施时动态查询 remote main 和 4090-report HEAD、实际 deployed binary/flags；若所指函数已改，重新审计并保留原版回执，不强行补已经解决的问题。

### 2.1 已有，应该保留并复用的测试

| 现有证据 | 真实覆盖 | 新增仅补什么 |
|---|---|---|
| [StateTxn 单测 L216–316](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kvcache/src/lib.rs#L216-L316) | 每个 k=1..7、j=0..k，snapshot/replay 与 sequential fold，故意吞 anchor 或 accept all 的负控；visibility/容量/环 | 保留；增加跨请求、迁移、拒绝后的所有权/发布检查，不能仅复制纯事务单测 |
| [copy version unit L3747–3761](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L3747-L3761) | 旧 CopyState 的完成/代际谓词 | 当前 pooled `Tier::Slot` + `Goes::Lane` + `Park::copies` + shared pin 的复合交错 |
| [调度/lookup/rows/tests](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L3687-L4191) | foreground share、victim顺序、停止/预算、提交 token、采样分布、merge rows、prefill boundary | 取消/异常/迁移与这些决策组合，不再次发明调度策略 |
| [router selftest L2061–2140](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/testing/src/selftest.rs#L2061-L2140) | 128/256专家、T=1/2/3/4/5/8、平局、与未融合参考逐位一致、计数器归零、多次复用 | 以交替 generation/poison/错位发布的 adversarial 用例覆盖跨CTA可见性和图重放，不重复跑同一正常输入就声称新证据 |
| [现有 host-only CI](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/.github/workflows/ci.yml) | cargo fmt/clippy/workspace tests/Python 脚本、SASS parser fixture | 新普通 Rust/Python test 自动随 CI；不加 GPU/TLC 依赖、不删已有门 |
| [ci/check_fatbin.sh](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/ci/check_fatbin.sh) | 特定 arch/symbol 的真实 disassembly opcode 存在性门；`sass_expectations.txt` 已有 SM89 项 | 只补实际 cross-CTA 合同、目标符号或报告。单 opcode regex 不是内存序证明 |

## 3. 工程总设计

### 3.1 任务分解与文件边界（提议）

| 工作包 | 主要文件，实施时复查 | 可独立测试的交付 |
|---|---|---|
| FV00 P0 版本/源合同 | 新 `docs/design/concurrency-verification.md`；只读 `qwen4engine.rs`、`session.rs`、`vmm.rs` | 函数→所有权/动作→不变量矩阵；确认现有 regression，没有生产变更 |
| FV01 P0 CPU oracle | 新 `crates/api/src/qwen4engine/protocol_model.rs`（`#[cfg(test)] mod protocol_model;`，或沿当前模块约定），无 CUDA 类型 | 3 actor/2可复用slot/1 prefix/2代际有限模型；BFS/反例、负控和 drain 测试 |
| FV02 P0 真实失败适配 | `qwen4engine.rs` 最小 test seam 与 cleanup helper；必要时 `session.rs` 的 stop 返回合同，禁止为了测试改整个引擎 | 失败注入捕获真实释放/解除 pin；若通过不改 runtime。仅真实失败才最小修复 |
| FV03 P0 CI oracle 集成 | FV01/02 测试与 fixtures；确实需要才改 `.github/workflows/ci.yml` | 必须沿现有 `cargo test --workspace` 自动覆盖；快、确定性、可重放 |
| FV04 P1 离线形式化 | `docs/design/specs/park_restore.tla` 与 `.cfg`（可选独立设计文件），简单生成 trace converter | 可验证安全不变量、异常负控反例，普通 Rust regression 对应 |
| FV05 P1 SM89 同步审计 | `crates/testing/src/selftest.rs`、现有 `ci/check_fatbin.sh`、`ci/test_check_fatbin.py`；必要时独立工具 `ci/audit_router_handoff.py` | 同一构建 SASS报告；对抗 GPU 用例；不改算法，发现真错另修 |
| FV06 P0 联合回归/归档 | 台账新独立 receipt（未经授权不得写旧账），原有 client/G2 脚本 | 验收门、无泄漏、明确 proof 状态、通过后单 PR 或按子系统拆分 |

**接口责任**：FV01 的 oracle 不是 production state machine；FV02 用实际 Rust 调用边界将观测事件投影到 oracle；FV04 可以只用 FV01 的已确定动作，不向 Rust runtime 加 Java/Lean；FV05 独立，不能依赖控制面模型的通过来宣称 CUDA memory model 正确。FV06 仅在修改相关代码后跑对应已授权 GPU 窗口，无运行权限时报告 BLOCKED/HOLD，不冒充通过。

### 3.2 强制全局约束

- 禁止修改生产配置、模型权重、默认采样、精度、C3总行数≤8、现有 PLE/FP8/kv layout；不关闭并发作为规避 bug 的长期方案，不开启 PDL/TMEM。
- 纯测试层新增不需要 runtime flag；如果真实错需修复，尽量修正生命周期，不能将 unsafe 旧分支留给用户不知情切换。日志/诊断可设 `ASTRAL_EXP_FV_TRACE=0|1` 提议默认0（只有实施后才存在），生产不得运行高开销 oracle/poison。回退先停止新admission、等既有 GPU/host工作完成，基于已知健康二进制与身份重新初始化；损坏上下文不得直接复用。
- 仅用公开/合成 token id/长度/随机种子，模型状态可用整数 hash。不得读取生产 retain request/reply、私有 draft训练数据或上传机密。测试设备及事实依据不混淆。
- 所有测试失败必须区分安全不变量失败/死锁/资源耗尽/预期拒绝/驱动错误。同步失败不能当作 DMA 安全已完成；若设备不可继续，明确 fail closed/quarantine/重启，由维护者管理；不承诺异常资源立即回收。
- 代码和模型之间必须有映射表、真实回归；抽象模型仅证明给定边界和假设内，不是全引擎无 bug 证明。

### 3.3 Review focus （五种最容易漏的组合）

1. H2D 已提交部分块，取消、`stop` 返回 Err，仍可能有源 host 内存引用；不得向其他请求释放或降低 pin 使它可逐出。FV02。
2. 两个共享前缀 reader，一个取消一个正在 Coming；两个 callback 迟到/重复，pin 必须对应同代际实际持有者。FV01/FV02。
3. 会话 A 停放后运行到新版本，旧 D2H 才完成；B 复用同逻辑 slot；旧完成不得覆盖新状态、释放新槽或参与 C3。FV01。
4. `commit` 部分接受，stop/length/取消与 emit/publish 发生在相邻边界；未完整到达或 spec-open 的状态不得转给下一请求。FV01/FV03。
5. Router counter 误归零、上一轮残留 logits/并列专家，CUDA Graph 循环重放及 stream依赖；必须按真实合法流顺序测试，不把无契约的多流共享 scratch 作为合法行为。FV05。

## 4. FV00：源码级行为合同与初始风险证据（CPU/只读优先）

### 4.1 现有生命周期

[Place/Coming/From L1623–1650](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L1623-L1650) 声明 `Here`, `Aside`, `Leaving`, `Host`, `Coming`；`From::Own(HostParked)` 或 `From::Shared(Vec<u32>)`。backend 是单一执行协调者，DMA 异步；不要假定三条 OS thread 都能任意直接修改同一 Rust struct。抽象动作须贴合实际可见边界。`move_along` 驱动复制，完成才调用 `arrive` [L2466–2507](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2466-L2507)。`slot_arrived` [L4646–4662](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L4646-L4662) 恢复 pos/txn/PLE history/checkpoint/generation，完成后 Aside 才可运行。`release_copied` 使用 unmap_idle，调用者负责已经完成；`release_state` 独立同步再 unmap。不能提前按层到达就运行。

`Park::pump_out`/`stop_out`/`sweep` [L437–487](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L437-L487) 区分 parked lane 与正在运行的 request。`Park::reap` [L387–407](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L387-L407) 的 event query/synchronize Err 路径故意保留内存（leak/quarantine），避免可能在飞时回收。VMM [PagedRange::unmap](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/gpu/src/vmm.rs#L331-L375) 等 context 完成，失败不返还相关 page，Drop 对失败保留地址和块。

### 4.2 明确优先审计的错误分支

在 [end_turns L2016–2053](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2016-L2053)：Place::Coming 拆出 `mv`，调用 `mv.stop(&ht.back)`，Err 仅记录；随后 `came_from`，释放 own host extents 或 decrement shared prefix pin；并调用 `release_state`。而 [HostMove::stop L2199–2206](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L2199-L2206) 仅清未提交列表，`st.synchronize()?` 成功才将 `queued=false`；[HostParked::release L2103–2111](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L2103-L2111) 的契约前提是所有出入 DMA 完毕，自身只归还 extents，不同步；[came_from L2073–2082](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2073-L2082) 用 token key 找 entry，`pins.saturating_sub(1)`，不等于证明没重复解除 pin。

这说明有一个**sw-level 需要验证的 release contract**，但尚无实机证据表明错误返回时 driver 仍会读取这些页；不能宣称 GPU 一定提前释放，因为 `Session::release_state` [L4455–4474](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L4455-L4474) 还有独立 context 同步。注意顺序：当前 host release 在独立 device sync 之前，后者不自动证明前者此前安全。Leaving 路 `Park::stop_out` 用 `?`，成功才归还 host extents，和 Coming 不同；不要把两条都判 bug。`HostMove::pump` 在某个 copy 提交失败时仍可能已有前面若干 copy，在记录 event 失败时亦不能默认没在飞。应覆盖这些失败类型，而不是只 mock `stop`。

- [ ] 冻结远端 HEAD、生产 identity、实际 `ASTRAL_Q4_ROUTER_FUSE`、CI 配置、tools 版本；在干净承载目录建立实验 worktree。不修改旧检出。
- [ ] 逐函数填写 `source_event_map.tsv`：方法/动作、前后 owner/source/dest、是否允许失败、同步范围、错误后资源处理、对应 test 名。检查 `Park::reap/stop_out/sweep/go_out/move_along/arrive/end_turns/came_from`、`slot_arrived/release/copy`、`StateTxn` 和 `HostStore` free/alloc、graph/swap/drop。新路径逐个确认，不假定树中存在同名文件。
- [ ] 在 baseline 上执行 host-only `cargo test -p astral-api`、`cargo test -p astral-kvcache`、现有 CI；保存运行时间、commit/工具和失败（若无构建环境，明确 blocked，不宣称通过）。
- [ ] 确定健康 drain、error drain、quarantine、fallback 三类语义。无依据支持恢复的 synchronization error 采用 fail closed，而非乐观释放；遇到无法继续的 CUDA context，应停止该 backend 新 admission 并隔离资源，保留已完成其他请求语义。
- [ ] 提交纯设计文档及基线回执，审阅后进入 FV01/FV02。

## 5. FV01：纯 Rust 有界交错状态模型与独立 oracle

### 5.1 模型边界和数据结构设计（无真实 CUDA）

只记抽象所有权和状态，不存 200K token 数组、权重或真实 KV。主会话 `A`、短子代理 `B`、`C`；2个可复用 device slot（在容量不够时 `Waiting` 是正常行为）、1个可共享 host prefix、2或3份抽象 host extent；每个槽最多2个 generation，每次迁移1–2个抽象块；最多各发起两轮，模拟 draft 数0..2、接受0..k；一个 D2H lane、一个 H2D lane（按真实实现允许条件，不是无界 worker）；GPU计算抽象成原子提交 boundary 与可挂起的 copy；使用 8 行总预算的生产规则，同时建模有限规模（4行也可作为更强压力）；`seq_version`、`slot_generation`、`copy_id` 不混用。只用 enumerated finite IDs，避免时间戳、指针/日志随机性造成状态爆炸。允许迟到或重复 callback 作为故障注入测试，而非声称正常 CUDA event API 会任意重复。

提议接口（可按现有 crate 组织适当重命名，但不得把 oracle 与被测调度器共享同一算法）：

```rust
// test-only; signatures are design, not existing implementation
struct Bounds { requests: u8, slots: u8, max_generations: u8, chunks_per_copy: u8, row_budget: u8 }
struct Pri { /* deterministic request/class and logical event sequence */ }
struct ModelState { /* immutable canonical state, Eq + Hash */ }
enum Action { /* admitted program actions in the table below */ }
struct Violation { rule: &'static str, detail: String }
fn initial(bounds: Bounds) -> ModelState;
fn enabled(s: &ModelState) -> Vec<Action>;
fn apply(s: &ModelState, a: &Action) -> Result<ModelState, Violation>;
fn check(s: &ModelState) -> Result<(), Violation>;
fn explore(bounds: Bounds, limits: Limits) -> ExploreReport;
fn replay(initial: ModelState, steps: &[Action]) -> Result<ModelState, ReplayError>;
```

实际 `ModelState` 字段责任：`requests: [RequestMeta; N]` （place/step/committed/published/seed/version/cancelled），`slots`（owner, generation, alloc/mapped, ready, pending reader/writer handles），`host_extents`（owner/key/epoch、引用/retired/quarantined、content hash），`prefix_entries`（key + generation + expected prefix hash，pins 抽象生产计数），`copies`（id, direction, source/dest identity, queued/landed/published per chunk, stop result, completion certainty），`pending/retired/quarantine` 集合，`emitted_total`/最后提交的符号 token digest。内部引用必须使用稳定 key，而不是用 vector index 或同 tokens 代表任意 generation。状态可哈希、序列可保存为 JSON/文本，依赖现有 serde_json 或简单稳定格式，不额外引入 property-test 框架。

### 5.2 状态/动作、生产映射

| 动作/控制边界 | 前置约束 | 原子后果与模型观测 | 生产映射 |
|---|---|---|---|
| Admit / Reserve | 槽可用且没有在途引用；预算满足，否则 wait/reject | 获得 owner/generation，标记不 ready | fresh_state / make_rows |
| OpenSpec / VerifyRows | 已 ready、当前版本、未 cancel、无前一个开放事务 | 绑定 anchor、spec tentative rows；total rows≤budget | StateTxn.begin、C3 proposal/verify |
| Accept / Reject / Stop | 有 open transaction；只读自己的 tentative | commit anchor+accepted，rejected 不可见；state hash与逐token一致；不把 bonus 当已消耗状态 | StateTxn.commit/rollback、emit_round/finish |
| ParkD2H / QueueChunk | 事务已关闭、GPU消费边界满足、有 host extent | `submitted` +真实命令；source/dest 取得迁移引用，尚不 release | write_ahead/go_out/HostMove.pump |
| CompleteChunk | 唯一 copy id及generation匹配；故障负控可重复或迟到 | landed bitmap 更新一次，未齐不能 publish | Event query/flush |
| PublishPark / Sweep | 所有已提交拷贝确认完成，原槽版本仍一致 | Host ready 或丢 stale copy，完成后才 release_copied | pump_out/sweep/release_copied |
| BeginRestoreOwn / Shared | host snapshot身份/版本合法；pin和新 slot reservation与 claim 一致 | Coming，增加 reader/token+epoch，不能参与 batch | begin/From::Own/Shared |
| RestoreArrive | 所有 chunk及checkpoint准备齐，source identity仍然匹配、未取消 | ready Aside、更新 txn boundary，reader release 只能一次 | move_along → arrive → slot_arrived → came_from |
| Cancel / StopOk | 调用后无新提交；确证 queued work end | 释放 reader/pin/slot/host extents 或归队，回应一次 | end_turns、stop_out、release_state |
| StopErr / EventErr / QueueErr | 允许先提交部分 copy 或 event记录失败 | 未知完成者保留 source/dest 所有权或隔离；不给 allocator admission credit，不继续执行该状态；终止/回退按合同 | FV02 真实错误处理 |
| Retire/Reap | no references 或已证明安全完成 | 归还一次、增加健康 free；device graph生命周期完成 | Park::reap、HostStore free、PagedRange unmap |
| Drain | 不再接请求且所有健康在途最终完成，公平选择 | 活跃请求/在飞迁移/reader及临时 page清空；缓存与长期预留仍可留 | backend正常收尾 |

**重要：** `Here` 一个 backend 当前 session 只是所有权位置，不是禁止 C3 多会话合批；合批应由实际 eligible slots 组成、不能同时运行 `Coming/Leaving` 或含 open事务冲突的 tuple。《共享 pin》在实现中按 token key lookup，模型中加 generation，仅用于验证 key 被删重建的可能性；不能直接断言真实实现允许 ABA，若结构保证在有 pin 时 entry 不重建，则禁用该正常转换、只作人为违反合同的负控。

### 5.3 不变量（独立重新数，不读 scheduler 的“宣称已正确”状态）

| ID | 可执行断言 |
|---|---|
| I1 独占 | 每个物理/逻辑可复用位置最多一 owner/generation；free 与 live/retired/quarantined 互斥（允许独立引用同不可变 prefix，而非多个 mutable owner） |
| I2 安全返还 | 任一未确认完成的 GPU/CPU copy 对 source 与 destination 都有引用；inflight >0 就禁止 free/unmap/recycle；query/stop error 不能视为 Complete；quarantine 计入 unavailable，不增加 free|
| I3 pin 对账 | 每个 prefix generation pins 等于持有有效 reader claim 且尚未退休/确认解除的数量；异常隔离持有者也计入；不能负数或隐藏重复退 pin；重复/晚事件不修改其他 generation |
| I4 发布顺序 | `published_chunks ⊆ landed_chunks ⊆ submitted_chunks`；整份 checkpoint和相关状态的 readiness 为 all-required complete；obsolete generation cannot publish；只读 prefix 在发布前不可被选择 |
| I5 运行资格 | scheduler 选中的每一 row 的 session 属本轮当前 generation，状态 ready、未 cancel、完整合法；Coming/Leaving不可参加，未关闭上一轮 txn 不得另启/交换；合计≤8，独立 state/row-map 不串组 |
| I6 语义真值 | committed sequence hash 与每个 session 的独立顺序参考一致（anchor+accepted，bonus仍待消耗）；拒绝 row/末尾 speculative stats不可向后续请求泄露；恢复身份包含会话、位置、prefix版本、模型/layout |
| I7 额度 | total granules == available + assigned + retired-not-free + quarantined（不重复数 alias）；per-class预算不虚增；成功或失败每个 extent 一次归还或明确隔离；模型保守近似枚举边界，而非 GPU allocator 字节数 |
| I8 单次完成 | 同一 request id 的最终 success/error/cancel response 最多一次；关闭后不能 emit 新 token 或提交旧 state；双重 completion 不得重复释放/再次回复 |
| I9 健康进展 | 在 no new requests 且所有健康在途事件最终到达、队列公平的假设下，可 drain 到无活跃请求、无在飞、无 retired reader；保留共享 prefix cache、预留 arena 合法，quarantine 另计。无公平保证不宣称所有请求必然完成 |

`check` 应通过重扫描 owner/ref claims 计算独立计数，与模拟的原始计数对比。避免 I3、I7 直接调用被测函数返回相同数值的循环证明。每一步都检查，不仅完成时；action 被禁止是正常拒绝，`apply` 拒绝不得隐含改变 state。

### 5.4 可达性、边界与统计（建议分层）

- 小门：`3 requests, 2 slots, 1 prefix, 2 chunk, generation<=2, depth<=18`；BFS + canonical HashSet，action排序固定；存 predecessor/report 最短反例；状态数建议上限100,000（按机器实测调小/分区），超过预算明确 `INCOMPLETE(state_cap|depth_cap|timeout)`，绝不输出“已证明全部安全”。完成整个有限 state graph 才 `EXHAUSTED_BOUNDED`；depth cap 只代表已检查深度。
- 快速 CI：精选的 deterministic scenarios + 小模型全穷举（例如单 request/单 slot 与双 reader），目标当前 host CI 新增≤5s；扩大到3 actor 分区可仅在本地 `#[ignore]` 聚焦运行，目标≤60s/每分区。报告 visited, transitions, max depth, action coverage、invariant coverage、终止原因、seed/limits。不能用忽略失败逃避 CI。
- 不做无证据的 partial order reduction；只有已证明两个 action 对同一状态无依赖、无共享计数/allocator/entry 的交换可等价时才压缩。先朴素小模型。fair drain 用 reachability 或受控完成序列；bounded safety 与 liveness 分开。
- 负控 mutation 至少6个：`EarlyRelease`（未完成即回收），`DuplicateUnpin`，`StalePublish`，`PartialArrive`，`WrongRowOwner`，`CommitRejected`；新增 `LeakHealthy`（健康 drain后遗留），`DoubleTerminal`，`IgnoreStopError`。每个负控必须由具体 invariant 检出、输出可 replay 的反例，避免“checker 永远返回错误”用合法 trace PASS 排除。

### 5.5 最小反例集（预先冻结）

| Fixture | 事件链（实际映射由 FV00 复核） | 期望 |
|---|---|---|
| F01 | A park version1 → D2H partially submitted → A 转新version2 → old event late | 不发布v1到v2；旧内存安全 retire，不错误回收新槽 |
| F02 | B、C claim 同 prefix g1 → B H2D partial → B cancel/StopOk → C仍 Coming → C完成 | pin 2→1→0；B终止一次；C恢复正确 hash |
| F03 | B claim shared g1 → submit first → stop Err → 压力 eviction C → 尝试复用源 extent | 旧 source 不得进入 free，pin不变或被等价 quarantine claim 持有；新请求安全等待/拒绝 |
| F04 | B own host restore → copy submit error（已有1块）/event record error → cancel → allocator request | host/dest ownership 不丢失；确认完成才 release 或隔离；不发半状态 |
| F05 | C进入 Coming 两片，只有一片 landed → scheduler merge A+B+C | C不得入行；全部完成/身份校验后才可入；8总row恒满足 |
| F06 | A spec k2 accept1 + 读取下一 anchor → cancel 或 stop token → park/restore → 下一轮 | 只保留已对外确认的边界及合法缓存，oracle 按实现 anchor contract 验算，不混 bonus/consume |
| F07 | A host copy event id旧 → slot被确认 release并给B → 模拟重复旧callback | 不能二次完成或解除B的引用；实际 event完成后的合法 release 已测试 |
| F08 | 先挤出 cold prefix，再同 token key 加新 generation；注入迟到 reader clear | 不摸新 entry；正常路径若在有 pin 时不能挤出，则拒绝该 action |
| F09 | OOM/admission拒绝在分配了一部分之后 | 无幽灵页；healthy drain 后 ledger回到 baseline（允许 persistent cache） |
| F10 | A+B+C正常不同顺序、全部 copy 完成、不接新请求 | exact state digest、pin/retired/inflight清零、请求终止唯一、无伪死锁 |

- [ ] 在 isolated test 模块先写 F01–F10 断言及负控 fixture，运行并验证故障变体红、合法变体绿。
- [ ] 实现 `initial/enabled/apply/check/explore/replay`，驱动无 GPU；对每个 action 的 source mapping 和不变量编号做注释。
- [ ] 运行 `cargo test -p astral-api protocol_model -- --nocapture`（实际 module 名以实现为准），快门全绿、负控报告预期规则；运行扩展模型 `cargo test -p astral-api protocol_model::explore_three_sessions -- --ignored --nocapture`，保存真统计、限制、反例。若超限，不标通过完整覆盖；尝试减少独立 irrelevant branches，而非抑制异常路径。
- [ ] 将最短可复现轨迹保存 `fixtures/concurrency/<rule>_<name>.json`（位于测试目录或 inline、小而可审），使用 `replay` 验证同一 trace。oracle 本身变更需独立 reviewer。
- [ ] 单独提交 FV01（test-only），无生产行为差异。

## 6. FV02：真实取消/同步失败注入及最小修复流程

### 6.1 为什么必须对真实代码做 seam

只写模型里“停止失败则隔离”并不能证明真实 `end_turns` 会这么做。目标是在不创建真实 GPU/故意损坏生产驱动的情况下，对实际 cleanup 决策、操作顺序和资源所有权的 Rust 代码做可重复注入。优先提取一个小型 `fn` 或 generic test adapter 将原有 cleanup 分支收敛为可测的 decision/transaction；避免另写与正确路径毫无关系的 mock。执行前冻结真实 API 与 Cargo features。HostMove stop/flush 等仍调用原生产实现，测试 adapter 只提供可控错误返回与观测事件；不要用虚构 driver 状态替代实际 driver 契约。

提议抽象：

```rust
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Completion { ProvenComplete, Uncertain }
// 设计提议：需要接入当前实际所有权类型，不能直接以该签名合并
fn classify_stop(result: Result<(), CopyStopError>) -> Completion;
// 已有同步完成才可 clean; uncertain 保有所有权，独立隔离
// retire record 保留 from/slot/checkpoint/move/stream identity 或能证明等价的所有引用
```

这里 `ProvenComplete` 对应正常 `HostMove::stop` 成功，或当前 driver/backend 明确证明相关 copy 完成（注意 event scope 与 context scope）；`Uncertain` 是 Err/异常/记录失败。不是 `Ok(false)`==失败：pending 正常保留；不能将 error recovery 当作成功的 fallback。在 mock 中通过 event log 记录 `stop_begin,sync_ok|sync_err,unpin,release_host,release_state,publish,terminal,quarantine`，oracle 对事件顺序和所有权检查；对实际 production path 相同决策函数运行注入，不在模型自证。

### 6.2 失败注入矩阵（FV01 的真实对应）

| Test（建议名字） | 注入条件 | 必须断言 | 负控 |
|---|---|---|---|
| `coming_stop_ok_releases_own_once` | 有在飞/已完成两种 stop成功 | `sync_ok`先于 host free 与可重用，release次数=1，slot release成功才进 spare | 删除 wait/重复 release，被 oracle抓 |
| `coming_stop_error_retains_own_host` | 已提交部分H2D，stop Err | 不 `HostParked::release`，保留 source、dest及相关依赖或隔离，不能用于其他请求 | 当前若对实际 seam 能观察 `release_host` 即红；只抽象红不称真实bug |
| `coming_stop_error_retains_shared_pin` | A/C仍 reader，B停止 Err | `came_from`不解除 B 的 reader/等价 guard保留；LRU pressure 不逐出，另一个 reader正常完成；错误 response一次 | unpin on Err、saturating减掩盖重复，均应失败 |
| `coming_queue_error_after_first_copy` | 第2块提交失败；第1块在飞 | stop并确认或 quarantine，源/目标都安全；不把第一块当未提交 | drop state immediately |
| `coming_event_record_error` | enqueue 后 record Err | 没有 event 不等于没执行；不得 publish或归还源缓存，生命周期保留 | event absent==done |
| `leaving_stop_error_no_host_reuse` | D2H stop Err | 确认现 `Park::stop_out` 与 device释放各自保护；若原通过就保留 | 提前 host free负控 |
| `arrive_only_after_all_parts_and_current_generation` | 部分落地、旧 id / duplicate event | 不到齐无法安排 `Aside/Here`，迟到不修改其他状态 | 提早 arrive |
| `retire_error_denies_admission_credit` | `query/synchronize/unmap` Err | `Park::reap/VMM` 的现有 fail-safe 不被新改动破坏，不返还 credit；健康 drain与异常隔离不同 | 把 Err视为 free |

异常测试期望不得依赖日志字符串或真正 sleep；用 fake event/source/dest/retention object 带独立 `alloc/free/pin_count`，确切 assert 所有权留存；若 `Result` 错误代表 context lost 等致命情形，应返回 poison/fail closed 并停止发新 GPU work，而非放任同一 backend 继续服务；沿现有 error handling 接口设计。**不是要求在生产注入非法 DMA。**

### 6.3 何时才改代码，如何保护异常所有权

若确认实际 `end_turns` 通过 integration seam 违反 I2/I3 且无 driver/调用路径保护，允许建议以下最小修复（实际实施需要单独批准）：

1. 在 `Place::Coming` teardown 中明确把 `HostMove::stop` 成功与失败分成两支，失败不能继续走同一条 `came_from`/own-host release。保存足以保证源、目标和所有 in-flight DMA lifetime 的 owner（含含有 maps/snapshot 的引用）。若无法可靠判断后续完成，仿照现有 `Park::reap` 保持隔离而非无保护 drop；不得仅 `mem::forget` 一部分导致关联 `HostStore`/pool/context 被销毁后仍访问。release_state 的独立 context 同步只在已经证明相关引用安全时使用；失败仍不可 re-admit。
2. `From::Shared(tokens)` 的 pin 不应下降至可逐出，直到已知 reader retiring；优先使用唯一 claim id+generation 或按已有 key 保留有效 owner。若现结构在有 pin 时保证 entry不替换，保留该结构，不强制重构为复杂 refcount。检出重复解除 pin 时添加 checked contract/test（不以 production 热路径全量扫描为代价）。
3. 在 fatal context 情况，明确停止该 backend 新 admission、报告 error/要求健康重启，保护其他会话不读取不确定状态；不得试图用旧 cache 恢复被破坏状态。只有 context 同步证明所有 DMA 完成后，才在正确顺序退资源；有重试机制时单次 terminal semantics 仍严格保证。
4. 不将异常资源隔离当作正常“零泄漏”指标；统计 quarantined bytes/claims（仅聚合），设定健康路径 release 必须清空，异常路径不能继续增长到 OOM，管理层正常结束 backend 并通过现有部署恢复流程释放。无证据表明可恢复的 CUDA错误要先重新初始化，而非无限 retry。

若真实 seam 测试证明现有保护已足够，则只提交 regression 与解释，不动 production。若新代码需要大量 redesign、扩大到所有 cuda objects 或改变 graph reuse，结束 FV02 独立评审，另立设计合同，避免扩大改造。

- [ ] 写/运行上表测试，先对未修真实 seam 取红/绿；保存 counterexample，指向源码和 owner 变化。
- [ ] reviewer 核对红确实来自真实 cleanup 决策，不是 mock 自带缺陷，也不是 fail-open 测试口径；只有红时进入最小修复。
- [ ] 实现最小分支，保持 success 路零额外同步、无新增热路径 allocation；error 路严格 fail closed。
- [ ] 重跑原红测试、合法退场、现有 StateTxn/host parking/merge tests；reintroduce mutation 必须再次红（仅 test 再现，不改生产）。检查 healthy/uncertain drain，预算/回收计数与 event ordering。
- [ ] `cargo fmt --all --check`，`cargo test -p astral-api`，`cargo test -p astral-kvcache`，workspace 与原 clippy gate；独立 MR/PR 审阅；明确是否真实 bug、还是仅通过的合同测试。

## 7. FV03：把反例变成日常 CI，不提高维护负担

[CI 现有流程](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/.github/workflows/ci.yml) 已运行 `cargo test --workspace` 和 Python unittest。新普通 tests 自动覆盖即可，不新建必需 Job。扩展模型测试通过 `#[ignore]` 显式命令、pre-release 或变更合同时执行，禁止把必须的精选 regression 标 ignore。

参考 #5039 的独立截面 recount，针对 API 层做 test-only `snapshot_for_oracle(&test_adapter)`：可比较 `run/Place/slots/pins/versions/copies/retiring` 的统计，不暴露生产私有 token/权重；若没有容易获取的内部状态，通过与已有 test seam 的 event log 推导，不增加生产 getter/API。检查每个 action 与正常 drain、部分失败 drain、复用同 slot；正常全运行后 assert 临时 owner/reader/inflight 为0，不能要求模型驻留/保留前缀/VMM预留的所有 GPU 内存都=0。

验收指令（从固定 worktree 根，生产服务仍在其他机器/进程，不启动任何 GPU）：

```bash
cargo fmt --all --check
cargo clippy --workspace --all-targets -- -D clippy::chunks_exact_to_as_chunks -D clippy::manual_is_multiple_of -D clippy::manual_div_ceil -D clippy::manual_slice_size_calculation -D clippy::manual_contains
cargo test --workspace
python3 -B -m unittest discover -s ci -p 'test_*.py'
python3 -B -m unittest discover -s bench/llamacpp_compare -p 'test_*.py'
python3 -B -m unittest discover -s bench/serving -p 'test_*.py'
```

以现有 toolchain/依赖为准。host 无 nvcc 时 workspace 仍可编译无 kernels；Python benchmark fixture 所需 numpy 按现有 CI 安装，不添加新依赖。记录 baseline/candidate wall time 三次，新增 test 的 CI 预算5s目标；若超门，将较大状态空间移到可选离线分区，不删关键回归。CI 不做同步 TLC、Lean、GPU、C++外部依赖；每条 regression 保留注释反例来源（实际 trace 或模型）。

- [ ] 在已有 test 集成新 fixture，验证在不提供 CUDA/GPU/Java 的 runner 上可自动执行；用故意 early free 等变体确认 FAIL。
- [ ] 比较 host baseline/candidate 执行时长、失败数量、tests列表；不取消现有格式/clippy/数值 gate。
- [ ] 录入每次协议相关 PR review checklist：修改了哪项 owner/ref/publish/timing contract；哪条 deterministic fixture；是否有真实反例；正常/异常 drain 分别结果；是否触发 GPU 审计。
- [ ] 单独合入 test-only PR，或者与已经证明的最小 FV02 修复一起，但清楚表明生产 diff。未授权不自动推送合并。

## 8. FV04：可选离线 TLA+/TLC，验证新协议而非重复现有测试

### 8.1 触发与边界

只有新增/改动共享前缀 owner、异步迁移/eviction/取消、JV08/JB10 弹性借贷、滚动 KVQ page publish、多个 reader 互斥或 compaction 等会改变状态协议的 PR，或者 FV01 发现复杂多个 action 才触发的反例难以理解，才做 TLC。纯数值、chat模板、普通算子均不需要。没有架构变更时不用强制先证明现生产，已有 Rust tests 先完成。可以在 CPU 工作站/云端执行，不占4090；不安装 Java 到生产服务器、不向 CI 引入 Lean/Java。使用当前官方 TLA+ 工具，锁工具版本与 SHA256，备档离线运行命令。参考 [TLA+ Toolbox/TLC 官方项目](https://github.com/tlaplus/tlaplus)、[TLC 工具说明](https://lamport.azurewebsites.net/tla/tools.html)；后续实施核查实际工具版本与 CLI。

### 8.2 最小 spec 骨架和检查合同

建议文件 `docs/design/specs/park_restore.tla` / `park_restore.cfg`，模型变量与 FV01 共用**规范语义**而非导出代码。固定有限集合：`Sessions={A,B,C}`, `Slots={s0,s1}`, `PrefixKeys={p0}`, `Generations={0,1}`, 每copy最多2chunks；动作顺序与 FV00 mapping 一致。不要让 PlusCal 用不可中断的 atomic action 把真实 `submit→complete→publish` 合并，否则将漏掉正要检测的竞态。`TypeOK` 必须约束所有 id、owner、mapping，错误分支只按实际 API 能发生的点展开，正常 `Next` 不含人为的破坏性 mutation。

```tla
---- MODULE ParkRestore ----
EXTENDS Naturals, FiniteSets, Sequences
CONSTANTS Sessions, Slots, PrefixKeys, Generations, RowBudget
VARIABLES req, slot, prefix, copy, retired, terminal
vars == <<req,slot,prefix,copy,retired,terminal>>
\* Below are interfaces; implement finite Init and concrete actions from FV00.
\* Init, Admit, BeginCopy, CompleteChunk, Publish, Cancel, StopError, Reap,
\* MergeRound, Commit, Drain are definitions to write and test, not verified code.
\* Safety == TypeOK /\ NoEarlyFree /\ PinBalance /\ PublishAfterLanded
\*           /\ CurrentGenerationOnly /\ AtMostRows /\ AtMostOneTerminal
\* Spec == Init /\ [][Next]_vars
====
```

上面只是接口骨架，不是可运行 spec，不能宣布 TLC 已经通过。至少实现 `Init/Next/TypeOK/NoEarlyFree/PinBalance/PublishAfterLanded/CurrentGenerationOnly/AtMostRows/AtMostOneTerminal`，与 I1–I8 映射；I6 用每会话 token digest/sequence 的有限 toy oracle，I9 独立 liveness spec（诸如 `NoNewAdmissions /\ WF_vars(CompleteHealthy) /\ WF_vars(DrainableRequest)` 等需按实际 enabled 条件审阅）。对正常终端允许 stuttering；不能通过把死锁检查全关掩盖非法状态。如 spec 的 healthy terminal 没有可动 action，以显式合法终端 stutter 或单独终端 predicate 区分预期终止/意外无进展。不要把公平性覆盖异常 quarantine，后者需要 supervisor restart/abort 接口，不能要求设备永远恢复。

建两个配置：`park_restore_safe.cfg` 正常；`park_restore_mutant.cfg` 打开 `EarlyReleaseOnStopErr`、`DuplicateUnpin` 或 `ReadyBeforeAll` 等单一变异，预期 invariant violation。其他负控单独跑；不得把多个故意错误叠在正常模型。状态空间 caps 与 FV01 独立，先2actor再3actor。保存 TLC 版本、配置、命令、heap/worker、distinct states/diameter、deadlock/liveness结果、完整反例 trace、hash；内存或时间超限标 `INCOMPLETE`，不是 PASS。建议典型机器单次 5–15 min；若太大先缩独立变量/已证明同构的状态，禁止自行添加不真实的 symmetry/约束避开错误。

示例命令（需先按官方发布校验所用 jar 和Java版本；不在生产CI运行）：

```bash
java -cp /path/to/pinned/tla2tools.jar tlc2.TLC \
  -workers 2 -config docs/design/specs/park_restore_safe.cfg \
  docs/design/specs/park_restore.tla
```

- [ ] 将 FV00 action 表映射到 TLA+ 各 transition，review 检查 fake action 可达性（单 backend 的 actor 是事件来源，不是三个任意线程写同一 Rust struct）。
- [ ] 用 FV01 F01–F10 作可达 trace，验证正常分支模型不会因过强约束吞掉这些路径；用 mutation 证明 TLC 能找到对应规则的反例。
- [ ] 执行 normal/single-mutant TLC。仅在有限状态空间正常耗尽且 invariant 全通过时写 `PASS / bounds ...`；不外推到任意 session/任意 kernel。
- [ ] 把最短反例转换为普通 Rust `Action` fixtures（映射主机实际函数、必要 guard及动作顺序，不能盲抄 TLC 的数学步骤当实机序列）；FV02 seam/集成测试是修复证据，不只改 .tla 证明自己正确。
- [ ] 将 `.tla/.cfg` 与 receipt 单独归档，普通 CI 不运行 TLC；未来仅相关协议变动触发重跑。

## 9. FV05：SM89 GPU kernel 真实同步审计与对抗用例

### 9.1 唯一先选的对象：Qwen4 融合 router

[Kernel](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L4175-L4223) `router_fused`/`astral_q4_router_fused_x8`：各CTA写每个 expert logit、可选 xq/scale/half activation；`__threadfence(); __syncthreads();` 再 thread0 `atomicAdd(cnt,1)` 标记抵达；`__syncthreads()`；非最后 block 返回；最后 block `__threadfence()`，`router_reg<J,true,SEL>` 从 L2 (`__ldcg`，见 [L4086–4093](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L4086-L4093)) 读取 logits 执行 topk/weight 并归零 cnt。具体 `gridDim.x/y/T`、加载写入、cache operators、counter lifecycle 和发布作用域需按同一 build 审核。HX34 `ASTRAL_Q4_ROUTER_FUSE=2` 已上线（[07_tasks L3108–3119](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L3108-L3119) 18/18路由逐位），不是闲置实验。旧 trace 中 router_fused_x8 是真实热点，但审计目的不是去掉 fence 提升速度。

与 TokenSpeed #5082 相似在“最后一个 block 消费其他 block 结果”，然而本地已有消费者 fence/L2 load，counter 用 atomicAdd+显式归零、不同 launch/cache语义，不能套用其 litmus 判本地同错误；更不应照搬其减少 511 fences 的宣传。TokenSpeed #5088 B300 的 PDL early-exit 不适用 SM89；本地 [PDL_WAIT 宏](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L17-L21) 在 SM89 为空。未来设备更换/并发新kernel再另审 TMA、TMEM 等。当前没有本机实机异常，不能承诺加 fence 或减 fence有益。参考 [NVIDIA CUDA memory fence/atomics 文档](https://docs.nvidia.com/cuda/cuda-c-programming-guide/index.html#memory-fence-functions) 和 [PTX ISA Memory Consistency Model](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#memory-consistency-model)；具体 scope/order 必须以编译版本实际文档为准。

### 9.2 第一层：规范与同构 litmus / 源码合同（离线）

给 `router_fused_x8` 写职责矩阵：

- producers 各自写自己负责的 logits/activation，guard 对应 expert/token；每一实际写入者怎样在 count publish 前确保写可见？CTA 内 barrier 与 device scope fence 是否覆盖对应写线程？
- last CTA 怎样由 counter 知道其它 producer 已发布，acquire/release/legacy atomic order 和 cache policy 是否满足实际语义；不能用看到 `MEMBAR` 就代替推理。按源语言 CUDA 与 PTX 提取顺序、scope、proxy、atomic read-modify-write，确认语义，而非凭直觉。
- counter 归零发生在哪个线程/分支、读取者是否都已经结束、下一 generation 是否由 stream/graph 的**真实依赖**保证串行；是否存在两个合法 concurrent launch 使用同一 counter/scratch。若实现声明同一 workspace 只能串行，测试必须遵守且可拒绝违规配置；不要凭空假定同一 scratch 无同步多流是合法。
- 结果 `ids/logits/weights/activation/cnt` 对逐位参考（已有非融合 kernel）；记录预计正确 tie-break。Cuda graph capture 影响调度但不消除数据依赖，跨 kernel 依赖与 CTA 内同步分别检查。

仅在源码/编译器语义争议无法解决且存在受影响 kernel 时，可选独立简化 litmus 或 Lachesis（手工提取必须列出抽象，保证真实 scope/proxy 对应）；工具模型反例仅为形式化候选，不是实机故障。Lean不作为必需依赖。

### 9.3 第二层：本项目已有 fatbin/SASS 证据收集

复用 [ci/check_fatbin.sh L42–101](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/ci/check_fatbin.sh#L42-L101)、[ci/sass_expectations.txt](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/ci/sass_expectations.txt)、[parser fixture](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/ci/test_check_fatbin.py)。脚本会 build 独立 kernel包然后按架构检查一个 cubin 的符号；这是工具链审计，**它另外编译的 artifact 不自动等同运行的生产 fatbin**。同一候选 build 嵌入/实际运行的 fatbin 提取、sha256 与 SASS报告绑定是必须的。使用现有 SM89 native build，不拿 sm_90/120 dump 代替。

```bash
# 在有 nvcc/cuobjdump 的隔离 Linux 构建窗口，不需要 GPU
ASTRAL_CUDA_ARCHS=89 ci/check_fatbin.sh
# 同一候选构建的实际 qwen4.fatbin（路径从 build receipt 取得）
cuobjdump --list-elf "$FATBIN"
cuobjdump -sass -arch sm_89 "$FATBIN" > qwen4.sm89.sass
cuobjdump --dump-resource-usage "$FATBIN" > qwen4.resources.txt
sha256sum "$FATBIN" qwen4.sm89.sass
```

记录 nvcc/ptxas/cuobjdump、driver/SM架构、构建 flags/commit、运行 binary hash、实际符号/dispatch。`cuobjdump -ptx` 只有 artifact 包含 PTX 才可读，不保证有；如需单独 nvcc emit PTX，记录其 flags 和“source recompile”的限制。报告必须附具体指令偏移、producer store → fence/barrier → counter atomic → last-branch/fence → load→ reset的路径、scope、predication、可能多分支；区分 `ATOMG`、load/store的 cache/order、`MEMBAR`/控制依赖和实际 CUDA memory contract。不凭固定 opcode 一条判正确：编译器 lowering 会变；通用 regex 仅作为机械回归 guard，不写成证明。若加红旗 scanner，使用现有 `ci/test_check_fatbin.py` 的模拟 disassembly fixtures，必须测试错架构、错 symbol、缺失函数、注释中的 opcode、多个同名、不同路径/predication（已有解析器覆盖的不要重复）。禁止用静态 SASS 去证明动态 race 不可能。

### 9.4 第三层：真实 GPU 对抗测试（独立窗口，先不改产线）

在 `router_fused_cases` 基础加 `router_handoff_generation_cases`（建议名）。保留原 128/256、T1/2/3/4/5/8、tie和逐位参考。先普通实际生产 launcher 验证；如果加带 delay 的 debug kernel编译特性，仅 test build、默认关闭、必须标明 instrumented binary 与 production SASS 不同，不能为了插桩引入额外 fence/atomic 并改变待审计问题。选实际 dispatch 带有 xq/共享以及 xq absent 等本地允许形状；不要强行打开 SM90-only路径。

| Case | 执行方式 | 独立 oracle |
|---|---|---|
| G1 generation alternation | A/B 两组能区分 logits/topk 的固定 inputs；同一合法 scratch/counter 重复 10K 轮，A、B交替，混合 T1/4/8；128/256 experts | 每轮 logits/ids/weights/quant planes与未融合逐位相同；cnt=0（按真实合同，参考/比较同步不能混入待测时序） |
| G2 graph replay | 捕获真实合法 graph，并在输入 staged copy 完成之后 replay，交替 generation；至少1K replay，按当前每 slot graph的有效地址和 event规则 | 结果与逐轮独立参考一致；不会读上轮数据或把已重置 counter 当旧轮；每轮 snapshot compare |
| G3 poison | 每轮初始把目标 output/scratch 中需完整覆写的区域置 bit canary 或 qNaN（前提是 kernel 参数允许、counter初始化遵守合同）；设置刻意不同 tie case 和空/边界形状（仅实际支持） | 不允许遗留 poison、错误 expert IDs、NaN，与真实参考相同；无效形状由入口拒绝，不强行传非法数据 |
| G4 delayed producer（条件性） | test-only 在指定 producer 写入/计数发布前延迟（合法同步域内，不用额外发布 barrier；改变 warp调度的插桩局限说明），多个 delay位置/轮次；先保存真实 kernel未插桩证据 | 即使特定 CTA最后到达，consumer读到正确的 all producers；若结果异常，保留输入/seed、delay位置、SASS、运行方式，以未插桩原路径复查 |
| G5 stream/graph ownership | 两个独立 scratch/counter 或真实合法 event 顺序交替，用 C3真实 row map 跑主+2子；测试错配 guard | 两个合法运行不串扰；无契约的同地址并发不能被误当支持。重复/取消发生于真实 session 边界，不在 CUDA 驱动中制造故障 |
| G6 sanitizer | 测试专用 runner `compute-sanitizer --tool memcheck` / `--tool racecheck` / `--tool synccheck`，选择 NVIDIA支持的 SM89/具体 kernel | 0 工具报告（如果该工具/路径无法执行须说明）；racecheck 主要覆盖 shared memory 等范围，不是所有跨CTA global race的完备证明 |

注意不能用一次 `cudaDeviceSynchronize`/读回强行串联 kernel，把实际 pipeline 的潜在竞态隐藏。对 G2/G5 先按合法真实 graph 依赖提交，收尾后读回结果检查，另设同步逐轮诊断对照。纯单stream内顺序本身保障的跨 launch 关系无需制造非法调度。Poison 只填预期完整覆写的缓冲，不改合法输入、padding或未定义读取域。10K/1K试次数是建议工程门槛，不是统计学证明罕见错误概率；零失败记录样本数/工具限制，不能声称硅级永久 race-free。

- [ ] 先核对实际 v503 的 flags/dispatch，确定 SM89 `router_fused_x8` 真在运行；现 host CI 没 GPU。只读源码/工具链审计可与 FV01 并行，GPU 窗口需批准。
- [ ] 实现 G1/G2/G3 和已有正常参考，添加负控（故意留 stale output、wrong cnt/snapshot 仅在测试模型或专用测试 kernel；不污染生产）。在独立 CUDA artifact 上验证负控 FAIL/正常 PASS。
- [ ] 若 SASS/合同有实际疑问才加 G4；如观察 NaN/错误 ids，保存最小 fixture，核对是否合法输入、工具链/runtime 与 graph依赖，再建议最小同步修复。
- [ ] 运行 G5/G6（支持条件），保存实际 status 与 stderr；GPU sanitizer 不应用来比 tok/s。未运行有效硬件明确 `BLOCKED`，不能替代 CPU tests。
- [ ] 若需改变 sync/atomic，必须先写真实或规范可复现的反例、按 CUDA/SM89内存模型设计，审查作用域与源码→PTX→SASS，不无依据删除 fence；原输出逐位、接受率/主P95/吞吐均过门再合入。没有实质疑点则 test/report 完成，不改 kernel。

## 10. FV06：端到端验收、交付与回滚

### 10.1 分层核验及验收门

| 门 | 范围 | PASS 条件 | 失败处理 |
|---|---|---|---|
| V0 Source/identity | remote HEAD/actual binary hash, CI flags, SM89, draft/model/plan identity | 与基线一一对应；旧缓存/图布局不混用，保存证据 | identity不一致 `BLOCKED`，重采基线 |
| V1 Model negative-control | FV01 规则 I1–I9, F01–F10 | 合法轨迹全通过；每个故意失败被对应规则捕获并可重放；finite bounds与状态数可查 | model红或达cap写 `FAIL/INCOMPLETE`；不扩大权声称 |
| V2 Real seam / failure injection | FV02 stop/event/queue失败、shared reader 等 | 所有真实合同通过、fallback不返还未证实 memory、单次terminal；原 bug红/绿回执（若存在） | 优先修正确定性反例；无法确认隔离/恢复则 HOLD，禁止 production |
| V3 Host CI | 原Rust/Python命令 | fmt 通过、原 clippy gate不降级、workspace test 0失败，新 tests自动运行；目标新增 wall≤5s | 拆大模型为离线，不删除原 gate |
| V4 GPU 定向 | 仅修改 GPU sync/graph/actual runtime 或用户批准实验时 | 同一 SM89 artifact/真实 dispatch、G1–G5 无 mismatch/valid counter、sanitizer如支持无报告，existing selftest全通过；不能仅“≥877实例”替代原完整测试 | 未跑=BLOCKED，错误必须重现；不得合入未经验证的同步改动 |
| V5 Integration | 实际影响 runtime 才要求生产同型试验（隔离服务） | 复用 C2 的384请求 bitwise、C3 的原合批质量/抽样合同、HTTP12/12、Pi/Codex14步全0；同context+flags+weights，独立正常/取消/pressure组合 | 恢复健康配置、HOLD；合批允许的数值差按原合同，不误把 C2 bitwise 强加为全采样seed一致 |
| V6 Performance | 仅 runtime 发生变化 | 正常成功路径不增加不必要同步，8K/32K/128K/200K；main+2 background；no profiler A/B/A≥3批；ms/token/TTFT/ITL P95 比值 CI上界≤1.03，质量门不回退；新增安全检查开销可归因 | 若性能显著退化，仍优先安全；重设计无害 fast path，不以旧有风险分支长期作为回滚开关 |
| V7 Recovery | 健康 drain/error quarantine两个独立 receipt | 健康路径 transient refs/alloc=基线；持久 prefix和预留物理页各自计数；异常未确认资源隔离，不产生 free credit，backend fail-closed，另有可批准的重启路径 | 资源长期异常或无法恢复，明确停新admission/需重启，不假装“已清空全部显存” |

性能数值门是建议，不是当前测量。为了保护用户体验，应该沿 v503 同样的配置、`xhigh`、生产 model/draft 与客户端版本，以公开/合成确定输入或批准的已脱敏评测集运行。对质量、抽样、贪心分别遵循现有 gate；C2 384 是 C2 的历史精确测试，C3 real tasks 183/208 是所用 holdout质量结果；不将两者合并成“所有并发逐 token一致”。若 sampler / 模型数字完全未改，仅安全修复仍跑现有 spec/restore regression，不调整模型阈值。主会话+2子代理不是要求三者都200K超容量；按真实 admission budget，先试长主128K/200K＋短子8/32K，额外精确池压力用已定义边界。遇到容量本来不满足的情况，wait/host park/安全拒绝才是正确预期，不把所有拒绝算模型错误。

### 10.2 建议执行顺序和资源预算

| 阶段 | 实施工作 | 预算（估算，非承诺） | 生产风险 |
|---|---|---|---|
| P0-A | FV00 + FV01；先核对 JB08 是否已开工，复用模型不重复立项 | CPU 约0.5–1.5工作日；小模型快门 | 无，纯读/测试 |
| P0-B | FV02 failure seam、先真实 red/green，再 minimal fix 如确有 bug | CPU 0.5–1.5日；复杂驱动错误合同另评审 | 只在实验分支，需生产启用批准 |
| P0-C | FV03 现有 CI 集成/独立 review | CPU 0.5日 | 无新增 Java/Lean/GPU |
| P1-D | FV04 离线 TLC（协议复杂度确实有需求） | CPU 约半日设计 + 小模型5–15min/次；可单独关闭 | 不改运行时 |
| P1-E | FV05 源码/SASS先行、GPU 对抗 | 工具链 CPU 构建；独立GPU 20–45min初筛；sanitizer单独估时，慢则分段 | 不在生产压力时执行，另请允许停机/隔离 |
| P0-F | FV06 联合验收 | CPU正常CI；仅 runtime变动时GPU另安排，回归可复用原 window合同 | 保留 v503 baseline，验收后决定推送/部署 |

**不必全部做完才有价值。** 审计可能发现现有错误路径已由其他修改修复；这时 test-only 变更即可结束FV02。若 FV01 普通 tests覆盖所有已知不变量且没有新增跨actor协议，TLC保持暂缓。若 GPU仅用已有合法stream顺序、源合同与SASS没有明确疑点，G1–G3只在未来动路由/升级 CUDA 时跑，别占用GPU为“形式化”打卡。此方案不以 tok/s 增益作总体收益目标；价值是降低长期并发、复杂 cache、future C32/loop 执行状态错误的概率、缩短根因定位时间。

### 10.3 与已有 JB08/C3/Inkling 研究的协作边界

- 此文把 `JetBrains-Strata...` 的 JB08 整合为 FV00–FV03：共同使用一个事件/所有权 oracle、一套 failure fixtures、同一台账回执。JB09 host KV earlyPF、JB10 memory loan、后续 KVQ 迁移如果启动，可复用 I1–I4；但不得在未解决 ownership contract 时推广更激进 migration。先只做 CPU，不重跑C2 4/8MiB寻找热点。
- Qwen4 C3a 已部署并有自己严格 commit 语义；这份方案不把 C3b >8 重新打开，不变更已训练 draft、QSA selected indices、采样或 quantization。新增 stage 必须保持现有 foreground P95。
- Inkling R2/C32 / R3 的 visit/pass、各自短卷积、KV 状态需按独立计划保存；若将 KVQ、短草稿 ring、new loop schedule 纳入未来协议，继承模型身份+visit+generation、安全 publish 规范，但本次不改模型、也不假设共享权重即共享状态。如果仅验证循环算术或有损量化，仍走现有质量门，而非 TLA+。

### 10.4 交付目录与证据级别

建议单独工作包 `projects/qwen4/Concurrency_Verification_20261224/`（**提议文档位置，未在仓库创建**），或维护者选现有 docs/design 目录；不改旧 ledger 条目。每个实际结果需包含 `README.md`（结论与状态）、`contract.json`（版本/身份/预算/门）、`source_event_map.tsv`、`model_report.json`（bounds/state_count/expanded/depth/coverage/termination）、`counterexamples/`（合成最短 trace + real replay command）、`cpu_ci.txt`、可选 `tlc/`、`gpu-audit/`（binary/kernel/SASS/arch/版本/命令/结果，绝不放私有权重或请求明文）、`MANIFEST.sha256`、`rollback.md`。只有有实际运行回执才能写 `PASS`，否则 `NOT_RUN / BLOCKED / HOLD / FAIL / INCOMPLETE`；记录负结果不覆盖。

证据分级：E0 源码审计/设计；E1 有界抽象反例或有限空间PASS；E2 实际 Rust seam 的确定性反例和 red→green；E3 同一 compiler/SM89真实 SASS合同审计+对抗实机结果；E4 真实服务并发质量/延迟回归。E1不能替代E2/E3，E3不能替代E4。本次文档证据为 E0 加既有历史台账，不是新实验PASS。

### 10.5 回滚与安全上线

无代码变更的 FV01/FV03 test-only PR 可独立合并，不涉及配置/显卡。FV02 若真实修复、FV05 若需 kernel修复，应各自 review，禁止混合成难以归因的大 PR。验收完成且另获批准才部署；保存 v503 bin/hash/config、模型/草稿 identity、现有回滚脚本；不要回到已删除的 Strata/Qwen3.8 资产。若出现同步错误或状态污染，先停止新admission，确保所有可确认的在途 work drain；无法确认则隔离并通过现有批准的服务重启释放上下文，不复用不确定 cache、不要尝试强制 unmap in-flight CUDA 内存。能够恢复后重新建图和 cache、HTTP与真实 client regression；故障日志只含安全 aggregate/identity而非私有prompt。修复自身的 feature 可关诊断 instrumentation，但不能悄悄恢复已证明不安全的 free 行为。

## 11. 给下一位 agent 的最终执行清单

- [ ] FV00：核对 HEAD、deploy binary、source map，确认已有JB08，如同款测试已经存在仅补缺口。
- [ ] FV01：Rust小状态机先合法/负控，再3actor扩展；可重放反例、独立 oracle、限定证明范围。
- [ ] FV02：实际 `Coming/Leaving/Shared` 错误分支红→绿；如果实际路径不触发先标已验证保护，不改运行时。
- [ ] FV03：普通 CI 自动测试与成本上限，原门不删。
- [ ] FV04：新协议改动触发离线TLC；spec-to-code映射及mutation，固定有限范围。
- [ ] FV05：仅 SM89实际 router，源码/目标SASS/合法对抗GPU测试三层；不做 SM120推广、不机械删fence。
- [ ] FV06：源合同、真实测试、模型/采样/服务门及回滚审查，独立PR审批。所有结果区分测得/估算/推断；不通过时停止并保存反例。

**推荐立即排入的任务只有 FV00–FV03（P0），这也是先前 JB08 的完整执行规格。** 先确认 `Coming` 失败后的源内存与共享 pin 保留合同，再完成普通 Rust oracle。绝大多数收益可以通过不占 GPU 的测试获得，TLA+ 与 SASS/实机只在它们能提供独立新证据时投入。不会要求你放弃当前 Qwen4/Inkling 优化路线，也不会给生产运行时引入新的大型依赖。
