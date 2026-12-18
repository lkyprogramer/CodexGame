# Inkling 4090：CIRU 调研与后续探索实施方案

**版本：1.0｜编制日期：2026-11-29（Asia/Shanghai）｜性质：现有计划的增量实施补充**

**适用项目：** `lkyprogramer/inkling-4090-engine`，RTX 4090 / SM89 / 24 GiB，主机内存 64 GiB。  
**目标模型：** 保留当前已验证的 A1 资产、tokenizer、三遍 core、既有量化与上下文配置；不把 Unbound 或 Prime 权重混入等价性能比较。  
**执行状态：** 调研、源码核对和随附 CPU 数学 oracle 已执行；本文件新增的引擎实现与 GPU 实验均为 **NOT_RUN**。  
**权威任务表：** CodexGame `4090-report` 的 `docs/inkling-4090-lab-v3.0/docs/07_tasks.md`。本文件的 `CR-xx` 仅是局部工作包编号，不另建一套 T/K 任务体系。[L01]

---

## 0. 先给结论

**CIRU 最值得借鉴的是把概率提案、目标采样和图内状态处理连成完整执行路径的方法；对当前 4090 引擎，直接可用的增量是“把早已规划、尚未兑现的随机采样落实到现有 Rust/CUDA 路径”。** 不应把它改写成新的 FP8/KV4/持久化运行时项目。

当前主性能路线继续按 **K18 剩余步骤 → K13 → K14 → T47** 推进。K18 的 GK8 已完成，GQA × verify 共读 KV 和 K15 合并已经排进下一步。本文只为这些任务补充分布验证和采样工作负载，不重复立项。[L01][L02]

建议采用两阶段落地：

1. **C1：目标采样后匹配草稿。** 保持现在的确定性 DSpark/DFlash2 草稿；把 target 的每一行 `argmax` 换成真实采样，仍用现有连续 token 相等判断、KV 可见性和 short-conv 回滚。这是确定性提案 `q=δ_draft` 的精确构造，不必第一步就实现完整 p/q 账本。
2. **C2：DFlash2 条件稀疏概率提案。** 只有 C1 正确、真实成本已经测清、候选 overlap 有收益空间时，再保存每步实际条件下的 top-16 q，加入标准概率接受和全词表残差采样。DSpark 的最终修正 logits 当前未物化，暂不同时建设它的全词表 q 路线。

“精确”在本文中指：在相同目标概率分布 p 下，算法保持目标生成分布。它不等于量化模型等同 BF16 模型，也不等于本轮已经证明 GPU 浮点实现无误。C1 的理想概率构造和 toy oracle 已核验；真实全词表 sampler、Philox、CUDA Graph、200K 状态和性能仍须逐门验证。

### 0.1 本文排除的事项

| 排除类别 | 明确处理 |
|---|---|
| 已完成能力 | native safetensors 导入、Q8_0 head/attention/drafter、T17 SWA ring、T21 adaptive k、T43 双 draft、T44 FP8 KV/200K 容量、T45 decode/verify 对齐、T46 缓存工具、T41 判定器修复、K18 GK8，直接复用 |
| 已否决的同一假说 | T26 DSpark head shortlist、T27 coda prefill 裁剪、T28 64-token 全局块稀疏、T34 浅循环自推测、K7 Q8_0→FP8 泛重编码、GK16、已失败的 draft head FP4，不换名字重跑 |
| 当前范围外 | 256Ki/512Ki/1Mi、远历史 KV4、为扩容引入 T31 新权重、按 visit 混合 KV 精度、SRFT/残差编码，按用户既有 200K 上限保留为 DEFERRED |
| 条件尚未成立 | T30 device 多轮 WHILE、K17 persistent MoE、T33 动态深度，不因 CIRU 使用图内元数据而自动重开 |
| 不成立的速度承诺 | 不把 5090 上 458.7 tok/s、4.97×、13.85×或“1M 可装入”外推成 4090 的 250–300 tok/s 目标 |

排除的是已验证过的机制和适用条件，不是同名技术的所有未来可能。例如 T27 只否决特定 prefill 裁剪收益；它不能被写成“所有 coda 研究均已失败”。[L01][L03][L04]

### 0.2 执行目标、架构与技术栈

**Goal：** 在不扰动现有 greedy 默认路径、不扩大 200K 范围的前提下，给出可执行的随机采样与投机采样实现、验证和收益判断方案，并把相关验证挂回现有任务。

**Architecture：** API 请求 → `api::engine::Job` → 单执行线程 → `model::inkling::Session` → 稳定地址的采样配置/随机事件缓冲区 → 当前 prefill/plain/per-k round graph → target sampler → 现有 C1 accept 或新增 C2 accept → 当前提交/回滚/输出链。

**Tech Stack：** 当前 Rust workspace、CUDA C++ kernels、现有 PTX/registry/build 路径；CPU oracle 使用 Python 标准库。GPU 的参考 top-p 实现允许使用与当前工具链兼容的 CUDA/CUB 原语，版本须锁定。本文不要求引入 vLLM、Triton、TileLang、Mirage 或新的服务调度框架。

**Spec：** 继承现行 `07_tasks.md`、`05_validation.md`、T45 状态合同和旧 Atomic `07_speculation.md` 的概率合同；新增的是当前实现的接口、索引、随机数和验收细节。[L01][L04][L05]

**Review focus：** 真实 q、目标分布处理顺序、预测位置索引、图捕获后的配置生效、拒绝后状态、全词表 residual、无效诊断行、完整请求成本、既有失败记录是否被保留。

---

## 1. 基线与证据边界

### 1.1 本次冻结的版本

| 对象 | 固定身份 | 用途 |
|---|---|---|
| 当前引擎 | `b0f65b06828d5896813c95e42af377b73445927f` | 所有代码落点和“已实现”判断 |
| CodexGame / 4090-report | `e07dcc95dccf711d3088005c89a3d417238b8999`，lab v3.0.29 | 任务状态、当前范围、原始实验记录 |
| CIRU Unbound HF | `632ca1b516915e394fb7abfd4f4f57b62fcfb5af` | 用户链接对应发布物 |
| CIRU Official HF | `4913b5a716fca927b1491c96d1ca183d3271c764` | 对照发布物及公共运行时 overlay |
| Inkling DFlash2 HF | `4f9088ea66c21f2b99ed657d1941c306b03e84d2` | selector 结构、真实词表与 softcap 语义 |
| CIRU 基础容器 index | `sha256:c2dc759f5984f69c1e2418c6af7c26eb756f5ed2a8934c768ae1253645d1449e` | 避免用当前 vLLM main 猜测发布时行为 |
| 镜像内 vLLM wheel | `vllm-0.1.dev25855+g7cb5dae22.cu130-cp38-abi3-linux_x86_64.whl` | 从固定层提取的实际实现 |

引擎和计划提交分别发生于上海时间 2026-11-29 05:10:46、05:11:50；文件中“20261128”的历史命名不意味着它比本报告另查到的 head 更晚。复核时两个分支 head 未移动。后续执行若更新 head，必须更新状态差分，不能机械套用本文的“尚未实现”。[E01][L01]

### 1.2 实际做了哪些核对

- 读取当前引擎的 63 个关键文本文件，覆盖 loader、模型、draft、CUDA kernels、API、graph、测试和硬件报告。
- 读取 CodexGame 的 35 个核心计划/证据文件，并读取已有量化、Gemini、Unsloth、Mirage/TileLang/Basalt、GN data movement、DCA、词表压缩和循环深度补充文档。
- 对 CIRU 下载范围内、被 manifest 覆盖的 58 个文件做 hash 验证；Official/Unbound 的 20 个 overlay 文件逐字节相同。
- 下载固定镜像中的 vLLM 安装层并校验 SHA256，提取 3,895 个 Python 文件，以实际基座和 overlay diff 区分继承能力与新增能力。
- 独立复核并运行随附 CPU 概率 oracle；增加会失败的负控制，防止“测试通过”只是重复实现自身。

**没有做：** 下载模型权重、验证整套权重字节、在用户 4090 上运行模型、复测作者 benchmark、修改引擎仓库、更新既有任务表或提交代码。58 个文件的校验不能表达成“整套模型已完成完整性与精度验证”。详细 hash 与来源链见包内 `SOURCE_INDEX.md` 和 `source_lock.json`。

### 1.3 证据如何使用

| 类型 | 本文写法 | 可以支撑什么 |
|---|---|---|
| 本次读取的源码 | “源码显示”“当前实现” | 控制流、buffer、接口、分支条件 |
| 仓库作者的原始记录 | “仓库记录”“作者测得” | 指定配置下已有结果；不代表本次复测 |
| 已有计划 | “已规划”“待验证”“DEFERRED” | 任务归属与下一步；不当作实现证据 |
| 本次 CPU oracle | “CPU 数学检查通过” | 小词表/理想概率构造及特定负控 |
| 本文推导 | “推导”“建议阈值”“待测假说” | 新设计、停止条件、实施优先级 |

来源冲突时，以固定 head 的实际代码和最新任务执行记录为先；旧 README、早期补充文档、宣传数字不能覆盖它们。LAQ/LAMP/LAMED 等只在部分历史上下文中出现的题目，不因没有找到全文就宣称“从未计划”；本文不依赖这种缺失去制造新颖性。

---

## 2. 对上一轮方案的必要纠正

以下修正影响实际实现和预算，必须作为新方案的前提，而不是在旧建议上继续叠加。

| 原先容易误导的判断 | 本次核实后的准确结论 | 对后续方案的影响 |
|---|---|---|
| L0–19 循环、L20–23 coda | Prelude L0–5 一次，core L6–17 三次，coda L18–23 一次，共 48 visits；L0–19/L20–23 是专家权重量化边界 | 不能按权重格式边界推导 loop/cache 布局；coda 的 L18–19 仍为 NVFP4 |
| power-of-2 NVFP4 KV 表示 2 的幂 scale | 实际指 64-byte payload stride；scale 为普通 E4M3 | 不再提出基于该误读的 Po2 exponent 快路径 |
| KV4 将 FP8 占用减半 | D=128 时每个 K 或 V 为 64B payload +8B scale=72B；相对 FP8 的 128B 保留 56.25%，节约 43.75% | 不把 payload 位宽比当真实 KV 或总显存比 |
| Coda exhaustive search 是全局最优量化 | 固定 outer scale 下，对每 16 元素组搜索 21 个邻近 E4M3 code；目标为权重 SSE | 不是 activation-aware 或全局联合最优；不自动优于当前资产 |
| 8-bit dense 全程没有激活量化误差 | 小 M≤16 为 W8A16；大 M>16 动态激活量化为 W8A8 | 不能把小 batch 的数值结论延伸到 prefill |
| head/attention/draft 改 8-bit 可再省一半 | 当前这些已经为 Q8_0 | 删除重复收益预算；K7 已有否决，prefill 归 K13 |
| 概率接受和整轮图是 CIRU 从零新增 | 大部分 DFlash2 walk、q cache、rejection sampler 和 graph metadata 继承固定 vLLM；overlay 只增加若干硬件和语义适配 | 正确归因，抽取必要合同，不整套移植运行时 |
| 把 CIRU 5090 数字直接当 4090 目标 | 工作负载、并发、权重、输出 token 数和 offload 条件均不一致 | 撤掉 250–300 tok/s 的无依据承诺；所有目标改为本机配对净收益 |
| context-1m 说明 1M 下完整堆栈已验证 | 该 profile 关闭 DFlash2 和 vision；发布的 needle 约 93K/186.5K | 维持用户已定 200K 上限；不重开容量路线 |
| fidelity 证明整体精度几乎不变 | 发布的是 1,174 位置的 Top-20 KL 等摘要，不能覆盖完整词表/长生成/所有任务 | 正式质量门沿用本项目全词表与任务验证 |

上述事实来自实际源码、配置与 benchmark JSON；量化比例为按发布布局计算的推导。[E02][E03][C01][C02][C03]

### 2.1 当前模型的层、visit、cache slot

| 执行阶段 | 物理层 | 时间顺序 visit | cache slot |
|---|---|---|---|
| Prelude | 0–5 | 0–5 | 0–5 |
| Core pass 0 | 6–17 | 6–17 | 6–17 |
| Core pass 1 | 6–17 | 18–29 | 24–35 |
| Core pass 2 | 6–17 | 30–41 | 36–47 |
| Coda | 18–23 | 42–47 | 18–23 |

