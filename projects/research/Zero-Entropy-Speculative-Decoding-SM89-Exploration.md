# Zero Entropy Speculative Decoding：RTX 4090 / Qwen4 独立探索方案

> **给后续执行者：** 使用逐阶段、测试先行的实现流程。每一个阶段均设停止门；未通过不得扩大范围或进入下一阶段。不要将本文件视为 GPU 使用、生产停机、模型切换或合并的授权。
>
> 版本：2026-12-23（北京时间） · 状态：研究提案，未实施 · 适用：Astral Qwen4-35B-A3B / RTX 4090（SM89）

**目标：** 在不改变模型权重、不降低采样质量、不扩大当前 8 行验证预算的前提下，研究用共享随机带提高线性 DFlash2 投机解码的有效接受长度，争取真实正确任务的净收益。

**架构：** 现有 DFlash2 候选生成、QSA/GDN/PLE 计算、目标验证和 KV 提交仍保持原结构。新增独立可关闭的固定随机带采样器，使草稿与目标使用同一个按逻辑位置及真实 token ID 索引的随机扰动。只对当前线性候选进行采样，并由目标完整合法分布决定是否接受。

**技术栈：** Rust、CUDA SM89、现有 Qwen4 GPU 模型和 DFlash2 selector、CPU 数值 oracle、现有回放/门控脚本。无需引入新的权重、PyTorch serving runtime、树形注意力或外部推理引擎。本文同时是设计规范与执行计划。

---

## 1. 执行结论与优先级

**推荐定位：候选 ZE-L（Linear ZE，线性共享随机性），不是生产优化承诺。**

- 先完成当前 C3 合批研究的独立基线；不得把本方案混入 C3 实现或重开已结案的 LP-5、尾部 reselect、旧宽度 sweep、LPW/Loop adapter 路线。
- 可以提前进行 CPU 合成数学测试及公开数据的离线设计；真实 4090 实验仅在单独授权窗口运行。禁止读取、导出生产留存的用户请求、代码和工具返回。
- 优先验证“利用固定随机性增加实际提交 token”，而非改变最终 token 的概率分布。若固定宽度测不到足够命中信号，则停止。
- 初步保留线：真实协议下吞吐至少 +5%（点估计，配对 95% 区间下界 > 0）；更理想为 +10%。同时满足正确性、任务质量、首出、主/子并发和显存门，不能只看 tok/s。
- 完整独立回滚：默认关闭。实现再快也不自动上线；候选仅在测量、审计和用户单独确认后部署。

### 1.1 选择的路线

| 路线 | 工作量与证据 | 选择 |
|---|---|---|
| ZE-L：原线性 1–8 行内共享随机带 | 保留 existing verify/commit，CPU 筛选 → 小原型 → 同带精确验证；可用旧草稿作消融 | **本文件唯一实现范围** |
| 论文 ZE 树（多分叉、16 行） | QSA/GDN/PLE 每分支状态、树掩码、分支提交、宽度性能都需要重新设计；目前 9 行起有成本跃升 | 不属于本探索 |
| MZE：用更高概率 token 替代抽中 token | 局部概率单调不等于正确任务或原始采样；会改变生成分布 | 不进入此精确路线 |

---

## 2. 证据快照与阅读入口

本文写作时已重新读取两个仓库的当前分支。HEAD 审计时间：2026-12-23 00:34（北京时间）。

