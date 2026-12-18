# Qwen4 / RTX 4090：后续底层架构与优化探索执行方案

**独立文档 · 2026-12-14 · v1.0 · 源码与台账复核版**

**适用对象：** `lkyprogramer/inkling-4090-engine` 的 `q4-m0`，RTX 4090 24GB、主机内存 64GB，普通 Qwen4-35B-A3B 的现有服务路径，并为后续固定深度 Loop 研究保留兼容边界。  
**执行原则：**继续当前 Limit First 的 L 阶段；E 质量工作并行，Q/Loop 在 L 的退出条件成立后推进。本文编号不占用正式台账编号。  
**本次完成：**重新读取分支、核心 Rust/CUDA 源码、正式台账、部署及实验回执、前序方案，以及相关外部实现；复算文中内存与流量公式。  
**本次未做：**没有修改引擎、推送仓库、运行 GPU、停止或重启服务、恢复云 GPU 申请。本文的新增实现均是待执行方案。

> 证据约定：**源码事实**指已在固定提交中读取；**回执事实**指仓库记录的运行结果，非本次重跑；**推算**指明确假设下的计算；**提案**指尚未实现或验证。代码片段中的新增类型和开关均为设计示意，不是当前可用 API。

---

## 0. 结论：只保留有明确成本来源的增量

**现阶段最值得投入的是：MoE 输出的局部 FP16 落地、prefill indexer 的一次性半精度打包实验，以及支撑它们的相位内存复用与质量验收。现有 Session、ExecutionPlan、BumpScope 和事务模型足以承接这些改动。**

当前不需要建立新的通用异构执行引擎。全 GPU 常驻专家、PLE 主机读表重叠、前缀复用、会话停放、state-only commit、固定 Loop 执行计划已经存在。外部引擎中面向权重放不进显存的 CPU/GPU/SSD 调度，尚不能转化为本项目的近期净收益。[E-load] [E-plan] [E-session] [R-431]

### 0.1 推荐工作包

| 顺序 | 工作包 | 要解决的具体问题 | 最小交付 | 继续条件 |
|---|---|---|---|---|
| W0，随 W1 做 | 绑定当前基线、补局部内存和路径合同 | 旧静态容量模型不能完整描述当前 IQ 专家、hybrid head、alias、FP16 scratch | 一张真实布局表、候选身份、可核对的 dispatch 计数 | 能证明新增 typed view 没有越界、没有额外映射峰值 |
| W1，优先 | P1 prefill MoE down 直接输出 FP16 | `y` 的写入与 combine 读取仍是 F32 | 支持已选定 IQ down 核的 FP16 epilogue；普通/融合两类消费者；split-K 明确回退 | B 类质量门、真实 HTTP 收益、decode 保护同时通过 |
| W2，W1 判定后 | indexer phase-local half packing | 同一批 Q/K 被多个 score tile 重复从 F32 转成 F16 | 仅替换既有 `IDX_MMA=1` 路径的输入准备；复用已结束使用的 `qkvi` 区 | 转换成本确有价值；pack+score+top-k 总时间改善；输出逐位一致 |
| WQ，与 W0 并行 | 固定质量锚点与测试契约核对 | 相邻版本过门不能自动证明长期质量不漂移；9/11 简报有口径歧义 | 用已有回执/答案做 CPU 配对汇总；校准 CLAMP 和思考预算测试 | 先复现既有判分，再报告跨版本差异 |
| 条件项 | attention/index 小 kernel、进一步容量压缩 | 只有剩余实际热点或容量缺口才能说明值得做 | 一个热点、一个可归因候选 | 有更新后的成本预算，最多两轮有证据的尝试 |
| 后排条件研究 | 专家异构、Loop 局部性、跨层 KV | 当前没有足够的适用条件 | 先做需求与离线预算，不建立平台 | 模型/质量收益和容量约束发生实质变化 |

**投入建议：**先给 W0+W1 约 3–5 个工程人日；WQ 首轮约 0.5–1 人日。W2 先做不超过半天的指令/成本核对，通过后再投入约 2–4 人日。这些是设计、实现与整理证据的估算，不包含等待 GPU 窗口、完整质量门或定位异常的时间。不是承诺把全部候选做完。

**退出方向：**W1 无净收益就保留旧路径并结案；W2 的 pack 成本吃掉 score 改善就停止。不能为了挽救一个小实验，继续扩展成新的调度框架。

### 0.2 这份文档相对前序方案的实际变化

- SoloSpec 方案提出的 profiler 修正已采用；尾部重选已在 .429 判定无收益，不再重开。
- PLE 预热与普通读表重叠已经部署；锁页异步上传原型也已测过、无收益，不再当作新功能。
- 按当前 .431 顺序细化 `y16 → prefill indexer → 小 kernel`，不以旧计划页头或旧性能表覆盖新回执。
- 对 MoE 16 位化补齐 **PLE 共用缓冲、split-K、最终层普通 combine、独立的 y dtype 与 residual dtype**。
- 对 indexer 提出一个尚未在所读台账中发现测试记录的有限候选，并明确纳入旧 `IDX_MMA2/IDX_PF` 的负结果。
- 把“减少流量”“减少逻辑 buffer”“减少实际映射显存”分开核算，不重复报收益。[R-solo] [R-314] [R-317] [R-431]

---

## 1. 固定快照与当前实际

### 1.1 核实对象

| 对象 | 固定版本 | 证据用途 |
|---|---|---|
| 引擎 `inkling-4090-engine/q4-m0` | `bfbf94585ce4c62dba5686d76bfee2bb5fe06264` | 函数、分派、缓冲布局、CUDA 算术 |
| 台账 `CodexGame/4090-report` | `865e67de29d2582af850f95d9660854455938c4e`，v3.0.431 | 当前顺序、实验状态、部署门 |
| 最近部署回执 | HX39；binary SHA256 前缀 `669f8e75` | 证明当次上线使用 bfbf945 和 PF_F16S |
| 外部公开实现 `iamwavecut/ninfer-all` | `8b736a7a8a63ddc916738a3c15cc5577c607e67b` | 异构执行与缓存生命周期的对照 |
| 运行现场 | 本次未连接 GPU 主机/当前进程 | 不把仓库 HEAD 或历史部署回执冒充实时进程检查 |

引擎提交时间为北京时间 2026-12-14 14:47:07，台账提交时间为 16:25:05。后续开始实施时，重新绑定当时的 engine commit、有效配置、模型清单和运行二进制。若基线已前进，先重放本文的“已完成/不重做”表，只保留仍有效的增量。[S-engine] [S-lab] [R-hx39]

### 1.2 当前部署形态

HX39 的配置由既有 H-S 路径逐步叠加而来：稠密 Q8、GGUF IQ 专家、FP8 KV、Swift attention overlay、hybrid LM head、DFlash2 Q8 草稿、64K 草稿词表，普通 trunk，容量 206,848，prefill `tmax=4096`。此前已经引入 IQ_MRX、IQ_DQ、ROUTER_FUSE=2、层内小宽度并行以及小宽度 L2 预读。大 prefill 使用既有 P1 kernel 族。[R-gate39]

需要特别区分：

| 项目 | 当前事实 | 对新方案的影响 |
|---|---|---|
| 专家权重 | `experts_iq` 将每层完整专家栈上传 GPU，当前没有专家 miss 执行路径 | 不能直接用 offload 引擎的收益推导本机收益 |
| PLE | 主机文件/页缓存读表，已有 warm 与 GPU 执行期间准备下一 chunk | 新建缓存或预取器需要新的 exposed stall 证据 |
| HC residual FP16 | **源码条件是 t > 16**，且要满足 lazy/IRMS/MMA/FUSE 等约束 | 不能把所有 t>8 或所有 prefill 当作 FP16 |
| FP16 的限制 | 无 Loop、teacher、dump、trace、MTP；hidden=2048、四条 residual stream 等 | 新路径不能偷偷覆盖诊断和 Loop |
| `x` 与 `xb` | 两份分别分配 | 目前收益首先是流量，不是容量 |
| Prefix/park/commit | 都已有实现 | 不重复建设第二套状态管理 |
| `PF_PIN` | 源码支持；HX39 arm 未开启，旧实验无收益 | 不能写成现网已启用 pinned pipeline |

来源：[E-load] [E-stream] [E-ple] [E-build] [R-314] [R-gate39]。

### 1.3 HX39 说明了什么

| 指标 | 对照 A → FP16 候选 T | 正确解释 |
|---|---:|---|
| 200K 冷首个有效输出 | 17,049 → 16,486 ms | −3.3%，约 −0.56 秒 |
| 32K 冷首个有效输出 | 2,625 → 2,504 ms | −4.6% |
| 200K 追问 | 81 → 81 ms | 这组记录无变化 |
| 57 个输出相同的请求，decode | 33,112 → 32,658 ms | T/A=0.9863 |
| 全部 444 个配对请求，decode ms/token | 1.7934 → 1.7967 | T/A=1.0018，在门槛内 |
| Greedy 题集 | 349/420 → 356/420 | 总分增加，但不能外推全任务质量提高 |
| Think 题集 | 97/105 → 94/105 | 在该工程门容忍范围内，不能说完全无损 |
| 回执结论 | DEPLOY | 当前后续优化应以 HX39 T 为近端对照 |

