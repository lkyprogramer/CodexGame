# 2026-12-06 核实：DMTP（原生 MTP 出首 token，DFlash2 并行起草其余）

v3.0.221。核实对象是用户转来的一篇 DMTP 分析文章。文章介绍了方法、Qwen4-35B-A3B 的 DMTP 权重和 SGLang PR，并提出 DMTP-01…11 的路线图、10% 的采用门、统一可组合的投机框架和 Loop-DMTP。

来源登记为 S76（[09](../../docs/09_sources.md)）。外部来源由一个只读子代理按固定版本读取，关键配置、PR 状态和 NInfer 表我逐项抽查过；论文正文由另一个只读子代理通读（第 5 节）。没有执行任何第三方代码。DMTP 权重已下载到 4090 的新目录 `models/qwen4/piggy12-qwen4-35b-a3b-dmtp@dfa64aa`，sha256 与 HF LFS 记录一致，尚未载入。

标注约定：**[事实]** 读源码、回执或运行结果得到；**[推断]** 有证据支撑、未直接测量；**[待验证]** 尚无证据。

## 结论

1. **方法与资产属实** [事实]。权重 `Piggy12/Qwen4-35B-A3B-dmtp`（revision `dfa64aa`，358,857,216 个参数，BF16，717.7 MB，Apache-2.0）、博客 V1.5 的表格和 SGLang PR 都与文章所述一致。两处出入：HF 模型卡链接的是 PR #50270，它只有通用路径，并且拒绝 HC / QSA 目标，服务不了 Qwen4；Qwen4 用的是 #55468，它 open，目标分支是 `qwen4` 而不是 main。
2. **Qwen4 上没有 DMTP 对 DFlash2 的对照** [事实]。模型卡只报 DMTP 自己的接受长度（各任务宏平均 3.5528，含 bonus）；PR #55468 只在 B300 上对比了不投机（64 题 GSM8K，bs1 贪心，42.3 s 降到 21.6 s）。论文也没有 Qwen4、batch 1 或温度 0 的数据（第 5 节）。能用的同配置对照来自 Qwen3.6-27B（相同训练配置的 DFlash2，温度 1.0，含 bonus）：短文 GSM8K / MATH500 / HumanEval / MT-Bench / Alpaca 的接受长度高 1.3–3.4%，长文各类高 4.5–35.6%。
3. **DMTP 草稿不是 RadixArk DFlash2 加一个残差** [事实]。它有 5 层：4 层滑窗加 1 层全注意力；头维 256，FFN 512；草稿内部带 HC；位置编码为 MRoPE，partial rotary 0.25；块内非因果；取点为第 0 / 10 / 20 / 30 / 39 层的 `post_next_hc_mix`。RadixArk DFlash2 是 5 层全滑窗、头维 128、FFN 6,144、无 HC、取点 [19, 23, 27, 31, 35]。两者只有选择器（rank 256，top-16）和分组卷积的形式相同。本引擎要为它另写一条草稿路径。
4. **4090 的显存几乎没有余量** [推断]。DMTP 必须与 MTP 同时驻留，估计 a2 的峰值约 23,900 MiB，l 的峰值在 24,070–24,130 MiB 之间，板卡总量为 24,110 MiB（第 3.2 节）。所以第一步要做账本；草稿侧量化（先做选择器码本）可能是前提。DFlash2、DMTP、MTP 同时驻留估计约 24,700 MiB，超过板卡总量，不可行。
5. **成本与打平条件** [推断]。以 a2 为例，DFlash2 每轮约 19.6 ms（verify 16.8、草稿 2.15、commit 0.69）。DMTP 每轮要多一次 MTP（commit 时顺带扩展 acc + 1 行，再加 1 行 LM head 和 argmax），估计 1.2–1.9 ms；草稿本身的权重字节与 DFlash2 相近。论文在多卡、batch 8 下测得 MTP 每轮多 0.40–0.55 ms（+4.5–5.7%）；4090 上单行 LM head 就约 1 ms，相对开销估计 6–10%。每个返回 token 要快 10%，DMTP 的每轮 token 要达到 DFlash2 的约 1.18–1.22 倍。Qwen3.6-27B 短文只高 1–3%，所以在本 Lab 现有的短提示上，达不到这个倍数的可能性大；长文、agent 类负载才有机会。
6. **Q4-13M 冒烟提供的事实** [事实]：本引擎 MTP 每步约 1.9 ms；a2 上 MTP 单独做草稿最好 7.22 ms/token，慢于 DFlash2 的 4.86 ms。DMTP 只要 MTP 出 T1，正好绕开 MTP 深度串行的短板。
7. **计划调整**：
   - 新增 **Q4-13D DMTP**，先做 D0：用 CPU 参考在贪心轨迹上离线算每轮 token，同时做显存账本。只有 D0 按实测成本推出的提速 ≥ 10% 且账本放得下，才写 GPU 内核（D1），再做计时 A/B（D2）。
   - 采用文章的 10% 门：DMTP 属于新草稿路径（C2），每个返回 token 要比 DFlash2 和 MTP 中较快者快 ≥ 10%，几何平均计，且没有提示变慢、账本放得下。否则只作可选项。
   - MTP-fold（commit 时顺带算出下一轮的 T1）并入 D1；Q4-13M 若在 l 上显示 MTP 有优势，再单独给 MTP 做。
   - 草稿间的动态路由并入 Q4-14。在 24 GB 上，只有 MTP 与 DMTP 能共存（DMTP 本身包含 MTP），DFlash2 与 DMTP 之间无法运行时切换。
   - 统一的草稿抽象：D1 时把 Session 的草稿槽改为封闭枚举（DFlash2 / Mtp / Dmtp），只做这一处轻量重构。
   - DEFERRED：n-gram 草稿、草稿训练、Loop-DMTP、采样解码下的 DMTP（第 4.3 节）。
