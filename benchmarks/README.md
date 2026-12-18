# 模型横评与压测（2026-02 — 2026-11）

4090 上各模型、各推理栈的横评、压测和验收结果，以 Qwen3.5 / Qwen3.6 / Qwen3.8 为主，也有 Gemma4、Nemotron、OmniCoder、Qwopus、DiffusionGemma、OCR 和图像生成。Qwen4 阶段的门控回执不在这里，在 [ledger/tools/q4/results](../ledger/tools/q4/results/)。

- `results/`：每次运行一个目录（原 `output/`），里面一般有报告、原始答案或日志摘要。目录名里没有日期的是 2026-05-04 批量入库的早期运行。
- `scripts/`：生成这些结果的脚本（原 `scripts/`）。
  - `run_*_compare.py`：驱动横评；`*_tasks.py`：任务集；`render_*_report.py`：把结果渲染成报告；
  - `qwen4090_*_eval.py`：OpenClaw / MTP / 长上下文并发评测；
  - `hermes_*`、`run_hermes_bench.py`：Hermes 基准与 hermes-safe 包装；
  - `ninfer_baseline/`：NInfer baseline 评测工具；
  - `qwen36_download/`：Qwen3.6 下载脚本（原 `tmp/`）。

脚本里的输出路径仍写作 `output/<运行名>`，现在对应 `benchmarks/results/<运行名>`。

v3.0.467 整理时删除了所有 JS / TS 文件，包括 6 轮横评里模型生成的代码（约 200 个，在 `*-vs-*` 等结果目录里），以及 `ninfer_baseline/` 的 7 个 `.mjs` 工具。需要时可以从整理前的提交取回：`git show c764f2c7:output/<路径>` 或 `git show c764f2c7:scripts/<路径>`。体积大的原始产物（日志、图片、打包的二进制）按 [.gitignore](../.gitignore) 只留在本地或测试机上。

## 运行列表

