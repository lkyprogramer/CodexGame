# 循环研究核实（loop）— 2026-11-30

范围：GPT 文档 §7（771–927）、§9.1（1027–1047）、§11.7（1312–1324）；Gemini 文档 D1–D3（144–158）、G1（203–212）、矩阵 221 / 226 / 232、Phase 242 / 253 / 260。
简写：GPT = /root/github/CodexGame/docs/Inkling_4090_Final_Research_Plan_20261130.md；GEM = /root/github/CodexGame/docs/rtx4090_extreme_inference_architecture_plan.md；P = /root/github/CodexGame/docs/inkling-4090-lab-v3.0；fork = 6d735ca 的 crates/model/src/inkling.rs；R = /root/github/inkling-research/20261130。
标记：【事实】读到的原文、源码或已有记录；【推断】我的推导；【待验证】要实验。外部数字只属于其作者的模型、硬件和口径，不外推。全部为静态阅读，本轮没有跑过 GPU、训练或外部代码。

## 阅读清单

| 材料 | 读到哪里 | 没读 / 限制 |
|---|---|---|
| 2610.02185 LoopCD | 正文、附录 A–H | 参考文献 |
| 2605.23872 TFLT | 正文、附录 A–Q | 参考文献 |
| 2611.34821 LoopTitan | 正文、附录 A–E | B 的部分大表只核对引用到的行 |
| 2611.34276 Scaling Looped MoE | 正文、附录 A–C | 参考文献 |
| 2611.33468 Learning from Recurrence | 正文、附录 A–E | 参考文献 |
| 2611.30634 LoomFormer | 正文、附录 A–H | 参考文献 |
| 2611.34923 MoLT | 全部 35 页 PDF（含附录 A / B） | — |
| 2611.21885 Self-Rewriting | 正文、附录 A–E 全部（含 E.9 八次会话） | 参考文献；图片案例只扫读 |
| 2611.34703 Maco-RL | 摘要、§2–§4、§5 前半、附录 A–G | 引言 §1、参考文献；Figure 13–21 只读说明文字 |
| rsi-loopers 765453d | README、gspo.py、fpsolve.py、looping.py、results JSON | 论文 PDF、其余模块；未运行 |
| mlx-serve PR#1348（f81746f） | plugin.zig、config.zig、layers.zig 的 LoopCD 路径、PR 正文 | 其余插件 |
| 2DSD 235dacc 的 KV 共享 | twodsd.py 30–62、150–185，inkling2_2d.py 1–50、85–150，looped_kv.py 头部、training/sharekv 的 policy / rule / replay 主要段 | shared_attention.py 逐行；其余见 spec.md |
| Transformers PR 51161（head b4a3371，open，2026-11-26） | 正文、modular diff、docs diff、review 与评论；并读该 head 的 inkling2_loop / inkling2 的门控与 _init_weights | 测试文件 |
| Google DCA 博客、Goodfire 页、dlouapre 页 | 经 WebFetch 取要点：**由 WebFetch 的模型摘录，不是逐字全文**，数字未逐条回看原页 | 图中数值（Goodfire Figure 9）取不到；DCA 原论文 2502.06785 未读 |
| Atlas Engine（Atlas3DSS/atlas-engine，HEAD 393cec5）与 realugbun/llama.cpp PR#6 | README 的 loop_passes 段、PR#6 正文 | 源码未读 |
| 项目 | M1 三个源文件（含未提交 diff）、m1_check、06 §7、07 的 T32–T39 / T47 / T52 / T53 行、fork 循环控制流 | 4090 上的原始 runs 本机没有 |
| 同日 spec.md / kernels.md | 2DSD、T34、草稿资产引用其结论，不重复 | — |

读到的外部材料里没有遇到写给我的指令式文字（Self-Rewriting D.4 的会话提示词是论文内容，按资料读）。

## 论断裁决表

### GPT 文档

