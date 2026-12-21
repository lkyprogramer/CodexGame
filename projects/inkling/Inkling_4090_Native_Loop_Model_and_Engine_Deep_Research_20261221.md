# Inkling 原生循环推理模型与 4090 引擎深度调研及演进方案

2026-12-21 核实归档。本报告聚焦原生循环推理模型家族（`Inkling-2-Mini`、`TML-d24-varloop-research`、`Inkling-2-Mini-Base`）及其在单张 RTX 4090 自有引擎（[`lkyprogramer/inkling-4090-engine @ 45822e93`][engine-repo]）上的架构机理、已证伪边界、服务与内核层剩余空间，以及结合[研究语料库][corpus]前沿论文与开源实现的模型协同改造路线。口径沿用[复盘审查基准][raschka-review]：严格区分多轮任务总墙钟（`T = sum(all_wall_s) / successes`）、单次冷预填、单流解码与多会话吞吐分母；区分 `N0`（逐位等价）、`N1`（同模型新数值归约）、`P`（仅改提案/采样轨迹）与 `N2`（模型/状态语义变更，须独立身份）；所有判断标注 `[事实]`、`[推断]`、`[待验证]`。

---

## 核心结论与决策优先级总表

1. **原生 Inkling 的循环动力学不是“单调不动点收敛”，而是“Prelude 重启 + 有符号门控消息 + 第 3 遍反向纠偏”的展开式递归系统 [事实]。**
   - 引擎主干（[`inkling.rs:1677-1703`][ink-loop]）表明 Core 第 $r \ge 1$ 遍**并非从上一遍末尾隐藏态继续递推**，而是**重置回 Prelude 输出与 Prelude `AttnRes` 块**，仅通过 `loop_msg_query [2304, 4]` 聚合上一遍的 4 个深度块，再经 rank-64 有符号门控（[`inkling.cu:291-301`][ink-gate]）注入 Q/K/V/FFN 输入。
   - 4090 真机探针（[`T58 verdict.txt`][t58]）证实：即便在经过 `R=1..5` 随机深度中训练的 `TML-d24-varloop-research`（`A4`）上，也有 **99.7% 的解码步满足 $\cos(d_{21}, d_{32}) < 0$**（中位数 `-0.456`，进入 Coda 前的 `cur` 分量 `-0.649`）。**一切依赖“隐藏态单调收敛、线性外推或免训练全遍共享 KV 提速”的文献方法（`LoopCD-Hidden`、免训练单槽 `KV Replay`、朴素 `R=2` 截断）在 Inkling 上均不成立。**
2. **`inkling-4090-engine` 的 Inkling 单请求内核已达高水位，但“多轮 Agent 真实墙钟”与 12 月 5 日冻结后 Qwen4 主线沉淀的引擎能力之间存在显著断层 [事实]：**
   - **头号真实墙钟缺口（`P0-1 / N0`）**：Inkling 服务线程（[`engine.rs:536-584`][ink-engine-job]）对**每个 HTTP 请求无条件执行 `s.reset()`（`cached: 0`）**，未回迁 [`qwen4engine.rs:42-120`][q4-engine] 已验证的 `PrefixCache`、设备/主机双层驻留（`Park + HostTier`）、共享前缀池（`PREFIX_POOL`）、预填让步（`should_yield`）及服务端 `thinking_budget` 收口（[`T60 R01`][t60-r01] 中 20/20 个跨轮请求全量从 0 重预填，8 道题中 **7 道因打满 `max_tokens=1024` 截断在思考或半截工具调用中失败**）。
   - **头号投机热算子缺口（`P0-2 / N0-N1`）**：`K25`（`nvfp4_items1`）在 [`inkling.rs:2438`][ink-items1] 中**仅在 `ntok == 1` 时触发**；DFlash2/DSpark 投机验证轮（`ntok = 2..8`，占单轮耗时 **37.9%** 的第一大算子，见 [`T53 kern_1000.txt`][t53-1k]）全部退回旧版 80 寄存器 SIMT `astral_gemm_nvfp4_items`，尚未接入 12 月 5 日后 Qwen4 在同一 [`gemv.cu:1410-1486`][gemv-tc] 中实现的 SM89 `gemv_nvfp4_tc`（单 `prmt` E2M1→FP16 + `m16n8k16`）与 `cnt=1..4` 多行寄存器复用。
   - **头号长预填显存卡点（`P1-1 / N1`）**：`K22-T`（`tmax=4096`）已在 4090 实测使 32K/131K/205K 冷预填提速 **`-6.79% / -5.70% / -5.04%`**（[`K22-T report.txt`][k22t]），仅因 40 个 SWA 环按 `1024 + tmax` 膨胀至 `800 MiB` 导致峰值 `23,808 MiB > 23,500 MiB`（`NO_FIT`）。改为**只读 `1024` 历史环（`160 MiB`）+ 单份共享 `tmax` 临时块（`16 MiB`）**即可净省 **`624 MiB`**，直接解锁 `tmax=4096`。
3. **`Inkling-2-Mini-Base` 的定位与原生循环模型协同改造路线 [事实 + 推断]：**
   - [`thinkingmachines/Inkling-2-Mini-Base`][hf-base]（2026-12-11 发布，固定 `R=3`，无 `mtp.safetensors` 与 `chat_template.jinja`，4090 未下载）与 `Inkling-2-Mini` 在全部 144 个循环控制器矩阵上的相对 Frobenius 差异中位数达 **54.95%**（`forget 61.83%`、`gain 57.08%`，见 [`static-comparison.json`][base-static]）。它是分离“预训练循环刚性 vs 后训练门控极化”及验证单分支控制器蒸馏（`C32`）的离卡实验基座，而非直接替换线上助手权重的部署件。
   - **四条有真实依据的 `N2` 模型/量化探索线**：① `A4` 上已过 KL 门的 **`R17`（`R=2` 预填 → 状态拷贝至 `R=3` 解码，实测预填 `-26.5%`、0 高置信翻转）** 与 **`R=4` 高难代码测试时深度扩展**；② **`C32`（解冻 `57.2M` 控制器 + Core Q/O LoRA）`R3 -> R2` 蒸馏 + 36-visit `R2-DFlash2` 草稿配对**；③ **`EXLR8 tr3` 循环核心差异化网格量化**（[`ink2_tr3_moe.cuh`][gr8-tr3] 指令集实为 SM89 原生兼容，结合现有 `Q8_0` 稠密层突破 `3.78 GB/step` 带宽墙）；④ 仅在 `c=2..4` 并发或冲击 `512K–1M` 原生上下文时开启的 **`SRFT K3/V2`（利用 Inkling `NoPE + unit-RMS V + 1024 rel_bias` 实现零标度 V）+ `LoopKV` 逐 `(loop, layer)` 双平面读取**。

### 候选方向与准入门总表

