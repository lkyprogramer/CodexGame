# Water × NemoChonk-95B：SM89 同字节质量优化与异构专家探索方案

> 2027-01-02 | v1.0 | 独立技术储备与可执行实验方案
>
> 目标硬件：RTX 4090 / SM89 / 24 GiB，Xeon Silver 4216 / 16C32T，62.5 GiB 可用主存，PCIe Gen3×16（已有 pinned H2D 8.1 GB/s，N0 重新测量）。
>
> 目标模型：NemoChonk-Nano-95B-A7B-Preview，优先 ISTA-DASLab GSQ-RCO IQ3_XXS 3.00 bpw，备选 IQ2_S 2.75 bpw，130–200K 单会话，原生循环、稀疏注意力及 MTP 语义完整。
>
> 当前唯一执行主线：[95B v3.1 第 0 节][plan]。本文件仅增补条件工作包，不替换该计划，不改现有生产、台账、模型、驱动，不执行 GPU 实验。所有新增验证 **NOT_RUN**。方法：两名 Astra 6.2 Max 独立源码审计，汇总者复核公开源码、模型原始评测、固定版本、当前引擎与计划。质量第一。

## 0. 决策摘要与执行入口

**核心结论：不要将 Water 当作下一款生产量化格式。把它作为构建更高质量、等真实字节预算的异构专家量化器的参考。**

Water 最大的技术价值并非 95B 全驻显存的宣传，而是把敏感度、量化误差、离散字节成本和路由翻转纳入一个可检验的分配问题。它提供了真正的代码与数据，也公开了失败实验。恰恰这些失败更适合我们借鉴。

| 优先级 | 新工作包 | 何时开始 | 目标 |
|---|---|---|---|
| P0 W95-00 | 质量参考与可追溯数据 | 并入 N0-c，不重复 GPU 窗口 | 同源量化质量、短/长参考正确性 |
| P0 W95-01 | 分域真实任务轨迹、同字节敏感度排序 | N1/N2 的既有观测基础上，CPU 离线 | 区分计算热度与质量敏感度 |
| P1 W95-02 | 分专家、分 Up/Down 的误差反馈试验 | W95-01 通过后，独立研究窗口 | 以现有合法 GGUF 格式获得更优误差-字节曲线 |
| P1 W95-03 | 同字节离散分配器与独立 manifest | N2/N3 基线建立后，且 W95-02 提供候选 | 质量改善或恰好释放有用字节 |
| P1 W95-04 | Down 投影 Split-K、固定归约与 norm 融合 | 仅 N4 profile 指向 Down 且收益上界达门 | 同模型/同计算语义的真实推理加速 |
| P1 W95-05 | 正确性、长上下文、真实 Agent 联合验收 | W95-03 或 W95-04 达门 | 质量、安全回滚、任务效率 |
| P2 W95-06 | Trellis 小矩阵 codec 外部对照 | 前面已有质量基线，且同字节 IQ 曲线不够时 | 技术储备，不进入主线格式迁移 |

不设“输给 Water 就停止自研”的门槛。每个新优化候选可以因不达标收口，NemoChonk 自研路线继续。Water 运行时不作为部署替代品；它的公开 95B 数据可作为 N0-c 外部质量曲线，不要求下载全部四个大模型。

### 0.1 本轮真正新增而非重复建议

- 现有方案中的热点专家缓存、双衰减、按字节命中、固定归约、提前路由、三流重叠均不重新立项。
- 新增的是 **在完全相同权重字节预算下，以实际任务分域校准的敏感度/误差曲线优化专家精度**，不是机械给热门专家加精度。
- 新增一条 **离散精度分配的独立 CPU oracle**，证明选中预算和字节正确，识别连续松弛/二分的离散跳点；并不另起炉灶做全模型训练。
- 只在 profile 证明值得时，为 95B down 投影考察 Split-K 的分片、归约、归一化，不重新打开 Qwen4 已失败的共享表、通用 PTX 或持久 kernel 方向。

## 1. 版本、证据和事实边界

| 对象 | 固定版本 / 参考 |
|---|---|
| Water | [main c7fae9dab83568771a5a7b0bcd3958fe51493125][water]，Apache-2.0 |
| 95B Water 权重 | [HF 65b59582ddae7b46d5cfa9bef9b46c2e38d6146d][w95] |
| Qwen4 Water 权重 | [HF 8fea601385a16de0bad271aa534f2cfcb3237cf6][wq4] |
| 论文 | [Water: Optimal Mixed-Precision Quantization for Large Language Models][paper]，项目预印本、work in progress |
| 数学证明 | [Lean 4 库][lean]，[离散乘子定理][lag]；非端到端模型证明 |
| 本项目引擎 | [inkling-4090-engine 7e6a0ecfd467047bee36a5e39761ad42e181a201][engine] |
| 本项目台账 | [CodexGame 4090-report cc5e0e05e0904c797a2f146e4686b8403ac6abfb][ledger]，v3.0.566；[v565 审阅结果][review] |
| 原生合同 | [llama.cpp 1642219b9d39a152f273ed18627efc509affa075][llama]、[官方实现][mistral] |
| GSQ-RCO 权重 | [ISTA-DASLab e91443894077fb5c48c426c242fe05e277bf9137][gsq] |

[事实] Water 仓库标题仍有 Spherical Tail-Biting Trellis Codes 字样，但当前主线采用固定码率二维 trellis 与高码率旋转标量编码；旧球面码的部分证明保留于归档 tag。不要把归档算法、主线论文、旧 CUDA 运行时及不同 HF revision 混成一个产品。Qwen4 卡的 m4.0d4.0 固定 revision 已核实 KL 0.075 / Top-1 87.9%，不是搜索旧缓存中的数字。

