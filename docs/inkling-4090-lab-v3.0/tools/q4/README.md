# Q4：Qwen4-35B-A3B 接入的 Lab 侧工具

在 4090 上运行。`venv-q4`（新目录）里是 transformers `4906c77ca06737ecc56649c731cf105848224877`（`5.26.0.dev0`，`modeling_qwen4_moe.py` sha256 `58a0fbc6…`，与评估所读的文件相同）和 tiktoken 0.14.0；torch 2.15.0+cpu 等依赖通过 `.pth` 复用 `venv-convert`。全部用 `python -I` 运行，脚本放在下载目录之外。

- [q4_ple_oracle.py](q4_ple_oracle.py)：构造 transformers 的 `Qwen4MoeTextNGramEmbedding`，把 160,003,584 行的表换成直接返回行号的模块，导出常数（3 个乘子、16 个素数、offset、补齐后的行数）和 5 组序列的 id，结果见 [results/ple_hash_oracle.json](results/ple_hash_oracle.json)。fork `q4-m0` 的 `ple_hash.rs` 以它为测试向量。
- [q4_tok_parity.py](q4_tok_parity.py)：Q4-TK 第 0 步。按 `tokenization_qwen4.py`（849378c）的参数自己构造 tiktoken Encoding，不导入下载的模块；与 `tokenizer-compat/tokenizer.json`（HF tokenizers 0.23.3）逐 id 比较。结果见 [results/tok_parity_20261204.json](results/tok_parity_20261204.json)：248,044 个基础 token 的字面形式全部一致；本包文档和 fork 源码 369 段（555K token）、26 条边界用例、3,000 条随机 Unicode 的编码全部一致；前 33 个特殊 token 一致，248077–248319 这 243 个保留槽位在 tokenizer.json 里没有定义（引擎解码时须单独处理）。结论：引擎可以沿用 HF tokenizers 路径，Rust 侧（tokenizers 0.21）的 parity 另测。
- **M1 的 CPU reference 夹具（v3.0.179）**：三个脚本都直接构造 transformers 的模块，用种子随机权重（norm 权重也随机，这样丢了 `1 + w` 会被发现），配置取小尺寸，float32，不带 cache。结构按 release 保留：4 条流；n-gram 3；PLE conv kernel 4，dilation 3；value head 数为 key head 的 2 倍；sigmoid 输出门；compress 4；4 个 indexer head。结果文件在 [results/](results/)，同一份文件也是 fork 测试的 testdata。
  - [q4_hcple_oracle.py](q4_hcple_oracle.py)：`Qwen4MoeTextGatedResidual`（分带与不带 inject 两种）和 `Qwen4MoeTextPLELayer`，16 个 token，其中 3 个 EOS。
  - [q4_gdn_oracle.py](q4_gdn_oracle.py)：`Qwen4MoeTextGatedDeltaNet`，20 个 token。整段走 chunk 路径，并记录它与逐 token 路径的最大差（1.2e-6）。
  - [q4_qsa_oracle.py](q4_qsa_oracle.py)：`Qwen4MoeTextAttention` 加 indexer，27 个 token，budget 8（2 个块），从第 12 个 query 起开始丢块。记录每个 query 保留的位置；top-k 切点上的分数差小于 1e-4 时换种子（本次最小差 0.045）。
  - [q4_model_oracle.py](q4_model_oracle.py)（v3.0.180）：`Qwen4MoeForCausalLM` 用一个通过校验的小尺寸 `Qwen4MoeTextConfig` 构造，共 6 层：GDN、带 PLE 的 GDN、GDN、QSA、GDN、QSA；MoE 为 8 个专家取 top-2，外加共享专家。导出 27 个 token 的 logits、每层的输出流和每个 QSA 层保留的位置。张量按 float32 写进 `.bin`，由 JSON 建索引；同样的种子生成的结果逐字节相同。
- **真实权重的 CPU 参考前向（v3.0.181）**：脚本在 4090 的 `$LAB/scratch/` 下运行，读 `scratch/safe_io.sh` 判断当前能否构建和做重 IO。
  - [q4ref_run.sh](q4ref_run.sh)：在 `src/q4m0` 构建指定提交的 `astral`，用 HF tokenizers 对每条提示分词，再以 nice 运行 `astral qwen4-ref`，记录峰值 RSS。
  - [q4ref_llama.sh](q4ref_llama.sh)：把同一组 id 写成 E1 job（`first = 1`），用 `xm-llama-score` 在 CPU 上逐 token 打分（`CUDA_VISIBLE_DEVICES` 为空，不建 GPU context）。这只是诊断，身份变量只为满足打分器的检查。
  - [q4ref_nople.sh](q4ref_nople.sh)：用 `--no-ple` 重跑同样的提示，作为负控。
  - [q4ref_cmp.py](q4ref_cmp.py)：对齐并比较三方的逐 token NLL，写 `cmp.json`；[q4ref_show.py](q4ref_show.py)：打印每个位置的 top-5。
  - 结果在 [results/ref_20261204T212425Z](results/ref_20261204T212425Z/)。logits（f32，共 45 MB）只留在 4090，`logits.sha256` 记录它们的 hash。