| 日期 | 运行 | 文件数 |
|---|---|---|
| 2026-11-18 | [qwen38-130k-multisession-20261118/](results/qwen38-130k-multisession-20261118/) | 4 |
| 2026-10-23 | [ninfer-v4-performance-scope-20261023/](results/ninfer-v4-performance-scope-20261023/) | 1 |
| 2026-10-20 | [ninfer-baseline-29-20261020/](results/ninfer-baseline-29-20261020/) | 1 |
| 入库 2026-09-08 | [qwen38-27b-4090-coldfusion-ymq/](results/qwen38-27b-4090-coldfusion-ymq/) | 6 |
| 入库 2026-09-08 | [qwen38-27b-4090-lucebox/](results/qwen38-27b-4090-lucebox/) | 24 |
| 入库 2026-09-08 | [qwen38-27b-4090-ninfer/](results/qwen38-27b-4090-ninfer/) | 110 |
| 入库 2026-09-08 | [qwen38-27b-4090-pi-ab/](results/qwen38-27b-4090-pi-ab/) | 65 |
| 入库 2026-09-08 | [qwen38-4090-compare/](results/qwen38-4090-compare/) | 223 |
| 入库 2026-09-03 | [qwen38-27b-4090-buun-llama/](results/qwen38-27b-4090-buun-llama/) | 43 |
| 入库 2026-09-03 | [qwen38-27b-4090-flash-next-mtp/](results/qwen38-27b-4090-flash-next-mtp/) | 12 |
| 入库 2026-09-03 | [qwen38-27b-4090-workbuddy-code/](results/qwen38-27b-4090-workbuddy-code/) | 3 |
| 2026-08-25 | [ornith-35b-4090-eval-20260825/](results/ornith-35b-4090-eval-20260825/) | 6 |
| 入库 2026-08-25 | [qwen38-qcb-4090-v3-eval/](results/qwen38-qcb-4090-v3-eval/) | 34 |
| 2026-08-24 | [qwen38-27b-4090-eval-20260824/](results/qwen38-27b-4090-eval-20260824/) | 10 |
| 2026-08-21 | [qwen38-27b-4090-eval-20260821/](results/qwen38-27b-4090-eval-20260821/) | 5 |
| 入库 2026-08-21 | [qwen38-qcb-4090-baseline/](results/qwen38-qcb-4090-baseline/) | 52 |
| 2026-08-20 | [qwen38-27b-4090-20260820-hauhau-text/](results/qwen38-27b-4090-20260820-hauhau-text/) | 25 |
| 2026-08-18 | [qwen38-27b-4090-20260818/](results/qwen38-27b-4090-20260818/) | 513 |
| 入库 2026-08-18 | [unlimited-ocr-4090/](results/unlimited-ocr-4090/) | 173 |
| 2026-08-17 | [qwen38-27b-4090-20260817/](results/qwen38-27b-4090-20260817/) | 567 |
| 2026-06-12 | [diffusiongemma-26b-a4b-4bit-4090-20260612/](results/diffusiongemma-26b-a4b-4bit-4090-20260612/) | 182 |
| 2026-05-25 | [qwopus36-27b-v2-mtp-4090-20260525/](results/qwopus36-27b-v2-mtp-4090-20260525/) | 30 |
| 入库 2026-05-19 | [qwen36-lucebox-fast-openai-server-4090/](results/qwen36-lucebox-fast-openai-server-4090/) | 58 |
| 入库 2026-05-19 | [qwen36-lucebox-main-fix-long-agent-pflash-4090/](results/qwen36-lucebox-main-fix-long-agent-pflash-4090/) | 11 |
| 2026-05-18 | [qwen36-4090-fixed-template-ab-20260518/](results/qwen36-4090-fixed-template-ab-20260518/) | 15 |
| 2026-05-18 | [qwen36-4090-turboquant-pr146-20260518/](results/qwen36-4090-turboquant-pr146-20260518/) | 9 |
| 2026-05-17 | [qwen36-4090-mtp-pr22673-deep-20260517/](results/qwen36-4090-mtp-pr22673-deep-20260517/) | 22 |
| 2026-05-17 | [qwen36-4090-openclaw-mtp4-optimization-20260517/](results/qwen36-4090-openclaw-mtp4-optimization-20260517/) | 1 |
| 2026-05-15 | [qwen36-4090-openclaw-mtp4-systemd-20260515/](results/qwen36-4090-openclaw-mtp4-systemd-20260515/) | 1 |
| 2026-05-14 | [qwen36-4090-openclaw-mtp4-c1-cache-20260514/](results/qwen36-4090-openclaw-mtp4-c1-cache-20260514/) | 16 |
| 2026-05-13 | [qwen36-4090-extreme-20260513/](results/qwen36-4090-extreme-20260513/) | 16 |
| 2026-05-13 | [qwen36-4090-format-fix-20260513/](results/qwen36-4090-format-fix-20260513/) | 9 |
| 2026-05-13 | [qwen36-4090-mtp-extreme-20260513/](results/qwen36-4090-mtp-extreme-20260513/) | 15 |
| 2026-05-13 | [qwen36-4090-next-20260513/](results/qwen36-4090-next-20260513/) | 25 |
| 2026-05-13 | [qwen36-4090-openclaw-mtp4-20260513/](results/qwen36-4090-openclaw-mtp4-20260513/) | 8 |
| 2026-05-13 | [qwen36-4090-openclaw-mtp4-longctx-20260513/](results/qwen36-4090-openclaw-mtp4-longctx-20260513/) | 46 |
| 入库 2026-05-04 | [gemma4-vs-qwen35-ud/](results/gemma4-vs-qwen35-ud/) | 332 |
| 入库 2026-05-04 | [hermes-bench/](results/hermes-bench/) | 264 |
| 入库 2026-05-04 | [model-compare-27b-v2/](results/model-compare-27b-v2/) | 246 |
| 入库 2026-05-04 | [model-compare-27b-vs-35b/](results/model-compare-27b-vs-35b/) | 330 |
| 入库 2026-05-04 | [model-compare-agentic/](results/model-compare-agentic/) | 115 |
| 入库 2026-05-04 | [model-compare-v2/](results/model-compare-v2/) | 138 |
| 入库 2026-05-04 | [model-compare/](results/model-compare/) | 103 |
| 入库 2026-05-04 | [nemotron-thinking-specialized/](results/nemotron-thinking-specialized/) | 65 |
| 入库 2026-05-04 | [nemotron-vs-27b/](results/nemotron-vs-27b/) | 328 |
| 入库 2026-05-04 | [nemotron-vs-qwen35-ud/](results/nemotron-vs-qwen35-ud/) | 327 |
| 入库 2026-05-04 | [omnicoder-vs-27b/](results/omnicoder-vs-27b/) | 424 |
| 入库 2026-05-04 | [qwen-nonstream-patterns-grid/](results/qwen-nonstream-patterns-grid/) | 7 |
| 入库 2026-05-04 | [qwen-nonstream-patterns/](results/qwen-nonstream-patterns/) | 4 |
| 入库 2026-05-04 | [qwen-single-user-bench-parser-fix/](results/qwen-single-user-bench-parser-fix/) | 5 |
| 入库 2026-05-04 | [qwen-single-user-bench-parser-heuristic/](results/qwen-single-user-bench-parser-heuristic/) | 5 |
| 入库 2026-05-04 | [qwen-single-user-bench-reasoning-none/](results/qwen-single-user-bench-reasoning-none/) | 6 |
| 入库 2026-05-04 | [qwen-single-user-bench/](results/qwen-single-user-bench/) | 7 |
| 入库 2026-05-04 | [qwen27-ud-vs-qwopus-v3/](results/qwen27-ud-vs-qwopus-v3/) | 462 |
| 入库 2026-05-04 | [qwen3-reasoning/](results/qwen3-reasoning/) | 1 |
| 入库 2026-05-04 | [qwen35-27b-vs-qwen36-27b-q5xl-128k/](results/qwen35-27b-vs-qwen36-27b-q5xl-128k/) | 289 |
| 入库 2026-05-04 | [qwen35-27b-vs-qwen36-27b-q5xl/](results/qwen35-27b-vs-qwen36-27b-q5xl/) | 305 |
| 入库 2026-05-04 | [qwen35-35b-a3b-uncensored-chat-bench/](results/qwen35-35b-a3b-uncensored-chat-bench/) | 5 |
| 入库 2026-05-04 | [qwen36-dflash-4090/](results/qwen36-dflash-4090/) | 24 |
| 入库 2026-05-04 | [qwen36-lucebox-main-maxperf-4090/](results/qwen36-lucebox-main-maxperf-4090/) | 25 |
| 入库 2026-05-04 | [qwopus-v3-prompt-adaptation/](results/qwopus-v3-prompt-adaptation/) | 3 |
| 入库 2026-02-13 | [imagegen/](results/imagegen/) | 33 |
