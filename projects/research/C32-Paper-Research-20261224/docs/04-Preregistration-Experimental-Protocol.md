# C32 实验协议与统计分析计划（拟注册 v1）

状态 PROPOSED/NOT_RUN，非已注册。负责人在任何新确认数据开放前锁定合同、预算、方法、分析代码、主要终点及新随机盐哈希。每次偏离记录日期原因；不触生产、不开旧封存768题、不自动申请GPU。实验不是 latent stepwise reasoning 机制证明。

## 1. 分阶段及门
| ID | 执行 | 下一步门 |
|---|---|---|
| P0a | 包内原始 SHA、逐题复算、数据重复/答案、旧软损失与 dev 选择审计 | 证据可追溯，缺失列明 |
| P0b | 固定 HF forward 的 softcap 一次、因果前缀与 gather、student/teacher 同 token 检查，ABI/零增量 | 无数值/数据链错误；否则 INVALID |
| P1p | 现有 s4090 donor，不训练；3域各16新 world×2=96 prompt，native R2/R3、C32-R2 | 至少两域改善方向，非仅数字/格式；否则停止扩训练只报边界 |
| P1a | 完整2×2 teacher depth×监督，训练预算/三seed匹配，先补22S | 32S>22S 新域行为信号，否则限定为一般校准 |
| P1b | 尾桶/full、温度/偏置、同参非控制器、组消融、门位置/教师置换 | 独立结构作用待验证 |
| P1c | B三donor原样到M，反向及可兼容 VarLoop 可选 | 不选最佳 donor；ABI不符不能伪称零样本 |
| P2c | 384新world起（三域各128，每world两变体），功效前锁 N | H1/H2成功率、H3非劣单独检验；无足够功效为 INCONCLUSIVE |
| P3 | 真实 R2+C32 与 native R2、native R3 强草稿/无草稿，对齐引擎、质量、时间 | 质量非劣+实际秒/成功≥10%改善方可声称部署候选 |

## 2. P0 计分与去泄漏
核对模型、tokenizer、模板、teacher cache、delta、提交和环境摘要；原始路径、原片 SHA。前缀最后一个 token 预测答案；同前缀后接任意合法答案，正确 causal mask 时 logits 不变。检查 score 前只调用一次 checkpoint final softcap；不得用 raw logits 混算。输出 raw/capped 差、logsumexp、top IDs/rank、真值 token 及 shape；bs1/CHUNK8、batch16/CHUNK32分别配对（MoE路由会放大舍入差），容差由同栈重复底噪设定。
旧数据：检查 example/world/group ID、规范化 AST、变量/值改名的模板骨架、前缀/答案 hash，家族重合与完全重复分别报告。NLL=-log q(true)，Top1、正确 rank、Brier/熵、校准图。分母为正才报 Gap=(R2−arm)/(R2−R3)。反事实 x,x′正确答案 a,b：D=0.5*((z_a−z_b)(x)+(z_b−z_a)(x′))；固定答案词偏置相消；两变体都对为次指标。旧 confirm 已被使用，不再选臂或调阈值。

## 3. P1 训练因子矩阵
| ID | 教师/训练目标 | 可训练件 / 对照 |
|---|---|---|
| N2/N3 | 原生R2/R3无训练 | 模型能力/成本基线 |
| CalT/CalBias | 仅用独立dev拟合一个温度/固定词汇偏置 | 不能用新confirm调 |
| 22H/32H | R2/R3 teacher top1 | 同一 ctrl 28.42M |
| 22S/32S | R2/R3 top64重新归一 teacher，学生全词表 log-softmax | 同一 ctrl; exact historical loss |
| 22Tail/32Tail | top64原始概率及尾桶1−m，对应 student 桶 | 同臂样本、T/K、步数 |
| 22Full/32Full | 完整teacher KL/CE；分块 logsumexp | 若只能小子集，所有比较重跑同子集，禁止混样本 |
| Ord | 深教师、同 loss，普通 residual/LoRA（控制器冻结），参数28.42M±1% | 同样第一遍 bypass、后续相同遍；报告有效rank与计算 |
| Gate/Query | 只门矩阵/只 query/仅一类投影 | 同预算语义说明，不能称同参数全臂 |
| Shuf | 学得 delta 同形状跨层或端口置换（保范数，≥5预设置换）、随机等范数/符号翻转 | 因果位置特异；不重新 train，不当作容量匹配训练臂 |
| TeacherShuf | train按族/答案支持分层后错配教师样本 | 消除简单校准解释 |
| GT | 训练真值 | 明示有标签上限，报告真实行为 |

