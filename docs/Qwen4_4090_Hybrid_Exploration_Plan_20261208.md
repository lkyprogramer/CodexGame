# Qwen4 / RTX 4090 Hybrid 独立探索改造方案

**DFlash2 + DSpine + DFly2 启发式融合**

**版本：1.0 · 日期：2026-12-08（Asia/Shanghai）**  
**性质：基于当前源码、实验台账和原始论文的研究设计；本方案中的 Hybrid 尚未实现、训练或实测。**  
**适用对象：自研 Astral Rust/CUDA 分支，Qwen4-35B-A3B，单张 RTX 4090 24GB，64GB 主机内存，有限 SSD；普通 Qwen4 优先，Looped-Qwen4 后续单独评估。**

## 阅读导航

- §0–3：是否值得做、目前真实基础、收益计算。
- §4–7：诊断方法、拟议结构、提交契约、具体代码改造。
- §8–10：数据与训练闭环、正确性与性能验收。
- §11–13：成本、分阶段任务、与既有主线的关系。
- §14–16：扩展边界、风险、执行交接。
- 附录：运行记录与模型清单、现有命令、固定版本证据索引。

---

## 0. 决策：有条件地探索，不直接立项完整三机制融合

**本项目具备值得验证的结合点：已经存在的 DFlash2、多层目标特征、Qwen4 原生 QSA 稀疏 KV 和索引、成熟的 verify/commit 框架。最有针对性的假设，是在不改变目标模型的前提下，为现有草稿补充局部窗口以外的可查询上下文；第二个假设，是用逐层预测特征注入改善连续候选的一致性。**

但目前没有证据证明这两个假设在你的量化底座、单卡延迟目标和真实任务上成立，更没有证据证明两者收益可相加。建议建立独立的 **HB 探索线**，保留当前 DFlash2，先诊断，再分别实验，最后才决定是否融合。

### 0.1 建议的投入顺序

1. **先做 HB-00：修正统计、固定基线、识别拒绝原因。** 第一笔投入控制在 1–3 人日、最多 6 GPU·h；不训练大模型，不改变现有主线默认行为。
2. **由证据选第一条支线。** 若主要是选择器问题，先校准；若长上下文远端信息缺失明显，先做稀疏 KV 支路 G；若早位较准而后缀连续性差，先做邻接注入 S。G 在结构上最贴合长上下文，但不是预先指定的必胜方案。
3. **单项通过才增加下一项。** G、S 都有独立净收益后，比较组合 GS 与两者中更好的那个。组合没有额外价值，就交付单项。
4. **先保持 B8、greedy、普通 Qwen4、同一数值配置。** B16、采样投机、CUDA Graph、Loop 是另外的实验变量。

### 0.2 成功的含义

成功不是“模型里同时出现三个名字”，而是：同一目标模型、同一工作负载下，正确完成任务所需时间下降，状态正确、显存可用、回退可靠，且维护成本值得。首次研究可接受的产出也包括明确的 `NO_BENEFIT`：例如远端 KV 无额外信息、额外读取抵消接受提升、或现有 selector 校准已解决主要问题。

### 0.3 本轮核查纠正的关键判断

| 容易误判的事项 | 本次核查结论 | 对方案的影响 |
|---|---|---|
| “再把草稿量化为 Q8 可腾空间” | Q8 已完成，台账有 PASS | 不能重复计入 Hybrid 收益 |
| “去掉草稿缓存能省几个 GB” | 当前草稿是 2048 窗口，F32 KV ring 按配置约 20.08 MiB | 保留它再加 G/S 主要增加显存 |
| “17.9 ms 是纯 verify 成本” | 当前可核实的是整轮 decode 摊销 | 不得另外加 propose/commit 造成双算 |
| “97.63 s 是 spec 请求 prefill” | 汇总脚本读取的是 `plain.prefill_ms` | 请求级收益必须重采 spec prefill |
| “H-S 已证明可带草稿用大 tmax” | 已测的是 200K、tmax128；1024/2048 最新仍排队 | 新增模块容量须在最终配置重测 |
| “DFly2 不用目标 hidden” | 官方方法也有最后层 hidden 注入和块内修正 | 本方案只借鉴部分机制，不能套其全部收益 |
| “DSpine 补上了原来完全没有的因果性” | 当前 DFlash2 已有因果卷积、块内因果 attention、前驱 selector | 需要证明增量，不能重复计算机制价值 |
| “Qwen4 已有采样投机、动态 k、Graph、prefix reuse” | 当前采样仍 plain；其余未在该路径完成验收 | 不能套用另一条 Inkling 路径的完成状态 |

证据：[实验台账 E1][E1]、[草稿实现 E3][E3]、[草稿参考 E4][E4]、[统计脚本 E10][E10]、[DFly2 原文 P2][P2]。

## 1. 评估快照与当前项目真实状态

### 1.1 固定版本及证据边界

| 项目 | 本次审计版本 |
|---|---|
| 引擎仓库 | `lkyprogramer/inkling-4090-engine`，`q4-m0` |
| 引擎 SHA | `94122c59c8fb731d1a8775d23449e38d694cf636` |
| 引擎提交时间 | 2026-12-08 18:51:47，上海时间 |
| 实验仓库 | `lkyprogramer/CodexGame`，`4090-report` |
| 台账 SHA | `ec733885f5e702651009e175a6e884a2ac739cf9` |
| 台账版本 / 时间 | Lab v3.0.257 / 2026-12-08 19:46:17，上海时间 |
| 本次操作范围 | 只读审计、资料核查、数学预算和方案编写 |
| 尚未验证 | 部署机器实时空闲资源、当前 checkpoint 文件哈希、新结构训练效果、真实新增 GPU 延迟 |

下文使用四种口径：**事实**是源码、配置或运行回执已支持；**推导**是由明确输入算出；**设计**是建议新增的实现；**待验证**是不能提前保证的结果。除特别注明外，HB 名称、接口、文件名、阈值和工期均为设计，不是当前仓库已有功能。

### 1.2 当前 DFlash2 已经做了什么

发布配置与仓库 fixture 一致描述了 5 层、hidden 2048、FFN 6144、Q heads 16 / KV heads 2 / head dim 128、B8（1 anchor + 7 drafts）、2048 局部窗口、kernel 2 的分组动态因果卷积、rank 256 的 top-16 候选 selector。当前 GPU 激活及草稿 KV 为 F32，矩阵可按 `ASTRAL_Q4_DRAFT=q8` 加载；selector 两张 codebook 等并不因此全部变成 Q8。[E3][E4][P4]

数据流是：已提交目标特征 → 拼接与 `fc` / `hidden_norm` → 每层上下文 K/V → 草稿局部 ring；anchor 与 mask 经过草稿网络，rows 1–7 进入共享的目标 LM head，最后 selector 按前驱候选选择路径。**本方案保留这些已验收能力，原始 baseline 应始终可单独运行。**

尤其要固定 tap 语义：发布配置 `[19,23,27,31,35]` 在 `NextAttnInput` 约定下只移位一次，实际抓取 visits `[20,24,28,32,36]` 的 attention 输入，位于相应 PLE/HC 处理之后。它不是“第 19 等层的最终 hidden”，也不是 QSA KV 所属层的编号；不能把已经移位的列表再送入移位逻辑。[E4][E5]

### 1.3 目标模型提供的可复用资产

目标配置为 40 层、30 个 GDN visit 与 10 个 QSA visit；QSA 的 head dim 256、KV heads 2、partial RoPE 64 维，索引 compress 4、budget 2048，即最多选 512 个完整块，再加当前未满块的尾部。F16 和 FP8+scale 两条 cache 路径存在；GDN 的递归状态不是可任意查询的历史 KV。[E6][E7][P5]

这意味着可以借用 **选定 QSA visit 的历史 K/V 和索引**，但不能把“共享 KV”理解为草稿能无成本读取目标全部状态。也不能将草稿 128 维/full RoPE 的 Q 直接喂给目标 256 维/partial RoPE 的 KV。

### 1.4 当前性能和任务状态

| 事项 | 已核实状态 | 解释 |
|---|---|---|
| DFlash2 Q8 | PASS | 当时草稿分配阶段由 824 降至 586 MiB，省 238 MiB；不是新收益 |
| H-S H3 | PASS | 完成已有 NLL/回归、needle、selftest 与 spec/plain 门；不等于真实生成任务质量已全面非劣 |
| 200K+tmax128+DFlash2 | H-S 结束余量 5300.5 MiB；R0 534.5 MiB | 是结束余量，不能替代峰值；H-S 约 5.176 GiB |
| H-S 更大 tmax + DFlash2 | 最新记录为排队 | 不能把 plain 或旧估算当容量结案 |
| Q4-18 增量 / prefix reuse | NOT_RUN | 长前缀多轮的重要独立候选 |
| Q4-16 总验收 | NOT_RUN | 普通 Qwen4 主线仍需收敛 |
| MTP Q4-13M | PASS，可选 | 旧对照的最佳深度 2 仍比 DFlash2 慢 36.4%；新权重待对照 |
| DMTP Q4-13D | DEFERRED | D0 未开工，并非完成实验后 NO_BENEFIT |
| Qwen4 动态 k | 未结案 | state-only 后旧模拟上界约 5%；旧 10–16% 不能沿用 |
| 温度大于零 | plain 主机采样 | 初版 Hybrid 不覆盖这些请求 |
| Looped-Qwen4 | 部分机制已有验证 | 能力评估与草稿适配仍需独立完成 |

本表依据最新执行记录覆盖历史计划文字；具体状态以 [07_tasks][E1] 为准。

## 2. 论文证据怎样用于本项目

### 2.1 三个机制的关系

| 来源 | 可以借鉴的部分 | 在本项目上不能直接成立的外推 |
|---|---|---|
| DFlash2 | 现成块并行草稿、局部卷积、前驱 selector | 原发布权重对当前量化目标及业务分布已经最优 |
| DSpine | 逐层读出 token 预测特征，并向相邻后继做门控注入 | 在已有卷积与 selector 上仍可获得论文同幅度收益 |
| DFly2 | 复用目标 KV 与前一已处理位置的稀疏索引 | 原版零独立 KV、高并发容量优势会在当前局部 ring 中重现 |

DSpine v2 的代表结果是 Qwen3-8B 上相对 DFlash 接受长度和服务吞吐改善；它不是当前 Qwen4、量化目标、B8、单张 4090 的测试。DFly2 的长上下文与高并发结果也来自其他目标和部署配置。**这些结果证明研究方向有先例，不构成本项目收益预测。**[P1][P2]

DFly2 官方模型还包含目标最后层 hidden 注入、逐槽修正等结构。这里的 G 仅表示“目标稀疏上下文旁路”，不是复现完整 DFly2；S 先表示“注入头”，也不默认加入完整 DSpine 的最终前驱重写与 transition cache。[P1][P3]

