# GPT 20261205 Loop 方案核实与 Qwen4 后续计划调整（v3.0.192）

- **对象**：仓库 `docs/Qwen4_LoopQwen4_4090_Foundation_and_Evolution_Plan_20261205.md`（下称“新方案”）与 `docs/Qwen4_4090_Integration_Foundation_Plan_20261204.md`（下称“原计划”）。
- **快照**：lab 包 v3.0.192；fork `q4-m0` [`129614c7`](https://github.com/lkyprogramer/inkling-4090-engine/commit/129614c7)；main `2231cb1`。
- **标注**：[事实] 读了代码、配置或运行回执；[推算] 由公式或账本算出，未实测；[待验] 需要后续任务证实。

## 0. 结论

1. **新方案的方向成立，采纳**。它把原计划第 13 章的 QX-07（训练后的循环模型，DEFERRED）拆成两段：先在 M1 之后忠实复现公开的固定 T Looped-Qwen4（R 线），再做自有训练（T 线）。同时要求先把 ExecutionPlan、StateTxn、回执、显存账本接到真实执行上（F 线）。这与原计划不冲突，是对原计划的细化和提前，冻结的合同不改。
2. **新方案的现状快照已部分过时**。以 v3.0.192 为准：Q4-08、Q4-09、Q4-09b 都已 PASS；Q4-10a 首轮 FAIL，第 1 轮修复后 PASS。P1 账本白名单已在 v3.0.190 实现，P1 Session 仍未实现。见 §1、§2.1。
3. **调整 6 处**，见 §4。最重要的两处：
   - Q4-10a 的修复让 P0 的逐 token decode 与任意长度 prefill 逐位相同。因此 F01（visit executor）对旧路径的回归可以要求**逐位相同**，比新方案的“精确接线回归”更硬。
   - 公开 checkpoint 的循环门开得很小，验证集上 T3 比 T1 只好 0.0076 nats/token。这比 NVFP4 与 BF16 两种量化之间的 NLL 差（v3.0.181 均值 0.03–0.11）还小一个量级。所以 R02 的保真门要以“循环带来的改变量”为分母，R03 必须在同一 base 上做成对比较，并给出置信区间。
4. **顺序**：先收尾 M1（Q4-10b、Inkling 回归），同时在 CPU 上做 R00 和 F03 的结构部分；M1 PASS 后依次做 F01（T1，逐位回归）、F04 首批合同，然后 R01 的 T2、T3（8K、P0）。M2（Q4-11～14）不等 L1，GPU 按台账串行。见 §4。
5. **需要用户决定的只有 1 项**：在 4090 上运行下载来的 SpecForge 代码，生成 Q4-11 的夹具。这一步被权限检查拦下，见 §5。

## 1. 当前实际状态（替代新方案 §2.1–2.3 的快照）

| 项 | v3.0.192 状态 | 证据 |
|---|---|---|
| Q4-08 完整 Session 对照 | **PASS**：G1 delta_rel ≤ 2.4e-4，G3 ≤ 3.2e-4 | `runs/q4/gpu_20261205T051559Z`，07 的 Q4 M1 行 |
| Q4-09 XM 对照（CAP 16,384） | **PASS**：各组 bpb 与 llama.cpp 之差在 −0.0019～+0.0026 之间；探针峰值 22,986 MiB | `runs/q4/q409_20261205T051909Z` |
| Q4-09b 逐层与稀疏选择 | **PASS**：L3 / L39 delta_rel 0.00237 / 0.00227，kept 99.97% / 99.98%，G7 逐位相同 | `runs/q4/q409b_20261205T061526Z` |
| Q4-10a launch 长度不变 | 首轮 **FAIL**（T = 1 漂移）→ 修复 `129614c7` → **PASS**，5 种 launch 长度逐位相同 | `runs/q4/q410a_20261205T071212Z` |
| Q4-08 / 09 在修复后二进制上的回归 | RUNNING（queue 2026-12-05d） | — |
| Q4-10b 32K、Inkling 回归 | NOT_RUN | 07 的 Q4-10 行 |
| Q4-11 草稿 CPU 参考 | 第 1 步完成；第 1b 步 PASS（v3.0.195，用户已批准） | §5 |
| XM-01 / XM-02 | Inkling 与 llama.cpp 的 E1 / E3 完成；Strata BLOCKED（runner 参数缺失） | 07 的 XM-01、XM-02 行 |

Q4-10a 的修复改了共享文件 `kernels/src/ops.rs`：新增 `launch_invariant` 字段，默认 false，此时 `raw()` 的条件不变。Inkling 不打开这个开关。M1 的 Inkling 回归（合并后跑 selftest，再比对 f16 / KV8 logits 字节）需要把这个文件加进审查清单。

## 2. 新方案的事实核对

### 2.1 本项目的代码与台账（我核对）

| 新方案的说法 | 结论 | 证据 |
|---|---|---|
| M1 仍 RUNNING，Q4-09 / 09b / 10a 未闭合 | **过时** | §1 |
| P1 的 memory 代码仍按旧规则（HC、GDN 整组 Q8） | **过时**。v3.0.190 已改为白名单：router、shared-expert gate、GDN `in_proj_a/b`、全部 HC mixer 保持 BF16 | fork `a7a1e155`，`qwen4/memory.rs:10-14` |
| P1 / P2 只有账本，Session 是 P0 | 成立 | `session.rs` 只实现 P0 |
| `ExecutionPlan` 只构造 trunk pass 0 | 成立 | `plan.rs:130` `trunk()`；测试断言 40 个 visit（`:236-240`） |
| Session 按物理层 zip 权重和状态 | 成立 | `session.rs:598` `w.layers.iter().zip(states.iter_mut())` |
| `StateLayout` / `StateTxn` 只在 CPU 上，不碰显存 | 成立 | `kvcache/src/lib.rs:12` |
| 回执为 `astral.run_receipt.v1` | 成立 | `crates/obs` |
| 容量增量：T3 在 32K f16 时多 512 MiB KV、32 MiB indexer、50.25 MiB GDN / conv | 成立 [推算复核] | 每个 QSA 槽每 token 1,024 个值（2 头 × 256 × K、V）× 2 B；indexer 每 4 个位置一个 128 维 f32 块 key；每个 GDN 槽 32 × 128 × 128 × 4 B = 2 MiB，conv 3 × 8,192 × 4 B = 96 KiB；T3 多 8 个 QSA 槽、24 个 GDN 槽 |
| Q4-10a 的门与输入 | 成立 | 与 07 的冻结合同一致 |

### 2.2 Looped-Qwen4 的公开实现（子代理只读核对，我抽查）

来源：`loopedqwen-next@8288d80`（N）、`loopedqwen@33bc0da`（O）、HF `sliderforthewin/Looped-Qwen4-35B-A3B` main `7b08957d`（MIT），以及 Qwen4 base 的 config。只读，没有执行下载的代码。本地副本在控制机 scratch 的 `untrusted/loopq/`。

| # | 新方案的说法 | 结论 | 关键证据 |
|---|---|---|---|
| 1 | prelude [0,12)、core [12,28)、coda [28,40)；mixer 在 15 / 19 / 23 / 27 之前注入，来源是上一遍 core 出口；PLE 在物理层 1，只在 prelude 执行 | 成立 | `ckpt_best.json`：`core_start 12`、`core_end 28`、`mixer_layers [15,19,23,27]`、`mixer_source core_exit`（我抽查）。config 的 `ple_layer_ids=[2]` 按 1 起始编号 |
| 2 | N 的默认值对应另一个 48 层、hidden 2560 的模型 | 成立 | N `loop_math.py:44-71`；N 的 vLLM runtime 默认 checkpoint 也是 Flash-Next，不设 `VLLM_LOOPED_CKPT` 会加载错模型 |
| 3 | entry、mixer、RMS 匹配公式 | 成立，有补充（§2.3 第 1 条） | N `loop_math.py:276-309, 395-409, 36-40` |
| 4 | pass / rem 条件化与槽位 clamp | 成立 | `p_raw = pass_idx − 1`、`r_raw = T − 1 − pass_idx`（`loop_math.py:109-113`，我抽查）；本 checkpoint 的上限槽为 1 |
| 5 | anchor_only 返回 anchor | 只在 v4（`delta_rms_match=true`）成立 | `loop_math.py:283-288`；v3 返回 `af + gm·delta` |
| 6 | LoopCD 公式 | 成立 | `loop_math.py:508-534`；O 的 runtime 只做 global RMS（`loop_guards.py:257-317`） |
| 7 | step 40、Phase A、layer LoRA B 为零，剥离后 sidecar 约 22.8 MB | 基本成立 | `ckpt_best` 730 个 F32 张量、26,133,120 个参数；`nll_anchor_only_t2` 与 `nll_base_t1` 完全相等（0.16205），间接支持 B 为零，B 的数值还没读；`sushi/default_t3` 23,923,960 B，36 个张量 |
| 8 | Scorecard：H100、vLLM、FP8 | 成立 | `SCORECARD.md:3-5`；T=1 / T=3 的 macro 75.37 / 81.08 |
| 9 | 每个 pass 的 GDN / QSA 状态独立 | 成立（两个版本都是） | 每个 pass 新建持有 cache 的 `DecoderLayer`，只共享权重（O `:100-166`，N `:301-354`） |
| 10 | SUSHI 文档说 Qwen4 的 GDN 用 SiLU 门 | **文档有误**；新方案“以 config 为准”的处理正确 | 两个 base config 都写 `"output_gate_type": "sigmoid"`（我抽查）；我们的实现是 sigmoid |

### 2.3 新方案没写、但会影响实现的事实

1. **s_hat 有两种构造**。checkpoint 写 `s_hat_mode="rms_match"`，即 `ns·rms(a)/rms(ns)`；O 的 vLLM 和 MLX trainer 都固定用 `ns·rms_stream(a)`，不读这个字段。按本 checkpoint 的 norm 权重，rms(1+w) ≈ 0.9999，差异可以忽略 [推算]。R00 要选定一种，并在 manifest 里登记；我建议按 checkpoint 字段实现，另一种作为负控。
2. **norm 权重的存法不同**。alesha_v3 格式存 `1+w`，sushi / mlx sidecar 存零中心的 w（实测 |w| 最大 0.0011）。导入器要按格式区分，否则 RMS 缩放会差约一倍。
3. **T 在加载时固定**。两个 runtime 都在初始化时按 (p, T) 把门预先折叠好。新方案 §5.4“T 是模型语义的一部分”与此一致，所以请求级 T 路由（D02）需要每个 T 各自折叠一份参数，或在运行时按 (p, T) 查表。
4. **循环门开得很小**。|tanh(gs)| 最大 3.56%，gm 最大 0.004，mixer gamma 约 0.003；验证集 NLL 的 T1 / T2 / T3 为 0.16205 / 0.15474 / 0.15450。影响：
   - R02 的保真门不能只用绝对误差。建议的分母是 ‖R_T3 − R_T1‖，即循环本身带来的改变量，P0 的量化误差必须远小于它 [待验，R02 合同冻结前先在 CPU 参考上量出比值]。
   - 公开 checkpoint 训练在 FP8 / BF16 base 上，我们的 base 是 RadixArk NVFP4 `7d83fac`。两种量化的 NLL 差已经大于循环收益，作者分数能否迁移是真正待验的问题（新方案 §18.4 已列）。
5. **Scorecard 的噪声与增益同量级**。d=1 在数学上等于 T=1，但 LCBv6 差 −8.3pp、LCB-hard 差 +12.1pp。R03 必须用成对设计和 bootstrap 区间，不能拿单次 macro 分数下结论。
6. **文档与代码不一致**：
   - HF README 写 T=3 的 `tensor_count=22`，实际是 36（我抽查了 README 原文）；
   - N 的 `ENGINE.md:58` 说 HC 延迟合并省掉 75% launch，N 的代码在 extra pass 里逐层合并；
   - SCORECARD 写 LoopCD per_stream，它用的 O runtime 只有 global。
   以代码和张量为准。
7. **base revision**：adapter 文档没有钉 base 版本。HF 上 Qwen4-35B-A3B main 是 `849378c8…`，与我们 tokenizer / config 用的 `849378c` 相同 [事实]；NVFP4 权重 `7d83fac` 是同一 base 的量化。

## 3. 两份计划的对比

| 维度 | 原计划（20261204） | 新方案（20261205） | 调整后采用 |
|---|---|---|---|
| 主目标 | M0–M3：Qwen4 普通推理 → DFlash2 → 工作流 | 加一条主线：在合格 Qwen4 基线上忠实复现固定 T 的 Loop，之后自有训练 | 两条都保留；M1 → F → R 与 M2 交替使用 GPU |
| 循环模型 | QX-07，DEFERRED，排在训练之后 | 提前：R00–R03 在 M1 之后，T 线在 R 之后 | 采纳 |
| 基础合同 | 七项合同，M0 在 CPU 上定义 | F01–F04：接到 Session、显存和回执上 | 采纳；F01 的回归门加严到逐位相同（§4 第 1 条） |
| 状态事务 | Q4-12 | F02 = Q4-12 的设备化，Loop 共用 | 采纳；Q4-12 从一开始按 visit 设计 |
| 长上下文 | QX-01，32K → 64K → 128K → 200K | 变成 T × 权重 × KV × indexer × draft 的资源阶梯 | 采纳；按 §4 第 4 条的容量推算，T2 / T3 先在 8K–16K 的 P0 上做 |
| 推测解码 | Q4-11～14 | 保留，另加 S 线首项：固定 Loop target 上的 spec | 采纳；S 线首项排在 T1 的 M2 和 R02 Txn 之后 |
| kernel / 量化 | QX-05 | F04 KernelContract + P01–P03 | 采纳；F04 用已有证据做首批合同（§4 第 2 条） |
| 训练 | QX-06 adapter | T00 资源 pilot → T01 Phase A → 条件性 T02 / T03 | 采纳，排在 R03 之后；T00 设 2–4 GPU·h 硬上限 |
| 形式验证 / 自动优化 | Q4-LN | Q4-LN 不变；V00 / V01 可选 | 采纳，可选线 |
| 动态深度、状态共享、双轴 | 未展开 | D00–D04，后置 | 采纳，后置 |

## 4. 根据实际情况的调整

1. **F01 的回归门：逐位相同**。Q4-10a 修复后，同一段 token 在 P0 上的算术不再依赖 launch 长度（selftest 的 launch-invariant 用例，以及 Q4-10a 五种长度逐位相同）。所以 visit executor 在 T1 上必须与现有 Session 逐位相同，比较对象为 Q4-08 的 p1–p3 logits 和 Q4-09b 那条 6,144 token 提示的第 1、3、39 层导出与 kept。这样任何接线错误都会立刻暴露，不需要容差判断。
2. **F04 的首批合同用现有证据**。不从零为 GDN / QSA / HC 写合同。首批 3 条，每条已有检查：
   - GEMV launch 不变（selftest 用例）；
   - GDN 动态共享内存不超过 sm_89 每块 101,376 B（v3.0.183 的修复）；
   - indexer 打分分组不改变结果（Q4-09b 的 G7：`--score-bytes 1` 逐位相同）。
   之后新增或替换 kernel 时，按同样格式补合同。
3. **R02 的保真门以循环改变量为分母**（§2.3 第 4 条）。R00 先在 CPU 参考上量出 ‖R_T3 − R_T1‖ 与 P0 量化误差的比值，再冻结 R02 的门。
4. **T2 / T3 先用 P0、8K 或 16K**。T3 相对 T1 的显存增量 [推算]：8K 约 128 + 8 + 50.25 MiB，加 sidecar 23 MB，约 210 MiB；16K 约 322 MiB。Q4-08（8K 容量）峰值 22,646 MiB，Q4-09（16K）探针峰值 22,986 MiB，加上增量后都低于 24,564 MiB。32K 的 P0 账本余量只有 290.7 MiB，放不下 T3 的约 594 MiB 增量，需要 P1（P1 Session 尚未实现）。所以 R01 不等 P1；32K 以上的 Loop 排在 P01 之后。
5. **M2 不等 L1**。Q4-11 第 2 步（`qwen4-gpu` 导出 5 路 tap）和 Q4-12（= F02）照常推进；Q4-12 的状态清单从一开始按 visit 和 state slot 编号，T1 是特例。新方案 §16.1 也是这个意思。
6. **R00 的资产检查已完成**（控制机 CPU，[lq_r00_assets.py](../../tools/q4/lq_r00_assets.py)，结果见 [summary.txt](../../tools/q4/results/lq_r00_7b08957d/summary.txt)）。按固定 revision `7b08957d` 从 hf-mirror 下载了 `ckpt_best`、sushi T2 / T3 和 mlx T3。结果 [事实]：
   - **完整性**：`ckpt_best.safetensors` 的 sha256 `ba5ee7d8…` 与 `ckpt_best.json` 自带的值相同；所有张量都是有限值。
   - **LoRA**：`ckpt_best` 有 730 个 F32 张量、26,133,120 个参数；202 个 LoRA B 全部为 0，作者说的“Phase A、layer LoRA 为零”成立，剥离 LoRA 不改变输出。
   - **pass / rem 表**：形状为 [7, 4, 2048]，只有前 2 个槽非零（57,344 个值里 40,960 个为 0），与 `max_trained_passes=3` 推出的上限槽 1 一致。
   - **sushi T3**：23,923,960 B，36 个张量，其中 10 个 BF16（entry 的 a / b，以及 4 个 mixer 的 a / b，都已转置），26 个 F32。entry_a 与 `ckpt_best` 的 F32 值只差 BF16 取整（absmax 0.03833 对 0.03825）。HF README 写的 22 个张量不对。
   - **sidecar 按 T 分别折叠**：T2 的 `pass.1` 与 T3 的 `pass.1`、`pass.2` 三组门的值都不同，对应 (p, r) 槽 (0,0)、(0,1)、(1,0)。所以 sidecar 绑定一个 T，换 T 就要换 sidecar 或用 `ckpt_best` 的原始表重新折叠。
   - **norm**：sidecar 和 `ckpt_best` 的 norm 权重都是零中心（|w| ≤ 0.0012），按 `(1+w)` 使用；`one_plus_dkappa` 存的是 1 加上折叠后的值（约 1.003）。
   - **门的大小**：`gs_tanh` 最大 0.0356，`gm` 0.0048，mixer gamma 0.0037，与 §2.3 第 4 条一致。
   - **R00 还剩**：CPU 上的 Loop 数学参考（tiny 非零夹具 + 真实权重短序列），以及 §2.3 第 1 条 s_hat 构造的选择。这两项在阶段 1 做。

### 4.1 执行顺序（GPU 串行，CPU 可并行）

| 阶段 | GPU | CPU / 文档 | 离开条件 |
|---|---|---|---|
| 0：M1 收尾（进行中） | queue 2026-12-05d 的 Q4-08 / 09 回归 → Q4-10c Inkling 回归（合并 `2231cb1`，selftest，f16 4 个、KV8 3 个 logits 逐字节相同）→ Q4-10b 32K 资源探索 | R00 资产与数学检查；F03 manifest 结构；本文（F00） | M1 PASS |
| 1：最小基础 | F01：T1 visit executor 逐位回归；F03：按 visit 算的账本与实测峰值对账 | F04 首批合同；R00 的 CPU Loop 参考（tiny 非零夹具，再加真实权重短序列） | F01 逐位 PASS，账本差有记录 |
| 2：固定 Loop | R01：T1 bypass（必须与 F01 逐位相同）→ T2 → T3，8K，P0；R02 plain 子门 | Q4-12 / F02 的 CPU 穷举矩阵；Q4-11 第 2 步的比较器 | L1：固定 Loop 的 plain 正确性 |
| 2'：M2（与 2 交替用 GPU） | Q4-11 第 2 步 tap 导出 → Q4-12 设备事务 → Q4-13 greedy | — | M2 的正确性门 |
| 3：度量与优化 | P00 profile 账本 → R03 质量 pilot（成对，带区间）→ 按热点选 P01 / P02 | — | 至少一个端到端有价值的档位 |
| 4 以后 | T00 训练资源 pilot（2–4 GPU·h 上限）、S 线（Loop target 上的 spec）、D 线、A 线 | — | 按新方案 §15 的各卡门 |

XM-02 的 Strata runner 修复（`--native`、`--spec`、`--prefill`）插在阶段 1 的 GPU 空档，先读 0.2.26 文档确认 `--spec` 是否改变 E3 的口径。

## 5. 需要用户决定的事项

**Q4-11 第 1b 步：在 4090 上用 `venv-q4` 运行下载来的 SpecForge `9d585d67` 代码，生成草稿的参考夹具**（只用 CPU，几秒，不碰 GPU 和生产服务）。这一步被 Claude Code 的权限检查拦下了（判为执行未经审查的第三方代码）。我没有绕过，也没有重试。

- **推荐：批准**，限定为 `ext/specforge-9d585d67` 固定提交、`python -I`、只读输入、输出写到新目录。
- **理由**：
  - 它是 DFlash2 草稿语义唯一的训练端参照。没有它，Q4-11 的 CPU 参考只能和我们自己对源码的阅读比，无法独立证实 tap 定义。
  - 风险有限：已审读导入闭包，在 CPU 上运行几秒，不联网。
- **不批准的替代**：Q4-11 的 A/B 只比较两种 tap 定义的接受率，草稿“忠实”一项记为待验。

在决定之前，Q4-11 先做不依赖这个夹具的第 2 步。

**v3.0.195 更新**：用户已批准并运行。第 1b 步 PASS，结果见 07 的 Q4-11 行。
