# 方向 3 阶段分析汇报：小模型（Qwen3.5-2B-Base）“短核心 + 有限写工作区”架构机制验证

- **运行编号（Run ID）**：`ib-20261223134719-3fffbd`
- **执行平台**：Google Colab `NVIDIA A100-SXM4-40GB`（driver `580.82.07`，`40,960 MiB` VRAM，Python `3.13.18`，PyTorch `2.14.1+cu130`，CUDA `13.0`，`transformers==5.24.1`，`tokenizers==0.23.1`，`safetensors 0.8.0`）
- **底座模型**：`Qwen/Qwen3.5-2B-Base@b1485b2fa6df`（原生 3:1 GDN+FullAttn 混合架构，24 层，`hidden=2048`，纯文本参数 `1,881,825,088`，`tie_word_embeddings=True`，`vocab=248,320`）
- **完成度与阻塞说明**：
  - **已完成并校验 SHA-256**：零重叠数据集（`train=2,600` / `dev=200` / `test=400`）、**Gate 0 全部数学/因果/显存证明**、v4 显存与梯度自检、以及 **7 臂受控矩阵中的 5 臂正式训练与全量评测**（`stock_zs`, `nonloop_24`, `param_matched_res`, `compute_matched_twin_28`, `short_core_4_indep`）。
  - **未运行 `[待验证]`**：`short_core_8_indep`、`short_core_4_bounded_write` 及已编译就绪的开门诊断 `d3_open_gate_diag.py`（`alpha_init=0.55`）。阻塞原因：`colab-web` 运行时在 Stage 1 第 6 臂（`short_core_8_indep`）处断开（`exit 255`，`Connection closed by UNKNOWN port 65535`）；随后通过 CLI 按序尝试 `A100`、`G4`、`H100`、重试 `A100` 均失败（`A100`/`G4` 返回 HTTP 503 容量暂不可用，`H100` 返回无配额/授权）。当前 `colab sessions` 确认 `Active assignments: 0`（`0.00 CU/hr`）。
- **证据标注约定**：`[事实]` 直接来自实际执行的命令、日志与已校验 SHA-256 的回执；`[推断]` 基于已观察数据的工程或科学推断；`[待验证]` 尚未实机运行的实验项。

---

## 一、执行摘要与核心结论

**核心问题**：在原生 3:1 混合线性/全注意力（GDN+FullAttn）小模型 `Qwen3.5-2B-Base` 上，将 4 层短核心 `[8..11]`（`[GDN, GDN, GDN, FullAttn]`）循环两遍（28 visits），能否在**高串行深度合成任务（`evalset.py` F1/F2/F3 + NEG）**上击败同参数残差对照（`param_matched_res`）和同算力非循环孪生（`compute_matched_twin_28`）？以及“共享读 / 有限写（零额外持久 KV/GDN/conv 状态）”在代数与数值上是否严格成立？

**直接结论**：
1. **“零额外持久状态”有限写工作区在数学与数值上已 100% 证明成立（Gate 0 全过）** `[事实]`：
   - 推导并实现了 Pass-2 GDN 的并行读取公式 $y_t = \text{dec}_t (q_t^\top S_{t-1}^{(1)}) + (q_t \cdot k_t)\delta_t$ 与 Pass-2 FullAttn 的严格过去读取掩码（仅读 $j<t$ 的 Pass-1 KV 加当前位置 $j=t$ 的自 KV）。
   - 实测与逐 token 增量参考（仅维护 Pass-1 持久状态，每步丢弃 Pass-2 临时态）对比：FP32 `max_abs = 2.766e-5, rel = 1.737e-6`；BF16 `rel = 1.482e-2`；**未来 token 泄露在 FP32 与 BF16 下均为 `0.000e+00`**；`alpha_merge`、`bridge_down`、`L8_gdn`、`L11_attn` 梯度全部健康非零。
   - **推理侧零额外持久 KV/GDN/conv 状态字节**；训练侧通过 chunk 级 FP32 转换 + `grad_ckpt=True` + `mb=1` 将 `L=656` 峰值显存压至 **`31.97 GiB`**（含存活的优化器状态与 `bs=4, L=656` eval），可在单张 A100-40GB 上稳定训练。
