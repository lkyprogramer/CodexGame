# Refract × Qwen4 / Inkling：RTX 4090 独立后续探索与优化方案

**2026-12-26｜独立技术研究与实施计划｜非生产变更授权**

> 本文基于两位 Astra 6.2 Max 子代理对 Refract 的独立源码审计、现有引擎及实验台账的交叉复核，以及后续 CPU 数学控制设计。以真正改善用户业务任务质量、吞吐或秒/成功为目标，不重复已结案实验。每个 RF 卡独立开关、独立证据、独立停止条件；只在对应前置成立后实施。本文不授权跑生产 GPU、替换权重、改变服务、启动 Colab 或修改历史台账。

## 0. 核心决策和推荐顺序

| 阶段 | 技术 | 当前实际痛点 | 第一笔投入 | 晋级条件 |
|---|---|---|---|---|
| P0 RF01–03 | 按路由条件校准专家、固定大小 scale 重拟合 | IQ3 系专家在 F2 近似名查找损失，无法全换 NVFP4 | CPU 数值 oracle、四层因果对照、同字节重编码 | 同模型完整部署配置，独立题集修复质量且无明显性能/容量退化 |
| P0 RF04 | QSA 同会话 query 组选块并集 | verify 可能重复读取同一 sparse KV | 现有或合成 trace 测重叠，推导 DRAM 实际上界 | 真实 SM89 热路径可节省≥3%模型时间的可信证据 |
| P1 RF05 | 跨会话 ragged prefill | 主 session + 双子代理同时有未缓存尾段 | CPU 回放统计自然就绪重叠 | 不等待凑批，业务 P95 与总成功吞吐过门 |
| P1 RF06 | JSON Schema 约束输出 | v522 尚不支持 strict:true、json_schema | CPU parser/DFA oracle、真实需求计数 | Fail-closed、语义正确、不破坏非 strict 快路径 |
| P1 RF07 | Inkling H128+保护首遍的生产者融合 | 已做跨遍激活量化模拟但未完成 W4A8 SM89 验收 | 核对原方案并做最小条件性融合 | 质量门通过、4090 真 prefill 收益 |
| P2 RF08 | PHOTON 分层多速率 latent recurrence | 将来原生循环模型每 token 反复执行大量层 | 只做小模型研究设计 | 独立训练、严格递归一致性和真实墙钟证据 |

**推荐实际开始点：RF00、RF01、RF04 的 CPU 部分。** RF01 最有机会给现有模型恢复能力，RF04 最贴近底层推理加速。RF05、RF06 可由另一 Agent 分开准备，不依赖量化工程。RF07 只能接续 Inkling 已有 LoopQuant 计划；RF08 是技术储备而非生产依赖。无需引入 Zig/Metal 后端、RFRT 格式或完整 HINT8 模型。

## 1. 证据锁定与现有工程基线

### 1.1 固定源码