8. **v3.0.224：D0 不开工，Q4-13D 暂缓** [推断]。两张模型卡在同名数据集上，DMTP 的接受长度比 RadixArk DFlash2 低 13–17%；按本 Lab 实测的首位接受率算出的乐观上界只有 +5%，而门要求 +18–22%。重开条件见第 6 节。

## 1. 核实表

| 说法 | 核实结果 | 标注 |
|---|---|---|
| Qwen4-35B-A3B 有现成 DMTP 权重 | `Piggy12/Qwen4-35B-A3B-dmtp` `dfa64aa`（2026-12-04）：`model.safetensors` 717,727,840 B，sha256 `63b3df91…`，358,857,216 个参数，BF16。只有草稿权重，目标模型、原生 MTP、嵌入和 LM head 由目标提供 | [事实] |
| 草稿结构 | config 与 safetensors 头逐项核对：5 层（4 层滑窗，窗口 2,048；第 4 层全注意力），hidden 2,048，FFN 512，16 个 q 头、2 个 kv 头，头维 256，输出门，零中心 norm，partial rotary 0.25，MRoPE 分段 [11, 11, 10]；`dflash_config`：block 8，mask token 248280，`mask_mode` consecutive，`is_causal` false，取点 [0, 10, 20, 30, 39]，`post_next_hc_mix`，`fc_in` 10,240；T1 残差 rank 256、无 SiLU；选择器 rank 256、top-16；草稿内 HC（4 条流，lowrank 256） | [事实] |
| 与 DFlash2 的关系 | 与 RadixArk DFlash2（395.2M 参数，全滑窗，头维 128，FFN 6,144，无 HC，取点 [19, 23, 27, 31, 35]，mask 248077）结构不同，只共用选择器和卷积的形式 | [事实] |
| SGLang 已支持 | PR #55468（`af9c2053`，Qiaolin-Yu，2026-12-04 创建）open，目标分支 `qwen4`，CI 未跑。HF 卡链接的 #50270（`1e6df3d4`）open、目标 main，由环境变量开启，拒绝 HC / QSA 目标 | [事实] |
| 速度 | #55468：B300，TP1，贪心，bs1，RadixArk NVFP4 目标，8 个草稿 token，64 题 GSM8K：不投机 42.3 s，DMTP 24.9 s（flashinfer 草稿）/ 21.6 s（trtllm_mha）；接受长度 4.669 / 4.675。没有 DFlash2 基线。PR 自己列出的后续项：MTP logits 和 T1 的 top-k 各跑一次 LM head | [事实] |
| 博客 V1.5 的表 | Qwen3.6-27B 从头训练、相同配置的 DFlash2 对照、温度 1.0、thinking 加精确 RS，per-verify 接受长度（含 bonus）。长文：Code 4.60 对 3.96，Math 4.89 对 4.29，Agent 4.69 对 3.82，SWE 3.94 对 2.93，Long-horizon 4.33 对 3.19。短文：GSM8K 5.94 对 5.86，MATH500 5.97 对 5.80，HumanEval 5.33 对 5.16。Qwen3.8-Next 从已有 checkpoint 微调，提升更小，General 和 Search 上原生 MTP 自己就高于 DMTP | [事实] |
| NInfer 4090 数据 | `docs/qwen4-35b-a3b.md` 的 RTX 4090 表（EPYC 7R13）与文章一致：1,009 token 时 MTP 313.2、DFlash2 350.1 tok/s；65,130 token 时 277.3、256.8。NInfer 没有 DMTP | [事实] |
| “4090 上 DMTP 可直接带来提升” | 没有任何 4090 或 batch 1 消费卡上的 DMTP 数据；显存和成本见第 3 节 | [待验证] |

