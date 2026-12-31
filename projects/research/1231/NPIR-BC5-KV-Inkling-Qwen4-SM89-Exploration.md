# NPIR × RTX 4090：BC5 KV、循环状态事务与数值安全优化探索方案

> 2026-12-31 · 独立技术储备 · read-only audit → isolated experiments  
> 适用项目：inkling-4090-engine / CodexGame；当前优先级：Inkling 循环推理与真实 Agent 质量，Qwen4 保持既有计划。  
> 本文综合前一次两位 Astra 6.2 Max 子代理的源码审计结果。所有实验为拟议方案，尚未在本机 RTX 4090 执行；不改变生产服务、模型权重、配置或原台账。

## 1. 执行摘要：应该做什么

NPIR 真正有研究价值的不只是 5090 上的高吞吐，而是把 KV 的 **存储格式、直接读取、状态生命周期及算子变换合法性** 一起设计。对我们的 4090，有三条彼此独立、可逐级止损的路线：

| 优先级 | 工作包 | 预期意义 | 决策 |
|---|---|---|---|
| P0 | N01/N02：真实循环状态事务、前缀恢复、部分接受的专项回归 | 防止多 Agent / 多 pass 在恢复时出现静默错误；覆盖实际执行路径 | 先核对已有覆盖，再补最少缺口 |
| P1 | N03/N04/N05：BC5 signed 纹理的 SM89 可行性、V-only KV 压缩、容量验证 | 在不动 K/索引与专家精度的前提下，探索降低每会话 KV 显存 | 技术储备，先小型微基准，容量触发才投入整模 |
| P1 | N06：轻量数学等价与融合合法性清单 | 降低 Inkling 后续算子融合的错误率，避免重复试验 | 并入现有审查流程，不造新编译器 |
| P2 | N07：真正多序列执行后的动态草稿选择 | 避免批量 verify 的额外工作抵消接受收益 | 仅在已有并发实现/证据后再做离线回放 |

**我的推荐：** 近期优先做 N01 和 N02 的覆盖差集，支持已在进行的 Inkling 实验；N03 可以作为短小硬件 spike，N04–05 后置。Qwen4 不因本报告开启新的加速主线。BC5 不是无损；即使成功也首先是容量优化，不能预承诺解码加速或替代当前 GSQ-RCO 权重。 

## 2. 固定证据与项目约束

