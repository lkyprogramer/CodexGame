# Qwen4 IQ 预填能否省去 `qa.h` 和 `qx.h`

2026-12-27 · [探索路线第 11 项⑤](README.md#r11) · [原评审 E3](../Inkling-4090-Engine-Code-Review-20261226.md) · 单张 RTX 4090 · **方案，尚未实施或测速**

**[推断] 先验证 `qa.h`，再决定是否动 `qx.h`。** 前者由 SwiGLU 产生，只有路由专家的 down 投影读取这组激活，在满块估算中占可省写入的三分之二。后者还涉及 HC Mix、gate/up 和共享专家。两者都要保持 INT8 激活、每 32 个值的 FP32 尺度、算术顺序和输出逐位不变。目标是缩短冷预填，常用的 1–8 行解码和投机验证作为回归对照。

[借鉴范围](#scope) · [资格检查](#eligibility) · [先做 qa](#qa) · [再做 qx](#qx) · [收益估算](#budget) · [验证与止损](#validation)

<a id="scope"></a>

## 1　从上游借鉴什么

[事实] [llama.cpp #35985](https://github.com/ggml-org/llama.cpp/pull/35985) 的[评估版本 9e157db6](https://github.com/ggml-org/llama.cpp/commit/9e157db673ab3f431245599e1f89ade5b10ef0ae)只改 x86 CPU。直接矩阵乘路径允许 NVFP4/MXFP4 权重消费浮点激活，省去中间 Q8_0 转换。MoE 等仍需 Q8_0 的点积路径单独优化。作者在 Ryzen 9 7950X3D 上测的是 CPU 算子。现场 Xeon Silver 4216 有 AVX-512F/BW 和 VNNI，缺 BF16 和 VBMI。无 BF16 时单列走点积，多列可走 FP32 FMA。作者的吞吐提升不能外推到 SM89。

[事实] 12 月 27 日只读采样时，占卡的 ABBA 基线二进制哈希匹配 [P1 的 457c46a7…](../../../ledger/tools/q4/results/q4_p1_20261226/inputs.txt)，对应 [a997255](../../../ledger/tools/q4/results/q4_p1_20261226/receipt.json)。生产目录仍为 [52f00d6](../../../ledger/tools/q4/results/q4_usage_deploy_20261226/README.md)。当时进程使用 NVFP4 底座、IQ3_S 命名的混合专家 GGUF、注意力 overlay、微调草稿及 `qwen4-rtx4090@1`。下文源码固定在 [ebb983a](https://github.com/lkyprogramer/inkling-4090-engine/tree/ebb983aea0a6ec027587de37315880430cdd9d32)。正式比较时从同一提交构建对照与候选，重新确认资产和实际分派。

[推断] 只借鉴“先确认下游读什么，再决定上游写什么”。本引擎的 IQ S8 内核需要 INT8 和尺度，候选删除额外的 FP16 写入。已有 [CUDA 带符号 dp4a 和尺度解码](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/gemv/int8_gemv.cuh#L90-L112)，无需照搬 VNNI 偏置补偿。[IQ3 网格实验](../../../ledger/tools/q4/results/q4_v3_20261221/README.md)加权乐观上限 0.066 ms/轮，低于当时的 0.10 ms/轮停止线。本项不改量化格式、CPU 卸载、网格选择、草稿和调度。

<a id="eligibility"></a>

## 2　先回答哪一层还需要 FP16

[事实] [P1Moe 分配](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session.rs#L935-L977)中，`qx` 和 `qa` 是跨层复用的两组 [QAct](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/work.rs#L159-L195)。每组有 `q`（INT8）、`d`（每 32 个值一个 FP32 尺度）和可选 `h`（逐元素 FP16 副本）。这里的 P1 指预填计算路径，与上面的 P1 修复版本无关。

| 激活 | 写入位置 | 读取位置 | 首轮允许省掉 h 的条件 |
|---|---|---|---|
| `qa` | 融合 gate/up + SwiGLU、独立 `swiglu_q8` 或 SwiGLU 后量化 | [down 的 launch_mma](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/launch.rs#L503-L514) | 所有可达 down 都走 IQ S8，所有可达写入均允许 h 为空 |
| `qx` | [HC Mix](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/launch.rs#L99-L114) 或 [显式量化](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/launch.rs#L491-L506) | 路由 gate/up 的融合和普通入口，以及 [共享 gate/up](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/launch.rs#L549-L559) | 所有可达 gate/up 都满足 IQ S8，融合失败仍走 S8，共享路径只用 q/d 或独立读原输入，首轮限定 `norep` |

### 2.1　实施前的最小调查

[待验证] 复用[第 05 项](README.md#r05)的诊断窗口。按实际访问计划映射到权重层，先导出下表所需的静态资格，再用短追加、满块和尾块核实实际选择。诊断和正式计时分开，常规请求不加逐层同步。

| 记录粒度 | 必填证据 |
|---|---|
| 每个模型和会话布局 | 引擎与资产哈希、有效预设和覆盖项、SM、`tmax`、`norep`、工作区复用、图捕获状态 |
| 每个访问层的两张路由矩阵 | 层号、gate/up 或 down、类型、N/K、`iq_s8_index` 结果、所需平面、必须保留 h 的首个原因 |
| 每种实际分派 | T、路由槽数、工作项数、tile、split-K 与归约方式、写入者、消费者、融合返回值、共享命中、实际内核、h 是否为空 |

[事实] [iq_s8_index](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/dense.rs#L112-L134)要求启用 IQ S8、K 为 256 的倍数、N 为 64 的倍数。IQ2_XXS、IQ3_XXS、IQ3_S 可直接匹配，IQ2_XS、IQ2_S、IQ1_M 还要求 LB、T128、RAW。文件名不能代替逐层判定。`iq_s8_tok` 给出工作项大小，不能单凭 tile 大小证明进入了 S8。

[待验证] 在会话创建、分配工作区和捕获图之前，复用分派本身的资格判断，分别决定两组激活是否用 `QAct::new`。不在模型层复制类型白名单。任一可达消费者仍需 h 或无法证明时，整组沿用 `with_f16`，另一组独立判定。先保留非目标模型、循环实验和未覆盖布局的原行为。若生产配置两组均被挡住，交付阻挡层和原因即停止，不把偶尔命中当成整组可删。

**保护回退。** 分配时保守，执行时严格。已省掉 h 的会话若意外选中读取 FP16 的分支，在发射前显式失败并记录层和形状。禁止传假指针、复用上层残值或从 q/d 反推 h。后者丢失原始浮点信息。恢复原策略时重新创建工作区和相关图。

<a id="qa"></a>

## 3　第一阶段只去掉 `qa.h`

[事实] [launch_mma](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/items.rs#L339-L445)目前先检查 IQ 输入有 h，再在持有 h 的分支里选择 S8。S8 参数实际传入 q 和 d，浮点分支才传 h。只把分配改成 `QAct::new` 会在启动前被拒绝。

[待验证] 按以下顺序隔离分派改动与省写收益。

1. **先改选择顺序，保持双副本。** 提前判定 IQ S8 资格，让 S8 和原 FP16 路径共用已有尺寸、工作表、split-K、工作区、清零和归约逻辑。仅真正消费 h 的分支要求其存在。保持 Q8_0、NVFP4 和非 S8 IQ 原选择，保留 [mma_work](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/items.rs#L230-L265) 的边界检查。对原实现逐位对拍，核对内核名及发射次数。
2. **再省掉 down 输入的 h。** `qx` 仍用原分配。确认全部 down 资格后仅替换 `qa` 分配。`planes_for` 必须照常维护有效行数，q/d 的布局、索引和舍入不变。优先复用现有空指针支持，不另写量化核。
3. **覆盖三种生产方式。** [融合 epilogue](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/gemv/iq_gemm.cuh#L395-L408) 的 `oh`、[独立 SwiGLU](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/qwen.cu#L1097-L1108) 调用的 [q8_store](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/qwen.cu#L55-L64) 和 [通用量化](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/gemv/int8_gemv.cuh#L18-L33) 都有可选写入。显式触发融合成功、融合条件不满足但 SWQ8 开启、SWQ8 关闭三条路径。各自与原版同路径对照。
4. **确认 down 的实际输入。** 比较全部有效槽位的 q 字节、d 位模式、路由索引和 down 输出。让某一层 down 不满足 S8，验证整组恢复 h，后续层仍正确。若只测到融合分支，不能通过本阶段。

[推断] 本阶段无需解除 `launch_mma_swq` 对**输入** `qx.h` 的限制。把这处变更留给第二阶段，可以单独定位 down 与 gate/up 的回归。

<a id="qx"></a>

## 4　第二阶段独立验证 `qx.h`

[待验证] 固定已通过逐位检查的第一阶段配置。若第一阶段因 down 格式不适用，保留 `qa.h`，可以单测 `qx`。若第一阶段已出现未解释的分歧，先停止，不叠加第二项。

1. **查两种输入来源。** [MixQ::Qx](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/launch.rs#L404-L408) 命中时，[mix.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/mix.rs#L40-L78) 通过 `planes_for` 传出地址，[HC Mix](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/gemv/hc_mix.cuh#L118-L134) 条件写入 `xh`。保留 `s.inp`、归一化和 `mixq_qx` 的置位与消费。未命中时仍对 `s.inp` 量化一次。交替运行命中和未命中块，查漏写、重复量化和旧槽残留。
2. **解除融合入口的错误依赖。** [launch_mma_swq](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/items.rs#L285-L322) 已确认 IQ S8，仍会因 `x.h.is_none()` 返回 false。仅去掉这项依赖，保留 T128、RAW、W8、单 split、形状和输出宽度检查。控制输入 `x.h` 和输出 `out.h` 的逻辑独立。融合原来成功的样本必须继续成功。融合正常返回 false 时由第一阶段的普通 S8 分派接管。
3. **核实共享专家。** `QX_SHARE` 命中时，[launch_q8_s8_l](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/ops/dense.rs#L438-L459) 只读 `planes()` 的 q/d，仍需正确的 `slots`。未命中时共享专家从 `s.inp` 独立计算。两条路径分别核对共享 gate/up 输出、共享 down 和 MoE 合并结果。保留 `xtok = idx / top_k` 的映射，不能把路由槽号当 token 行号。
4. **收紧首轮范围。** `norep` 关闭时按路由槽复制输入，保留原 `qx.h`。小行、非 P1 和共享不命中都要测到。出现融合率下降、额外量化或图回退，先查分派，不把换核后的时间计为省写收益。

<a id="budget"></a>

## 5　分别算写入、容量和时间

[推断] 沿用[评审 E3 的形状](../Inkling-4090-Engine-Code-Review-20261226.md)，T 为本块实际行数，H = 2,048，激活专家数 R = 8，中间宽度 I = 512。每个 FP16 值 2 B。以下按 `norep`、40 次层访问、每层每组生成一次、全部可省计算。200K 为 204,800 行，共 50 个满块。

| 省略项 | 每层实际逻辑字节 | 4,096 行每层 | 每满块 40 层 | 200K 累计 |
|---|---:|---:|---:|---:|
| `qa.h` | T × R × I × 2 | 32 MiB | 1.25 GiB | 62.50 GiB |
| `qx.h` | T × H × 2 | 16 MiB | 0.625 GiB | 31.25 GiB |
| 两者 | T × (R × I + H) × 2 | 48 MiB | 1.875 GiB | 93.75 GiB |

- **逻辑写入。** 以原版逐次真实写入行数和候选实际省略次数求和。尾块按实际 T，跳过的层、命中前缀的历史和未走 P1 的块不计。单独报告受影响内核的 DRAM 写字节、L2 写流量、执行时间及整个预填跨度，不能用累计逻辑字节除以峰值带宽宣称加速。
- **物理容量。** [预设](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/core/src/settings.rs#L432-L483)开启 `SCRATCH_ALIAS`。[各组共用 VMM 范围](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session.rs#L939-L1010)，PLE 从 MoE 的 y 之后开始。满块两份副本的原始分配合计 48 MiB，每个工作区只算一次。记录 MoE、PLE（含起始偏移）、GDN、QSA 四组结束位置的最大值，再比较实际映射页和整卡峰值。其他组仍占最高位置时，物理节省可以为零。
- **任务时间。** [v517](../../../ledger/tools/q4/results/q4_final_20261225/README.md) 的 200K 冷预填为 16,106 ms，2% 约 322 ms，仅作量级参照。先看同窗关键路径能否省到目标，再开长测。按真实请求新增预填行数加权，缓存命中的短追加单列。不能将长文收益套到整轮投机或每解墙钟上。

<a id="validation"></a>

## 6　验证顺序与停止条件

**[待验证] 以下为建议预注册条件。** 正式占卡前冻结版本、输入、样本数、主指标、区间算法和停止条件。沿用[统一门槛](README.md#gates)和[任务级测试](../../../ledger/tools/q4/taskbench/README.md)。本方案没有新实测结果。

### 6.1　用四种布局定位收益

| 组别 | `qa.h` | `qx.h` | 对照问题 |
|---|---|---|---|
| A | 有 | 有 | 同源原实现。重排分派但仍保留双副本的版本先与 A 做等价检查 |
| B | 无 | 有 | A 对 B，单独衡量 down 输入省写 |
| C | 无 | 无 | B 对 C，衡量 gate/up 输入增量。A 对 C 直接测总收益 |
| D | 有 | 无 | 仅在 qa 不适用、定位交互或需单独保留 qx 时，A 对 D |

按真实分配标组。被保护条件挡回双副本时作为负控，不计入省写命中。每次只比较一对，按“对照、候选、候选、对照”同窗交错。若 B 未达到推广门槛但逐位一致且分项计时仍支持组合收益，可继续小样 C。最终只保留通过直接对照且有独立贡献的改动。

### 6.2　先证正确和路径，再看速度

[待验证] 扩展现有 [iq_swq_cases](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/testing/src/selftest/gemm.rs#L384-L440)、[IQ S8 与低位专家自测](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/testing/src/selftest/experts.rs#L420-L603)。复用相同权重、输入、路由和工作表。下表按风险选例，每个预期分支至少有一次实际命中，不要求无意义的全组合。

| 检查 | 最小样本与验收 |
|---|---|
| 行数和边界 | T = 1、8 用原小行路径，9、16、17 查切换，256、1,024、2,048、4,095、4,096 查部分块与满块。另跑 4,096 + 9 及满块后接 1–8 行，验证跨块状态 |
| 分派与回退 | 每种现场 IQ 类型，另含不合格层、关闭 IQ S8、NVFP4、`norep` 关闭。分别让 gate/up 和 down 失去资格，检查另一组独立选择。原来依赖 h 的路径必须保留原内核。不合法的无 h 输入必须在发射前失败 |
| 融合与复用 | 三种 qa 写入，HC Mix 命中和未命中，QX_SHARE 开关，均匀与集中路由、重复专家和尾工作项。构造单 split 和多 split，记录实际 split 数、归约及融合返回值。固定原归约方式，同版不稳定则隔离归因，不能放宽逐位要求 |
| 数值与索引 | 含零组、正负极值和舍入边界。有效行 q 按字节、d 和浮点输出按位比较。依次核对 `s.inp`、qx、qa、路由和共享输出、合并结果、logits。保留的 h 也逐位比较。记录首次不同的层、行、列和路径 |
| 内存与图 | 生产复用布局为主，关闭复用作诊断。重放图和直接发射都要覆盖，检查越界、旧地址、有效行数、图重捕获和额外 kernel。特别检查 MoE 后切换到 PLE、GDN 或 QSA 的下一层 |
| 会话与 HTTP | 单路冷启动、前缀复用、跨块续写、投机拒绝后续写、停放恢复和双会话交替。固定历史与种子，对照 token、结束原因、缓存位置、接受长度和恢复后的第一步。跑原 HTTP 门和状态门 |

**立即停止条件。** 任何可复现的逐位差异、状态污染、非法读写、融合意外退回或额外量化都阻止推广。先用相同输入定位首处分歧，不改采样参数、不换精度容差。若后续主动改变数值，另立实验并升级任务级门控。

### 6.3　性能与交付

1. **分项筛选。** 诊断运行对照生产者、消费者、内核发射数和 CUDA 图。采集写流量、L2、寄存器溢出和关键路径跨度。正式计时关闭 profiler 和逐层读回。若实际没有省写，或受影响的可消除跨度已小于目标且无独立容量需求，止于诊断。
2. **固定输入同窗比较。** 32K、128K、200K 冷预填保持相同 token、分块、容量、草稿和采样，清空请求前缀复用，保持相同预热。另测相同历史下的短追加、普通解码与投机解码。预先固定多组独立配对，按完整交错组配对重采样，报告原始时长、候选/对照及 95% 区间。每侧同版自比均须在 0.99–1.01，样本不足或漂移超界记未定。
3. **建议主门。** 最终候选直接对 A，200K 冷预填耗时比 ≤0.98 且 95% 上界 <1。32K、128K、短追加、普通和投机解码、固定回放模型时间分别建议 95% 上界 ≤1.01。单项未达标或区间过宽不推广。物理页减少但时间未过门时，单列容量结果，不能改判为加速。
4. **部署候选的任务级门。** 逐位等价成立后做固定工作量 ABBA 回放，报告完整请求数、失败、同版自比、模型时间比和区间。[v1](../../../ledger/tools/q4/taskbench/v1.json) 的通过数、每解墙钟与模型时间、思考 token 及其差值按实际可比项列出。固定回放没有重新解题，未测项明确写未测。若要宣称每解收益，另做同窗真实任务比较。
5. **回执与撤回。** 保存逐层资格和命中汇总、分配与映射峰值、逐位结果、分项计数、同窗原始计时、HTTP 与任务回执。只发布脱敏汇总。C 的增量无效则退回已过门的 B。B 也未过门则保留 A。恢复分配策略需重建会话和图，本方案不授权改动运行服务。
