# Q4：Qwen4-35B-A3B 接入的 Lab 侧工具

在 4090 上运行。`venv-q4`（新目录）里是 transformers `4906c77ca06737ecc56649c731cf105848224877`（`5.26.0.dev0`，`modeling_qwen4_moe.py` sha256 `58a0fbc6…`，与评估所读的文件相同）和 tiktoken 0.14.0；torch 2.15.0+cpu 等依赖通过 `.pth` 复用 `venv-convert`。全部用 `python -I` 运行，脚本放在下载目录之外。

- [q4_ple_oracle.py](q4_ple_oracle.py)：构造 transformers 的 `Qwen4MoeTextNGramEmbedding`，把 160,003,584 行的表换成直接返回行号的模块，导出常数（3 个乘子、16 个素数、offset、补齐后的行数）和 5 组序列的 id，结果见 [results/ple_hash_oracle.json](results/ple_hash_oracle.json)。fork `q4-m0` 的 `ple_hash.rs` 以它为测试向量。
- [q4_tok_parity.py](q4_tok_parity.py)：Q4-TK 第 0 步。按 `tokenization_qwen4.py`（849378c）的参数自己构造 tiktoken Encoding，不导入下载的模块；与 `tokenizer-compat/tokenizer.json`（HF tokenizers 0.23.3）逐 id 比较。结果见 [results/tok_parity_20261204.json](results/tok_parity_20261204.json)：248,044 个基础 token 的字面形式全部一致；本包文档和 fork 源码 369 段（555K token）、26 条边界用例、3,000 条随机 Unicode 的编码全部一致；前 33 个特殊 token 一致，248077–248319 这 243 个保留槽位在 tokenizer.json 里没有定义（引擎解码时须单独处理）。结论：引擎可以沿用 HF tokenizers 路径，Rust 侧（tokenizers 0.21）的 parity 另测。
- [q4_scale_scan.py](q4_scale_scan.py)：读 NVFP4 shard 的专家 `weight_scale_2` / `input_scale` 并抽查块 scale 字节，判断 gate、up 能否共用一个 `mat_scale` 合成 `gate_up`。等专家 shard 下载完成后运行。
