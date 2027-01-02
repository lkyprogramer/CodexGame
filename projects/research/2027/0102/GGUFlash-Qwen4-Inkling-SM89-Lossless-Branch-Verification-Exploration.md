# GGUFlash × Qwen4 / Inkling：RTX 4090 无损投机验证与分支树专项探索方案

**日期：2027-01-01｜版本：1.0｜性质：独立研究与执行合同，全部新增实验 NOT_RUN**

> **交接给后续 Agent：** 先核对固定源码、实验台账和资产指纹，按本文 Work Package 逐项执行。任何新增代码应在独立研究分支，默认关闭；遵循现有项目的 TDD、GPU 检查、实验记录和代码审阅流程。本文件不是上线授权，不修改当前生产模型、服务配置、正在执行的任务或既有台账结论。

## 0. 决策摘要

**结论：参考 GGUFlash 的正确性工程和 Inkling 分支树实现，不替换现有引擎，不重启已结案的宽 verify、多行专家及置信度截短实验。**

本次由三个 Astra 6.2 Max 子代理分别审计论文实验、量化/内核源码、状态回滚/采样/并发，与用户引擎及台账交叉核对。当前报告固定到 2027-01-01 的 GGUFlash v0.3.0（HEAD `f70c288460414031ca6624cabb54577111f6e48d`）、用户引擎 main `7e6a0ecfd467047bee36a5e39761ad42e181a201`，台账 4090-report `f8c5f3479e96fdee00cf5af91e028970e8213f35` / v3.0.563。未在用户 GPU 执行新实验，外部数据一律视为作者自报。

| 优先级 | 实验编号 | 真正值得做的事 | 与现有计划的关系 | 起步成本 |
|---|---|---|---|---|
| P0 | GF-01/02 | 将行宽不变性、状态事务、采样同轨/分布分别验收；定位合批末位差异 | 补强 Qwen4 已有 KV-3/M4 和 Inkling R7 正确性合同 | CPU fixture + 已有回放 |
| P0（Inkling） | GF-03 | 等行预算、保留原生 R3 的有限分支树：从现有草稿记录计算净接受收益 | **R7 已有树研究项，只补充 GGUFlash 参考实现与实验臂** | CPU 搜索和轨迹 |
| P1，条件触发 | GF-04 | 真正祖先感知的 KV/卷积/taps 提交及 GPU 原型 | 仅当 GF-03 显示足够净收益才进入 R7 GPU | 隔离 CUDA 工作 |
| P2，低优先级 | GF-05 | 同 ≤8 行预算内、实测成本驱动的主动少用行 | KV-3 已有概率排序及主会话加权；只看增量 | 离线，默认不排 GPU |
| P2，触发式 | GF-06 | Q8_0 同字节、同运算顺序 fragment 排列对照 | 已有 Tensor Core；避免重做专家布局 | 仅热点成立时 |
| 末端验收 | GF-07 | 真实客户端/真实任务、长期并发及回滚 | 原有质量和容量合同保持，未授权生产切换 | 独立验收窗口 |

**研究优先顺序:** GF-01 → GF-02、GF-03（可并行）→ GF-04（有条件）→ GF-07。GF-05、GF-06 不成为新的强制性能项目，不抢占当前 Inkling 前缀复用、Thinkingless 工具任务和 Qwen4 已排队验收。若无实际收益，保存负结论即可。

> 关键判断：GGUFlash 的“严格无损”主要指固定模型、固定量化、固定数值路径、固定硬件与随机种子后，启用投机所得 token ID 与它自身普通解码相同。它不证明 GGUF 量化无损，不证明切换引擎后输出不变，更不证明用户真实工具任务质量不变。

## 1. 环境、版本与基线

### 1.1 固定版本

