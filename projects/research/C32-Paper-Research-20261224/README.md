# C32 论文研究包：原生循环语言模型的跨遍控制器蒸馏与迁移

**版本：2026-12-24 / 研究交接 v1.0**。独立研究计划与既有证据归档；不是已投稿论文，不是已注册协议，不是已完成的新增 GPU 实验。以现有工程为起点，不动生产、未修改原台账、无权重上传。

## 1. 决策摘要

最值得研究的科学问题不是“深层监督浅层”或“4090 很快”，而是：在已经训练为固定三遍的原生循环 MoE 中，冻结承担实际计算的主干，仅调整跨遍消息传递控制器，能否修复两遍模型的行为；这种小增量能否直接跨同源 Base/Mini checkpoint 迁移？C32 目前是强烈但窄范围的单 token 预研结果。先做反证与独立多 token 泛化，再谈质量—时延折中。

目前三种子 Base R2 平均 NLL 2.2463（原 R2 3.2050、R3 2.2001，闭合 95.4% 的 **NLL 差距**）；Base→Mini 单 donor Δ将 R2 NLL 3.2636→2.2391；Mini 反事实双题全对 4→9/32，原 R3 11/32（事后提取，双侧 p=.0625）。硬教师准确率高于软教师；并未证明真实生成质量非劣、任意模型迁移、或实机提速。

## 2. 阅读与派发

| 顺序 | 文件 | 用途 |
|---|---|---|
| 1 | [研究问题和主张台账](docs/01-Research-Claims-and-Decision.md) | 哪些是事实，哪些仍是假设 |
| 2 | [证据与指标审计](docs/02-Evidence-Audit.md) | 原始资料、数字、误差和风险 |
| 3 | [相关工作与新颖性](docs/03-Related-Work-and-Novelty.md) | 一手文献、先行工作差异 |
| 4 | [拟预注册协议](docs/04-Preregistration-Experimental-Protocol.md) | 实验矩阵、独立数据、统计门和停线 |
| 5 | [移植、复现及密封交接](docs/05-Reproducibility-and-SM89.md) | 模型/引擎 ABI、复现资产与隔离 |
| 6 | [任务卡与项目管理](docs/06-Agent-Handoff-and-Execution.md) | 直接派发给代理，依赖与交付物 |
| 7 | [英文 manuscript scaffold](manuscript/C32-Manuscript-Scaffold.md) | 英文摘要、方法、已有结果和空表，非最终稿 |
| 8 | [审稿风险与发表路线](docs/07-Reviewer-Risk-and-Publication.md) | 拒稿点、解决条件、负结果写法 |
| 9 | [图表与制品计划](manuscript/Figure-and-Table-Plan.md) | 图表需求、不得填造数据 |
| 10 | [机器可读合同](contracts/) 、[CPU 工具](tools/) | 结构化拟冻结合同、schema、复算和样本量工具 |
| 11 | [原始快照](evidence/upstream_snapshot/) / [来源校验](evidence/source_manifest.json) | 固定 Git commit，真实公开合成数据、脚本、实验回执、必要源文件 |

## 3. 最短路

- **P0**：先运行包内纯 CPU 复算；补原始材料清单、softcap 和 ABI 参考检查，冻结新的 protocol。旧 confirm 已公开，不再作盲测。
- **P1**：先以现有 donor 测 96 新 prompt=48 个世界，不训练新臂；两个及以上新题族没有方向收益时停止扩训练；成功才补齐 2×2 教师/目标、预算匹配 adapter、尾质量和位置因果干预。
- **P2**：新确认集至少从 384 个独立世界起规划，按独立 pilot 方差/分歧率确定最终样本量。主要结论为独立任务行为，而非 NLL。
- **P3**：只在功能质量通过后做独立 SM89 窗口，R2+C32 对最强 R3+DFlash2/DSpark，计失败的秒/成功；不给 48→36 visits 预先冠以实际提速。

## 4. 固定身份与边界

台账：`lkyprogramer/CodexGame@f97906f28e52e227c30115ac8c2b5b6bb0718768`（v3.0.506，C32 历史实验归档 v505）。
引擎：`lkyprogramer/inkling-4090-engine@3926366e6a03b0fa2342dca30639c7707dcb2de5`。本包内仅挑选与研究相关的源文件；不是可直接编译的完整引擎。
模型：Base `b733a3f3232b24bf3f8015d80ca16705d972d40a`，Mini `5703cc202c340ac1bfcaa761345d5fd4cfc1d21c`。原始实验 A100 40GB HF/PyTorch，不是 SM89 实测。
**无模型权重、delta checkpoint、私有流量、密钥或用户日志**；LPW07 仅公开元数据、历史摘要与合同，不分发封存题。原始 D1 confirm 是已经公开的历史证据、不是新测试集。架构文献和论文外部用永久链接，不混入第三方受保护全文。对外发布前核对许可证与归属，未取得权限不上传派生权重。

## 5. 快速核验（CPU）

解压到独立目录，不进入生产目录。

```bash
python3 tools/verify_bundle.py
python3 tools/recompute_historical_c32.py
python3 tools/paired_power.py --discordance 0.20 --effect 0.05 --power 0.8
```

所有新实验的结果必须写到独立研究目录，状态为 NOT_RUN/INVALID/FAIL/INCONCLUSIVE/PASS；不能改写本包内的历史文件。包内脚本用于纯 CPU 复核与执行准备，GPU 训练/运行未执行。