### 2.2 为什么仍有潜力

当前草稿每行只读约 2048 个位置的直接上下文特征。远端信息可能被目标隐藏态压缩传递，却不等于可以被草稿按当前预测需求重新查询。如果拒绝主要集中于远端符号、类型、数值、约束和跨文件依赖，G 有明确的补充信息假设。

S 的不同点在于尝试把“前一位置在预测哪个 token”与一般 hidden 信息分开，用统一预测空间和监督帮助更早传递。它有可能提高连续接受，而不是仅提高每个位置孤立的 top-1。但已有 DFlash2 已处理邻接关系，所以额外效果必须用对照确认。

### 2.3 负面证据与复现条件

社区 dymoo 的 Qwen4 DFly2 尝试记录了较低的接受长度，并在 2026-12-05 宣布转向 DFlash2。这值得降低预期，但样本只有 8 条、最长上下文约 6.8K，不能据此否定所有 KV 复用设计。其“缺失 75% 信息”的解释不是信息论结论。[P6]

训练也不能照博客抄配方：SpecForge 的 DSpine 曾修复 loss reduction、refinement CE/L1 归一和 alignment warmup。若复用，应固定已包含 PR #1038 修复的版本，并保存实际生效配置。审计到的 SpecForge SHA 为 `daeb05c5538010166febac668a4d0370effa4599`，不是建议直接升级现有运行环境。[P7][P8]

## 3. 收益模型：先算达到门槛需要什么

### 3.1 修复当前参照的统计口径

最新长上下文冒烟记录：

| 量化臂 | `spec_ms` | 实际返回 token | 轮数 | 除首 token 后的每轮产出 μ | 整轮摊销 C |
|---|---:|---:|---:|---:|---:|
| H-S | 5.195 ms/token | 256 | 74 | 255/74 = 3.44595 | 17.90169 ms |
| R0 | 4.734 ms/token | 259 | 68 | 258/68 = 3.79412 | 17.96135 ms |

命令都传 `--n256`，却因末轮超出而实际返回不同。计算来自脚本 `decode_ms / (len(tokens)-1)` 以及 STATUS；仓库该目录没有足以认证各阶段的原始 JSON。因此表中 C 是整轮摊销，不能称纯 verify。相同量化臂的新旧内核 token 相同，也不能解释成 H-S 与 R0 两臂 token 相同。[E10][E11][E12]

跨量化臂的产出不同，还混有目标生成轨迹变化。不能将差距直接称为“草稿量化校准可追回的收益”。正式 baseline 需要在同一个目标配置上重采多提示配对数据。

### 3.2 净收益公式

令 `N_returned_eff` 为真正交付的有效输出，`N_decode_eff` 为其中落在 decode 计时区间内的部分：排除 prefill 产生的首 token，也不计计算了但未交付的 overshoot。`R` 是轮数，`T_decode` 是不含初次 prefill 的解码墙钟：

\[
\mu=N_{decode,eff}/R,\quad C=T_{decode}/R,\quad t=C/\mu
\]

\[
S=\frac{t_0}{t_1}=\frac{\mu_1}{\mu_0}\frac{C_0}{C_1}
\]

`C1` 必须包含新增索引发布、读取、投影、注入、selector、验证与提交的全部实际开销。CUDA event 分段用于归因；各段相加不应被当成请求墙钟的替代品。§3.1 保留历史回执按实际返回数组计算的口径，包含其返回的 overshoot；正式 HB 门采用统一交付上限重新采样，不能混用两种分母。

以 H-S 的单次长文锚点作敏感性分析，若要吞吐 **+20%**：

| 每轮新增成本 ΔC | 所需 μ1 | 比原 μ0 增加 |
|---|---:|---:|
| 0 ms | 4.135 | 20.0% |
| 0.5 ms | 4.251 | 23.4% |
| 1 ms | 4.366 | 26.7% |
| 2 ms | 4.597 | 33.4% |
| 3 ms | 4.828 | 40.1% |

**这张表是门槛，不是预测。** 若新模块只使 μ 增加 10%，却使整轮成本增加 12%，结果仍会变慢。当前 B8 的理想每轮产出最多 8；假设全接受且成本不涨，可得约 2.32 倍的数学上限，该极端值不应用作商业承诺。

### 3.3 请求级收益由 prefill 和输出长度决定

\[
T_{request}=T_{prefill,spec}+N_{decode,eff}\,t_{decode}+T_{tool}+T_{queue}+T_{other}
\]

以下只是假设 `t0=5.195ms` 且 decode 吞吐提升 20% 的情景；prefill 不是冒烟中的实际 spec prefill：

| 假设 prefill | decode token（不含首 token） | 请求整体速度提高约 |
|---|---:|---:|
| 100 s | 256 | 0.22% |
| 100 s | 2048 | 1.63% |
| 100 s | 8192 | 5.24% |
| 0.1 s | 2048 | 19.78% |

因此，**长输出、已复用前缀、连续 Agent 续写更可能受益；冷 200K、短输出请求主要受 prefill 支配。** 当前 prefix reuse 尚未完成，不能把暖请求价值提前计为已可获得。初版只改善 greedy；若其可改善部分占基线总耗时的比例为 f、局部速度倍率为 Sg，则总体倍率为 `1/[1-f×(1-1/Sg)]`。这里是耗时占比，不能直接拿 greedy 请求条数比例去乘吞吐提升。

### 3.4 纯节省 GPU 时间的回本尺度

仍按上述长文速度，生成 100 万 token 的裸 decode 时间约 1.443 h。吞吐 +20% 对应时间减少 1/6，即每百万 token 节约约 **0.2405 h / 14.43 分钟**。若研究额外消耗 40 GPU·h，仅抵消这部分算力投入就需约 **1.66 亿适用 token**，尚未计人力、prefill、训练数据和维护。

这是情景推导，不能用来估计所有流量。对单用户自有 4090，立项价值更可能包括可控运行时、长上下文能力、后续复用资产和等待体验；若唯一目标只是降低短期电费，完整融合通常不是优先投入。

## 4. HB-00：先查清当前草稿到底错在哪里

### 4.1 先补齐真实数据，而不是先画新网络

在固定 H-S 或最终选定研究底座上，记录：提示与 token 指纹、请求类型、上下文长度、实际返回与提交数、overshoot、每轮 accepted draft 数、候选集与 selector 路径、propose/verify/commit/辅助操作时长、spec prefill、首 token 时间、显存峰值/结束余量。原始记录与汇总一起保留。

用现有 `qwen4-spec --sweep` 做固定 token 流诊断，再用真实闭环生成检查。两者不能互相替代：固定轨迹便于归因，闭环决定速度。当前 `dump_kept` 与附加 draft 互斥，因此同步训练导出需要新接口，不能靠组合两个命令选项假装已有。[E9][E13]

### 4.2 四组核心指标

| 指标 | 要回答的问题 | 使用限制 |
|---|---|---|
| 接受存活曲线 `P(A≥j)`，j=1…7 | 第一处失败集中在哪个位置？ | 先统一 accepted 是否包含 bonus 的定义 |
| 真前缀下目标 token 的 top-16 召回 | 候选集合里有没有正确 token？ | 必须说明使用的目标前缀，错前缀后的比较单列 |
| 正确候选在集合中但 selector 未选中 | 是否优先校准选择器？ | 路径与独立每行 top-1 不是同一问题 |
| 远端依赖、上下文长度与失败的关系 | G 是否可能提供缺失信息？ | 相关性只是线索，需同预算干预对照 |

另测 `k=0…7` 的真实成本/可截断收益。当前 DFlash2 固定起草 7 个 token；要研究“起草整块、少验几个”须显式新增控制，不能把 profile 支持若干 verify 行数解释成已有动态 k。

### 4.3 选择下一步的规则

- **候选召回高、路径选择差：**先做 selector/轻量校准，作为 Hybrid 必须战胜的低成本对照。
- **短上下文和长上下文都在后缀急剧掉落，远端依赖影响弱：**优先 S 小实验。
- **长上下文远端相关样本明显差，局部窗口信息干预显示缺失：**进入 G 可见性与检索实验。
- **吞吐主要受固定 launch 或 host 等待影响：**先估计这些成本能否低价消除；新模型可能只增加瓶颈。
- **正确性或容量 baseline 不稳：**记为 `BLOCKED`，先解决既有问题；不得用 Hybrid 掩盖目标误差。

**不设“索引重合超过 80% 就可立项”的伪硬门。** 集合重合、索引得分质量覆盖、attention 质量覆盖、可用信息和最终接受率是不同指标。G 至少需要“当前索引比随机/近窗对照更有用”及“微型训练能转化为有效候选”的证据，才值得扩大。

## 5. 拟议结构：一个现有骨干，两个可独立关闭的增量

### 5.1 结构总览

```mermaid
flowchart TD
    T["已提交 Qwen4 状态"] --> F["原有五路特征与局部 ring"]
    T --> V["选定 QSA 的只读 KV 与已提交索引"]
    F --> D["原 DFlash2 五层骨干"]
    V --> G["G：稀疏上下文支路"]
    G --> D
    D --> S["S：可选逐层预测注入"]
    S --> C["原 top-16 selector"]
    C --> Q["目标验证与事务提交"]
    Q --> T
```

图中 S 实际插在每个草稿层的输出处，G 可插在选定一至两层；图示不表示再串行运行一套完整草稿模型。所有未来目标信息仍只能用于监督或验证，不能进入 proposal 的输入。

**实现必须先定义逻辑层输出。** 当前 `draft.rs` 的 MLP 残差相加被延迟，层末真实 hidden 是 `res+cbuf`，到下一层入口或最后 norm 才物化。G/S 应读取这个逻辑和；不能漏掉 cbuf，也不能提前相加后被原路径再加一次。同层统一顺序为“原层逻辑输出 → G（若有）→ S（若有）→ 下一层”，参考端与 Rust 完全一致；关闭新增路径时保留原运算顺序。[E3]

### 5.2 G：读取已提交 QSA 上下文

**初始配置建议，须在实验合同中冻结：**只选一个目标 QSA visit 35，在草稿 `layer=3`（均为零起始）的层输出之后插入支路；Q heads 4、KV heads 2、head dim 256；先复用完整 512 块集合及合法尾部。此选择是控制搜索空间的工程起点，不是已找到最佳层。若诊断显示另一层更有用，可在正式效果试验前改定并记录依据。

对预测 token `P+i` 的草稿 slot i（i=1…7），本方案初始采用与目标 next-token query 对齐的 `query_pos=P+i-1`；anchor slot 0 不加 G。草稿原局部 attention 仍使用其原位置 `P+i`。这两个坐标与来源索引位置 `P-1` 必须分别命名，不能混为一个 pos。对 hidden `h_i`：

