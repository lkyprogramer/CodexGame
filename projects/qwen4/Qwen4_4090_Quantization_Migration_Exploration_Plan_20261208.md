# Qwen4 / RTX 4090 权重切换、qwen4_fast 机制融合与后续探索完整方案

**版本：1.0｜日期：2026-12-08（Asia/Shanghai）｜类型：独立、可执行的探索与台账调整方案**

**适用项目：** `lkyprogramer/inkling-4090-engine` 的 Qwen4 路径，以及 `lkyprogramer/CodexGame` 的 `4090-report` 研究台账。

**本次交付状态：** 已核查远程可见台账、引擎源码、上游量化分配清单与 GGUF 头部；已完成方案设计与显存推导。本文的新候选尚未在用户的 RTX 4090 上运行，不能登记为 PASS。本文包含可以直接纳入 `docs/07_tasks.md` 的关键路径与任务卡；该文件继续是唯一任务状态真源。

**阅读路径：** §0–4 为决策、基线和容量；§5–7 为实际架构接入及 qwen4_fast 的 16 项机制映射；§8–10 为质量和性能合同；§11–15 为实施、台账替换和回滚；§17–18 为可复算资产数据与来源。

## 0. 决策摘要

建议保留 **Qwen4-35B-A3B 模型家族和 Astral 执行架构**，先解决 routed-expert 权重常驻占用，再开展大块 prefill、量化算子融合、投机策略、Graph 与前缀复用。当前不把更换成小模型或重写为另一套引擎作为主线。

主线不是“下载一个 IQ3 文件改路径即可”。现有 Qwen4 loader 和专家算子绑定 ModelOpt NVFP4，必须做受控扩展。优先工程候选是：

> **H-S / H-XXS：采用官方 GSQ-RCO IQ3_S / IQ3_XXS 的 routed-expert 张量，保留当前部署的非专家权重及其计算路径、FP8 PLE 行读取、FP8 QSA KV、F32 block keys、Q8 DFlash2 和状态提交机制。**

这两项是本项目新建的混合资产，不等于官方完整 GGUF，必须有独立身份和质量证据。它们的启动前提是源模型谱系、张量坐标系和转换关系能够闭合；不能仅凭名字和 shape 相同拼接。若该前提无法证明，则转入 **F-S / F-XXS 完整官方 GGUF 资产导入路径**，仍复用现有 Session / ExecutionPlan / StateTxn，但导入范围包括 dense、HC、embedding 与 PLE 的语义适配。

选择规则不是“越小越好”，也不是“位数越高必然更好”：

1. 在开发集上检查 H-S 和 H-XXS 的容量、实现正确性和质量；优先完成 H-S 的首次贯通，随后复用同一格式集合运行 H-XXS。
2. 只有来源核验、质量、状态正确性和容量同时过门的候选才进入性能默认候选池。
3. 如果 H-S 已释放足够研究余量，且 H-XXS 的质量或收益证据不足，选 H-S；如果两者质量非劣证据都充分，H-XXS 多出的约 0.94 GiB 才成为有效优势。
4. 更低位的 Q2_K_XL / IQ2_S 不进入第一轮默认候选；更换模型家族只在这条路线不能通过质量或工程成本门时重开。

**计划调整：** 把权重容量与质量准入插入当前 M4 主线之前。已完成的 M1、M2a、M2b、Q4-15 和 XB-01 保留历史结果；M4 已实现的通用 C0 工作收尾后成为两种权重格式共用的底座；暂停新的 NVFP4 专属调优分支，避免在即将变化的权重格式上继续投入。普通 Qwen4 的 200K 目标和质量验收仍先于 Loop。[R1][R2]

## 1. 本方案依据的真实快照

### 1.1 版本边界

| 对象 | 本次核查到的固定版本 | 解释 |
|---|---|---|
| 研究仓库 `CodexGame/4090-report` | `b8cdec9b437f9facbc162b63c98555c2086e6d4b` | 远程 HEAD；2026-12-07 23:55:13，上海时间 |
| 唯一台账 `docs/inkling-4090-lab-v3.0/docs/07_tasks.md` | 文档版本 `v3.0.246`；blob `ff8f3e7d902ed12966acc02137cf95aa1c2e5a7e` | 不是某个脚本注释自称的后续版本 |
| 引擎 `inkling-4090-engine/q4-m0` | `74605e1fb83c4c5c613f89bef662db7395024914` | 已推送、可核查的 Qwen4 基线 |
| `chenwainuo/qwen4_fast` | `3b5085ecae44b301af3354d858bb552afd098138` | 2026-12-08 03:28:56，上海时间 |
| 官方 ISTA GGUF | `44ffdcf79f095f919c39039aec829d7591813fe9` | 文件和量化分配清单锁此 revision |

这是远程证据快照，不代表已经检查了 4090 上此刻的进程与尚未上传的结果。执行新计划前第一件事是收取现有队列回执；若台账推进，保留新增结果并重算基线，不覆盖它们。[R1][R3][R10][R12]

### 1.2 已经具备的能力

| 能力 | 核实状态 | 本方案如何利用 |
|---|---|---|
| 200K 普通推理 | M2a PASS | 保留质量与容量回归样本 |
| 200K + DFlash2 | M2b PASS | 用作当前部署参照 R0 |
| Qwen4 HTTP 服务 | Q4-15 PASS | 复用协议、队列、取消、流式输出和回执 |
| GPU argmax、compact 返回 | Q4-14a PASS | 不另建主机采样/回传体系 |
| verify 多行共享权重读取 | Q4-14b、PW04 PASS | IQ 专家实现接入同一行共享调度 |
| prefill 按专家排序/分组 | Q4-14c PASS | IQ 替换权重解码与乘法，不重写路由 |
| P1 prefill、HC token 分块 | Q4-14d / e PASS | 保留；新权重下重新剖析收益 |
| 权重 arena、草稿 arena、共享 kernel registry | Q4-17e / f 随 M2b 验证 | 用于新的 packed 权重和草稿 |
| ExecutionPlan / visit executor | LQ-F01 PASS | 权重按物理层复用，状态按 visit 独立 |
| state-only commit | PW05 PASS | 保留 GDN / PLE 状态记录、接受后提交路径 |
| 同会话前缀复用 | Q4-18 NOT_RUN | 后续实现，不能写成已存在完整能力 |
| Qwen4 完整 CUDA Graph 路径 | 仍属后续探索 | 借用已有基础设施，需重新捕获与验证 |

### 1.3 实测基线：瓶颈已经清楚

M2b 的配置为 P1 prefill + dense Q8_0 + FP8 QSA KV + 权重 arena + Q8 DFlash2 + 草稿 arena，台账简称 `kad`；`tmax=128`。最大输入 `204800`，会话容量 `206848`。[R1]

目标资产沿用台账的 RadixArk NVFP4 revision 前缀 `7d83fac`；M2b 二进制 SHA 前缀 `584eb444`。正式新合同从原回执取完整 hash，不能把这里的展示前缀当作完整身份。

| 输入 token | prefill，秒 | plain，ms/token | spec，ms/token | 当次结束时空闲，MiB |
|---:|---:|---:|---:|---:|
| 32768 | 16.00 | 7.42 | 6.73 | 2456.5 |
| 65536 | 33.62 | 7.76 | 4.59 | 2086.5 |
| 131072 | 74.18 | 7.94 | 5.13 | 1346.5 |
| 204800 | 127.01 | 8.35 | 5.29 | 528.5 |

服务层同 token 数的 200K 对照：Qwen4 TTFT `129.78 s`、spec `5.28 ms/token`；Inkling TTFT `34.45 s`、spec `5.57 ms/token`。说明当前值得优先解决的是长输入 prefill；只继续优化几个 token 的 decode 无法抵消这段差距。相同文本矩阵与相同 token 数矩阵要分别保留，不能混用。[R1]

台账已测得：`tmax=512` 时 200K 带草稿 prefill 约 `89.64 s`，但只剩 `34 MiB`；旧实现还会让 plain decode 随 tmax 增大而变慢。这是“容量妨碍继续探索”的直接证据，不是仅凭模型文件大小的推断。[R1]

### 1.4 已写代码、尚未完成验收的工作

- M4-A1 `196abb0`：输入只上传本次实际行数。
- M4-A2 `99a50bf`：稀疏 reader 工作区按 128 行子块封顶；GDN scratch 按开关分配。
- M4-B / B2 `629dbfb` / `d837691`：indexer query 复用与保持加法树的 reduce-scatter。
- M4-D `a69340d`：同一 KV 头的多个 Q 头共享 reader 数据。
- 最新研究仓库还包含 M4-C D0 的 `c1ab288` 候选实验脚本：Q8 dense 改 f16 MMA，属于数值变化；目前没有据此登记的 GPU PASS。

前五项在台账中是本地实现、冒烟队列待结果；不能从提交号推断已经默认启用。新计划先收取它们的回执，合格者形成公共 C0 基线 R0-C0。M4-C 保留为可选对照，不把尚未验证的 C1 更改混入第一轮量化质量比较。[R1][R13]

## 2. 必须纠正的前提

1. **“GSQ-RCO”不是 GPU 指令或单一运行格式。** 本次候选是标准 GGUF 中的混合张量格式；运行时需要支持实际张量类型，而不是新增一个名叫 GSQ 的通用 GEMM。[R10][R11]
2. **上游分数不能证明本地无损。** 当前模型卡是五项评测，IQ3_XXS / IQ3_S 的 recovery 为 `100.2% / 98.4%`，作者明确指出差异处于噪声。两者都需本地验证；旧三项 `99.x%` 口径不再作为决策依据。[R10]
3. **当前 R0 不是完整 BF16 教师。** R0 的专家是 NVFP4，dense/KV/PLE 也包含量化；它是现有能力参照。原始 BF16 只在可获得、可执行的子实验中用作额外教师。
4. **plain 与 spec 相同仅证明本资产投机路径正确。** 两者可能一起发生模型质量下降；必须另做跨资产任务和 NLL 对照。
5. **官方质量使用 BF16 PLE。** 当前部署使用 FP8 PLE；不能把官方分数直接赋给保留 FP8 PLE 的部署。PLE 已在主机侧按行读取，压缩它不会释放主干 GPU 权重占用。[R10][R5]
6. **不能把第三方 `Uncensored` 资产视为官方完全相同的基准。** 其说明可能将行为变化归于控制向量而非改权重；因此不能武断说权重已改，也不能省略 SHA、模板、PLE 和控制向量核验。本方案锁官方 ISTA 张量，控制向量关闭。
7. **不能把量化文件载入后全量展开成 INT8/FP16 常驻。** 若这样实现，可能重新吃掉几 GiB，抵消换权重的目的。只允许有上限的 tile / 分块 scratch。
8. **静态显存估计不是运行实占。** 旧 `memory.rs` 仍含 `24564 MiB` 总量和低估 workspace 的旧假设；M2b 实测 CUDA 可见总量约 `24109.7 MiB`。新准入必须使用运行时总量、分配账本和阶段峰值。[R8][R1]

## 3. 候选资产与选择路线

### 3.1 候选矩阵

| ID | routed experts | 非专家主干 / PLE | 用途 |
|---|---|---|---|
| R0 | 当前 RadixArk NVFP4 | 当前已验证部署 | 不变的质量/容量参照 |
| R0-C0 | 同 R0 | 仅加入通过验证的通用 C0 改动 | 公平评估权重切换净收益 |
| H-S | 官方 IQ3_S 分配的 120 个 expert 张量 | 保持 R0 | 优先贯通的工程候选 |
| H-XXS | 官方 IQ3_XXS 分配的 120 个 expert 张量 | 保持 R0 | 同格式实现下的容量候选 |
| F-S / F-XXS | 官方完整 GGUF | 官方完整语义、BF16 PLE | 外部质量筛选；混装前提不成立时的替代路线 |
| H-protected | 某个 H 候选，少量完整专家组恢复 R0 精度 | 其余不变 | 有定位证据时的第二轮修正，独立资产身份 |

