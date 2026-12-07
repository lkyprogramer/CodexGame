# Seppia × 自有 RTX 4090 推理引擎：Qwen4 200K 后续独立探索与优化方案

**版本：1.0｜日期：2026-12-07（Asia/Shanghai）**  
**适用硬件：RTX 4090 24 GB、64 GB 主存；单活跃会话；输入上限 204,800 tokens。**  
**主项目：lkyprogramer/inkling-4090-engine，当前 Qwen4 分支 q4-m0。**  
**文档性质：独立研究与候选改造设计。本文不更新正式台账、不分配 GPU 队列、不修改默认配置、不替代现行里程碑。**

> **决策：Seppia 值得作为“算子实现与单卡运行路径”的对照，但当前最有价值的增量是改善 Qwen4 的 prefill、主机输入准备、Graph 接线和投机退让；不是重建 PLE、StateTxn 或显存管理框架。**  
> 当前 M2a 已 PASS。M2b、XB-01 的质量补测、M4、Q4-18、Q4-16 继续按原台账推进；Looped-Qwen4 保持在普通 Qwen4 收敛之后。

## 阅读导航

- **当前事实与差距：** 第 0–4 节。
- **基线与公平对照：** 第 5 节。
- **容量和运行身份：** 第 6 节。
- **具体底层改造：** 第 7–11 节。
- **工程约束与实验验收：** 第 12–13 节。
- **可执行工作卡、依赖和交接：** 第 14–17 节。
- **风险、停止规则、证据边界与来源：** 第 18–20 节。
- **附录：** 实验记录模板、复现实验入口、任务交接清单。

---

## 0. 本次调研的结论与边界

### 0.1 五项直接决定

1. **沿用自有 Rust/CUDA 引擎。** 当前已有设备状态事务、按 visit 执行的计划、NVFP4 专家常驻、Dense Q8、FP8 KV、DFlash2 和服务薄适配。Seppia 不构成整体替换的理由。
2. **将 Seppia 的最强借鉴点落在现有 M4。** 候选包括 SM89 可运行的 GDN 分块 prefill、QSA 评分/选择/稀疏计算、MoE 与 chunk 大小、持久 host staging、普通 CUDA Graph，以及按真实成本选择 plain/spec。
3. **保持 M2b 当前的容量路线。** 先验证草稿 Q8 和权重 arena；FP8 block keys 是不够时的后备。本文不重新把 indexer 量化列为必做，也不将 SealKV/KV4 或专家分页塞进 200K 主线。
4. **重新规范外部对照。** 自有 Qwen4 使用 RadixArk ModelOpt NVFP4 Safetensors；Seppia 已公布主表使用 Unsloth UD-IQ4_XS GGUF。当前不具备“同资产纯引擎倍率”的证据。HTTP 接口也不同，需独立适配和身份校验。
5. **把质量证据和性能证据分别保留。** 本次确认 Seppia 有真实优化代码，也确认其公开长上下文吞吐、短 KL、少量 needle 的证明范围有限。任何外部 PASS 都不能替代本项目冻结的质量门。

以上判断分别来自正式台账、双方固定提交的代码及 Seppia 原始基准；不是在用户 4090 上新运行得到的结论。[L01][L02][L03][E01][E02][S01][S02]

### 0.2 本次完成了什么

- 读取正式台账最新固定快照、M2a 检查器输出、XB-01 报告及其复核、实际客户端/队列和预算更正记录。
- 精读自有引擎 Qwen4 Session、draft、memory、plan、QSA/GDN/CUDA kernels、Graph/VMM/arena、HTTP Qwen4 backend，以及 Inkling 已有 Graph 路径。
- 精读 Seppia Qwen4/GDN/QSA/PLE/专家缓存/Graph/rollback、基准 harness、metrics、质量检查器和许可证。
- 对上一轮回答的泛化和过时状态作了修正；将建议映射到已有任务，不重复立项。
- 本文只交付文档。没有连接或占用用户 4090，没有编译运行上述引擎，没有启动实验或变更仓库。

### 0.3 证据分级

| 标记 | 含义 | 可以支持的结论 |
|---|---|---|
| 台账实测 | 用户正式台账和归档原始结果 | 在已记录配置、样本和门限内的结论 |
| 源码核实 | 固定 SHA 的可执行分支/数据结构 | 代码存在、静态路径及限制 |
| 作者实测 | Seppia README/metrics 中作者报告 | 外部对照候选，不能称独立复现 |
| 推导 | 基于源码常量或已测数值的算术 | 上界、容量或收益假设 |
| 建议 | 本文新提出的实验与改造 | 尚未实现、未运行、未登记为 PASS |

源码注释中的旧状态、设计枚举、模板字段均不能单独证明运行时能力；代码 HEAD、实际二进制和实验使用提交也不能混为一谈。

---

## 1. 固定快照与事实来源

### 1.1 本次审计基线

| 对象 | 固定版本 | 时间/用途 |
|---|---|---|
| Qwen4 远端源码 | q4-m0 @ **3f825885b8ff689ab11af2644417a86cfaf25f20** | 提交时间 2026-12-07 16:13:24 +08:00 |
| 正式台账 | CodexGame / 4090-report @ **99620951a46a7b9fabe3dee1d3d943be5d21e906** | **Lab v3.0.240**，提交时间 2026-12-07 20:52:54 +08:00 |
| XB-01 的 Inkling 基线 | fork main **2231cb1**；二进制 SHA256 前缀 **d94cf6f9** | 用于本次台账的双模型对照，不等同于远端 main 当前 HEAD |
| XB-01/M2a 的 Qwen4 二进制 | F = **3f825885**；SHA256 **c8155032aa0f8e037f5446035cda8c84f826b917518b60bcf257c3b4050b75af** | 与 Qwen4 远端源码对应 |
| Qwen4 权重 | RadixArk Qwen4-35B-A3B NVFP4，revision 前缀 **7d83fac** | ModelOpt per-expert NVFP4；主存 FP8 PLE |
| Qwen4 DFlash2 | RadixArk，revision 前缀 **cb9d9b2** | 具体分片 SHA 以现有 lock/运行回执为准 |
| Seppia 源码 | main @ **9bb1fcd75288d4f0995632f0feceadc09eb8fde2** | 提交时间 2026-12-07 20:32:14 +08:00 |
| Seppia 收尾时新增提交 | **67e3b82e5acbda9b72766eaf4b8715ebbd8162a4** | 2026-12-07 21:23:28 +08:00；增量核查见 §1.4 |
| Seppia 历史性能数据 | metrics 中为 main/post-R2 等版本描述 | **未逐次给出完整二进制/commit SHA；不能默认等于上述审计 HEAD** |

来源：[L01][L04][L05][S02]。本文只使用已读取的短 revision，不补造未取得的模型完整 SHA。

### 1.2 本地候选与远端源码的差别

台账记录 M2b 两个本地候选 **51133e1 / dfeb0c6**：草稿 Q8 和权重 arena，截点状态为“已实现、尚未构建，冒烟排在 XB-01 之后”。本次读取的 q4-m0 远端提交尚未包含它们。[L01]

该冒烟只探索、不作正式判定；台账要求冒烟之后再冻结 M2b 合同。当前 512 MiB 是容量规划参照和 M2a 已有门，不能把它连同 M2a 全套条件自动视为已经冻结的 M2b 合同。

因此：

- 后续执行者先检查这两个本地候选是否已经被构建、提交或替代。
- 不因远端暂时没有代码而重新实现一份。
- 不因台账写“已实现”而将其写成 GPU PASS。
- 本文涉及 arena/draft Q8 的建议是对现有候选的验收补充，不是新开一条容量工程线。

### 1.3 与既有独立方案的关系

之前的 Qwen4 接入、Loop 基础、ISA、Perence/LoopedWSP、Dynamo/decodrs/Quasar/Infernix 方案继续作为研究输入。当前正式执行依据是 v3.0.240 的 **docs/07_tasks.md**；此前方案中的 v3.0.168、188、210、228、230 等状态均不能覆盖这个截点。[L01][L06]

本文只增加 Seppia 对照得到的实现细节和验证要求。下文 SEP 编号是文档索引，不是正式任务 ID，不建立第二本台账。

### 1.4 收尾时的上游增量检查

定稿前再次检查分支：自有 q4-m0 与正式台账 4090-report 的 HEAD 均仍为上表版本；Seppia main 新增了直接继承 9bb1fcd 的 **67e3b82**（PR #57）。已读取该提交的 8 个文件差异：主要修复 SM90+ 的 MoE-up PDL 依赖读取顺序，以及 SM120/121 家族的编译/能力判断。[S30]

该提交没有修改本文重点引用的 Qwen4 PLE、GDN prefill、QSA indexer、HTTP 或 benchmark 文件。本文核心源码引用继续固定到已完整审计的 9bb1fcd，并单列这次增量，避免将不同 HEAD 混为一个实验身份。增量静态检查没有给出改变当前 SM89 研究顺序的理由；它也不构成新 HEAD 的编译或运行验证。未来复现应选择明确提交、重新记录 binary SHA，不自动追 main。

---

## 2. 当前项目到底完成到哪一步

### 2.1 状态核对

| 能力/里程碑 | 截点状态 | 本文处理 |
|---|---|---|
| Qwen4 原生接入及参考 | 已有主线与验收记录 | 继承 |
| ExecutionPlan 按 visit 执行 | LQ-F01 PASS | 不重建 |
| 设备 StateTxn | Q4-12 / LQ-F02 PASS | 不重建 |
| NextAttnInput 与 DFlash2 | Q4-11/13 已完成相关验收 | 不重新定义特征语义 |
| Native MTP | Q4-13M 已有验证 | 保持可选，不据外部最高值改默认 |
| 共享矩阵多行、state-only commit | PW04/PW05 PASS | 不再作为“尚未做”的主优化 |
| GPU greedy、专家归组/排序、P1 prefill、HC tiling | Q4-14a–e 已完成相应验收 | 仅做新的热点细化 |
| HTTP 薄适配 | Q4-15 PASS | 沿用现接口和客户端基线 |
| 普通 Qwen4 204,800 输入 | **M2a PASS** | 作为容量与质量起点 |
| 带 DFlash2 的 204,800 | **M2b 准备，未 PASS** | 先走现有容量候选 |
| XB-01 第 1+2 轮 | 速度/E1 有效；Inkling needle 无效待补测 | 保留有效子结果，禁止合并宣称总体验收完成 |
| Q4-18 同会话增量复用 | NOT_RUN | 按原 M5 推进 |
| Q4-16 总验收/收敛 | NOT_RUN | 按原 M6 推进 |
| LQ-R03 起的 Loop 探索 | 普通 Qwen4 之后 | 不提前 |

这些状态以正式台账为准，本文没有修改。[L01]

### 2.2 M2a 的真实结果及其限定条件

当前 200K plain 配置 k 是：

- ASTRAL_P1_PREFILL=all；
- ASTRAL_Q4_DENSE=q8；
- ASTRAL_Q4_KV=fp8；
- 无草稿；
- 实际输入 **204,800 tokens**；
- capacity **206,848**，包含 2,048 的输出/执行余量。

结果：

| 指标 | M2a 归档结果 |
|---|---:|
| 输入提交 | 204,800，零截断 |
| Prefill | 127.3 s |
| Decode | 8.78 ms/token |
| 结束时设备余量 | 918 MiB |
| Needle / 两跳检索 | k：28/28；其中 200K single 5/5、vt 2/2 |
| Dense Q8 的 E1 合并 NLL 比值 | 0.99968，95% 区间 0.99898–1.00037 |
| FP8 KV 的 E1 合并 NLL 比值 | 1.00032，95% 区间 0.99967–1.00098 |
| 131,072 上选块 recall | 第一 QSA 层全同；最低层均值 0.866 |

这是既有门内的 PASS；不等于 200K 已有完整高精度 reference。台账明确：最高档高精度参考装不下，200,704 档 NLL 仅报告，不能把 spec/plain 自洽替代量化质量证据。[L01][L03]

### 2.3 XB-01 给出的首要差距

下表是**同 token 数、同一 HTTP 客户端、每 case 3 轮中位数**。Prefill 这里用客户端 TTFT 表示，包含首次输出前开销；与上表 CLI/引擎 prefill 不是完全相同的计时边界。[L02][L04][L07]

| 实际输入 | Inkling TTFT | Qwen4 TTFT | Inkling plain | Qwen4 plain | Inkling spec | Qwen4 spec |
|---:|---:|---:|---:|---:|---:|---:|
| 8,192 | 0.99 s | 4.19 s | 6.89 ms/tok | 7.40 ms/tok | 4.60 ms/tok | **9.92 ms/tok** |
| 32,768 | 4.30 s | 16.92 s | 7.75 ms/tok | 7.52 ms/tok | 4.04 ms/tok | 6.49 ms/tok |
| 65,536 | 9.45 s | 35.40 s | 8.90 ms/tok | 7.66 ms/tok | 3.46 ms/tok | 4.33 ms/tok |
| 131,072 | 19.81 s | 76.82 s | 9.85 ms/tok | 8.04 ms/tok | 7.47 ms/tok | 5.23 ms/tok |
| 204,800 | **34.45 s** | **128.80 s** | 11.72 ms/tok | **8.35 ms/tok** | 5.57 ms/tok | 尚未测，等 M2b |

可得出三个直接结论：

1. **Prefill 是当前最大的已测差距。** 200K 的 TTFT 相差约 94.35 s，约 3.74 倍；这些是同机已有对照。
2. **长上下文 plain decode 已有优势。** 200K 的 11.72/8.35 ≈ 1.40 倍，不能笼统说 Qwen4 全面慢于 Inkling。
3. **Qwen4 投机有明确的负收益样本。** 8K 的 9.92 ms/token 慢于 7.40 ms/token，表明“默认一直投机”需要收益判断，而不是继续只提高峰值接受率。