\[
q_i=\operatorname{RoPE}_{target}(\operatorname{QNorm}(W_Qh_i),P+i-1)
\]

\[
z_i=\operatorname{Attn}(q_i,K^{(l)}_{I(P-1)},V^{(l)}_{I(P-1)};\ visible\_end=P)
\]

\[
h'_i=h_i+W_O\bigl(g_i\odot z_i\bigr)
\]

这里 `P` 是已提交 token 数，目标 K 已经过自己的 norm/RoPE，读取时不能再次旋转；query 使用目标兼容的 partial RoPE 和缩放。`query_pos_offset=-1` 写入 manifest，并与 offset=0 做小型位置约定对照后冻结；两者都必须保持同一个 visible end，位置消融不能变相放开未来 KV。新 `W_Q/W_O` 与门控需要训练，不能因为 hidden 都为 2048 就直接复制全部目标投影。

工程选择如下：

- 原局部 attention 与 G 分别计算 softmax，之后做残差融合。不要将两个未对齐的 KV 空间直接拼接后共用一个 softmax。
- 一个 G 模块的 Q/O 主矩阵共约 `2×2048×(4×256)=4,194,304` 参数，BF16 约 8 MiB；两个约 16 MiB，未计 norm/gate/workspace。
- 先只增加一个模块；仅当分层诊断和实测表明有收益，再考虑第二个，例如目标 visit 19 与较早草稿层配对。不同目标层各有自己的映射，不直接混合原始 KV。
- 初始化可以令 `W_O=0`、Q/门控为正常非零初始化，令模型从原 baseline 起步。不要把相乘的 gate 和输出矩阵同时全部置零，导致梯度路径一起消失。
- `G=off` 要走显式旁路，确保完全复现原路径；不能指望 `0×异常值` 实现安全回退。
- 第一版不运行新全上下文 indexer。若最终需要昂贵重评分，须重新计算这条路线是否还值得。

**价值假设：**远端 KV 中存在现有局部草稿未有效保留的信息；少量参数可学会查询；使用旧索引仍足以找到它；新增开销低于减少验证轮数带来的收益。四个条件缺一不可。

### 5.3 S：逐层预测特征的邻接注入

第一版保留原卷积和 selector，只实现 DSpine 的注入头与方向监督，不加入最终 last-write refinement 或新候选选择器。当前 attention/卷积已是因果，直接保持其语义。[E4][E8]

为每层设置 readout `R_l: h→r`、write `W_l: a→h`，跨层共享 message 与两路 gate。先从 `r=128,a=64` 开始；前一位置传递归一化预测特征，位置 1 的前驱用已知 anchor 的 code，anchor 本身不被改写。**同一层所有读出来自更新前的 hidden**，不能在原地左到右更新中无意增加序列依赖。

若保持官方注入头的完整矩阵结构，参数量为：

\[
P_{inj}=Lh(r+a)+3ar+a
\]

| 配置 | 新可训练参数 | BF16 参数约 | 固定 code 表另占 |
|---|---:|---:|---:|
| L5 / h2048 / r128 / a64 | 1,990,720 | 3.80 MiB | 60.625 MiB |
| L5 / h2048 / r256 / a128 | 4,030,592 | 7.69 MiB | 121.25 MiB |

固定 code 表按目标 LM head 行归一、中心化 PCA 白化、再次行归一构造；readout 用相应 PCA 方向初始化。其最小前向合同为 `z=√r·normalize(R_l u)`，`g=sigmoid(G_q z_t+G_p z_prev+b)`，`u'=u+RMS(u)·W_l(g⊙A z_prev)`；位置 1 的 `z_prev=√r·C_anchor`。归一化 epsilon、缩放、dtype 与原始层输出位置都写入 manifest。

每层 write `W_l=0`，predecessor gate 与 bias 按所引用实现置零；readout、message 与 receiver gate 保持正常非零初始化。这样初始增量为零，write 和方向监督仍有可启动梯度。保存 C、readouts、构造参数、矩阵哈希、词表顺序和初始化完成标记；不能加载半套 transfer state。上表只计算注入头，不包括骨干、原 selector、训练激活及 G。[P8][P10]

首轮训练采用 **predicted-predecessor only**：未来 token code 仅用于监督，不作为同位置输入。若后续研究真实前驱替换，单独记录替换概率和调度，验证它只写入下一位置，并确认所有下游跨 slot 操作仍因果；还要在不替换的推理条件下测曝光偏差。

**停止理由：**S 的效果被简单 hidden 邻接混合或原 selector 校准解释；增加参数不提高连续接受；后缀改进不足以抵消额外 launch。此时不再以“论文有效”为理由扩大训练。

### 5.4 必须保留的实验臂

| 实验臂 | 用途 |
|---|---|
| A0：当前发布 DFlash2 | 真实可回退基线 |
| A1：同数据预算的 DFlash2 轻量校准 | 区分数据/量化适配收益与新结构收益 |
| G：A1 + 稀疏上下文支路 | 检验远端 KV 的增量 |
| S：A1 + 邻接预测注入 | 检验注入的增量 |
| GS：A1 + G + S | 只有单项成立后，检验组合相对最佳单项的增量 |

A1 的训练范围须冻结，例如只解冻已明确的 selector/末层小范围或低秩参数；参数量与预算要如实报告，不伪称所有结构完全等参。另给 G 加近窗、随机远端、错配层索引等同预算负控，给 S 加等参数普通 hidden 注入对照。筛选阶段可少跑种子，正式结论至少复现入选结构，避免用单个幸运 checkpoint 决策。

如果 G/S 从 A1 热启动后又训练一轮，必须让 A1 也获得同样新增数据/update，形成 **A1-cont**，或统一全部实验臂累计 `N_seen`。下文的结构收益对照 A1 包含这一继续训练控制；不能把额外训练本身的收益记给新模块。

## 6. 最关键的工程合同：只读已提交 KV

### 6.1 为什么现有接口不够

当前 `kept/nkept/scores` 是各 QSA visit 共用的 scratch。不同 visit 会覆盖，scores 在同一 launch 内还会被不同 query group 覆盖。launch 结束后读这块内存，不能得到任意所需层与任意行的原始选择。[E6][E7]

现有 sparse kernel 又用 `pos+row` 同时表示 query 位置与 KV 可见终点，并自动加入尾部。草稿局部位置是 `P+i`，G 的设计 query 位置为 `P+i-1`，而目标只提交到 `[0,P)`；直接将任一种未来 query 位置当可见终点，都可能读到未提交位置，甚至上轮被拒绝草稿的残留 KV。这个问题优先级高于性能优化。[E8]

### 6.2 新只读视图的字段

下列是设计接口，不是可直接编译的现有 API：

```rust
struct CommittedQsaView<'session> {
    request_epoch: u64,
    plan_fingerprint: Hash,
    cache_generation: u64,
    owner: QsaOwner,          // weight_layer + visit + state_slot
    committed_end: u64,       // exclusive；合法位置 [0, end)
    source_query_pos: u64,    // 非空时必须为 end - 1
    kv_format: KvFormat,      // F16 或 FP8 E4M3 + K/V scales
    geometry: QsaGeometry,    // heads / dim / rotary / theta / layout
    kv: ReadOnlyDeviceSlices<'session>,
    selected_blocks: ReadOnlyDeviceSlice<'session>,
    selected_count: u32,
}
```

视图只能在没有打开 speculative transaction、且目标 cache 不被修改的 propose 区间借用。Rust 生命周期与设备 stream/event 一起保证使用期；不能靠返回裸指针后约定调用者“应该不会 reset”。第一版保持单 stream 与现有串行 session，不引入并发读写。

### 6.3 staging 与 publication

每个入选 QSA visit 各自维护两组数据：

- `stage`：本次 verify 各行的 kept/count，带 launch_id、start、rows；如果要保存 score，必须在对应 score group 被覆盖前采集。
- `published`：最后已提交行的 kept/count、source_query_pos、committed_end、request_epoch、plan 指纹。

两层、B8、512 个 U32 block ID 的 verify staging 只需约 32 KiB，加 count 64 B；可选 F32 score 再约 32 KiB。空间小，但发布时机错误会直接破坏因果性。

prefill 的 tmax 可远大于 B8，**不能把其全部行写进 B8 staging**。普通 plain/prefill 在每个选定 visit 内、scratch 被覆盖之前，只保存该 launch 的最后一行到独立 pending publication；verify 才保存全部 B 行。两种模式均等待整个成功路径完成后发布。

**已知 token 不等于已提交 token。** 定义 P 为当前 committed 数；anchor 位于 P，虽然已经生成，但 target 尚未消费。对 B8：

| 步骤 | 消费 / 产生 | 允许发布什么 |
|---|---|---|
| Propose | 输入 anchor，产生 d1…d7 | 只读旧 publication，KV 可见上界 P |
| Verify | target 暂算 `[anchor,d1,…,d7]`，写 P…P+7 | 只写 stage，不替换 published |
| 接受 a 个草稿 | a∈[0,7] | 提交 n=a+1 行 |
| Commit 成功 | committed 变 P'=P+a+1 | 发布 stage 的 **row a**，source=P'−1 |
| Bonus | verify row a 选出下一 token | 位于 P'，是下一轮 anchor，尚无其已提交 KV |

当前默认 state-only commit 只重建 GDN/PLE 的相应状态，不重跑 QSA 索引。因而不能指望 commit 后“最后一块 scratch 恰好就是正确索引”。Replay 分支如重跑，则选 replay 的最后已提交行，按 launch_id 防止误用原 verify stage。[E6]

发布操作必须在现有 commit、位置校验和 `feed_draft` 等整个成功路径完成后对外生效；中途失败沿用 poisoned/reset 规则，不把半完成视图暴露给下一轮。

```text
selected QSA visit 完成 idx_select：
    在 scratch 复用前复制所需行到本 visit 的 stage

prefill / plain 成功：
    发布最后成功 chunk 的最后一行
    source_query_pos = committed_end - 1

verify：
    published 保持原值
    stage 记录每个候选行

commit(a) 全路径成功：
    StateOnly / 全接受：采用原 verify 的 row a
    Replay 且部分接受：采用 replay 的末行
    同时更新 end、source、epoch、generation

rollback：
    丢弃 stage，维持旧 publication

reset / 不可恢复取消：
    epoch 增加，全部 publication 与借用失效
```

### 6.4 新 cross reader 的硬约束

