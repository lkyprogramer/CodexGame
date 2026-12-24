# DFly2.1 × Qwen4 × Inkling：目标 KV 与稀疏索引共享专项探索（RTX 4090 / SM89）

**版本：** 2026-12-24 v1.0；独立研究合同、供后续 Agent 执行，非已实施改造。  
**目标：** 在不改变权威目标模型、现有生产及循环执行语义的前提下，判断是否能借用目标模型已经算出的历史 K/V 和稀疏选择，提升草稿连续接受长度、降低草稿摄取/解码时间和固定状态占用。  
**范围：** 两条相互独立的候选路线：Qwen4-35B-A3B 原生 QSA；Inkling-2-Mini 普通/可变循环深度。优先离线判定，不把 GPU、Colab 申请、生产停机或权重训练视为本报告授权。  
**审计：** 4 路 GPT-6.2 Astra Max 并发，分别审查上游运行时、Qwen4、Inkling、训练；主报告交叉核验固定源码、台账、模型配置与公式。  
**标签：** [事实] 指公开可复核证据；[推断] 为本项目估计、假设或待验证设计；[待测] 为尚未执行的验收。所有速度均区分 target 单跑、强草稿基线、单请求、并发、prefill、decode、完整任务墙钟。  

> **给后续执行 Agent：** 本文是探索路线图而非已接受的实现 PR。每阶段冻结合同、独立工作树、先参考测试后实现、完成验证后才允许申请后续阶段。可使用 subagent-driven-development 或 executing-plans 组织分步执行。原有 Qwen4/Inkling 计划和质量门优先；不提前重开已否决路线。

## 0. 决策摘要

### 0.1 最重要的结论

1. **DFly2.1 借用的是目标模型已提交历史的 KV 和上一有效行的稀疏选择，而不是把目标的下一轮预测直接复制给草稿。** 草稿依然有自己的可训练 Q/输出投影、FFN、短期块内 K/V；无独立随历史增长的草稿缓存。需要设计因果边界、索引稳定身份、临时槽与恢复。
2. **Qwen4 当前最大的机会是长文、工具调用、代码补充里的远程依赖提议，而不是省出几 GiB。** 现在的 DFlash2 是有界 2K 滑窗，生产 tmax=4096 时每会话草稿环仅 40 MiB。目标 QSA 本来就为每次 verify 计算 512 个四词组、加尾部，得到覆盖全历史的选择。把这一信号复用给专门训练的草稿，有潜力在不增加历史扫描数量的情况下让块草稿看到 2K 之外的远程相关内容。
3. **Inkling 不具有可直接复制的 QSA 索引器。** 它本来有不同访问语义的全局层和 SWA 层，权重虽共享但循环 visits 状态独立。可先考察从最终目标执行的一组已提交 SWA KV 读出，训练小型 draft query / output bridge，保留块内私有 KV；全局选点必须单独验证信息价值与成本。不能把 R17 跨遍替换失败重命名为本方案。
4. **不直接替换当前草稿，不训练目标主干。** 新旧模型几何、位置编码、量化、归一化、层号与状态生命周期不同；复制腾讯权重、未经训练的指针替换、用未来 token 的 index 或缓存、或者改变目标验证均不是路线。
5. **先 CPU/离线诊断，后训练，最后专门 SM89 原型。** 仅当目标历史选择的实际覆盖、同一 rollout 的提议质量与真实成本模型共同支持收益，才进行小规模训练；项目现有强基线、接受长度和 P95 为合同，而不是论文相对普通解码的倍数。

### 0.2 建议优先级

| 子项目 | 建议 | 可确认的直接意义 | 第一轮资源 |
|---|---|---|---|
| DF00 共同身份和无泄漏参考 | P0 | 检测最后已提交行/视图生命周期，拒绝未来及跨会话数据 | CPU，合成 |
| QD00a / ID00 已公开草稿资产资格门 | P0 | 先判兼容、真实接受与串行校正成本；无需从头训练 | CPU / 小型隔离参考 |
| QD01 QSA last-committed 索引离线覆盖 | P0 | 验证长文和工具远程命中，决定值不值得训练 | CPU分析＋少量隔离合成采样 |
| QD02 QSA-native 只读交叉注意力草稿 | P1（条件） | 同预算尝试提高可提交 token/round，独立于 target 质量 | 冻结 target，小型 drafter |
| ID01 Inkling SWA 同一 visit 只读 | P1（条件） | 测是否减少冗余 tap/FC/feed、亦有提议质量增益 | 先 A4/M R3，再 C32 R2 |
| ID02 Inkling 全局稀疏读 | P2（条件） | 若全局证据缺失才考察选点，不能直接假定免费 | CPU oracle＋候选索引 |
| DF05 真正 CUDA 多槽生命周期与部署 | P2 | 只有独立草稿已通过质量/ROI，才写/评审 runtime | 4090 独立窗口 |

## 1. 固定快照及本地约束

