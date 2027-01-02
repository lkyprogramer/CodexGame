# CUDA 执行链路与真实性能瓶颈归因：SM89 Qwen4 / NemoChonk 独立后续探索方案

> 版本 v1.0 · 2027-01-02（北京时间）  
> 依据：Fergus Finn《What happens when you run a CUDA kernel》及 Astra 6.2 Max 独立审计；结合最新固定源码和台账、前份 SASS 与异构方案。  
> 用户硬件：RTX 4090 24 GiB（SM89）、Xeon Silver 4216 16C/32T、62.46 GiB 可用 RAM、PCIe Gen3×16（历史 pinned H2D 约8.1 GB/s）。  
> 状态：研究及后续计划；**所有新 GPU/模型实验 NOT_RUN**。仅提供零GPU诊断方法、最小实验、质量验收和退出条件；不改生产代码、模型、驱动、配置或既有台账。  

## 1. 决策摘要：把“GPU 忙碌”变成“真正影响用户时间”

这篇文章不提出新的推理 kernel，没有证明直接使用 QMD 或手写 SASS 可以让当前 Qwen4 加速。它提供的是一个非常有用的底层因果模型：GPU 执行不是单纯算术，还有主机提交、设备指令依赖、cache 和 DMA、资源驻留、跨流事件与返回路径。性能高低应在实际工作量和依赖下判断，而不是只看 GPU utilization、带宽数字或 kernel 数。

**只保留三个增量工作方向：**

| 工作方向 | 所属工作包 | 对当前项目的价值 | 优先级 |
|---|---|---|---|
| 同一轮「无探针墙钟 + GPU 并发时间线 + 静态指令依赖 + 真实搬运」四账对齐 | CP-00/01/02 | 防止 ncu 串行重放和逻辑字节误导后续内核选择，低成本复用历史原始回执 | P0，先 CPU 离线 |
| SASS scoreboard/eligible warp 与局部 A/B 因果验证 | CP-03/04 | 给此前 SM89 SASS 与直接寄存器 MMA 候选补一套证伪纪律，不重新启动已失败的 Q6 或全模型重写 | P1，真实热点触发 |
| 面向 NemoChonk 的未遮蔽 DMA 与专家任务关键路径 | CP-05/06 | 单会话130K–200K异构模型，实际 PCIe 等待可能成为主瓶颈；提前写入 NC-03、NC-05、HA 诊断输出合同 | P0，随接入原型推进 |

**不把本文变成新增 GPU 排队项目。** 现有 `SM89-SASS-PTX-Qwen4-Inkling-Quality-First-Optimization-Exploration.md` 负责候选算术/机器码优化；`SM89-Register-MMA-NemoChonk-Heterogeneous-Affinity-Exploration.md` 负责 RA/HA 条件实验；`NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md` 定义新模型 NC-00~08。本文只补强「测量、归因和因果验证」，不重写三份文件，也不改变当前 Qwen4 与 NemoChonk 的优先级。

### 1.1 最重要的历史数字校正

早先“约994个 kernel/step、5.0 ms/step，约0.7 ms 空隙（14%）”只是尚未扣除测试工具和跨流重叠时的粗略上界。已经有 v452/v453 精确复核：

- graph 内计算/预读忙碌并集以外的**短空隙约72–76 µs/步，约1.5%**。
- plain CLI 另有约0.64 ms/步图外成本，主要是 qwen4-prof 每 token 读回完整 logits 后 CPU argmax，**不能当生产 GPU argmax 的可优化时间**。
- 以约700个全局依赖边界、grid.sync 与 graph 差0.15µs 推算，跨层 persistent kernel 去同步上界约0.18ms（3.5%）；即使不现实地全部替成 point-to-point flag，极端约8%，仍低于 L3 10% 门。

因此之前的 SASS 方案如果引用了14%，本文件明确其是早期粗估，不能当最终结论。详见 [W62](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_l1_20261213/w62/README.md) 和 [W63 v453修正](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_l1_20261213/w63/README.md)。不重复 L3 去同步实验；跨算子新预读是另一个未证明问题，不借此重开整个 megakernel。

## 2. 证据边界与固定版本

