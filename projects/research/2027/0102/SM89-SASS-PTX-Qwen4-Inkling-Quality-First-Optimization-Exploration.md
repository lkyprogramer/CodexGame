# SM89 SASS / 内联 PTX 指令级极限性能探索方案
## RTX 4090 · Qwen4-35B-A3B / Inkling-2-Mini · 质量优先

**日期：2027-01-01｜独立研究方案 v1.0｜状态：所有新增实验 NOT_RUN**

> 供后续 Agent 直接执行、审阅及记录。任务只从源码、二进制静态证据和已有实验入手；未获单独批准前，不更换模型、修改生产、启停服务、重载驱动、开放性能计数器或占用 4090。独立实验分支、默认关闭、单变量对照、明确不重复历史 NO_GO。

## 0. 结论与预期收益

**不要以“核心计算全部写成 PTX”为目标，应该以“SM89 实际机器码、实际关键路径和逐位质量门”为目标。** 用户自研引擎已大量采用 CUDA C++、warp intrinsic 与内联 PTX；从 Rust 主控移除 Python 不是当前新机会，把同样的 CUDA 运算翻译成 asm 也不会天然加快。对于用户现有 4090，最划算的是把此前用于源码治理的 SASS 比较扩展为**可定位、聚合和解释现存关键路径瓶颈的可复用工具链**，然后只针对证据明确的少数热点提出局部改造。

预期收益必须按证据强弱区分。本文没有运行新 GPU 实验，也没有取得当前生产的实际 SM89 cubin，因此以下是条件化工程预算，而不是已经发现的 spill 或保证性能。

| 情景 | Qwen4 decode 整轮耗时下降（固定提交 token/轮） | 按 8.05ms、2.93 token/轮模拟 | 对历史任务墙钟的潜在下降 |
|---|---:|---:|---:|
| 保守 | 0–1% | 8.05→7.97ms，364→368 tok/s | 0–0.41% |
| 基准（找到 1–3 个真正增量热点） | 1–3% | 7.97→7.81ms，368→375 tok/s | 0.41–1.24% |
| 乐观（关键路径上多个不重叠热点过门） | 3–5% | 7.81→7.65ms，375→383 tok/s | 1.24–2.07% |
| >5% | 仅为重新调查触发条件，不是当前可承诺收益 | 需新实测证据 | 不能预先宣称 |

上述表中 364 tok/s 是历史 v532 混合请求的简单比值，不是最新在线 Qwen4 吞吐、不是 xhigh 单任务实测。任务墙钟使用 v562 high 的现用专家参考 41.2s 模型时间/93.1s 墙钟，并借用 v532 decode 占模型时间93.4% 的混合日志作近似。跨版本、跨 effort，仅用于投资决策的情景推演。

**实施建议：** 优先 0 GPU 的 SASS Census + 对现有 time trace 的关键路径归因；若检测出的新增热点连净省0.07ms/轮的历史微项门都无法达到，则停止；若候选可组合，要求整包达到至少3%模型 decode 整轮收益、输出质量不变、真实任务和长会话性能不回退。对 Inkling 当前 R7 与前缀/Thinkingless 主线，只补证据，不抢队列；仅短 kernel 改造无法挽回二倍整题差距。

## 1. 证据冻结与项目现状

