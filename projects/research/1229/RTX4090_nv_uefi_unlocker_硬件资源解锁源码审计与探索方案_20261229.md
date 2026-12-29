# RTX 4090 硬件资源解锁：nv-uefi-unlocker 源码审计与 Qwen4 推理探索方案

> 2026-12-29（北京时间）｜独立研究方案 v1.0｜状态：NOT_RUN  
> 适用：单 RTX 4090 24 GB、Astral Rust/CUDA fork、Qwen4-35B-A3B GSQ-RCO、最长约 200K、真实 Pi/Codex 客户端负载。  
> **本次仅远程读取仓库源码、归档、Issue 和实验台账，未连接或操作生产显卡、未改 Git 仓库、未执行任何解锁或停服操作。**

## 0. 决策摘要

**建议立项，但不是为了多 256/512 个 CUDA Core 就修改生产驱动。优先级应为：只读盘点 → Tensor 指令速率机制验证 → 真实 kernel 归因 → 隔离环境 SS 单独实验 → OVR 拓扑实验（另行授权）。L2 解锁暂时关闭。**

最重要的新发现不是新闻的 2.63%，而是以下四点：

1. 12 月 28 日已有 RTX 4090 **128→130 SM** 的上游实机报告：Windows 621.47 Legacy，两次引导成功，10 分钟自写 per-SM checker 零误；并保留 Tensor 速率解锁。尚无严格 128/130 性能对照，更不是 Linux R610 或你的卡已验证。
2. RTX 4080 的 76→78 SM 在 Linux 621.73.03 上有逐 SM 执行、固定频率 A/B，FP32 FMA +2.64%、FP16 Tensor +2.63%、shared-memory 带宽 +2.63%。**两臂均已 SS 解锁**，不能把此数字当作整个项目的 AI 性能收益。
3. AD102 的 Tensor issue-rate 限制与 SM 数量互相独立：特定 FP32 累加 Tensor 指令存在接近 2× 的指令级恢复潜力。但你的 Qwen4 GGUF 量化投影中大量 INT8→INT32 MMA、解量化和访存不受同一限制；不能把所有推理算力翻倍。
4. Astral 当前源码直接出现 **针对 128 SM 的 IDX_G=128 调优常数**，有真实的拓扑适配价值；但它同时是 64 行 score tile 的整数倍，不应直接全部替换成 130/132。

| 项目 | 证据等级 | 对本机意义 | 决策 |
|---|---|---|---|
| 非特权清单、CUDA 属性 | 源码可证；未现场运行 | 获得 SKU/驱动/基础拓扑和 L2 | P0 |
| 4090 SS Tensor issue-rate | 同 die 外部实测，存在 Linux 报告 | 高价值前置研究，实际收益待测 | P1 |
| Ada RECONF TPC 回收 | 4080 Linux 强证据；4090 Windows 中等证据 | 0/2/4 SM 取决于每颗芯片 | P2，须隔离 |
| 动态 SM geometry / autotune | 当前引擎有明确代码落点 | 即使不解锁也可改善可移植性 | P1，离线 |
| L2 72→96 MiB | 已有负证据，无当前成功 | 长上下文有潜力，但无可行方法 | DEFERRED |
| BAR1 64 GiB | 上游特定多卡场景研究 | 不增加 24 GB VRAM，单卡价值低 | DEFERRED |
| 解除全部 fuse / 整 GPC | 当前 Ada OVR 不可达 | 不是可选扩容方式 | BLOCKED |

## 1. 证据版本与审计范围

| 仓库 | 本次读取的快照 | 证据 |
|---|---|---|
| physicsdolphin/nv-uefi-unlocker | `2b2b841c688713f01b1bf436f4b4a49596ae91d3`（默认分支 HEAD） | Git tree、近期 commits、相关源码与归档 |
| lkyprogramer/inkling-4090-engine | `37de801c00985a90e1bd973797a61365aad85c10`（main） | Git tree、CUDA/Rust 关键路径文件 |
| lkyprogramer/CodexGame | `b9c07baa88eb6e9e385df8b53c925d98b175618b`（4090-report） | 分支 HEAD、ledger/AGENTS、README、现场合同、CHANGELOG 最新段、两份 12-28 任务回执 |

取证方法：GitHub 只读 API 获取树、指定路径正文及 Issue #237 / 评论首批、上游归档；并对照媒体报道、项目理论速率说明与外部实验线索。没有完整 clone/build、没有执行 CI 或 GPU 校验，不能宣称已逐文件审计全部仓库/全部 Issue。源引用尽量锁定提交；部分文档类链接使用对应分支以便阅读。台账当前目录和最新历史可直接查阅，但未穷尽全部 test artifacts，因此重复实验结论是针对已核查路径，而不是全库查重保证。

证据标记：**A** = 有对照、执行正确性与日志的外部实机；**B** = 外部单卡读回/短校验或定量结果，缺完整对照；**C** = 源码/离线验证、机制推断；**D** = 未验证或被反例阻断。只有本机按合同执行的结果才能在你的台账写 PASS。

## 2. 三层资源限制的硬件机制

### 2.1 4090 拓扑算术

AD102 完整逻辑几何：12 GPC × 6 TPC × 2 SM = 144 SM；每 SM 128 FP32 CUDA lanes、4 个 Ada Tensor Core。

| 情况 | SM | CUDA lanes | Tensor Core（几何推算） | 相对出厂并行度 |
|---|---:|---:|---:|---:|
| 出厂 | 128 | 16384 | 512 | 1.0000 |
| 回收一个 TPC | 130 | 16640 | 520 | 1.015625 |
| 回收两个 TPC | 132 | 16896 | 528 | 1.03125 |
| 完整 die（非本方案可达） | 144 | 18432 | 576 | 1.125 |

4090 常见裁切为整 GPC 6 TPC + 另 2 TPC，但具体禁用 GPC 与两个切口性质依 die 而异。上游 8×4090 归档全为 64/72 TPC、128 SM，禁用 GPC mask 不同；采集时 SS 均已生效，记录不能当作 OVR 可解锁数量或成功率调查。媒体样卡的两个 REC 不代表本机。整 GPC、OPT、DEF/CP 或未能可靠读取的项都不纳入候选。

显存容量 24 GB、384-bit GDDR6X、标称 1008 GB/s、现有 72 MiB L2 与 SM 数无直接联动。新增寄存器/warp scheduler/shared memory 只增加全芯片资源总量，每 SM 上限不因此改变。

### 2.2 SS：Tensor 指令发射速率限制

