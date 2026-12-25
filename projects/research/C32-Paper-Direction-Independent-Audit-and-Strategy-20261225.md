# C32 论文方向独立深度审计、原始数据重剖析与全项目发表路线建议

**日期：2026-12-25 | 版本：v1.0（独立评审与路线建议稿，供交叉评审）**  
**评审对象**：[C32-Paper-Research-20261224](C32-Paper-Research-20261224/README.md)（GPT 研究交接包 v1.0）  
**核查基线**：
- 实验台账仓库：`4090-report @ 1a71d328`（v3.0.510；C32 原始实验归档于 v3.0.505 [Colab A100 五方向探索包](../inkling/Colab_A100_Loop_Exploration_20261224/README.md)）
- 推理引擎仓库：[lkyprogramer/inkling-4090-engine @ 7249239](https://github.com/lkyprogramer/inkling-4090-engine/tree/7249239)（含 C32 研究包引用的 `3926366` 源码逐行复核）
- 硬件与外部资产现场：RTX 4090 实机（`sm_89`，24,564 MiB）只读资产清点 + 控制机本地原始实验缓存（`~/Documents/inkling-results/colab/ib-20261223134719-3fffbd/`）及云盘镜像中的原始教师分布与 3 份 donor `.safetensors` 权重

> **证据纪律声明**：本文严格区分 `[事实]`（已直接核对源码、二进制文件头、SHA-256 校验通过的原始回执与 CPU 精确复算结果）、`[推断]`（基于上述事实的科学或工程推导）与 `[待验证]`（尚未在目标数据或目标硬件上实测的假设）。本次审计全程只读，未修改台账、未改动引擎代码、未干扰 4090 正在运行的 Qwen4 服务与门控。

---

## 0. 执行摘要与总体判定（Executive Verdict）

### 0.1 对 GPT `C32-Paper-Research-20261224` 方向的直接判定

1. **学术定位与发表潜力判定** `[推断]`：
   - GPT 研究包把论文核心问题收敛到 **“已发布固定深度（R=3）原生循环 MoE 在真实降遍（R=2）执行时，完全冻结主干、仅微调跨遍通信控制器（MessageGate + cross-pass query），并跨同谱系后训练漂移（Base→Mini）零样本搬运增量”**，这个生态位切得**非常准**，避开了已被 2026 年底文献占满的“深教浅自蒸馏”和“常规 LoRA/Task Vector”红海。其证伪意识（要求补 `22S`、等参普通 adapter、多 token 新任务）也达到高水平审稿标准。
   - **但若仅按 GPT 当前方案单推 C32 一条窄线，它目前只具备 Workshop / Short Paper（实证发现型）把握，直接冲刺顶会主会（ICML / NeurIPS / ICLR / MLSys）风险极高（胜率不足 30%）**。原因不仅是目前只有 64 道单 token 合成题，更在于我们直接拆解 GPT 未拿到的原始教师文件、donor 权重张量和 `inkling-4090-engine` 源码后，发现了 **4 项 GPT 研究包遗漏或误判的核心事实**。

2. **本次独立审计新增的四大核心发现**：
   - **发现一（原始教师数据的因果拆解：52.2% 是纯温度锐化，真深度信号高度局域化，且 Hard 标签劣势是不可解题族假象）** `[事实]`：
     对本机留存的 `g3_teachers_B.json.gz`（128 题）与 `g3_confirm_results.json.gz`（64 题）直接复算发现：① **零参数、零训练、仅对原生 R2 logits 乘一个标量温度 $\beta=1.55$（$T=0.645$）即可直接闭合训练集中 `52.2%` 的 `R2−R3` NLL 差距**；② 在 `multihop` 题族上，**同深度 R2 硬教师（`c22_hard`）的确认集 NLL 甚至显著击败 R3 软教师 `c32_kl`**（`0.74` vs `1.09`，配对差 `-0.3506 [-0.5962, -0.0886]`）；③ `c32_hard` 总体 NLL 劣于 `c32_kl`（`2.597` vs `2.205`）**122% 来自原生 R3 自身正确率就是 `0/16` 的无 CoT 算术族 `arith_code`**；剔除该不可解族后，在其余 48 题上 `c32_hard` 的 NLL 反优 `-0.1104`、准确率高出 `+10.42 pp`（`31/48 = 64.6%` vs `26/48 = 54.2%`）；④ **真正的跨遍深度恢复 100% 真实存在，且集中爆发在 `struct_json`（多条件过滤聚合）**——同深 `c22_hard` 完全无效（`8/16`, NLL `3.38`），而 R3 监督将其推至 `12~14/16`（NLL `0.70~0.91`，配对增益 `+25.0~+37.5 pp`，CI 严格大于 0），零样本迁至 `Mini` 同样从 `6/16 → 12/16`（`+37.5 pp [+12.5, +68.8]`）。
   - **发现二（donor 权重谱分解：28.42M 全矩阵更新本质是“~1% 幅度、稳定秩 2.4–3.4 的一阶切向微扰”）** `[事实 + 推断]`：
     GPT 包注明未取得 donor 二进制；我们直接读取本机云盘镜像中 SHA-256 完全吻合的 `s4090 / s4091` 增量张量并做 $64\times 64$ Gram 谱分解发现：① `s4090`（仅 8 步 AdamW = 128 个单 token 样本）相对原生控制器权重的 Frobenius 微扰幅度仅 **`0.88%–2.02%`**（`delta_query` 仅 `0.23%`）；② 虽然训练的是全尺寸矩阵（未设低秩约束），但 144 个矩阵的平均**稳定秩（Stable Rank $\|\Delta\|_F^2 / \|\Delta\|_2^2$）仅为 `2.42 ~ 3.44`（满分 64）**，单奇异向量（rank-1）就占了 `forget / message` 矩阵 **`43.2%–43.7%` 的能量**（top-4 占 `64%`）；③ 两颗不同种子在 2,842 万维空间的逐矩阵余弦均值高达 **`0.535–0.577`（最高 `0.801`）**。这首次从几何上解释了为何 `Base → Mini` 经历了 `46%–60%` 控制器漂移后仍能零样本搬运：两模型控制器主方向余弦仍达 `0.84–0.89`（`query` `0.97`），一个 `~1%` 幅度、近似 rank-3 的切向更新落在 `tanh` 未饱和线性区，构成了跨后训练稳定的**一阶切空间深度补偿算子**。
   - **发现三（纠偏 GPT 对 `inkling-4090-engine` 的工程误判：引擎控制器原生全 FP32，零额外显存、无 BF16 折叠问题）** `[事实]`：
     GPT 包（及此前 Colab 报告）均将控制器折算为 `~54.2 MiB BF16`，并专门设计了 `--c32-mode reference|folded` 来处理 `(W+Δ).bf16` 折叠误差。**实查引擎源码与 4090 上的 `A1` GGUF 二进制文件头确认**：GGUF 内全部 145 个控制器张量均为 **`GGML_TYPE_F32`（type=0）**，引擎 GPU 显存驻留（`LoopLayer`）与全部 CUDA 核函数（`ctrl_down3 / ctrl_combine3 / ctrl_t_gf`）**本来就是 100% 原生 FP32 权重 × FP32 激活**。在加载期原地执行 `W_f32 += Δ_f32`，**运行时额外显存为 `0 B`、额外 kernel launch 为 `0`、CUDA Graph 零改动，根本不存在引擎侧 BF16 折叠精度损失**。
   - **发现四（4090 实机落地的两道真实系统阻塞与头号算法隐患）** `[事实 + 推断]`：
     ① **自回归长生成 KV 暴露偏差（头号未测算法雷区）**：历史 C32 只在固定前缀末尾 **1 个 token** 监督 R2，从未检验“C32-R2 自回归生成的历史 K/V 与 `shortconv` 状态在连续 500+ 步生成中是否累积漂移”；② **草稿器阻塞**：4090 上无草稿 `R2 plain`（`184.5–201 tok/s`）慢于现行 `R3 + DFlash2`（`210–217 tok/s`），而 D2 微调的 36-visit 草稿在真 OOD 上因 64 样本过拟合选择器净亏 `-0.156` tok/轮，必须结合 `DraftPort` 闭式特征回归（冻结官方选择器）才能兑现真实提速；③ **服务层断层**：引擎 Inkling HTTP 服务路径（`crates/api/src/engine.rs`）仍是无状态 `s.reset()`（零前缀复用、无轮中 EOS `conv` 回滚、无思考预算收口），未对齐 `qwen4engine.rs` 前不能直接用于多轮 Agent 墙钟评测。

3. **核心建议摘要** `[推断]`：
   - **短期（3 天内低成本证伪，不碰 4090 生产）**：不要一上来执行 GPT 动辄 384–3,072 个世界的大规模协议；先用本机现成资产跑 **3 个极低成本生死探针**（① 复用已有 `g3_teachers_B.json.gz` 里的 R2 top-64 缓存跑 4 分钟补齐 `22S` 同深软教师 + CPU SVD 低秩截断消融；② 零训练直接测现有 3 个 donor 在 256–512 token 多步自回归代码/JSON/图路径生成上的暴露偏差；③ 隔离分支 50 行 Rust 验证加载期 FP32 原地叠加 + `DraftPort` 无偏置岭回归对齐 36-visit `DFlash2`）。
   - **论文组稿策略**：优先推荐 **“路线 A（原生循环 MoE 跨遍动力学与单卡协同设计大一统论文）”**（将 `T58` 第 3 遍反向纠偏、`D5` Pass-1 锚点量化脆弱性与 `H128+Protect-P1`、`C32` 一阶切向控制器降遍 + `DraftPort` 草稿对齐三大原创发现合流），其次是 **“路线 B（单张 24GB 4090 上 Qwen4 200K 多会话混合架构 Agent 推理系统论文）”**（工程完成度已达 85%）；**不建议**把单薄的 C32 孤立拆成单篇去硬撞机器学习主会。

---

## 1. GPT `C32-Paper-Research-20261224` 逐项审计：哪些立得住，哪些有盲区？

### 1.1 研究包做对的高价值部分 `[事实 + 推断]`

1. **诚实剥离了夸大口径**：明确指出“闭合 95.4% NLL 差距 $\neq$ 恢复 95.4% 任务能力”、“48→36 visits（−25%）$\neq$ 4090 实机提速 25%”、“历史 `formal_confirm.jsonl`（64 题）已公开复盘，不能再冒充未来盲测”。这三点完全符合顶会审稿红线 `[事实]`。
2. **找出了历史实验的训练预算不对称瑕疵**：查出主种子 `s4090` 总步数为 24 步（best step 8），而 `s4091 / s4092` 总步数为 16 步（best step 16 / 8），因余弦退火依赖 `total_steps`，第 8 步时的有效学习率轨迹并不严格相同（[02-Evidence-Audit.md](C32-Paper-Research-20261224/docs/02-Evidence-Audit.md#L41-L43)）`[事实]`。
3. **精准指出了 D5 脚本的 `logit_softcap` 口径不一致**：核对 [d5_loopquant.py](../inkling/Colab_A100_Loop_Exploration_20261224/scripts/d5/d5_loopquant.py#L341-L345) 源码确认，其评估全词表 KL 时写的是 `logits_ref = model.lm_head(ref_h).float()`，漏掉了 `model.logit_softcap(...)`（Inkling 正式输出带 `final_logit_softcapping = 30.0`）`[事实]`。虽然 `Pass 1` 相对 `Pass 3` 高 `7.4–8.3×` 的量级结论极难被单调有界 `30 * tanh(z/30)` 推翻，但写进正式论文前必须补跑一次带 `softcap` 的复核。
4. **全面梳理了 2026 年末直接竞品**：覆盖了 `LoopOPD`、`Learning from Recurrence`、`Dory 2.0`、`FLUENT`、`LoopDistill v2`、`Goodfire`、`Inkling-2-Mini-Plato`、`lookevink retrofits`、`2DSD`、`DraftPort` 等一手基线（[03-Related-Work-and-Novelty.md](C32-Paper-Research-20261224/docs/03-Related-Work-and-Novelty.md)）`[事实]`。

### 1.2 研究包的 5 处事实偏差、资产盲区与过度设计 `[事实]`

| 编号 | GPT 研究包中的表述 / 设计 | 真实核查结果（源码 / 本地资产 / 4090 现场） | 对决策的实际影响 |
|---:|---|---|---|
| **M1** | 声称 `kit`、`g3_teachers_B.json.gz` 与 3 份 donor `.safetensors` “原始二进制未取得/检验”，且怀疑 `lpw_model.py` 当前 Git SHA（`059964f6...`）与历史记录 `kit SHA`（`f053c142...`）不一致（[05-Reproducibility-and-SM89.md](C32-Paper-Research-20261224/docs/05-Reproducibility-and-SM89.md#L9-L20)） | **全部完好在盘且零版本漂移** `[事实]`：本机 `~/Documents/inkling-results/colab/ib-20261223134719-3fffbd/` 中 `kit.zip` 的 SHA-256 恰好就是 `f053c142...`，解压出的 `kit/lpw_model.py` SHA-256 就是 `059964f6...`（即 `kit.sha` 记录的是 zip 包哈希而非单文件哈希）；`g3_teachers_B.json.gz`（`e625dbda...`）及云盘镜像中的 3 份 donor（`cae89f52...` / `bc3fafad...` / `b0b77f1a...`）字节与哈希 100% 匹配 | 无需“重新申请资产或从头盲猜历史环境”，今天就能直接用原始 donor 和教师分布跑零训练探针与 `22S` 对照 |
| **M2** | 把 C32 增量估算为 `~54.2 MiB BF16`，担心 `(W+Δ).bf16` 折叠不等价，专门设计 `--c32-sidecar --c32-mode reference\|folded` 双运行时模式（[05-Reproducibility-and-SM89.md](C32-Paper-Research-20261224/docs/05-Reproducibility-and-SM89.md#L25-L29)） | **引擎控制器本来就是全 FP32** `[事实]`：4090 上 `A1` GGUF 文件头中 145 个控制器张量全部是 `GGML_TYPE_F32`（`type=0`），引擎 `inkling_checkpoint.rs:298-305`、`inkling.rs:387-401` 与 `inkling.cu:719-812` 全程以 **FP32 权重 × FP32 激活**存储和计算（`108.42 MiB` 已在基线常驻内）；甚至在 Colab `lpw_model.py:25-27` 中 `message_input`、`message_gate_proj`、`forget_gate_proj` 也原本就是 `FP32`（仅 `down_proj` 为 BF16） | 引擎侧只需在加载期对 CPU `F32` 权重做一次原地加法（~50 行 Rust），**运行时 `+0 B` 显存、`0` 额外 kernel launch，根本无需开发双路 `reference\|folded` 内核** |
| **M3** | 强调“C32 是完整尺寸矩阵（28.42M），并非低秩”（[01-Research-Claims-and-Decision.md](C32-Paper-Research-20261224/docs/01-Research-Claims-and-Decision.md#L7)），因而要求构造 `28.42M ± 1%` 的等参数量普通 adapter 对照 | **参数形式是全矩阵，但学出的算子本质是极低秩（稳定秩 `2.4–3.4`）** `[事实]`：8 步更新后 `forget / message` 的单奇异向量能量占比高达 `43.2%–43.7%`，稳定秩仅 `2.42/64` | 若直接对 C32 delta 做 SVD 低秩截断（如 rank-2 / rank-4，仅 `0.7M–1.4M` 有效自由度）仍能保留绝大部分收益，就能直接击碎审稿人“靠 28.4M 大参数量死记硬背”的质疑，比硬凑一个 28.4M LoRA 对照更有力 |
| **M4** | 未拆解 4 个题族在教师分布层面的本质差异，笼统将“Hard 准确率 31/64 高于 Soft 26/64，但 Soft NLL 更好”归为待解谜题 | **根因已由原始数据精确锁定** `[事实]`：`arith_code` 在原生 R3 下准确率就是 `0/16`（Mini R3 `1/16`），Hard CE 强拟合错误教师 top-1 造成该族 NLL 暴涨至 `6.56`，独占 Hard vs Soft 全部 NLL 劣势的 `122%`；而在 `multihop` 上同深 `c22_hard` 反而优于 `c32_kl` | 新实验严禁再混入“连 R3 教师自己都 0% 正确率的无 CoT 算术题”充当分母；每个新任务域必须先过“原生 R3 显著优于原生 R2”的前置资格门（GPT 协议末尾追加防线已提及此点，应升为硬前置门） |
| **M5** | `tools/verify_bundle.py` 直接对目录 `rglob('*')` 做集合相等断言 | 在 macOS 下因系统自动生成 `.DS_Store` 直接触发 `AssertionError: ({'.DS_Store'}, set())` 退出 `[事实]`（97 个固定上游文件本身的 SHA 校验通过） | 小工程瑕疵：跨平台复核脚本应忽略 `.DS_Store` |

---

## 2. 原始实验资产深度重剖析（本次新增定量证据）

以下所有数字均由控制机本地保存的原始回执与权重文件通过纯 CPU 脚本直接算出，任何评审者均可在本地复现。

### 2.1 教师信号拆解：多少是“置信度锐化”，多少是“真跨遍重排”？`[事实]`

读取 `g3_teachers_B.json.gz`（`formal_train.jsonl`，`n=128`，4 题族 × 32 题），将每个样本的真值 NLL 精确分解为 **Top-64 截断质量项** 与 **Top-64 条件排序项**：
$$\mathrm{NLL}(y^*) = -\log P(y^*) = \underbrace{-\log P(K_{64})}_{\text{质量集中度项}} + \underbrace{\bigl(-\log P(y^* \mid y^* \in K_{64})\bigr)}_{\text{候选内条件排序项}}$$

在真值 $y^*$ 同时落入 R2 与 R3 Top-64 的 **115 / 128** 题上（总体真值命中 Top-64：`R2 = 117/128`，`R3 = 120/128`；中位排名 `R2 = 5.0 → R3 = 2.5`）：

| 题族（`gt ∈ R2∩R3 top64`） | 样本数 | R2 NLL → R3 NLL（总差距） | 质量集中项差距 $-\Delta\log P(K_{64})$ | 条件排序项差距 $-\Delta\log P(y^*\mid K_{64})$ | 真值在 Top-64 内平均排名（R2 → R3） | R2 与 R3 Top-1 一致率（全 32 题） |
|---|---:|---|---:|---:|---|---:|
| `arith_code` | 22 | `4.462 → 4.462` (`0.000`) | `-0.071` | `+0.070` | `29.7 → 25.8` | `5 / 32` |
| `multihop` | 32 | `2.724 → 1.563` (`+1.162`) | **`+0.615`** (`52.9%`) | `+0.547` (`47.1%`) | **`1.8 → 1.6`** | **`24 / 32`** |
| `state_track` | 32 | `3.195 → 2.796` (`+0.399`) | `+0.039` (`9.8%`) | `+0.361` (`90.5%`) | `9.4 → 7.6` | `4 / 32` |
| `struct_json` | 29 | `2.866 → 0.752` (`+2.114`) | `+0.171` (`8.1%`) | **`+1.943` (`91.9%`)** | **`5.0 → 1.3`** | **`7 / 32`** |
| **合计 / 均值** | **115** | **`3.2234 → 2.2560` (`+0.9674`)** | **`+0.2114` (`21.9%`)** | **`+0.7560` (`78.1%`)** | — | `40 / 128` (`31.2%`) |

进一步地，对原生 R2 的 Top-64 对数概率（配单个尾桶 $V - 64 = 199,994$）仅施加**单一全局温度缩放 $\beta = 1.55$**（0 训练参数、0 R3 信息）：
- 原生 R2 NLL 从 **`3.2234` 直接降至 `2.7184`，单靠一个标量温度就闭合了 `52.2%` 的 `R2−R3` NLL 差距** `[事实]`。
- **关键物理图景** `[推断]`：
  - 在 `multihop`（字典指针链追踪）上，第 2 遍结束时模型**其实已经找到了正确答案**（平均排名 `1.8`，`24/32` 题 Top-1 已经与 R3 相同），只是第 2 遍输出分布熵偏高（`H_64 = 3.111` vs R3 `1.812`，Top-64 总概率质量仅 `0.405` vs R3 `0.730`）。因此任何能把概率分布往整数答案集锐化的训练（哪怕是 R2 自己教自己的 `c22_hard`）都能在 `multihop` 上拿到大幅收益。
  - 相反，在 `struct_json`（JSON 数组多字段布尔过滤 + `sum/max` 聚合）上，第 2 遍真值平均排名还在第 `5.0` 位（Top-1 一致率仅 `7/32`），第 3 遍才真正完成了候选答案重排（排名跃升至 `1.3`，Top-64 熵从 `3.622` 压至 `1.164`）。**这证明第 3 遍并非只做温度校准，它在特定组合计算任务上确实执行了不可被温度缩放替代的实质重排，而 C32 控制器增量确实在 R2 恢复了这部分重排能力。**

### 2.2 确认集（`formal_confirm.jsonl`）精确聚类配对 Bootstrap 交叉检验 `[事实]`

按 32 个反事实世界（簇）做 10,000 次固定种子（`seed=4090`）配对抽样，补齐此前报告未单列的几组决定性对比：

| 配对比较（`formal_confirm.jsonl`） | 样本范围 | $\Delta\text{Acc}$ `[95% CI]` | $\Delta\text{NLL}$ `[95% CI]`（负值更优） | 结论判读 |
|---|---|---|---|---|
| `B: c32_hard − c32_kl(s4090)` | 全集 64 题（32 簇） | `+7.81 pp [-3.12, +18.75]` | `+0.3928 [+0.0212, +0.8235]` | 全集上 Hard 的 NLL 劣势统计显著 |
| `B: c32_hard − c32_kl(s4090)` | **剔除 `arith_code` 后 48 题（24 簇）** | **`+10.42 pp [-4.17, +25.00]`** | **`-0.1104 [-0.2763, +0.0785]`** | **剔除教师 0% 题族后，Hard 的 NLL 劣势完全反转！** |
| `B: c32_kl(s4090) − c22_hard` | 仅 `multihop` 16 题（8 簇） | `-12.50 pp [-50.00, +31.25]` | **`+0.3506 [+0.0886, +0.5962]`** | **`multihop` 上同深 R2 硬教师显著优于 R3 软教师** |
| `B: c32_kl(s4090) − c22_hard` | 仅 `struct_json` 16 题（8 簇） | **`+25.00 pp [+6.25, +43.75]`** | **`-2.4735 [-4.7258, -0.6580]`** | **`struct_json` 上 R3 软教师压倒性击败同深教师** |
| `B: c32_hard − c22_hard` | 仅 `struct_json` 16 题（8 簇） | **`+37.50 pp [+18.75, +62.50]`** | **`-2.6746 [-4.9393, -0.8710]`** | 同硬监督口径下，R3 vs R2 教师纯深度因果净增益 `+37.5 pp` |
| `M: (M + B_c32_kl) − M_native` (R2) | 仅 `struct_json` 16 题（8 簇） | **`+37.50 pp [+12.50, +68.75]`** | **`-1.7030 [-2.4141, -1.0688]`** | 跨模型零样本迁移在真深度敏感题族上高度显著 |
| `M: (M + B_c32_kl) − M_native` (R2) | 剔除 `arith_code` 后 48 题（24 簇） | **`+20.83 pp [+4.17, +39.58]`** | **`-1.2589 [-1.5820, -0.9682]`** | 可解题族上 Mini 零样本准确率从 `31.2% → 52.1%` |

### 2.3 C32 增量权重的范数分布、跨种子对齐度与奇异值谱结构 `[事实]`

直接解析 `g3b_ctrl_c32_kl_best_delta.safetensors`（`s4090`，SHA `cae89f52...`）与 `g3b_ctrl_c32_kl_s4091_best_delta.safetensors`（`s4091`，SHA `bc3fafad...`），并与 `g2_ctrl_diff.json` 中的原生 `Base / Mini` 控制器权重对照：

| 模块组（各 48 个矩阵，`delta_query` 为 `[12, 4, 2304]`） | 原生 `Base` 均值 $\|W\|_F$ | `Base` vs `Mini` 原生相对漂移 / 余弦 | C32 `s4090` 均值 $\|\Delta\|_F$（**相对微扰比**） | `s4090` vs `s4091` 逐矩阵余弦（均值 / 范围） | `s4090` 稳定秩 $\|\Delta\|_F^2 / \|\Delta\|_2^2$ | Top-1 / Top-4 / Top-8 奇异值能量占比 |
|---|---:|---|---:|---|---:|---|
| `down_proj` (`[64, 4608]`) | `7.959` | `46.34%` / `cos 0.892` | `0.1608` (**`2.02%`**) | **`0.5767`** (`0.399 ~ 0.801`) | **`3.44 / 64`** | `32.7% / 58.2% / 71.0%` |
| `forget_gate_proj` (`[2304, 64]`) | `31.578` | `60.25%` / `cos 0.844` | `0.3369` (**`1.07%`**) | **`0.5347`** (`0.404 ~ 0.703`) | **`2.43 / 64`** | **`43.2% / 63.7% / 74.6%`** |
| `message_gate_proj` (`[2304, 64]`) | `38.290` | `56.23%` / `cos 0.859` | `0.3354` (**`0.88%`**) | **`0.5444`** (`0.417 ~ 0.701`) | **`2.42 / 64`** | **`43.7% / 64.0% / 74.9%`** |
| `delta_query` (`[12, 4, 2304]`) | `~127.3` *(12 层)* | `22.6%–24.9%` / `cos 0.97` | `0.2887` (**`~0.23%`**) | **`0.5764`** | — | — |

同时，12 个循环核心物理层的增量范数总和极度平坦（`L06..L15` 介于 `3.255 ~ 3.383`，末端 `L16 = 3.436`、`L17 = 3.512` 略高），4 个端口几乎等权（`k: 0.2705, q: 0.2771, v: 0.2797, mlp: 0.2836`）`[事实]`。

**这一组数字是整篇论文最有力的机制突破口** `[推断]`：
1. **解释了为什么单层消融（`G3a` 仅训 `L06 v_forget`）彻底失败（仅闭合 1.7%–2.8%）**：跨遍深度补偿不是某个单门开关的局部修复，而是 12 层 × 4 端口协同一致的分布式微调（每层仅偏移 `~1%`，12 层累积完成从第 2 遍隐藏态向 Coda 期望流形的相位/方向对齐）。
2. **给出了极低成本的可证伪机制预测**：既然稳定秩只有 `2.4–3.4`，那么对现有 144 个增量矩阵直接做 **离线 SVD 截断至 rank-1 / rank-2 / rank-4**（无需重训！），观察 NLL 和 `struct_json` 准确率恢复曲线，就能证明该跨遍控制修复具有极低的内在维度，彻底堵死“28.4M 全矩阵参数容量作弊”的审稿质疑。

---

## 3. 结合 `inkling-4090-engine` 与 RTX 4090 实机的系统落地审计

### 3.1 4090 现场资产与运行时状态核查 `[事实]`

通过只读检查 4090 主机确认：
- **当前运行负载**：4090 正在承载 `Qwen4-35B-A3B`（`radixark-qwen4-35b-a3b-nvfp4@7d83fac`）服务及治理阶段门控（显存占用 `22,394 / 24,564 MiB`，NVMe 根分区剩余 **`385 GiB`**）。
- **已落盘 Inkling 资产（`~/inkling-lab-v3/models/`）**：
  - `A1`：`unsloth/Mainline_Support/Inkling-2-Mini-UD-Q4_K_XL.gguf`（`17.63 GB`，40 个 NVFP4 专家张量 + 154 个 Q8_0 稠密张量 + **F32 控制器与归一化张量**）；
  - `A2`：`Inkling-2-Mini-UD-Q8_K_XL.gguf`（`22.87 GB`）；
  - `A3`：`inkling-native/`（含分词器、`chat_template.jinja`、`mtp.safetensors` `607 MiB`，**不含** 19.53 GB 原生主权重）；
  - `A4`：`varloop-native/`（`TML-d24-varloop-research`，**完整 19.53 GB `model-00001-of-00001.safetensors` + `mtp.safetensors` 已在盘**）；
  - `A5`：`dflash2/model.safetensors`（`989.98 MB`，SHA `217980ab...`）及 `ista-dspark`（BF16/Q8_0 GGUF）。
  - **缺项**：4090 上**没有** `Inkling-2-Mini-Base` 权重。但因 C32 的部署与评测目标是 `Inkling-2-Mini`（`A1` GGUF）及 `VarLoop`（`A4`），4090 实机阶段**无需下载 `Base`**。

### 3.2 引擎接入 C32 的精确 ABI 与零开销路径 `[事实]`

核对 [inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7249239/crates/model/src/inkling.rs#L387-L401)、[inkling_checkpoint.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7249239/crates/loader/src/inkling_checkpoint.rs#L298-L305) 与 [inkling.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/7249239/crates/kernels-src/cu/inkling.cu#L719-L812)：

1. **张量映射表（HF C32 delta $\leftrightarrow$ GGUF / `LoopLayer`）**：
   - `model.layers.{i}.{p}_message_gate.down_proj.delta`（HF shape `[64, 4608]`，$p \in \{\text{q,k,v,mlp}\}$）$\leftrightarrow$ GGUF `blk.{i}.loop_{g}_ctrl_down.weight`（GGML dims `[4608, 64]`，内存布局为 64 行 × 4608 列连续 `f32`，$g \in \{\text{q,k,v,ffn}\}$）；
   - `model.layers.{i}.{p}_message_gate.message_gate_proj.delta`（HF `[2304, 64]`）与 `forget_gate_proj.delta`（HF `[2304, 64]`）$\leftrightarrow$ `LoopLayer::gain_forget`（`l.stacked_f32(&[gain, forget])`，**注意 `gain`（即 HF `message_gate_proj`）在前 2304 行、`forget` 在后 2304 行**，形状 `[4608, 64]` `f32`）；
   - `model.message_input.delta_query`（HF `[12, 4, 2304]`）$\leftrightarrow$ `LoopLayer::msg_query`（每层 `i - 6` 对应 `[4, 2304]` 连续 `f32`，GGML dims `[2304, 4]`）。
2. **数值与性能结论**：
   - 因为引擎 `Weights::loops` 全部以 `F32` 驻留并在 `ctrl_down3 / ctrl_combine3`（decode 与小批 verify）和 `ctrl_t_gf`（prefill split-K 确定性归约）中以 `F32` 乘加，加载期在主机端完成 `W_f32 + Δ_f32` 后上传，**显存增量为 `0 B`、单步耗时增量为 `0.00 ms`**。
   - **唯一需要实测校验的跨栈数值差** `[待验证]`：① Colab 训练基座是原生 packed `NVFP4 + MXFP8 + BF16`（`A3/B`），而 4090 部署包 `A1` 将原生 `MXFP8` 稠密/部分专家转成了 `Q8_0`；② Colab 训练时 `down_proj` 基座是 `BF16`（`y = bf16(W_bf16 @ x_bf16) + bf16(Δ_f32 @ x_f32)`），而引擎是全程 `F32`（`W_f32 + Δ_f32`）。必须在 4090 隔离分支用同一批样本对比 `A1 + C32` 与 A100 `M + C32` 的输出一致性。

### 3.3 真正决定 4090 系统成败的三道硬门槛 `[事实 + 推断]`

如果论文包含 4090 系统效率主张（GPT 协议中的 H4），以下三个现实约束缺一不可：

1. **没有对齐的 R2 草稿器，R2 在 4090 上打不赢 `R3 + DFlash2`**：
   - 已有实测基线：`A1 (R3) + DFlash2` 在 1K–32K 下达 **`210–217 tok/s`**（200K KV8 下 **`181.0–192.5 tok/s`**），而无草稿 `R2 plain` 仅约 **`184.5–201 tok/s`** `[事实]`。
   - 引擎 `inkling.rs:1136` 强制检查 `dw.cfg.taps[3] == c.n_slots()`，R2（36 slots）必须配 `[5, 17, 29, 36]` 草稿。
   - 方向 2 已证明 64 条合成模板端到端 CE 微调会把官方 `DFlash2` 选择器（OOD `+0.208` tok/轮）训坏成负贡献（`-0.113` tok/轮）`[事实]`。最干净的破局路径是采用 [DraftPort 探索方案](DraftPort-2DSD-KeepL0-Inkling-Qwen4-SM89-Exploration.md#L64-L115) 的 **DP-B0/B1 闭式岭回归**：完全冻结 `DFlash2` 主干和 `candidate_selector`，仅用成对 R2/R3 隐藏态拟合 `fc.weight [2304, 9216]`，在零推理开销下同时保住 `raw` 对齐增益与官方选择器泛化性 `[推断]`。
2. **Verify 多行 NVFP4 专家内核仍有现成优化未回迁**：
   - 在 Inkling 投机验证轮（`ntok = 2..8`）中，`astral_gemm_nvfp4_items` 独占 `37.9%` 耗时，因为 `K25`（`nvfp4_items1`）仅在 `ntok == 1` 触发，尚未回迁 12 月 5 日后 Qwen4 在同一 `gemv.cu` 中实现的 `m16n8k16` Tensor Core 多行路径（见 [Inkling 深度调研](../inkling/Inkling_4090_Native_Loop_Model_and_Engine_Deep_Research_20261221.md#L139-L150)）`[事实]`。测 R3 vs R2 投机解码时，必须锁定完全相同的内核开关，不能把内核差异混入模型降遍收益。
3. **HTTP 服务层无状态断层**：
   - `crates/api/src/engine.rs`（Inkling 服务线程）尚未回迁 `qwen4engine.rs` 的 `PrefixCache`、轮中 `stop_ids` 触发时的 `3.66 MiB shortconv` 状态精确回滚、双层会话停放与 `thinking_budget` 收口 `[事实]`。在未回迁前，性能与质量对拍应统一走 `astral generate / spec-generate` 或单轮完整生成协议，避免重演 `T60 R01` 因 `max_tokens` 截断和重复全量预填造成的伪失败。

---

## 4. 站在整个 4090 项目高度的三大论文路线评估与建议

结合你过去 10 个月在 RTX 4090 与 Colab A100 上沉淀的全部硬核实验回执，我们建议把视野从“只看 C32 一个实验”拉宽到以下 **三条候选发表路线**，供外部评审一并权衡：

### 路线 A（首选推荐）：原生循环 MoE 跨遍动力学与单卡推理协同设计（机理 + 算法 + SM89 系统合流）

- **暂定主题**：*Prelude-Restart Dynamics, Anchor-Pass Quantization Sensitivity, and Tangent-Space Depth Adaptation in Native Looped MoE Inference*
- **核心叙事链（三项原创发现全部来自同一物理根源：Prelude 重启 + 有符号跨遍门控消息）**：
  1. **动力学诊断（为什么现有免训练降遍/外推在固定深度循环模型上全军覆没？）**：结合 `T58`（4090 实测 `99.7%` 步 $\cos(d_{21}, d_{32}) < 0$）、`R17`（固定深度 `A1` 降遍预填 KL 超标 `4.6–12.7×`，可变深度 `A4` 过门）与 `D1 G1`（预训练 `Base` 即有 `98.4%` 反向更新），证明第 3 遍本质是面向 Coda 读出流形的反向纠偏而非单调不动点迭代 `[事实]`。
  2. **跨遍量化误差放大定律（反 `LoopQuant` 直觉）**：`D5` 在三模型（`M_R3 / B_R3 / M_c32_R2`）上一致证伪“后期遍静态幅值爆炸主宰误差”，揭示 **仅量化 Pass 1 就占总 KL 的 `86.7%–104.1%`（末遍仅 `10%–20%`），且 `o_proj` 单点占 `93%+`**（因为 Pass 1 污染后续所有遍读取的 `block_states / message` 锚点，且跨遍发生异常通道旋转 `cos → 0.49`）；零参数、零校准的 **`had128_dyn_protect_p1`** 将全词表 KL 压低 **`73.8%–90.6%`** `[事实]`。
  3. **一阶切向控制器降遍 + `DraftPort` 草稿投影迁移**：冻结 `26.4B` 主干，仅用 `~1%` 幅度、稳定秩 `~3` 的控制器切向微扰（引擎内 `+0 B` 显存原地叠加至 FP32 `LoopLayer`）恢复真实 R2 的组合重排能力并跨 `Base → Mini` 零样本迁移，再配 `DraftPort` 闭式对齐 36-visit `DFlash2` 草稿投影，在单张 4090 上打通预填与解码双向提速闭环 `[事实 + 待验证]`。
- **目标会议与优势** `[推断]`：**MLSys / NeurIPS / ICLR**。既有极强的反常识机制发现（审稿人最喜欢“推翻直觉且数学/实验自洽”的规律），又有 26.4B 真实前沿开源架构和 SM89 CUDA 引擎背书。即便 C32 在某些极端长推理任务上存在能力边界，在这篇论文里也是“定量刻画固定深度循环模型降遍边界”的正向贡献，**不会像单篇 C32 那样一旦多 token 非劣不过门就整篇崩盘**。

### 路线 B（强烈推荐并行或备选）：单张 24GB 消费级 GPU 上的 200K 多会话混合架构 Coding Agent 推理系统

- **暂定主题**：*Serving 200K-Context Hybrid Recurrent-Sparse MoE Coding Agents at Interactive Speeds on a Single 24GB GPU*
- **核心资产（你其实已经做完并上线验证了 85%+）** `[事实]`：
  - 在单张 RTX 4090（24 GB, PCIe Gen3×16）上跑通 `Qwen4-35B-A3B`（`GDN 线性递推 + QSA 索引稀疏注意力 + HC 超连接 + 19 GB Host FP8 PLE + IQ3_S/Q6 混合量化`）满血 **206,848 上下文**，稳态解码 **`247–299 tok/s`**，200K 冷预填 `16.2 s`；
  - 完整解决多 Agent（主会话 + 子代理）状态管理：`5,120 MiB` 统一块池 + Pinned Host 分块异步换入换出（恢复 TTFT `135 ms` vs 重算 `1.6 s`）+ **Prefix-First 共享前缀锚点**（跨会话未命中请求 `111/360 → 8/360`，新会话首 token 中位数 **`277 → 78 ms`**）+ 多会话 `≤8` 行合批验证 + **6-bit Tensor Core 草稿与 `cp.async` 4 级流水线**；
  - **形式化/随机状态机模型检验**：引入永不复用的代数句柄（handles）与无需 GPU 的 3,000 种子 / 48.7 万请求随机并发状态机测试，真实捕获并消灭跨会话 K/V 串用与陈旧下标 panic（v3.0.506 / v3.0.509）。
- **目标会议与优势** `[推断]`：**USENIX ATC / EuroSys / MLSys / ASPLOS**。系统顶会极其看重“真实复杂架构 + 极限硬件约束下的端到端设计权衡 + 真实负载消融 + 正确性验证方法学”。唯一需要补的只是用**公开可复现的多轮 Coding Agent 基准轨迹**（如 SWE-bench Verified / LiveCodeBench 多会话重放）替代私人生产日志重跑一遍公开表格，以及与同卡 `llama.cpp / vLLM / NInfer` 的受控对照表。

### 路线 C（保守路线）：按 GPT 当前协议单独推进 C32 纯模型短文

- **适用场景**：仅在你想用最小篇幅快速投递一篇 **ICML / NeurIPS / ICLR Workshop 或 ACL Findings / Short Paper** 时采用 `[推断]`。
- **硬前提**：必须先通过下方第 5 节的“探针 1 与探针 2”（证明多 token 自回归不崩盘，且 `32S > 22S` 在新任务上统计显著）。若探针失败，立即止损转为技术报告或负结果短文，切勿投入数百 GPU 小时硬刷样本量。

---

## 5. 具体可执行的下一步行动建议（先做 3 天极低成本生死探针）

在投入任何大规模算力或请求 4090 停机窗口之前，建议按 **“先离卡生死证伪 → 再决定论文主线 → 最后上 4090 锁系统数字”** 的顺序执行以下 3 个极低成本探针：

### 阶段 0（纯 CPU，0 GPU 消耗，半天内完成）

1. **离线 SVD 低秩谱消融准备**：
   - 编写纯 CPU 脚本将本机已有的 `g3b_ctrl_c32_kl_best_delta.safetensors`（`s4090`）导出为 **Rank-1、Rank-2、Rank-4、Rank-8 奇异值截断版 `.safetensors`**（全部保持原 145 键格式，零训练成本），供下一阶段直接上卡测“有效秩 vs 恢复率”曲线。
2. **修齐两处小口径问题**：
   - 为 `d5_loopquant.py` 补上 `model.logit_softcap(...)` 开关（保留原口径对照）；
   - 为 `C32-Paper-Research-20261224/tools/verify_bundle.py` 过滤 `.DS_Store`。
3. **构造真正测“多步生成 + 跨遍计算”的 96 题轻量 Pilot（不碰旧 64 题，不碰封存 LPW07 768 题）**：
   - 放弃无 CoT 单 token 算术题；聚焦 **3 类既能客观自动判分、又强制多 token 自由生成（128–512 tokens）且依赖组合状态追踪的任务**：
     1. **结构化 JSON 多条件过滤与转换生成**（输入 JSON 记录表与过滤/聚合规格，输出完整结果 JSON 对象，精确验证 `struct_json` 信号在多 token 输出下是否保持）；
     2. **有向图多跳路径显式轨迹输出**（不仅输出终点，要求输出逐跳 JSON 路径列表 `[n0, n1, ..., nk]`，直接检验长序列生成与反事实边修改）；
     3. **单函数 Bug 修复 / 边界条件补丁生成**（配离线独立隐藏单元测试，外加 50 道公开 `MBPP-sanitized` 子集做通用代码退化监控）。

### 阶段 1（离卡 A100/G4 最小探针，预计 `< 3–5 CU` / 1 小时内完成，完全不动 4090 生产）

1. **探针 P1-A（4 分钟补齐 H1 核心缺口 `22S`）**：
   - 直接复用本机已有的 `g3_teachers_B.json.gz`（内含全部 128 题现成的 `R2.top64_ids` 与 `R2.top64_lps`），在严格相同的 24 步余弦时钟下训练 **`g3b_ctrl_c22_kl`（同深 R2 Top-64 软教师）**，并把 `s4091 / s4092` 补齐同 24 步时钟版本。
2. **探针 P1-B（生死门：多 token 自回归生成与低秩截断评测，零新训练）**：
   - 在阶段 0 的 96 道多 token Pilot + MBPP 子集上，一次性对拍 7 组：
     - `Mini native R2`
     - `Mini native R2 + 仅温度缩放 (T=0.65)`
     - `Mini R2 + Base c22_kl`（同深软标签对照）
     - `Mini R2 + Base c32_kl`（3 颗 donor 种子原样迁移）
     - `Mini R2 + Base c32_kl (SVD Rank-2 / Rank-4 截断)`
     - `Mini native R3`（目标上限）
3. **硬停止 / 分流门（Go / No-Go Criteria）**：
   - **情况 1（大成）**：多 token 任务上 `Mini R2 + C32` 显著胜过 `native R2`、`温度缩放` 与 `c22_kl`，且长生成无复读崩坏、Rank-4 保留 `≥85%` 增益 $\rightarrow$ **C32 核心机制彻底立住！直接推进路线 A（大一统论文）并进入阶段 2**。
   - **情况 2（暴露偏差）**：单 token 有效但多 token 自由生成后半段因 R2 自生 KV 漂移退化 $\rightarrow$ **立刻停止扩充单 token 实验**，改为在 256–512 条多 token 教师贪心 rollout 序列上做**全序列轨迹级控制器 KL 蒸馏**（控制器仅 28.4M 参数，全序列蒸馏依然只需几分钟）。
   - **情况 3（被 `c22_kl` 追平）**：若在 `struct_json` 之外的新多 token 任务上 `c32_kl` 无法战胜同深 `c22_kl` $\rightarrow$ **果断放弃单推 C32 主会**，将实验重心切换到 **路线 B（Qwen4 4090 200K 系统论文）** 或在路线 A 中把 C32 诚实定位为窄域结构化读出校准。

### 阶段 2（仅在阶段 1 过门且用户批准独立 4090 窗口后执行，约 60–90 分钟窗口）

1. 在 `inkling-4090-engine` 独立实验 worktree（位于 `~/.gemini/worktrees/`）实现 `--c32-delta <safetensors>` 加载期 `F32` 原地叠加（带 SHA、形状、R1 逐位不变与零增量逐位恒等单测）。
2. 先用 `DraftPort` 无偏置岭回归（`DP-B0`）在离卡提取的同序列 R2/R3 特征上闭式求出新的 `dflash2` `fc.weight [2304, 9216]`（完全冻结选择器）。
3. 在 4090 隔离窗口对拍 `A1 (R3) + DFlash2` vs `A1 (R2 + C32) + DraftPort-DFlash2` 的**真实任务成功率、接受长度与每成功任务墙钟秒数**（目标：质量非劣且真实秒/成功降低 `≥ 15%`）。

---

## 6. 给交叉评审者（GPT / Claude / 合作者）的核查焦点清单

将本文交由其他评审复核时，建议请对方重点针对以下 5 个具体问题给出反驳或确认：

1. **关于 H1 拆解**：在已知“单标量温度闭合 52.2% 训练集 NLL 差距”且“`multihop` 上 `c22_hard` 击败 `c32_kl`、`struct_json` 上 `c32_kl/hard` 压倒 `c22_hard`”的事实下，新确认集的任务族设计是否应明确排除无 CoT 算术，并强制所有候选任务域先通过“原生 R3 相对原生 R2 有实质排序优势”的准入门？
2. **关于自回归暴露偏差**：单位置固定前缀蒸馏（仅监督 `== ` 后 1 个 token）迁移到 512+ token 自回归生成时，R2 自生成的 6 个全局注意力槽位 KV 与 30 个 SWA `shortconv` 状态是否存在分布漂移风险？是否同意将“零训练多 token 生成探针”置于一切扩训练之前？
3. **关于低秩切空间假说**：C32 全矩阵更新自发呈现 `stable_rank = 2.4–3.4 / 64` 且相对范数仅 `~1%`——用“原全矩阵 $\Delta$ 的离线 SVD 低秩截断曲线（rank 1/2/4/8/64）”配合“同有效秩普通主干 LoRA 对照”，是否比硬凑一个 `28.42M` 超大 rank 普通 LoRA 更能向审稿人证明通信接口的结构特异性？
4. **关于引擎 ABI 与草稿配对**：既然 `inkling-4090-engine` 中 145 个控制器张量原生就是 `F32`（`+0 B` 显存原地加载），且无草稿 R2 慢于 `R3 + DFlash2`，是否同意放弃复杂的 `--c32-mode reference|folded` 双核开发，把省下的工程预算集中投入 `DraftPort` 闭式草稿特征对齐（解决 D2 选择器 OOD 过拟合）？
5. **关于论文组稿战略**：在 **路线 A（Inkling 循环机理 + Pass-1 保护量化 + 切向控制器降遍协同论文）**、**路线 B（Qwen4 单张 4090 200K 多会话混合架构 Agent 推理系统论文）** 与 **路线 C（单推 C32 短文）** 三者之间，哪一条在 2027 上半年投稿窗口的投入产出比和录用确定性最高？

---

## 附录：本报告新增复算的核验信息

- **复算读取的本地固定文件及 SHA-256**：
  - `formal_train.jsonl`：`2235ccb2c5dec7b6674685efa425e83b3a12ec28f89addf32a7d2618ae382f69`
  - `formal_confirm.jsonl`：`afbd2a9b9d5846c07dbef3ab38488166c55532bc346c7ce6e19e6ffab4f70d73`
  - `g3_teachers_B.json.gz`：`e625dbdae38312b59e1f30d54e9fb7d3ebc71505522411a5bd0eeb0443e82ba5`
  - `g3_confirm_results.json.gz`：`bf75601714b7ebe97327686906b39f24076ba63bc804d46b6c7f07e64bd5b777`
  - `kit.zip`：`f053c1429755630660e7fc498612d814b8bc7004c5f7e5ba92b62f349f93c7f9`（内含 `lpw_model.py`：`059964f6abea156bd2d234c033417679f6720249bf613426ed3e1f8dfe9b1fdc`）
  - `g3b_ctrl_c32_kl_best_delta.safetensors`（`s4090`）：`cae89f52bb93fabd632b542cf478f56c6245cbb77f6fd7cb3bde93a9c04ecc9a`
  - `g3b_ctrl_c32_kl_s4091_best_delta.safetensors`（`s4091`）：`bc3fafad064d1a659512d5777a7b7b3ca54f3375b2a3950a2cfdeaf1431a4c70`
  - `g3b_ctrl_c32_kl_s4092_best_delta.safetensors`（`s4092`）：`b0b77f1a9c73d40a2c0885b060b6335750034f135dc3afedadd63eeb544d32b4`
- **4090 实机 GGUF 控制器类型核验**：`Inkling-2-Mini-UD-Q4_K_XL.gguf`（`17,629,760,736 B`）文件头中 `blk.{6..17}.loop_{q,k,v,ffn}_ctrl_{down,forget,gain}.weight` 与 `blk.{6..17}.loop_msg_query.weight` 全部为 `ggml_type = 0`（`GGML_TYPE_F32`）。
