# 2027-01-02 新增 11 份探索的核查结论（v3.0.565）

只读核查：对照台账、引擎 `7e6a0ec` 和外部源码，没有使用 GPU。上限用我们自己的实测数字推算。

**结论**

1. [推断] **Qwen4 和 Inkling 都没有值得单独立项的探索。** Qwen4 只剩一项能过线，只加快冷长提示，按真实流量约省 0.3% 的模型时间。
2. [推断] **后续重点转到 NemoChonk-95B。** 自研为主线，其他引擎只作对照。执行入口是 [95B 部署方案第 0 节](NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)。
3. 已在跑的 Inkling 六遍任务照常跑完，按事先写定的规则收尾。

## Qwen4 与 Inkling：逐份判定

| 文档 | 判定 | 主要依据 |
|---|---|---|
| [Shifter](Shifter-Qwen4-SM89-SQ-SIQ-Exploration.md) | 只留一项：专家输出按列分段合并 | 逐层挑格式已在 [v3.0.564](../../../../ledger/tools/q4/results/q4_kaggle_mix_20270101/README.md) 关闭；新格式要另写内核，[推断] 抵不回成本 |
| [SASS / PTX](SM89-SASS-PTX-Qwen4-Inkling-Quality-First-Optimization-Exploration.md) | 不做 | 五个内核各自要提速约 6%–47% 才到 0.07 ms/轮的门槛；共享内存查表已实测慢 2–5% |
| [Register-MMA](SM89-Register-MMA-NemoChonk-Heterogeneous-Affinity-Exploration.md) | 对 Qwen4 不适用 | 现用专家没有 Q4_K；两个同类改动已实测不达标（[v3.0.563](../../../../ledger/tools/q4/results/q4_prs_20270101/README.md)）。线程和亲和性部分并入 NemoChonk |
| [CUDA 执行路径](CUDA-Execution-Path-SM89-Qwen4-NemoChonk-Diagnostics-Exploration.md) | 已有等价工具 | 诊断字段并入 NemoChonk 的指标 |
| [GGUFlash](GGUFlash-Qwen4-Inkling-SM89-Lossless-Branch-Verification-Exploration.md) | 不做 | 按成本选草稿数已关闭；token 树没测过，[推断] 填不上 Inkling 的速度差距 |
| [GDN 状态与 L2](Qwen35-GDN-L2-State-Precision-SM89-Qwen4-NemoChonk-Exploration.md) | 不做 | 状态读写全部免费也只省 1.65%，实际不可能全省 |
| [CASS](CASS-Inkling-Qwen4-SM89-Critical-Path-Exploration.md) | 不做 | 论文只测单请求贪心；Qwen4 的多会话部分已关闭 |
| [Agnes 3.1](Agnes31-Flash-Qwen4-Inkling-SM89-Damped-Loop-MTP-Exploration.md) | 不适用 | 这是另一个模型，不改进现有两个 |
| [Rootstock-CART](Rootstock-CART-Inkling-Qwen4-SM89-Training-Exploration.md) | 不做 | 要训练；草稿重训余量约 1.4%，低于 3% 门槛 |
| [Tundra v2](Tundra-v031-Qwen4-NemoChonk95B-SM89-Integrated-Exploration-v2.md) §14 | 两项都不单独做 | 短专家组只影响长提示；图失败隔离的测试随 NemoChonk 的图代码一起写 |

**唯一留下的一项**：长提示里每层的专家输出按列分段，让中间结果留在 L2，不写回显存。

- [推断] 冷长提示净上限约 5%，实际可能 2–4%；可做到逐位相同，质量和显存不变。
- 长提示约占真实模型时间的 6.6%，所以总收益约 0.3%。
- 安排：NemoChonk 写长提示合并内核时一起设计，再移回 Qwen4。首测用单层微基准，折算整段不足 3% 就停。

## 外部来源核对中发现的问题

- [事实] llama.cpp #36297 在 4090 上快 6–9%，只支持 Q4_K / Q5_K，且不逐位相同；对 NemoChonk 的 IQ 专家没有直接用处。
- [事实] llama.cpp #36505 仍未合并；文档引用的 67.2 对 72.9 tok/s 是两种线程池配置的比较，不是修复前后。
- [推断] GDN 文档的 3.04% 上限用错了分母，按生产的推测轮应约为 1.65%。
