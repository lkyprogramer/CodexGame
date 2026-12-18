# Qwen4 / Looped-Qwen4 × RTX 4090 三引擎技术融合后续探索方案

## Yasakani、Perence、FlashRT：基于当前 q4-m0 分支、正式台账与 Loop 计划的源码审计和执行设计

**版本：1.0　日期：2026-12-09（Asia/Shanghai）**  
**文档性质：独立的后续探索方案。本文交付源码审计、现状校准、容量复算和可执行工作卡；没有修改引擎、正式台账、部署配置或既有计划，没有运行新的 GPU 实验。**  
**适用环境：RTX 4090 24GB（sm_89）、64GB 主机内存；自有 Astral Rust/CUDA fork；普通 Qwen4 最大输入 204,800 token；后续固定 T 的 Looped-Qwen4。**

> **最重要的决定：保留当前 h8br 和现有执行队列。** 三个项目提供的是若干可分离、可验证的增量机制。普通模型已有的 Graph、前缀复用、草稿环、多行 GEMV、混合 IQ 专家和 HC 融合不重新立项；新探索不能自动成为 Q4-16 的新增完成条件，也不能推迟 LQ-R03。

### 文档使用约定

- **事实**：本次读到的固定版本源码、正式合同或仓库原始回执。
- **复算**：由已核实的布局和公式计算，没有在 GPU 上验证。
- **候选**：本方案提出的本地设计，初始均为 `NOT_RUN`；上游实现不等于本项目已实现。
- **条件项**：只有触发条件成立才进入实施；没有触发时可以明确 `DEFERRED`，无需“全部实现完”。
- 新工作包使用 **YPF-xx** 作为本文索引，不是新增正式台账。实施时挂接现有 ID；唯一执行状态仍以正式 `docs/07_tasks.md` 的最新记录为准。
- 源码定位均对应本次固定 SHA。实施前核对 HEAD 差异，只重审受影响路径，不把本文历史快照覆盖到更新的项目上。
- 时间、显存和质量数据均注明口径。本文不承诺迁移某个 5090 内核后获得特定倍率。

### 阅读导航

| 目的 | 章节 |
|---|---|
| 先决定值得做什么 | 1、5 |
| 核对当前项目与旧方案差异 | 2、3 |
| 查三个来源的真实实现与限制 | 4 |
| 查状态、数值、Graph 和资源合同 | 6、7 |
| 直接交给实施者的工作卡 | 8—11 |
| 查验证、命令、排期和停止规则 | 12—15 |
| 追溯证据与交接 | 16、附录 |

---

## 1. 决策摘要

### 1.1 本次调研改变了什么

本次审计找到的实际主分支是 **`q4-m0`**，不是早期的 `q4-m0-a3`。当前引擎固定为 `7d3104876cab99de54fe3c0f5a719142e242de42`，正式台账固定为 `b8c3fb485a94b6c096f797a163a9c93d40f03510`、版本 **v3.0.284**。此前 Zen 方案的 v3.0.265 快照之后，项目已经完成 H5、H6、H7b、R1 和 Q4-21 P2b 等工作。[E01] [E02] [E03]

因此，本方案不再推荐“先给 Qwen4 实现 CUDA Graph”“先给 DFlash2 做 KV 环”“先实现普通同会话缓存”“先做 MoE 输入去复制”等任务。它们已经有实现和正式结果；重复这些任务会高估外部项目的增量价值。

**真正值得融合的主线只有五类：**

1. **复用现有 Q4-21 工作，按生命周期降低 scratch 峰值。** FlashRT 的固定指针、WARM/HOT 分离提供设计约束；现有台账已经列出 scratch 合并和更大 tmax，不另起同义任务。
2. **在 floor=0.35 之上验证成本感知的投机决策。** 借鉴 FlashRT 的“预计实际交付 token / 完整轮成本”，复用本项目的 selector chance、Graph 和 state-only commit；不复制 5090 的概率先验或时延表。
3. **在 LQ-R03 之后补齐固定 T Loop 的执行优化和服务能力。** 依次研究 Loop Graph、小范围 adapter/HC 边界融合、Loop 同会话恢复、固定 Loop target 的 DFlash2。各自验收，不用一个“支持 Loop”标签覆盖所有组合。
4. **把 RotG4 和非对称专家量化作为独立容量候选。** 第一轮只改变 KV 编码，保持当前 F32 indexer block keys。KV 编码、indexer 编码、专家权重分别改变，不能一次混成不可归因的新模型。
5. **补充会话来源身份和工具轮回归。** 借鉴 Yasakani 对原始生成 IDs、完整 recurrent state 的处理，以及 Perence 的严格快照校验；当前安全的冷重算回退保留。优先做观测，是否新增 token journal 取决于真实复用损失与输入语义合同。

### 1.2 三个项目各自提供什么

| 来源 | 最有价值的贡献 | 当前项目已经有的部分 | 本轮保留的增量 |
|---|---|---|---|
| Yasakani | Qwen4 专用 Loop epilogue、RotG4、量化敏感度、完整状态与 token 来源 | 固定 T executor、adapter 数学参考、StateTxn、普通 prefix reuse | Loop 输出到下一次 HC norm 的局部融合；KV4 容量实验；来源严格的恢复/会话测试 |
| Perence | 调度边界、热状态与流式权重的 L2 策略、预打包加载、状态格式校验 | Rust/CUDA、单活跃会话、PLE 主机表、Graph、现有加载和回执 | 小规模 L2 策略候选；实验周转的冷启动优化；未来多请求的安全边界 |
| FlashRT | 固定流水线、多行算术约束、成本感知 draft、HOT 零分配、融合时的进展保证 | grouped experts、多行 Q8、Graph、bounded draft ring、chance floor | 当前策略的成本模型；固定 T Loop Graph；小边界融合；动态 W13/W2 队列的适用条件 |

上述项目的不同模型、不同量化、不同上下文、不同并发 token/s 不参与本方案优先级排序。[Y01] [Y02] [Y03] [P01] [P02] [P03] [F01] [F02] [F03]

### 1.3 本方案不改变既定顺序

保留：

**当前 Q4-21/M4 的已登记收尾 → M5 的既有复用与长会话稳定性 → Q4-16/M6 总验收 → LQ-R03 固定 T 能力评估 → 有价值后再做对应 Loop 优化、投机和训练。**

其中 R1 已 PASS，但不能据此把 M5 的所有稳定性内容和 M6 一并宣布完成。LQ-R03 不等待 RotG4、LNORD、Green Context 或新草稿训练；短中上下文的固定 T 能力评估可以先回答“值得不值得”。[E02]

本次新增机制都放在独立候选库。对已在 Q4-21 中的项目，只提供实现约束与验证材料；不增加新的 GPU 前置，不自动扩大其“所有估计收益≥3%候选结案”的集合。

---

## 2. 审计快照与证据层级

### 2.1 固定版本

| 对象 | 分支 / 版本 | 本次固定提交 |
|---|---|---|
| 自有引擎 | `lkyprogramer/inkling-4090-engine` / `q4-m0` | `7d3104876cab99de54fe3c0f5a719142e242de42` |
| 正式台账、合同、结果 | `lkyprogramer/CodexGame` / `4090-report`，v3.0.284 | `b8c3fb485a94b6c096f797a163a9c93d40f03510` |
| Yasakani | `main` | `0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb` |
| Perence | `main` | `0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2` |
| FlashRT | `main` | `f0fdc36338d29bfd0ffe47f7c7f753ed912292b8` |

引擎 HEAD 提交时间为北京时间 2026-12-09 19:58；本次读取时它与 P2b 正式回执所用源码一致。正式通过只属于对应二进制、资产和配置，不自动赋予后续提交同样结论。[E01] [E03]

### 2.2 实际读到的项目材料

1. 当前 Rust/CUDA 源码：`session.rs`、`draft.rs`、`plan.rs`、`memory.rs`、`loop_ref.rs`、`qwen4.rs`、`qwen4.cu`、API 的 `qwen4engine.rs`、`qwen4chat.rs` 和相关调用入口。
2. 正式实验室：`AGENTS.md`、`README.md`、`CHANGELOG.md`、`STRATEGY.md`、`docs/07_tasks.md`、循环研究材料与相关评审。
3. P2b 和 R1 的实际门脚本、原始 verdict；H5/H6/H7b 的台账记录。
4. 原接入方案、Loop 融合基础方案、Perence×LoopedWSP、量化迁移、NInfer、Hybrid 和 Zen 后续方案。已保存方案与仓库中的 Loop 基础方案忽略空白后内容一致。
5. 三个来源中与移植有关的运行路径、分配代码、格式、测试和限制；NVIDIA 的 Green Context、PDL 等官方文档。

**没有做的实证：** 未连接用户 4090、未读取其未推送的现场改动、未新跑模型、未重新生成质量分数、未执行第三方引擎或转换大权重。结论对应可访问的已推送源码与台账；实施时用现场 manifest 补上未推送差异和真实资源状态。

### 2.3 台账内部存在过时摘要，应怎样处理

`07_tasks.md` 的早期“普通里程碑”汇总还残留 `Q4-18 NOT_RUN`，后面的 v3.0.280 记录和 R1 原始 verdict 已经是 PASS。F03 等早期行也保留旧状态，后文有正式结案。[E02] [E04]

采用证据顺序：

**最新有效执行回执及合同 → 对应版本的详细结案 → 当前代码 → 早期摘要 → 旧方案。**

本文件据此校准状态，但不改写原历史记录，也不把旧摘要误当最新事实。后续正式记账时，可在原 ID 下补“以哪个回执为准”的交叉引用。

---

## 3. 当前 Qwen4 分支：真实底座、当前缺口和旧方案去重

### 3.1 已经具备的能力

| 领域 | 当前事实 | 本方案处理 |
|---|---|---|
| 普通 Qwen4 200K | M2a PASS；带 DFlash2 的 M2b PASS | 不重做首次贯通 |
| H-S 混合 IQ 专家 | 120 张量混合 6 种 IQ 格式；H3/H4 后继续优化 | 不为迁就上游切回全 NVFP4 |
| 稠密与多行路径 | Q8、共享行、grouped/sorted/P1 MMA；多个 C0 优化已进入 H5/H6 | 只讨论剩余成本 |
| QSA | FP8 KV 直接读取；GQA 共享；indexer 与 attention 的 prefill MMA 已有 | 不重复“避免全量 BF16 解包” |
| PLE | 主表在主机侧，已有并行读取与 GPU 查得行上传 | 不重复“把 PLE 移到 CPU” |
| DFlash2 | Q8 草稿，B8，F32 有界 KV 环，selector chance floor=0.35 | 新控制器对比这个实际基线 |
| 提交 | GPU greedy、紧凑回传、StateTxn、state-only commit | 不再提完整网络回放替换工程 |
| 普通 Graph | Q4-20、H7b PASS；decode/verify/propose 预捕获 | 仅研究 Loop 或剩余 Host 边界 |
| 普通前缀复用 | R1 PASS；continue/rewind/cold | 仅补增量测试与未来 Loop 语义 |
| 固定 Loop | F/R 基础和 T2/T3 执行、路由诊断、事务已有验证 | 能力收益仍由 R03 回答 |
| Loop Graph / checkpoint / draft | 代码明确排除 Loop | 是真实的新接入面 |
| 非零温度 Qwen4 | 当前服务走 plain 主机采样 | 不把 Inkling 的 C1K 支持推给 Qwen4 |

依据：[E02] [E05] [E06] [E07] [E08] [E09] [E10]。

### 3.2 当前 h8br 的正式配置

P2b 脚本中的配置继承链如下；这里是**身份说明，不是要求现在切换或执行的命令**。[E03]

```text
基础：
  ASTRAL_P1_PREFILL=all
  ASTRAL_Q4_DENSE=q8
  ASTRAL_Q4_KV=fp8
  ASTRAL_Q4_EXPERTS_GGUF=<ISTA GSQ-RCO IQ3_S revision 44ffdcf 对应分片>
  ASTRAL_Q4_DENSE_MMA=f16
  ASTRAL_Q8_WARP_ROWS=4
  ASTRAL_Q4_AHEAD=16
  ASTRAL_Q4_AHEAD_V=0
  ASTRAL_Q4_FAST_SMALL=1
  ASTRAL_Q4_AHEAD_UP=1
  ASTRAL_Q4_GRAPH=2

h8b：
  ASTRAL_Q4_TMAX=2048
  ASTRAL_Q4_ATTN_MMA=1
  ASTRAL_Q4_HC_MMA=1
  ASTRAL_Q4_P1_ROUTER=1
  ASTRAL_Q4_IDX_MMA=1
  ASTRAL_GDN_R8=1
  ASTRAL_Q4_GEMM_L=1
  ASTRAL_Q4_MOE_NOREP=1
  ASTRAL_Q4_HC_FUSE=1

h8br 服务：
  上述配置 + ASTRAL_Q4_REUSE=1

投机运行另加：
  ASTRAL_Q4_ARENA=1
  ASTRAL_Q4_DRAFT=q8
  ASTRAL_Q4_DRAFT_FLOOR=0.35
```

这里的 `ASTRAL_Q4_TMAX` 来自门脚本的环境组合，在当前代码中用于 `xm-score`；`qwen4-spec/turns/gpu` 和服务必须分别传自己的 `--tmax 2048`，不能仅靠该环境变量。完整命令见第 13 节。

主要资产身份：RadixArk target `7d83fac`、DFlash2 `cb9d9b2`、ISTA H-S 专家 `44ffdcf`。正式运行应使用本地完整 revision 与每个文件 SHA256，不能用这几个缩写替代 manifest。

**H-S 不是“全部 IQ3_S”。** 旧 H-S 盘点是 91 个 IQ3_S、16 个 IQ3_XXS、5 个 IQ2_S、4 个 IQ2_XXS、2 个 IQ1_M、2 个 IQ2_XS。新内核必须逐张量分派或回退；不能只实现文件名里的那一种格式。[E02] [L03] [L04]

### 3.3 现有结果：能说明什么，不能说明什么

| 指标 | P2b 记录 | 准确解释 |
|---|---:|---|
| E1 pooled NLL 比 | 1.00662；95% 上界 1.00908 | 对既有 R0 参考，不是对官方全 BF16 的直接比较 |
| 最大分组 NLL 比 | 1.02639 | 接近原分组门 1.030，后续数值变化仍需累计门 |
| 长文六桶 NLL 比 | 约 0.985—1.016 | 仅覆盖对应数据与评分协议 |
| needle | 28/28 | 不能替代所有长文、工具链能力 |
| selftest | 288/288 | 不等于所有新组合自动通过 |
| greedy spec/plain | 五项相同 | 属于该配置与用例；新 Loop/Draft 组合独立验证 |
| 200K 结束时空闲显存 | 4,202.5 MiB | 是端点，不是全过程最小空闲或峰值安全证据 |
| 五提示合计 decode ms/token | 3.114 vs 3.345，约 −6.9% | 不是每个场景都快 6.9%；每轮时间反而 +2.7%，轮数发生变化 |
| 32K / 128K / 200K 冷 prefill | 4.703 / 19.556 / 31.331 秒 | 无草稿、`--n 2`，两次较快者；不是完整带草稿 TTFT |