[事实] Water 代码 Apache-2.0；若引用代码保留版权和 NOTICE、标明修改。模型权重许可另行适用：95B 的发布子目录附 Mistral 5 Ecosystem Open-Weight License；不要把代码许可当权重再分发许可。新实验不上传模型、校准私有代码或客户信息。仅交付计划以及可公开的汇总指标。

## 2. 算法审计：哪里是真创新

### 2.1 单乘子精度分配的意义

给每个独立单元 u 的可选量化格式 o 一个实际成本 r_u(o)（包括对齐、scale、码表、元数据等）和失真代理 d_u(o)。对每个非负乘子 λ 独立选出 argmin[d_u(o) + λ r_u(o)]。λ 增加，所选总字节非增。Lean 的定理表明，在这个选择恰好产生的总字节 B(λ) 之内，没有其他分配具有更低的**可分代理失真**。

重要限制：

1. 离散格式的字节曲线可能跳过目标预算。二分得到的可行点只是一个候选，不能保证任意预设预算下全局最优；切换同收益候选、局部交换或精确小规模 DP 可以审计边界。
2. 真实 logits KL 并不严格可分：不同层量化扰动会耦合、累积；路由 top-k 翻转、ReLU²、循环状态及稀疏 index 改变均可能放大误差。
3. 论文使用近似二阶 Fisher 代理，实际需要留出任务验证。形式化数学不是“无损模型”认证。
4. 当前公开 95B pack 的参数为统一 dense_rate、moe_rate；并非已将 14,336 个专家逐个做 Fisher 最优分配。[打包源码][pack]。这是研究机会，不是已验证的 95B 功能。

### 2.2 为什么比单纯权重统计更值得研究

论文中 Fisher 近似以每个单元的梯度迹与权重能量结合构成误差权重。若假设旋转后误差均匀，便可估计不同位宽带来的预测分布失真。实际推理可以用更轻的激活加权误差代理：

    D_u(o) = Σ_t α_t || (W_u - W_u^o) x_t ||² / Σ_t α_t
    gain(u, a→b) = [D_u(a) - D_u(b)] / [Bytes_u(b) - Bytes_u(a)]

其中 t 是真实访问该投影的 token，α_t 可用实际路由权重平方作为初始代理，并须保留不加权对照。对完整专家的输出误差还应实际经过 clamped ReLU² 和 w2，避免仅比较两个矩阵的重构 MSE。绝不把 proxy 当成下游准确率，完整反馈由教师 KL 与真实任务提供。

Water 的连续近似解释了稠密和稀疏参数的精度差；在“每类具有相同活跃输出能量和编码常数”的特殊假设下，dense 相对 top10-of512 的理论差为 0.5 log2(512/10) ≈ 2.84 bits。**不能直接套到实际 95B**：每层频率、投影类型和敏感度不同，Nemo 的双投影并不等于 Qwen 的 fused gate/up/down。公开 GSQ 分配恰好是 w1/up 普遍更高，而论文某些 SwiGLU 推导给 down 更高，正说明需要实际测量。

### 2.3 当前 codec 和 GSQ 的区别

| 内容 | Water 主线 | 当前 GSQ-RCO |
|---|---|---|
| 搜索目标 | Fisher 加权的离散码率、可考虑路由翻转代理 | GSQ 学习离散格点和 scale；RCO 在预算内分配 tensor 类型 |
| 低位编码 | 随机 Hadamard 变换、固定率二维 bitshift-trellis、向量表 | 标准 GGUF IQ/K 量化块，混合类型 |
| 解码 | CUDA 生成式 packed kernel、查表再进入 MMA，部分 INT8 激活 | 已有 SM89 IQ 分组 GEMV/GEMM、DP4A 等 |
| 运行格式 | 专用 safetensors + manifest，不是 GGUF | GGUF，现有加载和计算有基础 |
| CPU 冷专家 | 上游公开文档仍列异步搬运为未完成；未找到可复用的 Xeon VNNI 冷专家路径 | N0–N2 核心目标，需实现 CPU IQ+GPU 语义一致 |
| 精度分配粒度 | 理论支持一般单元；公开 95B 专家统一指定 rate | 已做 tensor 级分配，实验可研究 w1/w2 及专家级精度 |

低位 trellis 以固定长度符号和 LUT 解码减少熵码串行依赖，论文中 2、3 bpw 对应约 1、4 KiB 的表；高速流式 MMA 并不自动比现有 SM89 IQ/DP4A 快。5、6、8 位则转向旋转后标量编码。旧球面码“Exact”的含义是特定编码问题求解，不是无损压缩。[论文源码][tex]

### 2.4 论文的真正成绩与边界

作者在小型/中型密集或混合架构上对比相同磁盘大小的 uniform 与 Water 分配，部分 2–9B 模型的 KL 降低约 21–43%，Muse-30B 3 bit 的 KL 改善约 5.1%。这些是**相对均匀分配**，不是相对于已经精心搜索的 GSQ-RCO。模型和任务分布均不同，不可以承诺 95B 比 GSQ 再好 20%。

## 3. 95B：实际数据、容量与质量

### 3.1 固定原始数字（报告值，不是本机实测）

[原始质量 JSON][quality] 的协议是 2×1024、2046 个 teacher-forced 预测，原生 MXFP4+BF16 PPL 5.8513。

