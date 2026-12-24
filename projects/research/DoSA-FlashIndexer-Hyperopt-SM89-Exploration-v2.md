# DoSA / DoSA++ / FlashIndexer / Qwen4 Hyperopt × RTX 4090：精确稀疏索引与长上下文专项探索方案 v2

**日期：2026-12-23｜v2（独立新版）｜状态：只读源码与论文审计 / 待探索，未实现、未运行 4090。**

本版整合原 DoSA 方案、随后对 GBMilady/qwen4-hyperopt 的专项源代码审计及本机现有台账。保留原版，实施者应以本版为完整自包含规范；不是额外叠加一个新性能项目。  
**适用范围：** 单 RTX 4090（Ada SM89，24 GiB），Astral fork，Qwen4-35B-A3B GSQ-RCO 混合权重、FP8 QSA KV、FP32 block index、已微调 DFlash2；不改变 200K 生产上下文、已部署的 C3a 路径及当前模型质量。

## 0. 执行摘要：两条性能候选，一组强化质量门

**结论：值得借鉴，但不是把 DoSA++ 的近似索引器或 FlashIndexer 的 Blackwell 内核直接搬到 4090。** 真正值得探索的是将当前精确 QSA 打分和候选选择之间的中间数据搬运缩减掉，并检验同一会话相邻查询的真实候选重合是否能使二阶段选择更便宜。原有 QSA 已经按四个 token 聚合 key，只有四个索引头，且已有跨行索引 key 复用、TOPK5/分段 TOPK；这使得论文的主要收益来源缩水很多。

| 优先级 | 独立任务 | 价值和启动条件 | 结论 |
|---|---|---|---|
| P0 | 精确 score→candidate 紧凑写回，消除 dense scores 中间物 | 只改变数据流、不改变已部署 scorer 的数值；现有 TOPK5 是读取 dense scores 后才做阈值；先验证种子低界与候选容量，再测实际关键路径 | 首选 |
| P1 | 同会话近期 kept block 作为**精确**种子，共享候选读取和最终选择 | 原始全域无漏选，且不准跨会话、跨层或越过验证回滚；需 P0 证明阈值确实足够紧，额外状态与读写可摊销 | 条件推进 |
| P1b | 将四个查询合并进行 exact gather 的残余机会 | 已有 index key 跨行复用；只统计实际 attention K/V kept 重合和现有访存，不把索引重排当注意力加速。只有明确未复用的带宽/端到端收益才进入实现 | 诊断候选 |

历史 204,800 冷 prefill（W60）中，index score + TOPK 是 1.0873 s / 16.5177 s trace span，即 **6.58%**。假使这两部分整体快两倍，且节省完全落在串行关键路径，冷 prefill 约少 0.544 s、3.29% 时间；极端完全消失也只是少 1.087 s。**这不是已经测出的 v503 性能，也不是论文 2.7–6.0 倍的移植收益。**

Hyperopt 的原生 CUDA fused LI+TOPK 证明这种数据流有实际实现参考，但其强制启用门槛为 131,072 **pooled blocks**，即 524,288 raw tokens；本机 200K 仅 51,200 blocks，且 K dtype/scorer 不同。其后续同分修正（0062）本身尚未在 CUDA 验证，严格大于阈值的候选溢出仍需由我们独立设计安全回退。故本版不新增 CUDA 移植路线：将其候选管理、溢出/排序对抗测试加入 DS1；将零关键词重叠双跳和相似伪更正加入已存在的 P-H/lret 门，不重复建立新质量体系。

优先把是否值得做变成便宜的离线判定，而非新的长 GPU 窗口。先不碰模型、训练、KV 精度和上下文、已上线的 8 行合批。若 P0 没有足够余量，直接关闭且保存原因；不为了完成方案强行编码。

## 1. 固定基线、约束与证据级别

### 1.1 最新仓库 / 生产状态