| 行 | 论断 | 裁决 | 证据 |
|---|---|---|---|
| 775–778 | 执行研究与模型研究分开；后者不能称“无损提速” | 属实（分类判断） | T52 / LoopCD 都改目标分布：LoopCD Eq. 2–3；2611.33468 §2 |
| 782 | T52 ≤ 10 GPU·h 入口；论文的架构、训练、数据不等于 Inkling | 属实 | 07:59；论文 Table 4（无注入，自蒸馏）：1 遍训练平均增益 −0.2%，4 遍训练 +1.2%；换成注入式教师轨迹为 +2.3% 对 +4.9%，即“1 遍优于多遍”只在有注入时成立。Inkling 不是逐遍注入 e，而是从 prelude 重启再读同位置上一遍消息（HF modular 617–643，fork 1412–1430） |
| 784–786 | 冻结 A4 packed；Q/O LoRA r8 = 1,032,192 参数；通用别名会多选 | 属实 | 12 层 × 2 × 8 × (2304 + 3072) = 1,032,192；别名 o_proj 还会选中 o_proj.gate_proj |
| 788–796 | B0 / S11 / W31 三臂，H1 = W31 对 S11 | 属实，但**不够**（见 (c)） | 缺“1 遍训练 vs 多遍训练”臂（Inkling 无注入，这是 Table 4 的关键变量），也缺非 LoRA 容量对照 |
| 798–805 | LPW00 → 02 → 01 → 03 | 属实 | 07:59、06:155。06:155 写的是 LPW00 → LPW02 + LPW01 → LPW03，一致 |
| 809–815 | 48 / 36 ≈ 1.33×，48 / 24 = 2×；少遍不能直接沿用草稿 | 属实 | T32 实测 A4 1.324× / 1.958×（07:169）；Atlas 在 4090、Q4_0、-c 4096、无草稿自报 1.32× / 1.87×（同方向，口径不同）；fork 915 行拒绝 taps[3] ≠ n_slots |
| 817 | 128 题证不了 2 个百分点非劣 | 属实 | 论文用 1,319 题，m=4 的配对 CI 仍宽 [4.2, 8.8]（Table 11）；128 题更宽【推断】 |
| 821–860 | 2DSD 各条 | 见 spec.md（51–57 行），不重复 | 834 行的“不能视为完全同身份”已被 spec.md 用 oid 逐个比对更正（对 A4 关闭，对 A1 仍无效） |
| 866–870 | 五类长期问题与归属 | 属实（排序判断） | 与 07、06 §7 的队列一致 |
| 872 | 不能由异常大激活、cosine、小门值直接删 | 属实，且有新证据 | 见 (b)、(g)：Mini（A1 系）L17 / d2027 在第 1→2 遍几乎不变（cos 0.94），第 3 遍变号（cos 0.17）；A1 第 2 遍一致率只有 0.764。A4 没有对应的激活数据 |
| 876 | FP-Solve 可无标签，GSPO 读 r["answer"] | 属实 | gspo.py:225、369 |
| 878 | 公开结果与规则不对应；单 GPU 只出一个 regime 文件 | 属实，**且偏保守** | 规则：任一 regime 最多掉 2 题、总数须升或等（gspo.py:120–141）。五代中四代违反：gen1 RK2 38→34（掉 4）；gen2 R3 40→37（掉 3）；gen3 总数 118→114 且 RK2 掉 6；gen4 R3 掉 4。静态路径 n_workers 推导见 gspo.py:334–357、428–433。2 卡同样缺 RK2 |
| 880 | “十分钟递归提升”不可靠 | 属实 | n = 32–300，greedy，作者自述无第三方复现 |
| 884 | M1 形状、对照、优化器；无结果；无 Gram | 部分属实 | 形状与臂属实；“无结果”要改：v3.0.39 已把 19 份旧记录定为只作调参参考，正式比较未开始；Gram 确未实现 |
| 886 | 序列长 193，800 步 ≈ 19,763,200 token | 属实 | 1 + 4·32 + 4·16 = 193；× 128 × 800 |
| 888 | OOD 的 HOP0+k 从未训练，低分不能归因于推理 | 属实 | m1_data.py:3–5、58–59；TRAIN_K = 1–4 |
| 890–893 | 换可组合编码；query 位置分层与单 query 对照 | 部分已做、**仍不够** | 工作树未提交的 --enc unary / --queries / --nodes / --curriculum / by_query 已做一半；unary 仍混淆，见 (a) |
| 895 | 测试还要补非零 ledger 的因果与 cache 语义 | 属实 | tests/test_m1.py 的 cached / causal 用例（36–53 行）只跑 arm = none；非零 B 只在 Ledger 单元层测过，整模型的 cache 与因果性没覆盖 |
| 897 | 不能只凭 deep16s 的名字称预算匹配 | 属实 | 见 (d)。JSON 只有 params，没有 FLOPs / KV；m1_check.py 只比 planned_tokens |
| 899–905 | R3 的 tile 代价；0.790 / 0.713 / 0.651 | 属实（算术） | 128 × (1 − (15/16)^n)；“12 行至少两个 item”成立 |
| 909–913 | 公开 Inkling 入口只接受 per-loop KV；低层有 W ≥ 1 的实验；prompt 不共享；slot 映射 | 属实 | twodsd.py:157–167 拒绝任何共享；policy.py：W 为 ≥ 1 的整数且含 query 自身；inkling2_2d.py:24–31、87–98（在途路径超窗即报错）；looped_kv.py 的 SHARED_LAST_MODEL_TYPES 只有 ouro / nanbeige / dory |
| 915–919 | 三臂定义 | 属实，**B 臂要加一条**（见 (f)） | PR 51161 的 B 没有固定窗口，语义依赖 chunk 大小 |
| 921 | W = 0 时含 t，早遍没有末遍的 t | 属实 | rule.py 头注：j ≤ t − W 才读末遍，(t − W, t] 读自己；W ≥ 1 |
| 923 | Prefill 整 chunk 会要求未完成的末遍；先写因果 oracle | 属实 | 2DSD exact_document 断言 chunk ≤ W，prompt 原生；PR 51161 用“前缀 k2 + 本 chunk k_r”绕过，但换来 chunk 依赖 |
| 925 | 8 份全局存储趋近 4 份；不减半 Q / attention 次数 | 属实 | 全局：prelude 1 + core 6（L11、L17 × 3 遍）+ coda 1 = 8；共享后 1 + 2 + 1 = 4，另加 conv 按遍独立与近期窗口 |
| 927 | KL ≤ 0.02 推不出可恢复；200K 已满足，R4 不插队 | 属实（判断） | — |
| 1031 LoopCD | 两种模式不等价，改目标分布，extra coda | 属实 | App. A.3；mlx PR 实测启用后变慢 |
| 1033 LfR | 架构注入条件影响效果 | 属实 | Table 4；Ouro 79.68 → 77.18（无固定注入） |
| 1036 LoopTitan | 匹配预算对照；不证明 recurrence 都无用 | 属实 | 见 (d) |
| 1037 Scaling | 与 LoopTitan 设定不同，不能推理时替换 | 属实 | Limitations：无 warm start、无后训练、无端到端推理效率 |
| 1038 TFLT | 购买额外计算，还需 conv / message 语义 | 属实 | 见 (e) |
| 1039 LoomFormer | 需训练，推理并非更快 | 属实 | Table 3 / 9：A800 推理吞吐为配对 Transformer 的 84–92% |
| 1040 MoLT | 不能删跨遍消息后宣称等价 | 属实 | Inkling 读**同位置**上一遍消息，属 loop residual；MoLT-KV / U-MoLT 只读 j < t 才能单遍解码 |
| 1041 DCA | 不因博客重新立项 | 属实 | DCA 深度复用 NO_BENEFIT（上界 1.8 / 1.5 / 1.9%）。博客确认 Inkling 2 使用 block attention residual 与 DCA 的 Q/K/V 分离 |
| 1042 Self-Rewriting | 编辑目标与编辑者更新是两回事；无梯度不等于无搜索成本，不认证自动递归增强 | 属实 | E.9：每次会话**都从 base 重新开始**，并非在已编辑模型上继续，所以“越来越好”不是递归累积；八次会话五次自撤，只有两次显著（S2 层 63 +4.0、S8 dt_bias +0.5 全部 48 个线性注意力层 +6.6 [5.0, 8.1]）。搜索成本：每会话 20 次前向 + 200 次代码运行、2.5–3.5 h。模型是 27B 稠密 Qwen3.5（Gated DeltaNet），不是循环 MoE；dt_bias 在 Inkling 没有对应物，R15 只能借“搜索—配对检验—撤回”方法 |
| 1043 Maco-RL | 任务配额、异步陈旧度控制、Tri-Buffer；成本不适合 4090 | 属实 | Table 14：单模型 12,572 GPU·h（含 3,993 的筛选），64 训练 + 32–96 推理设备；TBS 的 History 用当前 policy 重跑（3.3）。可借鉴：任务级配对 bootstrap CI（D.2，SWE 等单项 CI 含 0，不要只看总分）、奖励/评判审计（F、G：12.33% 轨迹作弊，42.84% 的正奖励来自作弊） |
| 1044 Goodfire | top-50 覆盖不是 top-1 接受率 | 属实 | 页面评价用 top-50 是否含最终输出 token，文本无逐遍 top-1 数字。d2027 的第 3 遍变号见 (b) |
| 1045 dlouapre | 小模型；受课程 / 门初始化影响 | 属实 | 门全关起步 2,000 步后仍约 0.06，循环模型等于没用后续遍。见新发现 1 |
| 1047 | 结论句 | 判断，同意 | — |
| 1312–1324 | 窗口顺序 | 属实（与 07 队列一致：M1 → T53 → LPW02 / LPW01 → LPW03）。R2 写回、LoopCD、R4 不夹带首轮：同意 | 07:59–60 |

