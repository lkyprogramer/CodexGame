# Qwen4-35B-A3B 在现有 Rust/CUDA 引擎上的集成与基础建设计划

**版本：** v1.0 · 2026-12-04 · Asia/Shanghai  
**目标项目：** `lkyprogramer/inkling-4090-engine`，沿用现有 Astral Rust/CUDA 技术栈。  
**目标设备：** 用户现有单张 RTX 4090 24 GiB、64 GB 主存环境；实际可用资源在执行窗口重新测量。  
**目标模型：** `Qwen/Qwen4-35B-A3B` 文本主干，以及 `RadixArk/Qwen4-35B-A3B-Dflash2`。  
**交付性质：** 完整后续实施计划；本轮完成只读源码、台账、模型配置与文献核查，未修改项目、重排队列、启动 GPU 实验或切换服务。  
**新增实施任务初始状态：** `NOT_RUN`；依赖未满足的 GPU、性能和训练项目标为 `BLOCKED` 或 `DEFERRED`。文档完成不代表集成完成。

> **执行决策：** 在自己的引擎内新增独立 Qwen4 后端，先交付完整、可核对、可回放的普通推理，再接 Qwen4 DFlash2 和薄服务适配。先固定模型语义、权重身份、精度合同、状态事务、内存预算及独立验证；沿用现有实验设施，后续优化按证据进入。当前 Inkling／LPW／K22 计划和已冻结资产继续按原安排执行。

## 阅读导航

- **路线与排期：** 第 1—2 章。
- **模型和源码差距：** 第 3—4 章。
- **基础架构与实现合同：** 第 5—9 章。
- **验收、任务卡、资源安排：** 第 10—12 章。
- **后续扩展与执行交接：** 第 13—15 章。
- **版本、证据和模板：** 第 16 章及附录。

本文所有 `Q4-*` 编号都是新增工作分解编号，不占用现有 T/K/R/LPW 编号。正式执行顺序仍回填 Lab `docs/07_tasks.md`，不创建第二份权威队列。下文新增文件、接口、命令和阈值均为**待实现或待冻结的设计**，除明确标为“现有”者外，不应当作仓库已提供的功能。

---

## 1. 交付目标与完成边界

### 1.1 本轮集成解决什么

建立一个由用户掌控的 Qwen4 推理后端，使后续修改权重格式、量化算术、QSA、状态保存、DFlash2、MTP、训练 sidecar 或训练后的循环变体时，都有明确的插入位置和验证基线。初版优先支持单请求文本推理与代码／工具任务，维持 Rust/CUDA 正式运行时；Python 用于参考实现、资产转换和离线验证。

集成对象是发布模型的完整文本主干：GDN、QSA、MoE、四流 Hyper-Connections、PLE、词表与模板均在范围内。少算 PLE、把 QSA 换成普通 dense attention、将 sigmoid 输出门换成 SiLU，都会改变目标模型，不能作为“基础版本”省略。

### 1.2 四个交付点

| 里程碑 | 交付内容 | 最低完成标准 | 与后续工作的关系 |
|---|---|---|---|
| **M0：基础合同可执行** | 模型／资产清单、加载检查、精度与内存账本、CPU oracle、状态事务模型、冻结测试清单 | 不用 GPU 也能发现错误配置、缺 tensor、scale 错配、错误提交与遗漏用例 | 可与当前 GPU 队列并行准备 |
| **M1 / v0.1：普通推理初步集成** | 完整文本主干、独立 CLI、真实量化权重、逐 token 与 chunk prefill、reset、差分输出 | 在指定 4090 窗口通过真实权重算子／层／整模型测试；先验收 8K；资源有界；旧 Inkling 默认回归 | **第一个正式交付点**；后续一切以它为参考 |
| **M2 / v0.2：DFlash2 集成** | 五 taps、正确 draft 语义、可回滚 verify、greedy 及目标耦合采样、plain 回退 | 所有接受长度、跨轮、QSA 块边界、PLE/GDN 状态、停止与取消通过；速度单列 | 是计划内的核心交付，不以先完成 MTP 或新训练为前提 |
| **M3：可接真实工作流** | 薄 HTTP 后端选择、模型专属模板、thinking/tool 输出、独立实例及实际任务小集 | plain API在M1后可先验收；spec API需M2；流式／非流式与CLI一致 | M1/M2及两种已声明服务能力齐备后，**完整初步集成阶段结束** |

M1 首先尝试 8,192 token 容量；32,768 为下一档集成验证。若资源账本证明连 8K 都不能满足当前精度档与预留空间，先解决布局或另建经过验证的量化档，不能暗中删模块或用 CPU expert offload 掩盖问题。128K、200K及更长上下文属于独立后续容量与质量验收，不进入初版依赖；普通模式技术前置为M1，推测模式另需M2，排期服从现有计划。模型配置写有1M不代表这台4090已支持1M。

plain API和真实任务smoke可以在M1后与M2并行准备、串行使用GPU窗口。DFlash2来源缺口不会使已经正确的plain模型无法被Pi/Java工作流使用；但仅plain可用也不能提前宣布M2或完整初步集成结束。

**M2 的正确性完成与性能采用分开。** 初期即使 snapshot/replay 版 DFlash2 比 plain 慢，只要状态与输出合同通过，可记功能已完成；默认性能策略仍选 plain。只有新的实测证据满足性能门，才打开加速路径。

### 1.3 初版保留的范围

首版采用一个经过验收的模型资产和一个明确的数值配置、单请求、单 GPU、文本输入。原生 MTP、视觉／视频、跨请求前缀缓存、树验证、多请求批处理、动态循环和在线训练都有后续接入点，但不进入 M1 的依赖链。暂不建设通用计算图编译器、全新调度器或插件平台。

这是一项独立模型后端工程。原有 Inkling 优化是否全部完成，不是 CPU 开发的前置条件；现有 GPU 与合入验收窗口是否交接，才是上卡的前置条件。

---

## 2. 当前项目、计划与非干扰安排

### 2.1 本文核查快照

| 对象 | 固定版本 | 本文使用方式 |
|---|---|---|
| 引擎 `main` | `4a2d128ee0acf1731480c6099801530b89133d7d` | Rust/CUDA 实现依据 |
| `CodexGame/4090-report` | `1a12d5f4edcda8e86762615d0a0c46923757985d` | Lab **v3.0.168**；提交时间北京时间 2026-12-04 18:19:41 |
| 已归档引擎二进制 | 台账记录 `79c59dbd…`，对应已合入主线 | 仅作历史证据，执行时读取完整摘要 |
| LPW07 评测 sidecar | `lpw-sidecar@1568a9c5fd88693613c1ca086ae09a7f00544817`，二进制 `7fb3c8cd…` | 保持其既有冻结身份，不能替换为新 main |
| GPU 现场 | 本轮未登录、未读取进程 | 下列运行状态是台账截点，不能当作实时进程观测 |

来源：[L01]、[L02]、[E00]。后续实施从当时已经验收的主线建立分支；不把完成中的项目回退到本文截点。版本推进后，先登记差异，再调整新增任务依赖。

### 2.2 保持既有 GPU 顺序

| 队列 | 截点任务 | 截点状态／约束 | Qwen4 处理 |
|---|---|---|---|
| `m` | LPW07 训练，S11/W31 各三个 seed | S11-s1 PASS、W31-s1 RUNNING | 不改变模型、脚本、设备或训练进程 |
| `o` | K22-A3，`k22a3-attn@2231cb1` | KV8 int8 预填优化，已有合同 | 保留现有构建、计时和数值门 |
| `q` | K22-P，`k22p-group@b6d817e` | Q8 投影分组，已有合同 | 不并行修改或替换其共用 kernel |
| `r` | LPW07 封存确认评测 | 取代旧 `n/p`；固定 sidecar | Qwen4 不接触确认集、不变更评测二进制 |
| `s` | K22-T step0，`k22t-tmax@c42a698` | 4096 vs 2048 预填块探索 | 结果通过后仍可能有独立 step1 合同 |

**GPU 准入不是“s 结束就自动启动”。** A3/P 若通过性能门，还有 G2／合入检查；T 若 GO，还有自己的下一阶段。Qwen4 首次 GPU 任务要由现行窗口拥有者在最新台账中安排独立窗口，包含前后资源归还与验收。不得把已有任务未耗尽的预算自动转给新模型。[L01][L02]

LPW07 的 **768 题确认集**只服务已冻结的确认实验；不用于 Qwen4 调试、量化校准、教师生成、提示调整或选 checkpoint。复用评分器和公开夹具，另建 Qwen4 开发／留出数据身份。[L07]

### 2.3 窗口脚本的具体风险

当前 `tools/lab_window.sh` 未提供 GPU 互斥锁，退出清理按整个实验目录模式查找进程，可能覆盖不属于本次 run 的训练／实验进程。因此，独立目录和端口不足以保证隔离；在 LPW/K22 运行期间另开或嵌套调用窗口脚本，可能干扰已有任务。[L06]

采用两层安排：

1. **初版直接可行的安排：** CPU 开发放在控制机或隔离环境；GPU 实验由现有窗口拥有者串行交接后执行。Qwen4 不自行建立第二个窗口管理者。
2. **后续工具改进：** 若确需统一 runner，用 run 身份、PID 启动身份／进程组限制清理范围；互斥必须覆盖实际使用 GPU 的旧、新入口。仅给 Qwen4 新建一把锁不能约束不参与锁的旧队列。工具改动单独验收，不在活动训练中替换窗口脚本。

这项发现作为已有实验设施的独立改进登记；不要求先完成整个新调度平台才能继续 Qwen4。

### 2.4 CPU、构建、数据和分支隔离

| 资源 | 具体安排 |
|---|---|
| 开发分支／工作树 | 新分支与独立 worktree；固定起点；不在 LPW、K22 候选树上开发 |
| 构建目录 | 独立 `CARGO_TARGET_DIR`；不覆盖现有 `astral` 二进制；GPU 构建明确 `ASTRAL_CUDA_ARCHS=89` |
| CPU 工作 | 控制机优先；host29 已冻结计时期间不做大下载、转换、全量哈希或并行 nvcc |
| 模型与派生资产 | 原模型只读；新资产目录按完整身份隔离；不更改原模型软链接 |
| 实验数据 | Qwen4 自己的开发、数值校准、验收、性能集；与 LPW07 确认集隔离 |
| 服务 | M1后可起独立plain实例，spec能力须M2；绑定独立可用端口，原服务选择不自动变更 |
| 合并 | 新模型模块可以先评审；共享 kernel／默认变更单独提交并通过 Inkling 回归后再合入 |
| 失败退出 | 只清理本 run 拥有的资源；不扫杀整个实验目录；保留失败日志 |

主机可用内存、PCIe 传输速度和生产状态的旧表格是历史观测，不据此承诺当前资源。仅“不使用 GPU”仍可能通过内存、磁盘和 CPU 竞争改变现有计时。[L04]

---

## 3. 模型资产与真实兼容性

### 3.1 固定模型来源

| 资产 | 仓库与 revision | 作用 |
|---|---|---|
| 官方发布模型 | `Qwen/Qwen4-35B-A3B@849378c8db0d4537b7c6731738147378729d8920` | 结构、tokenizer、模板、参考权重身份 |
| 首选低位资产候选 | `RadixArk/Qwen4-35B-A3B-NVFP4@7d83fac3c8f038eebf69d6373e332853fb5001a7` | 路由专家 NVFP4、PLE FP8；需做格式适配与精度身份登记 |
| Qwen4 草稿器 | `RadixArk/Qwen4-35B-A3B-Dflash2@cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7` | 五层 DFlash2；使用目标 embedding/head/tokenizer |

revision 来自本轮模型仓库元数据核查；实际下载仍逐文件检查 sha256、大小和 shard 清单。revision 不能替代文件完整性检查。无需为完成 M0 先下载全部几十 GB 权重。[Q01][Q02][Q03]

### 3.2 发布配置的关键结构

| 部分 | 发布配置 | 实现约束 |
|---|---|---|
| 文本主干 | hidden 2048，40 层；30 GDN + 10 QSA | trunk 与 MTP 分开；不能把 GGUF 的 41 blocks 当 41 层主干 |
| MoE | 256 routed experts，top-8；expert/shared intermediate 512 | 专家形状、路由归一化及共享专家 gate 独立核验 |
| QSA | Q/KV heads 16/2，head dim 256 | 分组比 8，不沿用其他模型的 12 |
| Indexer | heads 4/1，dim 128，压缩比 4，token budget 2048 | 选最多 512 个完整块，再保留当前不足 4 token 的尾部 |
| GDN | key heads 16、value heads 32，维度 128，conv 4 | recurrent state FP32；输出 gate 显式 sigmoid |
| HC | 4 streams，低秩 256 | 子层前合流、子层后注入、最终 mixer 都需对齐 |
| PLE | n-gram 3，8 heads/ngram，embed dim 2048，128 parts | 二／三元哈希查表；层号和 shard 规则以参考代码／tensor 映射核对 |
| PLE 卷积 | kernel 4，dilation 3 | 历史长度为 9，不能套 GDN 的 3 行历史 |
| 位置／词表 | 最大位置 1,048,576；vocab 248,320；部分 RoPE 0.25，theta 10,000,000 | 实测容量另登记；文本位置与 mRoPE 入口明确 |
| 输出 | embedding/head 不绑定 | 不能因节省内存擅自共享两矩阵 |

