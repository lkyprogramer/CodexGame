# Inkling 循环偏好写回探索方案

基于论文与当前推理引擎的 T35 研究细化

版本 1.0　|　2026 年 11 月 29 日　|　面向 无念　|　格式 Markdown

**建议以有预算上限的机制实验推进，先训练共享核心的 Q/O LoRA，再决定是否投入 controller 与部署优化。** 第一目标是检验：同一个模型用深循环生成的答案，能否通过浅循环训练改善共享核心，并在真实的一遍、两遍或三遍执行中形成可用收益。

这份方案依据论文 v1、引擎 main 的 b0f65b0 和实验计划 4090-report 的 e07dcc9 编写。它是现有 T35 的补充；已有少遍适配器、可微量化参考及其他循环研究继续沿用原任务编号。T33 的 DEFERRED、T34 的 NO_BENEFIT 以及当前 K18 后续主线，不因本文重新解释为待重启项目。[S01–S04]

方案完成的是源码与证据审查。文中所有 LPW 实验均为 **NOT_RUN**；显存、训练时间、任务增益和部署速度尚未在你的 4090 上验证。文中以“已核实”“推导”“建议门槛”“待实测”区分证据强度。

## 先做的决定

| 决定 | 本方案选择 | 理由 |
| --- | --- | --- |
| 研究归属 | T35 下的 LPW 子任务 | 已有计划包含少遍适配与可微参考 |
| 首个参数集 | 物理 core 层 6–17 的 Q/O 线性投影 LoRA | 首遍可达，参数约 103 万，便于限定变量 |
| 首轮训练 | S11 与 W31 两臂 | 区分普通自蒸馏和深教师的额外价值 |
| 首选可行性探针 | A4 原生 packed experts 外部训练 | 尽量保留专家数值，再检验与引擎的差异 |
| 备用机制筛选 | 同一 A4 量化副本上的教师与学生 | 控制量化底座，结果单独命名 |
| 扩大投入条件 | 梯度正确、训练可负担、盲测有信号 | 三项缺一不可，避免先大规模造数据 |

## 阅读路径

第 1–3 章说明研究价值与项目约束。第 4–8 章定义可复现实验、数据和梯度验证。第 9–11 章给出资源、统计与部署验收。第 12–13 章列出任务、停止条件和首次执行顺序。附录包含配置合同、证据清单与固定版本来源。

## 目录

