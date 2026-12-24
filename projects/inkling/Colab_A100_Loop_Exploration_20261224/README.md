# Colab A100-40GB 五大方向循环探索归档（2026-12-24）

本目录将 Run ID **`ib-20261223134719-3fffbd`** 在 Google Colab `NVIDIA A100-SXM4-40GB` 上执行的五大方向探索（完整分析汇报、机器可读 metrics、校验回执、可复现脚本与后续 AI 接手方案）统一归档，方便后续人类或 AI 代理零损失接手。

> **零运行时副作用声明** `[事实]`：本轮实验全部在独立的 Colab A100-40GB 实例上完成，未修改 `inkling-4090-engine` 源码，未触碰 4090 生产服务与 `~/capture` 日志。当前 Colab 云端 `Active assignments: 0`（`0.00 CU/hr`，余额读数 `200.00 CU`）。

## 一、AI 接手 30 秒速览（推荐阅读顺序）

1. **先读** [HANDOFF_AND_NEXT_STEPS.md](HANDOFF_AND_NEXT_STEPS.md) — 4090 落地优先级（P0/P1/P2）、Colab 断点续跑 SOP、7 条已验证工程踩坑防雷表。
2. **机器读取** [metrics/metrics_summary.json](metrics/metrics_summary.json) 与 [metrics/cu_usage_ledger.json](metrics/cu_usage_ledger.json) — 全部 5 方向的核心量化指标、配对 CI、状态标志、SHA-256 与 CU 账本。
3. **总览汇报** [reports/00_MASTER_COLAB_A100_EXPLORATION_SUMMARY.md](reports/00_MASTER_COLAB_A100_EXPLORATION_SUMMARY.md) — 跨方向结论串联与完整校验索引。
4. **按需深入单方向完整报告与脚本**（见下方总表）。

## 二、五大方向状态与核心指标总表

| 方向 | 状态 | CU（实测） | 核心实证结论 | 完整报告 | 原始回执 / 脚本 |
|---|---|---:|---|---|---|
| **1. Inkling Base/Mini 诊断 + C32（R3→R2）控制器蒸馏** | **100% 完成** | `20.77` | `[事实]` `g3b_ctrl_c32_kl`（`28.42M` FP32 控制器 + 跨遍查询，转 BF16 仅 `54 MiB`）在盲评 `formal_confirm.jsonl` 3 种子闭合 **`95.4%`** `R3−R2` 差距（`s4090 +99.6%`、`bs=1 CHUNK=8 +94.7%`、`R1_diff=0`）；**零样本迁移到未参与训练的 `M`**：`R2 3.2636→2.2391`（闭合 **`87.1%`**，`dAcc +0.1562 [+0.0312, +0.2969]`）。 | [01 报告](reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md) | [metrics/d1/](metrics/d1/) · [scripts/d1/](scripts/d1/) |
| **2. DFlash2 36-visit `R2-DFlash2` 对齐与 D-PACE** | **100% 完成** | `5.59` | `[事实]` 最佳零样本 tap **`[5, 17, 29, 36]`（`4.175`）**；修复 `embed_norm` 键名（`max_abs_diff=0.0`）。同模板 `test` 上 `fc_only_dpace_sel` 达 `5.0856`（`+0.8299*`）；真跨模板 OOD 上 `raw` 接受长度显著 **`+0.165~+0.215*`**、NLL **`−26.2%`**，但 64 条模板数据过拟合 `selector.hidden_projection`（**不得直接作通用聊天上线**）。 | [02 报告](reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) | [metrics/d2/](metrics/d2/) · [scripts/d2/](scripts/d2/) |
| **3. Qwen3.5-2B-Base 短核心 + 有限写工作区** | **Gate 0 全过 + 5/7 臂**（2 臂 + 开门诊断 `[待验证]`） | ~56 min 断连前 | `[事实]` `bounded_write`（零额外持久状态）通过并行==逐 token 增量（FP32 `rel=1.737e-6`）与零未来泄露（`0.000e+00`）证明；`v4` 显存 `31.97 GiB`。5 臂揭露 **Lazy-Gate 自抑制**（`|alpha_merge|` 停在 `0.0173–0.0203`），`short_core_4_indep (ep1)` 因果干预 `normal−zero_p2: dNLL=+0.0057 [+0.0031, +0.0086]*`；`F1/F3` 在 120 步直答下全臂 `0.000–0.012`。 | [03 报告](reports/03_Short_Core_Bounded_Write_Workspace_Report.md) | [metrics/d3/](metrics/d3/) · [scripts/d3/](scripts/d3/) |
| **4. Qwen4-35B-A3B QLoRA / 可行性与停线审计** | **离线审计 HOLD**（实机 `[待验证]`） | `0.00` | `[事实 + 推断]` `Qwen4-35B-A3B`（`113.65 GB`, `qwen4_moe`）要求 `transformers>=5.26.0.dev0`（`5.24.1` 缺模块）；BF16 扣 PLE 后仍 `~67.7 GiB`，**`A100-40GB` 无法做 F3 Java NLL `+2.34%` 归因参考**；`RadixArk NVFP4`（`46.88 GB`）亦超 40GB。维持 **HOLD**。 | [04 报告](reports/04_Qwen4_35B_A3B_QLoRA_Feasibility_Report.md) | *(无运行产物)* |
| **5. LoopQuant 跨遍激活校准（3 模型）** | **100% 完成** | `8.79` | `[事实]` INT8 KL 爆炸主因是 **`Pass 1`（`86.7%–104.1%`）与 `o_proj`（`93.3%–107.5%`）**，非 `Pass 3`；静态 per-pass PTQ/KL 与 10 步 STE clipping 均失败。零参数 SM89 赢家 **`had128_dyn_protect_p1`** 将 `M_R3` / `B_R3` / `M_c32_R2` 的 KL mean 分别压低 **`−73.8%` / `−75.4%` / `−90.6%`**（`M_c32_R2 max 9.105→0.584`）。 | [05 报告](reports/05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md) | [metrics/d5/](metrics/d5/) · [scripts/d5/](scripts/d5/) |

