# 推测解码 / 草稿 / 采样 / 2DSD 调研与核实（spec）— 2026-11-30

范围：GPT 文档 §4（352–559）、§7.5（819–861）、§9.1（1027–1047 的推测相关行）；Gemini 文档 57、59–61、75、120、125–140、220、226 行。fork 以 6d735ca 为准。
标注：【事实】源码、论文或原始记录有一手证据；【推断】由事实推出、未直接测；【待验证】要实验。外部数字只属于作者的模型、硬件和口径，本文不外推。证伪实验的阈值都是我的提议，不是项目既定门。

## 阅读清单

| 资料 | 实际读到的程度 | 没读的部分 |
|---|---|---|
| 2611.33111 Draft Calibration | 正文与附录 A–B 全文 | Fig.3 曲线像素读不出，没有 Td=0 的实际接受长度 |
| 2610.19792 JetSpec++ | 正文与附录 A–F 全文 | 参考文献 |
| 2DSD 论文（22 页） | 全文；本文引用的数字又从 PDF 文本流抽取核对过一遍 | 表格列对齐靠人工判断 |
| 2408.07978（Gumbel 耦合） | 只看了 HTML 里与定理、公式相关的命中行 | 证明与实验节；不算读完 |
| 2DSD 仓库 235dacc | README、configs、looped_sampling.py、inkling2_2d.py / inkling2_sampling.py、looped_2d_finalized.py 与 inkling2_batch.py 的大部、两个 Inkling 草稿的 HF config 与 README | looped_2d_finalized.py 760–970、1330–1340；inkling2_batch.py 330–640 的一部分；inkling2_graph.py；twodsd.py 只读 452–525；训练代码；其余测试 |
| squid5090 124afb8 | shortlist 装载（weights.zig）、kernels_dspark.cu 905–1400、shortlist 全表解析；README / LEARNINGS 的相关段 | LITE.md、PLAN.md、engine.zig、ledger.jsonl 只做关键词检索；其余内核没读 |
| TandemEngine afa079e | staircut.py、accept_model.py、topk_small.py、roundplan.py 全文；coupled.py 大部；dflash2_head.py 约 1–400、560–740、830–1030；speculative-decoding.md 大部 | corrector.py、keyed_noise.py、sample.py、exactness.md（只见检索命中行） |
| TensorFold | PR #4691、#5020 正文；#4691 head 的 sample_nucleus.cuh 全文与 sample.cu 差异 | 本机克隆 b6bbe11（11-25）**不含**这两个 PR（分别于 11-26、11-27 合入）；#5020 的 Metal 代码没读 |
| magnitude efb5f4e | cost-model/speculative.rs 1–330；draft_control.rs 约 1–420、470–640 | 其余 |
| fork | dflash2.rs 全文；dspark.rs 1–345、415–827；dspark.cu 215–602；inkling.cu 采样段；inkling.rs 1035–1330 | dspark.rs 346–414 |
| 项目记录 | 07_tasks.md 的 T21 / T26 / T32 / T34 / T45 / T50 / T53 行；tools/t20、t21、t32、t50 的 results | T21 / T32 / T50 的逐轮、逐步原始文件在 4090 的 runs/ 下，本机没有 |

指令式文字：PR #4691 正文有请维护者在 GB10 上跑测试的请求，PR #5020 有贡献检查单，都按资料处理，未执行。

## 论断裁决表

### GPT 文档

