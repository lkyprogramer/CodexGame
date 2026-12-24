# 后续 AI 接手执行方案与避坑手册（HANDOFF）

本文面向**下一个接手本课题的 AI 代理或工程师**，直接给出可执行优先级、硬验收门、Colab 断点续跑命令以及本轮踩过的 7 个关键工程坑，避免重复实验或走回已证伪路径。所有量化依据均可回溯至 [metrics/metrics_summary.json](metrics/metrics_summary.json) 与 [reports/](reports/)。

---

## 一、路线 A：RTX 4090 优先落地计划（ROI 最高，按序推进）

当前已完成的方向 1、5、2 恰好组成一套**闭环组合拳**：`Inkling-2-Mini (M) R2 + g3b_ctrl_c32_kl (54 MiB) + had128_dyn_protect_p1 (零参数) + R2-DFlash2 ([5,17,29,36] 扩数据重训)`。

### P0-1 · 接入 `g3b_ctrl_c32_kl` delta 到 `M (R2)` 并做真实任务验收 `[推断]`

- **资产位置**：Google Drive / 本机外部缓存 `g3_out/`（`28.42M` FP32 控制器 + `delta_query` 增量，转 BF16 仅 `54 MiB`；donor SHA 见 `metrics/metrics_summary.json` 的 `d1_inkling_c32_distillation.external_weights`）。
- **为什么最优先**：在 `formal_confirm.jsonl` 上零样本迁移到未训练的 `Inkling-2-Mini (M)` 后，`R2`（36 layer visits，省 25% 核心计算）从 `3.2636 (0.234)` 拉至 `2.2391 (0.391)`，闭合 **`87.1%`** `R3−R2` 差距（`dAcc +0.1562 [+0.0312, +0.2969]`），且 `R1_diff = 0`、`R3` 未退化。
- **接手步骤**：
  1. 在 `inkling-4090-engine` 中核对 144 个 `MessageGate` 与 `delta_query` 的张量键映射，以可选外挂 delta 方式加载到 `M` 的 `R2` 路径（保留关闭开关以便随时回退至原生 `M`）。
  2. 先跑单样本 `bs=1, CHUNK=8` 数值对齐门：确认 `R1` 输出逐位不变、`R2` 在 `formal_confirm.jsonl` 复现 `~2.24` NLL 量级（注意 BF16 GEMM × MoE 路由微差，见第三节坑 #2）。
  3. 用真实多 token 代码/对话/长上下文任务（与 4090 生产 `M (R3)` 同题对比）验证正确率、输出长度与每成功任务墙钟。
- **停线/回退条件**：若真实多 token 任务（非单 token 续写）出现显著退化或重复输出激增，保留原生 `M (R3)` 并回查是否是 `formal_train.jsonl` 单 token 分布窄导致（届时在 Colab 扩充多 token 教师自蒸馏，而非盲调引擎）。

### P0-2 · 在 4090 SM89 INT8 预填路径实现 `had128_dyn_protect_p1` `[事实 + 推断]`

- **硬前提警示**：方向 5 实测 **`M_c32_R2` 对未缓解的 Pass-1 INT8 敏感度比 `M_R3` 高 `1.62×`**（`kl_mean = 0.06085, max = 9.105` vs `M_R3 0.03749, 6.841`）。如果把 C32 `R2` 与动态 INT8 预填叠加，**必须先合入 `had128_dyn_protect_p1`**。
- **算法配方（零参数、零校准、100% SM89 原生可实现）**：
  - `L6..L17` 的 **Pass 1 保持 BF16/FP16**（不量化）；
  - 后续遍（Pass 2 / Pass 3）在 `128×128` 归一化正交 Walsh-Hadamard 旋转（`H128 / √128`）后做逐 token 动态 INT8（`[2304, 3072]` 均整除 `128`）。
- **预期效果（来自 A100 精确 200,058 维全词表 KL，4090 SM89 实际内核待测）**：
  - `M_R3`：`0.03749 → 0.00981`（**`−73.8%`**，`max 6.841 → 1.312`）；
  - `B_R3`：`0.03289 → 0.00808`（**`−75.4%`**，`max 3.544 → 1.141`）；
  - `M_c32_R2`：`0.06085 → 0.00575`（**`−90.6%`**，`max 9.105 → 0.584`）。
- **验收门**：在 4090 `K22` 同基准上复核 `num-3 kl.max` 是否回落至门限内，并单独测量 Hadamard 变换 + Pass-1 保护带来的预填延迟开销是否仍显著优于全 BF16。

### P1 · 用真实多领域非模板 rollout 重训 `R2-DFlash2`（`[5, 17, 29, 36]`）`[推断]`

