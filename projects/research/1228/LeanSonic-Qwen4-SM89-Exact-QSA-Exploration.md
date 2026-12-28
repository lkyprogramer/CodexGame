# LeanSonic 精确 QSA 选块与 FP32 索引分层：RTX 4090 独立探索方案

**2026-12-28 | Qwen4-35B-A3B | SM89 | 技术储备 / 只读审计 | 版本 1.0**

> 目的不是把 LeanSonic 的 Blackwell 内核移植进 Astral，而是验证：在不改变 Qwen4 原生选块、FP8 KV、采样及投机语义的前提下，是否可以少读索引、少分配索引、降低长上下文验证轮时间，并让一个 200K 主会话与两个短会话更容易共存。本文是可以独立派发给实现 Agent 的探索合同，不是已完成改造；没有启动 4090、改生产服务、权重、配置或现有台账。

> **12 月 28 日接入修订**　[总路线 11③](../1226/README.md#r11) 复用第三批短历史候选。LS02 先用[整页反例](#ls02-pages)查准入，LS03 先做区间负控。以下各项的开工优先级以[跨专题排序](README.md#order)为准。

## 1. 结论和优先级

本项目能借用的是低成本检索、保守区间与原值复算。**FP32 是块键存储格式，精确性以每条原分派的实际结果为准。** 现有小行 FP32 运算和大预填 MMA 的舍入不同。先覆盖一种明确的分派，其他分派完全保留。外部 FP16 结果不能证明本机等价。

| 优先级 | 模块 | 真正可交付的结果 | 开工条件 |
|---|---|---|---|
| P0 | LS00 身份、路径、开销对账 | 固定主线/部署/草稿，确认哪些索引耗时在关键路径上 | v524 01–05 |
| 复用 | LS01 原精度短历史旁路 | 复核已有 `QSA_KEEP_ALL` 候选的逐行省算与实际暴露 | v524 11③，核自测和性能待验 |
| 条件 | LS02 FP32 索引按使用长度映射 | 先比较整页布局能否改变准入，再考虑修改映射 | 04/07/12，先排除不必要的旧历史回迁 |
| 离线 | LS03 同槽精确区间选择 | 小输入反例先行，按真实分派检验保守性、剪枝率和回退 | LS00 给出开销，再申请真实形状采样 |
| P1 | LS04 精确分位平面索引 | 原 FP32 比特可完整恢复，尽量不读低位平面 | LS03 有足够真实上界，优先于 CPU 原索引常驻 |
| P1 | LS05 GPU INT8-g16 过滤 + FP32 原值精排 | 同卡双表、按行/按段剪枝；可能降流量但通常增加显存 | LS03 + 头部时间预算 + 真实余量 |
| P2 | LS06 冷索引主机分层 | 已有热索引与宿主 FP32 的安全读回、代价预测、回退 | 只有准入有真实瓶颈并且前面不足；绝非默认 |
| P1 | LS07 状态提交、恢复和多行验证 | 压缩表生命周期与原 KV/索引同一代次，8 行共用读取不合并语义 | 03/04/08 已有门通过 |
| P0 | LS08 验收及决策 | 逐位、任务、吞吐、容量四类证据分别通过 | 所有候选独立回滚、最后才组合 |
| P2 | LS09 条件研究：更细两级阈值 | 区间上界仍太松时，试 group-aware bound 或精确 witness | 不扩大上下文/不修改 top-k/不降低质量 |

[推断] LS01、LS02、LS03 分别回答短行冗余、驻留容量和长行打分成本。三者独立否决。容量有余时停止 LS02，真实打分占比不足时停止 LS03 后的 CUDA 原型。若通过，只从 LS04 与 LS05 选一个。保留 F2 质量、混载和原定第四批的顺序。

### 1.1 证据级别

- **事实**：直接读取固定源码/回执、台账或独立 CPU 数学测试所得。
- **估算**：由字节、次数、带宽、公式推导；不是实际 4090 速度。
- **待验证**：新方案设计、实验参数和拟定晋级线。任何推荐进入原型不等于建议进入生产。
- 对这项优化必须答出三个问题：实际选块是否逐项相同；实际运行的内核和关键路径是否节省；新增或节省的物理页是否真的改变准入。任何一项缺证据不要给收益承诺。

## 2. 固定版本及外部证据

| 数据源 | 固定版本 / 证据 | 用途 |
|---|---|---|
| LeanSonic | [v3.13.0 release](https://github.com/tjm8874/LeanSonic/releases/tag/v3.13.0)，tag commit 7fb041a | 2026-12-27 新功能 |
| 精确 QSA PR | [#1588](https://github.com/tjm8874/LeanSonic/pull/1588)，head [4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a](https://github.com/tjm8874/LeanSonic/tree/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a) | 原始实现、测试和设计 |
| 外部实测 | [qwen4_1567_qsa_int8_exact_select_20261227.md](https://github.com/tjm8874/LeanSonic/blob/7fb041a/docs/benchmarks/qwen4_1567_qsa_int8_exact_select_20261227.md) | 双 Blackwell 回执，不是 SM89 |
| 形式化说明 | [QsaInt8ExactSelect1567.lean](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/spec/LeanSonic/Proofs/QsaInt8ExactSelect1567.lean) | 区间分类、fail-closed、资源约束 |
| 起源 | [Basalt #4963](https://github.com/jesdga95/basalt/issues/4963)（LeanSonic PR 自述 clean-room inspiration） | 来源归属，不将未核实的 Basalt 数字作为证据 |
| 本机引擎 | [main 37de801c00985a90e1bd973797a61365aad85c10](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) | 当前源码固定；本次读本地该提交 |
| 台账 | [4090-report v3.0.524 / 431f13ecc79fa54ffb05f6e9a31746beaa5de4e0](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0) | 最后确认的实验、路线 |
| 下一阶段路线 | [projects/research/1226/README.md](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md) | 01–18，尤其 04、05、11、12 |
| 部署回执而非 HEAD | [v523 service.txt](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_p23_20261226/service.txt) | 最后有回执为 52f00d6，不代表 main 已上线 |

两仓库的远端 HEAD 在本轮巡检直接读取成功且与固定 SHA 一致。实际线上进程未登录核对。开工时应重新固定并记下主线、当前生产、目标权重、Swift overlay、T3 草稿、采样器、CUDA driver 和编译参数；如有新台账，在本方案基础上做增量去重。所有外部源码按固定 SHA 审计，不以浮动 main 作为实验身份。

### 2.1 外部机制拆解

[精确选块 CUDA 源码](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L3616-L4387) 中，QSA block 是 **4 个 token**，每块 128 个维度；chunk-64 是 64 个块组成的物理 tile，即 256 token。回执正文一处把它写作 64-token block / n_blocks≥1024，实际常量 16,384 blocks 对应 65,536 token。按代码与字节表而非该句误植计算。

| 步骤及函数 | 确认的做法 | 本机迁移风险 |
|---|---|---|
| K1/K2 [quant_one_block_warp / range/decode quantizer](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L3616-L3681) | 128 INT8 code + 8 个 FP16 scale + FP32 向上舍入误差半径 + 12 B padding = 160B；每16维一组；按四 token 完成写入 | 本机原始键为 FP32，FP16 scale 可以尝试但不能当作无误差 |
| K3 [sample_floor](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L3861-L3890) | 用 16 个 CTA 取样 1,024 块，形成安全下界 | 取样块必须唯一、合法、在因果范围内；不能用随机重复块充数 |
| K4 [scan_filter](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L3972-L4092) | 读取压缩表，区间上界不足的直接排除、保留候选上下界，双缓冲 cp.async | 不应直接照抄 PDL / SM120 carveout；SM89 自己测带宽、寄存器与 spill |
| K5 [bracket_rescore_emit](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L4157-L4249) | 分界上下界 + 确定入选、不确定、排除三类；只复算 uncertain；最后按块号升序输出 | 必须复用本机 score 的浮点运算顺序和相等分数规则 |
| Fallback [全量精确复算](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L4367-L4387) | 非有限、容量溢出、并列退化等走全量 FP16 基准 | 本机若原值在 CPU，整表读取成本可能达几十 ms；不能把回退当作免费 |
| Rust 生命周期 | PR 报告 pinned DEVICEMAP 原 FP16、1 层 DMA stage、64K 分派边界图失效、迁出回迁重建 | 本机 StateOff/SlotShape/StateTxn 不同，逐代核对不能只换 dtype |

关键：K3 实际源码为 1024 块 contiguous chunk 样本；Lean 规格有 sampleBlocks=2048 的定义（sink/recent/stride 注释）。不要以一个文档值替代实际 kernel 的采样布局。实现时将 sample policy PM 明确记录，验证独立 sample 的 K 个见证，不依赖代码注释中约 3 us 的性能承诺。

作者代码 q4_qsa_q8_score_warp_1567 和 q4_qsa_exact_score_warp_1567（3683–3721）使用连续四维 float4、嵌套 FMA，再乘常量 1/sqrt(128)；本机使用每 lane 跨步 j=lane+32*i 的从零 FMA 链、warp xor 归约、固定头顺序相加，最后除 sqrtf。即便 FP32 输入完全相同也不能保证分数逐位一样。这里是最重要的移植边界之一。

原始 160B 格式作者由 FP16 原值量化，r_eff 按误差二范数加小的算术误差项；它的精排输出原值与分位索引不是同一份数据。其 Lean 定理在 interval enclosure 假设成立的前提下证明剪枝及分类，不自动证明 SM89 编译后实际浮点计算也满足该假设。形式化可以直接借“先证明界再剪枝”的合同和反例方法，不需要引入整个 LeanSonic 工程或用定理数作为性能/安全指标。

### 2.2 性能：不要把微基准当整模型

官方回执为 10 层 QSA selector 冷 DRAM N=6 ABBA；Arm A 全 GPU FP16；B1 GPU INT8 + 主机原值；B2 GPU INT8 + GPU 原值。B2 同时保存两种表示，**不是显存节约臂**。以下均为作者报告微秒（按其表格，不假定是本机任何宽度的验证轮）。

| context | PRO 5000 A / B1 / B2 (µs) | PRO 4500 A / B1 / B2 (µs) |
|---|---:|---:|
| 64K | 22.7 / 39.7 / 30.2 | 20.5 / 37.4 / 28.4 |
| 128K | 30.2 / 42.3 / 33.2 | 29.6 / 41.3 / 32.6 |
| 256K | 45.8 / 50.4 / 43.1 | 45.4 / 51.4 / 46.1 |
| 512K | 78.0 / 71.8 / 59.5 | 79.0 / 72.5 / 61.5 |

512K B1 = −8.0%、−8.2% 算子级耗时，B2 = −23.8%、−22.2%。64K/128K 在 L2 可容纳或过渡区，双遍扫描明显慢；256K 并无稳健的双卡 B2 收益。两张卡分别 1792GB/s 96MiB L2 / 672GB/s 48MiB L2，CUDA13 编译 sm_120a/sm_121a。4090 72MiB L2、约 945.9 GB/s 历史带宽、PCIe Gen3×16 pinned H2D 8.1GB/s，模型权重常驻和混载使真实 L2 竞争不同，绝不从 L2 容量比直接预测拐点。

真正整模仅有 66K、NVFP4 权重、32 token、贪心等值试验。作者报告压缩臂分别 185.18ms vs 160.94ms（+15.06%），202.11ms vs 181.77ms（+11.19%）；248,320 logits 一致。没有 4090、200K、T3 草稿、8 row verify、主+子会话混载、xhigh 工具任务的真实收益。也没有一般化的“GPU INT8 QSA 核比 FP32 快 2 倍”结论。实际报告 exact selector / exact logits 证据有价值；数字不能作为本机上线门。

## 3. 本机已实现什么：源码级差异与去重

### 3.1 QSA 的位置

Qwen4 40 层 = 30 GDN + 10 QSA；全 attention K/V 用 FP8，索引是独立的 FP32 bkeys，不能混为一谈。现用 GSQ-RCO 混合 routed expert（共 12,512 MiB 逻辑专家载荷）、Swift overlay、混合输出头、DFlash2 T3 等保持不变。200K 指 204,800，部署容量 206,848；不把模型标称 1M 作为本机上限。历史硬件报告的显存总量 24,564 MiB，运行时可用量另测；RAM 62.46GiB、SSD，PCIe 约 8.1GB/s。不能为了固定保留 4GiB 而限制用户，改造以同请求的实际物理峰值核验为准。

 [config.rs#L59-L83](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/config.rs#L59-L83) 定义 index_head_dim 128、compress 4、indexer 4 个 query head（release fixture 367–375），每行 select 最多 512 个完整块 + 0–3 个未完成尾 token。注意这 **不是滑窗最近 2048**，而是由 query 决定的任意历史块；冷热页不能擅自缩减候选全集。

依 [index.cuh#L5-L55](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L5-L55)，raw ring 保存当前未封块原索引键，4 个 raw key 平均后 RMS norm/kn/RoPE，位置是块起点；FP32 bkeys 写在封块完成时。每个 query 的候选块数 floor((p+1)/4)，p 为 zero-based 当前 query position。到 p=2047 完整块 512，p=2048–2050 仍为 512，p=2051 完整块 513。短历史全保留的门是 **完整块数 ≤512**，不是误写成 position≤2051。token count≤2051 可全保留；p=2051（2052nd token）第一次需要真正选择。

[评分和排序](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L65-L106)：

- GDN 不参与 QSA 索引读取。四个 query head 的每个 inner product 分别 ReLU，再求和除 sqrt(128)。不要错用一次总点积的 ReLU。
- FP32 exact 路径每 lane 四个 strided FMA，warp_sum 的固定 xor tree，然后 acc 按头顺序相加。已有 M4-B reduce-scatter 在相同顺序下多行/多键复用。
- [index.cuh#L219-L265](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L219-L265) score_key 把 −0 正规化为 0；选最大分数，平分时低块 ID 优先，最终返回块 ID 升序。只保证 Top-512 “集合”还不够，必须保证顺序，以保持 sparse attention 归约的原顺序。
- [index.cuh#L389-L408](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L389-L408) 的 topk3_row 已经对 nb≤K 直接写全体；但 [Qwen4Ops::idx_select](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4.rs#L1261-L1334) 先发 score kernel，随后 topk，候选先减少前者的有效行计算，并不保证消除节点。不能省 raw writer。

[事实] [普通行分派](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4.rs#L1261-L1334) 中，启用 `IDX_MMA`、维数 128 等条件满足且实际子批超过 16 行时，[大预填路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/attn_mma.cuh#L897-L976) 先将 q/k 舍入为 F16，再以 FP32 累加。≤8 行 lazy 验证另走行表和分片。按实际符号、行数、位置段和分片计量，W8 既不能假设每键只读一次，也不能直接乘八。

### 3.2 两条必须保留的执行路径

| 路径 | 已有源码 | 本次改造落点 |
|---|---|---|
| 普通 decode / 非 lazy prefill | [launch.rs#L334-L390](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L334-L390)；[Qwen4Ops::idx_select#L1261-L1334](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4.rs#L1261-L1334) | 优先 width=1；大 prefill 保留原有 MMA/row tiled 分派及原分数 |
| lazy / share_rows (≤8) | [launch.rs#L350-L369](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L350-L369)；[Qwen4Rows::idx_prep/idx_select](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4_rows.rs#L368-L459) | StateOff + SegT 区分 slot 实际位置，IDX_FUSE 已融合 topk；保留并复用其高效基线 |
| score 多行共享 | [index.cuh#L103-L190](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L103-L190) | 同槽读取 FP32 block key 已寄存器复用；不能把单行节省×8 |
| mmap/fixed pool | [state.rs#L189-L208](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L189-L208)、[enable_pool](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L1058-L1100)、[fresh_state#L1183-L1214](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L1183-L1214) | bkeys 在 fixed 区一次满容量 carve；动态 VMM 会改变布局和生命周期，先做页账 |
| 检查点/回迁 | [state.rs#L640-L684](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L640-L684) raw 尾；[state.rs#L949-L1004](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L949-L1004) host 恢复 | 搬运覆盖长度与合法选块数分开，原始尾和已封块分别重建，旧代次不得读 |
| 采样/事务 | [session.rs#L1499-L1603](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session.rs#L1499-L1603)、[lazy.rs#L496](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/lazy.rs#L496) | 只替换 select，不改变 RNG、提交长度、草稿提议/接受、PEND/bonus token |

### 3.3 旧实验不能重复

- [v507 next24](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_next24_20261224/README.md)：现存 IDX_FUSE/GDN_FUSE/ATTN_FUSE 联合使同二进制校验轮 7.512→7.366ms，102/102 逐位一致（−1.94%）；本次以该实际路径为对手，不能只跟旧未融合 FP32 scorer 比。
- Q4-21 TOPK3 与 TOPK_SEG 已优化 radix；L1 W2a 长文有效短文可能回退。LS03 改的是 score 的输入读量和候选集，不重写一次已有 radix topk。精排优先复用现有 topk3_row、分段 merge 或紧凑候选对应的相同比较器。
- [v517 最终面板](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_final_20261225/README.md)：8K/32K/128K/200K 普通 4.32/4.36/4.66/4.87ms/token；spec 2.31/2.26/2.43/2.42ms/token；冷 prefill 0.641/2.470/10.098/16.106s。该历史面板只作量尺，不当新 HEAD 实测。
- v507 Pi 102 回放：3.460 输出入队 token/轮（`worker_enqueued_tokens`，不代表设备已消费量），7.2755ms/round，不能与 200K plain 单步混用。v524 11 的大改动需加权预计 ≥0.10ms/轮或独立明确长文收益；LS03 必须先用真实长度分布估计。
- v523 本身固定回放 3,104 请求耗时几乎无变化，真实 Agent 157/165→147/165，候选未证实非劣；新 QSA 不解决旧质量差因（F2 专家精度、真实任务工具等待等）。要求固定请求/种子再对拍，不能拿不同窗口成功率判断索引本身。
- v524 11③ 已提出精确阈值见证及紧凑候选；LS03 补充误差界、三类选择与实际实现，合并到这一项。11④ 已研究同槽 K/V 共享读取；与索引 bkeys 共享不同，但同槽/代次对账可以复用。12① 已提索引动态映射，LS02 给出页账细化而非新方向。
- v524 08 八行投机、R08 全块/按成本旧实验已有限收益；本专项既不改变草稿宽度/接收率策略，也不改变抽样分布。
- [W59](../../../ledger/tools/q4/results/q4_l1_20261213/w59/README.md) 与 [HX54b](../../../ledger/tools/q4/results/q4_l1_20261213/hx54b/README.md) 的 `IDX_K16` 改变了打分精度，32K 的 ms/token 比值 1.018，结论 HOLD。不能重用其长文局部收益证明新法无损或省页。先以现有 TOPK5 的稠密打分后紧凑筛选为对照，LS03 只争取少做前面的完整打分。

## 4. 数学设计与可恢复精确性（LS03）

### 4.1 真实数域先写清楚

设一个合法 query 的 H=4 向量 q_h∈R^128，原键 k_b∈R^128。理想分数：

S_b(q) = [Σ_h max(0, q_hᵀk_b)] / sqrt(128)

压缩键 k̂_b 的分数 ŝ_b 同式。ReLU 是 1-Lipschitz，故：

|S_b−ŝ_b| ≤ (Σ_h ||q_h||₂) · ||k_b−k̂_b||₂ / sqrt(128) = E_b.

以下误差界只用于实际执行对应 FP32 指令序列的路径。对大预填保留原 MMA，未覆盖的分派不得使用这份证明。原核、近似核、尺度和反量化、norm、除法、ReLU 边界及区间编码的舍入都要计入。

- exact scorer 每 lane 4 次 FMA，warp XOR tree 五级、头间四次累加、最终正数缩放。对正常有限数，用 γ_m=m·u/(1−m·u), u=2^-24 的经典上界结合 Σ|q_j k_j| 或 ||q||₂||k||₂ 计算；原值/近似值绝对和分别给界，m 选择覆盖实际上界，不擅自用 9 作为全部流水长度。对 subnormal/FTZ、溢出、NaN/Inf、零 scale、潜在舍入模式不一致，第一版完全 fail-closed。
- r_b 存原 FP32 与**按实际反量化规则**所得的键差范数上界。上界运算用向上舍入 mul/add/fma/sqrt 或 CPU 高精度参考 + nextafter 扩张；负方向误差绝对值亦必须上界。不能以 FP16 round-to-nearest 的 scale 误差正负相消为假设。
- q 范数、k 范数边界也向外扩张；如果尝试 FP16/INT8 query，额外计入 query 误差及交叉项；LS04/LS05 P0 固定 FP32 query。
- 下界 L_b=max(0, roundDown(ŝ_b−E_b))，上界 U_b=roundUp(ŝ_b+E_b)，保证原 *实际* FP32 score lies in [L,U]。实际 kernel 应给出明确的 IEEE 不变量或独立间隔计算，而不是“乘一个 1.00001 大概够”。数学 oracle 检查全量 score 是否落入区间，即使被淘汰的块也要检，不仅验证 topk 结果。
- 区间计算失败时先返回状态码。仅在源状态有效、可读且同步成功时调用该形状原有的 score/select。页权属或代次失效时按 §4.2 隔离。

分组界可用每 16 维一组的误差上界，实数项为 `Σ_{h,g} ||q_hg||₂·r_bg / sqrt(128)`，再向外加浮点项。与单半径比较时计入每块八个 FP32 半径和额外运算。

### 4.2 安全剪枝：不依赖任何 learned 预测

在位置 p，仅使用同一 slot/gen/layer 的合法完整块 b<n=floor((p+1)/4)。K=min(n,512)。当 n≤K 直接升序全保留；注意部分尾块不参与排名，不改变 sparse attention 的尾部逻辑。

1. 任选至少 K 个不同合法块 S（可以最近、sink、等距、当前 query 前轮选中的同 slot 真实块作为候选，但不复用旧 query 的 score），计算其合法下界、或直接 exact score。取第 K 大的下界 F0。全体真实的第 K 大分数必然≥F0。样本不足、重复、非法、NaN，回到原路径；不能从上一次分数直接构造 F0。
2. 全量一次轻量扫，若 U_b<F0 才能剪。U_b=F0 保留。形成 survivor 集 V，并为每块生成 L/U 与 ID。
3. 在 V 上求第 K 大下界 Fraw 与第 K 大上界 G。用 **F = max(F0, Fraw)**，保证 F0 ≤ F ≤ 真实阈值 ≤ G。若 F0 来自精确见证，V 中仍用宽区间，Fraw 可以小于 F0。例如 K=2，原分数 [9,8,7]，区间 [1,10]、[2,9]、[3,7]，前两项作见证得 F0=8，Fraw=1，G=9。也可把见证区间收缩到精确值。区间分桶时下取桶底、上取桶顶。
4. 确定入选 A={b∈V:L_b>G}，确定排除 P 包括第一遍剪掉的块和 V 内 U_b<F 的块，剩余为不确定集合 C。等号留给精排。A、P、C 互斥且覆盖合法域，|A|≤K≤|A|+|C|。
5. 只对 C 用本机 FP32 exact scorer，按 (score descending, block_id ascending) 选 K−|A|，合并 A 后按 ID 升序输出。若消费者实际需要 A 的 exact score 而非仅 ID，则对 A 也复算并重做成本模型；原 sparse reader 只用 kept/nkept，因此生产路径可省 A 的得分，诊断 trace 需保留 score 语义或明确禁用。
6. 候选表溢出、边界无效或分派不支持时，只有原始状态完整、设备同步成功，才能重走原分派。槽代次、页所有权或同步失败必须停止使用该状态，按现有隔离和恢复路径处理，禁止从同一失效地址重读。

伪码（逻辑级，不是可直接执行的 GPU 代码）：

~~~text
if !state_current || !source_readable || !sync_ok: abort_and_isolate()
if n <= K: return ascending_ids(0..n)
if !shape_supported || !bounds_valid: return original_select()
F0 = kth_largest(valid_lower_or_exact_witnesses, K)
V = all_valid_ids_where(U >= F0)
if V.count < K || V.overflow: return original_select()
F = max(F0, downward_kth(L[V], K))
G = upward_kth(U[V], K)
A = V.where(L > G)
C = V.where((L <= G) && (U >= F))
if F > G || invalid_counts_or_limit: return original_select()
exact = original_dispatch_score(C)
return ascending_ids(A + stable_topk(exact, K - A.count))
~~~

**不得复制外部 K5 的浮点运算顺序。** 用本机 astral_q4_idx_score 的 FMA/warp_sum/头顺序的 device helper，或者证明与当前 row-tile 的结果按位相同后调用。不要 “数学上差不多” 即认为 bit-exact。

### 4.3 原提案的 CPU 合成参考与复核边界

原提案在云端 CPU 上用 NumPy 2.3.5、单线程、随机种子 1567 对合成 FP32 键进行计算，使用 **FP64 数学点积** 而非 CUDA FP32 FMA，对上述区间策略验证；四头 128 维。实验无模型权重、无真实会话、无本机 GPU。两种近似：INT8 每16维 group 的 FP64 scale 计算（不是外部 FP16 scale 物理布局），以及 FP32 码字高16位清低16位的近似。用原值与近似值差的二范数及小 FP64 余项形成区间，K=512，最多 1024 个不同等距样本；检查每个全量 score 落在界内、最终上序块 ID 与 exact Top-K 完全一致。

| n 完整块 | 对应 token | INT8 surviving / definite / uncertain | high16 surviving / definite / uncertain |
|---:|---:|---:|---:|
| 512 | 2,048 | 直接全保留 | 直接全保留 |
| 513 | 2,052 | 513 /426/87 | 513/443/70 |
| 2,048 | 8,192 | 1,265/325/423 | 1,170/373/297 |
| 8,192 | 32,768 | 5,556/326/489 | 5,248/374/344 |
| 32,768 | 131,072 | 21,325/256/730 | 19,887/315/494 |
| 51,200 | 204,800 | 32,636/250/777 | 30,417/310/514 |

全零、同向量重复、1e-6 近并列三个 2048 块场景均为 2048/0/2048，未出现错误但无剪枝效果；非有限 Inf 条件进入 fallback。负控：两个 score 原值 [1.01,1.0]，近似 [0.99,1.0]，若忽略误差界 Top-1 翻转，测试捕获。high16 与低16 位拼接逐位回到原 uint32。**这是算法/边界数学验证，不是 CUDA 0-ULP 证明，更不是真实 Qwen4 剪枝率。** 表中的 survivor 较多，提示取样 F0 可能弱；三类紧区间可减少最终复算，但前置 scratch 和筛选成本不容忽略，未应套用外部 16,384 survivor cap。实际若超过 cap 必须回退；这里 200K synthetic 会超过该 cap。因此真实样本是否可用是首要研究门。

[事实] 12 月 28 日在 4090 主机 CPU 上用 NumPy 2.4.6、单线程、seed=1567 重跑文末修订版。六行计数与上表一致，零向量、重复、近并列、Inf 回退及错误 Top-1 负控符合预期。另用 §4.2 的三项反例检查精确见证与区间下界。这里的分数计算为 FP64，真实选块仍要按原分派验证。

后续 Agent 可从附录脚本重跑该检查，再把 FP64 参考替换为逐操作 FP32 比较和实际 GPU 捕获的合法合成 fixture。原始私有客户 token/hidden states 不导出、不入公共仓库；匿名统计在本机生成再保留。

## 5. 本机收益上界和显存预算

### 5.1 逻辑字节与带宽参考

FP32 block key 每块 512B，4 token ×10层，总量 1280B/token；160B INT8 compressed side table 每 token 400B；FP32 scale 版本可按 176B/block（128 code+32 scales+4半径+12 padding），注意任何额外 flags/norms 都要重新计入。high16 split 方案按每 block 256B 高位 + 256B 低位 + 4B radius，扫描读 260B，完整为516B，分平面按对齐分配。假定完整块数整除，不含 score scratch/对齐/图。

| ctx | blocks/层 | FP32 十层 MiB | INT8 160B MiB | INT8 176B MiB | high16 hot 260B MiB | high16 全存516B MiB | 512→160 一次扫字节差/945.9GB/s |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 8,192 | 2,048 | 10.00 | 3.125 | 3.438 | 5.078 | 10.078 | 0.008ms |
| 32,768 | 8,192 | 40.00 | 12.50 | 13.75 | 20.31 | 40.31 | 0.030ms |
| 131,072 | 32,768 | 160.00 | 50.00 | 55.00 | 81.25 | 161.25 | 0.122ms |
| 204,800 | 51,200 | 250.00 | 78.125 | 85.938 | 126.95 | 251.95 | 0.191ms |
| 206,848 | 51,712 | 252.50 | 78.906 | 86.797 | 128.22 | 254.47 | 0.192ms |

最后一列是历史显存带宽下**一次全表 DRAM 读、假设减少相同字节所对应的参考时间差**；不是绝对性能上限（实际访问非饱和、可能重复、可能大量 L2 命中，也受计算和 launch 影响），不能将其乘 verify width 得预测收益。对 200K，high16 一次扫差为 123.05MiB / 945.9GB/s≈0.136ms，INT8 0.191ms，均尚未扣除近似计算、阈值、候选写、精排、写入维护及日常路径中的其他代价。当前 index_score_rt 中多个 query 共享 key，真实 DRAM 字节必须由 profiler/事件量出，尤其 8 row 的 same slot，同时开多 slot 时又是另一组合。

用 v517 历史 plain 4.87ms/token 举例，若恰能净省 0.10ms/token，约 2.05% 时间下降；净省 0.19ms 约 3.9%，非 20%。8K 原始 0.008ms 参考差很难覆盖新增若干 launch，因此短上下文通常应 OFF（除 LS01 的无 score 旁路）。以 7.2755ms/轮旧 replay 量尺，0.10ms 约 1.37% 轮时，接受量/轮不变才等比例影响 token；若模型在总墙钟中占 33–37%，真正任务速度收益进一步缩水。不因这点取消技术储备，但必须遵守新台账的收益门。

### 5.2 GPU 与 host 两种原值保留方式

| 表示 | 十层 200K 逻辑 footprint | 结论 |
|---|---:|---|
| A 原 FP32 | 250 MiB | 强基线 |
| B GPU 保留 FP32 + INT8 | 328.125MiB | 多 78.125MiB，不节省容量；可换流量/计算 |
| C FP32 host + INT8 GPU | GPU 78.125MiB / host 250MiB | gross GPU 减 171.875MiB，未算 staging 等；精确复算访问 PCIe |
| D high16/low16 split GPU | 251.953MiB | 约多 1.953MiB radius，原 32 bit 可重构；扫描潜在少读低位 |
| E 完整 FP32 动态 VMM | 实际长度 × 1280B/token 再按区对齐 | 短槽释放容量；无新增近似计算 |

200K 原 INT8 host 方向：单个 FP32 复算块 512 B。U 为每层每行复算的不确定块数，在理想无重复、无过取情况下，10 层同 U 的 H2D 最低 512×10×U/8.1e9 秒：

| U / layer / row | 10 层 payload | 纯带宽参考时间 | 说明 |
|---:|---:|---:|---|
| 32 | 160 KiB | 0.020ms | 仍有随机访问/同步 |
| 128 | 640 KiB | 0.081ms | 已吃掉大部分 0.19ms 读量参考差 |
| 256 | 1.25MiB | 0.162ms | 额外 kernel 后通常困难 |
| 512 | 2.50MiB | 0.324ms | 不适合逐层每轮 host 精排 |
| 777（合成示例） | 3.79MiB | 0.491ms | 不代表真实 Qwen4；仅展示风险 |
| 51,200（整表 fallback） | 250MiB | 32.36ms | 单行一次，实际随机、分段、PCIe 竞争可能更慢 |

host-mapped 零拷贝的随机 cacheline/事务吞吐不等于 pinned bulk H2D。8.1GB/s 是本机历史顺序传输参考，不保证这些散读达到。多行同槽复算可对原始块 ID 做精确 union 共享 H2D，但必须对每个 row 独立判断与计算。跨槽即便 ID 相同也不是同一个物理块。出现大范围 fallback 时，宁可回到全 GPU resident baseline；若确实只剩 host originals，应能保留整层 GPU staging 做有界 DMA，再走旧 baseline，所有额外等待计入 P95，禁止在 hot path quietly 冷跑成另一种质量策略。

<a id="ls02-pages"></a>

### 5.3 LS02　按物理页重算，增加能改变准入的对照

[事实] 4090 第四批 `logs/stack-pool.log` 的 [复算依据](README.md#evidence) 显示，原固定区切分后为 426,949,632 B，其中块键 264,765,440 B，2 MiB 一页。去掉十份块键后重排，固定区从 204 页降到 78 页，即 **408 → 156 MiB**。每槽挪出 252 MiB。每槽准入另计 104 MiB 检查点，启动下限另按双检查点核对。

[推断] 保留 5,120 MiB 池。每槽 `r=min(206848,max(prompt,old)+4096)`。K/V 合计 `40×ceil(r/4096)` MiB，独立映射十层块键增加 `20×ceil(r/16384)` MiB。A 每槽固定与检查点共 512 MiB，B 为 260 MiB 再加动态键。下表按主槽 204,800 提示、两子相同、无共享和驱逐推算。

| 每个子槽 max(prompt,old) | A 总计 MiB | B 动态键合计 MiB | B 总计 MiB | A 减 B MiB | B 余额 MiB |
|---:|---:|---:|---:|---:|---:|
| 8,192 | 3,816 | 300 | 3,360 | 456 | +1,760 |
| 32,768 | 4,296 | 380 | 3,920 | 376 | +1,200 |
| **77,824** | **5,176** | **460** | **4,880** | **296** | **+240** |
| 92,160 | 5,496 | 500 | 5,240 | 256 | −120 |

[待验证] 优先测 77,824，原布局超出 56 MiB，候选静态账可放下。另测 73,728/73,729 和 86,016/86,017 两侧。满槽独立块键要 260 MiB，单槽反增 8 MiB。若沿用 `pool_need(4096)−pool_need(0)` 的增长预留，每活动槽从 40 增至 60 MiB。还要扣在途双份、受保护状态与额外检查点，不能把静态翻转当作实测准入。若 92,160 来自旧回答而新提示很短，先试 KE05 的合法切点缩短回迁。

另一个推断：若 3 个满容量槽 GPU 仅保留 160B 表，gross bkeys 逻辑总量 236.72MiB，相比757.5减少520.78MiB，看似可过376MiB 缺口，但要扣 staging、临时 query bounds、管理、回迁、锁页及实际固定布局；不能把 LS02 和 LS06 的 gross savings 相加（两者是在同一笔原始索引上节省）。原值放主机还会增加至少 757.5MiB 三槽 FP32 原表（按实际长度可更小）和 pinned 压力，请比较 RAM/PLE/major fault/swap-in/out 和传输等待。当前 62.46GiB RAM 的历史 swap 记录不证明实时换页，但不足以假设 host unlimited。冷 offload 必须有 host budget、取消和失败保护。


进一步按带宽反推：200K 时 1% 原键（512 keys/层）纯传输 0.324ms，0.3%（约154 keys/层）0.097ms。如果为 host 精排单列 0.10ms **传输预算**，十层平均仅约158个不同原始块/层（8.1e9×0.0001/5120≈158）；与 0.10ms 净性能收益门不是一回事。width=8 且集合完全不重叠，每行约20个。真实数据需要按同 slot/layer/generation 的 union 核算 P50/P95/P99 bytes 与 fallback，不只看 mean。

## 6. 详细实施模块

**执行边界：** 独立 worktree / exp/q4-exact-index-ls；测试与结果放独立研究目录，不修改现有实验台账或生产；GPU 实验须进入用户安排的独立窗口。除标注的已有候选外，以下开关为建议命名。默认 OFF，第一版通过单独进程启动切换，不热切换状态布局。冒烟失败应立刻退出，不占据当前工作队列。

### LS00：固定身份、实际路径和关键跨度

- 确认 engine SHA（生产、main 分开）、binary SHA、模型所有权重来源及 tensor allocation、Swift、PLE、T3 草稿、preset、sampling、CUDA driver、SM89、编译配置与时钟/功耗。无现场运行读证据则不声明生产版本已变更。
- 保持 ASTRAL_Q4_IDX_FUSE、GDN_FUSE、ATTN_FUSE 等当前实际合法基线；记录真实命中 ordinary score/topk1/2/3/seg、lazy score_rt_l / score_sp_l、prefill score_mma（如果使用）和 graph variants。仅看环境变量不够。
- 对每个匿名 row 记录位置、nb、槽代次、层、验证宽度、segment 数、是否 same-slot、计时跨度；不记录原请求 token、hidden 或索引向量到外部。选公开合成 prompt 产生诊断 fixture。
- Host wall + CUDA event 分别测量，不能在每个 kernel 后新增同步后据此判定生产速度。注意 ASTRAL_Q4_PAR 与 indexer 并行准备 attention；GPU 上独立核时间之差并不一定是关键路径之差。
- Profiler 若需权限而无法用，退回匿名事件、逻辑流量、图重放和 SASS。不得擅自改 driver、频率、权限。开工验收先做 A/A，遵循旧合同 0.99–1.01 时间比。识别现场真实 index path 才能为较大改造算上界。

交付 identity.json、shape-hits.json、index-timeline.csv、bytes-model.md。若按真实长度、行宽与关键路径加权的可省跨度不到 0.10ms/轮、且没有单独真实长文机会，则停止性能原型；容量问题另判。

<a id="ls01"></a>

### LS01　验证已有短历史候选

[事实] `37de801` 的 topk 已在全选时写升序 ID 和数量。第三批 `q4-qsa-all` 及适配组合 `q4-stack` 另有默认关闭的 `ASTRAL_Q4_QSA_KEEP_ALL`。复用 `qsa_first_score`、`idx_score_suffix` 和逐段设备位置判断，保留原 writer、封块、raw ring、topk 与尾部处理。原提议的第二套开关取消。

- [ ] 复用 `q4_qsa_keep_all` 设备自测和 `qsa_ref.rs`，覆盖同段跨阈、跨槽异长、图重放、毒化旧结果与恢复。零基位置 p，完整块数为 `floor((p+1)/4)`。p≤2,050 全选，p=2,051 才有第 513 个完整块。
- 逐 row 比对 p=0,1,2,3、2046,2047,2048,2049,2050,2051、上限；n=0 输出 count0。1/2/4/8 row，跨槽、跨 seal、未来 block 不能被读。trace 需要全量 score 时强制 baseline，不改变诊断语义。
- [ ] 分别记录实际打分行、分数写入、节点数与关键路径。开关打开仍可能发射 score 核。比较 128/512/1,024/2,048 的短窗以及 8K 以上无收益对照，跨阈和下一步逐位一致。实际暴露不足即停。

### LS02：原 FP32 动态 bkeys region（优先容量方案）

建议 ASTRAL_Q4_IDX_VMM=1。独立于 INT8。原 FP32 index key、score、topk、FP8 KV 都不变。将 fixed 的满容量 bkeys 挪到每层独立 VMM 区域，按照实际可见位置、启动前瞻、最大 checkpoint 恢复位置和在途验证写入映射。

拟议结构：
~~~text
SlotIndexRegion {
  slot_id, generation, layer, key_encoding,
  virtual_base, reserved_blocks_max, mapped_pages,
  complete_blocks, raw_tail_ref, completion_fence,
  authoritative_checkpoint_id,
}
~~~

1. 从 SlotShape::fixed/fixed_at、pool_need、fresh_state、residency 的 room/start_plan 与 VMM 原语导出真实当前布局。先只做离线页账和模拟器对比，确认每个区域对齐及固定区变化。旧固定区不是每层单独页，不能拿粗算直接改 allocator。分配失败原有隔离语义保持。
2. **特别注意未映射页预读：** index.cuh#L147 的 vector tile 对 b0+kk<nbmax 读取原 bkeys，可能读入短段合法范围外；动分页要把加载 guard 限到该 segment/同槽 tile 最大合法 block count，或映射完整可能预读的 tile/padding。不能仅缩短 allocation。writer 对 speculate 待封块也要预留映射，先 map 后 launch，错误退回不碰旧 buffer。
3. 动态页面回收只限无活跃/在途 copy/reference 的代次；跨槽迁入、旧 checkpoint、取消、驱逐、OOM、旧事件后到，复用现有 quarantine。保持 raw 尾、GDN conv/SSM、PLE、draft 等原状态。
4. [停放与回迁](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs) 当前可搬运 `ceil(n/4)` 行，合法完整块只有 `floor(n/4)`，尾部另存。覆盖 n=16,383…16,388，尤其 16,385 搬运可能触及新页。检查普通、MMA 预读和在途写。现行 reset 会先缩映射再整段清零块键，动态方案必须同步修改清零范围，验证缩回、重映射与旧数据不可见。
5. A 原 fixed，B 原 FP32 动态页，C 在 B 上独立调整前瞻。先按 §5.3 检验真实准入变化，再对拍 kept、logits 与恢复。没有减少等待、冷算、驱逐或失败则结束。
6. 回滚以独立进程重启旧 layout，不运行中转码，不将新态保存的页指针交给旧版本。将涉及文件列入 LS07 状态回归。

### LS03：真实分布区间 oracle（首轮主要工作）

建议新研究脚本 tools/q4/idx_exact_interval.py 或 Rust CLI（路径仅提案）。以 §4 的数学参考为起点：
- CPU 固定 synthetic: normal, 近并列、全零、重复、负值、±0、subnormal、NaN/Inf、极大/小有限数、非法 scale。实际模型公开 prompts：同题远近实体、多跳查表、源代码变量、长文复制工具 JSON；8K/32K/64K/128K/200K，四 query heads，分层按真实 indexer。
- 实际 GPU capture 本机原 branch 的合法 qi/bkeys/score 时直接流式比较，不外传真实会话隐状态；报告仅保留匿名 counts / mismatch / byte tails。CUDA exact oracle 原 scorer 的 FMA/warp_sum/累加和除法顺序；对非 native 路径做 dispatch-specific oracle，不能用 NumPy reduction 代替 GPU truth。
- A exact FP32；B direct INT8 TopK（故意有损负控，永不部署）；C INT8 conservative+精排；D FP32 split-high16+精排；E exact witness 提高 F0（开销分开计）。样本 512/1024/2048 唯一 ID，比较 sink/recent/strided/上一 query kept 作为 ID，新 query 必须重新计算。全量理想 oracle 只给上界，不能把答案监督当可部署方案。
- 验证所有合法 score 都在区间内，即使未进入 topk；严格 greater/lesser 对并列的边界，exact candidate 低块 ID 优先，ascending output。检查 F0 ≤ max(F0,Fraw) ≤ 真实阈值 ≤ G，计算候选 survivor/definite/uncertain、异常、fallback、margin 与 cap。强制 planted delta=0/向内舍入/错 tie/错 slot/漏真实候选，确定负控被捕获。
- 以 locked confirm 的公开合成文档验证实际不确定率，不能用 holdout 调阈值。输出每层/每位置分位数、same-slot W1/2/4/6/8 的 exact original union、bytes tails、fallback P50/P95/P99；只报平均剪枝率不够。若 containment 一例失效则停止；真实分布过宽或 overflow 热门 cap 太多则延期。外部 16384 survivor /4096 uncertain caps 只是对照，本次 synthetic 200K 已超 survivor cap。允许 full fail-closed，禁止截数组伪造成功。

### LS04：GPU 内原 FP32 高低位分平面（优先试验之一）

建议 ASTRAL_Q4_IDX_BITSPLIT_EXACT=1。**此为本机设计，并非 LeanSonic 已实现。** 从原 uint32 code 拆 high16 = bits>>16、low16=bits&65535；高位清低16位是 BF16-like truncation 而非 BF16 round-to-nearest。复原 (uint32(high16)<<16)|uint32(low16)，所有原始 32 bits 保留；包括 signed zero 与 NaN payload 的位模式。近似使用时非有限值触发原精度回退。其目的是让第一遍只读高位、第二遍按 uncertain 读取低位，尽量减少 DRAM，不把原值搬 CPU。布局初案 high plane 256B/block, low 256B/block, radius4B/block（其他标志、padding 实测再计）。

1. Writer seal 时生成两个 plane 和 r_eff；首版 shadow 双存原 FP32（额外显存须单列），先证明 bits 与原 raw writer 一致，再移除多余 FP32 copy。不能把 shadow 显存当最终节省。old prefill/fallback 可从两 plane 逐位重建，临时原值 staging 的峰值和 copy 成本独立计。
2. 扫描读 high16，重构近似 float；query 仍 FP32，当前 score 的 arithmetic、对应 row tile 不变。半径存实际原键−近似键的向外界；LS03 先证明 floating bound，再写近似 kernel。分平面布局 32/64 blocks coalesced，metadata 对齐。异常、非法数、cap 溢出回 baseline（GPU 内重建）。
3. Candidate compact table：用 L/U 与 witness 三类筛选，按 slot/layer/generation 共享高位/低位 load；逐 row 独立选择，不能复用邻行 score。当 U 少时原核 helper 对原 bits 精排；仅 ID 输出保持 ascending order；若诊断需 scores 则另做 exact debug path。
4. VMM 先与此方案正交，先验 split representation，再按需组装。由 state identity 区分新旧 layout。大 prefill MMA 等不同得分语义不改变，不能可靠支持时保持原 decode 诊断臂而非宣称整个生产路径可切。
5. 比较 A 强 FP32 B high16 bound C 分位重构 full baseline 负控（验证存储本身）D H16 的 conservative cap/threshold 变化（dev only）。CPU synthetic H16 复算514 vs INT8 777 仅证明值得测边界，不是模型预测。测实际 DRAM read、L2、FP32 arithmetic、显存页、图。若节省不足 ≥0.10ms/round 或指定长文收益门，则 NO_GO；新增 approx scan 消耗超过低位省读时不硬上。

### LS05：GPU INT8 conservative + FP32 原值精排

建议 ASTRAL_Q4_IDX_INT8_BOUND=1。保持原 FP32 表全 GPU，初期不做 offload、不动 KV。INT8-g16 160B/block 为外部格式参考；FP32 scale 176B/block 另臂，向外残差必须从真实解码表示求，不可从理想量化级别推断。可尝试以 FP16 scale 节省 bytes，FP32原键不受改变。非有限/scale 异常走 baseline。首轮固定 FP32 q；如果未来做 INT8 query/DP4A，再增加双边誤差界和质量门，不属于此无损最小原型。

CUDA 原型沿用自有 score helper；新增独立 index_bound header/注册点（拟 crates/kernels-src/cu/qwen4/index_bound.cuh，qwen4.rs/qwen4_rows.rs）。Micro-ABBA 从 W1、W8 和 8K/200K 先测，不预设所有上下文有收益。Block sizes 128/256；32/64 tile；1/2 stage，cp.async 合法对齐；检查 SM89 实际 SASS、regs、smem、spill、occupancy、DRAM。Blackwell PDL/FP4/TMA/特殊 carveout 不能照搬。作者 40KB smem 只作为资源量级，不保证本机合适。避免把 existing M4-B 得分 path 换慢，保留相同 row-tile。精排复用本机 FP32 exact 函数，必要时独立紧凑候选 top-k 但比较器同原序。

Candidate buffers 按每 row 维护 (u32 blockId, loBits, hiBits) 和 count/fallback reason，统计全部容量。若选择 16384 survivors cap 时 每行 12×16,384 B = 192 KiB，W8 共 1.5 MiB scratch（仅此数组，其他也计）；容量/阈值越界不要截断。GPU 原表双存 78MiB+ 牺牲显存时必须检测三会话准入。如果 A/B/C 全都慢，就停止，不扩大 kernel 搜索。

### LS06：冷原索引 host 分层（容量压力触发，不默认）

建议 ASTRAL_Q4_IDX_HOST_EXACT=1，独立实验进程。只有 LS02 已验证实际容量压力仍未解决、LS03/05 correctness 成立、真实 host budget 足够，才进入。

- H0 GPU 原表+compact 基准；H1 compact GPU 全覆盖，FP32 pinned DEVICEMAP host 全表，GPU 可复用单层 staging for prefill/fallback；H2 compact GPU + 热 FP32 最近4K/8K/16K tokens（与实际缓存策略对照）+ 冷 FP32 host。热集仅影响读路径，不删除合法候选，不改变索引 TopK。现 PLE 也在 CPU，实际带宽争用需测。
- H1/H2 先用孤立 L0 benchmark 测随机 mapped 与按合法 ID compact copy/staging 的 host bytes、sorted coalesce、GPU event / Host sync。若 host original 读太慢，优先退出；fallback 需要完整原值，不能偷偷使用低精度重建，更不能从 SSD 每层读 active QSA。
- 在每层当前 query 的 uncertain subset 上求 same-slot/layer/gen exact union，GPU 可共享 load 但各行各自 dot。记录高低 percentile 和最大，强制 dense ties fallback，核验触发时 wall。host active fallback 成本很高，任何实际 32ms 级 stall 计入 main session P95；不能只量 warm cache 成功路径。
- 复用 residency 的 host copy/inflight/迁入/取消/slot reuse quarantine。确保 completion fence、地址、generation、旧 checkpoint 一致，不访问已复用 buffer。图 capture 若要求固定 staging pointer / events，必须验证 actual variant。
- 仅当真实容量准入改善且 P95≤+3%（拟定）、task success/fairness/模型/工具 correctness 无下降，才能进入集成候选。测锁页 RAM、PLE page fault、swap、PCIe 竞争；无实际容量收益即停。若 full fallback 导致明显 P95/P99 退化，保持原精度常驻，改用 LS02 或现有 v524-12 的最小容量实验。

### LS07：状态提交、回滚、恢复、图、多行

| 状态 | 不变量 |
|---|---|
| begin append | slot/model/generation/layer 匹配，合法封块、写入/预读页先 map |
| raw tail | 0–3 raw 未封键原语义不变，未封块不进 witness |
| speculative write | row i 仅可见 floor((p_i+1)/4) 完整块和合法尾，不读同批未来行 |
| accept m | 接受前缀与原 commit一致，拒绝区不可见/重写前不得被 sample |
| cancel / rollback | 旧原值、raw-tail、SSM、PLE、draft ring 恢复；copy 在途隔离直到完成 |
| park then restore | authoritative FP32 完整原码+合法 raw tail；derived table 可重建但成本计入；失配拒绝恢复 |
| slot reuse | generation/owner/epoch 不匹配时拒绝旧元数据；不同 slot 的同号块不共享 |
| graph | layout signature、ptr、shape/row table、flag variant、position band 同时有效；跨阈值安全重建/回退 |
| fallback | 原 scorer、TopK、顺序不变；不改 RNG 或 pending/bonus，不截掉上下文 |

触及文件：state.rs（SlotShape + checkpoint/park/restore），session/lazy.rs（row state/commit_share），session.rs commit/rollback，launch.rs（分派），qwen4.rs/qwen4_rows.rs（GPU wrapper），index.cuh / 独立新 header，residency.rs（LS02/06 capacity）。复用 vmm.rs 现有整组 map/隔离原语，避免无理由重写整个 scheduler。候选 StateOff 布局要与旧 ptr/length 严格区分。恢复后第一轮实际 logits/草稿接受率可能揭示错误，不能只测一次短 greedy。

C32/Inkling R3 不具备 Qwen4 这种 10 层 QSA index 结构。本方案不套用 kernel、不更改其循环语义。可复用的是精确区间筛选和原码身份/状态不变量，另有模型特定合同。本次优先 Qwen4，不阻塞原生 R3 与 R2 C32 完整生成质量计划。

## 7. 实验矩阵和 GPU 窗口

每个 arm 固定同模型/量化、采样、草稿、上下文、执行路径、随机带、缓存状态及硬件。A = 真实强基线；区分 raw context 与已缓存 prefix；N≥6 ABBA 配对（至少两个形状/真实窗口），不以同一次大量生成 token 当独立请求。每阶段先跑最小矩阵再扩展，失败即停。

| 实验 | 对照和 config | 输出与下一门 |
|---|---|---|
| L0-1 | A vs LS01，p 边界，1/2/4/8 行 | kept/nkept，实际跳过的打分行和流量，节点数单列，writer 持续 |
| L0-2 | A exact / direct INT8负控 / conservative INT8 / high16 | CPU理想与 CUDA原分数区间；全部合法 score 检查 |
| L0-3 | split roundtrip 全边界 + 随机 uint32 | bitwise source 恢复，非有限合规回退 |
| L0-4 | FP32 fixed vs VMM 模拟和真实 mapping | 逐 region actual page/预测偏差，取消/旧代次/DMA |
| L1-1 | A vs 每一单独 GPU 候选 | 8/32/64/128/200K；W1/2/4/6/8；选择性逐步扩展，events/SASS/DRAM |
| L1-2 | A / 选中候选，same/different slots | 每行 exact kept，actual union，ties/overflow fallback |
| L1-3 | prefill 256/1024/2048/4096，cold8–200K，restore+graph threshold | cold writer/staging/rebuild 不把 decode 收益吃掉 |
| L2-1 | A/B 同 history/model，greedy+sample fixed RNG，T3 同提议 | logits、kept、token、verify、commit 均一致 |
| L2-2 | A/LS02/H1或H2（条件） | 主200K+两个8/32/92K，前瞻/回滚/冷算/物理页 |
| L2-3 | A/B 按固定到达率 + closed-loop 两种 | 主P95、晚到首次段、mid-output pause、总goodput、排队/丢弃 |
| L3 | 锁定真实任务及合法 replay | 秒/成功、工具错误、近名长文复制，high/xhigh 分开 |
| L4 | LS02+最强 LS04或05（单项过门后） | 组合峰值与关键路径实测、独立收口 |

[待验证] 以下仅为 QSA 专项的后续独立窗口。先用已有样本和 CPU 页模型筛选。首个设备窗口仅测基线、已有 LS01 和必要的 L0 对照。LS03 的真实候选数和成本过门后，才选 LS04 或 LS05 之一做第二轮。若当前长度分布没有足够机会，停止设备排期。

## 8. 48 项逐项验收清单

以下为拟验收合同。§4.3 只覆盖合成数学参考。尚未证明真实索引上的剪枝率、设备等价性或收益。

| ID | 必检条件 |
|---|---|
| LS-G01 | 固定 engine/部署/ledger/模型/Swift/T3/preset/driver/采样 manifest |
| LS-G02 | OFF 实际无候选命中，ON 实际命中；不是只查 flags |
| LS-G03 | A2/A1、B2/B1 各在 0.99–1.01 内，不稳定不报收益 |
| LS-G04 | score/topk/attention/verify/commit/prefill 相同计时口径 |
| LS-G05 | 完整块数 nb≤512 时 kept/nkept 全保留且 writer 仍执行 |
| LS-G06 | p=2047/2050/2051 的封块边界正确 |
| LS-G07 | raw 0/1/2/3 tail 可见性正确，禁止提前参与排名 |
| LS-G08 | 非法 position、空输入、capacity 上限不越界 |
| LS-G09 | high16/low16 原 uint32 bitwise 恢复，包括特殊码 |
| LS-G10 | scale/半径与实际原键误差一致，所有合法 score 处于界内 |
| LS-G11 | 保留当前分派的运算顺序。FP32 短行和 F16 输入 MMA 各对各的原路径，未覆盖的形状保持原路 |
| LS-G12 | signed zero/subnormal/极大有限/零 scale 策略明确 |
| LS-G13 | NaN/Inf/overflow/invalid bound fail-closed |
| LS-G14 | witness≥K，distinct、合法且 lower bound 正确 |
| LS-G15 | 上界等于 F 保留、下界等于 G 非 definite |
| LS-G16 | definite/uncertain/pruned 互斥且覆盖合法候选 |
| LS-G17 | 全量 native TopK 集合与最终升序逐项相同 |
| LS-G18 | 全零/大量 ties/重复 key/近并列正确退化 |
| LS-G19 | cap 溢出不截断，真实 hit fallback |
| LS-G20 | delta=0、wrong tie/slot、丢合法候选负控被捕获 |
| LS-G21 | fallback 真正执行并与 old native 对拍 |
| LS-G22 | same slot 每行只见自己合法位置，不读未来 |
| LS-G23 | 不同 slot/layer/generation 同号块不可共享 |
| LS-G24 | union 只共享原值，不改变独立 score 与排序 |
| LS-G25 | sparse K/V 读取、归约、target logits 一致 |
| LS-G26 | width1/2/4/6/8 的接受、拒绝和输出一致 |
| LS-G27 | 同随机带采样、残差重抽、停止符、随机消费一致 |
| LS-G28 | commit/cancel/rollback/prefix rewind 原 state 摘要一致 |
| LS-G29 | host park/resume 封块与 raw-tail 恢复合法 |
| LS-G30 | 旧代次复用/在途 copy/graph stale ptr 被阻止 |
| LS-G31 | VMM writer、最后 tile、向量预读不碰 unmapped page |
| LS-G32 | 每 region 实际页和预测对账，一页之差也解释 |
| LS-G33 | 每 checkpoint、staging、inflight 峰值计入且无双算 |
| LS-G34 | host pinned/major fault/swap/PCIe 实际尾部核算 |
| LS-G35 | sm89 SASS 无非法指令与未解释 spill；可用时 sanitizer 零错 |
| LS-G36 | graph position band/layout/flag/pointers/fallback 合法 |
| LS-G37 | 低上下文性能不回退或自动使用原路径 |
| LS-G38 | 净加权≥0.10ms/verify 轮，或有明确长文/容量收益（建议 cold200K≥2%） |
| LS-G39 | paired ABBA CI、实际收益超噪声，不能只报单次 |
| LS-G40 | 206848 容量合同不缩减、合法输入输出长度不变 |
| LS-G41 | 主+2子实际准入/等待/逐出改善才承认容量价值 |
| LS-G42 | fixed arrivals 含排队、拒绝、未完成，主P95与公平性同报 |
| LS-G43 | 固定真实任务/公开对应集，失败计入秒/成功 |
| LS-G44 | high/xhigh 分开，长文近名/复制无新增差异，数据隐私保持 |
| LS-G45 | 同 dispatch 所有有效 vocab logits、greedy、固定采样逐位一致 |
| LS-G46 | 不同 layout 禁止互读，旧 binary/flags/state identity 回滚复核 |
| LS-G47 | 单项过门后再组合，峰值与关键路径分别验收 |
| LS-G48 | PASS/NO_GO/未运行、负控/原始可核验 receipt 独立记录 |

**质量红线：** 这是精确优化，若有任何 kept/nkept/order 不一致，containment 失效或模型路径不一致，不能降低门为 KL“小于某值”宣称无损。单独开数值改变研究合同方可尝试近似，不能混入本方案。词表含 248,320 槽、有效 tokenizer 248,077；明确 mask 和比较域。Greedy 一致不足以证明 sampling，固定 proposal + random tape、保留 RNG/结束符；同目标分布也不能随便混用不同比例的 DFlash2。借用旧 AGENTS/taskbench 合同 bitwise replay ABBA、小数值改动 real2、行为改动 real3；本方案原则不引入数值变化。

实际生产级的秒/成功、通过数、工具失败、主会话P95（建议≤+3%）、中间暂停、总有效 goodput、公平性都要报告。v523 历史 real Agent157→147 的质量未过门，不以模型微基准抹平。容量单项能少等待/冷算即有意义，不要求其提高 token/s；性能单项要测真实收益，不因 synthetic task benchmark 好看而自动部署。

## 9. 与当前 4090 台账的接入和工程排期

| v524 路线 | 本方案的去向及依赖 |
|---|---|
| 01–05 | LS00 实际分派、LS02 物理页与状态回执，不另起测量体系 |
| 06 | mixed prefill / 328ms 中段停顿继续原调度研究；QSA 不能自动解决这一症状 |
| 07 | prefix / host restore，LS02/06 依赖现有身份和事件成本证据 |
| 08 | 已有 8-row shares，LS07 对齐其原随机带、宽度和 row table；不扩大 batch |
| 09–10 | F2 同字节专家精度优先，不将精确选块视作模型质量修复 |
| 11③ | LS01 与 LS03/04/05 并入精确 QSA，延续原 witness / compact 计划；旧 TOPK/IDX_FUSE 不重复 |
| 11④ | 已有同槽读取重叠分析，可借 slot/gen 计数；不把目标 K/V 与 bkeys 混淆 |
| 12① | LS02 原精度动态 bkeys；LS06 只有压力依存才启；不可重复累计同一索引空间 |
| 13–17 | Inkling 原生 R3/C32/Thinkingless 实验不被 QSA 时间拖延 |
| 18 | LS09 tighter group bound、更多层级筛选与冷索引精排，仅新证据支持时开工 |

建议实际工作单：先 CPU+固定源码，独立实现可执行数学 oracle/页账和短历史分派说明，取得真实 exposure 之后才预约单 GPU 窗口。窗口优先只做原精度单项，以联合因素最少的 A/B 取得强证据。一旦没希望超过门槛，记录 NO_GO 并回到 v524。既有循环路线原本就关心减少整题时间，不值得为了一个外部微核的百分比抢占昂贵的 GPU 迭代资源。

## 10. 风险、许可证、停止条件和回滚

[LeanSonic LICENSE](https://github.com/tjm8874/LeanSonic/blob/7fb041a/LICENSE) 是 MIT（2026 tjm8874）；若复制其源码，需保留版权与许可声明并检查对应具体文件和依赖是同许可证。用户原仓库的相关 CUDA headers Apache-2.0；建议基于数学与现有 native FP32 scorer 独立实现而非搬整个 Blackwell 工程。PR 自述 Basalt #4963 clean-room；本文没有独立核实该 Basalt 源码版本，不能从 LeanSonic 的许可推导所有其他材料均能复用。

| 失败模式 | 止损 |
|---|---|
| 实现浮点界错剪 | 任何一个 containment 或 TopK mismatch 即停 |
| 原 FP32 被隐式 FP16 化 | 核实编码与 source digest，FP16 原索引作为另一个有损对照 |
| L2 + 额外多遍造成负收益 | 真实 events/DRAM/SASS，未达门结束 |
| GPU 双表示挤容量 | 三槽峰值、实际页准入；不得降低 context 换速度 |
| host original PCIe 慢 / fallback 频繁 | U union P95/99、bytes、实测读回，退回原精度或 VMM |
| 页尾越界 / stale 代次 | guard、padding、pointer epoch、事件隔离和 sanitizers |
| 图/采样被破坏 | 同提议/RNG/任务对拍；不改采样或缩短回答 |
| Lean 形式化仅假设区间正确 | native scores 实测 containment 与 planted fault，非定理数 |
| 多项叠加无法归因 | 按单项旗标、独立 A/B，最后组合；失败回撤 |

回滚：保留旧 binary 哈希、profile、weight/draft identity、原 State ABI；新进程启/停 flag；拒绝跨 layout state 恢复，按旧合法 checkpoint 或冷启动。任何正式部署必须另外获得用户授权，且已有实验窗口内完整验证；当前只读研究不发 PR、不接触生产。用户实际使用最新配置以现场核验为准，不把 last verified 52f00d6 与源码 main 混同。

## 11. 下游 Agent 交付模板与复现附录

~~~text
research/leansonic-exact-qsa/
  README.md                     # 每臂状态、结论及优先级
  manifest.json                 # commit/权重/草稿/ABI/设备/命令
  math_bound.md                 # 浮点区间推导、严格比较证明
  layout-budget.json            # 实际每区域页/物理峰值/锁页
  fixtures/synthetic_manifest.json
  results/l0_oracle.json        # 全量 containment、negative controls
  results/l1_kernel_abba.json   # 形状、命中、µs、资源、bytes
  results/l2_multislot.json    # 恢复、P95/99、成功、等待/拒绝
  results/l3_tasks.json        # 精度、工具、秒/成功、失败
  decision.md                   # gate、分母、负控、NO_GO
  rollback.md                   # 开关与状态身份、旧路径恢复
~~~

一项真正合格的结果应包含：在固定 SM89 binary、同模型/T3、同 200K width8 实际 lazy 路径中，N轮所有 kept/nkept、target logits 同，强制 fallback 真命中；paired A/B 实际净轮时改善 X ms（95% CI），短文无损；新物理页/原索引/工作区峰值为 Y，真实三槽可驻留/等待是 Z，任务通过数与秒/成功为 R。X/Y/Z/R 是未来测量占位，本次不伪填数字。

附录保留原提案的 Python CPU 数学参考，并在下界中显式保留见证值。它验证 synthetic 理想数学 score 的区间与 TopK、原 uint32 高低位重构，不替代实际 GPU 逐 FMA 的数值对拍。原环境 NumPy 2.3.5、seed=1567、OPENBLAS_NUM_THREADS=1。真实模型索引不要导出。


~~~python
import numpy as np
rng=np.random.default_rng(1567)
def score(q,k): return np.maximum(q@k.T,0).sum(axis=0)/np.sqrt(128)
def choose(s,k): return np.sort(np.lexsort((np.arange(len(s)),-s))[:k])
def trial(q,keys,kind):
  n=len(keys);k=min(512,n)
  if n<=512:return "all",0,0,0
  if not (np.isfinite(q).all() and np.isfinite(keys).all()):return "fallback",n,0,0
  if kind=="int8":
    a=keys.reshape(n,8,16).astype(np.float64);s=np.max(abs(a),axis=2)/127
    z=np.clip(np.rint(a/np.where(s==0,1,s)[:,:,None]),-127,127)
    approx=(z*s[:,:,None]).reshape(n,128)
  else:
    u=keys.view(np.uint32);approx=((u>>16)<<16).view(np.float32).astype(np.float64)
    assert np.array_equal((((u>>16)<<16)|(u&65535)),u)
  q=q.astype(np.float64);orig=keys.astype(np.float64)
  full=score(q,orig);hat=score(q,approx)
  e=np.linalg.norm(orig-approx,axis=1)*np.linalg.norm(q,axis=1).sum()/np.sqrt(128)+1e-10
  lo=np.maximum(0,hat-e);hi=hat+e
  assert ((lo<=full)&(full<=hi)).all()
  sample=np.linspace(0,n-1,min(n,1024),dtype=np.int64);floor=np.partition(lo[sample],-k)[-k]
  live=np.flatnonzero(hi>=floor)
  L=max(floor,np.partition(lo[live],-k)[-k]);U=np.partition(hi[live],-k)[-k]
  assert floor <= L <= np.partition(full,-k)[-k] <= U
  sure=live[lo[live]>U];unc=live[(lo[live]<=U)&(hi[live]>=L)]
  chosen=np.sort(np.r_[sure,unc[np.lexsort((unc,-full[unc]))[:k-len(sure)]]])
  assert np.array_equal(chosen,choose(full,k))
  return "ok",len(live),len(sure),len(unc)
print("CPU mathematical reference only; fp64 matrix score (not CUDA FP32 bits); synthetic keys; single row; seed=1567")
for n in (512,513,2048,8192,32768,51200):
  keys=rng.normal(size=(n,128)).astype(np.float32);q=rng.normal(size=(4,128)).astype(np.float32)
  print(n,*(trial(q,keys,m) for m in ("int8","split16")))
q=rng.normal(size=(4,128)).astype(np.float32)
for kind,keys in [("all_zero",np.zeros((2048,128),np.float32)),("same",np.tile(rng.normal(size=(1,128)).astype(np.float32),(2048,1))),("near_tie",(np.tile(rng.normal(size=(1,128)),(2048,1))+rng.normal(scale=1e-6,size=(2048,128))).astype(np.float32)),("inf",np.full((513,128),np.inf,dtype=np.float32))]:
  print(kind,*(trial(q,keys,m) for m in ("int8","split16")))
# Negative control: ignoring delta provably excludes true best when approximate scores swap.
true=np.array([1.01,1.0]);hat=np.array([0.99,1.0]);assert choose(true,1).tolist()!=choose(hat,1).tolist()
print("negative_control: ignoring intervals changes top-1; caught")
~~~

## 12. 参考资料及复核路径

- [LeanSonic v3.13.0 release](https://github.com/tjm8874/LeanSonic/releases/tag/v3.13.0)、[PR #1588](https://github.com/tjm8874/LeanSonic/pull/1588)、[完整回执](https://github.com/tjm8874/LeanSonic/blob/7fb041a/docs/benchmarks/qwen4_1567_qsa_int8_exact_select_20261227.md)。
- [QsaInt8ExactSelect1567.lean](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/spec/LeanSonic/Proofs/QsaInt8ExactSelect1567.lean)，[CUDA quant/score](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L3616-L3721)，[filter/rescore](https://github.com/tjm8874/LeanSonic/blob/4ef68d4a75c1ed2e385f9f9929ba3d164002ed9a/kernels/blocks/mixer/qsa_index_nvfp4_sm120.cuh#L3972-L4387)。
- [本机 scorer 和 tile](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L65-L190)，[native TopK](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L219-L265)，[topk3](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/index.cuh#L389-L408)。
- [本机 row table dispatch](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4_rows.rs#L417-L459)，[normal dispatch](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4.rs#L1261-L1334)。
- [v524 总路线](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md)、[07_tasks](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/07_tasks.md)、[KV1](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_kv1_20261222/README.md)、[KV2](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_kv2_20261222/README.md)。
- [v507 已有融合](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_next24_20261224/README.md)，[v517 面板](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_final_20261225/README.md)，[v523 P2/P3](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_p23_20261226/README.md)。
- NVIDIA [Ada tuning guide](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html)（SM89资源与可迁移性）；[CUDA floating point](https://docs.nvidia.com/cuda/floating-point/index.html)（FMA与运算顺序）。

**最终决策：** 先用原精度动态页和区间 oracle 把真实可挖的容量及每轮性能算清；如果 GPU 原 FP32 高低位分平面能实测减少读量且保证逐位恢复，优先此设计。INT8 双表示只有实际收益足够才采用；host 冷索引只有真实容量不足且严格延迟门通过后才尝试。保留生产强基线与现有 v524 排序，不用外部 Blackwell 512K 的数据做 4090 200K 的上线判断。
