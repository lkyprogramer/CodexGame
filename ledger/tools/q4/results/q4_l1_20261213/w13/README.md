# L1 窗口 13：decode 与 verify 的真实 kernel 时间线（nsys）（v3.0.426，2026-12-13）

- 脚本：[q4_l1_w13.sh](../../../q4_l1_w13.sh)。
- 分析：[l1_nsys_steps.py](../../../l1_nsys_steps.py)。在 LM head 处切步，去掉前两步，算出每步的 span、kernel 区间并集（busy）、各 stream 时间和逐 kernel 表。
- 二进制：fork 36cd8ea，配置 X2 = 生产 + `ROUTER_FUSE=2`。
- 采集：`nsys --cuda-graph-trace=node --capture-range=cudaProfilerApi`，只覆盖一个 qwen4-prof 阶段。
- 生产在 23:28–23:35 UTC 停机。第一次运行因 `--verify 4` 低于草稿块长 8 而报错，改成 `--verify 4,8` 后重跑。guard 全部 unchanged。

ncu 普查把每个 kernel 串行重放，看不到 L2 预读和双 stream 的重叠；这里看到的才是服务实际运行的时间线。节点级追踪每个节点约多花 1 µs（plain 7.11 对 5.89 ms/token），所以 idle 偏大，kernel 时长基本可信。

## 结果 [事实]

| 每步 µs | 200K plain | 200K verify_4 | 8K plain | 8K verify_4 |
|---|---:|---:|---:|---:|
| span（第一个 kernel 到 LM head 结束） | 6981 | 7828 | 6548 | 7401 |
| busy（kernel 区间并集） | 5238 | 7720 | 4750 | 7294 |
| 主 stream busy | 3268 | 4545 | 3173 | 4516 |
| L2 预读 stream | 2 条，共 4.7 ms | 无 | 2 条，共 4.3 ms | 无 |

同一个 kernel 在 plain（有预读）和 verify_4（`AHEAD_V=0`，无预读）下的真实时长（200K，µs）：

| kernel | plain t=1 | verify t=4 | ncu 串行（v2 普查，t=1 / t=4） |
|---|---:|---:|---:|
| HC mix `s4r256` | 3.68 | 10.12 | 7.2 / 11.2 |
| HC dz `gemv_bf16` (33) | 6.04 | 8.10 | 8.2 / 8.9 |
| 稠密 `q8_0` (256) / `x4` | 4.78 | 8.26 | 7.4 / 9.0 |
| 路由 `router_fused_x8` | 6.09 | 7.62 | 8.2 / 8.5 |
| LM head | 575 | 590 | — |

verify_4 每步的大头（200K，µs/步）：
- GDN 的 wqkvz `x4r4` (384)：1042（第二条 stream）；
- HC mix：820；专家合计约 1830；稠密 `x4`：669；HC dz：648；LM head：590；
- 注意力 / 索引：约 830（score 341、sparse8 260、merge 147、seg 83）。

verify_4 的 busy 占 span 的 98.6%，所以每步时间就是这些 kernel 时间之和，两条 stream 只有约 0.7 ms 重叠。

## 判断 [推断]

- plain 里 HC 和稠密小 GEMV 快 1.3–2.7 倍，原因是 L2 预读：它们读权重时数据已经在 L2。verify 的权重流相同（每个 token 读一次），只是没有预读。
- 下一步先零代码重测 `AHEAD_V`（窗口 14）。v3.0.268 和 v3.0.409 测过无收益，但之后 kernel 和 stream 结构都变了。
- 如果预读仍然无效，HC 在 t ≥ 2 时要换成 tensor core 路径（A′ 或 B 类）。HC 每步约 1.6 ms，按带宽下限约 0.8 ms。
