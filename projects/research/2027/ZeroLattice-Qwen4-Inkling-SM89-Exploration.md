# ZeroLattice × Qwen4 / Inkling：RTX 4090 单卡推理后续探索方案

> 版本：1.0 · 2027-01-01（北京时间）  
> 性质：源码级独立探索合同草案；供后续 Agent 接力执行。  
> 证据：前一轮两位 Astra 6.2 Max 独立审计 + 主审交叉核查；本次仅整理计划，**所有新实验均为 NOT_RUN，未改代码、权重、生产配置、硬件或台账**。  
> 适用：RTX 4090 SM89（24 GiB）、Xeon Silver 4216（16C/32T）、62.5 GiB 可用 RAM、PCIe Gen3×16；Qwen4-35B-A3B 为服务主线，Inkling-2-Mini R3 为循环研究线。  
> 固定参考：本地引擎 main `0e0f3e7041368a412c7a1033a574ce223da0e9dd`，台账 4090-report `3f333ab005f202bd06a5224223d33085a6d8da9b`（v3.0.561）；外部 ZeroLattice main `92c8d607c16317ea58846546dfeb60991601c4f2`，论文 2612.47041v1，模型 revision `c6333270592da8846106b8d5d34f4db30b1ac182`。[S1–S6]

---

## 1. 执行摘要：值得做的到底是什么

ZeroLattice 的价值不在于直接把 95B 模型迁入 4090，而在于它把混合循环/稀疏注意力模型的权重、状态、采样和调度做了系统级协同设计，并公布了相当多负结果。其最值得引入的是两项低成本研究方法：**把已命中前缀的极短 prompt 尾段纳入已有的 decode 批次；按专家实际路由和投影输出误差优化等显存精度分配**。此外，应把投机拒绝分支的反例加入正确性门。候选词表上界筛选是独立研究储备，先证明 CPU 可行性和实际收益；不能用 5090 的收益替代 4090 的实测。

| 优先级 | 工作包 | 当前建议 | 核心交付 |
|---|---|---|---|
| P0 | ZL-00 证据冻结与真实轨迹普查 | 立即可做，零 GPU | 最新身份、trace 分桶和重复探索清单 |
| P0 | ZL-01 短尾合批 / 快速 admission | 首选，零 GPU 先验 | 真实三会话回放模拟；有收益才实验分支 |
| P0 | ZL-02 rejected-prefix 反例与所有权 | 可并入既有正确性门 | CPU 差分测试、原生状态负控 |
| P1 | ZL-03 等字节专家/投影精度 | 等 MQ 出结果后离线 | 路由—误差—字节分配，留出集评估 |
| P1 | ZL-04 目标 head 保守上界筛选 | 仅 CPU 技术储备 | 支持 top-k / top-p 的数学及浮点合同 |
| P2 | ZL-05 RAM/SSD 分层恢复 | 仅真实容量压力触发 | 独立回放，事务化恢复及资源实测 |
| P2 | ZL-06 压力测试和可观测闭环 | 继承当前 MQ/MX/M4c | 同条件真任务端到端验收 |

**总原则**：保留现有 Qwen4 FP8 KV、xhigh 思考、Swift overlay、DFlash2/既有投机策略和 Inkling R3 原生循环语义。只做只读证据筛选，GPU 资源必须在当前 Z10/MQ、两小时会话压力、Inkling Thinkingless 队列结束之后由用户另行安排。任何实验都不得将缓存压缩损失、减少推理预算、减少有效上下文、降低工具任务质量或减少并发能力计作收益。此前已否决的低位 V、12 bit HC、persistent megakernel、Inkling 多行专家布局等，不借此重启。

### 1.1 最小可交付结论

- 短尾合批：只给真实命中短尾的请求参与，若不够多或会牺牲正常投机，不实现。首先查现有 merged verify 能否承载不同 lane 的已知 token。
- 负控：验证 GPU 上接受轨迹与串行原生轨迹一致，未接受的节点不得污染任何有效 slot。不是另造一个回滚机。
- 专家精度：我们的 Z10 已做层级混合；研究改进到投影/专家级能否同字节更高质量，不重新发明 2 bit codec，也不把 KL 直接转换为编程成功率。
- Head：优先证明现有混合 head 上的保守筛选是否有净收益和内存空间。没有安全候选、全 fallback 或质量不符均可直接关题。
- SSD：用户的 PCIe、CPU、内存压力与上游机器差异极大。只在确实需要额外容量、且 RAM 停放不能满足请求时探索持久化层。

## 2. 原始结果复核与可迁移边界

### 2.1 模型与显存

| 项目 | ZeroLattice 作者数据 | 对本机意义 |
|---|---:|---|
| 参数 | 95.2B 总 / 6.7B active | 95B 模型，不是 Qwen4 或 Inkling |
| 结构 | 32 GDP + 8 DSA、512 shortcut latent experts | GDP 不是 Qwen GDN，也不是多遍 Inkling 循环 |
| 原生 MXFP4 模型 | 58.10 GB（54.11 GiB） | 超过单 4090 |
| 压缩运行时基座 | 26.5191 GiB | 已超过24 GiB约2.52 GiB |
| 词表代理 | 0.422 GiB | 额外常驻 |
| MTP-3 | 0.495 GiB | 额外常驻；非 Qwen4 DFlash2 |
| 运行时权重总计 | 29,460,394,752 B = 27.4371 GiB | 不含 KV/状态/图/工作区 |
| HF 七个 SafeTensors 分片 | 26.7865 GiB | 与运行时 .zlbin 不是同一布局/字节 |
| 文件标称 2.18 bpw | 原始 JSON moe_bpw=2.1773 | 仅 routed MoE；不是全部95.2B的平均 |

假如用全部 95.2B 权重作分母，基座文件落盘字节粗算约 2.39 bit/param（含其元数据及高精度部分，不是正式量化 bpw）。24 GiB 满载时理论总预算约 2.166 bit/param；预留 2 GiB 缓存及状态后约 1.985 bit/param。实际还需要 CUDA 工作区、输出头、页表等，因此不能声称移植编译参数就能运行全 GPU 95B。若将来单独研究 NemoChonk，应另立模型选择和计算/驻留合同，不占用本项目当前队列。

### 2.2 速度：必须区分测量口径

| 作者指标 | 测量口径 | 数值 |
|---|---|---:|
| plain decode B=1 | 原生引擎 | 320.43 tok/s |
| B=1 graph replay | 不等于 HTTP | 332.90 tok/s |
| llama.cpp 8899c49 | UD-IQ2_XXS，F16 KV，不同量化与测法 | 202.98 ± 5.42 tok/s |
| 2K prefill | stock 420 W 5090 | 10,069.7 tok/s |
| 32K FP8 / ZL2 prefill | 同上 | 8,669.2 / 8,441.7 tok/s |
| B=8 同提示 graph | 聚合，路由重合度高 | 1,745.58 tok/s |
| B=8/16/32，100K共享前缀、c1024 | live 聚合 | 867.58 / 943.11 / 965.66 tok/s |
| B=8/16/32，c2048 | live 聚合 | 790.42 / 918.40 / 945.25 tok/s |
| novel0 / hard C++ | 接受 token | 504.64 / 313.51 tok/s |
| 提示内代码编辑 | 仅思考结束后，提示已有内容 | 1,830 tok/s |
| SWE-bench真实轨迹 | 295,117轮 | 2.47 accepted tok/轮 |

