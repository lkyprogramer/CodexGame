# Qwen4 单卡稀疏注意力与低位 KV 缓存工程接入方案

**RTX 4090 · sm_89 · Qwen4-35B-A3B / Looped-Qwen4 v2.2 · 2026-12-11**

| 项目 | 约定 |
|---|---|
| 交付性质 | 独立的后续探索设计。全部新增引擎功能、CUDA 试验、4090 结果均为 **NOT_RUN**。配套离线数学与判定器测试已运行 |
| 当前基线 | 普通 Qwen4 的 H-S / P10，服务 h16br，回滚 h15br。计算实验对照取同二进制的 h16，另保留部署二进制重放 |
| 目标 | 单请求，最长输入 204,800，实际分配 206,848 行。分别回答能否更快预填、能否释放可用显存、循环能否保留收益 |
| 范围 | 主干 QSA 的读写、数值、状态和验收。冻结权重、索引器、草稿、采样、调度、循环次数。暂不改部署、台账、现有队列与已通过的合同 |
| 执行顺序 | 先读第 1、3、10 节决定是否立项。开发按第 4–9 节分支实施。复现与签收用第 11–13 节和配套 ZIP |
| 证据分级 | “实测”仅指指定提交中的原始回执。“复算”指公式、CPU 参考与反例。“建议”均为待冻结的新研究条件，不自动取得任何正式 PASS |

