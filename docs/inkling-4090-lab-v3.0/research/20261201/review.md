# 三份新文档与补读材料的核实（v3.0.46）

2026-12-01。对象：提交 `81dd605` 的三份文档（引擎评估 `docs/Inkling_4090_Engine_Optimization_Assessment_20261201.md`、GR8 计划 `docs/Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md`、KV 计划 `docs/Inkling_4090_KV_Independent_Exploration_Plan_20261130.md`），以及 v3.0.43 留下的未读材料。本轮没有 GPU 实验，全部为阅读与代码核对。

## 1. 阅读范围（先说明没读什么）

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
| NOOA、AKV、CLM | 后缀复用是近似；AKV 的状态依赖历史（同 token 不等于同 cache）；NOOA 省 4–15% prefill（Qwen3.6-27B @32K，不是延迟）；AKV 删推理内容降 SWE 41 → 34.5 / 36.5；CLM 的 7.8% 复用里 5.3 点来自剥掉推理，35% 是估算 FLOPs | 只做 KVX-00 / KVX-01（精确追加）；SCR、KV Drop、编辑复用保持 NOT_RUN，需要任务质量对照 |
| SideQuest | LoRA 训 215 条轨迹，+83.9% 吞吐是 H100 合批 | 单用户不适用，不采用 |
| LoomKV | 无损 BF16 0.71、FP8 0.85–0.87；pool 模式不与 FA3 逐位一致，容量够时没有收益 | KV8 下没有容量需求；DEFERRED，仅 CPU 编码试算可做 |
| CompilerKV | 有损、仅 prefill、512 token 预算；RULER-128K 73 对 79；关闭 radix / chunk / CUDA graph | 不采用 |
| PocketRL | 要 BF16 可训权重，7B 峰值 22.5 GiB（5090） | 17.6 GB NVFP4 MoE 不适用；不采用 |
| SpecZip | PCA + 反向注水压缩**训练用**隐状态 16×，接受率 99–101%；训练与服务不匹配来自被丢弃的方向 | 只在重训草稿时有用，DEFERRED |
| GR8 | #684 只跳过 `WIN` 之前的整块草稿 commit，测试只到 P = 3072 + 32；#692 / #693 默认关且 KL 8e-4…1.7e-3（不逐位等于 main）；FP8 MMA 是 sm_120a / 121a，sm_89 没有；性能数字在 5090 上 | 唯一可直接借用的是 G8-01（T62）；其余 G8 DEFERRED，见 §5 |
| pi-adapted | r32 LoRA 的 96 个注意力张量；TB 2.1 一小时 avg@3 44.2 → 56.9（+12.7 ± 6.4），四小时 +3.0 ± 4.7 不显著，另一配置 −2.3；作者写“时间不限时不更强”；vLLM LoRA、effort high、T = 1.0，**GGUF 未重评** | T60 的第一个行为候选，另开身份，不改默认模型 |
| pi-context | 默认 observe；balanced 三对里 Q 段 fresh 输入 −0.645、热缓存 −0.017、长段 +0.195（更差） | 用引擎的 prefill 增量计量，不用 cacheRead（它会超过输入） |

## 4. 对三份文档的代码核对

- **G8-01 的读窗属实**：reader 窗口长 W + B − 1，`L = min(pos + nblk, capacity)`，`lo = max(0, L − window + t)`；`store_ctx` 在每个 prefill 块都执行，**`speculative: false` 时也执行**；每个请求都 reset。草稿环 = `max(W + B, tmax)` = 2056 行；末块 2048 行时 P = 204800 的 100 块里有 99 块可跳过。五个导入缓冲合计 176.3 MiB，与文档一致。
- **没有验证**：文档里 KV 计划除 16.5 KiB / token 外的字节表、selector / head 的占比、G8 性能数字。
- **文档指出的问题属实**：我删除了 scratch 目录，`b50ac2d5…` 二进制与 T59-A / T50 的原始 HTTP 记录都不在了。07 里保留哈希和结论，`tools/t59/` 归档了两个重放脚本；T59-B 验证时在 fork main 上重建候选作为新的可复现身份。
- KVX-01 的前提（每个请求 reset Session、跨轮重算前缀）与代码相符；收益大小未知，先做 KVX-00 记账。

## 5. GR8 / KV 条目的处置

| 条目 | 状态 | 理由或门 |
|---|---|---|
| G8-01 | T62，NOT_RUN | 首个候选；CPU 读窗 oracle + 默认关的开关；T53 显示 DFlash2 长 prefill 关键路径占比 ≥ 3% 才写 kernel 侧 |
| G8-02 / 03 / 04 / 08（草稿驻留与 head） | DEFERRED | 受 T57（head 占比 < 5% 停）约束 |
| G8-05 / 06、K13 / K22 | DEFERRED | 看 T53 的 prefill 分解；整层 BF16 双缓冲 3.8 GiB 超出 200K 余量 |
| G8-07（EXLR8 权重） | DEFERRED | 没有容量用途；单矩阵 oracle 也只在需要时做；两张 bit225 卡的 KL 不同（.0413 / .0366） |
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
