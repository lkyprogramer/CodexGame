# VectorWare 启发下的 Inkling H128 / 动态 INT8 融合优化：RTX 4090（SM89）独立后续探索方案

**日期：2026-12-24（北京时间）**  
**状态：研究与工程设计，待评审；不是已实现、已验收或已上线的优化。**  
**目标硬件：RTX 4090 24 GB（SM89/Ada）、Xeon Silver 4216、约 62.5 GiB 可用系统内存、PCIe 3.0 ×16。**  
**适用对象：Inkling-2-Mini 的循环执行和预填充路径；Qwen4-35B-A3B 生产服务保持不变。**

> 给接手工程师 / Agent：先阅读本文证据及合同，再在独立实验分支完成 VH00–VH05。实施时使用项目既有 TDD、实验窗口、数值验收和台账流程。本文不授权运行 GPU、停止生产、下载大权重、修改配置或合并仓库。所有候选默认关闭，优先执行无需 GPU 的工作。
>
> 证据等级：**[实测]** 已公开报告的实验数据；**[源码]** 针对固定 commit 的代码核对；**[计算]** 根据形状或测量推导的上界；**[待测]** 未在当前 4090 验证。本文的 GPU 时间、收益阈值和实施顺序为建议合同，不是假称已有结果。

## 0. 执行摘要

本方案不以 Rust 替换 CUDA 为目标。真正值得探索的是，一方面复用 VectorWare 的 **warp 级 SIMD、连续加载、寄存器内重排、CPU/GPU 双实现对拍** 思路；另一方面针对 Inkling 最新 A100 实验揭示的 Pass 1 误差放大，构造一个真正适合 SM89 的选择性 H128-INT8 预填充候选。

本方案与当前台账 v3.0.505 的路线 A 衔接，而不改变其优先级：

1. **先完成原定 C32 R2 纯控制器 delta 接入和真实任务验收**。R2 质量是否足以替代 R3 是独立问题。插入 INT8 之前要得到未启用新量化的 R2 基线。
2. **VH00–01** 可以提前在 CPU 做：固定 D5 模拟量化语义，审计每处实际权重格式和操作映射，建立逐位/容差 oracle；不占用生产 GPU。
3. **VH02** 先在真实 SM89 现有 INT8 算子中试验选择性 Pass 1 保护，不能直接跳到全量 H128 改权重。这是最便宜的反证。
4. **VH03** 做 H128 + 全行动态 scale 的 CUDA 融合数值核，先验证等价 QDQ；它自己不是加速 GEMM。
5. **VH04** 只有前置数值、显存、收益门都成立，才做真正旋转坐标 W×A 的整数 GEMM。优先有限稠密矩阵，不全量复制专家权重。
6. **VH05** 以独立 R2/R3、多上下文、等质量和真实 agent 任务验证整体净收益。DFlash2 新 tap 仅作为后续独立组合臂。

**可能的价值**：在不重复旧 K22-N1 全量 INT8 失败实验、又不牺牲已验证模型质量的前提下，把新的循环敏感性诊断转化为适合 4090 的可选预填加速后端。

**关键风险**：A100 D5 的赢家实际上是 BF16 权重下的假量化误差模拟。真实 SM89 W8A8／W4A8 需要核算旋转后的权重、重复权重驻留、额外重新量化误差、scale 粒度变化以及现行高效 FP16 累加核的机会成本。这些不是零成本。若没有真实收益，终止本路线，不影响 C32 R2、DFlash2 和 Qwen4 生产。

### 0.1 决策表

| 候选 | 现阶段决策 | 实际交付 |
|---|---|---|
| Warp 内 H128 与行级量化数值核 | 优先低成本验证 | 与 D5 精确语义对齐的 CPU oracle、CUDA 微基准 |
| 仅后续遍现有真实 INT8 | 优先短 GPU pilot | 质量、真实矩阵族耗时、整模型 32K A/B |
| 旋转权重＋真实 INT8 Tensor Core | 有条件进入 | 小范围稠密矩阵、不更改原权重的实验 sidecar |
| Inkling C32 R2 + 新量化 | 后置组合 | 同质量、同配置、同任务墙钟 |
| Qwen4 生产 CUDA 改写 | 保持现状 | 不立项，不修改 C3a、Responses/Chat 或服务部署 |

## 1. 固定研究基线与证据

### 1.1 仓库与当前实际

本次文档生成前重新查询 GitHub 分支提交，确认：