*(注：方向 1+2+5 实测合计 `35.15 CU`；`colab-web` 断连前读数为 `359.80 CU`，断连后 CLI 读数跳至 `200.00 CU`，原因 `[待验证]`，详见 [metrics/cu_usage_ledger.json](metrics/cu_usage_ledger.json)。)*

## 三、包内目录结构

```text
Colab_A100_Loop_Exploration_20261224/
├── README.md                     # 本文件：AI 接手总入口
├── HANDOFF_AND_NEXT_STEPS.md     # 接手方案、4090 P0/P1/P2 计划、Colab 续跑 SOP 与防雷表
├── reports/                      # 6 份完整详细中文报告（00 总览 + 01–05 各方向）
├── metrics/
│   ├── metrics_summary.json      # 跨 5 方向统一结构化核心指标（由原始回执直接提取）
│   ├── cu_usage_ledger.json      # 完整 CU 余额快照与方向合计账本
│   ├── admit.txt                 # G0 硬件/驱动/PyTorch 实测环境回执
│   ├── d1/                       # G1/G2/G3 汇总、合成题集、压缩回执与 .sha256
│   ├── d2/                       # Gate1/2、Phase2、OOD 回执与 .sha256
│   ├── d3/                       # Gate 0 证明日志、数据校验、5/7 臂结果与统计
│   └── d5/                       # 三模型全量 KL 回执、汇总与首轮局部日志
└── scripts/
    ├── README.md                 # 脚本索引、依赖与复现说明
    ├── d1/ d2/ d3/ d5/           # 23 个核心实验与分析脚本（已通过 AST 语法校验）
```

## 四、外部大权重与原始运行缓存（不进 Git）

以下大文件、权重检查点、离线特征缓存与全量 `d3_train.jsonl`（`3.5 MB`）均留在仓库外，按 Run ID `ib-20261223134719-3fffbd` 保存：

- **本机缓存**：`~/Documents/inkling-results/colab/ib-20261223134719-3fffbd/`
- **Google Drive 镜像**：`colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/`

| 外部资产 | 相对位置 | 体积 / SHA-256 / 备注 |
|---|---|---|
| `g3b_ctrl_c32_kl` 控制器 delta | `g3_out/` | `28.42M` FP32（`~108 MiB`，转 BF16 `~54 MiB`），**P0 4090 接入候选**；详见 [01 报告](reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md) |
| `r2_dflash2_winner/model.safetensors` | `d2/r2_dflash2_winner/` | `989,975,648 B` · SHA `207289ce976b8b76cfe1d6c3aecbb0501e41b426403480c818ca3ff56c9ce579`（**仅研究参照，勿直接上线通用聊天**） |
| `d3_train.jsonl` / `d3_dev.jsonl` / `d3_test.jsonl` | `d3/` | 校验文件见 [metrics/d3/d3_data.sha256](metrics/d3/d3_data.sha256)；`evalset.py` 复用仓库 [ledger/tools/q4/evalset/evalset.py](../../../ledger/tools/q4/evalset/evalset.py) |
| `d5_calib_M_R3.safetensors` | `d5/` | 仅归档负面参考（静态/STE 校准均输给零参数 `had128_dyn_protect_p1`） |

## 五、隐私与复现边界

- 本包不含 API key、SSH 公钥、临时隧道地址、内网 IP、主机用户名、4090 `~/capture` 生产日志或封存 LPW07 768 题。
- 已排除一次性连接与传输脚本（如 `colab_web_ssh.py`、`drive_io.py`、`entry.py`、`verify.py`）。
- 相关历史调研入口：[原生 Inkling 深度调研（2026-12-21）](../Inkling_4090_Native_Loop_Model_and_Engine_Deep_Research_20261221.md)、[Inkling 2 Mini Base 探索方案（2026-12-12）](../Inkling_2_Mini_Base_Exploration_20261212/)、[Q 阶段外部调研与验证方案（2026-12-16）](../../qwen4/Q阶段Loop外部调研与验证方案_20261216.md)、[Qwen4 4090 审核报告（2026-12-12）](../../qwen4/Qwen4_4090_Audit_20261212/README.md)。
