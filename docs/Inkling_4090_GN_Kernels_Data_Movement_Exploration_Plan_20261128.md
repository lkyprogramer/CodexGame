# Inkling 4090 基于 gn-kernels 的数据搬运后续探索方案

> **面向执行代理：**按本文任务逐项推进，可采用 superpowers:subagent-driven-development 或 superpowers:executing-plans；同一张 GPU 上的实验串行。本文交付研究结论与实施规格，所有新增 GPU 实验均为 **NOT_RUN**。
>
> **Goal：**在现有 Inkling 专用 Rust + CUDA 引擎上，识别并削减 T45 默认路径中可证明多余的数据搬运、缓存污染和地址指令，同时保持当前模型、算术及推测解码契约。
>
> **Architecture：**沿用现有 NVCC fatbin、CUDA Graph、量化 SoA 和分组专家路径；以真实运行产物建立 SASS 与性能证据，再执行两项具体的搬运实验。小热点 L2、流水线和 tile 改造接入已有任务，不另建通用内核平台。
>
> **Tech Stack：**RTX 4090 24GB / SM89；现有 Rust 1.100、用户目录 CUDA 12.8.1 工具链；NVCC / cuobjdump / nvdisasm / Nsight Systems / Nsight Compute；Python 离线判定。
>
> **Spec：**本文第 1—8 节定义设计、范围和数值契约；第 9—15 节定义执行、接口、实验与停止条件。项目正式任务及阈值仍以固定版本的 07_tasks.md、05_validation.md 和最新用户授权为准。
>
> **研究截点：**2026-11-28，北京时间；版本 1.0。本次完成源码、已有计划及一手硬件文档审查，没有新的 4090 编译、SASS 实物采集或性能实测。

## 阅读导航

- 先读第 1—3 节：结论、最新状态、去重。
- 要判断是否值得投入，读第 4—8 节：实际切口及硬件边界。
- 要交给 AI 执行，读第 9—15 节：任务、接口、命令、验收与停止条件。
- 第 16 节给出可直接交接的执行说明；第 17 节是固定版本来源。

## 全局约束

1. 现有剩余主线保持 **T44 → K15 → K13 → K14 → T47**。本文编号 DM-00 至 DM-04 只是独立附录的工作包，不抢占 T/K 编号，不自动重开 K12。
2. 先固定本轮基线。参考快照是引擎 d1f4012、实验室 f8fbadded；若开始执行时主线已经变化，先记录差异并重建当前基线，禁止把新候选与旧二进制混测。
3. 研究首先限定 A1、R=3、SM89、当前 FP16 KV 和现有量化布局；新 KV 格式、权重量化、模型结构或累加算法进入已有相应任务。
4. 本文搬运候选要求有效输出、状态及 T45 等价关系保持逐位一致。跨引擎 G2、num-3、num-4L 沿用现有冻结口径，不能用原有容差替本轮搬运差异免责。
5. 不改驱动、不安装系统包、不改 GPU 时钟/功耗上限、不清系统 page cache。构建前后执行现有 driver_guard；性能计数器权限不足时记缺项，不改驱动配置。
6. 生产状态按最新授权处理。固定 runbook 记录自 2026-11-26 起 Strata 保持停止，直接执行 GPU 任务；不要机械调用会自动恢复服务的 lab_window.sh。若后续授权变化，以最新状态为准。
7. 状态只使用 **NOT_RUN / RUNNING / PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED**。证据不全不能标 PASS；每项最多两轮有 profiler 或数据依据的修正。
8. 本次仅交付独立方案，不实施引擎修改，不推送仓库，不运行远端 GPU 任务。[P01][P02][P03]

## 审阅重点

| 最容易出错的条件 | 必须出现的行为 | 所属任务 |
|---|---|---|
| 日志为空、少一个 slot、长度不符、子脚本失败 | 验收拒绝，不能被最后一个成功命令覆盖 | DM-00 |
| T45 单行与多行、Graph 与 eager、推测拒绝后继续生成 | 相同输入状态得到相同有效结果，所有生产路径均命中候选或明确回退 | DM-00、DM-01、DM-04 |
| count 恰在 8 行边界、pipeline stage 回绕 | 只跳过从未被消费的 B 行，保留末组 remap 和同步 | DM-02 |
| 大基址、最大 expert、局部乘法溢出 | 全局地址不截断；有界局部索引失效时安全拒绝或走原路径 | DM-03 |
| 缓存预热被 profiler 改写、实际 kernel 未命中 | 分开归因和端到端计时，身份不匹配的证据不参加结论 | DM-00、DM-04 |

---

## 1. 结论与投入建议

**值得做，但规模应收窄为“两个源码明确的实验，加一项条件性地址审计”。**

上一轮把“循环感知 L2、小 batch 无效搬运、SASS 审计”并列为 P0，缺少对最新实现和计划的核对。现在需要修正：

- 小热点 L2 保留已在 Gemini KV 补充 §12.1 中，且被明确列为低优先级条件性实验。
- 多级 cp.async、短 prefill 专家 tile、量化 SoA、CUDA Graph、GPU 专家分组都已有代码或正式任务。
- K12 的一次加载改造已导致性能下降，另一分 K 改造仅改善约 1.6%，均已结案。
- T45 已改变 decode 的实际内核。T42 的旧热点百分比不能当作当前基线。
- 真正可新增的价值是：把优化对象精确到当前实际执行的加载指令和被消费的数据集合，并建立不会假通过的验收链。[P02][P04][P05][E01][E02]

### 1.1 推荐保留的工作

| 工作包 | 具体问题 | 初始优先级 | 与旧计划关系 |
|---|---|---|---|
| DM-00 | 真实 T45 默认路径、fatbin/SASS 身份、严格判定与热点复测 | 本方案前置 | 补 T42/T45 的新基线和证据，不重跑全部历史研究 |
| DM-01 | T45 grouped 路径的 qs 权重与 aux/scale 是否互相污染缓存 | 首选窄实验，须通过热点筛选 | 对已有 L2 研究补 per-instruction 归因，不复活 K12 宽加载 |
| DM-02 | prefill mma3 是否仍搬运计算不会读取的 B 行 | 挂在 K13 实施窗口 | K10/K13 的具体实现细化，不创建同名新方向 |
| DM-03 | 是否仍有可消除的局部地址生成或重复元数据指令 | 条件性 | 先看 SASS，已经合理则直接结束 |
| DM-04 | 单项胜出后集成、组合对照、生产 Graph 回归 | 有胜者才进入 | 不提前改变默认值或扩大框架 |

**不承诺固定百分比提升。** 这轮最可能产生的是某些负载桶的局部改善，以及对无收益方向的及时排除。扩大上下文的主要能力仍来自 T44/后续 KV 计划；本方案既不压缩 KV，也不减少模型权重驻留。

### 1.2 采用的设计与未采用的路径

| 设计 | 代价与收益 | 选择 |
|---|---|---|
| 整体引入 gn-kernels / CuTe 后端 | 要适配量化布局、shape、Rust ABI、数值顺序及构建依赖；现有功能重复较多 | 本轮不采用 |
| 重建完整 SASS 自动搜索平台 | 有长期工具价值，但难先证明能改善当前热点，容易扩大工作量 | 本轮不采用 |
| 对现有两个内核家族做受控改造 | 变化小，能保留现有算术与回退路径，证据可以与旧任务对接 | **采用** |

这些是本方案的技术选择，不表示用户已经批准实施或认可任何性能预期。

## 2. 固定基线与真实项目状态

### 2.1 审计身份

| 对象 | 固定身份 | 说明 |
|---|---|---|
| 推理引擎 | lkyprogramer/inkling-4090-engine，main，**d1f4012bc1d04ff49139525f77e5fb5b9296877f** | T45：decode 作为一行 verify 路径；提交时间 2026-11-28 21:57 北京时间 |
| 实验室计划 | lkyprogramer/CodexGame，4090-report，**f8fbadded9a5a7f6a30b93b804a056f01153efa6** | 07_tasks v3.0.27；提交时间 2026-11-28 23:17 北京时间 |
| gn-kernels | gau-nernst/gn-kernels，main，**be171b440c73a30c0a253457b47e1e29ca434dd9** | 提交时间 2026-11-28 20:55 北京时间 |
| 硬件规范基线 | CUDA 12.8.1 / PTX 8.7 归档，另参照当前官方文档 | 外部 SASS 笔记中的 CUDA 13.4 观察不直接替代本地编译证据 |

固定提交是可复核的研究起点，不要求后来执行时把已完成的主线回退到这里。[E00][P00][G01][N01]

### 2.2 已完成与待执行必须分开

| 项目 | 固定版本记录 | 本方案处理 |
|---|---|---|
| T45 | PASS；decode / verify 共用算术路径，记录了多种草稿配置的严格序列一致 | 作为当前语义约束；新改动不能破坏 |
| K12 原设计 | NO_BENEFIT；已删除两个试验版本 | 关闭原假设，不重复搜索加载宽度与分 K |
| T42 | PASS，但 profile 来自 T45 前 df7f95b | 为本轮补当前二进制的有限热点重测 |
| T43 DFlash2 | PASS；已有吞吐结果 | 测量本轮候选时保留；不另做草稿器研究 |
| T44 | NOT_RUN，全局 KV8 | 保持主线优先；完成后重新评估缓存候选 |
| K15 / K13 / K14 / T47 | 当前后续顺序中的候选 | 只挂接相关增量，不据计划文字称已实现 |
| T30 / K17 等 | 有明确暂缓理由 | 不因外部 SASS 文档重新列为 P0 |

### 2.3 T45 的数字能说明什么

仓库的 t45_long 原始记录如下，单位 tok/s：

| prompt token 数 | 新默认路径，两轮 | legacy，两轮 |
|---:|---:|---:|
| 1,000 | 146.8 / 146.9 | 140.0 / 140.0 |
| 32,768 | 125.6 / 125.5 | 115.9 / 115.8 |
| 130,944 | 87.7 / 87.6 | 73.9 / 73.8 |

