# DraftPort、2DSD 与 KeepL0：循环推理引擎三篇论文深度复核与独立后续探索方案

**日期：2026-12-24 | 版本：1.0 | 状态：只读研究、未启动任何新训练或 GPU 实验**

> **面向实施 agent：** 按本报告的 DP/SD/KP 各自实验合同执行，不把三个改动一次叠到同一个实验。先锁定底座、执行深度、草稿和数值布局，先 CPU/已有可授权公开离线资产，再申请独立 GPU 窗口。每项有 Feature Flag、独立 A/B、失败门和回滚。不覆盖已通过的生产 Qwen4 或当前 C32/R2 训练研究。

## 0. 执行摘要与建议

三个指定 GPT-6.2 Astra Max 专项研究分别检查 DraftPort、2DSD、KeepL0 原文、关键实验、模型资产、公开最新引擎和实验台账；综合结果不是继续泛泛推荐训练或量化，而是三条可以回答真实问题的窄实验。

| 优先级 | 新技术落点 | 实际作用 | 先做什么 |
|---|---|---|---|
| P0 | **DraftPort：直接拟合原草稿预归一化上下文投影** | 对症 R2-DFlash2 小样本 CE 微调时 selector 漂移；不改底座、selector 或 draft 主体 | 对完全相同的 R2 target token 轨迹取 R2/R3 paired tap，线性回归 R3 `Wc*y`，与原零样本、fc_only CE 进行真 OOD 对照 |
| P0 资产核验 / P1 性能 | **2DSD：按循环深度训练的并行草稿及 overlap** | **新发现：作者实际上已发布与你 A4 对应的 VarLoop Inkling drafter，R3 实测不共享 KV**。可避免先自训；对本地 T34 并非简单重跑 | 核验公开 checkpoint/tap/codec ABI，先在 A4 同模型做离线正确性/成本测试；R2/C32 继续现有 DP 线路 |
| P0 诊断 / P1 条件实现 | **KeepL0：功能性精度敏感度与等字节 K-only rescue** | 量化质量不能由最大误差/重建 MSE 或 “最后一遍一定重要”来判定；可用于混合 KV 和循环态压缩 | 将单 visit K-only 恢复和等容量 NLL/任务排序纳入原 KVarN/JB06，先不增加生产显存，不改原 FP8 |

实际最优先是 DraftPort 和 2DSD 公共 A4 资产核验，二者共享**数据采集/trace 合同**，但模型、运行路径和质量门必须分开。KeepL0 是低风险的校准方法，节约瓶颈尚未出现时不需要开新 KV 格式。它不是用额外显存换取凭空质量：应先判断在本机已缩放 FP8 下是否存在显著可挽回误差，再决定把少量资源给哪个状态。没有收益即结束，不重开已否决的全模型 persistent、R17 A1、C3b >8 或 Qwen4 循环部署。

### 0.1 版本及证据纪律