| 证据 | 版本 / 链接 | 使用方式 |
|---|---|---|
| Fergus Finn 原文 | [博客全文](https://fergusfinn.com/blog/what-happens-when-you-run-a-gpu-kernel/)，2026-06-29发布、2026-11-17修订 | 作者在 RTX4090 + 驱动590.48.01 的单向量加法演示 |
| SM89 硬件、资源约束 | [NVIDIA Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/)，[Ada架构白皮书](https://images.nvidia.com/aem-dam/Solutions/geforce/ada/nvidia-ada-gpu-architecture.pdf) | 资源容量以设备查询为准；不要把整颗 AD102 最大L2当4090 SKU |
| CUDA 模块加载 | [Lazy Loading](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/lazy-loading.html) | module/function 装载、warmup、首次调用可能同步、实测须拆分 |
| Nsight Compute | [Profiling Guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html)、[Compute Triage](https://docs.nvidia.com/nsight-compute/ComputeTriage/) | 正式指标、性能 counter 限制及重放效应 |
| Nsight Systems / CUPTI | [Nsight Systems User Guide](https://docs.nvidia.com/nsight-systems/UserGuide/)、[CUPTI Activity API](https://docs.nvidia.com/cupti/api/group__CUPTI__ACTIVITY__API.html) | 真实并发 kernel/copy trace 优先；node trace 另做扰动校准 |
| Astral | [7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/commit/7e6a0ecfd467047bee36a5e39761ad42e181a201) | 源码快照，不等同正在部署 |
| CodexGame | [f8c5f3479e96fdee00cf5af91e028970e8213f35](https://github.com/lkyprogramer/CodexGame/commit/f8c5f3479e96fdee00cf5af91e028970e8213f35)，v3.0.563 | 既有测量合同和原始回执；历史结果不得当本轮新实测 |
| NemoChonk GSQ-RCO | [ISTA e914438](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137) | 3 BPW IQ3_XXS 主选，异构部署方案已核 header |
| 前份 RA/HA | llama.cpp [#36297 / afa3a90](https://github.com/ggml-org/llama.cpp/pull/36297)、[#36505 / 94f47ac](https://github.com/ggml-org/llama.cpp/pull/36505) | 仅诊断支持，不重复候选实现 |

所有后续执行以实际 binary SHA、工具链版本、CUDA device、模型与配置 hash 为准；新发现上游版本变化不自动切换；记录版本漂移。

## 3. 从 CUDA 调用到底层执行：可迁移的因果链

### 3.1 七段执行关系

```text
CUDA 源码 / PTX / staged fatbin
          |
          v
Module 装载 + Function handle（首次 / 冷启动）
          |
          v
CPU 组织参数 / cuLaunchKernel / GraphExec
          |
          v
驱动工作队列 / GPFIFO / QMD / doorbell
          |
          v
GPU front end - CTA 分发 - SM 资源分配
          |
          v
warp issue - scoreboard & stalls - L1/L2/DRAM - TensorCore
          |
          v
stream event / semaphore - 下一消费者或 PCIe D2H / CPU
```

作者沿真实向量加法追踪该链。PTX 是虚拟 ISA，最终 GPU 执行 SASS；CUDA 参数经驱动填入设备常量区。设备提交可能涉及 user-mode pushbuffer、ring entry、QMD（描述网格、block、entry、资源和 completion），最后通过 MMIO 告知 GPU。GPU 再按 SM/CTA 资源约束分发任务。**这不是 GPU 每个 warp 各发一次系统调用；graph 内节点不是每个都从 CPU 重新调用 cuLaunchKernel。**

证据分层：
- [编译与机器码](https://fergusfinn.com/blog/what-happens-when-you-run-a-gpu-kernel/#compiling-our-program-with-nvcc)：作者实际输出 nvcc、PTX、cubin、SASS。
- [提交与队列](https://fergusfinn.com/blog/what-happens-when-you-run-a-gpu-kernel/#getting-it-onto-the-gpu)：基于 open kernel headers 和作者特定驱动内的逆向观察。256B inline QMD、grid4096、block256 是该演示所见；不能承诺未来驱动固定 ABI。
- [附录](https://fergusfinn.com/blog/what-happens-when-you-run-a-gpu-kernel/#appendix-how-to-look-inside-the-launch)：948次 ioctl 是冷启动程序全部请求，绝大部分一次性。QMD word48 指向 SASS 的现象属于观察，scheduler 如何重定位及 SASS control code 字段是逆向解释，不是稳定公开 API。
- [正式 CUDA 指南](https://docs.nvidia.com/cuda/cuda-programming-guide/) 才是对编程模型、stream、event、memory order 和合法 synchronization 的合同。

本引擎不需要绕过 libcuda、手工写 driver command/doorbell 或扫描私有设备内存。不要用文章的 LD_PRELOAD driver map dump 监控生产，也不 patch SASS control bits。使用标准 CUDA Driver API、cuobjdump/nvdisasm、CUPTI/Nsight 的公开工具即可完成本目标。逆向部分作为教学背景，不进入可靠性或合规边界复杂的关键生产路径。

### 3.2 4090 资源限制与可以解释的瓶颈

RTX4090 128个 SM、每 SM 最多1536 threads/48 warps、65536个32位寄存器，shared memory 可分配上限100 KiB/SM（实际 carveout、分配粒度、单 block 上限等以设备/kernel 属性和官方 occupancy 计算为准），L2 72 MiB（4090 SKU，不是 AD102 full-die 最大）。一块256线程 CTA在**16 register/thread**时只需4096 registers，理想最多由线程数限制6 blocks/48 warps，而不是16 blocks。66 registers/thread 的 CTA 理想 register bound 3 blocks/24 warps（实际分配粒度和分区可能更紧）。理论 occupancy 与实际 active warps、可发射 warps、issue-active 是不同概念。

- 活跃 warp：驻留、尚未结束，可以正在等待。
- Eligible warp：当前具备执行下一条指令的条件。
- Issued/issue-active：调度器实际成功发射；指令类型、依赖、发射管线、内存决定比例。
- Scoreboard 依赖：对不同延迟的 load / arithmetic / shared 等等待区分。不能由一个数就推出一定要增加 occupancy。
- coalescing：同 warp 顺序访问有利于合并 32B sectors；但对 IQ3 格式 bitpack 的访问需要真实对齐/行布局验证，不是越宽越好。

### 3.3 原文实测反例

作者 1,048,576 个 FP32 元素，256 threads/block，4096 blocks。以下均来自 [Loading the data](https://fergusfinn.com/blog/what-happens-when-you-run-a-gpu-kernel/#loading-the-data)，不是本引擎 benchmark：

| 指标 | 作者结果 |
|---|---:|
| GPU kernel duration | 10.78 µs |
| registers/thread | 16 |
| waves/SM | 5.33 |
| active warps 平均 | 82.77% |
| issue-active | 5.17% |
| DRAM throughput %peak | 79.65% |
| 逻辑输入/输出总字节 | 12 MiB |
| 实际 DRAM 读/写观察 | 约8.4MB读、几乎0写 |

两块输入各4 MiB、输出4 MiB，大量输出暂留 L2，后续 D2H 不必假定先写回 DRAM 再读。作者基于计数观察，推断 copy 从 L2 提取；具体 cache flush 行为需单独验证。8,388,608 B / 10.78 µs ≈778 GB/s，逻辑12 MiB除以时间会得到约1,167 GB/s，若误称物理 DRAM 带宽就会超出4090规格而自相矛盾。

**推论：** active warps82.77%、issue-active5.17% 与 DRAM79.65% 可同时成立；并不意味着可回收94.83%时间，更不意味着 Tensor Core 只用5%。这与本地 Q6、L2 read-ahead 的反例吻合。性能优化需要明确目标：bandwidth、latency hiding、instruction issue、资源容量，或真正处于关键路径的同步/传输。

## 4. 当前引擎已有哪些底层机制，为什么不重造

### 4.1 真实源码路径

| 功能 | Astral 固定源码 | 处理 |
|---|---|---|
| GPU kernel 编译与嵌入 fatbin | [kernels-src/build.rs L46–96](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/build.rs#L46-L96)，[kernels/src/lib.rs L41–54](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/lib.rs#L41-L54) | 核对实际装载 sm89 产物与 build manifest，不从默认编译值推定误编 |
| 模块和 function | [gpu/src/lib.rs L1115–1151](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1115-L1151) | 已有 cuModuleLoadData、cuModuleGetFunction；Function 持有 Arc 保证 module 生命周期 |
| driver launch / shared carveout | [L1174–1228](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1174-L1228) | 已有属性、geometry、共享/寄存器相关 hint、Driver API；不改低层 ABI |
| CUDA graph | [gpu/src/graph.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/graph.rs) | 已有 capture、instantiate、launch、错误回收；按实际 graph key 验证 |
| H2D async / pinned | [lib.rs L632–647](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L632-L647)、[L844–860](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L844-L860) | 复用 transfer 范围与 bounded pinned staging |
| Stream / event | [L1003–1009](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1003-L1009) | 在必须等待处建真实 dependency edge，不加入全局同步 |
| GPU owner | [api/src/engine.rs L616–650](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/engine.rs#L616-L650) | 保留原 owner，避免诊断工具重构调度 |

实际 fatbin 资源、函数属性、graph warmed shapes、核的调用频率需要回执，不把源里出现代码等同运行。NVIDIA 模块 lazy loading 的行为本身依赖驱动和 module/function 获取方式。当前运行时主动取函数句柄，不能假设首次调用必然有明显模块加载成本。

### 4.2 已有 Graph 与首次启动门

| 既有实验 | 实测 / 判定 | 本轮怎么用 |
|---|---|---|
| Q4-20 v274 | 1074依赖小核 eager 2.04µs/boundary，graph 0.83–0.92µs；grid4 2.45→1.73µs | GPU graph 已有收益，不重写 driver |
| v275/276 | graph2 覆盖 decode/verify/draft，cold 首次捕获另有成本；关闭 read-ahead 慢5–10% | 侧流重叠必须保留，不做假想的串行优化 |
| H7 v277 | 首次特定形状 capture约3.5ms；稳态快4.8–5.9%，短任务仍FAIL；评分 graph 滥用额外峰值VRAM约2.52GB | 预填长评分形状无界 capture 已知有害 |
| H7b v278 | 预先 capture 9个graph约34ms，计时外；投机下降4.0–6.6%，204800下降5.5%，G7逐位、正式门PASS | 已经有 warm_graphs；仅补新模型或新增 shape 冷/暖归因，不另造预热 |
| L3 v452/453 | graph内短空隙约75µs，跨层去同步理论3.5%/<8%，NO_GO | 不重复 |

链接：[Q4-20 v274–v277](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L1882-L1890)，[H7b v278](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L1891-L1900)。早期 warm graph capture 本身不执行 kernel；不能把 capture 完成等同第一次真实 replay / cache warming 已经完成。

### 4.3 W62/W63 精确重放依赖成本

| W62（grid） | Graph µs/boundary | 原子 barrier | grid.sync | flag交接 |
|---|---:|---:|---:|---:|
|33/64/128|0.78|0.94|0.63–0.64|0.31|
|256|0.89|1.05|0.73|0.31|

W63（61步平均，历史生产配置4fdf4bf，不是最新 v563 binary）：

| 指标 |8K|200K|
|---|---:|---:|
| node trace span | 6201µs | 6535µs |
| 全部 kernel interval union |4302µs|4788µs|
| 计算核 union（排 read-ahead） |4265µs|4752µs|
| 最大图外空闲 |1860µs|1712µs|
| 其余742段空隙合计 |76µs|72µs|
| 无 nsys，qwen4-prof 墙钟（中间值） |4.949ms|5.422ms|
| 服务路径 GPU argmax（w59） |约4.38ms|4.85ms|

在真实服务plain，旧 qwen4-prof 图外约0.64ms被证实是全 logits D2H/CPU argmax；不要 subtract 两种独立 trace 得出的残差就断言某个事件加速。node tracing也会增大空隙，真实 launch/timing 需要 wall A/B。W63 原始回执含明确 v453 更正。另窄 verify 的 busy union 与各 stream 累计时间不同，side read-ahead 有实测重叠证据，[W61](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_l1_20261213/w61/README.md)。

## 5. 既有台账反例：下一次必须避免的错误归因

| 事件 | 证据 | 对后续诊断的要求 |
|---|---|---|
| Q6 MMA 增加 occupancy | [v447 ncu12/W58](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L3338-L3341) L2-hot 12288行：q6_mma20.6µs、66 register、occupancy49%、eligible0.61；one-token q6 10.1µs、40 register、80%、2.94；人为 launch_bounds 4/5 导致200K w8 9.80→10.03/11.33ms，NO_GO | 不因 occupancy 低就 clamp regs；将 stall定位到源指令和具体资源 |
| ncu 串行 replay | [v472诊断](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_diag_20261218/README.md) ncu隔离合计8.96ms、4.41GB；真实约4.29ms、逻辑权重2.67GB，read_ahead 1.91GB/3.58ms在串行重放中不再重叠 | 分别保存 logical bytes、physical counters 和并发关键路径；绝不将隔离总时间作为用户墙钟 |
| 前期 L2 read-ahead | v275 graph中关闭慢5–10%；[v470 字节账](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_limit_gap_20261218/README.md) 明确已经有 AHEAD | 不是新功能，只有不同新模型/新调度验证才加入 |
| 同卡 NInfer 差距 | [v475](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_dig475_20261218/README.md) CUPTI图内 +359µs，HC197.5µs、dense/shared144.5µs、GDN100.6µs等；主机往返另约100µs。权重差实际2.340 vs2.666GB，HC差0.320GB。 | 出现新候选须冻结量化和实际字节差，旧“相同字节”的解释不能沿用 |
| 低带宽核 471次 | v472 单核计时共1.267ms、65.7MB，前三 router_fused/hc_inject_rms/attn_sparse8 共约0.55ms；v474后修正真实时间线 | 只能用作热点线索，非当前v563实时可追回量；有真实 trace 后才做候选 |
| verify 宽度/专家 union | [v477](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_verify477_20261218/README.md) w1/2/4/8 图内 busy4.27/5.24/6.67/8.12ms，专家 union w8每层36.9、1.89GB | 同时报告实际 verified rows、committed tokens，拒绝样本的工作也计入 |
| V1 多段预读 | [v478](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_v1_20261218/README.md) 仅形状适用，新原型核合计省448µs，真正 span 省256µs；549请求同输出，ms/轮−2.6%，冷prefill略慢，GO未部署时 | 毛收益与净收益分开；后继是否部署查具体 ledger，本文不把历史改造当新计划 |

**既有 v563 18个 PR 的最新结论也不改变：** 现用 @3 无 Q4_K candidate，Z10仅14个 down 用Q4_K；#100、#108未达标，合入不改机器码且无新速度增益。[回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md)。本轮不会重新打开这些失败项。新指令级研究必须有新的明确依赖成因与 shape，优先服务 RA-01 或前份 S89-A–E 中条件满足的候选。

## 6. 方案核心：四本账、一个因果图

### 6.1 相同工作负载中的四类测量

| 账本 | 最小单位 | 内容 | 可以推导 | 不能直接推导 |
|---|---|---|---|---|
| WALL | 一次请求/一次真实 round/一次任务 | monotonic wall、TTFT、TPOT、P95、成功任务耗时、accepted tokens、完成状态 | 最终用户体验 | 其中任一 kernel 的贡献 |
| TRACE | 同轮 stream interval / event / causal edge | CUDA activity、graph replay、events、H2D/D2H、CPU/Pi tool wait、queue wait、prefill/verify分类 | 哪些相位重叠、哪个消费者必须等哪项 | ncu counter 在并发条件下的实际值 |
| COUNTER | 指定 kernel/shape/dispatch snapshot | ncu eligible / issue / stall / DRAM/L2 sectors / resource | 依赖、显存流量、spill 的证据 | 真实整轮时间（replay可能串行） |
| STATIC / BYTES | 实际 loaded cubin、模型 tensor/header、路由 union | SASS、regs/shared、类型尺寸、逻辑 weight bytes、copy request/complete | 资源/路径约束、逻辑容量/下界 | 真实物理 DRAM流量或 PCIe占用 |

各账本**同一 workload identity**（binary/config/weights/context/phase/seed/actual committed result），trace 和 counters 不必同一次运行；明确 `NO_PROFILE`、`ACTIVITY`、`COUNTER_ISOLATED`、`STATIC`。只在观测对象和口径匹配时联合分析。该方法与历史 NISA SASS Census 共用一套 loader/fixture/机器码原始产物，不新建类似功能的第二套工具。

### 6.2 时间账口径

轮的开始/结束采用真实请求/内部 round 明确边界。不得把整个前缀冷启动、模型加载、服务排队或 tool 等待混入真实 decode round。四个主要可计算量：

- `compute_union`：GPU compute intervals 的并集长度。
- `copy_union`：GPU copy intervals 的并集长度。
- `overlap`：两类区间交集的时间；注意不是所有 overlap 都能隐藏某个消费者等待。
- `device_busy_union = |compute ∪ copy|`，`device_idle_in_span = span − device_busy_union`。span定义是被观测同一时钟的 round 范围，不能拿独立运行的 wall减 trace sum。

多个 stream kernel 同时运行时，不能对 duration 逐个求和作为 wall。多个并发 session 的 overlap 应按 session/round/transaction 标识分别汇报；总体 busy union 是设备视角，不要直接归因到某一个用户。“无 activity”也不自动等于可消除空闲：可能有 CPU 依赖、等待 host 缓冲、必要事件、安全同步、未采集活动、工具自身开销等。

例如：

```text
device timeline（µs）   0       100          200     280   320
compute main           [==============170][        ][========]
compute auxiliary              [====120]
H2D stream                      [=====================280]
consumer needed                     170 -------------> 280

H2D 与 compute 重叠较多，但有些关键数据在170µs已需消费，
仍然要等待至280µs。copy整体历时180µs，不是180µs都能优化；
110µs是按其它前置依赖齐备时刻估算的候选暴露等待，
还须排除可变调度或资源争用并做反事实A/B。
```

### 6.3 建立因果图而非随意标 timeout

对每个 consumer 标记：
`ready_other_ns` = 除所研究 event 外所有已知前置（上游 kernel、数据、scheduler admission 等）达到 ready 的最晚时刻；
`event_done_ns` = 被分析 copy/CPU task 对 consumer 可见的完成时刻；
`consumer_start_ns` = 实际开始执行时刻。

对独立 event：

```text
candidate_exposed_wait = max(0, event_done_ns - ready_other_ns)
dispatch_tail          = consumer_start_ns - max(ready_other_ns, event_done_ns)
```

约束：所有 timestamp 同一时钟/同 epoch，ready 与 done 均在 consumer_start 之前。缺失任何前置或时钟无法对齐时标 UNKNOWN；负 tail 是 trace 错误或边遗漏。event group 的多个 copy 用联合 readiness（max），不要将所有 copy delay 简单相加。并发消费/分支/hot cache 有重复等待时，按区间并集和真实 dependency DAG 合成。DAG 以 stream顺序、events、producer/consumer data dependency、host enqueue、epoch/transaction 和实际可用资源约束为边；固定 trace 的 critical path 仅给上界和候选归因，改变策略会改变并行/资源竞争，不能当反事实精确预测。

`dispatch_tail` 只是所有已知前置完成后到 consumer start 的延时，不能未经证据就说是 GPU doorbell、CPU调度、cache miss 或 front-end 的特定硬件周期；该部分必须通过受控 A/B 再定位。

### 6.4 数据 schema（建议，不是已有 JSON）

```json
{
  "schema": "astral.perf.critical-path.v1",
  "run_id": "CP05-A-0001",
  "workload_id": "frozen-fixture-sha256",
  "observation": "ACTIVITY",
  "phase": "verify",
  "round": 7,
  "session_key": "anonymous-fixture",
  "epoch": 3,
  "ctx_total_cap": 204800,
  "input_rows": 8,
  "verified_rows": 8,
  "committed_tokens": 3,
  "clock_domain": "gpu_activity_ns",
  "round_start_ns": 1000000,
  "round_end_ns": 2000000,
  "intervals": [],
  "dependencies": [],
  "required_expert_bytes_logical": null,
  "unique_required_bytes_logical": null,
  "h2d_requested_bytes": null,
  "h2d_completed_bytes": null,
  "dram_actual_bytes_isolated": null,
  "exposed_wait_candidate_ns": null,
  "status": "NOT_RUN"
}
```

每 interval 至少有 event_id、kind、start_ns/end_ns、stream/thread、phase、session/epoch/round、layer、operation_family、kernel symbol / graph node ID 或 copy_id；无 GPU counter 权限时对应字段 null，不填0。每 dependency edge 带 source/destination、原因 enum（stream/event/host_data/queue/resource）、观察可信度。模型不需要将 prompt、token id 或真实 request 内容写入诊断日志；session/fixture 使用匿名标识和 hash，防止工作资料泄露。对 counter 观察用单独 `counter_run_id`，避免错误关联。

### 6.5 可直接执行的离线最小参考算法与三个合成用例

下面的 Python 仅计算 union / intersection / event ready 延迟，并刻意拒绝缺失时间以及跨时钟的伪精确结论。它不执行 CUDA，不修改引擎。生产实现须基于这个思想扩展 graph DAG、stream/epoch 以及真实时钟，复用既有 trace parser。单独保存为 `cp_metrics_ref.py` 后用 Python 3 运行即可。

```python
def merge_intervals(xs):
    out = []
    for start, end in sorted(xs):
        if end < start:
            raise ValueError("negative interval")
        if start == end:
            continue
        if not out or start > out[-1][1]:
            out.append([start, end])
        else:
            out[-1][1] = max(out[-1][1], end)
    return out

def union_ns(xs):
    return sum(b - a for a, b in merge_intervals(xs))

def summarize(compute, copies, start, end):
    if end < start:
        raise ValueError("invalid round")
    for a, b in compute + copies:
        if not start <= a <= b <= end:
            raise ValueError("interval outside round")
    c = union_ns(compute)
    d = union_ns(copies)
    u = union_ns(compute + copies)
    return dict(compute_union=c, copy_union=d,
                overlap=c+d-u, busy_union=u, idle=end-start-u)

def exposed_candidate(ready_other, done, consumer_start, *, same_clock):
    if not same_clock or None in (ready_other, done, consumer_start):
        return None
    if max(ready_other, done) > consumer_start:
        raise ValueError("consumer before dependency")
    return dict(candidate=max(0, done-ready_other),
                tail=consumer_start-max(ready_other, done))

# A：两个计算流100/100重叠50，copy 100与compute overlap100。
assert summarize([(0,100),(50,150)], [(25,125)], 0, 200) == {
    "compute_union":150, "copy_union":100, "overlap":100,
    "busy_union":150, "idle":50}
# B：compute与copy部分重叠，event成为实际已知最晚前置。
assert summarize([(0,100)], [(40,140)], 0, 200) == {
    "compute_union":100, "copy_union":100, "overlap":60,
    "busy_union":140, "idle":60}
assert exposed_candidate(100,140,150,same_clock=True) == {
    "candidate":40, "tail":10}
# C：copy完全被前置计算隐藏；即使后面还有dispatch尾，不能归因到copy。
assert exposed_candidate(150,125,170,same_clock=True) == {
    "candidate":0, "tail":20}
assert exposed_candidate(150,125,170,same_clock=False) is None
assert exposed_candidate(None,125,170,same_clock=True) is None
print("CP reference: 5 assertions OK (synthetic only)")
```

上面只说明可计算量语义，以及何时不能归因。不能把多个 consumer 的 `candidate` 数相加当整轮节省，不能凭某个 event 的晚完成就证明变换其策略可降低同样时间。真正收益由无探针 A/B 判定。

## 7. SASS scoreboard 与内核局部优化：如何执行、如何停止

下面是此前 S89-A–E、RA-01 的补充观察合同，而不是再设计 5 个新 kernel。

### 7.1 静态层：先 CPU / 读取既有产物

在**已经获得授权的构建产物**路径（不是生产进程的内存）：

```bash
# 在独立诊断目录执行。FATBIN 是同一次构建的已确认实际嵌入模块。
set -eu
: "${FATBIN:?set audited module fatbin path}"
mkdir -p static
sha256sum "$FATBIN" > static/image.sha256
cuobjdump --dump-resource-usage "$FATBIN" > static/resources.txt
cuobjdump --dump-sass "$FATBIN" > static/sass.txt
cuobjdump --dump-ptx "$FATBIN" > static/ptx.txt
nvcc --version > static/cuda-toolkit.txt
# 对合法 cubin 可选 nvdisasm --help 后使用当前版本支持的分析参数。
# 不直接修改任何 SASS control word，不扫/写私有 driver MMIO。
```

现有 Rust 嵌入 raw fatbin 的情况下，若对 Rust executable cui dump 没有结果，检查实际构建的模块文件，不推定没有 kernel。缺少同版产物的重建只能标 `RECONSTRUCTED`，不得替代已部署二进制证据。输出原始 SASS 和规范化 diff，保留谓词、立即数、地址依赖、cache hint、barrier/order、control metadata；只过滤无关 relocation/debug 编号。

候选研究点：
- RA-01 Q4_K direct register A：是否真正少了 raw/shared 的 STS/LDS/ldmatrix 中转，是否因寄存器数或 raw decode live range 产生 LDL/STL spill；保留本地FP32 scale/min 和累加顺序，原 14 down shape触发门。
- S89-A IQ3 LUT bitops：是否真的少重复 unpack 或 shared load；如果 ptxas 已合并为相同 SASS，无需做 GPU 试验。
- S89-B Q6：**不再做强行降低 register count**。先看新的 bit construction 自然缩短 live range 是否存在；若与旧 launch_bounds / Q6MMA_STAGE 改写同样，关闭。
- GDN/Nemo GDP、QSA/DSA 等其它候选仅当实际型号/路径热点已经测到才展开，不混用不同模型或循环 visits。Inkling R3 已有独立 gate，本文不改 loop/KV语义。

### 7.2 动态层：先 timeline，再选择 counter

NVIDIA 官方 [Compute Triage Guide](https://docs.nvidia.com/nsight-compute/ComputeTriage/) 提示 long_scoreboard 高可能是内存等待，但并非必然内存吞吐受限。以下指标名在不同 toolkit 版本可能变化；用 `ncu --query-metrics` 确认本机支持且合法再运行。不要写死不存在的具体 metric，不要把采样 stall 比率当周期数。

| 观察指标类别 | 可能问题 | 低成本证伪 |
|---|---|---|
| Eligible warps / issue-active / active warps | 驻留但不 eligible，资源/依赖 | 固定 shape 与等输出，检查寄存器/SM占用、具体 stalled PC |
| long scoreboard / L1TEX | global/local memory read 的依赖延迟 | 热/冷 L2病例、coalescing、独立 load pipeline（不重复Q4-19c无信号） |
| short scoreboard / MIO throttle | shared memory 或其它 MIO 指令等待 | 查 LDS/STS、bank conflicts、宽/对齐读取、必要 barrier |
| barrier / membar / wait | CTA/warp同步、memory order | 验证真实 producer-consumer，消融只针对安全且确实冗余的等待 |
| not-selected | 已 eligible，但被别的 warp 选中 | 高占用不等于不足，检查管线饱和/缓存压力 |
| register per thread / local load/store | 过多 live regs或spill | 静态资源与反汇编、候选 kernel duration、同实际A/B |
| L1/L2 sectors / DRAM reads/writes | coalescing、cache、重复读取或真实 DRAM限 | 同一阶段热/冷隔离；不要把ncu串行重放与并发数据混合 |
| Tensor/FP/TEX/LSU 利用和 issue | 计算或访存吞吐竞争 | 结合指令混合及算术强度；不以单一 util 做决策 |

可执行建议：
1. 使用已有 nsys/CUPTI 捕捉 concurrent kernel + memcpy activity，先看 graph granularity，少量代表轮做 node trace。
2. 真实固定 1/2/3/4/8 rows（实际引擎支持及模型路径才跑）定位一个 symbol/shape，再选择 ncu 精确过滤，限制较短测量窗口。profile 与 no-profile 的结果分开。
3. 默认没有 counter 权限时仅记录静态资源+并发 timeline + CUDA event和实际 wall，不用 sudo、驱动改配置或重启绕过 RmProfilingAdminOnly。若证据不足，标 `UNKNOWN_COUNTERS`；无法证明原因则不写新 kernel。
4. 任何优化须通过 bitwise fixture、真实模型质量、raw SASS 与实际 graph 数值一致，不能依赖看起来更漂亮的 Nsight 截图。按前份 SASS 文档小项门，**已暴露净省≥0.07ms/轮才值得继续**（该值是参考历史门，不是所有新模型统一硬门），整包真正模型 round / task 指标≥3%，主指标提前固定。

### 7.3 上界与条件预算（非当前新测）

在基线4.38ms（历史8K service plain）和8.05ms（较新典型 spec round 量级）下，若只减少已测的真正关键路径时间：

| 真正净省时 | 4.38ms plain | 8.05ms spec round |
|---:|---:|---:|
|0.05ms|1.14%|0.62%|
|0.07ms|1.60%|0.87%|
|0.15ms|3.42%|1.86%|
|0.25ms|5.71%|3.11%|

这是假设同输出、同工作量、无其他额外开销的**耗时下降比例**，不是 throughput提升百分比；吞吐比为 T/(T−Δ)。理论收益不能从旧候选叠加到已升级版本。本文诊断本身不承诺加速，它的直接价值是减少无效实验、减少错误边界假设。只有实际发现新的瓶颈且可通过安全变更消除，才将收益记入新实验。

## 8. NemoChonk 单会话 130–200K：将调度可观测性变为接入合同

### 8.1 目标模型与带宽预算

沿用前文档已核实的目标，不另选权重：
- NemoChonk-Nano-95B-A7B Preview，3.00 BPW GSQ-RCO IQ3_XXS 34.4675 GiB 文件、路由专家30.4922GiB；2.75 IQ2_S 31.7131GiB为备选，不能为了节省缓存而改变同一试验的质量。
- 28层 MoE x512 experts/top10，280 次精确 routed assignments/token；按平均 expert pair约2.178MiB，最坏全 miss/没有窗口内复用约609.8MiB/committed token（真实根据 eval/verify 执行和字节union计算）。
- 主存保留原量化 canonical bytes，GPU放固定非专家与热专家，先12GiB可测缓存；同一测试内锁定容量，原生 FP8 KV优先；native MTP独立状态，reject和 rollback保持准确。不引入近似路由、删KV、缩窗、SSD稳态读。

历史 pinned H2D实测8.1GB/s（十进制），1MiB=1,048,576B：
```
T_link_ms = bytes / 8.1e9 * 1000
exposed_delay 不等于 T_link_ms；后者是纯传输时间估计。
```

| 新增未命中字节/committed token | 纯链路时间估计 | 若完全重叠 | 若25%暴露 | 若100%暴露 |
|---:|---:|---:|---:|---:|
|1MiB|0.129ms|0|0.032ms|0.129ms|
|4MiB|0.518ms|0|0.129ms|0.518ms|
|8MiB|1.036ms|0|0.259ms|1.036ms|
|16MiB|2.071ms|0|0.518ms|2.071ms|
|32MiB|4.143ms|0|1.036ms|4.143ms|
|64MiB|8.285ms|0|2.071ms|8.285ms|

仅计算 PCIe 字节时间，故不能用此承诺模型速率。排队、staging memcopy、CPU 冷算、page fault、并行 copy争带宽、NUMA、PCIe事务大小，均需实测。CPU share 路径将部分大权重传输替换为 CPU 计算和较小 latent 传输，两者不同，要分 phase 归因。

### 8.2 一条 exact MoE 请求的可观察链

```text
target router top10（完整且精确，expert IDs）
    |
    +-- ready hot hit -> acquire slot -> enqueue GPU MoE
    |
    +-- miss -> reserve slot(epoch,generation)
               -> RAM canonical span -> bounded pinned staging
               -> H2D submit -> DMA completed event
               -> slot publication READY (same epoch/refcount)
               -> GPU consume/wait
               -> rank-preserving combine
               -> target / MTP verifier / commit_or_rollback
```

这条链假设独立 H2D 填充后的 slot，复用 GPU lib.rs async copy 和 wait_event；具体 GPU clock 与 CPU host 时钟不直接混减。时间戳/byte stat 对每层/round的真实事件都可以反查。SASS 查的是 kernel内的访存/指令依赖；PCIe 是 kernel外部或 copy engine 的依赖问题，不能用 long_scoreboard 单独解释 CPU→GPU延迟。

在 NC-03 设计阶段新增本文件的 **CP-05 trace contract**：
- 每个 route、实际 packed span、unique expert union、hit/miss by bytes、slot id/epoch、transfer id、cache policy、cpu queue/pop/staging begin/end、H2D submit/completed、first consumer ready/start/finish。probe 必须匿名或用固定 fixture IDs。
- 记录 required logical bytes / unique bytes / cache-hit bytes / H2D submitted/completed bytes；CPU冷算另记 CPU canonical bytes 或内存占用，绝不能将二者重复算成 PCIe。
- 所有已经执行的 proposal、rejected verification 行、rollback 丢弃的 bytes 都进入真实成本；另区分 `executed_target_rows`、`draft_rows`、`committed_tokens`（prefill denom 是实际 input token，需要独立）。
- 只有真实 H2D completion 且当前 epoch/copy_id匹配可置 READY。等待/转移 slot 对 GPU consumer 的 event dependency 显式可复查；取消/late event 不将旧值发布给新请求。
- 仅当 cache hit率稳且 bytes/round 可比时比较调度策略。增加 speculative 并行 load 可能重复传输，减少暴露等待但增加 DDR/PCIe 压力、改变尾延迟；必须两边都记录。
- pinned bytes 仍用 NC 原预算，不为 trace 扩容或复制完整权重；CPU affinity 采用 HA 方案的实际 topology 测量，不在这里重写。无 ncu 权限也可通过 CUDA events/Activity 证明真实传输暴露份额。

### 8.3 三个可执行因素对照（仅 NC-03/05 稳定后）

| Arm | 改变的唯一因素 | 首要比较 |
|---|---|---|
| A | 保持 exact route、允许 cache miss，参考路径等待所需H2D完成再执行 | 确定基线字节、时序、完整输出 |
| B | 同一真实已知route、cache budget、weights、IO/pool配置下启用异步预取与已存在独立工作重叠 | 等待 candidate interval、TTFT、TPOT、P95、wall；命中字节/真实 H2D 一致或差异有解释 |
| C（有余力） | B的事件依赖粒度/精确 known-route prefetch（仅实际需要区间；不改变预测策略或质量） | 更早 ready、没触发多余 copy、实际关键路径改善 |

不强制在用户生产试 A 禁用异步，这是隔离参考实验；若 A 只能通过人为串行化，则只做微基准正控制，生产决策用真实默认策略 A vs B。显存容量、CPU share、pool affinity、MTP depth、量化、上下文、prompt seed/输出规则、温度和 GPU/CPU背景负载均固定，不把增加 cache 造成的改善标为 prefetch 机制收益。

固定总窗口 131072/204800，真实渲染 prompt 分别129024/202752并保留2048生成。cold/warm分开；MTP off/on在同组对照，若启用草稿需要原生 MTP 已通过 NC-05；短 8K/32K作功能和成本快筛，不替代目标长度。指标包括：
- cold prefill / TTFT 与 prefix再利用后TTFT；
- P50/P95/P99 token到达间隔、每 accepted token 模型耗时、每轮 accept length、GPU compute true union；
- exposed H2D delay候选及置信度、实际 H2D bytes / committed (以及执行行)；
- 真任务wall/success（失败和超时显式计），tool args正确、质量不降；
- min/peak VRAM、CPU RAM/pagecache/swap、SSD steady weight bytes、异常重传。
如真实 DMA 等待已被完全覆盖，A/B提升可能为零，停止重构。若以牺牲质量或上下文换来更高 tok/s，失败。


## 9. 后续工作包：可直接分给 Agent

### CP-00｜证据、版本、既有工具复用（P0，零GPU）

**前置**：本报告源码/台账快照与未来实际版本对照。只读，未授权不得运行用户机器。
- 从现有 graph_gap.cu、l3_crit.py、q4_diag472_ncu_steps.py 等工具及原始回执开始（链接见§10），找出已有 activity schema、kernel grouping、trace方式与输出字段。
- 带日期和sha生成 inventory.json：旧测试 ID、结果、候选是否被拒/合入/未部署、当前二进制身份可核则核，不知即 UNKNOWN。
- 开始时只对已有数据做离线解析、不连接生产 API、不启动GPU。建立字段缺口表，不能为了补统一格式覆盖既有 ledger。
- 一份 instrument 配置与 trace parser，前份 S89/RA/HA schema 通过 adapter map；拒绝重复工具。

交付：字段映射、固定来源、如旧 trace 缺 event_id 则标 UNKNOWN，而非从时间相近推断所有边。若本地主分支或原始日志无法访问，报告 BLOCKED 具体项。

### CP-01｜离线 interval union 与关键路径分析器（P0，零GPU）

按§6的概念做兼容 parser：
- 解析原始 nsys SQLite/CUPTI activity 或既有 CSV/JSONL，按实际本地版本 schema 取字段、只读数据库。CPU host / GPU clocks verified correlation 或 separate report。
- Kernel/graph/CPU spans 分类、union/intersection/window clipping、empty interval、包含关系、多个 event group、duplicate record、lost/dropped activities、窗口跨边界。
- 建 DAG：stream order、明确 event record/wait、submit/copy/consumer readiness、事务/round/epoch。未知边不补；confidence 和 unknown counts 单列。检测 cycle、consumer早于producer、stale epoch、duplicate operation、trace时钟异常后给 INVALID。
- 对多个 copy belonging same consumer 以最大 ready 聚合；多个 consumer 的 wait 使用并集 + 因果图算潜在关键路径。aggregate time 与 critical span 两列。
- 将已有 ncu 结果作为 counter_isolated 独立读，明确 profiler/no-profile 无法映射时用 UNMATCHED。

测试优先：§6.5参考及合成用例（100%/0% overlap，两个 event all-of，串行/并行 producer，丢失字段，负时长，跨 clock domain，取消，rollback，duplicate copy id，两 session 争用不互相冒名）。再加载现有 W63 原始数据。期望重新得到记录中的 4302/4788µs union 和短间隙 76/72µs 的**相同统计定义**；如果缺原始 trace，只验证 parser fixture，不声称复现真实数值。原始分类排除 read_ahead 必须 explicit filter。

交付：cp_trace_reader.py、test_cp_trace_reader.py、schema.json、关键路径图和 JSON/CSV 统计。若已有工具覆盖合同，扩展最小一层统计和自检，避免另写框架。

### CP-02｜真实低扰动测量合同（P0，准备零GPU；GPU仅已有获批窗口）

目的：供未来 Qwen4、NemoChonk 候选共用，先建立观察误差，而不是重跑历史实验。

| 模式 | 内容 | 使用 |
|---|---|---|
| 0 | no-profile 正常 service / true client | 主性能指标 |
| 1 | 最小 host events / CUDA Event per phase | 低扰动 phase 成本 |
| 2 | CUPTI concurrent activity / nsys graph-level |真实流水和 DMA overlap |
| 3 | node trace、少量形状；ncu 单独 targeted replay | 仅诊断因果及资源 |

建议用 A/A 估噪声，正式 APPA交错模式比同 fixture，每个条件至少5组无探针样本，按请求/任务计算置信区间。trace 运行不作为性能验收。明确 graph warming、preload、首次 shape replay、steady graph、prefix复用、模型载入、主机队列/先前状态，禁止把 H7 已解决的 capture 再当新优化。

当 node profiling wall 增幅高或工作拓扑/bytes改变，标记扰动。建议工程阈值：phase/probe中位附加成本≤1%且 p95 不明显增加才作为轻量 instrumentation 默认候选，否则只在短时离线实验开启；node trace 与 ncu 永远只诊断。ncu 权限不允许无需改系统，wall + CUPTI 可继续。

可运行命令模板（合法、获批、实际 cli 和 nsys 版本先 check help）：

```bash
command -v nsys >/dev/null && nsys --version
command -v ncu >/dev/null && ncu --version
# 先固定真实实验命令数组 CMD（现有 q4 脚本）
# 以下为模板，按实际工具版本支持参数使用：
# nsys profile --trace=cuda --cuda-graph-trace=graph -o cp_graph -- "${CMD[@]}"
# nsys profile --trace=cuda --cuda-graph-trace=node -o cp_nodes -- "${SHORT_CMD[@]}"
# ncu --query-metrics
# ncu --kernel-name regex:<exact_symbol> --launch-skip <warm_skip> \
#     --launch-count <small_count> --metrics <supported_metrics> -- "${SHORT_CMD[@]}"
```

实际 engine script、权重、配置及验证参数沿用 approved harness；本文不提供虚构的新模型 CLI。优先用 archived trace。交付：run_identity.json、probe_overhead.csv、no-profile.jsonl、activity/trace、counter_isolated、统计脚本自检。**上述命令本次未在用户机器执行。**

### CP-03｜SM89 SASS 指令依赖取证（P1，热点触发）

依已有 S89 WP-01 与 RA-00。仅对实际 active 的 kernel/shape 处理：
1. 无新 GPU 情况下检查当前 fatbin + actual dispatch。同一候选早已因 SASS相同而关闭、无新差异则停止。
2. 在获批窗口挑1–2个最高 exposed time 的 symbol；counter合法可用时采样 eligible/scoreboard/spill 和 sectors，记录热/冷 L2 与 launch params。
3. SASS PC关联：静态对 producer（例如 LDG）和 consumer（依赖计算）的距离、compiler排程，定位长期依赖而非修改 control bits；PC stall样本分布与实际资源路径对照。优先证伪 exact direct-register A、可证明整数 bitopt。
4. 同一输出和工作量，微基准 old/new 至少30批重复，APPA、相同图/stream；只候选符号变化，其它核无不明机器码漂移。

输出 candidate_evidence.csv，包含旧/新资源、eligible/issue/stall证据、kernel isolated duration、exposed time占比、理论净上限。若不满足适用形状、无新静态证据、counter未知且无法用A/B定位或净省低于旧门，CP-04不启动。

### CP-04｜Qwen4 候选真实因果验证（P2，严格条件）

与前份具体 SASS RA 计划合用，不另重复模型质量实验。
- 控制组原现用模型 @3；只在 Z10 合格路径做 Q4_K候选，不切换默认。保留 no-candidate 负控制。不同量化/上下文不同组。
- 固定真实 replay 8K/32K/200K；prefill/plain/narrow verify按实际 workload；功能验证宽度0/1/2/3/4/8（0仅边界测试），是否捕获 graph，MTP/DFlash2同seed、采样/commit/rollback。
- 同一主指标，历史0.07ms/round小步预算或确定的 cold TTFT门，整包主指标≥3%且质量不下降；无收益不提交工程代码到主分支。
- trace减少与 wall改善分开写。若kernel减少0.2ms但被并发工作覆盖，不能证明净 wall收益，不通过。
- 既有 v563 102/102固定输出及 Long Prefix、HTTP/真实任务，候选同样过门；采样输出若变化以用户质量合同处理，禁止改变数值顺序以换评分。

输出：只对新候选的决策回执。主线已进入 NemoChonk 时，CP-04保持 technical reserve，等新窗口，不排在 NC-00/01前。

### CP-05｜NemoChonk 专家数据链诊断接线（P0，随 NC-03/HA）

- 现有 PinnedBuffer、H2D range、stream event，NC expert cache 新代码只加可选 diagnostics trait / no-op sink（默认关）。
- 按§8.2建匿名 causal IDs（session/txn/epoch/layer/expert/rank/copy_id）。route/cache reserve、staging、copy submit/completion、consumer readiness、compute start/end、target verify commit/abort 对齐 timeline。对真实 known-route exact expert IDs 统计，数据到齐后 publish。
- 合成 CPU trace与模拟 queue验证生命周期。诊断必须先估 overhead；热路径不分配字符串，不引入逐kernel同步、不能读回完整 logits，不把prompt/完整 token ids存日志。
- 建立 quality/transaction fixture：相同请求两次、prefix分块、相同context不同epoch、MTP reject、copy未完成取消。错误场景trace检测必须失败，诊断缺字段不能改变模型语义。

输出 nemo_trace_contract.json、copy_event_cases.jsonl、host_metrics_fixture、boundary_tests。这不是允许现在加载新模型；依 NC-03 对应模型代码实现。

### CP-06｜130K/200K 同机验收与决策（P1，NC-03/05已稳定）

复用§8.3 A/B/C和前份 NemoChonk NC-04、NC-05、NC-07/08。
- 8K/32K先功能，再完整131072/204800总窗；含工具/模板真实 input、cold/warm separate、真实 prompt/固定生成预算，不用重复文本替代。
- 冻结 cache预算/targetquant/CPU pool/H2D格式，每 A/B记录实际 phase和 committed denom；仅改变一个异步因素，保持 route、状态与输出。MTP分off/on，原生MTP gate通过。
- exposed DMA、GPU union、实际 copy bytes、RAM/NUMA/PCIe 稳定；增加 hit 不代表通过。若增加bytes/尾延迟应明确 tradeoff。
- 真 Agent 质量与 wall/success，合法 tool args，P95 TPOT/TTFT次指标。主决策先固定。≥3%可信净收益方保留性能改动；诊断工具若低扰动且不改变功能可独立保留。
- 随NC-08 2h持续场景监测 GPU/CPU mem、event/thread/queue 泄漏、无steady SSD专家权重搬运，取消/EOS/超时恢复。显存安全余量按真实门，不强制4GB、不缩水。
- 失败关flag，回旧 config/binary、重新capture，记录 NO_GO或BLOCKED，保留负结果。通过仍需 review和用户授权才部署。

## 10. 既有原始回执、复用接口与交付位置

### 10.1 已存在可复用工具

- [graph_gap.cu](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/graph_gap.cu) / [q4_graph_gap.sh](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/q4_graph_gap.sh)；W62 [l3_barrier.cu](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/l3_barrier.cu)。
- [l3_crit.py](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/l3_crit.py) / [W63脚本](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/q4_l3_w63.sh)。复用已实现 kernel union 与空闲分类。
- [q4_diag472_ncu_steps.py](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/q4_diag472_ncu_steps.py)、[lowbw](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/q4_diag472_ncu_lowbw.py)、逻辑字节 [q4_byte_census2.py](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/q4_byte_census2.py)。
- [v563 PR SASS归因](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md)、[SASS/ISA研究记录](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/research/20261206/sm89-isa-recipe-feedback-review.md)，不重复建同类 diff工具。

建议独立实验目录（命名提案，不是新增台账任务号）：

```text
research/cuda-critical-path-sm89/
  README.md          # 事实、推断、各任务状态及原始链接
  rules.json         # 运行前冻结指标、版本、预算、sig、停止线
  identity.json      # binary/kernel/model/config/fixture hashes
  inventory.json     # prior results and fields mapping
  schema.json
  cp_trace_reader.py / test_cp_trace_reader.py
  synthetic/
  archived-replay/   # 老数据只读副本或来源引用
  no-profile/
  activity/          # concurrent traces
  counter-isolated/  # 不与wall合计
  static/            # actual SASS/resources, prior artifacts
  nemo/              # slot & transfer events/readiness/commit
  verdict.md
  manifest.sha256
```

避免输出用户 prompt/凭据；分享日志前清点。实现者可在实验目录新建脚本和最小 flag，不允许修改旧回执或推送未通过代码。

## 11. 完整验收检查表（36项）

所有新工作包初始 NOT_RUN；§6.5 离线 reference 自检不代表用户硬件/真实模型运行过。

| ID | 包 | 验收 |
|---|---|---|
| CP-G01 | CP-00 | [ ] 固定实际 binary、kernel arch、model/config/trace identity |
| CP-G02 | CP-00 | [ ] W62/W63 v453校正纳入，L3去同步 NO_GO 不重开 |
| CP-G03 | CP-00 | [ ] H7/H7b/已有 graph warm/read-ahead、SASS与RA/HA去重 |
| CP-G04 | CP-00 | [ ] 历史结果保留原状态，实际部署未知不填已上线 |
| CP-G05 | CP-01 | [ ] union/intersection/窗口及重复事件合成测试 |
| CP-G06 | CP-01 | [ ] 多stream overlap、0/100%覆盖及copy group正确 |
| CP-G07 | CP-01 | [ ] 缺时钟/前置/trace丢包→UNKNOWN，不填0 |
| CP-G08 | CP-01 | [ ] consumer-before-event、负时长、epoch污染→INVALID |
| CP-G09 | CP-01 | [ ] 旧W63可得raw时按原定义复算；缺数据明确BLOCKED |
| CP-G10 | CP-01 | [ ] ncu隔离、并发activity、真实wall分账 |
| CP-G11 | CP-02 | [ ] 同工作量A/A与A/B、无探针真实请求时间 |
| CP-G12 | CP-02 | [ ] 冷模块/首shape/图捕获/replay/长prefix状态分开 |
| CP-G13 | CP-02 | [ ] graph-level与node-level trace扰动分开 |
| CP-G14 | CP-02 | [ ] probe轻量；无法证明扰动≤1%不设默认 |
| CP-G15 | CP-02 | [ ] counter权限不足不改系统、不sudo、不猜指标 |
| CP-G16 | CP-03 | [ ] actual sm89 cubin、PTX、资源、SASS原始数据验证 |
| CP-G17 | CP-03 | [ ] 确认实际active kernel/shape；同SASS停止 |
| CP-G18 | CP-03 | [ ] eligible/issue/stall、真实资源或明确UNKNOWN |
| CP-G19 | CP-03 | [ ] producer-consumer与PC定位；不硬压reg/patch SASS |
| CP-G20 | CP-03 | [ ] 真实关键路径暴露份额和收益上界先验检查 |
| CP-G21 | CP-04 | [ ] 保护原计算精度、索引、顺序、scale、状态和RNG |
| CP-G22 | CP-04 | [ ] 候选only dispatch，旧路径/其它核无未解释改动 |
| CP-G23 | CP-04 | [ ] no-profile真实冷暖、上下文和主指标至少5组配对 |
| CP-G24 | CP-04 | [ ] 小候选≥0.07ms/轮或事先约定阶段门，整包≥3% |
| CP-G25 | CP-04 | [ ] 102/102及长prefix/HTTP/真实任务质量门完整 |
| CP-G26 | CP-05 | [ ] actual byte hit / unique/executed/committed分母正确 |
| CP-G27 | CP-05 | [ ] pinned/staging/event/copy ID/slot epoch正确关联 |
| CP-G28 | CP-05 | [ ] no-op tracing默认，不加同步、无私有prompt记录 |
| CP-G29 | CP-05 | [ ] cancel/reject/晚到DMA/重传/slot复用负例均捕获 |
| CP-G30 | CP-05 | [ ] exposed wait候选+dispatch tail分开，trace时钟校准 |
| CP-G31 | CP-06 | [ ] 130K/200K总窗真实输入+输出预算，无缩水 |
| CP-G32 | CP-06 | [ ] A/B同GGUF SHA、cache容量、CPU pools、精确route |
| CP-G33 | CP-06 | [ ] MTP off/on同组；拒绝/回滚行和传输计入成本 |
| CP-G34 | CP-06 | [ ] 主指标预先指定、≥3%可信改善、task质量/P95非劣 |
| CP-G35 | CP-06 | [ ] 2h任务显存/主存/thread/queue/SSD无异常 |
| CP-G36 | CP-06 | [ ] binary/flag/graph回退验证、回执归档和授权门 |

## 12. 实施预算与最终建议

| 顺序 | 交付 | 预估净工程成本（非承诺） | 与现有工作的关系 |
|---|---|---:|---|
| CP-00/01 | 历史证据与离线关键路径工具 | 0.5–1.5天 | 控制机、复用已有解析 |
| CP-02 | 冻结观察扰动合同 | 0.5天准备，少量获批GPU窗口 | 不新增停机 |
| CP-03/04 | 一两个实热点精确证伪 | 0.5天静态起，有信号才做1–3天原型及验收 | 并入RA/S89 |
| CP-05 | NemoChonk trace /事件统计合同 | 0.5–1.5天增量（依NC原型） | 随NC-03/HA-01/03，非前置阻塞 |
| CP-06 | 130K/200K A/B及长时回归 | 依NC各次运行时间，2h稳定性按原合同 | 复用NC-04/05/08，真收益才完整跑 |

**优先级：** 离线、低扰动关键路径归因 > NemoChonk expert bytes / event-to-consumer 诊断 > 有新证据的 SASS/局部 MMA。对 Qwen4，kernel、缓存和 Graph已有大量实测，这篇文章不是十几或几十个百分点额外收益的证据。对 NemoChonk，PCIe传输和真正暴露的等待可能更关键，应从架构阶段定义真实字节、事件和提交语义，先让它正确且可观察，再决定优化哪个原因。

历史 Q6 launch_bounds、L3、L2 read-ahead、graph首次capture和 ncu replay教训很明确：不能靠高占用率、kernel数量、copy吞吐或孤立计数决定优化；每项必须以真实关键路径、相同质量与完整真实任务证明价值。所有新增GPU实验NOT_RUN，不影响当前计划、权重和生产环境。