每档是一个 prompt、两轮、每轮生成 64 token。它支持“这些用例中新路径更快”，不能支持“所有 128K 请求都达到 87.7 tok/s”。相邻记录中 T14 DSpark 从约 206.1 到 206.2 tok/s，也说明 plain 的收益不能直接加到推测请求上。[P02][P06]

另需保留一个身份细节：T45 的原始 SHA 文件记录 df7f95b 加 dirty tree，附二进制摘要；执行记录将这些变化关联到后来提交 d1f4012。新实验应从干净快照重建并保存完整 diff 和 binary/fatbin 身份，不能只复制旧日志标题。

### 2.4 K12 已经排除的内容

- 8 字节加载版本虽有 102 份 logits 逐位一致，单次调用仍由 **38.4 μs 增至 52.3 μs**；plain 从 **141.7 降至 129.6 tok/s**。
- K 切 8 份约 **142.0 → 144.3 tok/s**，只有约 **1.6%**；切 6 份更慢。
- 两版删除，原设计维持 NO_BENEFIT。[P02]

因此，本方案不把“更宽加载”“更多 split”“更多流水级数”当作默认正确的方向。DM-01 改的是缓存策略，DM-02 改的是被复制的有效集合，均须保持原来的加载宽度、算术和划分。

## 3. 与现有计划及此前交付的去重

本次对照了实验室任务/实现说明、量化与上下文方案、Gemini KV 补充、Mirage/TileLang/Basalt 方案及 Unsloth 协议补充。下面区分已经存在的方向与本次增量。[P02][P04][P05][P07][P08][P09]

| 方向 | 已有覆盖 | 本次允许的增量 | 不再包装成新发现的部分 |
|---|---|---|---|
| L2 小热点保留 | Gemini KV §12.1，已有 4/8/16MiB、hitRatio、Graph/reset 及 pilot 条件 | T45 当前 qs / aux 加载的污染隔离与 SASS 证据 | 整个循环核心驻留 L2、再次建议 APW 平台 |
| cp.async | 多个现有内核；K13 注意力流水 | 当前有效行、predicate、实际寄存器与复制数 | “给引擎加入异步搬运” |
| 小专家 tile | K10、方案 10 | mma3 在 tile 不变时删除完全未消费行 | 重做 8/16/32/64 tile 自动搜索 |
| 量化 SoA | GemvMatrix 的 qs/aux/mat_scale；QAct 的 q/d/h | 个别 load 的真实 sector/指令分析 | 把已有 SoA 再实现一次 |
| 量化加载与解包 | K1/K6/K12/K13 及既有格式支持 | 访存变化与算术变化严格分离 | 新量化格式、FP8 重编码、FP4→FP8 算术 |
| GQA × verify-query KV 复用 | Gemini 补充 A、K15 | 新 profile 可供其参考 | 新增重复 attention 主线 |
| GU→SiTU→QAct / Down 融合 | K14、MTB-03 | 胜出搬运策略与融合版本的 2×2 交互对照 | 再建融合任务 |
| split scratch 省清零 | K11 | 只有实际涉及该存储时补哨兵/生命周期证据 | 泛化删除 memset |
| persistent / 跨核调度 | K17、MTB-05/06、T30 | 本轮只审阅同步边界 | 全模型 megakernel、删除 MEMBAR |
| 局部 32 位地址 | 未见独立专项；代码已有 unsigned 索引 | 真实 SASS 仍存在冗余时的有界改写 | 全局指针改为 32 位 |
| 新格式、KV4、长上下文、循环控制 | 既有量化/KV、R/T 研究任务 | 本轮无新增 | 用搬运文档重启模型研究 |

如果执行时 K13 已经做了 DM-02 的同一读集合改造，只补证据与测试，不再写第二套实现。

## 4. 当前代码真正执行哪些路径

### 4.1 从 dispatch 到内核

| 代码位置 | 当前行为 | 审计意义 |
|---|---|---|
| crates/model/src/inkling.rs：decode_mt、attention projections | 未设置 ASTRAL_DECODE_LEGACY 时，单 token 使用一行 verify 路径 | 旧 decode 文档不再是默认路径依据 |
| crates/kernels-src/cu/gemv.cu：q8_multi_t<T> | T=1…8 的 Q8_0 小批 dp4a 内核 | 检查这些真实符号，不用旧 MMA 代替 |
| 同文件：gemm_items<WT> | grouped 专家路径；按实际 cnt 执行，cnt=0 退出 | 单 token decode 并没有搬满 64 个 token |
| 同文件：gemm_mma3<WT> | 较大 prefill 使用 FP16 激活、FP32 MMA 累加；已有 3-stage cp.async | DM-02 的具体对象 |
| crates/kernels/src/ops.rs：分派条件 | f16 activation plane 且 N/K 对齐 64 等条件下选 mma3 | 必须保存命中率与 fallback |
| crates/kernels-src/cu/inkling.cu：astral_ink_attn_split | looped split、online softmax、FP16 KV、ring 地址 | 本轮保留顺序与 split 语义 |
| crates/kernels-src/build.rs | NVCC 编译 fatbin，Rust include_bytes 嵌入 | 审计实际 cargo 构建产物 |
| crates/kernels/src / crates/gpu/src | 加载嵌入模块并捕获 Graph | 变体及属性需在新会话/捕获前固定 |

这些结论来自固定源码，不代表已经检查过现场 SASS。[E01][E02][E03][E04][E05]

### 4.2 两项需要纠正的工程事实

**KV 是 FP16。** DeviceBuffer<u16> 只说明 16 位存储；CUDA 实际按 __half 读取。因此不能沿用“默认 BF16 KV”称呼。把它换成 BF16 会改变数值语义。[E01][E04]

**编译链不是 NVRTC。** 当前 build.rs 用 NVCC 直接生成每个 CUDA 文件的 fatbin，Rust 通过 include_bytes 嵌入，再由 cuModuleLoadData 加载。真实证据是当前构建的 OUT_DIR/gemv.fatbin，而不是另写一个近似 CUDA 程序生成的 cubin。直接对 Rust 可执行文件执行 cuobjdump 也未必能找到标准 CUDA 节。[E05][E06]

### 4.3 已有读取布局

| 对象 | payload | aux/scale | 当前源码读取 |
|---|---|---|---|
| Q8_0 权重 | 每行 K 字节 | 每 32 权重一个 FP16 scale | 每 16 权重一个 uint4；相邻两个 unit 共享 scale 地址 |
| NVFP4 权重 | 每行 K/2 字节 | 每 16 权重一个 scale 字节 | 每 32 权重 uint4，加 u16 中的两份 scale |
| Q8 activation | 每行 K 字节 | 每 32 元素一个 F32 scale | 按对应权重 unit 读取 q 与 d |
| FP16 activation plane | 每行 2K 字节 | 无 Q8 scale 读取 | mma3 的 B 平面 |

q8_multi_t 是一输出行/warp；gemm_items 的 NVFP4 路径使用每行 8 lane、每 warp 4 输出行。两者源码均已有 uint4 加载。源码宽度不保证最终每次一定是 LDG.128，是否拆分需要真实 SASS；但它足以否定“尚未实现 16 字节加载”的假设。[E02][E03]

重复读取同一 scale 地址也不等于重复 DRAM 事务，硬件可合并或命中缓存。不能先把它改成 shuffle 再假定减少了一次显存读取。

## 5. 从 gn-kernels 借鉴什么，哪些结论不迁移

### 5.1 证据的适用范围

gn-kernels 的 data_movement.md 是指令级观察笔记。LDG/LDGSTS 部分使用 CUDA 13.4，其他部分还包含 CUDA 13.1；若干 descriptor 观察来自 B300，不是 4090。它的价值是提供可验证的假设和观察方法，不能作为 SM89 当前工具链必然生成同样机器码的证明。[G01]

SM80/89 的 CuTe 示例固定较大的 128×128 tile，采用 cp.async、shared swizzle、ldmatrix 和 MMA；可见 wrapper/copy/epilogue 没有完整的任意 M/N 尾块防护。该实现可供理解流水与布局，不能直接替换 1 行 decode 和小验证批。[G02]

### 5.2 SM89 边界

| 技术 | 4090 本轮处理 |
|---|---|
| 128 位 / 16 字节 global load | 可用，要求地址对齐与有效范围；现有代码已使用 |
| 普通 cp.async global→shared | 可用；.ca 支持 4/8/16B，.cg 为 16B |
| createpolicy 与 .L2::cache_hint | 架构范围支持；先在现有 CUDA 12.8 工具链编译并观察产物 |
| .L2::64B / 128B / 256B | 预取字节提示；256B 不等于一次 256 位 load |
| LDG.256 / .v8.b32 | 属于更新架构能力，本轮 SM89 不使用 |
| TMA / WGMMA / TMEM / DSMEM | 不进入本轮 |
| 新 FP4/FP6 ldmatrix 解包 | 不作为 SM89 原生能力 |
| APW / persisting L2 | 仅在已有小热点实验的前提成立后查询设备限额使用 |
| SASS 中的 MEMBAR / CCTL | 用来理解语义，不据此任意删除同步 |

这里最容易混淆的是：**.L2::256B 表示预取 256 字节；LDG.256 表示 256 位、32 字节的加载宽度。** 前者可在本轮评估，后者不能用于 4090。[N01][N02][G01]

### 5.3 5090 masked-copy 表只能用来提出假设

原表是 copy-only 的 cp.async 微基准，没有矩阵计算。只有 1 行有效时，该行驻留 L2，测量反映了 issue/L2 流量；满行时才更接近 DRAM 压力。不能将表中 418.9→15.4 μs 的比例转换为引擎吞吐倍率。[G01]

更关键的是，当前 T45 单行 grouped 路径和这个 128 行 tile 微基准不同。与表中问题真正相似的是已有 prefill mma3 的部分行场景，所以 DM-02 放在这个位置。

### 5.4 不复制未文档化 descriptor

使用官方 PTX 指令和 CUDA API 构造策略。不要硬编码 gn 笔记里的 descriptor 位串、constant-bank 偏移、UR 编号或 B300 上观察到的值。