同文本矩阵另有必要：Inkling 的 204,800-token 文本在 Qwen4 中为 **195,326 tokens**，Qwen4 TTFT 121.64 s。性能和质量跨模型不能仅用各自 tok/s 排名。[L02]

### 2.4 质量比较中不能忽略的错误修正

Inkling needle 首版的“低分”无效：28 例中 **27 例被 max_tokens=64 截断**，只有 1 例正常结束。正式台账已经冻结用 **1,024 tokens** 重跑，排在 M2b 冒烟之后。不得将原 3/28 一类正文命中统计用于宣布 Qwen4 长上下文能力压倒 Inkling。[L01][L02][L08]

E1 的 283 个共同窗口结果有效：自然语言差值区间包含 0；代码上 Qwen4 的 bpb 略高，Java 约 +0.0040，Python 约 +0.0045。这是这批窗口的似然结果，不等价于完整代码任务正确率。[L02]

### 2.5 当前顺序应保持

**M2b 既有候选冒烟与容量闭合 → XB-01 补齐有效质量与 200K spec → M4 各阶段性能优化 → Q4-18 同会话复用 → Q4-16 收敛交接 → LQ-R03 等 Loop 工作。**

实际执行队列、前置和状态仍由原台账维护。本文可以在独立控制机准备源码分析、CPU 夹具和候选设计；同一台 4090 主机上的构建、解包、CPU 压测也不能与计时窗口重叠。[L01][L09]

---

## 3. 重新核验 Seppia 后需要修正的判断

### 3.1 这些实现是真实的

固定源码能够确认：

- 针对 Qwen4 的 PLE 主机表访问、staging 与事件协调；
- QSA 按 M 分派的评分内核、fused top-k、稀疏 prefill；
- GDN 分块 WY prefill；
- 普通 CUDA Graph 捕获与回放；
- GPU 管理的专家槽位、host 权重 miss 填充；
- VMM 虚拟地址与物理映射分离；
- drafter 的 propose、advance、finish_round 和 checkpoint 边界。

这些足以支持逐模块研究；不需要依赖 README 的最高速度来证明“有值得读的代码”。[S03][S04][S05][S06][S07][S08][S09]

### 3.2 上一轮回答的纠偏表

| 上一轮可能形成的印象 | 本次准确结论 | 对本项目的影响 |
|---|---|---|
| 807.9 tok/s 是 32K 实际输入下表现 | 32,768 是配置窗口；该速度来自短 code 提示 | 不设为长输入验收门 |
| 16,090 / 549.7 有完整公开 raw run | README 有作者报告；本次所读 metrics 未找到相应 direct-run 原始记录 | 列为待复现，不认定造假，也不当独立证据 |
| tok/verify 就是平均接受草稿数 | 内置 bench 计算为 (accepted + rounds) / rounds，包含每轮一个保底/补偿 token | 分别记录 accepted、proposed、emitted、consumed |
| 1M 容量代表 1M 高质量 | 只有有限 needle 报告，不能推广到长推理/工具循环 | 不增加 1M 目标 |
| VMM 全程不重捕获、不同步 | 专家缓存 active 路径切换清 Graph；unmap 有设备同步 | Graph 失效与映射开销单列 |
| Qwen4 全 GPU commit、每轮一次同步 | 当前路径下载 draft tokens 和接受结果，advance 的 device tokens 为 nullptr | 只借接口，自己量化 host 往返 |
| 有 rollback 即逐位准确 | GDN live state 为 FP32，recurrent snapshot 为 FP16 | 不复制其快照精度来冒充 C0 |
| PLE 为 0 显存、0 成本 | 大表不驻 GPU；staging、状态、workspace、CPU gather 仍有成本 | 继续完整容量/延迟记账 |
| 专家缓存命中率等于时延命中率 | 计数按 unique expert；miss 为 GPU 读取 host 映射权重等路径 | 需要字节、PCIe、GPU 占用数据 |
| 单流吞吐代表通用服务领先 | 设计为 single active stream + bounded FIFO | 与当前单会话目标匹配，不推广到连续批处理 |

来源：[S01][S02][S03][S09][S10][S11][S12][S13][S14]。

### 3.3 更可追溯的 Seppia 性能锚点

以下来自作者 metrics 的 RTX 4090 HTTP 批次。**不是本次复测，也不是与自有引擎同资产测试。**

| 模式 | 权重 / KV / max ctx | 短任务集合 decode | code decode | 实际 242,523 输入 prefill | 深度 decode |
|---|---|---:|---:|---:|---:|
| Plain | UD-IQ4_XS / INT8 / 262,144 | 244.7 tok/s | 245.0 tok/s | 16,615.7 tok/s | 213.9 tok/s |
| MTP | 同上 | 412.8 | 650.9 | 16,564.6 | 229.4 |
| DFlash2 | 同上 | 548.5 | 903.4 | 16,451.2 | 408.0 |

必须随表保留的限定：

- 该 4090 日志的 power cap 为 **400 W**；不能把 3090 的 300 W 条件套过来。
- 长样本每点 **runs=1**；std=0 不构成稳定性证明。
- 表中 HTTP prefill 由 prompt_tokens / TTFT 得到，包含接口与首个输出前开销，不等于内部 GPU prefill_s。
- 长输入数据取自一个素材，不是完整 LongBench-v2 的准确率评测。
- 多数投机长点显示未在 256 tokens 内完成答案、correct=null；只能说明该预算内未记录可评分的最终答案，不能据此判长文质量 PASS 或模型质量 FAIL。
- 若评测合同将预算内完成率作为指标，这类未完成仍应保留在分母中；这里不将 correct=null 自动剔除，也不把它等同已经作答但答案错误。
- 深度 decode 来自后续“解释答案”的一轮，不能无条件和“冷 prefill 后直接续写”的数据合并。
- 短集合为串行请求汇总，非并发总吞吐；code 样本可输出 384 tokens，不是全部固定 256。
- 基准的每次运行缺少完整构建和权重 hash，审计 HEAD 不能代替历史 binary identity。[S02][S10]

**因此，本文不计算“Seppia 比当前引擎快 10 倍”的纯引擎结论。** 外部数字提示值得调查的空间，改造收益只能由自有基线配对实验确定。

### 3.4 质量检查器的默认语义

Seppia 默认质量检查允许 near-tie，tie-margin=0.25；严格逐 token 模式需要显式设置。verify-path 使用 candidate 相同 dense/KV 配置的 width-1 参考。SealKV 的 4K KL 样本仅两个约 3.5K 提示加 16 步生成。[S12][S13][S14]

后续记录必须分开：

- 调度/状态是否保持同 target 数值行为；
- KV/权重表示相对更高精度参考的误差；
- 长输入真实任务是否完成并正确；
- sampled speculation 的分布保证；
- 同 seed 逐 token 可复现。

这些不是同一个 PASS。当前项目只在既定 greedy 范围内推进本轮投机优化，不将随机投机额外接入当前计划。

---

## 4. 能力对照：已有基础与真正缺口

| 子系统 | 自有固定源码/台账 | Seppia 可借鉴机制 | 本文决定 |
|---|---|---|---|
| PLE 表驻留 | 已按行读 host FP8 表，embedding 也在 host | mmap、有效行 gather、双缓冲、事件 | 优化现 upload，不重建 offload |
| Host 输入准备 | 每 launch 分配 tmax 级 Vec，全 buffer 同步 H2D | 持久 staging、有限预取 | 首批小改候选 |
| Dense Q8 | 已实现，M2a 通过 | shape/阶段分派与算法缓存思想 | 继承，不能重复报“新量化收益” |
| MoE | 专家全驻、verify grouped、prefill sorted、TC 已有 | batch 工作列表、shape 分派 | 先 tmax 与复用统计，后局部 kernel |
| QSA KV | FP8 K/V 与 f32 scales 已实现 | 多格式访问与 tiled attention | 先固定当前格式优化访问 |
| QSA indexer | raw ring、32 MiB score cap、F32 block keys；SIMT score/radix | 按 M 分派 TC score、分区 top-k | score、选择、attention 三项拆开 |
| GDN prefill | SM89 被共享内存限制挡住 chunk/two-pass，走 recurrent | chunk32 / value tile32，shared ≤48 KiB | 具体优先研究对象，仍由 profile 排序 |
| Spec 状态 | StateTxn、设备快照、state-only commit 已有 | finish_round 边界、计数回执 | 增强执行，不另造事务 |
| Spec 选择 | Qwen4 greedy 固定 spec，已有负收益样本 | 外部快路径 telemetry；内部 Inkling T55 更直接 | 用 Qwen4 数据重新拟合成本 |
| CUDA Graph | GraphExec 和 Inkling Graph 已有；Qwen4 eager | Qwen4 fixed-width graph | 复用仓库已有 API |
| 显存基础 | BudgetArbiter/GpuArena/VirtualRange 已有 | reserve/map 分离、生命周期 alias | 接已有分配，先 M2b arena |
| 弹性 KV/专家 | Qwen4 尚未接线；VirtualRange 主要 grow | 固定 VA、物理页和专家槽位让渡 | 当前全驻路线不启用 |
| 同会话复用 | Qwen4 request 开始 reset；Q4-18 待做 | extend/checkpoint 完整状态边界 | 仍挂 Q4-18 |
| 循环基础 | weight_layer / visit / state_slot 已分开 | 可借鉴状态借用、失效与提交边界 | 不从 GDN 时序递归推导深度 Loop 已验证 |
| 性能工程 | NISA、KernelContract 首批、回执已有 | fallback 原因、热路径扫描 | 增量扩展现工具 |

来源：[E01]–[E13][S03]–[S11]。

### 4.1 三个“看上去已经有、实际上还没接上”的区别

1. **有 GraphExec ≠ Qwen4 已在 replay。** Qwen4 Session 字段和 launch 路径尚未使用它。
2. **MemoryPlan 的 P2Fp8 ≠ indexer 已 FP8。** 实际 block keys 仍是 DeviceBuffer<f32>；FP8 indexer 会改变选块，当前 M2b 仅作后备。
3. **有 GpuArena ≠物理显存已支持弹性归还。** free-list 释放、VA 保留、物理 unmap 是不同操作；当前通用 VirtualRange 的 unmap 主要发生在 Drop。[E01][E02][E03][E08][E09]

### 4.2 不应新增的重复工作

- 不重新实现 NextAttnInput、基础 draft ring、设备 StateTxn、state-only commit。
- 不把 PW04、Q4-14b/c/d/e 已通过的改造再次写成新收益。
- 不因 Seppia 用 C++20 就迁移 Rust 主机层。
- 不建立第二套任务状态机、调度器、显存 manager 或 benchmark 口径。
- 不把已有正确性门改成 Seppia 更宽松的 tie-margin 门。

---

## 5. 外部对照如何做才有解释力

### 5.1 分三个层次，分别回答问题

| 对照层次 | 固定什么 | 回答什么 | 当前能否直接做 |
|---|---|---|---|
| 自有实现 A/B | 相同模型资产、输入、target 数值档、同硬件 | 某项改造的净收益 | 能，沿用现台账窗口 |
| 跨引擎系统对照 | 同文本/任务、单卡、输出规则、资源限制 | 用户体验和可用配置差距 | 需 HTTP 适配与权重差异披露 |
| 同资产纯引擎对照 | 每个量化 tensor/scale、tokenizer、template、KV 数值语义一致 | 执行引擎差距 | 当前兼容门未通过，不能先给倍率 |

Seppia 有 HF/Safetensors 分支，但静态阅读未看到所需的 **ModelOpt per-expert NVFP4 importer**：其 NVFP4 特判是 GGML storage；普通 U8 不能自动解释为用户当前的 NVFP4 张量与 scales。不能因为“支持 Safetensors”就认为 RadixArk 资产可直接加载。[S15]

如果未来要同资产对照，先做 importer/保位转换合同：张量名称、布局、nibble 顺序、block scale、weight_scale_2、input_scale、PLE dtype/hash、tokenizer 和选定层输出都逐项核对。此事是独立后续研究，不作为自有 M4 的前置。

### 5.2 HTTP 接口差异是实质问题

| 能力 | 当前 XB-01 / 自有服务 | Seppia 固定提交 | 适配要求 |
|---|---|---|---|
| 请求路径 | /v1/completions | 仅 POST /v1/chat/completions | 不可只换 URL |
| 输入 | prompt 整数 token IDs | messages，经模板渲染 | 固定文本并核对实际 prompt IDs/数量 |
| request speculative | bool 控制 | 没有解析该字段 | 用不同 --drafter 实例；读回实际 kind |
| ignore_eos | 性能矩阵使用 true | 未解析，stop_set/stop_list 仍生效 | 不得伪称定长 256 已对齐 |
| 流式/usage | 已使用 | stream/include_usage 支持 | 同时读取 reasoning 和正文 |
| 复用信息 | 自有回执/当前 request reset | /v1/stats 提供 last_request/reused_tokens | 串行校验对应请求及 reuse=0 |
| 运行精度/草稿 | 回执、启动参数 | CLI / stats / telemetry | 不能只看请求中的意图参数 |

来源：[L07][S16][S17][S18]。

**最小适配方案：**

