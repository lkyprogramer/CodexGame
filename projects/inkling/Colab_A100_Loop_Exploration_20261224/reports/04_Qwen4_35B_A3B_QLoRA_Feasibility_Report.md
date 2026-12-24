# 方向 4 可行性与停线审计报告：Qwen4-35B-A3B 定向微调 / 4-bit QLoRA 评估

- **运行编号（Run ID）**：`ib-20261223134719-3fffbd`
- **完成度与运行状态**：
  - **已完成 `[事实]`**：Hugging Face 公开权重/配置/分片/键数核查、Colab 运行时软件栈依赖审计、结合项目停线规则（`Qwen4_4090_Audit_20261212/README.md` §2 F3 & §8、`Q阶段Loop外部调研与验证方案_20261216.md`）与方向 3 实证结论的决策评估。
  - **未运行 `[待验证]`**：`Qwen4-35B-A3B` 实机下载、隔离 `transformers>=5.26.0.dev0` 安装、单层/短上下文前向显存实测及 4-bit QLoRA 微调。阻塞原因：`colab-web` 运行时在方向 3 Stage 1 中断开，随后 CLI 申请 `A100`、`G4` 返回 HTTP 503，`H100` 返回无配额/授权（`Active assignments: 0`）。
- **证据标注约定**：`[事实]` 直接来自此前 VM 离线 HF 检查或仓库文档实测记录；`[推断]` 基于参数规模、显存预算与软件栈的工程判断；`[待验证]` 尚未实机运行的测量项。

---

## 一、执行摘要与直接结论

**核心问题**：在 Colab `A100-SXM4-40GB`（或后续 `A100-80GB` / `G4-96GB`）上，是否应当立刻投入 `10–15 h（100–145 CU）` 对 `Qwen4-35B-A3B` 进行 4-bit QLoRA 定向微调（短核心或代码能力）？

**直接结论：当前不应贸然投入长训；建议维持 HOLD（仅在拿到 `A100-80GB` / `G4-96GB` 或明确通过 Q1 硬门后，先做 15 分钟隔离环境 + 短上下文参考验证）。** `[事实 + 推断]`

1. **项目停线规则尚未触发解锁条件** `[事实]`：
   - 按 `Q阶段Loop外部调研与验证方案_20261216.md` §2–4，在进入 Q2/Q3 或启动 QLoRA 训练之前，必须先有**教师资格信号**（Q1 预注册题族上 `T2/T3` 相对等墙钟最强 stock **净增 `≥ 3 pp` 且配对 CI 下界 `> 0`**），且证明循环真正使用了跨遍上下文状态。
   - 方向 3（`Qwen3.5-2B-Base` 混合架构）刚刚提供了反向警示：现成底座事后挂载零初始化短核心循环（`short_core_4_indep`）出现 **Lazy-Gate 自抑制**（`|alpha|≈0.02`），因果干预显示 Pass 2 产生微弱净负效应（`normal − zero_p2: dNLL = +0.0057 [+0.0031, +0.0086] *`）。
2. **`A100-40GB` 无法承担最具价值的“BF16 参考归因”任务** `[事实 + 推断]`：
   - `Qwen/Qwen4-35B-A3B` BF16 总量约 **`113.65 GB`（`~105.84 GiB`）**。即便把 `40.96 GB` PLE/Engram N-gram 表留在主机内存，剩余主体权重仍粗估 **`67.70 GiB`**（`Qwen4_4090_Audit_20261212/README.md` §8.1），远超 `A100-40GB`（可用 `39.49 GiB`），因此 **40GB 档位无法用于排查 4090 审核报告 §2 F3 的 Java NLL `+2.34%`（比值 `1.023441`）量化误差来源**。