- **Q4-08 的 GPU 对照（v3.0.182）**：合同见 07 的 Q4 M1 行。
  - [q4ref_dump.sh](q4ref_dump.sh)：复制已构建的 `astral`，以 nice 重跑 `qwen4-ref` 并导出每层输出，要求 logits 与之前的 oracle 逐字节相同。由 `safe_io.sh` 把关，计时阶段一开始就停止运行。
  - [q4gpu_queue.sh](q4gpu_queue.sh)：即 queue x。等 queue w 结束，确认 GPU 空闲后，对每条提示运行 `qwen4-gpu --teacher … --generate 32`，每 1 s 记录一次显存（只读查询），前后都运行 guard，最后调用比较脚本。
  - [q4gpu_cmp.py](q4gpu_cmp.py)：纯 Python（4090 没有 numpy），计算 G1–G3 与报告项，写 `cmp.json`，最后一行为判定。已在控制机上用合成数据测过：噪声 1e-5 判 PASS，3e-2 判 FAIL。
  - **v3.0.183**：比较器先过 G0（token 与 `.ids` 逐 id 相同、尺寸正确、所有数组和 NLL 有限），再从 `<p>.stepwise.f32` 的原始值重算 G3；缺这个文件时 G3 记为待核，判定为 INCOMPLETE。`cmp.json` 记录各输入文件的 sha256。合成数据测过 PASS、NaN、argmax 不一致和缺文件四种情况。queue x 在 QUEUE_DONE 之前写 `RESULT PASS | INCOMPLETE | FAIL`，后续队列只认这一行；二进制改为 `astral-q4-67b537b4`。
  - [q4ref_cmp.py](q4ref_cmp.py)（v3.0.183 起）先过同样的门禁：token 序列与 `.ids`、llama.cpp job 逐 id 相同，所有 NLL 和 f32 logits 都有限，最后一行为 `gate PASS` 或 `gate FAIL`。v3.0.181 的结果复核为 gate PASS，数字不变；原来的 `cmp.json` 保留为 `cmp.v181.json`。
- **Q4-09 / Q4-09b（v3.0.183，合同见 07 的 Q4 M1 行）**：
  - [q4_09_run.sh](q4_09_run.sh)：资产哈希 → E1 / E3 job（`xm_run.py jobs`）→ 按 CAP 筛选（16,384，内存探针失败时降到 8,192）→ 记 `qwen4-inspect` 账本 → E1 → verify → 分块不变（每次 37 个 token）与重放 → E3 → `q4_09.py cmp`。
  - [q4_09.py](q4_09.py)：`filter`、`pick`、`run`、`verify`、`cmp` 五个子命令；先数非有限的 NLL，再算 G1–G4。
  - [q4_09b_run.sh](q4_09b_run.sh)：6,144 个 token 的 GPU 逐层导出（第 1、3、39 层），再加 G7 的三次附加运行（重跑、`--score-bytes 1`、修复前的二进制，各取第 3、39 层），然后在 CPU 上以 nice 逐层运行 `qwen4-ref --layer`，最后比较。
  - [q4_09b_cmp.py](q4_09b_cmp.py)：G0、G5、G6、G7。合成数据测过 PASS、NaN、G7 不逐位、非确定性下的有界差和缺文件五种情况。
  - [q4_05a_queue.sh](q4_05a_queue.sh)：即 queue 2026-12-05a。等 queue x 写出 `RESULT PASS` 后，依次运行 Q4-09 和 Q4-09b，工具取自解包后的本包。
  - [results/inspect_67b537b4](results/inspect_67b537b4/)：修复后的显存账本（chunk 1024 与 128），含 `indexer_raw_ring` 与 `indexer_scores` 两项。
- [q4_scale_scan.py](q4_scale_scan.py)：读 NVFP4 shard 的专家 `weight_scale_2` / `input_scale` 并抽查块 scale 字节，判断 gate、up 能否共用一个 `mat_scale` 合成 `gate_up`。
- [results/inspect_20261204T164016Z](results/inspect_20261204T164016Z/)（v3.0.174，4090，资产全部校验后运行，只读 header，不用 GPU）：
  - **`qwen4-inspect` 对 NVFP4 `7d83fac` 通过**（fork `q4-m0` `4475c943` 的 release 二进制，sha256 前 16 位 `98996eb348f37d5a`）：124,267 个张量、11 个 shard，catalog 没有问题；PLE 哈希常数存储值与推导值一致，`problems` 为空，表的 scale 为 0.005126953125。
  - 官方 BF16 `849378c` 按下载清单只取了 33 个 shard 中的 5 个（11、12、31–33），inspect 要求每个索引张量都在本地，报"No such file"，属预期；catalog 已用 33 个 header 的 fixture 测过。
  - **scale 扫描**：40 层、10,240 对专家的 gate 与 up `weight_scale_2` 全部相等，`gate_up` 可以直接按行拼接（`stack_nvfp4_rows`），不需要重新取整；抽查 4 个专家 / 层共 31,457,280 个块 scale，没有负值或 NaN；`input_scale` 有 73 个不同值。