共 48 个独立状态 slot，8 个 global，40 个 SWA。权重按物理层共享，KV/conv 不能因此跨 pass 共享。global 的 slot 编号集合和 visit 编号集合碰巧相同，也不能混用其语义。当前模型固定三遍；减少 pass 改变目标模型，不归入精确引擎加速。[E02]

---

## 3. 与既有计划合并后的排重台账

### 3.1 完成项：复用，不再计为本方案待做

| 现有项 | 已完成的范围 | 必须保留的边界 |
|---|---|---|
| Native checkpoint loader | BF16 dense/head→Q8_0，NVFP4 repack，MXFP8 tail→Q8_0 | native 导入不等于 native MXFP8 执行；ignored parity test 本次未跑 |
| T17 | 长上下文和 target SWA ring | 不把旧“8K 上限”当现状 |
| T21 | 每 k 图、接受率、成本、plain 候选与 adaptive policy | 不是新发明 adaptive k；现有统计须按新 sampler mode 隔离 |
| T43 | DSpark、DFlash2、按上下文阈值双 draft | 已有 4096 阈值；不重复移植 DFlash2，不泛化为任意中途免费切换 |
| T44 | FP8 global KV、200K 容量、长文检索与自一致 | PASS 是容量口径；160K–200K 无完整高精度 logits 参考 |
| T45 | decode 与 verify 第 0 行对齐、greedy SHA 回归 | greedy SHA 不是所有行完整概率分布等价的证明 |
| T46 | top-2048+tail teacher 缓存与筛选工具 | KL 是 full-vocab KL 下界；禁止拿它作为采样 p/q |
| T41 | NPZ/位置/缺件/退出码判定器与负控制修复 | 复用，不再造一套“新验证平台” |
| T48 | thinking 配置和两个 content 通道的单测 | 未覆盖端到端/tokenize 的部分仍按原任务记录 |
| K18 step 1 | FP8 attention GK8 合入 | GK16 已测慢；真正多 query 共读仍是下一步 |

来源：[E03][E04][L01][L04]。

### 3.2 否决项与暂缓项：不靠改名重启

| 项目 | 原结论 | 本次处理及未来重开条件 |
|---|---|---|
| T26 DSpark shortlist | NO_BENEFIT；base head 约占一轮 4.8%，候选还增内存 | 不把 DFlash2 top-16 q ledger 说成重做整个 target/draft head shortlist；前者服务概率语义 |
| T27 coda prefill 裁剪 | NO_BENEFIT，理想 TTFT 上限约 2.2%–4.0% | 不重做该依赖裁剪；其他 coda 课题按原任务另判 |
| T28 64-token 全局稀疏 | NO_BENEFIT；安全阈值下未产生有效裁剪 | 不改叫“CIRU 式稀疏 KV”重开 |
| T34 浅循环自推测 | NO_BENEFIT，成本不胜当前 draft | T45 修正数值一致性不自动推翻成本结论 |
| K7 Q8_0→FP8 | 明确不做，字节收益小、误差更大 | 不因 SM89 支持 FP8 Tensor Core 就推导端到端收益 |
| Draft head FP4 | 已测不快且接受率下降 | 无新瓶颈证据不重跑 |
| T30 device 多轮生成 | DEFERRED，已测 host 暴露约 0.3% | 先有新的主机成本 profile；C1/C2 继续单轮图 |
| K17 persistent MoE | DEFERRED，依赖 K14 后边界成本 | 不为本次采样建立 persistent scheduler |
| T31 / KV4 / 大于 200K | 当前范围不做 | 只有容量需求明确变更才恢复，本文不安排实验 |
| T33 / T35 深度策略 | 部分 DEFERRED/门未过 | 留在机制研究线，不算当前可靠吞吐优化 |
| K12 原 fragment-major | 原候选无净益 | 不因借用新编译器重新扫描相同布局 |

来源：[L01][L02][L03]。这些门也适用于因 CIRU 引出的近义候选；必须指出“哪条机制变了、旧失败为何不再适用”，否则直接复用旧结论。

### 3.3 尚未完成的既有计划：本文如何接入

| 现有计划 | 本文新增的具体内容 | 归属方式 |
|---|---|---|
| Atomic §4–§8 精确投机采样；当前 engineering log 的 T>0 欠账 | 当前 Rust API→Session→CUDA 的 C1/C2 实施、位置/RNG/ledger ABI | CR-01/02/03 是落实补充，不宣称首次提出概率校正 |
| K18 多 query KV 共读 + K15 merge | 在原四臂实验上增加完整分布和所有有效 verify 行的检查 | 仍登记 K18，不另建“CIRU attention” |
| K13 F32 GEMM / INT8 prefill | 明确 CIRU 的 W8A16/W8A8 分界；任何激活改动走有损身份及原质量门 | 优先验证已写但关闭的 F32 step0；不另立 FP8 大项目 |
| K14 MoE 链融合 | 复用采样用的全分布回归，防止相同 argmax 掩盖小概率变化 | 不扩成 persistent runtime |
| T47 专家裁剪 | 保持有损候选身份，采样只对其自己的 p 精确 | 不把“精确 sampling”误写成“裁剪模型等价原模型” |
| T49 角色/通道 KL、CE | 按 prompt/thinking/final/tool 对新 sampler 的 target 分布诊断分层 | 直接复用既定标注轨迹与工具，不重复设计 |
| T21/T43 成本模型与双 draft | 增加 sampler mode/T/top_p/上下文维度，固定配置先测 | CR-05 补统计与选择条件，不发明另一套策略系统 |
| Gemini W4A8 / scale / overflow | 记录 CIRU 真实局部 scale 算法及其不适用处 | 保留旧候选依赖；本轮不新增 GPU 试验 |

### 3.4 已有补充文档的优先关系

量化/上下文评估和实施文档中的早期 KV8、新权重、512K 候选，被较新的 200K 决定及 T44/K18 执行记录收束。GN、Mirage/TileLang/Basalt 与既有 K12–K18 的重叠部分不重复立项，GN 的窄数据搬运候选仍保留其独立准入条件；DCA/LoopKV、循环压缩词表、Adaptive Loop 中的方案必须保留原入门门槛。Unsloth 补充的实际落点是 T48/T49，不能又把通道支持记成新成果。对相同接口只维护一份验收和一份 raw evidence，防止多份计划各自报一次收益。[L01][L03][L06][L07][L08][L11][L12][L13][L14]

同名文档也不自动等于同版本：本次取得的Adaptive Loop旧副本与固定CodexGame版本有差异，后者多出§16现场核对与执行编排；任务判断以较新仓库版本为准。来源锁分别记录原始hash，末尾LF差异也与内容差异分开处理。

---

## 4. CIRU 源码中真正可迁移的内容

### 4.1 基础运行时与 overlay 分开看

固定容器内 vLLM 已经提供 DFlash2 sequential walk、proposal cache、标准 rejection sampling、graph metadata 更新。CIRU overlay 的主要差分为：

| 文件/位置 | 相对固定基座的主要增量 | 对本项目的判断 |
|---|---|---|
| `dflash/speculator.py` | +21/-2；跳过窗口外且无有效 slot 的部分 prefill context KV 工作 | 是局部工作量裁剪；先与当前 ring/window 边界核对，不直接移植另一运行时 |
| `dflash/utils.py` | +2；共享 target `embed_norm` | 作为数值语义核对项；不能只共享 embedding 权重就默认相同 |
| `flash_attn.py` / `flashinfer.py` | SM120 KV write 改路 | SM120 适配，不是 SM89 开箱可用算子 |
| `qwen3_dflash2.py` | +92/-7；SM120 norm/SiLU、INT8、有效词表、post-correction softcap、embed norm | 条件 q 的计算顺序和有效词表是可直接迁移的合同 |

因此本文借鉴其数据合同和最低必要算子，不移植整套 Python/vLLM。若复制实际代码，保留适用 Apache-2.0 头及 NOTICE；算法归因包含上游 vLLM 与 speculative decoding 原论文。[C01][C02][C04][R01]

### 4.2 DFlash2 的 q 不是一个 confidence 数字

该 drafter 使用 block size 8，即最多 7 个 draft；selector 的 top-k 为 16，rank 为 256，softcap 为 30，位置校正后的分数再 softcap。其小模型有 5 层，窗口为 2048。候选之间的条件关系由实际采中的上一候选决定。[C03][C04]

对第 i 个草稿位置，先得到候选集合 S_i；给定实际前驱 y_(i−1)，计算：

~~~text
score_i(c) = unary_i(c) + pairwise_i(c, y_(i-1))
z_i(c)     = 30 * tanh(score_i(c) / 30)
q_i(c)     = softmax(z_i(c) / T_d), c in S_i
q_i(x)     = 0, x not in S_i
~~~

这里的 pairwise 对应真实 pred/succ/gate 运算；第一个位置的前驱按模型定义取当前 anchor。必须先算 unary+pairwise，再 softcap。不能把两者分别 softcap 后相加，也不能拿没有前驱校正的 unary 当 q。

需要保存的是**实际被用来抽样的完整条件行**。上游在候选外填 `-inf`，缓存稠密分布；当前 Rust 引擎可以只存 16 个候选的 ID/分数/概率与元数据。省的是 q 的表示，target p 和 residual 仍须覆盖完整有效词表。

### 4.3 量化算法：保留准确描述，暂不立实施项目

**Coda 局部搜索。** 输入来自发布的 MXFP8 解码值，不是最初 BF16 权重。按 projection/expert 固定 outer scale，取 `max_abs/(6*448)` 并 clamp 最小值1e-6；每组 16 个值以初始 E4M3 code c0 为中心检查 `c0 + [-4..16]`，clamp 到合法范围后按权重 SSE 选择，E2M1 使用 RTNE，偶数元素位于 low nibble。它没有联合搜索 outer scale，没有 activation 权重，也不保证原始 BF16 最优。当前 200K 目标已满足，这个换资产实验不进入主路线。[C06]

**NVFP4 KV。** 每 16 元素比较 `amax/6` 与 `amax/4` 两种 E4M3 scale，按 MAE 选；outer=1，payload/scales 分存。它与 coda 的 21 候选/SSE 是不同算法。原生 E2M1 指令、SM120 guard 与特定打包 stride 不能直接套到 SM89。更关键的是，这条路线当前已由用户范围决定暂缓。[C08][L03]

**小/大 batch dense。** M≤16 的 INT8 权重解码到 BF16；FP8 权重解码到 FP16，输入也转为 FP16，累加 FP32。M>16 使用动态激活 INT8/FP8 与相应矩阵接口。当前 Q8_0 已接近 1B/weight；本项目若要比较计算路径，必须对照现行 dp4a/mma3/K13，不能再次登记 BF16→8bit 的内存收益。[C07][C12][E03]

### 4.4 benchmark 的适用范围

作者公开 JSON 包含特定配置的汇总，但缺少足以完整复算的驱动/重复轮次/全部 prompt/逐请求 raw output。HumanEval+ 对照中并发、权重和 token 总数不同；C64 的大倍数还包含对手将 499 个专家与 global KV offload 到 host。单请求 prefill 对照仅约 1.03–1.05×。这些证据能说明该整套系统值得审查，不能直接证明某个 kernel 能在本机带来相同收益。[C01][C02]

本文所有速度门都以**当前 4090、同资产、同请求参数、同长度、同场景的配对测量**为准。Unbound/Prime 改变模型行为，放在另一资产身份下；如未来专门评估其质量，可独立建模型评测，不能替代引擎等价实验。

---

## 5. 当前引擎的真实接入点

### 5.1 API 到执行链

当前 `crates/api/src/lib.rs` 明确说明 `temperature`、`top_p`、`seed` 被接收但忽略。`Job` 只携带 prompt、max_tokens、stop_ids、use_draft、tx；`run_job` reset 后走 plain 或 spec。现行输出仍是 greedy。[E05]

`crates/sched` 和 `crates/kvcache` 尚有占位实现。不要把 sampler 写进未接入服务的 scheduler，然后把 API 语义判为完成。必须把 typed 参数贯穿到真实 `model::inkling::Session`。

### 5.2 可直接复用的缓冲区

