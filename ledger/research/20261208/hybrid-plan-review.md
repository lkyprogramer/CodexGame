# Qwen4 Hybrid 探索方案（GPT，2026-12-08）评审

- 评审对象：`/root/github/CodexGame/docs/Qwen4_4090_Hybrid_Exploration_Plan_20261208.md`（1032 行，已全文读完）
- 核对基线：fork `/root/github/tmp/q4wt`（q4-m0，HEAD `94122c5`）；Lab 台账 `docs/inkling-4090-lab-v3.0`，CodexGame HEAD `df8cf49`（含 v3.0.258–260，比原文审计的 `ec73388`/v3.0.257 新 3 个版本）
- 外部来源：arXiv 摘要和 HTML 正文、HF 模型卡和 config 页面（WebFetch），SpecForge 用 `gh api` 读取。未下载权重，也未运行任何代码
- 标注：[事实] 有文件:行号或数据；[推断] 由事实推导；[待验证] 需要实测或无法读到
- 路径缩写：`W` = `/root/github/tmp/q4wt`；`L` = `/root/github/CodexGame/docs/inkling-4090-lab-v3.0`；`Q` = `L/tools/q4`

---

## 0. 结论

**建议：HB-00 缩减成“零代码诊断版”后有条件执行；HB-01 及以后（G/S 训练、只读 KV 合同、新 kernel）现在不做。**

理由：

1. **H-S 和 R0 的接受率差距不是系统性的，不能作为立项依据。** [事实] 两臂轮数（H-S/R0）：a1 28/36、a2 40/35、a3 62/53、l 43/45、L 74/68。H-S 有 2 个提示更好、3 个更差，轮数几何均值只多约 1.6%（`Q/results/cap2_20261208/cmp.txt`；`L/docs/07_tasks.md:1514`；`Q/results/h2c_20261208/h2c4_smoke/cmp.txt`）。[推断] 差距主要来自两个目标生成的轨迹不同。“追回 74 对 68 的差距”这个目标不成立，HB 只能凭草稿本身的绝对余量立项。
2. **长上下文没有出现草稿崩塌，G 的主要动机不成立。** [事实] H-S 每轮交付 token μ：a1 6.82、a2 4.78、a3 3.08、l 4.44、L 204,800 为 3.45。200K 的 μ 落在短提示的范围内。DFly2 模型卡写的是“自带全缓存的 DFlash 超过 32K 后降到 1.08 token/步”，本项目没有出现这种情况。[推断] 原因之一是草稿的 tap 36 就是目标第 35 层（QSA）的输出，已提交位置的远端检索结果已经通过 fc 特征进入草稿。只有一个 200K 样本，所以算推断。
3. **S 的论文先验偏弱。** [事实] DSpine v2 正文中，相对 DFlash2 的接受长度只高 +10.0%（Qwen3-8B，T=0）和 +5.4%（Qwen3-4B）；吞吐 +11.1% 和 +6.5%。这是整个草稿重训、B16、包含 last-write refinement 的结果，而 refinement 单项就占约 6.6–7.1% τ。原文的 S 明确不加 refinement，只在冻结的 DFlash2 上训注入头，且用 B8。[推断] 增益很可能只有几个百分点，难过原文自设的 ≥+10% 门。
4. **请求级收益小。** [事实] 冷启动 200K、输出 256 时，prefill 57.9 s，decode 约 1.32 s。[推断] decode 即使提速 5%，整请求也只快约 0.1%。收益要等 Q4-18 前缀复用或长输出场景才有意义。
5. **HB-00 的核心问题用现有工具就能回答。** 包括拒绝发生在哪个位置、是候选召回不足还是 selector 选错、远端上下文是否是瓶颈、旧索引是否稳定。预计不到 1 GPU·h，不需要改 fork（见 §4）。它的产出对主线也有用：判断 selector 校准、动态 k、H-S 与 R0 差距的真伪。

---

## 1. 文中关于项目现状的论断核对

### 1.1 正确的论断（关键项）

