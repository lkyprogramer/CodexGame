# Colab A100-40GB 五大方向自主探索总览报告

- **运行编号（Run ID）**：`ib-20261223134719-3fffbd`
- **硬件环境**：Google Colab `NVIDIA A100-SXM4-40GB`（driver `580.82.07`，`40,960 MiB` VRAM，12 CPUs，`81.71 GiB` RAM，Python `3.13.18`，PyTorch `2.14.1+cu130`，CUDA `13.0`，`transformers==5.24.1`）
- **归档路径**：本仓库 `projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/`；外部大权重与原始运行缓存保留在 Mac `~/Documents/inkling-results/colab/ib-20261223134719-3fffbd/` ↔ Google Drive `colab-lab/qwen4/runs/inkling2/ib-20261223134719-3fffbd/`
- **当前云端状态**：`Active assignments: 0`，`Usage rate: 0.00/hr`，`Current balance: 200.00 CU`（`colab-web` 在方向 3 Stage 1 第 6 臂处断连；随后 CLI 申请 `A100`、`G4` 返回 HTTP 503，`H100` 返回无配额/授权）。
- **仓库隔离**：本轮 Colab 实验期间未修改 `~/Documents/github/CodexGame` 仓库及 4090 运行时；2026-12-24 仅归档文档、轻量级 metrics 与可复现脚本至 `projects/inkling/Colab_A100_Loop_Exploration_20261224/`。
- **证据标注约定**：`[事实]` 直接来自已执行命令、日志与 SHA-256 校验回执；`[推断]` 基于实证数据的判断；`[待验证]` 尚未在对应硬件/规模上实测的项目。

---

## 一、五大方向完成度与核心结论总览

| 方向 | 状态 | CU 消耗（`colab-web` 实测） | 核心实证结论 | 详细报告 |
|---|---|---:|---|---|
| **1. Inkling Base/Mini 诊断 + C32（R3→R2）控制器蒸馏** | **100% 完成并封存** | `20.77 CU` | **重大突破 `[事实]`**：纯控制器 + 跨遍查询（`28.42M` FP32，转 BF16 仅 `54 MiB`）配 Top-64 软 KL 自蒸馏在 blind confirm 上平均闭合 **`95.4%`** `R3−R2` 差距（`s4090` `+99.6%`、`bs=1 CHUNK=8` `+94.7%`、`R1_diff=0`、`R3` 反升 `2.2001→2.0309`）；**零样本迁移到未参与训练的 `M`**：`R2 3.2636→2.2391`（闭合 **`87.1%`**，`dAcc +0.1562 [+0.0312, +0.2969]`）。 | [01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md](01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md) |
| **2. DFlash2 36-visit `R2-DFlash2` 对齐与 D-PACE** | **100% 完成并封存** | `5.59 CU` | **对齐有效但小样本选择器过拟合 `[事实]`**：`M+B_c32_kl (R2)` 最佳零样本 tap 为 **`[5, 17, 29, 36]`（`4.175`）**；修复 `embed_norm` 键名（`max_abs_diff=0.0`）。同模板 `test` 上 `fc_only_dpace_sel` 冲至 **`5.0856`（`+0.8299*`）**；真跨模板 OOD（`n=16`）上 **`raw` 接受长度仍显著 `+0.165~+0.215*`、NLL 降 `26.2%`（`4.652→3.434`）**，但 64 条合成模板过拟合 `selector.hidden_projection`（`ood sel−raw` 从 `+0.208` 跌至 `−0.113`）。 | [02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md](02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) |
| **5. LoopQuant 跨遍激活校准（3 模型）** | **100% 完成并封存** | `8.79 CU` | **反直觉根因 + 零参数 SM89 赢家 `[事实]`**：INT8 KL 爆炸主因是 **`Pass 1`（占总 KL `86.7%–104.1%`）与 `o_proj`（`93.3%–107.5%`）**，不是 `Pass 3`；通道能量方向余弦跌至 `0.490–0.552`，静态 per-pass PTQ/KL 与 10 步 STE clipping 均失败。零参数 **`had128_dyn_protect_p1`** 全面碾压：`M_R3` `−73.8%`（max `−80.8%`）、`B_R3` `−75.4%`、`M_c32_R2` **`−90.6%`（max `9.105→0.584`, `−93.6%`）**。 | [05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md](05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md) |
| **3. Qwen3.5-2B-Base 短核心 + 有限写工作区** | **Gate 0 全过 + 5/7 臂完成**（2 臂 + 开门诊断待复联） | 已跑部分在断连前运行 ~56 min（计入约 ~9 CU `[推断]`） | **数学证明通过 + 懒门控证伪 `[事实]`**：`bounded_write` 零额外持久状态公式通过 FP32/BF16 并行==增量与零未来泄露（`0.000e+00`）证明；`v4` 显存 `31.97 GiB`。5 臂揭露零初始化 **`alpha_merge` 停滞在 `0.017–0.020`**，因果干预下 `short_core_4_indep (ep1)` 的 Pass 2 产生微弱净害（`normal−zero_p2: dNLL=+0.0057 [+0.0031, +0.0086]*`），`F1/F3` 在 120 步直答下全臂 `0.000–0.012`。 | [03_Short_Core_Bounded_Write_Workspace_Report.md](03_Short_Core_Bounded_Write_Workspace_Report.md) |
| **4. Qwen4-35B-A3B QLoRA / 可行性与停线审计** | **离线审计完成**（实机运行 `[待验证]`） | `0 CU`（仅元数据检查） | **维持 HOLD `[事实 + 推断]`**：`Qwen4-35B-A3B`（`113.65 GB`, `qwen4_moe`）需 `transformers>=5.26.0.dev0`（`5.24.1` 缺模块）；BF16 扣 PLE 后仍 `~67.7 GiB`，**40GB 无法做 F3 Java NLL `+2.34%` 归因参考**；`RadixArk NVFP4`（`46.88 GB`）亦超 40GB。按 Q1 停线规则应优先落地 #1+#5+#2，拿到 `80/96GB` 再做参考归因。 | [04_Qwen4_35B_A3B_QLoRA_Feasibility_Report.md](04_Qwen4_35B_A3B_QLoRA_Feasibility_Report.md) |

