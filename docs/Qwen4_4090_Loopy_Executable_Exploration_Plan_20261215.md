# Qwen4 / RTX 4090 × Loopy 后续探索实施方案

**版本：1.0 · 2026-12-15（北京时间）**  
**对象：Astral `q4-m0`、4090 单卡、现行 L→Q 路线**  
**交付状态：源码与台账审计完成；以下新增改造和 GPU 实验均未执行。**

> **决策：第一批只做“小宽度 IQ_DQ 路由计划复用”与“StateOnly 记录直写”；Q6 解包调度接入现有 L4。MTP 刷新有真实技术价值，但先保留为独立支线；多 Bank、Tree3、异步注入暂不进入实现。**
>
> Loopy 的价值在于提供了几个可以缩小实验范围的具体实现。它没有证明这些实现能让当前 Astral 4090 再获得相同幅度的加速。

## 目标、架构与执行约束

**目标。** 在现有模型数值、DFlash2、Q6 权重、FP8 KV、Prefix/Park 和事务语义之上，找到可以复验的剩余成本，完成小范围、默认关闭、能独立撤销的改造。每个候选最终必须落到正确性、实际请求耗时和内存成本。

**架构。** 延续现有 `Session → ExecutionPlan → layer_forward → kernels` 与 `StateTxn / CommitMode::StateOnly`。本方案不另建统一推测框架。路由元数据、记录目的地址、Q6 权重预解包分别作为现有执行路径的局部能力。

**技术栈。** Rust、CUDA、当前 Astral GPU/kernels/model/CLI/API；目标为 RTX 4090 的 sm_89。Loopy 提供对照源码与实验假设，不成为运行时依赖。

**设计依据。** 本文 §2–4 是固定基线和证据合同；§5–10 是实施规格；§11–15 是测试、阶段门和交接规格。与当前台账冲突时，以重新读取后的实际源码、部署身份和现行台账为准，不依据本文日期推断机器现场。

**全局约束。**

- 维持现行“先完成 Qwen4 的 L 极限优化，再推进 Loop Q”的顺序。此次文档任务不安排训练或申请云端 GPU。
- 候选的 off 路径先与当前部署版本对齐，再比较同一候选二进制的 off/on。
- 所有拟新增开关默认关闭，在 Session 创建时固定。本文出现的拟新增名称是接口建议，当前二进制尚不支持。
- A 类保持相同数值与运算顺序；改变累加顺序按 A′；改变精度或算法按 B。不能以 greedy 单题相同替代分类与质量验收。
- 采用现行按类别逼近硬件上限、累计剩余收益收敛的规则，不恢复“每个优化不足 3% 就淘汰”的旧规则。
- 此次没有修改生产、代码分支、正式台账或既有方案文件。文中 LP 编号仅用于本文件工作包，不是已登记任务号。

**审查重点。** 真实执行路径、初始状态是否仍可回滚、跨 stream 生命周期、CUDA Graph 捕获地址、已上线/失败任务去重、收益分母、同一目标模型的数值合同。

---

## 1. 结论与投入顺序

### 1.1 真正值得做的增量

| 顺序 | 工作包 | 当前判断 | 价值来自哪里 | 估计工程投入 |
|---|---|---|---|---|
| 先决 | LP-0：最新基线和成本口径 | 立即准备，复用现有工具 | 防止把旧 Q8、插桩时间和新 Q6 HTTP 数据混在一起 | 0.5–1 人日 |
| 第一批 | LP-1：IQ_DQ 路由计划一次生成、GU/Down 共用 | **最贴近当前 L1 主瓶颈** | 去掉多个输出块反复读取同一组路由并生成 mask 的工作 | 2–4 人日，含首轮验证 |
| 第一批 | LP-2：StateOnly Record 由生产者直写 | **范围清楚，适合独立验证** | 消除 trunk 每轮 61 个记录 D2D 节点；不改变回滚协议 | 1.5–3 人日 |
| 第二批 | LP-3：Q6 大 chunk 预解包调度 | **贴近当前 L4，必须按带宽竞争验算** | 把只依赖权重的解包提前，与已有计算重叠 | 2–4 人日 |
| 条件项 | LP-4：快照提交开销收缩 | 只有新测量显示主机提交暴露时才做 | 复用现有快照内存、减少批量提交开销 | 0.5–1.5 人日 |
| 补强旧线 | LP-5：SuffixOracle 影子评估 | CPU 数据先行 | 给已有 T56/Aldrise 补反事实样本和成本证据 | 1–2 人日 |
| 独立支线 | LP-6：MTP KV-only 历史刷新 | 依赖裁剪成立，生产价值尚未成立 | 历史喂入不再执行用不到的 attention/O/MoE | 2–4 人日做最小原型；完整 graph/prefill 另估 |
| 延期 | LP-D1：K1/K2 Bank | 当前不实施 | 可能减少恢复/重算，但要保留 S0、付出额外状态和写流量 | 未通过进入门前不排 GPU |
| 延期 | LP-D2：异步注入、Tree3、设备侧循环、Inkling down1 | 当前不实施 | 均缺当前负载的独立净收益证据 | 只保留重启条件 |

上表是计划估计，不是工时承诺。第一批总预算建议控制在 **4–7 人日**：两项可并行审查，但分别保留开关、结果和结论。第一项若无收益，第二项仍可独立保留；不把一组改动打包后只报总提升。

LP-3 已属于现行 L4 的后续方向；LP-5 已属于 T56/Aldrise。应把新证据补到原任务，避免新增一批重复名称。[现行 LimitPlan][R-limit] [当前台账][R-ledger]

### 1.2 对上一轮判断的必要修正

| 上轮容易形成的印象 | 本次核查后应采用的判断 |
|---|---|
| Direct Recording 意味着消除整个回放体系 | 当前已经是 StateOnly；只剩“记录怎样写入”等局部增量 |
| 双/三 Bank 可直接替换 snapshot，完整事务能力不变 | Loopy 快路径允许覆盖 verify 前的 S0；Astral 的完整 rollback 要求保留 S0 |
| MTP 刷新可直接增强生产 DFlash2 | 当前二者不能同时挂载；MTP 还会关闭 target graph 和现代 prefill residual 路径 |
| Async Inject 可以直接隐藏 target commit 的 GPU 重算 | Loopy Inkling 对应 commit 基本只是更新长度；源码不能支持这项外推 |
| Loopy 专家去重会首次解决 Astral 的重复权重读取 | Astral 已有 MoE grouping、IQ_MRX、IQ_DQ；新机会只是分组元数据复用 |
| 单项至少 3% 才值得继续 | 现行规则按类别和累计剩余收益收敛；稳定的 1–2% A 类收益仍有价值 |
| 5090 的 MTP 速度可外推到 4090、200K | 模型精度、硬件、负载和状态实现都不同；只能用于提出候选 |
| 把 Qwen4 的线性额外行成本套进旧 T43 树门 | T43 属于 Inkling；线性行不是树兄弟行，必须另测 |

这些修正不是给 Loopy 降一个主观评分，而是缩小可执行范围，避免重复实现已完成内容或承诺不存在的收益。[Astral Session][A-session] [Loopy Qwen4][L-qwen4] [台账审查][R-cache-review]

---

## 2. 固定基线：实际项目已经走到哪里

### 2.1 仓库身份与证据边界

| 对象 | 分支 | 本次读取的固定提交 |
|---|---|---|
| Loopy | `main` | `76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0` |
| Astral fork | `q4-m0` | `be27e83b933ae8817bfe071dca4707671201148f` |
| 台账 | `4090-report` | `ba7ca04570cfc66c5bb35bea8b74374b133a19be` |

最新台账版本为 **v3.0.435 / HX45**。部署记录时间是 2026-12-14 18:43 UTC，即 **2026-12-15 02:43 北京时间**。本次确认的是源码与归档，不是对 4090 当前运行进程的现场检查。[HX45][R-hx45]

当前重点是 **Qwen4 trunk + DFlash2**。虽然整个项目包含循环推理，生产 trunk 的 profile、循环访问的状态规模、Inkling 的草稿收益属于不同证据，不能混用。

### 2.2 应继承的生产配置

候选基线应从实际部署配置导出完整清单，下面列的是影响本方案的关键项，不能只靠这些行重建生产：

| 类别 | 本次应继承的实际配置 |
|---|---|
| Routed experts | GSQ-RCO IQ3_S GGUF，`IQ_MRX=1`、`IQ_DQ=1`、现有 grouping 与 router fuse |
| 稠密层 | `DENSE=q8` 加 `DENSE_LOW=gdn,qsa,shared,ple`、`DENSE_Q6=1` |
| Target head | `HEAD=hybrid`，不是全量 NVFP4 head |
| Attention/KV | Swift attention overlay、`KV=fp8`、已有 QSA/indexer 优化 |
| 推测 | DFlash2 Q8、64K 词表配置、`DRAFT_FLOOR=0.35` |
| 调度 | `GRAPH=2`、`PAR=1`、`SCRATCH_ALIAS=1` |
| 宽度分派 | `AHEAD_V=16`、`AHEAD_VMAX=3` |
| Prefill | `TMAX=4096`、`PF_F16S=1`、`DFEED_TAIL=1`、`DFEED_LAST=1` |
| 会话 | Prefix reuse、checkpoint/rewind、现有 Park |

特别注意：HX45 的配置归档中，旧环境快照与部署增量需要一起读；**不能遗漏 `DENSE_LOW` 和 `DENSE_Q6` 两行**。模型、overlay、词表都要记录实际内容散列，路径相同不代表内容相同。[HX45][R-hx45] [部署环境归档][R-prod-env]

### 2.3 当前性能数据，各自能说明什么

| 证据 | 身份 / 负载 | 已登记结果 | 本文用途 |
|---|---|---|---|
| W34 Q6 packed | `69f27b4` 候选、CLI plain | 8K 4.274、32K 4.342、200K 4.765–4.766 ms/token；权重少约 360 MB | 证明 Q6 路线有字节收益；不当作最终部署重测 |
| HX45 最终 HTTP | `be27e83`、对应测试集 | 32K 3.659、200K 3.852 ms/output-token | 当前部署门的已登记负载表现 |
| HX45 冷请求 | 同一 HTTP 配对，T vs A | 32K 2533 vs 2509 ms；200K 16309 vs 16186 ms | 冷请求余量很小，新增开销要严查 |
| HX45 HS1b | 444 个配对 spec 请求 | 1.8061 → 1.7887 ms/output-token，比值 0.9904 | 该配对请求集的整体增益 |
| W31 | `beb0e0f`、200K、nsys | expert 25.2%、dense 19.2%、HC 13.5%、GDN 13.3%、attention 12.8% | 旧版热点定位，不能代替最终 Q6 profile |
| W32 | `beb0e0f`、节点级分析 | 额外行约 expert 0.30、HC 0.16、dense 0.14、attention 0.07 ms | 解释 verify 主方向；非新二进制无探针绝对耗时 |

