# Ettin-Zebro × Qwen4 / Inkling：质量诊断、跨循环蒸馏与低成本模型优化独立探索方案

**日期：2026-12-25（北京时间）｜版本：v1.0｜性质：独立技术储备、可交接实验设计，非生产改造授权**

**目标平台：RTX 4090 24GB（Ada SM89）、Xeon Silver 4216 16C/32T、约 62.5 GiB 可用 RAM、PCIe Gen3 ×16（历史 pinned H2D 约 8.1 GB/s）。**

**目标项目：** [inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine) 与 [CodexGame 实验台账](https://github.com/lkyprogramer/CodexGame/tree/4090-report)。Qwen4-35B-A3B 是现有主要服务模型；Inkling-2-Mini / Base 是原生循环与 C32 研究对象。两条模型线不得混为一谈。

**执行建议：** 后续执行者按本文的 E00–E07 分段领取任务，先做 CPU 资料与判分闭环、再按已批准的 GPU 窗口执行；任何训练、部署、变更运行状态需单独批准。本文不占用用户当前 GPU 测试计划，未改动生产代码、配置、权重或台账。

---

## 0. 一页决策

### 0.1 核心判断

Ettin-Zebro 最有价值之处，不是 17M/32M 编码器的 ONNX 内核，而是在极少标注样本、严格成本约束之下，组合了**已知困难负例、反事实样例、双视图预适配、同域蒸馏、同源权重融合、部署态量化校准和可拒答门**。这些手段与目前本项目的两个实际问题高度相关：

1. Qwen4 v3.0.517 最终质量告警集中在 F2 近名多跳查表，需回答究竟是实体区分、关系选择、状态传播、精度/权重改造还是草稿实现导致错误。
2. Inkling C32 跨深度控制器已经获得正向的小样本结果和低秩几何证据，但仍需回答恢复 NLL 是否等价于恢复真实跨循环计算，以及训练损失、教师深度、数据和种子分别贡献多少。

**首选：** 用现有六臂归因和 C32 冻结工作包作主线路，不另起大工程。先用反事实和错误去向定位，再决定是否值得训练；让任何训练最终由任务正确率、真实生成和墙钟性能验收。

| 优先级 | 工作包 | 本次新增价值 | 前置条件 | 最终交付 |
|---|---|---|---|---|
| P0 | E00 证据与数据合同 | 防止遗漏样本、重复 ID、配置漂移，确保后续能被独立复核 | 无 GPU | 固定版本清单、CPU 校验收据 |
| P0 | E01 F2 原有归因实验的离线错误解剖 | 用已有 oracle 定位具体错误类型、直接增量对比 | 归因结果可用；不修改原主检验 | 六臂错向矩阵、配对统计、归因建议 |
| P0 | E02 近名反事实辨别与稳定性 | 同一张表应变／不应变，区分字符串偏好、检索与组合 | E01 有近名或组合信号 | 独立世界成对测试、精确 oracle |
| P0 | E03 最终前向一致性 | 同导出态、同 softcap、同精度的质量证据，防止虚假 KL 收益 | CPU fixture 可先做；真实模型另约 GPU | 对账清单、D5 dual-KL 与原生验证 |
| P1 | E04 C32 跨 pass 状态诊断 | 区分单纯 sharpening、可读信息和被实际使用的中间状态 | 先用现有 mt_probe_v1 / 原生 R2/R3 | 同世界双题均对、读出/干预证据 |
| P1 | E05 小样本目标与教师消融 | 若诊断支持，令 C32 真正学习区分相似但因果不同的状态 | E04 有任务信号；等钟 C22/C32 对照先完成 | 预登记训练对照、三个种子、确认结果 |
| P1 | E06 现有 C32 三种子融合与谱控制 | 利用已经导出的增量验证低秩共享方向是否兑现任务收益 | 现有 loader 与权重清单 | 无训练秩曲线、置换控制、单模型决策 |
| 条件储备 | E07 原生 4090 / 任务级验收 | 将质量、草稿接受、真实耗时和内存统一结算 | 前面获得可重复正向证据 | 独立候选构建、回滚及最终门槛 |

### 0.2 设计选择与非目标

- 路径 A（本方案）：保留现有推理内核；在研究侧添加严格的 oracle、配对检验和低成本训练对照。收益最容易归因，成本与风险最低。
- 路径 B（仅条件储备）：如果后续证明缩减循环的主要损失来自跨 pass 状态辨别而非读取方式，且固定教师对照已过门，再引入小型状态预测头或对比损失。仅训练指定控制器与研究探针；部署头默认移除。
- 路径 C（边界）：Ettin 不是自回归 drafter、QSA 选择器或 KV 后端；本方案不把其 OpenDAL 权重塞进 token/verify 热路径，也不新建 ONNX/CUDA 后端。没有证据支持改变 Qwen4 的 GSQ-RCO 混合精度。本方案不重启已停止的服务，不开启 G4 重试，不对生产私有日志或其他用户数据作采集，不建设独立 Context Engine。

**预期收益类型：** E01–E03 以减少错误、减少无效 GPU 测试和错误的优化决策为主；没有声称直接提高 tok/s。C32 的速度收益必须来自经验证的真实 R3→R2 计算削减或其他实测改造，而非小分类器的体积。任何 E05/E06 的部署候选仍须经过 E07。

---

## 1. 证据与版本冻结

北京时间 2026-12-25 23:25 后重新读取三仓 HEAD，以下为本文件基准，不应拿未来 main 的结果填回历史。

| 对象 | 分支 / 版本 | 固定 Commit |
|---|---|---|
| Ettin-Zebro | main / v0.1.0 | [ca70ccc78551140985745c924e5bd31cbe9c1f36](https://github.com/321sssrt-bit/ettin-opendal-zebro/commit/ca70ccc78551140985745c924e5bd31cbe9c1f36) |
| 用户引擎 | main | [52f00d60cbf94809dc3edf6795528c9b71170357](https://github.com/lkyprogramer/inkling-4090-engine/commit/52f00d60cbf94809dc3edf6795528c9b71170357) |
| 用户台账 | 4090-report / v3.0.517 | [d4a912667f00487060b1890ddc2b4ed1a42f14f8](https://github.com/lkyprogramer/CodexGame/commit/d4a912667f00487060b1890ddc2b4ed1a42f14f8) |
| Qwen4 v517 历史实测实际构建 | fork 535540a、preset qwen4-rtx4090@1、draft d2f2892f | [收尾测量原始说明](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/results/q4_final_20261225/README.md) |

注意 main 的新增 Chat usage reasoning_tokens 会计不等于部署构建已变更。v517 是测量/文档版本，历史实际执行配置见上表；既有服务按用户决定停止，不得自行启动。

**证据编码：**

- **[SRC]** 固定提交的源码事实；不等于执行过。
- **[EXT]** 外部作者公开的测量、图片或模型卡，未在用户硬件复现。
- **[LED]** 固定台账里既有的局部实测/归档指标，不扩大适用范围。
- **[DER]** 基于已知数字的计算或分析，非新实测。
- **[PLAN]** 此次提出的未执行探索与验收要求。
- **[STOP]** 条件未满足则结束或留作储备。

原审计由两个真实 Astra 6.2 Max 子代理协作完成：一条审核 Ettin 的实现、训练与 X 串推，另一条核对本地引擎与实验台账。本文综合并复核原始固定提交，不将子代理建议本身当测量。当前只进行只读研究及文档编制。

## 2. Ettin-Zebro 实际技术构成

### 2.1 模型与成本

目标为 Apache OpenDAL GitHub PR/Issue 多标签打标。开源挑战的原目标是用小型本地模型替代依赖个人 Cloudflare Workers AI 凭据的标签流程。作者提交的是候选方案，不能称已经取代上游生产。

| 指标 [EXT] | 17M 版本 | 32M 版本 | 解释 |
|---|---:|---:|---|
| Ettin Encoder | 7 层，hidden 256 | 10 层，hidden 384 | ModernBERT 双向编码器，非 decoder-only |
| 词表及低秩嵌入 | 50,368×208 + 208×256 | 50,368×256 + 256×384 | 先因子化再量化左因子，并非缩小词表 |
| 量化 ONNX 文件 | 14.69 MiB | 25.88 MiB | 不是 RAM 峰值 |
| 完整单模型 bundle | 17.0 MiB | 28.3 MiB | 含 tokenizer、catalog、校准资产 |
| x86 单核 warm P50 | 102.7 ms | 226.0 ms | 非 AVX512 VNNI Colab Xeon，输入有截断 |
| x86 RSS | 134.8 MiB | 154.8 MiB | 进程内存，不含用户其他任务 |
| Strict166 组件 F1 | 80.8% | 84.8% | 不是普遍答题准确率 |
| Track B 组件 F1 / Exact | 94.3% / 85.3% | 96.2% / 89.3% | Live 标签参照，不等于 gold |
| Post-Rust 21 组件指标 | 91.3% | 95.2% | 已知迁移场景，小样本 |
| Track C 组件 F1 / Exact | 84.0% / 78.0% | 84.8% / 86.0% | 作者称零接触窗口，样本 50 |
| Prospective pooled AP（ARM） | 0.9478 | 0.9647 | 167×123 flattened micro AP，非请求准确率 |

数据来源：[模型卡](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/docs/MODEL_CARD.md)、[Benchmark](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/docs/BENCHMARK.md)、[PR-AUC 原始汇总](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/eval/pr_auc_summary.json)、[OpenDAL 原提案](https://github.com/apache/opendal/discussions/9913)。

**[SRC] 架构：** 文本编码一次；结构化 item features（20维）、component features（9维）、每个组件局部 token 位置（最多6）与预编码 catalog 向量联合评分。输出 PR category、Issue category、component、breaking logits，并可输出两个归一化的向量以重新构建 123 项 catalog。规则融合 title prefix、文件路径、语境中实际目标与顺带提及等。不是拿 123 个标签分别让大模型生成答案。

源：[运行时输入与分类](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/runtime/label_onnx.py#L263-L473)、[模型头](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/model_lib.py#L679-L753)、[catalog 重建](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/runtime/build_catalog.py)。

**[DER] 低秩嵌入规模：** 32M 词嵌入原矩阵约 19.34M 参数；因子化约 12.99M，减少约 32.8% 的嵌入参数；17M 原约12.89M，因子化约10.53M，减少约18.3%。这是与架构、秩、训练绑定的嵌入压缩，不是本地 PLE、LM head 或控制器天然可低秩的证明。对 C32 来说，优先使用已有控制器 SVD，而不是贸然移植嵌入分解。

### 2.2 X 推文六点逐一核实

来源：[作者原帖](https://x.com/monoumaru/status/2136469081805214174)、[FxTwitter 原帖 JSON](https://api.fxtwitter.com/2/status/2136469081805214174)、[公开串推镜像](https://xitter.gq/monoumaru/status/2136469081805214174)。原帖 JSON 无 article、thread 字段为空；后续六条从公开串推页面核对。数字为作者自报；模型卡及源代码可验证最终模块存在，但完整迭代消融未随 v0.1.0 发布。

| 技术 | 作者报告 [EXT] | 源码落实 [SRC] | 本项目迁移 |
|---|---|---|---|
| 双视图预适配上补垂直数据不足 | 单种子五折综合指标裸17M 80.01、32M 77.72、68M 76.50；InfoNCE 32M 79.90、68M 81.07 | 文本 A / 代码影响 B，排除校准 ID | 对 C32 保持冻结主干、避免用更多训练参数掩盖数据不足；按任务族隔离 |
| JEPA / InfoNCE | 17M 三种子 Track B 81.3→87.7；JEPA+MLM OOF 79.66 vs 无KD InfoNCE 78.10 | latent cosine + SIGReg；对称 InfoNCE；同目标重复项 mask | 匹配状态 vs 真实不同状态的探针；不直接宣称 C32 要完整 JEPA |
| 等价变换域适配 | 已知 core/→rust/ 路径迁移后仍有较高分数 | 同义路径镜像、同胞排除反事实 | 同世界 A/B、目标换位、无关行改名；检查真正的干预因果 |
| 同域教师 | 68M/32M 组合；图中混合60%/40%，17M OOF 无蒸馏78.10 vs v4 KD+Soup 80.71(s42)，81.11(s100) | 蒸馏及分阶段微调 | R3 原生教师、R2 同深度教师、gold 的严格对照；不是跨模型老师拼权重 |
| Model Soup | 32M v3 77.4/83.2/85.0，均81.9±4.0；v4 KD+Soup 83.3/84.8/85.1，84.4±0.9 | 同起点分支平均，双线性因子还原后 SVD | C32 已有三种子全形状 FP64 均值、对应谱控制；只做验证 |
| Reduced-range INT8 | 非 VNNI x86 U8S8 局部饱和问题 | MatMul/Gemm 动态 INT8 reduce_range=True；左嵌入另外逐行±127 | 作为低精度一致性思路；核对 D5 softcap 和真实量化前向 |

**方法学警告：** 第4、5项的跨版本图同时改变 KD 与 Soup，并非单变量消融，方差是三个种子的离散程度，不是 95% CI。[教师图](https://pbs.twimg.com/media/HaZCwDcbsAA31WL.jpg?name=orig)；[Soup 图](https://pbs.twimg.com/media/HaZC6e-bIAA1pRk.jpg?name=orig)。第2项不同容量、预适配目标、训练配方不能机械外推。强结论只允许来自同底座、同数据、同种子、同训练时钟的控制实验。

### 2.3 困难负样本、反事实、拒答：直接价值最大

- [困难负样本源码 L580–606](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/train_distill_soup.py#L580-L606) 只把已确认的负类作为 online hard negative 候选，取最高分 K=6；和显式困难负类取并集，正负对上采用 softplus(logit_neg − logit_pos + 0.65)。未确认的标签不是自动负例。
- [双视图源码 L162–217、315–351](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/preadapt.py#L162-L217) 将 A 的自然文本与 B 的代码影响对齐；InfoNCE 排除了重复 target ID 的伪负例，[训练损失](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/preadapt.py#L315-L351) 区分了对比模式与 latent 预测 + SIGReg 模式。
- [校准源码 L1018–1092](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/train_distill_soup.py#L1018-L1092) 的自动 breaking 标签与 review hint 门槛独立；OOF precision≥0.90 且 TP≥3 才允许自动，否则 1.01 禁用。实际外部汇总 TP=6 FP=1、有限样本的精度不是认证。这里可借鉴的是**区分建议与自动行动，以及不满足门槛就保留既有行为**。

**不可忽略的分割风险：** [build_counterfactuals.py L109–157](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/build_counterfactuals.py#L109-L157) 注释显示基于 Track B 已暴露的同胞错误设计部分训练样本；[路径镜像](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/model_lib.py#L137-L160) 也是面向已知 #10064 迁移。这不是证明原始测试样本泄露，但不能把 B、Post-Rust 或含其的 pooled AP 作为开发过程完全未见的外推。另有 10 PR 人工盲核仅 9 个组件正例，类别7/10；完美小样本不建立普适保证。

### 2.4 Reduced-range 与部署态校准的真正边界

[导出源码 L45–61](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/export_onnx.py#L45-L61)：低秩嵌入左矩阵采用每行 amax/127、FP16 scale、INT8 q_left；[L156–199](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/export_onnx.py#L156-L199) 对适用 MatMul/Gemm 做动态 QInt8 reduced-range，使用最终 ONNX session 重建 catalog 向量。

旧 x86 U8S8 的 VPMADDUBSW 将两项相乘先饱和到 int16，再累加；极端情况 2×255×127=64,770 超出 32,767，缩至正63则为32,130，负−64则为−32,640。**这是指令中特定中间累加机制的保护；并非 7bit 物理紧凑打包，亦非完整模型所有算子都运行7bit。** 4216 为第二代 Xeon Scalable（DL Boost/VNNI）；实际 CPU flag、ORT dispatch、系统/HW 配置仍需实测。SM89 GPU 的 INT8 MMA/DP4A 与 x86 指令不同，不能直接将该保护搬到 CUDA。参见 [ORT 官方量化文档](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html) 和 [Intel 4216 规格](https://www.intel.com/content/www/us/en/products/sku/193394/intel-xeon-silver-4216-processor-22m-cache-2-10-ghz/specifications.html)。

真正应转化为本地规范的，是**离线比较、蒸馏参考、导出产物、执行后的 logits 和校准全部使用明确且一致的模型精度契约**。详见 E03。

---

## 3. 本地现状与差距

### 3.1 当前 Qwen4 混合精度与质量

[LED] 采用 GSQ-RCO IQ3_S 路由专家、较高精度 attention/dense/head、FP8 PLE、FP8 KV 及优化版 DFlash2；主模型的服务目标是低等待、长上下文和 Pi/Codex xhigh agent 质量，不能拿 PR 标签 F1 对比。现有 GPU 24GB 预算不要求保留固定4 GiB，追求真实容量与稳定性。

v517 固定构建 F，204,800 上下文验收容量206,848；每格同文本生成512 token 两次平均：[原始收尾表](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/results/q4_final_20261225/README.md#L7-L30)。

| 长度 | 冷 prefill | plain ms/token | spec ms/token |
|---:|---:|---:|---:|
| 8,192 | 641ms | 4.32 | 2.31 |
| 32,768 | 2,470ms | 4.36 | 2.26 |
| 131,072 | 10,098ms | 4.66 | 2.43 |
| 204,800 | 16,106ms | 4.87 | 2.42 |

[DER] 200K spec 的 2.42ms/token ≈413 tok/s，仅该测量负载。Ettin 暖态单核103ms/226ms相当于约42.4/93.4个 token 的历史耗时量级，或约14/31次7.28ms的历史 verify/propose round。两种工作负载不同、不同 CPU、非同步测试；这些数字只能说明不适合将 17M 编码器放到每轮同步关键路径，不能成为预测实际开销的证据。

| 质量指标 [LED] | F | R0 | 差 |
|---|---:|---:|---:|
| 带思考 | 225/240 | 222/240 | +1.25pp，95%CI [−2.50,+5.00]，NO_SIGNAL 非等效证明 |
| 不带思考汇总 | 346/416 | 365/416 | −4.57pp，95%CI [−8.65,−0.72]，单侧 p=.0113 |
| F1 状态跟踪 | 150/192 | 155/192 | −5 次 |
| F2 近似名字多跳查表 | 79/96 | 94/96 | −15 次；−15.625pp |
| F3 | 85/96 | 84/96 | +1 次 |
| NEG | 32/32 | 32/32 | 0 |

F2 贡献15/19=78.9% 的总净退步。[DER] F2 的历史96次是48个独立题目/世界×2重复，不能当96个完全独立世界；重复采样的置信区间必须按世界簇计算。R0 是同 binary 的 NVFP4 experts / 原始 attention / FP8 KV / 无 draft；现有 F 还有其他 preset 与优化差异。因此告警成立不等于已确定 GSQ-RCO、QSA 或 draft 为唯一原因。

### 3.2 现有 F2 工具避免重复建设

[evalset.py F2 L366–431](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/evalset/evalset.py#L366-L431) 已经：

- 生成唯一 (subject, relation)→object 查表，链可由 oracle 执行；
- 提供 one_hop_short、wrong_relation_last_hop、near_duplicate、overshoot 四类有记录的陷阱；
- 对事实行打乱并保留 seed、depth、答案及 meta；
- 在部分前序链节点也构造近名干扰。

[F2c causal controls L697–745](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/evalset/evalset.py#L697-L745) 已有 chain（完整依赖链）、last（提供真实倒数第二实体，仅最后一步）、indep（给齐每个主体独立查找）。正好是识别组合 vs 读取困难的工具；不再写第二个相同 generator。

[evalset_run.py](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/evalset/evalset_run.py) 的 nothink 为 reasoning_effort=off、temperature=.7、top_p=.8、top_k=20、题 ID 派生 seed；与 greedy/direct、思考模式分别对待。

### 3.3 Inkling 原生循环与 C32 当前证据

Inkling native 结构为 6 prelude + 12 shared × R + 6 coda；R3=48 layer visits，R2=36（减少25%），R1=24。不同于将普通 Qwen4 层重复执行的 retrofit（历史 t3 per-token约1.9×且端到端耗时上升）。本方案针对 native controller，与 Qwen4 F2 质量定位独立。

[LED] 现有 C32 冻结主干、专家，只训练 145 个控制器相关张量：144 个门矩阵 + delta_query，共28,422,144参数（约0.108%总参数，F32原始有效字节108.42 MiB、BF16约54.21 MiB）。原生 Base R2 NLL=3.2050，R3=2.2001，三种子 C32 R2 平均2.2463，闭合 NLL gap 95.4%。但是任务通过率并未恢复95.4%。

| 64道单 token 场景 [LED] | Native R2 | 三个 C32 软教师 | 同深度硬教师 | Native R3 |
|---|---:|---:|---:|---:|
| JSON | 7/16 | 12/13/12 | 8/16 | 15/16 |
| 多跳 | 6/16 | 9/7/6 | 11/16 | 8/16 |
| 状态跟踪 | 4/16 | 5/6/5 | 4/16 | 6/16 |
| 算术 | 1/16 | 0/0/1 | 0/16 | 0/16 |
| 总计 | 18/64 | 26/26/24 | 23/64 | 29/64 |

- C32 Base→Mini 同家族增量转移为单种子 15→25/64（+15.62pp，历史报告CI [+3.12,+29.69]），不是跨架构迁移证明。
- 严格反事实两题均对的历史32世界，Base R2 4/32、C32种子9/9/6、R3 11/32；Mini R2 4/32、转移C32 9/32、Mini R3 11/32。Mini 5 repaired 0 broken，两侧 exact McNemar p=.0625，不是显著性结论。
- 单样本复核历史准确率增益 +4.69pp，CI [−7.81,+15.62]，不可宣布非劣；标准答案直接训练的历史参考 NLL1.991、Acc.484。
- 同一增量 R3 也能改善 NLL，说明不排除一般置信度修正，而不是纯补回遗漏之第三遍。
- LPW07 是独立的较强证据：A4 R3 教师→R1 Q/O LoRA，同题/同钟/3种子与R1自身教师相比，768题封存评估 R3结果提高 +4.86pp [2.44,8.42]；代码驱动、数学持平。证明同深度表现可提升，并没有证明 R1 代替 R3。

[报告 §8.3–8.5](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/RTX4090-Inference-Technical-Report-20261225/README.md#L371-L432)。

### 3.4 现有 CPU 准备包是落地基座，不重写

[C32 Zero-4090 suite](https://github.com/lkyprogramer/CodexGame/tree/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225) 已包含：

| 现有模块 | 已知验证 | 本方案使用方式 |
|---|---|---|
| exp/c32-delta loader（基于535540a，历史分支） | 145 key load-time additive FP32，5/5专项、149/149 crate tests，预计运行时无额外VRAM/kernel；未由本轮GPU重验 | E03/E06 同一 loader；先确认分支可访问、rebase/合并状态，零delta bitwise |
| svd_tools | 7/7 CPU tests；12个确定性 F32 全形状变体 | E06 原样复用，秩曲线/置换/谱匹配 |
| mt_probe_v1 | 17/17 tests，144/144 gold，0/144 cross-swap | E04 原冻结开发/试点，不变更 hash |
| draftport_and_patches | 14/14 CPU tests | E03 dual softcap，E05 等钟 C22/温度/tail KL |

现有 draftport tap 路径曾有历史文档间层号口径差异；本方案仅在候选已过质量门后测 DFlash2，必须先做实际 donor config、序列顺序、最终 norm sentinel、governed shape 和真实 golden 特征核对。不能拿相同 9216 维度 shape 充当语义相同证明。

---

## 4. 共用实验合同（E00，CPU-first）

### 4.1 隔离与清单

后续执行需要用户明确批准再创建隔离 worktree。建议新研究目录 `projects/research/ettin_quality_exploration_20261225/`（**建议路径，当前未创建在用户仓库**），不直接修改既有 `ledger/` 和冻结的 C32 包；用只读引用衔接；如需代码，单独小 PR 并审阅。所有脚本默认只读输入并写新目录；不读取生产请求日志、凭据、不联网发送用户提示词，不运行第三方未审计权重/脚本。

每个 run 输出一份 `manifest.json`：

| 字段 | 合同 |
|---|---|
| run_id / UTC / experiment_id / source_commits | 不复用旧目录；记录真实构建、二进制/脚本 SHA-256 |
| arm / model_hashes / config_fingerprint | 模型权重、专家GGUF、overlay、draft、tokenizer、C32 delta等；拒绝漏键或不明 donor |
| gpu / driver / runtime / cpu / context / tmax / flags | 保存 guard 收据、显存峰值、policy 与 sampling 参数、模板版本；不保存 secrets |
| input_dataset_sha256 / id_list_sha256 / split_seed / world_id / repeat | 同一组模型按 case 对齐；相同世界重复不得当独立 |
| tokenizer / realized_prompt_len / prompt order / stop / softcap / dtype | 语义与数值合同必须实际匹配；不同精度有意比较时单列 |
| command_recipe / seed_map / failure_policy / output_schema_version | 可重跑；预登记统计规则与停止规则；原始结果和派生报表分开 |

建议文件布局：

```text
ettin_quality_exploration_20261225/
  README.md                # 任务和批准边界
  manifests/               # 实际配方、输入、输出 checksum
  f2/                      # 新的 CPU 分析器、测试、附加数据合同
    analyze_traps.py       # 只读冻结题目+既有结果，拟新增
    make_f2_pairs.py        # 新世界，拟新增，不复制原 F2c
    test_ettin_f2.py       # 合同与判分测试，拟新增
  c32/                     # 仅增量诊断；引用现有 prep 路径
    analyze_state_pairs.py # 拟新增，不动既有 mt_probe_v1
    test_state_pairs.py   # 拟新增，仅 CPU 固定 fixture
  results/<run_id>/        # 结果仅追加、独立哈希
  reports/                 # 配对统计、go/no_go、交接/回滚
```

### 4.2 Fail-closed 数据检查

- 对每一 arm，输入 ID 集合严格等于冻结 manifest、(id,rep) 唯一，world、depth、seed 不可错配。缺失、重复、未知及 HTTP error 明确判无效或失败，不可被字典覆盖后悄悄计入完整成功。
- 对重复样本分别保留记录，按世界簇重采样；样本错误、超时、格式失败、截断均进入总任务分母，不得排除困难样本。
- 对所有新世界，gold 可由确定性 oracle 解出；目标交换使正确答案按预期变，保持不变的变换须仍返回原答案。ID 与内容哈希互不冲突；同逻辑模板/关系图/名称家族跨分割的泄漏检查单独记载。
- 独立 verifier 验证各 arm 实际运行 config，而非只看启动参数；发现 drift 或设备指纹变化 STOP。
- 保存原始回执、统计版本、随机种子、失败记录和输出 digest。禁止保存真实用户私密完整提示词，使用公开、合成或明确授权任务。

**E00 门：** 100% fixture 通过，其中缺失 ID、重复 ID、错误 arm config、异常结束、oracle 两解、重复世界、同名 token 化冲突被正确拒绝。参考 output contract、测试收据及 diff 由第二人审阅，才能进入 E01。此门只保证资料完整，不建立模型正确性。

## 5. E01 — Qwen4 F2 六臂归因与困难负样本错向图谱（P0）

### 5.1 不改原主实验

原脚本 [quality_attr.sh](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/final/quality_attr.sh#L1-L54) 已预登记。测试同一个部署二进制、192 道未使用过的 F2（深度3/5/8，种子16–79，各64道），nothink 1 repeat、4 clients；五个候选分别相对R0做配对单侧 exact sign test，p<.01。这个主合同保持不变。

| Arm | 专家 | attention | 其他 | Draft |
|---|---|---|---|---|
| R0 | NVFP4 原始 | 原始 | 原基线 | 无 |
| E | GSQ-RCO IQ3_S | 原始 | R0 | 无 |
| O | NVFP4 | SWIFT overlay | R0 | 无 |
| EO | GSQ-RCO | SWIFT overlay | R0 | 无 |
| Ad | 部署版本实际值 | 部署版本实际值 | 完整部署 preset（不带 draft） | 无 |
| A | 部署版本实际值 | 部署版本实际值 | 同 A/Ad 其余配置 | 有 |

不得把 E 或 O 的单侧结果单独宣布为唯一原因。例如 E、O 单独无显著差异而 EO 显著，不意味着必然存在交互；反之，一个显著、另一个不显著也不是两者有显著差异。必须做直接配对增量和交互分析。

**在执行者实际开窗前核对以下有效性问题：**

- 原脚本 R0/E/O/EO 固定 ctx40960/tmax4096，A/Ad 从生产 run.sh 派生，可能 context/preset 不同；要记录实际各项参数。题目短，不自动意味着上下文配置差异无影响；无法证明等值时把 Ad−EO 称为“其余配置残差”，不能当单独一个 kernel 的效应。
- A/Ad 从 run.sh 替换 draft，需核对真实 engine capability 是否关闭而非只匹配字符串，且其他环境变量、采样与服务配置等值。
- 原 verdict 读入 JSONL 后以 ID 构建字典，重复覆盖、缺失与错误状态需要前置独立验证。脚本运行结束、打印 ATTR_DONE 并不证明每臂均通过。原主程序不修改；附加脚本拒绝输出有缺陷的 verdict。
- guard 必须保护用户决定的生产停止状态、驱动与显存安全预算。只有经明确批准的研究窗口才可以启动隔离研究服务；结束后核对生产依旧停止。

### 5.2 CPU 附加错误分类

输入建议为已获授权的合成测试 `items.jsonl` 与每臂 `ev_<arm>.jsonl`，按现有 schema 核对 id/grade/status/finish/completion_tokens/output 字段。先读取实际记录 schema，不猜字段名；只需保留合成题最终答案与分类元数据，不读取生产日志。

建议接口（拟实现）：

```text
validate_run(items, arms, expected_arms) -> ValidatedRun
classify_response(item, response_record) -> ErrorRecord
paired_contrasts(validated_run) -> ContrastReport
aggregate_by_world(errors, contrasts, bootstrap_seed=4090) -> DiagnosticReport
```

主错误类别：

| 类别 | 判断与例子 |
|---|---|
| PASS | 按现有 oracle 完全通过；无需第二套更宽松判分 |
| NEAR_DUPLICATE | 精确匹配 meta.traps.near_duplicate |
| WRONG_RELATION_LAST | 精确匹配错关系的明确 oracle 对象 |
| ONE_HOP_SHORT | 少一步的真实中间结果 |
| OVERSHOOT | 多走一步的真值 |
| MULTIPLE_TRAPS | 同一字符串符合多个陷阱，记录集合；不强行声称唯一机制 |
| OTHER_WRONG_ENTITY | 能解析为本世界其他实体，但不属于明确陷阱 |
| OTHER_WRONG_VALUE | 非本世界实体或错误形式、且按 oracle 判失败 |
| INVALID_FORMAT / TRUNCATED / TIMEOUT / HTTP_ERROR | 格式/运行异常与内容错误分开；均不得从主分母美化剔除 |

对于非唯一名称、规范化 Unicode、额外解释、标签截断，判分继续用原 oracle。附加分析器只能细化原结果，不改 pass/fail。仅当最终结构可提取时归因到确定陷阱；否则 unknown 或运行异常。**模型输出恰好等于干扰项不等于内部 attention 选中过该项**，它只是下一步定位的行为线索。禁止用猜测的思维链作为因果观察。

每个 arm、depth、trap 生成：

- PASS / TOTAL、失败率、陷阱计数与比例（同时以所有题/失败题为分母，明确口径）；
- 按同 id 的 R0→候选状态转移：pass→wrong、wrong→pass、wrong→different_wrong；
- 近名和关系错误的每世界配对分布、实际 prompt/生成 token 数、timeout、延迟；
- 每一条出错 ID 到原 synthetic scenario meta 的可追溯映射。

### 5.3 统计量、归因与升级规则

设 y_i^arm∈{0,1} 为第 i 道题是否成功，以同一道题为配对。主要结果仍用原预登记 R0 对五候选检验。本方案附加对比：

```text
expert_effect_without_overlay = mean(y_E - y_R0)
overlay_effect_without_expert = mean(y_O - y_R0)
expert_effect_with_overlay    = mean(y_EO - y_O)
overlay_effect_with_expert    = mean(y_EO - y_E)
interaction                  = mean(y_EO - y_E - y_O + y_R0)
preset_residual              = mean(y_Ad - y_EO)
draft_increment              = mean(y_A  - y_Ad)
```

- 二臂直接比较用配对差、discordant counts、exact McNemar；交互同时固定四臂同世界，计算上述差中差并用世界簇 bootstrap，不能对 p 值相减。
- 192 新题来自各深度种子重复使用方式，需先确认不同深度同 seed 是否共享命名/图或其他世界机制。保守地将同 seed 的三个 depth 作为一簇；并行计算按题配对的原报告和按 seed 聚类的敏感性结果。若源码验证确实为独立世界再另列按世界聚类，不能选择更好看的 CI。
- 次级探索对比、陷阱类别测试与原主检验分开报告；多项确认检验预先采用 Holm 校正或明确只作描述，不事后改变阈值。
- [PLAN] 对优先调查触发门建议：某类明确陷阱贡献了至少30%的新增 R0-pass→arm-fail，且对应类别跨至少2个 depth 同向或配对 CI 下界>0。30%是资源调度建议，不是统计显著性定义；未达则输出其他错误分布，不启动针对它的训练。
- 如果 A−Ad 有信号，先拆 draft 分布与采样一致性、HTTP 账户，优先找实现错误；若 E/O 有信号，优先精度/overlay 的最小修复；如果只见交互/残差，则进一步拆最小必要 config 差异。任何单臂不必然有部署恢复。
- 如果192题没有重现旧 F2 告警、独立配对 CI 宽，则保留 v517 历史结果和新的无信号结果，不能用不显著直接宣布已修复；只在现有计划要求的独立 confirm 才追测。

### 5.4 工程任务与验收门

建议CPU实现任务：

- [ ] T01 先写 test_missing_arm、test_duplicate_id、test_wrong_rep、test_bad_status、test_nonunique_trap、test_oracle_grade_parity、test_world_cluster_not_rows、test_known_factorial_interaction，再实现验证器/统计器。合成 fixture 必须有已知交互（例如某世界 R0/E/O=1，EO=0，交互 −1）和缺失样本报错。
- [ ] T02 读取192题与实际六臂结果（若尚未运行，等待批准；不伪造结果），输出 `f2_arm_summary.json`、`trap_transitions.tsv`、`paired_contrasts.json`、`run_receipt.json`。
- [ ] T03 用两套独立 CPU 计算核对主 arm pass counts、discordant counts；冻结定论与下一步建议。

**门：** 既有主 verdict 原样记录；新报告包含 6 个完整、可配对的有效 arm，所有未知/错误显式可追溯；任何 arm 未完成不得宣布某部分已归因。若原计划尚未运行，此阶段只交付 CPU 工具设计，不进行新 GPU 作业。

---

## 6. E02 — 新增反事实辨别及等价变换（P0 条件）

### 6.1 为什么现有 F2c 还不够

F2c 适合比较 chain vs last vs indep，回答“给了正确前序状态后是否能读出下一跳”。它没有穷尽“同样两个几乎相同的名字，一次原答案必须对、另一次干扰项必须变成正确答案”的对称性，以及无关扰动不应改变答案。Ettin 的困难负样本和 incidental-vs-target 结构启发此独立评价。新增的是**目标角色对换 + 无关变换不变性**，而不是重复 chain/last。

### 6.2 生成与 oracle

每个独立 world W 包含两个同类型的近名根 X/X'，两条合法 d-hop 链（d=3/5/8）、相同或匹配的关系类型序列、唯一 (subject,relation) 键，并使最终正确实体 Y/Y' 不同且相近。所有世界中的事实、干扰及呈现行序固定；通过构造/拒绝抽样保证两个查询都能合法执行。不要只把原 F2 根换成一个没有完整路径的干扰节点。保持故事模板、表格行数和问题格式相同，目标变化仅在查询目标（或指定一个最小关键边）。

生成四种 variant：

| Variant | 构造方式 | 必要 gold |
|---|---|---|
| T0 (target A) | 从 X 开始，关系列表 r1..rd | Y |
| T1 (target B) | 同表同顺序从 X' 开始，关系列表不变 | Y'，且 Y'≠Y |
| I0 (invariance A) | 保持 T0 的真实链与关系，改动无关且不再参与查询的干扰名称；另一个可独立测试的变体为无关行重排 | Y 不变 |
| I1 (invariance B) | 对 T1 进行对应独立无关变换 | Y' 不变 |

可另做 K0/K1 单边因果改写（改真正关键边与改 sham 边），不与四变体主检验混用；保持表行数与相同类型，确保不存在重复键、隐式新路径或答案歧义。

控制要求：

- 通过实际目标 tokenizer 验证 X/X' 和 Y/Y' 的 token 数分布、BPE 分割边界及总 prompt 长度。优先精确匹配，若不可能提前登记长度差范围以及另列敏感性分析。不能仅以字符长度假装 token 长度一致。
- 真实路径位置、干扰路径位置、答案词频和近名编辑位置按世界种子均衡；行序固定的目标交换作为主实验，行位置/编辑距离/语言/稀有词作为事先分层的次级变量。
- 现有 F2c last/indep 在相同表上单独运行，避免合成数据不必要地偏向一种推理。短、长上下文可单列；如果长上下文确实跨 QSA 选择阈值才考虑 index 诊断。
- 设计时先固定独立世界随机机制。dev 24世界（8/深度）可检查格式、token 配对、gold 与分析器，只用于工程调试。配对试点另48世界（16/深度），4提示/世界=192提示/arm。**这个新的 F2 数据集不是现有 C32 48/96提示集，两者完全独立。** 只在 E01 发现问题后开窗，不自动运行。
- 后续确认使用不少于384个新世界作为初始规划（按功效盲估计调整，不是保证足够）；名称模板、词素字典、关系拓扑/图形模板与 dev、既有 F2 及训练数据隔离；先封存 hash。既有 seeds16–79不复用，也不占既有预留种子命名空间；新工具使用 UUID 或独立前缀 + 预登记随机种子。
- 所有结果用 world_id 绑定，四个提示即一簇，统计时不把四变体当独立样本。同一采样设定可用 common seed 降方差；若不同词导致采样流不等值，明确为耦合噪声而非逐 token 预期相同。

### 6.3 主要指标与决策

以 a0,a1 为 T0/T1 正确性，i0,i1 为 I0/I1 正确性，主要指标：
- **TargetSwapBoth** = mean(a0 ∧ a1)，要求两道都正确。
- **InvariantBoth** = mean(a0 ∧ i0 ∧ a1 ∧ i1)，保守地要求变换前后都对；不能仅靠输出相等而漏掉始终答错。
- **wrong_direction**：输出另一条路径 gold 的次数；另报告模型对正确目标/干扰目标的选择对称性。
- **chain、last、indep** 分开；若 last/indep 也显著下滑，先查实体识别/关系读出；若局部正常、chain下滑，组合/跨步骤状态传播假说更强；都不是因果证明。
- 在能获得合法 logits 的离线同前缀评估中，报告正确与混淆多 token 候选的 log-prob 差；按精确答案及统一 EOS 合同求和，长度匹配后比较，另列 length-normalized 敏感性。不能把前缀的一个 token 概率当全名正确性。

［建议门，待执行者登记］
1. CPU oracle 100% gold、交叉交换0% gold、无关变换100%保持 gold；每种 variant 的解析错误、重复键、模板泄漏、token不匹配等 fixture 均有单测。
2. 试点对 E01 最强嫌疑 arm 与 R0/最强已知参考作配对。若 TargetSwapBoth 下滑至少5pp且方向在多个深度一致，优先进入确认；48世界只是方向性 pilot，CI包含0不宣布因果。若每世界不应变项退步明显，进一步定位抗干扰稳定性。
3. 确认主要 Endpoint 为世界级 TargetSwapBoth；修复候选对故障配置至少+5pp且95%CI下界>0，对原强参考 NI−3pp（单侧95%下界>−.03），InvariantBoth和非目标题不出现预登记退步。
4. 样本量根据盲化 discordance 规划。近似配对 NI power：若真正差0，discordance d=.05、margin=.03、一侧α=.025、power=.8，独立世界约 (1.96+.84)^2×.05/.03²≈436；d=.10≈872。384只是 pilot 后的起始配置，不能宣称 NI 已经有足够 power；分域、多种子、同模板聚类会进一步增加有效需要。确认集耗尽仍不够，不使用同数据反复挑参数。
5. 若没确认近名/组合缺陷，不进入 E05 的 hard-negative training；已有 F2 主质量门继续。

### 6.4 何时值得动 GPU attention/量化

仅当 E01/E02 明确复现、并且存在可测的定位，依序做最小修复：

- E/EO 的专家权重效应：在独立数据上定位权重版本及敏感层范围，先做同 bytes/同 KV/同注意力的对照。只有证实少数层或矩阵负责才测试最小恢复精度 budget；不因 near-duplicate 现象直接换整套 GSQ-RCO。
- O/EO 的注意力效应：优先对相同 token prefix、同 quantization 的依据位置/注意力输出，不同 QSA 实际路径分开。短上下文如果所有可见 block 都能保留，则不能把错误直接归咎于 top-k 淘汰。只有真实选择发生、能构建 oracle gold block 的长上下文，才做 gold block 与同预算 sham 的独立诊断。通过后先定位再减少算子改造。
- A/Ad 的草稿效应：按固定输入 p/q、accept/commit、bonus/correction 及随机数合同检查。理论上 exact spec 保留目标输出分布；不同采样 RNG 轨迹不保证逐 token 相同。若发现实现不一致，修复正确性，不通过调温或缩短 reasoning 来隐藏。
- 任何修复都先最小代码＋独立 feature flag（按用户批准），CPU fixture 后真实 SM89 parity，再走原质量/性能门。既有 Qwen4 生产保持原状。

---

## 7. E03 — 部署态量化、教师与 Oracle 一致性（P0）

### 7.1 直接借鉴点

Ettin 最终导出 INT8 ONNX 后重新编码 catalog（见 §2.4），避免使用 FP32 训练态向量与 INT8 运行态评分混用。这对于 C32/D5 比引入 ONNX 更直接。

D5 实验在 A100 做 activation INT8 QDQ 并非实际 SM89 INT8 kernel。历史 40 短序列中第一遍量化误差占比较高，H128+保护第一遍降低 KL；但要复核 logits softcap=30 是否应用于 reference 和 quantized 路径，训练浮点前向并非完整部署量化权重路径。现有 A1 直接对预填激活 INT8 的 KL ratio 2.04–2.81 曾超过 2 门槛。不能因为 Ettin 的 INT8 结果而重新开放全面 INT8。

| [LED] D5 A100 模拟 | 全部 INT8 QDQ KL | H128+保护第一遍 KL |
|---|---:|---:|
| Mini R3 | .03749 | .00981 |
| Base R3 | .03289 | .00808 |
| Mini-C32 R2 | .06085 | .00575 |

这些数值为历史离线读数，不能直接作为用户4090部署质量通过。另有 Base R3 仅保护第一遍 .01231、仅保护最后遍 .03334；支持先保护第一遍的研究优先级，不证明新的量化核性能。

### 7.2 一致性四层验证

L0 数学 fixture（CPU，无模型权重）：
- 生成 finite logits，包括对称、高幅度、长尾、近 ties。softcap 定义 s(x)=30*tanh(x/30)，应用同一次。
- 同一 logits vs 自身的 KL≈0，NLL delta=0，flip=0；softcap 和 raw 两列独立。正确的 argmax 单调 softcap 在有限且无 ties时不变，但概率、KL、NLL 和采样必然可能变化。
- 故意只在一侧 softcap，必须由合同验证器拒绝；重复 softcap、缺失 final norm、NaN/Inf、全 mask、EOS/multiple token 候选与 dtype 转换须被覆盖。
- 为 top64+tail 的 mass 检查建立 CPU 概率 fixture：top support teacher q 的未归一化质量 M，补集合1−M；student full-vocab mass 同一集合，64+tail 合计1。近1/0质量使用稳定 logsumexp/log1mexp 与明确端点处理。

L1 采用现成 `c32_prep_20261225/draftport_and_patches/d5_softcap_kl.py` 和 `c32_loss_and_clock_objectives.py`，使用该包14/14测试做基础，不另写同功能。双路径各自报告 reference logits、quant logits、KL(p_ref||p_quant)、argmax flip、NLL delta；教师/学生 token id 与 vocab、final norm、softcap、attention mask、pad/stop 元数据相符。真实训练数据或权重只能读已授权副本。源：[现有实现说明](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/draftport_and_patches/README.md)。

L2 相同权重实际前向（GPU 条件）：同一个模型实例、相同 KV/shortconv 初态、同一前缀位置、同一 pass 数、同 quant/dtype，比较 research runner 与 actual engine 预填/单步 logits。计算路径不同可能存在舍入，先核对同 backend reference bitwise；跨 backend 容差须在看试点结果前根据历史误差预算登记，不用宽松阈值掩盖后续质量失败。必须从最终 LM head 输入输出、softcap 位置、prefill→decode 第一 token、multi-token suffix、长短/tie 测出一致性。任何 oracle 只提供 `use_cache=False` 结果，则明确“离线教师强制”，不能推出 cached free-run 质量。

L3 实际 SM89 量化候选（仅在通过前3层后，E07批准窗）：区分原生 NVFP4/MXFP8/混合权重、BF16 运算、INT8 QDQ 模拟、物理 INT8 kernel。若未来真正实现 H128/INT8，必须测转码、反量化、旋转、数据搬运、kernel launch、额外缓存的总成本与 native quality。A100 QDQ 的 KL 改善不是 SM89 runtime 加速。

### 7.3 训练损失的关键混淆

历史 C32 truncated-teacher 实现（先将 top-64 教师概率归一化、student 仍用 full-vocab denominator）对应：

```text
L = -Σ_{i∈K} p_i log q_i + const
  = KL(p || q(.|K)) - log Q_K
Q_K = Σ_{i∈K} q_i
```

其中 p 是归一化后的教师 top64，q 是学生完整分布。右边第二项压低 K 之外质量，哪怕教师与学生同深度也可能带来 sharpening。它不能单独证明 R3 独特跨循环计算被蒸馏。等钟 C22 soft 与 C32 soft、真实 tail mass、temperature-matched R2 教师的代码已经存在，应先做，详见 E05。

### 7.4 验收与产物

- [ ] E03-CPU：现有单元测试全过；补充部署路径合同测试 fixture，不更改原测试预期；生成 `oracle_contract.json`。
- [ ] E03-L1/L2：收集 raw/capped 两套结果并记录历史/新口径差；每次相同权重/上下文多步 golden 对齐。任何一侧无法暴露真实 logits，结果标为未验证，禁止宣称 parity。
- [ ] E03-L3：仅供后续 VH00–VH05 / D5 实验接续；无单独 CPU 7-bit 后端立项。
- **门：** exact self KL<=1e−12（float64 fixture），finite 模式不产生未解释 mask 差异，正确性状态/shape/softcap/hash 完整；后续跨 backend 阈值预登记。目标性能不得以改变评分路径、删除 tail、缩短上下文为代价。若 native mismatch 未解决，所有依赖该 oracle 的训练收益暂停解释。

---

## 8. E04 — Inkling 跨 Pass 潜状态辨别（P1，零训练优先）

### 8.1 研究问题

Ettin 的 A/B 是文本与代码影响的同源视图；Inkling 的 A/B 是同一 prefix 下、不同原生循环深度/不同世界干预下可读取的内部状态，二者数学形态不同。可借鉴的是如何组织成对样本和避免伪负，不是强行把整个 ModernBERT JEPA 模块搬进引擎。

我们区分三个假设：

- H_refinement：模型已有同一答案倾向，循环和 C32 主要使 logits 更尖锐或输出格式更稳定。
- H_binding：控制器帮助辨别近名、结构化目标、关系/角色绑定，尤其在反事实目标改变时。
- H_composition：R2经控制器恢复了 R3 中对后续步骤实际有用的状态，干预某个中间状态会按 oracle 轨迹改变后续答案。

H_binding / H_composition 可同时存在，但“线性探针能读出”不等于“模型依赖它”，“最终 logits 更接近”不等于真正恢复中间计算。因此需要行为+表示+因果三层。

### 8.2 首先执行已冻结测试，不重新定义基准

[mt_probe_v1 package](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/eval_suite/README.md)：

- dev：24世界×2=48提示，各域8世界，seed20261225；hash 46bb3bd8ff3175ef4bb47e2446e9797a1e92fde89385280a1e36a702f96d1989。
- pilot：48世界×2=96提示，各域16世界，seed20261226；hash e9147f7690d61593b932911e9e9622a7579349863a588cbd636f94d3dc2ec577。
- 三域 JSON transform（字段和条件变化）、graph path（唯一图路径、早期边改变终点）、code patch（改变任务规格使正确实现不同）。
- 已有 oracle 144/144 reference、0/144 cross-swap，17/17 CPU tests；既有 dev/pilot 模板明确隔离。
- 固定使用提供的 scorer；生成代码如需运行测试，执行者使用真正隔离、无网络/Secrets 的限制环境，限时限资源，仅处理合成题。已有 AST 白名单是辅助，不是完备安全沙箱；不因其存在而运行不受信任代码。
- 不编辑数据、题目/答案、hash、主 hypothesis 门。任何补充数据另起独立 manifest，不把冻结 pilot 选参或训练。

最小 no-training arms：

A0 Native R2；A1 R2+s4090 C32；A2 Native R3；A3 Native R2+最强既有同深度对照（C22 hard，条件 E05 的等钟 C22 soft 可用后补）；A4 R3+C32（区分一般性提升 vs 只补缺轮）。以同 donor family、量化、tokenizer、prompt、stop、sampling 和真实 free-run 为前提；Base/Mini 分别报告，不把合并平均掩盖 transfer 失败。

输出除宏任务正确率外包含 world_both_correct、两类错误转移、早期字段 vs 晚期字段、graph_prefix_valid_hops、轨迹、终点及截断/超时。保留任务失败和全部生效条件。

### 8.3 状态探针附加实验设计（独立 dev-only）

输入必须是合成图/查表世界，能由 oracle 知道当前节点/下一节点。已有 mt_probe 里的图路径可作为格式证据，不改变 frozen pilot；若新增 tokenizer 对齐的单 token 读出题，单独构建训练/dev/确认三套新世界。

第一阶段：teacher-forced 同 prefix 的状态读出。选择 final query token（或预登记同一逻辑位置）、同一 physical shared layer、pass1/pass2/pass3 的 pre/post message mix 和 gate 控制器读出点。准确记录已访问物理层与 pass_index，而不只按绝对执行 layer number 配对。对于 R2 与 R3，取同一物理深度、同 token prefix 对齐；如果参照 R3 的后续状态或 coda final representation，则明确这是目标对齐映射而非同层直接相减。

探针分类任务读取“i 步 oracle 中间节点”（候选集合每世界固定），传统线性或线性匹配 scorer 作为研究 probe；对比较同时固定 probe 参数容量、训练步数、prompt 模板与样本数。同一世界换名字时不能把固定名称 embedding 当答案捷径；可使用相对位置或候选状态的归一化 descriptor，并设计无图、label shuffle、随机同范数投影、输入 token 读出这几组负对照。探针按训练世界解码器拟合，dev calibrate，确认新世界；不可在确认集拟合。

第二阶段：状态依赖检查，采用两种确认：
- **应改变：** orig/cf 的 oracle 中间节点不同，状态表示应容许区分，正确最终答案应随真实状态变化。
- **应保持：** 改变非路径近名干扰或无关结构时，相同中间运算不应被错误区分。
- 使用候选状态的 held-out ranking margin、中间节点 probe top1、cos/margin 与最终 both_correct 的关系。原生 R3 先证明相应 probe 可读；R3 自身不解决的世界不能用作“C32 必然修复”的必选案例，但仍计入全任务成功指标（另报 teacher-correct strata）。

第三阶段：因果干预作为**研究模式**，仅在输出行为和表示读出都有证据后执行。选同一个图 W 中已经 oracle 确认有两条同长度合法路径的配对世界，在同一 pass 边界/同物理层/同 token 位置，于 CPU/HF或离线研究 backend 中将真实 message-bank/中间状态从 donor 反事实替换到 recipient，而非直接把答案 embedding 写入 logits。严格对齐 gate/query/实际缓存的时间顺序及 tensor layout；选择只影响预登记控制点的最小范围。对照：
1. self→self patch（原样，应该 bitwise/误差预算内一致）；
2. same-world matched correct donor→recipient，预期后续路径反事实改变；
3. same-norm unrelated donor 或同状态异名 donor，随机/无关 intervention；
4. wrong pass/wrong layer/错误 port 对照，及等参数、等能量非控制器对照；
5. 若 state bank 与 KV/shortconv 构成依赖，使用新鲜重算 reference，不能将跨 session raw pointer 或旧 KV 挪用。若无法构建清晰同语义干预，H_composition 仍 HOLD。

**因果成功定义：** 不只是 final token 恰好改变，而是预登记的后续中间状态和最终 oracle 轨迹共同朝目标方向变化，且与 sham/random 成对相比有差异。不要从概率分布、余弦、single sample 推断“每个 loop 就是一个推理步骤”。

### 8.4 JEPA/InfoNCE 在这里怎样取舍

Ettin 原预适配中的目标向量来自共享编码器、stop-grad + SIGReg；显式对比模式又用 duplicate-target mask。我们推荐初始只是读出诊断：
- 固定 native R3 为 teacher，先读 C32 R2 和 native R2 的 state alignment；
- 同一 oracle 状态不同文字实现属于 positive 或 ignore，绝非自动负例；
- 真实不同中间状态、同难度且可 oracle 证明不同才是 hard negatives；
- 观察状态可区分性与最终答题是否一起改善。

若只有 cosine 或 effective rank 改善而 oracle 正确率没有进展，训练新增 JEPA/InfoNCE 的理由不足。**禁止把另建 17M 垂直编码器当成本项目 P1**。

### 8.5 评估与进入下一阶段门

沿原 mt_probe README 的预声明：按 domain 分层的 world bootstrap（B=10,000，seed4090），world_both_correct exact McNemar。原 H1 superiority 为 delta≥+.03 且CI下界>0，H3 相对 R3 NI 为下界>−.03。48 pilot worlds 只是筛选，不保证统计功效，后续确认数量按配对 discordance 决定。

增量行为:
- F2-style target swap、无关变换、状态 probe 的确认集与已冻结 mt_probe 不同。
- 只有至少一个真实多步域（图或 code）出现 C32>native R2 且两边均对率正向、并非仅在 JSON 格式或 NLL 上，才提议 E05 强化。
- 如果 R2+C32 与 R3 的状态差距被观测但 task 成绩无改善，应先尝试等钟教师/数据对照，而不是立刻添加 latent loss。
- 如果只有正确率提高而 probe/干预无因果信号，论文中可声称任务收益；不能声称证明 Stepwise Composition。

产物：`native_r2_vs_c32_vs_r3_report.json`、`state_alignment_by_pass_layer.json`、`intervention_receipt.json`（若有）、world-level 表及错误样例；各研究 dump 的 schema 与 hash 固定。首次不在 SM89 添加常态 hook；需要时独立研究模式且不会自动启用生产或提升延迟。

---

## 9. E05 — 小样本控制器蒸馏与困难负例目标消融（P1 条件储备）

### 9.1 前置科学控制，先解决已有混淆

Ettin 作者称领域教师组合比直接大教师更好，但公开图同时改变 KD 与 Soup。对 Inkling，本项目最接近且证据最强的是原生 R3 专注本任务、同底座 R2 student、冻结 trunk 与 28.42M native controller。不要用 Qwen4 或更大闭源模型生成另一套不同分布替代原生 R3 教师作主要对照。

预登记等训练时钟主控制（依据现有 c32_loss_and_clock_objectives.py，运行顺序不要求一次跑齐所有候选）：

| Arm | 教师 | 目标 | 作用 |
|---|---|---|---|
| N0 | 无 | Native R2 | 冻结基线 |
| T0 | Oracle gold | CE | 真值训练参考 |
| T1 | Native R2 | Hard argmax / CE | C22 hard 同深度 |
| T2 | Native R3 | Hard argmax / CE | C32 hard 跨深度 |
| T3 | Native R2 | Top64 renorm soft | C22-soft，关键未实证控制 |
| T4 | Native R3 | Top64 renorm soft | 历史 C32-soft 的同钟复验 |
| T5 | Native R2 | Temp matched top64 | 匹配训练集教师条件熵，拆 sharpening |
| T6 | Native R2 | top64+tail full mass | 对照 tail 质量 |
| T7 | Native R3 | top64+tail full mass | 同目标跨深度 |

所有主比较保持：同底座/同初始控制器、训练/开发分割一致、同题/同 batch 顺序/同 seeds、同 optimizer/LR/warmup、相同 max_steps（既有准备400）、相同固定步 checkpoint 选择机制；同时记录训练 token 预算与 FLOPs/GPU秒。相同步数不必然相同教师生成成本，教师离线 precompute 时间另计。不能对每一 arm 挑不同 dev 最优 checkpoint 再当唯一对比；同时可另列 dev-selected exploratory 系列，但固定步为确认主结果。

训练只使用训练世界；校准选参用 dev，不能拿96个冻结 pilot 调 temperature、lambda 或选秩。教师完整分布可能过大，top64+tail 的 complement probability 与 token id 冻结；温度匹配仅 train-fitted，不能用测试答案。若只有历史 renorm top64 没有原始 teacher full-mass，先产生合规新 teacher artifacts 或把 tail arm 留待后续；禁止将缺失 tail 设零假造同目标比较。

H1 特别问 T4−T3 和 T7−T6；同深度温度匹配对照 H1 不能跳过。仅 T4−T0 并不能证明是 teacher depth，可能来自 teacher error 与 soft regularization 的变化。T2−T1 对应 hard teacher深度；soft与hard差异、teacher与gold差异单列。按世界和随机种子并行报告，禁止把不同 seed 的结果当多倍独立题量。

### 9.2 只有错误证据支持才添加新目标

若 E04 显示 R2+C32 仍混淆 oracle 中间节点/近名变量，但 native R3 能区别，且现有等钟比较支持深遍教师贡献，则把以下最少模块作为一个增量训练实验：

**方案 A：答案候选困难负样本（推荐起步）**

针对同一 x 的唯一 gold answer y+ 和 oracle 明确错误候选 y−。对字符串答案使用完整 teacher-forced answer sequence logp（含统一 stop/EOS 合同），匹配长度时保证公平；对多 token/代码使用专门可机械判定的小候选或保留为 task-level loss，不将所有未见输出当错误。对每个训练世界，先取 k≤6最高分的已确认错误候选（k=6从 Ettin 借鉴，实际在 dev 预登记比 k=2/6，避免扩大搜索）。
```text
score(x,y) = Σ log p_theta(y_t | x,y_<t)
L_rank(x) = mean_{confirmed n} softplus(m + score(x,y_n) - score(x,y+))
L_total = L_base + lambda_rank * L_rank
```
m 初始可选0.65作为作者先验，而不是移植为正式常数；可预先限制 m∈{0.3,0.65}、lambda∈{0.05,0.1}，先在新的 dev 小规模选唯一配方再封存。只有匹配 token 长度且候选全部 oracle 认证时才直接使用总 logp 差；否则须预先规定 length normalization 并报告两口径。无 valid negative 时 rank loss=0，绝不为补够6个把同义正确答案或未知候选作负。

对照至少：base objective（T7 或通过的最强 T），加 random valid negative（相同K、预算），加 hard valid negative；CE+KD/对比目标的预处理和样本相同，token clock 同。先三种子前的 pilot 只能筛掉明显失败，最终所有所选 arm 三种子且不 cherry-pick。若训练导致把真实同义答案误压低，终止。

**方案 B：冻结 R3 latent teacher（次选）**

定义 teacher h_T(x,ℓ,p=3)、student h_S(x,ℓ,p=2)（ℓ须明确实际物理位置及 pre/post mix）。对同 prefix、同有效 mask、同 token 层位，用固定 readout 或训练时小型 shared projector，对 aligned state 做 cosine 回归。teacher stop-grad，参考分布固定；训练头不得接入最后 logits 或部署。
```text
L_state = mean_{valid positions}(1 - cos(P(h_S), stopgrad(h_T)))
L = L_base + lambda_state * L_state
```
如果一对状态同义应视为正例，但不同 R3/refinement 路径可能产生等价答案而 latent basis 不同，所以 teacher latent 对齐仅是辅助假说。仅让 h_S 接近 h_T 不建立计算迁移，且可能损害保留的多样性。需要比较同参数控制（例如同容量的 native R2 target、自对齐或随机/置换 target）与不加 head 的 baseline。探针 P 的参数记入训练预算，部署剔除 P；不能在标记的确认结果里把训练时 P 参数忽略掉。

**方案 C：对称 InfoNCE / 状态困难负例（最后尝试）**

如果有足够同世界配对状态：z_i 对齐同 oracle 状态 teacher t_i，t_j 仅在 oracle 确认相异且匹配状态类型时作为有效负例，重复 ID、不同表示但相同逻辑状态、含糊/不确定标签均 mask。不可将同一 final answer 等同于中间状态相同，也不可把相同文本等同于不同状态。对于相同 oracle outcome 但潜路径不确定的组，忽略而非自动正/负。

```text
a_ij = dot(norm(z_i), norm(t_j)) / tau
M_ij = 1 if j=i or confirmed_distinct_state(i,j), 0 otherwise
L_contrast = -mean_i log exp(a_ii) / sum_{j:M_ij=1} exp(a_ij)
```

freeze teacher 时以单向主目标为宜；对称目标需明确梯度路径和等容量，不能直接复刻双端共享编码器的 Ettin 配方。温度 tau 与 lambda 预先只选极少 dev 配方；监控有效负样本数、state entropy、effective rank、同义/近名召回及任务指标；如果负例过少或梯度崩塌，保持原目标并报告。可以诊断 SIGReg/方差防塌，但不强加正态分布，原生 Inkling latent state 可能有稳定非正态结构。原生跨 pass controller 的门值、残差尺度与约束优先于强行规范其表示。

### 9.3 训练成本与硬件/预算

历史 C32 A100 训练峰值约31.3GiB，不能默认在 4090 24GB 直接训练同配方；A100/Colab 等资源须用户批准（不是重启已停止的 Colab 任务）。4090 可先执行冻结 donor 的 inference，CPU 做样本/teacher contract 预处理、向量统计、小 probe 拟合。若未来训练确需本卡，单独测 microbatch=1、checkpointing 或 offload 的实际峰值与每步时间，必须保留完全等效的损失/梯度（不因内存替换模型精度而把成果混为 C32）。OOM 或动态 batch 变更触发独立运行编号；与其他 arm 同口径才比较。整个训练最多只扩到一条候选增量路线（A→B→C 条件进入），不同时开三条，避免巨量 GPU 消耗。

端到端成本包括生成教师轨迹、state capture、训练、离线判分、导出和真实部署测量；训练头/参考 encoder 只在 research 使用。每阶段明确每百万训练 token、GPU分钟、峰值内存、保存状态字节；宁可先做 24世界 CPU/48世界试点而不是扩大到几万题。

### 9.4 统计与停止

- **训练候选晋级必要条件：** 在 independent 训练/dev 两次无泄漏审计后，固定配方和3种子，独立 confirm 的宏任务通过/世界 both_correct 对 native R2 提升≥3pp且95%CI下界>0；对最强既有控制器的主要指标 CI 下界>0（若目的仅参数/时间节省，可预登记 NI 而非改口）。
- 相对 native R3 在确认任务上 NI −3pp、一侧α=.025；H1/H3 主 endpoint 不得挑一个成功的领域代替总体。任何关键域确定性退步>5pp即 STOP 并保留负结果；按预登记 Holm/门序处理多重比较。
- 保留模型的工具调用、JSON、多 token 输出、真实 agent任务成功，不以更短思考牺牲质量。单 token 的 NLL、KL、calibration、probe ranking属于次级解释指标。
- 若 E05 仅改进 NLL/latent cos/rank、任务通过和 both_correct无可靠正向，结束当前配方，不增参数或更换大量数据刷分。
- 训练完成只允许生成研究 delta，manifest记录父权重、dtype、形状、loss/config、随机种子和数据 checksum。没有 E07 质量与性能门不部署。

---

## 10. E06 — 现有 C32 Model Soup、谱控制与可解释低秩方向（P1，无额外训练）

### 10.1 为什么不能分别平均因子

Ettin 实现 [average_state_dicts_exact_svd L534–577](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/train_distill_soup.py#L534-L577) 对一般同源浮点参数求均值，但对低秩嵌入有效矩阵 E_i=L_iP_i^T 先还原再求平均后截断 SVD：

```text
E_bar = (1/n)Σ L_i P_i^T
U,S,V^T = svd(E_bar)
L_new = U_r sqrt(S_r)
P_new = V_r sqrt(S_r)
```

先平均 L 与 P 不等价，会引入 i≠j 的交叉项。极小例子：两个功能完全相同的 rank1 factor，L1=1,P1=1 和 L2=−1,P2=−1，E1=E2=1，正确平均为1，分开求平均则0。截断 SVD 后是给定 Frobenius 范数的最佳秩 r 近似，但对模型质量不是保证。

C32 是 full-shape additive delta，并非 Ettin 那种乘法因子，已有 `build_ensemble_3seed` 使用完整Δ以 FP64算术平均再转FP32，[实际源码](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/svd_tools/build_spectral_and_control_deltas.py#L514-L526)。本方案仅复用；若以后改为低秩训练表示，须先确认为相同 trunk 上相同有效Δ，使用 U/V 因子还原的数值 fixture，不平均两个不同 gauge 的因子。

### 10.2 已有谱证据，不重做

[svd_tools detailed report](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/svd_tools/README.md)：

| 量 | s4090 | ensemble_3seed |
|---|---:|---:|
| 144 gate matrices 平均 stable rank/64 | 2.762 | 2.546 |
| r4 累积能量 | 61.98% | 66.06% |
| r8 累积能量 | 73.53% | 77.23% |
| r16 累积能量 | 84.03% | 86.94% |
| delta_query 能量占比 | 0.68% | 0.70% |

上层准备包摘要列 r8 76.7%，详细 SVD 表与技术报告列77.23%/77.2%；本文采用详细表口径，执行时应从 spectral_audit.json 及实际 aggregate 定义重算，避免混用平均能量与全局能量。谱能量留存不是能力留存、也不是压缩实际 VRAM 的百分比。已有12个导出的所有变体是相同145-key全形状 F32 文件（113,706,432 bytes），因此 r4/r8 文件不因数学低秩自动更小，load-time merge 亦不自动减少 kernel。

另外 s4090 vs c32_hard 全局 cos .5834，vs c22_hard .3138，三种子跨 seed .522–.563；低秩方向与教师深度/目标可能有关，但参数方向不同不证明真正的推理状态恢复。对每个门的 U/V 子空间必须分对应维度和 orientation；R^64、R^2304、R^4608 的随机 rank4 overlap 基线不同，不能全部套 4/2304 并声称数百倍结构差异。

### 10.3 最小验证矩阵

[原 CPU 谱控制与 manifest](https://github.com/lkyprogramer/CodexGame/tree/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/svd_tools) 已完成 donors/hashes、3seed ensemble、per-layer、per-port 和谱匹配对照。重复使用真实 donor 与同一 rank 曲线，顺序提前登记：

1. E06a：Native R2 / R2+zeroDelta / 三个完整 seed / ensemble / Native R3，Base与Mini分开。零Δ bitwise先过门，构建/loader实际 hash 和历史包一致。
2. E06b：s4090 full 与现有 r1/r2/r4/r8/r16、gates_only/query_only/up_gates_only；rank sweep 的 delta_query 按既有方案保持原样，不能混入 query截断。dev 先评估曲线，选择1个满足候选约束的秩；pilot只作独立 screening；confirm一次预先冻结候选。
3. E06c：perm_layers、perm_ports、rand_ortho_matched_svd；它们保持或匹配参数范数/谱，破坏结构方向。若 random/permute 同样奏效，说明不是预期特定方向，论文收缩结论。
4. 若 ensemble 和 rank 结果均强，才考虑用 ensemble 的 SVD 曲线（当前12变体未含 ensemble rank sweep，执行之前确认 manifest）。这作为条件实验，避免先为所有秩再次生成上百MB权重。若训练用低秩格式以节省存储，新增 loader 需独立方案：文件省≠VRAM省≠kernel省，先证明 merge 语义和峰值，不与质量试验捆绑。

推理沿现有实验分支 `ASTRAL_C32_DELTA` 约定进行，不默认该 flag 已在 main 上；执行者先确认 branch commit、源代码与模型架构，零delta对照验证，未支持的模型 fail-closed。

### 10.4 决策门

- CPU：145键与shape/dtype/hashes 100%一致；禁止跨家族拼同名权重；无 NaN/Inf，重复生成 SHA 一致；既有48/96提示集（合计144提示、72世界）按各自冻结合同不动。现有7/7谱测试先过。
- ensemble：同时报告三个 seed 个体与平均后的单模型；不把3seed 在同一测试集的波动减少当独立 sample CI 或因果。预设对原 full donor 质量 NI 门 −3pp，再要求选定 main metric 不劣、任务成功和 wall clock 不退步。确认前不以测试结果挑单个最佳 seed。
- rank：只选在 confirm 质量不劣且实现确有参数/存储收益的最小秩；若仍 full-shape merge，则先把低秩方向当论文解释，不承诺运行时加速。
- 置换/谱控制：C32 方向与随机/置换需要有明确差异，不能只看不同显著性；对主要世界级指标直接配对 CI 与预先规定的最小差值（建议3pp）。
- 若全量 C32 无任务增益，停止所有 rank/ensemble 运行时工程；仍可存档谱事实，不扩大到Qwen4 adapter。

## 11. E07 — 真实 4090 / Agent 任务验收与回滚（条件）

### 11.1 仅通过研究门后进入

C32 候选的潜在效用来自更少的 native visits。历史 A4 R3/R2/R1 plain 峰值为139.3/184.5/272.7 tok/s（不同循环深度的具体既有测量，不代替新模型/当前构建上同条件复测）。[DER] 在同质量、同数量生成 token、无额外 prefill/observer 成本的理想化比较下，R3→R2 plain tps 比约1.324、每 token 时间降低约24.5%。但实际 R2 可能生成更多 token、思考变长或草稿接受率下滑，必须按完整任务秒数衡量。这也是 Qwen4 retrofit 过去没有部署价值的重要原因。

执行矩阵：

| 组别 | 任务类型 | 核心对照 |
|---|---|---|
| QF | Qwen4 F2/扩展质量确认 | 原强参考 R0、当前 F、最小修复候选，按既有预登记合同 |
| IQ | Inkling C32 原生任务质量 | Native R2、最强 R2控制、冻结 R2+C32、Native R3，应覆盖 Base/Mini分别 |
| SK | same-prefix/多轮真实执行 | 固定目标权重、目标采样，draft-off 与当前最强 exact spec 实现隔离 |
| AO | Agent-style 合成/公开/授权任务 | Pi/Codex tool call/structured output/code、真实总任务时间，失败计入 |
| CAP | 上下文容量与会话 | 同配置容量与实际状态生命周期；主会话+短会话不降低既有质量/延迟 |

Qwen4 F2 质量修复并非为了强行切换模型，必须和原强参考内容质量配合原有性能带宽、安全、容量与回滚门。原 v517 Qwen4 具有约2.26–2.43ms/token固定spec速度；不能将 Inkling R2 历史速度与之直接比较，也不能自动重新开启无收益循环。

### 11.2 真实度与性能统计

每个候选：
- 固定 GPU driver、实际二进制、温度/采样策略、prompt/order/重复、最大上下文、生成预算、实际输入长度、模型/量化/模板。预填冷热区分，明确 GPU profiling 是否被挂载。主性能取不挂 profiler 的测量，诊断 profiler 单列。
- R2/R3 对比 native correctness 先 draft-off，以最强支持的 draft-on 路径公平比较。DFlash2 对不同 pass count 的 tap semantic 使用 donor config、层计划与 golden capture，不仅查 tensor shape；已有 ridge 修补需另行通过。
- 归档 total wall、prefill、TTFT p50/p95、ITL p50/p95、实际 decode tokens/s、完成 tokens、reasoning tokens、committed tokens/round、verify/propose 时延、KV/shortconv状态准确性、max VRAM/RAM、failure/timeout。
- 服务级真实任务评估优先于 synthetic throughput，主指标：
  `seconds_per_success = sum(wall_seconds_all_attempts) / count_successful_tasks`；
  所有失败、无输出、工具失败、超时的花费计入分子，分母0则直接失败。另报告 success率及各失败类别。配对 bootstrap 对世界/session 进行聚类，以比值 CI 评价时间。避免用完成 token 减少本身证明任务更快。
- 若短任务热缓存比重大，必须计算 cold-first 与暖态，检查主会话和两个子会话的 p95 / ITL，不以减少已支持上下文、工具能力或压低 reasoning effort 换取收益。
- 4090 显存约束依据真实峰值、可稳定服务任务；用户已澄清不机械保留4GB。不主动改变调度器，不以停放/关闭子会话藏起压力。

### 11.3 最终验收标准

本方案采用前面预登记研究门作为前提，并与原台账验收脚本保持一致；以下是建议补充的部署准入条件，实施前写入新的研究 manifest：

| 维度 | 门 |
|---|---|
| 质量 | 主要世界任务相对目标生产/强参考不劣，NI margin −3pp、预登记 CI 下界；关键域不得有>5pp 且有证据的退步，工具/JSON/parity原有专门门仍须过 |
| 速度（C32 R3→R2） | failure-inclusive seconds/success 比值 95%CI 上界≤0.90；主用户任务 p95 wall ratio≤1.03，若作为正式确认指标则也报告其CI，非劣必须有支持 |
| Qwen4 质量修复 | F2 独立 confirm 两题均对提升且与强参考 NI；原性能 gate 保持，建议 p95≤1.03 与吞吐≥原 baseline 的97%，另外如存在原更严格标准从严；若损失大需用户权衡，不自行部署 |
| 容量和稳定 | 同一生产目标 context、真实峰值、没有 OOM/panic、工具/HTTP 冒烟及全部现有硬门通过 |
| exact/形状 | 原目标 speculative acceptance 分布保真门，greedy/同固定随机条件的预期 parity；native R2/R3 可以不同输出，不错误要求两深度 bitwise 相同 |
| 回滚 | 独立 feature flag 默认关闭、固定上一可用 binary/preset/model/checksum、明确备份、失败恢复流程与再次 smoke；用户批准前不实际切换 |

如果用户只需要研究论文证据，候选未达运行时速度门仍可作为研究报告（清楚标注）；如果任务质量不达门，不能用漂亮的 NLL、cos、SVD、tok/s 或更短 reasoning 宣布成功。

**回滚决策树：** 任何研究脚本 guard 失败立即停止窗口；不改驱动、生产配置或系统环境。实验失败保存隔离输出/错误日志，关闭隔离服务并确认生产状态符合用户最后决定。不要恢复已明确停止的生产；恢复运行需要新的用户授权及当前设备检查；34次历史guard只说明原实验期间的设备指纹未变。已验证配置与 git commit 不重写，保留原台账、创建独立记录。

---

## 12. 完整后续执行路径、分派与预计成本

### 12.1 路线图（只授权文档，不自动执行）

```text
E00 固定版本/输入/配方合同 + CPU fixture
  ├─ F2 当前计划六臂 → E01 错向离线归因
  │                    └─ 有信号 → E02 新世界反事实 + F2c
  │                                 └─ 最小修复 → Qwen4 E07
  ├─ E03 真实部署态 oracle 合同 ──────────────────────────┐
  └─ C32 现有套件/zero delta → E04 原生 R2/R3/paired probe    │
                             ├─ E06 无训练 ensemble/SVD     │
                             └─ 有跨状态信号 → E05 等钟教师/目标消融
                                                  └─ E07 真实SM89/agent验收
```

E03可与E01、E04的CPU准备平行；单张4090 GPU实验必须串行安排、独立窗口，同一显存预算内不并行跑不同 arm。E06 复用已发布 CPU 材料，不应等待 E05 新训练；但跑全 rank sweep 前先证明 full donor 正向。用户现有 C32 论文计划为主，本文补充其中的研究方法和验收，不替换既有数据/步骤。

| 阶段 | 任务领取方 | 估计工作量（工程计划，不是实测） | 并行/依赖 |
|---|---|---|---|
| E00 合同 | 工具/实验基础设施 agent | 半天以内 CPU 工程；已有工具优先 | 可与E03 CPU诊断准备并行 |
| E01 归因 | Qwen4质量 agent | 离线分析几十秒到数分钟（192×6，小JSON）；既有GPU六臂依原上限与实测 | 等原计划结果 |
| E02 反事实 | 数据/统计 agent | CPU开发约半天到1天；GPU pilot 192提示/arm仅按实际输出规模测时 | E01触发；先 CPU |
| E03 一致性 | 正确性/数值 agent | CPU fixture、既有测试与一批合法 logits对账；真实前向另约窗口 | 训练/新精度证据之前 |
| E04 状态诊断 | Loop research agent | 先48dev/96pilot已有提示，无额外训练；额外probe CPU/研究backend成本需计量 | 依E03合同，原生质量优先 |
| E06 既有谱控制 | C32 native inference agent | 既有生成器历史约35秒再生12 variants（环境相关），GPU成本与实际生成长度相关 | 先full donor，再秩扫描 |
| E05 新训练 | 独立训练研究 agent | 先400-step等钟对照，不把它当训练耗时估计；三seed和确认按真实算力计 | 条件启动，需明确GPU资源授权 |
| E07 验收 | 独立评估/reviewer | 一次预先批准的真实设备窗口；沿用当前台账工具 | 仅验证通过的候选 |

**提示成本而非性能承诺：** E02 新世界四变体48world→192 prompts/arm，若两参考一候选共576请求；不以估算吞吐自动承诺实际 GPU 分钟。若某任务平均输出100 token，按历史200K spec2.42ms/token仅生成项约139秒，尚不含实际 prompt prefill、排队、模型换载、失败、采样和前后处理；本场景通常不是200K上下文，也未必每组同速度，因此仅用于预算顺序。第一遍 small pilot 时记录实际总cost并据此调整，不先调大试验数量。

### 12.2 交接清单（每项都能独立收口）

后续 implementation 分配时，一次一工作包：

- [ ] **E00/01**：确认输入版本和数据访问批准，复制已授权 synthetic evaluation fixtures，仅新增脚本及 unit tests；验证六臂结果完整、原主 verdict不变；提交 JSON receipt 和错误归因报告。
- [ ] **E02**：明确初始冻结生成器和 hashes、48世界试点协议、判分与世界级样本量；仅在E01触发后申请对应GPU窗口，保留不增加模型权重的纯诊断结论。
- [ ] **E03**：采用既有 dual-KL、equal-clock模块，完成 softcap 及 exact token/golden 对账；无法对账时不继续科学外推。
- [ ] **E04**：按已冻结 mt_dev/mt_pilot 及原 C32 研究门做原生 R2/R3 和已有 donor；状态探针和因果干预候选只在明确可解释的独立世界里执行；输出 paired 和分域结果。
- [ ] **E06**：用现有三seed谱/12变体验证，0 delta parity、正确家族匹配、持出任务与结构对照。不要重写外部 Model Soup。
- [ ] **E05**：只有E04/等钟基础比较支持时测试有限候选新增目标，选择一个预先固定的独立路线；按3seed和封存确认，写完整训练/教师成本。
- [ ] **E07**：独立评测任务通过、seconds/success、p95、capacity、parity；记录 GO/NO_GO/INCONCLUSIVE，不自行改生产。最后 reviewer 核对 source/result/manifest/数据划分及原台账关联。

每阶段产物应提供：
```text
hypothesis + pre_registered_gate
inputs/checksums + arm manifest + exact commits
unit_test_results + driver/config/quality receipt
paired outcomes + CI + raw denominators + known limits
resource/time cost + negative results + next decision
```

禁止将失败试点覆盖成新运行、修改已经观察过的确认题、在相同数据上重复选“最好方案”而不重新封存。实验是否启动、GPU窗口和生产切换由用户另行决定。

---

## 13. 论文与研究储备的具体贡献

本项目最强的潜在论文叙事仍是 narrow C32：原生固定循环的 MoE 中，学习跨 pass additive controller，让同家族 Base→posttrained Mini 的 R3→R2 压缩可验证。Ettin 并没有提出该递归架构，不能被引用为循环计算或 depth transfer 的直接先验成果。它能够增强论文的研究可信度：

1. **Counterfactual binding**：用同世界目标互换与无关干扰不变性判断任务成功，防止用格式/NLL改进冒充跨循环计算。
2. **Mechanistic separation**：通过 native R3/R2、same-depth soft、temperature matched、gold、置换谱等控制拆分训练目标、教师深度、低秩带来的差异。
3. **Hard-negative semantics**：明确 valid negative、mask 同义/重复/未知状态，减少数据驱动的伪因果。
4. **Same deployed function**：确认实际 forward、softcap、KV/shortconv 和权重导出合同，再解释质量与性能。
5. **CPU-first reproducible protocol**：把样本生成、oracle、谱、统计、校准和数据隔离工业化，减少昂贵GPU试错。若最终新状态目标无增益，也应作为可复现负结果写入补充材料。

可声称的层级（必须由数据决定）：

| 证据 | 允许结论 |
|---|---|
| 仅 KL、NLL 或状态 cosine 上升 | 置信度/分布/表示更相似，未证实任务质量 |
| 封存多 token/反事实两题均对改进 | 特定任务的真实行为收益 |
| 同容量、同任务新世界、匹配干预与随机/sham 正向差异 | 支持跨 pass 表示被下游实际使用，仍限定任务与模型 |
| Native R3→R2 真实部署质量 NI 且 seconds/success 显著改善 | 可报告该模型、该硬件、该运行路径的加速 |
| Base→Mini 同家族 holdout 多域复验 | 同家族 transfer 证据，不自动推广到 Qwen4、GLM 或任何 looped LLM |

已有 C32 paper bundle 与 12月25日 CPU 准备包不重生成；本文作为附加实验协议附录，重点增加 F2/Ettin 方法学部分。正式稿引用 Ettin 的代码和作者自报结果应明确“版本、任务、复核限制”，不能将其称为已同行评议的论文或本地加速基准。

---

## 14. 最终结论与交接给后续 Agent 的简短任务

**最值得立即准备的，是 E00/E01/E03 的 CPU 工作。** Qwen4 F2 已有明确质量退步，Ettin 给出的近邻困难负样本与反事实数据方法对应了当前真实问题。优先做定位而非训练或更换模型。C32 的关键探索是 E04＋E06，先用已经准备的 donor 和多 token 评估验证真实多步能力，再判断 E05 是否必要。这样可以避免在已经低成本实现的模型融合、低秩导出、离线判分上重复浪费 GPU。

给实施 agent 的简短指示：

> 阅读本方案及三仓固定提交，先复核当前 HEAD。只在用户另行授权下开隔离 worktree，优先完成 E00/E01 CPU 数据验证与错误分类，兼容原 F2/quality_attr，不重写正式测试。用现有 C32 预备包完成 E03/04/06，禁止调参使用冻结 pilot；如确认存在状态混淆且深教师同目标控制过门，才提交 E05 训练实验申请。每项都提交源码证据、测试 receipt、配对统计、失败与下一步结论。禁止改变生产状态、权重与已有台账、启用任何GPU定时申请。无需移植 Ettin 模型和 ONNX backend。

---

## 15. 一手来源索引

### 上游 Ettin-Zebro

- [仓库固定提交 / Apache-2.0 license](https://github.com/321sssrt-bit/ettin-opendal-zebro/tree/ca70ccc78551140985745c924e5bd31cbe9c1f36) · [LICENSE](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/LICENSE) · [Release v0.1.0](https://github.com/321sssrt-bit/ettin-opendal-zebro/releases/tag/v0.1.0)
- [README](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/README.md) · [Benchmark](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/docs/BENCHMARK.md) · [Model Card](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/docs/MODEL_CARD.md) · [Integration](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/docs/INTEGRATION.md)
- [预适配双视图](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/preadapt.py#L162-L217) · [InfoNCE/JEPA](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/preadapt.py#L315-L351) · [反事实生成](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/build_counterfactuals.py#L109-L157)
- [Model soup](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/train_distill_soup.py#L534-L577) · [Hard negative](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/train_distill_soup.py#L580-L606) · [Fail-closed calibration](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/train_distill_soup.py#L1018-L1092)
- [INT8 embedding](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/export_onnx.py#L45-L61) · [量化后重建 catalog](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/train/export_onnx.py#L156-L199) · [Micro AP 评分](https://github.com/321sssrt-bit/ettin-opendal-zebro/blob/ca70ccc78551140985745c924e5bd31cbe9c1f36/eval/plot_pr_auc.py#L84-L97)
- [X 原帖](https://x.com/monoumaru/status/2136469081805214174) · [完整串推](https://xitter.gq/monoumaru/status/2136469081805214174) · [教师结果图](https://pbs.twimg.com/media/HaZCwDcbsAA31WL.jpg?name=orig) · [Soup 结果图](https://pbs.twimg.com/media/HaZC6e-bIAA1pRk.jpg?name=orig)
- [Apache OpenDAL challenge](https://github.com/apache/opendal/discussions/9913) · [ORT 官方量化](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html) · [Intel Xeon Silver 4216](https://www.intel.com/content/www/us/en/products/sku/193394/intel-xeon-silver-4216-processor-22m-cache-2-10-ghz/specifications.html)

### 本地固定台账与源码

- [引擎 HEAD](https://github.com/lkyprogramer/inkling-4090-engine/commit/52f00d60cbf94809dc3edf6795528c9b71170357) · [台账 HEAD](https://github.com/lkyprogramer/CodexGame/commit/d4a912667f00487060b1890ddc2b4ed1a42f14f8)
- [Qwen4 v517 最终测量](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/results/q4_final_20261225/README.md) · [原预登记六臂归因脚本](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/final/quality_attr.sh)
- [F2 已有生成陷阱](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/evalset/evalset.py#L366-L431) · [F2c 同表因果对照](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/evalset/evalset.py#L697-L745) · [Eval runner](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/ledger/tools/q4/evalset/evalset_run.py)
- [技术报告 LPW07/C32/D5](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/RTX4090-Inference-Technical-Report-20261225/README.md#L371-L432)
- [C32 CPU 准备套件](https://github.com/lkyprogramer/CodexGame/tree/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225) · [现有独立研究策略](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md)
- [现有 mt_probe_v1 协议](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/eval_suite/README.md) · [SVD 详细结果](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/svd_tools/README.md) · [谱报告原始 JSON](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/svd_tools/spectral_audit.json)
- [3seed 合并实现](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/svd_tools/build_spectral_and_control_deltas.py#L514-L526) · [同钟目标及 D5 dual-softcap](https://github.com/lkyprogramer/CodexGame/blob/d4a912667f00487060b1890ddc2b4ed1a42f14f8/projects/research/c32_prep_20261225/draftport_and_patches/README.md)

**许可证边界：** Ettin 仓库和发布模型声明 Apache-2.0；如以后复用源代码保留许可证与归属、检查 NOTICE 与第三方依赖/数据上游条款。本方案仅借鉴设计和算法思想，未复制或运行其模型/训练代码，未下载用户模型权重。项目训练数据/输出材料不得仅因代码开源便推定使用权全部具备；实际使用需逐项核对。用户仓库和新文档保持原有权限，不对外分享。

**本轮状态：** 文档已完成研究设计；E00—E07 尚未执行，不存在新的 GPU 实测、质量确认、模型训练或部署结果。原有历史成果和拟议实验明确分开。