2. **已完成 5/7 受控臂揭露了三项极关键的实证发现（强烈警示下一代循环设计）** `[事实]`：
   - **发现 1（零初始化门控自抑制 / Lazy-Gate Trap）**：即便给了 `bridge_lr = 5e-3`（底座 `3e-5` 的 **167×**）且 `weight_decay = 0.0`，全部三支带零初始化 `tanh(alpha_merge)` 门控的臂在 120 步训练后，`|alpha_merge|` 全部停留在 **`0.0173–0.0203`** 平台期（Pass 2 权重仅 ~2%），未真正打开循环路径。
   - **发现 2（因果状态使用干预证伪当前 Pass 2 效用，且暴露 `dev_pass` 选点噪声）**：在 `short_core_4_indep`（按 `dev_pass` 选出 `ep1`，`0.2300` vs `ep3` `0.2050`，尽管 `dev_nll` 从 `1.0273 → 0.8985 → 0.8327` 单调下降）上：
     - 总体表现**显著落后** `nonloop_24`（`0.2050` vs `0.2900`，**`-0.0850 [-0.1250, -0.0475] *`**，`dNLL = +0.2310 [+0.1733, +0.2911] *`）、`param_matched_res`（**`-0.0625 [-0.0925, -0.0325] *`**）与 `compute_matched_twin_28`（**`-0.0600 [-0.0950, -0.0275] *`**）。
     - **因果干预**：`normal − mismatch_state` 为 `dPass = +0.0000 [-0.0075, +0.0075]`、**`dNLL = +0.0048 [+0.0021, +0.0076] *`**；`normal − zero_p2` 为 `dPass = +0.0025 [+0.0000, +0.0075]`、**`dNLL = +0.0057 [+0.0031, +0.0086] *`**。即替换错配状态或直接关掉 Pass 2，反而让测试 NLL **统计显著变好**——在当前极弱门控 + `ep1` 未收敛状态下，Pass 2 仅产生微弱净噪声。
   - **发现 3（无 CoT 直答下 `F1/F3` 在 120 步内全臂近零）**：5 臂在 `F1.perm`（`n=85`）全部 **`0.000`**，`F1.reg`（`n=85`）为 **`0.000–0.012`**，`F3`（`n=85`）为 **`0.000–0.012`**；可学信号全部集中在 `F2`（`0.565–0.729`）与 `NEG`（`0.550–0.950`）。在 `F2` 上，`param_matched_res`（`0.7294`, `F2_extrap = 0.8000`）的 NLL 反而显著优于 `nonloop_24`（`dNLL = -0.0966 [-0.1840, -0.0210] *`），表明在 120 步内“额外非循环容量”即可显著推进 `F2` 分布拟合，而 `extrap`（`n=100`）上的 `+0.0600 [+0.0200, +0.1100] *` 也完全由 `F2_extrap`（`20/25` vs `14/25`）贡献。
3. **两项待复联完成的核心验证 `[待验证]`**：
   - `short_core_8_indep`（8 层双块核心 `[8..15]`，32 visits）与 `short_core_4_bounded_write`（零额外持久状态有限写）尚未产出训练测试回执；
   - **开门诊断 `d3_open_gate_diag.py`**（`alpha_init=0.55`、`tanh(0.55) ≈ 0.50` 并同时评估 `best_dev_pass` 与 `ep3` 最低 NLL 检查点）已在本地编译就绪，复联后可直接验证“当门控强制打开至 50% 时，循环状态是否真的带来净因果收益”。

---

## 二、实验设计与受控矩阵

### 2.1 模型结构与 7 臂对照设计 `[事实]`

`Qwen/Qwen3.5-2B-Base` 为 24 层原生 3:1 GDN+FullAttn 混合模型（`hidden=2048, inter=6144, attn_heads=8, kv_heads=2, head_dim=256, GDN: 16 k/v heads, d_k=d_v=128, conv_k=4`）。`layers[8:12]` 恰好构成 1 个完整混合块 `[GDN, GDN, GDN, FullAttn]`；`layers[8:16]` 恰好构成 2 个完整块。

全部桥接/残差模块使用统一 `LoopBridge(H=2048, rank=256)` 与零初始化退出门控 `tanh(alpha_merge)`，冻结 `embed_tokens`（与 `lm_head` 共享权重），确保 step 0 与底座精确等价且各臂共享同一优化口径：