[W34][R-w34] [HX45][R-hx45] [W31][R-w31] [W32][R-w32]

有三个必须保留的限定：

1. W34 的 plain、HX45 的 spec HTTP、W32 的插桩节点时间，不能拼成一张“当前同场性能表”。
   HX45 的 HS1b 全部配对集与 32K/200K 粗界集也不同；1.7887 与 3.659/3.852 ms/output-token 不能逐点互比。
2. Q6 与 hybrid head 改变了真实流量，旧 3.234 GB/step、3.55–3.65 ms 下界及旧退出值必须重算。不能用旧下界减新成绩宣布已经接近硬件极限。
3. HX45 的 Q6 相对“相同六位值、Q8 布局”可做到一致；相对原始 Q8 数值目标，六位量化本身属于 B 类变化。本文候选的 A 类基准是**当前已接受的目标配置**，不是声称整个模型相对原始权重无损。

### 2.4 已完成内容与负结果，避免重复

| 内容 | 最新状态 | 本方案处理 |
|---|---|---|
| StateOnly Commit | LQ-PW05 已完成且为默认路径 | 只优化 record 写入 |
| snapshot 双缓冲 / 去快照 | Q4-22 D2b 已登记 | Bank 与快照提交归回原候选 |
| PAR 双 stream | HX30 已上线 | 只分析新依赖，不再“增加第二条流”立项 |
| MoE GROUP / IQ_MRX / IQ_DQ / Router Fuse | 已验证和部署 | 以现有数值、分组和 P/R 为基线 |
| Q6 打包和短追加分派 | HX45 已上线 | 只探索大 chunk 调度 |
| DFlash2 尾部重选 | W23 NO_BENEFIT，200K 慢 7.7–8.9% | 无新模型或成本证据不重开 |
| DRAFT_FLOOR 0.30–0.45 | W24 平台，NO_BENEFIT | 保留 0.35 |
| 宽 HC-only 预读 / 部分 IQ P4/P8 变体 | 已有负结果 | 不重新参数扫 |
| 全量 NVFP4 target head | HX35 速度门未过 | 保留 hybrid |
| Prefill MoE y16 | HX40 质量失败，HOLD | 不捆绑进入本方案 |
| SoloSpec profiler 修复 | v428 已落实 | 只补当前确实缺失的口径 |
| Park F01/F02/F03 | HX41 已修复，已有 7/7 回归 | 候选复用回归，不重做修复 |
| T56 / Aldrise Suffix shadow | 已有候选 | 补数据，不另建控制器 |
| T21 成本模型 / T55 chance 策略 | Inkling 既有线已 PASS | 复用方法；Qwen4 成本重测，不另建通用动态 K 控制器 |
| Loop v2.2 | 能力门有结果，墙钟仍有明显代价 | 继续 L→Q，不提前切主线 |

[当前台账][R-ledger] [SoloSpec 审查][R-solo-review] [架构缓存审查][R-cache-review] [Aldrise 已有方案][P-aldrise]

---

## 3. Loopy 证据：可借鉴的设计与不能外推的结果

### 3.1 不能把外部吞吐作为本项目收益承诺

Loopy 的 5090 Qwen4 报告包含 36、571、3029、47 token 的四组 prompt，每组最多生成 128 token、5 轮交错。它的所谓 long_context 是 3029 token，距离你的 200K 场景很远。[Loopy benchmark][L-bench]

| 同一外部报告 | off | MTP | 应怎样理解 |
|---|---:|---:|---|
| short_qa | 315.13 tok/s | 534.32 tok/s | 外部特定模型与平台的 MTP 收益 |
| code_refactor | 309.72 | 494.56 | 不能移植成 Astral 收益百分比 |
| long_context（3029 tokens） | 290.07 | 549.16 | 不代表 200K |
| story_gen | 312.70 | 440.15 | 接受率依赖任务 |

报告中的 Peak RSS 是**主机内存**，不能当显存。其“spec 相对自家 off 一致”与“相对 llama.cpp 一致”是两个问题。仓库报告了自家推测路径相对自家 off 的 60/60 一致；外部四题与精度参考比较时，Loopy off 只有 1/4 整段一致，llama none 为 0/4。这不足以证明任一引擎的任务质量更好。[README][L-readme] [精度参考说明][L-bench]

特别是 code_refactor 的第一个分歧发生在 token 0，参考 margin 为 0.73，不属于报告定义的 <0.25 near-tie。不能把所有差异都解释成“无害的浮点边界”。

### 3.2 四个有用的设计信号

| Loopy 设计 | 可借鉴思想 | 当前 Astral 增量 |
|---|---|---|
| Qwen4 D4 MoE plan | 同一轮路由元数据生成一次，多个消费者复用 | LP-1 的 64-slot mask plan |
| GDN record 直写 | 让生产者写入之后还要使用的持久缓冲 | LP-2；保留 Astral raw 表示，并根据本项目数据流扩展到 PLE |
| MTP KV refresh | 仅更新未来会读取的历史依赖 | LP-6；保留 Astral hnorm/位置数学 |
| SuffixOracle | 即使没有选中候选，也用后来真实输出评分 | LP-5；补已有 T56 影子数据 |

其中 Loopy D4 原路径是显式 opt-in，限制 2–4 token、top-k≤8、shared expert Q8_0，并不接受当前 IQ 路径；不能直接替换 Astral IQ_DQ/Q6 shared kernel。[Loopy Qwen4 dispatch][L-qwen4] [Loopy quant kernels][L-quant]

### 3.3 硬件差异与移植边界

Loopy 的 Blackwell FP4、PDL 路径不能视为 4090 的现成方案。NVIDIA 文档明确：Programmatic Dependent Launch 的相关重叠能力要求 compute capability 9.0 或以上；4090 的 sm_89 不满足。它不是“所有 CUDA GPU 都能开”的开关，也不应笼统说成只有 Blackwell 才有。[NVIDIA PDL 文档][N-pdl]

本方案优先使用已经验证的 sm_89 路径，只移植工作组织和依赖裁剪。涉及不同算术、tensor-core 分块或精度的改动必须单独立项。

---

## 4. 共用的性能与正确性合同

### 4.1 定义宽度与状态，防止混淆

- `W`：verify 消费的行数，包含 anchor；草稿数为 `K=W−1`。
- `j`：与 target 对齐的草稿前缀长度，范围 0…K。
- 正常未截断 commit 消费 `1+j` 行；显式 rollback 消费 0 行，必须恢复 verify 前 S0。
- HTTP 的 EOS、length、cancel 可能令实际提交少于所有匹配草稿；最终以成功返回的 `Commit.committed` 为准。
- `accepted`、`committed`、`produced`、`emitted` 分开记录，不能互相替代。

现有 API 中 `emit_round` 决定实际保留多少已接受草稿，再调用 `commit(kept)`，而统计 `accepted` 仍可能是完整匹配前缀。新成本表与 oracle 必须尊重这一点。[StateTxn][A-txn] [API emit_round][A-api]

### 4.2 整轮性能是主判据

对于同一请求：

```text
round_wall = draft + verify_with_snapshot_and_record
           + commit_with_restore_recompute_and_feed
           + 实际未被这些区间覆盖的主机开销
decode_ms_per_output_token = decode_wall / 实际交付的输出 token 数
```

该分解是逻辑归属，不意味着可以把多 stream 上的所有 kernel 时间直接相加。并行区间应使用时间区间并集，整轮墙钟单独测量；不能同时加上 copy 的 GPU 时间和已经包含该 copy 的 wall 时间。

`qwen4-spec` 已有 `draft_ms / verify_ms / commit_ms`。它会完成整个末轮再截断 tokens，所以 `produced` 可能大于请求 N。CLI 需要分别报告 requested、produced、returned；评估用户输出速度时不能用末轮多算出来的 token 放大分母。CLI decode 区间从首个 prefill token 之后开始，分母也要相应扣除该 token。[CLI][A-cli]

### 4.3 当前 profiler 的边界

以下已有功能继续复用，不再新建“修复 PR”：

- decode 按 phase 名取值；
- first repetition 与 steady 分开；
- `ASTRAL_PROF_VERIFY=greedy`；
- verify phase 明确标记 `verify_greedy_plus_rollback`。

仍需注意：当前名为 `commit` 的 phase 包含 **完整 `verify()` + `commit()`**，其中 verify 还取回完整 logits。因此该字段不能直接作为“提交成本”。优先使用 `qwen4-spec` 的独立 commit 计时；只有确实需要拆 snapshot/restore/recompute 时才补诊断区间。[CLI profiler][A-cli]

### 4.4 LP-0 的最小实现任务

- [ ] 固定部署二进制散列、候选提交、模型/overlay/词表散列、完整有效配置、capacity、TMAX、plan fingerprint。
- [ ] 确认基线包含 Q6 增量；记录小宽度 IQ_DQ 的真实命中路径。
- [ ] 8K/200K 先测 plain 与 W=1/2/3/4/8；3/4 必须保留，覆盖 AHEAD_VMAX=3 边界。
- [ ] 记录首轮与稳定轮；真实性能阶段关闭 route/chance/token dump 等额外诊断。
- [ ] 用同一输入的真实 DFlash2 round 统计宽度、接受数和整轮耗时；不得将随机造草稿的拒绝率当工作负载分布。
- [ ] 仅对最可能受益的两个宽度做 profiler 定位；最终判断使用无 profiler 的 AB/BA。
- [ ] 根据当前 Q6/hybrid 实际权重字节重新计算下界，并区分物理 DRAM 流量、L2 命中与理论 tensor 字节。

**产物。** `manifest.json`、`baseline_unprofiled.jsonl`、`round_cost.csv`、`dispatch_map.md`、`baseline_verdict.md`。这是拟生成的实验产物，本次交付并未伪造这些结果。

**停止点。** 身份不一致、生产配置无法重建、trace 缺失时先标 BLOCKED；不要继续用旧图替代新测量，也不要用“已有 200K 结果”跳过配对。

---

## 5. LP-1：小宽度 IQ_DQ 路由计划复用

### 5.1 为什么它是第一候选

当前 `iq_grouped_dq` 已用首次出现的 slot 负责一个 expert，并在 P=2 个 slot 之间复用权重。问题在于：**每个输出行块的每个 warp，都重新读取相同 ids、生成相同的 64-bit 分组 mask**；gate/up 与 Down 分别重复一次。[IQ_DQ kernel][A-gemv]

Loopy 的 `Qwen4MoeDedupPlan` 提供了“一次生成、跨投影复用”的实现参照。但它本身仍使用固定 CTA 数，并不等于动态消除了全部空 CTA。本方案先不改 grid、tile、权重格式或规约方式，只替换分组元数据的构造。[Loopy plan][L-quant]

### 5.2 首版范围和数据合同