| 对象 | 审计版本 | 含义 |
|---|---|---|
| 用户引擎 | [main 7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201) | 2027-01-01 HEAD，未部署 |
| 用户台账 | [4090-report f8c5f3479e96fdee00cf5af91e028970e8213f35](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger) | v3.0.563 |
| GGUFlash | [v0.3.0 f70c288](https://github.com/chi2liu/gguflash/tree/f70c288460414031ca6624cabb54577111f6e48d) | 先前审计过的 CUDA/INT8/verify 对照，不是替换引擎 |
| NVIDIA | [Ada 指南](https://docs.nvidia.com/cuda/ada-tuning-guide/) / [PTX ISA](https://docs.nvidia.com/cuda/parallel-thread-execution/) / [Binary Utilities 12.9](https://docs.nvidia.com/cuda/archive/12.9.2/cuda-binary-utilities/index.html) | 设备指令、工具严谨边界 |

硬件：RTX4090 Ada SM89 24GB，系统 RAM 64GB（约62.5GiB可用），Xeon Silver 4216、PCIe Gen3×16；历史 pinned H2D 约8.1 GB/s，实测显存带宽约946 GB/s（不同文档的 byte census roofline 并非都采用同一带宽数值）。当前主要 Qwen4现用 GSQ-RCO IQ3_S 专家混合、Swift attention overlay、FP8 QSA KV、GDN/HC/PLE、DFlash2/DSpark2，xhigh 为用户常用客户端配置；实际生产状态、二进制和 preset 必须复核，不把任何候选标为已部署。Inkling 原生 R3 24物理层48 visits，不能为改造减 loop、跨 visit 共享状态或改变量化。

最新 [v563](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md) 明确已使用机器码比较！合入 5 个、拒 13 个，裁剪 #97 前改变40个内核，裁后0；#99/#101 变8/12个而拒。合并后 gemv 213及qwen4 125个内核机器码均不变，GPU selftest 1083/1083，Pi 回放现用/Z10 各四组 102/102 相同，时间比0.9997–0.9999。#100 的长提示 TTFT 比0.997（规则要求≤0.995），#108 decode 慢0.8%，都拒绝。**本专项不是新增机器码一致性检查，而是找出哪些机器码值得刻意改变，并对改变后的资源、数值和时间建立证据。**

其他未部署项目：v562 Z10 真实任务保守计超时失败的 +2.7pp CI[-0.1,+5.4]，现默认不替换。Z10 每成功任务53.8/41.2s模型时间、127.1/93.1s wall、多1.99GiB。不能拿提升速度给换权重背书，更不能合并不同权重测量后声称纯 PTX 收益。v561 低位V三种均失败；保持原 FP8 KV。3路长 context、主/子代理 P95、容量仍按各自任务合同单独验收。

## 2. 原理：什么才是真正的 CUDA 极限优化

CUDA C++ → PTX 虚拟 ISA → ptxas 编译成目标架构 SASS → GPU。内联 PTX 能明确选指令、操作 warp register、控制一些访存提示和算术语义；但后续由编译器分配物理寄存器、调度机器指令并生成 SASS。与 CUDA intrinsic 生成相同 SASS 时，没有理由预期提速。手写 asm 还有误用 constraint、隐式内存副作用、影响优化、寄存器 live range 增大、错误舍入等风险。

**Ada 实际能力**（官方指南）：
- 每 SM 48 warps、64K 32位 registers；共享内存容量上限100KB/SM、单 block 最大99KB（实际 carveout、静态/动态额度、分配粒度另查），占用率不能只拿一个 register 数除。
- 支持 warp-level mma.sync 的 FP16/BF16/INT8、Ada 支持的 FP8 MMA 组合（按具体 PTX 版本/指令查 target notes），dp4a，整数/位操作 `lop3.b32`、`prmt.b32`、`shfl.sync`，Ampere+ `cp.async`，cache hint。
- Hopper WGMMA/TMA、Blackwell 原生 FP4 Tensor Core/MMA 指令不属于 SM89，不能用 `sm_90a`、`sm_120a` 结果当同一实现。SM89 的 NVFP4 权重需要相应转换/反量化路径。架构不支持的汇编要编译期 guard，不是运行时调 flag 即可。
- SASS 见到 IMMA/HMMA、IDP、LOP3、PRMT、SHFL、LDG/STG、LDS/STS、LDL/STL 等只是线索，精确助记符以实际 CUDA 工具链和 cubin 反汇编为准；是否产生溢出、实际出现在热循环和性能关键路径，必须另外证明。

用户已有的 [build.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/build.rs#L41-L94) 逐个编译 cu/*.cu 为 fatbin，`-fatbin -O3 -std=c++17 -lineinfo --expt-relaxed-constexpr -gencode arch=compute_X,code=sm_X`，Rust `include_bytes!` 嵌入；`ASTRAL_CUDA_ARCHS` 默认80，**4090 静态审计必须明确核验部署资产是否含 sm_89、实际加载哪个 cubin**（不能拿默认80或离线重编译假冒部署）。`ASTRAL_NVCC_DEFINES` 影响宏；无 NVCC 的 host-only build 不含 kernel，不可用于性能审计。不要把 ELF host binary 的代码大小或 fatbin 内所有架构的指令混在一起。

## 3. 已有技术对照与历史止损

| 模块 | 源码事实 | 台账结论及本次边界 |
|---|---|---|
| INT8 MMA / Q8_0 小M | [gemv/items.cuh L90–132](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/items.cuh#L90-L132)：内联 mma.sync m16n8k32，4 warps按K段，各自 FP32 缩放和确定性归约 | 不重新引入 Tensor Core，只核查当前实际布局、分支与 spill |
| IQ3_S / IQ3_XXS | [iq_gemv.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemv.cuh#L571-L598)：packed sign mask；[L640–682](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemv.cuh#L640-L682) dp4a；H2c 无 I2F 变体 | 不能把 LOP3/DP4A、紧凑布局/slot分组说成新技术 |
| Q6 dense verify 流水 | v478 新kernel 4段 cp.async 同算术，w8某形状16.97→10.08μs；服务标准集549请求 ms/ round −2.59%且同输出 | 已做，固定字节矩阵优化必须对照现有版本 |
| HC、专家/attention融合 | v480以后多轮；v531 当前候选注意力共用K/V、专家合并至残差：7.274→7.154ms | 不重复 HC_TILE/TOPK_SEG、全局 fuse；v540 注意力索引组0.545ms，即使全部融合最多省0.05ms |
| IQ3 route 网格 | V3（2026-12-21）：down 1.2–1.6μs/call，gate/up无收益，整轮约0.066ms（当时门0.10ms） | 不因后来门0.07ms自动重开；只有明确新机器码证据才评估 |
| GDN/HC 低精度 | v476 A0 HC Q8+prefill变更慢1.5–2.1% round、冷 prefill约10%；v550 12-bit HC永闭 | 不降 FP32 累加/改变FMA收缩、精度保持第一 |
| QSA/attention | [attn_mma.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/attn_mma.cuh#L1-L65) 内联 FP16 MMA 和寄存器 V tile；[index.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/index.cuh#L871-L1019) segment/merge/fused variants | 不把已有稀疏/FP8/segment/共享 KV 当新工作 |
| Inkling 多行专家 | v548：上界<3%，并排布局比1.000 | 结案；不能重写所有 MoE |
| persistent megakernel | 8K 历史约5ms/994 kernel，空隙0.7ms(14%)，graph依赖切换~0.83–0.92μs；grid同步不划算，L3 NO_GO | 不把0.7ms全部当可追回，不做 persistent |
| 9–16 verify / 截断 | v499 实际两/四路1.108/1.305×；宽行仍0.753 vs0.765 tok/ms；τ=.35其它截断≤0.4% | 维持≤8，已有主流优先；不重做 |

证据：[用户 CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md)、[v478](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_v1_20261218/README.md)、[KV3](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_kv3_20261222/README.md)、[v531](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_kernels_prefill_20261229/README.md)。

## 4. 关键路径与收益模型

### 4.1 先校正历史性能基准

历史 v475 8K plain 服务路径4.284ms vs同卡 NInfer 3.785ms。0.499ms 差距里约0.20ms来自 HC 权重格式不同（NInfer 2.340GB/step vs本地2.666GB/step），GDN小 kernel +0.10ms、dense/shared +0.14ms、本地主 head/router −0.09ms、图外host往返 +0.10ms；不是全部机器指令效率差，更不是用户可直接追回的全部收益。v471 plain 服务 228–233 /206 tok/s（8K/200K）；v532 mixed spec 8.05ms轮2.93提交token、解码占模型93.4%。v477老候选宽1/2/4/8图内4.27/5.24/6.67/8.12ms; 固定字节部分2.93→4.70ms；每层 union experts 8→36.9，w8专家读取1.890GB/0.70GB/ms；图外约0.27ms、draft约0.97ms。**这些是故障归因历史，不可当新版本同值。**

v478 进一步证明关键路径不可把 kernel 省时直接相加：w8 kernel 时间总减448μs，图 span只减256μs，因为 shared expert 与 router+route在不同stream部分重叠。v563 仍需重新圈定真实 profile，但无需为第一步开启生产 GPU。

### 4.2 每行候选怎样算预期

令 T 为整轮 wall（相同产出与路径），H 为热点落在 critical path 的独占有效时间，微优化使热点时间减少比例 r，新增同步/转移/生命周期成本 C，则：

    ΔT ≤ H × r − C
    new_tps / old_tps = T / (T − ΔT)
    decode_time_reduction = ΔT/T
    E2E_task_saving ≈ (model_time / wall_time) × decode_fraction × decode_time_reduction

若只知道 kernel 总时间 K，则 H≤K，**用 K×r 是上界，不是预计整轮收益**。关键路径应以事件图或 DAG 重算最长路径，不能简单把所有改动的上界加总。同一 critical node 不能被两个候选重复计入。网络、工具、模型思考 token 的数量/分布、prefill 必须单列。

以8.05ms为示例，微项历史门 0.07ms/轮 =0.87%降时；整包 3%需至少0.2415ms/轮，5%需0.4025ms/轮。若热点H=0.35ms、局部降时20%，理论上恰好0.07ms，在 C>0 时就不足；如果 H=0.10ms，即便完全消除也只有1.24%。
    
老版真实任务 high v562 当前 A 用41.2s/成功、93.1s墙钟；按日志93.4% decode fraction，3%整轮降时使模型约省1.154s，wall从93.1→91.946s；5%约省1.924s，wall→91.176s。不能假定对 xhigh 同样。**只有减少失败或思考/工具无效往返等另有研究证据时，实际用户体验才可能获得更大收益。**

Inkling v557 基于已有阶段报告剩余约176s需到约77s才能过线，若只有5%同质量降时仅约167.2s，远不能达到目标。Qwen4 的增量工作只有在不影响原主线时才值得；该文保留所有实验为技术储备。

### 4.3 可量化的历史上界，不是新收益

- v540 注意力/索引组0.545ms。纯指令改造即使局部降时20%也只有0.109ms/轮（1.35%）；完全融合启动节省约0.05ms（0.62%），已经否决。
- v3 IQ3 down 问题0.066ms/轮的实测总 kernel savings 小于既定门；继续相同参数 sweep 不会产生新证据。
- v478 节约448μs kernel sum vs256μs graph span，折算约57%有效因子。不能把这个比率盲用给所有其它阶段。
- v532 decode 占比很高，但真实成功任务大量时间在工具侧。若 cold prefill 单独改快10%，按该混合模型日志 prefill及其它非decode共6.6%为上界，模型总体最多0.66%降时；在真实长文冷启动路径可能有具体用户价值，须单列 p95 TTFT。
- 按相同产出做下表的收益门，不把 4090 与 H100/5090 的 tok/s 做简单带宽比例。


## 5. 真正增量：五项候选排序、条件化收益

此前 [2026-12-06 SM89 ISA 方案核实](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/research/20261206/sm89-isa-recipe-feedback-review.md) 已将 NISA-00–18 映射至 F03/F04 等已有工作包。NISA-00已完成；NISA-01/02产物清单和合同随F03/F04；NISA-04/05/09–11/18有热点才做，直接SASS NISA-06–08有条件。**本文是 NISA 技术储备的执行补充，不新增强制开发队列、不替换之前的计划。** v563已成功使用机器码比较，不另写重复工具。以下假设按增量潜力与低成本证伪排序。

### S89-A｜Qwen4 IQ3_S 精确 signed-grid LUT（先CPU）

[真实代码 iq3s_unit_h, L571–598](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemv.cuh#L571-L598) 已预计算 lane offset、packed sign 位操作；[L640–682](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemv.cuh#L640-L682) 已采用 DP4A、原 FMA/归约。候选不是重新引入 LOP3，而是把512-entry grid和4位sign联合编码为预生成的有符号byte packed word：**512×16×4B=32KiB**。索引为 (grid_idx<<4)|sign_nibble。保持所有原始权重编码、尺度、FP32 fmaf 与虚拟lane reduction。先查旧实验是否做过精确 signed LUT；如有负结果，直接关。旧 [w38](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_l1_20261213/w38/README.md) shared grid 慢2–5%，所以只试 global readonly/__ldg，不能又复制shared或走divergent constant。表从2KiB变32KiB会增加cache压力，有可能更慢。

**CPU 计算合同**：穷举8192个签名表项，与现有整数公式每个u32 bit pattern相同；再随机全部实际 GGUF block、g1a/g2a/g1b/g2b、qhs 高位及s2的低高nibble、scale边界。通过才离线编译和反汇编。比较热循环LOP3/IADD3/SHF/IMAD/PRMT/LDG、REG与spill；DP4A与FMA顺序必须不变。GPU候选只测实际路径，40层独立专家权重、cold/warm ABBA，不拿热L2的同一专家反复回放作结果；分别 gate/up、down、width1/2/4/8、slot8/16/24/32/40/64。

**收益估算：** [v526真实2062轮](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_plan1228_a_20261228/rounds.txt) IQ3_S dq3c/b/a/dq 各 .521/.414/.351/.032ms，总1.318ms/轮（不是所有专家1.77ms）。如果局部时间缩短5–10%，毛省0.066–0.132ms；若50%位于关键路径，则仅0.033–0.066ms（8.05ms轮约0.41–0.82%，未扣新的load成本）。要过0.07ms门，在50%暴露条件下局部降时至少10.62%，更有开销时需更高。**P0只指CPU/SASS证伪优先，不指应立即写GPU。** 旧v477 w8 专家1.890GB/2.673ms约707GB/s；若新版本仍相同，80%×945.9GB/s→2.498ms省0.175ms/9.42ms≈1.86%，85%→2.351ms省3.42%，满峰值理论顶约7.17%。旧测量上限与后续已实现优化不可相加，不是新LUT预估。

### S89-B｜Qwen4 稠密Q6 MMA的精确位操作（低成本静态）

[dense_f16.cuh L346–395](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/dense_f16.cuh#L346-L395)、[L412–491](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/dense_f16.cuh#L412-L491)：q6_pair_f16 已以0x6400构造half及subtract，不是新的消I2F方向。仅核对 SASS 是否存在重复 BFE/SHF/LOP3 的低4位+高2位拼接和去bias。候选把两个6bit放进32bit低/高half，以 XOR 0x00200020、OR 0x64006400 形成正确的bit pattern；这只是可证伪代数假设，必须穷举64²=4096 pair证明与原 half2 subtract(1056)逐位等价，不能照抄成已证正确算法。保持两次MMA、scale与外FMA顺序、两条kernel及t4位置。区别于已上线Q6MMA_PIPE四段cp.async，绝不重做大矩阵流水或改权重。

v526 q6_mma .965+q6_mma_p .767=1.732ms/轮之和。若假设5%局部时间减少，毛省0.087ms；若30%被重叠覆盖，约0.061ms，低于0.07ms门（真正过门需≥5.8%局部降时且无额外成本）。只有机器码确有可消指令、有效critical path足够时才继续。如果编译生成相同SASS，关掉。置信度低。

### S89-C｜GDN recurrence：按共享内存向量载入（低优先级）

[qwen4/rows.cuh L286–338](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/rows.cuh#L286-L338) gdn_recur_cs_l 每线程32状态、shared qs/ks每步32+32标量读、两条原FP32 FMA链。先检查实际 LDS.32/LDG/LDL/STL 与 dynamic shared 对齐；若标量读仍是实际瓶颈，考虑每4个 kq/qq 在16B对齐范围用 LDS.128 对应的向量load 做分段预读。**不改矩阵状态FP32 128×128、不重排FMA或SHFL、不可读越界或引入不确定同步。** 与此前已关闭 GDN_R8V/8lane、GDN norm融合不同，但若同一项历史已试即关。

v526 该核总计约0.293ms/轮、约30次；假设局部降时10–20%，毛0.029–0.059ms，要求至少23.9%才能跨0.07ms，即使全部暴露且无新增成本。建议仅静态检查一次，若没有强证据不写新kernel。严禁为提速松弛GDN recurrence、rejection回滚或跨session state顺序。

### S89-D｜Q8通用小行MMA寄存器生命期（触发式，不一定活跃）

[items.cuh L90–161](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/items.cuh#L90-L161) 内核 astral_gemv_q8_0_multi_mma 用已有 int8 MMA及U=4展开(A/B和四组scale)，潜在活跃变量较长；只是源码假设，不能说已溢出。[dispatch L805–862](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops/items.rs#L805-L862) 的约束 T=1..8、K%128=0、特定单矩阵同K Q8_0、无mat_scale且选择small_mma。它不是现用IQ3_S专家；旧60K Inkling观察到multi_t7/t6等 DP4A，并非该mma。只有证明实际hot dispatch才测。U=2/4或只变load/decode phase，保留同K、每K-step scale、FP32 FMA顺序和shared归约，不新增权重副本。实际热点H若0.15–0.40ms、局部降时10–20%，估计毛0.015–0.080ms即0.19–0.99%；需真实命中且净≥0.07ms，否则关。源级U下降还可能让SM等待访存更久，不能直接视为加速。

### S89-E｜Inkling长上下文：V反量化的重复指令（最有针对性的目标）

[IR0原始回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md) c5b464c9，native R3，DFlash2 k6，生成512。60K的 astral_ink_attn_splitm4 占GPU忙时24.7%，并非整轮24.7%；[原始时间线](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/inkling_expert_launch_20261230/nsys_summary.txt) 17.207ms busy/18.739ms span，故该核约4.250ms，折整轮22.68%。6K为13.234/14.661×3.2%=2.89%，即理论整个核消失也不到3%。

[inkling.cu L962–1099](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/inkling.cu#L962-L1099) 已经每4 query共享K/V原始读取，K解码提前，但 V raw存vr[u]，随后在i行循环内有e4m3x4或half2→float2，理论可能重复。**先核查当前SASS是否已CSE；已优化则停止。** 若确实重复且证实关键路径瓶颈，仅试同一u tile精确转换值的短生命周期共用/流水，不能把 GK×R float4 全部保活。保持 native R3的48 visits、原有每visit cache、relative bias、sink、online softmax与FMA/归约顺序。FP16普通splitm4与FP8 splitm4_kv8不同符号；已有FP8 R8 218 registers且更慢，不能把它算到该FP16时间线，亦不重做 K18转置shuffle/cp.async/8rows、K20 heads3、多行专家及并排布局。

**精确条件预算：** 假设整段热核在关键路径且无额外开销，局部1.10×、1.15×、1.20×（分别等价时间缩短9.09%、13.04%、16.67%）：
    
| 局部 speedup | 整轮净省上界 | 18.739ms轮的降时 |
|---|---:|---:|
| 1.10× | 0.386ms | 2.06% |
| 1.15× | 0.554ms | 2.96% |
| 1.20× | 0.708ms | 3.78% |

原3%整轮门需净省0.5622ms；局部至少约1.153×，1.15×仍不足。6K局部1.20×仅≈0.48%轮，故仅针对长上下文证据，不承诺全长度同益。若有效独占更小、增加register/spill或新访存，收益进一步下降。可备选仅现实tail组：R=4时最后不足4行重复最后一行初始化并分支；只有真实trace证明不满4行组在关键路径时间足够多，才试1/2/3行tail模板；若仅覆盖热核一半且局部1.20×，整轮约1.89%，不进工程。不得增加graph capture/额外launch抵消收益。

GPU试验先同样R3 target、同草稿/权重/KV精度，1K/6K/60K（width1/4、actual k6）逐位对照；相对位置和窗口边界1023/1024/1025、未满块、环形KV、跨visit/前缀恢复；60K达到原门才进一步到128K/200K和真实任务。不能改KV精度减去临时缓冲空间；保持原 Inkling 质量停止合同、R7及Thinkingless队列。本项的3–4%不能叠加到Qwen4，更不等于解决整题差距。

### 5.1 其它已做方向直接排除

- [hc.cuh L279–306](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/hc.cuh#L279-L306) 已用 redux.sync代shuffle；不新增“warp级reduce”项目。
- 采样S4-a已把364.5μs的一段节约约165μs（新核全链约36μs），重复直方图warp聚合预期不足0.07ms；QSA prep powf/sincosf虽可缓存，某两类真实合计仅46μs，理论上界低于入包门；不能把小核融合共计0.545ms全当可消。
- 已有NVFP4 head的PRMT/预打包TC path，曾测头970GB/s；不能因 GGUFlash INT8 布局的外部跑分重新替换。
- 既有12位HC打包质量永久关闭；3/4-bit V后训练也没有本项无损依据；不要为纯PTX追求approximate math。
- 曾试直接SASS第三方工具在SM89不完整，旧 ISA审计已确认；本次只用标准工具链生成合法cubin，不直接 patch SASS scheduling/control code。

## 6. 零GPU审计工具链与可执行命令

**复用既有 NISA/F03/F04、v563 sass diff。** [build.rs L46–96](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/build.rs#L46-L96) 构建每模块实际 fatbin，原始bytes由Rust嵌入；[加载器](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/lib.rs#L41-L54)、[cuModuleLoadData](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1114-L1128)。默认80不是生产误编证明，旧台账明确实际构建脚本设89；以确切产物为证。在已批准可读目录定位同次构建保留的 OUT_DIR *.fatbin/manifest，并核对实际加载目标arch。如果对整个Rust可执行文件cuobjdump无结果，不代表没GPU kernel；应检查嵌入前模块fatbin或身份回执。若原产物不存在，重建产物只能标RECONSTRUCTED，不当production SASS。

命令示例（用户机器尚未运行该方案；FB、SYMBOL必须来自实际identity、dispatch，不猜造路径；工具链选实际版本）。

~~~bash
set -euo pipefail
: "${FB:?Set exact known module fatbin}"
: "${SYMBOL:?Set exact dispatched kernel symbol}"
sha256sum "$FB"
nvcc --version
cuobjdump --version
nvdisasm --version
cuobjdump --help
nvdisasm --help
cuobjdump --list-elf "$FB"
cuobjdump --list-ptx "$FB"
# 只有确认该产物含sm_89后才按arch过滤
cuobjdump --gpu-architecture sm_89 --dump-resource-usage "$FB"
cuobjdump --gpu-architecture sm_89 --function "$SYMBOL" --dump-sass "$FB"
# 对已存在且确认身份的独立cubin：
# nvdisasm --print-line-info --print-life-ranges "$CUBIN"
~~~

若需要提取cubin，在隔离临时目录以 list-elf 的确切条目执行 cuobjdump --extract-elf "$ELF_NAME" "$FB_ABS"（新增文件，不写回输入）。工具版本可能不支持某flag或无lineinfo/relocation，回退基础cuobjdump；不能把空生命期列解读为零压力。对照 [NVIDIA Binary Utilities 12.9](https://docs.nvidia.com/cuda/archive/12.9.2/cuda-binary-utilities/index.html)。只持有PTX时离线 ptxas 是代理，不保证与线上JIT相同。

隔离编译时使用同 commit、同NVCC/ptxas、flags/macros、arch和当前研究目录；CARGO_TARGET_DIR临时，不污染线上产物。实际确认SM89时指定ASTRAL_CUDA_ARCHS=89，ASTRAL_NVCC_DEFINES按候选单变量；同样参数可加诊断 -Xptxas=-v,-warn-spills,-warn-lmem-usage（以本机help确认），核验诊断是否改变机器码。不要用-G/--use_fast_math、强设maxrregcount或统一改变FMA/FTZ。ptxas verbose能显示stack frame、spill load/store及REG；LDL/STL或LOCAL可能是数组/临时对象而非必然spill，不能作为动态耗时证据。占用率需组合block、REG粒度、静态/动态shared以及真正调度。

拟扩展原 NISA产物清单字段：

| 字段 | 要求 |
|---|---|
| identity | engine/binary/fatbin/cubin SHA、arch、toolkit/driver、宏/flags；生产、重建、新候选分开 |
| dispatch | 模型/量化/variant、shape N/K/width、层/visit、expert union、实际命中次数 |
| resources | REG/STACK/LOCAL/shared static/dynamic、launch_bounds、spill与occupancy估计 |
| sass | raw及normalized diff、hot loop instruction count、predicate/control、访存/同步顺序、具体指令 |
| runtime | clean kernel+graph span、critical path、并行重叠、字节和context/rows维度 |
| quality | 输出/状态/候选/route bitwise、真实任务与失败、容量与SLA |
| decision | 现有/重复/新假设、预计区间、实测区间、是否过门、停止理由 |

normalized diff只剔除无关地址/debug注释，保留原始反汇编、立即数、谓词、cache/order修饰、控制码及分支拓扑，资源与真实dispatch另验；不能“为了相同”忽略边界。相同SASS且资源/实际路径完全相同，不为它继续排GPU；静态不同也不能推断变快/变慢。

## 7. 性能计数器不可用时，如何真实测量

原用户GPU有 RmProfilingAdminOnly=1 / ERR_NVGPUCTRPERM 历史；后续台账有过去的ncu结果，但不能假设当前计数器权限开放。保持驱动/权限/系统设置不变，禁止 sudo解锁、改内核模块配置、重启等。本阶段只读，不运行用户GPU。之后获准实验窗口先用CUDA event、既有nsys/CUPTI activity 的 concurrent kernel/graph trace，不读性能硬件counter；权限不满足就标缺失证据，不绕过。应避免串行 activity 或 profiling replay 改变真实kernel重叠。引用 [NVIDIA Nsight Compute](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html)、[CUPTI Activity API](https://docs.nvidia.com/cupti/api/group__CUPTI__ACTIVITY__API.html)。

| 工具 | 可得 | 不能独立证明 |
|---|---|---|
| cuobjdump/nvdisasm | 最终架构SASS/静态resources/部分生命期 | 实际执行频率/带宽/关键路径stall |
| ptxas verbose | 静态spill bytes和寄存器 | 实际动态耗时 |
| 无profiler event和round wall | 实际耗时、同配置速度、统计方差 | 根因，需联合证据 |
| nsys/CUPTI | stream/graph/host时间线、事件重叠 | 不具备counter权限时的硬件利用率 |
| ncu（仅合法已有权限） | counter与具体stall | replay等于真实整轮，不应混用 |

复用 v475 CUPTI注入追踪器、v477分类脚本、v526 rounds.txt、v548 IR0 timing与旧产物。历史v472 ncu串行重放丢失L2预取，合计8.96ms/4.41GB，实际4.29ms/2.67GB；不能直接当关键路径。v478 总kernel省448μs而graph span只省256μs，展示重叠必要。先关联已有trace和symbol；新阶段真实ABBA用同输入、同权重、同seed、同prefill chunk/draft/state，丢warmup、记录clocks/power/temperature、在clean不挂profiler下测完整round；如有授权，仅另开trace归因。按 round/lane/stream/event边建立DAG，以最长路径和实测wall相互校验，不重复累加并行内核。没有当前真实数据就不填虚构数字。

## 8. 实施目录、合同、阶段预算

在既有 NISA/F03/F04 根目录复用脚本，而不是开发新benchmark平台。可采用以下拟议 ledger/tools/q4/sm89_isa_increment/ 结构（与现有路径冲突时复用原路径）：

- manifest.json：现有artifact identity schema增量；binary/fatbin/cubin/arch/工具版本。
- active_kernels.json：真实 dispatch trace → symbol → shape → occurrence。
- static_census.py：扩展 v563 机器码比较，保存原始反汇编与资源数据。
- costs.csv：每组完整 round 时间及关键路径估计；选择推算口径、数据缺失与置信度。
- fixtures/：合成与无敏感prompt fixture；A的8192种signed code、B的4096pair、C/D/E的真实tensor形状&边界。
- results/date/run/{STATUS.md,identity.json,metrics.json,raw/}：GPU若未跑写NOT_RUN。
- 适当脱敏；真实开发提示/工具参数只在原已许可机器留存，分享只带hash/合成样本/聚合；不上传模型权重或私有日志。

候选都在独立研究分支，一次只改一个变量。拟议flag名 S89_IQ3_SIGNED_GRID / S89_Q6_PACK / S89_GDN_LOAD / S89_Q8_LIVE / S89_INK_V_DECODE，均默认关闭；不是当前已支持设置，执行前核对名称。KernelContract包含 dtype、shape/align/tail、有效位置、reduce order、FMA模式、slot/session/visit、数据所有权/生命周期、arch guard、fallback、预期bitwise与错误拒绝。基线预注册后跑负控，再单独比较候选。不得为了提速换量化/loop/KV/权重或减少上下文。

工程量估算：静态复用已有工具约0.5–1工程日；每项单点CPU/离线编译0.5–2日；只有过门才给GPU小窗口，约0.5–2小时/项（不含完整真实任务及两小时并发稳定性）；不是固定时间承诺。P0为无需GPU做S89-00–02，得到是否值得投入的可复核决策；其它均技术储备、条件触发。当前 Qwen4已到收尾，用户转向Inkling；不影响质量/容量、现有R7/Thinkingless与生产队列。

## 9. 可直接派发的工作包及执行清单

### WP-00｜身份与历史去重（零GPU）
- [ ] 00.1 查最新main、ledger、实际binary/weights/draft/preset，并保存SHA；区分现用与Z10、R3/其它变体，actual deployment与source不能混。
- [ ] 00.2 读取12月6日ISA/NISA、F03/F04、v563 SASS脚本、旧IQ3网格/bit操作/signed LUT、Q6、K18/K20、R7；重复项目保留原结论，不重新排队。
- [ ] 00.3 查原构建的*.fatbin和manifest、arch，确认hash和真实选择的symbol；若无原证据，标 BLOCKED/RECONSTRUCTED，不称生产SASS。
- [ ] 00.4 锁 baseline 与各候选最小变体、质量/性能/显存停止门；任何改动方向未通过准备都保持 NOT_RUN。
- [ ] 00.5 输出身份记录、证据来源及历史映射，不修改既有台账与线上。

### WP-01｜实产物 SASS/静态资源审计（零GPU）
- [ ] 01.1 根据实际工具版本用list-elf/resource/sass，汇总各module/active symbol，不猜SM89或全量混合arch。
- [ ] 01.2 完整保存 raw反汇编与静态REG/STACK/LOCAL/shared、ptxas日志（若有）；对照历史v563 gemv213/qwen4 125同码机制。
- [ ] 01.3 写normalized diff负控，任何指令/立即数/predicate/cache/barrier/FMA、资源变化必须能被捕获；只移除确认无影响的地址/debug文字。
- [ ] 01.4 热循环归类重复转换、位操作、地址依赖、Tensor Core/DP4A、load/store、分支与可能spill；标源码行、循环与实际形状，不能按静态指令数断言耗时。
- [ ] 01.5 确认实际命中、每类是否使用该kernel；同码、无命中、仅未证重建产物的，分别标NO_CHANGE/SKIP/NEED_EVIDENCE。
- [ ] 01.6 保存census和每个potential hotspot的最小变体，不在此阶段改生产或运行模型。

### WP-02｜关键路径、成本与预筛（零GPU优先）
- [ ] 02.1 复用v475/477/478/526/540/548等真实trace与rounds；区分各版本协议和模型，不以旧时间冒充当前。
- [ ] 02.2 关联active symbol与真正N/K/width、context、route union、stage/stream；重建 DAG/临界路径，避免共享专家时间重复。
- [ ] 02.3 为A–E计算局部收益、critical path exposure和新增成本；低置信度时给区间和上界，而不是宣称存在实测性能差。
- [ ] 02.4 单项Qwen4≥0.07ms/轮（v532微项入包门），整包目标≥3% decode；Inkling整轮≥3%。若保守理论上界都不足则停止，不消耗GPU。
- [ ] 02.5 阶段结果写每项 go/skip/no-go，最多先选1个真正能证伪的GPU候选；需项目负责人允许窗口，不抢现有工作。

### WP-03｜A / B 条件式整数位操作候选
- [ ] 03.1 signed-grid穷举8192项；Q6 packed pair穷举64²=4096，t4四位置、tail/scale/alignment，比较原位模式。
- [ ] 03.2 一项一个flag，源逻辑以独立 reference测试；原dtype、dot、归约、FMA次序不变。
- [ ] 03.3 同编译设置核验SASS热循环是否真减少、REG/spill及LUT新增访存；如同码、重复历史、上界不足关掉。
- [ ] 03.4 有授权才跑40层不同真实专家/权重cold/warm，与现有kernel微基准相同路径ABBA；A分gate/up/down及slots8..64，B区分已有cp.async和非pipeline的Q6。
- [ ] 03.5 逐位 selftest 及 output/state一致；完整真实round净省≥0.07ms才纳入合并包，测pre/post工具SLO，不以旧1.318/1.732ms做当前测量。
- [ ] 03.6 记录表大小/额外scratch、shape失效、cache副作用及回滚；无收益或质量差不合并。

### WP-04｜C / D 条件式访存与寄存器
- [ ] 04.1 核实实际 gdn_recur_cs_l / Q8 multi_mma dispatch，若Q8不活跃或GDN不存在scalar-MIO瓶颈停止。
- [ ] 04.2 GDN 4元素向量load仅16B合法范围，shader tail、barrier及state更新序完全不变；测试pre/verify/reject后的下一轮。
- [ ] 04.3 Q8 U或load-phase只改变一项；保持整数点积和FP32 scale/reduction，实测REG/local/spill等。
- [ ] 04.4 对真实shape widths进行clean event与完整graph A/B；Q6/MMA已有正例不重新引入；不足0.07ms不进入包。
- [ ] 04.5 GDN若需要降精/跨slot或改变卷积等状态语义，转拒绝；Q8无新增权重副本。
- [ ] 04.6 输出已过门的候选或关闭记录；不测试更宽verify、persistent和旧12位HC。

### WP-05｜E：Inkling长文注意力（优先条件证伪）
- [ ] 05.1 锁真实60K splitm4符号、dtype（FP16/FP8分开）；查旧K18/K20，同一个代数改造已有否决则停。
- [ ] 05.2 SASS确认V转换是否跨query重复且位于热loop；CSE已消除/不在关键路径则NO_GO。
- [ ] 05.3 最小tile共用或短生命周期转换，保持 native R3、每visit independent KV、softmax/FMA、relative bias/sink；按实际row/tail边界写fixture。
- [ ] 05.4 反汇编资源/REG/local/spill、估计 exposed hotspot占比；60K局部1.15×仍不足原3%整轮门，静态上界不足不跑。
- [ ] 05.5 有授权时固定k6、R3模型/草稿/量化，短1K/6K与60K同输入ABBA；逐bit attention、route、state、next logits/输出；检验reject/stop/前缀/回绕。
- [ ] 05.6 60K至少整轮降时3%（历史18.739ms基线≈0.562ms，实际以当日同配置基线为准）；否则结束；过门才128K/200K及真实任务。
- [ ] 05.7 新候选仍保持原Inkling停止合同，整题质量不劣且相对Qwen4模型时间符合既有门；不重复R8、专家布局或提前改变R7顺序。

### WP-06｜组合验收及回滚（仅有有效候选才启动）
- [ ] 06.1 单候选分别启用，组合前消融重叠效果，固定实际权重/量化/seed/effort/context/draft。
- [ ] 06.2 全量CPU、原GPU selftest（最新v563历史1083）、102请求回放、CI/HTTP/Codex Responses与Pi。工具名称/参数、取消/续接/流式、真并发基本合同保持。
- [ ] 06.3 验证Q-NUM/TXN/PATH/DIST：不同row width/slot/partial reject/EOS、prefix hit/cold replay、GDN/PLE/QSA/Inkling visit逐态与下一轮。同一采样分布的不同seed轨迹不能误判；确定性固定路径必须逐位。
- [ ] 06.4 真实完整round Qwen4整包目标≥3%，CI区间正向，各关键context无回退；测基线 self vs self noise，拒绝不具统计意义的性能。保留实际节省小于预期的记录。
- [ ] 06.5 真实55题与留出，high/xhigh分开，成功数、output tokens、工具正确、超时/截断/复读、每成功任务model/wall秒。建议paired task-bootstrap非劣95%下界≥−1pp（原规则更严则原门优先），无新增确定性质量失败；不足样本 NEED_MORE_EVIDENCE。
- [ ] 06.6 2–3真会话按thread_id，两个129K、主200K+两个短子，cold/warm、停车恢复，P90/P95 TTFT/暂停、单路及聚合吞吐、显存峰值及稳态evict。现用pool/Z10容量规则分别冻结，不混淆；保持原两小时验收要求。
- [ ] 06.7 全flags关并在隔离目录回滚到原binary/hash/配置/模型；重复原回放和状态验证。未经用户批准不改生产、不merge。
- [ ] 06.8 提交独立结果回执：每个候选静态证据、绝对ms/轮、净节省/区间、显存、质量、状态PASS/FAIL/NO_GO/NOT_RUN；历史结论不重写，保存负结果减少后续token。

## 10. 最终收益预算与优先级（均未新测）

| 候选 | 依据 | 条件场景毛/净节省 | 建议 |
|---|---|---|---|
| 静态 NISA增量 | 已有产物和v563工具 | 本身0%性能，减少错误改造/无效GPU时间 | P0 |
| A IQ3签名LUT | 旧2062轮1.318ms | 假设局部5–10%→0.066–0.132ms毛、半暴露净0.033–0.066ms；多半不足入包门 | P0只做CPU证伪 |
| B Q6 packed转换 | 1.732ms/轮 | 5%→0.087ms毛，70%暴露≈0.061ms净 | P1条件式 |
| C GDN LDS | 0.293ms/轮 | 10–20%→0.029–0.059ms，局部需≥24%才过门 | P2 |
| D Q8 live-range | 实际使用率待测 | H假定0.15–0.40ms局部10–20%→0.015–0.080ms | P2，无频率就关 |
| E Inkling长注意力 | 60K 实际4.25ms /18.739ms | 局部1.10/1.15/1.20×→全轮2.06/2.96/3.78%降时上界 | P1，独立Inkling项目 |
| Qwen4整轮 | v532 8.05ms 参考、弱置信度 | 0–1 /1–3 /3–5%降时，乐观需另外确证不重叠热点 | 整包≥3%才建议GPU验证 |
| 真实整题 | v562高档 + v532日志跨窗估算 | 0–2.07% wall降时，3% decode约省1.15s/成功题 | 以真实xhigh任务为准 |

台账历史 [预测复核](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L375-L384) 40对事前预测与实测，29项性能预测实际收益中位仅预测58%，22项低于下限（非随机样本）。因此本方案不对单核进行乐观叠加，把3–5%视为需证据才能达到的情景。A/B/C/D当前最合理的阶段结果可能是全部低于门，不应为凑数开工。Inkling E需独立真实质量门；不能把 E 的3.78%上界加到Qwen4数字。

## 11. 风险与停止线

| 风险 | 验证与缓解 | 失败处置 |
|---|---|---|
| 纯PTX实为相同机器码 | raw/normalized diff实际arch、resources、dispatch | 同码/同资源停止，不跑GPU |
| 算术重排改变输出 | 8192签名、4096pair、FP32/half2 bitwise与状态对照 | 关闭flag，不能放宽容差掩盖 |
| REG下降但spill增多/吞吐差 | ptxas与local断点、实际clean timing、occupancy与cache | 不达整轮门拒绝 |
| 候选核实际未执行 | active symbol + real shape/frequency | 不写不跑 |
| L2热缓存“假增益” | 40层独立权重/真实expert union冷暖分开，ABBA | 排除非代表性数据 |
| GPU sum而非关键路径 | DAG及完整wall计时，追踪并行重叠 | 不宣称孤立核等于E2E |
| 状态污染 | accepted/rejected/stop/prefix、GDN/PLE/visit复用真实下一轮 | 立即停止，优先修测试 |
| 内存容量与任务质量 | per-path peak与固定量化、2–3并发合同、paired任务pass/wall | 不以减少上下文或切权重弥补 |
| 驱动权限/第三方脚本 | 只读官方工具、授权窗口、无系统变更、工具LICENSE | 受限记缺失，直接SASS禁止作为必经路 |
| 当前计划 | 附件为现有NISA补充、原实验不重复，用户确认后排GPU | 不打断现行任务、不生产改造 |

## 12. 核心来源索引与交付边界

- [既有 NISA/F03/F04 官方台账审计](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/research/20261206/sm89-isa-recipe-feedback-review.md)
- [v563合并与机器码验证](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md)，[原SASS报告](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/sass_merged.txt)
- [v562任务成本](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_mx_tasks_20270101/README.md)、[v532真实流量统计](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L240-L245)
- [v526原始rounds](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_plan1228_a_20261228/rounds.txt)
- [v477 verify](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_verify477_20261218/README.md)、[v478 Q6正例](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_v1_20261218/README.md)、[v540注意力负结果](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_clean_hcpack_20261229/README.md)
- [v548 IR0/IR1](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md)、[原始nsys](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/inkling_expert_launch_20261230/nsys_summary.txt)
- [A签名函数](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemv.cuh#L571-L598)、[B Q6](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/dense_f16.cuh#L346-L491)、[C GDN](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/qwen4/rows.cuh#L286-L338)、[D Q8](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/items.cuh#L90-L161)、[E Inkling V](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/inkling.cu#L962-L1099)
- [NVIDIA Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html)、[PTX ISA](https://docs.nvidia.com/cuda/parallel-thread-execution/)、[Inline PTX](https://docs.nvidia.com/cuda/inline-ptx-assembly/index.html)、[Binary Utilities](https://docs.nvidia.com/cuda/archive/12.9.2/cuda-binary-utilities/index.html)、[ptxas options](https://docs.nvidia.com/cuda/cuda-compiler-driver-nvcc/index.html#ptxas-options)、[WGMMA target](https://docs.nvidia.com/cuda/archive/12.8.0/parallel-thread-execution/index.html#asynchronous-warpgroup-level-matrix-instructions-wgmma-mma-async)、[CUPTI](https://docs.nvidia.com/cupti/api/group__CUPTI__ACTIVITY__API.html)、[Nsight Compute](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html)。

**最终决策：** 先执行已有 NISA 工具的增量静态审计，建立“实际SASS＋实际dispatch＋真实关键路径＋质量门”证据链。候选 A/B 可低成本证伪，C/D 一般关闭直到出现新证据，E 最值得长上下文专项审计。此文由三路 Astra 6.2 Max 的源码、台账成本和 NVIDIA 工具链专项研究汇总。没有当前生产 cubin、没有在用户4090新跑GPU，不宣称新提速、没有修改生产/模型/台账。七项工作包全部 NOT_RUN。
