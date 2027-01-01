# FlashInfer × Astral：RTX 4090 SM89 稀疏注意力与多会话优化探索方案

**日期：2027-01-01｜状态：研究方案，尚未实施｜目标模型：Qwen4-35B-A3B / Inkling-2-Mini**

> 面向后续执行 Agent 的独立研究合同。所有工作包均可停止，不要求全部实现。优先级依次为真实质量、整任务耗时、多会话容量与延迟、单算子吞吐。默认不修改生产服务、权重、驱动和已有实验台账；不启动 GPU 或恢复停机中的服务。未来获得独立实验窗口后，才按本方案推进。
>
> 本报告整合两名 Astra 6.2 Max 对 FlashInfer 最新源码、引擎与实验台账的独立审计。未进行新的 CUDA 实测；所有收益预测与验收门槛均显式标注为估算或提案。

## 1. 决策摘要

**推荐：以 FlashInfer 作为独立算子参照和可迁移技术来源，保持 Astral 原生 Rust/CUDA 运行时。** 真正值得投入的是当前 Qwen4 的宽度 1–8 的稀疏 QSA 路径、跨会话实际共同访问的 GPU KV 页、数值与事务正确性。不是从零重新做 FlashAttention、paged KV 或连续合批，也不是因为最新版本支持 FP4 就重新量化模型。

| 编号 | 可执行的方向 | 优先级 | 第一项产出 | 进入下一阶段的条件 |
|---|---|---|---|---|
| FI-00 | 冻结身份、调用形状、实际 GPU 瓶颈 | P0 | 基线身份及重放清单 | 确证新旧功能、形状和数据 |
| FI-01 | QSA 三参照：FP64、原生 CUDA、FlashInfer | P0 | 独立数值 oracle，边界测试 | 保持可见集、验收误差及事务 |
| FI-02 | SM89 窄批 QSA 读取和 MMA | P0 | 同输入宽度 1/4/8 对照 | 完整 decode/verify 时间下降 ≥3% |
| FI-03 | Cascade 思想：跨会话相同物理 KV 的读复用 | P0 | 实际批次、共页/共同 kept IDs统计 | 保守整轮收益上界 ≥3% |
| FI-04 | 归约稳定、CUDA Graph 与采样合同 | P1 | 负控和批次隔离测试 | 无新增错误、无重复提交 |
| FI-05 | 新量化 MoE 算子与调度方法技术储备 | P2 | 真实格式、shape 与 roofline 对照 | 现有格式同精度、整轮 ≥3% 潜力 |
| FI-06 | 隔离集成、真实 Agent 回归、回滚 | P0（上线前） | 双会话、三会话完整验收 | 当前质量门、显存和尾延迟均通过 |

优先做 FI-00/01/03 的 CPU 工作，GPU 实验 FI-02 与 FI-03 后半段互相独立。FI-04 可直接补测试，不应被性能分支阻塞。FI-05 仅做可复用的代码设计储备，不作为当前 Z10 项目的前置任务。所有编号为新提案，不代表台账 PASS。

## 2. 证据基线与版本冻结

### 2.1 源码身份

