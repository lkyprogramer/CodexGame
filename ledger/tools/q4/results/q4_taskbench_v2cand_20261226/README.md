# 题集 v2 的候选题（2026-12-26）

**结论：17 道较难的日常任务已编好并通过判分验证，还没有让模型跑过，难度 [待验证]。** 用来替换 v1 的 A 层（119 / 120，太易）的一半。

- [事实] 判分验证：17 / 17，起始状态都失败，参考解连续 3 遍通过。
- [事实] 题面验证：另一个更强的模型（Claude Sonnet 5.6）只看题面独立做一遍，17 / 17 通过隐藏判分，说明题面和判分一致。它提出的几处边角说法已写死，之后重新验证通过。
- [事实] 验证只用 CPU，没有占用显卡，没有动生产。
- 题目自编，原文和构建脚本只在 4090 的 `~/taskbench/private/day`，构建好的题在 `~/taskbench/cand`；不在 `~/taskbench/tasks`，所以现有脚本不会跑到。哈希见 [candidates.json](candidates.json)。

| 题 | 内容 |
|---|---|
| a-day-backup-prune | bash：备份保留策略 |
| a-day-cron-next | Python：cron 下次触发时间，含夏令时 |
| a-day-gc-log | Python：G1 日志统计 |
| a-day-git-hotfix | git：把修复带到维护分支并发布 |
| a-day-java-mask | Java：日志脱敏 |
| a-day-java-promo | Java：优惠分摊和部分退款 |
| a-day-k8s-bump | YAML：批量改配置，其余字节不变 |
| a-day-maven-cve | Python：Maven 依赖选择和漏洞匹配 |
| a-day-mysql2pg | SQL：MySQL 迁移到 PostgreSQL |
| a-day-nginx-slo | Python：访问日志接口统计 |
| a-day-openapi-diff | Python：接口不兼容变更 |
| a-day-pay-recon | Python：渠道对账 |
| a-day-pg-streak | PostgreSQL：连续活跃天数 |
| a-day-pg-sync | PostgreSQL：批量同步和校验 |
| a-day-spring-props | Python：Spring 配置生效值 |
| a-day-stock-replay | Python：库存事件重放 |
| a-day-trace-root | Python：跨服务日志找根因 |

## 接下来的规则（跑之前写定）

1. 部署版本、high 档，17 道各跑 3 遍；每次失败都人工核对，属于题面或判分问题的修好后重跑，不算模型失败。
2. 目标是新选的题整体通过率 70%–90%：选 12 道；3 遍全过或全败的后选。选不满 12 道就按实际数量换，不凑数。
3. 原 A 层保留模型时间最长的题，凑满 24 道。
4. 选完后冻结 v2，全部题重新跑 5 遍作基线；选题用过的 3 遍不计入基线，避免挑题带来的偏差。
5. v2 的总分不与 v1 直接比较，只比两版都有的题。
