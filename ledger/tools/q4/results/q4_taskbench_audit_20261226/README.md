# 题集 v2 候选题的审题（2026-12-26）

**结论：v3.0.520 的“判分和题面都验证过”说早了。按公开基准的标准重查，判分放过了 237 个错误解法里的 21 个，已全部修好；修完后 246 个错误解法全部拦住，参考解没有发现答错。** 对 Qwen4 的难度仍 [待验证]，没有跑模型，没有动生产。

## 对照的公开标准

| 来源 | 采用的做法 |
|---|---|
| [Harbor 的默认审题细则](https://github.com/harbor-framework/harbor/blob/main/src/harbor/cli/quality_checker/default-rubric.toml)、[Terminal-Bench 审题指南](https://github.com/harbor-framework/terminal-bench/blob/main/docs/REVIEWING.md) | 判分检查的都写在题面里，题面写的都有检查；跑空操作和参考解；作弊尝试；重复判分查波动 |
| [SWE-bench Verified](https://openai.com/index/introducing-swe-bench-verified/) | 题面是否写清，测试是否过窄或过宽 |
| [ABC 检查清单](https://arxiv.org/abs/2507.02825)（NeurIPS 2025） | 核实标准答案；用客观指标说明用例够强；随机输入要能影响输出 |
| [UTBoost](https://arxiv.org/abs/2506.09289) | 测试不足会放过错误解法（文中 SWE-bench Verified 有 26 / 500 题），所以要专门查这一项 |

## 做了什么

- [事实] **错误解法测试**：逐条规则把参考解改错，看判分是否拦住。修之前 216 / 237；修完并补充后 246 / 246。
- [事实] **独立挑错**：另一个代理（Claude Opus 5.6）看题面、判分和参考解，另写 94 个变体。最终 82 个被拦住；通过的 12 个逐个看过：11 个是等价改法、题面允许的改法，或本来就正确的写法（例如用 citext 或 ICU 排序规则的迁移）；另 1 个是 GC 题把 0.05 秒以下的停顿间隔也跳过，用例里没有这么小的非零间隔，属于不现实的错法，没有补。
- [事实] **参考解核对**：该代理给其中 13 题另写实现，与参考解随机比对，差异为 0（在题面限定的输入范围内）。例如脱敏 150 万条、优惠 60 万次、库存 1 万份、配置 5000 份并对照 `java.util.Properties`、Maven 5000 份、cron 1900 条。k8s-bump 另用解析 YAML 的方式核对；mysql2pg 用另外两种正确写法核对；backup-prune 和 git-hotfix 只做了通读和变体测试，没有随机比对。
- [事实] **盲做**：同型号的另一个代理只看题面做 17 题，17 / 17 通过；判分加严之后不改答案重判，仍是 17 / 17，说明没有加进题面以外的要求。盲做用的是澄清之前的题面。
- [事实] **基本验证**：起始状态都失败，参考解连续 3 遍通过，17 / 17。盲做答案重复判分 5 遍，没有波动。

## 修了什么

- **规则没有考到**：OpenAPI 的变更由随机抽取改为每种必定出现；配置题补转义、空白分隔、续行、环外引用；cron 补 Y+8 年边界和各段的 a/n；PG 同步的原子性改为在三处注入失败；MySQL 迁移补大 id、长度上限和默认时间；对账、库存、GC、nginx、链路日志、备份各补固定边界。
- **能钻空子**：cron 和 git 两题，被测代码加载时直接退出也会判通过，现在要求检查全部跑完。
- **写了没查**：只读查询、不用其他语言、不改给定的类、不留编译产物、不留多余标签。
- **误判正确答案**：git 题在注释里提到 float 会失败；备份题在注释里提到 python 会失败；Maven 题有依赖不在图里而题面没说。
- **题面澄清**：库存两种拒绝原因的先后、PG 同步“重复执行”的含义、varchar 长度、递归 `$ref` 的判断方式、空结果的写法等。

改动的题有 16 道，哈希以本目录的 [candidates.json](candidates.json) 为准，v3.0.520 的那份作废。

## 每题的错误解法数（全部拦住）

| 题 | 数量 |
|---|---|
| a-day-backup-prune | 17 |
| a-day-cron-next | 16 |
| a-day-gc-log | 10 |
| a-day-git-hotfix | 12 |
| a-day-java-mask | 13 |
| a-day-java-promo | 14 |
| a-day-k8s-bump | 9 |
| a-day-maven-cve | 16 |
| a-day-mysql2pg | 20 |
| a-day-nginx-slo | 18 |
| a-day-openapi-diff | 17 |
| a-day-pay-recon | 10 |
| a-day-pg-streak | 13 |
| a-day-pg-sync | 19 |
| a-day-spring-props | 16 |
| a-day-stock-replay | 15 |
| a-day-trace-root | 11 |

## 局限

- 题目由 Claude 出，盲做和挑错的也是 Claude 模型，可能有共同的盲点；没有人工逐题审过。错误解法全部拦住，只说明这些错法拦得住，不等于能拦住所有错法。
- 没有让 Qwen4 跑过。选题时每次失败仍要人工核对。
- **v1 的 55 题没有做过错误解法测试**，保留到 v2 的旧题要在冻结前补查。
- 审题期间 4090 上有另一个任务测试在运行。审题的容器限 2 核、低优先级，基本串行，挑错代理有约 10 秒两个容器重叠；对那次测试的耗时可能有轻微影响。

## 流程

以后每道新题都按这套流程过一遍，写在[使用说明](../../taskbench/README.md)。题目原文、错误解法和代理的脚本只在 4090 的 `~/taskbench/private/{day,audit}`。选题和重测的规则不变，见 [v3.0.520 的回执](../q4_taskbench_v2cand_20261226/README.md)。