- **硬禁令**：**严禁**将 `d2/r2_dflash2_winner/model.safetensors`（64 条合成模板训练）直接上线到通用聊天场景——方向 2 真跨模板 OOD 证明它会过拟合 `candidate_selector.hidden_projection`（`sel − raw` 从 `+0.208` 跌至 `−0.113`）。
- **已验证可复用资产**：
  - 36-visit 最佳 tap 映射：**`[5, 17, 29, 36]`**（零样本 `4.175`）；
  - 移植参考：[scripts/d2/d2_dflash2_model.py](scripts/d2/d2_dflash2_model.py)（含 `embed_norm` 关键修正，Gate 1 `pre==post=3.9625`）。
- **推荐训练配方**：
  1. 离线采集 **1K–5K 条真实多领域非模板 rollout**（代码/YAML/SQL/中英文问答/工具调用），切出严格跨文档 dev/test 与 OOD 集；
  2. 采用 **`fc_only`（21.8M）或低 LR 主干 + 冻结或强正则/KL 锚定 `selector.hidden_projection`**（目标是同时收下 `raw` 的 `+0.17~+0.22` OOD 对齐增益与官方选择器的 `+0.21` 增益）；
  3. 回 4090 上与原生 `M (R3) + DFlash2` 在相同题集对比真实 end-to-end `tok/s`。

### P2 · Qwen4-35B-A3B 主线（维持现有停线纪律）

- 继续按 [Q 阶段 Loop 外部调研与验证方案（2026-12-16）](../../qwen4/Q阶段Loop外部调研与验证方案_20261216.md) 推进：先做 **Q1 预注册题族 + 等墙钟最强 stock 对照 + 状态使用因果干预**。
- 在 Q1 出现 **`≥ +3 pp` 且配对 CI 下界 `> 0`** 的教师资格信号之前，**不启动百 CU 级 Qwen4 QLoRA 训练**。

---

## 二、路线 B：Colab 复联后的最小断点续跑 SOP

> 断连前 `colab-web` 在 `d3` Stage 1 第 6 臂处断开（`exit 255`），随后 CLI 申请 `A100`/`G4` 返回 HTTP 503、`H100` 无授权。**复联前先在 Colab 账单页确认 `359.80 → 200.00 CU` 跳变原因**（`[待验证]`）。

### 方向 3 收尾（仅需 `~10–12 CU`，`A100-40GB` 或 `G4-96GB`）

从外部缓存 `~/Documents/inkling-results/colab/ib-20261223134719-3fffbd/` 同步 `d3/`、`d3_models.py`、`d3_train_and_eval.py`、`d3_open_gate_diag.py`（或直接用本包 `scripts/d3/` 与 `metrics/d3/d3_results.json`），下载 `Qwen/Qwen3.5-2B-Base@b1485b2fa6df` 后按序执行：

```bash
cd /content/ib-20261223134719-3fffbd
# 1) 校验数据与已完成的 5/7 臂结果
(cd d3 && sha256sum -c d3_data.sha256)
echo "1fa46f3ca0e901c1c40bc7bb2311d050f84665943ec93ecda1f9f7d81c0be13a  d3/d3_results.json" | sha256sum -c -

# 2) 补跑 Arm 6: short_core_8_indep (~10 min)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 -u d3_train_and_eval.py \
  --arms short_core_8_indep --per-task-main 128 --n-neg 128 --epochs 3 \
  --eff-bs 16 --lr 3e-5 --bridge-lr 5e-3 --eval-bs 16 --seed 4090 \
  2>&1 | tee d3/d3_arm6_sc8.log

# 3) 补跑 Arm 7: short_core_4_bounded_write (~45-55 min)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 -u d3_train_and_eval.py \
  --arms short_core_4_bounded_write --per-task-main 128 --n-neg 128 --epochs 3 \
  --eff-bs 16 --lr 3e-5 --bridge-lr 5e-3 --eval-bs 16 --seed 4090 \
  2>&1 | tee d3/d3_arm7_bw.log

# 4) 跑开门因果诊断 (alpha_init=0.55 -> tanh~0.50, 独立输出 d3_open_gate_results.json)
PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True python3 -u d3_open_gate_diag.py \
  2>&1 | tee d3/d3_open_gate.log
```

完成后用 [scripts/d3/analyze_d3.py](scripts/d3/analyze_d3.py) 重跑汇总，并更新 `03` 报告中标 `[待验证]` 的 3 项结果（同时保留 `short_core_4_indep` 零初始化 vs `alpha_init=0.55` 对照）。

### 方向 4 探针（**仅在拿到 `G4-96GB` 或 `A100-80GB` 时启动**）