| 对象 | 固定版本 | 用途 |
|---|---|---|
| [GGUFlash 论文 v1](https://arxiv.org/html/2612.48743v1) | 2612.48743，2026-12-30 | 系统机制与早期实验 |
| [GGUFlash 源码](https://github.com/chi2liu/gguflash/tree/f70c288460414031ca6624cabb54577111f6e48d) | f70c288，v0.3.0 | 新版 Qwen4、Inkling、tree/lanes 实现 |
| [用户引擎 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201) | 7e6a0ec | 源码对照；不等于已部署 |
| [用户台账](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger) | v3.0.563，f8c5f347 | 已测、否决、排程依据 |
| [R7 合同](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/06_loop_research.md#L70) | 固定台账 | Inkling 草稿与树验证原有研究范围 |

执行前重新记录 main/4090-report HEAD、候选/生产二进制 SHA256、模型每分片 SHA256、草稿及 selector SHA256、KV 类型、编译参数、驱动、GPU clocks/power/temperature、CUDA Graph 及 scheduler 配置。若代码新进展覆盖某项，按新证据更新实验登记并跳过重复工作。**不要将 7e6a0ec 写成线上版本。** 台账 v563 明确 5 个 PR 合入、13 个未采用，机器码不变、GPU 1083/1083、两组专家各四组 102/102、CI 通过，但没有部署。

### 1.2 用户实际约束

- NVIDIA RTX 4090 Ada SM89 24GB（设备实际容量以启动时 GPU 查询为准，历史约 24,564 MiB）；64GB 系统 RAM（约 62.5 GiB 可用），Xeon Silver 4216，PCIe 3.0×16，历史 pinned H2D 约 8.1 GB/s。
- Qwen4-35B-A3B 以现用 GSQ-RCO IQ3_S 混合专家权重、Swift attention overlay、FP8 QSA KV、GDN + HC + PLE、DFlash2/DSpark2 路径为重要基线；实际运行配置与草稿资产必须以指纹确认，不默认所有候选特征已部署。
- 主会话默认 xhigh；单路 200K 与主会话 + 两个子代理，特别是两个长会话的容量、首字等待、任务完成质量。不要把历史 high 任务结果当作 xhigh 成绩。
- 不设脱离实际容量的固定 4 GiB 空闲显存门。但必须遵守各候选预先规定的最低余量、无稳态驱逐及实际并发容量合同。
- 研究不依赖 H100/5090/Colab G4。只做 CPU 工作时不要启动生产 GPU；切换到指定 GPU 窗口才跑实验。

### 1.3 最新实验事实

| 项目 | 已有证据 | 对本计划的含义 |
|---|---|---|
| v563 PR #108、#100 | Q4_K 实验分别慢 0.8%、长 prompt 快 0.3% | 不重复写同类专家优化 |
| v562 Z10 | 保守超时计失败为 +2.7pp，95% CI [−0.1,+5.4]；每成功任务模型时间 53.8/41.2 s，墙钟 127.1/93.1 s | 尚未满足默认升级合同；不在本研究混换专家 |
| v560 Z10 近名 | off +17pp，思考时无差别；两会话 342,064 token 驻留，4310 MiB pool 两小时未完成 | 不牺牲真实质量换 token/s |
| v561 V 压缩 | 最小额外 KL 0.0065 / 0.0098，门 0.0016 | 已关闭，禁止为树临时压 KV |
| v551 M4c | 371/371 请求、478 工具调用正确、8/12 任务，要求 10/12 | 真实任务质量/格式仍是核心，不只服务正常 |
| v548 Inkling | 多行专家内核整轮收益上限 <3%，并排布局 1.000 | 已结案，不重开 |
| v547/v558 Inkling | 12 轮后续 TTFT 9.7→1.0 s；204800 上下文 19 轮一致 | 树必须保持现有前缀复用语义 |
| v546/v557 | Inkling 停止条件：前三步后模型耗时若仍 >Qwen4 的 2 倍且通过率不更高，仅作研究；外研材料没有单项能让约176s降到约77s | 不承诺树可跨过整题耗时差 |

来源：[CHANGELOG v563–v546](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L1-L135)。

## 2. GGUFlash 到底有什么技术创新

### 2.1 三类难题的统一处理

论文体系可分为四个功能层：

1. **GGUF load-time repack**：将已有块量化权重的码字/尺度等整理成适合 INT8 tensor core 的布局，运行时量化激活。依赖定点 tile 与固定规约顺序；不是权重零误差升级，也不保证不同引擎浮点运算相同。
2. **Row-invariant verification**：按 K 维分块并固定规约树、路由 tie break、expert 输出合并顺序。尽可能使单行与多行同一目标 token 的结果不随 row count 改变。
3. **Anchor-delayed, tape-and-fold**：最后一个已输出 token 尚未进入已提交状态；把 anchor 和候选一并 verify。若接受 a 个 draft，提交 a+1 行，拒绝后替代 token 成为下一轮 anchor。GDN 及卷积状态不能只回退 KV 指针，因此暂存更新再沿接受前缀提交。
4. **Position-keyed sampling**：直接用固定 seed 与绝对位置生成普通目标采样，再检查每一 draft 是否等于目标 draw；拒绝不消耗随后位置的 RNG 状态。相同路径下可作为逐 token 同轨测试。

新版又增加了按模型的 DFlash2 selector、草稿截短、CPU suffix lookup、有限树验证、多请求合批 lanes、paged/int8 KV、CUDA Graph 等。它并非独立创造上述每项机制；论文明确承认 recurrent rollback 来自 Splash 等前置工作。研究价值是集成与验证，而非把已存在的算法重新命名。

### 2.2 论文主表与新版要分开

论文表 3：H100 80GB CUDA13.0；2,048 ctx；80 个 MT-Bench/HumanEval/GSM8K prompt，各 3 次新引擎运行，greedy 256 token，计 255 个 decode token，排除 prefill，使用固定 GGUF、相同 DFlash(2) checkpoint。6.21× 峰值是 Qwen3-8B HumanEval 相对无草稿 llama.cpp（1481 vs238.5 tok/s），相对有草稿 1.85×。

| 论文模型 | 任务（chat/code/math） | llama.cpp + 同草稿 tok/s | GGUFlash spec tok/s | 同草稿对比 |
|---|---|---|---|---|
| Qwen3-8B Q4_K_M | 三类 | 429 /802 /640 | 805 /1481 /977 | 1.88 /1.85 /1.53× |
| Qwen3.8-27B UD-Q4_K_M | 三类 | 230 /250 /296 | 312 /349 /383 | 1.36 /1.40 /1.29× |
| Qwen3.6-35B-A3B UD-Q4_K_M | 三类 | 434 /487 /506 | 718 /814 /869 | 1.65 /1.67 /1.72× |

新版 v0.3.0 的 [performance.md](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/performance.md#L9-L67) 同样是 H100/2K/256 token/greedy/不含 prefill，测 Qwen4 和 Inkling 的模型资产为 Unsloth UD-Q4_K_M，llama.cpp@20dfac5：

| 模型/任务 | llama.cpp plain | llama.cpp spec | GGU plain | GGU spec | GGU / ll.+spec |
|---|---:|---:|---:|---:|---:|
| Qwen4 MT |169.0|208|235.4|439.3|2.11×|
| Qwen4 HE |168.6|269|234.6|623.6|2.32×|
| Qwen4 GSM |169.2|300|236.2|607.3|2.02×|
| Inkling MT |128.9|198|182.0|448.8|2.27×|
| Inkling HE |128.7|230|181.3|537.4|2.34×|
| Inkling GSM |127.6|235|183.4|542.6|2.31×|

新版 Qwen4 每轮提交 token 2.70/4.09/4.01；Inkling 3.57/4.38/4.54。不能把单轮贡献、均值 tok/s、均值 speedup 互相当作相同统计量。新版 Qwen4 30K prefill 自报 5.288K tok/s；Inkling 0.985K tok/s，未证明 200K 真实冷启动或工具往返效率。

论文 27B 的 4 路 speculative lanes 胜普通 batch、6 路反而可能不胜。作者新版 Qwen4 lanes 1/2/4/8 为 437/647/805/986 aggregate tok/s（60 prompt、单遍、2K 级协议）；每路均摊 437/323.5/201.25/123.25，非逐用户 SLA。这是并发规模提升而非每个用户变快。不能将 986 tok/s 当 4090 单用户速度或直接当作两长会话容量证据。

### 2.3 为什么不能按显存/带宽比例粗算 4090 成绩

| 约束 | GGUFlash | 用户 |
|---|---|---|
| 测试硬件 | H100 80GB，Hopper；部分 A100/RTX PRO6000 | Ada SM89 24GB |
| tensor core | INT8 mma 可跨代；Hopper WGMMA 等专用路径 | SM89 不支持 Hopper WGMMA，必须走不同实现 |
| Qwen4 PLE | host-mapped / HBM 两种；H100 默认 all-HBM | CPU PLE、不同 PCIe/CPU 路径 |
| 权重 | UD-Q4_K_M 论文后支持 | GSQ-RCO 混合 IQ3_S 及独立覆盖文件 |
| 上下文 | decode 表 2K | 129K、200K、主＋子代理 |
| 采样 | greedy 为主，同引擎位置目标抽样 | xhigh、实际采样和纠正/工具语义 |

[Makefile](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/Makefile) 的 sm90a 专用路径与 sm89 编译支持需区分。官方 [validate](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/validate.md) L4 SM89 只启动和检查依赖，未跑模型；没有作者公开的 SM89 Qwen4 对照结果。当前只可以建立分解成本上界，不给出未经实测的 4090 tok/s 承诺。

### 2.4 运行与许可证

[GGUFlash LICENSE](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/LICENSE) Apache-2.0；[论文](https://arxiv.org/abs/2612.48743) CC BY 4.0；[THIRD_PARTY_NOTICES](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/THIRD_PARTY_NOTICES) 包含 ggml/llama.cpp MIT 等来源。允许在遵守许可证及通知义务的前提下借鉴；权重、草稿、训练数据的许可证分别核验。用户引擎优先独立实现小 fixture，不把外部 engine 作为运行时依赖。GGUFlash 服务公开接口主要为 Chat Completions/Completions（[API](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/api.md)），没有证明支持用户现有 Codex Responses 契约；更换服务会带来额外兼容改造。

## 3. 显存与模型资产：为何整套迁移不成立

### 3.1 Qwen4 权重不兼容和装载成本是硬边界

上游 [models.md 显存表](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/models.md#L41-L67) 2K ctx：

| 模型 | plain GiB | spec GiB | 对 4090 的结论 |
|---|---:|---:|---|
| Qwen4 all-HBM PLE |39.1|39.6|不可直接运行|
| Qwen4 host-mapped PLE |28.4|28.9|24GiB 下仅 spec 已缺 4.9 GiB，远未计更长 context|
| Inkling UD-Q4_K_M |17.5|18.2|只说明短 context 的独立正对照有可能|

通用 GGUF repack 能将某些 IQ3 类型转到 Q6_K 的能力与 **Qwen4 具体 routed experts 加载路径**不是一回事。[repack_exps](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/qwen4exp/model.cuh#L107-L121) 白名单类型 8、12、13、14、23（Q8_0/Q4_K/Q5_K/Q6_K/IQ4_XS），IQ3_S（21）被拒绝。[40 层 gate/up/down 装载](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/qwen4exp/model.cuh#L262-L269) 直接经该路径。不要把 DeepSeek 的 16 格 QMat 支持当作 Qwen4 专家兼容证明。

仅权重格式展开，也会损失 3-bit 级压缩的容量优势。用户现用专家约12.219GiB，Z10 约14.209GiB（+1.99GiB）；不能假设 lane-aligned INT8 预排免费，不保留多份设备权重。若提议转换，需要独立权重格式/质量研究；本文不涉及。

### 3.2 Inkling 分支树与 KV 容量的区别

上游 native R3：24 物理层 = 6 prelude + 12 core ×3 +6 coda =48 visits。源码 [dims](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/dims.cuh#L2-L15)、[KV alloc](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/model.cuh#L193-L209)。

对于源码的全 visit、全 context FP16 方式，仅 K/V payload 按 48 visits、8 KV heads、head dim128、2个张量、2B/element：
    
    bytes_per_token = 48 × 2 × 8 × 128 × 2 = 196608 B = 192 KiB
    204800 tokens × 192 KiB = 37.5 GiB

即使 int8 KV 文档口径 99,840B/token，204800 也约19.04GiB（不含权重、元数据之外的工作区等）。**这不是用户现有 engine SWA/全局分配方式的实际显存估计**，不能套用至本地；paged/按需分配也须实测实际峰值。上游 CLI 树路径要求非 Q8 KV，[use_tree 条件](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop.cu#L272-L289)，而不是树对低位 KV 已经等价支持。迁移只能抽取祖先索引、接受路径与参考算法，保留用户原来的 per-visit cache/精度管理。

## 4. 正确性：把“无损”拆成五个独立证据

### 4.1 外部实际质量

论文报告 5040 greedy pairs（H100 2160，A100 720，PRO6000 2160）与 360 stochastic pairs（H100，temp=0.7/top-p=.95，seed=3/5/7/11，前64候选）逐 token 匹配；适用固定 checkpoint、硬件、prefill 路径、KV 精度和 seed。质量表 greedy thinking off：

| 模型 | GSM8K llama.cpp | GGU plain/spec | HumanEval llama.cpp | GGU plain/spec |
|---|---:|---:|---:|---:|
| Qwen3-8B |1232/1319|1236/1319|139/164|139/164|
| Qwen3.8-27B |358/400|356/400|153/164|152/164|
| Qwen3.6-35B-A3B |365/400|371/400|153/164|152/164|

每个引擎内部普通/投机相同，跨引擎不必相同。新版 [validate.md](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/validate.md#L35-L50) 记载统一 FMA 后 27B 新旧 greedy 整个256-token回答只有5/30相同；teacher-forced top1 1684/1686→1681/1686；新版内 spec==plain 全过。说明微小算术差异可通过自回归放大，但不能将 25/30 不同输出当作 83% 质量下降。chunked/非chunked prefill、serve/CLI 末 token 运算路径、FP16/Q8 KV 也有类似边界。

### 4.2 五种合同与接受门

| 合同 | 对照 | 判定规则 |
|---|---|---|
| Q-NUM | 相同状态、相同 token 输入，1 行 vs 不同 packed row/slot | 对标逐层 bitwise；若发现基线差异，记录首差算子、max ULP/abs、margin、KL 和 top1；新路径不能扩大现状，不可借故将已知差异宣布为无损 |
| Q-TXN | 逐行 serial anchor→接受链 vs verify→commit→settle→下轮 | 逻辑可见状态、committed pos、每层 KV/index/conv/GDN/taps、下一轮 logits；reject slot 不得影响后续 |
| Q-PATH | 固定 target sampler 与 seed/position 的 test-only 同轨 plain/spec | 完整 token ID 序列一致，不能因拒绝、batch slot、EOS、停放或 prefix re-cut 改变 |
| Q-DIST | 现有校正采样 plain 与 spec 输出分布 | 解析小词表精确枚举 p/q 与残差，不能把同 seed 不同文本误判为错误；真实样本统计为补充，不用“未拒绝假设”证明无偏 |
| Q-TASK | 现生产参考 vs 候选，在相同权重/模板/seed policy 的工具任务 | 分别统计 xhigh/其他 effort；目标输出和精确工具协议先过，再验收真实通过率、耗时、长上下文和并发容量 |

**不能把上游 sampler 整套搬来。** 上游 [sampling.cuh](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/ops/sampling.cuh#L19-L79) top_k=0 实际仍约束到64候选，>64也截64，FP32/24bit uniform；本地 [sampling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/sampling.rs#L287-L338) 保持已有候选范围、溢出回读等逻辑，seed/position 的 SplitMix64 使用不同 salt 生成 accept/draft stream、f64 53-bit uniform。用户的校正采样通过接受概率、剩余分布纠正目标分布，和上游的 target-first matching 不要求逐 seed 相同。两者都可以数学正确，但生产换 sampler 会改变结果和接受率，本文不允许。

### 4.3 用户已有正确性措施与缺口

- [lazy.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L7-L36) 已保留已提交状态，接受更新合入下一次 verify；[settle / settle_slots](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L279-L309) 在其它状态消费者前设屏障，[commit_share](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L504-L518) 显式 anchor+accepted；GGUFlash 独立 fold 是参考实现，不是缺失功能。
- [v499 KV-3 回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_kv3_20261222/README.md#L7-L12) 单会话102/102相同，但合批末位差异，208题单独183/208 vs合批181/208，最终结合其它草稿改造183/208。不能由此确认质量显著下降，也不能说所有合批已逐位一致。
- 因而优先补充**差分定位测试**，而非擅自改变累加精度或重新实现整个状态管理系统。

## 5. Inkling R7：有限树是最重要参考

### 5.1 不是降低循环次数

Qwen4 新版实际入口仍使用 lookup 或置信截短的单链：[qwen4exp.cu](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/qwen4exp.cu#L281-L331) 读回 DB_step、普通 graph 验证，再逐序接受。不能将项目新闻中泛称 tree、zero-copy 的全部创新归到所有 Qwen4 跑分上。

Inkling 的 [draft selector](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/dflash2.cuh#L113-L176) 确实实现条件候选 top-16，best-first 以分支概率扩展，在 tau/最多8行约束下产生短路径树；[祖先和卷积索引](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/dflash2.cuh#L210-L230)；[tree 验证及提交](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop.cu#L311-L389) 沿实际接受的 parent 关系 gather 每 visit 的 KV、taps、conv。纯链有退化 fast path。非 Q8 KV、正 tau、selector 等实际分支条件要保留在外部参考记录中。

**不新立 R7，也不改变原生 3-pass target。** 用户台账 R7 已明确 tree 节点、祖先可见性、四 tap 卷积按 parent、接受路径按逻辑时间提交、chain 退化和完整采样分布验证，来自既有 mlx-serve 等研究。本次只补充一个 NVIDIA CUDA 的真实分支参考实现与可复验的等预算对照。既有 C32 两遍替代三遍失败、R17 跨遍复制失败、早停/跨遍共享均与本研究机制不同；不重新打开它们。

### 5.2 最小数据结构和状态不变量（研究规格）

- 节点 root 是已输出但未 ingest 的 anchor，root parent=-1、depth=0；所有 draft 节点存在唯一 parent，逻辑 token pos = anchor_pos + depth。
- 合法树须按拓扑顺序；兄弟分支可以同 pos，但不能使用相同可写临时 KV slot；不能仅以 absolute position 写入共享历史区域。
- 每个 query 只见已提交 prefix 与自身祖先（含自身，遵守模型原有 SWA / 全局边界），不得见兄弟、后代或其它 session。
- 对任何 node 取当前 visit 的四 tap conv：沿 parent 回溯，缺少的 tap 从已提交历史尾部补齐；禁止拿相邻物理 row、其它 visit 或后来被拒绝 branch。
- 输出路径从 root 开始，每步按目标验证结果选择匹配子节点；若不匹配，则输出目标替代 token 作为下一 anchor。所有路径提交以逻辑顺序写回；替代 token 尚未 ingest。EOS/stop/max_output 在有效输出边界截断，不能多 fold。
- 保留原生 6+36+6=48 visits、每 visit 的 KV/conv、block attention residual、loop message controller、taps/输出 softcap 等原始权重/算术顺序。不同 visit 的同一物理层权重可以共享，但其状态不得互相覆盖。

例：anchor A，候选 B→C→D、B→X→Y。目标先产生 B 再 X，则第二条分支继续，只能提交 A,B,X 的相应已验证输入。D/C/Y 未接受的临时状态不得出现在下轮或快照。必须覆盖“命中非第一候选分支”和“接受兄弟位置但不混用其 KV”这两种关键反例。

### 5.3 等预算性能模型

设一次 round 的可见提交 token 数 N = accepted+1。整轮真实壁钟 `T_round` 包含 builder/draft、verify、selector、同步、commit/回滚、taps、D2H/H2D，重叠部分只计一次。主指标：

    Effective throughput = sum(N) / sum(T_round)
    Speedup_tree = (N_tree / N_chain) × (T_chain / T_tree)

树新增多个同深位置的备选，会增加次优候选被接受的概率，同时缩短原长链可覆盖的最大深度。若 N_chain=3.5、T_chain=10ms；树耗时11ms，要求 1.05×，则 N_tree ≥4.0425（约+15.5%）。这是**纯假设示例**，不是 Inkling 实测；最终使用同一个 trace 的实际 joint distribution 和真实计时，不用均值相除代替全任务时间。

CPU oracle 分两级：
- 乐观上界：固定真实 target continuation，从当前可产生的候选、同一 tap 及同一 draft 模型计算每个树的最大可命中前缀，计入预算；严禁以未来真实 token 构造候选树。用 oracle 仅估潜力。
- 真实 builder replay：同一请求输入只使用当时能读取的 top-k/selector、历史/状态，固定 tau、预算、seed policy；验证分支缩短主链后的净贡献，分开 lookup hit/miss、结构化编辑、数学、开放思考及工具 JSON。固定 w=1/4/8 做主要对照，不新增 >8 主路径。

## 6. Qwen4 multi-session：只保留成本驱动细差

上游 [lanes.cuh](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/engine/lanes.cuh#L138-L173)、[lanes_serve.cuh](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/engine/lanes_serve.cuh#L108-L150) 每 active lane 一 anchor，其余按 q_i^j 排列，遍历总行数找期望 token/成本最大者；q 使用 0.85×旧值+0.15×本轮比例，成本表是 H100。接受数据存在删失：未分配或被前缀拒绝后不再观察的行不能当作已观测失败/成功；也不能对新调度用同一份被旧策略删失的日志做无偏宣传。

本地 [turns.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/turns.rs#L297-L318) 已有 q^k 概率排序且主交互流加权×2；[lookup 与合并草稿](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/turns.rs#L490-L526) 已有。上游 admission 会让运行 lanes 等新请求 prefill，[lanes_serve L170–186](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/engine/lanes_serve.cuh#L170-L186)；并会对未分到额外行的 neural lane 仍调用 block draft。可学习成本分解，不能将其行为直接当作本地先进调度。

### 6.1 本机证据优先

[v499 回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_kv3_20261222/README.md) 的 1–8 行 verify 为 4.40、5.38、6.11、6.48、6.85、7.27、7.64、8.02ms。另有 v494 不同测法的 8 行单路约 8.10ms / 两路各4行8.52ms；新实验须固定同一条件，不混用两个表。

| v499 主会话旁后台路数 | 主会话 tok/s | 主会话相对独立 | 后台 tok/s |
|---|---:|---:|---|
| 0 |247|1.00|—|
| 1 |224|0.91|247|
| 2 |200|0.81|216+212|
| 3 |202|0.82|169+168+165|

来自特定历史测试，不保证当前版本或真实 xhigh 的绝对速度。实际部分重合回放两路1.108×、四路1.305×，未达到原计划1.2/1.4。9–16 行即使双 stream 后 9/12/16 行由22.8/23.6/24.8变为9.64/11.29/12.61ms，真实接受率模型四路仍0.753 vs0.765 tok/ms，所以宽行路径关闭。**截断 τ=.35 已有**：[Q4-17T](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L1746-L1755) 每 token −10–25%且逐 token 相同；v499 其它截断回归模型额外收益最多0.4%。

### 6.2 只允许一个窄假设

固定当前用户主流优先、会话池及候选分配方式，额外加入 `total_rows` 主动少用的离线决策，使目标函数约为

    J(m) = (mandatory_anchors + expected accepted draft tokens) / measured_cycle_ms(m, active_lanes, context, expert_union)
    m ≤ 8; exactly one anchor per scheduled session
    constrain(main_service_delay, oldest_child_age, capacity, cancel/stop)

真实质量与工具正确性不作交换。所有 cost 按实际 SM89 trace 拟合，手头不足直接保持现基线；不能用 H100 硬编码表。由于 v499 负结果强，GF-05 若无≥3%真实任务模型耗时的合理上界就结束，**不增加 GPU 项**。即便吞吐升高，只要主流延迟或子代理饥饿恶化，拒绝。

## 7. INT8 权重预排：有限微基准，不开新量化项目

上游 [gguf.cuh L131–163](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/engine/gguf.cuh#L131-L163) 做 lane-aligned repack。本地 [gemv/items.cuh](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/items.cuh#L90-L132) 已有 m16n8k32 小 M Q8 算子；[launch.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/launch.rs#L425-L470) 有 expert 分组与固定顺序合并。Routed IQ3_S 直接重排为另一精度并不满足“同字节同算术”条件。

唯一研究假设是：某个稳定真实热点的 Q8_0 单片权重 load order/fragment 排列，可在不增加常驻字节、不改变 activation quant、scale、dot reduction 和输出累计时减少内存访问。只在同形状、同 L2 冷暖条件、同字节，分别 plain/verify 1/4/8，多会话真实布局，计入 load/repack 工作区与 capture 成本。

Amdahl 上界：片段占完整 round 比例 f、片段速度提升 s，则整轮上界 `1/(1-f+f/s)`。例如 f=8%、s=1.25，则整轮仅1.0163×。没有 ≥3%整轮可得上界、不允许写新 GPU 内核，不改任何 IQ3_S 专家或 KV 精度。若相同位输出门无法通过，也不继续。已关闭的 Q4_K #100/#108、Inkling 并排重排不重做。历史已存在 Q8 warp rows 的 Q4-17V v264（约−3% per-token，逐位一致），首先审查现配置和实现；不把已有收益再当新增。

## 8. 实施设计与实验目录

按用户仓库习惯，实际执行时在隔离分支内建立独立研究目录，不在生产目录执行：

    CodexGame/ledger/tools/gguflash/       # 拟议新目录，需与现有任务命名冲突检查
      README.md                           # 版本、命令、环境、冻结门和每项结果
      manifest.json                       # SHA/配置/trace schema/seed/data split
      fixtures/                           # 无敏感内容的合成 fixture
      replay_tree.py                      # CPU tree / chain 同预算回放
      replay_lanes.py                     # 可选 CPU 同≤8行 cost replay
      compare.py                          # 比较 token、状态指纹及质量结果
      results/<date>/<run-id>/             # 仅脱敏指标、回执、STATUS
    engine/...                            # 准确位于下方现有模块；新增位置拟议，开工核对

接口合同（规格而非已实现代码）：
- `RoundFixture`: request_id、session generation、anchor_pos、committed_pos、token ids或合成token、tree nodes、row_map、seed、sampling、model/draft/selector SHA、native loop count、prefill chunks、KV dtype、graph bucket、forced_accept_path、expected output/state digest。
- `TreeNode`: immutable node_id / parent_id / depth / token_id / probability evidence / scratch row / logical position。
- `RoundEvidence`: valid state digest by visit/layer、next logits summary、first differing stage、route/top-k ties、accepted path、committed tokens、phase timings、peak VRAM、GPU config、failure status。
- `ReplayResult`: train/holdout partition、per class/length round count、oracle vs causal builder、valid commitments、wall cost model provenance、CI、decision。
- 真实日志只在用户允许的本机安全目录，不提交 prompt/敏感 token/工具参数/完整 hidden states 到 public repo；共享结果用哈希、合成 fixture、聚合指标。限制 debug buffer；只采样首差和固定小窗口。

拟议测试开关均 default off：`GGUF_AUDIT_ROW_PARITY`、`GGUF_AUDIT_TARGET_MATCH`、`INK_R7_TREE_SHADOW`、`INK_R7_TREE_VERIFY_EXPERIMENT`、`Q4_ROW_COST_SHADOW`、`Q8_LAYOUT_AB_EXPERIMENT`。这些是文档提出的研究命名，不是当前引擎已支持的环境变量；实现前确认现有旗标命名，不污染生产配置。每个开关独立 A/B，禁用即恢复既有路径，不要求改模型 GGUF，不增加常驻目标权重副本。

## 9. 工作包：按阶段验收

### GF-01｜冻结基线与复现实验工装（P0，NOT_RUN）
**文件/入口：** 拟新增 manifest/fixtures/compare；只读现有 R7、v499、M4c、v563 回执、engine main 和 Inkling 分支/资产。
**输出：** 可重放的 RoundFixture、各臂 identity、序列化 round 数据及预注册验收表。

- [ ] 01.1 读取最新 HEAD 并与固定 SHA 对比，检查 R7/T43、Q4-17T/V、KV-3、v548、v561–563 是否另有新实验；已实现或结案的标注明确不重跑。
- [ ] 01.2 对几种 production/candidate 资产记录指纹，独立保留 Qwen4 current 和 Z10、Inkling native R3 和 Thinkingless（如后续研究需要，单列）。禁止混权作为同算法性能比较。
- [ ] 01.3 写 fixture parser 测试：漏掉 seed、loop、weights SHA、KV dtype、chunk boundary 任一项拒绝；错误 row-map/session ID 拒绝；随机种子固定、可复现。
- [ ] 01.4 生成合成短序列与历史 round trace 列表，按 task/document 切分，不将同任务切片交叉训练/留出；记录缺少候选概率/状态/时间字段时只能得上界。
- [ ] 01.5 保留现有已验证命令，按当前仓库文档运行 CPU test/fmt/clippy（如适用）；不立刻开 GPU；确认 manifest 与计划门，在读实验结果前冻结。
- [ ] 01.6 输出 `STATUS_GF01.md` 与 sha256；该工作包只需证明工装可用，未测 GPU 必须 NOT_RUN。

### GF-02｜Qwen4 严格无损差分（P0，NOT_RUN）
**入口：** crates/api/src/qwen4engine/sampling.rs；crates/model/src/qwen4/session/lazy.rs / launch.rs；现有 packing/采样/rollback tests。拟在相邻测试模块增加独立 oracle 与 fixture runner，不替换生产。
**输入：** GF-01 固定 RoundFixture。
**输出：** `RoundEvidence`，首次差异归因与修补建议。

- [ ] 02.1 构造可穷举词表 V≤4 测试，含零概率、p=q、q 为 delta、p<q、p>q、拒绝后 residual 无质量点/全接受；精确计算输出分布等于目标 p，覆盖现有 draw_tests 不重复已有 case。
- [ ] 02.2 写 test-only target-match oracle：生产 sampler 同样的截词、温度、精度、tie 和 seed position；先 draw target，只有相等才接受。固定 seed 和完整状态保证 plain/spec token-by-token 一致。禁止直接采用上游固定64候选 sampler。
- [ ] 02.3 用全词表或原生产候选恢复逻辑，构造 top_k=0/64/65、top-p 边界、近似 tie、NaN/Inf 负控，验证不会偷偷截64。
- [ ] 02.4 用 serial anchor + accepted path 作为状态参考，宽度1/2/4/8、自然与强制全拒/部分拒/全收、换 slot/组成2/3/4路，比较 committed position、KV/QSA index、GDN/PLE/HC/taps 和下一步 logits。
- [ ] 02.5 对合批末位差异只读定位：固定候选、输入、位置、种子，区分 router tie/专家累计、矩阵 tile、attention/split-K、GDN contraction、host/Python roundtrip、memcmp padding；只有首差可定位且重复可证才提最小修补。
- [ ] 02.6 长前缀/停放迁移/取消/EOS/max_tokens 测下一轮、前缀命中与冷 replay。分块边界使用原 policy；不同 chunk 算术可能已不同，需要按固定 chunk 对照及另立 re-cut 诊断。
- [ ] 02.7 先跑 CPU，其后在现有允许 GPU 窗口的小范围只读回放；按 Q-NUM/TXN/PATH/DIST 四个独立合同输出 PASS/FAIL/KNOWN_BASELINE_DIFF/NOT_RUN。保留原结果，不以容差放宽掩盖新增错误。
- [ ] 02.8 无证据不改內核，若修补只改首差算子，新增独立 PR、自检/CI、与原 102 请求对照；不得改变原权重/采样质量与状态可见性。

### GF-03｜R7 等预算树 CPU 筛选（P0，NOT_RUN）
**入口：** R7 既有 DSpark T21、DFlash2 T43、相关 saved taps/草稿回放。评估脚本独立，不升级模型或改变 loop。
**输出：** 两级上界及因果 replay 窗口 `ReplayResult`。

- [ ] 03.1 审查 R7 最新状态，与源 [dflash2.cuh](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/dflash2.cuh#L113-L230) 比较 top-16 模型输出/softcap/selector/target taps、合法位置和 tau 口径；缺少实际 top-2/16 记录不得伪造 full candidate trace。
- [ ] 03.2 写纯 CPU TreeNode 验证器：node 父索引有效、拓扑必然、兄弟同 depth、祖先 causal mask；加入循环 parent、越槽、跨 session、重复 token 负例。
- [ ] 03.3 设计同预算 B=1/4/8 四臂：A 当前最佳原生 DSpark 或 DFlash2+lookup（如实冻结）；B 同一草稿直链；C 同草稿 Top2 分支，固定实际 Builder；D top-16 best-first 在相同最大 row 数内，自适应 tau 按验证集冻结。任何模型/draft 不同的对比另表，不算 tree 因果增益。
- [ ] 03.4 构造 synthetic known-path test：T=4/8、无分支匹配、全部首选命中、第二候选连续命中、分支中间拒绝、EOS/stop。确保根与 bonus token 计数一致；输出 `accepted+1`（合法 EOS截断例外）。
- [ ] 03.5 用现有完整目标 continuation 做合法候选的 oracle 命中上界，计算实际 builder 的同路命中概率与缩短深链损失；区分 lookup 和 neural 候选，不把理想 tree 当实测。
- [ ] 03.6 针对代码、math、长思考、工具输出、prompt copy/edit 逐类列 paired round 收益，每个长度 bucket 记录覆盖样本及删失；实际 cost 计入 builder/taps/rollback，保守计算整轮收益。
- [ ] 03.7 预注册留出门：仅当相较当前最好草稿同模型配置估计 full-round 净吞吐提升 ≥5%，且按任务 block bootstrap 95% CI 下界 >0、主要类无明显回退，才允许 GF-04；若只有上界/置信度结果，标为 NEED_TRACE，不进入 GPU。
- [ ] 03.8 交付 R7 的补充子项报告，不能更改 C32/R17 或历史决策；若低于门，关闭 GGUFlash 分支增量，不拖延主排程。

### GF-04｜R7 祖先感知最小 GPU 树（P1，条件 NOT_RUN）
**前置：** GF-03 真正通过；只使用 native R3 target、现资产和 KV 类型；SWA/全局 per-visit 缓存保持。现有 `visits.rs`、state、draft/verify 模块以执行时实际文件路径为准，不把上游 FP16 全历史 layout 复制。
**输出：** 可独立关停的 tree verify 测试原型，挂接现有有效缓存路径而非新后端。

- [ ] 04.1 先在 CPU/参考串行实现祖先 mask、4-tap parent walk 与已提交尾部衔接测试。验证单链完全退化、兄弟读不到相互 state、不同 visit 对同 token 独立。
- [ ] 04.2 定义 scratch transaction row_map，暂存 K/V/conv/taps，正式 prefix 存储保持不变；严格校验 generation/position/parent/epoch 与 buffer 生命周期。注入 stale handle、错误 generation、异常提前结束，安全丢弃临时状态。
- [ ] 04.3 实现最多8行且只支持单流的最小树（先两分支）；保持既有 target 精度、原生 loop 和固定累加路径；不得为树修改 KV dtype 或分配每 visit 全长度 FP16 缓存。
- [ ] 04.4 提交路径测试：全拒、部分接受、全收、非首分支深链、同 token 多路径、EOS/stop、max_tokens=1/2/7；逐行串行 native R3 参考比对 KV/conv/HC/loop block 消息/taps 和下一 anchor，拒绝后的 scratch 不得被 cache/prefix snapshot 看见。
- [ ] 04.5 测短 512/2K/8K，width1/4/8；SWA window 1023/1024/1025，chunk/replay/跨回绕的 conv source 变换；先不做 200K，不做 lanes 树。
- [ ] 04.6 相同 prompt/seed/权重/draft，ABBA warm/cold 独立运行，对比真实 all-phase round time、accepted tokens、expert union、峰值显存，不把 kernel replay 时间当 E2E。
- [ ] 04.7 树原型必须 Q-NUM/TXN/PATH/DIST 全过；无量化或算法变化时 deterministic 同轨 100% token IDs。整轮≥5%增益、持有下界>0 且无主要类质量退化，才跑32K/128K/200K 与真实任务；否则保留记录关闭。
- [ ] 04.8 不自动延伸至 multi-tree/multi-lane/跨循环浅层草稿。必须先通过 R7/整体停止合同并由项目负责人决定。

### GF-05｜成本感知的保守 lanes shadow（P2，NOT_RUN，独立可跳过）
**文件/接口：** 拟议 replay_lanes.py；读取现有 turns.rs 与 v499 trace；不修改 runtime scheduler。
- [ ] 05.1 对既有 q^k 主权重实现复现基线；确认总行 ≤8、每活跃被调度 session 一 anchor、现有 side-row 限制。
- [ ] 05.2 估计各组合真实 round 壁钟（含草稿、QSA 长度、expert union、slot交换、commit、host overhead）；用旧策略未见过的分配需显式标为反事实/不可估，不填 H100 值。
- [ ] 05.3 同轨比较固定最大行与成本最优总行；对于缺失的截断后继，报告上下界，不将删失值当作真实接受率。
- [ ] 05.4 分别计算串行、现合批和候选的主流 P50/P95 token gap、TTFT 与任务 tail、两个子代理完成时间；长 prefill admission 及抢占要保留原 SLA。给 aggregate 与 per-session 各一表。
- [ ] 05.5 若估计整任务模型时间改善 <3% 或不能证明主流、最老子代理不劣，结束。只有留出回放显示足够净增益且未触发 v499 已结案条件，才另提 GPU 窗口。
- [ ] 05.6 无候选输出变化时 true-task 壁钟和质量仍须 GF-07；禁止重启 9–16 行。

### GF-06｜同字节 Q8 layout（P2，有真实热点才触发，NOT_RUN）
**文件/接口：** 本地已有 gemv/items.cuh 与相关微基准/dispatch；不引入第二份常驻权重或另一引擎。
- [ ] 06.1 读取已有 shape/cost profile，确认独立、未结案的 Q8_0 load/gather 瓶颈；若 f 和理想 s 的 Amdahl 上界 <3%，直接记录停止。
- [ ] 06.2 固定原始 Q8_0 codes/scale 与激活、K 顺序和 row reducer，先用 CPU 索引布局证明一一映射；测试尾部、不对齐、blocked rows 1/4/8。不能改变输出精度。
- [ ] 06.3 同一块数据、单实例常驻、repack 替换原布局，量化元数据和 alignment 预算不增；峰值/启动成本及恢复原格式可测。
- [ ] 06.4 在独立窗口比较 CUDA Graph 微基准（无 profiler 实测、重复、ABBA、冷暖缓存分拆），先过 bitwise 与 shape guard，再计入整轮开销。不能以合成 GEMM 快代替真实收益。
- [ ] 06.5 整轮稳定 ≥3%并通过全部 exactness 才进入 GF-07；不达门或需要新权重/变算术则拒绝，**不回到 IQ3_S/Q4_K/Inkling 多行专家重排路线**。

### GF-07｜整体验收、复盘与回滚（仅候选过前门，NOT_RUN）
**输入：** GF-02 的诊断和任何通过 GF-04/05/06 的独立候选。
**输出：** evidence bundle、判定、回滚命令及建议，不部署。

- [ ] 07.1 固定现用生产参考、候选 binary/model/draft/config fingerprints；不得同时切 Z10、KV dtype、reasoning effort 或模板。各项单独 A/B，最后才做组合消融。
- [ ] 07.2 完整 existing CPU/GPU selftest、门控 CI、HTTP contract、Pi/Codex Responses 正常（沿当前 gateway，包含 SSE、tool name/args、stop/取消/断流、人机交互补全及压缩）。
- [ ] 07.3 真实任务按原 55-task 类别和独立留出预注册；分别报告 high/xhigh、主线程与两个子代理、成功数、工具正确性、失败/截断/复读、每成功任务 model time / wall time；超时全部失败和允许事先定义的超时正确两口径，取对新版较差。
- [ ] 07.4 Quality-first 默认候选非劣门建议 paired task block bootstrap 95% CI 下界 ≥−1pp（仅新增建议门，不替代台账已有更严合同），无新增确定性工具/精确字符串失败；样本量不足只能 NEED_MORE_EVIDENCE，不拿少题数声明通过。完全同轨的确定性 candidate 可提高证据强度，但不能省掉工具/容量测试。
- [ ] 07.5 2/3 路长会话采用独立 true-thread_id，主 129–200K、短子代理和双方129K 两路按原配置测，含 cold/warm/停放/恢复、prefix re-cut；使用既有具体容量门（例如 Z10 floor448MiB/余量83MiB 的 QXP 不能泛化；按正在验证的配置冻结），记录 no steady eviction、VRAM 峰值、TTFT P90≤1.5s 如对应原合同、2h 稳定性、漂移。
- [ ] 07.6 对 Inkling 保留既有停止合同，模型时间超过 Qwen4 两倍且正确率不更好即只作研究；不能因为短 decode 快就升级服务。对所有候选报告绝对秒/成功、总吞吐、主流 P95 和成本。
- [ ] 07.7 关所有新增 flag，恢复原二进制、原模型/草稿与队列；按既有 selftest/check + 固定回放验证回滚。演练仅在隔离实验，不在生产重启。
- [ ] 07.8 单独记录 GO_EXPERIMENT/NO_GO/NEED_MORE_EVIDENCE/NOT_RUN。更新后续研究回执、原台账链接但不改写历史结果；若需要上线，由用户另行审批。

## 10. 验收矩阵与量化门

| 维度 | 必测 | 退出门 |
|---|---|---|
| 权重 | SHA、tensor type、字节布局 | 未批准格式或权重改变：FAIL |
| 目标深度 | 原生 R3 所有 48 visit | 不降低 loop、不共享未许可状态 |
| 行宽 | 1,2,4,8；不同 slot/row order | Q-NUM 基线无扩大；链退化严格一致 |
| 文本路径 | full reject、a=1..w−1、all accept、EOS、max_tokens | Q-PATH 每 ID 相同；普通拒绝采样应另验 Q-DIST |
| GDN/PLE | verify scratch、commit、settle、parking、prefix replay | 每次逻辑状态符合参考；错误不可污染持久状态 |
| Inkling | parent/ancestor mask、四tap conv、per-visit K/V与taps、非首分支 | 强制非首分支路径提交一致；所有拒绝/错误用例可回滚 |
| 真任务 | coding、math、near-name、工具 schema、长文精确查找、主+子代理 | 同质量门、无新增确定性失败；CI 与工具流程过 |
| 性能 | 每 round wall、tokens committed、prefill/TTFT、单流/合批、每成功任务秒 | 树≥5% round（且 CI>0）才进入完整任务；其它≥3%整轮/任务上界；最终不允许质量损失换速度 |
| 容量 | 分开 weight/KV/state/taps/scratch/graph pool、peak、active/parked | 不侵占原有会话配置；满足候选特定 VRAM/SLA；拒绝 OOM 或稳态驱逐 |
| 复现 | hash、seed、版本、有效样本/删失、日志路径、回滚 | 完整回执且能独立复核，未测标 NOT_RUN |

**计时细则：** 先不挂 profiler 计完整实际时间，另开 profiling 窗口定位原因；warmup 与测量分开，主流和子代理的 wall timeline 不能相加当设备时间。记录所有请求包括取消、超时与 OOM。只针对同一模型/配置比较“效率提升”，跨模型结论单独报告质量和容量。在 A/B 中确认草稿 selector/lookup 与随机法的一致性，归因不能混合多个改动。

**显存公式：** 研究树最大在途行≤8；新增显存 = per-node scratch (KV/conv/taps) ×实际新增节点 + tree metadata + graph workspace + 对齐/allocator overhead，不新增历史 KV 全量副本。统计每个候选的 `cudaMemGetInfo`、allocator 的 live/peak/slack、请求结束重用；不以 H100 2K 数据作本卡容量门。默认配置不因实验降低可用上下文。

## 11. 最终路线与证据索引

先做两件最影响用户的事：GF-02 找到合批可解释数值边界；GF-03 给既有 R7 的分支树补 CPU 等预算对照。如果没有能越过净收益门的证据，**保留现状就是正确的结果**。尤其不应该因为新开源项目短上下文 H100 数字很高，就替换当前以质量和真实 Agent 工作流为先的 Qwen4。

核心来源（固定版本；下列链接均为原始项目、论文或用户台账）：

1. [GGUFlash arXiv v1 §3/5/6](https://arxiv.org/html/2612.48743v1) —— anchor、row invariance、tape、早期统计。
2. [GGUFlash v0.3.0 HEAD](https://github.com/chi2liu/gguflash/tree/f70c288460414031ca6624cabb54577111f6e48d) —— 真实最新实现，不混同论文。
3. [官方性能协议和表](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/performance.md#L9-L67) —— 同卡短 context、同草稿。
4. [官方 lanes/KV/VRAM 表](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/performance.md#L133-L175) —— 并发和显存范围。
5. [官方硬件与模型](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/models.md#L41-L67) —— 24GB硬边界。
6. [官方验证](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/docs/validate.md) —— FMA、prefill、Q8、SM89尝试边界。
7. [通用 repack](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/engine/gguf.cuh#L398-L424) —— 通用类型转换不等于专家支持。
8. [Qwen4 专家 repack](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/qwen4exp/model.cuh#L107-L121) —— 现 IQ3_S 不兼容。
9. [Qwen4 实际投机入口](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/qwen4exp.cu#L281-L331) —— 单链。
10. [Inkling tree 条件与提交入口](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop.cu#L272-L389) —— 非 Q8、parent path。
11. [Inkling selector/tree builder](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/dflash2.cuh#L113-L230) —— top-16、祖先/conv。
12. [Inkling alloc](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/model/inkling2_loop/model.cuh#L193-L209) —— 缓存容量计算。
13. [上游采样](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/ops/sampling.cuh#L19-L79) —— 截候选与 draw。
14. [上游服务 lanes](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/runtime/engine/lanes_serve.cuh#L108-L186) —— 预算和 admission。
15. [用户采样](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/sampling.rs#L287-L338) —— 与上游同轨采样的区分。
16. [用户 lazy state](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L7-L36) —— 已完成状态工程。
17. [用户 settle](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L279-L309) —— 屏障。
18. [用户 commit_share](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L504-L518) —— 状态提交。
19. [用户 scheduler](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/qwen4engine/turns.rs#L297-L318) —— 既有 q^k 主流优先。
20. [用户 Tensor Core](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/gemv/items.cuh#L90-L132) —— 已有小 M。
21. [用户 expert dispatch](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/launch.rs#L425-L470) —— 已有分组、顺序。
22. [用户 v499 KV-3 回执](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_kv3_20261222/README.md) —— 性能和已知末位差异、宽行/截断否决。
23. [用户 Q4-17T/V](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L1746-L1755) —— 现有截断和 warp rows。
24. [用户 Inkling R7](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/06_loop_research.md#L70) —— 既有树研究合同，避免重复。
25. [用户最新 CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L1-L135) —— 当前任务与质量、硬件边界、历史停止条件。
26. [项目许可证](https://github.com/chi2liu/gguflash/blob/f70c288460414031ca6624cabb54577111f6e48d/LICENSE) —— Apache-2.0。

**最终状态：** 本文只报告已公开证据和用户已提交历史记录；七项工作包均为 NOT_RUN。未修改本地或线上生产代码、模型、台账及服务；未执行 GPU 实验；未声称 GGUFlash 已在 4090 达到 H100 指标。