1. **query position 与 visible end 分离。** 所有草稿行的目标 KV 可见上界固定为 P；只有 query RoPE 位置变化。
2. **完整块与尾部分开。** 完整块 ID 必须小于 `floor(P/4)`；尾部是 `[floor(P/4)*4,P)`。块 ID 合法还不够，必须按 token 边界处理部分块。
3. **真正无数据才返回零。** 按“完整块展开后的 token 与合法 tail 的并集”判空。P=1/2/3 时可能 kept_count=0，但 tail 非空，仍必须读取；P=0 或并集为空才输出零，避免空 softmax 的 NaN。
4. **FP8 scale 与 layout 一并验证。** 不允许把 byte pointer 当 F16，或漏乘 scale。
5. **不写目标 cache/index/state。** 单项打开前后 checksum 或针对性探针确认只读；目标原 512 块选择完全不变。
6. **不误认为 kept 的头部是最高分。** 当前 kept 按 block ID 升序排列。要把预算从 512 块减为 128 块，必须另做显式排名/选择；不能切前 128 项。

最小数值 oracle 可先按 manifest 的 `query_pos=P+i+offset` 旋转，再逐行以固定可见终点调用受控参考读取。这会产生多次 launch，只用于验证。正式性能版本采用独立可见边界的 fused sparse cross reader，或先 gather 合法集合再做紧凑 attention。

### 6.5 必须能触发失败的测试

| 测试族 | 至少覆盖 | 故意破坏时应失败 |
|---|---|---|
| 事务 | a=0…7、全接受、部分接受、rollback、Replay/StateOnly | 发布 row7 替代 rowa |
| 尾块 | P=0/1/2/3/4、P mod 4 全部情况、末 chunk 1 行 | 将 bonus 或未提交尾行计入可见范围 |
| 脏 KV | 被拒绝行填入极大值/不同已知模式 | 若错误读取，输出必须被检测改变 |
| 身份 | 两个 QSA 层交换、旧 request epoch、旧 plan | 旧视图继续被接受 |
| 生命周期 | reset、取消、poison、capacity 边缘 | 复用失效指针或错误 count |
| 数值 | F16、FP8 scales、CPU 高精参考、GPU 对拍 | 错 head grouping / RoPE / scale |
| 无效输入 | 重复/负数/越界 block、空集合 | 静默越界或 NaN |
| 因果 | 改写未来标签、未提交 token、未来索引 | 当前 proposal 不应变化 |

这些测试验证的是新跨模块契约，不能用“原 selftest 通过”代替。既有 288/288 是可复用基线，不是新模块已通过。

## 7. 具体落到哪些文件

所有现有路径相对引擎仓库根；新文件名是建议。

| 文件 / 模块 | 当前职责 | 拟议修改与交付 |
|---|---|---|
| `crates/model/src/qwen4/plan.rs` | visit、state_slot、tap 映射 | 独立 Hybrid 绑定描述；不改变原 tap 移位与 trunk 拓扑 |
| `crates/model/src/qwen4/session.rs` | cache、scratch、verify/commit | staging/publication、只读视图、epoch、成功路径发布、reset/poison 失效 |
| `crates/model/src/qwen4/qsa_view.rs`（新） | 无 | 把可见性合同与校验从大 session 文件拆出，便于独立测试 |
| `crates/kernels/src/qwen4.rs` | CUDA wrapper / shape 参数 | 新 cross reader wrapper，显式 query positions / visible end / dtype |
| `crates/kernels-src/cu/qwen4.cu` | QSA 与草稿 kernels | F16/FP8 合法集合读取、必要 gather、少头 attention；原 target kernels 保持原行为 |
| `crates/model/src/qwen4/draft.rs` | Q8/BF16 草稿前向与 ring | G/S 可选模块、静态 workspace、关闭旁路、资源报告 |
| `crates/model/src/qwen4/draft_ref.rs` | CPU 草稿语义 oracle | 独立 G/S 参考、causal/shift/zero-init 负控；沿用原 fixtures |
| `crates/model/src/qwen4/hybrid.rs`（新） | 无 | manifest 校验、adapter tensor schema、结构开关与加载 |
| `crates/model/src/qwen4/memory.rs` | 内存计划 | G/S 参数、code 表、staging/workspace 的独立预算，不重复计共享 KV |
| `crates/cli/src/main.rs` | inspect/spec/sweep/prof 等 | 有界 capture、原始 per-round receipt、结构标识；新选项先文档化再实现 |
| `crates/testing/src/selftest.rs` | GPU 回归 | 新读边界与跨 dtype oracle，用真实会失败的污染负控 |
| `crates/api/src/qwen4engine.rs` | serving 请求生命周期 | 最后接入配置、取消/回退、capacity 收尾；保持 plain sampled 的现状直到另项通过 |

实验仓库建议新建 `tools/q4/hybrid/` 下的 contract、export schema、trainer、evaluator、checkpointer 和 receipt 汇总；不要给现有 `Q4-13D/D0` 或其他任务换含义。原库与新库改动各自保存 commit 与产物对应关系。

**实现顺序：**CPU 合同与参考 → 只记录不影响 proposal 的 shadow capture → GPU 只读对拍 → 零初始化 adapter 加载 → 离线小训 → Rust 对拍 → 效果试验 → serving。shadow 模式只能说明采集没有改变行为，不能当作性能收益验证。

## 8. 数据闭环：按实际单卡和 SSD 设计

### 8.1 哪些资产已有，哪些必须新建

已有的 CPU F64 草稿 oracle、真实权重 tap 对照、`--sweep` 的候选/logit/score、分层 attention 输入导出、SpecForge tiny 夹具、事务负控、run receipt 可以复用。但它们没有构成一个已验收的 Qwen4 Hybrid 训练系统；旧 F32 导出有些在 PASS 后已经删除，仅留哈希，不能作为现成数据集预算。[E1][E4][E13]

需要新增：同步 capture hook、严格时间坐标、数据编码与读取器、离线训练器、checkpoint 转换、Rust 数值对拍和训练/评估数据分离。捕获工具应从实际 H-S 推理路径导出，避免无意把另一引擎的 BF16 教师当作同一目标。

### 8.2 三层数据组织

**Sequence 层**保存一次：token IDs、提示/输出边界、目标与 tokenizer 身份、必要的选定层 KV、唯一 tap 行、文件偏移和校验和。长前缀不随 anchor 重复复制。

**Anchor 层**仅保存：sequence ID、anchor 绝对位置 P、已知 anchor ID、`committed_end=P`、`source_query_pos=P-1`、选定 visit 的 block IDs/count、局部上下文行引用、监督位置范围、候选诊断和权重。完整 KV 文件即使包含后续行，读取器也必须强制 `<P`。

**Run 层**保存：引擎/数据/adapter SHA、量化配置、tap 约定、采集方式、种子、实际样本数、耗时、内存、失败/剔除原因。不能只留 loss 曲线图片或最终平均接受率。

**在线采集也必须遵守 commit。** verify 的全部行先暂存，`commit(a)` 只将前 `a+1` 行登记为 canonical 序列的 KV/taps。拒绝 suffix 丢弃，或单独标为 counterfactual 数据；不能成为后续 anchor 的正常历史。第一处拒绝之后的 verifier logits 已基于错误草稿前缀，不是真实续写前缀上的教师标签。首版优先对 canonical token 流再做 teacher-forced replay；若保留错误前缀训练，须单独记录条件前缀、loss 类型与有效范围。

### 8.3 因果输入与监督严格分开

对 anchor P：

- 输入允许读取目标已经处理的 `[0,P)`、其最后一行索引，以及已知 anchor token。
- 草稿 slot i 的标签可以是目标真实续写 token；它只进入 loss。
- 不允许把目标未来行 hidden、未来索引或 bonus 的尚未消费 KV 当输入。
- “使用未来真实 query 的索引”只能作为离线 oracle 诊断，并在结果中明确标为不可部署上界；不能混入 G 训练主实验。
- 若采集方式是 teacher-forced replay，要记录其轨迹来源。它可以高效导出真实 token 前缀特征，但不能自动代表模型自主生成时的错误分布。

导出器与训练 reader 各做一次未来污染测试：将 P 之后的 token、KV、标签分别改写；在固定合法输入时，当前 proposal 应不变，只有相应监督 loss 可以变化。

### 8.4 样本量不能只有一个“tokens”数字

| 计数 | 明确定义 | 决定什么 |
|---|---|---|
| `N_generated` | 新自回归生成的目标续写 token | rollout 时间 |
| `N_source_unique` | 去重后涉及的真实序列位置，包含长前缀 | 数据覆盖，防止遗漏前缀成本 |
| `N_tap_rows` | 实际保存的唯一 tap / fused-feature 行 | 特征存储 |
| `N_kv_rows` | 各目标层实际保存的 KV 行 | KV 存储，按层列出 |
| `N_anchor` | 可训练/评估的 anchor 数 | 样本批次与接受诊断 |
| `N_seen` | 所有 epoch、重采样与重复窗口累计处理量 | 训练算量 |

**首个 100K pilot 指约 10 万唯一源位置的短/中上下文小集，不是 10 万个各含 200K 前缀的 anchor。** 后续增加 200K 样本时，必须单独增加 `N_source_unique` 与 KV 预算，不能仍把它叫同一份 100K 数据。

### 8.5 数据配比和切分

不要凭“开发者用户”就给代码数据预设真实占比。HB-00 先统计实际会使用的请求：短问答、Java/仓库修改、跨文件定位、结构化输出、工具调用、长文约束、思考/非思考；按任务、上下文、输出长度和 temperature 建立基线表。

如果暂无可信流量，先用显式标为人工设定的均衡实验集，分别报告各类，不产生伪装为业务权重的总分。训练、验证和最终测试按 conversation / repository / document family 分组隔离，同一长前缀切出的多个 anchor 不能跨训练与测试，也不能当作统计上独立的多个请求。

建议分三档扩展：

1. **语义与梯度 pilot：**100K 唯一源位置，先能完成导出→训练→Rust 对拍；验证集独立。
2. **长上下文定向 pilot：**少量 32K/128K/200K 独立文档或代码前缀；只在有代表性的端点/续写区间采 anchor。每个长序列的目标 KV 保存一次，局部 tap 只保存需要的窗口。
3. **扩大训练：**只有小训增益跨独立样本可重复，才扩展到约 0.5–1M 乃至更多唯一位置。每次扩量写明是在增加覆盖、长度、anchor，还是仅重复 epoch。

### 8.6 存储预算

以下是逻辑 payload 的结构算术，GiB 按 2³⁰ B，实际文件还有 metadata、对齐和临时副本：

| 编码 / 内容 | 每 token 字节 | 每 100 万行约 |
|---|---:|---:|
| 原五路 tap，F32 | 40,960 | 38.15 GiB |
| 新五路 tap，BF16 | 20,480 | 19.07 GiB |
| 冻结融合后的 2048 维特征，F32 | 8,192 | 7.63 GiB |
| 冻结融合后的 2048 维特征，BF16 | 4,096 | 3.81 GiB |
| 两个 QSA visit 的 FP8 K/V + scales | 2,080 | 1.94 GiB |
| 两个 QSA visit 的 F16 K/V | 4,096 | 3.81 GiB |
| 完整词表 logits，BF16 | 496,640 | 462.53 GiB |

