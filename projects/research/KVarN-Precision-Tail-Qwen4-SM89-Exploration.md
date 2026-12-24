# KVarN + Precision Tail：Qwen4 / Inkling 在 RTX 4090 上的独立探索方案

**日期**：2026-12-24（北京时间）  
**性质**：只读源码审计后的后续实验合同草案，尚未执行，不代表生产已采纳。  
**对象**：lkyprogramer/inkling-4090-engine；CodexGame/4090-report。  
**目标**：在不损失 Agent 质量、不缩减有效上下文、不破坏 DFlash2/多会话一致性的前提下，提高单张 24 GiB 4090 的长会话驻留能力，并降低由于容量不足造成的停车、换入与排队。  
**优先级**：容量受限时的增量专项；不抢占现有 Qwen4 生产计划和 Loop 研究窗口。  
**证据**：两路 Astra 6.2 Max 只读复核、GitHub 源码与台账固定版本。无本机 GPU 实测、无仓库、模型、配置及台账改动。

---

## 0. 决策摘要

这次最值得吸收的不是直接把 FP8 改成 4 bit，而是 **可变位宽历史 KV + 量化前的 FP16 近期保护 + 与 prefill chunk 解耦的小环 + 事务化封组**。

上游 #2149 实际上是已有 Qwen4 #1938 的 Mistral 5 Nano 移植。#1938 的同架构实验是质量筛选依据；#2149 的原生 append workspace 直读及 prepare→attention→retain 生命周期是更重要的工程创新。两者结合才有机会匹配本项目。

| 编号 | 方向 | 决策 | 最小启动条件 |
|---|---|---|---|
| KP0 | 容量需求审计、FP8+PT 独立消融 | 优先；先 CPU/已有评测底座 | 核实驻留不足、长会话换入或质量尾部问题 |
| KP1 | 新 128×128 编解码 CPU oracle、K6V6/PT0/PT1024 | 有条件 GO | 至少一个真实容量受限场景，KP0 不否决 |
| KP2 | 小环与 StateTxn、VMM、checkpoint、C3 合批兼容 | 必须完成 | KP1 数值和容量通过；不触碰生产 |
| KP3 | SM89 融合读写 kernel、全链路长上下文评测 | 有条件 GO | 事务语义与基准一致后才进入 |
| KP4 | 主 200Ki + 双长子会话容量/调度收益 | 最终价值判定 | 前面各阶段通过，实际准入或换入改善 |
| KP5 | 更低位宽、Inkling 独立全局 KV 实验 | 条件性 | K6V6 有证据仍不能满足明确需求；Inkling 路线重新激活 |

**最推荐的第一个候选为 K6V6 + PT1024，而不是更激进的 KV4。** 200Ki 单个会话的逻辑 K/V 约节省 412.5 MiB（包含短 FP16 环，未含新 scratch、额外快照和 VMM 对齐）。在既有 5,120 MiB 池中，200Ki 主会话＋两个 90Ki 子会话原本最低估计要 5,376 MiB，可能降到约 4,556–4,560 MiB；常见 200Ki＋两个 32Ki 已经能放下，没有理由为了这个用例承担量化风险。

**最重要的判定标准：** 不是 KL 变小或某个 attention kernel 变快，而是相同质量、相同有效上下文和相同 C3 运行语义之下，实际驻留和成功任务/小时改善。若真实 workload 没有显存换入等待或容量缺口，结束专项，不安排 GPU 窗口。

## 1. 固定证据、配置边界与适用范围

### 1.1 可追溯证据

