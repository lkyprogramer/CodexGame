# Qwen4 / RTX 4090：状态缓存、Park 与 HexCore 借鉴后续探索改造方案

**独立实施提案 v1.0 · 2026-12-14（北京时间）· 适用 Astral q4-m0 / 现有循环推理工程**

**状态：源码复核与归档数据复算已完成；本文新增改造、测试和性能收益均为 NOT_RUN。**

## 0. 决策摘要

建议投入的顺序是：**先修错误恢复与切换显存计费，再补真实负载观测；只有证明存在值得解决的重复驻留或昂贵驱逐，才做停放区共享。VMM 和软件分页留作后续二选一的候选。**

本次最有价值的发现，是现有实现中几处可以小范围修正的失败路径，以及“缓存已具备什么能力、共享到底还缺什么”的边界。HexCore 可以提供资源账本、容量预检查和测试方法的借鉴，但不能直接替换本项目的 QSA、GDN、PLE、DFlash2 和 StateTxn。

| 顺位 | 工作包 | 要解决的问题 | 当前建议 |
|---|---|---|---|
| 1 | HCX-01 失败路径修复 | 草稿保存中途失败留下残缺数组；reset 失败未必置毒；unpark 校验有后置项；VMM 权限失败提前发布高水位 | 分成小提交，先做 CPU 故障注入；按各自作用路径验证 |
| 2 | HCX-02 Park 预算修复 | 目标 lane 从容器移出后仍占显存；估计值混合新增分配与已有检查点转移；下一轮检查点分配未单列 | 建立 capture / restore / next-request 分阶段账本 |
| 3 | HCX-03 观测与离线回放 | 不知道真实同源重复字节、驱逐损失、marks 丢弃后的有效需求 | 增量扩展现有日志和纯函数；先给出投资判断 |
| 4 | HCX-04 marks / 淘汰小改 | 停放时丢 marks；最短会话优先淘汰不一定最省重算 | 只有实际命中或驱逐证据支持才开启 |
| 5 | HCX-05 停放历史共享 | 多个 parked 会话可能重复保存同一计算来源的不可变前缀 | 首版保留 active 连续缓冲区，不改 QSA 内核 |
| 6 | HCX-06 VMM 资格实验 | 若 active 重复或恢复拷贝仍是明确瓶颈，验证固定 VA 的真实收益与成本 | 有条件进入，不预设胜出，不并行重写两条热路径 |

**首批只承诺 HCX-01～03 的有限范围。** HCX-04～06 不是自动追加任务。已有 L 阶段性能工作继续，尤其当天架构文档提出的 MoE down 输出半精度、prefill indexer 局部打包；质量门 E 与 Loop 的既有决策保持有效。缓存工作不能把已结案的候选重新包装成必做项。[D-ARCH][L-TASK]

### 0.1 三个关键修正

1. **“过渡显存没有进入准入”已能从源码确认；“已经发生生产 OOM”尚无证据。** 后续修复必须用故障注入和同配置窗口测量确认影响，不把风险写成事故。
2. **VMM 不是当前优先方案。** 已有 wrapper 只提供固定地址和高水位扩容，尚无共享 backing、局部回收、COW 与完整生命周期协议。[E-VMM][E-ARENA]
3. **相同 token 前缀不自动等于可按位共享的状态。** 当前 P1 路径的冷 prefill、增量 prefill、不同 launch 划分及数值开关会影响中间状态；首版只共享有明确来源关系的不可变历史。[E-PREFIX][L-TASK]

### 0.2 交付范围

本文提供问题证据、架构落点、字节公式、接口草案、失败处理、测试矩阵、提交划分、时间盒与退出条件。所有拟增接口、测试名和实验参数均明确标记为“拟增”，不能当成当前可执行能力。

本次没有修改引擎、部署、台账、任务队列或模型资产，没有启动 GPU 测试，也没有申请云端 GPU。本文中的工程日是估算投入，GPU 窗口仅指现有项目允许的后续验证窗口。HCX 编号仅在本文内有效，未占用正式台账任务编号。

### 0.3 阅读入口

决策与优先级看第 0、3、9、15 节；直接实施小修复看第 5～8 节；条件共享与 VMM 看第 10～13 节；验证和交接看第 14～17 节。第 6 节的分阶段计费与第 8 节的完整恢复契约，是所有后续存储方案的共同前置条件。

---

## 1. 冻结证据与当前基线

### 1.1 本次实际复核的版本

| 对象 | 固定版本 | 用途与限制 |
|---|---|---|
| 引擎 | `lkyprogramer/inkling-4090-engine`，`q4-m0`，`bfbf94585ce4c62dba5686d76bfee2bb5fe06264` | 本文源码断言的基线；本次分支查询仍为该提交 |
| 台账 | `lkyprogramer/CodexGame`，`4090-report`，`865e67de29d2582af850f95d9660854455938c4e`，v3.0.431 | 当前归档状态；提交时间 2026-12-14 16:25:05 北京时间 |
| HexCore | `HappyLite-AI/HL-HexCore`，`main`，`4fa584176a61e62d63111e3a7b7697e890c3f2ba` | 借鉴机制与缺口的源码基线 |
| CUDA 文档 | NVIDIA Driver API 12.8 与在线 13.5 VMM 文档 | 核对接口约束；本机驱动、支持位与粒度仍须运行时查询 |
| 历史 Park 样本 | v3.0.417 的 `pk_park/README.md` 与 `pi_requests.jsonl` | 解释已实现能力和真实示例；不能充当 v3.0.431 的新性能结果 |

引擎最新提交、台账记载的部署、实际运行进程是三个不同对象。本次检查了前两者，没有登录 4090 读取进程、环境变量和驱动状态。因此“当前部署”在本文均指**台账最新记录的部署**。[E-ROOT][L-TASK][L-DEPLOY]

### 1.2 最新部署事实对本方案的约束

v3.0.431 记录 HX39 通过后加入 `ASTRAL_Q4_PF_F16S=1`，使用 bfbf945 构建；部署脚本固定的二进制 SHA-256 为：

`669f8e7523f3c9d7ff6db4fc5b9491864562827ef37139ac93520f4233e1317f`。

该变更是 B 类数值路径变化。归档的冷 prefill 200K 从约 17.05 s 到 16.49 s，32K 约下降 4.6%；不能因此称它与旧版逐位相同，也不能把旧 Park 实验与 HX39 混成同一构建的指标。候选缓存改造必须用**相同数值配置、相同生成路径**作对照。[L-TASK][L-DEPLOY]

本方案以普通 Qwen4 trunk、FP8 KV、DFlash2、单 worker 串行服务为第一目标。Loop 与 MTP 的 checkpoint / rewind / park 限制在源码中仍存在，必须保留。v3.0.413 的 Loop v2.2 研究门虽按合同 PASS，但 T3 wall 增加约 72%～75%，长上下文后续被列为 DEFERRED；不能把缓存共享作为重新投入该路径的充分理由。[E-SESSION][L-TASK]

### 1.3 与既有文档如何衔接

| 既有文档 | 继续沿用 | 本文更新或补充 |
|---|---|---|
| 2026-12-10 StateTier 计划 | 完整恢复边界；运行态、事务快照、前缀检查点分离；逻辑字节与物理占用分开 | 该文冻结的旧版本和“保留 4 GiB”场景不能覆盖后来的 Park 部署；已有 Park 后不再把多会话恢复写作从零建设 |
| 2026-12-13 SGF / Prefix 计划 | 基于真实请求分布决策；新增 prefill 优先；稳定输入身份与缓存生命周期观测 | 本文补足 Park 过渡预算、失败发布、物理共享边界和具体源码修复 |
| 2026-12-14 架构优化计划 | Limit First 的既有安排；MoE y16 / indexer 等有明确热点依据的工作 | 缓存正确性可独立做小提交；不抢占现有性能实验，也不另建统一异构引擎 |

这些文档中的“拟增”设计并不因为被本文引用就变成已实现。开发前先检查目标分支差异，删除已经落实的任务，更新仍成立的断言。[D-STATE][D-PREFIX][D-ARCH]

---

## 2. 当前工程已经具备的能力

### 2.1 应复用的类型和职责

| 组件 | 当前职责 | 本次扩展位置 |
|---|---|---|
| `ExecutionPlan / Visit / StateCounts` | 确定执行访问与状态槽数量，支持循环计划表达 | 作为布局和计算身份来源，不新增一套 layer/pass 编号 |
| `astral-kvcache::StateTxn` | anchor、draft、accepted 与 committed 边界 | 保持唯一 token 提交语义；扩展已有性质测试 |
| `Session::Checkpoint` | GDN 卷积/递推、QSA raw tail、PLE、草稿 ring 与位置/epoch | 补完整 shape 校验、失败失效和身份绑定 |
| `PrefixCache` | continue / prompt rewind / host mark 回退 | 借用匹配、观测、可选 marks 迁移 |
| `Chain` | parked 会话的 hist、prompt checkpoint 与 token 链 | 当前不含 marks；共享阶段再加最小 manifest |
| `Parked` | 独占 QSA KV、bkeys 和最终 checkpoint | 先精确计费；有收益才替换其历史存储 |
| API `Park / Lane / switch` | parked 会话选择、准入、淘汰、切换 | 分阶段预算与错误分类 |
| `memory::session_state / state_ledger` | 计划状态与真实 buffer 字节核对 | 增加外部缓存/过渡分配，避免重写内存规划 |
| `VirtualRange / GpuArena` | 固定 VA 与高水位 backing | 先补权限失败处理；共享映射另行准入 |

依据：[E-TXN][E-PLAN][E-MEM][E-SESSION][E-PREFIX][E-API][E-VMM][E-ARENA]。

`astral-kvcache` 已有合成 recurrent oracle、k=1..7 与所有 accepted 数的顺序对照、故意丢 anchor / 错提交的负控制等 5 个内嵌测试。它是无设备访问的状态契约 crate，**不是现成页 allocator**。新测试应增量扩展现有基础，不能把这部分工作重新列成“尚无测试”。Qwen4 的实际内存账本目前由模型层 `memory.rs` 和 `state_ledger` 实现，不要求迁入 `StateLayout`。[E-TXN][E-MEM][E-SESSION]

### 2.2 现有 Park 已解决的痛点

v3.0.417 归档确认：

- Park 前，150K 主会话被 6K 子请求打断，下一轮首条输出约 12.2 s；Park 后对应恢复约 76 ms。
- 196K 长会话冷启动约 16.3 s，恢复首条输出约 73～83 ms，拷回约 48 ms。
- 交错会话与不中断参考 7/7 回答文本及 token ID 相同，其中包含一个固定种子的采样用例。
- Park 预算设置 3,400 MiB；该实验显存峰值 23,874 / 24,564 MiB。
- 小于 8,192 token 的子会话默认不停车；已有 worker 串行策略，不需要为此引入真正并行的模型执行。[L-PARK]

因此，本方案的价值目标是**减少失败风险、减少容量浪费、避免真实发生的昂贵驱逐**。不能再把“主会话被 scout 打断后恢复”作为尚未实现的功能，也不能承诺单纯分页会直接提高 steady decode TPS。

### 2.3 当前数据依赖

`Checkpoint` 不是全部历史的副本。它依赖属于同一条计算历史的 QSA KV 与 bkeys。`Parked` 才把这些历史和递推边界一起持有。Host mark 回退同样要依赖有效历史，只有 GDN / PLE 快照并不够。[E-SESSION][E-PREFIX]