上游 `docs/theoretical-uplift.en.md` §2–8 和 `docs/plm-and-rate-decode.md` 区分物理运算单元与 speed-select。FEAT privilege mask 控制 SS0/SS1 的写入，SS override 选择恢复相应指令的发射档位。原厂签名 booter 仍参与正常验签；研究路径利用早期 SEC2 booter 对 host-controlled 搬运长度的边界缺陷，在固件自身指令链中实现配置写入，再清理/移交 OS。它属于固件安全边界绕过，不是 NVIDIA 支持的驱动 API。此处不提供载荷构造、寄存器写入或可执行利用流程。

源码审计锚点：

- `loader/src/tx.rs`：事务调度与 handoff；实际涉及 FWSEC/booter、设备准备、复位与清理；没有 VBIOS 刷写并不等于事务无副作用。
- `loader/src/tx_booter.rs`、`tx_fwsec.rs`：固件链相关组件；本次主要按事务源码和机制文档交叉确认，未逐指令逆向验证签名 booter。
- `docs/gate-inventory.md` §§0–1：各门范围、载荷几何约束以及作者对漏洞机制的解释（注意其中 11 月内容落后于 12 月 OVR 归档）。
- `tools/diag-unlock.py`：诊断、读回以及明确的独立写模式；同一个程序包含危险分支，不能把所有 CLI 调用等同于只读。

按上游的 Ada 指令级测量/文档，区分输入与累加类型：

| 路径 | stock→SS 理论档位 | 实际核实重点 |
|---|---|---|
| FP16 输入、FP32 累加 HMMA | 约 2× 指令级 | Q4 QSA MMA、BF16/混合投影的真实 SASS |
| BF16 输入、FP32 累加 | 约 2× 指令级 | HC、真实 shape 大小 |
| TF32→FP32 | 约 2× 指令级 | 主要是探针；不改变模型数学来强行使用 |
| FP8→FP32 累加 | 上游报告约 2× | 必须确认原生 FP8 MMA，不是 KV FP8 storage |
| FP16→FP16 累加 | 约 1×，控制组 | 不降精度换性能 |
| INT8→INT32 MMA / DP4A | 约 1×，控制组 | 手写量化主路径 |
| FP32 SIMT、DRAM copy | 约 1× | 频率/功耗与带宽控制 |

以 2.52 GHz、128 SM、dense（不计结构化稀疏）为统一理论口径，FP16·FP32acc 约 165→330 TFLOPS；FP16·FP16acc 本来约 330。历史 8×4090 外部指令测试报告 165.6→331.6，但默认 cuBLAS 选型未同步改善；重新按 shape autotune 的大 tile 可达约 287 TFLOPS。不能把 2× 当成端到端 GEMM 或 LLM 结论。不同库版本可能发出不同指令；上游 4090 Issue #80 的 TF32 近 2×、FP8/FP16 约 1.1–1.3×、BF16 近乎不动就是反例。

### 2.3 TPC：RECONF 覆盖与驱动拓扑的一致性问题

Issue #237 的静态 595/610 GSP 分析和读回逐渐确定：在已研究 Ada die 上，RECONF 与 OPT 平面不同，状态可用简化关系表示：

```text
STATUS_disable = OPT_disable | (RECONF_disable & ~OVR)
```

此关系是研究测出的关键组合，并非所有代际通用公式；工具另外检查 CTRL、DEF、DISABLE_CP、整 GPC 和物理槽数量，不能仅凭式子进行目标选择。OPT 和整 GPC 切口不会被 OVR 消掉。STATUS bit=1 表示禁用，不表示存在。

`tools/diag-unlock.py` L7447 起 `build_ovr_plan`：检查不可读值、GPC 范围、RECONF mask、整 GPC 状态及 DEF/CP 已知性；有效目标必须是 RECONF 且不与 OPT/CTRL/DEF/CP 重叠。L7649 起 `select_ovr_plans` 支持多 GPC 默认 plain REC。单元测试 `tools/tests/test_diag_unlock_ovr.py` 有负例：OPT 重叠、DEF/CP 保护、整 GPC 禁用、多目标失败回滚；这是 mock 证据，不是任意卡真机通过。

驱动缓存拓扑与固件安全检查存在相互约束：直接将非零 OVR 交棒，早期实测被签名 AHESASC 拒绝（SEC2 MBOX 0x9F）；即便 effective mask 与 stock 一致，非零 OVR 本身也可触发。当前 OVR 方案是依驱动 probe 初始化窗口做易失性覆盖变换，使驱动识别与最终硬件配置一致。此处记录机制与失败判据，不提供写入时序参数或操作命令。

曾出现过 early trigger 导致 CUDA 仍报 76 SM 而硬件报 78 SM，随后 Xid 109。Linux 621.73.03 的修订实现识别双 WPR 状态而非 OR 条件，且修正 WPR1 字段，说明此路径高度依赖驱动时序与平台。RACE-OK 仅意味着事务自身读回符合预期，绝不能替代 CUDA 检验。

### 2.4 L2 解锁：为何当前不可列为实际收益

AD102 完整 L2 理论上 96 MiB，4090 标称 72 MiB；差值 24 MiB，不是 24 GB 显存差值。L2 slice/FBP/LTC 的物理裁切与 TPC RECONF 不同。#237 的 GSP 对表将一些早期误认的 L2 寄存器纠正为 FBPA trim，候选与有效 fuse mask 相等且 software mask 为零；独立 AD102 L2 研究以及上游 gate inventory 记录的负证据表明控制 mask 只能进一步禁用，未证实可逆转 fuse 切割。

8×4090 归档的 IFF 93 行八卡相同，不代表知道如何恢复 cache；其余 fuse 行有变化。禁止把任何 fuserow 差异直接解释为可恢复 L2，更不尝试写 fuse、强行关闭 slice 或伪造设备属性。当前状态 **DEFERRED**。仅允许跟踪 #237 / #342、新一手容量读回、独立指针追逐与带宽断点测量的交叉证据。

即使将来 72→96 MiB 得以验证，增加只有 24 MiB，不能容纳 200K 的全量 KV，也不改变大于 L2 的模型权重流。收益取决于热点索引/scale/路由工作集是否处于 72–96 MiB、复用距离与 cache contention。不能把 +33.3% 容量等价为 +33.3% 解码性能。

## 3. 最新实机证据与 Linux 兼容性