### Gemini 文档

| 行 | 论断 | 裁决 | 证据 |
|---|---|---|---|
| 146 | 48 → 32–36 槽位、纯延迟降 25–33%，与 A/B/C 乘法叠加 | **不成立**（作为收益）；槽位数算术成立 | R = 2 实测 1.324× 对 plain（07:169），但 A4 R = 2 plain 184.5 tok/s **低于** A4 R = 3 + DSpark 200.2；R ≠ 3 时 fork 915 行拒绝草稿。收益与推测不相乘，是互斥 |
| 149–150 | LoopCD-Hidden：只缓存 h_loop1，2 遍后线性外推，零 FLOPs、零 KV | 部分属实 | 公式 = Eq. 2 ✓；零额外 KV ✓（Hidden）。“只缓存 h”不成立：coda 要读 A_r（bank 行）和 cur_r 两个 partial，mlx 实现也外推 blocks（plugin.zig 354–361）。fork 里两者在 R = 2 已驻留，无需新分配，见 (b) |
| 151 | “多款循环模型深度减半而维持满深度精度（省 22.5–48.2%）” | 部分属实 | 六个半深设定来自 Table A8 / A9，**只有多选题**（D.1），FLOPs 为 512-token prefill 解析值，作者写明不是 wall-clock；无 Ouro。不带 LoopCD 的减半本身只损 0.17–1.29 pp，“维持”的功劳不能全归 LoopCD |
| 151 | Ouro-2.6B AIME +11.45 pp | 属实但归因错 | Table 1a：Logits + adaptive ω、**满深度**、Ouro-2.6B-Thinking；不是 Hidden、不是半深。Looped-Qwen3 AIME pass@1 反而 −2.91 / −3.75（A6） |
| 151 | PR#1348 支持 2 遍 + LoopCD | **不成立** | PR 在 checkpoint 的 num_passes 上启用，无遍数覆盖；开启后 140.6 / 150.7 → 121.2 / 99.8 tok/s（4k / 16k，作者机器）；无质量数字 |
| 151 | “只需几十行” | 部分属实 | Hidden 的两次 axpy 几十行；可信的 KL / 推理基准要 prefill、decode、verify 三处一致加 ls-diag 扩展，见候选 1 |
| 153 | 用 3-Loop 无标注续写做 1 遍写回 | 属实 | 2611.33468 的做法；论文更新整个 core 268M（18%），T52 用 1.03M LoRA，不是同一容量 |
| 154 | “论文证明 1 遍训练避开 BPTT 偏转与显存爆炸，单张 24 GB ≤ 10 GPU·h 可完成” | 部分属实 | 避开偏转：Fig. 3 的末遍梯度在首遍状态上范数仅 7.3%、cos 0.009，前后两遍占参数梯度范数 5.4% / 59.1% ✓；“显存爆炸”论文只报 14% 峰值差，无爆炸；≤ 10 GPU·h 与 24 GB 可行性**无法核实，要 LPW02**（论文 1B 模型、A800、18 GPU·h 采轨迹 + 2 GPU·h 训练） |
| 154 | 为 2 遍 / 1 遍“硬核保底” | 无法核实（要 LPW03） | 有反例方向：Ouro 79.68 → 77.18；LoopUS 48.82 → 48.67 |
| 156 | D3 是 Atlas Engine Gears 的 **token 级**早退 | **不成立（来源错）** | Atlas 的 Gear 是**请求级**：槽位启动前按长度和关键词选 1 / 2 / 3 遍（PR#6 正文：easy:short_direct、medium:kw:explain、hard:kw:select），没有 cosine、没有置信度、没有 token 级切换。等价于本项目 T33（DEFERRED） |
| 156 | 用 Loop 1→2 的 cosine / 置信度判断 | 部分不成立、待验证 | 见 (g)。cosine 信号两个方向都不可靠（L17 数据）；置信度（margin）待验证 |
| 156 | “吸取 T47” | 不成立（因果错位） | T47 失败于**专家剪枝**，与 token 早退是不同假设；“替代 T47”成立不了 |
| 157 | TFLT first_n = 32 开销 < 4.6% | 不成立（数字对不上） | Table 15：first_n = 16 是 −1.0%，64 才是 +4.6%；**32 没有测**；只在 Qwen3-4B、GSM8K@200 |
| 157 | MoE 务必 layer-mode 防路由抖动 | **不成立** | 正文 2.2 说 layer-mode 固定路由，但 Algorithm 2 / 3 / 5 每次迭代重算；G.6 layer-mode K = 3 “一律灾难”；Table 6 / App. K 的 MoE 最佳配置多为 **block** |
| 208 | LoopTitan：Muon 后重访几乎无红利，90.2% 可由更深标准 MoE 替代 | 部分属实，**机制说错** | 重访净增益在 AdamW（+0.7）和 Muon（+0.6 mBPB）下**都**在噪声内；Muon 下消失的是残差缩放那一步。90.2% 是“增加计算量”在 Muon 下相对非重访更深对照的份额，剩余 1.1 mBPB 超出噪声，且每颗种子都更低（Table B2） |
| 208 | 引擎保持对标准深层 MoE 一等支持 | 判断，不在本项目范围 | 现有 fork 是 Inkling 专用，不是缺陷 |
| 209 | LoomFormer 2.8B 追平 12B、省 24 GB 显存与搬运 | 部分属实 | 0-shot 59.9 = 59.9 属实（都从零训练 300B Pile token，Pythia-12B 为对照）。省显存 / 搬运未显示：推理吞吐 84–92%，还多一份 per-token 矩阵状态；非 MoE、非循环 |
| 209 | DCA 减深约 30%、分块历史窗口控制带宽 | 部分属实 | LM1B ppl < 14 时 30 层对 42 层（−29%）属实；“30–40%”与 29% 在博客内自相矛盾；“带宽可控”无数字，博客明说带宽**增加**；窗口用词未见 |
| 210–212 | 70B+ 用 basalt 三层专家驻留等 | 范围外 | 与本轮目标无关，且 ncu / 驱动类动作被硬约束排除 |
| 221、242 | LoopCD P0、2–3 天 | 部分属实 | 作为“先做 L0 离线判定”成立；直接落地 2-loop + LoopCD 不成立（见候选 1） |
| 226、253 | 2DSD + T52 1.5–2.5×，Core KV 降 3× | **不成立** | 倍数无来源；Inkling 公开 2DSD 路径拒绝 KV 共享（上表 909 行）；T52 未测 |
| 232 | 240–600 tok/s 叠加 | **不成立** | 依赖未证实的乘法叠加（LoopCD 与 DSpark 互斥，上面 146 行）；其余行见 kernels.md / spec.md |
| 260 | KL ≤ 0.005 门 | 部分属实 | 0.005 与 V4 / T47 的门一致；但“无损 = KL ≤ 0.002、Top-1 ≥ 99.9%”弱于本项目的逐位一致（N0），两档不可混用 |
| 239、243 | 解除 ncu、NVreg、显存超频 | 违反硬约束（不动驱动 / 不改时钟功耗 / 不 root / 不用 ncu 解锁） | REJECT，不在我的裁决范围内展开 |