| 资产 | 固定版本与意义 |
|---|---|
| 引擎主分支 | [lkyprogramer/inkling-4090-engine @ 2a2e3318d1bece8754d434628479646fc10d69ef](https://github.com/lkyprogramer/inkling-4090-engine/tree/2a2e3318d1bece8754d434628479646fc10d69ef) |
| 实验台账 | [CodexGame / 4090-report @ 86ee53070f2218e81ab902445ed0d3c97597d393](https://github.com/lkyprogramer/CodexGame/tree/86ee53070f2218e81ab902445ed0d3c97597d393)；根目录 ledger/ |
| 当前 C2 | [v3.0.498 部署回执](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_kv2_deploy_20261222/README.md)、[v3.0.497 实验](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_kv2_20261222/README.md) |
| C0 真实工作负载轮次 | [model.txt](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_c0_20261222/model.txt)、[C0 说明](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_c0_20261222/README.md) |
| S4-a 采样优化 | [S4-a 门控](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_s4a_20261221/gate.txt) |
| 总路线 | [Qwen4 多会话并发方案](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/projects/qwen4/Qwen4_4090_多会话并发与统一KV调度方案_20261222.md) |
| 论文 | [Yau / Liang / Ré, Zero Entropy Speculative Decoding, 2612.25280v1](https://arxiv.org/html/2612.25280v1)，§2–5、Appendix A |
| 相关反证 | [非官方 samedice @ 130e57d](https://github.com/Heman10x-NGU/samedice/blob/130e57d94f2a00df6b22839b8bf8e6807d6ca4e0/README.md)，BUSL-1.1；只作审计线索，不复制源码 |

执行日必须先重新读 main、4090-report 和部署身份（只在获准的实验机上核对），重新固定 SHA、模型及草稿哈希、feature flags、构建参数及驱动指纹。若 C3 或 sampling ABI 已改变，把本方案的接口和基线重对账后再立合同；不能把历史指标当最新实测。

### 2.1 已有生产条件

- RTX 4090 24 GiB，SM89；Qwen4-35B-A3B，混合 GSQ-RCO routed experts、Swift/Q6/Q8 等现有权重组合，FP8 QSA KV + FP32 index，host FP8 PLE，Q8_0 DFlash2。保持现有权重及量化不动。
- 生产支持 Chat Completions / Responses、Pi xhigh；实际请求设置以冻结回放及新实验为准。当前默认 temperature=1 / top_p=.95 / top_k=20；greedy T=0 是独立路径。
- C1 5,120 MiB 统一 KV 池，C2 轮流 decode 最多 4 会话已上线：384/384 并发与相同复用路径的单独跑逐位一致。主会话速度为 solo 的 63–65%，总吞吐增加要靠后续 C3。C3 目标主会话 ≥60% solo，所有共享验证行的总和先不超过 8。
- C2 后台搬运 4 MiB/轮；池准入按真实固定状态408 MiB、快照104 MiB、每4,096 行40 MiB、增长预留计算。ZE-L 不能挤出或重复分配每会话缓存，不能把同会话多分支假定为普通多会话合批。
- S4-a 保留目标 host judge 与 GPU shortlist；已做概率候选边界修复和完整行回退。新方案需要使用这些真实合法候选，不再额外粗截目标 logit。

---

## 3. 论文实际结果：哪些有证据，哪些仍需实验

### 3.1 方法的本质

对于某一真实前缀，目标概率为 p，草稿近似分布为 q。论文先抽出固定的独立均匀随机数 U(t,i)，每一生成位置 t、每一真实词表 token ID i 对应一个随机数。

精确目标样本可以通过指数竞争：

\[
z_t=\arg\max_{i:p_i>0}\left[\log p_i-\log(-\log U(t,i))\right].
\]

若草稿把同一随机数给 q，则两者在分布接近时可能选中同一个 token。ZE 的树将共享随机性指导路径排序；本实验只借用共享随机性，不借用树。对单个候选 argmax，论文 β>0 不改变最大值的位置，β 是树形路径排序的旋钮，因此 **ZE-L 不扫 β**。

重要：固定随机带只是把原本随机的目标采样变为条件确定，不意味着目标概率变成 one-hot，或每个 token 都可预测。对任意近似 q，匹配率可能比旧贪心草稿更小；不能保证提升。

**为什么现阶段值得测：** 现在目标已按正确分布做点质量投机；若 p=q=[0.5,0.3,0.2]，旧贪心草稿的命中为0.5，共享随机带理论上为1。这个例子只是数学说明，真实 Qwen4 的 q 只覆盖 top16，且有模型误差。

### 3.2 原作者的实测边界

| 指标 | 实测口径 |
|---|---|
| 设备/模型 | 1×H100 80GB，BF16，Muse Glimmer 30B 原版 DFlash-2，B=1 |
| 采样 | T=1、top_k=64、top_p=.95、high；预算 16 行（anchor+15） |
| 精确 ZE | 3,229 题；10 基准等权几何均值，vs DFlash-2 1.153×、vs Verify-16 Tree 1.087×；累计解码统计算法为179.6/154.3 tok/s；二者汇总口径不同 |
| MZE | 另一独立 2,111 题面板，解码耗时的速度比 1.324×（即时间约 −24.5%），未计 prefill 和首 token |
| MZE 任务影响 | 57.37%→56.51%，少18题；均值生成长度4,739→5,315（+12.1%），32K 输出封顶29→75 |
| 接受长度附录 | 十域等权均值，DFlash2 3.56、Tree 3.90、ZE 4.31、MZE 5.79（仅接受的草稿 token，不含 bonus，不等于本地 committed/round） |

论文没有证明同一套算法在 Qwen4、SM89、8 行预算或 Pi xhigh 上的净收益。ZE 的分布等价结论以目标的数值分布和独立随机带为前提，不保证不同 kernel 形状的浮点 logits 完全相同。新随机带也不应承诺与旧数值 seed 下的旧 token 序列一致。

非作者社区实现 samedice 在 Blackwell RTX PRO 6000 + Inkling 2 Mini 的小面板曾报告精确树单流 +2%～8%，但其共享随机基线与线性 ZE 的并发表现不占优。一个固定带树/单行 128 token 对照出现2处不符。它不是本机同模型实测，但提醒必须有同带冷/热及状态一致性门，不能仅因算法证明而宣布工程精确。

---

## 4. 本地真实执行链审计

下表路径均固定至基线引擎 SHA（后续请按新 HEAD 再定位函数，避免行号漂移）。

| 当前模块 | 现状与改造接缝 |
|---|---|
| [qwen4engine.rs:2857–2948](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/api/src/qwen4engine.rs#L2857-L2948) | Decode::start/round/spec_round；当前先输出 anchor，lookup 或 DFlash propose，构造线性 step，judge，emit_round，commit。新 sampler 必须跟随请求的 Decode 状态，而不是 GPU slot。 |
| [qwen4engine.rs:2951–3093](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/api/src/qwen4engine.rs#L2951-L3093) | judge_rows 逐行取 cand_rows，必要时完整行回退；Sampling::dist 按 logit/id 排序并应用 span、temperature、top-k/p。旧 unit(seed,pos) / ACCEPT_SALT 以独立流进行点质量草稿接受，拒绝在其余 token 抽样。新固定带 exact-match 走独立分支。 |
| [qwen4engine.rs:2703–2736](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/api/src/qwen4engine.rs#L2703-L2736) | force_close 思考预算强制闭合后重新抽首个答案 token。所有随机抽样入口必须调用同一新 sampler，强制插入的文本不是采样，仍由原协议处理。 |
| [draft.rs:482–496](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/model/src/qwen4/draft.rs#L482-L496) | 当前每行 LM head top16、候选映射、selector gate；草稿词表子集映射为全局 token ID。在现有数据上改选择，不增加模型推理。 |
| [draft.rs:571–649](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/model/src/qwen4/draft.rs#L571-L649) | ProposalDetail 提供候选和 gate 等诊断；默认 proposal 与 confidence 截断。先固定宽度识别独立收益，之后才单独评估 floor 是否兼容。旧尾部 reselect 已无收益，不复用该路线。 |
| [draft_ref.rs:264–291](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/model/src/qwen4/draft_ref.rs#L264-L291) | CPU 参考 selector：候选 adjusted score = logit + dot(succ[token], pred[prev] * gate[row])。prev 为本候选路径的实际上一个 token，不能只用原 head logits 或已经选过的旧路径。 |
| [session.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/model/src/qwen4/session.rs) | 现有 Session::propose/verify_rows/commit/cand_rows 和 state-only rollback；QSA/GDN/PLE/草稿状态的提交边界不变。执行前定位 S4 shortlist、graph key 与 commit。 |
| [C2 轮转部署](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_kv2_20261222/README.md) | 单 GPU 轮流推进，每请求的 sampler identity 随 Decode 所代表的会话迁移；槽位、DMA、graph replay 不得改变随机索引。 |

### 4.1 防止重复探索

本地已有 n-gram 上下文 lookup、DFlash2 置信度累计截尾、S4-a shortlist、HX36 混合 head 及旧 spec width 优化。LP-5 额外 suffix、W23 尾部重选、W24 重扫 floor 没有合适收益；保持现行逻辑，不重新评估它们本身。本方案只改变 stochastic 主路径中 q 的候选选择与 p 的固定带裁判，而非增加草稿缓存、降低 p 的候选数或重新量化草稿。

---

## 5. 设计冻结：新随机带协议 ZE-L v1

### 5.1 模式及隔离

新增实验开关（建议名，非当前已有）：`ASTRAL_Q4_ZE=0|1`，默认0。仅在温度>0 的 sampled 请求启动时确定一次 `SamplingMode::Legacy / FixedTapeV1`。记录 sampler_mode、RNG schema version 到实验身份，不输出 seed 或 token 内容到生产日志。greedy T=0 走原路径。

新实验还需独立选择 `DraftMode::Greedy / SharedTape`（仅 lab 可配）；用于四臂对照。禁止因运行中出现 unsupported 或低接受率而悄悄切回旧随机流。允许在请求尚未 output 前拒绝候选；若预先定义的退化路径在请求中发生，则以**同 FixedTapeV1 的 plain** 继续，保留 token 语义。设备或模型中途失败按既有错误处理，不声称已完成。

### 5.2 RNG：语义、数学与可复验实现

- 输入：请求 seed（显式 seed 或服务在请求起点按现有规则生成一次）、目标输出的绝对逻辑位置 pos、真实 token ID。pos 沿用引擎 committed 的绝对位置语义（与 prompt 渲染后的实际序列位置绑定），不使用轮号、GPU 行号、候选排名、专家、slot id、批次顺序、线程 ID 或壁钟。重复同 pos/id 得同数；拒绝和回滚不推进全局可变 RNG。
- 建议在 `crates/model/src/qwen4/tape.rs` 定义共享 CPU reference `TapeV1` 和稳定接口，在调用点传入 descriptor。固定 Philox4x32-10（或团队批准的等效 counter RNG；一旦选择，算法、位序、测试向量固定，禁止不同实现各自猜测）。一种明确映射：key=[seed.low32, seed.high32]，counter=[pos.low32, pos.high32, token_id, 0x5A450001]；取 output words[0..2] 按小端拼成 u64。使用 top52 位生成严格 (0,1) 的 U=(m+0.5)/2^52。CPU 为 f64，验证端始终用同一实现。GPU 草稿若使用近似 log，不能参与目标最终裁决；需要对照 CPU 贪心/共享带候选命中与数值容差。
- 新算法使用 log-weight + Gumbel：`score = ln(weight) - ln(-ln(U))`；weight 必须来自合法、正且有限的 target weight。归一化常数独立于 token，argmax 无需再做除法，避免额外误差。使用 f64，以 score 为主、真实 token ID 从小到大为 tie-break（明确处理零质量/非有限；不把 NaN 或空支持集伪造成合法样本）。
- Seed 重现性是**同新协议**的契约。不同算法即使都保持分布，也不保旧 token 路径；不能更改既有用户默认 seed 语义。
- 该 RNG 实现是一个可复现实验伪随机带，理论“独立均匀”假设由算法统计属性和分布测试支持，不宣称密码学随机。

### 5.3 p：目标完整的合法采样分布

严格复用 `Sampling::dist` 的 span、temperature、top-k、top-p 和边界 tie 规则，以 S4-a 的 shortlist 与完整行 fallback 取得候选，进入现有 f64 分布流程后再计算 Gumbel-max。禁止在 p 上仅取草稿 top16、仅取草稿65,536词表、近似 top-p 或跳过 full-row fallback。不得将现有 span 变窄。新旧 sampler 比较的是**同样的合法 p**，而非无限精度原始全词表分布。

### 5.4 q：只利用现有 top16 和 Markov selector

在已存在 top16 候选 C_e 上，根据当前实际 prev，按现有参考公式得 adjusted logits a_e[i]。定义实验分布 q_i ∝ exp((a_e[i]-max)/T_q)，初始 T_q=1；固定 T_q，不调参。q 支持集只在该行 top16，并且使用 remap 后真实 ID。选 `argmax_i(a_e[i]/T_q + G(t,i))` 即可，无需归一化；相同候选集及温度规则下其 argmax 等价于在 q 上抽样。新的 prev 参与下一行 selector 计算；不得复用旧 greedy prev 的 score 或重新训练 DFlash2。

先固定草稿长度 k∈{1,3,7}，排除改变 floor 的混杂。实际 DFlash2 提议数与模型/边界允许数取最小值；不要补造无效草稿。阶段通过后再独立比较 `.35` 截尾（采样后 q_chosen 与旧 confidence 含义不同），先保旧策略同预算对照。论文 β 不属于此线性候选优化变量。

### 5.5 目标验证与提交事务

```text
c0 = s.committed()            # 写 anchor 前的逻辑边界
anchor = 当前已输出、尚待消费的 token
step = [anchor, draft_1,...,draft_k]
rows = verify_rows(step)     # 当前线性因果路径
for i in 0 .. rows:
    pos = c0 + i + 1
    p = canonical_target_dist(row[i])
    z = tape_sample(p, seed, pos)
    if i < k 且 draft[i] == z:
        继续
    else:
        提交已匹配的草稿前缀；将 z 作为 correction/bonus
        break
emit_round / commit 走既有事务，真正 kept 数遵循 EOS、预算、取消
```

以上是接口语义，不把伪代码中提交顺序当成取代现有事务的实现。保留 W23 以后所有 state-only commit/rollback、draft taps 吸收、QSA 行覆盖、GDN/PLE 状态边界。根节点不匹配也能返回第一个目标样本；全中在最后行已有 logits 得 bonus；不得多生成一次、消耗错误 anchor 或将拒绝的草稿写进提交历史。n-gram lookup 命中时仍可作为任意确定性提议进入新目标裁判，但先将 lookup arm 单列，不把 lookup 命中误认成 ZE 的 DFlash2 收益。

**正确性证明轮廓：** 对每个真正前缀，目标计算相同合法 p，同带唯一确定下一 token。无论 drafter 提议什么，只有与此样本相同的 token 能通过，否则返回该样本。归纳得到新 plain/spec 的路径一致；如果 GPU 不同形状计算出的 p 有变化，则该算法证明不能代替工程同带测试。拒绝即以新 plain 对照定位数值来源，不能用旧 RNG、删样本或放宽质量门遮掩。

### 5.6 C2/C3 与服务语义

- 随机带不依赖 slot。停放、恢复、轮转、C3 行映射、prefix 复用的逻辑位置与实际 committed 边界必须精确；同一请求在同一语义前缀下独跑与交错路径一致。
- C3 仅在其原始合同独立通过后评审本候选。总行数 ≤8，不是每会话8行。此阶段先保持现有优先级、主会话份额及 admission，不同时增加 C3 行数。
- 记录和测试每一随机抽样入口：Decode::start、sampled_step、judge/bonus、force_close 后首个答案 token。强制写入的 stop 文本、预算收尾不属于随机样本；两臂应执行相同机器规则。
- 近 capacity 和 max_tokens 时，旧 spec 使用 k.block 与 plain 使用1的先验容量检查差异须单测。新 plain/spec 的合法停止条件在合同中统一；不得通过提前 finish 或丢尾 token 履行“精确”与“速度”门。
- 请求取消、流式 EOS、stop string、Responses 工具调用、断开、恢复均有明确负控；模型/采样适用身份改变时禁止引用旧结果。仅模型权重相同的前缀缓存可按原有精确 token/状态身份验证复用，不能将不同 sampler 产生的历史误认成相同前缀。

---

## 6. 为什么必须保持 8 行；性能判据

### 6.1 本机历史实测基线

[C0](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_c0_20261222/model.txt) 的同一类 Pi 102 请求、25,416 轮：每轮提交 **3.221 个 token**，平均 verify 行数4.51，草稿0.84ms、验证7.00ms、完整轮7.93ms，约406 tok/s。S4-a 的 7.8246ms 是 propose+verify 口径，不与完整轮混用。

定义 B 为实际可见提交 token（不把未提交草稿、被 stop/预算截断的 token 计入），T 为完整轮耗时。整轮汇总吞吐 R=ΣB / ΣT。只比较相同时间边界与实际输出计数。跨会话切换、host copy、pack/unpack、候选传输与 CPU judge 必须计入相应层级的壁钟。

对简化的固定成本情况，新方案需要满足：

\[
B_{new}\ge B_0(1+g)(T_0+\Delta T)/T_0 .
\]

以下是基于历史 3.221/7.93 的**敏感性测算，不是 ZE 实测**：

| 新增每轮耗时 ΔT | 打平所需 B | 吞吐 +5% 所需 B | 吞吐 +10% 所需 B |
|---:|---:|---:|---:|
| 0.00 ms | 3.221 | 3.382 | 3.543 |
| 0.10 ms | 3.262 | 3.425 | 3.588 |
| 0.20 ms | 3.302 | 3.467 | 3.632 |
| 0.40 ms | 3.383 | 3.553 | 3.722 |
| 0.80 ms | 3.546 | 3.723 | 3.901 |

在原控制成本下，增加约0.20–0.37个 committed token/轮可能支持 +5%～10%；如果提议长度也改变，应以实际宽度分布和整轮时间重新估算，不将命中率公式直接当端到端提速。按请求聚合、真实 task-success wall-time 也是必测项。

### 6.2 宽度的真实成本

[C0 成本表](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_c0_20261222/README.md) 中已有相同路由诊断：8行单会话8.10ms，4会话各2行8.52ms；12K/150K 的9行22.91/23.16ms，16行24.86/25.44ms。它是记录路由的现有窄/宽 kernel 名义成本，未包含真正的独立多会话所有状态开销，不代表树形吞吐。

在该9行成本下，即每轮9 token 全中，仅按 verify 算也约389–393 tok/s，低于历史406，尚未计草稿与提交成本。16行仅 verify 打平就需约10.10–10.33 token/轮。故不为复制论文16行改变快路；C3 宽度16 如果未来独立过门，再另议。

---

## 7. 分阶段独立执行计划

总预算原则：先 CPU 计算与 synthetic oracle，再有条件的短 GPU 窗口。预算为建议上限（需执行方根据最新硬件状态及用户批准确定），不能据此擅自占用生产。每阶段生成可审计 JSON/MD 汇总，冻结合同后才能跑；不得看到结果才改门。

### ZE0 — 静态/CPU 数学验证与离线可行性筛选（不需要生产 GPU）

**输入：** 公开/自建的 agentic、tool-call、代码、数学、长上下文样例；显式分开发集与未见测试。历史 Pi102/549 可使用其认可的隔离实验设施作后续门控，但禁止从保留的生产日志挖取原始 prompt/response。

- [ ] 创建独立实验合同与元数据 schema（建议以 `tools/q4/ze/ze_contract.json`、`ze_offline.py`、`tests/test_ze.py` 组织，路径在开始时以实际仓结构确认），冻结模型、草稿、版本、请求设置、宽度、种子、输入哈希、输出聚合字段与盲测分割；不修改原有合同。
- [ ] 实现仅用于 CPU reference 的目标采样器和同带 q 选择；覆盖 Philox 已知向量、u 排除0/1、极小概率、p/q 支持不重合、等概率 tie、位置变化、remap 全局 ID、空/NaN 候选错误。
- [ ] 数学负控：p=q=(.5,.3,.2)，旧点质量期望.5、共带匹配1；p/q 支持集完全不交则命中0。用固定多种子频率检查新目标抽样分布（预登记 multinomial/总变差误差容许范围，提供统计区间）；不要用真实模型来代替这些 oracle。
- [ ] 离线评分所需字段：每个**相同真实前缀**上的目标合法 p、草稿 top16 全局 IDs、原始 draft logits、前驱条件 adjusted scores / gate、实际 prev；存仅授权公开 fixture 的必要实验数据、聚合结果。仅旧日志中的已选 IDs/chance/accepted 不能还原分布。
- [ ] CPU 先用合成分布验证计算；真实模型候选与 p 的采集若当前没有授权隔离样本，留待 ZE1 授权窗口（不能伪称“离线已有数据”）。逐个前缀用多随机 seed 测 `p(d_greedy)`、支持上界 p(C)、最大耦合上界 Σmin(p,q)、实际共享带抽中概率、P(target不在C)、各 draft 位置条件被提出/命中、第一处失配位置。记录置信区间与各任务桶。
- [ ] **停止门：** 若真实同前缀支持集或实际匹配率显示共享带不可能达到 +5% 的成本门，或在关键代码/工具桶较旧候选显著退化，关闭；不要上树或降质量挽救。若只做 CPU 合成，结果仅证明算法正确，不代表性能信号。后续真实采集必须先通过 ZE1 的隔离准备。
- [ ] 注意：共享带若改变首草稿，现有旧分支后续 logits 不能用于新路径接受率。只能按前缀做局部比较；链接受/性能预测必须实际生成新候选并重新验证其前缀。不要把 1..7 的独立概率简单相乘当正式回执。

**验收物：** 版本化合同、固定 RNG oracle、CPU tests、support/match 上界报告、GO/HOLD/NO_GO 和理由。没有真实采集则明确 UNKNOWN，不承诺提升。

### ZE1 — 可关闭的独立采样器、线性候选原型（短隔离窗口）

**依赖：** ZE0 CPU oracle 通过；C3 原主线完成或用户允许独立实验。不接收生产流量。

建议文件地图（名称为提案，执行时在实际 HEAD 核实结构）：

| 文件/模块 | 职责 |
|---|---|
| 新增 `crates/model/src/qwen4/tape.rs` | `TapeV1 {seed:u64}`、`uniform(pos:u64,id:u32)->f64`、`gumbel(pos,id)->f64` 和跨 backend oracle。声明 module/export，供 api 与 model 使用。 |
| 修改 `crates/model/src/qwen4/draft_ref.rs` | 新 `walk_with_tape(..., tape, start_pos, anchor, max_drafts)`，使用前驱 score 和递增逻辑位置的 CPU reference。旧 walk 不改。 |
| 修改 `crates/model/src/qwen4/draft.rs` 与对应 selector op/CUDA kernel | 新 `ProposalMode` 及参数，default Greedy；先 CPU 诊断/实验路径 (避免大规模传输)，只有收益模型支持时实现 GPU selector 内计算 shared noise。 |
| 修改 `crates/api/src/qwen4engine.rs` | 统一 `draw_target`，模式在新请求启动时确定；覆盖所有随机入口和 judge；旧路径完全保留。 |
| 修改 `crates/model/src/qwen4/session.rs`（最小范围） | 仅传 proposal descriptor 和调度/graph 输入，若 graph capture 参数不支持动态值，使用现有固定地址小参数区；不改 QSA/GDN、PLE 或 KV 格式。 |
| 新增实验脚本/回执（单独实验目录） | 计数器、配对运行、固定种子测试、性能统计、提交/失败/回滚记录。 |

- [ ] **先写失败测试**：同 seed/pos/token 的 RNG 跨调用、跨 slot 相同；不同 seed/pos/id 正确变化，前缀复用不改变索引；固定 p、已知 tape 的 target draw 和全部合法 token 规则匹配；旧 `judge` 不变。运行 `cargo test -p astral-model tape`、`cargo test -p astral-api qwen4engine`（具体测试过滤按当前 crate 实际命名），先确认新测试能发现缺失实现。
- [ ] 实现 TapeV1 CPU oracle。测试通过后接入 `SamplingMode`，不修改 `Sampling::dist`。single draw 与 multi-row judge 的相同合法 p 必须调用相同新函数；复用原 full-row fallback。
- [ ] 实现固定宽度 Greedy vs SharedTape 的线性 proposal，先使用参考路径，在相同合成/公开前缀收集并验证 ZE0 的真实 p/q 条件数据。如果不满足 ZE0 真实收益门，立即停止，无需 GPU 新 kernel。不得访问生产留存日志。
- [ ] 若获得真实收益信号，再实现紧凑 GPU 选择。传输 seed/逻辑位置为每请求小参数区；GPU 使用全局 token ID。禁止每轮全词表 random tensor 或新增全 logits D2H，保留现有 S4 优化及 CUDA Graph；若草稿选择 GPU 浮点与 CPU reference 差，需要报告，但只要目标正确裁决，草稿误差仅影响性能，不可影响目标结果。
- [ ] 证明同候选不同宽度的目标分布足以实现同带 exact 路径（target top-k/p/span 边界、高置信/平局、极端温度、无草稿、lookup、新 seed、near capacity、EOS/tool stop、forced close）。候选故意错误必须触发正确 fallback；旧 sampler 不得被新模式污染。
- [ ] **固定预算**：先 1/3/7 个草稿，目标行数 ≤8。所有错误由实验版处理。小窗口先测短 synthetic +8K，再32K，不足信号不去128K/200K。达到预算仍不能过门，停并保留已知失败。
- [ ] 把新增实验代码放独立分支；开关默认关。执行格式检查、定向 tests、repo 现有 fmt / clippy / selftest 命令；验证预期失败与通过结果并记录。任何提交/推送/PR 均需实际授权，不在此计划执行时自动发生。

**验收：** CPU oracle 与 GPU 参数/候选兼容，旧路径无变；新 tape 的同路径逐 token 对照无差异；基础有效成本有机会满足 +5%。未达标禁止进入完整任务运行。

### ZE2 — 四臂对照：识别耦合收益而非新随机序列碰巧更短

| Arm | 目标采样 | 草稿 | 作用 |
|---|---|---|---|
| A | 旧 legacy | 旧 greedy | 生产/性能基线 |
| B | FixedTapeV1 | 关闭（plain） | 新协议的正确性 oracle |
| C | FixedTapeV1 | 旧 greedy candidate | 同随机带、同宽度的对照 |
| D | FixedTapeV1 | 新 SharedTape candidate | 唯一改变草稿策略的实验 |

- [ ] 固定同一 prompt manifest、会话身份、seed、温度、top-k/p、上下文、模型和 DFlash2、工具环境、输出预算、候选长度，按交错 ABBA 或预登记随机顺序执行。C、D 的固定宽度和 floor 条件完全相同；先不改变 `.35`。B 无草稿是语义参照不是速度门。
- [ ] B/C/D **同 seed、新带** 输出路径（含正常回答、tool call 和 finish reason）必须一致。若不一致，将差异定位到 Rng/draft index/target shortlist/verify 浮点/rollback/终止语义；任何一个无法解释的 token 不符都是 FAIL。旧 A 与关闭新开关的同配置重跑仍按原据可逐 token 对照；不同采样器 A vs B 不要求相同 token，比较分布及任务表现。
- [ ] 首位置/条件接受/落空统计：不能在 q 不支持的 token 线上逼迫目标接受；区分 accepted/kept/emitted/bonus、EOS 截断、lookup 命中、草稿宽度、容错回退。分开 report propose、verify、selector、commit、host transport 和整个轮、整个请求。
- [ ] 先开发集8K/32K；判断差异后冻结策略（不调β；若确有必要改变 T_q 或 floor，作为新的预登记独立实验）。正式验证加入128K/200K、冷启动与热复用、多轮工具链以及正确答案/错误答案/长度截断样本。
- [ ] 真实任务采用同 Pi/Codex 流程、解析、工具环境、xhigh（另设高/低分组）和固定任务集；每题多预定 seed。对旧协议与新协议的质量采用配对任务/种子 bootstrap，按题聚类，不把 token 当独立样本。若样本不足以确认非劣，结论 HOLD，不把“p>0.05”当质量通过。
- [ ] 性能：C vs D 同目标序列，净有效吞吐点估计 ≥1.05×、request-level 95% CI 下界 >1.00；同时 D vs A 的代表性真实任务成功调整墙钟改善（建议至少5%，否则 HOLD）。+10% 是优先验证的强信号。任务正确时长、全部任务耗时与失败数均需报告，不仅删除失败样本后比较成功时长。
- [ ] 质量门建议：A vs D 预登记非劣界 −1pp（配对区间下界≥−1pp；样本不足则 HOLD），任一关键代码/工具/结构化桶不得出现超过预设容许差；现有质量门照常，不能仅依赖平均 NL/ KL。B/C/D 必须同带逐位 token 相等，原采样参数错误处理不变。强制闭合/工具调用不得新增失败。
- [ ] 性能副作用：单会话冷首个有效输出 P50/P95 比基线不高于1.03，prefill 不明显回退；温度0旧路径不变；新增 GPU/host 工作区须实测，满足现有 C2/C3 准入，不能通过缩减200K上下文或提高截断率来释放容量。

**验收物：** 4 臂身份清单、配对结果、门控置信区间、质量与失败类别汇总、原 offset/seed 复现问题的最小匿名 fixture。收益未达门，关闭候选，不重启历史被否决路线。

### ZE3 — 复用、轮转及 C3 并发兼容（仅在 ZE2 通过后）

- [ ] 使用同固定随机带、同会话实际 prefix 路径，对照单独运行/2–4 交错，覆盖200K 主会话+2短子会话、不断 fork/取消、主会话暂停恢复、L1/L2 host 迁移及 graph reuse、长会话强制收尾。C2 当前384/384合格路径为参考，新增回放至少覆盖相等范围的状态边界。
- [ ] 现有服务协议 C2 同带严格对照，子代理优先级按已知带 header 的 provider 验证；未带标记与带标记分开。不因把子代理认成主任务而过门。
- [ ] 若 C3 已上线，逐行验证的 row descriptor 必须携带正确会话、逻辑 pos、sampler version。不同会话 seed 相同仍以其实际逻辑序列和各自状态前进。保持 C3 原门（主会话≥60% solo；两路合计≥1.2、四路≥1.4为当前规划门）同时比较同一 C3 config 的 ZE on/off；不得把 C3 本身的增益当 ZE 增益。
- [ ] 确认共用的8行预算、绑核/后台搬运成本、主会话 P95 和可见 ITL 不退（容许范围按事先冻结的本机噪声门）。至少报告后台等待、显存与 host restore、驱逐次数。若单路有收益而并发门失败，限制在不影响并发的独立实验，不默认上线。
- [ ] 设负控：随机索引改为批位置应在逆序/交错测试失败；跳过 full-row fallback、改变容量结束条件或仅改 judge 不改首 token，应出现明确测试失败。负控仅在实验进程隔离启用。
- [ ] 全部通过才可提出 merge/deploy 建议；生产改动、重启、持续日志留存均需用户确认。

### ZE4 — 部署边界与回滚（候选通过且用户审批后才执行）

- [ ] 准备开关关闭版本的 exact 回归和原部署身份备份，沿用 v498 已有 deploy/guard/runbook 流程，不改 scheduler 默认、模型版本、日志策略或机器驱动。先同一候选二进制在 OFF 重跑旧门（至少现有 549/102 和完整 selftest、12/12 HTTP 等实际台账要求）。
- [ ] 以部署合同的短真实客户端并发检查 + 支持新旧采样协议的 smoke 验证，确认 feature flag 实际生效；严禁外层 env 被 run.sh 清理而误把 OFF 当 ON。检查模型哈希、运行中二进制、实际配置、错误/崩溃计数及缓存压力，不收集客户内容。
- [ ] 数据采集只统计聚合型指标，并明确新 sampler 版本及采样参数，不跟踪私人请求内容。任何采样协议差异应给用户清楚的模式说明。若质量、性能、容量或请求语义退化，关闭实验开关并回滚到批准的旧二进制和配置，保留原台账记录。
- [ ] 上线前按独立审查确认，生产稳定后才更新计划和台账。实现者不得自动授权自己 deploy。

---

## 8. 验收结果模板（供后续写入实验包）

| 字段 | A | B | C | D |
|---|---:|---:|---:|---:|
| pinned engine / binary identity | | | | |
| sampler / draft mode / width | | | | |
| prompt/seed manifest SHA | | | | |
| 真实上下文与总 verify 行 | | | | |
| 三种 seed 配对任务数及通过数 | | | | |
| 新带 B/C/D mismatch count | 不适用 | 0 oracle | 必须0 | 必须0 |
| 旧 A 对 flag OFF mismatch | 必须0 | 不适用 | 不适用 | 不适用 |
| accepted drafts/round | | | | |
| committed tokens/round | | | | |
| total round ms、ms/committed | | | | |
| decode committed tok/s + CI | | | | |
| full wall/success-adjusted wall + CI | | | | |
| cold TTFT / 首个有效输出 / ITL p95 | | | | |
| cap/forced close/tool error/fallback | | | | |
| VMM pool + workspace high watermark | | | | |
| 主会话速度 / 后台吞吐 / restore P95 | | | | |
| 最终判决 | BASE | ORACLE | CONTROL | GO/HOLD/NO_GO |

回执必须声明：真实完整运行、CPU 合成、只测试 kernel 或解析估算是不同类型的证据。结果采用固定种子和冻结门，保留失败候选；不因门难过而事后改统计口径，更不能删掉被截断或失败的任务来制造收益。

## 9. 最可能出错的五个 review focus

1. **候选 ID 或位置错误：** Gumbel 与 trial/slot/row 或词表子集局部索引绑定。测试 remap、拒绝回滚、prefix fork、C2/C3 变化 (ZE1/ZE3)。
2. **目标分布被缩小：** 为省事在 p 中只保留 draft top16、漏了边界 ties 或 full-row fallback。测试 p 支持/完整行、极端 top-k/p、空输入 (ZE1)。
3. **首 token 和尾端不一致：** 只改 judge，没改首样本/force_close/bonus，或近容量提前停止。测试全拒、全中、EOS、budget、stop、工具流式及 near capacity (ZE1/ZE2)。
4. **错误收益归因：** 用旧路径 logits 推演新分支、改变 floor、用单 kernel/轮代理实际 token 或正确任务；冻结宽度与 A/B/C/D 回放比较，报告请求级 CI (ZE0/ZE2)。
5. **工作区或状态串扰：** GPU 小参数区、graph capture、C3 row descriptor 或会话迁移改变 RNG，产生错误提交。做取消、中途强制故障、恢复和逆序交错负控、容量/主会话门 (ZE3/ZE4)。

## 10. 最终决策规则

- ZE0 无真实潜力：NO_GO。只看 CPU oracle 而无 p/q 实际前缀证据：UNKNOWN。
- ZE1 无 exact 路径、超工作区或无成本信号：HOLD/NO_GO，不进入长验证。
- ZE2 吞吐不足5%或质量/正确任务耗时不达标：NO_GO 或 HOLD（样本不足），保持现有模型和 sampler。
- ZE3 不满足 C2/C3 协议或主会话服务质量：失败，不能默认部署。
- 全部门通过也仅形成候选回执，用户再决定是否部署。

**建议工程顺序：** C3 独立完成 → ZE0 低成本筛选 → 同带 target sampler → 线性候选优化与四臂验证 → 有条件的 C3 兼容。真正的收益点是每轮多提交正确的 token，而不是扩大 draft tree、牺牲原始分布或优化一个孤立 kernel。

---

## 11. 来源索引与复现材料

1. [Zero Entropy Speculative Decoding 原文，arXiv 2612.25280v1](https://arxiv.org/html/2612.25280v1)：方法、精确性定理、第5节实证及附录接受/输出长度。
2. [官方论文摘要](https://arxiv.org/abs/2612.25280v1)。本次检索未确认正式作者代码仓，不将社区实现冒充原作者实现。
3. [Astral 当前采样裁判源代码](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/api/src/qwen4engine.rs#L2951-L3093)。
4. [DFlash2 当前 selector 参考](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/model/src/qwen4/draft_ref.rs#L264-L291) 与 [GPU 草稿实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/2a2e3318d1bece8754d434628479646fc10d69ef/crates/model/src/qwen4/draft.rs#L482-L649)。
5. [C0 同口径基线](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_c0_20261222/model.txt)，[宽度与批次回执](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_c0_20261222/README.md)。
6. [C2 实际验收](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_kv2_20261222/README.md)；[部署](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_kv2_deploy_20261222/README.md)。
7. [S4-a 门控](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/tools/q4/results/q4_s4a_20261221/gate.txt)；[最新 ledger/07_tasks](https://github.com/lkyprogramer/CodexGame/blob/86ee53070f2218e81ab902445ed0d3c97597d393/ledger/docs/07_tasks.md)，查询 LP-5、window 23/24、S4 与 C0/C2 以防重复。
8. [独立社区 samedice 复现](https://github.com/Heman10x-NGU/samedice/blob/130e57d94f2a00df6b22839b8bf8e6807d6ca4e0/README.md)，仅作对照及失配风险，许可证为 BUSL-1.1，禁止将其代码视为可直接复用的 Apache 组件。

**交付范围：** 本文件为独立可执行研究方案。未改变引擎、模型、台账、服务、GPU、日志或现有任务队列；所有建议门槛为拟冻结合同值，非已完成实验。