- 引擎源码与当前生产二进制：[`ef90d89626d868e135f58d31d1f5b62d1d42cdd1`](https://github.com/lkyprogramer/inkling-4090-engine/commit/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)。
- 实验台账：[`44ddfe22cfee4e95f9e17901f2263b234d25c0b8`](https://github.com/lkyprogramer/CodexGame/commit/44ddfe22cfee4e95f9e17901f2263b234d25c0b8)，v3.0.504；执行版本 v3.0.503，[部署回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md) 仅替换二进制，113 个环境变量和微调草稿不变。最终真实 Pi/Codex 14/14、HTTP 12/12；空闲剩余显存 1,557 MiB。
- v500 的 C3a 与微调/抽样草稿是生产路径：`ASTRAL_Q4_LAZY=1`、`MERGE=8`、`LAZY_DRAFT=1`、`CAND_AHEAD=1`、`ROW_MAP=1`、`DRAFT_TEMP=0.7`、`SPEC_SAMPLE_LEAD=0`（均 `ASTRAL_Q4_` 前缀）。C3a 的 1–8 行 verify 历史成本分别 4.40/5.38/6.11/6.48/6.85/7.27/7.64/8.02 ms。主会话在 1/2/3 个后台旁达到单独运行的 0.91/0.81/0.82；真实部分重叠吞吐 1.108/1.305 倍未达到原 1.2/1.4 门，但主会话改善明显。16 行路线虽满足孤立 13 ms 门，按接受率加权无收益，已关闭。见 [KV-3 回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_kv3_20261222/README.md)。
- [抽样草稿门](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_draftft_20261222/README.md) 的 174 条按日留出请求 3.106→2.555ms/token 是整套 v500 联合改动历史实验；不是这次的线上墙钟，也不是单独微调收益。不公开私有权重与原始流量，不读取生产对话内容。
- 当前部署的旧模型于 v504 清理，旧 Strata 回退已经失效。[磁盘清理回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_disk_cleanup_20261223/README.md)。未来回滚仅以已验证的 Qwen4 旧二进制、配置和草稿为准，不依赖已删除的 Qwen3.8 原始数据。

### 1.2 保护边界

本文是待执行独立方案，不提交 PR，不修改台账/生产代码、权重、运行环境，不加载私人请求日志，不运行生产 GPU。实施者必须重新读最新 HEAD 和部署回执再冻结测试基线。实验目录独立、所有开关默认 OFF。保持现有 precision、causal mask、block selection、RNG、回滚和前缀状态语义。默认仅使用公开、合成或已明确允许使用的非敏感固定测试集；不以旧生产捕获的请求作为新的评测输入。任何新 approximate path 单独审批；本文所有建议的默认路线是 exact。证据分为：论文作者原始实测、本地历史实测、源码事实、理论/算例（没有在本机测过）、待实验假设。

## 2. 外部技术：DoSA 与 DoSA++ 是不同算法

### 2.1 FlashIndexer 实际仓库结构

[`llm-sys/flash-indexer@8d8de537611bc80939d4be08b639805a6e6fc566`](https://github.com/llm-sys/flash-indexer/tree/8d8de537611bc80939d4be08b639805a6e6fc566) 是论文入口，只有 README、`dosa_report.pdf`、`dosapp_report.pdf`，不是一个可编译 CUDA 引擎。其 README 指向 [DoSA SGLang fork](https://github.com/llm-sys/dosa-sglang)、[DoSA vLLM fork](https://github.com/llm-sys/dosa-vllm/tree/dosa-main)、[DoSA++ artifact](https://github.com/llm-sys/dosapp-artifact/tree/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18)。论文 [DoSA, arXiv:2610.13990v1](https://arxiv.org/html/2610.13990v1) 是带数值前提的精确检索；[DoSA++ 2026-12-22 alphaXiv 独立 v1](https://www.alphaxiv.org/abs/2612.dosa-plus-plus-sparse-attention) 是近似筛选+精确候选重评分，不能混为一谈。可直接核阅 [同版 PDF](https://github.com/llm-sys/flash-indexer/blob/8d8de537611bc80939d4be08b639805a6e6fc566/dosapp_report.pdf)。

### 2.2 DoSA：先证明不能赢，才丢候选

DSA 在每个位置计算 `s_i = Σ_h w_h ReLU(q_h·k_i)`（权重可正可负）。DoSA 从至少 K 个合法 seed 计算完整 score，以第 K 大值 τ 作为全域第 K 大值的下界。选择 r 个保留头，将未计算的正头以投影及残差上界界定、负头以激活感知下界估计其减分。只有 `U_i < τ` 时才能安全丢掉 i；`U_i == τ` 不可随意丢掉。剩余候选完整原分数、最终精确选择。FP8 数值误差、有限候选缓存、非有限数值需要保守误差项与全域恢复（附录 C），不是无条件逐位等价。

- 原论文 60 配置上完整 indexer 最高 2.74× 对 SGLang、1.69× 对 LiteTopK；约百万 token GLM-5.2/DeepSeek-V3.2 TTFT 对 SGLang 1.86/1.94×，不是 4090。
- 论文 §4.4 的一项关键消融中移除负头聚合后候选存活从 2.65% 增到 95.06%（该样本）。本机 QSA 没有该负权机制，不能期待同样效率。
- 最重要可迁移的是**先求阈值下界、只对确定不可能入选的 score 减少存储/后续 selection，再设安全恢复**的数学结构；不是原 FP8 kernel 或负权几何证书。

### 2.3 DoSA++：用一条方向先找，四个查询共同精排

原 PDF §3–4（式 1–8）：在原 DSA 得分上使用少量高分 probe 估计每个头的 ReLU 激活频率，结合原头权重折叠一个方向 `v_r`，扫描合法 key 的线性点积，以抽样估计 cutoff 得到提案。组内四个连续 query：两个 global，每个只用一个方向；两个 local，每个按四个位置 segment 估方向。每组以位图 OR 合并共同可见区域的候选，并只加载一次公共 key，用 4H 头 `Q_group K_U^T` 求原分数。头间 ReLU、求和和最终 Kth 选择并没有省略。只对候选精排，不对未被任何 predictor 提出的 key 重新求分，**漏选不可恢复**。

| 超参数（作者默认） | 真实含义 |
|---|---|
| `H=32/64/64, D=128, K=2048` | GLM-5.2 / dots3-note Preview / DeepSeek-V3.2；选的是 key token，不是本机 QSA 四 token block |
| 512 probes/region，top 2% 拟合 | local 是 4 个独立区域；高分抽样需要计算原头分数 |
| 4096 cutoff samples、512 hist bins | 估计候选数量目标；这是 proposal 不是精确 score 低界 |
| 默认 12,288 seed、16,384 cap | 短前缀全部可见 key 做 seed；超 cap 均匀降采样，不保证保留真赢家 |
| 6K @32K、12K 更长 | proposal 数量目标而非保留最终 2K 的保证 |
| 5 字节记录 | 20-bit key ID + 20-bit score code；边界 bucket 重新评分，保护 shortlist 内精确性 |
| Decode：缓存前三个 query | 用其 projected heads、weights、causal endpoints，共享候选；论文没有独立 decode speed A/B，不能套 prefill 结果 |

共享有代价：若并集中一 key 由 c 个 query 提出，少 c−1 次独立 gather，增加 4−c 个完整多头打分。低重合时可能更慢。

### 2.4 作者性能、质量与重要限制

原论文 §5 图4、表1–4、附录 B 表8，SGLang、两节点共 8 GPU（论文未明确 SKU，不能假设 H200；artifact 实施针对 SM100），TP8/EP8，FP8 模型；1M uncached prompt、16K prefill chunk。

| 模型 | native DSA 1M TTFT (s) | DoSA++ TTFT (s) | speedup | 完整 indexer speedup |
|---|---:|---:|---:|---:|
| GLM-5.2 | 136.39 | 50.06 | 2.72× | 14.17× |
| dots3-note Preview | 102.12 | 24.63 | 4.15× | 15.33× |
| DeepSeek-V3.2 | 470.65 | 77.97 | 6.04× | 17.50× |

原文表3：DeepSeek-V3.2 的 128K/256K/512K/1M set recall 99.80/99.59/99.19/98.87%；1M native mass recall 82.43%，++ 82.31%。这些平均值不是每层、每行保全。1M 消融表2，12K global-only 90.31%→2 global+2 local 98.91%；同样配置缩到 6K 96.99%，TTFT 77.97→70.98s，RULER 消融分 82.26→80.42。表8 SWE 成功数有增有减（原生→++：397→396，p=1.000；367→378，p=.152）；均不是每个请求逐位相同，且不可证明 Qwen4 安全。图5单卡 profile 是索引/gather 等分项，不等于单卡完整推理速度。

**因果性**：严格验证目标不仅是“候选 key 在自己 query 的 visible prefix 里”，还应保证早 query 的近似选择不被同组更晚 query 内容改变。论文 §7 主动指出未来训练可使用 causal prefix OR（只访问自身和此前 query）；这说明常规四行共用 proposal union 不是这种前缀不变保证。现引擎须支持长会话 prefix replay、切块、spec rejection、cancel/rollback；若近似候选依赖未提交的未来 query，前缀状态可能因 chunk 或 speculative width 改变而不同。只有经本机 exact oracle/安全证书和完整回退证明真正的 TopK 不变，才能允许这种物理执行共享；本方案直接禁止未来 query 被用作逻辑选择依据，降低验证负担。

### 2.5 Hyperopt：与原 DoSA 结论交叉验证，而不是重启新路线

#### 固定证据及已披露测试边界

- 项目 [qwen4-hyperopt@050096eb071067bb4f2043db3ec44920cbde1f84](https://github.com/GBMilady/qwen4-hyperopt/tree/050096eb071067bb4f2043db3ec44920cbde1f84)，对应 [llama.cpp fork@18d7946aa5fbeff42a448f7b21d961d61d6b9aef](https://github.com/GBMilady/llama.cpp/tree/18d7946aa5fbeff42a448f7b21d961d61d6b9aef)。README 的 69 里程碑、旧预览 61 patches 与实际 96 个 patch 文件不同，固定提交而非宣传标题归因。overlay 根未发现可确认许可证；llama.cpp fork MIT，已有第三方代码声明仍需识别。优先独立设计，不直接复制补丁；本版未编译或执行任何上游代码。
- 主用 Cyber-Q4_K_M，完整 Q8_0 LM head 与 Q4_K_M DFlash2 等；我们是 GSQ-RCO 混合权重、Q8/NVFP4 混合 LM head、FP8 QSA KV、微调且抽样 DFlash2，硬件/权重/采样均不同。
- A100 80GB 427.31 tok/s 为 0K W2、263 token/43步 greedy 单次峰值，W2–W5 322.59，ALL 318.48。见[原始 p0060 日志](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/benchmarks/logs/a100-80gb/p0060_0k_linear_n7.log)。不能把峰值/每轮延迟当真实 Pi xhigh 端到端。双枝树 2×8（16行）额外步时约+32.7%，接受 token/step 只+12–17%；本地 C3b 同样无净收益，维持关闭。
- [作者诚实披露](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/README.md#honest-disclosures-evaluation-regimes--known-boundaries) 区分三种 regime：最高连续单次 prefill 1,048,576 tokens/965,328 unique code；2M–8.36M 的 32K 独立拼接每块 GDN 重置；2M–33.55M 的 4K seed tiled state 是压力/检索测试，老 A100 33.55M 未重验纠正 RoPE 的状态。修正位置的 M3 8.39M/16.78M Lossless 只有 4.50/3.65 tok/s。真实高熵 8.36M 零关键词重叠两跳即使扩大 K=2048 blocks 仍失败，[负结果原始日志](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/benchmarks/logs/a100-80gb/p0046_8m_unique_twohop_snr_floor_k2048.log)。这些条件不能证明长期连续 GDN/用户任务质量，mmap 0 SSD 写不是0 SSD 读；A100 host 约138 GiB page cache 也与本机64GB条件不同。故不改变现有200K上下文、FP8 KV 或引入冷 SSD 新路径。

#### 0049 / 0055 / 0062：为何是 DS1 最好的外部实现参考，但不能直接合入

[原始 CUDA dispatch 和 allocation L4369–4497](https://github.com/GBMilady/llama.cpp/blob/18d7946aa5fbeff42a448f7b21d961d61d6b9aef/ggml/src/ggml-cuda/lightning-indexer.cu#L4369-L4497) 硬限制：CC≥8.0（因此架构可运行范围比 DoSA++ SM100 广，但不能代表其算法与本机兼容）；单 stream、1..8 rows、D128/H4、K dtype Q4_0；B1 FP16x2，小批 IMMA（量化 Q），与本机 FP32 block key, score_rt fp32 FMA、score_mma fp16/fp32 不等价。模式强制 n_kv≥131072、auto≥4194304；本机51,200 blocks 甚至不满足强制路径。在8行时 8×131072×4B seed 分数≈4MiB，候选 index+value 8×524288×8B=32MiB 仅两项就36MiB，不含其他 scratch；实际 dense buffer 是否取消分配须独立核查，不能把少写等同于多腾同量显存。对 51,200 blocks 的候选，外部固定 seed 已经超过全域，不应照搬参数。

- [0049 patch L1235–1241](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/patches/0049-Patch-0049-Wave-3-Dual-top_k_rows-fused-dsv4_hc_pre-.patch#L1235-L1241) 与当前源码可见真实分段：对一组不同合法 seeds 算原分数→精确 Kth threshold→扫描并紧凑输出候选→最终 radix topk。这是与前述 DoSA v1 相同的安全阈值思想（不引入近似折叠方向），因此**继承 DS1 方案，不换实现基础**。
- [0055 patch](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/patches/0055-Patch-0055-Wave-8-Compose-Fused-LIGHTNING_INDEXER-TO.patch) 更改 seed 65536→131072、MAX_CAND 262144→524288，并把 EXPAND=12 composable。它的 expand 在 ncols>262144 才启用，将其它邻近块纳入最终选择并给 score 设置 causal-valid marker，不是原 TopK；不要把“exact causal score marking”当逐 ID 原值正确性。本版不用 expand、LI_HIER、MORSE_SHIELD 或显式改权。
- [0062 patch](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/patches/0062-cuda-deterministic-li-emit-candidate-tie-break.patch#L4-L11) 修正旧逻辑让等分随 atomicAdd 到达先后截断的问题：分开 gt_cnt 与 tie_cnt；若 gt_cnt<K 而等分超过 TIE_CAP，按绝对 kv_pos 升序 rescan 救回；末端按绝对 index radix 选 ties。固定版本 README 明确 CUDA 修复待 nvcc/CUDA0 测试，Metal 0063 在262K tie-storm 6/6、每种5次重复及 534/534 TOP_K 通过，不是 CUDA/当前模型验收。源码 [L1361–1387](https://github.com/GBMilady/llama.cpp/blob/18d7946aa5fbeff42a448f7b21d961d61d6b9aef/ggml/src/ggml-cuda/lightning-indexer.cu#L1361-L1387)、[L3947–3959](https://github.com/GBMilady/llama.cpp/blob/18d7946aa5fbeff42a448f7b21d961d61d6b9aef/ggml/src/ggml-cuda/lightning-indexer.cu#L3947-L3959)、[L4199–4204](https://github.com/GBMilady/llama.cpp/blob/18d7946aa5fbeff42a448f7b21d961d61d6b9aef/ggml/src/ggml-cuda/lightning-indexer.cu#L4199-L4204) 仍有 cand_cnt>max_cand 时 truncation 的代码路径，tie-only 救援不覆盖严格更大候选超过容量的任意输入。不能以作者“100% exact”宣传替代我们所有输入的完整性证明；本机 DS1 必须把**任何**容量溢出视作原全域路径 fallback 而非截断。

**与 2.2/2.3 的统一本质**：DoSA 原版用分数的安全几何上界削计算；DoSA++ 折叠并集后近似 shortlist；Hyperopt 0049 保持自己的已量化 scorer 全域扫描，只少写 score/筛选。对本机唯一低风险路线是保留当前实际 scorer、当前精度、现行 TopK 比较器，将 seed cutoff 的使用前移到写回阶段，并明确定义任何 overflow 下回退。DS0 若不能满足回本门，照常终止，无需照抄该 4-stage 工作流。

#### 两个条件性补充（不开新性能项目）

- Bit-plane Q8 LM head：外部 [E018 A100-40GB](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/docs/experiments/EXPERIMENTS.md#L241-L252) 全248,320 Q8 rows, margin=0；head 687.7→235.6 μs（2.92×），greedy AR 103.8→109.2 (+5.2%)，DFlash2 n6 target verify 515.60→521.24（+1.09%）。本机 [混合 head](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1087-L1103) 只有65,536 Q8 行，其余NVFP4；当前抽样验收要求 top-k/top-p、p/q rejection residual 等保全，贪心 argmax 不充分。本次不再发起 head 改造。
- PLE 0067 在 M3 Pro 针对懒加载 IQ4_NL（72B packed row、11.52 GB host 模型、44.04 MB seqlock cache，4/4 greedy），DFlash2 4任务聚合74.11→76.18 (+2.8%)，部分任务反退。当前 v503 [session.rs#L5949–5961](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L5949-L5961)、[prepare L6012–6068](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6012-L6068) 小行已 mmap FP8 rows、无每 row 文件调用，经 CPU gather 后上传 packed bytes；prefill 用 reader，先前 PLE 去重已有专项评估。44MB cache 的收益既未在同模型验证，也不能跨到 current host cache 持久化状态。只在现有 HOST_ROWS、major fault 或 host wait 指标证实成为瓶颈时另讨论；不增加该 cache，更不移植不安全的 C++ seqlock（非原子 payload 读写、owner identity concurrency 需专门证明）。

## 3. SM89 与源码迁移边界

### 3.1 DoSA 代码的真实可运行范围

- vLLM [dosa-main fork](https://github.com/llm-sys/dosa-vllm/tree/dosa-main) 与 [PR #63381](https://github.com/vllm-project/vllm/pull/63381) 联动源码，文档 `docs/features/dosa.md`、`cmake/dosa.cmake`、`csrc/attention/dosa/common.cuh`：SM100 家族、CUDA 13、FP8，H32/H64、D128/K2048；主要走 prefill，普通 decode 路径仍走原索引器。其门槛 ≥131072 **keys**，本地 204800 tokens 只有 51200 block keys。UMMA/TMEM、`10.0f` 不支持 SM89/SM90；禁用 PDL 也不能运行。上游 PR 审计时未合并。
- SGLang [PR #44439](https://github.com/sgl-project/sglang/pull/44439) 同类方向。fork 根 Apache-2.0，但各文件可能含第三方 notices，不能假设所有相关材料可任意复制；本地 Rust/CUDA 不需要引入整个 Python serving stack。
- ++ artifact [`implementation/README.md`](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/implementation/README.md)：32/64K selector 是 `src/folded/`，128K–1M selector 是 `src/long/`，32K serving 是 `ttft/`，原始参考是 `original/`；`selector.py` 管理 prefix/history，`core.py` 编排折叠/scan/refine，`dosa_plus_upstream/global_focus_fused_v2_sm100.cuh` 和 `local_focus_fused_v2_sm100.cuh` 指明目标架构。实现涉及 FP8、TMA、SM100 warp 专门化及压缩 record，不可换个 arch 参数直接用。仓库固定提交树中未发现 LICENSE/NOTICE/COPYING，论文/README 授权不等于源码授权；**只采用论文算法思路进行独立实现**，除非后来得到明确代码授权。

### 3.2 迁移成本判据

4090 用 FP16 `mma.sync`、SIMT `fmaf`、warp vote/prefix sum、shared memory、`cp.async`（若真实测得收益）。保留本地 GEMV/FP16 score path，不采用 SM100 TMEM、tcgen05/UMMA、TMA 版 shared refinement 或 Hopper WGMMA。SM89 中 FP8 MMA 的累加精度也不能直接视为 FP32 等价；本项目已经有相关旧审计。为这次 exact 优化将 K/Q 的输入转换、FMA 次序、scale 与 reduce 保持同位，不重新量化。不能因两方案在数学式上相似就用同一种 native reference。

## 4. 本机 Qwen4：源码级对比

### 4.1 算法与状态

[`qsa_ref.rs#L3-L19`](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/qsa_ref.rs#L3-L19)、[L87-L125](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/qsa_ref.rs#L87-L125) 明确区别：每四 token 的 key 先 pool，RMSNorm，按 block 首位置 RoPE；索引 `H=4, D=128`，无 DSA 的 learned signed head weights，得分 `Σ_{h=1..4} max(q_h·k_b,0)/sqrt(128)`。选最多 512 个完整块＝2048 raw tokens，不满四 token 的尾部另行保留（至多3），并非把所有 raw tokens 独立评分。完整 block ID 的边界是 `floor((position+1)/4)`；当完整块数 ≤512，全保留，不走筛选收益。

10 个 QSA 层，attention KV FP8（2 KV heads, head dim 256），选择器 block keys FP32；不能把 FP8 attention KV 与 index key 精度混为一谈。索引与实际 attention score 是不同计算：**改变选中块即改变目标模型实际 attention**，DFlash2 的验证只能保证相对于被改变后的 target，而不是原 target。

| 细项 | DoSA/++ | 现有 Qwen4 | 对迁移的意义 |
|---|---|---|---|
| scoring unit | 每 token | 4-token 完整 block | 200K 只有 51,200 个候选，不是 204,800 |
| 多头 | 32/64, signed weights | 4, 等正权 | 负头证书不适用；折叠 4→1 的理论上限远小于 64→1 |
| K | 2048 key tokens | 512 blocks + tail | 相同 raw-token 上限但 shortlist 容量必须按 block 重定 |
| 目标 KV | DSA/MLA FP8 | FP8 QSA，block key FP32 | 不改 KV、不重做模型训练 |
| 质量 | v1 有条件 exact；++ shortlist 近似 | 已验收 exact / 已发布 precision 合同 | 不能靠 recall 掩盖掉质 |
| 批次与 session | contiguous 4 query / large serving | C3a 总 8 行、独立 session，主优先 | 不能跨 session 合并逻辑 key ID |

### 4.2 硬件路径和现存数据流

- [`crates/model/src/qwen4/session.rs#L7149-L7205`](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7149-L7205)：`idx_prep`→`idx_select`→`attn_sparse8`；准备和评分可与另一 stream 的 attention prep 并行，测量应看真实关键路径（不能机械加总各 kernel）。
- [`crates/kernels-src/cu/qwen4.cu#L486-L586`](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L486-L586)：小组/index score FP32 FMA；`astral_q4_idx_score_rt_b` 每 warp 把 8 个 block keys 放寄存器、同 tile 复用在各 query 行和 4 头上；TB 模式按 session tile 隔离。所以 **索引 key 一次读、多行打分已经存在**，不是此次创新。
- [`qwen4.cu#L3351-L3435`](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L3351-L3435)：>16 token 的 prefill `astral_q4_idx_score_mma` 64 query×64 blocks，128 线程，FP16 Q/K 操作数、FP32 MMA sums、逐头 ReLU，最后按可见 mask 写 scores。现有数学已经为当前 batch shape 特化；不能把 FP32 scalar 当 prefill 的唯一 bitwise 真值。
- [`qwen4.cu#L1267-L1294`](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1267-L1294)：TOPK5 先从**已经写回**的 score 行抽样界定 Kth 阈值，再用精确 histogram/refine；TOPK_SEG 对分段各自 top-K 然后全局 merge。相同分数优先低 block ID，输出升序；上游 DoSA “合法任意同分 ID”不足以满足本地合同。
- [`crates/kernels/src/qwen4_rows.rs#L328-L364`](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/qwen4_rows.rs#L328-L364)：C3a 工作流程 `rt_l→seg_l→merge_l`，每行仍写全量可见 dense FP32 score，再读 dense score 做分段/归并。row table 每个 session 各自 cache/position，不能按物理 block ID 合并另一个 session。

因此真正仍未证明的，是在不改 `score_mma/rt` 数学的前提下，让消耗者直接获取足够的 precise candidates，而非 `dense scores → 多轮扫描 → compact`。现有 TOPK5 抽样门与分段归并应该是强基线，不重新发明它们。

### 4.3 以前的实验就是边界

| 台账证据 | 已知结果 | 本次处理 |
|---|---|---|
| [W60 200K 冷 prefill](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/w60/T_doc_204800_prefill.txt) | score 822.7 ms、TOPK5 264.6 ms，ATTN 本体 1639.5 ms；kernel busy 15793 ms，trace span 16517.7 ms | 历史收益上限，需现场重新分解 |
| [W59](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/w59/README.md) | 200K score 每 index 层约35.8µs，约740 GB/s 局部带宽，10层约0.36ms；同窗 plain 约5.49ms/step | 已接近 bandwidth 约束；score-only 全消除也仅约6.6% step 时间 |
| [台账 CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/CHANGELOG.md#L580-L584) | TOPK5 200K cold prefill −1.9% (HX41 已上线)，TOPK_SEG 历史长 context 受益 | 非新候选，不拿旧收益当增量 |
| [HX54](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/hx54/README.md)、[HX54b](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/hx54b/README.md) | IDX_K16 长上下文受益 2–4%，32K/短门失败，HOLD、默认 OFF | 不是当前方案的前置，不变更签验门 |
| [PERF5 2026-12-22](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_p0p1_20261222/perf5_indexer.txt) | uint2 97.11→97.38µs；+ldmatrix 102.35µs，128→168 regs | 不重复 load vectorization |
| [旧 QSA/KV 方案审计](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/research/20261211/qsa-kv-plan-review.md) | 对注意力 g1u 去 QK/PV 的旧诊断显示大头是 gather/transpose/softmax/sync，禁用 QK 只少约10.8% 单核，不能冒充 indexer score | 不重开 FP8/INT8 QK 或 PV、KV4 等已否决路线 |

## 5. 带宽、算术与收益预算（所有推算明确不是实测）

### 5.1 绝对量与 Amdahl 上限

204,800 raw tokens → 51,200 completed blocks。FP32 key 128维，一行逻辑读取约 51,200×128×4=25 MiB/层；dense score 一行 51,200×4=200 KiB/层，十层25×10=250 MiB key /1.953 MiB score。多个同 session query 共享 key，物理 DRAM 不能按行数线性乘、score 也可能留在 L2。冷 prefill 可见前缀三角形：忽略尾组边界，一次 score float 输出总数量约 204,800²/8×10 层≈52.43 G entries，约 209.7 GB 十进制写量；至少一次对应逻辑读取，但这只是正向逻辑流量，实际 L2 命中/重读/stream overlap/对齐另测。

用 W60 `trace span=16517.7ms` 的串行可消除上界，score+selection=1087.3ms。`ΔT=(1-1/s)×1087.3ms`，剩余路径完全不变。

| score+topk 加速 s | 假设省时 (ms) | 200K span 时间下降 | 端到端吞吐增幅，理想 |
|---:|---:|---:|---:|
|1.25×|217.5|1.32%|1.33%|
|1.5×|362.4|2.19%|2.24%|
|2×|543.7|3.29%|3.40%|
|3×|724.9|4.39%|4.59%|
|4×|815.5|4.94%|5.19%|
|无穷大上界|1087.3|6.58%|7.05%|

若只省 TOPK5（264.6ms），上界仅1.60% span；只省 score 上界4.98%。要让200K冷启动少3%必须净省约496ms（score+topk 近46%），新 kernel 位于同一关键路径才成立。按真实负载前缀复用高的历史特征（旧统计 90%），不能把冷 prefill 的改善直接外推为真实任务 e2e。实测先看新 v503 的 cold/append/spec 分项。不得把 1.64s attention 本体也算成 DoSA++ 的索引改造收益。

### 5.2 为什么一头折叠不适合第一步

论文式8对每 query 的点积计数（不含维度公共因子 D）为 `(H*m_a*(1+L)/2)+m_r+(N-S)+H*S+H*C`。取作者 H=4 的本机假设、L=4、ma=512、mr=4096、S=12288：得到 `N+46080+4C`，而旧为 `4N`。此处 N 是 block 数，C 是共享后非 seed 的实际精排数。对于 128Ki tokens N=32768，C 若等于12288（只是假设）→4N /128000 =1.024×；204800 N=51200 同假设→4N/146432≈1.40×。实际并集 C 若分别超过13,056或26,880，理论点积都比全算更多；短上下文 seed 已覆盖全部块。若按本地 K 与候选单位调整降低预算，需要 4-head 本地分布的新校准，不能保证召回。现有 64×64 tensor-core scorer 不必将每个 key 从 DRAM 重读四次，理论点积减半不等于 kernel 加速。故 only exact seed + compact 是优先方向，折叠近似不进入实施路线。

## 6. 独立探索任务：先测，再改，失败即收口

### DS0 — 冻结基线与离线量化诊断（P0，必须先做）

不占生产 GPU 的初步工作：确认仓库、编译开关、所有参数与模型哈希；阅读最新台账确认本方案没有重复已做实验。准备无私人内容的固定输入：纯合成重复/随机 block key，公开 code/edit/工具调用、中文/英文，独立 seeds；上下文 8K/32K/128K/204800，边界 2047/2048/2049、4b−1/4b/4b+1，冷 4096 chunk、连续追加、单 token 与 1/4/8 verify 行、两至四会话总行≤8。固定目标权重、DFlash2 私有草稿仅在本机授权条件下保持同部署版本，不上传或读取训练日志。

待授权时用隔离 binary 收集**非内容性** trace 或合成矩阵；保存每个 query：阶段、layer、shape、合法 N、真实 Kth 阈值及 tie 数、候选计数、key L2/DRAM bytes、密集 score 写/读 bytes、score/topk/merge wall event、真实 kept ID（仅合成/公开输入）、restore/rollback、accepted+committed count。避免采集实际用户 prompt、tokens 或 logits 内容。建议 ABBA 交替，至少三对不同 seed，独立重复；ncu 权限不足只用 CUDA events/NSYS 可用范围，不能声称实测 DRAM。

- DS0-a：在相同 scorer shape 上对全部 scores 算 oracle，再用至少 K **distinct visible** seed block（均匀、最近、旧 committed kept；不能是仅采样少于 K 直接当阈值）。计算 seed 第 K 大 `tau`、候选 `n_ge(tau)` / N、overflow、tie group、各层 P50/P95/P99。候选数需要统计**全量**满足阈值的 block，不仅真 topK。
- DS0-b：对连续同 session query 的 kept 集合计算 intersection/union/Jaccard、unique-block 数、每 key 被几个查询复用、候选重合；分别 prefill 与 verify；独立会话仅分别测实际调度与 L2 干扰，不合并 key 身份。
- DS0-c：对当前 `TOPK5`, score-MMA, score-rt, segmented merge 做同形状 A/B 和 full-path 计时，分开冷 prefill、append、B1 decode、C3a merged verify。采样 trace 验证是否有明显写回/读取瓶颈，而非已经被 prefill 其他 stream 隐藏。

**Hyperopt 参考的成本/溢出审计（只读 DS0-d）**：记录 k=512、N=实际完整块、候选峰值、局部 seed 读写、overflow 率和 candidate buffer 的峰值占用。用 CPU 生成以下 score 行，不写 GPU：连续值、全等于阈值、阈值上下各一 ULP、所有大于某个很低 seed τ、负零与 0.0、非有限值、cross-segment tie。模拟原生排序、精确候选 compact 与固定 cap fail-closed，验证结果和回退。固定 seed sizes K/2K/4K，观测 τ=0 的概率；全域候选出现的流量必须单独核算，不能把 fallback 从样本删除。DS0-b 依据旧 overlap 实测，只增量针对 C3a。

**启动门（保守建议非既有项目合同）**：在目标长上下文候选量/overflow 确实允许紧凑 buffer；估计净可省关键路径≥3% cold span，或≥5% 真实 committed-token throughput/成功任务时间的合理迹象；8K/32K、主 session 不应受影响。不满足时只留 DS0 结果并关闭本次路线，不开发新 CUDA kernel。

### DS1 — Exact seed + compact score 写回（P0 首选）

Feature Flag 拟名 `ASTRAL_Q4_IDX_COMPACT_EXACT=1`（不存在，默认 OFF）。先针对 **cold/prefill score_mma** 单路径，8K/32K阈值以下原路径；只有必要才扩到 `score_rt`。保留现有索引 state 及 FP32 scores 作为 fallback。逻辑如下：

```text
for each row r of one session and layer:
    V = visible complete block IDs for row r
    if len(V) <= K: use existing all-visible behavior
    S = deterministic unique visible seeds, len(S) >= K
    tau = Kth (score desc, block_id asc) among S
    # seed score MUST use the SAME numerical scorer path as this row
    for tile of V:                       # all legal block keys still scored
        s = original_score_exact_bits(tile, r)
        emit (s, block_id) iff s >= tau.score
    if capacity overflow or invalid seed / NaN / inconsistent row:
        fallback to unchanged original score+TOPK path, before any state commit
    else:
        exact_select_K(compact_records, score desc then block_id asc)
        output kept IDs sorted ascending; append original partial-tail semantics
```

先不要引入数学 score 上界近似；保留所有 `>=tau`（尤其 ties），seed 若同时出现在 tile，只计算/写一次或严格按 ID 去重；固定 score 的计算顺序、f16 conversions、f32 accum、scale，同分排序。对于现有 MMA 的 seed 另走 scalar 得出阈值会破坏 bitwise：第一步可在相同 tile/相同参数下计算完整合法 seed tile 并取 seed scores，付出额外成本；如果不能保证完全同位则用原始完整 score 路径。严格保证每个 row 至少保留 K 个真实候选；overflow、kernel error、非有限值、capacity 不足走原路径，不能降采样。候选输出 compact records 仍用原 32-bit score + 本地 blockID，先不要仿 5B 记录（量化 score code/边界再算可能打破 tie/舍入）。采用 tile/warp scan 计数和 prefix offset，固定 cap，graph capture 形状稳定；借 0062 将严格更大计数与等分计数分开作诊断：如果任何行完整候选数超过 cap，无论是严格更大还是等分占满，设置同设备 overflow bit，graph-safe 原始 oracle 回退，不可按 atomicAdd 写到哪算哪。若实现 GPU conditional recovery，须明确所有保留块都来自同 score path、mask、causal prefix；不能用另一精度 rescoring 去救同分。对于本机实验，优先简单稳定的全域回退（先保证正确性，再测稀有 overflow），暂不实现 upstream 专用 tie-rescue。只有 DS0 证明 fallback 比例影响真实收益才考虑缩小回退范围。profile 对比 atomic contention、写入合并、L2、regs、smem、local memory spill 和 fallback 率。

**正确性证明**：S⊆V 且 |S|≥K，`tau_score` ≤ 全域 Kth score。排除 score 严格小于 tau 时不可能进原 topK；所有等分者都保存，按 `(score DESC, ID ASC)` 取 K，与原算法同样 ID 集合、count、升序顺序。若 fallback 写了候选但未将其提交给 session state，原路径重新完成 exact；不可部分恢复。这是与 DoSA++ 不同的 deterministically exact 结构。

对照臂：A=v503 原路径；B=A+同 shape seed 计算但仍保留 dense scores（开销）；C=A+固定阈值 compact 写回与原 tie comparator；D=C+实际共享 seed candidate（DS2，条件）。只评价 A→C 的净成本，每个臂保留同样目标/精度、采样、logical requests 和 verify 行数。记录 A/B/C 的 score 上游、prepare、select、merge、end-to-end 各个时间，防止把转移到 seed/probe 的时间“省掉”。

**新增长上下文测试重点**（覆盖已有单独 TOPK 的差别）：[当前 selftest.rs L561–583](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/testing/src/selftest.rs#L561-L583) 已有12组、51,200块、K512、2/3种分数重度同分及逐候选比对，不能称原实现缺 tie-storm 测试；新增对象仅是 DS1 融合路径。用独立 CPU 按 (score下降,绝对blockID上升) 排序，输出保持本机升序，对比每行 ID/count、tail、完整分数边界；跨 segment Kth tie；gt_count>cap、tie_count>cap、总数>cap 三种单独强制；少于K、seed失效、全0／全等分、NaN/inf；连续多次 graph replay、cancel/park/rewind 下同一输入逐位。CPU 数值 oracle 使用当前 scorer 已确认的 score bits，而不是另一个低精度 dot product。每例检测 fallback 标记、无提前提交、原路径 trace；旧 GPU 与新 GPU 都可能有共因错误，原独立 comparator 不能省略。

**验收门**：DS1 按 phase 和 shape 对当前 oracle 的 kept IDs、nkept、排序、mask、tail 逐位一致；所有小 fixture 和跨层、跨 chunk、long prompt、session park/restore、cache reuse/rewind/cancel 都无 mismatch。相同采样种子及同 batch schedule 下原已验收 target 输出、草稿接受分布不改变（C3a 已知不同合批形状可能造成末位差异，不能跨不同 schedule 强制全局 bitwise；每臂同 schedule 比较）。cold 128/200K span 目标≥3%（paired CI 下界>0），8/32K不退化>1%，显存无有害增加（实践先要求总新 scratch ≤64 MiB、去掉原旧 buffer 才能算净节省）。真实 Pi/Codex 成功任务/小时、主 P95 ITL/TTFT 不能变差；若只在冷 200K 可见，就限制功能启用 shape，不能说全局收益。

### DS2 — 同一会话、同一层，精确 seed 共享（P1 条件路线）

Feature Flag 拟名 `ASTRAL_Q4_IDX_SHARED_SEED_EXACT=1`。只有 DS0/DS1 证明 seed 强度、写回有收益后再考虑。把此前已完成/已提交 query 的 kept 当 seed 候选，通过去重、可见剪裁并按固定补满策略保证至少 K，随后用当前 query、当前 scorer 精确求 seed score，再全域扫描；旧 kept 绝不直接当新 query 的最终 kept。即便 seed 不好，仍只降低筛选效率不影响数学结果。对于多 query group，允许 share 原生 key tile 物理载入与 seed id read，但每行保持自己的 `tau`、score、vis mask、candidate count；不允许用来自另一个 session 或未来分支的结果选择当前 query。可用前缀专属 immutable seed（每次从已提交 kept 或重置）避免新 persistent state；如果加入状态，则 cache identity/层、request、slot generation、loop visit、position 必须完整，并支持 save/restore、truncate/rewind/cancel，按 C3a row map 隔离。重放时不同 chunk/scheduler 仍返回相同 kept。

**事件级测试**：首组无历史／上次有 0 或少于 K seeds、部分 block 完成、草稿 0/1/7 接受与拒绝后的相同 prefix、shared prefix pool、同 slot 被另一 session 接管、host park/restore、取消中途、短 query 插队；如果 seed 失效，以原 DS1 静态 seed 或原始路径无损回退。不能把 rejected speculative prev row 直接写入已提交 seed bank。

**推进门**：对比 DS1 only，固定相同输入和行数，净收益≥2% 目标长上下文（CI 下界>0）或减少候选写 bytes≥25%且真实 cold/append wall time有可见收益；整体超过 DS1 的真实任务门才合并。没有信号就不引入跨轮状态。

### DS3 — 精确共享实际 attention K/V gather（P1b 只做增量诊断）

不要重复 index score 已有 64×64 / rt cross-row 复用。QSA score 的选中 block 和 attention 的 K/V gather 是两条不同路径；只有从实际 `attn_sparse8` 已选 IDs 的 union 证明同 session 行具有足够读取重合且当前 kernel 仍重复 fetch，才讨论 shared gather。第一轮仅模拟相同 layer、同 session、相同 base pointer/slot generation 的 2/4 行独立 kept，计算 `sum|K_i|/|union(K_i)|`，记录 tail/每行可见 mask 与 k/v page locality；cache 重合不能当 DRAM 节省，基于 profile 验证 L2/DRAM/jit 形状。

若同一个物理 block 为多行所需，可按 block 分配 loading group，用原有 QSA attention 每行自己的 mask、softmax normalization、accumulation order，避免跨行改变归约顺序。不得把 union 整体直接当某一行 attention 的 kept；每行输出必须等于原集合（否则就是改变模型）。基线为当前 g1u/当下 C3a 的原 score→attention 路径，不变 KV store 和 FP8 scale，不增加额外完整物理 KV 池。共享 scratch 必须有固定上限；对于低 overlap、混合 session 或 tail 模式，直接走原路径。仅当诊断显示请求主路径净收益≥5% 或明确的长上下文≥3% 可解释收益，再做隔离实现 bitwise/质量门；否则止步。此项与 DoSA++ 的候选 union 不是同一个 kernel，也不纳入其 indexer speedup。

### DS4 — Idle reasoning divergence 观察门（条件项，不默认开发）

[0068 原始实现](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/patches/0068-Patch-0068-llama-server-async-preemptible-post-turn-.patch) 在 prompt-end 保存 partial checkpoint，结束后只在所有 slot 空闲时回到检查点，去掉最末 thought 内部 token，按512 tokens chunk 重算答案；新请求到来中断。[原始 M3 Pro 实录](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/benchmarks/logs/m3pro/m3pro_p0068_server_idle_think_compact_ab.log) 单个两轮请求：idle 4s 内额外重算869 tail tokens 耗时1689ms，下一轮 cache95→968/precomputed prompt898→25，prompt_ms 2560.9→350.7ms；仅0.15s空闲且chunk64时，TTFT 1873.9ms，答复 hash一致。这是把耗时搬到 idle，并非免费计算或总体吞吐7.3×。后续 [0076](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/patches/0076-Patch-0076-Guard-idle-think-strip-compaction-cold-kv.patch) 在182–191K遇到15–23s stall（cold slab seq_rm+prompt_save），增加阈值保护。不能沿用作者覆盖原 slot 的破坏性做法。

本机 [qwen4chat.rs L86–110](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4chat.rs#L86-L110) preserve_thinking 默认 true；[PrefixCache::begin L2597–2641](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L2597-L2641) 支持 continue、rewind 或最远有效 mark/cold。若 Pi/Codex 实际保留 reasoning，不做优化；只通过合成真实客户端两轮请求，无私人流量，记录匿名 token counts、LCP/实际 cache_hit、reason for rewind、queue waits、idle gap 和重复 prefill wall。若证实客户端**明确**丢弃 reasoning（不人为改变设置），至少在真实用户目标任务的公开复现实例中该错位贡献可见 P95 负担且空闲足够，才提出 separate shadow/alternate cache 方案：完整保留原权威历史与会话版本，按实际 renderer/客户端规范得到完整新 prefix，另建 checkpoint variant，在 idle 限额内逐chunk做精确 replay，任意抢占可丢 shadow，保证原状态、GDN/PLE/draft KV、tool 顺序与 cache namespace 不变。所有请求到来最高优先，长期占用 KV 池/host tier 必须计入，严禁长上下文主动重建导致主会话阻塞。建议先验 ≥10% 目标 TTFT 改善、旧路径 main ITL/P95 不退化、增量整机计算/内存成本可接受；达不到，记录 `NO_GO`。该门不是 DoSA 主线前置，也不计划在本次实施。

## 7. 回归矩阵、实验产物与回滚（总任务门）

| 维度 | 固定/覆盖情况 |
|---|---|
| 语义 | score same bits 对**实际 scorer**，同分低 ID、升序，NaN/inf 保守回退、完整/部分 block、causal mask、tiny 行全可见 |
| 上下文 | 2K 附近，8K、32K、128K、204800，任意 4096 chunk 边界与跨 chunk；append、重启缓存恢复、长 main + short bg |
| 形态 | cold prefill、warm append、B1 plain、spec 1/4/8 verify（总8）、2/3/4 session 并发；mix 主/后台，真实 Pi/Codex 14-step nginx，无 16 行重启 |
| 模型质量 | 同配置输出 oracle/既有 selftest 全部通过；已存在 greedy 与 sampled 质量集及固定 seeds，同一 schedule 比对；公开长上下文多 needle、相邻 block 重叠、跨语言/代码/tool structured output、真 task success；不只看 mass recall |
| 时延 | score+select kernel、CUDA event + trace span、cold/warm TTFT、P50/P95 ITL、committed token/s、每任务真实墙钟含失误/重试、主 session 下限；微基准与 e2e 分开 |
| 风险 | 完整上下文不缩水、不牺牲容量，不改变 QSA/KV 精度、DFlash2 sampler 或目标模型；graph captures 不按每行动态重建；按需 fallback 计时包含在结果 |

建议文件组织（仅建议，不在仓库创建）：`research/<date>/qsa-exact-compact/` 存设计、fixture manifest、每 phase/build hash、bench summary.csv、无内容的 candidate/overflow histogram、per-layer score parity、actual frontend smoke 和 verdict；每条明确 AUTHOR / HISTORICAL / SOURCE / MEASURED / INFERRED。开关 OFF 使用原始路径且不分配额外缓存，保证旧行为与原模型一致。仅 GPU lab sidecar/维护窗口在用户授权后跑，不在生产进程热插入；生产切换必须通过最终实际二进制的已验收 14-step client gate + 12 engine probes、driver guard、ready checks。部署回退使用当前验证的 Qwen4 二进制及相应 run.sh/IDENTITY，不再使用旧 Strata 路径。

### 7.1 强化既有 P-H/lret 长上下文质量门（新增细目，不重建评估体系）

已有 [ledger/docs/07_tasks.md L2569–2586](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L2569-L2586) 的120K/190K长文两跳、近似编号干扰、后文纠正、计数/求和；Swift think 43/48、greedy 5/6，存在真实弱项。因此不能表述为“第一次做双跳”。外部 [eval_heldout_suite.cpp L63–101](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/scripts/eval_heldout_suite.cpp#L63-L101)、[评分 L899–958](https://github.com/GBMilady/qwen4-hyperopt/blob/050096eb071067bb4f2043db3ec44920cbde1f84/scripts/eval_heldout_suite.cpp#L899-L958) 的新增价值是**语义改写、零关键词重叠、相似伪更正与分实体独立判分**。直接挂现有 P-H/lret 与 DS1/DS3 的最终质量 gate，不移植 .state 拼接或使用外部压力测试状态。

| 测试族 | 新增最小 fixture | 实施细节与判定 |
|---|---|---|
| Semantic two-hop | 远端证据 A：某物的旧名称/负责人；另一处 B：用完全不同说法的关系映射，最终定位同一个实体 | 实际文件中明确给出中介关系，问题改写不得直接暴露 A/B 的标签；独立判两条证据与最终归属，不仅字符串命中 |
| Contradiction+authority | 远端 A 旧决定，权威 B 更正，近端两个近似实体/后缀的伪更正 C/D，制造最近性干扰 | 最终值、权威归属、旧值误作新值、引诱饵、虚构编号分别记分。信息可被验证但不提供泄漏式关键字 |
| Cross-session / rollback | 主会话含双跳，分别单独运行与切入1/2短会话、恢复后继续；两个子会话含相似编号/互斥伪更正 | 主会话前后不应污染；同 schedule、同随机种子复验真正候选变化；spec reject、host/park restore、prefix hit 冷/热一致 |
| Context geometry | 原120K/190K保持，补32K/128K/204800及靠近4-token块边界、prefill chunk末尾的双跳变体 | 连续顺序 prefill，不拼接、不复制 KV state；使用公共或合成文档，问题逐个从同一初始 prefix 重置独立评测 |

示例（公开合成样例，具体 ID/名字在评估时动态生成）：卷一写“临床图谱的登记人绑定别名鸢尾—旧授权组”；卷二用语义改写说明该别名对应评估编号 A-847 及授权改由另一组、B 是唯一签发者；尾部放 A-847B、A-8470 两条非授权更新。问“图谱的当前授权编号和最终签发者是什么，为什么不是最近一条？”要求分别正确回答编号、签发者、权威证据，不能错误引诱饵或臆造。不同随机 seed 打乱位置、权限角色和标识符，控制输入 token 长度；程序用预生成 manifest 校验；需要语义评分时采用与臂盲化的 fixed rubric，不把长度/字符串命中当能力。

采用原 P-H/lret 合同作为最小底线；基线本身失败、候选独有回归、候选修复分别统计，不要求原模型不存在的完美分数。保持相同模型/effort/采样和固定 seeds，主会话有无子代理采用匹配 schedule 的 opt-off vs opt-on，再用 reference 对话证明隔离。若出现目标 scorer/kept/parity mismatch（DS1、DS2 exact）先判 FAIL，无需靠任务平均分掩盖；DS3 仍须满足精确读取、原归约顺序与任务质量。分别统计双跳两个事实、最终归属、诱饵误引、臆造、尾部/GDN 状态、主 session P95 和成功任务墙钟。对多个题目与噪声用 paired bootstrap/discordant task，不能只对 token 取独立样本计算夸大的 CI。报告注明 n、所有 failures，不得挑成功例子。

### 决策节奏

1. 第一次只做 DS0 的 CPU/静态 replay 设计和小型明确窗口的诊断，给出固定 N/k/shape 上的候选率、关键路径和可实现的净收益；没有空间即 `NO_GO`，不耗几天。
2. 若 DS0 通过，DS1 先在合成矩阵上完成 exact parity、继而真实公开 fixtures 的 128K/200K prefill，没达 3% 或 short 非劣即关闭。不得事后放宽门槛。
3. DS1 达标以后，DS2/DS3 各自独立 A/B，没新增收益则不再加状态或调度复杂度。
4. 把 7.1 的新增测试挂入现有 P-H/lret 与 DS1/DS3 的质量门；原有 heavy-ties selftest 不重建，单独测紧凑写回的 gt/tie 双 overflow 及同样的冷/热路径。
5. 仅在真实成功任务时间和长 main/短 bg 共存不退化、可归因且回滚可靠时，给生产候选。否则留作只读技术探索，不影响现在的性能路线。DS4 只保留为真实 strip 迹象触发的观察项，不属于本轮改造。

## 8. 最终建议

**优先派 Agent 做 DS0 → DS1 的精确候选紧凑写回诊断，并行评估 DS3 的现有候选重合与 C3a 物理读取，按净收益决定先实现哪个；不是移植 DoSA++ 或 Hyperopt。** Hyperopt 的 0049/0055/0062 提供实现参考与反例（阈值等分、严格大于候选也会溢出），新增语义双跳/误引门直接在 P-H/lret 扩样。 它既能验证最新论文最有价值的思想，又不需要改变 Qwen4 模型输出。如果只是看 paper/README 宣称的 14–17× 索引速度，这个收益无法落到当前四头、四 token block、24GB 4090 的实际执行瓶颈上。现有 strong baseline 已把大块收益拿走，只有减少尚存的 dense score intermediate、额外选择扫描或实证的重复 K/V gather 才是有价值的机会。

对接受率/真实任务效率保持质量优先。即使 DS1 无收益，这个快速否证本身也保护已有优化成果，不中断 C3a 的生产应用。

## 附录 A. 三组审计的最后交叉核对（为执行者提供额外硬证据）

### A1. 不要重复已经做过的 kept overlap 实验

[旧 kept_ovl/ovl.txt L1–8](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_21_20261209/kept_ovl/ovl.txt#L1-L8)：131072 单文档、仅第3/39层、32K/96K/124K 附近抽样，邻行 kept 重叠60.0–75.5%；8 行 union/512=2.22–3.05（逻辑去重上界61.9–72.3%）、4行1.61–2.03。它不是 DRAM 节省；原脚本删除了 kept 明细，所以只能使用归档统计。12月11日 [qsa-kv-plan-review L60–66](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/research/20261211/qsa-kv-plan-review.md#L60-L66) 与 [07_tasks L2216–2221](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L2216-L2221) 已提出两 query 合 CTA；后续落地的是 16B load/shared 而非跨 query 最终 gather。[v477 verify 回执 L58–66](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_verify477_20261218/README.md#L58-L66) 也将宽行重复读列为待诊断项。不必重跑旧固定单文档两层重叠率，DS0-b/DS3 只针对新的 C3a 按 session 隔离的真实 verify 分组，测物理流量及关键路径。诊断可与 DS0-a 并行，如果 gather 的实际收益预算更强，先做 DS3 的 W2 原型，再考虑 DS1 的完整紧凑化，按收益决定，不按阶段编号强制执行。

C3a 的最终 attention 确实仍按行读取：[qwen4_rows.rs#L425-L441](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/qwen4_rows.rs#L425-L441) grid=(heads,split,row)，[qwen4.cu#L1557-L1586](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1557-L1586) 按 z 读对应会话独立 kept[z]、尾部、FP8 K/V 与 scale；旧 [L1626-L1658](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1626-L1658) 的 _g 是单一 query 内多个 GQA 头复用，并非跨 query。另 [session.rs L1768-L1777](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1768-L1777) 的 C3a lazy 拒绝 looped 路径、pool 也拒绝 lw/native MTP，故不能说 Inkling 或多 pass 循环会一起提速。

旧 W55 204800 历史单 kernel 计时（10层总 μs，非 v503 wall time）：

| phase | score | seg | merge | 独立 attention |
|---|---:|---:|---:|---:|
| decode |357.5|81.2|141.0|152.0|
| verify W4 |346.2|83.1|149.9|261.7|
| verify W8 |438.5|84.8|151.0|425.2|

[decode](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/w55/T_doc_204800_decode.txt)、[verify4](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/w55/T_doc_204800_verify_4.txt)、[verify8](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_l1_20261213/w55/T_doc_204800_verify_8.txt)。不能把不同 stream 的核时间相加直接当关键路径。当 200K W8，一次 dense score write 1.5625MiB/层，十层15.625MiB；不要误认为消除索引 key 250MiB。以两行一 CTA 保留各自原数值序和排序为先；实测 overlap 与 traffic 成立才扩 W4/W8。

### A2. 精确阈值需要充分的见证与实际测量

[现存 TOPK5 qwen4.cu#L1107-L1138](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1107-L1138) 对每64块前8个评分采样分箱，取 K/4 分位先筛；真实候选 K..8192 才用，否则 fallback。DS0-a 建议对 K、2K、4K 个唯一合法见证做对照（max=N），并把所有 seed 计算成本计入；仅512个 seed 且其中一个在新 query 下分数为0，就可能使 tau=0、全域非负评分均幸存。不得拿旧 query 的分数直接当下界；只能借 ID 提示，必须用当前 query、层、visit、position、精度全部相同的 scorer 重新计分。一个简单反例：q1=v、q2=−v、q3=q4=0，原分数 |v·k|/√128，但头相加结果恒为0；一般 ReLU(Σx_h)≤ΣReLU(x_h)，仅说明最简单合头不是精确上界，而非作者全部 folding。理论上可以离线检查邻行 Lipschitz bound `S_r(b) ≤ S_a(b) + ||k_b||₂ Σ_h ||q_{r,h}−q_{a,h}||₂/√128`，仅实数公式；若太松则立即停止，不新增 GPU 方案，也不允许在没有保守 FP32/FP16 误差界与溢出回退前宣称等价。

原版实现外推降温：[SGLang reproduction README L102–131](https://github.com/llm-sys/dosa-sglang/blob/582a8a151d5b14bd3b9d79e932a6390638d11e5a/benchmark/dosa/README.md#L102-L131)，8×GB200、清 prefix、一次预热三次测量，GLM 32K chunk 在 131072 keys 的 TTFT 仅1.009×，约1M keys 才1.878×（16K chunk 1.004×/1.859×）。本地 ~51K keys，且已针对 Ada 优化，必须与当前实现直接 A/B。论文 §4.2 decode indexer 1.06/1.11/1.26× 对应 256K/512K/~1M keys，是局部结果；[vLLM fork 固定文档](https://github.com/llm-sys/dosa-vllm/blob/8b38bafc7c2201bbbc322acdde48b86dd22c4fea/docs/features/dosa.md#L3-L16) 目前 decode fallback。

### A3. DoSA++ 发布代码的严格硬件/因果/测量边界

固定 artifact [entry.py L58–70](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/implementation/src/folded/python/sglang/srt/layers/attention/dsa/dosa_plus/entry.py#L58-L70) 硬检查 capability==(10,0)，H32/64、D128、K2048；[build.py L72–85](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/implementation/src/folded/python/sglang/srt/layers/attention/dsa/dosa_plus/build.py#L72-L85) 仅构建 sm_100a；[scan_v7.cu L575–591](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/implementation/src/folded/python/sglang/kernels/jit/csrc/attention/dosa_plus_scan/scan_v7.cu#L575-L591) 使用 tcgen05 / SM100 UMMA。包括 SM100 TMA/TMEM；不是删除 arch check 就能跑。固定提交未找到可确认源码授权，独立实现。

[quality_bench/selectors.py L99–129](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/quality_bench/selectors.py#L99-L129) 先按 signed query weights 正值比例对 query 稳定排序分组，组内未必在原时间上相邻；然后共同可见前缀候选 union，重新给每行重评分。当前 Qwen4 等正权无这种分桶价值。例 K=1：早行 r0 的两个合法过去块 A/B 真分1/2，但本行只报 A，晚行 r3(X) 报 B，则 r0 最终选择 B；换后缀 r3(Y) 只报 A 时，r0 就选择 A。两次都没读未来 K/V，仍可能改变同前缀状态。真实 [bounded_common_pages_v4.cuh L269–307](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/implementation/src/folded/python/sglang/kernels/jit/csrc/attention/dosa_plus_scan/bounded_common_pages_v4.cuh#L269-L307) 对共同区间各 query bits OR；[selectors.py L83–88](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/quality_bench/selectors.py#L83-L88) probe/cutoff 位置依赖 chunk 全部 key 数，只做 past-only union 也不自动满足 prefix parity。以上为源码分析与逻辑反例，未在本机实测；不是声称原论文读非法未来 K/V。

[公开 serving worker](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/serving_bench/worker/dosapp_worker.py#L1) 明确复现为单请求 prefill，decode 走原 serving backend；[quality_bench/README L15](https://github.com/llm-sys/dosapp-artifact/blob/48494e3a8e658eeb6ced1e7fc8fb2d5f9a15fc18/quality_bench/README.md#L15) RULER 检索口径是原生轨迹 first question word，并没有证明所有层的生成状态都一样。在本机用 A|u、A|v 共享前缀、切块/逐 token、候选 reject 再续、cache 冷/恢复进行逐位回归才有资格合流。Exact 路线每行保留原本的入选资格，或者全域原分数+严格证明补足；物理读共享不等于逻辑改写。