c2048 共享前缀的每流平均分别约 98.8、57.4、29.54 tok/s，64 个输出 token 的实验不含接近 13 秒的前缀预热。已有的 1,830 tok/s 是可复制代码的条件性吞吐，不是所有编程任务吞吐，也不能与用户 200K xhigh 真任务直接比。

论文所称 87.7% 非 MoE 读带宽来自权重表分析：GDP 28.9%、共享专家/路由23.8%、输出头20.8%、路由专家12.3%、稠密 FFN 7.8%、DSA6.3%（舍入误差）。原始全读估算3.88 GB/步，筛选后3.46 GB/步，完整 DRAM 计数未测。不能移植到我们的 Qwen4/Inkling 权重流量。两流隔离消融 B1 278.06→320.43 (+15.2%)、B8 1479.04→1745.58 (+18.0%) 有明确数值；但本机模型结构不同，见第3章。[S1,S7]

### 2.3 质量：真实能力不是最大上下文或通过率标题

| 评测 | ZL | 对照 / 限制 |
|---|---:|---|
| AIME 2025 avg@16 | 448/480=93.33% | 30题×16次，maj@16 29/30，非480道独立题 |
| LiveCodeBench v6 | 469/525=89.33% | 175题×3，题目聚类95% CI 84.95–93.33% |
| BFCL v3 | 278/300=92.7% | simple/multiple/parallel 指定组合 |
| SWE-bench Verified 首轮 | 39/50=78% | llama.cpp 42/50=84%；50步上限 |
| SWE 非对称重试 | 41/50=82% | 仅ZL重试2个达到步限的任务，不是对称结果 |
| Terminal-Bench 2.0 | 28/50=56% | llama.cpp 32/50=64%；18 vs10超时；1.53×只统计25个双方干净成功任务 |
| MRCR 短预算对照 | FP8 18/20；ZL2 15/20 | 低位缓存质量损失 |
| MRCR 完整预算 | FP8 19/20 | 只看30条中≤128K的20条，不能与2M主张合并 |

作者 WikiText-2 的 PPL 6.4512 vs llama.cpp 6.1252 比较了不同位置计分掩码、不同权重检查点，不能判谁质量更高。ZL2 采用 RHT-128、8维码本、FP16 scale、页边界包围盒和四页 FP8 热窗口，跨8层每 token 1,424 B，FP8 5,280 B，3.71×压缩；2M 容量依赖该压缩，同时关掉 draft 和 shortlist。

| ZL2 post-hotfix 试验 | 显存峰值 | 冷 prefill | 单针/检索 |
|---|---:|---:|---|
| 128K | 29,893 MiB | 17s | PASS |
| 500K | 30,417 MiB | 71s | PASS |
| 1M | 30,001 MiB | 159s | MISS |
| 1.5M | 30,715 MiB | 256s | MISS |
| 2,097,152 | 31,421 MiB | 364s | PASS |
| 3×500K独立 | 31,565 MiB | ~70s/路 | 1/3 |

此前 chunk1024 的部分结果好于这组，不能用不同配置的最佳值拼一个能力承诺。受限窗口外仅凭单针成功不能证明多轮编程能力。粗筛仅保留512页，2M时覆盖约1.56%；作者也提出需进一步 RULER 多针扫描。对本机 v561 的低位 V NO_GO 不构成反证。[S1,S2,S3]

## 3. 与本地实际源码、台账对照（排除重复）

### 3.1 当前工程约束

- Qwen4 GSQ-RCO 混合精度，生产现用3-bit专家；Z10 候选保留30–34层旧专家，其余 v3.5 混合 IQ3_S/IQ4_XS/Q4_K 等。额外1.99 GiB，回收 NVFP4 专家相对旧方案的 KL 改善比例1.005 [0.912,1.118]。GPU selftest 在新主线1082/1082，584项CPU测试；两项减少是删去无用内核。**候选不是已上线模型**。
- 新引擎 main 0e0f3e7 办结17 PR（9合入，4小实现替换，4拒绝），Pi 四组各102条一致，速度不变，HTTP含长 schema 引用链防崩溃；尚未部署。生产目录92f063c及修好的 gateway / @3，台账记录服务保持停止；不声称当前在线。
- Z10 QXM 173,173 token 冷14.437s，暖175,142中173,473命中187ms。QXP（预先冻结）4,310MiB池、实际双路165,010+177,054=342,064 token，无换出，命中 TTFT P90 414ms、最大711ms、最低空闲531MiB。新门448MiB不取代旧3,800池的1,024MiB门；4,310还需两小时真任务 soak，尚未做。
- MQ 近似名 off 76.8→93.7%、首次留出74→92%、thinking 93.8→93.3（区间跨0）。M 首5轮完成但汇总未开；A新5轮与后续M5按合同。两次超时但隐藏测试通过，须两种算法并报，取对 M 较差结论。不得根据 KL 或专项成绩默认换模型。
- Qwen4 低位V（FP8 K固定）短/长序列新增 KL 门 0.0016；4bit +0.0065/+0.0098，3bit +0.0174/+0.0290，3bit Hadamard +0.0071/+0.0101，全部失败。4bit可能抵消大部分专家收益（不同序列，只可比量级）。不重新打开。
- Inkling R3 原生不变：R17 复制低遍状态曾失败，C32 R2 7/48 vs R3 48/48、按成功时间21.2×慢；R4-B 另有研究合同。真实 tool 的 Thinkingless 实验继续按原计划。现 v558 204800 prefix 已19/19一致，不能当三独立长会话或训练循环能力证明。[S4–S6,S8–S11]

### 3.2 架构对照清单