| 行 | 论断 | 裁决 | 证据 |
|---|---|---|---|
| 356 | 默认 burst，k 从 3 起，下界 2；model 策略有 H100 fallback，不能选 plain；两个草稿在请求开始按 alt_from 选 | 属实 | dspark.rs:422–555；inkling.rs:1030–1038（spec_begin 只比较一次 alt_from） |
| 358 | T21 早已要求 plain 为显式候选 | 属实 | 07_tasks.md:28：按 E[N(k)]/C(k,L) 选 k，plain 是显式候选，缺项或身份不符回退 plain；代码没有 k=0 分支 |
| 365 | E[N(k)]=1+ΣP(A≥j) | 属实 | Draft Calibration B.2 的 Lpos 同式 |
| 376 | round 顺序 forward→accept→conv_commit→store_ctx→draft，sample 含在 forward 内 | 属实 | inkling.rs:1070–1098 |
| 387、389 | CostTable / RoundObservation 现在缺失 | 属实 | Policy 只有按 k 的 EMA；ASTRAL_SPEC_LOG 只写 pos、k、acc、ms（inkling.rs:1107–1133） |
| 429 | reset 不重置策略历史 | 属实 | inkling.rs:1281 起的 reset 不碰 Policy；07_tasks.md:170 更正 ⑤ |
| 433–447 | C1 的 P(accept)=p(d)，上界 max p；argmax 不变的温度缩放不改变 C1 | 属实 | Draft Calibration A.1 / A.3：Td=0 就是草稿 argmax 的点质量，A(0)=p(argmax q)；JetSpec++ F.3 给出同一验证规则 |
| 449 | 采样约 +0.13 ms，top_p 约 +0.40 ms，后一项全消除的上限约 5.9% | **部分属实，数要改** | t50.txt 三次均值：6.777 / 6.906 / 7.172 ms。+0.40 是相对贪心的**总**增量，top_p 自身只有 **+0.27**；只消除 top_p 的上限是 0.27/6.906 ≈ **3.9%** |
| 471 | 把 argmax 的 softmax 当 q 会错（p=0.6、softmax 0.9 → 2/3） | 属实 | JetSpec++ F.3 有同一个反例 |
| 472、487 | DFlash2 的条件 q 只有按实际前驱逐步抽样时才可登记；现有 chance 不是提案概率 | 属实 | dspark.cu:561–602：prev_s 是实际选中的候选，每步 16 个 sc[] 都在手；chance 是 argmax 在 16 项 softmax 中的值。Tandem dflash2_head.py 的 walk_sampled 就是在 walk 内抽样并返回逐步 16 项 q |
| 474 | 树、best-of、anchor 改写不能用最后一次 softmax 当 q | 属实 | 2DSD looped_sampling.py：argmax 草稿 = one-hot，anchor 的 q = p_r1，fork 的 q = 归一化残差 |
| 477 | replay 保留旧轨迹，不能当新策略的无偏速度证明 | 属实 | B.2：replay 对 online 的 MAE 1.83–2.64%，最大 8.7%，作者也只当代理 |
| 499 | top_p 的 26 次二分保留边界并列，与“最短前缀”定义不同 | 属实 | inkling.cu:602–663；TensorFold 与 2DSD 都用“按 key、再按 id 的最短前缀” |
| 522 | T26 失败不能推断所有 shortlist 无效 | 属实 | T26 是 2 bit 近似筛选；shortlist 是原权重行的子集。机制不同，但同受 head 占比约束 |
| 524 | squid 是 32,834 静态 + 16,384 动态 | 属实 | 我解析全表：前 32,768 项并上 199990–200057 共 **32,834** 个；constants.zig:64 动态 16,384 |
| 524 | 没有证据证明“几乎 100% 覆盖” | 属实，**且有反例** | 见 (c)：T20 B 集 2,560 个生成 token，32K 静态覆盖 95.8%，最差一例 84.4% |
| 535 | 49,152 行 120.32 MB；全表 492.11 MB | 属实 | Q8_0 每行 2304×34/32 = 2448 B |
| 537 | head 占 4.77%，上限 5.01%；省 76% 时 3.76% | 属实（只对 DSpark） | 07_tasks.md:164。DFlash2 的 head 占比**没有测过** |
| 550 | SWITCH 自 CUDA 12.8 加入、不需要 PDL | 无法核实 | 不在本次材料内 |
| 556 | Prompt Lookup 不能只在 host 换 token 就省掉草稿成本 | 属实 | 每轮的图以 draft 结尾（inkling.rs:1070–1098），下一份草稿已产生 |
| 558、1035 | JetSpec++ 的收益来自第二张 GPU | 属实 | Table 3：JetSpec++ 与 SSD 为 2 张 GPU（GB200），其他方法 1 张 |
| 821–826 | 2DSD 真实跨 pass 合批，与串行 T34 不同 | 属实 | looped_2d_finalized.py / inkling2_batch.py：一次 core 调用处理处于不同 pass 的全部节点 |
| 830 | 一个物理层调用不等于一次 DRAM 读；公开 Inkling 保持 per-loop KV | 属实 | 论文：权重读被摊薄，per-loop KV 读不被摊薄；README:59 “2DSD scheduling only, without KV sharing” |
| 832 | R3 的 3.71× 相对 official plain，MTP 已 2.77×，相除约 1.34 | 属实 | HF 草稿 README：92.5 / 257.2 / 344.7 tok/s（H100 NVL）。没有同引擎的普通 DFlash-2 行，深度重叠的增量无法分离 |
| 834 | 657b53b 与 91a57fe 未证明同权重 | **可以更新：已证明同权重** | HF tree API：两个 revision 的权重 shard（79e60b65…，与 01_model.md:65 一致）、mtp、tokenizer 的 LFS oid 逐一相同；config.json 只多 tool_call_author_name_mode 一项 |
| 836 | A1 没有配套 drafter；特征 [2,7,12,17,22] 与 [5,23,41,48] 不同 | 属实 | configs/models.json 的 inkling-2-mini 为空；inkling2_reference.py:155；草稿 config 展开为 visit [2,31,36,41,46] |
| 856 | 两份 early-coda 全局历史在 200K 约 0.79 GiB | 属实 | 01_model.md:9：coda 只有 1 个全局物理层（23）；200,000×2112×2 B = 0.787 GiB。不含 local、conv、分支 |
| 860 | 2DSD 的 suffix 不是普遍 full-q | 属实 | 同 474 行 |
| 1034 | C1 的 argmax 不变时 Draft Calibration 无直接收益 | 属实 | 同 433–447 行；且收益依草稿而变：Table 2 中 DFlash +0.10%、DSpark 0% |
| 1091（范围外） | Magnitude 文档的“verify 约一次 decode”等 | 无法核实 | 没找到对应文档；读到的代码是实测耗时加结构先验 |

