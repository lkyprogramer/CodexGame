# LastKV × Inkling / Qwen4：SM89 跨层与跨循环 KV 共享探索方案

**版本**：v1.0 · 2026-12-30  
**目的**：后续研究执行与独立审计交接，非生产改造批准书。  
**研究对象**：RTX 4090 24 GiB（Ada SM89）、64 GB 主机内存、Inkling-2-Mini 原生 R3 循环、Qwen4-35B-A3B 现有 GSQ-RCO 混合精度 + Swift + FP8 KV + DFlash2。  
**审计方式**：三路独立 Astra 6.2 Max 调研（论文及权重、运行时源码、现有引擎及台账），综合交叉核对。本文只整理已有审计证据和拟议实验，未运行 GPU 测试、未下载全量模型、未修改生产。所有新增阈值是建议研究合同，不代表已有测试通过。

---

## 0. 执行摘要

### 0.1 真正值得探索的三件事

| ID | 技术 | 对当前项目的实际价值 | 优先级 | 何时启动 |
|---|---|---|---|---|
| LK-01 | KV 共享的因果可见性与所有权规则 | 为跨循环共享提供可严格验证的基础；已有 R4-B 设计可借鉴，不需要立即跑训练 | P0（CPU/offline） | Inkling prefix 验收后，或不占 GPU 的独立准备 |
| LK-02 | 冻结原生 R3 模型，训练轻量的跨循环 KV 读取器 | 在不减少循环次数的前提下，试图修复早期 pass 读取最终 pass 历史 KV 的表征不匹配。8→4 global slots 具有约 1.6 GiB/200K 原始容量潜力 | P1（探索主线） | R4-B 具备可修复信号、容量有实际价值、当前 Inkling 路线达到前置门 |
| LK-03 | 真正共享物理分配的 KV 存储 + 事务化短历史 | 将质量研究成功转化为显存和多会话容量收益，防止只做逻辑别名或错误复用尚未提交的草稿状态 | P1（条件） | LK-02 通过质量门后 |
| LK-04 | LastKV-Qwen4-Preview 作为独立正对照 | 已公开训练过的、真实大模型跨层共享实现，可验证思路及算法细节；不是直接替换现有混合量化模型 | P2（技术储备） | 具备可复现的权重对照、独立预算及新研究窗口 |

核心观点：**LastKV 的新价值不是简单地删掉各层 KV，而是使不同读取层学习同一历史记忆空间中的读法，同时靠本层短窗口保持局部信息和因果边界。** 这恰好针对 Inkling 此前 R2/R3 缓存复用和跨 pass 读取失配的问题，但它尚未证明 Inkling 的训练能够成功。

建议研究的第一目标是 R3 维持完整 48 visits、global slots 从八个减到四个，保留独立近端 KV、各 visit 的卷积/局部状态及原生生成语义。不要把减少 KV 和减少 loop 次数同时做。前者成功不等于后者成功。

### 0.2 对当前工作优先级的影响

最新核对的 4090-report 为 **v3.0.546**，Qwen4 既定 M4b/QX1/QX2 队列收尾，研究资源转向 Inkling prefix parity → Thinkingless ABBA → multirow expert verify → loop。LastKV 只作为后续独立技术储备纳入，不开启新的 Qwen4 性能项目，不更改现行量化或服务配置。

Inkling 当前任务实测 47/55 成功、434.5 wall s/success、373.2 model-request s/success；Qwen4 对照 92/110、85.5 wall s/success、38.4 model-request s/success。两者是不同模型，不应只比 tok/s。Inkling 的首要瓶颈仍是整段任务耗时、输出长度、prefix 重算和 verify；仅省显存不会自动弥补差距。现有探索的首三轮中止规则（超过 Qwen4 两倍 model s/success 且没有更高成功率）仍有效；参照当时 Qwen4 38.4 秒为 76.8 秒门槛。Prefix 优化预计值不是实测；待 GPU parity 完成再重建真实基线。

## 1. 证据版本、边界与环境