- 保留原 XB-01 为历史基线；另写一个候选适配器，不改历史报告分母。
- 客户端共用计时器与报告 schema，针对接口差异分别构造请求。
- 跨引擎先做“相同文本、自然终止”任务，报告实际生成总 tokens、正文 bytes、完成状态和端到端时间。
- 若需要定长 decode，必须使用双方都能严格执行且可审计的路径；当前 Seppia HTTP 无 ignore_eos 支持，该子矩阵先记 BLOCKED。不得把返回不足 256 的请求仍按 255 分母计时。
- 精确 token 控制可做同 tokenizer 的离线构造与 validate 输出核对；不能在不接受 token IDs 的接口上声称已经原样提交 token ID 数组。
- 每个请求检查实际 draft kind、prompt_tokens、reused_tokens、输出长度和结束原因；未识别参数的“静默忽略”必须使该 case 失效。
- 先用 8K、32K、128K 和实际 204,800 的校准输入，容量由各自配置记录；不把 Seppia 的“224K”标签当成本项目 200K。

### 5.3 冷启动必须拆开

至少区别：

1. **进程冷启动**：模型载入、格式转换、页预热、Graph 构建。
2. **无前缀复用的 warm-engine prefill**：引擎已启动，reused_tokens=0。
3. **同会话增量 prefill**：完整已提交状态命中，输入只增加后缀。
4. **host 页缓存较冷/较热**：只观察自然状态和 fault 指标，不主动 drop page cache。

Seppia README 的“冷 prefill”主要是无前缀复用，不自动意味着 OS 文件页缓存冷。自有 PLE 使用 pread，也不代表每次都从 SSD 实读。[E04][S04][S10]

### 5.4 不把 SSE chunk 当 token

现有 XB-01 的 ms/token 口径是首个文本 SSE 事件到最后一个文本 SSE 事件的时差，除以 completion_tokens−1；其倒数可换算 tok/s。历史结果保留这个统计定义，但它不等于严格逐 token 解码延迟：首个事件可能已经包含多个投机 token，同客户端不能自动消除这种差异。跨引擎的 reasoning 字段和缓冲策略也不同，后续需要同时报告：

- 用户可见 TTFT；
- 客户端总完成时间；
- 输出总 tokens、正文 bytes；
- 引擎 decode_s / emitted_tokens；
- 每轮 emitted/consumed tokens；
- SSE event 到达间隔，只称 event gap，不称单 token ITL。

不能用 speculative proposals 或最后未交付的候选充当生成 token。若没有逐 token 时间戳，就不输出伪精确的 token P99。[L07][S10]



## 6. 容量与运行身份：接好已有账本

### 6.1 M2b 的当前算术不能省略

按截点已有实测：

- 不带草稿结束时余量约 **918 MiB**；
- DFlash2 占约 **822 MiB**；
- 简单相减仅剩 **96 MiB**；
- 距现行 **512 MiB** 余量门还差约 **416 MiB**，台账取整描述约 420 MiB。

现有候选预计：草稿 Q8 节约约 358 MiB，arena 节约约 252 MiB，组合余量约 **96+358+252=706 MiB**。后两项是预测，特别是 252 MiB 能否全部归因于逐张量分配取整，必须实测。[L01][L10]

当前路线保留：

1. 草稿 Q8：只改 proposer；greedy 验证仍以同一个 target 为准，需重测接受率及总耗时。
2. 权重 arena：只改布局/所有权，不改值；对照 ka 与 k 必须保持 token 和轮数。
3. 不够时才考虑 FP8 block keys，另过选块与数值门。
4. HC 量化、KV4、专家 offload 不作为填补预算的即时替代。

通过容量门还不够：新增 Graph、GDN workspace、增大 tmax 后必须重新实测峰值，不能把 M2b 的余量全部花光后继续沿用旧 PASS。

### 6.2 四套内存量度要能对上

| 量度 | 含义 | 常见误用 |
|---|---|---|
| 逻辑 tensor bytes | dtype × shape + scales + 元数据 | 漏 FP8 scales、对齐、临时区 |
| allocator allocated bytes | 对象、arena、映射粒度的真实分配 | 当成整个进程显存 |
| mapped physical bytes | VMM 实际映射页 | 把 reserved VA 当占用；把 free-list release 当 unmap |
| 进程/设备实测峰值与余量 | 驱动上下文、模块、工作区等的总结果 | 只用结束时 used 推断所有瞬时峰值 |

峰值方案采用：

**M_peak = weights + live_state(capacity, visits) + draft + persistent workspace + transaction records + graph/runtime + max(同时存活临时区) + allocation overhead。**

其中 live_state 不含随后单列的 draft 状态、transaction snapshot/record；每个分配有唯一归属，避免重复计账。

只允许对已经证明不同时存活的 scratch 取 max。处于不同 stream、未完成 event、捕获为固定地址的 buffer，不能仅因函数调用先后而 alias。

### 6.3 当前账本的两处具体修正目标

- 源码旧规划常量为 **24,564 MiB**，台账 cuMemGetInfo total 为 **24,109.7 MiB**，相差约 **454.3 MiB**。前者不能直接签发当前运行的 fits。
- MemoryPlan 默认保留 **1,024 MiB**，当前 M2a 合同门为 **512 MiB**。应显式记录 plan reserve、contract margin、observed free，不能默默改常量把两者混同。[E02][L01]

建议扩展现有 F03 回执，而非新增 manager：

| 字段组 | 应包含内容 |
|---|---|
| actual identity | binary SHA、source SHA、本地补丁标记、sm_89 构建目标 |
| target numerics | 专家格式、dense keep groups、activation/accumulation、KV 与 scale |
| independent indexer | raw-key dtype、block-key dtype、compress、budget、tie policy |
| draft | checkpoint、矩阵格式、ring 长度、taps、block width |
| execution | plan fingerprint、tmax/lmax、commit mode、实际 kernel |
| device capacity | observed total/free、context、allocated、mapped、reserved、margin |
| workspace | prefill/verify/commit/Graph 持久与临时区的生命周期 |

**P1 不能作唯一身份。** memory::Profile::P1 指 Q8D 规划，ASTRAL_P1_PREFILL 指 tensor-core 执行选择，两者必须分别展开。[E01][E02]

### 6.4 先做的小容量整理

当前 SM89 GDN 分派不会选中 two-pass，但 Session 仍分配对应 scratch。可按实际 KernelNeeds 条件分配。以 tmax=128、value_heads=32 推导，该区约 **5.016 MiB**，是整理项，远不足以替代 M2b 的数百 MiB 杠杆。[E01][E05]

同理，prefill 中间块不需要最终 logits 时，可在保持 draft taps 和状态更新的条件下避免 final mixer/LM head。现行台账已列该方向，推算仅约 1–2 s；在 128.8 s TTFT 下大约 0.8%–1.6%，不应独占一轮昂贵性能实验。[L01][E01]

---

## 7. Prefill 核心：GDN、QSA、MoE 与稠密计算

### 7.1 先做阶段归因，不能从旧 P0 占比推出当前 M4 排名

新 trace 必须对应当前配置 k，随后再对应 M2b 实际通过的配置。至少取 8K、32K、128K、204,800；trace 与正式计时分开。

每段记录：

- host 输入准备、page faults、H2D/D2H；
- dense projection / LM head；
- MoE 路由、排序、GEMM 与 gather/scatter；
- QSA append、index score、top-k、稀疏 attention、merge；
- GDN projection、conv、recurrent/chunk；
- HC/PLE 与 elementwise；
- 主机 launch/sync 间隙；
- draft/verify/commit 及状态搬运；
- 真实选中的 symbol、shape、次数、fallback reason。

旧 P0 的 BF16 GEMV 占比不能直接用来排序 Q8+P1+200K。无论某个内核多精彩，先用 Amdahl 上界筛选：

**延迟下降比例上界 = f × (1−1/s)**，其中 f 为当前相关阶段在端到端时间中的份额，s 为候选阶段加速倍数。

例如 f=10%、s=3，对应总延迟最多下降约 6.7%；f=1% 的优化即使免费，也最多省 1%。这是推导，不是测量。

### 7.2 GDN：为 SM89 建立真正可选中的 chunk 路径

#### 现状与外部启发

自有 qwen.rs 的共享内存要求由常量可直接算出：

| 当前 kernel | Shared memory |
|---|---:|
| chunk | 198.5 KiB |
| two-pass prep | 100 KiB |
| two-pass scan | 140.5 KiB |

SM89 每 block 最大约 99 KiB，当前全部 token count 都走 recurrent。不能通过打开 ASTRAL_GDN_TWOPASS 解决资源超限。[E05][N01]

Seppia 用 **head_dim=128、chunk=32、value_tile=32、128 threads**，主要 shared 结构均断言 ≤48 KiB。tokens≥128 且 workspace 足够时，分成 prep_wy 与 scan_wy；否则有 chunk32 路径。这是直接可研究的资源分解方式。[S07]

#### 最小实现范围

- 只新增一个 SM89 prefill 候选，保留当前 recurrent 作为数值参照和 fallback。
- 保留主 recurrent state 为 F32。
- 先固定 chunk 与 value tile，写清每个 CTA 持有的 state 行、跨 chunk 的 scan 顺序、workspace 布局和边界。
- 前期不同时改 decode、verify、state-only commit；避免质量问题无法归因。
- 在现有 KernelRegistry / QwenOps / Session 接线，不引入另一套模型执行器。
- 在 dispatch 中检查实际 shared-memory 能力、shape、workspace、对齐和剩余容量；不能只按“4090”字符串选择。

#### 数值分类

Seppia 使用高/低 FP16 分解和三次 MMA；其注释说可获得约 22 位尾数精度。这**不等于自有 F32 recurrence 逐位等价**。分块重排也会改变累加顺序。

两类实验分开：

- **保守路径：** 先研究缩 tile/拆工作区而尽可能保留当前数值行为；只有实际满足逐位门才算 C0。
- **数值变更路径：** 分块 WY、TF32、split-FP16 MMA 等作为独立 C1，使用冻结的 logits/state/NLL/任务门；不能把“看起来差不多”改称无损。

#### 必须验证的边界

- 空/零初始 state 与非零历史 state；
- 31/32/33、63/64/65、127/128/129 等长度；
- 非整块尾部；
- conv tail、衰减和写入强度；
- 分 chunk 与一次处理的终态差异；
- prefill 后的下一 token continuation；
- 128K/200K 长历史下 state 范数和误差增长；
- prefix resume 和取消后 reset；
- 所有派生误差测试使用同一个固定 token 序列，避免生成分叉污染数值归因。

**晋级条件：** 实际 kernel 被命中，质量门通过，TTFT/端到端收益超过现行冻结门；如果 GDN 在当前总成本中太小，就先搁置，不因已有代码投入继续扩大。

### 7.3 QSA：评分、选块、稀疏计算分别优化

当前已有 SIMT score、radix top-k 和 split sparse attention，并非 CPU 注意力；已有的 Dense/MoE Tensor Core 不覆盖这些路径。[E06][E07]

#### 实验 A：同分数、同选择结果的 top-k 优化

- 固定 block scores，优化分层/分区选择与内存访问。
- 同分值按低 block ID 优先；输出 kept 的顺序与现有参照一致。
- 覆盖全相等、近并列、全部块少于 K、跨 compress 边界、最后未完成块。
- 不减少 budget、不跳过有效历史、不引入近似 top-k。
- keep 列表逐项比较；只比较 overlap 不足以证明 C0。
- 统计 score 生成、select、metadata 写回合计时间，不只给 top-k 内核倍率。

自有实现已经是 radix select，不能把“使用 radix”本身当新贡献。Seppia 的价值在分区组织、融合与对小 M/大 M 的不同调度。[E06][S06]

#### 实验 B：index score 分派

Seppia 当前 M≥64 使用大块 Tensor Core score，7≤M<64 使用较小 TC 块，M<7 仍为 SIMT。因此：

- M=1 plain decode 与 M=8 verify 不应使用同一性能假设；
- 先在当前 F32 block-key 语义下研究向量化/tiling；
- TC 路径若改变点积精度则独立 C1；
- FP8 block keys 再单列，不能把“评分算得更快”和“输入被量化”合成一项；
- 长度增加时，indexer 仍需要面对更多历史块。QSA attention 固定 2,048 预算，不等于总 decode 成本与历史长度完全无关。

对每层报告 kept recall/Jaccard、边界 ties、NLL/任务变化。选块集合改变有时只是近并列放大，但不得仅凭这一解释豁免质量门。[L01][S06]

#### 实验 C：固定 kept 的 tiled / Tensor Core sparse attention

- 保持 K/V 当前 FP8+scales，或在同格式 F16 子臂上做隔离；两者不混表。
- 保持因果 mask、当前块处理、绝对位置与 scale 规则。
- 对相邻 query 的不同 selected sets，明确 work-item 构造和 gather 成本。
- 统计块重合率，再决定多 query 共用一次 K/V 是否有价值。
- 不通过把各 query 的集合替换为共同近似集合来偷偷改变模型。
- 保持 merge 的数值策略；改变 softmax/累加精度就进入 C1。

正式评估同时报告 kernel time、metadata/gather、scratch 峰值与完整 prefill。200K 下工作区占用必须服从 M2b 之后的真实余量。[E06][S05][S06]

### 7.4 MoE 与 tmax：已有排序和 TC 基础上的下一步

现有 Q4-14b/c/d 已覆盖 verify 归组、prefill 专家排序、P1 Tensor Core。候选从 **tmax=128→256→512→1024→2048** 的受预算扫描开始，按实测结果截断，不一次构建所有组合。[L01][E01][E16]

每个 tmax 记录：

- token×top-k 槽位总数与 unique experts；
- 每专家行数分布，特别是小 M 长尾；
- NVFP4 权重读取估计、GEMM 利用率、gather/scatter；
- dense/QSA/GDN 同时受影响的耗时；
- workspace、host staging、取消检查间隔；
- prefix 数值路径的变化。