| ZeroLattice | 本地已有实现 / 约束 | 真正新增探索 |
|---|---|---|
| 两流并行 (MoE ‖ mixer+shared) | Q4 HX30 `ASTRAL_Q4_PAR` 已将共享专家/路由、GDN wab/QKVZ、QSA prep/index 分流，约3%，16次逐位一致 | 不前移有实际依赖的 MoE；仅保持旧事件验证 |
| 2-stream shortcut | NemoChonk 从 mixer 前两路独立残差读取 | Qwen4 是 mixer/attn_hc 更新之后 mlp_hc 路由；不能直接提前 |
| 目标输出头筛选 | `cand_rows` 对已算完 logits 筛选；当前 head 65,536 Q8_0 +182,751 NVFP4；HX36 已部署历史混合头 | 尝试证明省掉目标行读取的保守上界，与后筛选明确区分 |
| prompt-local suffix | T53、T56、T57 及 EnvDraft 等已研究 | 不再复刻复制式 1830tok/s 项目；仅真实同 anchor 新证据 |
| 真实 batch / fast_tail | 已支持一至四会话8行 merged verify，Q4-25 让出、Q4-26 共享 prefix pool、主机停放 | 独立会话已知短尾 token 与生成 lane 合批；前提是实测高频 |
| GDP scratch/replay | LazyRec[2]、GDN/PLE延后提交、状态/页隔离已有 | 独立错误分支负控、跨页和交叉会话回归增强 |
| ZL2 2bit KV | FP8 K/V，v561低位V三臂NO_GO；独立 QSA索引 | 保持现精度，不偏移 2bit 量化验证门 |
| HugeTLB / io_uring | Q4-24 mmap+cuMemHostRegister，无损 host park，MemFree guard，PCIe pinned约8.1GB/s | 真容量压力下考虑 SSD 寒冷页，先证明分层事务和资源成本 |
| Per layer/VIP experts | QX2–QX5及Z10已做逐层混合精度 | 同字节条件化的逐专家与投影审计 |
| Zero-PyTorch | 本地 Rust/CUDA 原生，无 Python GPU 热路径 | 无需重写 C++20 |

证明代码锚点：外部 [engine.cpp L764–878][S12] 与本地 [launch.rs L219–420, L425–432, L556–575][S13]、[session.rs L331–366][S14]，本地模型 CPU 参考 [model_ref.rs L281–301][S15]；台账 [07_tasks L3081–3087][S16]。上游采用原生 GPU GDN/GDP state 时禁止依赖不同浮点归约顺序的逐位证明，仅使用已冻结合同。对 Inkling 循环需继续按 (物理层, visit, state_slot, session_generation) 独立关联，禁止按物理层误共享不同遍的状态。

## 4. ZL-00：冻结基线、建立离线可复用证据

**目的**：确认新任务不与已有实验重复，保证所有后续比较用同一模型和输入。全程 CPU/只读。

### 4.1 入口与交付件

1. 重新获取执行时的 main、ledger 和候选二进制 SHA。若已更新，将本文件的固定 SHA 视作历史参考，先核对增量，重新标注兼容性，绝不覆盖用户现行计划。
2. 从可授权现有 Pi/Codex 回放中建立去敏事件记录；优先用已有 TaskBench、M4/M4c、Q4-25/26 和 QXP 回执，禁止新增真实用户隐私数据，token id 或稳定哈希足够时不保存文本。建议 JSONL 字段：
   - trace_id、线程/会话匿名 id、model/tokenizer/precision/config hash、请求序号、arrival/start/end、prompt_len/cache_hit_len、实际 state restore、队列原因、action (prefill/verify/plain)、row count、accepted/proposed/committed、TTFT、每段输出时刻、取消/工具调用/任务判定、峰值显存。
   - 组别区分 main、scout A、scout B；在途三路与实际输出重叠必须分别统计，不能用三条 HTTP 请求冒充三会话同时 GPU decode。
3. 同一任务/seed的多轮视作一个聚类单位；排查重复、断尾、未完成、超时和失败，尤其不能仅统计第一个完成会话之前的请求（原 M0 统计偏差）。
4. 导出 `identity.json`、`trace_schema.json`、`trace_manifest.json`、`coverage.md` 与冻结判定器；后续每个包均使用相同 hash。

### 4.2 通过门

- [ ] ZL00-1：引擎/模型/草稿/权重/采样/池大小/数据版本全部固定。
- [ ] ZL00-2：真实主从会话映射可核，缺 trace 就标 NOT_RUN，不推算成实测。
- [ ] ZL00-3：完整包含失败/超时/跨边界请求，按 task/seed 聚类。
- [ ] ZL00-4：历史实验对照逐条确认，现计划依赖明确：MQ、MX/QXP两小时、Inkling现计划优先。
- [ ] ZL00-5：冻结阈值和批次预算；数据分为开发、留出、封存，任何事后修订单列版本。

## 5. ZL-01：已命中前缀的短尾 token 与 Decode 合批

### 5.1 为什么它可能为并发带来增量

共享长 prefix 的新请求，剩余少量 prompt token 时，它还不是生成请求。如果当前引擎必须独立发起一轮短 prefill、重新切图或抢占正在生成的会话，一个候选是把这些**完全已知**的 token 放进同一批次，让当前生成 lane 和短尾 lane 各自执行一次前向；后者只提交已知 token，直到 prompt 末尾才允许采样并发流首 token。

上游源码 [S17] 的条件比“开启 fast_tail”严格：pending_prefill 队首有空位、未取消；前缀按 epoch generation 和身份匹配，至少覆盖对齐前缀；剩 1–32 token；非 JSON；且关闭 spec 或队列超过 spec_max_batch。引擎将 active_decode 和 fast_tail 拼一次 decode_step_batch，按 lane 独立 seed，prompt未完不把 logits当生成结果。剩余≤256只触发另一种快速 admission，并非都走合批。**作者 +81.2% 是 fast_tail+版本前缀缓存+延迟 n-gram 构造+SSE 优化的合计**，不能归为单项；作者 B8 shared100K c1024 478.8→867.58 agg，减少约414ms admission stall。[S7,S17]

本地 Q4-25/26 和 merged verify 已实现重要部分，因此先找残留等待。若真实短尾很少、前缀不 resident、启动会导致主会话 draft退化，收益接近0。预计首要收益是短任务 P90 TTFT/最大停顿，而不是单流 decode 峰值。

### 5.2 离线回放及成本模型

为每个请求 i 计剩余 tail_i = prompt_len_i − actually_restored_prefix_len_i；同时记录 resident、context budget、已知 token 位置、相同模型/精度、工具语法/JSON模式、在途 active decode rows。分桶 tail 0、1、2–8、9–16、17–32、33–256、>256。用系统日志确定三个条件：有可合批空位、进入时无需迁移或能隐藏迁移、不会强制关闭重要 spec。

对每条 trace 计算：

`Delta = T_queued_old + T_tail_prefill_old + T_switch_old - (T_wait_candidate + T_extra_batch_rows + T_restore + T_lost_spec + T_sampler + T_copy)`。

将所有任务按请求依赖关系重放，不得把独立请求 TTFT 的减少简单相加成端到端速度；相同任务被加速多次只计实际 critical path。验证预算：先用已有基线 fixed row width（1/2/4/8，如果实际支持）时间；缺测时用区间和乐观上界，不冒充真实 GPU 数字。

例：一条主会话＋两短子代理，若两个子代理每个 16 个已知 tail token 都可以搭已有 decode，理想可避免两次 standalone launch/切换；但若需要停用主会话 spec K=7，则多付的 round 可能远大于省下的等待。**绝不为复现上游条件强制关用户 DFlash2**。