P2b 的历史 PASS 保留。新候选比较采用同次配对、多次交错与真实峰值记录，不能把旧较快值和新中位数混比。[E03] [E11]

### 3.4 真实架构和不可越过的边界

当前模型主干是 hidden=2048、40 层，10 组“3 GDN + 1 QSA”，4 条 HC 残差流展开为 8192。QSA 为 16 Q 头、2 KV 头、head_dim=256，indexer 压缩粒度为 4 token。每 token 路由 8 个专家，另有 shared expert。[E05] [E07]

结构职责保持：

```mermaid
flowchart TD
    A["权重、量化与 adapter 身份"] --> B["ExecutionPlan：weight / visit / state slot"]
    B --> C["Session 与 StateTxn"]
    C --> D["prefill、decode、verify 的现有派发"]
    D --> E["Rust wrapper 与 CUDA kernels"]
    C --> F["已提交状态与 PrefixCache"]
    C --> G["DFlash2 taps 与 proposal"]
    F --> H["API 会话与回执"]
    G --> D
```

- 物理权重可以共享；不同 visit 的 GDN/QSA 状态不能因此共享。
- 当前 DFlash2 的配置层号 `[19,23,27,31,35]` 对应实际 `NextAttnInput` 采集层 `[20,24,28,32,36]`，采集位于 HC attention mix 后、GDN/QSA 算子前。不能再移位一次，也不能替换成层末 hidden。[E06] [E07]
- 当前 Graph 缓存在 Session 内，简单 shape key 的安全性依赖 Session 的不可变配置。只有未来跨 Session 共享或允许变更时才需要外置更强 key；不能把现状直接判为缺少全局指纹的错误。
- QSA raw ring、block keys、尾组与 committed boundary 是不同对象。恢复不能只改 KV length。
- transient scratch、已提交状态、未提交 verify 行、draft context、诊断 observer 要分别登记。

### 3.5 与已有方案的合并结果

| 已有方案 / 工作 | 最新状态变化 | 本文处理 |
|---|---|---|
| 12-04 接入基础 | 初始接入和 200K+DFlash2 已完成 | 继承资产、语义、驱动与回执合同 |
| 12-05 Loop 基础 / F、R 线 | executor、R00/R01/R02/R02b、PW04/PW05 已结案；F03 状态账本首轮 PASS，scratch/分配开销仍待扩展 | 不重做；R03 仍按新台账顺序等待 M6 |
| Perence×LoopedWSP | 多行 GEMV、state-only commit、GPU greedy 等已落地 | 仅继承状态负控与成本口径；WSP 不成为主线依赖 |
| 量化迁移 | H-S 已形成 h8br 实际基线 | 不重开 H-XXS 搜索；LNORD 仅独立备选 |
| NInfer NX-03 | 已有 chance floor 和校准探索 | 增量是完整成本决策与必要时 plain 回退 |
| NInfer NX-07 / NX-08 | 普通 Graph 和 R1 已 PASS | 只保留未覆盖的 Loop 组合或实测剩余 Host 成本 |
| Zen ZEN-02A | MoE 去复制、部分 scratch 回收已进入 Q4-21 | 标为已覆盖，不再次预报 64MiB 等收益 |
| Zen QSA MMA / HC | 本地 prefill MMA、HC 融合已经推进 | 以后对 h8br 的差量做研究 |
| Zen ZEN-08 / MoE pipeline / scratch | 与 Q4-21 后续方向重合 | 合并技术建议到同一候选，单次实验、单份结案 |
| Hybrid HB-00 | 既有评审要求缩成零代码诊断；HB-01+ 暂缓 | 与成本遥测共享证据，不自动开训练 |
| Loop 动态 T、LoopCD、非零 LoRA、自有训练 | 后置路线 | 保留原条件与负结果；不借三个引擎提前启动 |

旧方案是设计材料，后续详细结案和本次代码审计决定“还剩多少增量”。[L01] [L02] [L03] [L04] [L05] [L06] [L07] [E12] [E13]

---

## 4. 三个外部项目的源码裁决

### 4.1 Yasakani：更贴近 Qwen4 的机制，也有必须保留的限制

**A. Loop adapter 输出到下一层 HC norm 的融合，适合做小范围移植。**

`Q4LoopHcNextNormDesc`、`k_q4_loop_ws_fin`、`k_q4_loop_mx_fin` 把 workspace entry / cross-pass mixer 的输出接到下一次 HC RMSNorm，并可写出多种激活平面。这与本项目的 Loop 数学比 FlashRT Inkling 的 depth attention 更接近。[Y02]

借鉴的是输出生命周期、规约和 layout，不是整套 loader。当前 `LoopRef` 已实现固定 checkpoint 的 entry、mixer、按 pass/rem 预折叠和 norm 约定；重复导入器没有价值。

**关键限制：** 上游检测到非零 LoRA B 时仅打印警告，仍只执行 WorkspaceEntry 与 CrossPassMixers。本项目当前会拒绝未实现的非零 LoRA，这个更严格的行为应保留。不能拿 Yasakani 的该路径验证未来 OMP/STEM/Phase-B adapter 的完整语义。[Y02] [E08]

**B. LNORD 的价值在精度分配和变换复用，移植成本不低。**

Runtime 分别读取 W13 和 W2 的 trellis 位宽，使用旋转、A8 激活、查表和 INT8 MMA。它不是现有 IQ 的同格式替换。K4/K6/K8 指每两个权重的 trellis 编码宽度，不能误称 4/6/8 bpw。[Y03]

主要公开 converter 的 `ProfileSpec` 只有一个 `moe_k`，所审查转换路径对 W13/W2 使用同一值。README 中非对称 v2 发布策略，不能靠该主要接口直接复现；先拿实际 tensor manifest 与校准身份，再讨论新 codec。[Y04]

第一步只研究“在相同总字节预算下保护 W2、HC、indexer/PLE 敏感投影是否比均匀降位更有效”，不先换掉 H-S。Loop 重复核心会放大某些误差，短上下文平均 KL 不足以判定。

**C. RotG4 是值得保留的容量实验，但必须拆开 KV 与 indexer。**

所审计的真实分配是每个 QSA visit、每 token：RotG4 K/V 共 **544B**；其独立 FP8 block indexer 在容量为 4 的倍数时为 **33B/token**。不能把 helper 的 576 当作完整精确公式，也不能把 indexer 压缩收益算进 RotG4 编码本身。[Y01] [Y05]

本项目当前相应值是 **1040B FP8 KV + 128B F32 indexer**。因此独立 RotG4 理论节省 496B/token/visit，独立 indexer FP8 节省 95B/token/visit。后者会改变选块结果，作为另一项 C1 实验。[E09]

**D. 状态和精确 token 缓存先借鉴测试动机。**

Yasakani 快照含基础与额外 pass 的 recurrent 状态、PLE、draft 等，并用 load instance ID 与校验拒绝错配；这是同一次加载内的状态，不是天然的跨重启缓存。它的 committed-turn side-table 说明工具 JSON 重序列化和 reasoning 字段丢失会损害 prefix token 一致性，但内容归一化键不能直接复制到本项目。[Y06] [Y07]

本方案先测 token drift、回退成本和来源身份；不静默将客户端已删除的 thinking 重新塞回上下文。

### 4.2 Perence：先借鉴小范围资源策略，服务调度留到有需求时

**A. L2 热状态 / 流式权重策略可以单独评估。**

`l2_arena.rs` 按硬件上限、GEMM 所需空间和阶段决定保留对象。可以对本项目做小候选：热 GDN 状态是否值得 persisting，专家权重是否应 streaming/evict-first。[P01]

它不新增一份权重，也不释放 VRAM；不能使用 5090 的固定 60MiB 配额。现有读前策略与 L2 留存可能相互影响，必须同场对照，而非叠加各自宣传收益。

**B. Packed image 可降低重复实验启动成本。**

`flat_image.rs` 展示对齐、并行读取、pinned staging、取消和完整性检查。可借鉴一次量化/重排后缓存本项目自己的布局，保持 IQ/Q8/HC 的实际字节和 kernel ABI。[P02]

这属于实验周转或频繁冷启动收益；不改善已驻留模型的 token/s，也不能回收 GPU 权重显存。另需区分两处来源：`gpu_engine.rs` 的 draft pack 快速 fingerprint 只使用 config、文件名和大小；`.q4state` 的 `state_snapshot.rs` 才存在 legacy 零 fingerprint 容忍，live 路径使用 strict 校验。两者不是 `.q4bin` 格式的同一项检查。本地新缓存使用内容 hash 与严格 manifest。[P03] [P06]

**C. Green Context 不进入当前单会话主线。**

真实 dual-stream hotpath 由默认关闭的 `QWEN4_DUAL_STREAM_GREEN_CTX` 控制，还分配 B=512 scratch、额外 cuBLASLt workspace 等；planner 注释和实际资源请求也不是同一组固定 SM 数。并发收益取决于算子、带宽和状态边界。[P03] [P04]

官方文档说明 Green Context 可涉及 8.x 架构；它不是 Blackwell 独占。然而 **分开的 SM 分区不保证并行或 forward progress**。PDL 则从 CC9.0 起，4090 不具备。[H01] [H02]

当前正式目标是单活跃会话、200K。没有真实多客户端 ITL 需求时，这条路线直接 DEFERRED。将来若触发，先验证串行 chunk safe point 和容量，再判断资源分区。

### 4.3 FlashRT：借执行合同和成本决策，不导入模型专用框架

**A. 当前审计版本没有验证到 Qwen4 原生路径。**

完整路径树中没有 Qwen4/q4_moe 实现，文档的 Qwen3.6 不等于 Qwen4；Inkling RTX 路径明确面向 SM120。框架其他模型支持 4090，不代表 Inkling 路径可以在 sm_89 直接运行。[F01] [F04]

**B. 多行 verify 的可借鉴原则已有大部分本地实现。**

保留每行求和/舍入顺序，同时复用权重，是本项目 PW04、Q4-17V 和 grouped experts 已采用的方向。FlashRT 的 kernel 数接近不代表验证多行免费；行数、不同专家、KV 读取和 commit 都会增长。

剩余重点是算术相同的小 epilogue，而非按 launch 数推导整体倍率。[F03] [E02]

**C. 成本感知的 draft controller 是增量候选。**

上游按概率 bin 学连续接受率，并最大化：

\[
E[N_{\mathrm{emit}}\mid W]-r\widehat T(W)
\]

其输入是 LM-head top probability，当前本地输入是 selector chance；其成本来自 5090、短上下文。直接复制常数无效。应重用本地观测、定义 W 包含 anchor、使用实际 delivered token 和整轮成本，见第 8.3 节。[F02]

**D. HOT 零分配适合扩展 Loop Graph。**

`model_runtime_api.md` 的有用约束是：WARM 期 prepare/capture，HOT 不重新分配、不更换图所绑定的指针，运行期只有一个执行权威。项目现有 ExecutionPlan/Session 保持权威，无需加入另一套 C ABI runtime。[F05]

**E. 跨 visit 融合和 fused W13/W2 需要区别对待。**

Inkling 的融合跨越 depth attention、短卷积和 bank/message；这些不等于 Qwen4 HC/GDN/QSA。源码中 cluster/DSMEM 与 bulk prefetch 也不能搬到 sm_89。[F06] [H02] [H03] [H04]

W13/W2 动态队列更有价值的教训是进展保证：全部生产任务必须可被已驻留 block 领取，消费者不能等待一个永远无法被调度的生产者。借鉴这一约束，不表示马上值得写一个新的 persistent MoE 内核。[F03] [F07]

**F. Capsule 不等于另一份普通 prefix cache。**

FlashRT Qwen3.6 的 chunk-aligned restore 反映一个普遍区别：恢复自身状态应精确，恢复后追加与冷 prefill 的算术可能不同。当前 R1 已承认并验证 P1 的这类差异，不能把它写成新发现的本地错误。[F08] [E04]

### 4.4 硬件、格式与许可证裁决

| 内容 | 4090 可借鉴范围 | 决策 |
|---|---|---|
| 普通 CUDA Graph、固定地址、host 预捕获 | 已有；可扩展固定 T | 保留本地实现 |
| INT8 MMA、warp/block 局部融合 | 需真实 layout/算术/资源验证 | 条件移植 |
| PDL、griddepcontrol | CC9.0+ | 不移入 sm_89 |
| cluster、DSMEM、bulk prefetch | 相关路径要求更高架构 | 重写算法边界，不能只改编译 flag |
| Blackwell 原生 FP4 / block-scaled MMA | 不能作为 sm_89 性能前提 | 保留当前实际解码/INT8/FP16 路线 |
| Green Context | 查询现场 API 与资源能力；不保证进展 | 当前后置 |
| LNORD、IQ、NVFP4、RotG4 | 块格式、scale、旋转不同 | 各自显式 codec 身份 |
| Yasakani / FlashRT | Apache-2.0 | 复制时保留来源、NOTICE 和许可；训练资产另审 |
| Perence | MIT | 保留版权与许可；不认为权重自动同许可 |

没有必要更换引擎。移植单位优先是一个布局、一个可证明的融合边界或一个测试合同。


---

## 5. 价值排序与实施依赖

### 5.1 只为“本地尚有增量”排序

下表的优先级表示**依赖满足后的顺序**，不是要求插入当前队列。所有新工作初始均为 NOT_RUN；当前任务的补强沿用原任务状态。

| 本文索引 | 本地增量 | 原任务挂接 | 启动条件 | 优先级 / 裁决 |
|---|---|---|---|---|
| YPF-00 | 固定新快照、状态身份、已有 trace 归因；检查 checkpoint 尾组覆盖 | F03/F04、Q4-18、现有回执 | CPU 审计可立即；GPU 补测按现有任务排期 | 基础工作；先证据后编码 |
| YPF-01 | scratch 生命周期与稳定指针；按峰值核实空间 | Q4-21、ZEN-02A/08 | 现有 scratch 项进入实施时 | 当前任务补强，不另立项 |
| YPF-02 | 完整轮成本的 draft 宽度决策 | NX-03、HB-00 诊断 | 普通基线稳定，有本地同 profile 遥测 | 后续第一批，收益先离线筛选 |
| YPF-03 | 尚未融合的 epilogue、workspace/mixer → HC norm | Q4-21、PW/F04 | trace 证明仍有可见成本；Loop 项等待 R03 | 小范围候选；拒绝大范围重写 |
| YPF-04 | 固定 T Loop Graph，覆盖实际使用 shape | Loop 后续执行线 | R03 确认目标 T 有价值；该 T plain 正确 | 第一批 Loop 性能候选 |
| YPF-05 | 固定 T Loop checkpoint / 同会话复用 | Q4-18 的 Loop 扩展 | 多轮任务真实受重复 prefill 影响 | 服务能力候选，独立于 Graph |
| YPF-06 | 对同一固定 Loop target 的 DFlash2 | Loop 投机 / HB 条件线 | R03 与 plain Loop 基线通过，状态/taps 明确 | 先固定宽度诊断，再谈训练 |
| YPF-07 | RotG4 KV；独立 indexer 压缩备选 | 量化迁移、F03 容量线 | 目标 Loop/200K 被容量约束；质量预算有余量 | C1 容量候选，不能成为 R03 前置 |
| YPF-08 | 非对称精度分配、LNORD 可移植性 | H-S 后续量化线 | H-S+KV 路线仍不足，且配方可复现 | 先张量敏感度，不先实现新 codec |
| YPF-09 | tool/reasoning 原始 IDs 来源观测与同语义复用 | Q4-18 / API 后续 | 实际 token drift 导致明显重复计算 | 先 shadow；语义改动另列 C2 |
| YPF-10A | L2 热状态策略 | 现有 AHEAD 后续 | trace 显示对应状态/权重冲突是瓶颈 | 低成本 A/B，收益不足即结案 |
| YPF-10B | 本地 packed image / PLE 加载编排 | 加载与实验工具 | 启动占总实验时间显著 | 提高实验周转，不报 decode 增益 |
| YPF-11 | Green Context、随机投机、动态 T、LoRA 训练等 | 原后置路线 | 分别满足明确产品/模型需求 | 默认 DEFERRED，不合成大工程 |

