# Q 阶段（Loop）· Q0 准备与 Q1 合同（v3.0.450，2026-12-16）

生产按用户要求停机。二进制 astral-q4-4fdf4bf0（生产文件 v3.0.445 的同一个，sha256 前缀 fc6badfb65797734），adapter v2.2（`dl_lq_v22`）。每次 GPU 运行前后 driver guard 都为 0。

GPT 备忘录的核实见 [memo_review.md](memo_review.md)。

## Q0a：循环路径在生产二进制上的冒烟（[q4_q0a.sh](../../q4_q0a.sh)，[q0a/](q0a/STATUS)）

题目：evalset F1、F2、F3 种子 0 的默认深度，20 题 greedy；其中 8 题再跑 think（high）。

- [事实] 去掉 draft/reuse/park 后的生产环境起不来：`HEAD=hybrid` 需要 `DRAFT_VOCAB`。保留该文件后（它不启用草稿）可以启动。
- [事实] I0 不过：passes=1 与 stock 在 28 条回答中有 24 条不同。退回 LQ-R03 的旧环境（fork 26 的 E）后 28/28 相同。
- [事实] 原因在 session.rs：`PF_F16S`（prefill 流存 16 位，B 类，经 HX38 上线）只在 `lw.is_none()` 时启用，循环计划仍走 f32 流。

## Q0c：去掉 PF_F16S 后重测（同一脚本，第三个参数 PF_F16S；在 4090 上以 q4_q0a2.sh 运行；[q0c/](q0c/STATUS)）

- [事实] I0 通过：28/28 逐字相同。环境清单见 [q0c/env_S.txt](q0c/env_S.txt)。Q1 的 S 和循环臂都用这个环境。
- [事实] 速度（tok/s，含 prefill）见下表。部署配置的数字来自 Q0a 的 P 臂。

| 臂 | greedy 20 题 | think 8 题 | 相对部署配置 |
|---|---:|---:|---:|
| P：部署配置（带草稿） | 659 | 613 | 1.0 |
| S：无草稿 stock | 231 | 229 | 0.36 |
| L1：passes=1（不走 graph） | 215 | 214 | 0.33 |
| T2 | 155 | 154 | 0.24 |
| T3 | 121 | 121 | 0.19 |

- [推断] 同墙钟下，T3 只拿到部署配置约 1/5 的 token。按算力折算（一遍循环按一个 stock token 计，即乐观的工程情形）时，T3 的成本是 3×。

## Q0b：定标（[q4_q0b.sh](../../q4_q0b.sh)，运行中）

部署配置，开发种子 20–29，每格 10 题。nothink 已完成：

| 任务 | 各深度通过率 |
|---|---|
| F1.perm（4/8/16/32） | 0.90 / 0.80 / 0.80 / 0.20 |
| F1.reg（16/32/64/128） | 1.00 / 0.90 / 0.90 / 0.50 |
| F2（4/6/10/18） | 1.00 / 0.80 / 0.80 / 0.80 |
| F3（4/8/12/16） | 0.80 / 0.50 / 0.60 / 0.10 |

- [事实] 关掉思考后，模型仍在正文里写 1–4K token 的推理（中位数），所以 nothink 不是"只靠前向计算"。为此另设 direct 模式。
- low、xhigh 的结果在下一版补上。

## Q1 合同（运行前冻结）

脚本 [q4_q1.sh](../../q4_q1.sh)，选格 [q1_cells.py](../../evalset/q1_cells.py)，统计与判定 [q1_stats.py](../../evalset/q1_stats.py)（规则写在 docstring 里）。

- **题目**：
  - nothink、low 两种设置：按 Q0b 定标，每个任务取通过率 30–70% 的深度（最多两档；没有就取最接近 50% 的一档），留出种子 100000–100024，另加 NEG 负对照；
  - direct（只答 ANSWER 行）：F1.perm、F1.reg、F3 的浅层各档，F2c 的 chain / last / indep 三个变体（共用同一张表），种子 100000–100049。direct 只作能力诊断，不参与判定。
- **臂**：S（无草稿 stock，3 个种子，派生三票多数 V3）；T2、T3（各 2 个种子）；E（部署配置升一级思考：nothink 题用 low，low 题用 xhigh）。开跑前先做 I0。
- **判定**（按算力折算的口径；墙钟口径并列报告）：对每个（设置, 题族, T_k），取成本不超过 T_k 的最强对照，算配对差 D 和按题聚类的 bootstrap 区间（Bonferroni，12 个比较）。
  - SIGNAL：D ≥ 3 pp 且区间下界 > 0。
  - PROMISING：D ≥ 3 pp，但区间下界不大于 0。
  - 任一 SIGNAL → 进入 Q2；否则任一 PROMISING → Q1b（相应格子加种子 100025–100124）；否则 NO_SIGNAL，停掉 adapter 线。
- **两段执行**：第一段跑 direct 和 nothink。之后做无效判断：nothink 没有 SIGNAL 或 PROMISING，并且 direct 中 F1.perm、F1.reg、F3、F2c.chain 都没有 T−S 的 95% 区间下界 > 0，就停止，判 NO_SIGNAL（无效停止）。否则跑第二段 low（约 10 GPU 小时）。只为无效而停，不会提高误报 SIGNAL 的概率。