**建议离线 GO 门（新提案，开跑前冻结）**：在至少两类真实 trace、独立留出上，合格短尾事件≥10% 或者在5%最慢交互中占明显等待时间；净 P90 TTFT 改善预测≥10% 且≥100ms，或每成功任务时间净改善≥3%；主流额外 P95 停顿不超现有门，且不降低完成数。否则 NO_BENEFIT。对于稀有但 P99 极端场景，只记录，不自动实现。

### 5.3 如离线 GO 后才做最小原型

建议在现有 scheduler/merged verify 生命周期内部新增 `KnownPromptTail` lane 类型；不是新 scheduler，也不改变普通路径。字段：slot generation、model/config identity、logical pos、已知 token id、sent/consumed cursor、是否可采样、取消标记、checkpoint ownership、保留输入依赖与等待事件。用独立 feature flag（建议名 `ASTRAL_EXPERIMENT_ZL_SHORT_TAIL=1`，尚不存在，默认off），失败按现有 prefill 进入。

伪接口（示意，不是实现）：
```text
eligible(job, active_rows) -> bool
  require prefix identity and ownership match
  require 1 <= known_remaining <= 32
  require active rows plus tail <= admitted batch limit
  require state ready and safe spec policy, no unsupported mode
plan_batch = existing_decode_rows + validated_known_tail_rows
launch once -> results tagged by slot and position
each tail lane: advance exact prompt cursor, no emit until final prompt token
if cancelled or result generation mismatches: discard, free only own resources
```

不要调整目标 tokenizer、模板、reasoning_effort、max_tokens。不要直接从前缀哈希产生可信命中：哈希碰撞/同长度身份变化必须由现有匹配语义拒绝。prefix generation epoch 变化需重新检查；缓存共享只读、写入前 COW；除位置和 cache 身份外，GDN/PLE/HC/draft 的 per-session 数据均独立。

### 5.4 实验矩阵与验收

| ID | 流量 | 对照 | 关键观测 |
|---|---|---|---|
| ST-A | 1 主 + 0 从，8K/129K/200K | feature off/on | 不影响单流，尤其 B1 |
| ST-B | 1主+1从，短尾1/8/16/32 | 真实基线 vs candidate | 同步、TTFT、batch rows、draft |
| ST-C | 1主+2从，共享工具前缀 | 同真实请求、顺序及 seed | 每线程TTFT/输出间隔/任务时间 |
| ST-D | 三路独立长上下文 | 尾段>32/缓存 miss 负控 | 自动退回普通路径 |
| ST-E | JSON/tool mask、不同 effort、取消 | 不同所有权与生成号 | 禁污染、工具阈值和序列 |
| ST-F | 2×129K、2×170K及现34万总量 | 相同池设置，冷启动/恢复 | >=448MiB on4,310，no eviction，P90≤1.5s |

- [ ] ST-1：没有资格的请求输出行为和调度可观察结果与基线一致。
- [ ] ST-2：tail 每个 token 与原 prefill 最终状态/目标分布相符，禁止输出多余中间 preview token。
- [ ] ST-3：贪心固定 oracle 与当前原实现核对 token、缓存、GDN/PLE/HC/草稿状态；采用既有数值合同。不把采样同 seed 文本等同为分布证明。
- [ ] ST-4：取消＋复用 slot 不泄漏，跨用户身份不得重用私有 prefix。
- [ ] ST-5：主会话在短尾期间未被不必要地降 spec；每接受 token、轮成本、stall均记录。
- [ ] ST-6：真实三会话 TTFT/P95 stall 和成功时间过冻结门，单流无实质退化；若合格收益不足3%且不改善交互则关。
- [ ] ST-7：现有 M4c 工具/最终输出格式门不弱化；ABBA 分组按提示聚类，报告置信区间。
- [ ] ST-8：零泄漏、zero panic/no room；每类压力同配置会话池峰值和两小时 soak通过。

回滚：flag关退现有 scheduler；若任何历史状态污染、协议不符、主任务失败增多、容量不符，立即关掉隔离实验，留日志，不改生产。

## 6. ZL-02：投机分支提交的负控、所有权与精确状态测试

### 6.1 现有状态机与可借鉴的差异

ZeroLattice 使用 scratch 分支中间状态验证，随后 `accept_idx` 重放被接受的 GDP/conv；对 DSA尾页 COW 后只追加被接受的 K/V/index，最后才增加 seq_len。replay 23–112µs，错误分支对照发生显著数值差。上游 `test_engine.cpp#L609-L623` 特意提交4个不正确候选，要求 logits 差>1，证明判定器真的能抓到污染。注意其一般64步 greedy 测试在第32步后容许 cosine≥.999 或最大差等条件，不是所有上下文逐位一致；512-token code-edit 另有具体精确一致用例。[S18,S19]

我们已经有 Qwen4 LazyRec[2]、GDN/PLE延迟提交、VMM及 host 停放、多会话 merged verify；Inkling 还需维护 per-loop state visits。因此不是新写 rollback，首要仅丰富对照和测试，尤其是异步 pending、部分接受及跨页。

### 6.2 不变量与反例

定义 committed_len=当前位置已完成的原生目标 token 数。proposed、verified、accepted、emitted 与 committed 可能不同，尤其采样残差/额外 bonus token/EOS；以真实调用 `s.commit(kept)` 或对应分支的状态接口为准。禁止用 accepted 计数代替本轮 kept。复核实际当前源码，并给出版本特定语义。

| 测试 | 正对照 | 故意错误负对照 |
|---|---|---|
| RB01 Reject 0 | 无候选被接受，等串行 target | 偷提交1个候选，状态/后续 logits 应被检测 |
| RB02 Accept prefix | k=1,4,7的真接受前缀 | 把第 k+1 被拒 token 提交 |
| RB03 全接 | 完整 commit及额外 token 语义 | 重复提交/错位一个 |
| RB04 跨物理页 | 边界−1、边界、边界+1，COW | 修改旁会话共享页 |
| RB05 取消时竞态 | verify未完成、提交前后、返回恢复 | stale generation 写回、新 slot重用 |
| RB06 PV/SSM 交错 | parked、restore、短尾、生成各 lane | 省同步 / 引错 stream event |
| RB07 Inkling 多遍 | 原生R3每个visit/cache与ring | 只写最后一遍、错复用前遍 |
| RB08 加强协议 | EOS、工具调用、输出长度、不同采样 | 将本应丢弃的 speculative token 发给客户端 |

对每个用例分别比对有效 session 的逻辑位置/状态（GDN矩阵、conv环、PLE短状态、QSA K/V/bkeys、HC、draft state、RNG政策、cache page ownership/refcount）；同时设置一个旁观者会话并检查不变。未提交区允许无意义 scratch 值变化，只要不可见、不会在后续复用或泄漏。不要为比较方便要求所有临时buffer逐字节不变，区别“有效状态”与“已释放scratch”。

### 6.3 运行顺序和通过标准

