# Neutrino-2 × Inkling × C32：面向单卡 RTX 4090 的循环感知量化、原生草稿与长上下文优化探索方案

> 2026-12-27｜独立探索合同｜以最新 v3.0.524 台账和引擎 main 为基线
>
> 本文将两名 Astra 6.2 Max 的模型/量化审计、草稿/Collider 审计及后续发现的社区格式实现整理成可交给开发代理的实验路线。只读研究；本文中的 NR00–NR08、候选文件/开关/接口、预算与验收阈值均为提议，不是已实施的功能。未执行新 GPU 推理、训练、资产转换或生产变更。
>
> **关键许可边界：** Neutrino-2 及草稿使用 Fermion Community License 1.1，而非原始 Inkling 的 Apache-2.0。公开权重的格式解析不等于可自由归入自己的开放权重。把 Neutrino-2 限为独立黑箱评测对象；独立 Inkling/C32 模型改进、草稿训练必须用自己有权使用的原始 Inkling 数据/资产，不用 Neutrino 的权重、输出、内部激活做训练/蒸馏/优化独立语言模型。详见第2节。

> **12 月 28 日接入修订**　按[跨专题顺序](README.md#order)安排。优先复用原生 R3 与 C32 的已有对照。外部评测和许可表述来自原文所列版本，本轮只核对本地适用性，未独立复测外部模型或重新审查许可。NR02 先判断资产是否支持真实等字节对照，NR04、NR06 均有前置条件。

## 0. 结论及优先级

Neutrino-2 不是一种新的循环架构。它是 Inkling-2-Mini 的低比特衍生模型：保持24个物理层，中间12层重复三遍、每token访问48层。其可借鉴的核心是为完整 R3 设计压缩表示、按循环阶段的内部表示训练配套草稿、减少解码和长上下文状态成本。你的 C32 是把同一底座 R3 变为 R2，降低访问次数。两者试图改变不同的成本轴，任何组合必须正式验证交互，不能拿4.07×文件压缩再乘0.75层访问再乘2.3×投机宣称总提速。

| 工作包 | 核心问题 | 顺序 | 与 v524 的结合 |
|---|---|---|---|
| NR00 | 固定最新资产/基线，隔离许可身份和横向评测 | P0 CPU | 01/02、13 |
| NR01 | 原生 R3 精确续接和 C32 R2 自身历史整题，核查现有路由/访问诊断 | P0 | 13、14（不改顺序） |
| NR02 | 等字节跨遍敏感度专家量化，区分首遍激活与共享权重误差 | P0/P1 | 17d；固定 R3 先做机制/小样本 |
| NR03 | 低比特解码编码/旋转/kernel 预算与先验必要性 | P1条件 | 17d、18c；NR02质量成立才进入新kernel |
| NR04 | 在 C32/R2及原生R3自身目标上，循环出口四路混合与 1024/8192/1024分层草稿 | P1 | 15；R2质量过门后才开发 |
| NR05 | Plain/DSpark/DFlash2 的真实活跃负载 crossover，主+2子代理 | P1 | 13/15，先离线；需原生恢复与多槽前提 |
| NR06 | Fermion-KV启发的活跃/滑窗/全局KV独立精度实验 | P1/P2条件 | 17b、12/18b；源码待公开，先保语义 |
| NR07 | 独立外部黑箱测试和复读/工具执行质量分账 | P1 | 13–16、v524 01/09，非另写Agent框架 |
| NR08 | 各单项质量和性能成立后，组合与部署候选审查 | 条件 | 14–17；当前不改Qwen4生产 |

**推荐：** 第一批 NR00/01 核实原生 R3；并行 CPU 准备 NR02 的等字节敏感度实验和 NR07 的真实工具评测。若已有 C32 新回执，以它为准，别重复。草稿研究先用现成 DFlash2/DSpark 固定头/只拟合 FC；四路出口、分层窗口一次只改变一个变量。若已经找到确切的循环量化敏感性且质量成立，才投入 decoder；KV 先真实容量压力、源码/可证机制和对照再决定。

## 1. 固定证据与项目地基

### 1.1 版本

| 对象 | 固定版本 / 来源 |
|---|---|
| 研究发布 | [Neutrino-2 2026-12-23](https://fermionresearch.com/research/neutrino-2/) |
| 主模型 | [1c3d929300a9c4629a469b33ca6c247f81939990](https://huggingface.co/FermionResearch/Neutrino-2/tree/1c3d929300a9c4629a469b33ca6c247f81939990) |
| 草稿模型 | [3fe722ca90d186221731f2a438c72f28e44756d3](https://huggingface.co/FermionResearch/Neutrino-2-Draft/tree/3fe722ca90d186221731f2a438c72f28e44756d3) |
| 运行时 | [0.3.42](https://pypi.org/project/fermion-research/0.3.42/) 12月27日03:10 UTC上传；[官方 changelog](https://www.fermionresearch.com/changelog/) |
| Collider | [32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89](https://github.com/FermionResearch/collider/tree/32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89) v1.0.14 |
| 社区 CPU/Vulkan 格式实现 | [82695989d15dcdacbbb5affe2db4de67a5612c1f](https://github.com/danslo/neutrino2-vulkan/tree/82695989d15dcdacbbb5affe2db4de67a5612c1f) |
| 用户引擎 | [main 37de801c00985a90e1bd973797a61365aad85c10](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) |
| 用户台账 | [4090-report v3.0.524 / 431f13ecc79fa54ffb05f6e9a31746beaa5de4e0](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0) |
| 现有18项路线 | [projects/research/1226/README.md §13–17](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md#r13) |

再次核对 main/ledger 截止本报告仍是上述 SHA。main 37de801 合并 PR #32–55 后 Host CI通过，不等于新 GPU 回执。最近 v523 的 GPU807/807来自旧候选 ebb983a，最后确认生产52f00d6。Qwen4仍是生产主力，所有 Inkling 研究使用隔离实验窗口，不动其模型、预设、PI/Codex调用或状态。执行前以实际身份和最新回执为准。RTX4090 SM89 24,564MiB、Xeon 4216 16C/32T、62.46GiB可用物理RAM、PCIe3×16历史H2D约8.1GB/s、SSD容量以最新快照核实。未授权训练/申请Colab/停服，也不改变已经停止的GPU申请。

### 1.2 架构对比与成本分解

| 项目 | 原生 Inkling-2-Mini / A1 | Neutrino-2 | C32 研究 |
|---|---|---|---|
| 基础权重参数 |26.4B，约3.4B active；按三遍访问约5.4B effective active|同原生26.4B|主干冻结，额外28.42M 控制门/query增量 |
| 层和遍 |24物理、6前段+12core重复3遍+6后段=48次访问|保留整套循环|R2访问36次；R1不读跨遍 |
| MoE|128选8，hidden2304、inner1152，Q24/KV8×128|保留架构；专家被不同码率压缩|同一物理专家各遍共享；不得为首遍保护权重另分配一套 |
| 信息传递 | 每遍从前段重新起步；第二遍起在Q/K/V/FFN读取上一遍消息 | 未披露新控制器或改变 loop 机制 | 学习跨遍controller/query，检测真实纠错机制 |
| KV | R3 8个全局访问、40滑窗；SWA窗口1024；无RoPE，学习相对位置 bias | Fermion-KV专有压缩；不公开完整编码 | R2 6全局+30滑窗；状态依据深度独立 |
| 精度 |官方NVFP4/MXFP8，A1约16.42GiB混合NVFP4/Q8_0/BF16/F32 | 专家1–2bpw Trellis，其他张量分型 | C32需维持已验证A1/A4基础量化，不能连同全模型量化变更 |
| 可变遍数 | A1原生固定3遍；A4是独立 varloop research模型，中训练曾按1–5遍分布、RL三遍 | 未有可变遍接口或R1/R2验收 | 同模型内固定深度比较；A4阳性不外推A1 |
| 模态 |官方图文输入、文本输出 | 发布文本运行路径；另加projector的社区方案不等价官方支持 | 当前研究重点文本Agent/循环，不改变多模态 |
| 速度轴 | 每次访问字节×访问次数+网络/工具 | 缩小每次访问字节，专用推理/草稿 | 减少访问，保持准确率和自由历史 |

[上游模型](https://huggingface.co/thinkingmachines/Inkling-2-Mini#3-model-properties) · [本地01_model](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/01_model.md) · [Fermion Full Architecture](https://www.fermionresearch.com/models/neutrino-2/#architecture)。

设模型任务的生成长度 L、实际 visited layers N、每次访问字节和计算代价、draft每轮提交 U、每轮成本 C。粗略表示：

~~~text
T_wall = T_queue + T_prefill + sum(round_cost) + T_tools + T_other
model rounds ≈ L / U  (独立记录首尾、EOS、停止、截断)
cost per round includes actual target visits, draft, reject/rollback, sync
parameter bytes_on_disk ≠ GPU resident bytes ≠ bytes_read_per_step
~~~

对同一目标，压缩、减遍、草稿和更少思考各自影响不同分母，控制器/量化改变目标分布后，生成长度与 U 也会变；任何组合需2×2匹配交互，而非乘宣传倍率。C32 的外部价值应看真实整题、因果诊断、seconds per solved task，而非仅 NLL。Neutrino 不是证明循环 latent space 有多步推理的机制实验。

## 2. 权重格式、许可证与开放程度

### 2.1 文件真相

[固定配置](https://huggingface.co/FermionResearch/Neutrino-2/blob/1c3d929300a9c4629a469b33ca6c247f81939990/config.json) 仅有 model_type、architectures、EOS 200006、vocab_size200058、max_position_embeddings131072 与 library_name。无层参数、退出门、per-tensor 位宽或校准细节。官方 [manifest](https://huggingface.co/FermionResearch/Neutrino-2/blob/1c3d929300a9c4629a469b33ca6c247f81939990/WEIGHTS_MANIFEST.json) 确认：
- NVIDIA server.weights 4,795,427,584 B ≈4.4662 GiB；SHA 6829da9862772172c0b299a882e1529d4fbdf615f32700a428912c63bdeac7be。
- Mac weights 4,841,920,896 B；文件和布局不同，不等于SM89权重文件。
- Draft server 136,455,910 B ≈130.13 MiB；[draft repo](https://huggingface.co/FermionResearch/Neutrino-2-Draft/blob/3fe722ca90d186221731f2a438c72f28e44756d3/README.md) Mac v4 137,539,456B，约131.17MiB。文件字节不等于实际常驻、激活、草稿KV/graph workspace。
- 52.14GB的16bit参考到4.80GB宣称10.87×；官方19.53GB混合发布到4.80GB实际4.07×。若对本地A1 17,629,760,736 B≈16.42GiB，仅凭文件差约11.95GiB，约72.8%少，不代表整卡显存释放11.95GiB。

独立 [danslo/neutrino2-vulkan FORMAT](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/FORMAT.md) 已解析Fermion server格式；作者将解码张量与官方loader比较，并提供 [转换器](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/convert_neutrino2_to_gguf.py#L138-L251)。因此可研究存储与运算机制，但具体校准语料、码率分配优化器、量化是否/如何微调主干、残差拟合目标尚未公布。不能声称发现了官方训练算法或完整复刻模型。

**独立实现确认的表示（仅作机制审计，不将权重引入开放训练）：**
- Expert gu及dn分别有128个rate，4–8 bits/4weights，对应每权重1–2bpw，专家据格式平均1.34bpw。
- 每row量化尺度 FP16；576 weights为一tile，4值一步，144 steps；16-bit overlapping trellis state；码本由小1024×4 INT8 LUT及位运算/符号/旋转组合产生。格式存在循环 bitstream，本质是权重编码，不是模型 latent loop。
- 旋转后存 W R，R为符号、小正交Q与归一化Hadamard H的组合。Expert H=2304用9×256、down K=1152用9×128；attention输入相同旋转组，output K3072用3×1024。与Qwen4 2048/512 不能共用硬编码尺寸。
- Attention 为NF codes+FP16 group scale（部分投影增加低秩 residual），embedding/output分Q4/Q3/trellis、末58个特殊token BF16；其他侧张量 BF16/F32 或q8_g64。并非统一1.34bpw。
- 社区 packed GGUF用独立tb_data、tb_index、tb_scale、tb_rot_sign、tb_rot_q、trellis_codebook；普通 llama.cpp缺标准权重tensor会停。tb_data将相邻32row的32bit words交错，odd-rate tile前重复16bit、scale重新表示；占用多于原编码。新op读取自定义张量，CPU/Vulkan patch实现；不是用户现有 Rust/CUDA loader添加一个GGML枚举即可运行。

社区 [README实测](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/README.md) 5.2GB packed vs 18.6GB dense，Radeon8060S plain77 vs42tok/s、prefill1770 vs1100；5.2不是4.80。短prompt与官方PyTorch 119/124 Top1一致，6600token packed/dense PPL差≤0.2%，草稿猜测首枚94%＆连续4枚84%一致；非位级完全相等、非完整质量、无4090 CUDA数据。短批2–8专门优化、row decode共享、Vulkan kernel融合等仅为自身硬件结果。

### 2.2 许可硬门

[Neutrino-2 License全文](https://huggingface.co/FermionResearch/Neutrino-2/blob/1c3d929300a9c4629a469b33ca6c247f81939990/LICENSE.md) §1、§2限组织规模与商务授权；§3.5允许发表比较，§4.1明确不允许利用材料、衍生物、输出或内部激活改进非该许可衍生的语言模型；重新编码得到的权重仍受相同许可。独立 NVIDIA serving runtime 可能另有条款。不要按Apache原底座推导 Fermion衍生可无条件转授权。[社区converter MIT](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/LICENSE) 仅代码，不是转换权重许可。[Collider Apache-2.0](https://github.com/FermionResearch/collider/tree/32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89) 不覆盖模型、草稿权重、专有内核。

**实际执行要求：** NR07 若用户批准在自有硬件使用/评测，先核实适用许可、runtime版本及下载SHA。只对外发表聚合比较，独立目录、无共享训练cache；不把其生成 tokens、logits/activations 或导出的模型文件混入自有训练集、FC/selector拟合、C32/C22或 quant calibration 优化，不向用户开放仓库提交衍生资产。NR02–06 使用自己的 Apache Inkling授权来源、公开通用量化/草稿思想、独立实现，不把专有 Neutrino 格式细节或权重提取结果作为迁移训练材料；如确需修改/转码/发布 Fermion derivative，先独立许可审查再立新项目。

## 3. 质量与性能证据审计

### 3.1 宏平均不能替代最难群组

官方声称同一9项 harness、11,689 prompts、30,000 thinking tokens；以下为作者数据，不是我们重新跑的结果。396 GPQA trials不代表396独立题簇，重复/抽样方式需要原始回执才确定。

| 评测 | n | 原版 | Neutrino | 差pp |
|---|---:|---:|---:|---:|
| MATH-500 |500|98.40|98.40|0|
| GSM8K |1319|96.44|96.36|−0.08|
| HumanEval+ |164|92.68|93.29|+0.61|
| MGSM |2750|89.38|89.78|+0.40|
| IFEval strict |541|92.98|89.65|−3.33|
| MMLU-Pro |2000|84.05|82.20|−1.85|
| GPQA-Diamond |396|85.61|78.79|−6.82|
| BFCL single turn |3641|76.13|78.06|+1.93|
| MBPP+ |378|76.46|76.19|−0.27|
| macro average |11689合计|88.01|86.97|−1.04|

98.82%为86.97/88.01，不是逐项质量非劣。困难科学、严格格式有显著点估下降；缺逐题配对、paired CI，不能宣布整体统计等价。作者真实同 harness Qwen4 BF16宏86.4 vs86.97，但GPQA 87.1 vs78.79；本用户 Qwen4 的混合精度+Swift xhigh工具闭环不同，不能据此替换。官方“0重复loop”限定该评测，不证明原生 latent loop 消失、算法动态早退或多轮真实工具无循环。

### 3.2 速度、版本和上下文不混用

| 场景 | 作者/第三方结果 | 边界 |
|---|---|---|
| M5 16GB structured spec |102.1tok/s，peak150，tau8.28|structured，温度0，M≤16，不是通用平均|
| M5 math thinking |80.5tok/s，tau4.97|与structured不同任务|
| M5 plain |研究页44.4、draft卡50.3tok/s|口径不同，不拼单一倍率|
| M5 CPU |17.3tok/s|不外推M1 Pro或Xeon|
| H100 80GB |2073tok/s B288聚合、78GiB|平均约7.20tok/s/stream（仅除法量级），不是单stream|
| RTX4080改32GB 0.3.29 |prose106.5 with/no-spec，math106.4/106.3；131K峰值增25,602MiB|不能证明草稿实际走了；可能预留显存|
| RTX4090 0.3.28真实Agent |Godot自动12/18而实际10/18；Unity编译1/10（实际功能未通过）|旧版小样本，未对原版肌理同机对照|
| 0.3.41 L4 |1/2 active prose47→67/78→101，code48→133/79→166 tok/s|单/双总量，非RTX4090|
| 0.3.42 L4 |多活跃3/4/8路代码相对.41总吞吐+62/+48/+14%|实际测优于plain才开draft，不代表同一固定草稿持续工作|

[第三方RTX4080](https://miyagadget.page/en/blog/2026/12/25/neutrino-2-rtx4080-claims-check-en/) 是0.3.29，GSM8K422题97.2%、MATH247题94.7%、MMLU166题78.3%，medium4,096 thinking cap与官方30K不同；和Qwen4在共同已完成的样本比较宏约−3.3pp，但不同并发/模型预算/权重量化，不能视为同模型基线。[4090第三方Godot/Unity](https://ai-game.dev/blog/neutrino-2-local-ai-agent-godot-unity) 没有原版同机对照，4路挂、8路OOM为旧版，不能归因新版.42或压缩本身。RTX4090真实冷读与用户引擎也无相同prompt/版本验证。

[官方 quickstart](https://www.fermionresearch.com/docs/quickstart/#requirements) L4 8K/16K/32K/65K/131K idle 8.0/8.3/8.8/9.8/11.9GB，提到GPU展开驻留，A10040GB 92K峰值25.4GB、L4 129K TTFT约100s。无草稿时容量、实际分配峰值、运行时选择上下文、auto cache 均需测，不直接将 Mac 6.3GB 视为4090显存。发布配置131,072；近期 Apple runtime 允许256K、H100 256K/512K演示，不等于训练或这张4090高质量204,800以上。旧HF卡声称>32,768 context停头以保持低内存，新.42和第三方Vulkan可能不同策略；据实际运行身份、active path/acceptance判断。

用户历史 A1 4090 普通143.1tok/s、DSpark k3 173.9tok/s，旧A4 R2 plain184.5<R3+DSpark200.2（不同资产，不预测C32）。目前无同模型/同量化/同上下文/同草稿/同任务的 Neutrino-to-user 测量。模型减访、极低比特、不同 runtime 都改变同一数值条件；将黑箱作为独立模型竞争性参考而非核级归因。


## 4. NR00/NR01 — 先确保原生循环基础正确

### NR00：实验身份和训练隔离

- [ ] 在独立工作树固定实际 main/ledger 最新提交、binary+kernel SHA、模型/精度/adapter、draft和词表、KV layout、模板/effort/stop/seed、循环遍数与visit/tap映射、题单和判分器、GPU/driver及有效配置。历史v523 GPU通过不代表main已复验。
- [ ] 复用v524 01–05、13 的已有回执和测试，不重跑已满足的合同。A1固定三遍、A4可变遍研究模型是不同资产；A4上改变深度的阳性不能直接迁移A1。NVFP4/MXFP8 解成BF16不是原未量化权重；使用真实有权获取的参考，精度标明。
- [ ] 外部 Neutrino 在独立存储/实验服务中仅作对照；独立自研模型训练只允许原许可 Inkling 资产和自主生成的样本。建立源资产/样本 provenance 白名单检查，隔离外部输出、激活、量化权重与其派生物，不入自研模型训练/校准/微调集。
- [ ] 固定独立世界、题族划分，开发24世界、先导48世界（每世界两个反事实）及封存确认独立；公开题、私人题、合成工具轨迹区分，任何私有日志与token留本机。v524判分器新修订与历史v1区别，旧分数不覆写。无用户授权不启停生产、自动申请Colab或下载大模型。

### NR01：原生 R3 精确续接，C32 R2 整题

本机 [engine.rs#L826-L875](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/api/src/engine.rs#L826-L875) Inkling worker 是串行 run_job、每请求reset、cached:0。必须先证明同一历史连续状态正确；不能简单去掉reset。共享物理权重而每visit缓存和卷积独立；恢复身份=(模型/模板/深度/controller/精度/layout/visit/pass/slot/generation/位置/盐与历史)。沿用 Kaze报告 KE02/05 的事件oracle，不重做通用状态机。

- [ ] A1 R3 plain、DSpark、DFlash2 独立对照；短文工具、8K/32K/128K/204800，cap205824及输出余量。历史200K plain22,496MiB、DFlash2 23,564、DSpark24,048，不是当前峰值。报告冷预填、追加、模型时间、实际接受、尾延迟和资源。
- [ ] 同目标历史新连续会话与干净重放逐步比：consume/committed/emitted，SWA ring、全局KV、卷积状态、草稿环、coda；拒绝0…k、EOS首中末、工具截断、取消、换槽/回迁、旧generation、错salt、不同控制器/深度皆覆盖。每个恢复点按合法状态边界，不能直接字符串LCP。无法等价则fail closed或合法检查点冷算。
- [ ] 复用 [TU02](Tundra-Qwen4-Inkling-SM89-Optimization-Exploration.md#tu02) 的整段冷算、同形分段冷算、活动尾和提示末锚。只有最后两臂需要状态续接通过。若没有合法命中或净收益，保留冷算基线，继续无草稿 C32 整题验证，禁止把未验证状态带入对照。
- [ ] 复核 T60 R01 历史负结果，两臂只成功1/8、20个后续请求从头prefill，潜在节省7.2%实际0。若原真任务失败主要由工具或触顶引起，先处理，不借外部宣传强行重构。
- [ ] C32的145keys、144门矩阵和一份跨遍query增量、28.42M参数，本地exp/c32-delta@8aa8a38非main验收。按R1无delta效果、zero delta等同，FP32投影/合并重编码对照。
- [ ] 同底座同精度、同模板、无草稿自由生成：原生R2 N2、R2+C32 D2、R3 N3 各自写自己的历史，开发与pilot按世界分开，真实长推理/代码工具/500+token、首个错误位置、成对全对、修复/反转、截断/频繁复读；不把首答案token的NLL提升当整题。
- [ ] 原A100 Base E[NLL] R2 3.2050→C32 2.2463，R3 2.2001，首token差距闭合95.4%；Mini 3.2636→2.2391，R3 2.0877，闭合87.1%。32严格反事实对原生R2 4/32，Mini C32迁移9/32，R3 11/32，5修复0反转p=.0625，非统计显著。原teacher top64重归一导致 KL conditional−logQ_K，不混淆教师深度与loss；沿用2×2 depth×loss、同参数非controller及sham；与新量化隔离。

**C32晋级：** H1对原生R2宏准确至少+3pp且配对95%区间下界>0；H2 对事先锁定的最强等参或校准 R2 对照，配对差值 95% 区间下界>0；H3对R3非劣下界>−3pp，任一域对R3下降超过5pp阻止部署复核。只在这些质量门过后NR04才适配R2草稿。小pilot不是正式非劣。H4 另按第 7 节最强草稿对照验收。无 R3 续接证据时不做多槽在线实验。 [C32 原训练回执](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md) · [v524 §13–15](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md#r13)。

<a id="nr02"></a>

## 5. NR02 — 等字节跨遍敏感度量化（P0/P1 最有价值）

### 5.1 区分激活误差与物理权重误差

Neutrino社区格式的专家可独立rate、Attention与敏感参数差异化保护是线索，未公开训练分配算法。本项目的新问题：**同一物理专家在多遍被复用时，按跨遍敏感度而不是平均访问频率分配精度，在固定字节预算下能否更好地保住真实多步推理？**

本地 [D5报告](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md) 是A100激活模拟：R3首遍单独量化的KL约占全三遍的93.7%，o_proj输入单点约93.3%；C32 R2动态INT8→H128+首遍保护KL .06085→.00575。尚无4090真实执行；不说明Neutrino用了这种策略，不等于首遍权重必须复制额外一套高精资产。

- [ ] 先复算有/无softcap30及既有D5数据、旋转开关×首遍激活保护开关，对比只保L0、只保coda、按异常值选层。匹配字节、算子形状及真实代价；只保护激活而不另复制权重。提升若只在未限幅尾部出现、需两套权重、或实际输出不改善则停。
- [ ] 新实验单独仅改权重：同物理张量在所有visit一起改变、正常route随之变化，不能将强制route控制当自然生成。原版C32控制器、KV、Attention、tokenizer、head和草稿（初期关）固定。先做R3独立，R2/C32后面才测交互。

### 5.2 预算算术与分组

A1路由expert物理权重24×128×3×2304×1152=24,461,180,928；1bpw理想2.8477GiB，1.34bpw≈3.816GiB，2bpw≈5.695GiB，4bpw≈11.391GiB，均未计row-scale、附表、对齐、非专家、workspace。若每输出行FP16 scale，gu堆叠2304行、down2304行，24×128×4608×2B≈27MiB尺度。原A1权重包含多种格式，不能把全模型都按1.34bpw估算。实际按加载张量和字节预算查。同一个物理专家各遍只放一份，即使第一遍最敏感也不能偷偷多存更高精权重。

按 U=(物理层,expert ID,gu或down) 分配；起步用现存loader能表达的layer/proj组，逐expert分桶仅CPU候选评分，不先为方案写异构内核。使用自己拥有权利的原版参考精度，不用Neutrino产生hidden/logit/输出当独立训练目标。FITQ2 已有 [looped_hybrid_sens](https://github.com/Morrowmake/fitq/blob/9a65196ce52ce638662144bf314500160019f559/fitq/budget/looped_hybrid_sens.py) 的物理层跨轮扰动思想，和现有OctaQuanta顺序校准发现对齐；不把已有研究冒充新创新。独立通用算法可从 [QuIP#](https://arxiv.org/abs/2402.04396)、[QTIP](https://arxiv.org/abs/2406.11235) 出发，保持合法素材独立。

**[事实] 先查可表示性。** [K25 记录](../../../ledger/docs/07_tasks.md)中的 A1，L0–19 的专家 GU/DN 为 NVFP4，L20–23 为 Q8_0。核对运行资产，再按 `Loader::mat`、`ops/items.rs::launch_items` 现有路径，以物理层 × GU/DN 整个张量为最小可部署单元。逐专家、逐遍只用于评分。只有低比特成品时，转成 Q8 不会恢复已丢信息。拿不到同一高精来源，停在敏感度或可表示尺度对照，不能把重编码当作恢复精度。

**[推算] 容量相同不保证每轮读量相同。** 两格式按每元素相差 0.5 B 估算，128 专家的 GU 每层差 324 MiB，DN 差 162 MiB。将高精从访问一次的尾层换到三次的核心层，R3 每 token 选 8 个专家，逻辑增量分别为 324×2×8/128=40.5 MiB 和 20.25 MiB。先列相同访问次数的对照，再报跨次数交换。实占需补 `GemvMatrix::bytes` 未包含的 mat_scale、对齐和驻留工作区，实际 DRAM 流量另测。

### 5.3 试验四臂和独立修复臂

| 臂 | 策略 | 对照 |
|---|---|---|
| A | 固定位宽或现格式同预算强基线 | 基准 |
| B | 只按路由频率、平均激活重建误差或普通敏感度 | 传统分配 |
| C | 物理张量所有遍共同扰动，记录各pass对最终输出/路由变化 | 循环敏感度 |
| D | 同档位计数、同预算、匹配层与频次的打乱 | 排除随便升精度/选择偏差 |
| E | 对锁定候选尺度微调，gu量化后重新取得down输入 | 独立同字节修复，不和C一起归因 |

候选集合、合法格式、总字节与标定数据完全一致；每层 gu/down 按原布局约束，不能做一份逻辑同预算而物理明显多的candidate。无同源高精候选时标缺输入，不从低精反量化自证质量。

~~~text
for physical group U:
  reference and perturb U across all of its visits
  record actual expert IDs, routing marginals and top8 boundary
  record per-visit activation/weighted reconstruction and output change
  record next-pass route divergence, final logits, first wrong position
  evaluate independently generated trajectory with own history
select discrete allocation under fixed true byte budget on dev
compare matched shuffled allocation and simpler frequency baseline
~~~

对down的校准输入必须是候选 gate/up 经实际 SiTU(beta, lb) 和对应 QAct 后的输入（`inkling.cu::astral_ink_situ_q8`），不能沿用原教师中间值。Rare专家未充分命中时保原码/保较高精，不因总体频低直接牺牲。第一轮只按层流式accumulate对角二阶矩及最终敏感度，不在62GiB主机堆所有full Hessian；全矩阵仅在有确定收益的少数组试验。全部输入来源均合法；不收集私有生产轨迹，开发使用公开合成和许可题库。

- [ ] NR02a CPU/离线生成扰动名单：早遍敏感组、末遍敏感组、随机同层同访问频率组；观察具体哪个pass产生首错/后续route变化。相同token history下诊断logit KL，实际自然输出独立测。冻结输入、精度和路由模式，不用强制route结果替代真实。
- [ ] NR02b 在同 calibration/dev 下分配 A–D；选唯一C后封存，再评估独立题族。比较重建误差、路由翻转和最终任务，不以更低MSE证明能力。提高显存占用或降低容量必须重新记录。
- [ ] NR02c 若 C 有正信号才增加E：固定 discrete codes，按原格式分别枚举可表示的块尺度与张量尺度、同等byte。仅在原模型/目标上拟合；稀有专家无充足数据保持原值。验证相邻合法尺度/原值，拒绝NaN/非有限。
- [ ] NR02d R3单独成立后，通过 C32质量门再作 controller原/C32 × quant原/新：R2own history，不借R3 KV，不同R3/R2深度不能共享整条历史。检验interaction，不将 R3 gain乘 C32层深比。
- [ ] NR02e 真实整题、跨主题/长文本、工具和困难推理过既有H1–H3及不退专项后，需求确实存在才进入NR03新decoder。若C相对于A/B/D只改重建误差而真实成功率/每解无益，停止。若只增容而非加速则归容量成果，不能宣称推理更快。

**原创研究意义：** 在同物理共享权重、同格式/字节约束的最强可比对照下，证明跨遍传播与路由敏感度能预测码率allocation的质量收益，才有独立贡献。敏感度图、局部KL或原Neutrino文件size不能证明真实潜空间多步推理。按世界配对、预注册分布、放大效应及负控保留证据链。

## 6. NR03 — 自有低比特后端的条件性研究

社区 Vulkan采用32邻行交错、rate独立的compressed row、高低位码解码、共享旋转与同专家多token reuse。对于SM89值得学习的是**访存布局/解码成本/数值合同**，不是直接装入限制许可权重训练开放引擎。需要兼容 Fermion 衍生物的独立实验则另立许可范围，不在本期默认执行。自有格式可独立参考合法公开的Trellis与旋转研究，只用原Apache Inkling材料。

当前 Inkling [loader](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/loader/src/inkling_checkpoint.rs) / [forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/inkling.rs) / [matrix](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/kernels/src/ops/matrix.rs) 并非自动支持新自定义量化。RHT shape 2304=9×256、1152=9×128，Qwen4 2048/512不同；共享旋转必须同真实R矩阵及输入，不能按相同维度假设可共享。SM89没有原生FP4 Tensor Core；低bit解包→INT8/FP16后端、FP32累加与scale、寄存器、graph、activation rotation 都有成本。仅把全模型解成FP16/BF16或持有额外INT8缓存会抵消容量。

- [ ] 先复用原kbench，独立定义合法格式 decoder/shape/stride/container identity 的CPU参考；测试K2304/1152、tile尾部、不同rates、非法offset/scale/边界、空mask、非有限输入、专家0/127、同一物理权重在多pass使用。禁止用未知权重码作为常量。
- [ ] 同一矩阵对照M1/2/4/8/16/32、prefill256/512/2048；以现行NVFP4/Q8/真实同资源基线，另高精数值参考。实测真实per-expert行数、路由worklist、reuse、RHT、小M开销、actual DRAM bytes/L2 miss、SMEM/register/spill、CTA occupancy、graph和点积形式；不得用均匀路由假设当实测。
- [ ] 仅NR02真实质量与容量/速度潜力够大，才添加一种自有编码的loader descriptor（rate/offset/stride/rotation identity、grouped expert assignment），实际分配对照；先一层统一格式，后验是否值得异构。实际resident sum包含静态指针/scale/table/cache、RHT workspace、graph、草稿和KV；无法低成本消费则拒绝，不静默展开改变路径。
- [ ] 小核通过再选一个同目标全推理候选；逐层首次差异、精确或容许的误差合同、完整C32/R3任务验收、同窗口所有失败/每解时间。若新解码慢、质量退、容量压力不实际减少、或收益只在某硬件特有核，停止，不重写全引擎。

<a id="nr04"></a>

## 7. NR04 — 循环出口与配套草稿（结合 C32 15）

### 7.1 机制差异

官方以其压缩目标自己的 >165M reasoning/math/code edits/tool-call tokens 训练草稿，依据目标内部表示、最终目标验证。社区 [draft FORMAT](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/FORMAT.md#the-draft-head) 解析：三层 transformer；四路目标状态为三遍循环出口及final norm。每层对各路归一并通道加权混合，再投影为KV；层窗1024/8192/1024；输入 normalized token embedding+step bias+gated prior hidden，词表≈32,826常见词+特殊token。测试文本覆盖97%非通用；社区实现首猜94%/4连猜84%同官方，非同数值同采样。第三方默认3个draft token不是官方M≤16。

本地 [DFlash2](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/dflash2.rs#L3-L22) 五层/2K环+selector，DSpark 三层Markov，原生R3 taps实际说明[5,23,41,48]；R2历史试[5,17,29,36]，备料曾误写[5,21,35,48]，执行按实际config和生产访问点验证。访问入口+最后norm与循环出口位置并非同义；R2不存在第三遍出口，禁止零填或复制R3的旧state来冒充同语义。现有 [D2](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) R2零样本4.175 dev/3.8917 test，跨模板selector贡献−0.1131。不能把作者τ8.28 structured、4.97 math、HF平均3.27与本机指标直接比较。

**[事实]** 第三方的出口要按计算位置重建。按从零开始的 visit 编号，R3 需在 17、29、41 执行后取值，另取 final norm。R2 只有 17、29 两个出口和 final norm。跨遍会重新引入 prelude，后一遍入口无法代替前一遍出口。现有 `VisitPlan::check` 与 `draft_taps` 可检查三处入口及最终归一化，出口实验另取同位置的 post-layer 特征。先只换取值点，再单测混合、深度和窗口。

### 7.2 实验顺序与数据

| 阶段 | 基线/候选 | 限定变动 |
|---|---|---|
| D0 | R3 plain/DSpark/DFlash2 | 固定原目标、原合法taps |
| D1 | R2/C32质量已经过NR01后，原R2特征重映射 | 冻结selector、只校准FC，旧[DraftPort Ridge](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/c32_prep_20261225/draftport_and_patches/README.md)优先 |
| D2 | R3原四路 vs 三遍出口+final norm | 同参数/同gate开销，比FC、channel-wise mix和sham |
| D3 | R2合法两遍出口+final norm及第4路候选的消融 | 不引入第3遍、不重复旧缓存；三个实际特征或第4路来自真实合法层 |
| D4 | 单同窗口 vs 分层窗口 | 仅窗口/草稿自身KV容量与有效mask变化 |
| D5 | 锁定最佳R2+C32 draft vs预锁最佳R3+draft | 强对照整题成本 |

所有教师轨迹必须来自自有Apache Inkling target 的同一训练身份与自己的模型数据，不引用 Neutrino 的输出、activation、转换文件或teacher。>165M tokens是作者规模，不是本项目需要训练量。先复用历史 CPU提取/代价最低的FC/selector冻结，开发集和独立不同模板/领域/仓库任务（代码、编辑、数学、长推理、tool JSON）严格隔离；不为提高重复代码接受而污染留出。

[推算] 五层各 2,048 与三层 1,024/8,192/1,024 的逻辑窗口和同为 10,240。按本地 DFlash2 的 `min(cap, max(window+block, tmax))` 计算，cap 足够大、block=8、tmax=2,048 时，前者物理行合计 5×2,056=10,280，后者为 2,048+8,200+2,048=12,296。还需乘各层 KV 头数、维度、K/V 和 dtype，补尺度、对齐、特征和工作区。D4 固定层数与其他参数，单独改变窗口并核对有效 mask，不把少两层的收益计给窗口。

- [ ] D0/D1 校验实际 visits、taps/type/shape及来源同token/position、每列写一次、finally norm。先R2适配FC，确认不同模板留出；未救整题停止，绝不为重复−0.1131 selector实验花卡时。
- [ ] D2/D3 固定参数量与形状，逐路消融并做 shuffled mixing 负控。分别报同历史下目标选中 token 的候选覆盖和各臂自由生成，保留同目标 plain 对照。
- [ ] D4 先只改窗口，词表支持集另做。按 `dspark.cu::astral_dsp_accept`，目标在绝对位置自行选 token，接受与草稿逐位相同的最长前缀。C1K 复用位置对应的 Gumbel 随机数。相同目标、历史、采样设置和 seed 下，plain/spec 要逐位对拍目标选择。验首拒绝、EOS、取消、上限、环回及下一轮，分记提议、接受、实际保留、消费、输出。不能直接套用 Qwen4 的 p/q 残差判定或 top_k>0 配置。
- [ ] 8/32/128/200K 边界按真实分派验证。现有 `Policy::new` 限制 kmin≥1。`chance_for` 的 32,768 默认边界用于自适应 greedy DFlash2 在解码开始时选策略，不能解释为生成中途跨线就换头。记录真实命中、草稿历史重建和回退成本。
- [ ] 最强原生R3+draft锁定后比较R2+C32+最佳draft。旧A4 R2 plain184.5 < R3+DSpark200.2tok/s，不能只胜R3 plain。H1–H3质量及H4每解wall ratio95%上界≤0.90、P95比上界≤1.03全部满足才谈部署。计算全量token、失败、prefill、draft、恢复、重试、工具消耗，单独报告每解模型时间。若更少访次但每解仍慢，保留研究成果不切生产。


## 8. NR05 — 主会话、子代理的负载自适应和投机选择

### 8.1 已有能力 vs 新增启示

0.3.42 NVIDIA 真实活跃1–2可投机，3–8只在实际测得有利才开（作者版本日志）；不等于所有并发负载都更快。不假设Fermion公开了决策算法。用户 [DSpark自适应策略](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/dspark.rs#L447-L515) 已存在burst、位置接受率与时延驱动的长度选择。[备用草稿选择](https://github.com/lkyprogramer/inkling-4090-engine/blob/37de801c00985a90e1bd973797a61365aad85c10/crates/model/src/inkling.rs#L1235-L1249) 已按请求上下文选择DSpark/DFlash2，中途换头需建历史。本地Qwen4 v524 08已有真跨槽≤8行；Inkling当前串行，每请求reset。三个排队的请求不是B3 simultaneous decode。不要为了追.42启动整套B8引擎；先NR01的实际状态复用和独立身份合同，再按v524进阶条件。

### 8.2 在既有 plain 对照上估计何时值得投机

先复用 [T21、T50、T54、T55](../../../ledger/docs/07_tasks.md) 的 plain、固定草稿和策略证据。新增量是按请求条件估计选择 plain 的净收益。首版在请求开始时选择，不能把 k=0 塞进现有策略。只有可配对的相同任务、目标和历史才计收益。

为真正的 active B、context bucket、workload 类别（short/prose、math/deep、code/edit、tool/JSON）、physical target depth/precision、实际draft history是否已建，分别估计：
~~~text
effective_rate = sum(visible target tokens) / elapsed_model_critical_path
elapsed_model_critical_path includes proposal, verify, reject/restore, commit and sync
end_to_end = completion_timestamp - arrival_timestamp  (including tools and retries)
~~~
多个GPU区间可能重叠，分母以完成事件并集/关键路径及全部 wall 时间分别核算，不用合批各成员GPU时间相加。对于每轮已消费/输出/拒绝尾部分别记录，整轮prompt lookup等来源单列；plain也是一个 action，不强制投机。以已知前缀与过去统计确定策略，绝不以当前随机抽到的token选择本位proposal。长上下文策略基于本机实际成本，而非Fermion32K阈值；切换若需要重建草稿历史，将该成本完整计入，选择器滞回/冷启动探索需独立实验。

- [ ] CPU shadow replay：只在自身合法采样、原始输出质量不变条件下比较 fixed plain、现DSpark、DFlash2、现自适应、加入 plain 的工作负载分桶crossover。利用已存在 T32/T60/W1 回执；缺实际alternative arm标未知，不捏造计时。对预约长度/程序形状有未测格先不做线上选择。
- [ ] 若候选同路径净有效token/模型时间的乐观加权收益不足5%，停止。高频代码复制可能投机获益很大，但math/prose较低；各业务类别以固定真实比例加权，不以structured作为全量。观察策略在不同到达相位、更换上下文和拒绝后不会频繁振荡；预注册hysteresis窗口，不能在确认集上调参。
- [ ] 当前真实单卡Inkling串行可先测试单流上下文/任务选择，两个queued子代理记录排队与等待，不称并行。多槽/驻留和graph batching仅在NR01通过与v524 13进阶条件成立后，才使用新增B=2/3/4真活跃实验；保持原生R3/R2 state IDs，不复制Qwen4 GDN或QSA结构。
- [ ] Compare：主160K/196K/200K上下文+两个8K/32K短任务、单流、真实同时到达及固定错开、闭环子代理返回、工具耗时变化、冷启动、取消；每种主场景至少30 paired执行，样本不足仍为pilot。首段TTFT、首段后最长无文本间隔、每个角色P95、aggregate completed output、每解墙钟与任务质量同门。原 v523的328ms问题避免仅加速短任务初字而让中间静默恶化。
- [ ] 正式候选同到达有效token/ms建议≥+3%且实际每解/尾延迟不过退，使用v524各角色质量及C32 H4门。如因长会话缺草稿历史重建、显存超量、投机整体慢于plain或背景饿死，立即回已有策略。仅历史差分不构成真实并发收益。

### 8.3 资源与连续性

草稿权重130MiB并非草稿占用，原生DSpark/DFlash2每层状态、卷积、head/selector、graph工作区均计量。若plain与spec切换，已提交目标历史合法但 draft历史缺失需要重建/安全忽略；禁止伪造缓存或跨R2/R3借状态。有效的多会话需保留执行身份/slot/generation、own-history、主会话保护和真实容量增长。不为吞吐减少主会话上下文，不静默将xhigh降为medium。采用前一份 Kaze报告中的KE00/02/03接口与回执，避免重复建设。

## 9. NR06 — 分层、按访问类型的 Fermion-KV 启示

### 9.1 事实、基线与容量计算

官方 [Fermion-KV](https://www.fermionresearch.com/models/neutrino-2/) @131072 tokens、M5：
| 模式 | KV decimal GB | 总RAM | 相对作者FP16 |
|---|---:|---:|---:|
| FP16 |4.48|9.9|1x|
| Balanced |1.01|6.5|4.4x KV缩减|
| Compact |0.85|6.3|5.3x KV缩减|

报告6/6 needles（10%–95%位置），65K ×1.85 prefill、×1.35 decode vs FP16。另4个7–8B全注意力模型40篇16K文档平均KL .0021、Qwen3-8B H100 vLLM与 BF16/SealKV 对照；它们不是 Inkling 跨遍KV质量证据。0.3.40 NVIDIA fkv5宣称比4-bit 131K再省15%，只测针检索/recall。现在核心算法与运行核为编译二进制，官方承诺 standalone 技术发布，未公布真实 per-visit/precision 格式、是否低秩或跨层共享、后轮误差；不能猜为某种已知KV量化结构。已安排短期源码发布复查，只有真实技术源与授权/SM89相关才推进。

本地原生 Inkling 理想F16 KV每slot/位置=2×8×128×2=4096B。R3 8全局，40SWA ring1024；R2 6全局、30SWA。不能将每个物理层缓存合并：相同权重但各visit写入的不同历史。无RoPE，学习的位置bias与scale必须匹配。按每遍结构、F16局部环理想预算，以下只计主要KV本体（不是整卡）：
| 目标 | global @131072 F16 | global @131072 FP8 code only | global @204800 FP8 code only | SWA理想F16固定 |
|---|---:|---:|---:|---:|
| R3 |4.000GiB|2.000GiB|3.125GiB|160MiB|
| R2 |3.000GiB|1.500GiB|2.34375GiB|120MiB|

[事实] `inkling.rs` 中容量超过 132,096 时全局层强制 KV8，更小容量按 `ASTRAL_KV8` 的实际生效状态区分 FP8 和 F16。按 205,824 容量、每 global visit 每行 2,112 B 含尺度，R3 计 3,316.5 MiB，R2 计 2,487.375 MiB。加下述实际 SWA 环分别为 3,796.5 和 2,847.375 MiB，不含草稿与临时区。

现有T17真实SWA行=W+max(tmax,8)，tmax2048时3072行，即R3局部480MiB、R2 360MiB，不要拿理想1024低估峰值。应从当前实际layout再算。T44 FP8 global使用 E4M3 和每(position,kvhead)各plane FP32 scale，K/V scale若各8×4B，共64B/slot/position，R3总512B/token，131072额外64MiB、204800额外100MiB（按实际loader核对是否分plan）。QSA是Qwen4特有，Inkling不同的 global相对位置读法不能借QSA sparse index省字节。

所以作者FP16 4.48GB接近本地原F16理想量级，但本地 200K 档已有 FP8 global；0.85GB vs 本地FP8局部/全局会有不同字节分母、workspace及换cache条件。不能说本项目再省5.3倍。一个初筛假想：204800×8全局slot×1024B（K和V各4-bit）=1.5625GiB仅codes，相对FP8 codes省1.5625GiB；scale side data、局部环、对齐、codec decode staging、临时verify、workspace/映射另计。如果把高精尾256/1024 tokens单独计算，总量增加与层数和dtype差相关，实际容量仍按全卡峰值和页粒度核算。跨visit末遍共享不能算无损容量。

### 9.2 优先保持语义的低成本可证对照

同 v524 §17b / R4：跨遍共享全局历史尚 NOT_RUN，R17 A1 R2预填后填R3 cache 在3档KL超4.6–12.4倍；因此不能由Neutrino-KV宣称“共享KV才是压缩”。KVarN+Precision Tail/LastKV等已规划，优先复用其同精度高尾、冷页、读写区分夹具；本专项不另建缓存引擎。

沿用[既定 KV4 重开条件](../../../ledger/research/20261203/kv-and-loop-followup.md)。T53/T60 在 ≤200K 的真实任务中证实因显存不足失败，或同身份的 ≥128K 负载实测 decode 占整请求墙钟至少 30%，才进入低精度候选。与 T61 共用一次合法采样，先保留 KV8 的 V，比较 KV8、普通 K4、K4 加因果均值、BMS 和同预算 RotG4，再单独考虑 V。现有 `Session::probe_report` 拒绝将 KV8 当 F16 读取，缺原始张量时标待采，不用 F16 读数替代。

| 臂 | 固定/改变 | 说明 |
|---|---|---|
| K0 | 同原生 R3，按实际容量记录 global dtype，SWA、草稿与状态不变 | 200K 强基线为 FP8，短参考单列 |
| K1 | 同精度可逆，减少无效映射或临时工作区/恢复 | 第一优先，不改读值 |
| K2 | 仅全局 K 或 V 的独立合法低精码，其他保留；各pass仍独立 | 仅容量触发后的小样本研究；先原始CPU reference |
| K3 | 与K2同等字节下，最近FP16/FP8尾部或敏感visit保原精度 | 等预算对照，通过近期状态/近名质量才推进 |
| K4 | R3不同writer/reader/跨遍共享的研究性干预 | 不是K2/K3同义，须v524 17a/b 匹配own writer/reader 及R4重开条件 |
| KF | Fermion-KV公开后，审查具体论文/代码与许可 | 作为独立参考，确认SM89/模型语义兼容才测真实内核 |

- [ ] NR06a 原味R3：逐visit记录SWA/core full、最近窗口、远处访问的实际shape及物理页、草稿KV、checkpoint、graph和copy峰值。采样16/32/64/128/200K；确认该模型需要多会话/更长上下文、现FP8是否真成为瓶颈。没有容量或延迟压力不开发新codec。
- [ ] NR06b 保留索引/相对位置bias、attention mask、K/V和输出控制顺序，先在 CPU 短输入独立参考中测 K-only，确认有额外价值后才另做 V-only 与 K+V；每访次不能跨遍 alias。测128/1024、8K、32K、128K、204800，窗口边界W−1/W/W+1、ring wrap、量化分组尾部、长文同名和反事实；先forced同输入比较下一logit/首错，再各臂独立自由生成，不能共用高精teacher的历史。
- [ ] NR06c 同字节原始尺度、关键visit保护、滚动尾部的消融；k8/v4等只是候选，不等同 Fermion-KV算法。指定每新格式flatten/pack/scale/zero/NaN/rounding/mask、cycle pass identity、HF原生结构。核实Fermion公开后是否真可复用/是否与当前本地量化读取已有重复；保留许可边界。
- [ ] NR06d 真实GPU关键路：pre/post state码写/读、低bit unpack/dequant、softmax/FP32累加、尾部提升/降档时机、rollback和回迁；active read与cold snapshot区别，实际H2D/传输量/重复页。目标是实际新增可用context/会话或真实延迟节省，切勿压缩后再频繁拷全 cache 赚账面。
- [ ] NR06e 要保持主+2子代理的合法容量、精确恢复、基本质量；若低精增加反复计算/误检、长文near-name变差、loops/工具闭环损伤、草稿让步无法继续验证，不进生产。低精但同档允许语义变化的需更严格质量门。没有真实SM89数据与许可前，停在CPU/reference与容量账。

## 10. NR07 — 黑箱对照、复读和工具闭环的反例

### 10.1 两类不同循环

模型 latent R3 是固定网络访问；长输出复读/工具循环是行为事件，要分别记，断路器只能约束后者。Fermion 早期官方发布报告11689评测0无限复读，但服务与Collider 有护栏。0.3.37记录切重复thinking/工具参数并补缺参、0.3.40修复普通代码思考误截，HumanEval+两个seed提升0.6/3.1pp。不能把0复读全部归因量化或反过来说全靠护栏；版次不同。用户之前遇到>70K鬼打墙，真正的可借鉴是同原始/修复/护栏后的明细验收。社区 [HF discussions/18](https://huggingface.co/FermionResearch/Neutrino-2/discussions/18) 报相同工具/反思重复164轮的多轮体验，非官方评测复读指标，作为回归线索而非证明新版本失效。

Collider v1.0.14 [agent.py#L760-L772](https://github.com/FermionResearch/collider/blob/32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89/collider_cli/agent.py#L760-L772) 禁执行 finish_reason=length 截断且 JSON不完整的工具参数；[agent.py#L839-L859](https://github.com/FermionResearch/collider/blob/32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89/collider_cli/agent.py#L839-L859) 对同工具+同规范参数+相同结果每回合重复第3次提示、第5次停止，变化结果不触发。 [client](https://github.com/FermionResearch/collider/blob/32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89/collider_cli/client.py#L230-L252) 是Chat Completions SSE，最新版Fermion server支持Responses不等于CLI用Responses。用户已有Pi/Codex，不再造Agent CLI/Context Engine。借测试理念，确保自有engine/harness对截断/工具终止的真实语义边界。

第三方游戏测试441次工具调用无工具名/参数格式错误，但Godot272次中94次执行错误；编译通过的两扇门实际打不开，自动12/18应改实际10/18。Unity单例编译也不能保证加载自己的存档。它提示本机v524任务判分器的行为校验比BFCL更重要；没有同机原版Inkling，不将失败全归因超低比特。版本0.3.28早期结果不能作为0.3.42表现。

### 10.2 评测操作合同（仅后续授权）

用原版A1、合法自研R2/C32对照、Neutrino黑箱各自运行，模型名、版本、上下文、活跃数、effort、显存、实际生效草稿和token版本固定。对不同模型用其合法tokenizer/template，相同问题内容/工具定义/资源预算，既报告实际token也报告真实任务时间。不能以Neutrino默认medium 4096 vs用户xhigh直接判能力；高努力预算分别报告，必要时按最大tokens/等墙钟曲线。0.3.42的短窗/NVIDIA真实spec行为与公开卡口径差异需要记录该次实际执行。若黑盒不提供logprobs（官方API不支持）就不得假装能获得JS/KL，采用公开输出与执行结果，不能从其他工具补全内部真实分布。

- [ ] 在可公开合成sandbox运行工具fixture：缺参/半截JSON/JSON合法但副作用不对、编译成功但实际行为失败、顺序依赖、同名工具参数不同、同参数结果改变、同参数重复失败、服务器取消，避免重复真实破坏性操作。
- [ ] 区分自然成功、自然错误、重复生成触发、工具循环触发、强制答案/摘要、服务器补参、截断、取消、客户端协议失败，后三者不能包装成自然模型能力改善。JSON格式合法、工具执行合法、执行后世界状态符合目标，是三道门。
- [ ] 对>70K/128K/接近各自cap多轮真实agent做只读场景/安全模拟，输入长度与turn count分桶，测首次错误、复读、重复工具结果、剩余token budget、任务实际成功和seconds/success。原版R3与C32 own history对照，Neutrino仅外部黑盒。若其cap不同，单列不能完成的场景，不静默缩短原任务来对齐分数。
- [ ] 若外部模型竞争力足够，可以提出单独可选实验服务建议，但不得以本次研究授权直接安装或改用户本机、开启网络服务或发送生产代码。外部运行仅自有公开/合成数据、许可合规。测评输出与自家训练集物理和逻辑分离。指标报告而不把某条 Neutrino输出当作 teacher label、蒸馏或搜索优化模型权重。

## 11. NR08 — 组合前先各轴成立，统一验收与实施顺序

### 11.1 计划矩阵

| 工作包 | 最小产物 | 依赖/顺序 | CPU准备/预计工程量* | 继续条件 |
|---|---|---|---|---|
| NR00 | 资产、许可、split、run manifest | 无 | 半日–1日 | 完整可追溯 |
| NR01 | 原生 R3 冷算、条件续接和 C32 整题 | v524 §13–14 | 1–3日及既有GPU窗 | 热续接单验状态与成本，冷算 C32 走 H1–H3 |
| NR02 | 同字节cross-pass sensitivity report/一个候选 | NR00；R3基础、§17d证据 | 2–5日，先CPU/小组 | 等预算强对照质量阳性 |
| NR03 | 独立合法codec的单核最小shape | NR02过门+容量/速度机会 | 3–7日/一种kernel | 加权端到端收益且实际预算 |
| NR04 | 自身轨迹特征/FC、四路mix、窗口独立 | §14质量、§15历史负例 | 1–2日离线+条件2–5日 | 留出净接受+H4强R3 |
| NR05 | plain作为行动臂、真实负载crossover | NR01；单流先影子 | 1–2日离线，在线视证据 | oracle≥5%，线上≥3%且尾延迟 |
| NR06 | 原精度 KV 页账、条件 K-only | KV4 既定重开条件，KF 另需源码和许可 | 1–3 日准备，GPU 条件窗 | 容量、质量、恢复一起通过 |
| NR07 | 黑盒测评规范/工具负控，不作教师 | NR00，真实测试需用户授权 | 半日–2日 | 合法、真实副作用验证 |
| NR08 | 仅已过门单因素的交互/部署审查 | 单项分别过门 | 视质量确认量 | 强基线、每解成本、资源与回滚 |

*为工程量级不是运行承诺。单卡测试每次一个候选，各CPU模块可独立准备；不抢v524现有任务、不申请/启用外部GPU、不擅自停生产。已有等效回执直接复用；大规模训练需新的资源授权，尤其历史A100训练大于4090显存。

### 11.2 交互设计

- 先固定R3 native baseline Q0。量化候选 Q1 在R3独立质量/成本过门；C32 D2 在原来Q0上的整题H1–H3过门。
- 方差/交互先测 (nativeR3,Q0,plain)、(R3,Q1,plain)、(原R2,Q0,plain)、(R2+C32,Q0,plain)、(R2+C32,Q1,plain)。若想归因 C32与量化交互，在同R2上完整 controller原/增量 × quant原/候选 四臂，加原R3基线；不能用不同深度代替两个因子。
- 草稿比较仅在每一稳定目标内部固定目标分布与自己的合法历史，选 strongest draft；SWA和globalKV不改、词表/selector固定，随后独立加负载控制。不同目标隐藏state不可直接共享，cross-depth tap 需重适配及数值门。
- KV方案在固定目标/草稿路径独立测试，因容量/质量检验单项过门才加。若组合共享码和窗口有交互使质量/尾延迟变差，停组合保留通过的单项。外部黑箱不参与组合训练，只在相同外部任务上竞争性比较。

### 11.3 统一验收

1. **有效性先行：** 真实运行身份、标记与执行路径、题面/初态/工具环境、预算、样本集合完整；旧版本数字不能冒充新模型，运行时没有使用草稿不得计spec结果，没覆盖的shape标INCONCLUSIVE。模型文件、GPUresident、峰值(VRAM+RAM/工作区)、每轮DRAM读取分开；实际回退必须记录原因。
2. **数值及状态：** 原有bitwise变更要求固定输入、逐token/stop/next state、无错误提交、SWA环绕/绝对相对位置准确、各pass及slot不串。数值差异依既有合同升级真实real2，行为差异 real3（每臂55题至少3遍，若不是Qwen4且题域不同按Inkling协议预注册）。采样不同无偏算法须证明分布与残差/停止、不能逐种子等同就宣称相同trace。
3. **相同条件 ABBA：** 固定回放自比A/A、B/B 0.99–1.01才读速度；宣称性能改善点估≤0.99且95%上界<1；重构建议耗时比上界≤1.005。只作CPU模型诊断的候选不宣称GPU速度。诊断带probe、不带probe正式速度分开。
4. **任务级质量:** 预先冻结现有强基线和题本。C32 H1对原生R2 +3pp且下界>0，H2 对开发集锁定的最强等参或校准 R2 的配对 95% 下界>0，H3对R3下界>−3pp，任一域下降超5pp阻止部署复核。其他权重量化/草稿行为变更，以同目标/同预算的质量非劣95%下界≥−3pp为建议；真实长文、复杂工具、near-name/多跳等严格专项不以宏平均掩盖。所有格式、工具动作、采样、文本复读、超预算失败保留。
5. **统计：** 世界/题簇为独立单位，全部重复/反事实成组做paired bootstrap 10,000，报告CI、discordance、修复与反转；不要把每token、每visit、多样本重复视为独立题。约48世界pilot不能证明小幅非劣；若discordance约10%、−3pp非劣 margin，独立确认数需基于先导方差重新计算，不能照搬。若证据不足保留未定。
6. **时间与容量：** 每解成本=sum all attempt wall/success，零成功无限；模型、prefill、草稿、接受/拒绝、工具、队列、重试与付出的失败时长分项。H4 R2+C32最佳草稿 vs最强R3 draft，每解wall ratio95%上界≤0.90、端到端P95比上界≤1.03；独立容量候选保上下文、默认思考级别、主子进展，不能少答/静默截断来达成。显存真实峰值与可用上下文一起测而非磁盘大小。
7. **回滚及安全:** 所有新能力 opt-in、默认不启用，独立分支/固定资产；无法兼容状态直接拒绝或从合法边界重建，禁止复用旧图/旧KV；候选 drain、恢复原 binary/asset/preset/identity，原始模型与资产不覆盖；未经用户授权不操作生产。没有通过某项复验则停止该候选，不换不等价的弱基线。

### 11.4 实验记录模板（示意）

~~~yaml
experiment: NRxx
route_stage: "v524 13-17"
engine_sha: actual
ledger_sha: actual
model_identity:
  original_asset: actual
  license_provenance: verified
  quant_bytes_and_format: actual
  loop_visits_and_control: actual
  state_and_draft_layout: actual
data:
  calibration: own-authorized-only
  dev_world_ids: ...
  sealed_confirm_ids: ...
effective_runtime:
  preset: actual
  graph_path: actual
  real_active_sequences: actual
results:
  bitexact_or_declared_numerics: PASS | FAIL | INCONCLUSIVE
  task_quality_interval: ...
  actual_peak_memory: ...
  seconds_per_success: ...
  p95_ratio: ...
  candidate_path_and_drop_counts: ...
decision: GO | NO_GO | DEFERRED
rollback: original model/config/build; incompatible states invalidated
~~~

未测的值标明未测，不填0、不可将外部结果作为当前实测。题集与生产私有内容不导出。先确保所有硬边界才解释加速。

## 12. 结论及参考资料

**最值得优先的方向** 是固定总字节、同一物理权重只存一份，判断“跨遍误差传播和真实路由边界”是否比一般频率校准更能指导保精。第二是按循环出口提取配套特征、使用自己的 C32/Inkling目标拟合草稿，先FC与现有最强R3基线，而不是买一个131MB头直接接入；第三是按真实同时活跃负载选择plain/DSpark/DFlash2，原生R3续接是先决条件。KV则在确有压力且公开机制或合法独立候选可复现时才开工，保留原生分遍缓存和正确性。第三方解析为研究机制提供证据，但是并不提供 Fermion官方编码训练、原生SM89或通用质量结论。

必须维持原始 C32 的训练与发表计划，避免污染自主数据/授权；不要新开发 Context Engine 或代理harness；Qwen4 生产保持现状。本报告没有任何GPU新实测，不构成自动实施授权。

参考索引（核心版本固定，执行前重新核实）：
- [官方发布](https://fermionresearch.com/research/neutrino-2/) · [固定Neutrino模型](https://huggingface.co/FermionResearch/Neutrino-2/tree/1c3d929300a9c4629a469b33ca6c247f81939990) · [固定draft](https://huggingface.co/FermionResearch/Neutrino-2-Draft/tree/3fe722ca90d186221731f2a438c72f28e44756d3) · [官方许可](https://huggingface.co/FermionResearch/Neutrino-2/blob/1c3d929300a9c4629a469b33ca6c247f81939990/LICENSE.md)。
- [官方changelog](https://www.fermionresearch.com/changelog/) · [Quickstart实际内存](https://www.fermionresearch.com/docs/quickstart/) · [PyPI.42](https://pypi.org/project/fermion-research/0.3.42/)。
- [社区Vulkan格式](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/FORMAT.md) · [README实测](https://github.com/danslo/neutrino2-vulkan/blob/82695989d15dcdacbbb5affe2db4de67a5612c1f/README.md) · [转换器与license](https://github.com/danslo/neutrino2-vulkan/tree/82695989d15dcdacbbb5affe2db4de67a5612c1f)。
- [Collider](https://github.com/FermionResearch/collider/tree/32c1e0e2fedb5daf1dc30f8d0fb17d9b065fbf89) · [测试RTX4080](https://miyagadget.page/en/blog/2026/12/25/neutrino-2-rtx4080-claims-check-en/) · [4090真实游戏Agent](https://ai-game.dev/blog/neutrino-2-local-ai-agent-godot-unity)。
- [Thinking Machines官方Inkling](https://huggingface.co/thinkingmachines/Inkling-2-Mini) · [用户引擎](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) · [v524路线](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/projects/research/1226/README.md) · [模型台账01](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/01_model.md) · [任务台账07](https://github.com/lkyprogramer/CodexGame/blob/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0/ledger/docs/07_tasks.md)。
