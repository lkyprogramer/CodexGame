# L1 窗口 2a：专家 IQ kernel 多行化（A 类）与索引分段 top-k（v3.0.421，2026-12-13）

fork [8265c13](https://github.com/lkyprogramer/inkling-4090-engine/commit/8265c13dcfa6408fd910c651eeadda4bd651031b) / [7d1d1db](https://github.com/lkyprogramer/inkling-4090-engine/commit/7d1d1db63d84031780bcc3523ea1061b1df18318)（`ASTRAL_Q4_IQ_MRX`）、[7026851](https://github.com/lkyprogramer/inkling-4090-engine/commit/702685199a8ea3de98cebacedb51771dac04702c)（`ASTRAL_Q4_HC_MIX_MT`）；脚本 [q4_l1_w2a.sh](../../../q4_l1_w2a.sh)。生产在 15:04–15:25 UTC 停机，之后每个短窗口前后都停启；guard 全部为 unchanged。

## 改了什么

- `astral_gemv_<iq>_mrx{0,1,2}`：每个 warp 算 2 行（≤16 个 slot）或 4 行（更多 slot），同一 slot 的 x 在寄存器里给这几行复用，寄存器上限 64/85（`__launch_bounds__(256,4|3)`）。每个输出的 lane 划分、求和顺序和 xor 归约与 `astral_gemv_<iq>` 相同，所以逐位一致。decode（`launch_ids`，1–64 slot）和 verify（`launch_ids_grouped`）都走它。
- `astral_q4_hc_mix_s4r256_mt`：2–8 个 token 共用一次 up 读取，逐位一致；已过 selftest，模型内未测（微基准收益小，见下）。

## 结果 [事实]

selftest：7d1d1db 为 709/709（mrx 72 例），7026851 为 714/714。A = 部署配置 E，B = E + `ASTRAL_Q4_IQ_MRX=1`，C = B + `ASTRAL_Q4_TOPK_SEG=1`；每个配置跑 ABC、CBA 两遍。12 次 qwen4-spec 的 plain 与 spec 输出 token 完全相同（sha256 前缀 200K `37bc5fb2…`、8K `bcf14cbc…`），轮数不变（84、143）。

| | A | B | C |
|---|---|---|---|
| 200K plain ms/token | 5.85 / 6.03 | 5.68 / 5.68 | **5.48 / 5.48** |
| 200K spec 256 token ms | 943 / 976 | 895 / 896 | **872 / 873** |
| 8K plain ms/token | 5.08 / 5.19 | **4.93 / 4.93** | 4.98 / 4.98 |
| 8K spec 256 token ms | 1311 / 1341 | **1266 / 1266** | 1273 / 1274 |

每组第一个 A 是该文档的第一次运行，偏慢；比较时用第二遍（A 在最后）。qwen4-prof（不挂 profiler，第二遍预热）verify 每次 ms：

| 宽度 | 1 | 2 | 4 | 8 |
|---|---|---|---|---|
| 200K A → B → C | 6.41 → 6.27 → 6.04 | 8.24 → 8.02 → 7.76 | 10.27 → 9.70 → 9.37 | 14.59 → 13.25 → 12.88 |
| 8K A → B → C | 5.65 → 5.50 → 5.56 | 7.47 → 7.25 → 7.30 | 9.39 → 8.80 → 8.84 | 13.58 → 12.23 → 12.27 |

微基准（IQ3_S、Qwen4 形状、40 层，[MB_iq.jsonl](MB_iq.jsonl)）：8/16/32/64 slot 由 0.92/1.46/2.57/4.67 ms 降到 0.69/1.27/1.97/3.44 ms。旧 kernel 的瓶颈：宽 verify 时 L1 吞吐 92%（每行每 slot 各读一次 x，64 B 间隔的 float4 读每条指令 16 个 wavefront）；新 kernel 转为指令发射受限（解码约 4 条指令/权重）。

## 其它测量 [事实]

- HC（[MB_hc.jsonl](MB_hc.jsonl)，40 组权重越过 L2）：dz 1/2/4/8 token 为 7.3/7.3/7.5/11.1 µs，现有 shared x2/x4/x8 kernel 只有 33 个 block，更慢（14–62 µs）；mix 为 6.5/7.1/9.7/14.3 µs，mix_mt 在 8 token 时只到 12.6–13.9 µs。HC 的缺口不在重复读权重，而在每 token 的串行归约和 SiLU 表；MIX_MT 暂不进候选。
- 稠密 Q8（[MB_q8.jsonl](MB_q8.jsonl)）：部署的选择在 t≤4 基本最优；9856×2048 在 4 token 时 x4r1 比 x4r4 快 17%（30.1 → 25.1 µs），t=2 时 x2r1 快约 5%。8 token 时所有行数、block 组合都在 467–717 GB/s，瓶颈不是网格形状。
- 草稿 propose（[N_propose_by_kernel.json](N_propose_by_kernel.json)，ncu）：每次 1.56 ms，其中 LM 头 600 µs（已接近带宽下限）、草稿注意力 `astral_q4d_attn` 5 层共 300 µs（每层 60 µs，每个 (行, 头) 一个 block，各自读整窗 K/V）、8 行 Q8 GEMV 438 µs（下限约 200 µs）、小 kernel 约 220 µs。草稿改动只影响接受率，不影响输出。

## 结论

- 部署候选：E + `IQ_MRX` + `TOPK_SEG`（逐位一致；200K spec −7.5%、plain −6.4%；8K spec −2.9%）。`TOPK_SEG` 在 8K 慢约 0.6%，下一步改为按上下文长度启用。上生产前还要过 HTTP 门。
- 下一步按收益排序：草稿 propose（注意力重写约 −0.26 ms/轮，8 行 GEMV 与小 kernel 约 −0.3 ms/轮，LM 头近似另议）→ 专家 int8 激活（B 类，需质量门）→ HC。