H-protected 必须按源张量兼容合同恢复一个完整、可解释的组；不得从已经量化的 NVFP4 再压到 IQ3，也不得用最终盲测失败样本反复寻找“刚好过门”的配方。

### 3.2 先做来源兼容性门

H 路线需要 `Q4-17Q-00` 给出以下证据：

- 当前 RadixArk 资产、tokenizer、模板、PLE 的确切 revision 与 hash；不读取变化中的 `main` 作为实验身份。
- 官方 GGUF 的确切 revision、完整文件 SHA、分配清单与张量目录。
- 相同层数、expert 数、router 对 expert ID 的语义、hidden/intermediate 维度、门控与归一化规则、权重坐标系。
- 量化/转换脚本中是否存在跨张量旋转、通道置换、重参数化或需要联合使用的变换组。只有逐张量误差和显式布局转换时，才允许独立替换；成组变换必须整组导入。
- 原模型谱系证据，及未量化 anchor 张量在逆转换后的比较。GGUF 中的 `1+w`、转置、拼接等不能直接拿原始文件字节比较。

**当前证据边界：** 上游声明来自同一 Qwen4 家族，RadixArk 说明非专家等张量保持原始精度，但 ISTA 模型卡未明确给出量化时完整原始 checkpoint SHA。因此，本次不能把“同源已严格证明”写成既成事实。小张量一致也只能是局部证据；若转换谱系仍无法闭合，H 路线记 `BLOCKED`，进入 F 路线，而不是降低门槛。[R10][R14]

Q0 做一次有界核验，不等待不确定的上游答复。未知历史 BF16 SHA 与“已发现坐标不兼容”是不同的原因，应分别记录；但在本文采用的严格 H 合同下，证据不足同样阻断默认混装。只核验实际使用的 GGUF 第一分片/专家 tensor 与 R0 资产；H 路线不为凑“完整文件 hash”额外下载未使用的 BF16 PLE 分片。

**F0 的具体启动方式：** 使用已包含 Qwen4 支持 PR #33626 的固定 llama.cpp 提交。已核实的合并 SHA 为 `74e7f44650e264c311e777cd894e24f9847dc050`；本次观察到的后续候选版本为 `aa16847d7c49c1094d076dc8e1cdd2413b485a98`，实际选用一个版本后锁定。按官方格式将 IQ3 主文件与共享 BF16 PLE 第二分片配对，使用原始 GGUF 的 `llama-cli -m <第一分片绝对路径> -ngl 99` 加载路径，首轮关闭投机；先做短上下文加载、输入协议、teacher-forced 和任务 smoke。[R10][R18]

F0 在本机仍待构建/验证，不声称已经通过 4090 的 200K。BF16 PLE 已有则复用，没有则先完成磁盘/主机预算和 Lab 资产获取流程。F0 是独立参考，不代替原生 F 的适配；它的质量也不自动属于 H。外部参考的 template/token IDs 与本项目比较时仍按 §8 固定，不能只拿两个 CLI 的默认聊天文本直接对比。

近期官方 MTP 和 tokenizer/template 有更新。此次固定现有 tokenizer/template；更新模板或 MTP 必须另立变量，不能随 HF 最新版本自动进入模型实验。DFlash2 首轮沿用当前资产和参数。[R14]

### 3.3 实际格式集合已经能够缩小

两份官方分配清单都包含 911 个张量，其中 30 个属于 `blk.40` MTP；非 MTP 部分为 881 个。完整资产出现 11 种量化类型及 BF16/F32。H 路线只需新增以下 **6 种专家格式**：[R11]

| 专家格式 | GGML 块元素数 | 块字节数 | H-S 的张量数 | H-XXS 的张量数 |
|---|---:|---:|---:|---:|
| IQ1_M | 256 | 56 | 2 | 2 |
| IQ2_XXS | 256 | 66 | 4 | 11 |
| IQ2_XS | 256 | 74 | 2 | 9 |
| IQ2_S | 256 | 82 | 5 | 22 |
| IQ3_XXS | 256 | 98 | 16 | 10 |
| IQ3_S | 256 | 110 | 91 | 66 |
| 合计 | — | — | 120 | 120 |

每层 gate、up、down 各一个融合了 256 个专家的 GGUF 张量。两候选的 gate/up 在同一层使用相同格式，能够保持现有按专家 `[gate | up]` 合并行布局；down 单独描述。**本轮不需要构造任意“每专家一种格式”的调度系统。** 导入时仍须断言上述条件；新资产不满足时明确拒绝或走单独的双矩阵路径。

完整 F 路线额外需要 IQ4_XS、Q4_K、Q5_K、Q6_K、Q8_0 的 dense 处理，其中 Q8_0 优先复用已有实现并核对 GGUF 映射，并处理 HC 等张量的语义。两个完整候选的 LM head 都是 Q6_K；H 路线保留当前 Q8 LM head。不能因候选名字叫 IQ3_XXS 就只实现一个 IQ3_XXS kernel。[R11]

## 4. 显存、主机内存与磁盘预算

### 4.1 精确推导与实测严格分开

约定：`GB = 10^9 B`，`GiB = 2^30 B`，`MiB = 2^20 B`。正文所有容量准入用 bytes/MiB；文件下载表同时给出 bytes。

当前 routed-expert 总参数为 `32,212,254,720`。现有 runtime payload 包含每值 4 bit、每 16 值一个 scale，以及实际保留的矩阵 scale；共 `18,119,475,200 B`，约 `16.875076 GiB`。catalog 还包含不被当前 runtime 保留的 scale，不能直接将 catalog 总量当实占。[R4][R5]

| 项目 | R0 | H-S（推导） | H-XXS（推导） |
|---|---:|---:|---:|
| 专家 packed payload，B | 18,119,475,200 | 13,119,782,912 | 12,108,955,648 |
| 专家 payload，GiB | 16.875076 | 12.218750 | 11.277344 |
| 相对 R0 仅专家 payload 节省，GiB | — | **4.656326** | **5.597733** |
| 以当前 19,962 MiB 主干为基准的算术投影，MiB | 19,962 | 15,193.92 | 14,229.92 |
| 若其他项完全不变，当前 528.5 MiB 加节省后的空闲，MiB | 528.5 | 5,296.58 | 6,260.58 |

候选专家字节来自 GGUF 头部形状和官方逐张量分配清单，而不是四舍五入的模型卡。最后两行只是**条件推导**：尚未计入新格式 repack 膨胀、codebook、alignment、额外 workspace、Graph 和加载临时内存。因此，不承诺切换后一定获得表中的空闲量。[R11]

正式账本分开计算两项：

`静态常驻释放 = 旧专家实际分配 − 新专家实际分配 − 新增永久元数据`

`全流程峰值释放 = max_t(同负载 R0 的 GPU 总占用) − max_t(同负载候选的 GPU 总占用)`

第一式中的专家分配包含各自 repack/padding；第二式已包含工作区、Graph、加载暂存和所有常驻分配，不能再把这些项目重复扣减。两者并列报告，并解释差额来自哪一阶段。权重先以量化形式常驻；需要 Tensor Core 的 tile 在寄存器/共享内存或有明确上限的 scratch 中展开。

### 4.2 状态项仍然要计入

在 capacity `206848` 下，根据当前布局推导：[R8]

- FP8 QSA KV 加 scale：每 token `10240 + 160 B`，合计约 `2051.56 MiB`。
- F32 block keys：每 token 摊销 `1280 B`，合计 `252.50 MiB`。
- 假设以后 block keys 改为每 128 维带一个 F32 scale 的 FP8，其理论占用约 `65.10 MiB`，仅省 `187.40 MiB`；还没有计入新实现的其他开销。这不是本次主要容量杠杆。
- 一个额外 QSA visit 在当前布局下约增加 `230.41 MiB` 的 KV 和 block keys，另有 ring 等开销；Loop 不能因为共享权重而共享状态。

草稿、GDN recurrent/snapshot、PLE conv/history、verify 输入记录、indexer score、reader split workspace、LM 输出、CUDA context/module 和 allocator 页尾必须单列。不能拿别的引擎标出的“159 MiB 草稿”与本项目包含 arena/工作区的整套草稿占用直接相减。

### 4.3 新的容量合同

以下为本方案建议在首次候选运行前冻结的门，区别于历史 M2b 的 `512 MiB`：

| 档位 | 固定条件 | 新门槛 | 作用 |
|---|---|---|---|
| 历史回归 | R0，200K，原配置 | 保留原 512 MiB 门 | 不回写历史结论 |
| 研究底座 | 候选，capacity=206848，tmax=128，DF2 开启 | 全流程峰值后余量目标 **≥4096 MiB**；必须报告实际值 | 确保换权重确实解除探索约束 |
| 性能候选 | 选定 tmax / Graph / verify 参数 | 全流程峰值后余量 **≥1024 MiB** | 防止调优再次耗尽全部空间 |
| 不满足研究目标 | 质量合格但研究余量 <4096 MiB | 记容量目标未达；检查 repack/工作区 | 不自动继续降位数 |

4096 MiB 是研究目标，不是未经测量的模型属性。如果更高质量候选只能释放 3–4 GiB，先根据下一步的实际工作区需求复核价值；任何调整要在新一轮实验前记录，不能事后改门让已有结果变 PASS。

峰值覆盖：加载、repack、首次 prefill、最长 prefill、首次 draft、verify/commit、Graph 捕获、取消与 reset、连续多请求。记录 allocator 高水位、关键阶段同步后的 `cudaMemGetInfo` 和 `nvidia-smi`。后者有采样盲点，不能单独代表瞬时峰值；CUDA 文档也不保证 OS 报告的全部 free 都可以实际分配。最大加载峰值也必须可用，不能只证明运行稳定后装得下。[R21]

### 4.4 主机与磁盘

- H 路线复用当前 embedding / FP8 PLE 的主机按行读取机制，不下载一份 BF16 PLE 来获得无法兑现的 VRAM 收益。
- F 路线若验证完整官方资产，需要 BF16 PLE 约 40.96 GB。采用 mmap / 有界行缓存，记录缺页、I/O、RSS、pinned memory；不默认把整表 pin 到 64 GB 主机内存。
- 转换按 tensor / 专家块流式执行。禁止同时物化完整 BF16 模型、两个候选和展开后的专家。
- 下载前核实实际可用磁盘；至少计入原始候选、运行布局、转换临时文件、日志和现有 R0 回滚资产。优先一次处理一个候选，避免两份大文件和两份 repack 长期并存。
- 不删除当前 R0、有效回执、输入或可重建证据来“腾空间”。新资产验证成功后再由保留策略清理可再生的临时文件。

## 5. 底层架构融合：具体保留什么、扩展什么

### 5.1 真实接口边界

现有 Qwen4 不是完整的任意量化插件框架：`Weights::load` / `Load` 固定 `SafetensorsSet`；`ExpertFormat` 只有 NVFP4/BF16；`GemvType` 只覆盖 F32、BF16、Q8_0、NVFP4。`GgmlType` 虽认识多种 IQ ID，但若干 IQ 的 block layout 和反量化尚未实现。不能把“枚举存在”写成“已支持”。[R4][R5][R6][R7]

建议小范围扩展，而不是先重构所有模型后端：

