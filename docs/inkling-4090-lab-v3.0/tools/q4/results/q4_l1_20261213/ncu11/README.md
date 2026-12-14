# ncu11：200K prefill 末段的 indexer 三个核（2026-12-14）

- 脚本 [q4_l4_ncu11.sh](../../../q4_l4_ncu11.sh)；二进制 fork [d2d7782](https://github.com/lkyprogramer/inkling-4090-engine/commit/d2d77827f77f5fefe9da5867821abd471ac082b2)（sha256 前 16 位 257a2561ad6b7762）。
- 两个臂：T4 = 生产配置 + TOPK4；T3 = 生产配置（topk3）。均为 doc_204800 的 plain prefill，只抓最后几个 query group 的 launch（位置约 206000，score 网格 808 × 2 全部活跃）。
- `--clock-control none --cache-control none`，SM 时钟 2.42 GHz；driver guard 前后都为 0；生产 09:56–10:00 停机后已恢复。
- 文件：[STATUS.txt](STATUS.txt)、[raw_T4.csv](raw_T4.csv)、[raw_T3.csv](raw_T3.csv)、details（gzip）、SASS 热点前 16 条 [sass_top_T4.txt](sass_top_T4.txt)、[sass_top_T3.txt](sass_top_T3.txt)。

## 结果 [事实]

| 核 | 时长 | 关键指标 |
|---|---|---|
| `astral_q4_idx_score_mma` | 61.5 µs | 128 寄存器、34.8 KB shared，每 SM 2 block（achieved occupancy 15.7%）；L2 吞吐 61%，命中 98%；SM 吞吐 32.7%，tensor pipe active 21.9%；最热 SASS 是紧跟 LDG 的 `F2FP.F16.F32.PACK_AB`（等 F32 输入到达） |
| `astral_q4_idx_topk3` | 43.1 µs | occupancy 66.6%，L2 30%；热点是 `ISETP`（score_key）和直方图比较 |
| `astral_q4_idx_topk4` | 26.4 µs | L2 23%，SM 45%；热点是 `__match_any_sync` 之后的 `LOP3`（short scoreboard 等 MATCH） |

## 解读 [推断]

- score 核每个 launch 执行约 165 万条 m16n8k16（1616 block × 1024），6.78 GFLOP / 61.5 µs ≈ 110 TFLOPS。4090 的 f16 输入、f32 累加张量峰值（白皮书 165 TFLOPS @2.52 GHz）在 2.42 GHz 约 158 TFLOPS，score 核已在其约 70%（与 ncu7 的 HMMA 约 60% 一致；本次 ncu 的 tensor pipe 21.9% 口径与此不一致，待微基准确认）。
- 200K 一次 prefill 的 score 计算量约 53.7 TFLOP（10 个 QSA 层 × N²/8 对 × 1024 FLOP），现约 0.49 s，峰值下限约 0.34 s：改 score 核最多省约 0.15 s。
- 每个 block 读 query 128 KB、key 32 KB；F32 → half 一次性打包（GPT 方案 W2）能把字节减半、去掉 F2FP，但上限受上一条约束。
- topk4 已比 topk3 快 39%；余下时间在 `__match_any` 的直方图更新上，下一步是 topk5（抽样确定候选区间，省一遍整行读）。
