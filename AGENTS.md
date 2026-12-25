# 仓库约定（代理必读）

本仓库只存单张 RTX 4090 推理实验的台账和记录，不含要构建或运行的服务代码。引擎代码在 fork [lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine)（`main`），实验在 4090 上运行。结构见 [README](README.md)。

## 更新台账

1. 每完成一个阶段，在同一提交里更新：
   - 回执目录 `ledger/tools/q4/results/<名称>_<日期>/`：README 写结论与证据，附门控输出、汇总和上线记录；
   - `ledger/CHANGELOG.md` 新增版本条目，`ledger/docs/07_tasks.md` 补执行记录；
   - 相关方案文档的版本小节（当前主线是 `projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md`）。
2. 改动 `ledger/` 后，在 `ledger/` 下运行 `bash tools/make_manifest.sh` 和 `python3 -IB tools/check_package.py`，errors 必须为空。
3. 更新 Inkling 来源版本、报告结果或任务重开依据时，按[语料更新规则](ledger/research/corpus/README.md#后续更新规则)在同一提交发布清单和回执，并运行其中的语料检查。
4. 结论标 [事实] / [推断] / [待验证]；数字要能追到回执。
5. 已发布的回执、报告和脚本不改写（其中的旧路径保持原样）；更正写进新的版本条目。
6. 新增、移动 Markdown 后，相对链接要能打开。

## 引擎和模型改动的验证

1. 除内核和 HTTP 门控外，部署候选还要按[任务级测试](ledger/tools/q4/taskbench/README.md)跑对应的一档：输出逐位相同的跑回放，数值有变化的加真实任务 2 遍，行为会变的跑全部题 3 遍。
2. 判定规则在运行前写定；两个版本在同一窗口交替跑（A B B A），先看同版本自比是否在 0.99–1.01。
3. 回执同时给出：每解决一题的墙钟和模型时间、通过数、思考 token，以及与 [v1 基线](ledger/tools/q4/taskbench/v1.json)的差别。
4. 私有 Java 题只留在 4090，仓库只存题名、哈希和汇总。

## 隐私与安全

- 不提交密钥、API key 和客户端配置里的凭据；需要比对时只比哈希或长度。
- 不写内网地址、主机用户名和家目录绝对路径（用 `~` 替代）。
- 生产请求日志只在 4090 上分析，只发布汇总，不发布 token、请求或回答内容。

## 提交

- 提交信息用英文，格式 `docs(<范围>): vX.Y.Z <摘要>`，版本号与 `ledger/CHANGELOG.md` 一致。
- 不改写已推送的历史，不 force push；推送前先 fetch 并确认是快进。
- 台账：一个阶段完成、包校验 errors 为空后，直接提交并推送到 `4090-report`，不必逐次确认。引擎 fork：提交通过对应门控后，直接推送到 fork 的 `main`。
- 提 PR、上传权重、部署和其他对外发布，先得到用户同意。