| 样本 | 环境及事实 | 缺口 / 等级 |
|---|---|---|
| ASUS RTX 4080 AD103 单切口 | Linux Arch 621.73.03 open GSP-RM；76→78 SM、CUDA 78 个 unique smid，2496 blocks 的 INT32/FP32 检验零误；固定频率 FP32 39.328→40.364 TF、FP16 Tensor 163.417→167.717 TF；两臂 SS 已开；另有 Windows 596.36 Legacy | 100 轮 P8/P0、18 分钟；非日用长稳、非 4090。A |
| ASUS RTX 4080 双 REC | Windows 621.01，76→80 SM，GPU-Z 10240 lanes | 仅文字与截图/拓扑，未验证所有 SM 执行。B |
| ASUS RTX 4090 AD102 | Windows 11 26H2、621.47 Legacy；128→130 SM，16640 lanes；两次引导声称成功，10 分钟 130 SM checker 零误；SS 保持 | 无完整 post dump、无同钟 128/130 A/B；不同时间的 GEMM 数据不能拼接。B |
| RTX 4070 AD104 | Linux CachyOS open 620.85.02，46→48 SM，CUDA 48 SM、约 1106 万 blocks soak、无 Xid；另一个 kmod 参与开门 | 与生产红线冲突；非 UEFI-only 证据。B |
| RTX 4070 Ti SUPER AD102 | Windows 621.47，GPC8 高位 slot 成功，66→68 SM，GR/STATUS 一致 | 未独立全面执行/正确性/长稳。B |
| 4090 SS-only | D#167、D#175 Linux 535/580，raw MMA 与额定规格对比近 2×；#80 Windows 同卡 A/B 各精度分化 | 不是本机 R610 同版本配对。A/B |
| 8×4090 fuse 归档 | 12-28，多卡同 AD102，128 SM/卡、SS 生效 | 非概率样本，fuserows 非严格只读。C |

截至快照，上游最新代码、12-29 归档已经超越 12-28 媒体报道。**本机 Linux 610.57.04 + CUDA 12.8 下的 4090 TPC 解锁没有读到同组合的成功证明。**不能将新版测试窗口的参数原样应用于本机。

Linux 核心区别：firmware handoff、GSP-RM/legacy、KMD、模块自动加载、PCI BDF 与驱动绑定、BAR0 mapping、设备电源管理、Secure Boot/IOMMU、显示所有权和 PCIe 桥都可能影响。读取库存不等于可解锁；同代 GSP 兼容不等于每个驱动初始化时序兼容。单卡远程主机还面临失去显示、SSH 不可达、无法冷复位的风险。

旧 `gate-inventory.md` 对 Ada TPC 的关闭判断是当时负证据；12-28 §13 新实验推翻了 plain RECONF 一部分，不代表 OPT 或 L2 研究也突破。对文档冲突采取日期、具体 die、操作与后态执行证据优先的原则。

## 4. 对照你的引擎：真正值得研究的路径

### 4.1 最新台账不是旧 Inkling 数据

现场安全合同：RTX 4090、sm_89、24564 MiB；Xeon Silver 4216、约 62.46 GiB RAM、PCIe Gen3 x16（历史 pinned H2D 约 8.1 GB/s）；NVIDIA KMD 610.57.04，驱动支持 CUDA 13.3，实验编译工具 12.8。上述是台账值而非本次实时探测。

最新 CHANGELOG v3.0.528（12-28）：冻结 taskbench v2，55 题×5；生产标识 52f00d6 238/275、候选 main 37de801 235/275，差 −1.1 pp（95% CI −6.2,+3.6），每解决一题模型时间比 0.975 [0.896,1.067]。固定回放 0.9916 [0.9882,0.9945]。候选通过部署前门控，但是否部署由用户决定。前几条记载生产保持停止，不能假设当前进程仍运行或已恢复。硬件实验不得顺手换版本、动模型、改变当前生产状态。

v3.0.526：776 条录制请求×ABBA 形成 3104 请求，重复臂自比约 1%；真实 2062 轮 nsys 计时（只按 kernel 自身时长），下列可用于优先归因：

| 类别 | ms/轮 | SS 潜力研判 | SM-only 潜力 |
|---|---:|---|---|
| 稠密六位矩阵 | 2.15 | 依 INT8、FP16/FP32 指令实际占比 | 访存/计算混合 |
| 专家 | 1.77 | 量化 INT8 路径优先当不受 SS | 8 行时随字节增长，通常很小 |
| HC BF16/混合 | 1.46 | **重点测 HMMA FP32acc** | 有并行余量 |
| Attention/索引小内核 | 0.63 | MMA 可受益，但 60 次启动是主要约束 | 部分 wave 改善 |
| 输出头 | 0.45 | 先核实粗筛/精算指令 | 小 |
| 路由 | 0.30 | 40 次约 7.6 µs，发射吞吐非瓶颈 | 小 |
| GDN 递推 | 0.29 | 状态访问/依赖优先 | 小 |

上述合计 7.05 ms，不是完整 wall-clock 轮；不可以此直接计算实际 tok/s。若仅 HC 的 1.46 ms 全部能被 SS 2×，理想总 kernel 时间 6.32 ms，吞吐 +11.55%；若只有其 25% 可减半，总 kernel 6.8675 ms，吞吐 +2.66%。实际还要加 draft、scheduler、CPU、工具和固定开销，因此端到端低于这种假设上限。真实 f 由指令/shape profiling 确定。

### 4.2 已审计源码落点

路径均相对于 main 37de801：

| 文件/位置 | 观察 | 计划 |
|---|---|---|
| `crates/gpu/src/lib.rs` L92–187 | 已定义 MULTIPROCESSOR_COUNT=16、L2_CACHE_SIZE=38，Device::attribute 调 cuDeviceGetAttribute | 复用；不要再开发重复设备层 |
| `crates/gpu/src/sys.rs` L105 | CUDA driver API 已加载 cuDeviceGetAttribute | 无需换 CUDA runtime 或驱动 |
| `crates/kernels/src/qwen4.rs` L54–56、141–143、477–482、1289 | IDX_G=128，score/select 以 64 行 tile 和 128-SM wave 为依据；开关 ASTRAL_Q4_IDX_G 可选，非强制 | 保留 128 为默认，动态候选由实测定；不要简单替换为 130/132 |
| `crates/kernels-src/cu/gemv/mma.cuh` L6–38 | 手工 mma.sync s32.s8.s8.s32，int8 prefill | SS-only 负控制；关注 shape/带宽 |
| `crates/kernels-src/cu/gemv/iq_gemm.cuh` L6–25、249 起 | IQ 解码后 int8 Tensor GEMM、split-K、warp/SMEM 与融合 SWQ | 只在新瓶颈实证后重开旧优化 |
| `crates/kernels-src/cu/qwen4/attn_mma.cuh` L23、27、184、362、902 | m16n8k16.f32.f16.f16.f32；稀疏注意力与 MMA index score | SS 重点候选，不过访问与归约限制须量化 |
| `crates/kernels-src/cu/qwen4/index.cuh` L103–189 | 64 key tile、query 分组、按 grid 切分 | 分离 math tile 与 SM wave 目标 |
| `crates/kernels/src/qwen4.rs` L120、154、207 | IDX_MMA / ATTN_MMA / FAST_SMALL 路径及 opt-in 标志 | 核实实际生产有效环境变量；不能假定全开 |
| `crates/model/src/qwen4/session/prefill.rs` L114–151 | prefill_chunks / incremental prefill | 固定 chunk 做四臂；不与切块实验混杂 |
| `crates/model/src/qwen4/session/drafts.rs` L85–124 | MTP routed experts 量化为 NVFP4，QSA 状态，清除旧 graphs | 重新 capture；关注 verify 与回滚 |
| `crates/model/src/qwen4/session/state.rs` L66–114 | QSA/GDN/checkpoints、VMM 与 graph 归属 | 检查硬件 profile 与 graph cache identity；状态恢复门控 |
| `crates/api/src/qwen4engine/residency.rs` L524、691、1362 | park/restore 与 rows | host H2D、恢复峰值并非 SM 扩容能解决 |
| `crates/cli/src/qwen4_bench.rs` L9–23、117–212、414–451 | prefill/append/decode/propose/verify/commit 分阶段；已有位级 replay | 以现有 CLI/help 和测试协议为准，不构造不明参数 |