仅启用在：

- `t=2…8`、`S=t×top_k≤64`；
- GU 与 Down 均实际命中当前 IQ_DQ；
- 两个投影的 `n_mats` 相同且等于 router expert 数；
- 当前 trunk 路径；W1 和不满足条件的路径使用原入口。

拟新增 `MoeRoutePlanMode::{Off, Prep, RouterEpilogue}`，默认 Off。一个 Session 分配 **64×u64=512 B**，固定地址循环复用，按层顺序消费，不为每层分配一份。

首版 mode 在 Session 构建时固定，基线和候选分别创建 Session。现有 graph cache 没有这个 mode；将来若允许运行中切换，必须同步使旧图失效并重新捕获，不能只修改 host 开关。

计划表示如下，属于规格伪代码：

```text
E 必须大于 0
e(s) = min(u32(ids[s]), E - 1)        // 保持现有转换和 clamp 语义
mask(s) = 所有满足 e(q)==e(s) 的 slot q 对应的 bit
leader(s) = mask(s) 的最低置位位置

plan[s] = mask(s), 如果 leader(s)==s
plan[s] = 0,       否则
plan[S..64] = 0
```

不能照搬 Loopy 的非法 expert “跳过”语义，因为 Astral 当前入口使用转换后 clamp。正式输入应合法，负对照仍要证明候选与旧入口在边界上相同。

**只共享 expert→slot mask，不能共享两投影的输入映射：**

| 阶段 | 保持的 xdiv | slot s 读取的输入 |
|---|---:|---|
| gate/up | top_k | token 行 s/top_k |
| Down | 1 | 该 token/expert 的 SwiGLU 行 s |

保持 `R=2 / P=2`、固定 grid、slot 升序、每个输出的 IQ 解码、dp4a、FMA、shuffle 和 mat_scale 处理。当前任务不改变 P=4，不改 compact unique grid，也不引入 shared expert 融合。[现有分派][A-session] [kernel wrapper][A-ops]

### 5.3 文件与接口

| 文件 | 拟改动 | 不变量 |
|---|---|---|
| `crates/model/src/qwen4/session.rs` | Session/Scratch 持有 mode、固定 plan；MoE 分支决定是否生成并传给两投影 | 不匹配条件时两侧一起 fallback；不读旧 plan |
| `crates/kernels/src/ops.rs` | 增加专用 prep wrapper、带 plan 的 IQ_DQ 入口 | 旧 `launch_ids_dq` 继续作为 oracle |
| `crates/kernels-src/cu/gemv.cu` | 计划生成和 IQ_DQ 读 plan 变体 | 数学内循环保持相同 |
| `crates/kernels-src/cu/qwen4.cu` | 第二变体在 RouterFuse 最后 CTA 生成 plan | 同 CTA 屏障、所有 warp 参与、cnt reset 正确 |
| `crates/kernels/src/qwen4.rs` | 按现有风格暴露 RouterFuse 可选 plan 参数 | 默认空参数维持旧行为 |
| 现有 selftest 入口 | 加计划与 IQ_DQ 精确对照 case | 不另建通用 microbenchmark 框架 |

以上新接口为建议。落地时优先沿用项目已有 `Dev/DevMut`、launch 校验与 selftest 组织方式，不仅为方案中的名字创建空抽象。

### 5.4 两步实现

**第一步：Prep 版本，建立可审查对照。**

- [ ] 在构建 Session 时分配 plan；纳入现有内存清单。
- [ ] router 完成后在同 stream 运行一次 prep。
- [ ] IQ_DQ 每个 warp 读取 plan[s]；为 0 直接退出，其他内循环保留原样。
- [ ] GU 和 Down 使用同一 plan，但保留各自 xdiv。
- [ ] 诊断阶段记录 `plan_preps / gu_hits / down_hits / fallback_reason`；性能阶段关闭会同步或读回的日志。
- [ ] 先测 router + prep + GU + SwiGLU/quantize + Down 整段，再看端到端。

**第二步：RouterEpilogue 版本，只在第一步语义成立后做。**

现有 `router_fused` 的最后到达 CTA 已计算所有 token 的 top-k。它的多个 warp 写完 ids 后，使用同 CTA 屏障即可读齐结果，具备顺带生成 plan 的条件。[RouterFuse][A-q4cu]

- [ ] 明确所有 last-CTA 线程均到达新增 barrier；未承担 token 的 warp 也必须参加。
- [ ] 证明 ids 写入到 plan 读取的可见性；不能把跨 CTA 完成计数当作这个新增 barrier。
- [ ] 明确 cnt reset 与 return 顺序，连续 graph replay 不继承旧计数。
- [ ] 对未命中 RouterFuse 的分派明确 fallback 到 Prep 或 Off，并记录实际路径。
- [ ] 计入 router 延长的耗时，不能只报告省掉一个 prep launch。
- [ ] 不加入与本假设无关的 SwiGLU、shared expert、HC 融合。

### 5.5 必要验证与反例

| 层次 | 必测内容 | 为什么需要 |
|---|---|---|
| CPU plan oracle | 全相同、全不同、交错重复、跨 bit31/32、S=64、合法与边界 ids | mask 覆盖、互斥、leader 必须正确 |
| 算子 | GU raw output、SwiGLU q/d planes、Down raw output、最终 MoE output 逐位 | 防止最终 argmax 恰好未变掩盖错误 |
| 状态复用 | 同图连续两次完全不同路由；W2→W8→W3→W1 | 发现未清 plan、固定地址旧数据 |
| 配置 | 当前 IQ_DQ、mat_scale 有/无、RouterFuse 命中/回退 | 证明覆盖真实生产路径 |
| 模型 | 8K/32K/200K、真实 DFlash2 round、plain 对照 | 避免只优化人工高重复专家样本 |
| 负对照 | 错误 Down xdiv、故意不清部分 mask、错 leader | oracle 必须明确检出失败 |

W1 保持旧入口，但仍应检查整体回归，因为新增调度判断和 Session 内存可能影响它。

### 5.6 收益估计与停止条件

设 S 为 slot 数、GU/Down 输出维度为 N。当前重复构造次数约为：

```text
8 × S × [ceil(N_GU/16) + ceil(N_Down/16)]
```

计划生成约为 S 次。这个差异是**逻辑指令和缓存读取次数**，不能解释为同倍率的 DRAM 节省；权重、IQ 解码与主要乘加均未减少。

**进入下一阶段。** 候选确实命中，精确对照通过，整层和真实 round 的交错配对结果存在稳定改善，且没有把收益转移成其他宽度或冷请求退化。

**停止或暂存。**

- 未命中真实路径：正式状态标 BLOCKED，诊断 reason=NOT_EXERCISED；修分派后再测，不能宣称 NO_BENEFIT。
- Prep 无收益，但诊断明确 prep launch 抵消了内部改善：允许第二次 RouterEpilogue 尝试。
- 两个受证据支持的变体均无整轮收益：停止，不继续追加融合掩盖负结果。
- P=4/P=8 既有负结果不因本项而自动重开。只有新的 expert multiplicity 分布和明确瓶颈变化才允许单独再论证。
- 结果只有单次均值略好、跨日留出文本不稳定：不进入部署门。

**预期交付。** 小 patch、开关、plan oracle、selftest 扩展、路由命中表、整层/整轮 AB/BA、独立 verdict。不得写“预计提速 X%”代替测量。

---

## 6. LP-2：StateOnly Record 由生产者直写

### 6.1 当前究竟多做了什么

Astral 的部分接受已经采用 StateOnly：恢复 snapshot 后，只重放状态更新需要的 GDN/PLE 计算，而不是整模型再跑一次。现有 Record 保存：

| Record | 当前生产链 | replay 需要的语义 |
|---|---|---|
| GDN qkvz | wqkvz → scratch qkvz → Record | **卷积前原始投影**，包含 z |
| GDN ab | wab → scratch ab → Record | **未变换的 a/b**，之后按原 kernel 产生 decay/beta |
| PLE line | ple_gate → scratch line → Record | PLE conv 的原始输入 |

`SCRATCH_ALIAS=1` 会在后续 MoE 阶段复用这些 scratch，当前复制是为了保存其内容。只删除 copy 会得到被覆盖的记录。[record_alloc / recompute][A-session]

Loopy 可借的是 GDN 生产者目的地址选择；其 beta/g 保存的是变换后的形式，qkv 仍是卷积前。Astral 不应顺手改成这套 record 表示。**把 Astral 的 PLE line 也直写是本次根据 Astral 数据流提出的扩展，不能表述成 Loopy 已完整实现相同 PLE 方案。**[Loopy GDN 数据流][L-qwen4]

### 6.2 精确的成本边界

trunk 为 30 个 GDN state slot、1 个 PLE visit：

- GDN 两份 + PLE 一份：**2×30+1=61 次 record D2D**。
- W8 record 容量：**12,120,064 B**，约 11.56 MiB。
- 如果原样去掉这些复制，消除的是 24,240,128 B 的逻辑读写；实际 HBM 节省取决于缓存。
- 现有 **66,158,592 B / 63.09375 MiB snapshot 仍保留**。
- 现有 StateOnly recompute、QSA 位置可见性、PLE token history、DFlash2 feed 也仍保留。

另外 snapshot 自身还有 61 次 D2D，但它位于 target launch/capture 之外；record copy 在被捕获的 launch 内。**不能把两组 61 次复制合并承诺一次删除。**[Session][A-session] [memory.rs][A-memory]

### 6.3 设计：改变落点，不改变事务算法

拟新增 `RecordWriteMode::{Copy, Direct}`，默认 Copy，Session 生命周期内固定。它与 `CommitMode::{Replay, StateOnly}` 是两个独立维度。

```text
GDN:
  qdst = recording && Direct ? rec.qkvz : scratch.qkvz
  adst = recording && Direct ? rec.ab   : scratch.ab

  wqkvz → qdst
  wab   → adst                 // 保留原 PAR fork/join
  原有 conv/gdn/gated_norm 全部读取 qdst/adst 对应视图
  Copy 模式按原位置保存；Direct 模式不再复制

PLE:
  line_dst = recording && Direct ? rec.ple : scratch.line
  ple_gate 的 line 输出 → line_dst
  ple_conv 读取 line_dst
  gated output 与其他 residual 路径不变
```

这只是接口规格，真实 Rust 实现需要按借用与 GPU buffer 规则组织：

- 复用已分配的 Record，理论新增持久 device 内存为 0。
- 保留 scratch 服务 plain、prefill、Replay 等原路径。
- 不把 Record 再拷回 scratch；那会抵消此设计的主要意义。
- producer 和全部 consumer 使用相同选中地址；尤其 z view、a/b stride 和 PAR side stream 不能遗留旧地址。
- 不用未经证明的裸指针别名绕过 Rust 借用；沿用 `Dev/DevMut` 或局部拆分借用。
- `rec.rows` 仍只在 verify 成功后设置；失败、poison、reset 的合同不变。

