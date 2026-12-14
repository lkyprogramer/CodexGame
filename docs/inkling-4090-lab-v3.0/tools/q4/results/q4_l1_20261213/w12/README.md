# L1 窗口 12：路由 top-k 改用 warp 归约（A 类）与 ncu 深度剖析（v3.0.426，2026-12-13）

脚本 [q4_l1_w12.sh](../../../q4_l1_w12.sh)，fork [36cd8ea](https://github.com/lkyprogramer/inkling-4090-engine/commit/36cd8eaecce887a1114db9003f743f7a70700c58)。对照臂：
- X1 = 生产 + `ASTRAL_Q4_ROUTER_FUSE=1`（窗口 10）；
- X2 = 生产 + `ASTRAL_Q4_ROUTER_FUSE=2`。

生产在 23:05–23:24 UTC 停机，guard 全部 unchanged。

## 改动

`=2` 时，融合路由的最后一个 block 每轮只做两次 `redux.sync`，取代原来的 5 轮 (值, 下标) shuffle：
1. 对保序键取最大；
2. 在持有最大值的元素里取最小下标。

-0 和 +0 用同一个键；NaN 永远不会被选中。ids 和权重与原来逐位相同。

## 结果 [事实]

- **selftest 760/760。** 路由 18/18，包括后半行重复前半行（logits 相等）的 6 例，见 [S_selftest_router.txt](S_selftest_router.txt)。
- **qwen4-prof**（第二遍，ms）：
  - 200K：plain 5.904 → 5.888，w4 8.732 → 8.641，w8 11.899 → 11.800；
  - 8K：plain 5.423 → 5.409，w4 8.303 → 8.240。
- **qwen4-spec**：200K 与 Rust 8K 两臂的 token 和轮次相同（200K 86 轮，Rust 50 轮），都等于 plain。

结论：X2 比 X1 再快约 0.3–1%。与路由三合一一起，下一次 A 类门时上线。

## ncu 深度剖析（X2，200K verify_4）[事实]

数据见 [D_kernels.json](D_kernels.json)：每个 kernel 和 launch 形状各采 2 次，含 WarpStateStats 等 section。kernel 是逐个串行重放的，时长偏长，只用来看 stall 结构。

| kernel | 每 scheduler 活跃 warp | issue 活跃 | 主要 stall（每条指令的周期） |
|---|---:|---:|---|
| HC dz `gemv_bf16` (33, 4) | 2.0 | 11% | long scoreboard 15.4 |
| HC mix (256, 4) | 7.2 | 38% | long scoreboard 4.8、short scoreboard 3.3、lg/mio throttle 4.2 |
| 稠密 `q8_0_x4` (256) | 4.0 | 27% | long scoreboard 10.6 |
| 路由 `router_fused_x8` | 2.0 | 10% | long scoreboard 11、membar 1.5、barrier 1.6 |
| 专家 `iq3_s_dq` | 6.9–7.1 | 66–68% | not selected / math throttle：已是指令发射受限 |
| `idx_topk_merge` (4 block) | 8.0 | 33% | short scoreboard 9.1、barrier 4.6 |

[推断] 小 GEMV（dz、稠密 x4、路由）的问题是在途读太少：每个 scheduler 只有 2–4 个 warp，又基本都在等全局读。专家 kernel 已经卡在指令发射上。