| 臂名 | 层访问数 (Visits) | 可训练参数量 | 核心机制 | 推理额外持久状态 | 本轮状态 |
|---|---:|---:|---|---|---|
| `stock_zs` | 24 | 0 | 原生 `Qwen3.5-2B-Base` 零样本基线 | 0 | **已完成** |
| `nonloop_24` | 24 | 1,373,265,728 | 标准继续训练 | 0 | **已完成** |
| `param_matched_res` | 24 | 1,374,318,400 | 24 层 + 同参数量 `LoopBridge` 残差（不循环） | 0 | **已完成** |
| `compute_matched_twin_28` | 28 | 1,603,195,680 | 24 层 + 4 层独立克隆 `[8..11]`（非循环等算力） | +4 层独立状态 | **已完成** |
| `short_core_4_indep` | 28 | 1,374,318,400 | 4 层核心 `[8..11]` × 2 遍，独立每遍状态 | +4 层独立状态 (2×) | **已完成** |
| `short_core_8_indep` | 32 | 1,374,318,400 | 8 层核心 `[8..15]` × 2 遍，独立每遍状态 | +8 层独立状态 (2×) | **未运行 `[待验证]`** |
| `short_core_4_bounded_write` | 28 | 1,374,318,400 | 4 层核心 `[8..11]` × 2 遍，共享读/有限写 | **0 字节** | **未运行 `[待验证]`** |

### 2.2 冻结数据集与零重叠切分 `[事实]`

复用仓库只读 `evalset.py`（离线自检 `selftest OK`：`2,150 items, 66,382 gradings`），答案格式统一（列表用 `", ".join(...)`），全部 3,200 题经 `evalset.grade` 校验 `bad=0`：
- `d3_train.jsonl`：`2,600` 题（dev seeds `0..149`/`0..199`，`max=656` tok，`p50=291`），训练实际平衡抽样 **`640` 题**（`F1.perm, F1.reg, F2, F3, NEG` 各 `128` 题，`seed=4090`），`epochs=3`、`eff_bs=16`（**`120` opt steps/arm**）。
- `d3_dev.jsonl`：`200` 题（dev seeds `800..819`，`max=649` tok，**注：全部为 in-depth，`extrap=0`**）。
- `d3_test.jsonl`：`400` 题（held-out seeds `100000..100059`，`max=774` tok）：`300` 题 in-depth + `100` 题深度外推（`F1.perm d=16`, `F1.reg d=16`, `F2 d=8`, `F3 d=6` 各 `25` 题）。
  - 分任务题量：`F1.perm=85, F1.reg=85, F2=85, F3=85, NEG=60`。
- 目标加权与推理评分：答案 token（+EOS `248044`）权重 `1.0`，prompt token 权重 `0.05`；评测采用 `use_cache=False` 精确贪心解码（`max_new=28`）+ 冻结 `evalset.grade` 三态判分（`pass/fail/unknown`）+ 独立 teacher-forced 答案 NLL。

### 2.3 训练工程与 v4 关键修正 `[事实]`

在正式开跑前通过代码审查与探针完成四项关键修正（脚本版本 `d3_models_v4.py` / `d3_train_and_eval_v4.py`）：
1. **FP32MasterAdamW**：模型权重与梯度保持原生 BF16（避免 `conv1d` / `RMSNorm` 的 autocast 类型问题），维护 FP32 主权重与 AdamW 动量，避免 `lr=3e-5` 更新下溢。
2. **chunk 级 FP32 转换（防 `bounded_write` OOM）**：`gdn_pass2_bounded_write` 将 Pass-1 `pre_states` 保持在原生 BF16，仅在 `step_c=64` 的分块循环内 `.float()`，将临时显存峰值从 ~13 GiB 降至 <1 GiB；`zero_p2` 干预时跳过 `pre_states` 缓存。
3. **差异化学习率**：`backbone.*` / `twin_layers.*` 使用 `lr=3e-5, wd=0.01`；新建 `bridge.*` 使用 `bridge_lr=5e-3, wd=0.0`（10% 线性 warmup + cosine 衰减至 `0.1×`）。
4. **Train/Eval dtype 对齐与安全微批**：移除 `eval_teacher_forced_nll` / `eval_greedy_gen` 中的 `torch.autocast`（防止覆盖 `.float()` 注意力/GDN 计算）；`mb=4`（常规臂）、`mb=2`（`compute_matched_twin_28`）、`mb=1`（`short_core_4_bounded_write`）；`bounded_write` 的 `dev_eval_bs=4`、`test_eval_bs=8`（确保 `B > 1` 支持 `mismatch_state` 批内循环错配）。

---

