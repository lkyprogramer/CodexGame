# Qwen4 / RTX 4090：LSA、kvquant、Betelgeuse 的独立探索方案

2026-12-13 · 单卡 24 GiB / Ada sm_89 · 不改生产、不排 GPU、不改已冻结台账

## 1. 决策：取三样小东西，不迁移三套系统

| 来源 | 真正值得借 | 目前不做 | 何时重开 |
|---|---|---|---|
| LSA | 用已有 QSA exact selector 当裁判，试验「有证明才跳过；无证明回整扫」，单独算远证据丢失和付出多少流量。 | 不接 SGLang 插件、不训 D-LSA、不动 Top-512/tail 或共享跨遍状态。 | 对现有密集扫描有独立的净开销上界，且真实离线回放保持精确列表或明确另立近似合同。 |
| SRKRZ23/kvquant | 借「实际 writer/bytes/reader 都生效」的防假阳性，以及 127/128 分组边界导致已提交前缀被未来 token 改写的负控。 | 不接 HF 钩子、不引入 KV4、不重新开 200K 以上。 | 用户另行改变 KV4 政策且有硬容量缺口，并先解决因果与回滚合同。 |
| Betelgeuse | 借分阶段的**实际生效配置与路径回执**，再加少行/多行验证路径的反例。先用已归档日志，不加 runtime. | 不换引擎、不移专家、不做 host-backed NVFP4 或换 DFlash2 草稿。 | 同权重同任务对照中暴露可归因的瓶颈；有 sm_89 运行证据和实际通过质量/事务门。 |

**推荐顺序：**最具体的增量是找到了自家 IQ3_S grouped selftest 的 32/64 slot 覆盖盲区，挂到下一次改 IQ/verify 的常规回归，不单独占卡。现在只做可离线复算的 QSA 回执、布局与事务负控制；只有找得到已存的同版本 index 输入，才做 LSA 影子回放。当前排好的 LQ-R03、HX28、200K 上限、4 GiB 门以及既有 HTTP 路径都不受影响。

## 2. 固定版本，区分部署和探索

