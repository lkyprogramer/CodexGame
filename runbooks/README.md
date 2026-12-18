# 服务运维手册

4090 上先后运行过的服务的部署与运维手册。这些都是**历史服务**；当前生产（Qwen4-35B-A3B）的部署说明见 [projects/qwen4/Qwen4-35B-A3B-Deployment-Guide.md](../projects/qwen4/Qwen4-35B-A3B-Deployment-Guide.md)，之后的每次变更见 [ledger/CHANGELOG.md](../ledger/CHANGELOG.md)。

| 文档 | 内容 | 日期 |
|---|---|---|
| [gcp-qwen-openai-gateway.md](gcp-qwen-openai-gateway.md) | GCP 跳板机上的 OpenAI 兼容转发网关 | 2026-03-07 |
| [qwen35-27b-4090-deploy-report.md](qwen35-27b-4090-deploy-report.md) | Qwen3.5-27B-UD-Q4_K_XL 在 4090 上的部署汇报 | 2026-03-07 |
| [openclaw-executor.md](openclaw-executor.md) | openclaw-executor 服务 | 2026-03-09 |
| [hermes-agent.md](hermes-agent.md) | Hermes Agent 在 4090 上的安装与运维 | 入库 2026-05-04 |
| [hermes-agent-usage-guide.md](hermes-agent-usage-guide.md) | Hermes Agent 使用范式与 Prompt 模板 | 入库 2026-05-04 |
| [hermes-safe.md](hermes-safe.md) | hermes-safe：Hermes CLI 的稳定适配层 | 入库 2026-05-04 |
| [hermes-safe-templates.md](hermes-safe-templates.md) | hermes-safe 固定模板 | 入库 2026-05-04 |
| [qwen35-35b-a3b-uncensored-service.md](qwen35-35b-a3b-uncensored-service.md) | Qwen3.5-35B-A3B Uncensored 服务 | 入库 2026-05-04 |
| [openclaw-qwen38-4090.md](openclaw-qwen38-4090.md) | Qwen3.8-27B 现网入口（指向 NInfer 部署文档） | 2026-10-09 |
| [legacy/remote-prod-run-qwen.sh](legacy/remote-prod-run-qwen.sh) | 早期 llama-server 启动脚本（Qwen3.5-27B Q4_K_M，原 `tmp/remote-prod/`） | — |

文件名在 v3.0.467 改为小写（原为根目录的 `*_RUNBOOK.md` 等），对应关系见[根 README](../README.md#路径对照)。
