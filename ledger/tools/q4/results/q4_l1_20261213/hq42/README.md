# HQ42：稠密主干值限制到 6 / 5 bit 的质量探针（v3.0.435，B 类）

- fork [1224596](https://github.com/lkyprogramer/inkling-4090-engine/commit/122459610fc26677bbbff495a63a4c7833890ac4)：`ASTRAL_Q4_DENSE_LOW=g1,g2`（opt-in）把这些组的 Q8_0 值限制到 ±`ASTRAL_Q4_DENSE_LOW_MAX`（默认 31，即 6 bit；15 即 5 bit），布局仍是 Q8_0。这是“假量化”，只用于判断质量：字节和速度都不变。
- 脚本：[q4_hq42_gate.sh](../../../q4_hq42_gate.sh)。同一个二进制（sha 前缀 77068986884b1561）跑三个 arm：
  - A：生产 v3.0.433 的环境（含 TOPK5）；
  - T6：A 加 `ASTRAL_Q4_DENSE_LOW=gdn,qsa,shared,ple`；
  - T5：T6 加 `ASTRAL_Q4_DENSE_LOW_MAX=15`。
- 判据（运行前定好，与 HX39/HX40 相同）：EQ1 greedy 420 题 b − c ≤ 1.64√(b + c) 且 pass(T) ≥ pass(A) − 8；EQ2 think 105 题 pass(T) ≥ pass(A) − 3。
- 文件：[verdict.txt](verdict.txt)、[STATUS.txt](STATUS.txt)，以及三个 arm 的 eq_greedy_*.jsonl / eq_think_*.jsonl。

## 结果 [事实]

| arm | greedy（420） | b / c（限值） | think（105） | 结论 |
|---|---:|---|---:|---|
| A | 356 | — | 94 | — |
| T6 | 356 | 22 / 22（10.88） | 96 | **PASS** |
| T5 | 345 | 34 / 23（12.38） | 90 | **FAIL**（EQ1、EQ2 都不过） |

- 锚点：A 的 greedy 和 think 答案与 HX39 T（v3.0.431 生产）420/420、105/105 完全相同，说明本轮 A 可复现。
- 对 HX36 T 锚点（greedy 349）：A 356（b 20 / c 27），T6 356（b 21 / c 28），T5 345。T6 与 A 的漂移幅度和 A 自身相对旧锚点的漂移幅度相当。
- T5 在 F1.perm 32（A 9 → 4）、F3 8（14 → 11）、F1.reg 64（19 → 17）上下降。

## 解读

- [推断] 这四组稠密权重存成 6 bit 在质量上可接受，5 bit 不行。下一步是把 T6 做成真正的打包格式（每行 3K/4 字节），让解码少读字节。值与 T6 完全一致时，质量结论直接沿用本轮。
- 结果：打包格式见[窗口 34](../w34/README.md)，经 [HX45](../hx45/README.md) 上线。