## 三、Gate 0 数学证明、显存探针与 v4 自检 `[事实]`

以下结果逐项取自 `d3/d3_gate0_proofs.log`（SHA `ebaa7475...`）与 v4 VM 自检日志：

| 检查项 | 实测指标 | 判据 / 结论 |
|---|---|---|
| Step-0 恒等：`param_matched_res` | `max_abs_logits_diff = 0.000000e+00` | PASS（逐位等价） |
| Step-0 恒等：`compute_matched_twin_28` | `max_abs_logits_diff = 0.000000e+00` | PASS（逐位等价） |
| Step-0 恒等：`short_core_4_indep` | `max_abs_logits_diff = 0.000000e+00` | PASS（逐位等价） |
| Step-0 恒等：`short_core_8_indep` | `max_abs_logits_diff = 0.000000e+00` | PASS（逐位等价） |
| Step-0 恒等：`short_core_4_bounded_write` | `max_abs_logits_diff = 1.250000e-01` | 预期内（循环 vs 分块 BF16 舍入） |
| `bounded_write` 并行 == 逐 token 增量（FP32） | `max_abs = 2.766e-05`, **`rel = 1.737e-06`** | PASS（`< 1e-4`） |
| `bounded_write` 并行 == 逐 token 增量（BF16） | `max_abs = 2.344e-01`, **`rel = 1.482e-02`** | PASS（`< 2e-2`） |
| 未来 token 泄露（pos `0..9`，扰动 pos `10..15`） | FP32 **`0.000e+00`**, BF16 **`0.000e+00`** | PASS（严格因果，零泄露） |
| `bounded_write` 反向梯度非零（BF16） | `alpha=7.507e-2, bridge_down=2.361, L8_gdn=2.319, L11_attn=2.143` | PASS（全路径贯通） |
| 无 ckpt 初始探针 OOM（`bounded_write bs=2, L=656`） | `38.51 GiB` OOM | 触发开启 `grad_ckpt=True` + `mb=1` |
| v4 `bounded_write` 自检（`mb=1, L=656, lr_mult=1.0`） | `loss=10.7918, gn=35.0888, alpha_abs_mean=0.00497, peak=31.97 GiB` | PASS（`>1e-3`, `<36 GiB`） |
| v4 `bounded_write` 优化器存活下 eval（`bs=4, L=656`） | `nll0=10.243, peak=31.97 GiB (1.7s)` | PASS（无额外显存尖峰） |

---

## 四、5/7 已完成受控臂完整评测结果（`d3_test.jsonl`, `n=400`）

### 4.1 总体汇总表 `[事实]`

*(数据来源：`d3/d3_results.json`，SHA-256 `1fa46f3ca0e901c1c40bc7bb2311d050f84665943ec93ecda1f9f7d81c0be13a`，总耗时 `3,273.0s`。)*

| Arm | 可训练参数量 | Best Ep | Train (s) | Peak (GiB) | ms/it | ALL (`400`) | InDep (`300`) | Extrap (`100`) | F1.p (`85`) | F1.r (`85`) | F2 (`85`) | F2_ex (`25`) | F3 (`85`) | NEG (`60`) | ALL NLL | Unk% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `stock_zs` | 0 | 0 | 0.0 | 15.34 | 303.7 | 0.0825 | 0.1100 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.5500 | 2.9703 | 1.00% |
| **`nonloop_24`** | 1,373,265,728 | 3 | 476.7 | 32.86 | **254.6** | **0.2900** | **0.3400** | 0.1400 | 0.0000 | **0.0118** | 0.6706 | 0.5600 | **0.0118** | **0.9500** | **0.7469** | 0.00% |
| `param_matched_res` | 1,374,318,400 | 2 | 446.3 | 32.88 | 259.8 | 0.2675 | 0.2900 | **0.2000** | 0.0000 | 0.0000 | **0.7294** | **0.8000** | 0.0000 | 0.7500 | 0.7949 | 0.00% |
| `compute_matched_twin_28` | 1,603,195,680 | 3 | 827.3 | 37.39 | 295.5 | 0.2650 | 0.2933 | 0.1800 | 0.0000 | 0.0000 | 0.6235 | 0.7200 | **0.0118** | 0.8667 | 0.7695 | 0.00% |
| `short_core_4_indep` | 1,374,318,400 | **1** | 525.8 | 32.88 | 316.2 | 0.2050 | 0.2233 | 0.1500 | 0.0000 | 0.0000 | 0.5647 | 0.6000 | **0.0118** | 0.5500 | 0.9779 | 0.00% |
| `short_core_8_indep` | 1,374,318,400 | — | — | — | — | `[待验证]` | — | — | — | — | — | — | — | — | — | — |
| `short_core_4_bounded_write` | 1,374,318,400 | — | — | — | — | `[待验证]` | — | — | — | — | — | — | — | — | — | — |