| 版本 | 磁盘 GiB | 计算权重 GiB | Top-1 一致 % | KL nats | KL p99 | PPL | 3090 tok/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| m1.5d4.0 | 25.3633 | 19.1614 | 58.99 | 1.14649 | 6.93222 | 17.1205 | 103.8 |
| m2.0d4.0 | 30.6133 | 24.4114 | 75.07 | .37228 | 3.02663 | 8.2845 | — |
| m3.0d4.0 | 41.1133 | 34.9114 | 86.80 | .10006 | .92189 | 6.4426 | — |
| m4.0d4.0 | 51.6133 | 45.4114 | 89.78 | .05880 | .51301 | 6.2683 | — |

- m1.5 的 Top-1 一致率很低，PPL 约为原生的 2.93 倍。即使不以 PPL 判定最终 Agent 能力，此差距也不支持质量第一的直接替换。
- 3 bit 版本的 routed weights = **31.7607 GiB**（56 个 expert tensor）[分项报告][m3report]；GSQ-RCO IQ3_XXS 为 **30.492 GiB**（台账），多 1.269 GiB/约 4.16%。两者 pack 内容、保留模块/格式不完全一致，比较时拆出相同参数，不把磁盘总大小当作权重显存。
- Water 3 bit 的 41.11 GiB 不代表全模型平均 3 bpw；m/d 是组件名义码率。论文 m1.5 包约 16.01 GiB routed、1.63 GiB dense、7.72 GiB passthrough，计算权重显存又排除 CPU embedding、视觉与 MTP；不可用 25.36 GiB 磁盘直接推导显存。
- 1M K4V2 显存栏属于模型卡口径，并非 1M 真实生成速度/质量证明。实测工程日志在留出 2K chunk 工作区后报告约 240K 容量，而速度只给位置 500/16K 的固定 token 约 165/155 tok/s。
- [短请求原始性能 JSON][speed]：21 token 输入、128 token 输出、3 轮中位 102.9 tok/s；3467 tok/s prefill 是 1024 token；[12/23工程日志][notes] 5×200 固定步骤无采样、没有留存 JSON。不同日期/版本/计时范围数字不可合并。
- [流式教师脚本][teacher] 直接走普通因果 SDPA，并没有 NemoChonk DSA top-2048 选择。因此在 ≤2048 可作为第二参考；不能将其长度直接改为 130K/200K 并宣称等价教师。N0/N1 已有 llama.cpp 正确 DSA 参考，保留该主线。
- 上游 [Open work][openwork] 明确列 95B 长于 2048 的对照质量、异步冷权重传输等未完成。主线不应等待这些工作。

### 3.2 为什么保持 GSQ-RCO 主模型

| 发布版（GSQ） | 名义 BPW | 容量（GB 十进制，不含另置 MTP/视觉） | 5任务平均 | Base 恢复 | Terminal-Bench 2.1 | DeepSWE 1.1 |
|---|---:|---:|---:|---:|---:|---:|
| Native | 4.79 | GPU权重 56.46 | 85.88 | 100% | 86.52 | 70.80 |
| IQ3_S | 3.25 | 文件 39.97 | 85.76 | 99.9% | 87.64 | 69.91 |
| **IQ3_XXS** | **3.00** | **37.01** | **85.69** | **99.8%** | **86.52** | **69.03** |
| IQ2_S | 2.75 | 34.05 | 84.77 | 98.7% | 87.64 | 68.14 |
| IQ2_XS | 2.50 | 31.09 | 81.62 | 95.0% | 77.53 | 60.18 |
| IQ2_XXS | 2.25 | 28.14 | 82.29 | 95.8% | 82.02 | 57.52 |

数据来自 [发布方模型卡][gsq]，high effort，Agent 两项分别 89/113 题每个模型单次。微小差异不可判定显著；低位 Agent 下降却是应重点验证的风险。上述不是我们机器的结果。Water WikiText 漂移没有同语料 GSQ 基线，不能从表直接断言某项精度高几百分点。

IQ3_XXS 文件 37,009,231,456 B（34.4675 GiB），SHA256 2cf406d8e2e4d1ac09012c77a5e47a0933ff91d2a80b174dffa053b067285276；IQ2_S 31.7131 GiB。保证 N0 比较相同文件 SHA；在模型成熟前，不为了另一个格式频繁下载大包或占用 4090。主计划记录磁盘可用约 87 GB，需以实际剩余量更新。

### 3.3 Qwen4 的影响：只保留可复用教训

[固定 Qwen4 卡][wq4] m1.5/m2/m3/m4 分别 KL .530/.269/.115/.075；Top1 71.4/79.1/85.4/87.9%；3090 49/48/49/47tok/s。结果为约 12,276 WikiText 预测、synthetic pair-level feedback，不是本地 Swift+GSQ IQ3_S、PLE、DFlash2、xhigh 真实任务。水牌权重体积不含完整 PLE/运行时。v565 已关闭独立 Qwen4 量化优化；只学习校准方法，不动生产路径。

## 4. 针对异构的质量与性能目标

### 4.1 模型结构和不可变合同

Nemo 28 个 routed MoE，512 选10，每生成 token 合计 280 专家访问。两矩阵 768→4096→768；路由 sigmoid+bias 选取，权重使用原 sigmoid 归一再乘 3.16。shortcut 的 router 和 expert 与 mixer 从同一残差开始；shared expert 必须等 mixer 写回。激活 relu(16 tanh(x/16))²，残差完整 3×3，Householder 三遍只在首遍衰减/末遍读出。8 DSA 层 16Q×256、1KV×256（NoPE），独立 index 4×128、top2048，短上下文仍写索引。W95 不改变这些合同。

### 4.2 成本模拟：节省字节到底有什么用