### Gemini 文档

| 行 | 论断 | 裁决 | 证据 |
|---|---|---|---|
| 59 | 只降 Td 严格无损，+5%–22% | 部分属实 | Table 1：接受长度 +8.82 / +10.89%，吞吐 +5.13 / +22.08%，全部**相对 Td=1 的抽样草稿**，Tt=1、top_p=1 |
| 129–131 | C1 对 T50 即插即用，接受 +9–15%，吞吐 +8–22% | **不成立（对当前 C1）** | 我们的草稿是 argmax，正温度缩放不改变 d，已处于 Td=0；没有 q 的“拒绝检验”可改。机制只对 C1K / C2 有意义 |
| 60、133 | StairCut 阶梯表，verify_rows 到 16 | 部分属实 | 机制属实（staircut.py）；但 dspark.rs:650 与 QITEM_ROWS=8 使 verify 最多 8 行；T21 成本近线性（8.3+0.96k；16K 为 9.7+1.4k），不是平坦台阶 |
| 133 | Lookup 零算力 1.5–3× | 无法核实（要实验） | 命中后 verify 与 store_ctx 仍要付；本项目没有复制类负载的命中率 |
| 134 | 替代 draft-alt 4096 后永不负加速 | 部分属实 | draft-alt 静态属实；“永远”无法由成本表保证（需要 plain 分支与重入规则，GPT 406–413 行） |
| 61、136 | 2DSD 在 L40S 跑通，最高 7.6× / 5.5× | **部分属实，拼接了两组数** | L40S 属实，但论文 Table 5 的 L40S 值是 Ouro-1.4B 4.88×、Ouro-2.6B 8.56×、Dory 5.19×；7.6 / 5.5 是论文主结果（README:27）。**Inkling 没有任何 sm_89 数字** |
| 137 | 无训练轻量版 | 无法核实（要实验），前提偏弱 | 第 1 遍接 head 的一致率 T32 已测：A1 **0.706** / 第 2 遍 0.764（sn 0.647 / 0.730），A4 0.902 / 0.935。论文的草稿是训练过的 depth-conditioned 模型 |
| 138 | Last-Loop KV 共享，36→12，3× Core KV | 部分属实 | 公开 Inkling 路径不支持，且改变模型（N2）。3× 只对 core 槽位成立；200K 的主要占用是 8 个全局 visit（01_model.md:9、41），core 的 6 个并成 2 个后为 4 个，全局 KV **2×**【推断】 |
| 57、140 | Radix top-p 把 −5.6% 压到 <1% | **不成立** | Gumbel 单独就 −1.9%（t50.txt），top_p 归零也到不了 <1%。#4691 只改 1024 候选块质量不足时的**扩展路径**；作者注明是合成计时，不是端到端加速 |
| 120 | 4-bit 草稿头约 2× | 不成立（数字） | #5020 是 Apple Metal、默认关；服务端 M5 Pro +6.80…+25.00%、M5 Ultra −2.69…+10.82%。我方见候选 8 |
| 75 | JetSpec++ 双 GPU，草稿加 adapter 3.37B–6.2B | 属实 | 附录 A：adapter 2.32B / 4.47B；附录 E：草稿 1.05B / 1.73B；相加 3.37B / 6.20B |
| 220 | C1 / C2 / C4 合计 +15–30%，P0 | 不成立 | 当前 C1 为 0；C4 单项 ≤3.9%；T21 实测 burst 与每桶最优固定 k 只差 −0.7…+2.3% |
| 226 | C3 / D2 1.5–2.5× | 无法核实（要实验） | 无 A1 资产、无 sm_89 Inkling 数据 |

