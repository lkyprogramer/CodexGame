# JetBrains-Hardware/Strata 源码专项审计与 RTX 4090 独立后续探索方案

**日期：2026-12-24 | 版本：1.0 | 状态：只读研究、待实验，不是生产变更申请**

## 0. 执行摘要：应当借鉴什么

本报告以用户提供的 `Pasted text(4).txt` 初步结论为输入，结合三个并行 GPT-6.2 Astra Max 专项审计（CUDA/算子、状态与内存调度、血缘与质量/部署），以及公开 GitHub 固定提交、Mac 本地台账复查。结论不是以 Strata 替换 Astral，也不是把已有优化重新做一遍，而是按当前 Qwen4 生产状态和 Inkling R2 研究状态分别设计小规模实验。未在 4090 启动模型、编译或运行任何候选，因此文中所有预估、阈值、预算均不是实测结果。

**最值得优先验证的三项：**

1. **Qwen4 Draft/Target 共享已有 hybrid head 的 Q8_0 子矩阵**：现代码明确将已经在 GPU 上的 65,536×2,048 权重复制为第二个矩阵。只读共享而不改计算、行序和采样，可消除约 136 MiB 冗余副本（以实际分配验证）；这比追逐 SM120 内核更确定。主要收益是容量与加载路径，不承诺直接提速。
2. **SM89 GDN 局部融合与 QSA gated-merge 收敛**：Fork 提供了有价值的布局、协作与调度实例；但其默认路径、量化格式与 C3 合批的状态边界不同。仅在相同数据类型和顺序下重测局部瓶颈，先用时间线筛选潜力，不重启全模型 megakernel 或复做已合并 Q6 MMA。
3. **Inkling KVQ 分层精度的独立 R2/R3 研究**：利用全量 canonical FP8 主机备份 + 历史低比特 code-domain attention + FP8 热点/尾部；可释放约 GiB 级 VRAM，但需支付主机备份、codec 拟合、扫描与 miss 代价，且有损。结合 v505 C32 R2 的正向结果，在真正需要额外上下文或多会话时先做质量/成本 oracle，再决定是否写 CUDA。不能直接套进 Qwen4 的 QSA sparse attention。

其次：把 fork 最新的异步 shadow 生命周期修复转化为本引擎 C2/C3 状态迁移的极端取消/并发测试；若未来主会话 + 2/3 长子会话容量不足，再考虑精确 host KV gather 的跨层早读；DSpark 先用已有 Q8_0+FP16 ring 的版本验证 8192 截窗的真实接受率 ROI；仅在模型放不下时考虑 Experten/KV 弹性借贷。所有路线都需独立开关、可回滚、与已通过的 C3 及 C32 阶段相互隔离。

## 1. 审计对象及版本身份