主计划 200K、BF16 KV、裁剪 MTP 条件下约 17.8 GiB 路由专家池（30.492 GiB 全 bank 的 58.4%）。平均专家 2,283,813 B，最大 2,703,360 B，共 11 种尺寸。主计划 N0 复测 pinned H2D、CPU AVX2/VNNI、并发内存竞争。

| 假设释放的可用显存（MiB） | 等效平均专家槽数（理论） | 说明 |
|---:|---:|---|
| 128 | 58 | 按平均实际字节，不含槽碎片 |
| 256 | 117 | 可能给热层补容量 |
| 512 | 235 | 可用同字节质量/容量 A/B |
| 1024 | 470 | 约等于 BF16→FP8 KV 200K 的量级 |
| 1300 | 597 | 接近 Water m3 相对 GSQ 多花的容量 |

实际槽数取决于投影类型、slab class 和碎片，不能把等效平均值直接写为命中率。相同字节的“提高质量”与减少字节的“提高容量”是两个不同研究目标，第一轮只优化前者。

  理论每 token active routed bytes ≈ 280 × 2.284 MB = 639.5 MB
  若 byte-weighted miss 下降 1pp，少处理约 6.395 MB/token
  H2D 8.1 GB/s 上界约 0.790 ms/token；CPU 43.5 µs/MB 上界约 0.278 ms/token

两者不是相加：取决于冷专家分配给 CPU 还是搬运，以及 mixer 把多少成本盖住。以 9 ms/token 的**假设基线**举例，如果改善 2 个百分点命中，且全部 CPU 路径成本有 25% 未被盖住，则最多约省 0.139 ms，即约 1.6% token 吞吐增幅；若全部 H2D 且未盖住 25%，约省 0.395 ms，即约 4.6%。这仅演示敏感度，不是测得的新收益。

### 4.3 三条可验证假设

H-Q：固定 routed 总字节和 GPU expert pool，按真实任务敏感度重新分配，能降低 held-out KL 与其长尾而不降低 Agent 分数。
H-M：在质量门通过的条件下减少至少 256 MiB 专家实际字节，可由槽池重新分配并降低实际 cold wait，提升成功任务速度。
H-K：相同权重/量化/路由及数值顺序下，Down 分片和归约减少关键路径，折算整模型端到端 ≥3%。

预期分档：保守 = 无实质增益，仅获得可靠的训练/任务敏感度数据；中性研究目标 = 同字节质量更好且无任务退化，或可用容量增加 256–512 MiB 且实测端到端 ≥3%；乐观研究目标 = 实测 byte-hit 多 2pp 后按上述测得的 exposed wait 决定；无本机基线前不能预测绝对 tok/s。N3 的 130K≥100、200K≥85 tok/s 属于主线初始目标，不因这篇论文抬高或降低。

## 5. W95-00：先确立独立的质量尺子

**依赖：** 并入 N0-c/N1，允许离线读取公开统计，不下载全部 Water 权重，不启动新 GPU 窗口。

**交付物（拟议，不表示已存在）：**
- ledger/tools/nemo/water_study/reference_sources.json：repo SHA、HF revision、checkpoint SHA、版本、单位和测量协议。
- ledger/tools/nemo/water_study/reference_protocol.md：teacher/reference 的命名与适用长度。
- frozen_eval_manifest.json：切分/题目 hash、模型模板、seed、sampling/effort、上下文 token ID hash。

测试步骤：

- [ ] 核实已用 GGUF 和 MTP 指纹、实际量化映射、模型来源及权重许可。
- [ ] 复现 Water 公共 2×1024 评估协议的原始统计；暂时只用公开结果，不冒充本机实测。
- [ ] ≤2048 可将流式 native MXFP4 教师作为辅助 oracle，与正确 Mistral/llama.cpp 实现以同 token IDs 对照。
- [ ] >2048 的 teacher 路径强制正确 DSA index/top-k；禁止 F.scaled_dot_product_attention 全量代替稀疏 attention。2047/2048/2049 的索引边界专测。
- [ ] 6K/20K/60K/130K/200K 同源 IQ3_XXS 参考，按主计划 N1 的 KL 比值目标≤1.2，>1.5 不放行；这里是实现正确性，与量化候选质量阈值是两件事。
- [ ] 将原生教师、相同 GGUF 参考、同一自研量化基线分别记录，不混用 KL 分母。
- [ ] 先用两篇相似文件/多次重复路径名查找任务与工具 ID 精确复现，区分模型本身长文失误与实现错误。

**终止条件：** 若权重/模板/索引合同不匹配标为 BLOCKED，继续 N1 修复或生成参考，不做量化搜索。此工作不要求 95B 运行时提前支持 Water 格式。

## 6. W95-01：真实轨迹校准，不让热点替代质量

### 6.1 为什么这一项值得做

Water 自己的 [Qwen4 失败实验][dead] 和 [原始混合专家消融][mixed] 显示，约 12.2 GB 等字节，一半专家 2 bit 一半 3 bit：

| 精度分配 | KL | Top-1 |
|---|---:|---:|
| 随机 | .2126 | 80.91% |
| 全局挑选 | .1874 | 81.81% |
| 每层挑选 | .1822 | 82.10% |

每层挑选相对随机的 KL 减少约 14.3%，但仍高于作者对 Unsloth 插值得到的约 .169，且不是严格同 runtime 对照。使用不合域合成训练文本时，真实 Python 的专家使用相关性约 0.04。故“选专家”有研究价值，“选热门专家就降低质量损失”不成立。

### 6.2 只读数据管道

主计划已含路由号、rank、访问/命中字节、时间；复用该观测，不建立独立 Context Engine，也不长期保存真实请求正文。