更大 tmax 可能提高专家权重复用，但也可能挤占 KV/draft 余量、增加尾延迟和数值差异。只在 32K 快而 200K OOM 的配置不能成为 200K 默认。

如研究 W8A16、F16 MMA 或转换融合，应保留 HC/router/衰减相关敏感权重的当前 keep 策略，并给每种 shape 记录实际分派。4090 上 NVFP4 是权重表示问题，不能因为存储为 FP4 就假定使用了 Blackwell 的原生 FP4 Tensor Core。

---

## 8. 主机输入与 PLE：从一个小改动开始

### 8.1 当前浪费可从源码直接定位

Session::upload 每次创建：

- tmax×hidden 的 embedding buffer；
- tmax×PLE embedding dimension 的 PLE buffer；
- 若干临时行、hash IDs 与 tensor 名称；

只填实际 tokens 行，却通过要求等长的 copy_from_slice 上传整个设备 buffer。底层读取为 read_exact_at，复制为同步 H2D，并包含 legacy stream 完成等待。[E01][E04][E14]

以 hidden=2048、PLE dimension=2048、tmax=128 推导，单 token 的有效输入约 6 KiB，却准备/传输约 768 KiB，长度比 128。**这是字节推导，绝不代表端到端能快 128 倍。**

### 8.2 第一阶段：保持同步语义

最小补丁：

1. 将 host staging 变为 Session 或专属输入对象持有的可复用缓冲。
2. 为 DeviceBuffer 增加经过边界检查的有效前缀复制，或使用已有安全 view/range API。
3. 只上传实际 tokens 所需行，位置独立。
4. 预先解析 PLE shard 元数据，减少每行重复字符串/查表工作。
5. 保持现有等待关系和 PLE history 提交时机。
6. 为无效区填 sentinel 的测试确认所有内核只读有效行。

首轮只验证分配次数与 H2D bytes 的减少，以及同输入 C0 行为。没有显著端到端收益时，如实记录整理价值，不夸称独立性能突破。持久 staging 有助于减少热路径分配，但不是纯 GPU forward 图化的强制前置：现有同步 upload 可以先留在 capture 外，无须等待异步双缓冲。

### 8.3 第二阶段：有界 pinned 双缓冲与异步重叠

只有第一阶段稳定、profile 显示 host 路径值得做，才加入：

- 小规模固定 pinned staging；
- ready/consumed events；
- copy stream 与 compute stream 的所有权交接；
- prefill 下一 chunk 的已知行预取；
- verify 已知候选的行 gather；
- pin 失败时显式 fallback。

不能 pin 整张 PLE 表来追求“无缺页”；64 GB 主存还要容纳权重映射、页缓存、模型/输入、构建和系统。先记录 RAM RSS、锁页量与峰值。

状态规则：

- 预取可以计算候选行，不能提前永久推进 committed n-gram history。
- rejected suffix 的预取结果必须丢弃或带 epoch 失效。
- 复用 host slot 前必须确认 DMA 已完成。
- 复用 GPU slot 前必须确认所有消费者已完成。
- 取消/错误路径要 drain 或确保析构不早于事件完成。
- 单 token decode 无法预知下一个 target token，只有数据已知的部分才谈重叠。

Seppia 的 decode 在进入 Graph 前仍等待 PLE ready；其 0.005 ms GPU 指标不能代表完整 CPU hash/gather/页缺失成本已隐藏。[S04][S05]

---

## 9. CUDA Graph：把已有能力接到 Qwen4

### 9.1 最小结构改造

复用现有 GraphExec 和 Inkling 的经验，将当前 Qwen4 launch 拆为职责明确的三个阶段。以下是设计示意，不是已存在的新 API：

```mermaid
flowchart TD
  A["请求与 StateTxn 边界"] --> B["准备已知 token / PLE / position"]
  B --> C["固定地址 staging 与就绪事件"]
  C --> D{"合法 Graph key 命中？"}
  D -->|是| E["回放纯 GPU forward"]
  D -->|否| F["预热后捕获或 eager 回退"]
  E --> G["接受与状态提交"]
  F --> G
  G --> H["输出回执与更新边界"]
  H --> A
```

capture 内不做 host 文件读、Vec/设备分配、host 同步、首次 kernel attribute 设置、运行时策略探测。地址、shape 和 launch 参数必须从预分配对象读取。

### 9.2 接线顺序

1. **Plain M=1**：无 trace/dump/teacher，先固定 target 与数值档。
2. **固定行数 verify**：区分是否记录快照、是否有 taps、QSA dense/sparse 状态。
3. **Draft 与 state-only commit**：只有收益足够才进一步合并。
4. **Prefill 固定 chunk 图**：单独衡量，不由 decode 成功推定 prefill 必然受益。

Seppia Qwen4 的实际 Graph 是普通 capture/replay，key 包含 m、snapshots、sparse_qsa。它不要求先实现 CUDA conditional SWITCH。自有图缓存应覆盖自身更完整的状态身份，而不是照抄较小 key。[E10][E13][S05][S22]

### 9.3 图缓存 key 与失效

最少包括或由 owner 固定保证：

- binary/kernel set version；
- weight storage/address epoch；
- ExecutionPlan fingerprint；
- target 数值格式与算术策略；
- M、tmax/lmax、状态布局；
- dense/sparse QSA 路径；
- draft/tap 集合与 commit mode；
- workspace 地址、容量和 buffer epoch。

动态 position 应通过 device metadata 等正确机制更新，不能捕获成第一次请求的位置。环境变量解析和算法选择在初始化完成。

失效事件：

- weights/arena 重建；
- workspace 大小或 layout 改变；
- 模型/loop plan/精度档改变；
- 专家缓存执行路径改变；
- 异常导致 session poison；
- stream/context 或关键地址重建。

**VA 不变不是唯一条件。** Seppia 的专家缓存 active 状态切换仍清 Graph；其 unmap 有同步，不能把 VMM 自动等同“无需失效”。[S09][S25]

### 9.4 必要验证

- graph/eager 的 logits、token、状态边界一致；
- warm capture 后真实 replay 次数大于零；
- reset 后新 prompt 不读旧 position/历史；
- 覆盖预算附近从全历史可保留到 top-k 选择的边界；若候选引入独立 dense/sparse kernel dispatch，再验证其切换；
- M=1/2/4/8、当前 dispatcher 实际允许的中间宽度，以及裁切尾块；
- 拒绝首 token、中间 token、全接受；
- 取消、异常、poison/reset；
- 200K + draft 下 Graph 实例和额外 buffer 的峰值；
- steady-state收益与首次 capture成本分别报告。

若 Graph 内核时间不变而端到端变快，收益来自 launch/同步；若收益不足，记录 NO_BENEFIT，不引入 conditional graph 或持久化 megakernel 扩大范围。

---

## 10. DFlash2：从最高接受率转向每个交付 token 的成本

### 10.1 复用已完成的状态基础

已有 StateTxn 定义 anchor 尚未消费、commit 保留 anchor+accepted，设备事务保存必要的 GDN/PLE 历史，state-only commit 避免重跑整网。NextAttnInput、GPU taps、draft ring 也已经接入。[E01][E11][E15]

后续应优化：

- host proposal/acceptance 往返；
- verify、commit、ingest 的同步；
- 真实每轮成本；
- 不值得投机时回退 plain；
- context/output 尾部处理。

不把“实现设备回滚”“取消整网回放”再报为新的预期收益。

### 10.2 使用可校准的成本模型

对当前 greedy 情况，示意：

**c_spec(k,L) = [t_draft + t_verify + t_restore/commit + t_ingest + t_host] / E[n_emitted]**

**c_plain(L) = 单步 target + 仍需维持的 draft/tap 状态成本 + host/output 成本**

这里 L 是实际历史长度；k 是候选草稿数。emitted、consumed、accepted 和 proposed 必须分开。每轮一个补偿 token 的情况也要按真实提交/输出边界处理，不能把 README 的 tok/verify 直接当 accepted。[S26]

当前 Qwen4 的 8K 负收益样本提供了立项依据。算法可借自有 Inkling T55 的形式，但系数、触发阈值、probe 周期全部用 Qwen4 数据重新拟合。[L01][L02]

### 10.3 两阶段，先离线后有限在线

**阶段 A：离线成本表。**

- 当前 target 固定；草稿 Q8 通过后用新 draft 重新测。
- k=0–7，按既有候选路径支持域执行。
- 8K/32K/128K/200K 分档，200K spec 等 M2b。
- 每轮记录 draft、verify、commit、ingest、host、accepted/proposed/emitted。
- 用任务分组/留出集估算可达上界，避免在同一批 case 上选阈值又宣布收益。
- 先比较固定 plain、固定 k、简单阈值回退，不直接引入复杂在线学习器。

当前 GpuDraft::propose 按 checkpoint 固定生成 block−1 个候选。第一轮可截取前 k 个候选测 verify/commit 宽度收益，但 draft 成本仍按实际完整调用记录。只有另行实现并验证可变宽度 proposer，才能宣称减少了草稿计算。k=0 分别记录“无 draft 实例的 plain”和“继续维护 draft ingest 的 fallback plain”，不能用前者的低成本预测后者。

**阶段 B：有限探测与滞回。**

- 在完整已提交事务边界切换。
- 用最小连续驻留和不同进/出阈值避免来回震荡。
- 回退后保守地继续维护 draft 所需历史，并将其成本计入 plain。
- 若计划跳过 draft ingest，需要完整的重建/补喂合同；在此之前不启用该捷径。
- 不用历史 token 数一个特征就决定全部场景，尤其当前同 token 数/同文本两组接受率不同。
- 只有 greedy 进入本卡；temperature>0 当前仍保持 plain。
- 采样分布等价、同 seed 等价是后续独立合同。

### 10.4 尾部与状态正确性

当前 Qwen4 spec 在剩余容量不足整个 block 时可能停止，不能直接称为“自动 plain tail”。后续单列边界用例：

- 剩余输出预算/ctx 仅 1–7；
- EOS/stop 出现在接受前缀内；
- 提议在尾部被裁切；
- 输出已交付但 anchor 尚待消费；
- 取消发生在 verify 后/commit 前；
- plain↔spec 多次切换；
- QSA compress 边界附近被拒绝；
- PLE n-gram 与 GDN 状态 continuation。

先决定合法终止或补 plain 的契约，再修改实现；不为了多报 tokens/s 输出未验证的候选。[E12][E15]

### 10.5 对 Seppia rollback 的借鉴边界

Seppia 的 Qwen4 recurrent snapshot 用 FP16，而 live state 为 FP32；其实现有 host 往返。可以研究 batched restore 的组织方式，但保持本项目当前 F32 状态与 StateTxn 提交语义，不能直接引入精度变化。[S09][S11][S21]

对于 QSA tail/pool 等未显式列入 snapshot 的状态，应验证“按可见 watermark 忽略、后续覆盖”的不变量。建议强制构造跨 compress 边界拒绝的用例。静态读取不足以认定外部实现存在 bug，也不足以替本项目省略测试。

---

## 11. Q4-18 与长期 Loop：复用完整状态，保留既有顺序

### 11.1 同会话增量复用仍然属于原 M5

自有 Qwen4 backend 目前 run_job 开始 reset。后续最小范围是：

- 同一 Session、同一模型/数值/draft/执行计划；
- 新请求的 token 序列严格延长已提交前缀；
- 只计算新增后缀；
- 不扩为跨用户多会话缓存或 NVMe parking。[E12][L01]

必须保存/核对：

| 状态 | 恢复规则 |
|---|---|
| committed position / pending anchor | 明确已输出与已消费的差别 |
| QSA K/V、scales、raw ring、block keys | 有效区、水位和当前部分块 |
| GDN recurrent 与 conv | 同精度、同 visit |
| PLE token history 与 conv | 不能只依赖 KV 长度 |
| drafter taps、context ring、pending 状态 | 精确保存，或按合法合同重建 |
| logits/最后已验证 token | 下一轮采样参照一致 |
| plan/格式/地址 epoch | mismatch 必须拒绝复用 |
| sampler / grammar 状态 | 若未来支持对应模式，纳入版本化合同 |

P0 严格路径与相同 launch 划分重放逐位相同；P1 prefill/decode 算术不同，按台账定义使用 KL/NLL/token agreement 门。不能用 P1 的统计门放宽 P0。[L01]

### 11.2 将来迁移到 Looped-Qwen4 时的要求

- 保留 weight_layer、visit、state_slot 三者分离；共享权重不表示共享 GDN/QSA 状态。
- Graph key 带 plan/pass 身份；不同 loop 深度不可复用同一份状态图。
- PLE 注入位置沿现有 ExecutionPlan 检查，不能每个 loop pass 重注入。
- 固定 T1/T2/T3 走各自验收；仅 T1 过测不能推广到 T3。
- 保持当前 looped attach_draft 的拒绝边界，直到专属 tap/状态/验证合同满足。
- GDN 沿时间的递归与模型沿深度的循环是两个不同维度。
- T58 的历史 FAIL、已有 DEFERRED 任务不会因 Seppia 的实现而自动重开。
- 70K 以上重复、自言自语、重复工具调用回归样本可以进入后续任务级回归；不能用短 KL 或两个 needle 代替。

这些是保留未来扩展性的接口要求，不增加普通 Qwen4 M6 的模型训练/Loop 前置。[L01][E03]

---

## 12. 工程约束：接到现有 NISA、KernelContract 和预算回执

### 12.1 一个候选必须说明它实际选择了哪条路径

当前已有 NISA、F03/F04 和性能回执基础。后续只扩展必要字段，不另外建设一套调度 DSL 或指标平台。[L01][L06]

建议在现有回执增加以下信息；这些是**拟议字段**，不是当前已经保证存在的 API：