同样，不为追求 CUDA 13.4 的某种 SASS 形状升级现有工具链。一次工具链升级本身就是新的变量，须另行基线验证，不与本轮候选混合。[G01][N01]

## 6. DM-01 设计：T45 grouped 路径的缓存污染

### 6.1 为什么有具体研究价值

源码中旧 NVFP4 gemv_fp4_smem 使用 ld_stream16 / ld_stream_u16，即带 L1::no_allocate 的加载。T45 默认 gemm_items 路径使用 __ldg 读取 payload 和 aux，没有直接沿用该策略。

这产生一个明确、有限的问题：**切到 grouped 路径后，相同 payload 与 scale 是否需要不同的缓存策略？** 它不是重做量化布局，也不是恢复 legacy kernel。[E02]

### 6.2 先明确不能成立的“大缓存”前提

按当前 shape 与量化布局推导：

| 对象 | 理想布局大小，未含额外 padding |
|---|---:|
| 单个 NVFP4 专家 GU | 2,985,984 B |
| 单个 NVFP4 专家 Down | 1,492,992 B |
| 12 个 core 层 × 每层 top8 专家的 GU+Down | 约 410.06 MiB |
| 当前 Q8_0 LM head | 约 469.31 MiB |

这些是源码 shape 的字节计算，不是 DRAM 实测。它们说明不能期待整个访问集合同时保留在约 72 MiB L2。已有 Gemini 补充也从 Q/K/V/O 的最低存储量否定了“整个 core 常驻 L2”。[E07][P05]

因此首轮研究的是同一次 grouped 工作、相邻 kernel 的局部复用和 L1/L2 污染。跨 12 层后的复用必须测实际距离与流量，不能由“同一专家再次出现”推断。

### 6.3 分阶段、单变量对照

先只改 gemm_items<NVFP4> 的 immutable qs 读取：

| 变体 | qs | aux / QAct / items | 意义 |
|---|---|---|---|
| C0 | 现有 __ldg | 原样 | 基线 |
| C1 | 保持 16B 宽度，采用经编译验证的 L1 no-allocate 形式 | 原样 | 判断 payload 的 L1 占用是否有害 |
| C2 | 保持 16B 宽度，采用经编译验证的 L2-only global load | 原样 | 与 C1 分开，检查真正绕过 L1 的代价 |

C1、C2 是同一轮中少量机制对照，不与 unroll、tile、split-K、布局、算术一起改。L1 no-allocate 与 L1 bypass 并非同义，报告必须写实际生成的指令及语义。

只有第一轮的计数显示 aux 命中/流量或加载发射成为限制，第二轮才选择一个 aux 策略。不要直接扫 qs×aux×activation×APW 的笛卡尔积。

q8_multi_t<T> 在确认该族占当前关键路径后单独应用同一方法；不能把 NVFP4 的结果直接推广到 Q8 LM head、projection 或草稿矩阵。

### 6.4 保持不变的部分

- Q8/NVFP4 码字、scale 位模式及 matrix scale。
- table16、dp4a、fmaf 及 shuffle/归约顺序。
- 输出映射、专家排序、top-k 路由、cnt、K 序及 split 映射。
- A1、R、KV 格式、推测接受规则。
- block/thread 配置、unroll、register cap、shared 布局。
- 现有 barrier、fence 与 Graph 依赖。

缓存策略只用于有明确只读生命周期的权重/aux。不要把 mutable KV、计数器、生产者消费者同步数据随手改成非一致性只读加载。

### 6.5 L2 hint 与 APW 的后续边界

如果需要试 L2 evict_first / evict_last，用官方 createpolicy，并检查策略构造是否被放进热循环。cache_hint 是提示，不是驻留保证；策略指令或寄存器开销可以抵消命中收益。

APW 仍沿用已有 Gemini §12.1：连续 allocation、查询容量、Graph 节点属性验证、退出恢复。hitRatio 是被赋予属性的访问比例，不是预期真实命中率。不得为本轮把所有 aux 搬进新 arena，也不默认划走大块 L2。[P05][N03]

### 6.6 继续与停止

继续需同时满足：实际执行候选、机器码/属性确有变化、正确性通过、机制指标与无 profiler 计时方向一致。

出现以下任一情况停止该变体：

- 生成的相关加载与基线相同。
- DRAM 或 L2 指标改善，但关键路径延迟不降。
- 新的 spill、指令或缓存污染抵消收益。
- 只在反复读取同一小矩阵的人工 warm 测试中获益。
- 完整请求的收益达不到第 12 节门槛。
- 破坏任意一项逐位或状态契约。

## 7. DM-02 设计：只复制 mma3 实际会消费的 B 行

### 7.1 源码事实

当前 gemm_mma3：

1. count 截到不超过 64；count=0 时整个 CTA 提前退出。
2. xrow 为不足的行复制最后一条有效行的索引。
3. B activation 的 copy 循环仍覆盖 64 行。
4. 计算侧仅执行 ntiles=ceil(count/8) 个 8 行 tile。
5. shared 的 B 行是 72 个 half，其中每个 K-stage 实际载入 64 个 half。
6. 已有 3-stage cp.async；本轮不改变 stage 数。[E02]

因此可以证明，B 中编号不小于 8×ceil(count/8) 的行不会进入当前有效计算。

### 7.2 最小改造

定义：

~~~text
rows_to_load = 8 * ceil(count / 8)
             = ((count + 7) / 8) * 8
~~~

仅当 B 行 j < rows_to_load 时执行该行的 cp.async。保留：

- 最后一个 8 行 tile 内原有 min(row, count-1) remap。
- A 权重和 aux 的全部原有加载。
- MMA 数量与次序、accumulator 布局。
- cp.async commit、wait、所有 __syncthreads。
- stage 轮转与 split partial/merge。
- 当前输出写回掩码。

**不能把 A 的 64 行一起跳过。A 的行是输出通道，B 的行才是 token 行。**

### 7.3 可以精确计算的变化

每个 K-stage 中，B 原本请求复制 64×64×2 = 8,192 字节。

| count | 要保留的 B 行 | 复制 B 字节 / K-stage | 相对原 B 复制减少 |
|---:|---:|---:|---:|
| 1—8 | 8 | 1,024 B | 87.5% |
| 9—16 | 16 | 2,048 B | 75% |
| 17—24 | 24 | 3,072 B | 62.5% |
| 25—32 | 32 | 4,096 B | 50% |
| 33—40 | 40 | 5,120 B | 37.5% |
| 41—48 | 48 | 6,144 B | 25% |
| 49—56 | 56 | 7,168 B | 12.5% |
| 57—64 | 64 | 8,192 B | 0% |

这只是 **B 的请求复制量**，不是整个 kernel 的字节减少，更不是 DRAM 减少或延迟提升。原 remap 会反复读相同全局行，很多流量可能命中 L1/L2；实际收益可能主要来自减少 LDGSTS/shared 写入和发射压力。

本改造也不减少静态 shared allocation：G3Stage 仍是原大小。因此不能据此承诺降低显存驻留或扩大上下文。

### 7.4 为什么不直接只搬 count 行

对于末个不完整 8 行 tile，当前 MMA 仍会读取这组 8 行。直接只搬 count 行会引入未初始化数据，或迫使改成零填充，从而改变该 tile 的输入。

第一轮保留整个末组及其 remap，使所有被消费者读取的字节与基线相同。这样避开“最终 mask 输出是否足够”的复杂论证，也避免把读集合优化与 tile/算术变更混合。

### 7.5 必须证明的 shared 生命周期

- guard 只保护 copy 指令，不保护或跳过 commit/wait/barrier。
- 所有参与线程仍执行相同的同步结构。
- stage 在被重用前已不再有消费者。
- count=0 的提前返回保持 CTA 一致。
- 地址计算沿用有界 xrow，不因为谓词为假就允许生成不合法的主机/设备索引。
- 第 1、末个、stage 回绕及 split 尾 stage 都要覆盖。
- 后续若改动 ntiles/MMA 遍历范围，必须重新建立读集合证明。

如果使用 inline PTX helper，拟新增接口：

~~~cpp
__device__ __forceinline__
void dm_cp_async16_if(void* shared_dst, const void* global_src, bool enabled);
~~~

该 helper 的语义是“enabled 为假时不执行复制、目的地址保留旧值”。它不同于 ignore-src/src-size=0 的零填充。只用于本节已证明从不消费的行。[G01][N01]

### 7.6 定向负控制与毒化

测试版在将被跳过的 shared 行放入两类值：

- 非零有限模式，且随 stage/重放改变。
- NaN 位模式。

有效输出必须与原版完全一致。该检查要覆盖 count=1/7/8/9/15/16/17/31/32/33/63/64、K-stage 数 1/2/3/4/5 与实际模型长 K。count=0 分两层检查：裸 kernel 的 CTA 退出且不写输出；完整 launch_mma 则按原 zero/partial/merge 合同检查，不能要求本来会被清零或 merge 写回的区域仍保持哨兵。

再构造一个故意把读取边界少算一行的坏版本，固定 count=8 或16，删去对应真实输出的最后一行，并使用非退化输入，证明测试会失败。不能只删末组的padding行后要求负控制一定失败。不要把“毒化测试通过”当作同步证明的替代。

### 7.7 与 K13 的集成边界

本实验先在现有 mma3 数学路径上测。K13 的 INT8 activation 改造属于独立数值候选，不可混在同一 A/B。

如果 K13 先改变默认 kernel，重新检查新消费者的行集合；原 mma3 的 rows_to_load 公式不能自动迁移到 mma4/mma5 或新的 fragment 映射。

## 8. DM-03 设计：条件性的地址与元数据审计

### 8.1 为什么不直接“改成 uint32”

当前 CUDA 代码已经广泛使用 unsigned 循环索引和 u64 地址。类似 “u64(n)×K + base” 的表达式可能已经被编译为一条 IMAD.WIDE。没有实际冗余指令时，改类型没有价值。[E02]

本任务首先输出每个热点地址链的证据：

