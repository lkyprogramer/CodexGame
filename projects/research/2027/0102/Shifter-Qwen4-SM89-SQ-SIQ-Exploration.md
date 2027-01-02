# Shifter 0.3.0 × Qwen4-35B-A3B：SM89 量化与推理专项探索方案

> 2027-01-01 · 研究储备 / 只读审计 · 目标 RTX 4090 24 GiB + Xeon Silver 4216 / 64 GB RAM / PCIe Gen3 ×16  
> 面向仓库 lkyprogramer/inkling-4090-engine、CodexGame 4090-report；不改生产、默认配置、权重和既有台账。本方案的新增任务均为候选，先 CPU 再经门控决定是否占用独立 GPU 实验窗口。
>
> 三路 Astra 6.2 Max 并行专项审计：量化和 SM89 算子、模型质量和显存、运行时和台账。文中标记【外部实测】【台账实测】【源码事实】【推算】【建议/待测】，避免把任何一个局部结果误写成现机收益。

## 1. 执行结论与排期

**建议：值得独立探索，但不是把完整 Shifter 栈并入 Astral，也不是直接以 SQ4 替换现用 GSQ-RCO。** Shifter 真正有意义的技术是重新设计权重的表示，使局部权重适配被编码进整数操作数，在更大的 K 维度上累积整数乘积，而不是每个小组做浮点缩放；这可能同时减少质量损失和 prefill/verify 计算开销。对于 Ada 的小 M decode，仍需要看解码码本、内存布局、在线旋转、路由分布和访存，不能照搬 Blackwell 的宣传。

| 优先级 | 任务 | 价值 | 进入下一阶段条件 |
|---|---|---|---|
| P0 | SHF-00 固定模型、量化和运行时身份 | 防止比较到两个不同模型/草稿/配置 | 真实重量、精度、布局、数据和模型卡一致 |
| P0 | SHF-01 SQ/SIQ CPU oracle 与逐层误差 | 研究能否以更少的专家字节达到 Z10 质量 | 同一 BF16 参考、同字节、同校准集，不累计误差 |
| P0 | SHF-02 原版 Shifter SQ3 独立端到端对照 | 独立证明是否能在 4090 上实现质量-速度-容量新 Pareto 点 | 32K 单路通过，再测长会话；不抢当前窗口 |
| P1 | SHF-03 精确 packing 与全 K INT8 计算 | 单独分离存储格式和 A8 近似，考察 SM89 上的实际增益 | CPU 数值闭合，实际 replay ≥3% 整轮收益 |
| P1 | SHF-04 分层专家选择与混合格式 | 从 Z10 +1.990 GiB 和长输出代价中寻找更小、更好的候选 | 同预算质量恢复指标和真实任务质量门 |
| P1 | SHF-05 MoE 临时缓冲分区与 DFlash2 验收 | 优化真实多会话而不是短单路跑分 | 当前主模型先通过零损正确性/容量门 |
| P2 | SHF-06 真实 Agent 主+子并发及长期压力 | 验证整个任务完成时间而非 tok/s | 只测通过上面门的最佳一臂 |
| P2 | SHF-07 集成选择与回滚 | 输出决策和原始回执，不新增强制默认 | 冻结规则、独立复核、用户单独批准 |

最先做 SHF-00/01 的 CPU 工作。GPU 上优先尝试 SQ3_K_XL 的隔离对照，而不是最高精度 SQ4_K_XL；SQ4_K_S 仅作官方性能复现，SQ2_K_XL 是容量压力的次级对照。不要启动一整套新量化训练之前就更换生产。第一轮可以只下载小样本张量/元数据，绝不需要下载所有 26–55 GiB 模型。

## 2. 固定证据，区分版本与本地实际

### 2.1 外部身份