这是重新读取的回执，不是本次复测。合理结论是：**冷 prefill 改善，decode 在合同内没有实质退化，质量通过既有工程门。**不能概括为“所有输出不变”或“质量全面提高”。[R-hx39]

### 1.4 旧时间账的用途与时效

w18 使用更早的 `efe72fc`，200K 实验室 GPU kernel 时间 17.904 秒，其中专家 3.901、稠密 Q8 3.016、HC/合并 2.829、GDN 2.087、注意力 1.908、indexer 1.426 秒。实验室还把全文喂给草稿，额外含 1.191 秒；生产已有 DFEED_TAIL/DFEED_LAST。因此 **1.426 秒只用来说明 indexer 值得排在后续，不当作当前 HX39 上的精确收益池**。[R-w18]

旧权重账 3.234GB/步纠正了遗漏 HC 的错误，但后来 hybrid head 已改变实际读取路径。新判断应读取当前矩阵类型与尺寸，并使用同一次运行的真实字节和时间。不能沿用旧分母，再把新速度解释为新的“带宽极限完成度”。[R-limit] [E-load]

---

## 2. 当前底层架构：已经具备什么，改动应该落在哪里

### 2.1 实际调用关系

| 层次 | 当前源码入口 | 主要职责 | 本方案接入范围 |
|---|---|---|---|
| HTTP/worker | `api/qwen4engine.rs::run_job/run_tokens` | 会话恢复、prefill、draft、verify、commit、输出 | 复用现有门与请求摘要，不改协议语义 |
| Session | `session.rs::launch/launch_kernels/prefill_chunks` | 上传输入、图选择、逐 visit 执行、阶段结束同步 | 传递小范围执行角色和候选资格 |
| 执行计划 | `plan.rs::ExecutionPlan/Visit` | 权重层、状态槽、PLE 与 tap 对应关系 | 保持结构；不增加状态共享 |
| 层内执行 | `layer_forward/hc_step` | PLE、GDN/QSA、MoE、HC 的次序与融合 | W1 格式传递、W2 打包时点 |
| 算子分派 | `kernels/ops.rs::Gemv::launch_mma`、`kernels/qwen4.rs` | shape/type/split 路径、尺寸检查、CUDA ABI | 局部增加受支持的输出/输入格式 |
| CUDA | `cu/gemv.cu`、`cu/qwen4.cu` | 实际累加、写回、归约和索引 | 精确限定改动的数学步骤 |
| GPU 内存 | `gpu/lib.rs::BumpScope`、`gpu/vmm.rs` | VMM 范围、typed buffer、映射高水位 | 复用既有 carve/alias 能力 |

下图强调的是所有权，而不是建议新增模块：

```mermaid
flowchart TD
  P["ExecutionPlan：visit 顺序"] --> W["weight_layer：共享只读权重"]
  P --> S["state_slot：每次访问的独立状态"]
  P --> X["Session：当前执行阶段"]
  W --> X
  S --> X
  X --> B["Scratch：相位内可复用缓冲"]
  X --> T["事务：verify / commit / rollback"]
  T --> C["Checkpoint / PrefixCache / Parked"]
  C --> S
```

### 2.2 三种身份不能混用

| 身份 | 当前含义 | 允许复用什么 | 不允许由此推导什么 |
|---|---|---|---|
| `weight_layer` | 同一物理层的只读参数 | Loop 多次访问同一套权重 | 不代表每遍的 KV/GDN 状态相同 |
| `state_slot` | 某次 visit 拥有的递归/KV 状态 | 同一会话、同一正确边界的恢复 | 不能跨 pass 隐式共享 |
| scratch 相位 | 临时结果从生产到最后消费的区间 | 最后一次消费后复用物理地址 | Host 函数返回不代表 GPU 已消费完成 |

`ExecutionPlan::check` 明确检查每个 GDN/QSA 状态槽只能由一个 visit 拥有；`looped` 为额外 pass 分配独立槽。以 core `12..28` 为例，每多一遍增加 16 个 visit，其中 12 个 GDN、4 个 QSA。权重早已共享，状态有意隔离。[E-plan]

`fingerprint()` 覆盖计划字段，不覆盖完整模型、量化、tokenizer、采样器或运行环境。实验身份继续复用现有 IDENTITY/二进制/有效环境/模型清单，不另造一个万能 plan hash。[E-plan] [R-solo]

### 2.3 必须保留的事务边界

一次 verify 可以写出候选位置的 KV 和中间状态，但真正提交只到接受前缀。现有 state-only commit 保存 GDN/PLE 必要记录，部分接受时恢复并重放被保留的状态更新；QSA 的未来行靠有效边界屏蔽并在后续覆盖。草稿只接收已提交的上下文。[E-session]

本方案的 y 与 packed Q/K 都是单次 launch/阶段临时结果：

- 不进入 checkpoint、park 文件或 PrefixCache。
- 不成为跨请求复用的隐含状态。
- 被覆盖后不得由延迟 consumer 再读。
- kernel 启动后的失败沿用 Session poisoned/reset 处理；不能继续发布 token。
- 不能在失败后直接切换旧 dtype 解释已经写出的新格式数据。

---

## 3. 外部借鉴的裁决

### 3.1 Axel 与 NInfer 提供了不同层级的证据

Axel 官方自报的 748B 演示使用一张 RTX 4090、EPYC 9534 和 **468.1GiB 主机驻留内存**；创始人说明 DSpark 已开启，当前引擎闭源。它证明的是特定整机和负载的作者结果，不能据此还原其内核、推断本机 64GB 的可行性，或把其数字当作 plain decode。[X-axel] [X-hn]

NInfer-all 则有可读源码：`ExpertSplit` 对 host miss 的 CPU 与 DMA 时间拟合并分配；`ExpertCache` 用事件完成控制何时发布新专家映射；`ExpertTier` 区分 prefill 与 decode 热度；有界 n-gram 预取把提示与需求读取分开。[N-split] [N-cache] [N-tier] [N-prefetch] [N-table]

这些实现的价值应落到 **成本口径和正确性约束**，而不是模块数量。

### 3.2 真正适合吸收的原则

| 外部机制 | 在本项目的实际吸收方式 | 当前不扩展的部分 |
|---|---|---|
| 以关键路径评价 CPU/DMA 分配 | W1/W2 测完整 phase，计入转换、额外读取和分派 | 当前没有 miss，不接入 CPU 专家控制器 |
| wide-call 空间可借用但须收回 | 用明确生命周期复用 y/qkvi 的物理区 | 不建立通用 Residency Manager |
| 数据复制完成后才发布地址 | 新 consumer 只读取本次 producer 完成的格式 | 不加入设备轮询或异构事件网络 |
| prefill 热度不淹没 decode | 若将来做离线容量研究，分别统计两类访问 | 不恢复已被 .428 拒绝的纯 MoE 诊断项目 |
| 预取是可丢弃提示 | 未来有新 I/O stall 才考虑扩展已有 prepare | 不再做普通 PLE 双缓冲/大 row cache |
| 明确 CPU/GPU 算术合同 | 任何未来 CPU 执行按格式、width、累加顺序分类 | 不把异构执行笼统称为逐位优化 |

NInfer 的 native CPU experts 注释明确承认与 GPU 数值不同，只有显式配置才转移；某些 GGUF 窄调用逐位一致依赖专门匹配的算术。数据格式相同并不自动保证数值相同。[N-hybrid] [N-miss]

### 3.3 当前暂不投入的架构方向

**专家 CPU/GPU/SSD 管理。**只有选定了质量收益明确、现有 GPU 常驻放不下的模型，且 64GB 主机容量与带宽预算成立，才值得重开。初步动作应是已有模型文件字节预算与离线模拟，不先写平台。

**DeepSeek 式跨层 KV producer 或 prefill span。**它依赖模型本来就有的生产者/消费者拓扑，或靠多 chunk 摊薄 host 专家传输。本项目独立 QSA 状态、GDN 递归与当前常驻权重不满足同样条件。改变 `state_slot` 共享属于模型语义研究。[N-deepseek] [E-plan]

**重新安排 Loop 层序以“提高局部性”。**权重相同不代表计算可交换；改变 visit 顺序会改变模型。以后若 Loop 质量收益成立，只能在不改变依赖的前提下研究缓存和物理放置。

**persistent/megakernel。**.425 已给出不做的结论，.426 的实际 verify 时间线 GPU 忙约 98.6%。单凭 kernel 数量多，不足以重开大调度器。[R-limit]

---

## 4. W0：只为本轮候选补齐必要合同

### 4.1 基线清单

沿用现有 IDENTITY 和 gate 资产，补充本轮需要的字段，不创建第二套日志系统：

- engine/package commit、二进制 SHA256、有效环境规范化 hash。
- 底座、overlay、GGUF 专家、draft、词表、tokenizer/template 身份。
- `capacity/tmax/lmax`、KV 格式、head 格式、graph level、commit mode。
- 模型实际 `hidden/top_k/streams/index_heads/index_dim/compress`。
- candidate 开关、实际启用路径及 fallback 原因。
- 输入 token 文件 hash、请求预算、effort、采样和 stop 条件。

新计数限定为本轮决策所需，例如 y16 支持的 layer-row 数、split-K 回退的 layer-row 数、普通/融合 consumer 次数、打包字节和形状。优先在现有 CPU dispatch 已知处累计，不逐 token 复制 GPU routing，不引入同步文件写入。

