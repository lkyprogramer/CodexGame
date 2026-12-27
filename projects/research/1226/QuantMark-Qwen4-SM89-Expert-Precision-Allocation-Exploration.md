# QuantMark × Qwen4：RTX 4090 等显存量化质量修复与专家精度重分配独立探索方案

**版本：** 2026-12-27 / 1.0\
**研究对象：** 自研 Astral fork（inkling-4090-engine）、Qwen4-35B-A3B GSQ-RCO 混合生产配置，及 EXLR8 v3、FITQ 2.0 的量化研究。\
**状态：** 独立探索设计，尚未执行新的 4090 实验；不得将预估、上游评测和设计门槛写成实测成果。\
**读者：** 后续承担量化、CUDA、模型质量、真实任务验证的工程 Agent。本文可以独立派发，不要求阅读此前聊天。

## 0. 执行摘要与决策

当前最有意义的增量不是重新寻找最快 kernel，而是**在不增加现有专家字节预算和不牺牲 200K 上下文的前提下，恢复低位专家造成的质量损失**。QuantMark 提供了重要的外部诊断基准；EXLR8 v3 的按专家、按投影分配位宽则提供了可研究的设计样本。

推荐主线：QM00 固定证据与教师包 → QM01 建立本机公平的分布保真度测量 → QM02 归因 F2 错误与敏感度 → QM03 等字节分配（沿用现成 IQ kernel） → QM04 冻结编码尺度修复联动 → QM05 PLE 独立精度归因 → QM06 外部格式最小参考试验 → QM07 真实任务及上线门禁。

| 决策 | 推荐 | 预期交付 |
|---|---|---|
| 先建立本地 QuantMark | P0，立即准备 CPU 工具 | 统一 teacher-forced exact KL、尾风险、工具结构与版本追踪 |
| 混精度专家分配 | P1，核心实验 | 保持 120 个专家矩阵的总字节预算，寻找更优的质量—内存前沿 |
| 同格式校准 | P1，与现有 Refract/Magnitude 计划合并 | 固定码本与块格式，只修 scales/精度预算中的错误分布 |
| PLE 精度拆分 | P1，低成本诊断 | 判断主机 RAM 与 PLE 数值贡献，防止把全部 KL 差异归给专家 |
| EXLR8 v3 24g / FITQ2 3.75 | P2，技术储备、外部质量参考 | 仅在同预算、本地任务显示明显优势后考虑 SM89 专用适配 |
| 生产 | 保持现状 | 不停服、不换权重、不改配置；GPU 实验另经授权 |

**关键定位：** 不需要强制保存固定 4GiB 空闲显存，但必须证明模型、并发上下文、草稿、工作区及分配失败边界全部能容纳。实际可用容量而非一个固定显存数字决定准入。

## 1. 冻结事实与源代码证据

### 1.1 固定版本

截至 2026-12-27 06:50 北京时间重新查询：