| 优先级 | 编号与方向 | 合同 | 作用分母 / 目标瓶颈 | 关键证据与预期空间 | 最便宜证伪 / 准入门 |
|---|---|---|---|---|---|
| **P0-1** | **服务层状态化改造 + `qwen4engine` 能力回迁**（跨轮前缀复用 + `3.66 MiB` `conv` 轮级回滚 + 双层驻留 + VMM 按需映射 + `thinking_budget` 收口） | `N0` | 多轮 Agent 任务总墙钟 `T` & 跨轮 TTFT | [`T60 R01`][t60-r01] 20/20 跟进请求零复用、7/8 题 `max_tokens` 截断 [事实]；32K 会话全态仅 `692 MiB`（PCIe 换入 `<60 ms` vs 冷预填 `4.22 s`）[推断] | 脏草稿环 + 轮中 `EOS` 截断后续写与全量重预填 **逐 token bit-exact**；`T60` Pi 8 题完成数与总墙钟双优 |
| **P0-2** | **投机 Verify 多行 NVFP4 专家内核升级**（迁移 `gemv_nvfp4_tc` `m16n8k16` + `cnt=1..4` 多行寄存器复用至 `ntok=2..8`） | `N0/N1` | 投机解码每轮耗时（`nvfp4_items` 占 **37.9%**） | `K25` 仅覆盖 `ntok=1`；Qwen4 `gemv_nvfp4_tc` 单矩阵已达 `970 GB/s` [事实]；预计投机轮提速 `+6% ~ +12%` [推断] | 采集 DFlash2 每专家 `cnt` 直方图 + `kbench` `cnt=1..4` 净胜现 `items` `>=15%`，再过 `T45 / V4` |
| **P1-1** | **只读 `1024` SWA 环 + 单份共享 `tmax` 缓冲解锁 `K22-T (tmax=4096)`** | `N1` | 32K–200K 冷预填耗时与常驻显存 | SWA 缓冲 `800 -> 176 MiB`（净省 **`624 MiB`**），将 `K22-T` 从 `23,808 MiB` 压至 `~23,184 MiB`；`K22-T` 已实测预填 **`-5.04% ~ -6.79%`** [事实] | 200K 满配峰值 `< 23,500 MiB`，补过 `G2`（`num-3` KL）与 `V4` 门 |
| **P1-2** | **长文 Verify 转置 MMA 注意力（`K18-TC`：`3Q × R` `e4m3->f16` `m16n8k16`）** | `N1` | 64K–200K 投机轮（全局 KV8 占 `25%–38%`） | 64K 8 行中计算占 `~70%`（`627/897 µs`）；[`kern-inkling-2mini`][kern-hist] `#9/#15` 与 `Strata` 同构验证 [事实] | **前置条件**：`P0-1` 上线后目标负载解码占比 `>=30%`；单 slot 8 行 `<= -25%` 且 `1` 行与 `8` 行同 tile 逐位一致 |
| **P1-3** | **多会话连续批处理（Rebase [`feature/continuous-batching`][cb-commit] 至 `SWA ring + VMM KV8`）** | `N0` | `c=2..4` 并行子代理聚合吞吐 | `e9226418` 已实现 `SeqSlot + RowTable` 与 `astral batch-check` 逐位等价 [事实]，可将每步 `3.78 GB` 权重读摊薄 `2–3×` [推断] | 仅在出现 `c >= 2` 并发 Agent 负载时启动；`astral batch-check` 0 diff |
| **P2-1** | **`VarLoop (A4)` 混合深度路径：`R17`（`R2` 预填→`R3` 解码）+ 5-tap `varloop-dflash2` + `R=4` 高难档** | `N2` | `A4` 冷预填（`-26.5%`）与高难编程通过率 | [`R17`][r17] 在 `A4` 8K/32K 实测 `KL 0.00187/0.00161`、0 高置信翻转 [事实]；`A4` 模型卡 `PMPP-Hard` `R3 401.8 -> R4 437.2` [事实] | 补测 `A4` 128K/200K `KV8` 下 `R17` 长生成稳定性，以及 5-tap `varloop-dflash2` 接受长度 `>= DSpark +10%` |
| **P2-2** | **`Base / Mini / VarLoop` 循环控制器蒸馏（`C32`）+ 36-visit `R2-DFlash2` 草稿配对** | `N2` | 单流稳态解码延迟与预填计算量（`-25%` visits） | [`LPW07`][lpw07] 768 题证实深教师递归蒸馏 `+4.86 pp`，但 R1 未训控制器且缺 R2 草稿 [事实] | Colab G4 离卡执行：`C32` 在 R2 显著优于 `C22/B0`，配对 R2 草稿后 4090 tok/s 胜 `R3 + DFlash2` `>=15%` |
| **P2-3** | **循环感知专家网格量化（`EXLR8 tr3 bit325/k4` 专家 + `Q8_0` 稠密层混合包）** | `N2` | 突破 `3.78 GB/step` 专家带宽墙与回收 `~2.3 GiB` 显存 | [`ink2_tr3_moe.cuh`][gr8-tr3] 指令集 SM89 原生兼容；`k4` 比官方 NVFP4 `-27.4%` KL，`bit325` 1362 题 `92.80%` [事实] | SM89 单矩阵 `2304×1152` `cnt=1..4` 实测（含 `had128` 与码本解包）净胜 `NVFP4 TC` `>=15%` 才继续 |
| **P3-1** | **超长/并发 KV 储备：`SRFT K3/V2`（无标度 V）+ `LoopKV` 逐 `(loop, layer)` 双平面读取** | `N2` | `c=2..4` 长会话容量或单卡运行 `512K–1M` 原生上下文 | [`arXiv:2611.29092`][arxiv-srft] 验证 Inkling `NoPE + unit-RMS V + 1024 rel_bias` 支持零校准无 scale 2/3-bit V（`lm3` $\Delta\mathrm{PPL}=-0.007$，`1M` KV `~5.2–6.2 GiB`）[事实] | **严格重开门**：单会话 `<=200K` 不做；仅在 `c>=2` 显存不足或立项 `>200K`（`512K–1M`）时启动 |

---

## 一、Inkling 原生循环架构与三套官方权重的本质剖析

### 1.1 物理拓扑与五大循环结构特性

`inkling2_loop` 由 24 个物理层构成（`dim=2304`，GQA `24Q / 8KV`，`head_dim=128`，每层 128 个路由专家 `top-8`、`inter=1152`、无共享专家，`sigmoid` 路由 + `e_score_correction_bias`，`SiTU` 软截断 `gate=4 / up=25`，词表 `201,024` / 有效 `200,058`，输出软截断 `30`），总参数量 `26.4B` [事实]（见[`01_model.md`][ink-model]）。在 `R=3` 下展开为 **48 个逻辑 visits**（`Prelude [0..6) + Core [6..18) × 3 + Coda [18..24)`，`R=1` 激活 `3.4B`、`R=3` 激活 `5.4B`）。

对照引擎实现与语料库循环模型论文（`Huginn`、`Parcae`、`Ouro`、[`BeNice!`][arxiv-benice]、[`Towards Looped Models Done Right`][arxiv-fixedpoint]），Inkling 具备五项决定优化方向的底层特性：