| 来源 | 固定身份 | 用途 |
|---|---|---|
| [Maya Mistral 5 Nano #2149](https://github.com/mw00/project-maya/pull/2149) | PR head b35433622744ee393df9e0e482144c59fc9d7705 | 128-token 封组、非对称位宽、滚动尾部、streaming/rollback |
| [维护者发布记录](https://github.com/mw00/project-maya/pull/2149#issuecomment-8011225767) / [正式实现](https://github.com/mw00/project-maya/commit/3f853fb6b058ab1143480d56886f06f067ce59e2) | v1.2.38，3f853fb6b058ab1143480d56886f06f067ce59e2 | PR 状态 closed 非 GitHub merge，不等于未采用；正式版本固定 |
| [Maya Qwen4 #1938](https://github.com/mw00/project-maya/pull/1938) | v1.2.35；评测 build a7df15f4 | 同模型量化质量矩阵和尾部消融 |
| [用户引擎 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1) | ef90d89626d868e135f58d31d1f5b62d1d42cdd1 | 本地源码基线 |
| [用户台账](https://github.com/lkyprogramer/CodexGame/tree/44ddfe22cfee4e95f9e17901f2263b234d25c0b8) | 4090-report / 44ddfe22cfee4e95f9e17901f2263b234d25c0b8 / v3.0.504 | 生产 v3.0.503，实验/部署回执 |

这是 12 月 24 日 07:17 左右只读审计的固定快照，而非未来开工时自动成立的 HEAD。执行者在新建隔离工作区前，必须重新确认两仓 HEAD、真实部署二进制和运行合同；若 C3 路由、VMM、缓存格式、快照布局或量化模型已经变更，先修正本合同数字、路径与测试，不要求回退到旧版。不要读取生产原始请求正文。

### 1.2 当前引擎与硬件

- RTX 4090 Ada SM89 / 24 GiB，实测显存读约 946 GB/s；Xeon Silver 4216、可用 RAM 约 62.5 GiB、PCIe Gen3×16，已有 pinned H2D 测量约 8.1 GB/s（环境配置需开工重核）。
- 生产 Qwen4-35B-A3B GSQ-RCO 混合精度，路由专家常驻，长上下文配置 206,848 token，200Ki=204,800 是台账标准端点；不是模型理论 1M 上下文。
- QSA 10 个主干层，每层 K/V 2 个 KV heads、head dimension 256；索引 4 个 query heads、维度128，按 4-token 池化，选择 512 个池、展开 2048 个位置外加不足 4 的尾部。
- K/V 已存 FP8 E4M3，独立每 token × KV head 的 FP32 scale；原始 indexer/bkeys 为 f32，勿把 Maya 的 Q8 indexer 当本项目现状。GDN、PLE、草稿状态、索引固定区不由 KVarN 自动缩减。
- [session.rs：QsaKv](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1136-L1179) 与 [memory.rs：qsa_kv8_bytes](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/memory.rs#L289-L300) 是实际存储与逻辑字节口径，不是模型参数规模推测。
- C1 共用 5,120 MiB VMM 池，2 MiB 粒度；C2 已有 4 MiB 分块后台换入，曾实测恢复 300–440 ms；C3a 支持真实多会话小批 verify，总 row budget≤8，目前线上 PV/Lazy 路径依赖 FP8。
- 最新生产至少保持同一 C3 语义、同一 draft、同一 Pi/Codex harness 和 xhigh 配置；不要换回旧版、取消 speculative、把并发变回串行或缩减上下文来证明新格式。
- 用户允许在单模型使用时充分利用显存，不再强制保留 4 GiB 空闲；仍要满足实际峰值、动态增长及回滚安全余量。

### 1.3 历史实验约束（防止重复）

1. [12-11 QSA KV 方案复核](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/research/20261211/qsa-kv-plan-review.md#L41-L66)：D16/K8V4/逐 slot 的低位宽建议曾暂缓。
2. [12-13 外部方案复核](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L2956-L2968)：KV4 原方案未采纳，主要工程原因是 G128 封组改写既提交前缀，与 StateTxn 冲突；旧4 GiB余量门已随实际政策更新，但事务理由仍有效。
3. Inkling T44 全局访问 KV8 已 PASS；SWA 缓存仍走自己的 FP16 局部语义。此前 SealKV、RotG4、KV4 重开条件/探针缺口已记入 [07_tasks](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L359-L359)，不能将滚动尾误认为跨 loop 共用 KV。
4. C2/C3 近期已解决背景搬运和实际多路 verify，禁止以新编码替代当前调度功能或简单算一个串行 tok/s。若需测试低位宽，只以新增的真实长子会话容量需求重开；不是对已否决 KV4 路线简单改名。
5. 历史台账表记录大部分请求上下文较短，历史真实负载并发比例偏低，不能直接将新理论容量等同于常态吞吐收益。KP0 对当前去内容的运行统计重新核验，不读取保存的请求/回答正文。

## 2. 上游方法与实测的真实含义

### 2.1 KVarN 内部格式

KVarN 把连续 128 个时间位置 × 128 个通道作为一个二维 tile。每个 tile 对通道做正交 Walsh-Hadamard 旋转，拟合通道尺度以及各行最小值/步长等参数；独立选择 K 和 V 的位宽 2–8 bit。编码采用 bit planes，每 tile 元数据 768 B，payload 2,048 × b B，因此平均 b+0.375 bit/元素。拟合次数可选 8/16，实验先固定 16。格式不是现有 E4M3 的低位截断，而是新坐标系、新量化误差。不能把现有 FP8 byte 直接 reinterpret 成 KVarN。

[格式头文件：tile_bytes/plane_offset/reconstruct](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/qwen4moe/q4_kvarn.h)；[封组实现](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/qwen4moe/gpu/q4k_kvarn.h)。

设 query 绝对位置 q、被索引选择且通过因果 mask 的历史位置 c：
- KVarN PT=0 时，当前组尚未封闭，其 1–128 个可见行仍读原始 FP16。
- KVarN PT=P 时，按照论文/代码式 cutoff：c >= q - (q mod 128) - P 的可见行走 FP16；其余走已经封闭的压缩块。P 必须是 128 的倍数。
- 普通 Q8+PT 使用 q-c < P；不可误把两个 PT=1024 口径当作完全等长。
- PT 的 1024 指绝对序列位置，不是 top-k 中必有 1024 个近期 token。用户 QSA 故意具有稀疏选择，必须测真正命中近期的数量和 softmax 权重占比。
- 直接从量化前投影写 FP16 环（与原生 FP16 cache 相同写入位置、归一化/RoPE 后 K），已有 FP8 历史升到 FP16 不会找回损失的精度，不能拿它做正对照。

### 2.2 混合基 attention 的关键数学

对已经旋转的压缩 K，query 在 RoPE 之后只旋转一次。对 FP16 原始 K 用原 query。两个路径算出的 score 放在同一全局 softmax；绝不能对近端/历史各做一个 softmax 再简单相加。

令 H 为正交且自逆的归一化 Hadamard，旧值解码为旋转坐标 V'，近期值为原坐标 V。对每个 query：
 
- s_c = dot(Hq, K'_c) 或 dot(q, K_c)，同一个 scaling、mask 与 max；
- w_c = exp(s_c - m)，Z = Σw_c；
- 输出 = (Σ_hot w_c V_c + H⁻¹ Σ_cold w_c V'_c) / Z。

拆分 CTA/segment 时，必须合并各分片的最大值、总权重和两套 value subtotal 后再逆旋转/归一化；若先做局部归一化，则用正确的 LSE 权重合并。冷热都存在的情况需要测试极端 logit、空分片、全部被 mask，以及重复或乱序候选 ID。不额外引入候选位置剪枝。

[原 Qwen4 kernel：packed attention](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/qwen4moe/gpu/q4k_attn_packed.h#L178-L248)；[Nemo 按 query 的精度选择](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/gpu/nc_kvarn_attn.cuh#L156-L181)。

### 2.3 #1938：Qwen4 同架构结果（优先证据）

硬件 Windows + RTX3090、UD-IQ4_XS，四段 65,536-token WikiText-2，后半段每段 32,767 个教师强制位置，总 131,068。无 MTP、无流式；prefill512；统计 KL(FP16 reference || candidate)，同一数据选位宽并报告，存在选择偏差和位置相关，不能把位置当独立任务。下表重算自 [#1938](https://github.com/mw00/project-maya/pull/1938)。

| 格式 | PT | 规划 cache MiB | Mean KL | P99 KL | Top1 同意率 % |
|---|---:|---:|---:|---:|---:|
| Q8 | 0 | 786.25 | .007402 | .081395 | 96.701 |
| Q8 | 1024 | 826.25 | .007132 | .079078 | 96.735 |
| K7V7 | 1024 | 736.25 | .007204 | .079313 | 96.745 |
| K6V6 | 0 | 636.25 | .008628 | .092817 | 96.352 |
| K6V6 | 1024 | 656.25 | .007784 | .084511 | 96.590 |
| K7V5 | 1024 | 656.25 | .008516 | .092631 | 96.361 |
| K6V5 | 1024 | 616.25 | .008655 | .094452 | 96.359 |
| K6V4 | 1024 | 576.25 | .010322 | .108952 | 95.930 |
| K5V5 | 1024 | 576.25 | .009226 | .099946 | 96.229 |
| K4V4 | 1024 | 496.25 | .011855 | .123377 | 95.597 |

- K6V6/PT1024 vs 普通 Q8/PT0：容量 −16.53%、mean KL +5.16%、P99 +3.83%、top1 −0.111pp；vs Q8/PT1024：mean KL +9.14%。宣传的 −24.72% 是对已有 K8V4/PT1024 的 .010340，而非普通 Q8。
- K6V6/PT1024 vs 自身 PT0，均值 KL 降约 9.8%；19 组加尾巴均改善 mean/P99/top1，mean 降幅中位数约13.6%。但近期高精度可能掩盖远处压缩误差，Q8 最大 KL 在一组从 2.62 升为10.59，不能只看均值。
- 同成本 K6V6 优于 K7V5、K5V5 优于 K6V4，说明位宽分配应以实测 Pareto 边界为准。不能照搬其他模型的“只压 K”假设。
- Q8 是 Maya 的 INT8 块量化，与你的 E4M3/FP32 行尺度不同；权重也不是本地 GSQ-RCO。不能直接认定本地 KL、质量、吞吐一致。
- 上游 KLD prefill 含 logits 回传，多 job 与单 job 不统一，无 TG 结论。真正的短 MTP 测试中单 3090、容量32K、8K 输入、768 输出，Q8 173.75 → K6V4/PT128 148.09 tok/s；同 PT128 的 K8V4 为154.31。可省空间，不自动增速。[配对 MTP 测试](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/docs/qwen4moe/KV_BENCHMARKS.md#L47-L65)

### 2.4 #2149：Mistral 5 Nano 证据（更关注工程路线）

双 RTX3090、NemoChonk-Nano-95B-A7B-Preview-UD-Q8_K_XL、八个 sparse trunk 层、单 KV head MQA；Nemo 每 token 独立选 2048 项，不是 Qwen4 四 token 池。原码 [nc_kv_config](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/nc_kv_config.h#L116-L128) 限制形状，不可直接接本地 2 KV heads。

| 格式 | 32K 计划 GPU cache MiB（含 index/MTP） | 固定专家放置 4K PP tok/s | 64 token TG tok/s | 8K mean KL |
|---|---:|---:|---:|---:|
| Q8 / PT0 | 191.25 | 1790.29 | 78.73 | .00040602 |
| Q8 / PT1024 | 200.25 | 1744.02 | 79.59 | .00032019 |
| K6V6 / PT1024 | 167.25 | 1724.20 | 78.75 | .00045220 |
| K5V5 / PT1024 | 151.25 | 1716.43 | 80.42 | .00059979 |
| K4V4 / PT1024 | 135.25 | 1707.31 | 81.06 | .00109421 |

这些数值属于作者调优 build 的短测试。K6V6 节约约12.55% 缓存，PP −3.69%，TG 近似不变，KL 增约11.37%。另一个早期 build 的 64K Q8 .00037235 vs K6V6/PT1024 .00051884，不能跨 build 拼成新对照；524,288 容量实验实际 512 输入＋32 输出，只能说明分配成功，不证明近容量检索/吞吐，也没有 4090 实测。

此 PR 通过 588 个 packed attention case，合并后 selected CTests 15/15，但跨 GPU topology 输出存在连 F16 也出现的差异。默认仍保留原格式；变化答案的功能 opt-in。原生 SM89 可研究其算法但不能以双 Ampere 成绩替代本地验收。

### 2.5 最值得直接吸收的改造思路：小尾部环解耦 chunk

Maya 原始 Qwen4 #1938 先把整个 append 写入环：[q4_plan_kv](https://github.com/Anbeeld/project-maya/blob/a7df15f49c3ddbf561047f2ad41ce70f242ea2a9/src/qwen4moe/q4_dev_step.cpp#L1017-L1026) 使用 next_pow2(max_append+PT+128+128)。若按本地 prefill 4096，PT1024 则 5376→8192 行，以当前 10 层、2 heads、256D、2个张量算 FP16 环 160 MiB/会话。

#2149 的 [prepare / retain / append](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/gpu/nc_kvarn_store.cuh#L68-L107) 与[实现验证约束](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/docs/NEMOCHONK_KVARN_PT_PLAN.md#L118-L150) 则把当前 append 从投影 workspace 读取，历史尾巴从环读取，结束后再 retain。最小环预算向上取整到128行：PT1024＋127未封组＋8回滚=1159→1280行，即25 MiB/会话。**小环与块长解耦，理论上少 135 MiB/会话**。额外远距回退快照、草稿不止8行的情况必须另算；25 MiB 不是完整实现峰值。

因此选型是“借 Qwen4 的位宽和质量证据，借 Nemo 新实现的小环/生命周期，而在自己的 SIMD、QSA、VMM 中重新设计”。

## 3. RTX 4090 显存预算：区分逻辑压缩、实际页分配与完整服务峰值

### 3.1 单会话逻辑容量

当前 FP8 的每 token：
 
- K,V 两边 × 10 层 × 2 KV heads ×（256 B payload＋4 B scale）= 10,400 B；
- 其中纯 payload 10,240 B/token，scale 160 B/token；
- 200Ki 时为 2,000 MiB payload＋31.25 MiB scale=2,031.25 MiB。
- 206,848 完整预留时 scale 31.5625 MiB/slot，但属于固定区而非随活动长度弹性变化；绝不能将逻辑节省全部当作当前页面实时可释放值。

用 Maya tile 格式推算，256 通道拆两个128-slice。单侧每层（两 KV heads）bytes/token = 4×(768/128 + 16×b) = 24+64b。**10 层两侧合计 480+640×(bK+bV)** B/token。使用独立 K/V 位宽；bit plane metadata 已计入。

FP16 环成本 = 10×2×2×256×2=20,480 B/row；1280 行=25 MiB。冷块和热环同时存在：尾部不得按“移走同存压缩区”重复记账。表中忽略不满128行的冷块舍入、额外 state checkpoint、workspace 暂存、VMM 对齐与独立 allocator 开销，不包含 QSA 之外状态。

| 格式 | K/V bytes/token（含元数据） | 200Ki 历史 MiB | FP16 环 MiB | 合计 MiB | 相对 FP8 节约 MiB |
|---|---:|---:|---:|---:|---:|
| FP8 现状 | 10400 | 2031.25 | 0 | 2031.25 | 0 |
| K7V7 | 9440 | 1843.75 | 25 | 1868.75 | 162.50 |
| K6V6 | 8160 | 1593.75 | 25 | 1618.75 | 412.50 |
| K6V5 | 7520 | 1468.75 | 25 | 1493.75 | 537.50 |
| K5V5 | 6880 | 1343.75 | 25 | 1368.75 | 662.50 |
| K4V4（仅量级参考） | 5600 | 1093.75 | 25 | 1118.75 | 912.50 |

最后一行不是建议率先测试；越低位宽越可能破坏质量。K7V7 只是较保守的质量/容量 Pareto 后备候选。若短环无法兼容回退，使用 8192 行旧式环，则 K6V6 合计1753.75 MiB，净省277.5，其他格式同样多135。不要同时把25 MiB和160 MiB两种架构的好处合算。

### 3.2 C1 统一池真实物理布局

来源：[并发与统一 KV 调度方案 §4](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/projects/qwen4/Qwen4_4090_多会话并发与统一KV调度方案_20261222.md#L34-L58)、[C2 实测回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_kv2_20261222/README.md)、[SlotShape / pool_need](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1994-L2039)。

现有 FP8 弹性部分：每侧每层512 B/token，20个独立 K/V region。2 MiB 一页，每4096 token 20页→40 MiB。每会话固定约408 MiB（含完整 scale、索引、GDN等），加 checkpoint 104 MiB。管控池中真实 free pages、预留页、checkpoint 数量和增长余量仍需按运行时账目验证。

候选 K6V6 单侧每层408 B/token，整页舍入（保持20个 region，不假设换成先进 allocator）：

- 200Ki：ceil(204800×408/2MiB)×2MiB×20=1600 MiB；
- 90Ki：ceil(92160×408/2MiB)×2MiB×20=720 MiB；
- 32Ki：ceil(32768×408/2MiB)×2MiB×20=280 MiB；
- 候选每会话固定＋快照预算暂估：408＋104−31.5625＋25≈505.44 MiB（近似506 MiB；详细 allocator 2MiB 对齐和快照保全另计）。

下表以原有固定预算加 checkpoint 逐会话估算，候选固定按约506MiB计；普通池容量5,120 MiB。204,800/32,768/92,160 均为精确 token 数；实际 admission 必须再算输出增长、峰值和额外快照。

| 组合 | 当前 FP8（MiB） | K6V6+小环（估 MiB） | 候选余量 | 判定用途 |
|---|---:|---:|---:|---|
| 200Ki + 2×32Ki | 4176 | 3678 | 1442 | 当前已足够，不值得换 |
| 200Ki + 2×90Ki | 5376 | 4558 | 562 | 真正有价值的边界实验 |
| 200Ki + 3×90Ki | 6808 | 5784 | -664 | 仍超限，不承诺同时驻留 |
| 200Ki + 3×90Ki，K5V5+小环 | 6808 | 5304 | -184 | 更激进仍不足；不可通过减上下文伪验收 |

注：90Ki 的旧 FP8 region 需要向上对齐23页×40MiB；非整数写法90K并不意味着可以使用小数页。500多 MiB 余量并非自动可用：如果额外高精度尾快照超过这个值，依然不 fit。

**必须生成三份账目：** ①逻辑必需的缓存 B/token；② CUDA VMM 实际每个 region 的 reserved/committed 页数；③ 完整进程峰值，包括模型、草稿、索引、PLE、工作区、graph、封组输出临时空间、host staging、峰值快照和显存碎片。不能用仅仅 malloc 成功或原生显存池 free=0 代表安全上线。

### 3.3 可复算的最小计算器（供实验执行者使用）

下面只计算上述理论数值。所有长度显式输入，不含额外正向增长。实际使用应在脚本中从运行时 shape descriptor 读取并覆核，而不是硬编码后写回产线合同。

~~~python
from math import ceil
MiB = 1 << 20
G = 2 * MiB
L, H, D = 10, 2, 256
CAP, PT, ROLLBACK = 206848, 1024, 8
FP8_SCALE = L * H * 2 * CAP * 4 / MiB
RING_ROWS = 128 * ceil((PT + 127 + ROLLBACK) / 128)
RING_MIB = RING_ROWS * L * H * D * 2 * 2 / MiB
CURRENT_FIXED = 408 + 104
NEW_FIXED = CURRENT_FIXED - FP8_SCALE + RING_MIB

def old_elastic(n):
    return 2 * L * G * ceil(n * H * D / G) / MiB

def kvarn_side_bytes(bits):
    return H * (D // 128) * (768 + 2048 * bits) // 128

def new_elastic(n, k, v):
    return L * G * sum(ceil(n * kvarn_side_bytes(b) / G)
                       for b in (k, v)) / MiB

def kvarn_logical(n, k, v):
    return n * L * sum(kvarn_side_bytes(b) for b in (k, v)) / MiB + RING_MIB

def costs(lengths, k=6, v=6):
    old = sum(CURRENT_FIXED + old_elastic(n) for n in lengths)
    # Merely an approximation: fixed carve alignment and new snapshots
    # need actual counters before admission.
    new = sum(NEW_FIXED + new_elastic(n, k, v) for n in lengths)
    return old, new

assert RING_ROWS == 1280 and RING_MIB == 25
assert kvarn_side_bytes(6) == 408
for lengths in ([200*1024, 32*1024, 32*1024],
                [200*1024, 90*1024, 90*1024],
                [200*1024] + [90*1024]*3):
    old, new = costs(lengths)
    print(lengths, round(old, 2), round(new, 2), round(5120-new, 2))
~~~

### 3.4 带寬與吞吐上的合理上界

QSA 稀疏选择的历史上限约 2048 位置，不是每 token 扫完整 200Ki K/V。只看每层共享读取一次 payload 的理想字节，10 层×2048×10240/10≈20 MiB；K6V6 payload+metadata 约16 MiB，差约4.1 MiB。以946 GB/s 量级换算理想 DRAM 传输差约4.5 μs/扫描；实际多个 Q heads/CTA 可能重读、存在 cache hit/miss、解包及 softmax 开销，故这只是字节量例子，不是单步收益上界或实测。

由于现有 DFlash2 verify 已有多行选择表、QSA indexer 独立读取、MoE 权重与其他 compute，**不能宣称少20% KV=快20% decode**。新 format 还会增加封组、Hadamard、bitplane 解包和暂存压力。若此前必须换入/搬运数百 MiB，消除搬运对端到端才可能显著；若全驻留，硬件收益不明确。以实测 P95 TTFT/ITL、成功任务/小时和主会话速度判断。

## 4. 本地实现设计：先契约后 CUDA，不复刻另一套推理引擎

### 4.1 核心目录映射与建议改造点

| 本地现有锚点 | 承担的职责 | 新路径建议 |
|---|---|---|
| [QsaKv enum / new / copy](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1136-L1179) | FP16/FP8 split K/V 以及 scales | 保持现有分支不动，新增独立 descriptor/storage，优先先 PT-only |
| [StateTxn 契约](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L29-L40) | 仅回滚未提交行，不备份已提交 K/V | append journal + versioned tile + tail snapshot/replay；禁止就地重写 |
| [SlotShape/fixed](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1994-L2039) | VMM 分区、固定状态 | 按 layout 计算 K/V 两种 region 及 128 行 metadata、tail、spare，拒绝不支持的组合 |
| [enable_pool / pool_need / checkpoint](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L4215-L4290) | 页数准入、初始及回退预留 | packed page allocator 独立小型 oracle；页对齐、checkpoint 保护及峰值计数 |
| [Lazy 入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1768-L1777) | 启用 FP8 trunk 且≤8行 | 新 format 的 capability 检查，先显式拒绝未实现路径；仅实验阶段单 slot 可暂不用 lazy |
| [QSA row-table fast path](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7169-L7179) | 按 ROW_MAP 定位 K/V/scale、idx_select、attn_sparse8 | 扩展每个 row 的 cache descriptor 和 per-query cutoff；保持基线同路径、同总 rows |
| [非 lazy QSA 读取](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7185-L7207) | prefill/单槽读取各自所选池 | 首个验证原型，使用慢速 FP32 oracle 和 immutable cold groups |
| qwen4 memory / state export / host park / prefix cache | Format identity、swap、持久快照 | 新 ID，禁止与 FP8 缓存互认；为高精尾备份建预算，不能只复制 packed |
| crates/kernels-src（以开工树为准） | SM89 CUDA 实现与图 | 先独立 codec fixtures，后 attention 同步，最后 grouped verify/graph / transfer |

建议新实验模块名（不是已经存在的文件）：`qwen4/kv_format.rs`、`qwen4/kv_tail.rs`、`qwen4/kv_tile.rs`，独立测试 `kv_format_tests.rs`、`kv_txn_tests.rs`。具体拆分遵守开工时 AGENTS.md 和仓库已有 StateLayout 风格，避免为了这项探索大改框架。

### 4.2 新 cache layout identity

建议定义进程级只读 layout descriptor（示例，命名待冻结）：
 
~~~text
KvFormatDesc {
    codec: F16 | E4M3Row | E4M3RowWithTail | KVarN,
    k_bits, v_bits, tile_rows=128, tile_cols=128,
    fit_passes, transform_version, precision_tail,
    head_dim, kv_heads, qsa_layer_count,
    fp_scale_semantics, stored_k_position_semantics,
    ring_rows, ring_policy_version, page_layout_version,
    model_identity, execution_plan_identity,
}
~~~

初期不做会话内热切换精度。不共享不同格式的 prefix、draft cache、checkpoint 或已捕获 graph。即便 K6V4、K5V5 字节数一样，也不能互换解释。progress、epoch、generation、layout hash 纳入快照/停车身份。遇到不支持的 head dimension、tile、loop、MTP、合批组合必须 fail closed 或经显式实验调度到已支持路径，不能悄悄降级导致结论失真。实测候选必须披露实际生效的 flags 与 kernel。

注意：KVarN 精度随 query 位置变化，先前相同 K/V token 在不同的 query 上可能走不同 representation。这是新模型数值配置的语义，不是 lossless cache compression。只承诺同一新格式相同历史下的 plain、spec、park/replay 一致；不能承诺和生产 FP8逐 token 相同。

### 4.3 生命周期：把 25 MiB 小环与 StateTxn 真正接起来

将存储逻辑拆为四类区域：
 
1. **sealed cold tiles**：group ID=floor(abspos/128)，已完整封组的不可变版本。每组记录有效范围、epoch、格式及物理页映射。
2. **recent FP16 ring**：保存 commit 后的近期原始行、未封组行及必要回滚余量；每个物理槽含逻辑 pos/tag，避免绕环后错读。
3. **current append workspace**：本次 QSA 投影的原始 K/V，不受环大小约束。任何当前 append 中 c≤q 的可见行可直接读取，不先环形覆盖。
4. **provisional tiles / journal**：投机或 prefill chunk 内跨组时，候选已完整但未确认的 tile 只能暂存，不可污染 shared prefix 或其他会话。

建议流程（逻辑契约，不是 CUDA API 名）：

~~~text
begin_txn(session, committed_pos)
  pin/version the committed tail and tile map
  append_projected_kv_to_workspace(rows)
  prepare:
    construct complete groups using live old ring + causal append rows
    publish only provisional tile references within this txn
  per_query:
    pos = row_table.logical_absolute_pos
    choose hot/cold by own pos, not max(batch.position)
    read current append from workspace where applicable
    perform one sparse attention over selected causal rows
  verify/commit:
    accept prefix length n
    promote only tiles wholly contained in committed history
    reconstruct a partially accepted group from original rows if necessary
    preserve last PT + open-group rows, advance ring
    release rejected provisional tile/page references
  abort:
    release provisional refs; old committed ring and tile map remain valid
~~~

具体危险点：

- q=127 的 query 不应看到第128位或之后的行；q=128 可能第一次用前一完整组的压缩结果。该组拟合可使用0..127的全部真实行，但不得使用128之后行。同一次 verify 中每行仍必须遵守同一单步规则。
- 若 8-row verify 从 124 起，候选跨128边界而后只接受到125，原已提交 group 不完整，拒绝后续行的 provisional fit 必须丢弃。若接受至128，则前一组已经完整，发布与 fresh 同格式单步相同的 tile；校验 grant/commit 边界以本地 StateTxn 定义处理 off-by-one。
- 长 prefill 4096 跨32组，也许需要为较早的 query 从原始 append workspace 读取热行、为较晚 query 从 provisional cold tiles 读压缩数据。不能等整个 append 完成后用最终 ring 表给之前所有 query。
- 并发请求中同一物理页面不能被当作另一会话的 group；ROW_MAP 按逻辑 pos/owner/epoch。不同 session 在同一个 verify 批次可处于截然不同的热冷边界。
- 24GiB 下不能为全部历史同时保留 FP16 与 KVarN。**深回退不是只有8行**：prefix cache checkpoint、prompt-end、尾标记、session rewind 可能跨数千位置。若原 FP16 行已不在环，必须选择版本化尾快照，或从更早可验证的 checkpoint 重算，而不是反量化旧块假装有原始FP16尾。checkpoint 额外 MiB、重算时间以及最大回退均入预算。
- 停车/恢复必须传输已提交的 compressed tile、元数据、live FP16 suffix、index state、GDN/PLE、draft state 及头尾指针；读取必须等真实 copy fence，不可假设搬运完成。新 format cache 保存/恢复后 plain 应与 fresh 同格式运行符合契约。
- 若某个阶段无法满足上述约束，禁止宣称兼容，保留实验分支并终止合入。

### 4.4 CUDA/SM89 设计要求

SM89 支持 CUDA warp shuffle/ballot、shared memory、FP16/INT8 Tensor Core/FP8 转换；没有原生 SM120 FP4 矩阵指令，禁止把 5090 的 UMMA/TMEM/cluster/PDL 等路径当4090通用能力。Maya 这套 CUDA 位平面算法不用 SM120 特性，**数学可迁移，kernel 性能须实测**。

最低风险实现顺序：

- CPU 标量参考先明确位序、行/列/通道参数、round-to-nearest/tie、零 scale、NaN/Inf 拒绝；以固定小 tensor 与随机 seed 创建 oracle fixtures。
- GPU codec 单独按 tile 写 bit planes；8/16 fitting passes 只有冻结合同的16为首要，8为后续消融。测试位深 6/6、7/7，再测试相同 bit sum 的不对称；不得因 block 线程数覆盖不同位宽失败而无声回退。
- attention 首先保留索引列表、mask、softmax 语义，用 unpacked reference 对比数值误差；热冷混合正确后，实现 selected-row 解码，不展开 200Ki 整个 cache。
- 一条均匀 hot 或均匀 cold segment fast path 优先于逐 element 条件分支；QSA 选择位置跨组仍正确。对局部全热/全冷先统一计算，不为优化工作错误地按 selected list rank 截尾。
- query rotate 在 post-RoPE、按128通道分段；K 与 V 参数独立，V 的逆变换在最终 cold subtotal 上一次完成。不能将旋转和未旋转向量直接累加，也不能旋转整个混合输出。
- 分别 benchmark plain 1 row、verify 4/8 rows、prefill 512/2048/4096，包含真正封组步（127→128）和非封组步。当前 C3a 总 rows≤8；9行触发另一个 prefill 路由的旧问题，不能通过 9/16 行 benchmark 偷换场景。
- graph key 要包括 layout identity、kernel variant、workspace 地址稳定性和 launch shape bucket。row-table 引入 descriptor 后仍需保持 GPU 地址稳定、不能每回合重新 capture 或 Host Sync。
- 真实 GPU 测量记录每轮封组 tile 数、解码临时区 Bytes、显存页峰值、kernel耗时、CTA/warp occupancy、PTXAS regs/local spills（静态不等于运行 bottleneck）。不以移动 profiler 中 timing 替代不挂 profiler 的 paired endpoint。
- Maya 两套 engine 下的 source/tests/tools 使用 [Project Maya Attribution License 1.0](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/LICENSES.md#L3-L45)，不是根 MIT 全覆盖。这里借鉴公开算法、公式和验证合同，独立写本地 CUDA/Rust 实现及 fixtures；不复制、翻译或变相移植具体源码，除非另行审阅授权并明确条件。

## 5. 分阶段执行合同（独立实验，不改当前台账或生产）

### 5.1 KP0：需求证明与最小 Precision Tail 消融

**目的**：先判断真实问题是不是 KV 容量。若不是，KVarN 的工程成本没有必要立即投入。

1. 读最近已有去内容性能统计/合成 session 测试，不读真实请求或回复正文。对 session 做匿名聚合：active slot 数、上下文长度 bucket、实际 decode busy-time、池 free/leased/high-water pages、admission 拒绝和等待次数、host eviction/restore bytes、copy deadline miss、主会话 P95 TTFT/ITL。历史低并发不能直接外推当前；使用既有 C2/C3 测试工具统计至少三个代表性 workload，而非数千条无关日志。
2. 确认可在既有 FP8 下稳定复现至少一个需求场景：200Ki＋两个90Ki、或实际长代理相邻多次挤出（容量原因，不是调度 bug/重复缓存）。同时记录 200Ki＋两个32Ki 正常负对照和主单会话；若所有实际负载均无容量缺口，判 DEFERRED，不实施低位宽。
3. 独立 PT-only 数据路径最小验证：同一 tokenizer/权重/加载方式、同样 QSA 索引、同样 DFlash2 config，分别 FP16 参考（只能在可 fit 的离线分段或较短对照片段）、现有 FP8、FP8+PT128、FP8+PT1024。PT0 不增加环；FP8+PT 单独为质量探针，不节省内存。只在用户确实有近端质量或容量实验需要时安排。
4. 每个 attention query，抽样记录 selected_hot_count/selected_total、mass_hot=Σ热位置softmax权重、max cold score margin、按距离分桶的 attention mass、不同层的 Q/K/V 量化误差和饱和率。不可假设 1024 的尾等于1024选中行，也不可只统计 indexer scores。
5. 如果 FP16 tail 完全不改善现有 FP8 质量，仍可作为 KVarN 错误恢复机制的对照，不得将其解释成 Qwen4 必赚技术。如果远处检索下降，直接 STOP，对 PT 长度继续加倍的探索须有新的证据。

**交付**：容量触发摘要（聚合计数，不含正文）、固定格式基线/测试 hash、PT 对照表和独立复现程序；CPU 优先，若需 GPU shadow 试验建议≤1 GPU·h，只有实际安排窗口另行确认。不修改线上 flags。

**GO**：出现明确准入或恢复瓶颈，或尾部精度可修复特定可复现质量问题；存在可保持同样上下文与调度语义的测试环境。否则 DEFERRED。

### 5.2 KP1：KVarN 低成本 CPU oracle 和离线量化候选

目标不是训练新模型，而是确认编码本身与位宽分配。

- 只采公开/合成固定 prompt 的量化前原始 K/V/Q 且同一时刻/层/位置；如果历史台账没有同身份张量，不能使用旧模型/FP8 反量化假装是 FP16 原始样本。用受控短 forward 导出最小片段，避免大量磁盘和显存成本。
- 首层/中层/末层不同 QSA 层、两 KV heads、四组128-token 标准 tile、小量极端 scale 与随机种子。原始 dtype 对齐；固定 RoPE、位置、mask、selected IDs。先用原始参考记录每个 tile K/V MSE、cosine、score 误差、attention output 误差，再做整模型。可单层固定输入证明 indexer kept IDs 完全相同；层间激活因量化改变，端到端不要求与基线 kept IDs 相同。
- 压缩候选矩阵首批只跑：
 
| ID | K | V | PT | 目的 |
|---|---:|---:|---:|---|
| A0 | FP8 | FP8 | 0 | 生产质量与速度基线 |
| A1 | FP8 | FP8 | 128 / 1024 | 独立尾部收益诊断 |
| B0 | 6 | 6 | 0 | 新历史格式本身 |
| B1 | 6 | 6 | 1024 | 主候选 |
| B2 | 7 | 5 | 1024 | 相同总码宽，检验非对称 |
| B3 | 7 | 7 | 1024 | 质量更保守的备选 |
| B4 | 6 | 5 | 1024 | 仅在B1通过且容量不足时 |
| B5 | 5 | 5 | 1024 | 条件候选；与6/4同码宽对照 |

单层 oracle 允许比较 FP16 原始张量和压缩重建，不宣称此等同全模型 KL。需要覆盖全部 2..8 编码时可做 codec 单元测试，但不需要把49个组合全部上 GPU 重新穷举。

**必须实现的 CPU 正负 fixtures**：
- Hadamard 正交性和逆变换误差；所有元素相等、全零、极端动态范围；元数据截断/损坏与 NaN 拒绝；bit-plane 编/解码每位深及双方向（K6V5 ≠ K5V6）。
- 热冷共享 softmax 的 CPU FP64 慢参考、仅热/仅冷/混合，无热或无冷分片；极大/极小 logits；对比分片的 max/lse 归并；故意冷热分别 normalize 应在负对照暴露。
- 每层两 KV heads 和真正的4-token QSA blocks；同一个 query 选出的历史位置乱序但不得重复（与本地 index contract 一致），覆盖块尾和全量短输入。
- q=0、127、128、129、127+1024、128+1024；PT=0、128、1024；position clamp 不允许无符号溢出。未来行作为负对照，任何 q 的输出不会依赖 c>q。
- 同一历史用 1/4/8/128/512/4096 append 切片，单 query precision 选择一致；量化参数来源必须相同，拟合中不得使用未提交/不可见后续组污染。
- 同一 bit sum 的不同 K/V layout hash 必须不同；保存、恢复及格式标识测试。

**阶段门**：编码/解码 reference 与 kernel-independent fixtures 完整通过；内存计算器与预期布局一致；先做 K6V6 与两个关键对照，不大范围调 PT。若公开/合成张量完全无法采集或精度风险太高，STOP。CPU 优先，短 GPU 采集或 shadow 打分≤1 GPU·h（规划而非授权）。

### 5.3 KP2：状态、VMM、并发正确性，先于优化性能

**先定义验收再实现**。拆成 KP2a 单会话、KP2b pages/park/checkpoint、KP2c C3。任何缺一项都不能作为可部署候选。CPU 单元测试、慢参考、CUDA selftest 后才运行真实请求。

事务/状态测试矩阵：

| 类别 | 用例 | 验收 |
|---|---|---|
| 封组前后 | 126~130，2046~2053；多次 ring wrap | 每个 logical query 的读源与 CPU oracle 一致，输出/状态不受 chunk 切片影响 |
| Spec partial accept | width=4/8，拒绝数0..全部，跨128；随后 replay | 同格式 greedy plain 与 spec token 等；提交后有效 cache 及 tile hash 一致 |
| Abort | prepare后、attention后、commit前 | 不改现有有效 sealed tile 和 live FP16 tail |
| Rewind | 短8行、超过ring、prompt-end历史 checkpoint | 能完全恢复或按明确路线重算；无过期FP16伪造 |
| Prefill | 512/2048/4096 chunk 边界，当前append长度大于ring | workspace读正确；短ring不覆盖本批早期query |
| QSA | 2051/2052 短全选→稀疏切点，跨4-token index 分组和128行tile | kept、mask 和候选解码的CPU oracle一致；不为PT额外选历史ID |
| Multislot | 主/子不同 pos、不同 ring wrap，单批总row≤8 | 每会话独立地址与位置，无跨slot读取；关合批/开合批同格式一致 |
| VMM | 2MiB page映射/解除映射、跨tile页边界、池满、预留增长 | 实际页统计与 allocator oracle 一致，不访问未映射地址，不泄漏页 |
| Park | 活动中请求换出、4MiB copier、restore/prefix hit、重复恢复 | cache identity 对上，copy fence 后可读，状态及输出与 fresh 同格式一致 |
| Graph | 同layout重放、新shape、不同layout/cache epoch | 无错复用graph，无每轮隐式再capture或host sync |
| Cancellation | 请求取消/断开、slot重用、异常进入回退 | 清理 provisional页，隔离 owner/tag，无污染 |
| Snapshot | 导出/导入、格式/版本错配、元数据截断 | 明确reject；旧FP8快照不被低位宽读取；备份线完整 |

数值允许两层口径：单个 CUDA kernel 与同格式慢参考按先冻结的 FP32 累积容差；离散状态/索引/页分配要精确，固定 build 同格式 plain/spec/park 的 greedy 输出及确定性状态门严格。采样测 judge_drawn 的真实目标 p/q 守恒、分布性与固定格式的正确 replay；不得将“跨格式同种子不同输出”自动判 bug，也不能用采样随机性掩护同格式事务不一致。必要时固定已有 sampler trace 逐行核对 p/q，不接触私人生产文本。

特别检查：原本一条缓存写 raw/signature 长度×dtype 的所有代码，从 `QsaKv::new` 到 `StateSlot`、prefix cache、Checkpoint、copy planner、restore 与 clear_graphs；新增 ring 和 provisional tile 的 memory accounting 必须可从实测计数反推。先单槽隔离，不能只跑单槽就标记整个 C3 通过。

**GO**：原来 FP8 默认关新 flag 的全部 selftest/单测/HTTP 通过；新格式状态 fixtures 与整条 plain/spec 路径通过；页分配无泄漏、峰值在合同内。任何已提交状态污染、负对照未触发、graph 错读、无恢复途径，都判 FAIL。建议先 CPU 完成，在专门 GPU 窗口≤2 GPU·h smoke；失败不扩大窗口。

### 5.4 KP3：SM89 Attention kernel 性能/质量闭环

先运行正确慢原型，再逐个消融：
 
1. 基线 FP8 / 当前图；FP8+PT；K6V6+PT0；K6V6+PT1024 slow oracle；
2. 在相同 layout 下，每 tile 直接解包已选中行、解包临时区 reuse；只在 QSA 选中的位置读取；
3. Hot-only / cold-only segment fast path；
4. 冷热共享 softmax、cold subtotal 一次逆转；
5. 多行 verify 重用冷数据读取、保持8行预算，不改变 QSA 选择/acceptance；
6. 封组 kernel 区分当组写入代价与每轮读代价，优先验证不阻塞 decode 的合法后台任务（不能晚于下一次真正需要该 tile 的 query）。不得把未来已知 token 写到早前 query 的拟合组内。

每一步与同格式前序 A/B 比，再看相对生产 FP8 的净成本。不要同时更改 PP chunk、draft、量化权重、temperature 或 scheduler 才得出“提速”。若 FP8+PT 单独已经提供质量优势，但新压缩削弱质量，停在既有 FP8＋可选PT研究，不宣称容量收益。

**Kernel 指标**：bytes selected/read、metadata read、seal tile number、enqueue/graph launch、kernel busy time、prefill、whole round p50/p95/p99、平均/尾延迟、接受 token/轮和真实 width、各类分支比例、峰值显存/工作区。时间以未挂 profiler 的同机配对为决策，profiler只解释根因；驱动、P-state、温度、时钟和 power 限制固定或记录（不执行驱动改装）。

工作负载 8Ki、32Ki、128Ki、200Ki，长上下文前缀命中 / 冷 prefill 都覆盖；8Ki 和 32Ki 真实短 session 不能退化。prefill 512/2048/4096 为测试因素，但配对主合同使用目前线上相同值。128Ki 与 200Ki 的 long output，至少512以上输出 token 或等量完整真实任务。运行顺序 ABBA 或随机交替，技术 microbench 每 arm≥5 次；端到端按提示组/任务配对，避免把 20k decode rounds 当独立样本。

**建议预冻结性能门**（与现有 C3 台账粒度一致，而非现有冻结合同）：
- 机器状态一致，原 FP8 default-off regression 全过；
- 单会话 warmed P95 ITL/whole round ≤基线1.03；短桶 P95 TTFT ≤1.03；冷 prefill P95≤1.03，若数据噪声大补配对，不放宽门；
- 相同上下文和 draft 的总体接受率/committed per round 不应显著下降，建议相对下界0.97（需配合 CI，不能只看平均）；若候选更慢，必须由 KP4 证明可复现的任务级净收益，且主会话 P95保护，不能只报节省字节。
- 不以单 kernel 高速覆盖 whole request 回退。没有容量压力时总体收益低于3%且增加复杂度，NO_BENEFIT。

### 5.5 KP4：完整 Agent workload 容量与收益验收

**关键场景：1 主 200Ki、2 子 90Ki**，保留实际的长上下文输入及输出预算，不作弊压缩历史、不跳过错误请求、不改推理强度。与 C3a 生产相同动态 row allocation、主/背景优先级、draft temperature、sampling/greedy、Pi/Codex 工具定义、到达时间/并发数，统一池仍5120MiB。对照：
 
- R0：原 FP8＋C3a，正常 park/offload，不限制子代理长度；
- R1：已通过质量门的 K6V6＋PT1024 小环，其他不动；
- R2：原 FP8，但是仅在合约允许、能保持相同峰值安全的情况下扩大 pool 的单独系统级对照（不能擅自占用线上 GPU）。目的是判断新增编码的收益是不是简单增加几百 MiB 池就能达到。
- R3：原 FP8＋同样 backlog、容量明确不紧的 200Ki＋双32Ki 负对照；新格式也跑该场景作成本测量。
- R4：压力上限200Ki＋3×90Ki，预期 K6V6 仍不 fit，只验证按策略合法 park/restore 与不 OOM，不以全常驻为目标。

记录实际池 charge、fixed/slack、输出增长预留、主/子 slot residency、park次数、host搬运Bytes、换入耗时、被阻塞 wall、成功任务/小时、最终完成时间、每 session TTFT/ITL、总 generated tokens、首轮密集 prefill、draft acceptance、峰值 power/VRAM。每 arm 相同数量完整任务和到达序列；至少30组配对可做初步性能估计，正式样本量按方差/质量置信区间重新冻结。

**部署 GO 的核心收益门**：
- 实际驻留200Ki＋2×90Ki（包括合同规定的输出增长量/必要快照）且原基线需非零换入或等待；实际页计数证明降低压力。若没有新准入，则至少实省512MiB实际 pool 且可证明显著减少 host restore。
- 容量压力组 host restore/wait wall 减少≥20%，或者成功任务/小时提升≥10%；主会话 P95 TTFT/ITL 不劣于基线1.03，并报告95%配对区间。不能以某个后台平均提升牺牲主会话体验。
- 容量充足组端到端/短 context 无明显退化（上述1.03门）；若常规场景明显变慢，暂保持 feature flag 实验态，不做自动动态精度切换。后续若研判按 workload 启动不同 profile，需新合同、单独进程/命名缓存，保证已存在前缀不可互认。
- 整套任务质量和工具副作用门全部通过（下一章），实际峰值安全且停机/回滚脚本已经演练。若只解决合成压力但正常工作没触发，不部署。

预估预算：KP3 单 GPU trial 建议≤2 GPU·h；KP4 smoke≤2 GPU·h，再根据 CIs 请求独立确认窗口。不要与 Loop 研究抢生产 GPU，也不要为了完成预算上限强行执行质量未过的 arm。

## 6. 质量评测、复现与决策规则

### 6.1 质量门必须在性能门之前

按由便宜到昂贵的顺序：

- **T0 数值与模型质量**：FP16 reference 在可容纳的统一测试范围；比较 FP8 与候选相对于同一 teacher-forced reference 的 NLL、KL mean/P50/P95/P99/P99.9/max、top1 稳定性及 top-k overlap。固定 prompt/IDs、模型、temperature、softcap 与采分位置。不能将 Maya 旧阈值直接视为本地门。
- **建议筛选门（开跑前冻结）**：相对生产 FP8，mean KL ≤1.10×，P99 ≤1.15×，top1 同意率差不超过0.5pp；每个长度桶及选定压力桶均统计，FP8 baseline 近零时改为预注册绝对误差阈值（先在重复 FP8 A/A 中估计噪声，禁止看候选结果之后调门）。极端 KL 逐例记录并定位，若工具关键 token 或远距目标显著变差直接否决，即使 mean 过门。对于 FP16 长度不能完整装下，应优先使用同机受控离线参考、或报告该指标缺测；不能以另一个 backend/模型的 F16 数字冒充同模型 reference。
- **T1 长上下文检索**：复用台账已有120K/190K双跳与干扰测试 [历史合同与任务记录](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L2570-L2576)，增加跨 tail 边界与远距离定点。近端1024内、尾部边缘、32K/128K/190K远端；第一条证据远、第二条近以及两条证据都远；近端假更新、同义改写零关键字、伪工具名/错误参数。区分召回和推理错误。远距检索任何预注册强制关键用例失败则记 FAIL，不能被近期加权平均掩盖。
- **T2 Agent 任务**：使用已批准的公开/合成 dev 集，Pi/Codex 固定 harness 版本、xhigh、工具和限制。记录正确率、任务成功、工具名/参数/hidden assertions、合理格式、截断/拒答/死循环、所需 token 和总墙钟。先现有开发集，独立确认集不参与选位宽、PT、threshold。不能访问或推断私有生产输入。
- **T3 Spec 保真**：同格式 greedy plain/spec token 一致；同格式 sampler/score p,q 正确（目标平稳的分布语义，不能要求不同 KV 格式固定种子完全一致）；性能按真实 DFlash2 accept/verify/copy 路径。尤其考察封组临界点的 accepted prefix 行数是否导致 output mismatch。
 
质量最终指标：任务成功率的配对非劣门（建议差值的单侧/双侧约定95%区间下界≥−1.5pp，开发集只筛选不做质量证明）。按任务组 bootstrap 或 paired permutation，避免把连续 token 当样本；样本量由不一致率决定，估计10%成对结果不一致时，要把1.5pp级差异界定得足够窄通常需要远多于几百个独立题（近似 n≈1.96²×.1/.015²≈1707，真实聚类需更大）。如果样本不足以确认非劣，结果记 HOLD，不能标 PASS/无损。少量关键长任务适用于证伪，不是正式质量等价证明。

### 6.2 实验隔离与 feature flags（拟议命名）

| 实验 flag / 参数 | 值 | 默认与回滚 |
|---|---|---|
| ASTRAL_Q4_KV（现有） | fp8 / f16 | 完全保持现有合法语义，不修改生产值 |
| ASTRAL_Q4_KV_EXPERIMENT（建议） | off / fp8_pt / kvarn | off；不得与不支持的 native MTP/loop组合隐式开启 |
| ASTRAL_Q4_KV_TAIL（建议） | 0 / 128 / 1024 | 0；仅实验启用 |
| ASTRAL_Q4_KV_KBITS / VBITS（建议） | 6 / 6 等 | 仅 kvarn 生效 |
| ASTRAL_Q4_KV_FIT_PASSES（建议） | 16 | 冻结16，其他另合同 |
| ASTRAL_Q4_KV_TAIL_RING（建议） | compact / legacy | 实验显式；compact 不满足深回退则 fail / 受控 replay |
| ASTRAL_Q4_KV_PROFILE（建议） | 布局/版本哈希 | 与 graph/cache identity 绑定，启动打印真实生效状态 |

这些不是现有支持参数；实现阶段若最终参数名不同，在合同和回执中统一记录。不能让脚本写入不存在的 env 看起来通过。实现前按仓库规则冻结 tasks/contracts、隔离 worktree 和测试分支，不改主分支，不触碰线上配置、服务、模型文件。保存旧二进制/profile 和回滚条件，测试路线内以专用端口/实例、公开合成输入进行。生产切换及长 GPU 窗口需另行批准。
 
如最终上线评审通过，必须把原 FP8 cache/layout 独立保留，禁止读取新格式的 checkpoint 作为旧格式。出错时回退进程级 profile＋对应 binary，冷重建受影响会话（明确延迟代价），不调用旧快照误解释，不丢已有可恢复的用户状态。不在生产 live session 中对同一 cache 原地换位宽。无生产上线就无需执行生产回滚。

### 6.3 实验产物与复现契约

建议独立研究目录（非本次实际修改）`ledger/research/<date>/kvarn-pt/`，工具 `ledger/tools/q4/kvarn/` 下保存：
 
- contract.json：基线和候选 commit/build SHA、模型 hash/量化分组、qsa精度/shape、drafter hash、driver/SM、context/slot/growth、tail/codec/hash、seed、负载 input IDs hash、harness 版本、样本冻结日期、预注册门。
- capacity.py：逻辑字节、页对齐、固定区、真实 reservation 和 checkpoint 对账；单测包括200Ki+2×90Ki、3×90Ki，实际打印高水位和增长预算。
- codec_oracle.py：公开 tensor fixtures、拟合与读取、shared softmax、query cutoff；输出 hash 和误差表。
- txn_cases.jsonl：仅合成场景，覆盖矩阵全部边界，随运行记录 sample ID、pos、txn id、commit n、tile/ring version、expected/actual hash；不附真实请求 token。
- run_ab.sh / verify.sh / report.py：同一 build 各 arm 明确环境、argv、随机化顺序、output diff/accept 轮计数、聚合 metrics、配对 bootstrap CI、自动 gate classification。命令结果完整留档，不隐藏失败。
- summary.md / receipt.json：每次只报真实已运行项目；区分 NOT_RUN、INVALID、FAIL、NO_BENEFIT、HOLD、PASS。回执包含重复次数、运行时间、峰值、退出码、scope 和回滚机制。
 
证据充分后按原项目流程更新任务登记、CHANGELOG、manifest、check_package、CI，再提交独立 PR。文档只规定将来如何做，本次未做 PR、不变更已验证的台账记录。

## 7. Inkling 循环模型是否可借鉴？

有潜在价值，但应作为独立分支，不能用Qwen4试验替代。

- Inkling A1/A4 当前重复 core 的每个 visit 有自己的状态；已完成 T44 的全局 KV8，SWA 的局部窗口语义保持 FP16。KVarN 不是跨 loop KV 共享，也不等同 R17 的 K/V＋conv替换。即使相同物理层被执行多次，不同 pass 的 hidden、K/V 和量化统计也可能不同。
- 只有 global visit 的长历史存储是初期合理研究范围。SWA 本身有精度和窗口约束，GDN/conv/草稿 KV、loop state 不随压缩自动变小。任何省出的内存不能通过减少循环次数或剥夺 DSpark/DFlash2 来冒充节约。
- [T44 结果](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L297-L299) 和 [SealKV 既有复核](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L359-L359) 是基线约束。旧方案已规定有真实容量失败、或长生成 decode 成为瓶颈才重开；不要重复单独探索 NVFP4/K4/BMS 或提前重开跨 pass 共享。
- 可借 Qwen4 codec oracle 和事务边界 fixture，但要独立固定 Inkling 模型 A1/A4、plan R1/R2/R3、global slots/width、SWA mask、独立 pass cache key。若实际 layer visit 和 shape 不相同，从当前源码与模型 identity 重算容量，不外推前面的413MiB。
- 条件性最小实验 KP5-I：真实容量限制被证明且 Inkling 计划回归后，先在一个 global visit 拿量化前 Q/K/V，按 R1/R2/R3 分别比较8/8现状、FP8+PT、6/6+PT，解码内外 liveness/检索和每 pass 误差分别报告；保住 loop 执行语义后才做 G2、长检索、DSpark/DFlash2 真实 wall 和首轮生成质量。严禁跨 loop 共用 tile、从 pass1复制尺度到 pass3，或因质量不达标临时减少 loop。
- 如后续确实要训练适应不同位宽的 adapter，必须独立模型研究合同，先有冻结 base 的证据；本方案目标是 inference-time cache 存储/读取，不涉及训练。

## 8. 最终执行决策表

| 条件 | 决策 | 后续 |
|---|---|---|
| 当前多会话无真实换入或容量压力 | DEFERRED | 只留合同，原 FP8生产不变 |
| 只有近期精度有可验证改善 | PT 研究 | 不把 FP8+PT 当作压缩或吞吐收益 |
| K6V6 数值通过但不能安全处理深回退/C3 | FAIL/HOLD | 解决 immutable state 与实际 ring 容量；不部署 |
| K6V6 小环实际可扩大驻留，但主会话变慢 | NO_BENEFIT | 分解 seal burst、unpack/graph/cache copy，若无可修复证据停 |
| K6V6 容量不足而 K7V7 质量更好 | HOLD | 根据需求判断是否值得 6/5 或 5/5；不盲试2–4bit |
| 新格式通过质量/事务，200Ki＋双90Ki可驻留并提高实际成功任务吞吐 | PASS（候选） | 提独立 PR、重新确认 GPU窗口/上线；保留FP8回滚 |
| Inkling 实际容量限制重新出现且原计划允许 | KP5-I | 独立实验、按每个 pass 单独验证 |

**最终建议：** 这个专项真正的新价值是用 K6V6 把已有 FP8 QSA 的历史 K/V 进一步压缩、用原始 FP16 尾保住近期精度，并通过小环和事务化封组打通 C3。在单路 decode 中，没有可靠证据支持显著加速；在长主会话＋双长子代理下，容量跨越可能产生实际可感知的改善。先证明问题和质量，再投入 kernel 工程。不要求强制留4GiB，也不把可用显存填满当作成功标准。

---

## 附录：来源索引（执行前固定 revision）

**上游原始材料：**
- [Maya #2149，Mistral 5 Nano PR](https://github.com/mw00/project-maya/pull/2149)
- [Maya #1938，Qwen4 PR](https://github.com/mw00/project-maya/pull/1938)
- [v1.2.38 对应 commit](https://github.com/mw00/project-maya/commit/3f853fb6b058ab1143480d56886f06f067ce59e2)
- [NEMOCHONK_KVARN_PT_PLAN.md](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/docs/NEMOCHONK_KVARN_PT_PLAN.md)
- [Qwen4 K/V benchmark](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/docs/qwen4moe/KV_BENCHMARKS.md)
- [tile format](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/qwen4moe/q4_kvarn.h) / [seal](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/qwen4moe/gpu/q4k_kvarn.h) / [packed attention](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/qwen4moe/gpu/q4k_attn_packed.h)
- [旧 Qwen4 ring planner](https://github.com/Anbeeld/project-maya/blob/a7df15f49c3ddbf561047f2ad41ce70f242ea2a9/src/qwen4moe/q4_dev_step.cpp#L1017-L1026)
- [Nemo append/store](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/gpu/nc_kvarn_store.cuh) / [sparse attn](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/gpu/nc_kvarn_attn.cuh) / [prefill](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/src/nemochonk/gpu/nc_kvarn_prefill.cuh)
- [项目授权范围](https://github.com/mw00/project-maya/blob/3f853fb6b058ab1143480d56886f06f067ce59e2/LICENSES.md)

**本项目原始材料：**
- [engine/Qwen4 session](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs)
- [engine/Qwen4 memory](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/memory.rs)
- [Qwen4多会话方案](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/projects/qwen4/Qwen4_4090_多会话并发与统一KV调度方案_20261222.md)
- [C2 回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_kv2_20261222/README.md)
- [12-11 QSA KV复核](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/research/20261211/qsa-kv-plan-review.md)
- [实验台账 07_tasks](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md)
- [CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/CHANGELOG.md)

**证据标签**：上游报告数字、源码可读结构、当前台账已记录实测、数学容量推算、建议验收阈值是五类不同事实。本文不把推算冒充 GPU 实测，也不把建议门写成已通过合同。