## 2. 推理流程

依据 PR #55468 的 `models/dflash.py`、`speculative/dmtp_worker.py` 和 checkpoint 的 config：

1. **T1**：MTP 层吃 trunk 最后 4 条流和 anchor A，head mixer 的输出经目标的 LM head 取 argmax，得到 T1（采样时按请求温度取样，贪心时为 argmax）。
2. **草稿块** [A, T1, MASK × 6]，非因果。T1 的嵌入加上残差 `W_up W_down RMSNorm(h_MTP)`（rank 256），只加在第 1 格；A 和 MASK 的嵌入不变。
3. **移位**：第 1–6 行预测 T2–T7。选择器从 T1 出发沿 1–6 行走一遍（top-16 候选，前驱 / 后继码本打分）。
4. **verify** 8 个 token [A, T1, …, T7]，接受 a 个，外加 bonus。
5. **MTP 只按已接受的推进**：verify 之后，用 verify 各行的 HC 流和 token [T1 … Ta, bonus] 对 MTP 做一次 a + 1 行的扩展。最后一行的输出就是下一轮的 T1，所以 MTP 不需要回滚。
6. **特征**：目标在第 0 / 10 / 20 / 30 层取 `post_next_hc_mix`，即第 1 / 11 / 21 / 31 层注意力的混合输入。这与本引擎 Q4-11 选定的 `NextAttnInput` 同类。第 39 层取最终流混合（PR 里的 capture id `num_layers`），这是新取点。5 个 2,048 维拼成 `fc_in` 的 10,240 维。

与本引擎 Q4-13M 的对应：第 5 步就是 commit 时的 `feed_mtp` 加上 propose 的第 1 步。本引擎现在把两者分成两次 launch；DMTP 的做法是在 commit 时把 bonus 那一行一起算掉（即下文的 MTP-fold）。

## 3. 放到 4090 和本引擎上

### 3.1 需要的部件

