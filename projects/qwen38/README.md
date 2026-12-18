# Qwen3.8-27B（2026-08 — 2026-11）

Qwen3.8-27B 在 4090 上的部署与优化：QCB 编码横评基准、vLLM 极限部署、NInfer Extreme v2、Kern SM89 W4A16 PoC、OpenClaw 服务运维、130K 多会话选型，以及 2026-09-30 NInfer 上线后 pi 截断问题的交接记录。各轮压测结果在 [benchmarks/results](../../benchmarks/results/)（`qwen38-*`）。

| 日期 | 文档 | 内容 |
|---|---|---|
| 2026-11-18 | [qwen38-27b-4090-130k-multisession-20261118.md](qwen38-27b-4090-130k-multisession-20261118.md) | 29 单卡 RTX 4090 · Qwen3.8-27B 的 130K 多会话选型 |
| 2026-10-08 | [qwen38-4090-ninfer-extreme-v2.0.0/](qwen38-4090-ninfer-extreme-v2.0.0/) | Qwen3.8-27B / RTX4090 · NInfer Extreme v2 （136 个文件） |
| 2026-10-08 | [qwen38-4090-ninfer-extreme-v2.0.0-review.md](qwen38-4090-ninfer-extreme-v2.0.0-review.md) | Review：`docs/qwen38-4090-ninfer-extreme-v2.0.0`（GPT PRO 方案）对照 4090 实机 |
| 2026-10-08 | [qwen38-27b-4090-extreme-optimization-roadmap.md](qwen38-27b-4090-extreme-optimization-roadmap.md) | Qwen3.8-27B on RTX 4090：极致推理优化的物理上限与路线图 |
| 2026-10-08 | [openclaw-qwen38-next.md](openclaw-qwen38-next.md) | Qwen3.8-next · Strata v0.1.41 IQ3_XXS · RTX 4090 部署与运维 |
| 2026-10-08 | [kern-sm89-w4a16-64k-poc-v1.0.0/](kern-sm89-w4a16-64k-poc-v1.0.0/) | Kern-SM89-W4A16 · Qwen3.8-27B · 64K PoC （101 个文件） |
| 2026-10-08 | [kern-sm89-4090-evaluation-and-poc-review.md](kern-sm89-4090-evaluation-and-poc-review.md) | Kern（SM89 / W4A16）路线评估与 `kern-sm89-w4a16-64k-poc-v1.0.0` 核实报告 |
| 2026-09-30 | [openclaw-qwen38-ninfer-b0-b1-20260930.md](openclaw-qwen38-ninfer-b0-b1-20260930.md) | Qwen3.8-27B NInfer · B0+B1 上线记录 |
| 2026-09-30 | [handoff-20260930-ninfer-pi-truncation.md](handoff-20260930-ninfer-pi-truncation.md) | 交接：NInfer 上线后 pi 连续使用出现回复截断（原根目录 HANDOFF.md） |
| 2026-09-08 | [qwen38-4090-vllm-extreme-v1.0/](qwen38-4090-vllm-extreme-v1.0/) | Qwen3.8-27B RTX 4090 Extreme Deployment & 60-Minute Agent Benchmark （148 个文件） |
| 2026-09-08 | [openclaw-qwen38-ninfer.md](openclaw-qwen38-ninfer.md) | Qwen3.8-27B NInfer · RTX 4090 部署、使用与后续优化 |
| 2026-08-25 | [openclaw-qwen38-4090-ops.md](openclaw-qwen38-4090-ops.md) | OpenClaw Qwen3.8-27B · RTX 4090 现网与无审核档部署运维 |
| 2026-08-21 | [qwen38-coding-benchmark-4090-v1.0.0/](qwen38-coding-benchmark-4090-v1.0.0/) | QCB-4090：Qwen3.8-27B Coding 横评基准 （1121 个文件） |
| 2026-08-21 | [qwen38-4090-coding-agent-s-list-plan.md](qwen38-4090-coding-agent-s-list-plan.md) | Qwen3.8-27B S 名单：4090 Coding Agent 部署与测试方案 |

日期取自文件名，文件名没有日期时取入库日期。
