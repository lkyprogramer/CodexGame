# Tundra × Qwen4 / Inkling：RTX 4090 后续探索与优化方案

**日期：2026-12-28（北京时间）｜独立研究提案｜适用单卡 SM89、现有生产 Qwen4 与原生循环 Inkling｜状态：只读审计完成，实验均未运行**

> 给后续执行 Agent：这是增量研究和实施契约，不是上线指令。须按本方案的小阶段、测试优先、单独回执和停止条件执行；每一个候选可以被独立否决。正式实施时采用隔离工作树，按阶段审查和实证，不准为了复现外部数字而更改生产模型、系统时钟、驱动或服务。

> **12 月 28 日接入修订**　按 [1228 总排序](README.md#order)执行。TU01 先给 Qwen4 补概率负控，Inkling 沿用自己的逐位验证协议。TU02 属于原路线 13，TU06 由现有混载实验覆盖，TU07 保留 T56 的重开条件。外部结果沿用原文出处，未在本机复现。

## 0. 核心结论与开工优先级

两路 Astra 6.2 Max 分别审计了 Tundra 的 CUDA/权重路径及 runtime/调度/模型状态；本文重新对齐当前引擎源码、实验台账及最新路线图。Tundra 的价值主要在 **旧架构上的高质量小矩阵计算、原生循环状态续接、可验证的精确采样协议**，不是用另一个框架替换你的 Qwen4。

| 优先级 | 本文编号 | 可执行的技术发现 | 直接对应 v524 | 下一次最小交付 |
|---|---|---|---|---|
| P0 | TU00 | 执行身份、实际路径和工件可比性 | 01、02、05 | 只读收据、CPU 负控，恢复不同资产必须拒绝 |
| P0 | TU01 | 根据草稿抽样选择路径造成的概率偏差；穷举真实采样契约 | 08 | CPU 3,600 组以上离散测试，错误策略稳定红灯 |
| P0 | TU02 | Inkling 原生 R3 双合法检查点（提示末前、活动提交尾） | 03、04、13 | 单槽、不停放、同身份精确续接 |
| P0/P1 | TU03 | 草稿暂存 FP8 与正式写入语义、独立祖先链回放、实跑算子命中检查 | 03、11、13、15 | 精确边界向量、回滚 oracle、无热路径成本 |
| P1 | TU04 | 复用 Qwen4 已验证的 warp reduction 到 Inkling Router | 11、13 | 先量排序暴露时间，再改一个 kernel |
| P1（质量研究） | TU05 | 同一 Q8 权重上的双 base-128 数位激活（近似 A15） | 17d | 首遍 o_proj 离线三臂，数值与设备回执分离 |
| P1（条件） | TU06 | 混载预填：保持网格的调度让步与缩小计算块分开 | 06 | ABBA、固定到达，先验证 4096 原块 |
| P2（条件） | TU07 | Inkling DSpark 的有界 committed-prefix lookup | 15、18d | 先影子 oracle 验证净收益，后接小窗 |
| P0 收口 | TU08 | 最强原生 R3 对照、C32 组合边界与生产晋级 | 13–17 | 分开记录质量、时延、容量、事务一致性 |

**推荐先做 TU00/01，与原路线 01–05 的 CPU 准备并行，不占生产 GPU；TU02/03 随第13项原生 R3 复验。** TU04 是新发现的具体内核差异，TU05 是针对 D5 首遍精度敏感性的真正新候选，不能当作立即可兑现的 TPS 提升。TU06 只补现有调度实验的因果区分，TU07 不在前两项未通过时引入树验证或第二套草稿架构。

## 1. 研究身份、来源和适用边界

### 1.1 冻结证据

| 对象 | 本次重新核实的版本 | 说明 |
|---|---|---|
| Tundra main | [318c58b348c3f62e10071786a710fa847444a795](https://github.com/alesha-pro/Tundra/tree/318c58b348c3f62e10071786a710fa847444a795) | 最新源码把 Inkling 紧凑 trunk / DSpark 扩至 SM80、86、89；并非对应 v0.1.0 二进制已在 SM89 实测 |
| 用户推理引擎 main | [37de801c00985a90e1bd973797a61365aad85c10](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) | 主线合并 PR #32–55；host CI 已通过，不能推断新主线 GPU 已过验收 |
| 用户实验台账 4090-report | [431f13ecc79fa54ffb05f6e9a31746beaa5de4e0](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0) | v3.0.524：详细 [18项路线](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md) 与 [任务清单](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/07_tasks.md) |
| 当前已确认生产/回退 | 52f00d6 | v523 候选 ebb983a 不等于新生产；历史 GPU selftest 807/807 不能归给新 main |
| Tundra 许可证与来源 | [MIT](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/LICENSE)，[AMPERE_HARVEST_ATTRIBUTION](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/docs/AMPERE_HARVEST_ATTRIBUTION.md) | Strata 派生；部分 Inkling kernel/loader 源自 Maya 派生项目。代码、模型权重、第三方依赖分别审查，复用保留 MIT notices |

证据等级：**已核实** = 固定版本源码、台账原始回执或可复算算术；**作者实测** = 对方环境，未在你的硬件重跑；**假设** = 以下实验方案，不代表既有收益。本次没有对生产、模型或用户 GPU 采取任何操作。

### 1.2 本机约束和真正的性能基线

| 项目 | 当前已知值 |
|---|---|
| GPU | RTX 4090，24,564 MiB，Ada SM89，128 SM；历史带宽 945.9 GB/s；不假设 FP4 Tensor Core 或 Hopper WGMMA |
| Host | Xeon Silver4216 16C/32T，约62.46GiB可用 RAM，PCIe Gen3 x16，pinned H2D 实测约8.1GB/s |
| 生产 Qwen4 | GSQ-RCO 混合 IQ 专家，Swift 注意力覆盖，Q6 稠密、FP8 QSA K/V、FP32 pooled index，不是外部整包 IQ3_XXS；10 QSA/30 GDN |
| 专家权重 | 120 矩阵载荷 12,512 MiB：IQ3_S 91、IQ3_XXS 16、IQ2_S 5、IQ2_XXS 4、IQ2_XS 2、IQ1_M 2；权重常驻，不创建不必要的 GPU cache miss |
| Qwen4 上下文/草稿 | 部署 cap 206,848，xhigh；5,120MiB VMM 池。200K主＋2×92,160子请求并含各4,096前瞻的历史页账缺口376MiB；先核实真实准入，不能按4GiB固定预留 |
| v517 8K/32K/128K/200K | plain 4.32/4.36/4.66/4.87 ms/token；spec 2.31/2.26/2.43/2.42 ms/token；冷 prefill 0.641/2.470/10.098/16.106s |
| 真实任务 | v523 旧候选四并发 350→355/416；真实 Agent 157→147/165。首段 p95 469.567→153.992ms，但首段后最长停顿 12.099→328.266ms；必须重建同窗可信基线 |
| Inkling A1 / A4 | A1 Mini 固定 R3，A4 研究版；24物理层，6+12×3+6=48访问，R2为36，权重共享、每次访问的 KV 与短卷积独立；R3 8 global / 40 SWA，R2 6/30 |
| Inkling 历史峰值 | 200K FP8 global：plain22,496 / DFlash2 23,564 / DSpark24,048 MiB；cap205,824。属于历史构建，候选要重测整卡峰值 |

历史证据见 [技术报告](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/RTX4090-Inference-Technical-Report-20261225)、[v517](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_final_20261225/README.md)、[v523](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_p23_20261226/README.md)。用最新构建补真实重复试验，不将上表作为当前版本新成绩，也不得用 v523 的工具等待变化冒充 GPU 加速。

### 1.3 Tundra 成绩的正确用法

| 作者测量（RTX3090/300W） | 条件 | prefill | decode |
|---|---|---:|---:|
| Qwen4 IQ3_XXS，无草稿 | 单卡；独立2K预填；36输入、256输出 | 3713 tok/s | prose187.5 / code189.0 |
| 同包 DFlash2 Q4_0 | 同任务、4次中位 | 3098 | prose239.7 / code358.8 |
| Inkling IQ2_S + DSpark Q8_0 | FP8 KV、8192上下文；969/978输入，256贪心输出；3次 warm 中位、thinking off | 2074.9/2028.2 | 136.3/151.9 |
| Inkling 短提示 | 51/49输入、160输出；两量化 | 未给统一数值 | IQ2_S157.9/165.2，IQ3_XXS151.4/155.6 |
| 同版本多模型 | Hy4.1 等需多3090，CPU/SSD也涉及 | 按型号 | 不能作为本机单卡排名 |

[原始 benchmark 与条件](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/docs/BENCHMARKS.md)。Inkling、Flash-Next、Nano 用 EPYC7642、512GB DDR4，也有 CPU 构建并行的干扰。Qwen4 36-token 输入普通速度约188 tok/s，不能和你 200K、xhigh、Swift 混合模型逐项相除。Inkling 历史本机 173.9 tok/s DSpark 也不是和这里同权重/同数据的比较。Tundra 的 v0.1.0 预建包为 SM86；[源码构建说明](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/docs/BUILDING.md)包含 SM80；最新 Inkling 路径加 SM89 白名单，不证明整包已在 SM89 完成相同 GPU 验收。

## 2. TU00：资产身份、实跑证明与统一实验收据（P0）

### 2.1 为什么是现有体系的增量

Tundra 的 [comparison harness](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/bench/README.md#L17-L23) 将不兼容 BASALTMF vs GGUF 标记 format-blocked，避免“模型转换后还是同一权重”的假同比；[teacher trace 合同](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/bench/README.md#L79-L107) 要求权重/二进制/logits SHA、相同 prompt/teacher IDs、词表、完整分布。你的 v524 01/09 已经有回执与逐位置验证，所以补字段和负控，不另建评测平台。原生 Tundra [Flash-Next looped docs](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/looped/README.md#L14-L24) 明确文件大小与首尾1MiB的抽样指纹可漏掉同大小中段修改；[identity.hpp](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/looped/identity.hpp#L16-L30) 把循环遍数、控制开关、思考/coda 纳入身份。这是一个很便宜的恢复负控，而非需要复制其欠完整的指纹实现。

### 2.2 建议的收据（沿现有台账 schema 扩充）

先对齐[四批现有工具](README.md#reuse)。`crates/obs/src/lib.rs` 的 RunReceipt 已用于 Inkling CLI，不能据此假定 Qwen4 服务进程已记录实际分派。以同一运行标识连接启动前设置、资产预检、实际命中与结果。请求归属用不透明标识，不落原始 salt、提示或 token。

~~~json
{
  "study": "TU02",
  "status": "PLANNED",
  "engine_sha": "fixed source commit",
  "ledger_sha": "fixed source commit",
  "binary_sha256": "one immutable artifact",
  "model_files_sha256": ["..."],
  "adapter_files_sha256": [],
  "tokenizer_template_id": "...",
  "model_family": "inkling",
  "loop_passes": 3,
  "write_schema": "explicit epoch & dtype",
  "precision_profile": "actual not requested",
  "draft_identity": "dspark / dflash2 / none + content hash",
  "request_identity_salt": "opaque authorized disjoint identity",
  "expected_dispatch": ["..."],
  "actual_dispatch_counts": {},
  "fallback_reason_counts": {},
  "quality_contract": "exact | behavioral",
  "clock_arrival_trace": "digest",
  "host_gpu_build_flags": "...",
  "timings": {"prefill_ms": null, "verify_ms": null, "p95_e2e_ms": null},
  "vram": {"peak_mib": null, "snapshot_bytes": null},
  "outcome": "NOT_RUN"
}
~~~

明确不要把历史请求 token、工具数据、密码等写入回执。使用项目既有的哈希和聚合指标；完整工件 digest 在加载/注册时生成或使用已经核对的不可变 manifest，不在每个 token 的热路径计算。不同 C32 增量、Thinkingless、GSQ 资产、KV 格式、循环次数的 cache key 必须不同。已确认用户当前引擎 host prefix cache 加盐，应复用而非扩展权限。外部 Tundra 的 fork 许可并不自动给予第三方模型权重复用权。

- [ ] TU00.1 固定三仓 SHA、生产回退身份和最新实验版本；若执行时 main 已变，先重新做差异审计。
- [ ] TU00.2 选择已有 RunReceipt / benchmark schema，补实际二进制、权重、草稿、读取/写入状态布局标识；已有字段不重复定义。
- [ ] TU00.3 CPU 负控：保持文件尺寸、开头/末尾1MiB不变，仅更改中间合法测试字节，资产身份须不等，旧快照不可恢复。
- [ ] TU00.4 调度模式、pass 数、控制器、草稿 schema、词表、checkpoint epoch 任意一项不同，明确拒绝或冷算；禁止自动转码。
- [ ] TU00.5 性能臂实际命中计数：开关 off 时目标路径0次、on 时要有正计数；故意制造不支持的形状须进入记录明晰的 fallback。比较两臂都走回退即标 INVALID，不报提速。
- [ ] TU00.6 沿用 v524 01/09 的 teacher forced 逐 ID 对拍，不同词表/量化资产映射不清时输出 FORMAT_BLOCKED；全词表有限数与 FP64 KL、共同域定义固定；top20 保留诊断，不当完整 KL。
- [ ] TU00.7 同窗 ABBA 或随机块交替；固定冷/热缓存、到达、seed、prompt/模型身份；输出失败、取消、超时，不能只保成功样本。

**门禁：CPU 全部通过，不能出现 silent identity mismatch；回执里 trace=false 时不能新增长期热路径成本。** 只修改实验分支或测试工具；遇到不支持的模型和配置由已存在路径处理，不改生产配置。

<a id="tu01"></a>

## 3. TU01 抽样概率守恒与多会话投机准入（P0，先做 CPU 负控）

### 3.1 问题机制与可复算负控

[外部测试源码](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/core/spec_admission_test.cpp#L63-L98) 是真实 proposal-packet builder 的穷举，而不是只对理想公式做蒙特卡洛。v524 第08项已经要求避免“看到本轮抽样再选策略”，Tundra 给了精确可运行的偏差用例。

目标分布 p=(0.5,0.5)，草稿 q=(0.875,0.125)，以抽中的 token 的 q≥0.5 才放行。错误方案在第一种抽样成功时仍用原 q 做验证，在不放行时独立从 p 抽样：

- 抽中 token0 的概率0.875；接受率 min(1, 0.5/0.875)=4/7，联合接受质量0.5；拒绝质量0.375，残差全给 token1。
- 抽中 token1 的概率0.125；gate 拒绝后从 p 洗掉当前条件，分别给两 token 增加0.0625。
- 最终分布 0.5625 / 0.4375，**绝对偏差6.25个百分点**。反向选择来源的另一个负控得到0.4375 / 0.5625。

正确方案须依据真正有效的提案分布 μ（含空提案／拒绝门产生的 NULL 概率质量），用同一个接口计算接受和残差。对本例，μ=(0.875,0)，NULL=0.125；接受质量0.5给 token0，剩余质量0.5均给目标 token1。另一条更容易审计的方案：**用本轮随机数尚未消费之前就锁定的历史特征决定本轮策略/行分配**，即固定普通/lookup/draft 路径和真实提案分布，再执行相应的合法采样协议。若策略必须动态依赖当前被拒绝的抽样，则须证明完整联合分布，不能仅凭相同 seed 或近似 KL。

Tundra 对15×15离散 p/q × 4 个 threshold 做900个普通兼容用例，μ-packet 另有3种 root情形共2,700个条件；负控还把草稿实际耗时传入 policy 选择，说明耗时本身也可能带有本轮抽样信息。

### 3.2 本机接入点与边界

- [turns.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/turns.rs#L280-L335)：已有 share_rows / block_rows，主交互优先，8行预算不是新调度器。
- [sampling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/sampling.rs#L276-L332)：既有 pick、judge、judge_drawn、种子与位置重用；用真实候选分布和判定接口写 oracle。
- [现有 Qwen4 tests](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/tests.rs)：优先扩展这里；只在审计确认存在跨模块依赖时抽出纯函数。

**[事实]** `37de801` 的 `turns.rs` 先由 block_rows 限制提议，再由 share_rows 分配验证行。后者可见的 chance 来自草稿预测的 best，不能直接当作抽中 token 的概率。对照 `qwen4/draft.rs` 的预测与采样、`sampling.rs` 的 judge（确定性提议）及 judge_drawn（实际过滤、归一化后的 q）。上述二词例说明一类风险，尚未证明主线有偏。

**[待验证]** 对第 j 位给定合法前缀后，改变该位随机数、未来 token 和泄漏这些信息的本轮耗时，检查是否改变该位的准入、来源或行数。允许读取已经给定的前缀，禁止用后续结果反选当前提案后仍套原 q。若确需条件选择，显式枚举联合分布及 NULL 分支。新策略可先在抽样前冻结整轮。FP64 的 1e−12 只用于数学枚举，真实浮点入口另报误差和首个分歧。

### 3.3 CPU 验收矩阵与实施步骤

| 类别 | 枚举变量 | 明确断言 |
|---|---|---|
| 基础负控 | 上述二词表例、抽样后开关、抽样后时长 | 错误实现出现两个确切分布而不是 p；测试必须失败 |
| 离散全枚举 | a,b=1..15；p=(a/16,1−a/16)、q 同；threshold 0,.5,.9,1.1；root 源分支 | 900普通/2700 μ条件均质量守恒；每个 p 成分误差≤1e-12（FP64参考），空提案有正确残差 |
| 边界 | p/q零质量、相同 token、并列、全滤除、EOS、超限、非法 NaN/Inf、舍入 | 合法分布有限非负和为1；不合法显式拒绝，不伪造抽样 |
| 时序 | A、B、C活跃槽，先后到达、取消、排队、上轮可观测 cost；刻意变本轮草稿耗时 | 冻结前只有既提交/完成轮的信息；同一随机带在不相关槽退出后本槽语义保持 |
| 多步 | 小词表深度2–4，条件分布、首拒绝、bonus未消费、取消 | 算每条合法序列概率而非仅首 token；兄弟槽和草稿拒绝不污染后续状态 |
| 真实路径 | 固定代码/工具/近似名 xhigh 模板，候选开关独立 | plain/spec 在贪心逐 ID 相等；采样以契约/分布及确定性回放为准，不强制不同抽样算法相同 seed 字符串 |

- [ ] TU01.1 写独立 FP64 全枚举 oracle（数值、随机带、归一化、NULL 路径）、错误策略 fixtures；跑单测确认负控见到精确偏差。
- [ ] TU01.2 用现有 sampling / lookup / share_rows 的真实纯决策入口跑同一 oracle；不得让测试仅计算另一套公式。
- [ ] TU01.3 对现行路径做逐位因果测试，对新增整轮策略只允许读取已完成轮的统计。未来独立窗口还需多支持点的 sampled 混合臂，第四批 top_k=1 只证明分派覆盖。
- [ ] TU01.4 将采样、row_budget、可见 token/end condition 组成多步测试，覆盖 fixed random tape 与独立流；输入/输出分布按 EOS 正确截断。
- [ ] TU01.5 标记失败路径、复现 seed/fixture、代码行；若全通过，仅提交测试增强。若失败，独立最小修复并复跑原测试和所有对应负控。
- [ ] TU01.6 离线 replay 对新策略算最乐观净收益（扣 propose、verify、额外同步、拒绝、切换），上界<5%先停。
- [ ] TU01.7 候选在授权 GPU 窗口同到达、同质量、同输出预算下，模型有效 token/ms 至少+3%，主会话 P95 不恶化超过3%，真实任务成功率非劣；不能因直接丢弃后台工作得到“提升”。

**回滚：** 试验路径默认 off；现有路径和各自已验证的随机数消费顺序不变。若策略正确性无法证明，排除新策略而不是放宽质量门。


<a id="tu02"></a>

## 4. TU02：Inkling 原生 R3 双合法端点与精确续接（P0）

### 4.1 当前实际与外部实现差异

本机 [crates/api/src/engine.rs#L826-L875](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/engine.rs#L826-L875) 的 worker 每次 run_job 重置 Session，完成仍报 cached:0；[spec_next](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/inkling.rs#L1422-L1465) 一个 graph 可能已经验证、写入多 token，再由 host 逐个向客户端发出。实际收到的、已验证的、模型已消费的、可恢复的 token 前沿不是同一个位置。不能直接删除 reset，也不能把 pos 减小作为回滚。

Tundra 的 [ink_serve.h#L913-L938](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/ink_serve.h#L913-L938)、[L1008-L1055](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/ink_serve.h#L1008-L1055) 保留提示末 token 之前的 checkpoint 和活动提交末尾。它可以在第二轮客户端省去隐思考、重复发起请求、工具活动改变尾部时恢复到提示末前，重放最后必要的 token 得到下一个 logits；内部 ckpt=0 不刷新这个不可变的提示锚。它不是任意位置 LCP 回滚、不是跨循环深度 KV，也不自动证明正式服务事务安全。

[ink_backend.h#L118-L146](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/ink_backend.h#L118-L146) 分开保存同槽短状态与完整停车状态。同一槽仍持有 global KV 时可仅保留必要 SWA 环及 scale、四类短卷积与草稿状态；槽被覆盖时仅复制这些不足以恢复。失败回 reset。对你的 v524 第13项，这给出一个新增、明确且低范围的实现选择。

### 4.2 建议状态模型：固定 R3、单槽、两端点、先无草稿

~~~text
Request identity (native Mini fixed R3, model/controller/template/format)
      |
      | own causal prefill (P tokens)
      v
P-anchor: all state through P-2 consumed (next replay position = P-1)
      | replay last prompt token, sample/emit with legal pending handling
      v
active committed/consumed frontier ---- request output frontier (client)
      |                                    |
      +---- observed continuation ---------+
      | exact same identity and valid prefix:
      | 1. choose active if available and safe
      | 2. else choose prompt anchor if prefix through its endpoint matches
      | 3. else legal cold re-prefill/reset
      v
restore → replay → continuation -> independently recompute next logits
~~~

具体位置以源码现有 Session.pos 的实际含义为准：执行前定义 consumed_count（已入状态 token 数）、verified_count（已验证 token 数）、emitted_count（已经交付给客户端）、pending_token（已预测但并未入状态）以及可恢复端点。示意图中的 P-2 / P-1 是零基索引，不是直接改 pos 的指令。测试先用 P=1、2、3 证明 off-by-one；必要时记录完整的 pending anchor、token count、session generation。只承诺客户端实际历史能由合法状态重建。不得把隐藏的未同步草稿写入另一个客户端的前缀。

建议在现有 Inkling Session 中加 **模型特化** snapshot 对象，不把 Qwen4 GDN、QSA/PLE 状态强行映射进 Inkling。共有的是规范、校验、日志字段和生命周期，而非底层状态字节。接口命名为建议，最终按仓内习惯，禁止与 Qwen4 同一类型误用。

| 必要字段 | 语义 |
|---|---|
| AssetId / LoopId / StateLayoutId | 全部有效资产摘要、R3、模板、采样/状态相关控制器、KV dtype、draft identity、scale/stride/schema |
| owner / salt / epoch / generation | 当前会话授权边界，GPU slot 所有者和分配代次 |
| end / pending / committed mask | 已消费前沿、pending anchor/proposal 状态、可恢复末端 |
| GlobalRef | 本槽独占且原历史仍有效时，只持 reference；若覆写或释放则标 INVALID，不借别槽 |
| RingPayload | 每个 visit 独立 SWA 物理行、逻辑位置与代次、K/V、scale、有效区间 |
| ConvPayload | K、V、attention-post、FFN-post 四处因果卷积，各 visit 保留末三行输入。R3 按 48×3×6656×4 B 计 3.65625 MiB，另记位置和有效行 |
| DraftPayload（第二阶段） | DSpark/DFlash2 自身上下文、历史/特征、待验证 token、selector 及有效端点 |
| Receipt | 执行成功、copy 事件全部完成、slot generation 未变化；失败或未完成则不可发布端点 |

### 4.3 4090 内存预算，先证明有价值再分配

[事实] R3 有 8 个 global 和 40 个 SWA visit。global 选用 FP8 时每位置每 visit 的 K/V 共 2×(1024+8×4)=2112 B，含两个平面各 8 个 FP32 scale。204,800 个有效位置是 3,200+100 MiB，按 cap=205,824 分配为 3,316.5 MiB。SWA 按每位置 4,096 B、tmax=2,048 另计 480 MiB，两者合计 3,796.5 MiB，未含卷积、草稿、图和临时区。按 `engine.rs` 的余量检查，P=204,800 时 plain 最多再留 cap−P−1=1,023，投机 k=7 时为 cap−P−(k+2)=1,015。

| 按历史配置估算（不含所有附表） | 公式 | 载荷 |
|---|---|---:|
| 理想1024-位置 FP16 环 | 40×1024×4096 | 160 MiB |
| T17 历史 tmax=2048、实际 W+tmax=3072 | 40×3072×4096 | 480 MiB |
| 200K 增加一份完整 global FP8 码历史 | 8×204800×2048 | 3,200 MiB |
| 历史 DSpark 200K 峰值余量 | 24564−24048 | 516 MiB |
| 多保留一份完整3072 SWA payload 的历史余量 | 516−480 | 36 MiB，尚不含conv、scale、临时工作区、对齐 |

[模型说明](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/01_model.md) 与 [路线§13](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md#r13)。上述只做保守容量筛选，真实配置的环长、量化和分配粒度必须取实测。如果要保留两份状态，每次不得按两份完整 global KV 计算。原槽、同 prefix 不覆写的 GlobalRef 不复制整个 global 历史；若硬件成本使安全的双端点无法与原部署容量共存，在8K/32K进行研究，**不缩生产上下文换命中率**。

若只是向 CPU backup 一份480MiB，再读回，8.1GB/s 理想单向下界约62.1ms，来回约124.3ms，未算异步调度、页错误、源/目标、PCIe 互抢或临时空间。160MiB 理想单向约20.7ms。这不等于实际回迁时间；本机 GPU D2D、CPU pinned，以及真正保存范围分开计量。若只需一个合法 ring 窗口与已验证尾状态，须证明写入边界后的读地址不会访问省略的环位置，不能凭理论 W=1024 随意缩环。

### 4.4 实验矩阵

| 臂 | 改动 | 目标 |
|---|---|---|
| A | 当前每请求 reset 冷预填 | 每场景 ground truth |
| A′ | 每次 reset，但按 B/C 同一位置分段冷算、同形取 logits | A 对 A′ 测分段代价与漂移，A′ 对 B/C 测恢复 |
| B | 仅已合法提交活动末端续接 | 确定基本收益 |
| C | B + 单一不可变提示末前锚（初版 plain R3） | 定量第二合法端点带来的增量 |
| D | 以通过验收的 B 或 C 为底，分别接 DSpark、DFlash2 | C 无增益时保留 B，禁止借用未验证的草稿状态 |
| E（后置） | C32 R2 自己的双锚，不共用 R3 | 仅 v524-14 完整任务质量通过后；分别重新生成历史 |

按 `engine.rs` 与 CLI 的 `inkling.rs` 分别核实已消费区间和最后一行 logits。提示末前锚消费 P−1 行，P=1 跳过空段。若恢复点恰好是目标末端且没有后缀，须有对应的有效 logits，否则退到更早合法锚重算或冷算。B/C 没有净收益只关闭热续接，不阻塞冷算 C32 整题对照。

样本不是只测“完全重复 prompt”：普通聊天追加、客户端保留/省去隐藏思考、工具返回、最后一行编辑、同题重试、排队取消、响应流断开、提前 EOS、max_tokens 截断。每次分别用冷完整 history 得到下一步 logits；测试 prefix 只匹配到锚点之前/之后、无效锚点、修改模板、变循环遍数、改变控制器资产（TU00 中间字节负控）。同身份、同形、同合法路径才可比较逐位；异形 prefill 带来的合法数值差异需要预先锁门，不得把 stale KV 当作舍入。SWA 绕回边界 1023/1024/1025、3071/3072/3073，global history 和 ctx 上沿204800/205824，位置回退或尾写错误均需覆盖。

[T60 R01历史报告](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/t60/results/r01_20261201.md)：20次续请求的潜在省时3.772/52.233s ≈7.2%，实际实现没有收益，两臂只完成1/8，7题触顶。因此先查真实任务暴露和失败归因，不能把这一比例当作上线收益，更不能省掉 H4 的整题门。

- [ ] TU02.1 先在 CPU / synthetic Session 编写合法端点 oracle 和失效状态机：empty/prompt1、相同/不同 prefix、slot owner/generation 变化、copy 尚未完成、stale completion 到达。
- [ ] TU02.2 只实现固定R3 plain 双锚保存/恢复，快照先做只读 sidecar，默认不复用；用明确 Event 确认写完才发布。
- [ ] TU02.3 实际记录峰值、保存范围、H2D/D2H/D2D bytes、elapsed、restore 失败和降级原因；非必要状态不可错误省略。
- [ ] TU02.4 通过同形逐 ID、下一步 logits、global/SWA/scale、短卷积 reference 和 wrap 边界；故意错一代、错一个卷积 tail、错一位置必须失败。
- [ ] TU02.5 真实小任务 A/B/C 三臂对照，记录新增合法命中数与 warm TTFT，分别计等待、复制、重放、预填、解码；C 未显著新增有效命中或每解时间不降即结束 C。
- [ ] TU02.6 至少8K、32K、128K、200K 四级分测，若峰值/原容量无法保持，长上下文不晋级，仅作为容量条件候选。
- [ ] TU02.7 C 通过后接 TU03 的投机事务，分别 DFlash2、DSpark；仅自己合法历史，所有可见端点/工具/截断重新对拍。
- [ ] TU02.8 正式候选提交要能独立关闭；关闭即回当前 reset 语义，清除新实验缓存，不读取不同 schema 的快照。

**停止线：** 任何错误复用/隔离违规都是硬 NO_GO；无需把 multi-slot、SSD、跨深度 live migration 放入首个实验。新增锚只有确实改善任务成功率不降时的有效耗时才能作为后续 TU08 候选。

## 5. TU03：精确验证、暂存精度和祖先状态（P0/P1）

### 5.1 真正借鉴的是测试与因果状态合同

- [test_window.cu#L28-L57](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/test_window.cu#L28-L57) 为 Q/relative/gate/K/V/sink 六个投影给定确定性行图案：分配8608行、实际验证8600行（尾8填充），令行号/输入 plane 能定位错偏移，仅宽度一致的随机测试可能漏掉。其 M=8 检查 shared 与 separate plane 及 DP4A/MMA，不是六个不同模型训练结果。
- [test_window.cu#L65-L113](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/test_window.cu#L65-L113) 全65536种 FP8 字节对在指定 scale 下逐位对参考；同方法 1–8 宽激活输入逐位，与 double 累积比较相对误差阈值；不是所有 scale、IEEE 非有限数、所有 GPU 的完全覆盖。
- [test_tc_verify.cu#L29-L76](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/test_tc_verify.cu#L29-L76) 12节点非线性树，10个起始位置1/29/31/32/125/127/128/1021/5247/65528，按每个节点的真实父链独立重放验证 3072 输出。代码 float equality 不是跨实现逐位保证；可作为已有线性回滚的负控，不因该夹具开启树投机。
- [tree_kv.cuh](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/tree_kv.cuh#L3-L20) 在尚未正式写入的节点让后继读到等价于一次真实 FP8 store-load（含每头尺度）的值，[ink_attn.cuh#L265-L298](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/cuda/ink_attn.cuh#L265-L298) 真实调用该路径。确认路径后仍用原始数据提交，**不能用已量化后的值再次量化**。实际 [commit](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/cuda/ink_cuda_backend.cu#L2494-L2538) 将四类卷积与 KV 分成不同 launch，非全组件原子事务。只接收选中父链与正确 taps；bonus token pending；提前停止按保留的实际链 replay，[rollback](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/cuda/ink_cuda_backend.cu#L1369-L1399)。

本机 [selftest/attn.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/testing/src/selftest/attn.rs#L267-L300) 中的草稿回环覆盖 Qwen4 的 F32 DFlash2，不能据此判定 Inkling 已过门。复用 `selftest/select.rs` 的 k=1…7、j=0…k。Inkling 另用 `cmd_dump_verify_logits` 的 `ASTRAL_SPEC_FIXED` 与 `ASTRAL_DUMP_VERIFY_ALL_ROWS`，逐行按真实 draft[:j] 冷重放，包括首拒绝后未提交的尾行。对照 `inkling.cu` 持久 FP8 写入的每头 scale、全零行 scale=1 和单次量化，另验提交后的下一轮读值。

### 5.2 最小实施契约

先写已实现线性验证的祖先链 reference（树形只作为 CPU 影子 reference，不启用新生产语义）。每个假设节点/行只见已提交历史及自己的前缀，兄弟/未来不可见；将每个前缀分别独立执行，得到真正可对比的 attention/conv/next-logit。CPU 可用高精度 reference 识别纯数学错误，实际 FP8 store-load 必须对同一设备量化函数。不能在生产中用 teacher 或乱序状态测试。

| 夹具 | 故意坏样本 | 期望 |
|---|---|---|
| QKV/控制投影 | 交换偏移、stride、plane、填充8行、未初始化 sentinel | 可定位具体输出段和输入行，零假通过 |
| FP8 codec | 全65536 pair；零、符号、次正规、scale0、正常极值、舍入 halfway、饱和、非有限拒绝 | 与实际规定编码/解码语义一致；按 format 不对则明确拒绝 |
| 线性宽度 | 1/2/3/4/5/6/7/8、尾行不足、group32边界、多层 repeated visit | 同一 weight+activation mode 的单行和多行逐位或预声明精确比较；不把不同 sum order 误称 bit exact |
| 同槽父链 | 假兄弟 KV、相同 position 不同 node、小 prefix 末 token、R2缺R3访问状态 | reference 检出；禁止从 R2/R3 混取状态 |
| 事务 | Early stop、拒绝k、EOS、用户取消、中途copy错误、stale completion、ring wrap | 未合法可见的尾部不可复用，恢复到权威端点或 reset |
| 真实路径 | on/off/forced unsupported shape 或 missing scratch | 目标计数按需求变化，失败走原路；两臂都 fallback 判 invalid |

- [ ] TU03.1 将六段位置图案和本机实际几何对应，保留原量化和消费顺序，负控覆盖错偏移、相同权重不同 visit。
- [ ] TU03.2 创建逐对 FP8 codec 和 scale 临界值表，与现有 CPU/GPU reference 共用；编码语义不明先报告，不能为了过测试改参考。
- [ ] TU03.3 单行逐位置构建 committed prefix，分别检查多行 plain/verify 及多槽位置表。扩容到>8行只做独立实验，不改变当前合批契约。
- [ ] TU03.4 加入当前已提交、已生成但未发、bonus pending、草稿 feature 状态的一致性检查；写入事件、恢复检查、所有者代次统一。
- [ ] TU03.5 如现有暂存 FP8 已与正式读一致，只新增负控，禁止重复实现；若实测有差，独立最小修复，应用一次量化，不引入近似级联。
- [ ] TU03.6 将 on/off actual kernel hit 与每个阶段 GPU/graph 行数写回执，硬件 counters 因驱动 profiler 权限限制无法取时用明示缺失和 host/CUDA Events，不伪造 L2 或 DRAM 数据。
- [ ] TU03.7 全部现有 CPU 单测、真实 GPU selftest、同样质量的服务回放复验。临时插桩通过后关闭，重新测正常路径。

### 5.3 关于 SpillGate

[构建文档](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/docs/BUILDING.md#check-a-build-and-import-upstream-changes) 给出编译器 spill gate 和与实际 trace 对应的 active kernels 审计。作者称 353 kernels、35,207 launches 无 spill，公开说明明确 trace **排除了 Inkling**。你已经有 SASS/并发审计研究，建议补“实际 CUBIN digest + dispatch trace 的匹配”，不是重新上大规模形式化。静态查看 ptxas spills、register、shared bytes、cuobjdump SASS 属可行筛选；不能把无 local spill 等同于无性能瓶颈，也不调整驱动限制。如不能测硬件计数器，注明未知而非估计为零。

## 6. TU04：Inkling Router 精确 warp Top-K（P1）

### 6.1 已核实的结构差异

本机 [inkling.cu#L357-L390](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/inkling.cu#L357-L390)、[L393-L443](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/inkling.cu#L393-L443) 仍有逐专家同全表比较 rank 的选择代码；[inkling.rs#L2511-L2521](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/inkling.rs#L2511-L2521) 小窗确实进入融合路由。Tundra [router_sm86.inl#L5-L35](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/router_sm86.inl#L5-L35) 使用4×32个候选和 CUDA warp reduce_max/reduce_min，比较单调整数 key，bitwise signed zero 正则化，跨组相等选最小 ID；排名与未经 bias 的实际概率分离。**既可迁移 SM89，也可优先复用自家已通过的 Qwen4 方法**：[qwen4/hc.cuh#L214-L252](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/hc.cuh#L214-L252)，避免带入别的权重表示。

[台账验收](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/07_tasks.md#L3108-L3112) Qwen4 warp Top-K 已有18/18路由和并列测试，verify收益约0.3–1%。因此 **不重做 Qwen4、不把历史小收益直接套到 Inkling**。新实验要先量 48次访问中真正排序阶段占比，绝不把整个 router GEMV 当作可去掉的排序耗时。

### 6.2 预期上限与数值边界

[事实] [T53 64K 明细](../../../ledger/tools/t53/results/kern_65536.txt)中整个 `astral_ink_router_fused` 48 次合计 236.4 µs，占 2.6%，排序只占其中一部分。先核对 F32、ntok≤8、无 debug 路径是否命中。仅凭这份历史记录，排序专项排不到 3% 端到端收益线。若新形状也无足够暴露时间，TU04 到此停止。

如果某真实窗口总关键路径 T，排序独占关键路径 S，优化后排序耗时 S'，端到端理想上限为 (S−S')/T，其他核与重叠不变。若 S/T 只有1%，无限快排序也只能省约1%；要达到3% 项目收益线，必须先确认排序暴露足够（或结合独立设备分项解释）。假设 S/T=4%、排序快2倍，仅省2%总时间；这只是演算，不是对本机预测。

需要保留 native Inkling 的排名变换、router bias、非 bias 概率、归一化的 FP32 运算顺序、top8 顺序与稳定 ties、后续 MoE 对专家 row 的处理。Tundra 的乘除顺序与本机不保证完全相同，不能复制其整段排序计算。硬件 warp reduce 的整数转换必须证明单调，负值、−0/+0、相等边界与 NaN/Inf 明确定义；异常按项目既定拒绝/原路处理。

### 6.3 工程与测试顺序

- [ ] TU04.1 在已授权的 R3 基线记录 routing selection 与 GEMV 分开的实际跨度，8K/32K/128K 并覆盖 width1/2/4/8；数据不足先补无持续开销的计时，不写候选 kernel。
- [ ] TU04.2 选已命中的那一个 kernel，线程 lane/四组候选、单调 key 和 lexicographic (score,id) 的 CPU reference，比较完整 top8 ID/概率与旧路；故意等分并打乱 candidate 顺序。
- [ ] TU04.3 最小 CUDA 替换只改排名/选择，其他归一化保持旧表达式与访问顺序。建议新增独立实验 flag（例如 ASTRAL_EXP_INK_ROUTER_WARP；并非现有变量），默认0，未满足几何回退。
- [ ] TU04.4 精确对拍全部已支持形状、same history 选中专家、row mapping、权重、最终 logits，检查均匀、极端负数、signed zero、近 ties、边缘与异常。
- [ ] TU04.5 ABBA microbench 先测排序 kernel/融合 kernel，再整 R3 plain、DSpark、DFlash2 和真实任务。若没有显著节省、或加额外同步抵消收益，则按 NO_BENEFIT 收口。
- [ ] TU04.6 发布候选前以每解成本、P95 和精确门决定是否保留，不得因 tuning benchmark 采用另一个 sampling/量化配置。回滚只关 feature flag 或删新分派，不影响现有 Qwen4。


<a id="tu05"></a>

## 7. TU05：Q8 共享权重 × 双 base-128 数位激活（P1，核心研究）

### 7.1 它究竟解决什么

Tundra [dense_window.cuh#L10-L20](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/dense_window.cuh#L10-L20) 每32激活共用 absmax a。对有限输入，若 a>0，取 z=round(x×16256/a)，hi=floor((z+64)/128)，lo=z−128hi。z 落在约±16256；hi、lo 均可用 signed int8 表达，重构 integer z=128hi+lo。若 a=0，则全部码0、scale0，不能发生除零。此为定点双数位组合，**不是 FP16 的 hi/lo，也不是原生 A15 Tensor Core**。

权重还是一个常驻 Q8 平面。每组同一权重尺度 d 与激活 s=a/16256：

~~~text
y_group = d * s * [128 * dot_int32(W8, hi) + dot_int32(W8, lo)]
y       = sum_group(y_group)
~~~

精确整数点积之后用 FP32 缩放/累加；普通 INT8 的量化步长为 a/127，两数位的小数步长 a/16256，因此在同 absmax/group32 的理想量化上，步长细128倍，未超范围的最大绝对舍入误差约 a/32512，而 A8 约 a/254。**这只说明每组激活量化误差界，不代表 KL/成功率、速度或精度提高128倍**。极大异常值可支配小值误差，FP32 乘除/round、代码饱和和运算顺序还需测试。

[DP4A具体实现](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/dense_window.cuh#L61-L82) 每批共享加载权重，对 hi/lo 做整数点积；[MMA](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/dense_window.cuh#L85-L138) 的 16×8 tile 将两列用于同一个 token 的不同数位，四 token/tile，并不必然发两条 MMA。默认 mode1 DP4A，mode2 integer MMA，[dispatch](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/dense_window.cuh#L139-L156) M≤8，必须具有足量 scratch 和正确输入布局。

| 本组32激活的假设表示 | Payload | 说明 |
|---|---:|---|
| 普通 A8/G32 + 一个 FP32 scale | 36 B | 32码+4尺度 |
| 双数位 + 一个 FP32 scale | 68 B | 64码+4尺度，1.889× A8逻辑载荷 |
| 未量化 FP16 | 64 B | 不需该 scale |
| 未量化 FP32 | 128 B | 参考，不等于生产 |
| 双数位 vs FP16 | +4 B/32 | 6.25%逻辑载荷增量，不能声称省激活内存 |

对 o_proj K=3072，单行 96×68=6528B，A8 3456B，FP16 6144B；宽8时分别 52,224/27,648/49,152B。在独立 q/k/v 三 plane 的 K=2304、M=8 历史形状，scratch 假设 3×8×(2304/32)×68=117,504B（约114.75KiB）。这是临时逻辑工作区，不是模型常驻新增量；具体 allocator alignment、生命周期、FP/Q8 平面是否同时保留和额外 graph buffer 必须实测。不能从已有 A8 激活反推出丢掉的残差，必须从现有未量化 v 产生两数位。理论整数累积范围以 group/warp 的实际 partial 最大值验证，不允许 int32 溢出改变 dot 的符号。

### 7.2 为什么和你的 D5/C32 直接相关

[D5报告](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md#L92-L100) 实际是在 A100、BF16 权重、逐 token 激活模拟（W16A8），多处跨遍量化；C32 R2 动态 INT8 raw KL 0.06085，保留第一遍 FP 改为0.01196，H128+首遍保护0.00575。首遍激活误差是该项目已经有实验证据的问题，不是新文章推测。两数位能否在同一 W8 权重消费路径减少首遍误差，而且性能比 FP 保护更好，是一个未做的新小实验。

不能直接宣称 Tundra 重现 D5：原实现是 group32、M≤8 的短窗，D5 是五处 W16A8 模拟，脚本默认截到 128 个 token，每条最后至多 64 个位置计分，没有实测长预填内核。当前本机已有 [q8_store](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/inkling.cu#L581-L588) 从同一个 v 输出量化激活以及可选 FP16；[合并注意力/量化](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/inkling.cu#L1265-L1268) 能获得量化前 v；[O投影消费端](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/inkling.rs#L2427-L2442) 读 qa_attn，[L605-L635](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/inkling.rs#L605-L635) 按单行/短 verify/长 prefill分派。候选从相同 v 生成三套表示（离线调试清晰，生产仅所需一套），只替换一类消费者，避免重新 quant 权重、切换 layer norm 或改注意力输出。这是比整包迁移更干净的因果控制。

### 7.3 可独立否决的最小实验

首先在原版固定 Mini R3 做 diagnostic，与 C32 R2 自己独立复制对照。测试范围只选核心物理层 L6..17、第一遍的 o_proj（按现有真实访问 index 核对），其他遍、Q/K/V、门、FFN、shared 权重、C32/其他 adapter 开关不变。

先同一 W8、同一量化前 v 做 Q0 对 Q2。逐形状记录真正消费的是短行 A8/DP4A 还是较大形状的 F16 路径。若该处没有可重复的精度损失，停止 Q1。保存 logits 时注明原始或已 softcap，评分只应用一次 softcap30。

| 实验臂 | 固定项目 | 变量 |
|---|---|---|
| Q0 | 同一组已部署/研究 W8、相同输入历史和路由 | 原 A8/G32 |
| Q1 | 同 W8、同 32-channel group、同 absmax | 双数位/G32 |
| Q2 | 同 W8 解码尺度、相同输入，控制 accumulation | FP 输入同权重（高精激活参考，不是 BF16 全模型） |
| Q3（诊断上限） | 同 W8，非 o_proj 后续一致 | 所有第一遍敏感点保 FP，独立报告算力与激活保留总成本 |
| H 因子（后置） | Q0/Q1独立成败后，固定旋转/符号/权重重编码且相同预算 | H128 on/off × 首遍表示；不混合两种新机制 |

**阶段 A（CPU/离线）**：采集项目已经授权生成的匿名研究输入或 synthetic 激活，逐组检查整数编码/参考 dot，a=0、1-epsilon、halfway、极值、一大 outlier、交替正负、随机、非有限拒绝；将 same W 的普通/双数位/FP 输入结果比较，不用反量化后的 W8 伪装全精度。记录绝对误差、相对 L2、中间层 L6-L17各遍、首个错误位置、原始 logits 及 softcap30 后分布（Inkling ~200,058有效维以模型加载为准）。要先确认对比口径、ID、掩码、归一化，教师 logits 不作为下游写历史。

**阶段 B（SM89，短行）**：使用真实 W8 矩阵几何，固定 F32/FP16 输入来源先测 1/2/4/8 行、DP4A 与 MMA 分别。测 pack、权重读取、compute、归约、scale、与上游融合是否失效、显存/寄存器/静态 SASS spill。比较时计完整生产者→消费者，而不是只测预展开后的 dot；实测每种 M 的 active dispatch、占用与 fallback。仅当真实关键路径有收益且 Q1 对 Q2 数值差距确实收窄才扩展到固定 R3 模型，优先 plain 无草稿。参考 Q0/Q2 同形；高位/低位模式之间运算顺序不同，不能要求各自不同算法逐位相同。

**阶段 C（模型/真实任务）**：验证固定原生 R3 在相同 long history + <=8 verify row 的自由生成，再验证 C32 R2（须先过 v524-14）。重跑 A1 原版和改造版的代码、反事实世界、工具、多 token自由输出和长文。每臂独立产生自己的 causal history，诊断可固定 prefix 或 writer/reader off-diagonal，但不同精度不可共用生产 cache。若启用草稿，DSpark、DFlash2 各自的接受率及 tail response 要测，不给权重精度收益重复加草稿收益。若只关心 将 D5 外推到长 prefill，需要另外设计 M>8 的 kernel/收据，不能把短窗结果或理论 tile 外推。

### 7.4 建议验收门槛（尚未运行）

选用预声明配对指标。定义同一真实 W8、同一固定历史上的恢复率：
R=(KL(Q0)−KL(Q1))/(KL(Q0)−KL(Q2))。
参考分布须在三臂相同；只在分母稳定显著为正时解释。建议先导 R≥0.5、独立样本方向一致且无明显新错误；若 Q1 接近或优于 Q2，计算端到端质量/延迟，若 KL 无显著改善，停止新 kernel。不能把这个比例与 D5 历史跨实验 KL 数直接相除。正式任务主终点使用 v524-14 的 paired worlds、多 token/工具非劣门；先导只能决定是否扩大，不能宣称 NI。只有在同质量下比当前选用的 A8/FP 首遍保护实际更划算才保留；整个 pipeline 估算不能达到可观测收益（候选阶段建议≥0.10ms/轮或本机实测≥3%关键路径、独立长文例外）则止损。若其价值只是提升精度，明确作为质量专项，不报速度收益。

- [ ] TU05.1 固定现有 D5 证据、A1与C32两个身份；先核实原始和 softcap 的分开评分，不使用旧错误混合口径。
- [ ] TU05.2 实现纯 CPU 数位/scale/点积 reference，测试阈值、随机组、int32 极限、scale和零值，负控故意交换 hi/lo 或去掉128权重。
- [ ] TU05.3 同 W8 三臂，仅第一遍 o_proj，先在已有合法高精 v 上导出小型验证张量；不记录真实私密生产明文。
- [ ] TU05.4 写同形 per-row 真实基准，验证 DP4A/MMA hit/fallback、时间、显存峰值；分别测 M1/2/4/8，不假定 Tundra M>8 可用。
- [ ] TU05.5 加一个默认 off 的实验精度选择入口，按 loop identity / visit / projection 选择；不创建每遍一份权重副本、不从已经 A8 激活重建 lo。
- [ ] TU05.6 端到端每臂独立写 KV/conv，记录质量/时延/显存三条账；所有阶段过门才做 H128 因子。
- [ ] TU05.7 若 M≤8 节省不足、质量提升只在短 NLL 或不能接受工作区增长，就保留论文诊断，不开启更贵 prefill kernel。回滚关 flag 并失效对应精度资产的 cache。

## 8. TU06：保持网格的调度让步（条件项，v524-06）

Tundra [prefill_yield.hpp#L62-L75](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/program/prefill_yield.hpp#L62-L75) 明确区分 exact（原 grid 只在已有 chunk 边界让出执行）与 fast（缩小到 grid 的合法因数）。[PipedRound](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/program/prefill_yield.hpp#L82-L114) 只记轮开始时已活跃的组是否欠一次 work window；已完成/取消清账，避免未来新到任务一直推迟结束。外部64泵保护是其自身实现，不直接作为本机时间/公平阈值。[外部 BGEN](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/q4lite/q4_serve_batch.hpp#L1-L16) continuous batching 只证明普通跨槽前向，MTP 单序列，Loop 单槽，不构成比本机8行多会话投机更新的证据。

Y0/Y1/Y2/Y3 对应[主路线 06](../1226/README.md#r06) 的 A/D/B/C。D 已有在验候选，复用其同窗证据。固定形状下先查等待是否移到中后段，再决定是否缩块。

| 臂 | 改动 | 量化指标 |
|---|---|---|
| Y0 | 现有同窗基准，主会话/2子/4短请求固定独立到达 | 队列与 GPU 时钟时间线 |
| Y1 | 精确保持4096原块，仅已完成块之后让步；已活跃writer按本轮职责 | decode 首段、mid-output P95、累计等待、公平 |
| Y2 | 只有 Y1 不够且确为整块阻塞时，试2048 | 形状变化带来的 GEMM、graph、TTFT 和吞吐 |
| Y3 | 只有 Y2 仍未解决且有足够收益上界时，试1024 | 同上；不同形状只在声明的精度门评估 |

不能在已经提交 CUDA block 的中途执行 host 让步，不能承诺解决328ms。记录 event 边界和真实 kernel workload；先用 CPU trace 回放证明事件序列、完成/取消清债、不会无限饿死背景会话，固定到达（非只有 closed-loop worker）；延迟统计区分 TTFT、首个输出段、任意相邻输出 gap、P95 完整任务。加速来自更短输出、故意拒绝请求、排队丢失、工具外部变化的臂全部无效。

- [ ] TU06.1 使用 v524 05 的具体时间线归因，late request 在哪个 chunk/同步边界等待；不确定就留诊断。
- [ ] TU06.2 读取同 4K 的 A/D 固定到达和逐请求回执，核对已开流与未开流、恢复和新算、初段与后段。仅在证据缺口明确时补测。
- [ ] TU06.3 若停顿明确在长 chunk 内，才做 2K、1K（分开）与各自合法形状对拍；活动页、复制、graph capture overhead 分开记账。
- [ ] TU06.4 真实任务成功率和每解时间守门，主会话/后台按相同到达全样本统计，P95 总耗时不超过1.03，无新增 starvation。
- [ ] TU06.5 若首段后空档未减少或 aggregate goodput 降、任一请求类未过质量门，回未修改调度策略。不会为 Tundra 改成新 BGEN 协议。

## 9. TU07：Inkling 前缀重复的 DSpark lookup（P2/条件）

[lookup.hpp](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/lookup.hpp) 只在已提交前缀中反向扫描8192，寻找长度3..32的匹配，优先更长、并列最近；恰好匹配3个最多提议3，其他最多7，再按剩余空间和已存在历史截断。树含当前 anchor，因此最多8行。未命中使用原 DSpark。该路径在 [ink_cuda_backend.cu](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/engine/src/inkling2/cuda/ink_cuda_backend.cu#L2421-L2447) 仅满足单槽、DSpark ready、指定设备等条件，不是 Qwen4 的新机制/通用 DFlash2。保留更好的 native lookup 的可能性，**在本机必须单独针对 Inkling R3**，因为 Qwen4 已有 lookup 研究和实际路径。

[事实] [T56 执行记录](../../../ledger/docs/07_tasks.md)仍为 DEFERRED。短样本 n=4/8 命中轮不足 15%，n=2 的 sc 为 19% 和 1.1 个接受，缺 DSpark 同轮增量。只有新复制类轨迹或未覆盖的 n=16 配对证据才重开。若图内已生成下一轮草稿，不得把其成本计为已节省。

- [ ] TU07.1 以固定 R3 自己的 committed trace 构建纯 CPU bounded reverse scan oracle，负控 stale generation 或来自用户不可见尾部的命中、跨槽、overlap 与 EOS。不得用未提交 draft token 作为历史。
- [ ] TU07.2 在已授权的独立重复代码、工具 JSON、结构文本、普通 prose/math 中离线影子比较现有 DSpark 窗口与 lookup；匹配最多8192只是初始候选值，3/7提议不超过原8行；无候选则原路，无需预创建新索引。
- [ ] TU07.3 同一轮、同一前缀比较。命中轮≥15%、命中后比 DSpark 平均多接受≥1 个、计入查找和重建后的净收益上界≥5%，三项齐备才申请设备验证。
- [ ] TU07.4 先过 TU03，按 [Inkling 逐位判定](README.md#inkling)验证 greedy 与合法 sampled。分开测 DSpark、lookup shadow、lookup enabled、最强同配置 DFlash2。只有改变抽样协议才另做 TU01 型联合分布证明。
- [ ] TU07.5 线上候选模型有效 token/ms 至少+3%且 seconds/success 不回退、P95≤1.03、真实工具质量非劣；关闭时不用额外读写历史，若净收益不足就结束，不能改走较弱 R3 baseline 证明 C32。

## 10. TU08：整合、验收与回滚合同

### 10.1 运行顺序与并行化（不改变现有路线）

| 阶段 | 前提 | 实际工作 | 结束后交付 |
|---|---|---|---|
| S0 CPU | TU00 | 基线标定、概率合同、身份负控、离线 trace | 3,600组及边界 tests、收据 schema、负控结果 |
| S1 原生 R3 | 13 的冷算基线及身份负控 | TU03 先验边界，再 TU02 依次测 B、C | 合法端点、失败例、复制开销，允许只保留冷算 |
| S2 kernel | 可信 R3 冷算，确认真实命中和缺口 | TU04 先估排序上限，TU05 先做 Q0/Q2 | 独立决定是否写候选，无需双锚成功 |
| S3 调度/草稿 | Qwen4 06 独立推进，Inkling 受 T56 约束 | TU06 读已有回执，TU07 先离线 | 固定到达尾延迟和同轮净收益 |
| S4 Loop研究 | v524-14先独立过门 | C32 R2逐项复验对应新技术，不复用R3 state | 与最强同质量R3带最佳草稿对照 |
| S5 晋级 | 质量和实际收益均通过 | 所有新增 flag 默认 off，静态/Host/GPU/服务对拍、隔离 canary | 由用户另行决定生产切换；旧启动参数/二进制可回滚 |

CPU-only 测试、模拟和台账复算能并行，不同时占真实4090进行 ABBA。GPU 窗口必须另行安排、不抢用户当前进程、不主动停生产，不调频降压或硬件限制。第一轮不是要求移植 Tundra；最小变更只从既有项目入口实现每个契约。建议 TU 编号作为研究附件，正式任务编号和 PASS/NO_GO 仍使用 ledger 中进度，不把提案写成已完成实验。

### 10.2 统一验收（严格区分三种实验）

| 类别 | 硬门 | 性能门及止损 |
|---|---|---|
| 精确优化 / 纯测试（TU01/03/04） | 同形、固定实际输入、词表/量化/语义不变；所选专家/输出 ID/状态正确；概率守恒负控通过；不合法输入失败关闭 | 真实热点改造有望≥0.10ms/轮或证实独立长文价值；正式窗口≥3%有效吞吐或预注册专项门；否则仅保留便宜的测试或不保留 kernel |
| 状态恢复 / 调度（TU02/06） | slot generation、合法所有者、asset identity、事件完成、回滚、取消、未发尾部都过；现有上下文容量不缩水 | 新增有效命中且秒/成功任务降低、主会话 P95≤1.03、后台不饿死；所有队列/拒绝/超时纳入统计 |
| 数值/行为变化（TU05/07、C32） | Fix train/dev/confirm by world/dataset/date；同质量和真实任务解题；不可只比 PPL/NLL/首 token；工具失败、截断与重复必须计失败 | C32 采用已有 H1 +3pp且下界>0 相对R2，H2 胜最强等参/等成本R2，H3 vsR3 95%区间下界>−3pp，任一域点降>5pp阻止；H4 每解墙钟比95%上界≤0.90，P95比≤1.03。未统计足量只称 pilot |

H1–H4 不是每项短小精确测试都需要进行的论文验证，但**部署循环降深或行为变化**不能放宽。已有 [C32 预注册协议](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/C32-Paper-Research-20261224/docs/04-Preregistration-Experimental-Protocol.md) 具体以台账最新封存合同为准。C32 历史 Base R2→R3 gap closed 95.4%（NLL 3.2050→2.2463 vs2.2001），不是整体任务恢复率；Mini transfer95% CI 与严格反事实 pair 尚需大样本。A4历史R2 plain184.5 tok/s < R3 DSpark200.2 tok/s，减循环访问并不自动胜过草稿。TU05/06/07 独立通过后才组合，不把收益百分比相加/相乘。

### 10.3 调试与回滚清单

- [ ] TU08.1 各阶段完整保留 raw aggregate receipt、manifest、测试命令、执行 SHA、模型/草稿 ID、失败或跳过原因，记录候选与实际生产身份不同。
- [ ] TU08.2 测最小差分：每次只开一个候选 flag；组合只在单项通过后，组合仍需重跑而非沿用孤立指标。
- [ ] TU08.3 先断言测试实际命中；若因“不支持的 GPU/形状”回退，标 FORMAT_BLOCKED/NOT_RUN 等真实状态，不填 PASS。
- [ ] TU08.4 所有相关 Rust 单测、格式/Clippy、GPU selftest 和实际服务质量门均需该构建真实执行；Host CI 不能替 GPU。
- [ ] TU08.5 恢复失败、overflow、模型身份不匹配、未合法交付的尾部或文件内容变化，回原 reset/plain 语义；不能静默吞错继续解码。
- [ ] TU08.6 仅在已明确授权的 GPU 时间窗做真卡测试。配置和账本新项在独立分支，不自动合并生产；提交候选时提供关闭 flag、旧二进制/旧 schema 和验证原路恢复的步骤。
- [ ] TU08.7 最终决策：PASS 表示通过预注册质量和净收益门；NO_BENEFIT 保留可信测量；NO_GO 说明违反哪个门；BLOCKED 写缺的输入/工件；NOT_RUN 不推断任何结论。

## 11. 直接采用、条件采用与去重边界

本节只作为防止重复开工的索引：

| 外部发现 | 本机查证 | 实际动作 |
|---|---|---|
| Inkling 合并 attention、gate、Q8 输出 / 短窗 global 4/8行共享 | 本机 [astral_ink_attn_merge_q8](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/inkling.cu#L1243-L1282) 已融合，[几何共享](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/inkling.cu#L1187-L1205) 已有 | 只补 TU03 的精确测试 |
| Qwen4 HC Q8 bigblk | [Tundra](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/pr_harvest/hc_q8_bigblk.cuh#L319-L341) 硬 cc8.6；本机[qwen4 HC≤8](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/hc.cuh#L155-L179)、[HC fused quant](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/gemv/hc_mix.cuh#L5-L12) 已有 | 只借 actual dispatch 负控；不改 SM gate 为89去跑不同几何 |
| Expert profile 自动迁移 | [3827fb3](https://github.com/alesha-pro/Tundra/commit/3827fb3f079be1d3dd4f5f96c71575e3db9ec8aa) 修复按层顺序把前层填满后层空置；本机全部专家常驻 | 在将来超过VRAM模型有真实 cache miss 时研究跨层最低配额；当前不引入 expert offload |
| Warp router | Qwen4有，Inkling当前仍有 rank 对全表 | TU04 仅对 Inkling 当前热点 |
| 低比特紧凑 trunk | 外部 Q8_0 planar/Q8_ROW 改变 dense/output 算术；本机已有 Q8 和 mixed | TU05 同 W8 仅首遍激活，避免重新量化整模型 |
| 资产复用、双提示锚 | Qwen4已较完善，Inkling worker仍重置 | TU02 针对固定 R3；TU00同尺寸中间修改负控 |
| 连续批和 lookup | 当前 Qwen4已有8行多槽、lookup；外部 Inkling单槽支持 | TU01/06 补合同，TU07 仅 Inkling |
| 形式化测试与 SASS | 已有轻量并发验证和 roofline 研究 | TU03 实际路径证据，不重复铺框架 |
| 跨深度状态、完整 persistent kernel | 历史 R17 cache clone NO_GO；L3 persistent收益不达10%门 | 继续封存，不以这次外部项目为重启依据 |

## 12. 给后续 Agent 的第一窗口执行摘要

1. 先用已有预检锁定产物，TU00 只补缺项。TU01 在 4090 主机上做 CPU 负控，无需 GPU。本机只改代码和文档。
2. 在第13项原生 R3 的既定窗口内，只做 TU02 的合法 prompt-anchor 与 active-tail；TU03 验证真实状态和回滚。真实运行 trace 决定是否有增量命中并计算实际复制成本。
3. 在可信 R3 基础上先量 Inkling router 排序暴露，TU04 若上界低则停止；独立 TU05 小矩阵与同 W8 首遍激活三臂，拿到质量与计算的真实 Pareto。TU05 不动 coda 权重、不重训 C32，不为支持文件格式强制换模型。
4. Qwen4 混载以 v524-06 的同 grid 对照先完成，只有定位真实阻塞才缩 chunk（TU06）；Inkling lookup 只在已知新收益上界后开（TU07）。
5. 每个候选单独交付代码差异、CPU/GPU收据、实验 trace、失败例、质量报告、显存预算、回退验证；若结果无益，使用 NO_BENEFIT/NO_GO 关闭，不花数周追逐无实证的小优化。

**最终建议：优先投入低成本且保护未来实验可信性的概率/事务回归，再利用 Inkling 原生 R3 的恢复窗口和 Router；双数位激活则是最有研究价值的数值专项。它能让你在已有 C32、D5 的“首遍精度保护”问题上做一次独立、明确、可证伪的探索，不需要放弃当前 Qwen4 生产与已有路线。**

### 附：主要源材料索引

- [Tundra 仓库源码](https://github.com/alesha-pro/Tundra/tree/318c58b348c3f62e10071786a710fa847444a795) / [最新 Inkling SM89 commit](https://github.com/alesha-pro/Tundra/commit/318c58b348c3f62e10071786a710fa847444a795) / [Inkling配置及测试](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/inkling/README.md) / [公开回执](https://github.com/alesha-pro/Tundra/blob/318c58b348c3f62e10071786a710fa847444a795/downstream/docs/BENCHMARKS.md)
- [本机 main 固定源码](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) / [v524 固定计划](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md) / [台账任务清单](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/07_tasks.md)
- [D5 跨遍激活量化](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md) / [T60续接证据](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/t60/results/r01_20261201.md) / [NVIDIA Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html)