### 4.2 当前 memory.rs 不能直接作为完整生产容量账

`memory::plan_with` 的静态 profile 仍按 NVFP4 专家项构建，P2 还假设 indexer block keys 是 FP8；实际运行的 block keys 是 F32，FP8 KV 每个 token/head 还带 F32 scale。hybrid head、IQ 格式、x/xb、别名、QAct、split workspace 等也需要实际对象口径。[E-memory]

`Session::state_ledger` 已准确核对其覆盖的状态子集，不应该替换它。增加的最小内容是：

| 项目 | 应取的口径 |
|---|---|
| 权重 | 实际 GemvMatrix/Weights 的 logical bytes；VMM carved/mapped 单列 |
| scratch | 每个底层 range 只计一次；列出别名成员和相位最大存活量 |
| x / xb | 当前分别分配，明确 128MiB / 64MiB 的配置示例 |
| QAct/split | 实际 reserve 和是否启用，不用统一估算常数 |
| 状态 | 复用 state_ledger；包括首次 verify 后的 snapshot/record |
| draft/taps/graphs | 附加与 warm 后的实际增量 |
| 主机 | PLE 文件/页缓存、常驻 RSS、pinned buffer 分开，不能直接相加 |
| 总量 | 同卡空闲条件下 device-wide 使用量校核；不把它当逐对象分解 |

`BumpScope::finish()` 已能返回 `carved/mapped`；scratch 构建目前未保留这个回执。局部保存并输出即可，不需要新 allocator。[E-gpu] [E-build] [E-ledger]

### 4.3 最小相位表

| 物理区 | 第一种用途 | 允许覆盖的时点 | 第二种用途 | 必须保持 |
|---|---|---|---|---|
| 原 y range | PLE 的 F32 临时值 | PLE gate/conv/add 全部完成后 | MoE 的 y32 或 y16 | 当次 MoE consumer 全部结束前不再改格式 |
| qkvi range | QSA 投影输出 F32 | attn_prep 与 idx_prep 都消费完之后 | W2 的 packed Q/K | 保持到全部 indexer query group 完成 |
| 其余 scratch groups | PLE/GDN/QSA/MoE 各组 | 当前代码规定的相位边界 | 下一组 | 不覆盖仍被旁路 stream、记录拷贝或 tap 使用的数据 |

这里的“完成”由同一 CUDA stream 的顺序或明确 event 保证。Host 函数返回、Rust 借用结束都不能代替设备依赖证明。

---

## 5. W1：MoE y 的 FP16 落地与直接消费

### 5.1 精确目标

当前 P1 MoE down 的每个输出累加完成后写 F32 `s.y`，combine 再读它。新路径只改变这次中间结果的存储：

```mermaid
flowchart TD
  A["原 IQ down：F32 累加"] --> B{"本次支持 y16？"}
  B -->|是| C["一次 RNE 转换，直接存 FP16"]
  B -->|否| D["原 F32 输出"]
  C --> E["带格式的 MoE 输出"]
  D --> E
  E --> F{"消费方式"}
  F --> G["普通 combine：F32 累加"]
  F --> H["融合 HC inject：F32 累加"]
```

**W1 属于 B 类。**与旧 y32 的输出不要求逐位一致；但应准确等于“原 down 累加结果按合同转换一次，再按原 consumer 顺序计算”的候选参考。router 权重、shared expert 输出、FMA 顺序、HC 计算和 invRMS 不随本项改变。

### 5.2 必须修改或核对的入口

| 文件/函数 | 当前行为 | W1 要求 |
|---|---|---|
| `session.rs::build`，约 2290 行 | y32 位于 alias arena 最前面 | 在同一 range 增加受检查的 y16 typed buffer |
| `layer_forward`，约 4340–4349 行 | PLE gate/conv/add 使用 y32 | 保持 F32，不受 MoE dtype 改动影响 |
| `layer_forward`，约 4566 行 | P1 down 调用 `launch_mma` | 选择支持的 FP16 epilogue，明确返回实际格式 |
| 同文件 4591–4598 行 | sorted/DQ/grouped/普通路径输出 y32 | 第一版继续旧路径 |
| `Gemv::launch_mma`，2251–2400 行 | 选择 IQ kernel，可能 split-K | 共用或提取 dispatch 决策，避免两套 split 算法漂移 |
| `gemv.cu::gemm_iq_s8` | float 输出、partial/atomic 处理 | 仅最终无 split 写回支持 half |
| `qwen4.rs::moe_combine` | 普通 combine 读取 float y | 增加独立 y16 reader，F32 累加 |
| `qwen4.rs::moe_combine_inject_inv` | residual 可以 16 位，y 仍 float | y dtype 与 residual dtype 分开选择 |
| `hc_step`，约 4270–4283 行 | 先尝试融合，失败转普通 combine | 两条分支使用同一个已发布输出格式 |

最后一层没有下一层的 lazy HC 条件，不能只实现最常见的融合 consumer。关闭 COMB_INJ、形状不满足融合、最终层和未来 fallback 都必须有明确支持或回退。[E-y] [E-mma] [E-q4ops] [E-gemv]

### 5.3 最小数据合同：两个 dtype 轴，不能用一个布尔值猜

建议新增私有的轻量类型，名字供实现时调整：

```rust
// 设计示意；尚不存在于当前源码。
enum MoeOutKind {
    F32,
    F16Rne,
}

struct DeferredMoe {
    top_k: u32,
    shared_gate_offset: usize,
    shared_gate_stride: usize,
    out_kind: MoeOutKind,
}
```

关键不是名称，而是以下规则：

1. 每次 launch/每次 MoE 开始时输出状态无效。
2. 在 producer 的 kernel 族、split、大小、buffer 检查完成后决定格式。
3. producer 启动成功后记录本次格式；consumer 必须使用这个格式。
4. deferred combine 同时携带格式，不依赖 `s.xbf`。
5. 普通或融合 consumer 完成后令本次格式失效。
6. PLE 从不读取这个 MoE 格式标记，继续使用其明确的 F32 view。

如果实现者倾向让 producer 返回带类型的 view，也可采用；不要为这一个数据边界将所有 GEMV 泛化成新的全局 dtype 框架。

### 5.4 资格与回退：先窄后宽

第一版限定：

- 普通 trunk 的 prefill，执行角色明确为 Prefill。
- `t > 16`，无 teacher/dump/trace/Loop/MTP。
- SCRATCH_ALIAS 已启用，两个 consumer 都支持该格式。
- 实际 down 矩阵属于本次实现并验证的 IQ kernel 族。
- 实际分派的 `split_count == 1`。
- 不处于 verify、state-only recording、重放或图捕获路径。

仅凭 token 数量判断 Prefill 不充分：CLI 可以产生大宽度 verify/score。可在 Session 私有调用链增加小型 `LaunchRole`，或者传递等价的显式资格参数；不使用调用结束后容易残留的全局标志。所有未知角色默认旧路径。

**回退在 producer 启动之前决定。**unsupported type、split、range 不足时写 y32，随后 consumer 读 y32。执行失败后不能继续用另一格式补算半个结果；沿用请求失败和 poisoned/reset。

### 5.5 split-K 不能顺手改成 half 累加

当前 `launch_mma` 在 grid 不足时会把 K 分段：

- 有 workspace：各 split 写 F32 partial，随后 `sum_splits_f32`。
- 没有 workspace：向清零的 F32 y 做 atomicAdd。
- split 数还受 workspace 容量约束。[E-mma]

因此第一版不支持 split>1。不要为了进入 y16 关掉 split-K，也不要让每个 split 先转 half，更不能改成半精度 atomicAdd。

若后续统计证明 split 回退占据可观的 prefill 成本，单独扩展“F32 partial → 原有有序 sum → 最后一次转换”。这仍需独立验证。原子路径不作为第一轮扩展目标。

### 5.6 内存设计：复用原 range，先争取流量收益

当前 `tmax=4096, k=8, h=2048`：

```text
y32 = 4096 × 8 × 2048 × 4 = 256 MiB
y16 = 4096 × 8 × 2048 × 2 = 128 MiB
```

直接新分配 y16 会额外增加 128MiB。更小的实现是利用已有 `BumpScope::set_carved`：

1. 保存原 y 起点。
2. 按原方式分配 y32，保存 `after_y`。
3. 将 carve offset 回到 y 起点，分配 y16 typed buffer。
4. 校验 y16 的范围完全包含在原 y32 range 内。
5. 恢复 `after_y`，按原布局分配其他对象。

这样保留 PLE 与所有旧路径容量，不新增该部分映射峰值。**第一版不能宣称省下 128MiB 显存**；它减少的是选中执行路径的写读字节。alias=0 时明确不启用 W1，不临时无声新增完整 y16。[E-build] [E-gpu]

### 5.7 数值与异常合同

