# 三份新文档与补读材料的核实（v3.0.46）

2026-12-01。对象：提交 `81dd605` 的三份文档（引擎评估 `docs/Inkling_4090_Engine_Optimization_Assessment_20261201.md`、GR8 计划 `docs/Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md`、KV 计划 `docs/Inkling_4090_KV_Independent_Exploration_Plan_20261130.md`），以及 v3.0.43 留下的未读材料。本轮没有 GPU 实验，全部为阅读与代码核对。

## 1. 阅读范围（先说明没读什么）

（v3.0.48 补读了下表之外的大部分“未读”，见 §8。）

| 材料 | 谁读 | 范围 |
|---|---|---|
| 三份新文档 | 主代理 | 读到文末 |
| KV Replay 2611.19446、NOOA 2611.34147、AKV 2610.28577、CLM 2609.37725、SideQuest 2602.22603、PocketRL 2611.37942、LoomKV 2611.32954、CompilerKV 2602.08686、SpecZip 2611.35534 | 主代理 | 正文与附录的文字；**图与参考文献未读** |
| gr8 文档与 PR #615 / #640 / #682 / #684 / #692 / #693 / #695、EXLR8 模型卡、pi-context README、pi-adapted 三张模型卡 | 主代理 | 描述与评论读完；**gr8 源码未读，性能数字未复现** |
| CDB 2608.09444、Ouro Handoff 2610.34639、LoopFold 2610.35556、AntiDoom、OnlineQAT 2610.09346 | 子代理 | 读到文末（图、参考文献未读）；主代理抽查了 §2 标注的数字 |
| HF #21 / #45 / #64 / #71 / #72、Strata #7092 / #7084 / #7143 / #7034、Prime v1.1 发布材料、官方模型卡、effort 页 | 子代理 | 读到文末；主代理抽查 #64、#7084、Prime |

**待验证（没人读过）**：上述论文的图；gr8 源码；Handoff 的 GitHub 代码、AntiDoom 代码；Loop-SGLang、vllm-rlt；CDB / Handoff 引用的 KV 论文 2605.07721、2607.15456、2610.02383、2609.29812、2610.10381；EXLR8 权重与 pi-adapted 权重（未下载、未加载）。v3.0.43 说“未读”的条目至此补完，其结论以本页为准。

## 2. 抽查结果（原文对照，一致）

- CDB 附录 E：Ouro-1.4B 三种 KV 布局为 78.09% / 0.23%（single-slot）/ **72.40%（first-then-shared，384 对 768 KiB / token）**；Huginn 30.93% / 32.52% / 32.83%。STRATEGY 原来漏掉了 first-then-shared 这一行，它正是 R4 的臂 C 的形状。
- Ouro Handoff：非末位复用首遍 K 的保留率 ρ_K = 0.72 / 0.54（1.4B / 2.6B），复用 V 为 0.01 / −0.62；K 与 V 一起冻结保留 0.35 / −0.06（此行由子代理读取，未二次抽查）。
- Prime v1.1：易循环子集 t = 0.6 为 22.7% → 9.1%，差的区间 [−27.3, 0.0]；t = 1.0 为 15.9% → 0.0%，[−27.3, −6.8]。**合并的 19.3% → 4.5% 主要靠 t = 1.0**，t = 0.6 单独不显著。
- HF #64：t = 0 有效调用 Basalt 50/50、squid 精确模式 10/50、vLLM 35（fp8 KV）/ 25（bf16 KV）；引擎与权重身份不同（Basalt 是 q8 重打包，vLLM 镜像没有 5090 的内核），不能归因于 KV 精度。另有：低 effort 让更多调用写成正文。
- Strata #7084：132 个请求里 46 个 `finish_reason = "length"`，但都只有 336–981 token 且带一个已被客户端执行的工具调用；只改 system prompt 的日期行，贪心轨迹就变（同一机器 14 / 131 轮不同）。
- AntiDoom：Qwen3.5-4B 贪心循环率 22.9% → 1.0%；方法没有做 rollout 验证。

## 3. 读到的结论如何改变计划