**阅读导航**　[决策](#decision) · [执行链](#baseline) · [误差回放](#replay) · [接口](#design) · [CUDA](#cuda) · [显存与 D16](#storage) · [数值边界](#simdq) · [循环与事务](#loop) · [开发拆分](#tasks) · [验收](#gates) · [运行命令](#run) · [回退](#rollback)

<a id="decision"></a>

## 1. 技术决策与投入顺序

**先做一次能决定是否停工的剖析，再决定值不值得写新 CUDA。** P10 已经把稀疏预填的 K 和 V 共享内存读取做过专门优化。大块预填、单步解码、循环状态容量存在三个不同瓶颈，分别计时和验收。BiTonic 最值得迁入的是按消费端设计写入布局、把量化误差分层、约束在线写入，以及对归一化位置做代数验证。

| 优先顺序 | 唯一要回答的问题 | 最小投入 | 继续条件 | 失败后保留什么 |
|---|---|---|---|---|
| A0 | h16 的 QSA 还值得改吗 | 同二进制旧路对照、实际分派计数、分阶段时间、真实行回放 | 按第 3 节量化可达收益，或发现明确容量缺口 | 路径和成本数据，写出停止理由 |
| A1 | 在原 FP8 缓存上，能否只加速 QK | 冻结 K/V 和可见行，先比较 E4M3、INT8 与当前半精度乘法 | 质量筛选通过且实测含准备成本有价值 | 回放器和误差热图。两者均差则停止 QK |
| A2 | 最优候选在引擎内能兑现多少 | 仅为胜出者实现一个预填特化，短尾与单步不变 | 默认关闭时逐位无变化。开启后过完整普通模型门 | 可单独撤销的内核与失败记录 |
| B0 | 目标形状确实需要压 KV 吗 | 先测同配置 T1/T2/T3 FP8 峰值、检查 LoopScratch 与工作区 | 现有工作区优化后仍缺容量，或已明确提出保留额外上下文的目标 | 可复算预算，避免为虚拟 OOM 开发 |
| B1 | K 和 V 哪一侧可降至 4 bit | K8V4、K4V8、K4V4 的离线误差，标准 D16 精确重建 | 找到满足缺口且精度过关的最小降级范围 | 选择性压缩策略，禁止用均值掩盖敏感层 |
| B2 | 低位读写值得产品化吗 | 每次只接一个格式，写入、短读、长读、事务闭环 | 先正确，再看真实物理峰值和代价。仅容量研究 | 可独立禁用的新格式 |
| C | SimDQ、FP8 PV、循环混精度是否还值得投入 | 每项单独开关，各自有精确对照 | 下游实测瓶颈仍在，前置均通过 | 任一失败都不推翻 A 或标准 D16 |

**第一批建议只提交 A0 和 A1 的离线部分。** 若预填占比不足，交付一个可信的 NO_GO 就可以结束速度线。B0 服从普通 Qwen4 收敛后再进行 Loop 的顺序。现行 [台账约束][capacity] 明确 KV4 不用于本轮容量达标。B/C 不计入 Q4-17、M2 或 P10 已取得的能力，未提出以 KV4 替代现用 FP8。

### 1.1 锁定代码与证据

| 对象 | 版本与入口 | 本文怎样使用 |
|---|---|---|
| 引擎开发树 | [q4-m0，d7091645][engine] | 按源码选择插入点 |
| P10 部署构建 | [bf4e98e1][deployed]，包 a7ca8e4d，日志中的二进制 SHA-256 前 16 位 `b18fe7bfcf1d80c1` | 上机重新读取完整摘要，不能用前缀代替文件校验 |
| 台账与回执 | [4090-report，23875ae1][lab]，v3.0.324，[P10 状态][status]、[判决][verdict]、[门脚本][gate] | 按正式门还原基线，区分脚本注释与实际执行 |
| 对比项目 | [TensorBridge，c76da71f][tb]、[kv4-hopper，7b52bc09][hopper] | 比较编码、反量化、写入和线程分布，以下设计由本引擎重新实现 |
| 循环证据 | [计划代码][plan]、[V22a 回执][v22a]、[S2–S5 原判定][r01]、[台账记录][vlog] | 区分正确性、成本、配置。现有正确性结果不能外推到拟议混精度路径 |

对两个引擎提交逐文件比较，`session.rs、plan.rs、memory.rs、qsa_ref.rs、loop_ref.rs、config.rs`、Rust kernel 包装、`qwen4.cu`、CLI 主文件、API 主文件与 kernels-src 构建脚本文本一致。`selftest.rs` 有差异，含 GDN 递推变体覆盖。此范围以外没有给出全树等价结论。重建后的驱动、工具链、链接产物、模块装载、启动形状和频率均可能改变结果。先做“已部署 → 开发树 → 候选关闭”三级对照，禁止跨二进制把差异全部归给候选。

### 1.2 明确哪些已有任务不用重做

- [Q4 普通里程碑][order] 的 M4 / M5 / M6 与 [Q4-16 收敛要求][converge] 保持有效。暂定 3% 是候选是否值得调查的线索，正式性能门另见第 11 节。已具备的同会话复用路径直接复测。
- 12 月 10 日的 `Qwen4_4090_Loop_Architecture_Exploration_20261210.md` 把 LoopScratch 临时区复用和固定 T 的 eager 基线放在前面。本方案消费这两个结果，不重做循环执行器。若尚无结果，B0 先保留完整工作区预算。
- `Qwen4_4090_StateTier_Exploration_Plan_20261210.md` 中的冷 GDN 状态与恢复身份校验保持独立。这里新增 KV 字节格式和身份字段，不扩展成全量 KV 落盘或跨会话复用。该文写作时尚待确认的 P10 以更新的原始回执为准。
- `Qwen4_LoopedQwen4_4090_FlashHadamard_Supplemental_Exploration_Plan_20261209.md` 的消费端单测和旋转实验可共享样本。首轮关闭旋转、跨 pass 复用、提前退出及新增草稿。每个敏感因素都有单独对照。
- 权重中的 NVFP4 专家、IQ3_S GGUF、dense Q8_0、KV 格式、QK 操作数和 PV 操作数各自独立。H-S 当前通过 GGUF 加载路由专家。只看模型目录名会得到错误的量化配置。

<a id="evidence"></a>

## 2. 论文与工程逐项对照

| 来源 | 已核对的机制或结果 | 在 sm_89 的处理 |
|---|---|---|
| [BiTonic `III–IV][bitonic] | H100 PCIe，转置 KQ、列归一化、D16、静态均值、预折叠 scale、在线打包、warpgroup 流水。相对 FA3 FP8 的受支持核几何平均约 2.01× | 保留 K 为左操作数、V 的局部转置、在线写读一致。Ada 用 warp 的 `mma.sync`。不引入 WGMMA、TMA、Hopper warpgroup 调度 |
| 同文端到端 | 每请求输入 2,048、输出 6,144，B=256 相对 FP8 吞吐 1.08–1.29×。质量实验最大长度 40,960，未覆盖本引擎 | 不能推导 B=1 长预填的加速。本文取 16 个 Q 头、2 个 KV 头、每头 256，实际保留的是离散块 |
| [TensorBridge 编码][tbpy]、[FPMA 内核][tbf] | 权重量化在离线布局转换中做 SNC、预折叠和字节查表。提供普通 FPMA 与带校正的两条路径 | 借用整数代数与查表对照。在线追加必须按 token 独占字节。静态权重的布局和标定不能直接用到 KV |
| [kv4-hopper 论文表 4][paperh]、[CUDA 实现][hod] | H200 在 B=1 的若干 FP8 对比约 1.01–1.05×。半精度解包、缩放、共享内存与寄存器有不同成本 | 把半精度精确重建作为可消融基线。外部弱增益是需谨慎验证的理由 |
| [K8 变体][ho8] | K 仍存 E2M1，每 32 维一个 scale，映射成 E4M3 后用 k32 的局部和缩放 | 本文 K8 专指原 FP8 存储。D16 在一个 k32 内有两个 scale，整次 MMA 后只乘一次会算错。D32 须新格式、新质量合同 |
| [C2 在线写入][hos] | V 按通道跨 32 token 共享尺度，追加可能重写已量化的旧值 | 拒绝跨 token 更新。现有核允许投机丢弃未提交后缀，无法恢复被重写的已提交字节 |
| [现有 P10][history] | VT=1 已缓存 Q 并寄存器转置 V。VT=2 提前读 V 无收益。VT=3 通过置换减少共享读，获得正式 PASS | 继承 `_g1u` 的边界与归并。重做同款预取需另有性能证据 |
| [引擎历史 K22-A][k22] | Inkling 全局注意力中 INT8 QK 的离线 KL / 输出误差相对 KV8 为 1.17/1.17、1.19/1.11、1.18/1.18。FP8 QK 范围为 1.25–1.26 / 1.24–1.51 | INT8 必须是同级对照。历史首次翻转门 FAIL、补窗复验 PASS 均保留。不同模型与稀疏集合需重新测 |
| 同一历史的 PV | 2b 预筛中 `p8t_22` 相对仅量化 V 的平均输出误差比为 1.443 / 1.502 / 1.527，超出当时 1.5 界限而 NO_GO，GPU 候选搁置 | 默认保持原 PV。只有分段测得 PV 仍重且独立精度门通过，再评估第 8 节 |

本次依据 BiTonic 公开论文描述设计，未取得可确认的作者 CUDA 实现。TensorBridge 和 kv4-hopper 已核对公开源码。尤其要区分同名“精确”的参照物，精确解出 FP16 实数值、精确舍入成 E4M3 字节、完整注意力逐位一致是三个问题。

<a id="baseline"></a>

## 3. 找到实际执行路径与可达收益

### 3.1 基线三种运行形态与回退点

[已通过的 P10 数据][verdict] 来自下表。复测以同一候选二进制关闭功能时的数据作分母。表内数字用于检查是否跑错配置。

| 标识 | 实际功能 | 回执指标 |
|---|---|---|
| h16 | H15 + VT=3，纯主干，REUSE 未设置，`qwen4-spec … none` | 输入 32,768 / 131,072 / 204,800 的预填中位数 2,686 / 11,088 / 17,757 ms。每步 5.189 / 5.563 / 5.861 ms |
| h16ad | h16 加 ARENA=1、DRAFT=q8、DRAFT_FLOOR=0.35，DFlash2，无 REUSE | 10/10 同臂 spec=plain。11.599 ms/轮。两次长文 spec 预填加解码合计 39,904 ms |
| h16r | h16 加 REUSE=1，无草稿服务针测，对应 h16br 的服务开关 | 28/28。带草稿显存门用 h16ad 单独测，不能把它当作服务峰值 |
| h15br | 保留历史部署回退点 b18bff70 | 新试验回退首先关候选、重建 h16br。不得覆盖此二级回退点 |

[CLI][cli] 的 64 个输出含预填首 token，分母是 63 次解码。预填计时含开启哈希后的最后一行 logits 回读和 FNV-1a，图预热单列。哈希仅覆盖最后一行，不能替代全序列质量判定。G9 全部长度固定 capacity=206848、tmax=4096、lmax=1。另测 8K 档供成本分析，不能擅自并入 G9。

### 3.2 写入、索引和读取边界

1. `layer_forward` 生成 `qkvi`。[prep8][prep] 对 Q、K 做归一化和 64 维部分 RoPE，保存旋转后的 Q、gate。K、V 分别以每位置每 KV 头的 amax/448 和 FP32 scale 写 E4M3，V 不做 RoPE。
2. [索引器和调用点][calls] 从独立输入生成 `qi/raw/bkeys`，按可见完整块计算和选择 `kept/nkept`。K/V 的存储位宽不直接改变本层在固定输入下的选择。全模型传播会改变下一层输入，必须单独测后续索引漂移。
3. 以零基绝对位置 p 计，完整块数 b=⌊(p+1)/4⌋，完整块最多 512 个。有效 token 数为 `4·min(b,512)+(p+1) mod 4`，上限 2,051。每个保留块展开连续 4 行，再接 `[4b,p]`。严禁按长度 204,800 做稠密 KV 流量推算。索引器候选量仍随上下文增长。
4. [CPU 参考][ref] 中便于比较的升序 token 位置不能替代 GPU 的原始有序块。回放要保存 `kept` 原始块 ID、`nkept`、局部起点与绝对位置。验证选中集合时可排序副本，数值重放禁止排序。
5. [分派器][wrap] 在每个最大 128 行的子调用上判定。实际 h16 的 MMA=1、NS=4、KV1=1、VT=3、每 KV 头 8 个 Q 头、压缩 4。`n≤8` 走短标量核，`9≤n≤16` 走分组核，`17≤n≤128` 才走 `astral_q4_attn_sparse8_mma_g1u` 和 `merge_g`。129、136、137、144、145 行的末块分别是 1、8、9、16、17。不要用外层 t 判定尾块。
6. [主核][g1u] 每个 CTA 处理一个查询位置、一个 KV 头和一组 split。每 split 至多 16 块即 64 个 token，另有不足 4 的尾部。上限 33 split，NS=4 时最多 9 组。4 个 warp 共用一块 K/V 缓冲，K 经 `q4_perm16` 后供半精度 QK 使用，随后覆盖为转置 V。Q/K 乘法和 PV 目前都用半精度输入，累加为 FP32。
7. 每个 split 更新最大值 m、缩放 α、分母 L、未归一化输出 O。有效概率先按 `half(expf(score−m))` 舍入，再转 float 累加 L。V 乘自身 scale 后转 half 喂 PV。组间按原有次序归并 `[m,L,O[256]]`，再经过普通 gate 或 PREQ 的 `mul_sigmoid_q8` 后做输出投影。首个候选只替换 QK。

### 3.3 用成本模型决定何时停止

P9 后 [nsys7][history] 的稀疏注意力为 11.7%，s8_lw 为 17.1%，GPU 空闲约 0.6%。11.7% 既早于 VT=3，又覆盖多个子阶段。[早期 54K 的 KV16 → KV8 结果][early]约 7.505 → 7.481 ms/token，说明容量与耗时可能脱钩。需要在 h16 重新归因。

令 f 为可被替换代码在目标端到端关键路径上的占比，r 为局部新旧用时比，δ 为新增准备、同步、归并等成本占原总时间的比例。净节省近似为 **f × (1−r) − δ**。有多流重叠时以墙钟配对重新验证，禁止叠加各流累计时间。

| 假设 | 可达值和对应决策 |
|---|---|
| 即使整个 11.7% 都可替换，局部快 2 倍 | 最多省 5.85%，这是假设示例，不能当预报 |
| QK 仅占上述范围的 35%，局部耗时减半，额外代价 0.4% | 净省约 1.65%。新数值路径投入可能不划算 |
| 真实可替换占比 4%，额外代价 0.4% | 要净省 3%，局部需削减 85%，约 6.67×。若回放不支持，停止大规模接入 |
| 读核时间降 15%，读核占 11.7% | 即便无额外代价，总收益也只有 1.755%。局部指标无法替代整机门 |

“Ada 峰值翻倍”只能指导查找瓶颈。[架构白皮书][ada] 的理论带宽、稠密矩阵峰值与实际稀疏 gather、共享内存冲突、反量化、同步、指令发射均需分别核算。单位置单槽读满 2,051 行、两头各读 K/V 一遍的理想逻辑量，FP8 约 2.03 MiB，D16 约 1.13 MiB。行复用、分组重复、L2 命中和非合并访问会改变 DRAM 流量。禁止将 44.6% 的逻辑节省照搬为实际带宽节省。

<a id="replay"></a>

## 4. 先搭最小观测与误差隔离能力

### 4.1 A0 必须交出的三份数据

**第一份是分派清单。** 新增只在研究构建启用的主机计数器，按 `phase × symbol × n × qsa_slot × pass × policy` 统计请求次数、有效行数、实际调用次数、回退原因、图捕获与重放次数。图捕获不算执行，重放按已捕获节点模板还原。用一次时间线抽查。禁用计数器后再计正式性能。若候选命中为零，结论为 INVALID。

**第二份是时间归因。** 从 h16 采集 8,192、32,768、131,072、204,800 的纯预填、单步解码，再独立采集验证块。按 prep、idx_prep、idx_select 的各子核、sparse、merge、gate、投影、MoE、GDN、图预热、主机空隙列账。先用无插桩墙钟，再用 CUDA events / Nsight Systems 分解。多流给出时间区间并集及最长依赖链。NCU 仅在本机已有权限时采一组代表性核，禁止为了取数变更驱动。缺硬件计数器时，补发射参数、SASS、ptxas 资源和 A/B 耗时，不推断已撞带宽墙。

**第三份是冻结输入。** 把两种回放分开。

| 回放 | 需要保存 | 可回答 | 禁止外推 |
|---|---|---|---|
| 紧凑数值回放 | 每个抽样 query 的有序选中行，原始 Q/K/V、cache 字节、scale、gate 和阶段输出 | 单因素误差、lane 映射、在线归一化 | 打包后地址连续，不能代表原始访存 |
| 原位性能回放 | 保留 capacity、行号、stride、稀疏间距、索引顺序、CTA 形状。单 slot 驻留，保存或重建完整候选区 | 真实 gather、cache 局部性和准备成本 | 重复同一小组会夸大 L2 命中，仍需整模验证 |

建议在 `attn_prep8` 写量化字节前按调试掩码留存归一化、旋转后的 K 与原始 V。读取时才知道选中了哪些历史 key，不能仅记录当前 query 所在行。做两遍确定性重放，第一遍仅采 `kept`，第二遍按每个 slot 的行号并集采原始浮点。要求两遍哈希和原始块序一致。不一致即放弃两遍拼接，改在独立小形状上完整捕获。禁止用 FP8 反量化伪造 FP16 金标准。现有 `qwen4-gpu --dump-layers --kept-only` 可辅助集合对齐，受 scratch alias 和排序约束，无法完成有序重放。

初始样本建议用 3 个互不重叠的文档，包含中文、代码、长结构化文本，每档每文档取开头、首个饱和区、末尾各连续 8 个位置，覆盖所有实际 QSA slot 和 16 个头。追加 8 次 decode 和一个真实验证块。按 slot 分批，先估算输出字节，逐批归约并保留失败样本。正式计时的二进制关闭捕获。校准、调参、验收文档按内容摘要去重后分区。

每份样本含 `manifest.json` 与小端二进制数组。建议字段如下，尖括号是填充值。

~~~json
{
  "schema": 1, "engine_sha": "<40 hex>", "binary_sha256": "<64 hex>",
  "model_sha256": "<manifest hash>", "adapter_sha256": null,
  "plan": "<16 hex>", "state_schema": "<sha256>", "exec_policy": "<sha256>",
  "phase": "prefill", "T": 1, "loop": false,
  "visit": 0, "weight_layer": 0, "pass": 0, "qsa_slot": 0,
  "capacity": 206848, "launch_pos": 4096, "r0": 128, "n": 128,
  "rows": ["q_abs", "nkept", "kept_ordered", "kv_row_ids"],
  "tensors": [{"name": "q", "dtype": "f32le", "shape": [128,16,256],
               "file": "q.bin", "sha256": "<64 hex>"}]
}
~~~

示例中的 visit、layer 必须从实际 `ExecutionPlan` 解析并交叉校验，不能假定第 0 层是 QSA。再加入 `kc/vc/ks/vs、qf、Kpre、Vpre、score、m/L、part、attn_pre_gate、gate、attn_post_gate`，每项带形状、字节数、步幅和摘要。整模数据另记录 router top-k、每阶段第一处分叉、最终 logits 和 token。不同 pass 的同层不得合并。

### 4.2 A1 的参考树和预筛规则

1. **R0** 用固定输入、同一有序行、原始旋转后 Q/K 和 V 做 FP64 稳定 softmax。为了与历史可比，再做 K/V 先舍到 F16 的 R0h。不得混用两者作分母。
2. **R1** 只把 K 换为现有 FP8 解码值，V 与 R0 相同。**R2-F、R2-I** 分别改变 Q 与 K 的表示，V、可见行、计算顺序保持一致。这组隔离 QK 误差。
3. **R3** 用当前真实 Q、K、V、half 概率、split 和归并路径重放，先匹配原 CUDA。**R4** 仅切候选 QK。该组含真实累加与舍入误差。任何 CPU 浮点模拟都不能替代设备上的 MMA 验证。
4. **R5** 固定同一 hidden 输入对比单个 visit，再释放全程传播。固定输入的本层索引必须逐位同序。自由运行分别报告首次 kept 集合变化、次序变化、router 翻转和生成分叉。不能把可见行变化全部算成解包错误。

对每行每头，保存 `KL(P0‖Px)`、总变差 `Σ|P0−Px|/2`、去均值 score 误差、输出 `‖Ox−O0‖₂/max(‖O0‖₂,10⁻¹²)`。KL 用 logsumexp 差，避免先把极小概率舍为零。每档按文档、slot、pass、头分层列出 mean / P95 / P99 / max 与最坏实例，主表以全部有效行的均值比计算，禁止直接平均逐行比值。

**建议冻结的 A1 筛选门**沿用历史风险偏好，每个长度 R2 对 R0 的平均 KL、平均输出误差均 ≤ 同档 R1 误差的 1.25 倍。同档最差 slot 这两项均 ≤ 1.50 倍。分母小于 10⁻¹² 时，分子也须小于 10⁻¹²，否则列 INCONCLUSIVE，补非退化样本后再决定。出现非有限值、掩码错、未来行读入或字节不符立即 FAIL。B 线的有损存储独立评价，不借用 A1 的 1.25 倍作为正式产品标准。上述临时门执行前冻结，禁止见到结果后改阈值。

<a id="design"></a>

## 5. 设计最小接入面

### 5.1 两步改代码，避免提前建立复杂抽象

A 线只新增一个静态选择和预填函数，不改 `QsaKv::Fp8` 存储，不改执行计划，不引入通用 KV 管理器。新选项默认禁用，旧环境变量与默认行为原样保留。若 A0 直接停止，则不提交 A2 的代码。只有 B1 通过，才把存储从布尔值扩展为显式格式。

下列为**拟议 Rust 接口**，均未在当前分支实现。示例只说明类型责任，未承诺可直接编译。

~~~rust
enum QkPath { LegacyHalf, E4M3K32, I8K32 }
enum PvPath { LegacyHalf, E4M3Trial }
enum Storage { F16, Fp8Row, D16Raw, D16SncV1 }
enum Bridge { PhysicalF16, RneE4, Fpma, Corrected }
struct SlotCodec { k: Storage, v: Storage, calib_id: Option<u32> }
struct ReadPolicy { qk: QkPath, pv: PvPath, k_bridge: Bridge, v_bridge: Bridge }
struct QsaPolicy {
    slots: Box<[SlotCodec]>,       // indexed by checked QSA state_slot
    prefill: ReadPolicy,
    small: ReadPolicy,
    state_id: [u8; 32],
    exec_id: [u8; 32],
}
~~~

控制面只在 session 创建前解析一次。A2 建议先用实验选项 `ASTRAL_Q4_QK_TRIAL=off|e4m3|i8`，无值走 off。B 引入独立策略文件后再增加 `ASTRAL_Q4_QSA_POLICY`。两者同时开启、未知枚举、缺少标定、sm 不匹配、维度不支持、P0 被意外覆盖均返回明确错误。此处名字是设计建议，**不能在今天的 CLI 直接设置后据此断言已命中**。先验证日志回显、解析后的实际枚举和运行时 symbol。

| 修改点 | A 最小变更 | B 按需扩展 | 必须保留 |
|---|---|---|---|
| [session.rs 分配][alloc] 与 [QsaKv][kv] | session 持有不可变 QK 选择。Q8 暂存仅预填申请 | 旧 F16 / Fp8 变体原样保留，新增 Mixed，K/V 各持有独立 typed buffer 与尺度 | 初始化、重置、异常清理、实际字节同步维护 |
| [memory.rs][memory]、[state_ledger][state] | 新增 scratch 的物理高水位日志，不塞进持久 KV | `qsa_bytes_for(capacity, codecs)` 逐 slot checked_mul / checked_add。planned 与 allocated 独立计算 | 旧接口作为适配层。校准常量只计一次 |
| [plan.rs][plan] 与 [循环层调用][visit] | 无修改 | 由 `Visit.kind/state_slot` 选 codec，`weight_layer/pass_of` 只用来解析策略和审计 | 不按权重层分配共享状态。计划指纹算法不变 |
| [session.rs 调用点][calls] | 分块后切 QK。维护 `q.view` 与新 `q8/sq` 相同起点 | 写入和三种读取形态均按对应 slot codec。保留 indexer | `pos.view(j,1)` 与 r0 一致，PREQ 和普通 gate 同时覆盖 |
| [Qwen4Ops][wrap]、[CUDA][g1u] | 增加独立符号及对应函数句柄、参数数组、buffer 长度校验 | 保留精确通用短核，长核只特化赢得实验的组合 | 旧 ABI、PDL 依赖、launch 配置和归并入口保持可用 |
| [CLI][cli]、[API][api] | 报告 requested/effective、分派表、构建摘要 | 输出格式版本、状态身份和标定摘要，未知策略拒绝启动 | 实验只从 CLI 入口开始。服务默认关闭 |
| [selftest][self]、[构建脚本][build] | 补 fragment、tail、路由和基线回归 | 补 codec、跨 slot、回卷和故障注入 | 旧自测数只作下限参照，不伪造固定用例数 |

### 5.2 ABI 与地址规范

- 统一单位。字节长度用 u64 checked 计算，转 usize 前验证，CUDA 行地址和中间乘积用 64 位。所有 Rust `need()` 在发射前按元素类型校验，避免把 FP32 scale 个数写成字节数。
- 原始 F32 Q 维持 `[t,16,256]`。预打包路径增设 `qq[t,16,256]` 的 u8/i8 和 `sq[t,16]` 的 f32。子块起址分别加 `r0×16×256` 与 `r0×16` 个元素。K/V 一直按绝对行 `row=token_abs×2+kv_head` 访问，不能按局部 z 取 scale。
- 新长核参数建议在旧 `q` 位置放 `qq,sq`，接 `kc,vc,ks,vs,part,kept,nkept,K,pos,heads,kvh,scale,c,capacity,max_groups,ns`。先在单独入口构造参数，Rust 和 CUDA 一一核对指针宽度及有符号性。旧 kernel 的参数数组不可原地加字段。
- 研究构建只允许 `sm89、hd=256、heads=16、kvh=2、c=4、k=512、NS=4、VT=3、KV1=1` 进入候选。A 线其他形状回原 FP8 路径并记录原因。B 线只允许回同 codec 的精确读取器，绝不把 D16 指针传给 FP8 reader。
- 图缓存当前为 session 局部 `(t,nl,recording)`。仅当策略、地址与模块在 session 内不可变时保留此键。策略变更销毁重建 session、重新 warm。悬挂图句柄、跨 session 捕获复用、捕获内分配与从设备读标量均禁止。
- 模型、adapter、实际 T、plan、slots、codec、量化和去量化版本、布局、校准、RoPE、精度和会影响上游 hidden 的计算路径共同进入恢复兼容身份。按版本化字段定长编码或规范化 JSON 后 SHA-256。`exec_id` 再包含调度、编译和数值选项。即使格式相同，QK 算法改变也可能改变后续 KV，恢复时必须双重比对。

<a id="cuda"></a>

## 6. A2 预填 QK 的可实施内核方案

### 6.1 同一缓存的三种实现

| 候选 | Q | K | score 输出 |
|---|---|---|---|
| A-H | 现有旋转后 Q 转 half | E4M3 原码转换 half | 现有 `sc×ks×1/16` |
| A-F | 每个 query 头 sq=amax/448，E4M3FN，饱和舍入 | E4M3 原码直接作左操作数 | `((float(acc)×ks)×sq)×1/16` |
| A-I | 每头 sq=amax/127，RNE 到 [-127,127] | 每次读取 `ki=rn_even(decode(kc)×127/448)`，有效尺度 `ks×448/127` | `float(s32_acc)×(ks×448/127)×sq×1/16` |

零 Q 约定 sq=1、payload 全零。异常输入在诊断构建计数并拒绝证据。INT8 最坏点积 256×127²=4,129,024，远小于 int32 上限。A-I 需要承担 K 的在线转换成本，先参看 [Inkling 旧实现][hi8] 的转换方式与 [原筛选合同][k22]。不能复制连续全局注意力的地址逻辑，禁止额外常驻一套 INT8 K。对两条路径同时记录 Q 打包、K 准备、归并、主核的增量。

### 6.2 sm_89 的 m16n8k32 映射

参照 [PTX MMA 指令][ptx] 与 [fragment 图][frag]。令 `u=lane>>2`，`v=lane&3`，`r=16×warp+u`，`d=32×j+4×v`，j 为 0…7。K 作为矩阵 A 的 16 行 key，Q 作为 B 的 8 列 head。连续四个低维度的字节从低位到高位装入一个 b32。

| 寄存器 | 矩阵坐标 | 实现陷阱 |
|---|---|---|
| a0,a1 | K[r,d…d+3]，K[r+8,d…d+3] | 初版按自然顺序，不要直接套用半精度 `q4_perm16` |
| a2,a3 | 同两行，维度加 16 | 来自 D16 时读另一组尺度 |
| b0,b1 | Q[g×8+u,d…d+3] 和 d+16 的四个值 | B 的输入头是 u |
| acc[e] | slot=r+8×(e>>1)，输出头 h=g×8+2v+(e&1) | 输出头随 v 变化。sq 必须按 h 读取，不能复用当前 lane 的输入 sq[u] |

先跑 32 个 lane 的 one-hot 和互异 scale 测试。每个 warp 对 A/B/D 唯一覆盖 512/256/128 个坐标。再做 8 个 K 步的维度条纹、符号交错、单维极值、每个 head 的不同 sq 和每个 slot 的不同 ks。CPU 覆盖成功只验证坐标双射，实际指令和寄存器顺序要在设备验证。

~~~text
for each query chunk of n rows
    if not eligible(n, codec, shape)
        dispatch old reader or same-codec fallback
        continue
    load packed Q fragments once per CTA
    for each assigned split in the original order
        fill absolute row ids, scales and invalid-row sentinels
        stage K in natural order; synchronize the CTA
        accumulate 8 k32 steps into four outputs per lane
        apply the scale of each output head and key row
        mask inactive slots to negative infinity before reduction
        run existing max, half probability, denominator and PV steps
        preserve barriers before aliasing K and V storage
    write the original partial record and call the original merge
~~~

实现先用独立打包核，复用结果供同 query 的多组 CTA 读取。只有剖析确认打包开销明显时，才把量化放到 `prep8` 的 Q 分支，复用已完成的 RMS / RoPE。每个头的 amax 需正确跨线程归约。不要在每个 split 重算。保留原始 Q 供部分尾块使用，避免把 E4M3 Q 反解后交给旧路径。A-F 目标指令为 `mma.sync.aligned.m16n8k32.row.col.f32.e4m3.e4m3.f32`，A-I 对应 `s32.s8.s8.s32`。检查实际 cubin 的 QMMA / IMMA、转换指令、寄存器、spill 和 active CTA，不能以 PTX 文本作为命中凭据。

**优化只做两轮。** 第一轮保持 128 线程、NS=4、当前合并顺序与同步点。第二轮依据实测只选择一项，例如 Q 打包融合、K 的 shared stride 或降低寄存器存活范围。原内核有 `__launch_bounds__(128,4)`，新核记录相同限制与真实寄存器消耗。出现 local memory 溢出先解释后计时。若两轮都无法满足第 10 节，停止，保留对照。禁止继续同时调 NS、量化、预取和投影，导致无法归因。

<a id="storage"></a>

## 7. B 线的容量预算与 D16 存储

### 7.1 把 200K、分配容量和循环次数分开

设 C 为实际 capacity，t 为 tmax，N 为 QSA slot 数，G 为 GDN slot 数。当前模型的每位置每 QSA slot 有 K/V 两侧、每侧 2 个头，每头 256 维。1 MiB=2²⁰ B。下式只适用于当前模型维度。运行时以已校验的计划与真实分配重新核对。

| 格式 | 每个位置每 slot 字节 | 相对 FP8 的节省 |
|---|---:|---:|
| F16 | 2 × 2 × 256 × 2 = 2,048 | 增加 96.92% |
| 现有 FP8 | 2 × 2 × (256+4) = 1,040 | 0 |
| K8V4 或 K4V8 | 2 × (260+128+16) = 808 | 22.31% |
| K4V4 D16 | 2 × 2 × (128+16) = 576 | 44.62% |

不计新增常量、对齐、分配粒度和元数据。C=206,848、t=4,096、无 draft、未申请事务快照时，以下数值为逻辑 MiB。普通与循环 T1 的 K/V 相同，额外工作区不同。

| 模式 | 访问 / QSA / GDN | F16 KV | FP8 KV | 单侧 4 位 KV | 双侧 4 位 KV | FP8 状态账 | 双侧 4 位状态账 |
|---|---|---:|---:|---:|---:|---:|---:|
| trunk 或 T1 | 40 / 10 / 30 | 4,040.00 | 2,051.56 | 1,593.91 | 1,136.25 | 2,419.13 | 1,503.82 |
| T2 | 56 / 14 / 42 | 5,656.00 | 2,872.19 | 2,231.47 | 1,590.75 | 3,373.88 | 2,092.45 |
| T3 | 72 / 18 / 54 | 7,272.00 | 3,692.81 | 2,869.03 | 2,045.25 | 4,328.64 | 2,681.08 |

以实际 [session_state][memory] 的口径计算，除 KV 外加下列字节。nb=C/4。score 是共享缓冲，只加一次。

~~~text
block_keys     = N × nb × 128 × 4
raw_ring       = N × min(C,t+3) × 128 × 4
shared_scores  = min(t,max(1,floor(32 MiB/(nb×4)))) × nb × 4
gdn_state      = G × 32 × 128 × 128 × 4
gdn_conv_tail  = G × 8192 × 3 × 4
ple_history    = 9 × 8192 × 4
txn_snapshot   = gdn_state + gdn_conv_tail + ple_history     (若已申请)
txn_record     = lmax × [G × (12288+64) + 8192] × 4          (若已申请)
~~~

[估算档 P2][profiles] 会改变 indexer 的字节口径，部分估算也省略行尺度。真实 session 以 P0 为底，仅覆盖 QSA K/V 并按实际分配补索引器、事务和 MTP。已含预留行的 C 不能再次加 verify_rows。合并报告时，若工作区已包含 shared_scores，就从状态侧扣除此项。ledger 衡量按项分配的一致性，整卡可用显存另测。

**关键差额**是 T3 双侧 D16 相对 T1 FP8。仅 KV 少 6.3125 MiB，新增 8 个 slot 的 block keys 需 202 MiB，raw ring 需 16.0117 MiB，新增 24 个 GDN 的递推和卷积需 50.25 MiB。相加后状态净增 **261.9492 MiB**。T2 双侧 D16 相对 T1 FP8 状态减少 **326.6816 MiB**。T3 仅压缩新增 8 个 slot 时，仍比 T1 FP8 多 909 MiB 的 K/V 和 268.2617 MiB 的其他状态。优先测 T2 的理由是收益窗口更大，不能推断它已经能达到服务目标。

**选择性压缩算法。** 固定 C 下，单个 slot 的单侧 FP8 → D16 节省 232×206848=47,988,736 B，即 45.765625 MiB。按实测缺口 D、额外常量和预留量 H 计算 `ceil((D+H)/45.765625)` 个单侧等价槽，单位 MiB。先枚举 K 与 V 的单侧误差，再选满足缺口且最少破坏质量的组合。组合间会相互作用，不能把各 slot 的独立误差简单相加。若所需数量超过 2N，停止这条容量假设。

### 7.2 把工作区和物理峰值算对

[当前分配器][scratch] 让部分 MoE、PLE、GDN、QSA 暂存复用同一个 VMM 区间，分组高水位取最大。`LoopScratch` 在该范围外单独申请。rank=128、hidden streams 总宽 8,192、FP32 时，`(6×8192+128)×t×4` 在 t=4096 为 **770 MiB**，在 t=128 为 24.0625 MiB。走 `new_looped` 的 T1 同样分配。这里的“持久”仅指跨层需要保留，不代表可直接纳入前缀快照。

| 项目 | 复算值 | 下一步 |
|---|---:|---|
| anchor 与 exit | 256 MiB | 跨阶段存活。首次实验保持独占 |
| cat、shat、delta、lr | 514 MiB | 复用既有 LoopScratch 研究。需要逐事件证明末次读取与首次覆盖顺序，不承诺全部回收 |
| `s.work` 上界 | 128×16×33×258×4 = 66.515625 MiB | 缩成 9 组长核并保留至多 16 行普通尾部时理论约 18.140625 MiB。NS=1、F16 或 MTP 等全尺寸 fallback 会破坏此前提 |
| QSA 逻辑组 | 460.4883 MiB | 在原 alias 组加入 Q8 与 sq 共 16.25 MiB 后约 476.7383 MiB |
| 仅部分 MoE 缓冲下界 | 504.0156 MiB | 已大于上项，优先测 VMM 的 carved / physical high-water。缩窄 work 的 48.375 MiB 可能完全不给整卡腾空间 |

建议独立记录 `before_context / weights / session / warm / prefill_peak / first_verify / draft / checkpoint / end` 的可用字节、各 VMM 区间映射高水位与整卡采样。包括 adapter、logits、图、草稿、记录、快照、上下文及碎片。`xm-score` 的 lmax 可达 tmax，4096 行的全词表 logits 约 3.79 GiB，不能用 `qwen4-spec none` 的 lmax=1 预算证明评分可跑。G6 的历史 4,158.5 MiB 距 4,096 MiB 只有 62.5 MiB，来自带草稿普通模型。把这 62.5 MiB 当成 Loop 的固定预算会误判。

### 7.3 建议的 D16 v1 字节布局

每个 token 每个 KV 头的 K 或 V 有 16 个相邻 16 维分组。第一版保留全局自然顺序，寄存器布局在 reader 内转换。生产结构建议独立数组，`payload[row,128]` 与 `scale[row,16]` 均保持 16 字节对齐。第 d 维的字节偏移 `row×128+floor(d/2)`，偶数在低 nibble，奇数在高 nibble。尺度偏移 `row×16+floor(d/16)`。K/V 分离。测试包的 144 B 串行记录按 128 B payload 后接 16 B scale，导入设备 SoA 时要拆开后分别复制。

- **D16Raw** 存标准 E2M1 nibble 和未预折叠的正 E4M3FN scale。数值有符号，绝对值集合 `{0,0.5,1,1.5,2,3,4,6}`，零规范化为正零。物理值按 `E2×Sb×Sg` 还原。原始模式允许小 scale，不执行 FPMA 的 flush。
- **D16SncV1** 存重编码的 nibble 和预折叠 scale。须把近似、校正两种预折叠标识分开。初版仅实现普通 FPMA 持久化，校正先从 raw 现场推导。零值的 nibble 是 1，不能用旧的全零 memset 初始化有效 payload。清空用 `0x11`，尺度清零。不允许两条路径互读。
- 写入一次仅覆盖本 token 的 K、V、各自尺度。每组用一个 16-lane 子组完成 amax、RNE、配对打包与独占写入。初版两线程组各处理一个 D16，一对 nibble 由同一写者提交，避开 read-modify-write。写入完成后按同流依赖再读，跨流用 event。无需引入分页、原子拼接或重编码旧 token。
- 读端先做覆盖所有 n 的正确性慢核，只解当前可见 tile，不生成整库 FP16 副本。长核随后按 QK 和 PV 分开优化。K4 每行的 16 个尺度必须在点积对应维度使用。V4 的 scale 依赖 token 与维度，不能像 V8 的单标量那样全部塞入概率。尾部无效位置在解码前屏蔽，score 取负无穷，V 贡献为 0。
- 任何混合布局都按 `row` 计算地址。用相邻行、上一 pass 与拒绝后缀的毒值做隔离测试。调试下校验旧前缀字节摘要。运行时不在线估计全局均值或尺度，不修改之前已提交内容。

### 7.4 冻结量化定义，拆开误差来源

固定 K、V 各自的正数 g′=6Sg，按 [BiTonic][bitonic] 的头间共享约束先做同一套标量，另将每层一套作为独立消融。通道均值按 `(实际 visit 所属槽,kv_head,channel,K/V)` 固定。K 在归一化和 RoPE 之后减 μK，V 在存储前减 μV。无平滑先令 μ=0。下列是本文自行冻结的参考运算顺序。

~~~text
x   = float32(input - mu)
a   = max(abs(x[0:16]))
raw = satfinite_rne_e4m3fn(float32(a / gprime))
Sb  = decode_e4m3fn(raw)
s   = float32(Sb * float32(gprime / 6))
c   = 0 if raw == 0 else satfinite_rne_e2m1(float32(x / s))
ref = half_rne(float32(decode_e2m1(c) * s))
~~~

`raw=0` 全组置零，`0x7f`、非有限输入和非正 g′ 直接拒绝。区分饱和前越界、恰好取最大有限、舍入成零、主动丢组四类。TensorBridge 的示例先用未舍入尺度分桶，中点默认落在较低一侧，再存 scale。这里选 [kv4-hopper 的数值参考][hof] 中与“存储后尺度、偶舍入”一致的约定。实现必须按本合同出黄金向量，不能两个参考混着验。标定前先证明编码、符号位、零、分组与舍入一致。

**标定建议。** 第一轮固定 12 份非验收文档做拟合、6 份做选择，中文、代码和长文各占三分之一。每类覆盖短窗、32K 与可用的最长位置段，按文档等权累计 F64 通道均值。按预先确定的每个位置区间等量抽样。先测 μ=0、仅 K、仅 V、K+V 四种，再扫 `g′ ∈ {1/32,1/16,1/8,1/4,3/8,1/2,1,2,4}` 与拟合集 amax 的 `P99.9/448、P99.99/448、max/448`。分 K/V 单因素筛前两名，再做 2×2 交叉。g′=3/8 仅为离线工具示例。决策先看极端层错误和饱和，再看 held-out 输出误差和 NLL。正式 E1、长文、needle、LQ-R03 评测与封存集不得作标定或反复选参。

每 slot 每头报告 `raw` 直方图、零码、主动 flush 组占比、丢失能量比、饱和前能量、重建误差、注意力 TV 及输出尾差。首轮建议单 slot 主动丢失能量 >0.1% 或越界元素 >0.01% 便切回 raw 对照分析，不能将它们当作已验证质量门。标定产物含数据清单摘要、模型、adapter、实际 T、位置范围、版本、维度、浮点端序与 per-slot 偏移。全 18 个 slot 的两侧均值只需 18×2×2×256×4=73,728 B，仍应入账。

<a id="simdq"></a>

## 8. SimDQ 与 PV 的特殊风险

### 8.1 已复算的 FPMA 反例

令 r 为 E4M3 正尺度字节，m 为 E2M1 幅度编码。`r<0x1c` 时整组清零，判断点在 scale 舍入之后。0x1c 表示 0.09375，对应的名义范围为 0.09375g′ 至 448g′，真实分界受舍入中点影响。SNC 将正负零映为 1，原 ±0.5 映为 0/8，其余保留。prefold 后 s=max(0,r−28)，普通查表对 SNC 幅码 j 取 `s+[0,0,8,12,16,20,24,28][j]`，唯独 j=1 强制为零，再合并符号。这里的加减在整数编码域进行。

定义比较目标为 `RNE_E4(Sb×E2/6)`。恢复物理值还要乘 g′，不得重复乘 Sg。用配套 `bridges()` 穷举非负幅度，按 6 倍距离比较以免除法中点偏移。表内统计**码点个数**。实际误差取决于模型使用各码点的频率。

| 原始 scale 区间 | 无符号组合 | 普通 FPMA 与目标不同 | 校正表与目标不同 |
|---|---:|---:|---:|
| 0x00…0x1b | 224 | 176 | 176 |
| 0x1c…0x22 | 56 | 22 | 7 |
| 0x23…0x7e | 736 | 224 | 0 |

**校正表有明确有效域。** [TensorBridge 文档注释][tbpy] 把精确范围写在 0x23…0x7e，prepare 中允许的最小 scale 是 0x1c。两者含义不同。第一个反例为 r=28、m=1，即 Sb=0.09375、E2=0.5。理想结果 0.0078125 对应 E4M3 码 4，普通表和校正表均给 0。0x1c 到 0x22 的 7 个低幅值均需单独处理。非 flush 域 792 个组合里普通近似有 246 个差异。用真实直方图加权后才知道代价。全零组和 r=28 的预折叠尺度都可能为 0，不能仅检查折叠后的尺度判断全组为零。

**落地次序。** 保留 raw 精确实现 → 从同一 raw 现场计算目标 E4 → 现场添加 flush → 加近似表或带校正表 → 最后才写 SNC 布局。要求精确的模式在低范围走 raw fallback 或单独补表。预折叠丢掉的原始信息不能无损恢复。若采用 [半精度位放置][hod] 作为另一高速对照，`0.5×2⁻¹⁴×2⁻⁹=2⁻²⁴` 已到 half 最小次正规值，须测试 FTZ、乘法次序、正负零以及饱和。报告编译标志与设备逐码对照。

### 8.2 均值补偿只允许发生一次

对同一行的全部可见 key，减固定 μK 只造成公共 score 偏移，精确 softmax 下抵消。若在 RoPE 之前做减法，旋转会让偏移随位置变化。若按历史块变均值，跨块最大值归并也需要显式校正。两者首轮均不做。V 侧把 μV 加在最终 O/L 之后、gate 之前，每个 Q 头取所属 KV 头的 μV。长核归并、普通短核、PREQ 与非 PREQ 要有同一语义。测试常量 V、全组为零、同方向与反方向偏移。存在量化、half 概率及近似 PV 时不要声称恒等式仍逐位成立。

### 8.3 只有原 FP8 行尺度 V 才能直接折入概率

设第 i 行 `Vᵢ=vsᵢ×v8ᵢ`。保留现有 half 概率 ph。每个 split、每个 Q 头算 `zᵢ=phᵢ×vsᵢ`，`τ=max|z|/448`。若全零，直接令新贡献为 0。建议先在 FP64 做等价测试，再单独打开 E4M3 舍入。

~~~text
alpha = exp(old_max - new_max)             # 初始为 0
L     = alpha * L_old + sum(float(ph))
tmp   = dot(E4M3(z/tau), v8)               # 每个 split 的 MMA 从零开始
O     = alpha * O_old + tau * tmp
out   = merged_O / merged_L                # 如有 V 平滑，此后恢复偏移
~~~

反例脚本在不附加舍入时，正确参考和在线分段均为 3.767269。误把旧累加器一起乘 τ 得到 3.942002，误用 z 更新分母得到 1.825933。D16 的 V 随维度改变尺度，只有重建到统一 g′ 后才具备另一种可折叠形式。该路径也需单独计重建与舍入。FP8 PV 只有在独立输出误差预筛各档 ≤ 原误差的 1.50 倍、P99 未出现集中恶化且测得 PV 为主要剩余成本时才考虑开发。第一轮保持关闭。

<a id="loop"></a>

## 9. 接到循环、事务和前缀复用

### 9.1 普通模型、Loop T1、T2、T3 必须各有自己的对照

[执行计划][plan] 的循环核心为 `[12,28)`，每加一轮多 16 次访问，其中 QSA 4 个、GDN 12 个，PLE 只注入一次。原始槽位保留，额外轮次按 kind 追加，`pass_of` 是同权重层之前出现过的次数。后缀层不应被误标为最后一轮核心。T1 与 trunk 的 visit 和计划指纹可相同，例如 `76204551c81776dc`，但 adapter、scratch、图执行和跨层融合不同。不能用这个指纹单独判断两份缓存可互换。

[V22a][v22a] 的 S2–S5 短测 24/24 通过，总合同因 T3 的 32,768 成本项分配失败而 **FAIL**。[成本复跑记录][vlog] 使用 BF16 dense、NVFP4 专家、F16 KV、tmax=128。16,384 输入的 T1/T3 预填约 1.019/1.850 ms/token，解码约 9.38/15.81 ms/token。历史 OOM 无法证明 H-S + FP8 在同形状下失败。先以现有路径复核，再改一个因素。

| 层次 | 对照与候选 | 只允许得出的结论 |
|---|---|---|
| L0 | 原 V22a 严格配置，复跑短测，保留完整 runs 列表 | 原 checkpoint 与数学实现可重现 |
| L1 | H-S trunk 与 H-S T1，FP8，均 eager，同 tmax、同 capacity，再配一个启用原 graph 的 trunk | 分离 Loop 框架、融合禁用和 graph 的成本。T1 对齐前不看 T3 |
| L2 | H-S T1/T2/T3，固定 T、FP8。8K → 32K → 128K → 204,800，先小 t 再目标 t | 取得每档可运行边界与真实缺口。OOM 留下首个失败分配和高水位 |
| L3 | 每个 T 使用相同模型、权重与 t，分别比较 FP8 与单侧 / 选槽 D16 | 降位的质量和释放量。对照 OOM 时只报新增可达容量，在共同可跑长度配对测代价 |
| L4 | 固定优胜存储后，独立切换 QK 算术 | 检验 A 与 B 非线性交互。没有 L2 的同 T 对照禁止直推 |
| L5 | 通过原 [LQ-R03][r03] 能力基线后叠加格式对照 | 测真实任务是否保留循环净收益。先 agentic、代码修复，另补长文判定 |

每个 L 组记录 adapter 文件。已核对的 v2.2 `ckpt_best.json` 的 SHA-256 为 `9eb222e64ec11f3c52f11962a92b28f6b812ffbcda0e265eb9c8c91c91082ab7`，`ckpt_best.safetensors` 为 `c1c81ce74de1d82389cdc172cbd4ff01404f2877853b45532389dcbdbb0f54cc`。上线前按设备现存文件复核。换 adapter 或 T 需新校准、执行身份、基线与证据目录。

**当前 CLI 有实际能力缺口。** [qwen4-prof][prof] 支持 `--loop --passes`，却固定每次 128 行，并为 verify 保留空间，实际容量为 `align4(max(requested,输入数+decode+reps×kmax+kmax+2))`。这条命令不能复现 H16 的 tmax=4096。`qwen4-spec / xm-score / qwen4-turns / serve-qwen4` 在本提交不提供相同 Loop 通路。现阶段不能给这些命令拼上 `--loop` 声称已经可以验证。

建议单独增加研究命令 `qwen4-loop-bench`，实现时抽取 `qwen4-spec none` 的纯贪心计时函数，允许传入 `Session::new` 或 [new_looped][alloc]，lmax=1，记录第一个 token 的来源、逐步 tokens、图计数、实际容量、tmax、状态与额外显存。禁止接草稿与服务。评分另抽取按 job 行的 teacher-forced 函数，增加 loop-aware session factory 并做短序列全 logits 对照。长评分若需缩小 logits 批次，先在同配置下验证评分窗口、token 起点和归约一致，再作单独 arm。两者是 L2/L3 的交付依赖。

[图条件][graphs] 当前排除 Loop、MTP 等路径，`warm_graphs` 对 Loop 返回 0。`next_attn` 的前探在 loop / teacher 下关闭。`attach_draft`、`attach_mtp`、[checkpoint 与 rewind][checkpoint] 也有限制。首轮保持这些边界。Loop 的合成 verify / commit 测试通过仅说明状态事务正确，不能推断已接入 DFlash2、MTP、服务或图回放。

### 9.2 循环精度和真实能力的判定

[原判定器][r01] 的 S2 按每个 visit 的 teacher 强制误差除以参考层更新量，最大 ≤0.01，中位 ≤0.001。S3 逐位置 NLL 绝对差均值 ≤0.02，最大 ≤0.1，参考 top-1 间隔 ≥0.05 时不许翻转。S4 检查严格路径 stepwise 与整段 logits 的字节。S5 同时看 logits 与 NLL 的循环效应相对误差 ≤0.1。自由运行首次跳变 >0.01 且同点 teacher ≤0.001 才允许按既有规则截出干净前缀，至少 4 个位置。保留全长统计与触发点。原脚本还有 S0/S1、哈希与 runs 完整性，不得只抄四条阈值。

针对有损路径另建对照。在固定 H-S、同一 T、同一输入下比较每个候选和 FP8。对每个输出量 X 同时计算

~~~text
effect_ref = X(FP8,T) - X(FP8,T1)
effect_new = X(new,T) - X(new,T1)
distortion = norm(effect_new - effect_ref) / norm(effect_ref)
~~~

建议先用 0.10 作短测效应失真警戒线。分母近零时报告绝对误差、参考量级和置信区间，记录不可判定，不能宣称保留 90% 的循环效果。新路径固定同一 launch 划分要求可重复。对长预填与逐步执行数值不同的路径单列偏差，不能回写成原 S4 通过。若只压额外 slot，则 T1 不做压缩，依旧记录其独立运行结果。

能力复测复用 [R03][r03] 已冻结的题与采样协议，保留 stock_low、同底座、相同预算、相同种子、avg@3 与成对统计，不碰 LPW07 封存集。记录每题正确性、完成秒数、prefill、输出长度、失败类型、重复调用和提前截断。以题而非 token 为统计单位，按题重采样 10,000 次，配对报告 T 对 T1、候选 T 对 FP8 T、两种循环净增量的差。建议在立项时冻结允许的能力损失，例如下界不低于 −1 个百分点，样本不足则维持研究状态。即便 token/s 下降，若更短输出提高了同题完成率和耗时，照实报告。单次 leaderboard 分数不给出上线结论。

### 9.3 事务与恢复的硬约束

[verify 和 commit][txn] 的输入是 anchor 加 k 个草稿，接受其中 j 个后边界为 `start+1+j`。bonus 或改写 token 属于下一次输入。全部接受可保留现状，部分接受需恢复 GDN/PLE，并走 Replay 或 StateOnly。KV 的已提交前缀不可被未来写入重编码，拒绝的未提交字节允许留在缓存中，但随后不可被访问。indexer 的未满块原始尾行必须精确恢复。

| 事件 | 正确动作 | 故障注入与期望 |
|---|---|---|
| verify 开始 | 冻结起点、plan、状态身份、pass、calib，检查剩余容量，未关闭的事务拒绝重入 | 多提交一行、重复 commit、超长输入均须失败 |
| 部分接受 | 对每个 slot 恢复 GDN、PLE、卷积、索引尾和可见边界，分别验证两种 commit 模式 | 跳过任一额外 pass、漏掉 PLE 历史、改写旧 V scale，测试必须能捕获 |
| rollback | 恢复原边界，换一个不同后缀继续，相同 launch 顺序重放 | 给拒绝行填入毒值，后续输出和 prefix 摘要不得改变 |
| checkpoint / rewind | 普通模型沿用原边界，检查 owner、generation、reset、prefix 摘要、状态与执行身份，保存当前未满块 0–3 行 | 另一 session、另一 T、过期 ticket、不同 μ/g′、不同字节布局均拒绝，不能先写后验 |
| reset / 错误恢复 | 使旧 ticket、图引用及未完成事务失效。SNC 清空遵守零码。部分写失败按现有 poisoned 语义隔离 | 故障后不得继续读旧缓存。销毁并冷建已知兼容 session，验证再次运行 |

原 checkpoint 是同一运行上下文的恢复点，借用已存在的前缀 KV 与完整 block key。owner、摘要、策略身份是拟补强部分。StateTier 的冷恢复若不能同时证明这些数据存在且一致，直接冷算。不得将 GDN 快照当作完整会话。任何接口尚不支持的组合都要有“明确拒绝”测试。

<a id="tasks"></a>

## 10. 拆成可独立回退的开发任务

以下编号仅用于本文内部，均未新增台账行。工期为一名熟悉 Rust/CUDA 工程师的初估，不含排队、正式复测与外部依赖。按有益路径择支，不建议一次立完。

| 顺序 | 前置 | 可评审的单项交付 | 进入下一步的条件 | 人日 |
|---|---|---|---|---:|
| 01 | 只读基线 | 固定版本与资产清单，独立 runner，原始样本 schema，离线断言 | 刻意改一个输入、一个 token 和一个回执字段，三者均能被拒绝 | 0.5–1 |
| 02 | 01 | 分派计数、分阶段时间线、部署与新构建的空改动对照 | 查清覆盖率与成本，若可达净收益小于 2% 且无独立理由，速度线停止 | 1–2 |
| 03 | 02 | 两遍捕获、紧凑与原位回放，E4 与 INT8 单因素预筛 | 旧路能重放，至少一候选通过 4.2，Amdahl 账能闭合 | 2–3 |
| 04 | 03 | 胜出者的 warp 微核、自测与旧路 fallback。独立 Q 打包 | 真实行主核含准备、归并的中位延迟减少 ≥15%，无错读、错位或退化尾部 | 2–4 |
| 05 | 04 | 接入预填分派与报告，至多再做一次有归因的改进 | 关闭时无回归。长预填建议净省 ≥2%，全套门通过才可提议部署 | 1–3 |
| 06 | 普通模型到达既定节点 | 循环纯贪心 bench、评分适配、同配置 FP8 容量图 | 区分 OOM 来源。若剩余问题只在 logits 或 scratch，退回对应任务 | 2–4 |
| 07 | 06 有真实缺口 | 离线 D16 编码、标定、选槽与误差分析，固定标定资产 | 容量算得过来，留出浮动预算，最小改动组合通过留出集 | 2–3 |
| 08 | 07 | QsaKv、memory、精确 writer 与全形状 reader，复用原归并 | 逐位编码、字节账、故障注入及同 T 的质量门全部通过 | 3–5 |
| 09 | 08 | 优化主要慢点，先单侧，必要时加入低尺度 fallback 和 SimDQ | 同 T 的内存、质量、耗时及完整事务均过，不以压缩率替代峰值 | 3–6 |
| 10 | 05 与 09 独立成立 | FP8 和 D16 各自配旧 QK、新 QK 形成 2×2，PV 仍固定 | 同时启用确有增益才保留。优先删除没有独立价值的分支 | 1–2 |
| 11 | 独立 PV 证据 | 只在 B2 后或 FP8 路径瓶颈成立时研究 PV | 先过单独数值门，再重新申请评测，不能并入 04 | 待估 |

**03 的关键取舍。** 若 A-F 和 A-I 均通过精度门，只先为预测含转换成本更低者做微核。成本差 <5% 时优先选结构简单、直接消费缓存且尾差更小者。若首选失败，最多再给另一个有独立证据的候选一次机会。每项修正遵守原实验室的两轮上限。

**分开验收速度与容量。** 速度线以 G1–G10 为必要条件，长期维护一条新数值路径另建议要求长预填至少省 2% 且第二个独立窗口同向。只达到原 G9 的 1% 时记录历史合同口径与维护收益判断两列。若预估 ≥3% 则按 Q4-16 的规则实测或交代阻断原因。容量研究建议在同 T 同形状下，最差可用显存改善达到理论差额的 80% 且满足预先写明的缺口和额外安全余量，共同可跑长度的 prefill 与 decode 回退各 ≤3%。若目标是达到 4 GiB 余量则仍须直接测得 ≥4,096 MiB。仅容量成功不能替代普通模型 G9，也不能自动用于当前容量达标。

<a id="gates"></a>

## 11. 验收合同和失败判定

### 11.1 普通 Qwen4

冻结候选前先选“逐位布局变更”或“数值变更”。[P10][gate] 给出逐位门，[P9][p9] 给出数值变更的复现性门。试验可复用其框架，新数值候选必须有独立合同和版本，不能标作 P10 再次通过。

| 门 | 输入与比较 | 必要判定 |
|---|---|---|
| G1 | E1 对固定 M2a 的 E_k，283 项 8 组。另列对 h16 的配对差值 | pooled NLL 比值双侧 95% 区间的上界 ≤1.020，最大组点估计 ≤1.030。历史点 1.00627，上界 1.00870，最大组 1.02344 |
| G2 | N_k 与 N200_k，t17 长度 8192、16384、32768、65536、126976、200704 | 六个唯一分桶各 ≤1.040，逐项与 h16 并报。不可换成均值或沿用已废止的旧建议 |
| G3 | 服务 h16r 候选，ctx=206848。32,768、65,536、131,072、204,800。single 深度 .1/.25/.5/.75/.9，vt 深度 .5/.9 | 28/28 found，并补查 28/28 fit_ok、键与组合唯一。原脚本汇总 found，补查 fit 是本方案的证据完整性要求 |
| G4 | 清空继承的 ASTRAL 开关执行原 selftest，再单独跑候选测试 | 原 P10 461/461 仅为历史值。当前应跑齐全部注册用例并有新增路径命中。零用例、漏测与故障负控未触发均不合格 |
| G5 | h16ad 与候选各预热，S 的 a1/a2/a3/l 各生成 192，L=204800 生成 256，两轮交替 | 候选 10/10 都须与自身 plain 贪心序列逐 token 相同，预热也检查。不能只比较日志一行 |
| G6 | 两次 L 分别用设备 total−end_used 和整次外部峰值的剩余量 | 每次两者均 ≥4,096 MiB。历史分别 4,158.5、4,612。原脚本外部用 24,564 MiB，复测先核对机器 total，不同则保留差异原因和双口径 |
| G7 | 32,768、131,072、204,800 各三轮，取真实哈希和完整 64 token | 布局变更要求 9 对跨臂同时一致。数值变更按 P9 同臂三次一致，基线也做同臂检查。跨臂差异另报 |
| G8a | 10 次 spec 合计 decode_ms / 合计轮数，不平均十个比值 | 相对同二进制对照 ≤1.02。另报接受长度、轮次分布与 ms/最终 token，防止轮数增多掩盖回退 |
| G8b | 每个 G9 长度三轮的 `decode_ms/63` 中位数 | 每档分别 ≤1.02 倍 |
| G8c | 两次 204,800 的 spec 预填和解码时间合计 | ≤ 对照合计 |
| G9 | h16 plain 与候选，三档同 C，三轮 AB / BA / AB，按各臂中位数相除 | 短、中 ≤1.00，长 ≤0.99。额外维护门单列。绝不能用单次最快值 |
| G10 | `4097,4105,8001` 与 `4099,4107,8003`，C=8192，t=128，生成 200 | 各三轮路径均为 cold、rewind、rewind，且各轮同 launch 重放逐位一致。与冷重算差异另报 |

[评分脚本][nll] 用条目 NLL 求和之比，按条目配对重采样 2,000 次，seed=17。其解析使用字典和交集，因此在调用之前先验证输入输出 item 集合完全一致、无重复、无空值、窗口摘要和 first_scored_byte 相等、token 序列及计数匹配、各条 NLL 有限。原 P10 的 XM 标签含 P0，实验身份同时记录实际 arm 环境、专家分片与运行时 dense/kv 字段。不能因为标签相同就声称模型参数一致。

**G10 的判读。** [P10 运行日志][status] 中两组最后一轮即使 replay bitwise 为真，相对冷重算也分别只有 43/200 和 166/200 个 token 一致。变更验收时保留冷算首 token KL、全段一致率、首分叉点和增量耗时。相同 launch 的严格复现与改变分块后的冷算数值接近程度必须分别签收。

**计时纪律。** 无插桩正式结果与 nsys / ncu / sanitizer 分目录。记录每轮顺序、温度、时钟、功耗、显存、GPU UUID、驱动与其他进程状态。两个二进制或两个 arm 顺序交错。若时钟或背景工作明显改变，整对标记无效并保留原始输出。建议在新合同预先规定每档对照三轮极差超过中位数 2% 则补独立窗口，不能事后删除慢轮。三轮复刻正式门，研究结论再用独立窗口检查一致性。

### 11.2 必须能失败的测试

| 领域 | 正例 | 负例或边界 |
|---|---|---|
| D16 编码 | 127 个正有效 scale 码 × 16 nibble，所有 E2 中点用前一浮点、正中点、后一浮点，正负零与极值 | 0x7f、非正 g′、NaN / Inf、交换高低 nibble、把 0x11 改零、scale 偏移 1 |
| MMA 与归并 | lane one-hot、每头不同 sq、行号写入 K、相同 logits、首末 split 峰值交替 | 把 u 当输出头、保留旧 K 置换、仅某 16 维用错 scale、空槽读取毒值、旧 O 多乘 τ |
| 因果与索引 | p=0/1/2/3/4、63/64、2047…2051、204799、C−1。非连续保留块、完整块加 1/2/3 尾 | 越界、重复块、遗漏末块、乱改归并顺序、raw ring 绕回、pos 重复叠加 r0 |
| 启动形状 | n=1/2/4/7/8/9/15/16/17/31/32/63/64/127/128，外层再测 129/136/137/144/145/255/256/4095/4096 | 长核实际零调用、禁止的短尾进入新核、work 少一行、NS=1 或未支持的维度 |
| 事务 | k=1…7、j=0…k，加 rollback，Replay 和 StateOnly，跨四行边界，T2/T3 额外 pass | 提交拒绝行、跳过 GDN/PLE/额外 pass、错误行复写、失效 ticket、重复 reset |
| 生命周期 | 多次加载卸载、eager/graph、默认开关关闭、PREQ 两种 gate、冷建与重复运行 | capture 失败、分配失败、policy 身份不一致、部分写后继续、混用 F16 MTP 和 trunk D16 |
| 检查器 | 18 份真实 plain 回执，正例和故意慢于门限的反例 | 少一轮、空 hash、NaN、0 步、短 tokens、重复键、错 ledger、哈希一致但候选从未发射 |

设备层先用专用小形状测试程序跑 memcheck、racecheck、synccheck、initcheck。工具不可用时列明缺项，不能用 host 通过补签。数值有损路径对照 CPU 指定运算顺序、实际设备参考与整模质量三者，逐位布局改动才允许要求跨臂全等。若故障注入无效，应先修测试，再讨论候选。

<a id="run"></a>

## 12. 执行手册

### 12.1 现在可以运行的离线部分

解压配套 ZIP 后进入 `kvkit`。只依赖 Python 标准库，已在 Python 3.12 测试。以下命令不会连接 GPU、启动服务或读取模型。

~~~bash
sha256sum -c SHA256SUMS
python3 -B -m unittest -v
python3 -B kv_lab.py > math.local.json
python3 -B kv_lab.py --capacity 206848 --tmax 4096 --passes 3
python3 -B kv_lab.py --capacity 16436 --tmax 128 --passes 3 --record-rows 8 --snapshot
python3 -B probe_row.py --example > row.local.json
python3 -B probe_row.py row.local.json
~~~

已运行 **19 项 CPU 测试**。其中 [历史 trunk][cb]、[T1][ct1]、[T3][ct3] 的九项状态逐项比较 planned 和 allocated。输入 16,384、实际 C=16,436、t=128、lmax=8、含快照与记录的 F16 配置，trunk/T1 为 504,859,136 B，T3 为 906,381,824 B，均与回执相等。T2 的 705,620,480 B 是公式预测。主动故障测试使用合成 JSON，不算额外真实回执。`evidence/synthetic.json` 来自正弦合成向量，不代表模型表现。

`probe_row.py` 每次接收一个 query 头及其 KV 头。`q` 为旋转后的 256 个值，`k/v` 依 `rows` 排列，每行 256 维，`pos` 为零基绝对位置，`kept` 是块序，`gk/gv` 是 g′。原 FP8 cache 仿照 `prep8` 先用 FP32 的 448/amax 乘输入，另存 amax/448。该工具从输入重算，不复现架构相关 fast-math、MMA、split 归并、完整层传播或实际设备码字，首轮无均值平滑。适用于预筛和验证序号，后续需接入原始设备缓存导出。禁止把合成输出填入性能或能力表。

### 12.2 实验室准备与构建

以下示例仅供未来获准的独立实验窗口使用，本次未执行。遵守 [项目执行合同][rules]、[driver_guard][guard]、[lab_window][window]。所有源码、资产、构建和输出放在 `$LAB` 内的独立目录。不得覆盖现有树，不用 apt，不改驱动、NCU 权限、电源、时钟、systemd 或生产目录。每个安装或构建前后查 guard，风险码 3 立即停止。生产忙时不进窗口。生产停启只经 lab_window，单 GPU 串行，不能与原队列并行。原 P10 脚本含路径固定、fetch、precheck 与构建逻辑，**不要 source 或原样执行**。

下面是独立 Bash 构建步骤。先由现有实验流程提供已审核的 `SRC`、`TOOLS`、`FC`、`KIT` 和唯一 `RUN`，分别指向独立引擎树、实验室 tools 目录、完整提交、解压目录和新运行目录。先通过仓库既有 safe_io 时段检查，禁在正式计时期间构建。缺少任何前置直接中止，不自动安装依赖。

~~~bash
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
: "${SRC:?}" "${TOOLS:?}" "${FC:?}" "${KIT:?}" "${RUN:?}"
test "$(git -C "$SRC" rev-parse HEAD)" = "$FC"
test -z "$(git -C "$SRC" status --porcelain)"
test -x "$LAB/toolchains/cuda-12.8/bin/nvcc"
test -f "$LAB/evidence/driver-baseline.txt"
test ! -e "$RUN"
mkdir "$RUN"
export CUDA_PATH="$LAB/toolchains/cuda-12.8"
export NVCC="$CUDA_PATH/bin/nvcc" ASTRAL_CUDA_ARCHS=89
export PATH="$CUDA_PATH/bin:$PATH" CARGO_TARGET_DIR="$RUN/target"
guard_kv_build() {
  bash "$TOOLS/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt"
}
guard_kv_build > "$RUN/guard_before.log" 2>&1
trap 'rc=$?; trap - EXIT; guard_kv_build > "$RUN/guard_after.log" 2>&1 || exit 3; exit "$rc"' EXIT
cd "$SRC"
"$NVCC" --version > "$RUN/nvcc.txt"
cargo build --release -j 2 -p astral-cli > "$RUN/build.log" 2>&1
F="$CARGO_TARGET_DIR/release/astral"
test -x "$F"
sha256sum "$F" > "$RUN/binary.sha256"
find "$CARGO_TARGET_DIR/release/build" -path '*/out/qwen4.fatbin' > "$RUN/fatbins.txt"
test "$(wc -l < "$RUN/fatbins.txt")" -eq 1
FB=$(cat "$RUN/fatbins.txt")
cuobjdump --dump-resource-usage "$FB" > "$RUN/resources.txt"
cuobjdump --dump-sass "$FB" > "$RUN/qwen4.sass"
grep -Eq 'sm_89|SM89' "$RUN/qwen4.sass"
~~~

[build.rs][build] 默认目标为 80，缺 nvcc 时 host 仍可能生成空 kernel 表。发射证据需同时具备目标 fatbin、符号对应的 SASS 片段与运行期真实调用。仅对符号范围查找目标 QMMA 或 IMMA，不能用同一 fatbin 的其他核命中充数。补齐 fmt、clippy、仓库已有 host 测试和诊断增量，逐步执行前后 guard。保留完整构建日志与实际工具链。

### 12.3 当前 CLI 的设备侧命令模板

建立独立的任务脚本，经 `bash "$TOOLS/lab_window.sh" <1至90的分钟数> <已审核脚本>` 调用。分拆超出窗口或风险较大的任务，执行完成检查恢复状态。既有 P10 STATUS 显示历史全程约 53 分钟，含 E1 约 18 分钟，仅作估时。不要把带插桩整套、正式对照和不同 T 强行塞进一个窗口。以下代码块为任务脚本内部片段，不会自行执行窗口审批、峰值采样与 G1–G10 全部步骤。

~~~bash
set -euo pipefail
source "$HOME/inkling-lab-v3/env.sh"
: "${KIT:?}" "${RUN:?}"
F="$RUN/target/release/astral"
M="$MODELS/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac"
D="$MODELS/qwen4/radixark-qwen4-35b-a3b-dflash2@cb9d9b2"
IQ="$MODELS/qwen4/ista-gsq-rco-gguf@44ffdcf/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"
QG="$LAB/runs/queue_20261207g"
E7="$LAB/runs/queue_20261207e"
LQ="$LAB/dl_lq_v22"
test -x "$F" && test -d "$M" && test -r "$IQ" || exit 2
sha256sum -c "$RUN/binary.sha256"
for v in $(compgen -v ASTRAL_ || true); do unset "$v"; done
python3 -B "$KIT/arm_env.py" h16 "$IQ" > "$RUN/h16.env"
source "$RUN/h16.env"
mkdir "$RUN/plain"
"$F" qwen4-spec "$M" none "$RUN/plain/T_doc_204800_h16_1" \
  --n 64 --capacity 206848 --tmax 4096 @"$QG/doc_204800.ids"
~~~

`h16_arms.json` 来自 [原脚本 L37–61][arms] 的变量展开，后赋值覆盖前赋值，IQ 使用实际路径。`arm_env.py` 只打印赋值，不清理继承环境。每个 arm 都在新子进程清空所有 ASTRAL 开关，再加载自己的环境，避免上一臂的 REUSE、DRAFT、ARENA 或研究参数泄漏。只加载已核验摘要的本地脚本。脚本执行前要核对两分片、模型、tokenizer、草稿、adapter、输入和评分文件的完整 SHA-256。引擎 `read_ids` 会过滤解析失败的词，独立验证 token 数、每个 token 范围和文件摘要，运行后复核 JSON.ids。

其余可复用的命令如下。分别在相应环境与独立输出路径运行，不要在同一进程连续套用多组开关。

~~~bash
# h16ad 温机与 204,800 长文
"$F" qwen4-spec "$M" "$D" "$RUN/warm_ad" --n 192 --tmax 4096 @"$QG/a1.ids"
"$F" qwen4-spec "$M" "$D" "$RUN/L_ad_1" --n 256 --capacity 206848 --tmax 4096 @"$QG/doc_204800.ids"

# h16，同一 launch 划分下的恢复测试
"$F" qwen4-turns "$M" none "$RUN/R_m1" --turns 4097,4105,8001 --capacity 8192 --tmax 128 --n 200 @"$QG/doc_32768.ids"
"$F" qwen4-turns "$M" none "$RUN/R_m3" --turns 4099,4107,8003 --capacity 8192 --tmax 128 --n 200 @"$QG/doc_32768.ids"

# 仅在已完成适配器、资产与可用容量检查的 Loop 研究环境中运行
"$F" qwen4-txn "$M" "$RUN/txn_t3" --capacity 8192 --kmax 7 --tail 64 \
  --arms txn,gdn,ple,replay,overrun,hist,pass --loop "$LQ" --passes 3 --state-commit @"$QG/l.ids"
"$F" qwen4-prof "$M" "$RUN/prof_t3" --capacity 32768 --decode 32 --reps 1 \
  --loop "$LQ" --passes 3 @"$QG/doc_32768.ids"
~~~

`pass` 负控只用于有额外轮次的 T2/T3。另跑无 `--state-commit` 的 `txn,gdn,ple,replay,pass`。输入实际长度决定真实 capacity，CLI 可能向上扩容。prof_t3 是历史成本路径的命令形状，须先在更小输入和可控配置测出余量，已知历史严格配置该档会 OOM，不为复现失败盲目启动。

G1、G2 复用 [P10 L66–75][scoregate] 的 XM 各字段、jobs 与 [比较脚本][nll]，替换为本次完整 FC、二进制与资产摘要。G3 复用 [针测脚本段][needle] 的输入、键生成和启动参数，独占空闲实验端口，额外检查 fit_ok。G4 旧自测与候选专用入口分开。G5–G9 按 [原始轮序][timing] 生成任务表。各正式运行均保存 rc、stdout、stderr、GPU 采样和时间戳。监控用独立进程按 GPU UUID 采集 total/used/free，长文每 100 ms、服务每 200 ms，记录采样中断与进程收尾，短暂峰值以分配钩子补充。每次任务退出都要验证 guard 和生产恢复记录。

### 12.4 配套的 G7、G8b、G9 离线检查

只接受普通 FP8 cache、h16 plain，固定 18 个文件，格式为 `T_doc_<32768|131072|204800>_<h16|cand>_<1|2|3>.json`。文件名为 `qwen4-spec` 输出前缀加 `.json`，cand 是研究任务标签。先产出真实的候选命中证据再跑检查。当前引擎没有新增候选，不得把 h16 文件复制成 cand。

~~~bash
# 实际运行只选已预先声明的一个模式
python3 -B "$KIT/check_plain.py" "$RUN/plain" --mode numeric
# 对纯布局合同使用 --mode layout
~~~

返回 0 仅表示离线子集满足条件，1 为子集未过，2 为回执不完整或无效。检查器比较完整 tokens、哈希、状态账、形状、模型路径、专家类型、plan 和耗时。它无法凭 JSON 证明二进制、环境、样本内容、实际 symbol、温度和 GPU 身份，也不检查 G1–6、G8a/c 或 G10。变更 KV 编码或新增持久账项后，先按新 schema 编写检查器及已知失败样本，不准放宽旧版检查器使其接受新格式。

<a id="rollback"></a>

## 13. 签收、回退和下一步决策

### 13.1 每批最少保留的文件

| 路径建议 | 必含内容 |
|---|---|
| `contract.json`、`inputs.sha256` | 冻结日期、唯一变更、证据级别、对照、阈值、停止条件、样本清单、顺序、重复数、单位 |
| `build/` | git 完整 SHA、干净状态、工具链、所有构建标志、二进制与 fatbin 摘要、SASS、资源、host 测试、guard |
| `runtime/` | GPU UUID、驱动、可用总显存、实际解析配置、图命中、symbol 计数、VMM 与 ledger、标定摘要 |
| `raw/<arm>/<length>/<round>/` | 完整命令和非敏感环境、原始 JSON、.log、.mem、rc、窗口记录。外部摘要不代替原件 |
| `quality/`、`perf/` | 指标分布、极端样本、首次分歧位置、分阶段时延、同档原始轮次、bootstrap 代码和种子 |
| `verdict.json`、`decision.md` | 每门值、证据路径、阻断原因、回退演练、下一步只改哪一项。签收时列所有缺失项 |

正式状态沿用 `NOT_RUN / RUNNING / PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED`。上文 INVALID、INCONCLUSIVE 和 NO_GO 是原因标签。证据不全对应 BLOCKED，正确性不合格对应 FAIL，收益不足对应 NO_BENEFIT，尚不具备前置的后续候选维持 NOT_RUN 或 DEFERRED。不得合并历史证据与新候选结果。需要向主台账回写时再按 [项目合同][rules] 更新来源、回执与包清单。

### 13.2 回退演练

1. 新命令、内核、持久格式和策略文件全部按默认关闭设计。试验结束关掉新增开关。A 线核对旧分派与部署对照的 9 个哈希和 64 个 token，核对内存、图和旧服务路径。
2. B 线出现格式、标定或恢复身份不一致时，拒绝复用并销毁候选 session、图和 ticket，按原 FP8 冷重建。验证同样 prompt 的 greedy 结果，故障日志与样本保留。不得原地重解释缓存或只换函数指针。
3. 若候选未启用仍影响部署对照，停止发布评估。优先保留 `bf4e98e1` 的 h16br，二级退点为 `b18bff70` 的 h15br。服务与二进制切换属于独立部署操作，本方案不触发。
4. 候选只有在签收记录同时列出正确性、性能、可用容量、长上下文与恢复成本后才值得进入集成评审。若只有显存收益，则明确标注允许的模型、固定 T、输入、工作区和质量边界。

### 13.3 交给下一位开发者的第一个任务

先按 01–03 建立 h16 的真实回放数据。第一份评审只需要三张结果表，分别是各阶段对端到端的可替换时间、FP8 与 INT8 的同输入误差、普通与 Loop 在相同口径下的显存预算及待测缺口。Loop 的真实测量仍按既定里程碑启动。若读核收益不足，就把完整时间线交还 Q4-16。若容量问题主要在 scratch，就推进已有 alias 工作。只有当实测显示 D16 能解决其他手段无法覆盖的具体缺口时才改 writer、reader 和事务路径。

---

### 证据索引

- [引擎固定快照][engine] · [部署快照][deployed] · [台账与任务][lab] · [P10 判决][verdict] · [V22a 复跑][coststatus]。私有仓库链接需具备现有访问权限。
- [BiTonic v1][bitonic] · [kv4-hopper 论文 v3][paperh] · [TensorBridge 实现][tb] · [kv4-hopper 实现][hopper] · [PTX 12.8.1][ptx] · [NVIDIA Ada 白皮书][ada]。
- 相关代码链接均锁定到审查的提交。行号用于定位。若后续工程基线改变，先按符号重新查找并对旧路径重跑 A/A，再冻结新候选合同。

[engine]: https://github.com/lkyprogramer/inkling-4090-engine/tree/d70916454382769ae10ed1340d2209e8ddc7e205
[deployed]: https://github.com/lkyprogramer/inkling-4090-engine/tree/bf4e98e1ac1f476fd9e3cf6872c881cc1a0b7595
[lab]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[status]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p10_gate/STATUS
[verdict]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p10_gate/verdict.txt
[gate]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_p10_gate.sh
[p9]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_p9_gate.sh
[tb]: https://github.com/CLab-HKUST-GZ/atc26-tensorbridge/tree/c76da71fc17b5672bbd99ece6f15f8ab8bf3710f
[hopper]: https://github.com/thomaszhang2661/kv4-hopper/tree/7b52bc09b6fa2f47f646a7de6c24058b23d1c169
[v22a]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_v22a_20261210/v22a.json
[r01]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/lq_r01_check.py#L212-L284
[nll]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_nll_compare.py
[rules]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/AGENTS.md
[guard]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/driver_guard.sh
[window]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/lab_window.sh
[coststatus]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_v22a_20261210/cost/STATUS
[cb]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_v22a_20261210/cost/P_b_16384.json
[ct1]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_v22a_20261210/cost/P_t1_16384.json
[ct3]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/results/lq_v22a_20261210/cost/P_t3_16384.json
[capacity]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L1601
[order]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L1231-L1246
[converge]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2199-L2210
[history]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2169-L2193
[k22]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L379-L386
[vlog]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2088-L2090
[r03]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2776
[arms]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_p10_gate.sh#L37-L61
[needle]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_p10_gate.sh#L93-L113
[timing]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_p10_gate.sh#L76-L92
[scoregate]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/tools/q4/q4_p10_gate.sh#L66-L75
[plan]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/plan.rs#L189-L246
[alloc]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L1504-L1591
[kv]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L719-L755
[memory]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/memory.rs#L271-L309
[profiles]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/memory.rs#L74-L94
[state]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L2044-L2089
[scratch]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L1591-L1673
[cli]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/cli/src/main.rs#L1356-L1430
[api]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/api/src/lib.rs
[self]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/testing/src/selftest.rs
[build]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/kernels-src/build.rs
[prof]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/cli/src/main.rs#L911-L1045
[graphs]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L2710-L2723
[checkpoint]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L1836-L1941
[txn]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L2135-L2205
[prep]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/kernels-src/cu/qwen4.cu#L977-L1019
[calls]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L3302-L3343
[ref]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/qsa_ref.rs#L105-L135
[wrap]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/kernels/src/qwen4.rs#L1253-L1353
[g1u]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/kernels-src/cu/qwen4.cu#L2156-L2398
[visit]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/model/src/qwen4/session.rs#L2875-L2915
[hi8]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d70916454382769ae10ed1340d2209e8ddc7e205/crates/kernels-src/cu/inkling.cu#L2384
[tbpy]: https://github.com/CLab-HKUST-GZ/atc26-tensorbridge/blob/c76da71fc17b5672bbd99ece6f15f8ab8bf3710f/tensorbridge/quant/nvfp4.py#L61-L140
[tbf]: https://github.com/CLab-HKUST-GZ/atc26-tensorbridge/blob/c76da71fc17b5672bbd99ece6f15f8ab8bf3710f/tensorbridge/include/tensorbridge/dequant/fpma.cuh#L28-L53
[hof]: https://github.com/thomaszhang2661/kv4-hopper/blob/7b52bc09b6fa2f47f646a7de6c24058b23d1c169/kv4_hopper/formats.py#L165-L240
[hod]: https://github.com/thomaszhang2661/kv4-hopper/blob/7b52bc09b6fa2f47f646a7de6c24058b23d1c169/kv4_hopper/cuda/decode_fp4.cu
[hos]: https://github.com/thomaszhang2661/kv4-hopper/blob/7b52bc09b6fa2f47f646a7de6c24058b23d1c169/kv4_hopper/cuda/store_fp4.cu#L27-L40
[ho8]: https://github.com/thomaszhang2661/kv4-hopper/blob/7b52bc09b6fa2f47f646a7de6c24058b23d1c169/kv4_hopper/cuda/decode_fp4_k8.cu#L7-L26
[bitonic]: https://arxiv.org/html/2612.13790v1
[paperh]: https://arxiv.org/html/2611.30027v3
[ptx]: https://docs.nvidia.com/cuda/archive/12.8.1/parallel-thread-execution/index.html#warp-level-matrix-instructions-mma
[frag]: https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#warp-level-matrix-fragment-mma-16832
[ada]: https://images.nvidia.com/aem-dam/Solutions/geforce/ada/nvidia-ada-gpu-architecture.pdf#page=30
[early]: https://github.com/lkyprogramer/CodexGame/blob/23875ae13a52e3e95e9008db6e64635bb8824ecd/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L1458