### 5.2 依赖图

```mermaid
flowchart TD
    A["现有 Q4-21 / M5 收尾"] --> B["Q4-16 / M6"]
    B --> C["LQ-R03：同底座 T1 / T2 / T3"]
    C --> D{"能力与总成本值得继续？"}
    D -->|是| E["固定 T 执行优化"]
    E --> F["Loop Graph 与局部融合"]
    E --> G["Loop 状态复用"]
    E --> H["Loop Draft 诊断"]
    D -->|否| I["保存负结果，保留普通主线"]
    J["容量候选：KV / indexer / 权重"] -.按容量触发.-> E
    K["三引擎来源库与 CPU 审计"] -.补强已有任务.-> A
```

该图不意味着 F、G、H 必须按一个串行大 PR 完成。每项独立 profile、默认关闭；先通过的能力可以单独验收。容量实验不阻止短中上下文 R03，草稿训练不阻止 plain Loop 的质量评估。

### 5.3 收益应按同一总成本口径排序

对用户目标，依次看：

1. **正确答案与任务成功率**：固定题目、同底座，是否完成任务；不能只看思考长度或 tokens/s。
2. **任务时间与资源**：首 token、完成时间、失败重试、GPU 秒/成功任务、峰值 VRAM 和 RSS。
3. **真实服务路径性能**：cold prefill、继续对话 prefill、decode、verify/commit、客户端实际收到 token 的时间。
4. **内核时间**：只用于解释端到端差异与下一步选择。

Loop 输出更短可能降低总时延，即使 token/s 下降；提高接受率可能减少轮数，即使每轮更贵。反过来，内部产生更多 token 也可能制造漂亮的“吞吐”，却不提高用户任务完成速度。

---

## 6. 融合前先固定的合同

### 6.1 C0、C1、C2 的边界

| 类别 | 允许改变 | 必须保持 | 例子 |
|---|---|---|---|
| C0 执行优化 | 调度、存储复用、launch 边界 | 同输入、同资产、同数值路径约定下的目标结果与状态语义 | 固定 T Graph、保持舍入顺序的融合、严格 state-only commit |
| C1 数值变化 | 权重量化、KV codec、indexer 精度、不同 GEMM 算术 | 既有质量与任务非劣门；相同变化后的 target 上 spec/plain 正确 | RotG4、LNORD、改变规约顺序的融合 |
| C2 模型或上下文策略 | Loop 次数/adapter、训练、LoopCD、历史改写、稀疏策略 | 独立能力、协议、成本评估 | 动态 T、恢复被删除 reasoning、非零 LoRA |

**不是所有 fusion 都是 C0。** 从逐元素乘加变成 FMA、改变 sum tree、改 FP32/FP16 中间值，可能产生数值差异；如果无法守住原算术，就主动按 C1 验证，不靠放宽“bitwise”含义来通关。

**不是所有 token 缓存都是 C0。** 即使可见文本相同，空白、thinking、tool JSON 或角色边界不同也可能是不同 token 上下文。用户请求渲染结果是权威输入；缓存只加速同一输入，或在有明确协议时由服务管理完整规范历史。

### 6.2 三种坐标必须分开

- **token position**：序列中的逻辑 token 位置，决定 RoPE、indexer 分组、PLE 历史与 committed boundary。
- **weight layer**：物理参数张量所属的层；核心层可跨 pass 复用。
- **visit/state slot**：该次执行读取与写入的 recurrent/KV 状态位置；相同权重的不同 pass 不能互相覆盖。

当前 Loop 计划是 prelude `[0,12)`、core `[12,28)`、coda `[28,40)`。T1/T2/T3 为 40/56/72 次 visit；GDN 状态数 30/42/54，QSA 状态数 10/14/18。PLE 位于主干的物理层 1，在重复 core 之外，整个计划只执行一次。新增 Graph、checkpoint 或 draft 均消费现有 plan，不自行推导另一套顺序。[E07] [E08]

### 6.3 身份与生命周期

建议在现有 receipt/manifest 基础上补充以下字段；这是**拟增加的合同字段**，不声称当前 API 已全部提供：

```text
target_identity:
  full_revision + all_weight_hashes + tensor_quant_manifest
  tokenizer_hash + chat_template_hash + special_tokens
  base_architecture + HC/norm convention + PLE/indexer format
execution_identity:
  engine_commit + binary_hash + CUDA/driver/GPU capability
  full effective flags + capacity + tmax + graph shape set
loop_identity:
  adapter_hash + adapter schema + fixed T + plan hash
  source/mixer semantics + pass/rem mapping + state-slot layout
draft_identity:
  draft_revision/hash + tap mapping + context layout
  proposal algorithm + width convention + sampling contract
state_identity:
  session/load epoch + reset generation + committed position
  cache/codec version + active/capacity extents + prefix hash
```

当前 Session 内 graph/checkpoint 的安全作用域不需要改成通用分布式缓存。只有扩展跨 Session、持久化或多个 adapter 后，才把所需身份向外提升。先保持“不能混用”，不要为了复用而接受缺失/零 fingerprint。

### 6.4 WARM / HOT 与唯一状态权威

**WARM** 可以加载、分配、构造 plan、prepare kernels、捕获实际 graph shapes，并做第一次资源查询。**HOT** 使用稳定的执行计划与地址，不在请求中隐式重分配或重捕获，不让 API 缓存和 GPU Session 各自认定一套 committed position。

本地第一版的“HOT零分配”明确限定为图执行相关**设备分配、capture与设备地址重绑定为零**；主机已有Vec、消息序列化与输出分配单列统计，不新增额外host开销。是否消除现有host分配，须由实测收益另行决定，不能把Loop Graph扩大成整个API重写。

scratch 可以复用，但其物理 arena 地址在图生命周期中固定。复用需要明确互斥区间；不能看到两个 Rust 局部变量不同时存活，就认定异步 GPU 工作已经结束。不同 stream、未完成 DMA、诊断 observer、verify records 和 draft taps 都可能延长生命周期。

### 6.5 状态事务与发布顺序

对所有恢复/投机扩展，操作顺序必须是：

1. 校验身份、长度、布局和校验和；失败不修改 live Session。
2. 校验/准备临时目标或可回滚区域。
3. 恢复所有受影响的 GDN、QSA/indexer、PLE、draft、Loop visit 与 host 元数据。
4. 完成必要的 stream/event 依赖。
5. 最后发布 committed boundary、checkpoint handle 和 API 可见状态。

对于 verify，输入为“本轮 anchor + drafts”；`commit(acc)` 提交实际已消费的 anchor 与 acc 个被接受草稿。最终 target correction/bonus 是已选择、可输出但尚未消费的下一 token，通常下一轮才作为 anchor 进入模型状态。模型 committed input boundary 与 API emitted/delivered cursor 必须分别记账。

verify 可以因果地读取当前事务内有效的 staged 候选行；不得读取已拒绝、陈旧或不属于当前事务有效视图的 future 行。commit 后才发布新的模型有效边界。外部取消、输出截断和 draft 关闭不等于 reset；必须按现有 pending-input 与事务合同清理或恢复，不能为“对齐输出数”额外消费 correction。

### 6.6 本次新增的具体覆盖缺口：未对齐检查点与 raw ring 回绕

源码显示：当前 Checkpoint 保存 GDN、PLE、token history 和 draft 环；没有保存 QSA raw indexer 未完成 4-token 分组的尾部。checkpoint/rewind 也没有强制 `position % 4 == 0`。CUDA `idx_store` 使用 `position % ring` 写 raw key，`idx_blocks` 在分组补全时重新读取该组全部 4 行。[E05] [E14]

因此存在一个**源码推导、尚未 GPU 复现**的具体风险：

- 在 mod4=1/2/3 的位置保存 checkpoint；
- 随后生成超过 raw ring 长度，覆盖此前的尾部 raw key；
- rewind 后追加另一后缀，补全压缩块时可能读取错误的前几行。

R1 正式门使用较短生成；早期 rewind smoke 的保存位置对齐且生成长度低于 ring，未覆盖这个组合。旧 R1 PASS 的范围仍成立；不能写成“前缀缓存已证实有 bug”，也不能忽略这条具体证据。

**处理归属：** 给现有 Q4-18/M5 添加定向覆盖建议，不引入一个新缓存框架。先用现有 `qwen4-turns` 验证同 launch lineage replay，并增加受影响 raw/block key 的诊断，见第 13 节。如果证实需要补齐，只保存最多 3 行 raw 尾组及位置/有效性即可成为候选方向：单 QSA slot 最多 `3×128×4=1536B`，普通 10 个 slot 的原始数据约 15KiB。是否足够仍以完整数据流与复现后的修复验证为准；不能仅凭该上界宣布已经修复。

未来 Loop checkpoint 必须继承此覆盖，不允许把普通路径未测的边界复制进更多 state slot。

---

## 7. 200K 与 Loop 的真实容量账

### 7.1 当前空间不是“还有 4GB 可随意使用”

P2b 的 G6 记录 `free_at_end=4202.5MiB`；当前正式门是 `≥4096MiB`。相对门槛，只有 **106.5MiB 端点余量**。新模块即便只多占 200MiB，也可能打破既有合同；实际峰值还没有被这个端点数直接证明。[E11]

通用 memory profile 的 1024MiB reserve 与本次正式 4096MiB 门不是一回事。不能用较小的通用默认值偷偷放宽当前 200K 目标。

F03 已有 plan/state ledger、实际 buffer、独立复算和 cuMemGetInfo/NVML 核对，不能再称“从零建立显存账本”。剩余扩展是准确 scratch 公式、分配粒度/图资源、h8br+Loop 各阶段峰值和新 codec 身份。[E02] [E09]

### 7.2 当前运行时公式

取正式 200K 路线的 **capacity N=206848、tmax=2048**。输入长度 204800 与容量不是同一个数。以下使用 MiB=2²⁰B。

每个 QSA visit：

```text
FP8 K/V:
  2(K,V) × 2(KV heads) × [256 bytes + 4 bytes FP32 scale]
  = 1040 B/token
  = 205.15625 MiB / visit

F32 block indexer:
  ceil(N/4) × 128 × 4
  = 25.25 MiB / visit

F32 raw indexer ring:
  (tmax + 3) × 128 × 4
  = 1.00146484375 MiB / visit

合计:
  231.40771484375 MiB / QSA visit
```

每个 GDN visit：SSM 2MiB + conv 96KiB = **2.09375MiB**。这些是当前 Session 的分配公式，不是通用 profile 中“已压缩 indexer”的假设。[E05] [E09]

### 7.3 固定 T 的状态增量

相对 **相同配置的 Loop T1**：

| 组成 | T2 增量 MiB | T3 增量 MiB | 说明 |
|---|---:|---:|---|
| 常驻 GDN、QSA KV、indexer/ring | 950.755859 | 1901.511719 | 来自额外 12/24 GDN 与 4/8 QSA |
| 一份 verify transaction snapshot | 25.125000 | 50.250000 | 仅需备份的 recurrent 状态；不复制整套 KV |
| lmax8 的 state-only records | 4.523438 | 9.046875 | 依当前记录结构计算 |
| 一份未来 Loop checkpoint | 25.125000 | 50.250000 | 目前 Loop checkpoint 未接入；尾组等需另算 |
| 上述四项合计 | **1005.529297** | **2011.058594** | 是组合估算，不是目前可运行 profile |

**另外还有相对普通 trunk 的 LoopScratch：385MiB。**

其主要公式是 `(6×8192 + 128) × tmax × 4`，在 Loop T1/T2/T3 都存在；比较 Loop T2 与 Loop T1 时会抵消，比较普通 h8br 与 Loop 时不能漏掉。tmax4096 会把这部分变成 770MiB，所以普通 prefill 增大 tmax 的收益不能自动移交给 Loop。[E05] [E08]

还未包括 adapter 权重、图实例、cuBLAS/cuBLASLt workspace、allocator 对齐、临时转换、额外 taps 和测量缓冲。对于 plain Loop 与普通带 draft 配置的比较，只有实测明确删除的 draft 分配才可抵扣，不能同时套用“带草稿余量”和“无草稿开销”。

### 7.4 RotG4：区分 KV 节省与 indexer 节省

Yasakani 的 RotG4 按每个 256 元素向量 **128B payload + 8B header**，K/V 共 4 个向量：**544B/token/visit**。独立 FP8 indexer 为 `ceil(N/4)×(128+4)`，在这里是 33B/token/visit。[Y01] [Y05]

| 固定 T | QSA visits | 当前 FP8 KV MiB | 当前 F32 indexer MiB | RotG4 KV MiB | 可选 FP8 indexer MiB | 仅 KV 理论节省 MiB | indexer 独立节省 MiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| T1 | 10 | 2051.5625 | 252.5000 | 1073.1250 | 65.0977 | **978.4375** | 187.4023 |
| T2 | 14 | 2872.1875 | 353.5000 | 1502.3750 | 91.1367 | **1369.8125** | 262.3633 |
| T3 | 18 | 3692.8125 | 454.5000 | 1931.6250 | 117.1758 | **1761.1875** | 337.3242 |

这些数是**同 T、只比较主 payload**，未计入本地 codec 新增的常驻与瞬时空间。上游还有 BF16 attention K/V sinks、recent ring、tags，约 1.0332MiB/QSA visit；其另一份 indexer tail 加入后固定辅助数据约 1.034MiB/visit。它们与当前 1.0015MiB 的 **F32 indexer raw ring** 用途不同。第一版保留本地 indexer raw ring，并额外计 attention sinks/ring/tags，不能按“同名 ring”抵扣。若以后改用新的 indexer tail 结构，须单独验证其 chunk、verify 和四 token 分组语义后，才计释放量。

对用户更关键的是**相对当前普通 T1 的总空间**：

