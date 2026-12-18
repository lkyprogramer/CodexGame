# usage.cached_tokens（v3.0.418，2026-12-13）

起因 [事实]：pi 多轮对话里 cache 一直显示 0。pi `openai-completions.js` 从 `usage.prompt_tokens_details.cached_tokens`（再退到 `prompt_cache_hit_tokens`、`cached_tokens`）读取缓存命中数；服务只返回 `prompt_tokens`、`completion_tokens`、`total_tokens`。引擎其实已经在复用前缀（请求日志 `reused_tokens`），只是这个数没回到 HTTP。

改动：fork [4dfa4c4](https://github.com/lkyprogramer/inkling-4090-engine/commit/4dfa4c4c37263fa187fb34a348604be43c9d151b)，`Event::Done` 带上 `cached`（Qwen4 引擎取 `Stats.reused`，通用引擎为 0），`usage` 增加 `prompt_tokens_details.cached_tokens`（不超过 prompt_tokens）。流式（include_usage）与非流式都有。推理路径没改。

验证 [事实]：
- [build.txt](build.txt)：fmt 0、astral-api 单测 0（半关闭非流式用例断言 cached_tokens）、build 0。
- 生产切换：guard 前后 0，30 s 内就绪。[prod_IDENTITY.json](prod_IDENTITY.json)。
- [http_probe.txt](http_probe.txt)：经 nginx 3 轮 × 流式/非流式，第 2、3 轮 cached_tokens = 上一轮 prompt + 回答，与请求日志 reused_tokens 一致。
- [pi_t5.txt](pi_t5.txt)：pi 1.10.0 三轮对话（含 read/edit 工具），每个请求 cacheRead = 上一请求 total，input 只剩 17–25。

回滚：`cp bin/astral.a82adce6 bin/astral` 后 restart（run.sh 与 IDENTITY 备份为 `*.pre-cached-20261213`）。

脚本：[pc_deploy.py](pc_deploy.py)、[pc_probe.py](pc_probe.py)、[pi_t5.sh](pi_t5.sh)；构建沿用 [../scripts/pk_build.sh](../scripts/pk_build.sh)。