---

## 二、CU 账本与运行状态说明 `[事实]`

| 检查节点 | 回执文件 | 余额 (CU) | 费率 (CU/hr) | 活跃会话 | 本段增量 |
|---|---|---:|---:|---:|---:|
| 启动基线 | 会话初始读数 | `395.76` | `9.59` | 1 | — |
| 方向 1 · G1 完成 | `after-g1-usage.txt` | `392.57` | `9.59` | 1 | `3.19 CU` |
| 方向 1 · G2 完成 | `after-g2-usage.txt` | `385.38` | `9.59` | 1 | `7.19 CU` |
| 方向 1 · G3-dev 完成 | `after-g3-dev-usage.txt` | `378.17` | `9.59` | 1 | `7.21 CU` |
| 方向 1 · G3-confirm 完成 | `after-g3-confirm-usage.txt` | `374.99` | `9.59` | 1 | `3.18 CU`（**D1 合计 `20.77 CU`**） |
| 方向 2 · 全部完成 | `after-d2-usage.txt` | `369.40` | `9.59` | 1 | **`5.59 CU`** |
| 方向 5 · 全部完成 | `after-d5-usage.txt` | `360.61` | `9.59` | 1 | **`8.79 CU`** |
| 方向 3 · Stage 1 启动前 | 会话读数 | `359.80` | `9.59` | 1 | `0.81 CU`（D3 数据/Gate 0） |
| 方向 3 · 断连后 CLI 读数 | `after-d3-usage.txt` | **`200.00`** | **`0.00`** | **0** | *(注：跳变原因 `[待验证]`)* |

- 方向 1 + 2 + 5（全部 100% 封存的核心实验）实际合计仅消耗 **`35.15 CU`**（远低于初始估算 `70–155 CU`）。
- 断连后 `colab usage` 精确报告 `200.00 CU` 与 `0.00/hr`、`Active assignments: 0`；未对 `359.80 → 200.00` 跳变原因做无证据猜测（标 `[待验证]`，建议用户在 Colab 账单页复核是否为账号配额重置或 CLI/Web 账号差异）。

---

## 三、跨方向主线洞察与 4090 优先落地路线图

### 3.1 最立即可落地的 4090 组合拳：`Inkling R2 + C32 + had128_dyn_protect_p1 + R2-DFlash2` `[推断]`

本轮三大已完成方向正好拼成了一套**互相耦合、缺一不可**的闭环方案：
1. **P0（直接上线候选，零训练）**：在 4090 接入方向 1 产出的 **`g3b_ctrl_c32_kl` delta（BF16 仅 `54 MiB`）** 到 `Inkling-2-Mini (M)` 的 `R2`（36 visits），在真实多 token 代码/对话任务上做独立验收（检查是否保住 `R3` 能力的同时削减 25% 核心算力）。
2. **P0（安全硬前提，零参数）**：方向 5 证明 **`M_c32_R2` 对未缓解 Pass-1 INT8 的敏感度反而比 `M_R3` 高 `1.62×`（`max_kl = 9.105`）**；若 4090 预填开启 INT8，**必须配套 `had128_dyn_protect_p1`**（H128 正交旋转 + Pass 1 保留 BF16/FP16），实测可将 `M_c32_R2` KL mean 压低 **`90.6%`**、max 压低 **`93.6%`**（`0.584`）。
3. **P1（需扩数据重训，严禁直接上线 64 条模板版）**：方向 2 已锁定 36-visit 最佳 tap **`[5, 17, 29, 36]`** 并证明 `raw` 对齐增益可跨模板 OOD（`+0.165~+0.215*`, NLL `−26.2%`），下一步只需用 **1K–5K 条真实多领域非模板 rollout**，采用 **`fc_only` / 低 LR 主干 + 强正则或冻结选择器**重训，即可同时吃满 `raw` 对齐与官方选择器的 `+0.21` 收益。

### 3.2 架构级防踩坑结论（Qwen4 与下一代循环模型）`[事实 + 推断]`

