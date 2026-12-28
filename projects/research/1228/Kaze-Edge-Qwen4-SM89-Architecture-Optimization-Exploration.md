# Kaze Edge × Qwen4：面向 RTX 4090 的架构、运行时与推理性能后续探索方案

> 2026-12-27｜独立源码级研究｜实施对象：inkling-4090-engine / CodexGame 4090-report
>
> 本文是探索与验收合同，不是已实施的改造。所有 KE00–KE08 编号、实验开关、示例文件名和晋级阈值均为建议，不是已有功能。实施前必须重新固定引擎和台账 HEAD，确认是否已有等效合格回执；不运行本文中的外部项目安装指令，不修改当前生产、驱动、权重、服务配置或历史台账。

> **12 月 28 日接入修订**　按[合并后的开工顺序](README.md#order)执行。KE00–03 先补现有回执中缺的调用证据和状态反例，KE04 接已有调度对照，KE05 先算可行性。下文 P0 表示本专题的先决条件，不另开 GPU 窗口。

## 0. 执行摘要：我建议优先做什么

Kaze 的真正价值不是“Rust 引擎比 Rust 引擎更快”，而是**把模型特化的执行图、硬件层具体布局、可恢复状态、资源约束和验证证据组织在统一的可机器检查合同中**。Kaze 模型包适配了同一代 RTX 4090 和 Qwen4，所以值得认真拆解；但它的生产工作负载与本项目并不相同。已经精读两仓源码、原始结果和本项目最新台账，并由三名 Astra 6.2 Max 子代理分别独立审计运行时、GPU/模型包、反方性能与质量证据，再综合排序。

**建议融入现有 v524，不另起一个大改造阶段，也不全量重写。**

| 优先 | 值得投入的工作 | 与 v524 的关系 | 当期交付 |
|---|---|---|---|
| P0 | 执行身份、CUBIN 与形状证据的 fail-closed 验证；区分真正的 GPU 核执行与 Host CI | 01、02、03、05 | 一份可独立核验的执行回执和故障夹具 |
| P0 | 端到端事件对齐、低开销采集、可重放到达流 | 05、06、08 | 固定 trace schema、丢记录检查、关键路径与对照 |
| P0 | 受限的前缀/检查点直达恢复，保留 donor 与 valid prefix | 03、04、07 | 状态几何清单、短分支影子选择、精确续接 |
| P0/P1 | 先验现有让出候选 D，若 328 ms 被整块 prefill 支配，再评估基于耗时反馈的分块 | 06 | 既有 4096/2048/1024 桶的闭环选择，不重写调度器 |
| P1 | 目标分布守恒的八行内投机分配；区分真实接受率、草稿浓度、成本 | 08、11 | CPU replay 上界、单变量对照与随机带负控 |
| P1（条件） | QSA 短上下文精确旁路、同格式核资源检查、PLE 重复行去重及读区合并 | 05、11 | 先只测实际暴露和上界，够大才实现 |
| P2（条件） | .kew 思路的资产/页缓存驻留核算、专家和 KV 的可逆分层策略 | 04、07、12、18b/c | 主机源页、锁页与恢复关键路径的实际可行域 |
| P2（条件） | 用 Inkling 原生 R3 精确续接检验共用合同，C32 独立验收 | 13–17 | 同一证据格式，不把 Kaze Qwen4 结果外推到循环模型 |

最重要的事实：**Kaze 当前 Qwen4 包的普通 decode 支持多槽，但 spec_decode manifest 明确 max_seqs=1，不能把它的 B4 普通解码成绩当四会话 DFlash2。** 我们已有跨槽八行 verify，不能为了引入通用架构退化这一能力。另一个关键反例是作者将专家全常驻用于超长上下文的策略在实跑 242K/544K prompt 时显著降速，在 1M 合成场景才表现为收益。因此“全驻留专家永远最优”与“KV 永远在 VRAM 最优”都不是通用规则。

### 0.1 版本地基与研究范围

| 证据 | 固定版本 |
|---|---|
| Kaze 通用 Rust runtime（本次 clone/read-only 审计） | [8f11b440e98597d4448649d4e67daa9bf97dcdef](https://github.com/kaze-project/kaze-edge/tree/8f11b440e98597d4448649d4e67daa9bf97dcdef) |
| Kaze Qwen4 CUDA/CPU model package | [d02c348c2b9af78bae7671443cb927841d221e38](https://github.com/kaze-project/kaze-edge-qwen4-35b/tree/d02c348c2b9af78bae7671443cb927841d221e38) |
| 用户引擎当前 main | [37de801c00985a90e1bd973797a61365aad85c10](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) |
| 最新台账 | [v524 / 431f13ecc79fa54ffb05f6e9a31746beaa5de4e0](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0) |
| 现有综合路线 | [18 项研究顺序，projects/research/1226/README.md](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md) |
| Kaze 作者性能回执身份 | 模型报告标明 3422bfe、CUDA kernels 69a8d32、runtime 638467d；另 GSM8K 全量回执 2ab9cf3。不要用新 HEAD 为历史 GPU 回执背书 |
| 本项目最近 GPU 候选验收身份 | v523 / ebb983a，Host CI/GPU 807/807；main 37de801 合并 #32–55 后的 [Host CI](https://github.com/lkyprogramer/inkling-4090-engine/actions/runs/52064542368) 通过，不等于同 SHA 新 GPU 或生产验收 |
| 最后确认的生产 | 52f00d6；v523 实验后恢复，现场仍需重新鉴定。v524 §2.4 有尚未提交暂停/调度候选，不可当作 main 已实现 |

Kaze 两仓均 Apache-2.0；若复用具体实现，保留版权、LICENSE/NOTICE 和变更声明，另外检查依赖与模型资产许可。本文提出的算法方案可以独立实现。题集公开摘要只在授权范围内复算；私有工具请求、历史 token、日志正文不出原机。

## 1. 真实架构差异：把合同与执行边界拆开，而不是把整个引擎搬过来

### 1.1 Kaze 做了什么

Kaze 的 runtime 没有直接硬编码 Qwen4 的层数或模型名。由独立 model repository 生成 edge-1 manifest，指定权重与资产、设备、逻辑 buffer/state 及其实际 arena、由什么 kernel/CPU ABI 执行、Graph 的变量及依赖、服务协议。运行时加载/验证这些内容并驱动 CUDA/NVMe/CPU workers。模型包的 Python 只是构建和导出；Rust 进程、C/C++/CUDA kernels 执行实际推理。因而“Pure Rust”不是 GPU 内核无需 CUDA。

~~~mermaid
flowchart TD
  MODE["模型包: model.toml / precision.toml / kernels.toml"] --> GEN["gen.py + build.py"]
  GEN --> V["edge-1 verifier + SHA / CUBIN ABI"]
  V --> R["runtime: manifest-derived Protocol"]
  R --> A["Engine: GPU programs + CUDA Graph"]
  R --> S["pool / scheduler / snapshot"]
  S --> M["VRAM static / VMM / pinned DRAM / mapped DRAM / NVMe"]
  A --> M
  A --> W["CPU/DMA/NVMe workers: MemOp epochs"]
  W --> M
  A --> T["bounded step trace / offline replay"]
  S --> T
~~~

依据：[架构](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/docs/architecture.md)、[manifest 合同](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/docs/manifest.md)、[硬件 runtime](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/docs/runtime.md)、[模型生成器](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/scripts/gen.py)。

五种 arena 的核心作用分别是静态模型、固定虚地址/可变化物理页、实际锁页的主机数据、CPU/GPU 双方可同步的 mailbox、对齐磁盘冷数据。并不是五种新的缓存算法；更不是把每个 layer 的 KV 同时迁移五遍。执行器的 zero-JIT 指预编译加载，不等于无编译、不等于每次修改 kernel 无需重新生成和验证资产。源代码 static verifier 能拒绝描述错误、部分读写/竞态、错误 graph 变量与 ABI，但不会证明任何任意 CUDA PTX 的数值正确性，也不证明 GPU 活锁或所有失败时序。

### 1.2 本项目已有的边界

| 领域 | 本项目（37de801）现状 | 应吸收的增量 |
|---|---|---|
| 模型/形状 | Qwen4 ExecutionPlan 区分权重层、visit、state、tap；Inkling 原生 visit/pass；同一模型多深度不能共享不相容状态 | 输出可校验的 visit/consumer 表和立体身份，不实行外部 DSL 替代 |
| 模块加载 | kernels-src/build.rs 生成 fatbin，ops 确定 dtype 和 layout，CUDA Graph 按 slot/row shape 缓存 | 架构/产物/宏/shape inode 或 digest，显式拒绝不符合合同的成功回退 |
| 服务 | Chat+Responses；worker 所有权、pending queue、前缀/缓存、prefill yield；新 main 统一验证、计费和 shutdown | 分离可观测事件及执行回执；无需换 axum、tokenizer 或 API |
| GPU 状态 | StateTxn、Qwen4 Session::StateSlot、lazy verify、prefix/checkpoint、host parking 与 VMM | 只恢复实际必要区域，建立可恢复 token 边界、状态几何、时间轴；复用已有隔离 |
| 并发 | 4 个 running 会话，跨槽 verify_shares <=8 行；类别时钟/优先级；并非所有请求永久串行 | 先调度公平、采样和交错，不以 Kaze B4 作为重做合批理由 |
| 量化 | GSQ-RCO 六 IQ 格式混合，Q6 dense、BF16 HC、swift overlay；FP8 QSA KV、FP32 pooled index；Q6 T3 DFlash2 | 先完成 v524 09/10 的近名归因与等字节修补；条件才试 NVFP4/其他 format |
| 性能诊断 | RunReceipt v1、qwen4-prof、qwen4-spec、kbench、GPU events、固定回放、Taskbench | 协调同一 run ID、请求、形状、实际路由和关键路径，不另造永久 trace 服务 |
| 循环 | Inkling fixed native R3 执行 48 访问；C32 R2 36 次访问待验证；运行时仍有 reset-on-request | Kaze 合同与状态类型只能用于断言、测试；不能把 Qwen4 的 recurrent checkpoint 直接当跨 loop 恢复 |

[本地 ExecutionPlan](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/plan.rs) · [StateTxn](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kvcache/src/lib.rs) · [Qwen4 turns](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/turns.rs) · [RunReceipt](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/obs/src/lib.rs).

建议小步演进：现有静态 Rust 前向和专用核仍是单一事实来源；从它们导出可机器检查的执行身份，先做一个 model/shape/receipt 的薄层。后续二模型能证明接口有共用价值才抽取，不把模型循环执行语义挪进通用调度器。

## 2. 性能审计：速度领先能说明什么

### 2.1 同一 GPU ≠ 同一系统、权重或工作负载

| 配置 | 本项目 | Kaze 作者 |
|---|---|---|
| GPU | RTX4090 SM89 / 24,564 MiB / 450W，历史 GDDR 945.9 GB/s | 同 SM89 24 GiB / 450W，冷 L2 read 905.88 GB/s |
| CPU/RAM | Xeon Silver 4216，16C32T，单 NUMA 62.46 GiB | 双 Xeon Silver 4310，48T，1 TiB，报告多 NUMA |
| PCIe | Gen3 x16，实测 pinned H2D 约 8.1 GB/s | Gen4 x16，25.3 GB/s |
| 模型 | 原生 Qwen4 + GSQ-RCO（IQ 混合）+部分 Swift注意力 + Q6 dense +混合输出头 | RadixArk NVFP4 专家（全 256）、派生 Q8_b128 dense/HC/lm_head + BF16 scales |
| 索引/KV | 10 QSA FP8 KV+scale、FP32 pooled 4-token index；5 GiB pool，服务 206848 | q8_0 KV 10.6 KiB/token、FP8 index，VMM pool，1M capability 而非 1M 实际生产质量 |
| 草稿 | Q6 T3 训练/选择；8行分配，含 prompt lookup，已在 102 Pi replay 验收 | 5层 FP8 DFlash2，98,304 head 子集，active_k device-side；spec 单会话 |
| 工作负载 | Pi/Codex xhigh；固定回放、55题真实 high Taskbench（不是 xhigh）；8K/32K/128K/200K | high；llm-serving-bench v3.3 short/code, agent, long；T=0/1；GSM8K |
| 版本 | v517 GPU 面板 535540a；新 main 非同卡验收 | 报告 3422bfe /638467d；新 HEAD 非同次结果 |

作者 [HTTP 比较](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/docs/llm_serving_bench_comparison.md)、[四引擎 roofline](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/docs/system_roofline.md)。本项目 [v517 面板](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_final_20261225/README.md)、[v523 P2/P3](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_p23_20261226/README.md)。

### 2.2 吞吐、实际输入和分母必须一致

| 场景 | Kaze 作者真实结果 | 本项目历史 v517 | 可比性 |
|---|---:|---:|---|
| 普通 decode | short+code 221.0 tok/s | 8K 231.5 / 32K 229.4 / 128K 214.6 / 200K 205.3 | 不同权重和上下文，仅量级 |
| DFlash2 greedy | short+code 493.5；All104 475.0；agent 398.6 | 8K 432.9 / 32K 442.5 / 128K 411.5 / 200K 413.2 | 不同草稿、长度、提示、采样 |
| DFlash2 T=1 | short+code 484.4；All104 460.7；agent 378.1 | Pi 102 历史 T3 2.103 ms/token≈475.5 tok/s，含实际分布 | 不是配对；T3 统计边界需固定 |
| 实际 6,168 token (标记8K) | cold prefill 9,922 tok/s、decode 454.8 | 8,192: cold .641 s≈12,780 tok/s、spec 432.9 | 长度不同 |
| 实际 29,380 token (标记32K) | 10,624 tok/s、491.4 | 32,768: cold 2.470 s≈13,267 tok/s、442.5 | 长度不同；均非真实 task wall |
| 实际 242,523 token (标记224K) | 7,656 tok/s、476.7，单次 | 204,800: cold 16.106s≈12,716 tok/s、413.2 | 超出本项目当前部署 cap，不能直接作提升比例 |
| 实际 544,345 token (标记512K) | 4,551 tok/s、408.3，单次 | 未部署此档 | 只有容量可行性线索 |
| B4 普通 decode（合成） | 32K 6.47 ms/步，4×1000/6.47=618.2 tok/s aggregate | KV3 真实重叠2/4路 1.108/1.305 aggregate 倍率 | 不同负载，非四路投机或每路618 |
| 真实任务质量 | 200 GSM8K 197/200，1319 GSM8K 1288/1319=97.65%；不是 agent 工具闭环 | v523 真实 157→147/165（同题不同窗口），标准并发350→355/416；F2特定告警 | 指标不同，不能横向断言能力 |

计算 v517 来自每格生成 512 token 的实测平均，不是新的运行结果。GSM8K 全量回执报告聚合 599.8、逐题均值 627.8 tok/s、mean accept length 5.93；后者不能和本项目 3.460 committed tokens/round 直接相除，不同接受口径和语言任务。Kaze 的 HumanEval 758/822 tok/s 是这类生成分布上的速度，不是 HumanEval 解题正确率。1M 195.4 tok/s 属于 guard 合成 decode 1M，不能当作 1M 实际 prefill、检索、工具闭环或 1M 多用户。

**结论：** 作者的系统优化值得对照，尤其是投机和资源调度。我们现有 v517 的长 prefill、plain 与 spec 速度已处在相近量级；无法证明其整体性能更高。将 Kaze 的稳定输出、NVFP4 质量、内核运行与我们的质量门作同条件 A/B，才能判断真正改进。不用 493.5 / 432.9 作为预期增益。

### 2.3 Kaze 的 roofline 方法比它的 SOL 百分比更可借鉴

[作者报告](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/docs/system_roofline.md) 按实测 GPU/DRAM/PCIe/NVMe，给出形状相关 GEMM 峰值（BF16 M64≈36.8 TFLOPS、M2048≈170.5）、graph 节点和有效带宽。作者模型普通每 token 活跃权重 2,958 MB，其中 GDN 1,028MB、MoE566MB、head517MB、HC345MB、QSA290MB、shared/router170MB、PLE42MB；仅权重读取的估算下限 3.27ms，合并状态访问估计 3.85–3.87ms，实测4.52–4.70ms。这些是作者模型 Q8_b128、NVFP4、完整 head 的逻辑模型，不是本项目 Q6+IQ3_S 实测 DRAM。

本项目 persistent L3 已因 grid/原子屏障成本与 graph 依赖切换相比收益不足而结案。不能把作者归因于 kernel drain 的 0.67–0.83ms 当作本地仍可省的漏算时间。更应借鉴其 four engine critical path：GPU kernel occupancy、H2D、host worker、NVMe 分开计量、用事件并集或依赖图计算关键路径，不能把所有时间重叠相加或将 112% SOL 当突破硬件理论。其 adaptive m* 对照是静态 K8 的理论 floor，实际执行工作量变少，分母变化。

**量化上界范例（非承诺）：** 若一轮 7.2755ms，实际能消除 0.10ms 关键路径且接受量不变，最大吞吐改善 7.2755/7.1755−1≈1.39%；若希望每轮变贵5%仍提升5%，需从3.460增长至约3.815输出 token/轮。只有同窗口实测的增益才入账。

## 3. 现有台账 18 项逐项落点

不是再做 18 项。下表说明新证据落在哪里，重复任务直接复用。

| v524 项 | Kaze 对应的增量或反例 | 本文工作 |
|---|---|---|
| 01 基线/归属 | 固定实际二进制、manifest、shape、trace、ABBA；禁止新 HEAD 引用旧 GPU 结果 | KE00、01 |
| 02 加载与能力 | Verified typestate / 参数、layout、真实 GPU artifact、动态变量守卫 | KE01 |
| 03 续接不变量 | snapshot 的 PagedTokens/PerSeq/Carry，跨流依赖和供体状态完整性 | KE02 |
| 04 页/准入 | 不变虚地址、物理页、共享引用、在途内存，避免 double count | KE02、07 |
| 05 时间线 | 低开销固定记录、SPSC、掉数、四引擎 span 和 workload compiler | KE00、03 |
| 06 混载 | 时间反馈 prefill slicer，必须先查 D 是否已解决 328ms | KE04 |
| 07 前缀恢复 | hybrid checkpoint 可恢复长度 vs 文本 LCP；恢复成本不是最长前缀 | KE02、05 |
| 08 八行 spec | 因果自适应 m* / accepted count；模型包 B1 spec 限制 | KE06，现有八行不降级 |
| 09 近名/稀疏/采样 | 形式化 p/q 支持集与正确性负控，不用 GSM8K 代替 F2 | KE06、08 |
| 10 同字节专家修复 | Kaze 高精 NVFP4 可作参考，不直接换掉 IQ3_S；延续等字节工作 | KE08（条件） |
| 11 当前热点 | SM89 QSA/GDN/MoE 形状、register/shared memory，先算执行频率和净关键路径 | KE03、08 |
| 12 容量 | 专家保留 vs KV 尾部，PCIe 与主存压力真实反例 | KE07 |
| 13 Inkling R3续接 | 运行身份与读写状态清单复用，Kaze 没有 Inkling 模型实证 | KE02、08 |
| 14 C32 完整生成 | 同一题目与初始条件，各臂生成自己的历史，禁止跨深度复用缓存 | 保持原计划 |
| 15 R2 草稿 | m* 只能以自身模型及强 R3 draft 重新标定 | KE06 的方法，不抢排期 |
| 16 Thinkingless | 按真实输出总耗时验收，不将少 token 当单步加速 | 保持原计划 |
| 17 跨遍写读 | visit/checkpoint/map 校验、同一物理层不能混跨 pass | KE02 |
| 18 条件研究 | 兼容的 NVMe、低精 KV、新权重、树投机均条件触发 | KE07/08，不自动开启 |

以上采用 v524 “架构→Qwen4→Inkling→储备”的排序，不将新文档当作另一套必须全部上线的路线。先完成基线与真实暴露，否则本方案自动停在 CPU 准备阶段。


## 4. KE00–KE03：先完成可复算的底层能力

### KE00 — 重固定资产、结果与基线（P0，CPU-first）

**目标：** 给后续所有实验同一组可信分母，而不是拉新引擎就开跑。其产物并入 v524 01，使用既有 ledger 工具和实验输出结构。

- [ ] 在开始窗口先读取 main、4090-report、现有工作树候选、已签收结果、生产当前身份。当且仅当无等价合格回执时才补测。保存根 commit/wt diff 的 hash、模型及专家资产 SHA、PLE、overlay、目标/draft vocab、草稿、状态布局、预设展开值、构建目标、CUDA/驱动/主机负载、请求集和评分器。
- [ ] 以已有 v523 的 3,104 个固定请求、真实题 55×3=165、候选 147/165 等公开数值测试结果验证器，不能把固定 54题、真实55题交集误当齐全。以 v524 修订后的 reference/test fixtures 校验漏放/误拒；旧 v1 纵向回显保留。
- [ ] 实验身份三列：历史已验证、目前源码、实验运行。main 37de801 的 Host CI 和 #32–55 变更建立独立基线；避免使用旧 807/807 的 pass assertion 对新 SHA。若 v524 已有同窗回执或本地未提交工作树，复用而非改动之。
- [ ] 各臂实际生效的精度、草稿、GPU shape、前缀缓存状态与用户默认 xhigh 记录在一次尝试身份中；真实任务 high 和 xhigh 分轨。检查少一题、重复一题、错误臂、旧资产、未经检测的启用开关、未执行的 kernel 为红灯。不得删除失败和超时成本。

**基线数据合同：** 优先读取现有 v523 对照与 v524 计划，未授权不要读取或导出原机私有 Pi/Codex 对话、自由文本、日志。执行器只接明确允许的合成题、公开题或本机内部私有题 ID；对外只写摘要。新实验维持原机原有的 GPU 运行合同、排空和可回滚二进制。候选在独立工作树、独立构建目录，不把外部项目的模型下载或安装直接挂到生产。

**成功：** 所有预先枚举的正负控都按预期；回执能区分三种版本身份。只在 CPU 可验证，不宣称推理性能提高。

### KE01 — 薄执行合同、产物验证和 Span Replay（P0）

#### 4.1 源码证据

Kaze 的 [verify_manifest](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-manifest/src/verify/mod.rs#L480-L485) 跑 1–7 条 pure manifest 检查，[verify_artifacts](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-manifest/src/verify/artifacts.rs#L26-L66) 补第8条资产/存储校验。rules_core 检查 state/buffer/dtype/shape；rules_ops 校验参数和 launch；rules_programs 检查 call 的 device、图变量和 reset；rules_liveness 检查资源依赖；cubin_abi 解析 CUBIN 参数。其 Verified/Protocol typestate 不是通用形式化 GPU 正确性证明。模型包 [kernels.toml](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels.toml) 对 kernel artifacts 做声明；本地 build.rs 已经按顶层 CUDA 文件构建 fatbin，不必另做全套 manifest DSL。

Kaze [span_replay.rs](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-test/src/span_replay.rs#L1142-L1177) 把变化算子段与相同输入对照；整数输出要求逐项匹配，浮点比较考虑同臂噪声底，未覆盖跨段/global state 则 Inconclusive。不是“任选几个 logits cos 相同就通过”。应引入该证据形状，而非移植全套 span 调度。

#### 4.2 建议实现面（名字为草案）

在现有 obs、model plan、loader、kernels 实验入口加只读导出。第一阶段只支持实际生产 Qwen4 预设和一个 Inkling 原生 R3 测试，不全模型支持：

~~~text
ExecutionIdentity {
  build_sha, binary_sha, kernel_artifacts[], sm, compile_flags,
  model_id, asset_hashes[], effective_settings_hash,
  tokenizer_hash, prompt_protocol_id, draft_hash, layout_hash
}
VisitDescriptor {
  model_family, weight_layer, loop_pass, visit_id,
  state_slot, state_kind, causal_phase, read_ranges, write_ranges,
  target_tap_id_or_none
}
KernelDispatchReceipt {
  logical_op, symbol, active_device, effective_dtype,
  rows_total, rows_valid, logical_stride, shape_bucket,
  graph_mode, fallback_reason, artifact_hash
}
~~~

不要求每轮重算 SHA，也不在产品热路 allocation。启动时验证 once；选择 cache 后记录实际 shape/降级路径；诊断开关关闭后不额外同步 GPU、不持久化私有明文。只有触发真实算子测试才计算独立 artifact 哈希；模型大权重哈希允许可信的当前已验证资产清单加文件身份+变更触发复核，禁止每次输出重复哈希整份模型。

[事实] 在 `37de801` 的 `crates/kernels-src/build.rs` 已能找到架构、编译器与 fatbin 信息，主机构建可没有设备产物。先核对[四批已有入口](README.md#reuse)。`--print-settings` 只到 `pre_device`，`q4_assets` 只看元数据。不能把 Inkling CLI 的回执、Qwen4 的设置预览或一次成功启动当成某个核已执行。

[待验证] 先选一条 Qwen4 合批 verify，按实验、臂、boot、请求、轮和执行段连接三份记录。计划给出预期分支，构建记录给出可用产物，隔离诊断记录实际选择、有效行、图重放和回退原因。故意使用正确开关但全采样的负控，贪心提前回读命中应为零。没有调用证据可保留功能结果，不能给该核归因。

候选位置：core/settings.rs、model/qwen4/plan.rs、model/dflash2.rs、kernels/src/ops/matrix.rs、kernels-src/build.rs、obs/src/lib.rs、现有 testing/selftest 与 kbench。不要在现有 source tree 硬塞 Kaze 所有 133 个 ops；第一批只选择一个 Qwen4 多行 verify 和一个 Inkling 跨遍 msg mix 作为夹具。

- [ ] KE01a CPU 正反例：非法/重复/越界 DFlash2 tap、target/draft 词表不一致、错 SM 架构、未支持 dtype 的 fallback、遗漏 state visit、同形异址 stale graph；对正确配置导出后与已存在 ExecutionPlan 真实布局一致。
- [ ] KE01b 产物核对：记录 compiler/version/SM/flags/macro/头依赖与 fatbin/SASS artifact；修改公共头、private header、目标架构分别让不相容缓存失效；正常 host-only build 允许，但状态标为 NO_DEVICE_TEST 而非 GPU PASS。
- [ ] KE01c Span 输入：选择一个已知执行符号，冻结实际布局、stride、尾块、mask、RNG、必要权重/状态 fixture；老实现与自己重复、候选与旧实现按形状分别验证。输出整数 TopK、页索引、路由、token/accepted_count 必须 exact，浮点仅在原合同允许时按 ULP/误差尾部，保存首个差异；另比较 next-step state。空覆盖、旧测试未调用候选号、补齐了输出未验证内部 state，全部标 INCONCLUSIVE。
- [ ] KE01d 真实调用证据：在隔离窗口用实际序列确认 candidate symbol、真实 active rows、graph 与 fallback；CPU 测试能表明资产逻辑可用，不能测速度。正式 ABBA 关闭 probe，非诊断运行不能偷偷改变路径。

**晋级：** 所有合法预设和同形旧数值不变；不相容配置早失败。无真实核执行证据停止后续 benchmark。纯架构改动固定回放 A/A、B/B 0.99–1.01，耗时 B/A 95%CI 上界 ≤1.005（沿用 v524 目标）；不能达到需解释并撤销。收益是减少未来错误结论与回归成本，不计入 tok/s。

### KE02 — Hybrid state 的精确恢复合同与有限事件 oracle（P0）

#### 4.3 Kaze 源码对应

- [evaluate_snapshot_restore / build_snapshot_restore_data](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/snapshot_io.rs#L2053-L2174)：纯 KV 可按 token LCP；混合模型要求 snapshot 的完整终点或真正匹配的中间 recurrent checkpoint，不可任意截断。按每个 PagedTokens state 自己的 page_tokens/page_bytes 裁切，只恢复合法长度覆盖的页和对应 PerSeq/Carry；共享供体保持。
- [serve_backend 结束边界](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/serve_backend.rs#L3379-L3426)：实际 accepted/verified 超出 EOS/输出预算导致可见长度较短时，hybrid 需要失效多推进的递推状态，避免按文本长度直接假装回退成功。纯 KV 与混合状态区别非常关键。
- [rules_liveness](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-manifest/src/verify/rules_liveness.rs#L444-L488) / [向量时钟检查](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-manifest/src/verify/rules_liveness.rs#L684-L758)：根据读写/guard、GPU lane 与 worker、event/Wait/Signal 构造先后关系，检查未排序写冲突、缺失新 trigger。Kaze 本身不能保证 CUDA kernel 内的竞争没有 bug。
- [actor promote generation](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-serve/src/actor.rs#L799-L835)：过期恢复结果不能复活已取消请求。
- 本地 [StateSlot/restore](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L1420-L1494)、[residency](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/residency.rs#L1216-L1247) 已有失败回迁隔离。新的 main 已保存 undrained host restore 双端，等同步成功才归还，不是需重写的部分。现有 local plan 07 早已提出短分支直达恢复，Kaze 补实现依据与负控。

#### 4.4 可恢复边界（不增加新 cache 格式）

[事实] Qwen4 的常规投机轮从已消费位置 p 开始，锚点加 k 个提案参与验证。令 a 为判定接受的前缀，h 为 `emit_round` 裁到停止、预算和输出边界后真正保留的提案数。成功提交到 **p + 1 + h**，其中 0 ≤ h ≤ a ≤ k。补出的下一 token 待消费，强制闭合和回滚另记。见 [emit_round](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine.rs#L737-L755) 与 [合批提交](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/turns.rs#L600-L616)。消费位置、可恢复位置和客户端可见输出分别记账。只在同一分支向前执行时要求单调。

[待验证] 恢复先验来源 RunId、合法切点、模型、精度、布局、盐与完整前缀。允许 rewind 回到旧切点，回迁抵达由 [slot_arrived](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/state.rs#L1498-L1507) 赋新 RunId。以来源、目标代次和复制完成事件证明交接，拒绝旧代次回调。恢复点须同时包含以下状态。
1. 10 QSA 的 FP8 K、V 与 scale、FP32 index 完整四 token 块及未封口 tail；
2. 30 GDN 的 recurrence FP32 状态、卷积 tail；
3. PLE n-gram history 及卷积；
4. 目标逻辑位置、草稿 KV 环/特征及 state identity、懒提交（pending/unmade）；
5. 页映射、prefix chain、owner/refcount，任何在途 DMA 的两端不可重用。

Inkling 需要另按物理 layer、visit/pass 分配 global KV/SWA ring、conv/coda/depthmix 等状态；同一层多遍访问的缓存不得按 layer ID 合并。C32 改 R2 是新身份，不能重用 R3 checkpoint。只有 R3 自身历史精确续接通过才把热续接扩展到 R2。固定 R2 和 C32 的冷算整题对照只依赖可信的 R3 冷算。保持 native model 精确前向，服务 worker reset 尚未改变，不能用 Kaze generic snapshot 宣称 Inkling 续接实现。

#### 4.5 实验任务与失败注入

- [ ] KE02a 在现有 qwen4engine/sim.rs 加小状态 fixture：StableSlotId+generation、refcount、mapped ranges、committed/restorable/emitted、copy issue/complete/cancel。用事件图或小型有限状态枚举验证 GPU compute / D2H / H2D completion 的先后，不需要把所有 CUDA kernel 搬进 JSON 或引入全局 TLA+ 重构。
- [ ] KE02b 枚举 A 发起 D2H→取消→槽 A 被复用→旧完成信号；旧完成不能发布新槽或提前释放；恢复失败且 stream 未 drain 两端保留、后续 reap 正确；接收错误但共享 prefix donor 留存；错误映射部分完成则释放已经证明安全的页，保留原主机快照。
- [ ] KE02c EOS 在第一/中/末个已验 token，stop 跨片段，max_tokens 截断，错序提交、复用 stale handle、前缀 hash 碰撞但 token 不同、same prefix different salt、同 token 对应不同历史/不同 loop pass，必须拒绝或按 old safe fallback。结束后再追加一 token 比原 plain 续写，不能仅检查用户可见字符串。
- [ ] KE02d 执行真实形状的状态对拍：rejection length 0…k，普通 & verifier，索引未封口位置 4095/4096/4097；尾部短分支、主会话插相邻两短会话、重新回迁；同一共享 slot 内多个 replay / cross-slot 独立，不允许持有过期页。失败时 quarantine 清账，关闭候选仍能恢复原状态。
- [ ] KE02e Inkling 固定 R3 做同一可恢复身份夹具，CPU oracle 用访问映射而非模型名称；若 worker 无续接能力只记录 gap，按现有 v524 13 先实现并独立验收。

**通过条件：** small fixture 的所有有效序列满足所有权和空间守恒，非法序列 fail closed； GPU 代表性序列全部正确、逐 token/必要下一步设备状态过门，无资源泄漏、跨盐复用、丢失、静默补答。新失败类别先修复，停性能探索。不是安全证明或加速数字。

### KE03 — 低开销 trace、真实算子成本和四引擎对账（P0）

Kaze [ring.rs](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-trace/src/ring.rs#L33-L90) 定长 256B StepTraceRow；[try_push](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-trace/src/ring.rs#L307-L326) SPSC 满则丢且计数、不阻塞生产线程；[workload compiler](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-trace/src/workload.rs#L274-L323) 将 trace 映射为测试 workload。Trace 视图本身不是完整任务因果链；尤其合成 benchmark 不能替代真实到达时刻。Kaze 的 CUPTI 部分主要是探测/可选集成，不代表可以绕过本机 RmProfilingAdminOnly 限制。不能为本研究改驱动权限。

建议增量不是重写 metrics，而是扩展现有 stats 和 RunReceipt，输出同义的小型 record：
- RunID、匿名 request/slot/epoch、phase、active rows/padding、真实从属 prefill segment；
- 计划/实选 kernel symbol、graph hit/fallback、GPU event 区间、候选开关；
- 排队、服务调度、GPU/CPU worker、传输、I/O、同步和 SSE 发送/客户端首字；
- 逐轮提案数、接受数、已消费和真实 emitted、取消/stop、每槽缓存/已映射页数；
- 数据平面仅匿名计数、形状和聚合，不导出 token IDs、请求原文、工具调用参数或可恢复生产轨迹。

~~~text
GPU busy = measure(union of completed device intervals)
Hardware-transfer bytes = physical transferred bytes by direction
Total task wall = terminal_time - arrival_time
Task seconds/success = all attempts wall seconds / success count
~~~

同批成员共享 GPU span，不能累计每成员的经历时间作为 GPU 时间。冷读/热读分离；CPU 工作与 DMA 可以重叠，关键路径按先后依赖找不可隐藏部分。启动一次估计 DRAM/PCIe 页粒度与实际 H2D，不能直接使用作者 25.3 GB/s。

- [ ] KE03a CPU 合成 trace：有意掉一条、重复序号、交换 epoch、错误 batch id、重叠两个 span；drop_count>0 时不能宣称完整对账，诊断以不完整标记，正式比较重跑完整配对单元。
- [ ] KE03b 复用 v523 mix 所有时间点，重现 B1 累计成员时长与行分摊、客户端 328.266ms 间隔；生成固定-clock 根到达和闭环后继两套独立 trace，工具完成按依赖触发。
- [ ] KE03c 影子 replay：对每层、矩阵格式、shape，计实际 active rows、每层 unique expert union、真实 route grouping、核符号和读写量。Kaze 的 256·[1−(248/256)^m] 是均匀独立路由的近似，不适用于相关的 MoE 请求。以实测 expert union 和每个 tensor 的真实字节取代。只在合成或授权本机诊断开启 route trace，正式关闭。
- [ ] KE03d 无探针 A/B：关闭记录要求无额外 per-round 堆分配、同步、读回、图变化；开启记录用 1/2/4/8 行和 8/32/128/200K 双轨实验量时，记录丢记录率、附加 CPU/RAM、写盘负载。若实际 overhead 高，降采样而非推断完整。
- [ ] KE03e 输出数据：同一次运行的 GPU/CPU/DMA/NVMe 和客户端时间线，实际形状 frequency distribution、p50/p95 各路径、可消除 critical span。独立核计时与未挂 profiler 的服务运行分开。先取一个真正热点，再考虑其他。

**资源估计：** 定长 256B × 1,000 events/s 仅逻辑 0.244 MiB/s，容量 32,768 records≈8 MiB 理论缓冲。实际请求、span 数、原子存储、序列化、文件页等另量，不能将 8MiB 当进程增量实测。低成本先用已有日志/JSON，SPSC 只在同步写出确为问题时实验。默认关，不新增常驻诊断服务。

## 5. KE04–KE06：直接面向主 Session + 子代理的服务改进

### KE04 — 按观测耗时限制 prefill 片段（P0/P1，继承 v524 06）

**证据：** 现有 v523 P95 首段 469.567→153.992ms，但首段后最长空档 12.099→328.266ms；完成 P95 581.498→580.486ms。8次样本，不应外推稳定 P99。旧 200K prefill 16.106s /50个4096段≈322ms，仅是“长块挡住交互”的线索。须先将 SSE 端长停顿与 GPU/CPU 真实执行对齐，判断是 chunk、复制、调度类别时钟还是发送链路。

Kaze [PrefillTimeSlicer](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-pool/src/scheduler.rs#L637-L719) 在 chunk 完成后更新 EWMA (0.25)，有竞争时选择以时间预算换算、对齐256行的块，无竞争走大块；[actor 接线](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-serve/src/actor.rs#L2099-L2123) 成功后才发布已完成 prefill，背景工作经进展预算允许。通用默认目标1800ms、chunk 2048–4096、2个decode步、16步背景预算等只是一组作者默认值，远超本机交互目标，不能照抄；model override 与真实运行需另外核对。

**实验次序：**
1. 沿用[总路线 06](../1226/README.md#r06) 的编号。A 保持 4,096 行，D 只改让出顺序。先读既有实验的完整回执，保留每版参数和同父对照。早期候选保护 200 ms，12 月 28 日所见 `codex/abba-integrated-20261227` 工作树为 384 ms，排除尚未打开的恢复和小于 2,048 行的后台预填，并限制类别提前量。工作树不能代表验收结果。
2. 仅当 D 未达标且时间线证实仍在等整段预填时，分别比较 A 与 B（竞争时 2,048 行）、A 与 C（竞争时 1,024 行）。空闲用 4,096 行。换块长时不叠加让出策略。Y0/Y1/Y2/Y3 依次对应 A/D/B/C。
3. E 影子控制器；先用观察到的不同 context、形状、缓存热度、数据传输、H2D 来预测 1024/2048/4096 的执行时长，只有经过合法形状和数值验证的桶才可选。可用上一块 EWMA，避免未知形态直接外推；先查真实 P95 不只是均值。将目标区间作为试验（候选首段后的 328ms ×0.7≈230ms 门；不是每块必须230ms），只对下一未提交段做选择，禁止抢占已经执行的块。实际片长受 tmax、前瞻数据、最后/尾部 tap、QSA/GDN state commit 限制。

~~~text
candidate = largest valid bucket with estimated_critical_ms <= budget_ms
fallback = unchanged baseline plan if no verified prediction is available
if no competing decode: use existing prefill plan
never change current in-flight segment; after completion update time estimator
~~~

在本地模型常用 PrefillRun 的原始分段入口接入，不另建全局 scheduler；保持类别公平、老化、后台最小服务量，禁止牺牲后台任务完成来优化第一字。

- [ ] 固定 main 200K + 短 scout 两个长度 8K/32K；另有 128K 冷预填晚到交互、回迁、热命中、取消、长答。每主场景至少30组配对，根到达固定相位，多样化落在块内1/4、1/2、3/4，顺序交替。
- [ ] 对照按 tokens、前缀身份、draft taps、末尾处理、PE/PLE history、下一轮 logits 与原始请求完成一致性；若数值可变则升级 real2/real3。
- [ ] 指标：晚到交互首段后每请求最长间隔 P95 降≥30%；含首次等待的最长静默不能恶化；主会话 TTFT、完成P95、后台完成时间建议分别≤1.03×；背景最长停顿单列，不能饿死。通过≥30组而区间仍宽只叫 pilot，增加配对量。
- [ ] D 已达标就结束。首段变快但短流中后段仍长时间停顿，按未达标处理。回迁阻塞转 KE05，发送链路转 KE03。只有固定桶有收益且不同负载需要不同桶时再试 E。质量、总时或公平性退化即退回 A。
- [ ] 关闭候选按原现有预填分段与恢复状态运行；不改变已部署配置。

### KE05 — 恢复成本影子定价与短分支直达（P0，依赖 KE02、03）

Kaze [snapshot_io.rs](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/snapshot_io.rs#L2053-L2237) 支持匹配真正递推 checkpoint 再恢复各状态前缀，且保留 serving donor。我们的 v524 07 已经有 shadow cost 和 direct restore 的方向，当前源码 [residency.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/residency.rs#L1342-L1407) 有 own/shared/cold 及 reserve rows 约束，仍会为旧回答全长预留映射。短分支使用真正合法的旧 checkpoint，而非文本 LCP。

对每个可行候选 c（当前槽、共享前缀、host 自己、cold），先复用 room/park/page accounting 将不可行选项排除，再估计：
~~~text
J(c) = queue_wait + actual_mapping + unhidden_copy
       + prefill_from_valid_checkpoint + commit_tail_cost
       + weighted_future_eviction_cost
~~~
候选集必须保留 firm 主会话的保护和运行中的增长/检查点预留，不能用廉价未满足内存的候选取胜。未来驱逐损失单列，第一阶段不靠预测未来真实对话正文。

**理论规模：** 若已证明 checkpoint 后 16,384 旧回答 token 不必再移，FP8 KV code plane 10,240B/token ×16,384=160 MiB；H2D 8.1 GB/s 约20.7ms 理想串行复制量尺。对方 25.3GB/s 约6.6ms。实际索引、尺度、GDN checkpoint、未封口块、已共享页、并发等待及 DMA 遮蔽决定端到端收益。若能少映射页也另算准入，而不是将160 MiB 再与已有池高水位重复加；显存页粒度2MiB。

**实施：** 保持当前完整 host copy；选中合法 checkpoint 后仅复制其覆盖的 K/V region、scale/index（最后块独立写）、PerSeq/Carry checkpoint 及草稿/PLE 历史。复制完成并核验 generation 后才发布目标，旧完整 donor 不被释放；取消只丢候选。回迁失败按本地新 main quarantine 缓存规则，不触碰已提交生产状态。

[待验证] 首版只接 `HostParked::own_chain` 中由 [Chain::hit](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/prefix.rs#L101-L142) 核实的新请求严格扩展的同盐提示末检查点。停放链不带任意中间 mark。共享前缀无旧回答尾可裁，另作负控。完整源保留到目标就绪，若新布局不能同时容纳在途状态，仍走原可行路径。

- [ ] KE05a 记录所有实际复用路径，对比无条件最长前缀、现策略和估计最快；无替代路径实测时标未知，实际已完成路径不要虚构另一个成本。
- [ ] KE05b 离线留出到达轨迹，观察机会比例、净成本，再检查 checkpoint-only 恢复合法性。若乐观上界不足受影响 TTFT P95 10% 或全量固定模型时间 1%，不实现。
- [ ] KE05c 固定旧历史总长 204,800，提示末检查点取 188,416 或 172,032，旧答分别为 16,384 或 32,768。另留新分支的输出余量。不能在 206,848 容量内给 204,800 的提示再追加 16K。分别测试盐、代次、只有文本公共前缀、四行封块和页边界前后，核查新分支下一步及原供体继续生成。
- [ ] KE05d ABBA 固定请求，逐一切换来源选择（不变 copy）、仅缩短 copy（不变选择），最后单独测组合。采集 H2D bytes、wall/critical path、mapped pages、回迁 P95、cold prefill/reuse、被驱逐请求后续等待。
- [ ] 若主会话恢复失败、资源账不闭合、错误性命中、漏写 tail，立刻停止，回旧 restore 路径。本地当前约几十/百毫秒级 warm restoration 不必被人为改成更弱的 baseline 来显示收益。

### KE06 — 八行以内的因果投机策略与正确性（P1，依赖 KE00、03）

#### 5.1 Kaze 实际能够做什么

[model generator](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/scripts/gen.py#L7958-L7993) 明确 prefill max_seqs1、decode max_seqs configurable、spec_decode max_seqs1/tokens_per_seq8。[runtime supports_ragged_batch](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/spec_decode.rs#L291-L339) 检查程序上限、buffer/stride/accepted_count。多路 ordinary decode 不是多路 spec；无合格 spec arm 时 [serve_backend](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/serve_backend.rs#L3273-L3275) 会走普通路径，实际每槽1输出而非 speculative=true。不要把该模型包称作原生跨会话 DFlash2 B4。

Kaze [qwen4_dflash2.cu](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_dflash2.cu#L2476-L2519) 在 greedy 用硬编码每行 step cost 5.50…6.90ms 估算 renewal reward，自适应截断 m；[stochastic selector](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_dflash2.cu#L2671-L2731) 以此前已抽提议的 q_i(d_i) 连乘 × 当前抽样前 sum q_l² 做阈值参考，tau=.35，min 2 proposals。当前分布的 concentration（碰撞概率）是代理，不是实际 target 接受率；该作者的 hardcoded cost/temperature scaling/filtering 不能照抄到 Q6 T3。作者算子 [verify_sample_split16](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_dflash2.cu#L2750-L2814) 使用 min_p→top_k→top_p 的 p，残差与接受采样；[unit stochastic test](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/tests/unit/test_stochastic_dflash.py#L587-L645) 主要检查固定宽8时首枚输出的统计，大支持域有分组检查，不能证明多轮联合分布、动态自适应和独立会话 RNG。

本地 [block_rows/share_rows](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/qwen4engine/turns.rs#L288-L308) 已实现可用行分配、lookup vs DFlash 的概率模型。 [Guess](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/draft.rs#L225-L241) 明确采样不能用已抽 token 的本位信息选择是否提议。本地 [verify_shares](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/lazy.rs#L413-L534) 已跨槽 row table。旧 KV3 的真实2/4路 aggregate 1.108/1.305 未到1.2/1.4；9–16行推算0.753<0.765 token/ms，单流成本截断仅0.4%、整块1.20%未达1.5%。不据 Kaze 重开这些结案。

#### 5.2 只在当前 8 行内做分配

A 原始分配；B 区分 lookup / model draft 的来源与真实概率；C 在 B 上追加 position、当前形状、历史 accepted survival 和实际开销估计。只对已被选中的 active sessions i，在每成员至少一行锚点、sum(1+k_i)≤8 条件下枚举候选。目标是最大化预期消费量/实际轮时，并受公平性约束；不要把权重化目标当未加权吞吐。每候选 C 记录实际执行行，而非最大宽度。
~~~text
E[consume_i | committed round] = 1 + sum_j Pr(kept_prefix_i >= j | causal known facts, committed round)
score = sum_i class_weight_i * E[consume_i] / expected_gpu_critical_round_ms
cost(w) measured by actual total rows + draft + verify + commit + sync
~~~
重用过去的候选结果可以影响后续位置，但选择本位是否提议时不能看本位实际抽样 token。EOS/结束预算/未提议截尾单列，不能把缺测当拒绝。p/q 必须是实际温度与过滤后归一的分布；如果变动了 q，则按新的 q 计算接受 p/q 以及正残差，禁止用原始 logits 直接代替。以 v524 08 事后上界/position survival 做标定，而非重新调高草稿长度。

[待验证] 先跑 [TU01 的抽样选择负控](Tundra-Qwen4-Inkling-SM89-Optimization-Exploration.md#tu01)。上式仅对成功提交且有锚点的成员成立。取消、未执行、空成员不领锚点收益，失败和重复计算仍占用时间。目标对比用总有效产出除以整个时间窗。

- [ ] CPU 先用 tiny vocabulary 2–4 token、多回合、独立 seeds 的精确枚举计算 p/q，覆盖 q支持子集、p/q=0边界、tie、top-k/p/min-p、q与p不相交、拒绝发生首/中/尾、全接受、budget/EOS，验证拒绝残差与可见输出联合分布。对同算法固定 RNG tape 做路径相等；不同无偏算法不要求每个 seed 生成相同串，但须预注册联合分布与 RNG 消费语义，不能默改旧 API 合同。
- [ ] 受控合成的跨槽 seed/取消/恢复、重排、草稿 cache state、回退到 plain，下一轮继续同状态；不要让 C32 原生 R2/R3 共享不相容 draft tap。
- [ ] 将历史 Pi 102 T3 和真实合成 fixture 的 proposals、accepted/consumed/emitted、尾部裁剪、温度、候选来源、shape 对账。离线 oracle 若收益上界 <5%，直接保留 A，不占用 GPU。
- [ ] 单卡 ABBA 8K/32K/128K/200K，单主、主+2子、四用户不同长度，排队到达按固定时表而非 closed-loop 客户数；统计 total emitted/ms、每路及优先级 P95、最长停顿、任务成功率、每解秒数、公平性与容量。
- [ ] 在线候选总有效 token/ms ≥+3%，且主会话 P95、任务和正确性门均过；不能以更多静默或不运行后台获得总吞吐。候选无效/不兼容 RNG 时切回原 row allocation/原 draft。正式声明收益仅在可证边界。

**开发成本：** KE06 第一阶段仅离线及 test fixtures，1–2个工程日量级（不承诺实际工期）；在线策略小范围更换需同窗真实验证，预计 2–4日另列实际运行时间。禁止在 KE00–04 未固定回执和质量时并行部署。

## 6. KE07：真实容量与冷状态分层（条件研究）

### 6.1 物理账优先

| 量 | 本地 Qwen4 | Kaze Qwen4 | 含义 |
|---|---|---|---|
| 路由专家 | 12,512 MiB，六 IQ 混合 | 17,280 MiB，全 NVFP4 | 本地少4,768MiB=4.656GiB，和 v518 换回 NVFP4 需额外约4.7GiB一致 |
| 10层 QSA 含尺度 KV | 10,400B/token FP8 | 10,880B/token q8_0 | 200Ki 对方逻辑 KV 反多93.75MiB，1M不是得益于压缩率 |
| pooled index | FP32约1,280B/token | FP8约330B/token | 206,848位置理想差187.4MiB；会改变索引精度，非无损 |
| VMM pool | 5,120MiB，仅状态池 | 19,284MiB，含 expert_cache | 不可直接相减；不能再把池内用量加到整卡显存 |
| PLE | 现行 mmap/pinned upload，按真实运行版本查 | FP8 19.07GiB，mmap 或 NVMe | 不可比较不同精度/文件的行读延迟 |
| 主机 | 62.46GiB；v524 快照 MemAvailable≈40.44GiB；swap约1GiB全占用 | 1TiB；作者 raw safetensors VmHWM45.6GiB，.kew 17.7GiB | RSS差并不意味着整机释放27.9GiB，文件页缓存、mlock、IO staging 另量 |

[Kaze precision.toml](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/precision.toml) · [v524 页账](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md#L207-L225) · [Kaze vmm_controller](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/vmm_controller.rs#L38-L133)。

Kaze [gen.py PLE auto-tier](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/scripts/gen.py#L197-L217) 的 RAM 阈值为检测到≥65,536 MiB且预算为0或≥49,152MiB；本地 Linux 可见62.46GiB，可能默认走 NVMe，不能只根据标称64GB做判断。swap已经分配占满只是历史快照，并不证明正在换页；测窗口内 major faults、swap-in/out、实际锁页和 MemAvailable。不要改变 swap 或系统缓存。

按 v524 历史布局，2MiB VMM 粒度、10层 QSA×2个 region，每行512B；每槽固定408MiB+一个104MiB checkpoint。含开始前瞻4096行，三槽容量预测如下：

| 200K 主会话外加 | 只按输入长度 | 含前瞻 | 对 5120MiB 余额 |
|---|---:|---:|---:|
| 2×8K | 3696MiB | 3816MiB | +1304MiB |
| 2×32K | 4176MiB | 4296MiB | +824MiB |
| 2×92,160 | 5376MiB | 5496MiB | −376MiB |

最后一行 3×512+40×(51+24+24)=5496。尚未计入所有在途/池外峰值；现存 room() 必须检查运行中槽增长、独占/共享、firm 主会话和可回迁范围。前两档本就有余额，因此先排查实际驱逐原因，不能因为 Kaze 支持大 context 就认定需要 KV 重构。

[推断] 再加两个更能决定是否开发的场景。两个新提示都只有 8K，但旧位置均为 92,160 时，完整回迁仍要按 5,496 MiB 预算。若其中一槽有严格早于新提示末端的合法提示末检查点，且仅需映射到 8K 范围，另一槽仍按旧位置保留，稳态页账为 4,656 MiB。先核此切点是否真的存在和在途峰值。若两个请求都确实要保留长历史，再用 [LS02 页边界反例](LeanSonic-Qwen4-SM89-Exact-QSA-Exploration.md#ls02-pages) 测原精度映射。

- [ ] 与 KE02/05 合并，导出实际区域 geometry、active/reserved/reclaimable、checkpoint pool外、copy source/dest 在途峰值。覆盖4095/4096/4097、回迁失败、共享/分叉。预测与物理映射差一页都先解释。
- [ ] 先做同精度原方案：回收无效保留与迁移、相同精度按需映射索引、有真实整卡余量才增加512/768MiB。若不影响实际准入，到此停。
- [ ] 将低精 index 和 KV 独立列为有质量变化的假设，不能用作者的 FP8 index 宣称无损节省。原始 Top512名单、排序、F2/长文和下一步索引全部过门。保持用户现在 FP8 KV/FP32 index 为控制。

### 6.2 Kaze 的分层真实反例：必须以真实工作负载选择策略

作者同一 binary A/B：默认优先留活跃 KV，允许部分专家 UVA cold fetch；preserve-expert-cache=true 保留100%专家、提前把活跃尾部 KV 放 DRAM。

| 场景 | 默认 | 保专家 | 变化 |
|---|---:|---:|---|
| 1M synthetic spec step |9.72ms|7.36ms|−24.3%步时 |
| 1M synthetic guard |6.07ms|5.17ms|−14.8%步时 |
| 242,523 实际 prefill |7656 tok/s|4180 tok/s|−45.4% |
| 242,523 实际 decode |476.7 tok/s|379.3 tok/s|−20.4% |
| 544,345 实际 prefill |4551 tok/s|2372 tok/s|−47.9% |
| 544,345 实际 decode |408.3 tok/s|297.1 tok/s|−27.2% |
| peak host RSS |45.6 GiB|50.9 GiB|+5.3GiB |

[实际 A/B](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/docs/llm_serving_bench_comparison.md#L89-L100)。作者解释 QSA 对活跃 tail 的随机 PCIe 读高于连续专家加载的代价（后者可在2048 token prefill chunks摊销）。这是作者系统的真实负控，最有价值的不是推荐它的 flag，而是证明 synthetic 赢和实际流量反转可能同时成立。

本项目专家已全驻留。不为引入 ConcurrencyGate 而制造专家 cache miss。Kaze [scheduler](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-pool/src/scheduler.rs#L199-L286) 用经验先验、r≥0.95解锁并发；本项目直接用 KE03 实际每层 expert union、真实命中、H2D 和关键路径估值，未来测试超显存模型才有意义。单个 Kaze NVFP4 专家1,769,472B，连续传输下限在其25.3GB/s约0.070ms，本机8.1GB/s约0.218ms；10个完全不重叠冷专家仅传输约2.18ms，随机 UVA、NUMA、协议和调度未计。不能当真实延迟或与其他重叠时长直接相加。

分离三种问题：冷会话完整快照、active QSA KV、专家 cold fetch/CPU compute。C0维持现行同精度；C1 only cold session snapshot，先短分支精确恢复；C2 仅真有 active page 容量压力才原 selector 不变地预取、coalescing/double buffering；C3 未来超显存模型专项才在同一形状比较专家源位置与 CPU 算；C4 更低精度独立质量臂。本期不把 C1–C4 搭在一起，也不自动探索1M。

### 6.3 主机驻留、.kew、冷会话 SSD 研究

Kaze [mem manager](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-mem/src/manager.rs#L1720-L1800) 延迟 PinAfterFill 与 FileMmapReadOnly，[Linux mmap](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-mem/src/os/linux.rs#L446-L481) 页建议，[DMA coalescing](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-exec/src/dma_worker.rs#L695) 只合并真正相邻源/目标区。可借阅其对齐资产读取、避免双份全量中转的测量方法，不盲目转换容器；本地已 [row map/warm/host table](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L685-L743)。

[SpillCost](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-pool/src/lifecycle.rs#L117-L156) 依据 DRAM 压力和重算/写入读取成本选择落盘，默认速率不适用用户主机。Kaze 的 [snapshot format](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/crates/kaze-edge-runtime/src/snapshot_io.rs#L238-L323) 包含原始历史 token ID，不是匿名日志或加密服务。禁止默认对真实 Pi/Codex 会话写SSD，需要后续明确授权、权限、清理、生命周期审计。

- [ ] 先 CPU 合成 snapshot 16/64/256MiB；不相邻区、未对齐、短读、disk full、IO错误、错误 model/layout 代次、CRC/digest mismatch，拒绝恢复，保留合法源。
- [ ] 仅指定隔离目录中运行数据装载对比，分别记录 warm/cold、RSS、file-cache、锁页、major faults、swap-in/out、NVMe/PCIe bytes、P95。不修改原资产，不清全系统缓存，不读取/复制生产会话。
- [ ] 估算 p_reuse×重算代价 和 copy/write/read/queue/驱逐的实测余额；用原 state identity 完整重建，不为减少字节裁掉有效文本信息。
- [ ] 真实性能/容量测试用200K+2×8K/32K/92,160，并分别自然根到达/强制同时驻留。只有有证据增加实际准入的会话数、减少真实等待且质量/P95非劣，才继续。否则回到原 host parking 与 FP8路径、不关闭现有上下文。

## 7. KE08：底层 CUDA 专项（先测机会，只实现一个热点）

### KE08a — QSA 四路归并 + bitmask 共享读取（最具体的源码参考）

Kaze [qsa_sparse_gqa_prefill_mma_impl](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_qsa.cu#L5045-L5068)、[四路流式 merge](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_qsa.cu#L5418-L5519)、[公共块读取](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_qsa.cu#L5587-L5616) 用4 warp各读一行已排序 top512 group IDs，每次32项流式归并，为每个块附4位成员掩码，高4位 mask/低28位group；公共 KV 只读一次，各行保留自己的因果 mask/tail/softmax。无需全 context bitmap。

**重要限定：** [实际 model 分派](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/scripts/gen.py#L6030-L6074) 在1–4、5–8行仍走逐行 split-K，只有≥9行使用联合 prefill，且 [联合路径 slot](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_qsa.cu#L5153-L5177) 取 a.slot[0]。不支持将不同会话相同逻辑 block id 直接合并。本地 v524 11④ 已提出 read-union；本次补的是可参考的具体 merge 实现，而不是新主题，且需另验证小 verify 形状。

算法接口草案：给定 (state identity, physical range generation, original selected IDs, per-row causal mask)，仅在同一可证明合法的物理页上产生 union items [group_id, membermask]；按原每行 score/order/reduction 保留独立计算，先同槽，不跨槽，异常 fallback。保持本地 [FP32 attention reduce](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/attn.cuh#L158-L204)，不照抄作者 BF16 MMA 造成混淆。

四行完全重叠可少读逻辑3×512×4×1,040B×10=63,897,600B≈60.94MiB。对应本机945.9GB/s约0.0676ms纯读时间，作者905.88GB/s约0.0705ms。不是实测或严格墙时上限；L2可能已有同样重用，额外 merge 指令/寄存器可能抵消。真实收益必须由独占 span 和 DRAM/L2 可见性决定。

- [ ] CPU 先求每层 Σ|Sᵢ|−|∪Sᵢ|，同槽同代次/不同槽分开，真实 shape 与 route/hit 分布。合成0、部分、100% overlap 的输入，测试 groups 跨1024、tail、同 ID 异槽、same slot stale generation。
- [ ] 外部包 ≥9 行的联合路径只能作机制参考。本机 [attn_sparse8](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4.rs) 需按实际子批分层。≤8 行 lazy/行表、9–16 行普通分派、>16 行且头组和压缩因子等满足 MMA 条件分别统计。各自保持原舍入、ID 顺序、mask、FP8 scale、logits 和下一步状态。外部容差不能用作本机逐位通过。
- [ ] 选择真实命中的原 split-K或本地 attn.cuh 对照，不将 shape 变化和 reduction 精度变化并入；仅变共享数据加载。统计额外寄存器/SMEM/occupancy、graph节点、真实关键 span；不能只用逻辑读量宣布速度。
- [ ] 若加权端到端潜力不足3%或重大改动0.10ms/轮量级，或独立长 prefill 无足够收益，停止 CUDA 开发。若已被缓存吸收，停止。否则单核 switch 独立分支，严格过原正确性门。

### KE08b — QSA 短历史精确选块旁路

[Kaze graph guard](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/scripts/gen.py#L5804-L5832) max_ctx≤2048时不发 score/radix1/2；[attention 短窗读取](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_qsa.cu#L4296-L4317) 不消费旧 topk_counts。若 n 定义为本行含当前 token 的可见长度，四 token 一组 floor(n/4)≤512 的数学条件 n≤2051；先核实本地 tail/position 语义，不能照抄；保守桶≤2048。重点：**不省掉后续跨阈值必须使用的 index writer。** 只省打分和选块；同一批某个短 slot 不得使长 slot 走旁路。

[事实] 第三批已有默认关闭的 `ASTRAL_Q4_QSA_KEEP_ALL`。复用 [LS01 边界测试](LeanSonic-Qwen4-SM89-Exact-QSA-Exploration.md#ls01)，在设备侧按位置跳过冗余打分，保留原 topk 全选写出。零基 p=2,051 首次需要筛选。核调用数和实际做分数计算的行数分报。

- [ ] KE03 统计本机短历史调用的覆盖 f，作者−38.4µs/step仅为 f×38.4µs 的量级参考。
- [ ] 2047/2048/2049/2051/2052、verify跨阈、停放恢复、mixed slots、poison旧 kept/count、下一步 index；逐行ID/顺序、因果尾、logit 和 state bitwise。
- [ ] 如果现行已旁路或实际短窗暴露极小，立即停止。只有实际 latency 改善且跨阈正确才保留，不和 FP8 index 变化捆绑。

### KE08c — 独立 settle 的跨层状态提交

Kaze [dflash_commit_gdn_conv_all / dflash_commit_gdn_ssm_all](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_dflash2.cu#L2045-L2112) 同类型状态跨30层单一网格，[FP32 recurrence](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_dflash2.cu#L2163-L2221) 只迭代 accepted 前缀。用户 [lazy.rs settle_kernels](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/lazy.rs#L583-L605) 独立结算按 visit 发核，但正常同槽连续 verify 已将延迟更新重叠到下轮。不能把独立 settle 最多58 nodes差（历史0.83–0.92µs/graph节点，约48–53µs/次纯节点量级）当每 token 收益，也不是解决328ms停顿的方案。

- [ ] 记录每千轮独立 settle 真实频率、causes（park/取消/退出）、实际 p50/p95 独占、copy 等待及模型时间。低频即停止。
- [ ] 若够加权门才按类型批处理 Qwen4固定独立 state_slot 与地址表，保持 FP32递推顺序、accepted_count、每槽有效行、generation/mask；不能应用于跨 pass aliased state。
- [ ] 0接受、尾部取消、立即park、回迁、不同请求切换、相同物理层权重但不同 pass 的 state 负控、下一轮对拍。回到原 settle 路径无需转换状态格式。

### KE08d — MoE/GDN/HC、草稿头和数据加载取舍

| Kaze 技术 | 本地既有能力 | 处理 |
|---|---|---|
| [128CTA router+top8+驻留](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/kernels/cuda/qwen4_moe.cu#L2836-L2936) | [launch.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L413-L473) v425 ≤8行 router/TopK/input quant fusion、shared overlap、grouped/sorted路径已存在 | 借实际 union/shape 的测量；不将作者 −89µs 算新增 |
| fused GDN norm/HC/Q8 | 本地已多轮优化，L3 persistent NO_GO | KE03 证实新的真热点才试；不叠加作者−62µs等 |
| NVFP4 W4A16 软件展开→BF16 MMA | 当前混合IQ3_S量化与Q6 dense，不同编码；SM89无原生FP4 Tensor Core | 先保留IQ；若 v524 09/10 质量试验失败、真实F2目标需要更高精度，单独同权重/同shape比 NVFP4 参考；不是直接移植 |
| 98,304连续BPE+32特殊ID复用 Q8 head | [Kaze mapping](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/scripts/gen.py#L2184-L2202)；本地 [draft.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/draft.rs#L803-L835) 实际非连续ID并重编码Q6，v524 12已说明同格式Q8 alias上限136MiB | 只借显式列ID和alias correctness测试；别名需要目标同 Q8，不保证现有Q6分布不变，仍需重新校准。不称“零额外草稿显存” |
| coalesced load/PLE | [prepare](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/qwen4/session/launch.rs#L743-L787) 已有 mmap、预热、预取结果复用和异步上传 | 另测同轮 `(part, row)` 重复与相邻比例、未遮住的上传开销。只有实际暴露足够才按原顺序散布，先不建常驻表 |

不要使用未经核实的本地或外部算子百分比；实际报告的 −89/−62/−38.4µs 等不能相加。实验须保当前实际 IQ 类型、Swift 与草稿，不用换掉专家后声称 kernel 提升。若考虑 Qwen4 NVFP4 质量，v518 的 [F2归因](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_qattr_20261225/README.md) 只换专家178/192→164/192 (p=.0047)，这是近名告警，不是通用推理分差。开思考183/192 vs186/192未证非劣。优先 v524 09/10 的同字节尺度修复，OctaQuanta QEP/FITQ2 另作独立假设，不与 Kaze 热核一起更换。

### KE08e — 原生循环 Inkling 独立边界

Inkling R3 是24物理层、core12遍历3次、48次访问；C32减少为R2/36次访问仍须完整生成验证。Kaze Qwen4 的状态结构仅可借为独立类型契约，不证明 Inkling 共享权重意味着共享 KV、可跨 pass 恢复或低精量化无损。

先按现有 v524 13 测 R3 精确续接，再按14比较已有 C32 的独立自身历史；15只在14过质量门后与最强 R3 草稿比；16 Thinkingless 保独立、17再查 writer/reader/quant。KE01/02/03 的 model/pass/visit/slot证据格式可复用；模型和内核保持专有实现。新的 Inkling worker 还 reset-on-request，不能引用Kaze 通用snapshot 来宣称这个缺口已解决。未有新证据不重开循环路径验证或训练窗口。

## 8. 执行排期、试验矩阵与共同验收

| 工作包 | 并入 v524 | 最小交付 | 建议投入* | GPU 触发 |
|---|---|---|---|---|
| KE00 | 01 | 资产/基线/完整集合验证器 | 半天–1日 | 无 |
| KE01 | 02/05 | 两模型身份/一个真实核span合同 | 1–3日 | CPU负控通过才做代表性对拍 |
| KE02 | 03/04/07 | 有限状态 oracle、恢复几何/ownership | 1–3日 | 模拟器 invariants全对 |
| KE03 | 05 | 统一 trace与回放、实际shape成本 | 1–2日 | 必要时短时间线窗口 |
| KE04 | 06 | 复验既有D；仅必要时自适应桶 | 1–2日 | 确认停顿来源 |
| KE05 | 07 | 影子恢复成本、checkpoint-only | 2–4日 | 理想收益过门 |
| KE06 | 08/11 | 当前8行因果分配 | 2–4日 | 离线oracle≥5% |
| KE07 | 12/18 | 页数诊断/冷I/O/驻留成本 | 2–5日 | 真容量压力且原精度方案仍不够 |
| KE08 | 11/13/17 | 选一个现热点/跨模型合同 | 2–5日/热点 | 加权收益/明确研究问题够大 |

*只是范围量级，不是实际工期或全部实施承诺。CPU准备可并行，单卡每次一个候选。应先查现有 v524 合格回执，尤其本地D调度和ABBA候选；已有等效证据不重跑。继承 v524 的完整固定回放约1.6GPU小时、55题真实任务每遍约1.3小时；两臂各4遍约10.4小时另计重启/处理。先用小样本和离线上界淘汰候选，降低GPU机会成本。

### 8.1 最低对照矩阵

| 类型 | 固定输入/对照 | 必须采集 |
|---|---|---|
| 运行身份 | 同源码同资产、错误SM/dtype/tap/loop/旧图 | 实际symbol、覆盖率、状态布局、确实拒绝不相容组合 |
| 普通 | 8192/32768/131072/204800，固定512输出，B1/2/4按实际支持 | TTFT、ms/token、合计和每路吞吐、GPU与主机工作区 |
| DFlash2 | 同Q6 T3、同目标、同温度/filter、宽1/2/4/6/8 | 提议、接受、消费、可见输出、分布、图路径、RNG、回迁下一步 |
| 多会话 | 200K主+2×8K/32K/92,160；自然/同到达；长短prefill、shared prefix、取消 | goodput、每角色P95、最长静默、后台进展、容量拒绝、驱逐/回迁、任务成功 |
| 主机/IO | 同位元 PLE/状态，冷/热，真实压力/合成负控 | file cache/RSS/mlock/peak/major fault/swap、H2D/SSD、失败恢复 |
| 质量 | 公开与授权本机私有55题，high和xhigh分轨，独立F2 near-name paired worlds，结构化/tool/长文 | 逐题paired成败、KL/NLL诊断、修复/新增错误、思考长度、成功任务秒数 |
| Inkling | 固定R3原生历史与断点恢复；后续独立R2/C32 | state访问映射、首/后续token和完整任务、成功率、每解成本 |
| 错误/中断 | EOS首中尾、max_tokens、取消、copy未完成、slot重用、隔离回滚 | no stale visibility、无状态污染、资源守恒、确切终止 |

1M不属于目前生产cap206848，单列新容量研究；不能代替200K真实验证。外部 Kaze 对照若模型、量化、draft/PLE、采样和输入不相同，只能表述产品整体差异，不做单kernel因果归因。

### 8.2 逐项共同验收与回滚

- [ ] **比较有效性。** 完整请求集合、profile/asset/题集版本、A/B有效标记、实际候选kernel；未知/未覆盖、drop count、混入旧工作树、基线错配均 INCONCLUSIVE；先修回执，不能填0或删失败。
- [ ] **正确性。** 逐位等价路径同 token/结束、selected IDs、被拒绝状态、下一步复位恢复。不同浮点算法仅在预先允许时使用 tolerance，超过门需阻断；新增行为必须 real3。跨盐复用、请求串账、写错循环状态、回迁交叉污染、丢请求或工具误操作是硬失败。
- [ ] **固定工作量 ABBA。** A/A、B/B ratio 0.99–1.01。可宣称加速要求点估B/A≤0.99且95%CI上界<1；纯架构重构 v524建议95%上界≤1.005。带诊断和不带诊断分别运行；任何差异不得把 GPU profiler overhead 当收益。
- [ ] **质量。** 原有 AGENTS.md：bitwise fixed replay ABBA；small numeric add real2；behavior add real3（真实55题每臂≥3遍）。同条件当窗强对照；总体成功率差95%下界≥−3pp为建议门，F2专项同字节修复独立世界原表+近名对换均正确的比例至少+5pp、配对区间下界>0；没有显著差异不等于非劣。high/xhigh分开； v524 参考判题修订后版本留出。
- [ ] **统计。** 以独立题/世界为重采样单元，保留每题所有重复和反事实，10,000次配对 bootstrap报告95%CI和pair修复/新增失败；55题×多轮不是数百独立试验。v523的157→147/165尚需同窗稳健复核。
- [ ] **真实任务成本。** 所有尝试的wall/model/tool/queue/重试成本除以成功数，零成功为无穷；并发按相同到达流耗时/成功数、goodput、每角色P95和最长静默。v524 v1模型成本28.714/86.663≈33.1%、v523候选29.753/79.977≈37.2%，模型省10%条件下总wall仅省约3.3–3.7%，工具和其余量守恒的估算。不能把模型tok/s当真实任务提升。v523一项工具延迟对墙钟变化贡献显著，另做敏感性但保留所有样本。
- [ ] **容量/交互。** 原206848 cap、草稿、默认xhigh、实际活动会话保持；候选必须通过物理峰值、P95、后台进展。不得降质、减少输出、丢请求或削上下文来提高分数。
- [ ] **回滚。** 默认关闭实验开关；候选在独立工作树和二进制。异常 fail closed，隔离/排空候选并按既有运维合同恢复原身份与配置，丢弃不兼容快照，验证最小推理和下一步状态。未经用户授权不启动/停止生产、不改驱动/系统d、权重和存档，不直接上线。

### 8.3 可填写的单实验回执

~~~yaml
experiment_id: KE-xx
roadmap_ref: v524/step
git_sha: actual
base_sha: actual
asset_id: actual
preset: effective-settings
fixture_hash: actual
candidate_flag: opt-in
workload: pre_registered
execution_evidence:
  expected_kernel: actual
  observed_kernel: actual
  unsupported_shapes: actual
  dropped_trace: actual
results:
  correctness: PASS | FAIL | INCONCLUSIVE
  quality: PASS | FAIL | INCONCLUSIVE
  throughput: measured
  p95_latency: measured
  active_peak_memory: measured
  seconds_per_success: measured
decision: GO | NO_GO | DEFERRED
rollback: original-build-config-asset
~~~

字段为建议而非既有 schema，正式编号和文件路径由当前台账分配，未测结果填未测。保留实际证据与原实验回执链接，不修改旧实验记录。

## 9. 首要决策与交付说明

第一批锁定新 main/原实际生产身份，复用或补现有 v524 01–05，先得一份能重放、能推翻的实验/状态/时间线合同。现有 D 调度候选先验证；若328ms来源明确且D未过门，才做反馈式 chunk。短分支恢复和八行投机按实际机会和 v524 顺序选。QSA四路流式归并有具体 CUDA 参考，先用实际形状的 overlap 和关键路径判其收益，不直接改整套attention。一项改造成功且对照闭合后再开下一项。

保留 Kaze 的可验证合同、短恢复几何、因果投机和局部算法实现片段；不引入它的整套通用 runtime，不将模型换成 NVFP4，不主动下放专家，不重启持久 megakernel，不抢 Inkling C32 原生 R3 基线顺序。新代码纳入 v524 原路线，**没有必要新建一份并行的大重构路线。** 后续如果真正出现容量墙，再以真实流量负控研究分层；如果相同精度热点已没有实质收益，以每解耗时与质量作为优先目标。

## 10. 附录：固定证据与复算入口

- [Kaze core](https://github.com/kaze-project/kaze-edge/tree/8f11b440e98597d4448649d4e67daa9bf97dcdef) · [模型包](https://github.com/kaze-project/kaze-edge-qwen4-35b/tree/d02c348c2b9af78bae7671443cb927841d221e38) · [model.toml](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/model.toml)。
- [bench-optimized.json](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/results/bench-optimized.json) · [eval-optimized.json](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/results/eval-optimized.json) · [serve.toml](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/workloads/serve.toml) · [guard.toml](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/workloads/guard.toml)。
- [manifest schema](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/schema/manifest-edge-v1.schema.json) · [CPU ABI](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/include/kaze_edge_cpu_abi.h) · [Kaze Core Apache-2.0](https://github.com/kaze-project/kaze-edge/blob/8f11b440e98597d4448649d4e67daa9bf97dcdef/LICENSE) · [Model Apache-2.0](https://github.com/kaze-project/kaze-edge-qwen4-35b/blob/d02c348c2b9af78bae7671443cb927841d221e38/LICENSE)。
- [用户 v524 roadmap](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md) · [07_tasks](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/07_tasks.md) · [v523 task-comparison](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_p23_20261226/task-comparison.txt) · [v524 reference correction](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_taskbench_extreview_20261227/README.md)。
- [KV3 concurrency](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_kv3_20261222/README.md) · [T3 final replay](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_next24_20261224/README.md) · [F2 v518](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_qattr_20261225/README.md) · [Taskbench v1](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/tools/q4/results/q4_taskbench_20261225/README.md)。

本报告全部外部数字为作者公布结果或原始回执复算，本地数字为固定版本历史回执；没有声称新GPU实测或改造上线。所有阈值、步骤、运行身份结构为研究计划。在后续执行前更新实际HEAD与生产身份、核对现有实验进展，优先复用已达标的结果。