两文冲突：C1 的收益、top_p 上限、rows 上限、2DSD 对 Inkling 的适用性，均是 **GPT 对**；GPT 需要改的是 449 行（0.27 / 3.9%）与 834 行（权重已证明相同）。

## 候选表

### 五个指定问题的直接回答

**(a) C1 与真实 q。** 上界与诊断量：E[p(d)]（现状）、E[max p]（确定性草稿的上界）、E[Σ 1/Σ max(p_y/p_x, q_y/q_x)]（同噪声耦合）、E[1−TV(p,q)]（C2 的上界）。四者可在同一批 verify logits 上离线算。三个来源对 q 的定义：Draft Calibration = 全词表 softmax(logit/Td)，Td=0 是点质量；JetSpec++ = argmax 提案，点质量；2DSD = 草稿 one-hot、anchor 用 p_r1、fork 用归一化残差。三者都不把 argmax 的 softmax 当 q。我方 DFlash2 可以登记条件 q，但抽样必须在 astral_df2_select 的循环内。

**(b) 2DSD。** 摊薄的是权重读（dense 与同层专家并集），不是 KV 读：论文 Ouro-2.6B 从 2K 到 32K，无共享 5.90×→4.20×，有共享 6.61×→8.34×；Inkling 属无共享。promotion 的回收**有正有负**（Table 11，带 KV 共享，Ouro-2.6B greedy 相对同 r1 的 early-only）：(1,2) −4.1%、(1,3) +2.3%、(2,3) +2.6%；加 fork 后 (1,2) 为 +20.0%。Ouro-1.4B 的最好点是不带 promotion 的 early-only r1=2（648.7 tok/s）。early-coda 见 856 行。资产：权重与 A4 同一份，A1 没有。