| 现有文件/模块 | 当前能力 | 本轮改动 |
|---|---|---|
| `crates/loader/src/lib.rs` 的 `Gguf` | GGUF 目录、range/row 读取 | 补新布局后的边界校验；提供指定张量的只读 block 读取 |
| `crates/quant/src/lib.rs` | GGML ID、部分 layout/dequant/repack | 先补六种专家 IQ 的 CPU oracle 与 block layout，再做无损 repack |
| `crates/model/src/qwen4/weights.rs` | 名字、dtype、shape、组账本严格校验 | 增加显式专家来源/格式表；继续 fail-closed |
| `crates/model/src/qwen4/session.rs` 的 `Load::experts` | NVFP4 专家堆叠与上传 | H 路线的主要接入点；保留 gate/up 行堆叠与独立 down 语义 |
| `crates/kernels/src/ops.rs` 的 `GemvMatrix/Gemv` | shared rows、sorted MoE、shape dispatch | 增加 IQ packed descriptor 与 phase-aware 分派 |
| `crates/kernels/src/qwen4.rs` 和相应 CUDA 源 | Qwen4 专属融合与状态操作 | 接入 IQ 专家算子；优先不动 GDN/QSA/HC 状态数学 |
| `gpu::Context::bump_scope / BumpScope`、`gpu/vmm.rs::VirtualRange` | 当前 Qwen4 权重 arena 与连续分配 | 新 packed 权重、codebook 统一登记；避免逐 tensor 额外页尾；不误接到另一个尚未被 Q4 使用的通用池 |
| `qwen4/plan.rs` | visit、物理权重层、独立状态槽 | 保持；将资产身份纳入计划/缓存引用合同 |
| `qwen4/session.rs` / `kvcache` | snapshot、commit、rollback、state-only | 复用；扩大 verify 时另加边界验证 |
| `qwen4/memory.rs` / `obs` | 静态预算、回执 | 改成实际格式逐项算账；加入运行峰值与完整资产指纹 |
| `crates/api/src/qwen4engine.rs` | 服务薄适配 | 只暴露已登记配置，不新增平行服务体系 |

上述 `expert source/descriptor/phase-aware dispatch` 是建议新增的轻量边界，不是声称代码已存在同名接口。

### 5.2 资产、布局和算术必须分开描述

建议加载后形成每个物理层的两份专家 descriptor：`gate_up`、`down`，包含：

- 源资产 hash、原 tensor 名、shape、expert 数；
- GGML type、block elems/bytes、行跨度、expert 跨度；
- repack 版本、量化 scales/codebook 语义、设备指针与实际分配 bytes；
- 调度支持范围：decode、verify、prefill；
- 激活格式、累加格式、split/reduction 合同。

初始化时完成格式解析和 kernel 选择；热路径不要逐元素做动态类型判断。新的格式不强塞入 NVFP4 的 `qs/aux` 隐含语义，避免把不同 scales 布局当成同一种。

旧的 `P0/P1` 标签存在两种含义：静态 memory profile 的 P1 与 `ASTRAL_P1_PREFILL` 计算开关并不等价。新回执必须单列权重、激活、累加、KV、block key、prefill chunk、verify 宽度和草稿，不能只记一个 P1 字符串。[R8][R13]

### 5.3 H 路线避免重复工作

H 路线保留现有：router、top-k、route sorting、scatter/gather、shared expert、SwiGLU/输出 combine、dense Q8、HC、GDN、QSA、PLE、LM head、草稿 ingest 和 StateTxn。

仅在 routed 专家内部替换：packed 读取 → tile 解码 → 矩阵乘 → 现有门控/合并。gate/up 同类型且同 K 时，继续共享输入与权重行读取；down 复用已有按 expert/token 的分组。合并的收益以 memory traffic、寄存器、occupancy 和端到端计时验证，不凭 kernel 数减少判断。

### 5.4 F 路线的额外工作不能省略

完整官方资产需要一个显式 canonical tensor adapter，逐项记录：GGUF 与 HF 名字、维度顺序、专家 row-stack、GDN V-head 顺序、拼接/拆分、HC 布局、norm 的 `1+w` 约定、PLE hash/conv 规则、QSA 分块与 tie-break、输出头与 token embedding 是否分离。

特别是：Catalog 能识别 BF16 PLE，不代表 GPU Session 已能读它。当前 `Weights::load` 对 PLE shard 要求 F8_E4M3 和 `weight_scale`，上传按每值 1 byte 读取；完整 BF16 GGUF PLE 需要新增 row provider。不能先将 BF16 PLE 重新量化成 FP8，又称之为“完整官方 GGUF 对拍”。embedding 同样要从 safetensors 行读取扩展到 GGUF provider。[R5]

## 6. 从 qwen4_fast 借鉴的具体机制

只以 `engine_iq.cu` 及其 sm86/sm89 兼容 kernel 为本轮参考。5090 的 Blackwell 专属路径不能直接作为 4090 性能依据。[R12]

### 6.1 完整机制映射与排期

QF 编号仅是本文的借鉴项索引，不构成第二套台账。每项的实际状态写入关联的 Q4-17Q / M4 / PW05 任务。

| 索引/机制 | qwen4_fast 代码入口 | 现有工程融合点与任务 | 准入与优先级 |
|---|---|---|---|
| QF-01：packed 专家权重 | `GMat`、GGML block 解码、`k_moe_gu_silu_q8_t1` / `k_moe_down_t1` | `Load::experts`、`GemvMatrix`、`Gemv::launch_ids`、BumpScope；Q4-17Q-02/03 | 最先做；先六格式 F32 参照，source 的 Q8 激活另列 C1 |
| QF-02：verify 多行共享读取 | `matmul_iq`、`k_moe_gu_silu_q8_grouped` / `k_moe_down_grouped` | 复用 PW04 / Q4-14b 的 shared rows 与 `launch_ids_grouped` | 同候选 T1/2/4/8 对拍；共享加载不等于允许改变累加 |
| QF-03：prefill worklist 与 tile 复用 | `k_moe_group_tokens_wl`、`k_moe_gu_silu_s8tc_pf_wl`、`k_moe_down_s8tc_pf_wl` | 消费现有 `sort_slots / moe_mma_items`；Q4-17Q-07、M4-MoE | 检查偏斜/空组/尾 tile/散回；先原算术，再 TC |
| QF-04：gate/up + SwiGLU 融合 | 同组 gate/up/SwiGLU 专家 kernel | 现有 gate/up row-stack、`Qwen4Ops::swiglu` | 保留激活与舍入可 C0；直接产生 Q8 激活是 C1 |
| QF-05：大块 prefill、分算子 scratch | `pf_chunk`、`allocate_states_and_scratch` | M4-A1/A2/A3；MoE 大块，reader/indexer 受预算子块化 | 权重容量闭合后扫 128–1024；不复制显卡容量启发式常数 |
| QF-06：中间块跳过 final HC/head | `prefill` 的 `run_lm_head=is_last` | `Session::launch` 已支持 `nl=0`，改 `prefill_chunks` 非末块调用；M4 已有任务 | 可先做的小 C0；保持末块原 dispatch、完整 taps/state 和评分路径 |
| QF-07：HC/residual/norm 融合 | `k_hc_mix_finalize_q8`、`k_hc_combine_cvec_norm_q8`、`run_hc_down_inj` | 现有 `hc_step / hc_mix / hc_inject / rms_groups`；承接 Q4-14e | 在新 HC 热点成立时做；控制向量关闭；PLE/tap/visit 边界保留 |
| QF-08：QSA scorer 和 GQA 共享数据 | `k_qsa_idx_score_s8tc_batched`、`k_qsa_splitkv_gqa8_iq` | 先完成 M4-B/B2/D；再单独改 `idx_select` 的打分部分、稀疏 reader | 复用 F32 加法树的调度按 C0；INT8 scorer / FP16 TC reader 为 C1 |
| QF-09：分桶近似选块 | `k_qsa_topk_512grp_iq` | 主线保留当前精确选择；挂 M4-QSA 可选算法子项 | **DEFERRED**；近似算法，必须独立长上下文质量门 |
| QF-10：只读 verify、接受后提交 | `k_gdn_recurrence_iq(state_out=nullptr)`、`commit_verify_state_body` | 在现有 StateTxn / PW05 内增加执行策略 | 状态对拍 C0；全接受也需 commit，净收益单独测 |
| QF-11：状态记录与批量 commit | save buffers、`k_gdn_conv_commit_all30_any_iq` | 复用 `Record`；研究 producer 直写记录、按 visit 批量提交；PW05/M4 | 上游批量提交可借鉴；记录直写是本地新设计，不冒称上游已实现 |
| QF-12：GDN chunk-64/WY | `k_pf_gdn_wy_prep_iq`、`k_pf_gdn_wy_state_and_out_iq` | `QwenOps::gdn` / scratch；M4-GDN | C1，先仅 prefill；strict verify/commit 保留递推 |
| QF-13：head 内 partial argmax | `launch_output_hc_and_lmhead`、`k_lmhead_packed_argmax` | Q4-14a 已有 GPU argmax；增量是减少完整 logits 写读 | 相同 head/算术才是 C0；评分和采样仍可取全 logits |
| QF-14：有限 Graph 与 draft+verify 连图 | `capture_graphs`、T1/T8、commit 图 | 现有 `Stream::capture / GraphExec / VirtualRange`；M4-Graph | 先纯 device 分段，再捕获；按命中率增加图，不一次常驻所有宽度 |
| QF-15：prompt lookup + DF2 + plain | `generate_spec` 中 `PosRing/hash4` 与窗口选择 | 新增轻量提案来源接口，统一走 `verify_greedy / StateTxn`；Q4-14 策略后续 | 先 greedy；输出/状态等价与净收益门，计索引和 CPU 同步成本 |
| QF-16：DFlash 尾窗/taps/私有 head | `k_df_capture_tap_iq`、`dflash2_commit_ctx`、`k_repack_lmhead_to_df_q4_0` | 保留 `DraftTaps / feed_draft / GpuDraft::ingest/propose`；草稿专项 | tap 语义不可硬抄；私有 head/FlashHead 独立计额外显存、接受率和净延迟 |

代码依据分别为 IQ engine、sm86 kernel 和 wave4 kernel；对应本项目入口以固定引擎版本为准。[R5][R7][R15][R16][R17]

### 6.2 MoE：复用现有路由与工作表

qwen4_fast 的主要价值是把量化字节读取、解码和同专家 token 的复用连起来。实施时继续使用当前 router / expert IDs / worklist / scatter，不另建一套路由排序。

其部分“ping-pong”命名对应同一 CTA 内对前后两个 32-token 分组复用解码后的共享权重，不等于已经实现 `cp.async` 或跨 CUDA stream 的异步重叠。迁移后先测读取字节与寄存器压力；真正异步拷贝是另一个候选，不能把命名当成已验证收益。[R16]

### 6.3 QSA：打分、选择、读取分开改

此处修正之前容易误读的一点：`k_qsa_topk_512grp_iq` 把 score 放入 256 个桶，阈值桶里按 group ID 填足预算，最后按 ID 排序。它没有在阈值桶内按原始 float score 精排；**可复现不等于精确 top-k**。[R15]

因此本项目按三个独立实验推进：

1. 数据复用：先完成现有 M4-B/B2/D，保持既有加法树和选择语义。
2. TC scorer：保持 F32 常驻 block keys，先临时量化 Q/K 测试 scorer；使用当前精确 selector。量化算术另走 C1。
3. 常驻 key 压缩或近似选择：各自独立资产/算法 profile，不与 scorer 同时开启。