| 原文论断 | 核对 | 证据 |
|---|---|---|
| 17.9 ms 是整轮摊销，不是纯 verify | [事实] 正确。台账把它写成“每轮 verify 用时”，标签有误 | `Q/q4_h2c4_smoke.sh:74` 计算 `decode_ms/(len(tokens)-1)`；`07_tasks.md:1818` |
| 汇总脚本的 prefill 读的是 `plain.prefill_ms` | [事实] 正确，而且 C1 的“首 token 时间比 R0 少 42%”也用了这个字段（见 §1.3） | `q4_h2c4_smoke.sh:74`；`Q/q4_cap1.sh:53`；`07_tasks.md:1820` |
| 草稿 KV ring 为 F32；矩阵可按 `ASTRAL_Q4_DRAFT=q8` 加载；codebook 保持 BF16 | [事实] 正确 | `W/crates/model/src/qwen4/draft.rs:145-152, 209-213, 223-229` |
| ring = max(window+block, tmax)，约 20.08 MiB | [事实] 正确：2×5×2056×256×4 B | `draft.rs:223` |
| 层末 hidden 是延迟相加的 res+cbuf | [事实] 正确 | `draft.rs:369-370, 380-390` |
| release 配置：5 层/2048/6144/16q/2kv/128/B8/窗口 2048/卷积核 2/rank 256/top-16 | [事实] 正确，与 HF config `cb9d9b2` 一致 | `W/crates/model/src/qwen4/draft_ref.rs:853-894` |
| tap `[19,…,35]` 只移位一次，读 visits `[20,…,36]` | [事实] 正确 | `W/crates/model/src/qwen4/plan.rs:46-50`；`draft_ref.rs:871-887` |
| `kept/nkept/scores` 是各 QSA visit 共用的 scratch | [事实] 正确 | `W/crates/model/src/qwen4/session.rs:746-748, 2431` |
| kept 按 block ID 升序排列，不是按分数 | [事实] 正确 | `W/crates/kernels-src/cu/qwen4.cu:516-574` |
| sparse reader 用 `pos+row` 同时作为 query 位置和可见终点，并自动带尾部 | [事实] 正确 | `qwen4.cu:594-601` |
| state-only commit 只重做 GDN/PLE，不重跑 QSA 索引 | [事实] 正确 | `session.rs:1548-1573, 1595-1643` |
| 草稿挂载时 dump 和 dump_kept 被拒绝 | [事实] 正确 | `session.rs:2267-2268` |
| Loop 方案下拒绝 attach_draft | [事实] 正确 | `session.rs:1649-1650` |
| temperature>0 走 plain 主机采样 | [事实] 正确 | `W/crates/api/src/qwen4engine.rs:3-5, 159-175` |
| Q8 草稿 824→586 MiB；MTP 深度 2 慢 36.4%；Q4-13D DEFERRED；动态 k 上界约 5% | [事实] 正确 | `07_tasks.md:1516, 936, 939/951, 973` |
| H3 数据：G6 余量 5300.5 MiB（R0 534.5）、288/288 | [事实] 正确 | `07_tasks.md:1812` |
| Q8 草稿权重约 519.69 MiB，其中 codebook 242.5 MiB | [事实] 算术正确：BF16 草稿 `draft_weight_bytes`=801,018,880，扣掉 codebook 后矩阵约 273M 参数，×1.0625 B 再加 codebook | `Q/results/q4_13_20261206/S_a1.json` |
| P1 默认 off；nt>8 时切换数值路径 | [事实] 代码默认确实是 off（`W/crates/kernels/src/ops.rs:807-815`），nt>8 的切换见 `session.rs:2337, 2467`。但部署臂设置了 `ASTRAL_P1_PREFILL=all`（`Q/q4_h4_gate.sh:34`），所以 B16 的 verify（t=16）会进入 P1/f16 MMA 路径，原文对 B16 的警告比它写的更实际 | 同左 |

原文的推导算术也逐项复核过，全部正确：§3.2 门槛表、§3.3 请求级表、§3.4 回本、§5.2 G 参数 4,194,304、§5.3 `P_inj`（1,990,720 / 4,030,592）、code 表 60.625 MiB、§6.3 staging 32 KiB、§8.6 存储表、每个 anchor 的 KV 4.06 MiB、100 万 anchor 3.87 TiB。