| 证据 | 内容 |
|---|---|
| 对象 | qs / aux / xq / xd 的具体地址式 |
| 指令 | 实际 SASS 的乘加、移位、64 位进位与循环更新 |
| 上界 | n、u、K、stride、expert ID 的实际与最大合法范围 |
| 复用 | 是否可把 expert/tensor base 提前形成 |
| 代价 | 动态地址指令、寄存器及 spill |
| 决定 | 有新假设才做；已经合理则 NO_BENEFIT |

### 8.2 地址正确性合同

- 设备地址、allocation 大小、expert stride、全局累计偏移保持 64 位。
- 局部元素/块索引只有在 Rust checked_mul / checked_add 证明合法范围后才能缩窄。
- 不能在 32 位先乘出溢出结果，再 cast 为 64 位。
- 不改 host/device ABI 中的字段宽度。
- 有负哨兵的变量不得改成无符号后直接参与 clamp。
- 候选对每个合法 lane/tile 生成的最终字节地址必须与基线相同。

离线用 64 位或更宽整数 oracle 覆盖：最大 expert、最大 K/N、0/最后一个 block、2^31 与 2^32 邻域、16B 对齐边界、大于 4GiB 的虚拟基址。不需要为了范围测试真正分配超过显存的 buffer。

### 8.3 元数据优化只保留一个有证据的分支

如果 SASS 与计数显示重复 scale load 的指令发射确实限制性能，可以在已有布局内比较一次局部 load 合并或 lane 共享；但必须独立于地址窄化和缓存策略。

同一 scale 多 lane 读取可以由缓存/合并处理，新增 shuffle 可能更慢。没有动态瓶颈证据，或只有源码“看起来重复”，直接不做。新增 padding/repack、跨全模型 aux arena 不属于本轮。

---

## 9. DM-00：建立真实产物与严格验收

### 9.1 当前两个具体的验收缺口

**t45-diff 只适合诊断，不能单凭退出码判 PASS。**

固定源码中，发现不一致仍返回 Ok(true)；比较时使用较短长度；slot 与 slot_b 仅被打印，未作为硬断言。开启 ASTRAL_T45_TAP 还会取消部分融合，且命令本身走 eager。[E08]

**t16_g2.sh 可能掩盖子步骤失败。**

它只设置 set -u，顺序运行多个脚本，最后执行 guard。某个子步骤失败后仍可能继续，最终退出码受后面的成功命令影响。T41 修复 t25/t27 入口，并不等于此总入口已经修复。[P10]

这两点说明本轮要补少量判定逻辑，不说明此前所有 T45/G2 原始证据都无效；要分别检查原始文件。

### 9.2 最小修正范围

不重建评测框架，只补严格数据合同和总汇总：

- 给 t45-diff 增加可机器验证的结构与长度、finite、slot 对齐信息。
- 原诊断可继续打印首个不同位置，但差异/不完整必须反映到严格判定器。
- 总汇总必须读取每项 raw verdict、核对本轮 run 身份，并显式检查子进程返回码。
- 不使用可能指向上一次实验的 LATEST 文件来隐式选择结果；本轮直接记录子运行目录。
- 缺证据时拒绝，不允许以最后一条 “guard unchanged” 代替 G2 结果。
- 继续复用现有 teacher_forced_verdicts、num-3、num-4L、T20/T25 规则。

required_checks.json 必须在运行前冻结每项的 check_id、kind、required、规则与case清单hash、run/binary绑定、证据路径、expected_verdict和确切expected_rc。kind只用以下三类：

| kind | 总汇总的处理 |
|---|---|
| required_gate | 要求当前正式规则所规定的PASS和退出码；不完整或不匹配就拒绝 |
| expected_negative | 要求登记的坏fixture被规则以指定verdict/退出码抓住；负控的FAIL不等于整个验证失败 |
| historical_diagnostic | 完整保留历史已知失败或诊断结果，不伪装成PASS，也不擅自升级为新硬门 |

例如T20 D组的历史已知FAIL与当前采用的长文规则不能混淆；只有原合同要求通过的项目作为required_gate。不能实现成“所有文件里的verdict都必须PASS”，更不能忽略所有FAIL。基线/candidate严格字节比较单独保证本轮没有改变已覆盖的状态与输出。

### 9.3 T45 严格记录的拟定接口

在 crates/cli/src/main.rs 中给现有命令补充以下字段；不改变其命令行参数。

~~~json
{
  "schema": "dm_t45_v1",
  "record": "slot",
  "visit": 0,
  "slot": 0,
  "slot_b": 0,
  "rows_a": 1,
  "rows_b": 8,
  "row_width": 2304,
  "len_a": 2304,
  "len_b": 18432,
  "compared": 2304,
  "nonfinite_a": 0,
  "nonfinite_b": 0,
  "identical": true,
  "max_abs": 0.0
}
~~~

前后还要有 header/summary，包含 p、k、实际模型/plan 指纹、expected_visits、expected_slot_sequence、总记录数和完成标记。

注意：decode 捕获 1 行，verify 捕获 k+1 行，**原始 len_a 与 len_b 本来不相等**。应检查：

~~~text
len_a == row_width
len_b == (k + 1) * row_width
compared == row_width
rows_a == 1
rows_b == k + 1
~~~

先验证完整维度，再比较 verify 的第 0 行；绝不能继续用 min(len) 静默截短。R=3 的当前模型有 48 个 visit，但判定器应从固定模型计划生成预期序列，再确认它与 48 一致，不能仅凭任意 header 自称多少就接受。

finite 检查覆盖实际参与比较的元素，并记录整个捕获张量的非有限数；非有限值出现即拒绝。tap 记录是可选诊断，不替代 slot 完整性与生产 Graph 验收。

### 9.4 最小负控制

| 输入 | 严格判定结果 |
|---|---|
| 完整且全部一致 | PASS |
| 空文件、只有 header、无 summary | 拒绝 |
| 少一个 visit、多一个重复 visit、乱序/slot 不符 | 拒绝 |
| len_b 少一个元素、compared 少于 D | 拒绝 |
| 一位值不同，即使 max_abs 极小 | FAIL |
| NaN / Inf | 拒绝 |
| 子脚本 rc 非零但最终 guard 成功 | 总判定拒绝 |
| 子结果来自另一个 binary / run_id | 总判定拒绝 |

这些测试可先在 CPU 上运行。它们是本轮正确性的必要门，不需要新增大规模训练或下载资产。

### 9.5 真实编译产物的绑定

每次构建要记录：

- source commit、工作区 diff SHA256；未提交变化保留完整补丁。
- binary SHA256。
- 本次 cargo OUT_DIR 中对应 fatbin 的 SHA256；若同名文件多份，按当前构建生成的引用精确定位，歧义即拒绝。
- NVCC 与 ptxas 版本、ASTRAL_CUDA_ARCHS、ASTRAL_NVCC_DEFINES、实际 NVCC 参数。
- driver、GPU UUID、compute capability。
- 实际选中的 kernel 符号、grid/block/shared、T/cnt/N/K/dtype。
- Graph / eager、capture 时固定的选项、模型与草稿资产 hash。

当前 build.rs 在找不到 NVCC 时可以生成 host-only 构建，因此 “cargo build 成功”不代表包含 GPU 内核。必须验证 version 输出、非空 FATBINS 和 sm_89 目标。[E05][E08]

### 9.6 SASS 比较内容

针对实际 hot loop 比较：

- LDG/LDGSTS 的宽度、predicate 和缓存属性。
- 地址生成链及循环内 policy 构造。
- 算术与归约子序列是否改变。
- register、shared、local memory spill。
- copy guard 生成的谓词是否反复物化、是否增加 P2R/比较/分支。
- 新 helper 是否意外阻止编译器合并或展开。

DM-02 的静态 LDGSTS 条数可能不变，只是 predicate 关闭部分 lane；必须结合动态有效复制及流量，不能只数反汇编文本行。

## 10. 实施任务与文件接口

以下路径均为**拟新增或拟修改**，不是声称仓库已经包含这些工具。文件进入哪一仓库由其职责决定：内核/CLI 在引擎，运行与证据判定在实验室。内部已有函数不重命名、不进行无关重构。

### 10.1 文件职责

| 仓库 | 路径 | 动作与职责 |
|---|---|---|
| 引擎 | crates/cli/src/main.rs | 修改 t45-diff 输出；增加 dm-replay / dm-state 诊断命令分派 |
| 引擎 | crates/testing/src/dm_replay.rs | 新增真实 kernel 回放，复用现有 dispatch/内核，不重写算法 |
| 引擎 | crates/testing/src/lib.rs | 暴露回放模块 |
| 引擎 | crates/testing/Cargo.toml | 若JSON读写放在testing模块，增加已有workspace的serde_json依赖 |
| 引擎 | crates/model/src/inkling.rs | 增加离线bundle/state导出点；不放进默认热路径 |
| 引擎 | crates/model/src/dspark.rs、dflash2.rs | 在各自模块中增加pub(crate)只读有效状态快照；不公开私有KV字段 |
| 引擎 | crates/kernels-src/cu/gemv.cu | DM-01/02/03 的单变量变体 |
| 引擎 | crates/kernels/src/ops.rs | 增加经过长度/槽位校验的QAct原始plane诊断导入导出；必要的dispatch记录 |
| 实验室 | tools/dm/dm_manifest.py | 来源、模型/二进制/fatbin/数据身份检查 |
| 实验室 | tools/dm/dm_t45_judge.py | 严格 T45 JSONL 判定 |
| 实验室 | tools/dm/dm_state_judge.py | baseline/candidate跨二进制的有效状态与输出逐位比较 |
| 实验室 | tools/dm/dm_collect.py | 每阶段 rc、路径和 verdict 的 fail-closed 汇总 |
| 实验室 | tools/dm/dm_stats.py | 复用 paired_stats，补状态/门槛判定；不重写统计公式 |
| 实验室 | tools/dm/tests/test_dm_judges.py | 空数据、错位、长度差、失败子步骤等必要负控制 |
| 实验室 | tools/dm/README.md | 已有/新增命令、环境、结果路径及回退说明 |

不新建独立 benchmark 服务，不引入 NVRTC、CuTe 或 PyTorch 到引擎运行依赖。