- F32 累加结束后只转换一次，采用明确的 round-to-nearest-even。
- 第一版建议使用普通 IEEE half 转换；真实超范围或非有限值使该候选进入调查，不用静默 clamp 掩盖。
- 若选择与 HC 相同的饱和写入，必须单列“饱和 FP16”变体，并记录转换前超限数和实际饱和数；不是无损处理。
- 不复用 w26 的 HC residual 最大值 2475 证明 y 的范围。那是另一个张量，且采样层/文本有限。
- 为 y 本身统计 max_abs、NaN/Inf、超过 65504 的计数与分层覆盖。统计构建与无探针计时分开。
- 现有 `--trace` 在 w26 有已知不可用路径；诊断应使用能够证明不改变待测分派的最小计数或专用 selftest，不把开启 dump 后被禁用的快速路径当成真实候选。[R-w26]

### 5.8 流量预算：值得一个有限实验，不能承诺加速

假设 40 层、204800 token、top8、hidden2048 全部进入新路径，每个 y 元素写一次、读一次，各少 2 bytes：

```text
ΔB = 40 × 204800 × 8 × 2048 × (2 + 2)
   = 536,870,912,000 bytes
   = 500 GiB
```

按既有 945.9GB/s 带宽基准折算：

```text
ΔB / BW = 0.5676 秒
```

这只是**名义逻辑流量的等效时间**，不是已知的实际 DRAM 流量减少量、端到端收益预测或硬上界。L2 命中、重复读取、转换、有效路径覆盖和并行重叠都会改变实测结果。相对于 16.486 秒是约 3.44% 的量级参考，不能写成“预期稳定提升 3.44%”。

实际报告必须使用：

```text
eligible_layer_rows
× top_k × hidden × 4 bytes
```

作为本次名义减少量，另列实际 kernel/HTTP 时间。先写 y32 再单独转换成 y16 不属于推荐实现，因为增加的读取和写入可能吞掉目标收益。

### 5.9 W1 最小验证矩阵

| 维度 | 必须覆盖 |
|---|---|
| 角色/宽度 | decode/verify t=1/4/8/16 旧路径；prefill 17/63/64/65/128/4096；最后不足一块 |
| kernel | 实际混合 IQ 格式；split1 与 split>1 回退；未支持类型 |
| consumer | 普通 combine、deferred 融合、最后一层、融合不适用 |
| residual | PF_F16S 开/关，y16 与 residual dtype 独立 |
| 布局 | alias 开/关；canary；已有 PLE 层；record/tap 不被覆盖 |
| 数值 | RNE 临界值、正负零、subnormal、最大有限值、非有限输入；F32 参考转换后比较 |
| 请求 | 32K/200K 冷请求；已有长上下文追加；小尾块和 mark 分割 |
| 语义 | 同候选内 spec==plain；部分接受/全拒绝/全接受；取消/异常 reset；prefix/park 的既有恢复合同 |
| 质量/性能 | 现有 B 类 EQ/HS 门；固定锚点追加报告；无 profiler HTTP 判定 |

同候选内 spec/plain 必须从相同 prefill 状态和分块合同开始比较。不同 prefill 分块是否产生数值差异，要单独记录并沿用既有恢复契约；不能用“B 类允许误差”掩盖错误的缓存命中或状态恢复。

---

## 6. W2：prefill indexer 的一次性 half packing

### 6.1 为什么可以研究，为什么还不能宣称值得上线

当前生产使用 `ASTRAL_Q4_IDX_MMA=1`。现有 `idx_score_mma` 每个 64-query × 64-key tile 都从 F32 qi/bkeys 读取，执行 `__floats2half2_rn`，放入 shared memory，随后按固定的 k16 顺序做 FP16 MMA、F32 累加；各 index head 先 ReLU，再按 head 顺序求和。[E-index-cu]

**提案：**在同一 QSA 阶段，把本次需要的 qi 和有效 bkeys 用相同 RN 规则转换一次；score tile 读取该派生 half 数据。原持久 bkeys 仍是 F32，小行数和非 MMA 路径保持原样。

这有作为 **A 类候选**的依据：原路径本来就会转换到 half，不是把原 F32 标量点积换成半精度算法。但只有逐位验证通过后才能正式判为 A；phase-local、本身不改权重或误差较小都不足以证明 A。

### 6.2 必须面对已有负结果

.317 的结果已经说明：

| 旧方案 | 改了什么 | 回执结果 |
|---|---|---|
| IDX_MMA2 | 每 block 覆盖 128 个 key，减少 query 读取约 40% | 200K 慢 0.8% / 0.6% |
| IDX_PF | 在当前 head 计算期间提前加载下一 head query | 慢 0.6% / 0.4% |
| 当时 ncu | score 核 128 registers、约 34.8KB shared、每 SM 两个 block，occupancy 16.7% | 约每 5 周期发射一次 |

这不支持“减少 L2 读取就必然变快”。W2 的合理假设是：**重复转换及其关联加载/暂存指令的成本、寄存器活跃区，可能通过一次打包减少。**是否成立要从实际编译结果和完整阶段时间判断。不能把旧 MMA2/PF 更名重跑。[R-317]

继续实现前应回答：

1. 当前 HX39 构建中 score kernel 的资源与指令分布是否仍与旧观察接近？
2. pack 后是否实际减少转换/暂存成本或寄存器压力？
3. pack kernel、额外写入、尾部处理的完整成本能否被抵消？
4. 如果只改善 score 而 top-k 或打包吞掉收益，是否应立即结案？

不要求为此建立新的长期 profiler 系统。复用现有编译资源报告和一个受控测量窗口即可。

### 6.3 最小接口与执行次序

拟新增一个局部 `IdxPackPlan` 或等价结构，记录：

- Q/K packed view 与各自 byte range；
- `ntok, ih, idim, nbmax`；
- 本次起始位置、有效完整 block 数；
- `pack_layout_version`；
- 本次是否启用，以及回退原因。

大 prefill 的顺序保持：

1. QSA 输入投影写 qkvi。
2. `attn_prep` 消费 qkvi，写 q/gate/KV。
3. `idx_prep` 消费 qkvi，写 qi/raw ring/bkeys。
4. **在同一 stream 打包 qi 和本次可见的完整 bkeys。**
5. 原 query-group 循环运行 score 与 top-k，替换的只是 MMA 输入准备。
6. sparse attention 继续读取原 q/gate/KV/kept。
7. 本层全部 indexer query groups 结束后，packed scratch 失效。

第一版不新增 side stream，不新增 host DtoH 获取位置。大 prefill 的起点在 Session 已知，可在非 graph 路径显式传入；设备端的每 query causal mask 仍保持。遇到新角色或不确定的位置信息直接旧路径。[E-index-rs] [E-qsa]

### 6.4 一个明确可审计的内存入口：已使用完的 qkvi

当前形状：

```text
hidden=2048, attention_heads=16, kv_heads=2, head_dim=256
index_heads=4, index_dim=128, compress=4
tmax=4096, capacity=206848

qkvi_row = (2×16 + 2×2)×256 + (4+1)×128 = 9856
qkvi     = 4096×9856×4                     = 154 MiB

packed Q = 4096×4×128×2                   = 4 MiB
packed K = (206848/4)×128×2               = 12.625 MiB
合计                                            16.625 MiB
```

`attn_prep` 与 `idx_prep` 之后，当前大 prefill 的 `idx_select/attn_sparse` 不再读取 qkvi。因此可以在构建时用已有 carve 能力，让 packed Q/K 的 typed views 落在 **qkvi 原 range 内**。第一次实现不增加这 16.625MiB 的物理映射，不动仍在用的 q、gate、scores、kept 或持久 bkeys。[E-build] [E-qsa] [E-gpu]

必须检查：

```text
align(Qh_bytes) + align(Kh_bytes) <= qkvi_range_bytes
```

并保存原来的 after_qkvi，避免后续对象偏移改变。同一设备存活区间只允许一个角色解释这些字节；同一 launch 可在最后消费之后，从 qkvi 角色转为 packed Q/K 角色。

这不是全形状成立的结论。用上述完整 capacity 预算、忽略额外特殊布局时，tmax 至少约 345 行才容得下；实际以对齐后的 byte range 检查为准。例如 tmax=128 不能直接沿用。tmax 与当前 ntok 是不同变量，不能混算。

第一版只对已证明单 stream、无诊断消费者的普通大 prefill 启用；小 token 的 Q4_PAR 路径、Loop、teacher、dump、trace、MTP、verify/recording、图捕获都保留原路径。若以后要扩大支持，逐项重建生命周期证明。

### 6.5 数学契约

对当前 launch 起点 (P)、行数 (T)、压缩因子 (c)：

```text
整次 launch 已完成的 block 数 = floor((P + T) / c)
第 t 个 query 可见的 block 数 = floor((P + t + 1) / c)
```

第二个式子决定每行的 causal mask，不能用第一个式子代替。

还需保持：

- 同一 `__floats2half2_rn` 转换与输入配对。
- 不能使用 HC 的 `SF16::st`；它会 clamp ±65504，语义不同。
- 原 shared stride、tile 映射、k16 MMA 顺序、每个 head 的 ReLU 与累加次序。
- 原 score 缩放。
- 原 top-k 对相同 score 的低 block ID 优先规则，以及 kept 的升序输出。
- 小于或等于 16 行、非 IDX_MMA 的 F32 算法不被替换。

原 MMA tile 可能加载 nbmax 内、但当前 query 不可见的 key。仅打包有效 key 时，要将最后一个有效 tile 的尾部零填充，或实现等价的严格 load mask。范围是 `min(round_up(valid,64),nbmax)`，不能读取未写 half。query 尾 tile 同样保持原零填充。逐位比较只比较数学上有效、实际会被消费的 score/kept/output 区域，不把未定义的 padding 当模型结果。[E-index-cu]