| 候选 | 仅 KV+indexer，相对当前 T1 的变化 | 判断 |
|---|---:|---|
| T2 + RotG4 + 保持 F32 indexer | 少 448.1875MiB | 可覆盖部分新增 GDN/Loop scratch，但仍需完整峰值验证 |
| T3 + RotG4 + 保持 F32 indexer | **多 82.0625MiB** | KV 压缩本身没有补偿所有新增 QSA 状态 |
| T2 + RotG4 + FP8 indexer | 少 710.5508MiB | 叠加两个 C1 变化，不能直接当已接受配置 |
| T3 + RotG4 + FP8 indexer | 少 255.2617MiB | 仍要加 385MiB LoopScratch、额外 GDN/事务等 |

由此不能承诺“RotG4 一做就实现 T3+200K”。T2 是更值得先做完整容量论证的候选；T3 可能还需要 scratch 缩减、权重容量或更短上下文配置。能力评估应先在能容纳的上下文完成。

### 7.5 权重与主机内存

H-S 的 120 个专家张量 payload 约 **12.22GiB**，原 NVFP4 专家 payload 约 **16.88GiB**，此前已节省约 **4.66GiB**；这不是整个模型的占用，也不是本次新收益。[L03] [L04]

PLE4 主要可能节省主机表的容量；它会改变模型的表值，不等于释放 4090 权重 VRAM。主机内存预算还要包含文件 page cache、mmap、pinned staging、系统与服务、转换器和评测数据。64GB 物理内存不能直接当成可分配预算；读取现场 cgroup limit、MemAvailable 与 RSS/锁页峰值。

### 7.6 容量验收的阶段账

每个候选至少分别记录：

| 阶段 | 必须记录的重点 |
|---|---|
| 冷加载 / 转换 | 是否双持旧新权重或旧新 KV；pinned staging、RSS 峰值 |
| WARM / Graph capture | capture workspace、图实例数量、指针与 arena generation |
| 冷 prefill | tmax、scratch 高水位、PLE 传输、indexer 临时区 |
| decode / verify | 事务快照、records、draft ring、实际 graph shapes |
| checkpoint / rewind | 完整状态与尾组、是否复制 capacity 而非 active rows |
| 取消 / 重置 / 多轮 | 未释放对象、图缓存增长、碎片、延迟释放 |

对新增候选，建议保持 **全过程最小 free ≥4096MiB** 作为更严格的峰值守卫，并明确这是新实验的附加门；旧 G6 的 PASS 仍仅按其原合同解释。若目标本身需要改变 reserve，应单独比较可靠性和能力，不能在测试失败后临时降门槛。


---

## 8. 普通 Qwen4 的增量工作卡

### 8.1 YPF-00：快照、测量口径与必要的正确性补测

**目的：** 为后续判断准备最少、可重放的证据；复用现有 F03/F04、P2b/R1 的工具，不建立第二套台账。

**接入位置：** `Session::state_ledger`、现有 request/round receipt、`qwen4-turns/spec` JSON、正式门脚本。参考 [E03] [E04] [E05] [E15]。

**步骤：**

1. 固定现场 HEAD、工作区差异、binary SHA256、完整模型/adapter/draft/语料身份、全部有效 flags；比较本文快照，只列改变的路径。
2. 从已有 trace 取 prefill、GDN、QSA/indexer、HC、MoE、draft、verify、commit、host gap。已经有的观测不重新跑。
3. 扩展 F03 的 scratch/图/分配边界账，明确每个字段来自分配器、cuMemGetInfo、NVML 还是公式。
4. 将第 6.6 节组合加入 Q4-18 覆盖候选。先做最小同 lineage 对照；有明确失败再决定修复，避免在猜测上重写缓存。
5. 做一次带遥测/不带遥测的开销校准。性能实验使用无额外全 logits、无同步 trace 的路径；必要的详查另跑。

**产物：** `manifest.json`、`state_memory.csv`、`stage_cost.csv`、`replay_checks.json`、`commands.sh`、完整 stdout/stderr。文件名是拟议产物命名，沿用原目录组织。

**完成条件：** 审计可追溯；检查项是真正读取 JSON 并判失败，不以退出码 0 代替正确性。这里不宣称性能收益。

### 8.2 YPF-01：scratch 生命周期收敛，作为 Q4-21 的实现补强

**动机：** 当前余量紧，且 Q4-21 已登记 scratch lifetime/tmax4096。FlashRT 的 HOT 固定指针合同能提高这项工作的可靠性，但它不是新增优化方向。

**设计：**

- 在现有 scratch 结构中列出每块 buffer：dtype、bytes、alignment、生产阶段、最后消费者、stream、observer、graph 可见地址。
- 只有生命周期严格不重叠且异步依赖闭合的对象允许共用 arena 区间。
- 区分 prefill、single decode、verify/record、draft、checkpoint；不是按函数名简单复用。
- 使用持久 arena + 固定 offset；图在最后布局确定后捕获。不能先 capture，再 resize Vec/设备 buffer。
- 对已有 `MOE_NOREP` 和 HC fuse 释放的空间只计一次。新收益是相对 h8br 的净变化。
- 如果 tmax4096 更快但新增空间超过被回收量，不升为全场景默认；普通 prefill 和 Loop 的 tmax 可各自评估。

**实施分三步：**

1. CPU 生命周期表和别名冲突检查；复算理论净节省。
2. 一个 arena 组的最小修改，保持所有数值 kernel 不变；debug 模式用阶段间填毒、保护区、延迟消费检测错误别名。
3. 正式路径 A/B：相同 tmax 先验证纯容量变化，再单独改变 tmax。禁止把两步合成一次“更快且省显存”的结论。

**验收：** 原状态/greedy 合同；相同 tmax 下 bitwise；无 graph stale pointer；实测全阶段峰值下降。若只降低逻辑 planned bytes，设备实际占用没有减少，不记为容量成功。扩大 tmax 后另跑 prefill 与全质量门。

**停止规则：** 理论上界小于观测噪声、实际未释放、需跨 txn/tap 边界冒险，或两轮定位仍失败，则 NO_BENEFIT/FAIL 并保留原布局。

### 8.3 YPF-02：在 floor=0.35 基线上增加成本感知控制器

**要解决的问题：** 当前 confidence 截断回答“后面是否可能继续接受”；新候选还要回答“继续验证这些行是否值得其时间”。这两个问题不能互相替代。

**第一版边界：只调本轮 verify 宽度。** 复用当前 DFlash2 B8、selector chance、state-only commit 和预捕获图。先不增加模型、草稿头或宽度上限，不为策略增加每轮同步。

令 W 包含 anchor，最多 W−1 个草稿；令 qⱼ 是“已经到达第 j 个位置时，该草稿被固定 target 接受”的校准概率，则：

\[
\widehat E[N_{\text{emit}} \mid W]
=1+\sum_{j=1}^{W-1}\prod_{i=1}^{j}q_i.
\]

稳态成本目标可以取：

\[
W^*=\arg\max_W\{\widehat E[N_{\text{emit}}\mid W]-\widehat r\widehat T(W)\},
\]

该期望公式适用于非终止且剩余输出预算足够的一轮。动作集合先限制在B8、剩余token capacity与当前输出预算允许的范围内；已知EOS、stop、取消和最终裁剪按实际delivered数处理，不能让末段大量超预算proposal制造虚假收益。

其中 `T(W)` 包含已发生的 propose、verify、紧凑回读、控制器、commit、draft context 更新和必要同步，`r` 为该运行身份下的平滑实际交付速率。不能只最小化 verify_ms，也不能把 acceptance ratio 直接当吞吐。

**必须处理的观测问题：**

1. floor 截掉的尾部是**未观测**，不能记作拒绝。首个拒绝之后的 target 行基于错误草稿历史，不能当独立的“可接受”样本。
2. 只对真正到达并比较的位置更新 agreed/reached；确认事务成功提交后再写统计。
3. 原策略只实际执行所选 W，未执行宽度的成本与结果不是已知反事实。离线 replay 先计算已观测支持范围；补充成本表需要受控配对诊断，不能声称单份 log 能证明所有策略更优。
4. 当前 local chance 与 FlashRT LM-head top probability 不同。禁止搬 bin 先验、5090 cost table、EMA 常数为“已校准值”。
5. T、adapter、权重、KV、tap、tmax 或 kernel build 改变后校准身份改变；旧表只作初始化候选，不能直接沿用结论。

**plain 回退单独处理：**

- `W=1` 且仍然执行草稿，与真正绕过 propose 的 plain 动作不是同一成本。
- 如果先读本轮 chance 才决定回退，本轮 propose 已经花费，离线不能删掉这笔费用。
- 真正 plain 旁路需在 propose 之前依据历史统计决定，并计入恢复投机时的开销。
- 只能在 StateTxn 闭合、pending anchor/correction 状态明确时切换。当前 `Session::plain` 会维护 draft/MTP context；扩展应保留该行为，或在重新启用前显式重建，不能恢复一个已陈旧的草稿环。[E05]
- 分开记录 computed、accepted、emitted、delivered、consumed；anchor/最后一个输出未消费时的“一位偏移”不能用 token 数恰好相同来掩盖。

**拟议最小 telemetry：**

```text
identity, request_id, round_id, context_bucket, committed_pos
fixed_T, width_selected, chance_prefix, reach_mask
first_reject, accepted_count, emitted_count, delivered_count
draft_ms, verify_ms, commit_ms, control_ms, total_round_ms
graph_shape, reset/rebuild_cost, stop/cancel/length_clipped
```

这些字段应尽量并入已有紧凑返回；`ASTRAL_SPEC_CHANCE=1` 当前会增加观测回读，适合诊断，不直接作为正式测速默认。

**实施阶段：**

- A：使用已有日志，证明存在可回收时间；缺乏反事实时给不确定区间。
- B：小规模、显式标记的固定宽度配对诊断；冻结校准集/验证集，不在最终测试集上调阈值。
- C：只调 verify 宽度，低样本回退原 floor；增加滞回，避免宽度抖动。
- D：只有 B/C 证明必要，才研究 propose 前的 plain 旁路。

**成功门：** 新旧策略同 target greedy 输出与事务合同成立；完整 ms/delivered-token 达第 12 节性能门；尾延迟和长文桶不过退；控制器开销计入。若上界不足 3%、长文有些桶更差且不能以冻结规则安全禁用，保留 floor0.35，结案 NO_BENEFIT。

### 8.4 YPF-03：小边界融合，不先做 persistent 全模型

**来源组合：** Yasakani 提供 Qwen4 Loop entry/mixer → HC norm 的贴近实现；FlashRT 提供算术顺序、观察点和 forward progress 的约束。[Y02] [F03] [F06]

**从现有 h8br Graph 后的 trace 挑位置。** 候选可包括：

- 尚未覆盖的 HC inject/combine → 下一 norm；
- SwiGLU 输出与下一量化/打包阶段；
- Loop workspace/mixer 输出 → 下一次 HC norm；
- 其他有明确中间读写成本、没有跨越观察点的小段。

上述都是候选，不代表当前这些段全部未融合。先比对 `ASTRAL_Q4_HC_FUSE`、Q4-21 当前实现和新增 HEAD，定位实际剩余部分。

**不可穿越的边界：**

- NextAttnInput / OutputStreamMean taps；
- PLE 更新、GDN records、QSA/indexer 有效范围；
- Loop core entry/exit anchor、mixer source 与每个 pass 的状态；
- StateTxn 快照/提交、诊断输出、显式错误检查点。

需要融合跨越这些边界时，必须在同一逻辑点 materialize 全部被观察值；节省了几次写回不能成为删观察值的理由。

**算术控制：** 保留原规约树、F32 中间值和乘加舍入；必要时使用显式 round-to-nearest 运算。编译 flag、fast-math、register pressure、spill 与 occupancy 均入回执。少一个 launch 不保证快；当前 Graph 已消除不少 host launch 成本。

**估值与停止：** 设被优化部分占端到端 f，内部加速 s，则理想上界为 `1 / [(1−f)+f/s]`。当上界不足 3%，不写复杂 kernel。对足够大的热点先一个边界、一个 dtype、一个固定 T；低收益或寄存器溢出两轮未解决即关闭。

**fused W13/W2 额外门：** 只有 trace 显示中间 buffer/同步而非权重读取主导，才进入原型。继续支持 H-S 六格式分派；所有 producer chunk 由已驻留 block 可领取；消费者不等待无法调度的生产者。最小合法资源分区、grid 大于 resident blocks、无重复专家与高重复专家均验证完成性。原 split kernels 永远保留为回退和 oracle；Green Context 不是进展证明。

---

## 9. 固定 T Looped-Qwen4 的执行与服务融合

### 9.1 前置只继承原计划：先回答能力价值

当前 `ckpt_best` adapter 的执行数学已经具备参考与事务验证，但 **LQ-R03 能力基线仍未完成**。先在同一个 H-S 底座、同采样/上下文/评分协议上比较 T1/T2/T3：

- 成功任务数与配对差异置信区间；
- 完成时间、生成长度、GPU 秒/成功任务；
- 失败类型：循环重复、指令遵循、工具格式、长文定位；
- 同底座普通 T1 与 Loop T1 的差异单独列出，不能自动视为完全相同。

原计划封存的 LPW07 不用于调参；公开小测试适合 smoke，不能代替能力验收。新主干 h8br 与已测 Loop 参考存在数值路径变化时，只刷新受影响的 correctness/quality 门，不把 R00/R01/R02 全部无理由重做。[L02] [E12]

若 R03 无稳定质量/成本收益，保留执行研究与负结果，暂缓 Loop 服务优化；普通 Qwen4 的候选仍可单独评估。

### 9.2 YPF-04：固定 T Loop Graph

**真实缺口：** 当前 `launch/warm_graphs` 明确排除 `lw`，因此这是新增支持；不能仅删除 guard。[E05]

**接入方案：**

1. 以现有 ExecutionPlan 和 LoopRef 为唯一执行定义。选择 R03 值得保留的一个固定 T，固定 adapter 与全部 buffer。
2. 先单 token eager/graph；后多行 verify/record。未接入 draft 前可用现有事务探针验证 verify，不声称服务已支持 Loop+DFlash2。
3. 只预捕获真实需要的行数与模式；记录每个 graph 的设备增量和 WARM 时间，不常驻 T1/T2/T3 的全部笛卡尔积。
4. Session 生命周期绑定 plan、adapter、T、recording、tap schema、dtype/layout 与地址 generation。换其中任一项时销毁/重建，而不是用相同 shape 误命中。
5. HOT 只更新位置与输入内容。PLE host 行读取和上传、错误传播、停止信号仍遵守现有 stream 生命周期。

**验证：** 同 T、同 shape eager/graph 的逐层或分阶段 outputs、GDN/PLE、QSA有效范围、Loop anchor/exit；再验证 greedy、部分接受与 ring 边界。额外检查HOT设备allocation/capture计数为零、重复warm不累积图池、取消后状态可恢复；host分配与开销按第6.4节另报。

**价值判断：** 同时报告 warm/capture 成本和稳态收益。长会话可摊薄一次性成本；短会话若总时间无收益，不全局默认。显存门不通过则先缩 shape 集，不降 reserve。

### 9.3 YPF-05：Loop 同会话 checkpoint 与前缀复用

