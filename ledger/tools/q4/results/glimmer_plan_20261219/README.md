# Glimmer 1.5 方案的依据（v3.0.480，2026-12-19）

方案：`projects/glimmer/Muse_Glimmer_1.5_4090_接入与对比方案_20261219.md`（仓库根目录下）。本轮只做调研和计算，没有下载模型，没有停生产，没有任何 GPU 测量。

## 结论

- [事实] `UD-Q4_K_XL` 的所有权重矩阵都是 Q4_K，一步 decode 读 14.92 GB 权重（不含词嵌入），另读全局 KV 每 token 13,312 B。
- [推断] plain decode 的带宽下限：8K 63.0、200K 53.6 tok/s。第三方在 4090 上用 llama.cpp 测 1.0 版，已到下限的 73–82%。
- [推断] 同样的 token 数下，39 个 pi 任务的墙钟是 Qwen4 的 2.4–3.5 倍；总工作量降到 29–41% 才打平。
- [事实] 生产日志没有提示内容，只有计数、计时和回答的 token id。

## 文件

| 文件 | 内容 |
|---|---|
| [gguf_ud_q4_k_xl.txt](gguf_ud_q4_k_xl.txt) | 主模型文件头：元数据，按类型和形状汇总的张量（[glimmer_gguf_header.py](../../glimmer_gguf_header.py)，只下载前 24 MB） |
| [gguf_dflash_q4_k_m.txt](gguf_dflash_q4_k_m.txt) | 草稿模型文件头 |
| [projection.txt](projection.txt) | 下限、显存、样本量、pi 任务换算（[glimmer_projection.py](../../glimmer_projection.py)，输入是 [v3.0.454 的 r3](../q4_pa_20261216/r3/analysis.txt)） |
| [prod_log_agg.txt](prod_log_agg.txt) | 生产日志汇总：1,141 个请求、24 次启动，混有门控脚本的请求。只有计数和比值 |

## 外部来源（2026-12-19 读取）

| 内容 | 来源 |
|---|---|
| 结构、跑分、INT4 / NVFP4 方案与精度损失（作者自报） | [Meta 模型卡](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B)、[INT4 规格](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-INT4/blob/main/qat_quantization_spec.json) |
| 文件大小与哈希、KLD、草稿接受率 24.1–24.8%（作者自报） | [Unsloth 仓库](https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF)（`29b3d2c3`）、[Unsloth 说明](https://unsloth.ai/docs/models/muse-glimmer) |
| 启动参数 | [Meta 入门说明](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B/blob/main/GETTING_STARTED.md)、[llama.cpp 投机解码文档](https://github.com/ggml-org/llama.cpp/blob/master/docs/speculative.md) |
| llama.cpp 状态 | [#35153](https://github.com/ggml-org/llama.cpp/pull/35153) 已合并（`b4db4ebf`）；[#35154](https://github.com/ggml-org/llama.cpp/pull/35154) 未合并；[#27783](https://github.com/ggml-org/llama.cpp/issues/27783) 未关闭 |
| 4090 上 1.0 版的速度（第三方） | [hardware-corner.net](https://www.hardware-corner.net/hardware-for-muse-glimmer-30b-llm/)，llama.cpp `153d324bc` |
| 5090 上草稿提速 74.9 → 233.4 tok/s（作者自报） | [1.0 模型卡](https://huggingface.co/meta-models/Muse-Glimmer-30B) |
| 4090 走 PTX 兜底 | [ExecuTorch 导出说明](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B-ExecuTorch/blob/main/cuda-int4-text/provenance/provenance.json) |
| 微调显存 | [Unsloth 微调说明](https://unsloth.ai/docs/models/muse-glimmer/train)（1.0，序列长度 1,024） |
| 轨迹筛选的效果 | [arXiv 2607.17205](https://arxiv.org/abs/2607.17205)，只读了摘要 |

## 限制

- 换算里的 Glimmer 速度（prefill 2,000 / 5,000，decode 100 / 160 / 220 tok/s）是假设，不是测量。
- 样本量用的是 Qwen4 的任务内方差，Glimmer 的方差未知。
- 下载源测速只取了 80 MB：hf-mirror 22.8 MB/s，直连 huggingface.co 超时，ModelScope 没有这个仓库（404）。