| 部件 | 现状 |
|---|---|
| 原生 MTP、它的状态和 commit 时的扩展 | Q4-13M 已实现（`qwen4-mtp`、`qwen4-spec mtp`），合同运行中 |
| 选择器（rank 256、top-16）、分组卷积 | DFlash2 已有，形状相同，需按 DMTP 的权重名核对 |
| verify、state-only commit、多行 GEMV | 已有（Q4-13、PW05、PW04） |
| 取点：第 1 / 11 / 21 / 31 层的注意力输入 | 同类取点已有（`NextAttnInput`），层号不同 |
| 取点：最终流混合 | 新增 |
| 草稿层：HC 包裹的 GQA，头维 256，滑窗 2,048 加 1 层全注意力，块内非因果，MRoPE partial 0.25，输出门，零中心 q / k / context norm | 新增。trunk 的 QSA 是稀疏注意力，不能直接用；DFlash2 的注意力头维为 128 |
| T1 残差、移位的选择器起点 | 新增 |
| 草稿的 KV：滑窗层固定，全注意力层每 token 2 KiB | 新增，计入账本 |

[推断] 纯文本时 MRoPE 三段的位置相同，等价于普通 RoPE；实现前要按参考代码核对。

### 3.2 显存

| 项 | 数值 | 来源 |
|---|---|---|
| 板卡总量 | 24,110 MiB（25,280,839,680 B） | Q4-13M 冒烟回执 [事实] |
| DFlash2 单独，峰值 | a1–a3 23,480 MiB，l（6,144 token）23,644 MiB | PW05 [事实] |
| MTP 单独，峰值 | a1 23,124 MiB，a2 23,192 MiB | Q4-13M 冒烟 [事实] |
| DFlash2 权重 | 约 754 MiB（395.2M × 2 B） | safetensors 头 [事实] |
| DMTP 权重 | 约 684 MiB；其中选择器两本码本 2 × 248,320 × 256 ≈ 127M 参数，约 242 MiB | safetensors 头 [事实] |
| MTP 权重（专家已为 NVFP4） | 534 MiB | Q4-13M 回执 [事实] |
| DMTP 的 KV | 滑窗 4 层共约 16 MiB；全注意力层 2 KiB / token（6K 约 12 MiB，200K 约 400 MiB） | 按 config 推算 [推断] |

估计：a2 上 DMTP + MTP 约 23,192 + 684 + 几十 MiB ≈ 23,900 MiB；l 上再加约 160 MiB 的长提示增量和两份 KV，约 24,070–24,130 MiB，与板卡总量持平 [推断]。可用的杠杆：码本改 FP8（约省 121 MiB），草稿稠密层改 FP8，收紧 trunk 工作区。草稿侧量化不影响无损性，verify 仍逐位决定输出，但可能降低接受率。200K 时草稿全注意力层和 MTP 的 KV 各约 400 MiB，还需要另外腾地方。

### 3.3 每轮成本和打平条件

以 a2（state-only，PW05）为例 [推断]：

- DFlash2 每轮约 19.6 ms：verify 16.8、草稿 2.15、commit 0.69，每轮约 4 个 token。
- DMTP 每轮 ≈ DFlash2 每轮 + T1 的成本 + 草稿差额：
  - T1：commit 时的 MTP 扩展已经在做；另加 1 行 LM head（约 1 GB 的 BF16，约 1 ms）和 argmax。现在要单独一次 launch，约 1.9 ms；折进 commit 后估计 1.2–1.5 ms。
  - 草稿差额：权重字节相近（684 对 754 MiB），HC 和头维 256 的注意力会多一点，估计 ±0.3 ms。
- 合计约 21–21.8 ms，比 DFlash2 多 7–11%。每个返回 token 要快 10%，每轮 token 需要达到 DFlash2 的约 1.18–1.22 倍。

这个倍数高于 Qwen3.6-27B 短文的实测增益（1–3%），与长文的增益（4.5–36%）相当。本 Lab 的 a1–a3 是 31–51 token 的短提示，l 是 6,144 token。所以 D0 除了这 4 个提示，还要加代码和长文类提示，否则结论只代表短对话。

## 4. 计划调整

### 4.1 Q4-13D DMTP（新增，NOT_RUN）