| 对象 | 固定版本 | 用途 |
|---|---|---|
| LastKV 新版源码 | [16481546c8b85acbe2e6f663ad0b69990330e0e4](https://github.com/Zefan-Cai/LastKV/tree/16481546c8b85acbe2e6f663ad0b69990330e0e4) | 2026-12-30 新公开仓库；新历史初始提交 dd67890eaf3875bac361d2b0a53b2f0030a97cb2 |
| 技术博客 | [Last Layer KV Cache is All You Need](https://zefancai.com/en/blog/lastkv/) | 新版模型方法与作者性能表 |
| HF 模型 | [LastKV-Qwen4-Preview @ d48c500c8eb7e7bc4a8b2279c2d87c054223d569](https://huggingface.co/ZefanCai/LastKV-Qwen4-Preview/tree/d48c500c8eb7e7bc4a8b2279c2d87c054223d569) | 训练后模型与配置 |
| 官方 Qwen4 基座 | [c93e56b88723044caa5fb44d752795e41f7a0cc8](https://huggingface.co/Qwen/Qwen4-35B-A3B/tree/c93e56b88723044caa5fb44d752795e41f7a0cc8) | 权重差异基准 |
| HF collection | [LastKV](https://huggingface.co/collections/ZefanCai/lastkv) | Qwen4、H3/video、两项 3D NVS，共四套；没有 Inkling 权重 |
| 用户引擎 main | [f2c4427d8aa8443ec83c6bda3c558836932d2991](https://github.com/lkyprogramer/inkling-4090-engine/tree/f2c4427d8aa8443ec83c6bda3c558836932d2991) | 现有主线证据 |
| 用户 Inkling prefix 分支 | [c5b464c9aaa270a26cef6b1a81e3057130e8ce08](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08) | Inkling visit 与 state 证据（以链接完整 SHA 为准） |
| 实验台账 | [v3.0.546 @ 47e5124406a909cac5eaf8a1c16d58898d6b9e48](https://github.com/lkyprogramer/CodexGame/tree/47e5124406a909cac5eaf8a1c16d58898d6b9e48/ledger) | 冻结实验历史，执行前需重新记录 HEAD 和部署 SHA |

> 旧 LastKV 论文项目页：[research/lastkv](https://zefancai.com/research/lastkv/)。旧仓库快照 cbc0bf674 无法通过当前 API 重新取到，不能声称已得到完整 commit diff。历史数据只用于与先前审计对照，新发布机制以固定新源码和 HF 配置为准。

硬件约束：RTX 4090 Ada 24 GB，Xeon Silver 4216 / 64 GB，PCIe Gen3×16，实测 pinned H2D ~8.1 GB/s。不能将 H100 WGMMA 或 H200/Blackwell 结果直接折算。质量优先，现有 204,800 context、xhigh、历史推理保留、工具请求/Responses/Chat 行为契约均不得因研究悄悄变化。任何显存预算都要按实际 GPU 总量、分配峰值和部署规则核实，不套用固定 4 GiB 余量；必须保有运行时安全余量并通过真实并发测试。

## 2. LastKV 是如何做到的

### 2.1 从各层独立写读到共享远端记忆

传统 decoder 中每层（或循环的每一 visit）对历史 token 生成自己的 K/V。对于 token t：

- 独立 KV：第 l 层查询 Q_l(t)，读取自身 K_l(i)、V_l(i)，i≤t。
- LastKV：每个共享消费者仍保有自身近端 KV 和必要 sink，但远处历史改为读取某个 donor layer 的 K_d(i)、V_d(i)。
- 布局、位置编码、因果可见性和读取投影都需匹配。不同层的隐空间不是同一坐标系：未经训练直接把指针换过去，不能推定输出不变。

新版 Qwen4 不是把所有层都替换为最后一层，也不是无损 KV 量化。它的 40 层含 30 个 GDN 和 10 个 QSA 层，donor 为 L27，九个读者 L3/7/11/15/19/23/31/35/39。配置使用 sliding_1c、chunk=2048、sink=1024，保留各层自己的 indexer。L27 不是物理最后一层 L39。这是针对混合架构优化过的具体实现。

[配置源码](https://huggingface.co/ZefanCai/LastKV-Qwen4-Preview/blob/d48c500c8eb7e7bc4a8b2279c2d87c054223d569/config.json)。新版关闭旧 previous-chunk alpha 混合；不要将老论文的叙述直接套用。它改用双子空间 Q/O 变换及 rank-128 动态残差，让读者学习映射 donor 的历史；相关变换不是每个 token 都存一份额外 KV。QSA 依靠每层独立索引选择历史位置，存储共享不意味着指数扫描消失。GDN recurrence、sink、index、草稿缓存和运行时 workspace 都不是被共享消除的九份全量 KV。

### 2.2 三个真正重要的源码机制

**A. 因果屏障，尤其 donor 在消费者之后。**  
[QSA Triton L247–269](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/ops/paged/qwen4_qsa_triton.py#L247-L269) 与 [L326–352](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/ops/paged/qwen4_qsa_triton.py#L326-L352)：对于本次 batch/chunk 已开始但 donor 尚未完整写入的 token，强制读本层 KV；近端和 sink 使用自己的写入。对于已经结束且可合法读取的 donor 历史，才切换共享远端 KV。这个规则避免前层偷看后层当前 token 的未来计算。

**B. 保留短窗口和 APC（自动前缀缓存）正确性。**  
[vLLM overlay qsa.py L1202–1240](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/integrations/vllm/qwen4_overlay/models/qwen4_exp/nvidia/qsa.py#L1202-L1240) 使用 SlidingWindowManager 和 APC-safe 窗口 C+max(C,blocksize)，当 C=2048、blocksize≤C 时为 4096；sink 另计，还存在 in-flight scratch。消费者要保存自己的短历史，不能只保留共享物理页。批调度也必须尊重切块范围。若草稿 verify 多 token 跨边界，使用独立事务或切分，不得从未来 donor 读取。

**C. 教师/学生共用权重的训练思路。**  
[qwen4_lastkv_modes.py L4452–4529](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/models/qwen4_lastkv_modes.py#L4452-L4529)：FullKV teacher 与 sharing student 切换模式，采用 top-k distillation / OPD，并在特定条件下共享 prefix。teacher 与 student 共用底层权重，不需要再放一份完整模型权重，但仍要为激活、两种模式状态、梯度和 optimizer 准备显存；不是免费训练。它提供了设计样例，而非 Inkling 可直接执行的训练器。

另可核对 [L2347–2357](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/models/qwen4_lastkv_modes.py#L2347-L2357) 与 [L2391–2417](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/models/qwen4_lastkv_modes.py#L2391-L2417) 的 own pooled index history。Inkling 没有完全相同的 QSA indexer/层结构，需按原生 visit 语义实现。

### 2.3 权重是真正改变过的，不是仅加一枚 adapter

新版 Preview 的 33 个 BF16 主权重分片合计 113,646,722,552 B（105.84 GiB）；FP32 sidecar lastkv_alphas.safetensors 为 156,913,460 B（149.64 MiB）。HF 总参数约 56.823B，包括文本主干、PLE/n-gram 和 MTP，不可将其解读为模型从35B增到57B的新增参数。与官方基座对比：前10个分片（38,400,879,680B）LFS oid 相同，其余23分片不同。这是文件级证据，不能说其中每个 tensor 都改变。

[export_vllm.py L41–90](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/models/qwen4/export_vllm.py#L41-L90) 把 blend_params 写入 FP32 sidecar，另一些训练后的参数写回 BF16 主分片；[merge.py](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/models/qwen4/merge.py) 含 nullspace grafting/EMA 合并逻辑。作者称训练消耗小于原预训练算力 0.1%，但没有可核实绝对 GPU-hours、训练 token 数及单卡 4090 预算。

**迁移含义**：不能把这 150 MiB sidecar 直接贴到用户 GSQ-RCO+Swift，更不能借用 LastKV 的性能和质量结论。要用新版权重，至少需要 safetensor tensor 级清单、权重变化分析、与原版匹配的量化、架构实现及独立质量测试。本文主线不依赖下载这一百多 GiB 文件。

## 3. 外部性能和质量：哪些成立，哪些尚未证明

| 上下文 | 作者博客 FullKV | LastKV | 总吞吐比值 |
|---|---:|---:|---:|
| 128K | B12 / 1138.9 tok/s | B52 / 2470.2 tok/s | 2.17× |
| 256K | B6 / 739.7 tok/s | B34 / 1881.9 tok/s | 2.54× |
| 512K | B3 / 444.5 tok/s | B20 / 1296.8 tok/s | 2.92× |
| 1M | B1 / 185.5 tok/s | B11 / 833.2 tok/s | 4.49× |

作者测试单 H100 80GB、FP8 权重、TP1、稳态不同 batch 的 aggregate throughput，博客给 gpu_util=.94。HF 模型卡另一组 128K B12→B44 为1136→2067.2，256K B6→B30 为732.7→1646.3。二者必须保留不同表格口径，不能强行合并。

[bench_llm_vlm_vllm.py L47–136](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/benchmarks/bench_llm_vlm_vllm.py#L47-L136) 使用合成不同 token 序列，关闭 prefix caching，greedy、ignore EOS，等待稳态，默认 40 steps/warm6、gpu_util .92。新仓库的七份公开结果 JSON 为 video/3D 范围，没有相应 LLM per-request 原始结果。故真实 4090 的 TTFT、单流速度、xhigh 工具任务质量与吞吐均未被外部表格证明。博客也强调单流主要受益为显存，而非时间。H100 all-heads WGMMA 路径见 [L2155–2169](https://github.com/Zefan-Cai/LastKV/blob/16481546c8b85acbe2e6f663ad0b69990330e0e4/lastkv/ops/paged/qwen4_qsa_triton.py#L2155-L2169)；SM89 不能直接使用该指令。

作者公开质量（非本项目复验）：

| 评估 | 原始 → LastKV | 含义 |
|---|---|---|
| 16项均值 | 64.9→62.0 | 相对保持95.5%，绝非逐 token 无损 |
| SWE-Pro 1M 选取51题 | 33→32 | 子集，非全集 |
| LongBench-v2 | 保持约83% | 长程任务明显可能损失 |
| OfficeQA-Pro / ZeroBench | 88.2% / 87.5% 相对保持 | 不同任务退化程度不同 |
| RULER 32–128K | 95.1→94.3 | 较小但存在差距 |
| RULER 256K / 512K | 91.7→87.5 / 89.6→86.5 | 不能仅看平均 |
| 1M Core-5 | 99.4→98.8 | Core-5 不是完整1M任务质量 |

旧研究还表明受训练的反馈结构比无训练 final-only 更有潜力（124M RULER 17.52 vs 9.43），新项目页 124M 对照 Transformer 16.52→20.05、8B matched continued-pretraining 17任务均值46.21→48.62、HumanEval36.46→50.30。不同训练设置和模型规模不能相互代替。对本项目的价值应当是**训练后共享读者实验**，而非把外部平均分当作现有引擎的非劣效性证据。


## 4. 与自研引擎和已有实验逐项对位

### 4.1 Qwen4 与 Inkling 是两个不同共享问题

| 维度 | LastKV-Qwen4 | 本引擎 Qwen4 | 本引擎 Inkling R3 |
|---|---|---|---|
| 共享轴 | 不同物理层、跨历史 chunk | 10 个 QSA cache slots，现为独立 FP8 | 相同物理层的不同循环 visit，8 个 global slots |
| 计算 | 30 GDN 保持，QSA 读取共享远端 | GDN+QSA+PLE，GSQ-RCO/Swift | 原生循环 visits48，另有40 local visits |
| 写历史 | donor 写一次，consumer 写近端 | 独立 QSA K/V，封组 index 独立 | 每一 visit 写自己的状态、global K/V、local/conv |
| 训练 | 已训练读取变换且修改主模型部分参数 | 现役模型不能无训练换读者 | 可冻结共享 trunk，训练读者；尚无有效结果 |
| 草稿 | 作者吞吐不是当前 DFlash2 测试 | DFlash2、ngram 路径及提交/回滚 | DFlash2/DSpark 与 native R3 语义 |
| 当前工作 | 外部研究 | 已有队列收尾 | prefix→Thinkingless→multirow verify→loop，优先 |

本引擎固定源码 [visits.rs L176–192](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling/visits.rs#L176-L192) 和 [kernels/src/inkling.rs L207–215](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels/src/inkling.rs#L207-L215) 是 native R3 的 visit/cache slot 和 kernel 接口证据。执行者先从源码导出完整 visit→physical layer→pass→global/local→state slot 映射表，必须由测试生成，不能凭名称推导。

### 4.2 防重复探索对照

| 台账/实验 | 原本假设与结果 | 本方案如何继承而不是重做 |
|---|---|---|
| [R4-B](https://github.com/lkyprogramer/CodexGame/blob/47e5124406a909cac5eaf8a1c16d58898d6b9e48/ledger/research/20261130/loop.md#L129-L146) | 已计划 global 8→4；早期 pass 的物理层11/17 读取最后 pass 的远端历史，保留本 visit 近端；donors physical5、11R3、17R3、23；R4 的任务门未运行 | 直接以这个精确映射为 B arm，不另起同名共享方案。新增量是训练读者 C arm，在同样容量和同样 writer 下改变 reader |
| R17 A1 | R2 prefill 的 K/V **和卷积 state** 克隆给 R3；8K/32K/130944 KL=.0280/.0621/.0636，对应门≤.0061/.0050/.0057，失败 | 不采用 R2 写 R3 及混合状态克隆，也不从这次试验推导训练读者必然失败 |
| T61 | 跨 pass 候选位置选择，3% 每轮速度门，DEFER | 不把 index 选位或纯速度收益重新包装成共享 KV |
| C32 | 减少循环/训练控制器，早期单 token 指标好不代表真实任务；整题曾7/48、442s，对照原生R3 48/48、143s | 保留三轮计算，不训练 controller/专家；单 token、teacher forcing 只是早期诊断，必须通过自由生成和真实工具 |
| Prefix cache 当前分支 | 4×206 MiB pinned host state checkpoint，2048-token boundary；CI 568 tests 通过，GPU parity NOT_RUN | 这是历史复用和状态缓存，不是 GPU 独立 global KV 物理容量压缩；先验收，之后验证共享身份、序列、轮次、安全性 |
| A4/JU07/JU08/N2 | 训练/容量线有已记录的前置质量、实际容量需求和 LPW H1 条件 | 检查旧任务依赖；条件不满足不得抢现有窗口。LK-02 应挂到旧 R4 研究线的扩展，不重编号掩盖历史 |

尤其要区分：**R17 改变 writer depth/state，本方案固定 writer 的原生 R3 语义，只试图学习不同 visit 如何读取它的历史。** 在 A/B/C 对照中的 R3 visit 数、MoE 路由结构、模型量化、解码设置及采样口径全都固定。

## 5. 4090 显存收益的可复算预算

下列均是存储算式上限，不是实际 GPU 最终空闲内存、吞吐或已达成的并发数。使用 MiB=2²⁰ B，GiB=2³⁰ B；T=204,800 tokens 是当前本地验收口径，不对齐营销 200K 的十进制。

### 5.1 Qwen4：新方案作为容量参照

基线 QSA cache 10 slots，其 FP8 K/V 原始存储 2000 MiB、scale 31.25 MiB、sealed FP32 index 250 MiB，合计2281.25 MiB。每 slot/token 的 K/V+scale 由这些实测布局折算为1040 B。若采用新版 LastKV 的 1 donor 与 9 own short histories，假设 consumer per slot 4096 hot +1024 sink，仍留 250 MiB 独立 index：

- donor = 204800 ×1040 /2²⁰ = 203.125 MiB；
- consumer = 9×5120×1040 /2²⁰ =45.703 MiB；
- 总计 = 498.828 MiB；
- 代数差额 =1782.422 MiB ≈1.74 GiB/会话（77.9% 的所列 QSA cache 字节，**非整个模型显存**）。

Sidecar 若按原始 FP32 另存 149.64 MiB 是一次性共享参数开销，不应乘会话数。真实实现还需 in-flight KV、读者 workspace、page 对齐、索引池、GDN state、草稿缓存、CUDA graph allocations 等，未计入。不能从 1.74 GiB 结论推出 2×、3× Decode。三路长上下文的理论容量可观，但当前调度、TTFT、质量限制仍独立存在。Qwen4 留作参照，不新增速度项目。

### 5.2 Inkling：原生 global cache 的主线预算

原生 FP8 K/V 与 FP32 scale，8个 heads ×128 head dim、K/V 各一份；每 global slot/token = 2×(8×128 + 8×4)=2112 B。只计算 global 原始存储。对于 n 个原始 global slots、d 个完整 donor、n-d 个近端 W：

**M(T,d,W) = [d×T + (8−d)×min(W,T)]×2112/2²⁰ MiB。**

| T | baseline 8 slots | 8→4（不含短历史） | 8→4 原始可省 | 示例 W=1024 时实际该部分可省 |
|---:|---:|---:|---:|---:|
| 8192 | 132 MiB | 66 MiB | 66 MiB | 57.75 MiB |
| 32768 | 528 MiB | 264 MiB | 264 MiB | 255.75 MiB |
| 131072 | 2112 MiB | 1056 MiB |1056 MiB|1047.75 MiB|
| 204800 |3300 MiB|1650 MiB|1650 MiB|1641.75 MiB|

W=1024 只用于举例，不是要求改动原生窗口；必须从 R4-B 约定、真实 KV 语义和 verify span 决定。原历史计划 W={1,8,16} 属特定 A4/varloop 实验口径，不要混同为1024 token 或 Qwen LastKV 的2048 chunk。8→2、8→1 在 T=204800 的不含短历史差额分别2475、2887.5 MiB；跨物理层变化更大，仅将来另行立项，不纳入本轮。

如果有两/三个真正共存的长 session，原始节省量理论可近似按各自历史长度求和，而共享模型读取器只记一次；必须验证 resident allocation 确实缩小、近端环/事务 shadow 不会抵消节省。明确区分：
- 托管 checkpoint 的 CPU pinned bytes ≠ GPU KV bytes；
- 旧 full KV buffer 仍分配而只改变 pointer ≠ 节省；
- 虚拟地址范围/预留 ≠ 已提交物理显存；
- 同一 session 跨 pass 共享 ≠ 跨 session 共享 token 历史。

性能上界按实际 profiling 分解：若 attention K/V 读取流量本身占 end-to-end 份额 f，且真实减少比例 r，理想加速 A≤1/(1−f×r)，前提是其它工作不变且共享确实提高缓存命中或减少实际传输。不同 visit 即使指向同一 donor，也可能重复读取相同历史，不保证 r=50%。加入投影成本、近端选择与内存同步后可能无 speedup。应把主要收益合同设为容量/多会话有效吞吐，单流不退化，而不是承诺 tok/s 翻倍。

## 6. 目标架构设计：训练共享读者，而不是打乱原生写入

### 6.1 A/B/C 架构

- **A / native**：R3 48 visits，各 global slot 独立 K/V，现有 local/conv state 保持，全部现有生产/研究路径原样；唯一正式对照。
- **B / R4-B**：沿旧 R4-B 物理层11/17 的早期 visits，切分远端和近端；共享远端 donor、独立 hot KV，原生 R3 writer；不训练。用于量化 baseline 共享造成的损失；如果已有合格 receipt，复用。
- **C / R4-B + Reader Adapter**：B 的相同 donor 选择、state layout、W、位置、容量、量化和 R3 visits；唯一变化为读者特定的轻量变换。建议从恒等初始的 per-head Q/O scale/bias 或低秩残差开始；逐步考察 rank 4/8/16，而非直接复制作者128。先 Q 变换、后 O，远端分支才启用；近端维持原始 K/V。donor writer 永远冻结，不把 teacher KV 当成 student 的线上历史。

设远端读者使用 Q_l^far = Q_l + B_l(A_l Q_l)，其中 B_l 初始化为零，A_l 可初始化小随机。远端 V 的映射可在 attention 聚合后通过线性 O correction 表示，但近端/远端 score 必须一起归一化（softmax 同一个 denominator）。若对输出单独变换，需保留远端和近端的部分加权和/归一化后合并，不得将两段各自 softmax 结果直接相加。完整公式：

- 对合法历史 i，s_i=q^near·k_l(i)/sqrt(d)（near）或 q^far·k_d(i)/sqrt(d)（far）；
- m=max(s_i)，Z=Σ_i exp(s_i−m)；
- u_near=Σ_near exp(s_i−m)v_l(i)，u_far=Σ_far exp(s_i−m)v_d(i)；
- y=(u_near + T_l(u_far))/Z，T_l 先取线性恒等，若使用 bias 或非线性要另外论证正确归一化语义；
- RoPE position、head/group mapping、scale、window mask 必须与实际 Inkling attention 定义一致。上述是研究候选，不声称与 LastKV/Qwen4 训练公式逐项相同。

### 6.2 物理与逻辑状态契约

建议在研究分支内声明如下结构（概念接口，执行前与源码实际类型对齐，不假定存在这些字段）：
- VisitPlan{visit_id, physical_layer, pass, reader_slot, donor_slot, own_window, kv_format}；编译时/加载时校验合法映射。
- ReadPlan{session_id, epoch, sequence_pos, commit_len, transaction_id, donor_committed_len, own_valid_range, sink, policy_hash}；明确哪些位置可访问。
- SlotLease{session_identity, model_fingerprint, adapter_hash, dtype, position_policy, owner_visit, generation, refcount}；每次读页验证身份，逻辑共享引用计数和物理分配。
- VerifyTxn{round_id, base_state_identity, committed_before, candidate_span, shadow_own, shadow_donor, accepted_len}；原子提交前不得把候选历史暴露给其它请求/轮次。拒绝、部分接受、cancel、异常后显式恢复。

因果规则采用保守 **donor-only-if-committed-and-already-available**：
1. 第 i 个历史位置先判断 session/epoch/model/adapter 是否相同。
2. 对于 early pass 中尚未完成 donor visit 的 token，始终读本 visit 的 own KV；同 token final-pass KV 不允许回流到早期 pass。
3. 对于已完成的历史 token，还需满足距离 W、sink 规则、allocator page/scale 的完整性。
4. 同一个多 token prefill/verify in-flight span 若超过 safe own window，先分割成小块，或使用本状态独立 scratch；不能为了提高宽度放松因果遮罩。
5. 一旦 reader policy、adapter 或模型改变，旧 prefix/parked state 身份失效；不会混用不同模型或布局。两会话即使 token 字节相同，也不得直接引用对方 donor state，除非未来单独证明共享 prefix 完全不可变且身份一致（不属于本轮）。

**重要区分**：训练头的变化使 C 与 A 不必 bit-exact；但同一个 C 模型、同一个初始状态、相同 greedy 输入的 plain vs verify 逐 token 比对、状态提交/回滚仍必须遵守现有精确合同。采样路径要求固定随机状态 replay 以及算法分布正确性，不能将温度0的一致性当成完整保证。

### 6.3 与 DFlash2、多 session 和 prefix 的集成

DFlash2 草稿不能提前读取未来共享 donor。建议先 plain 模式验证 A/B/C，再启用冻结的现有草稿配置，分别记录 proposal time、verify time、accepted length、reject ratio、accept0、round count、rollback bytes。模型变化使现有草稿接受率可能变差，即使主模型任务成功率相近，也可能在 wall s/success 上倒退；必须独立记录。禁止直接使用 teacher 的 KV 或额外缓存做假加速。

别名只针对同 session 的历史，跨 session 首尾可观测的 main/child 必须按原实现独立维护 cache identity。Prefix checkpoint 保存当前合法的 visit layout 与 adapter version，重放时验证边界；处理 2048 checkpoint 前/后、被压缩上下文、重复 tool history、cancel/restart。现有 parked-state 恢复只是 host checkpoint；不把其成功当成 GPU global slot 共享正确性的证明。

## 7. 独立工作包：执行步骤、交付和门控

> 所有文件名中新建部分为建议研究产物，不表示当前仓库已存在。代码改动属于后续经批准执行的独立 worktree；本文不创建 PR、不更改台账或启动服务。所有工作包一开始是 NOT_RUN。优先完成 LK-00–02 的 CPU/现有 receipt 检查，再按 gate 解锁 GPU。

### LK-00｜冻结真实基线与研究预算（P0，0.5天 CPU）

- [ ] 重新记录 engine、prefix 分支、ledger、部署 binary/config、model tensor manifest、draft SHA、CUDA/driver、GPU/host、当前 service 状态；若与本报告快照不同，先 review 差异。
- [ ] 从 v3.0.546 后台账搜索 R4/R17/A4/T61/JU07/JU08/N2/C32/Thinkingless/prefix，逐项记录 DONE/FAIL/DEFER/NOT_RUN 和已有 receipt；以已有 R4-B 为命名和对照。
- [ ] 输出 native visit 映射、8 global slots、40 local visits、卷积/attention state/scale、真实 token W 及 allocations；检查 loader tensor 类型，不凭 GGUF 标签推导运行时表示。
- [ ] 建立独立目录，例如 ledger/research/lastkv-inkling/，先仅本地计划；生成 baseline_manifest.json、historical_dedup.md 和 hardware_budget.json。实验脚本禁止读保留的私密生产请求正文；用已批准、脱敏或合成的测试集及公开 benchmark。
- [ ] 核对 prefix parity、Thinkingless ABBA、multirow verify 和用户认可的 loop 排期，若未达到，完成 CPU 项后停在 WAIT_DEPENDENCY。

输出：固定快照 + 核心基准 + 依赖检查。门槛：原生 R3 baseline 的所有设定与原记录一致；无法复现既有结果时先解决基线问题，不提交相对收益。

### LK-01｜CPU 参考读者和状态预言机（P0，1–2天 CPU）

建议新增 tools/lastkv/reference_reader.py、test_reader.py、plan_manifest.json。输入模拟层数组、commit history、pass/slot map 和有效位置，输出合法 donor/own source 与 attention_reference（float64/float32 可选）。

- [ ] 写最小反例：early pass 查询 current token，此时 final-pass donor 有特意填充的 poison 值；断言不得访问 poison。
- [ ] 构造单 token、多 token（verify width 1/2/4/8）、chunk 边界 W−1/W/W+1、sink 和 max context，覆盖 in-flight span≤W 与>W。
- [ ] 对 A 独立 cache 与 B sharing reference 分别实现高精度 mask/softmax，C 身份 adapter 必须等于 B reference；加近/远端合并非线性与 bias 反例。
- [ ] 构造 epoch、slot generation、model/adapter hash 不匹配及跨 session token 数相同的记录；拒绝所有 stale lease，并输出可解释错误。
- [ ] 构造 accept0/部分/全、cancel/retry、allocator reset、跨 checkpoint 回放；比较 committed bytes、可见 token 集与序列位置。
- [ ] 故意删除因果判断/复用旧 donor/提前 commit 位置/分段 softmax 归一化，确保每一个错误实现能被测试抓到；不接受仅跑正确路径的假通过。
- [ ] 导出 tests.json、CPU reference hashes、正/负例覆盖表，并记录测试命令、seed、git SHA。

门槛：正例全部通过、对各故障注入的负例全部检测。数学高精度 oracle 对小 fixture 数值误差建议 ≤1e-6（FP32 vs FP64 单独说明），不将此门直接用作量化模型 KL 门。


### LK-02｜A/B 可修复性诊断与训练数据准备（P1，1–2天，条件式 GPU）

前置：LK-00/01 完成、现有 R4/A4/JU 门检查通过，且用户批准新独立 GPU 窗口。若相同快照同配置已跑过 B，复用 receipt 而不是重跑。

- [ ] 建立 A native R3 与 B R4-B 的等长、同 seed、同输入、同采样、同宽度 matched runs。先 8K/32K，之后 128K/204800，先 greedy plain。
- [ ] 在两个 early-pass consumer 及对应 donor 的多个层/heads/位置，上报 reader query/attention output 差、远近 token attention mass、远端排名重合、对最终 logits 的 KL、top1 agreement；固定已完成历史，不用 R2 donor 或 teacher 的 state 混入 B。
- [ ] 做局部 causal ablation：只切换一个 reader 的远端读法，测修复 A own KV 可恢复多少输出/任务损失；若两处 reader 损失不可分辨，记录交互。禁止将恢复 own KV 的性能冒充共享容量。
- [ ] 为每个样本生成原生 A 的 teacher 预测分布、标签、逐 chunk 的 commit identity、远端检索目标。按题族/仓库/来源切分 train/dev/sealed confirm，不按近邻窗口随即拆分。真实工具 replay 的仓库、相似名表、长任务不得因 teacher target 生成而混入训练。
- [ ] 每个 dev/confirm trace 的来源、prompt hash、模型 SHA、position、tokenizer hash 与 mask 记录到 manifest。32K/128K/200K 需包含同名/近似标识符，多跳引用、跨文件工具调用、长 prefix 重入，不能只用重复 needle 或简单复制。
- [ ] 在完全相同的 B 容量下，计算 A/B 差值是否集中在读者投影可修复的任务/位置；如果主要是无法辨认的错写/状态污染，回 LK-01 首先修因果和状态；如果已确认 B 满足质量合同，可直接转 LK-04 allocation，不强行训练。

门槛：B 的早期质量偏差必须被量化、可归因且具备可学习信号；若 native A 无法通过基线复验、B 显著失败且轻量读者无法恢复，或并无显存/并发需求，则停在 NO_GO / DEFER（保留已产生的参考结果）。

### LK-03｜轻量 Reader Adapter 训练（核心 P1，2–5天估计，分步批准）

**训练设计**：freeze trunk、experts、router、donor K/V writer、全体卷积与局部循环 state、原生 controller、LM head。仅选 early readers 专属参数；不能将物理层共享投影整体更新，否则改变其他 pass 和 writer。先支持 per-head diagonal scale 或低秩 ΔQ，必要再加 ΔO。rank 网格 4/8/16、小预算；不要默认 rank128。参数预算用实际 D/H 计算：一个 d_in→d_out rank-r 适配器 r(d_in+d_out) 参数；若 Q/O 两头、每 visit 独立则逐项求和。实际 optimizer、激活、跨设备传输、teacher cache、量化解码成本经测量再定，不按完整 BF16 权重能装进 4090 来估计。CPU/小 chunk cache + gradient checkpointing 是候选，不允许影响真实 A/B 语义。

推荐最小消融：
| Arm | Writer | Reader | 容量 | 训练 |
|---|---|---|---|---|
| A | R3 native | own full KV | 8 slots | 无 |
| B | R3 native | R4-B fixed W | 4 full+4 short | 无 |
| C0 | 同B | identity adapter | 同B | 0 step；与B等价 |
| C1 | 同B | ΔQ diagonal / rank4 | 同B | teacher loss |
| C2 | 同B | ΔQ rank8、可附ΔO | 同B | matched corpus & budget |
| C3 | 同B | 最优小头 | 同B | student-generated prefix OPD |
| Cneg | 同B | 同参数数目但打乱读者关联 | 同B | negative control，小规模诊断 |

损失：KL(P_A || P_C) 在 teacher/student **各自合法历史**上，同 token、同 prefix 的配对目标；lambda 选择在 validation 上冻结。可加 attention-output residual MSE/CE，必须单独消融，不能将多个损失同时改掉仍声称由 reader 导致。若 top-k 蒸馏，保存 teacher 尾质量 p_tail，明确估计或聚合尾桶；不能像之前 C32 那样把 top64 重新归一化后忽略尾质量并直接比较全词表 denominator。离线计算完整分布的小校验集，监测 KL、top1、target logp、p_tail。自由生成采用 A teacher 对 C 自己生成的前缀重新评分；不能让 student 沿 teacher KV 生成或凭借答案泄漏。

- [ ] 首先保存 C0，验证相对 B 无差异、可禁用回 B；adapter tensor allowlist 与 SHA inventory，训练前后比对非 allowlist 参数 byte hash。
- [ ] 单 consumer / 单层 / rank4 试跑，固定输入、seed、batch 及优化步数；记录 peak VRAM、host RAM、step wall time，确认 optimizer 不重复更新共享物理层。
- [ ] 只在低成本 dev 显示明确恢复时扩大到两个 consumer；最少三随机种子；用 paired bootstrap 或事前约定的配对区间而非挑 best seed。
- [ ] 对 rank4/8/16 只挑一条候选进入长历史和 OPD；使用 dev 固定 best checkpoint，confirm 只开一次（若再迭代，需新的 sealed confirm）。
- [ ] 第一阶段 teacher-forced 小窗口达到门后，测试 chunk 化真实生成，延长到 8K/32K/128K/204800；比较 teacher independent history、student own history 的偏差曲线。
- [ ] 输出训练 artifact manifest、optimizer config、dataset hash、三seed结果和资源收据，adapter header 固化 donor map、W、量化类型、基座/Swift/Thinkingless SHA（如果使用后者需另建 A/B，不能跨模型混淆）。

早期 Go 条件（建议，不替代旧合同）：定义 g=metric_A−metric_B（越大越好），若 g>0，C 恢复比例=(metric_C−metric_B)/g；在预定义综合诊断集恢复≥70% 且无严重长上下文/工具类别恶化才值得扩大。对越低越好的 KL 等反向定义。恢复比例只是筛选，正式部署需第8节严格 non-inferiority。若 g 小（A/B 基本相等）不应使用比值放大噪声。

### LK-04｜真正的 SM89 物理共享和 kernel 适配（P1，3–6天估计，质量门之后）

优先复用现有 FP8 K/V 读取、指针布局和 SM89 解码 kernel，新增明确 plan/near+far 索引；不要移植 H100 WGMMA。从两段 CPU/简单 GPU reference 到融合 kernel 逐级对齐。建议在独立模块内增加 global history plan + own ring，而不是首轮直接重写 allocator/全部循环引擎。现有 visit 映射入口及 inkling kernel registry 见第4节链接；检查实际代码之后将文件列表、函数签名和 ABI 细化成 PR 级计划。

- [ ] 先实现 B 的物理 layout，以 feature flag 隔离（例如研究配置 INKLING_LASTKV_MODE=off|r4b|trained，此处仅建议名称，未存在）。默认 off，不允许 adapter/config 不匹配时 silent fallback 混用状态。
- [ ] 增加 donor 完整历史与 own ring 的真实分配表；释放被替换的独立 full KV，保留 local、conv、draft；在 init、prefill、decode、park/restore、reject/fallback 后分别采样显存。比对 allocated/resident/reserved/peak，不能只测启动值。
- [ ] 构造每 slot/token 独立随机 sentinel，覆盖 FP8 byte/scale 组合、head indexing、page base offset、尾页、RoPE position、W 跨越以及跨 visit 的 read plan。先高精度 CPU reference，后 SM89 单 kernel。
- [ ] 在现有 attention 归约顺序能保持的地方用相同实现，若新 fused kernel 变更算术顺序，报告误差和 KL，不声称 bit-exact。明确 near/far 合并数值稳定性。
- [ ] 训练 variant 的 adapter 只在远端路径启用；核对 rank weight buffer 所有权、图捕获是否稳定、state snapshot 和 commit/rollback；同一个 arena 中无 use-after-free/双重释放。
- [ ] 微基准 T={8K,32K,128K,204800}，width={1,2,4,8}，batch/slot={1,2,3}（先逐个 fit check），记录 bytes read、可用的时间线、kernel count、prepare step、SM89 kernel 时间并与原 kernel 按同 shape 对比。
- [ ] 完整 A/B/C 模型 ABBA；profile 单独测，不将 profiler overhead 与真实 wall 比较。量化参数固定，DFlash2 先 off→on。测 accepted length 和 verify cost；不能通过缩短输出或隐藏失败取得速度优势。
- [ ] 保留 one-switch rollback：先排空研究请求、释放 donor layout 及 graph、清掉研究 prefix 状态、重新 init native layout；必要使用独立进程或重启研究实例。不要在活跃 slot 上热切换。

Go 的容量门（建议）：204800 单 session，8→4 raw global 理论1641.75 MiB（W=1024示例），实际整卡同峰值节省建议至少 1.25 GiB 且没有其它不可控 arena 增长；若实际 W 不同，至少达按真实 W 计算的 raw savings 的75%，同时以更严格者为准（不足对实际并发无价值则停止）。相同 C 算法的 plain vs verify exact gate 必须通过。单流 wall/model time 建议不劣于 baseline 5%，且质量与接受率满足第8节；节省 VRAM 不强制等于单流吞吐提升。

### LK-05｜多会话容量与真实任务验证（P1，2–4天估计）

前置 LK-04 契约完成，复用现有调度/TaskBench 实际工作负载。先从一长一短、再主会话+两个短子代理、三路长会话仅在 fit 后执行。不能使用仅排队成功/模拟请求交错代替实际 GPU 并行证据。

- [ ] 单流8K/32K/128K/204800固定 decode token count；TTFT、prefill、plain ms/token、verify ms/round、accepted outputs/round、P50/P95 inter-token gap、wall 和 model seconds/success。
- [ ] 1×196K主会话 + 2×8–32K 子会话，分别冷 prefill / warm prefix / resume，记录各 session 实际 resident ranges、排队、线程重叠、GPU rows per round、主会话最长 pause 和子任务完成时间。对比原生 A 在相同 arrival trace 的表现。
- [ ] 若 capacity 足够，2×128K、3×128K、3×170K 进行容量探索；不得擅自将 OOM 转成缩短 context 的“通过”。记录所有 admitted、queued、dropped、cancelled 和超时；所有已开始的请求纳入 tail stats，避免旧 M0 提前结束统计偏差。
- [ ] 固定时钟到达 synthetic replay + 等任务闭环真实 Pi/Codex，区分冷启动、缓存复用、主/子请求、工具等待；分别保存时序。缓存命中率用实际复用 token，而非 prompt length min 估计。
- [ ] 仅当 B/C 真实容许更多同时 resident 的有用会话、质量可接受，将容量收益转化为 aggregate goodput（成功任务/s、token/s 同时报告）和 session latency。用与 A 相同 offered load 及固定总 time 窗口比较；记录不同 B 的外部式容量极限比较另表。

退出：即使质量、容量通过，若端到端 agent 成功任务并未提升或用户常用场景绝大多数为单 session、对照可容纳相同请求，则以技术储备完成，不要求生产启用。

### LK-06｜LastKV-Qwen4-Preview 独立权重正对照（P2，备用）

这一工作包不在现有 Qwen4 排期中，只在单独批准后开启。优先低成本验证资产和模型契约，不先下载113 GB 或修改服务。

- [ ] 使用 HF 的固定 revision 和 safetensor header/range 清点 tensor name、shape、dtype、offset、LFS/hash；构建 base vs LastKV 的 tensor/分片变化表。分片 hash 相同可跳过；不把变化分片全部归类为 adapter。
- [ ] 对可验证的变化部分，区别 sidecar、merged weights、QSA/index/GDN、PLE 和 MTP。明确哪些必须同一版训练权重；没有匹配量化产物前不做完整 4090 benchmark。
- [ ] 在有合法足够磁盘/训练资源的独立环境，先参考作者 pinned vLLM overlay 运行（需要核实上游兼容 commit、基准版本、下载成本）；固定 Docker digest、源码 hash。overlay 文件覆盖须在隔离环境且验证旧文件，不能直接修改生产安装。
- [ ] 如获得同一套权重匹配的 GSQ-RCO/FP8 KV 或可兼容的量化，建立 A=原始基座同量化同 overlay、B=LastKV 权重同量化及架构、C=必要时原 FP16/FP8 参考。只在可比条件报告内存、质量和实际吞吐。
- [ ] SM89 路径先功能正确，再调 kernel；受 SM90 特性限制时保留参考实现。无可比权重、无法 fit 或成本过高时明确 DEFER，不能用 H100 的表格顶替。
- [ ] 从真实 Qwen4 正对照仅提炼 causal rule/learned projection/slot manager，不对 Inkling 直接继承模型评分。当前现役 GSQ-RCO+Swift 不变。

## 8. 完整验收矩阵：质量是前置，不为容量牺牲实际使用

| 类别 | 必须检查 | 建议测量范围 |
|---|---|---|
| 因果 | early pass 当前/未来 token、远端 donor 不可见、sink/短历史 | W−1/W/W+1、跨 chunk/页、一/多 token |
| 状态 | accept0/partial/all、reject/cancel/retry、epoch、park/restore、prefix boundary、cache stale/poison | width1/2/4/8、重复重入、两会话隔离 |
| 数值 | 相同 candidate plain vs verify、CPU oracle、RoPE+scale、错页 | greedy token exact + committed state oracle；采样 RNG replay/分布检查 |
| 基础能力 | A/B/C 同问题、固定生成设置、教师/学生各自历史 | arithmetic/multi-hop/state/near-name/检索/长上下文 |
| 自由生成 | 整题完成、正确答案、代码测试、工具正确率 | TaskBench55×3，若区间不清晰×5；真实 agent suite 另分层 |
| 工具协议 | Chat/Responses，严格 JSON，工具参数、历史 reasoning replay、工具错误恢复 | Pi/Codex真实流程，xhigh 不变 |
| 速度 | TTFT、P50/P95/最大 pause、goodput、model & wall s/success | 同一固定 arrival trace 与 ABBA，无 profiler/有 profiler分别测 |
| 资源 | actual memory per slot、peak、host pinned、SSD、OOM/fallback、GPU rows | 单流、2/3长会话与主+2短会话 |

**质量判定合同建议**（执行前冻结，不事后挑门）：
1. 优先复用 AGENTS.md 既有 bitwise ABBA、small numerical real2、behavior-change real3 及 self-ratio0.99–1.01。不同分类不能混用。本文的共享读者是行为变化，所以真实任务 real3/额外 sealed confirm 必须执行。
2. LK-01/LK-04 的状态/事务/跨会话 correctness 零容忍。相同 candidate plain/verify greedy 输出与状态应一致；任何 stale/越界/跨 session 泄漏 → NO_GO。
3. A 对 C 的质量不能要求全 token bit-exact，但需非劣效性：建议整体 paired success rate 差值下限≥−2pp（95% paired bootstrap CI；按题或任务族聚类，多个种子不视为完全独立样本），各关键类别点估计不低于−5pp、工具语义/安全不新增严重错误。若样本不足以排除退化，结果 INCONCLUSIVE，扩样或维持储备。用户已有更严格门优先。
4. Teacher-forced KL 以 native A 对照，保留旧8K/32K/130944 门（.0061/.0050/.0057）作为参考且复核台账适用性；由于任务是不同机制，不可直接把 C 达到这些值当成通过。报告 per-position、per-pass、p50/p95 和尾部内容；真实任务才是最终安全线。
5. 真实 agent 增加的生成 token、time/success、工具错误、失败任务必须一起报告。不允许仅因成功任务的均值变快而忽略成功率降低。草稿 acceptance 下降>5% 相对或 wall slowed>5% 时暂停部署评估、先诊断；无容量实际收益则停止。
6. 128K/204800 长上下文用已批准的 QA/near-name、工具顺序与完整自由生成覆盖；近名 F2 类不能仅用 LCB/短数学平均掩盖。任务生成长度、reasoning effort、采样随机性全部固定或预先列为实验因素。
7. 所有请求计入 P95/P99、跨会话结束边界或 cancel 回执；timeout、错误、未接纳均单列。吞吐比较用相同有效任务和 offered load；slot 内存在不等于 GPU 并发，要求 token-row/round 证据。
8. 无任何生产改动；所有 offline Go 只是“可进入下一实验”。如未来确需部署，另行批准、明确回滚和保留原模型。

### 8.1 收据格式

建议每个 run 使用如下 JSON schema 的逻辑字段（字段名在执行 repo 中按已有收据约定映射）：

```json
{
  "study": "LK-05", "arm": "C1", "run_id": "unique",
  "engine_sha": "...", "ledger_sha": "...", "model_hash": "...",
  "draft_hash": "...", "reader_hash": "...", "visit_map_hash": "...",
  "kv_format": "fp8", "W_tokens": null, "context_tokens": 204800,
  "loop_visits": 48, "full_global_slots": 4,
  "seed": 0, "effort": "xhigh", "dataset_hash": "...",
  "prefill_chunk": null, "verify_width": null,
  "admitted": 0, "completed": 0, "failed": 0, "queued": 0,
  "successful_tasks": 0, "model_seconds": null, "wall_seconds": null,
  "ttft_ms": [], "all_started_max_pause_ms": [],
  "accepted_per_round": [], "gpu_rows_per_round": [],
  "kv_physical_bytes": null, "gpu_peak_used_bytes": null,
  "host_pinned_bytes": null, "rollback_exact": null,
  "config_fingerprint": "...", "gate": "NOT_RUN"
}
```

示例字段是 schema，不是生成的实测；null 与空列表必须保持 NOT_RUN 直到真实收据填充。报告基线/候选每次运行完整原始数据、脚本 hash、seed、测试失败与 rejection 原因、决策证据。汇总脚本用固定统计窗口与 paired sample IDs，专测“先结束的 session 不能截掉后续请求”的边界。

## 9. 推荐排期与停止条件

| 阶段 | 工作包 | 时间（工程估计，不含等待资源） | 完成时的实际产物 |
|---|---|---|---|
| 准备 | LK-00、LK-01 | 1.5–2.5天 CPU | 去重清单、visit/state map、因果测试、内存算式 |
| 诊断 | LK-02 | 1–2天条件式 GPU | R4-B 旧结论或 matched A/B 新收据、可训练性诊断 |
| 训练 | LK-03 | 2–5天+独立预算 | 小模型读者收据；只有通过才扩大 |
| 运行时 | LK-04 | 3–6天 | 真正精简分配及 SM89 正确性/微基准 |
| 验收 | LK-05 | 2–4天 | 真实任务 non-inferiority、并发与内存报告 |
| 正对照 | LK-06 | 另议 | 权重 diff、可比模型/reference receipt |

时间仅按工作包拆分估算；未测训练 step time、可获得 GPU 时段及权重转化成本，**不是**承诺完成时间。可以并行做 CPU 测试与资料整理，GPU 窗口严格排队；前序门失败，不进入后续昂贵阶段。当前优先级保持不变。

Go/No-go 决策树：

```
已有 Inkling prefix parity / Thinkingless / multirow / loop 排期
  └─ R4 前置与真实 capacity 需求成立?
       ├─ 否 → CPU oracle 和文档储备；不占 GPU
       └─ 是 → A native / B R4-B matched diagnostics
                ├─ B 质量已通过 → 直接测真实 allocation，避免训练
                ├─ B 有可修复差值 → C trained reader
                │    ├─ 质量 & 自身历史通过 → SM89 真共享 → 并发
                │    └─ 不通过 → 关闭该 reader 假设，保留证据
                └─ 无可修复信号 → 停止；不扩大到 8→2/1
```

长期仅在 8→4 获得质量与容量正结果后，才有理由研究不同物理层间进一步共享、可学习 donor selection、按任务/历史动态 near-window。那是新的实验问题，应作为独立设计而不是把本次失败隐藏在更复杂模型里。

## 10. 许可证与代码复用边界

- 新 LastKV repo 核心 MIT、部分 vLLM 派生 overlay/Triton paged 路径 Apache-2.0，具体文件按其 header 原样保留；HF Qwen4 Preview 模型 Apache-2.0。执行前逐文件复核 LICENSE、NOTICE、第三方内核和模板；不要以仓库主页单一标签覆盖所有文件的许可证。
- 可直接借鉴／在许可证合规下复用：CPU reference、可见性规则、page owner/short history policy、测试样例的思想；从 vLLM overlay 复制文件时遵循其实际条款和 attribution。
- 建议独立实现：Inkling visit-aware donor map、SM89 FP8 attention kernel、近远端权重训练、事务和 prefix state identity。避免复制 SM90 特化/寄存器布局和假设。
- 不把 LastKV 的发布权重、派生训练数据、用户生产日志混入研究包；生产日志一律按用户既有隐私及数据使用约束处理。

## 11. 研究成果形式、后续论文可能性

若本轮成功，最有科研意义的点是：**通过冻结 native loop MoE 的 writer/trunk，在同一物理层不同 visit 间学习远端 KV reader，从而在不减少计算深度的情况下减少 persistent 历史状态。** 与普通跨物理层 LastKV、R2→R3 错写、C32 减 loop 的问题明确区分。必须完成：
- 同容量 B/C paired ablation，证明修复来源而非额外缓存；
- 自有历史与干预控制，证明不是 teacher KV 泄漏；
- 严格对照原生 R3，提供 long-context + real agent quality 以及按 context 的容量曲线；
- 联合性能/质量/容量，报告失败任务、置信区间和限制；明确未经实测不宣称首创或可投稿；
- 查清相关共享 KV、跨 pass 读取器、native recurrent memory prior art 后再判断论文新颖性。

这比重复做一个“共享最后 pass 的 KV”的测试更具可解释性。研究失败也有价值：区分究竟是跨 pass 表征不匹配、当前 donor 写入的因果信息缺失、还是训练容量/数据不足。

## 12. 一句话执行交接

优先保住当前 Inkling 任务成功率和生产基线。在不改变 loop visits 的前提下，以旧 R4-B 为固定容量和固定 writer 的实验基础，新增轻量可训练 reader（A native、B untrained share、C trained share），先 CPU 因果与事务测试，再 matched training、真实 200K 多会话容量和质量验收。没有通过门之前，任何节省均是预算，不是部署成果。

