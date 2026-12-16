# E 阶段新题集（第 1 部分，v3.0.421）

[evalset.py](evalset.py) 只用标准库：题目生成、三态判分（pass / fail / unknown）、自检。设计见计划 §4.2。

| 题族 | 内容 | 深度旋钮 |
|---|---|---|
| F1.perm | 5–8 个盒子做 d 次交换或三循环，答每个盒子里的物品 | d 4–64 |
| F1.reg | 3–4 个寄存器的直线程序（加减、赋值、条件跳过），答所有寄存器 | d 4–64 |
| F2 | 虚构事实表加近似名和错误关系的干扰行，从起点沿 d 条关系走到终点 | d 2–10 |
| F3 | 生成的 Python 函数（循环和嵌套随 d 增长），答返回值；参考答案在白名单内置函数和步数上限下实际运行得到 | d 1–8 |
| NEG | 生成的算术和常识单词题，负对照 | — |

- 题目是 (seed, depth) 的纯函数，不依赖 hash 顺序。`GOLDEN_SHA256` 固定了一组参考题的摘要，改生成器必须同时改 `GEN_VERSION`。
- 种子：开发 0–999；留出 100000 起（`build` 不加 `--allow-heldout` 就拒绝）。
- 判分：去掉 think 块后取最后一行 `ANSWER:`，按题族规范化；没有这一行记 unknown，统计时按未通过算。
- 自检 `python3 -IB evalset.py selftest`：确定性、跨进程一致、参考答案全部通过、每题至少 3 个系统性错误答案全部不通过；1,100 题、33,218 次判分，约 2 s。
- 未完成：F4 规划 v2、F5 新鲜代码修复、F6 长上下文。NEG 在 d=1 有少量重复题（50 个种子 46 个不同）。

**v3.0.450（Q 阶段）：**
- 深度范围放宽：F1 到 256、F2 到 32、F3 到 24；F3 允许更长的答案。原深度的题目不变（`GOLDEN_SHA256` 照旧通过，门控用的 e17a51e5… 不变），所以 `GEN_VERSION` 不变；放宽后的范围由 `GOLDEN_WIDE_SHA256` 固定。
- 新题族 F2c（因果对照，共用 F2 同一种子的表）：`chain` 即 F2 原题；`last` 只做最后一跳，起点是真实的倒数第二个实体；`indep` 给出每一跳的主语，逐个查表，不依赖上一跳。由 `GOLDEN_F2C_SHA256` 固定。
- [evalset_run.py](evalset_run.py) 新增：`--effort`（think 的 xhigh/high/low），`--rep`（采样种子），`nothink`（关思考，按模型卡的非思考采样），`direct`（关思考、greedy，提示末尾要求只写 ANSWER 行），每条记录增加 `reasoning_chars` 和 `dup_lines`（重复行占比，用来区分重复输出和长推理）。
- Q1 的选格与统计：[q1_cells.py](q1_cells.py)、[q1_stats.py](q1_stats.py)。
