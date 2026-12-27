# Sneo × Inkling / Qwen4：SM89 独立后续探索方案

**版本：2026-12-25 · v1.0 · 状态：研究交接，尚未执行 GPU 实验**

> 面向后续接手的工程 Agent。本文基于此前 Astra 6.2 Max 源码审计及本次重新核验的固定版本。它不是上线批准，不是已验证加速结果。优先做证伪成本低、不会改变目标模型语义的工作；不挤占 C32 论文实验和现有 Qwen4 生产安排。
>
> **Goal:** 减少 Inkling 重复循环消息计算的启动/访存成本，并为有限行预算的树状投机验证建立可信 oracle；仅在未来需要时评估超显存模型的异构专家调度。
>
> **Architecture:** 保留 Astral 的权重表示、每 pass 状态、现有 CUDA Graph、事务以及 DFlash2/DSpark，先在 CPU 与微基准验证局部替换，最后在独立工作树做同身份 A/B。三个研究子项目互相独立，不强行合并。

## 0. 执行摘要与优先级

| 项目 | 价值所在 | 首个交付物 | 启动条件 |
|---|---|---|---|
| **SN01 · P0** Inkling 全共享层 message mix 批处理 | 同一 pass 的前一轮 bank 不变；降低每层分别启动和重复读状态的成本 | bank 生命周期证明、现有 mix 热点占比、R2/R3 小行数逐位等价原型 | CPU 检查马上可做；GPU 仅安排独立空闲窗口 |
| **SN02 · P1** 树状草稿概率和状态 oracle | 利用少量验证行容纳有价值旁支，保证真实采样及 KV/GDN/卷积/PLE 的事务正确性 | ≤8 行 CPU 联合概率 oracle 和反例测试 | 直接并入既有 SD00 方向；无须新 GPU 实验 |
| **SN03 · 条件项** 冷专家按批归属 CPU/GPU | 未来超显存 MoE 避免相同专家两边重复传输和解码 | 资源模型、合成路由+PCIe/CPU 对照合同 | 只有新大模型无法全 GPU 常驻且已排入正式探索才开启 |

**首选 SN01 的低成本实现 A：复用现有 `astral_ink_mix` 的数学和线程内归约，把同一 pass 的 12×4 个独立 query 合成一组；而不是照搬 Sneo 两阶段权重预计算。** 后者是对更大 prefill 有利的候选 B，需通过实际测量选择。如果收益上界不足 3%，只保存分析与回执，不进入大改造。

**首选 SN02 的 CPU 版本不是训练新的 644 参数规划器。** 先验证树采样不变分布、分支隔离以及有限预算的边际价值，再判断是否投入 GPU 树 verify。当前 Qwen4 生产是线性 DFlash2 + C3a 合并验证，已有良好性能与较严格的正确性约束。不要为了 Sneo 的 benchmark 开启 16/32 行、降低模型质量或缩短上下文。

## 1. 源码身份、项目约束和现有实验

### 1.1 固定版本