配置源中的 `layer_types` 为 `full_attention`；参考实现可将有 indexer 的该类规范化成 `indexed_attention`。加载器须理解发布版本的含义，不能看见 `full_attention` 就忽略 QSA；也不能把未知字符串默认归入 GDN。配置的 `ple_layer_ids=[2]` 与 tensor 路径 `layers.1.ple` 的编号差异，要通过显式映射解决。[Q01][Q04]

### 3.3 必须修正的既有假设

| 问题 | 本轮核实结果 | 对计划的影响 |
|---|---|---|
| “现有 Qwen 分支改配置即可” | 现有 `qwen35.rs` 不含 QSA/HC/PLE/Qwen4 MoE，层类型是简化 bool 分派 | 独立 Qwen4 spec/session，不在旧分支塞隐式判断 |
| GDN 输出门 | `qwen.cu` 现有输出归一化乘 SiLU；Qwen4 发布配置是 sigmoid | 新增明确 gate 入口，保留旧模型行为；不能全局把 SiLU 替换成 sigmoid |
| DFlash2 只差 tap 数量 | 还差 mask、norm、softcap、target head/embedding 及状态协议 | 新建 target adapter 和草稿语义合同 |
| NVFP4 已有即兼容 | 现有 GGML NVFP4 约定不等于 ModelOpt W4A4 | 分别验证数值编码、各层 scale、输入量化、累加与布局 |
| IQ4_XS 已有 | 仅有格式元数据，未见可直接运行的对应 GPU 算子／完整 dequant | 不将 IQ4 路线列为零成本后备 |
| NInfer #400 仍是 synthetic | 已于北京时间 12-04 17:41 合并，并增加发布实权重的 A6000 检查 | 可作新的独立参考；它的硬件／量化结果仍不转写成本机数据 |
| Ada 不能用 NVFP4 KV | vLLM 当前参考有 SM89/90 sparse paged 路径 | 可借鉴软件实现；仍不能声称 4090 有 Blackwell 的原生 FP4 算术 |

来源：[E01][E02][E03][E04][E06]、[Q01][Q03][R01][R02]。NInfer 状态以本轮 GitHub API 的 merge 信息及固定 head 为准；网页检索缓存仍可能返回早期 synthetic 正文。

### 3.4 外部引擎的角色

- **Transformers 的固定实现：** 模型结构与小型独立 reference 的首要来源，尤其 HC、PLE、GDN gate、QSA 选择规则。允许较慢的 CPU／小层参考。
- **SGLang / RadixArk：** DFlash2 特征抽取与推理语义、ModelOpt 资产的参考。不能只凭草稿 config 猜测 tap 的前后位置。
- **vLLM / FlashInfer：** QSA、NVFP4 KV、主存 PLE 和真实精度分工的实现参考。PDL、tcgen05 等硬件路径不能整体搬到 SM89。
- **NInfer / llama.cpp：** 发布 GGUF、模板、量化格式与独立输出交叉检查。只在同一资产／精度口径下比较实现误差。
- **Strata #7774：** trunk/MTP 拆分、fused tensor 行切分、tokenizer 与 QSA 分组的参考；不成为本项目运行时依赖，也不需要等待它合并。

参考项目运行慢并不影响 oracle 价值。选择一个主 oracle 和一个结构独立的交叉核对来源即可，避免为建立基线同时移植多套服务框架。[Q04][R01][R02][R03]

---

## 4. 既有成果如何进入新后端

### 4.1 可复用资产及边界

| 已有成果 | 复用内容 | Qwen4 必须新增的验证 |
|---|---|---|
| GPU driver/stream/graph、内存基础模块 | 设备、分配、图生命周期与预算组件 | 新形状、buffer owner、pointer generation、graph key |
| Qwen GDN、现有 MoE/quant 算子 | 底层算子和已有 SM89 实现经验 | gate、head 分组、scale、累加路径与真实 Qwen4 层 |
| T17/T25/T44 | 位置与物理行分离、状态反例、长上下文方法 | QSA partial blocks、GDN、PLE、draft 的完整状态 |
| T45/T50/T54 | plain/verify、位置 RNG、独立提交 oracle | 新模型所有行数／接受长度；不继承旧 PASS，不继承 C1K rho=0.75 |
| T59/T60 | HTTP、工具事件、任务评测设施 | Qwen4 模板、thinking、SSE、budget、取消及模型选择 |
| T63-A | `plan/run/verify/replay`、清单哈希、逐例完整性与负控 | 增加 q4 资产／状态／数值配方；GPU 执行适配另做 |
| Corpus 与历史研究 | 来源锁定、论文批次、失败记录 | 新模型新的 hypothesis/identity/receipt |

当前 `runtime::StepModel` 是原型，API worker 仍直接依赖 Inkling Session，`kvcache` 仍是占位；不能把设计文档里的通用缓存／调度能力当成已经接通。`mem` 中已有预算、池和 arena 可复用，但初版不强制改成全新 paged/VMM 架构。[E08][E09][E10]

T63-A 当前只有 t62、t53 两种 CPU 配方。扩展它的配方与回执更合适，不另造一个通用实验平台。GPU 回执接入是新增工作，不能写成现成功能。[L08]

### 4.2 保留历史结论

以下项目的已有判定不被 Qwen4 计划覆盖：R17 对部署 A1 是 NO_GO；T58 LoopCD-Hidden FAIL、A4 early exit HOLD；K22-A2b FP8 PV NO_GO；T57 草稿 head 低位、T62 草稿导入跳过已有 NO_BENEFIT；LPW03 仍是待 LPW07 确认的弱 SIGNAL。Qwen4 原生 QSA 与给 Inkling 新增启发式远块稀疏不是同一实验。[L01][L02]

既有低精度、融合或跳算只作为候选库。先取得 Qwen4 profile，再决定是否复用某个实现；不能把历史 kernel 收益相加，也不能把旧失败换名称重新安排。

T60 R01 的历史结果和 API 每请求 reset 表明，当前不能宣称已经有有效的跨请求前缀复用。新模型初版 reset 是明确支持的工作方式；前缀缓存另立状态完整性任务。[E08][L01]

---

## 5. 基础架构：小而清楚的七项合同

### 5.1 模块关系

```mermaid
flowchart TD
    A["模型资产与配置"] --> B["TensorCatalog 与精度合同"]
    B --> C["Qwen4 ExecutionPlan"]
    C --> D["Qwen4 Session 与状态事务"]
    D --> E["普通推理 CLI"]
    D --> F["DFlash2 TargetAdapter"]
    F --> G["Verify 与提交"]
    G --> D
    E --> H["薄 API 后端"]
    D --> H
    I["Oracle 与回执"] -.-> C
    I -.-> G
```

图中的模块是新增职责划分，不要求每一框变成独立 crate。先放在 `crates/model/src/qwen4/`，真正被第二个后端使用后再提取共享类型，避免提前重构 Inkling 热路径。

### 5.2 七项合同

| 合同 | 必须明确的内容 | 后续扩展价值 |
|---|---|---|
| **ModelSpec** | 发布结构、层类型、gate、norm、RoPE、PLE、tokenizer、MTP 分界；未知项报错 | 新 Qwen4 变体不会依赖隐式默认 |
| **TensorCatalog / WeightSource** | 语义名称、源 shard、shape、布局、dtype、量化编码与 scale、读范围、用途 | 容器格式和模型前向解耦 |
| **NumericsProfile** | 每算子权重／激活／累加／输出精度，KV/indexer/GDN 状态精度，采样处理顺序 | 能区分实现误差与目标改变 |
| **ExecutionPlan** | 物理权重层、逻辑 visit、state slot、操作顺序、tap 位置 | 给未来训练后的循环变体留位置 |
| **StateTxn** | 已消费边界、provisional 写入、提交／回滚、异步拷贝所有权 | DFlash2、MTP、前缀快照共用可靠边界 |
| **MemoryPlan** | 常驻、临时、装载峰值、图与事务、主存和 staging；准入拒绝原因 | 24 GiB 下可预测地加入新功能 |
| **RunManifest / Receipt** | 源码、资产、精度、设备、样本、reference、原始数据、完整性与判定 | 可重现、可审查、可回退 |

### 5.3 建议文件布局

| 建议新增位置 | 职责 |
|---|---|
| `crates/model/src/qwen4/config.rs` | 解析发布配置、规范化标签、显式验证 |
| `crates/model/src/qwen4/plan.rs` | 40 层执行与状态／tap 映射、plan fingerprint |
| `crates/model/src/qwen4/weights.rs` | 语义 tensor catalog 与加载 |
| `crates/model/src/qwen4/precision.rs` | 数值配置与可用 kernel capability |
| `crates/model/src/qwen4/state.rs` | GDN、QSA、PLE 状态及事务 |
| `crates/model/src/qwen4/session.rs` | 普通 prefill/decode、reset、snapshot、调试输出 |
| `crates/model/src/qwen4/taps.rs` | draft 特征契约、顺序、位置与容量 |
| `crates/model/src/qwen4/draft.rs` | Qwen4 DFlash2 adapter 与兼容性检查 |
| `crates/loader/src/safetensors_set.rs` | 多 shard 目录索引、范围读取；新增接口保留旧单文件行为 |
| `crates/kernels/src/qwen4.rs`、`crates/kernels-src/cu/qwen4.cu` | Qwen4 必需的新算子入口 |
| `crates/cli/src/qwen4.rs` 或独立 bin | inspect、memory-plan、generate、dump、verify |
| `bench/qwen4_reference/` | 固定参考、fixture 生成、差分和故障注入 |
| `docs/qwen4/` | ADR、状态／精度合同、能力表、运行说明 |
| Lab `tools/qwen4/` | 集成现有回执设施的 q4 配方；复用 T63 基础 |

这是职责建议，不要求机械拆成上述全部文件。小文件可合并，但模型语义、资产读取、状态和数值策略不能纠缠在一个巨型加载／forward 函数里。

### 5.4 ExecutionPlan 的最小要求

初版只生成 `pass=0` 的 40 层静态计划。每条记录至少含 `weight_layer_id`、`visit_id`、`state_slot`、`layer_kind`、PLE 注入位置和可选 tap。MTP 单独建 plan，不混入主干。未来循环变体可以多次引用同一个 weight layer，但是否共享状态由新模型合同明确，不能由“权重相同”自动推导。

Qwen4 的计划类型先独立实现，避免为它提前完成／重写现有 Inkling T23。等两个模型的映射稳定后，再提取小型共享记录类型；原 Inkling slot 编号和 graph 行为保持可回归。[L01][E01]

### 5.5 类型与能力边界

区分 `TokenPosition`、`PhysicalRow`、`WeightLayerId`、`VisitId`、`StateSlotId`。大容量索引与字节偏移用检查过的宽整数，局部 CUDA 索引必须先证明范围。不要用一个 `usize` 在 layer、visit、token、ring row 之间隐式互换。

能力表明确 `text/plain/spec/stream/tools/vision/prefix_restore/max_verified_context`；未完成能力明确拒绝或回退到同一模型的已验证 plain。不能把图不支持、dtype 不支持或未知配置静默转成另一模型行为。

共享 kernel 优先增加显式入口或显式参数。例如 `GateKind::Silu/Sigmoid` 由模型 spec 选择，而非读取全局环境变量猜测模型。旧入口维持原语义和默认调优策略。

---

## 6. 模型算子：先把发布语义实现完整

### 6.1 GDN

复用现有投影、短卷积和 recurrence 的实现经验，但逐项对齐 Qwen4：Q/K 的归一化、key/value head 分组、A/时间步变换、beta、FP32 recurrent state、输出 gate 与归一化权重。这里至少存在三个不同激活位置：卷积的 SiLU、beta 的 sigmoid、输出 gate 的 sigmoid，不能用一个全局激活函数替代。

Qwen4 大部分 RMSNorm 使用 `1+w` 参数语义，GDN gated norm 使用直接权重；DFlash2 又有自己的普通 norm。引入 `NormKind` 或同等显式说明，并在 tiny reference 中使用非零、不相等的权重，使“恰好为零初始化”的错误不能通过。[Q04][E03]

首个 CPU 测试应选择能区分 sigmoid/SiLU 的正负 gate 输入。CUDA 测试再用真实权重小切片比较 gate 前、gate 后、state 更新和层输出。完整模型差分不能代替此测试。

