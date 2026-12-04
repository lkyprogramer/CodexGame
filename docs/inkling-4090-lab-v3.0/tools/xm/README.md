# XM：Inkling 与 Qwen4 的公共评测底座

合同：[xm00_contract.json](xm00_contract.json)（XM-00，v3.0.171 冻结；v3.0.173 的 XM-00b 修订见下；两个模型都还没有结果）。`xm.py` 只用标准库：

```bash
python3 -IB tools/xm/xm.py corpus  "$OUT" --pkg <本包 21e1ce9 的 git archive> --java <commons-lang 3.22.0 tarball> --en "$LAB/runs/t17/inputs/corpus.txt"
python3 -IB tools/xm/xm.py plan    "$OUT" "$PLAN"
python3 -IB tools/xm/xm.py verify  "$PLAN" results.jsonl
python3 -IB tools/xm/xm.py bpb     "$PLAN" inkling.jsonl qwen4.jsonl
python3 -IB tools/xm/xm.py selftest "$TMP"
```

- **按字节比，不按 token 比。** 窗口是语料的一段字节区间，边界前移到 UTF-8 字符起点。模型只给起点 ≥ `score_from` 的 token 打分，bpb = Σnll /（ln2 × 这些 token 覆盖的字节数）。不加 BOS，不套聊天模板，特殊 token 的字面串按普通文本编码。
- **v1 测量集**（[plan](v1/plan.json)，plan_id `32694da8…`；[语料清单](v1/corpus_manifest.json)）：E1 短窗 251 个（8 KiB 窗口，后 4 KiB 打分；en 72、zh 35、py 72、java 72）；E1 长窗 48 个（en、zh 各 8 个位置，同一段 4 KiB 分别配 4 / 28 / 124 KiB 上下文，用来覆盖 QSA 超过 2,051 个位置的稀疏区）；E3 5 个提示（en 1 / 8 / 32 / 128 KiB，zh 32 KiB），各 decode 256 token。语料文件在 4090 的 `runs/xm/corpus_v1`，可从固定来源逐字节重建。
- **语料来源**：en 为 T17 语料（llama.cpp b12751 的 markdown 和 Python，公开，两个模型多半都见过）；zh 为本包 21e1ce9 的 12 份中文文档，py 为本包的 Python 工具（都写于 2026-11/12，推断两个模型都没见过；部分由模型写成，两边的 loss 都会偏低）；java 为 Apache Commons Lang 3.22.0 的 `lang3` 顶层源文件。
- **结果行**：每个 plan 项一行 JSON，含 `item`、`window_sha256`、`reconstruct_ok`、`env`、`first_scored_byte`（E1）和 `receipt`（`astral.run_receipt.v1`，见 fork 的 `crates/obs`）。
- **verify 拒收**：未知、缺失或重复的项；回执字段不全；同一文件内身份漂移；`numerics_profile` 与记录的环境不符（例如标 KV8，实际跑 f16）；窗口 hash 不符；token 解码后不等于窗口字节；打分字节数与第一个打分 token 对不上；E3 缺阶段计时。`selftest` 和 [tests/test_xm.py](../../tests/test_xm.py) 逐条注入这些错误，每条都必须被拒。
- **统计**：比值估计。配对差 B − A 用 cluster bootstrap（10,000 次，种子 20261204）：短窗按来源文档聚类，文档少于 8 个时（en）按连续 8 个窗口分块；长窗按位置聚类。
- **XM-00b**（v3.0.173，在任何 E1 / E3 运行之前）：
  - 引擎对 `ASTRAL_KV8` 只看是否设置（`inkling.rs` 的 `kv8()`），`=0` 也会开 KV8。所以 `inkling/A1/f16` 改为要求不设 `ASTRAL_KV8`，原来是"不设或为 0"。selftest 新增负对照"NC3 KV8=0 labelled f16"。
  - 新增 profile `qwen4/strata/ud-q4km`（Strata 0.2.26 的 Qwen4 引擎，与 NInfer 用同一份 UD-Q4_K_M）。