### 1.2 错误或不准确的论断

| 原文论断 | 问题 | 证据 |
|---|---|---|
| §3.1：H-S “实际返回 256”、R0 “259”，μ=258/68，R0 的 C=17.96 ms | [事实] 有误。spec JSON 的 `tokens` 被截断到 `--n`，两臂都是 256。259 是日志里的 `produced`。所以两臂的 spec_ms 分母都是 255，R0 的 C 应为 4.734×255/68=**17.75 ms**；R0 末轮多算的 3 个 token 的时间也计入了 spec_ms。结论（每轮成本相近，H-S 17.90 对 R0 17.75，差 0.8%）不变 | `W/crates/cli/src/main.rs:1283, 1299-1302`；`h2c4_smoke/STATUS` |
| §1.4 / §11.1：“H-S 更大 tmax + DFlash2 仍在排队”；“超过 4096 门的空间是 1204.5 MiB” | [事实] 已过时。C1（v3.0.258）已测：tmax 1024 时结束余量 4664 MiB，峰值 19,446 MiB。H4（v3.0.260）把 tmax 1024 冻结进部署配置门，并要求 G6 在 tmax 1024 下 ≥4096 MiB。**可用于新模块的余量只剩约 568 MiB** | `Q/results/cap1_20261208/cmp.txt`；`07_tasks.md:1820-1822`；`q4_h4_gate.sh:4-12` |
| §2.1：“DSpine v2 的代表结果是 Qwen3-8B 上相对 DFlash 的改善” | [事实] 引用没错，但漏掉了最相关的对照：论文正文有 DFlash2 基线，DSpine 相对它只高 +10.0%/+5.4% τ、+11.1%/+6.5% 吞吐。摘要里的 23.3% 是相对 DFlash 的。这一遗漏会抬高 S 的先验 | arXiv 2609.36173v2 HTML（Table 1、§5.3、Table 2 消融） |
| §11.4：HB-00 需要 1–3 人日、2–6 GPU·h | [推断] 高估。核心诊断用现有 CLI 和 CPU 脚本即可完成，见 §4：≤1 GPU·h、约 1 人日 | §4 |
| §4.1：“当前 dump_kept 与附加 draft 互斥，因此需要新接口” | 互斥属实，但 HB-00 不受影响：索引稳定性可以在不挂草稿时用 `--kept-only` 导出；草稿质量可以用 `--sweep` 测。只有训练数据捕获才需要新接口 | `main.rs:171-252`；`main.rs:1190-1230` |

### 1.3 原文没提到、但影响判断的事实

- [事实] **spec prefill 一直没有汇总。** C1 的“tmax 1024 下首 token 比 R0 少 42%”比较的是不挂草稿的 plain prefill（`q4_cap1.sh:53`）。挂草稿后，每次 launch 都要复制 taps，并把草稿 ingest 跑一遍（`session.rs:1484-1485`、`draft.rs:315-336`，ingest 用 `gemv.launch_ids` 处理 tmax 行）。[待验证] 200K 的真实 spec prefill 在原始 JSON 的 `spec.prefill_ms` 里，可以从 4090 上的原始结果读出，不需要重跑。
- [事实] **每轮的分项计时已经在落盘。** `qwen4-spec` 的每轮记录包含 `accepted`（不含 bonus）、`draft_ms`、`verify_ms`、`commit_ms`（`main.rs:1278-1279`）。存活曲线和成本分解都不需要新接口。
- [事实] **R0 的存活曲线已经有了**（Q4-13 旧二进制，`Q/results/q4_13_20261206/q13.json`）。P(A≥1)：a1 0.97、a2 0.79、a3 0.79、l 0.82；P(A≥2)：0.85/0.65/0.50/0.71。第一位的拒绝率是 18–21%。MTP 深度 1 的首位准确率更高（0.854/0.854/0.959，见 `07_tasks.md:950`），这条路线已由 Q4-13D D0 评估，乐观上界 1.052，已经 DEFERRED。
- [事实] **每轮成本 C 是 plain 单步的 2.0–2.25 倍。** H-S（cap2）：a1 15.7 ms、a3 16.0 ms、L 17.8 ms；plain 单步 a1 7.0 ms、204,800 约 8.9 ms。[推断] G/S 每轮新增大约 0.1–0.2 ms（几个小 GEMV、一次读约 2048 行的 FP8 稀疏注意力、十几个 launch），只占 C 的 1% 左右。约束收益的是 μ，不是 ΔC；原文 ΔC 表取 0.5–3 ms，偏保守。
- [事实] **4090 上没有 GPU 训练环境。** `venv-q4` 里是 `torch 2.15.0+cpu`（`Q/README.md:3`）。SpecForge 源码树只读使用过（`Q/README.md:55`）。原文完全没有估这部分环境成本。