[事实] 2026-12-24 本次重新查询两条公开分支，固定：
- [引擎 main ef90d89626d868e135f58d31d1f5b62d1d42cdd1](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)；
- [CodexGame 4090-report cad6f5be75ca1976d15731c4b587316bb3f96709，v3.0.505](https://github.com/lkyprogramer/CodexGame/tree/cad6f5be75ca1976d15731c4b587316bb3f96709)，根目录 ledger/；v505 增加 A100 五方向探索和交接，不是新的 Qwen4 生产部署；
- [v503 最终部署回执](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md)：生产已使用上述 main，14/14 客户端、HTTP 12/12，部署仅换二进制；保留已训练 DFlash2 及配置；
- [RTX 4090 部署指南](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/qwen4/Qwen4-35B-A3B-Deployment-Guide.md)：24 GB Ada SM89（24,564 MiB 物理），Xeon Silver 4216、62.5 GiB 可用 RAM、PCIe3x16，实测 pinned H2D 约8.1 GB/s。生产 tmax=4096，已支持 Chat Completions / Responses，Pi/Codex 默认用户实际工作偏好 xhigh，模型上下文实际206,848；
- 当前本地 Mac 引擎检出分支的 HEAD 较旧，本审计直接按公开固定 SHA 阅读，不将它当作当前生产；台账本机与上述 SHA 一致。未读取生产保留请求/回复原文、私有草稿文件或权重，只读公开结构与实验汇总；
- 使用既有 24 GB 容量政策按实际任务压榨，不额外强制留 4GB；但必须保留真实运行时所需的工作区/驱动/图/瞬间峰值余量，以 allocator 的物理页计数验收而非逻辑 bytes。

**边界：** 当前只写独立文档。所有推荐 flag、结构类型和文件为建议接口，除注明已有者不表示仓库已实现。引用的其他 GPU 是作者实测，绝不等同于本机运行。

## 2. DFly2 到 DFly2.1：论文结构、真实权重与推理语义

### 2.1 首先区分三种资产

| 对象 | 草稿结构 | 历史来源 | 验证宽度 | 权重/索引特点 |
|---|---|---|---|---|
| DFly2 论文（2026-11-25） | 3 层 MoE，每层 128 experts，0.4–1.1B active | 成对目标 sparse MLA latent + 该层 index | 6 行实验 | DS-V4.1、GLM5.3、旧 Hy4；与训练同配置的 DFlash/DSpark 对比 |
| 上一代 Hy4-flash 发布物 | 5 层内置 drafter | target sparse KV/index | block 6 | slot0 fusion，hidden correction |
| Hy4.1-flash / DFly2.1 | 5 层 dense drafter，模型卡称约0.85B | target sparse KV/index | verify V=8，proposal Q=7 | fuse012，rank128×7 logit correction；有 confidence；BF16共享 head，官方 INT4 私有 FP8 head |

来源：
- [原论文 arXiv:2611.34776v1](https://arxiv.org/html/2611.34776v1) §3–5，特别 §5.1 和表4；
- [旧版 config 2c4299e](https://huggingface.co/tencent/Hy4-flash/blob/2c4299ecfbd53930f020d0ce4068d6682bf6e41d/config.json#L468)；
- [新版 BF16 config 0db3696](https://huggingface.co/tencent/Hy4.1-flash/blob/0db369642c550cab91645d0c4a6bc1739da2ac0c/config.json#L468) 和 [官方 INT4 config 2e1120e](https://huggingface.co/tencent/Hy4.1-flash-INT4/blob/2e1120e7a523a05f1092f066e565e0b55c6e887b/config.json)；
- [模型卡](https://huggingface.co/tencent/Hy4.1-flash/blob/0db369642c550cab91645d0c4a6bc1739da2ac0c/README.md)：target 155.5B 主干、63.5B Engram、42层、12 sparse MLA＋30 SWA、iHC、latent MoE。不能把该研究与普通 Qwen4/Inkling DFlash2 叫作同一模型。

[事实] 2.1 新版选五个 target sparse layers `[25,29,33,37,41]`（0-based物理层），同时用各自的 KV 与 top-k 索引；每层最多2048历史 token。配置含 `dfly_num_hidden_layers=5`、`dfly_intermediate_size=9216`、`dfly_block_size=8`、`dfly_mask_token_id=120009`、`dfly_sample_from_anchor=true`、`dfly_logit_correction_rank=128`、7 slots、`dfly_enable_confidence_head=true`、hidden correction disabled。INT4 同时有私有 FP8 output head 和量化 correction，而不是简单地把 draft 全体做 INT4。BF16 与 INT4 草稿键数量不同（91 vs 131，含 scales 等），不要拿键数推参数量。仍有模型训练资产而非推理框架中的算法开关。

### 2.2 数学解释：KV Share 和 Index Share 是两件事

设目标已经**真正提交**到位置 C-1，已知接下来要输入的 anchor token a = x[C]。目标上一次权威 forward 捕获第 L 层的选择 S_L[C-1]，并在历史页中有已提交 latent C^L[s]。每层 draft i 仅使用成对 L_i 的目的：

- 已提交历史读取：R_i = S_Li[C-1] ∩ [0,C)，去掉无效项；
- 草稿第 j 行可以再读取本轮从第0行到第 j 行的临时块槽；这个范围不是权威历史；
- 论文 Eq.6/7 的 MLA 数学：草稿自己的可训练 W_UK、W_UV 投影共享 latent，block 内新状态由自己的 W_D 产生；同一 attention 组合历史和块内表示。共享的是 latent 数据和选择，不是冻结目标的投影权重后照抄草稿；
- 原型 Qwen4 / Inkling 均为 GQA，不拥有这种 latent MLA；必须另设计数学上相容的 Q/K/V/O 语义，见 §5、§6。

**Index Share 的本质**：目标的权威 verify 无论如何也需要算 indexer；共享上次最后提交行原本的选点给下一轮 draft，省的是草稿自身的全历史重扫，又能读窗口外相关信息。它不会让目标跳过本轮 indexer，不会令目标从 994 kernels 自动少掉大量 launch，也不是把本轮未来 verify 结果偷偷提供给草稿。

**KV Share 的本质**：不为每个历史 token 在 drafter 里另存多层 K/V，也不用在 prefill/commit/restore 阶段为草稿重投影整条历史。但在本轮依旧需要 Q、局部 K/V、临时 buffers、共享视图和每会话的选择。是否省时间取决于基线是否已有有界/惰性草稿，以及新 gather 是不是更慢。特别是本地 Qwen4 已有 lazy multi-session feed；不能把作者原基线的“随全历史线性增长的草稿缓存”视为现有痛点。

### 2.3 源码级运行证据：target 页寻址、选点捕获与块内临时槽

SGLang [day-0 PR #61121](https://github.com/sgl-project/sglang/pull/61121)（核验时 open，固定 fork head `fcde9ef1921cc97766d78ec0750712a6bb995dc8`）：
- [hunyuan_v4_flash_dfly.py L50-L86](https://github.com/JustinTong0323/sglang/blob/fcde9ef1921cc97766d78ec0750712a6bb995dc8/python/sglang/srt/models/hunyuan_v4_flash_dfly.py#L50-L86)：DFlyExternalIndexer 返回已绑定选择行；HYV4FlashAttention 用 target_layer_id 寻址对应目标 KV。此为实际共享不是口号。
- [L296-L316](https://github.com/JustinTong0323/sglang/blob/fcde9ef1921cc97766d78ec0750712a6bb995dc8/python/sglang/srt/models/hunyuan_v4_flash_dfly.py#L296-L316)：绑定目标 embedding，如无自有 head 则共享 target lm_head；每层 external indexer 指向独立 draft_rows。
- [L329-L388](https://github.com/JustinTong0323/sglang/blob/fcde9ef1921cc97766d78ec0750712a6bb995dc8/python/sglang/srt/models/hunyuan_v4_flash_dfly.py#L329-L388)：verify 预分配 V=8 行；draft 使用前 Q=7 个未提交槽，借用真实 physical slots；不把这些当历史，graph 的 input/pos/out_cache_loc 与 Q 相匹配。build_draft_topk 要求 fused physical selection 后端。block 内不是“零 KV”。
- [dfly_utils.py L383-L451](https://github.com/JustinTong0323/sglang/blob/fcde9ef1921cc97766d78ec0750712a6bb995dc8/python/sglang/srt/speculative/dfly_utils.py#L383-L451)：capture 以 producer stamps 验证每个 index plane 在这一 forward 都更新，缺层时报错；每行将上一已提交选择的有效槽压紧，然后追加到本行的因果 draft slots，剩余列填 -1，维护 count。不能截取同一跨层共用临时 kept buffer 的最后一次内容当全部层。
- [dfly_worker_v2.py L339-L385](https://github.com/JustinTong0323/sglang/blob/fcde9ef1921cc97766d78ec0750712a6bb995dc8/python/sglang/srt/speculative/dfly_worker_v2.py#L339-L385)：accept/commit 后才从 accepted length 选择有效 target 行，保存下一轮状态。被拒绝后缀的 state/selection 无权产生新历史。存在 simulate acceptance 旁路，真实性能禁止使用。
- [vLLM day-0 #77374](https://github.com/vllm-project/vllm/pull/77374) 已合入 `a8a0566cc6225723bf522cc023754ee02259dda3`。[dfly_target_reuse.py L78-L172](https://github.com/vllm-project/vllm/blob/a8a0566cc6225723bf522cc023754ee02259dda3/vllm/models/hy_v4/common/dfly_target_reuse.py#L78-L172) 对成对 MLA、RoPE、布局、每分片头数、不同目标层、storage 指针、shape、stride 和 dtype 进行检查；它不是任意 GQA 缓存共享器。

**迁移取舍**：[推断] 在本机首版不要借用目标 verify 的可写物理槽。上游可以这么做，是因为专门实现了分配、覆写、顺序和内核约束。这里采用更保守的**只读历史视图＋小型独立的块内 scratch K/V**，target 原 verify 仍按现有 Session 执行并写自身状态。这样能单独验证历史共享的价值，避开和 FV/JB08 并发状态验证冲突。

### 2.4 论文实际收益：哪些证据真正相关

论文表6–9采用 H20，3层 MoE 草稿，同配方训练的 DFlash、DFlash†（限窗口）、DSpark 为强对照，不是本人的 RTX4090 定制五层 dense DFlash2；并发1采用多卡TP8（部分PD分离）。表10的 τ 是平均提交/接受长度（论文定义含目标生成位置），不能当成功率。

| H20 原论文（通用/长文/agent） | Full τ | 去掉 target top-k | 去掉 near window | 自有 cache（去共享） |
|---|---|---|---|---|
| DS-V4.1 | 3.57/3.62/3.75 | 3.14/2.76/2.95 | 3.45/3.50/3.63 | 3.46/3.34/3.37 |
| GLM5.3 | 3.56/3.67/3.91 | 3.42/3.10/3.34 | 3.57/3.68/3.86 | 3.46/3.18/3.43 |
| Hy4 | 3.36/3.46/3.76 | 3.31/3.12/3.13 | 3.36/3.45/3.77 | 3.32/3.14/3.17 |

[表10](https://arxiv.org/html/2611.34776v1#S5.T10) 对本机最有启发的是 GLM 每组4 token、top512，接近 QSA 分组。去掉 target top-k 对 GLM 的长文/agent τ 分别下降15.5%/14.6%，对 Hy4分别下降9.8%/16.8%；并非所有收益都由缓存容量产生。各消融是作者各自训练/配置，不是把同一训练权重临时关掉后的无损差异。

论文表8–9 单请求 relative-to-AR 的 speedup：
- 通用 strongest baseline 到 DFly2 的 decode 增益由作者汇报约2–6%；长文本约6–18%、agent约12–30%。单看原模型无草稿倍数会严重夸大本机收益。
- Hy4 通用 DSpark 3.20× → DFly2 3.34×，约+4.4%；agent DSpark 2.63× → 3.41×，约+29.7%。端到端（包含冷 prefill）agent 1.55× → 1.67×，约+7.7%。
- 高并发 +28% 短文、+62/+81% 两个64K集合，是 DS-V4.1 在同每用户速度下、DP8/EP8/多 prefill 实例环境的吞吐数据；不是 RTX4090 的一主两子，也不是 Hy4.1。
- 论文 §3.3 测 158,638 个 DS-V4.1 长文 blocks，上一行 top512 在后续行保持约0.9 mass coverage；最后较深层 slot 约0.8。该研究用目标自身选择（不是任务正确率），正好可提出 QSA 的可复现实验，而不是预设 Qwen4 也有同样覆盖率。

[论文 §3.3/§5](https://arxiv.org/html/2611.34776v1#S3.SS3)；[表8](https://arxiv.org/html/2611.34776v1#S5.T8)；[表9](https://arxiv.org/html/2611.34776v1#S5.T9)。作者公开图表不能证明 2.1 checkpoint 的独立训练收益，更不能替代用户的 Pi/Codex xhigh 同任务消融。


### 2.5 Q/V decoupling: 为什么新草稿仍有串行成本

[事实] 在新版实现中，proposal 先以 [anchor, mask×6] 的七行运行一次 block backbone，产生七份 base logits/hidden。fuse012 把上次最后提交的目标 hidden 与真实 anchor embedding 的融合向量输入前三行；再按位置用前一个实际 draft token 的 embedding 进行低秩 logits 修正并选择下一候选。这部分逐槽推进（不可把七个经过修正的分布当完全并行独立）。verify 仍是 anchor＋7 draft = 8 行。confidence 只帮助决定预算，不授权跳过 target 验证。[PR #61121](https://github.com/sgl-project/sglang/pull/61121) 的上游 H200 TP8 例（2048输入/1024输出）中 GSM8K-200 BF16/INT4 接受长约3.57/3.52；没有同机DFlash2强基线对比，不能解释成 DFly2.1 已证实更快。

[vLLM dfly_speculator.py L89-L138](https://github.com/vllm-project/vllm/blob/a8a0566cc6225723bf522cc023754ee02259dda3/vllm/models/hy_v4/common/dfly_speculator.py#L89-L138)；[原生 dfly.py L212-L302](https://github.com/vllm-project/vllm/blob/a8a0566cc6225723bf522cc023754ee02259dda3/vllm/models/hy_v4/nvidia/dfly.py#L212-L302)。[官方 SGLang cookbook 对宽度/采样限制的说明](https://github.com/sgl-project/sglang/blob/2e2d7911e9e35f3ab026b5f7f285c1cd78d46bb0/docs/cookbook/autoregressive/Tencent/Hy4.1-flash.mdx#L115-L118) 目前明确 greedy only（T=0 或 top_k=1，grammar/严格工具调用禁用投机），不证明本机 xhigh 温度采样质量、工具或独立 q 验证。不同后端代码允许/禁用路径可能不一样，加载时务必核实实际 Q/V trace。

## 3. 重要新增：已有 _专门针对两个目标模型_ 的公开草稿，而非必然从零训练

在本次调研中动态搜索 HF 资产，检查真实文件列表、config、公开自测记录及发布日期。全部只读元数据，没有下载任何模型权重。以下四组均已在 12/24 之前发布，并非未来项目或含一个文件名的空 repo。三条路线应先做已有权重适配价值评估，再决定是否需要训练。这是本报告相对前序调研最有决策意义的发现。

### 3.1 Qwen4：shisuiki DFly2-KV v2 —— 兼容性参考首选

**固定资产：** [shisuiki/Qwen4-35B-A3B-DFly2 @7b2a88dc20f2252d63f7c4bf3924366806e730f7](https://huggingface.co/shisuiki/Qwen4-35B-A3B-DFly2/tree/7b2a88dc20f2252d63f7c4bf3924366806e730f7)，Apache-2.0；文件清单示 894,694,184 B，99 tensors，447.34M BF16 参数；作者 SHA256 `d6b44dc7649cc07630b544d5e867206f5777c00abf44e23cecb9e6145bd897c8`（实际下载后重新验，不把作者值作已计算的哈希）。包含公开 reference_model.py、Triton kernels、eval JSON。底座支持的是 Qwen/Qwen4-35B-A3B，训练轨迹来自 BF16、FP8、UD-Q8_K_XL；并没有证据已经适配你混合 GSQ-RCO/Swift attention/FP8 QSA + custom head。

| 架构项 | shisuiki v2 | 用户当前 DFlash2 |
|---|---|---|
| target 输入 | 上一提交位置 4×2048 pre-mixer HC 分支，压为 HC3，带 low-rank b3 adaptor | 多 tap 的 attention-input feature concat，FC+RMSNorm |
| 历史 | QSA L23/27/31/35 + correction L39 | 5层 independent SWA2048 ring |
| Q/K/V | 16Q/2KV, D256，partial RoPE .25，target post-RoPE KV | 16Q/2KV, D128，草稿自己投影 KV |
| FFN/控制 | 4层 I8192 与3流 hyperconnection，Stage C I4096 corrective | 5层 I6144 与组卷积，候选 top16 selector |
| 块内语义 | A/B 非因果 mask block，C逐槽纠正；8行 | 现有 causal draft + lazy rows |
| mask id | 248319 | 248077 (公开发布版) |
| 输出 | 共享 embedding / LM head；独立 correction | 65,536 Q8+NVFP4 混合 head 与本机抽样分布 |

[config](https://huggingface.co/shisuiki/Qwen4-35B-A3B-DFly2/blob/7b2a88dc20f2252d63f7c4bf3924366806e730f7/config.json)；[reference_model.py draft_one_block L879-L947](https://huggingface.co/shisuiki/Qwen4-35B-A3B-DFly2/blob/7b2a88dc20f2252d63f7c4bf3924366806e730f7/reference_model.py#L879-L947)。4-stream pre-mixer 是不同的输入位置与 shape，不是现有 tap 简单拼起来就能替换。Stage B 非因果不意味着泄漏真实未来 token（必须固定为 mask / 内部合成 rows）；不能使用当前 causal 同一前缀子块性质无条件迁移到 C3；Stage C 有七次串行校正、LM head，可能成为比缓存更重的 SM89 瓶颈。

公开 [模型卡/评测](https://huggingface.co/shisuiki/Qwen4-35B-A3B-DFly2/blob/7b2a88dc20f2252d63f7c4bf3924366806e730f7/README.md) ：
- 6 个数据集 FP8 teacher 共190 calls，AL T1=4.383 / greedy=4.517；11域84 calls T1=3.288 / greedy=3.829，long_code 和 long_doc 约5–20K。真实对比要用自己的任务，不能把6域表现套到长文 coding。
- 同100 anchors、同 teacher、γ=7，v2 3.669/3.440（T1/greedy），原生 MTP-1207 **3.796/3.530**；这个证据说明“无长期草稿 KV”并非必然接受更高。无本机 4090/GSQ-RCO/xhigh 长文 wall 的证据。
- 参考实现的许可与模型本体分别检查，若复用代码必须固定对应仓的 LICENSE、保留 notices；不得执行下载仓内未审核脚本。

**行动：** QD00a 首先只读做 shape / vocabulary / tokenization / target precision 与 correction contract；若必要，隔离 adapter 校验 py reference，评估完整上游模型是否值得 SM89 重写。不能试图直接用 `GpuDraft::open` 加载：schema完全不同，强行重命名 tensor 完全错误。

### 3.2 Qwen4：Aktor DFly2-QSA —— 长文接受的科学对照

[aktor-lab/DFly2-QSA-Qwen4-35B-A3B @2e61637d692bf9c35c1d5364430219681c9704d5](https://huggingface.co/aktor-lab/DFly2-QSA-Qwen4-35B-A3B/tree/2e61637d692bf9c35c1d5364430219681c9704d5)：bf16 asset `drafter_best.safetensors` 763,446,802 B、5层、QSA [23,27,31,35,39]、D256、partial rotary、interleaved MRoPE、mask 248077、output gate、confidence head、attentive correction、block8。权重381,719,553参数、Apache-2.0 LICENSE。当前模型仓只含权重/config/quant_config/哈希/报告/图片，未包含作者参考推理源码或可执行runtime；未定位报告引用的公开运行仓。因此只能作为检测面和条件性后备资产。

[技术报告](https://huggingface.co/aktor-lab/DFly2-QSA-Qwen4-35B-A3B/blob/2e61637d692bf9c35c1d5364430219681c9704d5/TECHNICAL_REPORT.md#L155)：B200 180GB 上训练，提出在128K保持 τ=3.6211。应严格读其局限：DFly2-QSA 是199份冻结 greedy rollout 的 offline replay；DFlash2/MTP 是200份 live SGLang；fake-FP8 回转 BF16；没有 live speed 或本机 4090 A/B。56.528 active GPU hours 仅报告研究阶段特定工作，不是可外推单卡训练成本。候选适合作为远端证据与 oracle 上界的优先参考，不代表 3.62 可以直接压过本人的现有 DFlash2。

**两者谁先？** shisuiki v2 有实际 reference modules/多域 live AL/固定 config，先做资产与 ABI 诊断；Aktor 有长窗离线反事实及更近 QSA 五层结构，可用作128K差异诊断和备选，但先核查原实现、许可证、序列条件，不为了复现单张 B200 的训练过程而投入新的 GPU 时间。

### 3.3 Inkling：shisuiki 的三层草稿和 OceanZ 冷却版

**首选公开资产：** [shisuiki/Inkling-2-Mini-DFly2 @234bad5b12c39da6ebb77dae31395998c2cc978a](https://huggingface.co/shisuiki/Inkling-2-Mini-DFly2/tree/234bad5b12c39da6ebb77dae31395998c2cc978a)，320,368,336 parameters、640,744,408 B BF16。cfg 3层、24Q/8KV D128；R3 的 epilogue physical20、23、22，两个 local SWA1024、一个 global；relative bias、sinks/log scaling、MTP fusion + attentive correction，block8，**非因果的 mask block**。不持久保存独立 draft KV/conv，不表示全局 attention 是稀疏的或免读取。

作者 [模型卡](https://huggingface.co/shisuiki/Inkling-2-Mini-DFly2/blob/234bad5b12c39da6ebb77dae31395998c2cc978a/README.md)、[HANDOFF](https://huggingface.co/shisuiki/Inkling-2-Mini-DFly2/blob/234bad5b12c39da6ebb77dae31395998c2cc978a/HANDOFF.md)，48-visit BF16、15道题、1K–30K 的同 prompts：原 native DSpark7 τ=3.050 → 3.645(Greedy)，3.228 → 3.722(T=.6)。长12–30K τ=3.871→4.486/T0、3.729→4.549/T.6。服务吞吐来自另一个4×V100配置，不能把 acceptance 当 4090 speedup，**且未与本地更快 DFlash2 同窗对比**。数据声称2.005B token（1.002B off-policy＋1.003B on-policy），完成模型不是便宜的从零训练示例。只需验证高价值资产，勿下载同 repo 附带的另1.14 GB密集FP8权重替换本身底座。readme 命令引用的模型路径与仓名不一致，固定版本 metadata 更可信，不机械执行。

**备选：** [OceanZ/Inkling-2-Mini-DFly2-KV @0424d5108cbd61765d85d8d28d8a343356d03706](https://huggingface.co/OceanZ/Inkling-2-Mini-DFly2-KV/tree/0424d5108cbd61765d85d8d28d8a343356d03706) 与上述同架构/shape，BF16 soup，作者有 64 个未见 sequence、1,536 blocks、512 chain starts 的离线冷却对照：
- τ@1.0 3.5395→3.5507 (+0.0112)；τ@0.6 3.6793→3.6866 (+0.0073)；chain T0 3.8203→3.8340 (+0.0137)；
- 微小变化不足以决定 4090，优先原版做一次 ABI/强基线测试；仅有 asset parity 通过后才作为低成本 B 臂。OceanZ 卡虽标 Apache-2.0，衍生的 Inkling 上游权重许可证和适用限制仍有效，不能默认重授权全部资产。

### 3.4 能力、许可证与无训练先决条件

公开 checkpoint 让我们不必一开始做大规模训练，但**并未让接入变成配置文件改一行**。已有 checkpoint 也可能以 BF16/F8 teacher 训练，本机 target 是混合低精度且有专门 HF/控制流实现；每个资产要先固定模型家族、目标模型 revision、草稿资产哈希、权重 dtype、KV 维度及精度、rope/relative bias、逻辑位置、模板、校正顺序和真 q 采样。任何 ABI 缺项只可标待通过。不要复制未获许可的代码，既有 Engine Apache/MIT 等许可证不能覆盖 Tencent Hy License 或模型上游条款。引用第三方方法、以新接口独立实现不等于引入第三方权重或代码。

## 4. 与当前台账对账：不重复此前探索

| 台账/报告 | 已知结论 | 本文如何处理 |
|---|---|---|
| [HB-00 / hybrid-plan-review §4](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/research/20261208/hybrid-plan-review.md#L103-L124) | 12/8已提出 L35 kept(P−1) 对后续 kept、<.8 停、≥.9仅必要；200K现有草稿未证实崩塌，训练暂缓 | 不重新提出同一实验；QD01 补按 slot/分数 mass、真实目标 evidence、位置等预算/远端负控；先查是否已有回执 |
| [Qwen4 HX11 台账](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L2424-L2427) | 冷启动只投喂历史最后2056，16/16输出/轮/接受相同；200K约省0.32s | 旧 prefill 节省已兑现。不能二次计入 DFly2收益 |
| W23/Q4 DRAFT_TAIL | 旧 proposal 重选候选约0.03ms，却令实际接受仅 fresh 的33–37%，长窗更慢 | 当前方案复用权威 index，不复用陈旧 logits 或草稿 predictor |
| v499/v500定制FT、C3a | 已有 lazy draft、多 session 合并和多轮 sampled；174留出 −17.7% wall 是组合结果，旧 Pi102 CI跨0；C3b 16行已关 | 固定现部署为强基线；不为外部 block8破坏总行预算；不能用旧基线或无draft夸大 |
| R4/JU KV share | 已归容量研究，跨 pass 共享本身不等价于单请求提速 | 新 drafter只读目标历史与跨 pass target共享是不同轴。R4保持原状态 |
| R17 | A1错误复用 KV+conv，8/32/128K KL 超门；A4短窗现象不同 | 不改 target state；正确的草稿验证可丢弃提议 but target权威不能被替换 |
| T62 | Inkling 跳过 DFlash2 旧 prompt store_ctx 的 ROI ≤0.65%，NO_BENEFIT | 无历史草稿投影的 prefill 单项不再立新路线；只保留每 round成本/质量问题 |
| T53/T55/T54 | DFlash2 已在长窗超过 native DSpark；C1K 同位置Gumbel共享与动态chance 已有强基线 | 新资产同一 decoder/样本/采样/质量，不以DSpark作为唯一对照 |
| v505 D2/DP00 | C32-R2 taps=[5,17,29,36] 已对齐；模板过拟合 selected OOD 3.3976→3.2414；DraftPort新投影提案 | C32 R2先做真实任务质量和强 R2草稿，asset R3另行验证，不能越级替换 |
| 2DSD 新权重 | A4 VarLoop五tap、深度分支和full-attn私有KV，独立后续工作 | DFly共享访问不是二维深度推进，绝不把两个复杂度一次堆叠 |
| SelfSpec P1 / KV Bridge | R1 草稿独立历史，桥接替换 R3 权威状态失败 | 可借训练对齐和正确性 oracle；不得为了省 target cache 跳 verifier |
| KeepL0/KVarN/JB06 | KV capacity/precision独立探索 | 本文不改变目标权威 E4M3/FP16，保持绝对字节与相同目标语义 |

详细链接见各模型章节。建议先查看既有 HB-00 实际回执，不因技术新名称重复 GPU 任务。上一轮对三篇论文的联合报告是独立方案；本报告仅要求接口与评测协议能够共存，不需要立刻执行其他报告。

## 5. Qwen4：实际结构，资源账，最小可证伪路线

### 5.1 当前生产路径是什么

[事实] 目标 Qwen4 trunk 40层，30个 GatedDeltaNet＋10个 QSA，head_dim256，2个 KV heads，16 Q heads，64维partial RoPE；indexer 4 heads/128维，一共享key，四 token 池化，Top512 blocks (最多2048历史token) 加未完整尾部≤3。FP8 E4M3 target K/V 与每(pos,kvhead) f32 scale 保留；GDN state、conv、PLE历史及 HC 骨干是权威 execution plan 状态。目标索引是 **按层、按具体行**，不可当成整个 session 的固定一个 topk。

[公开 DFlash2 cfg](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/blob/162f0a55c9d0649a91eaf7d4514df15f6c5c95c8/config.json) 五层 dense GQA、16Q/2KV D128、H2048/I6144、W2048、block8、2卷积/group16、selector rank256/top16。公开台账说明私有微调版本结构一致（[q4_draftft_20261222](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_draftft_20261222/README.md)），本次不读私有权重或原文。公共 `target_layer_ids=[19,23,27,31,35]` 的实际 tap 是零起点 `[20,24,28,32,36]` 的 attention input；是 target hidden features 不是同编号 KV slots。[plan.rs L338-L357](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/plan.rs#L338-L357) 与 [session attach L5057-L5126](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L5057-L5126)。后者明确拒绝 loop 权重打开时挂此草稿。所以本文仅针对当前 **普通 Qwen4 trunk**；循环路线需另有经质量验证的 checkpoint/新身份，不假定可用。

事实链：
1. [draft.rs L290-L318](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L290-L318)：每 draft layer 有独立 wqkv、wkv、proj、MLP和卷积，FC 汇聚 tap。
2. [L445-L478](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L445-L478)：对真正提交的 rows，将各 tap FC、norm、各层 K/V 投影、RoPE，写草稿环。
3. [L498-L551](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L498-L551)（实现路径以固定主 SHA 为准）：草稿块的 QK/V 从自身投影，写本会话 ring，与已提交草稿历史一起滑窗；不是读 target QSA KV。
4. [session.rs L5532-L5602](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L5532-L5602)：feed_table 检查 launch nth / rows，lazy feed 早先的已提交 taps，然后 propose_shares 合批；拒绝没有 anchor 或 open speculative transaction 的输入。说明不少 feed 开销已经在本机的合并策略中优化。
5. [session.rs L7149-L7208](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7149-L7208)：target QSA 先 attn_prep8（另 lane）、idx_prep、idx_select，join 后 sparse attention；lazy per-row 使用 StateOff/tab 寻找真正会话页，kept/nkept 是 scratch，多层逐个覆盖。草稿读必须只捕获对应层、真正提交 row 的版本，不能直接长期持有 pointer。
6. [qwen4.cu L1557-L1619](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1557-L1619)：kept 是 block ID；kernel 展开四 token，尾由 pos 算。草稿历史读取须沿相同绝对位置、完整块/尾及合法 mask，不能误把 block ID 当 token ID，不能将新 proposal 合成的部分块加入已提交 target QSA 索引。

### 5.2 容量账：草稿历史不等于 790 MB 权重

生产 tmax=4096、W=2048、B=8。草稿每层 K/V f32：`2×2KV×128×4=2048 B/row`，5层即10 KiB/row。物理 ring = max(W+B, tmax) = 4096，故 `5 × 2 × 2 × 128 × 4 × 4096 = 41,943,040 B = 40 MiB`。最大有效读范围2056行约20.078 MiB。前二者是一份分配和有效范围，**不是相加**。与 200K 历史独立。

| 固定活跃状态数 | 物理草稿环总上限 | 去掉后等价 target token 边际上界* |
|---:|---:|---:|
| 1 | 40 MiB | 4,096 |
| 3 | 120 MiB | 12,288 |
| 4 | 160 MiB | 16,384 |

*仅按本机 C1 elastic K/V 40 MiB 每4096 token推算，不含新增 capture/scratch、常驻权重、allocator granule、checkpoint 实际数或 store alias。实际 ring 也可能进入已物化 prefix checkpoint，若移除 ring，净节省 = 40MiB×(真实独立 live slots + 实际独立 checkpoint) − 新持久状态 − 工作区变化；共享物理页不能重复计数。单请求 cap 206848 仍不变。

来源 [draft.rs L324-L338](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L324-L338)、[L950-L972](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L950-L972)、[pool_fixed/pool_need L4277-L4305](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L4277-L4305)。[q4_kv1 实验](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv1_20261222/README.md) 固定408MiB/state、checkpoint逻辑与2MiB页，ring 已计入。旧部署自带 head / codebook、taps 和工作区仍可能需要；替换 drafter 也可能使权重增加（shisuiki v2 文件0.895GB，对当前私有草稿790MB只是文件比较，不是 GPU实占）。不能声称省40MiB必然提升服务并发。

### 5.3 带宽账：省历史存储并不保证每轮读取更少

在一个 QSA 层的已选2048个位置处，FP8 target 2KV头 ×256，K+V=1024 bytes/token；K和V每头f32 scale额外16 B/token，2,048×1,040=2,129,920 B=2.03125 MiB 唯一内容。假设5个不同层、同一选集被一轮7行共同读取，**理想唯一读取约10.15625MiB**（不含尾/对齐/重复读）。原 draft f32 ring 每层同样最多约2048×2048 =4MiB，5层约20MiB 唯一 payload，只有在新 sparse gather 对物理行的实际访存/解码效率足够高才转成节省；老 ring 是连续、新读是离散和共享页。按946GB/s 理想10.65MB读取约11.3µs，但不代表 kernel 完成时间或 HBM 实际事务；若每行重新读/不同 session 或 gather 数据难复用，最高七倍逻辑访存，加上 FP8 dequant、Q/O维度变化、位置与 merge。

反过来若错误为草稿再重扫 target 全历史：200Ki context有51200个 pool keys/层，每key128×f32 =512B，约25 MiB/层；5层重扫约125 MiB/查询组（还未算 QK/分数/TopK），明显违背设计。**只存上一次已提交 index snapshot**：5层×512×4B = 10 KiB/会话历史边界；8个 provisional 验证 row staging 80 KiB，另有每行 count、identity、位置/epoch、双缓冲。共享索引不是按每个历史 token 存一份 512 ID cache；不会随上下文线性增长。

### 5.4 性能上界与值不值的公式

使用记录中的历史 C0：25,416 rounds，平均3.221真实提交/round，draft .84ms、verify7ms、whole round7.93ms。它不是当前 v503 的最新同样本性能。只作为量纲例：
- acceptance不变、把 draft .84ms 凭空全删的最大整轮减幅约10.6%，吞吐上界1.118×；若只省0.20ms，约1.026×；
- 新模型总 round 增量 δ，则同样输出分布、目标吞吐提升 g 的必要条件为 μ_new ≥ μ_old × (T_old+δ)/T_old × (1+g)。
- μ 为实际提交 token，不是 draft 7个槽位或“猜对的任意 token 数”。新读取/correction多花.2ms，+5%吞吐需约3.47提交/round；多花.5ms需约3.60；.2ms增加且目标+10%需约3.63。prefill、工具系统等待与主会话P95应另算。

| Δround (ms) | +5%所需 μ | +10%所需 μ |
|---:|---:|---:|
| -0.20 | 3.30 | 3.45 |
| 0.00 | 3.38 | 3.54 |
| +0.20 | 3.47 | 3.63 |
| +0.50 | 3.60 | 3.77 |
| +1.00 | 3.81 | 3.99 |

基准 C3 当前 1..8 行成本不是上述固定7ms（4行6.48、8行8.02，9行触发路径跳变）；[C3a/部署回执](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/q4/results/q4_kv3_20261222/README.md)，重新统计每行数、每会话、有效工作比例。主会话200K单跑约247 tok/s，1/2/3后台时224/200/202（不同负载），C3a 保证前台优先但 aggregate gate原本未全过；不可用 B8 每会话直接塞入三路部署。模型若非因果 block 结构不支持缩短-前缀不变性质，要重测 mask slot及 query/verify 行数，当前8行总预算始终不变。

### 5.5 可执行最小实验：QD00/01/02/03（不改 target）

**QD00a (资产调查，CPU，先做)：** 核对 shisuiki/Aktor 的 revision、tensor_inventory、SHA、架构、mask id、head、采样、许可证；新 schema `QsaSharedDraftSpec` 分离，不修改 DFlash2 loader。使用 shape-only / synthetic 读入检查；先用上游参考、有限生成及CPU的 shape/oracle 验证，而非将模型权重重命名、强制绑定私有目标。保留现有 private drafter 作为 runtime baseline（只正常运行既有授权的离线合成夹具，不能导出或读它的私有权重/训练数据）。
- 对完整资产可用性的最低门：同一个 frozen target 的 reference 产生有限合法分布；位置与 KV 可见范围、target head/norm/ties 合同能复现；模型卡所需的4×2048 pre-mixer target last row 和五个真实 QSA层能被现有公开路径提供；如果只能用 BF16 教师/错误 FP8 cache 伪装，通过仅标 ABI smoke，不标本机质量。
- 强制独立文档评估“完整社区资产的 correction 逐slot成本”。输入同上游 λ，原样持有全词表预测再执行最多七次 correction。先 CPU或小合成 GPU timing，不做整套CUDA改造；如果连零 gather 仍不可能达到 §5.4 目标则 stop。
- 不比较不同目标量化的 logits 要求逐位一致；比较同一个 target 后端和检验路径。若资产在目标合成夹具接受不够，才转 QD02 轻桥适配，否则先验证强候选。

**QD01 (HB-00 增量，CPU/独立短采样)：**
- 先查看台账已有 HB-00 result。若缺回执，将现有 `dump-layers/kept-only` 机制与 `q4_kept_recall.py` 复用，保留原 <0.8 stop / ≥0.9 necessary 指标；新增 score-weighted 与 context dependence。源码 [session.rs L1600-L1612](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1600-L1612)、[L6822-L6833](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6822-L6833) 已有 kept dump 相关语义，现有入口不要重复造；若需额外 score，另建仅合成输入的 debug flag，不线上全量存 trace。
- 控制文本族固定长度/语域，将唯一关键信息移动至≤2K或>2K，包含代码定义/调用、JSON schema、前文约束+后文纠正、同名干扰、跨页检索。移远/移近不是改变答案数量的借口，做配对。另加同一文档同距离桶随机打乱集、最近2048、旧 index、oracle 当前真 token 的选择（仅诊断）。重复相同题族做不同前缀变体。
- 指标：Top512 ID recall、按 query 的 target index-score 分布求同预算 mass coverage（预注册归一规则：QSA 的四头非负 ReLU·dot 聚合可直接按非负原分数质量归一，并另报 softmax 版本以区分论文定义；全零分母单列 no-signal，不能加 epsilon 伪造覆盖；不是 Jaccard 与准确率混称）；对不同位置 row 1/3/5/7、层19/23/27/31/35/39、32K/128K/200K 分层；只在两者合法共同历史内比较，额外说明未来新增块占比。采样使用固定 teacher forcing 记录真正选择，不将真实未来行的 index 输入学生。
- 统计被现有草稿拒绝受远端证据影响的请求比例，先测一组 ≥128 条跨源公开合成文档，按请求 bootstrap，而非把相邻 anchor 当独立样本。通过门：必要稳定性≥0.9，远距离任务有可测接受差，等预算真实选点相对 near/随机存在可恢复差，bootstrap CI>0；将其以当前部署 workload 权重算为完整吞吐提升≥5%（且HB旧总体10%上界约束保留）。否则记录 NO_SIGNAL，不启动新模型训练/插件。
- 所有模型目标状态必须只读。同一轮若 speculative 只接受 k 个 draft，保存 target verified row r0+n−1（n=anchor＋接受数量）。第一次没有 snapshot 用原草稿，不能借 query 当前尚未处理的 anchor 真实 target top-k（那会偷偷执行了一次 target 前向）。

**QD02 (条件，最小低秩桥，先信息 ROI 再省内存)：**
- 方案 G1：保留现有DFlash2 近窗环、卷积、tap projector、selector、词表不动，**只在1个草稿层并联针对已提交 QSA layer35 的读出**。Q bridge D2048→rank64→2×256；O bridge 512→rank64→2048，共327,680参数，BF16约0.625MiB（不含norm、gate、activation）。两个Q头对应target两KV头，不机械扩到16；使用 target 64维partial RoPE、真实FP8 scales、绝对位置。用一个非零参数路径与零residual初始化（如 gate 初始1但 O末层零，或 gate 小非零而 O 合理初始化），**不能同时 zero gate 和 zero output 使梯度全死**。
- 结合近窗 attention 与远端 branch（而不是将目标原生 K/V 截成D128）；有效候选的 rows 仍按 anchor + causal 临时块自己的规则生成，目标仅已提交、只读历史。训练小桥更新不可改变 target 权重；观测 raw logits、真 selector 输出与最终 accepted prefix。G1 成功也不宣称省 ring，功能是确认新增 remote 信息。
- A 现有固定权重；B 等数据等步训练现有 FC/等参数 residual（matched capacity）；C 同 target近窗 G1；D 最后提交的 QSA indices G1；E 同预算随机/距离匹配打乱；F oracle current true-row selection 仅作不可部署上界；各前缀及新旧窗口 mask 一致；先在训练之外验证 drift。训练和样本方案见 §7。
- 若新模块只改 raw 而 selected 退化，不启动多层替换；若 ≥5%墙钟潜力且真acceptance改善，进入 QD03。新的 schema 可仅以外部 sidecar 引入，禁止悄悄改变 baseline FC/selector。

**QD03 (条件，完整 shared reader / 独立新 draft)：** 若已有 checkpoint QD00 就足够证明收益，可直接提交本阶段的最小独立运行原型而不一定训练G1；否则候选桥逐层扩展，先1→2→4/5映射，每次固定其他因素。使用 D256 的原生 Q/O（不同于旧D128，需重训或可靠 checkpoint），历史直接 target E4M3+scale，保留少量为 anchor+mask 的局部 scratch、合并合法可见历史。若选择复制为本轮连续暂存，计入完整 gather+反量化成本；如果投影后保留跨轮/全历史状态，该方案不再叫zero KV，须另做ROI；禁止复制完整历史再声称共享。

原型 Feature Flag 为建议 `ASTRAL_Q4_SHARED_DRAFT=off|probe|kvread`, 默认 off；新 asset 使用独立 manifest。不同层、query head、state descriptor、scratch 与现有 DFlash2 并未共享权重/状态；仅一个实验 arm 启用。所有阶段允许即时退回原 DFlash2，严格 `ROWS_MAX=8` 总预算，同时留足 per-session anchor。旧权威 QSA indexer/attention 和 GDN/PLE/HC 均禁止修改。


## 6. Inkling：先把公开草稿的真实价值测出来，再考虑循环

### 6.1 目标 cache 真实语义

[事实] Inkling 的实际结构不能按 Qwen4 QSA 实现：24 物理层，前 6 编码/12 核心循环/6 coda；global physical layers 5/11/17/23，其他 SWA1024。R3 为48 visits（8 global＋40 local），R2 为36 visits（6 global＋30 local）。各 pass/visit 均有自己的可见历史、卷积历史以及计算输出。目标无 RoPE；有 learned relative bias（d_rel16、extent1024）、attention sinks、global 长度 log scale、短卷积写 K/V。当前 DFlash2 草稿自身反而使用 Neox RoPE、SWA2048。这两个 K 的空间不同；维度128相同也不能通过裸指针将旧草稿的 Q 乘目标 K。

[模型台账 01_model](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/01_model.md#L5-L15)；[引擎 spec](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/docs/design/spec/06-model-inkling2-mini.md#L15-L44)；[inkling.rs visit→slot L133-L175](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L133-L175)、[target KV prep L2262-L2349](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2262-L2349)。

这是新架构与 R17 的根本差异：**R17 修改 target 的权威跨 pass 状态，影响目标分布；新 drafter 读取的是它本来就产生的 target state，用自己的投影产生猜测，仍由原 R3/R2 完整核验**。它不需要对任何 target cache/state/conv 写权限。若改层数、改变共享K/V的写语义、跳过正式 target verify，就不再属于本合同。

### 6.2 当前 DFlash2 与 DSpark 的区别及真实资源预算

原 [incoai DFlash2 config @4f9088e](https://huggingface.co/incoai/Inkling-2-Mini-DFlash2/blob/4f9088ea66c21f2b99ed657d1941c306b03e84d2/config.json)：5层、32Q/8KV D128，W2048，B8，R3 taps [5,23,41,48]，采用 learned selector top16。每层 FP16 K/V ring [row,8×128]，默认行数 = min(capacity,max(tmax,2056))。按 tmax≤2056 的既有配置：
- 5×2×8×128×2×2056 = 42,106,880 B = **40.15625 MiB**（8K–200K相同物理容量）；若 tmax4096 则80MiB，不能将256K上限误用于私有滑窗。
- [dflash2.rs L269-L284](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L269-L284)；[dspark.rs L201-L245](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dspark.rs#L201-L245)；f32 ablation 必须另算，不能改变默认假设。
- [DSpark 原模型](https://huggingface.co/thinkingmachines/Inkling-2-Mini) 的3层 draft，local0/2 W1024、1 global，8KV×128，所以真正独立 global cache 按每行4 KiB增长，另加两个 local 在 tmax2048 下共16MiB。若 capacity=204800，内部+16行余量的上限约816.06MiB；131072约528.06MiB。详见 [dspark.rs L223-L245](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dspark.rs#L223-L245) 与 [L668-L680](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dspark.rs#L668-L680)。这是针对 DSpark 路线的容量上限，不能归功到当前较快的 DFlash2。
- T53 200K DFlash2 相对 plain 峰值增加约1,070MiB，其中大头为草稿权重、工作区、taps 与部分 conv，而非 ring。T62 对跳过 `store_ctx` prefill 的测算/试验仅0.60%–0.65%，NO_BENEFIT。[历史核验 §2](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/research/20261201/platform_eval.md#L27)。今次不重跑同一 prefill 方向。

**同窗口真实基线（纠正混用历史数字）：** 正式 T53 A1 cur，200K 中位 plain 84.5、DFlash2 **181.4**、DSpark 138.3 tok/s。首组逐次峰值约22,496/23,566/24,050 MiB：[正式台账 L326](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/docs/07_tasks.md#L326)，[原始 matrix.txt](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/ledger/tools/t53/results/matrix.txt)。A4 在 T32 使用不同 checkpoint、不同上下文，不能混正上述数字。2DSD 五层 full attention 的新实验资产按20KiB/token（200Ki=4000MiB 理论、配置仅65536），并不是当前 DFlash2 使用的 ring，更不能把其空间节约写成本次立项依据。

### 6.3 现有社区原生草稿真正有新点，但长窗可能反而亏

原生 Inkling asset 的模型配对是 coda physical20/SWA、23/global、22/SWA；因此：
- Mini fixed R3 → zero-based visits [44,47,46]；
- R2 → visits [32,35,34]；
- 在 VarLoop A4/H1 / C32 control R2，目标分布、真实 execution depth 与 coda 输入都不同，同物理索引不代表同训练分布。原作者只验证48-visit BF16固定Mini R3；首先只在 A1/R3 量化目标上进行同身份离线 A/B，A4/R3 和 C32/R2 各自另立质量门，不能由 shisuiki 的 physical layer 自动外推。

**输入精确合同**：anchor_pos=C（已采出、未成为 target KV 的真实 anchor），prev_final_norm=h[C−1]，target history [0,C)，每层 post-clip/post-norm/post-conv K/V；SWA只取真实绝对位置 C−1024 之后的已提交项（边界依原作者实现），块内由自身计算 anchor/mask rows ，最后按顺序进行 stage C correction 并用前一个候选 token 归一化 embedding。目标不是将块内 K/V 写进 coda。禁止将新草稿的 RoPE 用在目标 Inkling 上，relative bias/sinks/clip/log scale 按新 checkpoint 合同。

必须做 embed_norm oracle。有一处文档/源码差异：作者 HANDOFF描述 unit RMS＋scaling，但 [reference_model.py L926-L946](https://huggingface.co/shisuiki/Inkling-2-Mini-DFly2/blob/234bad5b12c39da6ebb77dae31395998c2cc978a/reference_model.py#L926-L946) 实际接受外部 embed_norm_fn；引擎 [inkling.rs L344-L346](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L344-L346) 与 L1660 读实际 token_embd_norm，v505 D2曾误用 .norm 导致 mask 最大差32.36，修后为0。必须直接验证由目标走同路径得到的嵌入、RMS、prev hidden、最终共享 head 与 softcap，不能用口头的 normalize 代换。仅在短窗中用作者 Torch cat/repeat_interleave 参考 [reference_model.py L246-L284](https://huggingface.co/shisuiki/Inkling-2-Mini-DFly2/blob/234bad5b12c39da6ebb77dae31395998c2cc978a/reference_model.py#L246-L284) 做 oracle；SM89 runtime 原地读目标视图，禁止复制 O(L) 历史。

### 6.4 成本模型：一个 full visit + 七次 head 才是最大问题

**A. 当前 target 全局 L23 的访问不是 QSA。** 单 global visit 8KV×D128，FP8 K+V 各1B＋每位置每头每K/V一个 FP32 scale = 2112B/token。204800×2112 = 432,537,600B，约412.5MiB；理想单次 HBM 读约0.457ms（946GB/s，按物理带宽计算，不含重复读取、多 query tiles、FP8 转换、relative bias、reduce、同步和新 head）。BF16 cache 约800MiB、理想 ~0.89ms。204800不等于每个slot扫全部200K是免费的；七个草稿 row 若没有共享访存会更贵。原始模型的 L23 FULL，只有L20/L22和 correction 是 SWA1024。不能给这三层都直接套Hy4模型卡的2048历史固定读量。历史只读并不等于访问带宽常数。

**B. sequential correction / head**：作者 [reference_model.py L973-L992](https://huggingface.co/shisuiki/Inkling-2-Mini-DFly2/blob/234bad5b12c39da6ebb77dae31395998c2cc978a/reference_model.py#L973-L992) 每槽实际使用前一枚候选 token embedding、F.linear→softcap→抽样。先生成 slot0 hidden（丢弃输出）再顺序1..7。旧 [dflash2.rs L410-L419](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L410-L419) 是一个多行 head 投影、top16 selector。以当前 A1 200058有效词×2304 Q8_0 权重34/32 Bytes，每次全head约489.74 MB（467.05MiB，padding另外算）；七次完整独立扫约3.428 GB，理论仅传输已花3.62ms。该值只是没有压缩与跨slot缓存且触及完整 head 的流量预算，不是实际增量或保底收益。真实 CUDA graph、残留 L2/row shortlist、低秩 logit correction 是否可减少，必须实测；社区 V100 serving 也做了 W4 draft-only head 量化，若本机再借此技术，须单独 A/B 并严格核对真实 q/接受率与额外 head 存储，保持 target head 完全不变，不用变更 target 权重换取“草稿提速”。

**C. T53 特定高接受情形严格上界**：首轮204800组255 token/36 rounds=7.0833真实提交token/round，γ=7 的上限为8；即使新稿每次完美，接受数量最多1.129倍。要+10%吞吐，新轮成本 ≤8/(7.0833×1.10)=1.027倍旧轮（最多贵约2.7%）；要+5%最多贵7.6%。因此若旧 DFlash2 已近乎全收，带 full-L23 扫描和七次纠正可能必亏。**最有希望的是旧草稿低接受、remote evidence强而且实际 full-read 成本低的请求桶**。不能把这个高接受样本当总体平均，也不能拿社区3.645与本地另一题的7.083比较作为模型排名。

### 6.5 Inkling 工作包 ID00/01/02/03

**ID00 公开已训模型资格门优先（A1 fixed R3 / 不训练）**：
- 使用上一节固定权重/库存，仅在用户批准后下载小型草稿 checkpoint 到独立目录。先检查权重 header 与 config；实际存在的 weight size 641MB 是单卡总量，不是4卡平均160MB。其上游许可 label other，严查 Thinking Machines 许可；OceanZ 同架构只作为条件 B 臂，不开独立工程。
- 确定 header/shape/visit/coda/softcap/padded-vocab/mask/embedding path。参考 checkpoint 不带自己的 embedding/lm_head。A1、A4和R2/C32均出不同 manifest。先 A1 R3，author BF16 teacher、A1量化 target 分别算自身合法结果；不能将 A4 或 C32 target 当此 checkpoint 的训练 teacher。对小样本审阅 reference 后可信运行，外部脚本不自动执行；基线 DFlash2、DSpark，以及原普通 R3。
- 合同 fixture: anchor C=0 / 1 / 1023 / 1024 / 1025 / 8191 / 8192 / ring wrap、相同绝对位置不同 visit、EOS、vocab padded row永不抽；embedding + prev_norm max diff 首先在同权重同dtype内对齐；取消/失败后权威 output 保持原实现。
- CPU/短窗 oracle 记录作者不带私有历史 KV 的真实计算；主干和 correction 按可信实现执行；先估算 L23 扫描和逐slot head 成本、全词表 softcap 与真实 cadence，若在乐观条件下达不到当前 DFlash2 至少+5% throughput 或真实阻塞的容量目标，关闭，不为重复 V100 报告移植 CUDA。
- 运行强度：短4K/8K、32K；分低/高 baseline 提交量、中文代码工具、远端纠错、同长度负控。≥128独立开放任务初筛。对真正 replay 按 request cluster bootstrap；≥5%净吞吐潜力且真实完整任务不退化才继续。128K/200K仅 32K过门、全局读扫描可承受后。第一轮不得尝试200K PyTorch cat/repeat_interleave 方式直接运行。

**ID01 优先只读 SWA 低成本分支（条件性，先在R3）**：
- A 现有 DFlash2 W2048；B 同一训练数据的独立缓存 W1024（控制少一半上下文）；C 从选定 target local visit（如 coda L20）只读相同1024个已经提交位置 + 训练兼容 query/output/relative-bias bridge，块内 K/V独立；D 同C但打乱 K/V 或错配 visit/pass（off-line负控，生产永远禁止）。加E：仅使用已有多个 tap或只读单一 pooled summary、匹配参数与训练步数。若摘要同样有效，不写昂贵的 kernel。
- 因目标是无RoPE的learned relative bias，bridge 采用其 position/score contract；不简单裁旧 draft head，也不为原 target 引入新位置编码。所有 target 权重恒冻结。用 selector 冻结/正则、raw vs selected vs accepted survival 真正可比较。
- 先一个 visit、一层、等预算，若采用已训 asset证明完整方案价值，可省去此训练臂。若 G1 无远程需要但能减少 round 中 feed，必须直接测 round关键路径；T62 已结案，不能以旧pre-fill收益重复立项。
- 如果收益仅是环40MiB或无容量阻塞，优先保持 baseline。只有净收益能影响当前可运行任务数/时延才推进。

**ID02 选择性 global reader（条件 P2，不引入假索引）：** 在 L23 FULL 的实际 cost阻塞时，先 teacher-forced 用自身真实目标注意力分数（只使用上一提交 query）离线选 top-k 作为 reference，再比较 recent W1024、最近＋稀疏 global、上一提交 attention 摘要、同预算随机、未来全知 oracle（不可部署）。Inkling 当前没有已付成本的 QSA index，因此如果在线为了草稿另扫全长，可能抵消所有收益；优先通过目标已经做过的 attention pipeline 的少量统计/近似摘要得到选点，不存全矩阵。全局采样索引若要新内核/选块逻辑，单独微基准、确认新增 target 低成本观测 **不改 target 输出**，先只做离线外推，任何近似只影响草稿提议。DFlash2、DSpark 与新 draft 同 target 比较。全量 target KV/conv 仍保持独立；如果离线理论上限已经失败，ID02关闭。

**ID03 A4 与 C32/R2 的独立条件适配**：
1. A4 VarLoop 的 R3 不是 A1 同权重，先跑本地 T32/A4 baseline，确认同资产在 heldout 硬任务上是否还存在接受率 signal，再移植。不直接把R3训练的读出能力声称对A4“原版适用”。
2. C32 R2 优先按 v505 HANDOFF 的真实多 token质量验收、D2和DraftPort对齐完成，确认M-R2任务能力；锁定各自 taps 和最终 coda 身份。在真实质量过门后，才可用 ID00/01 做 R2 专属 teacher 与 bridge。新草稿共享 R2 的目标 cache只能验证 R2，不能在暗中用R3或 R1 的KV补中间计算结果。
3. 2DSD 另有多深度和 per-node KV/conv state；当前新草稿只验证单链完整 target。不可把多层 full shared 和 tree speculation 同时启用。若未来独立组合，必须建立 parent/depth/visit 的事务隔离，再重测 row/cell预算。

## 7. 最小训练/校准方案：只在已有资产或信息门明确失败后才训练

### 7.1 对原论文配方的准确理解

原 DFly2 [§4 Eq.12](https://arxiv.org/html/2611.34776v1#S4) 和 §5.1 使用 draft-only、冻结 target，组合 forward KL 与 TV，按条件前缀被接受的预期 reach 动态加权（D-PACE weights stop-gradient），在训练中无 verify 时用冻结目标 indexer 重算上一行选择。表5为989,861条对话约7.42B token、最大32K、3 epochs、global batch256/Muon，H20 TP8；作者三个模型的3层MoE研究版，不是腾讯2.1五层dense checkpoint的已公开训练配方。

[AngelSpec @5c1f300fc63578adbc637b8460e216d1e6e91cde](https://github.com/Tencent/AngelSpec/tree/5c1f300fc63578adbc637b8460e216d1e6e91cde) 有可借鉴的参考：
- [配置 vllm_hy_v4_flash_dfly2_256k.yaml L1-L9/L61-L72](https://github.com/Tencent/AngelSpec/blob/5c1f300fc63578adbc637b8460e216d1e6e91cde/configs/vllm_hy_v4_flash_dfly2_256k.yaml#L61-L72)：32 GPU 分16推理+16训练，5层、B8、640 anchors、D-PACE α=.5/KL1/TV1/confidence BCE1/causal；示例为旧 Hy4，不是可在4090照跑预算；
- [旧 draft config L21-L37](https://github.com/Tencent/AngelSpec/blob/5c1f300fc63578adbc637b8460e216d1e6e91cde/angelspec/config/dfly2_hy_v4_flash_draft_config.json#L21-L37) 表明 slot0＋hidden correction，2.1 改 fuse012+logit correction；
- [target_indexer.py L478-L505](https://github.com/Tencent/AngelSpec/blob/5c1f300fc63578adbc637b8460e216d1e6e91cde/angelspec/models/target/target_indexer.py#L478-L505) 与 [dflash.py L140-L170](https://github.com/Tencent/AngelSpec/blob/5c1f300fc63578adbc637b8460e216d1e6e91cde/angelspec/models/dflash.py#L140-L170)：query A−1，keys在 [doc_start,A)，block同文档、prefix only；padding/空上下文和 mask slot 必须明确，block之间不可看。用作参考测试，不等于现成 target reader；
- [dflash.py L85-L99](https://github.com/Tencent/AngelSpec/blob/5c1f300fc63578adbc637b8460e216d1e6e91cde/angelspec/models/dflash.py#L85-L99) 是动态 detached reach。本地D2的 exp(-.35i) 是静态近似，不要同名当复现成功；
- [LICENSE](https://github.com/Tencent/AngelSpec/blob/5c1f300fc63578adbc637b8460e216d1e6e91cde/LICENSE) Apache-2.0并有第三方例外；腾讯 [Hy LICENSE](https://huggingface.co/tencent/Hy4.1-flash/blob/0db369642c550cab91645d0c4a6bc1739da2ac0c/LICENSE) 另行授权。优先使用自己的 target 模型、公开允许的数据和独立实现；不复制 Tencent 权重/数据进本项目。

### 7.2 先定义三种模式再训练

| 模式 | 持久历史 | 能验证什么 | 不允许的夸张 |
|---|---|---|---|
| A 现有 ring + aux cross attention | 原 ring 不变，新增常数视图/临时 K/V | 远端信息是否提升草稿 | 不可称省环、省历史 |
| B native query 目标只读 | 无独立历史 KV，临时 block scratch | 接受/带宽/容量联合增益 | 不可称零额外 buffer，不可修改目标 |
| C per-round projection/gather | 只有当轮小预算临时 materialization | 对不兼容维度，测试经济性 | 若持久化 O(L) 则不再是 zero KV，另算容量、prefill和restore |

进一步加**常数成本摘要臂**：只记录最后提交行在各选层的一份 QSA attention readout（或者现已有 taps）、所有草稿slot共享同一摘要，不做稀疏散读。如果该臂和更复杂的 reader 接受提升一样，则关闭 reader kernel开发。证明随 draft slot 变化的查询真正从多个已选 K/V 中读取信息，比固定已压缩表示更好，才是核心科学问题。

### 7.3 数据与训练量约束

- 公开许可清楚的代码修补、中文/英文文档、JSON/YAML/SQL、工具 schema、70K–200K长文证据与纠错，按任务族构造 paired 远近区间和同长度干扰文本；不使用现有生产原文、不要上传内部数据/权重到外部服务。可以使用已有公开 teacher 轨迹的合规部分，但需明确来源、版本和训练/评估协议。严禁训练/选择使用封存768及验证 holdout；跨模板在切分窗口前划分 source/repo/文档族，不能按随机 anchor 分割。
- 先128条左右验证数据管线、取样和耗时。仅有真实 signal 才根据 v505 既定建议扩到1K–5K独立多域 rollout；每条文档选64/128 anchors，先64→256→1K 的阶梯、保留完整验证集合并不因为效果难看而换门槛。语言、长度、context reuse、工具结构、R1/R2/R3、采样档分别报告。训练 teacher 和 student 必须对齐**精确同一 token prefix**，不要把两个彼此独立的 rollout 拿来做 teacher paired loss。
- 训练 teacher 固定：Qwen4 现行 GSQ-RCO目标/现用FP8 target KV、实际目标词表/head、模板；Inkling fixed checkpoint 和执行 R/visit/量化；不同目标必须记录各自标签，不使用 BF16 教师的数据代称混合量化 target。先用同dtype BF16 reference确认数学，再做低精度差异臂，真实定版模型单独组。
- 数据缓冲避免膨胀：Qwen4每选层2048位置约2.03125MiB FP8 KV+scale，5层×8192 anchors naive复制约81.25GiB。按文档、层、absolute position去重，短期存一份 view/页并索引 anchors，流式抽取；不要重复每个 anchor 整块历史。
- Inkling 每target visit/位置 BF16 K+V 4KiB；2个visit×1000条×平均1024位置约7.81GiB唯一行（未含 label/taps）；共享存储尽量只保留 required positions 和 anchor 索引，不生成每个锚点整窗的多余副本。仅临时训练缓存，实验结束统一清理；不改变用户项目/已有实验台账。
- 先小桥（0.32768M params）/冻selector、embedding与head；完全替换草稿若需训练，优先已有公开权重 warm start、只训 Q/O/adapter、其次 FC/有限投影，最后才考虑更多层。固定开发集和 OOD，各候选等训练数据与预算；不要按结果动态更换校正 arm。把候选作为独立受控草稿，而不是给主模型微调。
- 4090 总24GiB 与当前 target 全驻留很难让完整 target+训练 co-resident。必要时隔离维护窗取公开合成 teacher 标签/选点，训练阶段只加载学生和优化器；没有授权不开 GPU。D2旧实验5.59CU只是旧项目成本，原论文多GPU、Aktor B200 56.5h 均不是本次 4090预算。每轮报告实际 wall/峰值/样本数，不能先承诺耗时。当前未申请任何云 GPU，原 G4 停止要求不变。

### 7.4 Loss、真正 p/q 和 selector 校准

定义 p_j 为被冻结 target 在合法前缀 + 实际 sampling transform（temperature、top_p/top_k、grammar等约束）的完整分布。proposal 的 q_j 应为该候选真实抽样分布（包含前一 draft token 的条件、selector修正、合法 mask 和支持集归一化）。原始草稿概率 qraw、selector后的 qsel、真正被draw的 q 是不同对象；报告三者之一不代表最终接受收益。

- 可微分训练 proxy：使用 full-softmax qraw 或包含明确 tail bucket 的近似分布，KL(p||q)+TV（论文LK的权重跟 overlap、D-PACE detach）＋必要的 anchor-state consistency，可选 top16 selector 的独立 calibration。若 q 是真正截断的top16，KL(p||q) 对 p>0而q=0 的位置无穷；不要写一个假的有限KL。蒸馏可用完整 qraw 的流式chunk loss，tail-bucket proxy明确标记。
- 最终服务准确重叠：对实际 q 的支持集计算 `sum_i min(p_i,q_i)=1-TV(p,q)`，q支持外是0；p从完整合法分布取归一化值，不需要在内存中常驻全部 logits。如果只有截断 teacher top16 并且再次归一化，得到的是代理指标，不能冒充完整 p。只用一个平均 overlap 的乘积不能代表多slot接受，真实前缀、stop、correction、rejection 都重要。
- 局部动态权重可用 `w_j=stopgrad(reach_j)`，按真实此前 slot的条件分布计算，不用跨请求平均强行相乘。若使用作者原算法精确公式则在实现前核对对应 commit；本项目可先对照 static exp(-.35j) vs detached causal reach 同数据，不能混用名称。
- v505 D2跨模板实证：raw 3.1897→3.3545（改善），selected 3.3976→3.2414（退化）；Δ −.1562，95%配对区间[-.3588,.0259]。mean_accepted 已含保底提交，不能再+1。来源 [D2报告 L107-L123](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md#L107-L123)、[既有手册 L33-L42](https://github.com/lkyprogramer/CodexGame/blob/cad6f5be75ca1976d15731c4b587316bb3f96709/projects/inkling/Colab_A100_Loop_Exploration_20261224/HANDOFF_AND_NEXT_STEPS.md#L33-L42)。过去只16条真OOD，训练预算与泛化条件不足。新实验应冻结selector、分层报告，配对bootstrap用同一sequence索引。
- 必须将数据拆分、checkpoint SHA、随机seed、教师版本、长窗/slot/语域分布、退出判定写入预注册合同，在训练前冻结。不能为后验好看的结果更改 accepted length 定义、将同一任务的相邻窗口算100个独立样本、将不同模型生成的不同问题混用。

### 7.5 Sampling 正确性不可用“贪心等值”替代

**Qwen4生产**已有真实 drawn sampler：`Guess.dist` 记录每位置实际 top16 的联合/条件 q，`Guess.chance` 使用抽样前最高概率的 reach，不依赖当次抽中的 token 来截断。target judge `min(1,p/q)` + 按正残差采样；见 [draft.rs L190-L209](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/draft.rs#L190-L209) 和 [qwen4engine.rs L3632-L3673](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L3632-L3673)。新 draft 若使用 sequential correction，应在每一步**真实采样之后**推进下一个slot，并供 judge 返回生成当时的 q_j；top-k、temperature、softcap、gate、合法mask 和输出歧义都要对应实际 draw。若进程只支持 greedy 模式，不能拿 t=0 的相同 token 冒充 T>0 distributional lossless。预算在 draw 之前按照当前 C3 policy决定；不使用已抽中的 token 充当“confidence”再随意裁短，除非对该 stopping rule 建立正确性证明。

**Inkling**现有 C1K/T54 共享同绝对位置 Gumbel，目标和 draft 相等才接，拒绝则输出目标 sampled token；shared Gumbel 不等价于 maximal coupling，更不是新的 p/q残差 sampler。以 [inkling.rs L1310-L1343](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1310-L1343)、[dflash2.rs L410-L419](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L410-L419) 鉴别具体目标采样机制。第一阶段**保留权威 verifier 所用 sampling**，不将 Qwen4 的 p/q 实现强塞进去。若新稿用不同耦合算法导致 seed 的逐token结果改变，先证明同 target 分布统计一致；贪心同shape应严格逐token相同，不借统计门掩盖 wrong state、target 输入变化或错用 logits。

## 8. Rust/CUDA 参考接口与事务：先可证伪参考后运行时

### 8.1 建议模块与职责（不是已经存在的 API）

| 拟新增/修改的文件或接口 | 内容 | 最先验证 |
|---|---|---|
| `crates/model/src/qwen4/shared_draft.rs`（新） | 独立 manifest parser＋配对表＋Q/V形状验证；不改变原 draft.rs loader | config负控：D128读D256拒绝、错误mask/corrector拒绝、MTP/loop身份错配 |
| `crates/model/src/qwen4/session.rs`（最小接缝） | target 已有 kept/nkept 只读捕获、按layer×row provisional，commit后选最后行发布；持有StateSlot generation | 合成 batch interleave 回归；partial block、tmax、cancel |
| `crates/model/src/inkling_shared_draft.rs`（新） | 独立 asset schema、visit-specific read视图、relative bias、块内scratch、correction/softcap | A1 fixedR3 shape/embedding oracle，R2/A4拒绝错用 |
| `crates/model/src/inkling.rs`（最小接缝） | committed KV read view 与 prev_final_norm，原 conv/target verifier 不变 | 同位不同pass、R3 visits [44,47,46]，错误 pass 负控 |
| `crates/kernels-src/cu/` 新SM89符号（后置） | native FP8+scale只读 gather/QSA GQA reader、relative bias reader；first prototype单层、小B | CPU reference 与单行/4/8行、guard/canary、实际 cubin/SASS |
| `tools/*` 新独立实验合同/脚本（放在合适项目/独立 worktree，不直接改生产） | ID、CSV/JSON聚合、同样本 paired bootstrap、VRAM/round/任务结果 | 固定文件列表、命令、哈希、负控、判断门 |

建议边界类型（伪代码，真实实现适配现有 struct）：

```rust
// 只读逻辑合同，不把 DevicePtr 暴露给已有的 session 外部用户。
struct TargetViewKey {
  model_epoch: u64, session_generation: u64,
  slot_generation: u64, allocation_epoch: u64,
  target_visit: u16, committed_end: u32, // [0,end)
  layout_id: u64, precision_id: u32,
}
struct TargetView<'scope> {
  key: TargetViewKey,
  indices: ReadOnlySelection<'scope>, // optional for Inkling SWA/full
  k: ReadOnlyDeviceSpan<'scope>, v: ReadOnlyDeviceSpan<'scope>,
  k_scale: Option<ReadOnlyDeviceSpan<'scope>>,
  v_scale: Option<ReadOnlyDeviceSpan<'scope>>,
  logical_to_physical: MappingView<'scope>,
}
struct DraftRound {
  anchor: TokenId,
  slots: usize,         // 总行预算中分配所得，含/不含 anchor须显式
  candidates: Vec<TokenId>,
  conditional_q: Vec<SparseDistribution>,
  source_boundary: u32,
}
// 先验证 view 身份；不安全时使用旧草稿，目标路径一律不修改。
```

对于 Qwen4 `ReadOnlySelection` 实际是 block id + count；使用 4×block + offsets 展开或保持 tile layout，clip 到 committed_end；写入 provisional block 后不得在目标页跨新旧所有权读取未提交后缀。Inkling 不需要构建不存在的稀疏 index 时，selection=连续 SWA 区间或明确 global view。禁止 conflating 0-based物理层、visit和tap注释。新 manifest 必需 target revision、KV dtype/scales/RoPE/relative等，checkpoint 和 parked state 身份一致；没有匹配 view 使用旧 drafter，不能默默转换为近似 target verify。

### 8.2 提交、发布及锁定历史的边界

序列状态示意（位置从0开始）：

```
C = committed_end; 已提交真实位置 [0,C)
  ├─ cached h[C-1], per-layer selected S[C-1] + generation
  ├─ anchor a（已生成但尚未送入 target）
  └─ propose(a) 只读上述历史 + 自己临时 [C,C+j]
       ↓ candidates q_1..q_k / 每个 q 的真实支持
       原 target verify([a, d1..dk]) 计算权威 logits、K/V、conv、index
       ↓ commit n >=1 个真实 input rows，拒绝或终止依原合同
       authoritative_end = C+n
       仅发布 row C+n-1 的 hidden/index，discard 其后 provisional
       snapshot generation 更新，历史最后一行才能成为下一 round 输入
```

本机 C3a 合并多个 session 时，`r0+n-1` 需按 segment row map 得到该 session accepted row；不能用物理最后一行。必须在 commit 和读取之间保证 view 仍有效，目标状态待 park/coming/leave、页迁移、回收、generation 变化、长前缀重绕、游标恢复或模型切换时失效。不可借同地址以为同前缀、不可在 copy fence 完成前放开 host extent、不可将旧 view 恢复至新一代状态。

**最小 CPU 事务 oracle（复用 FV/JB08）：**
- 1主＋2子、2复用槽、两个allocation epoch、每层不同选择；batch中间有一个accept零草稿，仅anchor真输入；第二子cancel，第三子在 pending copy 后从相同地址换新generation；assert只有最后真正提交 row 的视图可供查询。
- 4-token pool边界 C%4=0/1/2/3，选块中含越界、负ID、恰好达到512、同分排序、重复位置；尾正确加入一次，mask/clip拒绝不属于该会话。
- 初始C=0、prefill后第一个 anchor、max_tokens截断、EOS/工具停止、空 valid selections、graph重捕获、两条session sharing同prefix分岔；原 target 合同不开新读时输出逐token一致。
- 相同物理层不同visit/pass、anchor未提交、目标reject全部草稿、target prefetch/page eviction/host parking 与 draftepoch 错配 → 不得获得 pointer 访问权限；fallback 旧draft或普通 target。
- scratch life 必须超过实际CUDA event完成。用 generation+event 标记，而非仅Rust引用或 pointer 数值；独立测试原 target 资源不被新路径改写。借鉴上游 physical pages 临时写只是未来条件项，不是最小实现。
- 错误注入测试必须证明会失败（例如故意使用最后physical row、跨session gather、旧epoch、wrong layer、scale错位、未来真实token），不仅正例 pass。结合 CPU 合成 fake backend 与 test-only sentinel/canary，避免重复开辟 TLA/FV 工程。

### 8.3 SM89 原生 CUDA 要求

QSA 继承已有 E4M3 target K/V＋per-head scale，tile 和 mask遵循目标实际格式。任何新的 kernel 只负责**草稿读**。先用 CPU reference验证相同可见历史与临时tile合并；支持大跨度 absolute positions 与内存地址64-bit。对 QSA/GQA 选点与 relative 混合注意力，不硬套 MLA latent kernel、Hopper TMA/PDL/Blackwell TMEM。重用已有SM89模块和独立 compile arch，检查实际运行符号、SASS、寄存器和 smem footprint。微基准分别测每组读取、整 block、单会话与两个/三个共享历史的槽，禁止通过减少 target验证行或降低目标精度提高跑分。

## 9. 分阶段执行、成功门和停止条件

**以下均为预注册建议，未执行。绝对版本锁定后再写合同 JSON，GPU时窗需另经用户授权。** 保留既有项目任务顺序。每个 step 必须能失败；所有未运行的结果标 NOT_RUN/NOT_APPLICABLE，不能以理论吞吐当测试 PASS。

| ID | 具体验收产物 | 继续条件 | 明确停止条件 |
|---|---|---|---|
| DF00 | SHA/metric definitions/模型资产清单、CPU边界 oracle、test fixtures | 所有参考 shape/epoch/correctness 正负控一致 | 错误 input 不被拒绝；目标改变；现有 test 回归 |
| QD00a | shisuiki v2（优先）、Aktor（备选）ABI＋短reference clip，完整 correction成本账 | 能独立读取合成目标精度状态，预算不否定潜力 | 无原 runtime / license / ABI可复核；即使理想接受满也无法过整轮门 |
| QD01 | 基于 HB00 增量的 coverage / paired remote value / summary / near / random / oracle；报告真实基准弱点 | >.9类稳定性必要门；真实接收增益及预估端到端≥5%+局部历史HB10%上界 | <.8稳定性/远端不产生收益/固定摘要等价/无足够任务占比 |
| QD02 | 一个条件化小桥或现成资产适配，无 ring 删除 | selected 与真实 q接受持续提升、独立OOD/近/远覆盖，预计正收益 | raw改善而selected下降；未过冻结门；训练重开重复 |
| QD03 | 只读共享reader与实际 temporary buffer，单槽/合批微基准和端到端，默认关 | 纯文本同target greedy token相同、sampling通过，实际墙钟/吞吐过门 | C3总行>8、主会话P95变差、全历史复制/IO不经济 |
| ID00 | A1固定R3原生 shisuiki 短窗reference＋成本门；与DFlash2/DSpark配对 | 新稿能提高强baseline有效提交数或减少whole round；极限预算支持真实收益 | full L23+逐slot head就已跨成本门；目标身份不符；只赢旧DSpark |
| ID01 | SWA-only 读target/GQA bridge 与W2048/W1024/negative/摘要四臂 | 同目标更高真实提交/轮而成本没恶化，或实际容量阻塞可解除 | T62重复；只有约40MiB且不影响准入；任意 target state改变 |
| ID02 | 在ID01 signal后，合法全局选点/摘要/近窗对照 | 新索引不损害target，端到端测量仍有净收益 | 额外全历史扫描比草稿现路径贵；oracle 也无信号 |
| ID03 | A4 R3与C32 R2各自target gate独立复测 | C32真实任务先合格，强R2草稿对照已完成 | 原R3样本不能复现；R2输出质量降、出现循环或未达到既定质量门 |
| DF05 | 最终集成/压力，feature flag默认off，CI＋SM89硬件门 | 同目标质量通过，任务墙钟更快且保护前台，内存可用 | 任何不变量失败、内存瞬峰/OOM、上下文缩减、工具错误、长文弱化 |

### 9.1 质量与速度合同

- **现有 GPU/HTTP/客户端合同保留**。Qwen4 至少真实 Pi / Codex 14步和HTTP12项、C2 interleave guard、C3原采样与合批质量队列，Inkling沿 G2、V4 KL、T45/sha和既有 long retrieval 合同。具体门以运行当时台账最新版本为准，不能以此文提出更宽松值覆盖。对 reward/accuracy 采用用户已有阈值；若独立新小目标没有成文门，先固定 paired quality NI 下界≥−1.5pp，长文检索和工具成功不得退化，样本有限而 CI 太宽时写 INCONCLUSIVE 而非 PASS。贪心 same target/same shape 必须逐token一致并且生成长度/停止原因相同。采样路径按目标 distribution 与固定算法 replay 验收，不强求不同耦合方式同 seed逐 token。
- **性能门**（建议）：默认同 target、同 workload、同采样/提示、同上下文/batch/缓存、相同最大输出；速度主要看成功任务/小时或每成功任务墙钟、P50/P95 TTFT/ITL、整体输出吞吐，不看“预测 token”计入吐字。必要最低目标 +5% 净 throughput/等价任务墙钟改进且95%配对区间排除0，主要长期路线目标≥10%；既有 stronger gate 更严格者沿用。前台 P95 RTT/ITL ≤1.03×，不能用背景吞吐牺牲用户工作。全局C3有前台优先政策，不改8总行，2/3/4 并发按当前原合同；已结束的16行不重开。
- **长文与冷启动**：8K、32K、128K、200K按阶梯，先新 draft 离线 8/32K，实际端到端短档无退化再扩大；冷 TTFT不可恶化>3%（或当前门），128/200K测试检索、双跳、近尾纠正和精确工具结果。初始图捕获与恢复也计入一次性开销，不能只报热回放收益。
- **内存**：真实显存/allocator物理页、峰值 host RAM、HostParked/checkpoint 实际份数、transfer 与 workspace；不能从固定ring逻辑字节推断一定多出上下文。若选择新方案只为容量，必须证明真实 admission（例如额外主＋短agent 无牺牲现有context、无新增频繁冷重算）；若没有这样的压力，只省40MiB不立项。
- **阻止虚假PASS**：至少不同种子、同任务成对，交替A/B/B/A（单机温度/power/driver控制）且公开输出基准版本、GPU/Pstate、未测项和失败行；每轮真实 accepted count、q/μ、是否simulated、实际verify宽度、是否纯greedy、TTFT、总tokens和墙钟。只测完1/3组不能写全体结果。每组统计 request-cluster CI；不要用两个不对应的 request集计算 paired bootstrap；无 profiler 实测为主，profile另跑；若2026-12-24后代码变化需重新固定HEAD，防止文档过时。

### 9.2 回滚及交接

- baseline production 二进制/配置、模型及 draft weight资产、采样策略均不改；独立候选默认off，设置错误或未找到view时旧草稿/普通目标运行，不因新资产不可用改变用户任务。
- 所有工作在隔离 worktree/目录，新的实验包只追加到独立路径，经用户批准另立分支和PR，不擅自更新已有台账状态；运行前合同、manifest、SHA，运行后真实回执、独立审查。设置开关可单独关掉，恢复原版本后跑已有 HTTP 客户端门；生产切换另获授权。
- check list：目标状态权威、合法位置/epoch、不完整 mask、模板、工具调用、R2/R3相互隔离、峰值显存、stats correctness、C3 pacing。任何一项硬门失败先回退，不为速度减少质量或改动上下文。
- 除非用户要求后续执行，本报告结束时只提交文档。没有启动 GPU、训练、下载权重、预占内存、修改代码/config/线上服务，也没有修改/合并上游项目。

## 10. 最终排序和建议

1. **先 QD00a + 复用 HB-00：** 已有真实发布的 Qwen4 DFly2-KV v2/长文 Aktor、以及用户台账早期探针能把“要不要重训”的问题变成两个便宜可证伪的离线试验。如果现成权重在 GSQ-RCO 同前缀的实际 expected commit 数不错但 correction太贵，先评估常数摘要/低秩简化，不直接移植全架构。绝不能把旧论文的 62%/81% 跨卡吞吐当估计。
2. **再 Inkling ID00：** 原版 R3 的公开原生只读草稿有参考实现和任务接受信号，最值得不用训练先做资格判断；它没有 QSA 且 global 扫历史，七次 head 需要严格成本门。只赢DSpark不等于赢当前更快 DFlash2。如果不能赢强 baseline 或实质解决容纳难题，就把研究收口。
3. **再按条件开启小桥训练、完整 native shared reader；** Qwen4 倾向 target sparse选择，Inkling 优先 target coda visit 调阅，不照搬腾讯 MLA。C32/R2 的真实质量/既定 D2 与 DraftPort 优先，不把新架构当成恢复 R2 模型能力的捷径。
4. **最晚阶段才组合并发或深度路线。** 两条模型各自 standalone 过门才考虑通用 committed history view 共享接口；C3 总行和原 verifier 永远权威。仍未证实 4090 存在正净收益，以上是具体的证伪路线而非性能承诺。

**最终 verdict：** GO（离线、已发布草稿资格门和 HB-00 合并增量）；HOLD（训练/SM89修改/生产切换，直到独立强基线证据）。真正可能突破的不是显存大幅下降，而是草稿接收到相关长程信息后的更长接受前缀，能否在保持本机原有高质量与主会话延迟的条件下支付自己的访问和纠正成本。


### 附录 A. 证据登记和复现状态

| 证据组 | 固定来源 / 检查方式 | 此次状态 |
|---|---|---|
| DFly2 论文、AngelSpec | arXiv:2611.34776v1、5c1f300；正文表6–12、Eq.6/7/12、训练/索引实现 | 已读 |
| 2.1实装 | 模型卡0db3696、INT4 2e1120e、SGLang fcde9ef、vLLM a8a0566 | 已读配置与关键源码，未运行 |
| Qwen4现有资产 | RadixArk 162f0a55、shisuiki 7b2a88d、Aktor 2e61637 | 已读公开文件列表/config/参考代码/评测；未下权重 |
| Inkling现有资产 | incoai 4f9088e、shisuiki 234bad5、OceanZ 0424d51 | 已读公开文件列表/config/评测；未下权重 |
| 自有源码与实验 | main ef90d896、台账 cad6f5be/v505、生产v503回执 | 固定SHA、目录树与关键源码/台账证据复核；未读取私有模型或会话 |
| 本机候选实验 | DF00–DF05、QD00–03、ID00–03 | NOT_RUN；需要独立规划和用户后续安排 |

所有新增速度/容量估算是预注册合同使用的预算，不代表新增实测。工作包 ID 仅属于本探索文件，不占用或重编号原 ledger 已存在的任务。没有未经授权的网络服务写操作或 GPU 运行。