prefill 的 chunk recurrence 与 decode 的逐 token recurrence必须在同一精度合同下验证；不要把 Inkling 已通过的 GEMM 累加默认直接当作 GDN 的合格实现。

### 6.2 QSA 与 indexer

初版将 QSA 拆成三个能单独验证的部分：

1. **Indexer 状态与选块：** 读取 raw key，按当前 query 可见的完整 4-token 组以FP32求均值，再转回该路径dtype、做norm；RoPE使用组首token的绝对位置。四个query head各自dot后ReLU，求和再除以√128，选择top blocks；余下不足4个token的尾部按参考语义保留。
2. **选择结果转为有效 token 集合：** 校验绝对位置、因果关系、重复、无效槽、当前 partial group 与容量边界。
3. **Sparse reader：** 使用被选 K/V 做真正的注意力，保留发布模型的 norm、位置、gate 和数值处理。

完整块最多选 512 个；加上不足 4 token 的尾部，临时选择数组要允许 **2048+3** 个位置。不能把 `indexer_budget=2048` 当作所有情况下数组的绝对上限。短前缀要处理可选块不足的情况。[Q04]

**稀疏读取不等于稀疏保存。** 将来 query 可能选择任意历史块；初版保留全部有效 QSA K/V。只保存本轮 top-k 会改变模型。Indexer 的完整块表示、未满块 raw keys、位置和有效长度同样属于状态。

v0 先使用清晰的 indexer 与 sparse reader 分离实现，可借用固定 FlashInfer 版本作独立对照。若通过 C ABI 接第三方 kernel，封装在小 backend 内，锁定工具链与版本；正式运行时不因此引入 vLLM 的调度器。SM89 分支与 SM100 PrimTS/tcgen05 分支必须明确区分。[R02][R04]

在 reference 上选择相同的 top-k 集合后，浮点加和顺序仍可能不同。逐项输出选中集合、分数、边界 margin 和最终 attention，先定位是离散选块差异还是 reader 算术差异。tie 处理要确定，并记录与官方 reference 的约定差别；不能通过放宽整模型 KL 掩盖长期选错块。

### 6.3 四流 gated residual / Hyper-Connections

每 token 残差宽度为 `4×2048`，子层输入收缩到 hidden 2048，再将子层输出注入四流；输出前还有模型定义的 mixer。把 pre-norm、gate 的低秩投影、注入、残差相加顺序写入逐算子 reference，不直接拿通用 Hyper-Connections 或 Sinkhorn 实现替换发布模型的 gated residual。[Q04][P02]

四流 residual 通常是当前 token／当前 batch 的工作区，不因名字含“connection”就给每个历史 token 分配永久 checkpoint。真正跨 token 的 PLE 卷积状态则需要保留。未来循环变体是否携带 HC 工作状态，作为新模型执行计划单独定义。

HC 在本文专指 Hyper-Connections，与旧 Strata 实验中 host cache 的缩写不同。

### 6.4 PLE

PLE 不是普通 embedding 的可选增强。其 16 个 n-gram heads 分别有 modulus/offset，各头 row width 128，拼接后得到 2048 维。需要固定哈希 seed、整数溢出规则、SplitMix64 multipliers、各头 prime、offset、padding 和 EOS 边界处理。发布配置、权重中的常量和参考代码应三方一致；不由“10M × 2048”自行猜表的索引方式。[Q01][Q04]

CPU 第一版建立如下小型 reference：

- 用完整 token ID 序列得到二／三元 n-gram IDs，验证大 ID、重复 token、开头不足历史及 EOS 附近情况。
- 用带可辨识数值的假表核对 head/part/row 映射，故意交换两头必须被检出。
- 核对 PLE key/value 投影、每流 norm 与 gate，再核对 **dilation=3、kernel=4、历史9行** 的卷积。
- 对同一前缀分别一步输入、整段输入、不同 chunk 输入，比较 token history、卷积历史与输出。

PLE 表是只读资产，host 侧缓存命中／淘汰不改变语义；token history 与卷积 state 会改变未来输出，必须进入事务。异步 n-gram 行预取的 buffer 需要 run/transaction generation 和完成事件，拒绝或取消后不能让旧拷贝覆盖下一轮 staging。

### 6.5 MoE、embedding 与输出 head

对 routed/shared 分支分别检查：router 的计算 dtype、softmax/top-k 顺序、是否归一化 top-k 概率、共享专家 gate、专家编号、gate/up/down 的融合顺序和输出加和。只做 expert GEMM 正确还不足以证明 MoE 正确。

测试包含重复路由、全部 token 同一 expert、不同 token 的 expert union、top-k 边缘 near tie、32 行等非标准小投影及较大 vocab 尾部。保留 tie 与 router margin，禁止 silent clamping 或把词表取两个模型的最小值。

embedding 与 head 在发布配置中不绑定。若为适配显存新增 Q8 head/embedding，必须成为独立数值档与质量任务；不在初始 loader 中偷偷量化。DFlash2 共享目标的实际 head/embedding 时，必须拿到正确的 target view，而非假定与 Inkling 的 token norm 相同。[Q01][E02]

### 6.6 tokenizer、模板和文本位置

固定 tokenizer 文件、特殊 token、chat template 及 generation 配置的 hash，建立中文、Java、代码块、多轮工具、thinking on/off 的 byte/token fixtures。使用官方发布模板作为语义来源；GGUF 的 `pre=qwen4`、ignore-merges 映射只在 GGUF adapter 中处理，不能不加区分地改所有 tokenizer。[Q01][R01][R03]

模板的 `<think>…</think>` 与工具 token 影响输出通道和停止行为；首版不能仅靠字符串碰巧相似。纯文本输入明确使用文本位置映射。暂不支持图像／视频时，接口应拒绝相应内容类型，而非忽略媒体后声称成功处理。

---

## 7. 权重、量化与内存基础

### 7.1 首选资产路线与备选

**首选从 RadixArk NVFP4 的多 shard Safetensors 建立只读导入器。** 原因是当前引擎已有软件 NVFP4 算子，可以减少同时引入 IQ/K 系列算子的工作。但适配是明确的工程任务，不因格式名字相同而自动成立。

| 路线 | 使用位置 | 准入条件 |
|---|---|---|
| 官方 BF16 的小 tensor／层切片 | 结构 oracle、norm/gate/hash/单层对照 | 流式读取，不要求64GB主机装下完整BF16模型 |
| RadixArk NVFP4 + 明确的 weight-only 计算档 | 首轮4090主干候选 | 重建数值、scale/fusion、activation/accumulator合同均通过 |
| 同资产的 W4A4 语义 | 后续相同官方配置的对照／优化 | 输入QDQ与每级scale实现完整，重新验收 |
| Unsloth GGUF / IQ4或Q4K | 独立输出参考；必要时后备资产路线 | 只有首选被具体格式／容量问题阻塞，才另估完整kernel和converter工作量 |

不同时建设两套生产格式。若原始资产在首选路径不可兼容，先用证据记录阻塞 tensor、尺度和成本，再做一次路线决策，避免边写 loader 边不停换权重。

### 7.2 格式合同

对每类 quantized tensor 记录：packing 顺序、codebook、block size、scale dtype/shape/axis、全局／逐 expert scale、融合切分与重排规则、padding 和非有限值处理。

ModelOpt NVFP4 权重通常按 `E2M1 × weight_scale(E4M3) × weight_scale_2(FP32)` 重建。融合 gate/up 时，不同部分可能有各自尺度；不能把整个大矩阵简化成一个全局数。原 checkpoint 的输入 activation 也配置为4bit，因此直接使用16bit激活是一种新的数值配置。[Q02][H01]

权重 NVFP4 与 Qwen4 QAT KV 的 NVFP4 是不同合同。后者的参考 store 路径有自己的每16值 scale、rounding、clamp 和 nibble 顺序；不能拿权重的 `weight_scale_2` 套到 KV。[R04]

### 7.3 数值档分阶段

建议登记以下档位；名字是本计划约定，执行时可调整，但语义不可含糊：

| 档位 | 用途 | 约束 |
|---|---|---|
| `Q4-STRUCT-REF` | tiny/小层 FP32或FP64结构参考 | 独立公式、非退化输入，检查拓扑和状态 |
| `Q4-W4A16-REF` | 首个4090候选 | 原NVFP4权重按准确scale重建；激活舍入显式；FP32累加为起点；GDN state F32；QSA先16bit参考缓存 |
| `Q4-W4A16-KV4` | 经过M1后扩容量 | 只替换已验证的QSA KV存储／读取，独立indexer精度；对照相同QDQ reference |
| `Q4-W4A4-*` | 官方量化语义兼容性研究 | 输入激活QDQ完整；新identity，独立质量／性能门 |

“W4A16”是必须实现并验证的合同，不是对当前 `Gemv` 自动路径的描述。现有某些路径会量化激活、改变累加或选择小批 kernel；新后端必须验证实际命中路线，并拒绝不符合该档位的 dispatch。A16 使用 F16 还是 BF16、内部投影是否为其他已登记格式，都落实到每算子表。不能只在日志打印一个总称。[E04]

官方 W4A4 的分数或 DFlash2 接受长度不能作为本项目 W4A16 的实测结果。结构正确、量化表示损失、kernel 实现误差、分块浮点误差分别比较。

### 7.4 多 shard 与语义 catalog

`TensorCatalog` 先扫描配置、索引和 Safetensors headers，再生成所需 tensor 集合；将每个 tensor 标为主干、PLE、MTP、vision或允许忽略的辅助项。必需 tensor 缺失、重复、shape 不符、范围越界、未知scale均拒绝；不能“能找到多少就加载多少”。

读取器应支持有界范围读。现有单文件 positioned-read 能提供基础，不能通过其转换分支为取一行 PLE 先将整个表展开为 `Vec<f32>`。源文件不修改；派生文件按 source hash、转换器版本和数值档命名。[E05][E07]

GGUF 后备 adapter 单独处理 fused tensors、trunk/MTP、层编号和 tokenizer。保持量化行原字节的切分与重新量化是两类操作，结果清单分别记录。

### 7.5 静态显存估算

以下是**由配置计算的原始 payload 下界**，不是设备实测，也不是总显存需求。GiB 统一为 `2^30` 字节，C 是实际分配的 token capacity，包含 prompt、生成空间及必要 slack。

路由专家参数量：

`40 × 256 × 3 × 2048 × 512 = 32,212,254,720`。

每权重4bit、每16权重1字节scale，忽略全局scale和padding时为 **16.875 GiB**。若对全部 routed experts 再建同等大小的 prefill fragment planes，仅两份权重就超过24 GiB。现有 `add_frag` 确实创建额外 GPU 权重平面；新后端必须默认单份布局，并在需要时用有界重排工作区或经预算许可的少量矩阵副本。[E04][Q01]

| C | QSA K+V 16bit | 8bit纯payload | NVFP4值+每16值scale |
|---:|---:|---:|---:|
| 8,192 | 0.15625 GiB | 0.078125 GiB | 0.043945 GiB |
| 32,768 | 0.625 GiB | 0.3125 GiB | 0.175781 GiB |
| 131,072 | 2.5 GiB | 1.25 GiB | 0.703125 GiB |
| 204,800 | 3.90625 GiB | 1.953125 GiB | 1.098633 GiB |

公式为 `10 × C × 2(K,V) × 2(KV heads) × 256 × bytes/value`。表中没有 indexer/raw partial keys、页表、scales的额外metadata、对齐、临时gather、事务和Graph。8bit列不含其scale；NVFP4列也不含实现额外开销，不能用本表覆盖运行时账本。

其他必须逐项统计的开销：

- **GDN recurrent state：** `30×32×128×128×4 = 60 MiB`；另有卷积历史。8份额外完整state为480 MiB，不能隐去。
- **DFlash2 BF16权重：** 参数数395,158,784，对应原始权重约0.736 GiB；loader转换或副本另外统计。
- **DFlash2 KV：** 纯2048行约10 MiB；实际ring须加chunk、verify和生命周期slack，不能硬报只有10 MiB。
- **非路由权重：** embedding/head、shared expert、router、GDN/QSA、HC、PLE projections和norm，按tensor manifest求和。
- **临时工作区：** MoE分组、prefill、indexer/top-k、dequant、repack、logits、tap、回滚、采样和probe。
- **装载与图：** 转换峰值、旧新buffer短暂共存、graph capture/replay、allocator与CUDA context。

现有 `GemvMatrix::bytes()` 不能当全部显存账本，连小项 `mat_scale` 都未计入；使用真实 allocation ledger 加设备峰值互相校核。[E04]

### 7.6 主存 PLE 与装载峰值

PLE 约20B参数；FP8原始表的数量级约20GB。128 parts 不表示128份副本，也不表示可以只加载一个part。64GB主机要避免同时保留完整BF16模型、packed副本、F32展开表和转换输出。