| 仓库 | 分支或快照 | SHA |
|---|---|---|
| [Sneo（原审计）](https://github.com/oscarsantanaarias/Sneo/tree/79fdd46196c7f45308e9b36f8b1ab6f03acc7219) | 审计快照 | `79fdd46196c7f45308e9b36f8b1ab6f03acc7219` |
| [Sneo（本次核对）](https://github.com/oscarsantanaarias/Sneo/commit/99c987fec6705916ab2479c1fff3a06e1b23b634) | HEAD | `99c987fec6705916ab2479c1fff3a06e1b23b634` |
| [用户引擎](https://github.com/lkyprogramer/inkling-4090-engine/tree/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4) | main | `2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4` |
| [实验台账](https://github.com/lkyprogramer/CodexGame/tree/3eb3c56c9b8c294fb8b121b007cbcba427b16992) | 4090-report | `3eb3c56c9b8c294fb8b121b007cbcba427b16992` / v3.0.508 |

本次复核 Sneo 最新 HEAD 的 `inkAllMsgDots` / `inkAllMsgWeights` 仍在 `src/inkrun.h:882–883`，`src/drafttree.h`、两个 tree 检查工具的 Git blob 与原审计一致。`src/gpumodel.h` 有新提交，原 `sides[e]` 逻辑现位于 6197–6224 一带。本文引用最初审计链接保证行号可复核。最新提交还增加 Hy4 CPU dot 优化；若 SN03 未来开启，需重新核对 CPU 指令集，不能假定新 AVX-VNNI 实现可以直接在 Xeon 4216 的指令集上运行。

**执行前重新获取 HEAD 和目录树**，记录差异；如果任一候选已在新版本实现或已结案，更新合同，不重复跑。本文不生成新台账编号，SNxx 是本计划的临时任务 ID，正式编号由维护者批准后登记。

### 1.2 本机真实约束

- RTX 4090 24 GB，Ada SM89；PCIe Gen3×16，历史实测 pinned H2D 约 8.1 GB/s；板卡历史实测显存带宽约 946 GB/s。CPU Xeon Silver 4216 16C/32T，约 62.5 GiB 可用 RAM。不要将 3090+i9 DDR5、H100 或 5090 的吞吐直接搬过来。
- Qwen4-35B-A3B 现用 GSQ-RCO 混合精度，路由专家常驻 GPU；PLE FP8 表在主机内存，历史容量约 19.07 GiB。生产 context 上限 206,848，Pi/Codex 默认 xhigh。QSA 的 FP8 K/V、稀疏索引与 PLE 不能在本研究中降级。
- v3.0.508 新草稿 Q6 + 私有 T3，PREFIX_FIRST / IDX_FUSE / GDN_FUSE / ATTN_FUSE / DRAFT_ATTN_TC / DRAFT_FUSE / DRAFT_PAR 已上线。上线检查 12/12、剩余显存 1,715 MiB；真实线上收益尚未测量。[部署回执](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/tools/q4/results/q4_n24_deploy_20261224/README.md)；[v507 候选门控](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/tools/q4/results/q4_next24_20261224/README.md)。
- v507 102 条独立 Pi replay 每 token 耗时比 0.904，95% CI [0.863, 0.943]，较早基线的另一次对照也改善约 9%；360 requests 和 170 held-out sessions 均支持方向。不能在新候选里拿更老的数字作为当前基线。
- Inkling-2-Mini 原生 24 物理层：6 prelude + 12 core × R + 6 coda。R1/R2/R3 分别 24/36/48 次访问。C32 将 R3 教师信息蒸馏到 R2 controller，实验应保留独立模型身份；R2 与 R3 不是同一分布，不能要求二者逐 token 相同，只能要求**同一 pass 数和同一权重下新旧实现一致**。

### 1.3 已有台账与防重复矩阵

| 已有路径 | 核实 / 约束 | 本次只新增 |
|---|---|---|
| Inkling K22-I | 已合入 controller apply + rms_q8、删不必要中间物；32K prefill 4.487→4.413s，约 −1.65%，G2 PASS | 前一轮固定 bank 的 48 个 message query 综合调度；不重做 K22-I |
| Inkling T53 / K23 | 已有 GPU 间隙、profile、plain/spec 对照与固定成本方法；不能把整个 CUDA Graph 的开销归给一个 kernel | 以真实 mix 专项测量证明 SN01 上界 |
| Inkling T55 | 已研究按 chance 和上下文截取线性窗口；长上下文规则有独立门 | SN02 保持既有强线性基线，树只是分配行的新拓扑 |
| Qwen4 L3 | persistent 去同步部分按门 NO_GO，不重开；C3b 宽行 >8 关闭 | ≤8 总行的树/线性对照；不是 persistent 或宽 verify |
| Qwen4 v507 block judge | 离线最好约 +1.20%，不够 1.5% 门，已关 | 不重复训练原 block judge；仅当**旁支**反事实可观测且上界≥5%时继续 |
| Inkling C32 / R2-DFlash2 | 目标质量仍待完整多 token 验收，固定 tap 和模型身份；不可用 R2 代替 R3 验证结果 | SN01 可单独验证标准 R3/R2，不以 C32 质量结果背书 |
| Glimmer v484 | 66/72 vs Qwen4 64/72，失败计入后期望 363s vs 291s；既有替换门约 247s | Sneo Glimmer tree 提供测试参考，不重开 G4 模型移植 |
| Qwen4 C2/C3a | 合并多个会话的独立链，现有行上限；单任务恢复/吞吐已验证 | 分支是同一会话的反事实状态，不与跨会话拼接混为一谈 |

台账源：[07_tasks.md（K22-I、T53/T55、L3、Glimmer 等记录）](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/docs/07_tasks.md)；[Qwen4 极限计划](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md)。历史数字只用于规划门限，不能代替实验当天的同身份配对。

## 2. Sneo 的性能与源码证据该如何解释

Sneo 是独立 C++/CUDA 引擎，原作者测试平台主要为 Windows RTX 3090、i9-12900K 和 96 GB DDR5。短提示、thinking off、约 32K context 配置、通常最多 300 输出 token；不同架构/精度/草稿不具备横向归因条件。

| Sneo 公开数据 | 代码生成 tok/s | 普通文本 tok/s | prefill tok/s |
|---|---:|---:|---:|
| Qwen4 UD-IQ3_S | 252 | 170 | 4,408 |
| Muse Glimmer Q4 | 257 | 131 | 1,922 |
| Inkling UD-Q4_K_XL，无草稿 | 111 | 121 | 2,035 |
| NemoChonk 95B IQ3_XXS | 110 | 95 | 1,166 |

[原始 benchmark](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/docs/BENCHMARKS.md)。Sneo 的 Glimmer tree 对无草稿约 225 vs 54 tok/s 不能证明相对高性能线性草稿有相同比例收益；Sneo Qwen4 路径仍是线性，Inkling `forwardInk` 拒绝 `everyRow` 批量 draft verify（[src/inkrun.h:932–935](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/inkrun.h#L932-L935)）。Sneo 的普通 prefill tiled 改进也不等于循环消息预计算的独立收益。

## 3. SN01：循环消息批处理（优先）

### 3.1 为什么这是一个明确、可逆的技术点

本机 `forward` 在每个额外 pass 开始时，从上轮 block 列表抽取前一轮 message bank 索引，复制上轮末尾 `s.cur` 到 `s.bank_out`，再把当前 `s.cur` 恢复成固定 prelude。然后逐层：

```text
for pass > 0:
    old_indices = blocks[prelude_blocks.len()+1 ..]
    bank_out    = last_pass_output
    cur         = prelude
    blocks      = prelude_blocks.clone()
    for li in 0..12:
        msgs = mix(bank[old_indices], bank_out, msg_query[li])
        execute layer(li, msgs, current_cur, current_blocks)
```

[本机 inkling.rs:1716–1746](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/inkling.rs#L1716-L1746)。当前 `next_row` 单调增加（[2383–2408](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/inkling.rs#L2383-L2408)），新 block 输出进入新槽，不是对上轮 rows 原地覆盖；同一 pass 的 query 固定为每层 4 个（Q/K/V/FFN）。正常路径因此具备预先计算所有消息的依赖条件。调试影子 coda、early-stop（DIAG_LIMIT）、probe/taps、verify rollback 是例外审计点，不得无验证启用。

Sneo 的 [inkChunk:871–887](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/inkrun.h#L871-L887) 把 `prevBlock` 和 `prevH` 复制出来，`inkAllMsgDots` 先计算所有 layer 的 dot / scale partial，`inkAllMsgWeights` 计算全部权重，随后每层 gate 使用对应的消息。它没有使当前层的 gate 脱离当前 hidden state；只提前处理上一轮固定信息。local 与其共同点是数据依赖，不意味着 state ABI 相同。

### 3.2 数学合同

按本机 [astral_ink_mix](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/kernels-src/cu/inkling.cu#L76-L146)：
令 s_0...s_(N-1) 为上一遍选中的 bank 行，最后一行为 bank_out；对 token t、物理层 l、4 个控制端口 j 分别：

- a_s = rsqrt(sum(s²)/d + 1e-6)
- z_s = dot(q_lj, s) × a_s × rsqrt(d)
- p_s = exp(z_s − max z) / Σ exp(z − max z)
- out_lj = Σ (p_s × a_s) × s

原实现先把 RMS 系数折到 softmax 权重，再逐状态 FP32 FMA 叠加。保持 max/sum、warp/shuffle、跨 warp 归约顺序和 FMA 顺序；不换成 BF16/FP16 矩阵乘，不提前算 controller 的 gate(x,msg)。现有 [InklingOps::mix](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/kernels/src/inkling.rs#L304-L339) 已支持任意 nq、grid=(nq,ntok,1)，且实际 block 按 dim 算 (2304/4=576 threads)，CUDA 源注释“256 threads”不能替代 wrapper 实际配置。

### 3.3 四个主消融臂（不同时变多个因素）

| arm | 做法 | 风险/价值 |
|---|---|---|
| A0 | 当前逐层 mix，原权重/精度/图 | 基线 |
| A0b | pass 开头只计算一次每个 state/token 的 inverse RMS；各层仍使用原 query dot、softmax 与 ordered FMA | 13 次 launch 对原 12 次，隔离共享算术的收益；保持同一 block/归约顺序，不能预先把整个向量归一化再计算 dot |
| A1 | 将 12×4 query 按原层序拼接一次；小 batch 在每个 pass 开头一发复用相同 kernel body，输出可为 layer-major | 不改归约；48 CTAs/单 token 对原4 CTAs/层，提高并行度；最简优先 |
| A2 | 一次算全部状态 RMS 和 dot，再算权重；分 A2a（逐层独立 apply）与 A2b（将 apply 融入现有 gate consumer） | scratch 小，可能适合大 prefill；A2a 一阶段预计算+12 apply=13 发、两阶段=14 发，反而多于原12 发；A2b 必须实际去掉 apply 发射才可归因启动收益 |

A0b 的动机：以 12×4 个 query/token CTA 分别计算相同 state 的 inverse RMS 是现有本机事实，不是 Sneo 在本机实测的收益。共享 RMS 应缓存每个 state/token 的 FP32 系数，保留同 block size 与原归约、exp/softmax、系数舍入、按状态顺序 FMA。禁止先对整向量乘 RMS 系数后再做点积（浮点顺序不同）。A0b 的耗时和 A2a/A2b 分开记，不能把节省算术冒充减少 launch。

A1 推荐先只覆盖 `ntok=1`，成功才扩到 verify 2/4/8，再决定是否覆盖 prefill。若复用现有 mix 输出 token-major [t][48][d]，必须为所有 controller 消费者正确传入 48d stride 和各 layer offset；不能继续假设原 4d stride。更稳妥的等价变体是新 kernel 输出 [layer][token][4][d]，每层切片可直接喂原 4d stride；保持 query block math 不变。**不要用 12 次独立 D2D copy 抵消省下的启动次数。**

本机控制器消费位置：[Q/K/V ctrl_multi、ctrl_t](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/inkling.rs#L2121-L2173)；[FFN 第4端口](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/inkling.rs#L2429-L2440)。probe `msg_mix.out` 也须读取对应层的切片，不要让它误读 batch 起始层。

### 3.4 容量与性能上界：先算后跑

固定 d=2304、L=12、Q=4、FP32 消息输出字节 = T×12×4×2304×4 = 442,368×T：

| 同时 token 行 T | A1 全物化输出（总） | 仅单层旧 msgs（总） | A1 新增相对单层 |
|---:|---:|---:|---:|
| 1 | 432 KiB | 36 KiB | 396 KiB |
| 4 | 1.6875 MiB | 144 KiB | 1.546875 MiB |
| 8 | 3.375 MiB | 288 KiB | 3.09375 MiB |
| 256 | 108 MiB | 9 MiB | 99 MiB |
| 2048 | 864 MiB | 72 MiB | 792 MiB |

上表只是消息缓冲；拼接后的 query 权重若不能复用原存储，每套额外 432 KiB。必须按**实际分配**而不是 active_rows 记显存；如果 Scratch 用 tmax 统一分配，即使只用一行也可能浪费 864 MiB，故需要独立小行缓冲并显式上限。A2 的系数空间为 T×48×N×4 B；N=2 时 384 B/token，2048 行 768 KiB（以实际 states 枚举为准）；还要计 partial、索引、对齐、graph 资源与消费者额外带宽。

原生 R2/R3 每 forward 的跨轮 mix 分别 12/24 次；A1 理想为 1/2 次，减少 11/22 次 launch。按历史图内小 kernel 切换量级 ~0.83–0.92 µs，**纯启动因素**仅约 R2 9.1–10.1 µs、R3 18.3–20.2 µs，不代表可达的模型收益；还会有实际 CTA 占用、访存、cache 变化。有较大潜力的原因是跨 48 query 的同一批 states 可批处理，而不是减 22 个 launch 本身。对于 T≈1，若实际 mix 只占全部 step 1%，即使完全消除也只有 1.01×。

先用 Amdahl 计算：设 b 为当前同身份 round 中 message mix 可消除的真实临界路径时间占比（含可归因图间隙但不重复计算），r 为新旧局部耗时比，h 为额外开销占总时间比例，则 Tnew/Told=1−b(1−r)+h。如果 b≤0.03，即使 h=0、r=0，也不宜进入复杂新 backend。仅在无 profiler 的模型 A/B 呈现明确收益时才有资格合入。

### 3.5 任务与交付

#### SN01-0 · CPU/源码检查（0 GPU，预计半天内）
- [ ] 从 pinned SHA 创建只读清单，定位 `Config::bank_rows`、`next_row`、`bank_out`、`msg_query`；枚举 R1/R2/R3，每 pass 分别记 bank 行索引、last state、生产者和首末消费者。检查 normal、trace、shadow、early-stop；确认读取 old rows 与当前写 rows 不相交。
- [ ] 写 CPU 参考：`mix_reference(states: [N][T][d], queries: [L][4][d]) -> [L][T][4][d]`；对两种布局进行逐项映射，R1 预期无调用。随机状态/全零/极端小 RMS/大 logits/tie；故意交换 Q/V、token/层、漏 bank_out 的负控必须被发现。CPU 只证明索引和公式，FP32 边界以 GPU 原 kernel 为准。
- [ ] 评估已归档 T53 / K22 trace 是否能够分离 `astral_ink_mix` 中的 message 与 attn/ffn/head mix；如不能，仅在下一次空闲窗口用 NVTX 或现有 profile 标记每次 message mix，不引入 ncu 权限改动。
- [ ] 提交：`sn01_lifetime.json`、`sn01_shape.csv`、`sn01_contract.json`，记录候选 buffer 实际分配和 Amdahl 上界；无可证生命周期、无收益上界即停止。

#### SN01-1 · 同数学小行批处理原型（条件 GPU，建议 30–60 min，非生产）
- 建议改动：`crates/kernels-src/cu/inkling.cu`（可仅复用原 kernel 或加 layer-major 变体），`crates/kernels/src/inkling.rs`（shape 检查和 dispatch），`crates/model/src/inkling.rs`（packed queries、独立 scratch、选择正确 slice），`crates/testing/src/selftest.rs`（原 kernel 对照）。保持本仓命名风格。若 batch output 改 layout，Rust wrapper 要验证 buffer 大小、dim、nq 和 row_stride。
- 建议 flag：`ASTRAL_INK_MSG_BATCH=1` 默认 0；`ASTRAL_INK_MSG_BATCH_MAX_ROWS=8` 最大仅 8，首轮只开 1。当前 flags 不是已有功能。启用条件：native Inkling 路径、实际 R≥2、shape 有效、无未覆盖 diagnostics；否则 fallback。不得全局改变 Qwen4。
- [ ] 先加 RED 夹具（原实现无 batch 接口或候选错 stride 时失败），再写实现；GPU kernel 随机 input、真实导出样本在用户批准的隔离环境中按原 math 逐位比：R2/R3，T=1/2/4/8，1–实际最大 depth，tmax>ntok 或不连续 bank indices，布局重排。
- [ ] 检查 `cargo fmt --all -- --check`、`cargo test --workspace`、现有 selftest（从项目 README/CI 读取准确命令与当前总数，不硬编码历史 921），`ci/check_fatbin.sh` 若存在按现行参数；ptxas/SASS 寄存器、spill、local loads、架构 sm_89；在同一 stream 测图捕获/重放，禁用 flag 逐位相等。
- [ ] 再以单 token plain decode 的同 prompt/权重/hidden precision/seed 比较 A0/A0b/A1，A2a/A2b 只有前置证据成立才测试；先 microbench 1/2/4/8 行，分别 warm eager / CUDA Graph，10 warmup + ≥100 次事件计时，交替顺序，报告中位/P95；用模型 wall-clock 作为最终判据。
- [ ] 若局部有收益但总步耗时改善仍<3%，可保存原型作研究结果，不整合或默认启用。

#### SN01-2 · 模型级质量、事务与吞吐门（SN01-1 通过才排）
- [ ] R1 关闭路径必须与基线逐位相同；原生 R2/R3 分别与各自 flag=0 对比。物理模型、权重量化、C32 sidecar（若已另行通过）、tap、ctx、sampling、KV dtype、草稿身份固定。
- [ ] 先 1K/8K/32K、每档 ≥8 个独立 prompt，至少 5 次 ABBA（丢弃预先定义的冷启动 warmup；冷、热分开）。plain、DFlash2、DSpark 仅比较本机已支持且同身份的模式；R2 不能使用未验证的 R3 tap 替代。先 32 轮 fixed-ID teacher-forced，再 256/512 输出 token 的 greedy，再 fixed-seed sampled；logits 包含原 softcap，所有 token 和验证轮数一致（必要时拆出采样同随机带与分布等价）。
- [ ] 若容量和基线支持，再测 128K/200K；KV8/FP16 相同档互比，禁止通过将 KV8 换更低比特获益。冷 prefill A1 默认关闭；long decode 仍是小行数；A2 只有 prefill 主链热点超过门才做。
- [ ] 验证：SWA 环 wrap、chunk 边缘、拒绝 all/suffix、中间层 snapshot/restore、重放后下一 token、连续不同 session、相同图重复运行、graph shape 切换、reset/poison、取消/超时。若 diagnostics 启用，被明确 fallback 的路径须与原行为相同。
- [ ] 质量硬门：kernel 局部按 bitwise；默认路径 bitwise；模型 greedy 输出与基线完全相同、KV/conv/txn 关键 hash 一致；任何非预期差异即 FAIL（不把低 margin 翻转静默豁免）。现有 T45/G2 等正式门全部通过。若 A2 因求和顺序无法逐位等价，另立数值改变合同，不混并 A1；不与 C32 adapter 训练同时改变。
- [ ] 采用门（建议冻结）：≥2 个预先选定有效上下文桶端到端 decode ms/token 降低≥3%，配对 95% CI 上界<1（按 prompt cluster bootstrap）；任何桶 P95 不恶化>3%；显存额外峰值≤16 MiB（T≤8 路径含图，且不减少原最大 context/可运行 session）。实际吞吐 gain 应报告 1/T 比，不混用延时百分比。prefill 若测试：同身份冷 TTFT 不劣于3%。
- [ ] 全部通过仅提交独立候选、flag 默认 0、回执和 one-command rollback；上线仍须用户批准。失败会保留原 SHA/测试与原因，不调门救结果。

## 4. SN02：≤8 行树状投机验证与 oracle

### 4.1 Sneo 的实际做法和可迁移边界

[src/drafttree.h:88–299](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/drafttree.h#L88-L299) 中，每个候选的 15 个特征进入 32 hidden、4 outputs 的网络，共 15×32+32+32×4+4=644 参数。它输出候选目标概率估计、抽样质量、接受估计、拒绝后的剩余概率估计，不是新目标模型。条件分数按上一候选和下一候选构成 top16 矩阵；非候选前驱用平均近似。历史 suffix echo 提供重复片段信号，可增加草稿 top16 之外的 token。按节点 reach × expected marginal worth 选下一节点；每跨 8 行检查代价门。先挑要扩展的 parent，再随机 draw，避免事后看候选选择造成分布偏差。

**抽样数学**：给定已提交 prefix h、与真实候选生成一致且归一化的 q，先 X~q；接受概率 min(1,p(X)/q(X))。拒绝时用 r(y)=max(p(y)−q(y),0)/Σmax(p−q,0)。所以接受质量 min(p,q) 与残余质量合成 p。侧枝只是预先算好的反事实 logits；不能用可用分支集合重新归一化 p。若选中的 token 不在树中，必须退出该树、从真正 token 继续。没有 draft draw 的节点直接从 p 抽。随机流不要把规划器选择、新增无关备选、GPU verify row 排序和目标采样语义耦合。

Sneo [sorteocheck.cpp](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/tools/sorteocheck.cpp) 对 20 词表、16 草稿候选和四个未覆盖 token，8/16/32 行各 400k 次双 token 联合分布检查；它使用近似 χ² sigma 门（小期望单元跳过），只验证二阶合成样本，不是普适统计证明。[treecheck.cpp](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/tools/treecheck.cpp#L88-L159) 对每个分支 logits、直链、保留路径后的下一步、draft lattice 和 shortlist 作对照；多数误差汇总只打印。迁移应改为可失败断言与确定性负控，而非直接采用输出数字或复制训练权重。Sneo Glimmer [muse.h](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/muse.h#L2237-L2264) 的保留路径与 ancestry mask 是思路来源。

### 4.2 本机真正缺少的接口

本机 [Qwen4 Session::verify](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/qwen4/session.rs#L4918-L5013) 的 `tokens` 是 anchor+连续 drafts；`commit(accepted)` 固定保留 anchor 和首 n 个后缀，恢复 snapshot 或 replay/state-only；lazy path 使用 `keep_rows` 与对应 taps。它没有通用 parent-id/任意路径 commit。C3a [verify_shares/commit_share](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/qwen4/session.rs#L5667-L5755) 支持多会话分段，按当前会话历史生成 PLE，并非同会话多分支。不能把同一前缀的旁支伪装成不同 session 分享写槽。

需要每个树节点独立的 parent、absolute depth、token，QSA index+K/V 读只包含 committed prefix 与祖先；GDN 递推、短 conv history、n-gram/PLE 历史、DFlash taps、sampler/RNG state 同样跟随祖先。最终提交一条路径，清除所有拒绝 siblings 的状态，再生成下一 token。可先用 CPU reference 保存全副本，不以它的显存开销代表将来的实现。

**总 row budget**：当前≤8 **包含每棵树的 anchor、全部旁支、以及同一轮可能存在的其它会话行**。例如主线程一棵树 1 anchor + 4 draft chain + 1 sibling =6，另一个会话 1+1=2，总计8；不允许第九行偷偷进入另一条 prefill kernel。第一阶段仅单会话 tree，C3a 合并另行验证，不能一开始同时改调度、GDN、QSA、block judge。

### 4.3 限定任务

#### SN02-0 · CPU oracle（0 GPU，预计 1 天）
- 建议放在既有 SD00 试验区域（新脚本名 `sneo_tree_oracle.py`，实际目录先查台账，不创建重复 SD00）。数据结构 `Node(id, parent, token, depth)`，root parent=-1、depth=0，parent<id、同 parent 的 token 去重；rows≤8。函数 `validate_tree`、`choose_exact(p,q,draw,random_tape)`、`ancestor_path`、`commit_path`、`serial_reference`，接口先冻结再写实现。
- [ ] 精确枚举一个小词表（4–8 token），第一、第二 token 的联合目标概率 `p(y1|h)p(y2|h+y1)`；若计算全量概率高成本，稀疏词表用有理数。覆盖 q=0、p=0、p=q、q 只占部分词表且 p 有剩余、残差质量极小、EOS、temperature/top_k/top_p 处理后的 p 和 q。
- [ ] 负控：拒绝后直接取备选 top1、只在树内重新归一化、用原生 draft 概率替代实际经 selector 改过的 q、先抽样后选 parent、兄弟共享状态、遗漏 tape 消耗。必须以概率或状态断言检出。
- [ ] 模拟 20 词表/16 候选与未覆盖 token；8 行内比较链/树，种子预先冻结，至少 400k draw/arm、至少 4 seeds 或按预注册功效样本数；合并小期望格、明确自由度和多次检验。联合分布偏差的置信界与可检测偏差写入合同；统计通过不替代精确枚举。CPU oracle 不要求同随机种子生成路径完全相同（算法耗用随机数不同），要求目标分布相同；另加固定随机带的本机目标选择一致性。
- [ ] 模拟每节点状态为结构化 toy，带 GDN-like recurrence、长度3卷积、位置相关 PLE、KV 写集合；树每节点 logits 与串行同祖先 oracle 相等。commit 任意合法叶/中间节点后下一步与串行相等；无分支命中、取消、中途失败、duplicate、capacity boundary、非法 parent、不同会话相同 token 均覆盖。故意让 sibling 共享一槽，必须失败。
- [ ] 产物：`oracle_report.json`、`cases.jsonl`、`negative_controls.json` 与命令；不接模型、不训练网络、不写生产。

#### SN02-1 · 反事实价值与 8 行成本上界（CPU 优先）
- [ ] 利用已允许的公开/合成轨迹、以及未来用户批准的本机独立 replay；不得读取私有生产保留日志，也不要用仅包含已选直链的 acceptance 日志推断未执行旁支的实际 logits。
- [ ] 基线为**当前** Q6 T3 DFlash2 的线性策略，锁定 draft 模型身份、输出预算、实际 row cost、同一组 target 任务。采集有独立 teacher counterfactual 的路径，每个节点记录条件 p、真实抽样 q、depth、reachable、accepted/fallback、elapsed、prefix hash（合成匿名）。在冻结的 dev 上比较平衡树、一个 sibling、全直链；hold-out 不训练。
- [ ] 初步门：给出按 4/6/8 rows 的 expected committed tokens per round 与实际 row cost 的配对区间。树 oracle 的净收益若≤5%（即使忽略额外 state 成本也达不到），直接关。只有实际测到足够大 upper bound，才考虑 learned reach 模型等。没有反事实资料=证据不足，不视为有收益。
- [ ] 已有 v500 历史 verify 1/4/8 行 4.40/6.48/8.02ms，仅作示意，v508 必须重新测。通用公式：吞吐 = 每轮实际提交 token 数 μ / 整轮 wall time c。若基线 μ0=3.646、c0=7.366ms（历史 verify 局部时间仅作**算术示例**，并非生产整轮），树成本 c1=c0×1.05，要获得 +5% throughput，μ1≥μ0×1.05×1.05≈4.020；真实应将 propose/feed/verify/commit/queue 全计入 c。若 8 行内没有这种提升空间，不值得写新 GPU 事务。

#### SN02-2 · 最小 GPU 原型（仅 SN02-0/1 双通过后）
- 建议单独工作树，实验 flag `ASTRAL_Q4_TREE_VERIFY_EXPERIMENT=1` default off，`TreeStep`/parent table 和专用 path commit 明确与现有 `Session::commit` 分开。先 greedy，CPU 参考用串行逐分支作为 oracle，不追求速度；等所有状态正确再并行化。
- [ ] 实验图用 compact ancestry bitmask（≤8），绝对位置按 depth，不按 row 编号；对于每个 kernel 明确读/写顺序和 state ownership。QSA selected indices 与两层局部窗口不得混读 sibling；GDN/conv rollback 要对照 serial；PLE ngram 绝对跟随路径且保持 FP8 lookup/scales；同 slot 不复用任何 still-in-flight DMA 或 device state。
- [ ] 定义提交路径的事务 ABI，采用先验证后提交，任何失败/取消回到完整 committed prefix 或 fail closed/reset。校验 root/anchor 正确、跨 context 边界、全部接受/全部拒绝/部分拒绝、分支最终未命中、EOS、两个 branch 同 token、重复 graph replay、连续 session。测试需比较 logits（包含相同 softcap）、各 state hash、接下来至少 16 token、草稿缓存下一轮。并行行数的数值差异不可想当然等同于正确性；同树行与串行的差异必须按项目现有 gate 和预冻结规则判定。
- [ ] CUDA 仅在 SM89 上编译测量；不要引用 SM120 PDL/TMA/WGMMA/native FP4 的收益。先 4/6/8 rows，无第二会话；加入主+两个短子代理时另开并发合同，保证 C3a 现有 foreground P95 和公平性。
- [ ] 采样采用同一 target 分布、实际 q 的概率校正，不得为了 bit-exact seed 人为把随机样本固定成基线。需要同时通过 CPU 分布 oracle、GPU deterministic greedy exact、采样统计和实际工具调用正确性；若当前项目对 seeded 结果有更严格语义，按其 RNG 合同保持不变或显式拒绝实验。
- [ ] 采用门：对现行线性强基线，整轮（包括 planner、propose、verify、commit 和 fallback）实际 token/s 提升≥5%，配对 95% CI 下界>1；主 session P95 ITL/TTFT 不超过基线 3%，并发 aggregate goodput 不劣化；全部质量、内存和事务门通过。先用新公开/合成任务 1K/8K/32K，再在两臂满足容量条件时长上下文 128K/200K；失败计入任务秒/成功。没有持久收益不合入。若最终只作为 oracle 工具，仍是有价值交付。

## 5. SN03：未来超显存 MoE 异构调度（条件性探索）

### 5.1 Sneo 的可借鉴机制

[src/gpumodel.h:6157–6210](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/gpumodel.h#L6157-L6210) 中 `gather` 收集 miss 路由，`sides[e]` 对一个 layer/批次只决定一次 cold expert 的归属：驻留 GPU 的直接使用；非驻留且可 warm 的若满足配额借由 GPU；其余 CPU 按 expert/token job 计算。这样同一专家的若干 token 不会被分割到 CPU 和 GPU 两处重新读取相同权重。多 token 行可比单行更高效，CPU/GPU 计算重叠，最后按原 router 权重合并。代码的 warmShare 是配额启发式，不是普适最优比例。Sneo 报告 Flash-Next IQ3_S 从 72.5 到85.4 tok/s（调整 4/8→2/8），对自己的硬件与配置有效。

重要边界：Sneo 还存在当驻留率较低时跳过后排 **missed** routes 的 `tailActive`/fastRouting 路径，可能更改输出；不能把整个异构引擎称为无损。我们只研究完整路由的精确调度，不跳 expert、不重新归一化、不把 PLE 压缩混入实验。当前 Qwen4 专家已全部驻显存，不为它加入 CPU/MoE miss 热路径。NemoChonk 95B 或 Flash-Next / Hy4 等未来模型的权重体积与主机资源先过容量门。

### 5.2 成本模型和可证伪建议

固定路由后，对一个 layer、expert e，有 m_e token，量化 expert weights bytes W_e，CPU effective bandwidth B_cpu，PCIe H2D ~8.1GB/s。CPU 冷专家时间 C_e = measured CPU grouped kernel(m_e)+queue+output transfer；GPU 冷专家时间 G_e = weight migration/mapped read + measured CUDA kernel(m_e)+DMA/fence。不同冷专家任务同 batch 可以并行；critical path 估计不能直接把所有 miss 相加，也不能假设所有异步拷贝免费。

- 1 MiB pinned H2D 的理想带宽时间≈0.129 ms，64 MiB≈8.29 ms；随机小请求、CPU 端内存层级及 pinned 页压力会更慢。
- 相同 e 的归属保持一致，不代表只传一次即可在 GPU 所有 token 共享：需用实际 grouped kernel、slot lifetime 和读路径核验。
- 权重访问的缓存命中率、唯一 miss 数与总路由 miss 数需分别记录；短 prompt 和长代码任务专家热点分布可能不同。
- Xeon 测 AVX2/AVX512/VNNI 实际 CPUID、OSXSAVE 与内核编码，先判断有无支持；避免照搬 i9 的 CPU dot 路径。SM89 的计算与显存带宽独立评估，不能使用 5090 数据。

### 5.3 分阶段（未来模型已获批准才做）
- [ ] SN03-0：清点 GGUF / native tensors 的每层/expert 真实大小、编码、host/GPU/SSD 预算；含 KV、draft、scratch、图和显存碎片。先做静态容量表，不下载巨大权重、不开生产服务。
- [ ] SN03-1：合成 routing traces，m=1/2/4/8，固定专家 ID 和 gate weights，低/高重用场景。CPU-only、GPU resident、纯 H2D miss、GPU pinned mapped read、同一 expert ownership 的 hybrid 五臂；same quant file/schema，CPU/GPU 计算参考（跨设备数值容差预冻结），记录 p50/p95/bandwidth/queue/cache-hit；若测出的 hybrid 即便理想重叠也无法达到≥10% throughput 或容量目标则停。
- [ ] SN03-2：仅满足门才写独立 cold-expert backend 和 per-expert job table。实验 flag 建议 `ASTRAL_COLD_EXPERT_POLICY=resident|cpu|gpu|hybrid`，默认保持原路径；完整路由、同顺序累加、状态和 pin/version 检查，不跳后排。按 layer 的 expert stable owner 固定，取消后等待数据完成 fence。
- [ ] SN03-3：全模型同精度同质量，至少短/4K/32K，用户批准才扩 128K。记录 plain 与现有 drafter（若模型支持），独立 p95 ITL、TTFT、失败计入任务用时、RAM peak、GPU peak、SSD 读取字节、专家迁移/带宽。采用需同模型相同任务 success rate 非劣、token/正确状态门（有存储精度差异则另立质量合同）、端到端吞吐提高≥10% 或在明确的内存边界实现原先无法运行的 context，不能只报某个 CPU kernel 变快。

## 6. 共用验收合同、隔离与数据记录

### 6.1 强制约束

1. 只读阶段不改 production、现有 ledger、driver、模型文件。本文并未授权 GPU 停机、下载大权重、训练、修改生产或 PR；后续每个 GPU window 另行排期并批准。
2. 采用已冻结的强 baseline；同一 tokenization、effort、temperature、top-k/top-p、seed 或随机带、context、batch/cache、draft 与权重。冷/热路径分开报告；必要时记录目标 tensor hash 和 token ID，但只在合成/授权实验件中。
3. C32 学术验证期间保持 baseline identity 和实验脚本不变。SN01 不改变 C32 controller 训练参数或 DFlash2 tap；SN02 不使用 C32 结果来免除独立 sampling/状态 gate。
4. Feature flags 默认关闭，模型和图 cache namespace 包括实际 pass、模型和 feature identity；flag 关闭的老路径无任何未预期行为变化。避免重启 production，能在独立实验环境跑则优先。候选异常必须回滚整个事务/弃用 poisoned session。
5. 许可证：Sneo [MIT](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/LICENSE)；本机 Astral Apache-2.0。若改编具体代码保留 MIT 原作者及完整许可声明，核对各文件第三方/模型/外部训练表许可；更推荐利用本机 kernel 独立实现算法，不直接复制 `draftOddsTable`。模型许可证独立于引擎。不要拷贝私有权重、真实用户 prompt、日志或模型转换素材。

### 6.2 统计口径与失败处理

| 指标 | 定义 |
|---|---|
| decode ms/token | decode 完整 wall time ÷ 实际提交 tokens，包含 fallback/replay; 不把 draft token 当输出 |
| prefill / TTFT | 冷 warm 分类；TTFT 包含请求排队、tokenize、copy、prefill 与首 committed token |
| per-round | 全 propose、verify、accept/reject、commit、copy 与 graph overhead；报告 μ 和 c，不只报告 GPU kernel |
| goodput | 在同质量和主会话 SLO 下的实际完成 tokens/秒；单会话 t/s 与多会话总 throughput 分开 |
| task seconds/success | 总任务秒含失败、超时除以成功数；0 成功时∞ |
| 统计 | 同 prompt/同 seed 配对，按独立 prompt/world cluster bootstrap 95% CI；固定 rep 和筛选规则，避免把 token 当独立样本 |
| quality | 原始 logits 按受支持精度与 softcap，greedy exact、相同目标采样分布、工具调用正确；分层质量而非仅平均 |
| VRAM | 实际 cuda peak、allocated/resident bytes 与余量，模型+KV+scratch+graph+draft；主机 RAM/PCIe 单列 |

无 profiler 的真实端到端跑分是采用依据，profile 只归因。出现 OOM、非法访问、错误输出、非有限值、未预期 state mismatch 或 baseline 不可复核：INVALID/FAIL，保留回执并停，不减少样本或放宽门。性能信号不足：NO_BENEFIT。覆盖和预算不满足：DEFERRED。只有合同通过倾向候选 KEEP，不能直接称部署 PASS。

### 6.3 推荐结果目录（新独立研究目录，待维护者批准）

```text
research/sneo-sm89-YYYYMMDD/
  README.md                  # 版本、结论与未通过门
  contract.json              # 运行前冻结，含 arms/gates/条件
  identity.json              # SHA、binary SHA256、model/draft/quant、设备/driver/cuda
  sources.md                 # commit/path/line、原始来源与许可证
  sn01/
    lifetime.json; oracle.json; profile.csv; ab_pairs.jsonl; summary.json
  sn02/
    tree_cases.jsonl; oracle_report.json; negative_controls.json; cost_model.csv
  sn03/
    capacity.json; routing_model.csv; summary.json  # 未触发时仅声明 HOLD
  checksums.sha256
```

以上是提议结构，并非已存在。实际在隔离工作树使用现有项目规范，先在容器/控制机执行 CPU 测试。每一条结果至少含 `task, arm, case_id, seed, context, passes, rows, draft_id, state_hash_before, state_hash_after, accepted, committed, prefill_ms, decode_ms, peak_vram_mib, status, failure_reason`；无法测的字段为 null 并解释，不填造值。保存可公开的合成输入及脚本，私有权重或日志只留合法公开 hash/版本，永不进研究包。

## 7. 接手分工、决策树与回滚

- Agent A（源码/数学）：SN01-0，确认旧 bank 生命周期和 query layout，优先寻找已有实施，交回上界与证据。若通过，再负责 A1 TDD 和原型。
- Agent B（采样/事务）：SN02-0 CPU oracle，既有 SD00 复用；与 A 独立，可并行，不触碰 GPU。
- Agent C（复核/性能）：对 A/B 合同做独立审阅，锁定指标和停止门，检查任何 numerical differences；如批准 GPU window，再做 paired runner 与收据。SN03 只保留资源模型接口，非当前排程。

**执行顺序**：A/B CPU 可并行 → SN01 热点上界达到门才开小行数 GPU window → A1 等价和 microbench → 模型级同身份 A/B → 独立 reviewer → 保留/结案。SN02 必须先完成概率和事务 CPU oracle + 反事实价值门才可排 GPU。SN03 完全由未来模型容量触发。不要因为某一项失败而停止无依赖的另一项，也不要延后 C32 主实验来凑足本研究进度。

**回滚合同**：实验 flag=0 默认旧路径；失败时关闭开关和隔离二进制，不覆盖现有生产二进制。任何 state 污染不复用旧 session；保留原模型、原配置、原 G2/HTTP 门。若未来用户另行批准生产采用，先保存原二进制+配置+身份清单，停新服务并用原版本恢复，检查 health/12 项当前 HTTP/真实客户端 smoke/显存及 driver guard，报告回滚实际结果。不能未经批准执行。

## 8. 最终判断

**优先价值**是 SN01 在真正循环模型上的固定跨轮计算。它无需训练、无需减少模型能力，既可以单独加速原生 R3，也能在 C32/R2 质量通过后提供独立的工程增益。最简单的直接利用现有 mix kernel 方案，可能比移植 Sneo 权重预计算更贴合用户的 SM89。需要诚实接受测量后发现收益小的结论。

**第二价值**是 SN02 的分布与状态正确性工具。即使 8 行树状 speculative decoding 最终不比线性快，oracle 仍能服务 DFly、2DSD、未来深度×路径联合草稿探索，避免用不正确的分支执行制造看似更快的结果。

**最后价值**是 SN03 的异构冷专家归属，这仅属于未来无法全常驻的大模型。当前 Qwen4 v508 已经稳定上线并且专家全驻，不加入该路径。

### 主要原始链接

- Sneo: [源码固定版本](https://github.com/oscarsantanaarias/Sneo/tree/79fdd46196c7f45308e9b36f8b1ab6f03acc7219)、[benchmark](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/docs/BENCHMARKS.md)、[Inkling loop](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/inkrun.h#L871-L887)、[DraftPlanner](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/drafttree.h)、[sampling oracle](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/tools/sorteocheck.cpp)、[tree state checks](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/tools/treecheck.cpp)、[cold-expert gather](https://github.com/oscarsantanaarias/Sneo/blob/79fdd46196c7f45308e9b36f8b1ab6f03acc7219/src/gpumodel.h#L6157-L6210)。
- Astral: [当前 loop forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/inkling.rs#L1716-L1746)、[mix CUDA](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/kernels-src/cu/inkling.cu#L76-L146)、[mix Rust wrapper](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/kernels/src/inkling.rs#L304-L339)、[Qwen4 verify/commit](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/qwen4/session.rs#L4918-L5013)、[Qwen4 multi-session](https://github.com/lkyprogramer/inkling-4090-engine/blob/2e0310c55d1bfc8f90c934b58b8f0f914f2f80d4/crates/model/src/qwen4/session.rs#L5667-L5755)。
- 台账：[v508 部署](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/tools/q4/results/q4_n24_deploy_20261224/README.md)、[v507 评估](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/tools/q4/results/q4_next24_20261224/README.md)、[任务与历史回执](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/docs/07_tasks.md)、[Glimmer xhigh 对照](https://github.com/lkyprogramer/CodexGame/blob/3eb3c56c9b8c294fb8b121b007cbcba427b16992/ledger/tools/q4/results/glimmer_xhigh_20261220/README.md)。

**交接说明：本文所有 SN 阶段均 NOT_RUN。仅已核验公开代码与台账，未修改代码、未执行 4090 测试、未接触生产日志/私有草稿、未更改已冻结项目计划。**