### 6.6 全部打包成本必须计入

每层每个 chunk 都重新打包历史 bkeys，不能只算“一次 200K 打包”。

令 `V_j` 为第 j 个 chunk 完成的 block 数，`T_j` 为本块 query 行数。名义转换读写量：

```text
Bpack = Σ_QSA层 Σ_chunk [
    6 × T_j × index_heads × index_dim
  + 6 × V_j × index_dim
  + padding_write_bytes
]
```

这里 6 bytes 是读 F32 的 4B 加写 F16 的 2B。这个量没有包含随后 score 对 packed 数据的读取，也不能直接等同 DRAM 流量。

按 10 个 QSA 层、204800 token、50 个 4096-token chunk、compress=4，忽略 padding：

- Q pack 名义读写：6,291,456,000 bytes。
- 历史 K pack 名义读写：10,027,008,000 bytes。
- 合计约 16.318GB。

K 部分随可见历史累加，在固定 chunk 下具有 (N^2 / chunk) 的增长项。这些新增操作必须纳入 `pack + score + top-k` 的配对计时。

盈亏条件应直接写为：

```text
T_pack + T_score_packed + T_topk_new + T_extra
<
T_score_current + T_topk_current
```

理想情况下 top-k 不变；若资源布局改变引起 cache 影响，仍按完整阶段实测，不能扣除不利部分。

### 6.7 分派不做在线学习

先只用少量固定 shape 档做候选，例如：

- ntok：512 / 2048 / 4096；
- 已有上下文：0 / 32K / 100K / 约196K；
- 真实追加：512 / 2K / 8K；
- tmax=4096 的小尾块维持旧路径或单独验证。

确定是否存在稳定的盈亏分界后，再决定是否使用简单静态阈值。不要在没有稳定收益前增加自适应控制器、离线训练或参数搜索平台。

### 6.8 W2 验收与停止

**正确性：**

- 对原生产 MMA 路径比较 packed half 位模式、有效 scores、nkept/kept、attention 输出和最终 token。
- 覆盖起点不对齐 compress、部分 block、64-row/64-key 边界、剩余尾块、长上下文、相同分数、零/负零及边界转换。
- top-k 为 512；需覆盖可见 block 数在 511/512/513 附近。
- 比较参考是当前 MMA 路径，不是已经不同数值的 F32 scalar indexer。
- 检查 qkvi 的最后消费者；开启任何新增消费者时自动回退，不能靠注释继续别名。

**性能：**

- 同时记录 score 单核与完整 phase；最终用无探针 HTTP cold/append。
- pack 的 launch、字节、padding、所有 query group 均计入。
- decode/verify 必须仍走原路径，保持现有门。
- 性能筛选遵循 AB/BA、至少五对，再用保留文本确认。
- 最多两轮有数据支撑的修改；若资源压力没有减少，或完整 phase 没有稳定改善，记 NO_BENEFIT。

暂不承诺固定百分比。即使旧 1.426 秒 indexer 时间完全消失也不足以解释整个 prefill 目标，因此不应为这一项投入无限工程成本。

---

## 7. 后续容量与小 kernel：带条件进入，不自动扩张

### 7.1 局部内存复用足以承接本轮改造

W1/W2 会把当前散落在注释中的相位约束具体化：

- 明确 producer/consumer 的数据格式；
- 明确同一物理 range 的角色；
- 明确最后一次设备消费；
- 明确不支持形状的回退；
- 保留可核对的 mapped 高水位。

这已经能支持之后的更多局部优化。暂不需要把它上升成全图生命周期编译器、跨后端统一对象池或通用状态搬运服务。

### 7.2 如果确有显存缺口，再做容量专项

首先确认缺口发生在什么阶段：加载、附 draft、warm graphs、首次 verify、最长 prefill、park/unpark，还是 Loop。使用同一二进制和完整组合测量，不能把不同实验的空闲量相加。

可审查的候选：

1. **x 与 xb 共用完整的 x32 range。**当前配置中分别为 128MiB 与 64MiB。源码审查未发现正常 FP16 prefill 中两者必须同时保存不同有效数据；DFlash taps 从 s.inp 复制到独立 tp.cat，不延迟读取 x/xb。因此可以研究用独立小型 BumpScope 让 xb 视图占完整 x32 range 的前半段。名义机会是去掉额外 64MiB 分配，实际收益必须看 mapped 结果。需保持图捕获后的地址稳定、每次 launch 有效行先由 embed_streams 重写，并回归 prefill→decode、末尾小块、FP16关闭、Loop/诊断/MTP旧路径。此为待实现容量候选，不是已证明可合入的布局。
2. **将 PLE y32、短宽度 y32 与长 prefill y16 分开求最大存活量。**原 y 同时影响 PLE 偏移、MoE 组大小，其他 QSA/GDN 组也可能决定最大值。只有重新计算所有 fallback 后才能缩小物理 range。
3. **省去特定模式根本不会使用的可选缓冲。**例如 Loop/诊断不满足 PF_F16S 的启用条件时，先核查是否仍分配该可选对象，再做单项改动。

不能直接将 x 缩成 8 行：不满足 FP16 条件的长 prefill、Loop、teacher/dump/trace 等仍可能使用完整 F32 x。不能把 y32 的 256→128MiB 和 xb 的 64MiB 直接相加声称可省 192MiB；相位最大值、fallback 和 VMM 粒度都需要重新核算。[E-build] [E-stream]

当前已知 690MiB 余量来自更早回执，不是本次 live free。即便上述名义容量全部成立，也不能据此承诺突破 200K、增加并发或更换更大模型。

### 7.3 attention/index 小 kernel 的立项单

W1/W2 完成后，只保留每项一页的候选单：

| 必填项 | 判定作用 |
|---|---|
| 当前基线与 shape 分布 | 防止用旧热点指导新配置 |
| 完整请求中的绝对时间 | 防止把小核的巨大百分比当大收益 |
| 可消除的工作 | 删读取/删转换/合并确定依赖，而非笼统“融合” |
| 数值类别 A/A′/B | 确定质量门 |
| 对应旧失败实验 | 说明本次有何实质不同 |
| 资源代价 | registers、shared、scratch、同步、代码复杂度 |
| 两轮内的停止条件 | 避免无限调参 |

目前不将 QSA qpair 或 GDN C32 重列为核心工作。qpair 已因可回收预算过小而 DEFERRED；GDN C32 需不同资源/数值条件，现阶段也已 DEFERRED。新证据出现前保持原状态。[R-solo]

### 7.4 L 阶段怎样收口

保留正式计划“按类可达上限与累计缺口”原则，更新其基线：

- 逐类记录当前无探针时间、实际字节、可达参照和剩余原因。
- 已经否定的候选从可回收池中移除。
- 同一字节/同一时段不能被两个候选重复认领。
- 小 A 类收益可在累积账中保留，不使用过时的“单项不到 3% 一律结束”规则。
- 对强依赖候选，先测组合；独立百分比不能直接相加。
- 剩余有证据的累计收益不足正式收口阈值时，结束本轮 L；没有证据的架构幻想不计入“仍有巨大潜力”。

旧计划的下限和收益比例是当时的推断，不是必须用不计成本的重构追到的保证值。[R-limit]

---

## 8. WQ：质量锚点、服务契约和公平计时

### 8.1 历史质量链应怎样读

本次复核 HX31/36/37/38/39 gate，五者都要求同一 items SHA256：

```text
e17a51e5c46696164626524c917cf477376d6dba652a4866a0d425a81699628a
```

题族为 F1/F2/F3/NEG；greedy 420 题，think 105 题，max_tokens=4096。完整 F4/F5/F6 仍是后续规划。[R-gate31] [R-gate36] [R-gate37] [R-gate38] [R-gate39]

| 版本点 | Greedy /420 | Think /105 | 生产关系 |
|---|---:|---:|---|
| HX31 A，IQ_DQ 前 | 352 | 96 | 这轮主要 B 改动前的锚点候选 |
| HX31 T，IQ_DQ | 350 | 96 | 质量通过，随后 HX33 速度门后部署 |
| HX36 T，hybrid head | 349 | 97 | 部署；prefill 精度改动前的锚点候选 |
| HX37 T，BF16 residual | 351 | 92 | HOLD，没有进入生产链 |
| HX38 T，FP16 residual | 356 | 94 | 速度门 HOLD |
| HX39 T，同一 FP16 候选确认 | 356 | 94 | DEPLOY；525 个答案 hash 与 HX38 T 相同 |

真实生产变化链是 **352/96 → 350/96 → 349/97 → 356/94**。HX37 不能计入累计，HX38/HX39 不能当作两次独立质量样本。[R-hx31] [R-hx36] [R-hx37] [R-hx38] [R-hx39]

HX39 T 相对 HX31 A 是 greedy 多 4 题、think 少 2 题。这是总分描述，不是跨多阶段的配对显著性结论。相邻 b/c 不能相加来推导跨阶段错题。

### 8.2 双基线的作用

未来 W1：