拟新增 schema water_trace.v1： 
- run/model/format/task/group/prompt_hash/seed/context_bucket/position/layer/rank/expert/projection。
- route margin = sigmoid+bias 排序第 10 与第 11 的差；记录原 sigmoid 归一权重及 layer stride。
- 以采样激活的匿名二阶统计、范数、访问次数、实际输出误差代理替代正文/token dump。
- 模型/引擎 SHA、dtype、chunk、冷/热请求、state epoch、MTP 是否关闭、page bytes。
- 聚合域：代码生成、代码修复、工具调用、多文件阅读、数学/推理、普通问答、中英文混合；重点是真实编程/Agent 域。

**划分原则：** 按 repo/任务/完整会话分切 train/validation/hold-out；长段不能拆片泄漏到另一个 split。冻结 split 与 seed，按上下文长度及领域分层。初期预算建议 64–128 条训练轨迹、32–64 验证/留出轨迹（可复用 N0-c 和既有公开评估任务但不得用正式 55 题测试结果调参），后续以置信区间决定扩样。只采样必要聚合统计，保留稳定 hash，不向外部站点发送私有语料。

### 6.3 消融矩阵（相同实际字节 / 相同教师 / 相同 MTP 关闭状态）

| ID | 方案 |
|---|---|
| Q0 | 原 GSQ-RCO IQ3_XXS |
| Q1 | 同预算随机选，3个已登记 seed |
| Q2 | 同预算按真实热度选 |
| Q3 | 按层、投影依赖的加权输出误差收益选 |
| Q4 | Q3 + 跨域鲁棒估计 + 低 router margin 风险 |
| Q5 | Q4 + W95-02 的误差反馈，候选收益有证据才进入 |

分配在初期可以只做 paper/CPU 重放和候选排序，不能声称实际模型已变好。先用同层原生/候选格式矩阵的实际误差，在 validation 上评估 gain 排序；冷门 expert 样本不足时 shrinkage 到同层/同角色分布并保护基线位宽。最少样本/有效秩与回退阈值在第一批 train 数据上冻结，不按 hold-out 调参。

- [ ] 路由日志与模型权重 selector 一致，对 position/layer/rank/expert 去重和缺失检查。
- [ ] 热度和实际访问字节重放结果与 N2 回执对上。
- [ ] 同格式误差重算与 scalar oracle 对拍；评估实际 expert end-to-end 输出，而非只比较 W1 的 NMSE。
- [ ] 分域排序报告 Spearman、top-k overlap、bootstrap CI；用同题整会话 bootstrap，避免 token 假独立。
- [ ] 只有在两类关键领域（代码/工具）和总体留出误差都优于 Q0 或有明确误差成本改进，且未增加实际预算，才进入 W95-02/03。
- [ ] 冷门样本少、域排名反转时，保留原 GSQ；禁止“无证据低频就降位”。

## 7. W95-02：分专家 Up/Down 校准与分块误差反馈

Water 的 [反馈实现][feedback] 会为每个 expert 分别统计 XᵀX；W2 的 CPU h_e2 数组 shape=(512,4096,4096)，float32，单个数组恰为 32 GiB。加上约 31 GiB pinned GSQ bank 已触及主机 62.5 GiB 上限，更不用说原始 58.94 GiB、激活、OS、工作区。不可直接照抄整个脚本。

### 7.1 实施设计（拟议文件，路径可随 N1 layout 统一）

- tools/nemo/water_study/collect_stats.py：按 layer/expert/projection 分片读取数据；统计样本数、对角/Frobenius/分块 Hessian、route margin。
- tools/nemo/water_study/feedback_candidate.py：接受 reference 矩阵、候选合法块类型、统计及固定 seed，输出实际字节及误差报告；不覆盖原 GGUF。
- tools/nemo/water_study/test_feedback.py：小维度正定/奇异统计、无访问专家、padding、scale 边界、重构误差、hash。

内存设计：
- 每个 W2 完整 4096² FP32 Hessian = 64 MiB；一次一专家或若干专家，先做对角或 128/256 block 统计。256×256 FP32 单 block 256 KiB，16 block 共 4 MiB；不保留全 512 个专家的完整阵列。
- W1 768² FP32 = 2.25 MiB/expert；w2 必须用真实 clamped ReLU² 后输入，而不是 raw shortcut 激活。
- 权重按 tensor/expert 顺序从文件分段读取、不要把 native 与 GSQ 全驻内存；维护共用 prefetch 预算，不在 N2 持有生产 pinned bank 时离线同时运行。
- 建议独立校准 RSS 硬限制 8 GiB（首次独立测量可调），保留至少 4 GiB 主机可用；超出即缩小 batch/chunk 而非 swap。原生完整包与 GSQ+草稿很可能超过盘余量；先核实空间，按合法访问允许的最小段读，禁止擅自清理用户现有文件。

分阶段算法：
1. 先做小型真实矩阵与等格式 A/A，检查 scalar 反量化。
2. 只在已观测候选上测原 GSQ vs 真实激活加权重新量化 vs block feedback；若原生格式不能获取，标为 BLOCKED，不从低位权重反推原生再声称同源。
3. 评估权重重构、输出误差、激活 outlier、router rank 和最终 layer 输出；不将 RHT 变换后的数据直接当 IQ 码字，反馈目标必须生成现有合法 IQ/K 块。
4. 完整 inverse Hessian/Cholesky 只在簇内显著改善时试；ridge 先冻结。异常或近奇异矩阵用对角/同层回退，原 GSQ 可恢复。
5. 如果结果只有同矩阵 MSE 改善但 teacher KL/真实任务无增益，不进入 runtime。