```mermaid
flowchart TD
    T["StateTxn：已提交边界"] --> S["Session：当前可运行状态"]
    S --> Q["QSA：KV、scales、bkeys、raw"]
    S --> R["GDN、PLE、草稿状态"]
    P["PrefixCache"] --> C["Prompt checkpoint 与 host marks"]
    C --> Q
    C --> R
    L["Park lane"] --> K["Parked：历史与最终 checkpoint"]
    L --> H["Chain：token 链与 prompt checkpoint"]
    K --> Q
    H --> C
```

图中的边表示恢复依赖，不表示这些对象在当前实现中共享同一物理 allocation。当前 Park 使用复制，正是后续共享方案需要谨慎改变的地方。

---

## 3. 问题清单：已确认到什么程度

“源码确认”表示控制流、类型或计费逻辑已经核对；“故障推导”表示特定错误注入下能推导不完整状态，但未做本机复现；“收益候选”表示值得测量，不能当 bug 宣告。

| ID | 发现 | 证据等级与影响 | 对应动作 |
|---|---|---|---|
| F01 | `switch` 先移出 target，后续 `Park::bytes` 不再计它，但恢复前仍持有其 GPU 数据 | 源码确认；过渡准入缺口，未确认生产 OOM | HCX-02 |
| F02 | `park_bytes` 用草稿 ring 每份 64 MiB 估计，并混合新 Parked 与已有 prompt checkpoint 的最终持有量 | 源码确认；不能直接当成新增分配或精确物理峰值 | HCX-02 |
| F03 | `GpuDraft::save_ring` 逐个 push 分配；中途失败可留下非空短向量，下次跳过分配并 zip 短拷贝 | 源码确认 + 故障推导；主要影响被复用的 checkpoint 保存 | HCX-01a |
| F04 | `reset` 在首次清零前没有先置 `poisoned=true` | 源码确认 + 故障推导；健康 Session 中途失败可留下部分清零而仍显示可用 | HCX-01b |
| F05 | `unpark` 对 `also.pos` 的检查发生在数据恢复后；部分集合 shape 未预检 | 源码确认；不匹配 checkpoint 可导致修改后返回参数错误。内部 shape 缺口主要是私有构造不变量及未来扩展前的硬化项 | HCX-01b |
| F06 | `VirtualRange::map_up_to` 在 `SetAccess` 成功前更新 `maps/mapped` | 源码确认 + 故障推导；相同大小重试可误报已可用 | HCX-01c |
| F07 | `PrefixCache::hit` 为只读查询 clone 两份长 token 向量 | 源码确认；可避免 CPU 分配，实际延迟收益未测 | HCX-02 的小附带修复 |
| F08 | `take_chain / put_chain` 丢 host marks | 有意设计限制；不等于恢复错误。是否值得保留取决于实际改写命中 | HCX-03→04 |
| F09 | 淘汰优先级是“超过 64 个请求未用，再按最短” | 源码确认；可能与重算成本或边际回收量不一致，尚无普遍更优证据 | HCX-03→04 |
| F10 | Prefix 身份、物理内容版本、事件租约未形成共享缓存协议 | 新能力缺失；当前复制式 Park 不因此被判不正确 | HCX-05 之前的契约门 |
| F11 | `PrefixCache::settle` 先 `mem::take(pending)` 再同步，失败时 pending 已清除 | 源码确认 + 故障推导；后续 settle 可能跳过尚未确认完成的 copy，未确认生产影响 | HCX-01b |

主要依据：[E-API][E-PREFIX][E-SESSION][E-DRAFT][E-VMM]。

### 3.1 不应扩大为当前 bug 的事项

当前 `DeviceBuffer` 常规路径调用 `cuMemAlloc_v2 / cuMemFree_v2`，没有使用 `cuMemFreeAsync` 的 retired 队列。Bump 子视图释放也不等于归还 backing。不能把“未来需要事件租约”写成“当前已经因为异步 free 导致 UAF”。Drop 忽略驱动释放错误与缺少可观测回执值得审计，但本次没有对应事故证据。[E-GPU]

`PrefixCache::begin` 对 rewind 失败采用冷启动回退，属于现有容错策略。需要改进的是错误分类：身份不匹配、容量拒绝与 CUDA 致命错误不能混成同一个普通 miss。不能因此删除冷启动回退能力。

---

## 4. HexCore：可借鉴的机制与必须补的边界

### 4.1 直接借鉴工程方法

| HexCore 机制 | 本项目可直接采用的原则 | 不照搬的部分 |
|---|---|---|
| Host 侧块账本独立于 CUDA | 把准入、字节数、所有权与策略做成纯函数/小型状态模型 | 不引入 C++ allocator、PyTorch 或通用服务框架 |
| grow / COW 先确认块容量 | 分配与预留成功后才发布新映射；失败保留可恢复来源 | 其保证仅覆盖块池不足，不覆盖任意主机异常或 GPU copy 失败 |
| 真空闲与可复活内容分离 | 区分空闲、保留内容、逻辑持有、临时预留和在途使用 | 不把 refcount=0 自动解释成已释放物理显存 |
| Unknown / Healthy / Corrupted 分态 | 没有有效校验记录的对象不能当已验证状态 | checksum 不是模型 checkpoint，也不是可靠 prefix 身份 |
| host / CUDA 布局公式独立交叉检查 | 给 FP8 四平面、bkeys、检查点和对齐做手算用例 | 不迁移其 INT4/INT2 数值路径 |
| 固定 seed 的状态序列 fuzz | 扩展本项目 oracle、负控制和最小失败序列 | 不把 fuzz 次数当完整模型正确性证明 |

来源：[H-CACHE][H-FAULT][H-FUZZ][H-LAYOUT][H-CROSS]。

### 4.2 两个必须超越上游的细节

**COW 只有元数据，物理复制和发布要重新设计。** HexCore 的共享块 COW 会先分配新 ID，再替换逻辑表并减旧引用；数据复制由调用者完成。若直接套入异步 GPU 流程，可能出现“映射已发布、内容尚未就绪”。本项目需要先保留源、复制、确认依赖，再发布完成态。旧页在 copy source lease 结束前不能回收。[H-CACHE]

**裸 BlockId 不能作为长期缓存句柄。** 上游允许按 BlockId 复活；没有 generation 时，旧 ID 被回收给另一段内容后，外部旧索引无法单凭 ID 判断它已经变质。拟增共享句柄必须包含 generation 与内容来源；每次重新分配时递增 generation，并撤销旧索引。只有 hash→BlockId 不够。[H-CACHE]

### 4.3 上游测试覆盖不能夸大

该版本 libFuzzer 的操作实际为 begin、grow、truncate、share、end，LRU 默认关闭，没有 COW opcode。显式核心断言是 `free + 具有正引用的块数 = total`，并不证明引用次数精确、字节内容正确或事件安全。

普通 COW 测试验证 ID、引用计数和 OOM 分配顺序，但没有模拟真实内容复制。本项目应增补“独立字节数组 oracle + 故障步骤 + 事件完成顺序”，并继续复用已有 recurrent oracle。[H-FUZZ][H-COWTEST][E-TXN]

### 4.4 当前不采纳的部分

- 上游 active attention 的 head_dim 固定为 128，目标 QSA 为 256 且当前使用 FP8、稀疏索引；不是可替换 kernel。[H-KERNEL][E-CONFIG]
- TMA descriptor 有接口不等于 active kernel 已接入；persistent kernel 的示意实现不构成本机端到端收益证据。[H-KERNEL]
- INT4 / INT2 KV 涉及新的质量和事务语义，不混入本轮生命周期工作。其 group32 每组两个 f32 metadata 使 INT4 实际约 6 bit/value，INT2 约 4 bit/value；容量比较必须含 metadata。[H-QUANT]
- 上游 fault migration 只重建逻辑序列与块，未复制或重算 KV，也未实现坏块隔离。不能把它当作完整故障恢复方案。[H-FAULT]

---

## 5. HCX-01：先做失败关闭的小修复

以下修复不依赖分页共享。每个子项都要先构造一个能让旧实现失败的最小用例，再确认新实现通过。它们不要求凑满“速度提升 3%”才修；验收目标是错误状态可控、正常路径无明显退化。

### 5.1 草稿 ring 保存：先分配齐，再发布

**位置：**`crates/model/src/qwen4/draft.rs::GpuDraft::save_ring`，以及 `Session::checkpoint_on` / `PrefixCache::prefilled` 的可见性管理。[E-DRAFT][E-SESSION][E-PREFIX]

当前风险序列：

1. `dst` 为空，逐个创建 K/V ring 副本。
2. 第 j 个分配返回错误，前 j−1 个已经写进 `dst`。
3. 后续调用看到 `dst` 非空，跳过分配。
4. `zip` 按较短数组停止，可能返回 Ok；稍后 load 才发现缓冲区数不符。

最小修复应同时覆盖“结构完整”和“内容完成”：

- 对目标数组数量和每个 buffer 长度做严格 shape 校验。
- 首次分配使用局部临时向量；全部成功后才能替换 slot。
- 保存开始前撤销该 checkpoint 的已发布标识。复用已有 buffer 时，任一 copy/sync 失败后旧内容已可能被部分覆盖，不能保留旧的有效票据。
- 只有复制完成、位置和 PLE history 更新完毕后才能发布新 checkpoint。
- 若希望保存失败后仍保留旧 checkpoint，需双缓冲；首批不默认承担这份额外显存。对确认只影响新副本的可恢复分配失败，可采用“旧副本失效，active 保持原有健康状态”。copy/sync 错误必须分类；不能证明 context/stream 可继续使用时，按第 5.2 节隔离并传播。
- 主机元数据可提前 `try_reserve`，将可返回的分配错误纳入流程；不要声称能从进程级 allocator abort 中恢复。

**拟增测试：**逐个注入 ring allocation 失败；失败后重试保存；ring 数量正确但某个长度错误；第一个/中间/最后一个 copy 失败；sync 失败；旧票据不可用；成功重试后的全部 ring 内容与独立参考一致。CPU mock 通过只证明宿主控制流，真实拷贝还需后续 GPU 验证。

### 5.2 reset / unpark：写入前校验，修改期间保持 poisoned

**位置：**`Session::reset / unpark / load_checkpoint / rewind`。[E-SESSION]

首版保持现有 `poisoned` 模型，不引入替代 StateTxn 的通用事务。执行顺序如下：

1. **按操作分别预检。** checkpoint、rewind、unpark 保持现有 open step 与功能组合限制；unpark 还检查位置、完整 shape、dtype、draft 配置及 `also.pos <= parked.pos`，预计算不溢出的新 epoch。reset 是放弃当前执行并重建空状态的恢复操作，应允许清除 open step 和 poisoned 状态，按当前支持的槽位清零，不能因有 open step 而拒绝。
2. **进入修改。** 在第一次 zero/copy 之前设置 `poisoned=true`，撤销可能引用旧内容的前缀有效标识。
3. **提交设备工作。** 使用现有 stream / join / settle 关系；保持源对象存活。
4. **完成。** 同步或满足明确完成事件之后，更新 pos、txn、pending、PLE history、epoch 和相关 checkpoint 元数据。
5. **最后清毒。** 只有完整成功才能设置 `poisoned=false`。