- **近端生产对照：HX39 T 或实施时实际最新生产。**用于性能/质量准入。
- **固定质量锚点：优先选择身份完整的 HX31 A 或 HX36 T。**用于看长期变化。
- 保持原有 gate，不用锚点替代近端门，也不在看到结果后选有利锚点。
- 开发样本与最后确认样本分开；同一确认结果不因重复运行被当成更多独立题目。

现有小回执没有给完整 runner/grader 独立 SHA、think 子集独立 SHA。本次没有重新下载原始题集并计算其 hash，也没有从完整答案计算跨阶段 b/c。严格落地锚点前补齐这些身份；缺失标为 INCOMPLETE，不伪装已核验一致。

### 8.3 最小 CPU 汇总合同

**Manifest：**gate/run/arm、engine/package commit、binary/environment/model 绑定、items/subset/generator/runner/grader SHA、mode/effort/seed/采样/max_tokens、预期题数、输入结果文件 SHA。

**逐题：**item_id、family、depth、item_seed、prompt_hash、generation_seed、grade、finish_reason、error_class、content_sha；需要时增加 token hash。汇总不需要传播答案全文。

**配对：**

```text
(items_identity, subset_identity, mode, item_id,
 generation_seed, effective_request_contract)
```

先拒绝重复和身份错配，再连接预期题集。报告 missing、A-only、B-only、parse error、unknown、length；不得静默只取交集。缺数据与模型真实答错分开，判分按原冻结合同。

每个 mode/题族/depth 报告 both-pass、b、c、both-fail、总分差和相同答案数。多种子统计按题聚类；不把同一道题的多种子当独立题目。首轮工作优先复算既有 verdict，之后再算固定锚点，全部可在 CPU 完成。

### 8.4 继续使用当前具体门槛

HX39 的统计协议与门槛必须一起保留：同一个二进制，A 为冻结的生产配置，T 仅增加候选开关，顺序为 `A1 → T1 → T2 → A2`。EQ 只在 A1/T1 执行，greedy 420 题、think 105 题；`b` 是仅 A 通过的题数，`c` 是仅 T 通过的题数。

HS1a/HS1b 使用第 1 轮服务端请求日志，先确认请求数量、顺序和 prompt_tokens 配对，再筛选两侧都是 spec 的请求。HS1a 的相同输出指 token 序列相同；比较的是 **sum(decode_ms) 的 T/A** 与 **sum(rounds) 的 T/A**，不能替换为每请求比值的平均数。HS1b 比较两侧各自 `sum(decode_ms)/sum(output_tokens)` 的比值。

客户端速度粗界按两个上下文长度分别统计：每个 arm、每轮、每长度 12 个请求，两轮合计每 arm、每长度 24 答；速度分母遵循原脚本，使用符合速度样本合同的 `sum(total_ms−first_valid_ms)/sum(completion_tokens−1)`。HS2 检查两 arm、两轮、两长度的全部 96 个请求，包括速度统计排除的短回答。HS3 对每个 arm、每个长度，先求每轮的冷请求首个有效输出时间与 11 个追问的中位数，再取跨轮中位数。

具体门槛：

| 门 | 当前合同 |
|---|---|
| EQ1 | greedy：b−c ≤ 1.64×sqrt(b+c)，且 pass(T) ≥ pass(A)−8 |
| EQ2 | think：pass(T) ≥ pass(A)−3 |
| HS1a | 至少 20 个相同输出请求；decode T/A≤1.02，rounds T/A≤1.01 |
| HS1b | 全部配对 spec 请求，decode ms/token T/A≤1.02 |
| 多回答粗界 | 32K/200K 各自≤1.06 |
| HS2 | 全部 96 个请求 HTTP 200、无流错误，finish 为 stop 或 length |
| HS3 | 冷请求首个有效输出 T≤0.99A；追问 T≤1.02A+10ms |

上述是工程门，不是广义统计非劣证明。不要照抄旧 Limit Plan 中的“B 类必须至少 5%”盖过已经正式使用的 HX39 合同。未来若调整门槛，要在候选结果出来前单独冻结并解释理由。[R-gate39]

W2 若逐位通过为 A，使用对应 A 类检查与现有 HTTP 门即可，不必为一个纯输入准备重跑所有不相关研究。最终组合额外做一次针对交互风险的门。

### 8.5 9/11 客户端检查的正确处理

Q4-23 原始说明已经解释：

- multi_turn 使用 max_tokens=50，预算被 thinking 消耗。
- too_large_max_tokens_is_4xx 遇到 CLAMP=1 返回 200，是当前有意截断输出预算。
- 真正超上下文的 284K prompt 仍返回 400。[R-park]

因此应修测试合同：

1. CLAMP 开与关分别期待各自行为。
2. 保留小思考预算边界测试，另用正常预算检查多轮最终答案/合法工具调用。
3. 继续检查真实超长 prompt 的错误响应。
4. 不能只以 HTTP 200 判成功，也不能为了让旧测试变绿关闭 CLAMP。

这些是验收口径工作，不应计入推理 kernel 的性能收益。

### 8.6 时间字段分开，分母保持一致

| 指标 | 用途 | 不能混用 |
|---|---|---|
| score kernel 时间 | 判断局部机制 | 不等于 indexer 全阶段 |
| pack+score+top-k | W2 净收益 | 不能遗漏转换与尾部 |
| prefill/cold/append | 输入处理 | 不把已复用 token 计作新算 token |
| worker first / first valid | 服务端阶段与有效输出体验 | 思考首 token 不一定等于用户有效输出 |
| decode ms / committed tokens | 输出速度 | 不计被拒草稿为已输出 |
| 端到端任务时间 | 实际体验 | 包括思考长度、失败、重试与等待 |

profiler 的 `verify()` 包含 full-logits readback 与 rollback，HTTP greedy 走 `verify_greedy`。已有 `ASTRAL_PROF_VERIFY=greedy` 及 first/steady 字段应直接复用；不要重新修已解决的问题。仍需标注 `verify_greedy_plus_rollback`，它并非完整生产一轮的唯一计时。[E-cli] [R-solo]

B 类改变输出长度时，同时报告相同输出请求和全部配对请求；前者减少内容混杂，后者避免只选有利子集。短于 32 token 的样本按现有速度分母合同处理，但不能从服务正确性统计中消失。

---

## 9. 可执行的提交拆分与阶段出口

以下是后续工程顺序，所有新增实现当前均为 **NOT_RUN**。原台账中的已部署、HOLD、NO_BENEFIT 状态照旧，不因本文重新编号而改变。

### 9.1 提交拆分

| 提交包 | 修改范围 | 首要验收 | 不夹带的工作 |
|---|---|---|---|
| P0：基线与布局合同 | 当前候选 manifest；scratch mapped 回执；局部资格/格式类型 | CPU 尺寸和范围检查；原功能不变 | 新调度器、route trace 平台 |
| P1：y16 kernel 自测 | 实际使用的 IQ down epilogue；普通/融合 reader | “F32结果→一次RN→原consumer”参考；unsupported 回退 | split-K half atomic、全 GEMV dtype 改造 |
| P2：y16 Session 接入 | y32/y16 typed alias；实际格式传递；明确 Prefill 资格 | PLE、最后层、fallback、partial tail、spec/plain | 缩小 y32 或改 x/xb 物理布局 |
| P3：W1 性能与质量门 | 既有脚本的候选 arm、原始回执 | EQ/HS；cold+append；不退化 decode | 新模型、训练、换 draft |
| P4：indexer 打包参考与内存视图 | qkvi 相位别名；packed layout；旧MMA对应参考 | packing/causal/padding/alias 全部通过 | 持久 bkeys dtype 修改 |
| P5：indexer dispatch 与性能 | 既有MMA路径的替换；有限静态shape档 | 完整 pack+score+top-k、HTTP | 旧MMA2/PF再扫、在线控制器 |
| PQ：质量锚点汇总 | 已有答案的CPU配对与测试合同 | 复算既有 verdict、缺失/重复/身份负控 | 用重新定义分母通过质量门 |
| P6：最终组合确认 | 只合并各自通过的项 | 组合身份、峰值、质量和HTTP确认 | 把各项百分比简单相加 |

建议 P1 与 P2 合并成一个可独立关闭的候选分支，但保留可审查的提交边界。P4/P5 只有在 W2 的前置成本核对支持时才开始。容量专项另起提交，不与 y16 首次实验混在一起。

### 9.2 具体 GPU 场景

| 场景 | 输入/上下文 | 重点观察 |
|---|---|---|
| 冷短 | 8K / 32K | 小任务是否为新增转换付不必要成本 |
| 冷长 | 204800 | 完整速度与峰值；所有正常层覆盖 |
| 长上下文追加 | 已有约100K、196608；追加512/2048/8192 | 实际长会话主路径，不只测冷启动 |
| 非整块尾部 | 4096n+1/8/16/17/63/64/65 | 资格边界、旧/新格式切换 |
| mark 分割 | 当前复用策略产生的分块边界 | prefix/rewind/park 后执行与原合同一致 |
| 图与短步 | decode/verify 1/4/8/16 | 新的大 prefill 路径不污染旧图；16 是当前图宽度上界 |
| 大宽度非 Prefill 负控 | lmax 允许的测试 Session，verify/score t=17 或64 | 因执行角色不符保持旧路径，证明资格不只是 t>16 |
| 正确性故障 | unsupported type/split、range不足、阶段中断 | 正确旧路径或明确失败，无混合格式解释 |

