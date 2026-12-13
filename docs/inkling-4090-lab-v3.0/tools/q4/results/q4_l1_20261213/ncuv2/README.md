# L1：v3.0.425 配置的 ncu 普查（含 IQ_DQ、PAR、ROUTER_FUSE）（2026-12-13）

脚本 [l1_ncu_v2.sh](../../../l1_ncu_v2.sh)，二进制 bf264d5。配置为生产（v3.0.425）加 `ASTRAL_Q4_ROUTER_FUSE=1`。阶段：doc_204800 的 verify_1、verify_4，doc_8192 的 verify_1。ncu 参数同 [v3.0.424 普查](../ncuv/README.md)。生产在 22:29–22:32 UTC 停机，guard unchanged。逐 kernel 数据见 [N_by_kernel.json](N_by_kernel.json)。

## 200K verify_4 按类 [事实]

| 类 | v3.0.424（ms / GB） | 现在（ms / GB） | TB/s | 超出下限（955 GB/s） |
|---|---|---|---:|---:|
| 稠密 Q8 | 2.98 / 2.16 | 2.99 / 2.17 | 0.73 | 0.72 |
| 专家 IQ | 2.34 / 1.30 | 1.85 / 1.12 | 0.60 | 0.68 |
| HC | 2.10 / 0.78 | 1.83 / 0.72 | 0.39 | 1.08 |
| 注意力 / 索引 | 1.08 / 0.32 | 1.06 / 0.31 | 0.30 | 0.73 |
| MoE 小 kernel | 0.48 | 0.57（含 router_fused 0.34） | — | 0.57 |
| GDN | 0.47 | 0.47 | — | 0.39 |
| kernel 数 / 合计 | 1,009 / 9.45 ms | 935 / 8.92 ms | | |

- v3.0.424 把 HC 的 dz GEMV 归在"其他"，所以两列 HC 不完全可比。

## 主要 kernel（200K verify_4）[事实]

- **HC：**
  - mix `hc_mix_s4r256` (256, 4) 每次 11.2 µs，0.39 TB/s；
  - dz `gemv_bf16` (33, 4) 每次 8.9 µs，0.50 TB/s：264 行 × 8192 只排了 33 个 block；
  - inject 每次 2.6 µs。
- **稠密：**
  - `x4r4` (384) 每次 36 µs，0.80 TB/s；
  - `x4` (256) 每次 9.0 µs，0.57 TB/s；
  - shared gate_up (129, 4) 每次 6.0 µs，0.38 TB/s。
- **专家：** `iq3_s_dq` (64, 32) 每次 27.8 µs，0.68 TB/s；(128, 32) 每次 17.8 µs，0.56 TB/s。
- **路由：** `router_fused_r8` 每次 8.5 µs，原先三个 kernel 合计约 10 µs。其中 GEMV 约 3.5 µs，其余是最后一个 block 的 top-k 串行链。
- **注意力：** `attn_sparse8` 28.7 µs（0.15 TB/s），`idx_topk_merge` 16.8 µs，`idx_score_rt` 36.3 µs。

## 判断 [推断]

- 超出量最大的是 HC（1.08 ms）。其中 dz 的 block 太少，mix 是每 token 的串行归约。
- 其次是稠密 Q8 和注意力 / 索引，各约 0.7 ms。专家 int8 之后还超出 0.68 ms。
- 下一步先试不改代码的现有开关（窗口 11：`ASTRAL_GEMV_NARROW`、`ASTRAL_GEMV_ILP`，都逐位一致），再决定 dz 是否重写成每 block 一行加深预取。