1. **Prelude 重启（Prelude-Restart）与跨遍块残差消息 [事实]**：
   - 与 $h^{(r+1)} = \mathcal{F}_\theta(A h^{(r)} + B e)$ 的尾状态递推模型不同，Inkling 在每个 Core 遍 $r \ge 1$ 起点**将主干状态 `s.cur` 与深度残差池 `blocks` 重置回 Prelude 末输出**（[`inkling.rs:1677-1703`][ink-loop]），上一遍信息仅通过 `loop_msg_query [2304, 4]` 对上一遍的 4 个 block-6 残差块做深度注意力加权，再在 Q、K、V、FFN 四个入口经 rank-64 有符号控制器调制（[`inkling.cu:291-301`][ink-gate]）：
     $$\tilde{x} = \bigl(1 - \tanh(f(x, \text{msg}))\bigr)\odot x + \tanh(g(x, \text{msg}))\odot \text{msg}$$
   - 因 $\tanh \in (-1, 1)$，保留项 $1 - \tanh(f) \in (0, 2)$ 可**大于 1（特征放大）**，增益项 $\tanh(g) \in (-1, 1)$ 可**为负（反相抵消）** [事实]。
2. **第 3 遍的系统性反向纠偏动力学 [事实]**：
   - 4090 实测增量夹角（[`T58 verdict.txt`][t58]，$d_{21} = z^{(2)} - z^{(1)}$，$d_{32} = z^{(3)} - z^{(2)}$）显示：在 `A4`（`VarLoop`）上 **99.7% 的解码步满足 $\cos(d_{21}, d_{32}) < 0$**（整体中位数 `-0.456`，Coda 入口 `cur` 达 **`-0.649`**）；在固定深度 `A1`（`Mini`）上中位数为 `-0.029`（近正交，且外部激活分析一致观察到 `L17 / d2027` 在第 1、2 遍为大正峰、第 3 遍翻转为大负峰，见 [`20261130/loop.md`][res-loop]）。
   - `[推断]` 第 2→3 遍并非沿第 1→2 遍方向继续外推，而是对前两遍展开的表征执行阻尼回拉与符号校准以匹配 Coda 读出预期；这从根源上否定了线性隐藏态外推。
3. **4 路 4-tap 因果短卷积（`shortconv`）按逻辑 visit 独立驻留 [事实]**：
   - 48 个逻辑 visits 各自对 `K (1024) + V (1024) + attn_out (2304) + ffn_out (2304) = 6656` 维通道维护最近 3 个 token 的卷积历史（`48 × 6656 × 3 × 4 B = 3.66 MiB`）。由于没有 RoPE，局部词序高度依赖 `shortconv`；投机解码在轮中遇到 `stop_ids` 或长度截断时，必须精确回滚 `conv` 状态才能保证后续续写的 `N0` 等价。
4. **5:1 局部环与全局注意力混合 + `NoPE` 三大压缩不变量 [事实]**：
   - 每 6 层含 5 个 SWA 层（`W=1024`，`R=3` 共 **40 个 SWA visits**）和 1 个全局层（物理层 `5, 11, 17, 23`，`R=3` 共 **8 个全局 visits**，其中 Core 内 `11, 17` 各重访 3 次）。
   - [`arXiv:2611.29092`][arxiv-srft] 与引擎源码共同验证了 Inkling 区别于 RoPE 模型的三项结构红利：
     1. **无 RoPE、无 K 偏置、Q/K L2 裁剪 + 对数温度 `tau`**：48 visits 的通道偏移脆弱度 $F_{\mathrm{off}} \in [0.18, 0.41] \ll 1.3$ bits，正交旋转后无需通道均值中心化与离线校准；
     2. **无参数单位 RMS V 归一化（`use_value_norm_no_gamma = true`）**：每个 V 头向量严格满足 $\mathrm{rms}(v) \equiv 1$，经任意正交旋转后仍保持单位 RMS，量化 V **可完全省去 scale 存储**；
     3. **宽度 `1024` 的截断学习型相对偏置（`d_rel=16`）+ 动态 Sink**：在 8 个全局 visits 中，对距离 `> 1024` 的远前缀 $[0, N-1024)$，相对位置偏置**恒等于 0**。
5. **单步 `3.78 GB` 的权重带宽硬底线 [事实]**：
   - 主力 `A1` 包（`17.63 GB` = 40 个 NVFP4 专家张量 `11.47 GB` + 154 个 Q8_0 张量 `6.00 GB` + BF16/F32 小张量）在 `R=3` 单 token 解码每步最低读取约 **`3.78 GB`** 权重（[`01_model.md`][ink-model]）。按 RTX 4090 `1,008 GB/s` 标称带宽（实测顺序读上限 `~945 GB/s`），`batch=1` 无投机 `R=3` 的物理极限为 **`249–266 tok/s`**（现 `K25` 1K plain 实测 `151.4 tok/s`）。突破 `200+ tok/s` 只能依靠多行摊薄（投机/合批）、减少有效循环遍数或降低专家每步读取字节。

### 1.2 三套官方 Checkpoint 谱系对比与 4090 现场资产状态

结合官方模型卡、本地静态权重比对（[`static-comparison.json`][base-static]）与 4090 机器（`~/inkling-lab-v3/models/models.lock.json`）只读清点：

| 维度 | [`Inkling-2-Mini-Base`][hf-base] | [`Inkling-2-Mini`][hf-mini]（`A1` GGUF / `A3` 原生） | [`TML-d24-varloop-research`][hf-varloop]（`A4` 原生） |
|---|---|---|---|
| **Revision 与训练阶段** | `b733a3f3`（2026-12-11）；`384->128` 专家剪枝 + `~1T` token 蒸馏恢复后的**预训练基座** [事实] | `5703cc20` / GGUF `c9d0283`；1M 扩窗 + SFT/RL 后训练的**固定 `R=3` 助手模型** [事实] | `91a57fe2`（与 `2DSD` `657b53b` 权重 LFS oid 逐一相同）；`R=1..5` 按 `1:2:6:2:1` 采样中训练 + `R=3` 后训练 [事实] |
| **`is_varloop` 与最大上下文** | `false`（固定 `num_loop_passes=3`），`524,288`（512K）[事实] | `false`（固定 `num_loop_passes=3`），`1,048,576`（1M）[事实] | `true`（支持运行期 `R=1..5`），`1,048,576`（1M）[事实] |
| **对话模板 / EOS / 草稿资产** | **无 `chat_template.jinja`**，**无 `mtp.safetensors`**，`eos=199999` [事实] | 含模板 + `mtp.safetensors`（635.8 MB），`eos=200006`；配套 `A5` DFlash2（990 MB）/ DSpark [事实] | 含模板 + `mtp.safetensors`（仅 `R=3` 有效）；`2DSD` 开源配套 5-tap `varloop-dflash2 / dspark` [事实] |
| **与 `Mini` 控制器静态差异** | 144 个控制器矩阵相对 Frobenius 差中位数 **`54.95%`**（`forget 61.83%`、`gain 57.08%`、`down 46.86%`）；router bias 0% 同字节 [事实] | 基准（`0%`） | 与 `Mini` 控制器中位差异 `33.24%`（与 `Base` 差异 `60.27%`）[事实] |
| **降遍行为与官方 Coding 指标** | 未经多遍采样训练，`R<3` 退化幅度 `G(B)` `[待验证]` | 直接切 `R=2` 时 `c512` PPL `3.536 -> 6.380`（`KL=0.596`）；`DeepSWE v1.1 = 48.2%`，`PMPP-Hard = 455.8` [事实] | `c512` PPL `R1..R5`: `3.667 / 3.626 / 3.563 / 3.552 / 3.543`；**Agentic Coding 随遍数跃迁巨大**：`DeepSWE` `0.7% (R1) -> 28.3% (R2) -> 47.4% (R3)`；`PMPP-Hard` `49.5 -> 315.3 -> 401.8 -> 437.2 (R4)` [事实] |
| **4090 本地落盘状态** | **未下载** [事实] | `A1` GGUF（17.63 GB）就绪；`A3` 仅存配置与 `mtp.safetensors`，无 19.53 GB 主权重 [事实] | `A4` 完整 19.53 GB `model-00001-of-00001.safetensors` + `mtp.safetensors` 就绪 [事实] |

