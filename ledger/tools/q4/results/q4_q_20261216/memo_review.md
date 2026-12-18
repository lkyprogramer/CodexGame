# GPT Q 阶段备忘录的核实（v3.0.450，2026-12-16）

对象：CodexGame 仓库 `docs/Q阶段Loop外部调研与验证方案_20261216.md`（提交 94bd6c35）。外部来源由两个只读子代理打开一手原文逐条核对；仓库、代码和 4090 上的说法由我核对。

## 仓库与代码

| 说法 | 结论 | 依据 |
|---|---|---|
| T1/T2/T3 为 40/56/72 次 layer visit，core 为 [12,28) | 对 [事实] | fork plan.rs 测试 `looped_visits_and_slots`：`40 + 16 (T - 1)` |
| T2 与 T3 按各自计划折叠门控，不能截 T3 中间态当 T2 | 对 [事实] | loop_ref.rs `folded_tanh_slots`：T2 折 (0,0)，T3 折 (0,1)/(1,0) |
| 循环计划拒绝 draft/REUSE、不走 graph | 对 [事实] | qwen4engine.rs、session.rs 的 `graphable` 条件 |
| loop 退回 f32 prefill，等栈 stock 须核对实际分派 | 对，且已实测 [事实] | Q0a：生产环境下 passes=1 与 stock 28 条中 24 条不同；session.rs 的 `PF_F16S` 只在 `lw.is_none()` 时启用。Q0c 去掉 `PF_F16S` 后 28/28 相同。HC_IRMS 的跨层融合也只在非循环时启用，但 I0 通过，说明它逐位相同 |
| 混合头需要 DRAFT_VOCAB | 对 [事实] | Q0a 第一次启动报 `ASTRAL_Q4_HEAD=hybrid needs ASTRAL_Q4_DRAFT_VOCAB` |
| runner 的 think 固定 high、续跑只按题 ID 去重 | 对（已改） | evalset_run.py 新增 `--effort`、`--rep`、`nothink`、`direct`；Q1 每个 (设置, 臂, rep) 写独立文件 |
| T3 每 token 1.9×，回本线 52.6% | 对无草稿 stock 成立；对部署配置要严得多 [事实] | Q0c：无草稿 stock 230 tok/s，T2 155，T3 121（1.90×）；部署配置（带草稿）约 640 tok/s，T3 慢 5.3×，同墙钟回本要求 T3 的输出 token ≤ stock 的约 19% |
| 计划写"6 臂"，§4.2 实列 7 臂 | 对 | Q1 实际臂：S（三个种子，派生三票多数 V3）、T2、T3、E（部署配置升一级思考）。"验证器换种子重试"与"错误反馈修复"在 F1–F3 上只能用判分器本身做验证，等于泄露答案，不设 |

## 外部来源

| 来源 | 结论 | 备忘录漏掉或写错的限定 |
|---|---|---|
| loop-dynamics-audit（v2.2 状态解剖） | 数字对：78 篇、267,793 token；换状态保留 61%，交叉拟合温度保留 74% | 被测对象就是我们用的 v2.2 adapter（底座 Qwen4-35B-A3B）。整个循环的 NLL 增益只有 0.0167 nats；T3 与 T2 无差；MMLU 969 题无变化；自有状态比他人状态多贡献 39%（不是完全无用）。3/6/9 周期出自另一份 Inkling-2-Mini 对比文件，不在这份里 |
| Depth Without Composition（2612.17704） | 核心结论对：多循环提高单跳，条件两跳不超过 dense 基线 | 它测的是参数内事实组合，不是上下文内干预（原文明确区分）。交换循环态翻转 ≤1.8%，交换前缀态 40–49%；只测 1.4–3.5B base 模型 |
| Autonomous Self-Optimization（2612.19950） | 数字对 | 备忘录只引了不利的 1-pass 数字；论文主结论是 3-pass +3.8/+4.8 pp 且回复长度不变。但对象是原生循环训练的 TML varloop，自蒸馏 LoRA，不能迁移到给 Qwen4 外挂循环 |
| LoopServe（2612.20507） | 数字对（1.32× / 0.84×，H100） | 出处是 §6.2 不是 §4.4；指标是延迟 3× 时的请求率（多请求容量），与单用户 4090 关系小 |
| 2DSD DFlash-2 | 对：R=3 DSpark 327.1 → 342.7 tok/s（+4.8%），2.88× 对无草稿 | 同表官方 MTP 为 256.1，DFlash-2 对 MTP 约 1.34× |
| LoopSeer（2612.10513） | 对：R=3 350.2 对 344.1；R=5 253.2 对 226.4（H200） | 是两个引擎共用同一份草稿权重的比较；两者 AR 基线不同，倍率不能横比 |
| ShokouP looped-qwen4 | 数字对（+6.7%、+16.29 MiB/遍、GPQA 81→65/198） | Qwen4 部分是免训练的局部层循环，不是 adapter；只测 3 个 prompt、单种子、Q4_K_M |

## 子代理补充的 2026 年对照证据

- [bojieli/looped-qwen-controlled](https://github.com/bojieli/looped-qwen-controlled)：在 Qwen4-35B-A3B 上做带"不加循环的孪生"对照，3 种设计、2 个种子，"No looped adapter improved accuracy over its twin on any model"；作者公布的 LCB 增益复跑不出来（stock 61.1%，looped 60.0%）。
- [v2.2 模型卡](https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B)：T3 对 stock xhigh 打平（82.57% 对 81.98%，p=0.795），只赢 low effort 的 stock。
- [There Is No Free Loop（2610.42030）](https://arxiv.org/abs/2610.42030)：同 FLOPs 下，0.8B 以上的循环模型打不过"不加循环 + 多给 token"或更大的模型。
- 没有找到 2026 年把循环与 self-consistency 在同算力下正面比较的研究。

## 对计划的影响 [推断]

1. 先验明显偏向"无收益"：唯一针对我们这个底座的独立对照没有增益，作者自己的结果也只是打平 xhigh。Q1 仍按计划做（我们的题集测的是此前没人测过的串行状态追踪），但改成两段：第一段 direct + nothink，按预先写死的无效判据决定是否跑最贵的 low 段（约 10 GPU 小时）。
2. 备忘录的"状态确实在被使用"对照，以最便宜的方式纳入：F2c（chain / last / indep 共用一张表）和 direct 模式（只答 ANSWER 行，没有显式推理）。chain 比 indep 多涨，才说明循环在内部做了组合。
3. 交换循环状态的诊断需要改引擎（引擎已有 `LoopFault` 的 nomix / shared 等负对照，但只在 CLI 可用）。它放到 Q2 归因，只在 Q1 有信号时做。
4. Q2 的回本账以部署配置为基准：T3 要在同墙钟下打平，输出 token 必须降到 stock 的约 19%，而 v2.2 在 R03 上只少 9–16%。即使 Q1 出信号，Q2 也必须先离线算账。
