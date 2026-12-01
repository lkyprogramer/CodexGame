# RTX 4090 单卡极致推理架构评估与多分支探索优化方案

> 2026-11-30 后续排期、29 实机核对及任务质量采用条件统一见[单卡研究总方案](inkling-4090-lab-v3.0/STRATEGY.md)。本文保留专题分析与原始假设。

> **适用基线**：[lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine) 与 [lkyprogramer/CodexGame (`4090-report` 分支, v3.0.38)](https://github.com/lkyprogramer/CodexGame/tree/4090-report)
> **目标硬件**：单卡 NVIDIA RTX 4090（Ada Lovelace `sm_89`，24,564 MiB GDDR6X，1,008 GB/s 峰值带宽 / ~950 GB/s 实测 SOL，72 MB L2，128 SMs；当前宿主平台 Xeon Silver 4216 + 62.46 GiB RAM + PCIe Gen3 x16 约 8.1 GB/s）
> **目标模型**：`Inkling-2-Mini`（26.4B 循环 MoE，24 物理层 / 48 执行槽位，核心 12 层循环 3 遍，128 专家 Top-8，8 全局槽位 + 40 SWA 槽位）
> **29 的执行边界（2026-12-01）**　日常研究使用用户态引擎与 CUDA 工具。驱动、模块参数、时钟和全机权限维持现状。本文涉及底层权限的设想归隔离环境研究，29 的窗口与权限以 [Lab 现场规范](inkling-4090-lab-v3.0/docs/02_site_and_safety.md#ncu-on-demand) 和 [07 台账](inkling-4090-lab-v3.0/docs/07_tasks.md) 为准。
> **v3.0.56 核实（2026-12-01）**　本文的旧数字已被 T53 更新：200K DFlash2 192.5 → 181.4 tok/s、799 → 992 kernel / 步、空隙 11% → 步间主机侧 157 µs、DSpark 114K → KV8 下 130,944 可跑；C1 草稿温度已判不成立（草稿为 argmax，Td = 0）；F2 属 BLOCKED。更正表见 [Lab 核实记录](inkling-4090-lab-v3.0/research/20261201/platform_eval.md) §6。
> **制定日期**：2026-11-30

---

## 一、第一性原理物理天花板建模与现状诊断

### 1.1 全局性能第一性原理方程

对于单卡 RTX 4090 运行循环 MoE 模型的自回归推理，端到端有效生成吞吐（tok/s）由以下四个物理项共同决定：

$$\text{TPS}_{\text{eff}} = \frac{\bar{\alpha}_{\text{spec}} \cdot \eta_{\text{loop}}}{T_{\text{mem}}(B_{\text{eff}}, BW_{\text{eff}}) + T_{\text{compute}}(F_{\text{eff}}, C_{\text{sm89}}) + T_{\text{sync/gap}}(N_{\text{kernel}}) + T_{\text{KV}}(L, b_{\text{kv}})}$$

其中：
- **分子（算法-系统乘数）**：$\bar{\alpha}_{\text{spec}}$ 为单次目标模型前向验证平均产出的有效 token 数（当前 DSpark ~1.39×，DFlash2 混合 ~1.71×）；$\eta_{\text{loop}} = R_{\text{full}} / R_{\text{eff}}$ 为循环深度压缩收益（当前固定 3-Loop，$\eta_{\text{loop}} = 1.0$）。
- **分母第一项（显存带宽墙 $T_{\text{mem}}$）**：单步活跃搬运字节数 $B_{\text{eff}}$ 与有效带宽 $BW_{\text{eff}}$ 之比。RTX 4090 理论峰值 1,008 GB/s，实测 SOL（Speed-of-Light）约 **946–950 GB/s**（已在 `inkling-4090-engine` 的 `dp4a` LM Head 上实测验证）。
- **分母第二项（微架构算力墙 $T_{\text{compute}}$）**：Prefill 与多行 Verify Attention 受限于 `sm_89` 算力（消费级 RTX 4090 的 FP32 累加 Tensor Core 被人为砍半至数据中心 L40S 的 50%，且无 Hopper `wgmma`/TMA/PDL 与 Blackwell 原生 `NVFP4`）。
- **分母第三项（核间启动与同步空隙 $T_{\text{sync/gap}}$）**：48 个执行槽位展开为约 **799 个 CUDA kernel/步**，即便启用 CUDA Graph 仍受无 PDL 与尾部波次（wave quantization）影响。
- **分母第四项（长上下文 KV 墙 $T_{\text{KV}}$）**：随序列长度 $L$ 线性增长的 8 个全局槽位 KV 访存与 24 GB 显存容量边界。

### 1.2 当前 `v3.0.38` 基线拆解：我们在物理极限的什么位置？

基于 [inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine) 与 [CodexGame `4090-report`](https://github.com/lkyprogramer/CodexGame/tree/4090-report) 截至 `v3.0.38` 的实测数据，当前主线已将单流纯 Decode 推进至 **150.5 tok/s**（较 `llama.cpp` b12751 的 74.7 tok/s 提升 **2.01×**），DSpark 达 **209.1 tok/s**，T21 混合负载（DFlash2 + DSpark 自适应）达 **257.6 tok/s**，200K FP8 KV 下 DFlash2 达 **192.5 tok/s**。

结合 `nsys 2023.3` 算子剖面（1K 纯 Decode 总跨度 8.08 ms，GPU 忙碌 7.17 ms = 88.7%，799 个 kernel/步）与 2K–200K 实测，**当前剩余的物理级瓶颈清晰暴露在五个维度**：

| 瓶颈维度 | 当前实测表现（`v3.0.38`） | 物理天花板 / 理论极限 | 剩余可榨取空间与根因 |
| :--- | :--- | :--- | :--- |
| **1. Attention 投影带宽泄漏** | `Q8_0 T=1 multi_mma` 占 25.8% 忙碌时间，仅 **~540 GB/s**；小形状 `dp4a` 占 11.2%；Attn Out 占 6.9%（~730 GB/s） | **950 GB/s**（LM Head 已实测触达） | 带宽利用率仅 **56.8%**，存在 ~40% 纯微架构带宽泄漏 |
| **2. 碎片化 Kernel 启动空隙** | 799 个 kernel/步，CUDA Graph 下空隙仍占 **~11%（~0.91 ms）**；ShortConv/Router/Mix 等小核占 **~12%** | 持久/分块融合核可压至 **<3% 空隙** | `sm_89` 缺乏 Hopper PDL，799 次同步与中间激活 HBM 往返开销大 |
| **3. 长上下文 Verify 计算墙** | 64K FP8 8-row Verify：`897 µs` 中 **627 µs（70%）为计算**，仅 239 µs（27%）为访存；200K 8 行占轮次主耗时 | Tensor Core FP8/INT8 QK MMA + FP16 累加 | 标量/SIMT 路径已达算力上限（K18 step 4 已证伪 `cp.async` 访存优化） |
| **4. Prefill `mma3` 算力墙** | 2K Prefill 中 NVFP4 `mma3`（45.5%）+ Q8_0 `mma3`（17.3%）合计占 **62.8%** | `sm_89` 原生 INT8 / FP8 Tensor Core（330–660 TOPS） | 未启用原生 INT8/FP8 整数长归约核，且 MoE Prefill 归约仍可进一步去锁 |
| **5. 硬件可观测性盲区与字节上限** | 72 MiB 是 L2 容量。旧版对 `UD-Q4_K_XL` 的约 3.0 GB/token 与约 336 tok/s 上限为推算，DSpark 的 114K 限制属当时配置。L2 sector 命中与 DRAM 实读缺测。 | 用 T53 时间线、编译资源和热点 kbench 筛选。需要区分缓存复用与访存等待时，按 F1 申请针对该热点的诊断。旧稿的 3-bit/混合量化目标约 2.1 GB/token、约 450 tok/s，同样待测。 | 独立记录实际采集范围、是否改变实现选择和无 profiler 的整请求结果。 |

> **关键认知跃迁**：纯靠常规单算子小修小补（如 K14/K15/K3 均因收益 <3% 被否决）已逼近当前 `UD-Q4_K_XL + 3-Loop + 799-kernel` 范式的边际拐点。要将 4090 性能推向极致（例如 **1K 混合推测向 400–550+ tok/s 突破、纯 Decode 向 210–260+ tok/s 突破、Prefill 翻倍至 2–3×、长上下文稳守 200K–512K**），可从微架构、量化、推测、循环和分层 KV 中按真实任务证据选一个候选，硬件计数器按 F1 的条件启用。

---

## 二、外部论文与开源项目全景核实与映射审计

在制定探索分支前，已对附件 `external-research-index.md` 中的全部重点论文、模型与开源项目进行了实时原文核验，剔除失效链接与单卡 4090 不适用项，保留真正具备理论可行性的技术弹药：

### 2.1 高价值直接可用技术清单（已核实）

| 资料名称与规范链接 | 核实核心机制 | 训练需求 | 对 `inkling-4090-engine` 的核心价值 | 归属探索分支 |
| :--- | :--- | :--- | :--- | :--- |
| [gn-kernels](https://github.com/gau-nernst/gn-kernels) | 原生 **SM89 `cp.async + mma.sync`**（BF16/INT8/FP8）与 **FP16 累加**（绕过 4090 FP32 累加半速限制） | 无 | 直接解决 Attention 540 GB/s 泄漏与 Verify Tensor-Core 化 | Branch A |
| [Understanding GPU Megakernels (arXiv:2611.00495)](https://arxiv.org/abs/2611.00495) | 揭示持久 Megakernel 在缺少 PDL 时的优劣边界：重型解释器反增同步开销，小规模/细碎算子融合才获正收益 | 无 | 指导 4090 做“分块轻量融合”而非全模型重型虚拟机 | Branch A |
| [megakernel-zoo](https://github.com/dangxingyu/megakernel-zoo) | Track A 持久核 + **Track B 加载期无损预计算（Router×Norm 预乘/离群拆分）** + **Track C 核内融合 MTP** + `mkprof` | 无 | 压缩 799 个 kernel 启动空隙，核内融合 DSpark/MTP 消除切换 | Branch A |
| [Shifter Quantization (arXiv:2611.33080)](https://arxiv.org/abs/2611.33080) | Hadamard 旋转 + 寄存器位运算重构原生 **INT8（SQ4）** 跨越完整 $K$ 维 MMA；**4090 实测 6K–23K tok/s 反超 5090** | 离线量化 | 彻底攻克 2K–32K Prefill 中占比 62.8% 的 `mma3` 瓶颈 | Branch B |
| [Strata](https://github.com/Niko1221/Strata) ([Releases](https://github.com/Niko1221/Strata/releases)) | **4090 实测无原子 MoE 归约（Prefill 2.74×）**、16 KiB 对齐打包、24 GB **保权重溢 KV 到 RAM**（32K 解码 92 tok/s） | 无 | P0 级工程范本，直接提升 Prefill 与长上下文 24 GB 生存率 | Branch B / E |
| [TensorFold](https://github.com/ashhart/TensorFold) ([PR#4953 / Releases](https://github.com/ashhart/TensorFold/releases)) | **TFQ3 2D-FWHT 零拷贝 3–4 bit 量化**（PPL 胜 8-bit）、per-warp `cp.async` 环、**4-bit 独立草稿头**、Grouped Radix Top-p | 离线量化 | 压低活跃权重字节与 T50 采样损耗（`-5.6% → <1%`） | Branch B / C |
| [llama.cpp v1.1.0](https://github.com/ggml-org/llama.cpp/releases) | `--target-size` / `--target-bpw` 自动逐张量混合量化（82% 用例 KL 更低）+ LRFU/ClassLRU 专家缓存 | 离线量化 | 精准卡死 24 GB 显存预算（17–19 GB 权重最优配比） | Branch B |
| [Draft Calibration (arXiv:2611.33111)](https://arxiv.org/abs/2611.33111) | 仅降低草稿模型标量温度 $T_d$（保持目标 $T_t$ 不变），纠正草稿置信度不足，**严格无损提速 +5%–22%** | **无** | 零显存、零训练即插即用，立刻提升 DFlash2 / DSpark 接受率 | Branch C |
| [TandemEngine](https://github.com/TandemLLM/TandemEngine) | **StairCut 实测 verify-cost 阶梯动态树裁剪**、Lookup 语料草稿、`capture_lock.GUARD` 与 NVMe 冷对话换出 | 离线标定 | 替代静态 `--draft-alt 4096`，防长上下文草稿带宽倒挂 | Branch C / E |
| [2DSD](https://github.com/SqueezeAILab/2DSD) | **二维循环推测解码（Token 维 × Loop 维）** + **Last-Loop KV 共享**（已在 Ada `sm_89` L40S 验证，最高 5.5–7.6×） | 轻量自蒸馏 | 专为循环模型而生，同步成倍放大吞吐并削减 3× Core KV | Branch C |
| [mlx-serve PR#1348](https://github.com/ddalcu/mlx-serve) ([arXiv:2610.02185](https://arxiv.org/abs/2610.02185)) | **`LoopCD-Hidden` 零开销循环对比解码**（隐藏态线性外推，0 FLOPs / 0 KV），允许循环减半维持精度（省 22.5–48.2% 算力） | **无** | 极高性价比：探索 `2-Loop + LoopCD` 替代 `3-Loop` | Branch D |
| [Preference Write-Back (arXiv:2611.33468)](https://arxiv.org/abs/2611.33468) | 用深循环无标注输出通过 **1-pass 反传**写回浅层共享权重（无 BPTT 显存爆炸，单卡 4090 可训） | 单卡微调 | 与已有 `M1 + T52` 完美契合，为降循环深度提供画质保底 | Branch D |
| [LoomKV (arXiv:2611.32954)](https://arxiv.org/abs/2611.32954) | per-head 3-bit 高字节**完全无损压缩**（BF16 压至 71%，FP8 压至 85–87%）+ 原地解压融合核 + 分层换出 | 轻量校准 | 无损扩展 8 个全局槽位与 DSpark 114K 上限 | Branch E |
| [CompilerKV (arXiv:2602.08686)](https://arxiv.org/abs/2602.08686) | 离线 CQL 编译 **<100 KB 查表**常驻 L2，单轮长文 Prefill KV 压至 1.56%–6.25%（128K RULER 保持高分，解码提速 2.45×+） | 离线编译 / 可迁移 | 单轮超长文档（128K–1M）的极速显存/带宽破壁模式 | Branch E |
| [Letting Models Manage Context (arXiv:2611.34147)](https://arxiv.org/abs/2611.34147) | 模型自主折叠事件 + **Suffix KV Reuse**（未改后缀近似复用，减少 4–15% Prefill，8K–32K 紧预算收益最大） | 模型能力 / 引擎支持 | 适配 24 GB 多轮 Agent 长周期任务 | Branch E |
| [QuixiAI/nvdriver](https://github.com/QuixiAI/nvdriver) | 净室 Rust 驱动：`unpriv_profiling=1`、**`unlock_ada_tensor=1`**（Pre-GSP 解锁 Ada FP32 累加）、ReBAR1 / BAR1 P2P | 无（内核模块） | 隔离环境的驱动研究参考。29 的计数器权限依据原厂 R610 和 Lab F1 条件 | Branch F |
| [CUDA Locality (arXiv:2611.07535v1)](https://arxiv.org/html/2611.07535v1) | 开源驱动 `_kbusUpdateStaticBar1VAMapping_TU102` 连续页合并修复（`cuMemCreate` 提速 **7.02×**）+ 预热内存池 | 无（驱动补丁） | 消除 `crates/mem` 动态 VMM 分配引发的驱动屏障与 TLB 抖动 | Branch F |

### 2.2 明确排除 / 降级项（避坑清单，避免浪费研发周期）

以下索引资料经原文核实**不适合单卡 RTX 4090（`sm_89`）直接落地**，或原始链接已失效，建议明确排除在主探索分支之外：

- **硬件代差不兼容**：[`CIRU-Blackwell-sm120`](https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120) 强依赖 Blackwell `sm_120` 原生硬件 NVFP4 Tensor Core（但可借鉴其“末段 L20–23 重定量化 + 注意力逐行 FP8 + DFlash2 元数据入 Graph”的思想）；[CUDA Locality (arXiv:2611.07535v1)](https://arxiv.org/html/2611.07535v1) 的双 Die 亲和放置不适用于单 Die 的 AD102；[HiPerfCC-KVCache (arXiv:2611.28702)](https://arxiv.org/abs/2611.28702) 专攻 Hopper/Blackwell GPU TEE 加密锁竞争（仅借用其 6 MiB 有界 DMA 分片与 Restore 优先调度思想）。
- **多卡分布式/训练专属**：[BRAID-MoE (arXiv:2611.32572)](https://arxiv.org/abs/2611.32572)（索引误标为专家复用，实为多卡 EP 通信早路由）、[Loop-PP (arXiv:2611.30581)](https://arxiv.org/abs/2611.30581)（多卡深度循环流水线训练编译器）、[JetSpec++ (arXiv:2610.19792)](https://arxiv.org/abs/2610.19792)（依赖双 GPU 物理隔离流水线且草稿+Adapter 参数达 3.37B–6.2B，单卡 24 GB 显存与 SM 争抢严重）。
- **已在主线证伪的方向**：`K14`（MoE 链融合，理论上限 <4.1%）、`K15`（Split Attn Combine，占 1.0–1.6%）、`K3`（DCA 复用，<2%）、`K18 step 4`（Verify `cp.async`，因计算占 70%）、`T47`（统一路由后专家剪枝，KL 爆表 >0.016）、`T39`（F32 SiTU 排查）。
- **失效/私有链接**：`ManyGlue0/InklingEngine/pull/2`、`zapabob/inkling2-cuda-engine`、`GoedelMachines/last-kernel` 均确认 404 或私有；`losingle/basalt` 为账号拼写错误，规范仓库已更正为 [jesdga95/basalt](https://github.com/jesdga95/basalt)。

---

## 三、七大并行探索分支架构设计（Branch A – G）

为最大化探索效率并严格控制风险，以下 7 条分支按**物理正交性**解耦设计，每条分支均可独立建仓/拉分支验证，通过统一的数值门禁（KL mean ≤ 0.005、Top-1 一致率 ≥ 99.5%）后逐项合入主线。

---

### Branch A：微架构与轻量持久 Megakernel 分支（消除 11% 启动空隙与 540 GB/s 带宽泄漏）

- **第一性原理目标**：将 $BW_{\text{eff}}$ 从当前 ~540–830 GB/s 拉升至 **≥880–920 GB/s**；将 $T_{\text{sync/gap}}$（11%）压至 **≤3–4%**；打破长上下文多行 Verify 的 **70% SIMT 计算墙**。
- **核心技术方案**：
  1. **A1：重构 Q8_0 Attention 投影核（攻克 25.8% 耗时 / 540 GB/s 洼地）**
     - 借鉴 [gn-kernels](https://github.com/gau-nernst/gn-kernels) 的 SM89 `cp.async + mma.sync` 双缓冲模板与 [TensorFold](https://github.com/ashhart/TensorFold/releases) 的 per-warp `cp.async` 权重加载环，重写 `crates/kernels-src/cu/` 中的 `Q8_0 T=1..8` 融合输入投影（Q/K/V/Gate 合并一次读取激活）与输出投影。
     - 对 `T=2..8`（Verify 阶段）启用 **FP16 累加（`mma.sync.aligned.m16n8k16.row.col.f16.f16.f16.f16`）** 或原生 **INT8 `mma.sync`（`m16n8k32.s32.s8.s8.s32`）**，绕过 RTX 4090 消费卡 FP32 累加半速限制，并避免 v3.0.16 撤回的纯 `dp4a` 累加截断精度漂移。
     - **理论收益**：Attention 输入/输出投影带宽从 540 / 730 GB/s 提升至 ~850–900 GB/s，1K Plain Decode 净提速 **+12%–16%**，DSpark/DFlash2 Verify 提速 **+10%–14%**。
  2. **A2：Scoped Persistent Megakernel（分块持久单核 + Track B 预计算 + Track C 核内 MTP）**
     - 严格遵循 [arXiv:2611.00495](https://arxiv.org/abs/2611.00495) 的实证边界：**不在 `sm_89` 上构建全模型重型任务队列解释器**（寄存器溢出与全局内存序同步会反噬收益），而是参考 [megakernel-zoo](https://github.com/dangxingyu/megakernel-zoo) 的三轨范式做**静态编译期分块融合**：
       - **Track B 加载期无损预计算**：在 `crates/loader` 加载阶段预融合 `RMSNorm × Router`、`RMSNorm × LoopController` 权重，直接削减每步 48+ 次微内核与中间激活写回；将极少数离群权重通道拆入独立高精度通道以放宽主干量化。
       - **单 Slot 级 / 跨 Loop 轻量持久核**：将单槽位内紧邻的 `RMSNorm → QKVGate 投影 → ShortConv(k=4) → LoopController 门控` 以及 `Router → Top8 索引 → MoE Combine → ShortConv → Residual` 合并为少量高驻留持久核（中间激活全程驻留寄存器/SMEM/72MB L2，零 HBM 往返），将每步 ~799 个 kernel 压缩至 **≤150 个**。
       - **Track C 核内融合 DSpark/MTP**：把 0.56 GB 的 DSpark 草稿步直接融合进持久解码核尾端，彻底消除草稿器与目标验证器之间的 Host/Graph 切换空隙，并引入 `mkprof` 核内分阶段周期计数器与 FP64 参考门禁。
     - **理论收益**：收割 11% kernel gap 中的 6%–8%，叠加微核 HBM 往返消除，纯 Decode 再增 **+8%–12%**，短上下文 DSpark 延迟再降 **10%–15%**。
  3. **A3：Tensor-Core 多行 Verify Attention（突破 K18 70% 计算墙）**
     - 针对 `ASTRAL_ATTN_ROWS=4` 在 64K–200K 上已进入计算受限区（SIMT 占 70%）的实测事实，将 Verify 阶段的 4–8 行 Q×K^T 与 P×V 切换为 `sm_89` **FP8/INT8/FP16 `mma.sync`（FP16 累加）**，利用 4090 128 个 SM 的 Tensor Core 吞吐瞬间消化 627 µs 计算耗时，将瓶颈重新推回 239 µs 访存墙。
     - **理论收益**：64K–200K 下 DFlash2/DSpark Verify Attention 提速 **1.8×–2.3×**，200K 端到端 DFlash2 吞吐有望从 192.5 tok/s 推升至 **260–300+ tok/s**。

---

### Branch B：量化表示与原生整数算力革命分支（攻克 62.8% Prefill 墙与 3.0 GB/tok 字节墙）

- **第一性原理目标**：将单 token 活跃权重搬运量 $B_{\text{eff}}$ 从 ~3.0–3.5 GB 压至 **2.0–2.3 GB**（纯 Decode 带宽上限从 336 tok/s 跃升至 **420–450 tok/s**）；将 2K–32K Prefill 吞吐提升 **2.0×–3.0×**。
- **核心技术方案**：
  1. **B1：Shifter Quantization (`SQ4` 原生 INT8 Tensor Core) 接管 Prefill 与中批量 Verify**
     - 引入 [Shifter Quantization (arXiv:2611.33080)](https://arxiv.org/abs/2611.33080)：离线对权重施加 512 通道分块 Hadamard 旋转，采用 `SQ4-G8A2S2`（4.5 bpw）格式，在 GPU 寄存器内经廉价位运算 $z = (q \ll m) + a_g$ 重构为原生 INT8，跨越完整 $K$ 维执行 `mma.sync` 原生 **INT8 Tensor Core** 长归约（仅输出端乘通道 scale）。
     - **为何极具可行性**：论文已在 **RTX 4090 实机**验证 `SQ4` 跑 Qwen3.8-27B（7.68K Prefill）达 **6,098.7 tok/s**、Qwen3.6-35B-A3B 达 **23,093.3 tok/s**，反超 RTX 5090 分组整数内核 30%–83%。
     - **避坑约束**：明确**不采用 `SHI4`（W4A4）**，因其 4-bit 激活在复杂推理/代码任务上存在精度风险且显存开销偏高；优先在 `crates/quant` 与 `crates/kernels-src` 实现 `SQ4`（W4.5A8）替换现有 `mma3`。
  2. **B2：无原子（Atomic-Free）MoE Fast Prefill 归约**
     - 直接借鉴 [Strata (`strata-inkling` 0.1.71)](https://github.com/Niko1221/Strata/releases) 在 **RTX 4090 上实测 2.74×（1,360 → 3,721 tok/s）** 的无原子 MoE 归约方案：将现有 Prefill MoE 输出改为按 token/slot 确定性分片写回 + 独立归约，彻底消除 `atomicAdd` 争用并同时保持 bit-exact 确定性。
  3. **B3：逐张量极限混合量化与 2D-FWHT 3–4 bit 打包（打破 3.0 GB/tok 字节墙）**
     - 当前 `UD-Q4_K_XL.gguf` 中 154 个 Attention/LM Head 张量仍为 `Q8_0`（占单步读取字节 ~45%！）。结合 [llama.cpp v1.1.0](https://github.com/ggml-org/llama.cpp/releases) 的 `--target-size` 自动逐张量混合分配与 [TensorFold PR#4953](https://github.com/ashhart/TensorFold/releases) 的 **TFQ3（3/4/5-bit `2D-AffineCoset` + 随机化 `2D FWHT-128` 零拷贝查表）**：
       - 将非敏感 Attention 投影从 Q8_0 降至 **4–5 bit（TFQ3 / 逐行 FP8 / SQ4）**，将部分冷专家降至 **3–3.5 bit**，并借鉴 [Strata](https://github.com/Niko1221/Strata/releases) 采用 **16 KiB 对齐布局**（适配 4090 GDDR6X 通道与 L2 缓存行）。
       - **4-bit 独立草稿 LM Head**（借鉴 TensorFold #5020）：草稿阶段 LM Head 降至 4-bit 提速 ~2×，目标验证阶段保留原精度 Q8_0/FP8 头以保证**数学严格无损**。
     - **理论收益**：静态权重从 ~18.5 GB 降至 ~13–15 GB（释放 3.5–5.5 GB 显存给 KV Cache），单步活跃字节降至 ~2.1–2.3 GB，纯 Decode 吞吐推升至 **200–240+ tok/s**。

---

### Branch C：推测解码 × 循环模型二维协同加速分支（突破单 token 物理带宽上限）

- **第一性原理目标**：在保持**严格无损（bit-exact / 拒绝采样同分布）**的前提下，最大化每毫秒期望接受 token 数 $\bar{\alpha}_{\text{spec}} / T_{\text{verify}}$，将混合负载端到端吞吐从 257.6 tok/s 推向 **380–500+ tok/s**。
- **核心技术方案**：
  1. **C1：Draft Calibration 标量温度校准（P0 即插即用，零训练、严格无损）**
     - 直接落地 [arXiv:2611.33111](https://arxiv.org/abs/2611.33111)：在 `crates/runtime` 采样与拒绝验证管线中，为 DFlash2 与 DSpark 独立引入标量温度 $T_d < T_t$（例如 $T_t=1.0$ 时扫描 $T_d \in [0.4, 0.8]$），用同一校准分布 $q(T_d)$ 执行草稿采样与拒绝检验。
     - **理论收益**：零显存、零训练、零画质损失，尤其在 `T50` 采样模式（当前接受率仅 32–43%）下预计提升接受长度 **+9%–15%**、端到端吞吐 **+8%–22%**。
  2. **C2：StairCut 动态验证代价阶梯树裁剪 + 语料/会话 Lookup 融合**
     - 借鉴 [TandemEngine](https://github.com/TandemLLM/TandemEngine) 的 StairCut：离线在 RTX 4090 上实测 `L ∈ {1K, 8K, 32K, 64K, 128K, 200K}` 与 `verify_rows ∈ {1..16}` 的真实延迟阶梯表，每轮结合草稿熵与实时阶梯表动态裁切草稿树宽，并叠加轻量 **会话/代码仓库 N-gram Lookup 草稿器**（编辑/复制/代码场景零算力额外提速 1.5–3×）。
     - 彻底替代当前硬编码的 `--draft-alt 4096` 切换规则，确保全上下文区间永远不出现负加速。
  3. **C3：2DSD 二维循环推测解码（Token 维 × Loop 维）与 Last-Loop KV 共享**
     - 借鉴 [SqueezeAILab/2DSD](https://github.com/SqueezeAILab/2DSD)（已在同代 Ada `sm_89` L40S 上跑通，贪婪最高 7.6×、采样 5.5×）：
       - **无训练探索（轻量版）**：利用 Inkling-2-Mini 天然的 3-Loop Core，在第 1 遍循环后接轻量投影/复用 LM Head 产出初始草稿块，在第 2 遍循环检测 argmax 分歧并动态 fork 分支，在第 3 遍做严格无损验证——将原本 3 遍循环的权重读取摊薄到多 token。
       - **轻量自蒸馏探索（进阶版，依托 M1 底座）**：参考 2DSD 的 1-epoch（~128M token）两阶段自蒸馏，探索 **Last-Loop KV Cache 共享**，将 Core 层 36 个独立 KV 槽位压缩为 12 个（直接释放 **3× Core KV 显存与读取带宽**）。
  4. **C4：Grouped Radix Top-p 采样核优化**
     - 借鉴 [TensorFold #4691](https://github.com/ashhart/TensorFold/releases) 用 Grouped Radix Probes 替代逐比特/慢速排序 Top-p，将 `T50` `top_p 0.9` 在 201K 词表上的 **-5.6% 吞吐回退**压降至 **<1%**。

---

### Branch D：循环动力学压缩与能力写回分支（削减 48 执行槽位的有效深度）

- **第一性原理目标**：提升 $\eta_{\text{loop}} = R_{\text{full}} / R_{\text{eff}}$，在不触发 T47 类 KL 崩塌的前提下，将有效执行槽位从 48 降至 **32–36 槽位**（纯延迟直降 **25%–33%**），且收益与 Branch A/B/C **乘法叠加**。
- **核心技术方案**：
  1. **D1：`LoopCD-Hidden` 零开销循环对比解码（Training-Free 减深度首选）**
     - 借鉴 [mlx-serve PR#1348](https://github.com/ddalcu/mlx-serve) 与 Apple 论文 [arXiv:2610.02185](https://arxiv.org/abs/2610.02185)：在 `Inkling-2-Mini` Core 循环出口处仅缓存上一次循环隐状态 $h_{\text{loop}-1}$，在执行 **2-Loop** 后直接做零额外 FLOPs、零额外 KV 的隐藏态外推：
       $$h_{\text{cd}} = (1 + \omega) \cdot h_{\text{loop2}} - \omega \cdot h_{\text{loop1}}$$
     - 论文已证实在多款循环模型上可实现**循环深度减半而维持满深度精度（省 22.5%–48.2% 算力）**，满深度下更能反超基线（如 Ouro-2.6B AIME +11.45 pp）。对 Inkling-2-Mini 只需几十行 Rust/CUDA 代码即可完成 `2-Loop + LoopCD-Hidden` vs `3-Loop` 的 KL / 推理基准对照实验。
  2. **D2：Preference Write-Back（LPW / T52）单轮偏好写回**
     - 结合 [arXiv:2611.33468](https://arxiv.org/abs/2611.33468) 与 `v3.0.38` 已排期的 `M1` + `T52`：用 3-Loop 生成的高质量无标注续写作为目标，仅通过 **1-pass（单轮前向/反向）**微调共享 Core 权重。
     - **核心优势**：论文反直觉地证明在带输入注入的循环模型中，1-pass 训练避开了深层 BPTT 梯度偏转与显存爆炸，**单张 24 GB RTX 4090（≤10 GPU-hours）即可完成本地微调**，将 3-Loop 的推理偏好“固化”进 1–2 轮权重中，为 2-Loop / 1-Loop 极速档位提供硬核精度保底。
  3. **D3：按 Token 难度动态循环换挡（替代 T47 专家剪枝）+ 困难任务按需子步补偿**
     - 吸取 `T47`（统一路由后剪枝导致 KL > 0.016 失败）的教训，转向 **Token 级动态早退换挡**（参考 `Atlas Engine` Gears 3/2/1）：当 Loop 1→2 隐状态余弦变化率或置信度低于阈值时直接跳出 Loop 3 进入 Postlude（18–23 层），简单语法/模板 token 跑 1–2 遍，复杂逻辑 token 跑满 3 遍。
     - 若需在极难 STEM/数学题上反方向“用算力换精度”，可按需挂载 [Training-Free Looped Wrapper (arXiv:2605.23872)](https://arxiv.org/abs/2605.23872)（仅 `prefill` 或 `first_n=32`，开销 <4.6%，且因 Inkling 为 MoE **务必使用 `layer-mode`** 防止路由抖动）。

---

### Branch E：长上下文 KV Cache 分层与显存墙突破分支（突破 200K / DSpark 114K，迈向 512K–1M）

- **第一性原理目标**：在 24 GB 显存刚性边界与宿主 **PCIe Gen3 x16（8.1 GB/s）** 现实约束下，将全局槽位有效容量翻倍、解除 DSpark 114K 瓶颈，并支撑多轮超长 Agent / RAG 场景不触发 OOM 悬崖。
- **核心技术方案**：
  1. **E1：LoomKV 无损位级压缩（Pool Mode + DSpark 扩容）**
     - 借鉴 [LoomKV (arXiv:2611.32954)](https://arxiv.org/abs/2611.32954) 的 per-head 3-bit 高字节无损编码与 FragPack 紧凑页打包：在 `crates/kvcache` 与 `crates/kernels-src` 中重写 `sm_89` warp 级原地解压核。
     - 对精度敏感的 **BF16/FP16 DSpark 草稿 KV** 可无损压缩至 **71%（扩容 1.4×）**，无需改有损格式即可将 DSpark 最大上下文从 **114K 推至 ~160K+**；对已启用 FP8 的 8 个全局槽位可再压至 **85–87%**（扩容 ~1.16×，将 200K 推至 ~235K+）。
  2. **E2：CompilerKV 离线风险自适应驱逐（单轮 256K–1M 超长文档极速模式）**
     - 借鉴 [CompilerKV (arXiv:2602.08686)](https://arxiv.org/abs/2602.08686)（NeurIPS 2026）：利用其 **<100 KB** 离线编译头异质性表与风险阈值门（常驻 4090 72 MB L2），在单轮超长文档 RAG/总结场景下，对 8 个全局槽位执行 `prefill → one-shot 风险自适应压缩 → KV-block remapping → decode`，将 Prefill KV 压缩至 **1.56%–6.25%**。
     - **系统集成约束**：仅作为单轮超长上下文可选模式开启，与 Prefix Tree（Radix Cache）和多轮代码回溯严格隔离；Prefill 期配合 FlashAttention 仅物化末尾 $W=64$ 行注意力权重避免 OOM。
  3. **E3：PCIe Gen3 8.1 GB/s 现实约束下的“保权重溢 KV”与有界 DMA 调度**
     - 宿主平台仅有 PCIe Gen3 x16（8.1 GB/s）与 62.46 GiB RAM，**绝对不可把活跃权重卸载到 CPU**（3 GB 权重走 8.1 GB/s 仅 2.7 tok/s！），必须严格遵循 [Strata](https://github.com/Niko1221/Strata/releases) 的铁律：**死保 100% 活跃权重常驻 24 GB GDDR6X，仅将冷会话/超长上下文全局 KV 溢出至锁页 RAM / NVMe**。
     - 融合 [HiPerfCC (arXiv:2611.28702)](https://arxiv.org/abs/2611.28702) 的 **预分配 CUDA Event/Pinned Buffer + 6 MiB 有界分片 DMA + Restore 优先于 Backup 门控**，以及 [TandemEngine](https://github.com/TandemLLM/TandemEngine) 的 **`capture_lock.GUARD` 防 CUDA Graph 竞态**与 NVMe 冷会话换出，压低长上下文换页尾延迟。
  4. **E4：Agent 自主上下文折叠与 Suffix KV Reuse**
     - 借鉴 [arXiv:2611.34147](https://arxiv.org/abs/2611.34147)，在 `crates/kvcache` 前缀树中探索 **Suffix KV Reuse**（近似复用折叠点之后的未改动文档后缀，减少 4–15% Prefill）。**特别注意**：`Inkling-2-Mini` 无 RoPE 而采用 `attn_rel_bias`（extent=1024）与全局对数尺度 `tau`，后缀位置偏移对超过 1024 距离的相对偏置天然不敏感，这使其比 RoPE 模型**更适合 Suffix KV Reuse**，值得专项验证！

---

### Branch F：最底层驱动、硬件解锁与可观测性分支（行使最底层权限的降维打击）

> 29 的 F1 由 Lab 按热点单次评估。下文 F2/F3 的硬件与驱动设想限于另行决定的隔离环境，29 执行顺序以 07 为准。

- **第一性原理目标**：打破“零 `ncu` 观测盲区”、拓宽 RTX 4090 物理带宽与隐藏算力上限、消除驱动层 VMM 内存管理抖动。
- **核心技术方案**：
  1. **F1　关键路径存在未决问题时定向使用 ncu**
     - 先用同一真实负载的 nsys、ptxas 和 CUDA event 单变量对照。若仍有会改变实现选择的两种解释，按[计数器权限与测量条件](inkling-4090-lab-v3.0/docs/02_site_and_safety.md#ncu-on-demand)申请独占短测。在以下问题中只选与该决策直接相关的一项。
       1. 对固定访问序列比较三遍 core 的 L2 sector 命中与 DRAM 读取，注明测量 kernel、访问类型及前序缓存条件，再判断是否值得调整 tile 或缓存策略。
       2. `Q8_0 T=1 multi_mma`（540 GB/s）的精确 Warp Stall 归因（`stall_long_scoreboard` vs `stall_lg_throttle` vs `stall_barrier`）；
       3. `NVFP4` MoE（830 GB/s）与 950 GB/s SOL 之间的最后 120 GB/s 损耗去向；
       4. 799 个 kernel 在 CUDA Graph 下的精确 SM 占用率与波次尾部损耗。
  2. **F2（低风险，全局线性提速）：GDDR6X 物理带宽拓宽与时钟/功耗精细锁定**
     - RTX 4090 默认 GDDR6X 为 21 Gbps（1,008 GB/s）。在良好散热下通过 NVML / 驱动层稳定将显存频率拉升至 **22.5–23.5 Gbps（+7%–12% 物理带宽，达 1,080–1,130 GB/s）**，配合 `nvidia-smi -lgc` 锁定高频 P0 GPC 时钟并关闭自动降频抖动。
     - **理论收益**：对完全 Bandwidth-Bound 的 Decode 路径，这是**零代码修改、严格 bit-exact 的全局 +7%–12% 物理提速**。
  3. **F3（中风险，需测试验证）：VMM 驱动 BAR1 连续页合并补丁与预热内存池**
     - 结合 [arXiv:2611.07535v1](https://arxiv.org/html/2611.07535v1) 对 NVIDIA 开源内核模块 `_kbusUpdateStaticBar1VAMapping_TU102` 的修复（合并物理连续 run + `DMA_DEFER_TLB_INVALIDATE`，将 1 GiB `cuMemCreate` 从 5,745 µs 压缩至 818 µs，提速 **7.02×**），并在 `crates/mem` 中将 VMM 内存池设为**预热常驻、永不热路径 release**（将分配延迟压至 <0.1 µs），彻底消除动态 KV 扩缩容时的微秒/毫秒级毛刺。
  4. **F4（高风险高回报，务必先 VFIO 沙箱验证）：`QuixiAI/nvdriver` 解锁 Ada Lovelace 隐藏 Tensor Core 算力**
     - 深入验证 [QuixiAI/nvdriver](https://github.com/QuixiAI/nvdriver) 的 **`unlock_ada_tensor=1`**（Pre-GSP 写入 AD10x SM Speed-Select 寄存器 `SS0=0x88888888`, `SS1=0x8`）——若在物理 RTX 4090 上成功解锁被闭源驱动阉割的 **FP32-accumulate Tensor Core 全速吞吐（最高理论 2×）**，将直接把 Prefill 与高精度累加算子拉到数据中心 L40S 级水平！
     - **严格安全边界**：`nvdriver` 官方明确标注其 AD10x GSP-RM 路径目前仅完成离线 Oracle 验证、尚未在物理 4090 上实测，因此**严禁直接在主力生产宿主机裸刷**，必须通过 `tools/vm/run_vfio_guest.py` 在独立 VFIO 虚拟机中完成完整 77/77 CUDA Parity 与稳定性压力测试后再评估合入。
     - *附加远期红利*：若后续扩展为双卡/四卡 RTX 4090 集群，`nvdriver` 默认开启的 `dyn_bar1_p2p=1` + `enable_resizable_bar=1` + `force_p2p=0x11` 可直接打通消费卡被封锁的 PCIe BAR1 P2P。

---

### Branch G：中长期架构演进与超大模型扩展分支（面向下一代模型与 70B+ MoE）

- **第一性原理目标**：在压榨完 `Inkling-2-Mini` 后，确保 `inkling-4090-engine` 具备向下一代高效架构与超大 MoE 模型平滑演进的能力。
- **核心方向与选型洞察**：
  1. **架构选型避坑（LoopTitan vs LoomFormer vs DCA）**：
     - 依据 [LoopTitan (arXiv:2611.34821)](https://arxiv.org/abs/2611.34821)，纯参数重访在切换至 Muon 优化器后几乎无内在红利（90.2% 收益可由更深、专家更精简的标准 MoE 替代），因此引擎抽象层应保持对**标准深层 MoE** 的一等支持，切勿把底层内核写死在 Inkling 专属循环拓扑上。
     - 重点跟踪 [LoomFormer (arXiv:2611.30634)](https://arxiv.org/abs/2611.30634)（2.8B 追平 12B 稠密模型，同画质极大节省 24 GB 显存与搬运字节）与 [Google DCA / Block AttnRes](https://research.google/blog/supercharging-transformer-residual-connections/)（同质量减深 ~30%，且分块有限历史窗口可控制 HBM 带宽压力）。
  2. **24 GB 4090 运行 70B–120B+ 超大 MoE 的调度储备**：
     - 若未来扩展引擎支持 70B–120B MoE（如 Nemotron/Ornith 级），直接引入 [jesdga95/basalt](https://github.com/jesdga95/basalt) 的**三层专家驻留画像（`.prof`）+ 锁页 RAM CPU Doorbell 并行计算 + 长 Prefill 双流弹性腾挪 + `--route-prior` 驻留偏置**，这是当前消费级 24 GB 显卡跨 PCIe 跑超大 MoE 的最优解。

---

## 四、全局探索分支对比矩阵与收益估算

| 探索分支 | 攻击的核心物理项 | 理论端到端收益（相对 `v3.0.38`） | 精度/无损性 | 工程复杂度 | 硬件/系统风险 | 推荐优先级 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Branch F1/F2** | F1 定向硬件归因，F2 为隔离环境的物理带宽研究 | F1 的产物是可复核的指标，F2 的收益需独立验证 | 按实际候选验证 | 取决于热点 | F1 窗口及账号权限单独核准 | 29 按需 F1，F2 仅作隔离研究 |
| **Branch C1/C2/C4**（Draft Calib + StairCut + Radix Top-p） | $\bar{\alpha}_{\text{spec}}$ 与采样延迟 | 采样/混合推测 **+15%–30%**，长上下文零倒挂 | **严格无损** | 低（1 周） | 极低 | **P0（立刻执行）** |
| **Branch D1**（`LoopCD-Hidden` 减深度） | 循环深度 $\eta_{\text{loop}}$ | 2-Loop 提速 **+25%–33%**（若 KL/评测过线） | 近似（需基准门禁） | 极低（2–3 天） | 极低 | **P0（立刻验证）** |
| **Branch A1/A3**（SM89 Attn 重写 + TC Verify Attn） | $BW_{\text{eff}}$ + Verify $T_{\text{compute}}$ | 1K Plain **+12%–16%**；200K Verify **+35%–55%** | 严格无损 / 极低 KL | 中高（2–3 周） | 低 | **P1（核心主攻）** |
| **Branch B1/B2**（SQ4 INT8 Prefill + 无原子 MoE） | Prefill $T_{\text{compute}}$ | 2K–32K Prefill **2.0×–2.7×**，TTFT 砍半 | 离线量化（KL 可控） | 高（3–4 周） | 中 | **P1（核心主攻）** |
| **Branch A2**（Scoped Megakernel + 核内 MTP） | $T_{\text{sync/gap}}$（11% 空隙） | 1K Plain **+8%–12%**，短上下文 DSpark **+10%–15%** | 严格 bit-exact | 高（3–4 周） | 中（寄存器调优） | **P1（A1 后推进）** |
| **Branch B3**（`--target-size` + TFQ3 + 4-bit 草稿头） | 活跃字节 $B_{\text{eff}}$（3.0 → 2.1 GB） | Plain Decode **+25%–35%**，释放 3.5–5.5 GB 显存 | 有损量化（KL 门禁） | 高（3–4 周） | 中 | **P2（带宽破壁）** |
| **Branch C3/D2**（2DSD 二维推测 + LPW T52 写回） | $\bar{\alpha}_{\text{spec}} \times \eta_{\text{loop}}$ + Core KV | 端到端 **1.5×–2.5×** 潜力 + Core KV 降 3× | 无损验证 / 单卡微调 | 高（4–6 周） | 中（需自蒸馏） | **P2（算法协同）** |
| **Branch E1–E4**（LoomKV + CompilerKV + 溢 KV + Suffix） | 长上下文 $T_{\text{KV}}$ & 24 GB 容量 | DSpark 扩至 **160K+**；单轮 512K–1M 提速 **2×+** | E1 无损 / E2 有损 | 中高（3–4 周） | 低 | **P2（长文扩展）** |
| **Branch F3/F4**（VMM 驱动补丁 + `nvdriver` Ada 解锁） | 驱动屏障 + FP32-acc 隐藏算力 | VMM 分配 **7×**；若 Ada 解锁成功 Prefill 最高 **~1.5–2×** | 严格无损 | 极高（内核级） | **极高（须 VFIO）** | **P3（沙箱探索）** |

> **叠加效应理论上限推演（单卡 RTX 4090）**：
> - **严格无损路线（旧版含 F2 带宽假设的理论外推，29 排期独立）**：1K Plain Decode 有望从 150.5 tok/s 推升至 **205–230 tok/s**；T21 混合推测从 257.6 tok/s 推升至 **340–400 tok/s**；200K DFlash2 从 192.5 tok/s 推升至 **270–310 tok/s**；Prefill 提速 **2×+**。
> - **极限全栈路线（叠加 B1 SQ4 + B3 TFQ3 字节压缩 + D1/D2 2-Loop + C3 2DSD）**：1K Plain Decode 理论可冲击 **280–340 tok/s**，混合推测理论可冲击 **450–600+ tok/s**（在消费级 RTX 4090 上逼近甚至局部追平 RTX 5090 默认推理水平）。

---

## 五、分阶段执行路线图与实验门禁规范

### Phase 0（第 1–2 周）：观测闭环与零成本“快赢”收割
1. **T53 性能基线与 F1 条件**。用时间线、真实热点 kbench 和无 profiler A/B 完成已登记测量。只有指定的缓存或 stall 证据会改变实现决策时，再申请该次采集。
2. **低成本候选沿各自任务门安排**
   - 落地 **Draft Calibration 标量温度校准（C1）**（尤其在 T50 采样模式下实测）；
   - 落地 **`LoopCD-Hidden`（D1）**，在 `2-Loop + LoopCD` 与 `3-Loop` 之间跑 KL、Passkey、代码与数学评测；
   - F2 的物理带宽假设留在独立硬件环境。29 使用现有时钟，记录实际频率与温度。
3. **启动 StairCut 阶梯表采集（C2）**：自动扫描 4090 上不同上下文与验证行数的真实延迟曲线。

### Phase 1（第 3–6 周）：微架构重铸与计算墙破壁（纯工程无损主线）
1. **重写 SM89 Attention 投影核（A1）与 Tensor-Core 多行 Verify Attention（A3）**：参考 `gn-kernels` 与 `TensorFold`，消灭 540 GB/s 带宽洼地与 70% SIMT 计算墙。
2. **Prefill 双核升级（B1 + B2）**：落地 `Strata` 风格的**无原子 MoE 归约**，并启动 `Shifter Quantization (SQ4)` 原生 INT8 Prefill 核原型。
3. **Scoped Persistent Megakernel（A2）**：依据真实请求的时间分解与受控消融，有需要时补 F1 的缓存证据，先落地 **Track B 加载期预计算**与 **单 Slot 微核融合**，再推进 **Track C 核内融合 DSpark**。

### Phase 2（第 7–12 周）：字节墙、循环深度与长上下文协同突破
1. **权重表示升级（B3）**：结合 `llama.cpp v1.1.0 --target-size` 与 `TFQ3` 打造 14–16 GB 级极致混合量化包，并引入 **4-bit 独立草稿 LM Head** + **Grouped Radix Top-p**。
2. **循环与二维推测协同（C3 + D2）**：在 `M1` 训练底座上完成 **T52（LPW 单轮偏好写回）**，同步开启 **2DSD（Token × Loop 二维推测 + Last-Loop KV 共享）** 原型验证。
3. **长上下文分层体系（E1–E4）**：落地 `LoomKV` 无损压缩突破 DSpark 114K 限制；集成 `CompilerKV` 作为单轮超长文档开关；完善基于 8.1 GB/s PCIe Gen3 的有界 DMA 溢 KV 与 `Suffix KV Reuse`。

### Phase 3（并行独立沙箱分支）：最底层内核驱动突破
1. 在独立 **VFIO 虚拟机** 中验证 `QuixiAI/nvdriver` 的 AD102 兼容性和 **`unlock_ada_tensor=1`** 真实算力收益；同步测试 `_kbusUpdateStaticBar1VAMapping_TU102` VMM 补丁。仅在通过 72 小时稳定性与 100% CUDA Parity 回归后才考虑迁入宿主机。

### 统一实验门禁（Go / No-Go 准则）
- **数值门禁**：无损分支须满足与 `llama.cpp` / 原生参考 **bit-exact** 或 KL mean ≤ 0.002、Top-1 ≥ 99.9%；有损量化/循环压缩分支须满足 KL mean ≤ 0.005（严守 T47 教训，绝不放行 KL > 0.015 的伪提速），并通过 32K–200K Passkey/Magic Number 与真实代码/工具调用评测。
- **收益门槛**：延续 `CodexGame` 优良纪律——任何引入显著代码复杂度的单项微优化，**端到端吞吐或延迟收益低于 3% 且无法解锁下游分支时，果断 `NO_BENEFIT` 止损**。

---

## 六、参考来源索引

### 自有仓库与基线报告
- [lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine)（引擎架构、16 Crates、Benchmark 与硬件报告）
- [lkyprogramer/CodexGame (`4090-report` 分支)](https://github.com/lkyprogramer/CodexGame/tree/4090-report)（v3.0.0–v3.0.38 演进日志、`nsys` 拆解与实验复盘）

### 已核实核心学术论文与技术博客
- [Understanding GPU Megakernels: Why Residency Can Mislead (arXiv:2611.00495)](https://arxiv.org/abs/2611.00495)
- [Characterizing CUDA Locality Domains on Blackwell GPUs (arXiv:2611.07535v1)](https://arxiv.org/html/2611.07535v1)
- [Shifter Quantization: Compact Representations for Native Integer Computation (arXiv:2611.33080)](https://arxiv.org/abs/2611.33080)
- [LoomKV: Lossless KV Cache Compression from GPU Memory to SSD for LLM Serving (arXiv:2611.32954)](https://arxiv.org/abs/2611.32954)
- [CompilerKV: Risk-Adaptive KV Cache Compression via Offline Experience Compilation (arXiv:2602.08686)](https://arxiv.org/abs/2602.08686)
- [Letting Models Manage Their Own Context: Where We Stand (arXiv:2611.34147)](https://arxiv.org/abs/2611.34147)
- [Draft Calibration for Speculative Decoding (arXiv:2611.33111)](https://arxiv.org/abs/2611.33111)
- [Learning from Recurrence: Internalizing Depth-Induced Preferences in Looped Language Models (arXiv:2611.33468)](https://arxiv.org/abs/2611.33468)
- [LoopCD: Contrastive Decoding in Looped Transformers (arXiv:2610.02185)](https://arxiv.org/abs/2610.02185)
- [Training-Free Looped Transformers (arXiv:2605.23872)](https://arxiv.org/abs/2605.23872)
- [LoopTitan: What Does Parameter Revisit Buy a Mixture-of-Experts? (arXiv:2611.34821)](https://arxiv.org/abs/2611.34821)
- [Scaling Looped MoE Language Models under Matched Budgets (arXiv:2611.34276)](https://arxiv.org/abs/2611.34276)
- [Rewirable Circuits in Transformers with Loom Attention / LoomFormer (arXiv:2611.30634)](https://arxiv.org/abs/2611.30634)
- [Google Research: Supercharging Transformer Residual Connections / DCA](https://research.google/blog/supercharging-transformer-residual-connections/)
- [HiPerfCC-KVCache (arXiv:2611.28702)](https://arxiv.org/abs/2611.28702) · [BRAID-MoE (arXiv:2611.32572)](https://arxiv.org/abs/2611.32572) · [Loop-PP (arXiv:2611.30581)](https://arxiv.org/abs/2611.30581) · [JetSpec++ (arXiv:2610.19792)](https://arxiv.org/abs/2610.19792)

### 已核实开源引擎、内核与模型
- [gau-nernst/gn-kernels](https://github.com/gau-nernst/gn-kernels) · [dangxingyu/megakernel-zoo](https://github.com/dangxingyu/megakernel-zoo) · [tile-ai/TileRT](https://github.com/tile-ai/tilert)
- [Niko1221/Strata](https://github.com/Niko1221/Strata) · [ashhart/TensorFold](https://github.com/ashhart/TensorFold) · [ggml-org/llama.cpp Releases](https://github.com/ggml-org/llama.cpp/releases)
- [TandemLLM/TandemEngine](https://github.com/TandemLLM/TandemEngine) · [SqueezeAILab/2DSD](https://github.com/SqueezeAILab/2DSD) · [ddalcu/mlx-serve](https://github.com/ddalcu/mlx-serve)
- [QuixiAI/nvdriver](https://github.com/QuixiAI/nvdriver) · [jesdga95/basalt](https://github.com/jesdga95/basalt) · [incoai/Inkling-2-Mini-DFlash2](https://huggingface.co/incoai/Inkling-2-Mini-DFlash2) · [jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120](https://huggingface.co/jcbtc/Inkling-2-Mini-Unbound-v3-CIRU-Blackwell-sm120)