v0 采用只读文件／分片范围读取及**有界 pinned staging**。允许主存缓存热行，但不默认将整张表锁页。优先合并一个chunk的行请求，必要时去重；不要为优化CPU查表先建立庞大通用缓存框架。冷读取、热页缓存和预取成本分别测量，不清系统page cache影响其他任务。

内存计划同时列 device bytes、host RSS/PSS、page-cache热集、pinned bytes和临时转换空间。首次准入使用窗口实测空闲量，并预留明确余量；建议初版device至少保留1 GiB未分配空间作为起始工程预算，实际以分项账本和峰值校准，不从旧实验的23,500 MiB门照抄。

请求准入还要检查输入长度、请求生成上限与verify所需guard之和不超过实际分配capacity。临近上下文／输出上限时，缩小已支持的k桶或走plain；不能为凑满block8读写越界，也不能将guard rows算作已经支持的用户上下文。

若预算不满足，按顺序处理：消除重复权重／大临时区 → 降低prefill chunk或已验收context → 引入单独验收的非路由量化档 → 最后才评估offload／其他格式。每一步的目标身份和是否影响结果都写清。

---

## 8. Session 与完整状态事务

### 8.1 三类数据

| 类别 | Qwen4内容 | 生命周期 |
|---|---|---|
| 不变资产 | 权重、PLE表、hash常量、配置、tokenizer、执行计划 | 模型加载到释放 |
| 已提交语义状态 | GDN SSM/conv、QSA K/V及indexer、PLE历史、已消费token位置、采样状态 | 跨token／跨round，必须可核对 |
| 临时状态／工作区 | 当前HC多流激活、MoE路由scratch、候选行、临时tap、top-k、verify副本 | 当前chunk或事务，不自动进入持久prefix |

将模型状态与缓存元数据分开，但二者在提交时须保持同一有效前缀。纯性能缓存的命中顺序不必逐字节相同；任何能改变后续输出的状态必须相同。

### 8.2 状态清单

| 状态 | 必须保存／恢复的内容 | 容易遗漏的错误 |
|---|---|---|
| GDN | 30层FP32 SSM，短卷积raw history，状态布局版本 | 只回退position；用被拒绝后缀更新的SSM继续 |
| QSA主缓存 | K/V及其scales、逻辑长度、物理行映射 | 只截断K不截断V／scale；访问脏行 |
| QSA indexer | 完整块表示、未满组raw keys、位置／计数、必要scale | 已形成的4-token组包含被拒绝token，单改长度不够 |
| PLE | 最近token历史、9行dilated-conv历史、边界语义 | 只回退token IDs，不回退conv |
| DFlash2 | 已导入target context、draft ring/位置、动态卷积所需上下文 | bonus先导入；拒绝后复用错误tap |
| 采样与输出 | 逻辑生成位置、目标与草稿独立RNG域、stop/parser状态 | draft消耗随机数改变target后续采样 |
| 异步任务 | buffer generation、event和ownership | 旧PLE预取完成后覆盖下一事务 |

### 8.3 唯一的 anchor / consumed 合同

定义 `consumed_end=p` 表示目标已经消费 `[0,p)` 的输入。当前 anchor 位于逻辑位置p，已经由上一轮生成，但尚未送入目标。

验证输入为：`[anchor, d1, …, dk]`，其中 `k≤7`。接受j个draft后：

`consumed_end' = p + 1 + j`。

提交的是 anchor 与已接受draft的状态；下一枚由目标决定的replacement或bonus成为**新anchor，尚未消费**。不要把本轮输出数量、已消费输入数量和draft接受数量混为一谈。

| 场景 | 提交输入 | 新边界 | 下一anchor |
|---|---|---|---|
| j=0 | 只有旧anchor | p+1 | 第一位置目标replacement |
| 0<j<k | 旧anchor+d1…dj | p+1+j | 第j+1位置目标replacement |
| j=k | 全部k+1验证输入 | p+k+1 | 目标bonus |

首个anchor来自prompt末位logits；prompt本身已经全部消费。正常round新输出为j+1枚，但首次输出anchor、EOS/stop和预算截断要在外层分别计数。复用现有独立序列oracle，再加入Qwen4所有状态，而非只比较token数组。[L10]

### 8.4 先做可信的慢事务，再优化

v0推荐如下正确性路径：

1. 在round起点创建完整边界snapshot；只备份会影响未来的状态和可变尾部，权重不复制。
2. 在事务状态上顺序verify，逐行记录target logits与可见性。
3. 确定接受前缀后恢复起点，并按同一plain语义回放 `anchor + accepted_prefix`，再发布新边界。
4. 未接受行的物理字节可保留，但任何合法读取都看不到它们；未满QSA组恢复／重建，异步任务已隔离。

已提交QSA前缀保持只读，provisional后缀使用私有staging或足够的guard rows；ring写入不能覆盖回滚后仍需读取的有效历史。只恢复指针而无法恢复被覆盖的历史不构成合法abort。

该版本有额外拷贝与重算，作为oracle和故障回退，不承诺加速。若内存允许，也可保存逐行state并直接选中接受边界；必须计入额外state峰值。后续批量verify、低秩state修正或压缩checkpoint，都对照这个独立路径验收。

重放只能消费被接受前缀，不能在已有前缀上重复追加anchor。恢复后若无法证明状态完整，丢弃该研究Session并从干净prompt重建同一目标；不得将损坏状态“降级plain继续”。

**重放的副作用边界：** 回放只重新建立forward/state；采样、用户输出、draft context导入和committed trace由事务单点发布。若复用包含sampler的plain step，必须从相同sampler／logits processor快照重放，并证明next anchor与RNG边界一致，不能重复消耗随机数或重复输出。replacement/bonus只发布一次。

### 8.5 API形状与错误处理

建议提供 `begin_verify`、`verify_tokens`、`commit_prefix`、`abort_verify`、`reset`、`snapshot_boundary`；这些是设计职责，函数签名实现时根据Rust所有权确定。

事务handle绑定Session generation和起点，禁止重复commit、跨Session使用、reset后使用旧handle。commit结果返回 `accepted_drafts`、`consumed_inputs`、`next_anchor`、停止原因及有效context边界，避免调用者自行猜计数。

取消、EOS、stop字符串或工具边界发生在一个验证块中间时，只发布与已交付输出兼容的前缀；未输出候选不能进入后续可复用checkpoint。仅因本次Session将被丢弃而允许的内部多算，要在日志中与已提交状态分开。

### 8.6 Graph与prefix的准备

Graph identity至少包含模型／plan／精度指纹、capacity档、prefill或verify行数档、buffer布局与allocation generation、draft身份和probe模式。动态position/valid length作为图输入更新，不为每个token生成新graph key。

初版先eager，再固定bucket图。M1先验收一条chunk路径；不用为了“未来扩展”立即支持全部动态图。captured graph不能引用会被重排／释放的旧buffer。

保存prefix接口从一开始定义完整状态清单，功能暂不接入跨请求缓存。未来prefix命中必须同时匹配token前缀、模型/精度/模板/adapter/plan身份、GDN和PLE末态、QSA索引与draft导入边界；只匹配文本或KV不能判定命中。

---

## 9. Qwen4 DFlash2：核心后续集成

### 9.1 精确兼容性表

| 字段 | Qwen4草稿发布值 | 对当前实现的要求 |
|---|---|---|
| hidden / layers / FFN | 2048 / 5 / 6144 | 与Inkling target尺寸解耦 |
| query / KV heads / head_dim | 16 / 2 / 128 | target QSA head_dim=256，不可共用一个隐式常量 |
| taps | `[19,23,27,31,35]` | 五路，顺序和语义必须核对 |
| block | 8 | anchor+7，不能当8个draft |
| mask | token248077 | 不能复用Inkling200056 |
| RoPE | theta1e7，完整旋转factor1.0，NeoX style | 不套target的partial0.25 |
| window | 2048 | capacity与ring slack分开 |
| norm | `use_gemma_norm=false` | 不沿用target大部分norm的1+w |
| selector | rank256，top16 | 分数、相邻候选修正及选择流程与reference一致 |
| softcap | `final_logit_softcapping=null`，无`selector_softcap_mode`字段 | 不能强制cap30或`after_correction` |
| output multiplier | 1.0 | 不引入Inkling特有倍率 |

来源：[Q03]。配置中的 `is_causal` 不足以单独定义“context和当前block之间”的完整mask；动态卷积、block内可见性和target features都要核对匹配的reference实现。

### 9.2 TargetAdapter

最小adapter提供：有效词表、embedding视图、输出head、所需embedding/norm处理、`FeatureTapSpec`、target block verify与完整事务。新Qwen4草稿路径只依赖这个视图，不通过 `TargetWeights=inkling::Weights` 取得私有字段。初版可以保持旧Inkling DFlash2/Spec原样；只有真正抽取两者共用组件时，才补Inkling adapter与对应回归，不把迁移旧推测栈作为M2前置。

五tap的投影输入维度应由manifest和权重shape共同推导；对顺序、层编号基准、输入还是输出、HC流的收缩方式、额外norm、每个token的绝对位置逐项登记。不能仅把`gather4`改成`gather5`后宣称兼容。

**目前仍需解决的来源缺口：** 模型卡要求带Qwen4 tap capture的特定SGLang构建；本轮已拿到config与资产身份，但尚未确认该构建对应的完整tap实现与数值dump。Q4-11必须取得匹配reference的feature证据，或从训练／导出链核对同一语义，再进入M2 GPU验收。该缺口不阻塞M0/M1，也不能用猜测层末hidden来绕过。[Q03]

补充核查：SGLang固定main `0a5c2c2…` 的Qwen4路径虽有capture配置接口，实际layer回传与外层hidden覆盖仍存在缺口，因此仅升级main不能解除此门。同架构的Inco旧draft补丁采用“zero-based完整层输出、四HC流直接mean、无额外target norm”，可登记为待验证候选；它的tap集合和checkpoint不同，不能直接写成本Qwen4草稿的已证实合同。[R07][R08][R09][R10]

真实feature验收包至少包含各tap的 `[seq,2048]`、按顺序拼接的 `[seq,10240]`、draft fc与hidden_norm结果，覆盖prefill、decode和verify8。目标HC flat宽度8192与该concat宽度不同，应在shape检查阶段拒绝直接误接；形状正确仍需数值证据。

### 9.3 草稿权重与特征生命周期

初版优先保留发布BF16草稿，减少同时改变的变量。若显存确实不足，再登记Q8草稿候选：它只改变proposal时可以保持target验收正确，但接受率和速度必须重新测量。

prefill需要提供草稿实际会读取的有效target context。先做完整正确导入，再验证只导入尾窗的优化；不能把Inkling T62的no-benefit结果当作Qwen4可以跳过状态构建的依据。草稿ring只在target prefix正式提交后扩展；未消费bonus不提前写入target context。动态卷积若按匹配reference仅在block内计算，其scratch不人为扩成跨轮历史；只有真实跨轮依赖进入持久state合同。

### 9.4 验证器与采样

按三步推进：

1. **greedy：** draft只提案，target argmax决定接受前缀及replacement/bonus；对同一plain数值档逐token核对。
2. **目标耦合采样：** 每个逻辑生成位置使用固定target RNG域与相同logits processor；在候选前缀上生成target token并匹配draft。首个不匹配处使用该target token。以独立小词表oracle证明其序列语义，并核对同身份plain路径。draft RNG与target RNG分离。
3. **可选标准rejection：** 只有能取得实际proposal条件分布q、完整支持集及正确的残差分布时才实现。top16的selector分数不能自动当作完整q；论文的无损结论不补足缺失的概率信息。[P04]

同seed是否逐token一致取决于采用的耦合合同；一般rejection sampling的分布正确不要求与另一AR RNG消费方式相同。本文第二步专门选择可核对的目标耦合实现；第三步另做分布检验，不混用判据。

plain与verify共用已冻结的target sampler／processor语义。repetition penalty、grammar/tool约束、min-length/EOS mask等若启用，每个verify行必须使用该行的候选前缀历史，不能对整批应用round起点的同一份历史；首个不匹配后的processor/RNG更新全部丢弃。初版尚未支持的processor应明确拒绝，不能静默忽略。

C1K、rho=0.75、dynamic-K都保留为后续policy实验。先用固定k=1/3/7及plain建立自身成本表，再采用 `E[输出token]/E[轮次时间]` 决策；context导入、state快照、replay、commit、CPU等待和切图全部计入成本。

### 9.5 DFlash2完成门

- 真正来自当前Qwen4 target的五路feature与reference一致，非手工伪造fixture代替。
- 每个k与j的接受／拒绝组合完整，包含block8跨QSA压缩组4的边界。
- 拒绝后继续至少两个round，检测SSM/PLE/indexer的迟发污染；只看本轮token不够。
- plain、顺序verify、批量verify、eager、graph按实际支持组合分别登记。
- EOS/stop/预算/cancel/reset的状态和输出边界通过。
- 报告AL、首位命中、各位置存活概率、round成本、净速度和显存，不能把AL直接当加速倍数。