重要：源码已确认 IDX_G 的固定值，但不能把所有常量 128、256、128-byte cache line、launch_bounds 都当做硬编码 SM bug。只有依赖全设备并行度的 launch grid、持久 CTA 个数、工作窃取队列、workspace、occupancy 选择应按真实 attribute 调整。tile 宽度/threads/warp 算术应保留，并建立 128/130/132 的 mock 设备覆盖。动态拓扑不是改 `ArchProfile::Sm89`：计算能力仍 8.9。

### 4.3 去重规则（只复用，不另造实验平台）

- 12-28 已确定 verify L2 预读行上限 3 最好；4 慢约 1%，8 慢 3–4%。SM 解锁没增加 L2，不重跑完整 sweep；只有实测访存行为或执行瓶颈改变才复验。
- 专家尺度调整留出块误差只降 0.1–0.3% 为主，关闭；不因解锁重开训练/量化尺度。
- 草稿拒绝 76.5% 概率失配、16.8% 候选外、6.7% 64K 词表外。SM 不会改变算法的接受率；固定采样和模型下发生系统性变化应作为异常。
- prefill 切块 4096→2048/1024 行，停顿约 350→210/140 ms，但约 28K 新会话 TTFT +11%/+32%；保留 q4-pfsplit 分支，不在硬件臂混入。
- 第四批末层裁剪 200K 冷 prefill −1.4%，实际任务约 0.1%；合并回读无净收益，不重复。
- 台账已指出稠密、专家、HC 软件变体尝试后关闭；本专项新增硬件速率变量，**不是无理由重开旧 kernel**。先用同一个 binary 测 SS / SM 单因素。
- 任务评分使用新版 v2；v1 旧评分器曾误放 330 个错误变体中的 163 个，不能把历史通过数当作新基准。

## 5. 性能收益模型：把理论峰值变成可检验预测

令 f 为端到端关键路径时间中可受特定机制提升的比例，r 为该部分加速倍数；则 S=1/[(1−f)+f/r]。两机制同时启用，不能把百分比简单相加；若同一计算段都完全受益，计算吞吐上界为 2×132/128=2.0625×，并不代表整个模型上界。

| f | 单 REC r=130/128 | 双 REC r=132/128 | SS r=2 |
|---:|---:|---:|---:|
| 0.1 | +0.15% | +0.30% | +5.26% |
| 0.3 | +0.46% | +0.92% | +17.65% |
| 0.5 | +0.78% | +1.54% | +33.33% |
| 0.8 | +1.25% | +2.48% | +66.67% |
| 1.0 | +1.56% | +3.13% | +100% |

这是 Amdahl 情景，不是本机测量。局部 wave tail 效应可能使特定 kernel 增益或退化超过整体比例。功耗墙降低实际 SM clock 时，应同时看每 GHz 和未固定频率的现实指标。每 GHz 不抵消所有电压、温度、动态频率差异。

工程预期（仅供排期，不能写实测）：

| 场景 | 双 REC alone | SS alone：先验方向 | 主要反证 |
|---|---|---|---|
| 8K–200K 冷 prefill | 0–3% | 可能有几个百分点到两位数，取决于 HMMA 时间份额 | INT8 路径、DRAM |
| 单 session plain decode | 0–1% | 0–低个位数较合理，仍可为负 | weight/KV streaming、launch |
| MTP/DFlash2 verify | 0–3% | 优先 HC 与真实多行 QSA；不承诺倍数 | draft 拒绝、专家字节、固定开销 |
| 2/3 session mix | 0–3% | 看批量计算密度与 TTFT p95 | 争用显存与 host |
| 200K KV/QSA | 0–2% | 特定 MMA/score 可受益，全局由访存决定 | 未增加 L2/显存 |
| 任务级 wall time | 通常更低 | 必须经 taskbench v2 才能确认 | tool/网关和上下文复用 |

从台账已知模型长上下文以 QSA 稀疏注意力、GDN 状态、MoE、停放和 VMM 为主要组成。不要套 dense KV 公式直接虚构显存量；从实际 `memory.rs`/状态报告与记录中的容量获取每层字节、草稿 buffer、workspace、graph 与 hostpark 峰值。当前 hardware mod 不增加可用 VRAM。历史 3400 MiB 停放预留需要以当前运行身份重新确认，不自动扩大上下文或并发。

## 6. P0：不改变生产环境的只读诊断

以下命令是给用户或已授权研究代理参考，本次**一条未在目标主机执行**。应只在允许的非 root 账号、既有只读权限下运行；输出写到独立研究目录，不暴露 UUID/PDI/主板序列号到公开 Issue。若连日志目录都不希望写入，可以直接 stdout。

### 6.1 系统普通库存

```bash
# 读取现状，不变更驱动、模块、时钟和功耗；不要使用 sudo 自动升级权限
date -Is
uname -r
cat /proc/driver/nvidia/version
nvidia-smi -L
nvidia-smi --query-gpu=index,name,pci.bus_id,driver_version,memory.total,memory.used,temperature.gpu,power.draw,power.limit,clocks.sm,clocks.mem,pstate --format=csv
nvidia-smi -q -d MEMORY,PERFORMANCE,POWER,TEMPERATURE,CLOCK
lspci -nn | grep -i nvidia
cat /proc/cmdline
lsmod | grep -E 'nvidia|nouveau' || true
test -r /sys/firmware/efi/fw_platform_size && cat /sys/firmware/efi/fw_platform_size
# 已存在且有权限才读取，不安装任何软件
command -v mokutil >/dev/null && mokutil --sb-state
journalctl -k --since '24 hours ago' --no-pager | grep -Ei 'NVRM|Xid|AER' || true
```