| 信息 | 记录方式 | 用途 |
|---|---|---|
| kernel 选择 | 算子、shape、dtype、实际实现、fallback reason | 防止设置了开关但仍走旧分支 |
| kernel 资源 | 每 block shared bytes、threads、workspace、设备能力条件 | 在运行前识别 SM89 不可执行路径 |
| 输入准备 | host allocation 次数、有效/实际 H2D bytes、gather/copy/wait 时间 | 验证 staging 改动的真实作用 |
| Graph | capture/replay/miss/evict 次数、key 摘要、占用 | 证明测到 replay，并定位反复捕获 |
| Spec | proposed/accepted/emitted/consumed、各阶段耗时、plain 退让原因 | 区分接受率与净收益 |
| 状态 | transaction epoch、record bytes、commit mode、拒绝位置 | 解释回滚成本与合法状态 |
| 容量 | 初始/峰值/结束 free、allocator/mapped bytes、reserve policy | 防止只用结束余量掩盖中途峰值 |

不要求每个 token 都输出 JSON。热路径用计数器或批次汇总，调试明细只在单独的 trace 运行启用；正式计时固定观测等级，并记录是否启用。

### 12.2 KernelNeeds 是资源声明，不替代实际分派

针对 GDN、QSA、MoE，建议沿现有合同补齐：

- 支持的 SM、dtype、shape、stride、对齐和尾块；
- 动态 shared memory 是否需要 opt-in，以及每 block 上限；
- workspace 字节和生命周期；
- 所需 persistent buffers、快照和 taps；
- 数值类型 C0/C1；
- 不支持时的明确 fallback。

设备能力检查应使用实际查询结果；SM89 单 block shared 上限约 99 KiB，是旧 GDN two-pass 不能直接启用的原因。即使申请函数接受某个参数，也不能跳过 launch 资源合法性验证。[E05][N01]

把未用的 scratch 变成按需分配，并不意味着所有 workspace 都可以共享；Graph 固定地址、异步 stream 和事务未完成均会延长生存期。

### 12.3 热路径检查只覆盖可以证明的事实

可以在现有审查流程加入轻量检查：

- prefill/decode/verify 内新增的设备分配、host 分配；
- 同步 copy、全设备同步、隐式 legacy stream 等待；
- 字符串解析、文件元数据查询、环境变量读取；
- 首次 kernel 属性设置、算法探测；
- 不必要的 D2H/H2D 轮转；
- 日志、trace、dump 对计时的干扰。

静态搜索只能找候选，不能宣称“没有同步”。同步可能藏在封装、库调用、析构和错误处理里，必须与 trace 对照。允许合理同步，但要说明边界及成本；不要为了满足扫描规则删除保证正确性的等待。[E14][S19]

### 12.4 复用现有内存和状态对象

- 复用已有 BudgetArbiter 作为统一预算底座，按候选逐步接入 Qwen4；当前 Session 仍有直接 DeviceBuffer 分配。
- GpuArena 负责适合聚合的分配，先接已存在的 M2b 权重候选。
- VirtualRange 保留 VA/mapped 的区别，当前不新增运行时专家让渡。
- StateTxn 继续定义输出、anchor、接受前缀和状态提交。
- ExecutionPlan 继续定义 visit/state slot，不让优化内核自行推断 loop 身份。
- NISA/KernelContract 记录实际选择及资源条件。

这些边界足以容纳本次主要优化。引入新抽象必须说明旧抽象无法表达什么；“Seppia 有一个同名 manager”不是重建理由。[E03][E08][E09][E15][E17]

---

## 13. 实验合同：正确性、收益、容量分别验收

### 13.1 先对候选分类，再确定参考

| 类别 | 示例 | 应保持什么 | 验收原则 |
|---|---|---|---|
| C0：调度、搬运、布局 | 有效行 H2D、持久 staging、同算术 Graph、权重 arena | 当前 target 的数值与状态语义 | 相同合法执行路径下 logits/token/状态一致；发现差异不能靠放宽门限处理 |
| C1：算术实现变化 | GDN WY/TC、QSA TC score、attention 累加顺序 | 已冻结的质量合同 | 与同资产高精度或既有接受参考对比，先局部定位再跑任务级 |
| proposer-only | 草稿 Q8、候选宽度、成本退让 | greedy target 的最终决定 | target 输出/提交状态正确；接受率可变，必须计入总成本 |
| 复用语义 | Q4-18 增量状态 | 相同前缀与后缀的完整模型状态 | 与从头计算比较；P0/P1 分别使用原合同 |
| 外部系统 | Seppia 对照 | 任务、资源、输入/输出规则 | 披露资产差异；不从跨权重结果推导纯引擎倍率 |

C0 不是标签免责：若改动重排浮点归约，就已经涉及 C1。严格相等必须在数学路径、launch 划分和参考定义相符的情况下检验；无法逐位比较的字段需要明确可观察不变量，不能直接跳过。

### 13.2 已有门继续有效，新的门在运行前冻结

M2a 已用的门包括：自测数量至少 220、分组 NLL 比值在原合同范围、合并比值上界门、分长度 ΔNLL、选块 recall、至少 512 MiB 余量，以及 200K single needle 至少 4/5。[L01][L03]

这些门说明 M2a 为什么 PASS。它们不会自动成为所有后续算子的通用免责条款：

- GDN 的误差可能沿 recurrent 时间累积，需要长状态连续性样本。
- QSA score 算术改变会影响 top-k，需分开“评分误差”和“固定选块后 attention 误差”。
- FP8 block keys 会改选块，不能用仅固定 kept 的 attention 门代替。
- draft-only 可以改变接受率，但 greedy target 决策与状态边界必须符合既有合同。
- Graph 必须与对应 eager 数值档比较，不能拿另一个更宽松量化档作 reference。
- 若高精度 200K reference 装不下，明确证据缺口，使用既定分档参考和任务补证；不能通过比较同一个候选的两种调度自证量化质量。

建议为每张工作卡先写一页实验合同，沿既有台账审批/记录流程冻结。本文不擅自提高或降低现行门限。

### 13.3 最小而有解释力的矩阵

实验分三层，避免每次小改都跑完整矩阵：

**层 A：局部正确性与资源合法性。**

- 边界 shape、对齐、尾块、空/最短输入；
- GDN：1、31、32、33、127、128、129 等边界及长 recurrent 连续性；
- QSA：compress 边界、全量保留/需要选块的边界、相同分数和低 block-id tie；
- Spec：接受 0/部分/全部，anchor、EOS、输出剩余不足块；
- Graph：实际支持的 M、位置变化、reset、地址 epoch、缓存失效；
- Staging：有效行与无效区 sentinel、slot 复用、取消/错误时事件完成。

具体 shape 必须按自有 dispatcher 支持域生成；不因 Seppia 接受某个 M 就认为本项目已经接受。

**层 B：收益筛选。**

- 先 8K 和 32K；热点与长历史相关时加 128K。
- 固定输入和输出、已有 warmup、相同日志等级。
- 只比较一个核心变量。
- 保留 baseline → candidate → baseline 的夹测，观察温度/频率/功耗状态，不改变功率、时钟或驱动。
- trace 与正式计时分开，不能用带全量 instrumentation 的基线对比无观测候选。

**层 C：进入默认前的完整回归。**

- 8K、32K、128K、实际 204,800；
- plain 与已通过 M2b 的 spec；
- 同 token 数性能矩阵和同文本任务矩阵；
- E1/选块/needle/状态边界，按改动触及的合同选择；
- 200K 容量峰值与 margin；
- HTTP 路径的真实完成状态及 Q4-18 复用相关用例。

如果层 A 已 FAIL，先定位，不继续消耗长跑来换取漂亮平均值。若层 B 明确 NO_BENEFIT，则不自动扩到层 C。

### 13.4 计时与统计

至少保留三种时间：

1. **设备阶段时间**：用于归因，例如 GDN、QSA score/selection/attention、MoE。
2. **worker 时间**：包含主机准备、同步、草稿及提交。
3. **客户端时间**：TTFT、完成时间、实际交付内容与 tokens。

历史 XB-01 的 3 轮中位数继续作为历史口径。后续正式候选是否加到 5 轮，由冻结合同和噪声决定；不能因为某个候选不显著就无限加跑或挑最好的一轮。3–5 次请求也不足以估计可靠的尾部 P99。

报告同时给出：

- 每轮原始值及排除理由；
- 中位数/分散程度；
- 配对差值或比例，注明区间估计方法；
- 每类任务的结果，避免平均数隐藏 8K spec 退化；
- 改动影响的阶段占比；
- 端到端净收益；
- 初次捕获/加载成本和 steady-state 成本；
- 容量差值与正确性结果。

### 13.5 收益判断不以外部峰值定目标

可用 Amdahl 估计筛选候选：

**整体加速 = 1 / [(1−f) + f/s]**

其中 f 来自**当前接受配置**的阶段占比，s 是同机局部实测加速。例如某阶段占 30%，即使该阶段快 2 倍，整体也只有约 1.18 倍。这只是示例，不代表当前 GDN 实际占 30%。

候选进入默认需满足既有收益合同；若尚未为该候选冻结门，可提出“端到端收益超过测量噪声且有明确实际意义”的门，再经原流程固定。本文不把 16K prefill tok/s、450 decode tok/s 或任意百分比直接设成必须达到的指标。

### 13.6 必须能识别的无效实验

以下应使相应 case 无效，而不是静默纳入均值：

- 实际输入数量、hash 或 template 不符；
- target/draft/KV 配置与声明不符；
- 提前 EOS 或截断却按定长输出计算；
- 未识别参数被服务忽略；
- 复用命中却归入无复用 prefill；
- Graph key 不命中、退回 eager，却把收益归因于 Graph；
- fallback 到旧 kernel 却标记新算子 PASS；
- 不同资产被标记为同资产引擎 A/B；
- 质量样本没有最终答案，却未区分测试配置错误与合法预算内的任务未完成；
- peak/margin 数据缺失却宣称容量通过。

建议为报告器保留少量专门的失败夹具：截断、配置不匹配、缺 usage、重复/缺失 case、reused_tokens>0。它们用于证明报告器会拒绝坏数据，不是再造一个大测试框架。

**不能自动剔除真实任务失败。** 测试配置违反冻结合同，或已确认测试设计不能完成原定测量时，该 case 可按原流程标为无效并补测；本次 Inkling 旧 needle 已由正式台账确认并修订。配置符合合同、但模型在合法 token/时间预算内仍未完成，则是有效观察：在逐 case 结果字段记录 timeout、truncated 或 task failure，保留在完成率和预算内成功率中。它不等于“已生成最终答案但答错”，也不能算通过。逐 case 原因与正式任务状态是不同字段，台账状态仍只使用原枚举。

### 13.7 停止规则

继承现有“两次有证据的尝试”规则：同一假设最多两次针对性改进，仍不满足正确性或收益门，就记 FAIL、NO_BENEFIT、BLOCKED 或 DEFERRED，并保存证据。[L09]

禁止把一次失败不断改名成新卡继续调参。重开必须有新证据，例如 profile 揭示不同瓶颈、上游依赖已改变，或当前配置已与旧实验实质不同。

---

## 14. 独立探索工作卡

**SEP 编号仅是本文索引。全部工作卡在本文截点均未执行；只有原台账已有成果保留原状态。** 下列候选未来由原任务吸收，不自动创建 GPU 作业、代码分支或正式任务。

### SEP-00：固化快照与实验身份

- **挂靠：** XB-01、F03/F04 的记录补充。
- **输入：** 第 1 节版本，既有模型 lock、二进制回执、当前 tasks。
- **最小工作：** 记录 source/binary/model/tokenizer/template、数值档、实际运行参数、输入/输出 hash；核对本地 51133e1/dfeb0c6 状态。
- **交付：** manifest 模板、来源索引和“不足字段”清单；不得补造 hash。
- **验收：** 每个性能/质量 case 能关联唯一身份；候选与 baseline 的差异字段可列出。
- **成本：** 文档及 CPU 工作；在独立控制机完成，不占当前 GPU 队列。
- **停止：** 缺关键资产身份的外部数据只保留系统对照身份，不升级为同资产证据。

### SEP-01：Seppia 外部基准适配

- **挂靠：** XB-01 的后续研究附件；不阻塞自有 M4。
- **依赖：** SEP-00；先阅读固定提交 HTTP 和 bench 实现。
- **触点：** 独立适配器/报告文件；不修改当前 XB-01 历史原始数据。
- **最小工作：** messages 输入、template/token 校准、实际 drafter 校验、reused_tokens 检查、自然终止和定长模式分开；每请求读取对应 stats。
- **交付：** 协议支持矩阵、输入校准证据、可审计请求/响应、无效 case 原因。
- **验收：** plain 请求确实 plain；输入计数符合合同；失败/截断不被报告器吞掉。
- **停止：** 同资产 importer 不支持时将该层 BLOCKED；允许单独保留披露权重差异的系统对照。无需先开发 importer 才优化自有引擎。

### SEP-02：M2b 容量回执与 KernelNeeds

- **挂靠：** 现有 M2b、F03/F04；不是新的 M2b 路线。
- **依赖：** 读取现有本地候选，沿原队列构建/冒烟。
- **触点：** qwen4/session.rs、memory.rs、现有 arena/arbiter、预算脚本。
- **最小工作：** 核对草稿 Q8、arena 的真实节省；分别报 logical、allocated、mapped、device peak；按实际 kernel 分配 scratch。
- **验收：** 先按现有脚本完成探索性冒烟，再沿原流程冻结 M2b 的正确性、性能和余量门并正式运行；额外 Graph/GDN workspace 未加入前，不预支未来容量。
- **停止：** 预算不足按原后备顺序处理；本文不引入 KV4、专家分页或降低现行 margin。