`unpark` 当前在进入 `load_checkpoint` 前短暂清毒没有必要，可为简化契约消除。两次赋值间没有可失败调用，当前单 worker / 可变借用也不提供可观测的并发进入窗口；不能把它描述成已发生的并发 bug。真正需要修正的是 `also` 校验后置及失败后的健康状态。集合预检必须包括 `p.bkeys`、`raw_tail`、每槽的实际长度，以及 draft ring 的完整数量/长度，不能仅靠 zip 静默截断。

失败契约：

| 失败发生位置 | 允许的结果 |
|---|---|
| 预检/准入失败，尚未改写 active | 保持 active 原有健康状态；已 poisoned 的对象不会因此清毒；目标 miss 或资源拒绝 |
| 目标拷贝开始后发生可恢复错误 | active 保持 poisoned；原 parked 来源在确认退出前保留；允许成功 reset 后冷重算 |
| reset 清零中途失败 | 继续 poisoned；不得以旧 committed / hist 命中 |
| 驱动上下文损坏、非法地址等致命错误 | 将该 Backend 标记不可继续执行，传播不可恢复状态；worker 退出、重新加载或运维重启路径需明确实现/确认，不能伪装成普通 cold miss |
| 已完成恢复后 API 元数据失败 | 不发布半个 Chain；按预先定义的事务结果统一处理，避免 pos 与 token 链不一致 |

单 worker 可以避免并发修改元数据，但不能替代上述错误契约。特别是，**一次成功的 reset 才能证明可安全冷启动；调用了 reset 不等于恢复成功。**

**拟增测试：**每个 copy/zero/sync 点注入错误。写入失败后的 poisoned Session，`usable` 和普通 checkpoint/执行必须拒绝；`begin` 不得以旧 hist 命中，可恢复错误只允许在完整 reset 成功后返回 cold。reset 失败或致命错误继续传播。未修改的只读拒绝则保持原健康状态。再测不匹配的 `also.pos`、bkeys 长度在第一笔写入前拒绝，以及健康 active 的 reset 中途失败。

当前 API worker 在 `run_job` 错误后向请求发送错误，然后继续循环复用 Backend；这不是自动重建。HCX-01b 必须补不可恢复健康状态的执行门，或明确连接可验证的退出/恢复流程，不能只增加一条日志。[E-API]

**host copy 的完成标志也要失败关闭。** `PrefixCache::settle` 当前先 `mem::take(&mut pending)`，再 `copy.synchronize()?`；若同步失败，标志已经清除。拟改为只有成功确认后才清 pending；失败保留“未确认完成”或显式 Failed，交给错误分类处理。这些 buffer 不得作为空闲 pinned 池复用。新增连续两次 settle、第一次 sync 失败的回归，证明第二次不会误报已完成；若 Backend 已不可恢复则持续拒绝，走明确清理路径。[E-PREFIX]

### 5.3 VMM 权限失败：可访问高水位最后提交

**位置：**`crates/gpu/src/vmm.rs::VirtualRange::map_up_to`。[E-VMM]

当前顺序为 create → map → push mapping / 更新 mapped → set access。应改为候选 mapping guard：

- 先保证 mapping 元数据容量足够，计算 checked 的 target、size 和地址。
- 创建 handle，映射，设置访问权限。
- 三步都成功后，才更新对外可访问高水位和正式 mapping 表。
- set-access 失败时，解除此次完整 mapping 并释放 handle。
- 清理失败时保留足够的清理记录、将 range 置为 unusable；不得谎称区间可访问，也不能遗失仍存活的 handle。
- 明确区分“内部保留了用于清理的 mapping”与“允许 read/write 的 accessible range”。可用事务保证二者一致，不必为了命名再设计大型状态机。

**拟增 CPU 驱动 mock：**create 失败、map 失败、set-access 失败、unmap 清理失败、release 失败、相同大小重试、扩大大小重试、Drop 不二次释放。mock 记录 API 顺序和资源集合。真正驱动上的异常可达性与正常增长仍需独立小窗口确认。

此修复与是否实施共享 VMM 分开。它不授权把 Qwen4 的全部 buffer 改成 VMM allocation。

---

## 6. HCX-02：把 Park 预算拆成稳态、过渡和后续分配

### 6.1 三个口径分别回答三个问题

- **Payload bytes：**buffer 请求的有效存储字节。用于公式、布局和对象核对。
- **唯一 backing bytes：**真实持有的独立 allocation / arena backing / VMM physical handle 字节。同一 backing 的多个 view 或 mapping 只计一次。
- **可立即回收字节：**此刻删除对象后能真正归还或安全复用的独占物理字节。共享页、在途使用、arena 高水位不自动归还。

现有 `Parked::bytes / Chain::bytes` 更接近第一种。现有 `state_ledger` 已有计划值与 buffer 值对照，应在它外面补缓存与切换阶段，而不是把所有指标重新命名或重写。[E-SESSION][E-MEM][E-GPU]

未来池化再引入 `allocation_id` 去重和 `retired_bytes`。初始修复可以对当前独占 DeviceBuffer 做精确请求字节账，并另用驱动 free / 进程显存核验物理差额。未解释的部分列为 residual，不能强行分摊成 KV。

### 6.2 不重复计数的切换模型

定义：

| 符号 | 含义 |
|---|---|
| R | 目标移出、淘汰完成后，剩余 parked lanes 的字节 |
| T | target 虽已移出 lanes，但仍持有的全部字节：其 Parked + Chain checkpoint |
| C_A | active PrefixCache 已经持有的 prompt checkpoint 字节 |
| S | 本次新建 Parked 的字节：历史 KV + bkeys + 新 committed checkpoint |
| C_T | target 的 prompt checkpoint；已包含在 T 内，恢复后移回 active |
| C_next | 无 target 且 C_A 已转移时，新请求随后需要重建的 active checkpoint |
| B0 | 其余持久占用，不含上列对象；包括 active capacity、权重、scratch 等 |
| H | 对齐、未列出的已知临时项和测量余量；必须有依据 |

新 lane 的稳态费用为：

```text
L_new = S + C_A
R + L_new <= ParkBudget
```

capture 阶段新增分配只有 S：

```text
A_capture = S
M_capture = B0 + R + T + C_A + S
```

这里 **C_A 是已有对象的所有权转移；T 是尚未释放的既有目标。两者都不能又算成新增分配。**

如果淘汰已完成、target 仍存活时查询 `free_now`，驱动 free 已经体现 R、T、C_A：

```text
S + H <= free_now
```

此时给左侧再次加 T 或 C_A 会过度保守并重复计费。反过来，如果依据自己的对象总账计算总峰值，就必须显式保留 T，不能仅遍历 `park.lanes`。[E-API][E-SESSION]

### 6.3 capture 通过还不够：还要算下一阶段

无 target 的切换如果成功把 C_A 移入新 lane，新 active PrefixCache 之后会在 mark / prefilled 首次保存时重新分配 C_next。应单列：

```text
M_next = B0 + R + S + C_A + C_next + 该阶段新增 workspace
M_peak = max(M_capture, M_restore, M_next, 其他真实阶段)
```

有 target 时，C_T 通常通过所有权移动回 active；不要同时把它计为“已在 T 中”和“新申请 C_next”。如果本次保存 active 失败、C_A 仍留在 active，则新请求可能复用 C_A，不能照常再收费。

实际计划必须按**最终选择的分支**生成费用，不使用一个覆盖所有不互相重叠阶段的机械总和。图预热、惰性 snapshot、record 或新的 workspace 是否已存在，也应记录在阶段计划里。

### 6.4 去掉草稿 64 MiB 常量的估计歧义

当前 `park_bytes(n)` 明确是 estimate；草稿每份按 64 MiB 估算。它在某些配置可能保守，在其他形状未证明是上界。不要简单改成另一个固定数。[E-SESSION][E-DRAFT]

拟增最小接口：

```rust
// 以下均为设计草案，尚未实现。
struct ParkCost {
    snapshot_alloc_bytes: u64,  // S：新 Parked 的请求字节
    chain_transfer_bytes: u64,  // C_A：已存在，只改变归属
}
struct SwitchFootprint {
    remaining_lanes_bytes: u64,
    target_live_bytes: u64,
    capture_new_bytes: u64,
    next_active_ck_bytes: u64,
    extra_phase_bytes: u64,
}

GpuDraft::ring_bytes()
Checkpoint::device_bytes()
Session::park_cost(boundary)
Session::validate_unpark(parked, chain)
PrefixCache::settle_for_transfer()
PrefixCache::take_chain_settled()
PrefixCache::put_chain_settled()
```

`ring_bytes` 取真实 K/V ring 的 buffer 长度；checkpoint bytes 按所有 parts 相加；所有加乘用 checked arithmetic。`settled` 后的纯所有权转移尽量不再调用可能失败的设备操作。正式签名遵守现有借用和错误风格，无需强行采用以上名字。

构建完成后核对 `actual_new_state_bytes == planned_snapshot_alloc_bytes`，并再次核对实际 lane 费用。匹配失败属于账本缺陷，不能仅打印警告后悄悄越过预算。

### 6.5 推荐 switch 顺序

1. 查询 here / target 候选；只读查询使用借用 helper，不 clone hist / ck_prompt。
2. 预校验 target、功能组合、checkpoint 与边界。只有有效 here 才参与“是否优于 target”的比较，避免异常后过高估计 here。
3. settle 当前 host copy；失败按错误类别处理。
4. 形成费用计划，明确目标保护对象；若为方便先移出 target，guard 要能在首次写入前把它放回。
5. 分别满足稳态预算和阶段物理预算；仅淘汰未被保护的缓存对象。
6. 分配并完成新快照；全部成功后才 detach 当前 Chain 并发布新 lane。
7. 仅快照分配 OOM 时，允许跳过“保存当前 active”，继续恢复已经存在且已验证的 target。
8. 按第 5.2 节恢复 target；恢复成功后再发布 active Chain。
9. 无 target 的请求，保留已核定的后续 checkpoint / workspace 费用。
10. 记录 planned / actual / rejection reason，结束切换。

没有必要在首批承诺“任何错误都能恢复切换前 active 原样”。那要求额外完整副本。应承诺的是：**写入前的拒绝不损坏当前可用状态；写入后的失败不会以健康状态继续服务。**

### 6.6 共享与异步回收接入后的补充

当 HCX-05 或更后的路线引入共享：

- 按唯一 backing 求和，不按 lane 的 logical bytes 相加。
- 删除一个共享 manifest，实际回收可能为零。
- 逻辑引用为零但设备使用未结束的 allocation 进入 retired；完成前仍计费。
- 读取驱动 free 时，这些仍占用的字节已反映在 free 中，不能重复加一次。
- 只有形状/用途匹配且完成条件满足的池块可以抵扣新申请。
- VMM / arena 的 logical release 不降低 high-water 时，不能报告为“归还显存”。

当前没有异步 free 队列，本节是未来扩展契约，不是对现状的事故结论。

---

## 7. 容量计算：明确能省在哪里

### 7.1 以真实 trunk 几何为准

当前 release 几何为 10 个 QSA 状态，2 个 KV heads，head_dim=256；indexer 维度 128，每 4 token 压缩一个 block。FP8 的 K/V 各带一份逐 token、逐 KV head 的 f32 scale。[E-CONFIG][E-MEM][E-SESSION]

对 n>0：

```text
FP8_KV(n) = 10 × n × 2 × 2 × (256 + 4)
          = 10,400 × n bytes

BKeys(n)  = 10 × ceil(n / 4) × 128 × 4 bytes
History(n)= FP8_KV(n) + BKeys(n)
```

