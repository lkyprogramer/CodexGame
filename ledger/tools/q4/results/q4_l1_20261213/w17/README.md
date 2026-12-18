# L1 窗口 17：宽 verify 只预读 HC 权重（`ASTRAL_Q4_AHEAD_VHC`）（v3.0.427，2026-12-14）

- 运行脚本：[q4_l1_w17.sh](../../../q4_l1_w17.sh)。
- fork：[efe72fc](https://github.com/lkyprogramer/inkling-4090-engine/commit/efe72fc018c609f5baa5a6e3eac4f2aadadb21ce)。
- 各臂配置：
  - H0 = 生产（v3.0.426）；
  - H8 / H16 / H32 = H0 再加 `ASTRAL_Q4_AHEAD_VHC=8/16/32`。宽度 > 3 的 verify launch 只把接下来子层的 HC dz 和 up 预读进 L2。
- 生产在 00:48–01:18 UTC 停机，guard 全部 unchanged。

## 结果 [事实]

每个 launch 的 ms，两种运行顺序取平均；verify 取第二轮。

| 200K | H0 | H8 | H16 | H32 |
|---|---:|---:|---:|---:|
| verify_4 | 8.66 | 8.72 | 8.80 | 9.01 |
| verify_5 | 9.60 | 9.73 | 9.75 | 9.93 |
| verify_6 | 10.25 | 10.43 | 10.45 | 10.54 |
| verify_8 | 11.82 | 11.98 | 12.02 | 12.00 |

| 8K | H0 | H8 | H16 | H32 |
|---|---:|---:|---:|---:|
| verify_4 | 8.25 | 8.31 | 8.35 | 8.52 |
| verify_6 | 9.84 | 9.94 | 9.99 | 10.04 |
| verify_8 | 11.37 | 11.48 | 11.57 | 11.48 |

- **宽度 2–3：** 各臂一样，这两种宽度仍走完整预读。
- **spec 256 token（第二轮）：**
  - 200K：H0 788.3 ms，H8 793.4，H16 795.9，H32 798.1；
  - 8K：H0 1056.8，H8 1057.6，H32 1064.0；
  - 中文 8K（只有一轮）：各臂 1176–1178。
- **输出：** 每个文档里所有臂的 plain 与 spec token 都相同，每轮接受数也相同。

## 判断 [推断]

- 宽 verify 时主 stream 已把 DRAM 带宽用满，旁路预读只是在抢带宽，即使只读 HC 权重也一样。
- 窗口 13 里宽 verify 的 HC mix 10.1 µs、dz 8.1 µs，慢在 kernel 本身，不在等 DRAM。
- 不采用。`AHEAD_VHC` 保留为默认关的开关。
