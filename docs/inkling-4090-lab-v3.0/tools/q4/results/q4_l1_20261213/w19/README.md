# L1 窗口 19：LM head 的 NVFP4 微基准（v3.0.427，2026-12-14）

- 运行脚本：[q4_l1_w19.sh](../../../q4_l1_w19.sh)（参数是运行目录名，4 次运行分别是 w19、w19b、w19c、w19d）。
- 微基准源码：最终版是 [l1_head_nv_bench.cu](../../../l1_head_nv_bench.cu)（w19d）；前 3 版存在各子目录：
  - [w19/l1_head_nv_bench_v1.cu](w19/l1_head_nv_bench_v1.cu)；
  - [w19b/l1_head_nv_bench_v1b.cu](w19b/l1_head_nv_bench_v1b.cu)；
  - [w19c/l1_head_nv_bench_v2.cu](w19c/l1_head_nv_bench_v2.cu)。
- kernel 源码取自 fork [efe72fc](https://github.com/lkyprogramer/inkling-4090-engine/commit/efe72fc018c609f5baa5a6e3eac4f2aadadb21ce)。
- 形状是 LM head 的 248,320 × 2048。权重是随机数据，时间与取值无关。
- 每次运行生产停机约 1 秒（01:29、01:33、01:37、01:41 UTC），guard 都是 unchanged。

## 为什么测 LM head [推断]

- 生产的 LM head 是 Q8_0：每 token 读 540 MB，t=1 用 574 µs（942 GB/s），约占 200K plain decode 的 5%。
- 改成 NVFP4 后字节减半。verify 一次要算 2–8 个 token，所以 kernel 在 t=1..8 时都必须保持在带宽上限。

## 结果 [事实]

单位 µs（括号里是 GB/s）。数据见各子目录的 MB_head_nv.jsonl。

| kernel | t=1 | t=2 | t=4 | t=8 |
|---|---:|---:|---:|---:|
| Q8_0（生产，t≥2 是 xNr4） | 573.5 | 581.8 | 595.5 | 613.0 |
| NVFP4 `gemv<3>`（现有通用 kernel） | 306.2 | — | — | — |
| v1 `nv_b{B}r{R}` 最好的 | 300.9 | 302.6 | 323.3 | 610.1（2 组 b4r4） |
| v2 x 放 shared memory，最好的 | 308.3 | 304.7 | 344.3 | 504.5（b8r4） |
| **v3 tensor core `tc_m4`** | **295.3（969）** | **295.5** | **295.2** | **295.0（970）** |

- **v1、v2 是 CUDA core。** t ≥ 4 时变成计算瓶颈：b8r4 在 t=8 时 714 µs，只有 400 GB/s。v1、v2 与 `gemv<3>` 逐位相同。
- **v3 用 tensor core：** mma.m16n8k16，f16 输入、f32 累加。
  - x 拆成 f16 hi + lo 两份，每个 16 值块做两次 mma，再用 `fmaf(d, c, acc)` 乘块尺度。
  - token j 对应 mma 的第 j 列，所以结果与 launch 宽度无关：t=1..8 与 t=8 逐位相同（bits_differ_vs_t8 = 0）。
  - 与 f32 路径相比 rel_rms 2.48e-7，max_rel 9.6e-4。只改了求和顺序和 x 的拆分精度，权重的量化另算。
  - `tc_m1` / `tc_m2`（每个 warp 1 或 2 个 16 行 tile）在 t=8 时 301–312 µs，`tc_m4` 最好。
- **草稿模型的 head（65,536 行，t=7）：** `tc_m1` 84.4 µs，`tc_m4` 90.3，Q8_0 x8r4 182.6。

## 结论 [推断]

- `tc_m4` 在 t=1..8 都约 295 µs，接近 1 TB/s 的读带宽，且与 launch 宽度无关，满足 spec == plain。
- 预期收益：
  - plain 每 token 少约 279 µs（约 −4.7%）；
  - 每轮 verify 少约 290–318 µs，草稿模型 head 少约 98 µs；
  - spec 约 −4%。
- 权重量化成 NVFP4 会改变输出，属 B 类，要过 EQ1/EQ2 质量门和多回答速度门。
- 已接入 fork，开关是 `ASTRAL_Q4_HEAD=nvfp4`（窗口 20、HX35）。