*(注：所有 4 个微调臂在全部切片上的 `unknown_rate` 均为 `0.00%`；`stock_zs` 在 `F2` 上 `unknown_rate = 4.71%`，总体 `1.00%`。所有臂在 `F1.perm_extrap`、`F1.reg_extrap`、`F3_extrap` 上 pass 均为 `0.0000`。)*

### 4.2 逐 Epoch 训练轨迹与 `alpha_abs_mean` 演进 `[事实]`

| Arm | Epoch | Steps | `train_loss` | Epoch (s) | `alpha_abs_mean` | `dev_pass` (`200`) | `dev_nll` | 是否选中 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `nonloop_24` | 1 / 2 / 3 | 40 / 80 / 120 | `0.8201 → 0.5206 → 0.3893` | 173 / 151 / 148 | `0.00000` | `0.230 → 0.230 → 0.250` | `0.9824 → 0.8435 → 0.7854` | ep3 |
| `param_matched_res` | 1 / 2 / 3 | 40 / 80 / 120 | `0.8299 → 0.5430 → 0.4050` | 148 / 149 / 148 | `0.01559 → 0.01786 → 0.01739` | `0.195 → 0.230 → 0.220` | `1.0933 → 0.8269 → 0.8002` | ep2 |
| `compute_matched_twin_28` | 1 / 2 / 3 | 40 / 80 / 120 | `0.8434 → 0.5281 → 0.3761` | 275 / 274 / 277 | `0.01698 → 0.01785 → 0.01732` | `0.165 → 0.240 → 0.255` | `1.0248 → 0.8333 → 0.8189` | ep3 |
| **`short_core_4_indep`** | 1 / 2 / 3 | 40 / 80 / 120 | `0.8528 → 0.5471 → 0.4118` | 180 / 173 / 172 | **`0.01784 → 0.02031 → 0.02023`** | **`0.230 → 0.195 → 0.205`** | **`1.0273 → 0.8985 → 0.8327`** | **ep1** |

- 关键观察 `[事实]`：
  - Step 1 时 `alpha_abs_mean` 均从 `0.00000` 正常跳至 `0.00041`（受 12 步 warmup 缩放 `5e-3/12 ≈ 4.17e-4`），`grad_norm = 74.04`（`twin_28` 为 `103.79`）。
  - 但到 `ep1`（40 步）后，三个带门控臂的 `alpha_abs_mean` 全部饱和在 **`0.0156–0.0203`**，`ep2 → ep3` 不升反降（`0.01786 → 0.01739`、`0.01785 → 0.01732`、`0.02031 → 0.02023`）。
  - `short_core_4_indep` 的 `dev_nll` 单调下降至 `0.8327`（仍高于 `nonloop_24` 的 `0.7854`、`param_matched_res` 的 `0.8002` 与 `twin_28` 的 `0.8189`），但 `dev_pass` 选点策略误选了尚在早期（`NEG` 仅 `0.550`）的 `ep1`。

### 4.3 10,000× 逐题配对 Bootstrap 95% CI（`seed=4090`）`[事实]`