同理，GQA8 共享 KV 是访问策略；将现有 FP8 E4M3 KV 换成 source 的 INT8 KV、或改 reader 的概率/累加格式，是另一项数值变化。200K 的 query batch 数也按当前工作区预算确定，不照搬 source 在不同长度下的硬编码选择。

### 6.4 StateTxn：减少快照与记录复制的增量设计

当前 PW05 已经是 snapshot + 记录输入 + state-only commit。新机制是在这套事务内部，尝试让 verify 不改可见 GDN recurrent/conv 和 PLE conv/history；QSA 写入的 tentative 行必须仍不可见。接受后调用现有状态提交接口。

这最多消除相关 snapshot/复制，不会消除仍需存在的 live recurrent state；约 63 MiB snapshot 与约 60 MiB live state 不能重复计作节省。也不能为每个 proposal 保存一份完整 GDN state，把省下的空间重新放大。

一个关键代价：当前全接受可以保留 verify 已写的状态，不必 replay；只读 verify 下全接受同样要执行 commit。因此分别测全接受、部分接受和频繁拒绝时的总成本，不能只测少了一次 D2D copy。

记录优化先研究将同值 producer 输出写入稳定的 Record slice，减少当前 visit 后的复制；上游也存在保存用的 memcpy，不能将“record 直写”当成它已经证明的实现。批量 commit 的指针数组由 ExecutionPlan 的 visit/state slot 生成，不复制 source 固定 30 个 GDN 层的假设，保住现有 Loop 底座。

验证覆盖每一种接受长度、全拒/全收、EOS、max output、cancel、尾容量和 reset。先按可见输出边界与“末 token 尚未消费”的约定求合法 commit 长度，再提交；不能照抄先 commit 全部 `n_acc`、再检查 EOS/输出截断的循环。[R5][R17]

### 6.5 GDN WY：先限定在 prefill

source 的 chunked WY 使用 BF16 中间量，宽 verify 与大接受批次也可能选该路径。保存 F32 recurrent state 并不能证明它与逐步递推相同。[R16][R17]

本项目先只做 prefill C1：覆盖 63/64/65、非整块尾部、不同 chunk 串接、长期状态漂移和真正 200K 任务。verify/commit 继续使用已证明 batch-invariant 的递推路径，直到有单独证据允许改变。GDN 若在新剖析下占比仍小，直接按收益停止条件后置。

### 6.6 Graph：先拆主机边界，再连设备操作

现有 Session 包含主机按行读 embedding/PLE、分配、上传和同步；草稿也可能需要主机 anchor embedding 与候选回读。不能把整个当前方法直接放进 capture closure。[R5]

实施顺序为固定 staging → 纯 device launch 段 → T1 图 → T8 verify 图 → 实际常用 commit 长度 → 需要时 draft+verify 连图。先保留主机接受判定；全 GPU 调度另立任务。source 本身也在每轮读取结果并同步，不能拿它宣称已经没有 CPU 往返。[R17]

图的键至少覆盖资产/layout/phase/shape/执行 plan/地址版本，以及 QSA dense→sparse 分支。临界位置从当前 spec 和可见集规则推导，不复制数字 2051。图共享 workspace 的前提是生命周期不重叠，Graph 捕获峰值和资源增长都纳入容量门。

### 6.7 三种提案来源统一，不与前缀复用混淆

prompt lookup 提供候选 token，DF2 提供候选 token，plain 相当于选择不起草；三者共享 target verify、拒绝点、事务提交和服务输出。实现轻量 `ProposalSource` 边界即可，不建立第二套 GDN/QSA/PLE 状态机。

lookup 可以参考 4-gram 的多位置索引、原 token 二次核对、较长上下文匹配、全接受扩大窗口/低接受缩小窗口。source 的窗口增长与收缩都是乘法，不将其笼统命名为严格 AIMD。先支持 8/16/32，收益足够再增加 64/128。[R17]

索引的建表、匹配、失败验证、回退 DF2/plain、同步和维护都计入请求总时间。source 的某个 decode 计时起点在初次建表之后，本项目必须补上这部分；不能把复制场景约千 token/s 外推到通用聊天。[R12][R17]

Q4-18 省的是下一次请求重复输入的 prefill；lookup 省的是当前生成重复片段的 target 步数。两者可以组合，但 prefix 编辑/截断/reset 后索引必须同步更新，候选 token 只有被接受后才进入历史；哈希碰撞、会话串扰和尾容量都需负控制。

### 6.8 LM head、HC 与草稿 head 分开验收

最小的生成路径改动：现有 `Session::launch` 已能用 `nl=0` 跳过最终 head，先让中间 prefill 块走该分支，末块保留原 `nl=1` 和原算术。DFlash taps、PLE/GDN/QSA 状态、MTP 可选状态照常更新。NLL/teacher-forced 的 `score()` 必须保留需要的全部 logits。[R5]

若进一步只算末块最后一行 final HC，可能把 `nt>8` 的 TF32 路径变成单行 P0 路径；除非显式保持原算术，否则按 C1。head 内 partial argmax 必须维持首个最大值的 tie 规则、有效词表、非有限值处理，并保留全 logits 的评分/温采样路径。

目标 head 的低精度或近似 shortlist 属于目标数值变化；纯草稿私有 Q4 head / FlashHead 只影响提案，不需要对每个参数重新做数千题的模型非劣确认，但必须证明 target 输出/状态等价，并测接受率、内存与净延迟。

source 的草稿占用数字还涉及单独 head 和 UVA/codebook；其较大显存卡配置可能把 token embedding 放 GPU。这里保留本项目现有 host embedding 与共享 target head 的优势，只有计出净收益才增加私有副本。DFlash taps 继续使用本项目的 `NextAttnInput` 语义和目标层配置，不能照源码数字再偏移一次。[R5][R16][R17]

尾窗优化要区分“采集 target taps”与“把 taps 投影成 draft context/KV”：source 仍在每个 chunk 采集 taps，减少的是最后 2048 token 窗口之外的 draft context 工作。先核实本项目是否仍有这部分冗余，再移植；不能因为看到相同窗口大小就重复实现。

### 6.9 资源启发式只借设计，不复制默认值

source 按显存档位自动选择 prefill/verify 宽度、embedding placement、私有草稿 head，某些档位还会自动切换 KV 格式或把冷专家放 UVA。对本项目，应由 MemoryPlan 和峰值回执驱动选择：全专家常驻、host embedding、当前 FP8 KV 是第一轮固定条件，PLE 保持有界按行读取。[R17]

不把“24 GB”映射成默认 `chunk=2048 / verify=128`，也不把 KV4 或专家 offload 偷渡成量化迁移的一部分。后两者若日后确有用途，分别立新容量/性能/质量合同，测 PCIe、主存和尾延迟。

不能照搬它的 FP16 累加：其部分大 batch dense 分支实际使用 FP16 输入与 FP16 累加，另一些走 BF16/FP32；“统一 INT8 TC”“所有优化都 C0”均不准确。当前模型卡/bench 的有限任务相同分数、单点 needle、spec parity，各自只支持自己的测试范围，不能替代本项目准入。[R12]

该仓库根 LICENSE 是 Apache-2.0；GGML 布局/codebook 文件另注明来自 llama.cpp 的 MIT 内容。移植代码时保留来源、原始声明和适用许可证信息。此前讨论的 Seppia 许可与此不是同一情况。[R12]

## 7. 实现顺序：先有可查错的路径，再融合

### 7.1 六格式 CPU oracle

先实现 block 解码，对每种格式覆盖所有 codebook/sign/scale 分支、零值、正负尺度、最大/最小码、跨块行边界和损坏输入。针对 IQ1_M 等特殊偏置/scale 表达单独建样本，不能套通用“整数乘单一 scale”假设。

与锁定的 GGML 实现比较解码后的数值；区分格式定义中的精确值、浮点舍入和矩阵累加。CPU float64 算子用于诊断累加误差，不要求所有 float32 GPU 点积与 float64 逐位一致。

负控制至少包括：错 codebook 项、错 sign bit、漏一组 scale、错 expert stride、gate/up 颠倒、down 转置、截断 block。负控制没有被检测出来，验证器不得 PASS。

### 7.2 原生 packed GPU 基准路径

建立一个慢但清晰的实现：原始或等值 repack 的量化权重常驻，tile 解码后按固定累加规则输出 F32。优先保证 T=1 与 verify T≤8 的 batch invariance。不能依靠整层全量 FP16 展开来获得“容易写”的性能路径。

逐层比较：同一输入 hidden、同一 router 输出、同一 expert ID、同一 combine weight 下的 gate/up、激活、down、最终 MoE residual。先解决专家算子，之后才看完整序列偏差。

### 7.3 无损布局与算术优化分开

- R-pack：只改字节布局、对齐和读取方式；解码语义必须相同。
- F-fuse：共享加载、合并 gate/up、减少中间存储；若保持原累加/舍入则按 C0 验证，否则进入 C1。
- A-math：INT8 激活、FP16 输入/累加、Tensor Core 新 reduction；各自独立 C1 合同。

每个阶段保存选择到的实际 kernel/shape/fallback，先检查候选确实被调用。不要把开了开关但一直 fallback 的实验登记为有效性能比较。

### 7.4 verify 宽度是执行语义的一部分

当前某些优化以 `rows > 8` 区分 prefill。将来 verify 扩到 16/32 时，不能因此误走 P1 prefill 的近似算术。建议 dispatch 显式接收 `phase = prefill / decode / verify / commit`，并在 phase 内再按 shape 选择 kernel。

plain/spec 的严格合同覆盖输入位置、KV 可见集、GDN/PLE 状态、最后一 token 尚未消费的约定以及候选前缀。扩大窗口必须 clip 到剩余容量和剩余输出，不得在 `204800 + 2048` 的预算之外再隐式写入一个 128 行尾部。

## 8. 质量比较：四类问题分别回答

本次“不能明显下降”转化为两项同时成立：**实现没有引入不受控偏差；实际部署候选相对当前能力达到预先约定的非劣门。** 不使用“有限测试没发现问题”替代统计证据。

### 8.1 对照矩阵

| 比较 | 回答的问题 | 不回答的问题 |
|---|---|---|
| R0 vs R0-C0 | 通用 C0 优化是否保持当前行为 | IQ 权重质量 |
| 同一 GGUF 的外部引擎 vs F 保守实现 | GGUF 语义桥、loader/kernel 是否正确 | H 混合资产是否正确 |
| H 的 CPU/未融合算子 oracle vs H GPU 基础路径 | 六格式、布局、路由与融合是否正确 | H 相对 R0 的任务质量 |
| R0 / R0-C0 vs H 或 F | 实际部署能力是否下降 | 不能由此证明等于 BF16 原模型 |
| 同候选保守路径 vs 优化路径 | 新 C1/融合/Graph 是否引入额外问题 | 不能借模型本身变化掩盖 kernel bug |
| 同候选 plain vs spec | 投机、状态提交和回滚正确性 | 模型压缩是否损失质量 |

若没有可执行的独立 H 全模型引擎，使用现有 CPU `ref_weights` / `model_ref` 扩展为同资产逐层 oracle，并记录全模型跨引擎覆盖缺口。不得把完整 F 的输出当作 H 的精确 oracle；二者权重本来不同。

### 8.2 三套数据，角色固定

1. **历史回归集**：已有 G0/G2、Qwen4 teacher-forced、E1、needle、服务 fixture、StateTxn 负控制；抓已知错误，保留历史 FAIL，不因换方案删除。
2. **开发/诊断集**：选择 S/XXS、定位敏感层、调融合和阈值校准。首轮建议 200–500 个配对任务，加真正长上下文的诊断子集。开发集不能反复充当最终验收集。
3. **正式保留集**：候选、指标、非劣界和最大预算先冻结；只对最终选定候选执行确认。需要扩大样本时按预登记的分阶段规则处理，或启用新的独立确认集。