这是历史 payload，不含 GDN、PLE、draft ring、检查点、scratch、分配器对齐或 CUDA context。表内公式适用于当前 capacity 按 compress 对齐、且 `0 < n <= capacity` 的配置。零长度路径中，KV 至少分配一整行，bkeys 至少分配一个 f32 元素；任意 capacity 形状还要保留 `min(source_bkeys_len)` 截断。实际 parkable 排除零 token，通用预算仍须按真实布局函数处理边界。

| token 数 | FP8 KV，MiB | bkeys，MiB | 历史合计，MiB |
|---:|---:|---:|---:|
| 8,192 | 81.2500 | 10.0000 | 91.2500 |
| 32,768 | 325.0000 | 40.0000 | 365.0000 |
| 131,072 | 1,300.0000 | 160.0000 | 1,460.0000 |
| 204,800 | 2,031.2500 | 250.0000 | 2,281.2500 |
| 206,848 | 2,051.5625 | 252.5000 | 2,304.0625 |

这里 200K 特指 204,800 token。容量 206,848 是分配形状，不能与 prompt 长度互换。首版 parked 共享只影响停放历史，**active 的 206,848 capacity 缓冲仍存在**。

### 7.2 检查点单独计算

无草稿的 trunk 完整前缀 checkpoint 含：

- 30 份 GDN 递推矩阵：60 MiB；
- 30 份 GDN 卷积尾：2.8125 MiB；
- PLE 卷积：0.28125 MiB；
- 10 份 QSA raw tail 预留：0.0146484375 MiB；
- 主机侧 PLE history 等另计。

合计设备 payload 为 **63.1083984375 MiB**。草稿部分应按当前 buffer 长度再加，不能用权重的 Q8 精度替代 ring 的 f32 存储精度。prompt-end 与最终 committed checkpoint 可能都要持有；两者位置不同，不默认去重。[E-SESSION][E-DRAFT][D-STATE]

共享历史通常不能消除每个不同恢复边界的 GDN / PLE / draft checkpoint。预算模型必须说明共享了哪类数据，不报一个掩盖残余状态的“KV 压缩倍数”。

### 7.3 收益演示必须满足同源条件

假设两个 parked 分支**确实继承同一份已发布的 131,072-token 历史**，其共享前缀理论上可少存一份 1,460 MiB 历史 payload；但还要扣除 chunk 对齐、私有尾部、manifest、额外保留与工作区。

这只是条件算术，不是当前工作负载测量。两个独立会话仅有短 system prompt 重合时，收益可能很小；两个相同 token 的独立计算也不能直接按上述值算成可共享。

同样，HexCore group32 INT4 的约 6 bit/value 若套到该几何，200K KV payload 算术值约 1,500 MiB，比当前 FP8 2,031.25 MiB 少 531.25 MiB，尚未含实现对齐或质量成本。这个对比只用于纠正“4 bit 就必然比现有 FP8 省一半”的错误，**不构成引入 KV4 的立项建议**。[H-QUANT][E-MEM]

### 7.4 不再机械沿用旧 4 GiB 余量门

Q4-16 无 Park 的旧基线有 4,610 MiB 余量；后来的 Park 预算经授权使用其中一部分，归档峰值余量约 690 MiB。两者对应不同阶段和配置。[L-TASK][L-PARK]

本次候选应冻结自己的完整部署 footprint：模型资产、草稿、capacity、tmax、复用开关、图预热、Park、host marks，以及必要临时分配。安全余量 H 由同配置波动、最大未覆盖分配和回收行为决定。不能凭旧 4 GiB 门自动否决所有 Park 优化，也不能把“允许使用剩余显存”解释成无需过渡峰值管理。

---

## 8. 恢复契约：命中需要状态、来源和历史一起成立

### 8.1 最小身份，不先做通用 StateManifest 平台

首批在现有类型内补三个概念即可：

| 身份 | 覆盖字段 | 作用 |
|---|---|---|
| ComputeKey | 资产摘要、量化、adapter、ExecutionPlan、固定 T、数值配置、位置语义、草稿身份等 | 拒绝跨模型/跨数值语义恢复 |
| LayoutKey | 状态槽顺序、dtype、shape、stride、capacity / ring 几何、布局 ABI | 拒绝按错误布局解释字节 |
| Origin / Epoch | 来源 run、分支、有效边界、reset / backing generation、发布版本 | 证明依赖历史仍是当初那份内容 |

ComputeKey 与 LayoutKey 尽量复用现有已核验资产身份和计划信息，加载时计算；不在每 token 热路径重新哈希权重。实现先采用进程内不可伪造的拥有关系和版本化句柄，不急于支持跨进程持久化。

**身份相同只表示兼容，不自动证明独立运行的字节相同。** 对跨运行归并，还需要相同有效来源、严格内容比较或独立批准的兼容性合同。首版不接受“hash 一样，所以物理共享安全”这一跳跃。

### 8.2 一个有效恢复边界需要哪些数据

| 组件 | 必须成立的条件 | 失效时动作 |
|---|---|---|
| Token 链 | 与请求真实前缀逐 token 对应；位置、origin 一致 | miss |
| QSA FP8 | [0,p) 的 kc、vc、ks、vs 来自该分支的历史 | miss / 拒绝恢复 |
| bkeys | 已闭合组对应正确历史；有效长度明确 | miss / 拒绝恢复 |
| raw tail | p % 4 行，按实际 ring 模数恢复 | 拒绝缺项 |
| GDN | 每个 visit slot 的卷积与递推矩阵 | 拒绝缺项 |
| PLE | 卷积与 token history 同一边界 | 拒绝缺项 |
| DFlash2 | 全部 ring shape 和位置一致；旧 proposal bank 失效 | 拒绝缺项 |
| StateTxn | 没有 open step；p 等于可提交的恢复边界 | Busy / 拒绝 |
| 完成状态 | copy / map / host mark 已完成或建立了规定依赖 | Pending，不报完成命中 |
| Session 健康 | 未 poisoned，或本次正走可验证的恢复流程 | 不允许普通 continue |

Checkpoint 只保存可恢复边界的必要状态。未来如果省略某项，必须用“污染未保存区再恢复”的负控制证明它不会被读到，而不是依据变量名判断它像 scratch。

### 8.3 资源发布与 token 提交是两套职责

`StateTxn::commit(accepted)` 管 anchor/drafts 的消费；Park 保存、COW 或 VMM 切换管资源预留、复制完成、发布与回收。二者有依赖关系，但不能合并成一个抽象事务函数。

拟增资源状态流程可以很小：

```mermaid
stateDiagram-v2
    [*] --> Reserved
    Reserved --> CopyPending: 资源齐备
    Reserved --> Aborted: 分配失败
    CopyPending --> Published: 内容和依赖就绪
    CopyPending --> Aborted: 复制或校验失败
    Published --> Retiring: 逻辑引用归零
    Retiring --> Cached: 可保留且使用完成
    Retiring --> Free: 回收完成
    Cached --> Published: 身份有效的复用
    Cached --> Free: 淘汰
    Aborted --> Free: 安全清理完成
```

这只是生命周期说明，不要求建立跨模型框架。真实实现还需对清理失败保留不可用记录。逻辑引用数和 GPU lease 是两个独立维度；不要把 “Live + Leased” 当成互斥对象相加。

### 8.4 Loop 与 MTP 的扩展边界

本轮不得删除现有 `lw / mtp / open_step` 检查来“启用缓存”。未来重开时，需要按 ExecutionPlan 的每个 visit slot 分别定义状态，不按权重层号直接合并跨 pass 状态；不同 T / adapter 的 ComputeKey 也不得混用。

只有新 adapter、量化主干变更或既有计划的明确重开条件出现，才讨论 Loop checkpoint 和共享带来的部署价值。该项不进入 HCX-01～06 的默认投入。

---

## 9. HCX-03：先证明值得优化，再改存储

### 9.1 本次重新计算的真实样本

输入为固定台账版本的 `pk_park/pi_requests.jsonl`。过滤条件：

```python
phase == "worker"
and finish in ("stop", "length")
and "park" in row
```

得到原文件第 39～84 行，共 46 条。request ID 跨重启可能重复，日志缺少可靠 boot identity；本次仅按原始行统计，没有按重复 ID 把不同启动拼接。[L-TRACE]

| 指标 | 复算结果 | 能说明什么 |
|---|---:|---|
| prompt 总 token | 3,489,420 | 该过滤样本的输入规模 |
| reused token | 3,174,095，90.9634% | 已有前缀复用很有效；不是按请求计算的命中率 |
| continue / cold / mark / rewind | 38 / 8 / 0 / 0 | 该样本没有 marks 收益证据 |
| prefill 总时间 | 27.6549 s | 仅日志定义的 prefill |
| decode 总时间 | 32.3124 s | 不包含所有客户端与排队时间 |
| continue 中的 prefill | 24.2347 s，占 87.6324% | 大头是追加内容，单纯扩大历史缓存不能跳过新内容 |
| 16 次新增 ≥8,192 token 的 continue | prefill 21.9584 s，占全部 79.4014% | 支持当前 prefill 热点优化优先 |
| 8 次 cold 的 prefill | 合计 3.4203 s | 即使全消除也只是乐观上界，其中包含不可消除的首次请求 |
| 两次 unpark 首条输出 | 105.266 / 130.268 ms | 已有恢复路径很短；只有两个样本，不能据此报告 p95/p99 |
| 样本末尾 parked 字节 | 2,668,035,488 B，约占 3,400 MiB 预算的 74.8364% | 说明有驻留，不能单凭它认定已造成有害驱逐 |

上述 prefill + decode 合计约 59.9673 s，不是完整 job wall。新内容 prefill 若假设加速 10%，只对那 16 条就能省约 2.196 s；这仍是条件推算，用于优先级判断，不是新测性能。

`park_ms` 包含在 `begin_ms`，后者又进入 `first_ms`，不能三者相加。其他文档中的 74 条聚合可能与这些请求重叠，不得合并成“120 条独立样本”。[D-PREFIX][L-TRACE]

### 9.2 新增哪些观测才够决策

保持现有 request log 为入口，优先补一个版本化 schema，不建独立监控服务。新增字段分层：

| 类别 | 拟增字段 |
|---|---|
| 唯一身份 | schema_version、boot_id、worker_id、request_seq、event_seq、binary/profile/asset identity |
| 状态来源 | lane_id、origin_id、parent_origin、committed_before/after、restore_boundary、reset_epoch |
| 命中与拒绝 | here_valid、selected_source、reuse_reason、miss_reason、admission_reason、failure_stage |
| 费用 | snapshot_alloc、chain_transfer、target_live、next_active_ck、actual_lane、unique_backing、reclaimable、retired |
| 内容共享候选 | 同源 sealed prefix 长度、可验证共享字节、private tail 字节、可用 origin handle 是否失效 |
| 生命周期 | marks_dropped、可保留 marks 数、copy_pending、资源 release 确认 |
| 成本 | lookup、capture、restore、reset、prefill、CPU 提交、同步等待；同时写明包含关系 |

本次拟增诊断字段不额外记录原始 prompt、输出 token 或长向量，继续遵守部署的 `ASTRAL_REQUEST_LOG_TOKENS` 设置。当前引擎未设置该变量时仍默认记录生成 token IDs；若改变全局默认，需另列明确行为变更。新 origin ID 使用进程内编号；若用前缀摘要做诊断，不能把摘要误称为无敏感性，也不将其暴露为跨用户共享授权。当前单用户场景下 namespace 也应纳入设计，避免将来扩展时误用。