**关键结论 [推断]**：
- `Base` 到 `Mini` 高达 `54.95%` 的控制器权重重塑（尤其 `forget / gain` 接近 `60%`）说明长链推理 SFT/RL 深度改写了跨遍门控策略；[`Base` 探索方案][base-plan] 的核心价值是在离卡环境（Colab G4）测出 `G(M) - G(B)` 并验证控制器蒸馏，而不应把无对话模板、无草稿头的 `Base` 直接用于 4090 服务对比。
- `A4` 在 `c512` 上 `R=1` 到 `R=3` 的 PPL 仅差 `2.8%`，但在 `DeepSWE v1.1` 上差 **`46.7 pp`**（`R=2` 仍差 `19.1 pp`）。**所有循环降遍、早退或跨遍 KV 近似严禁仅凭 PPL / 短文本 KL 宣称“无损”，必须通过代码/Agent 任务级验收。**

---

## 二、引擎现状审计与已证伪边界

### 2.1 当前 `inkling-4090-engine @ 45822e93` 在 RTX 4090 上的实测水位

按严格分离的分母列出已合入主干（含 `K22-A3 / K24 / K25 / T54 / T55d / T59`）的实测基线 [事实]：

1. **单请求冷预填（`A1` + `KV8` @ `>128K`，`tmax=2048`，回执 [`a3s1 report.txt`][k22a3] & [`prof report.txt`][k22prof]）**：
   - `32,768` tok：**`4.224 s`**（`7,758 tok/s`）；`130,944` tok（KV8）：**`19.224 s`**（`6,812 tok/s`）；`200,704` tok（KV8）：**`32.583 s`**（`6,160 tok/s`）。
   - 分算子内核时间占比（`32K / 131K / 205K`）：NVFP4 专家 GEMM **`36.1% / 31.1% / 27.7%`**；全局 KV8 注意力（`K22-A3 + N3L f16acc`，已达 **`199 TFLOP/s`**）**`10.2% / 21.9% / 30.0%`**；Q8_0 稠密投影 **`21.4% / 18.9% / 17.0%`**；SWA 局部注意力 **`10.5% / 9.3% / 8.5%`**；Router/Group/Combine **`7.6% / 6.7% / 6.0%`**。
2. **单流稳态解码与投机验证（`A1` + `A5` DFlash2 `k=7`，回执 [`07_tasks.md`][tasks] & [`T53`][t53-1k]）**：
   - `plain`（`ntok=1`，含 `K25 nvfp4_items1`）：1K **`151.4 tok/s`**（`6.60 ms/tok`）。
   - `Greedy + DFlash2`：1K–32K **`~210–217 tok/s`**；200K KV8 **`192.5 tok/s`**（64-tok）/ **`181.0 tok/s`**（256-tok），`pos >= 32,768` 已启用 `T55d chance (tau=0.65)` 动态限窗（`+6.45%`）。
   - `Sampled (T=1.0, top_p=0.95) + DFlash2`：已启用 `T54 C1K (rho=0.75)` 共享 Philox-Gumbel 噪声耦合（`+7.14%`，保同 seed `N0`）。
   - **Verify 单轮内核构成**：1K 下 `astral_gemm_nvfp4_items` 占 **`37.9%`**，`q8_multi_t` 占 **`28.5%`**，DFlash2 草稿整网 `<9%`（其中 draft head 仅 `3.30%–3.80%`）；64K–200K 下 `attn_split_kv8_g8r4` 升至 **`25%–38%`**（[`kern_65536.txt`][t53-64k]）。
3. **200K 满配显存账本（`cap=205,824` KV8 + DFlash2，`tmax=2048`）**：
   - 常驻峰值 **`23,040 MiB / 24,564 MiB`**（权重 `17.63 GB` + 8 个全局 visits KV8 `3.223 GiB` [`16.5 KiB/tok`] + 40 个 SWA 3072 行环 `480 MiB` + DFlash2 `~990 MB` + `3.66 MiB` `conv` + Scratch / CUDA Graph）。

### 2.2 已在 4090 证伪或触顶的禁区清单

以下方向已有明确负结果回执 [事实]，未满足右侧唯一重开条件前不再重复立项：

| 已证伪 / 触顶项 | 4090 实测证据与根因 | 唯一重开条件 |
|---|---|---|
| **`T58` `LoopCD-Hidden` 外推 & 余弦/Margin 早退** | `A4` 99.7% 步 $\cos(d_{21}, d_{32}) < 0$，$w>0$ 单调恶化 KL；margin 早退 `1.596` 遍时失配 `1.03%` 未过双门，且无草稿 `R=2 plain (184.5)` 慢于 `R=3 + DSpark (200.2)`（[`T58`][t58]） | 永不重开 `LoopCD`；早退除非同时具备混合深度草稿器且通过代码任务门 |
| **`R17` 在固定深度 `A1 (Mini)` 上降遍预填** | `A1` `R=2` 预填切 `R=3` 解码在 8K/32K `KL = 0.028~0.064`，出现 `8–22` 个高置信翻转（`NO_GO`，[`R17`][r17]） | **仅限 `A4 (VarLoop)` 或经多遍曝光微调后的 `N2` 权重**（`A4` 已通过 8K/32K KL 门） |
| **`R4` / 免训练跨遍 KV 共享求单流提速** | 不减少 48 visits 的 Q、专家与注意力计算次数，单流提速为 `0%`；`MELT / LoopKV / KV Replay` 一致证明免训练全遍共享在长生成上崩盘（[`20261201/review.md`][rev-1201]） | 仅在显存受限（`c>=2` 或 `>200K`）且采用 `LoopKV` 部分末遍 cell 共享或 `BeNice!` 训练（固定窗口 $W \ge 8$）时重开 |
| **`T62 (G8-01)` 预填跳过 DFlash2 `store_ctx`** | `T53` 实测 `store_ctx` 仅占预填 `0.60%–0.65%`（200K 仅 `0.07%`），低于 3% 门 | 时间方向停止；仅在需裁剪 `G8-02` 临时缓冲（省 `132 MiB`）填补显存缺口时考虑 |
| **`T26 / T57 (G8-04)` 2/4-bit 草稿头与 Shortlist** | DFlash2/DSpark 草稿 head 仅占单轮 `3.30%–4.77% < 5%`；32K 静态 shortlist 最差样本覆盖率 `84.4%`（[`20261130/spec.md`][spec]） | 除非更换为 head 占比 `>=8%` 的新草稿结构，否则停止 |
| **`T28` 64-tok 块稀疏 / `Quest` 跳页** | Oracle 1/8 预算仍丢 `11%` 注意力质量；[`LoopKV`][arxiv-loopkv] 证明跳页误差在循环各遍间呈 `1.8×` 超线性复利放大 | 放弃硬跳页；长文减读改走 `LoopKV` 高低 2-bit 双平面 V |
| **`T30` 条件图 `WHILE` / `K23` 细碎融合 / 全图 Megakernel** | 步间主机开销仅 `22.4 µs (0.3%)`，图内间隙 `38.6–47 µs (0.5%)`；`mix/ctrl/rms` 融合上限 `1.5%–2% < 3%`；SM89 无 PDL | 维持 `DEFERRED` |
| **`K12` Q8 `T=1..8` 统一 TC / `K22-N1` 朴素动态 INT8 预填 / `K22-N2` 无切分 `f16acc`** | `K12` 慢于 `dp4a`；`K22-N1` 动态 INT8 在 3 遍循环下 `num-3` 最大 KL 超标 `2.04–2.81×`（`G2 FAIL`）；无切分 `f16acc` 溢出 `2.04×` | `INT8` 预填仅在引入 `LoopQuant` 离线跨遍激活 clipping/scale 校准压住 `num-3` KL 后重测 |

