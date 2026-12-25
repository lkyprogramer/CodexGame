# C32 研究问题、主张与决策

## 1. 论文主问题

**Controller-only cross-checkpoint depth adaptation in native recurrent LMs**。从原生三遍模型中减少实际执行遍数后，能否只改变跨遍消息的读写控制而非共享 core，使两遍模型恢复有可测量的任务能力，并且把学到的加性修复搬到同谱系后训练 checkpoint？深度监督、PEFT 和 task vector 均是先行工作；只有这个狭义交集及其证伪证据有潜力新增。

实验身份：B（Base）和 M（Mini）同谱系，R1/R2/R3 为实际循环执行次数。C32 Δ（R3 教师→R2 学生）仅有 144 个 MessageGate 全尺寸 FP32 增量及 cross-pass query 增量，28,422,144 trainable（约 0.108% 于 26.4B 参数），并非 LoRA，原权重保留。R1 绕开这些模块是结构属性而非涌现发现。

## 2. 四条假设与否证
| ID | 候选论文贡献 | 最小对照与结果解释 |
|---|---|---|
| H1 | 三遍教师对两遍的帮助不能只由分布锐化解释 | 22H/32H/22S/32S 同预算 2×2；完整/尾桶 teacher；固定输出偏置或温度；若 32S 无法超 22S，只主张一般校准，不主张深教师 |
| H2 | 控制器是参数高效的有意义适配位置 | 普通 adapter 28.42M±1% 且同遍启用，单门/仅query/仅三类参数、随机同范数和学习后同类型门置换；位置特异且优于最强对照才主张结构价值；不能从充分性推出必要性 |
| H3 | 同源后训练漂移后可无重训迁移 | 独立新任务、三个 Base donor 原样 B→M，反向 M→B 附加；不以 M confirm 调 donor；若只有同一个族单种子成功，明确单谱系有限信号 |
| H4 | 较少遍在真实任务达到更好的质量—成本 | 固定实际任务，包含失败与超时，R3 plain+最快有效草稿皆需测；质量非劣独立过门，秒/成功改善≥10%且 CI 过门；只有 logits 改善则不称部署 |
| H5 (探索) | 控制器是否改变跨遍状态使用而非仅校准 | 图路径中间状态的干预、消息净化、随机等范数对照；若 state probe /反事实无信号，禁止声称 latent stepwise reasoning |

## 3. 事实与限制登记

| ID | [事实] 已有证据 | [限制] |
|---|---|---|
| F01 | R3 48 visits / R2 36 visits，减少25%访问次数 | 不代表准确率、FLOPs 或 tok/s 同比例 |
| F02 | 128 train /64 dev /64 confirm，4模板族，确认32反事实组 | 全是一个 token 整数续写；切分不是新模板 |
| F03 | C32-soft Base 3 seeds NLL 2.2045,2.2529,2.2815；native R2 3.2050,R3 2.2001 | 95.4% NLL gap，非 95.4% 能力 |
| F04 | M 原 R2 3.2636→迁移2.2391, 原 R3 2.0877；差−1.0245 [−1.3180,−.7685] | 一个 donor，同系同题，不是独立架构 |
| F05 | Base 硬 teacher Acc 31/64 > soft 26/26/24 | 主要行为指标不能使用 NLL 代替 |
| F06 | M 两变体全对 4→9/32；原 R3 11/32，p=.0625 | 事后 repurpose，不是新增测试、无 5% 显著 |
| F07 | R1 有 8 条负控逐位未动，Mini R3 NLL Δ CI [−.2051,.0860] | 非劣尚未证明 |
| F08 | LPW07 真实三种子封存768题 W31−S11 +4.86pp CI[2.44,8.42] | 不同 checkpoint/LoRA/目标，不作为 C32 合并数据 |
| F09 | D2 raw OOD 接受率改善但选词器吃掉增益 | 多 token 任务、草稿吞吐仍缺 |
| F10 | D5 raw-head 量化 KL 结果有 softcap 不一致 | 独立复核，不在本稿声称实机量化加速 |

## 4. 最适合的论文定位
暂定标题：*Retuning Cross-Pass Communication for Two-Pass Inference in a Frozen Looped Language Model: A Controller-Delta Study*. 论文先用模型研究主叙事；SM89 实证为条件性系统章节而非论文唯一目标。若未超同深度软标签或同参普通 adapter、只在旧单 token 上改善，诚实改为研究边界/负结果：NLL gap closure 不能代替真实任务收益。若效果泛化、下一代 checkpoint/另一架构可复现、机制干预成立，才考虑主会完整论文。现有 preprint/technical report 可以先起草但不投稿。不要以材料包代替实验结果。
