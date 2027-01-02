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

## 补充：NaBi 与 Water 两份（v3.0.568）

只读核查：读了两份文档，并对照 [NaBi](https://github.com/colt2822/nabi/tree/5f9a87c172e9e9c77d56109680cf3e932fbf1393)、[Water](https://github.com/OhRats-Technologies/water/tree/c7fae9dab83568771a5a7b0bcd3958fe51493125) 和 llama.cpp 的源码。没有使用 GPU。

**结论：对 95B 有帮助，但帮助来自 Water 公开的实测和失败记录；两份文档主推的新量化都不立项。**

| 提议 | 判定 | 依据 |
|---|---|---|
| Water：按真实任务重新分配专家精度（W95-01 到 03） | 不做 | [事实] 发布方自报 IQ3_XXS 已恢复原版 99.8%，上升空间很小。[事实] Water 自己挑出一半专家给更多位，KL 0.182，仍不如按大小插值的现成文件（约 0.169）；哪些专家重要随文本变化。我们的 [Kaggle 实验](../../../../ledger/tools/q4/results/q4_kaggle_mix_20270101/README.md) 也是换文本就失效。它没测过“按服务对象的文本来选”，所以不是证伪；但需要约 59 GiB 原版权重和重新量化，代价与空间不相称 |
| Water：1.5 / 2 / 3 位新编码（W95-06） | 不做 | [事实] 3 位版专家 31.76 GiB，比我们的 30.49 还大；能全放进显存的 1.5 位版 KL 1.15、首选一致率 59% |
| Water：down 投影拆块并行（W95-04） | 进 N4 清单 | [事实] 源码确有：按输入维拆块，各写一行，再按固定顺序相加。[待验证] 在我们的 IQ 内核上是否有用 |
| NaBi：K 减均值后存 4 位（NB1、NB2） | 条件项，放在 FP8 KV 之后 | 数学成立：这个模型没有旋转位置编码，llama.cpp 走普通 softmax，所有 K 减同一向量不改变结果。但 200K 只多省约 175 MiB，约 80 个专家、占全部专家字节 0.56%。[推断] 即使省下的 CPU 时间全部可见，上限约 0.16 ms/token |
| NaBi：专家描述和独立字节核对（NB0） | 已包含 | 与 N1 的规格检查、N2 的槽池重复 |
| NaBi：一次发射里用标志位排队 | 不做 | [事实] 作者注明依赖 CUDA 没有承诺的块启动顺序 |

**并入 95B 方案的五条**（细节在 [方案 0.12](NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)）：全驻留一步的实测参照、对拍时固定路由、草稿长度要算冷专家成本、命中率只用留出数据、少量行时 GPU 不按专家合并。

## 补充：Basalt-Ada（v3.0.569）

只读核查：读了[探索文档](Basalt-Ada-NemoChonk95B-SM89-Hybrid-Optimization-Exploration.md)，并把 [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada/tree/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f) 下载到本地，对照源码和相关 PR。没有使用 GPU。

**结论：有帮助，是目前最有参考价值的一个外部引擎。** 它专为 RTX 40 系写，已经支持这个模型和同族的 GSQ-RCO 文件。七条并入 [方案 0.13](NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)，它也加入 N0-b 的对照名单。

| 提议 | 判定 | 依据 |
|---|---|---|
| BA-01：长提示的 IQ 分组张量核（原文排第一） | 大部分已有 | [事实] 我们的 `iq_gemm.cuh` 已有 IQ1_M 到 IQ4_XS 的张量核分组，含 IQ3_S；缺的是两投影形状和新激活，本来就在 N1 / N3。它的 3.07 倍是相对它自己没用张量核的主线，不是我们能拿到的提升 |
| BA-02：循环层长提示内核 | 采用 | 4090 上有整段提示的实测；先 FP32 分段版，再测张量核版 |
| BA-03：按实测成本分给 CPU 和 PCIe | 采用结构，系数自测 | 与方案 0.4 一致，它给出了可用的分配办法 |
| BA-04：CPU / GPU 数值一致 | 已在做 | 我们的约定更强（块内整数累加）；新增“软截幅用同一份算式” |
| BA-05：跨设备完成标志 | 采用内存顺序规则 | 默认仍用 CUDA 事件；不重开常驻内核 |
| BA-06：工作区借用 | 随 BA-02 一起做 | 单独没有收益 |
| BA-07：FP8 张量核注意力 | 条件项 | [事实] 微基准时间少 18%，没有端到端数字；索引打分作者试过，误差变大而收益很小，没有采用。等 FP8 KV 之后再看 |
| BA-08：跳过零激活的列（原文排最后，条件项） | **提前到 N0-b 测** | 原文按 FP32 版评估，认为会改变输出；在我们的整数约定里跳过是逐位相同的，而且正好针对内存带宽这个瓶颈 |
| BA-09：草稿与服务验收 | 已包含 | N5、N6 已有 |

原文提到的“16 / 28 层同时满足格式条件”与我们按文件统计的一致，但这个条件只属于它的 PR，不限制我们。