---

## 2. 外部论据核对

| 来源 | 原文用法 | 一手内容 | 结论 |
|---|---|---|---|
| DSpine，arXiv 2609.36173 v2（2026-10-10） | 方向先例，不作收益预测 | 对 DFlash：Qwen3-8B T=0 均值 3.77→4.82（+27.8%），吞吐 +23.3%。**对 DFlash2：4.39→4.82（+10.0%）、4B 为 4.50→4.75（+5.4%），吞吐 +11.1%/+6.5%。** 全部基线用同一 ShareGPT（目标重生成）重训，5 层、B16、6 个 epoch。只去掉 refinement 时 τ 降约 6.6–7.1%；注入单项没有消融 | [事实] 原文定性正确，但漏了 DFlash2 对照。对“冻结骨干 + B8 + 无 refinement”的 S，[推断] 预期远低于 +10% |
| DFly2，arXiv 2611.34776 v1（2026-11-25） | 共享 KV/索引的机制来源 | 草稿层读成对目标层的 KV 和索引，无独立缓存。提前一步的选择在 DS-V4.1-Flash 上覆盖约九成。相对较强基线：一般负载 +3.9–10.5%，长上下文/agentic +10.0–31.5%。目标模型为 DS-V4.1-Flash、GLM-5.3-Flash、Hy4-flash | [事实] 原文引用正确。注意这些目标都是全层稀疏注意力；Qwen4 只有 10/40 层是 QSA |
| AngelSlim/Hy4-flash-DFly2-B6 模型卡 | “官方也有最后层 hidden 注入和逐槽修正” | 3 层 MoE 草稿，与目标 DSA 层 33/37/41 配对；“最后层 hidden 与 anchor 融合后门控注入 anchor 槽”；逐槽 hidden 修正、上下文注意力和门控前缀注意力。数据 7.42B token，训 3 个 epoch，序列长 32K，Muon | [事实] 正确。也说明完整 DFly2 的训练量在本机不可复现 |
| dymoo/Qwen4-35B-A3B-DFly2 | 社区负面结果 | B6，v2 τ=2.115（T=0）；8 个提示，最长 6,784 token；2026-12-05 宣布转向 DFlash2；原话是 “QSA-only KV reuse leaves the drafter blind to 75%”。训练：1×A100，共 41.8M token，累计 9.5 GPU·h | [事实] 原文描述准确。另一个数据点：单卡小预算训出的 Qwen4 稀疏共享草稿，τ 明显低于我们 DFlash2 的 μ 3.1–6.8 |
| dymoo/Qwen4-35B-A3B-DFlash2 | 未引用 | 2026-12-05 时还在训练，没有发布权重，也没有接受率（top-k 32、tap [1,10,19,28,38]） | [事实] 目前没有可直接替换的社区 DFlash2；以后发布了可以作为零代码 A/B 候选 [待验证] |
| SpecForge PR #1038 | DSpine 训练修复 | “fix(dspine): correct training objective and add online example”，2026-11-19 合入，内容是 loss 归一化、refinement CE/L1 分别归一、alignment warmup 默认值 | [事实] 正确。`daeb05c` 包含它（compare：ahead 365，behind 0） |
| `adjacent_injection.py` @daeb05c | 参数结构与初始化 | readouts L×(h→r)、writes L×(a→h)、共享 message/receiver_gate/predecessor_gate（r→a）、bias a。write、predecessor_gate、bias 初始化为零。缩放是 RMS(hidden)。读出来自更新前的 hidden | [事实] 原文 §5.3 的公式、初始化和“更新前读出”全部正确 |
| `transfer_space.py` @daeb05c | C 的构造 | 行归一→中心化→协方差取前 r 个特征方向→白化→再归一；readout 用 PCA 方向初始化 | [事实] 正确 |
| RadixArk DFlash2 config（`cb9d9b2`） | 草稿结构 | 与 fixture 完全一致 | [事实] 正确 |
| Qwen4 config（`a356675`） | QSA 结构 | 40 层，30 层 linear、10 层 full，interval 4；head_dim 256，kv 2，partial 0.25（64 维）；indexer budget 2048，compress 4 | [事实] 正确；visit 35 是 QSA 层（l mod 4 = 3，`Q/README.md:50`） |
| SpecForge DFlash2 概念页 | 机制 | 分组动态因果卷积（恒等初始化）；selector 只能在 top-k 候选里选，候选外的 token 救不回来；没有给出数值 | [事实] 支持 HB-00 的分流：候选召回不足时 selector 校准没用 |