- [1 研究目标与投入边界](#1-研究目标与投入边界)
- [2 证据基础与论文适用范围](#2-证据基础与论文适用范围)
- [3 Inkling 执行语义与可训练位置](#3-inkling-执行语义与可训练位置)
- [4 可证伪假设与创新边界](#4-可证伪假设与创新边界)
- [5 训练底座与量化路径](#5-训练底座与量化路径)
- [6 实验矩阵与顺序](#6-实验矩阵与顺序)
- [7 数据目标函数与监督选择](#7-数据目标函数与监督选择)
- [8 可微参考与梯度验收](#8-可微参考与梯度验收)
- [9 资源预算与成本门](#9-资源预算与成本门)
- [10 质量统计与性能验收](#10-质量统计与性能验收)
- [11 推理引擎接入与数值合同](#11-推理引擎接入与数值合同)
- [12 工作包退出条件与产物](#12-工作包退出条件与产物)
- [13 首次执行顺序](#13-首次执行顺序)
- [附录 A 建议实验配置合同](#附录-a-建议实验配置合同)
- [附录 B 样本与验收记录合同](#附录-b-样本与验收记录合同)
- [附录 C 固定来源与资产身份](#附录-c-固定来源与资产身份)

## 1 研究目标与投入边界

### 1.1 要回答的核心问题

本研究检验三件不同的事。第一，深循环模型给出的监督是否比同一底座的浅循环监督更有价值。第二，用一遍执行更新共享 core 后，改进能否迁移到后续循环。第三，这种改进是否足以抵消训练、适配器执行和草稿接受率变化的成本。

这三个问题需要分别成立。任务准确率提高，不代表浅执行能够替代现有三遍；浅执行每秒 token 增加，也不代表完成一项正确任务更快。最终采用哪个执行深度，由任务质量、完整请求时间和显存共同决定。

建议保留两种成功出口。**质量出口**是三遍目标模型在固定任务预算下显著改善，且当前高价值能力没有超出门槛的回退。**效率出口**是一遍或两遍达到预先规定的质量非劣标准，并比同一时点的最佳生产候选更快。若只在离线量化副本上观察到效果，则产出是机制证据，尚不能标记部署成功。

### 1.2 对上一轮方案的收紧

原生 R1 不调用现有跨遍 controller，controller-only 训练对原生 R1 没有优化路径。首轮改为首遍实际执行的 core Q/O LoRA；controller 路线从 R2 起单独研究。[S02]

“只更新少量参数”只缩小参数梯度和优化器状态。损失仍要穿过后续冻结层对输入求导，激活、量化反向算子、短卷积和消息重算可能主导成本。因此本方案先测 forward、backward、optimizer、保存重载的完整峰值，再确定数据规模。

现有 T35 已有少遍适配方向。LPW 的增量是把监督来源、训练深度、共享参数的应用位置和量化部署对照固定成一组可证伪的实验。DPO、偏好对筛选、动态退出与 controller 联训暂不进入首轮，避免同时改变目标函数和模型路径。

### 1.3 哪些结果值得继续

| 观察到的结果 | 可以得出的结论 | 下一步 |
| --- | --- | --- |
| W31 优于 B0，但不优于 S11 | 普通自蒸馏可能已解释增益 | 采用更便宜监督；停止深教师特有叙事 |
| W31 优于 S11，R3 也提高 | 深监督具有额外价值，浅训练可迁移 | 进入训练深度与按遍消融 |
| 仅 R1 提高，R3 无改善 | 可能是少遍适配 | 按效率出口验收，不宣称后续迭代变强 |
| 仅量化副本改善 | 可能存在量化修复或后端特性 | 做 D0/D1 部署闭环，再决定推广 |
| R3 质量提高但草稿速度下降 | 目标模型变好，原加速组合失配 | 比较完整请求收益，单列草稿适配成本 |
| 两次有依据的修正仍无信号 | 当前 recipe 缺少投入理由 | NO_BENEFIT 或 DEFERRED，保留负结果 |

本方案不预设“更多遍一定更好”，也不把提高任务准确率写成保持逐 token 等价。改变权重后，正确的验收对象是新目标模型自身的参考实现与服务实现。

## 2 证据基础与论文适用范围

### 2.1 固定审查快照

| 对象 | 版本或身份 | 用途 |
| --- | --- | --- |
| 论文 | arXiv 2611.33468 v1 | 方法与实验设计依据 |
| 引擎 | main，b0f65b0 | 原生执行、loader、缓存与草稿约束 |
| 实验计划 | 4090-report，e07dcc9，v3.0.29 | 去重、既有结果与运行规则 |
| HF 语义参考 | transformers，3d2d3b3 | 模型结构及全序列参考 |
| 新训练路径 | unsloth，dd63efc | packed experts、GGUF 与 LoRA 源码 |
| 研究底座 | A4 varloop，91a57fe | 少遍及多遍研究 |
| 生产对照资产 | A1 GGUF，8078d14 | 当前最佳部署组合的比较对象 |

完整提交、资产校验值和可点击来源列于附录 C。HF 语义参考与新 Unsloth 路径不构成已经验证兼容的软件组合；运行时必须记录实际依赖锁文件，并把兼容性验证列为 LPW02 的结果。

### 2.2 论文给出的依据

论文以冻结的深循环模型生成完整答案，用浅循环学生对答案 token 做交叉熵训练，只更新共享 core；这属于序列自蒸馏。其主模型 1.49B、共享 core 约 0.268B。四遍 GSM8K 从 56.18% 到 62.70%，按遍替换参数的实验支持检验“改进用于后续循环”的假设。[S01，§2、表 1、表 3]

迁移边界同样明确：跨模型深推理并非普遍改善，Ouro 出现下降；训练使用 80GB 卡。46.2% 相对非循环控制，不能视为写回净收益；95.6%／99.4% 是深历史下的中间读出，不能当作原生浅生成一致率。GSM8K 单独训练项还用测试表现选 epoch；本方案禁止这种选择方式。[S01，表 1、表 6、附录 B、C]

论文的固定输入注入，与 Inkling 每遍从 prelude 重启、再用门控消息读取上遍状态不同。本文仅据此提出可检验假设。尚未定位到可认证的论文官方实现，未披露细节保持未知。[S01、S02]

### 2.3 项目现有结果能证明什么

T32 的 A4 浅读出一致率曾为 0.902／0.935，某个 100K 场景达 0.975／0.990。这些来自 ls-diag，属于深历史下的浅表示诊断。它们适合找分歧位置，不是原生 R1／R2 正确率，也不足以跳过完整浅执行的任务测试。[S03、S04]

同批旧测试中，A4 plain 的 R1／R2／R3 约为 272.7／184.5／139.3 tok/s，而 A4 配自身 DSpark 约为 200.2 tok/s。R2 少一遍并未自动超过加草稿的 R3。上述数字用于说明比较对象，应在实施时重新测量，不能与其他版本的 T43 或 K18 速度拼接计算收益。[S04]

当前 K18 已记录 200K 场景下两种草稿可运行，且 DFlash2 为 133.7 tok/s、DSpark 为 108.3 tok/s，plain 为 84.2 tok/s；这些是相应记录中的固定生成条件。长文本证据仍有边界：128K 有相对 F16 的 logits 验证，160K／200K 的针测试和自一致性不能代替全面质量保持。[S04]

### 2.4 证据分类

已核实的源码事实可以直接限定方案，例如首遍 controller 旁路和草稿 tap 检查。根据维度计算的参数量、logits 内存和样本量只是推导。Unsloth 报告的显存是外部指定配置的测量。本文建议的质量门槛、预算与超参数是待验证的项目选择。执行报告必须沿用这四种区分。

## 3 Inkling 执行语义与可训练位置

### 3.1 物理层与执行遍数

Inkling 保存 24 个物理层：0–5 为 prelude，6–17 为共享 core，18–23 为 coda。执行 R 遍时，访问数为 12 + 12R。因此 R1、R2、R3 分别访问 24、36、48 次。改变遍数改变计算与状态数量，不增加共享 core 的参数量。[S02、S05]

| 结构 | 当前约束 | 对实验的影响 |
| --- | --- | --- |
| 隐藏维度与 Q | D=2304，Q=24×128=3072 | Q/O 不是 2304 的方阵 |
| KV 与局部窗口 | 8 个 KV 头，窗口 1024 | 注意力实现和 mask 必须对应 |
| 全局层 | 物理 5、11、17、23 | 共享 core 的全局层会重复执行 |
| 跨遍消息 | 第二遍起使用上遍 bank 与末状态 | 只缓存一个末向量不足以重建 |
| 短卷积 | K、V、attention 输出、FFN 输出四站 | 每个访问 slot 均有历史状态 |
| MoE | 128 专家取 8，路由与缩放有专用语义 | 不能替换成普通稠密 MLP 训练 |
| 输出 | padding 201024，有效词表 200058，softcap 30 | loss、logprob 与 argmax 范围一致 |

该模型没有 RoPE；相对位置、sink、输出门、专家激活与 clipping 都有专用实现。外部训练参考必须保留这些语义，不能仅因模型可加载就视为与 Rust 引擎一致。[S02、S05、S08]

### 3.2 两类浅执行必须分开命名

**native R1/R2** 是从空状态开始，以指定遍数完成整个请求。它拥有该遍数下的 prefill、每个 token 的 KV、短卷积和 coda 历史。质量、教师监督与部署评估均以这个定义为准。

**ls-diag readout** 在三遍请求的一个 decode 步中，临时把中间表示送入 coda/head，并保留真实深执行历史的影响。它是观察工具，不是可直接独立部署的浅模型。若把它移入 autograd，过去深历史甚至可能带回 controller 梯度；这仍然不能证明 native R1 依赖 controller。[S02]

现有 trace 暂存并汇报单个 decode 步的统计和 logits，没有完整序列 bank/KV/conv 的可恢复训练快照。LPW 可以复用 trace 做局部前向核验，教师 token、完整请求身份和序列评分需要专门导出。[S06、S07]

### 3.3 首个参数集选择 Q/O LoRA

只在物理层 6–17 的 self_attn.q_proj.linear 和 self_attn.o_proj.linear 添加 rank 8 LoRA。共享 core 每次访问复用同一组参数对象；不得创建按遍独立的 LoRA 副本。

$$
N = 12 \times 2 \times 8 \times (2304 + 3072) = 1{,}032{,}192
$$

这是约 103 万可训练参数的推导，不含 output gate、controller、router、norm、embedding 或 head。Unsloth 的通用 o_proj 别名还会选中 o_proj.gate_proj；若直接用 q_proj/o_proj 两个别名，参数可增至 1,548,288，研究对象已经变化。因此使用显式叶子名单和物理层过滤，训练前导出每个可训练张量的名称、shape、dtype、numel。[S09]

选择 Q/O 是为了同时满足首遍可达、参数空间有限、引擎接线清楚。它未必是最佳容量；只有首轮出现可重复信号后，才比较 rank 16 或扩展到 K/V。首轮冻结专家和 router 参数，限定直接更新范围；Q/O 改变隐藏状态后，路由选择仍可能改变，因此另记 top-k 专家重合率与混合权重差异，不能声称已排除路由变化。

### 3.4 Controller 路线单独立项

现有 12 层 × 4 port 的 down/gain/forget 共 28,311,552 参数，另有 110,592 个消息 query；合计 28,422,144。所谓“小 controller”只能明确指新增的少量 delta，而非整个原生模块。[S02、S08]

可选的 C32 实验为 R3 教师、R2 学生，只更新消息 query，或在每个物理层、每个 port 的 gain/forget 投影输出加入一个标量偏移。后者为 12×4×2=96 个参数，改变 tanh 的输入，必须作为新结构记录。两者不能同时加入首个 controller 对照。

C32 只有在首轮监督有效、训练参考可用之后才开展。它检验后续遍的消息控制，不承担改善 native R1 的目标。新增标量需明确序列化；通用 LoRA merge writer 不保证保存任意 controller 更新。[S09]

## 4 可证伪假设与创新边界

### 4.1 假设与否定条件

| 编号 | 假设 | 必要比较 | 否定或限制条件 |
| --- | --- | --- | --- |
| H1 | 深教师提供超出普通自蒸馏的监督 | W31 对 S11 | 仅胜过 B0，未胜过 S11 |
| H2 | 浅训练更新能改善后续遍 | R3 的 W31 对 B0，再做按遍消融 | 仅 R1 提高；后续遍启用无收益 |
| H3 | 少遍执行形成实际效率优势 | W31/R1 或 W32/R2 对当前最佳组合 | 质量未达非劣门，或总耗时不降 |
| H4 | 深浅分歧 token 有更高监督价值 | 差异加权对均匀与随机同预算 | 收益由额外权重或格式 token 解释 |
| H5 | 量化训练收益可在引擎保留 | D1 对 D0，并核验训练端与部署端 | 导出抹掉增量，或只修复某个量化底座 |

H1 与 H2 是首轮问题。H3 是采用条件。H4 为有基础信号后的扩展，H5 是所有部署结论必过的验证。每项假设允许失败，失败后不自动扩大数据或参数集。

### 4.2 哪些是复用 哪些是项目贡献

深执行生成监督、浅执行交叉熵训练，以及按遍应用更新的分析，均应明确引用原论文。LoRA、短序列梯度重算和教师数据缓存也是已有方法。本方案不把这些组合本身宣称为学术首次。

可能形成项目研究贡献的部分，是在带门控消息、独立缓存与混合量化 MoE 的模型上，证明或否定浅训练的后续遍迁移；找出监督 token 的有效条件；以及用完整量化和草稿对照说明部署收益。若未来要对外声称方法新颖，另做系统文献检索和同类基线复现。

对你的项目最实在的产出是一套可复用测量设施：原生深浅请求数据、有限参数白名单、量化输入梯度核验、按遍干预和部署数值合同。它们也可服务 T35 及后续 T37–T40，但这些任务当前尚无完整实现，不把未来复用写成已有能力。[S03、S04]

### 4.3 预先冻结结论口径

W31 优于 S11 才称“深监督带来额外收益”。W31 在 R3 有收益，且 later-only 消融保留相应收益，才进一步讨论“对后续迭代有效”。R2 非劣且整体请求更快，才称“有效少遍部署”。控制组无法运行、样本不足或数值合同未闭合，结论标记受限或 BLOCKED。

## 5 训练底座与量化路径

### 5.1 三条路径的选择

| 路径 | 来源与身份 | 优点 | 入口条件 |
| --- | --- | --- | --- |
| N 原生专家保留 | A4 原始 checkpoint，保留 NVFP4/MXFP8 experts | 少一次专家重量化，较接近发布模型 | packed 加载、输入梯度和 4090 峰值通过 |
| Q 量化副本筛选 | 从固定 A4 构造同一 NF4 或指定量化副本 | 可优先探测小显存机制 | 教师与学生同底座，完整记录转换 |
| G 固定三遍 GGUF | A1 或已支持的固定三遍 GGUF | 可检查引擎资产训练闭环 | 文件映射受支持，独立于 A4 varloop 结论 |

建议先给 N 路径一个受限可行性窗口；无法满足成本门时转 Q。G 作为固定三遍能力研究备选，不作为绕过 A4 varloop 支持限制的办法。所有路径都有各自 B0，禁止跨底座相减来归因训练增益。

### 5.2 当前源码已提供什么

Unsloth dd63efc 已有 UNSLOTH_INKLING2_PACKED_EXPERTS 开关，在发布 checkpoint、load_in_4bit=False 的适用路径中保留专家原始编码与 scales。load_in_4bit=True 若解析为 NF4 副本，该开关不会把它变回原生专家格式。保留专家 bytes 不等于整个模型与引擎数值一致；dense、embedding、head 和算子累加路径仍需单独比较。[S10]

同一版本的 GGUF packed 路径已经具有 frozen linear 的输入梯度和专家方向乘法，不必预设要从零实现所有量化反向。但其 Inkling 映射明确拒绝 varying-loop GGUF，且 embedding/head 会转成 16 位。现有 tiny 测试覆盖了部分格式、前向和梯度情形，不能据此宣称实模型与 4090 已验证。[S11–S14]

这次核查改变了工程估计：LPW02 首先做现有 packed 路径的接入与验证，失败后才评估补算子。不得删除 varloop 拒绝条件或伪装模型 metadata 来使代码继续运行。

### 5.3 原生训练也需要部署基线

Rust native loader 会把 BF16 dense/embedding/head 转为 Q8_0，把 MXFP8 专家转为 Q8_0，保留 NVFP4 编码，controller/norm/router 采用 F32。因此 N 路径即使保持专家发布 bytes，也不是现有 Rust 数值路径的逐项复刻。[S05]

为每个训练底座建立三种身份：训练前参考模型 B0，训练后参考模型 B1，同一导出方案得到的部署模型 D0/D1。D0 是未训练模型导出，D1 是训练后模型导出。先比较 B0 与 D0 的转换漂移，再比较 D1 与 D0 的更新收益，最后与生产 A1 组合比较任务效率。

N 路径的 R1/R3 教师统一由外部训练参考 N-B0 生成；Q 路径由 Q-B0 生成。“native 深度”仅指完整独立请求的执行语义，不指 Rust loader 的数值底座。若用 Rust-D0 生成教师，必须作为跨后端/量化教师分支，另加同深度控制，不混入首轮。

Q 路径必须在同一个冻结 Q 底座上生成 R1/R3 教师。Q-D0/D1 若标记为量化训练模型的导出，应从训练时实际 Q 数值出发，分别转换 Q 和 Q+Δ，包含所有冻结专家及其他量化矩阵，不能只转换 Q/O。当前通用 merge writer 重读发布 checkpoint 后加 Δ，会得到 W_native+Δ；这应命名为跨底座迁移 M1，并以不加 Δ 的 M0 配对。M1−M0 可以说明迁移是否有用，不能证明 Q+Δ 被等价导出。[S09]

引擎现有矩阵类型为 F32/BF16/Q8_0/NVFP4；native expert loader 也不接受普通 BF16 expert shard。因此通用 merged16bit 或 q4_k_m 文件不是现成可部署链。[S02、S05] N 首选原始 A4 加小 sidecar，按 D0/D1 验证数值转换；Q 在正式导出器通过格式、容量和数值门以前只算机制结果。若 Q 有信号，优先在 N 上重复确认，不把开发通用量化转换器作为首轮必做项。

### 5.4 依赖与资产锁定

manifest 至少记录 model revision、每个 shard SHA256、tokenizer/template hash、量化方案、Unsloth/unsloth-zoo/Transformers/PEFT/TRL/PyTorch/CUDA 版本，以及实际启用的 patched 模块。禁止以“latest”作为可复现实验版本。

外部文档的 24GB 可用描述与示例 notebook 的 28GiB 检查并不一致，说明版本和配置需要核对。本方案不预填 21.1GB 峰值；以本机完整训练步骤测量决定是否可行。[S15、S16]

## 6 实验矩阵与顺序

### 6.1 统一命名

R_T 为教师生成深度，R_L 为学生训练深度，R_E 为评估深度。S11 表示浅教师到浅学生；W31 表示三遍教师到一遍学生。字母 N/Q/G 作为底座前缀，例如 N-W31 与 Q-W31 是两个独立结果。

| 分支 | R_T | R_L | 参数集 | 作用与启动条件 |
| --- | --- | --- | --- | --- |
| B0 | 无 | 无 | 无更新 | 所有深度的冻结基线 |
| S11 | 1 | 1 | core Q/O，r8 | 首轮，普通自蒸馏控制 |
| W31 | 3 | 1 | 同 S11 | 首轮，检验 H1 |
| W33 | 3 | 3 | 同 S11，全梯度 | W31 有信号后，比较训练深度 |
| W33T | 3 | 3 | 同 S11，仅末遍梯度 | 区分深执行与深反传 |
| W32 | 3 | 2 | 同 S11 | R1 质量不足时的两遍出口 |
| W31D | 3 | 1 | 同 S11，差异加权 CE | H1 成立后，检验 H4 |
| C32 | 3 | 2 | query 或 96 标量之一 | 独立 controller 假设 |

每个完成训练的分支都先在 R_E=1、2、3 的原生路径评估。首轮只执行 B0、S11、W31；其余为条件任务。默认教师 R3 来源于 A4 的既有后训练深度和现有部署参考，R5 只有在独立任务上证明更强后才开放。

### 6.2 首轮的公平控制

S11 与 W31 使用同一候选题池、相同模板、贪心生成、相同最大生成限制和参数白名单。优化器配置相同，预算按下面两种合同分别匹配。教师输出长度会不同，因此同时报告题目覆盖、有效 completion token 数和更新次数。

筛选阶段主要比较固定有效 completion token 预算，按预先固定顺序消费完整样本，最多允许最后一个累积窗口造成超额，并报告超额 token 数。固定累积 8 个样本时，两臂优化步数可能不同；学习率 warmup/衰减均以已消费有效 token 占预算的比例为时钟。此结果表示预算下的训练效果，不能单独严格归因教师深度。

H1 的确认另做匹配题目比较：两臂使用完全相同的题目 ID、相同样本顺序和批次分组、相同优化步数，学习率以相同更新 step 为时钟，消费预先固定的完整 epoch；其有效目标 token 数允许不同并完整报告。只有等 token 比较与匹配题目比较方向一致，才把结果归为深监督的额外价值。若预算不足以完成此控制，保留为筛选结论。不得把“题数相同”代替“题目相同”，也不声称同时严格匹配所有预算。

W31、W33、W33T 和 W32 则使用完全相同的 R3 token 轨迹、loss mask、数据顺序及 token exposure。主要对照固定优化步数和 token 预算；额外报告等 GPU 时间结果，两种口径分别解释。教师生成成本列入总研究成本。

### 6.3 分阶段规模

| 阶段 | 数据与种子 | 预算建议 | 通过条件 |
| --- | --- | --- | --- |
| 深度信号检查 | 128 个独立题，R1/R2/R3 | 最多 2 GPU 小时 | R3 有明确净修复，且目标任务未系统性变差 |
| 成本与梯度探针 | 32 条完整短样本，1 种子 | 最多 2 GPU 小时 | 完整训练与重载可行，梯度和数值门通过 |
| 首轮筛选 | 最多 1024 个训练题，dev 128，筛选集 256，1 种子 | S11/W31 各最多 2 GPU 小时 | W31 相对 S11 有值得确认的信号 |
| 确认实验 | W31/S11 均用相同 3 种子与匹配预算，冻结独立盲测 | 总 GPU 预算再核定，建议先封顶 24 小时 | 置信区间、保留能力和部署门通过 |

以上是项目预算选择，不是速度预测。若 1024 题无法在预算内消费一遍，按固定 token 预算提前停止并如实记录。筛选集是开发证据，查看后不得再称最终盲测。正式声称浅训练优于深训练时，W33 也需相应的匹配种子重复；不能只重复表现较好的分支。

深度信号检查不以 128 题证明普适优势。其最小目的，是排除“这个任务分布上的 R3 教师并不更好”这一明显失败入口。若 R3 对 R1 的净修复≤0，先停止深教师分支；允许一次预先说明原因的分层任务复核。

### 6.4 按遍启用的因果消融

W31 有效后，在 R3 下运行 000、100、011、111 四种策略。0 表示该遍关闭更新，1 表示启用同一组新 LoRA。000 应复现 B0，111 应复现完整新模型；100 测首遍更新，011 测后续遍更新。

每种策略必须贯穿整个请求的 prefill 和所有 decode 步，从空状态重建自己的 KV、四站 conv 和消息历史。不能只在一个 token 改开关后沿用另一策略的 cache。强制共同前缀的 logprob 诊断和自由生成任务评估都要做，二者回答不同问题。

若 011 保留收益而 100 很弱，可支持“改进在后续遍发挥作用”；这不是各遍收益的线性加和。按遍开关需要 sidecar 或保留被改小矩阵的两套版本，不能把 LoRA 合并到唯一共享权重后仍声称首遍未变。

### 6.5 深训练与末遍截断

W33 保留跨遍梯度，W33T 在当前参数下无梯度计算前两遍，detach 进入最后一遍的所有依赖状态，再对最后一遍与 coda/head 求导。两者必须单独标记。

每个 optimizer 更新后，W33T 的前缀状态要用新参数重算。离线保存初始参数的第二遍输出再反复训练，优化的是另一个目标。若 W33 因显存无法运行，只能记为 BLOCKED；不能用 W33T 替代它后宣称浅训练优于完整深训练。

## 7 数据目标函数与监督选择

### 7.1 数据从项目任务开始

建议的首轮训练池为 1024 个独立题目族内样本：384 个可执行代码题，256 个数学或多步符号题，256 个中文指令与结构化工具调用题，128 个短检索或证据组合题。Java 作为代码题的优先组成，但保留 Python 等不同语言以检查是否只学到语言模板。

题数是初始配额，可以在执行前根据真实工作负载调整一次，并冻结到 manifest。代码执行使用隔离环境和固定测试；数学采用可核验答案；结构化输出用 schema 和语义校验；检索要求引用或答案与证据一致。每题保留失败原因，不能只保存成功教师。

按仓库、题目模板、改写来源和生成根节点分组切分 train/dev/screen/test，再生成教师答案。精确去重与近重复检查都在组边界完成。同一题的 R1/R3 轨迹、改写和不同语言版本不得跨 split。

最终盲测与筛选集隔离；不得根据盲测选择 checkpoint、学习率、深度、量化方式或报告任务子集。对公开基准可能存在的预训练污染，只能报告已采取的去重措施，不能声称完全无污染。

### 7.2 教师生成合同

教师冻结权重，使用 native R1/R3 和完全相同的 prompt token。首轮贪心生成，每题各一条；保存完整助手输出、停止 token、角色和 channel 边界、截断标记、生成深度、底座 hash 与验证结果。

保留模型原生聊天模板和结束规则。训练只监督助手允许学习的输出位置，排除 user/system/tool-result 文本；是否监督 analysis 与 final channel 在配置中固定。若任务含工具结果，结果由外部执行产生，继续作为上下文，不能伪装成助手目标。

基线不按正确性过滤教师答案。正确性用于诊断深教师净修复与破坏，以及后续独立的过滤实验。深教师答错的样本同样记录，不能把“更深”直接编码成“更好”。

首轮优先选能完整装入 1024 总 token 的短任务，并保留被排除长任务的统计。S11/W31 使用共同保留的题目 ID 集合；若任一教师轨迹超长，两臂按同一冻结规则处理，记录成对排除原因。超长或达到生成上限的样本不得补造 EOS。若需要训练截断轨迹，作为单独的数据版本，报告其比率与 loss 边界。最终任务评估中的超长、超时或无效输出继续保留分母。

### 7.3 基础损失

对冻结教师生成的 token 序列，在学生指定深度下做 teacher forcing。学生每个位置看到的是同一条冻结目标前缀，而非边生成边改变标签。

$$
\mathcal{L}_{\mathrm{CE}} = -\frac{\sum_t m_t \log p_\theta(y_t \mid x, y_{<t}; R_L)}{\sum_t m_t}
$$

mₜ 为合法助手目标位置的 mask。梯度累积窗口内先汇总有效目标 token 的 CE 总和，再除以窗口有效 token 总数；不直接平均各自已按长度归一的 microbatch loss。实现需要确认标签右移、有效词表、softcap 次序、padding mask 和 token 边界。应先用小序列逐 token loss 与高精度参考核对，再启用融合 CE。

prompt 不计 loss 不等于 prompt 状态可 detach。prompt 中的可训练 core 已经影响后续输出；如果采用 prefix stop-gradient，必须把它命名为近似目标并增加对应控制。

### 7.4 可选的深浅分歧加权

只有 H1 成立后才运行 W31D。在同一个冻结 R3 目标前缀上，分别用 native R3 与 native R1 从头构建各自历史，并计算目标 token 的 logprob 差：

$$
d_t = \log p_{0,R3}(y_t \mid x, y_{<t}) - \log p_{0,R1}(y_t \mid x, y_{<t})
$$

初始建议把训练集内正 dₜ 的最高 20% 位置标为候选，权重设 2，其余设 1，再按有效位置均值归一为 1。比例和权重是待验证选择，首轮只用这一组，避免网格扩大。

对照保留均匀 CE、相同数量随机位置加权，以及按相同 role/channel 分布抽样的随机加权。若优势只来自结束标记或 JSON 符号，应解释为格式学习，不宣称更强推理。

分歧分数用冻结底座计算并缓存，不能随学生更新偷偷改变目标。T46 的 top-2048+tail KL 可用于筛查分布差异，但若实际目标 token 不在 top-k 内，必须另算它的精确 logprob；稀疏 KL 也不能替代完整序列评分。[S04]

### 7.5 数据储存策略

基线只存 token IDs、mask 区间、校验结果与必要 metadata。100 万个 int32 token 约 4MB；相同位置的全词表 FP32 logits 约 804GB，既无必要也不符合当前磁盘预算。只有诊断子集保存 logits 或稀疏分布。

top-2048 的 int32 ID 与 FP32 值约 16KiB/位置，5 万位置约 0.76GiB，尚未计索引开销。设诊断位置上限并单独记账。保留数据内容 hash，确保同臂复现的是相同 token 而非重新生成的近似文本。

## 8 可微参考与梯度验收

### 8.1 保留必需的输入梯度

冻结基座参数意味着不计算其参数梯度；只要其输入依赖 LoRA 或 controller，仍需计算输入梯度。将冻结 coda、MoE 或量化 linear 整段包在 no_grad 中，会切断研究参数的优化路径。

首版采用全序列、use_cache=False 的可微因果 forward。保留短卷积时序、跨遍 bank 和消息语义，使用 checkpoint 重算降低激活。推理路径的 KV/conv 原地更新不自动满足 autograd；在独立验证之前，不把 cached decode 用作训练实现。[S08]

冻结前缀进入 checkpoint 时，优先使用通过参考验证的 non-reentrant 模式。若后端要求至少一个输入带梯度，在边界建立需要梯度的叶张量，不因此解冻 prelude 权重。W33T 的末遍也需同样检查；不能只看 forward loss 判断 checkpoint 正确。

### 8.2 状态的梯度合同

| 对象 | Q/O 全梯度训练 | Controller-only R2 | W33T 末遍截断 |
| --- | --- | --- | --- |
| 固定教师 token 与评分 | detach | detach | detach |
| 冻结 prelude | 可 no_grad | 可 no_grad | 可 no_grad |
| 首遍 core 及其 bank | 保留梯度 | 独立于 controller，可重算或缓存 | 当前参数重算后，边界 detach |
| 后续遍消息与中间状态 | 保留梯度或 checkpoint | 第二遍保留 | 最后一遍内部保留 |
| coda/head 输入路径 | 保留 | 保留 | 保留 |
| prompt 的可训练状态 | 保留 | 按真实依赖保留 | 仅按明确边界截断 |

W33T detach 的是最后一遍输入，包括 previous_block_states、previous_hidden_states 及所有跨边界依赖，不是最后一遍输出。前缀仍按当前参数完整执行。新实现若传入任何带旧图的 cache，必须显式证明它符合截断定义。

验证 W33T 梯度时，固定同一份已 detach 的末遍入口状态，对末遍局部目标做有限差分或 VJP 比较；另核验每次更新后重算前缀。对参数扰动后重新执行整个前向所得的完整导数，不应被要求等于这个截断梯度。

### 8.3 分三层验证

第一层用小模型和小张量验证算子。对固定路由、远离 top-k 并列和量化跳点的位置做有限差分或向量积比较，检查量化 linear、MoE 专家、短卷积、message mix、controller 的输入梯度。离散路由选择本身不要求可导；其已选路径的梯度和训练中采用的近似规则要写清。

第二层在 tiny 完整模型上比较全序列参考与优化实现的 loss、每个可训练张量梯度和一次更新后的输出。建议 FP32 小模型相对误差目标 1e-4，真实混合精度方向误差先以参考噪声校准。容差必须在查看训练收益前冻结；不能为通过门临时放宽。

第三层必须核验真实 A4 的实际量化资产、真实矩阵尺寸和 GPU 分支。对短序列采集真实输入与上游梯度，逐层/逐专家流式反量化到独立 PyTorch 参考，比较输入 VJP；至少覆盖 NVFP4/MXFP8 或 NF4 的实际类型、core 的局部/全局注意力、消息/controller、短卷积与 coda。reference 只临时展开所测模块，不要求整模型 BF16 常驻。

再选首个与最后一个 core 层的 Q/O adapter，在真实短序列上比较优化反向与重算参考的参数梯度；按需用固定路由、远离不连续点的方向导数检查补充定位。梯度重算开关、融合 CE 和实际 packed 反向都要进入覆盖清单，误差容差在观察收益前校准并冻结。缺少这些证据时 LPW02 标记 BLOCKED；不能仅凭非零梯度或训练 CE 下降宣告真实资产梯度正确。

完整步骤继续记录 loss、梯度范数、非有限值、参数变化、权重 hash 和保存重载输出。新 LoRA 常用 A 随机、B=0 初始化，首步 A 的梯度可为零；应检查 B 和随后步骤的 A，而非要求所有张量第一步都非零。

### 8.4 具体通过条件

- 参数白名单与预期 1,032,192 完全一致；冻结基座无意外参数更新。
- 同一物理 core 在各遍复用参数对象；遍数改变不复制 LoRA。
- 首轮 Q/O 仅检验其白名单梯度；controller 首遍旁路由结构与前向依赖验证。进入 C32、明确解冻所选 query 或标量后，再检查 R1 对该参数无梯度而 R2 有有效梯度；C32 使用自己的参数白名单。
- 关闭 LoRA 时参考输出复现基线；保存重载后 logits、loss 和下一步梯度在冻结容差内一致。
- 小样本训练能够降低训练 CE；这个检查只证明可优化，不作为任务能力提升。
- 梯度重算、融合 CE、packed 反向分别开启时通过对应参考比较。
- 验证按 token 的因果性，未来 token 改动不得影响更早 logits。

官方 tiny 测试可作为起点，但自定义 pass 策略、controller 更新和你的真实量化资产需要自己的针对性证据。所有训练参数必须出现在保存资产中；只验证“文件成功生成”不足以证明可重载。[S12–S14]

## 9 资源预算与成本门

### 9.1 显存账本

| 项目 | 计算或已知规模 | 含义 |
| --- | --- | --- |
| A1 文件 | 17,629,760,736 字节，约 16.42GiB | 文件体积不是训练峰值 |
| 26.4B 的 BF16 权重 | 约 49.17GiB | 全量 BF16 权重本身已超出 24GB 卡 |
| core Q/O r8 参数状态 | 按 16 字节/参数约 15.75MiB | 不是总训练内存 |
| embedding 与有效 head 的 BF16 | 合计约 1.721GiB | 转换后总量，文件账本只加增量 |
| FP32 logits，B1，1024 token，按 padded 词表 | 约 0.767GiB | softcap/CE 可能再产生中间副本 |
| FP32 logits，B1，2048 token，按 padded 词表 | 约 1.534GiB | 融合或分块 CE 为前置项 |
| R3 的 24 份 4D 消息同时保留，1024 token，F32 | 约 0.844GiB | 重算可降低，不是 R1 固定占用 |

以上除 A1 文件外为按配置推导。[S02、S05、S08] LoRA 参数状态按 BF16 权重/梯度、FP32 主副本及两个 Adam 状态合计 16 字节估算；若实现采用 FP32 参数/梯度则也需按实际 census 重新记账。激活、workspace、allocator、反量化 scratch 和 CUDA 上下文另计。

logits 上界使用 padded=201024，HF 有效 head=200058，实际输出略小。embedding/head 的 1.721GiB 不能再无条件加到文件总体积上；若二者原为 Q8_0，转 BF16 的增量约 0.807GiB，实际按逐张量类型计算。

### 9.2 起步配置

建议 rank=8、alpha=16、dropout=0，基座 BF16 计算，逐张量保留训练后端与原 checkpoint 要求的高精度模块，尤其不将 message gate 纳入 4-bit。权重、计算与累加 dtype 分别导出，不能用“controller/norm 全为 F32”替代真实清单。microbatch=1、梯度累积=8、checkpoint 开启、融合或分块 CE 开启。LoRA 学习率先用 5e-5，AdamW 的 beta=(0.9,0.95)、weight_decay=0、clip_norm=1，5% warmup，之后线性衰减到 0。

这是本项目初始搜索点，不是论文超参数的移植保证。先跑一遍固定 token 预算；允许 dev 支持时把学习率下调到 1e-5 再试一次。首轮不同时搜索 rank、dropout、目标模块与学习率。两次失败后按第 12 章停止规则处理。

长度从 256、512 到 1024 逐级探测；每级完成 5 个 warmup 与 20 个计时 optimizer step，至少一次保存重载。正式数据使用能完整容纳任务的已通过长度，2048 只在 1024 稳定并有资源余量后开放。200K 是推理回归长度，不是首期训练目标。

### 9.3 硬资源门

实际设备总显存、空闲显存以现场为准。建议峰值总占用留出至少 2GiB 余量，同时报告 PyTorch allocated/reserved 与设备进程占用，避免只看一个计数。峰值必须覆盖反向、optimizer、评估切换和保存流程，不能只测 load 后。

64GB RAM 下建议训练进程峰值 RSS 控制在 48GiB 内，为操作系统、文件缓存与 loader 留余量。采用逐 shard、逐专家的流式读取和转换；禁止同时驻留全量 BF16 base、FP32 副本与大转换缓冲。

磁盘按实际路径盘点。标准全模型 16 位 merge 和 GGUF 中间文件可能合计超过百 GB；本机优先小 sidecar 与逐矩阵转换。若必须完整导出，先测可用空间与峰值计划，不能假定几百 GB SSD 足以同时保留所有模型版本。[S15]

任何 OOM、非有限梯度、持续换页或资源门失败，都停止扩大数据。依次考虑缩短完整任务长度、确认消息重算、减少诊断缓存、改用 Q 路径；CPU offload 是改变成本结构的独立配置，需重新计时。

### 9.4 成本估算与摊销

$$
T_{\mathrm{teacher}} = \sum_i \left(T_{\mathrm{prefill},i} + \frac{N_{\mathrm{out},i}}{v_{\mathrm{decode},i}}\right)
$$

$$
T_{\mathrm{train}} = N_{\mathrm{optimizer\ steps}} \times t_{\mathrm{step}}
$$

分别用 R1/R3 的实际 prefill 和输出分布估算教师时间，用真实 forward/backward/optimizer 步长估算训练时间。若有工具执行或失败重试，同样计入。不要从论文或 A100/PRO6000 的步时推算 4090。

部署收益按真实请求耗时差计算。若离线总成本为 C 秒，部署每个请求平均节省 Δt 秒，则回本请求数为 C/Δt；Δt≤0 时不存在速度回本。质量改善和成本摊销可并列报告，但不把质量价值臆测为金钱收益。

实验计划表只给预算上限，不给“几天必然完成”的承诺。LPW02 结束后用实测速率补齐预计完工时间、数据上限和扩展成本，再启动长任务。

## 10 质量统计与性能验收

### 10.1 主指标与保留能力

主指标为固定任务集的可验证成功率，初始权重按代码 37.5%、数学 25%、中文指令/结构化调用 25%、检索 12.5% 固定，与首轮数据配额一致；执行前可依据真实负载调整一次。代码以通过测试为准，结构化调用同时满足 schema 和语义条件，数学与检索按预定义评分。贪心设置下记录 pass@1；若加入采样，需另立种子与采样预算。

辅助指标包括 completion NLL、深浅修复/破坏率、输出长度、停止行为、格式错误与超时。隐藏思考 token、最终答案 token 和工具耗时分别记录。单看最终答案更短或 decode tok/s 更高，都不足以证明端到端更快。

保留能力覆盖中文指令、代码、结构化输出和检索，另有长上下文回归。量化或训练造成的任务得分改变应按相同问题配对比较，避免分布更换带来的假增益。

### 10.2 两种采用门槛

**质量出口建议门槛：** 预先固定 R3 主任务成功率，W31 相对 B0 的配对 95% 区间下界大于 0；确认 H1 还要求 W31 相对 S11 的相同区间下界大于 0。仅胜过 B0 可以记录自蒸馏收益，不能确认深教师特有收益。若多个主任务并列作显著性声明，采用 Holm 校正，或预先固定唯一主指标。

H1 的正式主比较为 R_E=3 的 W31 对 S11；R1/R2 作为次要结果，不能在看到盲测后更换主深度。两臂使用相同的三个预定确认种子、相同题目配对与评分权重，报告按种子分层的差异；效率出口的候选深度和 checkpoint 也必须在打开最终测试前由 dev 冻结。

**效率出口建议门槛：** 少遍候选相对当前最佳参考的成功率差，一侧 95% 区间下界高于 −2 个百分点；同时完整请求中位耗时至少下降 10%，p95 不恶化，成功任务/总时间至少提高 10%。这些是项目起始决策门槛，执行前可依据服务需求调整并冻结。

两条出口均需保留能力和部署正确性通过。每个预先指定的关键保留任务，新候选相对参考的成功率差，其一侧 95% 区间下界必须高于 −2 个百分点；更严格的业务界值需事先冻结。未达门槛记为非劣证据不足，不予通过。不能用“没有显著下降”代替“非劣成立”。

### 10.3 样本量不能被小 pilot 替代

对配对二元成功结果，记 q 为两模型结果不一致的比例，ε 为希望证明的非劣界。在预计真实差值为 0、问题独立且使用同一 q 近似方差时，用正态近似估算一侧 95%、80% power 的数量：

$$
n \approx \frac{(1.645 + 0.842)^2 q}{\varepsilon^2}
$$

当 ε=0.02，q=0.05、0.10、0.20 时，约需 773、1547、3093 个独立问题。这个估算忽略聚类、非对称差异和多重比较，只能用于预算；正式样本量用 pilot 的 discordance 及任务分组重算。

因此 128 或 256 题只适合筛选。若无法承担正式样本量，应交付“有趋势的探索结果”，不能写“已经证明 2% 非劣”。题目按仓库或模板存在聚类时，以组为 bootstrap 单位；同题三个训练种子不等于三倍独立题数。

建议报告每个种子的结果及区间，再提供按问题组和种子分层的总体分析。失败、超时、无效输出均保留分母；不得只统计成功请求。

### 10.4 性能测量协议

采用同一二进制、同一 GPU 状态、相同 prompt token、最大输出限制和缓存精度。固定 warmup 规则，用 A/B/B/A 交替顺序做配对测量，报告重复次数、温度和背景负载。既有记录出现过明显会话波动，单次速度不能作为小幅优势证据。[S04]

至少输出 TTFT、prefill 吞吐、decode 吞吐、完整请求 wall time、峰值显存、thinking/final token 数、成功率与超时率。核心效率指标定义为：

$$
E = \frac{\sum_i \mathrm{success}_i}{\sum_i \mathrm{wall\_time}_i}
$$

时间分母包含失败与超时。不要只用成功样本的条件平均延迟，否则把难题失败删掉可能制造虚假速度优势。

### 10.5 草稿与长上下文

现有草稿 taps=[5,23,41,48] 与 R3 的 48 次访问绑定，R2 仅 36 次访问，当前 enable_spec 检查不能直接通过。少遍首轮使用 plain target；若后续训练新草稿或重新选 tap，成本独立核算。[S02]

R3 新目标先通过 plain target 验收，再启用现有 DSpark/DFlash2。重新测 feature 差异、每位置接受率、平均接受长度、verify/replay 时间和净速度；即使最终 argmax 接近，草稿特征分布也可能变化。

长上下文按 32K、128K、200K 顺序扩大。使用配对检索、多证据组合、代码上下文与指令保持任务；针测试作为其中一项。200K 的 KV8、新目标与 plain/spec 都需独立测试。现有 K18 结果不能直接继承到新权重。

## 11 推理引擎接入与数值合同

### 11.1 外部训练与 Rust 推理的分工

训练使用可微参考，Rust 引擎负责真实执行、trace、速度、缓存和草稿验收。当前引擎没有 autograd、optimizer、训练 CLI 或现成 adapter loader；本方案不要求先为整个引擎增加通用训练能力。[S02、S06]

首轮可在外部参考完成机制筛选，但部署收益必须经引擎复验。先保存轻量 sidecar，使同一训练资产可以按遍启用并做精确消融；只有固定启用策略确定后，才比较预合并加重新量化的部署方案。

### 11.2 Q/O 的准确接线

ΔQ 以 controller 之后、norm 之后的 2304 维 normed[0] 为输入，加在基座 Q 投影输出上，并位于 Q clip/attn_prep 之前。原生首遍没有 controller，但同样通过这个归一化投影入口。[S02]

ΔO 以输出 sigmoid 门之后的 3072 维 attention 为输入，加在 WO 之后、post-conv 之前。不能用 2304 维 residual hidden 代替 attention 输入。decode、small-batch、prefill 和 verify 的不同计算分支都要覆盖。[S02]

$$
y = \operatorname{BaseKernel}\!\left(W_{\mathrm{packed}}, Q_{\mathrm{act}}(x)\right) + \frac{\alpha}{r} B\!\left(Ax_{\mathrm{sidecar}}\right)
$$

Rust 基座投影使用 QAct 激活量化路径；外部训练通常采用 BF16 激活，这也是 B0→D0 漂移的一部分。Q 旁支输入为量化前 normed[0]，O 为 gate 后、量化前 attention，不能在某条融合分支换成解码后的 QAct。

为便于首次核验，建议旁支参数、输入和累加采用 F32，训练参考的该旁支也明确关闭 autocast；若后端只支持 BF16 LoRA，须另定义并验证相同的转换/累加合同，不沿用 F32 的等价结论。按 PyTorch [out,in] 约定，A_Q=[8,2304]、B_Q=[3072,8]、A_O=[8,3072]、B_O=[2304,8]；内核布局转换只做一次并写入 manifest。

运行时旁支与先反量化、加 ΔW、再量化为 Q8_0 不是同一个数值对象。若小更新被重新量化抹掉，应保留 sidecar 或停止该导出路线。数值等价门适用于同底座、同算子合同的实现；B0→D0/B1→D1 的转换漂移另报，不能直接套 tiny FP32 的容差。

### 11.3 按遍启用与缓存身份

现有 layer 参数主要是物理层、slot 和 loop_i，并没有通用的真实 pass 标识。新增按遍策略要显式传递 pass，不能从物理层号或 slot 随意推断。

缓存和 CUDA graph 的身份至少包含 base hash、adapter hash、启用的物理层、pass 数与 mask、KV 精度、草稿 feature/tap 版本。换模型、更新 adapter 或改深度时重建状态，禁止复用旧 KV、conv 和跨遍消息。

关闭 adapter 必须直接走原执行分支；不能假定“做一次零矩阵加法”在所有融合或量化路径上都逐位相同。controller overlay 同样需默认关闭时不改变加载与运算顺序。

### 11.4 序列化与加载检查

sidecar 包含 schema 版本、底座和 tokenizer hash、训练后端版本、张量名称/shape/dtype/hash、rank/alpha、物理层索引、布局约定、pass 策略、有效词表与 softcap。loader 对缺失、多余、不匹配或非有限张量拒绝加载，不能静默跳过。

若研究 controller query 或标量更新，必须显式保存全部训练参数。当前 Unsloth merge writer 的受支持更新集合有限，不保证直接解冻的 controller 或新增标量自动写回。应通过“更新前后张量清单 → 保存资产 → 新进程重载 → logits 与下一步 loss”闭环验证。[S09]

N/Q 训练路径都建立各自的导出身份。N 首轮只导出小 sidecar，专家资产不变。Q 的 D0/D1 必须由实际量化数值 Q 出发，并经过引擎支持的格式、容量和数值门；不能直接把通用 q4_k_m 当作已支持输入。重读发布权重加 Δ 的 M0/M1 单独标记跨底座迁移。Q 的 LoRA 不直接套到 A1。

### 11.5 正确性验收顺序

1. 关闭 adapter，原路径在现有固定测试中回归；同时核对加载资产 hash。
2. tiny 与真实短序列上，参考、sidecar、可选 merge 三种路径比较 logits、目标 token logprob 和任务输出。
3. 同一个候选模型比较逐 token decode、chunked prefill、verify、接受提交和拒绝回滚；检查每个 slot、conv 与 cache 位置。
4. 校准 T46 稀疏筛选后，在关键位置补全词表比较；新模型不直接继承旧 top-k 误差标定。
5. 完成任务与长上下文保持，最后测草稿速度和整体效率。

T45 的现有 t45-diff 会打印 identical/first difference，但即使发现差异仍返回成功。自动门必须检查预期访问数、slot 身份、所有 identical、非有限值与非空输出；exit code 为 0 不构成通过。现有 JSON 未完整暴露张量 shape，必要时为校验输出增加长度字段；比较函数当前采用最短长度，不能据此证明 shape 相同。[S06]

性能路径若不能满足当前精确 decode/verify 语义，应先隔离为实验模式。更改现有等价标准需要独立说明，不能为了新 adapter 通过而降低旧门槛。

## 12 工作包退出条件与产物

### 12.1 T35 下的任务拆分

下列名称和目录均为建议新增项，不是当前已存在的命令。它们应追加到 T35 的研究记录，不挤占已有主线任务编号。

| 子任务 | 工作与主要产物 | 依赖 | 结束门 |
| --- | --- | --- | --- |
| LPW00 | 固定版本、去重、配置与评分合同 | 无 | manifest、实验矩阵可复核 |
| LPW01 | native R1/R2/R3 深度信号与数据切分 | 00 | 教师有净修复，数据身份清楚 |
| LPW02 | packed/NF4 接入、梯度与成本探针 | 00 | 正确性、显存和步时通过 |
| LPW03 | S11/W31 首轮，dev 选择与独立筛选 | 01、02 | H1 有确认价值或停止 |
| LPW04 | W33/W33T、按遍消融，必要时 W32 | 03 | 明确 H2 与少遍适配边界 |
| LPW05 | 差异加权或 C32，二者串行选择 | 04 的信号 | 新分支胜过相应强控制 |
| LPW06 | sidecar、D0/D1、引擎数值闭环 | 03，可与 04 研究准备交错 | 导出与缓存合同通过 |
| LPW07 | 三种子确认、保留能力、长文与草稿 | 04、06 | 质量或效率出口通过 |
| LPW08 | 复盘、归档、采用或关闭 | 前序结果 | 结论有证据、成本可追溯 |

GPU 作业保持串行；CPU 数据清洗、源码审查与报告可并行。LPW04/05 不默认全部执行，按结果只开放一个最有解释价值的分支。

### 12.2 建议产物目录

```text
bench/research/lpw/<run_id>/
  manifest.json          # 版本 身份 预算与主指标
  trainables.json        # 逐张量白名单与参数计数
  data_manifest.json     # split 分组与内容 hash
  teacher_r1.jsonl       # 完整 token 与生成元数据
  teacher_r3.jsonl
  grad_probe.json        # loss 梯度 参考误差
  memory_timing.jsonl    # 完整步骤的资源测量
  eval_paired.jsonl      # 每题每深度 成败与耗时
  adapter/               # sidecar 与校验 manifest
  export_comparison.json # B0 B1 D0 D1
  decision.json          # 状态 证据 下一步或停止原因
```

脚本建议放在实验计划的 tools/lpw/，推理资产接口放在引擎相应 loader/model 模块。每个脚本的存在和实际命令在实现阶段登记；此文不提供虚构的可执行 CLI。

### 12.3 状态与停止规则

沿用项目的 NOT_RUN、RUNNING、PASS、FAIL、BLOCKED、NO_BENEFIT、DEFERRED。PASS 必须对应具体门，不能把“测量完成”解读为假设成立。FAIL 表示正确性失败；NO_BENEFIT 表示正确实验下无足够收益；BLOCKED 表示当前资源或功能无法完成必要对照。

发生以下任一情况立即停止扩大实验：梯度路径断裂、权重或数据身份不清、保存丢参数、因果 mask 错误、非有限值、超出资源门、测试集参与选择。修复后重新跑对应入口门。

机制收益连续两次有依据的尝试仍未成立，不继续扩大数据与 rank。每次重试必须记录一个具体假设，例如学习率过大、明确的量化反向错误或样本截断失衡；“可能再多训一点”不算证据。

若只有量化副本收益，保持研究结论并停止部署承诺。若只能提升 R3 质量，按质量出口评估。若目标质量提升但草稿使总时间恶化，单列是否值得重训草稿，不把新增工程隐藏在 LPW 成本里。

### 12.4 与既有主线的关系

K18、K15、K13、K14、T47 的优先关系保持现有计划。LPW 使用明确的研究窗口，复用 T15 trace、T18 深度控制、T45 等价检验、T46 分布比较和未来 T49 role/channel 统计；复用前确认工具实际输出语义。

T33/T34 继续保留原状态。训练后若获得新的少遍质量、真实草稿兼容性或显著成本证据，可以创建针对新 checkpoint 的复验记录；不能直接覆盖旧结论。

## 13 首次执行顺序

### 13.1 第一工作窗口

先完成 LPW00：固定底座、源码、工具链和当前生产比较对象；选定 N 路径，列出 Q 备用条件。建立 train/dev/screen/test 的分组切分和评分脚本，冻结唯一主任务指标与出口门槛。

随后并行准备 LPW01 的 128 题与 LPW02 的 tiny 参考。进入 GPU 窗口后先测加载、短序列梯度、完整步骤资源和重载，再用同一底座生成小批 R1/R2/R3 结果。若 N 路径未通过资源门，按相同合同切到 Q，不预生成大规模 native 教师。

该窗口的交付是可行性结论，不要求产生“更好的模型”。应能回答：底座是否一致、梯度是否正确、R3 是否值得作教师、每步实际成本是多少、下一窗口最多能做多少有效 token。

### 13.2 第二工作窗口

只在两个入口通过后生成首轮固定训练池，执行 S11 和 W31。先做同一小批数据的 smoke 检查，再运行冻结预算；dev 用于 checkpoint 选择，screen 用于是否进入确认。保留所有失败和中间 checkpoint 的成本记录。

若 W31 相对 S11 没有合理信号，先解释监督差异、目标长度和底座漂移。若有信号，优先按遍消融与 R3 保持，再决定运行昂贵的 W33 或较接近部署的 W32。

### 13.3 进入引擎验证

用最小 sidecar 实现 Q/O 更新和 pass 策略。先验证 000/111 与参考，再跑完整 cache、T45、T46 和任务闭环。只有短上下文成功，才开放 32K→128K→200K；只有 R3 target 自身正确，才评估现有草稿。

采用前最后一份报告必须能把四个差异分开：教师深度、学生训练深度、量化转换、推理加速组合。无法分开的收益保留为观察，不作为因果结论。

### 13.4 现场运行规则

后续执行沿用项目 AGENTS 与 runbook 的 GPU 串行、lab_window、版本固定和 driver guard。直接调用 driver_guard.sh check 时需传入原 baseline 路径，不能省略参数。实际服务状态与当轮授权以现场核对为准，不沿用旧实验记录推断当前服务已经停止。[S17、S18]

本方案没有运行 GPU、安装依赖、改变驱动、暂停服务、修改远程仓库或发布资产。文档交付不需要这些动作；真正执行时，在已授权范围内推进，并仅在触及现有项目明确要求的额外资源或运维边界时处理相应授权。

## 附录 A 建议实验配置合同

以下为实现阶段的配置草案，不是现有程序可直接执行的参数。实现时将 unresolved 字段填成真实值，缺失时拒绝正式运行。

```yaml
schema: t35_lpw_v1
status: NOT_RUN
run_id: unresolved
base:
  family: A4_varloop
  source_revision: 91a57fe
  shard_sha256: required
  train_backend: native_packed_or_nf4
  quant_recipe_hash: required
  tokenizer_hash: required
  chat_template_hash: required
  dependency_lock_hash: required
arm:
  name: W31
  teacher_passes: 3
  student_train_passes: 1
  evaluation_passes: [1, 2, 3]
  teacher_decode: greedy
  teacher_generation_cache: native_per_depth
adapter:
  physical_layer_start: 6
  physical_layer_end_exclusive: 18
  target_leafs:
    - self_attn.q_proj.linear
    - self_attn.o_proj.linear
  rank: 8
  alpha: 16
  dropout: 0
  shared_across_passes: true
  expected_trainable_numel: 1032192
  parameter_dtype: float32
  branch_compute_dtype: float32
  branch_autocast: false
  pass_policy: all

training:
  use_cache: false
  gradient_checkpointing: true
  gradient_mode: full
  base_compute_dtype: bfloat16
  special_module_dtype: model_required
  sequence_length: 1024
  micro_batch: 1
  gradient_accumulation: 8
  learning_rate: 0.00005
  optimizer: AdamW
  betas: [0.9, 0.95]
  weight_decay: 0
  max_grad_norm: 1
  warmup_fraction: 0.05
  completion_token_budget: required_after_probe
  comparison_protocol: token_budget_screen
  scheduler_clock: valid_completion_tokens
  loss_reduction: token_sum_over_accumulation_window
  max_gpu_hours: 2
  loss: completion_cross_entropy
  loss_channels: required_before_generation
  checkpoint_selection: fixed_dev_only
  seed: required
evaluation:
  primary_metric: verified_success_rate
  paired_by: problem_group_id
  noninferiority_margin_pp: 2
  latency_improvement_target_percent: 10
  final_test_hash: required_and_sealed
resources:
  vram_headroom_gib: 2
  process_rss_budget_gib: 48
  disk_peak_budget_gib: required_after_inventory
```

正式 manifest 还需增加 actual modules census、实际总显存、模型矩阵 dtype、CE/softcap 实现和完整软件版本。设置值与实际生效值分别记录，避免 patch 或 wrapper 静默改写配置。

匹配题目确认时，将 comparison_protocol 设为 matched_problem_confirm，scheduler_clock 改为 optimizer_step，并冻结共同题目 ID、批次与总更新次数；此配置不再声称有效 token 数相同。

## 附录 B 样本与验收记录合同

### B1 教师样本必填字段

| 字段组 | 必填内容 |
| --- | --- |
| 身份 | problem_id、problem_group_id、split、数据版本与 hash |
| 底座 | base/shard、量化方案、tokenizer、template、backend 版本 |
| 输入 | prompt_token_ids、角色/channel 区间、mask 与位置规则 |
| 生成 | R_T、greedy 参数、完整 output_token_ids、停止原因、截断标记 |
| 监督 | assistant loss 区间、label shift 规则、有效 token 数 |
| 验证 | 成功/失败、评分器版本、测试结果、失败类别 |
| 成本 | prefill 秒、生成秒、输出长度、峰值显存、重试次数 |

可选差异加权字段包含每个目标 token 的冻结 logprob_R1/logprob_R3、评分模式与权重。若一个值来自稀疏近似，必须附 approximation 标记，不能和精确 logprob 混列。

### B2 每个训练结果必填字段

按第 8–11 章保存 token exposure、题数、步数、梯度、资源、loss、checkpoint 选择、seed、异常成本及导出身份。最终结果表保留 B0/S11/W31，不能只展示最佳模型。

### B3 提升采用之前的证据清单

- 版本、底座、数据、评分器与可训练参数均可复现。
- 深教师相对浅教师的修复与破坏记录完整，监督改进未由正确性过滤偷换。
- 梯度参考、因果性、保存重载与资源门通过。
- 控制组和主实验使用冻结预算；任何缺失对照明确标记。
- 独立测试未用于选择，区间和功效与结论强度相符。
- D0/D1、原生深度、prefill/decode/verify/rollback 通过。
- 草稿接受率与完整请求成本重新测量；长文证据覆盖新权重。
- decision.json 明确采用、继续、停止或阻塞，并列出直接证据。

## 附录 C 固定来源与资产身份

所有来源核验日为 2026 年 11 月 29 日，采用固定提交链接。动态模型卡与文档仍可能更新；执行时保存内容 hash。正文引用 [Sxx] 对应下列条目，论文表格以 PDF v1 编号为准。

### C1 论文与项目

[S01] [Learning from Recurrence 论文 v1 PDF](https://arxiv.org/pdf/2611.33468v1)。重点为 §2，表 1/3/4/6/7 与附录 B/C/D。

[S02] [引擎 inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/model/src/inkling.rs)。Config、LoopLayer、enable_spec、forward、layer 为主要定位点。

[S03] [循环研究计划 06](https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md)。T35、少遍适配器与可微量化参考。

[S04] [任务与测量记录 07](https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)。T32–T49、K18 及现有状态。

[S05] [原生 checkpoint loader](https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/loader/src/inkling_checkpoint.rs)。plan、controller 映射及 MsgQuery 转换。

[S06] [引擎 CLI](https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/cli/src/main.rs)。cmd_t45_diff、cmd_trace。

[S07] [Trace schema](https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/docs/trace.md) 与 [probe 实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/b0f65b06828d5896813c95e42af377b73445927f/crates/model/src/inkling/probe.rs)。

[S08] [项目锁定 HF 模型参考](https://github.com/huggingface/transformers/blob/3d2d3b3f7bed13f858da128cd932a2f8d36e1490/src/transformers/models/inkling2_loop/modeling_inkling2_loop.py) 与 [cache_utils](https://github.com/huggingface/transformers/blob/3d2d3b3f7bed13f858da128cd932a2f8d36e1490/src/transformers/cache_utils.py)。

### C2 训练路径与验证边界

[S09] [Unsloth Inkling 支持与保存逻辑](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/unsloth/models/inkling2.py)。目标模块映射、消息 checkpoint 与 merge writer。

[S10] [原生 packed experts 支持](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/unsloth/models/inkling2_packed.py)。开关、格式、NF4 inert 条件。

[S11] [GGUF packed 输入梯度](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/unsloth/models/gguf_packed.py) 与 [架构映射](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/unsloth/models/gguf_packed_archs.py)。包括 varying-loop 拒绝条件。

[S12] [Tiny LoRA parity 测试](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/tests/test_inkling2_lora_parity.py)。

[S13] [Tiny GGUF Inkling 格式与前向测试](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/tests/test_gguf_packed_inkling2.py)。

[S14] [Tiny packed experts CPU 梯度测试](https://github.com/unslothai/unsloth/blob/dd63efc1a26c30af99606c11d9beef08cd954b5e/tests/test_inkling2_packed_experts_gloo.py)。

[S15] [Unsloth 官方微调文档](https://unsloth.ai/docs/models/inkling-2-mini/fine-tuning)。外部配置的显存、加载与导出说明。

[S16] [官方示例 notebook](https://github.com/unslothai/notebooks/blob/main/nb/Inkling_2_Mini_%2826B%29-Conversational.ipynb)。本次核验的 VRAM 检查与示例配置；执行前需固定实际提交。

[S17] [项目运行手册](https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/08_runbooks.md)。

[S18] [项目 AGENTS](https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/AGENTS.md)。

[S19] [资产与模型记录](https://github.com/lkyprogramer/CodexGame/blob/e07dcc95dccf711d3088005c89a3d417238b8999/docs/inkling-4090-lab-v3.0/docs/01_model.md) 与 [官方 A4 模型卡](https://huggingface.co/thinkingmachines/TML-d24-varloop-research)。

### C3 完整提交

```text
engine main
  b0f65b06828d5896813c95e42af377b73445927f
CodexGame 4090-report
  e07dcc95dccf711d3088005c89a3d417238b8999
HF semantic reference
  3d2d3b3f7bed13f858da128cd932a2f8d36e1490
Unsloth source audit
  dd63efc1a26c30af99606c11d9beef08cd954b5e
```

### C4 资产校验

A1：unsloth/Inkling-2-Mini-GGUF@8078d14，Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf_file。下列身份来自项目记录，正式运行需对本地文件重新校验。[S19]

```text
A1 bytes: 17629760736
A1 SHA256:
e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3
```

A4：thinkingmachines/TML-d24-varloop-research@91a57fe。主 shard 为 19,526,019,168 字节，mtp 资产为 635,801,416 字节。以下 SHA256 均为完整单行值，可直接用于校验。[S19]

```text
A4 main SHA256:
79e60b65c4f2a2a5acdb8e3c7b6994bf00da5477f45d18027afbfad752a64595
A4 mtp SHA256:
905d548692b1eb1d1aa278b8798db66ff88d94d0fc7609bf77baab90e99c76c7
```

这份文档的采用建议是先完成 LPW00–LPW03。是否投入完整深训练、controller 扩展和草稿适配，由这些任务产生的真实结果决定。