| 对象 | 当前内容 | 新工作如何使用 |
|---|---|---|
| `Scratch.logits` | plain 的完整 target softcapped logits | 直接供 GPU categorical sampler 使用 |
| `Scratch.next` | 单个输出 token ID | plain sampler 输出位置 |
| `Spec.logits_all` | `(k+1) × vocab_padded` F32 target logits | C1/C2 不用再生成一个 target-head 矩阵 |
| `Spec.next_all` | 每一行 target argmax | C1 改写为每行 target 样本，复用原 accept |
| `Spec.out` / `info` | 本轮输出、接受长度、anchor/commit 元数据 | 保持 host 输出 ABI，新增状态用显式结构 |
| `Spec.base` | DSpark 裸 head 的 full-vocab logits | 不是最终 corrected q；不拿它做 C2 分母 |
| `DFlash2.cand_i/cand_v` | 每位置 16 个 ID 与 unary | C2 稀疏 ledger 的自然入口 |
| selector shared `sc[16]` | 当前实际前驱下修正分数 | C2 保存并从同一行采样 |
| `DFlash2.chance` | greedy winner 在 16 候选中的 softmax 概率 | 可作诊断 confidence；当前确定性提案的 q(d)=1 |

有效词表是 **200058**，矩阵 stride 是 **201024**，多出的 **966** 个 padding 行不能参与归一化、top-p、CDF 或 residual。target 的 softcap 已在 forward 中完成；sampler 不重复 softcap，也不把 temperature 移到 tanh 内。[E06][E07]

### 5.3 当前单轮图与不需要重写的部分

~~~text
target verify(k+1 rows)
  -> next_all
  -> accept
  -> conv_commit
  -> store_ctx
  -> generate next draft block
  -> existing one-round host readback / policy update
~~~

C1 只替换 `next_all` 的生产方式。C2 再替换接受/纠正的实现，并保留输出 ABI。现有 CUDA Graph、SWA ring、KV causal visibility、conv 事务和 host 单轮同步均继续使用。是否取消 host round trip 仍归 T30，不混入本次正确性工程。[E06][E08]

### 5.4 必须先修正的诊断可见性

`Session::spec_round_logits()` 当前按配置的 `sp.k+1` 读取，而 adaptive k 实际可能只执行 `kv+1` 行，尾行可能是旧值。新增分布测试前，诊断必须返回：`actual_row_count`、`round_base_pos`、`request_owner_epoch`、`proposal_epoch`、实际 draft 前缀和每行有效位。无效行不得用于 KL、接受率或回滚判定。

这是诊断接口的覆盖风险，不据此宣称当前 greedy serving 必然生成错误。修正它是 CR-00/04 的前置工作，不另立一个引擎重写项目。[E06]

快照时点也必须固定：在本轮 verify 输入被 accept/下一轮 draft 覆盖之前，保存本轮 anchor、实际输入前缀、kv、owner/epoch；C2 在旧 ledger 被复用前保存需要对拍的 q。诊断可以单独启用 device snapshot，不进入正式性能数据。轮后再读取当前 token、当前 ledger 或 `policy.update` 后的 cur，不能代表刚完成那轮的输入；actual_row_count 必须来自本次实际 kv+1。

---

## 6. C1：先用确定性草稿兑现精确目标采样

### 6.1 为什么它可以复用当前 accept

设草稿在某个真实前缀后确定地提出 d，因此 `q(x)=1[x=d]`；目标模型处理全部请求参数后得到 p。先抽一次 `Y~p`：

- 若 Y=d，接受草稿。
- 若 Y≠d，拒绝该位置并直接输出已经抽中的 Y。

接受概率为 p(d)，等于标准 `min(1,p(d)/q(d))`；拒绝时 Y 在非 d token 上的条件分布为 `p(x)/(1−p(d))`，正是归一化的 `[p−q]+`。这里不需要再抽一次未经条件化的 p；那样会重复给 d 概率质量。

对一个 k-token 草稿块，target 一次 verify 得到 k+1 行条件分布，在每行采样 `y_0…y_k`。将 `next_all` 写成这些样本，原 `astral_dsp_accept` 就能接受连续相等的草稿前缀；在首个不匹配处返回对应 y；若全匹配，返回最后一行 bonus。被丢弃的后缀采样不产生输出，也不改变已提交前缀。[E08][R01]

~~~text
# C1 伪代码，尚未实现
draft = deterministic_draft(anchor, k)
target_rows = verify([anchor] + draft)
sampled_next = sample_target_rows(target_rows, absolute_positions)
j = length_of_equal_prefix(draft, sampled_next[0:k])
emit(draft[0:j])
emit(sampled_next[j])
commit_target_inputs(anchor + draft[0:j])
next_anchor = sampled_next[j]
~~~

最后一行 `commit_target_inputs` 不包括新 anchor；下一轮才把它送入 target。C1 的目标是正确、低侵入、可测，不预设在高温度下仍有 greedy 的接受率。对高熵分布，确定性草稿的每步接受概率只有 p(d)，速度可能低于 plain。

### 6.2 首个输出与索引合同

**首个输出由 prefill head 采样并直接成为第一轮 anchor；round row i 采样的位置为 `s.pos_device+i+1`，不是 anchor 自身的位置。**

令一轮开始时 `s.pos=n`，`token[0]` 是位置 n 的 anchor，尚未送入 target；后续 `token[1..k]` 为草稿。

| 对象/事件 | 精确索引 |
|---|---|
| Verify 输入 row i | token[i]，绝对位置 n+i |
| Target logits row i | 预测位置 n+i+1 |
| C1 target RNG event | seed + TARGET 域 + 绝对位置 n+i+1 |
| 接受 j 个草稿 | token[1..j] 等于 sampled_next[0..j−1] |
| 新纠正 token/bonus | sampled_next[j]，绝对位置 n+j+1 |
| Conv 提交 | row 0..j，共 j+1 个输入，即 anchor + j 个草稿 |
| 下一轮位置 | n+j+1 |
| 下一轮 anchor | sampled_next[j]；此 token 自身的 target KV/conv 还未产生 |

对新的请求，reset 后 prefill P 个 prompt token，首个输出位置为 P；一般接口以 prefill 后的绝对位置为准，不把位置永久绑定到 `prompt.len()`。

源码的 `spec_begin_as_is` 先调用 prefill 得到 first anchor，再生成其后的 draft 并返回 anchor；只需要让 prefill 的最后一行 head 使用新 sampler。首个 round 从位置 P 的 anchor 开始，row0 预测 P+1，不额外采 P。prefill 中间 chunk 产生但未使用的样本，在位置型无状态 RNG 下不消耗后续随机序列。[E06][E08]

### 6.3 对目标分布 p 的统一定义

第一版支持 `temperature`、`top_p`、`seed` 和已有 stop 处理。顺序固定为：

1. 当前 target forward/head 生成 logits。
2. 复用当前 target softcap，且只执行一次。
3. 排除 padding 和明确的无效 token；不得把 head stride 当有效词表。
4. T=0 使用原 greedy 选择与相同 tie-break。
5. T>0 将 softcapped logits 除以 temperature。
6. 按稳定规则生成 nucleus；在留下的有效 token 上重新归一化。
7. 用规定 RNG 事件进行 categorical 采样。

top_p=1 时完整有效词表参与；top_p<1 时以已完成 softcap 和 temperature 处理的固定精度 logit 为 key，降序排列，key 相等时 token ID 升序。使用对应完整 softmax 概率累计质量，保留首次达到阈值的 token，至少一个。不要先把概率舍入后再按概率排序，否则不同 logit 可能被错误并成同一个 tie。归一化和 CDF 的数值顺序必须固定。

第一版不添加 grammar、repetition/frequency/presence penalties 或新的 logit processors。对已被 API 识别但尚未实现、且会改变分布的非默认请求参数，返回明确的 400，不继续静默忽略。不影响分布的 metadata 字段不因此全部拒绝。

### 6.4 API 默认值及兼容策略

以下是本方案的**实施选择**，不是声称旧 API 规格已有这些语义：

| 参数 | 处理 |
|---|---|
| 未提供/null temperature | 采用 0，保持当前实际 greedy 行为；同步修正旧规格中 temperature=1 的未兑现描述 |
| temperature=0 | 原 greedy 路径 |
| temperature>0 | 必须有限，使用真实采样；不默默 clamp 成其他值 |
| top_p 未提供/null | 1 |
| top_p 显式值 | 有限且 0<top_p≤1；T=0 时其作用为无，文档明确 |
| seed 显式值 | 非负 u64，越界/小数/不合法值拒绝；相同请求与固定执行模式可复现 |
| seed 未提供 | host 每请求从系统随机源生成一次，内部记录实际 seed 供复现实验 |
| max_tokens/stop/EOS | 保留现有对外截断语义；新测试覆盖投机块中途终止 |

同时更新 API 文档、示例与兼容说明，不能代码生效后仍保留“accepted and ignored”。T=0 结果与性能仍受原 G2/G3 保护。

### 6.5 同 seed 应该承诺到哪一层

首先区分必要条件与强化条件：**同一真实前缀下 verify 与 plain 使用同一目标分布 p，是相对同一 target 宣称分布精确的必要前提。** 如果只能证明 p 接近或 argmax 相同，就只能报告相对 plain 的有界数值近似，不能因为每行都从自己的 p 抽样就称为对 plain 精确。CDF 排序和 RNG 的一致性才是进一步获得同 seed 逐 token 一致的条件。

随后分三个等级记录，避免混淆：

1. **固定配置可复现：** 同资产、请求、seed、运行模式和数值路径，重置后序列相同；这是首版必需。
2. **C1 路径耦合等价：** 若每个真实前缀下的完整 p、排序/CDF、绝对位置 RNG 均一致，则 plain、不同 k、不同 draft 分组可以逐 token 相同。它是更强的附加门；greedy SHA 不能代替这些前提。
3. **C2 分布等价：** C2 使用额外 draft/accept/recovery 事件，只承诺分布语义；不把与 plain 或其他 k 的同 seed 序列一致作为必要条件。

工程上禁止策略按未提交 RNG 挑 seed、重采、改输出停止条件或改 p。仅只读查看纯位置 RNG、且仍使用同一位置的目标 draw，不会单独破坏 C1 的逐路径论证；不把“禁止窥看”误写成这个定理的必要独立性假设。实现仍不提供此类策略接口，保持事件含义简单。

---

## 7. GPU sampler、随机事件与图接口

### 7.1 文件落点与最小改动

下表的“新增”路径和符号是待实现建议，当前仓库不存在；执行者先核对最新 head，再按实际 module 导出方式接入。

| 文件 | 修改内容 | 依赖/出口 |
|---|---|---|
| 新增 `crates/core/src/sampling.rs`；修改 core/lib | 纯 Rust `SamplingConfig`、校验、`SelectionMode`，无 GPU 依赖 | host 参数单测 |
| `crates/api/src/lib.rs` | 解析参数，拒绝不支持的分布参数，把配置传给 Job | API→Job 测试，不只测 parser |
| `crates/api/src/engine.rs` | Job 增配置；每请求调用明确的 begin_request；记录实际 seed | 参数到达模型、请求间不串状态 |
| 新增 `crates/model/src/sampling.rs`；修改 model/lib | device 配置、workspace、模式图生命周期、状态 epoch | stable pointer/stream 依赖测试 |
| 新增 `crates/kernels-src/cu/sampling.cu` | softmax/CDF、nucleus reference、RNG、C2 residual kernels | CPU/GPU 小词表和真实词表验证 |
| 新增 `crates/kernels/src/sampling.rs` | 类型化 launch ABI，校验 rows/stride/vocab | 与现有 registry 注册方式一致 |
| `crates/kernels-src/build.rs` 与 lib | 编译/注册 sampling module；固定所用 CUDA/CUB | SM89 编译、符号测试 |
| `crates/model/src/inkling.rs` | 在两条 head 分支接 sampler；Session 请求初始化；诊断有效行 | C1 接入与状态事务 |
| `crates/model/src/dflash2.rs`；`cu/dspark.cu` | 仅 C2 阶段新增 corrected-q ledger 与随机 selector | 不提前为 C1 增 q 矩阵 |
| lab `tools/ciru_sampling/`（新增） | 薄测试/运行入口，调用既有判定/配对统计 | 复用 T41/T46/T49，不另建平台 |

### 7.2 核心 launch ABI

建议的逻辑 ABI 如下；正式 Rust/CUDA 结构须分别明确 `repr(C)`、字段宽度、对齐和静态 size/offset 断言，不直接把普通 Rust enum 当 device struct。

