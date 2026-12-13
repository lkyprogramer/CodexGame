# L1 窗口 6–7：层内并行（ASTRAL_Q4_PAR）与 HC 融合微基准（v3.0.424，2026-12-13）

脚本 [q4_l1_w6.sh](../../../q4_l1_w6.sh)、[q4_l1_w7.sh](../../../q4_l1_w7.sh)，微基准 [l1_hc_fused_bench.cu](../../../l1_hc_fused_bench.cu)（v2；v1 是同一文件的早先版本，结果在 [MB_hc_fused_v1.jsonl](MB_hc_fused_v1.jsonl)）。fork [74b45fe](https://github.com/lkyprogramer/inkling-4090-engine/commit/74b45fe7172428722755acbc9707a74c2b02865a)。生产在 19:10–19:30、19:41 UTC 停机，guard 全部 unchanged。

## 改动

`ASTRAL_Q4_PAR=1` 只作用于 8 个 token 以内的 launch（decode 和 verify）。同一层内互不依赖的工作放到第二条 stream，用 event 分叉和汇合（graph 捕获时成为并行分支）：
- MoE 的 shared expert（gate_up、SwiGLU、down），与 router 和路由专家并行；
- GDN 的 `wab`，与 `wqkvz` 并行；
- QSA 的 `attn_prep`，与索引链并行。

kernel 和输入都不变，写入互不重叠的缓冲，所以逐位一致。

## 结果 [事实]

C6 = 部署配置（v3.0.423），P6 = C6 + PAR，每组跑 C6 P6、P6 C6 两遍。16 次 qwen4-spec 全部与 plain 相同，四篇文档的输出哈希与窗口 4 一致（200K `37bc5fb2…`、8K `bcf14cbc…`、中文 `3de6a58e…`、Rust `87dec0e7…`）。

| | C6 | P6 | 变化 |
|---|---:|---:|---:|
| 200K spec 256 token ms（第二遍） | 829.2 | 804.1 / 804.9 | −3.0% |
| 8K spec ms | 1196.9 | 1157.4 / 1158.5 | −3.3% |
| 中文 8K spec ms | 1236.6 | 1196.3 / 1197.1 | −3.2% |
| Rust 8K spec ms | 597.4 | 581.8 / 582.3 | −2.6% |
| 200K plain ms/token | 5.453 | 5.287 / 5.289 | −3.0% |

qwen4-prof 的 verify 每次 ms（200K，两遍平均）：

| 宽度 | 1 | 2 | 4 | 8 |
|---|---:|---:|---:|---:|
| C6 → P6 | 6.05 → 5.87 | 7.77 → 7.48 | 9.37 → 9.09 | 12.88 → 12.56 |

## HC 微基准（A 类，全部逐位一致）[事实]

80 次 HC 步，权重超出 L2，单位为每步 µs：

| t | 部署的两个 kernel | dz_deep + mix_ilp | 融合 v1 | 融合 v2 |
|---|---:|---:|---:|---:|
| 1 | 14.14 | 12.62 | 14.64 | 13.34 |
| 2 | 14.44 | 15.69（mix_ilp 单换 14.51） | 16.42 | 15.38 |
| 4 | 17.19 | 20.29（mix_ilp 单换 16.73） | 19.17 | 20.51 |
| 8 | 25.74 | 33.84（mix_ilp 单换 24.93） | 32.81 | 71.28 |

各变体的做法：
- **dz_deep：** 每个 lane 同时有 16 个权重读在途，只在 t = 1 时更快。t ≥ 2 时每个 warp 为每个 token 重读 x，反而更慢。
- **mix_ilp：** 每个 warp 的 4 × T 个点积一起归约，t ≥ 4 时只省 0.5–0.8 µs。
- **融合：** 一次 launch，mix 先预取权重，再等 dz 发布。v1 每个 dz warp 在途的读太少；v2 在 t = 8 时寄存器溢出。都不如分开的两个 kernel。

## 结论

- PAR 进 HTTP 门 HX30 并上线（[结果](../hx30/README.md)）。
- [推断] HC 每步的成本主要是两个 kernel 各自的固定开销和尾部，权重读取不是主因。逐位一致的改写最多能在 t = 1 时省约 1.5 µs/步（80 步约 0.12 ms/token），收益小，降到后面再做。