每次先检查实际二进制的 eligible/fallback 摘要：如果本次候选大部分没有启用，不能拿“速度没变化”证明数学设计无收益；也不能悄悄放宽资格直到启用。先解释覆盖率，再决定是否值得扩展。

### 9.3 每轮回执应包含什么

建议将以下内容放在既有 results 目录的独立子目录，遵循现有 corpus/manifest 规则：

- README：问题、基线、唯一变量、状态和下一步。
- identity/manifest：版本、有效环境、模型与样本身份。
- layout：range/offset/bytes/dtype/live-phase、carved/mapped。
- selftest 原始结果与 reference 合同。
- 无 profiler 的 paired runs；诊断 runs 独立命名。
- HTTP 请求摘要与质量原始结果。
- task_status：使用正式台账的 PASS/FAIL/NO_BENEFIT/DEFERRED/BLOCKED；尚未执行的候选明确标 NOT_RUN，不伪装已结案。
- gate_verdict：独立记录 DEPLOY/HOLD；未到部署门或不适用时明确标记，并解释原因。任务状态与部署准入不能共用一个含义不清的 verdict 字段。
- 未实现或证据缺失项：单列，不使用空值冒充通过。

新增候选汇总器应区分“脚本执行完成”和“部署准入通过”。若供自动链使用，准入失败应返回专用非零码，或由调用方强制读取 gate_verdict；不能将正常退出直接解释为 DEPLOY。既有原始回执不改写，现有人工部署流程不因此被改成自动部署。

### 9.4 判定顺序

1. **范围/生命周期不成立：**FAIL，修合同或停止。
2. **数值参考不成立：**FAIL，不进入速度门。
3. **实际输入超出候选精度范围：**暂停该变体，保留原始统计；不以静默饱和通过。
4. **完整阶段无收益：**最多再做一轮有明确新证据的调整，否则 NO_BENEFIT。
5. **微基准有收益但 HTTP 不改善：**以 HTTP 与真实 workload 为主，不直接上线。
6. **速度改善但质量门失败：**保持旧生产；记录具体题族/翻转，不切换更容易题集。
7. **单项通过：**才做最小组合确认。
8. **组合通过：**按届时用户授权和既有 runbook 处理部署；文档本身不启动这些操作。

### 9.5 与现有执行约束衔接

继续沿用项目既有要求：同卡实验串行、阈值先冻结、无探针版本用于判定、不改驱动/功耗/时钟、不 drop page cache、每个任务保留原始证据。每个修正最多两轮有 profiler/数据支持的尝试。[R-agents]

这里只交付后续方案，不恢复已经停止的 GPU/Colab 申请。现有生产停启授权与 runbook 仍由后续执行时的实际会话和现场状态决定，本次没有变更。

---

## 10. 对后续 Loop 的价值与边界

### 10.1 本轮改造怎样帮助 Loop

价值来自执行边界更清楚，而不是立即支持更多循环：

- W1 的 producer/consumer 格式合同可以在未来独立验证后复用。
- W2 的派生半精度缓冲不进入状态，所以不会额外增加每个 Loop visit 的持久 KV。
- 相位物理内存回执可计算固定 T 的真实增量，不再把权重和状态混算。
- 固定质量锚点与题族配对能判断 Loop 的质量变化是否抵消额外运行时间。

但 W1/W2 第一版明确排除 Loop。将来接入需要单独检查 adapter 入口、跨 pass mixer、anchor/exit scratch、draft taps、checkpoint 和状态边界。不能因为 CUDA kernel 可调用就认为完整 Loop 已兼容。

### 10.2 不能跳过原有 Q 阶段

LQ-R03 第1部分曾按合同 PASS，但实测思考 token 减少约16%/9%，wall 增加约72%–75%；长上下文部分仍 DEFERRED。这说明当时的实验合同成立，不代表适合部署。[R-loop]

固定 T 的重新评价应遵循：

1. L 的退出条件先成立。
2. 使用能区分 stock 与 Loop 的新任务；现有高分旧题不能制造改善空间。
3. 同时比较 stock 原预算、stock 增预算、同 wall-time 重试/反馈、T2/T3。
4. 以每道任务的成功率、完成时间、输出长度和额外状态量共同判断。
5. 质量/时间收益成立后，再评估是否需要动态深度、训练、Loop+Draft 或异构放置。

训练和更大模型不是本轮 y16/indexer 的前置条件。本方案也不引入 Context Engine 或 Pi Context Engine 工作。

---

## 11. 已完成、无收益和暂缓清单

这张表是执行前必须核对的“防重复”清单。若后来出现新证据，可以单独更新裁决，但不能只改名称重新立项。

| 方向 | 当前证据 | 本方案处理 |
|---|---|---|
| IQ grouped/MOE_GROUP | 已完成宽度对照，保留默认 | 作为基线 |
| IQ_MRX、DRAFT_ATTN2、64K词表、PAR | 已进入部署门并采用 | 不重复累计收益 |
| IQ_DQ、ROUTER_FUSE=2、AHEAD_VMAX=3 | 已部署 | 绑定当前数值/分派身份 |
| hybrid head | HX36 已部署 | 使用混合实际字节账 |
| 全 NVFP4 head | HX35 HOLD，接受率变化抵消局部收益 | 不重开 |
| BF16 HC streams | HX37 HOLD | 不用 BF16 替代当前 FP16 |
| FP16 HC streams | HX39 DEPLOY，源码 t>16 且有其他条件 | 作为生产基线 |
| DFlash2 尾部重选 | .429 NO_BENEFIT，200K慢约7.7%–8.9% | 删除近期任务 |
| floor 重调 | .430 0.30–0.45平坦，保留0.35 | 不再参数扫描 |
| IDX_MMA2、IDX_PF | .317更慢 | W2必须证明机制不同 |
| PLE_WARM、PF_OVERLAP | 已有实现/部署 | 不作为新收益 |
| PF_PIN | .314约+0.1%/−0.0%，无收益 | 保持关闭，不重做普通双缓冲 |
| PrefixCache、park、cached_tokens | 已实现，Q4-23有回执 | 不建第二套状态系统 |
| profiler append误标/full-logits口径 | 已修正/明确 | 直接复用 |
| AHEAD_VHC、draft S8、NARROW/ILP | 已有负结果 | 不重扫 |
| persistent/megakernel | .425明确不做 | 不重开 |
| QSA qpair、GDN C32 | DEFERRED | 无新证据不插队 |
| 纯 MoE multiplicity 诊断 | .428明确不做 | 仅新增本轮kernel必要的dispatch计数 |
| Loop v2.2 长上下文 | 长上下文 DEFERRED；已测第1部分 wall 增加72%–75% | 保持先L后Q |

来源集中见 [R-431]、[R-limit]、[R-solo]、[R-314]、[R-317]、[R-park]。

---

## 12. 本轮决策与证据缺口

### 12.1 值得实际投入的部分

**W1 是近期主项。**它与当前正式顺序一致，流量来源清楚，有不增加物理范围的接入方式，且数值风险可以用局部参考和现有 B 类门明确检查。

**W2 值得有限验证。**新假设与旧 MMA2/PF 不同，且能复用已结束使用的 qkvi 区；但既有负结果意味着它不能被默认当作有效优化。完整成本不改善就停止。

**WQ 值得先用 CPU 完成。**当前有一条明确的生产质量变化链，原始答案可以支持更可靠的跨版本配对；不需要为此先申请新 GPU。

**容量专项后置。**当前源码给出了 x/xb 等可审查的机会，但是否值得做取决于实际容量需求和映射峰值，不承诺速度收益。

### 12.2 尚未得到的证据

- 当前进程和设备的 live 身份/显存/温度/时钟。
- MoE y 在完整40层、长上下文和真实任务上的范围与饱和统计。
- y16 新 kernel 的 correctness、实际覆盖率和端到端收益。
- 当前构建中 indexer 重复转换的可回收成本。
- packed Q/K 的逐位输出、资源用量和完整 phase 收益。
- 新布局的实际 mapped 峰值。
- 固定质量锚点的完整 runner/grader 身份及跨阶段逐题配对。
- 任何新增 Loop、CPU专家、SSD权重或跨层KV方案的模型效果。

这些缺口对应下一步验证，不应由外部宣传、历史不同配置的数字或合成算术补齐。

---

## 附录 A：实施定位清单

行号均按引擎 `bfbf945`。源码前进后用函数名重新定位，不机械按旧行号编辑。