~~~text
sample_rows(
    logits_f32,             # 已完成 target softcap
    stride=201024,
    vocab=200058,
    rows,                   # 实际有效行数
    pos_device,             # 指向 s.pos；在 accept 更新前读取
    first_output_offset,
    sampling_config_device,
    workspace,
    out_token_ids,
    status_device
)

absolute_output_position(row) = pos_device[0] + first_output_offset + row
~~~

两条现有 head 分支的接法：

| 分支 | rows | first_output_offset | 输出 buffer |
|---|---:|---:|---|
| Verify `io.all=Some` | ntok=kv+1 | 1 | `Spec.next_all` |
| Plain step 最后一行 | 1 | ntok=1 | `Scratch.next` |
| Prefill chunk 最后一行 | 1 | 本 chunk 的 ntok | `Scratch.next` |

不要读 `forward` 的 host `pos0` 来生成随机 key；round capture 中该参数可能直接为 0，它不是动态 token 位置。`first_output_offset` 随 shape 固定是合法的，绝对位置必须从 device state 动态读取。[E06]

`SpecIo` 已有 `feats/taps/hist/hist_rows/all/argmax`。C1 不必向它塞 q 或 RNG counter；`all` 已提供输入输出。可保留 `argmax` 为 greedy 实现细节，目标 sampling state 经 `Scratch` 或显式参数传入 forward，不能只存 Session 而让 head 访问不到。

### 7.3 图模式：保持现有 greedy 图，按需捕获 sampling 图

**采用明确的模式图，而不是在 capture 时用 host temperature 分支后期望修改 device buffer 改变拓扑。**

- `Greedy`：沿用当前图和 argmax kernels，默认不新增逐行排序/RNG 工作。
- `CategoricalFull`：T>0、top_p=1 的 sampler 图。
- `CategoricalNucleus`：T>0、top_p<1 的参考 nucleus 图。

图 identity 还必须包含算法维度：round key 至少为 `(AlgorithmMode, SelectionMode, k)`，其中 AlgorithmMode 区分原 greedy spec、C1Delta、C2Sparse16；draft 类型仍由现有两套 Spec 所有权区分。first-draft 图也必须按 ProposalMode 区分确定性 selector 与 stochastic sparse-16 selector，不能继续用当前单个 `Spec.first` 同时代表二者。C2 仅用于 T>0；T=0 使用原 greedy 路径。

`temperature/top_p/seed` 等数值保存在 device 配置中，不为每个浮点值捕获一张图；算法/mode切换必须选对应图，不是只改参数。可缓存这些明确变体，实际显存计入预算。若缓存失效，先同步，再销毁相关 first/round 图，之后才释放或重建其 buffer。

最小配置/状态 buffer 在 Session 构造及首次图捕获前分配。较大的 sampling workspace 可在首次使用随机模式前分配，再捕获引用它的采样图；纯 greedy 请求不因此预留大排序工作区。所有引用该 workspace 的图存活时地址不可改变；扩容须销毁相关图再分配/重捕获。两套 draft 共用同一个 target sampling state，避免切换 drafter 后读到旧 seed。

prefill 使用 `eager_stream`，decode/spec 使用 `stream`。请求配置上传须通过 event dependency 或一次请求级同步，对两条流都建立 happens-before；不能只向 decode stream 异步上传后马上从 prefill stream 读取。每行采样禁止追加 host 同步，主机仍按既有一轮读取输出。

### 7.4 Counter-based RNG 方案

建议生产实现采用固定版本的 Philox4x32-10，并为 CPU/GPU 实现建立相同 known-answer 测试。随附 toy oracle 使用 SHA256 生成位置随机数，只验证逻辑；不能原样当作 GPU RNG 实现。[R02]

提议的事件编码：

~~~text
key = (seed_low32, seed_high32)
counter = (
    output_position_low32,
    output_position_high32,
    proposal_epoch_u32,
    (domain_u8 << 24) | draw_index_u24
)

domain: TARGET=1, DRAFT=2, ACCEPT=3, RESIDUAL=4, BONUS=5
~~~

约束：

- C1 的所有 target 样本，包括 mismatch correction 和 bonus，都使用 **TARGET 域、proposal_epoch=0、该绝对预测位置**；不得因结果被称为 bonus 就换域。
- C2 draft/accept/recovery/bonus 分域；proposal epoch 在 device 上维护，请求初始化为0，在 first/new-draft 图生成新 ledger 前恰好递增一次。拒绝不回拨，capture不递增。epoch 或 draw_index 溢出显式报错，不 wrap 后复用事件。
- 首版固定唯一映射：`counter.word3=(domain<<24)|draw_index`，每个 counter **始终取 Philox 输出 lane0**；draw_index 范围0..2^24−1。若未来要利用四个lane，另立版本，明确block=`draw_id//4`、lane=`draw_id%4`，不能混用。Gumbel向量每个候选有独立draw_index，普通categorical每行使用约定的draw_index=0。
- 显式 seed 的请求从规定初态开始，产生可复现实验。用于防止旧 buffer 的 `request_owner_epoch` 是所有权标识，**不混入显式 seed 的数学随机 key**。
- 图捕获不执行随机事件；warmup 使用独立测试状态，真正请求开始时重新初始化。当前 `reset` 只清 conv/pos，不能靠它隐含清掉未实现的采样状态。
- 保留 T21 cost 统计与请求级 RNG 两种不同生命周期。为了复现实验明确固定 policy warmup；不要把性能统计与随机流一起清或一起保留。

将整数映射成 uniform 的规则固定在源码和测试里。例如优先用 FP64/精确可表示的 `(u32+0.5)/2^32` 并保持所需精度；若生产路径改 FP32，须明确端点和截断规则。不能把可能舍入到 1 的值直接交给假定 `[0,1)` 的 CDF 搜索。有限随机精度意味着实际离散概率存在量化，验证时使用实际整数规则的 reference。

### 7.5 Target sampler 的两档实现

**top_p=1：** 固定每行分块与归约树，先求 max，再求 exp/sum，最后按固定 token 顺序构造/搜索 CDF。归约分块只由词表和既定 kernel 版本决定，不能随 k/行号改变。FP32 主计算、FP64 CPU reference；任何 NaN/非法 all-masked/无法归一化必须返回设备状态码，由现有轮末同步报错。禁止“失败就选 0”掩盖错误。

**top_p<1：** 第一版选择正确性优先的完整有效词表 GPU 排序/CDF 路径。排序key统一使用第6.3节规定的处理后logit，降序，key相同时token ID升序；用对应softmax概率确定累计质量。可用key显式编码tie-break，而非依赖不保证稳定的排序。workspace在capture前预分配。先核验完整排序成本，再考虑有证书的selection优化。

不能为加速把 target 截成 16/2048 候选；只有达到 nucleus 阈值的可证明候选截断才等价。CIRU DFlash 的 top-16 是 proposal 支持集，T46 的 top-2048 是诊断压缩，两者都不是 target 完整分布。

### 7.6 有限精度与“精确”验收

理想证明依赖 p 与 q；GPU实现要区分存储的softmax数值 `p_fp/q_fp`，以及有限整数RNG/CDF实际诱导的 `p_eff/q_eff`。ledger与selector用同一份归一化定义是必要条件，**不是有限精度严格无偏的充分条件**；CDF区间量化、接受阈值离散化、residual归一化也进入误差预算。本文不扩成全整数精确采样项目，首版如存在这些偏差须量化报告，不能把理想定理当逐bit保证。正式报告同时给出：

- 解析/枚举层的质量守恒。
- GPU 相对 float64 reference 的概率误差及总变差距离 TV。
- RNG/CDF 整数实现带来的可解释离散误差。
- 状态/图重放和真实模型任务质量。

只有 CPU 枚举 PASS 时，状态写“算法 oracle PASS”，不写“4090 精确采样已完成”。对真实 full-vocab 数值无法达到预冻结门时停在实验开关，不默默降级“精确”的定义。

### 7.7 错误状态：本轮不输出，终止请求并复位

首版采用明确的 fail-request 合同，不提供未证明的重采fallback。设置独立于ledger的请求级 `SamplingStatus`，包含sticky first-error code、出错position/row/epoch；只有 `begin_request` 清零。下一轮draft或ledger初始化不得覆盖该错误。

sampler出错时仍写入合法token占位值和有界元数据，禁止未初始化ID驱动embedding索引。随机图中的accept/conv_commit/store_ctx/随机selector必须检查sticky status：错误时不推进有效提交，out.count=0，后续会使用的token/位置保持合法。已经发出的普通计算或范围内KV写入可以完成，但整个失败请求的状态随后作废。greedy旧图可保持不带该分支的实现。

host在现有同步点先查status，再读取/使用out、推进host pos、更新stats/policy或emit。必须在当前`spec_next`的`count.max(1)`之前检查，不能把错误的0个输出夹成1个旧token。prefill每个chunk在store_ctx/位置推进前检查；plain step在host pos++前检查。流式请求若前面已输出有效token，不回溯撤销；错误轮不输出替代token，按服务错误协议结束。所有关联stream完成后复位Session，再允许下一请求。

在每个失败节点注入故障，验证不越界、不emit旧token、错误不被后续ledger清除、下一个请求可重现。该处理是内存/事务安全措施，不是概率恢复算法。[E05][E06]

---

## 8. C2：真实条件 q、标准概率接受与全词表残差

### 8.1 准入条件

C2 是条件分支，不是必须完成才能交付 C1 的大工程。全部满足才进入 GPU 实现：

1. C1/plain sampling 参数、完整 p、RNG 和状态门通过。
2. C1 测到接受率不足或 draft 选择空间，而非 target sampler 本身占用失控。
3. teacher-forced 轨迹上，DFlash2 的实际条件 sparse-16 q 相对确定性 q 有足够 overlap 改善；记录真实前驱，不重用错误前驱的行。
4. 以实测 verify/draft/sampling/rollback 成本估算后，候选的 tokens/round 增益仍超过新增成本。模型只是准入筛选，不替代 end-to-end 结果。

如果 sampler/top-p 排序本身太贵，先修 CR-01/02 的实现，不把成本缺口转嫁给新草稿算法。如果稀疏提案覆盖不足，记录 NO_BENEFIT，不自动升级 full-vocab DSpark、增加模型或重训。

### 8.2 SparseProposalLedger

建议按最大 k 分配，初始仅 DFlash2 使用：

~~~text
SparseProposalLedger {
  request_owner_epoch,
  proposal_epoch,
  anchor_position,
  valid_rows,
  candidate_count,          # 第一版固定16
  sampler_version,
  draft_temperature,
  candidate_ids[k][16],
  corrected_scores[k][16], # 调试/一致性；可后续决定是否保留
  probabilities[k][16],    # 实际用于抽样的同一归一化定义
  proposed_token[k],
  actual_predecessor[k],
  status
}
~~~

`actual_predecessor` 第一版可保留为轻量诊断，便于证明条件索引正确。候选 ID 必须唯一且属于真实词表。`q(proposed_token)>0` 是不变量；采中了 q=0 不属于可恢复的普通拒绝，应作为实现错误终止该请求并保留诊断。

修改 selector，使它在 shared memory 得到真实 corrected scores 后，从同一行 q 抽样、写出完整稀疏概率，并以本次实际样本继续下一位置的 pairwise walk。不能先用 greedy 前驱计算全部行，最后才把输出随机化。

目标 top_p 与 draft top_p 无须相同。第一版可明确令 draft 使用 sparse-16 softmax、仅共享 temperature；target 使用请求的 top_p。标准算法允许不同 q，前提是账本准确描述真实提案。不要为了“参数看起来相同”后补一个并未参与实际提案的 q 处理器。

### 8.3 接受、首拒与 bonus

统一采用0-based索引：target verify row i 的处理后分布为 p_i，i=0..k；草稿 d_i 与条件提案 q_i 对应 i=0..k−1。对真实已接受前缀：

~~~text
a_i = min(1, p_i(d_i) / q_i(d_i))
U_accept_i < a_i  -> accept
first rejection  -> sample r_i(x) ∝ max(p_i(x) - q_i(x), 0)
all accepted     -> sample bonus from p_k
~~~

C2新增明确的 `prepare_target_rows`：输入softcapped logits和请求参数，输出按token ID索引的规范化F32概率buffer；nucleus外及padding处概率为0。逻辑视图携带`vocab/stride/valid_rows/base_output_pos/request_owner_epoch/proposal_epoch`。首版为最多8行独立分配约6.135MiB，不覆盖`Spec.logits_all`，保留诊断接口的logits语义；后续复用内存要另测。