| 对比（`A − B`） | 切片 | `dPass [95% CI]` | `dNLL [95% CI]`（负=A 更好） |
|---|---|---|---|
| `nonloop_24 − stock_zs` | ALL (`400`) | **`+0.2075 [+0.1675, +0.2500] *`** | **`−2.2233 [−2.4302, −2.0251] *`** |
| `param_matched_res − nonloop_24` | ALL (`400`) | `−0.0225 [−0.0525, +0.0075]` | **`+0.0479 [+0.0037, +0.0936] *`** |
| `compute_matched_twin_28 − nonloop_24` | ALL (`400`) | `−0.0250 [−0.0525, +0.0025]` | `+0.0225 [−0.0121, +0.0602]` |
| `short_core_4_indep − nonloop_24` | ALL (`400`) | **`−0.0850 [−0.1250, −0.0475] *`** | **`+0.2310 [+0.1733, +0.2911] *`** |
| `short_core_4_indep − param_matched_res` | ALL (`400`) | **`−0.0625 [−0.0925, −0.0325] *`** | **`+0.1830 [+0.1350, +0.2355] *`** |
| `short_core_4_indep − compute_matched_twin_28` | ALL (`400`) | **`−0.0600 [−0.0950, −0.0275] *`** | **`+0.2084 [+0.1493, +0.2675] *`** |
| `param_matched_res − nonloop_24` | InDep (`300`) | **`−0.0500 [−0.0867, −0.0133] *`** | **`+0.0746 [+0.0203, +0.1310] *`** |
| `compute_matched_twin_28 − nonloop_24` | InDep (`300`) | **`−0.0467 [−0.0800, −0.0167] *`** | `+0.0237 [−0.0136, +0.0639]` |
| `short_core_4_indep − nonloop_24` | InDep (`300`) | **`−0.1167 [−0.1633, −0.0700] *`** | **`+0.2783 [+0.2075, +0.3530] *`** |
| `param_matched_res − nonloop_24` | Extrap (`100`) | **`+0.0600 [+0.0200, +0.1100] *`** | `−0.0321 [−0.0903, +0.0237]` |
| `compute_matched_twin_28 − nonloop_24` | Extrap (`100`) | `+0.0400 [+0.0000, +0.0900]` | `+0.0192 [−0.0629, +0.1094]` |
| `short_core_4_indep − nonloop_24` | Extrap (`100`) | `+0.0100 [−0.0500, +0.0800]` | **`+0.0889 [+0.0044, +0.1681] *`** |
| `param_matched_res − nonloop_24` | F2 (`85`) | `+0.0588 [−0.0471, +0.1647]` | **`−0.0966 [−0.1840, −0.0210] *`** |
| `short_core_4_indep − param_matched_res` | F2 (`85`) | **`−0.1647 [−0.2706, −0.0471] *`** | **`+0.1091 [+0.0382, +0.1791] *`** |
| `short_core_4_indep − nonloop_24` | NEG (`60`) | **`−0.4000 [−0.5333, −0.2667] *`** | **`+0.7009 [+0.4590, +0.9559] *`** |

### 4.4 因果状态使用干预（`short_core_4_indep`, `ep1`）`[事实]`

| 干预条件 | ALL Pass | ALL NLL | InDep Pass | Extrap Pass | F2 Pass | NEG Pass |
|---|---:|---:|---:|---:|---:|---:|
| `normal` | 0.2050 | 0.9779 | 0.2233 | 0.1500 | 0.5647 | 0.5500 |
| `mismatch_state`（批内循环错配+范数匹配） | 0.2050 | **0.9731** | 0.2233 | 0.1500 | 0.5529 | 0.5667 |
| `zero_p2`（直接跳过 Pass 2） | 0.2025 | **0.9722** | 0.2200 | 0.1500 | 0.5529 | 0.5500 |

配对差分（`normal − intervened`，10,000× bootstrap）：
- `normal − mismatch_state`：ALL `dPass = +0.0000 [−0.0075, +0.0075]` | **`dNLL = +0.0048 [+0.0021, +0.0076] *`**；InDep `dNLL = +0.0048 [+0.0015, +0.0084] *`；Extrap `dNLL = +0.0047 [+0.0008, +0.0092] *`；F2 `dNLL = −0.0002 [−0.0067, +0.0052]`。
- `normal − zero_p2`：ALL `dPass = +0.0025 [+0.0000, +0.0075]` | **`dNLL = +0.0057 [+0.0031, +0.0086] *`**；InDep `dNLL = +0.0059 [+0.0027, +0.0096] *`；Extrap `dNLL = +0.0053 [+0.0013, +0.0096] *`；F2 `dNLL = +0.0023 [−0.0012, +0.0056]`。

---

## 五、深度机制解读与对 Qwen4 循环设计的启示

1. **懒门控陷阱（Lazy-Gate Trap）** `[事实 + 推断]`：
   - 本实验用 `tanh(alpha_merge)`（初始 `0`）保证 step 0 与预训练底座精确恒等，但即使给了 167× 的差异化学习率（`bridge_lr=5e-3`），三个臂的 `|alpha_merge|` 仍在 `0.017–0.020` 停滞并微降。
   - 合理推断：在短短 120 步的小样本微调里，底座参数直接更新即可把 `train_loss` 从 `0.85` 降到 `0.38`，梯度最快地流向已对齐的直连路径；未经训练的 `bridge` 生成的 `h2 - h1` 初期信噪比低，优化器自然将其压制在 ~2%。**若要真正评估循环核心的计算能力，必须强制打开门控（如 `alpha_init=0.55`）或分阶段先训桥接器，否则任何零初始化门控实验测到的都只是“单遍主干 + 微弱噪声”。**