| 对象 | 固定身份 | 用途 |
|---|---|---|
| FlashInfer main | [81e98f988c00c5205112b04392e268e5fdd6cae6](https://github.com/flashinfer-ai/flashinfer/tree/81e98f988c00c5205112b04392e268e5fdd6cae6) | 当前源码审计，包含 SM8x row-scaled QSA |
| 最新正式版 | [v0.7.8.post1 / 2f04430e4ae313d62ce60d6853f505cb353ad049](https://github.com/flashinfer-ai/flashinfer/releases/tag/v0.7.8.post1) | 2026-12-29 发布；FA2 双尺度但尚未包含 QSA row-scale 新接口 |
| Astral fork main | [0e0f3e7041368a412c7a1033a574ce223da0e9dd](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd) | 本机引擎源码 |
| CodexGame 4090-report | [1bcd260a01937dd25571ca9ff06ea0f4a9953320](https://github.com/lkyprogramer/CodexGame/tree/1bcd260a01937dd25571ca9ff06ea0f4a9953320) | 归档新增四份探索文；实验实质仍 v3.0.561 |
| 当前关键任务 | [07_tasks.md](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/docs/07_tasks.md#L3598-L3602) | Z10、近似名、KV-V 关闭、QXP、真实任务待验 |

FlashInfer 最新 release 的 post1 只回移 FP8 TP 的 cuBLASLt autotune 配置身份修复，不是 RTX 4090 新的性能捷径。官方文档会随版本变化，实际实验要求 pin commit、toolkit、依赖版本、编译 arch 与 resolved backend。源码和正式 release 的能力不得混用。

### 2.2 4090 约束及现有成果

- RTX 4090 / Ada SM89 / 24 GiB 显存，主机 Xeon Silver 4216、64 GB RAM（约 62.5 GiB 可用），PCIe Gen3 x16 实测 pinned H2D 约 8.1 GB/s。旧实测显存带宽约 946 GB/s，非持续保证。
- Qwen4 当前主线为 GSQ-RCO 混合量化、FP8 QSA KV、CPU PLE、常驻 GPU 专家、DFlash2/DSpark 相关草稿机制；Z10 向更高专家精度探索（相对既有专家多约 1.99 GiB），不是已部署生产结论。
- 12 月 22 日 C0 跨会话合批：4 会话各 2 行为 8.52 ms，单会话 8 行 8.10 ms；9 行起约 23 ms。12 月 23 日已做统一 KV 池与合批，真实会话每 token −17.7%，另一个 Pi replay −3.6% 区间跨 0。**禁止将引擎描述成仍完全串行、从未合批。**
- Q4-23 会话停放、Q4-24 主机层、Q4-25 分档/让出、Q4-26 前缀复用已完成；Q4-26 的 139K 工具前缀 TTFT 历史实测 11.25→0.49 秒不是本次预测。v547 同一会话 12 轮的 11 次后续请求 TTFT 9.72→0.97 秒、91.84% 复用，但四个 checkpoint 不是四个独立会话。
- QXP：v560/561 两路合计 342,064 token 显存驻留 PASS，池 4,310 MiB，P90 首字约 414 ms，最低空闲约 531 MiB，相对该实验 448 MiB 地板仅余约 83 MiB。**容量 PASS 不等于真实任务质量 PASS**，两小时压力与 MQ 真任务结果仍待验；运行服务当时停机，不能把已安装二进制叫作重新上线。
- v561 对 3 位、4 位及带变换的 3 位 V 缓存 KL 模拟均不过，已关闭。此文不重开低位 V、不改变专家量化、不改变当前 4,310 MiB 池。
- M4c 真实 Codex 并发 12/12、371/371 请求成功、478 次工具调用，但完整任务 8/12（目标 10/12）。M4x、Thinkingless、Z10/MQ 需按各自合同评价。不能只看 token/s 或 HTTP 200。
- 旧阶段 L3 persistent megakernel NO_GO；graph 换 kernel 和 grid barrier 的差额不支持大幅提升。QSA top-k 已有 TOPK_SEG/TOPK5，IQ_MRX/IQ_DQ3、Q6 MMA、HC 宽投影均有既有实测。Inkling IR0/IR1 的专家布局回放没有足够收益。

源： [Q4-C0](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/tools/q4/results/q4_c0_20261222/README.md)、[KV3 合批](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/tools/q4/results/q4_kv3_20261222/README.md)、[M4c](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/tools/q4/results/q4_codex_client3_20261230/README.md)、[Z10 近似名](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/tools/q4/results/q4_mx_near_20261231/README.md)、[KV V模拟](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/tools/q4/results/q4_kv_vsim_20261231/README.md)。

## 3. FlashInfer 源码与适配性

FlashInfer 是 inference kernel library + JIT/dispatch 层，而非模型架构、服务调度、GGUF loader 或工具调用框架。对于自研引擎，更适合把它当作独立的 operator oracle、异实现的性能标尺和 CUDA 实现参考。

| 技术 | 实际证据与限制 | 与本机的关系 |
|---|---|---|
| SM89 row-scaled FP8 QSA | [sparse.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/sparse.py#L2373-L2470)；main 新路径。D256、BF16 Q、FP32 per-128 scales | 本机 FP32 Q、任意 amax/448 scale、block kept；独立对照可行 |
| QSA sparse indexer | [qsa.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/qsa.py#L422-L452)；精确块选择但专用 SM107；[prefill_indexer.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/attn_scores/prefill_indexer.py#L311-L312) 为 SM103 路径 | 借选择语义与错误测试，保留本机 indexer |
| FA2 token-head FP8 | [稳定 release decode.py](https://github.com/flashinfer-ai/flashinfer/blob/2f04430e4ae313d62ce60d6853f505cb353ad049/flashinfer/decode.py#L2311-L2349) 逐 token/KV head 双 FP32 scale、Q 为 FP16/BF16 | 更接近本机存储；稀疏行须显式构造页表，不直接等价 |
| Cascade | [cascade.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/cascade.py#L226-L234)、[merge](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/cascade.py#L562-L569) | 本机已有 split/merge；新点是真实跨 request 物理页读复用 |
| 严格 batch invariant | [wrapper](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/attention/batch_invariant/wrappers.py#L245-L246) 只 SM100/103/107；FA2 fixed split 是较窄的归约控制 | 学测试思想；不移植 Blackwell-only wrapper |
| W4A16 MoE | [SM80 kernel](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/fused_moe/w4a16_moe_sm80.py#L164-L194) 面向 NVFP4/MXFP4 | 无法直接消费 IQ3_S/IQ4_XS/Q4_K，不能为了接入而改权重 |
| GDN MTP | [gdn_decode.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/gdn_decode.py#L1909-L1921) 明示 SM90+，ReplaySSM SM100/103 | 仅作为跨架构参考，不在 4090 现有路径上立项 |
| 精确 top-k | [topk.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/topk.py#L714-L791) SM8.9 CUB 不支持显式同分 tie-break；FilteredTopK 128 KiB/CTA超出 SM89 单 CTA 资源 | 保留已验证的低块序优先、升序及 causal tail；不更换选择器 |
| 投机采样 | [sampling.py](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/sampling.py#L3064-L3104) 区分 accepted 和实际输出，Philox 使用 batch slot | 复用计数测试，不改变本机每请求 seed/position RNG |

FlashInfer [许可证](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/LICENSE) 为 Apache 2.0；主仓另有 NOTICE 及第三方 license。直接复用具体代码前要检查文件级版权、依赖、第三方子模块以及特定 kernel 声明，保留适用 LICENSE/NOTICE 和修改说明。算法独立实现也须标注来源。不要因仓库总许可证而认定全部第三方构建产物可无条件再分发。

### 3.1 QSA 真正的差异：不是简单地调用新 API

本机 [attn.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/attn.cuh#L82-L109) 将 RoPE 后 K、V 存为 E4M3，一位置一 KV head 各一个独立 FP32 scale，s=amax/448；Q 用 FP32。D256、常见 2 KV heads，实际 Q heads 与访问计划须从模型配置/运行回执读，不能把上游测试的 24Q/2KV 假设成本机。512 个被选完整四 token 块，外加当前位置因果允许的 0–3 个尾部 token。局部输出使用 m,l,acc 并合并。

FlashInfer main 的 row-scale 路径：
- 输入 Q BF16，K/V FP8，每 128 维一 scale，即每行 [K0,K1,V0,V1]。
- [文档契约](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/sparse.py#L2910-L2927) 明示 scale 必须 0 或 2^k；任意 scale 经过 BF16 截断。不能仅靠 [ks,ks,vs,vs] 将本机 scale 转成等价操作；不能默默把当前 writer 改为二次幂。
- 返回 BF16 ungated attention；本机 output gate 的精度和作用顺序需自己补齐，不能将 gate 缺省视为等价。
- 格式采用 logical token indices + page mapping + token_to_req；本机 kept 是块索引，要精确展开与验证。
- [PR #11118](https://github.com/flashinfer-ai/flashinfer/pull/11118) 作者 A100 80GB 218/218 测试通过；row-FP8 对不同 gated per-tensor FP8 路径的正反顺序计时比：T1 .948/.941，T64 .990/1.028，T2048、KV16384 1.153/1.198。不是本机或同数值契约端到端提升，不能外推 4090。

当前 [attn_mma.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/attn_mma.cuh#L4-L11) 已有 Q4-21 opt-in、超过 16 行的 FP16 Tensor Core QSA（FP32 累加，Q/P/V 舍入存在差异）。因此新研究目标是 T=1–8，尤其真实跨会话 verify，不要重新发明宽批 MMA。

### 3.2 Cascade 的数学正确性

每个 query q 的选中 KV 集 P(q) 按不相交分区 A、B 拆分，定义 S_A=log Σ exp(q·k_i×scale)，O_A=Σ softmax_A(q·k_i×scale) v_i。合并：

S = logaddexp(S_A,S_B)，O = exp(S_A−S) O_A + exp(S_B−S) O_B。

使用 max shift，或以 m,l,acc 的未归一化形式合并，空分区是恒等元素；浮点加法排序变化不自动逐位一致。分区必须不重复、等于原始可见集，使用同样精度、RoPE 绝对位置、scale、mask 和 gate。在 QSA 中两个 query 即使共享物理 KV 页，也可能选不同 token，不能复用对方的 logits 或注意力输出；可以共享同一 tile 的加载，由各 query 独立算 QK/PV。不得共享 GDN/conv/PLE/循环 visit 的可写状态。

[官方原理](https://docs.flashinfer.ai/tutorials/recursive_attention.html)、[本机 split merge 实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/attn.cuh#L4-L15)。

## 4. FI-00：身份、实际形状与实验合同

**目标：**先查收益是否存在。保留默认生产配置，另起只读检查与未来隔离 worktree。以下路径为建议新增研究文件，不声称已经存在。

建议交付：ledger/tools/q4/results/flashinfer_<date>/README.md、contract.json、identity.json、shapes.json；原始 replay 放实验机本地受限目录，不归档私密 prompt。现有基准工具： [q4_round_coverage.md](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/bench/serving/q4_round_coverage.md)、[q4_kept_replay.md](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/bench/serving/q4_kept_replay.md)。后者仅一个 visit/slot，邻行是模拟，不代表独立会话；前者 merged members 不是独立 launch，缺唯一 batch ID。

- [ ] 固定 engine/ledger/FlashInfer SHA、模型与草稿所有文件 hash、toolkit/driver/SM89 构建 fingerprint，默认运行 flags、GPU 温度/频率/显存、HTTP/profile 身份。
- [ ] 从最新 ledger 的 QX/MQ/QXP 结果确认 baseline A；若 Z10 尚未过质量门，标识旧已验证配置与 Z10 候选，禁止对不同模型精度比较后声称 kernel 提速。
- [ ] 导出实际层型、head 数、head dim、GDN/conv/PLE/HC/QSA 状态、pread/graph 模式、QSA 页粒度、dtype/scale/stride 和 visit ownership；冻结同一数据。
- [ ] 从真实回放统计 QSA 时间分数 f、每次验证实际 row count、上下文/selected-token 数、并发数量、读取字节和计时分布。不能把历史 profiler 空隙当真实 idle。
- [ ] 冻结基线与指标，核对此前 C0、KV3、Q4-26、L3、Q4-21、TOPK SEG/TOPK5、IR0/IR1、QX3 等历史结果；重复的测试只用旧回执作参照，除非能证明新形状、新算法或新数据。
- [ ] 独立审核 contract；先用已知错误的身份、错层、空/重复批次、过期 generation 负控，确保拒收。

**退出条件**：真实 QSA 贡献太小，即便理想去掉整个算子也达不到 ≥3% 整轮收益，则终止性能移植，保留 FI-01 正确性。新承诺不得改变正在进行的 MQ/Z10 台账门。

## 5. FI-01：SM89 QSA 独立三参照

### 5.1 数据契约和三条臂

每个 fixture 保存固定 RoPE 后 Q、K/V 原始 E4M3 bytes、K/V scales、gate、softmax scale、page map、真实 kept blocks、logical positions、tail count、session/visit/generation、dtype/stride，以及 oracle 输出。不要将真实查询文本上传第三方。本地 FP64 逐元素解释同一缓存字节与 scale、按所选位置算 attention，并以原生 gate 契约输出。FP64 oracle 不代表 BF16 模型重新作前向。

| 臂 | 输入 | 目的 |
|---|---|---|
| A native | 原生产 FP32 Q、原 E4M3、原 fp32 amax/448 | 对真实基线保持语义 |
| B independent | 同 A 数据、FP64 math oracle；最后按合同舍入/门控 | 检验 native 数值；不需要 GPU |
| C1 FlashInfer default | 人造合法的 BF16 Q、0 或 2^k 组尺度，用同一精确数学参考 | 验证上游支持域、split 和布局 |
| C2 FlashInfer row-scale | 真实 A 的字节，复制尺度；显式记录 BF16 Q 和 scale 降精度 | 仅量化额外数值漂移，不是等价替换 |
| C3 FA2 双尺度 | 真实原 scale，按逐 query 页表表达选择，FP16/BF16 Q 与显式 gate | 缩小格式差异；计转换成本 |
| D proposed native | 同 A 的完整语义，独立 source 移植/重新实现 | 只有达到质量与性能门才合入 |

C3 先测试原存储是否能零拷贝表示 NHD（页大小 4），每行虚拟 request 拿自己 kept 的逻辑页，tail 长度按真实 1–3 或整页 4；若 stride/VMM 或 backend 不支持，则用 page size=1 的精确 token 列表；仍不支持才 gather 紧凑数据，计完整 HBM 读写和算子 launch。不允许先将所有 200K KV 解压为 BF16 再假装成本为零。所有 index 先按选中 token 展开；尾部不能重复；位置编码在原绝对位置完成，不得二次旋转。

### 5.2 测试矩阵

| 维度 | 组合 |
|---|---|
| context | 2047/2048/2049/2050 附近、8K、32K、128K、204800 |
| rows | 1、2、3、4、7、8、9、16、17；性能主矩阵 1/4/8 |
| split | 1、2、8、32及现有基线值 |
| layout | NHD/HND 对照、真实 stride/VMM、页边界、对齐失败 |
| KV selected | 全空、1、同 score tie、512 块、尾0/1/2/3，最大实际长度 |
| scale | 零、精确 powers of two、正常 amax/448、极小值、非有限/非法负 scale 拒绝 |
| requests | 1、2、3 同长度及不等长度；slot permute；generation reuse |
| verify | full accept、部分 accept、首个 reject、终止裁剪、取消后重试 |

[上游测试](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/tests/attention/test_qsa_sparse_paged_attention.py#L774-L845) 覆盖 SM8x 标记、24Q/2KV、两类参考、NHD/HND 和 split 1/2/8/32；这是测试结构证据，不代表 RTX 4090 已跑过。PR 特别修复旧 -1e20 哨兵使极低有效分数被错误屏蔽的问题，并避免极大近似 logit 下不等 split mass 被消掉。本机已使用 −∞ 和独立 m,l,acc，**不是已发现的本机 bug**，只是加强反例。

- [ ] 实现 CPU 双参照：FP64数学、与候选同舍入的参考。比较 max_abs/RMSE、相对误差（小分母保护）、有限值、后续 logits/KL/top1，不只均值。
- [ ] 建 fixture 验证 selected ID set + 顺序、因果 tail、page generation、position、gate；重复/漏尾/未来 token/错尺度负控必须失败。
- [ ] C1 在固定 main 上验证 device arch/backend 和合法输入；非二次幂仅进入 C2，不能标 PASS 等价。
- [ ] C3 确认 FA2 token-head scale API 与页/stride 形状；必要 fallback 明确记录。
- [ ] 将空选择、logits 全低于旧哨兵、极大近似 logits 不等分区质量、1–8 行不同 query 稀疏集加入回归。
- [ ] 对原生 D 的任何“无损”主张执行本机既有逐 token / logits SHA / state digest 合同；B 类数值变化走原台账质量门，不另设宽松门。

## 6. FI-02：窄批 QSA kernel 性能探索

### 6.1 结构候选

优先读取 [本机 attn.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/attn.cuh)、[attn_mma.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/attn_mma.cuh) 与 FlashInfer sparse default 中按 num_rows、num_kv_heads、tiles、resident CTA 推定 split 个数的 _qsa_num_splits。它的重点不是 launch 越多越好，而是填满一个合适的 resident CTA wave，减少同一 tile 的冗余 partial scratch、合并和尾部空 CTA。

最小候选均在原生 Rust/CUDA dispatcher 下、同一 KV 布局与 writer：

1. **FI-02a shape-aware split**：以 row count、kv head 数、所选 tile 数和 SM 数选固定有限几个 split bucket；保留 m/l/acc 及固定归约顺序。动态计划仅在图外生成，固定图地址与资源，必要时 padding 并用有效 mask。先 CPU 计算可覆盖工作量，微基准确证。
2. **FI-02b 窄批 K/V tile 搬运**：研究 1/4/8 行在同请求邻近位置访问相同 kept block 时的 warp cooperative load、K/V shared staging、layout 对齐，基准包含 gather 和 gate；原始 fp32 scale 不变。优先真实 kept overlap 高的形状。
3. **FI-02c tensor-core 路径**：只在合法数值合同下评估 FP16/BF16 QK/PV；SM89 支持 mma.sync 的路径而非 SM90 WGMMA 或 SM100 tcgen05。当前宽批 Q4-21 已存在；若改 Q/P/V 舍入，则按 B 类处理。量化格式不变。
4. **FI-02d 融合成本**：将 partial 写回/merge 和 gate 读写的减少计入整个 verify；不预设融合一定赢。不要重开 L3 全模型持久 kernel，因为已有明确 NO_GO。

### 6.2 收益上限，不虚构吞吐

若 attention 占整轮比例 f，算子加速率 s，新整轮延迟 T'=T×[(1−f)+f/s]+T_extra。净降幅 = f×(1−1/s)−T_extra/T。以下为纯算术情景，非现机预测。

| attention 占比 f | 算子 1.25× | 算子 1.5× | 算子 2× |
|---|---:|---:|---:|
| 5% | 1.0% | 1.67% | 2.5% |
| 10% | 2.0% | 3.33% | 5.0% |
| 20% | 4.0% | 6.67% | 10.0% |

如果当前实际 f=5%，即使算子翻倍也达不到 3% 门；只留数值 oracle。QSA 长上下文选择宽度饱和后，attention 成本未必随上下文线性增加，不能把 dense 长序列 benchmark 曲线套给本机。

- [ ] 用相同真实 trace、原始量化、Q、gate、选中索引依次对比 A/native、C3/FA2、C1/C2 诊断和单个候选 D；记录有效 SM89 cubin、actual backend，fallback 不混入结果。
- [ ] 上下文 8K/32K/128K/200K × width1/4/8，另加真实 2/3 会话不规则组合。至少 3 个独立重复，每个形状 warmup 后多轮记录 CUDA event 及 graph replay 时间；ABBA/BAAB 顺序，控制 GPU 时钟温度，保留全部失败样本。
- [ ] 报计划/转换、gather 读写、kernel、merge、gate、graph capture/replay、workspace peak、端到端 round 时间；热态与首次 JIT 分开。
- [ ] 若有 Nsight 权限，检查 occupancy、寄存器、shared、spill、有效 L2/HBM 请求；无权限使用 event +资源报告，明确不能把估算当硬件计数。保存 cuobjdump 资源和实际 sm_89 symbol。
- [ ] 只有 FI-01 过门且实际配对整轮净下降 ≥3%、置信区间方向可靠，才继续 FI-06；短窗不得有明显回退，超过 8 行回默认路径。不得靠修改接受长度、精度、上下文获取收益。

## 7. FI-03：跨会话 Cascade 读复用专项

### 7.1 与已有前缀共享的区别

当前 Q4-26 解决免重算前缀，统一 residency 解决物理驻留、合批解决 GPU 分时/多行执行，但不保证同一个批次的两位不同请求实际 QSA 命中相同物理页。现有 [qwen4engine.rs 合并验证](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/api/src/qwen4engine.rs#L218-L230) 已支持跨请求 verify。要证明还有优化空间，必须取得 unique launch/batch 而非把同一 launch 的各 member 次数相加。

**分两级：先统计真实物理重叠，再决定是否做共同 tile 读取。**

最小记录字段：boot_id、request_id、session_generation、batch_id（每次 GPU verify 唯一）、round_id、visit_id、physical_page_id（逻辑映射与驻留 generation）、query_row、token_abs_pos、selected_token_ids/kept block IDs、tail length、actual dtype/scale layout、有效 byte range、start/end/selected mode。不可用持久 memory address 作为唯一 identity，页可能被回收后复用。不能记录用户明文 prompt；可用 scoped HMAC 对内容做标识，原始 trace 仅本机。

针对每个同 batch/visit 的 KV head 和物理页区间：
- B_independent = Σ 每一 query 需要的字节（含 scale）。
- B_union = 每个相同 generation、同一位置的唯一 byte 区间并集大小。
- R_max=(B_independent−B_union)/B_independent。
- 只有可真实在同 CTA/协同 tile 中共读、避免 HBM 重复的部分才是可实现收益。L2 已命中部分不会再按理论全省。计算 offload/转换开销与跨 CTA scheduling。
- 不允许跨 batch/visit/不同 generation 合并，不允许用字符串相同或同一会话 cache hit 证明物理共享。

### 7.2 模拟读流量

若 B 个查询各需相同数量的 KV 读取，且相同部分比例 α 完全共同可见，理想读量从 B 到 B(1−α)+α；读量上界下降 α(B−1)/B。各 query softmax 与乘积仍需独立完成。

| B | α=25% | α=50% | α=60% | α=80% |
|---:|---:|---:|---:|---:|
| 2 | 12.5% | 25.0% | 30.0% | 40.0% |
| 3 | 16.7% | 33.3% | 40.0% | 53.3% |

如真实 attention 只占整轮 10%，其中 60% 时间为 KV 搬运，三路 α=60% 的理想整轮净降幅上限只有约 10%×60%×40%=2.4%，还未扣 overhead。故先以真实重叠与 Amdahl 门筛选；不使用 FlashInfer 文档中大批量 dense 共享前缀的 30× 作为 Qwen4 预测。

### 7.3 候选数据流

~~~text
现有 scheduler -> 真实 batch/visit + 每 query 的 exact kept / causal tail
                          |
                按同物理页 generation 建 tile job
                          |
           +--------------+----------------+
           | 有重叠且 >门                  | 不共页/超资源
           v                               v
       共享 tile 读一次                原生 per-query sparse path
       每个 query 独立掩码、QK、PV
       输出各自的 (m,l,acc)
           |
       固定顺序 merge + 原生 gate
           |
       各自 StateTxn commit，只提交有效 kept rows
~~~

允许以只读页别名访问共享前缀；write tail 仍独占或 COW。跨请求不能共享 recurrent state / PLE 历史 / draft RNG / stop budget。取消、swap、park/restore、prefix eviction 后必须重新验证 generation；禁止 stale 物理页被读取。共享 tile 的 eligibility 应按真实 batch 成本动态决定，而非所有会话强制共读。

- [ ] 为真实 merged launch 增加非计时 debug batch ID/physical kept collector；只在回放/实验打开，现有 telemetry 不作为 unique launch 证据。
- [ ] CPU replay 包含一主+两子、不同 prompt、同 system/tools、独立 session、不同位置、不同 xhigh 长度、8K/32K/129K/170K 场景。测实际 R_max、tile occupancy、共同选择数、L2 已有复用可能性，并估计整轮上限。
- [ ] 负控：相同内容不同物理副本、共享页但不同 selected ID、同页不同 generation、COW tail、取消和 swap、loop visit 同权重不同 state，全都不得误判可复用。
- [ ] 若整轮保守上界 <3% 或几乎无真实共同物理页，直接 NO_BENEFIT；保留收集器，不追加 GPU 工作。
- [ ] 若通过，先做 isolated microbenchmark：双路/三路原生 vs shared-tile，α=0/25/50/60/80%、宽1/2/4/8、偏斜长度、同物理页 vs 复制页；计元数据构建、分支、mask、merge、workspace 等。
- [ ] 再做实际 1 主+2 子并发 ABBA，同真实 task ID/输入/模型/草稿，报告主会话 P90/P95、子代理完成时间、aggregate tok/s、单路速率与公平性；禁止把 aggregate throughput 当用户体验。
- [ ] 全部状态、回滚和质量门通过并确认 ≥3% 的实际净整轮收益或明显真实 tail 改善后才纳入 FI-06。

## 8. FI-04：确定性、图捕获与 spec 状态正确性

不是重写当前 StateTxn。原引擎已有 per-visit state 拥有权、partial accept 回滚/StateOnly commit、合批一致性测试（例如 T45）。本机 [sampling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/api/src/qwen4engine/sampling.rs#L60-L84) 使用 request seed 与 position；上游 chain sampling 中 batch slot 参与随机数，搬槽或并发改变时相同 seed 不自动复现。不可直接替换。

FlashInfer [FA2 attention 文档](https://docs.flashinfer.ai/api/attention.html) 有 fixed_split_size：限制 tensor-core decode 的分片，稳定 softmax merge 顺序。但即使 batch size 固定，KV 长度变化也可能改变 CTA 数，故 CUDA Graph 兼容性不能直接保证。候选需固定图地址、row bucket 和上限，动态有效位与实际 len 由图外可更新 metadata 驱动；每种真实 shape 记录 capture plan、actual backend。

- [ ] 设计单会话、两会话、三会话，batch slot 随机排列、不同长度、跨 block/graph bucket、合并/拆分的同输入 differential。
- [ ] 固定 greedy 时执行已有逐位门；不同数值路径的 sampled 测试用原有分布等价门及每请求同策略 replay。不能把不同随机消耗顺序下的 plain/spec 同 seed 逐 token 相同作为普适正确性。
- [ ] 每 round 分别记录 proposed、verified、accepted prefix、kept/committed、emitted、terminal trimmed，首 reject 后不提交，token budget/stop 可能使 kept < accepted。
- [ ] 负控：故意交换两个 session generation、将 accepted 当 kept、忽略最后一个 causal tail、复制别的 session RNG、rollback 省略 GDN/PLE/额外 loop visit、重复 commit；每项必须被拒收。
- [ ] 加空/取消/abort、异常 CUDA job 后重试、图中 sentinel、动态序列增长、部分接受、swap restore 后同序列边界测试；确保下一请求和未切换时同一合同。
- [ ] 用原本 test harness 继续验证 1 主 2 子的 API、tool arguments 和任务成功；不以合法 JSON 格式替代真实代码改动/测试成功。

## 9. FI-05：MoE 与 Inkling 技术储备

FlashInfer 的 W4A16 native SM80 路径说明用旧架构 Tensor Core 进行低位权重在线反量化仍有价值，不需要 SM120 原生 FP4。但该实现消费 NVFP4/MXFP4 与相应布局，不是用户当前 GGUF IQ3_S / IQ4_XS / Q4_K。不要将 Z10 质量提高的额外显存重新花掉，也不应重新做已关闭的 NVFP4 专家方案。

若真实 M=1–8 的 MoE round trace 显示仍有热点，借鉴 **形状分派、专家 job table 分块、per-expert tile 的载入/反量化与多行共享** 的设计（不是借格式）。已有 grouped IQ 多 slot 测试、IQ_MRX/IQ_DQ3、IR0/1；以真实专家分布而非均匀随机或假设所有 token 路由同专家。
- [ ] CPU 统计每层 per-expert 活跃 token 数（1..8）、expert union/repetition、各 quant type 的真实访存字节、设备 scratch；偏斜、重复专家与全部不重复分别计量。
- [ ] 区分权重只读共享与跨 loop 激活完全等价。Inkling 原生 R3 深度/访问计划保持；跨 pass 不可共享 GDN/conv/KV 状态，也不可用浅层隐藏值代替深层。
- [ ] 对比既有 IR0/1 trace 与数据，只有新真实 shape/布局能给 ≥3% 整轮保守潜力才考虑独立 CUDA 实验；否则技术储备结束。不能用全 NVFP4 W4A16 微基准推断 IQ3_S。
- [ ] 不将 GDN MTP 的 SM90+ 和 ReplaySSM SM100/103 硬件特化移植到 SM89；可参考状态事务的测试方法而不启动重复 kernel 研究。

## 10. 显存、依赖、性能及质量总合同

### 10.1 显存预算

当前 v561 的 QXP 最低空闲约 531 MiB、实验 floor 448 MiB，差额 83 MiB，不能随意常驻更多大 scratch。此数字仅该配置和该压力实验，不与早期 MX 1024 MiB 门矛盾：继承执行时明确指定合同，不能选较宽的门规避验收。Z10 +1.99 GiB 以及 4310 MiB pool 不修改；KV V-only 关闭。

QSA 10 层、2 KV heads、D256 E4M3 时，K/V payload 理论 10×2×2×256 = 10,240 bytes/token，加原 scale 10×2×2×4=160 bytes/token；不含 index、GDN、PLE、draft、VMM 对齐和 runtime。若将原独立 K/V 2 scale 复制为 4 scale，额外 160 bytes/token；200K 约 31.25 MiB/会话，两路 342064 token 约 52.2 MiB，总体 83 MiB 余量中就消耗超六成。三×170K 约 77.8 MiB，几乎吃光。批内 selected rows 的局部临时 packing 可小很多，但产生 launch 与 HBM 开销，尽量只转换元数据；全量 scales/全量 BF16 copy 不允许常驻。

| 项目 | 建议预算（提案，不是实测） |
|---|---|
| CPU trace/离线回放 | 先 ≤512MiB 可分块文件；不影响 PLE OS page cache |
| 新 GPU graph persistent scratch | 初试 ≤16MiB，≤32MiB 进下一阶段；实际从测量承诺核算 |
| 大 workspace（外部默认示例 64/128MiB） | 只允许独立实验进程，不能在原 QXP 余量直接常驻 |
| cache copy / scale repack | 按真实 token × bytes 实算；只做当轮受控 scratch，不常驻全上下文 |
| 运行时预算公式 | idle_candidate >= 当前合同 floor，且没有新增稳态换出/OOM/容量下降 |

FlashInfer 安装只在隔离环境，先确认 CUDA/toolkit 与依赖支持版本，固定 source sha 与构建中 sm_89。官方 README 支持 CUDA 12.9、13.x 多版本，不能为实验升级当前驱动。以 [安装文档](https://docs.flashinfer.ai/installation.html) 和源码为准；如需依赖冲突、CUDA 版本或新驱动，停在 BLOCKED。外部库可先单独 Python/PyTorch harness；生产不增加 Python/Torch/JIT 依赖。正式适配优先独立 native CUDA C ABI、已有 Rust wrapper 和 device pointers。

### 10.2 性能验收

| 门 | 提案 |
|---|---|
| isolated kernel | 相同输入/同数值意义对比全路径；≥3% complete round 预期 |
| 单会话 | 8K/32K/128K/204800，plain+spec，成本下降 ≥3%，不得出现实际短窗显著回退 |
| 并发 | 主 session + 双 subagent；报告独立 P90/P95 TTFT、最长停顿 P95/P99、aggregate、任务耗时及公平性 |
| 容量 | 重跑同一合同长上下文双路与三路 case；双路 342064 上下文为 v561 参照；不更改上下文，遵守实际 idle floor/换出策略 |
| 持续压力 | 2h 稳态实际压力 (QXP 待验)，观察 OOM、错误、失效图、swap、KV alias、tail latency |
| 真实任务 | 保留 MQ/M4c/M4x 等冻结样本；原通过的测试不得回退，M4c 既有 8/12 不是可接受上线门，须照原门≥10/12；如上游 Z10 未过，不能据此上线 |

统计口径：固定任务及 seed/设置，配对 ABBA/BAAB，按整任务 bootstrap（不能把同一任务的 token 当独立样本），报告 CI、median、P90/P95/P99 和失败分布。seconds_per_success = 所有尝试总墙钟 / verified successes（零成功即 ∞）。同时报 queue、TTFT、model time、tool time、decode time、cache restore、retry；不能丢弃失败、取消或跨 window 请求。模型输出质量不能以 KLD 局部通过取代真实工具使用质量。

### 10.3 质量不可降级

- 无损 A 类：严格继承历史 SHA / state txn / greedy token 按位与输出校验；要证所有使用的 kernel 实际命中。不能用 fallback 路径很快且逐位相同制造假 PASS。
- 有损 B 类：先固定完整现有 BF16/FP8 审核基线、局部 max/mean KL、top1、近似名、long-context 检索、推理/编程与 tool calling，按既有合同不劣门；额外舍入/scale/归约变化逐项披露。
- 同步算法、采样、graph、swap 与缓存生命周期为系统合同。无论吞吐如何，任何越权跨会话读取、尾部未来 token、未接受 token commit、错误版 page 读写，都立即 FAIL。
- 保持 xhigh 默认策略、现有 reasoning budget/输出格式、DFlash2/MTP/DSpark 接受策略；不得用更短上下文/更少思考/不同 draft/更低精度来冒充算子收益。

## 11. FI-06：工程落地、验收与回滚

以下仅给建议文件与独立实验 flags，**当前代码未增这些变量**。实现时先映射现有模块与符号；命名经引擎维护者确定。建议每个工作包独立 branch/worktree、单独 commit、独立 review。

| 改造点 | 现有路径 | 新增建议 | 默认 |
|---|---|---|---|
| trace/identity | bench/serving/q4_round_coverage.py 与 q4_kept_replay | bench/serving/q4_fi_replay.py + schema/tests | 仅离线 |
| QSA correctness | crates/kernels-src/cu/qwen4/attn.cuh | tests/fixture qsa_fp8_math_oracle 与 CUDA selftest | 仅测试 |
| 窄批 split/tile | 同上 + attn_mma.cuh | ASTRAL_Q4_FI_NARROW=0/1（实验提案） | 0 |
| Cascade 读复用 | crates/api/src/qwen4engine.rs、qwen4engine/turns.rs、engine device metadata | ASTRAL_Q4_FI_SHARED_KV=0/1（实验提案） | 0 |
| 归约/graph | qwen4 CUDA launch wrappers/graph planner（按实际 checkout 确认） | ASTRAL_Q4_FI_SPLIT_FIXED 等实验合同 | 0 |
| 结果 | ledger/tools/q4/results/<独立实验目录> | contract, manifests, receipt, README, raw traces hashes | 不写历史台账 |

**执行顺序与人工决策点：**
1. FI-00（CPU，约 0.5–1 人日，估算）固定版本、数据和规则。
2. FI-01（CPU+独立 GPU 测试，估算 0.5–1.5 人日；优先已有 fixture）；FI-03 前半段（CPU，0.5–1 人日）并行。两者通过才允许各自性能实验。
3. FI-02、FI-03 后半段：优先单个最大潜力候选，首 GPU 窗口预算建议 60–90 分钟；如果首轮只达到噪声范围或保守上界不足，关闭，不无限跑。
4. FI-04 可作为纯测试补丁单独审查，无需等候性能改造。
5. FI-06 通过真实 task/capacity/pressure 后产出 PR，等待用户选择发布时机。未授权不得启动/停止/切换生产。
6. 若只有 correctness tests 有效，独立 PR 只放测试及文档，而不是为了交付强行改变 kernel。

- [ ] 独立构建 flags=0 的候选，确认原默认输出/现有 CI 无变更；失败暂停、修测试而非关闭有价值检查。
- [ ] 每次只启一项候选，通过 reference、selftest、greedy/statistical、cross-session、GDN/PLE/loop transaction gates，再按 ABBA 测整轮。
- [ ] 保留原二进制、构建 identity、配置、副本与受控 GPU 回滚步骤；验证关闭旗标的原始输出，图 capture 和 cache 版本独立。
- [ ] 失败时先让实验进程排空并释放自己 scratch；重启才需要由授权用户决定。不得跨进程复用不同 layout 的 cache。现有 production 文件不改、正在运行的任务不打断；将状态标记为 NO_GO/NO_BENEFIT/FAIL/BLOCKED。
- [ ] 结果归档时，记录日期、commit、flags、shape、profile、JSONL hash、足够样例、error bars、QC 和实际结论；更新 manifest/check_package 后由后续维护者按流程提交。无实测统一 NOT_RUN。
- [ ] 收口报告中单独分开“上游已验证”“本机已验证”“本机数值模拟”“本次提案未执行”。仅在现有质量/容量及性能门全过后才提出生产候选。

## 12. 最后的判断与工程价值排序

1. **独立数值参照是确定的工程收益。** 最新 SM89 QSA 让 Astral 有另一套 CUDA 实现可比较，尤其异常 logits、稀疏选集、tail 以及 split，短期不必更换 backend。
2. **窄批 QSA 是值得验证的性能假设。** 原来已针对宽批处理过，而实际 verify/合批常在 1–8 行。必须测自身时间占比与完整转换成本；没有 SM89 实测不能报预期具体 tok/s。
3. **跨会话物理 KV 读复用是最有潜力的新结构方向。** 它利用用户 4090 高频相同系统/工具前缀、真实主 session + 子代理场景，但必须先证明共同物理页、共同稀疏访问存在并且是 DRAM 真实重复。率先补 telemetry，再决定开发。现有前缀复用不是从零。
4. **固定归约、批次迁移、提交/RNG 负控** 可提升服务可靠性，并为以后进一步并发与循环模型组合提供严格的比较基线。
5. **对 Inkling 保持原生循环语义。** 本文没有证据重开 C32/R17、LoopCD 或其他已失败的浅层/跨 loop 状态共享训练路线。可复用差分测试结构，未来有独立模型/算法新证据再立项。

潜在研究产出：针对稀疏 MoE + GDN 混合架构在消费级 GPU 上，提出“实际物理页重叠驱动”的跨 session 稀疏 verify tile 合并，定义与采样、state transaction、前缀 COW、固定归约相容的合同，并证明相同模型与质量下的整任务收益。这是候选研究问题，不是已经成立的创新或论文结论。须与已有 Cascade/FlashInfer/Flash-Decoding 和本机 C0/KV3 比较后方能主张新颖性。

### 参考与复查入口

- [FlashInfer README / GPU 支持](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/README.md)
- [FlashInfer v0.7.8.post1](https://github.com/flashinfer-ai/flashinfer/releases/tag/v0.7.8.post1)
- [FlashInfer QSA sparse main](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/sparse.py)
- [FlashInfer QSA PR #11118](https://github.com/flashinfer-ai/flashinfer/pull/11118)
- [FlashInfer FA2 decode main](https://github.com/flashinfer-ai/flashinfer/blob/81e98f988c00c5205112b04392e268e5fdd6cae6/flashinfer/decode.py#L2843-L2883)
- [FlashInfer sparse API](https://docs.flashinfer.ai/api/sparse.html)
- [Recursive attention](https://docs.flashinfer.ai/tutorials/recursive_attention.html)
- [Cascade API](https://docs.flashinfer.ai/api/cascade.html)
- [FlashInfer sampling API](https://docs.flashinfer.ai/api/sampling.html)
- [Astral QSA index.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/index.cuh#L877-L884)
- [Astral QSA MMA implementation](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/kernels-src/cu/qwen4/attn_mma.cuh)
- [Astral validation and replay tools](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd/bench/serving)
- [CodexGame 最新实验任务表](https://github.com/lkyprogramer/CodexGame/blob/1bcd260a01937dd25571ca9ff06ea0f4a9953320/ledger/docs/07_tasks.md)

**本次交付物仅为探索合同，所有新实验均 NOT_RUN。建议首先授权独立 CPU 研究 FI-00/FI-01/FI-03，而非将 FlashInfer 加入生产或干扰 Z10 的 MQ/QXP 现有验收。**

