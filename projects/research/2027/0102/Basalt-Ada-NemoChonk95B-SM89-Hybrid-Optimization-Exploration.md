# Basalt-Ada × Astral：RTX 4090 / NemoChonk 95B 异构推理后续探索方案

**版本：1.0｜日期：2027-01-02｜状态：技术审计完成，新增实验全部 NOT_RUN**

适用范围：RTX 4090（SM89，24 GiB）、Xeon Silver 4216（16C/32T）、62.5 GiB 可用主存、PCIe Gen3×16，单会话 130K～200K 上下文；Qwen4-35B-A3B 生产能力、Inkling 循环路径保留。本文是技术储备与实验任务单，不是部署指令，不改变已有模型、驱动、服务、主线计划或台账。

---

## 0. 核心结论与执行顺序

Basalt-Ada 是目前值得认真参考的 Ada 专用引擎之一。它的价值不在于换掉 Astral，而在于它已经在相同 SM89 架构上处理 NemoChonk 的 **双投影 MoE、GDP 递归状态、混合 CPU/GPU 专家及长提示显存工作区**。这些正是我们从 Qwen4 全驻留引擎走向 95B 异构推理时需要解决的新增问题。

两位 Astra Max 子代理已分别完成 CUDA/低层实现与 NemoChonk 异构运行时源码审计。最值得投入的五项如下：

|顺序|编号|值得借鉴的内容|接入现有阶段|首次验证成本|关键收益|
|---|---|---|---|---|---|
|1|BA-01|混合 IQ 类型的双投影 grouped MMQ，特别是长 prefill|N1 数学/loader → N3/N4|CPU 核验后 1–2 个 GPU 窗口|有望减少 95B 冷 prefill 的大量专家解码与计算|
|2|BA-02|GDP scan 的 SM89 分段流水、FP32 staging 与 WY16 Tensor Core 对照|N1 → N3|1–3 个窗口|缩短 GDP prefill，改善短块和长块切换|
|3|BA-03|真实测量驱动的 CPU/GPU 路由分流、短后缀调度|N0 → N2|CPU replay + 1–2 个窗口|减少关键路径 PCIe 等待、CPU 长尾|
|4|BA-04/05|CPU/GPU 数值一致性、实际 dtype 校验与跨设备发布协议|N1/N2|CPU 单测优先|确保专家在 CPU/GPU 切换时不改变模型语义|
|5|BA-06/07|工作区间复用与 FP8 sparse attention 原生 MMA|N3 → N4|按压力/热点触发|释放暂态显存；加速稀疏注意力访存/计算|

BA-08 稀疏 Wdown 是有前置条件的后备候选；BA-09 是用户引擎原生 MTP、回滚、长上下文服务的专项验收增量。优先做 BA-04 的正确性夹具、BA-01 的实际 dtype 覆盖核验；有了 N0 的本机数据，再决定 BA-03 的分流策略。不要把每一个技术点变成独立的长期开发项目。

**最关键的新发现：** Basalt-Ada #332 已经有人用真实 RTX 4090 和 GSQ-RCO IQ3_S 进行对照。增加对 IQ3_S 的资格判定后，16K prefill 约 1,820→5,587 tok/s（约 3.07×）；不是本文对本机的速度预测，但足以让混合 IQ grouped MMQ 成为 95B 长提示路线的第一优先候选。我们拟使用的 IQ3_XXS 3.0bpw 的全部 tensor allocation 表明，按该 PR 当前枚举，至少 16/28 MoE 层符合双投影 dtype 条件，约覆盖 routed 权重字节的 54%。这是真实权重结构的交集，不是仅对 README 的推断。

---

## 1. 固定证据、现行台账与避免重复

### 1.1 审计版本