1. 先 CPU mock/纯模型 reference，独立故障注入可可靠失败；复用已有 residency/sim、T45/T53合同。
2. CPU red-green测试必须先证明注入对测试敏感，且原始正确路径通过。
3. 在获准的独立 GPU 窗口使用相同权重/配置、固定输入与参考串行原生同 policy 对照，无生产请求。
4. 跨图 replay、eager、prefill chunk边界、多 lane，严格记录每轮多少候选、实际 kept、回滚后的 logits/状态和观察者状态。
5. 采样测试既比较路径上的概率计算和候选残差，又做多种子分布比较，不能只以每个 seed 的 plain/spec 文本一致作判据，因为 accept/reject 采样可能消耗不同随机序列。
6. 负对照失败必须是预期错误，不允许超时/崩溃被当成“测试捕获污染”。

- [ ] RB-1：8类至少各1个最小正/负对照，故意错误必须被判拒。
- [ ] RB-2：全部合法正例符合现有逐位或冻结数值合同，旁会话逐位不变。
- [ ] RB-3：共享页 COW、refcount、取消/重用记录完整，无泄漏、无跨会话可见篡改。
- [ ] RB-4：每遍 Inkling effective state 与真正 R3 核对，保留当前循环门，无少遍替代。
- [ ] RB-5：采样和工具协议不放松，候选/commit计数可重建。
- [ ] RB-6：新增正确性测试本身不得引入生产同步或性能损失；若只需测试，测试留在测试路径。

## 7. ZL-03：等显存的逐专家×投影混合精度

### 7.1 研究动机，而非换格式

论文量化梯度消融：A0 无 RHT 的均匀2bit全位置KL4.9483；A1a/B RHT+8D码本全KL .6389/.6308，否掉原点零码字假设；A2b 上投影 Block-LDLQ、下投影3增益 RTN 全KL .2316；合并估计不同 W2 的 Hessian 反而KL +.18–.20，shared_w2强压 NVFP4 亦失败。最终 A4+ B14高精、VIP16、log-space H4多项一起全KL .1848、Top1 75%，仅32个提示，不能把改善全归因热专家。[S1,S20] 该验证还只迁到 Qwen3-30B，非 Qwen4。

本机 Z10 已逐层选择专家，并证明 KL 权衡有效。可能的增量在于：同一层不同专家使用频率、被选路由权重、W1/W2 输入统计与误差传播不同。特别是 W2 读取激活后的中间向量，把全专家拼起来用一个 Hessian 可能误估。仅提高热门专家，不保证低频关键工具、陌生文件名和稀有语义上不退化。

### 7.2 数据和分配方法

冻结 Z10 实际候选 tensor清单、每个专家 gate/up/down 的物理字节（含 scale/offset/alignment、索引、GPU layout重排），以及旧3bit源和允许的高精源的 hash。先用已经采集的 teacher-forced trace 或评分工具真实路由记录，不重复上卡。对每个 (layer,expert,projection) 聚合调用次数、路由权重的分布、输入范数及校准样本数，并对候选精度计算输出误差。门控中不能把英文、代码、工具参数、中文或长期代理轨迹合并成单一均值掩盖风险。

在固定 byte budget C 下，选择精度 q，最小化留出集代理损失：
```text
score(l,e,p,q) = expected routed_weight^2 * projection_error
               + worst-domain penalty + rare-critical penalty
constraint: sum actual_bytes(l,e,p,q) + format_metadata <= C
```
此公式是建议启发式，不证明最终 token 质量。投影相互作用不服从简单加法，因此分配后必须做整模型离线检验。

| Arm | 分配 | 作用 |
|---|---|---|
| Q-A | 现 Z10 | 冻结基准 |
| Q-B | 同字节，按路由频率 | 热度能否独立决定精度 |
| Q-C | 同字节，按路由频率×真实投影误差 | 主假设 |
| Q-D | 同字节，加入低频关键域约束 | 质量优先 |
| Q-R | 同字节随机匹配（多个固定 seed） | 排除碰巧 |
| Q-O | 现3bit / 全 v3.5 或早先NVFP4证据 | 外部边界参考，不额外部署 |

GB/GiB区别、padding、per-expert ragged layout、真实 int8 GEMM/GEMV 支持和驻留所有权必须审计。若 per-expert 精度无法保持已有 grouped kernels 性能，可先探索层内 projection 粗分，不用引入新 codec；若只能靠 host spill，直接判失败。

### 7.3 阶段门和模型质量

当前 MQ 不结束不开始正式新比较。旧 Z10 的近似名 off已通过，不代表 thinking on 或整个任务。等待执行时 MQ：M10 vs A17（含fresh A5），按实际 early-stop规则，55题×每轮独立尝试；每臂5轮须275条唯一记录与preflight, 继续后第二M5同样核验；超时以两种口径取对M更差；默认需提升≥3pp且CI下界>0、近似名不差、模型秒/成功≤57.4，另QXP两小时。新方案不能把这套门用于调参后又自称盲测。

若有剩余研究价值，新候选通过：
- [ ] Q-1：物理总字节≤批准的 Z10预算，计入所有 metadata、workspace及显存余量。
- [ ] Q-2：校准和留出路由轨迹分离，至少同体积随机对照，报告低频域最坏损失。
- [ ] Q-3：候选全位置 KL/Top1、近似名、错误工具调用不劣于现 Z10，门限运行前写定；0.0016是此前 KV 增量门，不盲用作专家门。
- [ ] Q-4：性能估计在同模型同 trace上比较实际读字节、分组次数、读取/反量化、额外调度。若形状碎片使 decode 端到端预估劣化>3%，先停止。
- [ ] Q-5：在批准的隔离 GPU 验证 CPU/GPU packed decode、路由和同格式 oracle，必要独立 IQ3/IQ4/Q4_K tests。
- [ ] Q-6：完整独立真实任务检验，按成功数、模型秒/成功、wall/成功、工具/格式、P95长交互判断；不做单一 KL 驱动部署。
- [ ] Q-7：仍保两路长会话，不重启低位V、不开专家 CPU fallback、保持 xhigh。

若不能以同字节胜 Z10，则 NO_BENEFIT；若质量胜但牺牲并发或时间，不作为默认，只能由用户决定是否保留质量档。产生 `allocation.json`、脚本README、domain误差分布、完整模型 receipts；不直接改模型资产。

## 8. ZL-04：在目标 LM Head 读取前保守筛选

### 8.1 关键差异：先省目标权重读，而不只是省 logits 回传

上游 NVFP4_g16 代理近似全部词表给分，逐行误差范数与当前向量范数作严格数学上界：
```
U_i = <w_hat_i,x> + ||w_i - w_hat_i||_2 ||x||_2
```
取代理最大候选的精确 FP8 score 为 lower bound，greedy阈值以该精确值为底；正 min_p 时阈值再加 T log(min_p)，额外 margin。保存所有上界不低于阈值的行，按目标精度重算；当 survivors>8192，或 min_p≤0 且采样，退全词表。原始实现只重写幸存候选的准确 logits，后续使用 min_p 政策；未重算尾项仍属代理值。作者实验 0.475→0.259ms，+5% model（M05），greedy16/16 B1及32/32 B2一致，KL 3.25e-12，未证明 IEEE rounding/tie。INT2/3粗筛候选过多；NVFP4 g16 greedy median9、min_p median67（指定条件）。[S21,S22]