## 必答问题

**(a) M1 OOD。** 现状【事实】：unary 编码 6 个槽 = k 个 STEP + PAD；训练 k ≤ 4，所以第 5、6 槽在训练中**永远是 PAD**，读出位 pos = b + 1 + h 是**最后一个槽**，训练中也永远是 PAD（m1_data.py:57–61；现有用例 test_unary_hops_use_only_trained_tokens 只查 token 集合，不查“槽位 × token”组合）。k = 5 让第 5 槽、k = 6 让读出位出现从未见过的 STEP，所以新编码把“新 token”换成了“新位置 × token 组合”，混淆仍在【推断】。新事实：OOD k = 5/6 ≈ 0，**低于** chance 1/16，说明是系统性错答（例如截断到 4 跳或读错位置），不是随机失败——可判别。
最小判别（m1_train 不落盘权重，需在结尾 ood 评估里加一列并重跑 1 颗种子 2,500 步；不是免费但无需新方案）：对 k = 5/6 记录预测位置相对 start 的偏移 (pred − start) mod N 的直方图。质量集中在 4 → 读数 / 截断失败，不是深度不足；集中在 5 / 6 附近 → 真会算；均匀 → 学不到。再加两条：单 query eval（q = 1）与按 query 序号分层的 by_query（已有字段，只缺读取）。
修法（任选其一，需冻结新数据版本）：①变长编码，末尾加固定的**答案标记** token，读出位改在标记上；②PAD 插入位置随机；③hop = 两个已见 hop token 之和，OOD 用训练中未出现的**配对**；④OOD 按图大小 n 或路径分布取，k 不超训练范围。①+③能把“新 token”与“更长链”分开。
旧基线：token 版的分布内 k ≤ 4 结论仍有效；**OOD k = 5/6 的所有结论作废**；正式比较本来就没开始，所以作废成本为零。unary 的 n = 16 数据（k4：800 / 未学会 / 1800 / 900 步；k2 400–500）可用作功效依据。
功效【推断，按 4 颗种子算，区间很宽】：k4 的 log(步数) SD ≈ 0.44（3 颗学会，1 颗删失），失败率 25%（95% CI 约 0.6–81%）。每臂 3 颗种子的 MDE 约 2.7×；2× 需约 7 颗/臂，1.5× 需约 19 颗/臂；“学会率 75% → 95%”需约 49 颗/臂。因此首筛**不能**用最终准确率或 OOD。建议主指标：配对种子（同数据、同初始化）下 k3 / k4 的 CE 学习曲线下面积（AULC），或 log 步数 + 删失的 log-rank；k2 步数作低方差早期指标；每 25–50 步评估；n = 16，≥ 8 颗种子，预注册；curriculum 的 n = 32 先停（4 颗 3 颗不学，方差淹没任何臂间差）。注意 m1_train.py 默认 eval_every = 200，粒度过粗，需设 25–50。