3. **软件栈与 NVFP4 权重均存在硬性接入前提** `[事实]`：
   - 当前主线 venv 的 `transformers==5.24.1` **缺失 `qwen4_moe` 实现**（实测 `transformers.models.qwen4_moe.modeling_qwen4_moe` 抛出 `ModuleNotFoundError`），官方权重标注 `transformers_version=5.26.0.dev0`；同时 `bitsandbytes` 与 `trl` 默认未安装。
   - 公开量化版 `RadixArk/Qwen4-35B-A3B-NVFP4` 为 **`46.88 GB`（11 shards）**，采用 `MIXED_PRECISION`（NVFP4 experts + FP8 PLE），既超过 `40GB` 单卡总容量，且 NVFP4 原生面向 Blackwell（`sm_100`/`sm_120`），不能假设在 Ampere `A100`（`sm_80`）上开箱高速运行。

---

## 二、已核查 Hugging Face 公开资产清单 `[事实]`

*(以下信息由 `colab-web` 在线期间对 Hugging Face 仓库元数据/config/safetensors index 只读核查得出，未下载整包权重，未消耗额外磁盘或 CU。)*

| 仓库 / 固定 Revision | 总大小 | 分片 / 关键结构 | 权限与框架要求 | 对 Colab 探索的用途 |
|---|---:|---|---|---|
| `Qwen/Qwen4-35B-A3B@c93e56b88723` | **113.65 GB** (`~105.84 GiB`) | `qwen4_moe`，40 层，`hidden=2048` | `gated=False`；要求 `transformers_version=5.26.0.dev0` | BF16 精度参考对照（需 `80GB`/`96GB` + PLE 留主机） |
| `RadixArk/Qwen4-35B-A3B-NVFP4@b5e5f103d041` | **46.88 GB** | 11 shards，共 **`124,267` keys**：`experts=122,880`、`dense_core=883`、`ple_ngram=138`、`visual=333`、`mtp=31`、`embed_head=2`；`MIXED_PRECISION`（NVFP4 experts + FP8 PLE） | 面向 Blackwell NVFP4 混合精度 | 若剥离 `visual`/`mtp` 且将 `ple_ngram` 放主机，可作为紧凑量化部署对照 |
| `sliderforthewin/Looped-Qwen4-35B-A3B@1574631bdf25` | **0.33 GB** | Adapter checkpoints + SFT JSONLs + `eval_v22/` | 轻量资产 | 现有外部循环 adapter 与微调配方参考（低成本拉取审阅） |

---

## 三、硬件分档可行性与决策矩阵

| 维度 | `A100-40GB` (`39.49 GiB`) | `A100-80GB` (`~79 GiB`) | `G4 / RTX PRO 6000 96GB` |
|---|---|---|---|
| **BF16 全精度（PLE 留主机，`~67.70 GiB`）** | **不可行**（超显存 `>28 GiB`） `[事实/推断]` | **边缘可行**（短上下文前向，需核实序列化峰值与 KV 空间） `[待验证]` | **可行且较宽裕**（`~28 GiB` 余量） `[待验证]` |
| **排查 F3 Java NLL `+2.34%` 量化归因** | **不可行**（无 BF16 参考） | **可行**（同层/短窗 BF16 vs 4090 量化对比） `[待验证]` | **最佳选择**（同时支持 Blackwell 原生测试） `[待验证]` |
| **4-bit QLoRA（PLE 留主机 + 剥离 visual/MTP）** | **受限可行**（预估底座 ~18–20 GiB，序列 1K–2K，需先做反量化/NF4 实测） `[推断/待验证]` | **宽裕**（4K–8K 序列） `[推断]` | **最宽裕**（原生支持 NVFP4 `sm_120`） `[推断]` |
| **磁盘与下载耗时（双套 BF16 227.3 GB）** | 受 VM 盘与网络吞吐约束（50 MB/s 约 76 分钟） | 同左 | 同左 |
| **与 `transformers==5.24.1` 隔离** | 必须单独 venv 装 `transformers>=5.26.0.dev0`，防止破坏 Inkling `lpw_model.py` `[事实]` | 同左 | 同左 |

---