---

## 三、引擎与服务架构深度优化路线（`N0 / N1`：不改模型权重）

### 3.1 【P0-1 / `N0`】服务层状态化改造与 `qwen4engine` 核心能力回迁

对多轮代码编辑与 Agent 负载而言，消除跨轮重复预填与思考截断失败的端到端收益远超任何底层微内核调优。

1. **源码缺口 [事实]**：
   - Qwen4 服务线程（[`qwen4engine.rs:42-120`][q4-engine]）已完备实现 `PrefixCache`（`Q4-18`）、设备 `Park` 与异步 `HostTier` 换出（`Q4-23/24`）、基于已知前缀哈希 `KNOWN` 的预填块间 `should_yield` 让步（`Q4-25`）、跨会话系统/工具前缀池 `PREFIX_POOL`（`Q4-26`）及服务端思考预算强制闭合（[`qwen4engine.rs:1272-1337`][q4-force]）。
   - Inkling 服务线程（[`engine.rs:536-584`][ink-engine-job]）仍停留在无状态原型：每次 `run_job` 先调 `s.reset()?`，结束发 `cached: 0`。在 [`T60 R01`][t60-r01] 的 8 题 Pi 基线中，20/20 个跨轮跟进请求全部从 0 重预填，且 **7/8 道题因打满 `max_tokens=1024` 停在未闭合的思考或半截工具参数上而判败**。
2. **Inkling 专属的“投机轮中 `EOS` 过度提交”陷阱与精确 `N0` 解法 [事实 + 推断]**：
   - **代码级状态不变量**：在 [`inkling.rs:1281-1301`][ink-spec-graph] 与 [`engine.rs:568-578`][ink-engine-job] 中，一次 `spec_next()` 的 CUDA Graph 顺序执行 `forward -> accept -> conv_commit -> store_ctx -> draft`，将本轮接受的全部 `m` 个 token 提交进 `s.pos`、48 visits 的 `s.conv`（`3.66 MiB`）、KV 缓存和下一轮草稿环，随后宿主才在 `for t in r` 循环中检查 `stop_ids` 与 `max_tokens`。一旦 `stop_ids`（如 `<|im_end|>`）出现在轮中第 $j < m$ 个位置，$j$ 之后的尾随接受 token **已覆盖了 48 路 `s.conv` 的 3-tap 滑动状态与草稿锚点**。此外 `Session::reset` 默认不清草稿环（[`20261201/review.md §8.4`][rev-1201]），漏同步会读到脏环旧行。
   - **`N0` 修复设计**：
     - 每轮投机在 `conv_commit` 前将 `s.conv`（`3.66 MiB`）设备内异步备份至 `s.conv_prev`（4090 D2D 带宽下仅需 **`~3.6 µs`**，占单轮 `< 0.04%`），并确保 SWA 环长 `>= 1024 + 8` 不覆盖窗口左边界；
     - 当宿主在轮中第 $j$ 个 token 触发 `stop_ids` 或 `max_tokens` 时，将 `s.pos` 回退至精确保留边界，从 `s.conv_prev` 恢复并仅对保留前缀重放一次 `conv_commit`，同时将该会话的草稿状态置为“待重锚定”（下次命中前缀续写时用末个保留 token 重跑一次单行草稿播种）。
3. **四项联动收益账本 [推断]**：
   - **极轻量的双层会话停放**：因 40 个 SWA visits 有界，一条 `32K` 上下文的 Inkling 会话全状态仅为 `160 MiB`（`40×1024` SWA F16）+ `3.66 MiB`（`conv`）+ `528 MiB`（`32K × 16.5 KiB` 全局 KV8）= **`692 MiB`**。PCIe 4.0 x16 异步换入/换出 pinned 主机内存仅需 **`30–60 ms`**，相比 `4.22 s` 的 32K 冷预填提速 **70× 以上**。
   - **[`vmm.rs`][vmm] `VirtualRange` 按需物理页映射**：将 8 个全局 KV8 迁至 `VirtualRange`（2 MiB 物理粒度，虚拟地址恒定不破坏 CUDA Graph），短中会话时可空出 `2.0–2.7 GiB` 显存供设备侧 `Park` 同时驻留多条主/子代理会话。
   - **`thinking_budget` 闭合 + `should_yield`**：直接消除 `T60 R01` 7/8 题思考超限失分，并防止后台长预填阻塞前台交互请求。

### 3.2 【P0-2 / `N0` 或 `N1`】投机 Verify 热路径的 NVFP4 多行专家内核升级

1. **源码缺口 [事实]**：
   - [`T53 kern_1000.txt`][t53-1k] 实测 1K 投机轮中 `astral_gemm_nvfp4_items` 独占 **`37.9%`** 耗时。
   - [`inkling.rs:2438`][ink-items1] 限定 `K25`（`astral_gemm_nvfp4_items1`，6 warps、56 寄存器、单波满驻留）**仅在 `ntok == 1` 时调用**。投机验证轮（`ntok = 2..8`，每层 `16..64` 次路由落入 128 个专家，活跃专家约 `35–52` 个，绝大多数专家命中行数 `cnt` 为 `1..4`）全部回退到旧版 8 行 SIMT `astral_gemm_nvfp4_items`（80 寄存器、50% warp 驻留 / 1.5 waves）。
