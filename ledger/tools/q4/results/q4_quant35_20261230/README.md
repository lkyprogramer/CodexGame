# 专家量化质量：先测余量，再决定要不要换 Dynamic v3.5（2026-12-30）

状态：**规则已写定，NOT_RUN**。用户要求质量优先于速度，并要验证 Unsloth Dynamic v3.5。规则：[rules_qx1.txt](rules_qx1.txt)。

## 为什么先测余量

- [事实] 生产的专家权重来自 GSQ-RCO IQ3_S，不是 Unsloth；另有注意力 overlay 和自训草稿。
- [事实] Unsloth 自测（同名 IQ3_S，v3.5 对 GSQ-RCO）：DeepSWE 65.49 对 59.73，Terminal Bench 2.1 83.92 对 80.39，Terminal Bench 4.1 15.85 对 16.40，KL 0.0181 对 0.0271；v3.5 的文件大 1.8 GB。来源：[官方页](https://unsloth.ai/docs/basics/dynamic-3.0-ggufs/unsloth-dynamic-3.5-ggufs)。这些分数没有第三方复现。
- [事实] 官方页没有 v3.5 对 v3.1 的任务分数，只有 KL 曲线。社区实测 UD-IQ2_XXS 的新版 KL 反而更高（WikiText-2：0.240 → 0.301），[讨论 106](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/discussions/106)。
- [事实] v3.5 的 UD-IQ3_S 专家比现在多 2.23 GiB，120 个张量里有 64 个的格式引擎还不支持，不能直接换上。
- [推断] 换 3 位文件能补回的，最多约等于现在的专家相对高精度专家丢掉的部分。NVFP4 专家本机就有，引擎直接支持，所以先用它量这个余量。

## 步骤

| 步 | 做什么 | 继续的条件 |
|---|---|---|
| QX1 | 同一引擎换成 NVFP4 专家，跑 55 道真实任务 3 遍，不明确再加 2 遍；上下文上限降到 131,072，只为放得下 | 通过率高 ≥ 3 点，或每解一题的输出 token ≤ 0.90 倍且区间低于 1 |
| QX2 | 同一个 llama.cpp 里，v3.5 UD-IQ3_S 整个文件对 GSQ-RCO IQ3_S 整个文件，跑同一批任务 | 规则在运行前另写 |

真要采用，专家多占的显存只能从会话池里出，会影响 2–3 路长会话并发，由用户决定。