---

## 3. 收益模型评估

**公式与口径合理，但输入和先验需要修正。**

- [事实] `S=(μ1/μ0)(C0/C1)` 和“整轮摊销不能拆开再加”的口径是对的。分母问题见 §1.2，R0 的 C 应为 17.75 ms，影响不大。
- [推断] **ΔC 不是瓶颈，μ 才是。** G/S 的新增开销约占 C 的 1%。在 L 上吞吐要 +10%，μ 需从 3.45 升到约 3.83，约 +11%。
- [推断] **μ 的先验偏低。** S：论文在同数据完整重训、B16、带 refinement 时，对 DFlash2 才 +5.4–10%，冻结骨干的 B8 适配器保守看 0–5%。G：H-S 在 200K 下 μ 并不比短提示差（§0 第 2 条），DFly2 的长上下文增益前提在这里没有出现；Qwen4 只有 QSA 层的 KV，而且第 35 层的检索结果已经经 tap 36 进入草稿。
- [事实] **理论上限：** L 上 μ 最大 8，C 不变时最多快 2.32 倍。实际可优化的部分集中在第一位拒绝（18–21%）和第 2–3 位的条件拒绝。
- [推断] **请求级：** 冷启动 200K、输出 256（prefill 57.9 s + decode 1.32 s）时，decode +5% 只让整请求快约 0.1%。原文 §3.3 的判断（只有长输出或前缀复用后才有价值）正确。Q4-18 落地前，HB 的请求级收益基本为零。
- **对比同等投入的其他选项**（原文 §13 也列了）：动态 k 上界约 5%（`07_tasks.md:973`）；selector 校准如果确有空间，成本更低。还有 verify 与 propose 的成本侧，见 §8。

---

## 4. HB-00：值不值、要多少 GPU、能否复用工具

**值得做缩减版。** 不改 fork，不训练，不新增接口。GPU 总量约 0.5–1 GPU·h，人力约 1 人日（只写 CPU 端分析脚本，在 4090 的 CPU 或其他机器上跑，不在控制机上跑）。

### 4.1 最小第一步（按顺序，全部只用现有入口）

1. **复用 H4 的 G5 产物（0 GPU）。** H4 门会生成 S a1/a2/a3/l 和 L 204,800 的 spec JSON（hfad 臂，tmax 1024；`q4_h4_gate.sh:59-60`）。只需在清理原始文件前保留这几个 KB 级的 JSON，就能得到：每轮 `accepted` 的存活曲线、`draft/verify/commit_ms` 分解，以及 `spec.prefill_ms`（补上 §1.3 的 TTFT 缺口）。如果已经删了，重跑 5 个提示约 6–8 分钟（参照 h2c4 STATUS 的耗时）。
2. **固定轨迹 sweep 对照（约 15 分钟）。** `qwen4-spec <target> <draft> <out> --sweep <first> @<prompt+H-S greedy 流>`，H-S 和 R0 各跑一次，覆盖 5 个提示（`main.rs:1190-1230` 输出每个 anchor 的 path、cands、logits 和 selector scores）。CPU 端计算：
   - 第一处失败位置 j 上，真值是否在 top-16 中。[事实] j 之前路径等于真值，所以第 j 行的 scores 正是在真前驱下算的，可以直接判定是 selector 选错还是候选缺失；
   - 同一文本流下 H-S taps 和 R0 taps 的匹配长度差。这样去掉了轨迹差异，能直接回答“量化特征是否损害草稿”。