- [台账 v3.0.412 / 65956fb](https://github.com/lkyprogramer/CodexGame/commit/65956fb044edb88c81976e4233fa052d3eae9420)，[q4-m0 / 5427a1e](https://github.com/lkyprogramer/inkling-4090-engine/commit/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659)。普通 Qwen4 部署采用 [HX28 / 805bf50](https://github.com/lkyprogramer/CodexGame/blob/560dbf42b8be46124f4965a7d88cef4e09f4aa82/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/hux28_gate/verdict.txt)，冷约 195K 真实输入首个有效输出 16.691→16.332 s，工具续接约 54 ms，162 条请求通过。检验新路径先与同配置比较，不与 CLI cold 或学习参数不同的外部结果混排。
- [以往 200K / 不启用 KV4 的决定](https://github.com/lkyprogramer/CodexGame/blob/65956fb044edb88c81976e4233fa052d3eae9420/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2213-L2221) 冻结，主要资本留给能力和完整会话时延。普通权重 routed experts 已常驻，不因另一台 12GB 机器的外部结果拆掉；Q4 D1/D2 把追踪产生的空隙从真正开销里分开，verify 泛化预取此前无稳健收益。
- LQ-R03 是 32K 配置中的 v2.2 能力对照、无 draft、无 REUSE。T1/2/3 为 40/56/72 visits，固定物理权重对应 **10/14/18 QSA 状态槽**。T1 的四题匹配和 T3 的短输入峰值不能代替正式题集，也不能当填满 32K 或 200K 服务证明。台账摘要写「开始运行」，暂无可由此次研究核实的正式结果。正式判分的安全注意继续沿用，不在 4090 宿主直接执行生成代码。
- 当前研究只处理已授权只读资料与合成 CPU 数据。没有服务真机时间、容量、代码接入或 repo 修改的新结果。

## 3. LSA：能借的是候选资格与可回退的筛选，不是 22.7×

### 3.1 论文、工程、反例

[arXiv §3–4 / 表3](https://arxiv.org/html/2610.42147v2#S4.SS3)、[HF 论文索引](https://huggingface.co/papers/2610.42147)、[官方仓库 f26f9f5](https://github.com/Prefrontal-AI/latent-sparse-attention/tree/f26f9f50b2fdd2548ae65cb53a38baa5a9bcc903)。LSA 将 key 映射到 latent index，保持稠密标准注意力计算不变，改远距离候选集合；近期 key 和 sink 照规则纳入。Flat 扫 centroid，Tree 扫更粗簇后再细选；D-LSA 是蒸馏的投影，不是直接压原 KV；PCA 是无需蒸馏但仍有拟合/映射的对照；N-LSA 在训练起点就用该选择方法，不能替换持有固定权重的 Qwen4。

- 10M 的 GLM-5.3-Flash **22.7× prefill / 4.6× decode** 是单层对原 sparse index；prefill 计的是最后 **32,768 queries**。Qwen3.8-27B 的 **72.4×/42.5×** 对的是**全注意力**。H200/B300 的矩阵、并行和超长区间都和本卡不同。
- 更有决策价值的同口径负例：H200、Qwen3.8、TP8+DCP8、512K，QSA TTFT 1.61× vs Flat LSA 1.03×（都除以同一全注意力基线），所以 Flat 的实际 TTFT 反而约长 **56%**；GLM B300 CP8 512K 的 Flat TTFT/TPOT 加速因子只有 **0.96×/0.97×**。10M GLM H200 CP8 整机 Flat 2.24×/2.10×，不能与单层一起引用。Tree 在 GLM 10M 的 RULER 55.8，对 Flat 66.8；GLM Flat 在 2M–5M 也有落后原基线最多约 8 分的区间。MultiKey 与 CWE 单项要另看，均值不代表远距离信息安全。
- [发布物](https://github.com/Prefrontal-AI/latent-sparse-attention/blob/f26f9f50b2fdd2548ae65cb53a38baa5a9bcc903/README.md#L272-L302) 有 Qwen3.8 与 GLM 的 distilled maps、基线 QSA indexer 及 Native checkpoints，未见 Qwen4 匹配映射。SGLang fork 是独立服务架构，README 要关闭 prefill CUDA Graph，不能把 host 选择无成本挪进现在的 CUDA 路径；[快核分发](https://github.com/Prefrontal-AI/latent-sparse-attention/blob/f26f9f50b2fdd2548ae65cb53a38baa5a9bcc903/src/lsa/core/kernels/dispatch.py#L10-L55) 的 CuTe 设备档也不是 Ada。Flat 只降常数，仍扫所有 centroid，只有固定束宽 Tree 才改变随长度增长的方式；Tree decode 在论文中仍用 Flat。Qwen 的表2候选预算也不同（QSA 2,048，LSA 4,096+4+512=4,612），不能把质量对比写成同预算。作者的大模型多卡/超长数值无 4090 复验。不要下载外部权重或运行 repo 以仅验证它存在。[论文 §5](https://arxiv.org/html/2610.42147v2#S5) 还指出单请求 tree decode 约到 5M 才占优势、prefill 预计超过 10M，存储的 KV 仍随上下文线性。

### 3.2 最小落点：对既有 QSA 的评分和候选层做影子验证

[CPU 数学参照](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/qsa_ref.rs#L4-L20) 固定规则：四 token 的完成块；raw keys 先平均后 RMSNorm，在块首位置旋转；四个 d=128 index query heads，分数是 sum ReLU(dot) / sqrt(128)；选最多 512 块，低 block id 打破相等，最终按 block id 排序；未闭合尾巴 0–3 个 token 原样保留。attn reader 才用实际 post-RoPE K/V 和位置，不是拿 centroid 替代内容。204,800 最后一行有 51,200 完成块，原可见的最多 2,051 token 指已选 key 数，不是减少整个历史的物理分配。

[层调用](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L3844-L3876) 分开为 attn_prep8 → idx_prep → idx_select（打分+topk）→ attn_sparse8。历史上已经做 TOPK3、分段 exact TOPK_SEG、index MMA 和 sparse reader；不能再把 exact 分段合并包装成新做法。唯一候选点是减少 **idx_select** 必须进行的扫描，绝不触碰 QSA KV writer 或后续 sparse8。原始已选位置只可用作标签，**仅有位置列表不能测试候选覆盖率或重算上界**，还需要同查询对应的 prepared q、完成块 key 和合法位置界；若这些三者未存，记 DATA_MISSING，不新增 GPU 日志，不用外部模型冒充。

**A0：证据与上限。** [ncu10 exact-204800 plain CLI](https://github.com/lkyprogramer/CodexGame/blob/964aafb0f32a9f5ea9da8ca7f1a6c42db195cc0a/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/ncu10/kern_top.txt)：score **806.4 ms** + topk3 **580.9 ms** = **1.3873 s / 17.078 s** 设备核累计工作，约 **8.1%**，并非整个 sparse 类约 19%。若两项都理想加速 2×，毛省约 **694 ms**；以 3%×旧设备累计工作作筛选（约 512 ms，非项目 gate），净可留给索引构建、更新、调度、筛选失败和 fallback 的空间仅约 **181 ms**。这不等于墙钟提速；TPOT 需另量，并且候选确切扫描虽少，topk 核不一定同步变快。

**A1：三路离线。** exact 原顺序为 B；centroid 选子集、对入选块重打精确分为 C（明确近似，即使重排也不能证明漏掉的块不在前 K）；保守上界为 D（候选研究）。对每个已经完成且可见的区段，用中心 c 和覆盖半径 R。按原 score 形状的理想上界为：

```text
U(q, cluster) = sum_h max(0, dot(q_h, c) + norm(q_h) * R) / sqrt(128)
```

D 先精确重排候选，只有当**所有**未检查合法簇的保守上界严格低于当前第 K 名**保守下界**时才能跳过。等值、有 NaN/Inf、半径无效、混入未来、配置不匹配或排序语义不同，一律 B。真实 CUDA 的 score 精度/累加路径须审计（prefill MMA vs 小行精确路径）；没有保守舍入证明、或没验证和生产 exact 列表一致，不能叫无损。簇边界必须服从 causal mask，未来 block 从设计上不可读；对同簇只看到合法前缀时，可用仅由已提交块建的保守索引，不能因未提交内容改变线上候选。对局部实验还可做符号上界松紧的负例，比较估算节点读取代价而非仅扫描数。

**独立合成 CPU 自检（本次完成，非引擎测试）。** 512 个 d=16 keys、4 头、K=16，簇大小 8，64 个查询/布局。只取按中心排前两簇再用 exact scores 排序时，聚类排列 **19/64**、打散排列 **64/64** 不等于全扫；Float64 保守半径裁剪（带余量）两组均 **64/64** 一致，聚类排列精扫中位 **24/512**、P95 **48/512**，打散全 **512/512**。这证明回退路径有用，也显示差数据会把收益压为零；没有验证 FP16/FP32 CUDA 的商业级证书，更没有速度数字。

**并列的更保守方案：标量阈值只影响工作量。** [上游 scan_select](https://github.com/Prefrontal-AI/latent-sparse-attention/blob/f26f9f50b2fdd2548ae65cb53a38baa5a9bcc903/src/lsa/core/kernels/scan_select.py#L273-L355) 给出的思路是紧凑收集、容量/不足检查、回退。对于本引擎，仍用原算序算每一个可见块的消息分数，保留全部 `s≥θ` 的 (score,id)，当数量介于 K 和容量之间且无非有限值时 exact 排序，否则整行走原 score+topk3。禁止截断溢出或忽略阈值同分；纯阈值可用历史估计（不共享实际索引/kept），永远不用于决定质量。优点是没训练、没跨 visit 状态；缺点是点积一点没省，而且前代 TOPK3 已经压缩后段 radix。若只把现有 580.9 ms topk 减半，仅省旧总工作 1.70%；按 3% 预筛、score 不变，需要 topk 加额外开销 ≤68.6 ms。因而把它当 A0/A1 的测法，不新立 4090 kernel 任务。子代理独立做了 660 个合成 case（0–51,200 块，离散并列、1 ULP、阈值过高、0–3 tail），把不足/溢出按定义回 exact oracle；最终列表 0 次差异，反转同分优先级 30/60 基础行能抓错，漏尾在 495 个有尾组合都能抓错。这里只证明收集契约和测试能判错，不是 CUDA kernel 测好，也不能拿构造出来的回退比例预测真实运行。

**A2：真实数据才过门。** 条件足够时，从已有 32K/128K/200K fixtures 按 physical layer/visit、query 位置、距 K 边缘 margin、位置距离、tail、语义重复、近远多针分桶；记录 sorted IDs 完全一致、recall@512、漏掉的远证据数、exact scan/fallback ratio、簇/分数 bytes、预处理增量耗时、显存；C 只供估量，不用于主线门，低于 exact 的行不能并到平均掩盖。D 任何 ID/order 差异 NO_GO。没有可救的公开/合成外推时不排 GPU。

**状态边界。** 标量/聚类元数据若以后实施，只能挂在具体 `(model+overlay, physical layer, visit, qsa_state_slot, epoch, committed_len, index_version)`，且跟随同一个版本进行 append, checkpoint/rewind 和 draft accepted commit。共享代码、布局常量和策略没问题，共享跨 visit 质心/块分数/索引有风险：循环输入变化，GDN/QSA 各自拥有状态。跨请求命中也不能以相同位置替代 prefix hash。单层原型先关闭复用和循环，重放、不同批切分、分支重写、拒绝 draft 的测试通过后才可谈服务。[HF 上的第三方 Inkling D-LSA](https://huggingface.co/injaneity/Inkling-2-Mini-D-LSA) 有 [物理层与逻辑 visit 分离的实现](https://github.com/injaneity/inkling-dlsa/blob/63e0500ad23c87519a5313018cad9a1940c4b0ad/inkling_dlsa/patch.py#L168-L243)，可作为设计先例；不能沿用其仅按长度/增量判断命中、跨请求手动清理等边界。它也不是本文所评估的 Qwen4 模型、分数或性能基线。

## 4. kvquant：先否决表示破坏事务，再谈容量

### 4.1 项目实质与证据

固定 [SRKRZ23/kvquant@26c5234](https://github.com/SRKRZ23/kvquant/tree/26c52344f05879d42dd60d18cc0545eec0afaf07)，PyPI 名 `kvquant-hf`，不是 Berkeley 的同名论文。该仓库自带三类路径：

1. fake quant 只测数值：量化又解量化，不变更存储；`doesitbite` 防止设备缓存 accessor 改不到真实 tensor 的假通过。
2. offline int8 与 HF `live4`：真正保存 packed nibbles 和元数据，普通 getter 可将历史解包；K 沿时间每 128 行、每通道一对 fp16 min/scale，未满组 K 保留原精度；V 每行每头一对 min/scale，立刻量化。代码区分初次填充和续写，[crop/reorder 路径](https://github.com/SRKRZ23/kvquant/blob/26c52344f05879d42dd60d18cc0545eec0afaf07/kvquant/live4.py#L191-L241) 有整次重建，不是原阵地上安全的 truncate。
3. [fused4 实验核](https://github.com/SRKRZ23/kvquant/blob/26c52344f05879d42dd60d18cc0545eec0afaf07/kvquant/fused4.py#L224-L306) 针对 dense 旧历史+小残余，单 batch、单 token、无 padding 的选择和全局 active 状态。393 vs 1,470 μs 是 32K 每层对普通 PyTorch BF16 SDPA 的对照，短区间反过来更慢，也不是和 tuned serving 稀疏 reader 的比较。不能把 fused4 当生产 vLLM 或 Astral sparse8 的替代。

[作者主表与脚本](https://github.com/SRKRZ23/kvquant/blob/26c52344f05879d42dd60d18cc0545eec0afaf07/bench/mi300x-2026-11/README.md#L25-L34) MI300X、Qwen2.5-7B、三题集各 100、输入 cap 3,500，F1 0.488/0.405/0.406→0.499/0.418/0.408（BF16→INT4）。提示自注意力仍全精度；[循环脚本](https://github.com/SRKRZ23/kvquant/blob/26c52344f05879d42dd60d18cc0545eec0afaf07/bench/mi300x-2026-11/kvq_long.py#L14-L29) 首预测来自 prompt 前向，不能把 QA 得分当所有长历史都量化后的质量。83→312 并发长会话是容量算术，非端到端吞吐，更不是单会话或 4090 的 TTFT。需另外观察 exact/post-RoPE、任务失败、边界回放。作者记录 vLLM FP8 某默认设置掉分，可通过改变路径恢复，恰好说明实际走哪条路径比格式名更重要，不能否定你现有 FP8。

### 4.2 你这里的理论上限及致命反例

[实际字节函数](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/memory.rs#L287-L302)：每行每个 KV head 的 E4M3 K 和 V 各 256 B + f32 scale 4 B，合 **520 B**，2 KV heads × 10 QSA 槽。假设移植 G128 INT4，整组平均每 head-row **268 B**（K+V 256 B 数据 + K 通道双 FP16 8 B + V 4 B）。理论账如下：

| 配置（填满、整组、理想分配） | 当前 FP8 的 QSA K/V | 假想 INT4 的 K/V | 差额 |
|---|---:|---:|---:|
| 普通 204,800，10 槽 | 2,031.25 MiB | 1,046.875 MiB | 984.375 MiB |
| 循环 32,768，10/14/18 槽 | 325/455/585 MiB | 167.5/234.5/301.5 MiB | 157.5/220.5/283.5 MiB |

这是**只对这组 tensor 的 1.94×**，不含残余、额外副本/index、attention scratch、packing 带宽、对齐、draft 和 host pinned；10 槽的 FP32 bkeys 单项在 200K 就约 250 MiB，储存格式变化也不会自动缩小它。不得用这个数来保证更长上下文或 4 GiB / peak 门。[历史 8192 tmax 带草稿](https://github.com/lkyprogramer/CodexGame/blob/65956fb044edb88c81976e4233fa052d3eae9420/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2240-L2248) 结束时余 2,914.5 MiB，即使不切实际地整张加回 984.375 MiB，也只约 3,899 MiB，仍达不到 4,096 MiB。这是旧实验的反事实，不是 HX28 新测。

[StateTxn & Checkpoint](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L29-L40) 假定未来写不修改已提交 K/V 行；回滚已提交边界外的行等下次覆写即可；[Checkpoint](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L1204-L1217) 只保存未闭合 index block 的 raw tail 等，不复制整段 KV。G128 在第 128 行封组会重编码前 127 行。若该行来自被拒的 verify，或更早 query 在同 launch 中被迫看到这行决定的 scale，撤掉逻辑边界不能恢复 prefix bytes。[对齐真实 anchor 规则](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L2531-L2567)：126 行已提交，verify 第 127 行是 anchor、第 128 行是 draft，commit(0) 留第 127 行、拒第 128 行；若已提交 127 行，则测整步 rollback，而非误把 anchor 当作拒绝行。这比选哪个量化器优先。仅改成 commit 后封组也不够：同发行版后续 rewind 到封组内、verify 多行消费、按真正接受长度封组、旧 checkpoint 重入都要有版本或原精度恢复，8192 对齐不等于真实 commit 和 rewind 都对齐。

**本次 CPU 反例：**一通道合成 127 个处于 [0,1] 的前缀值；按相同 min/scale 方程把第 128 个 token 从 1 改为 100，重编码后 119/127 前缀值发生变化，最大绝对差为 1。这不是 HF 或 CUDA 实测，也不代表普遍误差，只足以否定「逻辑截断会恢复原字节」。

**带宽不等于存储节省。** 在 QSA 已选 512 个完整块（m=2048 token），设 g 为不同 G128 量化组数（每 32 个 QSA 块一个组）。单 head 逻辑 payload 最简单模型：INT4 = 260m+1024g 对 FP8 = 520m，假设同一 query 每组参数只读一次，不含尾部、cache 与 CTA 重复。g=16（集中）到 512（极散）对应的 map payload 降幅竟从 **48.5% 到 0.77%**。因此先计算存档 kept 的 g 与分 split 重复访问（`q4_kept.py` 的 set 适合组数但会丢顺序，分 split 另需校验原有序 IDs），无实证不估带宽。[D1 200K spec 追踪前50名](https://github.com/lkyprogramer/CodexGame/blob/65956fb044edb88c81976e4233fa052d3eae9420/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/d1_probe/dec_doc_204800.txt) 里的 0.99 ms/轮「注意力+indexer」由 index score/topk 和草稿 attention 构成，trunk sparse reader 未单列；不能按压缩率打折，也不能把缺项当成 0。

### 4.3 K0 不改变任何运行中布局

先设计 CPU fixture 校验现有 `writer → physical byte ledger → sparse reader → rollback/rewind` 的闭环。记录 format 编号、有效 rows、per-head stride、codes/scales 的 SHA、payload bytes/alloc high-water、后端实际 kernel 路径及 hash。用可预测哨兵行固定产生不同 FP8 code；正常未量化对照、配置声明 FP8 却仍读 BF16 的故障臂、scale=错、bit 翻转、错 head/slot、错误重放都必须被抓到。强制破坏的对照用局部合成差异，不是在生产模型上开 INT2。现有证据齐全就只归档清单，不重复插桩。Stage 执行额外计划只针对新 code-path 合同，而非修改 QSA layout。

未来若另行允许 KV4：先比较不可变 per-row packing（易回滚，质量另测）对版本化分组封箱（多数情况复杂，必须 COW 隐藏组提交和任意边界版本读取，尾组/内存同时核算）；不能直接搬 HF dynamic cache。测试 0/1/3/4/127/128/129/8191/8192/8193 位置，逐 token vs 多行 split、0/部分/全部接受、stop 拦截、checkpoint/in-place rewind/分支重写、重复失败的恢复、QSA block/tail 质量，DFlash2 仅普通分支。码本/scale 必须和逻辑行、format id 一起版本化，依赖同一状态 epoch；暂不改 checkpoint schema。


## 5. Betelgeuse：学分阶段验收和失败切点，不学它的默认值

固定 [v0.10.0 / c4a4d2f](https://github.com/Betelgeuse-AI/Betelgeuse/releases/tag/v0.10.0) 与当前 [957ba270](https://github.com/Betelgeuse-AI/Betelgeuse/commit/957ba270805487823396c59ea4e09339bb4680b5)，[两者差异](https://github.com/Betelgeuse-AI/Betelgeuse/compare/c4a4d2fb0e77171046e83e90717ae90d179ae30a...957ba270805487823396c59ea4e09339bb4680b5) 的相关推理路径未变。项目是 llama.cpp/ggml 派生，目标是 RTX 3060 12GB + 16 GB DDR4 + NVMe；不是同权重、同后端的 4090 性能基准。Release 的 Linux SM89 只是 compile-only，没发布对应二进制或证明 4090 跑过目标测试。

### 5.1 把 195.3、512K 和小显存收益拆开

| 外部观察 | 原始口径 | 结论 |
|---|---|---|
| 195.3 tok/s | [Q3.21 原始 GSQ 报告](https://github.com/Betelgeuse-AI/Betelgeuse/blob/957ba270805487823396c59ea4e09339bb4680b5/research/qwen4/q3.21-gsq-optimisation.md#L49-L71)：code128，批量 DFlash2，重复 195.33/181.51/190.03，参照旧核 189.82；作者判在波动内。该快路径的 GSQ 测试借了 UD 的 PLE，定位吞吐。 | [Benchmarks 当前组](https://github.com/Betelgeuse-AI/Betelgeuse/blob/957ba270805487823396c59ea4e09339bb4680b5/docs/benchmarks.md#L3-L21) 的 ordinary GSQ 69.1 也有提示长度限制。历史 UD 一组的 63.34/104.70/151.48 不同，模型卡/发布摘要把 195.3 也放在 UD 口径中，复核应以能分清量化/PLE/命令的原始回执为准，**不做 195.3 对 63.3 的可推广倍数**。批量 verifier 还非逐位。 |
| 512K/1M | 512K 为已分配容量，128.9 tok/s 是 **8K 实填**的干净运行；发布说明 UD 的实填生成验证到 **64K**，不能替 GSQ 背书。 | 不是填到 512K 的持续服务或相同质量；对本项目 200K 上限无扩容请求。 |
| warm prefill 713→1602–2033 tok/s | [Q3.25](https://github.com/Betelgeuse-AI/Betelgeuse/blob/957ba270805487823396c59ea4e09339bb4680b5/research/qwen4/q3.25-gsq-basin-prefill.md#L9-L34)：8K 本来低于 phase streaming 的 32K 门；新 profile 改到 4096 并调大 ubatch。进出约 0.2–0.4 s 不在 prompt_ms 中，4096 档只有约 93 MiB 余量。 | 能借的是测阶段切换成本和阈值误路由，不是把 4096 搬入我们已部署的 tmax，也不是 2–3× 端到端。 |

[相位调度源码](https://github.com/Betelgeuse-AI/Betelgeuse/blob/957ba270805487823396c59ea4e09339bb4680b5/src/llama-context.cpp#L5149-L5155) 的目标是低显存时切换暂存，释放/恢复 decode 专家池并探测 CUDA Graph，兼顾组织带宽。Astral 路由专家常驻、普通路径的 checkpoint 已按场景验证；照搬暂存只会加搬运、图重建和碎片风险。现有 layout/运行设置足够时，拒绝新 residency 系统。

### 5.2 三个可以借进现有方法的设计

1. **配置合约与真实路径回执。** 借 [release 的 typed flags 优先级与生效摘要](https://github.com/Betelgeuse-AI/Betelgeuse/releases/tag/v0.10.0) 的透明度，而不是改现有 CLI。先写离线 deflint：读取现有台账与日志，逐行确认 launch 的 t、b、实际 prefill 路径、graph 复用、draft/verify mode、PLE 来源、dtype、fallback 原因同时可追溯，区别 requested config 和 effective config。没记录就写 UNKNOWN，不用外部 preset 补。任何阶段改变都计到端到端：cold/已预热/命中同会话分开，配置分配/实际填充 token 分开，图 capture 与稳定图分开，读实际时间输出，不能只报 prompt_ms。
2. **少行的正确性负控。** [Q3.23](https://github.com/Betelgeuse-AI/Betelgeuse/blob/957ba270805487823396c59ea4e09339bb4680b5/research/qwen4/q3.23-gsq-correctness-single-row.md#L46-L94) 有 CPU 对照：他们的 IQ3_S UP few-row kernel 在 2–6 列错，gate 正常；扩大专家 cache 2800→4096 MiB 收益不到 1%。这**不是 Astral 已发现 bug**，不要抄其禁用阈值。将来如果触碰 [Astral 的 1 / 2..8 / >8 路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L3895-L3954)，复用 selftest 按 **1/2/3/4/5/6/7/8/9 rows** 分别对 gate、up、down 和 combine 作对照，给相同专家重复、多格式、并列、非整块、verify 0/部分/全接受、停止边界分别喂确定性 fixtures。要求生产合同逐位的路径逐位，其他已有路径按自己原门；检查实际走了待测 kernel。没有代码变更则不上 GPU 重测。

   **具体挂靠项（本次新增）：** [q4_iq_cases](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/testing/src/selftest.rs#L2942-L2995) 虽有六种 IQ 格式、两种矩阵形状和逐位对照，但固定 6 slots、同专家最多 3；[64-slot 专门测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/testing/src/selftest.rs#L854-L886) 测的是 NVFP4。实际 [IQ grouped kernel](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/kernels-src/cu/gemv.cu#L427-L447) 双 32 位 ballot 拼 mask，四槽一轮。测试 T=4/5/8×top8=32/40/64 slots，同专家分别重复 4/5/8，包含第 31/32 与 63 位；每 token 内 top8 ID 保持互异。先 IQ3_S gate/up 和 down 分别对独立逐槽 `launch_ids` 逐位，同时查非零输出与实际 grouped symbol；测试默认 fallback 会让比较假通过，必须显式打开 grouped。T=9 只查选路及该路径既有容差，不要求不同量化算术逐位。
3. **按本机边际成本选验证宽度，先做反证。** [Betelgeuse server-context.cpp](https://github.com/Betelgeuse-AI/Betelgeuse/blob/957ba270805487823396c59ea4e09339bb4680b5/tools/server/server-context.cpp#L1757-L1858) 对特定 DFlash2 batched 路径，基于前缀生存概率，比较期望提交量 `1 + Σ P(前 i 个均接受)` 和余下验证成本／切换费；草稿前后回退分开。内建成本源自 3060，数字、观察过滤和 batch verifier 的语义不能搬。[现有 Astral 草稿](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/draft.rs#L452-L471) 已有 chance 连乘截断；[HX23 台账](https://github.com/lkyprogramer/CodexGame/blob/65956fb044edb88c81976e4233fa052d3eae9420/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2650-L2660) 已保留 floor=0.35、较高阈值更慢。[既有 YPF-02 复核](https://github.com/lkyprogramer/CodexGame/blob/65956fb044edb88c81976e4233fa052d3eae9420/docs/inkling-4090-lab-v3.0/research/20261209/ypf-plan-review.md#L32) 已降为 CPU 上限，现有近线性估只剩约 ≤2–3%。不另立调度器；只有实际证据显示宽度成本非线性、切宽花费可识别，才归回 YPF-02，不重扫 floor。正常用户采样由目标模型与事务语义决定，未校准 selector 的 chance 不能等同接受概率。

**离线 B0 回放合同。** 普通分支可用才做；LQ-R03 循环阶段不做 draft。已有日志需含 round 并发/宽度、候选分数或前缀、真实最终提交 token 数、目标实际接受前缀、该轮 GPU/墙钟 cost 分界、stop/剩余 token、额外回退成本。只从相同当时可观测的信息拟合，不使用未来接受结果去调当前宽度；任意缺失标 INSUFFICIENT，不拿均值 1.35/2.26 填各轮。当前可见 D1 sum 仅 12 个聚合行，不能做此回放。只有原宽度以内的**同轮前缀**能用于带偏差边界的反事实，不能预测提早拒绝之后生成什么、活跃模型轨迹怎么走，也不能从固定原宽度日志反推没有测过的成本曲线。先分短代码、长文档、中文/结构化、think 与 greedy，省时估计小于测量噪声或无出错/停机对照就到此。只有未来实际需要并获准，拿 **固定目标、权重、草稿、输入/seed 与服务路径**，对现状、最小候选（不训练也不换 draft）跑配对，以每提交 token 的 ms 和真实用户等待为主要指标，不以接受率单独判定。理论收益至少抵消换宽成本并给 ≥3% 非强制空间才值得试。

**草稿结论不变。** [Sagittarius-A 发布物](https://github.com/Betelgeuse-AI/Betelgeuse/blob/c4a4d2fb0e77171046e83e90717ae90d179ae30a/tools/ux/betelgeuse.py#L57-L60) 是单 MXFP4 GGUF；[当前 loader](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/draft.rs#L133-L180) 只接严格 BF16 safetensors+config，自行做 Q8_0，不能直接用。格式已否决；tap 的确切语义尚未证实。转换也不保留其 MXFP4 占用。在现有主线不添加 loader、重打包、改 taps 或第二个草稿。

## 6. 怎样并行做而不打断当前工作

### 6.1 复用现有层，不另起引擎

```text
所有现有产物（只读；已固定模型、build、模板/输入、事务/阶段）
    ├─ A: QSA exact scores/kept → 离线候选、上界、distance 分桶
    ├─ K: state_ledger + 合成 writer/reader → dtype/有效字节/回滚证据
    └─ B: 现有 HX/D1/公开回执 → 有效路径、验证宽度与计时清单
                         ↓
       独立 decision：KEEP_OFFLINE / DATA_MISSING / NO_GO / ELIGIBLE
```

- A 不改变 K/V 和 QSA 预算。K 不改选块标准。B 不叠加 A 或 K。不能先往系统里塞两三个共变参数再用端到端一个数字解释。
- 复用 [Session::state_ledger](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L2428-L2458) 的真实分配项；缺的是 reader 选中和实际访问证据，不重写账本。既有 kept 工具为无 draft、逐 visit 的诊断，不能在生产进程开；[配置限制](https://github.com/lkyprogramer/inkling-4090-engine/blob/5427a1e3996f4f7d27fae85c4d2c08e5e7a9a659/crates/model/src/qwen4/session.rs#L3572-L3639) 必须核对，并禁止推广其计时。
- 共享 trace 一律用 fixture digest 和匿名 ID，不写用户提示、权重本体或认证信息。证据身份含 build、plan、quant、context 实际 token（不是宣传规格）、batch、阶段、sample seed/停止方式、GPU/host、配置散列。每项写计时位置和单位，原始与导出 SHA 分开。
- 交付建议：A `qsa_oracle_cases.jsonl + by_distance.csv + cost_ceiling.md`；K `kv_byte_ledger.csv + txn_negative_controls.jsonl`；B `phase_route_receipts.jsonl + width_identifiability.md`；各加 `manifest.json + decision.md`。没有已有数据的项仅交问题和所需字段，不触发现有调度。

### 6.2 门槛、资源和回滚

| 阶段 | 可用资源 | 继续门 | 停止/回滚 |
|---|---|---|---|
| 0. 审计原始资料、计算与 CPU 合成反例 | 不超过 1 CPU 工作日；三项可分开；GPU/Colab 0 | 可复算、通过预设负控、真实与合成证据分栏。 | 找不到数据即记录缺口，不补抓真机。 |
| 1. 利用已保存结果的影子回放 | 无生产改动，最多再 1 CPU 工作日 | A 全部 exact IDs/tail 与断言成立或单独近似得分；K 不违反因果与回滚不变量；B 各宽度成本能被数据识别。 | 任一硬门未过，不用均值掩盖；不复开旧受限项目。 |
| 2. 独立候选探针（现在不启动） | 未来人工批准、只在现队列空档；每次只动一个变量 | 锁定最近稳定部署，独立追踪与无追踪配对；有意义的净 TTFT/TPOT/完成耗时空间，例如 3% 只是提案筛选，不替代既有 gate。 | 同一份代码不能同时测换量化、换索引和换 draft；所有失败保持原路径，不动部署开关。 |
| 3. 既有整套验证（只在阶段 2 成立） | 另行冻结预算和输入 | exact/近似两条门分开；32K/128K/真实204,800 CLI 对照，HTTP cold/rewrite/tool append/stop-replay、有效正文和可执行工具参数；普通 200K draft 余量 ≥4,096 MiB与每轮/每输出 token 均报告；循环 T1/T2/T3 不连 draft 或默认开 checkpoint。 | 任何输出、状态、stop 语义、显存或 P95 退化触发停止对应分支，不放宽已冻结条件，回退到当前 HX28。 |

**最终建议：**不为近似索引牺牲可靠的远检索；不为了表面 4-bit 破坏“已提交不可改”；不为另一张卡的短编码峰值引入 pager。首个值得交付的是一组能抓出**选错、没生效、回滚污染、阶段串口径**的可复算报告，而不是新 CUDA 代码。

## 7. 本次核验范围

三名 **GPT‑6.3 Astra / Max** 子代理分别研究论文及参考实现、SRKRZ23/kvquant、Betelgeuse。主会话固定项目 SHA，交叉核对关键代码、源数字，并执行两组轻量合成数学反例；没有下载模型、运行外部仓库代码，亦未修改项目、部署或驱动。