1. **必须建独立 venv**（如 `/content/venv_qwen4`），安装 `transformers>=5.26.0.dev0`（验证 `from transformers.models.qwen4_moe import modeling_qwen4_moe` 成功），切勿覆盖主环境 `transformers==5.24.1`（会破坏 Inkling `lpw_model.py`）。
2. 先拉取轻量的 `sliderforthewin/Looped-Qwen4-35B-A3B@1574631bdf25`（`0.33 GB`）审阅其 SFT JSONL 与 `eval_v22/`。
3. 执行 **15 分钟停线探针**：验证 `Qwen/Qwen4-35B-A3B@c93e56b88723` BF16（`ple_ngram` 留主机 CPU 内存，剩余约 `67.70 GiB`）短上下文前向与主机内存峰值；跑通后优先用于排查 4090 审核报告 §2 F3 的 **Java NLL `+2.34%`**（比值 `1.023441`）量化归因，以及 Swift 完整权重配对对照。

---

## 三、已验证工程踩坑防雷表（接手 AI 必读）

| # | 踩坑点 | 现象 / 量化后果 | 已验证解法 |
|---:|---|---|---|
| 1 | **`Inkling2LoopNormedEmbedding.embed_norm`** | 误用 `.norm` 漏掉 `model.llm.embed_norm.weight`（`[2304]`, `eps=1e-6`），导致 `MASK_EMB_CHECK max_abs_diff = 32.359` | 显式加载 `embed_norm` 权重并应用 `RMSNorm`，实测 `max_abs_diff = 0.00e+00` |
| 2 | **BF16 GEMM × MoE 离散路由批敏感性** | 改 `bs`（`1→16`）或 `LPW_CHUNK`（`8→32`）引发 `0.171875` 级 GEMM 舍入差，经 top-8/128 MoE 放大后 NLL 漂移 `0.01–0.07` | 正式对照同批对齐，盲评必须补跑标准 **`bs=1, LPW_CHUNK=8`** 复核 |
| 3 | **DFlash2 选择器漂移 vs 小样本过拟合** | 微调主干不加 selector CE 会漂移（`s1: raw=4.929 → sel=4.870`, `−0.059`）；但 64 条模板加 selector CE 在真 OOD 上过拟合（`sel−raw` 从 `+0.208` 跌至 `−0.113`） | 扩至 1K–5K 非模板真实 rollout + `fc_only`/低 LR 主干 + 冻结或强正则选择器 |
| 4 | **`Qwen3.5` `bounded_write` 显存尖峰与 autocast** | 整张 `pre_states (B,L,Hv,dk,dv)` 一次性 `.float()` 在 `bs=2, L=656` 触发 `38.51 GiB` OOM；eval 开 `torch.autocast` 会静默降精 `.float()` 注意力/GDN | 保持 `pre_states` 原生 BF16、分块 `step_c=64` 转 `.float()`、开启 `grad_ckpt=True` + `mb=1`、移除 eval `autocast`（实测峰值稳在 `31.97 GiB`） |
| 5 | **零初始化 `tanh(alpha_merge)` 懒门控陷阱** | 即使给 `bridge_lr=5e-3`（底座 `167×`）且 `wd=0.0`，3 臂在 120 步内 `\|alpha_merge\|` 全卡在 `0.0173–0.0203`，`short_core_4_indep (ep1)` 的 Pass 2 反而带来 `dNLL=+0.0057*` 净害 | 测循环机制必须强制开门（`alpha_init=0.55`）或分阶段先训桥接器，并用 `dev_nll` 替代高噪 `dev_pass` 选点 |
| 6 | **LoopQuant 标量校准与 STE clipping 失效** | 跨遍异常通道余弦跌至 `0.490–0.552` 而 `p99.9` 仅移 `1.044–1.050×`；静态 per-pass PTQ 差 `1.09–1.77×`，30 步 KL 校准将 `max_kl` 推恶化至 `10.53`，10 步 STE 梯度仅 `~0.0014–0.0019` | **不要重走标量校准老路**，直接采用零参数 **`had128_dyn_protect_p1`** |
| 7 | **Google DriveFS 双端并发 `mkdir` & 同步延迟** | 双端同时建新目录会产生 `dir (1)` 重名文件夹（如 `d2 (1)`），上传到 VM 可见约延迟 15–30s | 永远只在 Mac 单端建目录，用版本化脚本名（`_v2/_v3/_v4`），VM 运行前必过 `sha256sum -c` |

*(另记：编写 bootstrap 统计时曾发现 `d2_ood_check.py` 的 `seq_bootstrap_ci` 对两臂独立抽样而非配对抽样，[02 报告](reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) 已直接从 `per_seq` 重算精确配对 10,000× CI；复用 [scripts/d2/d2_ood_check.py](scripts/d2/d2_ood_check.py) 时请先修 `seq_bootstrap_ci`。)*