---

## 10. 验收体系：使错误必然暴露

### 10.1 四层reference，不把误差混在一起

| 层级 | 对照 | 回答的问题 |
|---|---|---|
| S：结构 | 小型独立FP32/FP64公式 ↔ 固定官方结构实现 | gate、norm、hash、选择和状态是否实现同一计算 |
| Q：表示 | 相同精度reference下BF16资产 ↔ 实际量化资产／QDQ | 量化和KV格式本身改变多少 |
| K：实现 | 实际量化字节的reference ↔ 自有kernel | packed/scales/算术实现是否正确 |
| X：执行 | 相同target identity的step ↔ chunk/verify/graph | 分块、推测与图是否改变目标或状态 |

不能将S/Q/K/X的全部差异汇成一个KL后放行。独立reference不能调用待测CUDA函数重算“正确答案”；loader reference也不能复用同一错误索引器。tiny synthetic用于定位结构，真实发布权重用于集成验收，两者都需要。

### 10.2 数值门的冻结方式

离散项必须精确：token IDs、hash IDs、tensor mapping、有效前缀、可见性、接受计数、事务身份和负例判定。浮点项按算子和dtype登记 `atol/rtol`、normalized-L2、最大绝对误差及最终logit/KL门，不能复制Inkling的原始阈值。

Q4-01在看新候选结果前完成以下过程：

1. 固定reference代码、实际量化定义和小型非退化fixture。
2. 测reference自身重复误差及明确允许的执行顺序差异；按operation family校准，不将模型量化损失混入kernel容差。
3. 登记容差的来源、上限、样本清单和错误对照，冻结 `gate_contract.json`。
4. 确认错误gate、错scale、漏回滚等负例都会失败；容差若使这些错误通过，合同无效。
5. reference缺失或阈值无法解释时标BLOCKED，先补reference；不得看到candidate结果后反向放宽。

同一内核同输入重复、纯metadata改动、旧Inkling默认路径，可用更严格的逐字节／token一致门。跨后端浮点比较记录top-1 margin和差异位置；near tie可解释但不能无限免责。M2若不能证明batch verify保持所声明的target算术，先使用顺序verify，不能把少量样本的greedy相同说成全局精确性证明。

### 10.3 必须覆盖的状态与结构矩阵

| 领域 | 正例覆盖 | 必须检出的负例 |
|---|---|---|
| 配置／资产 | 发布配置、shards、权重形状、MTP/vision分类 | 未知层标签、漏scale、重复tensor、超界offset、主干41层误判 |
| 量化 | 正负、0、最大值、最小scale、不同expert尺度、尾行 | nibble互换、丢`weight_scale_2`、gate/up尺度混用 |
| GDN | step/chunk、30层状态、输出gate、conv历史 | SiLU替代sigmoid、SSM未恢复、错value-head映射 |
| QSA | 长度1/2/3/4/5/7/8/9；2047/2048/2049；不足／超过512完整块 | 读未来、漏partial尾部、重复位置、错组首RoPE、拒绝后污染完整组 |
| HC | 非对称四流、各层合流／注入、最终mixer | 直接平均替代模型HC、流顺序错、漏最终mixer |
| PLE | 开头、重复token、EOS、跨chunk、dilation=3且9行历史 | 错head offset/prime、按普通conv4、只恢复token IDs |
| Spec | k=1…7、j=0…k共35组合；另有plain；跨round | 漏anchor、bonus提前消费、全候选提交、错draft context |
| Ring／容量 | wrap前后、capacity边界、dirty sentinel | 无效行可见、scale旧版本、长度off-by-one |
| 生命周期 | A→reset→B→reset→A；cancel/error/EOS | 旧graph/txn handle、旧异步预取覆盖新请求 |
| 采样 | temperature/top-k/top-p及tie规则、目标/草稿RNG域 | proposal消耗target RNG、processor顺序改变、候选裁剪伪装q |
| HTTP | streaming与非streaming、tool ID、thinking、budget | chunk重复/丢失、错误final channel、断连后仍提交脏prefix |
| 证据 | 完整清单、输入／源码／产物hash、非零失败退出码 | 缺case、重复case顶替、NaN、空日志、负控未执行仍PASS |

QSA“2048-token budget”和“4-token compression”的边界分别测试。`verify=8`可能跨两个以上压缩组的边界状态；不能沿用只支持4行的早期实现限制。

### 10.4 测试量分层

CPU层完整展开组合，GPU层先跑小尺寸、真实小切片与代表性边界，再扩完整模型。首轮无需在每个200K前缀上穷举全部35接受组合。

建议冻结三份不同用途的数据：

- **开发／诊断集：** 可反复查看，用于定位错误与实现调试。
- **数值验收集：** 固定token前缀、观察位置和中间态；每次候选看结果前冻结，不用于量化校准或挑kernel阈值。
- **工作流smoke集：** 建议24个公开／新建小任务，8个Java、8个工具协议、4个中文、4个数学；与LPW07隔离。该规模只检查集成退化，不证明Qwen4能力全面优于Inkling。

长prompt只在指定观察位置保存全vocab logits和必要中间态，不导出全部token×所有层的全量张量。观察点至少包括首token、chunk前后、QSA压缩组边界、生成1/2/8/32/128位及拒绝后两轮。

所有case由配方生成清单，报告使用实际独立输入数；不能为了凑数重复同一输入。参考、候选、已知错误版本的执行结果分别保留。

### 10.5 初版与性能采用的不同门

| 判断 | 通过要求 |
|---|---|
| 基础合同M0 | 关键语义、资产和资源无隐式默认；CPU oracle/负控/完整性通过 |
| 普通推理M1 | 真实完整主干、指定容量、数值和状态合同、可回放日志、旧默认回归 |
| 推测功能M2 | 匹配的真实draft/taps、事务与采样合同、同target plain回退 |
| 服务M3 | 模型专属协议正确、取消与错误处理、真实小任务运行完整 |
| 性能采用 | 同身份、同窗配对；总请求时间含全部成本；预先登记的收益与非退化门 |
| 能力优劣 | 独立较大任务集、相同任务与预算口径、失败/超时在分母、置信区间 |

性能门建议沿用项目“先测噪声，再冻结收益下限”的方法。一个可供冻结的起点是：典型负载总墙钟中位改善超过3%，且置信区间不跨零；不满足则保持plain或旧配置。**这是新候选的建议合同，不改写已有K22各自不同的阈值。** 显存节省若解决实际容量问题，可以独立成立，不必硬凑速度收益。

---

## 11. 可执行任务分解

### 11.1 依赖总表

| ID | 交付 | 依赖 | 可并行部分 | 里程碑 |
|---|---|---|---|---|
| Q4-00 | 快照、ADR、分支／资源隔离方案 | 无 | 控制机只读 | M0 |
| Q4-01 | 主reference、模型合同、测试清单／门 | Q4-00 | 与资产header分析并行 | M0 |
| Q4-02 | typed config、多shard catalog、inspect | Q4-01 | CPU实现 | M0 |
| Q4-03 | 精度adapter与完整memory-plan | Q4-02 | CPU真实格式小fixture | M0 |
| Q4-04 | ExecutionPlan、状态oracle、事务协议 | Q4-01 | 与Q4-02/03并行 | M0 |
| Q4-05 | HC与PLE reference/实现 | Q4-02/04；真实GPU验证另需Q4-03及窗口 | CPU先行；GPU后置 | M1 |
| Q4-06 | GDN适配与显式norm/gate | Q4-02/03/04 | 与Q4-05/07并行开发 | M1 |
| Q4-07 | QSA/indexer与sparse reader | Q4-02/03/04 | 与Q4-05/06并行开发 | M1 |
| Q4-08 | MoE/head、完整session与CLI | Q4-05/06/07 | 结构壳可提前 | M1 |
| Q4-09 | 真实8K普通推理验收 | Q4-08、GPU窗口 | 依赖完成后串行 | M1 |
| Q4-10 | chunk/reset/可选graph、Inkling回归 | Q4-09 | CPU证据复算可并行 | M1完成 |
| Q4-11 | Qwen4 DFlash2特征与语义reference | Q4-01；真实dump需M1 | 来源定位/CPU加载可提前 | M2 |
| Q4-12 | target block verify与完整state txn | Q4-04/10 | CPU exhaustive可提前 | M2 |
| Q4-13 | 五tap DFlash2与greedy多轮 | Q4-11/12 | GPU串行 | M2 |
| Q4-14 | 耦合采样、成本回执与回退 | Q4-13 | 离线sampler oracle可提前 | M2完成 |
| Q4-15 | 薄API后端与协议 | plain需Q4-10；spec另需Q4-14 | plain API可与M2并行，GPU串行 | M3 |
| Q4-16 | 初步集成总验收与交接 | Q4-14/15 | 文档、回执复核 | M3完成 |

长上下文、性能默认切换、MTP、循环／训练扩展使用第13章的后续任务，不混入M0—M3的完成百分比。

### 11.2 Q4-00：快照与隔离

**实施：** 读取最新main、07、CHANGELOG、运行合同；保存差异；建立独立worktree规划、构建／模型／run命名；登记共享文件冲突矩阵。整理一页ADR，明确自有后端、文本主干、NVFP4首选、M1/M2/M3边界及后备路线触发条件。

**交付：** `source.lock.json`、`adr-001.md`、`resource_policy.json`、`queue_handoff.md`，以及隔离环境生成并冻结的Cargo依赖lock及hash。固定基线树未提交`Cargo.lock`，不能在干净工作树中直接假定`--locked`可用；有依赖变更时重新冻结，再进入比较。

**验收：** 无远端服务／队列变更；既有LPW/K22资产路径和二进制明确；后续GPU任务没有自动启动条目。合并／部署与仅创建分支分开。

### 11.3 Q4-01：模型合同与reference

**实施：** 固定官方配置、tokenizer/template、模型结构实现与quant解释；建立norm/gate/PLE/QSA差异表；定义layer/visit/tap编号；选择主oracle及独立交叉来源；冻结验证方法和初始测试清单。

**交付：** `model_contract.json`、`numerics_profiles.json`、`reference.lock.json`、`gate_contract.json`、初版fixture生成器。

**验收：** 每项必需语义都有来源或明确BLOCKED项；不存在“full_attention=普通attention”“其他label=GDN”等静默假设。缺失DFlash tap细节只阻塞Q4-11，不阻塞已完整定义的plain。

### 11.4 Q4-02：配置、catalog与inspect

**实施：** 解析发布JSON和shard索引；构造语义tensor清单；检查shape、offset、scales和用途；提供不初始化CUDA的inspect/memory输入导出。将MTP/vision分类为不在本次文本执行集合内，而不是假装不存在。

**交付：** 新loader模块、小型多shard fixtures、错误case、tensor覆盖报告。

**验收：** 必需tensor覆盖100%；重复、截断、缺scale与未知shape明确失败；读取PLE一行的测试能证明没有先展开整表；资产错误不导致大额预分配。

### 11.5 Q4-03：量化adapter与内存账本

**实施：** 对ModelOpt NVFP4、FP8 PLE和非量化tensor分别实现重建；验证per-expert/per-half/global scale；记录source/storage/compute三种dtype；生成load/runtime/verify峰值预算。先支持一个数值档。

**交付：** block级解码oracle、重排可逆检查、`memory-plan.json`、`allocation-ledger.json` schema。

**验收：** 错scale/nibble负例全部失败；无全专家双份fragment；主存及装载峰值有上限；不靠文件总大小估显存。不兼容格式明确拒绝，不能默默再次量化。

### 11.6 Q4-04：执行计划与状态oracle

**实施：** 建40层计划；实现tiny状态机和独立sequence oracle；加入GDN、QSA partial group、PLE9行、draft context与异步generation；先实现snapshot/replay协议。

**交付：** `state_contract.md`、`execution_plan.json`、CPU property/负控配方；复用T63的清单和回执格式。

**验收：** k=1…7和j=0…k全覆盖；错误commit、漏状态、reset旧handle、未结束预取均被检出；CPU PASS不能记成GPU事务已通过。

### 11.7 Q4-05/06/07：模型必需算子

三条开发线可在文件所有权清楚时并行：HC/PLE、GDN、QSA。每条都先有独立CPU reference，再有真实权重小切片GPU验证；新的CUDA入口不修改Inkling默认选择。

**共同交付：** typed参数、CPU oracle、CUDA入口、逐中间态diff、明确shape/capability范围。

**各自硬门：** Q4-05检出错HC流／PLE哈希与dilation；Q4-06检出gate/归一化/state错误；Q4-07检出选块、组首RoPE、partial group、causal越界和reader错误。任何一项未通过，Q4-08只能做结构连接，不能宣称完整模型可用。

### 11.8 Q4-08/09：完整普通推理