### 6.4 文件级任务

| 文件 | 工作 |
|---|---|
| `crates/model/src/qwen4/session.rs` | mode 初始化、record 输出借用、layer_forward 的 producer/consumer 改写；不改 recompute 数学 |
| `crates/model/src/qwen4/memory.rs` | 证明 record 容量不增，保存 snapshot/record 独立计数 |
| `crates/cli/src/main.rs` | 复用 txn/spec/prof；必要时仅增加模式和命中信息 |
| 现有事务测试 / selftest | 加 Copy vs Direct record 及后续状态精确对照 |
| `crates/api/src/qwen4engine.rs` | 第一版无需修改服务行为；复用现有 HTTP 事务回归 |

### 6.5 Graph、地址与生命周期

当前 graph key 为 `(rows, nlogits, recording)`，不包含 record 写入模式。建议模式在 Session 创建时固定，record 在 warm_graphs 前分配；这样**不必为了一个不可变字段盲目扩充 graph key**。[graph capture][A-session]

需要满足：

1. 同 Session 的 record 地址不随轮次改变。
2. warm_graphs 捕获时直接绑定正确目的地址。
3. reset 清有效状态，但保留相同模式与 buffer。
4. open txn 时禁止切模式。
5. 如果以后确实需要动态切换，必须清 graph、清 record 有效 rows 并重新 capture；不能只改环境变量。
6. checkpoint/Park 的已有状态不引用 record 当持久 truth；停放/恢复后重新 verify 仍应产生新的有效 record。

### 6.6 任务清单与验收

- [ ] 先列清 producer、consumer、别名复用点，覆盖 qkvz、ab、line。
- [ ] 实现 Direct，Copy 留作 oracle。
- [ ] 对 W1…8，比较所有有效 record bytes。
- [ ] 对 W=K+1，枚举 j=0…K；验证 commit 后状态与后续至少 64 token。
- [ ] 增加完整 rollback 到 S0；不能把 accepted=0（仍保留 anchor）当成完整 rollback。
- [ ] 复用现有 `qwen4-txn --state-commit`；**不加该参数会强制 Replay，测不到本候选**。
- [ ] 先在当前 PAR=1、alias=1、graph=2 证明；再对故障面做 PAR=0、alias=0、eager 的定向回归，不做无目的全组合。
- [ ] 覆盖 reset、graph 多次重放、环尾、EOS/length/cancel、已有 Park 序列。
- [ ] 对 loop plan 的多 visit 做静态计数/CPU oracle；正式支持 loop 前使用现有 loop fault 对照验证 state_slot，不能只按权重层存 Record。
- [ ] 负对照至少能抓住错 stride、漏写 record、保留过多行。
- [ ] 最后看真实 DFlash2 请求的 ms/output-token、rounds 与 HTTP 输出一致性。

**验收结论。** 优先按 A 类精确变更。若 record bytes 不同，不得只因 tokens 一样就继续；先找到写入/生命周期差异。收益低于噪声时停止复杂化，但若小补丁有跨日稳定的 1–2% 收益，可按当前累计优化规则保留。

**这项不解决的成本。** snapshot、部分接受后的 restore/recompute、target 权重读取、MoE 多行计算。这些应在各自任务里计费。

---

## 7. LP-3：Q6 大 chunk 解包调度

### 7.1 当前已做过什么

W36 曾让大 prefill GEMM 直接读六位打包行，结果大 chunk 解包重复次数变多，prefill 退化。最终 `be27e83` 保留了按形状选择：

- 小行数的适用路径直接读 packed Q6；
- 大行数先解包一次到 Q8 values workspace，再调用既有 GEMM；
- Session 构建时预分配主 stream workspace，减少首次请求的分配开销。

`Q6_S8_FUSED_ROWS=1024` 仅是当前 `s8_lw_fn[0]` 分支的 direct-packed 行数边界：还须满足 m.q6 且被选 kernel 正是该分支。其他 S8 变体即使≤1024 行仍可能调用 q6_planes；F16 还有自身的 q8_f16/large 判断。候选必须按实际调用挑选，不能只看行数。不能再提出“所有 prefill 一律融合解包”当新方向。[W35/W36][R-w36] [q6_planes][A-ops]

Loopy 对本项的启发是避免把同一准备工作重复放入多个 tile，不是提供一个已经适用于 Astral 的 Q6 重叠模块。

### 7.2 可验证的假设

下一矩阵的 Q6→Q8 解包只依赖固定权重，不依赖下一层 activation；理论上可以在上一段 GEMM 执行时准备。

但解包会消耗 DRAM/L2 和 SM，GEMM 也使用这些资源。**独立依赖只证明可并行，不证明并行更快。** 当前冷请求已经接近门槛，先建立整段成本，再决定是否实施。

### 7.3 有界设计

拟新增 `Q6PrefetchMode::{Off, OneAhead}`，默认 Off；第一版仅用于静态 trunk 的大 chunk、实际调用 q6_planes 的分支，保留现有短追加分派。

| 资源 | 设计要求 |
|---|---|
| Workspace | 有界双槽，按实际最大 Q6 矩阵 values plane 预留；不展开整个模型到 Q8 |
| Producer | unpack stream 将下一矩阵写入空闲槽 |
| Consumer | GEMM stream 等待该槽 ready event，再读取 |
| Reuse | consumer 记录 done，unpack 写回该槽前等待 done |
| 身份 | 槽记录 matrix identity、shape、asset/config generation；不能只有“已准备”布尔值 |
| 内存 | 计入额外槽、events、两条流的其他 workspace；预算在 200K+draft+graph+checkpoint 下核对 |
| 尾块 / 错误 | 实际不消费的预解包可作废，但在 reset/drop/取消后回收前必须使新增 unpack stream 完成或安全排空；旧 prepared ticket 失效 |

不要直接复用当前 `q6_planes` 的裸 `DevicePtr` 返回方式去做跨流预取。现接口依赖“同 stream 次序保证 workspace 没被覆盖”；跨流后必须携带槽所有权和完成事件。[现有 workspace 契约][A-ops]

拟接口可以是：

```text
PreparedQ6 { matrix_identity, slot, ready_event }
prepare_next(matrix, free_slot)
wait_ready(prepared, consumer_stream)
launch_existing_gemm(prepared.values)
mark_consumed(slot, consumer_done_event)
```

实际落地可用项目已有 event/stream 封装，不需要创建通用资源管理库。

还必须增加内部 prepared-values 入口：保留原 GEMM kernel 选择、aux scale plane、mat_scale、shape、b128 等元数据，只绕过已经完成的 q6_planes。现有 launch_tf32/launch_q8_s8_l 会自己解包，不能在外部 prepare 后再直接调用原 wrapper；也不能把矩阵 q6 标志改成 false 来伪装 Q8。

当前 Session::reset 只同步主 stream，不会自动排空新 unpack stream。新增流必须纳入错误、reset、drop、权重/config generation 更换的生命周期；槽使用 ticket/epoch 防旧引用。尾部预取工作必须计费并正确收尾，不能拖入后续 decode 或下一请求制造表面 TTFT 改善。

### 7.4 实施步骤

- [ ] 从当前 plan 枚举真实需要 unpack 的矩阵和顺序，排除已走 direct packed 路径的调用。
- [ ] 统计每次 unpack 的大小、时间、相邻可重叠段；先算上限，不能拿整个 dense 19.2% 当收益池。
- [ ] 改 `ops.rs` 的 workspace 管理与相应 Session 调度，使用已存在的 `astral_q6_to_q8`。
- [ ] 首版只提前一矩阵、双槽、有限形状；复杂循环访问和动态权重先 fallback。
- [ ] 对齐每个解包 values byte，与原 q6_planes 相同；GEMM 数学保持不变。
- [ ] 定向测试连续不同大小矩阵、尾块、stream 延迟、reset/error、重复 prompt。
- [ ] 证明旧 wrapper 不会二次解包；证明新增流在 reset/drop 前结束，旧 ticket 不再可用。
- [ ] 同时测冷 32K/200K、长上下文上的短追加，以及普通 decode 不退化。
- [ ] 有稳定收益后才讨论 TMAX8192；TMAX 改变应单独比较内存、shape、TTFT、checkpoint 与数值，不与预取同轮捆绑。

**停止条件。** 完整请求墙钟及预先定义的目标门未改善、内存峰值侵蚀 200K 或 Park 准入、冷请求退化、只能靠扩大 chunk 掩盖代价时停止。GPU busy、区间并集与带宽竞争用于解释，不因逐 kernel 时间总和未下降就否决有效重叠。它最多隐藏原 unpack 的关键路径部分，不能承诺追回全部 Q6 prefill 代价。

---

## 8. LP-4 与 LP-5：两个有进入条件的补强项

### 8.1 LP-4：快照提交开销，先证明池存在

现有 snapshot/restore 按 GDN conv、SSM 与 PLE conv 分别复制，trunk 各 61 段。Loopy 有固定 descriptor 的批量复制实现，可以作为对照。[Loopy snapshot copy][L-qwen4] [Loopy spec kernel][L-spec]

本项有两种小范围实现选择，首轮只选符合测量原因的一种：

| 现象 | 可试方案 | 不能承诺的事 |
|---|---|---|
| 主要暴露在主机逐次提交，设备复制本身不慢 | 对固定复制序列建立可重放提交方式 | 不会消除 63.09 MiB 状态字节 |
| 大量小段在设备端也低效 | 固定 segment descriptor + 窄用途 copy kernel | SM copy 未必比 copy engine 更快 |

拟 `SnapshotCopyPlan` 由既有 live/snapshot buffers 生成；方向分 snapshot/restore。若 descriptor 为三个 u64，trunk 两方向 61×24×2=2928 B，另计对齐。地址/长度必须稳定，PLE CPU token history 仍按现有协议处理。

- [ ] 先测当前 snapshot/restore 的 wall 与设备区间并集，排除 profiler 放大。
- [ ] 保留 PerBuffer 作为基线；只替换复制提交方式，不改 state dtype、recompute 或 bank。
- [ ] 构建时检查边界、对齐、相互覆盖与 buffer 生命周期；不匹配时回退原复制。
- [ ] 通过全部 rollback/commit/Park 回归。
- [ ] 先独立比较，再做 Direct+Batch 组合；组合收益不能简单相加。
- [ ] 两次有依据尝试仍无整轮收益，在 D2b 所属候选下追加本次 NO_BENEFIT 结果；不把历史 D2b 登记本身改称失败，不扩成全局 copy 框架。

### 8.2 LP-5：SuffixOracle 只补现有 T56 的证据

Loopy 的 SuffixOracle 会保存未被采用的 proposal，等后来目标输出出现后再评分，这可以减少“只观察已选中策略”的偏差。其队列上限 32、指数衰减及固定继续概率 `sum(r^j)` 都是作者选择，不能直接当作本项目最优策略。[Loopy SuffixOracle][L-qwen4]