旧 soft 目标 L=Σ p_K log(p_K/q)= KL(p_K||q_K)−log Q_K；拆两项，记录教师及学生 topK mass，按域校准 T，保留 tail；F3 hard vs R2 hard 与 soft vs soft 为正交因果；检验教师深度×loss交互，而不是只报告最优 arm。
主 seeds4090/4091/4092，**相同总更新数、LR 全时钟、样本顺序（paired seed）、batch/chunk、相同 checkpoint 候选数与选择方式**；旧主seed24步、另两16步不满足假设。建议先锁固定24步，2步warmup，同余弦时钟，早期研究用dev选8/16/24同集合；若主张无标签则固定步、不以真值挑选，另臂。记录训练参数精确名册、更新token数、计算时间、最大内存。TP I/O 同条件；M 本身不参与 donor 选择。Triad B→M 报3个，reverse separately；VarLoop 先核相容层/状态、不能代替不同独立架构。

## 4. P2 任务族
按 world 先划分 train/dev/pilot/final，再生成不同问法；保管新 final salt 的 agent 不训练、不泄露答案。A/B干预使正确答案改变，nuisance同义改写另标，不允许同组泄漏。新 family 完全未见，先评原有 adapter 不重训。若后续扩成多 token 训练另登记 P2t 新条件、与固定前缀/OPD 区别、重跑所有对照。
| 域 | 数据与 oracle | 输出与失败 |
|---|---|---|
| Graph |64节点有向函数图，2/4/6/8跳均衡；A/B改路径一边，保证合法且终点改变，随机节点名/顺序；带环另组 |完整路径JSON/终点，逐边合法；不可只猜最终，oracle exact；256输出上限建议 |
| Code |合成纯函数/一处 bug、规格与 hidden tests，边界条件改变须换正确实现；独立 reference 与性质测试，canonical AST按族切割 |代码实现/patch通过隐藏测试；离线白名单/进程隔离、无外网宿主；512 token上限建议 |
| Tool |合成小状态机 lookup→transform→commit（仅模拟），A/B 改状态或依赖，typed tool schema |合法工具调用/顺序或等价轨迹、最终状态；重试/invalid-call/截断失败；≤6调用、512输出建议 |

pilot 48个独立世界96prompt（每域16对）；比较同一 target/template，B/M 主研究用公平的 canonical completion 另单列原生模板，不把 Base 指令失配当成能力结果。最终 prompt、输出上限、预算/超时、sampling/停止符，依据 pilot 但先冻结。正式起点384世界=768 prompts/arm，三域宏平均，世界内两变体成功均值，双题全对 secondary。独立保管人冻结盐/生成器与 oracle sha；仅公开 manifest 与 dev 示例，最终揭盲一次。不要使用原归档64题或LPW07封存768题。
 