**(b) LoopCD 在 Inkling 上可定义，但先验不利。** 可定义：coda 入口的“跨遍状态”= A_r（slot 12 处推入 bank 行 = 层 6–11 的 partial）与 cur_r（层 12–17 的 partial），加与遍无关的行；Hidden 模式对这两份都做 (1+ω)x_R − ω x_r 即可。读写点：R = 2、参考遍 1 时，cur_1 在 fork 的 bank_out（1417 复制），A_1 的 bank 行也还驻留（1416），**不新增 KV、不新增大状态**，在 1494 前两次 axpy；R = 3、参考遍 1 时多一份 td 拷贝；mix 会归一化各来源而 bank 行存 raw（mlx 存 normed 再归一），两种写法都要测。Logits 模式另需 6 槽的 coda KV 与第二次 head，契约 N2 / P。
先验不利的新证据：
- rsi-loopers l17_fault.json（作者自报，BF16 Mini 基座，未复现）：L17 的 cos(1,2) = 0.94，cos(2,3) = **0.17**；第 3 遍主方向 v1 的投影从 −121 变到 +115。沿 v1：Δ21 = +16.1，Δ32 = +235.8，同号但约 14.7 倍，ω = 0.2–0.5 只补几个百分点【算术属实，外推为推断】。
- **独立佐证**：Goodfire 页（外部解释报告）指出坐标 d2027 在 1-based 第 18 层（= 0-based 17）的第 1、2 遍为大正峰，**第 3 遍为大负峰**；两份来源观察到同一现象。
- **两组数据不能混用**：L17 / d2027 来自 Mini（A1 系），T32 的 0.935 来自 A4（varloop）。A4 是否也在末遍变号**未知**。A1 上第 2 遍一致率只有 0.764，与“coda 期待第 3 遍的符号”同向，也与 Atlas 自报的 stock 权重 1 / 2 遍 PPL 2.3–2.4× 同向【推断】。所以 L0 在 A4 与 A1 上都要测，裁决只认 L1 的 KL / 一致率，不认 cosine。
最便宜的无训练测试见候选 1。

**(c) 2611.33468 对 T52 的含义。** ①论文更新**全部 32 张量 = 268M（18%）**，不是 1.03M LoRA：LoRA 臂 H1 为空**不能**证伪论文，需留一个更大容量的对照（r 扫或全部 Q/O + FFN down）作为 HOLD。②Inkling 无逐遍注入，而论文 Table 4 在无注入时 1 遍训练反而不如多遍（平均 −0.2% 对 +1.2%；有注入的教师轨迹 +2.3% 对 +4.9%），所以“1 遍训练优于多遍”对 Inkling 是待证假设：1 遍 vs 3 遍训练本身必须进首轮，加 **W33**（3 遍教师 → 3 遍训练）或 last-pass-only 臂；否则 S11 / W31 的差只能说明“教师深度”，不能说明“1 遍训练是否合适”。③把 Table 12 的“只替换某一遍”做成便宜诊断：首轮结束后用 {1 遍、2–3 遍、全部} 替换评估；论文里只替换第 1 遍没有收益（56.25，39 修复 / 38 破坏），收益在 2–4 遍（62.47）。④教师深度敏感性：Table 6 深教师 62.70 对 1 遍教师 59.29；m = 32 时深 8 教师 62.85 > 深 32 教师 62.09，说明**教师不是越深越好**，R3 作教师合理，别盲目 R5。⑤贪心目标优于采样（62.62 对 60.50）→ T52 用贪心轨迹。⑥App. B 可用我们自己的 ls-diag 免费重做：论文 95.6% 位置 top-1 四遍不变、变的里 99.4% 最终答案在首遍 top-5、93% 重排在第 2 遍完成；我们的 A4 是 0.902（1 遍）/ 0.935（2 遍），A1 0.706 / 0.764，A1 的“首遍可恢复性”差很多。⑦128 题 CI 太宽（论文 1,319 题的配对 bootstrap CI 为 ±2.3 pp）：筛选题数应 ≥ 512 或显式声明“只判方向，不判非劣”；检验用按题的单侧 sign-flip permutation（Self-Rewriting D.3 的做法），同题多次采样先平均；重跑基座两次量化“同权重两次生成也会变”的噪声底。LPW01 的题应按 R1 / R3 通过率分层（0/8 与 8/8 的题对差值无信息，Maco-RL 的 1–7/8 口径），但选题与检验必须分开，避免回归均值。⑧对照须匹配续写长度与截断：R3 与 R1 教师的输出长度不同，会混入长度效应。

**(d) LoopTitan / Scaling 要求的匹配对照。** ①三个预算都要匹配（参数、训练 FLOPs / token、KV / token，各 ≤ 5%），且**非重访对照把 core 专家减半、层数翻倍**（SMELT 配置的 88 / 44 / 88）；对 M1 的 3 遍循环，非重访对照大约是 2 + 12 + 2、外层 32、中段约 11 专家【推断】。②再加一个“等参等算力、更深且不重访”的对照（LoopTitan 的 deeper control：每层专家 64 → 42、加层；在 Muon 下取得加 1 次访问所得 11.5 mBPB 中的 10.4，即 90.2%，重访本身只剩 1.1 mBPB，**仍在噪声之外**，Table B2）。③两个以上优化器（AdamW 与 Muon），各自调学习率；单种子 SD 1.31 / 0.62 mBPB（其设定，**不可搬到 M1**），须自报自己的 SD。④2M token 太短：0.625B token 时循环 MoE 反而更差（Muon +5.7），从 1.25B 起才归零；据此【推断】**短筛选对循环可能有系统性负偏**，用短训练否定 T37 / T38 会误判（M1 是合成任务，是否成立待验证）。⑤训练完不要在别的遍数上评估（固定遍数模型 1 遍 +121.2、3 遍 +21.4）。⑥Scaling 的 R = 2 在 20 层展开上优于 7 遍，ρ = 25–35% 最好，3 遍 × 6 层的一个设定**发散**（loss 6.93）：同一形状须多训练稳定性检查，不只看终点。M1 对照现状【事实】：deep16s 的总 expert bank 同为 256 但布局不同（外层也 16），JSON 无 FLOPs / KV，应补算并写进 m1_check 的等预算断言。
⑦ 与本项目的 LoopTitan 判断方向一致：06:153 “A1 不做降档”。