- [Shifter v0.3.0 正式版](https://github.com/yufenghuang/shifter/releases/tag/v0.3.0)，2027-01-01，commit `54cc1417828fd81e6ec5a3067dd222dda428a693`；[固定源码](https://github.com/yufenghuang/shifter/tree/54cc1417828fd81e6ec5a3067dd222dda428a693)。
- [main 固定 32fbc213](https://github.com/yufenghuang/shifter/tree/32fbc213abfea5aad289b7320ccced3d56f0528d)，与 tag 之间仅文档变化，包含 3060 新数据，不混作新的 kernel。
- [Shifter Quantization 论文 v2](https://arxiv.org/abs/2611.33080v2)，2026-11-25；论文是 Qwen3 系列等的机制与实验，不等于 2027 Qwen4 权重或新版本全栈实测。
- [作者模型仓库](https://huggingface.co/hif1000/qwen4-35b-a3b-gguf)、[固定模型说明](https://github.com/yufenghuang/shifter/blob/32fbc213abfea5aad289b7320ccced3d56f0528d/docs/models/qwen4-35b-a3b.md#L18-L61)。下载前单独固定 HF revision、每片实际文件哈希与 GGUF metadata。
- 仓库代码许可证 Apache-2.0（附第三方声明需逐文件核查）；模型卡 Apache-2.0，独立草稿保留原模型版权及声明。论文 CC BY 4.0。不能因为同名 Apache 就忽略派生文件来源、NOTICE 和实际权重授权。移植算法与直接拷贝源码分别记录。

### 2.2 自家基准（截至本次读取）

本次重新读到 [引擎 main 7e6a0ec](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201) 和 [台账 v3.0.563 f8c5f347](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L1-L45)，已经不是此前巡检的 v561。

| 本地事实 | 证据与影响 |
|---|---|
| v563 处理 #91–108，收 5、拒 13；main 未部署 | [回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md#L9-L41)：内核机器码不变，GPU 自检 1083/1083，现用专家及 Z10 各四组 102/102 输出一致，CI 通过，真人多轮 NOT_RUN；#108 每 token 慢约 0.8%，#100 长 prompt 仅快约 0.3%，不应重复优化。 |
| 现用 3-bit 专家仍默认；Z10 未部署 | [v562 真实任务结论](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_mx_tasks_20270101/README.md)：55 题 high，Z10 10 遍 vs A 17 遍。超时均失败 88.4% vs 85.7%，+2.7pp 95% CI [−0.1,+5.4]；若超时结果正确算通过 +3.1pp [+0.4,+5.8]，按冻结规则取较差判定 BETTER, NOT PROVEN ON TASKS。 |
| 更高精度也可能多产生输出 | Z10 每解决一题模型时间 53.8 vs 41.2s、墙钟 127.1 vs 93.1s、工具 71.1 vs 49.6s；输出 21,045 vs 16,546，思考 14,305 vs 10,233；2.43 vs 2.36ms/token。单 token 仅慢约 3%，但每成功任务墙钟慢约36.5%。不把 KL 当终点。 |
| Z10 专家 14.209 vs 12.219 GiB，多 1.990 GiB | v558 QX5 KL 改善恢复 1.005 [0.912,1.118]，30–34 层留原；Z8 差 0.054 未过 0.05 门，Z9、Z7、Z6 各有质量/空间失败证据。复核 [QX5](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_q4k_kernels_20261231)。 |
| 现用专家池 5840 MiB；Z10 曾降至3800 MiB | 3800 两路合计约303K发生换出；4310 MiB 两路合计342,064 token 持续驻留，P90 TTFT 414ms、最大711ms、最小空闲531MiB，未跑2h。[容量回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_mx_near_20261231/README.md#L19-L23)。 |
| KV 精度必须守住 | v561：3-bit V、4-bit V、3-bit V 加变换全部未达标，相对 FP8 额外 KL 最小仍为短 0.0065、长0.0098，门 0.0016。不得靠进一步牺牲 V 精度弥补 SQ4 的显存压力。 |
| 用户偏好 | 默认 xhigh 保留。历史 MQ 只测 high，因此需要另外的 xhigh 同口径评估，不把它们合并当现用能力。GPU 是 Ada SM89，不改现有驱动、生产服务、量化文件与访问接口。 |

现有主模型 GSQ-RCO 不是传统统一 Q4_K 模型：按层混合精度、CPUPLE、QSA、GDN、HC、FP8 KV、自己的 DFlash2/DSpark 与多会话驻留机制构成一个完整契约。Qwen4 非原生 loop 研究路线；不能把不同 loop/模型的吞吐测成同一条曲线。具体生产 binary/config 以部署清单和当次只读身份记录为准；新 main 并非生产部署。

## 3. 量化机制：核心创新与 SM89 边界

### 3.1 为什么 SQ 可以减少计算内缩放

常规 groupwise 权重可写为每组的量化码和缩放：每 32/64 等元素有自己的浮点比例或偏置，不同组贡献不能无条件累加成一个 int32 值再统一乘标量。现有 GGUF IQ 系列还要恢复码本、符号和组级 scale。Astral 的专家 kernel 已经按组展开和整数/半精度混合计算，问题绝不是“没用 Tensor Core”。

SQ 的核心是在拟合得到的旋转/逐输入和输出 channel 缩放基底上，把一组共享的 append bits 和 shift 编进**整数操作数**。对每个权重码 q、组字段 a、r，解码如下：

```text
z = q * 2^m + a
v = arithmetic_shift_right(z * 2^ell, r)
P = clip_to_signed_t(arithmetic_shift_right(v, delta))
```

例如论文 SQ2-G4A1S1，4 个 2-bit 码共用 1-bit append 与 1-bit shift，基础位宽为 2 + (1+1)/4 = 2.5 bpw，另有 channel scales、H512 符号、padding。论文附录给出的 q=(-2,-1,0,1)、a=1 时可重建 P=(-3,-1,1,3)，不是简单补零；负数右移的 floor 规则必须明确。先在 K 维度做整数累积，再施加行和 token 比例，理论上省下 groupwise 浮点缩放/中间累积。输入先做带符号 H512 normalized Hadamard，再按输入通道缩放；每个投影的尺度可能不同，不能随意跨投影共享。
 
参考 [论文 v2 §3、附录 A/B](https://arxiv.org/html/2611.33080v2)。同一组码内部浮点缩放移出不代表“原始 GGUF 转 SQ 后仍逐位相同”：这是一种新的表示和训练/拟合目标，必须从同一 BF16 或冻结教师重新量化，保留旋转、scale、BF16 舍入点。单纯重排 SQ 已有码则可以做到逐位一致。

### 3.2 四个术语必须拆清

| 名称 | 含义与硬件约束 |
|---|---|
| SQ | 基础码 + 共享 append/shift，可紧凑存储，通常在计算时恢复 INT8，使用 GEMV/GEMM 或相应整数 MMA 路径。 |
| SHI | 论文针对 INT4 products 的变体。共享修正可以变成较短的额外乘积。G8 时论文逻辑工作量是 K、1.125K、1.25K（不含数据准备、加载、缩放和修正舍入）。SHI 与 SQ4 GGUF 的具体执行 profile 不可混写。 |
| SIQ | v0.3.0 runtime 另一个码本表示（每4权重 12/14/17 bits，对应3.00/3.50/4.25 bpw 的码流）；它不是 SHI。布局和解码器要用实际 GGUF tensor type 核对，不能根据名称猜位宽。 |
| A16/A8/A4 | 激活精度和权重磁盘精度是两件事。A16 不引入同样的激活量化误差；A8 per-token scale、INT32 accumulation；A4 的截断、修正会造成不同误差。SM89 上特定 A4 fallback 是把 A4 值拓宽到 INT8 乘，不能称为原生 E0M3/Blackwell 加速。E0M3 qualified SM120。 |

源码：[数值契约](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-quant/docs/numerical-contract.md)，[支持矩阵](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-quant/docs/support.md)，[计算 profile](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-quant/docs/compute-profiles.md)。

不能将论文的 W4A4/SHI 峰值直接换算成 Ada 4090 几倍收益。源码中通用量化组件的小 M 路径不等于 Qwen4 executor 的专家路径；实际需要分别确认 M=1（plain）、M=2/4/8（draft verify/多 session）、M=32–2048（prefill dispatch），并按 expert token rows 而非外部 batch size 标记形状。小 M 仍可能受 compact 读取和码恢复占主导，大 M 值得试完整 K 累积；禁止永久展开整个专家银行来换速度，因为内存膨胀会破坏用户最重要的长上下文目标。

### 3.3 已有论文实验与反例

【外部实测】论文的单投影测试 Qwen3.8-27B layer31 down，RTX5090、4096 rows，SQ2 A8 1504.74µs vs Q2_K 4162.47µs；同一权重 SHI2 A4 更快至914.34µs，但输出误差22.971%→27.924%。SQ4 A8 1481.26µs vs Q4_K 2873.24µs，输出误差6.804% vs 6.688%，并非每次质量都改善。两侧 input/output precision 不同，不作为本机 microbenchmark 比率。表8同框 Qwen3.6 35B MoE 结构化 MTP3 784.0 vs NInfer779.6 tok/s，仅1.01×，而 prefill1.81/1.67×；论文没有证明小 M decode 与大 M prefill 同时大幅提升。论文 A4/A8 速度和质量口径必须分别记录。
 
## 4. Qwen4 官方量化与速率：还原宣传数字

### 4.1 模型大小与质量

【外部实测】作者 HF model card 的固定前100个 WikiText-2 test windows 对 BF16 logits：均为语言分布近似指标，没有真实 xhigh 编程任务、长多轮 Agent 成功率和相同 GSQ-RCO/Z10 结果。全表来自 HF，GiB 不是 GB；排除 Engram 仍包含嵌入与草稿等，与只计 backbone 的数不同。

| Shifter 版本 | 下载 GiB | PLE/Engram GiB | 去 PLE GiB | backbone GiB | KL | top1 | 相近 Unsloth KL | KL 相对下降（推算） |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| SQ2_K_XL | 26.15 | 11.03 | 15.13 | 14.22 | .09928 | 87.68% | .11789 | 15.8% |
| SQ3_K_XL | 29.29 | 11.03 | 18.26 | 17.35 | .06351 | 89.93% | .06989 | 9.1% |
| SQ4_K_S | 34.70 | 13.41 | 21.29 | 20.23 | .04630 | 91.28% | .05627 | 17.7% |
| SQ4_K_XL | 34.05 | 11.03 | 23.03 | 22.13 | .038427 | 92.102% | .046872 | 18.0% |
| SQ5_K_XL | 41.77 | 15.80 | 25.98 | 24.92 | .028033 | 93.471% | .034823 | 19.5% |
| SQ6_K_XL | 47.59 | 19.37 | 28.22 | 26.92 | .025145 | 93.800% | .031116 | 19.2% |
| SQ8 | 54.63 | 19.37 | 35.26 | 33.97 | .021738 | 94.243% | .029312 | 25.8% |

其中 SQ3 对比的 UD-Q3_K_XL 为 18.03GiB（去 Engram），SQ4_S 对比 UD-Q4_K_S 21.10GiB，并非完全同字节预算。官方同时说 stock llama.cpp 不能读取新格式。不要假定 HF 自动 GGUF 示例可直接工作，也不要把不同 QSA、PLE、草稿和激活精度当成一个互换的权重文件。[模型卡](https://huggingface.co/hif1000/qwen4-35b-a3b-gguf)。

### 4.2 4090 的 575 tok/s 与 260K 不是同一测试

【外部实测】官方固定文档：
| GPU | 权重 | spec decode tok/s | 7691 cold prefill tok/s | 260107 cold prefill tok/s |
|---|---|---:|---:|---:|
| RTX4090 24GiB | SQ4_K_S | 575 | 24074 | 18649 |
| RTX3090 24GiB | SQ4_K_S | 454 | 11736 | 9558 |
| RTX5090 32GiB | SQ4_K_S | 1025 | 39476 | 36319 |
| RTX5090 32GiB | SQ3_K_XL | 1104 | 40235 | 36673 |

关键脚注：24GiB 的 SQ4_K_S 默认 context=65,536；唯独260K列用 262144 context + 40GiB RAM offload allowance。spec decode 使用 DBlaze-V4 SQ4，六类 Python、JSONL、SQL、CSV、math、prose 任务，不是 plain decode 或同一 260K 历史。prefill 含 TTFT。官方没有在此表证明 260K 时 575 tok/s、双129K 完全驻留、真实长期工具任务有同样速度。

【推算】24,074 tok/s 对应 7691 token ≈0.319s；18,649 对应 260107 ≈13.95s；只能描述发布者测量的时间。现用高思考 Agent 每 token 2.36ms 的倒数 ≈424 tok/s，也不是可以和上述 575 直接相除的相同负载。旧 Q4-16 冷 prefilling 204800 18.3s、无猜测 decode 5.8–6.0ms，属于更早版本，不能充当今日 A 臂。任何提速比例由同一冻结实际负载的 ABBA 评定。

论文原版另有 Qwen3.6 MoE 4090 7.68K prefill 23093.3，structured MTP3 532.3。它说明 Ada 上确实有 INT8 计算优势线索，但不是 Qwen4 0.3.0 的质量/性能回执。权重质量测试不能推出实际激活计算误差；两个轴需要单独测。

## 5. 工件级验证：最关键的新发现

三位代理均已完成。量化专项实际通过 HTTP 206 Range 分别读取三种 GGUF 的头部16MiB（共48MiB），没有下载整模型或运行 GPU。固定 HF revision [962e3ef4c9d678c6a530ce543d3e2a0af9e1582b](https://huggingface.co/hif1000/qwen4-35b-a3b-gguf/tree/962e3ef4c9d678c6a530ce543d3e2a0af9e1582b)，12-31 23:08UTC；[固定卡](https://huggingface.co/hif1000/qwen4-35b-a3b-gguf/blob/962e3ef4c9d678c6a530ce543d3e2a0af9e1582b/README.md)。SQ3 为31,444,539,200 B，LFS SHA256 41fd3ab384a92421694157ed564c63da52f1f18c6dd8e4a3db721e171303eb49；SQ4_S 37,262,048,192 B；SQ2 28,082,256,896 B。后二者在下载前重新核对完整哈希。

SQ3 GGUF v3 header 是 qwen4exp + shifter-ggml-0.1，3171 tensors、265 KV 项；张量目录截至 byte 11,441,906。实际存在 projection_bank_map、source_bindings、per-tensor scales/codebooks/H512 signs、gdn_output_input_order=grouped，依赖 channel-scales-v1/packed-projection-v1/row-domains-v1/signed-h512-v1/siq-codebooks-v1。输出头 [2048,248320] 是 sq6-g4a1s1 + signed-H512，token embedding 是 sq4-g4a1s1 identity、源绑定 host；MTP shortlist 131072。不是将 GGUF 后缀、类型号改一下就能加载，更不是统一3-bit。实际层分配：

| 工件 | Routed gate/up（层号） | Routed down（40层） |
|---|---|---|
| SQ2_K_XL | 全40层 siq3.00 | L0–15、24–31 siq3.50；L16–23、32–39 siq4.25 |
| SQ3_K_XL | L0–23 siq3.50；L24–39 siq4.25 | sq4-g4a1s1 |
| SQ4_K_S | L0–7 siq4.25；L8–39 sq4-g4a1s1 | SQ5 |
| Z10（已有） | v3.5专家分层组合，L30–34留原 | 参照已有QX5配置，不改默认 |

三种工件的上述投影 a4_products=0；这不能单独证明所有运行时统一使用 INT8，必须结合真实 shape dispatch。SQ/SIQ 的分配从 Unsloth 的逐 tensor 选择起步再拟合（部分校准用 EXL3 提示）；不把这一选择宣传成原创，也不因为和 Z10 有相似层策略就要求重做八个五层窗口。[Z10 文件身份](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_q4k_kernels_20261231/experts-z10.json)、[QX5 全组结果](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_q4k_kernels_20261231/sum_qx5.txt)。

### 5.1 去掉非 routed 权重后的等范围容量

按目录 offset 排序，取 next offset−current offset，筛选 blk.0..39.ffn_{gate,up,down}_exps 从属数据，包含 scales、signs、codebook 和少量对齐，排除 L40 MTP、共享专家、PLE、词嵌入和文件头。和 Z10 120 个专家张量对齐：

| 40层路由专家 | 工件 bytes | GiB | 相对 Z10 |
|---|---:|---:|---:|
| 现用3-bit（台账） | 以原清单为准 | 12.219 | −1.990 |
| Z10 | 15,256,789,824 | 14.20899 | 基准 |
| SQ2 | 13,217,009,664 | 12.30930 | −1.89969 GiB |
| SQ3 | 16,304,058,368 | 15.18434 | +0.97534 GiB（998.75MiB） |
| SQ4_S | 19,390,844,928 | 18.05913 | +3.85014 GiB |

**这是比整模型文件大小更重要的发现：SQ3 全专家已经比 Z10 还大近1GiB。** QXP 4310MiB 池实测最小空闲531MiB、门448MiB，仅剩83MiB松弛；若所有专家保持同样GPU放置，SQ3仅替换专家就超出该预算约916MiB，尚无备用 workspace。因此它不是等容量专家升级。SQ3 gate/up 各4.76011GiB，down 5.66412；PLE 11.02711、MTP+shortlist .59889、host token emb .26688 GiB。物理显存还需量测，不能写成已知运行时驻留。

一个真实可算的局部混合假设：SQ3的全40层down（5.66412GiB）+ SQ2的gate/up各3.76003GiB ≈13.18418GiB，比Z10小约1.025GiB。留出的空间可再分给敏感组。这只是静态字节示例，不是已拼成的模型。不同拟合版本的 H512 signs、channel scale/rotation 域、codebook、输入坐标不可假设相同，必须同 BF16 教师重新拟合或验证还原，再挑同字节组合；保留 Z10 L30–34 层策略的强对照。优先做 **原有格式等字节的后段gate/up重新分配及随机同字节对照**，若已等同 QX5 策略即结案，不称新贡献。

### 5.2 24GiB 预算和草稿样本

将去PLE文件大小暂套 4310MiB会话池（4.209GiB）+448MiB守门（.4375GiB），以24.0GiB下界筛选：

| 外部候选 | 去PLE GiB | 剩余GiB（尚未另计外置草稿 / scratch） | 加277.34MiB SQ4草稿后的剩余 | 用途 |
|---|---:|---:|---:|---|
| SQ2 | 15.13 | 4.22 | 3.95 | 真实容量压力才做独立质量对照 |
| SQ3 | 18.26 | 1.09 | .82 | 独立黑盒对照，不能保证双长 GPU 驻留 |
| SQ4_S | 21.29 | −1.94 | −2.21 | 仅短单路复现 |
| SQ4_XL | 23.03 | −3.68 | −3.95 | 不作为4090驻留目标 |

现用5840MiB池若直接套给SQ3再加空闲/外草稿，已无足够工作区。实际预算须按 weight GPU + packed/decoded extra + embedding + draft + KV + QSA index + recurrent/conv/PLE session + graph/scratch/staging peak + runtime + margin 一一对账。CSV工件大小不等于显存；RAM limit 是 Engine managed 上限，不包含OS文件缓存。需实际 PSS/RSS、NVML/min free、device allocation、主存 swap/in/out 和 IO，64GB机器不应靠系统 swap 掩盖不满足。PCIe Gen3×16 实测 pinned H2D~8.1GB/s，100MiB≈13ms；任何进入每 token 关键路径的换出/回填均需计时。

DBlaze-V4 SQ4 与 RadixArk DFlash2 SQ4 两个文件都是290,813,888B（277.34MiB）而哈希不同，适合等文件字节 A/B；运行时 workspace/accept仍不同。两种均为 Apache-2.0 派生草稿；内嵌 MTP、shortlist 与外置草稿必须分别报 loaded/enabled/fallback。不能把外置模型的文件身份误认为本地 loader 已兼容。

## 6. 算子与服务源码差量：真正值得借鉴

### 6.1 实际 SM89 分派，不只看 standalone 库

[SIQ 编码枚举](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/native/include/shifter_native/ops/packed_row_encoding.h#L5-L16) 与 [loader](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/weights/adapters/packed_row_layout.h#L38-L65) 确认实际格式区别。[direct_gemm寄存器 unpack](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/regions/shared/cuda/moe/kernels/cuda/groupwise_int/direct_gemm.cuh#L26-L80) 及 [s8 MMA](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/regions/shared/cuda/moe/kernels/cuda/groupwise_int/direct_gemm.cuh#L320-L348) 展示紧凑码解码后整数累积。根据 [packed_products codec/SM分派](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/regions/shared/cuda/moe/kernels/cuda/groupwise_int/packed_products.cu#L563-L599)，Ada SQ4 direct min=768（还受 tile128 等条件，1408–1535 除外），SIQ min=9。这不能当作小 verify 加速证据。

[Qwen4 native moe narrow gate](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/recipes/shifter/qwen4_moe/native/execution/layers.cpp#L939-L978)：常见单 token A16，2+ 小窗口带条件 A8，resident+geometry+shared投影匹配才fused；一致性profile可单行A8，外草稿verify可以强制A16。[2–8行fallback](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/recipes/shifter/qwen4_moe/native/execution/layers.cpp#L1204-L1272) 为单请求MTP列级回退，不能将 speculative rows 等同多个session。[projection policy](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/regions/shifter/qwen4_moe/native/projection_policy.h#L55-L74) 和 [materialize](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/recipes/shifter/qwen4_moe/native/execution/linear.cpp#L318-L340) 表明非routed宽A8 dense满足几何时非SQ8临时展开 rows×width bytes，BF16 fallback按行tile解码。既不能说完全不展开，也不能把dense的workspace强加到每个routed专家。

本地 [专家上传](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L376-L415) 原字节上传GGUF, gate后接up、down独立；[inspect_iq_planes](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/planes.rs#L129-L160) 已可CPU导出 tensor header/type/几何/预算。新格式隔离注册和严格拒绝错type，不准改GGUF enum冒充IQ3。已有 [IQ GEMV dp4a](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemv.cuh#L402-L408)、[IQ GEMM cp.async](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemm.cuh#L5-L19)、[expert selftest](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/testing/src/selftest/experts.rs#L642-L719)。已有A8 prefill、grouped/sorted与小M路径；真正增量是SQ的full-K integer accumulation、码流布局及同误差预算下更小专家表示。

### 6.2 不换任何权重的优先候选：L2-aware routed down partial

[上游按L2分列](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/regions/shared/cuda/moe/kernels/cuda/groupwise_int/packed_products.cu#L601-L612) 在 routed down 按输出列分2–8段，每段目标≤0.75 L2容量；提前消费合并 partial，减少部分显存往返。与本地已有 expert 权重复用不是同一技术。4090需读取真实可见 L2，不能将标称容量当独占。保持 [现有 combine](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/experts.cuh#L13-L22) route顺序 FP32 fmaf，不移植 BF16 累加。列之间独立才能重排，列内归并不变。先数现有 partial HBM读写和整轮利润；Amdahl S=1/[(1−f)+f/r]。f=5%、局部2x，全轮只快2.56%，不值；还有额外启动、反复读权重等成本。若上限不够3%，不要写kernel；有确实容量收益可单独论证。预期落点是宽prefill而非decode。

### 6.3 草稿和并发：只做可验证的差量

[SharedWidth](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/recipes/proposals.py#L250-L333) 用该卡实测代价衡量预期每轮提交，允许完全不发草稿、最多跳64轮重新探测，EWMA0.8；依赖成本已测/专家驻显存。本地 [turns.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/turns.rs#L480-L556) 已有主会话优先、8行按命中分配、v455 lookup、v500多路合批；不重写。只在实际唯一GPU轮ID支撑下测试允许 no-draft/少验证行的增量收益，相同预算对比。历史成员时间重复归属，不能重建唯一launch，[coverage](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/bench/serving/q4_round_coverage.md#L14-L20)。没有真实反事实不宣称获益。

[树验证](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/native/host/draft_tree.h#L91-L119)、[边界夹具](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/tests/test_draft_tree.py#L143-L169)：最多7猜、top16、QSA四token pooling 边界、非主路径不跨已决定的索引池化块。借鉴 branch rejection后KV/GDN/PLE/index恢复测试，不能据此承诺吞吐。共享存储只计一次、copy前make_room见 [state.py](https://github.com/yufenghuang/shifter/blob/54cc1417828fd81e6ec5a3067dd222dda428a693/components/shifter-runtime/src/shifter/runtime/state.py#L308-L360)，本地早已具备 [retiring](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/residency.rs#L269-L295)、quarantine和[sim故障夹具](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/sim.rs#L1044-L1098)。只补真实预算/外部回执，不再造缓存管理器。Shifter并发最高32为参数上限、默认1，不能称32路长上下文实测。

## 7. 具体后续探索合同（八个可派发工作包）

所有是未来工作，除本次已读48MiB工件头和源码/计算之外 NOT_RUN。独立目录保存身份、合同、收据，任务编号为建议不强占队列。生产目录最近已知92f063c+@3安装时停止，未核实此刻在线；v563未部署。[部署回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_tn_deploy_20261231/README.md#L1-L21)。

### SHF-00 · 身份和预算（CPU）
- [ ] 固定tag、commit、wheel/ELF hash、model/draft HF revision、完整LFS hash、实际 GGUF ABI/type、KV policy、driver/SM89编译和资源；不靠文件名判定。
- [ ] A=现用3-bit，Z=Z10质量档，S3=SQ3原端，S4=SQ4_S独立短复现，S2仅容量触发。记录当前实际 binary/config；v563主线与生产区分。
- [ ] 用既有inspect_iq_planes导出每层type/shape/bytes，验证本次header统计、对齐、文件完整性；物理GPU、RSS、临时展开预算独立输出。
- [ ] 记录模板、tokenizer、preserve_thinking、xhigh、高思考与普通工具行为，草稿开关及采样。固定任务/seed/独立判题器。
- [ ] 同盘模型和缓存空间充足才下载；无授权不启动GPU，不改driver、不碰生产，不自动cloud fallback。
- [ ] 交付 identity.json、tensor_inventory.csv、vram_budget.json；未知工件/ABI不兼容/无许可即停该臂。

### SHF-01 · CPU oracle 与按层量化分配（CPU）
- [ ] 标量独立参考 vs packed decoder，对真实张量样本检查SQ append/shift、签名clamp、SIQ码本、scale、H512 signs/normalization、BF16舍入。
- [ ] 负控故意错负数右移、漏append、错码本、tail对齐、scale axis、rotation符号与顺序；每个负控必须抓到。
- [ ] 用真实BF16教师（不能IQ3二次量化冒充BF16）固定gate/up/down，统计激活加权输出误差、Frobenius、尾部与KL；校准集和heldout分离。
- [ ] SQ2 gate/up + SQ3 down 静态13.184GiB假设，先测试同坐标可互换性；需要时统一旋转/重新拟合。不得不加验证直接拼接不同版本。
- [ ] 同预算后段gate/up精度候选，锁down、shared、PLE、HC、attention；随机同字节分配作负/替代对照。检查QX5已有八窗口与Z10 L30–34保护，重复即结案。
- [ ] 等真实bytes含metadata/scales/rotation/padding的Pareto曲线；同一已量化码机械重排逐位相同，新拟合不同量化不要求bit exact。无BF16源只做兼容/正确性测量。
- [ ] 未过同字节质量门及关键任务子集即停止；交付oracle.py、golden.jsonl、negative_cases.json、layer_frontier.csv。CPU0.5–2天预算为估算。

### SHF-02 · 独立原版 Shifter A/B（GPU窗口需单独批准）
- [ ] 不与生产模型同时占显存；锁归档驱动、runtime、权重；以隔离端口、只读输入及现有判题器运行。
- [ ] S3 先≤32K，plain/no spec；S4_S 原版短6类提示复现575、7.7K/24,074。每臂记录实际输出长度、是否提前EOS、draft accept、TTFT和全程。
- [ ] 同期 A no-spec、A 现用DFlash2；S3 plain、S3 RadixArk、S3 DBlaze 等文件大小草稿对照；实际配置不兼容就标NOT_SUPPORTED，别用替代模型。
- [ ] 长度8K/32K/129K/170K/204800；260107仅当安全预算可行且单列 -c262144 /RAM40GiB offload；不混同默认65,536。单路/长双路检查驻留和P90。
- [ ] ABBA至少3对，固定输入、输出预算/采样、tokenizer；无profiler测壁钟，再抽关键瓶颈。记录实际no-draft吞吐、draft ms/verify ms、accept和提交数。
- [ ] OOM、驱动异常、IO/swap抖动、schema/默认思考不支持、能力掉质，明确失败，不削减上下文/压低KV躲避；原版证明有质量/时间/容量优势再移植。首批预计1–3 GPU·h，不含下载与2h压力。

### SHF-03 · SM89 native integer 单层原型及L2分列
- [ ] 以现有真实shape replay：A 原IQ3/Q4，B 同SQ/SIQ compact decode+A16 reference，C 同权重A8 full-K s8/s32，D 可选tile fallback；不测试未经证实的E0M3，不永久展开全专家。
- [ ] 分离权重格式（质量门）、激活变化（质量门）、layout（逐位门）。真实路由多行每expert M=1/2/4/8/9/16/32/64/128/256/768/1024/1408/1536/2048，不用均匀随机代替。
- [ ] 基于真实profile读写量、L2 property、实际额外launch成本估算 round上限；≥3%才试1/2/4/8列分区，保持每列 FP32 combine顺序。
- [ ] 计转换/H512、GEMM、combine、host/sync、DRAM miss、峰值budget；同实际shape及batch权重读重复验证。若上限不足3%或scratch吃尽margin就不启动。
- [ ] 路由同expert 32/40/64 slot、partial尾、重复route、空expert、tie、负激活；旧路径机械重排逐位；A8分开用G2/T45等质量合同。
- [ ] 实际round收益≥3%且超散布才进入下一包，或明确省出足够容量并过门。Inkling IR0/1多行/权重布局已NO_BENEFIT，非Qwen4证据但不可重复探索；T16 dp4a decode曾KL失败而2–8行DSpark收益通过，必须分shape验。[历史台账](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md)。

### SHF-04 · 仅改专家的质量优先混配
- [ ] 继承QX1/QX5 KL恢复指标与教师，原A/Z10/SQ局部候选同corpus；Z10恢复1.005 [0.912,1.118]不是KL值。
- [ ] 按layer/expert/gate-up-down取误差-字节边界，按真实route频率加权并保留低频expert反例；预算示例 +.50/+1/+1.50GiB相对A、上限原2.37GiB；不强制跑满。
- [ ] 冻结全部非专家部件。先native现有激活，再另验A8。异常layer保留原类型、L30–34强对照；只有相近Z10质量且更少字节才进入实际整模。
- [ ] 近似名、代码、工具、长上下文，thinking off/on分别对照；default xhigh不可更改。
- [ ] 用实际第7包任务质量门复验。更小但明显掉质 STOP；质量提升但长输出拖慢则质量备选，不能默认。

### SHF-05 · 投机及并发差量和正确性
- [ ] 复用现有residency、retiring/quarantine、8行allocator与共享前缀。影子成本策略允许本轮no-draft/少行，比较实测 whole-round /预计提交数，唯一roundID，不能重复加成员时间或宣称旧日志反事实。
- [ ] 先真实 replay 的独立1/2/3session、2–8 verify、9行拐点，检查每臂的draft width/accept/commit、实际GPU launch及等待。
- [ ] CPU oracle 树父子可见性、兄弟不可见、QSA四token池化余数0/1/2/3、partial尾、全接受/拒绝/bonus、旧枝不可读取；GDN/PLE/conv、KV page generation、index恢复。
- [ ] 测cancel、snapshot/copy failed、跨session乱序；pending event的slot不得提前复用；首个响应输出之后不得自动重放工具执行。上游 narrow scratch 不允许 overlap，资源按inflight owner隔离。
- [ ] 同一格式 deterministic greedy 同本机基线逐位/逐token合同；sampling验证分布、接受/拒绝及残差采样，不能强制同seed plain/spec token相等。
- [ ] 若策略不能可复核超过原实现、或主session P95恶化，则不改调度。T55/chance、旧LP5等保留既有判决。

### SHF-06 · 真实Agent和长会话：最终一臂才执行
- [ ] 继承[MQ原规则](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_mx_quality_plan_20261231/rules_mq.txt)。55题 high历史A17/Z10 M10不是xhigh；同期再配对high，并独立冻结xhigh配方。
- [ ] 默认升级质量需≥+3pp且95%下限>0、近似名非WORSE、high每成功题模型时间≤57.4s（原MQ）；xhigh预注册新门。速度优先候选采用事先冻结质量非劣门+≥10%秒/成功任务改善，不在查看结果后改变阈值。
- [ ] 超时正确/一律失败两口径均汇，按不利者判。全任务计失败分母：sum(all wall) / success count；不要只报成功子集均时。按题/seed区间、真实测试判题器验证，无训练泄漏。
- [ ] 检查合法tools/schema、实际命令、重试/长任务、输出tokens与think tokens、工具时间。比较v562 53.8 vs41.2s模型、127.1 vs93.1s墙钟的生成与行为代价。
- [ ] 按现行QXP门：2×129K、两路均驻留；prewarm后零eviction，prefix TTFT P90≤1.5s，min idle≥448MiB，2h漂移≤32MiB；旧1024MiB为不同合同。单200K，主长会话+2短子代理，2×170K只在安全余量允许时测；排队、交换与真正驻留/同时GPU执行分开。
- [ ] TTFT/ITL/最长中断/P90/P95/P99、每成功题秒数、GPU round（唯一ID）、峰值/最低显存、CPU RSS/IO/PCIe、实际物理KV、共享前缀；每路cache命中不跨请求混算。
- [ ] 结果全过才申请上线；不满足标FAIL/NO_BENEFIT，或仅质量备选。不把2h NOT_RUN写成已验。

### SHF-07 · 回滚与交接
- [ ] 新实验flag默认off（建议名 ASTRAL_EXPERIMENT_SQ_FORMAT / SQ_A8 / MOE_COL_SPLIT，均尚未实现）；复用现有开关优先。不改生产入口、驱动、默认权重。
- [ ] 独立分支经review，机械路径default-off SASS/行为比对，旧格式/老请求全部过；未知type拒绝，不静默用错模型。
- [ ] 先保存A的二进制、模型清单、配置、driver fingerprint；不跨不兼容KV接续。生产切换/启动/回滚须另行批准，不自动做。
- [ ] 输出合同、manifest、原始日志、负控与失败分母，写入待审阅的独立研究目录；经用户/现有计划决定才入真正台账或PR。
- [ ] 当前队列照常，任何GPU测量优先级低于现有任务；达到质量/容量和性能门才投第二阶段，避免长时间消耗。

## 8. 执行者交付字段与最后决策

| 记录字段 | 要求 |
|---|---|
| engine_commit/binary_sha/model_file_sha/driver/sm | 逐臂固定；target、draft、PLE独立 |
| tensor_type/bytes/placement | 工件大小和物理GPU/host/file、峰值scratch分列 |
| task_id/seed/session_id/request_id/round_id | 独立请求归属，唯一GPU轮不可重计 |
| prompt_total/evaluated/cached/retained | 逻辑token不等于物理bytes，cache冷热明确 |
| spec_mode/verify_width/proposed/accepted/committed | bonus/EOS、拒绝分母、draft和target时间 |
| wall/TTFT/ITL/output/thought/tool_time | 不混用短结构化与真实长推理 |
| outcome/timeout/valid_tools/quality_ci | 全量任务、独立判题器、两种超时口径及统计区间 |
| peak_VRAM/min_free/evict/host_RSS/PCIe/IO | 真实驻留和pressure，含2h |
| decision | PASS/FAIL/NO_BENEFIT/NOT_RUN与真正过门的范围 |

判定:
- KEEP：同资源目标下真实任务质量非劣、墙钟/容量有实际收益，仍须用户批准。
- QUALITY_OPTION：质量可能更好但成本更大，仅独立质量优先档。
- MECHANICAL_KEEP：同权重布局/L2分列不改数学和状态，实际读写/整轮收益≥3%或容量收益确凿。
- RESEARCH_ONLY：只有外部或单kernel有利指标，真实Agent/双长未验。
- STOP：证据不足、质量/容量破坏、硬件不支持、与已结案重复或算子收益吃完。标原因后关闭。

## 9. 我的建议

最值得立即做的是静态按层量化分配和CPU oracle：SQ3全专家比Z10还大约1GiB，说明不能贸然整模型换；但 SQ2 gate/up + SQ3 down 的静态13.184GiB预算指出可能的新Pareto方向，原则是与已有QX5去重，保留Z10敏感层、重新拟合而非直接拼。其次测L2-aware down partial分列，此方向不换模型权重。再用原版SQ3在独立窗口复现同机真实Agent，DBlaze/RadixArk等文件字节A/B，若确实有价值才考虑适配。默认仍是现用3-bit；Z10未部署。保持现有队列，Qwen4已安排工作收口后按当前台账转向Inkling，不将本报告当作新的强制提速主线。

本报告只做只读源码审计、静态工件头核验与算术预算，没有运行用户GPU、没有做生产改动，没有替换权重。每个新增收益都有独立验证契约，全部可追溯回上述固定commit/工件。