- 引擎：[lkyprogramer/inkling-4090-engine @ ef90d89626d868e135f58d31d1f5b62d1d42cdd1](https://github.com/lkyprogramer/inkling-4090-engine/commit/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)（main）。
- 台账：[lkyprogramer/CodexGame @ cad6f5be75ca1976d15731c4b587316bb3f96709](https://github.com/lkyprogramer/CodexGame/commit/cad6f5be75ca1976d15731c4b587316bb3f96709)（4090-report，v3.0.505）。
- [A100 五方向 handoff](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)：已归档 C32 R2、DFlash2 36-visit 对齐、LoopQuant。它是本方案的直接前置证据，不是待重复调研的外部假设。
- [模型资产与执行布局](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/01_model.md)：24 物理层，core [6,18)，每 token 访问数 = 12+12R；R3 = 48、R2 = 36。hidden 2304，Q 24×128，KV 8×128，128 专家、top-8，FFN intermediate 1152。
- Qwen4 已部署 C3a 合并最多 8 verify rows，不再把并发描述为纯单请求 FIFO。最近生产引擎证据是 [v3.0.503 部署回执](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv3_deploy_20261223/README.md)。本方案完全隔离 Qwen4。

版本漂移规则：真正实施前重新查询 main 和 4090-report 的 HEAD，核对下列函数是否变更、标记哪些实验已经执行、冻结新的基线二进制和配置哈希。不要把本文示例行号当作未来版本唯一真源。不得覆写历史实验结果。

### 1.2 VectorWare 的真正技术含义

[官方原文](https://www.vectorware.com/blog/beating-cuda-with-ordinary-rust/)（12 月 23 日）比较的是大规模序列比对的核心计算，指标 GCUPS，不是 LLM 的 tok/s。已经核实的不同卡表现：

| GPU | CUDA → Rust（GCUPS） | 相对加速 |
|---|---:|---:|
| GB10 | 1,629 → 1,925 | 18.17% |
| H100 | 4,073 → 4,727 | 16.06% |
| B200 | 4,325 → 5,009 | 15.82% |
| L40S（SM89） | 3,850 → 4,076 | 5.87% |
| A100 | 1,694 → 1,758 | 3.78% |

对用户真正有关的三个事实：

- [官方脚注 9](https://www.vectorware.com/blog/beating-cuda-with-ordinary-rust/#pedantic-footnote-9)：主要对比的 batch 为 20 条独立查询，而单查询并不总占优势；大约 8 条独立查询时达到完整优势。这与 8 个存在上下文及验证约束的 speculative rows 不同。
- [SIMD 技术说明](https://www.vectorware.com/blog/simd-on-gpu/)：一 warp 对应一个 Rust 线程；宽度为 32 的向量对应 32 个 GPU lane；跨 lane 数据交换、归约用 warp 硬件原语；[线程运行时](https://www.vectorware.com/blog/threads-on-gpu/)采用唤醒预驻留 warp 的方法组织并行工作。
- [CUDASW++ 论文](https://doi.org/10.1186/s12859-024-05965-6)与 [NVIDIA compute capability](https://developer.nvidia.com/cuda/gpus)：L40S 和 RTX 4090 同为 CC 8.9，不能由此推定两者所有访存、时钟、资源上限完全相同。Hopper DPX 专项路径并非 RTX 4090 的 LLM MMA 对照。

截至本次核查，公开 [hyalite](https://github.com/Psy-Fer/hyalite/tree/0189bcbfaf9e2fa57c7fb07ad7356e02c1d259f1) 为原 CPU 版，[CUDASW4](https://github.com/asbschmidt/CUDASW4/tree/8a3bec1bfa121182e469a67d1b53c4f6ac2f338a) 对照源码可读，而完整的 VectorWare 优化版、精确编译器构建、测量原始数据和 LLM 基准尚不能由公开资料复现；[作者回应](https://news.ycombinator.com/item?id=51026884)也将更深入的归因留待后续。本文没有假定其因 LLVM、LTO 或降低寄存器数量而获胜。**只借鉴可独立实现的执行思想**，不复制未公开代码，也不引入未经审核的专用运行时。

## 2. 现有引擎已经具备的同类能力

| 要素 | 引擎现状（源码/实验） | 本方案作用 |
|---|---|---|
| SM89 专用机器码 | [build.rs L63–84](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/build.rs#L63-L84)：CUDA 文件经 nvcc -O3 编译，指定架构 cubin 并嵌入 Rust 主机端。 | 继续沿用现有构建，不重建工具链 |
| warp 寄存器重排 | [QSA qwen4.cu L509–589](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L509-L589)：32 个点积的 reduce-scatter 将 warp shuffle 从 32×5 降至 31，归约加法树不变；[HC L168–223](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L168-L223) 也有寄存器内转置与分组。 | H128 使用同样思路，针对的是尚待解决的循环量化，不是重新发明 QSA |
| 整数 dot / MMA | [gemv.cu L1907–1934](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/gemv.cu#L1907-L1934)：Q8_0 s8 MMA k32；NVFP4 解码为 s8、k16；小整数转 float 采用精确转换技巧。 | 复用整数乘法和 launch 模型，但保留独立数值契约 |
| Prefill 原生精度优化 | K22-N2c 已通过 G2、num-4L 并合入，NVFP4 FP16 部分和每32 k写回 FP32。 | 它是真实 baseline，不与较慢旧核作对照 |
| Graph / register 取舍 | [W58](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_l1_20261213/w58/README.md#L3-L19)：降低 Q6 寄存器 66→64/51 反而令 200K、宽8 verify 9.80→10.03/11.33 ms。 | 资源数值仅辅助解释，必须靠相同实际形状的无 profiler A/B 判定 |

由 Amdahl 定律，若某 kernel 占整轮时间 p，局部吞吐提高 s 倍，整体节时 = p×(1−1/s)。假设 p=10%、s=1.06，则整轮节时 0.566%，对 Qwen4 C3a 的 7.65 ms 级历史轮时仅约 43 μs；即使局部 +18%，也只有约 117 μs（1.53%）。这些只是灵敏度计算，不是 4090 性能预言。**当前 Qwen4 不为本文单独排 GPU 或重开历史关闭项。**

## 3. Inkling：新证据说明问题出在哪

### 3.1 D5 A100 实验及 A/B 结果

[方向 5 完整报告](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md) 使用 A100-SXM4-40GB；24 条校准序列，40 条评估，最长输入序列 128 tokens，评价每条末尾最多 64 个 next-token 位置，完整有效词表 200,058 维。没有在 4090 做真 INT8 延迟测试。

| 模型 | 全遍模拟 INT8 KL mean | 仅保护 P1 | H128＋保护 P1 | H128＋P1保护 KL max / flip |
|---|---:|---:|---:|---:|
| 原生 Mini R3 | .03749 | .02182 | .00981（−73.8%） | 1.3120 /1.74% |
| 原生 Base R3 | .03289 | .01231 | .00808（−75.4%） | 1.1406 /1.10% |
| Mini C32 R2 | .06085 | .01196 | .00575（−90.6%） | .5836 /1.46% |

全遍 INT8 对比 C32 R2 的 KL 是 Mini R3 的约 1.62 倍。选中 arm 相比全遍 INT8 的配对序列 bootstrap 均为负：Mini R3 差值 −.02769、95% CI [−.04078,−.01614]；Base R3 −.02481 [−.03329,−.01709]；C32 R2 −.05510 [−.07365,−.03765]。这不证明最终模型质量与未量化基线等价，也不是跨真实任务的非劣效检验。赢家由这批数据选出，因此必须独立确认。

仅量化首遍产生的 KL 相对全遍量化约 94%、87%、104%；仅量化 o_proj 输入约 93%、94%、108%。这些比例可超过 100%，因为是非线性对照比，不代表可相加的因果分解。首遍输入和早期 message/state 的误差随后可能被放大；不同遍激活的异常通道变化大于总体幅值变化。故全局静态 scale 和小步 STE clipping 不再独立重做。

### 3.2 真实的既有 SM89 基线

[07_tasks K22 证据](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L376-L389)、[04_astral_fork K22](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/04_astral_fork.md#L80)。

- **K22-N1**：现有真实 INT8 activation mma2 开启后，32K prefill 5.083→6.038 s（约慢 18.8%）。G2 set B num-3 的 mean / p90 / max 比值分别 2.36 / 2.81 / 2.04（原合同上限 2）。后续 128×128 mma4i 候选未通过前置门，未完成上卡测量。不是已知快速基线。
- **K22-N2b**：FP16 部分和切换的单族诊断；NVFP4 每 64 k 保存部分和时 max 比值 2.04。
- **K22-N2c**：NVFP4 每 32 k 写回 FP32，通过数值门（max 比值 1.02）并合入。32K 第一次 4.495→4.298 s（−4.38%），合入回执 4.424→4.222 s（−4.57%）。此为已成功的精度路径，不能误称 N2c 也失败。
- 新 D5 探针只改变 q/k/v、o_proj 和 routed experts 的输入；并未验证 router、controller、专家 down 输入或最终 head 的全面 INT8 更换。

### 3.3 深度优化与量化优化必须拆开

C32 R2 的 28.42M FP32 controller/delta_query 权重转 BF16 约 54 MiB；台账方向 1 在未训练 Mini 的 confirm 上报告 R2 NLL 3.2636→2.2391，闭合约 87.1% R3−R2 差距。方向 1 是单 token/受限分布证据，不能自动保证完整 agent 任务或长上下文表现。目标先复现精度与实际任务对照，再将**同一个 C32 R2 checkpoint** 的现行 prefill 作为新量化臂基线。

从 48 到 36 visit 是 25% 的总 layer-visit 数下降，并非任何任务都能加快 33.3%；只有整个模型总时完全与 visit 数成正比时才达到 1.333× 上界。此收益与 H128/INT8 分阶段计算，不得简单相加或借此宣称量化自身有效。

## 4. 核心技术设计：先对齐算法，再把它做快

### 4.1 D5 真正运行的数学操作（不得偷换）

依据 [d5_loopquant.py L47–73](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d5/d5_loopquant.py#L47-L73) 和 [d5_part2_fast.py L179–198](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d5/d5_part2_fast.py#L179-L198)，赢家不是每个 H128 块一个 scale。对每个 token／站点的一整行 x（输入宽 D=2304 或 3072），以 FP32 算术：

- 将 x 分为 D/128 个块，对各块乘归一化 Sylvester Walsh-Hadamard 矩阵 H（HᵀH=I，H=Hᵀ）。
- 得到 z 后，计算 **整个 token 行** 的 amax：a=max(maxⱼ|zⱼ|, 1e-6)，s=max(a/127, 1e-8)。
- q=round-to-nearest-even(clamp(z/s,−127,127))，反量化为 q⋅s。
- 每块再次乘 H，将表示转回原坐标，转换到原 dtype，再交给未旋转的权重 W。

也就是：

```text
                       D5 QDQ（质量参考）
原坐标 x → block-H128 → z → whole-row scale → q:int8
              → QDQ → q*s → block-H128 inverse → x' → 原 W 的浮点 GEMM
```

D5 中量化误差通过反向旋转回原坐标后测量，**该流程仍执行浮点乘法**。不得把 H128 误写成“量化后不逆旋转，直接输入原始 W”，这会改变线性映射；也不能将其他 arm 的 per-group-128 scale 冒充已胜出的 whole-row scale。

数值细节：

- H 是自然 Sylvester 顺序，维度 128，归一化因子 1/√128。参考用 FP32 矩阵乘法；快速 butterfly 的加法顺序必然可能不同。禁止直接假定两者 bitwise 一致。
- scale 按行，用 FP32 保存；零行 q 应全 0，scale=1e-8（因源代码下限），真实 backend 原 q8_store 对全零是另一个契约。
- 用 round-to-nearest-even（CUDA __float2int_rn 等），不能替换为整数截断、round-away-from-zero 或 INT8 −128。NaN/Inf 的检测与行为预注册；在测试 fixture 必须 fail-closed，生产实验拒绝无效输入和非有限中间值；不增加对用户请求内容的日志。
- 保护 P1 指物理 core [6,18) 第一次访问；前序、后序层和其他非 D5 站点保持现行基线。P1 保护的是受测的新激活量化，不等于将整个现有混合量化模型恢复原始 BF16 权重，也不等于清除已有 q8 decode。
- P2/P3 的共享权重、message、KV/conv 分 visit 状态、router 权重和各控制器保持独立语义。模型身份（M、B、varloop、C32 delta、A1/A4）必须写入实验清单。

### 4.2 Warp-SIMD H128 设计

采用 CUDA C++17 / SM89，纯 CUDA warp 指令。每 warp 计算一个 128 元素块，每 lane 保存 4 个 FP32 数。映射 j=lane+32r，r∈{0,1,2,3}，因此每一批相同 r 的 32 个元素连续加载；不要求用未对齐的 vector4 强转。两种布局都做仅 CPU 的地址覆盖检查。

```text
lane 0  : x[0],  x[32], x[64], x[96]
lane 1  : x[1],  x[33], x[65], x[97]
...
lane 31 : x[31], x[63], x[95], x[127]

stage 0..4 : xor offset = 1,2,4,8,16；相邻 lane 交换、求和/差。
stage 5    : 本 lane 内 r=0↔1、2↔3。
stage 6    : 本 lane 内 r=0↔2、1↔3。
normalize  : 乘 1/sqrt(128)。
```

注意 Butterfly 的高位分支不是随意交换符号：对索引 i、offset 2^k，若 i 该位为 0，输出 v[i]+v[i xor offset]；若为 1，输出 v[i xor offset]−v[i]。每次使用上一步保存的原值。仅在完整有效 warp 且所有 lane 执行同一交换指令时使用 0xffffffff mask。

单个块：7 个 butterfly 级，前 5 级每 lane 至少 4 次交换（一个块共约 20 条 warp shuffle 指令，不是仅 5 条），后 2 级可用寄存器内 add/sub。总计 7×128=896 次标量加减运算；正逆各一次则约 1792 次，加上最大值归约、量化及恢复。量级为 18/24 块×896 次/行的单向运算。

参考伪代码（不是已经提交的实现）：

```python
def fwht128_block(x):
    assert len(x) == 128
    v = [float(a) for a in x]
    for s in (1, 2, 4, 8, 16, 32, 64):
        for base in range(0, 128, 2*s):
            for k in range(s):
                a, b = v[base+k], v[base+s+k]
                v[base+k] = a+b
                v[base+s+k] = a-b
    return [a / (128.0**0.5) for a in v]
```

候选 launch：

| Variant | 组织方式 | 优点 | 需测风险 |
|---|---|---|---|
| H128-W1 | 每 token 1 CTA，256 threads / 8 warps；每 warp 顺序处理 2–3 blocks | 线程数低，多个 CTA 并行，连续 vector 内存 | 保留多个块时寄存器 pressure；必要时行级共享存储 |
| H128-W2 | D2304 用 576 threads（18 warps）、D3072 用 768（24 warps），一 warp 一块 | 实现行归约简单，少重复访存 | 每 CTA 吞吐、活跃 block 上限和波次尾效应 |
| H128-2P | 第一核变换/局部 maxima；第二核读全行 scale 再量化 | 清晰调试、基线可解释 | 多一次 launch 与中间张量流量；只作微基准或硬件确有益时保留 |

行级 scale 必须等所有实际块产出 max 后，通过 CTA shared 临时归约得到；需要 CTA 内 barrier，不能靠 warp-only max 冒充整行 scale，也不能让跨 CTA 竞态写同一行 scale。W1/W2 可将部分和暂存为 shared 或寄存器；对每 token 的最多 18/24 个 block maxima 由一个 warp 做跨 warp 汇总（未使用 lanes 填 0），同步后所有 warp 读取统一 scale。

**融合顺序**：

1. 独立 H128＋行归约＋量化输出，先做数值/launch 开销对拍。
2. 输出逆旋转 QDQ f16，并且现有 dtype/布局保持原样。可直接基于 native tensor 比较误差；它只验证被扰动输入，不假定净提速。
3. 若真实 GEMM 路线可行，再独立比较将 H128 并入 RMS 或 gate 的 epilogue，或将整数解包融合入 GEMM。不可在第一步把 RMS、controller、旋转、GEMM 和 router 一起重写，否则无法独立归因。

两个关键边界：D 除 128 不余数是当前模型事实，不是 API 通用保证；任何其他 D 或未对齐 stride 在初期返回明确 unsupported/fallback 到原路径。必须支持 T=1/2/8、首尾非满 chunk 的正确结果，但实验的真实加速调度只对长 prefill；这不是要求 decode/verify 改用新布局。

### 4.3 真实 INT8 GEMM 为什么需要权重的对应变换

用列向量表示，原线性层 y=W x，H 为块对角正交变换。令 z=Hx，则 y=(W Hᵀ) z。要在旋转后的 q 上做整数 Tensor Core 运算，需要兼容的 W_rot=W Hᵀ，或其他具有严格等价证明的因子化实现。

比较三条不同路线（不要混合结果）：

| Route | 输入及权重 | 意义 | 净速度预期 |
|---|---|---|---|
| A（参考） | H→QDQ→逆H→原 W，现有浮点 GEMM | 精确复现 D5 的激活误差语义；可隔离 H kernel 数值 | 通常增加工作；不作为加速承诺 |
| B（便宜真实试验） | 原坐标 q8 block32 输入，原 W，使用现有 INT8 MMA；仅 P2/P3 目标位点 | 验证 Pass1 保护能否救回既有 K22-N1，揭示当前混合量化真实代价 | 未知，历史全量 INT8 慢 18.8% |
| C（新真实候选） | H 旋转＋per-token int8；离线解码原 W、旋转输入列、重新编码 W_rot；新整数 GEMM/GEMV 合约 | 验证 H128 质量收益是否可转为 SM89 加速 | 未知，受 W_rot 体积、重新量化、kernel 效率限制 |

特性：

- 现有 [ops.rs L970–1013](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/ops.rs#L970-L1013) 的 QAct 为每 32 个值配一 FP32 scale，可附加 f16 plane。D5 赢家是每 token 单一 scale。首先建立兼容层：将同一 scale 广播成每32块多个值用于 reference 对拍（可选），不改全局 QAct 的含义。真正性能臂再使用单 scale layout，由专用入口解释。
- W_rot 必须由 **实际候选 checkpoint 的有效权重** 构造；将已经量化的 NVFP4/Q8_0 解码不可能获得原始 BF16 的丢失信息。以 BF16 原始权重和有效解码权重分别成臂，绝不可把不同模型输入混成“kernel 优化”的收益。
- NVFP4 在旧 INT8 路径的整数码只来自 E2M1 反量化结构，旋转后的权重一般不再具有同样可利用的码分布。量化 W_rot 至 Q8_0 或新的格式属于新资产、新误差来源，需要单独完整质量门；若重新压到 NVFP4，质量同样待证，不视为无损。
- 可先对单个 W_o 或一组小的稠密 q/k/v 投影做 W_rot sidecar，保留原 W 给 P1 和非实验状态。真实 GEMM 仍需验证 WT/转置、K 分段、各 block scale、输出恢复、累加顺序以及 Tensor Core fragment layout。SM89 只能用实际支持的 mma.sync / shared-memory load，不借用 SM90/SM100 的 TMA/WGMMA/TMEM/跨 CTA 集群。
- 不引入每访存 tile 动态 H 旋转整份专家权重的复杂路径，除非样本微基准证明含解码、变换、scale、MMA 的真实端到端时间明显小于现行 mma4h32。不能把预处理放在计时区外后说“无开销”。
- 对于 C route，单一激活 scale 可能减少 activation scale 加载与 int-to-float epilogue 工作，但 W 的量化尺度仍依 K block 变化，不能错误地把不同 weight scale 的 int32 partial sum 先合并再整体缩放；必须按原量化等价契约分段乘尺度，或另设权重 scale 合约并重新质检。

### 4.4 内存预算与为什么不能全量旋转专家

模型核心 12 个物理层共享。以下大小为形状推导，忽略 allocator、tensor alignment、导入时 staging、量化元数据、Graph 和额外设备工作区，不是实际占用；所有候选实施前必须从模型文件头核对每层形状。

稠密部分以 core 每层 q=(3072×2304)、k/v=(1024×2304) 各一份、o=(2304×3072)：

- 每层 18,874,368 权重；12 层 226,492,416。
- 额外 W_rot 若为 Q8_0（34 bytes/32 values）：229.5 MiB（原 W 仍需留存）。仅 12 层 o 的额外 Q8_0 约 86.1 MiB。
- 若 W_rot 保留 BF16，则整个 q/k/v/o 核心投影增加 432 MiB；没有专家权重、gate/relative bias 投影的重复。
- 专家 gate/up：128 × 2 ×1152 ×2304 ×12 = **8,153,726,976** 权重；仅这些矩阵的额外 int8 原始 payload 就要 7.59375 GiB；Q8_0 含 block scale 约 **8.0684 GiB**。把稠密和专家 gate/up 都做双驻留的 Q8_0 副本总计约 **8.2925 GiB**。
- 若额外专家副本假设理想化 4.5 bits/value，payload 仍约 4.2715 GiB（不含另一层量化布局开销与其他缓冲），质量与性能尚无证据。模型内已有原专家权重，不能把原数值视为释放的显存。
- C32 BF16 delta 约 54 MiB，另计；R2 少一遍节约的是部分 KV/conv 等状态，不自动释放共享权重存储。

在此前 A1 200K 草稿场景下，台账曾测得 23,564 /24,048 MiB 级峰值（不同 drafter）；这些是历史容量告警，不能代替 C32 R2 的新测量。原用户政策不是强制预留 4GiB，而是可用容量在实际运行中不得触发 OOM、不得通过偷偷缩短上下文/禁用已验收草稿来制造速度优势。按实际模型、请求和 TMAX 做 admission：先测基线峰值与最差增量，再决定允许哪组旋转权重常驻。

工作区：例如 2048×3072 FP32 单平面 24 MiB，FP16 12 MiB、int8 6 MiB；行 scale 2048×4=8 KiB。2304 宽分别 18/9/4.5 MiB。融合目标是减少重复全局中间平面写读，而非宣称完全不需要 scratch；令 scratch 跟 TMAX 成正比、所有实验 scope 结束后释放，禁止按整个 200K 上下文给激活 workspace 分配。

### 4.5 有限选择策略

最佳顺序不是从最复杂的 MoE 开始：

1. B route 先对实际可走 int8 的目标位点，用明确的 per-pass/per-site 配置测试。记录真实命中矩阵族和每次调用行数；若没有整体收益潜力，停止进入昂贵的 C。
2. H128 reference 对拍必须能在无大权重的独立 microbench 完成，即使 B route 仍不够精确，也能确定是否值得保留 quality-only 数据。
3. C route 先试 o input/o 权重的有限副本（例如 1 层、再到预注册的核心 o 集合），因为 D5 将其识别为敏感点且只有有限体积；但敏感并不意味着占时间最多，是否选择最终由该矩阵族耗时与 Amdahl 上界决定。
4. **同时保留“忽略 o 的其他投影真 INT8、o 保持原精度”对照。** 如果 Q/K/V 或专家输入有显著速度潜力而 o 很敏感，这是更简单的质量策略；如果 Amdahl 不足或真实质量不通过，停止而不是强制部署。
5. 只有稠密 C route 在 4090 的容量、质量、延迟门都出现明确优势，且专家池实测仍是足够大的瓶颈，才另外拟定有限专家或共享权重处理合同；**不在本文默认任务中全量复制/重编码专家**。

## 5. 原引擎接入点、边界与接口建议

### 5.1 对应真实源码

| 既有模块 | 固定证据 | 改造原则 |
|---|---|---|
| 模型 visit 循环 | [inkling.rs L1667–1755](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1667-L1755) | 显式在调用 layer 时传递 pass_index 与 execution phase，不能仅以物理层号或 loop_i.is_some() 判断序号 |
| layer 接口 | [inkling.rs L2038–2067](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2038-L2067) | 当前 loop_i 是 controller 索引，不是循环遍号；新增策略不能误用它区分 P2/P3 |
| q/k/v 输入与共享矩阵 | [inkling.rs L2142–2258](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2142-L2258) | s.qa[0] 也喂 wgate/wrel；K/V 可能有独立 norm/控制器。要给目标站点单独 view/plane；其他共用者不受污染 |
| o 输入 | [inkling.rs L2368–2382](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2368-L2382) | 注意 gate+quantize 可能融合，读取真正 gating 后、O projection 前的输入；不改变注意力结果、KV 或卷积顺序 |
| MoE 路由及 expert dispatch | [inkling.rs L2420–2529](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2420-L2529) | router 使用原 s.mn；只对 routed expert gate/up 的输入建立候选，不改 router、专家选择、权重、合并顺序及 down 输入 |
| 归一化、32 值量化 | [inkling.cu L581–616](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/inkling.cu#L581-L616) | q8_store 同时保存 q8 和可选 f16，继续作为原基线；不能全局改成 H128 |
| 现行 GEMM dispatch | [inkling.rs L546–578](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L546-L578) | decode、小 batch verify 和大 prefill 分支不同。现有 Q8 MMA4/128 路与 INT8 MMA 选择须显式区分 |
| CUDA MoE tile 分支 | [inkling.rs L2495–2529](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2495-L2529) | big tile 要求 f16 对应 plane，且 ASTRAL_MMA_INT8 不存在；不能试图在并发请求间临时 set/unset 环境变量 |
| INT8 内核 | [gemv.cu L1907–1934](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/gemv.cu#L1907-L1934) | 使用现有 IMMA 为非旋转真实参考；旋转权重与 row-scale 入口另加，不改变原 Q8_0/NVFP4 ABI |
| C32/D5 语义 | [D5 hook 范围](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d5/d5_loopquant.py#L91-L102) | 映射必须先检查实际 5 个站点，不对其他矩阵默认启用 |

注意固定 pass/slot 映射：在 R3，核心层第一次访问仍位于物理 slot 6..17，随后核心层使用额外 slot 24..35、36..47；coda 物理 slot 18..23 在所有循环后计算。R2 额外 slot 仅 24..35。不得把物理 23 或 visit 36 直接写成 P3。草稿 taps 的 visit 语义也不可随手改为 slot；新 R2 drafter 的 tap 映射由原方向 2 验收。

### 5.2 配置和 ABI（建议名称，并非现有 feature）

新增实验开关集中解析一次并绑定模型或 session 的不可变配置，而非临时修改整个进程的环境变量：

```text
ASTRAL_INK_LOOPQUANT=off             # 默认
                     qdq_ref         # H128 / whole-row 质量参考
                     p1_safe_i8      # 仅选定后续遍真实未旋转 INT8
                     h128_i8         # 仅选定后续遍真实旋转权重 INT8

ASTRAL_INK_LOOPQUANT_SITES=q,k,v,o,expert_in   # 独立测试臂冻结更小列表
ASTRAL_INK_LOOPQUANT_H128_IMPL=warp1|warp2     # 仅 H128 kernel
ASTRAL_INK_LOOPQUANT_PREFILL_MIN_ROWS=16       # 候选阈值，不是生产值
```

设计要求：

- Phase 不是 ntok 的同义词：decode、draft verify、长 prefill、短尾 prefill 在语义上不同，哪怕 prefill 最后一个 chunk 恰好只有 1..8 token。对非 prefill 一律走原逻辑；目标 prefill 的 chunk 小于 min_rows 时，不能悄悄切换数值配方又报告块大小不变，应在实验中固定全请求策略并为尾块提供 reference 算法。允许显式的按 phase/shape fallback 作为**另一实验 arm**，必须测 batch/chunk invariance 和质量。
- 对启用 H 且无兼容 W_rot 的站点，启动时拒绝该 arm，禁止按原 W 解释 H 坐标的 int8；不在热路径吞掉错误并继续计为成功。
- 标签分离：`QAct` 原有 block32 scale 保持不变；试验增加独立类型 `RotatedRowAct`（int8 数据、row_scale、valid_rows、logical_width、layout_kind、weight_manifest_id），QDQ 反旋转使用单独 f32/f16 plane。禁止通过裸 pointer 将旧/新 plane 互相解释。
- `RotationManifest`（仅实验）：模型 revision/sha、tensor name、物理层、site、K/N、weights origin、H128 ID/order、量化算法与版本、weight scale 粒度、dtype、sidecar SHA256、payload/peak byte estimate。经校验才映射或上传，不改原 GGUF/safetensors。新模型标签/缓存 namespace 绑定原 checkpoint、C32 delta、pass 数、量化策略、sidecar 哈希以及 graph variant。
- 若用户仅需质量对照，可在 eager/trace 做；生产计时禁止 trace。Graph 捕获前预分配工作区，不进行 host round-trip、动态分配、stream synchronize。切换候选必须重建匹配的 graph/context，不能复用错误量化策略的 prefix KV/conv 状态。
- 输出持久缓存、草稿映射、服务 API/tool call 协议不变；对于新精度候选，每次进入会话必须从干净状态开始，不能跨臂共享历史状态。

### 5.3 建议文件与职责（实施时按当前项目布局确认）

| 位置 | 建议职责 |
|---|---|
| 新实验测试模块，如 `crates/kernels/src/inkling/loopquant_tests.rs` | 固定 CPU oracle、shape/scale/rounding/边界负控制；若当前模块实际为平面文件，请在既有测试组织旁创建 |
| `crates/kernels-src/cu/ink_loopquant.cu`（新） | 独立 H128 dev kernel、只读 benchmark 接口；现有 build.rs 自动发现 .cu 并生成对应 fatbin，保留 SM89 |
| `crates/kernels/src/ops.rs` 及现有 Inkling ops binding | 新类型、shape 验证和 launch wrapper；原 QAct 不动 |
| `crates/model/src/inkling.rs` | pass/site/phase 策略传递、实际命中计数、实验 scratch，受 feature flag 保护 |
| `crates/kernels-src/cu/gemv.cu` 或新专用 GEMM 文件 | 仅 VH04 通过后才增设 row-scale/rotated 权重入口 |
| `crates/quant` 的对应模块或独立资产工具 | 只在需要时构建旋转 checkpoint sidecar，原模型不改写 |
| 台账 `ledger/tools/ink_loopquant_vh/`（建议独立实验包） | 合同 JSON、fixture 生成、分析/判定脚本、原始结构化计时、容量表、报告与 SHA256 |

文件名属于实施建议，不宣称这些新文件已存在。先检查仓库 AGENTS、模块结构和前置台账；不能为追求“全 Rust”扩大 diff 或把新量化功能加到 Qwen4 路径中。

## 6. 分阶段执行计划与冻结实验合同

依赖关系：

```text
当前 v3.0.505 P0-1 C32 接入 ──→ C32 R2 未量化基线 ──────────┐
                                                         │
VH00 源码/合同/历史核对 → VH01 CPU oracle → VH02 真 i8 P1保护 → VH03 H128 QDQ 数值核
                                          （可并行 CPU VH03）        │
                                                 Amdahl / 数值 / 显存筛选
                                                            ↓
                               VH04 有限 W_rot + 真 INT8 GEMM  →  VH05 等质量系统验收
                                                            ↓
                                           独立核验 R2 DFlash2 组合；不自动部署
```

各阶段以 CPU 和短测优先；建议初步资源上限见第 8 章。若 C32 因现行任务质量门失败，R3 的微基准仍可作为架构研究，但不得假定 R2 可上线。若不显著或不符合合同，记录 NO_BENEFIT，不调整冻结门去追求一个 PASS。

### VH00 · 证据及 baseline 冻结（P0，无 GPU）

交付 `vh00_contract.json`，由执行者在实际测量前提交单独的实验分支；所有路径为建议，执行时按现有项目习惯。

- [ ] 查询两个仓库 HEAD，读 AGENTS、ledger/CHANGELOG、K22-N1 / N2c、A100 handoff 和 D5 metrics，记录 commit、型号、checkpoint SHA、tokenizer、草稿、TMAX、graph、量化/KV 选项。
- [ ] 读取原模型 manifest 的矩阵 dtype、形状和 shared 关系。明确 C32 原生 BF16 delta 对应参数映射；不读取私有生产对话。
- [ ] 对照 D5 PyTorch hook，枚举 12×R×5 个逻辑位点；确认实际 engine norm 及 gate 内容对应，禁止凭名称映射。
- [ ] 生成和核对所有候选的显存上界（每个权重副本、batch workspace、图、驱动、ctx、草稿）。确认单 slot 与真实目标 slot 容量，报价使用 MiB/GiB 而非 GB。
- [ ] 原有 K22、Qwen4 关闭决定与已验收环境纳入只读清单。若今日之后已有同类测试，合并已有结果，禁止重复跑整套。

**完成门**：模型及代码 identity、全部路径、数值与延迟门、最大时间、停止条件、数据集拆分、对照臂均冻结；源码证据缺少任何关键张量或不能确定模型身份 → BLOCKED，不把缺失伪装成 0。

### VH01 · CPU 型化数值 oracle 与 Shape Contract（P0，无 GPU）

建议在既有测试模块提供：

```text
had128_f32(block: &[f32; 128]) -> [f32; 128]
qdq_h128_row(input: &[f32], width: usize) -> Result<RowQdq>
rotated_linear_oracle(w_dense, x, rotation_manifest) -> Result<Output>
RowQdq = { signed_q, scale_f32, inverse_rotated_f32 }
```

- [ ] 写失败 fixture：宽 128/256/2304/3072，单元素 impulse、全零、常量、有负值、爆发型离群、exact-halfway rounding、不同 block maxima（检出误用 per128 scale）、非有限数和非法宽度、不同 row_stride。
- [ ] 建立直接 H 矩阵乘法 FP64/FP32 参考、独立自然顺序 FWHT；比较正逆、能量守恒、变换方向、行级 scale 与 q。
- [ ] 精确代数负对照：对非对称随机 W，比较 W⋅x 与 (W Hᵀ)⋅H x；错误地保持 W、只旋转 x 必须失败。另做同一解码 W 的 rotated-weight-only 和 combined weight+activation quantization。
- [ ] 建立模型维度 2304/3072 的随机与已批准公开合成激活 fixture；小尺寸矩阵模拟实际 block32 weight scale 变化，验证 integer partial-sum / scale 的乘序。
- [ ] 增加 per-pass/per-site/phase 策略单测：R3 所有 R1/P1、R2/P2、R3/P3；R2、prelude/coda；decode 1、verify 1–8、prefill 各种尾块。确认 wgate/wrel/sink/router 始终取原输入，错误路线负控制能检出。

**建议 oracle 门（待测前冻结，不能事后改宽）**：

1. H_fp32 与 H_fp64：归一化相对 L2 ≤ 2e-6；max absolute error / max(1,max|ref|) ≤ 4e-6；逆旋转同门。D5 PyTorch 矩阵与 FWHT 浮点顺序不同，另通过基线 fixture 校准 FP32 allowance，记录不是 bitwise。
2. 全零、单向量和能精确构造的 RNE tie fixture：q 和端到端预期严格核对。非精确的临界舍入允许只在已证明的半 LSB 邻域出现 1 个整数码差异（具体误差区间由 FP64 参考和 FP32 rounding bound 计算），其他位置必须完全一致；不能全行包容 ±1。
3. 干净 FP64 线性代数对拍在小随机矩阵上相对 L2 ≤1e-12；FP32 误差单独记，不把 quantized W_rot 重新编码造成的偏差计作纯算术误差。
4. bypass 继续采用原函数、产生原量化位模式；非法输入必须被拦截，不静默继续。
5. 数值 oracle 通过后再写 GPU 算子，不先改 exp/model 路由后补测试。

### VH02 · 无旋转的真实 selective INT8 pilot（P1，SM89 小窗口）

目的：让 P1 保持**现行高精度 prefill 路径**（混合权重与已验收 FP16 部分和），只在后来 core pass 的目标位点通过显式 policy 使用现有真 INT8 算子。不要把原来环境变量 ASTRAL_MMA_INT8=1 全局开关直接用于候选。

**第一轮最小臂**（同 checkpoint、同 R、同 prompt、同分词、同 KV、同草稿关闭、同 TMAX，两模型身份不混比较）：

| arm | prefill | 作用 |
|---|---|---|
| O | 当前默认 K22-N2c 等 | 真 baseline |
| N | 整段旧 INT8（短样本复现 K22-N1，只做负对照） | 确认真实 kernel 命中，避免假阳性；先使用已有回执，不重复跑完整长套 |
| P | 后续 core visit、只选 D5 相应矩阵的原坐标 INT8，P1 原路径 | 最便宜的真实新候选，不等同 D5 模拟 |
| PO | P 中 o_proj 保持原路径，其他候选站点不变 | 前向质量控制 |
| O-only | P 中仅 o 路径真实 INT8，其他保持 O | 敏感站点归因（先短测） |

- [ ] 在独立 branch 加 typed dispatch，默认 off；版本标记、路由命中计数可在 bench build 采集，正常路径不增日志或性能开销。
- [ ] 先测真实矩阵 T=16/32/64/128/256/512/2048，输出 shape、expert pair histogram（合成或允许的评测集）与 kernel 时间，识别 dense 128 tile 与 expert 64/128 tile。若现有选项自动走 f16 MMA4，必须显示为非 INT8 命中，不能错误报 GO。
- [ ] 先短样本 G2 子集（2K、8K）及 K22 num-3 B 组; off 和旧 baseline 必须通过控制，N 有预期劣化时证明 gate 有分辨率。若最新 O 已不是历史 5.083s，必须重新对照 O，不把跨版本相减叫收益。
- [ ] 短质量门有过的最小臂才进入 32,768 与 130,944 timing；记录每一类输入和矩阵族的 opt-in 时间占比。至少 5 对交替测；第 1 次热身另记，并单测真实冷首次。
- [ ] R3 单独验证。若已有 C32 R2 的同权重基线，则按同一流程独立 R2 重测；禁止将 R3→R2 减少的 visit 算作 int8 本身提速。

**门**：旧 K22 num-3 合同以 baseline 噪声与参考计算，mean/p90/max 比值均≤2（如实际当前合同更严格则从严）；2K 不慢于基线＋预注册计时散布；32K 节时≥8%，130,944 节时≥5%，则有独立性能 GO，继续 G2、num-4L 完成确认。若 P 的性能<门但质量略有缺口，只有在有**明确的实际热点足以让 H128 的后续真 GEMM 达标**时才允许 VH03/VH04 数值/有限算子 pilot，否则标 NO_BENEFIT。

### VH03 · H128 + whole-row QDQ 数值核（P1，先离线，再单卡微基准）

目的不是直接增加 token 吞吐，而是验证第 4 章算法的 GPU 正确性和成本，证明无需依赖 VectorWare 工具链。

- [ ] 新增独立 CUDA kernel、SM89 build；对 CPU oracle 所有 shape、stride、全零、P1、临界 scale 等测试逐项对照。获取 ptxas 寄存器、shared/stack/spill、cuobjdump SASS；记录真正的 warp shuffle、local memory、global vector load，不以静态资源数替代真实性能。
- [ ] 正向只测 H、H+max、H+Q8、逆 H、完整 QDQ；每个阶段分别 CUDA-event 计时，含显存写读。与同 dtype 的 CPU/torch 参考比较；对比 W1/W2/2P、未旋转 q8_store 以及纯空 launch 底噪。Graph 和 eager 两种模式都测，official 性能取相同正常 graph 模式。
- [ ] 测当前 TMAX 的 row count 和 1/2/8 短形状；优先 256/512/2048 的实际 prefill 形状。对于 2304/3072，统计每行成本、有效 BW 和 launch 次数；计算完整任务中新路径所有站点的累计 ms，不仅比较单核最快结果。
- [ ] 提供三臂 D5 复现：同模型 baseline、仅 P1 保护的同语义 QDQ、H128＋P1 保护的 QDQ。此处用 BF16 权重尽量复现 D5 原脚本；若本机实际可用权重为 A1 量化，则另称 A1 有效权重对照，不把它与 A100 原模型混为 same model。
- [ ] 使用隔离新 seed/held-out 数据；同一真实输入/前缀保持对应，完整词表 KL、flip、NLL、o 位点 relL2，记录对于 ref FP32→BF16/f16 的误差预算。已参与选臂的 D5 40 条序列只能做复现；不重复用它判部署成功。

**进入 VH04 的必要条件**：数值参考全部通过；新 kernel 无越界、无未定义 shift、无失活 warp barrier；输入旋转成本与目标算子族 Amdahl 上界合计后仍有希望达到 §7 的收益门。作为建议，筛选时 H 相关总开销不得吃掉真实预期节省的一半；若 B route 已过全部质量和性能门且 H 追加收益不够，不为“更加接近 D5”强做 C。

### VH04 · 有限 W_rot 真实 INT8 GEMM（P2，仅前置门成立）

先做一层、一个矩阵族，不新增全模型双驻留。

- [ ] CPU/离线生成 W_rot=decode(W)⋅Hᵀ 的小型 sidecar 样本。逐 tensor identity、格式、列映射、序列化完整性，经 SHA 和 shape 检查；原权重只读。权重来源、quantization error、额外 bytes 必须可单独归因。
- [ ] 固定三类控制：FP32 旋转等价（无量化）、仅 W_rot 重新量化（激活未整数化，在一致坐标做浮点参考）、W_rot+row-int8 真 GEMM。对 D5 的 H→QDQ→逆H 原 W 再作同输入比较。不能用别的量化类型的质量结果代替当前资产。
- [ ] 使用现有 IMMA 或最小专用新入口，对每 K block 比对 int32 accum、各 weight scale 的 epilogue、row scale、输出 dtype；如果 scale 改动需新 kernel，就只在新入口添加，不能改旧 q8 ABI。
- [ ] Benchmark：T=16/32/64/128/256/512/2048，N/K 取实际 2304/3072/1024 等。计时含生成/读取激活、warp H128、权重 staging（若每次需要）、矩阵乘法、反量化、结果融合和同步；一次性离线旋转时间和资产 size 另记，不能把运行时 staging 当一次性成本。
- [ ] 如果仅 o 权重副本容量、性能不合格，结束真旋转权重路线；不得未过 dense controls 就扩展全部专家。若 o 不占热点，选择预注册的另一稠密投影族，再做一次同规则 pilot 后停。
- [ ] 小矩阵微基准 GO 后，扩至有收益的有限核心层集合；freeze 权重资产哈希，并以同一模型、same precision policy 比较 VH02 B 臂和完整默认 O。通过 G2 和长上下文门后才能合并候选。

**进入 VH05 条件**：C route 真实测得额外驻留不侵犯该模型目标上下文、草稿容量，并且相对“最好的已经通过质量门的非 HINT8 baseline”，扣除 H/staging 后达到 §7 的 32K/130,944 门（或已经达到同等真实任务时延门，但两者须作为预注册不同任务类别，禁止事后挑有利指标）。

### VH05 · 全请求及 C32 R2 独立交叉验证（P2，只有 VH02/04 有 GO 才执行）

这里把候选作为独立可选分支，不改生产模型。量化预填会改变写入的 KV，因此不能只比较当前 prompt 最后 1 个 token，必须验证后续 decode 在自身新 KV 历史上的实际分布和任务结果。

- [ ] 两套模型 epoch：R3 原生基线 vs R3+候选；C32 R2 原生基线 vs C32 R2+候选；C32 R2 基线另与 R3 最强可用服务方式对照质量与任务完成成本。各自新建 session 并预清理缓存，禁止跨精度恢复。
- [ ] 对同一预填 prompt，在 2K、8K、32K、130,944、204,800 等长度测试真实 cold、连续多轮 warm-prefix suffix append、chunk=512/1024/2048、最后短块，确保目标容量仍可服务。
- [ ] 长上下文 128K/200K 检索、前文纠错、两跳引用/计数、近尾伪更新与跨文本工具状态，复用已有质量集但为正式确认另冻结不与选臂重叠的数据。校验每步 logits、top1、route set、KV/conv 的正确版本归属。
- [ ] DFlash2/DSpark 与 plain 的既有行为作为对照。候选先关草稿做 reference；再启用匹配 R3 或真实 36-visit R2 drafter 的版本，比较接受长度、round count、同分布/合同要求的同 seed 行为、最终任务质量、首 token、inter-token latency 和 wall/task。R2 tap [5,17,29,36] 的输入对齐、selector OOD 另按方向 2 原计划，不能因新量化而上线 64 模板训练权重。
- [ ] 真实 coding/agent 测试保持 Pi/Codex harness、模型身份、推理强度、题集、token budget 一致；统计正确率、成功任务数/小时、生成 token 数、任务中断率、P95 任务时长。依据质量门最终决定是否值得，而不是只展示无思考 256 token 合成 benchmark。
- [ ] 对每个候选做 explicit off rollback：新独立模型/会话恢复原策略，清理新 cache/graph/sidecar，旧 baseline 的现有回归证据可重现。保留失败回执和原件。

## 7. 可量化的收益、验收门与停线标准

### 7.1 Roofline 与 Amdahl 的现实上界

在正式挑选 VH04 目标前，先用同一二进制的 nsys 采集不同长度 prefill 的 **真实关键路径**（不是把多个 stream 的总时间直接相加），得到符合 P2/P3、site、shape、dtype 的矩阵乘法和输入处理时间占比 f。设 S 为真实目标子路径加速比，h 为额外 H128、scale、重排、驻留/加载/同步的基线时间比例：

```text
t_candidate / t_baseline = (1 - f) + f / S + h
net_saved = f * (1 - 1/S) - h
S_required = f / (f - target_saved - h)
feasible only if f > target_saved + h
```

H 倒旋只是质量模拟，不属于可省时间的 GEMM。C32 R2 只对一遍（P2）启用，理论核心 visit 覆盖率 1/2；R3 对两遍（P2/P3）启用，覆盖 2/3。就全部层访问数看，分别仅 12/36=33.3%、24/48=50%，而且上述 site 只是每 visit 的部分算子，不能把覆盖率当作 f。

示例（全部为计算，不是 RTX 4090 实测）：

| 真实耗时占比 f | 局部加速 S | 额外开销 h | 整段节时 | 判断（32K 门 ≥8%） |
|---:|---:|---:|---:|---|
| 10% | 1.25× | 1% | 1% | 停 |
| 20% | 1.5× | 1% | 5.67% | 未达门 |
| 30% | 1.5× | 2% | 8% | 刚达门，需真实计时确认 |
| 20% | 2.0× | 2% | 8% | 刚达门，局部 2× 的实现难度高 |
| 30% | 2.0× | 2% | 13% | 有意义，但 GPU/质量门仍是硬条件 |

最小测量矩阵：记录 RMS/gate、H/amax/q、GEMM、epilogue、MoE group、注意力、KV append、host 间隙各自时间；额外中间全局数据量、权重驻留、GPU 功耗、频率和换页/拷贝单列。对于 WHT 逆旋的 QDQ 路线，大部分模型执行完全相同，因此它本身即使很快也不意味着正向加速。真正 Tensor Core 部署候选必须突破已很快的 MMA 后端，而非只超过旧 mma2。

### 7.2 完整的验收矩阵

| 项目 | Hard gates / 判定 |
|---|---|
| Baseline 与回退 | off 对同构建、同资产原路径的标准 fixture 逐位相同；代码 lint、fmt、host 单测、selftest、T45 等既有适用回归全部通过；不减少现有覆盖 |
| 数值算术 | VH01 的 FP64/F32 reference、rounding、全行 scale、非有限输入、负控和 GPU 对拍通过；warp 变换正确，不跨 batch/物理 layer 污染 |
| 模拟 QDQ 质量 | 与 D5 同语义 arm 的配对 CI 收下可复现方向；独立 holdout 学习曲线与 BF16/有效权重参考分别记录。同时必须满足后续真实模型门，不以相对全遍 INT8 的 KL 改善充当上线标准 |
| 真 SM89 质量 | K22 当前适用的 G2，num-3 mean/p90/max 比值门 ≤2（若当前正式合同有更严门，从严），num-4L 及长上下文 T44 检查全部通过；记录全部最大值异常而非仅均值，未命中目标 kernel 不算 PASS |
| 128K/200K | 对标准模型及 KV 配方复做 needle/检索/双跳/纠错、持续自由生成、重复检测与 token budget/截断回执；不降低上下文，不偷换 KV 或模型 |
| 实际质量 | 提议冻结独立真实任务集；任务成功率相对同模型无新量化的最强基线非劣效下界 ≥−1.5pp（配对 95% CI）。先小样本只作筛选；样本不足则 HOLD，不宣称等价 |
| 性能 | 2048 不慢于基线＋预声明计时散布；32,768 真实 prefill 节时 ≥8%，130,944 ≥5%；204,800 不得退化且优先沿用原验收门；五对交替测、成对延迟比的 95% CI 上界 <1 |
| 冷启动与复用 | 冷首次请求 P95 不慢于 1.03× 参考；warm append/restart 的 TTFT 及 cache miss 不恶化；不能为达到目标预热候选但冷跑 baseline |
| Decode 与草稿 | decode/verify 代码路由维持旧策略；从同一目标量化 arm 的自有历史状态比较 plain 与 spec；按既有采样合同判断等价（贪心/token-exact；概率验收路径遵循原 distributional 契约，跨精度/不同 sampler 不虚称同 seed 一致）。接受长度相对对应 baseline ≥0.97（建议门）；P95 ITL ≤1.03× |
| 真实任务成本 | 与同 R、同模型最强合格 baseline 配对比较，每成功任务墙钟至少减少 10% 或成功任务/小时明显改善（配对 CI 支持）；必须与 C32 自身减深收益拆开。预填单项 GO 但任务无益时只保留实验，不建议上线 |
| 显存 | 真实峰值包含权重、C32 delta、W_rot、scratch、graph、KV、草稿及驱动；目标主/子 session 与上下文不缩减，无 GPU OOM 和白名单外 host fallback；同时记录设备可用余量。没有强制固定 4GiB 预留政策 |
| 许可/回滚 | 不引入无法审查分发条款的 VectorWare 私有组件；不覆盖权重/生产；feature flag 回退、干净 session/cache、原 baseline 回归全部可核查 |

对非劣效的样本功效：采用配对任务级 bootstrap（建议 10,000 次），不能把数千个相邻 token 当独立样本。开发集建议 96 条任务、数值复现沿已有 D5 40 条；正式任务需要足够样本（例如先设计 ≥384 独立 confirm；CI 尚未收敛则增至预批准的上限，若仍无法证明非劣效保持 HOLD）。不要把调参用过的 D5、LPW07 sealed set 或先前多次观察的相同集合重新包装成新盲评。真实任务与公开短 benchmark、长上下文分别报告，禁止混成一个平均数掩盖单组退化。

### 7.3 避免一个容易误导的统计结论

当前最好的 H128+P1 保护臂虽然比坏 INT8 基线好很多，Mini R3 D5 的 KL mean .00981、p99 .17298、max 1.3120 不表示已经满足旧 K22 质量阈值。D5 与 K22 的模型身份、数值参考、上下文长度、输入、聚合口径都不同。**重新运行 K22 的原门，不能拿 73.8%/90.6% 的下降率直接宣称 PASS**。同理 A100 上 C32 NLL 的结果不能直接作为 SM89 量化 W_rot 的质量证明。

### 7.4 判定规则（预先冻结）

- **PASS**：对应阶段的输入有效、对照成立、完整质量与性能门均通过；置信区间、原始回执和哈希齐全。
- **NO_BENEFIT**：数值正确但包含全部开销后未达到预声明收益、或 Amdahl 上界不足。保留结果，禁止重新命名阈值反复尝试。
- **FAIL**：明确违反数值、功能、质量、容量或回滚门；先回到最后验证通过的 arm，不得部署。
- **INVALID**：基线不复现、实际未命中目标 kernel、配置不匹配、缺测、数据泄漏、计时方法错误、GPU 同机干扰、出现 NaN/Inf。只在查明并修正后复跑原合同。
- **HOLD**：统计功效、GPU 时间、模型资产、用户授权不足，或者模型前置任务未通过。缺失结果不是 NO_BENEFIT，也不是 PASS。

## 8. 资源预算、计时方法与落地 SOP

### 8.1 建议资源上限（非授权）

| 阶段 | CPU | GPU（建议上限，须另行批准窗口） | 结束条件 |
|---|---|---:|---|
| VH00 | 约 1–2 h | 0 | 冻结 manifest/合同 |
| VH01 | 约 2–4 h | 0 | CPU 属性及边界全部过 |
| VH02 pilot | 编译与短测脚本 | ≤0.75 GPU·h | 实际真 i8 命中、短质量、Amdahl；不足即停 |
| VH03 微基准 | 单 kernel/两路对拍 | ≤0.75 GPU·h | 数值参考、性能成本轮廓 |
| VH04 单族 sidecar | CPU 旋转/重编码与静态审计 | ≤1.0 GPU·h pilot | 仅一族，最多第二个预注册矩阵族；不过即停 |
| VH05 全验收 | 分析、出回执 | 需按现有 G2/num-4L/长上下文完整耗时另排期 | 质量门、性能门与回滚 |

前四个基础阶段可在当前开发计划之外独立进行；GPU pilot 最大建议合计 2.5 h，不含已有 C32 和后续完整质量验收。历史 num-4L 的长文档耗时显著，不能假设 VH05 数十分钟完成。**用户没有要求立即启动 Colab 或 4090 实验，本文不创建重试任务，也不占 GPU/额度。**

### 8.2 正确计时

实施者在同一 4090、同一模型/资产、同一驱动指纹、同一设备时钟/功耗设置及相同 prefill TMAX 下运行。同一上下文实际 token 长度、数据集顺序、temperature/seed、采样、草稿、缓存初态都要确认。记录真实 prompt tokens、实际提交数与截断，不能拿容量配置当实际输入长度。

- Kernel microbench 用 CUDA events，经 warmup、多轮重复、中位/P95、时间散布，按形状的配对结果；确保输入、输出缓冲和复用策略相同。
- 系统主结论用无 profiler、正常执行路径的 wall clock。nsys/CUPTI 只辅助辨析调用次数、GPU 关键路径、DRAM load/SMEM/IMMA 比例。ncu 权限不可用时先用 cuobjdump/ptxas 静态分析和 events；不得根据 LDL/STL 指令数量直接推断动态 spill 或热点，不更改驱动权限。
- A/B 成对随机或交替，同一工作量，明确 cold 和 warm。不得把编译、装载、缓存预热或 offline weight re-pack 的不对称影响当模型加速；运行时不可省的拷贝计入墙钟。
- 如额外 sidecar 会让基线因不同显存压力改变 kernel/ctx/分页策略，先用等容量对照诊断，再以正常不填充显存的 baseline 报最终部署收益。
- 记录任务成功率，同时记录失败、截断、重试、无效生成和工具调用异常；报告成功任务分母、失败时间以及 aggregate 和 per-session，不能只取成功样本。

### 8.3 实施工作树与 runbook

以下为实施示例，不是已执行的命令；真实执行必须先遵守仓库 AGENTS.md：

```bash
# 只在经批准的开发 checkout 上；不要切换正在运行的生产目录。
git status --short
git rev-parse HEAD
git worktree add ../inkling-vh-explore -b lab/inkling-vh-h128 <VERIFIED_ENGINE_SHA>

# 先 CPU，使用项目锁定工具链和依赖；禁止自行升级系统 CUDA/driver。
# 具体测试选择以实际新增 test 名称为准：
cargo fmt --check
cargo test -p <actual-kernels-crate> loopquant
cargo test -p <actual-model-crate> loopquant
# 生产驱动指纹和 lab_window 按台账既有 runbooks 执行。
ASTRAL_CUDA_ARCHS=89 cargo build --release
# 自检、T45、G2、num-4L 等须使用 ledger 中实际版本与合同脚本。
```

禁止将尖括号占位符原样运行。实际脚本编写人员先检查 Cargo.toml、二进制和脚本名；命令依据当前真实 checkout 生成。构建不在生产 GPU timing 窗口内抢资源，不改驱动/电源设置，不执行删除/覆盖原权重操作。

建议接手者按以下粒度提交评审（每一项有失败用例、实现、通过回执、代码审阅、单独 commit）：

1. VH00 仅合同与 manifest schema。
2. VH01 reference+tests（包括错误坐标负对照、P1 路由、whole-row scale）。
3. VH02 policy+dispatch（无 H），feature 默认 off。
4. VH03 CUDA H128 numeric kernel、binding 及 microbench。
5. VH04 独立 sidecar manifest+最小矩阵 GEMM 实验（条件任务）。
6. VH05 task / long-context / memory 验收脚本和回执，最后才考虑用户授权的单独 PR。不得将本文自动认为合并授权。

### 8.4 结果文件约定

每一运行统一保留如下可复核结构（仅示例路径）：

```text
ledger/tools/ink_loopquant_vh/
  README.md
  contracts/vh0X.json
  scripts/measure_*.py
  scripts/judge_*.py
  results/<run-id>/
    identity.json       # commit、binary SHA、model/sidecar SHA、gpu/driver、flags、prompt manifest
    status.json         # exact PASS/FAIL/HOLD/INVALID/NO_BENEFIT 和原因
    dispatch.json       # slot/pass/site/矩阵类型、kernel 命中次数、rows；不含用户明文
    timings.jsonl       # 成对 wall/TTFT/ITL、prefill、GEMM、H128、copy、warmup
    memory.json         # 实际峰值、sidecar/graph/KV/scratch 及上下文容量
    quality.json        # 参考、有效词表、KL、NLL、flip、task pass、acceptance、CI
    baseline.sha256
    manifest.sha256
    report.md
```

判定器必须 fail-closed：缺少配对臂、重复或缺失提示 ID、返回非零、错误有效词表宽度、NaN/Inf、JSON 不完整、计时不一致、目标 kernel 命中为零、回退失败都不得产生 PASS。已有 ledger/check_package 流程优先复用；本方案不直接更改已验收台账。

## 9. 回滚、工程风险、质量保护

| 失败模式 | 侦测手段 | 处理 |
|---|---|---|
| P1 被误启用、prelude/coda 或 verify 被改 | 每 visit 的 policy map 与 kernel 命中；R1/bypass fixtures | 停止候选。改成显式 phase/pass/site 后复跑原合同 |
| W_rot 坐标错误或 scale 粒度被混 | FP64 代数负控、行 maxima fixture、mixed-scale partial sum | 禁止继续 full model；修正 manifest 和 ABI |
| q/k/v 的共享 s.qa 引起 wgate/wrel 等改变 | 独立 plane 对拍、各投影输入 hash、router 原 s.mn 不变 | 收缩新输入到目标投影；保留 baseline plane |
| H128 的 FP32 舍入、scale 临界值引发 KL 尾增长 | 通道/位置/visit KL p99/max、RNE tie cases、长上下文独立数据 | 统一算术顺序、保留 FP32，若仍超门选择更少站点或 NO_GO |
| H128 令 workspace 持续增长或 CUDA Graph 异常 | 1..8 rows/last chunk、Graph replay、自测连续多 session、显存峰值 | 按 TMAX 预分配，bypass 清理；若仍不能容纳原 ctx/草稿即失败 |
| 首遍虽保护但后续多 token 质量崩塌 | 两套独立模型基线、自身 KV 的自由生成、repeat gencheck、task pass、DFlash2 acceptance | 回退到未量化 R2 或原生 R3，不牺牲 reasoning quality |
| 真 INT8 候选速度慢于 N2c | 同 shape A/B 计时、全部额外成本、Amdahl 估算 | 记录 NO_BENEFIT。不强行扩展 MoE |
| 权重侧车重复占显存 | 按 manifest 实际 bytes＋allocator 峰值测量，测试 admission 失败 | 移除实验资产／禁用候选，保持原权重与上下文 |
| 跨策略历史缓存导致结果不一致 | policy/model identity mismatch 负控 | 新 session、清理或隔离 prefix/graph/conv/draft cache，禁止复用 |
| 服务/部署误触生产 Qwen4 | 独立 build/worktree、实验端口、feature flag off；driver_guard、配置哈希 | 停止实验，恢复已验证服务。没有明确批准，不动生产 |

### 9.1 安全回滚的最低合同

1. 实验独立构建、原文件不动、默认关闭、无新的 provider/系统级依赖。
2. 在新的进程或 session 中禁用 ASTRAL_INK_LOOPQUANT；清理候选创建的 namespace 与 graph，不把新 KV 拼到原缓存。
3. 使用同一基线模型和配置核对已有核心门及代表性长请求、spec 验证能力。
4. 失败记录、资产和 manifest 保留供后续审查，不自动重试直到 PASS。凝结发现到台账，但台账更新、提交及上线均属于之后明确授权的工作。

## 10. 最终可执行决策

**优先级：**

- **P0**：按照既有 v3.0.505 handoff，先完成 C32 R2 控制器 delta 的真实多 token 任务基线；VH00/VH01 可同时离线准备。
- **P1**：在不影响生产的独立窗口做 VH02 selective per-pass true INT8 pilot。先确认 P1 保护是否减轻 K22 的真实失配，再完成 VH03 warp H128 数值和成本证据。
- **P2**：只在实际测量证明容量、质量与 Amdahl 空间足够时，采用小范围旋转权重真 INT8 pilot；通过全部门后再评估 C32 R2 的联合收益和 DFlash2 的组合影响。

最有意思的潜在结果并不是 Rust 胜过 CUDA，而是：**在 R2 保留首遍的质量、缩短执行深度的前提下，让第二遍的一部分投影使用真正更快的 INT8 后端**。如果可以走到这一步，循环深度、每遍质量保护、草稿验证和低精度执行将形成一套可独立验证的优化组合。若不能达到质量和净性能门，应该果断停线，保留当前优良的 N2c CUDA 路径和新的 C32 研究结果。

**当前判断：** VectorWare 文章足以支持 H128 warp 实现与数值验证方法的探索，但没有提供可以直接移植的 LLM 性能结论。本文给出的唯一新生产候选是经独立门控的 Inkling H128/真实 INT8，而不是更换现有 Qwen4 CUDA backend。没有任何已完成实际 GPU 改造或已取得性能提升的声明。

---

### 附录 A：主要一手资料

1. [VectorWare 性能文章与 Pedantic 脚注](https://www.vectorware.com/blog/beating-cuda-with-ordinary-rust/)；[SIMD 映射](https://www.vectorware.com/blog/simd-on-gpu/)；[线程映射](https://www.vectorware.com/blog/threads-on-gpu/)。
2. [官方 CUDASW++ 4.0 论文](https://doi.org/10.1186/s12859-024-05965-6)；[基准 CUDA 实现](https://github.com/asbschmidt/CUDASW4/tree/8a3bec1bfa121182e469a67d1b53c4f6ac2f338a)。
3. [NVIDIA GPU compute capability](https://developer.nvidia.com/cuda/gpus)。
4. [引擎固定 main ef90d896](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)，[台账固定 4090-report cad6f5be](https://github.com/lkyprogramer/CodexGame/tree/cad6f5be75ca1976d15731c4b587316bb3f96709)。
5. [v3.0.505 A100 master summary](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/00_MASTER_COLAB_A100_EXPLORATION_SUMMARY.md)；[D5 完整报告](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md)；[D5 结构化回执](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d5/d5_fast_results.json)；[D5 QDQ 程序](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d5/d5_loopquant.py)。
6. [项目 HANDOFF](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md)：各方向的原先计划及资产；[DFlash2 R2 报告](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md)。
7. [K22 实验与全部历史任务台账](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md)；[K22 具体实现路线](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/04_astral_fork.md#L80)；[已有 runbook](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/08_runbooks.md)。

### 附录 B：交付给下一位 Agent 的最小任务描述

只读取本文、当前 HEAD 与 ledger v3.0.505 之后的更新，优先确认 C32 前置任务状态。以 VH00/VH01 为最小独立开发，再通过明确批准的 GPU 窗口完成 VH02；读取每个既有实验合同并优先复用。不要改变 Qwen4、生产配置、模型权重或老台账；不要启动未授权 Colab；不要重跑历史失败的全局 INT8、纯静态 per-pass 校准、W58 与 persistent kernel。每个实验必须能单独解释数值、性能、显存和 rollback，只有 gate 通过才解锁下一步，不因为研究报告中的漂亮百分比就改变模型质量标准。

