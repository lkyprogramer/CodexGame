# Qwen4 循环推理引擎：15 篇 arXiv 论文的工程取舍与验证路线

**日期：2026-12-11｜对象：自研 Astral fork、q4-m0、单张 RTX 4090 24 GB（SM89）**  
**用途：供项目负责人决策，也可直接拆给开发 Agent。本文提出验证任务，未提交代码、修改台账、切换默认值或运行 GPU 实验。**

## 1. 先给结论

**我会先派两件事：HTTP 真实工具续接对照，以及 Looped‑Qwen4 的 CPU 状态契约。** 前者验证服务能否正确复用已有工作，不需要先换 KV 布局；后者用一套夹具检查三类论文最关键的共同问题：输出提前、循环少算、历史复用，分别会不会把错误状态交给下一 token。两件事可以并行，均不替换当前 200K 验收流程。

| 优先级 | 借什么 | 最小交付 | 何时不再投入 |
|---|---|---|---|
| P0 并行 | Sessions 的会话改写分类；DMO/Frozen‑KV 的状态分离与负例 | HTTP 时间线脚本；CPU 事务式参考状态与回归用例 | HTTP 没有 cold 等价或可靠 fallback 时不推缓存；CPU 不可证实时不上 GPU |
| P1 条件性 | FreeLong 的距离控制；OPQSpec 的等字节草稿比较；LOON/Sieve 的成本统计 | 复用旧 trace 或小量离线分析，明确哪段值得省 | 工作不在关键路径、分布没覆盖或等预算无净收益时停 |
| P2 等闸门 | LoopExit 深度裁剪、StateTier 快照压缩、Block draft/跨轮并行 | 仅在对应质量、空间、状态闸门通过后立独立实验 | 不先做训练、换精度、CPU/SSD 分层或大改 CUDA |
| 仅借验收 | RLD、Altum、SpecRouter、HeadStart、TRACE | 看翻错/截断、动作反事实、重叠抵消、schema 变动 | 不重新打开旧 Inkling 队列，不把外部系统速度当门槛 |

### 研究范围与证据

以日报的实际送达记录去重，覆盖北京时间 12 月 1–11 日的 **15 篇入选论文**；不把初筛或复核落选算成推送。下面逐篇给实验边界。用户单独发送的 Hopper KV4 和复核落选研究另列，不混入分母。结论由四路 Astra Max 并行核对（台账/源码、循环机制、KV/HTTP、草稿），统一复核后汇总。标记为**已测**的数字来自论文或项目历史，**建议**是未来实验合同，二者不可互换。

| 北京时间送达 | 论文 |
|---|---|
| 12-01 | RLD、TRACE |
| 12-02 | LoopAhead、Altum |
| 12-03 | FreeLong、SpecRouter |
| 12-04 | HeadStart、LOON |
| 12-07 | StateTier |
| 12-09 | Sieve、From Requests to Sessions、Frozen‑KV |
| 12-10 | Direct Mixture Optimization（DMO） |
| 12-11 | LoopExit、OPQSpec |

## 2. 先锁住项目今天能证明什么