## 5. 确认性统计、功效与停线
H1：M+C32 vs native R2 success(宏平均) 配对95% CI lower>0且点估≥+3pp。H2：相对 dev 锁定最强等参/校准 R2，CI lower>0。H3：相对 native R3 Δ success 95% lower>−3pp（非劣，单侧α=.025）；任何域点估跌>5pp阻止部署复核，但不将此替代每域NI统计证明。H4：质量通过、实际任务效率门。H1/H2 顺序检验；P1多因子/域确认性采用 Holm，剩余 exploratory。已有64题非主要 endpoint。明确报告实际成功率、失败率、修复/破坏、CI与训练seed条件性，不把3 seeds×样本算成独立题。
统计以world为簇，按域（预注册难度层）成对有放回抽样≥10000，固定 RNG；臂/seed/变体随簇共采样。每seed结果加均值，CI条件于这3个训练seed。稀少不一致率用精确 McNemar（双题都对的二值）或敏感性；双变体均值不用逐prompt独立检验。主要 endpoint/缺失/截断/失败全部分母先锁定。按计划未实际运行的臂 NOT_RUN，不把工具故障当模型失败；预定重试规则，实际超时、格式错、重复循环、OOM（真实容量）分别记录。
样本量：pilot的配对簇差方差（不窥探确认集效果）+域内相关+分层模拟，≥80%功效统一上限（建议3072世界），锁最终N。配对二值且真实差0，discordance=.20, NI margin .03, 双侧95%/80% power, n≈.2*(1.96+.842)^2/.03^2≈1745个独立簇；+5pp差异约628。384非保证，实际world两变体和域使用簇模拟。资源不足或CI跨界即不确定，不事后降低门。若坚持 NI−1.5pp, d=.1, 单侧5%80%功效约2750；当前部署线采用 −3pp/α=.025。
 
## 6. P3 设备与时间
同一4090、驱动/时钟策略、量化/权重和context、采样、工具、draft、并发固定；记录硬件身份、GPU电源和峰值。独立非生产窗口，既有生产不可受影响，不能自动申请。R3 plain、R3 DFlash2/DSpark（合法最佳作为dev锁的对照）、R2 plain、R2+C32 plain，草稿只在其深度tap和质量合法后分别加入。C32 是新target，不期待与R3逐token等价；同target的greedy spec与plain精确（按合同）、随机采样分布测试，不伪造同seed必同。测试拒绝回滚、cache restart、短长交错。
单主为主。一主两子仅双方真实共同支持、另分表，4K/32K起，128K/200K双方均能支持且需要再做；不得缩短上下文或删工具。AB/BA或ABBA随机配对运行，热身不计、cold/warm分开，pilot每工作负载至少5次，P95样本量预定。所有尝试包括错答/格式/超时与重试的实耗 wall 秒总和 / 成功数；0成功记∞，不删失。并发另报同一到达流 makespan/成功数，不把重叠请求秒相加当GPU成本。bootstrap两臂完整比值；建议 R=C32合法强臂/R3合法强臂 的95%上界≤.90，P95 E2E 比值上界≤1.03 且H3过门。另报pre/decode、TTFT/ITL、生成token、已验接受token/轮、验证时间、峰值显存、每类失败。实际更快但质量不合格不部署。
 
## 7. 成本与记录
CPU P0 守门；P1先22S及tail再扩；pilot 96定额；正式样本锁定后按实测GPUh/world×arm×seed×重复 +15%预留报价，最大GPUh另授权。无授权、资源不够、早期控制失败即停止，保留反例。contracts/run_manifest.schema.json 与 outcomes.schema.json 用于结构化回执，须将匿名合成数据与权重标识分开；真实用户prompt、私有模型、密钥不可入共享artifact。所有新实验均未执行。

### 追加审稿防线
pilot 先比较 native R2/R3：若 R3 本就不优于 R2，停止使用“收复深度差距”，报告绝对行为。除了 student 温度校准，另训 R2-temperature teacher（训练集调条件熵匹配R3），它不具有R3候选排序，用来隔离 teacher 熵。Tail 桶用稳定高精度 logsumexp/ log1mexp，Q(K)接近1时不能直接BF16相减。等参对照需列真实训练FLOPs/forward激活区段，若不匹配不能宣称公平。冻结 salt/private key 绝不入包。