**(c) squid shortlist。** 数据：65,536 个唯一 ID 的频率排名，**语料与生成脚本不在仓库**；README 的“naive 表漏掉 84.4%”我复算得 84.36%，它是**表项占比，不是命中率**。仓库没有命中率测量，只有一条 A/B（ledger 第 7、8 条，其 5090：全表 351.45、32K 368.49 tok/s，接受 55.4% / 55.8%）。Markov 的处理：先在 shortlist 行上算 base logits，radix 取 top-1024，再用全词表 BF16 fold 行精算这 1024 个候选，不是对全词表折叠。
本机复算覆盖率（CPU，只读 tools/t20/results/bseq/ref.json 的 gen：16 例 × 160 = 2,560 个贪心生成 token，908 种）：32K 静态 **95.8%**，49K 与 64K 97.6%；加本例已生成 token 后 96.9% / 98.2%；逐例 32K 最低 **84.4%**，5/16 例低于 95%。口径限制：是目标 token 不是草稿提案；缺 prompt 动态行，所以是下界；16 例不代表负载分布。

**(d) StairCut / 成本模型。** 最小实现 = 按（草稿源、上下文桶、行数）的实测价 + 按深度与 chance 十分位校准的 q + argmax (1+Σq)/(V+draft) + plain 的重探。与我方 Policy 的差距：无上下文桶、无 k=0、不读 chance、两个草稿共用一套状态、reset 不清。

**(e) top-p radix。** 与 26 次二分不等价（集合定义不同），但“一趟评估多个阈值”的做法可以 N0 地用到现有定义上（候选 2）。上限 0.27 ms/token（plain）。

### 1. C1K：草稿与目标共用 Gumbel 噪声 — CANDIDATE（首选）
- 机制：草稿每步取 argmax(log q_Td + G)，G 与目标同一个 Philox(seed, 绝对位置, token id)；等值接受不变。
- 可行性：只多一次逐候选噪声。DFlash2 每步 16 个候选，在 walk 内加（位置 info[2]+t）；DSpark 在 astral_dsp_fold_part 的 argmax 前加。无新显存，不依赖 sm_89 以外的能力。
- 依赖：T45（decode ≡ verify）、T50。公开先例：Tandem 的 inkling2 dflash2_head.py keyed_for 与 coupled.py（AGPL，只参考机制）。
- 与已有工作：research/20261128 的 dflash2.md:79 与 tensorfold.md 第 6 行记过 keyed race，T50 只落了目标侧；不是任何已证伪项的重启。两份外部方案都没提。
- 上界：单步接受 = Σ_x 1/Σ_y max(p_y/p_x, q_y/q_x) ≥ (1−TV)/(1+TV)，且 ≤ 1−TV（2408.07978 的定理式）。q 为点质量时恰为 p(d)，所以把 Td→0 放进扫描范围，最优 Td 的单步接受不低于 C1。**数值未知**。敏感度（不是预测）：T50 的 42.3% 是 accepted / verified（main.rs 的打印定义），不是逐位接受率；若当作 k=3 的几何分布，逐位约 0.63、N≈2.27，每 +0.05 约使 N +8%。burst 的 k 是变的，这个反推只供看量级。
- 合同：N0（同 seed 输出与 plain 逐 token 相同；T=0 路径不变）。
- 证伪：⓪ GPU 0，约 10 分钟：读 4090 上 runs/t50 的 p00 / p05 × {k1,k3,k6,burst,df2} 与 T45 同 prompt 的贪心输出。k1 的接受率就是首位 E[p(d)] 的直接样本；若采样的 k1 接受 ≥ 贪心 k1 的 0.95 倍，空间很小，停。① GPU ≤30 分钟：dump-verify-logits（已有）加导出 DFlash2 每步 16 候选与 sc。② CPU 半天：按 Lpos 算 C1 / C1K(Td) / C2 三条曲线；第 1 步不依赖草稿前驱，最可靠。判据：最优 Td 的 Lpos ≥ C1 × 1.05，且 ≥ 2/3 的 prompt 组为正，才写内核。