**首版只做 CPU 离线重放或低开销只读 shadow，不发起额外 target verify。**

每条 shadow 至少记录：

```text
request/profile identity, prefix position, context bucket
proposal_prefix_length, prefix_hash, candidate_start_absolute_position
observed_token_absolute_positions
candidate source, candidate tokens, proposed length
chosen source, actual emitted/committed tokens
resolved prefix length, first mismatch
censored reason, queue dropped reason
```

关键规则：

- 用该轮决策时已经存在的 prefix 产生 proposal，不能偷看后续答案。
- 未被采用的 suffix 也保存；已经观察到的匹配前缀和首个 mismatch 照常计入，只有尚未观察的位置记 censored/dropped。EOS、length、cancel 或队列淘汰不能抹掉已确认失败，也不能把未知后缀当失败。
- 候选必须按绝对 token 位置与真实输出对齐；已 emitted 的 anchor 可能尚未被 target 消费，不能把 emitted/committed 两列直接拼接。明确候选从 anchor 后还是 committed prefix 后开始。
- 同一模型、greedy 目标序列可以离线比较；采样模式需要沿用它的采样/拒绝修正合同，不能把 greedy shadow 结论直接套用。
- 对每个长度估计 `P(A≥j)`，报告候选长度条件、可判定数、未知数和删失原因；不能只保留完整结束的 proposal。样本不足时不分太多桶，也不默认各位置共享一个固定 r。
- 将 Plain、现有 DFlash2、suffix 放在相同的实际输出成本单位下比较。
- 现有 trace 如果没有必要 tokens，应标缺测；不要从 summary 数字反推出不存在的 proposal。

估算式为：

```text
E[新增草稿接受数] = Σ_j P(A ≥ j)

候选的预计每输出 token 成本
  = E[该候选 draft + verify + commit + 主机实际成本]
    / E[有效输出 token 数]
```

这是筛选模型；不能替代真实请求配对。不同 source 会改变 round 边界和后续成本，离线只可给保守估计。

**进入 GPU 对照的条件。** 在按请求/日期分离的留出集上，命中率和长度足以覆盖新增控制/verify 成本。历史 T56 的“命中轮次至少 15%，且命中后平均多接受至少 1 token”可作为重启筛选背景，但当前 Qwen4 还必须通过新的成本比较，不能把旧门自动当充分条件。[台账 T56][R-ledger] [Aldrise 方案][P-aldrise]

**停止条件。** 留出集不成立、收益只出现在高度重复的人造 prompt、需新增大量 GPU 验证才能获得数据时保持 DEFERRED。产物归 T56/Aldrise，不建立新的独立 controller。

---

## 9. LP-6：MTP KV-only 历史刷新，作为独立支线

### 9.1 有明确代码依据的裁剪机会

当前 `feed_mtp` 调 `mtp_run(..., head=false)`。false 只省掉最后 head mixer 与 LM head；前面的 `layer_forward` 仍执行 QSA reader、Wo、HC、routed/shared MoE，并保存最后一行 selfh。[MTP 实现][A-session]

历史 refresh 的目标只是让未来 MTP 查询能读取已提交历史。下一次 propose 的第一行使用 **trunk carry**，第二步起才使用刚完成的 full MTP selfh。因此历史 refresh 生成的 selfh 没有后续消费者，这是可以裁剪后半段的关键依据。

Loopy 的 `encode_mtp_kv_refresh` 确实沿着这一依赖裁剪，但其 hidden norm 与 Astral 默认不同，不能照抄算式。[Loopy refresh][L-qwen4] [Astral MTP reference][A-mtpref]

### 9.2 最小闭包

| 运算 | 首版处理 | 原因 |
|---|---|---|
| embedding / enorm / fc_e | 保留原顺序 | 决定当前行输入 |
| hnorm / fc_h / HC inject | 保留原数学、原 norm 模式 | 决定历史投影输入 |
| attention HC pre-mix | 保留，准确拆出输入部分 | K/V/index K 依赖它 |
| packed wqkvi GEMV | 先完整保留 | 避免拆权重和改变 GEMV 形状 |
| attn_prep / KV store | 先完整保留；允许多算暂时不用的 Q/gate | 保持 K/V 数值与存储格式 |
| idx_prep / raw keys / block pooling | 必须保留 | indexer 也是持久历史状态 |
| idx_select / sparse reader / Wo | 可以跳过 | 历史 refresh 不读取这些输出 |
| 后续 HC、MLP、router、MoE、selfh copy | 可以跳过 | 下一次 propose 首步用 trunk carry |
| head mixer / LM head | 原 false 已跳过 | 不重复计为新收益 |

这里的 KV-only 是方便命名，实际还要维护 **indexer raw ring 和 block keys**。只更新 K/V、不更新这些状态会造成长上下文错误。

### 9.3 接口和实现陷阱

建议保留 full MTP 作为 oracle，增加显式 `mtp_refresh_kv`，不要继续扩展一个含糊的布尔参数。

| 文件 | 拟改动 |
|---|---|
| `crates/model/src/qwen4/session.rs` | feed_mtp 调专用 refresh；分离可共享的 HC 输入构造与后半段执行 |
| `crates/model/src/qwen4/mtp_ref.rs` | 沿用既有 reference，补刷新前后状态/下一步输出检查 |
| `crates/cli/src/main.rs` | 复用 depth、hnorm、fresh-check；增加实际路径与分项结果 |
| `crates/model/src/qwen4/memory.rs` | 若新 scratch 必要，显式计入；首版应尽量复用 |
| kernels wrappers | 首版以现有 GEMV/prep 为主，不先增加新的融合算术 |

**不能在 `hc_step` 的 closure 内简单 `return Ok(())`。** closure 返回后，外层还可能把旧 `s.o` 注入 residual 并更新 scratch 标志。必须给“只计算输入、不执行 output finish”一个明确分支，或拆出公共 input helper。进入/退出时核对 `n_ready / n_lazy / mixq_want / mixq_fill / comb_defer / xbf`，不让跳过的后半段留下假状态。[hc_step][A-session]

还必须保留 PAR 的完成依赖：当前 t≤8、PAR=1 时，attn_prep/KV store 在 side lane，idx_prep 在主 stream，原 join 位于 idx_select 后。删掉 idx_select/reader 时，要把 join 移到保留的 prep 之后；refresh 返回、主 stream synchronize 或 scratch 复用前必须已经等待侧流，不能连 join 一起删掉。

### 9.4 位置与 carry 不变量

1. 首块 pos=0、无 carry：用 trunk h[0…n−2] 配 tokens[1…n−1]，MTP 写 n−1 行。
2. 后续块有 carry：第一行 hidden 取旧 carry，其余取本块 trunk 前 n−1 行；起点为 pos−1。
3. feed 最后把本块最后一行 **trunk hidden** 作为新 carry。
4. 第一次 propose 配 anchor，使用 trunk carry；深度大于 1 的后续步使用刚完成 full MTP 的 selfh。
5. 部分接受只刷新实际保留的 token；失败仍 poison，reset 清 has_carry。
6. QSA 压缩块的边界按实际 compress 参数测试，不能只测整块长度。

这些是不变量规格，不允许通过“最终 draft token 看起来一样”弱化。必须比较 K/V、raw ring、block keys、下一步 draft logits。

### 9.5 三个现实障碍

**其一，MTP 与当前 DFlash2 互斥。** 当前 attach_mtp 拒绝已挂 DFlash2 或 loop 的 Session；HTTP 配置没有现成 MTP 挂载入口。不能把本项写成生产 DFlash2 的顺手优化。

**其二，MTP 会禁用当前 target graph。** graphable、warm_graphs 明确排除 MTP；MTP run 还涉及 host embedding 读取、上传和同步。不能只删除 `mtp.is_none()` 条件就声称支持捕获。

**其三，MTP 会排除当前 16-bit prefill residual 路径。** 因而公平比较必须包含 TTFT 和真实 prefill，而不只是 draft tokens/round。MTP 权重加载也不是直接继承当前全部 Q6/draft quant 配置。[Session][A-session] [API config][A-api]

此外，Astral 默认 HNorm 为 Global，另有 PerStream；Loopy concat 是 per-stream RMSNorm。KV-only 只裁剪无消费者的计算，不改变当前配置的归一化。Global 与 PerStream 分别对自己的旧实现验证，不能把切 norm 也包装成无损改造。

### 9.6 分阶段进入门

| 阶段 | 工作 | 必须先成立 |
|---|---|---|
| M0 | 当前 MTP 与当前 DFlash2 真实成本表 | 同样 prompt、容量、输出预算；记录实际数值路径差异 |
| M1 | KV-only，保留 packed projection/prep | MTP 存在可观 refresh 成本，理论裁剪后仍有竞争空间 |
| M2 | target/propose graph 适配 | M1 精确验证通过；扣除 eager 成本后仍值得投入 |
| M3 | MTP prefill residual 适配 | TTFT 确实被这一约束拖累；数值与质量另设门 |
| M4 | refresh+draft batching / fusion | 前面稳定后，profile 仍指向重复投影或调度 |

**M1 的最小验证。**

- [ ] n=1、n=2、多 token，首块无 carry、后续有 carry。
- [ ] 深度 1/2；首轮、部分接受、全部拒绝草稿、全接受。
- [ ] raw/index compress 边界和 context ring 边界。
- [ ] 当前 full MTP 与 KV-only 的持久状态、下一步 logits 精确一致。
- [ ] 利用 `--fresh-check` 在选定轮次重建上下文比较。
- [ ] Global/PerStream 各自成对，记录归一化身份。
- [ ] PAR=0/1 定向对照，确认 side-lane KV 写入在 refresh 完成与后续 scratch 复用前结束。
- [ ] 真实端到端对比 DFlash2：TTFT、解码墙钟、显存、输出质量、服务能力。

**停止条件。** 只赢旧 MTP、仍明显落后当前 DFlash2 的整体路径；或者必须先投入大规模 graph/服务改造才可能接近，均保持 DEFERRED。MTP 可以继续作为不同成本/显存配置的选择，但不能只凭高接受率晋级主线。

---

## 10. 延期方向：明确重启条件

### 10.1 LP-D1：多 Bank 的 S0 问题

令 S0 为 verify 前状态，S1 为消费 anchor 后，S2/S3 为再消费一个/两个草稿后。

| 模式 | Loopy 快路径完成后的 bank 内容 | 能保留什么 | 丢失什么 |
|---|---|---|---|
| K1 / W2 | A=S2，B=S1 | anchor 或 anchor+draft | S0 |
| K2 / W3 | A=S3，B=S1，C=S2 | 三种已消费前缀 | S0 |
| Tree3 | active 为分支 A，mid 为 anchor 后，alt 为分支 B | 某个分支或 anchor | 完整 verify 前状态 |