3. **窗口敏感性（约 15–20 分钟，只改配置）。** 复制草稿目录，只改 `config.json` 的 `sliding_window`（DraftSpec 从 config 读取，见 `draft_ref.rs:129`；ring 和 kernel 都按 window 参数化，见 `draft.rs:223`、`qwen4.cu:1059-1060`），在 l 和 L 上跑 512/1024/2048/8192。缩小窗口是干净的探针：如果 μ 几乎不变，说明草稿连局部远端都没在用。扩大窗口超出训练分布，结果只作方向参考。显存：8192 窗口的 ring 约 84 MB。
4. **索引稳定性（约 2–5 分钟）。** 不挂草稿，运行 `qwen4-gpu <dir> <out> --dump-layers 35 --kept-only --tmax 1024 @doc_65536（或 204,800）`（`main.rs:171, 252`），在 CPU 上对 i=0..7 计算 kept(P−1) 对 kept(P+i) 的召回。这是 DFly2“提前一步覆盖约九成”在 Qwen4 上的对应指标，可沿用 `q4_kept_recall.py` 的解析代码。

### 4.2 停止或继续条件（运行前冻结）

| 检查 | 停止（记 NO_BENEFIT 或不立项） | 继续的最低信号 |
|---|---|---|
| 第一处失败时真值在 top-16 中的比例 | <30%：selector 校准上限低，A1-selector 不做 | ≥50%：只立 selector 校准（gate 落盘需改 1 行 CLI，属下一步） |
| 同文本流下 H-S taps 对 R0 taps | 匹配长度差 <3%：H-S/R0 差距是轨迹噪声，不立“量化校准” | ≥5% 且方向在各提示一致 |
| 窗口 2048→512 | l 和 L 上 μ 变化 <2%，且 8192 的增益 <3%：远端上下文不是瓶颈，G 不立项 | 缩小窗口明显掉 μ，或扩大窗口在 L 上 ≥5% |
| kept(P−1)→kept(P+i) 召回 | 均值 <0.8：G 的旧索引前提不成立 | ≥0.9（必要条件，不是充分条件） |
| 汇总上界 | 以上可修复部分合起来，L 上 decode 吞吐乐观上界 <10%：HB 结案 | 某一项上界 ≥10%，且 Q4-18 已定义状态边界 |

---

## 5. 训练路线（单卡 4090、主机 64 GB）的可行性与成本

- **显存：** 分阶段可行。[推断] 目标占 17–19 GB，不能与训练同驻（原文 §9.2 正确）。单独训练时，草稿矩阵 BF16 约 0.55 GB、codebook 0.24 GB、LM head BF16 约 1 GB，加适配器和小 microbatch 激活，24 GB 内能装下。[待验证] 64 GB 主机内存未核实。
- **环境：** [事实] 4090 上只有 CPU 版 torch。需要另装 CUDA torch 和 SpecForge 依赖，占几 GB 磁盘，还要与 4090 上的生产服务协调 GPU。原文没有计入。
- **数据：** S 只需要 tap 特征。[事实] 不挂草稿时可以用 `qwen4-gpu --dump-layers 20,24,28,32,36` 导出 attention 输入（`session.rs:2114`），但它会把整段 streams 收进主机内存，只适合短到中等长度的提示。G 需要导出 QSA KV，没有现成工具，必须改 fork。
- **规模先例：** [事实] dymoo 在 1×A100 上用 9.5 GPU·h、41.8M token 训练，τ 只有 2.1；AngelSlim 用 7.42B token 训了 3 个 epoch；DSpine 是完整重训 6 个 epoch。[推断] 4090 的 BF16 张量算力约为 A100 的一半，同等训练要 20–40 GPU·h。原文 100K–1M 唯一位置的 pilot 只能验证“能不能学”，不足以超越专业训练的 DFlash2。
- **成本：** 原文估第一个单模块 10–21 人日、14–42 GPU·h。[推断] S 约 2–3 周（环境、捕获、trainer、Rust 推理、对拍）；G 约 4–6 周（新 cross reader kernel、publication 合同、生命周期测试），并且要改 target 的 QSA 热路径。按 §3 的先验，期望收益是 decode 0–5%，投入产出比不划算。