第一版 100K 的原 F32 tap 约 3.81 GiB，可以作为严格对拍起点。若训练确定冻结 `fc/hidden_norm`，优先考虑捕获其实际 F32 输出，减少五倍特征存储；若再转 BF16，须另验转换误差，不能宣称逐位不变。

禁止为每个 anchor 重复保存 2048 行 × 两层的 FP8 KV：这约为每 anchor 4.06 MiB，100 万 anchor 仅此项就约 3.87 TiB。保存唯一序列行与索引引用才适合当前 SSD。

也不默认保存完整词表概率。可保留目标 token、必要的 top-k 及残余质量，或在训练时分块计算 head。top-k 截断 KL 是近似目标，要说明归一化、遗漏质量与偏差；不得称其等价完整 KL。

建议 pilot 临时配额 **20–40 GiB**，单 shard 约 **1–4 GiB**，只保留必要 checkpoint 与确定性的审计样本。该配额须先核实际可用空间；不是声称机器已有足够余量。多 epoch 训练所需 shard 不能在读完一遍后随意删除，清理策略须与复现合同一致。

## 9. 训练方案：先证明最小适配能工作

### 9.1 教师身份

teacher 必须是本次效果试验的实际量化目标，例如冻结的 H-S + dense Q8 + FP8 QSA KV + 当前 PLE/数值路径。每份样本写入 target、quant、引擎、tokenizer、tap、prefill 切分指纹。用 R0、官方 BF16 或另一框架教师的数据可以作为单独对照，不能悄悄混合后声称是同目标校准。

H-S 是否成为服务默认底座，仍需它自己的任务级质量资格。Hybrid 只能证明相对该底座的输出/速度，不会修复目标量化本身的潜在质量损失。

### 9.2 单卡采取分离的采集与训练阶段

先在现有 Rust 引擎上运行冻结目标、导出有限 shard；结束并释放目标；再运行只包含所需 draft、embedding/head 和 adapter 的训练进程。**不假设完整目标与反向训练器可同时驻留 24GB。** 分离会有加载与写盘成本，必须计入预算。

训练无需把完整 35B 目标 BF16 权重装入 64GB 主机内存。只导出必要的 head/embedding 与小模型部分；按实际量化 loader 解码必要矩阵，保存数值来源。使用 mmap/有界预取，pilot 只让少量 shard 驻留，监控总 RSS、pinned memory 与换页，不把磁盘 mmap 等同于零内存。

### 9.3 先闭合三个对拍

1. **未训练对拍：**原发布 draft 在 Python/参考实现与 Rust 中使用相同输入，对 hidden、候选、selector 路径和接受结果进行比较；浮点容差与最终离散行为分别报告。
2. **零增量对拍：**新增模块处于恒等初始化，关闭路径逐位复现；开启零输出路径满足预定数值门，目标状态与输出保持正确。
3. **训练后对拍：**导出的 adapter 重新载入 Rust，比较参考端每层增量、候选及闭环接受。只有训练框架 loss 下降而 Rust 无增益，不算训练成功。

当前推理使用 Q8 矩阵。训练冻结骨干可以使用按部署 Q8 规则解量化的常量，但其 GEMM 累加路径仍可能与 Rust 不同，因此必须做候选/接受对拍。若解冻部分原权重、合并 LoRA 再重做 Q8，量化回写会带来额外误差，部署产物需重新独立评估。

### 9.4 分层训练范围

| 层级 | 训练内容 | 升级条件 |
|---|---|---|
| T0 | 仅校准/小型诊断头 | 先判断现有特征是否已含所需信息 |
| T1-G | 只训 G 的 Q/O、norm/gate；原草稿冻结 | 证明合法远端 KV 可转化为净收益 |
| T1-S | 只训注入头；固定 code 表与原草稿 | 证明预测空间注入有独立价值 |
| T2 | 有选择地解冻末层或少量低秩参数 | T1 有信号但被适配能力限制，且还有预算 |
| T3 | 大范围重训草稿 | 不属于初始方案；需新收益与资源论证 |

冻结参数不等于无需反向：G/S 插在内部，梯度仍要通过后续冻结层到达新增参数。不能把整个骨干包进 `no_grad()`。只有纯目标特征计算和不参与梯度的上下文投影可安全缓存/关闭梯度。

### 9.5 训练目标和调度

G 的初版可沿用 DFlash2 的词预测/selector 目标；S 另外加入逐层预测特征与目标 token code 的方向对齐。示意目标：

\[
\mathcal L=\mathcal L_{token}+\lambda_{sel}\mathcal L_{selector}+\lambda_{align}\mathcal L_{direction}
\]

其中各项的分母必须明确：有效监督位置数、序列数、层数、是否按后缀位置加权；不能重复乘 batch、anchor 或 epoch。没有启用相应结构的实验臂不凭空增加该 loss。若使用教师概率，要明确是完整蒸馏、top-k 加尾桶近似，还是仅目标 token CE。

建议第一次梯度 probe 仅执行 100–500 个 update 或触及预算即停：验证梯度非零、loss 不被 mask 算成虚假改善、source/label 不泄漏、训练后 Rust 能加载。microbatch 从 1 个 anchor 起，按实测显存逐步增加；用梯度累积达到目标有效批量。学习率、loss 权重、替换策略和训练上限在 probe 后一次冻结，筛选不超过预定的少数配置。

首轮以小参数训练为假设，**不能承诺 100K 数据足以收敛，更不能承诺复现论文收益。** 原论文训练整个 drafter，训练规模和任务都不同。pilot 的价值是低成本发现“根本学不到、加载不一致、训练成本不可承受”等问题。

### 9.6 训练报告必须同时给出

- 有效训练/验证序列、唯一位置、anchor、累计 seen 数与重复比例。
- 优化器 update 数、真实 step time、吞吐、显存峰值、主机峰值和写盘量。
- 各 loss 的有效分母、梯度范数、恒等支路是否离开零点。
- held-out 的候选召回、存活曲线、有效 token/轮，以及 Rust 的净速度。
- 每个 checkpoint 的配置与 SHA，最佳选择仅依据验证集，最终测试只做预先约定的确认。

## 10. 验收：正确性、收益和成本同时成立

### 10.1 先冻结可比较的目标身份

基线和候选统一：引擎基础 commit、目标与 tokenizer、H-S/R0、KV dtype、草稿量化、tmax/capacity、P1 设置、prefill 切分、greedy 规则、stop/eos 和请求模板。Hybrid 的收益不能包含同时换 tmax、prefix reuse、内核量化或目标权重带来的改善。

B8 首版保持现有 target verify 语义；如果主线期间落地了 Graph、prefix reuse 或新内核，正式效果确认必须重新建立当时的 baseline。旧 baseline 的盈利不代表相对新 baseline 仍盈利。

### 10.2 硬正确性门

1. 同目标配置下，greedy 输出 token 与 plain 参照一致，首 token、bonus、停止、EOS、工具边界与截断一致。
2. 新 publication/visibility 测试和故意破坏的负控全部有效；未提交 KV 不影响 proposal。
3. target cache/state/索引不因 sidecar 被修改；状态 reset、rollback、poison 不泄漏到下一请求。
4. adapter 格式、层绑定、词表、code 表和权重身份不匹配时，在生成前明确拒绝。
5. 新路径关闭时，原行为与原性能可恢复；不能只提供重训另一个 checkpoint 的“回退”。

对同一目标的严格 verifier 输出相等，证明的是草稿不改变该目标的推理结果；它不是相对 BF16 目标质量无损的声明。P1 数值路径以及未来 B16 的条件另见 §14。

### 10.3 性能测量矩阵

| 维度 | 诊断阶段 | 正式确认 |
|---|---|---|
| 长度 | 少数代表性短/长点 | 至少覆盖短、32K、64K、128K、200K 中所有预定部署桶 |
| 任务 | 可解释错误的样本 | 独立任务族、独立文档/仓库、真实输出长度分布 |
| 重复 | 少量配对，用于估计噪声 | 每关键桶建议至少 12 个独立提示，每提示 3–5 次配对 |
| 顺序 | A/B 交替 | 交替或随机成对顺序，同窗口、热身一致 |
| 输出长度 | 足够观察多轮 | 区分短回复、2K/8K 等长输出，统一 EOS/截断规则 |
| 基线 | A0、必要的 A1 | A0/A1 与入选模块，GS 对较优单项 |
| profiler | 用于阶段归因 | 最终速度不用 profiler，采集开销单独测 |

样本建议不是必须盲跑的固定大矩阵。先冻结主要部署桶与统计方法，按剩余不确定性增加必要样本；不能为了节约时间省掉关键硬门，也不能用同提示重复 100 次冒充 100 个独立任务。

采用按提示分组的 paired bootstrap 给出 95% 区间；比例指标可报告几何均值，但总体业务收益优先按冻结工作负载的总有效 token / 总时间计算。短、长各桶分开，避免平均数掩盖退化。p95 在样本不足时只作描述，不伪称已验证尾延迟 SLA。

### 10.4 token 与时间的统一口径

明确区分：请求期望 token、实际返回 token、首 token、accepted drafts、bonus、实际 committed token、被计算但丢弃的行、末轮 overshoot。架构诊断的接受长度与真实输出吞吐同时报告，不用 `--n` 代替实际分母。

最终请求按统一的返回上限/停止规则计时；额外计算的 overshoot 计入成本，不能算作未交付的有效产出。若先修复现有尾块收尾问题，修复同时进入 baseline 和候选，避免把接口修复伪装成模型加速。

时延至少包括：真实 spec prefill、TTFT、decode TPOT、整请求 p50/p95、首轮草稿、一般轮次、采集成本。内存至少包括峰值、结束余量、allocator 计划与实测差。最终速度测试关闭训练导出，正确性诊断记录另跑。

### 10.5 建议冻结的继续 / 停止门

下列是本方案的工程建议，**不是对现有 Lab 门限的擅自修改**。运行前写入 HB contract，结果出来后不倒改门限。

| 决策 | 建议门 |
|---|---|
| 单模块进入下一阶段 | 相对同训练预算的 A1 / A1-cont，目标部署负载 decode 吞吐点估计 ≥+10%，95% 下界 ≥+5%；同时报告相对 A0 的总收益；硬门全过 |
| GS 值得保留 | 相对较优单模块再提高 ≥5%，95% 下界 >0；否则交付单项 |
| 完整融合值得产品化 | 相对当时最佳可部署 DFlash2（含已成立的校准），目标暖请求 decode 点估计争取 ≥+20%、下界 ≥+10%；并满足请求级收益要求 |
| 全局启用 | 关键部署桶无明确明显退化，综合请求收益成立 |
| 条件启用 | 收益仅在某长度/任务域成立，则只在预先可识别条件下启用，计入路由成本 |
| 停止某模块 | 两次基于 profile 的有针对性修复后，仍未过门或预算耗尽 |