### 2. top_p 二分的 N0 提速 — CANDIDATE（小）
- 机制：一趟同时评估 15 个二分节点（26 趟 → 7 趟），或几趟后只扫存活 token。
- 可行性：非负项、固定次序的舍入求和对阈值单调，所以沿**同一串** 0.5*(lo+hi) 浮点中点判断会得到同一个 cut；必须保持线程内与归约次序【推断，待验证】。先例：#4691 的 probe_digit 就以保持原求和次序为前提。
- 依赖：无。与已有工作：T50 的后续，不涉及失败项。
- 上界：plain 0.27 ms/token（≤ +3.9%）；投机每轮一次、各行在不同 block 上并行，按 11.6 ms 的轮 ≤ 2.3%【推断】。
- 合同：N0。
- 证伪：CPU 用已存的真实 logits 重放，cut 逐位比较（≥ 64 行 × 4 组参数，0 处不同）；GPU ≤30 分钟微基准。判据：采样 kernel 的 top_p 增量降到 ≤ 0.13 ms，否则停。

### 3. Policy 补齐成本表、plain、校准 — CANDIDATE（中）
- 机制：见 (d)。Magnitude draft_control.rs 另有三点可借鉴：草稿了但没验证的 token 用后来提交的 token 评分；探测时间封顶 1%；每个成本取最近 3 次的中位数并会过期。我方 Policy 的草稿本来就多于验证数（drafts_after），所以第一点的样本是现成的。
- 可行性：纯 host 逻辑，图与数值不变。
- 依赖：T53 的分桶数据；chance 的 host 回读。
- 与已有工作：T21 的 model 策略 1.539× 低于 burst 1.564×，burst 加 k ≤ 7 为 NO_BENEFIT。同为“选 k”时上界已知很小；新内容只有 plain 分支、上下文桶、草稿源选择。
- 上界：选 k 部分 ≤ 2.3%（T21 各桶 burst 对最优固定 k）；草稿源与 plain 部分未知，待 T53。
- 合同：N0（只改轮长）。
- 证伪：GPU 0：用 T21 的 ASTRAL_SPEC_LOG（在 4090 上）算 oracle 选 k；oracle 相对 burst < 1.5% 就只做 plain 与草稿源门控。T53 是否落逐轮日志要先确认。

### 4. C2（登记 q 的拒绝采样）— HOLD
- 机制：walk 内抽样，登记 16 项 q，min(1,p/q) 接受，残差 (p−q)+。
- 可行性：DFlash2 可行；账本约 k×16 项；残差要在全词表上归一化，且要包含 top_p 截断后的 p。
- 依赖：C1K 的同一批 dump。与已有工作：T50 暂缓项（20261129/review.md §3）。
- 上界：1−TV，与 C1K 的差 ≤ 1−TV − (1−TV)/(1+TV)。合同：P（不再与 plain 同 seed 同序列）。
- 证伪：候选 1 的 ② 顺带给出；GPU 0。**重开条件**：C2 的 Lpos 比 C1K 高 ≥ 5%，且用户接受 P 合同。