我们当前 `cand_rows` 在已经完整计算的 logits 上做候选筛选及小规模回读（cap4096），其收益不是避免 head 权重读取。现有 head 是65,536行 Q8_0+182,751行 NVFP4（历史混合部署 HX36，目标精度变化已专门验收）；T57 是 Inkling 草稿词表筛选，之前3.30%/3.80%未达5%门槛，不能以新名字重开。目标 head 上界与草稿截断的作用不同，必须先算成本，已有组合上收益上限未必大。[S23,S24]

### 8.2 适配现有采样的数学合同

- Greedy：对合法候选集合，若上界 U_i 严格小于已知可行的精确最大分，则排除。相等时不得丢弃；以本地 tie-break 规则处理。考虑 NaN、Inf、±0、阈值边界。
- 正 top_k：先精算 k 个合法且互异的参考行，精确分数第 k 小值为真第 k 大值的下界。U_i 小于此下界可排除；保留全部可能并列行，精算，沿用原排序/截断、top_p、温度和 penalty 顺序。若 top_k=0/无上限，不能靠有限集合宣称 top_p 分布严格不变。
- 独立的 min_p：遵守用户现设置，不能通过额外启用 min_p 改变生成分布。只有现有策略本来含 min_p 并严格正确时使用对应过滤；上游无 min_p 会 fallback，不能把其采样结果直接迁移。
- 语法约束：必须对实际合法 token 计算下界。若 repetition penalty、logit bias、有效 token mask在 head 之后，bounds 要按同样单调变换重新验证；无法证明则走完整原路径。
- speculative sampling：目标分布 p 与草稿 q 及 residual 的支持集/归一化/概率计算必须遵循现有口径。仅有 argmax 一致不足以判断残差采样正确；出现完整概率需求 fallback。
- 浮点：CPU 以高精真值计算保守误差范数并向上界舍入；还需把 kernel quant/dequant、激活量化、归约误差、误差范数存储舍入加入 margin，不能仅复用论文的固定2e-3。
- 参考权重是当前生产或冻结候选实际 hybrid head，不是 BF16 teacher。若改用其他目标，会把数值改变混为筛选收益。

### 8.3 显存与收益预算

QXP 4,310 MiB最低空闲531 MiB、专门门槛448 MiB，只有83 MiB slack（原池门槛1024也应独立保留）。上游额外0.422 GiB≈432 MiB，根据本机最低空闲直接加会只剩~99 MiB，明确不符合当前合同。

本地词表约248,320×2048，新增完整4bit代理仅裸数据就约242.5 MiB（scale、对齐、buffer另计）。只给65,536行 Q8_0部分构造4bit代理也至少64 MiB裸数据、额外meta及scratch，已非常贴近83MiB。更重要该部分原读约128 MiB，省约64MiB数据而代理本身也要读，再考虑幸存行/误差范数/launch成本、实际带宽，不一定整轮过3%。若按946GB/s理论等效，64MiB约0.071ms/轮的纯流量上限，不能覆盖所有成本，且不是全模型实测速率。其他NVFP4行再做相同位宽代理可能没有减少字节，不能重复计收益。当前 hybrid 原始 head 规模和实际 kernel 流量应由已有回执核查。

Amdahl 门：当前一次 verify 时间 T，若 head 真正消除量为 Δt，理论加速 T/(T−Δt)，只有Δt/T≥0.03才值得进入原型。必须把额外 proxy 算法、访存、被排除/幸存行、候选溢出、graph增长和正常投机接受成本相抵之后判断。若无内存中性实现或实际 slack 不足，停在 CPU 阶段。

### 8.4 先零 GPU 筛选

1. 从已授权的 hidden trace或诊断数据取模型实际最后层向量，使用现有参考 head weights；若没有资料，标缺测，不提早占 GPU。
2. 分别测 exact greedy / top-k20 / top_p=.95、T=.0/1.0、xhigh 思考、tool/JSON/重复惩罚；构造相近分数、tie、NaN及近零向量负对照。
3. 按现有采样政策比较 full head 真值与 bound candidate supports/scores，逐行证明候选保守，统计 survivor 分布 P50/P95/P99/max、fallback频率。
4. 实际输出转换为供支撑同一 round 的独立时间模型；已有 T57 negative arm只作历史参考，不重做 draft-only。
5. 如全部安全且成本门通过，之后才申请隔离 SM89 CUDA 实现：建议 flag `ASTRAL_EXPERIMENT_ZL_HEAD_BOUND` 默认off，独立工作区。可沿用原 GPU greedy/reduction/采样，不更改 canonical logits 输出 API；debug / teacher / 全分布需求始终完整路径。

- [ ] HB-1：所有合法目标候选 100% 覆盖，任何反例 NO_GO，不用平均 KL 代替安全性。
- [ ] HB-2：tie/NaN/Inf/mask/penalty、非零温度、top-k0等反例自动正确 fallback。
- [ ] HB-3：采样分布/保留归一化和现有 accept/residual一致，不能偷偷缩小词表或采样参数。
- [ ] HB-4：增量VRAM不超实际余量、保持 QXP 448 MiB及其他独立合同。
- [ ] HB-5：CPU模型净整轮收益≥3%，留出最差档不低于−1%；经GPUABBA才报告真实性能。
- [ ] HB-6：单流/三会话xhigh工具成功和真实任务成本不劣，若不达标停止，默认不改。

## 9. ZL-05：容量压力下的磁盘状态层技术储备

### 9.1 本机已经解决了什么

Q4-24 曾因 pinned allocation 驱动锁/页缓存回收拖慢 PLE，替换为 mmap+cuMemHostRegister、按 MemFree 限制、按降级时需要才异步写回，G1/G2/G3压力门通过，子代理再次进入1595→135ms。曾增加18.4GB pinned导致15.7GB文件页缓存被驱逐，约20.02GiB PLE受影响，decode 298–311→252–260 tok/s。[S25,S26] 当前会话池提升已经覆盖两路342K，剩下仅两小时质量压力测试。故不能因为上游 hugepage 19.72GB/s 就立即抢28GiB RAM。

上游使用 2MiB HugeTLB，先触页/注册 CUDA host，io_uring 固定缓冲；磁盘层 BLAKE3 key 将权重元信息、quant/codec/tokenizer、project/effort/system/tools、父链和 token序列入键，写入前先撤旧索引，校验和+fdatasync 后才发布新索引，恢复再次校验。10 GiB slab，500K ZL2 冷磁盘 reload114.28ms (6.49GB/s)，FP8主机19.72、ZL2 14.67GB/s；并非全链路等价于本机 PCIe约8.1GB/s。其权重 fingerprint 示例使用元数据字段，不等于整模型文件实际字节 hash，独立实现必须补严。[S27,S28]

### 9.2 开题触发与容量模型