“请求级收益要求”应按部署目的冻结：例如暖续写实际请求延迟下降至少 10%；若主要是冷 200K 短回复，§3 已表明该目标可能不现实，此时应停止复杂融合的产品化，而不是换成只报 AL。

工程上很小的 selector 校准若只有 3–5% 稳定收益，可以按其低维护成本另行评估；上述复杂模块门限不应反过来否定所有小改进。

## 11. 资源和成本：推理可容纳不代表训练免费

### 11.1 推理显存账

现有 release 配置下，草稿 ring 长度为 `max(window+block,tmax)`。在 `tmax≤2056` 时：

\[
M_{draftKV}=2\times5\times2056\times2\times128\times4
=20.078125\ MiB
\]

按源码真实矩阵布局推导，Q8 草稿权重约 519.69 MiB，其中两张未量化 selector codebook 共 242.5 MiB；这不含全部激活、logits、tap 拼接、映射粒度等。台账的 586 MiB 是当时运行分配阶段的实测口径，两者不能互相替代。[E3][E4][E1]

| 新增项 | 结构规模 / 设计预算 | 备注 |
|---|---|---|
| 一组 G Q/O | BF16 约 8 MiB | Q heads=4 的设计；norm/gate 另计 |
| 两组 G Q/O | BF16 约 16 MiB | 必须有第二层的独立价值 |
| S r128/a64 参数 | BF16 约 3.80 MiB | 不含固定 code 表 |
| S code 表 | BF16 60.625 MiB | 若 F32 常驻则翻倍 |
| 两层 B8 索引 staging | 约 32 KiB + counts | prefill 仅保存末行；score 可选 |
| 两层约 2048 行的 gather KV | FP8 payload 约 4.06 MiB，解码为 F16 约 8 MiB | 只在选择 gather 路线时新增，含尾部略增 |
| queries / scores / GEMM workspace | 待 kernel 设计实测 | 避免无必要物化全矩阵 |
| 设计上的新增常驻上限 | 初版争取 ≤128 MiB，完整组合先设 ≤256 MiB | 是预算门，不是已证明的分配量 |

共享目标 cache 本身不必复制整段 KV，但“借用”不等于零 HBM 流量；读取分散度、cache 命中、head 数和每层重复访问都需要测量。参数只有几 MiB，也可能因多次 launch 拖慢单用户延迟。

H-S 的 **5300.5 MiB 是 tmax128 的结束余量**。若沿用该 H3 合同的 4096 MiB 结束余量门，超过门的空间仅 1204.5 MiB，而不是全部 5.18 GiB 都可花。更大 tmax、Graph、其他 workspace 都会占用这部分。最终配置必须重新测峰值及结束余量，保持当次冻结的容量门；不因新增模块要用空间而事后降低门。[E1]

### 11.2 训练显存与主机内存

以普通混合精度 AdamW 为预算例子，参数之外还可能有梯度、FP32 master、两份 FP32 moments；每可训练参数可能需约 16–18 B，再加激活和框架空间。准确值取决于实现，不能简单用 BF16 参数大小估计训练显存。

更大的不确定项往往是冻结骨干的反向激活、上下文 attention、全词表 head 和 microbatch。共享目标 embedding/head 在独立训练进程内仍需真实加载相应矩阵，不能把推理时“共享”理解为离线训练也不占空间。

因此在第一个 100–500 update probe 后，重新填表：训练参数、不可训练权重、梯度、optimizer、activation、temporary、CUDA runtime、pinned RAM、CPU RSS、磁盘缓存。24GB 是否容纳以这张实测账为准；不成功则降低 microbatch/激活保留、使用有界重计算或缩小结构，而非默认引入目标专家 CPU offload。

### 11.3 新生成训练数据的时间下界情景

假设最新短/长冒烟的速度能持续保持，纯 decode 的算术预算如下；它不是所有任务的速度上下界：

| 新生成 token | 按 2.284 ms/token | 按 5.195 ms/token |
|---|---:|---:|
| 100K | 0.063 h | 0.144 h |
| 1M | 0.634 h | 1.443 h |
| 5M | 3.172 h | 7.215 h |
| 10M | 6.344 h | 14.431 h |
| 50M | 31.722 h | 72.153 h |

总采集时间还需加：每个新前缀的 prefill、导出拷贝、落盘、加载、失败重试、验证。多个 200K 冷前缀很容易让 prefill 主导预算。已有合法目标 token 流可 teacher-force 批量重放，不必把所有导出都算成自回归生成；这两种采集方式分别计时。

训练时间用实测公式：`updates×每步时间 + validation + checkpoint + load`。不能从推理 token/s 推出反向训练速度，也不能从论文 A100/H20 的 GPU·h 线性换算为本机 4090。

### 11.4 人力和 GPU 预算

以下是**规划范围、非承诺工期**。按一位熟悉该 Rust/CUDA 工程的工程师、约 8 小时有效投入为 1 人日估算；训练未知性使后半程置信度较低。GPU 时数包括本阶段有界采集、小训与验证，不包含后续另立项的大规模语料生成。各阶段串行使用单卡。

| 阶段 | 新增人日 | 新增 4090 GPU·h | 预算释放条件 |
|---|---:|---:|---|
| HB-00 首轮诊断 | 1–3 | 2–6，硬上限 6 | 先补真实基线和拒绝分类 |
| HB-01 共享基础 | 4–8 | 4–12 | capture、合同、离线 trainer、checkpoint 对拍闭合 |
| HB-02 第一个单模块 | 5–10 | 8–24 | 选择 G 或 S；完成独立效果对照 |
| HB-03 第二个单模块 | 5–10 | 8–24 | 第一项有价值，且第二项仍有独立理由 |
| HB-04 融合 | 4–7 | 8–20 | 两项各自通过，组合再战胜较优单项 |
| HB-05 产品化验证 | 5–10 | 12–24 | 容量、协议、持续运行、回退与正式工作负载确认 |

累计：

- 第一个可评估的单模块原型：**10–21 人日、14–42 GPU·h**。
- 两个单模块都完成：**15–31 人日、22–66 GPU·h**。
- 全部通过并融合、产品化：**24–48 人日、42–110 GPU·h**，约 5–10 个工程周。

这是完整成功路径的规划档位，**当前建议投入仍只到首轮诊断**。G 涉及新 kernel 与 cache 生命周期，通常落在区间较高侧；S 若复用成熟参考可较轻，但其在现有 DFlash2 上的边际效果也更不确定。并行代理能加快审计与代码准备，不能消除单卡实验串行、训练收敛与正确性验证时间。

第一次真实训练 probe 后重估后续预算；若已测出无法在上限内完成，应停止或缩小研究问题，不以省略必要负控与验收来硬凑工期。

### 11.5 怎样评价投资回报

可使用自己的成本参数，而不虚构市场价格：

\[
C_{total}=H_{eng}\,c_{eng}+H_{gpu}\,c_{gpu}+C_{storage}+C_{maintenance}
\]

收益分别记录“每请求节省时间”“适用请求比例”“单位时间正确完成任务数”“可复用研发资产”。只有实际减少支出或提升可计量产出，才折算现金。工程师数周投入通常比本地 GPU 电费更重要。

在 §3 的 +20% 长文 decode 情景下，每投入 1 GPU·h，需要约 416 万受益输出 token 才抵消同等 GPU 时间；48 GPU·h 约需 2.00 亿 token。若日常使用量远低于这一量级，完整融合应以交互体验与技术能力为主要理由，不能包装成短期省钱项目。

## 12. 独立 HB 任务分解与退出条件

以下任务为**本方案建议，尚未写入或改变现有 07_tasks**。状态按现有规范仅使用 `NOT_RUN / RUNNING / PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED`；“继续/停止”是决策，不新增任务状态。

| 任务 | 初始状态 | 主要产物 | 完成 / 退出条件 |
|---|---|---|---|
| HB-00 基线与拒绝诊断 | NOT_RUN | pinned manifest、原始 round receipts、存活曲线、top16/selector 分类、工作负载表 | 数据可解释、选出明确问题；若复杂结构乐观收益也不足成本，则 NO_BENEFIT |
| HB-01 数据与接口基础 | NOT_RUN | capture schema、publication oracle、数据 reader、有限 trainer、导出/加载对拍 | 无未来泄漏，100K 闭环可复现；不闭合则 BLOCKED |
| HB-02 首个单模块 | NOT_RUN | G 或 S adapter、CPU/GPU 对拍、A1 对照、实际显存与时间 | 通过 §10 硬门和单模块收益门；否则 NO_BENEFIT / FAIL 按事实 |
| HB-03 第二个单模块 | NOT_RUN | 另一单项和同预算对照 | 不因第一项成功而免验；没有独立价值则停止该项 |
| HB-04 融合消融 | NOT_RUN | GS 对 G/S 的统计、交互效应、可关闭配置 | 相对最佳单项有额外净益，否则保留最佳单项 |
| HB-05 产品化 | NOT_RUN | serving 配置、capacity/取消/重置测试、灰度与回退步骤、最终报告 | 全部硬门、容量、真实请求收益成立 |
| HB-06 B16 与新长度 | DEFERRED | 新 block 合同、数值路径对照、训练/形状支持 | 只有 B8 仍有清楚的长度上限瓶颈才启动 |
| HB-07 采样投机 | DEFERRED | 真实条件 proposal 分布、拒绝校正与统计验证 | 完整概率协议单独成立 |
| HB-08 Loop 适配 | DEFERRED | loop plan/visit 身份、tap 语义、专用训练与能力对照 | 普通 Qwen4 和 Loop 能力前置完成 |

### 12.1 HB-00 可交接的执行顺序

1. 记录当前 engine/ledger/model/config/tokenizer/adapter 文件身份与实际命令；复核与本方案快照的差异。
2. 用已有回执和 CLI 小样本确认首 token、实际 token、overshoot、spec prefill、阶段计时口径；原始 JSON 一并保留。
3. 在固定 H-S 目标上做少量新提示闭环与固定轨迹 sweep，先看 per-slot 失败和候选召回。
4. 将失败按上下文依赖、选择器、后缀一致性、固定调度成本分类；无法分类的单列，不强行归因。
5. 给出下一阶段的最小假设、一个能推翻它的对照、工程/显存/时间上限。
6. 形成独立结案页：选校准、G、S，或停止；只在成立时释放 HB-01/02 的后续预算。