**实施：** 对齐MoE与head，将所有组件接入独立Session；实现prompt prefill、一步decode、reset、选定位置logits/中间态dump；装载真实主干和PLE。GPU准入先读memory-plan，再实际分配、记录峰值。

**交付：** 完整CLI、8K范围的真实模型运行、覆盖tensor表、首token与连续生成差分、资源记录。

**验收：** 所有必需组件实际命中；非随机真实权重；多个输入类型正常结束；reference差异满足已冻结合同；同Session重置重放通过。只运行4层slice或关闭PLE只能算组件测试，不能算M1。

### 11.9 Q4-10：chunk、graph与旧模型回归

**实施：** 接chunk prefill，测试不同分块、最后不足块及chunk后的decode；图先用单一稳定bucket。graph若尚未通过，可显式关闭并交付eager M1，不阻塞正确性基线；禁止自动走未验证图。

**交付：** step/chunk/eager/graph能力表、32K资源探索（不通过保留8K）、旧Inkling差分与共享文件review。

**验收：** 状态和数值门分别通过；probe开关不污染正式计时；默认Inkling回归针对实际共享改动，不把整个历史GPU矩阵无理由重跑。M1候选锁定完整代码／资产／精度／binary身份。

### 11.10 Q4-11：DFlash2 reference与target view

**实施：** 查明训练／导出／匹配runtime的tap语义；输出五路真实feature及draft中间结果；核对mask、RoPE、norm、softcap、conv、block mask、head/embedding；新Qwen4路径使用小型target view，不要求同时重构旧Inkling路径。

**交付：** `draft_contract.json`、真实feature fixtures、Qwen4 target adapter及草稿资产覆盖；若实际提取共享组件，再交付Inkling adapter兼容矩阵和回归。

**验收：** 有与该Qwen4 draft对应的证据，不用相近模型的tap定义冒充；五tap顺序和位置准确；shape检查和数值检查同时通过。来源无法确认时明确BLOCKED，继续完成其他独立任务。

### 11.11 Q4-12/13：事务verify与greedy DFlash2

**实施：** 先接顺序verify+snapshot/replay；所有接受长度通过后才接小批verify。当前draft block的动态卷积临时结果在块结束后丢弃；draft KV、target context导入边界及reference明确要求的边界上下文，只随目标已接受前缀提交。补异步预取／取消事件的所有权检查。

**交付：** greedy同target差分、状态摘要、拒绝后继续结果、state内存峰值、plain回退路径。

**验收：** k=1/3/7代表GPU桶及所有对应j；CPU完整35组合；跨QSA组、PLE历史、ring和多round测试通过。批量verify不通过时保留顺序模式，不能用候选速度掩盖差异。

### 11.12 Q4-14：采样与成本

**实施：** 先完成plain与verify共用的target sampler／processor oracle，再实现目标耦合采样和位置RNG域；覆盖历史相关processor、重放副作用和replacement/bonus单次发布。登记一轮draft/verify/snapshot/replay/commit时间与实际输出数；缺成本或identity不符时选plain。

**交付：** 采样合同、cost schema、真实负载分桶数据、固定k基线；动态策略保持关闭。

**验收：** 采样语义和输出边界正确；所有失败在分母；M2功能判定与性能判定分开。不能只输出“平均接受率”作为完成回执。

### 11.13 Q4-15：薄API适配

**实施：** 增加小型`BackendSession`枚举或等价薄分派，在启动时选择Inkling或Qwen4；替换模型专属warmup token生成方式；沿用现有worker，不建设新scheduler。请求模板、采样、工具、reasoning解析按模型选择。plain API可在M1后先交付；spec能力待Q4-14通过再启用，两者在capability表中分别登记。

**交付：** CLI/API同输入夹具、SSE与非streaming一致性、取消/超时/预算、模型能力错误返回、独立实例配置。

**验收：** 原模型仍使用原默认；Qwen4完整token预算与stop语义明确；不把当前未实现的prefix缓存作为收益。通过后才能做真实Pi/Java小任务。

### 11.14 Q4-16：完成交接

**交付包：** 一份可重建代码身份、模型与派生资产清单、数值档、已验capacity、运行命令、全部回执索引、已知限制、失败记录、rollback说明及待办。

**验收：** 按第10章分别给出M1/M2/M3和性能采用结论；验证清单可离线复算；新环境按说明可以重建；任何未跑项保持NOT_RUN/BLOCKED。默认服务切换作为后续具体采用动作，不与“集成文档完成”混为一谈。

---

## 12. 排期、预算与资源归还

### 12.1 按依赖排期

| 时间窗口 | 做什么 | 不进入什么 |
|---|---|---|
| 当前LPW/K22继续运行 | Q4-00—04；Q4-05—07的CPU reference／源码；Q4-11来源定位；API fixture | GPU跑分、大模型在29转换、修改共享默认 |
| 当前队列及相关验收完成交接后 | 首个短窗口验证算子／布局／显存 | 长文benchmark、训练、并发策略 |
| M1前后 | 真实plain→chunk→reset；锁定baseline | 同时引入多种quant、深度改动、MTP |
| M1通过后 | DFlash2真实features→事务→采样；plain API和任务smoke可并行准备 | 未证明reference的tap猜测、直接开动态策略 |
| M2通过后 | spec API与真实任务smoke；合并完整能力回执 | 自动替换当前服务或宣布能力胜出 |
| M3完成后 | 按独立profile推进长上下文、速度与研究 | 重启已关闭旧实验而不提供新证据 |

### 12.2 工程工作量估计

在主reference和资产可得、单请求文本范围不扩张的前提下，初步估计：M0约2—4个有效人日，M1约7—12，M2约4—8，M3约2—4；合计约15—28个有效人日。并行代理可缩短独立部分，但GPU窗口、共享文件审查和语义缺口仍是串行约束。这是规划区间，不是交付日期承诺；Q4-03和Q4-11后各重新估一次剩余量。

目前最可能拉长工期的是ModelOpt尺度／布局适配、QSA的增量状态、DFlash2 tap来源与真实特征对齐。它们应早调查，不能等API完成后才暴露。

### 12.3 首轮GPU资格验证预算提案

| 预算组 | 目的 | 建议上限 |
|---|---|---:|
| WQ-A | 真实格式小算子／层与allocation核对 | 2 GPU·h |
| WQ-B | 完整plain 8K与连续生成 | 3 GPU·h |
| WQ-C | chunk/reset/边界与M1回归 | 2 GPU·h |
| WQ-D | draft真实features与单轮 | 2 GPU·h |
| WQ-E | 多轮事务、采样与回退 | 3 GPU·h |
| WQ-F | API、smoke与最终回归 | 2 GPU·h |

总计14 GPU·h是**首轮发现与资格验证额度提案**，不保证涵盖所有调试，也不是已经批准的运行排期。额度属于Qwen4自己，不能占用LPW07原20 GPU·h预算。WQ-A—F是阶段累计额度，不是一次停服时长：原`lab_window.sh`入口只接受1—90分钟，不能将上表直接转成120/180分钟参数。需要临时停服的运行拆成多个可独立恢复的窗口；现行已停服务的实验按runbook和已有授权交接，不为使用旧脚本机械重启服务。每批失败即归档，超过额度时给出具体阻塞与新证据，再安排下一窗口。

数值错误、state污染、资源越界和reference缺失不靠重复跑分解决。同一性能方向最多两轮有profile依据的修正，无收益即NO_BENEFIT；模型集成功能错误则明确归因修复，不以“优化无收益”掩盖未完成。

### 12.4 窗口交接回执

进入前记录最新队列、窗口拥有者、设备空闲、当前服务状态、driver/toolchain、候选binary、输入清单与资源预算；已有授权范围内照runbook执行，不重复提出无意义确认。

退出后记录本run进程、显存、pinned/host资源释放、guard结果、日志完整性与下一任务交接。只归还本run的资源，按当前实际服务状态处理，不机械恢复一个已按现行安排停止的服务。

这是要求的交接行为，不是对当前`lab_window.sh`能力的描述；原脚本仍有广泛清理与固定重启行为。首次Qwen4 GPU执行前，由现行窗口拥有者选择符合当前服务安排的入口；若现有入口无法满足交接条件，先独立验证所需的最小适配，该窗口暂不准入，无需重建整个调度平台。

---

## 13. 后续扩展如何建立在这套基础上

### 13.1 扩展路线与触发门

| 后续项 | 初版已准备的接入点 | 触发条件与新增工作 |
|---|---|---|
| QX-01 长上下文／NVFP4 KV | StateLayout、NumericsProfile、MemoryPlan | plain需M1，spec另需M2；独立排期，32K→64K→128K→200K逐级；每档先容量再质量 |
| QX-02 DFlash2净加速 | SpecTarget、成本回执、批量verify oracle | M2正确后profile；先找state恢复／MoE／indexer／draft真正份额，再优化 |
| QX-03 原生MTP | 独立trunk/tail资产、DraftTargetView、StateTxn | DFlash/普通基线稳定后对照；MTP自己的HC/indexer/状态单独建账，不因已在文件中就自动加载 |
| QX-04 跨请求prefix | 完整BoundarySnapshot、模型/精度/模板指纹 | 真实Pi请求证实复用价值；GDN/PLE/indexer/draft齐全；快照成本与命中收益共同测量 |
| QX-05 新量化／kernel | TensorCatalog、算子数值档、dispatch trace | 当前profile有可省成本；单因素进入；原低位或融合FAIL不自动重开 |
| QX-06 adapter训练 | 语义tensor名、读写身份、probe与oracle | 新数据/训练合同；forward与梯度对照；只读base+独立sidecar，验收后才接推理 |
| QX-07 训练后的循环Qwen4 | weight layer与visit/state slot分离 | 新checkpoint和拓扑，不把原Qwen4任意重复层当等价；独立训练与完整state/质量门 |
| QX-08 树／多候选验证 | StateTxn、FeatureTapSpec、private suffix | 单链成本与候选覆盖证明收益；另加branch/parent位置，不用数组行号代替时间 |
| QX-09 视觉／视频 | 资产角色与capability表 | 文本稳定后加载vision及media position/processor；新oracle和内存预算 |
| QX-10 多请求／调度 | 薄BackendSession、所有权与预算 | 实际有并发需求；再设计ragged state/paging、公平性与取消；不提前重做runtime |

上述初始均为DEFERRED，不因为接口已经预留而记成部分实现。后续任务仍按现行台账登记，避免长期维护另一套平行路线图。

### 13.2 长上下文

每升一级同时验证内存、完整prefill、首token、持续生成、工具参数／标识符跨边界、召回与局部编辑任务。短needle命中只能证明该测试，不能替代代码、推理或工具能力。

Indexer实现必须有有界query tile／top-k工作区，不能照搬tiny reference的全长 `O(C²)` dense mask或scores。长文扩展不能只改最大长度常量；position、group count、state、prefetch和返回路径都要有边界检查。

FP16/BF16 KV与QAT NVFP4 KV是不同数值档。先对相同QDQ数据验证packed store/load，再比较完整目标与任务；不把“位数更高”直接等同“更接近训练时行为”。只有通过的长度写入能力表，OOM或质量失败保留最后通过档位。

### 13.3 给训练留接口，而不把训练塞进初集成

语义tensor名和目标身份包含base、adapter、精度、拓扑及采样策略；adapter更换后旧Session、Graph和prefix不能继续复用。建议首个训练扩展选择已有明确需求的少量投影或gate，先在tiny/单层参考中检查forward和梯度，再接全尺寸研究。

需要从一开始保留的只有：可指定位置的激活／路由probe、可重建的token数据、按语义tensor定位的adapter入口、完整精度合同和分离的训练sidecar身份。不要提前导出所有token所有层的全量hidden，也不承诺在64GB主存／24GiB显存上直接训练全部模型。

若冻结FP4 base训练LoRA，可参考按需反量化、反向重算的实现方式；是否适合本项目要测激活／recompute成本和训练—推理数值一致性。它不使现有Inkling LPW训练器自动成为Qwen4训练器。[H01]

### 13.4 循环模型的边界

GDN是沿token方向的递归状态，looped depth是对层／块的重复访问，两者不同。未来若训练Qwen4循环变体，需要同时定义visit执行、per-visit GDN与QSA状态、PLE的注入频次、HC状态流及draft特征位置。权重共享不自动允许状态共享。

Huginn、Fixed Points、BeNice支持研究深度分布、历史状态和共享兼容性的设计，但不能证明未训练的Qwen4重复层能提高质量，也不能由hidden cosine接近直接推出可安全早退。LPW07、R17、T58的现行结论继续保留；新实验必须有自己的问题、训练数据和采用门。[P06][P07][P08][L11]

### 13.5 论文与已有研究 → 本方案的具体决策