| 项目 | 审计基线 |
|---|---|
| NPIR | [were/npir @ e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf](https://github.com/were/npir/tree/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf) |
| 自研引擎 | [inkling-4090-engine @ 92f063c3bfd64de4d0ec0cfb8399351e79082cea](https://github.com/lkyprogramer/inkling-4090-engine/tree/92f063c3bfd64de4d0ec0cfb8399351e79082cea) |
| 实验台账 | [CodexGame v3.0.551 @ 9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496](https://github.com/lkyprogramer/CodexGame/tree/9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496) |
| 目标硬件 | RTX 4090 Ada SM89 24 GiB 级显存，64GB RAM，PCIe 3.0×16，实测 pinned H2D 约 8.1 GB/s |
| 当前模型 | Qwen4-35B-A3B GSQ-RCO 混合 IQ3_S 路由专家、Swift attention overlay、PLE、FP8 KV、现有 DFlash2 草稿；另有 Inkling-2-Mini 原生循环研究路径 |
| 固定原则 | Qwen4 完成已有队列；Inkling 真正的任务成功率、成功时间优先；不为了显存跑分降低编程质量 |

上述是本次审计固定快照，执行前重新记录实际 HEAD 和台账版本，不将快照称为未来最新。若台账出现同机制或同输入实验，直接引用已得结论，不重新跑。上游标注 MITNC-1.1（No Capture），不是标准 MIT，也不能望文生义视为普通非商业许可证；逐文件核实许可证与授权范围，技术概念可重新实现，未经明确许可不要复制源码、测试数据或内核。

### 当前真实状态

* v551 M4c：371/371 请求成功、478 个有效工具调用（有一个名称修复）、HTTP 14/14，12/12 轮确有三个线程；但实际任务只成功 8/12，未达 10/12 门槛，失败主要是内容/格式。后续对照旧 21/24、新 22/24 不能覆盖原门。合计新 M4c+x 1245/1245 请求成功、30/36 任务轮，共九处名称修复。[原始 M4c 报告](https://github.com/lkyprogramer/CodexGame/blob/9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496/ledger/tools/q4/results/q4_codex_client3_20261230/README.md)
* HTTP 三线程交叠不等于 GPU 上同一个 kernel 的 batch=3。不得把调度交叠、session 停放或排队当真并发吞吐。
* Inkling v547 真实同会话 12 轮，后 11 轮平均 TTFT 从 9.721s 到 0.968s，968/968 token 一致，前缀复用 91.84%，新增约 4 MiB。四个 checkpoint 是同一会话的四个历史位置，并非四个独立会话。真正独立主会话与两个子代理的恢复仍值得专项验证。
* Inkling IR0/IR1 已关闭：真实专家回放收益低于门槛。不要借 NPIR 的矩阵合并概念重新全量打开已否决的专家路径。
* 12/30 [研究决策](https://github.com/lkyprogramer/CodexGame/blob/9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496/projects/research/1230/README.md#L38-L62)：真实三会话合计长上下文频繁超过约 470K 才进入容量压力线；首先无损容量方案；已有 FP8 K + 低位 V 及 K6V6+tail 的容量估算。BC5 只增加一种候选后端，与这些方案共用门控，不创建重复测试队列。

## 3. NPIR 源码审计：创新是什么

### 3.1 编译式推理架构

NPIR 将 NumPy 表达式定义转换为硬件无关的带类型 DAG，经数学等价/过程间分析再生成 C99 调度代码和设备算子。不同后端在布局、融合、精度以及同步上不同；CUDA 目标明确为 SM120 NVFP4 / Q8，并有 Metal 路径。因此 NPIR 的设计不是一个可以链接进入 Rust 引擎的通用 SM89 库。

值得借鉴的是编译过程中明确表示 shape、dtype、layout、共享读者、状态副作用、依赖和资源约束。我们的 Rust/CUDA 路径已经有大量针对固定模型的手工专项融合，不需要另写一个整套编译器；把这些信息落实成小型 manifest 和可运行的测试清单即可。

### 3.2 BC5 KV 实际编码，不是视频编码

来源：[编码内核](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/src/target/cuda/qwen4/_kv_bc5_encode.cuh#L7-L89)、[读写布局及纹理视图](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/src/target/cuda/core/_kv_window.cuh#L137-L218)、[注意力读取](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/src/target/cuda/qwen4/_kv_bc5_attn.cuh#L5-L65)。

1. 对每个 token、每个头的 K 或 V 分开处理；K 是 post-RoPE 的结果。
2. 32 个相邻值按奇偶拆成两个 16 值 BC4 signed 块。每块两个 int8 端点、16 个 3-bit selector，合计 8B；两个块成为 16B BC5。每个 K/V head 另有 FP32 peak scale。
3. CUDA warp 软件编码，包括一次 least-squares refinement，最近值选择器使用作者在 SM120a 实测的插值权重 0,6,12,19,24,31,37,43 / 43。不能假定 4090 的硬件 SNORM 插值完全相同。
4. 每页 2048 rows，用 CUDA uint4 surface array 存压缩结果，再建立 signed BC5 texture view、point sampling。逻辑 slot、物理页/数组资源、缩放因子是独立状态；COW 能直接复制压缩 row 和 scale。
5. 读取端 tex2D<float2> 由纹理硬件解码，在 attention 中乘 scale 转 FP16，再进入计算。它不意味着整个 KV 数据都绕过显存，也不意味着硬件直接编码。

因此原先 5090 截图中“GPU 图形模块压缩”更准确的表述是 **CUDA 软件编码 + TMU 解码**。它与 VcLLM 的 NVENC/NVDEC HEVC 路径是两项不同技术。CUDA [texture object API](https://docs.nvidia.com/cuda/archive/12.2.1/cuda-driver-api/group__CUDA__TEXOBJECT.html) 长期支持 BC 资源视图；API 存在不等于目标卡、驱动、graph capture 和写后读同时满足要求，这就是首个硬件 spike 的必要性。

```text
post-RoPE K ── FP8 K + scale ──────────────────────┐  第一阶段 K 不动
              V ── SM89 软件 BC5 encode ── array ── TMU read ── scale ──┐
              原 FP8 / FP16 baseline 保留, 逐页版本化                     │
               QSA/Inkling 现有索引与 pass/visit 寻址 ──────────────────┼── attention
              snapshot / rollback / park 用同一真实逻辑行标识 ───────┘
```

### 3.3 上游数字如何正确解读

| 上游实验（5090） | 结果 | 对 4090 的意义 |
|---|---|---|
| 128K 单流 FP16 → BC5 | resident 22.39→20.51 GiB；decode 336.09→326.36 tok/s（−2.9%）；冷 prefill 6.398→11.051s（+72.7%），GPU prefill 6.10→8.71s | 节省容量，但编码存在实质代价 |
| Dec27 真正 8×192K | BC5+FP16 pooled index 缓存约 11,760MiB；steady 616.4 tok/s（77.1/路），全程 102.4 输出 tok/s；峰值 31,954MiB | 原 8.22GiB 图是优化后组件估算，不是这次全部实际占用 |
| Dec30 真正 8×256K | BC5+INT8 index，NVFP4 权重、无 MTP/前缀复用，2,097,153 输入、1,032 输出；steady 1313.1 tok/s，端到端144.49s，峰值31,296MiB、余814MiB | 8 路独立 KV 可运行的证据；只验证合成检索，不是 Agent 质量 |
| Dec30 Q4Row / NF4 | Q4Row 1339.3 tok/s、29,436MiB、178.26s；NF4 1279.2 tok/s、179.56s | 还涉及权重量化变化，不能归为 KV 单变量收益 |
| 32×256K | 260096 token 共享前缀、每路2048独有尾部；K0=2377、K1=1812、K2=1581、K3=1341 tok/s | 不等于32个独立256K；真正独立容量约67.8GiB并未实测 |
| 12/31 通用 GQA Split-K | MiniCPM5 压缩串行旧实现速度提升约50–62%，仍较原未压缩C1慢约5–6% | Split-K 能降低压缩路径自身开销，不是跨模型的通用提速率 |

固定来源：[128K 单流](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-kv-bc5-xl01.md#L13-L50)、[8×192K](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-kv-bc5-b8-xl01.md)、[8×256K与质量](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-moe-256k-fix-and-precision.md#L48-L117)、[32路MTP](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-mtp32-xl01.md)、[12/31 更新](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/npir-math-equiv-and-fusion-2026-12-31.md#L95-L114)。

**质量边界：** 上游 1792 个得分位置（英/中/代码各256及8K后1024），全词表 FP64 KL，BC5-only 的 PPL 6.3318→6.3303（基本持平），但 mean KL 0.0312、top1 92.19%。随后 INT8 index 相较 BC5+FP16 index 的文档8K部分 KL 0.0186、73/1024 top1 flips；不能叫“逐 token 无损”。8×256K 测试六段内容重复、每路独立六位数字 key，8/8 命中，不代表真实代码修改、工具参数或循环语义通过。权重 Q4Row/NF4/VQ2D 更改另有代码或中文 PPL 回退，尤其不要拿这些数据替换我们的专家量化评价。

## 4. 与现有引擎的真实差别

| 维度 | 现有能力与证据 | 可借鉴的增量 |
|---|---|---|
| Qwen4 KV | 10 QSA 层、2 KV heads、D256，FP8 K/V + per-head f32 scale；已有 raw-tail ring、snapshot/park | BC5 V-only 是一个新 codec；原 index/FP8 K 保留 |
| Inkling | 每次重复执行 visit 具有独立状态；SWA f16 ring、global 可用 KV8；loop 深度是状态布局的一部分 | 在跨 pass、部分 verify、restore 中强制逻辑身份匹配；先 full/global V，禁止直接套 Qwen4 几何 |
| 会话管理 | 显存停放、独立会话请求和部分复用已有；真实 GPU batch 尚需以执行痕迹证明 | 采用 dirty-state 负例与首次后续 step 验证，不重复现有正常正例 |
| 索引 | 已有池化、M1b / raw-tail 环形实验 | 用 NPIR 非对齐恢复测试补验证，不另开 INT8 index 方案 |
| CUDA graph | 手工固定模型的 graph；此前 persistent kernel L3 NO_GO | DAG 合法性和依赖记录，用于未来新融合，不重启 persistent 路线 |
| 投机 | DFlash2 与现有 verify、回滚流程，非 NPIR MTP | 动态草稿的代价模型可离线复用，但绝不直接套 MTP K 数值 |

本地定位：[Qwen4 session 原有 raw-tail 测试](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/qwen4/session/tests.rs#L484-L553)、[Inkling prefix 识别](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/prefix.rs#L139-L169)、[Inkling kv_rows / kv8_slot](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L131-L182)、[Inkling FP8/F16 row stride](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/kernels/src/inkling.rs#L207-L215)。执行时以这些位置作为导航，不把其行号当未来 API 合同。

## 5. 显存预算：相对于自己的 FP8，不相对于 FP16

以下为 payload 理论值（MiB=2^20 bytes）。Qwen4 单 token 跨10个 QSA 层：2 heads ×256 dims ×2(K,V) ×10。FP8 10240B + 160B f32 scale = 10400B；BC5 5120B +160B scale =5280B（每层每个 K/V 264B，K+V为528B）。V-only 7840B。索引、对齐、资源预分配、workspace、graph 及 recurrent state 不在这个公式内。

| 真实逻辑上下文 | FP8 K+V (MiB) | BC5 V-only (MiB) | BC5 K+V (MiB) | V-only / K+V 节省 (MiB) |
|---:|---:|---:|---:|---:|
| 8192 | 81.25 | 61.25 | 41.25 | 20 / 40 |
| 32768 | 325 | 245 | 165 | 80 / 160 |
| 131072 | 1300 | 980 | 660 | 320 / 640 |
| 170000 | 1686.10 | 1271.06 | 856.02 | 415.04 / 830.08 |
| 204800 | 2031.25 | 1531.25 | 1031.25 | 500 / 1000 |
| 三路各170000 | 5058.29 | 3813.17 | 2568.05 | 1245.12 / 2490.23 |

本地 204800 token 的已封存索引约 250 MiB；保持不变则总 payload 从 2281.25 MiB 降到 V-only 1781.25 MiB，或 K+V 1281.25 MiB。不是空出原显存的 75.7%，而是这一 KV+index 组件约 21.9% / 43.8%。NPIR 的 8×192Ki FP16 raw KV+index 33.75 GiB→8.22 GiB 的估算基线不同；7.73 GiB 是压缩 KV，0.48 GiB 是压缩索引。目前不要把它当成可直接在我们的 GPU 获得四倍上下文。

用实际分配公式校正：

```text
peak_total = resident_model + recurrent_state + graph/temporary/workspace
           + sum(actual_allocated_pages_bytes including scale/descriptor/padding)
           + parked_state + allocator overhead
net_saved  = peak_baseline - peak_candidate
```

如果按 2048 行页，容量按 ceil(T/2048) 而非 T，且数组分配 16 个逻辑 slots 会有空槽占用；要求测实际 device allocation 与 NVML 高水位。不能只读取理论页内有效字节。现有 linear buffer / VMM 与 CUDA array 不是同一类分配，数组不能视作无额外代价可迁移的普通设备指针。

Inkling 必须从真实配置取每一种 attention 层和 pass visit 的 heads、D、stride、window、KV dtype，逐 visit 求和。SWA 的真实行数包含窗口和 verify 余量，按当前 round64 规则，不按整个 T 乘层数。只在已经启用 global KV8 的 visit 算候选；不压缩 conv/coda、recurrent controller state 或全套 SWA。若有效 D 不可整除 32，记录 padding，并让微基准显式验证尾部掩码。**没有核实的 Inkling 几何不得填入 Qwen4 的 10 层公式。**

## 6. 设计契约和最小实现界面

目标是独立实验组件，默认不启用。以下是建议的新接口名称，非声称现有 API；实现前结合固定 SHA 的 crate 布局与 AGENTS.md 确认并写入实验 manifest。

```rust
enum KvCodec { Native, Bc5V, Bc5KV }  // Bc5KV 仅研究臂
struct LogicalRow { session_epoch: u64, visit_id: u32, abs_pos: u64 }
struct PageIdentity { alloc_id: u64, generation: u64, codec: KvCodec }
struct StateReceipt {
    model_fp: [u8; 32], layout_fp: [u8; 32], session_epoch: u64,
    committed_pos: u64, draft_identity: u64, loop_count: u32,
}
```

契约：

* 一个已提交的绝对位置，对每个物理 attention visit 必须有唯一合法 row，不能用物理 layer 代替 visit_id。会话切换、回滚、复制必须依据 generation 和绝对位置；已释放页地址相同不得判为同一页。
* K 原精度、index、mask、attention scale、采样、模型权重、tokenizer、chat template、循环次数、草稿配置都必须在 BC5V 主实验中固定。只允许 V codec 改变。复用 fingerprint 必含 codec/layout 与 draft/loop topology。
* 每个未提交 verify 候选只能写入预留或私有状态；接受 a 个位置就仅提交 a 个真实状态，拒绝部分不得泄漏到下一轮和其他会话。
* 纹理读对象与写对象生命周期、事件顺序、stream/graph 兼容须明示。禁止同一次 kernel 依赖 surface 写后未经定义的 texture cache coherence。首版跨明确 kernel/event 边界；所有优化后再证明正确。
* COW 拷贝 bits+scale，截断不重编码幸存 token，dirty tail 不能从 stale prefix 伪造。CPU parking 若需转换资源布局，必须计算 D2H/H2D 与同步成本，并经原 codec 的 byte roundtrip。
* 错误记录、退回 native 是显式路径；有部分状态的失败不能直接继续。用有效 checkpoint 或冷 prefill 恢复，记录 fallback reason。禁止静默将 BC5 页解释成 FP8。
* 建议实验键：NPIR_EXP=0/1，NPIR_KV_CODEC=native/bc5v/bc5kv，NPIR_STATE_RECEIPT=0/1；一律只在隔离测试 runner 消费。首先核对命名不与现有环境变量冲突，不加入生产 unit。

## 7. 工作包与实验步骤

### N00 — 锁定输入与历史覆盖（P0，CPU-only）

目标：消除重跑与混合变量。产物建议放在独立实验目录 `research/npir-sm89/`（不覆盖台账），实验进展用新的记录，不擅自重写原台账。 

- [ ] 获取 engine/ledger/upstream 固定 SHA、许可证、AGENTS.md、模型 GGUF/draft 校验和、量化标识、CUDA toolkit/driver、SM、时钟/温度、服务是否运行，捕获原配置的非敏感 fingerprint。
- [ ] 按关键词查历史：BC5、texture、KVarN、V-only、FP8、Phase、M1b、raw-tail、restore、M4b/c、IR0/IR1、L3、DFlash2、MTP、N-gram；记录已有结果、合同、是否真执行。
- [ ] 建立 coverage TSV：机制、输入、状态路径、历史文档、结果、重测理由。存在等价已通过项直接引用；只新增分支/故障未覆盖输入。
- [ ] 固定公开/合成数据及 seed；真实私有 Agent 回放只在本机按原权限执行，不另上传内容。Python 动态题库需排序与固定 seed/hash，避免早期 benchmark 换题误判。
- [ ] 基线重复 A/A，遵循原合同 self ratio 0.99–1.01；不满足先排除热身、时钟、随机性、后台工作，不做候选对比。

产物：baseline.json、coverage.tsv、run_manifest.json（记录已有合同及版本，且不能放宽原门）。

### N01 — 恢复/尾部回滚的状态正确性（P0）

源头：[NPIR snapshot negative tests](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/tests/cuda_qsa_idx_i8_snapshot.cu#L188-L266)：脏 lane 4096 恢复成功，缺原始 tail 的4095/4094/4093拒绝，4092对齐可重算；ring 检查绝对位置而非槽下标；重写后 bitwise。我们的 Qwen4 已有相似正例/边界，不能宣称存在同一 bug。

建议新增文件（按现有测试框架确认）：`crates/model/src/inkling/prefix_transaction_tests.rs` 或在原模块追加；共享测试 fixture 在 `research/npir-sm89/fixtures/`。不更改生产路径生成逻辑。

- [ ] 构建固定 token 序列、已提交 prefix、尾部 checkpoint；预先记录冷算 oracle 的 token、global KV、SWA 活跃行、conv/coda 等可比较状态哈希。
- [ ] 取 Inkling 实际 ring 长 W 和 write quantum C；覆盖 W−1/W/W+1、2W−1/2W/2W+1、C−1/C/C+1（不要照搬 Qwen4 的4095）。故意使 ring 槽同余而绝对位置不同。
- [ ] 同一源 checkpoint 分叉 A/B，分别追加不同 token；再恢复 A。增加同模型/不同 draft fingerprint、不同 pass count、相同 layer 不同 visit、相同 slot 不同 session_epoch 的负例。
- [ ] 丢失 raw tail、scale、receipt、错误 generation 或不完整 copy 时必须拒绝或者执行明确冷重算；断言无 stale cache 命中。
- [ ] verify 宽1/2/4/8，构造实际接受长度0、1、≥2、全部；在 commit 和 rollback 前后记录可视独立 row identity，回到相同 prefix 后强制输出下一 token 与冷参考一致。该负例可用可控 target mock 首先在 CPU 做，GPU 再用真实 logits。
- [ ] 并发逻辑上安排 main→child1→child2→main，再反序；分别在接受后、未提交、取消、context compaction 的边界触发恢复。禁止把同一源的四个 checkpoint 算作独立会话证明。
- [ ] 在现有路径增加仅测试可见的执行计数：restore_hits/restore_rejected、alloc_epoch、tail_rewrite、pass_visits、verify_width、accepted、fallback；必须看到目标路径实际触发。禁用功能后同一测试应该观察到不同路径/负例，防假通过。
- [ ] 每条正常路径检查 committed token 完全相同、next step 以及后续至少64 token greedy 相同；原状态位相同的 fp8/native 路径应比较活跃 bytes bitwise（忽略未初始化 padding）。采样路径用相同 RNG 状态及原合同验证，不把 greedy parity 当采样证明。

门槛：全覆盖目标分支、0 串会话、0 stale visit，错误请求全部被捕获；既有 test/CI 不退化。只在确有覆盖缺口时实施。发现真实 bug 才独立修复，别与压缩混在同一变更。

### N02 — 真实 Agent 多会话恢复验收（P0）

目的是把 v547 的同会话收益扩展到主 session+两子代理而不偷换成并行 decode 声称。

- [ ] 复用 v547 exact fixture 与当前 Thinkingless 真实工具任务，固定任务组、工具 schema、模型、prompt template、推理强度、上下文上限，基线分别为顺序独立跑 与真实交错跑。
- [ ] 三个不同 thread ID，分别构造独立前缀和近似同前缀两类，包含主会话较长/子会话较短。测试冷首轮、热复用、停放、恢复、取消、工具参数格式、最终交付判定。
- [ ] 统计所有已开始请求，包括跨 session 完成边界的请求；记录 TTFT、TPOT、最长 mid-output stall、P95/P99、prefix reuse、GPU 执行重叠和实际 batch_rows。失败不能排除出耗时指标。
- [ ] 使用现有 M4/TN 任务合同及阈值。Qwen4 M4c 失败为 8/12<10/12，不能用 1245/1245 HTTP 成功替代任务 gate。Inkling 另按当前台账自己的任务合同，报告成功数/总数、时间/成功、工具调用合法率、失败分类和每会话公平性。
- [ ] 无损路径原合同要求 token exact；真实任务使用锁定模型、同强度、同工具。prefix cache 命中降低 TTFT 属于正确收益，decode 只有独立计时变快才算。
- [ ] 在不修改生产服务的隔离端口运行；一旦真实质量失败，优先查 task/format/state 问题，而非压缩或调度扩展。

交付：三条 thread 的脱敏事件表、NVTX或设备事件 trace、逐任务判定 CSV、首次恢复时延分布；明确“交叠请求”与“同一 kernel 多行”的区别。 

### N03 — SM89 BC5 texture microbenchmark（P1，技术储备）

建议新建 `research/npir-sm89/microbench/bc5_probe.cu`、`bc5_reference.py`、`run_probe.sh`。使用独立代码而非拷贝 MITNC 受限源。须先读官方 CUDA texture/surface 说明核实 API 参数；以下是设计建议，不是已编译程序。没有空闲4090窗口时只完成 CPU reference。

- [ ] CPU 编解码 reference：16 signed values/BC4 channel，选择 endpoints+selectors，双通道 interleave 16B，per-head FP32 scale。保留浮点扩展参考和误差报告；不硬编码 SM120a 实测插值表为 SM89 真值。
- [ ] 写入固定 endpoint 和每种 selector；两种端点顺序、零/常量、负满幅、signed clamp、奇偶 channel、NaN/Inf（显式拒绝）、极端 outlier、非32对齐 padding。读取 TMU 真实输出并保存 palette JSON。
- [ ] 单独测试资源创建：cudaArray 物理 uint4、surface write、signed BC5 view、point filtering、坐标与 row stride，独立 page 和 scale。API 失败就标 NO_GO，不用假纹理模拟结果宣称硬件支持。
- [ ] 交叉覆盖2个以上 page、2047/2048/2049 行、多个逻辑 slot、连续多次 overwrite、跨 stream/capture、销毁/重建。计算 sanitizer（适用时）及 CPU reference 对照；0越界/非法访问，不支持的 graph 场景须显式拒绝。
- [ ] 基准形状从本地真实 trace 取 H、D、候选 index count、width1/2/4/8、page locality；对照 native FP8 V、独立 Q4/现有低位V candidate、BC5 software decode、BC5 texture decode，不要只比较 BF16。
- [ ] 分开计 encode、resource allocation、scale write/read、attention read/decode、page copy、host staging、端到端同一次工作量。预分配与冷分配分别记录，测试冷/热 texture cache、随机/聚集选址。
- [ ] 用现有硬件限制：SM89 不依靠 SM120 NVFP4 MMA、TMA 或 Hopper 专属指令；编译 `nvcc -arch=sm_89`，记录 SASS、寄存器、spill、越界。ncu 管理权限受限时使用 CUDA events / Nsight Systems（可用才用）；不修改驱动配置。
- [ ] 输出各 shape median、P95、显存真实分配、error distribution、动态范围；建议候选读路径不慢于 FP8→attention 超过10%，编码和 cold prefill 的预算在 N04 端到端验证。若错位/生命周期错误或收益明显不足，立刻关闭 BC5 路线而保留测试。

建议命令（实际参数以写出的 runner 为准，未执行）：
```sh
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used --format=csv
nvcc --version
nvcc -O3 -arch=sm_89 research/npir-sm89/microbench/bc5_probe.cu -o /tmp/bc5_probe
/tmp/bc5_probe --case palette
/tmp/bc5_probe --case page_roundtrip
/tmp/bc5_probe --case perf --seed 20261231
compute-sanitizer --tool memcheck /tmp/bc5_probe --case page_roundtrip
```
这不取得 GPU 窗口授权，不停止线上服务。

### N04 — V-only 模型集成设计（P1，N03且容量门通过后）

不另写全局 KV 管理器。建议新 codec adapter 接入原 storage interface；现有文件定位见第4章；新增 `crates/kernels/src/kv_bc5.rs` 以及相邻 CUDA 实验内核只作候选组织方式。需要独立 worktree、现有测试优先、明晰 reviewer gate；先一层、再多层、再全模型。 

- [ ] 用同一模型采集固定真实 Q/K/V trace（合成数据先行，公开任务可作第二阶段）；固定原 K、index、query、mask、order。比较原 FP8 V、现有低位V、BC5 V-only，保存 per-head/visit V 重构误差、attention output 绝对/相对误差和 outlier 分布。
- [ ] 在一个 global/QSA visit 做 V-only 影子计算，不驱动生成；验证 event/graph 前后、历史写、verify 拒绝时的 output 和 scale。BC5 codec 的自身往返必须一致；与 FP8 之间允许有损、不能要求所有 logits 位相同。
- [ ] 扩为按 layer/visit 显式 allowlist，初始只在一组代表性层；单独记录每组造成的 KL、top1、margin、任务差异。任何关键层异常用 native，**不能** 为腾显存而随意低精度。
- [ ] 与原 FP8 同一个 run manifest 的真实工作量做 ABBA；日志含码本/scale、codec 页、committed row、峰值/实际分配、P50/P95、encode 花费。若保留精度尾部，先作为独立后续臂：固定 V-only 块格式、只加入既有 KVarN tail 边界合同，不能同时改 K、index、tail。
- [ ] 测 sequential prefill、chunk、prefix restore、park/copy、draft verify 和下一 token；负例用 N01 的既有覆盖，外加 codec fingerprint 混用、partial compressed page、restore 时资源 generation mismatch。
- [ ] 对 Inkling 一定按实际 visit 而非物理层；R2 与 R3 单独固定，不把两个不同深度的分布比较归因 BC5。先 global KV8，SWA/conv/coda 不动。
- [ ] 独立 A 组 native、B 组现有 V-only candidate、C 组 BC5 V-only；若算法 C 不能胜过 B（同质量、同实际并发容量条件下）就选 B。BC5 K+V 仅在 C 质量通过但容量仍不足时才讨论；先冻结主分支。

### N05 — 容量、长上下文及质量门（P1）

N04通过后由专门实验窗口做。**不要求强制预留4GB**，按真实活跃峰值、graph、请求尾部和应急回滚余量决定。容量目标是减少昂贵的 park/restore 或新增实际可用会话，而不是单纯把自由显存写大。

- [ ] 先确认是否触发现存容量瓶颈，查看三会话合计 token 分布是否频繁超过约470K、实际 allocation fail/swap-out、实际时间占比。否则 HOLD（储备），不消耗在线实验预算。
- [ ] 在真实 8K、32K、128K、170K、200K（在模型/服务允许范围内）分别测 C1，C2/C3 选128K/170K和长主+短子，保留所有请求失败与延迟。204800上限仅在原配置允许时使用。
- [ ] 相同权重、相同草稿/verify策略、相同 reasoning effort（Qwen4默认 xhigh）、相同上下文；固定短工具交互、长代码检索、相似文件名定位、长依赖多步编辑、中文/英文、结构化参数输出，防止只用容易的合成 key。
- [ ] 先 logit 校验：同一 teacher-forced prefix 计算全词表 KL（报告平均、P95/P99，单独 high-margin flip），NLL/PPL、top1、tool 名称/JSON/整数精度。抽样 positions 明示，不以 PPL 持平覆盖高置信翻转。
- [ ] 使用现有 TaskBench 合同：bitwise 路线 ABBA，小数值变化加 real2，行为变化加 real3；遵循现有实际门，比本文建议数值更严格则从严。三会话必须分别报告，而非聚合隐藏低速或失败会话。
- [ ] 拟议新增 capacity gate：三路170K V-only 理论节省1245MiB，实际 high-water mark 至少节省约1GiB或证明同等峰值下多一个真实可用会话；200K单路至少节省400MiB。未达到说明数组/临时区吃掉收益。
- [ ] 拟议 latency gate：无容量压力 C1 decode p50 ≤+3%、p95 ≤+5%，冷 prefill ≤+10%，三路有压力时为同 SLA 下任务完成时间改善≥15%或者真实避免 swap/recompute；一旦容量明显获益但冷 prefill 超门，高层决策仍需另审，不私改 gate。
- [ ] 拟议质量 gate：不降低原合同成功门；建议任务准确率配对95% CI 下界不低于−2pp（不足样本不能宣称非劣），工具名称和 schema 0新增错误，高置信关键答案/工具参数不得新增失败，独立近名检索与历史难例通过。仅凭合成检索通过不得晋级。
- [ ] 完整显存实测、夜间长跑稳定性（获准后）、故障恢复、原配置回退；不得直接生产部署。若任何硬门失败则保持原 codec 并封存 negative result。

### N06 — 数学等价 / 融合合法性的轻量机制（P1）

来源：[math_equiv.py RMS gamma 禁止吸收入量化权重](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/python/npir/dag/math_equiv.py#L639-L705)、[不同 NVFP4 global scale 拒绝合并](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/python/npir/dag/math_equiv.py#L899-L935)、[fusion_domain.py](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/python/npir/codegen/fusion_domain.py#L298-L389)。上游的 NumPy 容差和局部性质检查不是整模 bitwise 证明。

建议产物 `research/npir-sm89/fusion_contract.schema.json`，在现有 CUDA kernel review/selftest 前读取它，不引入大型依赖。模板字段：

```json
{
  "candidate":"example",
  "baseline_sha":"fixed",
  "tensor_roles":["q","k","v"],
  "shape_domain":{"verify_width":[1,2,4,8]},
  "layout_version":"fingerprint",
  "readers":["producer","consumer"],
  "state_effects":["read","write_pending","commit"],
  "numerics":{"precision":"native","accumulation":"unchanged","contract":"bitwise"},
  "sync":{"scope":"cta-or-existing-kernel-boundary","ordered_axes":["loop","position"]},
  "resources":{"regs":"measured","shared_bytes":"measured","spill":"measured"},
  "fallback":"baseline",
  "proof":["negative_case","path_counter","ABBA"]
}
```

- [ ] 在未来一个真实拟改的 Inkling fusion 中填写合同；不选 IR0/IR1、persistent megakernel L3 已结案候选作为新重复课题。
- [ ] 对照共享读者、别名读写、量化 scale、舍入时机、循环顺序、reduction 范围、CTA/grid barrier 与动态 shape。每个声称等价的变换列出反例；若 factor 吸收导致 quantization code 改变则标有损。
- [ ] 构造 K32 小块反例与不同 scale 的 sibling projection；证明检查能拒绝“数学等价但有限精度不同”或共享读者被污染。对真实 kernel 仍需额外 GPU bitwise/replay gate。
- [ ] 自动落盘启动/结束 shape、kernel path hit、round_count、state receipt；核对 1/4/8 verify 与真实并发 workload，不以 launch 数降低证明性能。
- [ ] 只有能明确减少错误审查或提高回归覆盖，才保留 schema；不引入 NPIR 编译器，不改变已有模型执行器结构。

### N07 — 草稿宽度的动态策略离线评估（P2）

上游 32路共享前缀 MTP K0 13.46ms；K3 verify width=4、B32×4=128 rows，57.06ms、每轮每路2.39 emitted token、acceptance46.4%。要追平 K0 所需 57.06/13.46≈4.24 emitted/轮，超过4这一轮最大值，所以在该工作负载上关草稿反而合理。上游 K3 并非全样本 exact，K3 29/32 与 K1/2 30/32 parity，格式17/32；不能据此放松自己的语义。

该思路可转化为同一 workload 下的代价函数：

```text
useful throughput = sum(committed_tokens_across_sessions)
                  / (propose + verify + commit + sync + scheduling)
minimize seconds_per_success subject to correctness, TTFT, per-session fairness
```

- [ ] 在真正同时执行多序列的 GPU 路径已有 trace 后，再提取现有 DFlash2 / Inkling 草稿宽度、每轮实际接受数、propose/verify/commit耗时、前缀长度、每路输出 stall、失败。
- [ ] 离线 replay 对比原策略、无草稿、已有合法宽度的 lookup policy；依真实 request 级时间和公平性做估算，保留未完成请求，不把理论批次乘法当实测吞吐。
- [ ] 动态选择只发生在已提交事务边界；不能在 verify 中途变宽，不改变贪婪/采样合法性。用已存在草稿状态隔离和原模型 rollback 证明。
- [ ] 如预测提升≥10%且真实 GPU 同步 batch 路径已存在，才申请隔离 A/B 验证；低于门槛保留原规则。Qwen4 当前主线不新增并发/投机重构。

## 8. 总实验矩阵

| ID | 变量（其他全锁定） | 数据 | 主要观测 | 停止条件 |
|---|---|---|---|---|
| S01 | native snapshot 正/负例 | ring/quantum 边界，pass/visit | path hit、state hash、next token | 串会话/错误命中 |
| S02 | verify accept 0/1/≥2/all | w1/2/4/8 | committed rows、rollback | 任一状态残留 |
| S03 | 主+两子代理 | 独立/共享前缀，真实多轮 | success、TTFT、stall、GPU batch evidence | 违反既有任务合同 |
| H01 | signed BC5 palette | 8 selectors、正负极端、两 endpoint 顺序 | SM89实读 vs reference、非法值 | API失败/未定义读取 |
| H02 | texture resource/graph | page边界、多slot、重复覆盖 | memcheck、stream/graph、实际 allocation | 生命周期错误 |
| H03 | FP8/Q4/BC5 SW/TMU | 实际width/selected rows | encode、read、attention时间 | 明显落后且无容量价值 |
| Q01 | V-only codec | 固定 Q/K/V trace，逐visit | logit KL、high-margin flips | 关键错误 |
| Q02 | 单层→allowlist→global V | native/已有候选/BC5 | 真实 allocation、质量与延迟 | 任一硬门失败 |
| Q03 | 可选 precision tail | 固定Codec，过环/quant block边界 | rollback、额外MiB、质量 | 无净收益 |
| E01 | C1/C2/C3 | 8K–200K、真实长主+短子 | peak VRAM、TTFT/TPOT、重算/park | OOM、质量回退 |
| E02 | 原 TaskBench 真实任务 | 固定 seeds、同模型/强度 | paired success、s/success、tool errors | CI跨门或新增关键错误 |
| F01 | fusion contract | 共享reader/scale/loop依赖反例 | reject、原合同回归 | false pass |
| D01 | 草稿 policy（离线） | 真批量 trace（条件） | emitted/round、s/success | 预测不足10% |

### 统一计量协议

1. A/A 先复现；ABBA 随机化反转，至少5个配对 run，正式任务重复按台账现行合同，温度与 GPU clocks 记录；固定 warmup，不混入冷加载统计。
2. 同时报告 GPU events（prefill/decode/verify/encode）和 wall-clock（TTFT、工具、排队、恢复）；不能拿 64-token 短 steady 解码与完整 Agent 的秒数比较。
3. 任务失败也计入 total wall，`seconds_per_success = 全部尝试总秒 / 成功数`（0成功记为无穷/不可通过），给出 numerator、denominator。各任务 paired bootstrap 或适合二元结果的 paired CI，重采样任务而不是 token。
4. 吞吐区分 per-lane 和 sum；请求提交数、有效 GPU batch/rows、GPU overlap 时间明确分别记录。公平性至少各会话输出数量、最大连续停顿和 P95/P99。
5. 质量数据应锁定完整 prompt/token 哈希，避免模板变更、生成题 seed 漂移。精度对照小样本只作诊断，不能宣称任务质量等价。任何阈值修改都在查看候选结果前记录；不得事后补门。

## 9. 执行顺序、分工与工程预算

| 阶段 | 依赖 | 人/Agent任务 | 建议时间预算（工程估计） |
|---|---|---|---|
| 0 | 无 | N00锁定快照、coverage差集 | 0.5–1天 CPU |
| 1 | 0 | N01最少新增 negative; N02实际独立状态验收 | 1–2天，GPU按获准窗口 |
| 2 | 0 | N03 CPU reference与SM89 spike，可以与阶段1 CPU部分并行 | 0.5–1天，限定短GPU窗口 |
| 3 | 2 PASS、容量触发 | N04单变量影子/一层到global allowlist | 2–4天 |
| 4 | 3 PASS | N05完整任务、显存、并发矩阵 | 1–3天（依GPU可用性） |
| 持续 | 0 | N06未来改造审查附加项 | 每个候选额外约0.5天 |
| 条件 | 真batch证据 | N07离线再决定是否测 | 0.5天CPU起 |

可派发：A负责 N01/02（Rust状态和 Agent 测试）；B负责 N03（独立 CUDA spike）；C负责 N00/05（台账、指标和统计）；审查Agent独立校验测试是否真触发、回归结果及许可证。N04 由一位拥有接口责任的实现者完成，不同时改共享代码。各自 worktree、独立 commit，禁止自动 merge/部署。若现有 Inkling 工作正在占GPU，阶段2只做CPU，停止到明确空闲/批准窗口。工程时间是上限估计，不是已经启动或保证完成的日期。

## 10. 风险、回滚与最后决策

| 风险 | 检测 | 回滚/止损 |
|---|---|---|
| TMU插值不一致或无可用视图 | H01实际palette/raw bits | NO_GO，保留原 FP8 |
| 写后读、graph、资源 lifetime | H02、memcheck、事件顺序、page identity | native路径 / 冷恢复；禁止 silent recover |
| 准确率被PPL掩盖 | Q01、E02配对难例、tool validation | 取消codec；不能改低思考强度来补延迟 |
| 资源池空预留抵消压缩 | 实际 NVML/allocator high-water | 不做整模，保留现有 V-only候选 |
| 前缀复用或park的重编码漂移 | S01/S02、bits+scale复制 | invalidate候选cache，native由原checkpoint恢复 |
| 真实batch证据缺失 | trace/实际rows | D01仅离线储备，不实现scheduler |
| 许可不兼容 | 固定commit LICENSE和文件header | 独立重实现、按许可要求审查，禁止复制 |

所有实验默认关闭。阶段验收不等于生产授权：保留现有 binary/config/模型及服务；实验进程退出、删除或隔离实验 cache、恢复 native runner 并执行现有 smoke/回归；如果有新格式持久化，必须版本隔离，不允许旧代码误读。必要时记录失败原因、硬件/对照、负结果和终止日期。原台账不可改写以迎合新结果。

**GO / HOLD / NO_GO：**

* N01/N02：真实状态专项覆盖是当前最值得落实的方向；只有覆盖差集存在才 GO。
* N03：限定时长微基准，作为储备可先 CPU reference。纹理支持、正确性、真实速度至少一项硬门不满足即 NO_GO。
* N04/N05：容量触发 + N03 PASS + 现有 V-only 方案对照，缺任一 HOLD。BC5 不胜已有候选就不晋级。
* N06：作为未来新融合的附加审查项，不成立独立重构项目。
* N07：没有 GPU 真批量执行则 HOLD，不为外部报告另开调度改造。

最终目标不是“4090 复制5090的跑分”。而是让 Inkling 在原生循环多 visit、长上下文及真实子代理下正确地恢复状态，且在容量成为实际瓶颈时，用一项可以测清楚的低位 V 存储节约显存。将空出来的空间是否用于更多会话或者专家精度提升留给后续独立实验，不能同时换专家模型与 KV codec。

## 11. 交付物清单与验收记录模板

```text
research/npir-sm89/
  README.md                   # 固定来源、阶段结论、未执行项
  baseline.json               # commit/driver/model/draft/config fingerprint
  coverage.tsv                # 已有实验与新增覆盖差集
  run_manifest.json           # 数据hash、seed、硬门、启用flag、实际执行条件
  fixtures/                   # 合成/公开数据或私有fixture非敏感引用
  microbench/                 # CPU reference, independent SM89 probe
  results/
    state_receipts.jsonl      # 绝对row、visit、generation、commit
    palette.json              # SM89硬件实读
    timings.csv               # 单项和端到端，全部请求
    memory.csv                # actual allocations、NVML peak、padding
    quality.csv               # paired logits/task outcomes
    task_summary.md           # PHASE PASS/HOLD/NO_GO
  fusion_contract.schema.json # 轻量审查附录
```

建议机器可读 run summary 字段：run_id、parent_baseline、engine_sha、ledger_sha、model_sha、draft_sha、codec、context、loop_count、request_id_hash、thread_id_hash、actual_rows、prompt_tokens、generated/accepted、path_hits、prefix_bytes、allocated_bytes、peak_mib、pre/verify/decode/encode/copy/queue ms、TTFT、max_stall、tool_ok、task_success、fallback_reason、artifact_hash。不得记录真实密钥、工具隐私响应或未经授权任务原文。

每阶段结果必须有测试命令、exit code、固定提交、对照分母、置信区间、所有失败、真实资源消耗、触发 path 的计数、结论和下一步。不要在没有 SM89 运行证据时写“4090 已验证”，也不要用理论显存表替代实际 admission gate。

## 12. 固定参考索引（源码与证据）

- [NPIR 仓库及许可证根目录](https://github.com/were/npir/tree/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf)
- [BC5 CUDA encode](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/src/target/cuda/qwen4/_kv_bc5_encode.cuh#L7-L89)
- [CUDA window/array 及 BC5 view](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/src/target/cuda/core/_kv_window.cuh#L137-L218)
- [BC5 attention](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/src/target/cuda/qwen4/_kv_bc5_attn.cuh#L5-L65)
- [QSA snapshot 负例](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/tests/cuda_qsa_idx_i8_snapshot.cu#L188-L266)
- [MTP-04/BATCH-05实际路径](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-moe-256k-fix-and-precision.md#L25-L36)
- [128K单流报告](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-kv-bc5-xl01.md)
- [8路报告](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-kv-bc5-b8-xl01.md)
- [精度和256K报告](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-moe-256k-fix-and-precision.md)
- [32路共享前缀/MTP](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/qwen4-mtp32-xl01.md)
- [12/31 math/fusion update](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/docs/reports/npir-math-equiv-and-fusion-2026-12-31.md)
- [math equivalence](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/python/npir/dag/math_equiv.py)
- [fusion domains](https://github.com/were/npir/blob/e7027001c8e8ea9ba0e19bb27a049e8f689ce1bf/python/npir/codegen/fusion_domain.py)
- [CUDA texture objects API](https://docs.nvidia.com/cuda/archive/12.2.1/cuda-driver-api/group__CUDA__TEXOBJECT.html)
- [本地 Qwen4 session tests](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/qwen4/session/tests.rs)
- [本地 Inkling prefix](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/prefix.rs)
- [本地 Inkling state layout](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs)
- [本地 Inkling kernel layout](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/kernels/src/inkling.rs)
- [v551 M4c实测](https://github.com/lkyprogramer/CodexGame/blob/9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496/ledger/tools/q4/results/q4_codex_client3_20261230/README.md)
- [12/30 现行研究决策](https://github.com/lkyprogramer/CodexGame/blob/9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496/projects/research/1230/README.md)
- [实验台账固定版本](https://github.com/lkyprogramer/CodexGame/tree/9f4aac4025e6c8a9fbd6d40b27fc7dac11b86496/ledger)

> 本文为探索设计和审计报告，非已实施优化；未启动GPU、未改变生产环境、未修改原台账。