这一步不要求先把完整 G 实现出来才能决策。索引有用性仍未知时，可只做离线读取/小型探针；若需要 GPU 新接口才能回答，应把该必要成本明列，不能声称现有工具已完成所有诊断。

### 12.2 每阶段统一交付包

包含：问题与假设、固定输入/版本、实验合同、完整命令、原始日志、异常/负控记录、检查器结果、统计区间、内存/磁盘/GPU·h、人日估计更新、产物 SHA、结论与停止原因。失败也留下可复用结论；不要只提交一张更快的截图。

## 13. 与当前主线的关系：不抢改既有结案和顺序

最新台账的普通 Qwen4 路线是 M1/M2 已有基础 → M3/XB-01 质量相关 → M4 200K 性能 → M5/Q4-18 增量复用 → M6/Q4-16 总验收；后续才是 LQ-R03 及 Loop 能力线。本方案不重命名或回填这些任务。[E1]

HB 的阅读、CPU oracle、合同和数据 schema 可独立准备；单卡 GPU 实验与原队列串行安排。不要因为 Hybrid 名字新，就中断正在核实的 tmax 容量或跳过普通 Qwen4 总验收。

| 候选投入 | 当前适用理由 | 与 HB 的比较方式 |
|---|---|---|
| 大 tmax / prefill 优化 | 冷 200K 请求 prefill 可能占主导 | 同目标、带草稿的真实 TTFT 与容量 |
| Q4-18 prefix reuse | 相同长前缀的多轮请求可能节省大量重复工作 | 按真实 prefix 命中和请求总时间，而非假设全命中 |
| selector / 小范围校准 | 若正确 token 已在 top16 中，成本可能更低 | 作为 A1 / A1-cont 必备对照 |
| 动态验证长度 | 可减少低把握度位置的验证 | 用当前 state-only 成本重新估计；旧上界不沿用 |
| CUDA Graph / launch 优化 | 如果固定开销占比高，可能比加网络便宜 | Qwen4 当前路径单独验证，不能套其他模型结果 |
| G / S / GS | 当现有信息或连续预测能力成为主要瓶颈 | 以同数据预算和净速度逐项证明 |

H-S 腾出的显存主要让研究成为可能，不会自动使所有大草稿值得做。保留普通 Qwen4 主线的优先级，也不意味着否定 Hybrid：先将性能分母和工作负载固定，研究结论反而更可靠。

## 14. 三类后续扩展必须独立立项

### 14.1 B16：不是改一个数字

发布 checkpoint 是 B8；runtime 能分配 B16 不代表权重已学会对应 horizon。更长 block 会改变训练位置分布、缓存/暂存形状、候选选择成本及目标验证批形。

当前 P1 默认 off；开启 dense/moe 路径时，`nt>8` 会切入 TF32/MMA 等数值路径。B16 因此可能改变目标张量与 greedy 行为。P0 的大批形路径也需专门验证，不能把“设计上保持逐位一致”当作所有新组合已通过。[E6]

后续若探索，分别锁定 prefill 和 verify 数值设置，补全 B16 的 target 等价/状态测试、训练支持与 k 成本。不要将 B8、B16、动态 k 同时加入首轮，把收益和数值变化混在一起。

### 14.2 采样：当前首先没有这条融合服务路径

目前 Qwen4 temperature>0 走 plain sampled，草稿 selector 的现有调用是 greedy。加入采样投机，需要对实际生成路径给出正确的条件 proposal 概率：候选裁剪、前驱 selector、温度/top-p、重复惩罚、EOS/约束等都在其中。[E3][E9]

不能把每位置独立 softmax 当作带前驱选择器的实际条件分布，也不能仅凭固定 seed 几条输出一样证明分布正确。拒绝校正、RNG 隔离、停止/工具协议与统计验证是独立成本。首版不要对采样流量承诺加速。

### 14.3 Looped-Qwen4：当前 attach 明确拒绝

现有 `attach_draft` 拒绝 loop 权重/计划。解除判断并不构成支持：同一物理层在不同 pass 是不同 visit/state_slot，目标 hidden 分布与发布草稿的 tap 语义也变化。[E5][E6]

未来至少需要：把 pass/visit/state_slot 写入 read view；决定在哪个 pass 的提交状态取 KV；为重复访问定义正确的发布时机；重新确定 tap、目标质量和草稿训练；按 plan 指纹隔离 cache/graph。Loop 本身的任务级能力收益也必须先成立，不能用解码加速掩盖额外计算未带来能力提升。

## 15. 风险登记与处置

| 风险 | 发生后会怎样 | 最小处置 / 停止条件 |
|---|---|---|
| 现有特征已包含所需信息 | G 只增加带宽与 launch | 近窗/远端/随机对照；无增量就停止 G |
| 旧索引不适合未来草稿查询 | 读取远端但没有有效信息 | 按 layer×slot 诊断；不预设覆盖率定律 |
| scratch 或 commit 行错位 | 读错层、读拒绝 token，结果看似更准 | publication oracle、epoch、污染负控；任何一项不过不训练扩量 |
| Q/K、RoPE、量化布局不兼容 | 训练不收敛或迁移后掉收益 | 独立 bridge，明确 offset、norm 与 scale；CPU/GPU 对拍 |
| S 与卷积/selector 重叠 | 参数增加但净效果微弱 | A1、普通邻接投影、S 独立消融 |
| 数据/算量不公平 | 把更多训练误判为结构收益 | A1-cont，统一总 seen 与 checkpoint 选择规则 |
| 训练数据偷看未来 | 离线 AL 好看、线上失效 | canonical 落盘与 reader 双重未来污染测试 |
| 只优化 AL | 每轮变慢，token/s 反降 | 使用 μ/C 和真实请求时间作主门 |
| SSD 或主机内存膨胀 | 采集失败、换页、无法复现 | 唯一行存储、分片、预检配额，拒绝全量 logits |
| H-S 默认资格未完成 | 将量化质量问题带入产品 | 底座资格与草稿正确性分开验收 |
| baseline 被主线更新 | 旧收益不再存在 | 最终对当前最佳 baseline 重测 |
| 工程维护超过性能价值 | 后续版本每次都要补适配 | 只保留最小获益结构，文档化 manifest 与回退 |

## 16. 最终交接与当前建议

### 16.1 在真正写代码之前应拿到的输入

不要求用户为本文补填即可理解方案，但执行方必须从工程实际读取：部署 checkpoint 与 tokenizer 哈希、H-S/R0 的精确组成、当前 tmax/capacity/P1、SSD 可用量、GPU 队列状态、候选真实任务、允许的 GPU 时间窗。这些字段若缺失就如实记 `BLOCKED`，不得猜测后宣称已执行。

### 16.2 遵守现有实验环境规则

Lab 的 AGENTS 指定 07_tasks 为任务真源、GPU 实验串行、输入与原始日志固定、阈值先于结果冻结，且同一问题最多做两次有依据的修复后结案。执行时沿用既有 lab 工作目录与 driver guard；不要为了本实验修改驱动、系统设置或生产目录。[E2]

**生产停启以用户最新授权及现场状态为准，再决定是否使用 `tools/lab_window.sh`。** Runbook 明确记录过“Strata 按用户指示保持停止时，GPU 任务直接执行，不经会自动恢复生产的窗口脚本”。这条记录也不证明执行当日的状态；本方案不能据此推断应恢复或停止生产。[E15]

本文件交付不包含远端改码、训练、部署或对现有队列的重排。它给出了后续可直接编写合同和实施的技术内容；实际执行仍按现有会话授权与环境规则开展。

### 16.3 交付标准

最终可交付的实现应同时包含：

- 单一明确的推荐模式：原版、校准版、G、S 或 GS，不能让使用者靠试错猜组合。
- 对应的 checkpoint/manifest、独立配置、兼容检查与一键关闭路径。
- 真实工作负载上的端到端结果、统计区间、峰值显存、CPU/SSD/GPU 成本。
- 可复现的原始记录和失败负控，以及哪些请求域不启用的明确规则。
- 回到原 DFlash2 时不依赖重新训练、不损坏目标 cache、不遗留跨请求状态。

**当前建议：推进 HB-00，保留 G 与 S 的技术选项；把完整融合视为逐项证据积累后的结果。** 对你的工程，最值得投入的是能够说明“为什么拒绝、哪类信息缺失、怎样安全共享状态”的基础闭环。若最后证明只需轻量校准，或只需一个稀疏支路，就采用那个更小的结果。

---

## 附录 A：拟议 checkpoint manifest

以下是新增格式的设计模板，**不是现有 loader 已支持的文件，也不是可直接运行的有效 checkpoint**。`REQUIRED_AT_RUN` 必须由真实产物填写；启用模块的身份字段缺失应拒绝加载。

```json
{
  "schema": "qwen4-hybrid-draft.v1",
  "engine_base_commit": "94122c59c8fb731d1a8775d23449e38d694cf636",
  "target_profile": "H-S_REQUIRES_EXACT_MANIFEST",
  "target_manifest_sha256": "REQUIRED_AT_RUN",
  "tokenizer_sha256": "REQUIRED_AT_RUN",
  "base_draft_sha256": "REQUIRED_AT_RUN",
  "adapter_sha256": "REQUIRED_AT_RUN",
  "plan_fingerprint": "REQUIRED_AT_RUN",
  "mode": "G",
  "block_size": 8,
  "sampling_mode": "greedy_only",
  "tap_style": "NextAttnInput",
  "tap_config_ids": [19, 23, 27, 31, 35],
  "resolved_tap_visits": [20, 24, 28, 32, 36],
  "logical_layer_output": "res_plus_pending_mlp_once",
  "module_order": ["base_layer", "G_if_enabled", "S_if_enabled"],
  "global_context": {
    "bindings": [{"target_visit": 35, "draft_layer": 3}],
    "owner_state_slots": "REQUIRED_AT_RUN",
    "query_heads": 4,
    "kv_heads": 2,
    "head_dim": 256,
    "rotary_dim": 64,
    "rope_theta": 10000000,
    "query_position_offset": -1,
    "anchor_slot_enabled": false,
    "visibility": "committed_end_exclusive",
    "index_source": "committed_end_minus_one",
    "index_unit": "block_of_4_tokens",
    "max_complete_blocks": 512,
    "include_valid_partial_tail": true,
    "target_kv_format": "fp8_e4m3_with_f32_per_token_kvhead_scales",
    "query_norm_and_layout": "REQUIRED_AT_RUN"
  },
  "spine": {
    "enabled": false,
    "transfer_rank": 128,
    "message_size": 64,
    "code_table_sha256": null,
    "transfer_ready": false,
    "predecessor_training": "predicted_only",
    "last_write_refinement": false
  },
  "training_data_manifest_sha256": "REQUIRED_AT_RUN",
  "training_recipe_sha256": "REQUIRED_AT_RUN",
  "runtime_numeric_profile_sha256": "REQUIRED_AT_RUN"
}
```