**第一版仅同 Session、同固定 T、同 adapter。** 不做磁盘 capsule、多 Session LRU 或跨重启迁移。当前普通 PrefixCache 的 continue/rewind/cold 控制流可以复用，checkpoint 内部布局按现有 plan 枚举 state slots。

**必须覆盖的状态：**

| 状态 | 保存 / 恢复要求 |
|---|---|
| GDN conv / SSM | 每个 visit 的独立 slot，不按 weight layer 去重 |
| QSA KV / block keys | 同 Session 保留原有效前缀；发布位置正确；future rows不可见 |
| QSA 未完成压缩组 | 处理 mod4 尾部与 raw ring 回绕；第 6.6 节门继承 |
| PLE conv / token history | 位于prelude的物理层1，整个计划一次；不在每个core pass重复更新 |
| Loop workspace / anchor / exit | 区分可从下一 token 重新构造与确需持久的状态；用读前写证明省略项 |
| draft 状态 | 未启用 draft 时不分配；后续扩展时绑定 tap和所有 ring/position |
| host 元数据 | committed_pos、reset generation、prefix IDs、plan/adapter身份 |

不要把整个 200K KV 复制一份作为默认实现。当前同会话保存的是小 recurrent snapshot 并保留原 buffers，优先延续这个结构；分叉后共享 buffer 的写时覆盖语义则是另一项工程。

**对照关系分三层：**

1. 对checkpoint **承诺保存的状态分量**做保存→污染→restore，应恢复原字节和元数据；允许覆盖的future区域另做有效性测试。当前同Session方案依赖原QSA有效前缀仍在，不能把未复制的有效前缀也全部污染或reset成另一个请求后，要求小snapshot恢复全部KV；这种破坏测试属于未来完整capsule的合同。
2. restore+append 应匹配从 reset 重放同一 launch lineage 的状态/输出；
3. 与 cold 全量 P1 prefill 的比较遵循现有数值合同，不能把不同算术分块都强行要求 bitwise，也不能用数值容忍掩盖第 1、2 层恢复错误。

**API 回归：** continue、rewind、cold、工具响应、停止、客户端取消、异常、重复请求、错误 adapter/T 拒绝。故障时先恢复/重置为安全态再发布；错误来源对象不得留下部分状态。

**收益门：** 先验证真实会话中存在重复 prefill 成本；记录缓存命中比例、跳过 token、prefill 与总请求时间，而非只报“命中时快多少”。如果 R03 使用的一次性任务没有复用需求，这项可后置。

### 9.4 YPF-06：Loop target 的 DFlash2 兼容与收益

**不能直接推定已有草稿适合新的 target。** 原 DFlash2 使用普通 Qwen4 的 tap 分布；Loop 增加核心执行和 adapter，greedy 验证可保护新 target 的输出，但接受率未必有收益。

**先固定语义：**

- T 与 adapter 在整个会话内固定；目标是该 Loop 模型的 plain 输出。
- 现有实际 tap 层 `[20,24,28,32,36]` 中，20/24 在 core；28/32/36 在 coda。第一项候选是 core 的**最后一个 pass**对应 NextAttnInput，加 coda 原位置，保持 tap 含义与形状可追溯。
- 上述是拟议映射，不是已经训练证明的最佳选择。不能让不同 pass 轮流覆盖同一个 tap，也不能默默做平均、取 entry或改成层末 hidden。
- 若 adapter 配方或来源语义不兼容，停止而非 reshape 到能运行。

**分阶段验证：**

1. **Teacher-forced tap 诊断**：同底座 T1/T2/T3 的 tap 分布、draft top1、连续前缀接受、逐位置失败；taps只作诊断，质量以 target task 为准。
2. **固定小宽度**：在可容纳的短中上下文开始，验证拒绝0/部分/全接收、state-only commit、尾部未消费 anchor、GDN/PLE/QSA每个visit、draft ring与相同输入plain输出。
3. **受控端到端**：先固定宽度对照 plain Loop；确定草稿增益是否足以覆盖 verify 和 context更新。
4. **复用 YPF-02 控制器**：成本桶必须分固定T/adapter/profile。不要拿普通 Qwen4 的经验表直接在线控制 Loop。
5. **训练触发**：只有 target 能力价值已证实、tap语义正确、存在可测draft失配、且成本上界显示值得，才回到原 HB/自有训练计划。

**不默认启动 DSpine/DFly2/多头混合。** 原 Hybrid 评审并未确认“长上下文接受率必然崩溃”；已有 200K 数据不能支持以此为理由立大训练项目。先完成最便宜、可否证的诊断。[E13] [L06]

**停止条件：** 目标输出不符、状态无法局部提交、单卡空间不足、接受增益不覆盖额外成本，或模型能力本身没有优势。接入成功≠性能成功，性能成功≠能力提升。

### 9.5 后续 Loop 研究保留独立目标

| 路线 | 进入条件 | 不能做的偷换 |
|---|---|---|
| request-level 动态 T | 各固定T已验证，有任务级选择证据 | 同一缓存/会话里改T后继续沿用旧状态 |
| token-level early exit | 定义未执行pass的历史状态演进与训练/参考 | 直接跳过核心后宣称仍是同一模型 |
| 跨 pass KV / GDN 共享 | 新模型/训练证据及完整质量门 | 因权重相同就alias状态 |
| LoopCD | 原计划允许的独立C2评估 | 忽略此前Inkling负结果，或把更短输出当质量提升 |
| 非零LoRA / 新adapter | 完整数学、实际非零权重执行、训练/质量门 | 只warning后跳过非零B |
| 自有训练 | R03价值与预算成立，沿原Phase A/B与小试验门 | 用上游20个短窗口代替200K和工具能力 |

这些方向是原路线的延续，不由本次三个推理引擎的性能宣传自动激活。


---

## 10. 容量候选：独立量化路径，不混进执行优化

### 10.1 YPF-07A：RotG4 KV，第一轮保持 F32 indexer

**触发条件：** 既定目标受到实测 GPU 容量限制，且第 7 节完整预算显示压缩有机会解除限制；不是因为外部项目“用了 4bit”就默认切换。

**第一版保持不变：** H-S 权重、Q8 dense、F32 indexer、QSA选块政策、RoPE、PLE、草稿、Loop T 与 adapter。只改变 K/V 的存储编码和对应读取实现。这是 **C1**。

**实现切面：**

| 层级 | 需要增加 / 核对的内容 |
|---|---|
| codec | packed payload/header、signed Hadamard、codebook、scale、舍入、version；独立CPU或慢速GPU参考 |
| 写入 | prefill 按 chunk 直接编码，decode/verify 按行写入；保留 committed/暂存范围 |
| 读取 | 在现有 selected-block attention 边界解码；避免整段200K转成BF16临时矩阵 |
| 几何 | RoPE、旋转、点积空间和V输出空间一致；不能只压缩K而漏掉Q的匹配变换 |
| recent/sink | 明确容量与质量作用；新增存储和tag入F03，和indexer raw ring分开 |
| 事务 | 部分接受、ring覆写、checkpoint尾部、reset与所有Loop state slots |
| 身份 | codec版本、sign表、codebook、scale约定写入manifest/graph/checkpoint身份 |

来源：[Y05] [Y08]。直接复制源代码时保留许可与来源；为 sm_89 选择合法指令和资源配置，不使用 SM120 的性能假设。

**实验顺序：**

1. **codec 与算子参考。** 零值、极值、随机与真实激活，量化/反量化与源码参考一致；检查 dot product 与 attention 输出误差、NaN/Inf、scale异常。这里的 round-trip 不是要求有损编码还原原 FP8 字节。
2. **单层 / 单 visit。** 固定选块、固定输入对照 FP8，分 K/V 误差、attention误差、路由传播；先不同时改 indexer。
3. **普通 T1 短中上下文。** 正确执行、greedy spec/plain在新target内一致、C1数值与任务非劣。
4. **128K / 200K。** 全质量、检索与工具多轮；测真实峰值、带草稿 prefill 与decode，不只报告无草稿cache字节。
5. **已确认有价值的 Loop T。** 对相同 T 的 FP8基线比较，单列每个pass误差积累和任务成功率，再检查T2/T3总预算。

**恢复合同：** packed码和scale编码一次后直接保存/恢复，不在每次 rewind 或 snapshot 中反复“解码—重新量化”。若方案必须改变recent区的精度，提前定义迁移点并验证对同一target的确定性。

**禁止默认在线迁移整段 KV。** 先在冷启动选择 codec；106.5MiB端点余量不支持把旧FP8与新RotG4长时间双持。需要迁移时单独记录最坏双持峰值、分块与失败回滚，不能忽略转换瞬时空间。

**成功标准：** 新增auxiliary、scratch、图资源后仍有显著净空间；满足既有累计质量门和真实任务非劣；目标资源门通过；性能落在预先冻结的容忍范围。压缩率正确但速度/质量不合格，不能晋升默认。

### 10.2 YPF-07B：indexer FP8，只有A结案后才考虑组合

FP8 block indexer 理论上另省约 187.4MiB（T1）/262.4MiB（T2）/337.3MiB（T3），但可能改变 top-block选择，这种离散改变应独立验证。

**单独对照臂：**

| 实验臂 | KV | indexer | 用途 |
|---|---|---|---|
| A0 | 原FP8 | 原F32 | 当前参考 |
| A1 | RotG4 | 原F32 | 纯KV影响 |
| A2 | 原FP8 | FP8 | 纯选块/indexer影响 |
| A3 | RotG4 | FP8 | 仅A1/A2合格后测交互 |

测 top512 block overlap、候选分数间隔与误选位置，并以最终 NLL/检索/工具能力裁决，不能设“overlap高就质量无损”。保存四token尾组和跨prefill/verify分组合同；若改raw ring为更小tail结构，把它列成独立layout变化，保留负控。

单项各自过门不代表 A3 通过：两种误差可能叠加。最终组合须再对原始R0累计参考与当前h8br做双对照。

### 10.3 YPF-08：非对称精度与 LNORD

**阶段0：先利用现有格式做敏感度。**

在现有 H-S tensor manifest 上，按实际激活与路由分析 W13/W2、core/coda、shared expert、HC、QSA/indexer/PLE敏感投影。比较在同字节预算下保护下投影或高敏感层，能否比均匀降位更好。不是从文件名推断全部张量dtype，也不是重新启动已结束的H-XXS全量搜索。

**阶段1：配方可复现性门。**

进入LNORD前必须得到：

- 每个张量实际K、group大小、codebook、rotation/sign、scale与dtype；
- converter完整commit、校准语料hash、每expert样本覆盖和冷expert处理；
- W13/W2非对称策略的实际实现，而不只是README描述；
- 所需原始权重、临时磁盘、CPU RAM和GPU峰值预算。

缺少任一关键项时 BLOCKED，不制作一个自认为“等价v2”的文件。当前主要converter只有同一 `moe_k`，这是待解决事实。[Y03] [Y04] [Y09]

**阶段2：最小内核可行性。**

单层或单expert，对照真实激活，核对旋转+A8+查表+INT8 MMA的完整误差与成本；尤其包括activation量化，不能只比较权重静态RMSE。确认sm_89编译产物没有更高架构指令要求。保留现有IQ路径回退，不为验证新codec同时更换所有dense/HC投影。

**阶段3：全模与Loop。**

普通T1→长上下文→固定T2/T3，逐步验证；DFlash接受率和量化质量分别记账。Loopcore重复使用同一组权重，误差可能重复累积；作者短窗口均值KL不替代这里的任务门。

**价值门：** 获得足够可用空间，且完整prefill、decode、verify、工具轮与能力通过。若实现新loader、converter、kernel的成本很高，而RotG4或现有IQ精度分配已解决容量问题，LNORD直接DEFERRED，不把“更多格式”当成果。

---

## 11. 服务与实验周转候选

### 11.1 YPF-09：原始 token journal，先观测后决定协议

**当前事实：** API重新渲染messages，assistant文本/reasoning会裁剪，tool arguments会重序列化；worker已有raw generated IDs与held-prefix记录，但没有按语义turn来源关联的完整canonical journal。[E10] [E16] [E17]

**第一阶段shadow不改输入：**

- 保存响应ID、父prefix hash、实际生成/已提交/已发送IDs的边界信息。
- 下一轮按当前渲染器得到canonical request IDs，对照上一轮来源IDs。
- 统计 drift位置、原因（空白、JSON顺序、thinking缺省、截断等）、损失prefix长度、额外prefill和总时延。
- 保留当前PrefixCache exact-match与cold回退；观察系统不得因此替换输入IDs。

**仅当实测收益显著时激活：**

1. 同canonical token IDs可直接命中，属于C0。
2. 若提供“服务维护完整历史”的会话协议，则明确谁拥有历史，绑定session、parentprefix、turn、model、tokenizer、template、effort、tool schema与提交回执。
3. 如果调用方主动删除/编辑历史、reasoning或工具参数，不能按可见文本相似强行恢复旧生成IDs。
4. worker enqueue、应用层成功write、客户端确认接收不是同一事实；协议没有客户端ack时，不能声称精确知道客户端已收到全部tokens。
5. 同一句“好的”、同一tool JSON出现在不同会话或不同父前缀时不命中；需要内容归一化也仅作索引候选，来源校验必须通过。

**测试：** 多工具并行/顺序、JSON空白和key顺序、Unicode、空content+reasoning、partial stream、stop、客户端断开、重试、两会话相同文本、错误template/adapter、同prefix不同采样。没有通过来源与负控，不开启替换。

**收益报告：** 请求总体分布中TTFT/完成时间的变化，shadow与激活分开；不只给“命中样本”的倍率，也不把恢复额外thinking造成的质量变化写成纯缓存收益。

### 11.2 YPF-10A：L2热状态策略

**最小候选：** 在现有单stream decode上，对真实热GDN状态子集与流式expert读取试验access policy。查询当前4090的总L2、persisting上限、窗口大小和API可用性；不能用5090常数。

**对照臂：**

- 当前h8br，原AHEAD保留；
- 只改变热状态留存；
- 只改变streaming/evict-first提示；
- 前两项都通过后再测组合。

分别测prefill、plain、verify不同W；Loop时工作集按visit增大。记录DRAM bytes、L2 hit、总wall time、spill/occupancy，而不是用命中率本身判PASS。策略离开阶段时恢复，graph中window/stream生命周期明确。若当前read-ahead已经覆盖收益，结案NO_BENEFIT。

该实验通常不需要复制权重，但也**不减少VRAM容量**。不能把所谓L2常驻视为减少FP32 GDN状态的理由。

### 11.3 YPF-10B：预打包权重与加载时间线

**触发：** 实测重复启动/转换占研究墙钟时间明显，或未来有频繁冷启动需求。没有触发时，运行时优化优先。

**设计范围：**

- 打包本项目已经验证的IQ/Q8/其他实际张量layout；不引入Perence的NVFP4 swizzle作为新量化目标。
- Header绑定完整源内容hash、tensor顺序/shape/dtype、kernel ABI/layout版本；用内容hash而非文件名+大小快检。
- 临时文件写完、校验成功后原子发布；中断/截断/校验失败拒绝加载；原始资产可重建。
- 对齐和并行pread/O_DIRECT按本机文件系统实测；不沿用16线程等常数为默认。
- pinned ring与异步I/O取消必须防止slot提前复用；上游fast模式关闭CRC的选项不进入首版。
- PLE延迟warming是否有用看SSD竞争和首次请求时间；当前已有CPU表和并行读取，仅改加载编排的增量。[P02] [P05]