Loopy 的 commit 要求 n_keep≥1；它的“branch0 回退”保留 anchor。Astral 的显式 `rollback()` 则要求回到 S0，anchor 也不能消费。现有 CLI 会实际测试此语义，不是可以忽略的理论接口。[Loopy Bank/commit][L-qwen4] [Loopy policy][L-policy] [Astral StateTxn][A-txn]

如果要求**不复制、不重算、同时保留完整 S0**：

- K1 至少要 S0/S1/S2 三套状态。
- K2 至少要 S0/S1/S2/S3 四套状态。
- kernel 必须分离 state_in 与 final_out；只 swap Rust 指针不够。
- 继续保留独立 S0 snapshot 也是一种选择，但仍要支付 snapshot copy，收益故事随之改变。

### 10.2 实际内存与带宽成本

由 `memory.rs` 和实际 state slot 数计算，以下是一套 GDN/PLE 可变状态及相对现有 live+snapshot 两套的增量：

| plan | GDN / PLE slot | 一套状态 | W8 raw record | K1 额外状态 | K2 额外状态 |
|---|---:|---:|---:|---:|---:|
| trunk | 30 / 1 | 63.09375 MiB | 12,120,064 B | +63.09375 MiB | +126.1875 MiB |
| core[12,28) T2 | 42 / 1 | 88.21875 MiB | 16,863,232 B | +88.21875 MiB | +176.4375 MiB |
| core[12,28) T3 | 54 / 1 | 113.34375 MiB | 21,606,400 B | +113.34375 MiB | +226.6875 MiB |

T2 是基于同一 core 的一个额外 pass 推导；这些数字是静态公式计算，不是此次新 GPU 分配测量。未包含 graph、QSA 分支数据、descriptor、对齐或其他 workspace。混合 K/回退若还用 Record，也不能随意减去 record 的内存。[Memory plan][A-memory] [ExecutionPlan][A-plan]

还要计算：

- K1 每轮额外写 S1，K2 每轮额外写 S1/S2，包括全接受轮次。
- K2 两份中间态写入，按逻辑字节已相当于一次 snapshot 的读+写；实际是否省时取决于避免的 restore/recompute。
- Loopy 从 bank 模式回普通 forward 时会把 active state 拷回 bank0，模式切换有全状态成本。
- Q6 曾节省约 360 MB 不代表当前 200K 配置就有同等可支配余量；必须连同 graph、draft、checkpoint/Park 重新预算。

**重启门。** LP-0 在当前负载证明 snapshot+restore+recompute 仍是有价值的成本池；K1/K2 使用占比足够；正确 S0 方案显存可接受；包括切模式后的净收益估计仍成立。

重启时先做 CPU 状态机 oracle：commit 所有前缀、完整 rollback、K 切换、plain fallback、reset、checkpoint、Park；故意覆盖 S0 的反例必须失败。之后只做窄 K1，不同步做 K2/Tree3。

还有固定地址 API 的前置改造：当前 reset、checkpoint/rewind、Park/unpark 直接读写 self.gdn/self.ple_conv，graph 也捕获固定 buffer，key 没有 bank role。Bank 原型必须统一实际 live-state 访问入口；若先 canonicalize 回固定地址，其全状态复制计入净收益。Graph 按角色/配置世代重新捕获，或使用已证明正确的稳定 indirection，不能跨角色沿用旧图。

### 10.3 对循环模型真正有用的共同要求

循环复用的是权重，不等于复用状态或路由。已有 ExecutionPlan 已提供 visit/state_slot 组织，后续应保持：

| 能力 | 对 Loop 的正确延伸 |
|---|---|
| RP64 路由 plan | 每个实际 visit 重新生成；相同权重在不同 pass 的路由不可默认相同 |
| Direct Record | 按 visit/state_slot 保存，不按 weight_layer 共用一份 |
| Snapshot/Bank | 由 StateCounts::of_plan 预算，不固定写死 30 个 GDN |
| Q6 预解包 | 只有权重不可变且 workspace 生命周期允许才复用；不能跨越槽覆盖 |
| MTP | 当前与 loop 互斥，先解决自己的入口条件 |
| 验收 | 复用现有 Shared/SkipExtraPassRestore 等负对照，防止错误共享状态 |

这使第一批局部改造有后续复用潜力，但不要求现在就把 Loop 长上下文、训练或动态循环一起打开。[ExecutionPlan][A-plan] [Session loop faults][A-session]

### 10.4 LP-D2：Async Inject、Tree3 与设备侧循环

| 方向 | 当前延期理由 | 重启需要的新证据 |
|---|---|---|
| DFlash2/DSpark 异步注入 | Loopy Inkling commit 主要是边界检查和 seq_len 更新，未证明隐藏昂贵 GPU replay | 当前 Qwen4 decode 的 inject 在关键路径上，且存在互不冲突的独立 GPU 工作 |
| Tree3 | 兄弟节点的 QSA/KV、index、PLE 与 bank 提交尚未建立合同 | 当前模型 top2 质量、实际 sibling verify 成本、完整状态提交 oracle |
| GPU 条件循环 / 设备侧调度 | 旧图插桩会放大 idle；当前主瓶颈更接近设备工作 | 无探针时间证明确有足够 host gap，且设备功能适配 sm_89 |
| Inkling down1 | 适用模型/路径不同，独立历史增益仅约 0.53%，原始输出未入库 | Inkling 单 token 需求重启，明确 Down 中间写读与 epilogue 成本 |

[Loopy Inkling verify/commit][L-inkling] [DSpark async][L-dspark] [Inkling 历史说明][L-inkling-doc] [台账][R-ledger]

异步注入若以后启动，先写出 taps 读写、draft context、shared scratch、stream event 的所有权表。理想可隐藏量最多为 `min(inject, independent_commit)`，还要扣除带宽竞争与同步开销。W31 的 prefill draft feed 已仅 12 ms / 0.1%，不能继续拿旧 W18 的 1.191 s 当收益池。[W31][R-w31]

Tree3 不应被旧 Inkling T43 的 ≤0.3 ms 门直接判死，也不能被 Qwen4 线性 W4→W8 成本直接证明可行。两者均不是当前树状同位置 sibling 的实测。

---

## 11. 验收体系：按候选性质裁剪，不盲目放大全套

### 11.1 两种门要分清

**现行规则，直接继承：**

- 按类别检查：占时≥2% 的类达到同卡可达上限，或给出可核实的物理原因。
- 权重流目标为同卡实测读带宽的≥85%；prefill GEMM 为同形状库参照的≥70%。
- 剩余候选的累计预计收益 <5% 才收口，不能逐项用 3% 淘汰。
- 筛选 AB/BA 至少 5 对，另一天留出文本复验；以无探针结果决策。
- 每个候选最多两轮有数据支撑的修正，不放宽现有质量门。[LimitPlan][R-limit] [AGENTS][R-agents]

**本文建议的新候选合同，实施前写入实验清单：**

| 候选 | 正确性 | 主要目标 | 退化保护 |
|---|---|---|---|
| LP-1 RP64 | 当前 IQ_DQ 各级中间值、target output 精确一致 | 整层与真实 verify/decode 墙钟改善 | W1/W2、32K/200K、HTTP 成功与尾延迟 |
| LP-2 Direct | Record、commit/rollback 后状态精确一致 | 真实 round 与 ms/output-token 改善 | EOS/cancel、graph、reuse/Park |
| LP-3 Q6 调度 | unpack bytes、GEMM 数值相同 | 冷/追加 prefill 墙钟改善 | 短追加、峰值显存、decode |
| LP-4 copy batch | snapshot/restore 字节相同 | 暴露的 copy 提交关键路径改善 | 与 LP-2 组合、全 rollback |
| LP-5 shadow | 无未来信息泄漏，统计完整 | 留出集预计净收益 | CPU 开销和删失偏差 |
| LP-6 MTP | KV-only 相对原 MTP 精确；后续能力改造另分类 | MTP 自身改善，再比较当前 DFlash2 | TTFT、显存、任务质量、服务覆盖 |

对 A 类，若运算顺序实际上改变，就重新分类为 A′；不能改名后继续沿精确门宣称通过。A′/B 要复用当前 E1、needle、Java、推测与普通路径一致性等相应质量门。

### 11.2 建议的统计报告

每个 A/B pair 保留同一输入、顺序、有效输出预算、完整环境。报告每个请求的 ratio、配对中位数、离散程度和最差退化；有足够样本时以请求为单位给区间，不能把同一请求中的 token 当成独立样本放大置信度。

筛选时不设置统一 3% 门。若区间跨过无收益、跨日留出不稳定，则标不确定或 NO_BENEFIT；若小而稳定、改动简单、属于当前未收敛类别，可保留。系统目标是累计剩余成本收敛，而非追求某个漂亮的单项数字。

**不要混报：**

- 冷图捕获与热图重放；
- host enqueue 与 GPU 完成；
- profile 时间与真实 wall；
- matched drafts 与实际 committed/emitted；
- CLI 无网络 decode 与 HTTP 首个有效输出；
- 采样输出质量变化与同序列算子加速。

### 11.3 最小矩阵

| 阶段 | 场景 | 覆盖范围 |
|---|---|---|
| CPU/静态 | 路由 mask、状态计数、生命周期、source dispatch | 无需 GPU，先消除设计错误 |
| 算子小样本 | 实际形状、边界、负对照 | GPU 可用时先做，小失败不进入长请求 |
| 无探针筛选 | 8K/200K，W1/2/3/4/8，真实 round | ≥5 对交错；一份成本表共用 |
| 留出复验 | 另一天、不同文本；加 32K | 验证稳定性，避免训练到 benchmark |
| 事务 | W1…8、全部 j、完整 rollback、后续 token | LP-2/4 必测；RP64 复用模型级验收 |
| HTTP 最终门 | 32K/200K cold、tool、followup、rewrite、会话交错 | 只对已经有明确收益的候选执行 |
| 组合 | RP64 only、Direct only、both 与同一 off | 只组合独立通过项，不做全开黑箱 |

200K 的具体 token 数要写在 manifest，例如 204800；标题里的 200K 不得掩盖不同输入长度。Append 另测真实长上下文上的 2K/8K 追加；复用路径不能只拿从空 Session prefill 代替。

LP-3 还要加入 512/1024/1025（或 1100）行追加，覆盖当前 direct-packed 分派的边界；2K/8K 都处在同一侧，不足以替代这个检查。最终以实际 kernel 命中为准。

### 11.4 HTTP 门如何继承

HX45 是 Q6 的 B 类合同，其中：

