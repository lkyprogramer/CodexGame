# Tundra v0.3.1 × Astral：Qwen4 极限优化与 NemoChonk 95B-A7B 单 RTX 4090 异构部署融合方案

> 版本：2027-01-02 / v2.0；源证据截点：2027-01-02 03:39（UTC+8）  
> 目标：RTX4090 24GiB SM89 + Xeon Silver 4216（16C/32T）、约62.5GiB可用RAM、PCIe Gen3×16、既有 pinned H2D 约8.1GB/s。  
> **模型：未修改的 NemoChonk-Nano-95B-A7B-Preview ISTA-DASLab GSQ-RCO IQ3_XXS（3.00 bpw）优先，IQ2_S（2.75 bpw）作为容量/速度备选。文本单会话 131072–204800 总窗口，原生 MTP、精确路由 GPU 热点专家缓存、CPU RAM 异步预取、模型原生精度优先 KV。**  
> 状态：只读源码调研/工程计划。新工作包全部 NOT_RUN；不改生产部署、模型文件、现有 Qwen4/Inkling 台账、不占用4090、不自行启动训练。  
> 方法：融合前次五个 Astra 6.2 Max 的 95B 专项审计、FROST/MF/OptiQ 等字节量化报告，以及本轮两位 Astra 6.2 Max 独立源码审计（Qwen4 更新与 NemoChonk NCX）；汇总者重新比对远端三个 HEAD、旧报告、模型卡、文件大小与 SHA、实测口径。外部数值均为报告值，本机未跑本文新增实验。

## 阅读指南与本次实质变化

> **2027-01-02 更新**：NemoChonk 的执行入口已移到 [95B 部署方案 v3.0 第 0 节](NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)；本文保留作 Tundra 资料。§14 的两项 Qwen4 探索核查结论见[本目录 README](README.md)。

本版替代原 95B 接入方案 v1.0 的执行入口，保留其已经核实的模型数学、原权重合同和验收门；将 Tundra 的新证据嵌入相应 NC 工作包，而不是创建彼此重叠的第二套模型引擎。Qwen4 仍为独立主线，仅增加小范围可以证伪的探索分支（§14）。不是将 Tundra 全量移植到 Astral。