实际 schema 还应记录矩阵 shape/dtype、head grouping、RoPE 布局、norm epsilon、C 构造方式、版本兼容范围。不能只记录文件名，也不能由文件名推断 H-S、Q8 或 block 语义。

## 附录 B：拟议 run receipt 与检查器要求

```json
{
  "schema": "qwen4-hb-run.v1",
  "task": "HB-00",
  "status": "NOT_RUN",
  "run_id": "REQUIRED_AT_RUN",
  "engine_sha": "REQUIRED_AT_RUN",
  "binary_sha256": "REQUIRED_AT_RUN",
  "model_manifest_sha256": "REQUIRED_AT_RUN",
  "prompt_set_sha256": "REQUIRED_AT_RUN",
  "contract_sha256": "REQUIRED_AT_RUN",
  "arm": "REQUIRED_AT_RUN",
  "counts": {
    "requested_output": null,
    "raw_returned_output": null,
    "delivered_output": null,
    "prefill_generated_output": null,
    "decode_effective_output": null,
    "discarded_overshoot": null,
    "rounds": null,
    "accepted_draft_tokens": null,
    "bonus_tokens": null
  },
  "time_ms": {
    "spec_prefill_wall": null,
    "ttft_wall": null,
    "decode_wall": null,
    "request_wall": null,
    "profile_propose": null,
    "profile_verify": null,
    "profile_commit": null,
    "profile_publication_and_read": null
  },
  "resources": {
    "peak_gpu_bytes": null,
    "end_free_gpu_bytes": null,
    "peak_host_rss_bytes": null,
    "disk_written_bytes": null,
    "gpu_hours": null
  },
  "artifacts": {
    "raw_rounds": "REQUIRED_AT_RUN",
    "output_tokens_sha256": "REQUIRED_AT_RUN",
    "negative_controls": "REQUIRED_AT_RUN",
    "checker_report": "REQUIRED_AT_RUN"
  }
}
```

检查器至少拒绝：缺少原始数据却写 PASS；分母使用 `requested_output` 替代真实数量；把 plain prefill 填到 spec 字段；把整轮时间标为 verify；不同 target/模板/P1/tmax 却未标不可比；不同层或 epoch 的视图混用；含未提交 suffix 的 canonical shard；只测 AL 没测墙钟；统计区间按重复运行而非独立提示分组。

训练 receipt 另记录 §8.4 六种计数、有效梯度 update、loss 分母、optimizer/超参数、实际 step time、checkpoint 选择依据与 A1-cont 预算。上述模板中的 null 代表未测，绝不转成零。

## 附录 C：已有命令与拟议新增功能的边界

以下为本次源码已存在的入口，路径/参数用占位符表示，**本文未执行这些命令**。运行时应以锁定 commit 的 parser 和已有 lab runner 为准；不是直接复制即可执行的完整生产脚本。[E13][E14]

| 已有入口 | 可用于 | 不能假定它已经提供 |
|---|---|---|
| `astral qwen4-inspect <dir> --capacity a,b --chunk n --verify k` | headers、catalog、内存计划 | 真实 VRAM 峰值 |
| `astral qwen4-gpu <dir> <out> --dump-layers a,b @ids` | attention 输入等逐层 dump | 与 attached draft 同时工作的训练捕获 |
| `astral qwen4-gpu <dir> <out> --dump-layers a,b --kept-only @ids` | 所选层 block IDs | 完整目标 KV / 所有 score 持久历史 |
| `astral qwen4-draft-ab <target> <draft> <dump_prefix> <out.json> --first p --step s @ids` | CPU tap 语义对照与负控 | Hybrid 训练器 |
| `astral qwen4-spec <target> <draft> <out> --capacity n --tmax n --n N @ids` | plain/spec greedy、round 数据 | 已实现的自适应 k 或 sampled spec |
| `astral qwen4-spec <target> <draft> <out> --sweep first @full_ids` | 固定轨迹候选/selector 诊断 | 无额外修改的完整训练数据集 |
| `astral qwen4-txn <target> <out> --kmax K --tail n --arms txn,gdn,ple,replay --state-commit @ids` | 事务 k/j、恢复、负控 | 新 publication 自动正确 |
| `astral qwen4-prof <target> <out> --verify 1,2,4,8 --decode n --reps r --draft <draft> @ids` | 分阶段 profile | 无 profiler 的生产净速度 |
| `astral serve-qwen4 <target> --draft <draft> --ctx 8192 --tmax 128` | 当前 serving 路径 | prefix reuse / Loop / 新 adapter 已集成 |

`qwen4-prof --verify` 表示验证总行数；`qwen4-txn --kmax` 表示草稿数，两者差一个 anchor。`qwen4-spec --depth` 等 MTP 专用参数不能当作 DFlash2 任意深度开关。

本方案直接相关的现有开关：`ASTRAL_Q4_DRAFT=bf16/q8`、`ASTRAL_Q4_KV=fp8`、`ASTRAL_STATE_COMMIT=0/1`、`ASTRAL_P1_PREFILL=off/dense/moe/all`。state-only 默认开启，P1 默认关闭。新增 Hybrid 的模式开关、capture 选项、adapter loader 需要另行实现，不伪造现成环境变量。

## 附录 D：证据索引与复核边界

### D.1 当前项目证据

引擎所有 E3–E9/E14 链接固定到 `94122c59…`；实验 E1/E2/E10–E13/E15 固定到 `ec733885…`。引用针对本次审计快照，不保证后续分支状态不变。

| 编号 | 内容与主要用途 |
|---|---|
| [E1][E1] | `07_tasks.md`：任务状态、H-S/H3、Q8、主线顺序与历史结果 |
| [E2][E2] | Lab `AGENTS.md`：运行规则与状态规范 |
| [E3][E3] | `draft.rs`：真实 F32 ring、Q8 加载、GPU 前向、延迟残差 |
| [E4][E4] | `draft_ref.rs`：因果语义、release fixture、tap 与 selector 参考 |
| [E5][E5] | `plan.rs`：NextAttnInput、visit/state_slot、trunk/loop 区别 |
| [E6][E6] | `session.rs`：QsaKv、scratch、verify/commit、attach/dump 限制、P1 分支 |
| [E7][E7] | kernel wrapper：索引分组覆盖、sparse 接口与 dtype |
| [E8][E8] | CUDA：top-k 按 block ID 排序、合法尾部、草稿因果 attention |
| [E9][E9] | `qwen4engine.rs`：reset、greedy/sample、capacity 收尾 |
| [E10][E10] | h2c4 冒烟脚本：prefill 和 decode 统计字段 |
| [E11][E11] | `cmp.txt`：5.195 / 4.734 等同版本对照结果 |
| [E12][E12] | `STATUS`：256/259 实际返回量、74/68 轮与验证记录 |
| [E13][E13] | Q4 工具 README：已有导出/oracle/运行流程 |
| [E14][E14] | CLI parser / 实现：命令与 per-round 语义 |
| [E15][E15] | `08_runbooks.md`：生产停启服从最新授权/现场状态，窗口脚本的使用例外 |

### D.2 外部原始证据

| 编号 | 来源与使用边界 |
|---|---|
| [P1][P1] | DSpine arXiv v2：机制与原论文结果；不是 Qwen4 Hybrid 实测 |
| [P2][P2] | DFly2 arXiv v1：共享 KV/index 与相关方法；不外推单卡收益 |
| [P3][P3] | 官方 Hy4-flash DFly2 模型卡：hidden 注入、配对层与训练说明 |
| [P4][P4] | RadixArk Qwen4 DFlash2 配置，页面修订 cb9d9b2：B8/窗口/维度等 |
| [P5][P5] | 官方 Qwen4 配置，页面修订 a356675：QSA/HC/GDN/partial RoPE 等 |
| [P6][P6] | dymoo 社区模型卡：作者自己的小规模负面结果，证据级别低于官方复现 |
| [P7][P7] | SpecForge PR #1038：训练目标与 warmup 修复 |
| [P8][P8] | 固定 SHA 的 AdjacentInjection：参数结构、前向、恒等初始化 |
| [P9][P9] | SpecForge DFlash2 技术说明：卷积/候选路径的机制 |
| [P10][P10] | 固定 SHA 的 transfer-space 实现：C 构造、PCA readout 初始化 |

论文、模型卡和 README 可能采用不同数据、训练长度、hardware、batch、accepted-length 定义。本文没有拼接它们的百分比，也未将作者推测写成已证明事实。模型卡配置是外部结构证据，不能替代执行时对本地部署权重与 config 的哈希读取。

复用实现时应固定实际代码及其 LICENSE/NOTICE，训练数据记录来源与使用范围。本文没有复制任何已训练的完整新架构，也没有确认已存在可直接部署到本引擎的 Qwen4 官方 DFly2/Hybrid checkpoint。

[E1]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[E2]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/AGENTS.md
[E3]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/model/src/qwen4/draft.rs
[E4]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/model/src/qwen4/draft_ref.rs
[E5]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/model/src/qwen4/plan.rs
[E6]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/model/src/qwen4/session.rs
[E7]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/kernels/src/qwen4.rs
[E8]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/kernels-src/cu/qwen4.cu
[E9]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/api/src/qwen4engine.rs
[E10]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/tools/q4/q4_h2c4_smoke.sh
[E11]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/tools/q4/results/h2c_20261208/h2c4_smoke/cmp.txt
[E12]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/tools/q4/results/h2c_20261208/h2c4_smoke/STATUS
[E13]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/tools/q4/README.md
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/94122c59c8fb731d1a8775d23449e38d694cf636/crates/cli/src/main.rs
[E15]: https://github.com/lkyprogramer/CodexGame/blob/ec733885f5e702651009e175a6e884a2ac739cf9/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md
[P1]: https://arxiv.org/html/2609.36173v2
[P2]: https://arxiv.org/html/2611.34776v1
[P3]: https://huggingface.co/AngelSlim/Hy4-flash-DFly2-B6
[P4]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/main/config.json
[P5]: https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/main/config.json
[P6]: https://huggingface.co/dymoo/Qwen4-35B-A3B-DFly2
[P7]: https://github.com/sgl-project/SpecForge/pull/1038
[P8]: https://github.com/sgl-project/SpecForge/blob/daeb05c5538010166febac668a4d0370effa4599/specforge/modeling/draft/heads/adjacent_injection.py
[P9]: https://sgl-project.github.io/SpecForge/concepts/DFlash2.html
[P10]: https://github.com/sgl-project/SpecForge/blob/daeb05c5538010166febac668a4d0370effa4599/specforge/modeling/draft/heads/transfer_space.py
