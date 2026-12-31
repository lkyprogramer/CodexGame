# GemLite / GemLite PTX：低比特矩阵乘法与 4090 循环推理引擎源码级调研

日期：2026-12-31（北京时间） | 只读技术审计 | 三个 Astra 6.2 Max 独立分工

## 1. 结论先行

GemLite 是低比特矩阵乘法库，不是完整推理引擎。PR #82 的真正价值是把专用 PTX、轻量级 Driver API 运行时、按形状选核、低开销注意力与量化融合组织为统一后端。但新后端只支持 Blackwell SM120a，不是针对 RTX 4090。它公布的 2.04× 端到端改善主要随 attention 后端改变而出现，并非单纯 GEMM 改善。现有 Inkling 多行专家与小 M 内核已经进行过实测，不能用外部微基准重开刚结案的 IR0/IR1。

推荐保留三个低成本技术储备：真实工作集驱动的选核证据、CUDA Graph / workspace 显存归因、未来新量化格式转换的 CPU 数值边界验证。仅在既有 Inkling 实验出现相应瓶颈时做最小验证，不新增 Qwen4 性能工程、不改变生产部署、不降质量。本次没有运行用户 4090，也没有改变任何代码或台账。

## 2. 可追溯版本与适用范围

| 对象 | 固定版本/状态 |
|---|---|
| GemLite 稳定主分支 | master c346e2c2131a1e79d7d14431bd0f645174019203；0.6.2.post1 |
| PR #82 | 2026-12-30 合入专门的 gemlite_ptx 分支，合并提交 4bb15baab27507340827dafdcebbb92163022ce4，25 commits、377 files |
| PTX 分支后续 | b16bc10fc2c2fc9d5005668e7b50ab57170e292a；审计固定在 #82 merge |
| 本地引擎 | main c5b464c9aaa270a26cef6b1a81e3057130e8ce08 |
| 台账 | 4090-report a96e9a7a6c5614fb00b40723850d6d3df7212c5e，v3.0.548；已结案 IR0/IR1 |
| 硬件 | RTX 4090 24 GB (SM89)、约 64 GB RAM；不是 RTX 5090/PRO 6000 |
| 许可证 | GemLite Apache-2.0；如复制代码保留相应版权、许可证、NOTICE（如有）与修改记录。第三方文件逐项核验。 |