此buffer从verify后的分布准备完成一直有效到accept/residual/bonus消费结束；p(d)、residual与bonus全部读取同一份处理结果。不能从next_all推回p，也不能对raw softcapped logits直接减q。C1仍可只输出next_all，不必提前新增这份常驻buffer。

接入分四个固定图内阶段：prepare_target_rows；计算p(d)/q(d)并找到首拒j；按j构造一次全词表residual或从p_k采bonus；写出原accept ABI的out/info/anchor/pos。C2不先无条件抽所有target行再重算另一版p。随后 `conv_commit → store_ctx → draft` 顺序继续使用。j在device上选择，不为得到首拒行把logits拷回host。所有阶段服从第7.7节sticky-error合同。

即使 q 只有 16 项，残差也必须扫 **全部 200058 个有效 token**。候选集外 q(x)=0，所以 residual 那里就是 p(x)。第一版采用全词表正差累加确定归一化常数；`1−sum(min(p,q))` 在分布极近时可能消减失精度，不作为唯一实现。

如果 `p=q`，拒绝事件概率为零，不应进入残差路径；如果浮点误差导致“已发生拒绝但residual为空”，首版记录数值错误并终止请求，不产生替代样本。调试路径记录该行p/q/事件与总质量。未来任何恢复方案都须独立定义并证明条件分布；“可重放”本身不证明无偏，禁止直接重采p。

### 8.4 RNG 复用为什么会错

当 `p=(2/5,2/5,1/5)`、`q=(1/5,1/5,3/5)`，拒绝后若复用接受判断使用的同一个 U 去抽残差，输出会变成 `(3/10,1/2,1/5)`，不再是 p。随附 oracle 精确枚举得到 TV=1/10。

因此接受/恢复/下一提案必须是不同随机事件；拒绝不能把已经参与条件判断的 RNG 状态回拨后重新使用。位置+域+单调 proposal epoch 的编码既防止别名，也保留可复现性。C2 不承诺跨 k 与 plain 的同 seed 输出相同。

### 8.5 Ledger 生命周期与状态

本轮先读取当前 ledger 完成 accept/recovery，再让 `store_ctx/draft` 写下一轮 ledger。同 stream 顺序能够复用同一组 buffer；若以后引入并行流，须增加显式事件，不能先覆盖再假定读的是旧 q。

请求所有权、proposal epoch、anchor position、valid_rows 必须与本轮 verify 匹配。拒绝后的新 anchor 没有送入 target；保存/提交的状态仍是 anchor+已接受草稿输入。比率接受替代 token equality，不改变这一事实。

SWA 环形写入可以保留未接受未来行，只要当前位置和 causal/window mask 保证不可见、ring 余量足够；conv 仍按 accepted prefix 提交。验证需要真实 rollover fixture，不能只检查 out token。

### 8.6 明确暂不实施的 C2 扩展

- DSpark full-vocab q：当前 final fold corrected logits 直接归约成最大值；新增存储/重算要另测收益，不能用已有 `base` 冒充。
- 树/分支投机、lossy acceptance、synthetic acceptance：不属于标准精确 C2。
- grammar/penalty 批量状态克隆：第一版 API 不支持这些分布变换；未来需另外把状态事务加入 ledger。
- 多请求 continuous batching 或 device 多轮调度：保留既有路线，不借概率采样扩大范围。

---

## 9. 与 K18 / K13 / K14 / T47 主线的实施衔接

### 9.1 K18：继续原项目，补齐概率与场景覆盖

已完成的是 GK8；下一步仍按原任务做一个 CTA 负责 `1 KV head × 3 Q heads × q_len`，q_len=1..8、M=3..24，QK/PV 计算共用 KV，K15 split merge 合并处理。原四臂 `F16/KV8 × 当前/融合` 保留，sink 只计一次、RPE 使用绝对距离、T45 合同不能破坏。[L01][L02]

本文只增加四项交付要求：

1. 先用当前轮级 profile 核实 200K DFlash2 的 attention 占比。“一轮约 54.6ms、attention 约73%”目前是估算，不当作已完成 profiler 证据。
2. GQA/verify 新 kernel 除第0行外，验证实际执行的每一行；对同一 teacher-forced 前缀比较完整 target logits/p。仅贪心 token SHA 相同不足以批准随机模式。
3. 排除 stale 行；实验记录包含实际 k、row_count、每行 prefix hash、mode、codec、merge 策略。
4. C1 可用后，在同一参数下增加 plain/C1 完整请求的复测；C2 以后单独加，不把三个变化叠在一份候选里。

K18 原 pilot 门保持：64K/128K attention 时间至少改善10%，完整请求收益超过噪声；数值门使用原 T45/G2。若新 kernel 不能保持 canonical p，只能作为明确有数值变化的候选重新走原质量流程，不能借 C1 的数学证明直接宣称与旧 plain 分布精确一致。

### 9.2 K13：先验证已有 F32 step0，再进入有损激活

`ASTRAL_GEMM_F32=1` 的代码已经写入但默认关闭；第一步仍是原计划的 G2 和 2K prefill 测量。INT8 激活候选、magic-number 转换和 cp.async 多级流水按原依赖推进。[L02]

CIRU 的启发只用于防止错误推断：小 M W8A16 的质量结论不能覆盖大 M W8A8；F32 controller 投影、weight-format 变更、activation quantization 分开登记。若 prefill 产生的状态改变目标 logits，sampled 输出变化是目标状态数值变化，并非 C1 接受算法错误。两类问题用固定前缀 logits fixture 分离。

### 9.3 K14：融合收益和采样成本分别归因

K14 的 GU→SiTU→Q8、Down ticket 收尾按原计划先单项、过收益门再组合。采样工作不改变其候选范围。保持累加顺序的融合可逐位验证；若改变归约或激活量化，不能只以 top1 不变批准。

对完整请求记录 `model_forward_us` 与 `sampling_us`，避免 sampler 新增成本遮住 kernel 改善，或把两项收益重复归到各自计划。K14 后 persistent 边界成本是否值得处理仍归 K17；本方案不提前建设 ticket runtime。[L02]

### 9.4 T47：保持有损候选身份

T47 是专家裁剪方向，不是 graph 工程。即使 C2 对裁剪后模型的 p 严格保持分布，也不能据此证明裁剪模型与 A1 目标等价。沿用独立资产/候选 ID、T46 筛选、正式质量门和生成任务验证；不从数学采样正确性推导模型质量通过。[L01][L04]

### 9.5 T49 与长文质量债务

T49 的角色/通道标注用于观察 p、KL、CE、接受率和输出长度在 thinking/final/tool 等位置的差异。首版目标是诊断，不做“按通道放宽质量阈值”或偷偷改变采样策略。T44 未跑的完整 W1/V4/gencheck、160K–200K 缺少高精度 logits 参考、K18 step1 未重跑的项目仍留在既有台账；本文不把这些空白全部变成新工作包。[L01][L04][L08]

---

## 10. 可执行工作包

所有工作包在正式进入 GPU 实施前初始状态均为 **NOT_RUN**。本次 source audit 与 CPU oracle 的已执行状态单独列在第15节。只采用既有状态词：NOT_RUN、RUNNING、PASS、FAIL、BLOCKED、NO_BENEFIT、DEFERRED。

### CR-00：冻结基线、修复诊断有效行、挂接现有证据

**目标：** 后续每个结论能追溯到确定的模型/代码/请求/实际执行行；不引入新 benchmark 平台。

**输入：** 当前 engine/lab head；现有 A1、draft、tokenizer、模板、G2/G3 case manifests；本文 source lock。

**操作：**

1. 在实施环境读取实际 head 与 working-tree diff；与本文 SHA 做差异检查。如果采样或 K18 已有新实现，先更新状态矩阵，删除重复步骤。
2. 为现有 run manifest 增加 sampler mode、实际 seed、sampling config hash、sampler/RNG 版本、有效词表、actual k/rows、request/proposal epoch；保留原 binary/diff/template/token hash、codec/plan/cost-table 字段。
3. `spec_round_logits()` 改为返回实际有效行与对应前缀元数据；用一轮 k7、一轮 k1 的顺序 fixture 证明尾部旧数据不可进入判定。
4. 收集一份未修改的 greedy smoke 作为后续回归输入；不要重新宣称 T44/T45 已完成工作属于本方案新增。
5. 把 CPU oracle 放进 lab 的薄测试目录；版本/hash 与当前包一致。引擎仍不依赖 Python。

**验收：** 缺元数据、重复位置、非法行、错误前缀或 ledger epoch 时判定器必须 FAIL；负控能触发。诊断改动对 greedy 生成零影响。原始日志路径与可恢复输入齐全。

**交付：** source/run manifests、诊断接口改动、负控 raw、task-table 附注。预计 0.5–1 个工程日，仅为排期估算。

**停止：** 不能绑定实际资产或 raw 缺失时记 BLOCKED，不用历史摘要补成“已验证”。

### CR-01：参数透传与 plain GPU sampler

**目标：** 先建立正确的纯 target 随机采样基线。

**依赖：** CR-00；不依赖 C1/C2，不等待 K18 新融合完成。

**操作顺序：**

1. 增加 SamplingConfig，写参数边界、默认值和未支持分布字段测试；Job→Session 必须实测配置到达，不能只测 JSON 反序列化。
2. 增加稳定 device config、stream dependency、RNG known-answer。使用第7节图模式，保留 greedy 图。
3. 实现 top_p=1 reference sampler，先 V=2/3/17/257，再 V=200058/stride201024；注入 padding 大值，保证永不被选。
4. 实现 top_p<1 完整排序 reference；覆盖并列、临界累计质量、极小 T、大幅 logit、全 mask 非法输入。
5. 在 prefill/step 两条输出调用上接入，验证 first anchor 与绝对预测位置。
6. 更新 API 文档、观测字段和示例，删除“参数接收但忽略”的旧说明。

**验收：** 表11的 sampler/RNG/API 门全部通过；plain graph/eager 固定配置重复可复现；T=0 继续通过原 greedy 回归。temperature/top_p 确实改变 fixture 的分布，seed 改变样本但不改变 logits。

**交付：** 参数/ABI/CPU-GPU tests、raw、workspace 实际大小、top_p=1 和 nucleus 的 per-row/整请求耗时。

**停止：** 不合法概率或 RNG 事件别名直接 FAIL；排序 workspace/成本超预算时保留 experimental，不截断词表假装提速。预计 top_p=1 2–3 工程日，nucleus/reference 与边界 1–2 日，实际取决于现有 CUDA/CUB 接入成本。

### CR-02：C1 接入现有 DSpark/DFlash2

**目标：** 复用现有 equality accept/rollback，建立最低改动的随机投机基线。

**依赖：** CR-01；先固定 draft/k，不立即启用新自适应成本模型。

**操作：**

1. verify 的 target head 后调用 sample_rows，写 `next_all`；原 accept/conv_commit/store_ctx 顺序不变。
2. 为 k=1/3/7 建采样模式图；DSpark 仅测试其支持的 k 范围，不能强行把不支持的 k7 算失败。
3. 强制接受长度 j=0..k 的 fixture，核查 out/count/pos/conv/visible KV；区分未送 target 的新 anchor。
4. 覆盖 prefill first anchor、SWA wrap、KV8 开关、seed/reset、单双 draft、adaptive k 变化。
5. 先跑完整 p 和固定配置可复现；只有满足全 p/CDF 前提才登记跨 k 同 seed 的强化通过。
6. 同参数 plain/C1 采集接受率、首拒位置、tokens/round、model/sampling/host 时间和净吞吐；不拿 greedy 吞吐作随机 plain 的分母。

**验收：** 算法与状态门 PASS；所有输出是从当前定义的 p 产生；T=0 未回归。C1 性能没有净收益也可以作为正确性/能力路径保留，但须标 NO_BENEFIT（速度），不得默认宣传加速。

**交付：** C1 代码、逐轮状态 trace、概率对比、配对性能结果、哪些模式可启用的明确表。预计 1–2 工程日加规定 GPU 窗口。

**停止：** 任一 accepted prefix 状态不一致或首 anchor 重复/遗漏，停止性能优化；最多两轮有数据支持的修正，仍失败按原规则结案。

