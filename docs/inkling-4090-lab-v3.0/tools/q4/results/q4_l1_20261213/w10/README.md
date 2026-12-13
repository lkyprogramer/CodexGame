# L1 窗口 10：路由三合一（ASTRAL_Q4_ROUTER_FUSE，A 类）（v3.0.425，2026-12-13）

脚本 [q4_l1_w10.sh](../../../q4_l1_w10.sh)。fork [bf264d5](https://github.com/lkyprogramer/inkling-4090-engine/commit/bf264d54fd1dd093d1ab9c067dec8a2032848aca)（sha256 23e4135b…）。B10 = 生产（v3.0.425，含 IQ_DQ），R10 = B10 + `ASTRAL_Q4_ROUTER_FUSE=1`。生产在 22:08–22:29 UTC 停机，guard 全部 unchanged。

## 改动

8 个 token 以内，MoE 的三个 launch 合成一个 `astral_q4_router_fused_r{4,8,16}`：路由 GEMV（BF16）、路由 top-k、IQ_DQ 的 `quantize(inp)`。
- 每个 block 用 `astral_gemv_bf16` 的 fmaf 链和 shuffle 求和算 8 个 logit，同时量化它分到的 32 值组。
- 最后到达的 block 按 token 跑 `astral_q4_router_r<J>`，经 L2 读 logit。到达顺序由设备计数器判定，该 block 结束前把计数器清零。
- 只在 `Gemv::bf16_warp_rows` 判定路由 GEMV 走"一 warp 一行"kernel 时启用，所以结果与分开的 kernel 逐位相同。

## 结果 [事实]

- **selftest**（[摘录](S_selftest_router.txt)）：754 / 754 PASS。12 项 router_fused 覆盖 128 / 256 专家、1–8 token：logit、ids、权重、int8 值和 scale 全部逐位相同，两次 launch 后计数器回到 0。
  - 摘录里的 µs 数不能当速度看：融合一侧在两次 launch 之间做了 host 同步和拷贝。
- **P：** 16 次 qwen4-spec 全部与 plain 相同。B10 与 R10 的 token 哈希、轮数都相同。

| 文档 | B10（第二遍） | R10（两遍） |
|---|---:|---:|
| 200K spec ms / 每轮 verify | 806.4 / 8.005 | 803.1、804.2 / 7.97 |
| 8K | 1106.4 / 6.493 | 1102.9、1101.3 / 6.465 |
| 中文 8K | 1236.0 / 6.370 | 1230.8、1233.4 / 6.345 |
| Rust 8K | 546.3 / 9.513 | 545.0、544.3 / 9.478 |

- **V：** 200K w4 8.776 → 8.713 ms，w8 11.95 → 11.85；plain 5.926 → 5.898 ms/token。8K plain 5.434 → 5.413。

## 判断

- [事实] 每层省掉两个 launch，共 80 个，每轮 verify 只快约 0.4%（30–60 µs）。
- [推断] graph 里每个 kernel 边界的固定代价不到 1 µs，比 v3.0.424 估的小。超出下限的主体在 kernel 内部：小 GEMV 在途字节不够、串行归约链。
- 决定：先不单独过 HTTP 门，与下一个 A 类改动一起上。