每项数据保留文本 hash、模板后 token hash、来源/用途、长度、参考答案或可执行判题条件。与量化校准数据、公开高重复 benchmark 的重叠尽可能核查；无法排除的污染单独披露。

### 8.3 输入合同必须固定

- 固定 tokenizer、分段编码方式、chat template、effort、thinking、EOS/stop、max output、sampling 参数和随机种子。
- 同家族候选首先使用相同 token ID；与 Inkling 则保留同文本及各自 tokenizer 的独立矩阵。
- 贪心是实现一致性主线；真实使用的采样任务另做同参数、多 seed 配对，不要求跨模型生成逐 token 相同。
- H 第一轮固定 FP8 PLE、FP8 KV、F32 block keys、tmax=128、草稿参数；先 plain 质量，后验证 spec 对自身的等价。
- 正式 logits 使用 Qwen4 有效词表和实际 mask，不照搬 Inkling 的词表截断常量。全词表 log-softmax 用同一计算器；top-k+尾桶只用于筛选。
- 用 forced prefix 比较 teacher-forced 数值；自由生成分叉后不继续把“同一位置不同语义”的 logits 当作配对误差。

### 8.4 继承 E1 的真实指标

已核对当前 `q4_nll_compare.py`：

`pooled_ratio = Σ NLL_candidate / Σ NLL_reference`

现有实现按 item bootstrap 2000 次，seed=17，报告 95% percentile 区间。这是 **NLL 比值**，不是 PPL 比值；若报告 PPL，须另算 `exp(Δ mean NLL)`，两者不能互换。[R9]

新候选默认准入继承：

- pooled NLL ratio 的 95% 上界 `≤1.005`；
- 现有 E1 分组的 ratio 位于原合同 `1±1%` 范围；
- 既有长桶的每 token `ΔNLL ≤0.02 nats`，桶平均 `≤0.01 nats`；
- 位置缺失、重复、NaN/Inf、错误词表、模板不同、子命令失败一律不能 PASS。

既有“两侧±1%”门照旧执行：如果候选意外改善超过范围，先核查输入和统计口径，不直接改成更松的单边门。真正需要换成单边质量门时，应另立预注册合同，不能事后改判当前实验。

保留原 E1 结果，同时对新长文集合按文档聚类统计；同一文档切出的多个窗口不能假装是完全独立样本。补充报告平均 ΔNLL、p90/p99 文档退化、代码/中文/工具结果分组和 bpb。补充指标不能覆盖原 E1 FAIL。

### 8.5 任务质量非劣门

以下为本方案建议预注册的业务质量标准，首次候选测试前写入合同：

| 维度 | 数据与判题方式 | 默认切换门 |
|---|---|---|
| 编码/修复 | Java、Python、SQL、配置及跨文件修改；固定测试/编译器；失败分类 | 关键集合成功率差 `candidate−R0` 的配对 95% CI 下界 `≥−1 个百分点` |
| 工具使用 | tool/schema、参数、工具返回后的继续执行；不只解析成功 | 同上；已登记关键协议回归零新增失败 |
| 中文与指令遵循 | 多约束任务、信息抽取、结构输出、引用 | 预先定义可评分条件；关键分组同样检查非劣 |
| 数学/一般推理 | 固定答案或可验证过程终点 | 报成功率与配对区间；不能用该组改善抵消编码组下降 |
| 长上下文任务 | 多证据、多跳、代码定位与修复、跨位置依赖 | 独立报告，不用总均分掩盖 128K/200K 退化 |
| 生成稳定性 | 截断、复读、无终答、非法控制输出、异常空回复 | 历史关键用例零新增失败；总体缺陷率配对比较 |

“关键集合”在实验前由现有真实使用负载确定，不在看到结果后挑选。对于“所有预登记主要维度都须非劣”的联合准入，可用 intersection-union 规则：每项都过门才通过，不机械地给所有维度再做 Bonferroni。若要挑部分显著维度宣称成功、在同一正式集择优多个候选，或多次中途查看后停止，则另设相应的多重比较/序贯控制。没有客观判题的任务采用盲化顺序的成对审阅，保存判定规则和争议；不能只依赖另一个模型给一个平均分。

**样本不足的处理：** 先测 pilot 的 discordance（R0 对、候选错以及反向的比例），再估预算。净差为零、discordance 约 2%/5%/10% 时，将单一成功率差的常规 95% CI 半宽压到 1pp，粗略需要约 769/1921/3842 对；这是精度估算，不是正式功效保证，多分组要求可能更多。200–500 题可诊断明显问题，但不自动足以证明 1pp 非劣。

未观察到显著下降不等于已经证明非劣。CI 过宽时用现有台账枚举记录 `BLOCKED`，原因 `INCONCLUSIVE`；继续研究可以，默认切换不可以。若预算不足，明确保留 R0，不把结论写成“质量无损”。

主成功率和少量关键任务簇须在实验前写定；不隐含要求每个很小的长度/语言交叉桶都独立证明 1pp。小桶提供覆盖、数值和明显退化门；若某个长桶本身是必须单独保证的关键负载，则为它分配足够正式样本，不能用覆盖集替代。

### 8.6 真正的长上下文质量

输入桶至少包括 `32768 / 65536 / 131072 / 204800` token，而不是把 124 KiB 文本称为 124K token。每桶包含：

- 现有 28 个 needle 的全量回归；另加多深度、多 key、干扰 key 和近似文本，不仅中点单 key。
- 多跳证据组合、跨章节约束、相关但互相矛盾的片段、后文修订前文事实。
- 长代码库中的引用定位、跨文件关系、依据检索到的代码做可测试修改。
- 尾部连续生成，避免“能召回一个短答案但长生成崩坏”被漏过。
- forced-prefix NLL、QSA 选块、route/top-k、GDN 状态的诊断探针。

第一轮开发建议每桶至少 24 个独立任务，覆盖多个深度和至少三类任务；这 96 个任务是覆盖/定位起点，不是上述 1pp 非劣的样本保证。正式样本数量由 pilot 功效与预算决定。长桶的覆盖与数值门通过，可以允许研究分支继续优化；正式非劣证据不足时，服务默认仍保持 R0。

QSA 选块重合和 router overlap 在同资产 kernel 对拍中用于查错；**跨权重资产时它们允许自然变化**，不能要求 H 与 R0 所有选块相同，也不能仅凭 recall 高宣布质量合格。最终仍由 NLL 和任务结果判断。

当前 200K 无完整 BF16 参考可运行时，H/F 对 R0 的长任务与 NLL 可直接比较；报告为“相对当前部署”的证据。它不能变成“200K 相对原始 BF16 无损”。28/28 needle 也只证明这 28 个实例通过。

### 8.7 失败后的有限修正

最多两轮有证据支撑的修正，遵守现有 Lab 规则：[R2]

1. 第一轮若失败，定位到资产、布局、算术、协议、PLE 或真实任务能力；不能笼统地归因为“低位噪声”。实现错误先修，不用升精度掩盖。
2. 若是压缩质量，先比较 H-S 与 H-XXS；若仍有集中损失，考虑恢复少量完整 expert 组或采用完整 F 资产。每种都产生新 hash 和新候选 ID。
3. 敏感性分析只使用开发集。最终确认使用新的独立保留集；不得反复调整同一保留集上的层精度。
4. 质量仍不达标则结案 FAIL/NO_BENEFIT；保留 R0 并继续通用 C0 优化。不会为获取显存而把质量标准悄悄放宽。

### 8.8 根据变更范围选择验证，避免重复消耗 GPU

| 变更 | 必需验证 | 不重复扩大的范围 |
|---|---|---|
| H/F 目标权重身份变化 | 全部资产、数值、任务非劣、长上下文与服务确认 | 最终候选确认前不混入多个未归因目标变量 |
| 同算术 C0 布局/调度/Graph/只读 verify | 对应 kernel、token/state 等价、负控制、容量与性能 | 不为每个图数量或 tile 参数重跑数千题非劣 |
| 纯 proposal source / 草稿 head / lookup 策略 | target plain/spec 一致、所有状态边界、接受率和净收益 | 不把草稿分布变化当作 target 模型质量变化 |
| 目标激活/累加精度、WY、近似 selector、目标 head | 独立 C1 数值/长文与针对性任务，最终组合正式确认 | 不能借纯调度的 C0 PASS 覆盖数值变化 |

草稿接受率下降本身不是目标模型质量下降的证明；最终判断依赖 target 质量和包含 draft/verify/commit 的净延迟。反过来，接受率提高也不能证明 target 质量改善。

## 9. 释放显存后的探索顺序

### 9.1 第一顺位：大块 prefill 与已有工作区收敛

前置为 A1/A2 已验证、候选已通过开发质量和研究容量门。扫描 `tmax=128/256/512/1024`，只有 1024 仍有充分峰值余量且吞吐未收敛，才试 2048。

每档测实际上传行数、expert 每次访问的 token 数、expert 权重重复读取、稀疏 reader 子块开销、临时缓冲高水位、plain/spec decode 回归。先让 MoE 享受大块复用，QSA reader/indexer/GDN 按各自工作区预算使用子块，不把所有算子强迫成一个相同的 tmax。

200K 的新 TTFT 目标由候选剖析后冻结；旧模型 tmax 扫描显示这个方向有价值，但 **不承诺 50–55 秒，也不承诺达到 qwen4_fast 的公开数字**。

### 9.2 第二顺位：IQ 专家融合和 Tensor Core

先做相同算术下的权重共享、gate/up 融合、分组 MoE、输出 combine 与生命周期复用。再评估低位展开与 Tensor Core 的组合：

- Decode：通常权重读取与 tile 解码成本重要；保留小行数专门路径。
- Verify：共享同一专家权重的多行输入，保证 strict batch invariance；不因验证窗口改变隐藏的算术档。
- Prefill：按 expert 分组，解码一个 tile 后供多个 token 复用；记录分布偏斜和空组成本。
- INT8 激活：逐算子测量额外量化和 scale 开销，沿现有 C1 门独立验证。
- FP16/BF16 输入、FP32 累加：作为另一臂，不与 INT8 激活同时打开。
- FP16 累加：后置，仅在该算子有充分误差余量和显著端到端收益时立项。

量化权重更小会改变 cache 命中、解码开销与 roofline。旧的“MoE 占 37%”不能直接套用到新资产；每完成一个重要阶段重新做分项剖析。

### 9.3 第三顺位：QSA / dense 的现有方向

先复用通过 C0 门的 M4-B/B2/D。只有新热点仍指向 indexer / dense，才分别启动 TC indexer、dense MMA 和必要的 block-key 压缩。FP8 block keys 是约 187 MiB 量级的杠杆，且会改变选块数值；不再为解决总容量而抢在多 GiB 的专家减容之前。

HC 与 GDN 使用实测占比排序。完整 GGUF 的 HC 量化与 H 路线保留 HC 原有精度必须分别评估；不能借官方配方默认开启新的 HC 低精度。

### 9.4 第四顺位：投机策略，先回退再加宽

先保留当前 Q8 DFlash2、原窗口和 state-only commit，重新测候选下的 taps、接受长度与每轮成本。目标权重变了，草稿接受率可能变，即使草稿参数未变也不能沿用旧结论。

优先补 plain fallback：按上下文和任务桶记录 `plain / draft / verify / commit / host` 成本，比较固定 k 与动态门控。重用 T55 方法，但重拟合 Qwen4 当前候选的系数，不移植 Inkling 阈值。