### 5. 2DSD 调度的 oracle 审计 — HOLD
- 机制：见 (b)。可行性：机制上不依赖 sm_89 以外的能力；难点是每个 readout 的 coda KV / conv 状态与 8 行上限。
- 依赖：T32 的 ls-diag 逐步记录；匹配的草稿。A1 没有，A4 有。
- 与已有工作：T34 是**串行** LS，T32 的门判它不过；跨 pass 合批是不同假设，所以不是复活，但 A1 的早读出一致率（0.706 / 0.764）对两者同样不利。论文里首遍一致率 49.8% 的 Nanbeige 上 2DSD（2.37×）低于 DFlash（3.17×），91–94% 的模型才占优；A1 介于两者之间【推断】。
- 上界：未知，待模拟。**不能**用单遍成本的倒数当上界（一次调用可提交多个 token）。合同：调度 N0；KV 共享 N2。
- 证伪：GPU 0，约半天：拷回 T32 记录，CPU 模拟分支集合，成本用 T32 的每遍 1.75 ms 加固定约 1.9 ms（A4，T21 协议）与每多一行的实测价。判据：A4 ≥ 200.2 tok/s × 1.15 才谈 8K 原型。**重开条件**：过此门；A1 另需首遍一致率 ≥ 0.9 的草稿或 readout。

### 6. 用公开 varloop DFlash-2 草稿给 A4 做一维草稿 — HOLD
- 机制：不做二维，只把草稿当普通 DFlash2（最后一遍特征）。
- 可行性：5 层、block 8、conv 2 / 16、rank 256、top 16、after-correction 与我方一致；**不能直接加载**：dflash2.rs 要求 4 taps（它 5 个）、要求 sliding_window（它为 null，全注意力）、selector 字段位置不同。文件 1.11 GB（BF16），训练长度标注 65536。
- 依赖：新 taps 与全注意力草稿 KV。与已有工作：20261128/dflash2.md:245 写过“A4 要重训”，现在有公开资产，这条前提可更新。
- 上界：未知；对照是 A4 + 自带 DSpark 200.2 tok/s（T32）。合同：N0。
- 证伪：离线 teacher-forced 一致率，GPU ≤1 小时，加 loader 约 1 天。判据：k=7 平均接受长度 ≥ 自带 DSpark +10%。**重开条件**：A4 成为部署或 T52 的目标。

### 7. 草稿 head shortlist — HOLD
- 机制：见 (c)，只缩草稿提案。可行性：可行；动态行要跟随已提交前缀。依赖：T53 profile。
- 与已有工作：不是 T26 的重启，但同受 head 占比约束，T26 的 5% 门没过。
- 上界：DSpark 0.55 ms/轮：32K 静态最多省约 84%，即 ≈ 4.0%；含 16,384 动态行约 3.6%；未扣 gather 与接受损失。DFlash2 **未知，待 T53**。合同：N0（C1 / C1K 下输出不变）。
- 证伪：GPU 0：用 T21 / T50 的草稿 token（在 4090 上）重算命中率，分中文、代码、工具字段。**重开条件**：某草稿的 head ≥ 5% 轮时间，且含动态行的提案命中率 ≥ 99%。

### 8. 草稿 head 4 bit 副本 — DSpark：HOLD；DFlash2：CANDIDATE（待验证）
- 机制：只给草稿用的低位 head。可行性：fork 已有 NVFP4 副本开关 ASTRAL_DRAFT_HEAD_FP4，但**只接在 DSpark 路径**；DFlash2 直接用 tw.output。
- 与已有工作：DSpark 有代码注释“不更快，接受略低”（dspark.rs:118–120），**我没找到对应的原始记录**，所以按规则不能判 REJECT；T26 另给出上界。20261128/dflash2.md:212 建议在 DFlash2 下重测，未做。
- 依赖：T53 的 DFlash2 head 占比。上界：DSpark 读量减半约 2.4%；DFlash2 未知，待 T53。合同：N0（输出）。
- 证伪：接线约 20 行，GPU ≤30 分钟，T21 协议配对。判据：净 ≥ 3%。DSpark 的**重开条件**：找到原始记录或 head 占比 ≥ 8%。