### 10.2 DM-00 任务

**输入：**固定仓库、A1 与已有草稿资产、原规则文件、原始 T45/T42/T43 证据。

**输出：**可信的 baseline manifest、T45/跨binary/总汇总的严格判定入口、当前阶段/shape 热点表。

- [ ] 核对最新 07_tasks、runbook、实际用户授权与源代码是否已覆盖本文候选。
- [ ] 先建立第 9.4 节的故障 fixtures，验证旧逻辑不能充当严格门。
- [ ] 实现严格记录/判定与每步 rc 汇总。
- [ ] 按第13.4节定义跨binary状态合同并先跑CPU负fixture：baseline原样，candidate的decode与verify在同一位置都改成同一错误值；各自T45仍通过，跨binary比较必须FAIL。完整生产状态导出在候选通过局部筛选、进入正式采用前完成，避免无收益候选先承担全部扩面成本。
- [ ] 运行 CPU fixtures，所有坏输入必须被拒绝，正确 fixture 必须通过。
- [ ] 从固定源树构建 sm_89，保存实际 fatbin/binary 与编译身份。
- [ ] 对无 profiler 的同配置做 A/A；确认稳定后采集小范围当前 T45 profile。
- [ ] 输出当前热点份额、shape 频率和候选收益上限。
- [ ] 若无足够热点或可辨识噪声底，记录 BLOCKED/NO_BENEFIT，不开始优化。

### 10.3 真实回放接口

拟新增命令：

~~~text
astral dm-replay <bundle.json> <result.json>
~~~

bundle 的 schema 为 dm_replay_v1，至少包含：

- family：q8_multi_t / nvfp4_items / mma3。
- model_hash、source_binary_hash、origin：capture 或 deterministic_synthetic。
- N/K/T、每 item 的 cnt、dtype、expert/xidx/yidx/scale 的完整布局与 hash。
- 实际要读取的 qs/aux/q/d/h 数据文件及长度。
- n_mats、n_items、x_rows、y_rows、idx_len、qact_slots/max_slots、矩阵stride与完整work-list。
- split_workspace_floats、small_mma实际值、实际splits/kt_per_split/partial、grid/block、zero→kernel→merge调用序列与有效输出集合。
- 期望输出或参考输出 hash。
- warmup、iterations、repeats、cache_regime。
- variant 与实际命中符号、baseline_identity。

首轮只实现当前候选需要的一种 family；增加另一种随其任务推进，不能为通用性先做完所有格式。

**真实 bundle** 从完整生产launch导出，按原样重建work-list、布局与dispatcher条件。首轮禁止裁成单个item来声称仍代表原launch：launch_mma会按n_items、y_rows与workspace容量重新决定split，普通Gemv::new又没有生产Session预留的确定性workspace。必须先reserve相同容量，再断言实际splits、kt_per_split、partial、grid/block和zero/merge边界与捕获记录相同；不符即拒绝回放。

对q8_multi_t还必须在dispatch前调用现有set_small_mma，恢复bundle记录的对象状态。Gemv::new默认small_mma=true，而生产SM89通常设为false；只固定环境变量不等于恢复这个字段。实际符号必须仍与捕获一致，不能意外转入multi_mma。

只允许删除被证明完全不影响地址/stride/grid/split的未引用数据；默认保留原布局。抽单item或变小shape可用于另一个明确标记的机制实验，不得与生产bundle的输出hash或时延混判。即使同shape数据被重新分配，物理缓存映射也可能不同，所以replay只提供机制证据，生产缓存收益仍以真实Graph请求为准。

各family的文件编码必须明确，不序列化原进程的设备指针：

| family | 编码与恢复合同 |
|---|---|
| nvfp4_items | 使用现有QItem::words：每item 18个little-endian u32，顺序e,n,xi[8],yi[8]；保持n_items、matrix/row stride、mat_scale和输出映射 |
| mma3 | 每item 3个little-endian u32：e,start,count；另存完整xidx/yidx和idx_len，恢复原split workspace及确定性partial+merge |
| q8_multi_t | 保存最多8个有序MultiItem的矩阵/activation/output描述、N与公共K；在新进程用真实allocation重新构造现有MultiQ8，不保存旧指针值 |

所有q/d/h文件均是原始位模式：i8、f32 little-endian、u16 little-endian；读入时检查精确长度、shape、stride、合法范围。初始y/partial按原调用序列恢复；只在预先声明的有效输出集合比较数值，未写区域另按哨兵/zero合同检查。

**synthetic bundle** 用于边界和sanitizer，不能证明真实负载的端到端收益。

内部接口建议：

~~~rust
pub fn run_dm_replay(
    ctx: &std::sync::Arc<astral_gpu::Context>,
    bundle_path: &std::path::Path,
    result_path: &std::path::Path,
) -> astral_core::Result<()>;
~~~

现有GPU对象需要持有Arc<Context>；不能把签名降成普通&Context。运行器必须调用实际kernel家族。旧kbench仅覆盖MXFP4，不可拿其结果替代T45 Q8_0/NVFP4。[E08]

QAct的q/d/h是私有字段，不能在testing中用裸指针越过接口或重做量化。拟在ops.rs增加仅供诊断调用的QActSnapshot及方法：

~~~rust
pub struct QActSnapshot {
    pub k: u32,
    pub max_slots: u32,
    pub slots: u32,
    pub q: Vec<i8>,
    pub d: Vec<f32>,
    pub h: Option<Vec<u16>>,
}

pub fn snapshot(&self, stream: &Stream) -> Result<QActSnapshot>;
pub fn from_snapshot(ctx: &Arc<Context>, data: &QActSnapshot) -> Result<Self>;
~~~

这两个方法属于QAct impl，使用当前项目类型；导出等待其写入stream完成，导入检查q长度=max_slots×K、d长度=max_slots×K/32、h存在时长度=max_slots×K、slots合法及K可整除32。文件写入保留f32/u16位模式，不用文本浮点重新量化。该诊断接口不在默认热路径调用。

### 10.4 DM-01 任务

**输入：**DM-00 当前热点、真实 nvfp4_items bundle、原版 fatbin。

**输出：**C0/C1/C2 的 SASS/语义/性能记录，以及是否进入第二轮 aux 实验的决定。

- [ ] 冻结第 6 节的不变量和变体集合。
- [ ] 先完成全部有效输出逐位对比及 candidate-hit 检查。
- [ ] 仅改 qs cache policy，编译并检查实际 fatbin。
- [ ] 若 SASS/属性无变化，记录 NO_BENEFIT 并停止该变体。
- [ ] 运行 replay、必要 counters、eager/Graph 短回归。
- [ ] 有机制依据才做第二轮的一项 aux 策略。
- [ ] 按第 12 节跑有效负载桶的无 profiler A/B；失败则恢复原版。

### 10.5 DM-02 任务

**输入：**K13 当前实现、真实 mma3 count 分布、原版回放 bundle。

**输出：**读集合证明、毒化/边界结果、B copy 与完整 prefill 变化。

- [ ] 核实仍命中本文 gemm_mma3；若已被替换，重做消费者证明。
- [ ] 写出 B 的读地址集合和 rows_to_load 推导，固定 A/aux 不变。
- [ ] 先实现边界 fixture 与少一行的坏候选，确认测试可以失败。
- [ ] 仅给 B copy 增加 guard，保留全部同步和最后一组 remap。
- [ ] 通过毒化、memcheck/racecheck/synccheck 及逐位对比。
- [ ] 检查 predicate/寄存器/SASS 和实际候选命中率。
- [ ] 按 count 桶与真实频率统计 prefill 收益；count≥57 作为无复制减少的控制组。
- [ ] 候选达不到门槛，停止；不要顺势改 tile 和 stage 数来掩盖失败。

### 10.6 DM-03 任务

**输入：**具体冗余 SASS、完整上界、受影响 family 的真实 bundle。

**输出：**字节地址等价证据、最小候选或明确早停理由。

- [ ] 先确认是否已经是合理 IMAD.WIDE/循环更新。
- [ ] 已合理则 NO_BENEFIT，reason=already_compiled_as_intended，不改源码。
- [ ] 仍有冗余时构造离线地址 oracle 与溢出/对齐负控制。
- [ ] 仅变局部地址表达式，保留全局 64 位 ABI。
- [ ] 对比地址集合、有效输出、SASS/资源与完整负载。
- [ ] 两轮仍无门槛内收益即结案。

## 11. 测量协议

### 11.1 分清三种证据

| 证据 | 回答的问题 | 不能用于 |
|---|---|---|
| 静态 fatbin/SASS | 编译器实际生成了什么 | 单独宣称性能提升 |
| replay / ncu / nsys | 哪种机制导致成本变化，候选是否命中 | 把 profiler 执行时间当服务时间 |
| 无 profiler 真实请求 | 用户实际延迟、吞吐、容量是否改善 | 无法单独证明机制 |

T45 层级 capture 和 TAP 用于诊断；正式吞吐使用探针关闭、原生产 Graph 与对应草稿配置。

### 11.2 两层负载，避免直接做笛卡尔积

**第一层：定向正确性与小范围筛选。**

- 单行 decode；verify 总行数 2/4/8，候选涉及所有 T 时补齐 1…8。
- 相同 token 前缀和相同路由/输入。
- mma3 的 count 边界与 stage 尾块。
- 1K、32K 和可容纳的约 128K 三档上下文。
- plain、受影响的一种草稿模式；后续再补另一种。

**第二层：胜出候选正式验收。**

- 继承 G3 的 32 个 prompt、5 次重复、warm-up 排除、配对统计。
- 这32个prompt按每种运行配置组成一个总体G3回归stratum；不能拆成多个小桶后仍宣称每桶有30个独立case。
- 普通生成与实际使用的 DSpark / DFlash2；各自的短/长、代码/自然语言分桶。
- DM-02 增加 2K/32K/约128K prefill，区分不开草稿、需要完整特征的草稿路径。
- 上下文写实际 token 数，不把 130,944 简写为“精确 131,072”。
- 所有模型/模板/token IDs、capacity/tmax、草稿k策略、Graph状态都固定。