只有测出更多行 verify 的边际成本划算，才扩到 16/32，再考虑 64/128。prompt lookup 只在代码编辑、长段复制等负载上单列，计入索引构建和 CPU 匹配时间。先测量，后决定是否给它长期工程预算。

FlashHead、独立私有 draft head、官方 MTP 更新均后置。它们会改变内存和接受率，应独立对照，不能一次把“换 target + 换 draft + 换 head + 改窗口”合并后只给一个速度数字。

### 9.5 第五顺位：Graph 与前缀复用

Graph 以固定地址、稳定 descriptor 和 shape 为前提；在工作区布局收敛后捕获。记录捕获峰值、每组图资源、生命周期和 fallback。资产/hash、repack、算术 profile、执行 plan、容量和地址变化均使相关图失效。

Q4-18 复用完整已提交状态：QSA KV/keys、GDN conv/recurrent、PLE conv/hash history、草稿 ring/taps/accepted boundary，以及仍未消费的 token 约定。跨资产切换后旧 KV/state 失效；不能因 tokenizer 相同沿用。

严格 P0 复用对照相同 launch 划分的重放；P1 增量与冷重算使用原先约定的数值/质量门，不能强行承诺逐位相同。先处理纯追加，再研究编辑前缀与精细截断恢复。[R1]

### 9.6 Loop 放在什么位置

完成普通 Qwen4 的质量/性能/会话复用验收，再从 LQ-R03 接续。IQ 权重可按物理层共享，但每个 visit 的 GDN/QSA/PLE 状态仍独立；额外状态要先过容量预算。

若此前 adapter 或 Loop 训练基于 NVFP4/BF16 的特定 teacher，不能自动迁移其质量结论到新的 H/F 资产。训练/校准时的 base hash、推理时的 base hash 与量化方式都写入身份；零初始化 adapter 的 no-op 必须对新的基座重新验证。

## 10. 性能比较与最终配置选择

### 10.1 四条线同时记录

1. R0 原发布配置：展示用户现在实际体验。
2. R0-C0：隔离公共 C0 优化的收益。
3. 候选同参数：tmax、KV、draft 保持一致，测权重切换本身。
4. 候选最优已验证配置：在同质量和容量门下选 tmax / draft policy，测可交付效果。

使用现有 HTTP / CLI 客户端和回执，输入桶至少 `1K / 8K / 32K / 64K / 128K / 204800`。同 token 数反映执行成本，同文本反映用户体验；跨 tokenizer 用 bpb、输出 bytes/s 和正确任务完成时间补充，不能只比 tokens/s。

### 10.2 测量合同

- 单 GPU 串行，固定预热和策略初态；A/B 交替、配对，正式每臂至少 3 次，噪声影响决策时增至 5 次。
- 记录 TTFT、纯 prefill、plain ITL、spec ITL、P50/P95、每轮接受数、输出 token/byte、完整请求时长、正确任务完成时间、功耗/温度/时钟与峰值内存。
- 对 kernel 级时间和端到端时间分别解释；异步 GPU 工作同步计时，不把尚未完成的 launch 当成耗时结束。
- 多轮策略复用 Session 时重置历史或按合同保持完全相同前史，避免预热改变接受策略。
- GPU 热点使用现有可用的 nsys/CUDA event/静态指令检查；不为取 profiling 权限修改驱动或生产配置。
- 推算收益低于 3%、或两轮有证据尝试仍无净收益的方向结案；新热点发生后才重开，不按旧占比反复优化。

### 10.3 默认候选的收益门

在质量、协议、状态、容量全部 PASS 的基础上，建议冻结：

- 同参数测试必须展示实际内存收益，不能仅凭文件更小；
- 优化后的候选在主要使用桶的端到端中位数不比 R0 慢超过 5%，同时检查配对区间与 P95；
- 200K prefill/TTFT 相对 R0 的改善目标至少 20%；若只达内存目标而速度暂未达标，标为“可研究候选”，不替代默认服务配置；
- 与 R0-C0 的比较单独报告，避免把 A1/A2/B/D 的收益全部归因于 IQ；
- 两候选均通过时，按质量、200K 峰值余量、实际正确任务完成时间、维护成本排序。既不能单凭平均分，也不能单凭最高 tokens/s。

上述速度门是新计划的建议合同值，不是已完成结果。正式运行前允许依据真实负载占比冻结更贴切的门；结果出来后不改变当前实验的判定标准。

## 11. 分阶段交付与退出条件

以下阶段按依赖推进；CPU 元数据、合同和数据准备可以并行，同一 GPU 上实验串行。任何阶段的“已写代码”都不等于该阶段 PASS。

### 阶段 A：冻结参照、收取当前队列、确认路线

交付 R0 完整 manifest、二进制 hash、现有资产/tokenizer/template hash、当前队列原始回执、source compatibility 报告、六格式/120 张量清单、host/disk 预算。已有 A1/A2/B/B2/D 的运行若正在进行，让它按现有合同结束并收证，不能无依据中断后丢掉状态。

退出：明确 H 路线是否允许拼接。若不允许，给出 F 路线的具体缺口和实现清单；不能将源兼容性待证的 H 直接交给默认配置。R0-C0 的组成必须只包含实际通过的提交。

### 阶段 B：合同、oracle 与最小加载贯通

冻结质量集、数值合同、容量门和判定器。补六格式 CPU 解码、输入边界/负控制；扩展专家目录与加载入口；分块上传到 arena，禁止双份完整专家同时驻留。

退出：全部 candidate tensor 能准确定位、类型/shape/stride 校验通过，CPU oracle 与规范实现一致，损坏/遗漏资产会被拒绝。此时可登记“格式与加载验证 PASS”，不能登记模型质量 PASS。

### 阶段 C：原生 plain 与开发质量

先 H-S，再利用相同实现跑 H-XXS；F 路线则必须完成完整语义 adapter 与 BF16 PLE provider。用小尺寸逐层 oracle、历史回归、开发 E1 和真实任务建立错误定位链。

退出：无实现错误、质量开发门可接受、内存有足够收益。若质量下降，按 §8.7 最多两轮定位/修正；否则停止该候选。未经性能优化的慢实现可以进入研究，不能成为服务默认。

### 阶段 D：DF2、长上下文和容量闭合

恢复当前 DFlash2，先验证 T≤8 的 plain/spec 一致，再扩到 32K/64K/128K/200K。验证全接收、全拒绝、部分接受、EOS、尾容量、cancel/reset 和 repeated request；统计接受率净变化。报告加载与运行全生命周期峰值。

退出：200K+DF2 正确性与研究容量门通过。此时才允许把释放的空间用于更大 chunk、更多图或更宽 verify。源资产量化质量不能由这一阶段的 self-consistency 代替。

### 阶段 E：融合 qwen4_fast 机制并重新优化 M4

按 §6、§9 的优先顺序：大 chunk / 专家共享 → 有界 IQ 解码与融合 → 新热点的 QSA/dense → 投机回退 → Graph / 更宽 verify / lookup。每个 C1 单独通过数值门，再参与组合。

退出：选出一个完整、可复现的部署 profile，并给出 R0、R0-C0、同参数候选、优化候选四组结果；未达预估收益的方向有结案理由。没有要求把本文所有机制都实现一遍；不通过收益门的明确停止。

### 阶段 F：独立确认、服务验收、默认候选交付

冻结最终候选及所有参数，在正式保留集确认非劣；运行 Q4-15 的协议/CLI/server 回归和多请求稳定性；按 XB-01 口径刷新比较。输出配置能力表与回滚演练结果。

退出：所有必需门 PASS 才更新默认候选身份。若统计证据不足，则 `BLOCKED / INCONCLUSIVE`，R0 继续承担默认能力。之后推进 Q4-18、Q4-16 与 Loop，所有结果仍写入原台账。

## 12. 对既有方案和台账的直接调整

### 12.1 原任务怎么处理

| 原任务/方向 | 新排期 | 原因与约束 |
|---|---|---|
| M1、Q4-15、M2a、M2b | 保留 PASS，作为 R0 证据 | 不用新方案改写历史 |
| XB-01 已测结果 | 保留；新增候选行 | 新资产、新配置不能覆盖旧行 |
| M4-A1/A2 | 立即收尾验收 | 解决上传/工作区问题，对新旧权重都有价值 |
| M4-B/B2/D 已排冒烟 | 收回执后按原门结案 | 通用 C0 成果进入 R0-C0；没有结果不能合入默认 |
| M4-C D0 已编排部分 | 保留单独回执；新扩展降为次线 | C1 不混入量化首轮基线 |
| 新的 NVFP4 专属 kernel 调优 | DEFERRED | 待确定量化主线；不在不稳定的格式目标上继续高成本优化 |
| M4-A3 / 大 chunk | 量化研究容量闭合后提前 | 可直接消耗已释放空间获得权重复用 |
| IQ 专家读取/融合 | 纳入新的 Q4-17Q 与 M4 联动 | qwen4_fast 的首要可迁移机制 |
| QSA TC / dense TC / GDN chunk | 按新 profile 热点排序 | 不延用旧占比和预计秒数 |
| Graph / spec fallback / prompt lookup | 按各自净收益门推进 | 使用同一个事务与服务框架 |
| FP8 block keys | 从容量必需项改为次级 C1 候选 | 权重减容更大，保留现有 F32 keys 有利质量隔离 |
| Q4-18 前缀复用 | 候选身份、状态合同稳定后 | 复用键须包含资产与量化身份 |
| Q4-16 总验收 | 新部署配置收敛后 | 包括质量、容量、性能、协议与回滚 |
| LQ-R03 及后续 Loop | 仍在普通模型总验收后 | 多 visit 状态重新预算，adapter 对新基座重验 |

### 12.2 可直接纳入 `07_tasks.md` 的关键路径文字

以下是计划调整正文，可放在“Q4 普通里程碑”的最新顺序说明下。版本号由实际入库时的台账版本递增确定，不抢占尚未公开的 v3.0.247。

> **2026-12-08 计划调整：权重容量与 qwen4_fast 机制融合。** 保留 M1、Q4-15、M2a、M2b、XB-01 的原始状态与证据。当前主线改为：收取 M4-A1/A2/B/B2/D 现有回执并冻结 R0/R0-C0 → Q4-17Q-00 来源/坐标兼容与资产账本 → Q4-17Q-01 质量、容量和数据合同 → Q4-17Q-02 六种专家 IQ 的 CPU oracle → Q4-17Q-03 原生 packed 专家路径 → Q4-17Q-04 开发质量 → Q4-17Q-05 200K+DF2/峰值容量 → Q4-17Q-06 候选选择 → Q4-17Q-07 与 M4 联动的大 chunk/融合/投机/Graph → Q4-17Q-08 最终独立确认与 XB/服务回归 → Q4-17Q-09 默认候选和回滚演练 → Q4-18 → Q4-16 → LQ-R03。
>
> 首轮 H-S/H-XXS 只替换 routed experts，其他权重、PLE、KV、draft 与输入合同沿用 R0；它们是独立的新资产。来源与转换兼容性无法闭合时，H 路线 BLOCKED，转为完整官方 GGUF 的 F 路线，补齐 dense/HC/GDN/PLE 语义适配后经过同样验收。完整官方模型分数不直接作为 H 的质量证据。
>
> qwen4_fast 借鉴项与已有底层架构融合：保留 ExecutionPlan、StateTxn、arena、shared rows、sorted MoE、服务层及观测体系。先采用 packed 常驻/有界解码/专家权重复用；后续按热点验证 QSA、GDN、Graph 和多源草稿。激活量化、低精度累加、block-key 量化各自按 C1 立合同。新的 NVFP4 专属高成本优化暂缓。plain/spec 相同仅作为自身投机正确性门；质量默认切换必须有相对 R0 的 NLL、真实任务非劣和真正长上下文证据。

