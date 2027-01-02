# GDN/GDP 状态 L2 无损保留、精度归因与低秩日志：独立后续探索方案
## 面向 Astral RTX 4090 · Qwen4-35B-A3B · NemoChonk-Nano-95B-A7B

> 版本 v1.0 · 2027-01-02（北京时间）  
> 依据：vishal88736/qwen35-gdn-cuda 源码、公开实验归档、Astra 6.2 Max 深入审计及用户最新台账。  
> 设备：RTX4090 24 GiB / SM89 / 72 MiB L2，Xeon Silver 4216 16C/32T，62.46 GiB 可用主存，PCIe3×16，历史 pinned H2D 8.1 GB/s。  
> **新模型、GPU及生产实验均 NOT_RUN。** 本报告给出后续落地顺序、源码接线、验收合同、估算和终止条件；不改模型、配置、驱动、生产或旧台账。

## 1. 核心决策与优先级

本项目不应成为新一轮 GDN 全后端移植。作者在 Qwen3.5-0.8B Ada Laptop 上优化的是一套小模型竞赛/研究流水线，和 Astral 的 Qwen4 35B MoE、200K上下文、预测性解码、1主+2子会话、FP32 GDN state 不是一个工况。真正的可借鉴项有三个：

| 方向 | 本地任务 | 优先级 | 具体净增量 |
|---|---|---|---|
| kernel-local L2 eviction priority（evict_last） | GL-00/01/02 | P0条件实验 | 已检查本地32个CUDA源文件，未在GDN状态见这一策略；有上游单因素逐位实测 |
| 冻结 held-out positions，分投影/状态/输出头精度消融 | GL-03/04 | P0方法，随现有实验 | 增加误差定位的配对与边界，不更改当前 Qwen4 专家/Swift，不为复现小模型跑全套 |
| checkpoint + 短窗口 low-rank log 的数学/事务研究 | GL-05 | P2 CPU储备 | 首先4/8步纯FP32及FP64数学正控，检验重排误差和MTP rollback；不默认开启FP12 |
| NemoChonk 的 GDP 独立对照 | GL-06 | P1，依 NC-03/04/05 | 对接上一份异构方案时复用局部L2诊断及 component ablation，不移植 Qwen GDN数学 |

首选 **GL-00 零GPU证据准备 → GL-01单核无损候选 → 只有局部有效才 GL-02真实服务**。GL-03 在用户原本的量化评测或 NemoChonk 新模型模型质量门里添字段即可。GL-05 是纯研究，必须满足现有阈值才可能转向GPU。**不重启 L3 persistent kernel，不重复 GDN_R8V / R16 / R8U5、Q4-K上下文误差和已关闭的循环浅化路线；不改变 NemoChonk 130–200K主线。**

当前生产 Qwen4 的内核已经高度优化，文档不保证端到端出现大幅提速。L2提示可能无效或变慢；上游的0.70%是外部研究证据，而非本机预测。

## 2. 固定版本、证据分类及许可证