|对象|固定版本与证据|
|---|---|
|Basalt-Ada|[ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f](https://github.com/KurrynDev13/Basalt-Ada/tree/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f)，[v0.12.0-ada.4](https://github.com/KurrynDev13/Basalt-Ada/releases/tag/v0.12.0-ada.4)|
|Astral fork|[main 2509da861c0d22b1433dfcb0528d31b33639d5d2](https://github.com/lkyprogramer/inkling-4090-engine/tree/2509da861c0d22b1433dfcb0528d31b33639d5d2)|
|CodexGame|[4090-report 1a7bac75ae396839bd5c8a2495b04aa88a20ee49 / v3.0.568](https://github.com/lkyprogramer/CodexGame/blob/1a7bac75ae396839bd5c8a2495b04aa88a20ee49/ledger/CHANGELOG.md)|
|95B 现行唯一执行入口|[NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration v3.1](https://github.com/lkyprogramer/CodexGame/blob/1a7bac75ae396839bd5c8a2495b04aa88a20ee49/projects/research/2027/0102/NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)|
|权重|[ISTA-DASLab GSQ-RCO GGUF e91443894077fb5c48c426c242fe05e277bf9137](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137)|
|参考数学|[llama.cpp nemochonk.cpp 1642219b9d39a152f273ed18627efc509affa075](https://github.com/ggml-org/llama.cpp/blob/1642219b9d39a152f273ed18627efc509affa075/src/models/nemochonk.cpp#L282-L374)|

以上为本轮调研固定快照，而不是保证 GitHub HEAD 永久不变。后续执行前只读核对 HEAD、台账和模型 hash；若已实现或已实测结案，将该项目直接标为 ALREADY_COVERED，不重复跑。PR 头与 release 不一定相同，#332、#367 特别按草稿/开放状态处理。

证据分级：A = 本机同权重同任务实测（本文新增均无）；B = 外部 RTX4090 实测但权重/平台或任务不同；C = 其他 Ada/SM120 实测；D = 源码/静态算术与实验假设。所有拟议百分比必须标明 B/C/D，不得写成 A。

### 1.2 与当前工作重叠的边界

- v3.0.567 审过 #109–123，5 接受、2 部分、8 拒绝，1083/1083 GPU 单测、102/102 replay，性能比值 1.0014/1.0019，未部署。不能把这些架构整理当性能进展。
- v3.0.568 已评审 NaBi/Water，进入现有计划的增量是全驻留步参考、固定与自由路由 oracle 分开、draft 冷专家成本、热度 holdout、短 GPU 路由不强制 grouping（CPU 仍分组）；Split-K Wdown 与 centered K4 仍是条件候选。本文不新增量化实验。
- Qwen4 存在成熟 grouped IQ kernel、64/128 工作项、CUDA Graph、会话停放、FP8 KV、草稿置信度截断。不能因为 Basalt 有类似模块就重启已关闭的 L 阶段。此前 persistent kernel 已有 NO_GO，不能以 doorbell 之名重开全局 persistent megakernel。
- 95B 计划 N0-a 实测硬件，N0-b 外部同 GSQ 对照，N0-c 质量；N1 数学与 loader；N2 异构；N3 长上下文 BF16→FP8；N4 逼近硬件约束；N5 lookup/裁剪/完整 MTP；N6 服务与真实任务。本文作为专项附件，按此顺序合入，不改变阶段准入。
- N3 当前性能目标 130K/200K 原生 decode ≥100/85 tok/s、130K 冷 prefill ≤25s，属于探索目标，不是牺牲质量或提前停止研发的硬性理由。

## 2. 95B 与现有 Qwen4 的架构差异

|模块|Qwen4 主线经验|NemoChonk 95B 新需要|
|---|---|---|
|MoE|多为 gate/up/down，专家驻 GPU，短路由 fused/grouped|28 组 routed 层、512 专家/层、top10，双投影 768→4096→768，无普通 SwiGLU gate；约280次专家访问/token|
|激活|已有 IQ/DP4A/混合精度|有界平方 ReLU：按参考实现的 16*tanh(x/16) 截幅，再正部平方；零值可利用但保持语义|
|Router|Qwen4 独立路由契约|sigmoid+bias 选择，原始 sigmoid 权重归一化×3.16；shortcut、expert 源于同 pre-mixer residual，shared 在 mixer 后|
|注意力|10 QSA /30 GDN，已经长期优化|8 DSA：16 Q×256、1 KV×256、NoPE；独立 index 4 Q×128，top2048。短于2048也必须写 index|
|递归|Qwen4 GDN recurrent state、Inkling 多次 loop|32 GDP 层、3 次 Householder，首 pass decay、末 pass readout，完整3×3 residual；不是把已有 GDN 元件简单复用|
|权重驻留|Qwen4 专家驻显存（CPU PLE 不等于 CPU 专家）|95B 主存专家库 + GPU 热专家池 + CPU cold compute / 异步 H2D，两条路径与路由 rank 绑定|
|MTP|DFlash2 等成熟验证框架|原生 MTP top3；候选 lookup/pruned/full 需同目标权重验证，冷专家开销单独计入|

### 2.1 异构运行时推荐结构

```text
请求 / tokenizer / prefix receipt
      │
     GPU 目标模型（常驻 shared、GDP、DSA、router）
      │
      ├── route snapshot: token, layer, expert, original rank, dtype
      │          │
      │          ├── GPU resident → small-row GEMV / long grouped MMQ
      │          ├── host bank → CPU cold compute → rank-specific result
      │          └── host bank → budgeted H2D → GPU tile → result
      │
      ├── 独立 mixer / 递归扫描、可安全重叠的工作
      │
      └── rank-fixed merge → state commit → 下一层
                │
           DSA sparse attention / precision policy
                │
     canonical target logits → 原生 MTP/lookup verify → commit
```

任何未提交的 draft、取消或失败的请求不能污染 GDP 状态、DSA KV/index、缓存 ownership、prefix cursor。不同设备计算结果必须遵守固定数值契约，而不是“差不多就算一致”。

### 2.2 权重选择与显存账

[官方混合量化分配表 IQ3_XXS](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/blob/e91443894077fb5c48c426c242fe05e277bf9137/tensor-allocation/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.rco-allocation.txt) / [IQ2_S](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/blob/e91443894077fb5c48c426c242fe05e277bf9137/tensor-allocation/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ2_S.rco-allocation.txt)。

|候选|整体 bpw|文件 GiB|发布者任务均分|相对原版|
|---|---:|---:|---:|---:|
|原始参考|—|—|85.88|100%|
|IQ3_S|3.25|—|85.76|99.9%|
|**IQ3_XXS（当前目标）**|3.00|34.4675|85.69|99.8%|
|IQ2_S（容量对照）|2.75|31.7131|84.77|98.7%|
|IQ2_XS|2.50|—|81.62|95.0%|
|IQ2_XXS|2.25|—|82.29|95.8%|

这是发布者基准，不是本地 130K～200K 编程/Agent 非劣验证。3.0bpw 文件 37,009,231,456 字节，SHA-256 `2cf406d8e2e4d1ac09012c77a5e47a0933ff91d2a80b174dffa053b067285276`。routed 30.492 GiB，static 2.457 GiB，CPU embedding 1.5 GiB；平均一个双投影专家 2,283,813 B，最大 2,703,360 B。实际 mixed dtype、scale、stride、padding 决定内存占用，不能按文件名套单一格式。

Basalt 官方原生 MXFP4 pack 约55.15 GiB（含 vision）且某些矩阵重排 MXFP8；它的社区 benchmark 不等于 34.47GiB GSQ-RCO。不得把该 pack 的无损性继承到本项目。

200K 单会话 BF16 目标 KV 理论 10,240 B/token，约 1.953 GiB（204,800 token），FP8 约 0.977 GiB，scale、index、GDP 状态、草稿、graph workspace 另计。当前计划在 200K 约可留 17.8 GiB GPU 热专家，250 MiB 裁剪 MTP vs 2.47 GiB 完整 MTP。这是预算模型，实际以 peak allocated/reserved 和 NVML 同时记录为准。17.8/30.492=58.4% 是字节驻留比例，不是 58.4% 命中率。

|暂态资源|相对于平均专家的容量|使用原则|
|---|---:|---|
|62.3 MiB GDP strip|约28个|只在 prefill 临时借用，scan 结束后归还|
|240 MiB coarse vocabulary head|约110个|只有真实 head 时间占比及严格正确性支持才有意义|
|1 GiB 额外空间|约470个|优先实测长上下文质量及热专家收益|

预算不得默认为固定 4 GiB 空置；按实际 graph/状态/恢复峰值确定安全线，达到显存上限不允许静默缩短上下文或更换低质量权重。

## 3. BA-01：长 prefill 的混合 IQ 双投影 grouped MMQ（P0）

**问题：** 95B 的长 prefill 会对同一个专家提供多行 token。如果为每行单独解量化、读取 Wup/Wdown，缓存带宽和低比特解码开销被重复支付。Qwen4 的 grouped kernel 经验适用，但 95B 的双投影、截幅平方 ReLU 与混合 dtype 需独立实现。

### 3.1 源码和实验证据

- [#332 开放草稿 PR](https://github.com/KurrynDev13/Basalt-Ada/pull/332)，固定 head fd4469f6ff933ea622e2dca132f5cfa0f4ac7efa。
- [IqTile::prepare dtype/shape eligibility](https://github.com/segfltt/Basalt-Ada/blob/fd4469f6ff933ea622e2dca132f5cfa0f4ac7efa/src/models/mistral5/prompt_iq.cpp#L30-L50)，[dispatch、gather、activation、scatter](https://github.com/segfltt/Basalt-Ada/blob/fd4469f6ff933ea622e2dca132f5cfa0f4ac7efa/src/models/mistral5/prompt_iq.cpp#L94-L114)。
- 需要 prompt rows≥128、精确的 768/4096 双投影布局，up/down 都在 IQ1_M/S、IQ2_XXS/XS/S、IQ3_XXS 白名单；不支持 column/sector 布局，up offset/bytes 匹配，额外 fixup scratch +8MiB，最多8192 routes。小块必须回落原路径。
- [真实4090 GSQ-RCO IQ3_S 后续实测](https://github.com/KurrynDev13/Basalt-Ada/pull/332#issuecomment-8253895803)：PR 原样与额外放行 IQ3_S 的结果必须分开。

|RTX4090，外部 IQ3_S|main|PR 原样|额外允许 IQ3_S|相对 main 全幅|
|---|---:|---:|---:|---:|
|4K prefill 两次|1751 /1738|1934 /1918|3413 /3420|约1.96×|
|16K prefill 两次|1820 /1818|2118 /2117|5583 /5591|约3.07×|
|decode 两次|225 /230|225 /218|228 /223|基本无增益|

13 prompts×96 =1248 logits，KL 0.0055 [0.0038,0.0075]，top1 98%，真值 logp +0.002 [−0.001,+0.005]。这是有损数值偏差证据，并不是 local bit-exact，也不是 130K/200K 质量测试。4080S IQ2 abliterated 的16K 1216→4191 tok/s 是多补丁组合；不要将其归为 MMQ 单项收益。

### 3.2 当前权重覆盖核验

从固定官方 tensor allocation 解析实际 tensor type 而非文件名。在 IQ3_XXS 3.00bpw：
- 双投影 dtype 均在 #332 当前支持列表的层：**3,4,5,7,8,9,12,17,18,19,22,23,25,29,34,36**，16/28 层，约 54.0% routed bytes。
- 其余 12 层 up 为 IQ3_S；其中 L37 down 也是 IQ3_S。首先验证现有 IQ3_S kernel 方法结合双投影 MMQ，而非只修改一个白名单。
- IQ2_S 2.75bpw 23/28 层在枚举范围内（L12/15/25/36/37 不在），但不能因此选择更低质量模型。
- 上述覆盖仅是 dtype/层覆盖，真正运行覆盖取决于行数、resident 状态、布局、shape 与工作区。必须记录 covered bytes 和 covered critical-path ms，不能用层比例推断端到端速度。

### 3.3 实施任务

|任务|步骤|交付|
|---|---|---|
|BA-01a|CPU-only 读取 GGUF tensor metadata+allocation；逐层实际 up/down dtype、offset、stride、alignment、byte count；对照独立参考解码器|tensor_coverage.json、负例 fixture（同 byte size 不同 type）|
|BA-01b|复用已有 IQ GEMV/64/128 grouping，构建 95B 独立双投影 MMQ 路径：gather→up→限定激活→down→scatter 按 original rank；不引入普通 gate 投影|独立 kernel 微基准和 scalar oracle|
|BA-01c|逐 dtype 实现/验证 IQ3_S，先单 expert 再 mixed up/down；不得白名单只放行；处理不对齐、tail、优雅 fallback|每组合 parity 与 E2E logit diff|
|BA-01d|N2 接入共享 route snapshot 和容量/行数 gate；测 1/2/4/8/16/32/64/128/256 tokens per expert；长 prefill 只按实际获益启用|dispatcher trace，覆盖/速度/显存报告|

Feature flag 建议 `ASTRAL_NEMO_IQ_MMQ=0|shadow|auto`（拟议名称，当前不存在）。默认 0；shadow 只计算/比对结果，不提交；auto 需门控验收。选择阈值应由本机 measured shape sweep 产生，先不把128当固定最优值。短 decode 走原路径；多个 session 合并不能偷换 token 顺序。

### 3.4 预期收益

如果 MMQ 改造的独立 critical path 占冷 prefill 20%、35%、50%，实际该段加速 1.5×、2×、3×，总 prefill 时间理论分别减少6.7%、17.5%、33.3%。这是假设表而非 4090 实测。若 130K 冷 prefill 原本25s、测得占比35%且该段2×，条件预测 20.6s；200K/短后缀要单独测。CPU cold expert 不会凭空成为 GPU MMQ 优势，需把 PCIe 和重叠纳入关键路径。

验收：同权重 exact canonical fixture 通过；在验证矩阵中量化偏差不超过 N1/N3 原批准合同；130K/200K 至少一个代表性 cold prefill 降低≥5%（且另一档无显著退化），真实 Agent 秒/成功不劣，decode 不回退、显存不超。若门槛未达，不扩展 dtype 或增加 runtime 复杂度，保留 baseline。

## 4. BA-02：GDP Scan 的两条 SM89 最优路径（P0）

GDP 不是 Qwen4 的 GDN。应先保证 3 次 Householder、跨 chunk 递归状态、decay 与 readout 的顺序，再改访存。

|路径|证据|计算变化|
|---|---|---|
|原始 FP32 scalar/reference|llama.cpp 数学 + N1 自有参考|规范顺序，作为 oracle|
|分段 staged FP32|[#335](https://github.com/KurrynDev13/Basalt-Ada/pull/335)|每线程16B协作 cp.async，提前3行，行间 barrier；无需 Hopper TMA/mbarrier|
|WY16 BF16 Tensor Core|[#324](https://github.com/KurrynDev13/Basalt-Ada/pull/324)，[gdp_scan_tc.cu](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/kernels/gdp_scan_tc.cu#L704-L848)|chunk16 WY，8 warp 双缓冲 staging，适配 SM80–89；改变中间精度/归约顺序|

4060Ti 16GB/145W、16K、H24、ld18432、strip62.3MiB：32层 GDP scan 合计1064.1→290.2ms (3.67×)，单层33.25→9.07ms，cos .999993 对 FP64/FP32。这个是局部组件结果，并不是整个模型 3.67×。#335 RTX4090 原生 MXFP4 16K 6611→6965t/s +5.3%，64K 7477→7993 +6.9%，1248 logits KL .0067 [.0045,.0091]，Top1 96.3%，真值 logp −.0003 [−.0058,.0047]；两次各自 deterministic 不等于版本间 bit-exact。#324、#335 是不同 shape/dispatch，不能叠加收益。

### 4.1 落地顺序与测试

1. BA-02a N1 实现小规模逐步 FP64 物理 oracle、FP32 canonical oracle，保存每 pass q/k/state/投影和 recurrence 最终值。先按模型参考导入状态，再估计热点。
2. BA-02b 按参考语义实施 staged FP32（16B 对齐，边界补零/掩码，但不写越界），先 A/A 记录 SASS/register/spill/occupancy，再 A/B/C 比数据搬运与算术顺序。forward 不得重新排序跨 token 依赖。
3. BA-02c 仅当 staged 路径通过质量，且 tensor core 路径潜在收益仍充足，验证 WY16。保留 FP32 accumulator，明确 BF16 state 双向转换位置；不能隐式把 recurrent state 全降精度。
4. BA-02d dispatcher 独立选择，参考 [session_forward.cpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/session_forward.cpp#L219-L235)。优先 aligned、足够大且不会挤占热专家；未对齐/短块/不足 workspaces fallback。

边界矩阵 chunk=[1,2,15,16,17,31,32,33,63,64,65,127,128,129,256,512,1024]；起始偏移=[0,1,15,16,2047,2048,131071,204799]（长度合法时）；对同一 prefix 全块、随机分块、逐 token、prefix 截断续写、session park/restore、MTP reject/cancel 逐项检查完整 GDP state/i/o。覆盖极端 decay、近零/相反向量、跨 chunk、高动态范围、非对齐、尾行。精确/近似路径单独登记。测试不能用最终 cos 单独替代 logits 或任务。

收益模型：若本机 GDP 扫描占 cold prefill 10%/20%，局部 3.67× 带来 7.3%/14.6% 时间减少；若占3%则最多约2.2%。先量实际 scan 非重叠部分，不以 4060Ti 值预测 4090；prefill 和 decode 分开评估。BA-02 flag 建议 `ASTRAL_NEMO_GDP_SCAN=reference|staged|wy16`；reference 默认。staged 绝对/相对误差需符合 canonical contract；任何算术变化都进入近似质量组。WY16 若未达到额外收益≥3% 或长上下文质量不劣，不提升默认。

## 5. BA-03：真实成本驱动的 CPU/GPU 专家分流（P0）

这是 95B 异构推理最重要的架构问题：不是盲目追求 GPU 缓存命中率，而是减少 **处在关键路径上的冷专家等待时间**。

Basalt-Ada [routed_split.hpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/routed_split.hpp#L61-L99) 以约 0.5×ceil(rows/jobrows)+0.5×rows/jobrows 度量工作，优先把更多行分给 GPU，比较下一次搬运与 CPU 池剩余成本。[prompt_routed.cpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/prompt_routed.cpp#L318-L389) CPU 与 DMA 重叠；[experts.cpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/experts.cpp#L164-L209) 同专家多行合并、原 rank 输出。外部 [#211](https://github.com/KurrynDev13/Basalt-Ada/pull/211) 4090/3990X PCIe4 原生权重，短1K cold TTFT 1.44→0.831–0.833s，≥4K 接近不变。它不能证明 Xeon4216 的 200K 续写有相同收益。

### 5.1 本机模型与调度契约

历史 pinned H2D 约8.1 GB/s，旧 Strata benchmark 12.3 GB/s，主存双通道约36GB/s，CPU路径43.5µs/MB、PCIe81–123µs/MB，争用约24%均须 N0 复测。平均 2.284MB 专家在 8.1GB/s 下理想搬运 0.282ms，不含 DMA 排队/同步、GPU compute。CPU 旧斜率约0.099ms/专家。280 experts/token，若 byte-hit 转成 1 个百分点的平均专家访问减少，并且全部位于串行关键路径，则约2.8×0.282=0.79ms 的 H2D 上界（CPU 路径约0.278ms）。重叠时实际远低于此，不能相加。

为 route job j 建立成本表：
```text
C_cpu(j)=q_cpu + t_decode(dtype,bytes,rows,threads,ISA) + t_act + t_down + t_return
C_gpu_hit(j)=q_gpu + t_small_or_mmq(dtype,rows)
C_gpu_miss(j)=max(q_DMA, producer_ready)+bytes/B_eff + q_GPU_dependency + t_kernel
risk(j)=late_probability + eviction_cost + future_reuse_cost
choose feasible assignment minimizing predicted max(branch completion), not sum
```
容量、dependency、CPU worker 位点、pinned bank/槽生命周期是硬条件。CPU 和 DMA 共享内存通道，应实际测 overlap 时的带宽，而不是独立带宽相加。用 11 个实际 size/dtype classes；不照抄外部 0.5 系数。

### 5.2 先 CPU-only 再 GPU

- N0：记录 topology、NUMA、实际 CPU affinity 与 AVX2/VNNI 可用性；测 pinned/unpinned 1MiB/2MiB/4MiB/16MiB，单向/同时 CPU 解码，worker 1/2/4/8/16/32；不改驱动或时钟。每类型真实 expert，rows1/2/4/8/16/32/64/128，分别测 up/activation/down 及全 expert。
- CPU replay：持久化 route ids、tensor byte sizes、原 rank、行数、访问时间（不用真实生产明文），在同 trace 用 GPU 热池固定、静态 split、EWMA split、预知未来离线 oracle 四臂。以另一批真实 Agent 任务做 holdout；记录 miss bytes 和未被覆盖等待估计。
- 在线 only after correctness：以 measured CPU/H2D 分配、byte-aware热度、q lengths、大小 class、epoch 所有权为输入。EWMA 只在采样成功且发生真实工作时更新；对长尾用 p90/p95；超预算立刻 fallback。
- **短后缀专项**：长会话已存在130K/200K 前缀，在其后追加64/128/256/512/1024/4096 token。测 prefix hit、suffix prefill TTFT、等待和搬运量；不能把短后缀当冷 4K。Agent 工作流通常恰在这一场景受益。
- 记录每轮 CPU ready→finish、DMA enqueue→event complete、GPU consume begin/finish、rank merge，关键路径测量独立于 profiler；报告服务 wall/成功任务。

flag 建议 `ASTRAL_NEMO_SPLIT=static|shadow|adaptive`、`ASTRAL_NEMO_COST_PROFILE=<hash>`。静态默认。验收：固定 route 同结果，缓存策略变化不能改算术；同 session 130K/200K 分别记录 P50/P90/P95 TTFT 和 TPOT，实际 Agent task/success。初始门控：短 suffix P90 TTFT 改善≥10%或真实任务 wall≥3%，且 cold 长 prompt、plain decode P95、质量不劣；CPU/H2D 等待若只是从一支移到另一支则不通过。

## 6. BA-04：实际 dtype、CPU/GPU 数值一致与独立数学 oracle（P0，阻断门）

[#367 开放草稿](https://github.com/KurrynDev13/Basalt-Ada/pull/367) 和 [parity comment](https://github.com/KurrynDev13/Basalt-Ada/pull/367#issuecomment-8287682135) 在 4090/250W、CPU 150W 上对三路真实 native MXFP4 专家做测试。旧 Wup 每组 16384 值中5735–5879 有极小差，修正 0/49152；旧 sparse Wdown 每组3072 全不同、max .409，修正 0/9216；ReLU² 0/131079。27 dtype gateless 回归与 FP64 oracle。不能解释为 GSQ IQ 已保证 bit-exact，也不能认为整个 PR 已合入。维护者仍 [要求独立 ABBA/PPL/KLD](https://github.com/KurrynDev13/Basalt-Ada/pull/367#issuecomment-8295641512)。

[#302](https://github.com/KurrynDev13/Basalt-Ada/pull/302) 的 GSQ-RCO IQ3_XXS Windows/4060Ti 修复说明错误地把 IQ 解作 MXFP4 会产生 NaN/<unk>。同 byte size 不能证明 dtype 相同。我们的 loader 和 hybrid 必须系统避免此类问题。

**实现方案：**
1. CPU FP64/reference kernel 实际 bytes 解码，FP32 canonical kernel 严格固定加和顺序；这两种 oracle 不等价。输出单 expert 中间量和每 rank contribution。
2. 对每个 dtype、实际 Wup/Wdown 配对、offset/stride/block/scale/codebook、大小 class 设置 positive/negative fixture。错误 dtype、截短文件、错 offset、bad alignment、溢出、非法 scale、NaN/Inf 必须 fail closed。
3. 两侧同时固定 quantized activation（Q8 等）和 original rank，比较 Wup→activation→Wdown→sum。先 fixed route，再 free route 检验模型真实路由敏感性。用参考 sum 检查浮点重排，不能因最终 token 一样而忽略大幅 latent error。
4. 同一 expert 强制 GPU/CPU/PCIe staging 三路径；随机 residency、重复 expert、top10 rank 冲突、冷热切换、错序完成、超时与取消。任何分流不允许“在 CPU 上近似算，再提交当 exact”。
5. 若严格 CPU 模式开销超过现有计划允许的约10%阈值，继续使用 N1 规定的 strict verification/reference mode，同时以独立近似路径进行质量门控；不悄悄放宽 production 条件。

BA-04 不以提速为目标。通过标准：实际张量的预期解码正确率100%，所有合法 fixture 符合对应 exact/quality 合同，错误状态拒绝率100%，跨路由可重复；使用记录区分 canonical bit parity 与参考误差。性能差异单独报告。

## 7. BA-05：跨 CPU/GPU 的 epoch 和内存发布协议（P0）

[#372 是问题单](https://github.com/KurrynDev13/Basalt-Ada/issues/372)，实际修复是 [commit 231d3986ef979cd3d2f5ad2991d61e021ca27153](https://github.com/KurrynDev13/Basalt-Ada/commit/231d3986ef979cd3d2f5ad2991d61e021ca27153)，源自上游 backport。[doorbell.cuh](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/include/basalt/kernels/doorbell.cuh#L18-L54) CPU↔GPU payload 用 system-scope publish/acquire，设备内计数器使用 device scope；[测试](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/tests/kernels/doorbell_abort_test.cu#L155-L205) 涉及 stale payload、flag+abort、poison/timeouts。正确性价值大于速度。

沿用本项目 CUDA event 路线作为默认基线。只在平台确认 mapped host memory/atomic coherence 能力、register buffer 生命周期和序级后，考虑小范围协议；不能把普通 CPU atomic 与 device atomic 混用就假设可见。即便复制源码也要先检查具体平台能力。

```text
slot = (owner_session, epoch, layer, chunk, position, rank, slot_generation)
FREE → RESERVED → TRANSFER/COMPUTE → PAYLOAD_READY → COMMIT_ELIGIBLE
  → COMMITTED → RELEASED
任意中间态 → CANCEL_REQUESTED → DRAINED/POISONED → RETIRED
```

验收事件：
- payload 先完成再 publish ready，consumer acquire 后且 slot tuple 精确匹配才读取；
- 取消和成功完成竞态、timeout 后迟到写、slot wrap、session reuse、GPU/CPU 异常、MTP reject、cache eviction、2个请求交错；
- cancelled epoch 不可重发布到新请求；重复 signal 不重复 sum；两支都完成后才能更新递归/KV commit；
- 以 event reference 做同 trace 对照；错误必须向上返回，不能以 normal finish/空回答掩盖。
- CPU 状态机/确定性故障注入至少覆盖所有状态/合法非法迁移；GPU 窗口再随机化延迟和大小，数百轮以上，报告真实次数、超时和 seed，不能把单次“没挂”算验证完成。

建议 flag `ASTRAL_NEMO_ASYNC_PROTOCOL=event|shadow|scoped`。若 event 已满足性能，保留 event，不为使用 doorbell 而重写调度，更不重新开启 persistent kernel。BA-05 质量门：零 stale publish、零非法 state change、零 deadlock/reuse-before-drain；任何失败恢复原 event。

## 8. BA-06：显存工作区、分段 prefill 与热专家共存（P1）

[gdp_tc_plan.hpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/gdp_tc_plan.hpp#L11-L115) 做 overflow-safe interval 规划、256B alignment、strip 8–128、最小 rows64、n3/K128/V64；[PR #325](https://github.com/KurrynDev13/Basalt-Ada/pull/325) 借用暂态 tail：4060Ti16GB、原生 MXFP4、pp65536 wall 2613→2948t/s，22.676→20.093s，128/128 走 TC（原先0/128）。工作区成本取决于真实专家驻留，不能把 +12.8%直接移植。该增益属于启用 BA-02 的条件，不是独立叠加收益。

### 8.1 引擎实施路径

- 在已有 11 size-class SlabPool 与 route ownership 基础上设计 **按生命周期借用**。常驻 weights/GDP/KV/index/graph capture 地址不动，只给互斥的 prefill stage/scan/tile scratch 划分区间；任一 live range 重叠时禁止 alias。
- CPU 建模每种 shapebucket 与分块大小（64/128/256/512/1024/2048）需多少 scratch、哪些可回用；真实 runtime profile 记录 graph retained bytes、driver/allocator resident/allocated/reserved、host locked RSS。防整数乘法/偏移溢出。
- 预留失败的应对顺序：原路径→降低**计算分块**（非上下文）→选择较小 workspace 的算法→有界摘除冷专家→显式拒绝。严禁缩短 200K KV，严禁未告知降量化精度。
- [prompt.cpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/prompt.cpp#L561-L595) stage128→64重试，再降低 tail/chunk，按64/32/16 slice；只借鉴边界算法和避免重复搬运。
- [#351](https://github.com/KurrynDev13/Basalt-Ada/pull/351)、[#370](https://github.com/KurrynDev13/Basalt-Ada/pull/370) 的 8GB native MXFP4 紧张显存预填充改善显著，但 [routed_unfit](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/prompt_routed.cpp#L148-L161) 对非 MXFP4 排除该路径。GSQ IQ 要按真实 packed bytes 与 math 编写专用条件，不能直接启用。
- [#352](https://github.com/KurrynDev13/Basalt-Ada/pull/352) 在同一次 prefill 内保存系统 checkpoint，8GB 8456tok 9.03→6.46s。只有发现本引擎额外系统前缀 sweep 后才单独优化；已经一遍完成则无收益。

flag `ASTRAL_NEMO_WORKSPACE=dedicated|borrowed`，默认 dedicated。故障注入 OOM、碎片、大小 bucket 交替、graph capture/replay、prefix hit+长 suffix、cancel in-flight。验证 canary/redzone、borrow/return event、None fallback。对照相同权重、同 ctx；记 peak、热专家可驻字节、重载次数，峰值节省换来的 cache miss 是否抵消收益。门槛：不增加 OOM，最小安全余量符合计划；若只为开 BA-02，证明组合 wall 获益即可，不额外要求虚假的独立+X%。

## 9. BA-07：稀疏注意力 FP8 MMA 数据通路（P1）

[#326](https://github.com/KurrynDev13/Basalt-Ada/pull/326) / [sdsa_attend_tc.cuh](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/kernels/sdsa_attend_tc.cuh#L91-L110) 使用 SM89 E4M3 MMA。4060Ti 145W microbenchmark 4389→3594µs，吞吐+22%、时间−18.1%，max relative error 2.81e−3 未变。作者保留 sdsa_scores index 的 FP16-widened MMA：Ada FP8 中间累加精度/抵消造成 max relative .0449，端到端增益很小（<3ms）。这恰好支持质量优先的决策：**先保留索引精度，仅替换已经验证 FP8 KV 后的 attention consumer。**

按 N3 执行：
- BF16 canonical→FP8 cache（依计划先完成压缩质量），固定同一个 FP8 KV 与 top2048 indices；
- attention only：FP8→FP16 widen+MMA vs 原生 FP8 MMA，与 FP32 reference 分开；不改变 NoPE、索引、sink、mask、位置和 softmax 顺序；
- 测 B=1、verify width1/2/4/8、chunk64/128/256、ctx 2047/2048/2049/8K/32K/130K/200K。随机 KV、near-ties、长上下文检索、同 token 不同位置，检查 top2048 boundary 及 logits。
- 记录 scale 语义与 saturation、数值溢出、SM89 SASS 指令、occupancy/spill、cache stride、attention critical ms/token；若超过缓存/graph budget 自动回落。
- NVIDIA Ada FP8 指令支持并不自动等于 native FP4；不得引用 SM120 专属 WMMA/TMA/FP4。

D级预估：attention 占整轮 5%/10%/20% 且局部−18.1%，总时间下降0.9%/1.8%/3.6%；单体收益小则仅在未来热专家和 MTP 路径测到 attention 占比上升后触发。flag `ASTRAL_NEMO_DSA_ATTENTION=fp16_widen|fp8_mma`（默认 widen）。≥3% 端到端预估且数值/质量全部合格才晋级；否则 HOLD。索引维持原语义。

### 9.1 不损质量的长上下文显存优先策略

Basalt [Mistral5 model guide](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/docs/models/mistral5.md) / [precision guide](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/docs/precision/mistral5.md) 提到 host VMM KV 将 1M pool 5581→1361MiB，节约4.12GiB，但 prefill 约慢10%、decode慢14–31%。这是 1M、FP8 attention row host/index 留 GPU 的不同预算，1.035M passphrase 是单例，不是 Agent 质量证据。

本阶段应先让 130K～200K hot KV 完全 GPU resident。只在 capacity gate 仍卡住时测 host cold KV 作为单独容量臂，记录实际 bytes 和 PCIe contention 与 cold expert 竞争。可选 FP8 K/V→既有 N3 的低精度候选顺序，不提前启动 centered-K4/LastKV 等已记录条件方案。不得因“支持1M”而更改窗口目标。

## 10. BA-08：利用真实激活零值的 Wdown 稀疏计算（条件 P2）

原生 Nemo 采用截幅平方 ReLU，可以产生真实零值，区别于改变模型的近似阈值剪枝。Basalt [expert_tier_ram.cpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/core/expert_tier_ram.cpp#L436-L450) 只支持双 MXFP4、预做列布局重排、不适用多个混合专家格式；5090 原生 mixed homes 7.343→5.778ms/window（conv），struct9.908→7.34，prose5.813→4.362；有4/6 prompt 结果分歧，不能宣称无损。

对 GSQ IQ 仅先离线测，不写稀疏 kernel：
1. 真实激活采样统计 zero fractions、连续 zero block、quant block 中全零比例、不同层/专家/rows/任务分布。
2. 计算可完全跳过的实际 byte groups（IQ codebook/scale/group boundaries），计入索引压缩与稀疏 gather成本；不把 element zeros＝byte savings。
3. 同量化 activation、scale 和原 rank/op order，证明跳零不会改变 canonical FP32 合同；与现有 grouped CPU/GPU Wdown、未裁剪路径对照。对 −0、NaN、Inf 及激活截幅边界专项测试。
4. 只有 CPU+N4 measured exposed Wdown≥足以满足全任务3%收益且可证明质量不劣时，实施 `ASTRAL_NEMO_WDOWN_ZERO_SKIP=0|shadow|exact`。否则结束该项，不引入新量化或格式。

## 11. BA-09：MTP、前缀续写、服务与跨模型回归

### 11.1 同权重 speculative 验收

N5 已有 native MTP、lookup、裁剪/完整三方向。本文增量是明确额外 GPU expert bytes、冷路由和事务状态：
- N0/N3 plain 作为 target canonical；lookup/自带 MTP top3/pruned/full 各自固定权重、temperature、sampler seed，保存 accepted span、rejected、verify width、draft H2D/CPU seconds、draft KV、target KV 和状态。
- 拒绝后恢复 GDP state、DSA KV/index/token position；不允许 speculative 状态留下无效 slot。每个提交 token 的 plain/verify token 比较；sampling 需与正确的算法参考分布或同引擎既定 deterministic contract 比较。
- 比较 per committed token 冷专家 bytes 与每次成功任务 wall；接受率提高但 H2D 和 VRAM 压力抵消，不部署。目标 head 不能用经验 margin 的近似 coarse vocabulary 当最终 verifier；[Basalt precision guide L31–41](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/docs/precision/mistral5.md#L31-L41) 240MiB 2bit coarse vocab 经验性 rank/margin，需严格 bound/full fallback 方可评估；不列为当前性能任务。

### 11.2 Qwen4 / Inkling 回归，而非重启已关闭优化

[#255](https://github.com/KurrynDev13/Basalt-Ada/pull/255) 的24GB SM89 all-expert resident graph32/lookup，structured889→1917t/s，但 unit694→696、story320→321；加宽耗32MiB+宽度8以上约9MiB/row，且 DFlash2 仍宽8。它不是95B/异构/原生 AR 的速度。此次不扩大 Qwen4 graph；将容量/width 边界作为 N5 fixture。[#349](https://github.com/KurrynDev13/Basalt-Ada/pull/349) 涉及其 loop virtual/physical 与 tail barrier/commit cap 修正，参考 [loop_adapter.cpp](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/qwen4exp/cli/loop_adapter.cpp#L342-L352) 及 [loop_ops.cu](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/qwen4exp/kernels/loop_ops.cu#L27-L40)，只增补相关负例（不认定本引擎有同 bug）。已存在的 6-loop Inkling 实验照原计划完成，不为 Basalt 重开实验。

服务端 N6 使用独立端口/模型 profile、同样 Chat Completions/Responses 能力与合法工具调用、真实 Pi/Codex xhigh 路径；在140K以上同一会话多轮前缀缓存命中、超长 prompt 明确处理、错误与取消必须正确传播。当前目标单会话，不默认增加多并发压力；单会话合格后才另立主+子代理容量任务。

---

## 12. 统一实验设计、收益计算与验收

### 12.1 全局基线（不得跨模型/硬件混比）

|层级|基线 A|对照|
|---|---|---|
|数学|llama.cpp / scalar FP64 数学 reference|FP32 canonical 与设备路径逐级核验|
|量化|同一 SHA 的 IQ3_XXS 3.0bpw|N0-b 外部同权重 Strata/antchonk/llama；Basalt 若支持同文件纳入|
|Astral 内部|N1/N2 每阶段最新通过合约的 commit|一个 feature flag 的 B，必要时 C；组合必须另测|
|任务|同 tokenizer/chat template/context，xhigh，同任务、seed、工具语义、timeout|AB/BA 或 ABBA；固定 GPU 与 CPU 资源、重复数|
|非等价外部|MXFP4 pack、2.75/3.25 量化、4060Ti/5090、PCIe4|只作正对照与趋势，不是本地提升分母|

### 12.2 测量矩阵

|矩阵|必测范围|记录|
|---|---|---|
|A/A 噪声|同 binary/同 flags，冷/热分开，至少6对 ABBA类顺序|时钟频率、温度、功耗、p50/p90/p95，非干预采集|
|Prefill|8K、32K、64K、130,944、204,800；同 prefix 续64–4096|TTFT、tok/s、GPU critical、CPU overlap、未覆盖 DMA、GDP、MMQ rows|
|Decode|以上长短 ctx，plain 与同 native MTP；至少256 token，再真实任务|ms/committed token，P95 pause，accept distribution，bytes/token|
|Nemo 路由|固定/free，同模型的随机/真实热度 holdout、CPU/GPU hit/miss|route ids/ranks、各dtype/shape、resident bytes、byte hit、exposed time|
|显存压力|200K+draft，工作区、同一 session 切换、prefix restore、取消|peak allocated/reserved/NVML、pinned RSS、eviction/reload、错误率|
|数值|各 dtype 尺寸、尾行、chunk parity、exact/quality path 分开|ULP/max abs/rel、KL、top1，intermediate & state hashes、token parity|
|任务质量|现有 N0-c 冻结题集：编程、长文检索、工具、JSON、精确 ID 和多轮|每题 pass/fail/timeout/非法工具，秒/成功，paired CI|
|鲁棒性|长时间运行、重复工具请求、异常/取消、多段 prefill、边界长度|状态机 invariant、拒绝语义、日志、不泄漏旧 session|

正式性能 benchmark 不带 profiler；用独立相同 workload 的 profiler 或 event trace 归因。若 ncu 因驱动 RmProfilingAdminOnly 无权限，使用已有非侵入式 CUDA event/Nsight Systems 能力，不擅自改驱动或锁频。每项 A/B 的确切 binary、模型 hash、config、prompt digest、seed、时间、GPU/CPU 数据及结果存盘。若不同版本 token 数不同，报告 end-to-end 成功成本，不能只比单步时间。

### 12.3 条件收益表（D 级示例，不是实测）

|工作包|保守假设|中性假设|乐观假设|说明|
|---|---:|---:|---:|---|
|BA-01 MMQ|prefill −6.7%|−17.5%|−33.3%|f=20/35/50%，speed=1.5/2/3；需实测 critical path|
|BA-02 GDP|prefill −2.2%|−7.3%|−14.6%|f=3/10/20%，局部3.67×是外部4060Ti|
|BA-03 split|接近0|exposed wait −0.2～0.5ms/轮|减少1pp串行H2D上界约0.79ms/轮|不是总轮收益；与 CPU 与 DMA 争用相关|
|BA-06 workspace|0|避免额外重载/启用 scan|释放约62MiB 对应约28专家|收益计入 BA-02/03，不相加|
|BA-07 attention|−0.9%|−1.8%|−3.6%|f=5/10/20%，局部−18.1%|
|BA-04/05|0|0|0|正确性和稳定性，不以 tok/s 为目的|

总时间 T,独立不重叠组件比例 f，局部提速 s：T_new/T=1−f+f/s。真实系统部分重叠，必须由实际 critical path 重新计算；注意 BA-01/02/03 overlap、workspace 对热池的反馈避免相加。TTFT 与 decode 的占比按真实任务，而非预设。不要使用 5090 333t/s 等异架构/量化 headline 定目标。

### 12.4 质量第一的共同门

1. **G0 资源/版本**：固定代码、模型、数据及资源，N0 重新验证本机 CPU/PCIe/RAM。任何未匹配基线，不得出性能结论。
2. **G1 数学**：所有 canonical exact 路径按现有 contract 通过；近似路径须明确数学差异，不用“同模型”伪装无损。
3. **G2 状态正确性**：无错误 rank、stale epoch、NaN、非法 KV/state 提交、越界；在最坏排队/取消也成立。
4. **G3 质量**：采用现有 N0-c/N3 台账批准门槛，补齐 130K/200K、near-tail 精确 ID、真实 Agent 工具及编程。错误及超时一律计失败，不删困难题；paired bootstrap 95% CI 与历史质量门比较。额外新近似路径建议预先登记绝对非劣 margin ≤1pp（样本不足则延长，不宣布通过）、关键工具/ID 零新增失败；若现有合同更严，以更严者为准。
5. **G4 性能**：至少达到对应工作包的可预登记门槛，A/A 噪声不覆盖 A/B 改善，长短各档无实质回退，真实 task wall / success 不劣。对于独立 kernel 整体收益低于3%（且不是正确性或必要 enablement）不扩张。
6. **G5 资源/运行**：200K 不截断、不 OOM、不破坏状态；用同权重版本保留回滚，旧 Qwen4/Inkling tests 全通过；新实验不能视作生产批准。

---

## 13. 可直接派发的任务清单与执行窗口

以下窗口以硬件可用、现行任务完成为前提，不代表已批准运行。CPU 阶段可以并行、GPU 阶段严格串行，避免污染 benchmark。

|窗口|交付任务|依赖|退出条件|
|---|---|---|---|
|W0（CPU）|N0 基线证据、BA-04a dtype/bytes 双投影 oracle；BA-01a 覆盖表，BA-05 状态机；输出 fixed inputs|v3.1 计划|模型 hash、全部 fixture、无错误分流|
|W1（GPU 数学）|N1+BA-04：每 dtype/配对、固定和自由路由；GDP canonical state、DSA/index reference|W0|G1/G2，未过不做加速|
|W2（GPU kernel）|BA-01b/c：small/GEMV vs grouped MMQ，dtype/rows，IQ3_S 特别验证；BA-02b staged FP32|W1|每组合 correctness，临界 shapes/bytes，独立收益|
|W3（异构）|N2+BA-03 CPU replay 对照与在线 split、BA-05 event/cancel，N0 硬件测量回填|W1/W2|G2，短后缀/等待增量，固定 route parity|
|W4（长 ctx）|N3 BF16 baseline→FP8 KV；BA-01d、BA-02c/d、BA-06 borrowed 各自 A/B，130K/200K|W3|G1–G4，capacity 与真实长 ctx|
|W5（逼近上限）|N4 profile critical：BA-07 仅条件达标；BA-08 仅 CPU 零块预测达标|W4|超过噪声/≥3% 或 HOLD；不追加 low-bit|
|W6（MTP）|N5+BA-09：plain/lookup/pruned/full，接受长度、cold cost、commit、rollback|W4|同目标权重正确性、秒/成功与容量|
|W7（服务）|N6：Pi/Codex Chat/Responses，长历史、工具、cancellation、错误、压力；完整受控回归|W6|G0–G5；只形成部署建议|

建议工程交付路径（名称为提案，不是已有文件）：
```text
research/basalt_ada_95b/
  sources.lock.json                  # upstream/head/PR status/model SHA & license
  tensor_coverage.json               # up/down actual dtype, bytes, eligibility
  hardware_receipt.json              # CPU/ISA/PCIe/NUMA/clock
  fixtures/                          # canonical data and negative cases
  route_trace_schema.json            # owner/epoch/layer/position/rank/cost
  variants.toml                      # flags/allowed shapes/fallback
  results/{run_id}/                  # raw timing, logits, task receipts, logs
  ablation.md                        # A/A, A/B/A, failure & quality CI
  decision.md                        # KEEP/HOLD/NO_GO with evidence
```

建议实验报告每次只列可验证的事实：基线 commit 与实验 commit、模型 SHA、复现命令（以项目真实 CLI 为准）、固定输入 digest、flags、seed、完成数、错误/超时数、未覆盖等待、GPU/host peaks、质量 paired 结果、收益与置信区间、结论及回滚。不存在的代码/CLI 不预写成可执行命令；由执行 agent 先检查仓库实际接口，复用已有 runner。

## 14. 最终实施验收表

|ID|待验证项|状态|
|---|---|---|
|01|N0 本机 pinned H2D/CPU/争用重测|NOT_RUN|
|02|同 GSQ 3bpw GGUF/SHA 和真实 dtype 覆盖|NOT_RUN（静态覆盖已审计）|
|03|IQ1/2/3 与 IQ3_S 混合双投影 loader 正负例|NOT_RUN|
|04|CPU/GPU/transfer 三路径 fixed rank parity|NOT_RUN|
|05|自由路由/完整 logits 的参考对照|NOT_RUN|
|06|MMQ rows/shape/dtype coverage 与 scratch|NOT_RUN|
|07|MMQ cold 130/200K 真实收益|NOT_RUN|
|08|GDP FP32 canonical 全 pass/state 对照|NOT_RUN|
|09|GDP staged 对齐、tail、chunk parity|NOT_RUN|
|10|WY16 近似正确性和质量非劣|NOT_RUN|
|11|GDP dispatcher/FP32 fallback|NOT_RUN|
|12|CPU split static/shadow/adaptive holdout|NOT_RUN|
|13|130K/200K 短 suffix TTFT 与 p95|NOT_RUN|
|14|跨设备 slot epoch/timeout/cancel/late payload|NOT_RUN|
|15|memory canary/live-range/borrow/return|NOT_RUN|
|16|200K true peak、host RSS、热专家 reload|NOT_RUN|
|17|BF16→FP8 KV 先验质量|NOT_RUN|
|18|同 indices/KV native FP8 consumer A/B（条件）|NOT_RUN|
|19|Wdown zero-block bytes/成本（条件）|NOT_RUN|
|20|plain 与 lookup/pruned/full MTP 验证|NOT_RUN|
|21|MTP reject/cancel/restore 完整状态|NOT_RUN|
|22|长 context prefix chunk/recut/restore|NOT_RUN|
|23|编程、精确 ID、检索和工具 paired质量|NOT_RUN|
|24|真实 task wall/success，所有失败计入|NOT_RUN|
|25|Qwen4/Inkling 既有测试全量回归|NOT_RUN|
|26|同权重外部引擎基线与差异收据|NOT_RUN|
|27|Chat/Responses、Pi/Codex 真客户端验证|NOT_RUN|
|28|所有 flag 默认关闭及回滚，部署建议|NOT_RUN|

---

## 15. 许可证、来源和最终建议

Basalt-Ada 仓库主许可证为 MIT（[仓库](https://github.com/KurrynDev13/Basalt-Ada/tree/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f)），但派生的 Basalt、第三方 kernel、GGML quant 类型及每个 PR 作者的代码需要逐文件核对 notices 和兼容性，保留版权及许可。未合并草稿只作为算法/实验证据，禁止把未核实的整个子树直接复制到 Rust/CUDA 项目。优先在现有 Astral 模块接口独立实现，只复用明确可复用的小片段；代码层引用保留对应 commit/PR；模型权重许可另外核验。

**最终建议：优先保住 3.0bpw GSQ-RCO 的质量，以 BA-01 和 BA-02 解决 95B prefill 的计算问题，用 BA-03 解决 PCIe Gen3 和 Xeon 带来的异构瓶颈，并以 BA-04/05 为不可省略的正确性底线。** BA-06/07/08 依赖本机资源与热点，按原台账执行，不提前承诺收益。

本报告不包含任何已完成的新 GPU 实验，不主张立即替换 Qwen4、转换权重、改变生产驱动或部署 Basalt-Ada。真正成功的标准是：同等质量、完整130K～200K单会话、真实 Agent 成功时间下降，以及稳定的 CPU/GPU 异构执行；而不是在更短上下文或更低量化下获得漂亮的 tok/s。