- 引擎：实时 GitHub API 查询 [ef90d89626d868e135f58d31d1f5b62d1d42cdd1](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)，2026-12-23 public main，v3.0.503 已部署。Mac 旧检出 45822e9 不用于新源码结论；未执行 pull/reset。
- 台账：[cad6f5be75ca1976d15731c4b587316bb3f96709](https://github.com/lkyprogramer/CodexGame/tree/cad6f5be75ca1976d15731c4b587316bb3f96709)，`4090-report` v3.0.505，12月24日 A100 五方向研究包。Mac 台账与远端同版本。
- 三篇原文固定 v1：[DraftPort](https://arxiv.org/html/2612.39087v1) · [2DSD](https://arxiv.org/html/2612.35772v1) · [KeepL0](https://arxiv.org/html/2612.38796v1)。2DSD 另有作者后续公开源码/权重与补充报告，区分 paper v1 和作者当前模型卡。
- 硬件：RTX4090 (SM89, 24GiB, 可见24564MiB)、Xeon Silver4216 16C/32T、62.5GiB RAM、PCIe Gen3×16，pinned H2D 约8.1 GB/s。区分 RTX A6000 SM86 48GB、L40S SM89 48GB、H100 SM90、Blackwell。文中“已实测”只指作者原文或项目已有回执；本次未训练、编译、修改、跑 4090。所有新的耗时/显存估计和验收阈值均标拟议。

## 1. 当前引擎基线及三个真正待解问题

### 1.1 Qwen4 生产状态

模型 Qwen4-35B-A3B GSQ-RCO 混合专家常驻约12.22GiB、Q6/Q8 dense、hybrid head 65536 Q8_0+其他 NVFP4、host FP8 PLE约19.07GiB。QSA 10 global、2KV heads×256，indexer4 query heads×128，pooled4-token keys，top512 blocks+≤3尾，K/V E4M3 每 `(row,head)` FP32 scale；不等于论文 unit FP8 或全 dense GQA。实际 context 206848、Pi/Codex xhigh、chat/Responses。

v500/v503 C3a 真合批已上线，**合计总 verify row≤8**，各 slot独立，修复及合并 22 PR，selftest877/877、真实客户端14步、HTTP12/12，idle1557MiB；C3b>8 结案。当前 200K 主会话约247tok/s，1/2/3后台约224/200/202tok/s；恢复时序由 C2/C3 管理。历史 V503 的对照不是重用旧 4GiB reserve（用户明确无需固定4GB）。解码多行验证 C0 基线 1..8行 4.40/5.38/6.11/6.48/6.85/7.27/7.64/8.02ms；9 行切换 prefill-route 22.91ms（不是已知 register spill 根因），16行路径曾12.61ms但聚合没过门。该 8-row 证据为 Qwen4 专项；**不能直接作为 Inkling 的同样核耗时**，本次 Inkling 原型保守采用≤8 row 初始预算，真实适配由独立 shape/成本复测。

Qwen4 loop LQ-R03 的 T3 思考 token −16%/−9%，单 token慢约1.9倍导致墙钟 +72–75%，T2仍+23–28%；未证明部署价值。C32 训练及 R2-DFlash2 研究是 Inkling 主线；不应用三篇论文为未过教师门的 Qwen4 启动 QLoRA 或更换已微调的生产草稿。[v500](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv3_deploy_20261223/README.md) · [v503](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md) · [台账 LQ](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L2916-L2945)。

### 1.2 Inkling：区分 A1/M 原生、A4 研究、C32 R2

- 24物理层，prelude6/core12/coda6，R1/R2/R3 visits 24/36/48；权重可共享不等于状态可共享。SWA window1024、全局层物理5/11/17/23；R3 global8 visits，R2 global6，R4 10，R5 12；每一 visit 的 KV、shortconv、控制器和 message state 正确独立。实际 `slot`, `physical layer`, `visit` 三套编号不能混。旧 DSpark 和 DFlash2 的 R3 taps `[5,23,41,48]` 是 visit 序号，最后一个为最终 norm；新 R2 taps `[5,17,29,36]` 不是照搬比例映射。
- A4（TML-d24-varloop-research）T32 历史 R1/R2/R3 plain272.7/184.5/139.3 tok/s，DSpark200.2。浅/深 agree R1/R2 对 R3 90.2%/93.5%（A1 对应70.6%/76.4%），**高一致率仍没有证明深度投机快于 DSpark**；T34 已 NO_BENEFIT。该组不是 C32 R2 实测。A1 T53 200Ki 全局FP8 plain84.5、DFlash2 181.4、DSpark138.3；跨模型的宣传倍数绝不能相除。原 T53 GPU memory峰值 plain22496/DFlash2 23566/DSpark24050MiB。
- R17 无训练将 A1 第3遍预填 KV+conv 复制第2遍失败：8K/32K/130944 mean KL .028/.0621/.0636（门 .0061/.005/.0057）；A4短档8/32K与噪声相近不意味着 A1 或更长、真正训练后 R2、共享远历史都通过。R17是浅预填复制 **深遍状态**，2DSD共享 **已完成 token 的最后遍 KV**，不是相同算法；仍说明不能把共享 conv/KV 默认安全，更不能把 early-exit 当成 lossless。
- T44 全局 E4M3 scale-per-row/head 已实测；K18/K20多行注意力、K22 fused prefill路径、DFlash2 window环与 DSpark FP16 local ring 已有。短窗 attention 不必为此重新量化。

台账：[T32/T34、历史合同](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L39-L43) · [R17](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L382) · [T53](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/research/20261201/platform_eval.md) · [kernel/state prior](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/04_astral_fork.md)。

### 1.3 v505 A100 新结果：需要保留的优先序

[完整 handoff](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)，[D1报告](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md)，[D2报告](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md)。Run ib-20261223134719-3fffbd，A100 SXM4 40GB，PyTorch BF16。D1 C32 控制器+delta_query 28.42M参数（BF16约54MiB），在 M R2 zero-shot NLL3.2636→2.2391 差距闭合87.1%，accuracy +.1562 CI[.0312,.2969]；R1不变、R3未退步，但为单续写任务，未证明真正多 token agent/long context。应先**在 4090 原生质量门确认 C32 R2 有价值**。本文 DP 用 A100/reference 数据可先离线，与部署验收独立。D5 Pass1 sensitive 与 H128 动态保护是 activation fake INT8，不能等价到 KV cache 量化，也不能直接宣称 SM89 INT8真实提速。分别冻结 D1/D2/D5 的身份，不同时改变它们。

D2 真正问题不只是 NLL：同模板测试24条的 `fc_only_dpace_sel` 得5.0856 accepted，对照4.2558；真 OOD只有16条、928重叠blocks，3.3976→3.2414，差−.1562 CI[−.3588,+.0259]。原 raw3.1897→3.3545有收益，选择器贡献+0.2079变成−0.1131；不仅仅是数据量不足，可能是 context representation 到已训练 drafter 的分布漂移。**这正是 DraftPort 要针对的可证伪假设，而不是已被证实可修复的结论。**

## 2. DraftPort：针对 D2 的选择器分布漂移

### 2.1 原论文究竟做了什么

[原文 §3.2, Eq.4–8](https://arxiv.org/html/2612.39087v1#S3.SS2)：不重训草稿器，而是利用新目标的隐藏状态，从小校准集监督到旧草稿熟悉的**投影后、RMSNorm 前**特征。先按深度比例选候选 taps，在新目标生成轨迹上将同一 prompt+response 输入 source 和 new，得到成对 `x_t`,`y_t`。旧草稿依赖 `Wc*y_t`，因此直接设 `z_t = Wc*y_t`，拟合线性权重和 bias，并把原投影**换成**新投影，而不是多堆一个变换。其余网络不改。对不同 tokenizer，作者按 message内字符末端对齐 tokens、解码时把 source draft 转文字再 retokenize；本地 M/R2 与 M/R3 同 tokenizer，应按完全相同 token IDs/绝对位置，不采用文本对齐或 UAD（更容易引入误差、不需要）。

数学（列为 token）：`X∈R^(K*dnew × N)`, `Y∈R^(K*dold × N)`，`Z=WcY`。优化 `min ||WX+b1^T−Z||²_F+λ||W||²_F`。中心化 `Xc=X−μx`, `Zc=Z−μz`，`W=Zc Xc^T (Xc Xc^T+λI)^−1`, `b=μz−Wμx`；用 Cholesky/solve 而不是显式求逆。原论文在 held-out 20% calibration 选 `λ∈{1e−6,…,1}`。推理 `RMSNorm(Wx+b)` 后既有各层 draft KV projection；source teacher 不在运行时参与。若改用平均损失 `||...||²/N`，相同 λ 数值不等价，须明示 `λ_eff=Nλ` 或按 trace/variance归一化并记录。

### 2.2 作者实验与真正可比基线

| 作者实验条件 | 关键数据 | 对我们可推断（非4090数据） |
|---|---|---|
| A6000，DFlash block16，1024校准样本，Ministral-3-14B（原暂无专用drafter） | Qwen3-4B-DFlash greedy 2.60× vs AR；sampling 2.33×；同 embedding 公式可跨模型 | 不是现有高效 DFlash2 额外+160%；跨 tokenizer/任务条件不同 |
| Table4 三基准 ablation | 训练 regression `accepted3.34,2.49×` vs 只用 token CE `2.72,2.03×`，随机投影`1.03,0.76×` | 投影空间对齐具有可证伪价值；**CE臂从随机W初始化**（附录B.4），不能直接声称比本机 W0 初始化 CE 强 |
| 已有专用 DFlash 的目标（Table3） | 保留91–98%平均接受长度、95–102%专用草稿速度；Qwen3.6-27B 97–101% | 不是替换当前已质量验证的 Qwen4 专用草稿的证据；只有新target变化才有迁移价值 |
| Fig3 训练成本 | 适配75.7 GPU-min，达到2.87×；从零训练约110 A6000 GPUh 达同级（≈87×计算预算差） | 省的是适配计算，不是推理速度变87×；附录阶段39.8分钟生成、6.4抽取、29.6求解，阶段峰值29.8/35.1/25.2GB，均不能默认4090装下 |
| Fig4 calibration | 64–4096，256前快速改善，1024达4096吞吐约98%，三独立采样种子 | 支持小数据阶梯，但本机长 agent/中文/tool真实 OOD 需独立验证 |

原文 [§4.1](https://arxiv.org/html/2612.39087v1#S4.SS1) 部分 Qwen3.5/3.6 使用 SGLang 支持 recurrent rollback，27B 用TP2，其他为 Transformers default，B1；附录 B.1 英文四类、生成上限256、禁 thinking、文本≤4000字符。原文与本机 8-row DFlash2、selector、QSA、长128/200K明显不同。模型 A/B 本身变化（参数、tokenizer、dtype、draft体积）；纯 token CE 随机初始化不等于 D2已有 fc initialized W0。我们加入**相同数据、相同初始化、相同可训练参数、selector保持冻结**的公平对照。引用 [Table 1/3/4、Fig3/4](https://arxiv.org/html/2612.39087v1#S4) 及 [附录 B.4/B.5](https://arxiv.org/html/2612.39087v1#A2)，不把宣传“无训练”等同不采数据/不拟合。

### 2.3 当前 D2 与原论文之间的具体差异

D2 `d2_fc_only_dpace` 可训练 `fc+hidden_norm`=21,235,968参数，`d2_fc_only_dpace_sel` 加 selector projection=21,825,792，目标 token CE + D-PACE 位置权重及 selector CE（不是源 R3 特征监督）。在64同模板小样本同分布接受长度可好看，跨模板总接受下降。已有 OOD 16条只是诊断，不可再用作超参数选择后的盲测。原 D2 `seq_bootstrap_ci` 两臂独立抽样的脚本错误已在报告重新按同索引配对，**不要以928重叠窗口作为独立样本**。

**数据缺口已确认**：[d2_verify_and_extract.py L282–305](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d2/d2_verify_and_extract.py#L282-L305) Gate1 是 R3 自己生成的前16题，之后 `del taps_g1`；[L307–353](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d2/d2_verify_and_extract.py#L307-L353) 套 C32 后重新生成 R2 trace、只保存 R2 taps 和 ids。不能说 v505 已经有 paired teacher data。应该复用 R2 ids（如资产经授权可用），另用未套 C32 的 native M/R3 teacher-forcing 相同 IDs，包括 prompt 和 R2 生成 tokens；**绝不独立生成后按位置拼。** 原 R3 是草稿真正训练目标，不能把另一个 A4、Base 或 C32/R3 伪装成 source。

[Python 参考](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d2/d2_dflash2_model.py#L205-L249) `fc` bias=False、`hidden_norm(self.fc(ctx_feats))`，最后 tap 是 final normalized hidden，不是最后物理层输入。[L293–338](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d2/d2_dflash2_model.py#L293-L338) 前三个取指定 visit 输入、最后用模型 final hidden；`embed_norm` 必须复刻（D2漏它时最大差32.359，修后0）。同 BF16 batch MoE 路由差已知；必须固定 `bs=1,LPW_CHUNK=8` 的关键数值参照，不用不同batch/不同模板/不同 teacher 的数据当 paired regression。

### 2.4 SM89 适配：只换既有 FC，bias 不是免费功能

真实 [dflash2.rs L238–246](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L238-L246) `fc.weight` shape `[2304,9216]` 加载 Q8、未读取 bias；[Df2::store_ctx L329–357](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L329-L357) gather4→quant→FC GEMV/prefill MMA→`add_rms_q8(hidden_norm)`→每 draft layer K/V投影；[draft L410–419](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L410-L419) 才做 LM head/top16/selector；[inkling.rs L1124–1148](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1124-L1148) 硬验最后 tap=n_slots。原权重走现有 Q8_0 路径（每32值34字节），FC 21,233,664权重，BF16 40.5MiB，FP32 81MiB，Q8_0 ~21.52MiB（只计该矩阵），与旧尺寸相同。替换权重不增加常驻 FC，不把新W作为叠加 adapter 多一次矩乘。原 hidden_norm、selector 全部冻结。R3模型本体不驻留 production、只离线提取标签。

分两臂：

- **DP-B0（无偏置）**：`min ||WX−Z||²+λ||W||²`，未中心化 ridge 或锚定 `λ||W−W0||²`（后者为新的本地正则对照，论文原λ||W||²）；可完全沿用现有数据/加载/FC计算。不能把中心化求解结果直接丢bias当正确 B0。
- **DP-B1（真正 affine）**：中心化求解 `W,b`，b2304个值≈4.5KiB BF16/9KiB FP32；仅它在离线 OOD 比 B0 显著改善，才单独增加可选 `fc.bias` schema，通过原 `add_rms_q8` 同等数值约定在**归一化前**加 bias。旧 loader 必须明确读/验证，缺/多错误 shape fail closed；bias 不能塞进 RMSNorm 权重或默默忽略。测试 `b=0` 原路径 bitwise，对照 FC+b 的 CPU oracle，在1..8、chunk2048、末层；bias新增每行读+one add/link，实际 wall 测，不预告 0 开销。

#### 资源账（只估算设计，不是当前实测）

`D=4×2304=9216`, `H=2304`; FP64 流式统计 `Gxx=D×D×8 = 648 MiB`、`Gzx=H×D×8=162MiB`，总810MiB，不含 Cholesky workspace/均值/分片/求解临时；CPU能承载，GPU常驻需要再对账。`X` BF16每 token18KiB、`Z` BF16每 token4.5KiB，仅保存成对 X/Z 每32768训练 tokens≈720MiB、1M tokens≈21.46GiB；若额外保存全Y再多18KiB/token。建议 teacher结束后只持久化 Z 和必要 identity，不保存双份 long context raw taps 于 GPU。对 1M token 建 Gxx 算术约169.9 TFLOP、Gzx约42.5 TFLOP（含 multiply-add×2），CPU/BLAS 也非免费；先 8192/32768/65536 分段 pilot 评估 wall/RAM/disk，256/1024样本具体 token总量明确限制。可以保留 streaming sufficient statistics（`n,sum_x,sum_z,sum_xx,sum_zx`，FP64），merge 独立分片并中心化（必要时稳定在线 covariance combine，避免 catastrophic cancellation），不在24GB同时 load R2/R3。另外附 `Gram` condition/cholesky residual；λ保证正定，退化时 anchor ridge/分块正则是独立候选而非默认偷偷修改。运行 time/shape 以实际报告为准。

## 3. DP：后续可直接执行的探索合同

### DP00 目标与配对轨迹合同（只读/CPU先行）

- 冻结 target checkpoint、C32 delta、tokenizer、chat模板、source未改M/R3、原 `incoai/Inkling-2-Mini-DFlash2@4f9088e` 81张量、R2 taps `[5,17,29,36]`、R3 `[5,23,41,48]`，训练/数值 reference dtype、model backend fingerprint、graph/tmax。C32 R2质量主计划先过，DP零样本/离线不影响它。不能读取用户生产留存请求/私有草稿数据；公开任务/用户已授权研究资产/合成多领域文本，固定 seeds，代码/YAML/SQL、中文英文、工具调用、长文位置、难例。
- 保存 `pair_manifest`: request_id, doc_family, prompt_hash, token_length, positions, exact ids digest, source/target/adapter/visit mapping, split, projected label hash。teacher-forced source 的同位置取 `z=Wc*y` **RMSNorm前**，对 R2同位置取 `x`；source、target forward 不在同GPU常驻，可以串行按 shard。模型源检查 BF16 batch/chunk seed相同 reference；遇未知编号或 padding/EOS/anchor mismatch 一律报错，不补齐；负控交换 trajectory ids/层号必须拒绝。
- pilot 64/256独立文档（不是64条重叠模板）→1024；只有扩展有增益再5K。分 train、内部20% dev（λ和候选选择）、封存 fresh跨域测试/长文集；之前16题OOD仅作为回归报警，不用于调λ或最终NI。避免 prefill采样一票否决生成域，可预注册 prefix vs completion比例；每题/各 domain 预先权重相等或按真实使用权重冻结，长文不能在训练集“无限重复”占据所有监督。对每次样本抽取报告 n requests/n unique tokens，而不是重叠windows。

### DP01 线性拟合与公平分臂（无需先上GPU）

| 臂 | 模型和训练 | 目的 |
|---|---|---|
| A | R2+C32 + official remap R3 draft，原FC/原norm/selector | 当前最强零样本基线，按同 OOD 重跑 |
| B | 同数据 W0 initialized fc-only token CE、norm固定、selector冻结（D-PACE权重独立）；可单列 v505历史 fc+norm+selector | 强于论文随机W CE对照，防夸大回归收益 |
| C | DP-B0 无bias ridge to Z，norm/selector冻结 | 最便宜可直接 loader兼容 |
| D | DP-B0 anchored ridge to W0，同预注册λ格和同数据 | 判断小样本拟合是否需保守锚定 |
| E | DP-B1 仿射 ridge，norm/selector冻结 | 仅看b增量，不先写runtime |
| F（条件） | 优胜投影 + 小步 CE/feature regression penalty或冻结/强正则selector | 仅 C/D/E 的 OOD 有真实改善才进入，不能自动复用64模板winner |

先用 CPU oracle 小 synthetic `X,Z`（已知 W、b、rank deficiency、零输入、极端映射、相同 token ids）验证无bias/有bias解法、dtype转换、分片merge和独立 sum/batch矩阵等价；数值误差容差由 FP64 solve condition/残差定义。回放同样本保持 teacher-independent dev selection；报告 `pre_norm MSE/r²/cos`, normalized cosine/NLL、每层 drafter context KV difference、raw与selector后的 accepted（含 anchor/bonus的计数明示）、p1..p7 prefix survival、candidate top16覆盖/score/rank/margin、采样 q/selector实际分布、接受长度成本。模型特征拟合程度只是中间指标，**不能用低 MSE 或 raw接受改善代替最终 sel**。冻结 selector 并不保证 selector 贡献必然保留。

### DP02 质量与速度门、4090集成（条件性）

历史 cross-template baseline 3.3976 sel；即使假设 raw3.3545 完全恢复旧 +.2079，合3.5624，同轮耗时不变约+4.85% 吞吐（不可当预测实测）。若希望吞吐≥+5%，新轮耗时+2%，则要求 `accepted ≥3.3976×1.05×1.02=3.639`（+0.241）。通式 `S=(a_new/a_base)/(t_new/t_base)`。任何训练臂主要终点是实际 `(committed / end-to-end wall)` 与真正的 task success，不是虚构 greedy 独立窗口平均；若新特征导致 proposal分布变化，target greedy最终输出应仍与同 R2 plain 一致（依项目实际 numeric contract），sampling 则复用原 rejection sampling 的真实 q/p 或同随机带测试，不能从分布正确推导各实现同 seed 逐串严格相同。

前置质量：C32 R2 真实多 token task、long-context/工具命令成功率与 R3 强基线按等任务/等墙钟，配对 task NI 下界≥−1.5pp（提议，取当前更严格门），旧 R3/R1不改变；无长任务能力就不要部署 R2 草稿。DP OOD最终sel平均净增≥+0.20 token/round 且按 request/document paired CI下界>0 为进入GPU pilot门；selector相对 raw 的贡献不负（并分域看近零），NLL和候选正确性兼容原合同，若CI跨0 HOLD；不允许取最佳同模板指标替代。目标 holdout 预先分层并建议≥128 requests early、≥384 independent tasks decisive；预算不足则明确 inconclusive。速度验收用 guard `a_new/t_new ≥1.05×a_base/t_base`、paired CI下界>0，P95 TTFT/ITL≤1.03，新增成功任务墙钟−10% 或足以跨项目既有 R2/R3 success-time gate，并与**最强 R3+DFlash2/DSpark 与 R2 plain**分别对照。不能只比原 AR。

Runtime：优先导出 C/D 的 `fc.weight`（仍原81键、正确 dtype/shape、保留其他权重 SHA/hash），带模型/plan,taps身份额外 manifest；转换 Q8_0 后先 PyTorch ref vs 4090 同权重输出与 accepted；Q8量化若对 dtype敏感另设 arm，不把 BF16结果默认为 Q8一致。提议 `ASTRAL_EXP_DP_PROJECTION=<asset>` / 默认不设、拒绝 identity不匹配，切换后 cache 与 graph重新生成；E若过门再写 optional bias loader 和 gemv epilogue、严格 schema，旧 checkpoint不受影响。`store_ctx`、append/prefix reuse、rollback、tmax/nonaligned tail、cancel、reset、alternate drafter 和 `ASTRAL_PASSES`/R2 tap验证；短/32K/128K/200K 逐档，实际 frame 限制未过则停止。先小窗 20–40min 探针，再独立窗口 A/B/A 至少3次同题、同 seed、same GPU clock、实际 acceptance/round time。任何模型质量不够、selector OOD负收益或只对既有模板有效即保留离线结果，不交换生产草稿。DP0/DP1 可以不占用4090运行；需要源/目标大模型特征时按实际可用设备单独批准，不能因本报告恢复过去停止的 Colab GPU 重试。

## 4. 2DSD：最重要的不是论文倍数，而是已存在 A4 专用权重

### 4.1 算法：Token × Depth 的投机，不是多次循环早退

[论文 §4.1 / Appendix B](https://arxiv.org/html/2612.35772v1#S4.SS1)。设目标 R 遍，深度 `0<r1<r2<R`；使用共享的 depth-conditioned block drafter，在浅遍的中间状态并行预测 k−1 个后继，目标块在不同 depth-stage 处理；浅层 posterior 检查 proposal 的合理性（early verify/proposal refinement），若有价值则在更深 `r2` 处以当前可信前缀生成新分支；最后 R 遍的目标分布对候选路径作最终接受/rejection，非前缀或失败分支弃掉。能在先前 token 尚未完成深遍时处理新 token的浅遍，依赖同 depth 同 path 的因果关系。不同 `r1/r2` 和候选生成量影响并发成本；它不是让准确率较低的早期 readout 直接成为最终答案，也不是原有 T34 的单 token early exit。只有最终目标完整、所有 causal ancestor 状态与真正 target 相同、拒采解释所用的 proposal q 正确，才能谈 greedy等价或 sampling分布等价。证明不覆盖近似相同的 state、不同 kernel roundoff或共享KV改变底座分布。

论文 shared-KV 独立变化：[§4.2](https://arxiv.org/html/2612.35772v1#S4.SS2) 使用已 committed old token 的最后遍 KV 作为远历史，保留一段 in-flight local window 的每一遍 KV（作者 R4×k16=64），避免等待先前 token深遍；Ouro需128M token适配，Dory1.0无需同式训练。它不是 R17 中直接拿 pass2 全 state 代替 pass3，也不是共享短卷积/控制器；改变原模型注意力历史仍是质量近似。对 Inkling 默认**不共享**所有 target KV，且不能共享 shortconv、controller 或 message gate state。用户既有量化/循环质量优先，禁止把这两个优化绑一起。

### 4.2 原论文、更新稿、官方资产：三个不同证据层级

**arXiv v1** [Table1/2/3/4/5](https://arxiv.org/html/2612.35772v1#S5)：Ouro1.4/2.6 Thinking、Dory1.0-4B、R4、H100 NVL B1，greedy与 T=.6,p=.95 sampling，DFlash block16。2DSD相对 native AR 4.50–7.64× greedy、3.58–5.53× sampling，相对强 DFlash 1.20–1.63 和1.06–1.45倍；不共享KV的 greedy 5.17/7.30/4.22、sampling 3.80/5.22/3.45（AR相对倍数），共享增量约3–10%吞吐差；Ouro hard 32K quality 50.95→45.49、58.49→51.36，适配后49.41、57.06，不是逐位。GPU/训练账：128M tokens 4 H100×3.4–6.7h 进行共享适配，另每模型 depth-conditioned draft六 epochs；performance主表过滤截断且高度重复响应，完整表另有结果。v1 还在 **L40S SM89 48GB** Core B1 greedy 测到2DSD/DFlash 倍数：4.88/4.10（Ouro1.4）、8.56/4.00（2.6）、5.19/3.14（Dory）。同 Ada 非本机4090、不同显存/模型与 backend，且含sharing；只是架构上存在证据，不代表本机相同速度。

**作者更新稿** [Dec20 updated PDF](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/paper/2DSD_updated_261220.pdf) (作者 GitHub 固定 `a9eb1a82adca6181a6411f2fd0edd2c86af66ad7`)：追加了 DFlash2 更强基线与真实 Inkling A4 数据。无 sharing 的三模型相对普通 DFlash2 greedy 1.13–1.47×、sampling 1.05–1.36×；表6 L40S 的更新稿普通 DFlash2 / 2DSD Ouro1.4 4.94/7.05、Ouro2.6 4.86/10.58、Dory1.0 3.77/5.89（无 Inkling L40S）。更新表13 A4 R3（不共享）：greedy official MTP 2.77× AR→2DSD 3.71×，+33.9%；sampling 2.64×→3.13×，+18.6%；仍是跨运行时，不是同 drafter/同 runtime仅变调度的消融。**新稿 R2 反例** Nanbeige 总R2，2DSD greedy2.63× < 普通 DFlash2 3.14×，sampling2.26× <2.85×，R1对R2 greedy agree49.8%。只有一层中间深度时，分叉 r1<r2<R 根本不合法。另 Ouro1.4 更新表12 early-only r1=2 (818.8 tok/s) > 分叉最高793.9；原始v1该模型也有 early-only 648.7优于fork629。故“多一个分支就快”被作者数据反驳。**先单浅点，再考虑第二点/分叉**，不能一开始就完整2DSD树。

**公开模型卡证据（专门对本项目 A4）**：[repo README](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/README.md#L46-L105)、[HF card](https://huggingface.co/minseo25/2dsd-inkling-2-mini-varloop-dflash2-drafter)、[固定config](https://huggingface.co/minseo25/2dsd-inkling-2-mini-varloop-dflash2-drafter/blob/db287d0c6c9298ddb114f1a4c2bbe3f962b51560/config.json)，权重 revision `db287d0c6c9298ddb114f1a4c2bbe3f962b51560`，Apache-2.0，target `thinkingmachines/TML-d24-varloop-research`（config target revision 657b53ba…，与本项目A4同 checkpoint 家族，实施仍核验精确 weight digest）。卡片 R3 B1 greedy H100 NVL，7任务 decode throughput（过滤重复），AR/MTP用官方vLLM镜像、2DSD用作者 runtime；不共享 target KV，训练R3、延伸R4/R5，**未声明 R2 或 A1/C32 支持**。Drafter训13K prompts ×20 epochs，深度采样概率 (.5,.25,.25)；不需用户先付同等训练成本，但需要对其现成资产做兼容和验证。

| R3 A4 作者报告 | avg tok/s | 相对条件 |
|---|---:|---|
| 官方 AR |92.4|H100 NVL native，非 Astral |
| 官方 AR+MTP |256.1|最强公开官方 baseline |
| 2DSD + DFlash |277.6|同 repo作者消融，背后结构有别 |
| 2DSD + DSpark |327.1|约+27.7% vs官方 MTP |
| 2DSD + DFlash2 |342.7|+33.8% vs官方 MTP；+4.77% vs自己 DSpark，不能都归因于2D调度 |
| R3 greedy 平均质量 |原生79.2 / MTP79.7 / 2DSD78.2|−1.0pp vs AR，−1.5pp vs官方MTP；作者归因不同GPU kernel路径，不是本机 bitwise proof |
| R4 / R5 |320.1 /253.1|相较 AR73.0/60.3，只有 AR 对照，R3训练模型延深，不是比 R2 部署快 |

作者未给**相同 A4 新 drafter 的末遍单轴 vs 同 drafter 2D**结果；因此我们必须新增该消融，不能把新的 draft checkpoint、不同量化、不同 runtime、分叉调度的收益混在一起。当前 A4 最强本地 DSpark200.2 是历史短档基准，A1 200K DFlash2 181.4 是不同target；342.7/200.2 的比值没有可比性。

### 4.3 公共资产实际 ABI（不是直接替换 native DFlash2 的通用 GGUF）

子代理只读取了 safetensors header 的 HTTP Range（未完整下载权重）；实际文件1,111,669,848 bytes，81个 header entries，FP16/BF16类型以 header为准，此 drafter BF16，`fc.weight [2304,11520]`、`candidate_selector.hidden_projection.weight [256,2304]`、`layers.0.self_attn.k_proj/v_proj.weight [1024,2304]`；无 depth embedding tensor。明确 `input_format=loop-context`：已提交 token 用最终 R 深度特征，branch in-flight token 用当前 branch 深度的5 taps（同物理24层的层输入 `[2,7,12,17,22]`，R3展开`[2,31,36,41,46]`）。5路拼接11520宽，不能把第5tap丢掉或与原四路 FC 凑维度。config 模型 hidden2304、5 draft layers、8KV×128、block8（1 anchor+7 draft），**全 attention，无滑窗**，max_position_embeddings65536，mask ID200058、selector rank256/top16、softcap30 after correction、conv2/group16。不能假设与现有原模型的 2048 window 相同或直接支持200K。

现有 loader [dflash2.rs L8–16、L76–104](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L76-L104) 要4 taps、非空window，[L234–243](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L234-L243) FC必须4d，[L269–281](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L269-L281) cache为ring。新权重难点不是训练成本而是**多深度特征视图、草稿全历史 KV、跨树状态**。原作者 [inkling2_2d.py L57–111](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/v1/spec_decode/inkling2_2d.py#L57-L111) 明确查FC宽；底层源路径可从 [twodsd.py](https://github.com/SqueezeAILab/2DSD/tree/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7) 配置定位，作者 Inkling 公开 API 强制不共享KV。不能因为实验 runner 另有共享 flag 就认为 A4 自报是近似版本。上游有关 packed/Humming fallback 估 dense 49GiB vs18GiB weights，RTX4090 24GiB 不能直接启动其未改整套 vLLM fork。应从公共 HF 权重 metadata 和小 eager/reference pilot 开始；不下载完整大模型到用户电脑、不开GPU、许可/空间待批准。代码不同许可证与模型 Apache2.0 分开核对，不假设任何整包可以直接迁入。

### 4.4 容量与并发成本：8 是 block width，不是树总行数

新 drafter full KV = `5 layers × 8 KV heads ×128 ×2 K/V ×2 bytes = 20,480 B/token = 20 KiB/token`（BF16计划）。

| 上下文 | drafter KV 仅已提交历史，理想值 | 说明 |
|---|---:|---|
| 8192 |160MiB|适合先短档原型 |
| 32768|640MiB|与现有窗口草稿不同，需要 peak census |
| 65536|1280MiB=1.25GiB|config声明上限，不等于4090能放下 |
| 204800|4000MiB=3.90625GiB|**仅算术外推，超配置，不支持/未实测** |

原本 2048-window同形状理想40MiB（实际 block/padding更多），新增全历史资源明显。将新模型强裁2048或启用低比特是新的近似研究，需先对 proposal acceptance 单独测，不保留作者宣传性能假定。作者增量计算 verified feature 的 FC/KV 后可丢 raw feature，不必长期保留5路 `2304×2×5=23040 B/token`（32K约720MiB），否则容量全被吃掉；保留在飞 lineage的原特征与必要处境。

执行侧 target path 的 [looped_2d_finalized.py](https://github.com/SqueezeAILab/2DSD/tree/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7) 检查各 path浅层结果，再对全树 active nodes 进行一批 target call；`drafting_grid` R3/k8 的 span0,4,8,12,16 / leaves1,2,3,4,6,8 是 **drafter CUDA graph padding桶**，并不是 target 总行≤8；`inkling2_graph.py` 宽分叉可超桶再按64对齐。迁移到本地，必须分别统计 `live target token rows`, `active token-depth cells`, `padded rows`, `per-depth kernel launch`、`number of branches/inflight anchors`，不能将 `k=8` 当作整树只有8行。候选初期人为上限**目标合计每次4/6/8行，含 anchor、所有当前 depth 和 siblings**；多个 depth at once 的访存/compute 未必能共用，另用 `work = Σ_rows executed layers + draft/graph/rollback overhead` 约束。实际路径若不能保证≤8，fallback to same-target 1D，不扩大树。

近似成本模型以同 checkpoint当前生产 kernel microbench的 `C(n,r,ctx)`（每个 depth/n/ctx实际 ms）展开，`T_total=Σ C + propose + pack/pad/branch state copies + commit/rollback + host/graph overhead`，`goodput = committed_new_tokens/T_total`。计算 overlap 的工作量和真实 GPU critical path，而非把所有并行层耗时取max，GPU同芯片资源竞争仍会串行。A4旧 DSpark 200.2tok/s相当4.995ms/committed，仅作预筛；欲+10%，新每 call8/12/16ms必须≥1.76/2.64/3.52真实commits/call；若回合需多个call则按整个相同输出路径累计时间，不能把ORACLE committed加在不同call上多算。新基线 A4 DFlash2/DSpark 需现场后重设。

### 4.5 与 T32/T34/R17 既有负结果的精确关系

T32 的 A4 R1/R2 top1 agreement高，但逐 token浅草稿估约180tok/s，低于 DSpark200.2 的 +5%继续门；T34 NO_BENEFIT 主要证据为估算/合同没过而非作者2D多 token drafter在本机已经测试。2DSD 真正新增 **浅点上下文的专门 block drafter、depth-aware stage的异步流水、公开权重**，足以重审，但只做低成本 oracle，不重启此前否决的单 token浅草稿/无训练直接复制 KV。R17 已证明 A1 不可直接替第三遍真实状态，因此这里明确所有真实 target最终R遍 state uniform，surface final token lossless不是放弃目标数值状态。A4 R3 与 C32 R2 的身份不互换，2DSD R2 外部反例是决策信号，优先让 DP 的 R2 one-dimensional DFlash2先达到真实质量与吞吐门。Qwen4 循环仍保持停线。

## 5. SD：A4 公共 2DSD 草稿与候选调度的独立探索

### SD00 P0 元数据/参考接口（不占 GPU）

固定 repo/HF/target hash，确认公开 A4 precise checkpoint与用户量化版本，核验 5 taps映射、层输入/hidden、FC shape、mask id、RMSNorm/target embedding、head/softcap、conv gate/group、rank256/top16 codebook、K/V shape、dtype、vocab map/terminal layers、window未设置/不支持的 contexts、license。Safetensors header 81 keys已查，只需匹配 schema，完整权重下载另约1.11GB+相应模型/磁盘，不在研究任务中擅自安装。旧 native `dflash2.rs` 不支持5 taps及无sliding，原 `Spec::new` 的 capacity/window contract不能硬塞。初期 reference experiment 可用作者 Eager/PyTorch 小数据或测试专用模型（小 toy 仅证明序列因果），不必搬整个 vLLM/Humming fork；先看实际授权可获得的 GPU/RAM空间。

### SD01 P0 分离“新 drafter”与“2D 调度”的成本和质量

冻结同A4 target R3权重/quant、tokenizer/prompt、cache格式、R=3且不共享 target KV、独立 branch state（支持的context）。各臂在同一运行时、同一时间窗尽可能使用同 target算子：

| Arm | Proposal/pipeline | 回答 |
|---|---|---|
| A | A4 plain greedy/sampling | 真输出参考、target成本 |
| B1/B2 | 本机已有 DSpark / 现行 DFlash2（A4可用验证后） | 找最强基线，而非只比AR |
| C | 新公开 2DSD drafter，**末遍 R3 单轴**、block≤8、无 earlier draft/deeper branch | 新草稿本身贡献多少；不必先写树 verifier |
| D | 同新 drafter，**单一早期浅点** r1=1/2，仅 linear promotion→最终R3；单path | 隔离深度 overlap价值。每条path按依赖做最终验证，拒绝不保存未知的 sibling |
| E（条件） | 同 drafter 的 r1=1,r2=2 final R3 双读出，先冻结晋升/替代（只已证实 lineage），再小分叉≤8总rows | 增量分支是否抵消额外state/verify成本；不保证必须做 |
| F（仅触发后） | 从已正确的 E 进一步放宽预算或实验新 draft窗口/FP8 | 单独合同、数值/容量测试，不打开本地已关闭的>8策略 |

用已冻结 A4 真实 greedy/sampling（不能轻易读留存请求；公开/合成短代码、数学、工具、长文）收集每次实际 `depth1/depth2/depthR` readout、同 branch前缀下 proposal的 survival/hit depth、target stage time、真实 accepted、per branch extra work、cached frontier、packing/padding实际工作、`p/q`、rollback/commit costs。必须按序列/任务聚类，而非同一重叠猜测多次算收益。测试小集合32–64 dev足以淘汰低ROI arm，再扩128/384独立任务。若新 draft C 本身提升，先保留 C单轴研究/普通 verify；若 C不如已有最强 B，2D D/E只有离线 cost oracle 显示有实质≥10%潜力才进入。若直接使用论文 drafter 也过不了 codec/shape/数值入口，仅记录资产研究，不改变训练主线。

### SD02 P1 先独立状态模拟与因果验证，不直接实现全树核

本机 [StateTxn L149–175](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kvcache/src/lib.rs#L149-L175) 只有单一开放的 linear prefix，第二个 begin被拒。它天然没有 sibling lineage；position-indexed KV visibility truncate无法识别同绝对位置的 sibling。上游实现 `inkling2_2d.py` 每节点独立 kv 和四路 shortconv (K/V/attn/MLP)，最终沿 ancestor 顺序逐 depth commit，兼顾 loop bank/coda。**不能仅添加 tree mask，还要保留每一节点的 recurrent/conv以及 loop message state。** 应先利用今天的 FV/JB08 轻量协议验证 test seam，定义只在实验路径出现的 `NodeKey(seq,branch,parent,pos,visit,pass,generation,model_hash)`、`ReadyMask(known_visits)`、`DraftContextKey(seq,branch,anchor_abs,depth,feature_digest)`，canonical committed bank 不改写，branch provisional分开。最短线性路径先用独立 scratch和已有 StateTxn contract，不能让同一个 StateTxn 同时持两个开放事务。

CPU tiny deterministic oracle（非模型质量）为每个 node/visit 保存 hash，真实依赖：同一 token前一 visit、同 pass因果 ancestor 的 KV/conv，loop相邻 pass message；global/coda输入最终真实前缀。动作 `propose`、`advance(cell)`、`freeze()`,`verify_final`,`commit(accepted path)`,`rollback(other)`，final committed 只能是目标真实 path 全部必需 visits 完成且按 token 连续；不将 bonus视为已消耗；枝上更深计算必须是真 ancestor 未被reject的状态，不能读另一枝 cached tap。所有 discarded branch map/fp8 scales/curve、conv输入、controller/message buffer、draft prefix KV/selector state一次退役；若取消/重放/晚完成，遵守 FV01 I1–I9，graph与copy引用保留到 proof complete。Graph key含 slot/generation/depth plan/tap count/branch形状，immutable state共享仅在完全相同身份，`R2` 和 `R3` 不复用错 cache。贪心 oracle compare sequential fold，故意错祖先/少遍/整branch commit/错误短卷积/旧generation/未提交状态泄漏必须 FAIL。

| 负控/边界 | 期望 |
|---|---|
| 相同 abs position、不同 parent/branch 的 K/V/conv 互读 | oracle 定位第一非法依赖，绝不能将 sibling 当 prefix |
| R3最后一个节点未完成但已 publish | 拒绝；同 session后续请求不可恢复半状态 |
| fork不同depth但共享 mutable controller/shortconv | 拒绝，序列最终 state hash不符 |
| 所有候选拒绝、只accept anchor、一部分接受、满接受、bonus/EOS/cancel | 对照原 StateTxn 和独立顺序目标完全一致，释放 rejected，只保留真实提交 |
| 长context ring wrap/tail/phase变更前仍有 pending node | 到齐或安全撤销后才切换；不复用旧 graph/cache |
| sampling 实际 q分布由 shallow proposal/深proposal选择改变 | 以真实算法的 joint probability/正确 rejection规则；如果近似重用 q 破坏 target分布，停止 sampling arm，不能称无损 |

先做 same-runner greedy 末轴/线性 shallow reference；另做离线枚举小词表验证 2D sampling probability，保证 earlier-stage 选择产生的 q、最终 verify 的 q 一致（不可将 target final早期 acceptance 的条件概率混成另一个 q）。仅在全路径状态/输出一致、真实合法各分支同 target table、总 rows≤8 和显存预算过门进入 SD03。禁止通过只验证输出字符不验证 recurrent/conv恢复。早期回读后表面一致但未来分布错误是本项目 R17 的主要教训。

### SD03 P1 原型实施及真实速度验收（须批准 GPU 窗口）

建议独立模块 test/reference `inkling_loop_spec`（文件名建议、非当前存在），原 DFlash2默认路径完全不动；明确 `ASTRAL_EXP_2DSD=0|last|early-linear|early-fork`、`ASTRAL_EXP_2DSD_ROWS=4|6|8`、`ASTRAL_EXP_2DSD_ASSET`（提议，未存在），model/draft identity不符拒绝，旧 path fallback。第一步做五路完整 loader/reference、同 engine target 末遍单轴（C），不用树；第二步加单浅点 D 对已冻结前缀提交，需真实 `loop_context` + incremental draft KV，而非把 all history/所有depth每次重新预填。支持 BF16 reference后才试现有 SM89 Q8投影 conversion（同权重不同数值记新臂）；模型所有 exactness/FP8测试分开。新 5个tap 的 FC `[2304,11520]` BF16矩阵增加约10.125MiB（对原4tap），不是主要资源；主压力为全历史 draft KV与 branch state。先完全 off sharing，8Ki→32Ki，若全历史GPU容量足够再真实 65Ki；不要外推200K，改滑窗等需要独立质量/接受率新合同。使用实际 allocator peak/独立账户，而不是只看 raw GGUF bytes；quantized target可能需要 BF16轨迹或更高精度reference，不能在同一 GPU同时载入两个target。未测 A4 长档/同样型号时说 HOLD。

验收 gate：同目标和数值 policy 下 greedy逐 token与 target plain（原引擎自己的 verify invariance/test tolerances），采样采用既定分布合同/同 tape，独立任务质量配对NI≥−1.5pp、长 needle/工具任务无额外 failure。端到端成功任务/小时≥+10% 或真实 ms/committed ≤.91×最强 B/C（配对 CI 上界<1），TTFT/ITL P95≤1.03，真实 target rows≤8全部记录、峰值≤实际安全预算，显存不靠截断有效上下文。先保守 pilot 20–40min，真实 A/B/A≥3轮及跨文档任务；如果仅 C优于 B、D/E不优 C，则只采纳新drafter普通单轴、关闭depth branch。若 E tree复杂度过高、JIT graph/padding造成额外延迟、或 A4质量本身不如 R2/C32 研究，仅保留独立研究证据，不变生产。作者分享性能不自动成为本机证据。

SD04 后续附属（本次不优先）：仅在有了 A4同目标真实可用 P1 后且用户提出更深 R4/R5 探索时，用作者预训练 asset 看等质量墙钟，不把 R4/R5 相对 AR高倍误解为超过R2/R3；不能因为训练 depth 可变就证明所有历史 cache互换。新的 C32 R2 总深度仅有 r1=1，禁止双浅点分叉；除非有效R2一级草稿和独立质量门显著超过 DP。任何 shared-final-KV/yield 减短循环都须重新立独立合同（R17和前一份 Dory2/Limit Cycle/A4 研究留下的条件），不列为本次默认动作。

### 5.1 2DSD 源码的另一项重要成本：独立 coda plane

再强调一个会翻转 ROI 的实际差异。作者 [inkling2_reference.py L677–724](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/model_executor/models/inkling2_reference.py#L677-L724) 在真实 prompt prefill 时为每个 readout_depth 独立维护 coda plane、prefill签名含 `(passes,depths)`。本地 T32 shallow diagnostic 则借用真实 final coda 历史、暂存/恢复 conv 并用最终 coda覆写临时KV，[inkling.rs L477–481](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L477-L481)。因此 A4 90.2%/93.5% 浅深 agree 并不是作者新 drafter 条件下的真实命中率，甚至 shallow distribution本身不同。必须在 SD01/C/D 分臂另算冷 prefill 的多深度coda plane容量与计算；warm prefix复用签名也含readout depths。**teacher-forced 单路径只给正常路径统计/乐观上界**：历史数据没有反事实分叉、当前 shallow distribution 与 rejected path上下文，不能拿单轨迹伪造 subtree 命中数或得到实际2D acc speed；缺少数据则标不可识别，以新合成小轨迹生成 branch reference。

作者 [looped_2d_finalized.py L315–353](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/v1/spec_decode/looped_2d_finalized.py#L315-L353) r1首错冻结余下子链（仍推进、暂不扩），[L376–417](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/v1/spec_decode/looped_2d_finalized.py#L376-L417) r2若与main不同先晋升匹配冻支，否则再建stage2b；[L419–479](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/v1/spec_decode/looped_2d_finalized.py#L419-L479) R遍选择下一 token，剪除 sibling 后裔，提交的是已完成 R 遍的当前祖先，bonus 是下一轮anchor。节点的 ancestor、deep bank、prelude、4路conv、tap 与 lineage 见 [inkling2_2d.py L50–115](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/model_executor/models/inkling2_2d.py#L50-L115)、[L301–341](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/model_executor/models/inkling2_2d.py#L301-L341)，其实每个 target call 推进整个active tree [L1328–1405](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/vllm-fork/vllm/v1/spec_decode/looped_2d_finalized.py#L1328-L1405)。本地 [inkling.rs L1149–1162](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1149-L1162)、[L1217–1221](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1217-L1221) 则是 verify暂存四路shortconv按线性prefix提交，[L1608–1619](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1608-L1619) 原 tap 契约。此处明确差异后，提出的 SD02 动态 node/parent state测试才有依据。不要仅更换 selector/加 stream 就宣称2DSD。

## 6. KeepL0：找到真正值得高精度保护的 K 位置

### 6.1 论文结果为何不是“首层一定用 FP16”

[原文 §2–7](https://arxiv.org/html/2612.38796v1)。作者观察量化 key 的重建误差大小并不决定模型功能错误；在 Qwen2.5-7B 中某一公共偏移在精确 attention 下不影响 softmax，但 FP8 rounding 网格变化导致有害误差方向。若对于固定 query q 给所有有效 K 各加同一向量 m，logits 全部增加 `q·m`，同一有效集合 softmax 不变；然而 `quant(k+m)−m` 与 `quant(k)` 不等价。那些量化误差中很少的一部分可能与公共 offset相关，继而被后续前层残差放大。论文同幅度误差方向干预：移除仅5.44%的 prompt key误差能量（与特殊共享偏移相关）在100道问答将6→89 correct；同范数随机改正约5.3 correct。这里含具体 Qwen2.5 bias/RoPE 行为，不能直接推广到 Qwen4 QSA 或 Inkling每遍的独立state，也不要盲目移除 K mean：**只在相同有效 key集合、同一query且所有 logits 平移的条件成立**；per-token动态 scale、partial tile、不同head mask、相对位置偏置、sparse indexer选择与合并 hot/cold不同坐标都会影响结论。我们借其诊断，不将 centering 作为本次默认算法。

[Table6](https://arxiv.org/html/2612.38796v1#S3.SS3) 只注入某层 FP8 K 写入、固定16步 token：attention output NMSE L0=.159，L27=.200（后者误差更大）；残差后 L0=.155，L27=.028（相反）；next KL1.946/.027，相差约72倍。该实验说明**按最大 L2 error、饱和率或 top1 直接挑层可能挑错**。不是所有模型主层差异一样。原文的 function calibration 在同 budget 而不是盲目保护全部层。

[§5.2/表12](https://arxiv.org/html/2612.38796v1#S5.SS2) 用32题、每题等权、最多256 teacher-forced answer tokens。以量化底座 Q 为基线，将单层 K 还原成原 BF16，算 per-question NLL 改善，挑位置。冻结选点后200 unseen math题结果如下。

| 200 unseen GSM8K | Qwen2.5-7B | Qwen2.5-3B | Phi-3-mini |
|---|---:|---:|---:|
| BF16 |175|161|157|
| Full FP8 |9|144|153|
| 固定 KeepL0（首层 K-only） |169|159|157|
| 功能校准选层 |169(L0)|159(L0)|148(L7)|
| 重建校准选层 |8(L27)|159(L0)|154(L4)|
| 中层、末层保护 |8/8|136/145|149/151|
| 随机选择平均 |8.2|142.2|153.2|

7B 功能校准 NLL gain layer0 2.148 nats/token、次大.064，重建排序 layer27反增loss .017；Phi top2仅.0028/.0024且选择功能层7反而−5题，说明小信号过拟合是真实反例，不能强行选一个“最重要层”。KeepL0 对 Qwen2.5-7B 即使总正确接近 BF16，仍与 BF16 11失5得，不是 lossless，也不是“恢复全部原能力”。[§7.2](https://arxiv.org/html/2612.38796v1#S7) 全1319题 Mistral token-wise2bit 34→保护首层K44（3.34%），group KIVI-2=544、BF16=567，单层保护救不了普遍失真的量化后端。原论文有其他安全/任务小样本反例，本次不拿一个比例自动推全模型。

[§6.1–6.6](https://arxiv.org/html/2612.38796v1#S6) vLLM explicit per-layer typed stride，在28等宽层 FP8 baseline 2L、只护K后2L+1，理想容量98.25%；护K+V 96.55%。8GiB Qwen2.5-7B 299568→294320 slots vs K+V289232，保护K节约额外5088slots，100题 FP8 4→KeepL0 85，BF16 82。RTX PRO5000/6000 Blackwell B1/8/16，输入128或4096输出128，KeepL0速率与FP8在1%内；与护K+V对比在1GiB容量恰好多640slots避免一次preemption，+15.9%，**混合到达16组仅3胜9平4负**。是 admission台阶而非增加 K精度本身加速；换本机按2MiB页和实际session layout核算，不能照抄98.25或+15.9%。此外论文 E4-U=E4M3单位scale，E4-C在首批一次/层计算；本机逐token×KV head的scale不同。主要退化不能直接类比本地。

### 6.2 当前 Qwen4 有无修复对象？目前没有

最新台账 [M2a/Q4-17b L1486–1497](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L1486-L1497) 已有真 FP8 KV/F16 KV、同 Q8 trunk 的 E1 NLL 比1.00032 CI[.99967,1.00098]；8K/16K/32K/64K/124K ΔNLL +.0055/−.0012/+.0001/−.0032/−.0005；131072 index recall L3完全同、最差L35=.866；KV8 needle28/28，204800 single5/5+vt2/2。200K没有原F16 logits参照，不能据此说200K完全等价，但**现有证据没有论文中那种 FP8崩溃**。[L1455–1458](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L1455-L1458) 54K decode 7.505/7.481ms/token，QSA每步只访问约2048样本，FP8大头是容量而非提速。当前第一层实际 QSA 是物理层3，而非 physical0（[config](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/config.rs#L360-L380) 40层30GDN/10QSA）。Key-only保护须针对实际 QSA layer/visit，不把 GDN memory/tensor叫 KV。

[QsaKv](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1136-L1167) 当前 F16 双路或 FP8 双路；[qwen4.cu L1481–1484/L1539–1545](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1481-L1545) 每行每头 amax/448 scale；[pool/park](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1919-L1924) 以及 [lazy verify](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7169-L7180) 现要求双方FP8，混精可能拒绝C3而非免费支持。不要为了跑混精悄悄切回 slower fallback 或关闭 C3。当前结论：**Qwen4不新增 GPU 实验，不额外保护首层K。** 只有新 KVarN 压缩/超上下文工作负载确实暴露 FP8特定错误或已有B0质量诊断，需要 placement时再触发 KP路线。不要改变已通过 M2a 的生产KV策略。

### 6.3 Inkling：将功能选点加入现有 JB06，而不是重新发明混精

T44 128K FP8 vs F16 mean KL .00492 vs same-precision 形状噪声 .00330、p99 .0428 vs .0282，高margin翻转0（[台账 L297–299](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L297-L299)）；160–200K没有F16 logits oracle，不表示需要修救。上一份 `JetBrains-Strata-Qwen4-Inkling-SM89-Exploration.md` §7.4 JB06 F臂已有在相同总字节下 K4V4/K6V6与关键visit保护、更稳的 hot tail；KVarN/Precision Tail另有相同预算K/V对照。**新增唯一核心是明确且预先冻结的功能选点规则**：在已量化状态上只恢复某一 visit/layer 的 K，按参考答案 NLL rescue / 实际增量 bytes 排名，和同预算最早/居中/最后/随机/重建误差/V-only作同题盲测。这提供对“重要位置”的可证伪选择而不是直觉。若在未压缩scaled-FP8中已有非劣，不用硬花显存；只在低位 trial 有真实质量缺口时用。

注意区分两个 baseline：

1. **T44 FP8→原始 FP16 K**：FP16 原件需要重新前向/取正确的高精度 gold，不能把FP8 decode出来当原精度。评估只改 K，不改V scale和索引、window、RoPE/位置、相对bias/conv/controller、model checkpoint。实际参考 T44 的 F16 与量化按相同 kernel numeric contract/batch，必要时CPU反事实。
2. **JB06 K2V1 coarse→canonical FP8 K**：host canonical 是原 FP8 source，不是 FP16；只在冷区的某些 K 额外 FP8、原 V冷码不变。Code-domain attention需要同 basis处理，原 coarse/cold set 和 hot LRU同一 LSE规范，位置、尺度、tail、mask保持；不自动将整行同时升K/V。若整个 K2V1 算法失真普遍（如论文 Mistral 2-bit反例），单visit保护不可能魔法救回。优先保守 K4V4/K6V6、改位宽或停止低位研究。与 per-pass activation H128保护不同，不能把D5的KL归因KV。

### 6.4 真实成本（固定字节，而不是固定“层数”）

**Qwen4** FP8+scale：每QSA visit key `2×(256+4)=520 B/token`，value 同型，全部10×1040=10400 B/t。在某一QSA仅K改为FP16，K每token 2×256×2=1024，差504 B/t（V不动，去掉该 K scale的逻辑字节）。

| 长度 | 逻辑增量 | 2MiB elastic page 增量（只计K/V payload） |
|---|---:|---:|
|32Ki|15.75 MiB|16MiB|
|128Ki|63MiB|64MiB|
|200Ki|98.4375MiB|100MiB|

全QSA逻辑10904B/t，旧∕新≈95.38%，而非论文统一28层98.25%。[pool_need L4277–4291](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L4277-L4291) 目前按 `(checkpoint+fixed+2*layers*blocks(rows))*granule`；[L4349–4362](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L4349-L4362) K/V scales归fixed，K/V payload随row增。单K的page差 `2MiB*(ceil(1024L/2MiB)−ceil(512L/2MiB))`；scale固定预留旧 `8×206848`≈1.58MiB，能否少0/2MiB取决于整块边界及实际 mapping。QSA indexer/GDN/checkpoint/fixed/paged slot/C2 host backing尚未计；禁止用98.44直接当新会话准入。若未来新format，每个segment distinct strides、actual bytes、C3 lazy row-map和host transfer的兼容性是门；不能用统一 stride假装混精成本。

**Inkling** [kernels/inkling.rs L197–205](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/inkling.rs#L197-L205) 每 global visit 8heads×128；每 K 或 V FP8 bytes/head+4 scale：`8×(128+4)=1056B`；升级单K raw FP16 `8×128×2=2048 B/token`，净 +992 B/t。

| 长度 | 单 visit K-only 与 V-only 相同逻辑增量 |
|---|---:|
|32Ki|31MiB|
|128Ki|124MiB|
|200Ki|193.75MiB|

R3 global8×2112=16896 B/t (16.5KiB)，200Ki=3300MiB；R2 global6×2112=12672 B/t，200Ki=2475MiB。只保护一个 global visit 和所有同物理core层的R个visits不是同预算；后者同层相当每 pass份数乘R。R3 single-K protected 全global理想容量16896/(16896+992)=94.45%，R2为12672/(13664)=92.74%；真正的总session含SWA/cache/controller/draft/graph，所以不能按此预测实际 context。各 QSA vs Inkling 比例不同。**K2V1→canonicalFP8**：单visit冷K payload2bit×8×128=256B/t→1056B/t，增800B；冷V1bit×8×128=128B/t→1056，增928B。两者同token数不是等容量：必须考虑 codebooks/transform tables/scale/hot LRU+tail已高精度部分、实际分配 block/padding，限制“受保护的一段token/visit”或匹配 budget 后对照，不能用上述193.75MiB直接推导冷码预算。若以 193.75MiB 预算随意扩大热覆盖，需按真实 chunk+LRU 算术配置同等 bytes，避免相同 n 行假等容量。

## 7. KP：功能选点的最小可证伪实验（与 JB06/KVarN 合并执行）

### KP00 先找可救的真实缺口（只读/CPU小数据）

从冻结的 Inkling A1/M R3、C32 R2（完成质量门后）分别测试**同一目标/深度**：原 highprecision gold（先真实重算）、现有 scaled-FP8 和实验低位/混合cache；只需合法的 8K/32K 初筛，再128K/200K（必须有高精度 gold或合法的分块/CPU参考，无则 HOLD）。不要将 R2 对 R3 的自身精度差当缓存误差。Qwen4 M2a 已过，默认不另开；只有新KV压缩策略明显掉质时复用 KP。当前各模型明确选 baseline，不同时切换 activation fake INT8/H128/weight quant；如新 D5生产路径需比较另独立 arm。记录 model/visit/pass/cacheformat、源 K/scale/V、relative bias/indexer IDs、task data、同张GPU/batch参考。

两种诊断以分离原因：

- 局部固定输入干预 L：相同 query、选块ID（QSA selector原精度真 snapshot）、mask、softmax scale；只恢复该 visit/head/token区域的 K，从 pre-attention score、softmax、post-attention/residual 获取 error/margin/KL。Qwen4 的 QSA indexer 独立在一条路径，固定 IDs仅分析 attention数值，不代表完整模型。
- 全栈功能 H：用同 gold continuation/相同输入起点，正常重新前向；该层变化后让后续 query/indexer/GDN/conv 按正常逻辑变化，算 next-token NLL/accuracy、long retrieval、多跳/工具、loop function。后续选择发生变化是传播结果，不能误判原 indexer故障，也不为追 bitwise强行冻结select使能力试验不真实。

只在 candidate Q 的全栈任务相对 FP8/FP16 reference 有可复现、超同精度噪声的退化且考虑质量 tradeoff；否则 `NO_SIGNAL` 或 HOLD，不启动 GPU改造。比如 T44 老 KL .00492 vs .00330 是少量变化不是崩溃，功能介入可能微弱；不能取论文9/200当本机 baseline。

### KP01 预冻结功能排序与同额预算对照

设 Q 为低位 baseline，`Q[K_i↑]` 只对 visit/layer i 的K恢复更精确状态。题 i 权重等同，每题最多256 answer tokens（长文另分组），每个模型/深度分别独立计算：

`G_j = mean_doc (NLL_doc(Q) − NLL_doc(Q[K_j↑]))`, `score_j = G_j / Δphysical_bytes_j`。

用 `G_j`、CI、恢复成本与 hard errors联合排序；当所有 scores ~0、符号不稳定或不同domain反转显著时，结案 `NO_BENEFIT`（例如 Phi功能 .0028 vs .0024）。不把多 token 同一题的NLL点当独立题。预算不相等时按实际页/块容量匹配 `Δbytes`，不是随意挑一个 visit 每个都认为同大小；物理层与 visit不同。若一个 location 可部分保护，多位置组合 gain不必可加，先 single visit简单预算，再确有2个位置必要才在 dev 扫 top2组合；若 selection 128K/200K变得不稳定，使用新的固定规则，不动态按测试结果挑。

| Arm | 相同数据、base与 budget | 证明点 |
|---|---|---|
| Q0 | 原 scaledFP8或实验低位全量，不保护 | 真实质量与容量基线 |
| Qgold | 原高精度reference | 可挽回损失，明确 gold不是反量化近似 |
| Qfunctional | 按校准任务 `G_j / bytes`，预先冻结 top location | 核心新方法 |
| Qreconstruction | 按中心化重建Frobenius误差/饱和率，匹配同bytes | 论文主要反例，区分功能指标 |
| Qfirst/mid/last | 相同 global visits 的首/中/末，固定规则 | 验证是不是“第一层”或“最后 loop”直觉也够用 |
| Qrandom (5种) | 固定 seed/位置，保持同物理字节 | 过拟合/随机选点对照 |
| QV-only | 恢复同预算的V而非K（FP8→FP16可同visit，K2V1→FP8需改保护粒度） | 证实敏感方向，不假设 K总更重要 |
| Qconservative | 先前较保守的K4V4/K6V6 +同 tail/热block | 验证复杂选点是否真比简单策略划算 |

校准先32–64独立题/模型 ×global visit逐一（R2 6/R3 8；Qwen4条件10）；每项只运行必要的teacher-forced KV/attention reference；如果数据允许独立 dev≥96–128，按任务/文档/领域分割，冻结模型位置、precision、fit version、max budget和tail。最终确认集建议≥384任务（实际检出力看预注册CI），long retrieval 32/128/200K 与模型支持范围内的多跳/后文更正/近末端虚假更新、工具schema/数字、多个 loop depth 的独立配置；模型质量 gate 用同一 gold、相同 task/长度/seed/cost，先早筛 mean KL ≤max(2×noise,.005)、p99≤max(2×noise,.05)（沿 JB06 现合同；真实更严格时取更严格），task paired NI 95%下界≥−1.5pp，acceptance≥.97，主 P95≤1.03；若想建立 Qfunctional的实质增益，配对 holdout 要稳定降低NLL、恢复任务差（而不是“差异不显著=等价”），并优于等bytes comparator或相同质量更省。不能把 V-only 少保护相同冷rows叫等预算；记录每项 measured page+table/workspace/high-water、hot tail大小。没有 clear rescue 或简单格式更好即停。

### KP02 实现仅在信号和容量需求都成立后

- Inkling（优先）纳入 JB06 → JB07 的 feature 0|reference|mixed，`ASTRAL_EXP_KP_K_PROTECT_VISITS=<validated list>` 是提议，默认空且禁止跨 checkpoint/pass混用。取 genuine FP16 K 或主机 canonical FP8；注意 K2V1→FP8与T44→FP16不是同格式。新增 mixed layout必须有模型/visit/pass/cacheformat/generation identity，明确 key和value分别bytes/scale/stride，read paths支持各自数值，不改变相对bias或归一化。cold group/hot LRU/tail严格互斥，same attention合 LSE、完整 causal mask；分桶 hot/cold偶数边界、4K/chunk/tail、8192 codec fit、FP8 pages重放/拒绝，StateTxn只密封已committed页，conv仍原精度，deep rewind重新读原来源。用 CPU gold mixed attention、逐 token+长程任务、相同规则的GPU A/B验证。若只需要诊断可不实现新格式，保存选点规则和证据，不能报告速度增益。
- Qwen4（条件性）只在新的低位候选失败且功能保护明显救回质量时，先设计 `KStore/VStore` 和 scale所有权、paged physical plan、snapshot/park/H2D/layout兼容、C3 row-map mixed-precision真正 kernel path；现在 Fp8/F16成对hard guard，不能单独改变指针表示不更改读写 kernels。`StateTxn`, `QsaKv`, `PagedRange`、fixed scale/host snapshot 和 cache generation必须一起验收。先证明同一 2MiB page布局不漏/不提前evict，限定精度相同 sessions pool并行，配置混合时不能把另一backend的状态错读。现有 pure FP8全驻留不动，绝不作为当前P0。
- 现实目标：拟沿用 JB06 低位研究“真实释放≥1GiB或出现此前不可 admitted 有效场景”，同时相同质量 wall/success ≥+10%（或容量目标达成且速度不退化>5%）及主 P95；如果现有低位格式未过，就算功能保护加193MiB后质量及容量仍不足则结束。不为了维持目标压更多位。对于 Qwen4 新准入若有需求，按当前 C1 5120MiB池，实际 pages对账（不自动变 pool），新增保护占100MiB弹性页时先判断实际额外 reserve、对应其他权重共享释放；**不因新格式添加一个更昂贵的完整FP16 cache shadow**。这是容量/质量研究，绝不直接承诺 tok/s。

## 8. 建议的三路并发研究&顺序实施计划

三项不是一次“整体优化”。它们分别作用草稿条件特征、目标执行/事务、目标 KV 精度；同一轮 A/B 只能改一层责任，否则接受长度/模型错误与性能无法归因。

```text
                    公共基线与身份冻结（CPU）
                                |
       +------------------------+-------------------------+
       |                        |                         |
  DP00/01 paired-feature   SD00 A4 asset schema       KP00 loss signal
  M R3 teacher + C32 R2    same target / no sharing   scaledFP8 or JB06
       |                        |                         |
  W0 / CE / ridge b0/b1    SD01 same-drafter last      KP01 equal-byte rescue
  OOD independent gate     vs shallow cost oracle      (only if quality loss)
       |                        |                         |
  DP02 same engine verify  SD02 state toy + exact       KP02 isolated codec arm
       |                    then SD03 GPU gate            (gate first)
       +------------------------+-------------------------+
                   独立确认成功，才做组合消融
```

### 8.1 实施任务、预算和依赖（全为建议）

| ID | 责任/先后 | 产物 | 继续门 |
|---|---|---|---|
| G0 | 并行CPU，只读校准 | 新 HEAD/actual deployed identity、每个基线/tap/layout fingerprint、统一 data split specification | 不同checkpoint不同组；所有价目可追踪 |
| DP00 | 数据组，先小 | paired R2轨迹、native R3 Wc(y)、pair manifest、相同 token 校验 | 至少小 pilot可对齐，旧 B/F leakage控；资产未授权不读取 |
| DP01 | 数值组，先CPU | W0/CE/b0/anchored/b1 checkpoint/ref回放，λ dev、feature 中间诊断与 OOD sel | >=+.20 accepted且 paired下界>0、成本模型过门；训练臂未通过就停止 |
| SD00 | 另一agent并行只读 | 公开A4权重 header/API/taps/coda/full attention budget、reference契约 | exact target identity、5tap/tokens/softcap校验，不能声称现 loader兼容 |
| SD01 | 成本 oracle，按优先 C→D→E | 同 A4 新 drafter末轴 vs浅点 paired成本、row/lineage采集 | 预估+10%且无状态不确定；老 T34无重复；若数据缺反事实分叉标不可识别 |
| KP00/01 | 独立 KV组 | T44/M2a existing reference与候选实际损失、equal physical byte placement NLL/heldout | 先确认有损，否则 NO_SIGNAL；仅在 JB06/KVarN低位 trial触发 |
| DP02 | 第一批申请独立 GPU 窗口 | C32 R2 原生质量通过后同题 A/B、转换FC/ref/HTTP | 比旧最强 R2草稿≥5%且真实task墙钟；不损质量/前台 |
| SD02/03 | 纯CPU状态oracle先做，GPU窗口另给 | 同一新head末轴→early-linear→可选promotion/fork，state和 graph identity、rollback | 真实可用≥+10%，total rows≤8，质量NI通过，先8/32K |
| KP02 | 最后、只有信号/容量都在才 GPU | per-visit policy/layout、test native mixed与reference、actual pages | 原JB06容量/质量gate未放宽；Qwen4默认不改 |
| G1 | 汇总/独立review | 每条候选的独立 Markdown 回执/CSV、全身份、PASS/HOLD/NO_GO | 优势可重复、无漏回归，不需要对三条都“成功” |

DP CPU可能需较长特征提取与 BLAS 时间，先测 pilot数量和每token采集wall、峰值，公开成对 R2/R3源数据未齐不能硬承诺“5分钟训练完”。预算建议 DP00/01 CPU半天到1.5日（若 pair采集缺失另行按GPU窗口批准），先 64→256→1024→必要时5K。SD00 核验数小时，SD02 toy 审计约半天到1日；实际新 drafter schema/层号适配、独立 coda plane 和树状态属工程量，只有前置 oracle证明机会才投入，避免“短改3行”。KP00/01 如果有现成合法 gold 可与 DP 共享公开任务定义但不共享基线；初筛仅CPU/小GPU（另请批准），未发现质量损失则不要预约余下GPU。RTX4090每次测试只运行一个重负载，不并发跑多项 benchmark干扰性能，生产服务停机/重启只能另请授权；Colab GPU申请此前用户已停，不自动恢复。

### 8.2 两种组合是否值得做

**DP 与 2DSD：** DraftPort 回归的是“原生 M R3的原四tap DFlash2 → M+C32 R2”，2DSD公开 checkpoint是 A4 varloop五tap/R3 depth-conditioned。不是同资产也不是同 source，不能把 DP 的2304×9216矩阵塞入2DSD 2304×11520。DP学法未来可用于适配新的 depth-conditioned draft，但必须重新定义对应 teacher features/coda plane 与相同 token lineage，重新训练/拟合、并且两遍深度欠缺 r2分叉。现有DP先独立修复R2 selector，SD先独立在A4而非组合。若 DP的R2通过且SD的A4通过，尚不足以跨模型迁移；只有后续实际需求、R2 早层depth-conditioned block和A4特征确实可映射才另立对照。

**KP 与 DP/SD：** DP训练特征和 native verifier应以同一固定KV policy为基线，KV变化会改变 hidden features/接受率和任务能力；先验证 DP/SD不改变目标模型，再在已有KP过质量门的 quant cache上重跑同型号提词与验证。不能以raw NLL提高去抵消低比特KV导致的任务损失，或用目标模型本身不如原来却 spec逐位等价作为质量通过。任何新KV布局进入 state manager 前必须满足 `Astral-Lightweight-Concurrency-Verification-SM89-Implementation-Plan.md` 的 FV00–FV03 generation/publish/retire/cancel 合同；JB08仅一个共享 oracle，不重复建立状态机。

## 9. 共同实验与证据门（给接手者）

1. **冻结与保存**：engine main实际HEAD、模型权重/量化/adapter/checksum、draft/selector及tap计划、KV layout、tmax、CUDA/SM89/driver/GPU clock、host RAM、生产113变量快照（敏感值不公开）、Pi/Codex版本与thinking xhigh、max context、seed/rejection policy。同身份不变才能比较；先锁 source 再采数据，任何版本变化独立新臂。新checkpoint不用生产留存对话、私有训练权重或其它未授权内容。
2. **质量先行**：任务族预注册并去重，按任务/文档/源分 train/dev/holdout，不把窗口和 tokens当独立 samples；引用已有项目 `G2`, `num-3/num-4L`, needle/long retrieval, output/repeat/tool-use, spec等价门并取较严者。新量化/循环深度属于新目标，必须先验证相对原目标 task quality；target不变的 spec算法目标 greedy逐token一致，采样以 p/q correction和分布/同随机带验证。R3 vsR2/FP8 vsFP16 不被混成逐位必然相等、不用“统计不显著”替代非劣。必要时 ≥384 fresh tasks（只是建议，与样本检出力一起冻结）。
3. **端到端成本**：单会话和前台1＋短子2分别测；8K/32K、可支持时128K/200K。完整TTFT、ITL P50/P95/P99、successful tasks/hour、每请求wall，decode accepted **committed** / round全耗时（包含 draft/proposals/promotion/rollback/commit、图捕获、上下文投影、恢复、预填多coda）；host和GPU peak/physical allocator、真实 page与admission，不用无 profiler 的不同输入速度相除。每个GPU试验A/B/A≥3次配对、运行无 profiler；独立trace只定位，不能拿 profiler附加延迟当普通速度。对GPU显存预算不要求一刀切4GiB空闲，但应保证实际安全与不影响生产。只有达到可承认的任务净收益、质量、尾延迟才保留；运行成功不等于采纳。
4. **反例和 rollback**：旧开关/模型hash/graph键保持，所有新模式默认关，只在独立 feature flag 运行；关闭后以原正确 checkpoint + cache format 重建。异常取消、spec reject、过容量、共享 prefix、rank/candidate/final tap、token position/SWA ring、图复用、混精/量化加载都显式校验。未知资源在 copy/runtime failure保留隔离直到确认安全，遵循前一份FV合同。不要在生产故意制造异常。不能为了接受长度改变目标分布，也不能因内存紧把合法 prompt截短再报速度。
5. **验收证据层级**：E0模型/源码审计；E1离线有界/paired feature/teacher-forced NLL；E2 同机实际同 dtype kernel/candidate正确性；E3 真实固定目标端到端 task quality & throughput。低层结果是上层的前置，不能跳级。没有 GPU/训练回执就是未测。每项可单独提交，维护者审阅，不合成大 PR。当前用户仅请求报告，**本次没有写代码、模型、配置、台账**。

### 9.1 建议独立回执模板

建议在维护者授权后用项目既有结构新目录 `projects/inkling/<date>-draftport-2dsd-kv-functional/`（未创建），不覆盖 v505 package。每项：`contract.json`（冻结IDs, test arms, shapes, stop rules, split digests）、`source-map.md`、`feature_manifest.jsonl`（不含私有明文）、`metrics.json/csv`（per-task, per-round, latency，条件区分）、`negative_controls.md`、`gpu_identity.txt`、`MANIFEST.sha256`、`verdict.md`（PASS/HOLD/NO_GO/NOT_RUN/BLOCKED，事实/推断/失败）及rollback。DP teacher预投影标签、SD独立 coda bank/branch 状态、KP物理页预算作为独立子文件。每个状态门实际失败后保留原因，不反复重复此前 NO_GO 方案。提交/推送/部署另行批准。

## 10. 证据索引与行动结论

### 原始研究、模型资产与代码

- DraftPort [全文](https://arxiv.org/html/2612.39087v1) [§3.2公式](https://arxiv.org/html/2612.39087v1#S3.SS2) 与 §4 Table1/3/4 Fig3/4、附录B.4/B.5/C.3；同tokenizer可跳过§3.3/3.4。跨模型速度与训练compute应区别。
- 2DSD [原v1](https://arxiv.org/html/2612.35772v1) · [作者更新PDF](https://github.com/SqueezeAILab/2DSD/blob/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7/paper/2DSD_updated_261220.pdf) · [作者repo固定snapshot](https://github.com/SqueezeAILab/2DSD/tree/a9eb1a82adca6181a6411f2fd0edd2c86af66ad7) · [A4 HF model card](https://huggingface.co/minseo25/2dsd-inkling-2-mini-varloop-dflash2-drafter) · [固定config](https://huggingface.co/minseo25/2dsd-inkling-2-mini-varloop-dflash2-drafter/blob/db287d0c6c9298ddb114f1a4c2bbe3f962b51560/config.json)。注意更新稿与arXiv v1不同；卡片 A4 accuracy与不同 runtime的量化/算子有关，必须同范围对比。
- KeepL0 [全文](https://arxiv.org/html/2612.38796v1) · [功能校准](https://arxiv.org/html/2612.38796v1#S5.SS2) · [page layout 与性能](https://arxiv.org/html/2612.38796v1#S6) · [低位失败反例](https://arxiv.org/html/2612.38796v1#S7)。

### 本项目现有证据入口

- [engine main ef90d896](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1) · [ledger v505](https://github.com/lkyprogramer/CodexGame/tree/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger) · [A100 handoff](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md) · [D2完整报告](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) · [D5 fake activation quant](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md)（跟KV区分）。
- [native DFlash2](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs) · [Inkling visits/state](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs) · [StateTxn](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kvcache/src/lib.rs) · [Qwen4 session](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs) · [Q4 M2a](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L1486-L1497) · [T44、历史K18](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/04_astral_fork.md)。

**我的最终排序：** 第一，DraftPort 给你刚遇到的 R2-drafter Selector 问题提供非常贴切的低成本备选，从同轨迹旧投影的 ridge拟合开始，而非继续扩大同样的CE模板训练；第二，真正此前不知道的是 A4 VarLoop 的2DSD公开5tap/drafter，先拿这个现成研究资产核验同目标末轴和浅点增量，这是验证 T34 下一代方案的证据；它不是4090即插即用，特别要记 64K全草稿KV、独立 coda 和跨树状态成本。第三，把 KeepL0 功能性等预算 K-only选择规则补入已有低位实验，不上新大改，Qwen4 current scaled-FP8没有需要首层保护的质量信号。三项都以新的独立小验证先证明值得做为目的，尽量节省 GPU、训练、复杂内核开发的时间，真正结果要等各自门控。
