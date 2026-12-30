# llamAmpere 与 Astral 4090 的源码复核与后续实验方案

**Qwen4-35B-A3B · RTX 4090 24 GiB · 64 GB RAM · SM89 · 单路 200K / 三路长上下文**

2026-12-30　｜　研究与执行设计　｜　主线候选保持 `NOT_RUN`，本次未更改生产或仓库

## 0. 先做哪个实验

**先在现有 IQ 路径上换两组同总字节的张量，验证混淆名称检索能否恢复。** 第一组将第 15 层 Down 从 IQ3_XXS 提到 IQ3_S，用第 8、10、26、37 层中的一个 Down 反向调整来支付 12 MiB。第二组将第 3 层 Gate/Up 从 IQ2_XS 提到 IQ2_S，同时把第 22 层 Gate/Up 反向调整，收支各 16 MiB。层号从 0 开始。先用开发集选供体，不能凭层号判断重要性。

这两种实验直接利用已有的两个 GSQ-RCO 版本。若本机头部和张量身份通过校验，可以离线重封装独立研究文件，使用现有加载器和 CUDA 路径。**首轮无需下载 6.06 GiB 校准地图、重编码整个模型、改 KV 或移植新内核。** 能否改善质量仍要测。两处修改也可能互相抵消，尤其需要单独测出供体代价。

| 决策 | 本次新增证据 | 下一步与停止条件 |
|---|---|---|
| P0　复现业务缺口 | 旧台账定位到仅换专家时的 F2 损失。新 `@3` 缺同口径结果 | 当前配置对照重测。若缺口不复现且 Java、工具调用均无问题，停止专门为 F2 改权重 |
| P0　两档资产间交换 | 两份公开表各 120 个主干专家张量，80 组中 28 组格式不同，**17 个非基线等字节组合** | 核对实际 GGUF，完成原样回环，再测六个两组交换。不能复现回环就停 |
| P0　验证校准先验 | 公开探针按张量导出，非每专家真实降精度损失 | 与不看校准表、只看路由和等成本随机选择比较。没有增量就不扩展到 v5 |
| P0　小规模精确搜索 | 本机调用上游 dKL 分配函数，6,561 个合成实例中开启余量回填后仍有 1,026 个劣于穷举 | 两档先枚举 17 个，扩展后才用动态规划和上游贪心作比较 |
| P1　早期层保护 | L0–2 全恢复 NVFP4 主体 +618 MiB，另可能恢复全局激活缓冲 | 先诊断 L1.GU。无收益不做跨格式计划器 |
| P1　三路驻留 | 约 17 万 token 复用步骤 P90 为 2,461 ms。按 170,000 静态估算三槽缺 478 MiB | 先分解调度与搬运原因，再做冷区影子实验。压缩页无法消除排队则停止 |
| P2　Polish、HiLo、MTP、PLE | 存在格式、算术或资源边界 | 每项独立触发，不与 P0 混测 |

**阅读路线**　只安排首批工作读第 1、2、3、8、9 节。做校准与分配器读第 4、5 节。做运行时与显存管理读第 6、7 节。附录给出复算用法、可复现实验和证据索引。

## 1. 证据基线与本次修订

### 1.1 固定版本