### 12.3 子任务卡

以下 ID 挂在原 `Q4-17` 之下，M4 联动项使用原 M4 编号；不另建并行台账。表内状态是本方案建立时的初始状态，后续只在 `07_tasks.md` 更新。

| ID | 工作与交付 | 前置 | 退出门/失败处理 | 初始状态 |
|---|---|---|---|---|
| Q4-17Q-00 | R0/R0-C0 身份、源兼容报告、120 张量和实际字节账、磁盘预算 | 收取当前回执 | H 来源/坐标可闭合；否则登记 H BLOCKED 并明确 F 路线 | NOT_RUN |
| Q4-17Q-01 | 数据清单、质量/容量/速度合同、fail-closed 判定器与负控制 | 00；数据准备可并行 | 阈值先冻结、判题可复核、输入 hash 完整 | NOT_RUN |
| Q4-17Q-02 | 六格式 layout、CPU dequant、repack oracle、损坏输入测试 | 00 | 所有实际格式覆盖；负控制必须失败 | NOT_RUN |
| Q4-17Q-03 | H 的专家 adapter、arena、GPU packed plain；或 F 完整 adapter | 02 | 算子/层对拍、严格目录校验、无全量展开常驻 | NOT_RUN |
| Q4-17Q-04 | 两候选的开发 E1、真实任务、敏感点诊断 | 01、03 | 无实现错误；开发质量达门；最多两轮修正 | NOT_RUN |
| Q4-17Q-05 | DF2、200K、StateTxn、加载/运行峰值、host I/O | 04 | plain/spec、边界、容量门全过 | NOT_RUN |
| Q4-17Q-06 | 开发阶段候选选择与正式样本预算 | 04、05 | 比较 S/XXS 的质量/容量/成本；预算不足如实 BLOCKED | NOT_RUN |
| Q4-17Q-07 | 与 M4-A3、专家融合、QSA/dense、spec/Graph 联动 | 06、通用 C0 收尾 | 每个改动独立归因；组合后回归；无收益及时停 | NOT_RUN |
| Q4-17Q-08 | 最终保留集、正式非劣、XB-01 新行、Q4-15/长会话回归 | 07 | 质量/速度/容量/协议/状态全部通过 | NOT_RUN |
| Q4-17Q-09 | 部署 profile、完整资产 manifest、默认候选、回滚演练 | 08 | 能加载/复现/退回 R0；默认身份与回执一致 | NOT_RUN |

`INCONCLUSIVE / INCOMPLETE / IMPLEMENT / GO_RESEARCH` 若作为细分原因或机器结果保留，不作为新增台账状态；对外状态继续使用既有七种枚举。缺输入、缺证据记 BLOCKED，明确原因。

### 12.4 需要同步的文档与工具

- `docs/07_tasks.md`：顺序、子任务、实际状态与证据链接。
- `docs/01_model.md`：R0 与 H/F 的资产身份、源文件、字节、预期 SHA 和实际 SHA。
- `docs/05_validation.md`：本次预注册合同及与既有 num/E1 门的关系；历史阈值不覆盖。
- `docs/08_runbooks.md`：加载、峰值采样、服务 profile、回滚与缓存失效。
- `tools/q4/README.md`：新增工具入口、参数、输出、退出码；继续复用既有比较器与 XB 客户端。
- `research/20261208/`：本方案、来源清单、头部/分配核对回执、实验方法与结果。
- `research/corpus/`：按现有规则同步来源清单/回执和 corpus checks；来源/结果/任务重开在同一提交内闭合。[R2]

本方案没有虚构一个现成 `qwen4-iq` 命令。新 loader/profile/validator 的 CLI 参数在实现后登记到原 CLI 与 tools README；报告中的 JSON 只是待实现的合同示例。

## 13. 回执与资产合同

### 13.1 最小 manifest 字段

在现有 RunReceipt/Identity 体系扩展 schema，避免另起一套不能关联历史实验的日志格式。以下示例不包含尚未核实的完整 R0 revision，也没有用假 hash 伪装已完成；`null` 在正式运行准入时必须被拒绝。

```json
{
  "schema": "q4-quant-candidate-v1",
  "candidate_id": "H-S",
  "status": "NOT_RUN",
  "engine_commit": "74605e1fb83c4c5c613f89bef662db7395024914",
  "binary_sha256": null,
  "baseline_manifest_sha256": null,
  "source_compatibility_receipt_sha256": null,
  "expert_source": {
    "repository": "ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF",
    "revision": "44ffdcf79f095f919c39039aec829d7591813fe9",
    "variant": "IQ3_S",
    "routed_tensor_count": 120,
    "expected_payload_bytes": 13119782912,
    "actual_file_sha256": null,
    "allocation_sha256": null
  },
  "nonexpert_source": "exact-reference-to-R0-manifest",
  "tokenizer_sha256": null,
  "template_sha256": null,
  "canonical_transform_version": null,
  "repack_version": null,
  "repack_payload_sha256": null,
  "numerics": {
    "expert_activation": "f32-reference-first",
    "expert_accumulator": "f32-reference-first",
    "nonexpert_dispatch": "unchanged-from-R0",
    "kv": "fp8-e4m3-with-f32-scales",
    "block_keys": "f32",
    "ple": "unchanged-R0-fp8-scaled-host-rows",
    "draft": "unchanged-R0-q8-dflash2"
  },
  "capacity": 206848,
  "max_input": 204800,
  "tmax": 128,
  "verify_rows": 8,
  "execution_plan_sha256": null,
  "quality_contract_sha256": null,
  "dataset_manifest_sha256": null
}
```

实际二进制应是候选实现提交，而不是永远使用上述基线 commit；验收器检查二进制 SHA、dirty diff、编译参数、实际 dispatch 与 manifest 一致。原始模型文件 SHA 和运行布局 SHA 同时存在，不能用其中一个代替另一个。

### 13.2 每次实验的最小证据

```text
manifest.json          完整资产、二进制、输入、参数、合同身份
run.json               当次执行时间、硬件、驱动、命令与策略初态
metrics.json           NLL、任务、性能、内存与分组结果
verdict.json           门、实测值、状态、失败/不确定原因
memory_stages.jsonl    分阶段live/reserved/free与高水位
dispatch.jsonl         实际kernel、phase、shape、fallback
pairs.jsonl            成对任务结果/差异与判题证据索引
stdout.log / stderr.log
evidence.sha256        原始结果和可重建输入的hash清单
```

大 logits/tensor dump 可以不进 Git，但保留可访问原件或足以重建的精确输入、二进制、命令和资产。只有一个 hash、没有原件也不能重建，不算证据闭合。

### 13.3 显存账本字段

至少单列 `expert_source_payload / expert_runtime_layout / dense / norms_router_hc / embedding_gpu / codebooks / kv_values / kv_scales / index_keys / index_scores / recurrent_state / snapshot / txn_record / draft_weights / draft_head / draft_ring / workspace / graph / context_modules / arena_padding`。

其中不适用项填零并注明原因。主机侧记录 `embedding / ple_mapping / resident_rows / page_cache / pinned_buffers / conversion_peak`。共享缓冲只计一次，但要写其生命周期和被哪些算子复用。

## 14. 默认切换、回滚与会话兼容

### 14.1 技术准入清单

只有以下全部满足才可交付默认候选：

1. 资产来源、坐标与格式合同通过；完整候选 hash 可复现。
2. CPU/GPU 算子与逐层验证有效，负控制被抓到。
3. 既有回归、正式 E1/长上下文和真实任务非劣门通过。
4. plain/spec、StateTxn、EOS/取消/reset/尾容量通过。
5. 同部署条件下的峰值容量与 host/disk 预算通过。
6. 最终性能门通过，R0-C0 对照单列。
7. 服务与 CLI 一致；当前支持的 tool/schema/reasoning 行为通过。
8. 回滚演练完成，并保留 R0 的原始资产、二进制和配置。

### 14.2 实施切换

将最终 profile 和资产目录以独立版本发布到实验目录；在现有维护窗口机制下结束旧会话，加载新身份，运行固定 canary 与 readiness。默认选择指向一个完整 manifest，避免只替换某个权重文件而沿用错误的模板/Graph/状态。

目标切换仅涉及本方案通过验收的普通 Qwen4 路径；文本服务当前不支持的输入类型，不因为完整 GGUF 带 vision/MTP 张量就自动对外宣告支持。

### 14.3 回滚条件与动作

出现持续非法输出、任务关键回归、OOM、加载峰值超预算、取消/reset 状态异常、资源持续增长或实际配置不匹配时：

1. 停止给该候选新会话，保存原始失败回执和输入。
2. 使用既有 `lab_window` 服务操作恢复 R0 profile；不靠 kill/pkill 处理生产进程。
3. 丢弃候选对应的 KV、GDN/PLE 状态、draft ring、prefix cache 与 Graph；用 R0 从原 token 前缀重算。
4. 运行相同 canary，确认身份和结果恢复，再恢复流量。
5. 候选任务按证据改判/重开；不删失败实例，不覆盖旧结果。

流程能否执行必须实际演练。新旧模型的 cached state 不可交换；仅保留原始输入文本/token 和可重放的业务上下文。

## 15. 立即开始的工作包

### 15.1 控制机现在即可完成

- 收集当前远程/本地 HEAD、正在执行队列与尚未上传回执；冻结 R0 和已验证的 R0-C0。
- 将 §12 的计划调整纳入原台账，挂入十个子任务；同步 `01/05/08` 与 sources/corpus。
- 固定本文两份候选 header、allocation、公开预期 hash，编写 inventory/bytes 校验器。
- 审计来源/坐标兼容性，决定 H 还是 F；准备六格式 oracle 和负控制。
- 冻结开发集与正式集的用途、NLL 口径、任务指标、容量与速度门；完成判定器的缺件/NaN/负控制测试。
- 复用现有 receipt/client/statistics 工具，新增部分只补实际缺口。

### 15.2 第一个 4090 窗口

先按 Lab 规约检查驱动指纹、可用磁盘/主机内存和 GPU 空闲状态；构建前后运行现有 guard。构建/预检与正式计时隔离；已有 `q4_precheck.sh` 接口为 `<bundle> <commit> <绝对输出目录>`，继续按其合同运行。[R13]

本窗口优先执行：当前 C0 工作收尾 → 新格式 GPU 算子和层对拍 → 短 plain / 开发质量 → 固定 tmax128 的容量分解。没有完成短路径错误定位之前，不安排 200K 大批量跑分。

第一轮运行后根据实测耗时估算正式任务预算：

`预算 = Σ(每任务输入耗时 + 最大输出耗时) × 配对臂数 × seed/重复数 + 构建/冷加载/确认预算`

先给 pilot 小预算，再根据 discordance 和长输入成本决定正式样本规模。不承诺“两个工作日完成全部质量证明”，也不凭未运行的 tok/s 估一个看似精确的 GPU 小时数。

### 15.3 每个窗口结束时必须回答

“这次改变了哪一个变量？它实际命中了什么路径？相对谁比较？质量如何？峰值占用多少？下一步由哪条证据决定？”

缺少任何一个答案，先补证据，不自动扩大配置。优先让有限 GPU 时间回答路线是否成立，而不是积累无法归因的 benchmark。

## 16. 何时才考虑更换模型家族