### CR-03：条件进入 C2 sparse-16 proposal

**目标：** 在可归因收益空间内，提高随机模式的 proposal overlap。

**依赖：** CR-02的API、算法、数值、RNG、状态和请求正确性门通过，且完成固定配置成本测量；C1的速度NO_BENEFIT不自动阻断C2，可选的跨k同seed强化门也不是C2前置。C2仍须独立满足第8.1节overlap与净成本准入，未成立直接DEFERRED/NO_BENEFIT。

**操作：**

1. 导出固定前缀下真实 selector 的 16 候选、unary、实际前驱、pairwise、softcap 后 score；用独立 CPU reference 对拍，不拿当前 `chance` 当 reference q。
2. 增 ledger 与随机 walk，每步从实际条件 q 采样；保存所用概率，不在 target verify 后重新推测 q。
3. 实现接受比率、首拒 residual 与全接受 bonus，输出原 accept ABI；独立 RNG 域，ledger epoch 验证。
4. 运行全支持/稀疏/不相交/one-hot/p=q/近 p=q fixtures，检测空 residual、q(d)=0、underflow 与有限值。
5. 重跑状态/请求边界和分布门；C2 以分布一致验收，不要求同 seed 对齐 plain。
6. 使用与 C1 同一测量协议做 plain/C1/C2 配对，计算收益归因和内存增量。

**验收：** 条件 q 对拍、数学负控、GPU 分布、状态全 PASS；正式准入性能见第12节。目标 p 不受 proposal 实现改变。

**交付：** sparse ledger ABI、selector/kernel 改动、reference fixture、raw 与收益判定。预计 3–5 工程日，仅在准入成立时投入。

**停止：** 候选覆盖或新增概率计算成本使净收益低于门，两轮测量支持的优化后仍无收益则 NO_BENEFIT；不自动扩到 full-vocab draft/重训。

### CR-04：把分布与状态检查挂回原验证链

**目标：** 避免 T45 的 greedy 一致被误用为随机分布一致，避免新工具与 T41/T46/T49 分裂。

**依赖：** CR-00 诊断接口；与 CR-01/02 并行准备 fixtures，GPU 串行执行。

**操作：**

1. 复用既有 frozen teacher-forced 轨迹、位置集合和 num-3/num-4L 规则；正式比较保存完整词表，T46 仅用于筛选。
2. 为每个有效 verify row 构造相同真实前缀的 plain 对照，记录完整 logits/processed p、TV/KL/CDF 差异；错误前缀不能拿来证明数值差异。
3. 加独立 sampler、RNG、state fixtures 与故意错误版本，确认判定器能失败。
4. 把 sampling mode 和概率检查作为 K18/K13/K14/T47 相关候选的附加报告；保留原 G2/T20 D 组 FAIL 和未跑项目。
5. 按 T49 角色/通道归类，长文上明确参考能力边界，不用 top-k 摘要宣称全分布准确。

**验收：** 表11必需项均有输入/raw/verdict；缺项失败，负控有效；不以统计检验未拒绝零假设作为“证明实现完美”。

**交付：** 复用现有工具的配置与小幅扩展、sampling 附加结果表。预计 1–2 工程日，部分可与其他包重叠。

### CR-05：扩充现有 T21/T43 成本表

**目标：** 让已存在的自适应策略区分 greedy/C1/C2 的成本，避免用旧接受率错选 k。

**依赖：** 至少 CR-02 正确且有完整请求实测；C2 数据没有则不填预测结果。

**操作：**

1. 固定 k/固定 draft 的矩阵先测，不同时调 policy；每轮记录候选计算量与实际输出量。
2. 为统计记录增加 mode、T/top_p、上下文桶、drafter、actual k；模型的 quant/codec/kernel 版本仍用原 identity。
3. 短样本使用原稳健策略或 plain 回退；不能把旧 H100 初始成本当新 sampling 的测得成本。
4. 先离线 replay 既有策略，再做同 session、固定请求顺序和 warmup 的 A/B；只有净收益通过才更改默认选择。
5. 给出每桶使用 plain/C1/C2/哪种 draft 的可解释决策表；暂不引入每 token 中途切换模型或新的 scheduler。

**验收：** 超过第12节净收益门、无关键桶回归；成本表 hash 进入 run manifest；重启/请求顺序/warmup 可重放。

**交付：** 原 T21/T43 表的扩展、固定策略与自适应策略对照、默认启用建议。预计 0.5–1 工程日加 GPU 窗口。

**停止：** 只增加接受 token 数却降低 end-to-end 吞吐、或依赖结果挑选样本时 NO_BENEFIT；不修改既有质量阈值换取通过。

---

## 11. 验收矩阵与预冻结判据

### 11.1 分层验收，不以单一 PASS 替代全部结论

| 层级 | 必测内容 | 通过标准 | 不足以替代它的证据 |
|---|---|---|---|
| S0 API | 参数值、默认值、错误、Job→Session 透传、reset | 明确 fixture 输出与状态；非默认参数真实生效 | parser 成功、HTTP 200 |
| S1 数学 | p/q、one-hot、条件联合分布、bonus、residual | Fraction 穷举等式；每个负控被抓住 | greedy SHA、模型答对题 |
| S2 GPU 数值 | full softmax、top-p、padding、CDF、稀疏 q、极值 | 与独立 reference 对拍；下述预冻结数值门 | Top-20/2048 KL 下界 |
| S3 RNG | known-answer、域/位置/epoch、graph replay、reset | CPU/GPU word-level 一致；事件映射无冲突 | 随机序列“看起来随机” |
| S4 状态 | j=0..k、anchor、KV可见性、conv、SWA wrap、取消/EOS | 与逐步 reference 的实际已提交前缀状态一致 | 只比最终文本 |
| S5 真实模型 | 完整 p、固定配置复现、G2/T49/生成任务 | 原质量门；新增 sampler 门；失败/未跑保留 | CPU oracle、作者 fidelity |
| S6 性能/内存 | 完整请求、实际输出 tokens、TTFT/ITL、峰值显存 | 第12节门；逐请求 raw 可复算 | kernel 单测更快、接受率更高 |

S1 的理想概率正确、S2 的有限精度正确、S4 的事务正确缺一不可。改变 target 数值路径的候选，即使 sampler 算法本身正确，也必须单独交代它与 canonical target 的差异。

适用范围分开登记：CR-01只要求plain适用的项目；CR-02增加C1的状态/分布；C2专属q/比率/residual在未准入前保持NOT_RUN，不阻塞plain或C1。可选的同seed跨k强化结果单独列，不能替代或扩大各阶段必要门。

### 11.2 CPU oracle：已执行的覆盖

随附 `cpu_sampling_oracle.py` 使用标准库，当前 14 组检查全部符合预期：6 组正常检查 PASS，8 组故障负控制 CAUGHT。组数不是模型样本数；详细数量见结果 JSON。

| 检查 | 范围/结果 |
|---|---|
| 单步 p/q | 三词表、分母5的概率网格，441 对 p/q，Fraction 精确枚举 |
| one-hot q | 63 个组合，验证 C1 所需退化情形 |
| 四 token 条件联合分布 | 8 种算法/k策略组合，每组81种结果，等于独立 autoregressive 展开 |
| C1 位置 RNG 耦合 | 64 seeds ×4种 k策略=256序列，每序列24 token |
| 错误 residual | 应为 (4/5,1/5)，错误实现得到 (18/25,7/25)，被抓住 |
| chance 冒充确定性 q | 被抓住，错误输出为 (1/3,2/3) |
| 错误 conditional q | 被抓住，TV=1261/3024 |
| padding/tie/nucleus/参数 | 7个合同用例 |
| 优化模式安全 | `python -O/-OO` 非零退出，不写虚假 PASS 文件 |
| 接受/恢复复用随机数 | 被抓住，TV=1/10 |
| RNG 错绑 round/k/row | 三种错误各256/256序列不等于正确耦合 |
| sampler 随 shape 改分布 | 252/256序列不一致 |
| 实际前驱错位 | 相同候选支持集，错取前驱行，TV=4/9 |
| softcap 顺序错误 | TV约0.58553；float64 tanh/exp fixture 后转规范化 Fraction 枚举 |

这份工具不是 GPU PRNG 质量测试，不验证真实 logits、EOS、CUDA Graph、KV/conv 或吞吐。softcap 一组使用 float64、容差1e-12，其余标为 Fraction 的概率枚举才是精确有理数检查。CLI 对 `-O/-OO` 的拒绝防止 assert 被优化掉后错误报告通过。

### 11.3 GPU sampler 建议冻结的数值门

以下是**新增建议阈值**，需在候选结果出现前写入 lab 规则文件；不覆盖既有 num-3/num-4L/G2/G3。若基线 reference 不满足，应先修基线或公开重新论证规则，不能看到候选结果后临时放宽。

1. **有效性：** 所有概率非负且有限；有效范围外质量为0；所有输出 token 属于有效/允许支持集；非法输入必须失败。
2. **归一化：** 相对独立 float64 reference，归一化后概率和误差不超过1e-6；建议总变差 TV≤1e-5、最大绝对概率误差≤2e-6。适用于预先冻结的 full/nucleus fixtures；极值用例另列，不能默默删掉。
3. **top-p 支持集：** 使用同一规则和指定计算精度的 CPU reference，应选中相同 token 集及顺序。临界阈值 fixture 明确预期，不以“浮点边界”跳过；可在设计阶段改用更高精度确定边界，但要固定实现规则。
4. **CDF：** 同一实际整数 uniform 与生产累计顺序下，对照结果必须一致。与更高精度概率的不同用上项误差单独报告，不能混成 seed 错误。
5. **RNG：** Philox known-answer、counter字段、lane映射逐32-bit word一致；溢出或不同逻辑事件发生counter别名直接FAIL。同一C1绝对位置事件的纯函数重算、规定的reset/replay不算别名，包括被丢弃后缀在下一轮重新计算同一个TARGET/epoch0事件。
6. **q ledger：** selector 采样概率、保存概率、p/q 分母使用同一定义。前驱 ID、支持集、softcap/温度顺序、归一化全部对拍。

这些误差门允许有限精度近似，不能被表述为与实数概率逐位完全相同。若要登记“C1 与现有 plain 的同 seed 跨 k 路径一致”，另外要求对应前缀的 canonical 分布及 CDF/RNG 规则一致，并实际通过路径测试；一个很小的 TV 门不足以证明这个更强结论。

### 11.4 GPU 统计检测怎么做

统计测试作为独立故障检测，不取代枚举和数值对拍。建议先固定12个小词表分布 fixture，覆盖平坦、尖峰、稀疏、one-hot、近 p=q、支持集不交、长尾和条件前驱；每个采样器/fixture 取 N=2^20 次独立事件，固定 master seed 与事件编码。

小词表逐token检查；对完整词表用预先固定的高概率token加hash tail buckets，同时对直接概率向量做数值对拍。不能仅凭有限频次证明20万词表所有低概率token无偏。使用预冻结的同时误差界或经校正的检验；例如Hoeffding上界 `sqrt(log(2m/alpha)/(2N))`，family-wise alpha=1e-3。这里m是本轮预注册检验族内所有fixture×sampler×mode的被检验bin总数；若分开计算，各子族预分配alpha_i且总和≤1e-3。理论零概率token一旦出现立即FAIL；不得为通过而事后重分桶、删尾部或换seed。

至少注入：错误 residual、q 前驱错位、accept/recovery RNG 别名、padding 参与归一化、top-p cutoff 错一位、重复 softcap。负控效应若低于当前统计分辨率，应增加确定性对拍，而不是写成“负控通过”。

### 11.5 真实模型和状态用例

| 维度 | 最小覆盖 | 关注问题 |
|---|---|---|
| 输出起点 | 单 chunk / 多 chunk prefill，首 token 为 EOS | first anchor 只输出一次，首位置正确 |
| 接受长度 | j=0,1,…,k；全接受 | 新 anchor 未提前 commit；bonus 取正确 row |
| k/draft | 固定1/3/7及各 drafter 合法范围；运行时缩小 k | 图 variant、无 stale row、正确epoch |
| 上下文 | 短文；4096阈值两侧；64K/128K/200K分级 | 双 draft 切换、KV8、真实成本 |
| 环形状态 | target SWA1024和draft窗口2048跨边界 | 未来写入不可见，history不被错误覆盖 |
| 请求生命周期 | 同 seed reset；不同 seed；取消后新请求 | 配置和RNG不串请求 |
| 终止 | EOS位于accepted前缀、correction、bonus；length在块中间 | 不多 emit；计时含浪费计算；新请求reset完整 |
| 执行路径 | eager/graph、prefill/decode streams、cold/warm capture | 不能捕获旧temperature/seed或读未完成H2D |
| 数值对照 | 同真实前缀的每个有效verify row | 相同argmax不能掩盖概率差 |
| API流式 | stream/non-stream、client断开 | 输出/usage只计真实输出，清理符合现有语义 |