| 来源 | 本轮采用的机制／证据 | 已落实到哪一项 | 初版不据此宣称什么 |
|---|---|---|---|
| Gated Delta Networks [P01] | recurrence与chunk算法要对齐，state是未来输出的组成部分 | Q4-04/06/12 | 不能用截KV指针代替GDN恢复 |
| Qwen3.8-Next架构论文 [P02] | QSA、GR/HC、PLE是训练架构 | Q4-01/05/07 | 不用论文旧大模型尺寸覆盖Qwen4发布配置 |
| DFlash [P03] | 并行草稿依赖目标特征 | Q4-11/13 | 不套作者加速倍率 |
| DFlash2官方技术说明 [P05] | 动态卷积与相邻候选selector | Q4-11/13 | block局部计算不代表target GDN/PLE无状态；不虚构独立arXiv论文 |
| 标准推测解码 [P04] | 目标分布、proposal概率与校正的前提 | Q4-14 | top16分数不自动构成可用q |
| Huginn / Fixed Points / BeNice [P06][P07][P08] | 深度、状态所有权和训练兼容性 | ExecutionPlan、QX-06/07 | 不给原Qwen4免费加入循环／KV共享 |
| vLLM / FlashInfer实装 [R02][R04] | 软件NVFP4 KV、indexer与主存PLE路径 | Q4-07、QX-01 | 不把GB200/GB300和SM100优化当作4090实测 |
| 既有UBTree/DMTP/DSpine/DFly2研究附件 [D02] | 候选与验证分离、branch身份、特征条件和成本归因 | StateTxn、QX-08 | 不将多篇论文收益相乘，不在M1做树平台 |
| 既有低精度/数据流审查 [L12][L13] | 实际kernel命中、操作数精度、profile先行 | NumericsProfile、QX-05 | 不因峰值算力或新论文重跑旧失败 |

来源读取范围：本轮直接核对了核心模型config/代码、GDN/DFlash/推测解码论文或官方技术说明，以及循环方向主要论文；UBTree等沿用已读的用户研究文档与项目回执做规划衔接，没有声称本次重读全部论文全文。

第三方代码在实际引入时记录来源commit与LICENSE。现有GDN-2审阅回执指出其代码有NC限制，本计划将其作为机制参考而不引入运行时依赖；GDN-2本身也不是Qwen4发布架构的直接替代。这符合用户希望长期自主修改、避免额外依赖约束的目标。[L14]

---

## 14. 风险、停止条件与回退

| 风险 | 最早发现位置 | 处理与回退 |
|---|---|---|
| ModelOpt tensor/scales与现内核不兼容 | Q4-02/03 CPU格式检查 | 补准确adapter；无法容纳时做一次有证据的路线复评，不静默requant |
| 专家双布局或导入峰值OOM | Q4-03 memory-plan | 单布局／有界重排；降低chunk；保留原资产 |
| QSA选块或组状态错误 | Q4-07、强制拒绝测试 | 回退清晰reference reader；冻结优化，不用文本smoke掩盖 |
| GDN/PLE回滚遗漏 | Q4-04/12多轮测试 | snapshot+replay作为恢复基线；不能带脏state继续plain |
| DFlash tap来源不明 | Q4-11 | M1独立交付；M2等待可复核的模型特定feature证据 |
| 采样模式误称无损 | Q4-14 | 目标耦合路径先行；缺q时不启标准rejection |
| 共享kernel改坏Inkling | 每个共享变更review与Q4-10 | 新入口隔离；撤回该独立变更；不移动LPW评测身份 |
| 29上的资源／脚本干扰 | Q4-00及每个窗口 | 控制机准备、现行窗口交接、限定本run清理 |
| 参考基线或候选身份漂移 | manifest/receipt | 结果作废并重新冻结；历史原件保留 |
| tok/s提高但请求变慢 | M2成本表、M3任务 | 保留plain策略；性能候选NO_BENEFIT |
| 长文／工具能力下降 | QX-01和真实任务验收 | 保留最后通过容量／数值档，不改默认 |
| 研究范围膨胀 | 每里程碑review | 将多模态、MTP、树、训练拆到后续，不压在M1上 |

正确性失败标FAIL，缺证据／资源标BLOCKED，收益不足标NO_BENEFIT，未进入阶段标NOT_RUN或DEFERRED。KEEP/GO/HOLD等历史专项判定保留在原任务中，不替代整项PASS。

回退资产包括：旧Inkling二进制、当前通过的Qwen4 plain二进制、模型资产lock、数值档、已验capacity和运行说明。回退时新建干净Session，必要时从prompt重建状态；不跨精度／topology恢复旧checkpoint。合并粒度按配置/loader、算子、Session、draft、API分开，使撤回一个候选不需要整仓重置。

---

## 15. 执行入口与交接说明

### 15.1 可立即开始的第一批工作

先完成Q4-00—04：锁定最新基线，编写模型差异表和reference清单，读取小型配置/header，设计有界loader、内存账本与完整状态oracle；并行定位Q4-11所需的真实tap语义。此时不需要占用29的GPU，也不需要先下载全量模型到29。

第一批验收提交应能让reviewer看到具体的输入、错误例、预期输出和失败退出码，而非只有接口空壳。M0之后，再让HC/PLE、GDN、QSA各自有完整小型对照，再合到真实普通推理。

### 15.2 已有构建能力与建议CLI契约

仓库已有host-only构建能力。在完成代码修改的独立工作树中，以下是沿用现有工具链的命令形态；执行者填入任务专属目录，并遵守当前主机资源合同：

```bash
# 固定基线没有Cargo.lock；首次在隔离环境生成，核对并登记hash后再用--locked。
cargo generate-lockfile

# 现有Cargo验证能力；是否具有nvcc取决于隔离构建环境。
CARGO_TARGET_DIR="$Q4_BUILD_DIR" cargo test --workspace --locked

# 静态GPU构建；不等于已经在4090运行验证。
ASTRAL_CUDA_ARCHS=89 CARGO_TARGET_DIR="$Q4_BUILD_DIR" cargo build --release --locked
```

下面是**待实现的CLI契约示例**，不是目前可以直接运行的现成命令。Q4-02/08/12按这个职责提供入口，实际名称写入交付说明：

```text
astral qwen4 inspect       --assets <asset-dir> --out <catalog.json>
astral qwen4 memory-plan   --catalog <catalog.json> --profile <profile.json>
                          --capacity 8192 --prefill-chunk 512 --spec none
astral qwen4 generate      --manifest <run.json> --tokens <prompt.tokens>
astral qwen4 dump          --manifest <run.json> --positions <positions.json>
astral qwen4 verify        --manifest <run.json> --cases <frozen-cases.jsonl>
astral qwen4 spec-verify   --manifest <run.json> --forced-accept <cases.jsonl>
```

所有运行入口先输出完整identity与实际capability；inspect/memory-plan不初始化CUDA。`verify`不能只是打印PASS字符串，必须返回逐例记录并用非零exit code表示失败。未经实现的命令不加入真实队列。

### 15.3 给下一位实施者的完整交接

> 在用户自己的 `inkling-4090-engine` 新增独立Qwen4后端。先重新核对main与Lab最新07，不重排LPW/K22，不替换当前二进制，不使用LPW07封存集。以本计划M0—M3为范围，第一交付是完整plain v0.1，第二核心交付是匹配Qwen4的DFlash2 v0.2；plain薄API可在M1后并行推进，spec API待M2通过。GPU首次运行必须进入现行窗口交接安排；CPU工作也避免争用29的计时资源。
>
> 优先实现ModelSpec、TensorCatalog、NumericsProfile、ExecutionPlan、StateTxn、MemoryPlan和RunManifest。必须包括GDN/QSA/HC/PLE，显式处理sigmoid output gate、norm差异、PLE9行历史、QSA完整组／partial组及ModelOpt scales。不要把qwen35或Inkling路径直接改配置冒充Qwen4。
>
> 先做可检出错误的CPU oracle和真实格式小fixture，再做单算子、单层、完整8K；普通模型通过后再做DFlash2。五tap的模型特定语义未确认前，不猜；来源调查可与plain并行。先用完整snapshot+replay建立事务基线，再按实际profile优化。
>
> 每个任务保存固定identity、预注册case、负控、原始结果和可复算判定。旧模型PASS不转移成新模型PASS；作者数据不转写成本机实测。失败如实保留，资源／证据不足明确BLOCKED。达到本阶段验收后停止无目的重复测试，进入下一项已具条件的工作。

### 15.4 完成包核对表

- [ ] 40层主干、PLE/HC/QSA/GDN/MoE均实际执行，无静默省略。
- [ ] 权重、tokenizer、模板、参考代码和转换器完整身份齐全。
- [ ] 格式／数值／执行误差分开；实际kernel与档位一致。
- [ ] 8K真实plain验收；其他capacity逐项列出通过与否。
- [ ] GDN、QSA/indexer、PLE、draft、RNG与输出边界事务通过。
- [ ] Qwen4真实五tap证据与DFlash2语义通过；没有沿用Inkling私有常数。
- [ ] 固定k／采样／回退明确；正确性与提速判定分别给出。
- [ ] API/CLI一致，原服务选择未自动改变。
- [ ] 旧Inkling与冻结LPW资产回归／身份保护完成。
- [ ] 回执可复算、负例确实失败、缺项不会误判PASS。
- [ ] 分项与实测资源账本、装载峰值、运行窗口与归还记录齐全。
- [ ] 后续扩展任务保留独立入口，不计入已完成能力。

---

## 16. 固定来源与证据说明

### 16.1 自有源码

以下引擎链接均固定到 `4a2d128ee0acf1731480c6099801530b89133d7d`，用于证明源码存在与实现边界，不代表本轮运行了GPU。

| 编号 | 来源 | 主要用途 |
|---|---|---|
| E00 | [引擎固定快照][E00] | 基线身份 |
| E01 | [qwen35.rs][E01] | 现有Qwen分支、GDN与层类型 |
| E02 | [dflash2.rs][E02] | Inkling绑定、四tap、softcap、target weights |
| E03 | [qwen.cu][E03] | SiLU输出gate、GDN算子 |
| E04 | [kernels/ops.rs][E04] | 实际dtype、fragment重复、内存与dispatch |
| E05 | [loader/lib.rs][E05] | 容器读取和目录dispatch |
| E06 | [quant/lib.rs][E06] | GGUF格式元数据与实际dequant范围 |
| E07 | [loader/safetensors.rs][E07] | 单文件范围读取基础 |
| E08 | [api/engine.rs][E08] | 当前Inkling worker、warmup、reset |
| E09 | [runtime/lib.rs][E09] | StepModel原型与实际服务边界 |
| E10 | [mem/lib.rs][E10]、[kvcache/lib.rs][E11] | 已有预算／arena与占位缓存 |
| E12 | [inkling.rs][E12]、[dspark.rs][E13] | MoE、visit、推测与现有状态 |
| E14 | [CUDA build.rs][E14]、[CI][E15] | 编译架构、host-only与现有检查 |

### 16.2 当前计划与历史成果

下列Lab来源固定到 `1a12d5f4edcda8e86762615d0a0c46923757985d`。同一文件表首与后续执行记录冲突时，以最近有原始证据的执行记录解释现状，并保留文档同步缺口。

| 编号 | 来源 | 主要用途 |
|---|---|---|
| L01 | [07_tasks.md][L01] | 唯一队列与任务真源 |
| L02 | [CHANGELOG.md][L02] | v3.0.168及最新状态更新 |
| L03 | [05_validation.md][L03] | 数值、回执、完整性规则 |
| L04 | [02_site_and_safety.md][L04] | 现场资源与历史观测边界 |
| L05 | [08_runbooks.md][L05] | 现行运行方式与授权上下文 |
| L06 | [lab_window.sh][L06] | 窗口与退出清理实际行为 |
| L07 | [lpw07_contract.json][L07] | 封存集、sidecar、预算保护 |
| L08 | [T63 README][L08] | 已落地CPU清单／回执／replay |
| L09 | [Corpus README][L09] | 证据原件与来源登记 |
| L10 | [独立replay_commit oracle][L10] | anchor、接受前缀与bonus语义 |
| L11 | [loopjoint.md][L11] | 既有联合训练／状态共享复核 |
| L12 | [20261203/review.md][L12] | 既有论文审阅与采用边界 |
| L13 | [attn-lowprec.md][L13] | 低精度算术与状态分工 |
| L14 | [gdn-rlt.json][L14] | GDN-2及相关研究的范围／源码限制 |
| L15 | [STRATEGY.md][L15] | 任务采用与真实负载目标 |

### 16.3 模型、外部源码与论文