以下情况出现后再重开模型家族选择：两候选及有限保护方案都无法满足质量；源兼容/完整导入工程成本明显超过收益；packed runtime 实际收益太小；或大块 prefill 后 200K 目标仍因架构成本无法达到。

先回到现有可工作的 R0/R0-C0；用同一真实任务、200K 能力和端到端指标比较备用模型。较小 dense 或较小 MoE 可以作为试验平台，但必须重新验证长上下文、工具调用、代码能力、draft 兼容与架构迁移成本。不会仅按参数量少、文件小或网上分数高就替换默认。

当前证据支持先探索同家族的专家低位资产：能继续利用已经投入的 QSA/GDN/HC/PLE、事务、草稿和服务架构，且存在可精确计算的多 GiB 容量空间。这个判断是工程优先级，不是预先认定候选质量一定通过。

## 17. 资产附录与可复算数据

### 17.1 固定下载身份

发布仓库：`ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF`。

固定 revision：`44ffdcf79f095f919c39039aec829d7591813fe9`。

| 文件 | 整个第一分片字节数 | 发布元数据中的 SHA-256 |
|---|---:|---|
| `Qwen4-35B-A3B-GSQ-RCO-IQ3_S-00001-of-00002.gguf` | 16,613,949,728 | `4177fa7433d4f4d98a079d2520ae85316151ed883b2a2f2fd1ab05d18c2d73c6` |
| `Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS-00001-of-00002.gguf` | 15,537,914,144 | `6c9edd5ee7913f23bb57160408b0f9c7acf9d92354b84dcaba7bdbc0a0e5b033` |

本次使用元数据和 HTTP Range 读取两份 GGUF 头部，没有下载全部大权重。两份实际头部的 911 个 tensor 名字/维度相同，各自类型与官方 allocation 逐项相符。表中完整文件 SHA 是发布者预期值，**不是本次本地全文件校验的结果**；实施下载后必须再计算实得 SHA。

两份 header 解析出的 routed tensor 均为 `[2048,512,256]` 或 `[512,2048,256]`，每个有 `2^28` 个元素；gate/up/down 总共 120 个。维度先按 GGML 的内存顺序解释，再映射到当前 `[expert, row, column]`，不把数组显示顺序直接当 C row-major。

第一分片还含 embedding、MTP 与其他主干张量。H 路线只抽取被清单允许的专家数据，当前 DFlash2 不加载其 MTP。完整文件与专家 payload 是不同的范围。

### 17.2 字节数复算示例

以下只计算量化 payload，不预测 GPU 运行峰值：

```python
block_bytes = {
    "IQ1_M": 56,
    "IQ2_XXS": 66,
    "IQ2_XS": 74,
    "IQ2_S": 82,
    "IQ3_XXS": 98,
    "IQ3_S": 110,
}
counts = {
    "H-S": {
        "IQ1_M": 2, "IQ2_XXS": 4, "IQ2_XS": 2,
        "IQ2_S": 5, "IQ3_XXS": 16, "IQ3_S": 91,
    },
    "H-XXS": {
        "IQ1_M": 2, "IQ2_XXS": 11, "IQ2_XS": 9,
        "IQ2_S": 22, "IQ3_XXS": 10, "IQ3_S": 66,
    },
}
elements_per_tensor = 2048 * 512 * 256
r0_expert_bytes = (
    32212254720 // 2
    + 32212254720 // 16
    + 40 * 256 * 2 * 4
)
for candidate, types in counts.items():
    assert sum(types.values()) == 120
    payload = sum(
        count * (elements_per_tensor // 256) * block_bytes[fmt]
        for fmt, count in types.items()
    )
    saved = r0_expert_bytes - payload
    print(candidate, payload, saved / 2**30)
```

预期输出：

```text
H-S   13119782912   4.6563262939453125
H-XXS 12108955648   5.5977325439453125
```

完整官方 GPU tensor payload 若排除 token embedding 与 MTP，分别为 S `15,099,032,064 B`、XXS `14,022,996,480 B`。这用于 F 的资产盘点，不用于直接预测 H 的占用；H 保留当前非专家权重，计算已在 §4 分开。

### 17.3 执行者交接时的状态解释

| 内容 | 本次是否已经完成 |
|---|---|
| 固定远程台账/引擎/参考仓库版本与读取源码 | 已完成 |
| 读取两候选 GGUF 头部、核对分配和计算 payload | 已完成 |
| qwen4_fast 16 项机制的源码与现有架构映射 | 已完成 |
| 独立探索方案、质量合同建议、台账替换段 | 已完成 |
| H 的源兼容性全部闭合 | 尚未完成，Q4-17Q-00 前置 |
| 下载并本地校验全部模型文件 | 尚未执行 |
| 实现 IQ loader/kernel、运行 4090 验证 | 尚未执行 |
| 更新远程台账或切换服务默认配置 | 尚未执行 |

后续落地从 §15 开始；不能因本文已经给出精确字节计算而跳过真实的加载、质量和峰值验收。

## 18. 来源与证据索引

引擎与 Lab 链接固定到本次核查的 commit。外部动态模型卡注明本次读取日期；若其内容以后变化，仍以这里登记的资产 revision、allocation 与公开文件 SHA 复核。

| 编号 | 来源 | 本文使用范围 |
|---|---|---|
| R1 | [Lab 唯一台账 07_tasks.md][R1] | v3.0.246、历史 PASS、实测性能/显存、M4 进度与普通 Qwen4/Loop 顺序 |
| R2 | [Lab 执行合同 AGENTS.md][R2] | 唯一状态真源、窗口/驱动约束、阈值冻结、两轮停止、来源回执规则 |
| R3 | [引擎固定版本树][R3] | 本次已推送源码快照 |
| R4 | [Qwen4 权重目录 weights.rs][R4] | ExpertFormat、shape/type 约束、组别与 payload |
| R5 | [Qwen4 Session / Weights / StateTxn 实现][R5] | 加载、PLE、prefill/head、执行/状态/草稿融合点 |
| R6 | [GGML 类型与量化实现][R6] | 当前类型识别/layout/dequant/repack 的覆盖边界 |
| R7 | [Gemv/Gemm 与调度 ops.rs][R7] | shared rows、sorted MoE、类型与 shape 分派 |
| R8 | [Qwen4 memory.rs][R8] | 当前状态布局、静态估计与需修正项 |
| R9 | [NLL 比较器][R9] / [M2a 检查器][R9b] | sum-NLL ratio、bootstrap 与既有质量门 |
| R10 | [ISTA 官方发布模型卡][R10] | 候选定义、评测口径/噪声、PLE、MTP、使用格式；2026-12-08 核查 |
| R11 | [IQ3_XXS allocation][R11] / [IQ3_S allocation][R11b] / [固定文件树][R11c] | 实际格式、120 专家张量、文件身份与字节核算 |
| R12 | [qwen4_fast 固定版本][R12] / [benchmark 报告][R12b] | 参考实现范围与公开结果的适用边界 |
| R13 | [Q4 工具 README][R13] / [M4-C D0 脚本][R13b] | 已有工具接口、最新编排与“未见结果”边界 |
| R14 | [RadixArk 模型卡][R14] | 原始资产精度、2026-12-07 更新与谱系声明；2026-12-08 核查 |
| R15 | [qwen4_fast sm86 kernel][R15] | 专家/稀疏 reader、近似分桶 selector 等源码 |
| R16 | [qwen4_fast wave4 kernel][R16] | packed TC、worklist、GDN WY、head kernel |
| R17 | [qwen4_fast IQ engine][R17] | Graph、资源分档、生成/提交顺序、lookup、tail/head/draft 控制流 |
| R18 | [llama.cpp Qwen4 支持 PR #33626][R18] | 完整官方 F0 对照执行器的支持入口 |
| R19 | [qwen4_fast LICENSE][R19] / [GGML 来源声明][R19b] | 参考代码许可与需保留的上游声明 |
| R20 | [Lab 数值/质量规范][R20] | oracle、全词表、负控制、fail-closed 与历史数值门 |
| R21 | [CUDA 内存查询说明][R21] | free 查询不等于全生命周期可分配保证；未要求升级工具链 |
| R22 | [GSQ 实现][R22] / [RCO 实现][R22b] | 方法和格式关系的背景；不替代具体资产源兼容证明 |

[R1]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[R2]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/AGENTS.md
[R3]: https://github.com/lkyprogramer/inkling-4090-engine/tree/74605e1fb83c4c5c613f89bef662db7395024914
[R4]: https://github.com/lkyprogramer/inkling-4090-engine/blob/74605e1fb83c4c5c613f89bef662db7395024914/crates/model/src/qwen4/weights.rs
[R5]: https://github.com/lkyprogramer/inkling-4090-engine/blob/74605e1fb83c4c5c613f89bef662db7395024914/crates/model/src/qwen4/session.rs
[R6]: https://github.com/lkyprogramer/inkling-4090-engine/blob/74605e1fb83c4c5c613f89bef662db7395024914/crates/quant/src/lib.rs
[R7]: https://github.com/lkyprogramer/inkling-4090-engine/blob/74605e1fb83c4c5c613f89bef662db7395024914/crates/kernels/src/ops.rs
[R8]: https://github.com/lkyprogramer/inkling-4090-engine/blob/74605e1fb83c4c5c613f89bef662db7395024914/crates/model/src/qwen4/memory.rs
[R9]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/tools/q4/q4_nll_compare.py
[R9b]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/tools/q4/q4_17_m2a_check.py
[R10]: https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/blob/44ffdcf79f095f919c39039aec829d7591813fe9/README.md
[R11]: https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/blob/44ffdcf79f095f919c39039aec829d7591813fe9/tensor-allocation/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS.rco-allocation.txt
[R11b]: https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/blob/44ffdcf79f095f919c39039aec829d7591813fe9/tensor-allocation/Qwen4-35B-A3B-GSQ-RCO-IQ3_S.rco-allocation.txt
[R11c]: https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/tree/44ffdcf79f095f919c39039aec829d7591813fe9
[R12]: https://github.com/chenwainuo/qwen4_fast/tree/3b5085ecae44b301af3354d858bb552afd098138
[R12b]: https://github.com/chenwainuo/qwen4_fast/blob/3b5085ecae44b301af3354d858bb552afd098138/BENCHMARK_REPORT.md
[R13]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/tools/q4/README.md
[R13b]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/tools/q4/q4_m4c_d0.sh
[R14]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-NVFP4
[R15]: https://github.com/chenwainuo/qwen4_fast/blob/3b5085ecae44b301af3354d858bb552afd098138/csrc/kernels_iq_sm86.cuh
[R16]: https://github.com/chenwainuo/qwen4_fast/blob/3b5085ecae44b301af3354d858bb552afd098138/csrc/kernels_iq_w4.cuh
[R17]: https://github.com/chenwainuo/qwen4_fast/blob/3b5085ecae44b301af3354d858bb552afd098138/csrc/engine_iq.cu
[R18]: https://github.com/ggml-org/llama.cpp/pull/33626
[R19]: https://github.com/chenwainuo/qwen4_fast/blob/3b5085ecae44b301af3354d858bb552afd098138/LICENSE
[R19b]: https://github.com/chenwainuo/qwen4_fast/blob/3b5085ecae44b301af3354d858bb552afd098138/csrc/ggml_iq_common.cuh
[R20]: https://github.com/lkyprogramer/CodexGame/blob/b8cdec9b437f9facbc162b63c98555c2086e6d4b/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[R21]: https://docs.nvidia.com/cuda/cuda-driver-api/cuda_driver_api/group__CUDA__MEM.html
[R22]: https://github.com/IST-DASLab/GSQ
[R22b]: https://github.com/IST-DASLab/RCO