1. **不要默认“零初始化门控 + 事后挂短核心循环”就会学到多步推理**：方向 3 在 `Qwen3.5-2B-Base` 上实证了 **Lazy-Gate Trap**（`|alpha_merge|` 锁死在 `0.017–0.020`），若要真正检验循环机制，必须使用强制开门初始化（`alpha_init=0.55`）、分阶段预热桥接器，并配合可学题族（校准 stock 通过率至 30–70%）。
2. **严守 Qwen4 停线规则**：方向 4 明确 `A100-40GB` 无法承载 `Qwen4-35B-A3B` 的 BF16 参考（需 `80GB`/`96GB`），且当前无 Q1 教师资格信号支持百 CU 级 QLoRA 训练；建议保持 HOLD，等待 `G4-96GB`/`A100-80GB` 专门用于 **F3 Java NLL `+2.34%` 归因与 Swift 完整权重配对对照**。

---

## 四、复联 Colab 后的最小续跑清单

1. **方向 3 收尾（约 10–12 CU）**：复联 `A100` 或 `G4` 后，执行 [03 报告第六节](03_Short_Core_Bounded_Write_Workspace_Report.md#六断点续跑与校验回执) 的命令，仅补跑 **`short_core_8_indep`**、**`short_core_4_bounded_write`** 与 **`d3_open_gate_diag.py`**（`alpha_init=0.55`），合并进已校验的 `d3_results.json`（5/7 臂，SHA `1fa46f3c...`）。
2. **方向 4 可选探针（仅 `G4-96GB` / `A100-80GB`）**：隔离 `/content/venv_qwen4` 装 `transformers>=5.26.0.dev0`，执行 [04 报告第五节](04_Qwen4_35B_A3B_QLoRA_Feasibility_Report.md#五复联后的最小实机验证步骤仅在获得-80gb96gb-或明确授权后执行) 的 15 分钟显存与参考归因探针。

---

## 五、全量报告与关键回执 SHA-256 索引 `[事实]`

### 5.1 报告文档

| 编号 | 文件名 | SHA-256 |
|---|---|---|
| 01 | `01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md` | `8b31c2ccc9ff74c38f609f8978a9304175580425f0da81c4cc22faadb6d53096` |
| 02 | `02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md` | `6ec03b113bfaafdc053409601366f3e252580801e483fa2228e23d9958f00978` |
| 03 | `03_Short_Core_Bounded_Write_Workspace_Report.md` | `a948e0c1f78f7aa57becb8d3649282c25dbc723d8950cdfe4e46611a4d18f38e` |
| 04 | `04_Qwen4_35B_A3B_QLoRA_Feasibility_Report.md` | `c2d25b577049c7b5401b5fe9363e07a5a6ba257cc1738c75d50eb78f22712b3e` |
| 05 | `05_LoopQuant_Cross_Pass_Activation_Calibration_Report.md` | `93504facd396a7668617de0b981fe8890e23fafe26233c82dbbf5787d3614478` |

### 5.2 核心数据、模型与脚本回执

| 所属方向 | 资产 | SHA-256 |
|---|---|---|
| D2 | `d2/d2_verify_report.json` | `cb5dd1de16bd85bb5433b2270d4ae58191b8b3fa52b7212081ebaf1eaa078760` |
| D2 | `d2/d2_phase2_results.json` | `77cd518890dda6b16972f920a0bca9e26ea5faf8e7fe92b4ac354c7c194edb3f` |
| D2 | `d2/d2_ood_check.json` | `0968f8e5eccb2f1baa18b449ead7aa0eff39de1b972c36af67e5dea398bd4e43` |
| D5 | `d5/d5_fast_results.json` | `0d7a9abd8510b722b61c487b5dffbe69015f16461025a01dc675d2b0015a0838` |
| D3 | `d3_models.py` (v4) | `fed929d1ebbc23865883794c14e2e6f83762c87bc01608954e17c04fd696661a` |
| D3 | `d3_train_and_eval.py` (v4) | `c4411167515c110335ddef9a54b9b40d8600ccfd0beb92febd8d6fcf84410724` |
| D3 | `d3_open_gate_diag.py` | `24a1a0ab70cb442d4fe8b6057f5c6e49d13b031d219db46a1690f0c3098bc545` |
| D3 | `d3/d3_data.sha256` | `42ce99fd6ff872cb1a11c3d728cf4142fac12f1375acf4e33fb47a02fe96fcfd` |
| D3 | `d3/d3_gate0_proofs.log` | `ebaa7475ec76eeedf455e65940155b67f0fe0795affa46b7a6dff3569e0cc3ca` |
| D3 | `d3/d3_results.json` (5/7 arms) | `1fa46f3ca0e901c1c40bc7bb2311d050f84665943ec93ecda1f9f7d81c0be13a` |
| D3 | `d3/d3_summary.txt` | `d7223542076625efaf898ef65a9704e841d1ff63981d110a8890cce8ad0d492a` |
| D3 | `d3/d3_detailed_stats.txt` | `0b03c8ef1542b21d51b5217aaa7a3a03232ba5df369310803914f01fbd9d0057` |
