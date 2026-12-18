# L1：部署配置的 ncu 普查（v3.0.424，2026-12-13）

脚本 [l1_ncu_verify.sh](../../../l1_ncu_verify.sh)。二进制 c5e0b31，配置与生产相同（E + IQ_MRX + TOPK_SEG + DRAFT_ATTN2 + DRAFT_VOCAB 64K）。每个阶段跑一次 ncu：
- 参数：`--clock-control none --cache-control none`，只采一趟就能拿到的指标；
- 阶段：propose 和 verify_1/2/4/8，文档为 doc_204800 和 doc_8192；
- 生产在 18:53–19:01 UTC 停机，guard 全部 unchanged。

逐 kernel 数据见 [N_by_kernel.json](N_by_kernel.json)。宽度 1 走 decode 路径，read_ahead 被 ncu 串行化，所以它的字节重复计数。

## 按类（200K，ms / GB）[事实]

| 类 | w1 | w2 | w4 | w8 | w4 超出下限（955 GB/s） |
|---|---|---|---|---|---:|
| 专家 IQ（mrx） | 0.80 / 0.41 | 1.45 / 0.78 | 2.34 / 1.30 | 3.73 / 1.96 | 0.98 |
| 稠密 Q8 | 2.59 / 2.08 | 2.78 / 2.15 | 2.98 / 2.16 | 3.71 / 2.16 | 0.72 |
| HC（BF16 + mix） | 1.70 / 0.74 | 1.81 / 0.76 | 2.10 / 0.78 | 2.86 / 0.80 | **1.28** |
| 注意力 / 索引 | 0.85 / 0.29 | 0.91 / 0.31 | 1.08 / 0.32 | 1.39 / 0.33 | 0.74 |
| GDN | 0.40 | 0.42 | 0.47 | 0.56 | 0.39 |
| MoE 小 kernel | 0.46 | 0.47 | 0.48 | 0.49 | 0.48 |
| 合计 | — | 7.86 / 4.08 | 9.45 / 4.64 | 12.75 / 5.33 | 4.6 |

与 L0（v3.0.420）相比，宽度 8 的专家从 4.84 降到 3.73 ms（MRX），索引的 top-k 从 0.61 降到 0.27 ms（SEG）。

## 200K w4 的主要 kernel [事实]

- **HC：**
  - `hc_mix_s4r256` 每次 11.2 µs（w1 为 7.2），81 次；
  - dz `gemv_bf16`（33 个 block）每次 9.0 µs（w1 为 8.2），80 次；
  - `hc_inject_rms`（4 个 block）每次 2.6 µs，78 次。
- **稠密：**
  - `gemv_q8_0_x4`（2048 行：GDN out、shared down、QSA wo）每次 8.9 µs，0.58 TB/s，81 次；
  - shared gate_up（129 个 block）每次 6.0 µs，0.39 TB/s；
  - `x4r4` 大矩阵 0.70–0.93 TB/s。
- **注意力：**
  - `attn_sparse8` 每次 28.8 µs，只用 4.4 MB；
  - `idx_topk_merge` 16.9 µs，`idx_topk_seg` 9.6 µs；
  - `idx_score_rt` 0.75 TB/s。
- **propose：** 每次 0.99 ms。
  - 草稿 8 行 Q8 GEMV 合计约 0.49 ms，0.54 TB/s；
  - LM 头 0.17 ms，0.87 TB/s；
  - 草稿注意力 5 层 0.16 ms。

## 判断

- [事实] 每个 verify 约 1,009 个 kernel。sm_89 上 `PDL_WAIT` 编译为空（griddepcontrol 要 sm_90），kernel 之间严格串行，每个边界都要付启动和收尾的代价。
- [推断] 剩下的超出量大部分是这种逐 kernel 的固定开销，以及 HC mix 每个 token 的串行归约。下一步按 A 类改：
  1. 同一层内相互独立的工作并行（`ASTRAL_Q4_PAR`，窗口 6）；
  2. HC 的 dz 与 mix 合成一个 launch，mix 的权重在 dz 计算时预取，归约交错进行（微基准在窗口 6）。