### 9.3 有界离线回放分三层

**层 A：可观测事实。** 用现有日志验证行数、时间口径、parked bytes 和已记录的 restore。现有日志没有完整同源身份与物理布局，缺失项输出 unknown，不能补成“可共享”。

**层 B：可实施策略。** 只使用到达当时可知的信息，模拟当前 stale/shortest 与候选策略；按真实物理预算、checkpoint 依赖和回收完成判断能否命中。需要相同输入事件和配置，并给出候选实际能执行的结果。

**层 C：理想上界。** 用全知未来访问计算上界时，明确标注 oracle。它只能说明最高潜力，不能作为线上策略预测。

拟增回放输出包括：baseline/candidate 的 cold 次数、避免的重算时间区间、恢复成本、峰值、驻留分支数、唯一共享字节、拒绝原因与缺失数据覆盖率。不要只用一个“命中率提升”汇总。

### 9.4 继续投入的判据

HCX-03 最多先做一个工程日的数据整理和 CPU 模型。只有下列至少一项被**实际负载证据**支持，才建议 HCX-04 / 05：

- 有反复出现的昂贵驱逐，且候选在同样物理预算下可避免；
- 同源可共享历史在同时驻留窗口中有实质规模，扣除开销后可改善驻留能力；
- marks 丢弃造成的长前缀重算有可观察实例；
- 恢复/切换已经成为关键等待，并有足够样本支持其占比。

若没有这些证据，保留正确性修复、计费与观测，到此结案。不能因为“代码有共享接口可写”就继续立项。

---

## 10. HCX-04：只在证据支持时保留 marks、调整淘汰

### 10.1 marks 保留的最小实现

当前 `take_chain / put_chain` 会丢 marks，并将 pinned buffer 留在复用池。保留 marks 后，多条 lane 会同时持有这些 host buffer，因此除了 VRAM 预算，还必须新增 pinned host 总预算。[E-PREFIX]

先考虑每个 lane 只带有限的最近 tail / end mark，数量参数先固定并离线比较，不直接保留全部网格 marks。实施条件：

1. 当前 copy stream 已完成，或所有权转移明确携带完成事件。
2. mark.pos <= parked.pos，token 前缀和 origin 对应；回滚后已覆盖分支不得保留。
3. 恢复 [0,mark.pos) 的 FP8 四平面及已闭合 bkeys。
4. 恢复 raw tail、GDN、PLE、draft ring；恢复后旧 draft proposal bank 失效。
5. 证明后续跨过未封口 indexer 组时，会先生成新 key 再读取该组；不能读取更晚旧分支的 key。
6. unpark 完整成功后，才为确属该历史的 marks 重绑 reset epoch。
7. mark 恢复占用 device checkpoint staging 后，原 `ck_prompt` 必须失效；同一 buffer 不能同时声称保存两个位置。
8. 全局 pinned 预算按唯一 buffer 统计 active marks、parked marks、空闲复用池及 DMA 尚未结束的退役对象。mark 回 pool 只转移归属，不减少 pinned 总量；真实解除页锁定并释放后才减少物理计费。PLE history 等普通 host 内存另计。当前 `PrefixCache::marks()` 既不含 pool 又包含普通 history 字节，不能直接当总 pinned 预算。

**查询入口也必须改。** 当前 `Chain::hit_of` 只比较 hist / prompt checkpoint。保留 parked marks 时，须根据该 lane 的有效 token 历史计算共同前缀，选择 `mark.pos <= shared` 且 `mark.pos < prompt.len()` 的有效 mark，与另外两类命中统一比较。候选有效性属于 parked 来源，不要求提前等于 active epoch；unpark 成功后再重绑，由 `PrefixCache::begin` 做实际 rewind。

**不能只把 `marks` 字段搬进 Chain，再批量改 resets。** mark 的 KV 依赖与恢复来源未成立时，改 epoch 会把无效状态包装成有效状态。完整 unpark 已恢复 mark 所需历史时，不必为每个 mark 再复制一遍 KV。

CPU 用例和真实边界回归通过后，再测“保留 mark 带来的重算减少 − 保存/恢复成本”。没有实际收益则继续丢 marks，保留日志即可。

### 10.2 淘汰依据先用边际回收量

当前 stale/shortest 足够简单，应保留为基线和回退。候选先使用可解释的低成本规则：

```text
保留价值 = 可估计的再次命中概率 × (冷重算成本 − 恢复成本)
驱逐收益 = 当前删除候选集合能够立即回收的唯一物理字节
```

缺少命中概率时，不引入在线学习控制器；固定概率或简单分桶即可，但要标明估计不可靠。冷重算成本来自相同配置和长度区间的观测，不用 token 数乘一个全局常数冒充精确成本。

共享后，单个 lane 的逻辑字节不等于驱逐收益。若多个 lane 共持所有页，单独驱逐其中一个可能回收零字节。候选数量很少时可有界枚举集合，例如最多 8 个候选的组合；超限退回基线或有界贪心。不能因分母为零而死循环，也不应开发通用 knapsack 服务。

### 10.3 历史压缩后的旧会话

归档样本中，180K 主会话压缩后旧 lanes 仍驻留，说明可以研究生命周期提示，但没有直接证据表明它已经挤掉了更重要的缓存。

只有收到明确的分支结束/摘要成功且旧分支不再需要的生命周期信号，才能提前退休对应缓存。单凭“新 prompt 更短”不能判定旧分支永久失效；用户可能返回旧会话。首版可以只降低候选优先级并观察，不能修改用户输入、重排 tool 历史或另建 Context Engine。

---

## 11. HCX-05：先共享 parked 历史，保留 active 连续缓冲区

### 11.1 首版目标与边界

**目标：**减少多条停放历史或重复停放中，来自同一已验证计算来源的重复存储；评估因此减少的驱逐、拷贝和等待。

**首版结构：**

- active `QsaKv`、FP8 kernel 地址计算、CUDA Graph 参数保持原有连续布局。
- parked 的不可变历史从独占完整数组，改为持有少量不可变 extent 引用，加私有尾段。
- GDN / PLE / raw tail / draft checkpoint 保持独立完整副本。
- unpark 仍把历史复制回 active 连续缓冲区。
- 写入只发生在 active 私有缓冲区，已发布 parked extent 不再改写。

这一步**不需要在 QSA 热路径实现 GPU COW**。COW 是未来 active 也映射共享页时才需要的机制。把二者分开，可避免为了一个容量试验先改所有 attention kernel。

### 11.2 最小数据结构

以下为拟增草案，不是已有 Rust API：

```rust
struct ExtentHandle {
    id: u64,
    generation: u64,
}
struct HistorySpan {
    tokens: Range<u32>,           // 逻辑绝对位置
    source: ExtentHandle,
    source_row_offset: u32,
}
struct ParkHistory {
    spans: Vec<HistorySpan>,
    boundary: u32,
    origin: OriginId,
    compute_key: ComputeKey,
    layout_key: LayoutKey,
}
struct HistoryExtent {
    // 持有实际各 QSA 平面的 buffer；元数据描述每个平面的范围。
    // 不把 token span 长度直接当成每种平面的字节长度。
    payload: ExtentStorage,
    source_origin: OriginId,     // 发布后不可变的内容来源
    publication_version: u64,
    valid_tokens: Range<u32>,    // 内容所属的有效绝对 token 区间
    storage_token_start: u32,    // KV 存储行 0 对应的位置；bkeys 另按组推导
    published_boundary: u32,
    allocation_ids: Vec<AllocationId>,
}
```

初始实现可放在 `qwen4/session/park.rs` 子模块，保留现有私有字段访问；这是拟增文件。只把不依赖 GPU 的费用/区间运算放 `memory.rs` 或小型纯模块。暂不新增通用 page manager crate。

生命周期元数据必须分开记录：

- manifest 的逻辑引用；
- copy source / destination 的在途 lease；
- cache 自己保留的可回收内容；
- 可执行状态的发布版本。

Handle generation 不等于 reset epoch。前者防止物理 ID 复用后的旧引用命中；后者约束模型历史是否仍对应同一 Session 运行。

`ParkHistory.origin` 是当前分支身份，每个 extent 另持不可变内容来源、发布版本和有效绝对区间。一个 manifest 可以引用祖先前缀和当前分支的新尾部；合法性来自明确继承关系和未覆盖的区间，不要求所有 origin ID 字面相等。首版用最小 fork/继承边界记录即可，不新增全局分支 DAG。恢复只重绑 active epoch，不改写 extent 的来源。

### 11.3 先做粗 extent，避免小页 copy 风暴

首版优先共享一个或少数**已完成的历史 extent**，再追加私有增量，暂不把 200K 全文机械切成 32/64-token 页。

一个可实施的起点：

1. 第一次 park 仍产生现有量级的一组连续 QSA arrays，登记为只读 history extent。
2. unpark 结束后，可在同一 Park 物理预算内把旧 extent 留作可回收内容。
3. active 仅保留弱 origin 标签；标签不隐式保活显存。下次 park 时，generation 校验与取得有效引用必须相对于淘汰不可分割，不能先验 ID、允许回收、再加引用。当前单 worker 可通过串行控制流程实现，无需为此新增锁。
4. 若 [0,p0) 仍由该来源证明且未被覆盖，只保存 p0 之后的新历史。
5. 一旦来源已回收、identity 不匹配或分支写入破坏对应关系，该段退回实际复制，不能按 token hash 猜测来源。

该起点对反复返回同一长主会话也可能减少重复保存，不要求先实现并发模型执行。但旧 extent 被保留期间仍占预算；不能把复活池描述成免费缓存。

**粗 extent 的代价：**若只借用一个大 allocation 的部分区间，整个 backing 可能仍被保留。实际节省按 allocation 计，不能按视图长度虚报回收量。必要时再比较 1K / 4K / 16K token 等离线切分候选。

给恢复设段数上限：先评估每平面最多 8 个 extent 的有界原型，并记录真实 memcpy 提交数。超过上限可以选择预算已批准的合并，或退回独占 Park；回退本身的双份过渡内存必须进入 HCX-02。不能为了减少段数无预算地创建一份全长副本。

10 个 QSA 状态、FP8 四平面再加 bkeys，共涉及 50 个增长平面。若 4K 切片产生约 50 段，再按每平面发 copy，可能出现约 2,500 次提交。这个数量是方案几何推算，不是当前代码实测，足以说明粗 extent 与提交合并必须先评估。

### 11.4 封口、indexer 边界与来源失效

“可共享”至少满足：

- 所有来源 token 已提交，未处于 speculative provisional 区；
- extent 内容已完成，且不会再被原地修改；
- ComputeKey / LayoutKey 兼容；来源相同或有明确继承关系，且共享区间的来源证明有效；
- 截断、rewind 后写入、失败的部分写入及 speculative 写入，均按实际受影响区间撤销 active 来源证明；仅恢复 token 边界不能自动重新证明旧来源；
- 完整 indexer block 的共享边界按 compress=4 对齐。

例如来源边界 n 不是 4 的倍数，初版可将共享历史结束点取 `p0 = floor(n / 4) * 4`，剩余最多 3 行放到私有尾段中复制。对于 bkeys，只把已闭合组作为有效共享内容；当前分配中多出来的 ceil 行不能因为“有 buffer”就当成完成的 key。

原有大 allocation 可能仍包含这几行尾部，物理账按整个 backing 收费；逻辑 manifest 只能引用已声明的有效范围。最后的 raw tail 仍由该 lane 的 checkpoint 恢复。