| 固定证据 | 版本与链接 |
|---|---|
| Tundra 原审计版本 | [v0.3.0 2c2b251d6cf02d5f981d0e074efbb23d77af213d](https://github.com/alesha-pro/Tundra/tree/2c2b251d6cf02d5f981d0e074efbb23d77af213d) |
| Tundra 新发布 | [v0.3.1 c45443fc4e85abad72cf1b936d838a300753f86a](https://github.com/alesha-pro/Tundra/tree/c45443fc4e85abad72cf1b936d838a300753f86a) |
| Tundra 新源码 | [main d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30](https://github.com/alesha-pro/Tundra/tree/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30)，包含发布后图缓存测试与 PR #83 |
| Astral 当前源码 | [main 7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201) |
| 最新台账 | [4090-report f8c5f3479e96fdee00cf5af91e028970e8213f35 v3.0.563](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger) |
| Tundra 增量 | [原审计至当前 main](https://github.com/alesha-pro/Tundra/compare/2c2b251d6cf02d5f981d0e074efbb23d77af213d...d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30)，18 commits ahead / 0 behind（本轮此前查询） |

2027-01-02 03:39 重新调用 GitHub compare 核实后三个远端仍等于本表的 main / ledger 固定版本，ahead/behind均为0。版本发布后的源码能力和 v0.3.1 已发布跑分分开。运行前再做一次 compare，发生新变更时更新映射，不整体重做调查。

**新增五项最有工程价值的结论：**

| 新证据 | 纳入位置 | 实施优先级 | 为何值得 |
|---|---|---|---|
| NCX 识别原版 IQ3_XXS 精确文件及混合 dtype 专家 slab | NC-00/01 §3.5/7.3/8.4 | P0 | 与既定95B目标真正同量化，增加一个同文件独立对照，并降低 loader 设计不确定性 |
| 弹性专家槽 + 按避免的暴露耗时/字节选择驻留 | NC-03 §9.5 | P0 | 直接针对 Gen3 PCIe 和长窗 scratch 特性；不同于过去只提高命中率 |
| PR #83 有界 CTA 的精确 DSA index scan | NC-04 §10.4 | P0 设计，P1 性能 | 不缩短上下文、不减少真实 key；原生路径四卡报告+12–16%，SM89 单卡要重测 |
| 选择性管理可选 CUDA graph 并 CPU 故障注入 | NC-02/08 + Q4-T02 §8.4/14 | P0 | 减少长上下文/不同 verify width 对可选图 OOM 的影响；保障已有图与状态而非声称提速 |
| FROST 专家短分组的 tile 自适应，及映射 host overflow | Q4-T01 / NC-03 §14/9.6 | P1/P2 条件 | 短组需要真实 route 统计，cold fallback 只服务95B的实际staging溢出，不改变Qwen全驻留 |

否定性结论仅作为设计边界，不立无价值的新任务：FROST3.5不是直接替换 Qwen4 GSQ-RCO 的理由；NCX DMTP5 不等官方MTP；Native MXFP4/NCX GSQ两路径不能混用；既有 L3 持久 kernel 否决不重启；不把降低模型质量、裁剪上下文或改低 effort 当作优化。

## 1. 决策摘要

**可启动落地、值得优先做，但不能把“能加载/短跑 120 tok/s”直接当作 200K 稳定生产验收。** 这个模型与用户过去尝试的 Qwen3.8-Flash-Next 一样需要异构，区别在于它最适合把 90.2B 路由专家的压缩字节放在主机内存，由 GPU 执行绝大多数热/冷计算，而不是全盘 SSD 串行读取。NemoChonk 的8层稀疏注意力相对 32 层递归 GDP，原生 FP8 K/V + 独立 indexer 本身已非常省内存；真正瓶颈是 expert traffic 与 130–200K index scan、长 prefill 以及原生 MTP 的空间/速度取舍。

建议不重写 Astral 为 llama.cpp，也不直接搬 SM120 NVFP4。先用最新 chonk.cpp 同权重黑盒验证能在用户硬件上完成 130/200K，再把正确的模型数学、CPU/GPU所有权契约与少量精确 CUDA 算子迁入自己的 Rust/CUDA runtime。使用用户拥有的充足RAM避免对Gen5 NVMe的依赖。第一阶段禁用近似路由、CPU lossy quant、压缩未验证的 KV、任何跳算；保持同权重与正确 reference 的功能等价。

| ID | 实施工作 | 核心产出 | 决策 |
|---|---|---|---|
| NC-00 | 合法权重/硬件清单+同文件外部控制 | 固定revision、hash、参考引擎短/长测试、真实显存/PCIe | P0 |
| NC-01 | NemoChonk GGUF加载、文本tokenizer和真实架构 | 40block/72子层映射、2投影专家、GDP3/DSA/wide residual | P0 |
| NC-02 | 精确SM89数值reference | CPU reference、GPU各算子/逐层、32/128/2048以上输出合同 | P0 |
| NC-03 | RAM→GPU专家缓存及异步重叠 | 固定地址slots、精确top10、known-route prefetch、事件与统计 | P0 |
| NC-04 | FP8/高精度KV、indexer、长prefill预算 | 131K/204.8K可运行、低workspace全局top2048、逐段一致 | P0 |
| NC-05 | 原生 MTP1/2/3、事务式验证 | target-first共用验证纪律，draft cache/回退，接受率及每轮成本 | P1 |
| NC-06 | 低bit KV精度tail及 CPU冷专家替代 | 只有确定内存/传输瓶颈才进入；单项A/B，质量门 | P2条件 |
| NC-07 | 多轮真实 Agent/API/生产候选 | Chat/Responses解析、单会话恢复、真实编程、长稳态和资源保护 | P0 |
| NC-08 | 性能归因与候选发布 | 同权重对比、可回滚feature flags、独立CI、开关收敛 | P0 |
| Q4-T01 | 当前 GSQ 专家分组形状诊断 | 实际路由直方图、窄 tile 条件性 A/B，不换模型 | P1 条件 |
| Q4-T02 | 可选 graph OOM 隔离与可恢复性 | CPU 故障注入、旧图保护、非OOM错误可见 | P0 独立 |

关键优先级：**先有正确 target，再上异构缓存，再扩大窗口，再MTP，最后才尝试进一步 KV 压缩**。NC-00 外部验证和 NC-01 schema、Q4-T02 CPU测试设计可并行；NC-03/04 现在增加 NCX 精确字节和 PR #83 的有界图设计，仍须等待 NC-02 正确 target。其他遵循依赖关系。NemoChonk 是独立模型profile，不能在 24GiB 同时常驻现有Qwen4满配；调用时使用经批准的独占测试窗口。正式双模型切换/常驻管理是后续独立决策。

## 2. 模型与量化的真实合同

### 2.1 原生架构：与Qwen4绝非直接替换 loader

[原模型卡](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview)、[原 params.json](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/blob/main/params.json)、[官方 vLLM 参考](https://github.com/mistral/Mistral5-NemoChonk-Preview)。95.2B总、6.7B active、context max 1048576、n4-v6约262144词表。官方硬件 H100/H200；不等于4090可直接运行原厂vLLM。正式生产 text profile先不加载 vision；未来视觉另行测试。

| 部件 | NemoChonk规格 | 迁移关注点 |
|---|---|---|
| 主干 | hidden3072，72子层标识，40执行blocks | 不能把72个编号当72层完整attention；GGUF实际 tensor 和 pattern映射 |
| mixer | GDP3（32），DSA稀疏MQA（8） | 不能直接当现有GDN/QSA执行；需独立数学、状态 |
| MoE | 28块；512 routed、top10、1 shared | 目标专家是 up/down 两投影，latent768 / FFN4096，非 Qwen gate/up/down |
| router | normalized sigmoid、score-space balancing bias、routed scale3.16 | bias用于选专家、归一化用何值必须与 reference核对；不许近似替换 |
| 路由激活 | squared ReLU + tanh clamp(scale16) | 明确运算次序、精度，不是SwiGLU |
| shortcut MoE | router/latent 接在 mixer 前的同一层输入 | **已知目标route可以和 mixer 计算重叠**，不必预测未来token |
| residual | 3路wide residual，retention init .999/maxforget .1 | state/layout不同于现有QwenHC，需单测 |
| GDP3 | 24 Q/K heads×128、24 V×64、conv4、softplus decay、mamba2 gate、3 Householder | recurrent矩形状态 FP32、conv边界、chunk/step、快照都需保真 |
| DSA | 16Q×256、1 KV×256；index4Q×128、top2048、NoPE、FP8 index/KV | 独立索引与主K/V；同一物理cell/逻辑位置；无RoPE != 随意改pos |
| MTP | 官方1层、depth3、最后target activation、MoE + DSA、自有draft索引/KV | 非DFlash2、非DSpark；需实现模型自身输入/状态，官方draft KV非FP8配置 |
| 词表/模板 | 262144，Mistral reasoning low/high/max | 用户xhigh映射max需显式、保留潜在差异；不能拿Qwen模版缓存互用 |

Qwen4既有 FP8 KV、CUDA grouped experts、state park、MTP验证纪律、session/API可复用工程思想；数学路径必须新建。模型本身参数跨72子层编号（MoE FFN可能融合进相邻mixer执行块），NC-01 从官方pattern/实际metadata生成执行计划，不硬写“每隔N层DSA”。

### 2.2 精确文件与推荐

量化发行：https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF  
固定 HF revision **e91443894077fb5c48c426c242fe05e277bf9137**，HF API 文件元数据（未下载整个35GB权重，SHA为发行方LFS值，落地时完整验算）。

| 文件后缀 | 文件 bytes | 整体GiB | 不含embedding的GPU权重GiB（卡中四舍五入）| SHA256 |
|---|---:|---:|---:|---|
| IQ3_XXS | 37,009,231,456 | 34.46753 | 32.95 | 2cf406d8e2e4d1ac09012c77a5e47a0933ff91d2a80b174dffa053b067285276 |
| IQ2_S | 34,051,706,464 | 31.71312 | 30.19 | b069ce9b8cccaf8d7fd03c632e9558d175b5d6b530da5990813cab950755816d |
| MTP-MXFP4 | 3,530,486,464 | 3.288 | 未按GPU逐tensor分解 | 4942af977da20f2b75220d138f9bbbf43196831cc9ce42111c9b803b9dc879fd |

文件全名：`NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-{IQ3_XXS|IQ2_S}.gguf`，侧车 `mtp-NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf`。模型未修改，不使用uncensored/Heretic版本做严格质量baseline。Embedding 262144×3072 BF16 = 1.5GiB，CPU按行取（非矩阵乘、与模型文件的bpw定义不同）；output独立、GPU矩阵乘。侧车、vision projector不计主模型bpw。全权重并不能全GPU常驻；异构为必要路径而非选择。

RCO按tensor分配，不是统一IQ3_XXS。模型卡的路由分配（每列28 tensor）：

| 标称文件 | up各类型 | down各类型 | output |
|---|---|---|---|
| IQ3_XXS 3.00 | IQ2_XS1、IQ2_S5、IQ3_XXS10、IQ3_S12 | IQ2_XXS2、IQ2_XS6、IQ2_S8、IQ3_XXS11、IQ3_S1 | IQ4_XS |
| IQ2_S 2.75 | IQ1_M1、IQ2_XXS1、IQ2_XS2、IQ2_S9、IQ3_XXS11、IQ3_S4 | IQ2_XXS6、IQ2_XS8、IQ2_S9、IQ3_XXS4、IQ3_S1 | IQ4_XS |

217个被搜索的非路由tensor涵盖GDP投影、共享专家和output；DSA投影、dense FFN、latent外围投影为Q8_0/BF16、norm/router等F32/BF16。具体 [tensor-allocation](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137/tensor-allocation)。因此缓存slot和kernel需要按 up/down 各自类型及shape分桶；不能将所有矩阵repack成新格式导致二次量化。

### 2.3 质量：优先3.00，2.75仅在实证有价值

同一作者high档、5项均值；数学/GPQA/LCB多个runs，TB/DeepSWE单run。不是4090 GGUF异构长窗质量，部分评测dequant后在vLLM跑。

| 版本 | AIME25 | GPQA-D | LCBv6 | TB2.1 | DeepSWE1.1 | 均值/保留率 |
|---|---:|---:|---:|---:|---:|---:|
| 原始MXFP4 |93.96|89.56|88.57|86.52|70.80|85.88/100%|
| IQ3_S 3.25 |92.71|89.39|89.14|87.64|69.91|85.76/99.9%|
| IQ3_XXS 3.0 |92.08|90.91|89.90|86.52|69.03|85.69/99.8%|
| IQ2_S 2.75 |90.21|90.07|87.81|87.64|68.14|84.77/98.7%|
| IQ2_XS 2.5 |91.67|90.74|88.00|77.53|60.18|81.62/95.0%|
| IQ2_XXS 2.25 |93.33|88.89|89.71|82.02|57.52|82.29/95.8%|

两个目标档仅差2.75GiB左右文件容量，但专家cache能多驻留，真实命中率/传播成本必须同任务测。2.5/2.25档在Agentic任务掉分明显，不作为首期上线候选。官方AA Intelligence Index v5.0.2同表：NemoChonk max 35.6、Qwen4 xhigh 24.7、Qwen3.8 Flash-Next 28.2、Inkling2 Small30.7；指标不是用户本地量化/实际仓库任务结果。NemoChonk可能作为复杂任务的高质量慢模型，Qwen4保持日常高吞吐模型，最终根据秒/成功任务和质量决策，不直接替换。

权重许可证 Mistral 5 Ecosystem Open Weight License（不是Apache/MIT）；GSQ文件遵循原模型许可。先确认本地使用、对外API/分发的条款与本项目相符，尤其不把模型制品随公开引擎仓库再分发。代码许可与权重许可分离。

## 3. 两个指定项目、同权重外部基线及可迁移方向

### 3.1 NimbleChonk：学习系统分层与正确的长窗成本，不搬其假定

main 固定 [7c01a6dd26fd4a54446f6de153fadff290ced216](https://github.com/hamb1y/nimblechonk/tree/7c01a6dd26fd4a54446f6de153fadff290ced216)。实际 main 源码 version.h 是1.2.5；README的v1.4发布实物固定 [c0575954086b4bf2b4d7353f1790237a3dba237d](https://github.com/hamb1y/nimblechonk/releases/tag/v1.4.0)，两树分叉，以下引用main为源码设计证据、release为性能来源，不混用。主路径 C++20/CUDA/NVRTC、不同CPU SIMD分派、原生MXFP4 packed专家、VRAM/RAM/SSD层次、radix会话恢复。其 native bundle 不是标准GSQ-RCO GGUF，Ada只是编译检查（两种代表kernel、多架构），sm120 RTX5070Ti端到端实测。许可证 [NOTICE](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/NOTICE#L4-L24) 自有Hamb License非OSI，不默认可复制，原ChonkStream部分另MIT；优先独立实现协议/架构，不复制受限部分。

| 同项目性能 | 硬件/条件 | 实际读法 |
|---|---|---|
| 78.0 cold →164.8/168.1 warm | v1.4 RTX5070Ti 16GB + Ryzen9900X/30GiB DDR5，45→512、3次greedy | 热缓存同输出，不是SM89 |
| Pi agent median169.9/mean168.8；1% low81.8 | 8请求、11467生成token、medium effort | 短样例，非xhigh/200K |
| 109193输入后256输出74.2/92.0，prefill3406 | 5070Ti+i7-14700、历史配置 | 真实长窗锚但非用户CPU/GPU |
| 早期213.4 math | 旧版数值修复前，短重复数学，spec | 不当当前性能 |
| 256位置量化检查 top1 100%、median KL .00034 | 特定短检验 | 不等价长窗整题/生产质量 |
| MTP | 专用裁剪草稿、B2验证、2bit192专家示例及固定32768对 | 不能当完整官方 MTP-3 |

[README/BENCHMARKS](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/BENCHMARKS.md#L20-L35)、[GPU attention](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/core/kernels/gpu/attn.h#L57-L79)、[CPU dispatch](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/core/common/cpudispatch.cpp#L26-L48)、[draft定义](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/core/spec/mtpdraft.h#L1-L40)。

其主干原生FP8每层每token K/V 516B+index132B（含该实现row scale），×8=5184 B/token，131072为648MiB、204800为1012.5MiB；未计MTP、GDP、workspace与pool对齐。它的 CPU 高速路径要求VBMI等组合，Cascade Lake Xeon4216虽有AVX512 VNNI，不等于Zen5 AVX512/VBMI，预期原分派选AVX2；上线前查CPU flags/内存NUMA，用实际指令和吞吐门验证。候选可借鉴固定专家槽、精确输入输出、统计与cache恢复、host RAM 异步管道；**先不搬 RHT4 GDP、裁剪草稿、CPU vision/head2 量化**，这些会改变数值或与本模型合同无关。

### 3.2 fast-local-nemochunk：最值得借的是 shortcut 已知路由 I/O 重叠

固定 [72b5c5d90010beac4921d4d66655f274086533ff](https://github.com/mtanski/fast-local-nemochunk/tree/72b5c5d90010beac4921d4d66655f274086533ff)，llama.cpp 80ca635e13 + chonk.cpp v1.1 的四提交栈（chonk补丁6cca8f10、fusions127a5b1c、缓存d57577a0等）。MIT；复用具体代码应保留许可声明及上游NOTICE，移植测试优先。原作者24GB RTX4090＋32GB DDR5＋Gen5 NVMe；用Q8_0-MXFP4 target、Q3Kout/Q2Kexp MTP2、q8_0 KV、-c16384，和GSQ-RCO不同。

| 公开数据 | cold | warm | 4157 in prefill | 4157→128 decode |
|---|---:|---:|---:|---:|
| stock v1.1 + MTP2 |36.3|39.0|853|30.7|
| io_uring 8G |106.89|121.83|925.2|78.94|
| 8G + S3-FIFO |103.32|119.16|926.0|87.87|
| 6G L2 |107.1|118.6|913|75.7|
| EXL3 sc3.12+MTP2 |153.5|141.6|2187|143.2|

短测51→256；长一点的是4K，而非130K。S3-FIFO一行与iouring一行MTP接受率38.7→51.2%，作者未干净分离原因，不能直接叠加增益。Exp35 MTP2曾使4K从35.13降到30.68，少1535MiB L1；MTP3相对MTP2另一次4K约−12%。WT2 PPL从6.6753→6.7217（+0.0464，约+0.70%），比较64×512切段中每段后255位置、非32K连续。核心风险：高速preset使用margin stickiness，将部分未命中的原选专家替换成近分数已驻留项，cache大小变化本身会改变输出；曾仅改变60MiB cache使PPL越过其质量门。对用户不接受这一改变。原仓库有exact preset，须实测该路径而不是用近似数据估计。

- [实际 shortcut](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/models/nemochonk.cpp#L245-L272)：同一层输入先得到 router，再异步提交所需专家读取，mixer及shared FFN与之重叠，routed expert真正消费前等待。对RAM路径用H2D完成event；不需NVMe sentinel或投机替换。
- [cache入口](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L6311-L6327)、[等待点](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L6520-L6552)、[近似路由代码](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L4767-L4918)、[Exp log](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/EXPERIMENT_LOG.md#L641-L655)。
- 对32GB RAM设计三层exclusive GPU L1→pinned RAM L2→SSD读取、S3-FIFO、io_uring及O_DIRECT预填。用户62.5GiB足以容纳整个GSQ压缩文件+运行时，优先普通完整只读RAM backing、少量 pinned staging 双/多缓冲；在冷热prefill时控制CPU内存拷贝与锁页，不将全部几十GB锁页。SSD主要储存权重/冷启动，稳态绝不靠SSD按专家读取。
- 原文独立draft预取冷专家曾导致4K −3.1%，应先保证同层已知路由预取，未来预测投机只能是后台低优先级、无副作用。
- 五个融合点 softcap+ReLU²、HC read/write、GDP gate/rollback-safe direct write只在对照数值过门后选择。外部41 case standalone harness不代表模型端到端精确或用户SM89量化合同已经通过。

最值得直接参考的是 **模型依赖图**，不是三层缓存原样复制或近似路由。第一阶段真正需要全局缓存以实现动态分配与高效 grouped kernel；若预取未命中，必须读真实专家，不能选择相似专家。

### 3.3 同权重引擎基线与对比表

直接使用GSQ-RCO量化的同卡外部锚点是 chonk.cpp v2.4.1（需固定版本和完整文件hash）：RTX4090，ISTA IQ3_XXS + 原生MXFP4 sidecar MTP-2；22.6GiB peak VRAM、33.7GiB RAM、15.6GiB expert cache，cold101.87、warm127.48、edit103.55 tok/s。未公开充分prompt长度/seed、只有少量prompt，不能承诺130/200K。-ot比较同时关闭草稿和cache，不能将速度差全归给缓存。原文 [bench](https://github.com/V3sr/chonk.cpp/blob/main/docs/benchmarks/nemochonk.md)。

| 路线 | 精度 | 适配意义 |
|---|---|---|
| chonk.cpp v2.4.1 | 同ISTA IQ3_XXS、MTP2 | NC-00 最强黑盒执行参考 |
| fast-local | Q8_0-MXFP4、量化draft、部分近似路由 | 精确shortcut overlap、缓存事务；质量数字不是GSQ |
| nimblechonk | native MXFP4/SM120、定制draft | KV成本、缓存与硬件dispatch；不作SM89对照 |
| Strata | 已识别IQ3_XXS模型、DMTP另案 | 利用历史同机Strata经验、外部对照，非直接fork替换 |
| Tundra NCX | 同文件 GSQ IQ3_XXS metadata、另有实测 IQ2_S | NC-00 新增 reference、NC-03 弹性热池；DMTP5另案 |
| Tundra native SM86 | 原生 MXFP4，非 GSQ IQ3_XXS | NC-04 图捕获 index scan、验证方法 |
| ZeroLattice | 5090/2.18bpw、自有布局 | 0 offload的26.5GiB主权重已超4090，低bit质量不同 |
| 本引擎 | 原生Qwen4/Inkling | 复用GPU/CPU工程组件、API和验收；新模型单独profile |

既有 ZeroLattice 报告的332.9 tok/s 是 GPU graph replay，1830tok/s是提示已知编辑草稿的有效生成，不是未知编程，2M的上下文状态关闭draft/shortlist。此处不使用其营销数字作预期。Strata的 DMTP 和模型原生 MTP 不可混为一谈，控制组注明草稿版本。 

### 3.4 必须补齐的源级限制和真正的精确基线

- fast-local 的历史 exact 实测 [Exp38a/b](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/EXPERIMENT_LOG.md#L203-L220)：12GiB L2，未开MTP、L1 13081MiB，短42.73/66.09、4K prefill966.8、decode56.57；MTP2、L1 11806MiB，短49.32/69.86、4K905.6/53.31。比宣传数字更适合作精确异构压力参考，但原模型格式不同，不是最终 exact preset 的同机全功能新跑分。preset仅不新增 margin 环境变量，执行时清理继承 `LLAMA_MOE_MARGIN_*`/MISS_DROP 等并遥测 substitute=drop=0。[脚本](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/scripts/run_chonk.sh#L103-L126)。
- **fast-local 的选择性流式prefill不能直接支持本IQ3_XXS**：`begin_prefill` 要求单CUDA、CPU share=0、连续两矩阵且都为GGML_TYPE_MXFP4，否则回退。[源码](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L5815-L5849)。本项目需要真正混合dtype的按专家聚合、分组搬运与不同 stride/layout，逐形状记录 fastpath/fallback，不能引用其925tok/s作为IQ预填预测。其图内lookup/fill也只在特定≤8行、pinned专家条件可用，mmap不是同一合同。
- [fast-local cache test](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/tests/test-moe-cache-ops.cpp#L612-L680) 多次同graph重放，逐项核查cache slot/map/LRU/clock等；[混合prefill、draft、shift测试](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/tests/test-moe-cache-ops.cpp#L983-L1045) logits NMSE受控，不是所有logits bit-identical。移植这种状态验证风格，并新增异步复制失效、MTP撤回、长窗索引等压力例。
- [NimbleChonk release 性能方差](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/docs/PERFORMANCE_VARIANCE.md#L5-L24) 202.23 vs 161.35是旧数学第三遍的MTP/B1，无输出hash。值得研究其[CPU/GPU同权重迁移曾漂移](https://github.com/hamb1y/nimblechonk/issues/6)：W1 activation rounding不同产生同seed输出变化，发布分支[修复提交](https://github.com/hamb1y/nimblechonk/commit/7eb6308eca967c3af77af53736e57cb4b39cd0ee)。Ada社区 [RTX4070复核](https://github.com/hamb1y/nimblechonk/issues/10) 在1024ctx、4088位置NVFP4 GDP KL=.012339/top1=95.377%，MXFP8 GDP .007746/96.526%（原生MXFP4权重+F16 KV llama reference），不是长窗、不是完全无损。证明需要测试固定route、精确rounding和跨CPU/GPU迁移，而非PPL接近就放行。
- NimbleChonk是热GPU、温RAM CPU执行、冷SSD的混合路线，[tier](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/core/tier/tier.cpp#L1844-L1869)；[有限前瞻](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/core/tier/tprov.h#L53-L79)。SSD前瞻不是RAM→GPU DMA。已在RAM时盲目前瞻可能反慢；用户CPU弱于Zen5，冷CPU计算必须另过门。
- chonk v2.4.1 launcher [654312d0192932a4abcab2043c8fa10ca48a52e4](https://github.com/V3sr/chonk.cpp/tree/654312d0192932a4abcab2043c8fa10ca48a52e4)，engine 5234e8a3778cffc64ef9724629a20f35d79430bd，llama.cpp base 80ca635e13fe0baadbb82861e5937b0400ce7ba2。 [release](https://github.com/V3sr/chonk.cpp/releases/tag/v2.4.1)。launcher `estimate_context_mib` 按index head_count估算，可能多算4查询头；[实际index reshape](https://github.com/ggml-org/llama.cpp/blob/80ca635e13fe0baadbb82861e5937b0400ce7ba2/src/models/nemochonk.cpp#L319-L347) 是单index key行。以实际pool分配作准，不靠公式调低安全余量。
- 独立长窗存在明确实测：[Strata 3090、Q4_K_M](https://github.com/Niko1221/Strata/blob/main/docs/benchmarks/2026-12-17-nemochonk-nano-95b-rtx3090-pl280w.md) commit 783a94ad7、Threadripper Pro3945WX、Gen4x16、125GiB。131072 plain prefill507.73/decode59.10，MTP2 423.02/67.03；262144 plain448.00/58.42，MTP2 393.27/53.23。每次生成128，状态重置。这是长窗原生模型可行性参考，不是4090+IQ3结果；MTP在长窗可能净负收益。

### 3.5 Tundra 深入源码审计：先分清三个执行路径

Tundra 是 Ampere-first 的 C++/CUDA 引擎，SM86 的专门实现有研究价值，但用户是 Ada SM89。仓内同时存在 Qwen FROST/native GGUF、NemoChonk native MXFP4 和 NCX packed/canonical GGUF 路径。不能把某一路径的测试、dtype、MTP或memory planner 当作另一条路径已经具备的功能。仓更有 SM120 其他模型的优化；不能凭总标题认为支持 native FP4 tensor core 的 4090。

| Tundra 路径 | 证据 | 适用性 |
|---|---|---|
| Qwen FROST | [FROST v0.3.1](https://github.com/alesha-pro/Tundra/blob/c45443fc4e85abad72cf1b936d838a300753f86a/docs/FROST.md#L119-L154)，自定义FROST编码、独立expert核 | 参考 tile 和异构路径，不置换本地 GSQ |
| Nano native | [native SM86 README](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/sm86/README.md)，原生 MXFP4 | 研究 DSA/GDP/MTP、图捕获，不直接接用户 IQ 权重 |
| Nano NCX | [GSQ loading test](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/terminal/tests/terminal/test_nemochonk_gsqrco.py#L31-L45)，[NCX pack](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_pack.cpp#L746-L797) | 与本项目同目标文件的真正有用参考 |

NCX 的终端 fixture 与 family catalog 钉住 IQ3_XXS 文件 37,009,231,456 B，SHA256 2cf406d8e2e4d1ac09012c77a5e47a0933ff91d2a80b174dffa053b067285276（[nemochonk_family.py](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/terminal/strata_control/nemochonk_family.py#L141-L147)）。它与§2的目标 file SHA 一致，尽管 upstream fixture 指向早期 HF revision 113bcf6 而本计划固定 e9144389；独立核验下载哈希后方能标为 SAME_TARGET。终端测试 [L146-L170](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/terminal/tests/terminal/test_nemochonk_gsqrco.py#L146-L170) 证明 launch plan 认识权重、DMTP和Vision参数，不证明实际推理或长上下文分数。NCX GPU路径的证据和 metadata测试要分开。

NCX pack 保留原 up/down dtype、offset、stride，在每个专家内部把两个物理不连续矩阵合成64B对齐slab；没有把原始 IQ3_XXS 再量化成统一4bit。GDP处理 [L641-L720](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_pack.cpp#L641-L720) 把 [3,24,D] 排列变换成 [24,3,D]，提取对角参数；必须用 reference fixture 保证只是布局变换，不改变 Householder 循环次序。NCX optional R4 repack 是物理重排（144B/256权重=4.5bpw），仅特定全专家驻留工作条件，可能增加约数GiB；24GiB异构场景先不启用。[IQ repack](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_iq_repack.cuh#L1-L16)、[NCX驻留检查](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L2373-L2392)。

**真实跑分重新按条件排列，而不是按 tok/s 排名。**

| 测试 | 权重/草稿 | 实填输入与硬件 | 结果 |
|---|---|---|---|
| [chonk v2.4.1](https://github.com/V3sr/chonk.cpp/blob/654312d0192932a4abcab2043c8fa10ca48a52e4/README.md#L232-L245) | IQ3_XXS+native MTP2，未剪 router | RTX4090，3/2 unseen prompts的几何均值，不含 prefill，未注明长窗 | 冷101.87、热127.48、edit103.55 tok/s，22.6GiB VRAM/33.7GiB RAM，15.6GiB热池 |
| [Tundra NCX Ada profile](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_arch.hpp#L209-L224) | IQ2_S 2.75，不是3.00 | RTX4090，PP4096，源码作者记录，9578 slots/90.5% hits | PP2672.9，GPU-copy decode90.58 vs AVX2 16线程77.22 tok/s |
| [Tundra native](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/docs/models/mistral-5-nano-95b.md#L45-L70) | 原生MXFP4，Q4 KV | RTX3090，预留262144，仅实填2048 | PP223.7、decode50.2，peak约23700MiB |
| Tundra native 多卡 | 原生MXFP4 | 4×3090，最大实填32K，8K input/65K allocated示例 | PP4641、decode222.2，非单卡长窗 |
| [Strata 独立实填长窗](https://github.com/adeism/mistral-5-nano-nemochonk-95b-rtx4090-audit/blob/12b07a841c38ef0ee2682a3d59b2ddf7056c7443/docs/engines/strata-0.2.44-gsq-rco.md) | IQ3_S 3.25+DMTP5 | 4090/13900K/128GB Gen4，120146/240707 | 113.3/120.9 tok/s；TTFT32/84.5s |

这些结果说明异构 95B 具备探索价值，尚无同用户 PCIe Gen3、同IQ3_XXS、真实130/200K、真实Agent的完整对照。NCX的 90.58 是同格式不同缓存计算路线比较；对用户的 Gen3 不保证同速度，也不以 warm 短提示替代 xhigh/max 工作。NCX源码实测记录来自作者，未独立复现。

许可证与边界：Tundra 既有 clean-room MIT 代码路线和 HF 模型卡的 Apache-2.0 标注不能替代逐文件核查，特别是新增 NCX、继承第三方内核/补丁及权重原许可。FROST编码与权重不同，避免直接复制；复制前逐文件检查 LICENSE/NOTICE/来源与用户项目许可，不确定时只依据数学、通用状态机及公开算法独立实现。模型权重仍按原 Mistral许可，避免再分发。

## 4. 当前 Astral 与同机历史台账：复用什么，缺什么

入场快照：[main 7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201)、[CodexGame 4090-report f8c5f3479e96fdee00cf5af91e028970e8213f35 v3.0.563](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger)。同轮再次核实远端HEAD。v563 main未部署；生产目录最后登记92f063c+@3停服务，实际live状态未确认。不得从代码main推出当前线上版本。

| 当前代码 | 可复用部分 | Nemo需要新增/验收 |
|---|---|---|
| [model lib](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/lib.rs#L10-L15) | 模块边界、模型业务接口 | 新 Nemo module，不污染qwen4 |
| [qwen4 config](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/config.rs#L21-L29) | shape validation风格 | GDP3/DSA/72编号→40block执行计划 |
| [weights](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L381-L425) | 现有量化GPU矩阵、loader验证 [L516-L526](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L516-L526) | 当前整个专家平面upload，并无通用CPU冷专家pool；独立owner/backend |
| [quant ggml types](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/quant/src/lib.rs#L149-L173)、[expert selftest](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/testing/src/selftest/experts.rs#L640-L646) | 现成解码和CPU oracle/SM89 grouped验证 | 实际混合dtype、新2投影形状 768↔4096，不能假定原Qwen形状的fast route |
| [MXFP4 MMA](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/mxfp4_mma.cu#L4-L19) | SM80+解包→寄存器FP16、MMA f32 accumulate，B≤8 | MTP专家格式、E8M0及tensor顺序；split-K atomic求和确定性 |
| [PinnedBuffer](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L632-L647)、[async copy](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L844-L860)、[stream.wait_event](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1004-L1009) | 直接复用双缓冲、事件、range拷贝 | slot生命周期、DMA并发、缓存策略与budget |
| [StateLayout](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kvcache/src/lib.rs#L3-L29)、[StateTxn](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kvcache/src/lib.rs#L149-L192) | Truncate / SnapshotReplay / Ring / Recompute与anchor+j逻辑合同 | 设备状态 GDP/DSA/index/MTP 独立physical snapshot/replay |
| [qwen4 MTP](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/mtp_ref.rs#L3-L9)、[lazy guard](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L161-L185) | target-first commit纪律 | 原lazy还要求mtp.is_none，不把merged DFlash2当原生MTP兼容 |
| [Responses](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/responses.rs#L3-L21) | API结构与SSE、工具调用等测试风格 | model-specific Tekken/template/parser、sampling min_p、effort |
| [CHANGELOG v563](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L3-L20) | 最新CI 1083/1083、102/102既有回放 | 原有模型回归全通过仍不证明Nemo正确 |

历史同机数据是真实边界，不能重造已经失败的通用优化：

| [Strata旧报告目录](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/strata/strata_4090_128k_lab/reports) | 实测 | 新方案结论 |
|---|---|---|
| V0217-PRODUCTION-SWITCH-20261120 | Qwen3.8 Flash-Next 97,786 in +1024 out，128.7tok/s，cold prefill20.892s | 曾在本机异构长窗跑通；另一模型，不能预测Nemo |
| P2-NPRES-PCIEFRAC-20261026 | CPU专家时间−7–11%，改PCIe miss比例后GPU等待+2–5%，端到端仅0–2.1% | PCIe优先并非总好，使用实际exposed stall |
| P23/P24-HC | 100K多留601专家、少搬8.187GB；六组配对TTFT仅+0.824% CI跨0，decode反慢4.428% | 命中率/bytes不是最终验收 |
| [V0220-UPGRADE](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/strata/strata_4090_128k_lab/reports/V0220-UPGRADE-GATE-20261123.md#L5-L16) | 命中88.7→93%，40题117.7 vs130.6tok/s（−9.9%） | slot/预取策略必须按端到端配对 |
| P2-KVRES/P3-COMBINATION | 释放1.41GiB换870slot；八组未达4% | 不盲目压KV换更多专家 |
| [P7长检索](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/strata/strata_4090_128k_lab/reports/P7-LONG-RETRIEVAL-ROOTCAUSE-20261028.md#L1-L7) | 关MTP仍检索错邻行/提前EOS | 原生质量与后端问题区分，千万不只跑needle |
| [HP-P 内存报告](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/docs/design/rtx4090-architecture-and-systems-report.md#L112-L117) | pinned加18.4GB驱逐15.7GB page cache；PLE71–77→671–706ms；decode298–311→252–260 | 全量专家RAM可以mmap，但不全量锁页；small bounded pinned ring |
| v561 Qwen4 3/4bit V | 增量KL .0065/.0098> .0016 | 旧模型低bit质量门不搬作Nemo通过证据 |
| v562 Z10 | 质量提升不等稳健；秒/成功127.1 vs93.1；容量长稳态未过 | 当前Qwen4不变，Nemo只按独立完整合同挑战 |

既往Qwen4 200K生产验收约5–6ms plain/3.3–3.6ms spec，是更小常驻模型；Nemo预期不会轻易达到相同速度。单会话独立profile优先能力，不以peak tok/s代替完成工程任务的代价。

## 5. 显存、主存、上下文与可行性精算

### 5.1 真实 GGUF tensor 目录（Range 取证）

专项审计对三个固定文件读取前22MiB（HTTP206，未下载整个权重），解析1048/1048/29 tensors并逐字节与文件总长对齐。出入embedding输出head与metadata不可混计。

| 字节归属 | IQ3_XXS target | IQ2_S target |
|---|---:|---:|
| 路由 up/down |32,740,737,024 (30.4922GiB)|29,909,581,824 (27.8555GiB)|
| CPU BF16 embedding |1,610,612,736 (1.5GiB)|同|
| GPU IQ4_XS output |427,819,008|同|
| 其余tensor |2,210,815,904|2,084,446,112|
| 头与metadata / padding |约19.25MB |同类|
| 非专家GPU静态tensor上界（非全量allocation实测） |**2.4574GiB**|**2.3397GiB**|

MTP 29 tensors: routed MXFP4 1,711,276,032B=1.59375GiB；独立输入embedding及output Q8_0 各855,638,016B=0.796875GiB；其余88,750,080B。将draft embedding作为CPU lookup，MTP GPU静态tensor≈2.4733GiB（加上对齐/工作区另记）。**不可别名 target BF16 embedding、IQ4_XS output 与 draft Q8_0**，虽词表形状相同，字节/精度并不一致。整体权重（含MTP）约37.756GiB主存文件覆盖，实际mmap page-cache与RSS不要双重计算。

真实QType集合：IQ3_XXS 包括 F32/BF16/Q8_0/Q4_K/IQ4_XS/IQ2_XS/IQ2_S/IQ2_XXS/IQ3_XXS/IQ3_S，IQ2_S再加 IQ1_M（1个routed、2个非routed）；MTP MXFP4(ggml_type39)+Q8_0+F32。逐tensor校验 shape、bytes、block-size、offset排列和专家stride。标准IQ3_XXS块98B/256=3.0625 bits/weight，不等标称3.0的整模型平均。这也是为什么必须支持混合 dtype 而不是只按文件名 dispatch。

### 5.2 KV 的真实行布局与预算（总窗口包括输出）

130K指131072 total tokens；200K采用204800 total。生产API应显式留输出预算，128K需精确定义，若实际输入128000，加3072输出恰为131072；若输入131072则需额外输出预算；若要求完整200K输入再生成，配置应按输入+输出扩展，另重新算显存，不以静默裁剪达标。

Target 8个DSA attention，每层每token一份K 256、一份V 256、单头index key 128（4个是查询头；非4行key）。32 GDP固定状态单seq FP32矩形 32×24×128×64×4=24MiB，加conv约30MiB，另存回滚/状态快照。MTP单层、depth3是复用同一层，不代表必需三份完整cache；官方mtp.fp8_kv_cache=false，原生BF16 draft K/V，单份索引可FP8。下列各行是不同后端的数学上界/紧凑payload或布局，不能直接相加或冒充设备实测。

| 仅target KV+index | 每token八层 bytes | 131072 GiB | 204800 GiB |
|---|---:|---:|---:|
| BF16 K/V + BF16 index |10240|1.250|1.953|
| Strata Q8_0 K/V + BF16 index |6400|.781|1.221|
| Strata FP8 E4M3 + scales + BF16 index |6208|.758|1.184|
| chonk per-row Q8_0 包括index（紧凑） |5440|.664|1.038|
| Nimble native FP8 K/V + FP8 index + scale |5184|.633|.989|
| Hyperflare 64 tokens/页的参考（native FP8） |5280|.645|1.007|
| Hyperflare 含一份原生MTP（BF16 KV+FP8 index） |6436|.786|1.228|

[Strata fit实现](https://github.com/Niko1221/Strata/blob/0ad1f3d24c201765f14a0946cff9b4547b2c0daf/terminal/strata_control/nemochonk_fit.py#L59-L64)、[Hyperflare布局说明](https://huggingface.co/blog/geudrik/packing-small-kv-prefix-cache-planes-at-256-bytes#why-4-kib-per-plane-padding-wastes-memory-on-hybrid-sparse-attention-models)、[nimble GPU attn](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/core/gpu/kernels/attn.h#L57-L79)。不同scale粒度/页padding带来差异；每个分配单元应报告 actual padded bytes。1K context warm smoke不足以证明所有分配；使用整个204800填满验证。

关键：204800 FP8 V裸payload仅400MiB，V-only 8→4/3bit理想省200/250MiB，扣group scale、FP16 tail、稀疏gather额外工作区后更少；Q8→Q4 K/V全压也大约只省400MiB（按Strata planner）。**不需要先做极端KV压缩**；保持模型原生FP8、index独立，优先把2.75GiB权重档差异/2.47GiB MTP与热点缓存空间作为大旋钮。用户不再强制预留4GiB；余量根据真实GPU idle、display、长稳态及最大请求峰值确定。

### 5.3 初始显存预算示例（可调，非实测）

先用 FP8参考布局5280B/token、MTP额外1156B/token；目标静态tensor明确；暂选运行余量1.0GiB、workspaces/graph/driver 1.75GiB、GDP/conv/snapshot 0.25GiB。所有这些项需NC-00/04实测，若长prefill workspace超过预估缩缓存或chunk，不降质量。计算 pool=24−static−MTP−KV−state−working−reserve。

| profile | static target | MTP static GPU | KV+index（131K / 200K）| 初始可给热池（131K/200K） |
|---|---:|---:|---:|---:|
| IQ3_XXS no-draft |2.457|0|.645/1.007|17.90 /17.54 GiB |
| IQ3_XXS full MTP |2.457|2.473|.786/1.228|15.28 /14.84 GiB |
| IQ2_S no-draft |2.340|0|.645/1.007|18.02 /17.65 GiB |
| IQ2_S full MTP |2.340|2.473|.786/1.228|15.40 /14.96 GiB |

推荐实测分档 8/10/12/14/15/16 GiB exact cache，在通过预算与安全门后把可用余量增量放入热池。以上是物理可分配上限示意，没有把临时batch额外临时池、CPU pinned、alignment或exactCUDA allocator混成同一个数字。首跑先用12GiB、ctx131072、MTP off，测峰值再扩，而不是直接赌17.54GiB。MTP导致200K可用热池减少约2.69GiB，必须测整体秒/成功。热池占总专家字节比例与hit-rate不是同一量；17.54/30.49≈57.5%，14.84/30.49≈48.7%，实际路由可能不均匀但不能假设95%命中。

主存计划（GiB预算示意）：target canonical 34.47GiB文件映射（含embed）；MTP 3.29GiB 文件；pinned H2D ring0.125–0.5GiB；CPU activation/backend scratch0.5–2GiB、索引/trace0.25–1GiB、server/OS/其他保留≥8GiB；约46.6–49.3GiB，尚有余量供prefill临时缓冲及文件页缓存。不能同时再复制整份专家为malloc，不能把整个模型 + 原Qwen4常驻模型拼在RAM里而不测 MemAvailable/PSS。NVMe禁止稳态按expert读取；冷启动可由文件页填入RAM，测一次全读耗时（如假设SSD顺序1.5GB/s，34.47GiB/1.5≈24.7s仅理想IO下界，不预设磁盘速度）。若实际偶发major faults/SSD热阶段读取，则先减锁页与进程负载，而非塞另一个8GiB重复RAM L2。记录page fault、PSS/RSS、cgroup memory、MemAvailable、PCIe/DMA、NVMe实际bytes。

### 5.4 Tundra 低位宽和 expert slot 现实预算再核算

Tundra native 256K Q4 例含目标+draft的KV由约2880 MiB 降到810 MiB，其中native SM86路径也压缩index；并非本地FP8目标基线同条件。对用户200K，NCX Q4_0 K/V + BF16 index 的折算约4352 B/token，即850 MiB，相对上述已优化的 FP8 5184–5280 B/token 仅省162.5–181.25 MiB（实际 page、scale、对齐另计）。这不是“再释放2GB”。以平均2.178MiB/目标专家，仅相当于约75–83个平均槽位上限；不同投影类型大小不同时还会产生碎片。因此第一阶段保持高质量KV，把资源优先给实际专家冷热分布。

同一模型比较原生MTP时，约2.69GiB额外GPU空间消耗占全28×512专家总字节约8.8个百分点，可能影响数千次后续路由命中；MTP增益必须由同预算实测，不得比较一个小缓存plain和一个大缓存spec。IQ2_S 整体比 IQ3_XXS 少2.7544GiB，其中实际routed减少约2.6367GiB；本地目标3.0保留质量优先。约13–18GiB热池不代表13–18GiB真实传输都被隐藏，所有热池方案记录实际受限最大slab与padding。若 target+draft 文件缓存、pinned、其它服务超出62.5GiB，不应以全量复制canonical权重为解决方案。

## 6. 性能模型：同机实测优先，不用宣传 tok/s 保证

每个 routed expert有两张768×4096矩阵，6,291,456参数；3.00档实际所有expert字节30.4922GiB/14336≈2.178MiB，2.75档≈1.99MiB。每生成步28×10=280专家请求，未复用平均 ~609.8MiB（639.5MB）压缩权重，2.75约557MiB（584.2MB）。以真实按dtype字节加权统计，不仅计expert个数。

纯 cold H2D 若全miss：3.00档8.1GB/s≈79.0ms/token，仅总线理论≤12.67tok/s，不含GPU计算。命中率H针对**所需实际字节**，不针对slot个数；无草稿B1、连续每步请求，假设miss全部搬运、没有重复H2D。T_dma=(1−H)×639.5MB/8100MB/s。

| 假设字节命中H | H2D占用ms/目标步 | 总线单项硬上限 tok/s | 另假设T_other=8ms完全串行 | 理想完全重叠上界 |
|---:|---:|---:|---:|---:|
| 70% |23.68|42.2|31.6|42.2|
| 80% |15.79|63.3|42.0|63.3|
| 90% |7.89|126.7|62.9|125|
| 95% |3.95|253.2|83.7|125|
| 97% |2.37|422.0|96.4|125|

8ms是为了敏感性分析而选的假设，不是4090 Nemo kernel 速度；需实测其他计算路径，完全重叠也不是每层可实现。100tok/s总时间10ms意味着每步总线至多81MB，要求H≥87.3%且其他计算被完美重叠；若计算不可重叠8ms，实际剩余2ms预算约16MB，需要≥97.5%字节命中。有MTP时每verify round包含多行相同/不同专家复用、被拒绝行、额外draft成本，必须以有效提交 token归一。CPU计算冷专家不走同重量H2D，但增加host DRAM吞吐及跨设备同步。

fast-local Ex58在5→11.25GiB L1报告38.2→22.7MiB/tok，对用户8.1GB/s纯传输4.95→2.94ms/**计数input token**。源码计数分母为每个input ubatch的n_tokens，不是实际commit；不能用这个数据直接反推输出速度。 [计数逻辑](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L2682-L2729) 。NC-03应同时记录 `H2D_total_bytes / N_committed`、包含拒绝draft的N_executed、路由专家byte union及重复H2D，并报告传输占用同exposed GPU wait差别。物理链路实测8.1GB/s是既有pinned流量，不等CPU pageable路径，NUMA与D2H/H2D竞争须单独测。

**首期性能验收建议而不是预测：** 131K no-draft 以≥30tok/s和可交互为最低探索门，争取≥45–60tok/s，200K同样至少30、目标40–55；MTP/热缓存后可探索50–90tok/s，短窗同权重 chonk baseline 100+可用作上限校准但不承诺。若低于30，先查 exact baseline 与链路/DSA瓶颈；若短基线达标而200K退化，先优化index与prefill workspace，不牺牲模型质量。冷prefill单独验收，假设500/1000tok/s则130K分别约262/131s，200K约410/205s，不是实测。目标以实际prefix复用可减少重复prefill，冷TTFT和warm增量分别报告，长上下文真实Agent秒/成功率才决定生产价值。 

## 7. NC-00：先证实同权重黑盒，硬件/资源/基线冻结

另一份更接近目标窗口的原始证据：[第三方4090审计固定12b07a8](https://github.com/adeism/mistral-5-nano-nemochonk-95b-rtx4090-audit/blob/12b07a841c38ef0ee2682a3d59b2ddf7056c7443/docs/engines/strata-0.2.44-gsq-rco.md)。4090+i9-13900K/128GB DDR5/PCIe4、Strata 0.2.44，IQ3_S 3.25bpw + DMTP5（不同量化&草稿）。实际120146 / 240707 input，cold TTFT32.031/84.531s（pp3783/2862tok/s），填充后decode113.3/120.9tok/s，三深度needle通过；同机H2D16.9–23.2GB/s是用户2.1–2.9倍，不能简单比例折算总速度。默认显存reserve导致长prefill停滞，减少热槽6367→5134才恢复，256K min free1007MiB。此证明真实240K的容量可行性与动态scratch必要性，不证明该用户200K任务质量或速度。与本机旧Strata台账一起作为边界。

### 7.1 只读清单与文件准备

在获用户批准的独立GPU窗口，首先执行只读信息采集（此文档未执行）：

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used,memory.free,pci.link.gen.current,pci.link.width.current,power.limit --format=csv
lscpu
numactl --hardware  # 若已安装
free -h
lsblk -o NAME,SIZE,TYPE,ROTA,MODEL
df -h
cat /proc/meminfo | head -25
```

真实显存/NUMA、CUDA工具链、PCIe Gen3×16是否协商到位、GPU occupancy与可用SSD空间确认；不修改驱动、系统配置或firmware。检查前台Qwen4服务是否占用；不要主动停服务，使用获准隔离窗口。下载权重到用户授权的模型目录（先测free disk，主档+sidecar至少40.54GB十进制，备用档再34.05GB，安装/参考制品/临时空间另计）。固定revision，如下命令仅为实施模板：

```bash
REV=e91443894077fb5c48c426c242fe05e277bf9137
REPO=ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF
MODEL_DIR=/path/to/approved/model-dir
hf download "$REPO" --revision "$REV" \
  --include 'NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf' \
  --include 'mtp-NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf' \
  --local-dir "$MODEL_DIR"
(cd "$MODEL_DIR"; sha256sum *IQ3_XXS.gguf mtp-*MXFP4.gguf)
```

对照§2文件SHA，异常立刻停止。原始官方学术 reference revision [001e8a39c5a0559a4da5683056bcc5547f0a2a18](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/tree/001e8a39c5a0559a4da5683056bcc5547f0a2a18)；GPU装不了原全精度则参考外部GPU或CPU短序列回放，禁止一次性把已量化95B全部dequant成BF16（约180GiB，不适配62.5GiB RAM；fast-local早期有直接OOM反例）。

### 7.2 同权重参考引擎命令示意

使用固定 [chonk release v2.4.1](https://github.com/V3sr/chonk.cpp/releases/tag/v2.4.1) launcher和engine，确认SHA、许可及实际binary；不使用未知一键install。安装到实验位置，先打印命令审查，不启动服务：

```bash
TARGET="$MODEL_DIR/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf"
MTP="$MODEL_DIR/mtp-NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf"
chonk -m "$TARGET" --preset quality --nvme-direct-decode off \
  --cache-mib 12288 --host 127.0.0.1 --port 18761 -np 1 -c 131072 \
  --temp 0 --print-cmd
# 其后先换 -c 204800；另一个A/B臂才加下列3个参数，并继续print-cmd
# -md "$MTP" --spec-type draft-mtp --spec-depth 2
```

参数以固定launcher源码、--help、dry run显示为准。只有确认路由精确、单会话/端口、权重、缓存上限与draft设置，才在已批准独立窗口去掉 --print-cmd；如需要 target FP8 cache而该版本仅Q8，记录外部Q8基线，不伪称FP8。清理当前shell继承的近似路由选项，而不是修改系统环境。启动后记录health、统计接口（如 /chonk_stats）与模型loader实际CUDA/host cache字节。输出控制：目标fill token数与生成数分开，131072总窗用129024输入+2048输出、204800用202752+2048（模板额外token计入输入），同时专门验证16/128/512长输出。若实际API声明 max context大于137K但prompt未填满，视NOT_RUN。

| A0参考组 | 模型 | 窗口 | 草稿 | cold/warm/quality |
|---|---|---|---|---|
| A0a | IQ3_XXS | 8K、32K | off | 3次固定任务、逐token / PPL |
| A0b | 同 | 131072 | off | 满窗，cold全新、专家暖前缀冷、prefix追加分别测 |
| A0c | 同 | 204800 | off | 同上，实际输入、VRAM、RAM、长检索 |
| A0d | 同 | 同A0b/c | MTP2，后MTP1/3 | 质量和秒/任务，与off等总显存 |
| A0e | IQ2_S | 仅A0成功后 | off/最佳MTP | 重新算真实热pool与真实任务质量 |

如外部基准在目标硬件上无法通过，仍可推进NC-01/02小样本参考，但禁止先承诺目标速度或大规模优化。参考模型输出差异须定位为不同精度、backend/模板或采样，不能为追求bitwise把模型数学改错。C0可保存短输入、逐层hidden/logits、actual router ids及状态参考；不把未验证的第三方推理作为唯一金标准。

### 7.3 NC-00b：增加 Tundra NCX 独立对照，不更改原控制组

从固定 Tundra main 构建/安装隔离参考程序（先查对应工具的 --help、依赖和许可证；不运行不明安装脚本），锁定分支、binary SHA、CUDA编译架构和实际选择的 NCX backend。模型指定本节同一 IQ3_XXS，禁止 native MXFP4 自动转换、可选重排、近似快速路径。不要照搬字符串中的启动参数：不同配置文件、DMTP5 .strata产物与官方GGUF MTP 不是相同参数。先输出 launch plan 及实际加载 tensor/hash，确认 draft off、1 session、固定 ctx 与GPU预算；记录解析、初始化、输出位置与真实 logits 对照能力。若该构建确实不支持官方 MTP GGUF，则把原生MTP测试留给 chonk 和本引擎，Tundra DMTP5另立组，不能假冒同草稿。

| 参考组 | 执行条件 | 首次结果与诊断 |
|---|---|---|
| A0f | Tundra NCX，IQ3_XXS target 文件 SHA相同，no draft，8K/32K，固定KV/layout/seed | 注册后端数值合同；cold/expert warm/prefix warm分开 |
| A0g | 如A0f正确，129024+2048、202752+2048 | 真实填满；实际模型质量、P95与RAM/VRAM；未完成记失败 |
| A0h | NCX IQ2_S，12GiB和等总GPU预算，NCX GPU-copy、CPU fallback | 只为估计冷专家策略，不替换3.0 |
| A0i | NCX DMTP5自有artifact，记录其完整SHA、配置、草稿index ring与专家数量 | 只评价其自己相对A0f/A0g baseline真实增益，不参与原生 MTP 身份排名 |

若 Tundra 和 chonk 对同文件同配置出现不同输出，先明确模板、KV精度、sampling、CPU/GPU activation rounding、router ties 的差异；同后端缓存布局应严格保持语义，跨后端并非天然 bitwise。选用原始模型数学和CPU reference归因，不按谁更快决定谁正确。

## 8. NC-01/02：Astral 原生模型适配和数值正确性路线

### 8.1 模块骨架（建议新增路径，未存在）

```text
crates/model/src/nemochonk/
  mod.rs             # independent model kind, capability + inspect
  config.rs          # strict official/gguf config, block schedule
  weights.rs         # mmap packed logical tensors, GPU static upload
  router.rs          # normalized sigmoid, score bias, exact selection
  gdp.rs             # reference recurrence + GPU dispatch
  dsa.rs             # sparse index, gather, softmax, K/V
  residual.rs        # wide residual 3 streams + HC read/write semantics
  session.rs         # per-model state, forward/prefill/decode
  moe/
    catalog.rs       # byte ranges, rank, quant/stride
    residency.rs     # exact slot lease / generation / event lifetimes
    dispatch.rs      # up/down, shape grouping, canonical reduce
    prefetch.rs      # known routes and bounded staging rings
  mtp.rs             # native head input and recursive proposal
crates/kernels-src/cu/  # new GDP3 / DSA / MoE shape kernels behind flags
crates/testing/src/selftest/nemochonk/
crates/api/src/nemochonkengine/  # reuse protocol only
research/nemochonk/              # manifest, fixtures, per-case receipts
```

实际repo规范、已有模块名在开始实施时由Agent检查后确认；新 model_kind `nemochonk-nano`、`NemoSpec`、`NemoSession`、`NemoBackend` 为概念接口，不直接改Qwen4Spec。GGUF reader从原metadata获得tensor name、kind、shape、stride、offset后解析；不提供自动猜测未知格式fallback。未支持某个真实type时明确定义Unimplemented错误，不能零填充/换量化偷偷继续。仅metadata和小tensor range读取可在无GPU状态下做首期TDD。原词表真实 renders对比 Mistral tokenizer，保留 tool-call/result special tokens、用户角色和reasoning，token ID不能复用Qwen词表。一致 prompt cache key 包含模型哈希、量化revision、template版本、effort、prefix tokenIDs、状态layout。

### 8.2 精确数值验证拆层（先 reference 后优化）

| 部件 | 小测试 | 扩展测试 |
|---|---|---|
| router | 独立CPU FP32 ref，固定 logits/bias、ties、极值、10/512排序；分清bias和最终weight | 同真实token每层10个id、归一化权重与固定顺序 |
| expert | 每个实际dtype up[768,4096]/down[4096,768]、极端scale、单样本与1/2/4/8 rows | 分组不同专家，重复专家、多投影不同dtype，冷热迁移 |
| activations | latent RMSNorm、ReLU²/softcap公式，fused vs unfused | 量化/CPU/GPU rounding固定、NaN/Inf |
| GDP3 | 3 Householder、conv kernel4、gate/decay、FP32 state update | one-shot vs chunk1/127/128/129、prefix replay、state snapshot |
| residual | 3路残差读写、retention和mix权重 | 深层hidden对照，near-tie和长时间稳定性 |
| DSA | 全量N≤2048 causal reference，tie/NoPE | N>2048真实top2048，随机稀疏indices、sum order |
| lm head | 实际IQ4_XS head，CPU ref logits、262144 vocab sampler | packed logits稀疏选择保tie与min_p；不擅自词表裁剪 |
| MTP sidecar | standalone MXFP4专家及Q8_0 embedding/head | native propose逐depth、target合约测试，无草稿前不打开 |

先以scalar CPU/已有CPU reference作对照，gpu kernel也要在SM89实物上run而非只编译。顺序：1层→全40block→短prompt输出→32K→131K→204.8K。每层提供 tensor shapes/hidden, logits, KL, max abs error/NMSE, top1、token id、router count、state digest。对同编码质量严格要求缓存slot/route和量化权重内容exact，浮点计算比较同一后端强参考；不能把bitwise跨backend设成不可能却无记录的门，先锁定确定性accum，再预注册容差、同时提供greedy输出与任务质量。若某些tie导致不同argmax，定位分歧前层、不能跳过。

### 8.3 CUDA graph、状态与安全

首期 eager+预分配buffers；只在稳定slot与指针后捕获不含未知 host wait/动态分配的device子图。CPU router readback、缺页 handling、动态事件与图的边界显式分段；bucket shapes按真实MTP宽度/专家分组，已取消请求不能重用过期事件。建议提供 `graph=off|piecewise|...`，默认off直到一致性成立。无现成static persistent megakernel需求，用户L3已证否大图收益；对新模型先测graph gap，只有该模型真实有瓶颈再尝试CUDA Graph。所有原 Qwen4/Inkling 单测及API回归必须运行；任何原路径变慢或正确性退化，提交需局部隔离。

### 8.4 NCX 布局参考与可选 graph 的安全边界

**新增架构合同：** 原始 GGUF mmap 是不可变权威字节，GPU cache slab 是可重建的存放位置，physical format 不等于 quant format。允许只复制、拼接、填充、用明确可逆的布局变换提高DMA效率；不因缺少某个type支持而暗中改变值。NCX 两矩阵slab设计可参考，是否合并为一段DMA取决于源内存是否连续、staging CPU memcpy成本和目标实际alignment。每个 slab metadata 记录原始各projection SHA/offset/raw bytes、GPU offset/aligned bytes、dtype、rank、layer和model revision；不另存30GiB完整pack副本。CPU先做 per-expert gather 验证，拼接前后逐元素所见原raw bytes一致，GPU kernel通过原 dtype 自己解码。GDP3 transposition 必须设计独立 oracle；建立布局 roundtrip、非整tile、不同Q类型、最后一行、最小最大scale 的 fixture。

Tundra 最新 [verify.cpp](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/core/verify.cpp#L9686-L9715) 针对可选 split-QSA graph，OOM 时优先在同bank中考虑释放未使用的高宽度可选图，严禁清除当前使用/预启动/pipeline pinned 的图；销毁前同步使用stream；重试次数有限；非OOM失败原样可见。[CPU fault-injection](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/tests/core/qsa_topk_fallback_test.cpp#L319-L495) fake CUDA 验证错误和管理控制流，不是 GPU 数值证明。

本地 [lazy.rs L549-L577](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L549-L577) 已有捕获 body/end 失败设置 graph.level=0、以后新key走eager；已有匹配图仍可以重放；begin_capture 失败通过 ? 返回。不能说本地“一次 OOM 清空所有 graph”，也没有证据它现在存在生产故障。新增首先做 CPU test 接口，观察失败影响范围，现有行为若已满足合同则仅补测试；只有测出可复现、具有用户影响的资源管理缺口才提交策略变更。Nemo graph 在后续引入时直接按这份合同实现生命周期。

| 注入点 | 应保持 | 新动作若需要 |
|---|---|---|
| create/begin 失败（确定OOM） | 旧图/slot/session保持正确 | 阻止部分构建的图发布；预算允许则局部一次重试，否则eager |
| capture body/end 错误 | stream 不残留 capture，old graph可重放 | 清理新对象、原错误日志，不能全局无界重试 |
| instantiate OOM | 当前/在途 graph不可释放，指针epoch不可更改 | 可选高宽度 idle图回收，记录回收字节及同步等待 |
| non-memory error | 错误可见，失败请求无错误提交 | 不吞作OOM fallback，不改变 target sampler |
| 取消/并发请求不同generation | 旧ready事件、draft rejected state与新请求隔离 | 保留event lease，清理在途对象，验证下一轮输出 |
| 预算恢复后 | old graph仍能执行，eager path同数学 | 仅在下一独立 safe epoch 允许重新捕获，不反复OOM |

验收：CPU mock 每注入点、成功/失败、cleanup 部分失败、可选/必需/在用graph、不同width/session≥2，以及旧图仍可 replay 的断言；有GPU再做强制限额合作式故障测试，不恶意耗尽整卡、不同context/width复用、取消后greedy相等、3个 session 的实际门保持。这个工作本身不宣称TPS收益，衡量故障恢复率/出错范围与稳定性，无故障路径不新增每token同步。申请生产部署另行批准。

## 9. NC-03：异构专家缓存 + CPU RAM 异步预取的可执行架构

### 9.1 推荐的默认精确路径：常驻RAM，全部专家仍GPU计算

```text
Target decode input
    │
    ├─ Shortcut router/latent (GPU, true top10)
    │       └─ exact ids + byte manifest
    │            ├─ hot hit: reserve slot lease
    │            └─ cold miss: RAM backing -> pinned staging -> H2D DMA
    │                                  └─ completion event
    ├─ mixer (GDP / DSA) + independent shared branch ────┐
    │                                                   │
    └─ stream waits on required slot-ready events only ──┘
          -> grouped IQ/MXFP4 up -> activation -> down
          -> scatter in canonical router rank -> deterministic reduce
          -> residual / next block / logits
```

Shortcut 的关键不是预测未来的专家，而是目标同层路由在mixer之前已确知。读取 router id的小D2H event，CPU查表/提交DMA，无须全stream sync；写event仅在实际routed计算前依赖。已知route可以按真实epoch检索共享RAM backing；冷专家正确读同一权重，无论缓存是否命中，top10、weight、output reduction不应变。prefill以 `(layer, expert, quant_up, quant_down, shape)` group，先 gather routing，分chunk加载一次算多token，而不是每个token分别copy；全局槽预算严格限制峰值，tile不足时分组或动态batch，不能读已被evict slot。

### 9.2 Catalog、slot、event、可观测性

每个专家 manifest：key=(model_hash, physical_layer, expert_id, projection_id, dtype, quant_layout_version)，data_offset/length/stride、校验摘要。CPU backing用唯一只读mmap或整块已授权pageable store（不重复一份拷贝）；canonical实际expert数据不改。slot池按dtype和shape分桶、优先一对up/down逻辑bundle，并记录各自地址；固定slot地址方便graph、避免运行时 cudaMalloc；若用统一raw slab则明确对齐/context与各tensor stride。

```text
slot_state = EMPTY | LOADING(epoch, key) | READY(epoch, key, last_use_event)
           | IN_USE(epoch, key, refcount)
acquire(key, request_generation):
  if READY with same key and epoch: pin lease, mark demand, return
  if LOADING same key: join completion, no duplicate H2D
  else choose unleased, last_use_complete victim
       reserve new epoch; copy actual raw bytes via bounded staging
       publish slot mapping only after H2D completion
on_use: compute_stream waits slot.ready; mark release with compute event
on_cancel: invalidate request generation; never free while DMA or compute running
```

async prefetch队列层级：target已确定miss优先；prefill当前chunk次之；高置信历史hot promotion、预测后续层是可丢弃低优先级提示。峰值inflight staging字节与请求数硬上限；cache miss优先暂停背景请求。LRU baseline，LFU/decayed frequency/S3-FIFO后续A/B；若长Agent场景域切换导致热门专家漂移，按 layer/frequency/recency/bytes和实际复用提高保留优先级，防止一次性大prefill污染decode热池。不得因high score而替换真实专家，也不得在取消后异步复写新epoch数据。缓存重开时仅预热专家列表、无需加载会话或训练数据；模型SHA变化失效。

**明确关于hit-rate：** count_hit 和 byte_hit 分开；prefill/load/executed/committed分开；热度不能由短重复math推断coding；支持每层 histogram、working set intersection、promotion/eviction、parallel transfer间隙、PCIe total/exposed wait。自由选择可变池的前提是实际时间节省而非更多hits。记录：
- 每轮真实 target router ids/weights、draft rows、accepted/kept/committed、每层实际dtype/unique experts。
- H2D/D2H/D2D/SSD字节、DMA queue wait、staging fill/evict、GPU active/offload wait、CPU cold算子时间、每轮GPU event。
- 同一无trace run测性能，probe D2H会改变同步，单独 trace臂只分析工作分布。

### 9.3 CPU冷专家实算（条件路径，不一开始就混）

另一种异构不是仅storage tiering，而是**CPU RAM直接用压缩权重计算冷专家**，传latent到CPU（例如768个BF16/FP32元素，仅1.5/3KiB），CPU并行up/ReLU²/down，按router rank回传输出到GPU；固定求和次序。与上述miss H2D整块2.178MiB不同。Xeon4216支持AVX512-VNNI但缺上游依赖VBMI，不能拿Zen5吞吐做估计。需本机 CPUID、XCR0、NUMA、物理核数、实测内存带宽；AVX2 fallback先通，独立优化可选的AVX512F/BW/VNNI kernels需真实支持检查，不装新CPU指令前端。禁止以低精度CPU近似替换GPU算法来获得“无损”名义。

阶段：单专家CPU vs CUDA oracle；测1/2/4/8/12/16物理核，线程池/绑核与GPU提交保留核心；记录pageable read、解包/activation/compute、latent transfer、queue wait和reduce。并行上限由内存通道决定而非核数，假设30/50/70GB/s时均值2.178MiB一次读的下界0.076/0.046/0.033ms/专家，不是整个CPUFFN耗时。对于短reuse high、GPU热迁移胜，CPU尾专家若 `T_cpu_exposed < T_dma_exposed + T_gpu_exposed` 才用，所有时间均用实测每层队列分布。初次只做固定C0切分（0/10/20/30% miss cold CPU），其后才自适应。MTP/verify可同一专家跨行合并，CPU转发必须正确顺序并考虑取消/拒绝；无收益就保留全部GPU执行的exact路径（不阻主线）。

### 9.4 关键消融矩阵（同权重、固定显存预算）

| A/B | 缓存/调度 | 评价 |
|---|---|---|
| B0 | 正确但简单：已知route同步H2D，LRU | 参考，短/长 |
| B1 | pinned环+DMA event，固定LRU | 只测重叠增益 |
| B2 | shortcut route提前、与mixer/shared重叠 | 精确依赖图收益 |
| B3 | per-layer分桶或全局shape池；S3-FIFO vs LRU | 工作集/命中/端到端 |
| B4 | chunked gather load-once-compute-many | 冷prefill、warm prefill |
| B5 | 固定hot seed vs 无seed / decayed frequency | 域迁移，cold cache与warm分开 |
| B6 | CPU冷专家实算 | 每层实际time+数值等价 |
| B7 | 有限未来预测（可选） | 错误预测只增加可丢弃I/O，端到端真实收益>3% |

任何新子优化须同预算、同route和逐token/语义验证、实际任务时间改善≥3%方纳入默认。低于门保留为NOT_DEFAULT而不是排列组合无限试验。旧同机负例不再单独重复相同假设，只有Nemo结构差异（shortcut、2投影、真实分布）可重新提出。

### 9.5 NCX 弹性专家池：从命中率优化升级至暴露时间优化

源证据：[热槽按字节与优先级](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L2553-L2595)、[尾部回收/最大临时槽](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L2622-L2649)、[热点预热](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L2813-L2890)、[heat eviction opt-in 与事件约束](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L4304-L4355)。默认LRU，不要求复制其全部启发式。源码优先级有按已知热度×层权重/bytes思想，但这更接近最大化单位显存的访问次数，而不是减少真实 GPU 等待。用户 PCIe 比诸多数值低，且 shortcut 能掩盖部分传输，必须以实际未重叠时间估值。

新方案：给 NC-03 加入两个设计，不开新重复工作包。

1. **大小类别 + 最大临时槽保证**。预分配最大类型的 bounded scratch slots（数目由 verify width、最大 simultaneously-in-use 和 staging budget 决定），以及按原项目每个真实专家slab bytes分组的 hot pool，保证最大 loaded expert 仍可进。VRAM cap = 总设备实际预算 − static − KV committed / reserve − GPU graph/workspaces − safety；长 prefilling 增长时只缩冷池，按会话 barrier/epoch释放空闲尾部。不能只看free bytes总和，必须计算最大可用连续槽大小、碎片、不可回收 leases、最大下一轮 demand。
2. **盲测 trace 上的成本收益策略**。从同 baseline route trace 估计 P(reuse before eviction)，每个 miss 实测 exposed DMA 或 CPU wait（扣掉同一 compute 已遮盖的部分），单位驻留字节收益 V(e) = P(reuse)×E[avoided_exposed_ms]/resident_bytes。因为 miss cost 随 bytes增长，不能只用 P/bytes，后者可能偏向小专家并增加总传输量。实现最初仅用于 CPU shadow simulator，不重新跑数十种GPU组合。可再加入 per-layer timing 权重，但不要既乘外部统计weight又重复算实际等待。预热只用训练集/前缀先前记录，holdout不泄漏真实未来route；在线更新 EMA 只用过去信息。用一条冷启动和一条域变化/真实 coding trace 做前后分割，比较 LRU、count/byte、stall/byte、oracle off-line 上界（后者不可部署）。
3. **从缓存容量到实际延迟**。按 layer/group 计算实际 H2D byte union、DMA queue interval 和 critical path；只减少8MiB 暴露传输时，8.1GB/s 下理想可省约1.04ms/committed token；若已100%隐藏则接近0。如果B0每commit20ms并且真实省1.04ms，理论同其他成本速度倍率约1.055，不是固定“5.5%”。若省时被频繁升级、淘汰同步或prefill污染抵消，关闭。所有miss发生在已确定的 router ids，不预先替换或减少top10，不改变 canonical sum。
4. **用于 long context 的 shrink 实验**：8K→131072→204800，每档先预留KV，再实际填充，强制释放一些冷 slots；下一次请求恰选最大 slab/最慢 dtype，记录缺页以及临时slot服务；模拟 MTP reject、EMA热度调整、发起DMA后取消。热池或scratch空间不足时先阻塞/回退分批，显式错误而非读坏数据。回收后所有in-use epoch保持有效，重占新槽时旧事件不能发布旧mapping。
5. **真实 SSD vs 文件fallback**。上游 [HOME_PACK fallback](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L3759-L3835) 软件 ssD_reads 类计数可能只是文件页访问（OS pagecache命中），不能宣称发生或没有发生物理 SSD I/O。分别测 file_fallback 数、major/minor faults、PSS/RSS、MemAvailable、块设备 read_bytes / request 和 GPU exposed wait。热阶段目标物理SSD读专家为0；若系统背景读不能直接归因，按请求的实际read_bytes/IO trace证明，不凭全盘总量。冷启动从SSD预热是独立时间成本。

建议在实验配置中先提供 proposed flags：NC_EXPERT_POLICY=lru|shadow_stall_byte|stall_byte；NC_EXPERT_POOL=固定GiB；NC_EXPERT_SHRINK=off|elastic，NC_EXPERT_TRACE=off|sampled|full。特性名称仅为接口设计，非现有命令。默认LRU、无预测、同步正确路径；后续启用应通过同预算结果与单变量验证。升级策略必须不引入 CPU 回调每层拖延或过大 graph动态键。表中 B3/B5 添加 p/bytes 与 stall/bytes，不再重复旧 Flash-Next “纯提高命中率” 假设。新策略 ≥3%真实wall/success或明确资源稳定性改善，质量零退步；如果只提高命中而wall恶化则拒绝。

### 9.6 可选 mapped pinned host fallback：只针对 staging 溢出

Tundra 新 FROST [expert_source.cpp L6193-L6213](https://github.com/alesha-pro/Tundra/blob/c45443fc4e85abad72cf1b936d838a300753f86a/engine/src/core/expert_source.cpp#L6193-L6213) 在特定单卡 Qwen配置中 staging槽耗尽时允许 GPU 通过映射的 pinned host地址直接读同一压缩专家，避免切换到不同 CPU计算数值路径。**它仍然经过 PCIe，且不等同于 GPU 驻留命中；随机访问和重复读取甚至可能更慢。** 此实现不是已验证适用于NCX，用户保留12GiB hot pool之外也不宜长期锁页整份模型（本机HP-P历史失败）。

NC-03 后期若观察到 staging overflow / head-of-line阻塞导致 P95 很高，新增精确搬运对照：A=正常 hot resident，B=同字节显式 DMA，C=同字节有界 mapped host memory read，D=已验收 CPU cold op（若存在）。固定已获得的 expert ids/weights、同一 quant decode math、GPU执行/汇总次序；C 不能以GPU直接访问为理由规避 slot / generation / event ownership。映射前确认 CUDA设备支持、不同GPU地址空间、alignment、pinned life与生命周期；原 pool/mmap不重复锁页整库。初始 C只在已经准备好的小映射区、有明确异常条件下可选，检测越界/cleanup失败立即回退B。若 C要先 CPU memcpy staging依旧有耗时，算入全部成本。每实验记录 H2D/DMA和mapped字节，后者不能依赖传统 memcpy counters 推断无传输；另记 PCIe 实测与效用。每10MiB额外裸链路传输约1.29ms，不能将其隐藏于纯kernel timing。

推荐只在 1000轮代表性 trace 中实际overflow≥5%或其暴露时间占decode≥3%时才进入GPU对照；如果只是 GPU异构中有miss但正常staging足够，则保持DMA。若 C未能降低P95/秒每成功、任何强制冷/热 placement 输出有差异或主存pin压力增大，则关闭。NCX当前性能不证明C成功。Qwen4常驻主线无需开启此路径，也不为此重新改其专家驻留策略。

## 10. NC-04：130–200K 长上下文、KV与 sparse indexer

### 10.1 优先支持原生精度，禁止缩窗冒充200K

先实现明确的F16 reference和官方 FP8 E4M3+scale目标K/V方案，index key独立精度（按官方或同口径reference），一页或连续pool aligned固定分配。若使用 Q8_0 backend 对照，Q8_0是独立编码，记录误差边界；生产默认候选用经过整题校验的更高精度。不要复制Qwen QSA的512×4 block策略；Nemo每个query按真实DSA top2048位置选择，应从实际模型算分、causal mask，再gather。不会访问未来位置、跨session、被拒行或无效填充；位置 / token id / page id / epoch 一一对应。

具体长prefill风险：fast-local [DSA indexer](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/models/nemochonk.cpp#L286-L319)、[mask矩形](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-graph.cpp#L3751-L3783) 回退会物化 [n_kv,n_ubatch] 分数/mask，204800×4096×2B ≈1.5625GiB，仅一张mask；如果 FP32 或同层多个buffer更大。token chunk128/256/512/1024测峰值；2048以上必须先证明workspace余量。避免一上来大ubatch。采用按tile streamed index / 稳定top-k merge并稀疏gather，先保原score量化、tie排序、causal位、row scale。无全长softmax矩形，对选中2048做稳定归一，必要时FP32 accumulate，精度参考单测。对照小N≤2048全量、2047/2048/2049边界、长重复/近义检索。cache的K,V/index一行提交必须一致，target和draft独立。只保sink+tail、稀疏丢中间、截短到32K都不是全上下文通过。

### 10.2 KVarN + Precision Tail 条件实验（NC-06）

[project-maya PR2149](https://github.com/mw00/project-maya/pull/2149) 后续maintainer合入v1.2.38 3f853fb6b；另一硬件双3090，K6V6 PT1024在32K Q8 191.25→167.25MiB，8K均值KL .00040602→.00045220，所谓524288容量仅实际512+32填充。不能直接据此证明Nemo 200K质量。当前I/O约束下KV压缩省几百MiB，潜在GPU热专家slot增益可能有限；只当FP8+scratch+MTP导致资源瓶颈、且有证据几百MiB热池能改善请求时才跑。

建议实验序列：T0 target FP8 K/V + index原生；T1 K FP8 / V保持最近1024或2048高精度、历史V4；T2 V3（只有T1通过）；T3 KVarN asymmetric（只有确切 K/V失真及质量验证）；index/key保持原生精度，MTP保持原生BF16 KV，GDP状态不压。每次同真实总显存：压缩释放部分给expert pool vs 固定expert池两套对照，区分效果来自KV算子还是expert更多。按分组/scale/精度尾实际净bytes及带宽核算，不报理想节省。如果仅节省<128MiB或实际E2E <3%、质量门未过，则维持原生。注意真实模型 DSA topk索引对相似行高度敏感，K/V压缩改hidden进而改indexer，必须复测后续位置。

### 10.3 长窗质量门：模型本身和后端必须分离

[Strata #12900](https://github.com/Niko1221/Strata/issues/12900) 同 IQ3_XXS、RX6900 XT、v0.2.48 报单针8/8到54K，而相似行任务13.8K起两次启动5/30、6/30，14,685位置0/5，未归因模型或后端。对用户最要紧是近名函数/参数/多文件配置和工具往返正确性。必须在16K/32K先加同名/近似行反例，随后64/128/200K。每档满窗三深度随机事实、近干扰多针、多段证据拼接、深位置代码修改、跨两个turn索引恢复。不能将提前EOS、输出超限、修改错误归类为“能分配”成功。固定 prompt/needle 位置、答案精确匹配，不靠改提示把历史失败冲销；对同一失败与至少两参考实现比较。

### 10.4 PR #83：对 CUDA Graph 中长窗 DSA indexer 做精确的有界网格（新增重点）

[PR #83](https://github.com/alesha-pro/Tundra/pull/83)，merge commit [fab18aa638c57b4daef664b8fe01c145103aa6b6](https://github.com/alesha-pro/Tundra/commit/fab18aa638c57b4daef664b8fe01c145103aa6b6)，[nc_kv_codec.cuh L95-L135](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/nc_kv_codec.cuh#L95-L135)，[nc_kv_cuda_test.cu](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/nc_kv_cuda_test.cu#L125-L149)。这不是模糊“persistent kernel”概念，而是一次具体的、输出不变的网格变更。

原 decode graph 为支持262144分配上限，将 index score 的网格形状按容量固定。每 CTA处理4个keys，旧网格每query 65536 CTA，8K实际只有2048有效，绝大部分空block仍有调度成本。补丁针对 recorded native path 将grid capped到2048 per row，通过grid-stride遍历所有live keys。非recorded prefill仍按实时长度直接launch；未填位置不写。模型注意力仍评估所有真实因果key；不是裁剪DSA候选数，也不改变QSA block topk。

| 实填（总预留262144） | 旧固定CTA/query | 有效4-key groups | 若cap2048 | 平均实际每CTA loop |
|---:|---:|---:|---:|---:|
| 8192 |65536|2048|2048|1 |
| 32768 |65536|8192|2048|4 |
| 131072|65536|32768|2048|16 |
| 204800|65536|51200|2048|25 |
| 262144|65536|65536|2048|32 |

实际 hardware wave、SM occupancy、grid/row维度、等待并不按CTA比例线性变化；8K减少大量空block可预期收益，200K时只减少约14336个空CTA（以262144容量为例），大量真实打分仍不可省，过低cap还会降低平行度。若只预留204800，旧固定CTA51200，实填200K几乎无空CTA。先看实现实际grid和trace：NCX [ncx_main.cu L4573-L4605](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_main.cu#L4573-L4605) 另有 live p0+T 评分调用，不自动等同 #83 native graph问题。Astral新实现应在设计时避免固定上限空launch，采用运行时live length设备状态、分桶graph或cap＋grid-stride的方式。已有 Qwen4 TOPK_SEG / split QSA 路线不重复实现，仅当 trace 证明同类空CTA才开放小试。

原 PR 报告：3×3090+1×3090Ti，TP4、215W、MXFP4/MTP3，ctx262144、chunk2048，before/after/after/before, 每组三轮中位；实填8K decode约230–231→268–269 tok/s（约+16%），32K约181–182→203–204（+12%），prefill/VRAM基本不变。11个greedy fixture共2816 token一致，其中实际8K触发索引的有3个；另有84行score对照截至262K、padding保持NaN证据。没有单4090、同GSQ或真实200K增益证据。这个实验比纯 marketing 数据可信，因为控制变量与数值测试明确，但不能把这些比例当本站收益承诺。

**实现及A/B：**
- NC-04初期保留 exact index eager baseline（O(live_size)），带 FP32 reference / KV row尺度的原生打分；先做 CPU index映射证明所有live位置恰好写一次、tail不写。graph variant只变网格调度，不变score计算顺序/舍入、merge tie、mask规则。
- 控制组 I0=eager live grid，I1=capacity fixed graph 如果确有必要，I2=capped graph（512/1024/2048/4096 sweep），I3=仅实际长度桶的 piecewise graph，不以四卡常数强制4090。对同一实际位置、row数1/2/4/8，要求score per-row与reference严格一致；单测从2047/2048/2049、非4整除、cap前后、131072/204800、原生 top2048 的 ties 及末尾、未来位置、MTP拒绝、prefix续写和无效epoch。
- 记录 CUDA graph key 和地址（以model、shape、slot generation、alloc state签名），动态 current_position+live_length由设备状态显式读取；不能将上次的长度固化为当前值。target和draft不共用可写index空间，multi-row causal有效长度不同，按各自行判断；padding刻意填 NaN/sentinel 防止读陈旧数据。取消时不得将尚未录入K/V的score视为有效。
- 分别测 unprofiled 壁钟；用 Nsight Systems 统计实际grid size、kernel start/end，必要的 ncu 仅用于计数，不能用 profiler 内的时间代替正常性能（用户 W62/W63 v452/453 已证）。先看 index score 核暴露时间占比 f。如果其加速 s=2，整体上限 T_new/T_old=1−f/2；f至少6%/10%/20%才可能节省3%/5%/10%整体时间。若实填200K的自身核或端到端退步，回退对应长桶，不与其它变更打包。实际≥3% model time 且任务时间不恶化才启用；如果只是防止最大ctx图空转或OOM而非持续加速，可单独记为稳定性改善。
- 以 CPU synthetic index fixture先实现，封闭 target exact postcondition；device test仅在NC-02完成后、批准GPU窗口中运行。每个候选默认 off/exact eager路径可恢复，新的graph variant不触碰生产Qwen4或历史L3。

## 11. NC-05：原生MTP闭环、精确验证与收益门

官方 n_layers1/depth3、target_activation_layers=-1；MTP独立Q8_0 embedding、routed MXFP4、Q8_0 output及一层DSA。原target最后hidden与下一token embedding等输入组合必须按原参考实现，不能用Qwen4的HC MTP或DFlash taps。 [官方spec参考](https://github.com/mistral/Mistral5-NemoChonk-Preview)、[GGUF MTP说明](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF#speculative-decoding)。

实现顺序：
1. MTP off目标模型pass; native draft standalone 单步与官方/同文件ref compare。
2. 1 draft -> target verify，接受0或1、anchor/correction/EOS；确保target-next token与plain合同一致，再扩展2/3 proposals。
3. 定义事务：`begin(anchor, offered)` snapshot GDP/conv；target verify逐位置保存必要state及索引，draft cache独立；`commit(accepted)` 按模型语义实际提交anchor+被接受的连续前缀/纠正token；`rollback()` 删除未接受K/V/index、restore/replay GDP+conv、清除draft悬挂页并restore RNG/position。避免target或draft在回退后读到未来非法index；不重复commit anchor。复用 `StateTxn` 的逻辑边界，逐设备state正确性重新验。
4. 目标采样：greedy要求严格等同plain；非零temperature、top_p和min_p使用正确目标分布与rejection correction或原引擎经证明的position seed合同，不能仅从top-k里挑草稿；MTP仅影响候选与成本，不能变更目标概率。模型参数未知的采样回退到非投机，保留功能。
5. 测 accept0/1/j=0...k/full、草稿碰EOS、下一轮强制校正、断开/取消、前缀热恢复、会话位置超过32768/131072/204800。比对下轮状态digest与plain，同seed 256/1024 free-running；对采样分布不能仅靠单seed输出一致证明分布无偏。
6. A/B：同total GPU budget，plain与MTP1/2/3；若额外MTP占2.69GiB挤掉hot cache造成PCIe miss增加，可能关MTP更快。另计CPU embedding读取；只有full original draft通过后再考虑draft专家RAM tier节省显存，不裁掉目标专家、草稿专家压缩需单独验证速度/质量。
7. adaptive draft width按context、accept EMA、真实exposed verify和proposal成本选择。当前轮预计每commit成本高于plain时降档/停；不以高acceptance率必然等价速度。作者CPU短例 IQ2_XXS + T1接受率：数学58%、代码43%、prose32%；不是IQ3_XXS或xhigh。固定目标温度0比较短/长；真实 pi/Codex sampling分别测。

若短context有益、长context负益，可在profile按独立经验证阈值关MTP，不改变主目标状态字节/采样。候选从MTP切换plain需要确认同一target cache与RNG完全保持；若存在artifact template、模型权重不同，则不复用cache、冷prefill。

### 11.1 Tundra NCX DMTP5 与原生MTP 的身份和资源对照

[NCX dmtp](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_dmtp.inc#L42-L109)、[独立 proposal/verification](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_dmtp.inc#L661-L694)、[sampled opt-in](https://github.com/alesha-pro/Tundra/blob/d32af75c8d5c337d5fe0dfb301ba28fb68e3ea30/engine/src/nemochonk/ncx/ncx_serve.inc#L841-L875)。NCX 使用自有 DMTP5 .strata，省略七个草稿index tensor，有界约8K INT8 ring、轻量代理 output、由配置和GPU预算决定的草稿专家驻留；不等同官方 native MTP GGUF 单层递归 proposal。当前 NCX sampled 路径另有 NCX_SPEC_SAMPLED=1，按目标采样与RNG推进到首个mismatch；不能把 native SM86 README 的 greedy 限制泛化到 NCX，也不能由 opt-in 现有代码直接宣称采样分布、200K及rollback均正确。

真正值得借的是两个设计原则：(a) 草稿可以独立选择轻量且受限的历史/专家容量，目标路径保持完整；(b) 记录每轮 N_offered、N_verified、N_committed、target correction、draft reset 后的全部状态与时间。模型原生 MTP 是本计划正式首发候选，应先验证 exact native sidecar；DMTP5 不作为首个依赖、也不把目标 K/V 截至8K。若原生MTP通过但净成本过高，可另立 NC-05-D shadow proposal 比较有界 draft cache/不同草稿后端，在完全同目标权重、完整200K目标KV、同采样/同总显存下比较。需要单独资产许可与校验结果。

以每轮有k行proposal，预计实际提交 a，T_round=T_propose+T_verify+T_exposed_dma+T_commit/fixup（不重复计入已包含的时间）。实际 ms/commit = sum(all round end-to-end) / N_committed；B0 plain从同模型与contexts取。高草稿接受率仍可能挤掉2.69GiB hot pool，导致更多冷专家等待。离线先对相同 8K/32K/131K/204.8K 统计拒绝成本、每轮committed与同专家权重复用。最终报告原生MTP1/2/3 与off对照；NCX DMTP5作为单独列并明确模型文件、窗口、采样、约束。

## 12. NC-07/08：真Agent、生产隔离和质量门

### 12.1 独立服务和接口

模型第一版只支持文本，单GPU单session，明确model-id、ctx上限、min_p、Mistral low/high/max。pi默认xhigh时映射max，保留原始请求字段/生效tier用于审计，不伪称与原Qwen4的xhigh等价。REST兼容参考Chat/Responses当前协议：流式tool_call参数JSON和id分片、reasoning与answer分离、工具结果role、EOS/stop、取消断开、长prompt超限错误和max_output剩余处理。首期既有Qwen4/API模型目录不变，实验port127.0.0.1仅本机（18761作为示意，检查冲突）；不要默认开放外网或写入真正服务配置。待模型正确、部署授权后新增独立model provider，模型切换重建cache；不能把现有134K Qwen prefix直接搬Nemo。单会话不代表无需处理断开/恢复，context身份必须保留，model_version/quant/cache layout/precision/effort不同都需要明确的有效性规则。

### 12.2 测试矩阵与建议上线门（预注册后不可事后松绑）

| Gate | 指标 | 最低合同 |
|---|---|---|
| G0 权重/配置 | 所有实际tensor/type/hash/shape、MTP文件、模板 | 100%已校验；未知dtype拒绝 |
| G1 primitive | CPU↔GPU oracle、router ids/rank、quant unpack、GDP/DSA等 | 固定reference及容差；所有确定性route exact；0非法地址/NaN |
| G2 模型 | greedy plain vs same-file ref | 逐层和输出；先要求同实现路径bitwise，跨实现误差有归因并预注册，不强行改参考 |
| G3 缓存 | 不同cache大小/冷暖/async on/off、强制evict/CPU-GPU | 同一后端相同数值语义的固定seed、slot generation/状态一致；0替专家 |
| G4 上下文 | 131072、204800**真实填满**，多深度/近似行/多处补丁 | 相对同权重高精度参考非劣，失败不筛除；没有原生质量则不宣称长窗过关 |
| G5 MTP | greedy/parity及采样分布，接受/拒绝/EOS/拒后续写 | 无target语义变化，出错回退plain，额外收益≥3%实际模型time且任务耗时不恶化 |
| G6 性能 | cold TTFT、prefix-cache增量、plain/spec decode、P50/P95、秒/成功 | 参考§6，真实配对任务；缓存/内核候选改善≥3% |
| G7 资源 | full-context allocated/reserved/peak/idle，PSS/majorfault，H2D/SSD | 无OOM、无swap、稳态不从SSD读专家、可观察余量 |
| G8 真实agent | 代码修改/隐藏测试/参数语义/目标文件状态/结束格式 | 模型能力相对同文件参考不降低；Qwen4生产实用性独立比较 |
| G9 稳健性 | 2h 130K与200K多轮会话、cancel/EOS/prefix, 无泄漏 | 0进程crash、0数据错乱、状态回放、显存/RAM稳定；任何不满足未通过 |

质量基线分三类，不能混成一个口径：(a) 同一GSQ GGUF，固定高精度KV、exact router、no draft 的正确实现对候选后端；(b) 原始MXFP4或更高质量权重在独立有条件环境的代表用例，以归因量化本身能力损失；(c) 现行Qwen4 xhigh真实同任务的实用挑战者对比，允许不同模型答案但必须严格验证目标语义。高/Max档与Qwen4 xhigh按实际设置分别记录。

任务至少使用已有TaskBench 55题和现实代码Agent样例的授权保留集，按中短/长/多工具难度分层，扩展独立repo和相似符号负例；报告每个失败、超时、无输出与格式问题，不能仅统计有输出的case。初筛每臂≥30 paired tasks，最终目标至少55×5（与旧测口径同组size，但新模型真实xhigh/max），按任务/会话聚类bootstrap，非劣门建议点估计不下降、95%下界≥−1pp；若统计功效不足，则不能宣称1pp非劣。对2.75若质量不逊且实际秒/成功显著改善或3.0无法稳定满足200K，才选更小档；不要只看作者99%均分。最终prod候选还应检查相对原Qwen4在复杂任务能力上的增加是否抵销更慢的解码/TTFT，如果没有，就只保留独立实验模型。性能用总尝试时间/成功数（失败时间计入），token/s仅辅助。

### 12.3 预算、执行顺序与停机条件

本次不执行任何部署。用户后续发派时先同步最新ledger复核已做内容，固定snapshot并在独立worktree/分支NC项目，NO_GO有记录不重复。每GPU window前确认停机授权、恢复步骤、原服务健康与测试资源，不更改prod；时间只是预估工程量而非承诺，代码量取决于GPU math和模型正确性。

| 里程碑 | 工程建议 | Gate 与停止 |
|---|---|---|
| M0 外部可行性 | 0.5–1天，先dry-run再跑参考8K/32K/130K/200K；下载和prefill耗时另记 | G0/G4初筛，不通给具体日志，不急转自研性能 |
| M1 loader/CPU math | 1–3天，tensor目录、shape、tokenizer、CPU oracle，现成IQ类型覆盖 | G0/G1；无法匹配原公式时禁止写fastpath |
| M2 GPU exact target | 3–6天，逐kernel→模型短窗；全量GPU计算+简易RAM搬运 | G1/G2，无真实GPU前只算NOT_RUN |
| M3 异构热cache | 3–6天，slot/event/双缓冲与shortcut；trace+microbench | G3，端到端至少能稳定交互 |
| M4 长窗pre-fill/index/KV | 3–5天，131K/204.8K、workspace、prefix、近似行 | G4/G7，不删context/破坏语义 |
| M5 native MTP | 2–4天，逐depth复用、拒绝回滚、质量/显存 | G5；负收益默认 off，不阻M4 |
| M6 稳健/API/实用对比 | 2–4天，真实Agent，多轮、2h稳态、隔离测试 | G6–G9，报告说明模型取舍 |
| M7 仅条件优化 | CPU cold kernel、KVarN tail、predictive prefetch | 触发瓶颈才写小PR，收益<3%关闭 |

粗略约2–4周工程周期，多路代码/测试可并行，但GPU仅一张，运行串行批准窗口；不要为了时间牺牲正确性。Gate可分小PR：loader和tests→exact GPU→异构→long ctx→MTP→优化/服务，既有测试必须全通过。默认新flag off，待独立profile配置+授权。保留旧版本binary/模型manifest、cache独立命名空间和旧prod启动命令，以便退出实验后恢复，已分配状态全部释放；进程崩溃不应影响旧服务配置。

## 13. 可直接派发的任务票与验收清单

每票写入独立研究目录与新ledger条目（原历史不改）；每个 receipt 含代码commit、模型SHA、config、context实际token count、RNG/采样、temperature/effort、cache大小、kernel variant、peak memory、GPU小时、成功/失败、原始日志链接和当前判断。先锁参考与baseline，再派实现与验证；实现者不能自己改写验收门。

### NC-00 控制组
- [ ] 00-01 固定HF revision/sha256/原始配置/许可，完整下载前确认空间。
- [ ] 00-02 读取引擎/台账最新commit，验证4090/CPU/NUMA/PCIe/RAM真实条件。
- [ ] 00-03 固定chonk reference launcher及engine，先print-cmd，无生产改动。
- [ ] 00-04 测同GGUF MTP-off 8K/32K，对照artifact hash、输出和数值。
- [ ] 00-05 131072/204800真实填窗，cold/expert warm/prefix warm分组、原始回执。
- [ ] 00-06 2.75/3.0备选路径，MTP等总预算控制、失败记录。

### NC-01/02 模型与精确GPU
- [ ] 01-01 真实GGUF目录1048 tensors +29 MTP；统计每dtype/stride/实际byte。
- [ ] 01-02 配置72操作映射40block，32GDP/8DSA/28MoE/4dense。
- [ ] 01-03 独立Nemo model kind及tokenizer/tool/effect template对照。
- [ ] 01-04 CPU mmap backing，拒绝未知type/错shape/错误offset。
- [ ] 02-01 两投影expert oracle，所有IQ混合类型 up/down 1/2/4/8 rows。
- [ ] 02-02 router true top10、ties、bias/weight/latent norm、fixed reduce。
- [ ] 02-03 squared ReLU + clamp、wide residual数学。
- [ ] 02-04 GDP3 3 Householder+conv、step/chunk/snapshot parity。
- [ ] 02-05 DSA N≤2048/超过阈值、single K index、sparse gather正确。
- [ ] 02-06 head/greedy logits逐层比对及32K整序列；SM89真实test。
- [ ] 02-07 旧Qwen4/Inkling完整CI regression。

### NC-03 异构专家
- [ ] 03-01 实际packed值/slot manifest按dtype+shape+stride验证。
- [ ] 03-02 bounded pinned staging/cuda stream/event，比同步复制。
- [ ] 03-03 known-route shortcut提前读取，避免无谓全局同步。
- [ ] 03-04 epoch+lease+evict correctness，重复miss并入LOADING。
- [ ] 03-05 注入延迟copy/取消/换页/乱序完成，固定rank结果。
- [ ] 03-06 8/10/12/14/15/16GiB cache扫，memory safe envelope。
- [ ] 03-07 短与长域切换、LRU/LFU/S3-FIFO同预算，cold/warm拆分。
- [ ] 03-08 prefill mixed IQ group load-once，记录实际fastpath。
- [ ] 03-09 CPU冷专家可选，AVX flags/线程/NUMA/time/correctness。
- [ ] 03-10 总H2D及exposed wait / committed token，原生路由零替换。
- [ ] 03-11 full RAM稳态major faults/SSD bytes=0工作目标，不因锁页驱逐。

### NC-04/06 长上下文、KV
- [ ] 04-01 BF16原生ref与FP8 scale/index独立映射，actual padded allocation。
- [ ] 04-02 chunk 128/256/512/1024预算，低临时矩形的stable global top2048。
- [ ] 04-03 2K阈值与块边界、TopK tie/位置/causality。
- [ ] 04-04 8/32/64/128/200K真实token fill，输出预算与tag。
- [ ] 04-05 近似行/同名函数/多needle/多文件Agent及深位置回合，全部原始失败保留。
- [ ] 04-06 prefix延续/cold replay/park/unpark不丢index/GDP状态。
- [ ] 06-01 仅有客观资源瓶颈才验证KVarN/FP8K history V4+FP16 tail。
- [ ] 06-02 固定hot池与节省后扩大hot池两组，quality and time双门。

### NC-05 MTP
- [ ] 05-01 原生MXFP4/Q8_0独立权重，禁止与target别名。
- [ ] 05-02 depth1/2/3 ref逐步输出+last hidden合同；MTP状态独立。
- [ ] 05-03 target-first verifier严格采样/min_p/RNG合同。
- [ ] 05-04 accept0/partial/all、EOS、连续reject、取消、超32K/130K。
- [ ] 05-05 GDP/conv/DSA payload/index + draft position 事务恢复，下一轮plain一致。
- [ ] 05-06 全长MTP分配、同GPU预算off/1/2/3，算出每commit真实成本。
- [ ] 05-07 adaptive窗口关闭规则有长窗实证，不借DMTP跑分。

### NC-07/08 生产候选
- [ ] 07-01 model-specific Chat、Responses SSE、tool fragments、reasoning与effort。
- [ ] 07-02 独立model/provider/cache identity、localhost独立端口。
- [ ] 07-03 55任务及近似符号保留集，真实max vs Qwen4 xhigh对照。
- [ ] 07-04 timeout/无输出全部计入失败和wall，按任务聚类置信区间。
- [ ] 07-05 131K/204800 2h长稳态，无OOM/SSD miss/crash、日志与恢复证据。
- [ ] 08-01 所有feature flag关闭可回退，原有生产配置/weights不变。
- [ ] 08-02 分PR review、单测/CI与GPU质量门，既有历史不覆盖。
- [ ] 08-03 明确哪档权重/哪种KV/是否开启MTP及具体证据。
- [ ] 08-04 上线另获批准，不从本计划推导权限。

## 14. Qwen4 主线：v0.3.1 新证据、与现有实现的差异和两项独立探索

这一章只做本轮增量，不重复此前 FROST/MultiFloat/OptiQ 等字节量化文档。现有 Qwen4 是 GSQ-RCO IQ3_S 混合 experts、Swift overlay、FP8 KV、现有 DFlash2/DSpark2、resident expert grouped 路径；基线不是Tundra FROST、UD 或全统一Q4，也不是未部署Z10。v563 merge 18个PR中的5个、13个拒绝，机器代码未变；自测 1083/1083、102/102及既有HTTP13+24不代表多轮Agent已经完全验收。v562 Z10专家量从12.219→14.209GiB，增加1.99GiB，并不因质量点估计增加就成为默认；high 的55题秒/成功127.1 对93.1，双长窗余量仅83MiB。用户默认 xhigh，不能用 high 结果代替。

### 14.1 性能事实：v0.3.1 主要改善 prefill，而非持续 decode

[FROST.md release L119-L154](https://github.com/alesha-pro/Tundra/blob/c45443fc4e85abad72cf1b936d838a300753f86a/docs/FROST.md#L119-L154)。3090 300W、32K INT8、全10240 slots resident、3次中位数、16 warmup、短写作/数据库恢复生成128。原 Tundra FROST3.5 v0.3.0 prefill 2K4207→v0.3.1 4585.76（+9.0%），8K 5731→6140.93（+7.15%），plain 176.6→177.58（+0.55%），spec238.2→239.84（+0.69%）。跨版本独立中位，未逐因素消融；不是4090真实xhigh。

| v0.3.1 | 8K PP tok/s | plain tok/s | spec tok/s | 实际接受(含target)/round |
|---|---:|---:|---:|---:|
| FROST3 |6113.43|176.89|238.98|2.21|
| FROST3.5 |6140.93|177.58|239.84|2.17|
| FROST4 |6019.10|173.09|187.46|1.71|
| UD-IQ4_XS |5953.49|182.54|214.19|1.94|

FROST3.5 plain 比UD慢约2.72%，但spec快11.97%，接受长度也+11.86%，因此不可把草稿速度全部归因于更高效 CUDA kernel。FROST type160 gate/up实际3.75bpw、type161 down4.625bpw（约4.04 routed），18.28GiB主weight、CPU PLE约10.73GiB，与用户混合GSQ不同，质量和缓存也非同合同。不用新格式换权重，不重开FROST整体量化实验。

[Tundra FROST cap case](https://github.com/alesha-pro/Tundra/blob/c45443fc4e85abad72cf1b936d838a300753f86a/docs/FROST.md#L60-L86)：3090人工上限 11600/15500MiB、30-token prompt、64生成、8 warmup，连续三次，保留cache不复用prefix。12GB32K FROST3.5 4224槽，首次plain104.95/spec141.69、中位110.25/168.51；16GB32K 6784槽，首133.50/209.49、中位152.06/271.88；16GB128K 6016槽，首125.96/192.42、中位145.09/243.90。128K是预留不是真实长上下文。6种placement共1440 greedy ID同placement草稿开关一致（含2K/8K invoice），不是放置方式之间 exact 不变量。说明§9.6的mapped fallback必须在用户环境独立验证；Qwen4全驻留并没有这个已知瓶颈。

### 14.2 Q4-T01：现有 IQ MoE 分组中的短专家组 slot 浪费

新 Tundra [frost_prompt.cu L37-L57](https://github.com/alesha-pro/Tundra/blob/c45443fc4e85abad72cf1b936d838a300753f86a/engine/src/q4_lite/frost_prompt.cu#L37-L57) 根据 n>=24×experts 走J4、>=12×experts走J2；[frost_kernel.cuh L264-L315](https://github.com/alesha-pro/Tundra/blob/c45443fc4e85abad72cf1b936d838a300753f86a/engine/src/q4_lite/frost_kernel.cuh#L264-L315) M32 reuse同一个解码片段供四组8行。仅其 prefill 特定单split，不是任意verify width/weight format通用。用户本地 [dense.rs L151-L157](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops/dense.rs#L151-L157) IQ routed已经有64/128 slots；[iq_gemm.cuh L522-L555](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemm.cuh#L522-L555) 已用8warp和 fused SwiGLU；32×32 dense 小型并不是同专家的32-row kernel。现有≤8 merged验证和prefill expert sorting也不是本轮创新；因此只调查 **真实短专家组形状是否浪费了执行资源**，若无证据不写CUDA。

CPU shadow 记录真实 route trace 每层 E expert jobs，hist bins1–8/9–16/17–32/33–64/65+，分别对decode、verify width1/4/8、prefill chunk128/256/512/1024和真实主+子都统计。对每组记录选择的 kernel/tile、row/warps 实际占用、尾部padding、处理数学类型、有效FLOPs、GPU profiling off wall，不能只以物理空slot估算性能，因为同一tile共享权重时很多空slot未必消耗等量时间。现有 #93 v563是load-stage skip半expert，与计算tile不同；#100 100K TTFT .997 没达到.995，#108 1.008 / .0077更差；不以“再优化prefill”重开已失败假设。只有短组的暴露实际核时间占成功任务模型计算≥15% 或明确≥3%端到端潜力（按照实测局部可加速幅度），才进入 GPU 小窗口 A/B。

| 试验 | 条件 | 分析 |
|---|---|---|
| QT1-A | 当前dispatch，固定GSQ weight、xhigh配置、KV、draft、context | 逐层route及shape receipts |
| QT1-B | 仅对经trace证明的短组新增或复用窄tile（16/32/64），保持原回退 | 同dtype、相同累计次序、相同SwiGLU数学 |
| QT1-C | 对真实大组保持原有128、仅短尾拆own launches vs同kernel分支 | 计入CTA调度、graph节点和额外搬运 |
| QT1-D | 真实8/32/130/200K，主1+2短子代理/单会话，prefill与verify separate | 现有M4b/M4c质量门和双长窗容量不退化 |

公式：若该算子占真实无 profiler model wall 时间 f，局部加速r，最佳总耗时下降 f(1−1/r)。当 f=10%、r=1.2，仅1.67%模型时间；f=20%、r=1.2，3.33%；若任务中model约1/3总成本，真实用户wall约只省1.1%（除非该路径显著影响TTFT或关键任务）。v518 任务模型占28.7/86.7=33.1%；v562新口径另有数据，不把这项外推为v563。拒绝纯microbenchmark收益。阈值≥3%真实model compute且完整任务不变慢；若想作为日常默认优化，建议真实秒/成功≥3%、paired CI不跨0。短组与Nemo的两投影数学不同，只复用 shape trace / dispatch 结构，不复制Q4核。

### 14.3 Q4-T02：graph failure isolation 的独立不占GPU优先任务

执行§8.4 的故障注入。建议先在 abstractions 的 unit test 引入假 allocator/capture backend 来验证 lazy graph 现状，若已有足够测试即关闭/不重复。实现者与审阅者分离；禁止直接用全量重启production触发OOM。断言仅新图失败不损坏已捕获的旧图、失败不会把半成品缓存为ready、eager fallback输出和state epoch一致；对begin/capture body/end/instantiate/device allocation error区分内存不足、不可恢复、其它错误。若需要新可选图管理，限制只清 idle/inactive且可选图，借鉴 Tundra bounded reattempt，不清当前或整个cache。原路径预热、L3已拒绝持久kernel的结果不变；本项不是重新开启 persistent megakernel，也无预设吞吐提升。

验收优先：原Qwen全集1083/1083与4组102 token回放基线及HTTP、取消；补充至少以下CPU用例：OOM+无旧图、OOM+有旧图、OOM+在用图、OOM+idle可选高宽度图、失败后第二次仍OOM、begin nonOOM、end nonOOM、cleanup失败、cancel stale generation、重复同key命中，且不引入生产默认行为变化。CPU阶段无需GPU。后续如真有策略变更，获批准的短GPU window验证现有3-session例、长短context、DFlash拒绝、没有新等待与每token内存分配。若纯测试即可关闭风险，保留测试不改行为。

## 15. 最终结论、增量任务票与优先交付物

### 15.1 融合后的新增任务票（附于原 52 项门，不重复原票）

下列 ID 是已有 NC-00～08 的扩展和独立 Q4 两票；全部 NOT_RUN。原§13的任务继续有效。

| 增量票 | 原任务 | 前置 | 实施与产出 |
|---|---|---|---|
| TD-00 | NC-00 | 无GPU：manifest | 固定Tundra NCX artifact、same target SHA、无草稿baseline；批准GPU后4档实填 |
| TD-01 | NC-01/02 | CPU oracle | 原始up/down独立dtype和slab布局；GDP排列对照 |
| TD-02 | NC-03 | trace / exact target | LRU、p/bytes、stall/byte；最大scratch & shrink；物理SSD0和真实暴露等待 |
| TD-03 | NC-03/06 | 实际staging overflow | mapped path、同权重GPU DMA、已验证CPU route；不是默认优化 |
| TD-04 | NC-04 | exact DSA | capped grid-stride、live bounds、bucket、prefix/accept/reject 测试 |
| TD-05 | NC-05 | native MTP通过 | NCX DMTP独立参考 vs native MTP/none，同预算，真实任务 |
| TD-06 | NC-02/08/Q4-T02 | CPU mocks | graph failure isolation，已有能力不重复 |
| TD-07 | Q4-T01 | route shadow | 分组长度、暴露占比，条件性窄tile，保留旧默认 |

新增验收检查（每项均须在 receipt 中标 PASS/FAIL/NOT_RUN；无实测不能标PASS）：
- [ ] TD00-1 Tundra commit/profile、目标原始SHA与chonk相同，含精度/草稿身份。
- [ ] TD00-2 8K/32K/129024+2048/202752+2048 真实填满，cold/warm/prefix区分。
- [ ] TD00-3 外部NCX实际上GPU并计算全部正确专家；任何CPU切换/mapper/SSD回退明确计数。
- [ ] TD01-1 对每个actual dtype抽样 raw bytes、alignment、up/down roundtrip，无二次量化。
- [ ] TD01-2 GDP每层[3,24,D]到[24,3,D] oracle、conv、矩阵更新及求和顺序。
- [ ] TD02-1 Trace训练/holdout分离、完全固定route及权重，p/bytes vs stall/bytes对照。
- [ ] TD02-2 最大专家临时槽、long context shrink及padding/碎片预算，OOM时可回退。
- [ ] TD02-3 并发miss join、cancel、旧epoch、延迟DMA和MTP拒绝后下一轮一致。
- [ ] TD02-4 真实H2D/commit、exposed waits、P95、真实任务wall，不因命中率单独放行。
- [ ] TD02-5 区分文件fallback、page cache与物理SSD；稳态无专家物理SSD读取。
- [ ] TD03-1 若overflow未触发阈值，记 DEFERRED，不编写mapped kernel。
- [ ] TD03-2 若开启，hot/DMA/mapped同packed、same GPU rounding、全部状态与输出一致。
- [ ] TD03-3 真实PCIe映射流量、pinned/RAM压力、P95净改善，退出立即回退DMA。
- [ ] TD04-1 CPU index coverage：每行每个live key恰写一次，padding/NaN原样。
- [ ] TD04-2 SM89 8K/32K/131K/204.8K 1/2/4/8行，各grid配置逐score/topk compare。
- [ ] TD04-3 tie/非4整除/2047–2049边界、live pos、prefix、reject/rollback、eager/graph一致。
- [ ] TD04-4 SM89单卡实测当前实际CTA数量、固定图 vs capped wall；长窗不退化，收益达标才启用。
- [ ] TD05-1 native sidecar文件和NCX DMTP5不同身份、模板、seed、cache账清楚。
- [ ] TD05-2 MTP同总VRAM off/1/2/3，记 rejected rows、真实提交、暴露H2D、P95。
- [ ] TD05-3 近似proposal绝不影响目标完整KV/路由/采样，拒绝及EOS后恢复。
- [ ] TD06-1 CPU fake-CUDA begin/body/end/instantiate OOM/nonOOM/cleanup 准确分离。
- [ ] TD06-2 已捕获/使用中/可选idle图的生命周期与状态保持，bounded retry。
- [ ] TD06-3 GPU条件性故障复测不损state、已有图可复用，正常路径无同步回归。
- [ ] TD07-1 Qwen真 route histogram + kernel/shape/occupancy，判定暴露收益上限。
- [ ] TD07-2 不改编码、router、求和和质量；窄tile与原 dispatch 逐位/严格reference对照。
- [ ] TD07-3 同xhigh、同总GPU预算、1+2 session及长窗实际任务质量/秒每成功门。

### 15.2 跨模型工程组织，第一轮应派发哪些工作

**并行 CPU / read-only 分工（不抢GPU）：**
- Agent A：NC-00/TD-00 下载前清单、Tundra/Chonk 同文件命令和artifact hash验证脚本（仅授权模型目录），冻结公用 fixture、外部baseline口径。只准备，不默认下载或占GPU。
- Agent B：NC-01/TD-01 真实 tensor schema、独立Nemo module最小loader、CPU mathematical reference和layout测试；和A对齐SHA，不影响当前model注册表默认。
- Agent C：TD-02/TD-04 独立 CPU shadow cache及 capping index coverage 模拟、byte accounting；只交离线 trace工具与测试，不开启新的服务。
- Agent D：TD-06/Q4-T02 现有lazy graph CPU故障注入覆盖，确认现有行为即可则仅tests；另提供 Q4-T01 trace采集方案，禁止在实际trace前重写kernel。
- 主审：核验四路固定commit、独立工作空间、单元测试和版本清单，避免多个agent同时修改同一个公共文件。只有经审查的计划才能进入GPU依赖阶段；不是此文档授权执行。

**GPU序列（每一步需用户批准可使用的窗口）：**  
G0同文件黑盒/短窗 → G1 SM89 exact kernels → G2 端到端无draft短窗 → G3 异构 cache + shortcut + shadow策略候选 → G4 真130–200K（先raw high-quality KV，再capped DSA独立单项）→ G5 原生MTP → G6 Agent长稳态与部署候选。Qwen graph测试为独立CPU任务；窄tile只在影子数据触发时安排小窗口。每一阶段单PR/小实验；先验收再叠加，失败退回上一个通过的快照。如果预算不足，保证原生exact目标功能和稳定性，后移速度项。

**工作包依赖图：**

- NC-00 / TD-00 + NC-01 / TD-01 + TD-06（可并行）  
- NC-02（CPU/SM89 exact） → NC-03 / TD-02（hot cache） → NC-04 / TD-04（full window）  
- NC-03 触发瓶颈 → TD-03（条件）；NC-04 真实资源不足 → NC-06（条件）  
- NC-04 full-window通过 → NC-05 / TD-05（MTP） → NC-07/08（候选）
- 当前Qwen主线 → TD-07 shadow；独立达到门才进入GPU，不能拖延新模型。

### 15.3 统一实验记录与可解释性能目标

对每个测试留机器配置/driver fingerprint、engine commit、artifact SHA、精度与模板、context总数/输入/输出、真实采样和seed、cache总预算、各级read bytes、slot状态和峰值、正常/trace分离、decode wall/commit、TTFT、seconds per success、失败全部耗时。原历史门保持，所有改进以新的 append-only receipt 表示；不要将 v563 主干通过CI写成实际生产服务已切换。

95B 优先目标是可稳定完成130–200K真实Max编程任务，不能预设120tok/s。如果80%字节命中、8ms其它完全串行，模型估算约42 tok/s；90%约63 tok/s；95%约84 tok/s；若部分重叠则更高，计算分布不同则更低。不是实测范围。先以实际 90%+ byte hit、暴露H2D和每任务成功率为诊断，而非硬设命中率合格。PR #83 外部+12–16%不直接许诺4090，只有底层kernel在真实critical path占比决定收益。Qwen4 继续按真实xhigh秒/成功、主+两子会话P95与容量优先；24GiB不会同时常驻完整Qwen4和Nemo，选择独立profile/独占窗口。质量不退、真正墙钟受益且可回滚才发布。

**我认为这个模型值得正式作为第二条推理模型产品线。** 3.0 BPW 保住作者约99.8%基座任务均分，且其32层GDP/8层DSA使200K的高质量KV成本小到约1GiB。真正困难的是正确实现模型数学和让冷expert访问充分与GPU计算重叠，而不是进一步压低KV。用你已拥有的64GB主存建立精确的canonical压缩权重backing+GPU cache+可观测known-route异步预取，比为32GB机器设计的SSD三级缓存更自然。CPU cold实算是可选策略，但必须按Xeon4216实际数值/吞吐验证。MTP-native应保留工程支持，不强制所有长度默认开启。先验证质量，再看热池和MTP净收益；如果200K长任务本身能力超过Qwen4且能交互，较慢的tok/s亦可能有价值。

建议首个实施派工只覆盖 M0–M2 的最小正确路径及NC-03数据结构/短reference验证、新 TD-00/01/02/04 的 CPU fixture 与 TD-06 故障测试，之后逐里程碑解锁。交付给Agent的原则：**不近似换专家、不删KV中段、不缩水窗口、不以短重复提示代替实际任务、不以改评测标准换PASS**。

附：所有公开源链接在各章就地列出；Tundra 固定版本见阅读指南，早期其他项目固定版本表：NimbleChonk main7c01a6d/release c057595，fast-local72b5c5d，chonk launcher654312d/engine5234e8a，Strata planner0ad1f3d，独立4090审计12b07a8，HF e9144389，官方001e8a39，Astral7e6a0ec、CodexGame f8c5f347。开始真正实现前复核最新变更并将版本替换为本次实验锁，不混用不同版本与口径。

> 本文件是研究与落地方案，全部新增任务 NOT_RUN；未改源码、生产配置、历史台账，未下载完整GGUF或运行GPU推理。模型替换及上线不在本次授权范围。