先用 nvidia-smi 确认唯一 BDF，然后读 `readlink /sys/bus/pci/devices/<BDF>/driver` 和 `cat /sys/bus/pci/devices/<BDF>/power/runtime_status`；不要向 sysfs 写值。已有 `$LAB` 的 driver_guard 按当前 runbook 只读 check；禁止重建基线掩盖变更。

### 6.2 上游非 root inventory

在本地隔离源码目录固定上游 commit，先审计脚本（不安装驱动或第三方二进制），只运行其明确非特权路径：

```bash
python3 -B tools/diag-unlock.py --help
python3 -B tools/diag-unlock.py --inventory
```

源码 L8547、L8748 对 inventory 的定义为普通权限清单并提前返回；它能报告 family 与 advisories，**不能完整确定 TPC REC 数**。Windows 对应 `ssdiag ... --inventory`，只在已有可信工具的离线测试机，不能在 Linux 生产用 Wine 或借助内核驱动强行运行。

**关键审计发现**：Linux `Bar0.__init__` L2087–2133 即使普通诊断也以 `r+b` 打开 PCI resource0 并 mmap；因此“默认无显式写模式”仍不是最小权限/强制只读映射。生产范围内不执行它；如果另获 root/隔离窗口批准，才可由操作者在核对 pinned 源码后按只读输出路径获取 TPC/FEAT/L2 状态，绝不启用授权扩大或自动修复。访问 BAR0 失败直接记录 BLOCKED，不能绕过内核保护。普通 nvidia-smi 也可能唤醒低功耗 GPU；这里的只读是无配置变更，非保证零功耗扰动。

**禁止的模式（不是本文操作指令）**：`--fuserows`（帮助明确 WRITE MODE，命令读取 fuse 往往写地址/控制寄存器，默认还涉及 RIR debug）、`--reapply`、`--ovr-race`、`--target-offset/--value`、`--bar1-scan-write`、`--force-diag`（可终止 holders、服务、容器并解绑驱动）。禁止调整 iomem、Secure Boot、模块加载/黑名单、ACPI、BAR aperture。UEFI replay 即便没有解锁 payload 也可能 detach/reset，不是只读。

### 6.3 CUDA driver 属性库存（无 kernel，不建 context）

如果既有 Python 3 和真实 libcuda.so.1 可用，可在隔离前台进程调用 driver API 获取属性（初始化驱动可能唤醒卡；需在合适的空闲时段运行）。不需要 torch、CUDA runtime、root 或安装包。

```python
import ctypes as C
import json
lib = C.CDLL("libcuda.so.1")
def ok(rc):
    if rc != 0:
        raise RuntimeError(f"CUDA driver error {rc}")
def value(fn, *args):
    x = C.c_int()
    ok(fn(C.byref(x), *args))
    return x.value
ok(lib.cuInit(0))
count = value(lib.cuDeviceGetCount)
attrs = {"sm_count":16, "l2_bytes":38, "warp_size":10,
         "memory_bus_bits":37, "cc_major":75, "cc_minor":76,
         "max_shared_per_sm":81, "max_regs_per_sm":82}
for i in range(count):
    d = value(lib.cuDeviceGet, i)
    name = C.create_string_buffer(128)
    ok(lib.cuDeviceGetName(name, len(name), d))
    result = {"ordinal":i, "name":name.value.decode()}
    for key, attr in attrs.items():
        x = C.c_int()
        rc = lib.cuDeviceGetAttribute(C.byref(x), attr, d)
        result[key] = x.value if rc == 0 else {"cuda_error":rc}
    print(json.dumps(result))
```

同一物理 GPU 的对应以 BDF/UUID 在私有日志确定，CUDA_VISIBLE_DEVICES 可能重映射 ordinal。属性只能验证驱动视图，不能证明全部物理 SM 算对。stock 预期 128 SM、72×1024²=75497472 bytes L2（若驱动报告不同则记录并核实，不修改）。

## 7. 实验设计（未获硬件变更授权，不执行）

遵守 ledger/AGENTS.md：不动驱动；安装/构建前后 guard；不改时钟/功耗；生产停启需授权、空闲 120 s；旧 lab_window.sh 不适配当前 Qwen4 /ready，不能套用。单卡时，任何启动级硬件实验都会影响目标机器，所以即使目前服务停止也不表示获准。首选另外一张卡/备机（并记录 die、主板、driver 差异）；若只有生产卡，硬件阶段全部 BLOCKED，等用户明确允许独立维护窗口/配置恢复方式。外部实测用固定钟不违反他们合同，但本机禁止这样做；按未经改变的 stock power/clock 记录匹配区间，严格 fixed-clock 对照只能在另外获批的非生产测试机完成。

### 7.1 因子设计

| 臂 | 状态 | 差异 | 可归因 |
|---|---|---|---|
| A | stock SS、128 SM | 基线 | 原厂 |
| B | SS 开、128 SM | 仅 SS | B/A |
| C | stock SS、130/132 SM | 仅 OVR（若独立状态可证） | C/A |
| D | SS 开、130/132 SM | 两者 | D/B（SM）、D/A（联合） |

实际 UEFI/Ovr 路径可能同时打开 SS，无法安全独立构造 C。若 C 不可得，标 NOT_RUN，不尝试逆向强行关 SS；只做 A/B/D，分别比较 B/A、D/B。对 0/1/2 REC 每种卡只研究实际保护位已知的合法候选。禁止尝试 DEF、OPT 或整 GPC。

| 阶段 | 内容、样本 | 产出和 gate |
|---|---|---|
| H00 | 快照、驱动 guard、属性、现有服务身份、已存日志 | 无现场变化；记录日志脱敏 |
| H01 | 离线阅读 pinned 源码；GPU 属性 mock 128/130/132；CLI 语义；原始资产 hash | 不接触 GPU；安全审查 |
| H02 | 隔离机 raw MMA 每种精度 input/accum，FP32/INT/DP4A、copy、shared memory；实际 SASS | B/A，读回和 per-SM 正确性齐全 |
| H03 | 隔离机候选 REC，先一个切口；只有检查通过再评估第二个 | topology/CUDA/GR 一致；无 Xid；不重试挂死路径 |
| H04 | 现有 Astral selftest 与 Kernel bench，真实 shape | 正确性先于时间；固定 binary 和 toggles |
| H05 | Qwen4 分阶段与固定回放 | 8/32/100/200K；3/5/8 等实际 verify 行数从记录选；冷/热分别 |
| H06 | 真实 taskbench v2 与 HTTP 客户端、多 session 压力 | 55×5；按题配对 CI |
| H07 | 24h 快速 soak、72h 扩展 soak、三次独立冷启动验证 | 强制回到 stock 并再次对照 |
| H08 | 结案，只提交研究结果给用户 | 未经再次授权，不部署硬件解锁 |