- EQ1：b 为 A 通过而 T 未通过，c 为相反；b−c≤1.64√(b+c)，且 passT≥passA−8。
- EQ2：think passT≥passA−3。
- EQR：greedy 420/420、think 105/105 与 HQ42 六位值参考一致；不能要求所有未来候选都对 HQ42。
- HS1a：同输出请求至少 20 个，ms/round T/A≤0.99，rounds T/A≤1.03。
- HS1b：全部配对请求 ms/output-token T/A≤1.00；24 条回答的粗门在 32K/200K 各要求 T/A≤1.02。
- HS2：每轮全部 decode 请求 HTTP200，finish 为 stop/length，无流式错误。
- HS3：32K/200K 分别检查；各轮冷请求首个有效输出的跨轮中位 T≤1.01A；每轮 11 个 followup 先取中位、再跨轮取中位，T≤1.02A+10 ms。

这些可作为最新产品限制的来源，但 **不能直接运行旧 Q6 gate 来宣布 RP64/Direct 通过**。它比较的配置和 EQR 含义都不同。[HX45 gate][R-hx45-gate]

建议对 LP-1/2 冻结一个 A 类候选合同：

1. 同输出、同事务结果为硬门；HTTP200、合法 finish、无流式错误。
2. 目标 profile 的 decode 必须在配对与留出中稳定改善；不机械要求改进未触及的 cold prefill。
3. 冷/追加请求按上面的 HS3 分桶和中位口径；tool/followup/grow_rewrite/rewrite 的首个有效输出及 greedy 总时按 HX41 HT3 的 T≤1.02A+10 ms。HX41 HT5 的“200K 冷请求至少改善 0.5%”属于 prefill 专门目标，不套给 LP-1/2。[HX41 gate][R-hx41-gate]
4. 服务侧的固定质量锚点继续报告，防止多个 B 变更逐次累积漂移。
5. 所有必须门通过，才形成部署候选；本文不会把“实验通过”写成“已上线”。

最新 `prod_check` 是 **9/11**，并非全通过：multi_turn 空 content 的根因在该文件未解决；超大 max_tokens 在 CLAMP=1 下返回200，而旧检查期待4xx。新候选应分别记录基线已知问题与新增退化，并修正配置相关的检查期望，不把历史失败静默抹掉。[prod_check][R-prod-check]

---

## 12. 已核对的执行命令与拟新增能力

### 12.1 命令的使用前提

以下参数已从当前 CLI 源码核对，是**后续 GPU 窗口中的命令模板**，本次没有执行。调用前设置真实资源变量并加载经过核对的完整配置；不要复制报告中的旧机器路径。

真正测量时遵守现有窗口流程：同一 GPU 串行执行，先确认现场 idle，按最新已有授权使用 lab_window 与生产启停流程；构建/安装及窗口前后保留现有 driver_guard 检查。下列命令是窗口内实验步骤，不替代这些流程，也不要求此次文档工作启动窗口。[执行约束][R-agents]

| 变量 | 含义 |
|---|---|
| `Q4_BIN` | 待测二进制绝对路径 |
| `Q4_SRC` | 对应源码 checkout |
| `Q4_MODEL_DIR` | 当前 target 模型目录 |
| `Q4_DRAFT_DIR` | 当前 DFlash2 目录 |
| `Q4_IDS_FILE` | 当前样本 token IDs 文件，长度写入 manifest |
| `Q4_TXN_IDS_FILE` | 既有能触发 fault 的短事务样本；不直接复用 200K 性能输入 |
| `Q4_OUT` | 本次唯一结果目录，按候选/arm/配对序号区分，如 LP1/off/pair01 |
| `Q4_LOOP_DIR` | 仅 loop 回归时的已有适配器目录 |

先记录身份：

```bash
set -euo pipefail
test -x "$Q4_BIN"
test -d "$Q4_MODEL_DIR"
test -f "$Q4_IDS_FILE"
test ! -e "$Q4_OUT"
mkdir -p "$Q4_OUT"
git -C "$Q4_SRC" rev-parse HEAD
sha256sum "$Q4_BIN" "$Q4_IDS_FILE"
"$Q4_BIN" version
```

source commit 和 binary hash 都需要，不能只记录 version 字符串。每次执行使用新 Q4_OUT，不重复覆盖 profile/spec JSON；≥5 对配对必须保留每次原始结果。完整配置中的设备路径与本地日志只留实验环境，不作为对外报告的必要内容。

### 12.2 事务门：必须显式 StateOnly

```bash
test -f "$Q4_TXN_IDS_FILE"
"$Q4_BIN" qwen4-txn "$Q4_MODEL_DIR" "$Q4_OUT/txn_stateonly" \
  --capacity 206848 --kmax 7 --tail 64 --state-commit \
  --arms txn,gdn,ple,replay,overrun,hist \
  "@$Q4_TXN_IDS_FILE"
```

现有工具会对 K=1…7 做完整 rollback，然后枚举 j=0…K 的 commit；正确 arm 应精确一致，fault arms 应被检出。W1 没有草稿，另用 step/verify 模型回归覆盖。Direct 的 mode 要在实现后按正式接口分别运行 Copy/Direct；当前代码没有该 mode 参数。[CLI txn][A-cli]

该工具内部固定 Session TMAX=128，且没有 --tmax 参数；因此它是事务语义门，不代表生产 TMAX=4096 形状已经覆盖。4096 的真实路径由 spec/HTTP 补验。短样本先检查 oracle；不要把 200K 输入的六个 fault arms 当作轻量首筛。

loop 在其独立进入条件满足后才加 `--loop "$Q4_LOOP_DIR" --passes 2` 或 3，并把 pass 加入 arms。模型测试依赖 CUDA 构建链，不要把 `cargo test -p astral-model` 泛称为“无需 CUDA 的 CPU 测试”。

### 12.3 当前 profiler：greedy，但包含 rollback

```bash
ASTRAL_PROF_VERIFY=greedy \
"$Q4_BIN" qwen4-prof "$Q4_MODEL_DIR" "$Q4_OUT/profile" \
  --capacity 206848 --tmax 4096 --decode 64 \
  --verify 1,2,3,4,8 --reps 16 --gap-ms 100 \
  --draft "$Q4_DRAFT_DIR" "@$Q4_IDS_FILE"
```

不挂 nsys 的执行可用于工具本身的无探针测量；另挂 profiler 只作归因。`verify` phase 是 verify+rollback，`commit` phase 是 full verify+commit，解读必须按 §4.3。

### 12.4 真实 DFlash2 round

```bash
"$Q4_BIN" qwen4-spec "$Q4_MODEL_DIR" "$Q4_DRAFT_DIR" "$Q4_OUT/spec" \
  --capacity 206848 --tmax 4096 --n 256 \
  "@$Q4_IDS_FILE"
```

关闭 `ASTRAL_SPEC_CHANCE`、`ASTRAL_Q4_ROUTE_LOG` 等诊断再评估速度；需要它们时单独跑诊断。对 off/on 交错运行至少 5 对，写明实际候选模式与所有 fallback。

**退出码 0 不等于正确性 PASS。** 当前 qwen4-spec 将比较结果写入 JSON，但不会因 equal_to_plain=false 而返回非零。验收器必须读取 spec.equal_to_plain、tokens、rounds、配置身份和实际样本数量；缺字段、空结果或数值不合格都不能通过。还应独立比较 off/on 输出，set -e 不能代替这些检查。

### 12.5 MTP 独立诊断

```bash
"$Q4_BIN" qwen4-spec "$Q4_MODEL_DIR" mtp "$Q4_OUT/mtp_fresh" \
  --capacity 206848 --tmax 4096 --n 256 \
  --depth 1,2 --hnorm global,stream --rotate 0 \
  --fresh-check 0,7,15 "@$Q4_IDS_FILE"
```

fresh-check 是正确性诊断，重建不计为候选加速；正式性能配对去掉该检查，保留固定 depth/norm 身份。与 DFlash2 比较时，应说明 MTP 导致的 graph/prefill 数值路径变化，不能仅凭相同模型目录宣布两者数值合同完全相同。

MTP 输出位于 spec_runs；每个 run 都要核对 hnorm/depth、equal_to_plain 和 round 数。fresh_check 中的 equal、logits_bitwise、max_abs_diff 也只是报告字段，不会自动使进程失败；预期的 0/7/15 轮检查缺失要标缺测。

fresh-check 在同一候选模式下比较“增量历史”与“重新 prefill 的历史”，并不是旧 full MTP 与新 KV-only 的独立 A/B oracle。重新 prefill 的 launch 切分可能不同，先记录旧实现自身的差异；M1 的 A 类硬门使用相同 token、相同 launch 历史的 full/KV-only 配对。不能因 fresh-check 同模式通过就省略该门，也不能把既有切分造成的差异直接判成新裁剪错误。

### 12.6 当前不存在的能力

以下都要先实现并经过 review，才会有对应可执行开关：

- `MoeRoutePlanMode` 及 RP64 两变体；
- `RecordWriteMode`；
- `Q6PrefetchMode` 与 prepared workspace；
- `SnapshotCopyPlan` 候选；
- `mtp_refresh_kv`；
- 本文的 manifest 汇总与候选 verdict adapter。

这些是实现规格，不是已经安装的工具。现有 `q4_hux45_gate.sh` 含 Q6 特定配置、生产停启和候选服务测试，不应为新候选直接照跑；它输出 DEPLOY/HOLD 判定，真正替换生产二进制另有部署脚本。应复用其判定逻辑，先生成候选专用、只评估的比较入口。

---

## 13. 实验产物与结果格式

建议每个候选一个目录，实验完成后再按原台账规范追加引用：

```text
manifest.json
dispatch_map.md
correctness.json
baseline_unprofiled.jsonl
candidate_unprofiled.jsonl
round_cost.csv
memory.json
verdict.md
patch.diff
```

目录名由实际实验批次决定；不要沿用旧 W 编号覆盖历史结果。

### 13.1 manifest 必填项

| 字段组 | 必填内容 |
|---|---|
| 代码 | target/source/draft commit、binary hash、compiler/CUDA 版本 |
| 数值 | 模型/overlay/head/expert/词表散列、hnorm、KV/state dtype |
| 配置 | 全部实际生效开关、mode、shape、capacity、TMAX、plan fingerprint |
| 硬件 | GPU 型号、驱动、只读温度/功耗/时钟记录；不改 driver/功耗/锁频 |
| 工作负载 | prompt IDs hash、精确长度、requested 输出数、source task/domain |
| 时间 | 时区、轮次、AB/BA 顺序、warmup、profiler 状态 |
| 命中 | 预期/实际 kernel、fallback、graph capture/replay 状态 |
| 状态 | NOT_RUN / RUNNING / PASS / FAIL / NO_BENEFIT / BLOCKED / DEFERRED；NOT_EXERCISED 仅作为 BLOCKED 的诊断原因 |

### 13.2 每轮成本表