来源：[默认分支](https://github.com/dropbox/gemlite/tree/c346e2c2131a1e79d7d14431bd0f645174019203)；[PR #82](https://github.com/dropbox/gemlite/pull/82)；[PTX 固定树](https://github.com/dropbox/gemlite/tree/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx)；[本地引擎](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08)；[台账](https://github.com/lkyprogramer/CodexGame/tree/a96e9a7a6c5614fb00b40723850d6d3df7212c5e/ledger)。

## 3. 主线 Triton：核心设计

主线覆盖 HQQ 的 1/2/4/8-bit 权重量化、FP16/BF16/FP8/INT8 activation，以及 Blackwell 的 MXFP/NVFP 路线。权重打包按 affine 解码 (q−zero)×scale；不是 GGUF IQ3_S 的查表码本。vLLM 插件中 I-quants 和 MoE experts 仍然回退原执行路径；能加载一个模型不意味着专家进入 GemLite。

### 3.1 按 M 选择算法，而非一个 GEMM 打遍所有形状

M 是实际参与矩阵乘法的 activation 行数（不能直接等同 session 数或 spec block 上限）。
- M=1/2：按格式使用 GEMV RevSplit-K、GEMV Split-K 或 MX GEMM Split-K。RevSplit-K 将相邻 K 段的比例/零点读取摊薄，分片归约；atomic add 路径不天然逐位一致。
- M=3–32：小 M 的 GEMM Split-K，增加 K 切分并行度。
- M>32：一般 GEMM。真实 M、N、K、量化格式和精度共同决定最优 tile。
- 4090 有 1,310 个预置 autotune 条目（44 RevSplit-K、21 GEMV Split-K、507 GEMM Split-K、738 GEMM），不代表都命中本地 MoE shape。核心 scaling 路径当前直接返回 true，不能把 README 的 activation scaling threshold 误作现成自适应切换逻辑。

[选择逻辑 core.py L175–221](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/core.py#L175-L221)；[配置加载 L999–1019](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/core.py#L999-L1019)。

### 3.2 主线实际兼容性

[vLLM README L17–30](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/vllm/README.md#L17-L30) 明确格式和路径边界；[GGUF loader](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/vllm/gguf_loader.py#L2-L15) 支持 Q4_0/Q4_1/Q8_0/Q4_K/Q2_K 的重排，不支持 IQ3_S。实验性的 3/5 bit 格式与 IQ3_S 无关。标准 dense 激活融合识别单一消费者的 MLP，不等于 MoE 多专家共享融合（[fusion.py](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/vllm/fusion.py#L17-L25)）。

作者旧基准的 RTX 4090 配置和 A16W4 HQQ G128 随机 dense 16384²，M=1…128，刷新 256 MiB 缓存、1000 次取最小，不能与用户 60K 的路由专家整轮时延比较。[bench 源码](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/examples/benchmark_triton.py#L26-L64)。[PyTorch 联合文章](https://pytorch.org/blog/accelerating-llm-inference/) 的 H100 Llama3.1-8B W4 G64 对 compiled BF16：B1 131→255 tok/s，B32 2799→3241；不是 SM89 对已优化量化引擎的提升量。

### 3.3 RTX 4090 同卡数据（主线作者历史图）

W4 group size 128 的 dense 单个 GEMM，相对 FP16 速度比，非全模型 token/s：

| N×K | M | GemLite | Marlin | 其它 |
|---|---:|---:|---:|---|
| 4096² | 1 | 2.84× | 2.70× | TorchAO 2.94×；BitBLAS 3.12× |
| 4096² | 8 | 2.80× | 2.80× | — |
| 4096² | 16 | 2.57× | 2.80× | — |
| 4096² | 32 | 2.39× | 1.93× | — |
| 16384² | 1 | 3.35× | 2.82× | — |
| 16384² | 32 | 3.73× | 3.16× | — |
| 16384² | 64 | 2.91× | 3.11× | — |

同卡同量化，矩阵规模及 M 不同获胜者就会变化。此数据来自主线 Triton 固定版 SVG 原图，未在用户机器复现，不能当 IQ3_S MoE 或 #82 加速。[4096²](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/images/4bit_gs%3D128_4096x4096_4090RTX.svg)；[16384²](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/images/4bit_gs%3D128_16384x16384_4090RTX.svg)。

## 4. #82 PTX 后端架构：为什么轻而快

架构图（概念）：

```text
frontend tensors + shape + stream
          │
C++17 dispatcher — device/operation manifest
          │         └─ shape bucket, cached variant, tuning
          └─ CUDA Driver API: JIT PTX / optional ptxas CUBIN
                     └─ architecture-specific kernel
```

- 257 个手调 PTX 变体分在 21 个 operation bundles；dense NVFP4/MXFP4/MXFP8/FP8 block/channel、activation quant、RMSNorm+quant、paged attention。
- C++17 运行库仅直接依赖 CUDA driver（构建、Python frontend、vLLM 插件仍有各自依赖）。架构/设备清单有显式门控；部署不会因为 Driver API 有效就自动产生 SM89 变体。
- 支持 fast/max/none 选核。max 对实际 shape 用最多 16 层的轮转缓冲、随机交错顺序和 CUDA Graph timing；内存不足缩短缓冲组。精确 shape、兼容 bucket、默认及实测缓存分级。
- GEMM ordered-K 可限制为单 CTA 完整 K 归约，防止 Split-K/Stream-K 的浮点加法顺序变化；不保证不同 M、归约实现和所有输入逐位相同。
- 仅在 vLLM opt-in 后端触发。标准 Triton 仍为默认。

[运行时设计](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/README.md)；[设备检查](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/device.h#L64-L79)；[autotune 轮转缓冲](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/autotune.h#L344-L367)；[计时和重排](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/autotune.h#L435-L485)。

### 4.1 SM89 硬件边界

Ada RTX 4090 有 DP4A、FP16/BF16、INT8 和 FP8 Tensor Core 能力，但没有 Blackwell 原生 block-scaled FP4 MMA 或 TMA。新后端支持检查仅 SM120a；不能改 .target 字符串后当作适配完成。M=1/2 的 NVFP4 DP4A 例外值得理解：先将 A 和 W 都表示成 E2M1 码字，再无损展开这些已量化码字成整数来点积。这不是原始 BF16 activation 无损。SM89 可以重写相应 integer kernel，但必须重新核验 scale 布局、溢出、归约顺序、实际字节大小及精度。现阶段不另开实验。

[FP4 专用卡](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/kernels/sm_120a/a4w4_dense_nvfp4/README.md#L26-L66)；[实际 DP4A](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/kernels/sm_120a/a4w4_dense_nvfp4/gemv_2x16x128.ptx#L264-L297)。

## 5. 性能证据：消融优先

所有下列数字属于上游作者，不是我们的 GPU 实跑。完整表：[固定报告](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/kernels/sm_120a/README.md)。

| 指标 | RTX PRO 6000 Blackwell 96GB | RTX 5090 32GB |
|---|---:|---:|
| GEMV M=1 | 1486.5–1508 GB/s（93–94% 理论带宽） | 1668.1 GB/s（93.1%） |
| MXFP4 16384³ | 1614.4 TFLOP/s（94.8%时钟修正峰值） | 1432.4 TFLOP/s |
| FP8 head_dim=512 prefill 相对 FlashInfer | 3.60–3.79× | 最高 2.90× |
| attention decode 带宽 | 最高 1533 GB/s | 最高 1665.8 GB/s |

另验证 RTX PRO 4000 Blackwell 24GB，并不能证明 Ada 24GB 可用。原始 microbenchmark 4×L2 驱逐；完整图调度采用另一套测试口径。

### 5.1 最有价值的同配置三臂结果

硬件 96GB PRO6000，Gemma 4 31B NVFP4、FP8 KV + DFlash，64K×8，greedy，固定 1024 输出，两次预热后一波并发：

| 项目 | CUTLASS + FlashInfer | 仅换 GemLite GEMM | GemLite GEMM+Attention |
|---|---:|---:|---:|
| TTFT | 64.08s | 62.55s | 27.93s |
| 每请求 decode tok/s | 16.99 | 16.90 | 30.77 |
| E2E | 125.06s | 123.57s | 61.37s |

单换 GEMM 的 E2E 降幅 1.19%，并未提高 decode；整体速度 2.04×。上游另外展示 Gemma 4 DFlash 的 graph 显存从约 5.42–5.45 GiB 降到 1.24–1.25 GiB（包含 BF16 KV 的后端对照）；NVFP4 + FP8 KV 的 token 容量 195K→238.8K（+22.5%），减少批次被串行分波的机会。这是整个后端的观察，不能将约 4.2 GiB 的差额简单归因给一个 workspace 或照抄为 4090 能省的显存。若固定 KV token 数再比较，才能隔离 kernel 和 scheduler/capacity 收益。

[三臂明细 L1420–1442](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/kernels/sm_120a/README.md#L1420-L1442)；[测试方法 L1073–1093](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/ptx/kernels/sm_120a/README.md#L1073-L1093)。

### 5.2 数值与并发限制

- 该 attention 处理标准 causal/GQA/sliding-window、head_dim 128/256/512、BF16/FP8 KV；FP8 KV 变体会量化 Q，并按 per-tensor KV scale。并非本地 QSA 或 Inkling 位置/特殊 sink 语义。
- 上游固定配置的 split-K 顺序归约不等于跨 batch invariant，代码明确后者为 false。数值测试要求 BF16 cosine>0.9995/max_err<0.05，FP8 cosine>0.998/relL2<0.06；不是逐位相同。
- 共享 pool 是每设备 128 MiB BF16 partial output + 2 MiB FP32 LSE；依靠 worker stream 串行。多请求 concurrency 不代表多个不同 stream 能同时安全读写同一 scratch。不能在我们的 session 切换/投机回滚中照抄全局共享缓冲。
- 主线文档报告 A16W4 MX 与 BF16 dequant reference 的相对 L2 约 0.32%，A4W4 activation quant 约 11.7%；不是编程准确率掉 11.7%，但也表明生成 smoke 通过不足以证实质量。

[attention.py L37–54](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/vllm/attention.py#L37-L54)；[batch invariance 与设备门](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/gemlite/vllm/attention.py#L193-L203)；[数值门](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/tests/test_ptx_attention.py#L155-L164)；[跨 batch 测试](https://github.com/dropbox/gemlite/blob/4bb15baab27507340827dafdcebbb92163022ce4/tests/test_ptx_attention.py#L296-L307)；[Triton 质量说明](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/vllm/README.md#L339-L359)。

## 6. 对比本地引擎与历史实验：不要重开已结案项

本地 Qwen4 GSQ-RCO 使用 IQ3_S experts + mixed precision/Swift attention，已有 QSA exact top-K，GemLite 的 affine 编码不能等价解释 IQ3_S；不换量化、权重或 attention。用户已决定将研究重心转向 Inkling，遵守这一选择。

| 技术 | 本地已有与差距 | 决策 |
|---|---|---|
| 小 M、双行权重复用 | Inkling 路由聚合同专家最多 8 行，读权重一次；IR0/IR1 已实际验证 | 保留现有实现 |
| RMSNorm + quant / gate-up fuse | Inkling mix/rms/q8、三路 RMS、attention merge/gate/quant、prefill gate/up+SiLU+quant 已有 | 不重复移植 |
| 低比特 GEMM | IQ3_S 非 affine; NVFP4 权重与 A4 activation 非同语义 | 不换格式 |
| FP8 paged attention | 现有 Inkling R3 48 访问槽、relative positional/sink、同分段固定归并；局部 FP8 与 FP16 路径不同 | 不移植 Blackwell attention |
| 按形状与 GPU 选核 | 技术价值主要在测试体系和 real-layer 调参 | 仅未来新 kernel 才采用 |
| Graph scratch 预算 | 上游大头是标准框架 graph 开销及容量；本地需实际归因 | 只读测量和预算工具优先 |
| GGUF repack | 新格式转换或加载新模型才会引入风险 | CPU oracle 作为复用门 |

本地 fused 证据：[inkling.cu L208–218](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L208-L218)、[三路 RMS L787–815](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L787-L815)、[专家 items.cuh L183–197](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/gemv/items.cuh#L183-L197)。

### 6.1 IR0/IR1：量化收益上限

[台账 v548 原始收据](https://github.com/lkyprogramer/CodexGame/blob/a96e9a7a6c5614fb00b40723850d6d3df7212c5e/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md#L9-L25) 中 60K 轮次 18.739ms，GPU busy 17.207ms，expert 约 29% busy，即约 26.6% 全轮。按记录中 1008 GB/s 权重读取理论下限，全轮理想只省约 4.5%；真实多行改一行只快 1–5%，整轮不足 3%。22 层/12.7 GB 不同权重真实重放布局变更时间比 1.000；人工只重复一份权重读出 +11% 则为 L2 cache 效应，不是模型加速。

60K trace 中 `astral_ink_attn_splitm4` 是 FP16 而非 `_kv8`，占 24.7% GPU busy，即 22.68% 整轮。如果假设该核真实耗时减少一半、其它固定，整轮理论速度 = 1/(1−0.2268×0.5)=1.128×。如果完全消失才是 1.293×。这只是 Amdahl 上限，不是 port 预测或实际可达到。不能把上游 3.8× prefill attention 比值直接乘到 Inkling decode。

### 6.2 K18/K20/K24 与现有 workspace 的去重证据

- K18 已把 4 行 verify 的 KV 读取合并，200K DFlash2 141.2→192.5 tok/s（+36%，逐位相同）。
- K20 三个 query head 共享一次 KV，128K/200K 全局核耗时 −16.8%/−18.3%、decode +6%/+8%；但 200K 输入加 256 输出整请求仅差 0.181s，小于 0.229s 散布，NO_BENEFIT。K18 的 FP8 MMA/GQA×verify（含转置 MMA 与两段 split）已有 DEFERRED 条目，仅当长输出工作负载证明占比或原条件成立才考虑。不是新立项。
- K24 满块 graph bounded 复用已过门，32/128/200K prefill 约省 1.2–1.4%。本地 Q4-21 已将 MoE/PLE/GDN/QSA 不重叠生命周期工作区通过 VMM 别名复用；Inkling 已按 decode/verify/prefill 最大需求复用注意力 workspace，并只为重复满块保留图。DFlash head logits 已限为 (block−1)×vocab。这些已节省的显存不得再次记账。
- 60K 目标核约 4.25ms，若要单项换来全轮 −3%，需先证明它少 ≥0.562ms（约 13.2%）；6K 全局热点仅约 2.9% 整轮，即便该核免费也达不到 3%。
- 用户现有设计已设 weights/activation_peak/graph_pools/workspaces/recurrent state/safety 的预算和 warm-up 校验；GL-B 只补实际捕获增量及高水位，不重新设计 allocator 或重复原有预算。已有 3×129K 候选最小剩余 1035 MiB，3×170K P90 仍 2.46s，不能当作已经满足全并发目标。

[历史 K18–K20](https://github.com/lkyprogramer/CodexGame/blob/a96e9a7a6c5614fb00b40723850d6d3df7212c5e/ledger/docs/04_astral_fork.md#L76-L82)；[Q4 工作区复用](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session.rs#L943-L956)；[Inkling workspace](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L680-L713)；[预算设计](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/docs/design/spec/04-kv-and-memory.md#L22-L24)；[并发候选收据](https://github.com/lkyprogramer/CodexGame/blob/a96e9a7a6c5614fb00b40723850d6d3df7212c5e/ledger/tools/q4/results/q4_cand3_20261229/README.md#L23-L42)。

## 7. 可借鉴的后续工作：仅技术储备与触发门

以下三个模块不承诺 GPU 时间；只有满足触发条件、优先级与已批准的现有计划相容，才进入实验。名称是建议，不代表台账已立项。

### GL-A：真实工作集选核与可复现实测（未来新内核通用测试方法）

触发：后续 Inkling 引入新 kernel，或已获批准的实验发现不同真实 M 的延迟异常；不要重开 IR0/IR1。

1. 固定 driver/SM89/cubin hash、设备时钟、电源、dtype/layout、实际 M/N/K/实际专家路由及 pass/visit、CUDA Graph/eager mode。形状 bucket 仅决定候选，绝不改变实际 M。
2. A=原固定 dispatch；B=相同数学与权重布局的新 kernel。先 CPU+small GPU oracle，不进行 activation 量化。禁止把 M1 的最佳结果代表所有 M。
3. 从真实工作集抽样 M=1/2/3/4/8、8K/60K/128K 或现有允许长度，按实际 expert histogram 加权；真实不重复的权重轮转、L2 冷热两种口径，至少 ABBA 重复与中位/P95。GPU 显存不足即减少抽样，不用改单层复用来制造命中。
4. 报告真实 verify round 时间、接受长度和每有效 token 时间；只在现有质量门全过、整轮改善≥3%（继承 IR 的筛选思想，实际以现行台账门为准）且代表性真实 workload 不倒退时才继续。建议 keep ordered/reference variant 作为 fallback。
5. 同模型逐 token replay、logits 和随机采样 RNG counter、accepted prefix 及拒绝回滚。若加法顺序变动，必须转量化/非等价质量流程，不得以 cosine 作 bitwise 的替代。

### GL-B：Graph/attention workspace 预算审计（容量优先）

触发：已有 Inkling 计划开始真实多 session GPU 并发或显存临界；此方案仅先做测量，不默认额外优化。

A0 原后端记录 device allocator reserved/allocated、graph exec 总显存、workspace、KV、weights、state/draft 分开，checkpoint: model load→warmup→capture→prefill→verify→session restore。把 capture 失败/OOM、高水位和每个 shape/graph pool 纳入收据。

B1 如发现等价 scratch 多份常驻，才评估独立 scratch 租约（owner=(session, stream, round, generation)；release after completion event），允许不同生命周期互斥的 graph 复用相同容量。不同 stream 或在飞 speculative verify 保持隔离；绝不共享未完成的 partial O/LSE。取消、重试、capture 错误、accept0/all/partial、多个 session交错、graph replay 失效分别验证。

两轮对照：
- 固定 KV 容量、相同请求同步与输出长度，检验纯 kernel 与 graph 的时间变化；
- 固定 24GB 显存预算，允许容量改变，检验主 session+短子代理同时在飞、TTFT P95、中段最长停顿、排队、请求成功率和每成功任务秒数。区分 HTTP overlap 和真实 GPU 同 batch/多 stream。
- 量化/注意力输出不得改变；不借上游 per-tensor FP8 Q 的算法宣称 lossless。只有实际释放的可用显存达到现有容量缺口、实测峰值不过界且全质量门通过，才纳入现有计划。用原 allocator/graph path flag 回滚；冷启动前重新 capture 并清理实验池。

### GL-C：未来 GGUF 权重 repack 及数值边界 CPU oracle

触发：接入新的 GGUF 或低比特格式 / repack 路径，而非为了 GemLite 改生产模型。

一个值得保留的条件检查：ggml Q4_K 解码是 d×sc×q−dmin×mn，GemLite 将 scale=d×sc，zero=safe_div(dmin×mn,scale)，再 (q−zero)×scale。如果 scale=0 且 offset≠0，后者为 0，前者并不为 0。代数合法边界举例 d=dmin=mn=1、sc=0、q=7，原 -1，新 0。这不是在真实用户权重上观察到的回归，更不是当前 IQ3_S 的缺陷。标准 ggml 参考量化器确有负常数子块 scale=0 的分支，数学 fixture：全部 −0.984375、d=0、dmin=1/64、mn=63 时原值 −0.984375，新路径为 0。[参考量化器](https://github.com/ggml-org/llama.cpp/blob/dc93509adb1c5a5dc9ab4907048b41d4df6f5691/ggml/src/ggml-quants.c#L827-L831)。先扫描真实码字命中频率，并用 host reference 解码逐值验证。非零 scale 的 FP16 中间取整也需检查。

[ggml 原解码](https://github.com/ggml-org/llama.cpp/blob/dc93509adb1c5a5dc9ab4907048b41d4df6f5691/ggml/src/ggml-quants.c#L1546-L1557)；[转换](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/vllm/gguf_loader.py#L127-L145)；[零分支](https://github.com/dropbox/gemlite/blob/c346e2c2131a1e79d7d14431bd0f645174019203/gemlite/vllm/gguf_loader.py#L54-L58)。

## 8. 验收清单与交付

- [ ] 固定当前提交及模型 hash；与最新台账核对，确认未重复 IR0/IR1、L3 等已结案。
- [ ] 硬件特性与实际 PTX/SASS 检查，严禁假装 SM120a 在 SM89 上可运行。
- [ ] 按实际 shape 检查 fast path 计数；不能只证实 fallback 输出正确。
- [ ] 实际权重编码解码 reference 与极端 scale/min/码字、padding/tail 检查。
- [ ] 同模型数学不变时通过既有 bitwise replay 和 selftest，含 speculative widths 1/2/4/8、批次顺序、不同 session、R3 各访问槽、错误/回滚。
- [ ] 数值改变时另列质量实验；固定模型/任务/seed/输入历史/xhigh 配置；不把 greedy cosim 当模型等价。继承 AGENTS.md 的 replay/real task 规则。
- [ ] 捕获错误、graph 又用、不同 stream scratch owner、OOM 回退、session 盐与生命周期隔离。
- [ ] 同 KV 容量 vs 同显存上限两个分母，不把容量的吞吐改善重复算为 kernel 加速。
- [ ] 真实 workload seconds/success、prefill/TTFT、decode/verify wall、接受率、峰值显存、P95/P99、失败及排队；报告 cold/warm 两种。
- [ ] 原生产二进制、配置、量化模型不变；任何候选实测完成另行审批。

## 9. 总判断

GemLite #82 是值得跟踪的 Blackwell 高性能算子后端，其工程完成度在新项目中较高。但对于本地 SM89，现在不是更换 kernel 或模型的充分理由。把约 4.2 GiB 巨大 graph 显存差额拆出原因、采用真实多层形状驱动的微基准，以及新格式 repack 的代数 oracle，是本次最可直接变为方法论的成果。当前优先把已经批准的 Inkling 质量/循环探索做好；只有明确新瓶颈再启用上述储备。