### 7.2 微基准真实 shape 矩阵

从已有 nsight/bench 记录提取 M,N,K 和实际 kernel name、量化布局、stride、数据类型、accumulator、split-K，形成 `shapes.jsonl`。不凭空造 Qwen4 hidden dims。边界 shape 覆盖 1、2、4、8、16、32、64、128、256、512 token 行，以及生产实际 4096 prefill 上限；对 SM-only 增加 grid=128/130/132 单 wave、2 waves 和 LCM 对照（128、130、132 的 LCM=274560；太大时分别做 128/130 pair LCM8320 或 128/132 pair LCM4224，或固定每 SM block 采样消除尾 wave）。用可复现实数和整数 input，固定 seeds。

- SS 纯指令：FP16/FP32acc、BF16、TF32、FP8 与各自原厂 full-rate 控制，取 raw throughput 和 result hash；库版 cuBLASLt 另表，不混用。
- GGUF q6/iq 专家：M=1/2/4/8/16 与真实 prefill shape；报告 INT8 MMA/SIMT/反量化、有效 bytes 和 occupancy。
- HC：真实 BF16 混合投影，检查 SASS 中 HMMA accumulator；必要时采用独立离线 shape autotune。
- QSA：8/32/100/200K 的 index score、keep/top-k、sparse attention、merge；MMA opt-in 和默认路径独立比对。
- DP4A、SIMT、GDDR6X/DRAM copy、PCIe H2D/D2H、L2 pointer chase：未预期增长的负控制。4090 实际为 GDDR6X。
- 对照现有 `qwen4_bench` 各 phase 的 wall ms；propose、verify 与 commit 分开，不将草稿 token 计入最终 token/s。
- 多 session：1、2（主+子）、3（主+2 子，容量准入允许才测），同请求到达计划、固定 prefix hit/miss、park/restore 测延迟和峰值。OOM 不强行追加显存或扩大工作集。

### 7.3 测量纪律

每种配置至少三轮独立 boot（硬件臂）或三轮进程重复（软件臂），每个短 shape warmup 后 30 次，随机或 ABBA 顺序；不要把同次 boot 内多个请求当成独立硬件样本。锁定模型与量化 checksum、engine commit、binary SHA256、命令/环境、驱动/GSP、GPU BDF/UUID、请求 corpus、seed、采样、构建参数、graph 节点/策略、prefix/park 状态、频率、温度、功耗、boot_id。每轮以 GPU event 与端到端 wall 分别报告；平均仅辅助，主用中位与 p95，按请求/题/boot 分层 bootstrap 95% CI。

当前 ncu RmProfilingAdminOnly=1，不能改 module option 或权限；按已有合同先用 nsys、CUDA events、`ptxas -v` 与离线 cuobjdump/nvdisasm。L2 hit、DRAM 实读、warp stall 未获权限标未采，不能靠估算伪造 counter。监测器自身可能改变时序；性能主实验不挂 profiler，nsys 窗口独立（台账曾记录采集附近 double free，原因未定论）。

显存预算使用实际 snapshots：每臂峰值 VRAM、主会话与 draft、workspace、VMM committed/reserved、host RSS、恢复峰值。若与 A 不同先解释 allocation 差异；不允许借解锁变更 GSQ-RCO 版本或量化等级。

## 8. 数值正确性与故障门控（高于性能）

### 8.1 设备/每 SM 级

1. 拓扑三证：已授权的独立只读 register snapshot、驱动属性、实际 PTX %smid/%nsmid kernel。三者的数量语义需区别（SMID 可能不连续，nsmid 不必等于 active）；报告实际 unique IDs、每 ID 样本量和缺失 ID，不假定严格 0..N-1。
2. 再测整数加乘、位运算、FMA、shared memory、warp shuffle、barrier、atomic、L1/L2/DRAM memcpy、FP16/BF16/TF32/FP8 MMA；以 CPU 精确整数/FMA 或可信 stock GPU 为参考。以 grid-stride 或大量 CTA 覆盖所有 active SM，对每个 smid 聚合错误和校验值；不因 GPU 总体通过就掩盖某 SM 的问题。
3. 定向 pattern：全零、全一、walking bits、极值、次正规数/NaN Inf 按明确定义、交替棋盘、prng，测短和长序列、不同 block size/occupancy/温度状态。精确整数/字节错误容忍度 0；同实现同运算顺序的 FP 结果要求位级相同，对允许不同归约顺序另用固定参考误差门槛。任一异常、NaN 意外、Xid、丢设备、timeout 都停止。
4. 不能以十分钟和零错误证明无静默数据损坏。长稳至少 24h、目标 72h，涵盖中断/空闲到满载/峰值温度/真实模型，每次 boot 重验。无 ECC 保障不能自动识别所有错误。

### 8.2 引擎级

- 复用现有 selftest、llama.cpp golden / bench/llamacpp_compare/ 中的 teacher-forced、logit_compare、near_top_diff、paired_stats；另保留当前 stock binary 的参考输出。
- 同 binary、同固定输入 token、相同 batch/launch 分组、确定采样、model state 初始化、same graph/no-graph 情况下，若硬件只改变速率且运算顺序未变，期望逐位输出一致。验证中间层、最终 logits、选中 experts、QSA top-k、KV 和 GDN 状态、draft 接受/回滚、prefix checkpoint、park restore。
- 若拓扑变化导致并行 reduction 顺序变化，先定位第一处差异，对照 stock 的不同 batch 已知差异。冻结已有 num-2/num-3、KL/NLL 和近 top-margin 判据，不把 Inkling 历史 KL=0.0018 当作 Qwen4 当前门槛。若现有合同无该 shape 阈值，在看 B/D 前用 stock 重复与独立高精度参考预注册；无可解释误差界即 BLOCKED。
- Teacher-forced 逐位置比较跨 8/32/100/200K，尤其 context 边界、chunk 边界、MTP/DFlash2 分支 commit/拒绝。每个独立 seed 验证原始 token/hash，无猜测性“同样看起来正常”。
- 随机采样语义：锁定分布并验证采样概率与条件；并发混批可引入末位差异（台账已有先例），不要用跨 launch 拓扑的逐 token 一致性误判；但同一确定回放出现新差异必须停止调查。
- 真实 taskbench v2：55 道×5，按题分层 bootstrap；保留错误、超时、输出 token、工具调用、任务墙钟。建议事前非劣效界 −2 pp（需批准、可能样本量不足）；若 CI 不能排除差于界，标证据不足，不谎称质量通过。对 critical JSON/tool-call/数据迁移等独立阻断，而不是总体均值掩盖错误。原始 baseline 238/275 是历史锚，不替代同 boot 同量化的新 A。