## 四、项目审核痛点与优先级重排（引用已验证真源）

1. **Java NLL `+2.34%` 尚未做独立任务归因** `[事实]`：
   - `Qwen4_4090_Audit_20261212/README.md` §2 F3 记录 P12 E1 摘要：283 项（363,337 token）pooled NLL 比 `1.006274`（`[1.004124, 1.008703]`），其中 **Java 组比值 `1.023441`（`+2.34%`）**、英文短窗 `1.012170`、中文短窗 `1.000925`，且 72 个 Java 窗口中有 50 个落在同一文件。
   - 审核结论明确指出：**“NLL 增加 2.34% 不能换算为编程正确率下降 2.34 pp”**，应优先补独立 Java/中文/工具任务验收，且若要在云端归因量化误差，必须用 **`A100-80GB` 或 `G4-96GB`** 的 BF16 参考（而不是在 `40GB` 上强行做“低比特 vs 低比特”对照）。
2. **Looped-Qwen4 v2.2 已有明确停线门槛** `[事实]`：
   - 现有 `Q` 阶段方案记录：R03（244 题）中 T2 端到端慢 `23–28%`、T3 慢 `72–75%`；必须先在预注册题族上证明相对等墙钟最强 stock **`≥ +3 pp` 且配对 CI 下界 `> 0`**。
   - 此外 `ShokouP/looped-qwen4`（零起点重跑 20–23 层）在全强度下 GPQA 从 `81/198` 跌至 `65/198`，进一步印证“未证明机制正收益前不应投入百 CU 级训练”。
3. **跨方向预算重新分配建议** `[推断]`：
   - 在当前 CLI `200.00 CU` 可用预算下，**最高 ROI 用法不是启动 Qwen4 100–145 CU 的 QLoRA 训练**，而是：
     1. 优先在 4090 落地**方向 1（C32 `R3→R2`）+ 方向 5（`had128_dyn_protect_p1`）**，并用真实非模板数据重训 **方向 2（`R2-DFlash2`）**；
     2. 复联 Colab 后仅用 **`~10–12 CU`** 补齐方向 3 剩余 2 臂与 `d3_open_gate_diag.py`；
     3. 仅当拿到 **`G4-96GB`（或 `A100-80GB`）** 时，才执行下方“方向 4 最小 15 分钟实机探针”，优先服务于 **F3 Java NLL BF16 参考归因** 与 **Swift 完整权重配对对照**（对应审核报告 §8.2）。

---

## 五、复联后的最小实机验证步骤（仅在获得 `80GB`/`96GB` 或明确授权后执行）

1. **隔离环境安装（不改动主 `venv`）**：
   - 新建 `/content/venv_qwen4`，安装 `transformers>=5.26.0.dev0`（或官方对应 commit）、`bitsandbytes`、`peft`、`accelerate`、`safetensors`，验证 `from transformers.models.qwen4_moe import modeling_qwen4_moe` 成功导入。
2. **拉取轻量参考资产（`0.33 GB`）**：
   - 先审阅 `sliderforthewin/Looped-Qwen4-35B-A3B@1574631bdf25` 中的 SFT JSONL 与 `eval_v22/`，确认其是否与 `evalset.py` 存在任务重叠或值得复用的数据配方。
3. **最小显存与放置探针（15 分钟停线门）**：
   - `40GB` 档：仅测试 `RadixArk/Qwen4-35B-A3B-NVFP4` 剥离 `visual`/`mtp` 且 `ple_ngram` 放主机 CPU 内存后的**单层 / 短序列（`L=256`）前向与 LoRA 反向峰值显存**；若加载即 OOM 或单步 >30s，立即停止并归档负结论。
   - `80GB`/`96GB` 档：优先验证 `Qwen/Qwen4-35B-A3B` BF16（`ple_ngram` 留主机）短上下文前向与主机内存峰值，跑通后再对 F3 Java / 工具题集抽取逐层量化误差归因。