---

## 6. 与主线的冲突

| 冲突点 | 说明 |
|---|---|
| GPU 串行队列 | [事实] H4 门（v3.0.260）已冻结并在跑，之后是 M5（Q4-18）和 M6（Q4-16，`07_tasks.md:1240-1241`）。HB-00 缩减版可以插在空档；HB-01 以后要占 14–110 GPU·h，会直接推迟 Q4-18 和 Q4-16 |
| 代码热路径 | publication 和 staging 要挂在 `idx_select` 之后（`session.rs:2431`）和 commit 成功路径上（`session.rs:1548-1573`），这里正是 target 的逐位门（G5、selftest 288/288）和 Q4-18“每轮结束状态边界（QSA、GDN、PLE、草稿）”（`07_tasks.md:1827`）要改的位置。[推断] 任何 HB 代码都应等 Q4-18 的边界设计落地后再复用，不要另起一套 epoch/generation |
| 显存 | [事实] 部署配置 tmax 1024 下，超过 4096 门的余量约 568 MiB（`cap1 cmp.txt`）。S 的 code 表 60.6 MiB 加 G 约 8 MiB 放得下，但会和 Graph、workspace 等其他用途争这部分余量 |
| 基线漂移 | H4 引入 M4-C（`ASTRAL_Q4_DENSE_MMA=f16`，有损），目标 token 可能变化。HB-00 必须用 H4 结案后的部署配置；原文 §10.1 已经提醒 |
| 台账口径 | `07_tasks.md:1818` 把 17.9 ms 写成“每轮 verify 用时”，C1（`07_tasks.md:1820`）的 TTFT 结论用的是 plain prefill。建议主线在下一次台账更新时顺手更正，不需要专门跑实验 |

---

## 7. 原文中值得保留的部分

- §6 的只读已提交 KV 合同（query 位置与可见终点分开、整块与尾块分开、只发布 row a、epoch 失效）和 §6.5 的负控测试族，技术上准确，可以直接作为将来任何“草稿读目标状态”方案的规格。也可供 Q4-18 的状态边界设计参考。
- §5.4 的 A1 和 A1-cont 等预算对照、§8.4 的六种计数、§10.4 的 token 与时间口径，都是防止误把收益记给新结构的必要设计。
- §3.3 的请求级公式，以及“冷启动 200K 短输出主要受 prefill 支配”的判断。

---

## 8. 附：与“极限性能”更直接相关的观察（不属于 HB，仅供排期参考）

- [事实] 每轮 C 约为 plain 单步的 2.0–2.25 倍。Q8 稠密 GEMV x8 verify 每次 32.8 µs，x1 decode 每次 15.7 µs（`07_tasks.md:1819`）。[推断] x8 路径并不完全受带宽限制，verify 的稠密部分和 MoE 的 slot 扇出是每轮成本的主体，在这里降成本对所有接受率都有效。[待验证] 需要先用 nsys 做一次 verify 和 propose 的分解：现有每轮 `draft_ms`、`verify_ms` 已能给出粗分，旧二进制的模型是 draft 2.15–2.42 ms、verify 7.95+1.10×行数 ms（`07_tasks.md:971`）。
- [待验证] 草稿 propose 中，248,320 词表的 LM head 跑 7 行可能是最大的一项（`draft.rs:394`），可在同一次 nsys 中确认。
