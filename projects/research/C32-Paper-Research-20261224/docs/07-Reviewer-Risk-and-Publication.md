# 审稿风险、反证与发表路径

| 审稿质疑 | 当前证据地位 | 必须补证据 |
|---|---|---|
| 深教浅已有 LoopOPD、Learning from Recurrence、Dory；adaptor已有LoRA/Task Arithmetic | 已有；不能以蒸馏或加delta为新方法 | 原生固定深度的 controller-only 与匹配预算方法区别、同源迁移为何成立/失效 |
| 只是概率校准/答案数字先验 | 四族同模板、1token；top64增加Q(K)的损失 | 22S、teacher熵匹配、完整/tail、对称配对logit差与真多token任务、GT及负控 |
| seed/计算不公平 | 历史主24步，另两16，LR不同；dev有标签选 | 固定总步和LR，选模次数、预算相等、固定seed、事前checkpoints |
| 跨模型仅同源，且只一次 | 同一家族同题单donor | 三个donor、同源target无调参、反向另记；跨另架构需要同语义而非强行映射 |
| 95%恢复的是能力吗？ | NLL gap；hard有更高描述性Acc，差CI跨零 | 胜过最强R2对照，真实非劣对R3独立判断，报告repair/break；失败照计 |
| R1/R3没退化证明？ | R1结构绕行，R3 CI跨0且点Acc下降 | exact reference，R1多个shape；R3非劣先锁界+功效 |
| 48→36就是25%加速？ | visits 数，不是实机 | 4090强baseline含最佳草稿，真实E2E、任务数、失败耗时 |
| benchmark太小，三seed伪重复 | 32独立世界，位点与seed相关 | 独立world簇抽样/样本量预注册；所有3seeds条件CI；新模板和新域 |
| 复现有不可获得权重/日志 | 公开合成材料齐；donor/teacher/kit缺，许可不等于公开 | 固定hash、源、资产状态，授权与真实复跑；不捏造 |
| 相关工作中原生Inkling gate已改过 | Goodfire/Plato/retrofit | 明确不是首次调gate；窄假设与对照，若新颖不足定位实证研究 |

### 最终研究产品
现在：preliminary methods+historical results 的技术报告/研究预研材料。完成深度×目标对照且新domain有收益，考虑 workshop/short paper；正式主会需强机制、新checkpoint/架构的额外泛化、外部研究者独立 artifact、明确等质量成本，不能保证录用。若最终没有胜过校准或质量不达标，保留反例“单token NLL gap closure 不预测降深后真实任务成功”，不临时更换主要检验。D5量化、D3有限写工作区与系统并发均单独支线；只有量化/系统实证独立胜过最近邻再另写，不能硬拼 C32。
投稿前核对会议当年官方 CFP、匿名政策、预印本政策、AI披露/作者贡献、模型和代码许可证；不得将 AI 工具列为作者，不编作者、机构、伦理批准、录用概率或 DOI。任何 public release、PR、投稿、上传权重均待用户具体批准。包内引用外部论文链接，不提供第三方全文，未获取使用权限的资产不对外再分发。