### SEP-03：持久 host staging 与有效行复制

- **挂靠：** M4 主机路径。
- **依赖：** SEP-00；保持当前数值档。
- **触点：** session.rs 的 upload；gpu/src/lib.rs 的安全前缀复制接口；loader 行访问元数据。
- **最小改动：** 复用 host Vec，按 ntok 复制，预解析元数据；保持同步语义。
- **验收：** C0、PLE history/位置正确；单 token H2D bytes 接近有效数据量；每步分配次数减少；端到端变化单列。
- **回退：** 保留原完整上传路径用于短期 A/B。
- **停止：** 发现无效行被读取先修合同；没有端到端收益不继续扩大为整张表 pin/mmap 重写。

### SEP-04：有界 pinned staging 与预取

- **挂靠：** M4 主机路径的第二阶段。
- **依赖：** SEP-03 稳定，且当前 profile 显示 gather/copy/wait 可观。
- **触点：** staging owner、stream/event、prefill chunk 准备。
- **最小改动：** 双 slot、有限锁页、明确 producer/consumer；只预取已知输入。
- **验收：** C0、取消/异常无提前释放、拒绝 suffix 不污染历史；RSS/locked bytes 有界；重叠前后 host+GPU 总耗时下降。
- **停止：** 页缓存/CPU 成本仍占主导但无可安全重叠部分，或收益小于增加的复杂度。Graph 接线不依赖本卡完成。

### SEP-05：SM89 可运行的 GDN 分块 prefill

- **挂靠：** M4 的 GDN 算子优化。
- **依赖：** 当前 k/M2b 配置 profile；现有 recurrent 参考；workspace 容量。
- **触点：** kernels/src/qwen.rs、kernels-src/cu/qwen.cu、session.rs 的分派/工作区。
- **最小改动：** 先构造 chunk32、value tile32 等低 shared 形态的独立候选；实际资源不得超过 SM89 上限；保留 recurrent fallback。
- **验收：** 静态 shared 声明与实际 launch 合法；各长度/尾块正确；长 recurrent 误差门；同输入 prefill 阶段和端到端收益。
- **重要限制：** FP16 split/TC WY 属 C1，不得将论文/作者注释中的有效精度等同逐位 F32。
- **停止：** 两次证据驱动尝试仍无收益或质量不稳；不靠改状态为 FP16 换 PASS。

### SEP-06：QSA 选择阶段的精确优化

- **挂靠：** M4 的 QSA。
- **依赖：** 当前 score/selection/attention 分项 profile。
- **触点：** qwen4.cu 已有 radix_select、dispatch 与 workspace。
- **最小改动：** 减少 launch/临时读写、分区或融合；保持同一 score 值、tie 和输出排序。
- **验收：** 相同 scores 下 kept indices 完全一致，尤其相等分数、边界 block、尾块；C0；阶段与端到端收益。
- **停止：** selection 不是热点或融合增加寄存器/shared 导致总耗时上升；不混入 score 量化。

### SEP-07A：QSA 固定选块后的 attention 内核

- **挂靠：** M4 的 QSA。
- **依赖：** 固定输入、固定 kept indices、当前 FP8 KV/scales。
- **触点：** attn_sparse/attn_sparse8 及 dispatch。
- **最小改动：** tile、载入复用、归约策略；先隔离 attention。
- **验收：** C1 时用冻结数值门；不能因 end-to-end kept 相同就省略 attention 输出验证；覆盖 M=1 与 prefill/verify 支持域。
- **停止：** 额外 workspace/寄存器开销抵消收益；不在同一臂改 KV 格式。

### SEP-07B：QSA score 的按 M 分派

- **挂靠：** M4 的 QSA；独立于 07A 和 FP8 block keys。
- **依赖：** 07A 可独立推进；本卡需要 score 基准与选块评测。
- **触点：** QSA score SIMT/TC 候选及 dispatcher。
- **最小改动：** 针对中大 M 设计 TC score；小 M 保留适合的路径；阈值由本项目 shape 实测。
- **验收：** score 误差、top-k 一致/recall、任务质量、阶段速度；不得把 Seppia 的 M=7/64 阈值直接当最佳配置。
- **停止：** 排名边界不稳定或收益只在非真实 shape 出现；保持当前 F32 block keys 不变。

### SEP-08：MoE、Dense 与 chunk 配置细化

- **挂靠：** M4，继承 Q4-14 已通过基础。
- **依赖：** 新 profile 与容量实测。
- **触点：** grouped/sorted MoE、TF32/Dense Q8 分派、tmax/lmax、非末块 logits。
- **最小工作：** 先做少量真实 shape/tmax 对照；区分 dispatch、工作区、批量复用收益，再考虑新 kernel。
- **验收：** 每个配置的峰值显存、kernel 选择、质量与端到端；中间块去 head 必须保留 draft taps/最终状态。
- **停止：** 更大 chunk 挤掉 M2b 余量、降低 occupancy 或没有可复现净收益；不从 Seppia 某次大 batch 外推最优 tmax。

### SEP-09：Qwen4 普通 CUDA Graph

- **挂靠：** M4 的运行时开销。
- **依赖：** 固定地址/生命周期、实际分派可捕获；可将现 upload 放在 capture 外。
- **触点：** session.rs、gpu/src/graph.rs；参考同仓 Inkling。
- **最小改动：** plain M=1 → 固定 verify；每步保持同样算术；按第 9 节定义 key、失效、fallback。
- **验收：** C0、真实 replay、边界位置/reset/拒绝正确；初次成本与稳态分开；200K+draft 实测余量仍过门。
- **停止：** 热路径 GPU 算术已主导、净收益不足；不自动升级为 conditional graph/持久 kernel。

### SEP-10：投机成本归因与有限退让

- **挂靠：** M4 的 DFlash2 细化，沿已有 T55 思路。
- **依赖：** M2b 使用最终 draft 格式；spec 分项 telemetry。
- **触点：** draft.rs、session.rs、api/qwen4engine.rs。
- **最小改动：** 先离线成本表；再完整事务边界的 plain/spec 滞回切换。
- **验收：** greedy target 与状态正确；8K 等负收益分组改善且长上下文不被平均值掩盖；draft ingest 成本如实计入。
- **宽度说明：** 截短 verify 与真正缩短 proposer 两个实验臂分开，禁止混报。
- **停止：** 策略选择开销超过收益，或回退重建合同不足；保留固定 plain/spec 两个已验证入口。

### SEP-11：commit/ingest 数据流细化

- **挂靠：** M4；继承 PW05，不重建 StateTxn。
- **依赖：** profile 明确显示 commit/ingest/host 往返值得优化。
- **触点：** StateTxn、state-only commit、draft context ring、设备 token 传递。
- **最小改动：** 去掉可证明冗余的 copy/sync，或按现有 record 直接提交；每个改动单独归因。
- **验收：** 接受 0/部分/全部、compress 边界、PLE/GDN continuation；保留 F32 状态语义；不同记录布局的峰值。
- **停止：** 只减少微小计数而无端到端收益，或需要改变快照精度；不得把再次实现 state-only commit 算新收益。

### SEP-12：Q4-18 完整状态复用

- **挂靠：** 原 M5 / Q4-18，保持后置。
- **依赖：** 普通 Qwen4 性能路径基本稳定，既有 Q4-18 合同。
- **触点：** request/session ownership、完整模型状态、plan/precision identity。
- **最小范围：** 同会话严格前缀延长；不扩为多租户或分布式 prefix cache。
- **验收：** token 前缀完全一致、状态身份匹配；命中和失效回执；P0/P1 原质量门；恢复后长续写与 spec 事务正确。
- **停止：** 非严格前缀、模型/格式/plan 不符必须失效重算，不能“尽量复用”。

### SEP-13：把有效经验收回现有工程约束

- **挂靠：** NISA/F03/F04、Q4-16 收敛。
- **依赖：** 至少一个真实候选揭示缺失的可观测字段或资源合同。
- **最小工作：** 将关键 fallback 原因、kernel 资源、Graph key、内存峰值和报告器失效检查纳入已有工具。
- **验收：** 有一个实际回归案例证明规则有用；字段可关联原始运行。
- **停止：** 没有明确消费者或只能重复现有日志的字段不加入；不独立建设监控平台。

---

## 15. 接入现行计划的方式

### 15.1 映射表

| 原计划位置 | 本文可提供的补充 | 不改变的边界 |
|---|---|---|
| M2b | SEP-00/02，容量分项与局部候选身份 | 草稿 Q8 → arena 实测，FP8 block keys 仅必要时 |
| XB-01 | SEP-00/01，协议与指标校准、有效质量补测 | 先完成既有 Inkling 1024-token needle 重跑和 200K spec |
| M4 | SEP-03–11，按当前 profile 选择 | 一次一个变量，不预先承诺全部进入 |
| Q4-18 / M5 | SEP-12 | 同会话严格增量，仍在原位置 |
| Q4-16 / M6 | SEP-13、有效候选汇总 | 统一收敛和默认配置交接 |
| Looped-Qwen4 | 第 11 节接口约束，复用已验证 kernel | 普通 Qwen4 收敛之后，T1/T2/T3 分别验收 |
| 外部 Seppia 深入复现 | SEP-01 的独立研究 | 不成为自有正常进度的依赖 |

### 15.2 后续候选的推荐筛选顺序

这不是新的排期，只是进入 M4 时的选择原则：

1. **先取当前配置的阶段 profile。** 旧 P0、旧量化档或没有 draft 的比例不替代新配置。
2. **低改动成本先验证。** 有效行上传、重复 host 分配、实际 kernel 资源、非末块 head。
3. **按可解释收益选择重算子。** GDN 的 SM89 结构性限制优先调查；QSA/MoE 的先后由实测占比决定。
4. **单独接 Graph。** 不与 GDN 算术重写捆绑，避免无法归因。
5. **使用稳定的底层成本做 spec 退让。** Graph/GDN/草稿格式变了之后，旧成本系数需要重新校准。
6. **最后收敛组合配置。** 仅组合分别通过的候选，检查交互和容量，不把单项收益直接相加。

例如 Graph 和 staging 同时减少 host 开销，二者收益会重叠；GDN 变快又会改变 prefill 占比。组合验证必须重新运行，不能把各自百分比相加写进最终收益表。

### 15.3 分支、补丁与报告组织

后续实施时优先使用隔离候选分支/工作区，具体方式沿仓库已有规则。建议：

- 每个候选补丁只包含一个核心机制；
- 测试/夹具跟随该机制，不混入无关重构；
- baseline 与 candidate 都指向可还原提交；
- 本地未提交改动必须记录 patch hash 和 dirty 状态；
- 原始日志只追加，不覆盖旧结果；
- 最终只在 docs/07_tasks.md 登记正式状态，本文无需维护第二份进度。

文档不要求立即创建这些分支，也没有执行相关操作。

### 15.4 资源隔离

只读源码分析、报告器样例、输入生成可在独立控制机准备。同一 4090 主机上的编译、压缩解压、模型转换、页缓存预热或 CPU 压测，即便不调用 CUDA，也可能干扰当前测量，因此不与正式性能窗口并发。[L09]

GPU 微基准、完整矩阵、外部 Seppia 进程按原单卡串行队列执行。本文没有创建新队列或在当前 GPU 上排入任务。

---

## 16. 收敛目标与最终交付判定

### 16.1 保持用户目标的完整性

最终回答的应是：在同一张 RTX 4090、64 GB 主存、普通 Qwen4 上，**实际输入 204,800 个 tokens，并保留合法生成空间时，速度、质量和可持续运行状态如何**。

不能用以下结果代替：

- --ctx 写成 204800，实际只输入短提示；
- 配置容量 206,848，却实际截断输入；
- 仅 prefill 成功，没有生成和状态验证；
- plain 通过，便宣称带 draft 也通过；
- 一次结束时剩余足够，便宣称所有运行阶段的峰值都安全；
- 200K needle 少量成功，便宣称长推理和工具使用全面合格；
- 外部作者同型号显卡的结果，便宣称本机复现完成。

### 16.2 建议最终能力表

| 维度 | 应保留的结果 |
|---|---|
| 输入长度 | 8K、32K、128K、204,800；另保留现有更细 XB-01 点 |
| 模式 | plain、固定 spec、若通过则加入自适应 spec |
| 数值档 | 完整展开 target/dense/KV/indexer/draft，不只写 P1 |
| 请求类型 | 无前缀复用、同会话严格延长 |
| 性能 | TTFT、worker prefill、客户端完成时间、worker decode、实际交付 |
| 质量 | 对应参考、E1/bpb、选块、needle/多跳、任务完成与边界状态 |
| 资源 | device peak、最低可观测 free、结束 free、host RSS/锁页量 |
| 可靠性 | reset、取消、reject、尾块、长会话 continuation |
| 身份 | binary/source/model/tokenizer/template/input/result hash |
| 结论 | 正式状态、未解决限制、回退配置 |

“最低可观测 free”仍受采样粒度影响；应同时结合 allocator 生命周期与已知 workspace，不能把采样峰值说成数学上不会超出的上界。

### 16.3 按原 Q4-16 收敛，不人为添加无限优化终点

正式台账要求：

- 各档位阶段占比与本机实测带宽/对应精度计算能力对照；
- 估计端到端收益达到门限的候选实测并结案；
- 其余方向收益低于门限，或有明确硬件、精度、容量等原因；
- 原文 3% 为暂定值，要在 XB-01 第 1 轮后冻结。[L01]

本次所读截点没有据此替用户宣布新的最终冻结值。后续执行时先查台账是否已冻结；本文沿用正式值，不另定一条更宽或更严的终点。