| 编号 | 来源 | 证据边界 |
|---|---|---|
| Q01 | [Qwen4发布config，固定revision][Q01] | 发布参数，优先于family默认 |
| Q02 | [RadixArk NVFP4 config][Q02]、[quant config][Q06] | W4A4、分组、PLE及排除项 |
| Q03 | [Qwen4 DFlash2 config][Q03] | 草稿结构、mask、tap ids、norm与softcap |
| Q04 | [Transformers模型源码][Q04]、[配置迁移源码][Q08] | 固定head `4906c77…`，模型语义reference |
| Q05 | [NVFP4模型卡][Q05] | 作者资产说明，不是本机结果 |
| Q07 | [DFlash2模型卡][Q07] | 作者验证环境、tap构建要求与payload |
| R01 | [NInfer #400][R01]、[合并提交][R05] | 已合并与真实资产检查；保留作者局限 |
| R02 | [vLLM Qwen4官方说明][R02] | 平台与backend分工，滚动页面 |
| R03 | [Strata #7774][R03]、[固定head][R06] | 截点仍open；GGUF/MTP/分组处理 |
| R04 | [vLLM NVFP4 QSA源码][R04] | 固定head `c427d05…`；SM89/90路径 |
| R07 | [SGLang Qwen4源码][R07]、[DFlash源码][R08] | 固定main的capture接口与回传边界 |
| R09 | [SpecForge feature contract][R09] | layer-output编号语义；不单独证明Qwen4 HC收缩 |
| R10 | [Inco另一模型的capture patch][R10] | completed-layer+HC mean候选依据，不能当RadixQwen4确认 |
| H01 | [NVIDIA ModelOpt NVFP4重建文档][H01] | nibble、block/global scales与按需dequant |
| H02 | [NVIDIA Ada tuning guide][H02] | SM89编译与硬件限制 |
| H03 | [NVIDIA NIM配置文档][H03] | Ada weight-only emulation的路线依据 |
| P01 | [Gated Delta Networks][P01] | GDN论文 |
| P02 | [On the Design of Qwen3.8-Next Architecture][P02] | QSA/GR/PLE架构来源 |
| P03 | [DFlash][P03] | 并行draft与target feature |
| P04 | [Fast Inference from Transformers via Speculative Decoding][P04] | 精确采样算法前提 |
| P05 | [DFlash2官方技术说明][P05] | 官方博客，未冒称单独arXiv论文 |
| P06 | [Huginn][P06] | 循环深度研究 |
| P07 | [Fixed Points][P07] | 深度分布、完整状态与接口 |
| P08 | [BeNice!][P08] | 状态共享需要训练兼容性 |
| D01 | [此前循环联合优化计划][D01] | 延续用户研究方向；旧状态由新Lab更新 |
| D02 | [此前推测融合计划][D02] | UBTree/DMTP/DSpine/DFly2的既有任务衔接 |

GitHub源码与模型资产使用固定revision；论文使用下列明确版本；NVIDIA文档、博客及PR讨论可能继续变化，复用代码前另锁实际版本。R10本轮确认了可访问的短revision，实施时在source.lock中解析完整SHA。本文未读取完整47GB权重或所有Safetensors headers，字节级资产审计属于Q4-02/03，不能把模型卡当作完成该任务的证据。

---

## 附录 A：运行身份与回执模板

下列JSON是schema示意，`null`表示执行时必须填入；未补齐关键身份时runner应拒绝GPU运行，不产生PASS。

```json
{
  "schema_version": 1,
  "task_id": "Q4-09",
  "status": "NOT_RUN",
  "code": {"engine_commit": null, "dirty_diff_sha256": null, "binary_sha256": null, "fatbin_sha256": null},
  "assets": {"target_revision": null, "draft_revision": null, "tensor_manifest_sha256": null, "tokenizer_sha256": null, "template_sha256": null},
  "semantics": {"model_spec_sha256": null, "execution_plan_sha256": null, "numerics_profile_sha256": null, "state_layout_version": 1, "draft_contract_sha256": null},
  "runtime": {"gpu_uuid": null, "compute_capability": "8.9", "driver": null, "cuda_compiler": null, "kernel_policy": null, "capacity": 8192, "prefill_chunk": 512, "spec_mode": "none", "graph_mode": "off"},
  "reference": {"repository": null, "commit": null, "fixture_sha256": null},
  "validation": {"case_manifest_sha256": null, "gate_contract_sha256": null, "expected_cases": null, "observed_cases": null, "negative_controls": null},
  "resources": {"estimated_device_peak_bytes": null, "observed_device_peak_bytes": null, "host_peak_bytes": null, "pinned_peak_bytes": null},
  "outputs": {"cases_jsonl": null, "metrics_json": null, "raw_logs": null, "evidence_sha256": null}
}
```

草稿为none时draft revision可为空；已冻结的干净构建用明确的`clean=true`等字段表达，不用缺失hash猜测。case结果至少包括输入hash、实际命中路径、数值摘要、状态摘要、耗时、退出码、是否负控、预期判定和证据位置。

判定器重新从配方导出case集合，检查缺项、重复、额外项、输入替换、非有限数、工具版本与负控。回执是可复核依据，不能证明恶意重写原件从未发生；需要时用replay验证。[L08]

## 附录 B：显存下界复算

以下代码只复算本文几何下界，不调用CUDA，不加载模型，不能取代真实allocation ledger：

```python
gib = 1024 ** 3
mib = 1024 ** 2
routed_params = 40 * 256 * 3 * 2048 * 512
print("routed params", routed_params)
print("NVFP4 payload GiB", routed_params * (0.5 + 1 / 16) / gib)
print("GDN state MiB", 30 * 32 * 128 * 128 * 4 / mib)
print("draft BF16 GiB", 395_158_784 * 2 / gib)
print("draft 2048-row KV MiB", 2048 * 5120 / mib)
for capacity in (8192, 32768, 131072, 204800):
    values = 10 * capacity * 2 * 2 * 256
    print(capacity, {
        "kv16_GiB": values * 2 / gib,
        "kv8_payload_GiB": values / gib,
        "nvfp4_payload_scale_GiB": values * (0.5 + 1 / 16) / gib,
    })
```

## 附录 C：第一批PR／提交审查矩阵

| 变更包 | 可独立评审的内容 | 需要的回归 | 默认是否启用 |
|---|---|---|---|
| A | spec/catalog/CPU reference/manifest | host fixtures与错误输入 | 仅新命令 |
| B | ModelOpt adapter、memory ledger | block解码、溢出／截断、内存边界 | 仅Qwen4 profile |
| C | 显式GDN gate与新Qwen4算子 | 算子oracle，涉及共享部分加旧模型用例 | 旧模型仍旧入口 |
| D | Qwen4 Session/CLI | 真实plain、状态、chunk、reset | 显式选择Qwen4 |
| E | 五tap adapter/事务/DFlash2 | Qwen4 spec完整矩阵；若抽共享代码加Inkling草稿回归 | 固定策略研究模式 |
| F | API后端选择／模板 | CLI/API、SSE、取消、工具协议 | 原服务选择不变 |
| G | 性能默认或新精度 | 新profile与同窗端到端证据 | 单独采用决定 |

提交数量可以合并相邻小项，但不要将共享kernel默认修改、loader适配和新模型功能压成一个不可拆回的提交。

## 附录 D：本次核查的已知缺口

1. **真实tensor headers与完整装载峰值未测。** 已核对发布配置、量化配置和代码；最终每tensor尺度／shape／字节数由Q4-02/03生成。
2. **Qwen4 draft的模型特定tap仍需reference dump。** 相同架构的另一草稿提供completed-layer+HC mean候选，但不能代替本checkpoint证据；当前SGLang接口存在也不保证正确回传。
3. **没有本机Qwen4质量、速度或容量实测。** 本文计算是下界；外部引擎数据只用来选择参考，不用于承诺收益。
4. **现行队列可能在文档交付后继续推进。** 本文锁定v3.0.168，执行前以最新台账和窗口交接为准。
5. **初版数值门尚待Q4-01校准冻结。** 已规定冻结流程和负控，不用未经测量的常数填充一份虚假的PASS标准。

这些缺口都有指定任务和完成证据；不阻止当前进行隔离的基础开发，也不作为省略正确性验收的理由。

---

[E00]: https://github.com/lkyprogramer/inkling-4090-engine/tree/4a2d128ee0acf1731480c6099801530b89133d7d
[E01]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/model/src/qwen35.rs
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/model/src/dflash2.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/kernels-src/cu/qwen.cu
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/kernels/src/ops.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/loader/src/lib.rs
[E06]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/quant/src/lib.rs
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/loader/src/safetensors.rs
[E08]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/api/src/engine.rs
[E09]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/runtime/src/lib.rs
[E10]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/mem/src/lib.rs
[E11]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/kvcache/src/lib.rs
[E12]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/model/src/inkling.rs
[E13]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/model/src/dspark.rs
[E14]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/crates/kernels-src/build.rs
[E15]: https://github.com/lkyprogramer/inkling-4090-engine/blob/4a2d128ee0acf1731480c6099801530b89133d7d/.github/workflows/ci.yml
[L01]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[L02]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/CHANGELOG.md
[L03]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[L04]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/docs/02_site_and_safety.md
[L05]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md
[L06]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/tools/lab_window.sh
[L07]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/tools/t52/lpw07_contract.json
[L08]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/tools/t63/README.md
[L09]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/research/corpus/README.md
[L10]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_new1/replay_commit.py
[L11]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/research/20261204/loopjoint.md
[L12]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/research/20261203/review.md
[L13]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/research/20261203/attn-lowprec.md
[L14]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/research/corpus/snapshots/20261202_lunwen/gdn-rlt.json
[L15]: https://github.com/lkyprogramer/CodexGame/blob/1a12d5f4edcda8e86762615d0a0c46923757985d/docs/inkling-4090-lab-v3.0/STRATEGY.md
[Q01]: https://huggingface.co/Qwen/Qwen4-35B-A3B/blob/849378c8db0d4537b7c6731738147378729d8920/config.json
[Q02]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-NVFP4/blob/7d83fac3c8f038eebf69d6373e332853fb5001a7/config.json
[Q03]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7/config.json
[Q04]: https://github.com/huggingface/transformers/blob/4906c77ca06737ecc56649c731cf105848224877/src/transformers/models/qwen4_moe/modeling_qwen4_moe.py
[Q05]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-NVFP4/blob/7d83fac3c8f038eebf69d6373e332853fb5001a7/README.md
[Q06]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-NVFP4/blob/7d83fac3c8f038eebf69d6373e332853fb5001a7/hf_quant_config.json
[Q07]: https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7/README.md
[Q08]: https://github.com/huggingface/transformers/blob/4906c77ca06737ecc56649c731cf105848224877/src/transformers/models/qwen4_moe/configuration_qwen4_moe.py
[R01]: https://github.com/iamwavecut/ninfer-all/pull/400
[R02]: https://github.com/vllm-project/vllm-project.github.io/blob/main/_posts/2026-12-04-qwen4-35b-a3b.md
[R03]: https://github.com/Niko1221/Strata/pull/7774
[R04]: https://github.com/vllm-project/vllm/blob/c427d05c39366c0dad282b195642c8a307a242e9/vllm/models/qwen4_exp/nvidia/ops/qsa_nvfp4.py
[R05]: https://github.com/iamwavecut/ninfer-all/commit/cd09a9043d639a0eeadd315f60e6db1c4c4542f1
[R06]: https://github.com/saatvik-viniak/Strata/tree/ac85058cad203cbd5aa2ea726fe2156a162eb0ef
[R07]: https://github.com/sgl-project/sglang/blob/0a5c2c25a50e821e37a163a50e835006c84fdd08/python/sglang/srt/models/qwen4_exp.py
[R08]: https://github.com/sgl-project/sglang/blob/0a5c2c25a50e821e37a163a50e835006c84fdd08/python/sglang/srt/models/dflash.py
[R09]: https://github.com/sgl-project/SpecForge/blob/4d1f47f72ac8cbcfa1b91ed38d363f12915eac7d/specforge/config/draft/architecture/features.py
[R10]: https://huggingface.co/incoai/Qwen3.8-Flash-Next-DFlash2/blob/a22a174/patches/qwen38-dflash2-capture.patch
[H01]: https://docs.nvidia.com/nemo/automodel/latest/nemo-automodel/nemo_automodel/components/quantization/nvfp4
[H02]: https://docs.nvidia.com/cuda/ada-tuning-guide/index.html
[H03]: https://docs.nvidia.com/nim/large-language-models/reference/advanced-configuration
[P01]: https://arxiv.org/abs/2412.06464v3
[P02]: https://arxiv.org/html/2608.30320v1
[P03]: https://arxiv.org/abs/2602.06036v2
[P04]: https://arxiv.org/abs/2211.17192v2
[P05]: https://inco.ai/blog/dflash2/
[P06]: https://arxiv.org/abs/2502.05171v2
[P07]: https://arxiv.org/abs/2610.06833v1
[P08]: https://arxiv.org/abs/2610.31633v1
[D01]: https://chatgpt.com/library?file_id=libfile_fde3_f-f20ab44d0b1081918fd69eed89591607_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
[D02]: https://chatgpt.com/library?file_id=libfile_fde3_f-5ce57d4b5b908191864a3b1affbac43b_9f3d81f9d8588191b3e92b92598ea89e&account_id=personal