| 材料 | 主要事实 | 对计划的影响 |
|---|---|---|
| KV Replay | 406M、1 颗种子；同拓扑训练 s=3 为 18.71（全量 18.96），**推理时才压缩** s=2 14.48、s=3 11.66；GSM8K 仅 0.5–2.4% | R4 / T61：未训练过的跨遍 KV 共享先验很低；要做就得训练与推理同拓扑 |
| Handoff、CDB | 见 §2 | R4 臂 C 之外加一个**消融：只复用首遍 K，V 按遍算**；臂 C 的先验下调 |
| NOOA、AKV、CLM | 后缀复用是近似；AKV 的状态依赖历史（同 token 不等于同 cache）；NOOA 省 1.0–15.1% prefill（6 个柱，DeepSWE 1.0–4.3%，OfficeQA 12.6–15.1%；Qwen3.6-27B @32K，不是延迟，图读数，v3.0.48 更正）；AKV 删推理内容降 SWE 41 → 34.5 / 36.5；CLM 的 7.8% 复用里 5.3 点来自剥掉推理，35% 是估算 FLOPs | 只做 KVX-00 / KVX-01（精确追加）；SCR、KV Drop、编辑复用保持 NOT_RUN，需要任务质量对照 |
| SideQuest | LoRA 训 215 条轨迹，+83.9% 吞吐是 H100 合批 | 单用户不适用，不采用 |
| LoomKV | 无损 BF16 0.71、FP8 0.85–0.87；pool 模式不与 FA3 逐位一致，容量够时没有收益 | KV8 下没有容量需求；DEFERRED，仅 CPU 编码试算可做 |
| CompilerKV | 有损、仅 prefill、512 token 预算；RULER-128K 73 对 79；关闭 radix / chunk / CUDA graph | 不采用 |
| PocketRL | 要 BF16 可训权重，7B 峰值 22.5 GiB（5090） | 17.6 GB NVFP4 MoE 不适用；不采用 |
| SpecZip | PCA + 反向注水压缩**训练用**隐状态 16×，接受长度比 98.96–101.46%；训练与服务不匹配来自被丢弃的方向 | 只在重训草稿时有用，DEFERRED |
| GR8 | #684 只跳过 `WIN` 之前的整块草稿 commit，测试只到 P = 3072 + 32；#692 / #693 默认关且 KL 8e-4…1.7e-3（不逐位等于 main）；sm_120 专有的是 MXFP8 `block_scale`，普通 e4m3 MMA 在 gr8 里门控为 `>= 890`（v3.0.48 更正，原写“sm_89 没有 FP8 MMA”过宽）；性能数字在 5090 上 | 唯一可直接借用的是 G8-01（T62）；其余 G8 DEFERRED，见 §5 |
| pi-adapted | r32 LoRA 的 96 个注意力张量；TB 2.1 一小时 avg@3 44.2 → 56.9（+12.7 ± 6.4），四小时 +3.0 ± 4.7 不显著，另一配置 −2.3；作者写“时间不限时不更强”；vLLM LoRA、effort high、T = 1.0，**GGUF 未重评** | T60 的第一个行为候选，另开身份，不改默认模型 |
| pi-context | 默认 observe；balanced 三对里 Q 段 fresh 输入 −0.645、热缓存 −0.017、长段 +0.195（更差） | 用引擎的 prefill 增量计量，不用 cacheRead（它会超过输入） |

## 4. 对三份文档的代码核对

- **G8-01 的读窗属实**：reader 窗口长 W + B − 1，`L = min(pos + nblk, capacity)`，`lo = max(0, L − window + t)`；`store_ctx` 在每个 prefill 块都执行，**`speculative: false` 时也执行**；每个请求都 reset。草稿环 = `max(W + B, tmax)` = 2056 行；末块 2048 行时 P = 204800 的 100 块里有 99 块可跳过。五个导入缓冲合计 176.3 MiB，与文档一致。
- **没有验证**：文档里 KV 计划除 16.5 KiB / token 外的字节表、selector / head 的占比、G8 性能数字。
- **文档指出的问题属实**：我删除了 scratch 目录，`b50ac2d5…` 二进制与 T59-A / T50 的原始 HTTP 记录都不在了。07 里保留哈希和结论，`tools/t59/` 归档了两个重放脚本；T59-B 验证时在 fork main 上重建候选作为新的可复现身份。
- KVX-01 的前提（每个请求 reset Session、跨轮重算前缀）与代码相符；收益大小未知，先做 KVX-00 记账。

<a id="gr8-kv-disposition"></a>

## 5. GR8 / KV 条目的处置