**验收：** 打包前后张量字节/布局解释一致、logits/state与当前路径一致；错误pack拒绝且不污染live state。冷启动时间、warm-cache启动、首次真实请求、RSS/锁页/磁盘占用分别报告。禁止drop page cache来制造“冷”数据，遵守实验室合同。

**周转价值：** `预计重复加载次数×单次节省` 对比实现/维护成本和首次打包成本；不得把加载快30%写成decode快30%。

### 11.4 YPF-11：明确后置，而非永久忽略

| 条件项 | 何时重新评估 | 第一份证据 | 当前裁决 |
|---|---|---|---|
| 多请求 / Green Context | 真实并发下ITL和prefill互相阻塞 | 串行chunk safe point基线、admission与峰值资源表 | DEFERRED |
| W13/W2 persistent融合 | 当前MoE热点与可消除成本足够 | 原splitkernel完整时间与进展模型 | 条件候选 |
| 随机投机 | 非零温度服务占比显著、用户需要其加速 | 当前plain采样完整算子顺序、proposal分布 | DEFERRED |
| 全程GPU控制器 | hostgap仍是端到端显著瓶颈 | Graph后CPU/GPU时间线与取消合同 | DEFERRED |
| GDN WY / chunk-saves | 新trace证明GDN仍是关键prefill瓶颈 | 当前Qwen4几何/算术与来源差异 | C1独立候选 |
| PLE4 | hostRAM成为实测瓶颈 | 表值误差、真实任务与RAM收益 | 独立C1 |
| 跨重启持久capsule | 真有恢复需求且加载收益成立 | 强身份、全部状态、RNG与恢复成本 | DEFERRED |

**随机采样特别约束：** Yasakani的已审查方法针对确定性proposal `q=δ_d`，接受概率是 `p(d)`，拒绝后从排除d的残差分布采样。若改成随机proposal，必须使用对应的完整接受/残差规则，不能机械照搬。GPU与plain的temperature/top-k/min-p/top-p/约束顺序一致，单token分布与短链联合分布都要测。同seed可重放、与plain同分布、逐token相同是三种不同承诺；当前Qwen4非零温度仍走plain。[Y10] [Y11] [E10]

**不纳入默认融合的路径：** FlashRT relaxed-thinking和改变GDN规约的chunk-saves会改变目标轨迹；答案段严格verify不能恢复已改变的reasoning历史。额外FP8 target副本、全长draft KV、Blackwell专用cluster/PDL/FP4 kernel同样不作为4090当前主线的一部分。[F01] [F04]

---

## 12. 验证矩阵与判门

### 12.1 继承的正式门，不混淆历史和新实验

P2b脚本中的核心标准如下；实施前核对最新正式合同，以下是本次固定版本的真实值。[E03]

| 原门 | 本次实际合同 / 口径 | 本文如何使用 |
|---|---|---|
| G1 | E1 283项、8组；pooled NLL ratio CI95上界≤1.020，最大group≤1.030 | C1组合继续对既有R0累计参考过门 |
| G2 | 六个长文桶，ratio均≤**1.040** | 不把旧探索建议的1.020误写为已执行正式阈值 |
| G3 | 28个needle全部found | 新数值变化与新服务组合继承相关覆盖 |
| G4 | 全部selftest通过，原结果288/288 | 共享kernel变化须保留Inkling相关合同 |
| G5 | 五项greedy spec/plain一致 | Loop/codec新target分别建立同profile对照 |
| G6 | 200K运行结束free≥4096MiB | 原PASS保持原含义；新候选另加全过程峰值守卫 |
| G7 | 指定scratch trim路径与历史Lt plain tokens一致 | 历史固定对照，不把它当任意未来改动的通用参考 |
| G8 | 五项合计spec ms/token≤1.02×当次control | 不只报告快的一个提示 |
| G9 | 特定32K/128K/200K无draft coldprefill≤0.70×h7，取两次快者 | 属于P2b历史门；新候选用配对统计，不每次要求再提速30% |

C0先做与其实现相关的严格状态/序列对照；一旦真正bitwise保持，可复用既有质量证明范围，不为每个小改动重跑昂贵全套。C1必须有短/长文与任务非劣，不能只用“新target内spec==plain”证明旧target质量无损。C2需要原Loop/模型能力门。

### 12.2 新候选的探索门：实施前冻结

下面是本方案的**建议门**，不是已执行结果，也不自动修改正式台账阈值：

| 目的 | 建议晋升条件 |
|---|---|
| 小范围C0性能候选 | 配对中位端到端改善≥3%，配对95%置信区间收益下界>0 |
| 新codec / 复杂执行机制 | 除容量价值外，性能主张优先要求≥5%以覆盖维护成本；纯容量候选另看下行 |
| 纯容量候选 | 实际净释放≥64MiB且解决已登记限制；非目标阶段性能退化不超过预设1%守卫或统计不劣 |
| 非目标场景守卫 | 冻结的关键上下文/模式无明确>1%中位回退；p95退化≤2%，样本足够才判p95 |
| 新目标质量 | 原累计门 + 对h8br/同T的配对非劣；非劣界来自原任务需求并在结果前写明 |
| 新容量安全 | 全过程最小free≥4096MiB；无累积泄漏、graph池无限增长、swap/锁页失控 |
| 维护成本 | 默认关闭、可单项回退、无重复状态权威；新增复杂度与收益相称 |

若某容量候选必须牺牲更多速度才使目标能跑，作为**显式的容量/时延配置**单独评估，不能套用无退化优化结论。估计和实测置信区间不充分时保留NOT_RUN/需补证据，不把噪声勉强判PASS。

### 12.3 测试按风险选择，不做无意义全笛卡尔积

| 维度 | 最小必要覆盖 |
|---|---|
| 上下文 | smoke→8K/32K→128K/204800；沿用六桶质量集，不仅这四档 |
| 目标 | 普通h8br；R03选定的Loop T；T变动单列身份 |
| 模式 | coldprefill、continue、rewind、plain、verify、commit、API工具轮 |
| verify | k=1..实际最大值；接受0/中间/全；最终长度截断与EOS |
| indexer | checkpoint位置mod4=0/1/2/3；chunk边界；raw ring回绕前后 |
| 状态 | snapshot污染恢复、错误身份拒绝、reset generation、取消/异常后下一请求 |
| 图 | eager/graph；recording开关；每种实际shape；warm后HOT设备零分配，host开销另报 |
| 量化 | 单codec/单tensor变化→组合；特殊值；实际6种H-S格式 |
| 融合进展 | 低驻留资源、grid大于resident、不同expert重叠率；无永久spin |
| API | JSON重排、reasoning缺省、工具多轮、断流、同文不同session |
| Loop | core边界、每pass状态、PLE一次、tap位置、adapter非零B拒绝 |
| 恢复粒度 | 保存字节精确；同lineage精确；cold/P1差异按原数值合同 |

阶段顺序应在最便宜的测试失败后立刻停止。没有必要让明显错误的codec继续跑200K；也不应为一个只改load布局的候选重新做全部Loop训练评估。

### 12.4 测量方法

- GPU实验串行，使用既有窗口与资源控制。源码研究可并行，不能在同一4090上并行跑A/B。
- A/B交错，至少5个有效配对作为初筛；固定warmup、功耗/温度记录和提示长度。若噪声或置信区间不足，只为解决该不确定性增加样本。
- 对任务/提示做配对bootstrap，不能把相关token或round当独立样本夸大样本量。
- 分开cold-cache/warm-cache加载、首次graphcapture与稳态；不droppagecache、不改电源/时钟制造有利条件。
- 报告每桶、合计、成功任务数；保留失败和OOM。平均与p95不互相替代，样本太少不报“稳定p95”。
- 服务使用实际交付token和请求完成时间；CLI用于内核/状态验证时明确它忽略EOS等限制。
- 真实测时不启用全logits D2H或逐kernel同步；这些仅诊断另跑。原 `qwen4-prof` 含特定回读和tmax128，不能当成h8br生产verify的直接替身。
- 组合升级时保留“当前基线→单项A→单项B→A+B”，分清交互收益与重复收益。

### 12.5 质量分析的两个参照

1. **累计参照：** 仍对既有R0/正式语料评估，避免每次只允许1%退化、十次后累积明显变差。
2. **增量参照：** 对当前h8br或同T已验收Loop比较，确认本次改动自己的影响。

固定T的模型变化用任务成功率和GPU秒/成功任务衡量；小样本差异给出区间，不能以单个榜单分数宣布模型升级。训练数据、校准数据、策略调参集与最终封存集保持分离。


---

## 13. 现有工具可执行模板

### 13.1 使用范围与现场约束

**下面是供后续实施者使用的模板，本次没有执行。** 路径引用当前实验室已有命名，实施前核对现场文件存在与完整hash。GPU命令由当前正式任务的 `tools/lab_window.sh` 窗口流程包裹，按既定排期串行运行。

继承实际实验室合同：[E18]

- 不改驱动、power limit、时钟、systemd配置或生产目录；不drop page cache。
- 构建/安装前后运行 `tools/driver_guard.sh check`；异常按原合同停止。
- 不直接kill生产进程，不用新脚本绕过窗口。
- 源码和证据在独立工作目录；一项修改一个可归因提交，保留许可。
- 本文没有安排下载大权重、部署、推送或发布；这些不是生成计划时已经发生的操作。

### 13.2 路径与环境

在独立任务shell中准备变量。`QPF_MODELS` 使用现有 `env.sh` 中的MODELS实际值；不是要求移动模型。下面的占位值必须替换，目录存在性检查会阻止误运行。

```bash
set -euo pipefail

QPF_LAB="$HOME/inkling-lab-v3"
QPF_MODELS="/REPLACE_WITH_EXISTING_MODELS_ROOT"
QPF_BIN="$QPF_LAB/runs/q4/bin/astral-q4-7d310487"
QPF_MODEL="$QPF_MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
QPF_DRAFT="$QPF_MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
QPF_IQ="$QPF_MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
QPF_IDS="$QPF_LAB/runs/queue_20261207g/doc_204800.ids"
QPF_SMALL_IDS="$QPF_LAB/runs/queue_20261207g/a1.ids"
QPF_OUT="$QPF_LAB/runs/ypf_20261209_candidate01"

test -x "$QPF_BIN"
test -d "$QPF_MODEL"
test -d "$QPF_DRAFT"
test -f "$QPF_IQ"
test -f "$QPF_IDS"
test -f "$QPF_SMALL_IDS"
test ! -e "$QPF_OUT"
mkdir -p "$QPF_OUT"

sha256sum "$QPF_BIN" "$QPF_IDS" "$QPF_SMALL_IDS" \
  > "$QPF_OUT/input_fingerprints.txt"

# 仅清理当前任务shell的继承实验开关，不影响服务进程。
while IFS= read -r QPF_VAR; do
  unset "$QPF_VAR"
done < <(compgen -v ASTRAL_)

export CUDA_MODULE_LOADING=EAGER

QPF_H8B=(
  ASTRAL_P1_PREFILL=all
  ASTRAL_Q4_DENSE=q8
  ASTRAL_Q4_KV=fp8
  "ASTRAL_Q4_EXPERTS_GGUF=$QPF_IQ"
  ASTRAL_Q4_DENSE_MMA=f16
  ASTRAL_Q8_WARP_ROWS=4
  ASTRAL_Q4_AHEAD=16
  ASTRAL_Q4_AHEAD_V=0
  ASTRAL_Q4_FAST_SMALL=1
  ASTRAL_Q4_AHEAD_UP=1
  ASTRAL_Q4_GRAPH=2
  ASTRAL_Q4_ATTN_MMA=1
  ASTRAL_Q4_HC_MMA=1
  ASTRAL_Q4_P1_ROUTER=1
  ASTRAL_Q4_IDX_MMA=1
  ASTRAL_GDN_R8=1
  ASTRAL_Q4_GEMM_L=1
  ASTRAL_Q4_MOE_NOREP=1
  ASTRAL_Q4_HC_FUSE=1
)
```

P2b记录二进制SHA256以 `18f583e5` 开头；只作定位提示，正式manifest保留全hash。若现场文件更新，不能只按文件名认为仍是同一个binary。

`ASTRAL_Q4_TMAX` 在当前代码只由 `xm-score` 使用；以下 `qwen4-turns/spec/gpu` **必须显式传 `--tmax`**。h8br服务增加 `ASTRAL_Q4_REUSE=1`；`qwen4-turns` 本身使用PrefixCache，不靠该变量启用。

### 13.3 CPU header检查：不等于实际运行时显存

```bash
"$QPF_BIN" qwen4-inspect "$QPF_MODEL" \
  --capacity 8192,32768,131072,206848 \
  --chunk 2048 --verify 8 \
  > "$QPF_OUT/inspect.json"
```

这是header/通用profile检查，没有OUT位置参数，没有 `--loop`、`--tmax`、`--ledger`。不能拿其P2Fp8/P2Nvfp4估算当成当前H-S+F32indexer实际分配。[E09] [E15]

### 13.4 未对齐 checkpoint 的最小定向实验

先使用固定权重/KV、关闭P1/Graph的诊断臂，排除冷prefill分块算术差异；这仍是当前量化资产，不是官方全BF16模型。

```bash
env \
  ASTRAL_Q4_DENSE=q8 \
  ASTRAL_Q4_KV=fp8 \
  "ASTRAL_Q4_EXPERTS_GGUF=$QPF_IQ" \
  ASTRAL_P1_PREFILL=off \
  ASTRAL_Q4_GRAPH=0 \
  "$QPF_BIN" qwen4-turns \
  "$QPF_MODEL" none "$QPF_OUT/cp_m1_wrap" \
  --capacity 8192 --turns 4097,4105 \
  --n 2056 --tmax 2048 \
  "@$QPF_IDS" \
  > "$QPF_OUT/cp_m1_wrap.log" 2>&1
```

第一轮checkpoint在4097，mod4=1；plain生成2056个输出实际消费2055行，超过2051行rawring。第二轮是原文prefix延长而不包含之前生成的完整后缀，预期走rewind。**必须检查实际路径，不能只根据命令意图判断已覆盖。**

```bash
python3 - "$QPF_OUT/cp_m1_wrap.json" <<'PY'
import json, sys
j = json.load(open(sys.argv[1], encoding="utf-8"))
rows = j["turns"]
assert len(rows) == 2, "expected two turns"
assert rows[1]["path"] == "rewind", rows[1]["path"]
assert rows[1]["skipped"] == 4097, rows[1]["skipped"]
assert all(r["replay_bitwise"] is True for r in rows), \
    "same-lineage replay differs; retain raw evidence"
print("same-lineage replay checks PASS; raw-tail coverage still reviewed separately")
PY
```

若token轨迹恰巧导致不同路径，记录未覆盖并改用能强制不同后缀的冻结fixture，不修改判门字段。

接着按必要性补矩阵：