主终点在候选运行前选择并冻结：DM-01首轮采用目标运行配置的32-case总体每有效输出token时间；如需要只在某个桶采用，提前为该桶另冻结至少30个独立case。DM-02采用预注册prefill桶的prompt前向时间为主终点，TTFT为共同报告的用户指标，并单独准备至少30个独立case。未补足样本的小桶只用于安全/机制或描述，不生成正式桶级PASS。

不能在看见候选结果后选最有利的桶当主终点。原32个prompt的5次重复不增加独立case数量。

草稿策略的配置与状态要分开。当前Session::reset不重置Policy.cur/att/acc/time_ms，spec_begin也不重置；DFlash2和备用DSpark各有状态。定向正确性和机制实验使用固定k；正式adaptive A/B每次从新的Session/Spec进程开始，复现相同warm-up与case顺序，记录两套policy身份及逐轮k/accept/time。不能仅调用reset就声称初态一致，也不需要修改生产reset语义。adaptive的后续策略轨迹可因真实耗时改变，这属于完整策略的净收益，须与固定k结果分开。

### 11.3 A/A、A/B/A 与统计单位

1. 同一 binary/config 的 A/A 确认噪声，出现异常温度/后台负载就记录并处理原因。
2. A/B/A 交错执行；baseline 前后漂移明显时，该组不作性能结论，保留原始数据。
3. 每个 prompt 的多次重复先按原协议汇总；bootstrap 的单位是独立 case，不是 token 或 kernel launch。
4. paired_stats.py 每个 stratum 单独输入，至少 30 个独立 case 才产生其 CI；工具的 qualification=NOT_ASSESSED 不等于已经过性能门。
5. baseline_ms / candidate_ms 必须同口径：完整请求时间，或相同定义的每有效输出 token 时间。
6. 报告 p50/p95 TTFT、ITL、完整请求墙钟；不能把不同长度任务的 tok/s 简单平均替代配对结果。[P03][P11]

为避免事后判断，hypothesis.json预先写明以下默认规则：A/A对每case相同汇总值计算绝对相对差的p95，记为noise95；局部筛选改善须≥5%且>2×noise95。A/B/A每块的前后baseline漂移若超过max(2%,2×noise95)，整块标无效并保留原数据，只允许预登记的一次补测；同一候选不得通过持续重测挑到好结果。p95 TTFT/ITL的可重复退化超过3%视为退化；本轮不得新增模型/长期buffer，峰值VRAM允许的测量波动上限取max(16MiB,2×A/A峰值差)，超出要解释并重新评估，不作为“数值噪声”直接忽略。这些是本附录的建议冻结值，若现场既有更严规则则继承，不能看候选结果后放宽。

### 11.4 推测解码分母

同时记录：

- 被验证的总行数。
- 接受的草稿 token、bonus token、实际提交 token。
- draft / verify / commit / rollback 的时间。
- 每轮总时间及最终请求时间。

DM-01 若只让 verify 更快，不能按“verify 行数”报最终 tok/s。T43 某旧报告存在 round labels 数量不匹配提示，不能直接拿其缺项轮次作为本次成本表。[P02]

### 11.5 Nsight 缓存陷阱

Nsight Compute 默认 kernel replay 会改变缓存状态；它还可能锁时钟、序列化 kernel。研究跨 kernel 或跨 loop 复用时，必须先选择对应采集模式。[N04][N05]

建议保留两套有明确身份的证据：

- **缓存/Graph 层：**当前版本支持的 graph 整体或 application/range replay；需要程序自身预热时使用 cache-control none。按工具的兼容矩阵选择，不把不支持的选项硬拼在一起。
- **指令层：**同 family/shape/数据的独立采集，用于 SASS/source counters。部分 Graph 模式没有指令级指标，缺项写 N/A。

多 pass 的 kernel replay 仅加 cache-control none 不一定能复现生产缓存：前一 pass 可能人为预热后一 pass。优先用匹配的 application replay，或者尽量少的单 pass 指标；无法保真时明确标为机制诊断。

项目禁止改时钟，ncu 使用 clock-control none，不照搬官方示例中的外部锁频命令。只读记录实际 SM/显存频率、温度、功耗。最终速度一律来自无 profiler 的运行。

### 11.6 缓存情景

| 情景 | 目的 | 约束 |
|---|---|---|
| 生产 warm | 原真实序列与跨 kernel 干扰 | 首要结果 |
| 受控 cold | 分辨 DRAM 与 L2 效应 | 独立标注，不代表服务常态 |
| 小工作集重复 | 显示缓存上限或复用机制 | 不能单独决定采用 |
| 请求切换 / 长KV干扰 | 检查 cache policy 对其他数据的负作用 | 不人为清系统 page cache |

GPU 内受控扰动仅在 replay 实验中使用，并单独记成本与规模；不把它混入生产请求的结果。

### 11.7 指标最小集合

先用当前工具查询 SM89 可用的指标，按问题选择小集合，避免一次收集全部 counters。

| 机制 | 需要的观测 |
|---|---|
| DRAM 流量 | 读/写 bytes，按有效输出或实际 work item 归一化 |
| L2 / L1 | sectors、命中及不同数据类别的解释；命中率不单独判胜 |
| 发射/地址压力 | 动态指令、load 相关指令、integer/address 链及 eligible warps |
| shared 搬运 | copy/读取量、bank-conflict 迹象、barrier 等待 |
| 资源副作用 | register、shared、local spill、occupancy |
| 路径有效性 | family/shape 命中次数、fallback 原因、总 critical-path 份额 |

Long scoreboard 高可以是访存延迟/依赖/并行不足，不自动证明 DRAM 带宽已满。L1/L2/DRAM 是同一数据路径的不同层，不能把三者 bytes 相加称为总节省。

## 12. 收益门槛、Amdahl 上限与停止规则

### 12.1 先算上限

令 f 为某候选可影响的**当前关键路径时间比例**，s 为该部分的局部加速，则无其他变化时：

~~~text
end_to_end_speedup = 1 / ((1 - f) + f / s)
maximum_speedup   = 1 / (1 - f)
~~~

这是筛选上限的模型，不是预测。kernel 时间相加可能重复计算并发，f 应从对应真实阶段的关键路径/忙碌并集取得。

例如 f=5%，局部快20%（s=1.2），整体仅约快0.84%；即使局部无限快，上限也只有约5.26%。因此不能看到一条 load 少几条指令就直接安排完整优化项目。

T42 的旧 f 不进入本轮计算。

### 12.2 本附录的筛选与采用标准

下面是本方案建议在看候选结果前冻结的研究门，不修改原 G2/num-3/num-4L。

| 阶段 | 建议条件 | 不满足时 |
|---|---|---|
| 静态准入 | 明确改变目标读取/地址机制，且真实路径会执行 | NO_BENEFIT 或 DEFERRED |
| 微观筛选 | 目标局部中位时间改善至少5%，且超过A/A噪声；有合理机制解释 | 不扩大，最多一次有依据修正 |
| 端到端 pilot | 受影响阶段/桶存在可重复的正收益 | 无收益则停止 |
| 采用 | 正式受益桶整体加速至少3%，配对95% CI下界大于1.0；全部正确性门通过 | NO_BENEFIT |
| 回退控制 | 其他正式桶不出现超过3%的可重复退化；p95延迟与显存不出现有害变化 | 缩小静态分派范围或拒绝 |
| 证据完整 | case数、身份、hash、命中与所有子verdict齐全 | BLOCKED，不能PASS |

5% 局部门只用于节省实验成本，不能代替 3% 端到端门。3% 沿用项目的低收益停止尺度。CI 独立样本不足时只报 pilot，不把重复同一 prompt 30 次当作30个独立case。

对于只影响 prefill 的 DM-02，以 prefill/TTFT 所属正式桶判断收益，decode 作为无退化回归；不要强制用完整长生成时间稀释唯一被改的阶段，也不能把 prefill 收益标成 decode 加速。

### 12.3 最多两轮

- 第一轮：基线与最少机制变体。
- 第二轮：仅针对第一轮确定的瓶颈修正一个因素。
- 仍低于门槛：NO_BENEFIT；保留证据与失败解释，删除试验默认路径。

“无收益”不意味着失败的研究。如果证明当前 SASS 已合理、缓存策略不影响请求或者短行 copy 不占热点，就已经完成该候选的验证。

### 12.4 可重新启动的条件

只有发生以下具体变化之一才重新启动已结案候选：

- T44/K13/K14 改变了真实数据流、kernel 或 working set。
- 工具链发生已独立验证的升级，目标 SASS 明显变化。
- 用户负载变为更高并发、不同 verify 长度或不同 quant family。
- 新 profile 显示该机制变为显著瓶颈。

“外部项目又发布了一篇优化文章”本身不构成重开理由。

## 13. 验证矩阵与语义保护

### 13.1 搬运等价与跨引擎对齐分开

| 比较 | 要求 |
|---|---|
| 当前基线 vs 本文搬运候选，同输入同状态 | 输出位模式、相关状态、路由及生成token严格一致 |
| decode 第0行 vs verify 第0行 | 继续满足 T45；所有必要visit和长度完整 |
| Graph vs eager | 对同一配置/输入满足当前契约；正式生产路径单独跑 |
| Astral vs 同资产 llama.cpp | 继承原 G2、num-3/num-4L，与自身搬运等价要求分开报告 |

若搬运候选改变了 FMA/归约顺序，即使跨引擎 KL 仍过门，也不算本轮搬运无损候选成功。应恢复顺序，或转为已有数值研究中的另一个任务。

### 13.2 最小覆盖

- 默认 T45，ASTRAL_DECODE_LEGACY 不设置。
- decode T=1；verify 总行2/4/8；需要时补全T=1…8。
- 单专家/多专家、重复 expert、cnt=0/1/8，以及mma3 count边界。
- 同一前缀的 p、p+1、chunk边界、SWA ring回绕与全局层。
- reset、连续请求、推测全部接受/部分拒绝/零接受后的下一步。
- plain、DSpark、DFlash2 的真实Graph回放。
- 当前资产实际 dtype 与scale极值，包含零/小值/正负值。
- sparse/无效row使用不同毒值，确保有效输出隔离。
- 不在性能run开启TAP/capture/probe；这些仅供失败归因。