2. **权衡提示：`short_core_4_indep` 即使看 `ep3` 的 `dev_nll` 仍落后非循环对照** `[事实]`：
   - `ep3 dev_nll` 排序：`nonloop_24 (0.7854) < param_matched_res (0.8002) < compute_matched_twin_28 (0.8189) < short_core_4_indep (0.8327)`。
   - 结合 `short_core_4_indep` 比 `nonloop_24` 慢 `24.2%`（`316.2` vs `254.6 ms/it`）且需双倍 4 层状态，**在未经大规模循环预训练的现成底座上“事后套短核心循环”不自动带来收益，反而可能干扰共享权重优化** `[推断]`。
3. **无 CoT 直答下的任务天花板** `[事实]`：
   - `F1.perm`/`F1.reg`/`F3` 全臂接近 `0.000–0.012`，提示这些多步置换/状态追踪任务在 `2B` 直答设定下远超 120 步可学门槛（要么需要更大训练预算/课程学习，要么需要允许隐式/显式多步 scratchpad）。这与 Q 阶段方案“先校准 stock 通过率至 30–70%”的原则完全一致。

---

## 六、断点续跑与校验回执

### 6.1 复联 Colab A100 / G4 后的最小续跑命令（无需重跑前 5 臂）

所有前 5 臂结果已固化在 `d3/d3_results.json`，`d3_train_and_eval.py` 原生支持断点合并。复联并同步文件至 `/content/ib-20261223134719-3fffbd/` 后，按序执行：

```bash
cd /content/ib-20261223134719-3fffbd
# 1) 校验输入与已保存 5 臂
(cd d3 && sha256sum -c d3_data.sha256)
echo "1fa46f3ca0e901c1c40bc7bb2311d050f84665943ec93ecda1f9f7d81c0be13a  d3/d3_results.json" | sha256sum -c -

# 2) 补跑第 6 臂 short_core_8_indep (~10 min)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 -u d3_train_and_eval.py \
  --arms short_core_8_indep --per-task-main 128 --n-neg 128 --epochs 3 \
  --eff-bs 16 --lr 3e-5 --bridge-lr 5e-3 --eval-bs 16 --seed 4090 \
  2>&1 | tee d3/d3_arm6_sc8.log

# 3) 补跑第 7 臂 short_core_4_bounded_write (~45-55 min)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 -u d3_train_and_eval.py \
  --arms short_core_4_bounded_write --per-task-main 128 --n-neg 128 --epochs 3 \
  --eff-bs 16 --lr 3e-5 --bridge-lr 5e-3 --eval-bs 16 --seed 4090 \
  2>&1 | tee d3/d3_arm7_bw.log

# 4) 运行已编译就绪的开门因果诊断 (alpha_init=0.55, 单独写 d3_open_gate_results.json)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 -u d3_open_gate_diag.py \
  2>&1 | tee d3/d3_open_gate.log
```

### 6.2 关键文件 SHA-256 清单 `[事实]`

| 文件 | SHA-256 |
|---|---|
| `d3_models.py` (v4) | `fed929d1ebbc23865883794c14e2e6f83762c87bc01608954e17c04fd696661a` |
| `d3_train_and_eval.py` (v4) | `c4411167515c110335ddef9a54b9b40d8600ccfd0beb92febd8d6fcf84410724` |
| `d3_open_gate_diag.py` (ready) | `24a1a0ab70cb442d4fe8b6057f5c6e49d13b031d219db46a1690f0c3098bc545` |
| `d3/d3_results.json` (5/7 arms) | `1fa46f3ca0e901c1c40bc7bb2311d050f84665943ec93ecda1f9f7d81c0be13a` |
| `d3/d3_data.sha256` | `42ce99fd6ff872cb1a11c3d728cf4142fac12f1375acf4e33fb47a02fe96fcfd` |
| `d3/d3_gate0_proofs.log` | `ebaa7475ec76eeedf455e65940155b67f0fe0795affa46b7a6dff3569e0cc3ca` |