```text
request_id, round_id, pos, profile_id, width, source
matched_drafts, kept_drafts, committed_before, committed_after
produced_tokens, emitted_tokens, finish_reason
draft_wall_ms, verify_wall_ms, commit_wall_ms, round_wall_ms
diagnostic_snapshot_ms, diagnostic_restore_ms, diagnostic_recompute_ms
timing_scope, instrumentation, graph_state, fallback_reason
```

诊断分项若未测就写空和原因，不能填 0。由已有区间推导的值标 DERIVED；重叠区间不做无依据减法。

### 13.3 verdict 模板

```text
候选 / 基线身份：
假设：
实际命中路径：
正确性：
定向负对照：
目标性能：
非目标退化：
显存 / 生命周期：
HTTP / 质量门：
留出复验：
结论：PASS / FAIL / NO_BENEFIT / BLOCKED ...
本次证明的范围：
仍未证明的范围：
下一步或停止原因：
```

任何候选只改快的 kernel、整请求未改善，都应诚实报告。所有可重复负结果归档，后续只有前提改变才重开。

---

## 14. 排期、依赖与台账衔接

### 14.1 第一批执行顺序

| 阶段 | 任务 | 进入条件 | 结束产物 |
|---|---|---|---|
| A | LP-0 身份、源代码分派、成本定义 | 固定 commit 与完整配置 | 可复验 manifest 和现有成本表 |
| B1 | LP-1 Prep / RouterEpilogue | 真正命中 IQ_DQ，CPU oracle 通过 | 独立 patch 与 verdict |
| B2 | LP-2 Direct Record | producer/consumer 生命周期表闭合 | 独立 patch 与 verdict |
| C | 各候选无探针与留出验证 | 正确性通过、候选确实执行 | 各自 PASS/NO_BENEFIT |
| D | 仅组合通过项 | 单项有稳定价值 | both vs off 的交互结果 |
| E | HTTP 候选专用门 | 组合仍有净收益 | 可审查部署候选，尚未宣称上线 |

GPU 排期与首次设计/编码分开。建议先为第一轮算子+8K/200K 筛选预留 **1–2 GPU 小时**；这是待资源和构建时间确认后的上限估计，包含必要 warmup，不保证足以跑完整 HTTP 门。未过前级即停止，不以“窗口已申请”为理由继续全量测试。

没有 GPU 时可完成源代码设计、CPU oracle、patch 与构建准备，明确标 NOT_RUN；不继续申请已经停止的云端资源，也不把静态检查写成性能验证。

### 14.2 第二批只由证据触发

- LP-3：当前 Q6 prefill 仍有足够 unpack 关键路径，则继续 L4。
- LP-4：当前 snapshot 提交暴露明显，且 Direct 之后仍有价值，则接 D2b。
- LP-5：已有 trace 足够，先离线补 T56；数据不够先记录缺口。
- LP-6：当前 MTP 的理想裁剪上限仍有端到端竞争空间，才做 M1。
- Bank/Tree3/设备侧循环：满足 §10 的重启门之前不排实现日程。

### 14.3 与旧计划的映射

| 本文工作包 | 原主线 / 方案 | 应追加的增量 |
|---|---|---|
| LP-0 | L0/L1、W24/W31/W32 工具 | 最终 Q6 配置身份、准确计时边界 |
| LP-1 | L1 专家多行效率 | 共同 route plan，区别于已完成 grouping |
| LP-2 | L1 + LQ-PW05 | raw Record 目的地址选择 |
| LP-3 | L4 v435 后续 | 有界 Q6 pre-unpack 调度 |
| LP-4 / Bank | Q4-22 D2b | 当前 snapshot 成本、S0 合同与正确预算 |
| LP-5 | T56 + Aldrise | 未选中 proposal 的 shadow、删失与留出 |
| LP-6 | Q4-13M | KV-only refresh 与后续 graph/prefill 分阶段门 |
| Loop / Inkling | 现行 L→Q、T23/T24 或既有算子线 | 保留兼容不变量，不提前抢主线 |

已读的 SoloSpec、HexCore、Aldrise 方案基线分别早于最新 v435。其中 profiler 修复、Park 修复、Q6 打包等已经被后续代码落实；本文只增补仍存在的差异。[SoloSpec 方案][P-solo] [HexCore 方案][P-hex] [Aldrise 方案][P-aldrise]

### 14.4 第一轮可直接交接的任务单

- [ ] 从最新部署记录重建完整基线，重点核对 Q6 增量和 graph/alias/PAR。
- [ ] 写 RP64 mask oracle，证明 clamp、leader、GU/Down 输入映射。
- [ ] 写 Direct Record 数据流表，证明所有 consumer 读取新目的地址。
- [ ] 两个独立 patch，默认关闭，各自保留旧 oracle。
- [ ] 通过定向正确性与故障反例，再做真实路径命中检查。
- [ ] 用同一批基线进行交错配对与跨日留出，不重复搭测试平台。
- [ ] 按整轮/每输出 token 判收益，产出独立 verdict。
- [ ] 仅组合通过项，再进入候选专用 HTTP 门。
- [ ] 未通过项记录可复现的停止原因；按原台账追加，不覆盖旧负结果。

---

## 15. 证据目录与本次完成范围

### 15.1 主要源码定位

| 证据 | 关键符号 / 内容 |
|---|---|
| [Astral Session][A-session] | verify_launch、record_alloc、recompute、layer_forward、feed_mtp、mtp_run、warm_graphs、snapshot/restore |
| [Astral IQ kernels][A-gemv] | iq_grouped_dq、IQ 解码/算序、Q6 unpack/GEMM |
| [Astral kernel wrappers][A-ops] | launch_ids_dq、q6_planes、reserve_q6_stream、分派阈值 |
| [Astral RouterFuse][A-q4cu] | router_fused、last CTA、router_reg |
| [Astral memory][A-memory] | record_bytes、snapshot_bytes、StateCounts |
| [Astral plan][A-plan] | visits、state_slot、trunk/loop 对应关系 |
| [Astral StateTxn][A-txn] | commit、rollback、可见边界 |
| [Astral CLI][A-cli] | qwen4-txn/prof/spec、fresh-check、输出统计 |
| [Astral API][A-api] | emit_round、commit(kept)、request_end、reuse/Park |
| [Loopy Qwen4][L-qwen4] | Direct record、Bank、MTP refresh、SuffixOracle、D4 dispatch |
| [Loopy MoE quant][L-quant] | Qwen4MoeDedupPlan、prep、GU/Down 共用 |
| [Loopy state kernels][L-ops] | GDN/PLE 中间状态写入 |
| [Loopy spec kernels][L-spec] | 分段 snapshot copy |
| [Loopy spec policy][L-policy] | BankTriplet、Tree3、分支选择 |
| [Loopy DSpark][L-dspark] | async inject 的 event 依赖 |
| [Loopy Inkling][L-inkling] | verify/commit 的实际工作量 |

### 15.2 已核实、未核实分别是什么

**本次已经完成：**

- 固定三个仓库的审计身份，读取实际函数、分派与台账。
- 将旧计划与 v435 结果去重，纠正不适用的基线和门槛。
- 确定 RP64 的真实元数据重复和安全最小改动。
- 确定 Direct Record 的 producer/consumer、61 次复制与内存范围。
- 确定 Bank 的 S0 合同缺口和多套状态预算。
- 确定 MTP refresh 的裁剪依赖、norm 差异及 graph/prefill 约束。
- 核对已有 CLI 参数，给出后续实验、负对照、产物与停止规则。

**本次没有取得的新证据：**

- 没有 RP64、Direct、Q6 预取、MTP KV-only 的 4090 实测收益。
- 没有读取当前运行服务的现场状态，也没有证明当前可用显存余量。
- 没有证明 Loopy 的整套架构优于当前 Astral。
- 没有因文档完成而将任何新候选记为 PASS 或 DEPLOY。

本方案最终交付的是一条可以逐项证伪、逐项保留的执行路径：先削减当前已经确认的重复工作，再用真实请求决定投入；复杂状态和草稿架构只有在剩余成本足够大时继续。


[A-session]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/model/src/qwen4/session.rs
[A-gemv]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/kernels-src/cu/gemv.cu
[A-ops]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/kernels/src/ops.rs
[A-q4cu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/kernels-src/cu/qwen4.cu
[A-memory]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/model/src/qwen4/memory.rs
[A-plan]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/model/src/qwen4/plan.rs
[A-txn]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/kvcache/src/lib.rs
[A-cli]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/cli/src/main.rs
[A-api]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/api/src/qwen4engine.rs
[A-mtpref]: https://github.com/lkyprogramer/inkling-4090-engine/blob/be27e83b933ae8817bfe071dca4707671201148f/crates/model/src/qwen4/mtp_ref.rs
[L-qwen4]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-engine/src/cuda/qwen4.rs
[L-quant]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-cuda/kernels/qwen4_quant.cu
[L-ops]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-cuda/kernels/qwen4_ops.cu
[L-spec]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-cuda/kernels/qwen4_spec.cu
[L-policy]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-engine/src/qwen4_spec_policy.rs
[L-dspark]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-engine/src/cuda/inkling2_dspark.rs
[L-inkling]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/crates/loopy-engine/src/cuda/inkling2.rs
[L-inkling-doc]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/docs/inkling2_mini_spec.md
[L-readme]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/README.md
[L-bench]: https://github.com/itsthecsguy/loopy/blob/76496de5f7daf3cd6cddc51a9a0f31e36e1c00f0/bench/results/loopy_qwen4_5090_final.md
[R-ledger]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[R-limit]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/Qwen4_4090_Limit_First_Plan_20261213.md
[R-agents]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/AGENTS.md
[R-hx45]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx45/README.md
[R-prod-env]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w31/prod_env.txt
[R-prod-check]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx45/prod_check.json
[R-w31]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w31/README.md
[R-w32]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w32/README.md
[R-w34]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w34/README.md
[R-w36]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w36/README.md
[R-hx45-gate]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux45_gate.sh
[R-hx41-gate]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux41_gate.sh
[R-solo-review]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/research/20261214/qwen4-solospec-plan-review.md
[R-cache-review]: https://github.com/lkyprogramer/CodexGame/blob/ba7ca04570cfc66c5bb35bea8b74374b133a19be/docs/inkling-4090-lab-v3.0/research/20261214/qwen4-gpt-arch-cache-plans-review.md
[N-pdl]: https://docs.nvidia.com/cuda/archive/12.8.0/cuda-c-programming-guide/index.html#programmatic-dependent-launch-and-synchronization
[P-aldrise]: https://chatgpt.com/library?file_id=libfile_fde3_f-9b9c1c40e964819194ef5f570fc26de1_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[P-solo]: https://chatgpt.com/library?file_id=libfile_fde3_f-ed3e25623f6481918a29255b3f19d48c_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[P-hex]: https://chatgpt.com/library?file_id=libfile_fde3_f-a1247b3b24cc8191ab559769f806e7ed_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