### 13.3 Sanitizer 的用途与限制

DM-02 涉及 shared 与 cp.async，要求定向运行 memcheck、racecheck、synccheck，工具不支持的特性或权限问题记 BLOCKED/缺项。不能把 sanitizer 的 instrumented 耗时当性能结果。

检查通过仍需同步/读集合证明；没有报告不等于数学上证明所有调度均安全。本文不进行同步删除，不研究跨CTA自旋barrier。

### 13.4 跨binary的生产状态比较

同一个binary内decode=verify，不代表baseline=candidate：候选可能同时把两条路径改错。必须有独立跨binary门。

拟新增诊断命令及判定器：

~~~text
astral dm-state <model> <case.json> <out_dir>
python3 tools/dm/dm_state_judge.py --baseline <base_dir> --candidate <cand_dir> --case <case.json> --out <verdict.json>
~~~

case.json在看候选结果前固定model/草稿资产hash、token ID文件hash、capacity/tmax/R、mode、固定k、动作序列及checkpoint清单。mode为plain/dspark/dflash2；动作只复用现有Session的prefill/step/spec流程，不另写接受或rollback算法。选择能在基线触发指定接受/拒绝情景的真实fixture；候选必须触发相同情景，未覆盖不能计通过。性能adaptive策略另按第11节处理。

两个完整binary分别从新Session开始运行同一case。dm-state正常执行生产Graph，只在checkpoint完成后同步并导出状态；不能为取得逐层hidden而把生产Graph换成capture/TAP。逐层eager定位继续使用t45-diff，生产门检查最终logits与跨步骤状态。

checkpoint至少包括prefill后、decode第1/2/8/32步，以及推测部分/全部拒绝完成后和再生成一步。导出范围：

| 状态 | 比较范围 |
|---|---|
| logits和已提交token/pos | plain用Session::logits；推测轮用本轮有效spec_round_logits行；同时记host/device pos、info、out与待处理anchor |
| target KV | 每visit逻辑有效历史，按当前ring映射提取；global为已提交前缀，SWA为后续合法读取所需窗口 |
| 短卷积状态 | 四路当前raw history及写入位置，按现有reset/commit合同 |
| 草稿状态 | 当前实际启用的草稿KV/conv、已提交context history与有效长度；备用草稿同理 |
| 路由 | 诊断replay/相同eager输入中的有效expert ID与权重；生产Graph中由相关输出与状态验证，只有确有已有可读路由缓冲时才导出 |

推测logits的数据源必须单独处理：spec_next的verify写入sp.logits_all，forward在该分支返回，不更新s.logits。故Session::logits或普通dump-final-logits不能代表该轮verify。先记录实际执行的k_used，再从现有spec_round_logits或sp.logits_all只取0…k_used行；不能把为最大k分配但本轮未写的尾行计入。第r行的输入绝对位置是info[0]+r，预测下一位置；接受草稿数j=info[1]=out[0]-1，bonus来自第j行。接受后device pos=info[2]=info[0]+j+1，host pos应对应同步后的值。最后返回的bonus/新anchor尚未送入target，不加入target KV有效前缀；通过后续一步验证它被正确消费。[E01][E09]

scratch、padding、未初始化shared、不可达的拒绝KV行不参加字节相等；它们是否被误用由拒绝后下一步、毒化和sanitizer检查。不得比较整个allocation后把合法旧字节差异误判为回归。每个state entry记录name、dtype、shape、visit/slot、逻辑区间、精确byte length、文件hash；以little-endian原始位模式保存。不得用近似数值摘要替代比较；大型有效KV可流式逐块hash，保留可重新生成的binary/case与首个差异块原始值。

dm_state_judge先验证两侧case/model/config一致、binary/fatbin分别等于指定baseline/candidate身份，再验证预期checkpoint/状态清单完整且唯一，然后比较有效bytes。它允许两个binary hash不同，但不允许两边误指向同一个baseline。空state、缺checkpoint、shape差、非有限有效float、任何有效byte差均拒绝。负fixture保持baseline两路径均为0x3f800000，只把candidate的decode/verify都改为0x3f800001：两份binary各自T45检查通过，跨binary字节比较必须FAIL。若baseline与candidate一起被改成相同错误，纯差分本来无法发现，不能宣称此门具备该能力。

target导出方法放在Session所属inkling.rs模块；草稿Spec/Df2的私有kc/vc只能由dspark.rs、dflash2.rs各自新增pub(crate)只读快照方法提供，Session调用并组装总清单，不扩大字段公开范围。CLI负责case调度与文件序列化。它只用于正确性run，不用于性能计时。普通路径复用dump-final-logits，推测路径复用spec_round_logits和原接受流程，避免再建另一套推理算法。

### 13.5 显存和上下文

- 记录 steady、prefill peak、graph capture peak、replay数据/工作区额外bytes。
- DM-01 和 DM-03 预期不新增模型驻留；若有padding/额外buffer则已超出其最小范围，单独立变量。
- DM-02 原版 shared allocation 不变，不能虚报节省显存。
- 不为了跑128K改变draft权重或关闭正常功能，再把结果归给搬运优化。
- A/A 与A/B固定capacity/tmax；原始实际峰值必须写出。

## 14. 命令与证据模板

### 14.1 已有命令：先做身份检查

以下仅是后续执行模板，不表示本次已在4090运行。路径从现场已存在的 env.sh 取得；不要复制到本次无GPU工作环境后声称完成。

~~~bash
source "$HOME/inkling-lab-v3/env.sh"
guard

cd "$LAB/src/astral"
git status --short
git rev-parse HEAD
"$NVCC" --version

export ASTRAL_CUDA_ARCHS=89
cargo build --release -p astral-cli

guard
./target/release/astral version
sha256sum ./target/release/astral

rg --files --hidden --no-ignore target/release/build -g 'gemv.fatbin'
~~~

如果不是干净源树，先保留完整diff并记录hash，不执行自动reset。寻找fatbin时，必须确认它来自本次构建的include_bytes引用；出现多条同名路径，先消除歧义再采集。

### 14.2 已有命令：实际 fatbin 反汇编

~~~bash
# DM_FATBIN 由当前构建引用精确解析，不能随意取搜索结果的第一条。
sha256sum "$DM_FATBIN"
"$CUDA_HOME/bin/cuobjdump" --dump-sass "$DM_FATBIN" > "$DM_RUN/gemv.sass"
"$CUDA_HOME/bin/cuobjdump" --dump-resource-usage "$DM_FATBIN" > "$DM_RUN/gemv.resources.txt"
~~~

DM_RUN 是本轮专用结果目录。若工具位置/选项不同，先记录版本及help，不能在不说明的情况下另用工具链重新编译源文件代替实际产物。

### 14.3 已有命令：T45 诊断入口

~~~bash
./target/release/astral t45-diff "$A1" 1000 7 @"$DM_IDS" > "$DM_RUN/t45.jsonl"
~~~

此命令只有在第9节严格输出/判定实施后才能充当本轮硬门。DM_IDS 至少包含 p+k+1 个有效token；当前命令是eager诊断，仍须单独运行生产Graph回归。

### 14.4 拟新增命令：回放与判定

以下命令在 DM-00 实施后才存在：

~~~bash
python3 "$PKG/tools/dm/dm_manifest.py" check "$DM_RUN/manifest.json"
./target/release/astral dm-replay "$DM_BUNDLE" "$DM_RUN/replay.json"

python3 "$PKG/tools/dm/dm_t45_judge.py" \
  --input "$DM_RUN/t45.jsonl" \
  --manifest "$DM_RUN/manifest.json" \
  --out "$DM_RUN/t45_verdict.json"

python3 "$PKG/tools/dm/dm_state_judge.py" \
  --baseline "$DM_BASE_STATE" \
  --candidate "$DM_CAND_STATE" \
  --case "$DM_CASE" \
  --out "$DM_RUN/state_verdict.json"

python3 "$PKG/tools/dm/dm_collect.py" \
  --run "$DM_RUN" \
  --required "$DM_RUN/required_checks.json" \
  --out "$DM_RUN/verdict.json"
~~~

所有内部subprocess使用显式返回码；有pipeline时启用pipefail并检查原命令。总汇总不能因最后一条命令成功而覆盖前面的失败。

### 14.5 Profiler 模板

先查本机版本、选项与指标：

~~~bash
ncu --version
ncu --list-sections
ncu --query-metrics
nsys --version
~~~

针对缓存复用的**独立回放**，在当前版本确认支持后可使用：

~~~bash
ncu --replay-mode application --cache-control none --clock-control none \
  --section MemoryWorkloadAnalysis \
  --target-processes all \
  --export "$DM_RUN/replay_cache" \
  ./target/release/astral dm-replay "$DM_BUNDLE" "$DM_RUN/profiled_replay.json"
~~~

这不是Graph整体采集命令。Graph mode、range mode另按本机兼容矩阵选择，不假定所有source metrics均可用。不能把profiled_replay.json的耗时作为正式速度。

### 14.6 必须保留的证据

| 文件 | 内容 |
|---|---|
| manifest.json | commit/diff/binary/fatbin/toolchain/model/template/token IDs/flags/Graph/容量身份 |
| hypothesis.json | 单变量、预注册阈值、目标机制、负载桶、停止条件 |
| dispatch.jsonl | 实际kernel/shape/variant/fallback |
| compiler.txt、gemv.sass、gemv.resources.txt | 真实编译与资源 |
| profile/ | 原始 nsys/ncu 报告与具体模式 |
| replay.json、positions.jsonl | 微观结果和逐位置数据 |
| paired.csv、stats.json | 单stratum配对输入及统计 |
| checks/ | 每个子检查的rc、原始verdict、输出路径 |
| verdict.json | 汇总状态与理由 |
| evidence.sha256 | 所有输入/输出hash及可恢复路径 |