| 证据 | 固定链接 | 结论边界 |
|---|---|---|
| qwen35-gdn-cuda 最新 main | [04cc639c38e9745bdb4e533f3557939e0b0fd367](https://github.com/vishal88736/qwen35-gdn-cuda/commit/04cc639c38e9745bdb4e533f3557939e0b0fd367) | 最新提交更新论文PDF，不能把实验归档都算 main 已合入 |
| 公开归档 | [97cd3162e9e2be2aacb17ca235086b733dbf396d](https://github.com/vishal88736/qwen35-gdn-cuda/tree/97cd3162e9e2be2aacb17ca235086b733dbf396d) | Stage31/32/38 等实验，候选/恢复 canonical 清楚分离 |
| Stage32 | [STAGE32_REPORT.md](https://github.com/vishal88736/qwen35-gdn-cuda/blob/97cd3162e9e2be2aacb17ca235086b733dbf396d/experiments/STAGE32_REPORT.md) | 4050本地及L40S分组门；Stage32 held back |
| Stage38 | [stage38_l40s/PROGRESS.md](https://github.com/vishal88736/qwen35-gdn-cuda/blob/97cd3162e9e2be2aacb17ca235086b733dbf396d/experiments/results/stage38_l40s/PROGRESS.md) | Win32→Win16、首次flush错误归因、部分优化未达标 |
| 自研 Astral | [7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/commit/7e6a0ecfd467047bee36a5e39761ad42e181a201) | 当前源快照，不代表正在运行的生产binary |
| 实验台账 | [f8c5f3479e96fdee00cf5af91e028970e8213f35 v3.0.563](https://github.com/lkyprogramer/CodexGame/commit/f8c5f3479e96fdee00cf5af91e028970e8213f35) | 18 PR 处理完，5收13拒、GPU自检1083、当前主分支未部署 |
| 目标 NemoChonk 量化 | [ISTA e914438](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137) | IQ3_XXS 3.0BPW主选、2.75 IQ2_S备选；不变更权重 |
| PTX / cache 指令正式规范 | [PTX ISA CUDA12.9.2](https://docs.nvidia.com/cuda/archive/12.9.2/parallel-thread-execution/index.html)、[Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/) | createpolicy、cache_hint支持SM80+，仅性能提示，不改变内存一致性 |

来源分层：[事实·源代码]、[作者测量]、[本机历史台账已测]、[本轮推算/NOT_RUN]。所有具体实验开跑前自行冻结实际源码、binary、loaded cubin、模型hash和cfg；新版本出现不自动切换。

**许可证：** 上游 GitHub API license=null、当前47项树与已查归档无明确 LICENSE。公开可阅读不等于许可复制/分发、也不能假定 MIT/Apache。只利用技术思想与作者测试数据，依据 NVIDIA 公开 PTX 指令规格、用户自己的 CUDA 实现独立实现。不要从 gdn_decode.cu / s0_fp10_win32.cu / backbone_kernels.cu 整段复制到用户仓库。若将来上游许可明确变化，再独立核查。

## 3. 外部项目实际做了什么，跑分如何理解

### 3.1 五个 standalone kernel + 端到端 backbone

作者保留 Qwen3.5-0.8B 的24层（每3 GDN+1 full attention，共18+6）、全248320词 vocab，但对执行与权重/中间状态做多项量化和融合。大体结构：

```text
prompt -> tiled/chunked GDN scan + triangular solve -> state
       -> tiled attention -> INT8 KV
       -> fused gate/up/SwiGLU/rotation/activation packing
decode -> 24 layers -> recurrent state + (different attention)
       -> low-bit head -> capped high-precision candidate refinement
```

[standalone solution.py](https://github.com/vishal88736/qwen35-gdn-cuda/blob/04cc639c38e9745bdb4e533f3557939e0b0fd367/my_submission/solution.py)：只在匹配的模型形状与dtype下启用自定义 kernel，其他回落 reference。Standalone GDN 的16头、D128、BF16 q/k/v和 FP32 state，不应与 full backbone 中按 B 变化的FP16/FP12 state混为一谈。据 [gdn_decode.cu](https://github.com/vishal88736/qwen35-gdn-cuda/blob/04cc639c38e9745bdb4e533f3557939e0b0fd367/my_submission/gdn_decode.cu)，小batch使用 coalesced float4 state访存、跨warp shared reduce；大batch用 warp独占不同V列减少跨warp reduction，并按原pairings设计。数学顺序不是本地 Qwen4 的顺序。

### 3.2 外部性能归属

- 5.88×属于0.8B完整优化栈在RTX4050 Laptop多形状几何平均对参考实现的结果，不是单一GDN算子、也不是与大型量化引擎对比。
- 早期 Stage31 B1 decode step 15.753→3.797ms，包含所有优化以及有损精度改动。不能据此说 Astral 可获得4倍。
- 作者 standalone FP32 GDN dispatch 新优化 B≥64触发：B64 0.79667→0.78438ms（−1.54%）；B512 6.31706→6.13171ms（−2.93%）；B<64沿用旧分派。[原始13个shape数据](https://github.com/vishal88736/qwen35-gdn-cuda/blob/97cd3162e9e2be2aacb17ca235086b733dbf396d/experiments/results/p0/dispatch.json)。
- Stage32 有实验性端到端6.16×（4050）、7.8525×（L40S），仍非最终发布。L40S 142SM/45.5GiB可用，不是L4，不是4090。作者报告的本地 GPU 6GiB，不同 torch / CUDA / Triton 版本。
- Stage38 B1长prefill standalone有1.34×结果，但完整流水线 base vs gdn 约0.9991–1.0043×，几乎无变化。[Stage38](https://github.com/vishal88736/qwen35-gdn-cuda/blob/97cd3162e9e2be2aacb17ca235086b733dbf396d/experiments/results/stage38_l40s/PROGRESS.md)。
- Stage39部分候选有7/7质量通过，但组合未达门、未进main；不能说外部所有研究失败，也不能以其中单组通过覆盖另一个失败的实验。

### 3.3 三个特别值得核实的事实

| 技术 | 外部准确证据 | 迁移含义 |
|---|---|---|
| FP32 GDN按批次换 reduction | B≥64；并非 MTP一个序列64个 token | 主+两子不是64独立会话；本地1/4/8 verify也不同 |
| 局部 L2::evict_last | Stage32单因素，4050 1×4096×32，129.269±0.284→128.370±0.235ms，6/6同向且逐位；合计节省0.899ms/32 step | 可独立验证，不需存储/算术变更 |
| W8投影组合精度恢复 | 同一held-out 1024位置：W6 baseline错29，FP32GDN错26，BF16head仍29，W8 QKV+down错8 | 真实质量定位比“一律恢复状态或输出头精度”更有效 |

完整 Stage32 B1 L40S 42.156→43.077ms（变慢2.2%左右），即使某单项更快，其他精度改动可抵消。不能把0.7%提示收益叠加到整体候选。Stage32报告的1×4096×32 是32步 decode 计时条目，是否含其它固定开销以原 harness为准，对照同一项不是 TTFT。

## 4. 模型结构与用户已有台账：严格不同的状态合同

### 4.1 Qwen3.5 0.8B 与本地 Qwen4、NemoChonk

| 维度 | 上游 Qwen3.5-0.8B | 本地 Qwen4 35B-A3B | NemoChonk 95B-A7B（已研究、待接入） |
|---|---|---|---|
| 结构 | 24层，18 GDN/6Attention | 40层，30 GDN/10 QSA；包含HC、PLE、MoE | 32 GDP3 +8 DSA，28 routedMoE+4 dense；40 blocks组合 |
| state head | 16 key /16 value×128 | 16 key /32 value×128 | 24×128 K、24×64 V（GDP3实际数学不同） |
| 循环/状态精度 | standalone FP32；backbone B<32 FP16、B≥32 FP12 anchor + logs | recurrent FP32、lazy state commit、独立visit/会话slots | 原生 FP32 recurrent 优先，conv4、softplus decay、3 Householder 不能套GDN公式 |
| 输出 gate | SiLU | sigmoid | 按官方 GDP 数学 |
| head | 绑定词嵌入，W5候选 BF16重算 | 非绑定词嵌入；混合lm_head与精确候选筛选 | 目标 GGUF head IQ4_XS，MTP head独立；不得 alias |
| 部署应用 | 小模型、最多大batch实验 | 单卡、长上下文工具任务、连续/多会话、推测验证 | 单会话130K–200K，GPU hot专家+CPU RAM异构传输 |
| GDN 矩阵容量 FP32（每会话） | 18×16×128²×4 = 18MiB | 30×32×128²×4 = 60MiB | GDP3矩阵 32×24×128×64×4 =24MiB；Conv等单列 |

本地 [config.rs L366–385](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/config.rs#L366-L385)、[qwen4/session/lazy.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs)。NemoChonk固定官方 [params.json](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/blob/001e8a39c5a0559a4da5683056bcc5547f0a2a18/params.json) 与之前完整方案。矩阵容量只指 recurrent state，不含 conv、allocator、snapshot/verify、MTP；后者全部按实际资产和新运行时算，不能将矩阵容量与 KV cache 等同。

Inkling R3 已有每visit独立 cache/conv state，非该GDN布局，本研究不影响其既定 loop 质量路线。Nemo GDP3兼有 DSA，必须先 native parity 后测 cache提示。

### 4.2 当前已有优化与历史实验的排重

| 已测事项 | 本地结论 | 不重复的理由 |
|---|---|---|
| GDN_R8V、shared float4 改写 | 长prefill已有约−1.6%信号、进入后续调优 | 已采过共享向量化，不能称为来自本项目新发现 |
| GDN_R16 | 2048 token 891.7 vs708.5µs，更慢 | 换 lanes/reduction并非自动加速 |
| ncu11 v403 | recur8u4 1.134ms、612cycle/token、issue39.6%；短 scoreboard31%、wait17%、long7%、barrier5% | 已定位两条树形归约和smem加载 |
| GDN_R8U5 v405/406 | prep+recur 4096 1060→864µs，长200K约−1.7～−1.9%，与HC_MIX64合作正式门通过部署 | 已实现逐位不变tile双缓冲/下一段读，不能重做 |
| Q4-17R/AHEAD | 旁路流预读下一层权重进入L2，关read-ahead较慢 | 与状态 eviction priority 不同，而且可能争用 |
| snapshot batch/record direct/lazy commit | 已消除大量快照/restore及61个图内memcpy，逐位保持原顺序 | 低秩日志不是现成的 lazy state |
| v563/QX5 Z10 | 选Z10提高部分精度，多1.99GiB，质量改善证据不足仍使用现用专家 | 不为本论文换上游 W8、W4输出头；保留自己的质量判定 |

回执：[GDN_R16](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L2001-L2001)、[ncu11](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_21f_20261209/ncu11/summary.md)、[R8U5/HX28](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L2804-L2823)、[HX47/48](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L3280-L3292)、[v563](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md)。

### 4.3 输出头的区别

上游 [backbone.py L1053–1075](https://github.com/vishal88736/qwen35-gdn-cuda/blob/04cc639c38e9745bdb4e533f3557939e0b0fd367/my_submission/backbone.py#L1053-L1075)：先用 W5 全词表 logits，margin 之内候选最多512再 BF16 计算；临界并列按 cap/atomic选，在不同情况下不能保证完整BF16 top1总包含。上游 tie case测试保障预算，不保证全部候选等价。用户本地 Qwen4非绑定词嵌入、[cands.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/cands.rs) 已有精确head后选择，并列超4096回读完整行的逻辑。不同于 approximate logits先筛再 BF16候选矫正。

**遵守原模型质量优先，不对本地输出头直接改成W5+512错误隐藏。** 前份 SASS/ISA 继续研究同数值输出算子，而不是改变 clipping/候选集合。对Nemo独立原生 target/draft head（权重及shape不同）更不能 alias。

## 5. 最高价值候选：GDN/GDP kernel-local L2 驱逐提示

### 5.1 原理及源码对比

缓存是速度层，不是精度层。GDN state 在每 token反复沿同一layer读取/更新，但每层之间大量低比特专家、稠密权重、attention/索引也访问L2。默认 eviction policy 将有时间局部性的 state 和流式权重一起管理；如果给予 state优先留存，可能减少真正 DRAM 读取/写回拖延。PTX的 createpolicy + global cache_hint 给驱逐顺序提示，**不锁定、不预留固定容量、不是 memory fence、不改变保证可见性的同步关系**。SM89支持；以实际PTX工具链与SASS生成为证。官方 [PTX ISA Cache Eviction Priority / createpolicy](https://docs.nvidia.com/cuda/archive/12.9.2/parallel-thread-execution/index.html)。

上游 Stage32实验记录只对 recurrent GDN state 与 conv_state 的读写请求加本地 eviction hint，未设置进程全局 L2 persist 栈。[Stage32 #L17/L85](https://github.com/vishal88736/qwen35-gdn-cuda/blob/97cd3162e9e2be2aacb17ca235086b733dbf396d/experiments/STAGE32_REPORT.md#L75-L90)。作者此候选是实验性版本，后续 overall quality 门没过，未作为 canonical Stage31 发布。不能说最新主分支已经采用了这项改动并通过全部质量门。

**本地确切差异：**
- Astra Max 对7e6a0ec的32个 CUDA .cu/.cuh逐文件审计，未找到在 GDN state `createpolicy`、`cache_hint`、`evict_last` 实际使用。唯一相关注释是 [mxfp4_mma.cu L55–57](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/mxfp4_mma.cu#L55-L57)（曾在 H100 对权重流测 hint 无效，非本卡GDN）。
- [rows.cuh L264–339](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/rows.cuh#L264-L339) 中，gdn_recur_l<CS> thread持有32个float S 值；L291附近从 state以stride读取，L336附近只提交已接受的前缀状态（精确逐位）；q/k走 shared、先执行 decay和两次FMA/SHFL。候选只影响 st 读取/写回，不改 s[i]、qkv、FMA、归约或 CAS/epoch行为。
- [rows.cuh L208–258](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/rows.cuh#L208-L258) 为卷积 state / prep 路径；独立试 convoy，不默认合并。
- 本地不同普通/eager/拷贝settle路径需要实际 dispatch inventory 后确定，不能只改 lazy variant就声称所有路径受益。第一版限当前 active row kernel，验证后再决定其它路径。
- 权重 AHEAD 优先固定，不在同一试验改变。允许缓存保留有副作用，尤其长QD expert与多session同时热驻留。

### 5.2 设计：独立无损小改，不加全局 set-aside

拟议默认关闭开关：
```text
ASTRAL_Q4_GDN_L2_HINT=0|state|conv|both
ASTRAL_Q4_GDN_L2_HINT_FRACTION=0.25|0.5|1.0  # 第二阶段才扫，初始单一参数
```

符号与 flags 只是接口草案，当前未实现。使用 NVIDIA公开规范合法的 `createpolicy.fractional.L2::evict_last.b64` 与 `ld/st.global.L2::cache_hint`；不使用非一致只读cache处理可变state、不使用 discard.global.L2 指令、不修改内存ordering或visibility。PTX类型/对齐按原先每线程stride；如果无法与既有 scalar/vector访存完全等价，旧路径 fallback。第一版不改变个别load位宽（否则混进访存布局变量），不强制采用作者 float4布局，不增加 cache set-aside、全局cudaDeviceSetLimit、access policy window 或其他进程影响。

实现边界：在现有 kernel模板内独立 helper，静态可选，新增符号或明确定义版本，不替换原默认符号。检查实际 SASS 是否生成预期cache metadata、是否因创建policy增加寄存器/指令/waves/spill；若普通版与新版本相同则不占GPU重测。Graph key和实际 function identity必须匹配，开关切换只能重新capture；不改变其它kernel的SASS或驻留预算。若多个类型同时都激活导致额外缓存压力，停止、不以减少上下文/会话换结果。

### 5.3 4090 缓存与带宽上界（不是实测）

单会话 Qwen4 GDN矩阵60MiB，三会话180MiB，已经跨过4090的72MiB L2总容量（还没算其它数据）；GDP3 24MiB未含卷积和draft。即使只处理一个 session，Qwen4 GDN 60MiB 也将与权重、KV、index及 side prefetch 争资源。驱逐优先级不是保证缓存命中。

既有 [v470 byte census](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_limit_gap_20261218/README.md)：8K时权重及状态读写合计2.823GB/step；GDN state逻辑 read+write0.126GB；历史实测 DRAM ceiling945.9GB/s。若将整个 state read/write逻辑字节都当作物理流量，并且极端假设全部免去，理论 0.126/945.9×1000 ≈0.133ms/step，以历史服务4.38ms计约3.04%。这只是**极乐观字节下界贡献**，真实状态更新必须产生写入、L2最终可能驱逐、预取/其它流已占用，不能把它当作可追回 wall。假定只减少其中25%/50%，同粗略模型为0.033/0.0665ms（约0.76%/1.52%），未算副作用与 overlap。

| 工况 | 乐观状态逻辑流量上界/step | 以历史945.9GB/s估时间 |
|---|---:|---:|
| Qwen4 1会话读+写矩阵 |120MiB|0.1330ms|
| Qwen4 3会话各读+写一次（如果均执行） |360MiB|0.3991ms|
| Nemo GDP3 1会话读+写矩阵 |48MiB|0.0532ms|

三会话算术不是3倍可得收益，恰恰表示无法全留 L2。假设 Nemo 其它瓶颈为 PCIe cold expert、GPU compute 或 state更新，单会话 state hint收益可能<1%甚至负（GDP更小但总推理慢）。只有实际物理DRAM sectors、真实活动时间、RW重叠、墙钟与质量都能佐证才继续。一个合格的 no-profile A/B 更重要。


## 6. 分组件精度消融：定位质量而不是只看平均 KL

### 6.1 外部直接证据与门槛

[Stage32 消融表](https://github.com/vishal88736/qwen35-gdn-cuda/blob/97cd3162e9e2be2aacb17ca235086b733dbf396d/experiments/STAGE32_REPORT.md#L21-L40)，同 1024 held-out B1位置（4050 Laptop）。表中错误数量为 top-1 miss，KL是mean；不同列仍存在参考实现自身/其它量化差异，不把一种恢复解释成单一层独立因果：

| 参数组 | 错误数 /1024 | Mean KL |
|---|---:|---:|
| Stage31 W6 QKV +中间16层W6 down、W5head |29|0.00288|
| 仅 BF16 LM head |29|0.00276|
| 仅 FP32 GDN |26|0.00287|
| 关闭SageAttention2 |23|0.00283|
| BF16 attention |22|0.00275|
| W8 QKV中间16层 |18|0.00218|
| W8 down |19|0.00241|
| W8 QKV所有层 |14|0.00193|
| W8 QKV前后各8层 |10|0.00204|
| W8 QKV+down |8|0.00149|
| BF16 projection+BF16 head正控制 |9|0.00100|

上游结论是该具体 B1 门的主要误差来自投影W6组合，恢复FP32 GDN不能解决所有缺陷，并非所有模型均如此；BF16正控制仍有9个miss，说明存在其它因素。作者门是每一个 group top1≥98.40% 且 mean KL≤0.005，L40S s32_810 50/3072不匹配⇒98.3724%，即使平均指标好也 FAIL。Stage31/32 held back。Stage38的基线与GDN候选另有7/7通过，不能以不同候选替代。

### 6.2 用户已有 v562、QX 的意义

用户本就有 QX5 对专家精度分层，v562 Z10质量 +3.1pp（宽松）与 +2.7pp（保守CI跨0）且 wall/success较慢，不将它部署为默认。此次应复用同一权重评估、固定 seed、真实工具任务、每成功任务秒数，**增加组内 miss 归因及交互，不重新从榜单找一个“高分量化”直接替换**。

若 Qwen4 既有 W6/Q6 是否存在类似现象，必须根据当前配置的实际矩阵类型（多份混合Q6、Q8、IQ、overlay），而非名字映射。NemoChonk 原生 GDP3、DSA、router、routed up/down（2 matrices，squared ReLU，3 stream residual）、共享/稠密/head与 MTP 区别显著；先跑官方 reference 与同一已量化后端 parity，否则无法区分模型量化损失和 kernel实现错误。既有 Mistral Preview模型量化质量报告只是外部测试，不等于用户任务/4090结果。

### 6.3 可执行质量诊断协议

同一组固定任务和**同一 teacher-forced continuation token 序列/位置**。输入记录匿名 fixture ID、model/base/SHA、实际 token ids哈希、采样模式、精度、请求切分、窗口长度、MTP模式、cache/前缀状态。避免每个 variant自由生成不同答案再对齐位置；自由生成真实任务另作后续质量门，而非被 teacher forced结果代替。

三个独立维度：
1. **模型自身量化损失**：权重身份固定的高精度可用参考，对目标 GGUF 量化；若用户4090无法加载完整BF16，使用经过认可的离线参考或已存输出，明确来源；别将不同 tokenizer/reference 拼接。
2. **本地 backend 实现损失**：同一 canonical GGUF，黑盒参考引擎与 Astral；tensor转换、精确路由、GDP/DSA/normalize/scale/conv/GPU状态一致，不能改变模型能力目标。
3. **行块/推测/上下文状态损失**：同一后端同一权重，cold one-shot vs 不同 prefill splits、prefix hit、decode/verify accept/reject/settle；验证状态和输出的一致，而不只比较 embedding 或 PPL。

建议最小分组（先 CPU/短参考，资源允许才进入真模型）：
- A 固定现用，B仅 input projection恢复较高精度；C仅 routed/down恢复；D仅 state参考；E仅 head参考；F仅 router/关键归约参考；G 根据已见信号做 B+C 的组合。Nemo另列 GDP Householder/decay/conv，固定 A3/A7B实际shape。
- 恢复组仅在**相同权重来源**、同投影可表示、同架构的情况下实施。不能借不同模型或改变量化表造成混淆。
- 先仅固定层/模块的 CPU replay或已导出 logits，不需要把完整IQ3和BF16两份权重同时驻GPU；选择最小样本总量，记录资源预算。不自动下载巨大BF16资产。
- 记录 top1 flips、ΔNLL、KL分布（mean、P95、max、worst1%）、router top10/排序、expert output、state drift、采样 margin、长上下文检索和工具失败类型。若平均KL改善却少数真实任务明显降低，继续判 FAIL。
- 同一 held-out split、每组固定门和配对检验。不能根据结果临时删题、重选 seed或放宽阈值；若需改合同，另立实验，旧结果保留。
- 进入真实任务时 use user default xhigh / Nemo官方max（记录两者不等价），用已有 TaskBench paired success/wall/success、失败/超时全计。无质量降级，不能用高 tok/s换低完成率。

### 6.4 量化分组与等显存预算

本计划不是简单加精度。对 Nemo 目标3BPW IQ3_XXS 已核实34.4675GiB canonical file，其中 expert banks30.4922GiB；目标CPU RAM+GPU hot cache。提高热点专家精度会改变每个 expert pair 实际大小、cache slot数量、byte hit、H2D压力，不能先挑 hotter专家加精度然后把性能损失藏在cache统计里。

若 GL-03 证明某组重要，再做 GL-04 **等字节对照**：同模型底座、canonical精度、固定 host/GPU预算，先 by-layer/module error × actual bytes 排序，在指定预算下分配精度，报告 GPU hot-cache capacity变化与质量 Pareto。与先前 Z10、MultiFloat/OptiQ 等文档复用，不开新量化工具体系。只有稳定提升真实任务质量或同质量的 end-to-end性能门才进入进一步探索，未达用户质量门时不部署。

## 7. 低秩状态日志：数学上有趣，实际优先级低

### 7.1 上游不是无损的状态共享，也不是不读状态

[backbone.py L480–503](https://github.com/vishal88736/qwen35-gdn-cuda/blob/04cc639c38e9745bdb4e533f3557939e0b0fd367/my_submission/backbone.py#L480-L503)：仅 B≥32 使用 FP12 锚点、32步FP16 k/u logs、FP32累计g、全batch共享win_pos。B<32保留FP16 recurrent matrix。引用 [s0_fp10_win32.cu L275–325](https://github.com/vishal88736/qwen35-gdn-cuda/blob/04cc639c38e9745bdb4e533f3557939e0b0fd367/my_submission/s0_fp10_win32.cu#L275-L325)、[L403–445](https://github.com/vishal88736/qwen35-gdn-cuda/blob/04cc639c38e9745bdb4e533f3557939e0b0fd367/my_submission/s0_fp10_win32.cu#L403-L445)。关键逻辑每步仍读取压缩S0并加历史低秩修正；在窗口最后一位用半精度乘法/FP32累加形成更新并重新压缩。不是使用单个共享 KV，也不是32步不访问任何大状态。共享窗口索引、量化和重排不满足用户会话独立 epoch、MTP短接受、不定长验证的现行语义。

经典 GDN 的简化数学表达（矩阵按K×V，标量衰减d）：

```text
U_t = d_t S_{t-1}
delta_t = beta_t (v_t - U_t^T k_t)
S_t = U_t + k_t delta_t^T

S_t = (d_1 ... d_t) S_0
      + sum_{j=1..t} (d_{j+1}...d_t) k_j delta_j^T
```

数学实数上可展开为 anchor乘累计衰减 + 低秩和。但有限精度中，逐步 decay、dot、FMA累加顺序与一次性 product、矩阵乘合并不同；即使全部FP32也不保证逐位。u/delta 随此前状态变化，不能拿替代状态重算后声称是相同原 trajectory。长序列、quantized anchor 重复 flush、small decay累乘等会放大漂移。Nemo GDP3带3 Householder矩阵，不能直接用上式；需要原生 GDP state equation 与变换顺序另行证明。

### 7.2 用户已有 lazy commit 是不同、且质量较安全的事务方案

[lazy.rs L7–12](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L7-L12) 定义 verify 自身行不覆盖正式 recurrent state；commit记录保留多少 accepted rows；下次 verify 先按原F32顺序重放保留行并写正式状态；settle 时确保可见。旧 [rows.cuh L286–338](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/rows.cuh#L286-L338) 已把<=8+8行的 old/new 覆盖，按 row/epoch 决定提交前缀。其优点是同原顺序，拒绝的候选不污染 state。上游低秩 log是物理近似重建，不能替代这一正确性合同。

### 7.3 状态显存账与真实收益条件

Qwen4一会话 FP32 state矩阵 60MiB，保持每个 V head 自己的 K/u logs 的模拟计算：
```text
layers 30, Hv=32, K=128, V=128
fp32 anchor = 30*32*128*128*4 = 60MiB
fp12 anchor = fp32 anchor * (12/32) = 22.5MiB
FP16 log W32 = 30*32*32*(128+128)*2 = 15MiB
FP32 g W32 = 30*32*32*4 ≈0.1172MiB
each head exp metadata (~1byte) ≈0.00092MiB
total ≈37.618MiB; saves ≈22.382MiB per session
```
如果能够精确共享 GQA key log（16K heads/32V，衰减/归约合同仍要验证），额外可少3.75MiB，但这并非已实现或已证明，不能将 key head数直接均摊。真正 allocator/packed metadata/对齐/conv/MTP/双份read/write state是另账；GDN容量固定，不随130/200K窗口线性增长。

| 方案 | 仅 state/log占用（理论） | 意义 |
|---|---:|---|
| 当前 FP32矩阵 |60MiB | 用户质量基线 |
| FP12+W32 FP16日志 |约37.62MiB | 约省22.38MiB，精度高风险 |
| FP32 anchor+W4 FP32 logs |约63.77MiB | **新增**约3.77MiB，CPU数学研究，不是省显存 |
| FP32 anchor+W8 FP32 logs |约67.53MiB | 新增约7.53MiB；看重写频率/并发而不是容量 |

上游 Stage38 把32-step窗口缩到16，在L40S B32/B64分别约0.9%/1.9%的端到端收益；在首次flush前 k<16 相同，k16–31新增6个错误、k32–95又新增4个；s32_810为50/3072错，没有过门。这强烈支持「误差主要在压缩锚点合并边界附近单独观察」的验证方法。1/3 session 不是B32；当前用户极少需要大batch。不能以这个结果预测小batch变快。真实上限仅局部状态IO和宽 verify；额外历史读取、MMA合并和回滚成本可能反而增加。

### 7.4 CPU-only 可证伪实验：数学等价≠逐位一致

下面是一个**简化标量**的浮点重排演示，不模拟完整 GDN FMA/归约或实际模型误差。用 Python 标准库构造已冻结的 decay/key/update 值，比较逐步 FP32舍入与乘积展开后一次舍入。它说明只从代数式证明不能承诺 bitwise；完整模型仍需FMA顺序、矩阵状态、rows等合同。

```python
import struct, random, math
def f32(x):
    return struct.unpack("f",struct.pack("f",x))[0]

rng = random.Random(1202)
for n in [4,8]:
    mismatch=0
    for _ in range(256):
        s0=f32(rng.uniform(-1,1))
        g=[f32(rng.uniform(.5,1)) for i in range(n)]
        k=[f32(rng.uniform(-1,1)) for i in range(n)]
        u=[f32(rng.uniform(-1,1)) for i in range(n)]
        s=s0
        for a,b,c in zip(g,k,u):
            s=f32(f32(a*s)+f32(b*c))
        grouped=f32(math.prod(g)*s0+sum(
            math.prod(g[j+1:])*k[j]*u[j] for j in range(n)))
        mismatch += (s!=grouped)
    print(n,mismatch)
```

**本次仅在独立控制机运行这一合成数学例子：** W=4，256个标量例143个不同；W=8，133个不同。不是实际Qwen4误差率、不是 CUDA FMA结果，也不代表准确率差。它只验证 reassociation 可改变float值，故必须把 GL-05 建成独立有损/无损两条候选：
- 对真实导出FP32 hooks 的固定 prepared q/k/v/beta/g 和原state，FP64数学参考先检查公式；重新按旧FP32顺序 replay 对照，才讨论是否能减少物理写入。
- W=1负/正控制；W4/W8（16/32仅远期），按位置画 ΔS相对误差、Δlogits、KL、top1 margin；在 flush前后、边界 C-1/C/C+1、chunk割断/回滚处分别分组。采样/长上下文与真任务门绝不只看mean。
- 事务：一次只提交 accepted prefix；abort read snapshot，reject 后回到相同state/conv/KV/index，EOS提前退出 settle；支持分块、前缀复用、park/restore、owner epoch、不同 graph shape、主+2子隔离。任何 stale anchor或 unaccepted delta 可见即失败。
- 不在 GPU 端直接实现 FP12。若保持原 FMA 和具体顺序做不到逐位，不得冒充无损 A 类；另立质量实验、先测代数/log误差与真实质量。相对现有 lazy没有足够IO/key replay上界，直接停止。


## 8. L2 提示的可执行实验矩阵与测量纪律

| Arm | 改动 | 首次验证范围 | 目标 |
|---|---|---|---|
| A | 实际旧kernel、AHEAD不变 | 所有 | 参考 |
| B | 仅 GDN recurrent matrix load/store 局部evict_last | active lazy verify/recur | 判断state cache |
| C | 仅 GDN conv history 的局部evict_last | 同形状 | 独立测短历史 |
| D | B+C | B或C已有效再做 | 观察cache竞争 |
| E | hint fraction 0.25/0.5/1.0 | B有效而多会话退化时 | 寻找合理权重 |

B/C无信号不扫E。只改变缓存提示，不混入load位宽、并行归约或算术变化。所有 arms同构建的old/new symbol，flag=0旧机器码不变；切换capture，不复用错function handle。微基准模拟当前16K/32V×128 recurrent state，L2-hot与模拟实际权重stream cold、相同工作量和输出；固定线程、block/grid、初态，≥32批交错，避免小矩阵反复读全进L2的虚高。真实服务用现有 AHEAD，绝不关它或降低cache容量来制造收益。

**正确性 fixture**：
- kept/new r=0/1/2/4/8和最大合法组合、GQA head group、实际stride/padding/alignment、正常/微小/大幅state、尾/空slot；
- 逐位 raw output、state和conv，repeated rounds、prefix切分、cold/warm、MTP/DFlash或普通、部分accept/全部reject、EOS、取消、settle、park/restore、多独立session。hint不改变数学，任何数值不一致都不得归为正常提示噪声。
- 不一致检查地址、inline asm约束与内存ordering、slot/epoch、图捕获，不能把eviction hint当同步。v563自检与102/102为已知参照，必须新构建复验。

**真实模型阶段，仅已批准窗口**：
- 固定 Qwen4 现有 baseline、AHEAD、专家、ctx、batch/slots、实际权重、sampling seed/draft。8K、32K快筛，131072/204800长窗；cold prefill和prefix-hit分开，plain/spec分开，verify widths1/4/8及实际窄宽2/3。
- 单主、1主+2短子，走现有真实服务；区分排队和GPU并行、独立状态与多row verify，测park/restore。
- A/A先估噪声，5对以上APPA/ABBA正式组；microbench≥32批；请求/任务为统计单位。主指标提前固定（代表性spec round 或 wall/success），小候选建议净省≥0.07ms/轮或预写阶段门、CI排除零，多会话/P95非劣；整包真实≥3%才宣称工程收益。约1%若可复现，可作无损合并批次储备，低于噪声或CI跨0即 NO_GO。
- 质量第一：固定输出和MTPaccept/rollback、合法工具调用、真任务成功率，禁止改量化/上下文/seed来换分。
- TTFT、TPOT P50/P95、round ms/accepted token、GPU union、L2 sectors、DRAM实际 bytes、AHEAD overlap、peak/idle VRAM、park恢复；Nemo再加PCIe暴露等待。复用已交付 CUDA-Execution-Path-SM89-Qwen4-NemoChonk-Diagnostics-Exploration.md 的 WALL/TRACE/COUNTER/STATIC 四账。旧v472 ncu隔离8.96ms/4.41GB vs 真4.29ms是串行重放失真的反例。
- 过去 ncu 权限限制不绕过；不改driver、不sudo、无counter标UNKNOWN，仅合法 CUPTI/Nsight和CUDA events/no-profile。

**只读静态预检模板**（FATBIN为已授权的实际构建资产）：

```bash
set -eu
: "${FATBIN:?set actual audited module path}"
mkdir -p evidence
sha256sum "$FATBIN" > evidence/module.sha256
cuobjdump --dump-resource-usage "$FATBIN" > evidence/resource.txt
cuobjdump --dump-sass "$FATBIN" > evidence/sass.txt
nvcc --version > evidence/toolchain.txt
# ncu --query-metrics # 必须在合法获批窗口
```

新旧SM89符号分别确认SASS、reg/shared、load/store generation。PTX提示不保证硬件行为/资源不变；actual SASS+fixture为证。上述命令本次未跑用户4090。

## 9. 后续任务票：7个工作包

### GL-00（P0，零GPU）：版本/静态候选与既有实验去重

冻结实际main、台账、binary、cubin、资产、shape/phase dispatch和state/conv ownership；确认GDN active路径未使用evict_last且与现有AHEAD分开。查 R8V/R16/R8U5、L3、SASS和RA/HA、state及KV历史，无同类重复。若新版已经同类实现，复用真实回执、取消新改造。交付identity.json、eligible_kernel_and_states.csv、existing_receipts.md和license_check.md。证据不可访问明确BLOCKED。

### GL-01（P0条件）：无损SM89局部cache提示原型

独立分支、新symbol实现§5.2/§8 A/B/C；只active row kernel、对应读取/accepted-write。原运算、地址、访存类型不动，unsupported shape/arch/alignment fallback。编译检查 SASS；若模板改变非候选机器码、无法独立控制hint或引入错误，停止。先CPU/fixture，再仅获批短窗口GPU单核；≥32批同初态microbench，hot/cold；保持原AHEAD。交付 old/new SASS、resource、bitwise fixture、microbench.csv、decision。无信号不进入GL-02。

### GL-02（P1条件）：Qwen4服务与并发因果验收

GL-01有实际信号且逐位通过才执行。复用§8真实服务；wall无探针、trace仅归因。长context、主+两子、park/restore、窄/宽verify同优先级。回退flag=0、旧symbol、重新capture；小幅稳定收益只纳入以后批准批次，不宣称上线。交付 A/A, APPA raw、wall/bytes/trace与task质量、rollback receipt。不到门 NO_GO。

### GL-03（P0方法）：分组件 held-out 质量归因

从现有合法固定任务/日志开始，同量化backend parity与量化损失分开。按§6 A–G分组恢复，缺BF16/FP32参考明确缺失、用已有合法小fixture/CPU数学，不额外下载整模型或换现用权重。输出 paired_positions.jsonl、component_error.csv、failure_ledger.md、train/dev/holdout hash，同位置和seed、worst-case及真实task。若 v562/Z10 已覆盖某问题直接引用，不重复GPU。

### GL-04（P1条件）：质量有信号后的等字节精度分配

GL-03得到可重复误差来源且有更优候选才启动。固定 host/GPU及cache bytes，用真实weight header的group/layer尺寸算extra bytes、吞吐、byte hit变化。Qwen4仍以@3/Z10为固定基线；Nemo3.0BPW IQ3_XXS与必要时2.75备选独立报告；高精度 reference不保留全量额外GPU副本。量化/性能、逐任务正确性同时衡量，复用NC质量优先。无同显存/同模型 Pareto提升，停止。

### GL-05（P2，CPU储备）：低秩日志与flush边界证伪

仅§7.4 的W4/W8数学 fixture与真实已有记录重放，参考逐步F32 bitwise replay、FP64展开、误差对照；按flush前后、window边界和accept prefix评估。若state/conv/epoch/回滚不成立或算术重排超门，立即停止。真正物理写回收益先估上界，W16/32/FP12不立新GPU或训练任务。任何后续GPU候选单独申请及冻结严格合同。

### GL-06（P1，随 NC）：NemoChonk 原生GDP局部hint/精度门

前置 NC-01/02 native FP32 parity、NC-03/04精确hot-cache和130–200K稳定，MTP需NC-05。按官方GDP Householder和其它数学，绝不套GDN低秩公式。矩阵24MiB较小，整体byte/PCIe可能掩盖收益；先证真实GPU timeline与H2D暴露等待。原生state hint / conv hint单独，expert预取、cache预算、CPU share和staging固定。131072/204800总窗真实 input含模板，保留2048生成，native MTP off/on分组，accept/reject/rollbacks，同真实Agent max和质量门、P95、wall/success，随NC做2小时真实任务稳定。交付NC checkpoint旁GL回执。无性能/质量信号不打断原生正确+hot-cache主线。

## 10. 完整验收表（34项）

所有新GPU/模型工作NOT_RUN，实际run_id/raw evidence才可判PASS/NO_GO/BLOCKED。仅§7.4简化数学演示已运行。质量不降硬门，不用缩窗、删KV、换模型或近似专家换提升。

| ID | 工作包 | 检查 |
|---|---|---|
| GL-G01 | GL-00 | [ ] 固定仓库/台账/actual binary+model SHA+SM89 arch |
| GL-G02 | GL-00 | [ ] 真正active GDN shape/符号与state ownership |
| GL-G03 | GL-00 | [ ] AHEAD、R8V/R16/R8U5、SASS和lazy commit去重 |
| GL-G04 | GL-00 | [ ] 上游无许可，独立实现，固定公开PTX规范 |
| GL-G05 | GL-01 | [ ] 默认0，不改全局L2、driver、系统 |
| GL-G06 | GL-01 | [ ] old/untargeted SASS、新candidate实际hint证据 |
| GL-G07 | GL-01 | [ ] ordering/地址/范围等价，不用discard或nc处理mutable state |
| GL-G08 | GL-01 | [ ] 所有合法kept/new widths逐位state/conv/output |
| GL-G09 | GL-01 | [ ] actualreg/shared/spill、不支持shape fallback |
| GL-G10 | GL-01 | [ ] state/conv分臂、hot/cold microbench≥32组公平 |
| GL-G11 | GL-02 | [ ] A/A噪声与无探针APPA≥5对，真实dispatch |
| GL-G12 | GL-02 | [ ] 8K/32K/131K/200K cold/warm分别报告 |
| GL-G13 | GL-02 | [ ] plain/spec committed token、verify1/4/8与真任务 |
| GL-G14 | GL-02 | [ ] 主+两子和park/restore无尾延迟退化 |
| GL-G15 | GL-02 | [ ] AHEAD、DRAM/L2分账，权限缺失标UNKNOWN |
| GL-G16 | GL-02 | [ ] MTP/DFlashreject、部分accept、EOS、取消、settle逐位 |
| GL-G17 | GL-02 | [ ] 102/102及长prefix、质量、新自检通过 |
| GL-G18 | GL-02 | [ ] 预写收益门（小项0.07ms/整包3%）且可信，否则停 |
| GL-G19 | GL-02 | [ ] flag/binary/graph rollback，未批准不部署 |
| GL-G20 | GL-03 | [ ] 同teacher-forced positions、holdout hash/seed/model |
| GL-G21 | GL-03 | [ ] 模型、backend、状态切分损失分开归因 |
| GL-G22 | GL-03 | [ ] input/down/state/head/router/attention独立消融 |
| GL-G23 | GL-03 | [ ] 每组KL/tail/miss/route/工具失败保留 |
| GL-G24 | GL-04 | [ ] 同host/VRAM/cache预算，真实quant及extra bytes |
| GL-G25 | GL-04 | [ ] 真任务成功率、wall/success、长能力非劣且优于基线 |
| GL-G26 | GL-05 | [ ] FP64公式参考、W1/4/8、旧F32顺序baseline |
| GL-G27 | GL-05 | [ ] flush前后/边界/error累积，重排不冒充无损 |
| GL-G28 | GL-05 | [ ] partial/reject/EOS/park/epoch无stale state |
| GL-G29 | GL-05 | [ ] 60MiB vsanchor+log资源账、有足够收益才提GPU |
| GL-G30 | GL-06 | [ ] GDP3原生数学/state parity通过NC，非GDN公式 |
| GL-G31 | GL-06 | [ ] 131072/204800总窗、不缩水/恶化KV、同资产预算 |
| GL-G32 | GL-06 | [ ] 异构H2D bytes/暴露等待与hint分别归因 |
| GL-G33 | GL-06 | [ ] nativeMTP off/on、accept/rollback、真任务和2h稳定 |
| GL-G34 | GL-06 | [ ] 收益/质量/回滚通过才审阅部署，不影响NC主线 |

## 11. 交付文件、工程预算与最终建议

建议独立目录（命名提案，不是用户已存在的任务号）：
```text
research/gdn-locality-precision/
  README.md / rules.json / manifest.sha256
  GL00/ identity.json dispatch.csv source_license.md
  GL01/ fatbin_hashes.json sass/ resource.txt bitwise.csv microbench.csv
  GL02/ pair_matrix.json timings.jsonl activity/ task_quality.json rollback.json
  GL03/ frozen_positions.jsonl component_ablation.csv tail_errors.json
  GL04/ budget.csv measured_pareto.csv decisions.md
  GL05/ fp32_reference.py tests/ flush_boundary.csv state_txn.json
  GL06/ native_gdp_identity.json nc_run_links.json bytes_wait.csv quality.json
  verdict.md
```
记录sha、工具链、原始回执、flag及判定。全部拒绝项保留原因、不改旧原始数据，获批实验后才执行和提PR。

| 阶段 | 建议净工程预算（非承诺） | 决策 |
|---|---|---|
| GL-00 | 0.5天内控制机 | 有新active symbol且未实现才继续 |
| GL-01/02 | 0.5–1.5天原型/测试，短GPU窗口再扩大 | 无损+明确收益，小项可留。弱信号停止 |
| GL-03 | 已有数据约0.5天方法/脚本增量 | 与NC、现有质量门共用 |
| GL-04 | 条件1–2天及模型测量 | 真质量信号、等字节Pareto才开始 |
| GL-05 | 0.5–1天CPU/离线 | 保持研究，不做默认部署 |
| GL-06 | 随NC实施，额外0.5–1个小窗口 | GDP正确和130–200K优先 |

**最终决策：** 真正的新起点就是 kernel-local L2 eviction hint。先看无损缓存策略是否抵消权重 AHEAD、多会话竞争，以同质量、长context和真实wall证明价值。其次把 component held-out ablation 与 flush boundary 诊断纳入已有质量流程，使 NemoChonk 95B的量化选择可解释。延迟低秩日志保留CPU技术储备，区分真实数学、FP32舍入、FP12锚点、事务可见性；不为每会话22MiB假想节省牺牲质量。本文件不影响现有主线、配置、权重或生产。