### 8.3 性能成功标准（预先冻结后用）

在所有质量、稳定门通过前性能一律无效。建议：B/A 真实固定回放模型时间至少 −3%，95% CI 完全小于 1；若仅局部 kernel 提升但实际任务无差异，降级研究成果不部署。D/B 的 SM-only 最大理论全计算 +1.56/3.13%，环境噪声约 1%；设配对整体时间下降至少 1%、CI 排除零为研究 PASS，达不到为 NO_BENEFIT。若更快但 taskbench 非劣效不确定、p95 ITL/TTFT 恶化超过预注册 5%、能耗/任务增加超过 5% 或任何新 Xid/数值错误，拒绝日用。指标选择为本方案建议，并非既有台账批准值；如已有更严合同，按更严者。

## 9. 回滚与安全风险

| 风险 | 后果 | 控制 |
|---|---|---|
| 未真正验证的新 SM | silent corruption、错误代码/JSON、KV 状态错 | 全 SM 执行与端到端差分，零精确错误 |
| 驱动 probe race | CUDA/GR 拓扑不同步、Xid 109、Code 43、整机卡死 | 仅隔离机、一次失败终止、禁止盲重试 |
| 早启动的安全边界绕过 | Secure Boot 信任链、PLM 打开后的攻击面增加 | 不降低生产安全；不让测试系统获生产密钥/模型服务凭据 |
| 热/功耗/VRM | 同功耗降频、温度/热点抬高、老化 | 原厂配置、传感器监测；超出板卡额定/stock 稳态包络即停止 |
| RTD3/FLR/休眠/重启 | 状态丢失或不一致 | 实验前后检测；禁止生产自动重放 |
| 单卡远程服务器失联 | 无 SSH、无法恢复服务 | 现场人员/独立 BMC 或备用机，无可靠冷断电恢复即 BLOCKED |
| BIOS/驱动/GRUB 被改 | 既有安全合同失效 | 一律不改；guard 差异立即停止 |
| BAR1/VRAM 写探针、fuse 命令 | 局部数据被覆盖、固件无响应 | 本方案禁止 |
| 质保 | 厂商可能不支持改动导致的故障 | 未核实本卡具体条款；不要据此承诺保修 |

回滚分层：P0 仅产生诊断输出，无硬件配置需要恢复。隔离阶段的 OVR、SS 是易失寄存器状态，不能信赖普通 reboot、driver reset 或 FLR 一定清除；上游对部分路径报告完全断电后回 stock。实际恢复要由现场操作者按已批准的停机流程完成，移除实验启动介质，正常冷启动原厂系统并复核属性（128 SM、原 L2、原驱动）、driver_guard、GPU health、Xid、已存的 stock baseline、模型 checksum 与真实 /ready（若原本获准恢复）。本文不提供生产 stop/start 或 reboot 指令。

禁止使用模块重载、修改启动参数、重刷 VBIOS 或覆盖驱动作为自动修复；如 stock 无法恢复或发生 Xid，隔离机器并通知用户，由硬件维护人员排查。一旦涉及生产，必须先由用户授权实际的恢复计划，尤其台账记录生产此前停止，不可擅自启动。

## 10. 独立离线改造方案：不依赖解锁成功也有价值

新增研究分支建议（本次不创建）：`lab/hw-profile`，默认关闭实验开关。

- **HardwareProfile**：基于已有 Device::attribute 采集 sm_count、L2 bytes、CC、memory bus width、per-SM resources、UUID/driver identity；缺值 fail closed，日志与 trace 输出可比较；不得推断 SS 状态、不得假装解锁。
- **GeometryPolicy**：对 IDX_G 使用两个维度：score tile 64 的对齐量 + top-k wave 目标；枚举 64/128/192 等合法 group 与 RV 128/130/132 SM 下真实 tile 分布，而非修改为不可整除 64 的 130。若不改变 kernel 契约的独立 task grid，候选按实际 SM×resident CTA 推导；默认保留 stock。
- **Profile cache key**：模型 hash、engine commit、driver、device UUID、CC/SM/L2、精度、shape、graph identity；不同硬件状态不要共享 autotune 结果，未知态回到静态默认。SS 速率若不能可靠只读判定，不按“UNLOCKED”字符串配置生产，只用隔离 bench 标识。
- **A/B harness**：已有 qwen4_bench/固定录制任务/paired_stats，不另写一套 HTTP server；只增加 hw_profile 和原始 metric 记录。将硬件变更与 kernel autotune 分两轮，以 single-variable 原则归因。
- **精度 kernel registry**：读 SASS 分类 HMMA/QMMA/IMMA/DP4A、storage vs compute；不要为了使用 SS 把低位 GGUF 转 BF16，显存不够且会引入质量/带宽变量；如果以后考虑 FP8 activation 属新量化专项，独立对照。
- **长上下文方向**：若未来真出现 L2 扩展证据，才解冻 cache residency experiments：48/64/72/80/96/112 MiB 热工作集、cold vs hot、并发 QSA index，pointer chase/clock latency 分段、STREAM bandwidth、kernel miss counters；结合 200K 实测，不承诺可移植性。

参考 autotune 工作 Harry-Chen/unlocked-ada-gemm：其价值是证明库的静态 LUT 可能根据出厂限速选错 tile。Astral 是手写 CUDA，不可直接复制 cuBLASLt 推荐 tile；借鉴按 shape 实测候选、分离首层启动/热态、保留性能与数值证据。

## 11. 执行任务与验收交付

避免撞现有任务 ID，以下使用临时 HWU-00… 编号；正式入 ledger 由用户或维护者按 docs/07_tasks.md 分配。本次状态均 NOT_RUN 或 DEFERRED/BLOCKED。