- **XM-01 运行**（[xm01_run.sh](xm01_run.sh)，v3.0.175 运行前提交）：
  ```bash
  bash tools/xm/xm01_run.sh MAIN SCORER COMMIT
  ```
  先比较 MAIN 与 SCORER 的预填 logits（K22 的 f16 与 kv8 manifest），必须逐字节一致；然后 E1 kv8、f16，E3 kv8、f16 各 5 轮。结果在 `runs/xm/xm01_*`。
- **XM-00c**（v3.0.176，Qwen4 任何结果之前）：新增 profile `qwen4/llamacpp/ud-q4km` 和打分器 [llama/xm_llama_score.cpp](llama/xm_llama_score.cpp)（`xm-llama-score`）。命令行、jobs 和结果行与 `astral xm-score` 相同。构建方式：
  ```bash
  cmake -S tools/xm/llama -B BUILD -DLLAMA_SRC=/path/to/llama.cpp -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=89 -DCMAKE_BUILD_TYPE=Release
  cmake --build BUILD -j 12 --target xm-llama-score
  ```
  运行 XM-02 的 llama.cpp 部分：
  ```bash
  bash tools/xm/xm02_llama_run.sh SCORER
  ```
  依次做资产清单、显存探测（最长 E1 任务，输出丢弃）、E1、E3（5 轮）。
- **XM-00d**（v3.0.178）：profile `qwen4/strata/ud-q4km` 固定引擎参数（`XM_STRATA_ARGS`）和可执行文件的 sha256，只跑 E3。runner 为 [strata/strata_xm.py](strata/strata_xm.py)：每个 job 起一次 `strata` generate，并去掉所有 `STRATA_*` 变量。运行：
  ```bash
  bash tools/xm/xm02_strata_run.sh
  ```
- **XM-00e**：E4 的 QCB 套件 hash、中文和数学各 4 题、T17 检索长度，在第一次跑 E4 之前以修订形式冻结。
- **XM-01 runner**（[xm_run.py](xm_run.py)，需要 `tokenizers`，在 4090 的 venv 里用 `-I` 运行）：
  ```bash
  python -I tools/xm/xm_run.py run "$PLAN" "$CORPUS" tokenizer.json model.gguf astral out.jsonl --suite e1 --profile inkling/A1/kv8 --commit "$FORK_COMMIT"
  ```
  - 分词前去掉 added tokens，等同 tiktoken 的 `encode_ordinary`。
  - 用 byte-level 字母表还原每个 token 的字节，窗口必须能逐字节重建。
  - 引擎在干净的环境中运行：丢掉继承的 `ASTRAL_*` 和 `XM_*`，只设 profile 的变量和身份变量。
  - 引擎命令为 fork 的 `astral xm-score`；跑完后自动执行 `verify`。E3 用 `--rounds 5`，每轮写一个文件。
  - **E3 报告**（v3.0.177）：引擎运行期间，`nvidia-smi` 每 250 ms 只读采样一次显存和板卡功耗。每个 job 的时间窗按 prefill + decode 的时长计算，终点是引擎在 stderr 打出的进度行；runner 在窗口内取显存峰值、平均和最大功耗，写入结果行的 `device`。另写 `output_bytes` 和 `output_bytes_after_first`，是解码文本的字节数，added token 按其文本计。
  - 汇总命令（各指标在各轮间的中位数、最小值、最大值）：
    ```bash
    python3 -I tools/xm/xm.py e3 "$PLAN" e3_kv8.jsonl [other.jsonl]
    ```
    参数给 `--rounds` 写出的 `.r<n>` 之前的文件名即可。decode 阶段只含第一个 token 之后的 `output_tokens - 1` 步，所以 tok/s 和 byte/s 都只计第一个 token 之后的部分。