| 对象 | 核查快照 | 使用方式 |
|---|---|---|
| [JakeATX/llamAmpere](https://github.com/JakeATX/llamAmpere/commit/02d215076a65144024069d2246ea4d80d774cd22) | `02d21507`，v0.9.6 合并点 | 量化、调度、SJ-KVaRN 与 CUDA 源码。正文中该仓库的链接均锁提交 |
| [lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine/commit/f2c4427d8aa8443ec83c6bda3c558836932d2991) | main `f2c4427d` | 设计改动参照。清理版与已安装版分开记录 |
| [CodexGame / 4090-report](https://github.com/lkyprogramer/CodexGame/commit/649b6a0673e252129d13d7928561bf93d5351a56) | `649b6a06`，v3.0.541 | 以 [CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/CHANGELOG.md#L1-L26)、单项回执和当次预注册规则为准 |
| [生产目录换版记录](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/README.md) | `7d786405`，`qwen4-rtx4090@3` | 文件已换，回执当时服务保持停止，新版本未按生产服务启动。M4 与生产恢复后检查待做。执行前重新查现场 |
| [AmpInteger+ 数据卡](https://huggingface.co/datasets/jakeatx/AmpInteger-Plus-Calibration) | 本会话已读取的数据卡快照，Qwen 基座标记 `c93e56b8` | 使用文件目录、统计与来源说明。未取到二进制地图、原始 sens 文件或可确认的数据集提交 |
| [GSQ-RCO 模型卡](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF) | 本次读取公开 main 的 [S 分配表](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/blob/main/tensor-allocation/Qwen4-35B-A3B-GSQ-RCO-IQ3_S.rco-allocation.txt) 和 [XXS 分配表](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF/blob/main/tensor-allocation/Qwen4-35B-A3B-GSQ-RCO-IQ3_XXS.rco-allocation.txt) | 台账资产标记 `44ffdcf`。main 表不是该固定版本的二进制证明，本次未拿到两份本机权重 |

**证据分层。** 下文的“台账实测”来自既有 4090 回执。“本次 CPU 验证”指公开分配表解析、成本枚举、独立编译的上游分配函数测试。“推算”指按源码尺寸和布局计算。“建议”均为待预注册实验。本次未在 4090 上做新推理，未运行完整 llamAmpere 服务或 CUDA 编码器，未读私有业务原文。不要将静态可行、合成损失、外部 3090 宣传数字写成生产收益。

### 1.2 与前一版建议相比，需要修正的判断

1. **基线已经混合分配。** GSQ 按张量建立候选，RCO 在预算下选择类型。模型卡的 IQ 版本有 161 个选择，Astral 只取其中 40 个 GU 和 40 个 D 决策。H-protected 在 [12 月 8 日迁移审计](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/research/20261208/quant-migration-review.md) 中已经提出，当时 H3 通过。新增价值在当前业务、精确设备预算和线上指标下验证重新分配。
2. **公开地图不等于可直接加载的权重。** BF16 地图不能通过上游跨精度开关直接套到已量化的 IQ 或 NVFP4 文件。敏感度探针不能替代真实候选的逐项误差。
3. **仅在当前 S 与 NV 之间选，等预算升精度无解。** 任一 NV 栈都比当前 IQ 栈大。需要合法低位供体、可回收的物理显存或不增加字节的重编码。平均每层 119.2 MiB 也不能代表前三层。
4. **Polish 不直接支持现有 IQ3_S/NVFP4 专家行尺度。** 上游内建行尺度更新针对特定布局，保留现有格式的专家修正需要另写编码与回读验证。
5. **KV4 节省不等于可供权重使用的显存。** 先区分逻辑容量、池内空闲页和 GPU 真实空闲。若多个会话都要驻留，不能重复花掉同一份节省。
6. **量化属于可能改变模型行为的改动。** 真实任务按台账 v2 至少三遍，结果不清楚补至五遍。不能沿用之前小幅数值变化只测两遍的候选口径。

### 1.3 为什么不以 370 tok/s 为目标

[上游 README](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/README.md) 中的单卡 3090 数据采用约 100K 输入、温度 1、长自然回答、SJ-KVaRN 和特定显卡设置。上游 [Qwen4 默认配置](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/common/arch-defaults.cpp#L282-L291) 在单用户且草稿文件存在、显存足够时可选 DFlash2，否则回落 MTP。不同负载和采样路径不共用一个接受率。上游 4.6 bpw 的权重范围也与 Astral 的单独专家位宽不同。

你的 [12 月 25 日单会话面板](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_final_20261225/README.md) 是 `535540a @1`、512 个输出 token，204,800 输入时预填 16.106 s，普通解码 4.87 ms/token、投机 2.42 ms/token。它可以作为历史尺度。当前验收必须在同卡、同模板、同采样语义、同输入和草稿上重测 `@3`。最终看每解一题的模型时间、任务通过率和多会话等待。

## 2. 先确认现在仍有值得修的质量问题

### 2.1 已有证据与不能推出的结论

[12 月 25 日近似名称查表归因](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_qattr_20261225/README.md) 使用深度 3、5、8，种子 16–79，总计 192 题，每题一遍。

| 实验臂 | 正确数 | 对照含义 |
|---|---:|---|
| R0，基础配置、NVFP4、无草稿 | 178 | 参照模型，仍有量化误差 |
| O，R0 加注意力 overlay | 180 | 单独引入 overlay |
| E，R0 只换 IQ 专家 | 164 | 比 R0 少 14 题，单侧配对检验 p=0.0047 |
| EO，基础配置 IQ + overlay | 141 | 与完整部署相差 24 题，说明背景设置会影响效果 |
| A，当时完整部署 | 165 | 对 R0 的 p=0.012，未过原定 0.01 |
| An，完整部署去 overlay | 163 | 无据删除 overlay |
| 思考模式 R0 / A | 186 / 183 | 未观察到同等差距，不能据此宣称等效 |

早期 [H3 验收](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/h3_gate_20261208/verdict.txt) 的汇总 NLL 比 1.00640、上界 1.00886，最差组 1.02773，200K 带草稿剩余 5,300.5 MiB。此后大量空间已用于吞吐与并发，不能拿旧余量支付新权重。平均 NLL 通过和近似名任务退化完全可以同时成立。

**待查的核心问题**是 `@3` 在非思考模式下是否仍有损失，以及生产常用设置里的 Java 符号、配置项、工具参数和长代码定位能否从同一改动获益。后四项是验证目标，还未证明与 F2 同因。没有必要为只在旧配置出现的代理指标重构线上系统。

### 2.2 当前候选必须保住的能力

依据 [@3 实际设置](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/settings3.txt)、[验收回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_20261229/README.md) 与 [原始并发汇总](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_20261229/loads.txt)。

| 项目 | 最近证据 | 应用 |
|---|---:|---|
| FP8 K/V，F16 索引键，池 5,840 MiB | 最低空闲 1,035 MiB，既有下限 1,024 MiB | 相差 11 MiB，无法作为稳定余量 |
| 三路 129K 复用首字 P90 | 553 / 735 ms | 现有要求 ≤1,500 ms |
| 三路 170K 复用首字 P90 | 2,461 ms | 值得探索的缺口，1,500 ms 为新提议 |
| 最差停顿、轮间隔 P99 | 658 / 262 ms | 现有要求分别 ≤1,500 / 400 ms |
| 真实任务 v2 两遍 | 92/110，差 −2.9 个百分点，区间 [−10.5,+4.2] | 两遍不足以排除几个点损失 |
| 固定回放候选/旧版 | 0.985，区间 [0.969,1.002] | 不能据此声称已经提速 |
| 自检与 HTTP | 968/968、13/13 | 新分支须跑当前全量和新增负例 |

冻结设备和输入身份。`@3` 的 `ASTRAL_Q4_EXPERTS_GGUF`、`ASTRAL_Q4_OVERLAY`、混合词表头依赖的草稿词表来自外部环境。单独打印预设不足以复现。清理版通过 [102 条 Pi 回放一致性记录](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/CHANGELOG.md#L9-L16)，量化实验仍应让基线与候选共用一个二进制，不能同时切 main、预设和权重。

## 3. 第一条路径，直接交换现有 IQ 张量

### 3.1 重新算清每一 MiB

[模型规格](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/config.rs#L365-L375) 给出 H=2,048、I=512、E=256、top-k=8。单层单个投影的全部专家共有 `2,048 × 512 × 256 = 2²⁸` 个权重。每 256 个值组成一个 IQ 块，每个完整投影正好有 2²⁰ 个块。所以**块字节数恰好等于该投影的 MiB 数**。

| 格式 | 单个投影 MiB | GU 合并 MiB | 有效 bit/weight |
|---|---:|---:|---:|
| IQ1_M | 56 | 112 | 1.7500 |
| IQ2_XXS | 66 | 132 | 2.0625 |
| IQ2_XS | 74 | 148 | 2.3125 |
| IQ2_S | 82 | 164 | 2.5625 |
| IQ3_XXS | 98 | 196 | 3.0625 |
| IQ3_S | 110 | 220 | 3.4375 |
| NVFP4 | 144 | 288 | 4.5000，含每 16 值 1 字节 scale |

源码核查 [GemvType::row_bytes / from_iq](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/kernels/src/ops/matrix.rs#L31-L68) 与 [GemvMatrix::upload](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/kernels/src/ops/matrix.rs#L133-L157)。IQ 每个上传栈另补 16 个零字节；NVFP4 每个栈另有 256 个 F32 矩阵 scale，即 1,024 B。后续布局、scratch 和分配对齐单独记账。此表不含共享专家、稠密矩阵、MTP、PLE、草稿和 KV。

| 主干专家配置 | GU 主体 | D 主体 | 全部主体 | 相对 S |
|---|---:|---:|---:|---:|
| S（IQ3_S 资产） | 8,164 MiB | 4,348 MiB | **12,512 MiB** | 0 |
| X（IQ3_XXS 资产） | 7,388 MiB | 4,160 MiB | **11,548 MiB** | −964 MiB |
| 全部 NVFP4 | 11,520 MiB | 5,760 MiB | **17,280 MiB** | +4,768 MiB |

S 的 120 个投影实际分布为 IQ1_M×2、IQ2_XXS×4、IQ2_XS×2、IQ2_S×5、IQ3_XXS×16、IQ3_S×91。加权均值约 3.2583 bpw。与 [旧版文件头统计](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/research/20261208/quant-migration-review.md#L29-L37) 一致。若实际文件存在同样直方图但层号不同，仍须停止并重新生成计划。

### 3.2 两张分配表的逐项差异

**本次 CPU 验证。** 过滤掉 `blk.40` 的 MTP 后，每张表读取 120 个目标张量。每层 Gate 和 Up 同型，绑定为一组 GU，Down 单独为 D。80 组中 52 组同格式、28 组不同。相同格式不保证相同字节，未选项一律保留 S。对 S→X 的变更以 MiB 计，正值增加权重主体。

| 栈 | S → X | 层号 | 每组变化 |
|---|---|---|---:|
| GU | IQ2_XS → IQ2_S | 3 | +16 |
| D | IQ3_XXS → IQ3_S | 15 | +12 |
| GU | IQ2_S → IQ2_XS | 22 | −16 |
| GU | IQ2_S → IQ2_XXS | 4 | −32 |
| GU | IQ3_XXS → IQ2_S | 8、11、18 | −32 |
| GU | IQ3_XXS → IQ2_XXS | 9 | −64 |
| GU | IQ3_XXS → IQ2_XS | 12 | −48 |
| GU | IQ3_S → IQ3_XXS | 34 | −24 |
| GU | IQ3_S → IQ2_S | 6、10、17、28、33 | −56 |
| GU | IQ3_S → IQ2_XS | 5、26 | −72 |
| GU | IQ3_S → IQ2_XXS | 14 | −88 |
| D | IQ3_S → IQ2_XXS | 1 | −44 |
| D | IQ2_S → IQ2_XS | 2 | −8 |
| D | IQ3_S → IQ2_S | 3、12、28 | −28 |
| D | IQ3_S → IQ3_XXS | 8、10、26、37 | −12 |
| D | IQ3_XXS → IQ2_S | 35 | −16 |

**关键限制。** 公开 X 只有两项比 S 位宽更高，L0–2 的 GU 在两张表完全一致。两档交换适合验证低成本改善的可能性，不能直接验证“修复前三层”的假设。早期层必须走第 6 节。历史 [IQ3_XXS 整包比较](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/CHANGELOG.md#L1656-L1668) 中 E1 比 S 高约 0.38%，已超过当时换用规则，所以这里不安排整包切换。

### 3.3 只有 17 个等字节非基线组合

限定每组从 S 或 X 读入、只替换格式变化的组、GU 绑定。用计数动态规划 `C₀(0)=1，Cᵢ(b)=Cᵢ₋₁(b)+Cᵢ₋₁(b−Δᵢ)`，再独立枚举正负项配平。2²⁸ 种选择中，恰好零差额的有 18 个，含不动基线。严格相等与不超预算是两种不同的问题。

| 编号 | 增加精度的候选 | 支付成本的供体 | 组合数 | 首轮顺序 |
|---|---|---|---:|---|
| B1–B4 | L15.D +12 | L8.D、L10.D、L26.D、L37.D 中任一 −12 | 4 | 先做，均留在 IQ3 家族 |
| A1 | L3.GU +16 | L22.GU −16 | 1 | 第二，均留在 IQ2 家族 |
| A2 | L3.GU +16 | L35.D −16 | 1 | 第三，会跨小行数 IQ_DQ 资格 |
| C1–C3 | 两个升档共 +28 | L3.D、L12.D、L28.D 中任一 −28 | 3 | 单项有信号时再看同层耦合 |
| D1–D8 | 两个升档共 +28 | A 的一个供体与 B 的一个供体 | 8 | 测叠加效果和互相抵消 |

**不要假设换高位就有收益。** 先选择 B 系列是因为变化简单、执行类型接近，能用四个等成本供体考验排序。A1 的 GU 与 A2 的 D 不能仅按字节对比误差。若 B 的四个供体都损害业务，同一假设即告失败，不能用更多未预注册题反复找赢家。

### 3.4 离线打包与原样回环

建议先在实验目录写一个独立打包工具，暂称 `pack_iq_research`，**当前未实现**。随附脚本只复算和核验头部导出。以下是可以直接交给实现者的接口约束。

1. 输入为 S、X 首分片、固定 source manifest 和一份选项清单。记录 revision、完整文件 SHA-256、tensor 名、类型、维度、相对偏移、有效字节及每张量 hash。对照台账的 S 首分片 16,613,949,728 B、X 首分片 15,537,914,144 B，短 hash 前缀不能代替完整身份。验证所有输出所需张量都在输入中。
2. 只允许 `blk.0..39.ffn_{gate,up,down}_exps.weight`。GU 维度按 GGUF 的 ne 顺序为 `[2048,512,256]`，D 为 `[512,2048,256]`。不得混入 `gate_inp`、共享专家、MTP 或其他张量。Gate/Up 必须同源同型。禁止对当前 IQ 解量化再假装恢复精度。
3. [加载器](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/loader/src/lib.rs#L236-L324) 支持 GGUF v3，缺省对齐 32 B。建议实验文件只装这 120 个张量，`n_kv=0`，重建相对数据区偏移，按块长度流式原样复制，维护外部身份清单。该文件只供 Astral 专家入口，不宣称可由通用 llama.cpp 直接推理。若其他上层校验要求元数据，先证明原因并保留一致的必要元数据，不复制失真的原模型身份。
4. [IQ 加载与布局](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/weights.rs#L376-L417) 会自行按专家把 Gate 与 Up 交错堆叠。打包时保持两个独立张量，禁止先交错一次。写入临时新文件后用同一 Rust 解析器复读，再独立逐张量验 hash、偏移、重叠、末尾填充与总长。成功后原子发布到研究目录，不覆盖任一源文件。
5. 先跑 S→S。输入与重封装输出的整文件 hash 必然可不同，验收的是 120 个张量原始 payload、上传格式与字节、固定输入 logits、贪心序列和既有自检。任何变化都先排查打包器。负例应拒绝 GU 异型、重复名、缺张量、维度反转、截断、错误 offset、非法 IQ1_S 以及清单与 payload 不符。
6. 通过现有 [GGUF 与 overlay 入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/weights.rs#L878-L896) 在隔离进程选择研究文件。除专家文件路径外，二进制、模板、草稿、PLE、overlay、词表、KV、采样和工具集合完全不动。新进程不沿用旧权重的 CUDA Graph、缓存前缀、GDN 状态或停放快照。
7. 磁盘按“当前一个候选 + 临时下一份 + 两份源文件 + 证据”规划，专家主体单份约 12.22 GiB。无需同时常驻 17 份。保存 manifest 和回读哈希便可重建。禁止让大量读写挤掉服务所需 PLE 页缓存，复测冷/热启动时区分文件缓存状态。

**配对归因的最小四臂。** 每对比较 S、只升档 U、只降档 D、同时改 UD。对损失指标 J 记录 `I = J(UD) − J(U) − J(D) + J(S)`。若交互明显，禁止把单边收益相加当结论。单升档多占 12 或 16 MiB，已经超过 11 MiB 名义余量。诊断可在统一缩小的隔离池中重跑全部四臂，记录与生产预算的区别。完整等字节候选必须回到原始 5,840 MiB 池重验。

## 4. AmpInteger+ 校准应该怎样接入

### 4.1 可借用的数据与能力边界

[数据集](https://huggingface.co/datasets/jakeatx/AmpInteger-Plus-Calibration) 的 Qwen4 文件目录为 `maps/qwen4-35b-a3b/`。下表省略共同前缀 `qwen4-35b-a3b-`，hash 为数据卡短前缀，仅用于找文件。

| 文件后缀 | 数据卡信息 | 使用条件 |
|---|---|---|
| `q8-general-65k-diag-probes-v4.sens.txt` | 15,815 B，张量级 | 优先读取，保留名称、未测状态、归一化定义。不能据此宣布每个专家的排名 |
| `q8-general-65k-diag-probes-v4.ampcal` | 208.7 MiB，65,536 token，最长约 8,192，201 个探针，`cc7d01b62e64` | 核对结构与统计，比较先验和实际格式切换 |
| `bf16-general-128k-pooled-probes-v5.ampcal` | 6.06 GiB，131,072 token，最长约 13,107，404 组、221 个探针、132 组有精确权重和，`fb0cd9b18674` | 小图在留出层能预测优劣后再读。单段深度未覆盖 128K–200K |
| `bf16-general-4k-twosided-v4.ampyaqa` | 442.1 MiB，4,096 token、最长约 256，200 个张量，`8747db78b1d2` | 单列输入与输出梯度因子实验，不能视为长上下文教师或 v5 同源证据 |

公开中文可用 `zh-hans-1m` 和 `zh-hans-4m` 做通用对照，不能代替真实代码、工具、多轮修改。数据卡分别标示地图与目录元数据为 Apache-2.0、多语语料汇编为 CC-BY-SA-4.0。保留修订、归属与来源清单，私有校准原文、日志和输出分布均不随研究报告发布。下载时从对应 revision 获取完整文件哈希，无法固定或校验即只保留“公开先验未核实”分支，不阻塞自有 S/X 测试。

### 4.2 先把读取器做对

建议复用 [AmpCalReader](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.h#L225-L267) 并写一个小型只读导出器，逐组输出聚合统计，只在需要时重建一个专家的对角或完整输入矩阵。首轮无需 Rust 二次实现二进制协议。

| 步骤 | 源码依据 | 强制检查 |
|---|---|---|
| 文件层 | [魔数、版本和记录](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.h#L12-L25) | `AMPCAL01`、版本、字节序、TOC 和元信息完整性、已知分片、张量范围和文件 SHA |
| 组层 | [全组与快速读取](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.cpp#L1088-L1106)、[统计快读路径](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.cpp#L1265-L1297) | 首次逐组 `load_hess_group` 检验载荷。只读 counts 会跳过大块，不能代替全组完整性检查 |
| 字段层 | [AmpHessGroupData](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.h#L138-L164) | 区分原始命中、有效样本、gate 各阶和、token 权重和。`raw_counts_substituted=1` 禁止当真实热度 |
| 统计层 | [按层写入 gate 统计](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_engine.cpp#L5315-L5350) | 同一层多组可能重复 gate 数据，按原专家 ID 对齐、检查一致后去重。不能把 GU 与 D 的同一事件加三次 |
| 身份层 | [跨精度条件](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_engine.cpp#L2270-L2349) 与 [量化器入口](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/llama_amp_quantize_main.cpp#L3655-L3676) | 架构、去除 MTP 的主干层数、名称、shape、dtype、PLE、拓扑与指纹，YAQA 独立验。所有差异都要记录 |

上游 `--allow-cross-precision-cal` 对不一致的类型只允许从较低精度校准到更高的 F16/BF16/F32 源，同型但指纹不同也会拒绝。上游 Qwen4 GGUF 架构标记 `qwen4exp` 与 Astral 的 safetensors 配置命名不同。**应区分两件事**：只把公开统计作为研究排序先验，可以在完成显式语义映射后做验证。若调用上游编码器，应满足其原生身份校验；不能伪造 fingerprint、宽松加载残缺文件或让 BF16 图直接指导现有 IQ 码字写入。

额外对照 [已有权重谱系](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/qm_f0_20261208/lineage.txt)。L0、1、2、39 的旧抽查支持名称和坐标大体一致；GSQ/RCO 公开实现未见统一旋转，但生产 i-quant 流程未完整公开。扩到全部 40 层的 router，检查 `1+w` 的 norm 约定、原专家号、GU 顺序、D 输入轴、PLE、overlay 改动。每层抽固定专家和路由高低分位专家，用相同激活对照单层输出。若有变换 `x'=Rx`，列向量约定下统计也要做 `H'=RHRᵀ`；只拿到对角且存在非置换旋转时，不能无损推回完整统计，退回本地采集。

### 4.3 专家覆盖率为什么不能当成证据强度

对局部线性算子，令样本按行排列，`H=XᵀX`，量化增量的平方输出误差为 `tr(ΔW H ΔWᵀ)`。按样本归一化才能跨组比较。对于 GU 经过 SwiGLU 再进入 D 的情况，还应在实际激活上测组合输出，单投影误差不能直接解释非线性误差。

- [上游校准分支](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_engine.cpp#L4135-L4145) 在对齐池化模式下让 GU 共用层级相关结构，并保留每专家对角。D 输入经过各自专家的非线性，禁止跨专家池化其非对角量。零样本与低覆盖回退见 [重建逻辑](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.cpp#L1950-L2028)。
- 每个 token 每层路由 8/256，131,072 个 token 在平均分配下每个专家只命中 4,096 次，65,536 个则是 2,048 次。权重不均时 Kish 有效样本量 `(Σw)²/Σw²` 还会更低。
- [独立全矩阵资格辅助函数](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_format.cpp#L2229-L2272) 对 `n_eff<K` 拒绝，`K≤n_eff<4K` 采用收缩或池化。GU 的 K=2,048，4K=8,192，即使完全均衡也达不到。另有谱集中与文档多样性检查。这是选择估计器的规则，不能据此否定 v5 的池化方案。
- 若为每层每专家都保留 2,048² 个 FP32 值，单一投影类别需要 160 GiB。按组流式读，一张完整 2,048² FP64 临时矩阵约 32 MiB。64 GB 主机上不要同时常驻全量 BF16、两份 GGUF、全图展开与 HostPark。

[探针生成](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_cal_engine.cpp#L1581-L1602) 用受统计量影响的块扰动模拟误差。导出 [sens 流程](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/llama_amp_cal_main.cpp#L49-L79) 只取可用探针，[归一化代码](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_floor_meter.cpp#L430-L504) 先计算 `max(0, ΔKL)/(rel_mse × 参数量)`，再相对参考组归一并给噪声底项设保护值。不要再除一次参数量，不要把未测组补成 0，也不能直接把该分数填入真实格式变化的 ΔKL 列。

### 4.4 私有路由采集的最小可靠实现

[上游分桶](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/llama_amp_quantize_main.cpp#L4793-L4839) 优先采用完整逐专家敏感度，否则取 `gate_sum` 或非替代命中数，符合条件时使用 YAQA trace；还探测运行时是否支持热冷分桶。`gate_sq` 是值得加入的实验臂，并非默认唯一排序依据。对于同一 token 多专家输出，`‖Σ gₑ Δyₑ‖²` 包含交叉项。逐专家平方加权只是近似。若 H 已按 gate² 加权，损失中不能再乘一次 gate²。

**Astral 当前限制。** [路由日志](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session.rs#L1200-L1248) 仅保留最近一次受支持的 launch、最多 64 次 visit 的 ID，读回产生同步。[router 汇合位置](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/launch.rs#L435-L465) 的 force 模式只改 ID，路由权重未对应替换，不可用于质量归因。[观察分支](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/launch.rs#L931-L940) 会影响末层预填裁剪。因此现成 route log 不足以重建历史贡献，不能假定私有旧回放已经含 gate 值。

实现建议如下。

1. **先用离线 teacher forcing。** 对冻结输入记录 router_fused 与普通 router 汇合后、force 前的 `ids/rw`。使用设备端按层聚合，禁止在每层插入主机同步。保留计数与一、二阶和，选择性记录输入 norm、专家输出 norm、top-8/9 边界分差。单个 40×256 的 64 位指标约 80 KiB。
2. **分三套统计。** Prefill 计真实读入的 token，verify 计全部尝试行供性能估计，committed 计实际保留行供质量建模。合批后按会话分段，参考 [commit_part](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/lazy.rs#L161-L179) 的 anchor 与 accepted 语义，在成功提交后记账。拒绝草稿、取消、重放、强制路由、预热和额外计算不能重复进入业务分布。保留 token 数和每层 top-k 守恒检查。
3. **验证采集器。** 同一批 1、2、4、8、9、128 行与跨会话合批，CPU 聚合对照 GPU；当次有效路由数应等于有效行数×8，逐 token 检查 gate 归一化约定和 ID 范围。回滚、部分接受、多会话切换分别做负例。计时关闭采集，另报采集开销。
4. **按场景保留统计。** 中文指令、Java/SQL、工具及 JSON、长代码相似名、一般文本，深度分短、32K、128K、约 200K。按完整项目/会话和日期隔离校准、开发、留出。公共语料只作外域对照，重复工具定义另分组，不能让一段超长前缀主导训练分数。只保留聚合、匿名 ID 和必要哈希，沿用现有生产日志约束。
5. **先判断排序有无用。** 在 28 个差异组中按方向分开，对同价供体比较实际损失与命中数、gate_sum、gate_sq、公开 sens、本地激活误差、联合分数。至少报告 Spearman、top-k 召回、同成本选择后悔值及按会话重采样区间。仅两个升档点无法建立可信相关性。若只测四个供体，直接展示四个结果和次序，绝不外推到 10,240 个专家。

## 5. 分配算法与本次真实 CPU 检验

### 5.1 上游有两条不同的分配路径

| 路径 | 实际机制 | 对本项目的用法 |
|---|---|---|
| [amp_global_alloc.cpp](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_global_alloc.cpp#L1083-L1167) | Pareto 选择，拉格朗日参数二分、剩余预算填充、有限一换一；[层内分桶](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_global_alloc.cpp#L416-L426) 可绑定成员并共用专家排序 | 借鉴绑定、成本与约束处理。其编码格式代价表不能直接描述 Astral |
| [llama-amp-dkl](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/llama_amp_dkl_main.cpp#L119-L154) | 输入真实前向 ΔKL 或校正后的代理边，按单位节省字节损失贪心降档，可回填 | 给新规划器提供独立基线。它不自动测量 Astral 的真实格式变化，也不生成可直接加载的专家文件 |
| 本项目计划器 | 对当前两档直接列出等字节组合。候选增多后按层做多选择背包 | 输出明确的每层来源、物理预算、候选排序与实测回执，加载前二次核验 |

[校正逻辑](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_dkl_alloc.cpp#L801-L877) 用实际 ΔKL 与代理量的有效正比值中位数估算系数，默认至少 3 个有效匹配才用本层，否则退回全局或 1。[0.85 是相关性告警阈值](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_dkl_alloc.h#L209-L219)，不代表质量门。当前每层最多 GU、D 两条差异边，不能声称做到了本层充分校正。建议域内按 GU/D 类型跨层校正，留出整层验证。

**真实边的定义。** 固定同一输入、上下文位置、参考分布 T 和其余高精度起点 W。在各目标位置用同一词表、温度 1、未截断 logits 的 log-sum-exp 计算 `KL(T || P)`。一条降档边为 `KL(T || P_next) − KL(T || P_cur)`，再在文档内平均、按域汇总。若完整 BF16 教师不可用，标明 R0 是 NVFP4 代理，另设对当前 S 的漂移指标；S 对自身的 KL 为零，不能拿它证明候选更接近 BF16。相同 teacher forcing 可定位分布偏移，自由生成才回答任务收益。

**从 S/X 转成上游输入时有一个陷阱。** 两个升档组来自 X，另 26 个高档来自 S。统一最高档起点的主体是 `12,540 MiB`，比 S 大 28 MiB。约束为全部 80 组时的 `12,512 × 2²⁰` 字节。若 TSV 只列 28 组，必须先扣掉其余 52 组固定成本。不能把围绕 S 的有符号升档收益直接作为“降档损失”，默认负值策略会改变排序。测不了统一最高档时，保留 S 为原点，用自有有符号求解器。严禁用不同教师、不同基线的代价拼一张表。

输入字段见下，单位为字节，`expert=-1` 表整栈。按张量和域做全匹配，显式校验层号、字节、参考、上下文和两端 payload 哈希，不能只靠上游共同域匹配。

~~~text
unit_id format_cur format_next bytes_cur bytes_next delta_kl domain layer expert matrix role pinned
~~~

完整上游环境有实测 TSV 后可调用以下模板。`CAP_ACTIVE_BYTES` 为本次参与求解部分的整数上限。`--allow-custom-formats` 只允许符号名，Astral 仍须按实际支持类型白名单检查。

~~~bash
llama-amp-dkl --mode dkl --probes measured.tsv --target-bytes "$CAP_ACTIVE_BYTES" \
  --allow-custom-formats --fill-slack --out-json greedy.json
llama-amp-dkl --mode surrogate --probes proxy.tsv --cal-mode-a matched.tsv \
  --target-bytes "$CAP_ACTIVE_BYTES" --allow-custom-formats --fill-slack --out-json proxy.json
~~~

检查 `ok`、`met_target`、停止原因、每条边及重新计算的总字节，含任一部分域、未核对的负值钳位或遗漏组时不发布。`--emit-plan-file` 的二维非专家格式和 M5PLAN 都不能当成 Astral 的部署清单。

### 5.2 本次独立编译和测试结果

**本次 CPU 验证，合成损失。** 从上述固定提交取 [amp_dkl_alloc.cpp](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_dkl_alloc.cpp#L1230-L1331)，用 g++ C++17、`-O1 -ffunction-sections -fdata-sections` 单独编译原分配单元，以 `--gc-sections` 链接小型驱动。调用 `amp::amp_dkl_allocate`，格式策略检查保持默认关闭，未链接的策略函数若被调用会立即中止。此方式只验证核心分配函数，未编译完整 CLI、模型前向、格式政策或上游全量测试。

**可以手算的反例。** D 从 110 降到 98 MiB 节省 12 MiB，模拟损失 0.0010；GU 从 220 降到 196 MiB 节省 24 MiB，模拟损失 0.0018。总计 330 MiB，目标 318 MiB。贪心选择比率更低的 GU，实际得到 306 MiB、损失 0.0018。只降 D 已达到 318 MiB、损失 0.0010。回填剩下的 12 MiB 不能单独撤销 24 MiB 这一步。目标改为 293 MiB 时最低需要 294 MiB，函数按预期报不可行。

| 合成测试 | 满足预算 | 劣于穷举 | 最大额外模拟损失 |
|---|---:|---:|---:|
| 默认贪心 | 6,561/6,561 | 1,215（18.52%） | 0.0008 |
| 贪心 + fill_slack | 6,561/6,561 | 1,026（15.64%） | 0.0008 |

复现规则为六个独立单元 `unit0..unit5`，每单元投影数依次为 `[1,2,1,2,1,2]`，格式均从 iq3_s 到 iq3_xxs，单域 test。每条边的总模拟损失独立取 `{7,10,18} × 10⁻⁴`，与投影数不相乘。初始 990 MiB，目标依次为 `990−12k` MiB，k=1..9。遍历 3⁶×9 个实例，每个穷举 64 个子集。用 2²⁰ 换算字节，损失换回整数比较。**这个比例只描述该构造网格，不能当成实际模型的错误率或 KL 收益。**

### 5.3 推荐的精确求解与复验方式

1. 当前候选最多 17 个，直接计算每种的静态费用和质量代理。按两组、三组、四组分级。先测真实单项与少量配对，若 proxy 排名不可靠，直接测六个两组组合。
2. 扩展后每层作为一个决策单元，枚举合法 GU、D 联合状态。小容量用整数 DP，`DP[i,b,f] = min(DP[i−1,b−cost(s),f_prev]+loss(i,s))`。f 为是否已触发 QX/QA 副本等全局布尔状态。保留回溯指针。纯 IQ 主体可按 4 MiB 格点，额外 scale、padding、arena 和 workspace 不许向下舍入。
3. 将可用显存、类型、形状、GU 同型、分块表、进程峰值与任务门设成硬约束。质量优先，再由实际关键路径耗时决定同质量方案，避免随意相加毫秒、MiB 和 KL。固定候选时用全局状态求一次峰值，不能把互相复用的 scratch 当成 40 份。
4. 只有可加代理目标可由上述 DP 精确优化。组合引发的路由翻转、非线性、稠密层取整和草稿接受率变化会打破可加性。用分层留出的实测配对残差重新估计，最多保留 2–3 个候选做完整现场测量。

## 6. 第二条路径，保护前三层与实现跨格式装载

### 6.1 先测最便宜的因果问题

[谱系回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/qm_f0_20261208/lineage.txt#L12-L60) 抽查的 L1 expert 0 Gate/Up 相对误差约 0.505/0.502，NV 对照约 0.087。L0 和 L2 的 GU 也处于低位。量化误差大可能恰恰是 RCO 判定该层对最终任务影响较低的结果，**不能据此认定 L1 导致 F2 退化**。

| 层 | S 的 GU / D 类型 | GU→NV 增量 | D→NV 增量 | 整层→NV 增量 |
|---|---|---:|---:|---:|
| 0 | IQ2_XXS / IQ3_S | 156 | 34 | 190 MiB |
| 1 | IQ1_M / IQ3_S | 176 | 34 | 210 MiB |
| 2 | IQ2_XXS / IQ2_S | 156 | 62 | 218 MiB |
| 39 | IQ3_S / IQ3_S | 68 | 34 | 102 MiB |
| 前三层合计 | — | **488** | **130** | **618 MiB** |

优先离线回放 L1.GU，计算同一输入下权重变化带来的 GU 输出、SwiGLU、最终专家混合输出误差。若有当前背景下的真实质量损失且 S/X 无恢复空间，再开发单栈选择。以 L1.GU、L1.D、L1 全层、L0.GU、L2.GU、L39.GU 构成诊断，按成本匹配随机层或报告每 MiB 的改善。若只在 R0 背景改善，完整 `@3` 不改善，不投入线上改造。

**容量样例，非推荐模型。** L1.GU→NV 增加 176 MiB。X 的 L14.GU、L5.GU、L4.GU 分别节省 88、72、32 MiB，主体净省 16 MiB，可能刚好被 QX 的 F16 副本吃完，还没算 scale、对齐和性能。三项降位都可能引入质量损失；只在有真实代价数据后再选择供体。若同等质量下唯一可行解要求削减 200K 或三路能力，记录为仅诊断可行。

### 6.2 具体改动点和隐藏成本

| 模块 | 当前约束 | 建议实现 |
|---|---|---|
| [settings.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/core/src/settings.rs#L641-L679) | 环境变量有登记与预设约束 | 使用单独实验配置。新增计划路径须先登记并做负例，保持 `@3` 默认行为不变 |
| [weights.rs 的选择](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/weights.rs#L989-L999) | 以 `experts_gguf.is_some()` 选择整层 IQ 或整层 NV，实际是全局源开关 | 启动时解析 40 个不可变条目，每层 GU/D 独立来源。空计划走原路径，拒绝未覆盖和重名 |
| [NV 栈加载](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/weights.rs#L466-L531) | 每专家 scale、E2M1、E4M3 和 `weight_scale_2` 有布局约束，Gate/Up 大尺度须一致 | 拆分读取、转换、上传和字节计数。仅装选中的栈，不可先上传双份再丢弃。保持 overlay 消费检查，排除 MTP |
| [Planes::select](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/planes.rs#L67-L126) 和 [inspect_iq_planes](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/planes.rs#L129-L173) | QA/QX 是否省掉 F16 依据全部 visit。现离线入口只识别全 GGUF 或全 NV | 运行时与离线报告共用一个解析过的计划和资格函数。输出第一个触发补面的位置与原因 |
| [IQ-S8 类型资格](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/kernels/src/ops/dense.rs#L17-L41) | 低位 IQ 还依赖 LB、T128 和 RAW；NV 不在 IQ-S8 集合内 | 拒绝非法组合，核对实际 f16 副本与各消费者需要，不能强制忽略检查 |
| [路由与 MoE 派发](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/launch.rs#L415-L520) | 1–8 行的 IQ_DQ 按栈判断。预填可分两张工作表，但两种宽度均大于 MMA 且不一致会报错 | 做同输入同算术离线参考，以及真实派发两套实验。报告 tg、td、工作表、回退原因和跨流时间 |
| [GU 融合](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/kernels/src/ops/items.rs#L278-L304) | `launch_mma_swq` 需要 IQ-S8 资格等条件 | GU 改 NV 时关注融合丢失、额外写回和 SwiGLU 再量化；D 单独改变与 GU 单独改变分测 |
| [普通图](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/launch.rs#L819-L839)、[Lazy 图](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/lazy.rs#L23-L32) | 图按形状和录制状态复用，现有键不代表任意权重指针组合 | 一个进程一个计划。若后续允许在线替换，先设计图失效、地址代际、前缀身份和全量状态隔离，首期不支持 |

`@3` 已启用 `IQ_NO_F16=both`、`MOE_NOREP=1`、`SCRATCH_ALIAS=1`。Tmax=4,096 时，任一 NV GU 可能使 QX 恢复 `4096×2048×2=16 MiB`；任一 NV Down 可能使 QA 恢复 `4096×8×512×2=32 MiB`。两项合计逻辑 48 MiB，属于全局一次性成本，跟 [现有复用布局](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session.rs#L938-L984) 的物理峰值要分列。[历史回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_kernels_prefill_20261229/README.md) 中预填改动与去副本同时启用，不能把整个提速归给任何一个开关。

### 6.3 更细粒度的专家与 HiLo 只有在何时才值得做

- 每专家单独调位需要两套紧凑权重栈、逻辑专家号到物理行的映射、原路由权重对齐和输出归并。先用离线误差分析证明同一层内部的异质性显著，比较按层、按分位、随机同字节三组。未获收益不写内核。
- [上游 HiLo CUDA](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/ggml/src/ggml-cuda/ampint-hilo.cu#L1-L35) 将共享 H256 坐标系的 AI 格式按 16 行 slab 分区，输入准备一次，CTA 负责不同高低档，按 `row_perm` 写回。T1、2–16 行和大批次存在专门路径。按专家分桶与矩阵内部行级分组是两个独立问题。
- IQ 与 NV 的激活、scale、解码及寄存器足迹不同，不能直接共享该 H256 预处理。先写分开调用的正确参考，再比较单 Grid 分流。按专家拆时测路由重排和小批次空 CTA；按 GU 行拆时 Gate 与 Up 必须按隐藏通道配对，恢复逻辑顺序后才能送入 Down。
- 覆盖 T=1、2、3、4、5、8、9、16、128、512、4096，记录路由重复度、每层不同专家数、实际加载字节、寄存器/溢出、kernel 时间总和、图内关键路径与每轮提交数。[V3 历史回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_v3_20261221/README.md) 的 DQ4 在 T8 Down 从 18.63 升到 25.29 µs，挑最快变体的和也仅省 0.066 ms/轮。禁止只换排列重复旧实验。
- 以同质量、同精度方案的分开调用为比较对象。沿用 [最近的小核筛选线](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/CHANGELOG.md#L80-L84) 时，净省至少 0.07 ms/轮才值得进入速度组合。若唯一收益是使不可部署的质量改动变得可部署，要另设容量目标，不能声称提速。

## 7. 第三条路径，用冷 KV 解决三路长上下文驻留

### 7.1 先核实瓶颈，再决定是否量化

[旧版并发基线](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_conc_base_20261229/README.md) 证实三路运行时，排队可能使已获服务的两路看起来更快。三路 100K 合批时等其他会话预填约占解码阶段 27%。这些是旧版证据，不能直接归因当前 `@3` 的 170K 延迟。[m1.py](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/conc/m1.py#L12-L16) 的 170K 是从约 142,000 起逐步增长 12 次的场景标签。`N_y3` 复用步骤 n=36 的 P90 为 2,461 ms，窗口内 n=34 为 2,447 ms；全请求行包含 39 次请求，但首字统计仍为 36 次。按原始定义分别报告，不混用分位数。

先测 `@3` 的 3×129K、3×170K、170K+2×64K、3×100K 以及单会话 204,800。逐请求记录实际 prompt、旧状态位置、池的空闲/已映射页、可回收 lane、准入原因、HostMove 字节及耗时、预填排队、prefill、首次 decode、首字和整个请求停顿。若大部分慢请求始终驻留且耗时来自预填竞争，先处理调度。只有出现与超预算相符的等待、换出或重载，才把压缩当作解决 TTFT 的主路径。

### 7.2 依据 @3 页布局重算

[StateSizes](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session.rs#L813-L831)、[F16 键的存储长度](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/kernels/src/qwen4.rs#L26-L41)、[PoolLayout](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/state.rs#L211-L296) 与 [CPU inspect_pool](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/state/inspect.rs#L24-L101) 共同约束页数。假设 cap=206,848、Tmax=4,096、FP8 KV、F16 block key、DFlash2 ring 40 MiB、页 2 MiB、每槽一个池内 checkpoint，无前缀共享。旧单测中 fixed=408 MiB 使用 F32 索引，不能照搬。

| 每槽项目 | 静态估算 |
|---|---:|
| FP8 scales / raw ring / F16 block key | 31.5625 / 20.0146 / 126.25 MiB |
| GDN / PLE / draft ring | 62.8125 / 0.28125 / 40 MiB |
| 固定项合并按页取整 | 282 MiB |
| 一个 checkpoint，含 GDN、PLE、draft ring 与少量 raw tail | 104 MiB |
| K/V 主体 | 10 层 × K、V 两个区域 × 每行 512 B，每增加 4,096 行 40 MiB |

对同一槽恢复时令 `n=min(206848,max(prompt,old)+ahead)`。静态需求为 `386+40×ceil(n/4096)` MiB。启动另有第二个 checkpoint 的单槽满容量检查。运行时 [room_balance](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/api/src/qwen4engine/residency.rs#L1352-L1383) 还要考虑后台类别、正在迁移的会话、预留增长与可驱逐状态，不能将同一份 ahead 重复计入。

| 每槽实际 token，old ≤ prompt | 三槽含 4,096 行预留 | 对 5,840 MiB 池的余额 |
|---:|---:|---:|
| 129,000 | 5,118 MiB | +722 MiB |
| 155,648 | 5,838 MiB | +2 MiB |
| 170,000 | 6,318 MiB | **−478 MiB** |
| 174,080（170×1024） | 6,438 MiB | −598 MiB |
| 204,800 | 7,278 MiB | −1,438 MiB |

单独取消 170,000 的 ahead 仍需 6,198 MiB，缺 358 MiB。少留预留区不能单独解决问题。每次以实际 page granule、草稿配置和 inspect 输出重算。若配置和上述假设不一致，附带脚本只用于复现本文算例。

### 7.3 SJ-KVaRN 真正可借用的部件

[标量记录定义](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/ggml/include/ggml.h#L3404-L3413) 中，每个 KV 头按组封存旋转后的 K、V。K 使用每通道 scale/zero 与每 token 因子，V 使用每 token scale/zero 与每通道因子。[默认字段](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/common/common.h#L955-L970) 有 128 个 sink、4,096 行尾、F16 sink、Q8_0 staging 和可调整的 tail，具体预设会覆盖。

按 D=256、G=128、K/V 均 4bit 的标量记录推算：

- 两者有效载荷 `2×128×256×4/8=32,768 B`。
- FP16 元信息 `(3D+3G)×2=2,304 B`。
- 每组一个头 35,072 B，平均每个位置每头一对 K/V 为 274 B，折合 4.28125 bit/值。10 层、2 头共 **5,480 B/token**，比 FP8 主体 10,240 B/token 少 46.48%。不含未封存区、描述符和瞬时空间。
- Astral 的 [QSA 参考](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/qsa_ref.rs#L7-L14) 以 4 个位置一块，2,048 是位置预算，即最多 512 个完整块再加未满块尾。可借用上游 [四行同组读和跨界处理](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/ggml/src/ggml-cuda/fattn-sjkvarn-qsa-fused.cu#L158-L206)，尽量复用同组元数据。总上下文增加不会使稀疏注意力每次都扫描全部 K/V，因此容量收益不能换算成解码提速。
- [Qwen4 选择分支](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/src/models/qwen4exp.cpp#L4178-L4225) 中 `GGML_CUDA_Q4_SJQSA_FUSED` 默认关闭，并有 T=1..8、头维、FA、掩码、设备和缓存要求。[CUDA 支持检查](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/ggml/src/ggml-cuda/fattn-sjkvarn-qsa-fused.cu#L956-L1043) 只接受特定尾部类型，排除该处 FP8 尾、部分多流及 resident 路径。上游采用 4bit KV 不能证明走了这一专用融合核。
- 当前 Astral 冷区若从既有 FP8 重新压到 SJ，会出现二次量化。分别测 `浮点原始→SJ` 与 `浮点原始→FP8→SJ`。若启用旋转要验证 Q 和 K 的基底配套、V 输出回到正确坐标，不可对同一向量重复施加 RoPE。

### 7.4 只封一小段，能否先解决 170K

**建议的布局算例。** 每槽保留至少一个完整头页和一个尾页，取中间 12 个 4,096 行的稳定冷页，共 49,152 token。三槽策略相同，原来的 FP8 scales 仍按固定项收费。每层将这段 K、V 与两头的数据放在一个连续冷区。

| 项目 | 估算 |
|---|---:|
| 每层原始 12 页 K + 12 页 V | 48 MiB |
| 每层压缩主体 | 548 × 49,152 B = 25.6875 MiB，按 2 MiB 页取整为 26 MiB |
| 单槽 / 三槽净省 | 220 / **660 MiB** |
| 三路 170,000 估计需求 / 余额 | 5,658 / +182 MiB |
| 三路 174,080 估计需求 / 余额 | 5,778 / +62 MiB |

**页内布局决定成败。** 若每层每 4,096 行都独立按 2 MiB 取整，2.140625 MiB 会向上到 4 MiB，容量收益归零。若分三个 4 页小段，每段到 10 MiB，每层共 30 MiB，三槽仅省 540 MiB，170,000 余 62 MiB，174,080 仍缺 58 MiB。建议对照连续 12 页、4 页分段、16 页连续三臂。先完成真实增长轨迹和封存峰值模拟，不能只看稳态。

[BlockPool::new](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/gpu/src/vmm.rs#L178-L201) 启动就分配物理页。即使连续冷区让池内腾出 660 MiB，保持 5,840 MiB 池也不会自动增加权重空间。若拿其中 176 MiB 给 L1.GU，在 170,000 算例里仅剩 6 MiB，未计 QX 补面和瞬时工作区，显然很难成立。先保三路，再测能否显式缩池。**不要把 660 MiB 同时记作 KV 和权重收益。**

### 7.5 实现顺序与正确性边界

1. **K0，页模拟。** 只对历史与新采集的长度/驻留事件重放，模拟封存开始时机、目标页预留、复制峰值和中途取消。附带脚本仅覆盖等长稳态。若第三槽在第一次封存前就准入失败，改成较早分段或提前预留，先不用 GPU。
2. **K1，影子编码。** 不回收 FP8，先对离线样本或缩小上下文的独立进程生成影子冷区。分别只量化 K、只量化 V、两者量化，保持 FP8 头尾和 F16 索引。固定同一批 Q、选中位置与顺序，测各层误差、关注质量、NaN 和最坏样本。下一步放开 QSA 和自由路由，观察跨层累计影响。
3. **K2，读通路。** 先做低效精确对照，将选中的压缩行还原成浮点，验证位置索引、头映射、mask、跨 128 分组边界、尾部和空块。再做 4 行联合读取和融合，避免完整长上下文解压。对 prefill、单 token、verify、多会话行表均加路径命中计数，禁止静默走全量 dense。
4. **K3，页生命周期。** [SlotMem 与 map_rows](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/state.rs#L125-L174) 用连续前缀高水位，不能在中间直接 unmap 后继续沿用 `rows`。必须独立冷区或显式分段表。描述符含 slot、layer、页范围、物理位置、格式、旋转、有效行、generation、引用计数和完成事件。按“已提交 FP8 → 封存中 → 双份可读 → 读者切换完成 → 旧页可回收”执行。任一步失败只要旧页仍完整就回退；旧页已释放时必须从有效副本恢复或冷重建。
5. **K4，事务、停放与恢复。** 草稿拒绝行、未决 Lazy 状态、被前缀引用的页不能提前覆盖。[停放与恢复接口](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/state.rs#L1424-L1460) 连同 checkpoint、trim、HostMove、共享前缀、取消和图重放都要识别版本。恢复时禁止拿当前滑动尾假装旧边界仍有效，参照 [上游对历史尾部的处理](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/src/llama-kv-cache.cpp#L9111-L9144)。发生地址代际变化必须重建图或使用稳定地址下的描述符。严禁访问未映射的 VMM 页。
6. **K5，端到端。** 对照 FP8、只改池参数、只改冷区、只改专家、联合方案。测 3×129K 的保护门与 3×170K 的提议目标。若压缩需要反复换入、只改善内存数字或损害任务质量，保留容量研究结论，关闭生产候选。

## 8. 实验矩阵、统计与验收

### 8.1 执行队列

下列编号是本方案的拟议编号，不替代台账已冻结的任务。`NOT_RUN` 表示还没有在对应目标资产与现场执行。各阶段只推进通过前置条件的分支。

| ID | 状态与资源 | 操作与对照 | 交付与决策 |
|---|---|---|---|
| AMP-00 | 已完成本次桌面复算 | 两张公开表、S/X 预算、dKL 合成网格和池尺寸 | 见第 3、5、7 节。不给生产标 PASS |
| AMP-01 | NOT_RUN，CPU | 固定已安装、main、模型各分片、overlay、私有草稿、词表和配置身份；验证两份本机完整头部 | `identity.json`、`headers.json`、`tensor_sha.tsv`。任一不合停止重算 |
| AMP-02 | NOT_RUN，CPU | 构建仅专家 GGUF，先 S 原样回环并测错例，再生成 B、A 系列清单 | `manifest.json`、逐 tensor 回读和失败用例。通过后才上 GPU |
| AMP-03 | NOT_RUN，GPU | 以未改 `@3` 做既定 M4 基线；对照实际启动配置重测 F2 及私有易混淆符号开发集 | 区分旧问题、当前问题与客户端失败。若 M4 出现服务或协议故障，暂停量化上线比较 |
| AMP-04 | NOT_RUN，GPU | S 原文件与 S 重封装，同进程版本，独立启动。覆盖长短输入、graph、lazy、共享前缀 | 自检、同输入逐位、续接及内存一致。失败只修打包或证据 |
| AMP-05 | NOT_RUN，GPU | 两个单独升档 + 六个独立供体 + 六个两组配平 + 基线，共 15 个唯一配置，分批依次筛选 | 全部用同一小开发集、同一隔离预算；B 先于 A，单边损害显著可提前止损 |
| AMP-06 | NOT_RUN，CPU→GPU | 有先验时在看 AMP-05 标签前冻结排名。额外测其余降档边以检验代理；有信号再做 C、D | `edges.tsv`、`ranking.json`、未测/无效清单。禁止用已见结果反向定义命中 |
| AMP-07 | NOT_RUN，GPU | 最多两个开发候选，冻结一个主候选做新留出 F2、E1、长文档、工具、任务 v2 与并发 | 只同一完整配置通过全部门后建议部署。证据不足保留原版 |
| AMP-08 | DEFERRED | S/X 无法覆盖高价值层，且单层回放显著改善后，才做 L1.GU 跨格式和供体 | 明确新增 FP16 面、实际 peak、调用路径、供体代价 |
| AMP-09 | NOT_RUN，CPU 优先 | 重放实际驻留事件及冷区布局与分段，找出超预算时刻 | 和 AMP-01 并行。K0 不通过不写 K1–K5 |
| AMP-10 | DEFERRED | 按 K1–K5 推进，先独立 KV、独立 IQ，再做 2×2 联合 | 仅在 3×170K 真实改善、质量及 129K 无退化时保留 |
| AMP-11 | DEFERRED | 小范围专家分桶、HiLo、尺度修正、草稿与 PLE | 需要新的因果证据，每条独立立项 |

**最低成本的首个 GPU 窗口。** 先跑未改版本的已有待验事项，保存同一版本 M4 和 F2。之后做 S 回环，再用 B 系列一个四臂试点，关闭诊断采集后复查端到端。若 U 无改善且其他供体均预测伤害明显，停止 B 并验证 A1；若两项都无信号，调查早层与现行任务缺口是否相关，不要直接扩大新格式开发。GPU 工作串行，不与已安排的 HC 12 位新种子复测共享同一次候选。

### 8.2 数据、样本量与归因

| 集合 | 使用方法 | 主要看什么 |
|---|---|---|
| 旧 F2 192 题 | 保持深度、种子、模板、工具、思考档和上限，作为复现与开发集 | 逐题对比，区分两臂都对、仅 A 对、仅 B 对、都错 |
| 新 F2 留出 | 建议每深度至少 256 个不重叠新样本，共 768，分开命名空间与模板族；按开发集实际差异率决定是否扩大 | 配对通过率差、分层区间和混淆类型。只让冻结候选进入 |
| 日常编程 | Java 类/重载/泛型、配置项、SQL 表和列、JSON 参数名；受控近似名与不混淆的负对照并存 | 精确定位、编译或测试结果、错误选择的相似对象、无效调用 |
| 真实代理 | 项目/会话/日期隔离的私有回放，工具定义密集与稀疏分开 | 每轮提交数、拒绝率、工具成功、每解一题秒数 |
| 长文档 | 8K、32K、128K、200K 及历史 200,704 点，近端、中间、远端证据分别报告 | NLL、检索、needle、QSA 选中块交集、首次翻转位置 |
| 并发 | 单路、3×100K、3×129K、3×170K、170K+2×64K；同一历史、到达顺序及冷热区分 | 首字、停顿、每路速率、总完成时间、排队时长、池和物理峰值 |

**统计建议。** 同一题使用相同采样配置和配对种子。固定模板对照用 McNemar 精确检验或不一致对上的精确符号检验，并报告绝对百分点差。重复用户、同题多次或同一长对话内的位置按题、模板族或会话成簇重采样，不把每个 token 当独立样本。固定一次主检验，若多个候选共同做确认，用 Holm 修正或另增独立确认集。完整报告原始正确数、配对表与区间。

以旧差距约 7.3 个百分点为背景，恢复一半约 3.65 个百分点。若不一致率 q=0.15、单侧 α=0.01、功效约 80%，独立配对的粗估 `n≈(2.326+0.842)²q/0.0365²≈1,130`，相关样本还需放大。因此 768 只是起步规模；先用开发集或盲态不一致率估计并冻结最终 n，再打开确认结果。不可边看 p 值边增样。主基线若与历史不同，以当前差距为准。差距不为正或不稳定时，不使用“恢复比例”作门。

**F2 的新目标。** 令当次 `g = acc(R0) − acc(S@3)`。当 g 为正且预先认定有业务意义时，要求候选提升点估计至少 g/2，并且相对 S 的配对改善有证据。R0 可在单独可容纳的诊断配置中运行，必须注明背景差异；若无法对齐，不计算恢复比例，改用预先冻结的绝对目标。以旧 165→178 为例，恢复一半要达到至少 172/192，这只是解释算式，旧题不能作为唯一确认。

### 8.3 线上入选条件

| 类别 | 建议验收口径 | 来源与例外 |
|---|---|---|
| 资产与功能 | S 回环 120 个 payload 一致；候选自检、HTTP、工具 schema、取消/恢复、前缀隔离全部通过；无 panic 或驱动告警 | 量化候选不要求和 S 自由输出逐位相等。候选自身的优化路径应与同候选参考匹配 |
| 历史数值保护 | 保持同口径时 E1 对 R0 的 95% 上界 ≤1.020、8 组分别 ≤1.030、长文档各点 ≤1.040、needle 28/28 | [原 H3 设计](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/research/20261208/quant-migration-review.md)；需并列当次 S、候选和 R0。若新背景基线已越线，先定位，不能临时放宽 |
| 实际质量 | 预注册主目标改善，非思考/思考分别报告。v2 与同版本 S 比较，同时对照冻结基线 | 建议额外设非劣界 −3 个百分点，以按题重抽 95% 下界判断。未排除更大损失应写证据不足，不能靠“区间含 0”证明等效 |
| 固定回放 | A–B–B–A，每次独立启动。A/A、B/B 均在 0.99–1.01，建议 B/A 95% 上界 ≤1.01 | [原验收规则](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_20261229/rules_cand.txt)。宣称速度提升另按任务说明的比值 ≤0.99 且上界 <1；HC 的 <0.99 专门门槛不自动移用 |
| 每解一题模型耗时 | 使用所有尝试的模型秒数除以成功数，包含失败成本；相对冻结 v2 点估计 ≤1.05，给出相对当前 S 的区间 | 不把减少思考或提前答错算提速。另报墙钟、token、工具等待和超时 |
| 显存与服务 | 最低空闲 ≥1,024 MiB，保留 206,848 单路容量、Tmax=4,096、三路 129K 既有门，失败请求数为 0 | 从加载、图捕获、长预填到切换恢复完整采样。若展示更小配置只能作诊断 |
| KV 专项 | 3×170K 复用首字 P90 目标 ≤1,500 ms，同时 129K 的停顿、首字和任务不退化 | 这是新探索目标。未通过不能声称解决三路问题 |
| 真实客户端 | 按 [M4 原规则](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_cand3_deploy_20261230/rules_m4.txt) 完整复验 | 3 组各两轮，每轮主会话加两个新子代理，有真实三路同时在途。所有响应完整且 200，工具调用协议全对，至少 5/6 轮内容全过，网关 HTTP 无失败 |

**任务级测试必须区分变更性质。** [taskbench 说明](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/taskbench/README.md) 的 v2 是 55 题，冻结参考 `52f00d6` 共 238/275，不能和 v1 的 249/275 混比。[v2 冻结报告](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_taskbench_v2_20261228/README.md) 记录了同版波动。量化候选先完整三遍，按预注册条件不明再补至五遍，先做 `tb_preflight.py` 再合并与比较。预留约 1.3 GPU 小时/遍，三遍约 3.9 小时，五遍约 6.5 小时。额外 A–B–B–A 约 1.6 小时，候选单侧预算合计约 5.5–8.1 小时，不含重新跑基线、M4、F2、构建和故障处理。把完整门留给一个冻结候选。

### 8.4 回执与停止规则

实验清单建议采用以下字段。新路径只为示例，当前未在仓库中创建。

~~~text
ledger/tools/q4/results/amp_YYYYMMDD_<id>/
  rules.md                 预先写明候选、对照、数据切分、阈值和停止规则
  identity.json            提交、构建、预设展开、资产/语料哈希、设备信息
  tensors.tsv              层、栈、原始类型、来源、字节、偏移、tensor hash
  plans.json               约束、分配、损失来源、未满足条件
  numerical.jsonl          按文档的 NLL、KL、路由、QSA、异常计数
  replay/  tasks/  loads/  按原台账口径保存原始输出与预检结果
  memory.csv               加载/捕获/预填/解码/迁移的池与物理峰值
  verdict.md               结论、反例、局限、恢复检查、下一步
~~~

原始私有内容与敏感标识留在受控实验目录，台账提交去标识汇总和指向受控证据的哈希，不上传模型与真实客户日志。保持 [执行合同](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/AGENTS.md) 中已有状态词与单卡串行约束。一次只改一个变量，生产路径不覆盖。对固定输入不一致、映射错误、NaN、驱动告警、OOM、工具协议错误，立即停止该候选并保存第一处失败。对没有收益的优化，按已有停止规则最多两轮有数据支持的修正。

**回滚策略。** 当前工作没有部署动作。实验分支由独立文件、独立进程和端口隔离，终止实验后重新加载原 `7d786405 @3` 及其 S、overlay、草稿和词表，清空新权重衍生的会话状态与图，不承接新格式缓存。生产服务是否启停由当时现场和用户授权决定。已安装版本的历史后备为 `37de801 @1`，只能按原换版回执成套回滚，不能把维修期的停止状态误判为需要自动启动。验证二进制身份、设置、空闲显存、自检、HTTP 与网关，保留回滚结果。

## 9. 暂缓项与重开条件

### 9.1 守住质量的离线微调

[上游行尺度类型判断](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_kl_polish.cpp#L72-L88) 和 [训练对象筛选](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_kl_polish.cpp#L2716-L2736) 只允许特定 slab16、S4G64、AITVL 等编码，冻结 HiLo 的 .hi/.lo，排除输出头和 embedding 的行尺度。可训练 norm、可选 bias 与专家 IQ 码字是不同对象。上游 [KL256+tail 与全词表 KL](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/tools/amp-quant/amp_kl_polish.h#L166-L174) 明确指出，合并尾部概率只能得到下界。对代码符号和工具参数，尾部差异尤其值得检查。

若前述实验已定位一个敏感栈且拥有同源高精度教师，另立小实验。先固定所有其他变量，只允许在现有 block 的合法参数空间内重选尺度或邻近合法码字，按原有 decode 规则逐块回读。比较原版、只调尺度、只改 norm、联合四臂。训练、早停、独立通用文本回滚和最终任务留出互不混合。报告全词表 KL、决策边界、E1、工具任务与每层失败统计。若必须新增在线算子，重新归为运行时方案。**目前不能声称已有工具可为 S 零成本修复。**

### 9.2 DFlash2、MTP、PLE 和专家分层

| 方向 | 新核实的限制 | 何时重开 |
|---|---|---|
| DFlash2 Q4/Q5 | [当前草稿矩阵](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/draft.rs#L40-L61) 有 Q6 TC 路径，[设置](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/core/src/settings.rs#L160-L171) 只接受 bf16/q8/q6。[私有草稿回执](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/results/q4_draft_hc_20261229/README.md) 的 97.7% 一致和约 1.4% 剩余空间针对特定样本 | 新权重明显降低每轮有效提交数时，先找草稿分布漂移。只在真实可节省的设备字节足够或每 token 代价有可测空间时做，保留同一私有草稿对照 |
| MTP 连续图 | [上游链图](https://github.com/JakeATX/llamAmpere/blob/02d215076a65144024069d2246ea4d80d774cd22/common/speculative.cpp#L4694-L4710) 对 Qwen4 有单序列、长度和共享状态限制。Astral [enable_pool](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/state.rs#L1144-L1152) 明确排除 MTP，[lazy_on](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/session/lazy.rs#L180-L186) 也要求无 MTP | 仅做独立单流参考。不要作为当前多路服务的透明后备。若测试采样，逐请求隔离有偏与保分布方案 |
| PLE 压缩 | [当前权重格式](https://github.com/lkyprogramer/inkling-4090-engine/blob/f2c4427d8aa8443ec83c6bda3c558836932d2991/crates/model/src/qwen4/weights.rs#L199-L211) 与上游表不同，约 20.02 GiB 是 PLE 加 embedding 的主机口径。表量化、裁剪、PLE 投影量化完全不同 | 先记录 HostPark、内存水位、重大缺页、查表耗时与 H2D。只有主机内存压力影响实际会话才测，不能将其算作 GPU 约 10 GiB 增量 |
| MoE SSD/CPU 热冷缓存 | 当前主干专家常驻 GPU，迁出会引入独立的数据搬运和抖动 | 仅在目标改为更大模型、专家不再能常驻时重评 |
| 全套 AI+ 格式 | 含旋转、trellis、专用行布局和运行时算术。不能把 ATX 主文件直接传给 `from_iq` | 先以同源、同字节、同采样、同 PLE 比较独立质量上限。证据显著超过已有 IQ 路径后再做单算子试验 |

所有投机路线用 `(草稿 + 校验 + 提交 + 调度的实际关键路径耗时) / 实际提交 token 数` 评价，并列任务通过率。不能用单轮耗时替代端到端收益。[12 月 29 日 HC 复测记录](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/CHANGELOG.md#L9-L16) 已出现每轮少 4.7% 时间、产出也少 4.1% 的情况。该实验按已有计划另行处理。

### 9.3 最终决策表

| 观察 | 动作 |
|---|---|
| `@3` 缺口未复现，可用任务无受损证据 | 关闭专门修复 F2 的工作，保留预算分析。并发可独立推进 |
| B 或 A 在新留出集和任务门都通过 | 首选独立专家资产和现有内核。暂不引入新格式 |
| S/X 组合无收益，L1 单独改善显著 | 寻找可承受的供体与全局副本预算，做单栈 NV 加载 |
| 公开地图无法优于自有业务统计 | 停止拉取更大地图，保留本地诊断 |
| 真实瓶颈为排队，常驻率已经充足 | 优先修调度，KV4 暂缓 |
| 冷区增加池内余量但缩池后达不到三路目标 | 将其限定为并发方案，不能再承诺额外专家空间 |
| 新增能力需要改 CUDA，但端到端证据不足 | 保持已安装权重及执行路径，记录 `NO_BENEFIT` 或 `DEFERRED` |

## 附录 A　随附只读复算脚本

`amp_qwen4_audit.py` 使用 Python 3.9+ 标准库，默认内置从公开分配表提取的两组 40 层格式统计。只读，不联网，不加载权重正文，也不运行 GPU。输出 JSON，未匹配时退出码 2。脚本不是打包器，也不验证本地权重的真实内容和来源。

~~~bash
# 公开表复算。第二条增加每槽连续封存 12 个 4096 行区段的估算
python3 -B amp_qwen4_audit.py
python3 -B amp_qwen4_audit.py --prompt 170000 --ahead 4096 --cold-pages 12
python3 -B amp_qwen4_audit.py --prompt 174080 --old 174080 --cold-pages 12

# 本机比对。先在独立实验目录定义 LEDGER、S_GGUF、X_GGUF、AUDIT_PY
# LEDGER 指向 4090-report 中的 ledger 目录，两个 GGUF 指向含主干专家的分片
work=$(mktemp -d)
python3 -B "$LEDGER/tools/q4/gguf_head.py" "$S_GGUF" full > "$work/s.txt" &&
python3 -B "$LEDGER/tools/q4/gguf_head.py" "$X_GGUF" full > "$work/x.txt" &&
python3 -B "$AUDIT_PY" --headers "$work/s.txt" "$work/x.txt" --cold-pages 12
~~~

本机导出方式基于 [gguf_head.py](https://github.com/lkyprogramer/CodexGame/blob/649b6a0673e252129d13d7928561bf93d5351a56/ledger/tools/q4/gguf_head.py#L21-L43)。只接受可信本地文件的完整 `A` 行导出，显式排除第 40 层 MTP。输出的 `header_text_sha256` 仅标识两份文本，另行记录原始 GGUF 的完整哈希。头部不同必须重算清单，不得将脚本快照强套给实际资产。

已验证的期望值与负例：

- 默认 S=12,512、X=11,548、NV=17,280 MiB，28 组差异，17 个非基线等字节方案。输入两张公开表转出的模拟头部得到相同结果。
- 三路 129,000 / 155,648 / 170,000 / 174,080 / 204,800 的预算分别为 5,118 / 5,838 / 6,318 / 6,438 / 7,278 MiB。170,000 加 12 个连续冷区段的余额为 182 MiB。
- 缺一条、重复一条、格式与快照不同、维度错误、不支持的类型、超长输入或冷区超过可用范围均被拒绝。未用真实用户 GGUF 替代上述模拟输入。

## 附录 B　复现独立分配函数的合成测试

该部分可选，和随附的容量复算脚本彼此独立。在固定提交的 llamAmpere 源码树外新建临时目录，把下面两段分别保存为 `check.cpp` 和 `grid.py`。`SRC` 指向已核验的 llamAmpere 源码根。只编译分配函数，测试不需要模型和显卡。驱动内的 abort 哨兵确保不会无意间调用未链接的上游格式策略，本测试不能证明格式兼容或替代完整构建。

~~~bash
Q="$SRC/tools/amp-quant"
g++ -O1 -ffunction-sections -fdata-sections -std=c++17 \
    -I"$Q" -I"$SRC/tools/ai4-v3-encode" -I"$SRC/ggml/include" \
    -c "$Q/amp_dkl_alloc.cpp" -o dkl.o
g++ -O1 -std=c++17 -I"$Q" -I"$SRC/ggml/include" \
    -Wl,--gc-sections check.cpp dkl.o -o check
printf '2 12 1 1 10 2 18\n2 24 1 1 10 2 18\n2 37 1 1 10 2 18\n' | ./check
python3 -B grid.py
~~~

~~~cpp
#include "amp_dkl_alloc.h"
#include "amp_mckp_alloc.h"
#include <cstdlib>
#include <iostream>
#include <cstdint>
#include <vector>
#include <algorithm>
namespace amp {
bool amp_fmt_is_allowed(ggml_type,const std::string&,int64_t,bool,std::string*) { std::abort(); }
}
using namespace amp;
int main() {
  const uint64_t M=1048576;
  int n,slack;
  uint64_t need;
  while(std::cin>>n>>need>>slack) {
    std::vector<AmpDklEdge> e(n);
    AmpDklOptions o;
    o.fill_slack=slack;
    for(int i=0;i<n;i++){
      int copies, cost;
      std::cin>>copies>>cost;
      auto& u=e[i]; u.unit_id="unit"+std::to_string(i);
      u.format_cur="iq3_s"; u.format_next="iq3_xxs";
      u.bytes_cur=110*copies*M;u.bytes_next=98*copies*M;
      u.delta_kl_by_domain["test"]=cost*1e-4;
      o.target_bytes+=u.bytes_cur;
    }
    o.target_bytes-=need*M;
    auto r=amp_dkl_allocate(e,o);
    if(!r.ok) {std::cout<<"error "<<r.error_msg<<"\n";continue;}
    std::cout<<r.met_target<<" "<<r.total_bytes/M<<" "<<r.total_delta_kl;
    for (auto& u:r.units) if(u.step_idx) std::cout<<" "<<u.unit_id;
    std::cout<<"\n";
  }
}
~~~

~~~python
from itertools import product
import subprocess
def grid():
    for cc in product((7,10,18),repeat=6):
        for need in range(1,10):
            yield cc,need
mult=(1,2,1,2,1,2)
def opt(cc,need):
    return min(sum(c*x for c,x in zip(cc,m)) for m in product((0,1),repeat=6) if sum(c*x for c,x in zip(mult,m))>=need)
for slack in (0,1):
    inp=''.join(f'6 {12*k} {slack} '+ ' '.join(f'{x} {y}' for x,y in zip(mult,c))+'\n' for c,k in grid())
    out=subprocess.check_output(['./check'],input=inp,text=True).splitlines()
    assert len(out)==6561
    delta=[]
    for (c,k),line in zip(grid(),out):
        ok,mem,cost,*units=line.split()
        assert ok=='1' and int(mem)<=990-12*k
        delta.append(round(float(cost)*10000)-opt(c,k))
    print(slack,len(delta),min(delta),max(delta),sum(x>0 for x in delta))
~~~

预期输出的五列为是否回填、实例数、最小额外代价、最大额外代价、劣于穷举的数量。代价单位为 10⁻⁴。实际运行时把依赖头文件放入同一个临时目录，分配函数源码未修改。

~~~text
0 6561 0 8 1215
1 6561 0 8 1026
~~~

## 附录 C　首批验收清单

- [ ] 核实 `7d786405 @3` 是否仍是现场已安装版本，核对服务状态、租约、构建和资产哈希。
- [ ] 固定并验证本地 S/X 全部主干专家，生成 17 个选择清单，明确同型张量仍保留 S。
- [ ] 建立只读的公开校准目录与来源记录。拿不到原始地图时，先完成不依赖地图的对照。
- [ ] 独立打包工具通过 S 回环、坏输入、全张量 hash 与加载器回读。
- [ ] 在未改版上完成既有 M4 与当前 F2 基线，冻结候选、数据、门槛和否决条件。
- [ ] 先 B 后 A，按四臂量出升档、降档、组合和交互；只把冻结候选带入确认集。
- [ ] 对照 `@3` 的真实多路事件与静态模拟，明确慢请求来自哪里，再决定是否开发冷区。
- [ ] 完成真实任务、长文档、工具和并发复验，保留回执与回滚验证后再决定是否部署。

**结论。** 当前最便宜且能被反例推翻的研究，是让已有 IQ 权重在相同总字节下重新分配，并用真实业务测出收益。上游校准地图必须证明它能挑对供体；新内核必须证明它解决了已知的格式成本；冷 KV 必须证明它消除了实际的驻留等待。三项可以独立失败，不应捆绑验收。
