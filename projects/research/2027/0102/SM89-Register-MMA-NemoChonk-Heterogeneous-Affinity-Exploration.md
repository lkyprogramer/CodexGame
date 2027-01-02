# SM89 直接寄存器 MoE MMA 与 NemoChonk 异构线程池调度：独立后续探索方案

> 版本 v1.0 · 2027-01-02（北京时间）  
> 对象：Astral / inkling-4090-engine，RTX 4090 SM89 24 GiB，Xeon Silver 4216（16C/32T，62.46 GiB 可用内存，既有 PCIe Gen3×16 pinned H2D 实测约 8.1 GB/s）  
> 范围：llama.cpp #36297 与 #36505，源码级独立审计 + 当前台账反查 + 可执行实验任务票。所有新实验均为 **NOT_RUN**。不改生产、不改默认权重、不自动提交或部署。  
> 与上一份《NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md》互补；不是重新制定主线计划。

## 1. 核心结论与执行顺序

| 优先级 | 探索内容 | 面向哪条线 | 启动条件 | 实施建议 |
|---|---|---|---|---|
| P0 | CPU 工作角色隔离、真实 cpuset/NUMA 探测、线程池生命周期、GPU 事件和传输归因 | NemoChonk NC-00/03/05 | 可立即准备只读工具、单元测试；GPU 测试须进入已批准隔离窗口 | 并入已有异构里程碑，不开独立重构 |
| P1 | 显式 prefill / decode / verify / mixed 工作分类，避免误用大批处理 CPU 池 | NemoChonk NC-05/06 | 已有真实 CPU 冷专家或独立 draft CPU 工作 | 记录/回放优先；确有争用再改变池 |
| P2 | 直接寄存器装填 packed 低比特 MoE 权重，保留当前计算/舍入 | Qwen4 Q4_K prefill、未来 NemoChonk 冷热混合专家 | 发现现有 eligible kernel 占比够大，或新模型进入稳定 profiling 阶段 | 先 Q4_K 单 kernel 可逆消融，再独立调查 IQ 格式 |

**最重要的区别：** #36297 是矩阵乘内的持久工作块和流水加载，不是 L3 已否决的跨层 persistent megakernel；#36505 是 CPU 工作职责与线程绑定，不是批量化 GPU 执行。两项都不是直接提升当前 Qwen4 单 token decode 的通用补丁。

Qwen4 主线目前质量与长上下文优先，v3.0.562 的 Z10 并未成为默认。不要为测试 Q4_K 而换掉现用 GSQ-RCO IQ3_S 混合专家或回滚已完成的 L3；NemoChonk 做单会话 131,072 / 204,800 总窗口时，以准确路由、量化质量及实际任务完成率为先。现有 NemoChonk 路由专家以 IQ2/IQ3 混合为主，#36297 的 Q4_K/Q5_K kernel 对其直接覆盖为零。

建议先做 **RA-00、HA-00、HA-01 的只读基线工具与测试**；后续 RA-01/02、HA-02/03/04 只在门槛达成且窗口授权后执行。新代码为 opt-in，默认始终落在旧路径。任何变更均按本文件末尾的退出条件收口。

## 2. 证据版本与当前引擎基线

### 2.1 固定版本