| 文件 | 定位 | 用途 |
|---|---|---|
| `crates/model/src/qwen4/session.rs` | `Load::experts_iq` 381–412 | 完整专家GPU常驻与真实格式 |
| 同上 | `Weights` 603–621；head装载 | 权重与hybrid计量 |
| 同上 | `Session::build` 2190–2485 | y/qkvi别名与scratch容量 |
| 同上 | `state_ledger` 2879–2922 | 复用既有状态账 |
| 同上 | `feed_draft` 2956附近 | taps消费与已提交状态 |
| 同上 | `upload/prepare/warm_host_tables` 3500–3606 | PLE已有能力 |
| 同上 | `launch/capture` 3612–3682 | 执行角色、图与失败边界 |
| 同上 | `launch_kernels` 3714起 | xbf资格、visit顺序 |
| 同上 | `hc_step` 4180–4310 | deferred/普通combine与HC |
| 同上 | `layer_forward` 4317起 | PLE、QSA、MoE连接点 |
| 同上 | QSA段 4404–4456 | qkvi最后消费者、pack插入点 |
| 同上 | MoE段 4459–4623 | down producer、fallback、consumer |
| `crates/kernels/src/ops.rs` | `launch_mma` 2251–2400 | split-K与IQ核分派 |
| `crates/kernels/src/qwen4.rs` | `moe_combine_inject_inv` 910–948 | y dtype/residual dtype两个轴 |
| 同上 | `idx_prep/idx_select` 1162–1327 | pack前后边界、分组/score stride |
| 同上 | `moe_combine` 1737–1762 | 普通y16 consumer |
| `crates/kernels-src/cu/gemv.cu` | `gemm_iq_s8`、epilogue 2725附近 | 直接写half，保留F32累加 |
| `crates/kernels-src/cu/qwen4.cu` | `idx_score_mma` 2938–3014 | 原half RN和MMA次序 |
| 同上 | 普通/融合MoE combine，3329/3728/4127附近 | 所有consumer格式覆盖 |
| `crates/gpu/src/lib.rs` | `BumpScope` 237–260 | 原range内typed alias |
| `crates/model/src/qwen4/plan.rs` | `looped/check/fingerprint` | 状态所有权与身份边界 |
| `crates/model/src/qwen4/memory.rs` | `session_state/plan_with` | 实际状态和静态估算分开 |
| `crates/cli/src/main.rs` | `qwen4_memory/cmd_qwen4_prof` | 回执与已有计时字段 |

---

## 附录 B：已有 CLI 的测量模板

以下只是**后续已获准实验窗口中的模板**。路径和有效配置从届时的生产 manifest/runbook 取值；本文没有执行这些命令。候选开关须实现后才加入，不能在当前二进制上假定已存在。

```bash
# ASTRAL_BIN / QWEN4_MODEL / OUT_DIR / IDS_200K 由既有实验脚本设置。
# IDS_200K 含整段 204800 个 token；append 表示把末尾8192作为追加段。
ASTRAL_PROF_VERIFY=greedy "$ASTRAL_BIN" qwen4-prof \
  "$QWEN4_MODEL" "$OUT_DIR/current_append" \
  --capacity 206848 --tmax 4096 --append 8192 \
  --decode 32 --verify 1,4,8 --reps 6 \
  "@$IDS_200K"
```

使用前需检查：

- 继承的是当前真实数值配置；是否附 draft 与目标测量保持一致。
- `phases` 按 name 读取；verify 读取 steady 字段和 timing_scope。
- GPU诊断与无探针判定分别运行。
- 这个 CLI 用于相位定位，最终仍运行现有 HTTP门。
- 不将 CLI 的 full prompt drafter feeding 与生产 tail feeding 混为同一成本。

W1/W2 开关名称建议等实现时确定；本文不伪造现有环境变量。每个新开关初始默认关闭，只在候选 arm 开启。

---

## 附录 C：本次独立复算结果

下表由本次 CPU 算术复算，参数来自已读取的 release spec 与 gate 配置。它验证公式与单位，不验证 GPU速度、模型质量或候选正确性。

| 项目 | 结果 |
|---|---:|
| y32逻辑大小，tmax4096/top8/h2048 | 256MiB |
| y16逻辑大小，同上 | 128MiB |
| 全40层200K的名义y读写减少量 | 536,870,912,000B = 500GiB |
| 按945.9GB/s折算的流量等效时间 | 0.5675768秒 |
| 与16.486秒的比值，仅量级示例 | 3.4428% |
| qkvi每行元素 | 9856 |
| qkvi逻辑大小 | 154MiB |
| packed Q / packed K | 4MiB / 12.625MiB |
| packed Q+K | 16.625MiB |
| x32 / xb16 | 128MiB / 64MiB |
| 50块冷prefill的Q pack名义读写 | 6,291,456,000B |
| 同场景K pack名义读写 | 10,027,008,000B |
| 容量206848下完整packed视图适配qkvi的tmax算术下限 | 345行，仍需实际对齐/布局检查 |
| 204800输入、容量206848、预留9时的输出空间 | 2039 token |

KB/GB 按十进制，KiB/MiB/GiB 按二进制。文中名义流量未冒充硬件计数器读数；逻辑大小未冒充实际显存释放。

---

## 附录 D：固定来源与可复查入口

### 本项目源码

[S-engine]: https://github.com/lkyprogramer/inkling-4090-engine/commit/bfbf94585ce4c62dba5686d76bfee2bb5fe06264
[S-lab]: https://github.com/lkyprogramer/CodexGame/commit/865e67de29d2582af850f95d9660854455938c4e
[E-session]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs
[E-load]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L348-L412
[E-plan]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/plan.rs
[E-build]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L2190-L2425
[E-stream]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L3714-L3737
[E-ple]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L3500-L3666
[E-y]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L4269-L4623
[E-qsa]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L4404-L4456
[E-ledger]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/session.rs#L2877-L2922
[E-memory]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/model/src/qwen4/memory.rs
[E-mma]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/kernels/src/ops.rs#L2251-L2400
[E-q4ops]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/kernels/src/qwen4.rs
[E-index-rs]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/kernels/src/qwen4.rs#L1232-L1327
[E-index-cu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/kernels-src/cu/qwen4.cu#L2933-L3014
[E-gemv]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/kernels-src/cu/gemv.cu
[E-gpu]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/gpu/src/lib.rs#L237-L260
[E-cli]: https://github.com/lkyprogramer/inkling-4090-engine/blob/bfbf94585ce4c62dba5686d76bfee2bb5fe06264/crates/cli/src/main.rs#L911-L1115

- [引擎提交][S-engine]、[台账提交][S-lab]。
- [Session 全文][E-session]、[执行计划][E-plan]、[静态/实际状态内存模型][E-memory]。
- [MoE 分派][E-mma]、[CUDA 专家核][E-gemv]、[Qwen4 算子][E-q4ops]。
- [indexer CUDA 原实现][E-index-cu]、[BumpScope 契约][E-gpu]、[profiler CLI][E-cli]。

### 正式计划与回执

[R-limit]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/Qwen4_4090_Limit_First_Plan_20261213.md
[R-431]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L3197-L3207
[R-314]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2090-L2093
[R-317]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2102-L2117
[R-loop]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/docs/07_tasks.md#L2920-L2978
[R-w18]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w18/README.md
[R-w26]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/w26/README.md
[R-hx31]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx31/README.md
[R-hx36]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx36/README.md
[R-hx37]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx37/README.md
[R-hx38]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx38/README.md
[R-hx39]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_l1_20261213/hx39/README.md
[R-gate31]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux31_gate.sh
[R-gate36]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux36_gate.sh
[R-gate37]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux37_gate.sh
[R-gate38]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux38_gate.sh
[R-gate39]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux39_gate.sh
[R-solo]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/research/20261214/qwen4-solospec-plan-review.md
[R-park]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/pk_park/README.md
[R-agents]: https://github.com/lkyprogramer/CodexGame/blob/865e67de29d2582af850f95d9660854455938c4e/docs/inkling-4090-lab-v3.0/AGENTS.md

- [当前 governing plan][R-limit]、[v3.0.431记录][R-431]。
- [HX39部署与结果][R-hx39]、[HX39完整gate][R-gate39]。
- [w18旧时间线及口径差异][R-w18]、[w26幅值诊断及限制][R-w26]。
- [SoloSpec方案实际评审与结案][R-solo]。
- [PLE异步上传旧实验][R-314]、[indexer旧负结果][R-317]。
- [Q4-23与客户端检查说明][R-park]、[执行合同][R-agents]。

### 外部一级来源

[X-axel]: https://axel-labs.com/research/deepseek-v4-1-flash-on-one-rtx-4090
[X-hn]: https://news.ycombinator.com/item?id=50751970
[N-split]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/core/expert_split.cpp
[N-cache]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/models/qwen4_exp/expert_cache.cpp
[N-tier]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/core/expert_tier.cpp
[N-hybrid]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/models/qwen4_exp/hybrid_experts.cpp
[N-miss]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/models/qwen4_exp/expert_misses.h
[N-prefetch]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/models/qwen4_exp/ngram_draft_prefetch.cpp
[N-table]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/src/models/qwen4_exp/ngram_table.h#L90-L109
[N-deepseek]: https://github.com/iamwavecut/ninfer-all/blob/8b736a7a8a63ddc916738a3c15cc5577c607e67b/docs/deepseek-v41.md

- [Axel官方报告][X-axel]与[创始人HN补充][X-hn]；仅作为作者披露的结果，不冒充公开实现。
- [NInfer专家CPU/DMA分配][N-split]、[缓存发布与生命周期][N-cache]、[prefill/decode热度][N-tier]。
- [native异构数值限制][N-hybrid]、[GGUF miss执行合同][N-miss]。
- [n-gram候选预取][N-prefetch]、[有界预取接口合同][N-table]、[DeepSeek span与tail的模型前提][N-deepseek]。

**文档状态：调研与设计完成；W1/W2及容量变更均未实现、未运行。实施时以最新正式台账和现场身份为准。**