2. **仓库内现成机制迁移 [事实 + 待验证]**：
   - Qwen4 主线已在 [`gemv.cu:1410-1486`][gemv-tc] 实现 SM89 `gemv_nvfp4_tc`：单条 `prmt` 将 E2M1 解包至 FP16 并驱动 `mma.sync.aligned.m16n8k16`，单矩阵实测带宽达 `970 GB/s` 级，且具备多行输入共用单次权重/scale 读取的分组寄存器缓存结构。
   - `m16n8k16` 的 `K=16` 与 NVFP4 的 group-16 scale 边界一一对齐（[`20261130/kernels.md §(b)`][res-kernels]）。针对 `items` 中 `cnt <= 4` 的专家分派 `k16` Tensor Core / 多行寄存器复用路径（保持虚拟 lane 缩放顺序可争 `N0`；或让 `ntok=1` 与 `ntok=2..8` 统一走同一 `k16` 归约以守住 `T45 decode ≡ verify` 合同，按 `N1` 过 `V4` 门），直接攻击投机轮 `37.9%` 的最大耗时块。

### 3.3 【P1-1 / `N1`】只读 `1024` SWA 环解锁 `K22-T (tmax=4096)` 长预填提速

- **实测卡点 [事实]**：[`K22-T`][k22t] 将预填块 `tmax` 从 `2048` 翻倍至 `4096` 后，32K / 131K / 205K 冷预填实测稳定缩短 **`-6.79% / -5.70% / -5.04%`**，唯一阻碍是 200K 峰值显存 `23,808 MiB` 超出 `23,500 MiB` 红线 `308 MiB`。原因是 40 个 SWA visits 各分配了 `1024 + tmax` 行环，`tmax=4096` 时占 **`800 MiB`**（比 `tmax=2048` 的 `480 MiB` 多占 `320 MiB`）。
- **零算力代价解耦 [推断 + 待验证]**：跨块持久保留只需每个 SWA visit 最后 `1,024` 行（40 visits 共 **`160 MiB`**）；块内前序行仅在当前 visit 一次注意力调用内有效，40 个 SWA visits 完全可以共用 `Scratch` 中**唯一一份** `tmax=4096` 临时 K/V 缓冲（仅 **`16 MiB`**）。SWA 总占用从 `800 MiB` 降至 `176 MiB`（**净省 `624 MiB`**，比现行 `main` 也净省 `304 MiB`），无需将 embedding 迁往主机即可将 `tmax=4096` 压入 `~23,184 MiB < 23,500 MiB`（因分块边界变化改变微弱浮点归约，按 `N1` 补跑 `G2 / V4` 门）。

### 3.4 【P1-2 & P1-3】长文 Verify 转置 MMA 注意力与多流连续批处理

- **`K18-TC`（`3Q × R` `e4m3->f16` `m16n8k16` split-KV verify 注意力，`N1`）**：在 64K–200K 投机轮中全局 KV8 注意力占 `25%–38%`，且 8 行 verify 中计算约占 `70%`。参照 [`kern-inkling-2mini`][kern-hist] `#9/#15` 与 `Strata` 实现，1 个 KV head 捆绑 `3 Q heads × R rows` 走 SM89 `f16 m16n8k16`（`R=1` 与 `R=8` 走同一 tile 保持 `T45`）。**仅在 `P0-1` 上线使长会话解码占比 `>=30%` 后启动。**
- **多会话连续批处理（Rebase [`feature/continuous-batching`][cb-commit]，`N0`）**：仓库远端提交 `e9226418` 已具备 `SeqSlot`、`RowTable (slot, pos)`、确定性打包预填与 `astral batch-check` 逐位一致性校验 [事实]。在需要 `c=2..4` 个并行子代理同时工作时，将其 rebase 到 `1024 SWA ring + VMM KV8` 上可把每步 `3.78 GB` 权重读取在多流间直接摊薄 `2–3×` [推断]。

---

## 四、原生循环模型与算法协同演进（`N2`：结合语料库前沿论文与三套官方权重）

### 4.1 `VarLoop (A4)` 的原生混合深度红利：`R17` 生产化与 `R=4` 测试时深度扩展

[`Towards Looped Models Done Right`][arxiv-fixedpoint]（§3, §5.5）与 [`BeNice!`][arxiv-benice]（§3.1）证明：经过多深度分布训练的循环模型，其浅遍 KV 与残差已对齐终端读出流形，天然支持**“浅遍预填 + 深遍解码”**；固定深度全 BPTT 模型则不具备该性质。4090 上的 [`R17` 实测回执][r17] 完美验证了这一分界：`A1` 失败，而 `A4` 以 **`R=2` 预填 + 状态复制填充至 `R=3` 解码**在 8K/32K 测得 `KL = 0.00187 / 0.00161`（等同 chunk 舍入噪声，高置信翻转 `0`），冷预填直降 **`-26.5%`** [事实]。

围绕 4090 已落盘的 `A4` safetensors，可构建独立身份的 `A4` 弹性推理链 `[待验证]`：
1. 导出与 `A1` 同布局的 `A4` NVFP4 专家 + Q8_0 稠密层权重包，补测 128K/200K `KV8` 下 `R17` 的长生成稳定性；
2. 扩展 [`dflash2.rs`][dflash2-src] 支持 [`2DSD`][two-dsd] 已开源的 `2dsd-inkling-2-mini-varloop-dflash2-drafter`（5-tap 展开 visits `[2, 31, 36, 41, 46]`，全注意力草稿 KV）；
3. 支持按请求难度动态切换深度：常规请求走 **`R17`（`R=2` 预填 `-26.5%`）+ `R=3` DFlash2 解码**；疑难 CUDA/系统编程请求一键切 **`R=4 + 同一 varloop-dflash2 草稿`**（`2DSD` 已验证同一 `R=3` 草稿无需重训可直接无损服务 `R=4, 5`；`A4` 官方模型卡 `PMPP-Hard` 从 `R=3` 的 `401.8` 升至 `R=4` 的 **`437.2`**）。

### 4.2 基于 `Inkling-2-Mini-Base` 的循环控制器蒸馏：从 `LPW07` 到 `R=2 + R2-DFlash2`

