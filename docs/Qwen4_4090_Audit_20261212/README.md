# 单 RTX 4090 上的 Qwen4 推理引擎审核与实验决策

2026-12-12 · 面向自有 Astral 分支的维护者 · 单卡、单活跃会话、文本与工具、目标输入至 204,800 token

> **版本范围**　本次实机复核截止于 HX8。提交前同步的 [Lab v3.0.355 变更记录](https://github.com/lkyprogramer/CodexGame/blob/9351c4da85d3fbde9c6ed629f18261c1e1308030/docs/inkling-4090-lab-v3.0/CHANGELOG.md) 已记录 HX9、HX10 和 HX11 的进展。后续实验请先核对 [执行台账](../inkling-4090-lab-v3.0/docs/07_tasks.md) 中的部署配置和判据。本文的计时、复算和建议仍对应各节标明的版本。

## 先做什么

**保留 Astral 和 H-S 作为性能对照。先把真实任务质量测准，再集中做采样、增量历史和投机三条路径。** 在当前硬件上，200K 冷输入、长思考、反复改写分别受不同成本支配。一个全局“最快档”会掩盖退化。建议交付时保留每档的质量与延迟曲线，默认档用用户任务决定。

**当前最有用的实机数值**来自 [HX8](hx8.json)。在同一份长文档、贪心、关闭思考的条件下，候选版本把 204,288 token 新会话的首个完整工具调用做到了约 18.61 s。追加同一历史时约 47 ms 起显，尾部改写约 1.13 s 起显。两个追加样本都在预算用完时截断。仅有两轮，不能据此承诺稳定时延或任务通过率。

| 先后 | 建议投入 | 判断依据 | 先做哪项对照 |
|---|---|---|---|
| 1 | 修验收口径、工具参数解析，建立目标二进制的任务基线 | 本次负例中，32 条无工具且截断的等价响应仍过 HX6。原 Rust 函数接受缺失参数闭合的调用。Java NLL 对 R0 增加 2.34% | 零 GPU 负例和工具执行判定，随后同任务配对 R0 与 H-S。关键任务若出现可复现的退化，先定位资产或算术路径 |
| 2 | 长会话按自然边界保留可恢复状态 | 32K 单次填入后每次只加 256 到 200K，现有位置函数最后一个 host 点仍为 24,576。相同终长一次填入为 196,608 | 先统计真实对话中这类改写的频率，再验证增长型历史的重算量、状态与答案 |
| 3 | 单独优化 `xhigh` 采样路径，并在 G4 筛选 Swift | HTTP 温度采样走 CPU，当前忽略 `top_k`，默认贪心的 HX 不能回答长思考问题。Swift 的主要可测价值是减少达到正确结果所需的 token | 做同引擎、同预算的 Base/Swift 配对，分开计算少生成、每步耗时、任务通过率的贡献 |
| 4 | 复核 HX7 尾窗和 HX8 跨段预取的稳态收益，再按输出预算评估草稿 | 29 的 HX8 两对 200K 冷首输出平均 20.06→18.55 s，第二对仅省 0.35 s。热工具追加 47 ms 起显，约 1.32 s 停止，两轮都截断 | 不同文件、同一二进制交错 A/A 与 A/B，记录到首个完整调用和正确终态的时间 |
| 5 | 长上下文 plain 独立测分段 top-k，prefill 试 QSA 共享读取，decode 试 IQ3_S 解码表 | P14 组合在 200K plain 快 5.2%，未过投机门。旧 128K 两层已测到相邻选块 60%–76% 重合 | 分开改一个变量，要求在目标路径的整请求有收益。维持原有负结果 |
| 6 | FITQ 用作 Blackwell 外部对照，Loop 保留短输入能力实验 | FITQ 配方锁定 Blackwell，部分新优化依赖 SM90+。Loop v2.2 未证明抵消额外计算 | 对照改变后续决策才继续。暂不移植完整 TensorFold、不训练大模型、不扩大到多用户服务 |

**三组数据的口径不同**。17.486 s 是 P12 的无草稿 CLI 预填充。53 ms 是 HX6 已重发同一长段后，工具结果追加到首个有效输出的时间。Swift 报告的 54.2% 是 Terminal-Bench 2.1 思考 token 的中位降幅。三者不能相乘、互换，或拼成一个 4090 加速比。

阅读路径　[现场与基线](#baseline) · [验收与代码问题](#findings) · [架构与优化](#architecture) · [Swift](#swift) · [FITQ](#fitq) · [论文及旧方案](#literature) · [质量和性能实验](#experiments) · [20 小时 G4](#g4) · [复算与缺口](#evidence)

<a id="baseline"></a>
## 1. 实机、代码与台账的交点

### 1.1 审核边界

- 本地 [实验包](../inkling-4090-lab-v3.0/README.md) 的审计快照为 `4090-report@b654ee755fa9cd8a5483810fc5826086ef98acf9`。[07 执行台账](../inkling-4090-lab-v3.0/docs/07_tasks.md) 是任务状态真源，[CHANGELOG](../inkling-4090-lab-v3.0/CHANGELOG.md) 到 v3.0.347。README 顶部仍写 3.0.290，早期说明以 Inkling 和 main 为主。当前实验落在 Qwen4 和 `q4-m0`。
- [引擎](../../../inkling-4090-engine/crates/model/src/qwen4/) 本地审计版本 `2403ce4d1efa0d4fca18f9cfc7b5c1a7c5c988a4`。29 上 `~/inkling-lab-v3/src/q4m0` 最初同版，另有未跟踪的 Cargo.lock。检查期间独立任务切到 `f8e09bf11c57a9e6d10417c2001fc186e759c454` 并完成 HX7。引擎源码行号默认指本地版本。实测与远端开发分开记账，另审阅了 [远端 v3.0.351](https://github.com/lkyprogramer/CodexGame/commit/076b2192a3f28c1e6244b44f373cd932464ab9b6) 与对应的 REUSE_CK v5 实现，详见第 1.5 节。29 的 `src/astral@2231cb1` 是另一棵树。
- 现场通过 `jssh 29` 的等价入口 `ssh -J jump 29` 只读检查。初次快照为北京时间 09:26，GPU 使用 1 MiB、利用率 0%，`openclaw-qwen38-next.service` 为 inactive。随后观察到其他任务进行 HX7、PFG 与 HX8。现场计时证据截止 09:57:46，以 HX8 最终回执为界。台账中的“部署配置”指实验选定配方，实际生产流量、常驻服务及持续运行稳定性未验证。
- [全量研究语料](../../../inkling-4090-research-corpus/README.md) 下检出目录 68 个、论文目录 49 个。按当前瓶颈筛查源码、论文和旧计划，重点追踪影响决策的路径。并未逐行审完所有上游项目、所有历史实验或独立复现论文。本文是审核附件，不改变任务状态、门槛和发布包。
- **证据读法**　“现场”取自 29 现存文件与运行状态，“归档”取自原实验记录，“复算”由本机回放或原函数探针得到，“估计”有明确假设，“建议”需另行实验。全程没有启动 GPU 任务、切服务、写远端、下载整份权重或新建 Colab 会话。

### 1.2 资源决定了优化边界

| 资源 | 现场状态 | 对决策的影响 |
|---|---|---|
| 29 GPU | RTX 4090，24,564 MiB，SM89，功耗上限 450 W，驱动 610.57.04，现场最大链路 Gen3 ×16，用户态 nvcc 12.8.93 | 所有上线性能在此卡复测。Gen3 ×16 理论单向约 15.75 GB/s，不能用 Blackwell 的 PDL、FP4、PCIe 带宽或其他设备的速度预算热专家换入 |
| 29 主机 | Xeon Silver 4216，16 核 32 线程，单 NUMA，62 GiB RAM，初查可用 57 GiB，NVMe 文件系统可用 171 GiB | host PLE、文件映射、页锁定快照、分词、CPU 采样会竞争内存或带宽。记录 major faults、RSS、锁页和 H2D/D2H 时间。磁盘只够少数大资产并存 |
| 29 软件 | `venv-q4` 见 torch 2.15.0+cpu，元数据同时列 Transformers 5.26.0.dev0 和 5.24.1。`venv-train` 为 torch 2.14.1+cu130、Triton 3.8.0、Transformers 5.24.1。llama.cpp 检出 `532d6742` | 评测要记实际导入模块路径和版本。同名包元数据不证明运行时导入哪一份。nsys 可见，NCU 性能计数器受限，历史 [ncu9](../inkling-4090-lab-v3.0/tools/q4/q4_ncu9.sh) 走单独权限路径，后续先用已有回执、CUDA events 和 nsys |
| 本机 | M1 Pro，32 GiB，macOS 26.7.2，Rust 1.93.1，Colab CLI 0.8.1 | 跑脚本、冻结样本、协议及 CPU 回放。40 GB 级 FITQ 文件与 32 GiB 统一内存并不构成可与 4090 等价的常驻测试 |
| 模型 | 29 上 RadixArk NVFP4@7d83fac 目录约 44 GiB，ISTA@44ffdcf 保留 IQ3_S 第一片约 16 GiB，DFlash2@cb9d9b2 约 754 MiB，官方 BF16 目录约 28 MiB | 现有 H-S 路径具备所需资产。BF16 目录只有小文件，做老师对照需另备真实权重。已存在的 NInfer、DMTP 与 Inkling 资产不能视作当前后端的质量证据 |

现场二进制 `astral-q4-2403ce4d` 与 `astral-q4-73b7a746` 的 SHA-256 前 16 位与 [HX6 STATUS](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/hux6_gate/STATUS) 匹配。完整观测指纹见 [sources.json](sources.json)。未对每份大权重重新通读哈希。

### 1.3 性能到底到了哪里

[P12 判定](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p12_gate/verdict.txt) 是 h18b 的 CLI 数值基线。每个输入长度 3 次预填充取中位数，plain 生成 64 token，预填充给出第一枚，随后 63 步。表中速率由原时延换算，跨长度是不同文档前缀，不能代替业务分布。

| 输入 token | plain prefill | 预填充 tok/s | plain ms/步 | plain tok/s |
|---:|---:|---:|---:|---:|
| 32,768 | 2.641 s | 12,407 | 5.194 | 192.5 |
| 131,072 | 10.913 s | 12,011 | 5.562 | 179.8 |
| 204,800 | 17.486 s | 11,712 | 5.868 | 170.4 |

- **投机耗时**　P12 长档两轮各用 82 次 verify 出 256 token，平均每轮交付 3.12 个，含纠正或额外 token。按 [G8 汇总公式](../inkling-4090-lab-v3.0/tools/q4/q4_p14_gate.sh) 从两轮总时间扣掉各轮 decode，推得每次带草稿预填充约 18.760 s，decode 0.921 s，约 278 tok/s。P14 的 h18 对照同法得到 18.773 s 和 0.900 s。两份回执的 CLI 配置差值都约为 1.27 s，不含 HTTP 和 host 检查点。该值由取整均值反推。[P12 脚本 51–61、82–91 行](../inkling-4090-lab-v3.0/tools/q4/q4_p12_gate.sh) 的 h18ad 另开 ARENA，plain 与 spec 的 [CLI 1387–1396、1514–1517 行](../../../inkling-4090-engine/crates/cli/src/main.rs) 末端取值、哈希和预热流程也不同。它不能单独计为 draft ingest 耗时。
- **容易漏掉的反转**。把 63 步均值外推到 255 步，P12 无草稿约 17.486 + 1.496 = 18.982 s，带草稿实测均值 19.681 s。短输出时即使投机 decode 更快，完整冷请求仍可能更慢。按 5.868 与约 3.60 ms/token 粗算，要用约 560 个输出摊掉原先 1.27 s 的差额。该估计只用于设计测点，未包含 HX7，也不适用于热续接、采样、不同提示或 `speculative:false` 但仍挂载草稿的进程。
- **显存余量**　P12 G6 带草稿结束余量 4,158.5 MiB，距原有 4,096 MiB 门只多 **62.5 MiB**。按另一采样器得全程最小 4,612 MiB。HX6/7/8 服务外部峰值 20,058 MiB，按同口径账面余量 4,506 MiB。几个数字来自不同阶段与采集方式，不能相互替代。P12 的 N200 打分峰值还达到 23,282 MiB，不能拿它当生成服务常驻量。[P12 STATUS](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p12_gate/STATUS)
- **距离性能上限还缺哪些测量**。[07 的 Q4-16](../inkling-4090-lab-v3.0/docs/07_tasks.md) 要求分档成本与 roofline。当前结果缺同版 8K、采样、工具完成时间、同卡可持续带宽及输出长度扫描，不能宣布接近物理极限。

### 1.4 HTTP 的改进和剩余误差

[HX5](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/hux5_gate/verdict.txt) 比较分段检查点，[HX6](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/hux6_gate/verdict.txt) 比较长段 token 缓存，[HX7 现场回执](hx7.json) 比较草稿尾窗。每门 A/B 各两轮，每轮两个长度、四类请求，固定 T17 文档，effort off、温度 0、上限 256。下表为 200K 档，两数中位即均值。各行有自己的对照，跨门不作因果推断。

| 变化与请求 | 首有效输出 A → B | 完整响应 A → B | 能支持的结论 |
|---|---:|---:|---|
| HX5 尾部改写 | 19,149 → 1,138 ms | 19,401 → 1,394 ms | 命中 196,608 位置，长文尾部的复用非常有价值 |
| HX6 工具结果追加 | 379 → 53 ms | 1,528 → 1,219 ms | 起显少 86%，总时长少约 20%。第二对两臂都为 length |
| HX6 追问 | 376 → 53 ms | 637 → 309 ms | 重发同一大段时避免重复分词。改动长段时缓存不命中 |
| HX7 该会话首个长请求 | 20,037 → 18,929 ms | 20,037 → 18,929 ms | 实际 204,288 输入，首个有效输出在此恰为完整工具调用。A/B 同为新二进制 |
| HX7 工具结果追加 | 46 → 46 ms | 1,327 → 1,321 ms | 长段已经热，尾窗对短追加没有明显效果。第二对仍截断 |
| HX7 改写 | 1,129 → 1,128 ms | 1,411 → 1,411 ms | 主要收益继续来自检查点 |

**现场增量**。北京时间 09:36:44，29 上 `hux7_gate` 完成，package `d5ddcd43`，F 为 `f8e09bf1`，[HX7 脚本 53–60 行](https://github.com/lkyprogramer/CodexGame/blob/d5ddcd43/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux7_gate.sh#L53-L60) 的 `binof` 对两臂都返回 F，STATUS 还打印的旧 F0 未参与。A/B 均带 REUSE、REUSE_CK=8192、TOK_CACHE，B 另开 DFEED_TAIL。HX1–5 PASS。按文件和完整请求 ID 再关联 worker 与客户记录，16 对的 worker 输出 token 序列哈希、内容、工具、reasoning、finish、usage 均相同。8 个首请求都给出预期的 lookup_record 与 chapter-index。32 条中有 4 条长度截断，均为第二轮两种长度的工具追加。回执保留了逐请求数据、原文件哈希和时间，未保留文档正文。

HX7 两对 200K 首输出分别为 20,543→18,910 和 19,530→18,947 ms。首对 A 的服务端预填充比第二对 A 慢约 1 秒。**有改善信号，不能把 5.5% 当稳定增益或 p95 保证。** 本次 `/tokenize` 在两臂只读缓存，首请求的 TTFB 都回到约 320 ms，修掉 HX6 测试对同段的预热。权重页缓存、CUDA 图和短请求均已预热，“冷”只描述这份会话历史。进程启动、读权重、首次长 shape、稳定态各需单列。此处承认新实验结果，不推断本地已合并或生产已切换。

### 1.5 PFG 归因与远端的新实现

[现场 PFG](pfg.json) 于 09:46:28 完成，使用 `19cdda43` 的[脚本](https://github.com/lkyprogramer/CodexGame/blob/19cdda43/docs/inkling-4090-lab-v3.0/tools/q4/q4_pfg_smoke.sh)和 HX7 同一 F。下列数字取 worker 的 `prefill_ms`，不含前端等待或 decode。原摘要以 `reuse=cold` 聚合，把 N 的两次尾部改写也算进来。此处按 `req` 分组。每一列都保留两次观测。

| 顺序 | 每次新历史的 prefill，ms | 尾部改写 prefill，ms | 解释 |
|---|---|---|---|
| D1 部署配方 | 21,767 / 18,513 | 794 / 809 | 首条比随后三条部署冷填约慢 3.27 s。单次异常，尚不能归因于频率、页缓存或首次 shape |
| N 关闭 REUSE_CK | 17,554 / 17,676 | 17,645 / 17,720 | 两次改写回退到 cold，首条有效输出约 18 s |
| P 意图卸掉 draft | 无 | 无 | `draftarg` 省略了两个互斥参数。[CLI 2760–2788 行](../../../inkling-4090-engine/crates/cli/src/main.rs) 要求显式 `--no-draft`。服务未启动，不能据此判断无草稿成本 |
| D2 空闲 120 s 后再跑部署配方 | 18,495 / 18,481 | 822 / 797 | 没复现 D1 首条的额外 3 s。首次慢的归因待随机化顺序复测 |

**约 0.87 s 是开关检查点的总效应，因果拆分还缺一组实验。** D2 与 N 两条首请求均值差 873 ms，改写节约约 16.87 s。每份冷文档只要平均发生约 `0.873/16.873 ≈ 0.052` 次这种命中，填充成本就在这组情景下打平。这个估算对业务有用，但不宜据它动态开关。标签不同使输入为 204,349 与 204,348，后续还出现不同的生成、追加和改写长度。D2 第一条首有效输出也早于整次完成 158 ms。判断默认值还需要采样修改深度、失败与取消、实际命中率、长文等待和非改写的频率。

`DFEED_TAIL` 的范围取决于下一检查点或本次末尾。以对齐的 204,800 为例，带点要喂 25 个完整尾块，无点仅需 1 个，还同时改变预取、拷贝和等待。不能把 873 ms 直接算给 D2H，也不能预期仅调整 event 就全部拿回。按同一二进制、同一 ARENA、同一目标取样、同一组输入 ID 做 `有/无 draft × 有/无检查点` 四格，再为带草稿两格补禁用尾窗的对照。分别计 tap、ingest 行数、D2D、D2H、等待、词表头、超前取行与总关键路径。以 `(带草稿有点 − 带草稿无点) − (无草稿有点 − 无草稿无点)` 估交互量，再用全喂两格区别尾窗的影响。首次长 shape 独立分层。

**远端已经实施的部分**。[353e04d8 的改动](https://github.com/lkyprogramer/inkling-4090-engine/commit/353e04d8e15e27120b5638ff126417161e748bc1) 在同一次 prefill 的 launch 间回调保存，D2D 后记录 event，复制流等待，跨点预取不再被分段打断。下一次复用 staging 前仍调用 `settle()`。它保留各个 mark 的草稿尾部，所以没有减少上述 25 个尾块，也未改变 `mark_points` 的位置规则。F5 与 F6 的故障路径仍应单测。[HX8 对照脚本](https://github.com/lkyprogramer/CodexGame/blob/076b2192a3f28c1e6244b44f373cd932464ab9b6/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux8_gate.sh) 比的是 F0=f8e09bf1 与新 F，HX4 要求各格首有效输出不慢过 2%，HX5 核对轮数和接受量。[脚本指纹](versions.json) 与现场匹配。

**09:57:46 现场完成 HX8**。[裁剪回执](hx8.json) 显示 HX1–5 通过，A、B 都是 20,058 MiB 峰值。16 对请求的输出 token 序列摘要、文本、reasoning、工具、finish、usage、轮数和接受数一致。8 个首请求都给出预期调用。两轮顺序为 AB、BA。以下均为 200K 档，首轮与次轮都列出，避免用一个均值掩盖启动影响。

| 指标 | A → B 第一轮 | A → B 第二轮 | 这两个样本支持的结论 |
|---|---:|---:|---|
| 新会话首有效输出 | 21,290 → 18,616 ms | 18,827 → 18,478 ms | 均值 20,058 → 18,547 ms，−7.5%。第二对仅 −1.85%，没有足够证据承诺稳态 −7.5% |
| 对应 worker prefill | 20,846 → 18,143 ms | 18,489 → 18,149 ms | A 首条仍慢约 2.36 s。第二对差 340 ms，符合去掉部分等待的方向，尚未直接量出每个原因 |
| 首个完整工具调用 | 21,290 → 18,616 ms | 18,949 → 18,608 ms | 第二轮 B 的首个有效输出早于可执行调用约 130 ms |
| 工具结果追加首有效输出 | 46 → 46 ms | 47 → 48 ms | 四条都在 256 截断，B 的完整 HTTP 时长均值 1,316 ms。47 ms 不能解读为完成了一步工具任务 |
| 尾部改写首有效输出 | 1,129 → 1,132 ms | 1,116 → 1,133 ms | B 均值增加约 0.9%，仍在 HX4 要求内，尚无独立改善证据 |

**审核建议**。用 `353e04d8` 作为下轮候选，保留 `f8e09bf1` 作回退。新增一个独立长 shape 预热的交错面板，首进程慢作为单独用户体验指标。不要相加 HX7 与 HX8 的百分比。优先确认非对齐和取消后的恢复、F5 的增量漏点、F6 的异步异常，以及增加输出预算后工具任务能否完成。此处只记录已见回执，不推断发布状态。

<a id="findings"></a>
## 2. 哪些问题影响下一轮结论

严重度 P1 表示会改变模型选择、工具结果或基准可信度，P2 表示特定负载、失败路径或可复算性问题。与引擎的数值合同 P0/P1 无关。下列修复为建议，未改引擎和原实验门。

### F1 · P1 · 工具调用可能带着不完整参数进入执行端

**CPU 已复现**。[qwen4chat.rs 584–650](../../../inkling-4090-engine/crates/api/src/qwen4chat.rs) 规定损坏调用应使整批失败。外层闭合时，`parse_call` 在找不到参数的终止标记后跳出循环，仍返回已收集参数。[HTTP 500–519 行](../../../inkling-4090-engine/crates/api/src/lib.rs) 依赖解析失败才走 `invalid_tool_call`。

| 输入条件 | 直接调用固定版本原函数所得结果 | 风险与最小修复 |
|---|---|---|
| `\n<function=f>\n<parameter=x>\n123\n</function>\n` | 返回 f 和空对象 | 可能遗漏必填参数，或让有默认值的工具做错事。辨认出参数起始后，未闭合、非法换行、重复键需明确处理。坏批次不得执行 |
| 形式正确，x 声明 string，内容为 123 | 裸函数定义得到数字 123，包装定义得到字符串 "123" | 渲染时规范化工具定义，解析器仍读原始 tools，`properties` 只识别包装形式。让渲染和解析使用同一份规范化 schema |

回归应覆盖零参数合法调用、换行、嵌套结构、先好后坏、SSE 与普通 JSON。已验证纯函数行为。没有调用真实工具。生成器输出仍须由执行端独立校验白名单、必填字段和参数类型。若与上游 detector 的宽松行为冲突，区分“兼容解析”与“允许执行”两层，不能以可解 JSON 代替可执行。

### F2 · P1 · 现有 HTTP 门能证明前后行为一致，却可能同时接受两组坏结果

- [客户端 29–38、147–178 行](../inkling-4090-lab-v3.0/tools/q4/q4_http_ux.py) 只提供一个固定工具，并使用固定的结果。没有工具调用时还能以 user 形式补上相同信息。首段可见文本可能只是说明接下来要做什么，客户端此时尚不能执行工具。
- [HX6 103–137 行](../inkling-4090-lab-v3.0/tools/q4/q4_hux6_gate.sh) 允许 length，检查响应相等、复用和时延，未独立断言目标任务。将原判定段喂入 32 条同样截断、零调用、两臂同样快且复用达标的合成记录，**实际输出 HX1–4 PASS**。这是对判据的反例。真实 HX7 首请求 8/8 调用正确，不能反推历史所有调用都有问题。
- **建议**。保留原门作等价性回归。另加按步骤的预期状态机，先返回指定工具和参数，经隔离的确定性工具得到与请求绑定的答复，再检查终答是否使用正确字段、格式与事实。外部工具失败、未知工具、坏 JSON、参数缺失、重复执行、提前停止、超预算分别计数。HTTP 200、SSE 完整、模型终止与任务完成分别记录。外层调度消费结构化判定并传播非零退出码，`HUX*_DONE` 只表示执行结束。
- **计时口径**。把上传、等待响应头、首正文、首 reasoning、首个可执行调用、最终正确答复分开。预先保存消息和 token IDs，隔离定长过程。保留 HX6 的热重发结论，弃用其冷请求比较。HX7 已修正 `/tokenize` 预填缓存，尚未解决任务判定和样本量问题。

### F3 · P1 · “最优质量”没有经独立任务集验证

[P12 E1 摘要](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p12_gate/cmp_E_h18.json) 的 283 项、363,337 个评分 token，相对历史 `E_k` 的 pooled NLL 比为 1.006274，原窗口 bootstrap 95% 区间为 1.004124–1.008703。Java 组 1.023441，英文短窗 1.012170，中文短窗 1.000925。33.97% 的位置绝对 NLL 差超过 0.05。长文 200,704 档比值 1.01363。[原合同](../inkling-4090-lab-v3.0/research/20261208/quant-migration-review.md) 允许 pooled 95% 上界至 1.020，各组比值至 1.030。**通过非劣门仍允许个别 token 和任务退化**。NLL 增加 2.34% 也不能换算为编程正确率下降 2.34 个百分点。

1. [XM 计划](../inkling-4090-lab-v3.0/tools/xm/v1/plan.json) 有 251 短窗和 48 长窗。按此次 E1 的 8 个分组复算，短窗加 4K/28K 两档为 283，dev/accept/confirm 分别 216/54/13。124K 的另 16 个窗口未计入这 283 项。32 个长窗只有 16 个目标评分区间，其中 **3 个跨 split**。72 个 Java 窗口按评分起点归源，有 50 个落在同一文件。
2. [比较器 24–67 行](../inkling-4090-lab-v3.0/tools/q4/q4_nll_compare.py) 以 ID 建字典并比较交集，按窗口重采样。与 [XM 244–285 行](../inkling-4090-lab-v3.0/tools/xm/xm.py) 的文档、位置成簇方式不同。来源相关性会影响区间宽度，实际变化缺逐项数据不能定量。反复用同一批全量窗口调参后，confirm 的标签已不足以证明独立。
3. G2 的多个长度来自同一份 T17。[针测 94–99 行](../inkling-4090-lab-v3.0/tools/q4/q4_needle.py) 和 [P14 G3](../inkling-4090-lab-v3.0/tools/q4/q4_p14_gate.sh) 只按命中字符串验收。本次用精确答案、stop、fit 和实际用量复查，P12/13/14 **各 28/28 仍成立**。这是短答案检索证据，不能替代多文件修改或复杂工具任务。
4. [07 的 P4 记录](../inkling-4090-lab-v3.0/docs/07_tasks.md) 有 INT8 变化后 200K 样本仅 18/64 贪心 token 相同、聚合损失仍接近的实例。P12 G7 的 9/9 是 h18 与 h17 相邻版本的等价性。未见本版 H-S 与 R0 的独立 E4 任务验收。**优先补 Java、中文和工具任务，再决定能否称为质量默认档。**

### F4 · P1 · Swift 采样协议在本地不能按模型卡直接复现

[请求入口 240–262、350–378 行](../../../inkling-4090-engine/crates/api/src/lib.rs) 只把温度、top_p、seed 传给采样。实际探针将 top_k 从 1 改为 20，得到同一内部参数。默认 effort 为 high，HX 强制 off。显式 xhigh 可以渲染，但温度大于阈值时 [qwen4engine.rs 220–240、313–348 行](../../../inkling-4090-engine/crates/api/src/qwen4engine.rs) 走 plain-sampled 和 host top-p。直接套模型卡请求会出现“参数写了，算法没采用”的偏差。

**下一步**。先在测试回执中记录实际生效的采样配置和后端模式。不支持的非默认参数要明确告知调用者。要对齐目标协议，冻结温度、候选筛选顺序、同分 ID、归一化、EOS 和 RNG，加入小词表与真实 logits 的参考对照。纯采样与投机采样要分开立项，后者需要目标分布校正，不能复用贪心的相等前缀规则。

### F5 · P1 · 连续小步增长后，尾部改写会丢掉绝大部分可复用前缀

[PrefixCache 1298–1427 行](../../../inkling-4090-engine/crates/model/src/qwen4/session.rs) 优先复用当前历史，其次上一 prompt 的设备快照，最后从共享前缀内倒找 host 点。为避免改变 P1 的分块，`mark_points` 只在本次起点后的完整 launch 边界且严格小于本次终点时留点。这保护了非对齐算术，但**当每次新增不超过 tmax，永远没有内部边界**。末尾设备快照又会被下一轮覆盖。

原函数位置探针在 every=8192、tmax=4096 下得到以下反例。冷填 32,768，随后 672 次各增加 256，终长 204,800。host 点只有 8,192、16,384、24,576。若最后一枚 prompt token 被改，且当前历史和最新设备快照都不匹配，理论需重算 **180,224** 个 token。相同终长一次填入则只需重算 8,192 个。位置集合已经 CPU 验证，实际聊天中的分词、生成、回退和耗时仍待 GPU 验证。这解释了为什么 HX5 的 −94.1% 不能外推到所有长会话。

**最小建议**。每当跨过应存周期且没有中间点时，复用自然结束位置已有的设备快照，按预算择一保留，在覆写前安全送到 host。不得为凑整数边界拆 launch。读取时仍要求 mark 在共享前缀内且严格早于请求长度。覆盖 4,095/4,096/4,097、非 4 对齐、跨多个周期、先改写再追加、分叉再回原分支、取消后重试。按相同分块重放检查 live QSA KV 和不足 4 行的 raw key、indexer、GDN/conv、PLE 历史、草稿环与首步 logits。与整段冷算比较时按既有 P1 容差，不能仅看可见文本。

### F6 · P2 · 服务可靠性、状态生命周期及边界

| 位置与证据 | 触发与影响 | 应验的最小行为 |
|---|---|---|
| [lib.rs 357–375](../../../inkling-4090-engine/crates/api/src/lib.rs)、[engine.rs 221–227](../../../inkling-4090-engine/crates/api/src/engine.rs)，CPU 函数复现 | 先按已挂草稿的默认 speculative 预扣 9 个位置，之后才解析采样。容量 8192、prompt 8183、采样、请求 1 token 时，room 为 0。指定关闭投机得到 8 | Qwen4 先解析真正运行模式，再算 room。保持 Inkling 已有规则，测边界及默认行为 |
| [lib.rs 428–519](../../../inkling-4090-engine/crates/api/src/lib.rs)、[engine.rs 133–138](../../../inkling-4090-engine/crates/api/src/engine.rs)，静态 | worker 通道断开按 EOF 收尾，可能发 200/length 或正常 SSE 结束。已排队请求也受影响 | mock worker 发部分 token 后掉线、排队时掉线。区分 Done、Error、Disconnected，后者不得算正常截断 |
| [lib.rs 282–285](../../../inkling-4090-engine/crates/api/src/lib.rs)，静态 | 两种 token 数组用 u64 转 u32，4294967297 可变成 1。合法 u32 仍可能超词表 | 两个入口共享一次有界转换，越界在入队前返回 400 |
| [HTTP 读写](../../../inkling-4090-engine/crates/api/src/http.rs)、[监听 166–203](../../../inkling-4090-engine/crates/api/src/lib.rs)，静态 | 请求头/体和响应写入缺阶段期限，长时间未完成的连接会占用与探活共用的槽。仅在有慢客户端时影响服务 | 给上传、空闲写入分开计时。保持长 prefill 合法。以 CPU socket 验证客户端离开后释放资源。未核实代理或外部可达性 |
| [qwen4chat.rs 210–230](../../../inkling-4090-engine/crates/api/src/qwen4chat.rs)，静态 | 全局缓存最多 8 项，仅约束条数。生成在容量校验前可写入长段。并发 miss 插入前不去重。HX7 已修复只计数请求的插入 | 用真实段大小确定总字节预算，单项过大只做分词。插入时复查相同键。补超容量、重复与淘汰测试 |
| [session.rs 1252–1265、1397–1426](../../../inkling-4090-engine/crates/model/src/qwen4/session.rs)，待注入 | 多个 D2H 依次入队，全部成功后才设置 pending。后段失败时前段缺显式等待。`settle` 在同步成功前清标记 | 注入第二次提交及同步失败。确认 staging 和 pinned block 在安全完成之前不会被重用，失败后隔离 session。尚无实际内存破坏证据 |

### F7 · P2 · 结果身份、可复算性和计划漂移

- **本机已定位的文件冲突**。[q4_t_smoke.sh 44–45 行](../inkling-4090-lab-v3.0/tools/q4/q4_t_smoke.sh) 分别产出 `C_l.json` 与 `C_L.json`，两个 Git 对象的 capacity 为 6,668 和 67,584。本机两个名字读到同一份小写内容。直接流式核对 Git archive 时清单 5,057/5,057 正确，解压到本机后仅大写文件 SHA 不符。先在大小写敏感环境从两个 Git 对象恢复，改成语义化文件名并更新读取脚本和清单。**切忌在当前目录直接重算覆盖发布清单。**
- [结构检查](../inkling-4090-lab-v3.0/tools/check_package.py) 在当前树和独立归档副本都发现 6 个断链，5 个 K22 日志及 LQ 的 K_selftest.log。全量语料多出 `20261207_qwen4_ir_review`，该 manifest 不能被当前校验器识别为非空回执或文件摘要表。补齐来源与原件后再同步，不能靠删除清单项过检查。
- [P12 第 40–76 行](../inkling-4090-lab-v3.0/tools/q4/q4_p12_gate.sh) 在混合专家和 P1 flags 下仍沿用基础 NVFP4/P0 身份字段。CLI 命令能恢复部分信息，单读评分行不足以确定实际资产。建议独立保存每臂的逻辑模型、文件和字节哈希、解析后的有效参数、二进制、工具链、词表、模板、输入集与评分器。固定完整 ID 集，拒绝重复、缺失和多余记录。
- [P12 本地目录](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p12_gate/) 仅见 E/N 摘要、针测等，未见逐项 E_h18。29 的 runs 下找到旧 E_k，未找到该次 P12 和 HX6 原目录。无法据此重建新的聚类区间，也不能推断别处没有备份。每轮清理前保留每个 item 的来源、计分区间、NLL 总和、计分 token/字节、配对引用、原件哈希和可取回位置。
- 旧 XB-01 的 `3f825885`、NVFP4、裸 token ids、固定 256 与当前聊天服务身份不同。按 [07 的 XB-01](../inkling-4090-lab-v3.0/docs/07_tasks.md) 重跑相同文本与相同 IDs 两种面板。跨 tokenizer 时只在真实计分字节相同的范围比较 bpb。区间跨 0 仅说明未检出差异，不能宣告等效。

<a id="architecture"></a>
## 3. 把成本追到状态、字节与关键路径

### 3.1 实际执行图

[模型结构核查](../inkling-4090-lab-v3.0/research/20261204/qwen4-review.md) 与 [weights.rs](../../../inkling-4090-engine/crates/model/src/qwen4/weights.rs) 对应 40 层、30 GDN 和 10 QSA、hidden 2048、256 专家选 8、共享专家、4 路 HC、词表 248,320。每个子系统的持久状态和代价不同。

```text
messages / tools / effort
  → Qwen4Chat 按数据段编码，加入控制 token
  → HTTP 校验与队列 → 一个 worker、一个 Backend 和 Session
  → PrefixCache.begin 选择 continue / rewind / mark / cold
  → 每个上限 4096 行的 launch
      CPU 取 embedding 和 PLE 行，预取下一块
      HC → GDN 递推或 QSA 选块与注意力 → HC → route / experts / combine
      可选目标层 tap → DFlash2 上下文，按需保存可恢复边界
  → 词表投影
      greedy plain    → device argmax
      greedy spec     → propose → verify → commit → 更新已接受状态
      sampled         → 完整 logits 回主机 → host sample
  → stop / tool parser → SSE 或 JSON → 独立工具执行与任务判定
```

[服务入口](../../../inkling-4090-engine/crates/api/src/qwen4engine.rs) 以完整请求占用 worker。并发连接和队列只形成等待，不提供 continuous batching。一个 19 秒的冷填充会挡住排队的热追加。当前单活跃会话目标下，先分开记录排队和执行。只有真实任务出现并发需求再用 1/2/4 客户端测 head-of-line blocking。每会话隔离 recurrent、PLE、KV、草稿和 checkpoint 之前，不应把多个请求交织进同一状态。

[H-S 实际配方](../inkling-4090-lab-v3.0/tools/q4/q4_hux6_gate.sh) 以 RadixArk 目录起步，用 ISTA GGUF 的 routed experts，dense 的选定矩阵走 Q8，长 prefill 有 INT8 计算路径，KV 为 FP8，草稿 Q8，floor 0.35，graph=2，容量 206,848。权重、激活、KV、草稿是四个独立精度维度。文件名 NVFP4 无法说明这张卡实际做了哪种乘法。[量化评审](../inkling-4090-lab-v3.0/research/20261208/quant-migration-review.md) 给出的 routed payload 从 16.88 降到 12.22 GiB，省 4.66 GiB。静态平均每步若按 8/256 均匀取权，专家量级为 391 MiB，实际受不同层位宽、选择偏斜、缓存与重读影响，不能充当 DRAM 实测。

**工程取舍**。Session 同时维护位置、图、草稿、检查点、GPU 缓冲和环境选项。眼下最能降低风险的动作是把“解析后的运行配置”和“哪些状态已提交”写入统一回执。现有 H8→H18 的脚本串包含两处 TMAX 赋值，最后生效为 4096。保留历史命令，新评测由同一份有效配置生成 A/B 的差异表。对实际采用的分派、graph shape、fallback 原因输出一次摘要。先让 CPU 校验器发现配置偏离，避免把大文件拆分或换框架当成性能改进。

### 3.2 分开核算显存、主机内存和传输

1. **GPU 常驻和峰值**。记录权重、图私有内存、最大 scratch、QSA KV 和索引、GDN 状态、草稿、设备 checkpoint，并用 CUDA 分配前后和外部采样核对。分开列 `xm-score` 与服务。对 G6 增量超过约 62.5 MiB 的新设计，先说明如何补回余量，单测跑完不代表满足门槛。
2. **Host 常驻**。HX7 的 24 个活动 mark 共 2,594,808,192 B，每个约 **103.11 MiB**。由 [reserve 逻辑](../../../inkling-4090-engine/crates/api/src/qwen4engine.rs) 推得 206,848 容量、8,192 间隔启动预留 25 个，相同块长约 **2.52 GiB**。若间隔直接减半，预留约 5.03 GiB，还会增加复制次数。先解决增长会话漏点，之后再根据真实改写深度选间隔。
3. **传输与同步**。单个约 108 MB 的块，即使链路吃满 Gen3 ×16，单向也需约 6.9 ms，24 个约 165 ms。异步重叠后实际阻塞可更小，争用或串行可能更大。重点量 `checkpoint()`、D2H、`settle()` 等待、host→device 恢复和首次使用之间的间隔。不能把 D2H 总时长直接算到首输出。

### 3.3 200K 预填充的收益排序

[nsys8](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/nsys8/kern.txt) 是邻近旧版的形状参考，分母 17.357 s，不能冒充 HX7 或当前采样的墙钟。若阶段时间占比为 f、局部加速为 s、其余不变，整段耗时下降约 `f × (1 − 1/s)`。下列上界只用来筛实验。

| 热点 | 轨迹耗时或占比 | 获取约 3% 整段收益需要什么 | 结论 |
|---|---:|---|---|
| Q8 dense S8_LW | 3.010 s，17.3% | 本段约 1.21× | ncu8 大形状 L2 已忙。扩大至 128×256 的 S8_LWN 受寄存器限制，沿用失败结论。按形状分别量激活重读和 epilogue，先验证能消掉的字节 |
| IQ3_S t128s+t128w | 2.841 s，16.4% | 合计约 1.22× | 记录各专家实际行数、填充浪费、分桶和路由分布。优先消除小桶空行和多余读写，同一输入保持专家和累加顺序 |
| QSA sparse | 1.637 s，9.4% | 约 1.47× | 只减少一半乘法远不够。应减少 K/V 读取、转换、等待和重复转置 |
| GDN recur8u4 | 1.489 s，8.6% | 约 1.54× | 旧 chunk8、recur16 已慢。优先看卷积、状态读写与相邻投影间的中间量，保持 FP32 状态和顺序 |
| MoE combine + inject | 1.158 s，6.7% | 约 1.81× | 在 down epilogue 省流量必须计入多专家归约、跨 CTA 同步及 spill。避免用改变加法顺序的 atomic 偷换数值合同 |

**机会 A，草稿预填充从“只喂尾部 launch”走向按真实消费窗口维护。** [draft.rs 198–234、328–348](../../../inkling-4090-engine/crates/model/src/qwen4/draft.rs) 中每个提交段用 5 路 tap 做 fc、RMS 和 5 层 K/V。窗口 2,048，块 8，ring 为 max(window + block, tmax)，当前 4,096。HX7 跳过将被整环覆盖的早期 launch，目标网络的 tap 采集仍在。开启 8,192 的 mark 就会改变每次 `prefill_chunks` 的终点。对严格对齐 204,800 的 25 段，原先喂 204,800 行，HX7 约喂 102,400 行。若证明每个回退点及最终 frontier 只消费最后 2,048 行，可进一步探查 51,200 行方案。这是活跃区的理论量级，**不能直接删半个环**。实际 204,288、短尾段、先前环内容、proposal 的 lookahead 和撤销都会改变可见区。先对齐每层被读取的绝对位置、相同输入的整段 token 与接受轨迹，覆盖中途取消后再命中旧 mark。需要重建超过省下的 ingest 时停止。

[ops.rs 2820–2845](../../../inkling-4090-engine/crates/kernels/src/ops.rs) 共享矩阵 GEMV 按 N 和 slots 分派。默认共享门槛 N=2048，fc 能进，K/V 的 2×2×128=512 行通常进不了。用现有 `ASTRAL_SHARED_ROWS=8:512` 做敏感性诊断会同时影响 target。先分别记 fc、wkv 和同步的显著耗时。若有收益，再只给 draft ingest 的真实形状做试验。不能把全局开关的收益全算给草稿。

**机会 B，删掉不被读取的末端工作。** [session.rs 3141–3198](../../../inkling-4090-engine/crates/model/src/qwen4/session.rs) 每块 `plain(chunk,1)`，先对整块做最终 RMS、dz、HC，取末行做 LM head。中间 mark 还调用 `prefill_until`，丢掉返回的 logits。v5 已省中间 logits 的回传，仍调用 `plain(chunk,1)`。下一步验证非末块用现有 nl=0 只推进状态，需出下一 token 的末块保留原路径，另查图缓存是否把 nl 纳入键。旧轨迹 final hc_mix_tiled 50 次共 63.7 ms，外加约 49 次词表头只是约 0.1 s 量级。独立测一个变量即可，不能排在采样和复用之前。

**机会 C，利用已测的 QSA 局部性。** [原始 kept 记录](../inkling-4090-lab-v3.0/tools/q4/results/q4_21_20261209/kept_ovl/ovl.txt) 已给出 131,072 的第 3/39 层，8 行并集是单行 2.22–3.05 倍，理想唯一块读取占原先 27.8%–38.1%。这补足 [12 月 11 日方案](../inkling-4090-lab-v3.0/research/20261211/qsa-kv-plan-review.md) “重叠待验证”的一部分。新工作应覆盖 h18、全部 10 层、204,800、真实追加和 verify。先测相邻 2 行的有序交集、L2 已命中量、按 KV 头的数据复用和额外屏障。按 60%–76% 重合，2 行理想可少读约 30%–38%，若整核完全由这部分决定，整段也仅约 2.8%–3.6%。先做小型真实 trace 回放，再决定是否做 4 行方案。每行的因果掩码、原 top-k 顺序和 softmax 归约必须独立。若 2 行增加寄存器使占用下降，优先试写入时排好 K 的消费布局，V 的转置与未满块恢复另测。

### 3.4 Decode 的带宽、指令和投机成本

[nsys11 200K](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/nsys11/dec_204800.txt) 中每步约 1,035 个 kernel，7.06 ms 的带探针跨度里，kernel 总和 10.58 ms，`read_ahead` 自身 4.77 ms，异步重叠让简单相减产生负 idle。应统计时间区间并集、阻塞边和不开探针的效果。图回放降低主机 launch 开销，不等于消除了设备端小 kernel 的执行和依赖。

- **优先看分段 top-k 的适用范围**。[P14](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/p14_gate/verdict.txt) 的 TOPK_SEG + ARGMAX_MB + NOREP1 在长档 plain 从 5.865 到 5.561 ms/步，但 G8a 为 11.518 对 11.507 ms/轮，超过冻结的 1.00，原 FAIL 保持。新实验只改 TOPK_SEG，在 32K/128K/200K、单步与 verify 分开测，按实际选块长度决定是否分段，固定相同分数的 ID 顺序。不能把三项合并收益全部归给它。若 graph 捕获时长度固定，要把新增 shape 的图和常驻缓冲也计入。
- **IQ3_S 的解码指令**。[gemv.cu 244–252、321–370](../../../inkling-4090-engine/crates/kernels-src/cu/gemv.cu) 的正值代码本加符号展开涉及字节选择、数值转换和 FMA。两类核合计约 0.887 ms/步。[ncu9](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/ncu9/details.txt) 测到 DRAM 26%–41%，先看发射和依赖。可对 512×4 个正值预展开 FP16 或 FP32 小表，运行时拼符号。穷举索引、符号与缩放边界，保留 FMA 和归约顺序。测表读取放大、寄存器、spill、L1/L2 命中和 grouped verify。局部耗时下降 15% 时裸估省 0.13 ms/步，约 2.3%，未实测。
- **词表头和 HC**。若按 Q8_0 每 32 值 34 B，248320×2048 的 LM head 一次约读 540 MB，0.575 ms 对应约 0.94 TB/s。单改读取方式的余地可能有限。研究两阶段精确筛选时，必须有可验证的剩余项上界和完整回退，不能以 top-k 命中率代替精确性。HC dz 每步 80 次共约 0.47 ms，低并行度比峰值带宽更关键。先试更多独立输出 tile、减少空 wave。P13 已证实整行暂存 GEMV_ST 拖慢 spec。
- **温度采样的长输出路径**。[session.step](../../../inkling-4090-engine/crates/model/src/qwen4/session.rs) 每步取 248,320 个 f32，约 0.95 MiB。host sample 再对全词表算 f64 exp，构造概率和索引、筛前 1,024 个，必要时全量。挂载草稿时，即使请求 plain，`plain()` 仍执行 `feed_draft`，因为下次请求可能恢复投机。第一步测 D2H、CPU exp/选择、等待和 draft 维护各占多少。明确 top_k=20 时可先做精确局部 top-k，再按冻结的顺序和 tie-break 做采样。无 top-k 的 top-p 必须保留全局质量归一化与不足时扩展，不能硬截 20。CPU 与 GPU 分布及固定 seed 输出要分合同验收。
- **投机的单位是每个实际交付 token 的毫秒**。HX7 B 的 200K 工具追加两轮分别输出 228/256，verify 117/122 轮，合计约 2.03 个输出/轮、5.27 ms/输出。P12 长 CLI 的 3.12 个/轮不能外推到聊天。按请求记录 proposal、verify、commit、拒绝位置、最终丢弃数和 accepted。选择策略最小化 `总时长 / 总交付 token`，分开看格式化输出、代码、工具 JSON、跨文档检索与普通生成。少一次工具重试可能超过所有内核收益。

### 3.5 还差多少才到这张卡的极限

只把专家平均选中载荷 391 MiB 与一遍 Q8_0 输出头约 540 MB 相加，每个 plain 步约 0.95 GB 的逻辑读量。若都从显存读一次、可持续带宽取示意值 0.94 TB/s，则这两项串行搬运约需 1.01 ms。它没有包含其余权重、重读、状态、量化展开和依赖，也没扣 L2 命中。**不能由 5.868/1.01 推出还有 5.8 倍空间**。应分别测每种工作负载的瓶颈，并检查改动是否只把等待移到了下一步。

建议用相同卡、时钟范围和热状态测三个对照。第一组顺序流式读超过 L2 的数据，给出大块连续访问可持续值。第二组重放真实 routed expert ID、实际矩阵 stride 和 QSA 选块，只执行读取与校验和，估不规则访问成本。第三组用相同输入在共享内存或寄存器中反复执行反量化和乘加，检查发射、依赖链和寄存器压力。它们是诊断上界，必须保留算术原版作为正确性参照。

对每类 kernel 记录形状、次数、实际 DRAM/L2 字节、运算或主导指令数、空 wave、活跃 warp、等待原因与实测时间。用同一层级的可达速率估算三个下界，取其中最大值，再按真实依赖图和重叠关系组合。若计数器不可用，只报告逻辑字节、可见时间和独立 microbench，标明缺哪一列。对 verify 还要除以该工作负载实际交付的 token 数。对 200K 冷请求，哪怕把 0.9 s 的投机 decode 完全消除，在 19.68 s 这组 CLI 中也只省约 4.6%。长思考时结论会反转，优先级随输入与输出之比改变。

<a id="swift"></a>
## 4. Swift-Qwen4 ｜ 值得优先验证，但要换对权重、测对协议

**优先级高于整套 FITQ 移植。** 这是模型行为方向，值得回答“长思考是否能更快做对题”。对已经 off 的固定 256 token 探针，不应预期相同比例的收益。

### 4.1 作者报告与证据强弱

依据 [Swift 模型卡 b4be5d49](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B/blob/b4be5d497ee6c2ac6312aa32f88fdfead364422e/README.md)，原比较为 BF16 / vLLM、xhigh，所列采样温度 1、top_p 0.95、top_k 20。作者使用任务预算和评测框架，以下都是作者报告，未在本机复现。

| 面板 | Base → Swift | 预算或反例 |
|---|---|---|
| Terminal-Bench 2.1 | 70.11% → 约 77.12%，平均思考 64,977 → 33,687 | 5 次/任务，200,000/trial 为多轮预算。均值减少 48.2%，中位减少 54.2%，不能称整请求快 2.5× |
| DeepSWE v1.1 | 52.21% → 53.39% | 3 次/任务，平均思考少 25.5%。准确率差较小，应看逐题修好和弄坏 |
| LiveCodeBench | 65.03% → 72.16% | 表内写 3 paired、32,768，与通用说明和库默认存在差异 |
| MMLU-Pro / GPQA low | 84.91% → 84.48% / 84.24% → 82.22% | 有反向变化。不同 effort 单独评估 |
| Swift 自身 GPQA xhigh | BF16 87.17%，GGUF Q8_0 85.96%，Q4_K_M 83.94% | 同卡还换了后端。不能把 BF16 升幅直接带到 H-S，也不能据此判定 GSQ-RCO IQ3_S |

核对 [UkisAI 评测库 b17d9b9](https://github.com/UkisAI/Benchmark_configs/tree/b17d9b9f18c26b6c149471283021c42380dbbf1c/benchmarks) 后，有两处需额外索取实跑配置才能做严格复现。[common.py](https://github.com/UkisAI/Benchmark_configs/blob/b17d9b9f18c26b6c149471283021c42380dbbf1c/benchmarks/common.py) 与通用采样说明一致，但 [tb21.py](https://github.com/UkisAI/Benchmark_configs/blob/b17d9b9f18c26b6c149471283021c42380dbbf1c/benchmarks/tb21.py) 传 top_p=1，模型信息中输入、输出上限各 131,072。[lcb.py](https://github.com/UkisAI/Benchmark_configs/blob/b17d9b9f18c26b6c149471283021c42380dbbf1c/benchmarks/lcb.py) 默认 100,000 和通用五种子。库默认可被覆盖，不能由此断言作者跑错。保留实际启动参数、数据 revision、验证器、任务超时和逐题输出之前，按本地配对实验命名。

### 4.2 对当前 H-S 最重要的接入事实

[Swift GSQ-RCO 发布说明末尾的构建方法](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B-GSQ-RCO-GGUF/blob/e7d39139c8de44ba535ae9b10c56bfa34870f160/README.md) 声明只保留 **100 个重新量化的注意力张量**，另外 811 个按 ISTA 原文件复制，含 routed/shared experts、embedding、输出头和 MTP。训练说明中提到的模块目标不能替代交付物的实际差分。当前 [Load::experts_iq 与加载入口](../../../inkling-4090-engine/crates/model/src/qwen4/session.rs) 只从 `ASTRAL_Q4_EXPERTS_GGUF` 取 routed experts。因此**仅把 IQ3_S 路径换成 Swift 版本，按其发布工艺很可能得到原来的专家和原来的目标模型**。先对实际张量做摘要，不值得用 4090 跑一次模型名不同而字节相同的 A/B。

本次没有下载整套权重，做了三层验证，数据见 [来源与候选矩阵表](sources.json)。

1. **发布目录**。Swift IQ3_S 的 allocation 文件 SHA-256 为 `7c754776…`，与 29 上 ISTA 完全相同。分配表标明 911 项，含多种 IQ/Q 格式。这个哈希只证实分配一致。模型卡的 15.11 GB GPU 占用采用 llama.cpp 的放置策略，第一片 16.61 GB，另有 40.96 GB 的 BF16 n-gram 表。WikiText-2 和代码数学混合的 KLD 分别 0.1157、0.0708，参考为 Swift BF16，各 100×512，不能与 P12 的 NLL 比或 FITQ 的另一套 KL 排名。
2. **BF16 元数据**。[官方 c93e56b8](https://huggingface.co/Qwen/Qwen4-35B-A3B/tree/c93e56b88723044caa5fb44d752795e41f7a0cc8) 与 [Swift b4be5d49](https://huggingface.co/ukisai/Swift-Qwen4-35B-A3B/tree/b4be5d497ee6c2ac6312aa32f88fdfead364422e) 的配置、生成配置、tokenizer_config、compat 模板对应文件一致，索引各 1,466 个同名张量，总量 113,646,523,896 B，10 个键对应的分片号不同。33 个权重分片只有前 10 个 LFS 摘要相同。**不能用不同分片哈希推断哪些权重变了**，也没有证明全精度仅变动 130 项。29 用的 RadixArk compat tokenizer.json 摘要也相同，但 Jinja 不同。忽略换行后差异位于 assistant 预填标签相对 generation mask 的位置。需用实际渲染 ID 和训练 mask 分开验证。
3. **可检验的最小集合**。按 [weights.rs 141–163 行](../../../inkling-4090-engine/crates/model/src/qwen4/weights.rs) 反解 GGUF 组合名，用 HTTP Range 读取 Swift 的 19、27、31、32、33 号 safetensors 文件头，实得 130 个 BF16 矩阵、**2,558,525,440 B = 2.383 GiB**。GDN 的 30 组 `in_proj_qkv + in_proj_z` 对应合并的 qkv_gate，另 30 个 out_proj。10 个 QSA 各 q/k/v/o 四项。此数为候选载荷，不代表已拿到权重，也不能保证两种格式的行排列可直接复制。

### 4.3 最小代价的验证顺序

| 阶段 | 只改变什么 | 必须保留的反证与停止条件 |
|---|---|---|
| S0，CPU | 固定 Base、Swift、RadixArk 精确版本与转换器，按名字和 shape 建表，检查数据区偏移、dtype、端序、RoPE 排列、GDN 拼接与 QSA gate | 用原 Base 张量走一遍重打包，要求在同执行器下与原 Base 一致。验证非替换项的来源，包括 indexer、a/b、conv、router、HC、PLE。没有完整差分就称“注意力替换实验” |
| S1，参考推理 | 同后台、同精度、同模板、同采样预算比较完整 Base 与完整 Swift。显存不足用同配方量化双臂 | 先跑一组能判对错的中文、推理、Java、工具题，记录字节与输出。不够区分时保持不确定，不靠挑选更短回答通关 |
| S2，资产映射 | 保持 H-S 其他张量与所有开关，在 [dense 加载 650–680 行](../../../inkling-4090-engine/crates/model/src/qwen4/session.rs) 的量化之前只替换已校验 BF16 源矩阵 | 直接使用 safetensors 原布局按名拼接，避免 GGUF 反量化后二次 Q8。先比较短序列逐层投影、首偏离层、top-k 和长文 NLL。若与完整 Swift 偏离明显，停止宣称这是 Swift 等价实现 |
| S3，4090 | 固定量化方案分别跑 Base、替换版。分别评估 greedy/off 与 sampled/xhigh | 先 plain 再挂原 DFlash2。记录正确完成率、思考和总输出、接受长度、工具失败重试、实际 wall time。草稿失配可抵消模型少说的收益 |

若要节省传输，读取候选矩阵仅需上述五片相应区间。Range 偏移为 `8 + header_len + data_offsets`，先验证 206 和 Content-Range，再按张量计算摘要。LFS 整文件哈希不能验证单独切片，要有完整可信参考再升级为部署资产。绝不直接覆盖现有 RadixArk 或 ISTA 文件。公开评测能否复现与局部替换有没有实用价值是两个独立问题。

若思考占当前总时长比例 f，思考 token 降幅 r，模型及流程的其余时间保持不变，则整体加速约 `1/(1−f×r)`。仅把 48.2% 当情景参数，f=0.2 时约 1.11×，f=0.8 时约 1.63×。若每 token 变慢或工具重试增加，必须重新代入实测总时间。

<a id="fitq"></a>
## 5. TensorFold-FITQ ｜ 外部参照和可移植部分

以 [配方 cb5b9161](https://github.com/aktor-lab/Qwen4-TensorFold-FITQ/tree/cb5b9161220d2e0b08cf9dcb1895d65ca9cd2336)、[ENGINE_PIN.json](https://github.com/aktor-lab/Qwen4-TensorFold-FITQ/blob/cb5b9161220d2e0b08cf9dcb1895d65ca9cd2336/ENGINE_PIN.json) 和 [TensorFold 8eb4bb5c](https://github.com/aktor-lab/TensorFold/tree/8eb4bb5cdb7d9ea408ba52a54403f06473a41632) 为准。检索页还显示较早的 `c2211054`，本地 [jschmied/TensorFold](../../../inkling-4090-research-corpus/repos/jschmied__TensorFold/) 为 `dc2ca8a`，三者不能拼版本。

### 5.1 数字的可比范围

| 档位 | 固定文件 SHA 前缀 | 作者报告 KL | 该结果能回答的问题 |
|---|---|---:|---|
| 4.00 v1.0.3 | 1197886d | 0.021874 | 84 文档、202,089 token 配对，前版 4067a980 为 0.023415，top-1 95.23%→95.33%。同组改进可解释，旧旗舰速度不随新包自动继承 |
| 5.00 / 6.00 | 547bafe7 / ab93977e | 0.019215 / 0.015959 | 48 文档、32,005 token 的另一面板。要与 4.00 排名必须重跑同一批 |
| 3.50 / 3.00 | b82032ef / df298e22 | 0.05186 / 0.092133 | 早期单包评测，3.00 说明未计入 host PLE 与视觉编码误差。不能据此替换现用 IQ3_S |

[结果页](https://github.com/aktor-lab/Qwen4-TensorFold-FITQ/blob/cb5b9161220d2e0b08cf9dcb1895d65ca9cd2336/RESULTS.md) 与 [新版资格回执](https://github.com/aktor-lab/Qwen4-TensorFold-FITQ/blob/cb5b9161220d2e0b08cf9dcb1895d65ca9cd2336/receipts/blackwell-fitq-plain8-u1-pdl-qtr-8eb4bb5cd-20261212/README.md) 的 8 格、1,024 token 贪心一致，是同权重实现间比较。报告中的 KL=0 不能推出对 BF16 无损，贪心 ID 全等本身也不证明完整分布相同。4.00 新包约 39.96 GB，作者称设备驻留 17.01 GiB。若机械套用本机 23.99 GiB 和 4 GiB 余量，约只剩 2.98 GiB 给所有其他分配。布局、KV、图、草稿和上下文都不同，必须实测。只看文件大小或标注“24 GB”均不能判定 Ada 可用。

### 5.2 源码能借什么

- [安装器](https://github.com/aktor-lab/Qwen4-TensorFold-FITQ/blob/cb5b9161220d2e0b08cf9dcb1895d65ca9cd2336/scripts/install.sh) 的受支持组合面向 Blackwell SM120/121、CUDA 13.x、Zig 0.17。29 是 SM89。[plain8 kernel](https://github.com/aktor-lab/TensorFold/blob/8eb4bb5cdb7d9ea408ba52a54403f06473a41632/zig/kernels/cuda/fitq_t8_u1.cuh) 使用两半预取、PDL 和 32 行分块。[NVIDIA 的 PDL 说明](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/programmatic-dependent-launch.html) 要求计算能力至少 9.0。不能靠改编译目标复用该重叠过程。
- **可借的调度思想**。从 [Zig 分派](https://github.com/aktor-lab/TensorFold/blob/8eb4bb5cdb7d9ea408ba52a54403f06473a41632/zig/src/cuda/fitq_rf.zig) 和 [CUDA 实例](https://github.com/aktor-lab/TensorFold/blob/8eb4bb5cdb7d9ea408ba52a54403f06473a41632/zig/kernels/cuda/fitq_dec.cu) 借按矩阵行数、split 数、尾波浪费选不同 kernel 的方法。先给 33-block HC 或 N=512 的 draft 投影试 2–4 倍 CTA，不能改变归约顺序。同步记录额外读权和寄存器。Blackwell 的 8 warp、128 寄存器等参数不直接继承。
- **最值得借的是实测方式**。让原版与改版做同 token 前缀、逐 workload 交错测试，对整包和数值载荷分别哈希，区分纯内核、草稿、权重版本与板卡。若试 suffix 提案，保持目标验证、拒绝恢复和 EOS 机制。先从 Qwen4 真实代码与工具轨迹计算能跳过几次 draft。旧 Inkling T56 的统计只能给方法。
- **量化移植须有前提**。FITQ 的 trellis、Hadamard、码表与现有 ggml block 不同。先在 G4 验证对同一 BF16 参考的质量增量。若只有速度优势或只在高并发成立，停止。若有明确质量收益，才在 4090 用单层、单专家、固定向量测重排、变换、误差、解码带宽和 verify。冷专家放 host 只有实测缺页足够少才成立。Gen3 ×16 若每步多搬 32 MiB，理想传输已约 2.13 ms，接近 200K plain 一步预算的 36%。当前不以 offload 换速度。

<a id="literature"></a>
## 6. 论文、旧方案与重开条件

### 6.1 值得迁移的是哪一步

以下为外部论文提出的机制与针对本引擎的推断。作者设备、任务和吞吐均不作为 4090 新成绩。对 12 月的论文同时参考 [原有 15 篇综述](../Qwen4_4090_arXiv_Research_Synthesis_20261211.md) 与 [逐篇纠偏](../inkling-4090-lab-v3.0/research/20261211/arxiv-synthesis-review.md)。

| 一手来源 | 对当前系统的启发 | 最便宜的检验与放弃条件 |
|---|---|---|
| [Speculative Decoding](https://arxiv.org/abs/2211.17192)、[DFlash](https://arxiv.org/abs/2602.06036) | 将生成分成提案、验证和必要的校正。目标为贪心时只需正确前缀。随机采样若要保持分布，校正逻辑本身就是算法 | 先写小词表概率参考，对拒绝、全收、EOS、截断分支逐个检查。无法获得正确所需的提案概率时不把贪心实现包装成精确采样 |
| [HybridSpec](https://arxiv.org/abs/2611.04055)、[SpecRouter](https://arxiv.org/abs/2612.00644) | GDN 和 MoE 的 verify 成本会随长度变化。高接受率也可能更慢 | 固定贪心前缀，读取每个位置的接受长度。只在可重放的相同提案上截短，测 1/2/4/8 行执行路径，纳入额外图和回滚成本。若离线乐观上界低于目标收益，不训路由器 |
| [FreeLong](https://arxiv.org/abs/2612.03576) | 长提示中的证据距离可能比总长度更能解释拒绝 | 固定长度、答案、难度，平移证据到近窗和远端。只在 target 本身能答对时分析 draft 差距。若远处复制型占比低，停止。若信号强，比较 suffix、选取旧 ctx 与 QSA 候选块，分别记重建费用 |
| [Sieve](https://arxiv.org/abs/2612.11674) | 同次追加内多个 query 可复用 FP8 K/V 的加载与转换，复用粒度要适配选块 | 先用现有 overlap 数据，补 200K 末端和 verify 的访存。命中已由 L2 吸收、跨行并集膨胀或排序开销抵消时不做共享版本 |
| [TreeWY](https://arxiv.org/abs/2608.20961)、[StateTier](https://arxiv.org/abs/2612.07603) | 分别处理投机回滚临时状态与静置 recurrent 状态。两者的生命周期不同 | 只有扩展树验证或活动副本确实挤占显存时考虑紧凑回滚。当前优先 exact host marks 的覆盖、确认和恢复。不要为了压缩静置状态改变运行中的 FP32 递推 |
| [MonoMoE](https://arxiv.org/abs/2609.04244) | 小专家批的填充、短 grid 和中间写回可能比算术更贵 | 先画真实路由行数直方图，按 1/2/4/8 行分拣，测 dispatch 至 combine 总跨度。H200 FP8 上的融合结果不能直接替代 Ada 的 IQ 混合码表 |
| [QTIP](https://arxiv.org/abs/2406.11235)、[Shifter](https://arxiv.org/abs/2611.33080) | 分别从 trellis 表示和整数累加布局降低低比特成本。格式、量化器和 kernel 必须联合评估 | 先用同一专家层的向量，比较相同实际字节下输出误差、SASS、有效带宽和小批延迟。若离线旋转、重拟合和激活代价吃掉收益，只保留方法 |
| [自蒸馏锚定](https://arxiv.org/abs/2608.07935)、[Adaptive Entropy-Sparing](https://arxiv.org/abs/2611.11901) | Swift 引用的训练方向涉及控制推理轨迹，不能推导出任意截短也不伤质量 | 在固定预算下记录正确、错误、截断、反复调用与首次正确所需时间。先验证现成模型。20 小时不投入从头复现训练 |

远距离证据的 draft 上下文的空间也要按真实对象计算。若缓存每个 token 的投影后 2,048 维 BF16 ctx，204,800 行约 **0.781 GiB**。若存 5 路 2,048 维 f32 原 tap 则为 7.8125 GiB。前者也超出 G6 新增空间，先在 host 做少量按需重建实验。HX7 丢弃了部分旧段的 ingest，恢复远处证据若要求保存所有投影，必须把取回这些计算的费用重新加入，不能把尾窗和远距离提案的理论收益相加。

### 6.2 已有计划的去重和顺序调整

| 原始输入 | 已经知道什么 | 建议修改 |
|---|---|---|
| [接入](../Qwen4_4090_Integration_Foundation_Plan_20261204.md)、[量化迁移](../Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md) | H-S 容量路线已有多轮后续。旧原型 54.7 s 不能重作当前起点 | 交接页加同版能力表，分别列普通、采样、草稿、工具、改写的资产、质量和限制 |
| [NInfer](../Qwen4_4090_NInfer_Execution_Plan_20261208.md)、[Hybrid](../Qwen4_4090_Hybrid_Exploration_Plan_20261208.md) | read-ahead、共享激活、confidence floor=0.35 已落地。旧固定 k=5 乐观改善仅约 1%，0.45/0.55 有退化 | 只在新的工具/代码/远证据负载或 verify 成本曲线改变后重新评估。不能把已有收益当作待开发红利 |
| [Yasakani、Perence、FlashRT](../Qwen4_LoopedQwen4_4090_Yasakani_Perence_FlashRT_Integrated_Exploration_Plan_20261209.md)、[复核](../inkling-4090-lab-v3.0/research/20261209/ypf-plan-review.md) | INT8、投影融合、多种 GDN 形状已有结果。早期 QSA raw key 回退问题及非对齐拆块问题已有修正 | 变成回归夹具，维持 indexer 部分块和不同 launch 边界的覆盖。不要重复做一次同样的 chunk16 或无证据的 L2 pin |
| [QSA/KV 工程](../Qwen4_4090_SM89_QSA_KV_Engineering_Plan_20261211.md)、[s8at 诊断](../inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/s8at_smoke/K_diag.txt) | 消除乘法的诊断在目标形状上 QK 约省 10.8% 核时间，PV 约 0.9%，按 9.4% 占比算约 1% 与 0.1% 整段量级。删减算术的诊断输出不能用于推理 | 不把 FP8 QK/PV 重写排在前面。仅在新的容量要求、有显著收益的其他功能超预算或访存实证改变时重评 KV4，先量 GDN 和 checkpoint 等其他占用 |
| [路由底座](../Qwen4_LoopedQwen4_Inference_Routing_Foundation_Plan_20261207.md)、[Seppia](../inkling-4090-lab-v3.0/research/20261207/seppia-review.md) | 单 worker、单卡，当前重要的路由是恢复路径、是否需要草稿、输出模式和模型质量 | 先做同会话本地成本决策。跨节点调度、网络 KV、复杂调度器需要真实并发压力或第二工作节点才能成立 |
| [Loop v2.2](../inkling-4090-lab-v3.0/research/20261210/loopedqwen-v22-review.md)、[LQ-V22a 记录](../inkling-4090-lab-v3.0/tools/q4/results/lq_v22a_20261210/STATUS) | 数值路径有正证据，原总门因 32K T3 成本分支 OOM 为 FAIL。16K 旧非 H-S 档 T3 prefill 1.82×、decode 1.64×，上游对 stock xhigh 的能力优势未确立 | 保留 LQ-R03 的短任务配对，先做 T1/T2/stock xhigh。T3 对 trunk 为 15.81/9.62，每步成本要靠约 39.2% 的输出缩短才抵消。对 T1 的 9.38 ms 则需约 40.7%，冷填成本另算。不能将旧 OOM 直接外推到 H-S |
| [Inkling 总方案](../Inkling_4090_Final_Research_Plan_20261130.md)、[自动化平台](../Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md)、[质量方案](../Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md) | 历史路线已积累数值 oracle、复用和独立判题方法。Inkling 的循环次数、SWA、DSpark 和接受分布不同 | 复用证据格式、回放和任务评价。保留 Inkling 作为对照。先解决现有脚本身份和断链，再考虑统一平台 |

**对研究语料的具体使用**。本地 [Shifter 原文](../../../inkling-4090-research-corpus/papers/2611.33080_Shifter_Quantization/shifter-quantization.tex)、[DFlash 原文目录](../../../inkling-4090-research-corpus/papers/2602.06036_DFlash_Block_Diffusion_for/)、[GSQ-RCO 评测](../../../inkling-4090-research-corpus/repos/IST-DASLab__GSQ-RCO-eval/) 和 [GR8](../../../inkling-4090-research-corpus/repos/kindlingai__gr8/) 分别作为整数路径、提案、格式和历史执行策略参照。Swift-Qwen4 与这次 aktor FITQ 使用外部固定版本。旧 TensorFold 里的 Swift-Qwen3.8 或 Inkling 5090 配方不能当作同一资产的验证。

<a id="experiments"></a>
## 7. 怎么判断确实更快、确实更好

**先锁判据，再选模型和实现。** 以下为建议的增补验证，沿用 [XM-00](../inkling-4090-lab-v3.0/tools/xm/xm00_contract.json)、[Q4-16 和 Q4-21](../inkling-4090-lab-v3.0/docs/07_tasks.md) 的既有合同。这里不另立一套任务编号，也不追改 P14、LQ-V22a 的判定。

### 7.1 分成三层，每层有不同的反例

| 要回答的问题 | 参照物、输入和检查 | 淘汰条件 |
|---|---|---|
| 执行器是否正确 | 相同权重、同序列、同分块、相同运算顺序。CPU/逐层参考 → plain → verify → 复用。对齐 token、选块、状态、logits、工具帧。优化前后允许的误差按原合同 | 精确路径任一有效位置不等即定位首分歧。P1 路径单列容差、top-1 间隔和采样。不能用平均 NLL 掩盖状态错位 |
| 表示是否保真 | 同一模型内部逐级比较 BF16、当前 R0、H-S，单独切换 routed、dense、激活、KV 与草稿。Swift 对自己的 BF16 做同样测试 | 缺项、重复、截断、模型或 tokenizer 身份不符直接使比较无效。某域系统退化时保留该域全量差分、错误输出和首偏离位置 |
| 用户任务是否更好 | 相同原文、工具定义、真实测试、超时、调用次数和输出预算。先比较单次成功率，再比较限定时间内成功率及耗时。失败仍留在分母 | 新的错误工具执行、可稳定复现的关键任务退化先阻断推广。小样本打平仅支持扩大验证，不足以宣称等效 |

R0 是历史量化参考，routed 权重取自 RadixArk NVFP4。引擎对 decode 用 f32、P1 预填充用 f16 激活，未照搬上游 W4A4。[H3 对照](../inkling-4090-lab-v3.0/tools/q4/results/h3_gate_20261208/verdict.txt) 附近的台账记录其旧档余量只有 534.5 MiB。先在能装下的**共同**长度比较 plain。R0 无法承载的格子标记容量限制。不得为了凑配对让两臂使用不同截断、不同提示或偷偷把某一边移去 CPU。质量对照允许异卡时，明确运行时和数值差异，耗时另表。

**若 Java 差距复现**，优先沿 E_k → H3 → P 系列查首个恶化阶段。H3 已见 Java 组 1.02773，P12 为 1.02344，不能把主要损失都归给后来的 INT8 激活。按同一份 teacher-forcing 输入逐层取路由前后、专家输出与残差偏差。先测原位还原少数敏感层，按“每增加 1 MiB 能恢复多少保真度、是否修复任务”排序。只用 dev 定位。若整层换回超预算，先把它当定位用的替换实验。只有开发集和独立任务都受益，才考虑局部高精度。以 Base 作为 Swift 的 KL 老师会惩罚有意改变的行为，应分别报告。

### 7.2 小样本筛选与独立确认

1. **先解决冻结版本。** [台账 XM-00](../inkling-4090-lab-v3.0/docs/07_tasks.md) 指向 XM-00b，[合同 e4](../inkling-4090-lab-v3.0/tools/xm/xm00_contract.json) 的多个条目写 XM-00c。按冻结的实际清单和哈希认定。保留 QCB Normalized 12 题 smoke、27/48 深比、[T60 tiny 8 题](../inkling-4090-lab-v3.0/tools/t60/tiny.json)、中文 4、数学 4、T17 16–128K。按题源去重，T60 原有单次、60 秒 agent、30 秒验证、1024 输出和温度 0 的结果单列。LPW07 封存集继续封存。
2. **额外做 32 个任务的风险筛查。** 建议 8 个 Java 修改、8 个 Python/现有 tiny、8 个中文或数学结构化问答、8 个多轮工具工作流。Java 至少含跨文件调用、事务结果、SQL 边界和异常处理，用独立小项目和隐藏测试。工具任务覆盖两种同名字段的不同类型、二选一、无需调用、工具返回无记录再纠错、两轮依赖、重复调用和长历史改写。各类用例预先保存期望输出、允许调用集合及次数、模拟数据和最终状态。外部任务采用隔离、可复原和无外部写入的执行环境。此批仅用来发现大问题，不能替代正式 E4。
3. **长上下文单独设计。** 同一事实放在开头、中部、结尾与最近 2,048 内，加入相近编号、旧值冲突、两文档交叉约束、无答案和更新后旧值失效。长度取 8K/32K/128K/200K。先用多个独立文档，每份只取一组变体做诊断，再按文档成簇。检索核对值与出处，改写核对不能再使用旧状态，工具核对执行后数据库模拟状态。新增 200K 面板独立报告。
4. **把统计单位选对。** 按仓库、文档、目标区间和任务家族先分组，再分 dev、accept、confirm。重复种子和同目标不同前缀留在同组。旧计划按原样复算，新增集独立冻结。贪心固定一次，推荐采样至少 3 个预定种子。报告两边都对、只基线对、只候选对、两边都错的题号和数量，配对差及按独立来源聚类的 95% 区间。种子放在任务内部。小组直接列逐题结果。只在最终选择时开一次 confirm。
5. **提前写下多大差异才重要。** 例如把允许的总体成功率损失设为 2 个百分点，只有候选减基线的单侧 95% 下界高于 −2 个百分点才支持该非劣结论。可接受损失由用途决定，关键工具误执行单独计零容忍。即使 32 个独立任务没见一次新退化，单侧 95% 上界仍是 `1 − 0.05^(1/32) ≈ 8.9%`。若要单独把“新增失败概率”上界压到 2% 以下，零失败也至少需要 149 个独立样本。此计算针对新增失败事件，配对净胜率和相关样本另算。先用试跑的差异率估正式所需题量。20 小时跑不够就保留不确定性。

**上下文和思考共享容量。** 当前 `206848 − 204800 − 9 = 2039`，HX7 首条实际 204,288 时也只有 2,551 个输出位置。32K 思考预算要求格式化输入至多 174,071。64K 则为 141,303。模板、工具定义、历史、工具结果都计入。每轮先算实际 ID，分开记录单轮上限与全任务累计预算。200K 检索与 200K 输入加长思考是两个容量目标。后者若成为真实需求，应先明确扩容、检索压缩或有出处的历史摘要这三者中可接受的质量代价。

### 7.3 性能实验，先测选择，再测内核

主指标用**在给定墙钟时间内得到可验证正确结果的比例**。同时报首个可执行调用、首个有效输出、完成时间、失败及超时、每个正确结果的总 GPU 秒数。后者按 `全部任务 GPU 秒数之和 / 成功数`，零成功标为未定义。用相同时间预算画累计成功曲线，成功样本的时延另报，避免把快速失败计为优势。冷文档、续写、工具、改写和长思考分别列。若尚无真实请求频率，保留多条曲线，不用人为平均得到唯一冠军。

| 测试 | 最小配对与诊断 | 继续条件 |
|---|---|---|
| 重复性与 PFG | 稳定版重跑 A/A。短预热后单列首次 200K，随后 10 对交错的 32K 与 200K 新文档。正式测试只在计时段关闭 profiler。保留 HX8，补第 1.5 节的 6 格，先长档各 2 对筛查 | 先量 A/A 抖动再看净差。若首长请求只在第一个 server 慢，分别隔离重启进程、形状预热、页缓存、时钟。不要把首条事后删掉 |
| 前缀恢复 | 首填 32K 后增长至 200K，增量 64/256/1024/4096，尾改 1、2K、8K、64K。固定输入回放后再放开真实生成。与一次冷填和强制禁用复用对照 | 每次记录最长公共前缀、实际可复用位置、重算 token、恢复等待和额外常驻。只有兼顾状态一致、命中收益和未改写成本才改变默认 |
| 输出长度交叉点 | 同版本同 ARENA 比进程不挂草稿、挂载但请求 plain、挂载且 spec。贪心等长 32/128/256/512/1024/2048，按 room 删非法格。再测自然 EOS。 sampled 单列 | 给出不同历史和输出长度的收支表。选择策略只能用请求到达时已知的特征，不能事后按真实输出挑最快一臂。额外进程、切模型和重建草稿的成本都计入 |
| 采样 | CPU 原路径与候选先回放相同真实 logits，分离 D2H、选择、归一化、RNG、同步。若用精确 top-k，tile 局部取 k 再归并，平分按同一全序。检查极端温度、尾质量和 EOS | 若瓶颈在 CPU，先把候选筛选提前到 exp 之前，后续再测设备归并。若必须改变分布或损害可复现性，单开实验，不进入等价路径 |
| 内核 | 复用 [SM89 原生指令方案](../Qwen4_LoopQwen4_SM89_GPU_Native_ISA_Exploration_Plan_20261206.md) 的真实形状、SASS、寄存器和持续带宽记录。先 TOPK_SEG 单项，再 QSA 双行、IQ3_S 表和小矩阵分派 | 先微基准上界，再同版本整段。已用 PRMT 的 IQ 解码是实际对照。分组 verify、短档、显存和质量门不过就停止。不把多项微基准相加当收益 |

对新增研究建议的筛选线是目标场景整请求下降约 3% 或关键热操作节省有使用意义的绝对时间，并且超过 A/A 波动。终验看配对差的区间、失败数、尾部时延和原有 G/HX 门。此筛选线不放宽既有 0% 或 0.3% 的冻结要求。尾部时延至少从每个目标场景 100 个有代表性的独立会话起步并报告区间。只有约 5 个上尾观测时仍需标明不稳定。交错顺序用平衡的 AB/BA，跨会话重置状态，配对内保持相同文档与输入，控制温度、功率、GPU 并行任务、后台构建和 profiler。保留慢样本及重跑原因。

### 7.4 推荐的交付顺序和回退点

| 顺序 | 产物 | 可以据此做的决定 |
|---|---|---|
| 本机先行 | 原函数负例、损坏帧与错误 worker 的验收、E4 清单、固定 token 与模型身份、采样参考、回执完整性校验 | 判据还会收下已知坏答案时，不消耗 G4 做大批量生成 |
| 29 第一轮 | HX8 交错稳态复测、PFG 缺格、增长型改写及首长请求复测、H-S 和 R0 可共同运行的 E4 小样本 | 决定先投恢复、采样还是精度修复，保留可重放的旧二进制和配置 |
| G4 与本地可并行 | 同精度 Base/Swift 的真任务差分，必要时 BF16 参考切片和 FITQ 可行性 | Swift 无信号就跳过本地替换。质量参考有显著差距时先定位量化，再谈模型选择 |
| 29 第二轮 | 每次只改一个开关，完整回归命中、取消、长档、热追加、工具执行与内存。独立确认集只给入围组合 | 按质量和时延的非支配解保留至多必要的实际配置。若只有一档领先，维持单配置。失败直接恢复上轮资产、二进制和开关，重建会话状态 |

最小回执应能将每个结论回连到一个具体请求。至少保留 run/arm/round、case 与来源组、commit、binary SHA、模型和模板哈希、实际生效配置、请求输入 ID 哈希、复用位置、草稿轨迹、首响应各阶段、完成/失败、验证器结果、内存与输入输出计数。跨进程的 `chatcmpl-2` 会重复，联接键必须带进程批次。默认只归档脱敏结构、哈希与重建来源，含敏感上下文的原文留在原有受控环境。

<a id="g4"></a>
## 8. Colab G4 ｜ 20 小时用在 4090 难以回答的问题上

**建议把大显存留给质量参照、Swift 完整权重与 Blackwell 原生配方。** 4090 负责默认路径、真实显存余量、PCIe、热状态、编译分派与最终性能。Mac 负责准备、验证、索引和分析。三处使用相同的输入清单和评分器，时延按设备分别汇报。

### 8.1 先算是否装得下、是否值得开机

- 本机 `colab version` 为 0.8.1，`colab new -h` 列出 G4。只读 `colab usage` 快照无活动实例，当前消耗为 0 CU/h。按当时可用量，连续预算 20 小时对应**平均每小时最多约 9.97 CU**，预留 10% 则约 8.97 CU/h。这两个数是预算上限，实际单价和可用时长在拿到实例后确认，本文未分配实例。[Colab 官方 FAQ](https://research.google.com/colaboratory/faq.html) 说明资源可用性和运行期限会变化。把 20 小时视作累计上限，可拆分，不能假设一台 VM 连续可用。
- [Google Cloud 的 G4 规格](https://docs.cloud.google.com/compute/docs/gpus/#g4-gpus) 是 NVIDIA RTX PRO 6000 Blackwell Server Edition，标称 96 GB。Colab 实际卡型、可见显存、计算能力、CPU、内存、临时盘、驱动、nvcc 及能否编译扩展均待现场确认。不要按 GCE 实例的 vCPU、RAM 或磁盘配置预留任务。
- **BF16 容量是首个分支。** 官方和 Swift 索引各约 105.84 GiB，已超过这个级别的单卡，另需框架、KV、临时空间和图。若经逐项核对确有 40.96 GB 表可以由后端留在 host，剩余权重粗估 67.70 GiB。host 仍需容纳表、文件映射、反序列化峰值和读取缓存。GGUF 的分片方式不能证明所选 BF16 后端支持这样放置。先做一小段实际 forward 和内存取样，有条件再上长档。
- **磁盘和下载也消耗额度。** 两套全精度约 227.3 GB，另有缓存与可能的转换副本。按实际吞吐 `T = bytes / bytes_per_second` 重新估计，例如持续 50 MB/s 时仅下载两套就约 76 分钟，未含校验、解压和编译。按源文件摘要去重，分臂装载。若本地盘、网络或框架无法支持，改用同一转换器和精度的两个完整量化模型，或只做层级对照。禁止以一边 BF16、另一边低比特的结果解释训练收益。
- **会话预算**按 `min(20 − 已用小时, (当前可用 CU − 预留 CU) / 观测 CU 每小时)` 重算，负值取零。首次运行用入口实报、第一批实际扣量及时间修正估计。若额度只能覆盖部分工作，先保留可验证的成对任务和数据回收。使用公开或合成输入，未经授权的私有代码、生产对话与本机凭据不随测试上传。

### 8.2 最多 20 小时的分段计划

| 时间上限 | 工作和最小交付 | 退出与替代 |
|---:|---|---|
| 1 h | G4 入场检查、固定软件镜像或 wheel 版本、文件摘要、磁盘与网络试读，跑 tokenizer、模板、停止符、工具调用夹具，预估每组耗时 | 先做小片段。若环境无法出可信对照即停，剩余额度保留。不要用整场时间排编译问题 |
| 3 h | 参考路径验证。一个模型一次装载，先短上下文。核实 PLE 放置、内存、最小 logits 参考、长文所需额外空间，记录生效的采样参数 | BF16 不可行则对称降精度。全模型不可行则退到逐层张量与 probe，标注哪些层和序列已覆盖 |
| 6 h | 完整 Base 与 Swift 配对。先 8 个分层样本，按实测每题 p75 时长规划可完成的**整对**数量。相同 xhigh、温度 1、top_p 0.95、top_k 20，先同种子，再拿余量扩题与种子。单列 high 与 off 的小对照 | 若只缩短错误答案、更多超时或工具误用，停止本地替换路线。样本不足保留未决。没有足够预算不宣称复现 Terminal-Bench |
| 4 h | 多轮工具、远近成对检索与长输出。每轮检查实际 room、输入 ID、工具正确性、答案出处与生成预算。保存能在 29 复算的任务清单 | 若两边同样检索错误，先查目标模型、模板和截断。只有 target 正确、draft 低效时才转向远距离提案 |
| 3 h | FITQ 原生可行性。只在已确认匹配硬件/工具链时按固定 pin 检查 4.00 v1.0.3，跑短前缀正确性和与同参考的共同题集，记录实际常驻与模型版本 | 构建或运行不匹配就停止。若评测接口只给贪心 ID，则仅报告该层结论。将余量转给 Swift 独立题，避免同时拉取全部位宽 |
| 3 h | 复核关键差异、换题源或种子、取回结果和必要摘要，留出中断和重建成本 | 已有结论时提前释放。剩余计算量不等于必须用完的额度 |

合计上限 **20 h**。按 6 小时、32 题、两臂、3 种子估算，192 次执行平均只有 **112.5 秒/次**，还没扣掉装载和工具时间。若试跑实际需要 300 秒/次，即便完全无额外开销也只有 72 次，即 12 题 × 2 臂 × 3 种子。在一趟可承载的大小内预先确定题和种子，优先完成相同清单的两臂。大模型切换慢时用分块 AB、BA 顺序，不要求每题重新装载。断开后靠已验收的分块清单续跑，不用遗漏了一臂的结果做配对统计。

### 8.3 三个会改变路线的结论

- **完整 Swift 有稳定净收益**，才进入本地 130 项映射与同 H-S 的差分。完整模型占优、部分替换不占优时，先查遗漏的张量差分、重新量化和模板，再决定是否值得维护独立资产。
- **高精度对照在本地重点任务明显占优**，优先找损失来源。可在 G4 用同一层输入对少量精度组合离线评分，29 验证幸存方案。扫过的 dev 题不再用于确认。跨卡的秒数、SM 占用与最佳 tile 一律不折算。
- **两方向在目标负载都无明显优势**，继续当前 H-S，以 CPU 采样、草稿维护、检查点和选块为主。对 G4 最值钱的负结论是尽早排除大规模移植或训练，保存还能复用的预算。

<a id="evidence"></a>
## 9. 证据、复算与已知缺口

### 9.1 附件索引

| 文件 | 能复核什么 | 尚不包含什么 |
|---|---|---|
| [manifest.json](manifest.json) | 本次审计使用的版本、来源和各附件的 SHA-256 | 独立审核快照，不写回 Lab 的 PACKAGE_MANIFEST |
| [sources.json](sources.json) | 29 初次环境和关键指纹、GitHub blob、HF revision 与文件摘要、FITQ 文件、Swift 130 项名称/shape/分片/相对偏移、论文链接 | 没有 113 GB 权重内容，也没有未下载文件的本机全量哈希。HF 托管摘要按来源理解 |
| [versions.json](versions.json) | HX7、PFG、HX8 的固定脚本、行号与两臂实际选择逻辑。三者的脚本字节 SHA 与 29 读取值相符 | 脚本能证明预期执行路径，不能替代未来每个进程主动上报的有效配置 |
| [hx7.json](hx7.json)、[pfg.json](pfg.json)、[hx8.json](hx8.json) | 29 原文件摘要、STATUS、逐请求裁剪记录。HX 的输出 token 列表按紧凑 JSON 数组序列化后算 SHA-256。首请求按 `lookup_record({"key":"chapter-index"})` 核对 | 不携带原始长文、完整模型回答、工具数据和权重。摘要复算能检查配对与算术，无法从哈希恢复正文 |
| [replay.py](replay.py)、[local.json](local.json) | 归档回放、负例、固定源码函数探针、Git 归档独立校验、现场统计和区间计算所需的部分计数 | 只测选定函数和回执。临时小程序保留所用原函数，缩减外围类型和夹具 |
| [checks.json](checks.json) | 结构检查的 6 条原始错误、大小写冲突、语料对照、游戏仓库检查摘要 | 构建和归档验证不代表完成 4090 模型或业务验收 |

### 9.2 复算步骤

在 CodexGame 根目录执行。要求拥有审计所用 Git 对象、该版 Lab 输入文件及与仓库并列的引擎检出。使用 Python 3.9+ 和支持 edition 2024 的 Rust 工具链，Rust 探针使用本机缓存的 `serde_json 1.0.154` 及其依赖，不下载依赖、不加载 GPU。省略 `--engine` 可只做 Python 与 Git 部分，这时结果缺少 rust 节。HX6 的判定代码在运行前核对固定哈希，合成输入仅写临时目录。

```bash
set -o pipefail
audit=docs/Qwen4_4090_Audit_20261212
python3 -IB "$audit/replay.py" --engine ../inkling-4090-engine | cmp - "$audit/local.json"
python3 -IB - "$audit" <<'PY'
from pathlib import Path
import hashlib, json, sys
root = Path(sys.argv[1])
for item in json.loads((root / "manifest.json").read_text())["attachments"]:
    data = (root / item["file"]).read_bytes()
    assert hashlib.sha256(data).hexdigest() == item["sha256"], item["file"]
print("Audit attachment checks passed")
PY
```

**怎样复核现场**。用 [HX7 固定脚本](https://github.com/lkyprogramer/CodexGame/blob/d5ddcd43/docs/inkling-4090-lab-v3.0/tools/q4/q4_hux7_gate.sh) 中的 arm/round 分文件，确认 STATUS 中的 package、F、F0 与脚本指纹后，在同一对文件里将 `ux.id` 联接到 `reqlog.request_id`，限定 `request_end` 且 `data.phase=worker`。排除短预热，要求每条客户记录恰有一条对应 worker 记录。按实际输入、上限、结束原因与目的分组。PFG 使用 tag 区分两条冷文档，按 `req=cold` 取首请求。在线运行目录可能随独立实验清理，优先使用对应归档并比对来源哈希。回放脚本不登录 29。

### 9.3 实际检查结果

| 检查与工作目录 | 结果 |
|---|---|
| 本文复算，在仓库根执行上面的 `replay.py --engine` 与 `cmp` | 一致。原函数探针复现 F1、F4、F5 和容量边界，HX6 负例得到 HX1–4 PASS。这个 PASS 是验收缺陷的证据 |
| Lab 根执行 `python3 -IB tools/corpus_evidence.py` 和 `python3 -IB research/corpus/replay_20261202.py` | 通过。前者检查 98 文件、7 批次，后者复算原有的 12 月 2 日研究结果 |
| Lab 根执行 `python3 -IB tools/corpus_evidence.py --compare-with /Users/luo/Documents/github/inkling-4090-research-corpus` | 失败。全量目录第八批 `20261207_qwen4_ir_review/manifest.json` 缺当前脚本能识别的非空回执或摘要表。包内通过只能证明已收录的部分可校验 |
| Lab 根执行 `python3 -IB tools/check_package.py` | 失败。当前目录与从基线单独展开的副本都报 6 个日志链接缺失。没有因这篇新文档增加 Lab 断链 |
| Lab 根执行 `shasum -a 256 --quiet -c PACKAGE_MANIFEST.sha256`，另用回放脚本直接读 Git archive | 本机展开副本的 `C_L.json` 失败，Git 归档 5,057 条均通过。原工作区已有同名大小写冲突导致的差异，未覆盖 |
| CodexGame 基线的隔离构建目录执行 `pnpm typecheck`、`pnpm lint`、`pnpm test`、`pnpm test:integration`、`pnpm build` | 均通过，单测 40，集成 2。工作区无依赖，默认 pnpm 10 与锁文件不合，改用本机缓存的 pnpm 8.15.9 执行 `install --frozen-lockfile --ignore-scripts --fetch-retries=1` 和上述脚本。保留已有 Phaser 大 chunk 警告 |

隔离构建只展开 `b654ee75` 的 apps、packages、data 和构建所需根配置。未在用户检出中安装依赖。正文链接指向本地兄弟项目的部分要求相同目录排列，远端脚本链接要求相应仓库读权限。论文链接及模型卡用于定位原始主张，外部成绩均未经本次独立复现。

**没有执行的部分**。没有构建完整引擎、运行 CUDA 或注入故障，没有发推理请求、修改系统、服务、锁文件、远端任务或台账。没有启动 Colab 或下载完整模型、执行 FITQ、验证 BF16 等价或重跑 E4。29 上在此期间独立产生的结果均标注来源。结论可用于安排下一轮实验，现有证据还不足以指定“质量最优”的最终模型或给出稳定 p95 承诺。