不能为了接近 Seppia 某个最佳数字无限延长 M4。可接受的收敛结果包括：某候选没有收益，已用可靠数据解释原因；某候选因资源/质量约束不能部署，明确保留在研究附件。

### 16.4 新默认配置的最小交付包

每个最终进入默认的候选需要：

1. 一段具体问题描述与最小实现差异。
2. baseline/candidate 的完整身份。
3. 冻结合同与运行命令。
4. 原始结果、检查器输出、每 case 数据。
5. 正确性、性能、容量分别判定。
6. 失败/回退路径与已知限制。
7. 组合配置复验。
8. 在唯一正式台账登记状态，并留下可还原的默认版本。

若只完成前四项而质量或容量未过，不发布“优化已完成”的结论。

---

## 17. 后续执行者的交接说明

### 17.1 开始任何实现前，先刷新状态

本文绑定第 1 节三个固定快照，不会自动追踪后续提交。接手时：

1. 读取仓库执行规则与最新 docs/07_tasks.md。
2. 对比 q4-m0、本地 M2b 候选、当前默认二进制的关系。
3. 确认 M2b 冒烟、正式合同、XB-01 needle 补测是否已完成。
4. 读取最新有效 profile；不得沿用旧 P0 热点排序。
5. 将与本文不同的状态写成短差异表。
6. 只选一张符合当前依赖和原任务范围的工作卡。

如果期间 M2b 已 PASS 或 Graph 已实现，直接删除重复准备工作，复用新事实。本文的细节设计不高于已经冻结并通过的后续合同。

### 17.2 先做可以离线完成的部分

可以提前准备：

- manifest/报告 schema；
- HTTP 适配器的请求与失败夹具；
- tokenization 与文本长度校准；
- kernel 资源和生命周期表；
- Graph key 与失效矩阵；
- 事务边界的 CPU 参考与输入构造；
- 源码差异和补丁设计。

这些工作不要求启动 Seppia、下载新大模型或打断现有服务。需要真实 GPU 的部分仍按原队列执行。

### 17.3 本文核实过的现有入口

| 入口 | 作用 | 使用限制 |
|---|---|---|
| tools/q4/q4_17de_smoke.sh | M2b 草稿 Q8/arena 探索冒烟 | 以最新脚本为准；当前截点不作正式判定 |
| tools/q4/xb01_hi2.sh | Inkling needle 的 1,024 输出预算补测 | 保持已冻结服务/样本/key |
| tools/q4/xb01_client.py | 当前 XB-01 请求和计时 | 不直接当 Seppia 适配器 |
| tools/q4/q4_17_budget.py | 预算复算 | 要区分预测与设备实测 |
| tools/q4/results/.../m2a_check.txt | M2a G0–G5 原始判定 | 作为既有证据，不改历史内容 |

来源：[L03][L07][L08][L10][L12]。表中路径均相对 Lab 根目录；本文没有运行它们。

### 17.4 每轮实验结束时的决策

- **正确性过、容量过、收益过：** 候选可以进入组合验证；不自动覆盖默认。
- **正确性过、容量过、收益不足：** NO_BENEFIT，保留归因结果。
- **资源或资产缺失：** BLOCKED，写明具体缺项；不以 mock 代替实测。
- **正确性不过：** FAIL，定位首个分歧，不运行完整长矩阵来稀释失败。
- **不符合当前里程碑：** DEFERRED，说明重新进入的前提。
- **尚未运行：** NOT_RUN；实现完成、编译通过、启动成功都不能替代 PASS。

状态名称沿现有台账，不引入本文专属状态。

---

## 18. 风险、范围与暂不进入的方向

### 18.1 对本次候选有实质影响的风险

| 风险 | 最早可发现的证据 | 处理 |
|---|---|---|
| 旧 profile 导致优化错热点 | 当前配置的阶段占比 | 先重测，再选重算子 |
| M2b 余量被新 workspace 吃掉 | 完整生命周期/设备峰值 | 同卡重新验容量；必要时缩 workspace/候选范围 |
| TC 重排导致 GDN 长期误差 | 局部输出与长 recurrent state | C1 独立门，不借 C0 名义放行 |
| QSA 评分变化造成选块漂移 | 固定输入 score、kept、recall | score 与 attention 分开归因 |
| Graph 捕获旧位置或旧地址 | reset/epoch/边界用例 | owner/key/metadata 契约明确后才启用 |
| pinned slot 提前复用 | 事件负例、取消/异常路径 | 完整所有权与完成事件 |
| spec 回退遗漏草稿状态 | plain↔spec continuation | 保留 ingest 或先实现可验证重建 |
| 外部数字口径错配 | raw metrics、客户端实现 | 逐层标注，拒绝纯引擎倍率 |
| 参数被服务静默忽略 | 请求后 stats 和实际行为 | case 无效，先修适配 |
| 只测短质量掩盖长状态故障 | 长输入任务和状态分档 | 明确高精度参考缺口，保留任务级补证 |
| 许可不同导致无法合并源码 | 具体版本 LICENSE/文件头 | 机制研究和源码引入分开处理 |

这些是设计和验收需要解决的问题，不表示当前引擎已经出现了对应故障。

### 18.2 这轮仍不进入的方向

| 方向 | 当前判断 | 重新研究的条件 |
|---|---|---|
| SealKV / KV4 | 不用于当前 200K 容量 | 用户将来单独改变精度/容量目标，并有专属长质量合同 |
| >200K / 1M | 超出当前目标 | 普通 200K 收敛后明确提出新目标 |
| 专家分页、弹性 expert/KV 让渡 | 当前全专家常驻优先，M2b 还有更小杠杆 | 既有数值不变容量后备确有必要，再按原台账处理 |
| CPU 专家推理 | 会改变延迟和资源模型，当前无必要 | 新硬件/更大模型场景单独立项 |
| PD 分离、Dynamo/NIXL、NVMe 层 | 台账当前不立项 | 多卡/多会话需求实际出现 |
| 持久 megakernel、conditional graph | 普通 Graph 尚未验证收益 | 已测 launch 开销仍显著且简单路径不足 |
| 在线复杂路由控制器 | 当前先有限成本退让 | 简单策略已稳定且有额外证据 |
| 原生 MTP 替代 DFlash2 默认 | 不能用外部 code 峰值决定 | 自有同资产、同任务总成本和质量通过 |
| Looped-Qwen4 新模型/训练 | 保持普通 Qwen4 之后 | 按原 LQ 依赖与 T1/T2/T3 合同 |

### 18.3 Seppia 的许可证边界

本次固定版本使用 **Business Source License 1.1**，不能按 MIT/Apache 风格的无条件生产授权理解。[S20]

其条款允许非生产使用、复制和修改；生产附加授权针对个人非商业、符合条款的非商业学术/研究用途，以及 Total Finances 严格低于 100 万美元的主体，同时排除部分为大型第三方托管和直接竞争的通用推理服务。Total Finances 按条款合并关联方，并取收入、累计外部融资、年度预算的最高值；在原获授权生产使用期间达到或超过该额度，有 60 天过渡。本版本注明的转 Apache-2.0 日期为 **2030-12-07**，模型权重另受各自许可证约束。[S20]

对当前项目的工程决定：

- 可以将机制、资源布局和实验结果作为研究输入。
- 优先在现有 Rust/CUDA 结构里独立实现所需机制，并保留研究来源。
- 若直接移植源码或形成派生代码，先按具体条款处理许可与分发，不能把它直接放进现有 Apache-2.0 文件并假装许可不变。
- “换语言、改变量名”不是解除许可义务的方法。
- 本文没有复制外部大段实现，也没有判定用户的具体生产主体是否满足商业条款。

### 18.4 停止后的价值如何保留

NO_BENEFIT 仍应留下：

- 哪个配置、shape 和长度测过；
- 实际 kernel/fallback；
- 局部收益和整体收益为什么不同；
- 资源代价；
- 以后哪项条件改变才值得重开。

这样可以避免下一次看到另一篇“单卡极快”的文章，又从头重做相同试验。

---

## 19. 尚未解决的问题与结论强度

### 19.1 需要后续实测或访问才能解决

| 问题 | 当前已知 | 缺少什么 |
|---|---|---|
| M2b 是否最终足够 | 约 706 MiB 是投影；两个本地候选已记录 | 本地候选构建、实际分配、正式合同和完整结果 |
| 当前 GDN 是否第一热点 | SM89 确实走 recurrent fallback | k/最终 M2b 配置的分项 profile |
| WY/TC 在 4090 的净收益 | Seppia 存在 ≤48 KiB 结构 | 本项目 shape、数值门与端到端 A/B |
| Graph 能省多少 | 底座已有，Qwen4 尚未接线 | eager/replay 对照及峰值 |
| PLE 减少上传能省多少 | 全 tmax 上传与热分配已核实 | 当前 host/gather/H2D/wait 分项 |
| 同资产 Seppia 是否可运行 | 静态未见 ModelOpt per-expert 导入路径 | 经验证的 importer/保位转换及输出对拍 |
| Seppia direct 最高数字能否复现 | README 有报告 | 对应二进制/模型 hash、完整原始日志、同机运行 |
| 200K 全面高精度质量 | M2a 原门 PASS，最高档参考装不下 | 新的可执行参考策略或更广任务补证 |
| Inkling 长输入质量比较 | 原 needle 被 64-token 上限截断 | 冻结的 1,024-token 补测结果 |
| 自适应 spec 是否净赢 | 已有 8K 负收益样本 | 新 draft 格式下成本表、留出任务及切换正确性 |

### 19.2 可以较强确信的决定

- 保留既有引擎与路线，增量优化比整体替换更符合当前事实。
- 不应重复建设 StateTxn、PLE offload、基础 Graph/VMM 或已通过的多行/commit 能力。
- prefill 是目前最清楚的总体差距；200K plain decode 并非落后。
- GDN 的共享内存限制是具体、可验证的实现瓶颈条件，值得在 profile 后研究。
- 当前 HTTP 参数和资产差异足以否定直接套用 Seppia headline 倍率。
- 200K 带草稿的容量和质量仍应由 M2b 自己通过，不由外部项目证明。
- 不能用公开短 KL 或少量 needle 为 KV4、1M 和 Loop 提前放行。

### 19.3 本文完成边界

**已完成：** 固定快照的台账与源码审计、外部性能/协议/许可核实、差距分析、候选改造、工作卡、依赖映射、验收与停止规则、交接模板。

**未执行：** 引擎修改、构建、GPU 实验、模型下载、服务停启、正式台账更新、分支推送、PR 或发布。

这里的“未执行”不是遗漏；本文交付的是用户要求的独立后续探索文档。实施与测量按后续授权和既有计划进行。

---

## 20. 一手来源索引

以下仓库链接固定到本次审计 SHA，收尾新增提交单列 S30；NVIDIA 文档为官方在线资料。文中来源编号可直接点击。只读代码证明“实现与分支存在”，GPU 结论以台账归档为准。

### 20.1 自有台账与实验

| 编号 | 来源 | 本文用途 |
|---|---|---|
| [L01] | Lab docs/07_tasks.md，v3.0.240 | 唯一正式状态、M2a/b、XB-01、M4–M6 和 Loop 顺序 |
| [L02] | xb01_recheck.md | 修正后的速度、bpb 与 needle 截断判定 |
| [L03] | m2a_check.txt | G0–G5、实际 200K、余量、NLL/recall |
| [L04] | xb01_queue.sh | 实际二进制/配置与对照执行 |
| [L05] | docs/09_sources.md | 资产与源码来源锁定 |
| [L06] | routing-foundation-review.md | 原方案核实与现行任务边界 |
| [L07] | xb01_client.py | HTTP 请求、SSE 和计时定义 |
| [L08] | xb01_hi2.sh | Inkling needle 1024-token 补测 |
| [L09] | AGENTS.md | 资源窗口、状态、冻结门和停止规则 |
| [L10] | q4_17de_smoke.sh | M2b 探索冒烟现有入口 |
| [L11] | docs/05_validation.md | 原验证合同原则 |
| [L12] | q4_17_budget.py | 预算计算 |
| [L13] | budget_v235.json | 包括 scales 的预算修订 |

### 20.2 自有引擎源码

| 编号 | 来源 | 核查点 |
|---|---|---|
| [E01] | qwen4/session.rs | upload、launch、状态、量化、工作区与 QSA |
| [E02] | qwen4/memory.rs | Profile、容量常量、规划/实际区别 |
| [E03] | qwen4/plan.rs | weight_layer、visit、state_slot |
| [E04] | loader/safetensors.rs | read_exact_at |
| [E05] | kernels/qwen.rs | GDN 资源和 SM89 分派 |
| [E06] | kernels-src/cu/qwen4.cu | QSA score、radix、稀疏 attention |
| [E07] | kernels/qwen4.rs | Qwen4 kernel 调用接口 |
| [E08] | gpu/vmm.rs | VA reserve、map、Drop unmap |
| [E09] | mem/arena.rs | 现有 GpuArena |
| [E10] | gpu/graph.rs | 现有 GraphExec |
| [E11] | qwen4/draft.rs | ring、ingest、propose 与同步 |
| [E12] | api/qwen4engine.rs | request reset、plain/spec、尾部处理 |
| [E13] | model/inkling.rs | 仓库已有 decode/prefill/spec Graph |
| [E14] | gpu/lib.rs | DeviceBuffer、copy 和同步 |
| [E15] | kvcache/lib.rs | StateTxn 与 anchor/accepted |
| [E16] | kernels/ops.rs | 现有算术/dispatch 基础 |
| [E17] | mem/arbiter.rs | 现有 BudgetArbiter |
| [E18] | qwen4/weights.rs | 权重布局与量化装载 |
| [E19] | kernels-src/cu/qwen.cu | GDN recurrent 实现 |

