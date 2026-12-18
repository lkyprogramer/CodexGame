# L1 窗口 11：现有 GEMV 开关 NARROW / ILP（A 类）（v3.0.425，2026-12-13）

脚本 [q4_l1_w11.sh](../../../q4_l1_w11.sh)，二进制 bf264d5。基线 R11 = 生产 + `ASTRAL_Q4_ROUTER_FUSE=1`。生产在 22:34–22:54 UTC 停机，guard 全部 unchanged。

## 对照

两个开关都不改变每行的求和顺序：
- `ASTRAL_GEMV_NARROW=n`：launch 不足 128 个 block 时，每个 block 只放 n 行。HC dz（33 个 block）、路由、GDN 的 BF16 GEMV 都会分到更多 SM。
- `ASTRAL_GEMV_ILP=1`：BF16 / Q8_0 的一 warp 一行 kernel 一次发出 4 个跨步的读。

臂：N1 = NARROW=1，N2 = NARROW=2，I1 = ILP=1，NI = NARROW=2 + ILP=1。

## 结果 [事实]（qwen4-prof 第二遍，ms）

| | R11 | N1 | N2 | I1 | NI |
|---|---:|---:|---:|---:|---:|
| 200K plain / token | 5.908 | 5.974 | 5.947 | 5.922 | 5.931 |
| 200K verify w4 | 8.727 | 8.746 | 8.707 | 8.836 | 8.843 |
| 200K verify w8 | 11.883 | 11.941 | 11.895 | 11.888 | 11.922 |
| 8K plain / token | 5.422 | 5.476 | 5.452 | 5.408 | 5.433 |
| 8K verify w4 | 8.320 | 8.287 | 8.267 | 8.407 | 8.376 |

Rust 8K 的五个臂输出相同（`87dec0e7…`，50 轮），都与 plain 相同。

## 结论

- **NO_BENEFIT。** NARROW 让 plain 慢约 1%；ILP 在宽度 2–4 慢约 1%；N2 在 8K verify 快 0.6%，200K 持平。
- [推断] dz 的瓶颈不在 block 数，与 [普查](../ncuv2/README.md) 的判断一致：每个 kernel 的串行段和在途读不足，分到更多 SM 也解决不了。