- [ ] W1 与 W2 使用的激活位置和量化角色分别匹配模型合同。
- [ ] 未访问专家按同层同角色回退，报告样本数和估计置信度。
- [ ] 峰值 RAM、磁盘、tile、CPU 时间记录完整；无 OOM、无 major fault 导致不可控运行。
- [ ] 单层真实 routing batch 使用 same raw source 的 baseline/feedback candidate 对照。
- [ ] 输出合法 quant type/offset/length 校验与原始权重哈希，不生成伪 GGUF 或暗中改变模型。

## 8. W95-03：同字节精度分配器与异构缓存契约

### 8.1 两级粒度，按成本控制工程量

A 级：只在现有 56 expert tensor 的 Up/Down、layer 级别重新分配支持的类型。无新运行格式，先赢过 GSQ-RCO 的既有分配。各候选来自同原始 native checkpoint。真实字节预算以 GGUF 的实际 tensor stride、padding、block scale 为准。

B 级：确实看到“同层专家的敏感度差异”带来 A 级无法获得的收益时才试 per-expert mixed type。普通 GGUF 的一个三维专家 tensor 通常共享 dtype；**不允许**同一 tensor 内混入不一致块格式让 loader 误读。由独立 sidecar/多个合法 tensor + 明确索引映射表达，候选实验才扩展 N1/N2 的 projection descriptor。避免为了 Water 发明全新统一模型格式。

### 8.2 约束、算法和接口

以 byte budget B0=原 IQ3_XXS 真实 routed bytes（实际加载读取精确值）为硬上限；static/embedding、draft/KV 保持相同。可选 format 必须已有 CPU/GPU 成对实现，或标为不可部署。对齐/slot fragmentation 单独核计，而非把所有 bpw 统一乘参数量。

拟接口 choose_allocation(candidates, bytes_cap, resident_cap, frozen_policy) -> assignment + certificate.json。输入每个候选：layer/expert_group/projection, format, bytes_on_disk, bytes_cpu, bytes_gpu_slot, error_train, error_validation, native_hash, required_kernels。输出选中组合、λ、未利用预算、solver gap（仅在精确对照时才报告）、每层字节、峰值内存、预估成本和拒绝原因。

- 先按总存储约束扫描 λ，确定离散跳点和并列选择；保持可行候选。
- 对剩余空间尝试确定性一换一/一换二局部交换；小规模穷举/DP 验证代理分配器结果，记录没有达到精确最优的情况。
- 独立测缓存位置：hot placement based on byte-aware heat/exposed-cost；精度 selection based on calibrated quality。不要将一个专家命中频率当作 quant error 权重的全部。
- 将目标设为质量优先字典序：硬质量/完整语义 → 实际字节可行 → proxy 下降 → exposed time 最小；不允许通过动态降精度按热/冷热切换来提高命中率。
- 同一 checkpoint 的某个专家存放 CPU/GPU 必须使用相同权重码，禁止调度中改变权重数值或换专家。新增 size class 要测 SlabPool 4MiB 分块碎片，保持对齐和 per-slot generation。

- [ ] 测试并列、空候选、预算小于最小组合、不连续离散预算、候选缺 CPU kernel 均做可解释失败。
- [ ] 8–12 个小单元的穷举 oracle；预算跳点不冒充全局最优。
- [ ] Q0–Q5 的 disk bytes、实际 resident slot bytes 与 N2 指标一致。
- [ ] Q0 与 sidecar disabled 模式逐位相同，模型原文件 hash 不变。
- [ ] 同层专家 offset/type/length 边界，包括跨 shard 和重启恢复，无读取错专家。
- [ ] 先按实际任务验证等字节改善，再尝试减 128/256/512 MiB；不得以 proxy 单独验收。

## 9. W95-04：Down 专家 Split-K 的真实优化边界

Water [LatentExperts][latent] 代码从模型参数读 top10/512；notes 中的 8/512 是旧文档笔误。它在 W2=1.5bit 时走特化 expert_sum_r15，由多个 block 各算部分和、后续 norm/归约；其他 rates 走完整专家输出。prefill 根据 expert 分组重复使用权重，并对中间激活 INT8；这些不同数值政策不能直接套到原 IQ。

代码：[kernel][kernel]。特化路径先乘 row_scale×router_weight，再对 rank×split 的部分和归约；常规路径先舍入完整 expert 输出再乘 routing weight。因此“结果可重复”不等于“和现有实现逐位一致”。本项目 N1/N2 必须优先保证相同块整数累加、组级 FP32 顺序、激活函数、RMSNorm 及最终升维的一致性。

### 9.1 只在 N4 开门条件成立后启动

测 8K/32K/130K/200K，分 plain decode、真实 w1/4/8 verify 以及长 prefill。重点记录 Down critical-path（非 profiler summed duration）、GPU 活跃专家数、K split count、partial bytes、L2/DRAM、CPU cold ready 时间、route rank、MTP committed tokens。

若 Down 仅占端到端 5%，即使内核快 20%，整链约省 1%，不必开工；若占端到端 20%，20% 内核耗时降低的理想值为 4%，再扣除新增同步和 partial 读写。以实际重叠后的 critical path 和测量区间决定。

拟议实现：在 Nemo 专用 CUDA 内核内保留基线，另外以 feature flag NEMO_EXPERT_DOWN_SPLIT=1/2/4/8 选择。每个 expert、split、output tile 写私有 partial；按原数值合同归约，不提前改变权重乘法或舍入。若无法在严格模式保持一致，则归入独立数值候选而非无损优化，先过完整质量门。N0 CPU 与 GPU 数值合同未建成前不能声称逐位一致。