独立运行产生的相同 token 前缀，首版不做物理归并。若以后要做，必须单独比较 FP8 payload、scales、bkeys 及完整数值来源；哈希仅做候选索引，不能取代有效范围和内容校验。

### 11.5 capture / restore 的发布顺序

**capture：**

1. 冻结 committed 边界，只读计算 checkpoint 与历史布局；此时不先分配完整 checkpoint。
2. 校验可继承 origin 段，并以相对于淘汰不可分割的操作取得有效引用。
3. 计算 checkpoint、新增历史、在途来源和后续阶段的完整峰值，先取得预算预留。
4. 预算成立后才实际创建 checkpoint，分配私有历史区间。
5. 复制必要 KV 四平面及 bkeys。首版沿用现有 Park 的同步完成方式，不能把 enqueue 成功当成内容成功。
6. 确认 copy/sync 成功，核对 actual bytes 和完整 manifest。
7. 全部成功后一次发布 manifest + checkpoint + token 链。
8. 失败时按错误类型清理候选引用和分配；不发布可命中的半成品。未来异步版若存在，必须单独表示 Pending，读取者等待完成并处理失败，不能直接作为普通命中返回。

**restore：**

1. 预检所有 extent generation、shape、identity、checkpoint，以及逻辑覆盖和绝对位置映射：共享 spans 与私有尾段须恰好覆盖 [0,p)，有序、无空洞、无重叠；每个源范围必须落在已发布有效区间，checked 的 offset+length 不越界；源绝对 token 位置与目标逻辑位置一致。KV 四平面覆盖 [0,p)，bkeys 验证已闭合组 [0,floor(p/4))，未闭合尾部由 raw tail 与后续计算处理。各平面偏移独立按布局推导，不能共用一个未转换的 token offset。
2. 为全部来源建立 copy lease，避免最后逻辑引用删除时被复用。
3. active 置毒；按 plane 与 logical offset 复制到连续数组。
4. 恢复完整 checkpoint；清除旧 proposal bank；提交 epoch / pos / txn。
5. 完成后发布 active Chain，再释放 lease。
6. 被移出的 target 历史可回收保留或释放，但无论哪种都按物理预算记账。

跨流完成条件优先复用现有 join / event，不默认每次使用全设备同步。第一轮资格验证可以保守同步来证明正确性，再比较减少同步是否值得；两者分别报告性能。

### 11.6 HCX-05 的继续与停止门

先冻结目标 trace 集合、预算和指标，再运行。建议继续条件为以下之一：

- 在相同总物理预算下避免一种**已观察到、重复出现**的昂贵驱逐/冷重算；
- 扣除对齐、retained cache、元数据、私有尾部和临时峰值后，目标 parked 集合的唯一物理占用至少下降约 10%，且确实改变可驻留能力；
- 同配置端到端工作负载达到既有约 3% 的收益门，并通过正确性与回归检查。

这些是提案门槛，不是现行台账的新硬规定。开始前可按目标负载冻结更合适的门；运行后不得改口只挑有利指标。

没有达到预先冻结的任何容量或端到端收益门，就停止：例如只有理论 token 重合、copy 提交抵消收益，或正确性依赖已扩展成大范围重构。仅声称容量收益时，必须证明唯一物理占用下降或驻留能力改变；若通过保留 allocation 避免反复 capture，峰值不变但端到端确有收益，也可按预定时延门判断。allocator 调用变少本身不构成收益。

---

## 12. HCX-06：VMM 与软件分页的资格比较

### 12.1 三条路线放在同一张表中比较

| 路线 | 主要收益来源 | 改动面 | 不能提前承诺 |
|---|---|---|---|
| A：parked 共享，active 连续 | 减少停放重复，可能少驱逐、少重复 capture | Parked 存储与资源账本；QSA 热路径不变 | 不消除 active 副本，unpark 仍有拷贝 |
| B：局部软件分页 QSA | 更细逻辑块；active 与 parked 可共用历史 | FP8 store/read、页表、indexer 接口、COW、Graph 生命周期 | 指针间接访问和 kernel 访存不退化 |
| C：VMM 共享 / remap | 连续 VA 下共用物理历史，可能减少 active 重复 | 物理 handle、mapping、权限、COW、事件、错误恢复、QsaKv 所有权 | remap 比 D2D 快、粒度足够小、现有 Graph 自动安全 |

先完成 A 的价值判定。若 A 已满足目标，就停止。只有 active 重复或恢复拷贝仍是实际瓶颈，才选择 B 或 C 的最小实验；不同时重写两条路径。

### 12.2 VMM 的接口约束

NVIDIA 12.8 与本次在线 13.5 文档都区分 MINIMUM 与 RECOMMENDED；`cuMemMap` 的 offset 目前仍要求为 0，映射后还需设置访问权限，解除映射须对应原先完整映射区间。实际支持与粒度取决于设备、驱动和 allocation prop，必须查询。[N-VMM12][N-VMM13]

由此产生的工程约束是：不能先申请一个大 handle，再假定可把任意内部子页独立映射、回收或替换。减少 mapping 调用与细粒度回收之间需要取舍。当前 `VirtualRange` 的每次增量一个 handle、仅 high-water 增长，也不能直接提供所需语义。[E-VMM]

多个 VA 指向同一物理内容时，流/事件顺序和 alias 可见性仍需保证；固定 VA 也不自动管理 Graph 访问期间的 remap 生命周期。[N-ALIAS]

本方案因此要求：共享页发布后不可变；写入前由调度显式分离；所有访问完成后才允许换 mapping；新权限和内容就绪后才启动下一次计算。只读权限不是自动 COW。

### 12.3 同一物理粒度在不同 FP8 平面上覆盖的 token 数不同

以下 64 KiB 和 2 MiB 是**几何示例，未实测本机返回值**。

| 每个 QSA 状态的平面 | 格式/平均字节每 token | 64 KiB 覆盖 token | 2 MiB 覆盖 token |
|---|---:|---:|---:|
| kc | FP8，512 B | 128 | 4,096 |
| vc | FP8，512 B | 128 | 4,096 |
| ks | f32 scale，8 B | 8,192 | 262,144 |
| vs | f32 scale，8 B | 8,192 | 262,144 |
| bkeys | 平均 128 B；精确按 ceil(n/4) | 512 | 16,384 |

同一个“4K-token 页”不能同时表达全部平面的物理映射单元。2 MiB 下，每个 scale 平面的 200K 数据甚至不到一页，分支后追加容易使整个 scale 平面成为私有尾页。

可以比较“payload 共享、scales 私有”，不必强迫全部平面在同一 token 位置共同整页封口。否则 scale 会把共同边界拖到 262,144 token，制造不必要限制。

### 12.4 碎片与调用次数都要算

假设 50 个平面分别按粒度取整，不额外 padding：

| n | 有效历史 MiB | 64 KiB 分配 MiB | 2 MiB 分配 MiB |
|---:|---:|---:|---:|
| 128 | 1.4258 | 3.1250 | 100.0000 |
| 8,192 | 91.2500 | 91.2500 | 140.0000 |
| 100,000 | 1,113.8916 | 1,116.2500 | 1,180.0000 |
| 204,800 | 2,281.2500 | 2,281.2500 | 2,300.0000 |

这张表是独立布局算术，不能拿来报 VMM 现网占用。它说明：

- 大历史的尾部碎片可以不大，但极短 chunk 的逐平面 allocation 可能极浪费。
- 若每个物理粒度一 handle/mapping，200K 示例约需 1,150 个 2 MiB 单元，或 36,500 个 64 KiB 单元。
- 更小粒度降低碎片，同时可能放大 driver 调用、mapping 元数据与切换尾延迟。
- 合并大 mapping 又会限制局部替换/回收，不能同时取两种方案最有利的数值。

### 12.5 如果 active 共享，必须补真正的 COW

COW 必须在任何写入之前完成，**包括 verify 写入的 provisional 行**，不能等 accepted 后再处理。若新行与已提交前缀在同一共享物理尾页中，应先保留源并创建私有页，再启动原有写入。

最小操作协议：

1. 从即将写入的逻辑区间推导各平面受影响的独立完整 mapping 单元。
2. 对共享尾页取得源 lease，先预算新旧页并存、临时 VA 和 mapping 元数据。
3. 创建新 handle，映射到临时 VA，先设置临时 VA 访问权限，再按生产者依赖复制旧内容；不能向尚不可访问的新映射发 copy。
4. 等待复制完成，以及目标 VA 的全部既有访问结束；包含 QSA Par 和相关 copy stream。
5. 解除目标旧的完整 mapping，将新 handle 映射到目标 VA，重新设置目标 VA 权限。临时 VA 的权限不会自动传给目标 VA；失败时恢复旧 mapping 也须重新设置权限。
6. 所有平面切换和权限均成功后，才发布新的 active 映射并允许下一次计算。清理临时别名的时机必须有明确访问完成条件。
7. 运行 prefill / verify / decode。reject 仍由现有 StateTxn 与后端恢复规则处理；不能因尾部不可见就忘记物理共享约束。
8. 逻辑引用和设备 lease 归零只代表可以进入回收流程。所有相关 VA mapping（包括临时别名）解除、所持 CUDA handles 释放后，才能认定物理分配已归还。若保留作缓存，继续按 backing 计费。

多平面的 remap 不是一个原子 CUDA 调用。中途失败时，active 必须保持不可执行，候选 mapping 记录要完整保留；只有回滚映射或重新建出已验证状态后才能继续。目标不是假装 driver 支持整组原子切换。

### 12.6 资格微实验与投入上限

HCX-06 最多先给 **2 个工程日设计/原型 + 1 个现有短 GPU 窗口**。不因候选理论优雅自动延长。

必须测量：

- 本机支持位、MINIMUM、RECOMMENDED、driver/runtime、allocation prop；
- 真实 40/50 平面，包含短分支、200K 长前缀和私有尾页；
- create / map / set-access / unmap / release 的 CPU 时间和全流程 wall；
- mapping 数量、COW bytes、有效/物理字节、碎片、待释放量；
- 同一 Graph 在 A/B 前缀之间切换，所有辅助流结束关系；
- 跨页 prefill、verify 部分接受/全拒绝、append、rewind 和再次切换；
- 相同字节与流依赖下的 D2D restore 对照。

单 buffer remap 快于 memcpy、固定地址不变化、或 CPU mock 通过，都不足以准入整机部署。需要同负载端到端收益或明确容量档位改善，并且新增维护成本可接受。若必须重写大量 QsaKv 所有权、Graph 与分配系统才能完成资格验证，先停止并重新估算，不把两天实验变成无限期底层重构。

---

## 13. 暂不扩展的方向与重开条件

| 方向 | 当前决定 | 重开条件 |
|---|---|---|
| 全量 host / SSD 分层 | 不进入默认实施 | 明确的长期驻留缺口且 GPU 缓存策略已不足；包含真实传输、pinned RAM 和磁盘开销的收益证据 |
| GDN / KV 有损量化 | 与本计划分离 | 原质量合同允许的新立项；完成模型与长上下文验证 |
| 全局跨会话 token-hash 去重 | 首版不做 | 来源身份、数值兼容与内容校验已闭合，且独立计算重复占比足够 |
| 在线自适应缓存控制器 | 不做 | 简单固定策略已被真实 trace 证明不足 |
| 多 active 并行解码 | 不做 | 用户工作负载明确需要并行，完整吞吐/延迟/容量合同另立 |
| Loop + Draft / 跨 pass 共享 | 保持现有限制 | 新模型/adapter 或原计划重开，证明部署价值与每槽状态语义 |
| HexCore attention、persistent kernel | 不移植 | 目标形状/精度真正匹配，且本机热点占比支持 |
| 新建 Context Engine | 不属于任务 | 不在本方案范围 |