### 20.3 Seppia 与硬件资料

| 编号 | 来源 | 核查点 |
|---|---|---|
| [S01] | README.md | 作者公开性能与使用范围 |
| [S02] | benchmark/metrics.json | 原始汇总、设备、次数和输出 |
| [S03] | DESIGN.md | 总体运行/单活跃模型 |
| [S04] | qwen4/ple.cpp | host 表、预热、gather |
| [S05] | qwen4/qwen4_forward.cpp | staging、Graph、QSA 分块 |
| [S06] | kernels/attn/qsa_indexer.cu | 按 M 分派、TC score、top-k |
| [S07] | kernels/gdn/prefill.cu | chunk/WY、shared 与数值 |
| [S08] | kernels/moe/cache.cu | 专家缓存与 host miss |
| [S09] | qwen4/qwen4.cpp | 状态、容量与 Graph 失效 |
| [S10] | benchmark/bench.py | HTTP 指标和长输入生成口径 |
| [S11] | qwen4/qwen4_spec.cpp | propose/verify/commit 的 host 边界 |
| [S12] | scripts/quality_gate.py | 默认 near-tie 与数值门 |
| [S13] | cli/validate.cpp | 校验路径与参数 |
| [S14] | docs/sealkv.md | KV4 质量证据范围 |
| [S15] | qwen4/qwen4_load.cpp | HF/GGUF 与 NVFP4 导入分支 |
| [S16] | serve/http.cpp | HTTP 路由 |
| [S17] | serve/openai.cpp | 请求字段、stream、stats |
| [S18] | engine/host/scheduler.cpp | EOS、stop 与请求执行 |
| [S19] | docs/PERF_ENGINEERING.md | 性能工程方法 |
| [S20] | LICENSE | BSL 1.1 条款与日期 |
| [S21] | qwen4/qwen4_kernels.cu | 状态快照/恢复精度 |
| [S22] | models/common/graph.h | Graph key/cache |
| [S23] | core/host/safetensors.cpp | dtype 解释 |
| [S24] | models/common/weight_helpers.h | 权重格式辅助路径 |
| [S25] | core/cuda/heap.cpp | VMM map/unmap |
| [S26] | cli/bench_suite.cpp | tok/verify、suite/run 语义 |
| [S27] | include/seppia/draft.h | drafter 生命周期接口 |
| [S28] | tests/l1/model_drafter.cpp | 草稿测试范围 |
| [S29] | tests/l0/kernels_gqa_qsa.cpp | QSA 局部测试 |
| [S30] | commit 67e3b82 / PR #57 | 定稿前新增的 SM90+ PDL 与 SM120/121 构建修复 |
| [N01] | NVIDIA Ada Tuning Guide | SM89 shared memory 与资源上限 |
| [N02] | CUDA Driver API：Virtual Memory Management | VA 与物理映射语义 |

---

## 附录 A：建议实验 manifest 模板

下面是**未执行实验的记录模板**，不是当前项目已经实现的 schema。null 表示必须由未来真实运行补齐；planned 与 observed 分开，避免配置意图被误写成实测。建议接入已有回执，而非新增平行系统。

```json
{
  "record_kind": "proposal_template_not_a_run",
  "schema_version": 1,
  "task_id": null,
  "candidate_card": null,
  "status": "NOT_RUN",
  "audit_snapshot": {
    "engine_commit": "3f825885b8ff689ab11af2644417a86cfaf25f20",
    "ledger_commit": "99620951a46a7b9fabe3dee1d3d943be5d21e906",
    "ledger_version": "3.0.240",
    "external_commit": "9bb1fcd75288d4f0995632f0feceadc09eb8fde2",
    "external_head_at_final_check": "67e3b82e5acbda9b72766eaf4b8715ebbd8162a4"
  },
  "actual_build": {
    "source_commit": null,
    "dirty": null,
    "patch_sha256": null,
    "binary_sha256": null,
    "compiler": null,
    "cuda_toolkit": null,
    "driver": null,
    "gpu_uuid": null,
    "sm": null,
    "device_total_mib": null,
    "power_limit_w_observed": null
  },
  "assets": {
    "target_revision_full": null,
    "target_files_sha256": null,
    "draft_revision_full": null,
    "draft_files_sha256": null,
    "tokenizer_sha256": null,
    "chat_template_sha256": null,
    "ple_layout_and_sha256": null
  },
  "execution_identity": {
    "plan_fingerprint": null,
    "target_weight_formats": null,
    "dense_keep_groups": null,
    "activation_and_accumulation": null,
    "kv_and_scales": null,
    "indexer_raw_and_block_key_dtype": null,
    "draft_format_and_block_width": null,
    "tmax": null,
    "lmax": null,
    "commit_mode": null,
    "graph_enabled": null,
    "kernel_dispatch_digest": null
  },
  "planned_case": {
    "input_tokens": 204800,
    "capacity": 206848,
    "generation_budget": 256,
    "measurement_mode": null,
    "require_exact_output_length": null,
    "allow_prefix_reuse": false,
    "repeats": null,
    "contract_sha256": null
  },
  "observed_case": {
    "input_ids_sha256": null,
    "input_tokens": null,
    "reused_tokens": null,
    "output_ids_sha256": null,
    "output_tokens": null,
    "finish_reason": null,
    "final_answer_present": null,
    "case_valid": null,
    "invalid_reason": null
  },
  "measurements": {
    "client_ttft_s": null,
    "client_total_s": null,
    "worker_prefill_s": null,
    "worker_decode_s": null,
    "emitted_tokens": null,
    "consumed_tokens": null,
    "proposed_tokens": null,
    "accepted_tokens": null,
    "graph_replays": null,
    "device_peak_mib": null,
    "min_observed_free_mib": null,
    "end_free_mib": null,
    "host_rss_mib": null,
    "host_pinned_mib": null
  },
  "verdicts": {
    "correctness": null,
    "capacity": null,
    "performance": null,
    "task_completion": null
  },
  "evidence": {
    "command": null,
    "raw_log_paths": [],
    "per_case_result_paths": [],
    "checker_output": null
  }
}
```

对于自然终止任务，generation_budget 是预算而非必达输出数。对于定长性能任务，应先证明引擎严格支持该语义，再设置 require_exact_output_length。上面 256 不是 needle 的通用预算；Inkling 已冻结的补测使用 1,024。

---

## 附录 B：外部 Seppia 最小启动冒烟示例

以下只用于未来隔离 checkout 的启动检查，**不替代 204,800 输入验收，也不替代质量检查**。命令行参数已按审计提交核查；二进制路径、实际模型和输出目录需由执行者按已批准环境填好。

先由执行者设置：

- SEPPIA_MODEL：适用于 Seppia 的真实资产路径，不默认指向当前 RadixArk ModelOpt NVFP4。
- SEPPIA_OUT：已经存在的结果目录。
- 二进制必须记录 source/binary SHA，构建与窗口沿既有规则。

```bash
./build/sm89/seppia bench "$SEPPIA_MODEL" \
  --suite smoke --runs 1 --tokens 64 --temperature 0 \
  --drafter none --quant kv=int8 --embed-host --no-vision \
  --ctx 32768 --json "$SEPPIA_OUT/smoke.json"
```

说明：

- --tokens 64 是输出上限，仍受 EOS 影响，不保证输出 64 个 tokens。
- --ctx 32768 是容量，不代表 smoke 的实际输入长度。
- smoke 不需要额外下载 llm-serving-bench 数据集。
- --runs 的语义随 suite 而异，不能直接声称 short/code 每个 prompt 都重复该次数。
- 命令未在本次调研中执行；尚未构建/装载/测试成功。
- 对当前任务真正有解释力的 200K 数据，仍需第 5、13 节的精确输入和口径合同。

---

## 附录 C：一张候选卡的最小实验记录

### C.1 实验前

| 项目 | 要写的内容 |
|---|---|
| 核心假设 | 例如“ntok=1 时全 tmax 上传形成可观测 host/copy 开销” |
| 唯一变量 | 例如“仅改持久 host buffer 和有效行复制，不改 stream/算术” |
| 基线身份 | source、binary、assets、数值档、输入 |
| 候选身份 | commit/patch、开关、实际 kernel |
| 参考与门 | C0/C1、质量/容量/性能分别冻结 |
| 用例 | 边界与真实长度，输出规则、重复次数 |
| 资源预算 | 按原任务窗口约定，不自行追加长跑 |
| 停止条件 | 首个正确性失败、容量不足、两次无收益等 |
| 原任务归属 | M4 的哪个方向或 Q4-18，避免第二本台账 |

### C.2 实验后

| 项目 | 必须回答 |
|---|---|
| 机制是否生效 | H2D bytes/真实 dispatch/replay 是否符合预期 |
| 局部是否变快 | 哪个阶段、多少、原始数据在哪里 |
| 整体是否变快 | worker 和客户端是否一致；差异原因 |
| 质量是否保持 | 每项门、最差样本、首个分歧 |
| 容量是否仍合格 | 包含 workspace、Graph、事务峰值 |
| 是否有分组退化 | 短/长、plain/spec、code/自然语言 |
| 结果状态 | PASS/FAIL/NO_BENEFIT/BLOCKED 等原枚举 |
| 默认是否改变 | 只有组合与正式验收完成后才改变 |
| 重开条件 | 若停止，未来何种新证据值得再做 |

### C.3 可直接交给后续工程代理的任务说明

> 先读取当前执行合同和唯一正式台账，核对本文快照后新增的提交与结果。保留普通 Qwen4 204,800 输入、单 RTX4090、64 GB 主存、全专家常驻优先的目标。不要重建已有 StateTxn、ExecutionPlan、GpuArena、GraphExec、NextAttnInput 或 state-only commit。  
> 在原 M4/Q4-18 范围内选一张依赖已满足的候选卡，先冻结输入、参考、正确性、容量和收益门，再做一个可归因补丁。当前 profile 决定优先级。Seppia 作为机制与外部系统参照，不直接提供同资产倍率，也不成为主线前置。  
> 每轮保留完整身份、命令、原始数据和检查器输出；参数被忽略、输入不符或复用口径错误要使 case 失效，合法预算内的任务失败要保留。两次有数据支撑的尝试仍不过门就结案。只有原台账可以宣布正式 PASS 和修改默认。普通 Qwen4 收敛以后才进入后续 Loop。



[L01]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/results/xb01_20261207f/xb01_recheck.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_17_m2a_20261207e/m2a_check.txt
[L04]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/xb01_queue.sh
[L05]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/docs/09_sources.md
[L06]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/research/20261207/routing-foundation-review.md
[L07]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/xb01_client.py
[L08]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/xb01_hi2.sh
[L09]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/AGENTS.md
[L10]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/q4_17de_smoke.sh
[L11]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[L12]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/q4_17_budget.py
[L13]: https://github.com/lkyprogramer/CodexGame/blob/99620951a46a7b9fabe3dee1d3d943be5d21e906/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_17_budget_20261207/budget_v235.json
[E01]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/model/src/qwen4/session.rs
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/model/src/qwen4/memory.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/model/src/qwen4/plan.rs
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/loader/src/safetensors.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/kernels/src/qwen.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/kernels-src/cu/qwen4.cu
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/kernels/src/qwen4.rs
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/gpu/src/vmm.rs
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/mem/src/arena.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/gpu/src/graph.rs
[E11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/model/src/qwen4/draft.rs
[E12]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/api/src/qwen4engine.rs
[E13]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/model/src/inkling.rs
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/gpu/src/lib.rs
[E15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/kvcache/src/lib.rs
[E16]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/kernels/src/ops.rs
[E17]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/mem/src/arbiter.rs
[E18]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/model/src/qwen4/weights.rs
[E19]: https://github.com/lkyprogramer/inkling-4090-engine/blob/3f825885b8ff689ab11af2644417a86cfaf25f20/crates/kernels-src/cu/qwen.cu
[S01]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/README.md
[S02]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/benchmark/metrics.json
[S03]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/DESIGN.md
[S04]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/qwen4/ple.cpp
[S05]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/qwen4/qwen4_forward.cpp
[S06]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/kernels/attn/qsa_indexer.cu
[S07]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/kernels/gdn/prefill.cu
[S08]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/kernels/moe/cache.cu
[S09]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/qwen4/qwen4.cpp
[S10]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/benchmark/bench.py
[S11]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/qwen4/qwen4_spec.cpp
[S12]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/scripts/quality_gate.py
[S13]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/cli/validate.cpp
[S14]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/docs/sealkv.md
[S15]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/qwen4/qwen4_load.cpp
[S16]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/serve/http.cpp
[S17]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/serve/openai.cpp
[S18]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/engine/host/scheduler.cpp
[S19]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/docs/PERF_ENGINEERING.md
[S20]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/LICENSE
[S21]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/qwen4/qwen4_kernels.cu
[S22]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/common/graph.h
[S23]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/core/host/safetensors.cpp
[S24]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/models/common/weight_helpers.h
[S25]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/core/cuda/heap.cpp
[S26]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/src/cli/bench_suite.cpp
[S27]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/include/seppia/draft.h
[S28]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/tests/l1/model_drafter.cpp
[S29]: https://github.com/sfumato-ai/seppia/blob/9bb1fcd75288d4f0995632f0feceadc09eb8fde2/tests/l0/kernels_gqa_qsa.cpp
[S30]: https://github.com/sfumato-ai/seppia/commit/67e3b82e5acbda9b72766eaf4b8715ebbd8162a4
[N01]: https://docs.nvidia.com/cuda/ada-tuning-guide/
[N02]: https://docs.nvidia.com/cuda/cuda-driver-api/cuda_driver_api/group__CUDA__VA.html