| 状态 | 可用证据 | 本报告的用法 |
|---|---|---|
| 200K 正式基线 | [P12 原始验收](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p12_gate/verdict.txt)：h18br，源 `9fac61034502b8980e35a180d955498275830224`，binary 指纹 `ec58a4c8b404ba59`。真 204,800 输入、普通 CLI 预填充 17.576 → 17.486 秒；32K 与 128K 无回退；9/9 prefill hash 对齐，64 个输出 token 对齐。 | **17.486 s 是 CLI prefill**，不是 HTTP TTFT；后续 A/B 固定同一 build、模型与配置。 |
| 代码 HEAD | [q4-m0 开发提交](https://github.com/lkyprogramer/inkling-4090-engine/commit/77f672be26637a6e37871f333994e74edc84173f) 与 [实验台账 v3.0.333](https://github.com/lkyprogramer/CodexGame/commit/5a3fb9fb063320f607a755e2243fa18117e2bd55)。 | 新开关/烟测不能冒充生产基线。复现实验分别记录 source SHA、ledger SHA、binary/weights/config 指纹。 |
| DFlash2 | P12 10/10 对齐各自 plain；200K 固定轮数 11.504 → 11.680 ms/轮（慢约 1.5%）；两轮整段 prefill+decode 合计 39.474 → 39.362 s。末余量 4,158.5 MiB，只比 4,096 MiB 门槛多 62.5 MiB。 | 整段改善不代表草稿变快。草稿工具先说明可节省的是 I/O、计算、回合还是显存；保留现有默认。 |
| 长会话服务 | P12 HTTP 检索 28/28 是单请求；[G10](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p12_gate/STATUS#L52-L55) CLI rewind 同轨复现可逐位，但两个 case 相对 fresh cold 仅 43/200、166/200 token 一致。 | “重复自己的轨迹一致”与“和冷算一致”是两项门。先验证 HTTP 工具语义与 fallback，不能上来就压缩快照。 |
| Loop v2.2 | 台账 [LQ‑V22a 记录](https://github.com/lkyprogramer/CodexGame/commit/e8edd2ac20f15f2efc9e0b1a73f2060d146fc083)：短功能/正确性 24/24，T=1 逐位；旧 `qwen4-prof` 128 行路径 T=3/32K 在 24,020 MiB 附近 OOM，整槽 FAIL。16K 同一记录 T=3 预填充 30.313 s、decode 15.81 ms/token，对照 16.684 s、9.62 ms/token。 | 不把旧 128 行 OOM外推为 h18br 容量，也不把短用例当作 200K 可用。Loop 独立探索，保留固定深度质量门。 |
| 已止损 | [QSA/KV 评审](https://github.com/lkyprogramer/CodexGame/blob/a2b7e9758ac75ae1cbe2911f664b2289ee23e100/docs/inkling-4090-lab-v3.0/research/20261211/qsa-kv-plan-review.md) 未支持低精度 QK/PV 路径；KV4 暂缓。台账 200K `IQ_T256` 两轮分别慢约 5.3%/5.0%，NO_GO。 | 跟论文的热点优化不能跳过实际 trace；这里不复活 KV4、`IQ_T256`、T34、T58，也不把 200K 变成 256K 容量项目。 |

由 P12 两次 h18ad（h18br 的带草稿配置）200K/256 输出推算：82 轮 ×（11.494 + 10.965）ms ≈ 1.842 s，仅占 39.362 s 冷 CLI 总时长的 **4.68%**。只把 decode 缩短 10%，该组整段最多省约 **0.47%**；这不是 HTTP、热续接或长输出场景的上界。它说明草稿研究不该挤 200K 冷首字主线。

## 3. 统一架构：先划清三种生命周期，再谈复用

这部分是建议中的**参考契约**，不要求重构运行时。所有 A/B 都先能解释“哪个状态为哪个 token、哪个逻辑层/循环 visit 所有”。

1. **已提交历史（每个逻辑 visit）**：QSA 的 K/V、选块索引和位置；GDN 的递归矩阵及卷积状态；PLE 的已提交前缀/邻接输入或实际实现需要的可重建元数据。物理权重共享不授权历史互读。键至少表达序列/请求、visit、逻辑层、绝对位置、模型/布局指纹和 epoch；QSA 的物理地址和量化布局不是语义身份。
2. **可撤销的工作状态**：当前 token 的各深度激活、草稿 suffix、DFlash verify tape、异步待补行、RNG 状态。为 speculative trial 设事务，提交只保留接受的前缀以及按现有规则写入的校正 token，拒绝后缀从所有状态视图消失。取消、回卷、epoch 变更时不允许迟到任务继续写旧历史。RNG 是锁定的逻辑随机流，不依赖内核执行次序。
3. **版本化快照与策略**：静置 RAM 快照只抓一致的已提交边界，记录 renderer/tokenizer、模型/草稿、上下文参数、visit/深度策略、布局/量化版本、前缀 token 指纹与校验值。不要将占用中的 scratch、半完成 GDN tape 或浅状态冒充精确快照；不兼容或缺数据要冷算并报告原因。

三种“早退出”必须分开记账：

| 策略 | 何时发出 token | 深轮状态做什么 | 需要什么证据 |
|---|---|---|---|
| 同步固定策略（oracle） | 参考退出深度的 token 已选，但等必须状态完成再返回 | 全部补齐 | 与应用参考实现对齐 |
| DMO 式异步 exact | 同一个退出策略和 RNG；可提前发出 | 深轮仍补齐；下一 token 使用对应 visit 之前必须等齐 | 对同步 oracle 逐步状态及输出严格一致；必须计首次/尾部/取消。**不是对任意全深度采样都一致** |
| Frozen/LoopExit 式近似 | 可固定早退/尾窗 | 冻结或代用部分深轮历史，节省计算且改变可见状态 | 单元用例允许暴露差异；必须走独立质量闸门，不可宣称 exact |

**跨论文会冲突的地方**：TRACE 的动态 schema 会打断 Sessions 想保留的前缀；Sieve 在读侧省转换，不替代 StateTier 压缩静置快照；LoopExit 的训练匹配和 Frozen-KV 的多跳反例要求分离普通短检索与跨深度推理；DMO/HeadStart 的早发收益可能被单卡尾部计算吞掉；LOON 的投影合批不代表不同 visit 的 QSA 也能合并。草稿线按**距离、量化精度、调度/重叠**分别测，避免一个改动掩盖另一个。

## 4. 逐篇对比：哪些实证能改变本项目的决策

### 4.1 循环深度、调度与正确性

| 论文 | 最有说服力的对照、证据边界 | 4090 项目取舍 |
|---|---|---|
| [LoopExit](https://arxiv.org/pdf/2612.17080v1#page=11) | 128K 小稠密 BF16 单卡 TTFT 1.95–1.98×；51B/69B 的约 1.9× 用 TP4。144M/32K 同骨干仅共享 KV（没有少算 prefill）只有 0.98–1.01×；仅尾滑窗也快约 1.99×，但 PPL 增 1.32%。KDA 还保存和衔接矩阵/卷积状态；旧权重改造要继续预训练，训练预算对齐仍有差距。 | **条件性**。真正要比全深度、仅共享、共享+尾窗、纯尾窗诊断。先短样本看首 token、选块、GDN/PLE 边界；零训练失败就否决，不为追 TTFT 跨越固定深度质量门。 |
| [DMO](https://arxiv.org/html/2612.14712v1#S6) | 135M/8 轮、A100/BF16、batch 1、64-token 前缀；两组发射间隔 6.20→4.60 和 6.64→5.53 ms，不计首字及尾部补算；两路仍跑满轮次。浅 KV 是独立近似；GRT 512-token 的 MAUVE 0.261→0.866 是训练后分布相似度，不是 greedy 等价或任务准确率。 | **采用时序契约，不采用模型目标或速度预测**。两个 token 三个 visit，锁定 exit/RNG，证明异步全补与同步全补等价；数组替换仅做差异诊断。 |
| [Frozen-KV Bottlenecks](https://arxiv.org/html/2612.12433v1#S5.SS2) | 合成小模型，32 个种子取最佳；3 轮逐轮更新可解 7 跳，冻结初态超 3 跳接近随机。不是 Qwen4，也没证明某种中点快照必败。 | **现在加负例**。同深度做 1/3/5/7 跳、乱序干扰和反事实答案；比较更新、首轮冻结、中点冻结。单跳/RULER 通过不能替代。 |
| [RLD](https://arxiv.org/html/2611.37814v1#S4) | Ouro-1.4B 深 32 的消融，幅度约 40.4%、方向约 0.5%、合用 73.0%；是**训练后组件**。深 16 TTFT 309.9 vs 297.8 ms（SFT）；MMLU T4 65.7 反低于原 68.3，T16 才稳定。 | **只借诊断**。独立评估相对残差范数和相邻步余弦在 margin 之外能否预测对转错；固定轨迹剥离采样，再跑独立生成查任务结局；无增量不训练、不削截。 |
| [Altum](https://arxiv.org/html/2611.38273v1#S3.SS4) | Ouro-1.4B，2,048 输出预算，T8 数学均分原版 48.5%、联合 57.5%；仅调增益/读出与等频随机都不如联合，过深仍衰退。为特定英文犹豫词调输出投影，不能外推中文或工具任务。 | **只借评价方法**。同时报告总准确率、完成条件准确率、截断、重复工具调用、time-to-correct，分列“修好/弄坏”；少说几个词或更早截停不算成功。 |
| [LOON](https://arxiv.org/html/2612.05572v1#S5.SS11) | 手机 Hexagon、固定 8 行和 2K 历史，活跃轮 1→4，原投影约 40.8 ms 基本不变，注意力 34.9→133.0 ms；优化后注意力约 13.6→35.9 ms，仍受独立历史影响。 | **借分母，不搬 NPU**。trace 同时记 ready rows、活跃 visit、每 visit 独立历史、各池读写字节和丢弃后缀；同权重同布局才可研究投影合批，QSA 仍按 visit。 |
| [LoopAhead](https://arxiv.org/html/2611.40037v1#S5.SS5) | 单 3090/BF16、总长 ≤2K，相对同调度 LoopSpec 贪心 1.12–1.43×、随机 1.06–1.37×。配对消融单开历史/浅轮候选或单开块推进基本不快，浅轮候选+成块推进才有收益；另有跨实现形状舍入改变输出。 | **先算能否少轮**。复用记录对照按 token 和按块推进，扣额外 head/coda/KV 与作废状态；候选吻合不是缓存身份吻合。没有可靠浅轮头或净减少关键路径就停止。 |

### 4.2 会话、QSA 与快照

| 论文 | 最有说服力的对照、证据边界 | 4090 项目取舍 |
|---|---|---|
| [From Requests to Sessions](https://arxiv.org/html/2612.11778v1#S6.SS2) | 12,002 会话/1,186,582 请求；改写占相邻转移 4.00%，无限留存假设下贡献额外 prefill tokens 的 62.5%；system 重写是 0.74% 转移/26.9% 新 prefill。作者还研究留存 TTL，但用户单卡无同分布证据。 | **最高优先**。测真实工具追加、旧消息/system/schema 改写和 fallback；控制同一最终渲染 token 序列才比 warm/cold。不能套 62.5% 或 TTL。 |
| [TRACE](https://arxiv.org/html/2611.34954v1#S5.SS3) | Qwen2.5-7B/BFCL 基础/长组保留前缀 17%/25%，任务成功相对掉 4.7/3.2 个百分点；超过 30K 的 19 个长组样本未生成。选择器 p50 166 ms、CPU BM25 1.2 ms，效果不同；严风险配置全回退。不是在线删除 KV。 | **先量日志**。同模型比较稳定全 schema、跨轮固定子集、动态筛选、等量随机；计算因 token LCP 变短而新增的 prefill。没有会话级净收益，不做动态路由。 |
| [StateTier](https://arxiv.org/html/2612.07603v1#A3) | 运行 GDN 保持 FP32，静置 SSM 按 value channel 压 INT8；短共享前缀 MATH-500 INT8 value 对 FP32 差 +0.2 pp（SE 0.5）。153 个 agent turn 与 uncached 参照，同 action FP32 56.9%、INT8-value 62.1%、key-channel 43.8%；不是 token 等价。4090 吞吐对照仅 0.8B，2.2× 是系统吞吐上界观察。 | **原样 RAM 恢复通过后再测**。先统计快照的 SSM 占比，再比冷算 / 原样恢复 / 仅静置 SSM INT8；卷积、PLE、KV、运行精度和草稿回滚保存方式完全不动。SSD 另立议题。 |
| [Sieve](https://arxiv.org/html/2612.11674v1#S8) | Hy4、8 路 context parallel、k=2,048；1.43× 为 append-only steps 的注意力调用，相对整段转换+FlashMLA。论文最强可比路径与 Astral QSA 的 KV 头共享读取不同。 | **只先采样**。以 128K/204,800、追加 256/1,024 为格子，统计每相邻窗口各行选块的 union、实际重复转换字节和延迟；若读侧并无足够可去重支出，不换 kernel、不切精度。 |

### 4.3 草稿投影、可用信息及调度

| 论文 | 最有说服力的对照、证据边界 | 4090 项目取舍 |
|---|---|---|
| [OPQSpec](https://arxiv.org/html/2612.16478v1#A4)｜[作者仓库](https://github.com/whucs21Mzy/OPQSpec) | 单 3090 上 Llama‑3.1‑8B/EAGLE‑3 greedy/b1，80 个 MT-Bench 首轮，配对 FP16 基线 +10.1% 或 +11.4%（含 PQD）；4×3090 EAGLE‑4 对 auto‑NCCL +11.4%，同 Ring 只 +1.7%。同存储对照的 MAT 3.099→3.123→3.134，只有一小段净提升。DFlash2 未测。 | **先比现有 Q8**。仅 draft 侧同总实际字节预算下均匀量化 vs 保护少量敏感投影；两臂同执行器、窗口、特征层、K 和 prefix，先 compare 位置接受与回滚，再看整请求。 |
| [FreeLong](https://arxiv.org/html/2612.03576v1) | H100 单请求/Qwen3‑4B，32K RULER 原 DFlash 相对普通解码 1.3×、FreeLong 2.8×；选块 0.15–0.37 ms/轮。改变证据距离与控制预算要有独立基线，收益是 decode，不是 HTTP 或全请求。 | **距离诊断比选块实现更早**。固定总长度、答案、检索难度及 tokenize 后输入大小，只移动证据离生成点的距离；区分 target 查得到、draft 看不到、draft 位置距过远。不能假定复用目标 KV 就有草稿特征。 |
| [SpecRouter](https://arxiv.org/html/2612.00644v1) | Qwen3‑8B、同 executor/b1，相对调优的固定 EAGLE-3 decode +24.2%；密集标注约 120 A40 GPU 小时。走过的轨迹不能评估没选动作。 | **只借动作成本表**。同一贪心参考前缀，若不能恢复 alternative actions 的等价状态就记缺测；分列预测接受深度与 4090 draft/verify/rollback 成本，不训练路由器，挂到已有 YPF‑02 离线上界。 |
| [HeadStart](https://arxiv.org/html/2612.06227v1#S4) | H200 单卡/b1/BF16 greedy，比同引擎串行 DFlash/DSpark 请求时间 1.03–1.11×；验证平均慢约 4.6%（GSM8K 剖析）；MT-Bench 纠错分支约 60–65% 命中。 | **仅 trace 上限**。同时量 overlap、验证延长、错误分支、图/stream 同步开销。净上限不过门时，不增加 CUDA stream，不训练校正分支。 |

### 4.4 不算入 15 篇的交叉证据

- 雷达启动前的两个筛选示例：[PipeAxes](https://arxiv.org/html/2611.34615v1#S7) 面向多阶段 PCIe/WAN pipeline，其高 goodput 建立在多 GPU、混合请求和 SLO 条件下，单卡只借“把计算长度、调度切片和传输粒度分开量”；[LoomKV](https://arxiv.org/html/2611.32954v1) 是 LMCache/vLLM 的无损编码，在论文格式里 BF16 保存到约 0.71 倍、FP8 0.85–0.87 倍。与 StateTier 的有损静置 SSM 不同，不能套到 QSA 的 FP8 数据和 per-head scales；真要研究，先对当前 exact RAM 样本做无损字节构成、有效容量和 restore 阻塞比较，暂不引入 SSD。

- 用户单独指定的 [Hopper KV4 v2](https://arxiv.org/html/2611.30027v2)：H200 裸内核的 1.10–1.76× 没带来对应的单请求整步收益，且论文中 Llama‑3.1‑8B 的 120K 多键检索变差（44%→29%）。只借共享 KV 读/解包与写入布局的测法，保持 KV4 暂缓；量化 scale 重新编码已提交 V 会破坏 verify 拒绝后的恢复合同。
- 12-01 复核但未推荐的 [PaPaSpec](https://arxiv.org/html/2611.37439v1) 主收益依赖另一 H100；[NPU 树验证](https://arxiv.org/html/2611.35587v1) 借**同一线性路径、不同验证行数**的对照，先隔离数值形状差异，再谈树 mask 或 KV 回滚。
- 12-11 未入选的 [KVCC](https://arxiv.org/html/2612.16243v1)、[BraidKV](https://arxiv.org/html/2612.16196v1#S5) 是高并发系统或分离架构；不引入 DSL 或多级 offload，仅可借“有多少 restore stall 实际暴露在响应关键路径”的测法。

## 5. 可直接派发的工程任务

### A｜HTTP 工具续接：优先验证真收益，先不用压缩

**落点。** [qwen4chat.rs：工具声明放进早期 system 段](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/api/src/qwen4chat.rs#L201-L216)；[session.rs：continue/rewind/cold 分流](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/session.rs#L1191-L1228)；[qwen4engine.rs：请求事件和 prefill 计时](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/api/src/qwen4engine.rs#L97-L219)。当前持有上一轮 token 和单个 prompt checkpoint，不是任意 LCP 的缓存；即使 tokenizer 上逻辑追加，也要验证 renderer 的 role/tool 边界是否破坏 `starts_with`。乱序消费 SSE 或错误的消息渲染比快照压缩更可能解释问题。

**协议。** 在现有 [Q4‑15 HTTP 工具客户端](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/tools/q4/q4_15_e2e.py#L160-L208) 上加配对和计时，不另起 HTTP harness；旧版确实跑过 3 个工具回合场景，但首条 data 可是 role 或空 delta，不能证实现行 h18br 的长前缀闭环。前两轮完成一个确定性、无外部副作用的 mock tool。以 `POST /tokenize` 记录实际渲染 ID；每一个最终输入单独配对应的冷算对照，不把不同 prompt 流的输出强行比较。顺序用 AB/BA；greedy，固定种子、采样参数、端点、模型、启动预热；先 32K，再 128K，最后 204,800 协议边界。至少覆盖：

| 用例 | 真实路径要怎样验证 |
|---|---|
| 原工具输出纯追加 | 若最终 IDs 确实以 held 开头，`continue` 和复用长度必须吻合，否则断言按实际形状回退 |
| 重答/同一 prompt 后的新 suffix；截回已保存 prompt | `rewind` 只能到可恢复 checkpoint；看实际复用长度，不要求任意 LCP 都命中 |
| 早期 system/schema 改字、消息改写/重排 | 首差位置正确；无适用 checkpoint 时明确 `cold`，不可误用旧状态 |
| 并发切换、取消后的下一轮和禁用缓存 | 不读别的会话/epoch，不提交晚完成状态；冷算答案和工具终态不走回归 |

**交付格式。** 每个 turn 一条 JSONL：request/session ID、最终渲染 digest/条数、首个分歧位置、预测的路径与实际 `reuse/reused_tokens`、服务端各 stage、客户端首非空文本事件/首个合法工具调用（完整 name+JSON）/结束事件、最终任务是否完成、first divergence、显存和 fallback 原因。`prefill_ms` 有可能漏掉在 begin 中发生的 rewind，不能代替 SSE TTFT。完整结果要含 token/LCP 与纯工具动作，不能将 role-only 或空 delta 当首字。已有旧 R1 CLI 约 185K 的续接约 1.24 s 对冷算 50.8 s（[台账](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L1905-L1911)），仅说明为何值得验证，不计作当前 HTTP 增益。

**建议闸门（非现行台账阈值）。** 所有已知正确用例无错路由、无错 tool/args、无 stale state。承诺 exact 的路径必须逐 ID 等价；若有差异，先用同一分块模式、形状和 dtype 隔离数值路径，不在本轮放宽标准，报告首分歧及安全 cold fallback。性能用配对 p50/p95 与样本数，短 smoke 只验正确性；长输入若要宣称收益，需至少两种模板和两轮相反顺序，报告客户侧真实净省时而不是缓存命中比例。对重写 miss 不默认增加成本。暂不提生产改动。

### B｜循环 CPU 状态：复用现有 reference，把反例纳入闸门

**落点。** [ExecutionPlan](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/plan.rs#L188-L246) 首轮及 coda 沿用 trunk 槽，每个额外 core visit 分配独立 GDN/QSA（T3 分别 54/18 槽）；PLE 在 core 外只注入一次。现有 looped plan 没有 draft taps，attach draft、prefix checkpoint/rewind 拒绝 looped；不能把 DFlash2 或静置快照直接叠进 v2.2。[loop_ref.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/loop_ref.rs#L551-L618) 已有 T1=trunk、T2 共享槽故障和 T3 split/whole 基准，应在此扩展参考测试，而非重写运行时；[commit/rollback](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/session.rs#L2178-L2206) 能为用例提供提交语义参照，部分接受并非只保留 j 枚：还要区分 anchor 与后续校正/bonus 的口径。

**直接派发步骤。**

1. 用两个 tokens、三个 visit 的确定性小图，先实现同步 oracle 的事件账。锁所有随机输入和每个 token 的退出点。给 QSA 使用可查的绝对位置与选块顺序；GDN 同时验证卷积和矩阵；PLE 只验证边界继承，不给 visit 人工复制一份。
2. 同一 oracle 的异步变体提前发 token，但下一 token 对应 visit 的 read 必须等前 token 的该 visit 完成；至少覆盖首轮退出和末轮退出两类交错。同一采样流下对比 final token/状态、每一步的可见历史和消费时机；首次/最后一个状态的墙钟单列。
3. 加一个迟到后缀拒绝/超时/取消：注入 retry 和 epoch mismatch，断言未接受行不会污染逻辑位置、QSA index/raw ring、GDN conv/SSM、PLE token history 或草稿 sidecar；终态等于按接受序列从干净状态重放。加一项改 block/row 形状仅做数值对照，别将舍入自动归咎 rollback。
4. 独立注入几种“故意错”路径：共享 visit 状态、抢读未完成状态、冻结首轮、中点冻结、没恢复 GDN conv。至少一个多跳负例能区分每个故障；覆盖在边界临界点取段、split/whole、重复 key/乱序邻近 block。
5. 文件交付：新 CPU fixture/文档、按 token 与 visit 的状态 hash/event trace、能稳定失败的负控列表。动态早退、打包波前、GPU graph、T3 运行能力都不在这张票。工程只能把契约测试并到独立探索，不能替换 [正式计划队列](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L1232-L1241)。

**放行。** **不重做已有事务基线。** [R02/PW05](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2597-L2614) 已覆盖旧适配器多种 `(k,j)`、短上下文及 6,144 稀疏区，state-only 和逐 token 三方回放也有覆盖。本票补的是异步可见性和迟到后缀。在 mini fixture 将 top-k 降到 1–2 个块让剪枝真实触发，然后正式测试默认 4-token 块、512 完整块的边界：2,047/2,048/2,051/2,052 及 raw ring 绕回，保留未闭尾块。两个新 token 是在这段历史之上。历史 [Inkling R17](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L380-L382) 把两遍 prompt 后的 K/V/conv 直接给第三遍，8K/32K/130,944 均过不了 KL 门；是本项目相关的反例，但不是 Qwen4 或 LoopExit 的训练方案。

先已有 T1 bitwise、同权重 stock-repeat 和固定深度参照；然后新 exact fixture 全过、负例确实失败。固定深度完成成本、长上下文容量和质量由台账原门控制。后续近似试验才决定匹配的长检索/多跳/代码/工具任务与 time-to-correct；不能拿小样及 PPL 单项申请升默认。

### C｜草稿关键路径：三件事分别测，不叠加

**基线是 stock h18br+DFlash2 Q8（既有实现），不是 Loop v2.2 或空白 BF16。** [原生 Q4 draft config](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/draft_ref.rs#L875-L893) 的测试覆盖 2048 窗、block 8/7 候选；[draft.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/draft.rs#L139-L235) 查询流不是 target QSA 的 KV 流；Q8 项目历史已省约 238 MiB（旧短测，不是本次新增节省）。固定版本还需核验实际启动的 window/K/floor（P12 Q8、floor 0.35）。按以下顺序，先离线、后上卡：

- **C1 距离**：对同总长度移动同一证据，再用同距离改变总长；正交对照近窗、随机同预算、证据 oracle、廉价检索。oracle 留作上限，不参与部署。仅在 target 本来正确的样本上分析 draft acceptance，完整任务仍要计全样本。不要直接复用 target KV、也不要对已旋转 key 二次施加 RoPE；现有 draft ring 不保留 200K 历史特征。若天真常驻五路 2,048 宽 FP32 tap，204,800 token 理论就需 7.81 GiB，尚未算索引和搬运，不能靠现有余量做；需把取证和重投影/读回成本算进。
- **C2 精度**：保留现行 Q8 作生产对照；再配对均匀与混合精度且**实际驻留总字节相等**（含 scales、padding、索引/重排、额外工作区）。只允许改草稿独享投影，例如 fc、Q/K/V/O、FFN 或 selector projection；不改 [与目标共享的 embedding/LM head](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/draft.rs#L403-L410)，BF16 selector 码本、norm/conv 基线保持不变。敏感投影从校准组选，验证用独立请求集。比较每位置条件接受率和每轮实际提交数，同一 query 输出与 plain 保持一致，不能用代理重建误差替换验证成本。
- **C3 动作/重叠**：基于可达的同一参考 token 锚点做 offline sweep。缺 alternative states 就不算反事实，记录覆盖率。成本用 `(proposal + verify + commit/rollback + catchup + selection) / 实际提交 token`；若发生重叠，再用设备/客户端端到端关键路径校验，不把一段被隐藏的耗时扣两次。收益上界扣验证变慢、分支作废、额外尾部和 VRAM 后才谈实现。

**先处理采样口径。** 静态对照 [draft 先取完整候选、后按 floor 截路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/draft.rs#L442-L461) 和 [CLI sweep 用返回路径长度推回步长](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/cli/src/main.rs#L1467-L1493)，存在把短路径当完整形状解码、空路径除零的**静态风险**；没有跑到故障，不是正常 P12 路径报错。建议先 CPU/离线断言 7×16 完整候选及索引口径，采集时关 floor 或显式保存每行宽度/概率，再复算 0.35；正式线上计时各臂保持 0.35。截成 0 的草稿轮仍付了 proposal 开销，不能归入 plain。衡量 Q8 或混合版本驻留时计 QKV/KV 重复上传、VMM、scratch，不数磁盘文件代替。

**放行。** 正式 A/B 先过现有 spec/plain 和长输入正确性门，固定相同模型、参考输出预算、graph/采样、restore、温度与时钟条件。报每步/每轮及每提交 token 耗时、整请求、有效样本/位置、峰值和末余量。抄回 P12 的 ≥4,096 MiB 末余量守门，并检查瞬时峰值；现行 [P12 gate 脚本](https://github.com/lkyprogramer/CodexGame/blob/5a3fb9fb063320f607a755e2243fa18117e2bd55/docs/inkling-4090-lab-v3.0/tools/q4/q4_p12_gate.sh#L125-L182) 的原样门槛为 G1 pooled ratio CI upper ≤1.020/组 ≤1.030、G2 六 bins ≤1.040、G8 每轮与 plain 每步 ≤1.02×且 200K 总时长不回退；做草稿派生票以届时同基准实际 gate 为准。62.5 MiB 不是可以分光的额度。只有独立请求和反向跑序均有可复现的净收益，才考虑 GPU 候选，保留默认策略不变。

### D｜QSA 重复读取与快照：只允许不干扰主线的测量

- **D1 QSA 可去重预算**：按 head、逻辑 visit、请求、position 对邻近行选块求 `sum(|S_i|) / |∪S_i|`，再用来源 trace 区分现有 kernel 已共享、真正重复 dequant、以及只能重排才能省的工作。选块重叠率不是 GPU 流量，必须对照实际输出及计数器/trace。现有 [kept-block 采集](https://github.com/lkyprogramer/inkling-4090-engine/blob/77f672be26637a6e37871f333994e74edc84173f/crates/model/src/qwen4/session.rs#L3089-L3097) 明确要求 `ASTRAL_Q4_SCRATCH_ALIAS=0`；优先重用既有样本，若缺，只单独短样做 alias-off 结构采集，结果不可混入计时或宣称 200K 容量；不在 scratch 复用后读。若要申请 GPU 窗，先证明在整请求关键路径上有高于计时噪声的上界。
- **D2 RAM 原样恢复**：现有 [checkpoint 实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/session.rs#L1161-L1205) 是同会话的设备状态和未闭 raw tail，已提交 QSA 大历史依赖仍驻留的 session，不是可移植 RAM 快照。按 [当前尺寸模型](https://github.com/lkyprogramer/inkling-4090-engine/blob/9fac61034502b8980e35a180d955498275830224/crates/model/src/qwen4/memory.rs#L377-L402)，stock 30 个 GDN SSM、每个约 2 MiB；单份静置快照理论 60→15 MiB、省约 45 MiB（未扣 scales/对齐，不等于运行时省 45 MiB）。第一阶段只盘点要保存的所有权、字节/恢复边界、tag 冲突及回退；未做原样 restore，不能先上 INT8。第二阶段仅给静置 GDN SSM 按 value channel 跨 key 求 scale（布局见 [gdn_ref.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/77f672be26637a6e37871f333994e74edc84173f/crates/model/src/qwen4/gdn_ref.rs#L46-L51)），仍用 FP32 运行。对等请求比 cold / exact RAM / INT8 RAM，输出首分歧、工具动作/任务正确、压缩恢复时间、每会话净字节及驻留个数。不对 PLE、KV、在途 tape 动手，IO 与缓存时长不默认改。

## 6. 执行顺序和复核清单

1. 并行派 **A 的脚本/fixture** 与 **B 的 CPU reference**；这份报告不启动占用 4090 的实验。后续只在既有排期有窗口时测 A 的 32K→128K→200K，B 的 GPU 依赖正式固定深度闸。若 A 暴露 exact/replay 分歧，保留原配置，提交完整复现与 fallback 分类，禁止把风险藏进“近似 OK”。
2. 拿已有数据做 **C1 证据距离** 和 **D1 选块离线**。缺日志先写“未知”；没有相对现有实现的真实空间就归档，不加大本机负载。
3. **C2 草稿减重**只在关键路径/显存机会明确后才走小预算验证。**D2 快照**先有 exact RAM 才有 INT8。LoopExit、异步 GPU、分层 SSD、替换 QSA/KV 和新调度全部保持冻结，除非上游依赖过门。
4. 每张后续实验票交付同样的可审计记录：实验/样本清单、源码与台账 SHA、binary/模型/tokenizer/config 指纹、命令及顺序、paired 原始日志、exact/near-exact 的判定、正确/慢/无法测的负例、显存及可解释的回退。不要把 CUDA event attention 时间、CLI prefill、SSE TTFT、token interval、time-to-correct 或并发吞吐合成一个倍率。

**给项目负责人的决定：** 这些论文足以改进实验合同，还不足以推翻你已经验收的 h18br/DFlash2 组合。最值得借的不是“再上一套内核”，而是先证明哪些状态可以安全复用、哪些本机时间真的可以省。