- 引擎 main：[ebb983aea0a6ec027587de37315880430cdd9d32](https://github.com/lkyprogramer/inkling-4090-engine/tree/ebb983aea0a6ec027587de37315880430cdd9d32)。
- 台账 4090-report：[13a21e3260a0677029fbbab1b5de01c92f5dfca6 / v3.0.523](https://github.com/lkyprogramer/CodexGame/tree/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger)。
- 当前线上原版：52f00d6。ebb983a 是 P2/P3 修复候选，不是已部署版本。P1 a997255 是 v523 实验对照，不能与当前生产原版混称。
- QuantMark 主仓：[4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c](https://github.com/kindlingai/quantmark/tree/4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c)；[机读榜单快照](https://github.com/kindlingai/quantmark/blob/4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c/site/api/v1/models/qwen4.json) 生成于 2026-12-26 17:26:36 UTC。
- BF16 教师 Qwen/Qwen4-35B-A3B revision c93e56b88723044caa5fb44d752795e41f7a0cc8；[固定教师模型](https://huggingface.co/Qwen/Qwen4-35B-A3B/tree/c93e56b88723044caa5fb44d752795e41f7a0cc8)。
- 教师包 [781d799f26aba164aababdcda6a6e329a08e7dfd](https://huggingface.co/datasets/kindlingai/quantmark-teacher-packs/tree/781d799f26aba164aababdcda6a6e329a08e7dfd/qwen4)。
- EXLR8 v3 [05f3b69a6f4b5f8b6a36c4aa1f6a45463507e9ac](https://huggingface.co/kindlingai/Qwen4-35B-A3B-exlr8-k2-k3-k4/tree/05f3b69a6f4b5f8b6a36c4aa1f6a45463507e9ac)。不能只依赖 main README，因为模型卡部分描述仍以 v2 为主；以实际 manifest 为准。

后续执行前重复读取两本地仓库的实际 HEAD，检查相关源码是否变化；更换版本另起实验臂，不静默混用。

### 1.2 当前硬件与服务约束

| 项 | 事实或历史实测 |
|---|---|
| GPU | RTX 4090，Ada SM89，24,564 MiB 总显存；不具备原生 FP4 Tensor Core |
| GPU DRAM | 历史实测约 945.9 GB/s，不代表各 kernel 都可达到 |
| Host | Xeon Silver 4216 16C/32T、可用 RAM 约 62.46 GiB；PCIe Gen3×16 pinned H2D 约 8.1 GB/s |
| 模型 | Qwen4 35B-A3B，40 层、256 routed experts / 层、top-8 路由；10 QSA + 30 GDN，HC 多流；PLE 单独存储 |
| 生产权重 | ISTA-DASLab GSQ-RCO IQ3_S 专家（固定来源需以实际清单和哈希复核），Swift attention overlay、混合精度稠密层、BF16 HC、hybrid 输出头、Q6 DFlash2 T3 |
| 专家数据 | 历史 12.22 GiB resident，120 个三维专家矩阵：91 IQ3_S、16 IQ3_XXS、5 IQ2_S、4 IQ2_XXS、2 IQ1_M、2 IQ2_XS；不是 120 个单独 expert |
| KV | QSA FP8，D=256、2 KV heads、10 层；每 token K/V 数据 10,240 B，另 160 B scales（固定区），还有索引/GDN/conv/checkpoint 等 |
| 服务 | accepted context 206,848；VMM pool 5,120 MiB；主会话 + 子代理调度已有真实合批路径；不同请求不保证同样浮点路径 |
| 历史速度 | v517：8/32/128/200K plain 4.32/4.36/4.66/4.87 ms/token；spec 2.31/2.26/2.43/2.42 ms/token，仅作历史尺度参考 |
| 真实任务 | Pi/Codex 默认 xhigh；历史 Taskbench high 55×5=249/275，86.7 秒/成功任务，其中模型 28.7 秒；不能把 high 当 xhigh |

本研究维持实际 production 配置作 A 组。原则上不改变 Swift、head、PLE、KV、草稿、采样、上下文容量，直到独立消融表明具体因素需要变化。

### 1.3 F2 的真实质量证据

来自 [v518 质量归因回执](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/tools/q4/results/q4_qattr_20261225/README.md)：

| 冻结的 F2 192 题 | 通过 | 解读 |
|---|---:|---|
| R0 NVFP4 专家，无 Swift overlay、无草稿 | 178/192 | 高位专家参考 |
| O NVFP4 专家 + overlay | 180/192 | overlay 单独未见损失 |
| E IQ3_S 专家、其余同 R0 | 164/192 | −7.29pp；单侧配对 p=0.0047 |
| EO IQ3_S + overlay，基本设置 | 141/192 | 不能代表生产完整混合配置 |
| A 实际部署配置 | 165/192 | 还有稠密/head/草稿变化 |
| An 部署去掉 overlay | 163/192 | 去掉 overlay 无已证实收益 |
| R0 思考 | 186/192 | 高位参考 |
| A 思考 | 183/192 | 差异未达显著，不代表非劣效已证实 |

NVFP4 专家全部换回需额外约 4.7 GiB；直接提高所有专家精度难以保留当前上下文与草稿。F2 是近似名称/实体查表问题，不等同于全域推理能力。EO 与 A 的 141→165 提醒我们：多个量化因素及数值路径有交互；不能把 E 与 EO、全模型与单层实验混为一谈。

[v523 P2/P3 回执](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/tools/q4/results/q4_p23_20261226/README.md) 是另一条线：807/807 GPU 自检，固定模型耗时比 0.9997，真实任务 P1 157/165→候选 147/165，四题事后复测 7/16→10/16，346 个未通过相关完整请求按种子逐 token 复现且原先均未合批。原始质量分不能被后测覆盖；本量化探索不得把服务修复质量问题归因于量化或掩盖它。

## 2. QuantMark 榜单的方法、边界与实际候选

### 2.1 正确阅读分数

[规范](https://github.com/kindlingai/quantmark/blob/4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c/SPEC.md) 定义：

对同一已固定 token 序列，教师分布 P 与学生 Q 比较 D_KL(P||Q)=Σ_v P(v) log(P(v)/Q(v))。FP64 计算 log-softmax/分数；分数不需要教师采样和学生采样同一答案。Macro KL 是十个标准领域的平均数，领域等权。Fidelity=100 exp(−Macro KL)，并非任务准确率或逐 token 相同率。

- full_release：1,155,346 个评分 token；其中约 418K 为十领域 full_standard，约 737K 是单独报告的 32K 长上下文。
- fast_core：148,126 评分 token，是 full_standard 的前缀；公开包仅其中一部分。绝不把公开半集和整个榜单私有+公开结果直接排序。
- 官方卡中的 verified exact 与 top-K 下界是两套口径。下界小不能推导真实 KL 小，不与 exact 排名混合。
- dequant_ref_only 默认将权重解码后在参考 BF16 数值路径上测分布，意图隔离权重量化；实际 native runtime 的低位激活、attention/KV、重排、输出头和 draft 等可能引入其他差异。
- QAT、重训练或微调会偏离基座分布；更低 KL 也可能保留教师错误。Swift overlay 和真实生产不等于 clean-base 提交样本，生产混合配置属于 **local composite evaluation**，不能未经作者规则核验作为榜单 clean-base arm 提交。
- 长上下文只有 32K 专项测量，不保证 128/200K；Agent 领域是分布保真度，非实际 agent task pass。不要将 Fidelity 的 10pp 变化解释成 Agent 通过率增加 10pp。

### 2.2 代表性候选（固定机读快照，全部为 exact full-vocab）

| 候选 | 权重 GPU GiB | Host offload GiB | Macro KL ↓ | Agent 域保真度 |
|---|---:|---:|---:|---:|
| Xylolabs GSQ-RCO IQ3_S + Q8 PLE | 15.423 | 20.305 | .090726 | 74.01% |
| ISTA GSQ-RCO Q4_K_S | 19.438 | 38.187 | .048636 | 84.64% |
| EXLR8 v3 24g | 15.960 | 38.148 | .048418 | 84.04% |
| Morrowmake FITQ2 3.75 | 15.857 | 38.148 | .050250 | 82.75% |
| FITQ2 K3.5 | 16.269 | 19.074 | .056678 | 82.38% |
| FITQ2 4.00 | 18.144 | 19.074 | .043707 | 86.47% |
| Unsloth UD-Q3_K_XL | 17.982 | 10.768 | .054494 | 83.85% |
| AtomicChat AD-IQ3-Quality | 17.968 | 10.750 | .062439 | 82.14% |
| UTQ 4.0bpw-19G | 17.778 | 10.133 | .045987 | 85.52% |
| EXLR8 v3 32g | 23.770 | 38.148 | .025977 | 91.03% |
| 官方 FP8（参考） | 36.9 | 19.1 | .0271 | 90.6% |

相对 Xylolabs IQ3_S，EXLR8 v3 24g 的榜单 KL 降低 46.6%，FITQ2 3.75 降低 44.6%，分别仅增 0.537 / 0.434 GiB GPU 权重。不过 PLE 采用不同精度和存储体积，trunk/输出头也不同，不能因果归因于 expert 格式。

当前生产专家来源是 ISTA 的 IQ3_S（台账固定 44ffdcf 来源；实际运行文件还需核对完整 SHA 和张量清单）。榜单中没有完全相同的本机混合配置，也没有实际部署的 xhigh 工作负载结果。榜单 ISTA Q4_K_S 不能替代 ISTA IQ3_S 的直接对照。

选择策略：

1. 首选 EXLR8 v3 24g 做质量参考及分配方法研究；不是立即适配完整后端。
2. 次选 Morrowmake FITQ2 3.75 作为另一种编码族对照；K3.5 可作为低 Host 占用路线。FITQ2 和 FIT17 FTQ 不同，不因命名相近合并权重。
3. UD-Q3_K_XL/AtomicChat 是较容易获得的原有 GGUF 参照，但能读 GGUF 不代表现有 expert kernels 能执行每个 K/IQ tensor type。先盘点头部，不仅看文件名。
4. UTQ 已有独立技术储备，纳入同一外部质量比较，不再另立重复研究组。榜单中的 Magnitude 是旧 NVFP4 GGUF（KL .053321、20.575 GiB GPU），并非最新 Elastic EQ3/EQ4，绝不代用。
5. 23.77 GiB 级权重只能作为质量参考/短上下文外部臂，不能按榜单“24GB 推荐”直接用于 200K 服务。

## 3. 显存与主机预算：先算部署可行性，再谈质量

用 24,564 MiB / 1024 = 23.988 GiB 为理论总量。以现有 5 GiB VMM arena 作为同容量服务的初筛预算；实际还需要草稿、输出头、workspace、CUDA graph、driver/context、额外固定状态和对齐。榜单的 GPU 权重口径可能包含部分 head/vocab 等而不包含实际服务其他项，不能把各项重复相加或漏算。下面仅用于淘汰不可能方案：

| 候选权重 GiB | 加 5 GiB 后 | 剩余约 GiB（尚未扣其他） | 初筛 |
|---|---:|---:|---|
| EXLR8 v3 24g 15.960 | 20.960 | 3.028 | 有机会，实测必需 |
| FITQ2 3.75 15.857 | 20.857 | 3.131 | 有机会 |
| FITQ2 K3.5 16.269 | 21.269 | 2.719 | 有机会 |
| UTQ 4.0 17.778 | 22.778 | 1.210 | 紧张 |
| UD-Q3_K_XL 17.982 | 22.982 | 1.006 | 紧张 |
| FITQ2 4.0 18.144 | 23.144 | 0.844 | 紧张 |
| ISTA Q4_K_S 19.438 | 24.438 | −0.450 | 原 5GiB pool 不成立 |
| EXLR8 v3 32g 23.770 | 28.770 | −4.782 | 原服务预算不成立 |

此表不是对运行任何候选的显存预测。5 GiB 是现行预分配策略，如果外部运行时采用不同布局或更紧的 pool，需用相同服务合同逐项核对。

历史池容量计算近似 N_sessions×(408+104) MiB + 40 MiB×Σceil(tokens/4096)。200Ki+2×32Ki 约 4,176 MiB；200Ki+2×90Ki 约 5,376 MiB，超 5 GiB pool 256 MiB。扩容时同时考虑 v523 R06 原子映射与 R16 固定项容量：状态/索引/回迁/草稿不能通过降低安全预留来骗过容量门槛。

资源验证必须记录：GPU loaded bytes（源权重与重排后分别）、workspace peak、图捕获、KV reserved/mapped、GDN/conv/checkpoints、draft、head、driver overhead、主机 RSS/PSS、pinned、mmap / page fault、SSD 读量、同时间剩余 RAM。报告 GPU nvidia-smi 与实际 allocator ledger 区别。只看显存总量无法证明可抵御峰值和并发抖动。

## 4. 真正的底层改造：从整层统一格式走向受控精度分配

### 4.1 EXLR8 的参考设计

[EXLR8 v3 24g manifest](https://huggingface.co/kindlingai/Qwen4-35B-A3B-exlr8-k2-k3-k4/blob/05f3b69a6f4b5f8b6a36c4aa1f6a45463507e9ac/manifests/exlr8-manifest-v3-24g.json) 显示 routed average 3.62 bpw，支持 K3/K4/K4.5 级别，按专家和 gate/up/down 投影分配。例如 L0 expert 0 的 gate=4、up=3，L0 down 整层 4.5。注意：此处 K 是该 Trellis 编码宽度，不等同于 GGUF K-quants。

其 v2 [模型卡](https://huggingface.co/kindlingai/Qwen4-35B-A3B-exlr8-k2-k3-k4) 说明按各层 expert bank 分片、独立精度/manifest，以及 BF16/FP8/NF4 PLE profile。实际 v3 文件、格式与 kernel 支持必须以固定 revision 为准。模型作者与 QuantMark 平台同属 Kindling AI，因此采用配对、公用切片、独立本机保留集复核，避免只相信作者全榜排名；这并非认定其分数不真实。

### 4.2 现有代码实核

[Qwen4 experts_iq](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/weights.rs#L363-L395)：

- 通过 GemvType::from_iq 检查每个 blk.layer.ffn_gate/up/down_exps 三维张量的 IQ 格式、维度。
- 现有 gate/up 必须同类型，在每个 expert 内按 gate rows + up rows 重新堆叠，单层/矩阵的所有 expert 使用相同的行格式与 stride。
- down 可选独立 IQ 类型；保留 checkpoint expert 顺序。
- 不能仅修改 GGUF dtype 标签、给部分 experts 拼不同块宽度、混入 Q/K/NVFP4/Trellis 原始字节，也不能盲目强制统一 dtype。格式、尺寸和 kernel 访问必须一致。

所以第一阶段最小改造不是写新格式，而是离线构造**现有 loader 已支持的 per-layer × projection 格式分配**：每层 gate/up 成对选择，down 可独立；对 40 层共 80 个实际决策组，120 个矩阵总字节预算严格不增。保留 expert ID、shape、路由、dense 权重和 PLE。真正的 per-expert 精度仅在此路线被证明不足且有明显收益时研究，见 QM06。

### 4.3 优化问题

对每组 g、可用格式 q 建立实际 payload B_gq（含 block scales、code bits、alignment，且 gate+up 合计）、质量代理 L_gq（该组在代表性输入上的误差或分布变化）。令 x_gq∈{0,1}，每组只选一种格式。约束 Σ B_gq x_gq ≤ 现有专家有效总字节 B0，并保持现有效率约束：kernel 兼容、同行宽、多行 verify、CUDA graph、workspace 不膨胀。

目标可写为 minimize Σ L_gq x_gq，另加尾风险惩罚，但 L 不一定可加，不能把单层评估直接当整模预计 KL。因此先利用 knapsack 排序得到极少候选，再做整模独立 A/B。训练/选择只在校准和开发集，盲测集不可反复调参数。

L_gq 建议按三个层次测：

1. **条件激活重建：** 用真实被路由到该专家的 x；gate/up 同输入，down 采用实际量化 gate/up 后 SwiGLU 输出。用误差归一化到 teacher 输出，而不是单纯 W 的 Frobenius norm。
2. **局部因果代换：** 固定相同 prefix、位置和其他层；单组替换所得 final-token KL/正确实体 logprob 差，用于校准敏感度而非证明整模累积性。
3. **任务敏感性：** F2 近似名、结构化工具 JSON、代码标识符的首次错误位点，按 40 层/投影贡献聚合。不要用私有用户工作数据作为默认校准语料；优先合成/公开文本和台账可公开样本。

空路由/低频专家统计显著性：不足样本不得被误判为“不敏感”，用全局/同层先验收缩，报告实际 route count、置信区间。pilot 每个被研究 expert 的候选阈值可先用≥64 有效样本作为覆盖门槛；数量不是充分质量证明。训练集与盲测分组按文档/任务族/实体图而非 token 随机切分，避免同一题改写泄漏。

## 5. QuantMark 本地 exact 诊断架构

### 5.1 教师包与打分可行性

[full_standard 公共 manifest](https://huggingface.co/datasets/kindlingai/quantmark-teacher-packs/blob/781d799f26aba164aababdcda6a6e329a08e7dfd/qwen4/full_standard/manifest.json)：210 行、211,298 评分 token，约 1.7544 GiB；包括约 865.48MB 教师末层 hidden 与约 1,016.12MB BF16 lm_head。词表大小 248,077。公开 fast_core 约 35.68 MiB、70 行/72,743 token，提供 top20/尾质量等下界数据。完整公开 exact 包没有私有 canary 和单独长 32K 部分；应建立 local-public-exact v1 版本，不假装拥有全榜结果。

大致比较：若保存全部 211,298×248,077 logits FP32，需要约 195.3 GiB；FP64 会翻倍，既占 SSD，又损失速度。教师 hidden + lm_head 已将存储缩小，但精确词表投影仍需真实计算。建议以 16–64 token 为一组，从 teacher hidden 及 head 恢复 logits，立即与本机学生 logits 计算逐位置分数、释放 buffer。FP64 归约使用稳定 logsumexp；先确认教师 head 的 bias/scale、hidden 是否已 norm、position mask、logits softcap 与原作者参考完全一致，不能在不验证 ABI 时假定矩阵相乘就能复现官方 precise 数值。

现有 [qwen4-gpu](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/cli/src/qwen4.rs#L26-L43) 支持同 token IDs 的 .logits.f32、layer traces 和 router dump；默认同时保留多层 trace。--dump-layers 模式并不等于 logits-only，需明确接口实际行为。短前缀用已有工具，长串评分新增隔离 offline logits-only emitter，保留真实前缀历史/位置和 QSA、GDN 状态，不允许以 “每片从零跑” 代替长序列真实分布。不要让 profiler/全层 dump 成为日常性能测量路径。

QuantMark 官方 top-K API 客户端要求整数 IDs、echo=true、max_tokens=0、非零 logprobs。当前 [OpenAI compatible server](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/docs/serving/openai_compatible_server.md#L65) 拒绝非零 logprobs，不能直接配置 URL 就得到合法分数。首先用离线工具，不为研究改变生产 API 或暴露完整 logit。将来若需 API，仅研究服务独立开关，不对线上默认开启。

### 5.2 数据契约

建议新增（路径为探索分支提议，执行时检查现有相邻脚本避免重复）：

| 模块 | 职责 |
|---|---|
| ledger/tools/q4/quantmark/manifest.py | 锁住 pack revision、文件哈希、teacher head/vocab identity、公开 ID 列表 |
| ledger/tools/q4/quantmark/adapt_ids.py | 只按官方实际 token_ids 与 score mask，不重新 tokenize 文本；校验 positions |
| ledger/tools/q4/quantmark/score.py | 稳定 log-softmax、exact KL、尾风险、chunk stream、paired document summary |
| ledger/tools/q4/quantmark/compare.py | 按文档/领域 bootstrap、same positions 对比、拒绝错口径 |
| ledger/tools/q4/quantmark/budget.py | 逐张量真实 GGUF payload + allocator 预算，选择候选 |
| ledger/tools/q4/quantmark/calibrate.py | 路由条件激活、敏感度、精度分配与 scales 候选 |
| engine crates/cli/src/qwen4.rs 邻接离线模块 | 条件性增加 logits-only writer；使用真实 model preset，保持生产入口不变 |
| ledger/tools/q4/results/qm_* | 只存可公开聚合、版本、脚本、数值和日志摘要；不发布私有 prompt、工具结果或 tokenizer 私有路径 |

统一输出 example（字段名可作为首个实验 ABI 固定；所有接口目前是提议）：

~~~json
{
  "schema": "local-quantmark-v1",
  "engine_commit": "ebb983aea0a6ec027587de37315880430cdd9d32",
  "arm_id": "A-local-production-historical-config",
  "teacher_revision": "c93e56b88723044caa5fb44d752795e41f7a0cc8",
  "pack_revision": "781d799f26aba164aababdcda6a6e329a08e7dfd",
  "slice": "public_full_standard",
  "mode": "exact_full_vocab",
  "weight_manifest_hash": "sha256-required",
  "tokenizer_hash": "sha256-required",
  "preset_hash": "sha256-required",
  "vocab_size": 248077,
  "positions_expected": 211298,
  "positions_scored": 0,
  "native_runtime": true,
  "score_valid": false
}
~~~

positions_scored=0 是未运行示例，绝不是测量。记录每个 doc_id、domain、position、target_id、score mask、teacher/student logsumexp、KL、top1、confidence、目标 token logprob delta、teacher top1 在学生中的 rank。位置键必须唯一、有序；输入 token 数与计分 token 数不是同一口径。漏样本按失败登记，不自动剔除导致选择性偏差。

### 5.3 指标和评分原则

| 层级 | 指标 | 为什么 |
|---|---|---|
| Teacher-forced | ten-domain macro KL / per-domain KL | 宏观分布误差，保持领域均衡 |
| Tail | CVaR-5%、Cliff@1/@2、hard flip、first-error position | 防止均值掩盖工具参数、相似名称等关键 token |
| Native | 同格式 reference vs native；chunk invariant；plain/spec 同候选 | 将格式误差与执行误差分开 |
| Local blind | F2 别名/近似名，首次错实体，gold/sham | 给明确既有问题提供因果线索 |
| Long | 8/32/128/200K、深度、跨段 recall、F2 hard distractor | 官方仅 32K，不足以评估本地 200K |
| Agent | 工具调用语义/JSON、任务成功率、超时、seconds/success、P95 | 用户真实使用指标 |
| Resource | GPU peak、物理 mapped bytes、host RSS/PSS、alloc fail、恢复时延 | 保证 4090 真实可用 |

若为纯权重差异，先固定 FP8 KV、head、采样，使用无 draft 的 teacher-forced；spec/plain 的等价性和 DFlash2 接受率在独立 native 测试验证。不同权重允许改变最优 token，不能要求候选权重与原模型输出逐 token 一致；要求的是同一候选的 plain/spec 与完整内部契约一致（greedy/相同采样种子的适用确定性边界分别报告），不借量化隐藏代码 bug。

Bootstrap 必须按独立文档或任务族重采样，不能把高度相关的 token 当独立样本获取虚假的高显著性。预冻结多候选的主要终点与 Holm/等效多重比较规则。公开语料上的优胜不能取代新盲题，不发布未授权日志。

## 6. 实验 QM00：CPU-first 证据和可重复基线

**目的：** 在没有 GPU 运行权限时仍产出可验证的实施基础；固定模型 provenance、参考分布、尺寸。估计工程 0.5–1 天。

- [ ] 锁定当前真实生产版本与候选引擎版本，读取最新台账；收集配置 hash 和 120 专家 tensor 清单（全量权重文件 hash 或可信 payload hash）。
- [ ] 下载教师包前检查 revision、实际文件大小、许可和本地 SSD；只下载 Qwen4 公共 fast/core/full_standard 必需文件，避免全家族下载、超 30 GiB 大权重下载需审批。
- [ ] 记录教师 pack 文档 ID、token_ids、评分掩码、实际 header/scale、vocab size/head shape，校验数量和 hash。
- [ ] CPU 合成小词表 FP64 oracle：P=Q→KL=0（数值容差≤1e−12）；logits 加常数不变；错位/缺失 position/非有限输入 fail；mass=0 的一侧边界正确处理；Top-K 下界≤exact KL 在合成样本上成立。
- [ ] 使用实际公共 pack 小样本验证教师投影实现与作者参考分数/teacher top1 一致；不能复现作者实现时标记 BLOCKED，不能自行伪造“榜单同协议”。
- [ ] 建立每文档/领域 receipt 与 bootstrap，检查重复文档、mask 走偏、空域、计分上界；写定版本及预注册阈值。

**验收：** 纯 CPU oracle 全通过，输入和评分契约可重放；公开包身份锁定，teacher exact 路径已通过真实小样本。若只能拿到 top-K，则独立命名 lower_bound，不进入 exact 主表。产物使用 Apache-2.0 QuantMark 的许可证允许范围；具体模型/数据许可证另核，保留 NOTICE。

## 7. 实验 QM01：本地现状的 exact KL、尾错和运行时分解

**目的：** 不更换任何模型，先得到 A 的独立质量指纹；它将成为整个后续比较基准，而非拿榜单 Xylolabs 分数充当 A。工程 1–2 天，需 GPU 窗口审批。

- [ ] 从现有 qwen4-gpu 读取短上下文输出并核对完全相同的 token offset。准备 logits-only 分块路径，记录 tmax/chunk/capacity，禁止逐片丢失历史。
- [ ] 使用固定教师包的公开 fast_core 子集先跑 3–10 docs；两次原配置 repeat 测量数值相同程度、内存峰值和 IO，预算超过可用 RAM/VRAM 自动缩小评分块而非上下文。
- [ ] 记录 A1/A2 同模型 exact scores，明确参考的运行路径与实际 production native 的差异；如果 CLI 无法等价加载 mixed deployment，停止并先补 ABI 验证。
- [ ] A（实际部署）与 R0（高位 NVFP4，短上下文质量参考）在共用 subset 评分；R0 只在足够显存时以独立实验运行，不要求 200K 不可行组合。R0/overlay/deployed 的已知差异保留分层。
- [ ] 评分分布按 10 domains、长度桶和老师 top1 confidence 统计；为 F2 类实体、工具 JSON、代码标识符记录 hard flips。
- [ ] 通过小样本评分范围与复现稳定性后才跑 210 docs、211,298 positions 公共 exact。使用分块评分落盘小 receipt，删除临时 logits 前验证摘要完整。
- [ ] 与榜单 full_private 不直接比较：若外部候选能本地运行，统一用同一 public pack、同一 mask、同一教师分数计算。报告候选相对 A 的配对方向与区间。

**预期收益类型：** 工具与质量归因能力，不宣称加速。若全量 exact 成本过高，保留小规模公开精确基准 + 盲任务，不能用 top-K 下界替代原结论。

## 8. 实验 QM02：量化质量退化的因果诊断及专家敏感度

**目的：** 在 F2 错误上找到具体可以通过改量化预算解决的投影/层。当前 F2 178→164/192 为真实直接专家替换证据，但不应只挑这 14 个错误优化。预估 2–4 天，优先小样本。

实验样本：历史 F2 192 题为开发/复现参考，重新构造独立近似名图（新名称、新 token 化、打乱表顺序、实体短/长 ID、同/异前缀）、代码/结构化混淆项与自然公开片段。形成同一个世界中的 counterfactual 成对任务，答案位置/名称置换，保证条件难度一致；按世界分割。

- [ ] 冻结 A、R0、overlay-only、IQ-only 的实际配置；重复历史 F2 对照，verify 现有差异仍可解释（非新结果以历史记录注明）。
- [ ] 对同 prefix 捕获 gold entity 的 logprob、teacher top1、错误首次位置与 router counts。避免完整真实用户日志，对合成输入仅保存必要张量。
- [ ] 先模拟选中专家的 gate/up/down 重建误差及实际路由权重；上游 hidden 固定，避免“不同模型生成了不同 prefix”混入误差指标。
- [ ] 对少量高风险层/投影进行单组高精度替换（短上下文隔离参考），对照按 expert 频率/能量匹配的随机组，以及方向反向替换；观察正确实体 Δlogp 与 full-logit KL。
- [ ] 同题重复使用未修改的 R0/A，估计层替换的效果超过数值波动才接受。对开发集排序结果在盲集确认，保留不一致实例。
- [ ] 单变量解耦 Swift、PLE、head、DFlash2，尤其不要把 EO 与 A 之间差距直接归于 overlay；没有证据的组合保留待验证标签。
- [ ] 输出 projection_sensitivity.csv（layer, group, current_type, route_count, cost_bytes, paired_delta_logp, confidence, decision），未覆盖 expert 标明 unknown。

**停止条件：** 若局部高精度替换不能稳定降低盲集首次实体错误，或无法证明问题属于少数投影，则不推进“敏感组升档”，改走现有同格式尺度校准或者维持基线。F2 off 的改善不自动推广到 xhigh。

## 9. 实验 QM03：固定专家总字节的混精度重新分配（首选实现）

**目的：** 尽量恢复 F2 质量而不增加专家显存预算，不新增 CUDA 型别或改变 graph 结构。工程 2–5 天，依赖 QM02 的实测敏感度。

### 9.1 最小候选

定义 B0 为真实 A 的 expert payload 加上实际重排/对齐后的预算，不能用估算 12.22GiB 代替精确数。在已有兼容绝对值块 IQ 格式中，为高敏感组分配更高精度，为低敏感组偿还等额字节。优先实现 down 单独升档和 gate/up 成对升档，严格保持其他投影组类型兼容。不调整 experts 排序，不修改 top-8 router，不随请求切换 dtype。若可用 donor 权重与 A 不同 checkpoint/训练版本，不得混用。

| Arm | 唯一主变量 |
|---|---|
| A | 生产原 expert assignment |
| B-down | 根据冻结敏感度，down 投影组交换位宽，等字节 |
| B-gu | gate/up 成对交换位宽，等字节 |
| C | down+gu 联合受限分配，预算≤B0 |
| Sham | 与 C 升降字节/类型与数量匹配的随机分配（多个预注册 seed） |
| R0 | 高位参考，仅作质量上界/根因，不强求长期驻留 |
| S | 独立固定编码 scale 修复（QM04），用于分离“分配收益”与“校准收益” |

### 9.2 具体实施

- [ ] 从 A 逐张量解析 dtype、shape、block layout、原始字节、对齐及重排成本：40 层每层 gate/up/down，保证 gate/up dtype 相同，down 可独立，所有 expert 共用同一三维 tensor dtype。
- [ ] 为当前支持的候选格式建立 CPU decoder parity 测试；任何新类型没有现有参考路径的，先排除，不因为 GGUF 文件名相同而强行加载。
- [ ] 使用敏感度及 exact bytes 做预算搜索（动态规划/ILP/有限候选枚举均可）；冻结至多 2–3 个 Pareto 候选和 sham seeds，不直接对盲集调参。
- [ ] 在隔离目录构建 candidate expert shard（或最小 donor overlay）；逐张量 shape、type、expert ID、index 与校验 hash 对齐。未改张量逐字节相同。
- [ ] 执行 tiny synthetic w4/iq dequant oracle，gate/up 拼接顺序、down 行距、非有限值、最后一组边界以及 kernel selftest，拒绝错误 dtype/容量。
- [ ] 验证 native decode/verify/prefill 的数值稳定、无 CUDA graph stale pointer、allocator ledger 预算符合。同一候选 plain/spec 对齐，不通过时回滚。
- [ ] 在公开 exact pilot + 新 F2 blind 套件上比较 A/B/C/Sham；若 C 没有优于相同预算的 sham，说明敏感度准则无效；禁止仅凭训练集改善继续。
- [ ] 通过后开展真实模型端到端：DFlash2 接受 token/round、TTFT/ITL、200K 容量与并发、xhigh 任务质量和秒/成功任务。
- [ ] 产物保存候选 assignment JSON、tensor hash、预算前后、误差 proxy、盲集结果；Feature Flag/配置显式选择新 candidate，默认 A，禁止隐式替换。

**拟定 GO 门槛（仅新实验建议，不覆盖台账既有门槛）：** B_bytes≤B0，实际 GPU 峰值不增加超过预冻结测量容差；F2 off 新盲集方向一致且目标恢复≥5pp，配对 CI 证明正向（pilot 只用于估计，确认样本量先计算）；其他重要领域及真实 xhigh 的质量非劣效；不得降低现有上下文合同。性能以实际 same config A/B 为准：模型时间 P95≤A×1.03（若有已通过的更严门径遵循更严者），seconds/success 不能恶化；若质量改善明显但性能超门，需要独立决策，不自动通过。

## 10. 实验 QM04：冻结编码的尺度校准，与 Refract/Magnitude 合并

本路线不是新的重复项目。此前 Refract route-conditioned quant 与 Magnitude Elastic 已提出固定编码尺度优化，复用已有探索方案、代码及数据契约。

设块原始高位权重 w、固定解码码字 u、可调真实合法尺度 d；按任务相关激活协方差或其对角近似 H，最小化 (w−du)^T H(w−du)。若 u^THu>0，连续最优 d*=max(0,u^THw/(u^THu))；但现有 IQ 格式 d 是合法 FP16 或具体 packed scale 编码，必须用 actual decoder 对 d* 邻近合法码（以及原 d）逐个测量，不能凭连续公式修改非法数值。

- [ ] 继承 RF01–03/ME03 的已有工作；冻结 codes/signs/subscales/shape，逐块只允许明确约定 scale field 改变。
- [ ] 同一输入、同一 H 比较 RTN/global moment 和 route-conditioned moment；down 使用实际量化上游输出；低频回退或收缩，拒绝 0/NaN/Inf。
- [ ] CPU 小块验证原始 d 永远是候选；按实际合法格式解码后选择误差不高于原 d 的值。对随机同幅度 scale perturbation 作 sham，避免代理评分过拟合。
- [ ] A、C（仅精度分配）、S（仅 scale）、C+S 四臂完整对照，独立 calibration/validation；不要先选最优组合再临时汇报因此的质量收益。
- [ ] 单独报告 payload 字节和 native kernel 路径，保持旧 code/shape 的运行耗时不应因 scale 变化而显著变化；若改变稀疏分数或生成 token 数，按真实任务记账。

该路线在相同显存下改善质量优先于编写全新 Trellis kernel。若确认分配/校准结合有效，形成一份共享 manifest 与 scale 工具链，避免多份实验各自重复同一路线。

## 11. 实验 QM05：PLE 精度单独归因及主机带宽优化

**新增佐证（较公正的同格式配对）：** [BobClawblaw FITQ2 3bpw mixed](https://huggingface.co/BobClawblaw/Qwen4-35B-A3B-FITQ2-3bpw-mixed/tree/6bd092c260e875d0952fc18733cf4b1ffda35d5d) 对 [3bpw iOS](https://huggingface.co/BobClawblaw/Qwen4-35B-A3B-FITQ2-3bpw-iOS/tree/34236f6e0710a23bcc2d1bbefc32f6dca4ee9aaf)，[作者卡](https://huggingface.co/BobClawblaw/Qwen4-35B-A3B-FITQ2-3bpw-iOS) 描述 decoder/head/expert 保留，BF16 PLE 换为 scaled FP8 并去除未使用 MTP 张量。固定榜单数据：

|  | mixed | iOS |
|---|---:|---:|
| GPU 权重 GiB | 14.409 | 14.409 |
| Host offload GiB | 38.148 | 19.074 |
| Macro KL | .086597 | .086887 |
| Agent 域 Fidelity | 75.65% | 75.59% |

这说明同一 FITQ2 版本在参考 text scoring 下，主机内存可下降约一半、Macro KL 仅增加 0.000290（相对 +0.335%）。是很有价值的「隔离 PLE」线索，但模型卡描述不是两版所有 tensor 逐位哈希验证；MTP、native PLE 输入和实际 runtime 的差异仍需核实。绝不是所有 PLE 均可无损量化的证明，更不能由此保证 EXLR8 FP8 PLE 的效果。

**优先最小实验：**

- [ ] 找到现有生产 PLE 精确文件、revision、row format、scale 数值、完整 shape/hash；不要从榜单 Host 数字推导本机 PLE 格式。
- [ ] 对新候选同一 decoder/expert/head、仅 PLE BF16→现有支持的 FP8/Q8（分别明确定义编码）构建 paired arm；首先验证行 ID、哈希映射、layer 对齐、stride、scale 广播、归一化和重复 token 行。
- [ ] 采样 CPU 参考与 actual PLE reader 输出（随机、热、冷、重复、最大 ID、边界）；比较 reconstruction 和最终 logits。
- [ ] 在 F2 近似名、代码标识符、xhigh、长上下文 8/32/128/200K 分开报告。若内存显著下降但 F2 等尾风险恶化，保留高精度 PLE 或局部热/敏感部分高精度，必须有实测依据，不能按访问频率自动认定不重要。
- [ ] 结合 Host 62.46GiB 与 PCIe 8.1GB/s，测主机 PLE 读表 p50/p95、RSS/PSS、fault、H2D bytes 和 CPU 饱和；不引入新的热路径 CPU 大量计算，不以 SSD 流量掩盖 GPU 指标。
- [ ] 将 PLE 单独报告，专家分配组对照保持 PLE identical；若 PLE/量化改变整个模型 identity，prefix cache/草稿与旧会话隔离。

收益界限：38→19 GiB Host 节省约19 GiB 可为其他进程/实验留容量，不释放原本不驻 VRAM 的 PLE 显存，也不直接翻倍 decode。是否减少真实随机读字节和 IO 等待须分别验证。若现有 PLE 已经为相当精度且没有质量/带宽瓶颈，不再重复压 PLE。

## 12. 实验 QM06：EXLR8/FITQ2/UTQ 外部参考与可选 SM89 适配

仅在 QM00–05 表明确有质量差距、原 IQ 模式难以恢复时启动较重的格式工程。这是可分离的技术储备，不干扰当期修复。

### 12.1 外部参考测试顺序

| 候选 | 固定 HF revision | 最小工作 |
|---|---|---|
| [EXLR8 v3 24g](https://huggingface.co/kindlingai/Qwen4-35B-A3B-exlr8-k2-k3-k4/tree/05f3b69a6f4b5f8b6a36c4aa1f6a45463507e9ac) | 05f3b69a | 读取 v3-24g manifest，枚举实际各层/投影精度、PLE profile |
| [FITQ2 3.75](https://huggingface.co/Morrowmake/Qwen4-35B-A3B-FITQ2-3.75bpw/tree/e488cb384df66b5a567642190ca0c00642d93127) | e488cb38 | 相同公开 teacher 对照，确认格式文件 runtime |
| [FITQ2 K3.5](https://huggingface.co/wrldsuksgo2mars/Qwen4-35B-A3B-FITQ2-K3.5/tree/7d4ab381d9967bb8944490ca83b31b3d14d2faa7) | 7d4ab381 | Host 较低的独立参照 |
| [UTQ 4.0](https://huggingface.co/swbiggart/Qwen4-35B-A3B-UTQ-4.0bpw-19G/tree/37618526d8239a04cf694217390ee74a758ab280) | 37618526 | 复用已有 UTQ 计划，不重开后端 |
| [UD-Q3_K_XL](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/3260a77d6f04ad2a5b227b1915b6a1d148140fad) | 3260a77d | GGUF 参考 runtime，逐类型检查能否原生加载 |

需要下载超过 30 GiB 的模型、安装、GPU 实验及任何生产动作前，遵守台账 AGENTS.md 与用户最新授权。不要一次性下载全部候选或创建多套驻留装载；单卡串行，尽量先做 manifest/header/抽样块。

外部参考（Tessera/Tesserax 或实际 FITQ2 runtime）需锁定运行库、驱动/SM89 支持、精确量化文件及实际部署配置；仅有 Apple Metal、SM120、Hopper 或 CPU 参考结果永远不当作 4090 本地 speed。不同 runtime 质量差异需对同一 token 序列和相同 logit 口径，否则只比较任务层结果。

### 12.2 如果决定研究真正 per-expert heterogeneous dtype

第一阶段不在生产路径改 expert allocator。设计独立 bank manifest：

- weight_bank key = model revision + layer_id + projection + expert_id + codec_id + codebook/scale ABI + weight hash；
- 每个 bank 记录 row stride、offset、aligned payload、shape，按 codec 分桶。gate/up 若不同格式，要明确共享输入、输出顺序和 SwiGLU 同一语义；现有堆叠 kernel 不可直接消费。
- kernel dispatch 由组内 code type 决定，不允许同一个同质 grouped kernel 按假 stride 读取异质数据。先 CPU decoder oracle，再 SM89 单 expert GEMV、同格式 batch、异质 batch、实际 MoE top-8 调度。
- 可考虑只新增少量高位/低位 bank（2–3 桶）而非每 expert 任意组合。测分桶增加 launch/同步、scatter/gather、scratch、内存碎片和多会话重用损失。现有 IQ_MRX 及 grouped selftest 的 32/40/64 槽覆盖要保留。
- 对 multirow verify，保持每个 row 的 expert ID、route weight、token/slot 回写映射；不得为减少读权重改变路由相加顺序或输出精度而未经过质量门。新增格式涉及原生 FP4 指令时 Ada 必须使用合适的软件 decode/INT/Tensor Core 路径，不能借 SM120 benchmark 估算。

最小阶段门：

- [ ] CPU 确认不同 Trellis width 的 codebook/scale/input rotation、行序、padding，抽样解码匹配参考；变更 codebook 必须更新 codec identity。
- [ ] 小矩阵 oracle，测试 1/8/32/64 expert slots，低频/高频分桶、异常精度布局、混合 gate/up、down。reference tolerance 预先规定，先失败后实现。
- [ ] SM89 microbench B1/B4/B8/多 slot，测真实 DRAM bytes、register spill、launch、L2 reuse（不将 synthetic kernel 指标当整模）。
- [ ] 同权重单格式与异格式的实际估算和 measured roofline，端到端 token/round 和 seconds/success。
- [ ] 只有相对当时最佳 C/S 在同预算下仍有独立质量改善、且 throughput/部署合同通过，才写整模 migration plan。不为 1–3% 不确定收益付出多周后端工程。

## 13. 实验 QM07：真实工作负载门控、性能和回滚

本模块不以 QuantMark 排名为准入条件。先看当前服务基线是否通过 v523 相关质量验收；新量化研究单独冻结 base，绝不混入尚未上线的修复。用户最新授权决定是否开 GPU 实验，本文只提供设计。

### 13.1 分阶段 A/B 实验矩阵

| 阶段 | 数据、参数 | 预算与指标 |
|---|---|---|
| Q-golden | 合成小模型/量化块、冻结短 prefix | 全词表、坐标、shape、非有限、decoder parity |
| Q-public | public fast_core 小集→210 docs | η=KL_B/KL_A，per-domain、CVaR、hard flips；配对 CI |
| Q-risk | 旧 F2 192 仅复现 + 新盲对照，off 与 xhigh 分开 | 首错误位置、成对图/实体正确率；目标恢复≥5pp |
| Q-long | 8K/32K/128K/200K；固定前缀、位置、工具和问题 | KV/索引、读取、长期质量、NEEDLE/近似名称 |
| Q-draft | 同候选 plain vs DFlash2 T3；greedy 与采样分别执行 | 已接受 tokens/round、verify ms、真实速度与输出一致契约 |
| Q-concurrency | 主 200K + 2×8K、2×32K；容量边界可选更长子会话 | 主恢复、TTFT/ITL P95、aggregate goodput、物理 pool/排队 |
| Q-task | 完整冻结 taskbench 55 题×预注册重复数，以及 held-out xhigh 工具任务 | 通过率置信区间、工具/模型耗时、超时、seconds/success |
| Q-replay | 固定工作量 ABBA：A1 B1 B2 A2；各自独立重启实验服务 | 模型性能、缓存、时限、SSE 连续性及版本状态 |

对任务运行的两种分母：模型时间/成功任务与全部尝试 wall time/成功任务（失败、超时都计入分子），不能选择性删除失败。把 high 和 xhigh 单列；paired seed 同场交错，default seed 另一个实验，按题分组 bootstrap，避免 v523 不同窗口默认 seed 导致难解释的分差。禁止把固定 token 回放近似一致推理为 free-running 任务能力等价。

### 13.2 验收门槛预注册

- **正确性**：格式/shape/hash/IDs 全一致，新路径 selftest、GPU regression、v523 涉及 VMM、queue、commit、timeouts/rollback 的合同全通过。同一权重和条件的 greedy spec/plain 按合同一致。
- **质量**：主终点 F2 off 新盲数据目标改善 ≥5pp 且正向置信区间；同时 xhigh 任务总体成功率非劣效下限不低于 A−3pp（研究提议，执行前根据现有合同冻结更严标准）；重要任务族和工具结构无明显退化。均值 KL 降低只能作为辅助证据。
- **统计**：历史 192 题 F2 已知结果用于诊断和 pilot，不反复用来宣称泛化；用 pilot 估计配对 discordance 后计算独立样本数。粗略二项配对 NI：n≈(z_0.95+z_0.8)^2×discordance/δ²；例如 discordance=10%、δ=3pp，约 688 独立对；5% 约 344。按任务族聚类需增加样本。此为量级估计不是预定充分样本；设计使用确切区间/模拟功效，预注册停止，不逐次偷看 p 值。
- **资源**：实验组 expert bytes≤A，200K 上下文 + 2 短子会话满足生产合同，不因显存不足自动缩短、不允许探针假就绪。真实 peak、物理 page reserve/map、资源回收、driver guard 通过。主机不 swap。
- **性能**：fixed replay 模型时长比遵循 ledger AGENTS.md 的同版 0.99–1.01 自检，候选质量改进允许多小成本需预冻结。建议候选 P95 模型时延≤A×1.03，真实每成功任务耗时不增加；若同时宣称加速，要求配对秒/成功任务比上限≤0.90，而非只靠短文本 tok/s。
- **稳定性**：capacity fault、取消、重新入队、park/resume、prefill yield、合批 verify rollback、DFlash2 commitment 全部保持正确；候选模型标识变化后必须清理/隔离旧 cache state。
- **停止**：连续两轮有证据支持的修正仍失败，按台账记 FAIL/NO_BENEFIT/DEFERRED，不放宽阈值或重新选择更简单的题。

### 13.3 回滚与上线

新权重为新路径/新 manifest，生产配置仍指向原版，默认 feature flag OFF / 原有 preset。不得覆盖原 shards、改变 driver、drop cache、改 power/clock、systemd、生产请求日志访问策略或用户服务。停启及下载等操作按最新授权，台账 [AGENTS.md](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/AGENTS.md) 要求 >30 GiB 新文件、root、额外停服及部署另外审批。

候选准备后，以独立副本启动；确认实际运行 identity、量化 hash、driver fingerprint、service recoverability。切换必须显式批准，保留原 binary、原模型 manifest、原 preset、连接端口、reader ABI 和健康检查。出现质量/性能 gate fail、OOM、invalid KV、graph 错误，停止候选并恢复原版；检查无需重新计算的生产会话是否因模型身份变化而被安全隔离，旧状态不得跨 checkpoint 复用。禁止直接在生产试验错误注入。v523 的 drain marker 仅在对应已验证候选版本启用，不假设生产原版具备同功能。

## 14. 任务排期与分派（可单独并行的准备工作）

| 任务 | 优先级 | CPU/GPU | 依赖 | 交付 | 预估工程时间 |
|---|---|---|---|---|---|
| QM00 | P0 | CPU | 无 | pack identity、score oracle、口径合同 | 0.5–1 日 |
| QM01 | P0 | GPU+CPU | QM00 | 本机 exact baseline 与 tail-risk receipt | 1–2 日 |
| QM02 | P1 | GPU+CPU | QM01 | 敏感层/投影归因 | 2–4 日 |
| QM03 | P1 | CPU 构造+GPU | QM02 | 等字节混精度候选 | 2–5 日 |
| QM04 | P1 | CPU+GPU | QM00/02；复用已建尺度工具 | scale 校准及 2×2 结果 | 2–4 日 |
| QM05 | P1 | CPU+GPU | QM01 | PLE 独立影响与 Host 预算 | 1–3 日 |
| QM06 | P2 | CPU 先；GPU 后 | QM03/04 的结论 | 外部参考与条件性 SM89 spike | 参考 2–3 日；后端另估 |
| QM07 | P0 最终门禁 | GPU | 已过候选门 | 盲任务、吞吐和回滚回执 | 取决于预注册样本量 |

各项工作时间只是工程估算，真实 GPU 受运行权限、权重下载、功效和资源窗口约束。CPU 方面可并发：一位 Agent 负责教师包 ABI/oracle，一位负责 tensor budget/manifest 与 CPU decoder，一位独立准备 blind F2/实际任务协议、收据规范。候选实施后另设 reviewer，不共享测试盲集答案给校准 Agent。所有 GPU 试验必须在同一张 4090 串行，不让多个 Agent 各开一个服务竞争显存。

第一轮先完成 QM00+QM01 公共 fast_core pilot，再决定是否扩大 score pack 与启动 QM02。不要一上来做 8 套格式移植。与当前 v523 P2/P3 的部署验收独立安排，避免阻塞正在进行的计划。

## 15. 源码、证据和交付模板

所有实验 receipt 必须包含：

- engine commit、ledger commit、quantmark commit、teacher/pack/model/adapter revision 与实际 tensor hash。
- 全部配置（reasoning effort、采样、量化、draft、KV、Swift、batch、context、cache 初始状态）、机器/driver/SM、实际内存。
- 预注册样本索引、mask、seed、arm 顺序、排除样本（明确失败）、分组/bootstrap、软件依赖、完整命令与产物。
- 精确分数与 lower bound 不混合。public-only 与榜单 verified full 不混合，native vs reference 与 weight-only 不混合。
- 完整报告包括「事实／推断／待验证」和「GO / FAIL / NO_BENEFIT / DEFERRED / BLOCKED」；正式台账按既有状态枚举写 PASS/FAIL 等，不发明生产状态。
- 若需要改进源代码，单独 worktree、TDD、每个 commit 一个可归因变化，代码评审与当前 ledger 证据链保持一致。未授权不提交、不开 PR、不推权重。

关键链接：

1. [QuantMark 实时榜单](https://kindlingai.github.io/quantmark/models/qwen4/) 与 [机读 API](https://kindlingai.github.io/quantmark/api/v1/models/qwen4.json)。
2. [固定 JSON](https://github.com/kindlingai/quantmark/blob/4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c/site/api/v1/models/qwen4.json)、[规范](https://github.com/kindlingai/quantmark/blob/4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c/SPEC.md)、[README](https://github.com/kindlingai/quantmark/blob/4c0eb5bd4247c3eed0cd2a291dd20ab8fd767f4c/README.md)。
3. [公开教师 pack](https://huggingface.co/datasets/kindlingai/quantmark-teacher-packs/tree/781d799f26aba164aababdcda6a6e329a08e7dfd/qwen4)、[full_standard manifest](https://huggingface.co/datasets/kindlingai/quantmark-teacher-packs/blob/781d799f26aba164aababdcda6a6e329a08e7dfd/qwen4/full_standard/manifest.json)。
4. [EXLR8 24g manifest](https://huggingface.co/kindlingai/Qwen4-35B-A3B-exlr8-k2-k3-k4/blob/05f3b69a6f4b5f8b6a36c4aa1f6a45463507e9ac/manifests/exlr8-manifest-v3-24g.json)；[EXLR8 32g manifest](https://huggingface.co/kindlingai/Qwen4-35B-A3B-exlr8-k2-k3-k4/blob/05f3b69a6f4b5f8b6a36c4aa1f6a45463507e9ac/manifests/exlr8-manifest-v3-32g.json)。
5. [本地 expert loader](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/weights.rs#L363-L395)、[离线 GPU CLI](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/cli/src/qwen4.rs)、[服务 API](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/docs/serving/openai_compatible_server.md)。
6. [台账任务](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/docs/07_tasks.md)、[F2 归因](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/tools/q4/results/q4_qattr_20261225/README.md)、[P2/P3 验收](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/tools/q4/results/q4_p23_20261226/README.md)、[执行合同](https://github.com/lkyprogramer/CodexGame/blob/13a21e3260a0677029fbbab1b5de01c92f5dfca6/ledger/AGENTS.md)。
7. [Refract route-conditioned quant](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/convert.zig#L3456-L3587)、[Magnitude kernel 参考](https://github.com/magnitudedev/magnitude/blob/8b6591442db6e67d87e57b5a942e85048f3dd058/inference/engine/kernels/kernels/cuda/lib/core/rht.cuh)、[UTQ](https://github.com/swbiggart/utq)。

## 16. 未来与原生循环模型 Inkling 的关联（技术储备）

此方法也适用于 Inkling 的 C32 项目，但必须独立研究而不是把 Qwen4 权重/协议移植进去。固定 R2/R3 的 cache writer/reader、每 pass 独立状态、controller delta 的身份。量化同一共享 expert bank 时，统计每个 loop-pass 的 route-conditional activation，构造 H_g=Σ_pass α_pass H_g,pass；α 基于服务的实际调用份额和目标质量，不能把第一次 loop 的统计代表全部 pass。对 R2 与 R3 分别测 exact KL、paired task、跨 pass 状态语义和草稿一致性，避免用 BF16 teacher 的不同循环深度来同时改变 teacher 与量化（C32 已有 teacher depth×loss 析因研究）。该分支只有在 Qwen4 主线工具稳定、Inkling 单独项目启用后推进；复用 score/oracle 设计，不新立重复后端。

## 17. 最终结论

QuantMark 为量化质量提供了可以跨同一教师、同一输入比较的参考；真正的工程机会不是追逐榜单 24GB 冠军，而是把它转化为你自己的精细量化诊断与分配反馈。

**先做 QM00–QM03：** 用真实 A 获取本地分布基线，从 F2 近似名称错误定位敏感组，利用现有 IQ kernel 的分层 gate/up & down 类型分配在等字节约束下修复；合并既有 scale 校准路径并独立隔离 PLE。EXLR8 v3 24g 与 FITQ2 3.75 用作高价值对照，而非要求立刻迁移。只有确定现有编码无法在预算内达到目标，才研究 per-expert Trellis 计算后端。

这条路线的最终目标是提高 **单位显存的真实任务完成能力**，不是生成一次更漂亮的 KL 数字。任何候选都必须以 SM89 实测、200K 多会话合同、xhigh 成功率及实际秒/成功任务为决策依据。未通过门禁不部署。