只有在 QXP 真任务稳定后，且**现有两路长会话真实请求**因为容量持续换出、TTFT超门或恢复占关键路径，才开启。第一阶段用 existing trace 模拟 GPU/VMM→RAM→SSD 分层；既定驻留保护和当前生产使用的 FP8 KV 不改。若磁盘读取与重算的比较：
```
T_disk_restore = T_index + T_read + T_verify + T_H2D + T_state_rebuild + T_queue
T_cold_prefill = actual matched full cold baseline
```
异步可隐藏的部分只在实际并行事件证据存在时计入。以FP8每token约10KiB的主KV估计，200K主KV约1.91GiB，单纯H2D底约0.25s，另指数/状态/页/磁盘成本；也要考虑有效数据量与完整 checkpoint，不应外推上游500K压缩页时间。用户主机RAM62.5GiB还承载 PLE及OS、模型映射、gateway和工具任务，绝不提前保留28GiB。可用内存采取实时资源门，不讲“所有内存都能给KV”。

### 9.3 计划与事务合同

建议独立 SSD backend，默认禁用，不改变当前 HostStore 调用约定。按 session/cache-generation/topology/weight-hash/precision/tokenizer/algorithm版本/loop depth/isolation-domain 键区分。页需要写入原子提交版本，COW只复制自身变化页。恢复前检查长度、范围、身份、checksum、原有 generation 与权限；不符按 cold recompute，不能部分成功后继续访问未验状态。提交索引必须在 write/verify/durability complete 后；被替换旧页先撤引用；取消写入时不能发布新版本。避免无上限持久化用户私密 KV 数据；仅本机隔离命名空间、权限隔离、设置大小/生命周期/清理，用户未批准不写真实生产内容到 SSD。

| Case | 关键测试 |
|---|---|
| IO-A | cold restore vs cold prefill，同token/权重/缓存 |
| IO-B | warm RAM restore vs当前 hostpark，测不同增长长度 |
| IO-C | 文件损坏、长度/校验错误、突然终止、磁盘满 |
| IO-D | generation冲突、环覆盖、并发恢复＋取消 |
| IO-E | 身份变化 (模型、权重、tokenizer、工具、策略、loop) |
| IO-F | 长会话压力＋PLE页缓存／工具进程同时工作 |

- [ ] IO-1：所有不完整/错身份恢复被拒，旧可信状态不受影响。
- [ ] IO-2：同精度正确恢复的有效KV/GDN/PLE/HC/draft和下一步符合冻结合同。
- [ ] IO-3：RAM/Pinned/文件页缓存/SSD写放大、PCIe/H2D显式计量，PLE性能无显著退化。
- [ ] IO-4：真实冷恢复优于冷预填，且P95/P99交互延迟实际净收益过门；无需求则 DEFERRED。
- [ ] IO-5：磁盘存储默认关、容量有上限、可清理、回滚回 host park；没有外部泄漏。

## 10. ZL-06：总验收、资源控制和后续 Agent 执行派发

### 10.1 顺序与资源

| 阶段 | 允许动作 | 建议时限与退出 |
|---|---|---|
| S0 | ZL-00 读取现有数据、建立manifest | CPU半天内，缺证据标记 |
| S1 | ZL-01 离线事件回放；ZL-02 CPU状态负测 | 可并行，不占GPU；每包1–2天项目工时上限，达不到证据即停 |
| S2 | 看MQ/MX结果后 ZL-03、ZL-04 CPU筛选 | 同体积/内存门先行，未达到即关闭 |
| S3 | 有新GO且用户允许后隔离小GPU窗口 | 每包初次建议≤60min，不与当前队列交错 |
| S4 | 同条件ABBA、真任务、二维长会话压力、正确性门 | 初筛过再按现合同另定预算；不跳门 |
| S5 | ZL-05只在实际容量压力出现 | 不因为外部SSD性能而提前占用硬件 |

所有预计时间为计划预算，不是已运行时长或保证完成时间。实验分支不得强推、不碰生产路径；保留原二进制、配置、模型校验值、图版本、缓存格式版本；改实验文件支持 flag 即回退。若出现模型/配置状态变化应重新冻结。

### 10.2 统一指标和统计口径

- 内核级：GPU event timed 未含 host 延迟，按每verify轮、实际 width、真实 kept token归一；graph capture/回放与普通HTTP分开。
- 请求级：TTFT冷/暖、TPOT分位、输出中断最长值、prompt命中真实长度、每轮 accepted/proposed/kept、实际交叉线程；P50/P90/P95/P99，不能只均值。
- 任务级：完成与失败（超时两口径）、工具名参数/副作用/最终格式，model秒/成功与wall秒/成功，成功数之外还显示总GPU时间、总generated token、重试数。
- 容量级：真实输入上下文而非配置长度，峰值/最低可用VRAM、resident/parked/spilled数据量、RAM MemFree/Ple residency、拷贝和SSD带宽。单会话与三会话分开。
- 正确性级：同policy的目标采样链接、状态及有效缓存所有权；按预冻结现有门，任何降精度方案为独立臂而非自动无损。
- 统计级：固定提示、权重、temperature、top_k/top_p、effort、上下文/工具/harness；交错 ABBA、记录热状态及温度/频率、不调驱动；以任务和提示聚类重抽，报告配对效应与CI。对真任务正增益最小3pp要求CI下界>0，保持先前MQ约束；不同任务数量不得拼成单基准数字。

### 10.3 交付结构（建议）

```text
zerolattice-sm89-exploration/
  README.md                   # 目标与版本，按包的 verdict
  contract.json               # 运行前冻结，身份/门/预算/退出规则
  source-map.md                # 每条证据固定 commit/文件/行，区分作者实测
  identity.json
  trace_schema.json
  trace_manifest.json
  short_tail/                 # CPU admission & timing model
  rollback_oracle/            # 正负例、有效状态对照
  precision_alloc/            # 同字节分配/留出验证
  head_bounds/                # conservative bound/fallback & cost
  tiered_store/                # 仅触发后回放
  raw/                        # 去敏原始回执，所有失败保留
  verdict.json
  SHA256SUMS
```

每包独立结论：PASS、NO_BENEFIT、FAIL、BLOCKED、DEFERRED、NOT_RUN。任何源代码变更都在独立分支，开 PR 需真实 CI、GPU门和授权；本方案不包含执行、上游 PR 或自动部署许可。

### 10.4 总关卡

- [ ] ALL-1：当前 MQ/两小时QXP未被研究打断，Inkling原计划不变。
- [ ] ALL-2：模型/权重/采样和上下文身份确认，没有 covert quality trade。
- [ ] ALL-3：至少一种真实可重复收益达到预注册门，不混合5090外部与4090本机数据。
- [ ] ALL-4：现有稳定性、工具与缓存隔离全部过门，任务时间/成功未退化。
- [ ] ALL-5：PR前检查代码许可、源码来源、不同硬件路径与错误回退。
- [ ] ALL-6：结束后完整保留失败、对照与原始数据，更新现有台账对应任务，未经许可不部署。