- **D0 离线门**（CPU 为主，不写 GPU 内核；在 Q4-13M 判定之后开始，可与 Q4-14 的 GPU 运行并行）：
  - 按 #55468 `af9c2053` 的源码写 DMTP 草稿的 CPU f64 参考（只读参考代码，不运行）。HC、选择器和卷积尽量复用已验证的 trunk / DFlash2 参考。
  - GPU 侧只加导出：新增最终流混合的取点，第 1 / 11 / 21 / 31 层的注意力输入，MTP head mixer 的输出。
  - 在各提示的贪心轨迹上模拟逐轮投机：每轮从下一个未提交位置起，算 T1 和 T2–T7，取与贪心输出的最长公共前缀。得到每轮 token，与 DFlash2（Q4-13 / PW05 实测）和 MTP（Q4-13M）比较。轨迹是贪心的，所以这个模拟与 GPU 上的轮次一一对应。
  - 提示：a1 / a2 / a3 / l，加上 XM-00 E3 中的代码和长文提示（D0 合同冻结时选定）。
  - **门**：按实测成本模型（verify、DFlash2 草稿、Q4-13M 的 MTP 每步和 commit 耗时）推算，每个返回 token 比 DFlash2 和 MTP 中较快者快 ≥ 10%（几何平均），且没有提示变慢；账本在 l 和长上下文目标下留出 ≥ 256 MiB 余量，草稿量化计入时要说明。达不到记 NO_BENEFIT，不写内核。
  - [已标注] 没有官方的逐层参考输出可以对齐，CPU 参考的正确性只能靠复用已验证模块、T1 残差的开关对照（论文显示残差作用小，只能作辅助）和接受长度是否合理来检查。D0 的结论按 [推断] 级对待，以 D2 实测为准。
- **D1 GPU 实现**（C2 新路径）：上表的新增部件；MTP 改为 commit 时连带算出 T1（MTP-fold）；Session 的草稿槽改为封闭枚举。门照 Q4-13M：对 CPU 参考的相对误差，增量与重新建会话逐位相同，spec 等于 plain。
- **D2 计时 A/B**：与 DFlash2、MTP 交替计时，按上面的 10% 门判默认；否则保持可选。

### 4.2 其它调整

- **MTP-fold**：commit 时把 bonus 那一行一起送进 MTP 并算出 T1，每轮少一次 launch。并入 D1；Q4-13M 若在 l 上显示 MTP 有优势，再提前单独给 MTP 做。属于 C0（草稿逐位不变）。
- **草稿路由**并入 Q4-14：按上下文长度和实测成本在可共存的草稿之间选择。24 GB 上只有 MTP 与 DMTP 能共存，DFlash2 与 DMTP 不行。
- **草稿侧量化**（选择器码本、草稿稠密层）登记为显存杠杆，D0 账本显示需要时再做。
- **长上下文**只到 200K，与本 Lab 的上限一致。

### 4.3 不采纳或后置

- **n-gram 草稿**：DEFERRED。它适合重复度高的负载（代码编辑、agent），本 Lab 现有提示里没有；等 XM E4 的 agent 类任务冻结后再评估。
- **草稿训练或微调**：DEFERRED。4090 上训练 3.6 亿参数的草稿并在线生成 35B 目标的特征，不在本 Lab 的预算内。
- **Loop-DMTP**：DEFERRED。DMTP 草稿是在 T1 trunk 的特征上训练的；循环会改变特征，接受率会掉，但输出仍是无损的。要等 LQ-R03 决定是否采用循环再说。
- **采样解码下的 DMTP**：DEFERRED。需要按 T1 的分布做精确 RS，等贪心路径定下来再做。
- **统一可组合的投机框架**：不单独立项，只在 D1 做草稿槽的枚举化。

## 5. 论文正文要点

论文为 arXiv 2611.37561 v2（2026-11-30）。只读子代理通读了 HTML 全文和附录 A–G；我在 HTML 里抽查了 9 个数字，都能找到。图片没有看，图背后的数字在附录表里。