**(e) TFLT。** 对 Inkling：layer-mode 的子步要在每个子步前后保存 / 恢复 KV、conv、controller 与 bank 写入（rsi-loopers looping.py 的 rk_window(10,13)、K = 2、β = 0.3 给出了一份需要恢复的状态清单），而且路由每子步重算（layer-mode 不固定路由，见上）。TFLT 本身：约 720 个（cell, config）对按 cell 选最优；60% 正、27% 平、13% 负；缓存不更新一律灾难（G.2）；first_n 从不胜 full（C.3）。结论 HOLD：它**多花计算换质量**，与本项目的速度目标方向相反，只能作为“困难任务的 N2 质量臂”单独立项。A1 / A4 的遍外扩展另有负面数据：rsi 报告基座在 4 遍时崩（DeepScaleR 50.0 → 3.1，GSM8K 93.8 → 3.1，复读 95.3%），本项目没有测过 A1 R = 4，不能直接当作 A1 事实，但提示 sub-step 型外推的风险。

**(f) R4 与 PR 51161。** PR 的 B 臂【事实】：末遍写入，早遍每次读“已缓存前缀 + 本 chunk 自己的 K”，conv 每遍独立，适用于**所有** loop 层（含 SWA），实测 KV 232.7 → 118.8 MiB（−49%），128 个贪心 token 逐 token 相同，评审者（approve）称与 sglang 的 `--inkling2-loop-share-cache` 核对过一致；作者本人称 static 模式 last_loop 慢约 10%（3.49 对 3.80 tok/s，本机换算约 −8%）。
三个关键点：①【推断】**语义依赖 chunk 划分**：早遍在同一次前向的 chunk 内对前面 token 读的是自己的 K，chunk 外读末遍 K。单 token decode 时前一 token 已是末遍 K；8 行 verify 时前 7 行读早遍自己的 K；prefill 里 chunk 大小又变一次。所以 PR 的 B 在**推测解码与分块 prefill 下目标分布随划分变化**，与逐 token AR 不一致；PR 的“128 token 相同”只在单 token decode 下测过。修法是 2DSD 式固定窗口：W（含 query 自身）≥ 最大在途行数，query 读自己最近 W 个位置的 K、更早的读末遍（cut = position − W + 1）。我们的 R4-B 应采用此定义：06:67 的字段已有 prefill_chunk_policy，**缺 W 与 verify 行归属**，应补进。②因果：rule 头注明确 prompt 原生、末遍与首物理层永远同遍因果；与 06 的 A / B / C 臂一致，首轮只在 decode 共享。③2DSD 的 Inkling 入口拒绝共享，因此共享对 Inkling **没有任何已发布验证**；PR 的 128 token 相同不等于无损（数量太小，且同一 argmax 路径）。成本：B 臂每 decode 步 conv 仍按遍保存，不减少 48 visits 的 attention 次数（GPT 925 行同意）。

**(g) 动态早退 vs T33 / T34 / T47。** 先定名：Gears = 请求级（T33，DEFERRED，且 DSpark 拒收 R ≠ 3 草稿）；2DSD / LS = 无损验证下的早读（T34，NO_BENEFIT 的 0.90×）；T47 = 专家内剪枝（KL 门不过）。真正未做过的是**token 级有损早退**（每 token 决定跳过第 3 遍）。是否同一假设：
- 与 T47：不同假设（剪专家 vs 跳遍），但**同属有损**，门仍是 KL mean ≤ 0.005，不能因改名放松。
- 与 T33：不同（请求级 vs token 级），但需要同一前提——A4 可在 R < 3 下正确执行、且没有草稿——这一点 AD-G0 已判 A4 plain R = 2（184.5）低于 A4 DSpark 200.2 × 1.10。token 级想翻盘，必须让**平均**遍数足够低且草稿仍在，而草稿 taps 绑 48 深度，跳遍行没有 taps[3]，verify 行混合深度。
- 与 T34：LS 是无损，早退是有损；T34 的“一致率”数据（A4 0.902 / 0.935；A1 0.706 / 0.764）可作早退上界的输入。
- 信号：cosine 不可靠【事实 + 推断】——Mini 上 cos(1,2) = 0.94 会让“已收敛”的判断跳过第 3 遍，而 cos(2,3) = 0.17 表明第 3 遍改得最多（A1，外部自报，A4 未知）。置信度（margin / entropy）**没有数据**：T32 jsonl 只有每遍 argmax；要测须新增列（见上）。
- Oracle 上界【推断，A4 数据】：“任何一遍一致就停”= 0.902 × 3.67 ms + 0.033 × 5.42 + 0.065 × 7.18 ≈ 3.96 ms/token；继续跑的 9.8% token 还要付重复的早 coda + head（估 0.2 ms）→ 约 4.1 ms ≈ **245 tok/s**，比 A4 + DSpark 200.2 高。它假设完美 oracle、且早退 token 的后续 KV / conv 行可免费近似：实际要么补跑后遍（不省）要么近似（= R9 2×2 的问题）。反过来，打平 A4 + DSpark 的 1.05× 门（≈ 4.76 ms）要求**平均遍数 ≤ 约 1.6**（按 3.67 / 5.42 / 7.18 线性内插；这是先验门，不含任何门限判定与回填成本）。所以**上界存在、门未过、代价机制未解决** → 不是“已证伪”，是 HOLD。重开条件：先有能产出 margin 的数据，且 CPU oracle 显示 ≤ 1% top-1 失配下平均遍数 ≤ 1.6；T32 jsonl 只有 picks 与 final（t32_report.py），**没有 margin**，须先给 ls-diag 加一列（约 20 行 + 一次 T21 40 题的 GPU 运行）。