现行 API 的每个 job 是独立请求，终止后下一 job 会 reset。第一版允许图内已计算但未输出的后缀在请求结束时废弃；不为此引入可续接会话。若未来要保留状态续写，必须另定义“已输出边界”的提交协议。严禁把当前按整轮提交的内部位置直接当可续写的最终用户前缀。

`spec_force` 等诊断入口可能强行替换 first anchor/绕过正常接受链，只用于其原定数值探针；不混入端到端随机分布验收。[E06]

---

## 12. 性能、内存、选择策略与停止门

### 12.1 当前已知基线：仅引用仓库记录

| 工作负载 | 当前记录 | 使用限制 |
|---|---:|---|
| 约128K plain，FP8 GK8 | 99.6 tok/s | T17类输入、指定输出长度；不是所有请求均值 |
| 204800-token prompt plain | 84.2 tok/s | 当前FP8配置 |
| 同长度 DFlash2 k7 | 133.7 tok/s | 256 greedy输出与plain一致 |
| 同长度 DSpark k6 | 108.3 tok/s | 同上 |
| 200K peak MiB：plain / DFlash2 / DSpark | 22496 / 23564 / 24048 | 需现场重读实际余量；不能算成所有模式都足够 |
| 200K spec跨session波动 | 可达约9% | 新比较必须同session配对 |

这些是当前固定源码/任务记录中的作者实测，本次没有独立运行。不能拿较旧 README 的142/206，或不同32-prompt汇总的257.6，混成同一基线。[E04][L09]

### 12.2 最小成本模型

令 A_i 为接受前 i 个草稿的概率，最多k个草稿，单轮期望输出数为：

~~~text
E[emitted_tokens] = 1 + sum(A_i, i=1..k)
round_cost = verify + draft + target_sampling + acceptance/recovery
           + conv_commit/context + graph/host_exposed
time_per_output_token = E[round_cost] / E[emitted_tokens]
~~~

C1 中给定前缀的单步匹配概率是 p(d)；C2 的单步理论接受概率为 `sum_x min(p(x),q(x))`。条件前缀变化使这些不是可以随便相乘的独立常数；先记录位置条件统计，再由实测轨迹估计 A_i。

该式用于判定是否值得做下一轮优化。最终仍以请求 wall-time 为准：长度截断、EOS、取消导致图内多算的后缀必须计成本；分母只计实际输出 tokens，不能用“计算过/接受过但未 emit”的 token 人为抬高吞吐。

### 12.3 测量矩阵：逐级扩大，不一次跑全笛卡尔积

**Pilot：** 从既有32个prompt中预冻结8个，覆盖代码/数学/普通文本；固定512输出、ignore_eos、单请求；先测T=0回归和`(T,top_p)=(0.7,1),(1,1),(1,0.95)`，先固定k与drafter。选择固定seed集合，并预先写入manifest。

**正式短文门：** 沿用原G3的32个prompt、相同模板/token IDs、ctx8192、每配置5次、去warmup、按prompt配对bootstrap，报告decode tok/s、TTFT、ITL p50/p95。greedy对照保持原G3；随机模式另比较同引擎plain/C1/C2，参数和输出上限一致，不拿greedy或不同资产当随机plain基线。[L04]

**长度递进：** 4K阈值两侧→32K→64K→128K→200K，每级先少量预冻结case验证状态/内存，再进入正式配对。200K使用现有长文fixture，不为追求“满1M”换语料。长文先同session交错A/B，记录温度/功耗/时钟；没有计数器权限就使用已有CUDA event/nsys并标N/A，不改驱动配置。

避免把同一批看过的pilot样本反复当最终结论；正式判定集沿用原计划holdout规则。T/top_p改变输出分布和长度时，吞吐实验固定输出预算，质量/自然EOS另测。

### 12.4 新功能的性能准入建议

在不改变原G3流程的基础上，对“采样投机默认启用”建议预冻结以下门：

- 相对同参数plain，case等权几何平均净吞吐至少提升3%，配对bootstrap的95%置信区间下界大于0。
- 预冻结关键桶（短文、4K附近、长文、nucleus）不得出现超过3%的稳定净回归；如只有部分桶获益，只在通过桶启用。
- TTFT与ITL尾部不能用吞吐均值掩盖；对首版暂定p95回归超过5%即要求保留plain路由，具体阈值在跑候选前固定。
- 只有kernel更快、接受率更高、平均每轮token更多而wall-time不快，结论为NO_BENEFIT。
- C1可以因兑现temperature/top_p/seed而保留，不需要伪装成吞吐胜利；性能不足时plain sampling成为默认，C1保留实验/参考模式。

上述3%/5%是本方案提出的准入门，不是已测结果，也不替代现有K18的−10% attention pilot门。未通过不得通过更换均值口径、删除困难桶或降低质量门绕过。

### 12.5 显存预算

| 数据项 | 按k7估算 | 处理 |
|---|---:|---|
| 当前target logits | `8×201024×4=6432768B`，约6.135MiB | 已存在，不再算成C1新增 |
| DFlash sparse q payload | `7×16×(4+4+4)=1344B`，另加元数据 | 候选ID、score、prob；无需新增稠密q |
| C2规范化target概率buffer | 最多约6.135MiB | C2阶段新增，与原logits分开；生命周期覆盖accept/residual/bonus |
| 如果误建7行稠密q | 约5.368MiB | 首版不建 |
| 8行64-bit排序key双buffer，以padded上限估计 | 约24.54MiB | 还需CUB临时区/概率/CDF等；不能只报key容量 |
| 新采样workspace与图额外内存 | **建议上限64MiB** | 必须按实际allocator/graph峰值测，不保证实现一定满足 |
| 200K现场保留余量 | **建议至少256MiB** | 以实际空闲/峰值为准，包含其他常驻占用 |

CUB临时空间通过真实参数查询，记录版本、调用形状和返回大小；不能凭估算把64MiB标成已满足。优先复用现有buffer、按行复用临时区或使用reference plain sampling模式；若200K不能满足预算，停在受支持的长度/mode，不借本任务重开KV4/新权重。

T=0纯greedy保持原大workspace占用；随机模式首次分配的延迟单独记录cold TTFT，不能混在warm吞吐里。销毁/重捕获图的开销单独列，不在真实请求中无条件反复发生。

### 12.6 T21策略的合法选择边界

当前round图尾部已经生成下一轮draft，随后host才更新policy决定下一次kv。第一版保持此流水：**算法和drafter在请求起点固定**，不支持请求中途切plain/C1/C2。C1的k沿用现行受限策略，从已生成proposal前缀中取，要求kv不超过实际有效proposal行数；不得读取该未提交proposal的IDs/q/RNG来挑k。

C2首版先固定请求内的k。只有以后证明策略决策仅依赖已提交历史与不泄漏未提交proposal的成本统计，才放开C2 adaptive k；新生成草稿阶段的timing/数据不能被无审查地当独立特征。这样避免为了控制策略把现有单轮图拆开，也避免选择偏差。CR-05先做请求级mode/drafter/k路由和C1已有adaptive策略，C2动态k不是首版准入要求。

不能看见拒绝、异常residual或不喜欢的样本后直接从p重采；那会改变条件分布。未来轮间切算法须另定义outstanding proposal/ledger的失效与重建。成本统计允许跨请求保留，但实验固定初态、warmup与请求顺序；RNG请求态与之分离。

### 12.7 总停止规则

| 触发条件 | 动作 |
|---|---|
| p/q/状态/RNG语义错误 | FAIL，停止性能优化，保留最小fixture与raw |
| 基线/资产无法绑定或GPU窗口不可用 | BLOCKED；CPU/文档工作可继续，不填造GPU结果 |
| 在两轮有profile支持的改进后仍无净益 | NO_BENEFIT，保留证据，不继续无界调参 |
| 需要扩容/新权重/persistent/重训才可能成立 | DEFERRED，回原任务的准入条件，不扩大当前工作包 |
| 只有部分mode/长度通过 | 限定支持范围或保留plain；不宣称全局PASS |
| 已有负控不能被判定器捕获 | 验证器FAIL，不能继续给候选PASS |

---

## 13. 执行顺序、任务切片与命令边界

### 13.1 建议顺序

| 批次 | 工作 | 进入条件 | 输出决定 |
|---|---|---|---|
| A | CR-00，CPU oracle/参数与fixture准备；K18原任务继续 | 当前源码/资产已冻结 | 可复用的正确性基线 |
| B | CR-01 top_p=1 → nucleus reference | CPU合同成立 | 正确的plain sampling能力 |
| C | CR-02 C1 + CR-04状态/分布验证 | plain sampler通过 | C1支持范围及真实成本 |
| D | CR-05 fixed-policy成本归档 | C1结果足够 | 哪些场景用plain/C1 |
| E（条件） | CR-03 C2 + CR-04完整重验 | overlap/成本准入成立 | C2是否值得合入 |
| F | CR-05更新既有策略；文档/任务表合并 | 性能与质量门通过 | 默认行为和后续NO_BENEFIT台账 |

CPU读码、fixture和文档可以与K18实现并行；同一张4090上的实验仍串行，正式性能窗口内不并跑其他工作。排期估算只用于拆小提交，不是承诺完成日；涉及核心数值/状态门的失败会按停止规则缩短或中止后续，而不是靠追加无限开发吞掉风险。

### 13.2 每个实现提交的建议粒度

1. typed配置与API透传，加能证明参数到达Session的host测试。
2. sampler/RNG kernels及小词表GPU reference，不接spec。
3. plain/prefill采样与模式图、stream生命周期。
4. C1 verify接入与状态/诊断有效行。
5. sampling附加验证和成本记录，结果不混到前述功能提交。
6. 条件进入C2时，先ledger/conditional-selector对拍，再accept/residual，再真实模型性能。

每个提交一个可归因变化；不在实现采样的同一提交里换权重、换KV格式、重写attention或调整默认k。本文没有替用户提交或推送这些改动。

### 13.3 现在即可运行：交付包 CPU 检查

在解压后的目录运行：

~~~bash
python3 cpu_sampling_oracle.py --json cpu_oracle_results_reproduced.json
~~~

预期exit0，`check_groups=14`、`negative_control_groups=8`、`all_checks_passed=true`。不要使用`-O/-OO`；这些模式应非零退出。它不需要CUDA、模型、网络或额外Python包。

本包中的 `cpu_oracle_results.json` 是实际运行产物；与新输出比较应按JSON字段，不把文件名差异当结果变化。`CHECKSUMS.sha256` 供校验交付文件，文件存在时可运行：

~~~bash
sha256sum -c CHECKSUMS.sha256
~~~

### 13.4 在项目环境执行：已有命令与未来入口分开

现有CI可验证的host命令为：