| 数据 | 固定引用 | 状态 |
|---|---|---|
| 上游寄存器 MoE MMQ | [llama.cpp PR #36297](https://github.com/ggml-org/llama.cpp/pull/36297) / [merge afa3a906](https://github.com/ggml-org/llama.cpp/commit/afa3a90647ee245c255bbe3df90f24abf67a9c5d) | 2027-01-01 16:05 UTC 合并 |
| 上游 CPU 线程池 | [llama.cpp PR #36505](https://github.com/ggml-org/llama.cpp/pull/36505) / [head 94f47ac](https://github.com/ggml-org/llama.cpp/commit/94f47ac07ee3d72ceb38f14f5371c81eb9101931) | 仍 open，不等同主分支修复 |
| Astral 当前主分支 | [7e6a0ec](https://github.com/lkyprogramer/inkling-4090-engine/commit/7e6a0ecfd467047bee36a5e39761ad42e181a201) | 源码基线，未部署 |
| 用户台账 | [f8c5f347 v3.0.563](https://github.com/lkyprogramer/CodexGame/commit/f8c5f3479e96fdee00cf5af91e028970e8213f35) | 18 PR 归档，5 收 13 拒 |
| NemoChonk 目标量化 | [ISTA GGUF e914438](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137) | 3 BPW IQ3_XXS 主选，2.75 BPW IQ2_S 备选 |
| 异构直接参考 | [fast-local-nemochunk 72b5c5d](https://github.com/mtanski/fast-local-nemochunk/tree/72b5c5d90010beac4921d4d66655f274086533ff)、[nimblechonk 7c01a6d](https://github.com/hamb1y/nimblechonk/tree/7c01a6dd26fd4a54446f6de153fadff290ced216) | 已在前份文档完成独立审计 |

本轮复用上述固定证据，不声称主机正在运行该提交；正式实验开跑时需记录实际 binary SHA、配置 SHA、模型 hash、硬件/驱动状态。对照应使用同一旧构建的 A/B 执行切换，而非历史跑分与新构建拼接。上游 llama.cpp 为 MIT；若实际复制代码，保留许可与归属，优先按本地数值契约做独立小实现。其他仓库许可另行审核，不引入 Hamb 非标准许可内容。

### 2.2 当前已知实验与禁止重复事项

| 已有证据 | 含义 |
|---|---|
| [v563 PR 回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/README.md) | 1083/1083 自检，gemv213、qwen4 125 个内核机器码未变，现用/Z10 各 4 组 102/102 输出一致；无新加速、未部署。 |
| 同回执 #100 | Q4_K prefill 激活求和改从 shared 内存读，100,620 token TTFT 比 0.9991 / 0.9946，均值 0.997，未满足 ≤0.995。 |
| 同回执 #108 | Q4_K decode 改写每 token 比 1.0081/1.0077，变慢。不要把 #36297 与之混在一起重跑。 |
| [v558 QX5](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_q4k_kernels_20261231/README.md) | 选 Z10 多 1.99 GiB；Q4_K 只在14层的 down 上使用；同形状 1024×2048、2200 行：IQ3_S 89µs / IQ4_XS 118µs / Q4_K 167µs。GPU 自检1084/1084，Q4_K 56项。不能把微基准时间按层数直接累加为长 prompt 收益。 |
| [v562 任务回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_mx_tasks_20270101/README.md) | Z10 真任务质量改善的判定取保守边界；仍保留现用专家；历史 high 与用户默认 xhigh 不可混算。 |
| L3 既有结论 | 约 994 kernels/步、5ms decode，约 0.7ms 空隙；持久网格屏障不优于依赖 graph 切换或仅少量改善，低于 10% 门槛。禁止重启跨层 megakernel。 |
| 旧异构 P2 / P23/24 / KVRES | 缓存容量、hit rate 或 H2D 字节减少不足以证明 end-to-end 加速；需重测当前新模型和 PCIe 等待。 |

## 3. #36297：直接寄存器 MoE MMA 到底做了什么

### 3.1 旧路径与新路径

```text
传统低比特 tiled MMQ:
   VRAM packed A --> shared packed/dequant A --> lane register fragment
   VRAM/quantized B --> shared B --> lane fragment
   MMA + accum --> scatter output

上游新路径:
   VRAM packed A --> lane registers (按 MMA fragment 顺序)
          下一 K block raw load / unpack 与当前 MMA 交叠
   B + scale/必要元数据 --> shared --> lane registers
   一个持久 CTA/SM 在同一个 kernel 内循环处理专家 tiles
   MMA + accum --> scatter/GLU
```

同一专家仅少量 token 的 MoE 矩阵乘，小 N 会让常规大 tile 带来空算与 shared 权重搬运的固定成本。新算法核心不是更低 weight bits，而是减少 A 的 shared 读写与多余列；使用 standard ggml packed 布局，不需要创建另一套完整权重副本。正因全量权重格式不变，概念上可用同等模型参数比较；但算术顺序和舍入会不会改变仍须单独验证。

上游出处（64列×128行×K256 tile、256线程/8 warp；具体变体看模板）：
- [mmq-moe.cu L38–95](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cu#L38-L95)：lane 对 packed 权重装载及量化 scale/min 解码。
- [L116–125](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cu#L116-L125)、[L179–261](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cu#L179-L261)、[L337–348](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cu#L337-L348)：shared 激活、流水执行、tile 循环及 dispatch。
- [mmq-moe.cuh L8–16](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cuh#L8-L16)：J64、256 threads 的模板参数。
- [cp-async.cuh L72–83](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/cp-async.cuh#L72-L83)：bulk prefetch L2 等较新硬件优化在 SM89 条件下为 no-op；不能当成 4090 的收益来源。
- [gemm 测试 L2476–2487](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/tests/test-backend-ops/gemm.cpp#L2476-L2487)：K256 fallback、K512/768、skip_all、BF16 等。不是长上下文 xhigh 工具调用质量测试。

### 3.2 Ada 的真实 dispatch 边界

[判定源码 L372–417](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cu#L372-L417)、[上层 mmq.cu L260–268](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq.cu#L260-L268)。

必须满足必要的 tensor type/layout、对齐、stride、ids 和融合条件。具体：Q4_K/Q5_K；K≥512 且可被256整除、输出宽度可被128整除；contiguous 及16B地址条件、ne[3]=1；token数 >24；不走不兼容的 x_scale 融合。离散 Ada 对每专家平均 routed assignments 的限制：
- Q4_K：平均 ≥2；Q5_K：平均 ≥6；上限 ≤512。
- Qwen4 E=256/k=8 时平均为 T/32：因此 Q4_K 实际 T≥64，Q5_K T≥192；短 prefill 或单 token decode 不走这条路径。即使 T=64 或更大，真实路由不均匀、shape 和具体资源使用仍影响性能。
- 当前 verify width 1/4/8（以及约束内 merged verify）远小于此必要门槛。不能用上游 prefill 跑分承诺 spec decode 提升。
- NemoChonk E512/top10，理论平均 T×10/512。若将来存在合适的 Q4_K 专家，Q4_K 的平均门槛须 T≥103；Q5_K T≥308。现用 IQ3_XXS 发布的实际 routed banks 不满足类型门槛，故直接覆盖为零。形状和 MoE 数值核也需重新核对，不能只改枚举。

### 3.3 作者性能数据，绝不外推成用户跑分

Qwen3.6-35B-A3B Q4_K_S（256专家、top8、全部专家 Q4_K），llama-bench F32 activations、FA开、三次交错中位数，prompt512/4096；4090 驱动595.112.07。源：[PR #36297 benchmark](https://github.com/ggml-org/llama.cpp/pull/36297)。

| ubatch | RTX4090 原→新 tok/s | 吞吐变化 | 相应耗时下降 |
|---:|---:|---:|---:|
|32|2611→2610|0.0%|约0%|
|64|3744→3733|−0.3%|−0.29%|
|128|5046→5129|+1.7%|1.62%|
|256|7617→8273|+8.6%|7.93%|
|512|11223→12062|+7.5%|6.96%|
|1024|14112→15386|+9.0%|8.28%|
|2048|15730→16667|+6.0%|5.62%|
|4096|13825→14678|+6.2%|5.81%|
|tg128|280→280|0.0%|0%|

**更直接的同模型证据：** 作者还测试 Qwen4-35B-A3B UD-Q4_K_M GGUF，专家比例35% Q4_K、45% Q5_K、11% IQ4_XS、9% Q6_K。在 4090 的 ubatch512/1024 prefill 提升 5.1–6.0%。这份权重的 Q4_K/Q5_K 覆盖远高于本地 Z10 的14个 down，也不是现用 @3，不能把它作为本地预期。作者还测试 Granite 等形状，Ada 的变化因 ubatch 和专家尺寸差异显著。没有 200K 真实会话、Qwen4 的 DSA/QSA、GDN、PLE、Swift overlay 或真实工具调用结果；既不能把 9% 乘给本地 TTFT，也不能直接把其作为单 kernel 加速率。

## 4. 本地源码迁移设计及数值边界（关键）

### 4.1 现有权重/计算路径

[本地 iq_gemm.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemm.cuh)：
- L10–22 已有双 stage、cp.async 激活、raw weights 预读优化；不是从零引入流水。L41–59 为 sa/sb/ssc/sraw 共享数组。
- L265–275 的 Q4_K decode stage 仍从 sraw 读取原始量化块，解出 scale/min 与两组32权重放至 sa；L276–301 的激活 sum 分配；L377–390 为按 32-group 的累加与 offset 修正。
- Q4_K 原样量化表示按 block 256、144 bytes；每32组 scale/min，当前 FP32 offset compensation。权重共用 scale/offset 的计算本身已有，不要重写此前 #100。
- [L535–573](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/iq_gemm.cuh#L535-L573) 已有 Q4_K s8 t128r/t128w/t128s 等入口，优先在原有同形状 dispatch 增加独立选项。
- IQ3_S / IQ3_XXS / IQ2 系列包含码本、sign 与不同块布局。纯 Q4_K 的 nibble 直读，不等于 IQ 格式可直接照搬；应先证明原料布局能够提供 fragment lane 合并读取，而不是为迁移重打包/双持久化整个专家数组。

### 4.2 数值差异：保持本地算术，而不是复制上游 MMA

上游 [mmq-moe.cu L88–95/L232–261](https://github.com/ggml-org/llama.cpp/blob/afa3a90647ee245c255bbe3df90f24abf67a9c5d/ggml/src/ggml-cuda/mmq-moe.cu#L232-L261) offset/min 处理涉及 half2 舍入及跨 K-step 的 FP16 MMA。本地则把每32组 integer dot、激活和、scale/offset 以既有顺序 FP32 FMA 累加；两者数学上可等价，浮点位级不保证相同。

作者公开承认与旧 MMQ 不逐位一致：在 RTX5090 的 Qwen3.6 Q4_K_S，WT2 PPL 6.894→6.897（±0.045）、前16 chunks KL 0.0044，旧 ubatch2048 vs512 自身 KL 0.0045；Q5_K_S 6.810→6.811（±0.044）、KL 0.0048，旧 ubatch差 0.0049。专项 MUL_MAT_ID/MUL_MAT_FUSION 测试 4090 通过，但 26,451/26,451 全量来自 RTX PRO 6000，并不是4090的完整测试。

第一版只探索 **A operand layout 与 load schedule**，保持：
1. GGUF canonical bytes、原有张量索引和专家排序、量化激活 xq/xd，group sum 精度与顺序。
2. 同一 K-block 的 integer MMA 结果、FP32 累加顺序、mat_scale、yidx/output scatter。
3. 不合并 gate/up/down 的不同计算语义，不改变 batch slot/RNG/accept/drop。
4. 若任何输出 bit 不同，先定位 load/stride 错误，再判定是否匿名浮点重排；本路线以 bit-exact 为合同，不接受默默放宽 KL。若需要数学改造另行申报独立数值实验，不能借 #36297 掩盖。

建议分两步：RA-01a 保持现有 tile/scheduling、只替换 packed A load→register fragment；RA-01b 仅在 a 已通过后评估 next-K double buffer。持久 CTA 分配只在证明专家 jobs 数量不均衡或尾部利用低后做 RA-02，不与 a/b 同时改动。若寄存器压力导致 spill 或 occupancy 下降，直接恢复原路径。

### 4.3 推荐 API / 开关（提案，不是已有配置）

```text
ASTRAL_Q4_Q4K_PREFILL_REG_A=0|1 # 默认0，仅 Q4_K down
ASTRAL_MOE_REG_A_STAGE=load|pipeline|persistent_tile
ASTRAL_MOE_REG_A_MIN_SLOTS=auto
ASTRAL_MOE_REG_A_TRACE=0|1   # 单独诊断；计时关闭 trace
```

Rust 侧明确接线位置：
- [dense.rs L17–42](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops/dense.rs#L17-L42) 读取三开关并决定格式/eligible shape，本地 Q4K 索引7，N%64/K%256；[weights.rs L396–398/L438/L516–522](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L516-L522) 对应现有 ASTRAL_Q4_IQ_S8=1、IQ_T128=1、IQ_RAW=1。不能全局收紧原本支持的 N64/K256。
- [ops.rs L268–298](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops.rs#L268-L298) 装载旧 t128r/w/s，新增候选 symbol 而非改旧 symbol。
- [items.rs L331–363/L380–432](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops/items.rs#L380-L432) Gemv::launch_mma 选择 workspace、atomic split 及 t128w/r，传 pi/pxi/pyi/psc；只在 splits==1、si==7、独立 down 与全部新形状条件成立时进入候选。保留 mat_scale[e] 与 items/xidx/yidx；[items.rs L295–328](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops/items.rs#L295-L328) SWQ gate_up 先隔离，Z10的14个 down 不走 SWQ t128s。

新 dispatch 在原有可用 kernel 的形状约束上收紧，不扩大支持矩阵。候选启动条件另包含：目标设备 SM89、实际 quant type 和 block stride、packed A 一致、leading dimension/对齐、row assignment 无越界、scratch 限额、当前阶段 prefill。对未命中或禁用路径执行原 kernel，不动态转换。如果后续测试显示别的 shape 更快，使用离线 shape 表而非生产实时调参。所有标志纳入实际二进制和图缓存身份，切换需重新启动隔离进程构图；不可混用先前 capture。

## 5. Amdahl 与实际预期收益：从可观测覆盖率出发

定义 p 为本地实际端到端时间中**被新 kernel 替换的片段**占比（通过基线 trace / 独立 profiling 归因，不用层数替代）；s 为本机同形状候选与老 kernel 速度比；o 为新增 launch/scheduling、工作区或 copy 等占基线的耗时。固定工作量新耗时比 = 1 − p + p/s + o。

| 本地 p | s=1.1 | s=1.2 | s=1.33 | s=1.5 |
|---:|---:|---:|---:|---:|
|3%|0.27%|0.50%|0.74%|1.00%|
|10%|0.91%|1.67%|2.48%|3.33%|
|18%|1.64%|3.00%|4.47%|6.00%|
|30%|2.73%|5.00%|7.44%|10.00%|

表为假设 o=0 的总耗时下降，不是实测。举例若冷 prefill 15.8s 实际 p=10%、s=1.2，理论省 0.263s；p=18% 才省0.474s。真实有 90.2% 前缀复用时，冷 prefill 优化的整轮价值进一步下降，需用实际请求的 prefill 时间权重，而非 prefix token 比例直接相乘。历史 15.8s 只是旧 L 阶段量级参考。

**门槛**：先用本地 p 和实测 s 验证是否能达到 ≥0.5% 长 prompt TTFT（v563 #100 的诊断门）。作为需要维护新 kernel 的工程项目，目标至少 3% 真正端到端收益/或新异构模型中显著减少冷 prefill（事先固定指标）。若无法达到，保留工具与证据、候选 NO_GO。对于当前默认以 IQ3_S 为主的配置，先确认实际 Q4_K 命中；零覆盖直接停止，不换模型创造收益。

## 6. #36505：CPU affinity 与 MTP 工作池的源码证据

作者在 Qwen4 IQ4_XS、2 draft tokens、8P+12E/28线程、poll100、每次300 token、8次交错下记录：
- batch pool 20线程全核：67.2 tok/s；
- batch pool 8线程 P核：72.9 tok/s；
- 两组 accepted 同为 176/246。吞吐差 8.48%，相应时间差 7.82%。
PR 前约60 vs70 tok/s 是作者的近似历史数；不是同一 CPU 绑定配置上完整 PR 的独立因子测量。不能把 8.48% 当作改造用户 Xeon 的已验证收益，也不能误算为 MTP 接受率改进（接受无变化）。

上游三个修正并列：
1. CPU 冷专家池遵循明确提供的 cpu mask/strict，而不是依赖进程默认 affinity。[common.cpp L2424–2432](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/common/common.cpp#L2424-L2432)、[llama-moe-cache.cpp L2199–2242](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/src/llama-moe-cache.cpp#L2199-L2242)。仅 graph 内 CPU share 专用 pool；mask 未显式设置时仍继承。
2. 独立 draft/MTP context 持有初始化一次的配套 CPU 池，不每次 graph compute 临时生成丢失绑定的 pool。[speculative.cpp L3358–3365](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/common/speculative.cpp#L3358-L3365)、[L3418–3435](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/common/speculative.cpp#L3418-L3435)。生命周期必须保证 context 先停止使用再销毁 pool。
3. MTP verify 中多 token 不一定是 prefill；明确 ubatch 的 generation 语义，避免被错误归给大批量 CPU 路径。[server-context.cpp L318–338](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/tools/server/server-context.cpp#L318-L338)、[L773–784](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/tools/server/server-context.cpp#L773-L784)、[llama-context.cpp L2486–2495](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/src/llama-context.cpp#L2486-L2495)。只有全 generation view 才标记，mixed/prompt 不能伪装成 generation。对应 [moe-cache L2074–2086/L2501–2528](https://github.com/ggml-org/llama.cpp/blob/94f47ac07ee3d72ceb38f14f5371c81eb9101931/src/llama-moe-cache.cpp#L2501-L2528) 同步 host_threads、spare、graph reuse 条件。

原始 `hardware_concurrency−2` 是逻辑 CPU 数的经验做法，不知道进程当前 cpuset、物理核、CPU/GPU NUMA、其他服务占用。Xeon 4216 没有 P/E 核的非均匀核心架构；真正应测的是 SMT、核/NUMA 分布、内存带宽争用、调度迁移和 pinned H2D 能否稳定重叠。不要复制 0x5555、不要全系统 taskset、不要切换系统 governor 或修改 cpuset 作为第一步。

### 6.1 实际参考引擎具有可验证的旧路径（不是假设）

固定 [fast-local-nemochunk@72b5c5d](https://github.com/mtanski/fast-local-nemochunk/tree/72b5c5d90010beac4921d4d66655f274086533ff)：
- [llama-context.cpp L2197](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-context.cpp#L2197)：按 ubatch.n_tokens > 1 选择 batch 池。多 token verify 可能错误归入 prefill。
- [llama-moe-cache.cpp L3938–3947](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L3938-L3947)、[L4064–4095](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L4064-L4095)：CPU 冷专家按 ggml_threadpool_params_default(n_threads) 建池，无显式 mask。
- [speculative.cpp L3353–3372](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/common/speculative.cpp#L3353-L3372)：draft ctx 安装处无配套显式池。

因此，HA-02 可在之前选定的外部黑盒参考分支做一个隔离 backport（只 cherry-pick 经核实可独立应用的对应 diff，先审计冲突与许可证；不更新全部 llama.cpp），而非先改 Astral。当前 #36505 仍在审阅，必须读取实际完整 patch 与 CI/讨论，再运行单个条件实验；不能自动合并进上游或自己引擎。

fast-local 的最高速度 preset 可能采用近似冷专家替换，测试时必须禁用近似、禁止 SSD 参与 steady decode、锁定真实 GGUF/target/MTP/量化及 cache 容量；同 preset 前后的绑定差才有意义。CPU share=0 的异步 H2D 传输路径和 CPU 冷专家计算是两种截然不同的配置，要分别测。

### 6.2 Astral 已经有什么、真正缺什么

| 当前源码 | 已有能力 | 借鉴点 |
|---|---|---|
| [api/src/engine.rs L616–650](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/engine.rs#L616-L650) | 单 astral-engine OS 线程负责模型加载、GPU owner 和服务 | 保持单 owner，不把 affinity 变成多 GPU runtime 控制线程 |
| [api/src/qwen4engine.rs L126–148](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine.rs#L126-L148)、[L227–230](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine.rs#L227-L230) | 已有 turn-aware 调度与2–8行合并，非一概否认并发 | 策略层可为不同工作阶段增加明确标记；不重写 scheduler |
| [qwen4 weights.rs L381–425](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L381-L425) | 全专家平面上传/常驻 | 当前无 CPU cold experts，不能因为 #36505 修冷专家而改变主模型 |
| [weights.rs L647–729](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L647-L729) | threads.clamp(1,16) 是加载/打包期配置 | 与运行中 CPU 冷专家不是同一个池 |
| [weights.rs L883–888](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L883-L888) | PLE readers 默认 8 | 是主存/SSD 的 lookup，不是 MoE 计算；独立监测即可 |
| [gpu/src/lib.rs L632–647](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L632-L647)、[L844–860](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L844-L860)、[L1004–1009](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1004-L1009) | PinnedBuffer、H2D range async、event wait | 复用小页/固定 staging、事件语义；增加角色和复制暴露等待统计 |

最小增量是 **工作阶段语义 + pool 生命周期及角色配置 + 真实生效证明 + exposed wait 观测**。上一份 NemoChonk NC-03/NC-06 已覆盖 hot slots、RAM 异步传输、CPU share 0/10/20/30%、1/2/4/8/12/16核、CPU/GPU 路由 rank 归约及质量门；这次不需要再次定义整套异构架构。

历史 [HP-P 设计报告](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/docs/design/rtx4090-architecture-and-systems-report.md#L112-L117) 全量额外 pin 18.4GB 挤掉15.7GB页缓存，PLE71–77ms→671–706ms，decode 298–311→252–260 tok/s。绑核处理不了这种 RAM 容量/页缓存问题；不能给每个 CPU pool 复制权重或扩大 pinned 覆盖率。此前 Qwen3.8 P2 冷专家 CPU −7–11%、GPU 等待 +2–5%、整段仅0–2.1%；P23/24 缓存多601 slots、少搬8.187GB，但 TTFT CI 跨0、decode慢4.428%。新模型也必须以真正瓶颈测量告一段落。

## 7. NemoChonk 的硬件真实约束：绑核不能突破 PCIe

目标 3 BPW IQ3_XXS 发布文件 34.4675 GiB，路由 expert banks 30.4922 GiB；模型有28 MoE 层、512专家、top10，每 token 280个 routed assignments。平均 expert pair 约2.178 MiB。数据来源：[固定模型卡与文件](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137)及前份独立文档的 header 审计。实际每专家量化与每层大小有差别，不能把平均值作为缓存分配规则。

保留 canonical compressed RAM、只将需要的 expert pair 放 GPU 热点缓存；GPU 固定非专家参数约 2.46 GiB（embedding CPU），目标原生 FP8 K/V 与索引的 200K 级 KV 约 1 GiB（实现和 scale 有差异）；native MTP 加独立静态权重/状态另行计入。先验证 12 GiB 热点预算、单会话 131,072 / 204,800、实际通过后上调缓存。不以降低 KV 精度、减少 top10 或丢上下文来实现绑核收益。

以前份模型的平均字节估计：每 committed token 在最坏无重用、全 miss 时约610 MiB/639.5 MB，8.1 GB/s 约79ms 物理 H2D 时间。设 h 为**真实字节命中率**（不是路由命中条目数），仅 H2D 链路占用下界：

| 字节命中率 | 每 token 平均 H2D 物理时间 | 只受链路限制的吞吐上限 |
|---:|---:|---:|
|70%|23.68ms|42 tok/s|
|80%|15.79ms|63 tok/s|
|90%|7.89ms|127 tok/s|
|95%|3.95ms|253 tok/s|
|97%|2.37ms|422 tok/s|

此为假定全 miss 传输字节与旧 pinned 测量带宽、没有路由被替换且无其他争用的估算，不是 decode 性能；真正 CPU/DMA 可重叠程度、GPU 计算、MTP verify 和多 token expert union 改变成本。若 PCIe 已饱和，绑定 CPU 减少调度/提交等待只能降低暴露空闲，不能突破链路物理限制。CPU 冷专家计算虽然传较小 latent，但会消耗 CPU/DDR 时间；只在实测更快且精度不变时使用。

### 7.1 拟议 CPU 角色调度设计

```text
             rust API / scheduler (原有)
                      |
        单 GPU owner / route selection
              |            |       \
   exact expert cache    draft    result commit
              |            |        |
         bounded I/O队列     \-- 显式 Draft/Verify
       + prefetch/staging workers
              | (copy completion or CPU result)
             GPU events -----> device execution

独立可选 CPU 冷专家池:
   immutable task {seq, epoch, layer, token_pos, expert_id, canonical_rank,
                   input_activation, weight_type, weight_span, deadline}
   -> packed weight CPU reference/optimized kernel
   -> rank-preserving result; 不改变路由
```

- 单 GPU owner 负责所有 GPU alloc/capture/submit/event/slot publication。worker 不能持有跨 epoch 裸指针随意写 GPU slot。
- 传输池优先 bounded，并可合并 **实际已确定**的路由所需 H2D 区间；不能提前把猜测命中当真。每个槽保持 EMPTY→LOADING→READY→IN_USE、generation epoch、refcount、copy_completion event，READY 仅在事件完成后发布。失败/取消时 fence 后回收，任何晚到结果只作废，不覆盖新 epoch。
- draft pool 若有 CPU 工作而且发生瓶颈才创建，按 context 生命周期持有。明确 Prefill / Decode / Verify / Mixed / Draft / CpuExpert / PrefetchIO 等角色，一个固定线程池可承载多类任务但不得通过 token count 猜测语义。复杂工作量用数据决定是否分池。
- 队列背压必须有上限；slot miss 发生时先计算可用 cache bytes，CPU 冷算或 H2D 二者只选择批准的一种，实验阶段不互相叠加重复算力。提交至 GPU 前再次核对事务有效性。
- Verify 允许多个 draft slot，但属于 generation；只有整个实际 view 的工作都属于 generation 时才允许归给 decode/verify pool。混合 prefill+decode 不冒名；按已支持的调度模型分派。
- pool 生命周期：初始化一次、预热并验证有效 mask；关停先 fence GPU 状态/停止新请求，再 cancel pending/等待 worker join，最后释放 staging weight mapping。避免 context 析构后 worker 访问旧 buffers，清空 owner epoch 的所有缓存身份。
- CPU affinity 配置默认继承，显式要求不合法 mask/越过 cpuset时 fail fast；可选 strict 不得默默放宽并污染分析。记录 CPU list、线程角色、实际 mask/核心分布和 NUMA 选择，禁止暴露私有请求正文。

拟议配置（实验分支，默认关闭）：

```text
ASTRAL_NEMO_HOST_POOL=legacy|explicit
ASTRAL_NEMO_WORK_CLASS=legacy|semantic
ASTRAL_NEMO_IO_THREADS=auto
ASTRAL_NEMO_COLD_THREADS=auto
ASTRAL_NEMO_DRAFT_THREADS=auto
ASTRAL_NEMO_OWNER_CPUSET=inherit
ASTRAL_NEMO_IO_CPUSET=inherit
ASTRAL_NEMO_COLD_CPUSET=inherit
ASTRAL_NEMO_DRAFT_CPUSET=inherit
ASTRAL_NEMO_HOST_AFFINITY_STRICT=0|1
ASTRAL_NEMO_HOST_TRACE=0|1
```

这里的变量是文档中的实现接口草案，不是当前引擎已经支持的变量，也不能直接拿来运行生产。首先实现 dry-run 计算拓扑/角色/资源分配及有效性检查，无需模型加载。

### 7.2 性能上界与选择

CPU scheduling 优化的 p 必须为 **GPU/DMA 无法遮蔽的 critical-path 可消除耗时份额**，不能把线程 CPU time 总和当做 p。Amdahl 同第5节。若 p=10%，CPU 局部提速25%，总耗时最多降2%；若 p=25% 则最多5%；想达到3% 至少 p≥15%。如果观察到 p<5%，即使该段完全消失，上限也只有5%；还要考虑绑核令 DDR 带宽、CPU cold kernel 变慢或增加事件同步。在纯 GPU cache-hit 模式，效益可能接近零。

| 场景 | 可期待的作用（非实测） | 判定 |
|---|---|---|
| 全 GPU 热命中、native MTP 纯 GPU | CPU API/提交角色仍可能少量改善尾部；冷专家池无事可做 | 不为此强行拆分线程 |
| async H2D miss，多绑定线程与主 GPU owner 迁移冲突 | 减少调度尾延迟，改善 DMA 发起速度/overlap | p95 exposed wait +端到端 A/B |
| CPU share 冷专家 + MTP verify 多行 | 避免错误使用 batch 池，减少竞争和重复创建 | 独立阶段训练与精度一致 |
| RAM 页缓存/NUMA 或 PCIe 饱和 | 绑定可能无效或更差 | 使用实际 topology 和缓存/带宽证据，无收益关掉 |

## 8. 可直接执行的只读预检与复现规范

实际 GPU 窗口必须单独获批；以下只是可执行准备和只读采集命令，针对 Linux 实验机、过程不需要 sudo。不要在 Dot 云电脑上误把空机器当用户4090结果。将输出保存在独立实验目录（不是台账既有回执），提交前检查输出是否有账号、token 或路径秘密；省略服务环境变量 dump。

```bash
# HA-00：基线信息。MODEL_ID/HASH 由已批准实验配置填写。
set -eu
mkdir -p receipts
{
  date -Is
  uname -sr
  lscpu -e=CPU,NODE,SOCKET,CORE,ONLINE
  grep -E 'Cpus_allowed_list|Mems_allowed_list' /proc/self/status
  command -v numactl >/dev/null && numactl --hardware || true
  nvidia-smi --query-gpu=name,pci.bus_id,driver_version,memory.total,memory.used,temperature.gpu,power.draw,clocks.sm,clocks.mem --format=csv
  nvidia-smi topo -m
  cat /proc/meminfo | grep -E '^(MemTotal|MemAvailable|Cached|SwapTotal|SwapFree|Unevictable|Mlocked):'
} > receipts/topology.txt
# 从拓扑中找出实际 GPU PCI BDF，再读：
# cat /sys/bus/pci/devices/<真实BDF>/numa_node
# 若 cgroup v2 可用，解析 /proc/self/cgroup 后读取对应 cpuset.cpus.effective
# 和 cpuset.mems.effective；不要假定固定根路径，不修改这些文件。
```

```bash
# 对独立实验进程的 PID 采集线程身份证据；仅运行在自有实验服务。
PID="${1:?pass experiment PID}"
test -d "/proc/$PID/task"
for status in /proc/"$PID"/task/*/status; do
  grep -E '^(Name|Pid|Cpus_allowed_list|Mems_allowed_list|voluntary_ctxt_switches|nonvoluntary_ctxt_switches):' "$status" || true
done > receipts/thread-status.txt
ps -L -p "$PID" -o pid,tid,comm,psr,pcpu,stat > receipts/thread-snapshot.txt
grep -E '^(VmRSS|VmLck|Threads|Cpus_allowed_list|Mems_allowed_list):' "/proc/$PID/status" > receipts/process-status.txt
```

若有权限可用 pidstat -t -u -w 或 perf stat（实测命令是否存在、是否允许再用）；没有 perf/Nsight 权限就依赖服务内 monotonic span、CPU time、CUDA events 和 wall no-profile 复验，禁止修改驱动或系统权限。现有4090 ncu 历史存在 RmProfilingAdminOnly 限制；不把 profiler 数据作为通过性能门的必要前提。

绑核实验只绑定隔离进程**自有 TID**，由 native Rust/Linux pthread_setaffinity_np 或同等支持在 worker 初始化时按实际 topology 设置。先从允许 CPU 中取每物理核一个 sibling、保留操作系统及 owner 工作空间；如存在 NUMA，先记录 GPU 所在 node、实际可用内存及 first-touch，比较默认 vs 确认本地 node 的 bounded staging，不硬编码单/双 socket。用户已知16C/32T 只作预算起点，不假设实际 cpuset 或编号。不得绑生产进程、改 IRQ 或全系统策略。

### 8.1 测量数据合同

所有新测试以 append-only CSV/JSON/文本保存，命名带运行 ID、preset hash、binary SHA、模型 SHA。下面是示例字段，后续实现须保持同维度：

```json
{
  "run_id": "HA03-A-001",
  "status": "NOT_RUN",
  "phase": "verify",
  "session": "anon_fixture_01",
  "token_range": [129024,129032],
  "input_rows": null,
  "executed_rows": null,
  "committed_tokens": null,
  "routing_assignments": null,
  "unique_experts": null,
  "bytes_routed": null,
  "bytes_h2d": null,
  "cache_bytes_hit": null,
  "cpu_queue_wait_ms": null,
  "cpu_exec_ms": null,
  "dma_occupancy_ms": null,
  "gpu_exposed_wait_ms": null,
  "wall_ms": null,
  "thread_role": null,
  "tid": null,
  "effective_cpu_list": null
}
```

DMA occupancy 统计实际 copy 与 link 资源占用；GPU exposed wait 仅量化不能被其他工作覆盖的等待。CPU exec、queue、DMA 不能简单相加；以时间线区间并集和依赖 DAG 的关键路径验证互斥/重叠。重复 draft 的 bytes/executed 应计入总成本，最终 denominator 另报 committed_tokens。MTP round/acceptance 使用同一 seed、tokenizer、目标 logits、draft 文件和 exact verification，拒绝/重试全部记录。

## 9. RA 任务票：SM89 直接寄存器 MMA

### RA-00（准备，P0）：分派与瓶颈归因；NOT_RUN

**目标**：证实现用 @3 不走 Q4_K，Z10 仅14个 down 中有多少真实 prefill 调用可被新路径替换。

输入：本地 v563 固定源码，历史 @3/Z10 两套资产及对应 SHA；既有 [rules_prs3.txt L4–15](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/rules_prs3.txt#L4-L15)，[gate_with_100_108.txt](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/gate_with_100_108.txt#L1-L25)，[prs4.sh](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_prs_20270101/prs4.sh#L3-L10)。复用原测试合同和真实 fixture，不能复用时说明差异。

实施：
- CPU-only inspect-assets 先枚举 per-layer gate/up/down 类型、实际 bytes、K/N/stride；固定 14 个可用矩阵及未命中原因。
- 在已有 route/items 分派边缘只增加计数统计：T、k、E、每 expert jobs histogram、tile tail、splits、selector result；probe run 只用于归因，不进入无 profiler 性能计时。
- profile 基线分解 p：按实际 prefill 256/512/1024等占用比例和真实冷 prompt 路由分布，记录上界。若有 profiler 权限可收集 shared A loads/stores、register/thread、spill、occupancy、memory throughput；否则用 CUDA events/单 kernel timed replay 与总 TTFT 交叉校验。
- 对 @3 默认模型通过 dummy dispatch、判定 zero eligible（来自台账，必须新跑复核）。严禁临时换量化制造覆盖。

交付：`RA00/shape_manifest.json`、`route_hist.csv`、`critical_time.json`、`decision.md`。若 p≤3% 且预计 s≤1.2，则≤0.5% 诊断收益；原则上停止。若 p<18% 且 s≈1.2，达不到 3% 工程门，只有具体更高 s 或新的目标模型确有收益时才继续。

### RA-01（小原型，P2）：Q4_K down direct-register；NOT_RUN

独立 feature flag，默认0。先复制小量 fixture/函数而不是重写通用 GEMM；按 4.2 的算术保护条件。
- 单算子输入 shape 取真实 down，保留已知1024×2048/2200行作为 cross-check；不要将后者视为实际 down 的尺寸。合成范围 K=256/512/768/实际值；N=64/128/实际值；T=1/8/24/32/63/64/65/128/256/512/1024；slot per expert 0/1/2/3/8/32/64/128/512/513；混合真实尾部。
- 真实8个 GGUF Q4_K blocks、正/负 scale/min、极值、零权重、未对齐、padding、重复路由、非零 output scale、乱序 yidx、stride、分片/拼接/多层、splitK fallback。对候选所有合法组合做逐位检查下游，不能只比 top1 或 argmax。
- 编译 CUDA sm_89 记录 PTX/SASS、寄存器、spill、局部内存、shared bank conflict 权限可用时的计数；确认新的 A 不经原 sraw/sa 搬运或记录实际仍保留的中间寄存器/SASS。非候选原 kernel SASS 无变化。
- 比较 old 与 new load-only，再加 next-K pipeline；相同 grid/block/tile 时隔离唯一变量。对经常跑的 shape 采用随机化重复或 APPA 中位时间，预热后至少30批 kernel 样本；不计编译和 JIT。如 s 未达到 1.15（建议预设，不是已有门），停止扩大范围，留下原型和测量。
- 新增显存预算只允许小固定工作缓冲（初步上限64 MiB，优先零持久增加）；workspace 不能挤占会话池。旧配置 Z10 在双会话342K里曾仅83MiB margin，不能默认认为64MiB总能容下；须按该实验实际 free floor 重新核对。

交付：候选 SASS diff / build info、shared/reg/perf CSV、bitwise 对照、所有 fallback 原因。不得把缩短 token window 当作通过。

### RA-02（模型 A/B，P2）：常态阶段验收；NOT_RUN

前置：RA-01 全部通过且真实 p 足够。复用 v563 规约，单独冻结 Z10（不能作为默认部署）。
- A/A 基线时间比0.99–1.01，若波动超阈值重新采样/检查温度负载；正式 ABBA/APPA 至少 5 组（历史是两组 APPA，避免只用一组 lucky run）。
- 测 8K、32K、100620 实际 cold、131072、204800（若总窗保持相同且模型配置已通过），prefill chunk 256/512/1024/现有生产值。严格区分 cold cache 与 prefix-hit warm；在同 token 序列/设备/会话池有相同上下文长度。记录模型计算时间、TTFT、prefill speed、plain/spec decode、真实 task seconds/success、P95。
- 204800 prefix-check 等既有 gate 复跑，工具行为和输出 token bitwise 与旧 path 匹配，现用 @3 复核 dispatch=0、零异常且 P/A≤1.005；先102/102合同，再真实多轮 Pi/Codex 任务。MTP 固定路径每轮 accepted 数/round完全相同，否则停止。
- 冷 100620 TTFT P/A≤0.995 且至少原合同两对均<1，作为能看到真实信号的最低门；长期维护价值要求 ≥3% 目标指标且置信区间排除 no gain。若只达到低门而完整任务无显著收益，记录技术储备不部署。
- 如果 load-only 证明收益，persistent tile 属第二个可剥离消融；对 GPU jobs 长尾、每SM工作多少、partial/tail 复核，再决定。绝不恢复跨层 L3。

失败：关闭 flag，重新构图回旧 symbol；未达到速度/质量门的分支不得合并或变成生产。记录独立 SHA/模型/运行参数/结果，标明 NO_GO 原因，不改旧回执。

## 10. HA 任务票：NemoChonk 130–200K 异构 host affinity

### HA-00（P0）：只读硬件拓扑与权限探测；NOT_RUN

使用第 8 节命令与第 9 节 receipt 结构；确定物理核 sibling、allowed cpuset、GPU NUMA、H2D 实际 pinned 传输方向/尺寸、页缓存占用。补 NC-00 硬件基线，不占用 GPU 实验资源；用户生产系统未进入授权窗口时只准备脚本。

验收：拓扑数据真实、没有硬编码0x5555、对 unavailable topology 以 inherit 处理并标明。记录 OS 线程是否可访问 CPU、有效 cpuset、容器 quota 和 RAM 限制。如果 GPU/NUMA 查询不允许，记录 unknown 不猜。输出有效角色分配 JSON，并干运行验证配置大小/冲突。

### HA-01（P0）：工作分类与生命周期回放；NOT_RUN

先用 host 单元测试和模拟时钟/队列，无需 GPU：
- 数据结构建议 `WorkPhase` + `HostRole` + `PoolConfig` + `WorkerLifetime`。明确 token count 与 phase 独立；slot 8 的 verify 不应该隐式变 prefill。
- 构造纯 prefill、纯 generation、MTP proposal/verify、mixed、rej/EOS、取消、timeout、empty pool、shutdown、异常 copy、epoch 重置、两轮复用、生成中的 host task。
- 固定一个 GPU owner 模拟 event 序列；先 CPU pool 建立/销毁压力测试和 model swap 正确性，再实际 GPU。一次 context 初始化、一处回收；同 job 不重复创建池。用 owner/id/epoch/refcount 测 late completion 的正确处理。
- overflow/backpressure：容量 trace，重排只能在事务/事件安全范围内且不得更改 route/top10/输出归约顺序；CPU fallback 不能绕过正确性合同。
- 绑定配置先实现 dry-run（allowed list intersection 与物理核 sibling 去重）。默认继承；对空 mask、越界 mask、strict 不支持、worker init fail 的错误返回，不传播无效池。实际 bind 后经 sched_getaffinity / /proc 读回。

交付：CPU 单元测试、role 分类表、lifecycle dump、无 GPU 加载的 dry-run 脚本。全部通关再进入 HA-02。

### HA-02（P1）：fast-local 参考引擎独立回放或 backport；NOT_RUN

仅在 NC-00 本机同模型参考跑通、获得单独实验窗口且有 CPU 冷专家实际触发/host exposed wait 时：
1. 固定 fast-local upstream/candidate 两个独立源码目录并编译（本次研究不创建）；合约为同 3 BPW IQ3_XXS/同 target、draft、CPU share、cache bytes，看清当前工具是否支持该 GGUF；若只支持 native MXFP4，不用其他 quant 的差冒充本模型数字。
2. 若必须测 CPU cold 算子且原版不支持该格式，可先在其原生支持格式做验证工作类型修复的机制/正确性；标注是外部正控制，不代表用户 GSQ。
3. 使用原版→仅修 phase→explicit pool no affinity→explicit pool + topology mask→再试细分角色。每次只增加一个因子；线程数、poll、MTP depth、cache slots、ctx、seed、copy bytes 格式都不变。
4. 检查 thread names、TID creation/removal、effective mask、CPU migration/per-thread CPU time、pool creation count、critical path。重点对 `n_tokens>1` 的 MTP verify 与包含 prompt rows 的 mixed 类型做反例。
5. 若没有 CPU cold、独立 draft CPU 或暴露等待，该改造没有目标，直接跳过后两步。不能为证明绑核有效而故意降低 cache 命中或开启 CPU share。

### HA-03（P1）：Astral host pool 接线与实机 A/B；NOT_RUN

前置 NC-03 exact host→GPU cache 稳定、NC-05 target-first MTP 验证通过；NC-06 CPU cold 仅在有真实价值后单独启用。
- 复用一个 GPU owner、已有 pinned range/event。按7.1 实现角色，不引入模型/专家/KV 两份持久复制。按 topological dry-run 输出选 mask，仅在实验进程自身设定。
- Pool P0 = 默认继承，P1 = 明确 role pools + 继承，P2 = 角色分类 + 实际物理核分区，P3（条件）= 针对 NUMA/locality/SMT 分别独立试，不全量组合扫参。
- 控制组保持同 total available CPU 数与 worker 数优先比较 affinity。CPU role pool 数变更与线程数变更不能混在一个比较里；CPU share=0 及非0分别报告。假如 16C全部允许，可从 1 个 owner physical core、2–4 个 I/O physical cores、其余供冷专家或实际 draft/overhead 和系统用；不固定编号。不保证各角色总数一定能同时分满，必须适配 cpuset。先在少量长度选择有信号的分区，再进入长上下文，不盲扫。
- H2D staging pool 起点128–512 MiB（依前份已定预算，非新增）；优先复用、锁定上限。不全量 pin，不改变热 cache 容量。所有 stats 按 phase 标定而不是累加重叠时间。高水位以及异常 completion/rollback 同时测试。
- 采集 8K/32K 快筛、131072/204800 实际完整窗口（输入分别129024/202752、预留目标2048输出；模板/tools包含在实际输入 token 中）、每条32/256/2048 latency与生成，固定相同随机/greedy 规则。prefill cold/warm 各自成组；再复用固定真 Pi/Codex task set 的 xhigh/max（Nemo 适用 official max，与 Qwen4 xhigh 名称分别记录）及环境 fixture。最少同温/同负荷 APPA 5对；可信区间以请求/任务为重采样单位，不用数百万个 token 伪造统计显著性。
- final 目标：同权重、同输出质量、同 cache/route，whole-task wall/success 至少下降3%，或 TTFT/P95 inter-token 预先指定的关键瓶颈改善≥3%且整段不退化；为防事后挑指标，第一轮前固定主指标，仅一次主决策。MTP round accept 结果固定、同模型 greedy 输出一致、采样固定 RNG 序列不改变；严格保障 reject/EOS rollback。

### HA-04（P1）：长时间稳定、回退与质量证明；NOT_RUN

在 HA-03 有收益才进入，沿用 NC-08 2 h 持续真实长任务。
- 跑同一会话多轮追加到130K/200K，遇 EOS/大 prompt/abort/retry/取消可恢复；多 token verify 延迟无异常。选择有足够上下文质量覆盖的真实代码库任务，含 retrieval 近似名称干扰、工具参数、长 prompt 末尾和中间约束，不仅 needle。
- 检查 pinned bytes、RSS/PSS（共享页不可重复计）、page faults、swap、CPU thread count、allowed set、CPU migrations、exposed DMA wait、GPU mem peak/idle、日志无错误。steady decode 禁磁盘权重读取，启动 mmap page warm 与真实 steady 阶段分开。
- 使用相同模型和精度，不对 user production 做修改。变更为 opt-in，故 rollback = 关 flag/结束实验进程/恢复原启动配置；遇GPU reset需要按硬件窗口操作，不在这份方案中自动执行。任何失效、死锁、epoch 错误、性能回退均判不接受。
- 单元/fixture/真实任务验收资料归档；如下一阶段用户批准才 PR、审查、独立复测；**本文件阶段未运行实验、未部署。**

## 11. 统一验收矩阵与派工清单

以下 40 项全部初始 NOT_RUN，继承用户既有门控，新增指标均属建议，在第一次采样前固定并写入独立 rules 文件。必须把各任务的 raw 数据和失败记录保存，禁止修改 v563 原结果。具体 GPU 容量按 NC-03/04 既定规则，不强制预留4GiB，也不能突破上一份计划定下的安全最低余量。

| ID | 工作包 | 检查 / 必要结果 |
|---|---|---|
| RA-G01 | RA-00 | [ ] 固定 main、台账、权重、运行配置及执行binary SHA，识别 @3/Z10；未部署标签保留 |
| RA-G02 | RA-00 | [ ] 现用 @3 检查新 dispatch eligible=0，dummy counters 非误命中 |
| RA-G03 | RA-00 | [ ] Z10 14个 down 独立类型/shape/bytes 清点，候选仅当契约满足 |
| RA-G04 | RA-00 | [ ] 旧 p 实测与 Amdahl 上界、有继续价值，否则提前 NO_GO |
| RA-G05 | RA-01 | [ ] flag=0 时旧代码路径及 noncandidate SASS 不变 |
| RA-G06 | RA-01 | [ ] 合法 shape 新 kernel 确实触发；splitK/不对齐/不支持格式 fallback |
| RA-G07 | RA-01 | [ ] K256/K512、N64/N128、边界 T 与 expert jobs 空/尾 slot 都安全 |
| RA-G08 | RA-01 | [ ] 真实 GGUF blocks 双路径逐位相同，xq/xd/offset/scale不变 |
| RA-G09 | RA-01 | [ ] route index、mat_scale、scatter/yidx、未命中行正确，无遗漏重写 |
| RA-G10 | RA-01 | [ ] 无需另存完整 packed 权重、无 spill 回退、工作区预算通过 |
| RA-G11 | RA-01 | [ ] load-only 单 kernel 至少约15%候选速度比收益目标；无则停止扩大 |
| RA-G12 | RA-02 | [ ] A/A 时间比稳定0.99–1.01；正式 APPA至少5组，与 raw 日志一致 |
| RA-G13 | RA-02 | [ ] 现用 @3 时间比≤1.005，零新路径触发，无 HTTP 告警 |
| RA-G14 | RA-02 | [ ] Z10 100620 cold TTFT P/A≤0.995，旧合同两对均<1 |
| RA-G15 | RA-02 | [ ] 8K/32K/131K/200K cold/warm分别报，目标收益≥3%且可信 |
| RA-G16 | RA-02 | [ ] 固定 greedy/采样/MTP output、接受长度/轮数相同，102/102基线通过 |
| RA-G17 | RA-02 | [ ] 多轮 Pi/Codex 真任务、合法工具参数与每成功任务耗时不退化 |
| RA-G18 | RA-02 | [ ] 单独回滚 flag、构图、确认无新增默认持久分配，结论 NOT_RUN/PASS/NO_GO 归档 |
| HA-G01 | HA-00 | [ ] 读取真实物理 topology 和 allowed cpuset；不硬编码核心编号 |
| HA-G02 | HA-00 | [ ] GPU PCI BDF/NUMA、H2D band、RAM available/cache 记录，未知明确 |
| HA-G03 | HA-00 | [ ] 绑定预检只读、不用 sudo、不改变生产进程或系统配置 |
| HA-G04 | HA-01 | [ ] Prefill/Decode/Verify/Mixed/Draft/CpuExpert/IO 显式阶段 |
| HA-G05 | HA-01 | [ ] 多 token verify 保持 generation，mixed/prompt 不能错误标记 |
| HA-G06 | HA-01 | [ ] 正常 pool 生命周期创建一次，销毁前 drain/cancel/join |
| HA-G07 | HA-01 | [ ] 空/越界/冲突 mask fail fast；默认 inherit，绑定后读回 |
| HA-G08 | HA-01 | [ ] late completion / abort / owner epoch 切换保护，不覆盖新 slot |
| HA-G09 | HA-01 | [ ] 队列 bounded，cache refcount/event/epoch 均正确，无 stale pointer |
| HA-G10 | HA-02 | [ ] 同模型格式同 quant/cache；无法同格式时明确参考外部正控制 |
| HA-G11 | HA-02 | [ ] CPU cold=0/非0 独立试；无 CPU 工作不强制拆池 |
| HA-G12 | HA-02 | [ ] phase-only / explicit / affinity 独立消融，固定 pool size/poll |
| HA-G13 | HA-02 | [ ] 记录实际 TID、role、effective cpuset、CPU migration 与 queue stalls |
| HA-G14 | HA-03 | [ ] pinned/staging 范围复用≤已批预算，RAM 不复制整权重 |
| HA-G15 | HA-03 | [ ] H2D bytes per executed + committed、真实 byte hit、DMA/exposed wait 区分 |
| HA-G16 | HA-03 | [ ] fixed route/top10/CPU rank reduction，无近似 alternate expert |
| HA-G17 | HA-03 | [ ] MTP accept/reject/EOS/恢复路径相同，无错误复用上下文 |
| HA-G18 | HA-03 | [ ] 实测131072/204800总窗，不缩水或关闭草稿造假，显存峰值合规 |
| HA-G19 | HA-03 | [ ] cold/warm、MTP off/on 独立，同配置至少5对 APPA |
| HA-G20 | HA-03 | [ ] 主指标≥3%稳定收益且尾延迟/质量非劣；无收益即关 flag |
| HA-G21 | HA-04 | [ ] 2h真实任务稳定，页缓存/steady SSD/线程数无泄漏，质量合同通过 |
| HA-G22 | HA-04 | [ ] 结束实验并验证回退，独立回执归档，不改既有 NC 计划/生产 |

## 12. 执行节奏、交付和最终决策

| 阶段 | 可以派发的工程工作 | 预估净工程量（不含排队抢GPU） | 决策 |
|---|---|---:|---|
| 阶段1 | HA-00/01 只读拓扑、角色单元测试规划；RA-00 CPU 部分 | 0.5–1天 | 低成本，可并入 NC-00/03 |
| 阶段2 | HA-02 参考复查/backport；RA-00 GPU 归因在独立获批窗口 | 1–2天（有目标才跑） | HA 有暴露等待/phase错误才进入下一步；RA 过上界门才写原型 |
| 阶段3 | RA-01/02 条件原型；HA-03 真 engine 角色接线 | RA 2–4天，HA 1–3天（依 NC 主线成熟） | 不要把 Qwen4 kernel 技术储备插入 Nemo 关键路径 |
| 阶段4 | HA-04 真实长任务质量、压力、回滚；RA 收口 | ≥1天验证，2h长测另计 | 按固定 gates 收口，未达标标明 NO_GO |

建议新结果文件结构（命名只是提案）：
```text
research/SM89-register-affinity/
  README.md / rules.md / manifest.sha256
  RA00/ shape_manifest.json route_hist.csv critical_time.json decision.md
  RA01/ build_info.json fixture_manifest.json bitwise.csv sass/ perf.csv
  RA02/ model_configs.json replay.csv ttft.csv task_runs.json decision.md
  HA00/ topology.txt allowed.json thread_plan.json
  HA01/ work_phase_cases.json pool_lifecycle.json test.log
  HA02/ pinned_upstream.json run_matrix.csv thread_masks.txt timeline.json
  HA03/ run_matrix.csv phases.json bytes_wait.csv quality.json
  HA04/ stability.json rollback.json decision.md
```

每阶段 README 按「[作者实验] [源码事实] [本地已实测] [本轮推断/NOT_RUN]」分类，所有源码固定 SHA；feature flag/基线/测试版 commit、局部性能、全流程成本、置信界、退出原因一一对应。只在用户授权后运行 GPU 或提交 PR；任何被否决实验不重复增加同样的方法，只有不同的 load schedule/硬件分派/真实模型场景和可验证收益才重新申请。

**最终建议：** 用户最应该先做的是将线程角色和可证明的 CPU affinity 合同融入 NemoChonk 精确异构缓存（不是先抢一个 +8% 的宣传值）；而寄存器直接装载技术，应保存为以后增加更高精度专家的低成本候选。它在 SM89 有真实同硬件证据，但当前模型的具体专家 tensor 格式与数值路径决定它不能直接套用。两项作为后续可选择的独立实验，不需要改变本轮 Qwen4/Z10 判定、NemoChonk 的130–200K质量首要目标或现有计划排序。