## 候选表

| # | 名称与机制 | sm_89 / 本模型可行性 | 依赖 | 与既有任务 / 已失败实验 | 收益上界 | 契约 | 最便宜证伪 | 类 |
|---|---|---|---|---|---|---|---|---|
| 1 | LoopCD-Hidden，A4 R = 2 + 两处 axpy（coda 前） | 可行：R = 2 时两份参考已驻留，无新 KV | T32 ls-diag | 不同于 T34（无损）与 R9（历史深度）；A1 不做 | 若达标，A4 R = 2 ≈ 1.32× plain（T32 实测值，旧 profile）；但**仍与 DSpark 互斥**，净收益 = R2 plain − R3 + DSpark，目前为负 | N2（先当测量 P） | ①L0：dump A4 第 1、2、3 遍末的 A 与 cur 全向量（cmd_verify_model 路径已有，GPU ≈ 10 min），CPU 算 cos(Δ21, Δ32)、ω*、cos²；②L1：LsDiag 在第 2 遍末（pass 下标 1，R = 2 的 coda 前）加 ω ∈ {0, .1, .2, .3, .5}（约 60 行，15–20 min GPU，T21 的 40 题；同一批跑 A1 作预期失败的对照）。门：A4 一致率 0.935 → ≥ 0.967 **且** KL mean ≤ 0.005；否则停。A1 先验失败（起点 0.764） | CANDIDATE（先 L0，cos² < 0.25 或 ω* < 0.1 直接降 HOLD） |
| 2 | LoopCD-Logits / Adaptive ω | 可行但贵：第二次 coda（6 层 + 全局 KV）+ 第二次 head | 同上 | 与 2DSD early-coda 状态共用工程 | 未知，待实验；mlx PR 实测为负 | N2 / P | 与 1 的 L1 一起，用真实两次 coda 的离线 logits 算 KL，不改 decode 路径，≤ 30 min GPU | HOLD（条件：1 达标但差一点） |
| 3 | token 级有损早退（margin / entropy 门，跳第 3 遍） | 可表示；需混合深度行的 KV / conv 回填或近似 | R9 2×2、AD-G0 | 不同于 T33 / T34 / T47（见 (g)） | Oracle ≈ 245 tok/s（推断，无回填，A4，对 139.3 plain / 200.2 DSpark） | N2 | ①ls-diag 加 margin 列（约 20 行），T21 40 题，GPU ≈ 15 min；②CPU 画“阈值 → 平均遍数、失配率”。门：失配 ≤ 1% 时平均遍数 ≤ 1.6 | HOLD（重开：见 (g)） |
| 4 | PR 51161 式 R4-B，**固定窗口 W** 版 | 可行：只改早遍的 K/V 选择；全局层 L11 / L17 | R4 因果 oracle | R4 已立；新增“chunk 依赖”问题 | 存储：core 全局 6 → 2 份（每份 2112 B/token，200K ≈ 0.39 GiB/份）；带宽不减 | N2 | CPU / 小图：因果 oracle（逐 token 重放）+ 8K 内三臂 KL；W ∈ {1, 8, 16}；另核对 B-verify 与 B-AR 的 token 一致性（证明 / 证伪 chunk 依赖） | CANDIDATE（T53 之后；容量收益本身不插队） |
| 5 | T52 LPW03 补 **W33 + 分遍替换诊断 + ≥ 512 题** | 待 LPW02 | T52 | 原任务，扩展臂 | 未知，待 LPW01 / 02 | N2 | 先只加“分遍替换”eval（不增训练量）；W33 复用同一训练程序 | ADOPT（写进 T52 合同）；W33 臂为 CANDIDATE |
| 6 | 训练容量对照（LoRA r 扫 / 全 Q/O + expert down LoRA） | 显存未知 | LPW02 | T52 的证伪边界 | 未知 | N2 | 只在 H1 为空时做；先读 LPW02 的峰值显存 | HOLD |
| 7 | M1 gate-init 探针：记录每次 eval 的 mean |tanh(message gate)|、掩码 gate 幅度 | 仅训练端 | M1 | 新 | 解释 n = 32 失败率与种子方差（待验证） | — | 在现有 4 颗种子上重跑 ×1 的 forward hook，零额外训练预算；再加 init-scale × {1, 4} 两臂，n = 16，每臂 8 颗种子 | CANDIDATE（先 hook） |
| 8 | M1 新数据版本（答案标记 + 已见配对 OOD + 单 query）+ OOD 预测偏移直方图 | — | M1 | 见 (a) | 使 OOD 结论可解释 | — | m1_train **不保存权重**（无 torch.save），所以直方图须先在训练结尾的 ood 评估里加一列（几行）并重跑 1 颗种子（n = 16，2,500 步），再定 ①–④ | ADOPT |
| 9 | 分遍替换 / 逐遍一致率做成 ls-diag 常规输出（含 top-5 覆盖） | 已有 ls_picks | T32 | 扩展 T32 | 无直接速度收益 | 只读 | 加 top-5 覆盖一列，CPU 汇总 | ADOPT（低优先） |
| 10 | 2611.33468 的“首遍可恢复性”指标与 T52 筛题联动 | — | T32 | — | 帮助挑教师 / 题 | 只读 | 9 的结果 + 论文 App. B 口径 | CANDIDATE |
| 11 | TFLT layer-mode / block-mode 子步（质量臂） | 需 KV / conv / bank 快照 | — | 与 DSpark 正交 | 质量 ?；**速度为负** | N2 | 只在“困难任务质量臂”立项后；先跑 TFLT 的 HF 小模型复现 | HOLD |
| 12 | 2611.30634 / 2611.34923 式结构（矩阵记忆、单遍递归） | 需新训练 | T37 / T40、R13 | 已有任务 | 未知 | 训练 | M1 内 2×2（R13） | HOLD |
| 13 | Google DCA 深度复用 | 已测 | — | DCA NO_BENEFIT（1.8 / 1.5 / 1.9%） | 已证伪 | — | — | REJECT（复活条件：改成训练端结构时转 R13） |
| 14 | 4 遍及以上档（“更深”） | A4 训练范围 1–5 遍（T18 已跑通），A1 系基座 4 遍崩（rsi 自报）；A4 R = 4 未测质量 | T36 | T36 NOT_RUN | 未知；每遍 +12 visits，速度必降 | N2 | A4 R = 4 的 16 题 KL / 复读检查，15 min GPU | HOLD |
| 15 | Atlas 风格**请求级**档位（keyword 路由） | 可行 | T33 | 就是 T33；A4 无草稿 | 最好 1.32× plain（T32），但低于 A4 + DSpark | N2 | 复用 T32 数据 + 关键词分类（CPU） | HOLD（T33 DEFERRED，重开条件：A4 R < 3 有草稿） |