1. **`LPW07` 的证据边界 [事实]**：[`LPW07`][lpw07]（768 题 × 3 种子）已证实 `R=3` 教师蒸馏 `R=1` 学生 Q/O LoRA（`1.03M` 参数，`W31`）在 `R=3` 评测下胜 `S11` **`+4.86 pp`**（胜 `B0` `+4.56 pp`），在 `R=1` 下胜 `S11` **`+3.34 pp`**。但：① `R=1` 学生完全未训练 $r \ge 1$ 的 **144 个循环控制器（`57.2M` 参数）**；② [`Learning from Recurrence`][arxiv-lpw]（Table 4 / Table 12）指出无每遍显式输入注入的架构上多遍训练与后遍替换才是收益主力；③ 算术上裸 `R=2 plain`（`~185–201 tok/s`）慢于 `R=3 + DFlash2`（`210+ tok/s`），且 [`inkling.rs:1095`][ink-taps] 要求 `taps[3] == n_slots`，现有 48-visit 草稿不能在 `R=2`（36 visits）运行。
2. **离卡（Colab G4）闭环方案 [推断 + 待验证]**：
   - 按 [`COLAB_G4.md`][base-colab] 先跑 `Base / Mini / VarLoop` 三模型在 `R=1, 2, 3` 的退化差 `G(M) - G(B)` 与 $\cos(d_{21}, d_{32})$ 探针，剥离预训练固化与后训练控制器极化（`54.95%` 漂移）的贡献；
   - 解冻 **144 个循环控制器（`57.2M`）+ Core Q/O LoRA（`1.03M`）**，用 `R=3` 贪心轨迹训练 **`R=2` 学生（`C32` 对照 `C22`）**；
   - 若 `C32` 在 `R=2` 上通过 768 题非劣门，将 DFlash2 草稿器的 4 个 tap 重映射至 36 visits（如 `[5, 17, 29, 36]`）做轻量级草稿对齐微调——**只有 `R=2 主干 + R2-DFlash2 草稿`（预填 `-25%`、稳态解码预期 `260–290 tok/s`）才能在质量与速度上双向超越 `R=3 + DFlash2`**。

### 4.3 循环感知权重量化：`EXLR8 tr3` 与 `LoopQuant` 跨遍激活校准

1. **`EXLR8 tr3` 在 SM89 上的指令兼容性核实 [事实 + 推断]**：
   - 核读 [`gr8/engine/kernels/ink2_tr3_moe.cuh:31-160`][gr8-tr3] 与 [`exlr8/FORMAT.md`][exlr8-fmt] 确认：`gr8` 绑定 `sm_120a` 的部分仅为其非专家层的 Blackwell `MXFP8 block_scale`；其路由专家网格量化内核 `ink2_tr3_moe.cuh` 使用的 `LaneDec` 洗牌、`cb_pmcgx / cb_mcg2 / cb_mul1x2`（`lop3 + __byte_perm + __dp4a`）、`cvt.rn.satfinite.e4m3x2.f16x2`、`mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32` 与 warp 内 `had128` 蝴蝶变换 **全部是 RTX 4090（`sm_89`）原生支持指令**。
   - [`gr8/docs/INKLING.md`][gr8-doc] 评测显示：`k4`（4-bit）在 81,920 token 上比官方 NVFP4 **降低 `-27.4%` KL**（`0.01046` vs `0.01441`），1,362 题与官方 W4A4 统计打平；`bit325`（3.25-bit）1,362 题达 `92.80%`（代码/数学逼平 4-bit）；`bit225` 将 768 个高位宽 `K3` 专家优先分配给重访 3 次的 Loop Core，比纯 `k2` 降 `-21.3%` KL。
   - **混合包方案与证伪门**：保留现有 `Q8_0` 稠密层（`6.00 GB`），仅将路由专家替换为 `EXLR8 bit325`，总权重可从 `17.63 GB` 降至 `~15.3 GB`（单步专家字节降 `~19%`，回收 `~2.3 GiB` 显存）。但因 `tr3` 每 tile 增加了码本运算、`e4m3` 舍入与 `had128` ALU 开销，**必须先在 4090 上做单层 `2304×1152` `cnt=1..4` `kbench` 微基准，实测净耗时优于 `NVFP4 TC` `>=15%` 才推进整包转换**。
2. **`LoopQuant` 对 `INT8` 预填漂移的对症修复 [推断 + 待验证]**：
   - [`LoopQuant`][arxiv-loopquant] 指出同一共享层在不同循环遍面临动态范围与异常通道漂移，单遍静态/局部动态量化会引入跨遍轨迹累积误差 $\boldsymbol{\epsilon}_t^{\mathrm{traj}}$。这恰解释了为何 `K22-N1`（利用 4090 未被砍半的 `660.6 TOPS` INT8 Tensor Core，峰值是 `165.2 TFLOP/s` FP16-FP32acc 的 4 倍）在 3 遍循环下因 `num-3` 最大 KL 超标 `2.04–2.81×` 未过 `G2`。若后续仍需压榨冷预填极限，可借鉴 `LoopQuant LCTC` 仅离线校准 per-pass 轻量级激活 clipping/scale 参数以压制跨遍漂移。

### 4.4 二维投机解码（`2DSD`）与超长/并发原生 KV 压缩储备（`SRFT` + `LoopKV`）

1. **`2DSD` 的 4090 准入门 [事实 + 推断]**：
   - [`2DSD`][two-dsd] 在 H100 上对 `A4 (R=3)` 的 `3.71×` 是相对官方无投机 AR，相对同表 `AR + MTP (2.77×)` 比值约 `1.34×`，且无同引擎一维 `DFlash-2` 对照行 [事实]。在 4090 上它仅适用于 `A4`，不支持跨遍 KV 共享，需额外驻留 2 份 early-coda 全局 KV（200K 下 `+0.787 GiB`）并承受多分支专家并集膨胀。维持**先基于 `T32` 轨迹做零 GPU CPU 成本模型推演，模拟净吞吐 `> 230.2 tok/s`（`200.2 × 1.15`）才进原型**。
2. **面向 `c=2..4` 并发或 `512K–1M` 上下文的 Inkling 原生 KV 储备 [事实 + 推断]**：
   - 单会话 `<= 200K` 下 `KV8`（`3.223 GiB`）已满足需求，**不插队**。
   - 一旦开启 `c=2..4` 长会话并发，或挑战单张 24 GB 4090 运行 Inkling 原生 **`512K–1,048,576`（1M）上下文**（1M 下 `KV8` 需 `16.1 GiB` 必 OOM），应优先采用契合 Inkling 三大结构不变量的 **[`SRFT K3/V2` 或 `SRFT lm3`][arxiv-srft] + [`LoopKV`][arxiv-loopkv]**：
     - 利用全局层 `rel_bias` 在距离 `> 1024` 恒为 0 的性质，将近窗 `[N-1024, N)` + 动态 Sink 保持精确 F16/KV8（8 visits 仅 `16–32 MiB`），远前缀 `[0, N-1024)` 经正交旋转后量化并通过精确双路 `log-sum-exp` 合并；
     - 利用 `use_value_norm_no_gamma=true`（$\mathrm{rms}(v)\equiv 1$）实现 **V 零 scale 存储**（`SRFT lm3` `3.0625 bits` 在 WikiText-2 上 $\Delta\mathrm{PPL}=-0.0071$，`SRFT K3/V2` `2.5625 bits` 将 **1M 上下文 8 个全局 visits KV 压至 `5.18 GiB`、200K 压至 `1.04 GiB`**；上卡前须补齐 `>32K` RULER/代码检索门）；
     - 结合 `LoopKV` 对 8 个全局 `(loop, layer)` cells 做独立 KL 敏感度配比，并将 4-bit V 拆为高低两个 2-bit 平面、各遍仅对注意力权重 $\ge 2^{-14}\max$ 的重要 token 读低 2-bit 平面，避免跳页误差跨遍复利放大。

---

## 五、分阶段验证与落地路线图