- [ ] 测 K=4096,N=768、10 experts、各种 hot/cold 混合及不足一 tile 等边界。
- [ ] 逐组/逐 rank 值，固定顺序 reduction、激活、norm、readout；重复 100 次 hash。
- [ ] CPU/GPU placement 改变、非整除 split、多个 width 行、reject/rollback 都覆盖。
- [ ] A/A identical binary、A/B/BA 随机化、至少 5 次真运行；同一硬件驱动/频率政策，只被动记录 SM 频率功耗。
- [ ] 至少 3% 端到端（或关键路径折算达到主计划相应门），没有 p95 恶化/quality regression 才接受。仅 kernel microbenchmark 变快不算。
- [ ] flag 关闭恢复 exact 原路径；profile 与 W95-03 量化改动不得混跑。

## 10. W95-05：质量优先联合验收

严格区分三个问题：

| 门 | 问题 | 参考 |
|---|---|---|
| Correctness | 同一 checkpoint 是否正确执行 | 同源 GGUF/同 token teacher、N1 KL 门/逐位合同 |
| Quant quality | 改变权重是否降低能力 | 同源 native teacher + 原 GSQ baseline，真实任务 |
| Performance | 实际一次任务是否更快 | 本机真实 130K/200K、同 effort/上下文/输出质量 |

### 10.1 质量与真实使用矩阵

| 类别 | 条件 | 拟议验收 |
|---|---|---|
| Kernel / loader | 逐层、专家边界、KV/DSA边界、走不同 cache slot | 无错误、无非有限数；严格路径按同算法合同逐位一致 |
| Teacher forced | 6K / 20K / 60K / 131072 / 204800；代码、工具、中文等 | 同模型实现依 N1；权重候选相对原 GSQ 的均值 KL 与尾部不得劣化；同源 native teacher、同 token |
| 稀疏检索 | 2047/2048/2049，near-tail 重复函数、工具参数精确校验 | 真实长上下文必须走 DSA，不能用全量 attention 伪造 |
| 多轮 Agent | 主计划 55 题、high/max 各测，5遍 | 错误工具、漏步骤、非法格式无新增；题级 paired 结果与 wall/success |
| 草稿 | N5 lookup/pruned/native MTP 各自 | 首先 plain 证明量化质量；同 target 的 spec/ordinary 验证另行通过，记录 acceptance/committed token |
| 冷热/恢复 | 冷、prefix-hit、chunk切分、取消、重启恢复 | 不中断合同，不跨 epoch 错读/污染 KV 与 recurrent |
| 资源 | 130K/200K 真填充，长达两小时稳态 | 无 OOM/major fault 异常、容量与实际 peak/slot 回执一致 |
| 性能 | 同 artifact、同上下文、同采样约束 | p50/p90/p95 TTFT/TPOT、task seconds/success，至少 3% 端到端才算性能优化 |

具体量化质量预注册建议：最终按主计划质量第一门决定。初筛要求 held-out mean KL 不增、KL p99 不增、代码/工具两域没有实质退化；最终采用按任务分层 paired bootstrap，成功率差 B−A 以零退化为目标，建议单侧 95% 下界不得低于 −1pp，若样本量无法分辨 1pp，标 INCONCLUSIVE 并扩样，不将“未显著下降”解释为等效。精确工具 ID/路径/JSON 错误必须零新增；特定任务最高严重性错误不可由其他项平均抵消。质量优势不以短 WikiText 单一指标裁定。以上新增阈值为**建议预注册**，不覆盖台账已冻结的正式合同。

同字节质量候选允许 throughput 不增，但必须在阶段成本/任务时间上可接受并明确其收益。容量候选则还需要实际减少 ≥256 MiB 可用字节（建议首筛）或经实测解释为何更小容量仍能稳定跨过阈值。

- [ ] A/A 测出自然噪声，分领域、上下文、effort；摆脱单 prompt/短 token 跑分。
- [ ] 每组真实完成 token、reasoning token、任务成功和 wall time 均入表；对变短思考保持同质量证据。
- [ ] 保持 130K/200K 窗口不缩水；不通过关 MTP/降 effort 或少跑循环掩盖量化问题。
- [ ] 同一质量候选仅在一轮只改变一个因素，KV、draft/weights/CPU placement 分开冻结。
- [ ] 完整恢复基线，复验 Qwen4/Inkling 回归；不因 95B 研究改生产默认。

## 11. W95-06：Trellis 技术储备（最后才做）

如果 W95-01~03 表明现有 GGUF 候选的曲线没有足够改善，才独立探索 codec。

1. 固定小矩阵和真实激活，Water 的 1.5/2/3/4-bit packed decode 与原 GSQ 的真实字节、矩阵输出误差、CPU 解码吞吐、SM89 GEMV/grouped kernel 比较。
2. 只在 GPU/CPU 两端都有可实行的实现时讨论异构收益；旋转输入、scale、表和 scratch 计入实际成本。
3. 用相同字节、相同 95B 领域教师和抽样专家，证明不是因为 dense 更高或保留了不同 passthrough 才改善。对 2–3 bit 高风险范围要求真实 Agent 证据，不使用最低位短跑分作验收。
4. 若新 codec 确有 Pareto 优势，提交独立提案，审查载入格式、slot size、CPU AVX2/VNNI、图捕获、MTP、量化质量、许可再决定。主线不为它预留新的 runtime dependency。
5. KV 部分沿主计划：BF16→FP8→真实容量瓶颈才测低位。Water block-mean/bitplane 证明与 fused attention 未充分实测；NoPE K 中心化已有 NaBi 补充方案，避免重复。Water per-block μ 不能像全局固定 μ 一样直接消去，每块不同的 logit 偏移必须正确保留。