| ID | 优先 | 所需资源 | 交付 | 状态 |
|---|---|---|---|---|
| HWU-00 | P0 | CPU、现有只读权限 | 源提交、库存、风险审批清单 | NOT_RUN（方案已完成） |
| HWU-01 | P0 | CPU | 静态 SM 常量审计与 mock tests；属性复用 | NOT_RUN |
| HWU-02 | P1 | 独立可用 Ada 测试机 | SS-only raw MMA 与原厂控制组 | BLOCKED：硬件窗口/权限 |
| HWU-03 | P1 | 同测试机 | Qwen4 shape 分类、同 binary 相位对照 | BLOCKED |
| HWU-04 | P2 | 隔离支持的 AD102 + 现场恢复 | REC 资格、执行证据、短稳定 | BLOCKED |
| HWU-05 | P2 | 同上 | 200K、真实任务、并发、72h | BLOCKED |
| HWU-06 | P3 | CPU | L2 进展与负证据维护、BAR1 适用性观察 | DEFERRED |

阶段门：HWU-00 没有可靠身份/备用恢复 → 不做 HWU-02/04；SS 没有 raw rate 增益或 LLM 未有收益 → 不做 kernel 重写；无 REC → HWU-04 NO_BENEFIT；任何精确性失败 → FAIL，禁止通过调整容差或减少样本洗掉。每项最多两次有证据的修正尝试（挂死/安全风险不重试）。每次记录命令、输入、原始输出、统计脚本、sha256、结论、回滚验证。台账现有 corpus 规则需要来源清单与回执同步复核。

建议机器预算：P0 与静态审计约半天；SS-only microbench 一次独占窗口约 1–2 小时，真实 shape 与回放约 2–4 小时，taskbench 55×5 按现有实测耗时单独排期；OVR 和长稳额外安排隔离机器，至少 24–72 小时。不能因研究需要固定排期而占用生产。若无第二张卡或测试机，先交付 P0/离线适配及外部证据跟踪，硬件不实施。

## 12. 来源索引（可复核）

上游快照链接均锁定 2b2b841c，路径及关键段：

- [U1 上游 README.en.md](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/README.en.md)
- [U2 gate inventory](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/gate-inventory.md) §0–1；偏旧，OVR 以 U4 为准。
- [U3 Issue #237](https://github.com/physicsdolphin/nv-uefi-unlocker/issues/237)；[4090 128→130 评论](https://github.com/physicsdolphin/nv-uefi-unlocker/issues/237#issuecomment-8158901444)；[AD104 Linux 评论](https://github.com/physicsdolphin/nv-uefi-unlocker/issues/237#issuecomment-8157925166)。
- [U4 cmp-fuse-shadow §13](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/cmp-fuse-shadow.md#13)；特别是约 L1087–1210。
- [U5 单切口 AD103 Linux/Win 执行归档](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/evidence/ad103-4080-ovr-race-1228/README.md)
- [U6 RTX 4090 128→130 归档](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/evidence/issue237-2684-4090-ovr-gpc1-1228/README.md)
- [U7 4080 双 REC](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/evidence/d358-2704-4080-ovr-2cut-1228/README.md)
- [U8 AD104 Linux](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/evidence/issue237-2786-ad104-linux-ovr-1228/README.md)
- [U9 8×4090 fuserows](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/evidence/8x4090-fuserows/README.md)
- [U10 Python CLI 源码](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/tools/diag-unlock.py#L8418)；[BAR0 mapping](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/tools/diag-unlock.py#L2087)；[OVR plan](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/tools/diag-unlock.py#L7447)
- [U11 OVR mock tests](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/tools/tests/test_diag_unlock_ovr.py)
- [U12 理论速率与限制](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/theoretical-uplift.en.md)；[Issue #80](https://github.com/physicsdolphin/nv-uefi-unlocker/issues/80)；[D#175](https://github.com/physicsdolphin/nv-uefi-unlocker/discussions/175)
- [U13 L2/OPT 负证据 #342](https://github.com/physicsdolphin/nv-uefi-unlocker/issues/342)
- [U14 GSP compatibility](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/gsp-compatibility.en.md)；[FAQ](https://github.com/physicsdolphin/nv-uefi-unlocker/blob/2b2b841c688713f01b1bf436f4b4a49596ae91d3/docs/faq.en.md)；[rc5 release](https://github.com/physicsdolphin/nv-uefi-unlocker/releases/tag/v2.3.0-rc5)
- [E1 GPU 属性](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/gpu/src/lib.rs#L92-L187)
- [E2 Qwen4 IDX_G](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/qwen4.rs#L54-L56)
- [E3 INT8 MMA](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/gemv/mma.cuh#L6-L38)
- [E4 QSA MMA](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels-src/cu/qwen4/attn_mma.cuh)
- [E5 Phase bench](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/cli/src/qwen4_bench.rs)
- [L1 ledger AGENTS 合同](https://github.com/lkyprogramer/CodexGame/blob/4090-report/ledger/AGENTS.md)
- [L2 现场与安全](https://github.com/lkyprogramer/CodexGame/blob/4090-report/ledger/docs/02_site_and_safety.md)
- [L3 CHANGELOG v3.0.528 / .526](https://github.com/lkyprogramer/CodexGame/blob/4090-report/ledger/CHANGELOG.md)
- [L4 12-28 分项计时/固定回放/预读](https://github.com/lkyprogramer/CodexGame/blob/4090-report/ledger/tools/q4/results/q4_plan1228_a_20261228/README.md)
- [L5 v2 taskbench](https://github.com/lkyprogramer/CodexGame/blob/4090-report/ledger/tools/q4/results/q4_taskbench_v2_20261228/README.md)
- [M1 VideoCardz 原始新闻](https://videocardz.com/newz/modders-successfully-unlock-disabled-cuda-cores-on-nvidia-geforce-rtx-40-gpus)（用于追溯新闻，技术结论以上游归档优先）
- [M2 Ada Tuning Guide](https://docs.nvidia.com/cuda/ada-tuning-guide/index.html)（上游引用的架构参考）
- [M3 Harry Chen autotune blog](https://harrychen.xyz/2026/11/17/unlocked-rtx-4090-gemm-perf/) / [代码](https://github.com/Harry-Chen/unlocked-ada-gemm)（数值通过 U12 外部证据摘要交叉分析；本次未独立逐文件审计该第三方仓库）

## 13. 最终结论

真正值得你关注的是 **SS 恢复 FP32-accumulate Tensor issue-rate 与手写 CUDA kernel 的实际指令/访存瓶颈匹配**，其次才是额外 SM。你的引擎目前已经把细小收益压到 0.1–1% 的量级，所以即使一项独立硬件提升最终只有 1–3%，也有研究价值。然而单张生产 4090 的机会成本和静默数据损坏风险远大于普通 kernel patch。只读库存、离线 HW profile 和现有 shape 归因现在即可排期；没有隔离机器和明确授权，SS/OVR 写入一律不做；L2 只跟踪。待实际数据出现后再重新估计收益，不能以新闻、拓扑识别或单个 GEMM 作为生产使用依据。