## 新发现（除注明外为我的推断）

1. **M1 的 message gate 初始化近似关闭**【源码事实 + 推断】。HF 参考 Inkling2LoopMessageGate（inkling2_loop modular 173–190）：message_gate = tanh(message_gate_proj(down_proj(norm concat)))，无非零偏置；Inkling2 的 _init_weights（inkling2 modular 1165–1181，initializer_range = 0.02）没有为门做特殊初始化。M1 取 rank 16、D = 256：输入 RMS ≈ 1 时 z 的 std ≈ 0.02·√512 ≈ 0.45，门输出 std ≈ 0.02·√16·0.45 ≈ **0.036**（估算，未实测）→ 起步时第 2、3 遍约等于第 1 遍重算（x + 0.036 × message）。dlouapre 的玩具实验（外部）里“全关起步”的 Inkling 式门在 2,000 步后只到约 0.06，循环模型与不循环持平。M1 的 n = 32 失败（4 颗 3 颗不学）和 k4 的大方差都可能来自**门何时打开**而非 ledger / T37 臂的差异。低成本验证 = 候选 7 的 hook；若门幅 < 0.1 是失败种子的共同特征，首筛应先固定门初始化再比臂，否则把门打开的随机性当成臂的效果。
2. **chunk 依赖的 last_loop KV 目标**（见 (f)）【推断，需对 PR 分支写最小因果复现确认】：这是第一条把“PR 看似无损的 128-token 一致”与“推测解码改变目标”联系起来的理由；若成立，任何把 R4-B 用在 DSpark verify 上的方案都必须先冻结 W。
3. **d2027 / v1 的第 3 遍变号可能是 A1 的固定遍数指纹**【推断；rsi 的 v1 与 Goodfire 的 d2027 是否同一方向未核实】：Mini 的 coda 可能期待第 3 遍的负向 d2027。A4 在 R = 2 下一致率 0.935，提示 varloop 训练让 coda 接受任意一遍末的状态，但 A4 的激活没有测过。最小实验：A1 上把第 2 遍末 cur 的 d2027 分量替换为第 3 遍均值（一次 ls-diag 补丁），看 A1 第 2 遍一致率是否从 0.764 回升；回升 = 差距主要由单一坐标造成，A1 也许能用“坐标校正 + 2 遍”；不回升 = A1 的第 2 遍缺整体计算。10 min GPU，纯诊断。
4. **外部交叉核对 A4 R < 3**：Atlas（varloop-Q4_0、4090、-c 4096、无草稿）自报 2 遍 1.32× / +2.9% PPL / 94.06% top-1，1 遍 1.87× / +7.0% / 90.38%；与我们 T32 的 1.324×、0.935、0.902 在同一方向。可写入 09_sources 作为外部佐证，不能当本机数据。
5. **LoopTitan 附录 D.2 对 LoopCD-Hidden 的间接反证**【推断】：looped MoE 上给 prelude 后、各遍末的状态配三个标量权重，验证拟合把 0.89–0.91 放在末遍，且混合比“只用末遍”差 0.35–0.71 mBPB；(1+ω)末 − ω早 需要早遍权重为负，该实验没有发现它有用（权重是否允许为负未写明）。其设定与 Inkling 不同（不重启、2 遍），仅作先验。
6. **LoopTitan 附录 D.1–D.2 还给 token 级早退一条弱支持**：“第二遍增益最大的 20% token 占其全部增益的 64–95%”，即收益高度集中，支持候选 3 的存在性（不支持可判定性）。
7. rsi-loopers 的 layer-mode 子步恢复清单（looping.py：KV / conv 快照 + 每子步重算路由）可直接当作我们 TFLT 工程的状态检查表，不必再推导。

## 未能核实与原因

- **L0 / L1、margin、M1 偏移直方图、门幅 hook 的实测值**：需 GPU 或重训，未运行。
- **LPW02 的 24 GB 可行性与 ≤ 10 GPU·h**：Unsloth 路径未在本机读，反向未测。
- **PR 51161 的 chunk 依赖**：静态推断；未运行，未写最小复现。
- **Goodfire Figure 9 的逐遍数字**：网页只给图，取不到数值。
- **DCA 原论文 2502.06785、2610.02383 LPT、2610.31633 BeNice 等 MoLT 参考文献**：未读。
- **Atlas Engine 源码**：只读 README 与 PR#6 正文，Gears 的请求级结论来自正文描述，未看代码。
- **rsi-loopers 的 L17 数据**：作者自报 JSON，未复现；Goodfire 的 d2027 来自页面文字，未见原始激活。
- **T32 的 margin**：本机 t32_report.py 只读 picks / final，jsonl 没有 margin；原始 jsonl 在 4090 上，字段以脚本推断。
- **Self-Rewriting 的两次未分析会话（C 级）与 Maco-RL 的代码**：论文未公开代码，不能复核；八次会话的“全部报告”只凭作者声明。