## 12. 执行清单、资源安排及回滚

建议按照既有 N0–N6 工作表整理成 PR 可读的小任务，具体路径以届时代码核对为准。没有假定 Nemo 已实现的文件或函数。单元测试先于新逻辑，逐步小提交，验收与台账记录同源。

| 包 | 输入依赖 | 资源 | 预期交付 | 判定 | 状态 |
|---|---|---|---|---|---|
| W95-00 | N0-c、固定 sources | CPU/既有校验窗口 | reference protocol + raw source receipts | PASS/BLOCKED | NOT_RUN |
| W95-01 | N1/N2 trace | CPU/复用日志 | trace stats、Q0–Q4 同域排序 | PASS/NO_GO | NOT_RUN |
| W95-02 | W95-01、native source | 分块 CPU，独立窗口 | 合法同格式候选与真实字节报告 | PASS/BLOCKED/NO_GO | NOT_RUN |
| W95-03 | W95-02、N2基线、N3 | CPU 后单独验证 | 同字节 allocation、manifest、solver oracle | PASS/INCONCLUSIVE/NO_GO | NOT_RUN |
| W95-04 | N4 hotspot >门 | 独立 GPU 窗口 | Split-K A/B、正确性报告 | PASS/NO_GO | NOT_RUN |
| W95-05 | 对应候选过门 | 既有验收 harness | 全长上下文及任务结果 | PASS/INCONCLUSIVE/NO_GO | NOT_RUN |
| W95-06 | 同格式曲线 insufficient | 独立储备 | trellis 小测矩阵对照 | CONDITIONAL | NOT_RUN |

运行回执（建议 schema）：
    study_id, work_package, timestamp, git_sha, model_sha, reference_sha, tokenizer_sha,
    hardware, driver, ctx_actual, prompt_hash, effort, seed, quant_manifest,
    byte_budget, slot_bytes, byte_hit, exposed_cpu_wait_us, exposed_h2d_wait_us,
    peak_vram_mib, peak_host_gib, disk_bytes, prefill_s, ttft_ms, tpot_ms,
    emitted_tokens, reasoning_tokens, committed_tokens, task_success,
    teacher_kl_mean, teacher_kl_p99, exact_retrieval, tool_errors, verdict, raw_report_path

回滚：所有新模型候选独立目录、只读原始 GGUF；manifest 哈希变化须使 prefix/KV/草稿缓存失效（禁止跨模型复用）；关闭 W95 feature flags 恢复 N2/N3/N4 原路径；停止候选、释放对应 pinned buffers/GPU slots、验证原模型哈希和启动逻辑；任何生产切换需另行批准。未运行不填虚构结果。若候选失败，记录原因、实测上限、失败门，回到主线，不重复搜索。

## 13. 最终建议

**值得立即吸收进 N0–N2 的，只有证据链和校准观测。** 分块校准和相同字节精度搜索是新方向，但先等 95B 运行数值正确、真实任务能力已有基线。Water 的最低位驻留说明有巨大容量杠杆，但它没有证明我们可在 130–200K 保住编程能力。3 bit published Water expert 甚至更大，现阶段保留 GSQ-RCO。CPU 冷专家路径与 GPU 热专家协同仍是最优先工程。等质量和异构数据齐备，再考虑能否在同一预算下让某些重要专家用更好的量化，而不是单纯把所有专家降到 1.5 bit。

### 参考资料与复核入口

[water]: https://github.com/OhRats-Technologies/water/tree/c7fae9dab83568771a5a7b0bcd3958fe51493125
[paper]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/paper/main.pdf
[tex]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/paper/main.tex
[lean]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/lean/Water/README.md
[lag]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/lean/Water/Allocation/Lagrangian.lean#L32-L53
[w95]: https://huggingface.co/OhRats/NemoChonk-Nano-95B-Water/tree/65b59582ddae7b46d5cfa9bef9b46c2e38d6146d
[wq4]: https://huggingface.co/OhRats/Qwen4-35B-A3B-Water/tree/8fea601385a16de0bad271aa534f2cfcb3237cf6
[quality]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/benchmarks/results/nemochonk_nano_95b_calibration.json
[speed]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/benchmarks/results/nemochonk_nano_95b_m1.5d4.0_bench.json
[m3report]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/benchmarks/results/nemochonk_nano_95b_m3.0d4.0_report.json#L5-L12
[teacher]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/scripts/eval/nemochonk_calibration.py#L325-L334
[notes]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/docs/notes/nemochonk_kernels.md
[openwork]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/docs/README.md
[dead]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/docs/dead_ends/rate_allocation_and_dense.md#L338-L355
[mixed]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/benchmarks/results/qwen4_35b_a3b_mixed_rate_experts_12x2048.json
[feedback]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/scripts/pack/nemochonk_feedback.py#L376-L443
[pack]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/scripts/pack/mistral_mxfp4.py#L146-L205
[latent]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/water/decoder/latent_experts.py#L13-L83
[kernel]: https://github.com/OhRats-Technologies/water/blob/c7fae9dab83568771a5a7b0bcd3958fe51493125/kernels/latent_experts.cu#L444-L546
[engine]: https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201
[ledger]: https://github.com/lkyprogramer/CodexGame/tree/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/ledger
[review]: https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/projects/research/2027/0102/README.md
[plan]: https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/projects/research/2027/0102/NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md
[llama]: https://github.com/ggml-org/llama.cpp/blob/1642219b9d39a152f273ed18627efc509affa075/src/models/nemochonk.cpp
[mistral]: https://github.com/mistral/Mistral5-NemoChonk-Preview
[gsq]: https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137

