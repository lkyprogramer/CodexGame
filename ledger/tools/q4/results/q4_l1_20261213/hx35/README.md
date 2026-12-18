# HX35：NVFP4 LM head（`ASTRAL_Q4_HEAD=nvfp4`）的 B 类门（v3.0.428，2026-12-14）

- 脚本：[q4_hux35_gate.sh](../../../q4_hux35_gate.sh)。
- 两臂用同一个二进制：fork [88984c8](https://github.com/lkyprogramer/inkling-4090-engine/commit/88984c84c25528bdfd07db185b579766779545eb)，sha256 9e13d321…。
  - A = 生产（v3.0.426）；
  - T = A + `ASTRAL_Q4_HEAD=nvfp4`。
- 质量：第 1 轮跑 HX31 的 E 阶段题集，greedy 420 题、think 105 题。
- 速度：A1 T1 T2 A2 四轮，按 HX33 的设计用 q4_http_dec.py，每个长度 12 个问题。
- 生产在 02:12–02:49 UTC 停机，guard 全部 unchanged。

## 结果 [事实]（[verdict.txt](verdict.txt)）

- **EQ1 PASS**（greedy 420 题）：
  - A 350、T 343；只有 A 对 b = 22，只有 T 对 c = 15；b − c = 7 ≤ 9.98。
  - pass(T) = 343 ≥ pass(A) − 8 = 342，只差 1 题就会 FAIL。
  - 100 题答案逐字相同。F3 深度 6 差得最多（A 19、T 15），F1.perm 深度 32 次之（6 对 3）。
- **EQ2 PASS**（think 105 题）：A 96、T 97。
- **A 臂可复现：** 420 + 105 题的答案与 HX31 的 T 臂（v3.0.425 生产）全部相同。
- **HS2 PASS：** 每条请求都返回 200。
  - T 第 1 轮 32K 的第 2 题只回答了 5 个 token（finish stop）；A 对这题答了 72 个 token。题目要求约 150 词。
  - 按 HS2 的定义，这条不算失败，只是不计入 HS1。
- **HS3 PASS：** 首个有效输出不变（200K 冷启动 17.27 vs 17.12 s）。
- **HS1 FAIL：** 解码 ms/token 的 T/A，32K 0.965，200K 0.9998（门限 ≤ 0.98）。
- 结论 **HX35 HOLD**。

## 为什么 200K 没有变快 [事实]（[spec_stats.txt](spec_stats.txt)，服务器 request_end 的汇总）

| | ms/round A → T | token/round A → T | ms/token A → T |
|---|---|---|---|
| 32K 第 1 轮 | 8.807 → 8.400 | 2.413 → 2.336 | 3.650 → 3.595 |
| 32K 第 2 轮 | 8.477 → 7.748 | 2.212 → 2.143 | 3.832 → 3.615 |
| 200K 第 1 轮 | 8.918 → 8.200 | 2.226 → 2.149 | 4.007 → 3.815 |
| 200K 第 2 轮 | 8.458 → 8.477 | 2.095 → 2.008 | 4.037 → 4.222 |

- 每轮耗时合计：32K −6.1%，200K −3.9%。这与[窗口 20](../w20/README.md) 每轮 verify −0.3 ms 一致。
- 每轮 token：4 组全部下降 3.1–4.2%。每组的问题集相同，所以这是系统性的下降，不是文本不同带来的波动。
- 两者相抵，200K 的 ms/token 不变。

## 推断与下一步 [推断]

- 一种可能：草稿模型的 64K 词表 head 也换成了 NVFP4 行，量化噪声降低了草稿与目标的一致率。
- [窗口 21](../w21/README.md) 检验这一点：目标保持 NVFP4，草稿行改回 Q8_0（`ASTRAL_Q4_HEAD_DRAFT=q8`）。两臂目标相同、文本相同，只有轮数会变。
- 质量方面 EQ1 只剩 1 题余量，上线前还要看 F3 深度 6 的差距是否稳定。
