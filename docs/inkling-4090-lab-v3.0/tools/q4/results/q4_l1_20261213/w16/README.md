# L1 窗口 16：HC 走 tensor core 的微基准（B 类）（v3.0.426，2026-12-14）

- 微基准：[l1_hc_mma_bench.cu](../../../l1_hc_mma_bench.cu)。编译时引用 fork aa15285 的 kernels-src。
- 运行脚本：[q4_l1_w16.sh](../../../q4_l1_w16.sh)。
- 测法：80 个 HC 步轮流用 40 组权重（超出 L2），放在一个 CUDA graph 里。
- 生产在 00:44 UTC 停机约 1 分钟，guard unchanged。

## 做法

- **dz_mma：**
  - split-K，17 个 m-tile × 8 段。
  - 每个 block 先把自己那段 x 拆成 bf16 hi + lo，按 fragment 顺序放进 shared memory。
  - 每个 warp 的 16 个权重读同时在途。
  - warp 内的部分和按 warp 顺序相加；各段由最后到达的 block 按段序相加，结果确定。
- **mix_mma：**
  - 128 个 m-tile，每个 warp 负责一条流的 256 个 lowrank 值。
  - SiLU 表同样拆成 hi + lo；最后按原 kernel 的 k 顺序合成。
- 两者都是一个 token 占 mma 的一列，所以某个 token 的结果与同一 launch 里的其它 token 无关。

## 结果 [事实]（[MB_hc_mma.jsonl](MB_hc_mma.jsonl)，每个 HC 步 µs）

| t | 部署（dz + mix） | dz_mma + mix | dz + mix_mma | 两者都用 mma |
|---|---:|---:|---:|---:|
| 1 | 13.62 | 16.42 | 15.31 | 18.10 |
| 2 | 14.42 | 17.34 | 15.32 | 18.23 |
| 4 | 17.16 | 20.01 | 15.59 | 18.41 |
| 8 | 25.20 | 24.64 | 19.27 | 18.62 |

- **误差：** 相对误差 dz 约 2–3e-6，mix 输出约 1.3e-7。
- **launch 不变：** t = 1 的结果与 t = 8 时 token 0 的结果逐位相同。
- **计数器：** 全部归零。

## 判断 [推断]

- 在 t ≤ 2 时 mma 版更慢。
  - dz_mma 多了最后一个 block 的串行归约（fence、原子操作、读 8 份部分和），每个 block 还要整段转换 x。
  - 部署的 kernel 在生产里有 L2 预读：plain 的 HC 步实测约 9.7 µs，已接近 DRAM 下限。
- mma 的收益只在 t ≥ 4，主要来自 mix。要保持 spec == plain，所有宽度都得用同一 kernel，t = 1 就会变慢，所以现在不集成。
- 先试零数值改动的办法：t ≥ 4 时只预读 HC 的权重（窗口 17）。
