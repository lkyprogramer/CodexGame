# 复现与分析脚本索引

本目录保留本轮 Colab A100-40GB 五大方向实验的核心代码与统计分析脚本（全部 `23` 个 `.py` 文件已通过 `ast.parse` 语法校验，排除 `colab_web_ssh.py`、`drive_io.py`、`entry.py`、`verify.py` 等一次性隧道/传输脚本）。

> **运行环境基线**（来自 [../metrics/admit.txt](../metrics/admit.txt)）：Python `3.13.18` · PyTorch `2.14.1+cu130` · CUDA `13.0` · `transformers==5.24.1` · `tokenizers==0.23.1` · `safetensors 0.8.0` · `NVIDIA A100-SXM4-40GB`。纯统计脚本（`analyze_*.py`）仅依赖 Python 标准库（`json/gzip/random/statistics`），可在任意本机直接运行。

| 子目录 | 脚本 | 作用与类别 |
|---|---|---|
| `d1/` | `make_formal_data.py` | 生成无重叠四题族数据集 `formal_{train,dev,confirm}.jsonl` |
| `d1/` | `g1_formal.py` | Base (`B`) / Mini (`M`) 原生 R1/R2/R3 行为诊断（GPU） |
| `d1/` | `g2_gates.py` | 48 门控遥测、受控消融与 144 矩阵双向互换（GPU） |
| `d1/` | `g3_teachers.py` | 生成 `formal_train.jsonl` 教师 logits（Top-64，GPU） |
| `d1/` | `g3_train.py` | `ctrl_all` / `l06_v_forget` / `lora` 零初始化增量训练（GPU） |
| `d1/` | `g3_confirm.py` | 留出盲评（Part A `bs=16`、Part B `bs=1`、Part C OOD、Part D 零样本迁 `M`，GPU） |
| `d1/` | `analyze_g1_formal.py` / `analyze_g2.py` / `analyze_g3_dev.py` / `analyze_g3_confirm.py` | 方向 1 汇总与 10,000× 聚类配对 bootstrap（CPU） |
| `d2/` | `d2_dflash2_model.py` | 对齐 `dflash2.rs` / `dspark.cu` 的 PyTorch DFlash2 草稿模型（含 `embed_norm`） |
| `d2/` | `d2_verify_and_extract.py` | Gate 1 (`M R3`)、Gate 2 (36v tap 选择) 与离线特征抽取（GPU） |
| `d2/` | `d2_train_and_eval.py` | Phase 2 6 臂微调与评估（v2 最终版，GPU） |
| `d2/` | `d2_ood_check.py` | Phase 3 120 块一致性复核 + `fc_only_dpace_sel` + 16 条跨模板 OOD（GPU；注意报告已重算精确配对 CI） |
| `d2/` | `analyze_d2.py` | 方向 2 汇总与配对 bootstrap（CPU） |
| `d3/` | `d3_models.py` | v4：`Qwen3.5-2B-Base` 7 臂包装器 + chunk 级并行 `bounded_write` |
| `d3/` | `d3_gate0.py` | Gate 0 恒等、并行==增量、零未来泄露与显存探针（GPU） |
| `d3/` | `d3_train_and_eval.py` | v4：`FP32MasterAdamW` + 差异化 `bridge_lr` + 断点续跑主训练/评测脚本（GPU） |
| `d3/` | `d3_open_gate_diag.py` | **已就绪未运行**：`alpha_init=0.55` 开门因果诊断（复联直接跑，GPU） |
| `d3/` | `analyze_d3.py` | 方向 3 汇总与 10,000× 逐题配对 bootstrap（CPU） |
| `d5/` | `d5_loopquant.py` | 首轮 `M_R3` Gate 0 与 30 步静态 KL 校准（GPU） |
| `d5/` | `d5_part2_fast.py` | 3 模型（`M_R3`/`B_R3`/`M_c32_R2`）完整消融与 SM89 赢家验证（GPU） |
| `d5/` | `analyze_d5.py` | 方向 5 全词表 KL 与 10,000× 聚类配对 bootstrap（CPU） |
