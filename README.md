# RTX 4090 推理实验台账

> **2026-12-28 交接入口**　[维护现场与 18 项探索总览](projects/research/4090-Handoff-20261228.md) · [第五批无 GPU 任务](projects/research/1228/CPU_Fifth.md) · [GitHub 分支与固定提交](projects/research/1228/GitHub-Branches.md)。交接快照中生产服务仍停，先核对现场和租约。下方 12 月 20 日的服务描述仅供历史参考。

单张 RTX 4090 上的大模型推理实验、部署和压测记录，从 2026 年 2 月到现在：模型横评、各推理引擎的改造实验、生产服务的上线和运维，以及每一步的门控回执。

> 本仓库是 `lkyprogramer/CodexGame` 的 `4090-report` 分支。v3.0.467（2026-12-18）起，这个分支只存 4090 的台账和记录；原来的 CodexGame 游戏代码和文档已从本分支删除，仍在 `main` 分支。

## 当前状态（2026-12-20，台账 v3.0.484）

- **生产服务**：`openclaw/Qwen4-35B-A3B`，跑在自有 Rust/CUDA 引擎上。引擎是 Astral 的 fork [lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine)，只有 `main` 一个分支；生产二进制来自 `11f28ca`（v3.0.485；v3.0.479 起的 `ASTRAL_Q4_Q6MMA_PIPE=1` 等开关不变）。
- **接口**：OpenAI Chat Completions 和 Responses（Codex App / CLI），经 nginx 对外，客户端主要是 pi 和 Codex。
- **已上线的能力**：DFlash2 草稿投机解码与上下文 lookup；多会话 KV 主机层停放；按交互 / 后台分档的请求调度；共享前缀池；chat 请求的默认采样；服务端思考预算（默认 16,384 token）。
- **最新进展**：[ledger/CHANGELOG.md](ledger/CHANGELOG.md)（每个版本一条）、[执行台账](ledger/docs/07_tasks.md)、[Muse Glimmer 1.5 的接入与对比](projects/glimmer/Muse_Glimmer_1.5_4090_接入与对比方案_20261219.md)（对比已完成，Qwen4 保持默认）；Qwen4 的主线方案是 [先到硬件极限，再做 Loop](projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md)，剩余优化点暂缓。
- **部署说明**：[Qwen4-35B-A3B-Deployment-Guide.md](projects/qwen4/Qwen4-35B-A3B-Deployment-Guide.md)（v3.0.416 时的配置；之后的变更和回滚命令见 CHANGELOG 与各次上线回执）。

## 目录结构

```
ledger/        台账包（原 docs/inkling-4090-lab-v3.0，带清单和校验）
  CHANGELOG.md   每个版本的变更
  docs/          执行台账 07_tasks.md、现场与安全规则、运维步骤等
  research/      研究评审、外部方案核实、共享语料（来源与回执）
  tools/         实验脚本；tools/q4/results/ 是 Qwen4 各阶段的门控与上线回执
projects/      各阶段的方案、评审和实验包，按引擎 / 模型分目录
  glimmer/  qwen4/  inkling/  strata/  ninfer/  qwen38/  ocr/
benchmarks/    模型横评与压测
  results/       每次运行一个目录（原 output/）
  scripts/       运行与渲染脚本（原 scripts/）
runbooks/      4090 上历史服务的部署与运维手册
```

## 时间线

| 时间 | 阶段 | 位置 |
|---|---|---|
| 2026-02 — 2026-05 | Qwen3.5 / Qwen3.6 / Gemma4 / Nemotron 等模型的部署与横评；Hermes Agent、OpenClaw Executor、GCP 网关 | [benchmarks](benchmarks/)、[runbooks](runbooks/) |
| 2026-08 — 2026-11 | Qwen3.8-27B：部署、QCB 编码基准、vLLM 与 NInfer 极限部署、130K 多会话选型 | [projects/qwen38](projects/qwen38/)、[benchmarks](benchmarks/) |
| 2026-09 — 2026-10 | NInfer 引擎改造（HyperQwen V3、Flare V4、V4 逐阶段实机） | [projects/ninfer](projects/ninfer/) |
| 2026-10-28 | OCR 模型部署验收与对比 | [projects/ocr](projects/ocr/) |
| 2026-10 — 2026-11 | Strata 引擎实验（128K、Flash-Next、数据优先重基线） | [projects/strata](projects/strata/) |
| 2026-11-26 — 2026-12-12 | Inkling-2-Mini 自有引擎实验室 v3（Astral fork） | [projects/inkling](projects/inkling/)、[ledger](ledger/) |
| 2026-12-04 — 至今 | Qwen4-35B-A3B 接入、上线与极限优化 | [projects/qwen4](projects/qwen4/)、[ledger](ledger/) |
| 2026-12-19 — 至今 | Muse Glimmer 1.5 30B：接入方案、与 Qwen4 对比、数据采集 | [projects/glimmer](projects/glimmer/)、[ledger](ledger/) |

## 约定

- **证据标签**：结论标 [事实]（有原始输出或回执）、[推断]（基于证据的判断）、[待验证]。
- **台账更新**：改动 `ledger/` 后，在 `ledger/` 下运行 `bash tools/make_manifest.sh` 和 `python3 -IB tools/check_package.py`，要求 errors 为空。来源版本、报告结果或任务重开依据有变化时，按[语料更新规则](ledger/research/corpus/README.md#后续更新规则)在同一提交发布清单和回执。
- **历史记录不改写**：已发布的回执、报告和脚本保持原样，其中的旧路径是当时的位置（见下方对照表）；更正写进新的版本条目。
- **隐私**：不提交密钥和客户端凭据、内网地址、主机用户名和用户请求内容；生产请求日志只发布汇总。

## 路径对照

v3.0.467 的整理以移动为主：除了改写 Markdown 相对链接和台账包里两处说明路径的文字，原有文件的内容没有改动。原来能打开的 9,568 条相对链接全部保留（只少了旧游戏 README 里的截图）。

| 原位置 | 现位置 |
|---|---|
| `docs/inkling-4090-lab-v3.0/` | `ledger/` |
| `docs/Qwen4*`、`docs/Perence_*`、`docs/Seppia_*`、`docs/Nefon_*` 等 | `projects/qwen4/` |
| `docs/Inkling*`、`docs/atomic-inkling-4090-plan-v2.0/`、`docs/1?_*inkling*` | `projects/inkling/` |
| `docs/strata*`、`docs/ninfer_strata_source_delta_*` | `projects/strata/` |
| `docs/ninfer*`（`docs/ninfer-v4-*.md` → `v4/`） | `projects/ninfer/` |
| `docs/qwen38*`、`docs/openclaw-qwen38-*`、`docs/kern-sm89*`、`HANDOFF.md` | `projects/qwen38/` |
| `docs/minicpm-ocr-4090-plan-20261028/` | `projects/ocr/` |
| `output/` | `benchmarks/results/` |
| `scripts/`、`tmp/qwen36_*` | `benchmarks/scripts/` |
| 根目录 `*_RUNBOOK.md`、`*_DEPLOY_REPORT.md`、`HERMES_*.md` | `runbooks/`（小写文件名） |

同时删除了：游戏代码（`apps/`、`packages/`、`data/`、`assets/`、pnpm / TypeScript / ESLint 配置）、游戏架构文档、全部 JS / TS 文件（含横评结果里模型生成的代码和几个 `.mjs` 工具，见 [benchmarks](benchmarks/README.md)）、误提交的 `__pycache__`。整理前的完整内容在提交 `c764f2c7`。