| 对象 | 固定版本 | 说明 |
|---|---|---|
| JetBrains fork | [0385cd90ced2](https://github.com/JetBrains-Hardware/Strata/tree/0385cd90ced2c14380711f66916cf59e5f7c157d) | 2026-12-17，最新提交修复 RAM 映射生命周期 |
| Strata 上游 | [b931c3063458](https://github.com/Niko1221/Strata/tree/b931c30634583e5db46bb8ef95433b13d588c249) | 2026-12-23，0.2.41，engine 0.1.93 |
| 共同祖先 | [3f72fa282604](https://github.com/Niko1221/Strata/commit/3f72fa282604d2405e00a73c928c5076bc0c0df0) | 共同基线；三点 compare 114 ahead / 1761 behind、fork 侧 140 文件改变 |
| 用户引擎 | [ef90d89626d8](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1) | public main Dec23，v503 部署身份 |
| 用户台账 | [cad6f5be75ca](https://github.com/lkyprogramer/CodexGame/tree/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger) | 4090-report / v3.0.505，Dec24 |
| 本机 Mac checkout | 45822e93a88840836e6d11f1c495e8bad0ad3269 | Dec19，远端比较确认落后 82 提交，本地未获取最新 PR，**不作为最新源码基线**；本地台账与远端相同 |

证据：[固定三点比较](https://github.com/Niko1221/Strata/compare/b931c30634583e5db46bb8ef95433b13d588c249...JetBrains-Hardware:Strata:0385cd90ced2c14380711f66916cf59e5f7c157d)、[release](https://github.com/JetBrains-Hardware/Strata/releases/tag/junie-0385cd90c)、[v503 部署回执](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md)。

公开 GitHub REST 动态查询得到以上 HEAD。本机 checkout 不含 ef90 这个对象，未执行 git fetch/pull/reset；新版本以公开固定树为准，旧 Mac 仅用于同一台账的读对照。分叉的 114 个提交独有不等于原版新增 114 个优化，部分继承共同祖先、部分 cherry-pick 或第三方移植、也有上游此后独立实现。不得用两个最新 HEAD 的总吞吐差直接归因。若以后复现，至少做 A=共同祖先、B=fork、C=当前 upstream、D=Astral v503（保证同权重/任务时）；只有 A→B 且单独关闭具体 flag 的对照才能判定贡献。

## 2. 对初稿逐项核验和重新排序

| 初稿方向 | 源码审查结论 | 本项目真实优先级 |
|---|---|---|
| KVQ+FP8 精确分层 | 确有独立 Inkling 改造；精确指相对于 canonical FP8 的缓存副本，不是最终 logits 精确；单槽 | P1：Inkling 容量/质量研究，先离线；不进入 Qwen4 C3 |
| Elastic Expert Pool，26.5→129.7 | 真提交，实际仅接通既有 elastic pool 的 GGUF tier 路径。题名未提供硬件、量化、原始日志；不代表 4090 全驻留收益 | P2：容量触发器，不作为主线加速 |
| sm_89 dense_tc/mid_chain/gdn_window/qsa_par3 | 真移植有 Ada 编译路径，但多为 Basalt lineage；量化和 C3 row contract 不相同 | P1：局部等价融合先定位，dense_tc 不直接移植 |
| 3080 异步预取 + shadow | 3080 是旧 Qwen3.8-Flash-Next 双卡实验，文档三方相同；新 Qwen4 earlyPF 和 Inkling KVQ 是另外的机制 | P0：迁移生命周期测试；P2：容量实际阻塞时才做早读 |
| DSpark Q8ROW / global ring | 本地草稿已 Q8_0、local ring、FP16，DFlash2 是本来就滑窗；global 截短才是新增假设 | P1/P2：先同轨迹测 8192/16384/32768；不重做已完成事项 |
| Qwen4 bundle | 原生 GGUF 资产打包的分离/校验可借鉴，对 hot runtime 没有直接贡献 | P2：只做模型资产合同检测和内存审计 |
| 初稿未突出 Draft Head 共享 | **确认本地当前存在独立副本**，Fork 提供了零副本思路 | P0：最明确的低风险新增方向 |

### 2.1 版本、版权和发布

Fork root MIT；用户引擎 Apache-2.0。可使用 MIT 许可覆盖的实现，但应保留对应作者版权、完整 MIT 条款和出处；局部 root MIT 不自动覆盖模型权重、二进制依赖、模型许可。优先实现与现有 API/数据格式一致的独立小改动，不把第三方二进制复制到生产。公开 notices：

- [Basalt](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/notices/BASALT-MIT.txt)：dense_tc、GDN window/mid-chain、QSA parallel、prefill loan 等；Basalt v0.7.2 c696074a 的来源。
- [strata-nvfp4](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/notices/STRATA-NVFP4-MIT.txt)：HC8、dense slab、AdaptWorker；HC8 另溯 Basalt。
- [Upstream PRs](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/notices/UPSTREAM-PRS-MIT.txt)：#7993、8516、8527、9141、9160、9187、9204、9292；API 查 #9141 已合并，其余七个在查询时 closed 且未以该 PR merge。不能由此证明同类技术未通过其他提交进入 upstream。
- [MIT root](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/LICENSE)。Fork 发布 `junie-0385cd90c` 内部 Qwen 引擎 0.1.77、Inkling 0.1.74；Linux/Windows x64/arm64 构建，含真实 SM89 编译产物，但并非所有内核都可在 SM89 运行。PDL、cluster/TMA、原生 NVFP4 Tensor Core 等仍受架构约束。不能把面向 JetBrains 的 fork 名称解释为所有算法原创或上游全量增强。

## 3. 现有引擎和真实问题基线（禁止拿旧版对比）

硬件：RTX 4090 Ada SM89、24GB VRAM（24564 MiB 可见）、Xeon Silver 4216 16C/32T、62.5 GiB RAM、PCIe Gen3×16；已有实测 pinned H2D 约 8.1 GB/s。显存按适用工作负载使用，不强制保留 4 GiB；GPU/驱动/温度/工作空间峰值应作为安全边界。不是 H100/GB200/5090/Windows WDDM。

### 3.1 Qwen4 生产

模型：Qwen4-35B-A3B GSQ-RCO 混合专家，约 12.22 GiB 专家常驻，Q6/Q8 dense、BF16 敏感 HC/attention 路径、hybrid LM head 65,536 Q8_0＋其余 NVFP4、主机 FP8 PLE；10 个 QSA global 层，2 个 KV head×256、4 Q indexer heads×128，FP8 KV+每行 f32 scales，4-token pooled index，top512 blocks + 0–3 tail。最大服务上下文约 206,848；chat 与 responses；Pi xhigh。v503 与 v500 同配置，22 PR 合并已验收。v503 HTTP12/12、真实客户端14步、selftest877/877，idle 剩余1557 MiB；并发恢复一次 687ms、根因未通过绝对时间证实（不能宣称单次 stall 因果）。全专家常驻不是 12/16GB 频繁换专家情形。

当前真正的 P0 服务基线是 C3a 已投产，不再是串行 FIFO：最大 **8 个总 verify rows**（不是每个用户 8）；跨会话 row map、lazy draft、candidate ahead，目标 verify 兼顾主 session；C3b >8 已结案。单主200K约247 tok/s，1/2/3 后台约224/200/202（约91/81/82%）；旧 C2 是63–65%量级。聚合增益约1.108/1.305，未达1.2/1.4的原始吞吐目标但前台满意；真实会话 174 条 −17.7% ms/token，另 Pi 重放102的 −3.6% 区间跨0（不是普适17.7%）。质量183/208保持；抽样路径按采样分布协议，不能误称固定 seed 每次都相同。v505 不改生产，只增加 A100 研究档案。

| Verify 总行数 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C0 参考耗时 ms |4.40|5.38|6.11|6.48|6.85|7.27|7.64|8.02|

9 行走 prefill-route 切换而非已证实 spill；16行曾12.61ms、综合权衡未过 C3b。W59 8K plain 服务4.285–4.392ms，200K4.849ms，窗口63带主机 argmax 的数字不是服务速度。W475 同卡 NInfer 分解：图内 GPU 差 +359µs，HC +197.5、dense/shared +144.5、GDN +100.6、专家 +36.5、QSA +28.7、head −46.6、router −39.6。HC Q8 与 prefill/质量联合变体已做过；Q6 窄矩阵四段 cp.async pipeline 已投入使用，W56–58 搬运/寄存器变体有 NO_GO。历史 994 kernel/step 和 0.7ms 间隙不能用于估算新 persistent：W63 图内 GPU 联集实际空档约75µs，0.64ms 主机 argmax 不属于图内可融合时长。L3 persistent 屏障已被微基准否证。

台账入口：[07_tasks](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L3480-L3547)、[C3 gate](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv3_20261222/README.md)、[v500](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv3_deploy_20261223/README.md)。固定所有生产身份（含私有草稿 hash，不读取训练语料或留存对话）。

### 3.2 Inkling 当前研究

24 物理层，R3 执行 48 visits，core 6..17 权重共享但各 pass 动态状态独立；8 个全局 visit，8 KV heads×128；本地 T44 全局 cache E4M3+fp32 scale、SWA ring；DSpark tap `[5,23,41,48]` 基于 visit，不是 physical index。A4 T32 R1/R2/R3 plain272.7/184.5/139.3 tok/s，DSpark200.2（历史参照，同一 checkpoint）；A1 T53 200K FP8 plain84.5/DFlash2 181.4/DSpark138.3，不能用其它量化或数据直接比较。T34 shallow self-spec 未有净收益；R17 A1 把 R2 KV+conv 替 R3，KL .028/.0621/.0636 失败，A4 短档容差过不等于 A1；T44、K18 已完成 FP8 和多行读取优化，K22/K23 等负结果必须保留。v505 新重要证据：[A100 handoff](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)：C32 R3→R2 控制器蒸馏闭合95.4%，迁 Mini 闭合87.1%（尚需更全面任务确认）；R2-DFlash2 tap `[5,17,29,36]` OOD raw 有收益、selector overfit；D5 fake INT8+H128+protect P1 的 KL 改善不是实际 integer kernel 证明。KVQ 必须单独验证 R2/R3，不能一边新 adapter、一边改变 KV 再把收益归因于某一项。


## 4. 性能宣传审计：这些数字不能外推多少

原始 [JetBrains 官方说明](https://blog.jetbrains.com/junie/2026/12/qwen4-35b-junie-local/)、[概览图](https://blog.jetbrains.com/wp-content/uploads/2026/12/image-49.png)、[Qwen4 4090 图](https://blog.jetbrains.com/wp-content/uploads/2026/12/image-59.png)、[Inkling 4090 图](https://blog.jetbrains.com/wp-content/uploads/2026/12/image-60.png)；[完整配置和 5090 消融原文](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/docs/KVQ_AND_EARLY_KV_PREFETCH.md)。审计确认报告主要是 Windows 4090 原生24GB及软件限制12/16GB，5 条真实 Junie 轨迹各两次，上限1024输出、thinking on；比较的是旧 Qwen upstream engine 0.1.79 / Inkling 0.1.81。另有许多 5090 PCIe5 WDDM 限显存的独立消融，不能混为一套数据。

| 来源、条件 | 作者自报 | 可得判断 |
|---|---|---|
| Qwen4 4090 24GB | 64K 约396 tok/s，350K 约332；350K 冷 prefill约8.2K tok/s（+29%） | 鉴于350K旧上游曲线约360–365 tok/s（读图近似），不能宣称原生24GB decode全面超上游。模型、prompt、spec、接受率不同，不能把396与本机247相除。 |
| Qwen4 4090 12GB 图 | Fork201 vs 默认上游+DFlash2 194、低RAM上游156 tok/s | +3.61% vs默认；+28.85% vs低RAM基线。宣传+29%并非所有上游/所有显存；350K主机内存18.7 vs默认22.7GiB。 |
| Qwen4 5090 16GB限制，UD-Q3_K_XL，五轮 growing prefix T5 | 544.7 tok/s，约6.88–7.17ms/window，3.91 token/轮、spec8 | 叠加 model/quant/drafter/vocab/分页/内核；不是单一融合增益，也非实际4090。 |
| Inkling 5090 16GB限额，76K，UD-Q3_K_XL | 原stock FP8 25.6，fork KVQ 113.8，fork+Ninnix96 DSpark159 tok/s | stock 448 experts host，而 KVQ 3072/3072 GPU，容量解除是大头；不能视为 dense attention 算子4.45×。 |
| Inkling 5090 同模型32GB full FP8 | 76K 155.0，300K114.5 tok/s；16GB KVQ 113.8/87.1 | 即使跨配置不能严格归因，也表明压缩不是免费提速：能驻留时 FP8 很强。 |
| Inkling 4090 概览 | 限16GB 17K225、384K122；限12GB110→69 | fork 长上下文容量有实证，但 3.7× 是对旧上游16GB低速，并非对用户已有200K T53。 |

质量：官方 Qwen TB2.1 66/88 vs FP8 55/88，私有任务57/100 vs57/100；Inkling 51/88 vs49/88。不是同一模型、同一后端、同样上下文/工具/样本的配对非劣证明。67 档权重构建及用于评测的轨迹集合也不等于每个版本都跑完整榜单。官方 FAQ 多请求并发仍在开发，不能把单会话数字直接用于 C3 的前台体验、聚合吞吐。

**最关键的反证**：Fork 官方 `junie-0385cd90c` 的 24+GB Qwen 推荐配置仍是 INT8 KV + `kv-resident 0` 全驻留、direct PLE、spec8；24+GB Inkling 默认 FP8 + chunk4096，不是 K2V1。12/16GB 限额才需要 KVQ / host streamed KV。当前 Qwen4 4090 可以常驻所有专家和200K上下文；因此将这些低卡救济措施当成默认加速是错误的。

## 5. P0：消除可证实的草稿冗余

### 5.1 JB00/JB01：共享现成 Q8_0 子矩阵（低风险首选）

**源证据**：Fork 手册 `STRATA_DF2_INDEXED_HEAD` 是 target head 的索引读取，另有 pruned codebooks（[docs L150–170](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/docs/KVQ_AND_EARLY_KV_PREFETCH.md#L150-L170)）。本机却已具备更简单的前提：[draft.rs set_vocab L750–775](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L750-L775) 在 `lm_head.split` 下核对 `sp.rows == ids`，然后对 `sp.q8.qs`、`sp.q8.aux` 做 `.to_vec()` host 回读，再 `GemvMatrix::upload` 得到一个新 Q8_0 GPU 矩阵，继承 `b128`。[propose 路径 L595–606](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L595-L606) 使用 `vocab_sub` 行矩阵再 remap token，[session.rs L5082–5101](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L5082-L5101) 关联 hybrid head。无需引入对完整 head 的随机 gather，也不改权重精度。

**容量账**：Q8_0 每32权重32B+2B scale，[量化布局](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/quant/src/lib.rs#L331-L341)。65,536×2,048×34/32=142,606,336 B=136.0 MiB；另约0.25 MiB `int32` map 仍需。以真实 allocator 检查实际独立 allocation 个数，不按 C3 session 数乘。136 MiB 仅是现模型该分支的理论矩阵净节省，不等于显卡 idle 余额增长同值（VMM 高水位、reserve、对齐）。

**最小实现设计**：`vocab_sub` 由（owned matrix,map）改为 enum `Owned {matrix,map}` / `TargetSplitQ8 {map,n,identity}`；`propose_kernels` 已持有 `&lm_head`，每次借用 `&lm_head.split.q8`，无需自引用裸指针。两路径调用完全相同 `gemv.launch_ids` / `df2_topk` / `draft_remap` / selector。与 C3 多行 `propose_rows` 的 shape、stride、B128 兼容。模型身份变化、id 集不同、format/factor 不同则 fail closed 或原 owned 路径；释放/重载前所有 graph 与 in-flight event 结束。`ASTRAL_EXP_JB_HEAD_SHARE=1`（提议未实现，默认0）。

**JB00 CPU/只读前置（约半天）**：输出 allocation census（矩阵字节数/地址身份/所有权次数，不输出权重）与调用类图；确定 production 的 hybrid ids、n/k、b128、split storage 与代码同型。检查私有 draft 仅配置 shape/hash，不读文件内容或训练日志。开发 fixture：ids乱序/重复/漏一行、错 head sha、shape不符、非 split path、重复加载销毁。若 actual allocation 已被其它机制共享，则关闭 JB01，保留合同测试。

**JB01 GPU 合同（拟 20–30min）**：A v503 owned、B head share、A repeat；固定目标、draft、same seed、vocabulary 和全113 env。32K/200K，1/4/8 verify rows，主+2背景，至少 144 个检查请求及原有 549 greedy 对照/抽样协议；直接核对全候选 ID/次序/chance/drawn q、每一轮 logits bitwise、greedy输出、采样同 tape、恢复/取消和重载；不降低原 G2 和 v503 HTTP12/12+真实客户端14步/selftest877+。显存目标 ≥120 MiB 独立分配差或解释 rounding；TTFT、ITL P95 和每轮时间不退化超过3%，加载拷贝统计单列。没有吞吐收益也可因确实节约且改动小而保留；无独立容量或新增竞态则 NO_GO。撤回只需关 flag、旧二进制/graph，cache identity 变化时销毁旧 graph。

### 5.2 JB02：selector codebook 只把必要行留在 GPU（独立第二臂）

源证据：Fork 使用活动词表码本 VRAM cache 与 host 全量（68.2/12.4 MiB 是其量化模型特例，不等于本机 BF16）。[draft.rs L310–318](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L310-L318) 当前两张 BF16 `pred/succ` codebook；[dspark.cu L618–657](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/dspark.cu#L618-L657) 的候选 succ 来自 static shortlist，pred 还要读取全词表合法的 anchor。不能简单裁两个表为64K。公开参考 V248,320 rank256，[draft_ref.rs L853–865](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft_ref.rs#L853-L865)，需对私有部署草稿只读形状核对。

若生产同型：

| 项 | 公式 | 理想值 |
|---|---|---:|
| 全两书 BF16 | 2×248320×256×2B | 242.5 MiB |
| 双书 65536 活动行 | 2×65536×256×2B | 64 MiB |
| 全词表 int32→活动行 map | 248320×4B | 0.947 MiB |
| 只 compact succ 净上限 | (248320−65536)×256×2B−map | 约88.30 MiB |
| 双 compact 净上限 | 242.5−64−0.947 | 约177.55 MiB（再扣 staging） |
| JB01 + 双 compact | 136＋177.55 | 约313.55 MiB（上界） |

实施顺序：先 succ-only exact（`ASTRAL_EXP_JB_CB_SUCC=1`），pred 全量保持；确认 draft shortlist 之外的 token 永远不作 succ 索引，否则走 exact fallback。再 pred 冷行 staging（`ASTRAL_EXP_JB_CB_PRED=1`）：每个外词表 anchor BF16 rank256 仅512B；由 `propose_rows` 已有 per-session anchor ID（[draft.rs L686–719](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L686-L719)），将真行复制到固定 graph-compatible staging，异步 copy 完成 event 后 selector 才读。避免 PCIe 上每轮读取整表或引入 eager host wait。在 GPU 侧保留原 token ID 到 packed 行的确定映射；OOV、重复 anchor、多 session 同位置不同 anchor 以及 cancel 需要 exact 路径。一个 session 更改词表不能污染另一个；动态 vocab 不是这次重点。

**对照和终止**：succ only→succ+pred→两者关闭；先 CPU 遍历随机 anchor、所有静态候选和外词表 token，验证 pred/succ 原 bytes、scale/顺序，再设备 bitwise logits、top16 tie、seed、采样 residual。以 C3 最新 32K/150K/200K 真实 workload profile，测每轮新增 H2D/event 的 wall-clock 和 P95；解码时间 CI 上界≤1.03，草稿 per-round 目标不退化、主会话 P95≤1.03；succ 期望≥80MiB，双书总≥155MiB，达不到或吞吐/质量退化退回上一臂。节省不直接等于新增 session：若**重新明确分配到** C1 40MiB/4096 tokens 粒度，313.55MiB 最多7整档=28,672额外 token（不含 session 固定成本），不能自动改变容量。未来独立试验 dynamic prompt rows 只能在静态 hybrid Q8 与 NVFP4 非列表行正确计算、能证实相同 logits 时开始；英文40K替代现有多语种64K 不做（已有32K历史接受率变差）。

## 6. P1：SM89 Kernel 与并行路径审查

### 6.1 fork 实际 dispatch，不是只看源码存在

[SM89 移植 1a7dcd5](https://github.com/JetBrains-Hardware/Strata/commit/1a7dcd52670a8955220f2766c6a3395ccf75100f)。移植使底层 [gdn_window.cu L582–612](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/kernels/cuda/gdn_window.cu#L582-L612) 可在 SM80/86/89 单CTA、SM90 cluster；`mid_chain` 用 cp.async 而不是假设 TMA。其默认文档注明多项 sm90+；Ada explicit opt-in 不代表命中。具体 dispatch / 资源门需读 `verify.cpp` 和内核 `mid_chain` 的 cubin/PTX、SM count、shared memory、cooperative occupancy。源码实际要求 G==1、非 batch_rec/tree_rec，部分还排除 LoRA、自身 commit 或 FP8 KV（尤其 QSA_PAR3）。本机 C3 有 per-session row-map、连续 1–8 row 和 sampling commit，不应退化到单会话路径换吞吐。

| fork 技术 | 硬件 / 数值区别 | 本地该做什么 |
|---|---|---|
| `dense_tc` | GGML Q8_1 是32量化值+half2(scale,sum)，INT8 mma.sync m16n8k32→s32；GGML Q6_K 256权重210B；本机 signed6 低4+高2、自有 scale，窄 verify 走 f16 MMA | 非同格式、非 bitwise，不能复制。当前 Q6MMA_PIPE 已四段 cp.async；只比较新的形状/局部路径，不复做 W56–58。 |
| `mid_chain` / `gdn_window` | cooperative GDN 中段融合；SM89 单CTA 路线有资源限制，默认P3合并降0.20–0.42ms/window 的同时 KL .00035（非无损） | 保留本地已有 `wqkvz/wab` 双流、C3 record/commit，局部 conv+silu+prep 的等价融合先测。 |
| `qsa_par3` / `qsa_dec_fused` | fork 将 Q/K/V、索引与 K/V post 分到3旁路，gate 后半与 attention 重叠；排除 FP8 KV，并只覆盖非跨session G==1 | 本机已 fused wqkvi，已有 FP8 prep/indexer 双流；只审查 attention merge + sigmoid gate 是否可少一次中间读写。 |
| `route_and_plan` / state-only GDN | 上游 #9187/#9204 来源；fork 与既有 Q8_1 数值路径有关 | 本机已有 router_fused_x8、StateOnly、REC_DIRECT、SNAP_BATCH、grouped multi-row；新增提案须逐符号找缺口，不重做这些。 |
| PDL/TMA/cluster, native NVFP4 MMA | SM90/SM120 专属或更高，SM89不具备 | 排除，`PDL=0` 不会让整个 Hopper/Blackwell kernel 合法。 |

源码索引：`engine/src/.../dense_tc.cu` 的 `mma.sync` 和量化块读取；`mid_chain.cu` 的 `can_run`/launch 资源检查；`verify.cpp` GDN 分支 L2596–2655、QSA_PAR3 L2998–3186（具体路径见下方证据附录，公开固定提交）。本地 [session.rs L7103–7181](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7103-L7181) 已双流与 C3 state mappings；[kernel 构建](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/build.rs#L63-L84) 原生 SM89。重测不能只看 kernel 名称，必须记录形状、实际 dispatch、fallback、active masks、端到端 critical path、register/shared/occupancy 及位级对照。

### 6.2 JB03：GDN conv+silu+prep（先测再实现）

依据 W475 GDN 类差100.6µs，相对于4.3ms plain 完全补齐也只有约2.34%（不是已确认因果）；若目前8ms verify 仅省100µs，则1.25%。不能宣称 fork 的 0.20–0.42ms 可无条件拿到。使用最新版不挂 profiler A/B/A；仅诊断采集挂 nsys。按 GDN 1/2/4/8 row、plain/spec、1会话与 mixed2/3，定位是否同一次状态更新出现内存读回或 launch 可合并、是否落关键路径。记录独立 CUBE 绝对字节，报告 provider/dtype/shape、访存、寄存器、局部 spill 与共享内存。拒绝将反向的旧数字或静态 SASS LDL/STL 当作动态瓶颈证据。

实现：`ASTRAL_EXP_JB_GDN_MID_LOCAL=1` 仅把原 conv+silu 与可证明无额外舍入的 prepare 融合，保留原 `a,b`/sigmoid 计算和 state record 的物理布局。禁止改变 GDN decay beta 精度、reduction order 或将未验证的跨行状态用于另一个 session；prefix/rollback/StateOnly 都仍消费原字段。测试所有 1–8 行与 row map，同序条件 bitwise；错误注入取消、部分接受0..k、不同 slot 边界、R2/R3独立 GDN state（Qwen4 loop 实验另测，生产 trunk 不改）。先设门：当前 critical span 可兑现 ≥0.12ms/round 或实际整体≥2.5%才进入实现；A/B/A三轮，配对 CI 上界≤0.975（墙钟比），main P95不可退化>3%，全固定种子贪心逐 token 同；抽样同随机带验证。若不达，无需做完整 persistent。

### 6.3 JB04：FP8 QSA merge+gate epilogue（微型验证，非三流重写）

在 QSA partial output 同一归并顺序中直接执行 `out * sigmoid(g)`，保留原 sum/max/LSE 精度和 NaN/±Inf 语义；若现实现已融合则此项关闭。与 Q8_1 量化 epilogue 区别：不改变 FP8 KV、`qsa_block` 选集（512+tail）、gate 来源、row map、C3 rank。以历史10个 QSA层×0.8–0.9µs kernel 启动计算仅8–9µs/round，8ms约0.1%，因此单靠 kernel 数不足投产。必须通过 wall-clock 找到真实读回/并行空档；门为与 JB03 并列候选中剩余净收益≥2%，否则只回填 benchmark 数据。测试 tie/incomplete4-token block、2047..2053 tokens、8K/128K/200K、混合多会话与连续拒绝，strict ID/order、更新先后。Flag `ASTRAL_EXP_JB_QSA_EPILOGUE=1`。

### 6.4 收益不能叠加相乘

Amdahl：设热点占比 f，局部速度提升 S 倍，新增资源/同步占比 h，则整体时间比 `1−f(1−1/S)+h`。若热点占 8%，局部1.3×且 h=.5%，整体仅约1.35%时间下降。在吞吐 `tokens/ms` 中还需同时考虑接受长度和 actual committed tokens，不能将 fork 峰值 tok/s 与本地一次 latency 相除。S0 exact 不通过时，该优化独立归类为有损质量研究，不悄悄调低门。

### 6.5 JB05：CUDA graph priority 最小对照

Fork [verify.cpp L1541–1555](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/core/verify.cpp#L1541-L1555)、[L7298–7353](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/core/verify.cpp#L7298-L7353) 查询设备优先级范围并检查 graph node priority，在 capture 丢失优先级时显式设定。共同祖先和最新 upstream 已有 `apply_node_priorities`/`UseNodePriority`/`STRATA_GRAPH_PRIO`，fork 新意在与 PAR3 多分支的配合，而非发明 graph priority。Astral [gpu/lib.rs L1006](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/gpu/src/lib.rs#L1006) stream nonblocking 默认优先级；[graph.rs L65/L102](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/gpu/src/graph.rs#L65-L102) graph instantiate flags=0。该机制不需要改算术，比从双流拆三流更合适。

只在 JB03/JB04 前置 trace 证明 indexer/attention 或 GDN 短 CTA 排队于长期 GPU 资源竞争时，设计 A=原 DAG、B=stream priority、C=显式 graph node priority；查询 `cuCtxGetStreamPriorityRange`、记录每节点类别与实际 priority histogram，不能把整个同时执行 shared expert 的旁路抬为 high。CUDA priority 是调度提示，不抢占正在执行的 CTA；区分 GPU 全忙而关键任务等待与 GPU 空闲。`ASTRAL_EXP_JB_GRAPH_PRIO=0|stream|node` 独立实验；1/4/8 row、两短子 session 和长主 session 的 latency/concurrency，固定输入、权重、state order；main P95不得退化、background无饥饿，整体 wall≥2%且重复超噪声才保留。无 trace 证据仅保留诊断，无需动代码。

## 7. Inkling KVQ：长上下文的不同设计路线

### 7.1 真实运行机制

源文件 [ink_kvq_codec.cuh](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_codec.cuh)、[ink_kvq_store.cuh L1033–1145](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_store.cuh#L1033-L1145)、[ink_kvq_attn.cuh](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_attn.cuh)。不是把全部历史压成 K2V1 后丢原始 KV：

- 每个 global visit 独立懒分配 8192 行 pinned host page，保存 canonical FP8 E4M3 K/V 和每头 FP32 scale。每8192行拟合一套 K/V generalized-KLT 的 metric/statistics/逆变换与低比特码。8192 是存储与编码 tile，不是注意力窗口。
- Prefill 按 tile 把主机原始 FP8 搬到 GPU 精确注意力；解码 phase 才建立 GPU codes/transform/resident，释放或重用部分 prefill activation/MoE/SWA slab。`ink_runner.cuh` phase 切换需要同步、销毁旧 graphs、重建工作区，频繁子代理切换不是零成本。
- 历史 coarse K2V1，resident LRU 每 `(visit,kv head)` 4096 可逐出行+4 sinks；Top1024 coarse score 的热点来自原始 host FP8，保留 scale，绝非将 K2V1 近似恢复为 FP8。最新 tail 至少1024行覆盖 relative bias，ring 容量≥max(2048,chunk+1024)。[store settle L2176–2220](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_store.cuh#L2176-L2220) 由 tail 逼近上限触发 flush、拟合/重新上传；部分 chunk 可能 refit。
- 读路径 [L2496–2549](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_store.cuh#L2496-L2549)：预测或精确 query 得到 top-K → CPU LRU gather misses → GPU scatter → code-domain coarse 与 resident exact attention → exact tail、tree ancestors和sink → stable merge/LSE & gate。`ink_kvq_attn.cuh` 以 disjoint bitmap 排除已驻留热点防双计分。它保留所有历史位置，但大部分冷位置使用近似值；不是 token 淘汰，也不是 lossless。
- [L2373–2423](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_store.cuh#L2373-L2423) Lead-2 worker 以提前的 query 估计重要位置，不保证与实际 query 同 topK；这可以增加近似误差。`exact_fallback_only=1` 跳过 coarse，采用 host-tiled canonical FP8 参考，必须独立测其成本。单槽 CUDA（`ink_runner.cuh` L3888–3890、3990、4075–4076），不支持任意多GPU/EP2/多 slot，不能直接并入 C3。

数学接口：对于互斥的 token sets C(cold), H(hot), T(tail) 和 sink，分组注意力输出 `o_j` 与 `l_j = log sum exp(score_j)`，总输出 `Σ_j exp(l_j−l_total)*o_j`，`l_total = logsumexp(l_j)`。每个 group 必须用原全局位置/因果 mask、softmax scale 和原来的相对 bias，移除 cold 中 H 的重复项。变换矩阵按 pass/visit/head/chunk 基于相应统计，不得把物理层共享权重当成状态共享。若不同精度 score 或 V 的逆变换需要不同坐标系，分别还原到相同 output basis 后才 merge；sink 是模型原有的独立项，而非擅自删去。测试空集合、全 mask、极端 score、重复行与 ring wrap。

### 7.2 容量对账：Inkling 与 Qwen4 是两个问题

Inkling R3 全局8 visits ×8KV heads ×128，E4M3两份 K/V 加两 FP32 scale：`8×8×2×(128+4)=16,896 B/token=16.5 KiB/token`。本机 T44 同型（[kernels inkling.rs L198–205](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/inkling.rs#L198-L205)）。每 chunk 每 visit：K2 codes 2MiB、V1 codes 1MiB、逆表256KiB、scale/aux24KiB，合计3.2734375MiB；8 visits 整块26.1875MiB，即3.2734KiB/token. 以下理想只算 global KV, 128Ki/200Ki/300Ki 长度取满块粗略上界（tail 实际不在 coarse）。

| 上下文 | 原 FP8 VRAM | GPU 历史 code/table 全块上界 | 还需 host canonical FP8 | host coded 额外 |
|---|---:|---:|---:|---:|
| 32Ki |528 MiB|104.75 MiB|528 MiB|104.75 MiB|
| 128Ki|2112 MiB|419 MiB|2112 MiB|419 MiB|
| 200Ki|3300 MiB|654.6875 MiB|3300 MiB|654.6875 MiB|
| 300Ki|4950 MiB|995.125 MiB（按38整块保守预算）|4950 MiB|依实际分配|

注：300Ki=307200 行、37.5块，按 38 个完整 allocation 得 **995.125 MiB**；不能用线性 bytes/tok 抹掉 partial chunk rounding。上表 300Ki 的有效部分不超过38整块，做容量规划用995.125 MiB。200Ki hot+sink 约66 MiB纯 raw，fork 包含布局等自报约72MiB；chunk2048时 ring≥3072行≈49.5MiB，另有码本 fit workspace、pinned/staging、SWA FP16、shortconv/controller、graph、draft。仅按3300−654.7−72−49.5≈2524 MiB 的 **理想 gross 可节约的 global KV**，不是 allocator peak 或承诺；host 增加至少约3.86GiB（原FP8+codes，含尾略保守）。如果 R2 减少2个 global visits（准确以 C32 execution plan 字段核算），global byte/row 乘6/8；未测 R2 KVQ 不能借 R3 数据保证质量。容量路线应与 R2 本身已经释放的资源重新对账。

相比本机 Qwen4 FP8：10×2×2×(256+4)=10,400 B/token，200Ki≈2031.25MiB。同样 bit 数不具有同样注意力误差/访问意义。Qwen4 的 QSA 用 exact pooled index/512blocks、稀疏选集，通常不是像 Inkling global 读全部 K/V；把 generalized KLT+K2V1 code-domain scan 搬入 QSA，既不必然省计算，又改变选入块计算的误差，还是另一个研究。优先延续此前 KVarN/Precision Tail、C2/C3 精确状态池、DoSA exact indexer 计划，不重复。

### 7.3 质量证据的边界

Fork 16GB 模拟 5090 单槽 UD-Q3_K_XL greedy、N=100 teacher-forced vs llama.cpp q8_0：32K KL mean .006304、top1 97%，76K .009450 /94%；12GB 76K .009025 /92%。不是同引擎 FP8 对照，也没有充分300K质量/任务非劣证据。甚至 32K/76K top1 差说明不得写「精确无损」。本机 R17/T44 证明 pass 特定的状态和误差门重要；对新 C32 R2 模型的校准也不可从 R3 复用。建议非常明确：本实验是**有损近似**，质量通过才评估部署价值，且优先作为冻结的研究旁路。

### 7.4 JB06：CPU KVQ oracle 与 per-pass 混合精度梯度

目标：在写任何 CUDA 前验证「冷 code + hot exact」是有必要的，并决定哪些 visit/head/位置精度需要保留。数据采用既有公开/合成 dev traces 与新的固定 seed 图多跳、long retrieval（32K/128K/200K、后文修正、多 needle、双跳、数值求和），严禁读取私有用户流量或已封存的确认集来调阈值。R3 A1 与 R2/C32 各自独立 frozen checkpoint，基线包括：

A 同模型全 FP8（真实 canonical bytes、同 masking）；B 只做 exact host-tiled FP8；C 用 CPU K2V1 粗码但不走 hot；D 加 oracle 真 query top1024 的 FP8 LRU；E same footprint 的 early query/predict top1024；F 仅在同总 bytes 条件下测试保守 K4V4/K6V6、关键 visit 加 FP8；tail 1024/2048、sinks4，单次只改一个维度。不能用每层基于未来 token 的统计偷看：拟合只允许已提交的 prefix，冻结 fit version，decode 强制 chunk 处理。截断后的临时预拟合 stats 不可跨请求复用；模型、loop pass、quant/position/layout 和 checkpoint ID 构成 namespace。

输出逐 visit/头的真实 score Δ、KL mean/P95/P99/max、top1 flip（含 margin>0.5）、保留注意力 mass、热点 exact hit/miss bytes、显存/host 理想账；同一 prompt 的 R1/R2/R3 exit/controller logit、不同 loop 间漂移、任务是否成功。只做 P1 protect 或 final loop protect 时分别纳入，不假设重要 pass 必然是最后一遍。必须和当前 H128 fake-INT8/OPD实验彼此独立，不复用已被其筛选过的 sealed 样本。使用按 prompt bootstrap；不把数千 token 当独立样本，建议 held-out ≥384 条、先 dev96–128 条（容量研究可先32/64样本筛死臂）。

继续门（拟）：沿用 T44/num-4L 与当前项目合同较严者；相对于 A 的 KL mean≤max(noise×2, .005)，P99≤max(noise×2,.05) 作早筛，原有 G2、needle/passkey/多跳、task paired noninferiority lower bound≥−1.5pp；C32 的 R2 质量相对于未压缩 C32 再测且闭合收益不得消失；不能只看总平均。若简单 4/6bit+tail 已得到同容量目标和更低误差，先选简单方案并结束 K2V1。无任一配置同时过质量和 ≥1GiB 预估可用容量门，JB07/R3研究停止。

### 7.5 JB07：真实 SM89 codec/attention prototype（仅 JB06 通过）

独立 feature `ASTRAL_EXP_JB_INK_KVQ=0|exact_host|codec_ref|mixed`，新模块建议 `ink_kvq.rs` + `ink_kvq.cu`（不改 Qwen4）；把量化实现与 StateTxn 接口分开。固定块格式 `KVPageKey {model_digest,visit,pass,seq_id,block_start,valid_rows,precision,codec_version,fit_epoch}`；CUDA graph 中指针固定，host backing 所有权保留到消费完成。Phase-separation 和对称 KV host-to-device 带宽逐项测。SM89 实现从 CPU gold 比对码字和数值、普通 SIMT 解码再到 integer MMA（SM89 supports s8 MMA，不支持 SM120 native FP4），`kvq_attn` 里的原码本 tensor-core 路径需 shape/ABI 验证，不直接 transplant。

最小事务：仅把**已提交**且不可修改的页密封，暂存 query statistics/codec generation 与 unpublished pages；`prepare→validate→commit` 后才能发布 resident map/codec；rejected/replay/cancel 丢 tentative stats 和新码，不能污染 committed FP8。若需从旧位置重放，必须基于 canonical FP8 与真实绝对位置重新生成 state，不从 coarse 反推。SWA ring、conv、GDN/controller 独立保留现有精度；按 `Rollback::{Truncate,SnapshotReplay,Ring,Recompute}` 恢复。8,192边界前/中/后、4096 LRU tie、1024 relative tail、tree ancestor、接受0/1/7、跨 chunk 重启/取消/并发压力检测；proto 初期拒绝多 slot、loop plan 变化和 speculative tree 组合，不能静默覆盖。以后若确需多会话，再设计新合同而不是将单槽 LRU 共享。

计时拆分 `fit/flush`, `prefill H2D`, `score/topK`, `gather`, `scatter`, `aCode`, `aRes`, `tail/merge`, `commit/reject`, `phase switch`, peak resident/host/RSS, 主线程 wait/P95。A/B/A 32K/128K/200K；可选 256/300Ki 仅在预先证明内存和质量（训练/模型 positional 范围）允许时，不能通过截断或修改有效输入凑长度。目标：真实峰值少≥1GiB或新增此前不可能的有效场景（200K R2 多会话、较高权重量化精度等），且同质量 wall/success 至少+10%或有效容量明显增加、已有200K速度不退化>5%，无 P95 长尾暴增。单会话可用性通过不意味着 C3；若 B exact_host 和 D 近似质量不同，只有 D 明确获批后可进入研究版默认候选。保留 baseline 文件/配置，关 feature、重新加载 canonical cache 即可回退。

## 8. 显存弹性、异步 I/O 与状态迁移：借机制，不重做调度器

### 8.1 源码真正新增在哪里

初稿 26.5→129.7 tok/s 对应 [3e0ab9c6](https://github.com/JetBrains-Hardware/Strata/commit/3e0ab9c646103b6a2976f724319558885a0676fb)：标题作者称76K TG，实际单文件+8行，在 GGUF tier 分支若 VMM 可用，设置 `hybrid.tier_vmm=&elastic_sec4`，记录 `elastic_tier`，让 `tier_alloc` 使用原 `.strata` 路径已有的 elastic pool，按2MiB从冷专家槽回收给 KV。不是从零实现 VMM，也没提供同卡、相同模型或原始计时，4.89×不能套给当前全驻留 Qwen4。`docs/INKLING_KV.md`、`ink_elastic_sec4.hpp`、`docs/KV_PREFETCH.md` 在共同祖先/Fork HEAD/最新 upstream 的 blob 相同。真正有参考价值是 hybrid 装载接线、shadow-complement 和 ownership 管理。

Shadow-complement：只保存不在 VRAM 的专家以及有界候补 shadow；hottest-first reloan，back-to-back DMA batching，quiet stream 做 D2H，避免同步 eviction 和全专家主机副本。Fork 12GB Inkling 模拟：滚动1GiB shadow 68.5→71.3 tok/s，steady RAM16.15→10.07GiB，省6.08GiB；Qwen4 16GB 5-turn 模拟 full duplicate 35.58→26.58 RAM、speed 257.4→248.7，合 direct PLE 后15.92GiB/246.9，说明节约 RAM 常可能牺牲吞吐而非必然加速。现 Qwen4 全 expert GPU 常驻，不存在同样的换出 hot expert 开销。原 fork 用 `loan_return.hpp` 按64槽落地发布；异步归还还排除 batch>1、deterministic、elastic、部分 multi-GPU 路线。C3 任一 session 不可在状态只到达某些 layer 时提前恢复。

本机 `crates/mem/src/arbiter.rs` [BudgetArbiter](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/mem/src/arbiter.rs) 保底额度、granule exact-size free list/high-water，`crates/mem/src/arena.rs` [GpuArena](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/mem/src/arena.rs) `sync_mapping` 映射 high-water；`crates/gpu/src/vmm.rs` [VirtualRange](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/gpu/src/vmm.rs)。**注意** allocator 的 release/free list 可回收逻辑配额，未证明已映射物理页立即 unmap 给其他独立 allocator。不可据对象存在就断言运行时专家/KV互相动态移借。现有 QSA/VMM pool/C2 chunked async 已做，先用现接口审计哪些是真正使用、哪些仅是抽象与自测，禁止设计第二套预算池。

### 8.2 JB08（P0，可靠性）：迁移事件/页生命周期与延迟归因

[最新 fork commit 0385cd90](https://github.com/JetBrains-Hardware/Strata/commit/0385cd90ced2c14380711f66916cf59e5f7c157d) 修复 D2H shadow 完成与旧 RAM 映射释放之间竞态；可借鉴其失败模式设计 oracle，而不是照搬线程池。本机 [qwen4engine.rs L2439–2517](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2439-L2517) 已按 event 分批泵、状态齐全 `arrive` 才恢复。C2 4MiB 搬运方案已测1.0244（比值区间[1.020,1.029]），8MiB失败；v503 并发恢复曾到687ms，只有时序相关猜测，不代表 DMA/队列哪个导致。

CPU deterministic fake-completion 模型：`Free→Reserved(gen)→CopySubmitted(event,src_owner)→CopyLanded→Published→InUse→Retired→Free`，只允许 `published <= landed <= submitted`，generation/channel/sequence 均匹配；复用旧页前最后 GPU event 和 CPU read refcount 都归零，取消先 drain，再释放或标 stale；晚到 event 不能改新 generation。对照坏实现必须被抓到（提前 free、单层 arrival、复用旧 mapping、drop 后 event callback、cancel中反复重用、OOM 后 orphan credit）。编写 model property tests：队列逆序、延迟、重复通知、read/write race、3个 session 交替、跨 graph 生命周期、allocator 错误和 callback 模拟。失败原样作为证据，不在生产上故意制造失败。

真实只读计数（未来批准 GPU 窗口）：用单调绝对时间记录四阶段 `copy_submitted/copy_done/publish/session_ready`、主会话等待、当时 foreground/background、prefill/decode/park/inflight 数、bytes、page generation；仅聚合，不读取真实 retained request/reply 内容。区分 queue wait、DMA critical wait、copy hidden、CPU worker jitter、prefix restored。4MiB baseline 不更改；8MiB 已 NO_GO 不重复扫。现有 C2 慢2%轮增加5–12ms，可用这些事件诊断。若 >=5% 容量相关请求 P95 有确定 DMA/排队因果，才提出 JB09；本步骤成功是证明不变量或找到了实际 prior bug，不声称提速。

### 8.3 JB09（P2，容量触发）：仅 prefetch 地址建议，真索引仍权威

初稿 [KV_PREFETCH.md](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/docs/KV_PREFETCH.md#L20-L57) 是继承自共同祖先的旧实验，双改装 RTX3080 20GB、SM86、PCIe3、无P2P，Qwen3.8-Flash-Next IQ3_S；128K 配置/32768 resident，独立0.1.38+第三方改动；ABBA每臂2次。8K 5.013→5.025s无益，32K16.989→16.082（−5.3%）、64K32.604→31.259（−4.1%），**没有 decode speedup**，移到纯上游只编过，非本 fork Qwen4 新实测。

真正 Fork Qwen4 early prefetch [verify.cpp L2359–2503](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/core/verify.cpp#L2359-L2503)、[kv_stream.cu L91–180](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/kernels/cuda/kv_stream.cu#L91-L180)：target QSA layer − lead（1–3）使用只读 HC、index Q投影、score/topK 预测；早搬整块，但真正 index 重算、miss fallback。idx_done 必须在 append 前等待，kv join 才在 resolve 前；未完成尾块不动、保护 pos0 最新块，prefetched slot ref=0/不升热、半池上限，避免错误建议决定权威缓存。即使预测错仍可 bitwise，因为实际稀疏索引没变。这与 Inkling KVQ 近似历史 attention 不是同一损失合同。Fork earlyPF 在 `kv_mode==1` 才启用，且排除 cross-session batch/tree/loop；G 组为同 session rows，不是 C3。作者 5090 PCIe5 16GB模拟300K 209.2→240.3(+14.9%)，全驻留3档约0%，32GB streamed 有时还变慢（虽 hit 提高）；不能将命中率作为 speed 的替代指标。

本机所有 active QSA KV 正常驻 GPU，C2 host park 是 session 整体状态恢复，不是 layer 内每轮稀疏选块缺页。只有 JB08/C1 容量压力 trace 确认新增 exact host KV gather 是合理选项时开 `ASTRAL_EXP_JB_QSA_EARLY_PF=1`。先 CPU 重放只预测 block IDs、保留 exact selector，策略：前一层/上一轮 IDs seed（不采用 stale score）、lead1/2、miss cap256/512/1024，固定 active true rows/scale/abs position；测可隐藏的数据和重算/错误预测开销。在 8.1GB/s pinned H2D，每1MiB至少~0.1295ms；要省0.25ms 必须隐藏约2.025MB=1.93MiB原本**在 critical path**的真实搬运（还未扣新 indexer、事件、PCIe 带宽竞争）。全驻留 hit=100% 理论可隐藏的 miss 为0，早读无收益。若整层提前搬200K两三份 KV 代价达到百毫秒，不能硬做 per verify。预计收益以 JB08 时间线为上界，需至少净省0.25ms/8row 或多会话真实任务墙钟−5%，main TTFT/ITL P95≤1.03、实际 index ids/order/accepted/output 全等，false prefetch 不挤占主会话池与有界 bandwidth。否则继续 C2/C3 现有路径。

### 8.4 JB10（P2，仅实际显存缺口）：专家/状态预算协调

用当前 C1 池5120MiB（2MiB页），固定每 slot408MiB+104MiB checkpoint，QSA 4K 附加40MiB；简单四 slot 算式 `used = 512*S + 40*sum(ceil(L_i/4096))`，仅估算池内且不含 allocator、activation、staging、reserve。200Ki主＋2×32Ki：3×512 + (50+8+8)×40=4176MiB。200Ki+2×90Ki（90Ki按23档）约5376MiB，缺256MiB；200Ki＋3×90Ki=6808MiB，缺1688。实际必须以现有 C1/row map 和峰值、历史 prefix/park 需求为准。JB01+succ-only 理论毛225.25MiB仍不足第一个案例，双表约314.5MiB毛可能跨过256MiB台阶但只有将真实物理可用分给 pool 才会生效。不能把固定5120改变视为自动行为，也不能将 release 高水位逻辑配额当物理释放。

触发条件：确实有因为容量而拒绝的真实/合成会话组合，且 JB01/JB02、现有池和此前更保守 KV tail 方案都不足；非全驻留的必要性由容量账证明。先建立只读 allocator/pressure census：全权重驻留、draft, live/parked KV, GDN/PLE fixed/snapshot, prefill scratch, host pinned、实际映射、retired未释放。优先静态重新预算（生产不强制4GB空余）与既有会话池调整；不要先迁 MoE 权重。若仍需 `Loan`，用独立 `ASTRAL_EXP_JB_BUDGET_LOAN=1` 在研究版做**固定虚拟地址**、全路径 generation/event、cold expert eviction 或 short-lived scratch reserve。仅 `map/unmap` 后测真正 `cudaMemGetInfo`；同步等待所有 graph/CTA 消费完，失败恢复完整映射，对齐/碎片/RAII 可回收。不要只减了 `pool_used` 就宣称显存可用。

权重迁移机会成本：平均每轮 miss 字节 / 实测 PCIe 吞吐是下限，再加同步/额外 CPU 查表与 CPU 内存争用。PCIe3×16远低于946GB/s GPU带宽，单轮新增8MiB H2D 至少约1.04ms，足以吃掉很多 decode kernel 的收益。用公开/合成真实尺寸 expert trace 的 demand 与年代统计，比较 `no loan`、`admission/budget only`、`loan + hottest-first async return`；测每轮专家 union、miss bytes、同步等待、main service P95、后台 starvation、成功任务/小时、RAM/SSD I/O。至少新增一个原本不能 admitted 的场景或真实有效容量≥512MiB，且同任务 main P95≤1.03、总成功任务/小时+10%或可处理更长上下文，禁止跨质量门/截短输入。无实际压力、无净 ROI 不启动。此处不要引进全新 GPU scheduler 干扰 C3。

## 9. DSpark、PLE 和部署工程

### 9.1 JB11：DSpark global 8K ring（仅 Inkling）

[commit c228c50](https://github.com/JetBrains-Hardware/Strata/commit/c228c50db11faf5d8ade6844e3499cf04d414652) 标题76K −160MiB、128K −480MiB；[ink_dspark.cuh L1389–1410](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_dspark.cuh#L1389-L1410) 默认 ≤20GiB 非 all-SF4 的特定配置，4090 24GB 要主动启用；ring 还带 max(max_batch,64) 保护。另 [5fa4f81](https://github.com/JetBrains-Hardware/Strata/commit/5fa4f81a80ed34fe0233daa1722ea0653ecee5a9) 2D GGUF 对齐权重改 Q8ROW，节省296MiB对 BF16；本机已经 Q8_0，不应重复计。

本机 [dspark.rs L201–246](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dspark.rs#L201-L246) local layers 默认 ring `max(window+block,tmax)`、global full、FP16（`ASTRAL_DRAFT_KV_F32=1` 时 FP32）；3层之中仅中间的 global layer 才是新假设。[L879–885](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dspark.rs#L879-L885) global attention window=0，不能只改 allocation 不改 read bounds。形状8KV×128、K/V FP16 为4096B/token；`(L-8192)*4096` 不含 padding/tmax/block 余量，128Ki 480MiB，200Ki 768MiB。T53 A1 200K 峰值 plain22496/DFlash2 23566/DSpark24050 MiB；速度181.4 vs138.3，故必须与 DFlash2 对照，不只证明 DSpark 自己省内存。草稿截窗会改变 proposal distribution/接受率，目标模型全长不变，greedy target verify 可以仍逐 token 一致，抽样保持真实 p/q 纠正，不能靠验证正确就声称质量和吞吐不受影响。

方案 `ASTRAL_EXP_JB_DSPARK_GLOBAL_WINDOW=0|8192|16384|32768`，在同一 DSpark 权重、同 target Q8/FP8、同 execution plan 下修改 `kv_rows`+attention absolute read range 与位置映射；用独立 cache identity；滑窗容量还要容纳整批写入和拒绝追加，assert read row epoch。CPU oracle 全局0→全历史、8192→最后8192真实行，head/scale顺序相同；测试 boundary8191/8192/8193、chunk跨尾、任意位置 prefix replay/cancel/accept0..7、采样真实 q。CPU 离线使用可公开 teacher-forced 轨迹，先估 `E[committed]/C_round`；窗口需保持长文引用、代码 copy、agent tool schema 下接受率≥0.97× full-DSpark 或净成功任务/小时更优。GPU A full DSpark/B8192/C16384/可选D32768/E DFlash2；从32K开始，128K/200K固定 prompt，greedy/spec逐 token 对各 target、采样分布门、显存实际省≥400/650MiB（128/200Ki）才报告容量收益。仅当此前不可用场景获得且同质量墙钟改善 ≥10%，或有明确容量目的并速度不退化>5% 才继续。否则保留 DFlash2，撤回配置不影响目标 cache。

### 9.2 JB12：PLE 跨段 carry（候选须先证明没有重复）

Fork [prefill.cpp L4694–4711](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/prefill/prefill.cpp#L4694-L4711) 领取未来 segment 的 PLE staging 前核对 next T、两个前置 token 与全段 ids；这是值得借的**失配安全合同**，不是新建预取引擎。Astral [session.rs L5924–5944](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L5924-L5944)、[L6119–6133](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6119-L6133) 与 `PF_OVERLAP=1` 已相邻 chunk staging；历史 PF_PIN 在204800 +0.1%/−0.0%无实益。仅针对**不同 prefill segment** 已知未来 ids、存在可复现等待才做，先测试 carry mismatch（stream cancel、路由到另一 session、前导 token 不一致、graph生命周期）。不预取未知 decode/token。`ASTRAL_EXP_JB_PLE_CARRY=1`，20组冷/热32K/200K和真实 agent append，不改 PLE 权重/格式；只有净 prefill≥3%且 decode/主会话无退步才进入。

Fork `--ple-io direct` 的10.7GiB+95MB热 row cache 是上游继承的 PLE 格式，不同于当前本机 FP8 PLE≈19.07GiB host 加 embedding≈0.95GiB。不是 VRAM，也不能把二者差额当可释放 VRAM。台账 [L3429–3447](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L3429-L3447)：17.15GiB host park 曾导致页缓存21.98→14.92GiB、冷 prefill +19.5%、decode −15%、每请求读盘155–178MiB，**修复后同文本读盘0，页缓存正常**；当前仅在新压力出现时用 PLE resident/page residency 和 aggregate major fault 做诊断，不重启旧事故。默认热 RAM 不改为 SSD。

### 9.3 JB13：Bundle/manifest 预检，不另建完整模型打包系统

Fork [QWEN4_PREPARE_BUNDLE](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/docs/QWEN4_PREPARE_BUNDLE.md) 和 [prepare_qwen4_gguf.py verify_bundle L878–935](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/tools/junie/prepare_qwen4_gguf.py#L878-L935) 分出 trunk40/MTP41、PLE ngram、tokenizer/quant layout/pack 与 manifest，相对路径和文件大小检查；部分 digest 可选，不能声称每文件强制 hash。生产本身已有 IDENTITY.json / run 与 binary sha、固定模型权重与 Swift overlay sha、回滚脚本、shape/type多片 PLE 验证 [weights.rs L227–257](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/weights.rs#L227-L257)，`ledger/tools/make_manifest.sh` 只对台账包。v504 已删除原 Qwen3.8 Strata 备选，不能引用旧回滚图。

只在下一次引入新 checkpoint/draft/adapter/version 时，补 `--validate-model-assets` 只读 preflight：模型角色、checkpoint digest、tokenizer/chat template、专家格式/overlay/PLE schema、loop plan/tap IDs/selector rank、目标↔草稿相容性、artifact relative path 规范化、拒绝 symlink/path escape、必要 hash 不可缺失；私有 draft 只保存 identity，不公开内容；hash 缓存按实际 inode/size/mtime/digest 失效，启动不每次重扫19GiB。负控用合法邻接模型的错误 checkpoint/tokenizer/selector、恶意 tap 重复、错相邻 shard、manifest hash 缺失；必须 fail before GPU allocation。符合接口则复用当前部署合同，不 repack 生产。收益为降低未来装配错误，不写成 token 加速。

## 10. 独立实施路线、交付和 go/no-go 合同

**决策原则：先去掉真实重复，再测试性能，再研究有损容量。不要将所有技术同时打开。** 以下实验任务号 JB00–JB13 只是本报告建议，不改现有台账编号。按三条互相隔离的路线推进；用户后续批准某路线后才在实验分支写代码、申请 GPU 窗口。所有候选 flag 名均为提议，不是现有环境变量。

| 顺序 | ID/实施优先级 | 交付物 | 可预期收益与门 | 依赖 |
|---|---|---|---|---|
| A0 | JB00 P0 | 资产/显存 census、identity、source path 和 graph lifetime 证据 | 验证136MiB独立副本是否存在 | 无，CPU |
| A1 | JB01 P0 | owned/shared 两路径、Rust 所有权 tests、paired receipt | ≥120MiB实分配减少；bitwise、主P95≤1.03 | JB00 |
| A2 | JB02 P1 | succ-only compact，再 pred exact cold staging两份独立候选 | succ≥80MiB；双表≥155MiB（同 rank），不减 q/接受率，main p95保护 | JB01 证据；可独立回滚 |
| A3 | JB08 P0 | CPU event/state failure-injection、聚合时序合同 | 所有故障负控可检出，baseline无违例；定位真正瓶颈 | 无，与A0/A1可并行 |
| B0 | JB03/04/05 P1 | 最新同型 profiler census，编译ISA/资源 receipt；只选一个候选 | GDN≥2.5%或≥0.12ms，QSA/priority≥2%；原有bitwise合同 | GPU baseline 先冻结 |
| B1 | 局部 kernel 候选 | single flag、SASS与dispatch/timing、C3全套 | 端到端与P95门，失败即关闭 | B0有上界 |
| I0 | JB06 P1 | CPU codec/reference、同checkpoint R2/R3 分离质量/容量表 | ≥1GiB潜力且质量非劣；如果简单精度更好立刻切换 | 不阻塞 v505 C32 主实验 |
| I1 | JB07 P1条件 | 独立 Inkling SM89 exact_host/coded/mixed 原型 | 实际≥1GiB或新可用容量；原任务不退化 | JB06通过 |
| I2 | JB11 P2 | Inkling global draft ring 对照 | DSpark≥400/650MiB实际、DFlash2同场；净价值优先 | CPU acceptance ROI先过 |
| C0 | JB09 P2 | exact host gather 早读地址建议，单槽先行 | 真索引不变、净省≥0.25ms/round或真实wall−5% | JB08显示真正 active KV miss |
| C1 | JB10 P2 | 预算 census/physical mapping + admission | ≥512MiB或新增不能admit的有效组合，+任务/小时/主P95门 | JB01/02、既有精确池不足 |
| C2 | JB12/13 P2 | PLE mismatch fixtures / strict asset verifier | PLE≥3%且真等待；bundle减少错装 | 实际跨段/新模型需求 |

拟定 GPU 窗口（非授权执行）：A1 20–30min；A2 首 succ 20–40min、pred 另20–40min，仅相邻独立窗口；B0 trace 20min、命中的局部 B1 30–60min，若无候选停；I0 CPU 可分阶段，不申请 GPU；I1 先短窗口数值30–45min，通过再单独申请长上下文；I2 才给30–60min。不要预占大量 GPU 时间，更不停止生产以便这份只读报告。按现有用户排期批准后执行。若初步命中少于预估或结果未超过噪声，提前结案，报告实测/限制，不为了做完而扩大任务。

### 10.1 共同合同（所有实施者须先阅读）

- **冻结身份**：engine/deployment sha, model/overlay/PLE/draft digest, CUDA driver/GPU clock/power, 113 env, Pi/Codex client、`xhigh`、context max、sampling、seed/tape、C3 row budget=8、请求组成、独立实验分支和工具版本。身份不同另臂。前后观察生产是否变化；生产日常处理不干扰实验。
- **测试顺序**：先 host/CPU gold 和负控；再 kernel microbenchmark，日志证明新 kernel 真被选，低层 `cuobjdump`/SASS 不是性能结论；再冷/热 model A/B/A ≥3 次，配对 bootstrap CI 按 prompt/task/trace 而不是逐 token，报告实际 prompt/output/accepted rows/stop/tokens/s/latency/失败率；再一主长 session（128K/200K）+两个短 session（32K或真实长度）并发，压力案例按200Ki+2×90Ki另组，不声称容量都可用。再走 HTTP真实客户端，保留前台 TTFT/ITL P95/P99、successful tasks/hour、主/后台分开，并测取消、恢复、token cap、tool schema、mixed chat/Responses。
- **S0 strict**：无损类保留目标 plain/spec 逐 token、same-seed/同随机带、draft candidate IDs/chance/lookup、状态字节/graph 记录一致；抽样分布目标是 rejection sampling 正确性，不把不同顺序的 RNG 强行称相同。任何新增精度（INT8 activation、codec、window）必须走独立质量合同，existing tests 不能拿掉。质量 gate 采用项目现套更严格一方。
- **近似类**：同时报告 KL/NLL/top1/p95/p99、长文多跳/challenge、工具调用正确率、loop 内状态、同任务成功率；预先冻结非劣门−1.5pp paired lower bound（尚无统计证据时 HOLD，不将“差异不显著”当非劣），accept≥.97×baseline、P95≤1.03（容量研究另需实际新场景），各 context/depth/multilingual 分组 no regression；确认集仅一次，失败后重新设计须使用新的 dev 和独立 confirm。不降模型质量或缩短上下文换分数。
- **性能**：在显存相同/模型相同下用 committed tokens / total request time，冷 prefill 单报，区分工作负载中 queued/active/parked。Amdahl 上限先算，合并多个候选后再单独消融。记录 allocator peak/nvidia-smi 与 live reserved/free/physical unmap、CPU+disk I/O，低比特 bytes/token 不是最终峰值。
- **回滚**：flag 默认关闭，独立 binary/worktree/asset manifests；模型或布局 identity 改变不复用旧 graph/cache；所有 in-flight events drain，重新分配 canonical cache/R3 状态。运行回执必须与提交 identity 相同。任何与生产配置不同的部署另行确认，现 v503 路径不被覆盖；维护者可审核单独 PR，而非将一组研究合成大 PR。

### 10.2 下一阶段该由谁做、如何交付

建议先由一个 Rust/CUDA 实现 agent 完成 JB00/JB01 的最小 diff，另一个独立 reviewer 专看 ownership、同一 head 两个 mutable workspace 是否被误共享、C3 `propose_rows` 和 graph 释放。JB08 属测试/状态机组，可并行做 CPU fixture。Inkling 研究 agent 先 JB06，无需阻塞 C32 controller 或训练计划；等 R2 冻结 checkpoint/signature，再决定 GPU 编写。B0/B1 在独立 GPU 窗口串行，避免同时跑性能候选；不要因为本次 fork 较新就替换既有 Qwen4 计划。每条任务只提交一个可撤回 patch 和独立 A/B 回执；建议新 `projects/.../JB*` 研究目录、`contract.json`、`results.csv`、`README.md`、`environment.json`、`sha256`，不直接改已经归档的实验结果。只读审计此次未建立这些目录或改动任何用户仓库。

## 11. 源码证据索引（可供下一位 agent 复核）

下列均指固定 commit，若 upstream 随后变化，仍应复现此快照。行号为定位入口，不代表整个实现已通过本机编译。

**JB fork**

- [114 vs 1761 三点 compare](https://github.com/Niko1221/Strata/compare/b931c30634583e5db46bb8ef95433b13d588c249...JetBrains-Hardware:Strata:0385cd90ced2c14380711f66916cf59e5f7c157d)，[1a7dcd5 sm89 port](https://github.com/JetBrains-Hardware/Strata/commit/1a7dcd52670a8955220f2766c6a3395ccf75100f)，[3e0ab9c6 elastic fix](https://github.com/JetBrains-Hardware/Strata/commit/3e0ab9c646103b6a2976f724319558885a0676fb)，[0385cd90 lifecycle](https://github.com/JetBrains-Hardware/Strata/commit/0385cd90ced2c14380711f66916cf59e5f7c157d)。
- [dense_tc.cu L28–97](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/kernels/cuda/dense_tc.cu#L28-L97)，[mid_chain.cu L916–993](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/kernels/cuda/mid_chain.cu#L916-L993)，[GDN SM89](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/kernels/cuda/gdn_window.cu#L582-L612)，[verify GDN](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/core/verify.cpp#L2596-L2655)，[verify QSA guards](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/core/verify.cpp#L2998-L3186)，[QSA gate](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/kernels/cuda/qsa_decode_attn.cu#L972-L1021)。
- [Inkling single-slot + phase](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_runner.cuh#L3799-L3890)，[ink_kvq_store](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_store.cuh)，[hot disjoint bitmap](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/inkling2/cuda/ink_kvq_attn.cuh#L321-L333)，[loan_return events](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/include/strata/program/loan_return.hpp#L19-L108)，[dynamic draft vocab](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/engine/src/core/dflash2.cpp#L1288-L1346)（按 request 尾部补缺失非 LRU，不作为直接替换本机静态64K）。
- [官方 FAQ与模型测评](https://blog.jetbrains.com/junie/2026/12/qwen4-35b-junie-local/)，[5090 消融](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/docs/KVQ_AND_EARLY_KV_PREFETCH.md#L218-L324)，[3080 legacy](https://github.com/JetBrains-Hardware/Strata/blob/0385cd90ced2c14380711f66916cf59e5f7c157d/docs/KV_PREFETCH.md)，[NVIDIA CUDA graph 文档](https://docs.nvidia.com/cuda/cuda-runtime-api/group__CUDART__GRAPH.html)，[CUDA stream 优先级](https://docs.nvidia.com/cuda/cuda-programming-guide/02-basics/asynchronous-execution.html)。

**Astral/台账**

- [本地 Mac→远端新主线 compare（82 commits）](https://github.com/lkyprogramer/inkling-4090-engine/compare/45822e93a88840836e6d11f1c495e8bad0ad3269...ef90d89626d868e135f58d31d1f5b62d1d42cdd1)。[SplitHead](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/ops.rs#L402-L415)，共享只借 `q8` 矩阵，不共享 target 可写 scratch `ya/yb`；[draft set_vocab](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L750-L775)，[df2_select_walk](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/dspark.cu#L618-L660)，[GDN/QSA forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7103-L7181)，[Q6 custom layout](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/gemv.cu#L72-L91)。
- [台账现况](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md)，[历史 K18/K22/K23、T44](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/04_astral_fork.md)，[T53 platform_eval](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/research/20261201/platform_eval.md#L65-L83)，[Q4 same-card NInfer](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_diag_ninfer_20261218/README.md)，[C32 A100 handoff](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)。

## 12. 最终建议

这次研究最大的差异，不在于 Fork 证明了 RTX4090 可以更快，而在于它提醒我们把**模型/草稿之间可共享的只读数据、cache 的生命周期、显存资源的实际准入台阶**当成底层优化对象。现有引擎已经跨过串行调度、单 session KV 全量重建、部分 kernel 的瓶颈。优先把 136MiB 的 Q8_0 重复消掉，再做只缩 successor 的约88MiB；如能合计约313MiB净回收且真实扩大 `(200K+2×90K)` 的容量，不需要牺牲模型质量或换专家就能获得一个具体新能力。这是当前最清楚的可实施机会。性能相关则先看图优先级和 GDN 局部融合是否还有同卡可兑现空间。Inkling 长上下文压缩是另一个值得研究的设计，但它的 K2V1 不是无损，必须与 C32 R2 的优先研究保持隔离；先拿到可衡量的质量和容量增益，才值得写 CUDA。

审计状态：三个指定模型子代理已完成；本人复核初稿、公开版本、台账、本机 checkout、关键源码及容量计算；**未运行 GPU、未修改引擎、模型、配置或台账**。下一步建议 JB00 + JB08 CPU 验证，JB01 为第一个低风险实现；不影响现有 Qwen4 生产及 Inkling A100/C32 研究。