- [Refract @710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8, 0.5.12-experimental](https://github.com/CerebralCoding/refract/tree/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8)
- [本引擎 main @a997255ad1c8ed9b116d2f94a075ead7f23f3378](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378)
- [CodexGame 4090-report @8ad9cf9dba1b552e9431b95542a03affc3baf6d3，v3.0.522](https://github.com/lkyprogramer/CodexGame/tree/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger)
- [实验任务唯一真源 07_tasks.md](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/docs/07_tasks.md)，[CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/CHANGELOG.md)。
- 执行时重新取 HEAD、分支、实际生产 build/model fingerprint；本轮复核三者仍为上述提交。v522 修复和候选实测已入账，生产恢复原 52f00d6，并非已部署 a997255。读最新 AGENTS.md 与权限合同。

**许可证**：Refract Apache-2.0，检查 [LICENSE](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/LICENSE)、NOTICE、THIRD_PARTY_NOTICES.md；论文、模型、训练集单独核对，不认为模型卡许可证自动覆盖所有资产。这里更推荐借数学方案独立实现，现有 Rust/CUDA 服务不引入 Zig/Metal runtime。

### 1.2 本机真实限制和已验证结果

| 指标 | 本机事实 |
|---|---|
| GPU | RTX4090 SM89 Ada，24,564 MiB VRAM，实测带宽约945.9 GB/s，无原生 FP4 tensor core |
| CPU/主存 | Xeon Silver4216 16C32T，62.46 GiB RAM，PCIe3×16 pinned H2D约8.1GB/s，SSD历史约433GiB可用 |
| 主模型 | Qwen4-35B-A3B，GSQ-RCO 混合 IQ 专家 payload12.22GiB，Swift attention overlay，Q6 dense、BF16 HC、混合精度 head、Q6 DFlash2 T3，FP8 QSA KV，FP32 pooled4 index |
| Context / concurrency | 服务 cap206,848，20万主会话、parking、≤8 row cross-session verify，VMM pool5120MiB，用户不强制保留4GiB；按实际峰值和业务容量验收 |
| v517 历史 | 8/32/128/200K冷 prefill .641/2.470/10.098/16.106s；plain4.32/4.36/4.66/4.87ms/token，spec2.31/2.26/2.43/2.42ms/token |
| Pi T3 | 80,763 tokens/23,341 rounds =3.4601 committed/round，2.103ms/token，7.2755ms/round；width8 verify中位8.032ms |
| KV3 | 单主247 tok/s，+1/2/3个后台224/200/202；真实部分重叠2/4路合计1.108/1.305，未达原1.2/1.4门；width9–16关闭 |
| v518 Taskbench high | 55题×5，249/275；86.7s/成功，模型28.7s，工具占总时间约64%；原草稿模型时间比已微调草稿多5.7%，含工具仅2.1% |
| v522 | CPU压力512种子失败11→3→0，GPU803/803，固定3104回放模型耗时比0.9995[.9987,1.0002]；实际候选157/165，计入两个约1800s timeout；生产恢复52f00d6 |

上述数据是对应快照的历史证据，不是新实验基线。所有 RF 卡测量前都要在实际同机/同版本/同环境重新跑 matched baseline。尤其 high 不是用户生产默认 xhigh；不要混算。

### 1.3 Refract 的定位和性能边界

Refract 为 Apple Silicon 的原生 Zig/Metal 4 多模型引擎，RFRT v1 64B alignment、SHA256、mmap；最新要求 macOS26+，测试 M5 Max 128GiB / Apple10 NAX。纯 HINT8-PC 256点 signed FWHT + 每输出通道 FP32 scale，native int8×int8 或 half×int8 NAX。Qwen4 40层 GDN/QSA/HC/MoE **明确是非 PHOTON native path**；Muse-Glimmer/Qwen3.8 的 runtime 和 PHOTON 独立模型也不要混为一谈。

[README 原始性能表](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/README.md)：

| Qwen4 M5 Max 指标 | cascade0.5.10（旧版） | MTP0.5.12 | 注意 |
|---|---:|---:|---|
| greedy 192 token短 decode |172.9|184.4 tok/s|不是纯 plain 也非本机生产|
| short TTFT |66ms|65ms|短 prompt|
| 冷10.4K prefill |6987.9|6891.5 tok/s|chunk8192，未到200K|
| predictable/novel greedy |365.2/142.9|263.6/139.3 tok/s|内容敏感|
| 2/4/6/8路聚合 |309.2/441.9/587.8/596.3|273.9/398.3/508.4/547.4|不是 isolated ragged prefill ablation|
| 16K decode |151.4|158.5 tok/s|与4090不同量化/上下文|

RFRT Qwen4 文件55.08GiB；GPU 权重33.93GiB cascade/34.49GiB MTP，wired59.48/60.85GiB；20.27GiB 是 PLE 表，0B GPU 是表的 CPU mmap fallback，绝非整个模型0B/20.27GiB。GPU 权重已经超 RTX4090 和 M1 Pro32GB可安全常驻容量。M5 的 NAX、UMA、Metal command queue 不能直接移植。G6 的并发 2.49×–2.85× 是 [16.53M 合成 FP32 fixture](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/benchmarks/BENCHMARKS.md)，128+128 token，不是 Qwen4 大模型。不要据此预测 SM89。

## 2. RF01–03 最重要方向：同显存预算恢复专家质量

### 2.1 本项目确凿问题

[v518质量归因原始结果](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md)，[逐项 verdict](https://github.com/lkyprogramer/CodexGame/blob/df742e20f41f11a43ebebce1a8ca26fa5a2bd2ba/ledger/tools/q4/results/q4_qattr_20261225/verdicts.txt)：

| 臂（192题） | 通过 | 解释 |
|---|---:|---|
| R0 NVFP4 无 overlay/无草稿 |178|高精参考|
| O NVFP4 + Swift |180|overlay 单独无损|
| E IQ3 系专家，无 overlay |164|仅专家切换，−7.29pp，p=.0047|
| EO IQ3 系+overlay，其余基本 |141|不是完整部署；存在交互|
| A 实际部署无思考 |165|不能同EO混称|
| An 去 overlay |163|保留 Swift，移除多用 tokens|
| R0思考 |186| |
| A思考 |183|p=.25，未证明等价 |

R0→E 是20个新错、6个新对，净−14，深度3贡献−10（60→50），深度5 −1，深度8 −3。改善目标是增加 repaired cases，同时控制 new regressions，而不是只在原错题调参。xhigh 是真实业务，思考关闭的 F2 只是敏感的诊断，不是全面能力评测。NVFP4 专家16.88GiB，IQ3系12.22GiB，换回原精度增加约4.66GiB 挤掉已验证的上下文/草稿。

早期 [quant-migration-review](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/research/20261208/quant-migration-review.md) 核实本机所谓 IQ3_S 实际由120张专家矩阵组成：IQ3_S 91、IQ3_XXS16、IQ2_S5、IQ2_XXS4、IQ1_M2、IQ2_XS2；MTP另3张Q4_K。早期官方 BF16 5个 shard 含 L0/L1/L2/L39 donor，需重核实是否仍在。前三层 gate/up IQ2_XXS/IQ1_M 抽查权重相对误差0.38–0.53，L39为 IQ3_S。权重 MSE大不等于造成 F2；先做因果归因。

### 2.2 Refract 真实算法及启示

[convert.zig L3456–3537](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/convert.zig#L3456-L3537)，[down校准 L3552–3587](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/convert.zig#L3552-L3587)，[quant moments](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/core/quant.zig#L1068-L1145)。

每层实际 top8 router决定每个 expert 的样本集 I_e。计算二阶矩 H_e=Σ_{t∈I_e}x_t x_t^T/n_e，而普通全层 H_all 用所有 tokens。gate/up 中 n_e≥64 才用 H'_e=.75 H_e+.25 H_all，否则 H_all；down用已经量化过 gate/up 的 SwiGLU 输出形成各专家自己的统计，低支持直接 RTN，不是同一个先验混合。上游按激活样本计数，而非按路由权重加权；路由权重作为输出组合使用。64 是启发式，256维 block Hessian 64例可能秩亏，要靠 shrinkage 和 damping。Top8/256 平均每专家曝光 n/32，2048 tokens才平均64，实际不均匀；默认512平均16。

该路径仅在显式 GPTQ scope all 启用，默认 use_gptq=false，开启时默认 trunk；[合成单测](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/tests/gptq_hint8_test.zig#L86-L158) MSE 优于 RTN，不代表真正 F2 修复；[HF 发布卡](https://huggingface.co/CerebralCoding/Qwen4-35B-A3B-Refract-HINT8) 明确 RNE，并无该专家 GPTQ 的 matched 盲测证据。[readExpertLinearAsF32](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/convert.zig#L2548-L2625) 逐专家切片读原 BF16/MLX；完整逐层 calibration 会访问所有源权重，但不需要全部 FP32 同时驻内存。仅从已量化 IQ 权重无法找回丢失信息。迁移的是统计与目标，不是照抄 HINT8 GPTQ Hessian 给 IQ3 codebook。

本地 [weights.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/weights.rs#L304-L338) 每层 gate/up 同格式，down可另选；整张量上传而非逐 expert 任意混 dtype。现有 [iq_gemv.cuh DP4A](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/kernels-src/cu/gemv/iq_gemv.cuh#L349-L358)、[iq_gemm.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/kernels-src/cu/gemv/iq_gemm.cuh) 已实现 IQ×INT8/MMA。故优先按原格式重编码，不触及 CUDA。

### 2.3 全新低成本控制：IQ3_S 固定码、仅 refit FP16 block scale

L39 作**格式 sentinel**，不能先认定它是致病层。参照 [本地 QE review](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/research/20261208/qe-review.md) 与 [ggml canonical decoder](https://github.com/ggml-org/llama.cpp/blob/master/ggml/src/ggml-quants.c)（执行时 pin exact commit）。IQ3_S 每256权重 block 110B；把固定 indices/signs/subscale nibble（乘数1+2×nibble）解成 u，原 block 标量 d 为 binary16，解码近似 w_q=d u。只修改现有 d 字段，不改码、subscale、shape、ABI、byte length、resident weights。

设 BF16 donor w、PSD moment H，最小化 E(d)=(w−du)^T H(w−du)；若 u^T H u>0，连续非负最优解 d*=max(0,u^THw/(u^THu))。在 d* 的相邻合法有限 FP16 值与原 d 上，用真实 decoder rounding 重算实际目标，取最低；数值 tie、缺 support、零分母、非有限输入、异常原 scale 保留原值并报告。先 diagonal H（每通道能量），省内存；下一步才 block full Gram/shrinkage。跨块误差项、激活耦合、GDN状态累积被忽略，块优化不保证整层或任务准确率。

~~~
fixture:
  input original raw block, BF16 reference, H, support
  decode original -> exact existing kernel-compatible u
  fit analytic continuous d (float64)
  enumerate legal adjacent FP16 bracket + old d
  use actual decoder and weighted loss to select
  clone bytes: only existing d field changes
  if no improvement or tie: preserve old
  assert payload_nbytes == baseline && all non-d bytes identical
~~~

额外研究已用24个合成 quadratic cases，比较相邻合法值和遍历所有31,744个非负有限 binary16 值，理想二次目标最大不一致0。它只证明数学选择在该 synthetic 条件成立，不是引擎 decoder、F2 或真实 quant improvement PASS。需要 actual decoder 与 round-trip oracle。全量 scale-only 输出 hash 会变化，不能声称模型 bit-exact，仅字节数/layout 不变。

**三臂直接回答路由信息是否有用**：A unchanged、B global H refit d、C route-conditioned H_e refit d。固定相同原权重、相同 code/subscale、同数据、相同 held-out，控制优化自由度相同；再加 D 随机匹配频率的 expert 置换作为阴性对照。分开 gate/up/down attribution，down 每臂使用各自量化 gate/up 后的真实激活而非错误共用 BF16 中间结果。不得用 F2 裁决集拟合。

### 2.4 目标与可执行量化闸门

1. 同字节、原 tensor ABI 和 kernel、resident footprint 不增加；新权重 identity 必须隔离 prefix/cache，不能复用原模型生成的 KV。
2. 优先 L0/L1/L2/L39 单层 BF16/donor 受控替代，以固定 prefix和同 routed IDs 计算局部误差，再自然路由观察后续 expert flip、正确/干扰 logit margin。局部替代可在 CPU/隔离 reference 间接验证，不要求全 BF16 模型同驻 GPU。
3. 预注册独立 F2 dev/confirm，按 name/template/seed 分组不重叠；每题两反事实均正确，分别报告 depth3/5/8、20/6 的修复/反向损失。历史192仅做历史诊断；新增至少192题作为探索，不足则不宣布确定结论。
4. B→C 在 held-out expert output weighted error 和正确实体 margin 有可复现增益，且在 F2 新 paired test 相对 A 质量提升。建议初始实用目标 +4pp（约8/192净）、paired 95% CI下界>0；若 sample power 不足标 INCONCLUSIVE。不要承诺一定追回14题。
5. E1/NLL 尾部、中文/Java、xhigh工具、DFlash2 accept、8/32/128/200K 上下文及多会话无新增显著质量回归；按仓库数值变化 real2/real3 合同。
6. 如果找到因果层但 scale-only无收益，不能说 conditional calibration 被证伪；意味着单个 scale自由度不足。下一阶段才同 bits 的 codebook重新拟合或整张量精度预算重分配（本地支持的 layer×gate_up/down）。不能直接逐专家任意混 dtype，除非另行设计并证明 kernel成本。

## 3. RF04：同一个 session 的多 query QSA KV并集读取

### 3.1 原理、源证据、局部空白

Qwen4 native QSA 10层、16Q/2KV heads D256、GQA8:1；单独4Q/1K×128 indexer，4-token pooled block、每行选512 blocks（2048 tokens加尾）。当前 SM89 [attn_mma.cuh L27–62](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/kernels-src/cu/qwen4/attn_mma.cuh#L27-L62) 各 query z 读取自己的 kept[z*K]。而 Refract 使用 [四行并集及 membership mask 构造](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/kernels/qwen4_moe.metal#L15873-L15955)，[消费 kernel](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/kernels/qwen4_moe.metal#L16442-L16535)，[per-slot dispatch](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/session.zig#L13846-L13919)。

做法：
- 仅同 session、同 generation、同 layer、同 KV配置的相邻 row 分组；B=2/4。
- 各 row 的原生 selected set S_i，不改变索引器 score、top-k budget、位置、RoPE；形成 U=∪S_i，每个 block 带 B位 membership。
- 每个物理 block只读 K/V/scale 一次（目标 kernel 内），逐 query 根据 membership和因果尾位置做自己 attention。softmax max/sum/output 逐行保持独立，不能把 union所有 block 都加入每行。
- 尾不满4 token、不同 paste/cancel/rollback、FP8 scale per-token/head、不同 graph row mapping 都必须正确。不同 session 即便 block number 相同也不是同一个物理 cache，禁止按逻辑 block id合并。
- 原顺序若改变，浮点累加可能变化；不能承诺 bit-exact。先尝试保持每行原 reduction order，或按本项目 real2/real3 评估数值变化。

### 3.2 数学和现实收益上界

令 M=Σ|S_i|，U=|∪S_i|，逻辑重复读去除比例 R=1−U/M。若4行完全相同R=.75，两行完全相同R=.5，完全不重合R=0。每 token 每层 K/V+scale 1040 B（2KV×256×2×1B+16B scale），4token block约4160 B；4行每512块逻辑读取约8.125MiB/layer（不含 index、其他缓存），完全重合约2.031MiB，最多省6.094MiB/layer；10层约60.94MiB逻辑字节。**这不是实际 DRAM。** L2已有权重/KV cache，重复需求可能已经被吸收；合并后 mask计算、不命中行的空操作、union建表、同步、额外寄存器/SMEM都会抵消。

设 p 为可优化操作在真实模型墙钟的比例，s 为该操作实际加速倍率，g 为 union 构造与新增开销占 wall 比例，净收益 ≤p(1−1/s)−g。历史 [07_tasks](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/docs/07_tasks.md#L2218) 的10.8%/0.9%是 g1u 内部去 QK/PV 指令上界，不是整个 decode，也不是去 DRAM 实验；不能简单乘75%得到 E2E。此前 DOSA/flash-indexer/QSA copy-head 关注选择器或额外 recall，本次不改 selected set，是读路径优化；需避开重复探索。先 trace、后 microbench、再 integrated。

### 3.3 实验顺序

[事实] [第三批 CPU 回放](CPU_Third.md)首轮已覆盖同一 6,144 token 样本的两层。相邻 2/4 行的完整块去重上限约 43.4%/67.7%，8 行约 81.5%。没有实际分槽、部分块、缓存层次和计时，不能作为 200K 或投机有效带宽结果。

[待验证] 下一步先按[当前小行验证路径](README.md#r11)核实 `sparse8_b` 的命中和 L2/DRAM 流量。对同槽 2/4 行有序列表归并与 [HKV 位图加局部查表](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#path)分别计建表、临时区及消费开销，建表量按历史块数和引用数两种分母记录。预填与验证分表。按行保留原生顺序和尾部，既不把并集暴露给所有行，也不使用上一行结果替代当前选择。

预先采集公开/合成或已授权的非敏感 kept-id trace，仅记录逻辑块、slot identity、shape、计数和时间，不保留原 prompt 或 private logs。从同一个 slot 相邻 query 中统计 S overlap：width2/4/8（8仅分组2×4）、8K/32K/128K/200K、cold prefill 与 verify 分开，按真实轮次分布及 context weighting。检查 L2 actual miss/DRAM 与相同读取请求的差异；NCU权限不可用时，用 CUDA event、固定工作量 microbench、缓存冷热对照和可用 CUPTI，不改驱动配置。

CPU oracle 先消融：S_i随机完全 disjoint/partial/full overlap；相同 block id不同 slot；重复/非法 id；因果尾1/2/3/4；排序 tie；FP8 scale、NaN/Inf 按现有行为；每行输出与独立 sparse attention reference 比较。GPU prototype只支持同 session group4，flag默认关闭，fallback为现有内核；单元测试验证 graph row/position metadata stale、reentry/commit；不得让组内一个 row错误污染其他 row。A/B 同选块、相同输入、同精度和原顺序，对比 byte requests、DRAM估计、cache hit、SM occupancy 和 ns/layer。

建议进入 CUDA 原型的前置：真实 verify 中同 slot group4占比及 R 足够，最佳模型推算总体节省≥3%，然后 kernel microbench 验证净收益；低重叠自动 fallback。模型验收 clean ABBA95% CI 与现有任务合同，真实 ms/token或秒/成功应有可复现改善，无 TTFT/P95+3%以上退化。若 L2吸收大部分复用、kernel收益仅数微秒、或要更改 top-k/质量才变快，停止。

## 4. RF05：跨 Session ragged prefill（自然就绪双槽）

Refract [stepPrefillBatch](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/serve/q4_backend.zig#L641-L771) 先兑 exact-hit logits，剩下按短优先、token cap、每槽至少1行记录 row offsets/lengths/last row；[prefillBatchSlots](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/session.zig#L3036-L3095) 验 slot 唯一，按各自 pos 拼 batch；[server worker](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/serve/server.zig#L4474-L4548) prefill 与 decode interleave，非二者同时在 GPU 上重叠。其 [上游测试](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/tests/qwen4_test.zig#L6069-L6092) cosine≥.99/.95，不是 bitwise。M5 UMA “读一次35GiB”是注释，不是 SM89 DRAM实测。

本地 [turns.rs company 及 packing](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/api/src/qwen4engine/turns.rs#L204-L274) 已多 session verify，d.spec&&lead==0的 decode；[prefill.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/prefill.rs#L134-L172) 已支持 chunk yield 和 draft window tail feed，尚无不同 slot prompt tail 合成一次 target forward。正向机会仅是已经自然同时就绪的两段新 tokens，不是忙等收集请求。

~~~text
arrival queue -> exact hit fast path
              -> ready unfinished tails (2 slots max)
              -> cap total rows <= existing tmax
              -> assemble independent segment descriptors
                 [slot,gen,pos,row_begin,row_len,state handles]
              -> shared weight compute, slot-local state updates
              -> distribute last logits per slot; commit per slot
              -> foreground decoder deadline priority
~~~

不移动原有 session停车、VMM ownership、max_tokens 自动截断、Pi压缩 trigger、draft checkpoint。区别于 C3a 多 session decode；近似“总 token统一合批”不是足够实现，因为 GDN/chunk conv/causal attention/position/PLE历史必须 segment隔离。每槽 draft只采自身 commit的 tap，取消/断开后可安全回收其 rows，另一槽保持正确。严格防止相同 prefix缓存 salt 误用和跨槽 row reads。

收益公式 ΔT/T=f_prefill×f_eligible×(1−1/S)，历史 v470 prefill=8–9% GPU 时间；若全部 eligible 且 S=2，节省4–4.5% GPU wall；若 f_eligible=.25，仅1.0–1.125%，还要减 overhead。实际用户任务工具时间约64%，总任务收益可能更低。真实意义是两个子代理同时冷读文件时降低 TTFT与每次完成时间，不是给单 session 加速。

CPU 首测固定时钟独立 root arrivals（旧闭环 worker可能漏 queued/dropped），只计当时真实同时 ready、可在 VMM 预算和 deadline内的两段；记录两端 prompt unpaid tokens、exact hits、queue age、主 ITL预算，按 workload估算。只有重叠比例和上界值得（建议实际 GPU节省>2–3%或子代理尾延迟显著改善）才进原型。GPU限制同形状类、2槽、总行<=原tmax、不扩 C3b、无等待凑批；在主 decode 随时需要 GPU 时优先让步。测试 8K/32K 子代理、160–200K 主会话；两尾相同/不同长度、空尾命中、截断、跨4096/pooled4、断开/rollback、交错恢复、cache复用。P95主 TTFT/ITL≤matched+3%，子代理 P95有显著改善或真实总成功吞吐增加，VRAM no OOM 且不损上下文；否则停止。

## 5. RF06：Codex Responses strict / JSON Schema 可靠性

### 5.1 为什么值得和为什么不能直接复制

本地 [responses.rs L233–244](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/api/src/responses.rs#L233-L244) 尚拒 json_schema/json_object；[strict函数/namespace检查 L338–383](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/api/src/responses.rs#L338-L383) 拒strict:true，避免声称不真实保证。v522已修复 omitted/false/null兼容。不要反向删除正确的拒绝行为。

Refract [json_mask.zig L31–75](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/serve/json_mask.zig#L31-L75) CPU token bytes、first-byte bucket、flags、bitset，编译 schema 为节点图与 DFA-like parser state；free_text/in_think 不施加 mask，仅工具参数/结构化输出阶段约束；但 [compileValue L740–779](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/serve/json_mask.zig#L740-L779) 超深度/节点数回退 ANY，[applyMask L2920–2943](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/serve/json_mask.zig#L2920-L2943) 合法 token 集为空或截断候选无命中时可能不施加 mask。对严格 schema 这不能接受。参考其算法结构，独立设计 fail-closed，先 CPU 不动 sampler。

### 5.2 最小 API/语义设计（提案，非已实现）

- 新 capability 明确受限 JSON Schema subset：object/property/required/additionalProperties=false、array/items、string/boolean/null/number/integer、enum/const、合理大小/深度，支持项目已有 plain function 与 namespace 确定 tool name。其他复杂 keyword（如 unsupported union/ref/pattern/格式约束）在生成前带字段位置返回400，不默默忽略。具体 whitelist由 CPU oracle 冻结；数字边界/Unicode长度等语义没有做到便拒绝相应 keyword。已有 strict:false/null/omitted 仍走原路径。
- 请求编译：schema normalization及 hash，tokenizer vocab identity，有限 parser state/stack、cache quota、防止超复杂请求耗尽资源；cache key不以裸 schema 名区分。声明 tool名、参数类型/required等不是工具执行授权，仍交由客户端独立处理。
- 状态：session/slot/generation/request phase 独立，绑定 tokenizer 原始 token bytes，正确处理 token跨 UTF8 codepoint、分隔符、转义、JSON number/strings；拒绝不合法控制字节、重复 key 或约定未支持的歧义，最终由独立 schema validator 验实际完整 JSON。生成文本与 think 阶段不改变。
- sampling 之前 mask logits，不能先 top-k 再删不合格候选（可能全空但全词表仍有合法 token）。候选空：全词表重新枚举合法集，仍空则明确终止/错误，不放行。不能在 streaming 中把未验收的完整 tool argument当成功交付；只发布已 commit 且保证 prefix可完成的字节，结束必须 validator pass，失败返回适当状态，不冒充完整工具调用。
- 首版 constrained region 禁投机或使用普通 target token；验证稳定后才将 DFA state纳入 verify per-row snapshot和commit/rollback；拒绝跨阶段（think结束/tool begin/end）、cancel、reentry、slot混杂。same target masked greedy与本身 reference 一致，而非和 unmasked模型一致。
- metrics 记录严格请求量、400、schema不支持、format retry、valid final、取消、无候选、mask compute时间、GPU copy bytes以及 cache hit；不记录原敏感参数、token全文、密钥。只有调用方确实需要 strict 或工具参数失败带来显著重试，才投入 GPU 集成。

### 5.3 测试矩阵与验收

CPU 白名单 parser differential：合法/非法 schema、递归/ref/深度超限、required漏项、additional field、数组边界、空集合/enum、多token数字、Unicode/emoji与中文跨字节、转义双引号、工具名相似、额外闭合、思考中出现普通 JSON、tool namespace、多个工具同名、重复 key、stream/nonstream一致、stop/EOS/cap中途截断、编译缓存碰撞/资源上限。独立 JSON validator 比较最终语义，至少1000 seeded 合成样本和 fuzz 的合法/非法 token prefix，严格请求未支持输入100%拒绝、成功结果100%符合当前支持 schema、负控制必失败。不能用 regex假装对所有JSON有效。

GPU 集成独立 flag/default off，CPU oracle对拍全部允许集合，按请求相同 seed 与 reference；mask 前全词表校验，状态仅按提交token推进；非 strict 路径既有输出/延迟不变。API compatibility regression 复用 v522 正确400，若支持范围扩张，先更新文档与负例。真实 Pi/Codex xhigh工具任务比较成功率/重试/秒每成功；若只是能力拓展而速度无改善，按功能价值独立决策，不宣称 decode加速。

## 6. RF07：Inkling 已有 H128 + 首遍保护的融合优化

本地 [LoopQuant 原报告](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md)：A100 W16A8模拟（BF16权重、fake INT8 activation），calib24/eval40，序列≤128；量化误差主要来自 Pass1而非末遍，o_proj站点占总KL约93–107%（非可加比例）。后遍异常通道方向变化而标量幅值平均只1.044–1.05×；per-pass静态scale、STE clipping已否决。

| 模型 | dyn INT8 KLmean | H128+protect p1 | 降低 |
|---|---:|---:|---:|
| Mini R3 |.03749|.00981|73.8%|
| Base R3 |.03289|.00808|75.4%|
| C32 Mini R2 |.06085|.00575|90.6%|

是模拟激活结果，并非 SM89 W4A8 真速度/质量；还未测32–200K。不再开通用 H256 试验路线。HINT8 [quant.zig](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/core/quant.zig) R=(H256/16)D(seed)，per-channel scale，R对 x 和 W 必须一致；不同种子/顺序/归一化改变运算，不能随便只旋转 activation。

真正借鉴：Metal [split-K attention merge + gate + FWHT](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/kernels/qwen4_moe.metal#L19176-L19244)、[INT8变体](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/kernels/qwen4_moe.metal#L19247-L19347)、[实际dispatch](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/qwen4/session.zig#L11102-L11106) 将旋转/动态scale置于生产者末端，减少单独 launch 和 activation往返。Inkling自己的 o_proj输入 producer 需要确认，无 Qwen4 gate 的地方不能借 gate。保持第一遍 BF16/FP16，高精和后遍共享权重语义不变，禁止未经容量分析存两套全量旋转权重；若权重旋转换格式改变误差，独立 W4A8 reference验证。数学 R正交保 dot、量化后不保；CPU fixture test inverse/actual rotation bytes，受控±方向/seed/NaN sentinel。先按既有优先顺序 protect_p1 dispatch，再 unfused H128，再 fused同数值，三臂互相隔离。SM89测 8/32/128/200K prefill与实际 C32 R2/nativeR3，scale、accum误差，真实通量和最大KL、KL ratio、首遍不可改变，遵循原 num-3 quality gate；若没有通过原路径 gate，不引入新 kernel。rf07 与 C32核心训练实验分离，不把模拟 KL改善写成论文性能结论。

## 7. RF08：PHOTON 是未来架构，不是现有模型 KV 小改造

原论文 [ACL 2026](https://aclanthology.org/2026.acl-long.1778/) / [arXiv v2](https://arxiv.org/html/2512.20687v2) 由 Fujitsu 等提出 multi-resolution hierarchy。PHOTON把 token stream 的底层编码逐级压缩（C1=C2=4，共16倍时间尺度），高层 latent只在 meta-context 边界更新；局部 decoder 每 token生成、中层每4 tokens、最粗层每16 tokens。训练中 next-token loss 加 recursive reconstruction consistency（例如 cosine distance）；只有 decoder瓶颈重建匹配 encoder瓶颈且满足论文假设时，RecGen 等价 HierGen。生成可以释放低层encoder weights/KV，只保留最高层增长的 global KV及局部窗。600M H200论文 PF 2048/128吞吐39.14→87.67K tok/s，DE 128/2048 70.43→163.71K、memory/sample .023→.012GiB；高达10^3是 throughput per memory 相对指标，非单模型单卡速度。模型大范围训练，本项目不是等价。

Refract [ingestTokenRecGen/appendTokensRecGen](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/src/generation/recgen.zig) 明确 lower encoders不再执行，若释放后追加新外部 prompt会报 LowerEncodersReleased；保留时追加可能做 counted full reencode，恰好是 Pi/Codex多轮劣势。其 [ADR0004 top-loop共享KV](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/docs/adr/ADR-0004-looped-coarse-encoder-lpt.md) 已 prune；[ADR0008 coarse MoE](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/docs/adr/ADR-0008-asymmetric-coarse-moe.md) 5-token cold start strict RecGen gate失败而 prune。不能作为“共享KV、多循环MoE有效”证据。 [ADR0007 lightning index](https://github.com/CerebralCoding/refract/blob/710fa4f3c3a4fdde93343bff5f2e3c8032e62bc8/docs/adr/ADR-0007-lightning-indexer.md) trainable coarse index routing解决之前 unguided hit仅2/64的 recall风险；参数147460仅小模型，不代表 Qwen4 learned indexer应替换。

Inkling C32原生 R3→R2 controller delta冻结主干28.42M参数，48→36 visits，Base NLL gap关闭95.4%但 paired world 4/32→9/32 vs R3 11/32、p=.0625，不是95%推理能力。PHOTON从训练就区分每层更新时钟，与原生固定 R3的 per-token/pass depth不同。从头做小型 native 多速率模型才有可行性，冻结 Inkling直接每16 token跳过循环会改变模型语义，禁止作为无训练加速。

独立研究设计：小模型，matched params/FLOPs 的 flat transformer、fixed loop transformer、hierarchical multi-rate、hierarchical+trained reconstruction 四臂；相同训练数据、tokenizer、优化步、eval，分别报告实际训练/推理 wall。固定文本生成、随机图2/4/6等跳、跨meta-context exact copy及工具语法；单token/多token/free-run、B=4/16边界、冷启动1/5token、prompt append多轮、context增长。测 teacher-forced vs on-policy reconstructed state drift，causal intervention改变 coarse latent中间节点是否按后续路径改答案；对照随机同范数 intervention。仅在训练后 recursive consistency、quality/秒成功、append不会大规模重算均有证据才考虑更大模型；不启动现有 Colab GPU，资源另行批准。与 C32独立论文方向可共享诊断，不替换其预注册主实验。

## 8. 已有技术的交叉检查（防重复）

| Refract特性 | 本地历史或现状 | 处理 |
|---|---|---|
| HINT8-PC W8A8 | IQ_DQ/DP4A/INT8 MMA已具备；8bit整权重>24GB | 只借条件统计、producer融合 |
| DFlash自适应宽度 | KV3成本/回归截断额外≤0.4%，0.35 floor最优；9–16宽 .753<.765 tok/ms | 不重启；上游 M5 cost curve非SM89 |
| suffix SAM/PLD | [LP-5 v440/v452/v453](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_pa_20261216/memo_review.md) oracle文档有收益但可实现门控±6%，真实替换更慢；cap7复评维持 deferred | 不建立新全局 SAM；只有未来独立 workload证明重复分布变化才复评 |
| Metal多queue | C3a已有 true verify合批；CUDA graph，persistent L3 NO_GO | 仅自然就绪 ragged prefill，QSA读并集；不照搬队列 |
| zero-copy mmap | CPU PLE mmap/row-map已有，PCIe非UMA | 不用 Apple 权重加载时间做SM89目标 |
| KV int8、PHOTON recall | FP8 QSA、pool index、旧 Inkling A1 cache clone失败 | 不改现有精度/选择语义 |
| prefix cache | 已实现 parking、v522短分支准入和 restore修复 | 扩 aggregate prefill不破坏状态ownership |
| JSON约束 | v522故意正确拒 strict:true | 独立白名单和 fail-closed 契约 |

## 9. 任务实施卡（独立开关、TDD、先CPU后GPU）

RF00 — 证据/工作环境（所有卡前置）
- [ ] 锁 engine/ledger/Refract revisions 和完整源码 link，核实 AGENTS.md、历史 tasks、真实部署 fingerprint及原始回执。
- [ ] 建立独立 worktree/结果目录，生产路径只读；使用现有公开/合成/授权脱敏数据，不读取不必要 private logs。
- [ ] 定义 immutable workload manifest（prompt/token hash、seed、sample/effort、task/grade、context、draft、quant、backend、版本）。
- [ ] 运行案头复核可移植性：SM89/W8A8/UMA/NAX区分；许可证与 source asset hash；任何未确认项标 UNKNOWN。
- [ ] 先复核原有 tests、self ABBA，是否最新回放基础已符合 repo合同。GPU窗口另行批准，不消耗现有训练/生产计划。
- [ ] 输出 evidence.md、ledger-crosswalk.md、manifest.json 和 scope checklist。

RF01 — P0 质量因果与固定码 scale-only CPU oracle
- [ ] 校验实际 L0/L1/L2/L39 tensor headers与高精源 shard hash；历史存在不等于当前还在。无源仅做 fixture，不从 IQ3假重构 BF16。
- [ ] 布置原 block decoder reference；L39 IQ3_S fixture d 修改 roundtrip，冻结其他108B（具体 d offset 以 codec核实）。tiny FP16 exhaustive vs analytic bracket、原值/tie/zero/denom/nonfinite controls。
- [ ] 选严格独立 F2 dev/confirm；固定 prompt/token stream；按 L0/1/2/39 做 reference substitution/局部误差因果排名；random同频 expert 对照。
- [ ] 分配每层/每expert support，计算 global/route-conditioned normalized moments，第一轮只 diagonal，阈值64和.75/.25视作候选，预注册有限 shrinkage消融；低支持按已定 fallback。
- [ ] A原d/B global/C route/D random matched，同 bytes，down按 quant gate/up实际输入；输出 d patch map、原新hash、held-out output error、正确 vs nearest wrong margin。
- [ ] Gate：CPU oracle全过且C胜B的 held-out指标才扩；若因果层不在候选且暂无更多 donor，NO_SIGNAL 或扩大只读归因需明确证据。

RF02 — P0 同布局量化候选（条件）
- [ ] 克隆指定层的合法 weight artifact，生成 same-size derived asset，byte diff 只允许预定 scale字段；绝不覆盖旧文件。
- [ ] 独立加载 hash/cache namespace，原模型配置与其余 tensor完整一致；用 CPU oracle/实机单层 reference验证实际 decoder rounding，检查自然路由和后续状态差。
- [ ] F2独立 matched blind eval，经过 RF01 的优选层仅依赖 dev；原192历史结果单列，depth决策冻结。
- [ ] 若 scale-only失败但层归因强，再单独做同bits codebook重拟合，层内 gate/up同格式保留，down可另；避免直接逐 expert混dtype。每个更广改动另立 arm，与scale-only compare。
- [ ] Gate：质量 improvement 和所有业务守门按照2.4；不以PPL/MSE代替工具任务，不省略 thinking-on/xhigh。必要时扩大盲测样本而不是更改门槛。

RF03 — P0 生产形态业务确认（条件）
- [ ] 原模型与候选固定 mixed recipe、Swift overlay、Q6 draft；8/32/128/200K matched ABBA，fresh model identity，逐项显存。
- [ ] F2新增 paired case、E1/NLL tail、Java/中文、真实 Pi/Codex xhigh taskbench；分别无思考/有思考。原 high基准仅作历史复核。
- [ ] DFlash2 proposal/verify/commit acceptance、cache restore/rejection、spec与同target plain greedy一致；候选模型改变输出是允许的，但投机不能改变自身目标条件分布。
- [ ] Gate：目标F2净提升≥4pp且CI下界>0（不足则INCONCLUSIVE）；业务非劣，资源无新增，真实端到端无劣化；独立保存 candidate，不批准自动部署。

RF04 — QSA block union（CPU trace→SM89）
- [ ] 实现只读 trace统计 M/U/R，same-slot分组，width2/4、context/phase分层；附原 selected list hash，不改变 indexer。
- [ ] synthetic oracle partition：disjoint/intersection/zero、partial tail、FP8 scale、position、row reorder、同slot和异槽 logical id；禁混session。
- [ ] 使用现有 profiler/测量工具 ABBA测同 row group实际 DRAM/L2可能的复用空间。必须说明 logical/unique/cache/DRAM口径。
- [ ] 估算 p,s,g并先过≥3%模型时间可行性；否则 STOP_TRACE。过门才新增小型 CUDA kernel和实验flag RF_QSA_UNION（建议名，默认0）。
- [ ] 严格 row/kept掩码、原数值顺序，fallback；microbench graph binding、long prefix、accept/reject跨尾和 warm/cold；same target对拍。
- [ ] 完整模型 e2e ABBA及任务合同；如果收益小于建表成本或质量退化，去掉flag并保留回执。

RF05 — 独立 ragged prefill（CPU trace→双槽）
- [ ] 固定时钟自然 arrivals，统计 eligibility、冷尾长度、前台deadline及 VMM 峰值，给出收益上界和 queued/dropped。
- [ ] CPU per-slot descriptor/oracle：mixed length/pos/state/cache salt，exact-hit/empty、cancel/draft tail、session generations。
- [ ] 只对已就绪2槽、总rows<=existing tmax；独立 experiment flag RF_PREFILL_BATCH2；不改变默认 scheduler、parking。
- [ ] 结合现有 per-row state table、segment-aware target实现；对 GDN state/copy/stale index、conv、PLE、last logits逐槽校验；测试合成负例。
- [ ] 真实主+2短 agents，冷热、工具交错、断线、恢复，单独/合批同输入；每轮资源profile；P95、queue、aggregate success计入失败。
- [ ] Gate：前台P95 TTFT/ITL≤1.03且业务吞吐/后端尾延迟改善，显存 no OOM；没有收益即撤回。

RF06 — strict JSON（CPU能力建设）
- [ ] 量当前 strict400/invalid tool args重试比例；数据仅计数、脱敏。
- [ ] 预注册JSON Schema白名单、限制、unsupported响应路径；构造 tokenizer byte table/first-byte buckets/allowed bitset，CPU parser独立 validator。
- [ ] 1000+ seeded tests及负对照，合法性全过、unsupported fail closed，中文/BPE跨字节、empty allowed、stop/cap、并发/cancel。
- [ ] CPU通过后新增独立 feature flag RF_JSON_SCHEMA，非strict不变；mask before truncation，空候选重新全词表或错误；不 silently ANY。
- [ ] 先仅非投机 constrained，后验证 slot/session checkpoint—commit/rollback模型；stream/nonstream工具结果一致且最终 validator通过。
- [ ] 真实 Codex/Pi 客户端兼容、xhigh tool成功率和重试/seconds per success；即使功能值得也不能宣称吞吐收益，无实测则 technical reserve。

RF07 — Inkling H128融合（已有路线的条件性增量）
- [ ] 核对 LoopQuant 最新执行进度和真实 W4A8 gate；如果已经完成，直接复用，不重跑历史模拟。
- [ ] 保护 Pass1的 naive INT8 与 unfused H128 先过 4090质量/速度；CPU normalized旋转x/W同变换，实际 decoder/权重布局fixture，统计旋转权重额外 bytes。
- [ ] 分析自身 o_proj producer尾部插入FWHT+动态scale，融合与unfused数学一致，flag默认0，不改变第一遍与原权重。
- [ ] 8/32/128/200K、Mini/Base/C32 R2，逐站点KL/max、time、真实任务，而非把 A100 模拟当实测。
- [ ] Gate：旧 num-3质量合同、成功率、prefill新墙钟过门；若融合不值得则保留成熟 unfused 或原细粒度保护。

RF08 — PHOTON技术储备（不阻塞现有计划）
- [ ] 复核论文精确定理、ADR prune和可重现小模型资产；独立研究 spec，与 C32论文主线分开。
- [ ] 固定 flat/fixed-loop/hierarchical/RecGen 四臂、同数据/参数/训练预算；先 tiny CPU causal oracle，验证边界/append规则。
- [ ] 将 latent source/reader/bottleneck writer 分开，训练使重建一致，teacher forced与free-run drift、因果 intervention与random controls。
- [ ] 预算/训练需要用户独立批准，不开启已停止 Colab自动任务。
- [ ] Gate：多率结构真实 quality/latency/append成本均有优势才扩规模；无证据保留小模型研究，不改当前 Inkling/Qwen4执行拓扑。

## 10. 通用验收、记录、调度与回滚

每张卡用独立 baseline、candidate、negative、必要 oracle；所有性能 A/B 同构建条件、driver/clock/温度、同模型/量化/输入长度、输出真实返回 token（不计末轮丢弃），same effort和seed，记录 GPU时间和 wall、工具/queue、失败/timeout。当前 AGENTS.md 要求 bitwise replay ABBA、小数值变化 real2、行为变化 real3、自比0.99–1.01；遵循最新实际合同。权重变更不可和旧模型bitwise compare；而同权重计算无改变时须逐位相同或诚实进入数值变更门。不要为了追逐目标减少 context、草稿、会话数量或隐藏失败。

指标建议：性能卡目标模型time至少~3%净改善（置信区间支持），或真实任务秒/成功显著降低、P95≤1.03；能力卡业务成功率 paired CI下限≥−3pp，seconds/success无显著变坏且有清晰新能力价值。质量改善优先于不重要的微小速度；权重候选F2严格按2.4。样本量基于独立 task/world discordance及盲测功效决定，重复 seed不能当独立题。强非劣/优效界不足则INCONCLUSIVE。置信区间以 task cluster bootstrap和paired McNemar等计算，报告每任务失败/timeout，不丢弃长尾；仅在研究阶段允许 exploratory estimates明确不作为生产证据。

Suggested artifacts（准备实现时独立目录）：
~~~text
research/refract-sm89/<run-id>/
  evidence.md  ledger-crosswalk.md  manifest.json
  RF01/fixture-receipt.json  layer-causality.jsonl  scale_patch_hashes.json
  RF02/matched-assets.json   f2-confirm.jsonl   stats.md
  RF04/kept-overlap.jsonl  bandwidth-receipt.json  oracle.json
  RF05/arrival-trace.jsonl  eligibility.json  scheduler-checks.json
  RF06/schema-support.json  differential.json  strict-receipt.json
  RF07/rotation-oracle.json  per-pass-profile.json
  RF08/study-contract.md  tiny-oracle.json
  bench/abba.jsonl  quality/per-task.jsonl  memory/peak.jsonl
  repro.md  verdict.md  SHA256SUMS
~~~

数据内容需最小化，source hash、版本、真实命令、exit code、精度、GPU fingerprint、环境变量、测试总数与失败数，报告 CPU/GPU actual/not-run。禁止保存用户私密prompt、API key或未经授权访问历史日志。独立 feature flags如 RF_QSA_UNION、RF_PREFILL_BATCH2、RF_JSON_SCHEMA仅建议命名，不暗示已实现。所有开关默认off，先写 failing fixture，再最小实现，运行测试+独立 review。每个卡短实验并行CPU、串行GPU，branch和结果目录隔离；不动生产配置，不使实验阻塞已有计划。

| 失败 | 回滚/停止 |
|---|---|
| 高精 donor不在、hash/ABI错 | STOP_ASSET，保留fixture，绝不假造BF16 |
| scale-only无提升 | 记录真正失败，若层因果强才允许更高自由度同bits方案 |
| QSA重叠低/L2已复用，或mask数值错 | STOP_TRACE/STOP_KERNEL，恢复原按行路径 |
| ragged合批拖慢主session、state串扰、OOM | 关闭RF_PREFILL_BATCH2，维持现有C3a及parking |
| strict parser放宽或终态不合法 | 默认拒绝原请求，不能假装支持strict；不执行工具 |
| H128真实精度不合格或额外整权重不适配 | 保留原Inkling首遍保护/原高精路径 |
| PHOTON需外部大训练或多轮append退化 | RESEARCH_ONLY，不集成生产 |
| 任何服务fingerprint不符 | 停止窗口，按已批准方式恢复，保存原因 |

## 11. 交付决策清单

- [ ] RF01/02 是否在相同 bytes、相同现有 codec下恢复真实 F2，而非只降低局部MSE？
- [ ] RF04 的实际 DRAM/核函数/全模型节省分别是多少？质量是否保留？
- [ ] RF05 是否有真实同时未命中 tail，并提升主+子代理成功效率？
- [ ] RF06 是否真做到受限 strict，支持范围、性能、失败语义清楚？
- [ ] RF07 是否完成真实 SM89 W4A8验收，producer融合是否有净收益？
- [ ] RF08 是否获得足够支持多率循环的独立因果证据，并保留多轮追加能力？
- [ ] 每张卡给 READY / INCONCLUSIVE / NO_GO / RESEARCH_ONLY / DEPLOY_CANDIDATE；候选上线另行授权。

**总建议：** 先用 RF01 固定码 + scale-only 校准和 RF04 QSA重叠率计量，把质量与带宽收益两个最真实的问题做清楚。前者不需要新增 CUDA kernel 或显存，后者不需要改变 QSA选择和模型概率分布；两者都能在 CPU 先获得便宜的证据。JSON约束是服务能力补全，ragged prefill是多agent尾延时专项，Hadamard融合是既有 Inkling 计划增量，PHOTON是原生模型研究储备。真正的结果以业务数据为准，而不是 Refract 的 M5跑分。