### 9. Prompt Lookup — CANDIDATE（先做零 GPU 统计）
- 机制：后缀匹配给草稿，命中时跳过草稿网络。可行性：要处理在途草稿与 store_ctx（GPT 556 行）。
- 依赖：无。与已有工作：新项。上界：未知，只在复制类负载上有。合同：N0（greedy / C1）。
- 证伪：GPU 0，CPU 1 小时：在 T21 / T25 的输出 token 上离线匹配（n = 8 / 16）。判据：某类负载命中轮占比 ≥ 15% 且命中后平均多接受 ≥ 1 个 token，否则记 NO_BENEFIT。

### 10. JetSpec++ — 双 GPU pipeline：REJECT；单 GPU 的 J1-R1 自精炼：HOLD
- REJECT 理由（硬约束）：pipeline 的速度来自第二张 GPU（Table 3）；单卡还要放 adapter，按其论文参数量是 2.32B / 4.47B，24 GB 内没有余量。
- HOLD 部分：Table 16 的关键路径版 J1-R1 接受长度高于 DSpark（8.10 / 9.82 对 7.31 / 9.01），但该表不计草稿时间，且需要训练专用草稿与 adapter（172–219 GPU·h 只是 adapter）。上界未知；合同 N0；**重开条件**：T43 类训练资源立项。证伪：先算单卡草稿时间账，GPU 0。

### 11. 训练一个 top-8 重排 corrector — HOLD
- 机制：Tandem 在 coupled 草稿上加小 MLP 重排（其模型与口径：61.0 对 58.9 tok/s）。可行性：只改提案。依赖：候选 1 与训练数据。与已有工作：R7 / T43 后续。上界未知；合同 N0。
- 证伪：候选 1 的 dump 上离线训练，约 1 天，GPU ≤1 小时。**重开条件**：C1K 落地且 16 候选的 oracle 命中明显高于实际。

## 新发现（两份文档都没有；除注明外为我的推断）

1. **C1K**（候选 1）：对 T50 的采样请求，是唯一既不破坏同 seed 合同、又能让 Draft Calibration 的 Td 起作用的路线。
2. 【事实】2DSD 锁定的 657b53b 与 A4 的 91a57fe 权重逐 oid 相同；DFlash-2 草稿 config 里的 target_config_sha256（89650f69…）等于 657b53b 的 config.json，自洽。varloop 草稿对 A4 的身份问题可以关闭，**对 A1 无效**。
3. 【事实】T50 的原始输出已含固定 k1 / k3 / k6 的采样接受率，07 记录只摘了 burst 一行；C1 的首位 p(d) 不需要新的 GPU 时间。
4. 【事实】2DSD 草稿 README 的七任务平均准确率（R=3）：AR 79.2、MTP 79.7、2DSD 78.2；作者归因于不同的 GPU kernel 路径。“保持贪心输出”不能当作逐 token 一致的证据。
5. 【事实】Tandem 记录过长上下文下投机比 plain 慢（260,800 token：22.5 对 36.6 tok/s，另一模型），并因此加入 plain 回退；这是 T21 的 plain 分支值得补上的旁证，不是数字依据。

## 未能核实与原因

- C1 / C1K / C2 的实际接受率：要 4090 上的 dump；本机没有 logits。
- DFlash2 的 draft head 占轮比例、DFlash2 top-16 的耗时：没有测过，待 T53。
- ASTRAL_DRAFT_HEAD_FP4 的原始测量：只有代码注释。
- squid 的 shortlist 语料：仓库没有；命中率我只用 2,560 个目标 token 复算过。
- 候选 2 的 N0 论证没有跑过代码；浮点单调性是纸面推理。
- 2DSD 的 core 专家并集在 A1 / A4 上的大小、early-coda 与废算成本：没有数据。
- 2408.07978 没有读完，只核对了定理式。
- research/20261130/kernels.md 是另一份并行报告，我只见到检索命中的两行，没有读全文；它对 #5020 的判断（DSpark 不复活）与候选 8 的 DSpark 部分不矛盾。
- 本报告没有运行任何 GPU、编译或测试；CPU 上只解析了 JSON、二进制词表与 PDF 文本。