| 条目 | 状态 | 理由或门 |
|---|---|---|
| G8-01 | T62，**NO_BENEFIT（时间，v3.0.54）** | T53 实测导入占 DFlash2 预填 ≤ 0.65%（门 3%）。显存未测；CPU oracle 留作夹具 |
| G8-02（导入临时缓冲） | DEFERRED | 2,048→512 行的五个缓冲理论节省 132.23 MiB（v3.0.56 由 fork 源码形状与 A5 `config.json` 逐项复算，一致）。重开须有具体负载的容量缺口，核实际峰值、分片开销和正确性。 |
| G8-03（草稿 body/selector 量化） | GPU DEFERRED | 先离线核资产、提案链和质量，按净驻留及每个交付 token 的成本决定是否上卡。 |
| G8-04（head 筛选） | **时间方向停止（v3.0.54）** | 随 T57：草稿 head 占一轮 kernel 时间 3.30%（1K）/ 3.80%（32K），< 5%。容量与质量理由另算 |
| G8-08（短名单选择或冷启动缓存） | DEFERRED | 在固定候选的离线回放或启动时间归因各自有信号时评估相应机制。 |
| G8-05（缓冲生命周期与专家 tile） | DEFERRED | 随 K13/K22。看 T53 的专家负载、内存峰值及可覆盖的 prefill 热点。整层 BF16 双缓冲约 3.8 GiB，超过历史 200K 余量。一个现成小例（v3.0.56）：`attn_work` 按 `capacity/64` 片分配（200K 为 38.28 MiB），默认 `decode_mt` 路径最多用 32 片（8 行 verify 3.05 MiB），其余只服务 legacy decode 与 `ASTRAL_ATTN_SPLIT_PREFILL`；约 35 MiB，候选，不排期 |
| G8-06（attention 变体） | DEFERRED | 随 K18/K20/K22/K23。T53 选中相应 attention 形状后才做同语义、同形状的数值和性能对照。 |
| G8-07（EXLR8 权重） | DEFERRED | 重开需要明确的容量用途（如释放的显存可容纳目标上下文或草稿），或 [T53](../../docs/07_tasks.md#t53-attribution) 实测表明关键路径上的专家权重流量有可节省空间。先做单矩阵 oracle，对照同 shape 的本地量化路径，计入解码、scale 及布局转换的耗时，再决定是否继续。两张 bit225 卡的 KL 分别为 .0413 / .0366 |
| KVX-00 | 并入 T60 | 只记账，不改行为 |
| KVX-01 | NOT_RUN | KVX-00 给出可复用前缀与可移除墙钟占比后再排 |
| KVX-02 / 03 / 04 | 后置 | 依赖 KVX-01 |
| KVX-05 / 06 / 08 / 09 | DEFERRED | 近似或需要容量理由；KVX-05 的范围沿用 T29（暂缓） |
| KVX-07（T61） | DEFERRED | 门不变（整轮 ≥ 3%，固定词位下有信号） |

## 6. 观测与评分上的补充（写入 T59 / T60）

1. 冻结 system prompt 里的日期行；显式设置 temperature（不依赖服务默认，#7084 的 Strata 0.2.22 默认改成 1.0）。
2. 不信 `finish_reason`：以工具调用是否真的被执行、产物是否正确为准。
3. 循环检测除逐 token 复读外，加 100–500 token 的长周期；AntiDoom 的检测器与 T46 gencheck 不可比。
4. 报告实际生效的草稿配置（#7034 的 `drafting: auto` 曾被静默关闭）；同时报 plain，防止长上下文下草稿比 plain 慢。
5. 评分维度加破坏性操作未确认、虚报完成（官方模型卡把它们列为已知失败）。
6. wrap-up 类补救不能重置思考预算。

## 7. 本轮更正

| 位置 | 原写法 | 更正 |
|---|---|---|
| STRATEGY §6 跨遍 KV 行 | 只有 single-slot 对比 | 补 first-then-shared；KV Replay 的同拓扑训练要求 |
| STRATEGY §6 行为训练 | Prime 合并降幅 | 写明 t = 0.6 区间触 0、发布门未全过、思考上限 4096 / 16000 / 32000 不统一 |
| STRATEGY §6 量化训练（OnlineQAT） | 未写限定 | 1.7B dense、8 GPU；作者不主张因果与计算效率；W3 增益主要来自 GPQA-D，W2 只 +0.44 |
| STRATEGY §6 LoopFold | 未写对比口径 | 没有 GPU·h 对比；1.20 ZFLOPs 处 vanilla 更好（53.69 对 53.24），KV 5–7 倍 |
| 质量补充方案 L112、L574 | #21 的 KV / 草稿排除；Prime 合并行 | 已改写为受限表述（只在 60 工具重放里 8/48 对 12/48；分温度） |
| gpt_v3042_check.md | “未读，待验证” | 末尾加补读说明，原文不改 |
| v3.0.44 记录 | `b50ac2d5…` 二进制 | 二进制与原始 HTTP 记录已不在（scratch 清理时删掉），见 §4 |

过程说明：派发第三个子代理被权限判定拒绝，没有绕过，其余材料由主代理读完。v3.0.43 / 44 收尾时我有未读材料还在等 M1，这是我的安排错误。

## 8. v3.0.48 补读（代码、5 篇 KV 论文、推理引擎、图）

### 8.1 阅读范围与仍未读

- 代码（子代理，分段静态读，未运行）：gr8 @ `8a6c3df7` 的 DFlash2 跳过 / 导入、注意力 MMA、MXFP8 / tr3 MoE、提交逻辑；cql-handoff 与 antidoom 的核心文件；fork 的 `dflash2.rs` 全文与 `inkling.rs` 的 prefill / reset 段。主代理核对了下文加粗的行（`ink2_native.cuh:533`、`ink2_step.cuh:1718`、`ink2_dflash2.cuh:2845`、`ink2_attn_tc_fast.cuh:629`、fork `inkling.rs:835`、`reset`）。
- 论文（子代理，正文与附录到末尾）：2605.07721（MELT）、2607.15456（LLA）、2610.02383（LPT）、2609.29812（FlashLoop）、2610.10381（ResidualQuant）。参考文献未读；ResidualQuant 主结果表在抓取的文本里缺失，只有正文引用值。
- 推理引擎（子代理，文档 + 部分源码）：Loop-SGLang（与 CDB 仓库除 README、Dockerfile 外相同）、vllm-rlt。
- 图（v3.0.50 更正，原文写成“逐张看”过宽）：主代理实际看过 CDB 的 gate、深度 / 长度分布、服务率 ×3、解码延迟 ×2、cb_cdb 吞吐、coda 消融；NOOA 9 / 30 张（suffix_prefill、suffix_reward、compression、adoption、Kimi 与一张 DeepSeek 得分）；FlashLoop 的超参、上下文、组件消融、pareto；ResidualQuant 的吞吐、容量、残差；LoopFold 3 张；LoomKV、SpecZip、PocketRL、LPT、LLA、AntiDoom 的部分；HF #72 一张。**没有看过**：KV Replay 全部图，LoomKV / SpecZip / PocketRL / LPT / FlashLoop / LLA 的其余图，MELT 的 PNG，CDB 的 x1 / x2 / ouro26，ResidualQuant 其余图，Handoff 与 OnlineQAT 的图，gh#7143 的图，NOOA 其余 21 张。曲线值为目测，不作定量依据。待验证。
- 8.2 的论文数字由子代理读出，主代理**没有抽查**（只看过 ResidualQuant 与 FlashLoop 的图）；LoopFold 的 53.24 没有对到表内位置。8.3、8.4 的源码位置只核对加粗的行。
- **仍未读**：所有论文的参考文献；NOOA 的其余 20 张分模型图；MELT 与 LPT 的 PNG；gr8 大文件里上述行段以外的部分；cql 的论文与 RESULTS / DESIGN；antidoom 的 client / config；vllm-rlt 的 scheduler 与 KV manager。它们不影响下面的结论。

### 8.2 五篇 KV 论文

| 论文 | 要点 | 与本项目 |
|---|---|---|
| MELT | 需重训（Ouro-1.4B/2.6B 的 720 H100·h 主训练）；**batch-1 解码更慢（8.5 对 13.5 tok/s）**，收益在 prefill 与显存；未训练的首遍 / 末遍共享（含保留 prompt KV）在 AIME、MATH-500 的 32K 生成上全部 **0.0** | 不采用；给 R4 / T61 又一条负证据 |
| LLA | 冻结教师、训练 codec；末遍复用 0.000；4× 0.800 与表 8 的 0.590 口径不同；SVD 免训练只有 Huginn（32×，KL 0.010，teacher-forced） | 不采用；收益是容量，延迟变慢（74.1 对 63.6 ms / token） |
| LPT | 从头预训练（150M–1B），只有首遍写全长 KV，batch-1 每步慢 8–12% | 不适用 |
| FlashLoop | 免训练、有损：token 稀疏 + 注意力列稀疏 + INT4 残差；Ouro-1.4B 8K 的消融里**只做 token 稀疏会让 decode 从约 71 变成约 158 ms / token（目测）**，要叠加 INT4 才降到约 45；MATH-500 59.0 → 55.6（2.6B-Thinking） | 不采用；“免训练、报告延迟”的唯一一类，但有损，且我们的 KV8 已压到 1 B / 元素 |
| ResidualQuant | 免改权重、离线校准、有损：末遍 INT4 锚 + 其余遍 INT2 残差；12 项均值 62.30 对 62.58；L40S（sm_89，与 4090 同代）16K batch-1 约 21 → 40 tok/s（目测），收益随长度增大 | **唯一值得保留的候选**：门 = T53 给出的全局层 KV 读取占解码时间的比例；core 部分 12 KiB / token，INT2/4 理论余量约 2.6×，只有 3 遍，无 Inkling 数据；末遍锚要求 prefill 先留全部 KV，有损、逐 token 合同不适用（N2）；DEFERRED |

与 CDB 的关系：单槽三个来源一致（≈ 0）；first-then-shared 72.40% 没有被复现或否定（MELT / LLA 测的是单槽）；MELT 保留 prompt KV 时长生成仍为 0，说明**短任务得分不能证明长生成可用**，所以 R4 若做，验收必须含长生成。

### 8.3 推理引擎

- Loop-SGLang / CDB：不支持 Inkling，没有投机；早退后把未算遍的槽别名到最后一次的结果（`page_size=1`），抢占重算不重放早退深度。
- vllm-rlt 支持 Inkling-2-Mini，但只支持 SM10x，投机只有贪心 + 自投机（K = 2，draft 1 遍 / target 3 遍），不支持逐 token 早退；没有 Inkling 的吞吐、接受率或质量数字。可对照的正确性细节：draft 与 target 的 coda 共用边界状态，必须先写 target 再算 draft（`speculative.py:8–12`）。

### 8.4 gr8 源码：对 T62 的影响

- gr8 的整块跳过条件是 `prompt_end − step_lim ≥ WIN`（**`ink2_native.cuh:533`**），**比我们的规则保守 1 行**：P = 204800 时跳 98 块，我们跳 99 块。两者都不漏行。块内裁剪只在单 slot 且 M > WIN 时发生（**`ink2_dflash2.cuh:2845`**）；tail guard 只决定快照切块，不参与判断。
- **`Session::reset` 不清草稿环**（fork 已核对），漏导入读到的是上个请求的旧行，不是零：T62 的 GPU 验证必须在“先跑别的长请求再跑本请求”的脏环下做。
- 预填块可能被减半（fork `inkling.rs:835–837`），P 要取绝对位置，不能写死 2048 对齐。oracle 因此补了脏环、增量预填、奇数块长三类（72 组；“过度跳过”负控一次多跳 W + 2048 行，**粗**，不能证明一行之差可被抓到；v3.0.50 另加逐行块的严格负控：多跳 1 行通过、多跳 2 行 9 / 9 失败，并进入单测）。
- 可借鉴的检查：DRAFT 步的位置连续性 / 首行等于待验位置 / 不得从未提交行起草，可作 debug 断言；`ref/dflash2_ref.py` 是 fp32 numpy 参考，可区分 kernel 误差与量化误差。
- prefill 内存（5.06 → 0.27 MiB / 行）的归因没有证实：能看到的是逐 visit 缓冲改为共享加部分合并，属推断。`red.global.add.f32` 的累加顺序不定，不能用于逐位合同。

### 8.5 cql-handoff 与 antidoom

- cql-handoff 不改不能跑 Inkling（加载器写死 Ouro，R = 4，SDPA 接口）。可借口径：首遍逐位断言、匹配大小的对照、只冻结掩码位置而非整段。
- antidoom 检测器：解码文本字符级、任意位置、周期 ≤ 1024 字符、≥ 4 次、≥ 60 字符（因采样实际下限约 64），不要求尾部；gencheck 是 token 级、只看尾部、周期 ≤ 64 token。两者不能合并成一个数；T46 若加 antidoom 判据只作附加列。仓库里没有训练后循环率验证（AntiDoom 图里 LFM2.5 的改善在 t = 0 最大，到 t = 1 基线自己就降到约 1.5–2%）。
- 训练只取前缀最后位置的 logits，chosen 是按概率升序取的至多 20 个 token，说明它优化的是分布，不是真实替代轨迹（与我们补充方案的 rollout 要求不同，记为限制）。