## 11. 许可证与源码证据

ZeroLattice v1.0.0 核心及量化权重是 MITNC-1.0，具体指 **MIT No-Claude**，不是普通 MIT、也不是通常所称 non-commercial。其条文有 excluded party、流转限制及独立第三方自用条款；Apache-2.0 商业授权另行协商，`reproduce/`、`tests/` 单独 Apache-2.0，论文及部分 docs 标 CC-BY-4.0。用户使用 Claude Code 的工作流尤其要注意边界；本文件只提供独立方法设计和引用，不复制核心实现。真正复用代码之前需明确文件级许可和授权，不得把 MITNC 代码直接并入现有 Apache-2.0 引擎，也不能因开源网页可读就推断允许所有再分发。[S29,S30]

### 11.1 外部证据索引（固定版本）

- **S1** [ZeroLattice 论文，arXiv:2612.47041v1](https://arxiv.org/html/2612.47041v1)：表1–5、机制、消融、已知局限。
- **S2** [固定 HF 模型卡](https://huggingface.co/EncodexLabs/NemoChonk-Nano-95B-A7B-Preview-ZeroLattice-2.18bpw/blob/c6333270592da8846106b8d5d34f4db30b1ac182/README.md)
- **S3** [固定 HF benchmark JSON](https://huggingface.co/EncodexLabs/NemoChonk-Nano-95B-A7B-Preview-ZeroLattice-2.18bpw/blob/c6333270592da8846106b8d5d34f4db30b1ac182/benchmarks.json)：moe_bpw、实际字节数及测量口径。
- **S7** [ROOFLINE_FORENSICS](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/docs/ROOFLINE_FORENSICS.md#L9-L36)：分析读字节、fast_tail等组合收益。
- **S12** [两流 engine.cpp](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/engine.cpp#L764-L878)
- **S17** [cached short-tail scheduler.cpp](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/scheduler.cpp#L453-L616)
- **S18** [speculative accepted commit](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/speculative.cpp#L1677-L1730)
- **S19** [状态错误负控测试](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/tests/test_engine.cpp#L537-L623)；[512 token code-edit](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/tests/test_engine.cpp#L1171-L1182)
- **S20** [量化消融表4](https://arxiv.org/html/2612.47041v1#S5.T4)；[冻结果 ABLATIONS](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/reproduce/results_frozen/ABLATIONS.json)
- **S21** [kernel 两阶段 shortlist](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/kernels/zl_lm_shortlist.cu#L317-L530)
- **S22** [失败实验 Graveyard](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/docs/GRAVEYARD.md)
- **S27** [Tier3 identity/hugepage](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/tier3_slab_store.cpp#L166-L309)，[注册和io_uring](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/tier3_slab_store.cpp#L419-L462)，[索引撤销与写入](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/tier3_slab_store.cpp#L623-L673)，[完成与验证](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/tier3_slab_store.cpp#L818-L851)
- **S28** [Tier3 restart/wrap测试](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/tests/test_tier3.cpp#L143-L264)，[ring测试](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/tests/test_tier3.cpp#L360-L404)
- **S29** [核心许可证原文](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/LICENSE)；[HF模型许可证](https://huggingface.co/EncodexLabs/NemoChonk-Nano-95B-A7B-Preview-ZeroLattice-2.18bpw/blob/c6333270592da8846106b8d5d34f4db30b1ac182/LICENSE)
- **S30** [复现Apache-2.0](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/reproduce/LICENSE)；[SM120a编译配置](https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/CMakeLists.txt)；[官方技术站](https://encodex.ai/zerolattice)；[固定仓库](https://github.com/EncodexLabs/ZeroLattice/tree/92c8d607c16317ea58846546dfeb60991601c4f2)。

### 11.2 本机证据（固定版本）

- **S4** [main 0e0f3e7](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd)
- **S5** [ledger v561 CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/CHANGELOG.md)
- **S6** [QX 最新规则](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_quality_plan_20261231/README.md)
- **S8** [QX5 Z10选择](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_q4k_kernels_20261231/README.md)
- **S9** [近似名/QXM/QXP](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_near_20261231/README.md)；[QXP规则](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_near_20261231/rules_qxp.txt)；[长会话明细](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_near_20261231/long_sessions.txt)
- **S10** [低位V NO_GO](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_kv_vsim_20261231/README.md)
- **S11** [17项PR验收](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_prs_20261231/README.md)
- **S13** [本机 layer_forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/launch.rs#L219-L420)；[shared expert stream](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/launch.rs#L425-L432)；[join](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/launch.rs#L556-L575)
- **S14** [本地 PAR 与 ahead](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session.rs#L331-L366)
- **S15** [Qwen4串行数学参考](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/model_ref.rs#L281-L301)
- **S16** [HX30两流台账](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L3081-L3087)
- **S23** [本地cands.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/cands.rs)；[本地 README功能说明](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/README.md#L45-L70)
- **S24** [HX36混合head](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L3152-L3172)；[T53–T57既有探索](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L60-L66)
- **S25** [Q4-24/25/26台账](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L3448-L3460)
- **S26** [实机pinned/PLE数据](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/docs/design/rtx4090-architecture-and-systems-report.md#L112-L117)；[本机HostStore](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/hostpark.rs)；[状态与停放](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/state.rs)

---

## 12. 给后续执行 Agent 的独立任务指令

> 以本文件固定 SHA 为起点，先读取运行时最新源码和台账，不重复既有任务。只读采集身份和真实匿名轨迹，执行 ZL-00；并行开展 ZL-01 离线短尾回放与 ZL-02 故意污染的负控测试设计。保留现有精度、context、xhigh、工具协议与真实循环状态，不开启低位KV，不更换生产模型。先问“有多少真实可优化的事件”，而不是复现上游的峰值。当前 MQ 和两小时 QXP 完成后，若已取得真实基线，按同字节验证专家精度分配（ZL-03）和严格 bound head 的可行性（ZL-04）。无安全证明和可测收益则关闭。只有实际 capacity pressure 打开磁盘层 ZL-05。获得独立 GPU 窗口授权后才执行冻结方案，产生完整原始回执、质量与性能 verdict；不修改生产或替用户合并 PR，除非另有明确指令。每个包结束先更新已有实验台账相应处，不另造平行台账。

**最终判断**：ZeroLattice 是有价值的体系结构样本。对现有引擎，真正值得现在吸收的是更精细的短尾 admission 测量及状态负控；逐专家精度与目标 head 界限筛选属于有机制依据、但未有本机收益证据的条件探索。不要将其 95B、2M 或 1830 tok/s 宣传数字当成改造目标。

[S12]: https://github.com/EncodexLabs/ZeroLattice/blob/92c8d607c16317ea58846546dfeb60991601c4f2/zerolattice_cpp/src/engine.cpp#L764-L878
[S13]: https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session/launch.rs#L219-L420
[S14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/session.rs#L331-L366
[S15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/model_ref.rs#L281-L301
[S16]: https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md#L3081-L3087