大logits/fatbin/profile可留实验目录、不进Git，但须可恢复。只有hash而没有文件或可逐位重建的输入/二进制，不算完整证据。

### 14.7 总 verdict 最小结构

~~~json
{
  "schema": "dm_verdict_v1",
  "experiment": "DM-01-C1",
  "status": "NOT_RUN",
  "reason": "proposal_only",
  "identity_verified": false,
  "candidate_hit": false,
  "bitwise_gate": null,
  "g2_gate": null,
  "performance_gate": null,
  "baseline_binary_sha256": null,
  "candidate_binary_sha256": null,
  "baseline_fatbin_sha256": null,
  "candidate_fatbin_sha256": null,
  "strata": [],
  "raw_evidence": []
}
~~~

这是未执行模板，null不是通过。执行后所有required项必须有匹配身份的实际证据，否则拒绝。程序退出0仅用于完整PASS；失败、证据不全、身份失配采用明确非零退出码，并与现有工具约定保持一致。

## 15. 调度、组合与回退

### 15.1 不打断主线的安排

| 时机 | 可以做什么 |
|---|---|
| 现在，CPU并行 | 去重、判定fixtures、当前源树产物规则、读集合/地址范围证明 |
| 下一个自然GPU空档 | DM-00短基线、A/A及当前热点复测 |
| T44之前或之后的独立空档 | 有热点依据的DM-01 pilot；不得延误T44 |
| T44/K15完成后 | 重新确认缓存working set，旧pilot不能直接当最终结论 |
| K13实施窗口 | DM-02作为mma3搬运子实验，先与INT8算术改造分开 |
| 任意空档但有SASS证据 | DM-03；已合理就结束 |
| 单项胜出之后 | DM-04集成与组合回归 |

研究可并行，GPU测量不可并行。不安排新的训练、全模型下载或多后端迁移。

### 15.2 组合必须重新测

若缓存策略和行搬运都胜出，至少比较：

| 组 | cache policy | row guard |
|---|---|---|
| B | off | off |
| C | on | off |
| R | off | on |
| CR | on | on |

不把单项speedup相乘。guard减少流量后，缓存策略的收益可能消失；K14融合或T44压缩后亦同。

### 15.3 默认值与回退

- 变体用明确的编译期常量或现有分派机制，默认保持原路径。
- 新开关名在实施时登记，不能复用含义不同的旧 ASTRAL_* 名。
- 策略/变体在会话创建与Graph捕获前固定；改变后重建对应图，不假定已有图会自动更新。
- 每个可归因改动独立提交，并记录选中的fatbin与命中符号。
- 基线binary保持可恢复；回退使用对应完整binary/配置，不在已有Graph上混装旧新指针。
- 若本轮未使用APW，不增加APW状态；使用时沿用原方案的节点属性/恢复要求。

### 15.4 最终交付判定

单项只有三类有用结论：

1. **PASS：**满足语义、证据与性能门，明确适用family/shape/负载桶。
2. **NO_BENEFIT：**候选正确但收益不足，或已经生成预期机器码无需再改。
3. **FAIL/BLOCKED/DEFERRED：**分别说明违反契约、证据/条件不足、或不值得当前启动。

不把“kernel更快但用户请求更慢”“只是更高cache hit”“工具没有报错”写成PASS。

## 16. 可直接交给后续 AI 的执行说明

> 阅读本文件，以及当前4090-report的AGENTS、07_tasks、05_validation和08_runbooks。核对最新用户授权、现场生产状态、引擎与计划版本，不自动拉取/升级或覆盖已有工作。
>
> 本任务只落实gn-kernels数据搬运增量。先执行DM-00：修严格证据入口、绑定当前NVCC fatbin、取得T45真实热点。现有K12的8B加载/分K方案已NO_BENEFIT，不得重做；小热点L2、K10、K13、K14、K15不重复立项。
>
> 优先研究DM-01：当前gemm_items<NVFP4>中qs载入的缓存策略，aux/QAct/算术/形状先不动。只有SASS与计数支持才做第二轮aux变化。
>
> DM-02在K13窗口执行：仅给mma3的B复制加j<8×ceil(count/8)条件，保留最后8行组的remap，A/aux/commit/wait/barrier/MMA/merge均不变。先完成读集合证明和毒化负控。
>
> DM-03只有实际SASS存在冗余地址指令才做；64位base/stride/ABI不变，范围证明失败就回退。若编译器已生成合理指令，NO_BENEFIT结案，不为了交付代码硬改。
>
> 所有搬运改动要求相对当前基线逐位一致，T45 eager诊断之外还要跑生产Graph、草稿拒绝与状态回归。旧t45-diff或t16_g2返回0不能单独判PASS。
>
> 使用预冻结门槛、case配对统计、无profiler端到端计时。每项最多两轮。DM-01以预注册请求/输出token指标、DM-02以预注册prefill主指标验收，收益不足3%则NO_BENEFIT，其他阶段须无退化；不削弱现有数值规则，不修改模型资产、驱动、时钟或服务授权。证据、命令、hash、失败结果均保留。
>
> 在当前授权范围内完成研究与实现准备；任何对外发布仍遵守项目现行授权。本文本身不是推送、升级或更换模型的额外授权。

## 17. 来源与证据索引

### 用户工程

- **[E00]** [引擎 d1f4012 提交](https://github.com/lkyprogramer/inkling-4090-engine/commit/d1f4012bc1d04ff49139525f77e5fb5b9296877f)：T45的提交说明和代码身份。
- **[E01]** [inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/model/src/inkling.rs)：默认dispatch、Graph、KV、visit与capture。
- **[E02]** [gemv.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels-src/cu/gemv.cu)：q8_multi_t、gemm_items、mma3、legacy加载策略。
- **[E03]** [ops.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels/src/ops.rs)：SoA、QAct、实际内核分派。
- **[E04]** [inkling.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels-src/cu/inkling.cu)：FP16 KV、split attention、同步与模型算子。
- **[E05]** [build.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels-src/build.rs)：NVCC fatbin、include_bytes、host-only分支、编译参数。
- **[E06]** [gpu模块](https://github.com/lkyprogramer/inkling-4090-engine/tree/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/gpu/src)：CUDA模块与Graph生命周期。
- **[E07]** [模型规格](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/docs/design/spec/06-model-inkling2-mini.md)：shape、专家数与循环结构。
- **[E08]** [CLI main.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/cli/src/main.rs)：t45-diff、version、selftest、现有kbench范围。
- **[E09]** [dspark.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels-src/cu/dspark.cu)：接受、anchor、info/pos与卷积commit语义。

### 已有计划与证据

下列链接均固定到同一个4090-report提交，避免使用不断变化的main/blob链接混淆状态。

- **[P00]** [实验室固定目录](https://github.com/lkyprogramer/CodexGame/tree/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0)。
- **[P01]** [AGENTS.md](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/AGENTS.md)：实验合同。
- **[P02]** [07_tasks.md](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)：v3.0.27、T42/T43/T45/K12执行记录和剩余主线。
- **[P03]** [05_validation.md](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/05_validation.md) 与 [08_runbooks.md](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md)：数值/统计协议与现场授权。
- **[P04]** [04_astral_fork.md](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md)：K1—K17，已有pipeline/tile/fusion与硬件边界。
- **[P05]** [Gemini KV补充](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Gemini_KV_Supplement_20261128.md)：§5.2否定整个core常驻L2，§12.1已有小热点L2实验。
- **[P06]** [T45长文原始结果](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t45/results/t45_long.txt)、[T45 SHA身份](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t45/results/t45_sha.txt)和[P02]中K12执行记录；这些是既有运行记录，本次未独立复测。
- **[P07]** [Mirage/TileLang/Basalt方案](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md)：SoA去重、GU融合、布局和persistent边界。
- **[P08]** [量化与上下文评估](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Quantization_Context_Assessment_20261128.md)及[实施方案](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md)：新格式、KV与长上下文主线。
- **[P09]** [Unsloth协议补充](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md)：模型/协议与既有研究范围。
- **[P10]** [t16_g2.sh](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t16/t16_g2.sh)：顺序子脚本与退出码传播问题。
- **[P11]** [paired_stats.py](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/paired_stats.py)：case级配对统计与qualification边界。

### gn-kernels

- **[G01]** [Data Movement: SASS Notes](https://github.com/gau-nernst/gn-kernels/blob/be171b440c73a30c0a253457b47e1e29ca434dd9/docs/data_movement.md)：加载/缓存/地址/掩码复制的观察。
- **[G02]** [sm80_mm.py](https://github.com/gau-nernst/gn-kernels/blob/be171b440c73a30c0a253457b47e1e29ca434dd9/gn_kernels/cutedsl/sm80/sm80_mm.py)：大tile的CuTe流水示例。
- **[G03]** [memory_ordering.md](https://github.com/gau-nernst/gn-kernels/blob/be171b440c73a30c0a253457b47e1e29ca434dd9/docs/memory_ordering.md)：同步观察，仅作理解，不作为删同步的许可。

### NVIDIA 官方

- **[N01]** [CUDA 12.8.1 PTX ISA归档](https://docs.nvidia.com/cuda/archive/12.8.1/parallel-thread-execution/index.html)：与本项目工具链相匹配的cp.async/cache/地址语义。
- **[N02]** [当前PTX ISA](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html) 与 [Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html)：架构边界；当前规范的新特性不倒推到旧工具链。
- **[N03]** [L2 Cache Control](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/l2-cache-control.html)：APW、hitRatio、容量查询与恢复。
- **[N04]** [Nsight Compute Profiling Guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/)：replay、缓存、Graph、计时与指标限制。
- **[N05]** [Nsight Compute CLI](https://docs.nvidia.com/nsight-compute/NsightComputeCli/) 与 [Compute Triage Guide](https://docs.nvidia.com/nsight-compute/ComputeTriage/index.html)：本机选项确认及不同工具计时差异。

### 证据边界

本方案区分了四类内容：固定代码的可见行为、仓库已有实验记录、官方语义、需要新实测的假设。所有新增性能实验仍为NOT_RUN。没有把5090 copy-only、历史T42热点或已失败K12变体转换为本项目的新收益。