结合 4090 当前正运行其他实验任务的现场约束，按**“本地代码与离卡实验先行、4090 空闲窗口集中过门”**分三阶段推进：

1. **阶段一：本地代码准备 + Colab G4 离卡循环实验（不占 4090 GPU）**
   - **本地引擎侧**：实现 `P0-1`（[`engine.rs`][ink-engine-job] 跨轮 `PrefixCache`、`3.66 MiB` `conv_prev` 轮中 `EOS` 精确回滚、[`vmm.rs`][vmm] 全局 KV8 按需物理映射、`Park + HostTier` 会话换出、`thinking_budget` 收口与 `should_yield`）及 `P1-1`（只读 `1024` SWA 环 + 单份 `16 MiB` 共享 `tmax=4096` 临时缓冲），完成脏草稿环与截断续写单元测试。
   - **Colab G4 离卡侧**：按 [`COLAB_G4.md`][base-colab] 跑完 `Base / Mini / VarLoop` 的 `R=1, 2, 3` 退化差 `G(M) - G(B)` 与 $\cos(d_{21}, d_{32})$ 诊断，启动 `C32`（解冻 144 个控制器 + Core Q/O LoRA，`R3 -> R2`）对照 `C22` 的蒸馏验证（`P2-2`）。
2. **阶段二：4090 空闲窗口 `N0 / N1` 集中兑现**
   - 验证 `P0-1`“跨轮续写 vs 全量重预填”逐 token bit-exact 一致性，重跑 `T60` Pi 8 题基准验收跨轮预填消除率、完成题数（解决 7/8 截断）与每成功任务总墙钟 `T`；
   - 采集 DFlash2 `ntok=2..8` 每专家 `cnt` 直方图，在 `kbench` 验证 `P0-2`（`gemv_nvfp4_tc` 多行 `cnt=1..4`），算子净胜 `>=15%` 后合入并过 `T45 / V4` 门；
   - 验证 `P1-1`（只读 `1024` SWA 环 + `tmax=4096`）在 200K KV8 + DFlash2 下峰值 `< 23,500 MiB`，过 `G2 / V4` 门收下 `-5.0% ~ -6.8%` 长预填提速。
3. **阶段三：按业务目标择机开启 `N2` 模型与并发扩展（独立身份）**
   - 需多深度弹性与 `-26.5%` 预填加速：导出 `A4` NVFP4/Q8 包，落地 `R17` + 5-tap `varloop-dflash2` 与 `R=4` 高难档（`P2-1`）；
   - 若 Colab G4 `C32` `R=2` 质量过门：微调 36-visit `R2-DFlash2` 草稿并在 4090 与 `R=3 + DFlash2` 做同题墙钟对比（`P2-2`）；
   - 需突破单步带宽墙或支撑 `c=2..4` / `512K–1M` 上下文：先跑 SM89 `EXLR8 tr3` 单矩阵 micro-bench（`P2-3`），再按并发或上下文缺口启用 `RowTable` 连续批处理（`P1-3`）或 `SRFT K3/V2 + LoopKV`（`P3-1`）。

[engine-repo]: https://github.com/lkyprogramer/inkling-4090-engine/tree/45822e93a88840836e6d11f1c495e8bad0ad3269
[cb-commit]: https://github.com/lkyprogramer/inkling-4090-engine/commit/e922641816f5cce4b0f1603c9937362674f3e600
[ink-loop]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/inkling.rs#L1677-L1703
[ink-spec-graph]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/inkling.rs#L1281-L1301
[ink-taps]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/inkling.rs#L1095
[ink-items1]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/inkling.rs#L2438
[dflash2-src]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/model/src/dflash2.rs
[ink-gate]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels-src/cu/inkling.cu#L291-L301
[gemv-tc]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/kernels-src/cu/gemv.cu#L1410-L1486
[ink-engine-job]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/engine.rs#L518-L584
[q4-engine]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L42-L120
[q4-force]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/api/src/qwen4engine.rs#L1272-L1337
[vmm]: https://github.com/lkyprogramer/inkling-4090-engine/blob/45822e93a88840836e6d11f1c495e8bad0ad3269/crates/gpu/src/vmm.rs#L27-L108
[raschka-review]: ../qwen4/Qwen4_Inkling_4090_Raschka_Review_20261220/README.md
[base-plan]: Inkling_2_Mini_Base_Exploration_20261212/README.md
[base-colab]: Inkling_2_Mini_Base_Exploration_20261212/COLAB_G4.md
[base-static]: Inkling_2_Mini_Base_Exploration_20261212/static-comparison.json
[corpus]: ../../ledger/research/corpus/README.md
[ink-model]: ../../ledger/docs/01_model.md
[tasks]: ../../ledger/docs/07_tasks.md
[res-loop]: ../../ledger/research/20261130/loop.md
[spec]: ../../ledger/research/20261130/spec.md
[res-kernels]: ../../ledger/research/20261130/kernels.md
[rev-1201]: ../../ledger/research/20261201/review.md
[t58]: ../../ledger/tools/t58/results/20261204T062834Z/verdict.txt
[r17]: ../../ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt
[k22a3]: ../../ledger/tools/k22/results/a3s1_20261204T145822Z/report.txt
[k22t]: ../../ledger/tools/k22/results/ts0_20261205T005625Z/report.txt
[k22prof]: ../../ledger/tools/k22/results/prof_20261204T090141Z/report.txt
[lpw07]: ../../ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt
[t53-1k]: ../../ledger/tools/t53/results/kern_1000.txt
[t53-64k]: ../../ledger/tools/t53/results/kern_65536.txt
[t60-r01]: ../../ledger/tools/t60/results/r01_20261201.md
[hf-base]: https://huggingface.co/thinkingmachines/Inkling-2-Mini-Base
[hf-mini]: https://huggingface.co/thinkingmachines/Inkling-2-Mini
[hf-varloop]: https://huggingface.co/thinkingmachines/TML-d24-varloop-research
[gr8-doc]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/docs/INKLING.md
[gr8-tr3]: https://github.com/kindlingai/gr8/blob/8a6c3df7b539910335c14ff77de295faa6b0e39c/engine/kernels/ink2_tr3_moe.cuh
[exlr8-fmt]: https://github.com/kindlingai/exlr8/blob/4376bd61769ec81e21a630d91e00d673af5bb6ee/FORMAT.md
[two-dsd]: https://github.com/SqueezeAILab/2DSD/blob/235daccf8ead396d6cb88238ad41793cac4b9d8b/README.md
[kern-hist]: https://github.com/pegainfer-project/kern-inkling-2mini/blob/959c4cad320df3cfad6306e6c7fa2e7785652a3f/results/optimization-history.md
[arxiv-srft]: https://arxiv.org/abs/2611.29092
[arxiv-loopkv]: https://arxiv.org/abs/2611.04137
[arxiv-loopquant]: https://arxiv.org/abs/2610.16368
[arxiv-benice]: https://arxiv.org/abs/2610.31633
[arxiv-fixedpoint]: https://arxiv.org/abs/2610.06833
[arxiv-lpw]: https://arxiv.org/abs/2611.33468
