# L4 窗口 55：v3.0.445 部署配置的 decode / verify kernel 时间线（v3.0.446，2026-12-15）

- 脚本 [q4_l4_w55.sh](../../../q4_l4_w55.sh)，方法同[窗口 51](../w51/README.md)。环境取自部署后的 run.sh（DENSE_TC_MIN、HC_MIX_TC、BF16_TC_MIN 都为 2），二进制 fork [4fdf4bf](https://github.com/lkyprogramer/inkling-4090-engine/commit/4fdf4bf09efcdef0a29370d95a1e8812d3e603d6)。生产停机，guard 每次运行前后为 0（[STATUS](STATUS.txt)）。

## 宽度 8 / 200K 每步 [事实]（µs；括号内为窗口 51）

| 类 | verify_8 |
|---|---:|
| 专家与 MoE 小 kernel | 3,286 (3,227) |
| 稠密 6 位 mma | 2,280 (2,490) |
| HC（mix_tc 676 + dz bf16_mma 658 + inject 154） | 1,488 (2,291) |
| 注意力 / 索引 | 1,228 (1,218) |
| GDN | 697 (587) |
| LM head | 301 (300) |
| 状态复制 | 265 (264) |
| busy | 8,951 (9,884) |

- GDN 多出的约 0.1 ms 来自 `astral_gemv_bf16` (8,8,1)：每次 6.4 µs，窗口 51 为 2.5 µs [待验证：可能与前后张量核 kernel 的 L2 竞争有关]。
- 同形状下，张量核 GEMV 比 1 token 的 GEMV 慢，且宽度 4 与 8 耗时相同：

| 矩阵 | 张量核 | 1 token GEMV |
|---|---:|---:|
| 12288 行 | 27.5 µs | 16.6 µs |
| 2048 行 | 10.1–10.8 µs | 4.9 µs |
| 1040 行 | 8.0 µs | 3.5 µs |
| HC dz | 7.3–8.2 µs | 6.0 µs |

## 读数 [推断]

- 专家现在是最大的一类（3.3 ms）。按窗口 38–41，专家 GEMV 已接近带宽，宽度 8 的专家耗时主要随不同专家数增长。
- 稠密张量核 GEMV 离字节下限还有约 0.5–1 ms。窗口 56–57 的两种改法都没有收益，见各自 README。
