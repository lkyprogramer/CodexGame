# GPT 两份 2026-12-14 方案的评审（v3.0.432）

对象：`Qwen4_4090_Followup_Architecture_Optimization_20261214.md`（下称 A）和 `Qwen4_4090_HexCore_State_Cache_Optimization_Plan_20261214.md`（下称 H），均位于仓库 `docs/`，按 fork bfbf945 / 台账 865e67d 编写。核对对象：fork 源码（bfbf945 与之后的 e4b7141、d2d7782、b8d4f0b）、台账回执、4090 生产请求日志。

## A：底层架构与性能

| 工作包 | 判断 | 依据 |
|---|---|---|
| W1 MoE y FP16 | 已实现（PF_Y16，e4b7141）并测完：HX40 HOLD，结案 | 方案的合同（两个 dtype 轴、split-K 回退、同 range 视图、PLE 仍 F32、最后一层普通 combine、消费后失效）与实现一致；差异只有 y 的静默饱和无计数。速度：名义 0.57 s，实测 CLI −0.47 s、HTTP 冷 200K −0.30 s。质量：[HX40](../../tools/q4/results/q4_l1_20261213/hx40/README.md) EQ1 FAIL（b 30、c 16）；对固定锚点 HX36 T，think 97 → 92 |
| W2 indexer 一次性 half 打包 | 可做到 A 类，但上限约 0.15 s（200K），降级 | qkvi 复用前提成立（t > 8 时 attn_prep 与 idx_prep 同一 stream）；同一 `__floats2half2_rn` 保证同 bits。[ncu11](../../tools/q4/results/q4_l1_20261213/ncu11/README.md)：score 核约 110 TFLOPS，已在 f32 累加张量峰值约 70% |
| WQ 质量锚点 / 客户端检查 | 采纳，CPU 即可 | HX31 A 答案未归档，锚点改用 HX36 T；9/11 检查按 CLAMP 开关分别期望 |
| 容量（x/xb 共用等） | 不做 | capacity 固定 206848，显存全部可用，无容量需求 |
| 异构专家 / Loop / 跨层 KV | 不做 | 与方案自身结论一致 |

## H：状态缓存 / Park

| 问题 | 判断 |
|---|---|
| F01 切换时 target 移出 lanes 后不计费 | 属实且已发生：归档 pk_gate 两次 switch 时停放区约 3706 MiB，超 3400 预算约 306 MiB（未 OOM）；最坏超 min(T, S) ≈ 2.4 GiB，而峰值余量约 690 MiB。OOM 时丢当前会话、继续恢复 target |
| F02 草稿按 64 MiB 估 | 属实：tmax 4096 时实际 40 MiB（10 × 4 MiB），每 lane 多估 48 MiB；tmax > 约 6553 时低估 |
| F03 `save_ring` 半分配 | 属实，新建 checkpoint 也会触发；后果是之后持续退回冷算，不产出错误 token |
| F04 / F05 / F06 / F11 | 属实但生产路径不可达或失败照样报错，归为加固项 |
| 另：`make_room` 在 `park()` 前淘汰 | 若 park 随后失败，被淘汰的 lane 白丢 |
| §7 / §9 数字 | 全部复算一致；"日志缺 boot"不准（原始日志每行有 boot） |

生产日志（2026-12-13 起 840 个请求、11 次启动）：park 只出现在 Q4-23 验收那次（停放 5、恢复 2），之后停放字节一直为 0；776 个 prompt 短于 8K。HCX-03 的"先证明值得做"没有负载证据，HCX-04～06（marks、共享、VMM）不投入。

## 执行顺序

1. TOPK5（[窗口 30](../../tools/q4/results/q4_l1_20261213/w30/README.md)）过 A 类 HTTP 门 HX41 后上线。
2. 一个 fork 提交修 F01 + F03 + F02（切换把 target 计入过渡账、ring 先分配齐再发布、实际 ring 字节），CPU 测试 + 一次 park 回放；不算速度项。
3. 当前生产配置上重做 200K 分类时间线，判断 L 阶段是否接近退出；W2 微基准只在 indexer 仍是最大 A 类池时做。
