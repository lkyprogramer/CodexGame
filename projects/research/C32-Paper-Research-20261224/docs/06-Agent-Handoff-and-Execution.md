# 可直接派发的任务卡和执行顺序

所有卡保持只读原快照，不启动硬件或占先生产；CPU 可并发，GPU卡只有用户另授权机时/窗口后运行。每张卡提交 RUN_CONFIG、输入哈希、代码cm、种子、driver、设备秒、完整分母、原始结果、错误类型、deviation、判定。严格保护真实用户日志、旧 LPW07 768封存与未来confirm。代理不得自行改变主要 endpoint。

| 卡 | 依赖 | 负责人任务 / 交付 / STOP |
|---|---|---|
| A0 | 无，CPU | 核验 source_manifest、MANIFEST，历史三split/逐题复算，列 missing资产清单，保存机器可读旧结果。不能取 donor 时继续CPU，不声称训练复现。|
| B0 | 无，CPU | 独立生成器研究：图遍历、隐藏单测、模拟工具；按world的独立训练/dev/pilot/final，冻结schema、oracle、salt承诺、去重、预注册统计。提交合成dev和测试，不给训练agent final答案。|
| C0 | 无，CPU | 相同预算对照、loss精确公式测试、tail稳定性、温度和全词表、145tensor ABI玩具、负control；release-independent tests。不要直接改引擎。|
| A1 | A0与获准资产 | exact model+kit+teacher+donor SHA（3 seeds），可复现训练环境；先小规模 forward softcap、bf16底噪，发现缺依赖/不匹配即BLOCKED。|
| P1p | A1/B0 | 已有 s4090，96prompt新pilot，R2/R3/c32，冻结输出/失败规则，先不重新训练；两个域无方向收益停止。如果深度本无差距不谈“恢复”。|
| P1a/b/c | P1p过门＋GPU批准 | 22H/32H/22S/32S同budget，tail/full/熵匹配，同参普通 adapter/仅门/仅query及置换；三seed同总步时钟，全部 donor B→M原样迁移，结果含负面，不根据测试选模型。|
| P2c | P1/独立统计负责人 | 锁最终N(≥384world规划，按power/预算先定)，正式揭盲；配对CI和非劣独立判定；禁止边看边加。|
| E0 | C0＋A1，可与训练分开 | 隔离engine checkout实现 reference sidecar（拟议），映射与负例、无生产配置，R1/zero保持逐位，HF与量化差分；kernel/prefill/decode多路径覆盖。|
| E1 | E0/质量P2c过门，4090窗口批准 | 首60分钟（15min smoke）为建议上限；最强合法R3基线，R2+C32无draft，数据能否说明实际 task成本。费用实际记录。|
| E2 | E1过门及额外授权 | folded与R2 draft tap对齐/重训单独实验，不把重训收益混在C32。首轮建议2h上限，强 R3 spec 比较。|
| W0 | CPU、与A/B并行 | 英文方法及研究假设草稿、文献表、图表定义，所有NOT_RUN留空。|
| W1 | P2c/E1完成或有明确负结论 | 论文逐数字追溯、论文独立复现、匿名/许可证/署名审查、正式稿附录；需用户确认后才允许提交任何机构。|

### 任务卡模板（复制给代理）
- Objective: 只执行一个ID，列目标和假设；基线身份与不可改约束；
- Inputs: pinned git, asset manifest, dataset seal, contract_version；缺失显式 BLOCKED；
- Work: 实验步骤、对照与负控；先CPU/最短 smoke，预算不可扩大；
- Outputs: source patch（独立分支，未推送）；run_manifest/outcomes/comparisons，原始匿名公开合成记录，sha和deviations；
- Stop: 无权限/fixture错/质量不达门/超过预算→停止并报告；不得换指标、选有利子集或省去失败样本；
- Status: NOT_RUN, BLOCKED, INVALID, INCONCLUSIVE, FAIL, PASS；给出下一卡依赖，不推进生产。

### 经费
过去 D1 20.77CU约2.17h含完整归因；不线性外推新长输出测试。CPU A/B/C可马上做；GPU先 P1p 小样本机时，再用每world×arms×seed×重复×1.15算预算；由所有者批准。超出上限或独立 GPU 不可用时先写静态论文/负结果材料，绝不反复抢资源。审查人只看冻结输出，不得重选阈值。