| 变量 | 对照值 |
|---|---|
| checkpoint mod4 | 4096/4097/4098/4099；第二turn分别+8 |
| 后缀 | n128与n2056 |
| target算术 | 诊断臂通过后才测完整h8b |
| draft / Graph | none先；随后当前draft、对应Graph |
| 长度 | 8K容量最小复现；再按需要扩到长文 |

该CLI的 `replay_bitwise` 检查prompt logits，不能保证错误block一定被选中。因此最小实验无差异也不能完全关闭源代码风险：应增加**拟议的只读debug导出**，检查未完成rawtail、首个补全block key、kept列表；该导出当前尚不存在。不要加 `--chain`（变成continue实验），不要加 `--score`（lmax升至tmax，增加约GiB级logits空间）。

### 13.5 实际 state ledger：短输入、大容量

```bash
env "${QPF_H8B[@]}" \
  "$QPF_BIN" qwen4-gpu \
  "$QPF_MODEL" "$QPF_OUT/state_206848" \
  --capacity 206848 --tmax 2048 \
  --dump-layers 3 --kept-only \
  "@$QPF_SMALL_IDS" \
  > "$QPF_OUT/state_206848.log" 2>&1

python3 - "$QPF_OUT/state_206848.json" <<'PY'
import json, sys
j = json.load(open(sys.argv[1], encoding="utf-8"))
m = j["memory"]
assert m["ledger_match"] is True
assert all(r["planned"] == r["allocated"] for r in m["ledger"])
for r in m["ledger"]:
    print(r["name"], r["planned"], r["allocated"])
print("State buffers agree; weights, scratch, graphs and transient peaks need separate accounting.")
PY
```

它不等于200K完整peak，也不含尚未分配的draft/verify事务。`--dump-layers` 进入支持大tmax的路径；不带它的普通trace路径有≤128token限制。`--kept-only` 避免导出大层激活。[E15]

### 13.6 当前带草稿基线与冷prefill

```bash
env "${QPF_H8B[@]}" \
  ASTRAL_Q4_ARENA=1 \
  ASTRAL_Q4_DRAFT=q8 \
  ASTRAL_Q4_DRAFT_FLOOR=0.35 \
  "$QPF_BIN" qwen4-spec \
  "$QPF_MODEL" "$QPF_DRAFT" "$QPF_OUT/spec_200k_r1" \
  --capacity 206848 --tmax 2048 --n 256 \
  "@$QPF_IDS" \
  > "$QPF_OUT/spec_200k_r1.log" 2>&1

python3 - "$QPF_OUT/spec_200k_r1.json" <<'PY'
import json, sys
j = json.load(open(sys.argv[1], encoding="utf-8"))
assert j["memory"]["ledger_match"] is True
s = j["spec"]
assert s["equal_to_plain"] is True, "spec/plain mismatch"
n = len(s["tokens"]) - 1
assert n > 0
print("decode_ms_per_requested_output", s["decode_ms"] / n)
print("produced_before_truncation", s["produced"])
print("requested_output_excluding_prefill_anchor", n)
PY

env "${QPF_H8B[@]}" \
  "$QPF_BIN" qwen4-spec \
  "$QPF_MODEL" none "$QPF_OUT/prefill_200k_r1" \
  --capacity 206848 --tmax 2048 --n 2 \
  "@$QPF_IDS" \
  > "$QPF_OUT/prefill_200k_r1.log" 2>&1
```

`qwen4-spec` 有draft时自动先plain、reset后再spec，不是两个独立随机输入；但只报退出码仍不够，`equal_to_plain=false` 不自动导致非零退出。该CLI按固定n生成并忽略EOS；分母排除prefill已给出的首anchor，超预算产生的内部token另报，不拿它替代API完成时间。

无draft的 `plain.prefill_ms` 用于与P2b相同路径的重新测量。新增实验应交错重复取统计量；不要继续用“两次最小值”与候选中位数混比。

### 13.7 成本遥测与未来工具

逐轮chance诊断可在上述spec命令上增加现有 `ASTRAL_SPEC_CHANCE=1`，读取：

```text
spec.rounds[].pos
spec.rounds[].drafts
spec.rounds[].accepted
spec.rounds[].chance
spec.rounds[].draft_ms
spec.rounds[].verify_ms
spec.rounds[].commit_ms
```

独立记录它增加的回读成本。当前CLI没有“新控制器”“RotG4”“Loop spec/turns”等本文候选的现成开关，不能编造运行命令。

未来实现可补如下**拟议工具**，命名由项目实际约定决定：

| 拟议工具 / 扩展 | 最低输入 | 最低输出 |
|---|---|---|
| 生命周期/容量报告扩展 | Session layout、plan、allocation events | logical与physical峰值、alias证明 |
| 控制器离线分析 | 已验证round telemetry、校准/验证划分 | 覆盖范围、置信区间、未观测项、成本上界 |
| codec对照探针 | 同target输入、固定selected blocks | 编码参考、算子误差、内存与时延 |
| Loop graph门 | 固定adapter/T、相同shape | eager/graph状态和输出、HOT分配计数 |
| 状态尾组debug | checkpoint lineage与indexer buffers | rawtail/block key/tag前后checksum |

这些扩展先通过CPU/小GPU错误注入，证明“能抓住错位/污染/错身份”，再进入长文实验。

---

## 14. 分阶段安排、成本与停止规则

### 14.1 队列保护

本方案不插队、不占用正在运行的实验窗口。将来纳入正式计划时采用两种方式：

- **现有ID补强**：scratch、内存计量、R1定向覆盖等，附加技术证据并由原任务控制执行时间。
- **独立后续候选**：普通控制器、Loop Graph/复用/Draft、codec等，在依赖满足后逐项立合同。

Q4-16原有的“≥3%候选需要结案或阻塞理由”只对其已经登记的范围负责。本次未启动的候选记录DEFERRED/触发条件即可，不能因为研究目录变长就永远无法完成M6。

### 14.2 建议执行波次

| 波次 | 工作 | 结束时必须能回答 |
|---|---|---|
| 现在：只读与CPU准备 | 本文快照、候选去重、现有trace分析、manifest和生命周期设计 | 哪一项有本地增量，哪项已有或无证据 |
| 现有普通主线的剩余窗口 | 按原Q4-21/M5/M6；只按需吸收YPF-00/01 | 当前h8br的正式收敛是否完成 |
| 原LQ-R03 | 同底座T1/T2/T3能力与任务成本 | 固定Loop target值得保留哪一个T |
| 后续普通增量筛选 | YPF-02成本上界、YPF-03小边界、YPF-10A必要时；不占R03已排GPU窗口 | 哪一项实际≥3%且无容量/质量退化 |
| 有价值的Loop执行波次 | YPF-04优先；YPF-03 Loop段；按负载选YPF-05/06 | 目标能力保持时能否降低任务成本 |
| 容量受阻时 | YPF-07A，必要时07B，最后08 | 哪个真实容量配置可过门 |
| 明确产品需求后 | journal激活、packed、并发/随机采样 | 投入是否解决真实服务瓶颈 |

R03按原排期直接承接M6；此前对新增普通候选只使用已有日志和CPU分析，不插入新的GPU诊断。不同波次不是强制全部完成。任何一项没有触发条件，可以长期DEFERRED；研究完整性不等于实现所有技术。

### 14.3 工作量级估计

以下是规划估计，不是已消耗工时或收益承诺；代码变化和GPU排期以现场为准。

| 候选 | 工程量级 | 首轮GPU筛选建议 | 主要不确定性 |
|---|---|---|---|
| 快照/旧trace/manifest | 0.5—1人日 | 尽量0；定向状态补测另排 | 现场未推送差异 |
| scratch一个arena组 | 1—3人日 | 0.5—2 GPU小时初筛 | 异步生命周期/graph池 |
| verify宽度控制器 | 2—4人日 | 1—3 GPU小时初筛 | 缺反事实与校准收益 |
| 单个小融合 | 2—4人日 | 0.5—2 GPU小时初筛 | 舍入/寄存器/实际热点 |
| 固定T Loop Graph | 2—5人日 | 1—3 GPU小时初筛 | shape/地址/PLE边界 |
| Loop checkpoint | 3—6人日 | 1—3 GPU小时初筛 | tail/ring、异常恢复 |
| Loop DFlash2首轮 | 4—8人日 | 2—4 GPU小时诊断 | taps分布、局部提交、容量 |
| RotG4本地codec | 7—12人日 | 小探针后按原全质量预算 | QSA读取、质量/性能 |
| LNORD新codec完整接入 | 10—20+人日 | 配方门前不占GPU | converter缺口与全路径维护 |
| L2策略A/B | 0.5—2人日 | 0.5—1 GPU小时 | 现有预读交互、可回收成本 |
| token journal shadow | 1—3人日 | 尽量服务回放/CPU | 真实复用损失与协议 |
| packed加载 | 2—4人日 | 少量parity验证 | SSD/RAM与重复加载频率 |

全量质量/200K/长会话稳定性耗时不包含在“初筛”中，按原合同预算单列。初筛不应为了用满预算继续试无希望参数。

### 14.4 一项修改最多两轮有证据修正

继承原实验室规则：

- 第一轮失败先定位具体原因：错误实现、口径错误、容量不足、没有收益、能力下降。
- 只有profiler、state diff或数值证据支持明确修正才做第二轮。
- 第二轮仍失败，按 `FAIL / NO_BENEFIT / BLOCKED / DEFERRED` 结案，保留证据；不改门槛、不删难例、不自动换目标。
- 一个负结果可以为后续不同机制提供边界，但不能以改名重新计为从未尝试。

---

## 15. 集成、交付与回退

### 15.1 代码职责映射

| 接入面 | 当前实际文件 | 后续改动边界 |
|---|---|---|
| 计划/visit/state身份 | `crates/model/src/qwen4/plan.rs` | 追加必要identity/验证，保留单一执行顺序 |
| Session/事务/图/前缀 | `crates/model/src/qwen4/session.rs` | Loop组合、snapshot边界、稳定地址；不另设状态权威 |
| 草稿与成本观测 | `crates/model/src/qwen4/draft.rs` 及Session调用处 | 复用selector/tap/ring；控制器与遥测分离 |
| Loop数学参考 | `crates/model/src/qwen4/loop_ref.rs` | 先保持当前adapter语义；新格式有独立oracle |
| 内存账 | `crates/model/src/qwen4/memory.rs`、`Session::state_ledger` | 区分估算与实际、补scratch/codec/graph |
| CUDA接口与内核 | `crates/kernels/src/qwen4.rs`、`crates/kernels-src/cu/qwen4.cu` | 最小边界；新codec可独立文件，名字待实施确定 |
| API输入/回执 | `crates/api/src/qwen4chat.rs`、`qwen4engine.rs`、`lib.rs` | shadow来源观测优先，不隐式改历史 |
| 现有CLI验证 | `crates/cli/src/main.rs` | 复用实际参数；新测试输出显式判门 |
| 正式任务与证据 | `docs/inkling-4090-lab-v3.0` | 原ID追加回执/来源，保留失败历史 |

### 15.2 每个候选一份结案包

```text
candidate/
  contract.md              # 实验前冻结：目标、门、范围与预算
  manifest.json            # 完整身份、flags、资产和数据hash
  source_map.md            # 来源SHA、复制/改写范围、license
  commands.sh              # 精确命令，不只README摘要
  raw/                     # 原始log、JSON、必要状态diff
  memory.csv               # 状态、scratch、峰值与计算口径
  performance.csv          # 每个配对、每桶与总体
  quality.json             # 适用门、样本数、区间和失败
  verdict.md               # 结果、限制、回退、下一触发条件
```

这是拟议组织；已有任务目录有对应格式时直接沿用，不为了统一外观迁移旧证据。

### 15.3 晋升默认前

- 功能和性能开关默认保持旧路径，新增配置不改变现有h8br。
- 共享kernel变化明确影响Inkling哪些路径，复用相关selftest/golden，不能只测Qwen4。
- 单项通过后再测试组合；权重/KV/indexer/Loop/控制器同时切换没有可归因性。
- 删除旧路径前要有维护理由；探索期保留split/eager/FP8/旧loader作为回退。
- 回退涉及state layout或codec时重新创建Session，不能用旧graph/checkpoint读取新布局。
- manifest/source/license与结果一起交付；论文或README外部数字不混入本机结果表。
- 推送、发布、部署按届时任务授权与原流程进行；本次交付只到方案。

### 15.4 状态定义

| 状态 | 使用条件 |
|---|---|
| NOT_RUN | 方案已写，尚未执行 |
| RUNNING | 已在正式任务中开始，原始输出持续保存 |
| PASS | 所有适用冻结门通过，证据完整 |
| FAIL | 正确性/质量/资源等硬门失败 |
| NO_BENEFIT | 实现可用，但收益未达预定门 |
| BLOCKED | 缺配方/资产/接口/资源等必要条件 |
| DEFERRED | 暂不满足价值或排期触发条件 |

“程序启动”“编译成功”“已有上游实现”“有一条快的提示”均不等于PASS。

---

## 16. 交接结论与未决问题

### 16.1 本文已完成的交付

- 固定当前真实q4-m0与v3.0.284台账，校准H5/H6/H7b/R1/P2b/F03等状态。
- 对照七份相关方案及评审，剔除已实现的普通Graph、bounded draft ring、前缀缓存、多行/分组MoE等重复任务。
- 审查三来源中与当前4090和Loop有关的真实运行路径、格式、限制与测试。
- 给出Loop状态/385MiB工作区/RotG4的可复算容量表。
- 将有价值的增量拆成依赖明确、可回退的工作卡与验证门。
- 提供当前CLI能够执行的模板，并标出尚需实现的接口。

### 16.2 尚未被证明的事情

1. 外部机制移植到这张4090后究竟能快多少。
2. RotG4或新的专家编码能否在当前质量门下提高可用Loop容量。
3. 当前固定adapter的T2/T3对用户任务是否有稳定能力/成本收益。
4. 原DFlash2在Loop target上是否值得使用或训练适配。
5. 未对齐checkpoint+rawring回绕的源码风险是否实际产生状态/输出错误。
6. raw-token journal、L2策略、packed加载在真实工作负载中是否足以抵偿复杂度。
7. T3+200K能否保持现有4096MiB余量及质量合同。

这些未决问题都有对应的最小可否证实验；没有必要先将所有机制接入才能回答。

### 16.3 建议第一份后续实施单

在现有排期允许的节点，从以下最小集合开始：

1. 复用本次manifest与当前trace，补scratch/峰值账；
2. 将checkpoint尾组风险加入现有Q4-18定向覆盖，按证据决定是否修复；
3. 仅用已有日志和CPU，计算floor0.35以外的成本优化上界，不新增GPU前置；
4. 按原计划完成M6、LQ-R03；
5. 只对R03值得保留的固定T，选择Loop Graph或一个小融合先做；
6. 容量阻塞时才启动RotG4单变量实验。

成功的融合结果应是：现有引擎增加少量经过证明的能力，每项有明确责任与证据，而当前已经形成的质量、状态和200K部署合同继续成立。

---

## 附录 A：公式、计量与状态说明

### A.1 容量公式复算