~~~bash
cargo fmt --all --check
cargo test --workspace
python3 -m py_compile bench/llamacpp_compare/*.py bench/serving/*.py
~~~

这些命令须在真实引擎checkout运行；本次调研缓存不是可构建checkout。host CI不运行GPU sampler，不得以它通过替代S2–S6。[E09]

未来实施时继承lab的既有执行合同：使用已存在的lab隔离树、构建前后`tools/driver_guard.sh check`、生产窗口只通过`tools/lab_window.sh`、GPU实验串行、只读记录时钟/温度。不修改驱动/功耗/系统服务定义，不为缺少性能计数器权限更改系统。这里是对既有项目规则的继承，本轮只写方案，不触发停服或安装。[L10]

下列是**CR-00/04 要实现的薄入口规格，目前不可直接执行**。命名在落地时统一后写回任务表；不要把它们复制到结果区伪装成已运行命令：

~~~bash
python3 tools/ciru_sampling/run.py --manifest runs/cr01.json --phase sampler --out results/cr01
python3 tools/ciru_sampling/run.py --manifest runs/cr02.json --phase state --out results/cr02
python3 tools/ciru_sampling/run.py --manifest runs/cr02.json --phase distribution --out results/cr02_distribution
python3 tools/ciru_sampling/run.py --manifest runs/cr02.json --phase performance --out results/cr02_performance
~~~

入口只做fixture编排、调用实际引擎测试和既有paired_stats/判定脚本；不要自建模型加载器或另一套统计平台。phase运行前校验manifest，缺文件/seed/hash/位置集直接失败。输出目录不得覆盖旧证据。

### 13.5 最小 run manifest 补充字段

以下展示需要补的结构，不是可直接运行的完整manifest。资产实际路径从现有任务读取，不凭本报告猜测：

~~~json
{
  "task_id": "CR-02",
  "status": "NOT_RUN",
  "engine_commit": "b0f65b06828d5896813c95e42af377b73445927f",
  "lab_commit": "e07dcc95dccf711d3088005c89a3d417238b8999",
  "sampling": {
    "algorithm": "c1_target_match",
    "sampler_version": "to_be_bound_before_run",
    "rng_version": "to_be_bound_before_run",
    "temperature": 1.0,
    "top_p": 1.0,
    "seed_list": [11, 29, 71],
    "valid_vocab": 200058,
    "logits_stride": 201024
  },
  "requires_existing_identity": [
    "model_and_draft_hashes", "binary_sha256", "workspace_diff_hash",
    "template_hash", "rendered_token_ids_hash", "eos_policy",
    "kernel_and_codec_identity", "cost_table_hash", "case_set_hash"
  ],
  "required_round_fields": [
    "request_owner_epoch", "proposal_epoch", "anchor_position",
    "actual_k", "actual_row_count", "prefix_hashes",
    "accepted_drafts", "emitted_tokens", "sampler_us", "round_us"
  ]
}
~~~

示例seed只是建议固定值，不是已取得的模型实验数据。正式执行前替换所有`to_be_bound_before_run`并校验现有identity；运行器不得接受这些未绑定占位值。尽量复用既有run.json模式，而非为这些字段另建数据库。

### 13.6 每个实验的可交接交付物

沿用既有结构：`run.json`、准确命令、`stdout.log/stderr.log`、`positions.jsonl`、`metrics.json`、verdict与退出码、binary/diff/input/source hash；大logits可不入git但保留可恢复文件或可逐位再生的完整输入/二进制/命令。只剩hash不算可恢复证据。[L04]

新增一页结果模板：

| 字段 | 必填内容 |
|---|---|
| 假说 | 此次只改变什么，为什么可能改善 |
| 旧证据 | 对应T/K任务与既有失败为何不被重复 |
| 身份 | 代码、模型、模板、sampler/RNG、codec与kernel版本 |
| 正确性 | 各S层及原G2状态，保留FAIL/NOT_RUN |
| 性能 | 同参数plain/C1/C2，逐桶与配对CI |
| 内存 | 实测峰值、workspace与余量 |
| 结论 | PASS/FAIL/NO_BENEFIT/DEFERRED等，支持范围 |
| 下一步 | 进入哪个既有任务或停止，不写空泛“继续优化” |

---

## 14. 风险、未知与后续可恢复入口

| 风险/未知 | 最便宜的确认方法 | 对应动作 |
|---|---|---|
| 当前API实际忽略采样参数，旧规格默认值不同 | 参数到Session的fixture及更新文档 | CR-01先兑现plain，兼容行为明确 |
| Verify完整p不等于plain，虽argmax相同 | 固定前缀、有效行、完整词表对拍 | 限定精确性声称；不只跑greedy SHA |
| 20万词表nucleus排序成本过高 | 真实workspace查询与row/round计时 | 保留reference、plain路由；不偷用top16 |
| C1高温接受率低 | 按位置记录p(d)与实际接受 | 性能NO_BENEFIT也可保留能力；条件评估C2 |
| Sparse16 q改善不足 | 实际前驱下overlap与成本模型 | C2不准入，不自动扩展模型 |
| C2有限精度p/q失配 | ledger/selector独立对拍，近p=q负控 | 数值FAIL，不静默重采 |
| Graph捕获旧模式/配置/位置 | 同一图跨seed/T/pos重放，检查device事件 | 模式图与稳定buffer；stream dependency |
| 200K新增工作区挤占余量 | 冷/暖峰值与实际空闲测量 | mode/长度限制，不重开KV4 |
| 策略历史污染结果 | 固定warmup、请求顺序、cost-table hash | 先固定k/draft，再做策略A/B |
| 长文高精度参考缺失 | 区分128K own-F16与160–200K自一致 | 不宣称200K完整精度已验证 |
| 任务表继续快速前进 | 执行前head diff与状态重读 | 删除新近完成项，重新绑定基线 |

暂缓技术保留“恢复入口”，不投入本轮实现：KV4恢复要有大于200K的明确需求；coda/新权重恢复要有独立质量/成本目标；Po2 scale先证明它确实存在且比旧scale方案多出什么，不再引用CIRU payload命名；persistent恢复先有新的host/边界占比。所有恢复都沿用原任务表的证据和停止门。

---

## 15. 本次已交付与仍待执行

| 内容 | 本次状态 | 说明 |
|---|---|---|
| 最新引擎/计划/CIRU源码调研 | PASS（调研范围内） | 版本已冻结，限制见第1节与来源锁 |
| 已完成/否决/暂缓项去重 | PASS（已读范围内） | 优先最新任务记录，不声称审完整个用户历史 |
| C1/C2概率构造独立复核 | PASS（算法层） | 条件与有限精度边界已写明 |
| CPU toy oracle | PASS | 14组，含8组有效负控；实际结果随包 |
| 新API/GPU sampler/C1/C2代码 | NOT_RUN | 本轮未修改引擎 |
| 真实4090概率/状态/性能测试 | NOT_RUN | 不用作者结果或CPU结果替代 |
| 新默认启用/任务表合并 | NOT_RUN | 需实现后通过各门，按既有项目流程处理 |

**最先实施的具体动作是 CR-00 与 CR-01；最先评估的投机实现是 C1；C2 由数据决定。主性能线仍是原 K18→K13→K14→T47。** 这份补充把旧采样合同落到当前代码，不增加一套竞争路线，也不把被范围决定排除的容量项目重新包装进来。

---

## 16. 固定来源与复核入口

本文事实链接尽量固定到commit/revision；浮动文档仅用于通用原理，并非本项目已跑结果。完整文件hash、OCI层、overlay相等性和未下载范围见包内`source_lock.json`，解释见`SOURCE_INDEX.md`。本节的E/L/C编号与该文件的source key是两种阅读索引，不是两套证据。

### 16.1 当前引擎

| 引用 | 内容 |
|---|---|
| [E01] | 引擎固定提交，K18 GK8 |
| [E02] | 模型配置、loop、slot、forward执行 |
| [E03] | Native loader与量化转换 |
| [E04] | RTX4090当前基线和长文限制 |
| [E05] | API参数当前语义；engine/Job配套源码见来源锁ENGINE_API |
| [E06] | Session、prefill/step/spec、SpecIo与诊断 |
| [E07] | DFlash2 selector/DSpark corrected head CUDA实现 |
| [E08] | 当前GPU accept/conv commit |
| [E09] | 现有host CI，不能替代GPU门 |
| [E10] | GraphExec的指针与资源生命周期 |

### 16.2 既有计划与实验记录

| 引用 | 内容 |
|---|---|
| [L01] | v3.0.29唯一任务表；所有状态判断的主入口 |
| [L02] | K13/K14/K17/K18的具体范围 |
| [L03] | 200K范围与v3.0.28现场核实 |
| [L04] | 原G2/G3、num-3/num-4L、证据可恢复性 |
| [L05] | Atomic旧版精确采样合同；是设计，不是当前Rust完成证据 |
| [L06] | Gemini KV/W4A8/scale/overflow补充 |
| [L07] | Mirage/TileLang/Basalt补充 |
| [L08] | Unsloth协议/通道补充与T48/T49来源 |
| [L09] | K18 step1原始验证输出 |
| [L10] | 现有lab执行合同 |
| [L11] | 已有GN数据搬运补充 |
| [L12] | 已有DCA深度复用补充 |
| [L13] | 已有循环词表压缩评估 |
| [L14] | Adaptive Loop固定仓库版本，含后加现场核对部分 |

### 16.3 CIRU、基础vLLM与原理

| 引用 | 内容 |
|---|---|
| [C01] / [C02] | 固定Unbound / Official发布物 |
| [C03] | 固定DFlash2模型配置 |
| [C04] / [C05] | 公开固定vLLM的proposal与rejection文件；这两份已与固定镜像逐字节匹配 |
| [C06] | Coda局部scale搜索 |
| [C07] / [C12] | FP8 / INT8 small-M与large-M分支 |
| [C08] | NVFP4 KV payload/scales与MAE选择 |
| [C09] | CIRU DFlash2 overlay与post-correction softcap |
| [C10] | 作者benchmark汇总JSON，非独立复测 |
| [C11] | Dockerfile固定镜像入口；serve.sh的浮动下载仍须另外锁定 |
| [R01] | Leviathan等，Fast Inference from Transformers via Speculative Decoding，ICML2023 |
| [R02] | NVIDIA cuRAND device API/Philox官方说明；生产版本仍须按现有工具链锁定 |

镜像wheel短commit无法公开解析，不把公开比较SHA冒充其完整版本。两个文件相同只证明这两个文件相同，不推断整个vLLM树、编译扩展或依赖都等价。固定镜像index、amd64 manifest、下载层和wheel声明hash在来源锁中分别保存。

[E01]: https://github.com/lkyprogramer/inkling-4090-engine/commit/b0f65b06828d5896813c95e42af377b73445927f
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/model/src/inkling.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/loader/src/inkling_checkpoint.rs
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/docs/hardware/rtx4090.md
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/api/src/lib.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/model/src/inkling.rs
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/kernels-src/cu/dspark.cu
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/kernels-src/cu/dspark.cu#L296-L342
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/.github/workflows/ci.yml
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/gpu/src/graph.rs
[L01]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/research/20261128b/review.md
[L04]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[L05]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/atomic-inkling-4090-plan-v2.0/docs/07_speculation.md
[L06]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/Inkling_4090_Gemini_KV_Supplement_20261128.md
[L07]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md
[L08]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md
[L09]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/tools/k18/results/step1_validate.txt
[L10]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/AGENTS.md
[L11]: https://chatgpt.com/library?file_id=libfile_fde3_f-d53f4924af748191b31ba9cbef2cebaa_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L12]: https://chatgpt.com/library?file_id=libfile_fde3_f-02ec4f66791081919d69d58c5ddcb48a_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L13]: https://chatgpt.com/library?file_id=libfile_fde3_f-706f9423792c8191aaca1855e1dc616e_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[L14]: https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md
[C01]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/tree/632ca1b516915e394fb7abfd4f4f57b62fcfb5af
[C02]: https://huggingface.co/jcbtc/Inkling-2-Mini-CIRU-512K-1M-NVFP4-KV/tree/4913b5a716fca927b1491c96d1ca183d3271c764
[C03]: https://huggingface.co/incoai/Inkling-2-Mini-DFlash2/blob/4f9088ea66c21f2b99ed657d1941c306b03e84d2/config.json
[C04]: https://github.com/vllm-project/vllm/blob/6cddaa4dd48c6494433765f318ff6efcbc5e9be0/vllm/v1/worker/gpu/spec_decode/dflash2/speculator.py
[C05]: https://github.com/vllm-project/vllm/blob/6cddaa4dd48c6494433765f318ff6efcbc5e9be0/vllm/v1/worker/gpu/spec_decode/rejection_sampler_utils.py
[C06]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/scripts/quantize_coda_nvfp4.py
[C07]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/overlay/vllm/models/inkling2/nvidia/ops/fp8_sm120.py
[C08]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/overlay/vllm/models/inkling2/nvidia/ops/nvfp4_kv.py
[C09]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/overlay/vllm/model_executor/models/qwen3_dflash2.py
[C10]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/benchmark/benchmark-data.json
[C11]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/Dockerfile
[C12]: https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120/blob/632ca1b516915e394fb7abfd4f4f57b62fcfb5af/overlay/vllm/models/inkling2/nvidia/ops/int8_sm120.py
[R01]: https://proceedings.mlr.press/v202/leviathan23a.html
[R02]: https://docs.nvidia.com/cuda/curand/device-api-overview.html