即使用户有 64GB RAM，pinned buffer 也不是无成本容量。host 分层必须限制 pageable / pinned 各自预算，并计入已有大模型文件映射和系统负载；不得根据“RAM 足够”跳过运行时测量。

---

## 14. 验证设计：CPU 证明控制流，GPU 证明真实状态与收益

### 14.1 先扩展现有 oracle

`astral-kvcache` 已有独立 recurrent fold oracle 和负控制；模型层已有 `TxnFault`，不要另起一套与其重叠的验证框架。[E-TXN][E-SESSION]

新增两类参考模型：

1. **费用参考模型。** 用显式对象集合和分阶段存活图计算唯一 backing / 新分配，不调用被测 `park_cost`。否则只是同一公式自证。
2. **内容参考模型。** 每条逻辑序列独立拥有简单字节数组，编码层、平面、分支、位置等；被测共享实现可复用物理 extent，但每次逻辑读取必须与独立数组相同。

模拟事件由测试显式控制完成/失败，允许切换、淘汰、copy 完成交错。以固定 seed 复现，并将最小失败序列转成永久回归。无需在 CPU 阶段假装模拟 CUDA kernel 的数值误差。

### 14.2 每步必须检查的不变量

| 不变量 | 防止的错误 |
|---|---|
| committed / open step 满足 StateTxn，恢复 p 与实际状态一致 | 丢 anchor、错误 accepted、越界恢复 |
| 每个 manifest 引用的 generation 都有效 | 物理 ID 回收后的 ABA 错误 |
| 逻辑 refcount 等于所有有效 manifest 的引用次数 | 丢引用、重复释放、不可回收泄漏 |
| lease 独立计数；lease 未结束不能复用来源或目的 allocation | copy 尚未完成就复用内存 |
| 已发布 shared 内容不可写 | 分支互相污染 |
| Published 必须具备全部依赖与完成条件 | 只有 metadata 完成就命中 |
| poisoned 不可走普通 continue / execute；成功 reset 可恢复 cold | 失败后用半旧状态执行 |
| 已有对象转移不进入新增分配，新对象不漏计 | 双计 checkpoint、漏计 target |
| payload、unique backing、reclaimable 分开且差异可解释 | 账面节省冒充物理节省 |
| 查询不修改可运行状态，也不 clone 长 token 数组 | 只读操作的隐式成本与副作用 |

生命周期集合如 Free / Reserved / Published / Cached / Retiring / Quarantined 可互斥核对；refcount、lease、索引引用是附加维度。不要把它们当互斥集合重复求和。

### 14.3 固定故障种子

| 场景 | 必须得到的结果 |
|---|---|
| ring 第 1 / 中间 / 最后一次分配失败，再重试 | 不留下被当完整保存的短向量 |
| ring 数量正确但单项长度不符 | 写入前拒绝 |
| reset 中途 zero / sync 失败 | 保持 poisoned；旧 hist 不命中 |
| host-copy settle 首次 sync 失败，再次 settle/移交 marks | 不误报已完成，不将未确认完成的 buffer 归入可复用池 |
| reset 前存在 open step | 允许执行清空恢复；不能因事务未结束而禁止恢复 |
| unpark 的 also 位置越过最终边界 | 首次设备写入前拒绝 |
| target 移出 lanes 后，active 保存需要额外空间 | target 仍进入过渡总账 |
| active checkpoint 转入 lane，无 target | 下一次 checkpoint 分配被预留 |
| allocation 失败但 target 已存在 | 若错误仅影响新快照，允许跳过保存 active 后恢复 target |
| set-access 失败，再次 map 同样大小 | 不能因高水位已变而误报成功 |
| A 释放→同 ID 给 B→旧 A handle 查询 | generation 拒绝旧内容 |
| 两分支共享→一方追加/回退 | 另一方逻辑内容逐字节保持 |
| 最后 manifest 引用消失、copy lease 尚在 | 数据仍存活，不进入可复用池 |
| 强制摘要碰撞/不同 ComputeKey | 不误合并独立内容 |
| checkpoint 存在但其历史 extent 被回收 | 返回 miss，不能恢复半个模型状态 |
| 请求仅匹配 parked mark，不延续 hist / ck_prompt | 能选中该 lane，unpark 后走有效 mark rewind |
| A 前缀→B 尾部→rewind 到前缀内→写 C→再次 park | 仅共享来源证明仍成立的区间；旧 B 与新 C 不冒充 A |
| 正确 handle 配错 source offset、缺段、重复段或超出发布范围 | 第一笔 active 写入前拒绝 |
| 未闭合 ceil bkey 行被标成有效共享内容 | 预检拒绝，不借助长度相同绕过语义 |
| copy / map / cleanup 连续失败 | 保存原错误和清理错误；不发布成功，不清毒 |
| 共享对象单独驱逐回收零字节 | 淘汰策略终止且不虚报 freed |
| 缓存关闭或来源标签已失效 | 正常走独占/冷路径，不留下不可达持有者 |

未来 B/C 路线才额外要求真正 COW 的 allocate→copy→publish 故障序列；A 路线不应为了测试 COW 被迫先实现它。

### 14.4 GPU 集成按改动面分层

**HCX-01 / 02：**重点跑原始复制式 Park、错误后恢复和精确费用，不重跑所有不相关量化研究。

**HCX-04 / 05：**在相同计算 schedule 下比较旧路径与候选的有效 FP8 bytes、scales、完整 bkeys、GDN/PLE/draft 状态和后续输出。诊断 hash 用于定位，失败时保留按 plane / layer / position 的差异；不能只比较最终 greedy token。

**HCX-06：**增加真实映射、Graph、多流与写入边界回归；CPU mock 不能代替驱动资格验证。

建议的最小场景矩阵：

| 维度 | 覆盖点 | 主要理由 |
|---|---|---|
| 上下文 | 8K、32K、128K、204,800 | 既有容量档与长历史行为 |
| indexer 边界 | p%4 = 0/1/2/3；raw ring 回绕 | 未封口 key 与恢复尾部 |
| extent/page 边界 | 边界−1、边界、边界+1 | 私有尾段和跨页写入 |
| verify | 现有 k=1..7 与全部 accepted；GPU 选代表宽度和每种极端接受 | 保留既有 oracle，聚焦全拒绝、部分接受、全接受 |
| 生命周期 | A→B→A，A→B→C→A，rewind 后分叉，压缩后新前缀 | 历史归属、驱逐与来源失效 |
| 模式 | 无草稿 / 当前 DFlash2；Graph / eager 对照 | 不同状态量与设备访问关系 |
| 资源 | 恰好够、差一个分配、target 很大、checkpoint 缺失 | 准入与后续分配 |
| 回收 | 来源保留、来源已回收、多个 lane 共持 | 实际边际回收 |
| 数值来源 | 当前 profile 内复制；旧 profile / 不同来源拒绝 | 防止缓存跨语义误用 |

不做所有维度的盲目笛卡尔积。先用 CPU 覆盖组合逻辑，再选择能暴露每种设备风险的最小代表集。每个真实失败必须缩减成固定回归，避免扩大测试却不解释根因。

### 14.5 严格区分复制位等与冷重算数值差异

A 类缓存存储改造应保证：**相同来源状态、相同后续计算 schedule，恢复的有效字节与后续行为不因存储机制改变。**

以下对照不能混为一谈：

- 同一状态保存/恢复前后：应严格位等。
- 同一 numerical profile，冷 prefill 与多轮增量 prefill：已有 P1 算术路径差异，不能要求它们天然逐位相同。
- 新 kernel 改变归约顺序或 launch 划分：若改变数值，必须走既有 B 类质量门，不以“只是分页”为由免除。
- 历史旧构建与当前 HX39：不同构建不能只看 token 相同就宣称底层状态完全一致。

对全长状态比较只读**定义为有效**的区域。超出 committed 的旧尾部、未完成 bkey 的预留空间，不应被当成可执行状态进行无意义 hash 比较；但必须通过污染这些区域的负控制证明它们不会被错误读取。

### 14.6 性能、峰值与采样口径

同一候选构建先证明 feature-off 与部署对照可解释，再用该构建内开关做单变量配对。记录完整输入身份、资产、有效 env、二进制、driver、boot、生成长度和 clamp 行为。

- 分开报告 cold first output、恢复首条输出、lookup/capture/restore、prefill、decode 和 job wall。
- 同时报告 payload 计划/实际、唯一物理分配、进程显存峰值和驱动 free；采样工具可能漏掉短峰值，不能只依赖低频 nvidia-smi。
- 成对交替或随机顺序运行，控制预热、图 capture 和温度状态。相同请求多轮重复按任务/boot 组织，不把 token 当成独立样本。
- 台账已出现同一臂两遍差 3.4% 的情况；小于波动的差异应报告不确定，不能挑最快一轮。
- 样本少时报告原始值、范围和中位数。两次 unpark 不支持 p95/p99；尾延迟需要相应样本量。
- 正确性修复不要求性能获益，但正常路径不能出现未经解释的退化。可在窗口前冻结约 1% 的退化保护目标；测量精度达不到就标不确定，不能无限加样本直到“显著”。
- 共享/映射改造按既有约 3% 端到端收益门，或明确的容量/避免驱逐目标判断。不能用空载微基准替代应用收益。

200K prompt 的 max_tokens 要符合真实容量。以 capacity=206,848、k=7 且保留 k+2 为例，204,800 prompt 的输出剩余约 2,039；性能比较必须避免一臂被 clamp 后少生成而显得更快。[D-PREFIX]

当前台账记载 `qwen4-gpu` trace 在生产配置报过非法地址，该路径不是生产推理路径。先采用已验证的 HTTP/CLI 测量入口；不能为了本计划直接运行已知异常的 trace 并把其时间用于准入。[L-TASK]

---

## 15. 实施拆分、投入上限与回退

### 15.1 文件落点与提交边界

| 提交 | 主要改动位置 | 必须随提交交付的证据 |
|---|---|---|
| C01：ring 失败原子性 | `qwen4/draft.rs`、`session.rs` 检查点发布 | allocation 失败后重试的最小回归；shape 完整性 |
| C02：Session 失败关闭 | `qwen4/session.rs`、`api/qwen4engine.rs`，必要时利用现有 `AstralError::Cuda` | reset/open step、unpark 预检、host-copy 完成标志、fatal Backend 执行门与 cold 恢复分流 |
| C03：VMM map transaction | `gpu/vmm.rs`；最小局部驱动调用测试适配 | SetAccess 及 cleanup 失败 mock；正常路径资格结果单列 |
| C04：Park 精确费用 | `qwen4/memory.rs`、`session.rs`、`api/qwen4engine.rs` | S/C_A/T/C_next 对账、target 保护、actual 对照 |
| C05：借用式 hit 与日志 | `PrefixCache / Chain`、现有 request log | 不 clone 长数组的查询；schema 与包含关系说明 |
| C06：回放与决策记录 | 现有 lab 工具目录中的拟增分析脚本/报告 | 原始输入定位、过滤行数、unknown 字段、可实施策略与 oracle 分开 |
| C07：条件 marks / 淘汰 | `PrefixCache / Chain / Park` | host 预算、来源/epoch、真实命中收益 |
| C08：条件 parked extents | 拟增 `qwen4/session/park.rs`，现有 memory/测试 | 有效内容 oracle、generation、lease、唯一 backing 和端到端结果 |
| C09：条件 VMM 资格实验 | 独立实验入口；必要的最小 gpu 接口 | 40/50 平面全流程成本、Graph/多流正确性、与 D2D 的决策报告 |