- **推理**（§4.1–4.3、A.1）：与第 2 节一致。
  - MTP 每轮只走一步，有自己的 KV（已提交历史、一个待定 anchor 槽、8 格 scratch），只推进已提交的 token，不需要回滚。
  - 主实验 K = 7（MTP 1 个，DFlash 6 个）；CPT 微调和联合训练用 K = 8。原生 MTP 基线是串行 4 步。
  - 各 checkpoint 的残差形式不同（B.2）：27B 的带 SiLU，120B 的是拼接融合。Qwen4 这份按模型卡是无 SiLU 的 rank 256。
- **MTP 的额外开销**（§4.4、表 3；TP4，batch 8，CUDA Graph）：
  - 每轮由 8.915 升到 9.318 ms（Code，+4.5%）；SWE 由 9.645 升到 10.195 ms（+5.7%）。
  - 其中 MTP 层 0.21–0.28 ms，T1 的 LM head、嵌入和融合 0.27–0.29 ms。
  - 论文自己说 T1 的 LM head 约占新增延迟的一半，并把草稿侧 LM head 量化列为后续工作。
- **速度**（§6.4、表 8；Qwen3.6-35B-A3B，TP4，温度 1.0）：只有端到端吞吐。
  - B32 时比 DFlash 高 17.1–23.8%，摘要里的数字就是这一档。
  - 最小的 B2 上，Code 高 17%，Math 高 14%，Agent 与 DFlash 持平；B4 的 Agent 略低于 DFlash。
  - 没有 batch 1 的结果，没有与不投机的对比，也没写 GPU 型号。
- **接受长度**（表 1，含 bonus）：35B 从头训练，对 DFlash（不是 DFlash2）高 10.7–28.3%；27B 对 DFlash2 高 4.5–35.6%；Qwen3.8-Next 从已有 checkpoint 微调，对 DFlash2 高 5.3–16.8%。
- **消融**（表 7、14、15）：
  - 收益主要来自“已知 T1 后移位起草”：同等更新步数下，接受长度多 6–10%。
  - T1 残差本身作用小，而且不稳定：单 anchor 时 Code +2.4%、Math −0.2%、MT-Bench −2.1%。最终的双 anchor 设置没有做残差开关的消融。
- **没有覆盖的**：Qwen4、温度 0、量化目标、显存开销都没有数据。
- **作者列出的局限和失败**（§8 等）：
  - 收益取决于原生 MTP 对该领域的覆盖。领域训练过的 DFlash2 首 token 接近 MTP 时，增益变小；附录 B.6 说较新的 Qwen3.8 已经如此。
  - 小 batch 的 Agent 没有吞吐收益。
  - 深位置的条件接受率有时低于 DFlash。
- **博客说法的核对**：短文 1–3% 与论文表 1 相符。论文另有一组非 thinking 的短文结果，对 DFlash2 高 6.5–21.8%，博客没有列。

对本 Lab 的含义 [推断]：

- 论文测到的相对开销是每轮 +4.5–5.7%。4090 上单行 BF16 LM head 受带宽限制就要约 1 ms，本引擎每轮约 19.6 ms，相对开销估计 6–10%，比论文高。
- 论文的增益都在温度 1.0、多卡、大 batch 下测得；本 Lab 是 4090 单卡、batch 1、贪心。贪心时 MTP 和 DFlash2 的首 token 命中率都会变，两者之差无从推断，所以不能把论文的百分比直接搬过来，D0 必须实测。
- 残差的作用小，D0 的 CPU 参考可以用残差开关作对照，但不能指望它区分对错；正确性主要靠复用已验证的模块。

## 6. v3.0.224 D0 前置核对：暂缓

结论：D0 不开工，Q4-13D 记 DEFERRED。两条互相独立的证据都表明，在本 Lab 的 4090 上，DMTP 达不到 10% 门要求的每轮 token 倍数 1.18–1.22：

- 两张模型卡在同名数据集上的接受长度，DMTP 比 RadixArk DFlash2 低 13–17%；
- 用本 Lab 实测数据做的乐观上界只有 +5%。