以下CPU代码只复算本文主payload，不读取模型或使用GPU：

```python
from math import ceil

N = 206848
tmax = 2048
MiB = 1 << 20

qsa_raw = (tmax + 3) * 128 * 4
gdn_slot = 2 * MiB + 96 * 1024
loop_scratch = (6 * 8192 + 128) * tmax * 4

print("LoopScratch MiB:", loop_scratch / MiB)
for T in (1, 2, 3):
    qsa = 10 + 4 * (T - 1)
    gdn = 30 + 12 * (T - 1)
    fp8_kv = qsa * N * 1040
    f32_idx = qsa * ceil(N / 4) * 128 * 4
    rot_kv = qsa * N * 544
    fp8_idx = qsa * ceil(N / 4) * (128 + 4)
    persistent = fp8_kv + f32_idx + qsa * qsa_raw + gdn * gdn_slot
    print({
        "T": T,
        "qsa_visits": qsa,
        "gdn_visits": gdn,
        "fp8_kv_MiB": fp8_kv / MiB,
        "f32_idx_MiB": f32_idx / MiB,
        "rotg4_kv_MiB": rot_kv / MiB,
        "fp8_idx_MiB": fp8_idx / MiB,
        "kv_only_save_MiB": (fp8_kv - rot_kv) / MiB,
        "idx_only_save_MiB": (f32_idx - fp8_idx) / MiB,
        "current_persistent_MiB": persistent / MiB,
    })
```

这里没有扣除RotG4新增的BF16attention ring/sinks/tags，没有计算adapter/graphs/scratch/allocator/peak；不能把脚本输出直接用作fits判定。

### A.2 拟议的候选回执关键字段

```json
{
  "schema": "proposed-ypf-receipt-v1",
  "candidate": "YPF-02",
  "status": "NOT_RUN",
  "evidence_kind": "design_only",
  "engine_commit": "7d3104876cab99de54fe3c0f5a719142e242de42",
  "ledger_commit": "b8c3fb485a94b6c096f797a163a9c93d40f03510",
  "baseline_profile": "h8br",
  "target_manifest_sha256": null,
  "draft_manifest_sha256": null,
  "adapter_manifest_sha256": null,
  "plan_fingerprint": null,
  "fixed_T": null,
  "capacity_tokens": 206848,
  "tmax": 2048,
  "quality_reference": "existing-R0-plus-current-baseline",
  "sampling_contract": "greedy",
  "gpu_result": null,
  "new_default_enabled": false
}
```

null表示尚未提供/尚未执行，不可在结案时继续保留关键身份为空。新配置名、模块和字段都是设计建议，未伪装为当前仓库已经存在的API。


---

## 附录 B：证据索引

仓库链接固定到本次审计SHA；L07是本次读取的已保存方案。证据描述区分源码事实、历史结果和设计建议。源码中的注释/作者数字不自动等于4090实测。

### B.1 当前引擎、正式台账与评审

| 引用 | 证据用途 | 文件 / 文档 |
|---|---|---|
| [E01] | 引擎固定快照 | q4-m0：7d310487 |
| [E02] | 正式任务与结案 | docs/07_tasks.md |
| [E03] | P2b门、flags、度量 | tools/q4/q4_p2b_gate.sh |
| [E04] | R1实际结果 | R1 verdict |
| [E05] | Session、state、Graph、checkpoint | crates/model/src/qwen4/session.rs |
| [E06] | DFlash2 ring、tap、chance | crates/model/src/qwen4/draft.rs |
| [E07] | visit/state/physical layer计划 | crates/model/src/qwen4/plan.rs |
| [E08] | Loop adapter真实支持范围 | crates/model/src/qwen4/loop_ref.rs |
| [E09] | 通用内存估算和边界 | crates/model/src/qwen4/memory.rs |
| [E10] | API执行、回执、采样 | crates/api/src/qwen4engine.rs |
| [E11] | P2b实际结果 | P2b verdict |
| [E12] | Loop原计划评审 | research/20261205/qwen4-loop-plan-review.md |
| [E13] | Hybrid计划评审与已有负证据 | research/20261208/hybrid-plan-review.md |
| [E14] | QSA raw ring与分组池化 | crates/kernels-src/cu/qwen4.cu |
| [E15] | 现有CLI语法与JSON | crates/cli/src/main.rs |
| [E16] | chat/工具JSON规范化 | crates/api/src/qwen4chat.rs |
| [E17] | 请求输入边界 | crates/api/src/lib.rs |
| [E18] | 实验室执行合同 | AGENTS.md |
| [E19] | R1正式脚本 | tools/q4/q4_r1_gate.sh |
| [E20] | 早期rewind覆盖范围 | tools/q4/q4_r2_smoke.sh |
| [E21] | QSA kernel wrapper与调用顺序 | crates/kernels/src/qwen4.rs |

### B.2 已有后续计划

| 引用 | 证据用途 | 文件 / 文档 |
|---|---|---|
| [L01] | 原Qwen4接入基础 | 2026-12-04 foundation |
| [L02] | canonical Loop融合基础 | 2026-12-05 Loop foundation |
| [L03] | 量化迁移与H-S | 2026-12-08 quantization migration |
| [L04] | NInfer增量路线 | 2026-12-08 NInfer |
| [L05] | Perence×LoopedWSP旧方案 | 2026-12-06 Perence/LoopedWSP |
| [L06] | Hybrid独立方案 | 2026-12-08 Hybrid |
| [L07] | Zen后续方案（本次读取版本） | 2026-12-09 Zen |

### B.3 Yasakani

| 引用 | 证据用途 | 文件 / 文档 |
|---|---|---|
| [Y01] | 实际allocator、状态、加载 | src/qwen4/engine_qwen4.cpp |
| [Y02] | Loop fused epilogue、非零LoRA警告 | src/qwen4/q4_loop.cu |
| [Y03] | LNORD位宽与计算 | src/qwen4/q4_moe_lnord.cuh |
| [Y04] | 实际W13/W2转换路径 | tools/convert/qwen4_lnord_convert.py |
| [Y05] | RotG4编码与旋转 | src/kv/rotg4_codec.cuh |
| [Y06] | state v3校验与载荷 | src/qwen4/q4_state_blob.hpp |
| [Y07] | turn token side-table | python/yasakani/qwen4_tokenizer.py |
| [Y08] | RotG4 QSA实际读写 | src/qwen4/q4_qsa_rotg4.cu |
| [Y09] | converter profile只有一个moe_k | tools/convert/lnord_codec.py |
| [Y10] | 确定性proposal采样合同 | src/qwen4/engine_qwen4.hpp |
| [Y11] | 非零温度分布/短链测试 | python/tests/test_qwen4_temp_spec.py |
| [Y12] | Loop布局与HC描述符 | src/qwen4/q4_loop.hpp |
| [Y13] | 短窗口质量评价范围 | tools/convert/eval_qwen4_quality.py |

### B.4 Perence

| 引用 | 证据用途 | 文件 / 文档 |
|---|---|---|
| [P01] | L2资源政策 | crates/perence-5090/src/l2_arena.rs |
| [P02] | q4bin、对齐、I/O、校验 | crates/qwen4-weights/src/flat_image.rs |
| [P03] | 实际dual-stream、draft pack身份、PLE编排 | crates/qwen4-server/src/gpu_engine.rs |
| [P04] | Green Context策略层 | crates/perence-5090/src/green_ctx_scheduler.rs |
| [P05] | SSD/PLE延迟prefetch | crates/qwen4-weights/src/ssd_engram_runtime.rs |
| [P06] | q4state strict与legacy校验 | crates/qwen4-cache/src/state_snapshot.rs |

### B.5 FlashRT

| 引用 | 证据用途 | 文件 / 文档 |
|---|---|---|
| [F01] | Inkling SM120范围 | docs/inkling2_rtx_usage.md |
| [F02] | adaptive verify成本策略 | flash_rt/frontends/torch/_inkling2_rtx_dflash2.py |
| [F03] | fused expert动态工作领取 | csrc/kernels/inkling2/inkling2_moe.cu |
| [F04] | Qwen3.6与relaxed thinking范围 | docs/qwen36_nvfp4.md |
| [F05] | WARM/HOT与执行权威 | docs/model_runtime_api.md |
| [F06] | visit融合与舍入/cluster边界 | csrc/kernels/inkling2/inkling2_visit.cu |
| [F07] | 少SM进展与多行expert测试 | tests/test_inkling2_rtx_experts.py |
| [F08] | capsule chunk与恢复语义 | serving/qwen36_agent/capsules.md |

### B.6 硬件官方资料

| 引用 | 证据用途 | 文件 / 文档 |
|---|---|---|
| [H01] | Green Context能力与进展限制 | NVIDIA CUDA Driver API |
| [H02] | PDL要求CC9.0+ | NVIDIA Programming Guide |
| [H03] | thread block cluster / DSMEM | NVIDIA CUDA 12.9 Programming Guide |
| [H04] | bulk prefetch目标架构 | NVIDIA PTX ISA 12.3 |

H01读取时为较新的Driver API文档；这里只用于核对架构范围与并行保证，**不是要求升级现场驱动**。现场仍按当前驱动/工具链查询实际可用API，并遵守原实验室版本边界。

### B.7 关键证据的定位提示

- 当前Session：checkpoint/rewind约1627—1695行；attach_draft/mtp约2039、2101；launch/warm_graphs约2436—2515；具体以固定SHA文件为准。
- CUDA indexer：idx_store/idx_blocks约344—382行；wrapper约649—714行。
- Yasakani：Loop非零LoRA警告约556—575；workspace/mixer epilogue约1083、1160；实际RotG4和indexer分配约engine_qwen4.cpp 761—782、871—885。
- Perence：dual-stream实际分配与默认开关约gpu_engine.rs 42506—42584；safe-point launch约45265—45334。策略层常数不能替代这些实际请求。
- FlashRT：adaptive controller约368—425；visit boundary约203—365；fused MoE工作领取约1100—1270；16-SM测试约78—97。

### B.8 本文校验记录

- 已按当前源码核对命令、选项位置和JSON字段；没有执行GPU命令。
- 已独立交叉审查当前分支、两类来源实现、状态提交语义、容量表、排期和控制器统计边界；发现的anchor/PLE/恢复范围歧义已修正。
- 发布前对文档中的CPU公式执行复算，对Bash模板只做语法检查；这不构成模型、内核或GPU性能验收。
- 本文所有新候选仍为NOT_RUN；任何上游测试、旧PASS或审查结论都没有被写成新候选的本机PASS。

[E01]: https://github.com/lkyprogramer/inkling-4090-engine/tree/7d3104876cab99de54fe3c0f5a719142e242de42
[E02]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[E03]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/tools/q4/q4_p2b_gate.sh
[E04]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/tools/q4/results/r1_gate_20261209/verdict.txt
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/model/src/qwen4/session.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/model/src/qwen4/draft.rs
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/model/src/qwen4/plan.rs
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/model/src/qwen4/loop_ref.rs
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/model/src/qwen4/memory.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/api/src/qwen4engine.rs
[E11]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21d_20261209/p2b_gate/verdict.txt
[E12]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/research/20261205/qwen4-loop-plan-review.md
[E13]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/research/20261208/hybrid-plan-review.md
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/kernels-src/cu/qwen4.cu
[E15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/cli/src/main.rs
[E16]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/api/src/qwen4chat.rs
[E17]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/api/src/lib.rs
[E18]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/AGENTS.md
[E19]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/tools/q4/q4_r1_gate.sh
[E20]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/inkling-4090-lab-v3.0/tools/q4/q4_r2_smoke.sh
[E21]: https://github.com/lkyprogramer/inkling-4090-engine/blob/7d3104876cab99de54fe3c0f5a719142e242de42/crates/kernels/src/qwen4.rs
[L01]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/Qwen4_4090_Integration_Foundation_Plan_20261204.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/Qwen4_LoopQwen4_4090_Foundation_and_Evolution_Plan_20261205.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md
[L04]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/Qwen4_4090_NInfer_Execution_Plan_20261208.md
[L05]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/Perence_LoopedWSP_Qwen4_4090_Exploration_Plan_20261206.md
[L06]: https://github.com/lkyprogramer/CodexGame/blob/b8c3fb485a94b6c096f797a163a9c93d40f03510/docs/Qwen4_4090_Hybrid_Exploration_Plan_20261208.md
[L07]: https://chatgpt.com/library?file_id=libfile_fde3_f-b0e22157d29481918ca8596f2c59afac_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[Y01]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/engine_qwen4.cpp
[Y02]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/q4_loop.cu
[Y03]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/q4_moe_lnord.cuh
[Y04]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/tools/convert/qwen4_lnord_convert.py
[Y05]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/kv/rotg4_codec.cuh
[Y06]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/q4_state_blob.hpp
[Y07]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/python/yasakani/qwen4_tokenizer.py
[Y08]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/q4_qsa_rotg4.cu
[Y09]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/tools/convert/lnord_codec.py
[Y10]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/engine_qwen4.hpp
[Y11]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/python/tests/test_qwen4_temp_spec.py
[Y12]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/src/qwen4/q4_loop.hpp
[Y13]: https://github.com/yasakani-dev/yasakani/blob/0f75029314a60c2d8e2a2bd55ee4f4d336cea1fb/tools/convert/eval_qwen4_quality.py
[P01]: https://github.com/PcificLtd/perence/blob/0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2/crates/perence-5090/src/l2_arena.rs
[P02]: https://github.com/PcificLtd/perence/blob/0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2/crates/qwen4-weights/src/flat_image.rs
[P03]: https://github.com/PcificLtd/perence/blob/0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2/crates/qwen4-server/src/gpu_engine.rs
[P04]: https://github.com/PcificLtd/perence/blob/0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2/crates/perence-5090/src/green_ctx_scheduler.rs
[P05]: https://github.com/PcificLtd/perence/blob/0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2/crates/qwen4-weights/src/ssd_engram_runtime.rs
[P06]: https://github.com/PcificLtd/perence/blob/0a29cc6e837d51fd14b3b8f6d7b83b3d9e59a2b2/crates/qwen4-cache/src/state_snapshot.rs
[F01]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/docs/inkling2_rtx_usage.md
[F02]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/flash_rt/frontends/torch/_inkling2_rtx_dflash2.py
[F03]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/csrc/kernels/inkling2/inkling2_moe.cu
[F04]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/docs/qwen36_nvfp4.md
[F05]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/docs/model_runtime_api.md
[F06]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/csrc/kernels/inkling2/inkling2_visit.cu
[F07]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/tests/test_inkling2_rtx_experts.py
[F08]: https://github.com/flashrt-project/FlashRT/blob/f0fdc36338d29bfd0ffe47f7c7f753ed912292b8/serving/qwen36_agent/capsules.md
[H01]: https://docs.nvidia.com/cuda/cuda-driver-api/cuda_driver_api/group__CUDA__GREEN__CONTEXTS.html
[H02]: https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html
[H03]: https://docs.nvidia.com/cuda/archive/12.9.0/cuda-c-programming-guide/index.html
[H04]: https://docs.nvidia.com/cuda/archive/12.3.0/parallel-thread-execution/index.html