完整路径前缀分别为 `crates/model/src/`、`crates/api/src/`、`crates/gpu/src/`；lab 在 `CodexGame/docs/inkling-4090-lab-v3.0/tools/q4/`。C06 及以后新增文件名由实施时按现有约定确定，本文没有创建这些文件。

不要为了分模块先大规模搬动 `session.rs`。C01～05 可以原位做最小变化；只有 C08 的存储逻辑规模确有需要时再抽私有子模块。

### 15.2 时间盒是止损条件，不是完成承诺

| 工作包 | 估算投入 | 进入下一步的条件 |
|---|---:|---|
| HCX-01a ring + HCX-01b reset/unpark | 1.5～3 工程日 | CPU 失败回归闭合，Backend fatal 行为明确 |
| HCX-01c VMM 小修复 | 0.5～1 工程日 | 局部 mock 可做，不为测试重写全部 driver 层 |
| HCX-02 计费与借用 hit | 1～1.5 工程日 | 公式与 actual 对齐，过渡/后续分配无漏项 |
| HCX-03 日志/旧样本回放 | 0.5～1 工程日首轮 | 得到是否值得共享的报告，缺失项不伪造 |
| HCX-04 marks/淘汰 | 1～2 工程日资格原型 | 真实 miss/驱逐证据支持 |
| HCX-05 停放共享 | 先最多 3 工程日原型 | 前述正确性基础已完成，能达到预先冻结的价值门 |
| HCX-06 VMM | 先最多 2 工程日 + 1 个短窗口 | A 路线仍有明确缺口，资格实验足以决定去留 |

这些不是所有条目相加后的一次性开发承诺。建议首批按**最多约 5 个工程日**控制，优先闭合 ring、reset/unpark 和 Park 费用；若驱动测试适配或日志接入超出估算，拆出未完成项并说明原因，不自动吞掉主线性能开发时间。

正确性修复达到明确可验证边界后即可结束，不必凑齐全部候选功能。条件阶段超时且仍无法说明容量/应用价值，就写 NO_BENEFIT / DEFERRED，并停止扩大设计。

### 15.3 现有检查入口与拟增检查的区分

下面是当前仓库中已有目标的检查入口，需在引擎 checkout 且 Rust 工具链满足 workspace 声明后执行；**本文没有运行这些命令**：

```bash
git rev-parse HEAD
cargo test -p astral-kvcache
cargo fmt --all -- --check
```

`astral-api` 的现有单测可作为 API 修改后的回归入口。新增故障测试和 GPU 测试必须在实现后明确目标名，再纳入对应脚本；不能在文档中提供尚不存在的“验证成功”命令。已有 GPU selftest 的历史 776/0 也不能自动转移给新构建。[E-ROOT][E-TXN][L-TASK]

### 15.4 启用与回退

- C01～04 的错误语义修复与新缓存策略分开提交，避免一个共享实验失败时必须撤回安全修复。
- 新策略/extent/VMM 默认关闭，先离线模拟，再在隔离实验进程启用。
- shadow 模式只做有界元数据判断，不后台保存完整 GPU 副本，也不产生无预算的 pinned host 缓冲。
- A 路线恢复成旧行为的最简单方式是停止发布新共享条目，等待当前 copy 完成后清空候选池，再重新创建独占缓存。是否支持进程内切换需实际实现并验证；首版可以只支持重启生效，不能宣称现成热回退。
- B/C 路线若改变 active backing，退出必须恢复可用连续布局和完整状态，通常需要实验进程重建。不能仅关闭一个环境变量就假定已有 mapping 自动安全。
- 出现 fatal CUDA 错误，禁止继续执行同一已损坏 Backend；已确认的恢复/重启路径与请求错误返回要分别验收。

首批不修改生产脚本、不自动重启服务。后续若进入实施，先提供具体候选提交、配对结果和回退对象，再按既有项目发布方式处理。

---

## 16. 验收回执模板与最终决策

### 16.1 每个工作包的回执字段

```yaml
proposal: HCX-xx
status: NOT_RUN | PASS | FAIL | NO_BENEFIT | DEFERRED
source:
  engine_commit: ""
  ledger_commit: ""
  binary_sha256: ""
  assets_and_effective_profile: ""
scope:
  changed_files: []
  behavior_changed: ""
  arithmetic_changed: false
validation:
  cpu_model: ""
  negative_controls: ""
  gpu_integration: "NOT_RUN"
  workload_and_boot_ids: []
memory:
  payload_planned_bytes: null
  payload_actual_bytes: null
  unique_backing_peak_bytes: null
  process_peak_bytes: null
  capture_new_bytes: null
  target_live_bytes: null
  next_active_ck_bytes: null
  residual_explained: ""
performance:
  paired_workload_wall: null
  cold_and_restore_first_output: null
  decode_same_workload: null
  confidence_and_noise: ""
decision:
  frozen_gate: ""
  observed_result: ""
  remaining_limit: ""
  stop_or_next_step: ""
  rollback_object: ""
```

这是回执格式建议，不是本次测试结果。对未运行项使用 NOT_RUN / null，禁止填零来暗示已经通过。

### 16.2 到什么程度就应该停止

本方案至少应能给出以下四个清楚的答案：

1. **正确性：**每种已发现失败路径是否被最小用例覆盖；失败后哪些对象仍可用、哪些必须隔离。
2. **费用：**保存、恢复和下一请求的新增分配分别多少；目标、转移 checkpoint 和 shared backing 有没有漏计或重复计。
3. **价值：**真实负载是否出现可避免的昂贵驱逐；共享是否带来扣除全部成本后的容量或 wall 改善。
4. **投入：**当前最简单方案是否已经满足需求；更深的分页/VMM 改造还能改变哪个具体决策。

若前两项闭合而第三项不成立，正确结案就是：**保留小修复与观测，停止共享重构。** 这同样是完整、有价值的结果。

若第三项成立，先以 parked 粗 extent 共享验证。只有它无法解决已确认的剩余瓶颈，再进入 VMM 或局部软件分页。无需为了“统一未来所有循环模型”预先承担一套新的 runtime。

---

## 17. 证据索引

下列源码链接固定提交；历史回执与最新部署分列。本文数值表由对应源码公式或归档日志复算，条件收益均在正文标注。已有文档只作为项目约束与设计衔接，不能替代当前源码。

### 引擎源码

- [E-ROOT：workspace 与固定引擎提交][E-ROOT]
- [E-API：Park、Lane、switch、worker 错误处理][E-API]
- [E-SESSION：Checkpoint、Parked、park/unpark/reset 与 StateTxn 接线][E-SESSION]
- [E-PREFIX：PrefixCache / Chain / host mark 生命周期][E-PREFIX]
- [E-DRAFT：草稿 ring 分配与 save/load][E-DRAFT]
- [E-MEM：QSA / 状态字节公式][E-MEM]
- [E-CONFIG：模型几何与严格配置读取][E-CONFIG]
- [E-PLAN：执行计划与状态槽][E-PLAN]
- [E-TXN：既有 StateTxn、oracle 与负控制][E-TXN]
- [E-GPU：DeviceBuffer、分配、复制与 Drop][E-GPU]
- [E-VMM：VirtualRange][E-VMM]
- [E-ARENA：GpuArena 高水位映射][E-ARENA]

### 台账与实际样本

- [L-TASK：v3.0.431 固定台账][L-TASK]
- [L-PARK：v3.0.417 Park 实验与 pi 接入回执][L-PARK]
- [L-TRACE：本次复算的 84 行请求日志][L-TRACE]
- [L-DEPLOY：HX39 部署身份与开关变更脚本][L-DEPLOY]

### HexCore 与 NVIDIA

- [H-CACHE：纯 host 块账本、共享、COW 与复活][H-CACHE]
- [H-COWTEST：COW 元数据/OOM 测试][H-COWTEST]
- [H-FUZZ：libFuzzer 实际操作与断言][H-FUZZ]
- [H-FAULT：checksum 与逻辑迁移][H-FAULT]
- [H-LAYOUT：host 布局手算测试][H-LAYOUT]
- [H-CROSS：CUDA / host 布局交叉测试][H-CROSS]
- [H-KERNEL：active attention 形状和 dispatch][H-KERNEL]
- [H-QUANT：量化 metadata 与字节布局][H-QUANT]
- [N-VMM12：CUDA 12.8 VMM API][N-VMM12]
- [N-VMM13：本次在线 13.5 VMM API][N-VMM13]
- [N-ALIAS：NVIDIA VMM 与 alias 使用约束][N-ALIAS]

### 既有独立方案

- [D-STATE：2026-12-10 StateTier 后续计划][D-STATE]
- [D-PREFIX：2026-12-13 SGF / Prefix 后续计划][D-PREFIX]
- [D-ARCH：2026-12-14 架构后续优化计划][D-ARCH]

[E-ROOT]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/Cargo.toml
[E-API]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/api/src/qwen4engine.rs
[E-SESSION]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs
[E-PREFIX]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L1480-L1930
[E-DRAFT]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/draft.rs
[E-MEM]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/memory.rs
[E-CONFIG]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/config.rs
[E-PLAN]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/plan.rs
[E-TXN]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/kvcache/src/lib.rs
[E-GPU]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/gpu/src/lib.rs
[E-VMM]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/gpu/src/vmm.rs
[E-ARENA]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/mem/src/arena.rs
[L-TASK]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L-PARK]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/pk_park/README.md
[L-TRACE]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/pk_park/pi_requests.jsonl
[L-DEPLOY]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/q4_deploy_hx39.sh
[H-CACHE]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/include/hexcore/host/paged_kv_cache.hpp
[H-COWTEST]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/tests/host/test_copy_on_write.cpp
[H-FUZZ]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/fuzz/fuzz_paged_kv_cache.cpp
[H-FAULT]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/include/hexcore/host/fault_tolerance.hpp
[H-LAYOUT]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/tests/host/test_layout_consistency.cpp
[H-CROSS]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/tests/cuda/test_layout_cross_check.cu
[H-KERNEL]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/src/cuda/paged_attention_kernel.cu
[H-QUANT]: https://github.com/HappyLite-AI/HL-HexCore/blob/4fa584176a61e62d63111e3a7b7697e890c3f2ba/include/hexcore/cuda/quant_layout.cuh
[N-VMM12]: https://docs.nvidia.com/cuda/archive/12.8.0/cuda-driver-api/group__CUDA__VA.html
[N-VMM13]: https://docs.nvidia.com/cuda/cuda-driver-api/cuda_driver_api/group__CUDA__VA.html
[N-ALIAS]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/virtual-memory-management.html
[D-STATE]: https://chatgpt.com/library?file_id=libfile_fde3_f-003896e2dd8c81918a6b15d7b170b44e_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[D-PREFIX]: https://chatgpt.com/library?file_id=libfile_fde3_f-66bf7cb7c3f48191b141799f69896401_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[D-ARCH]: https://chatgpt.com/library?file_id=libfile_fde3_f-9694c7d0571081918b3cd14ffca275c9_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