[推断] 因为没有在本引擎上实测，所以记 DEFERRED，不记 NO_BENEFIT。

### 6.1 两张模型卡

两张卡都报告每次 verify 的接受长度，含修正或 bonus token。

| 数据集 | DMTP（`Piggy12/Qwen4-35B-A3B-dmtp` `dfa64aa`） | DFlash2（RadixArk `cb9d9b2`），T = 1.0 / greedy | DMTP ÷ DFlash2（T = 1.0） |
|---|---|---|---|
| GSM8K | 4.615 | 5.535 / 5.800 | 0.83 |
| MATH-500 | 4.342 | 5.017 / 5.385 | 0.87 |
| HumanEval | 3.824 | 4.519 / 4.933 | 0.85 |
| MBPP | 3.876 | 4.521 / 4.817 | 0.86 |

- **口径**：
  - DMTP 卡没写温度和评测框架。按其博客的惯例 [推断]，是温度 1.0、精确 RS、开启 thinking、输入上限 128K、输出上限 64K。
  - DFlash2 卡用 SpecForge `9d585d67` 的 benchmark，服务上下文 40,960，GB300，并发 64，块验证。
  - 两边的框架和提示措辞不同。DFlash2 卡自己也说明，不同框架下同一 checkpoint 的接受长度会不同。
- **不可比的行**：AIME 的年份不同（2024 对 2026），Alpaca 对 MT-Bench 的数据集不同，都不放进表里。
- **checkpoint**：DMTP 卡说明它只用 CPT 数据训练（agent、视觉语言、长上下文），可以再用 OPC 等数据做 SFT。
- **趋势**：V1.5 博客也写到，在所测的 Qwen3.8 上，DFlash2 的首位已接近 MTP。DMTP 的主要来源是首位优势，这个优势在新模型上在缩小。

### 6.2 本 Lab 实测的乐观上界

首 token 接受率（贪心）：

| 提示 | DFlash2（Q4-13） | MTP 深度 1（Q4-13M C） | 上界：DMTP 的每轮 token | 相对 DFlash2 |
|---|---|---|---|---|
| a1 | 0.970 | 0.929 | 5.73 | −3.5% |
| a2 | 0.791 | 0.854 | 4.77 | +6.2% |
| a3 | 0.786 | 0.854 | 3.62 | +6.1% |
| l | 0.822 | 0.959 | 4.92 | +12.8% |

- **算法**：假设 DMTP 的 T1 与 MTP 一样准，且 T1 对了以后，后续各位的条件接受率与 DFlash2 相同。DFlash2 的累计接受率按 MTP 与 DFlash2 的首位比例放大，得到上界。
- **结果**：几何平均 +5.2%，而 D0 门需要 +18–22%。DMTP 每轮的成本还比 DFlash2 高 7–11%（第 3.3 节），按这个上界算，每个返回 token 不会更快。
- **未计入的部分**：已知 T1 以后，后续各位置的"移位收益"可能更高。V1.5 博客说 DMTP 在 T2 以后的各位置都高于 DFlash2 CPT。但第 6.1 节的整体接受长度已经包含这部分收益，结果仍低 13–17%。

### 6.3 重开条件

满足任一条件时，按第 4.1 节原来的 D0 门重开：

- 出现新的 Qwen4 DMTP checkpoint（例如 SFT 版），在同一框架下，接受长度 ≥ DFlash2 的 1.15 倍；
- 本 Lab 在 ≥ 32K 上下文实测到，DFlash2 的首位明显低于 MTP（类似 NInfer 卡的走势），使第 6.2 节的上界在长上下文目标上达到 ≥ 1.25。

### 6.4 其余

- 草稿前向规格由子代理从 PR #55468 `af9c2053` 的源码整理，已核对其中引用的引擎符号确实存在，存为 [dmtp-draft-spec.md](dmtp-draft-spec.md)，重开时直接使用。
- MTP-fold 不单独做：Q4-13M 在 l 上没有显示 MTP 的优势。
