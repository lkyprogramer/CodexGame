# Q4-21 ncu2：h12b + v3.0.300 – 303 六项后的瓶颈表

来源与方法同 [ncu1](../ncu1/summary.md)：nsys 统计 32,768 prefill 全程各核耗时（[kern_cuda_gpu_kern_sum.csv](kern_cuda_gpu_kern_sum.csv)），ncu `--set full` 采第二个 4096 token launch 的 160 个核（[raw.csv](raw.csv)）。二进制 `astral-q4-4d67f173`（fork `4d67f17`），env = h12b + IQ_RAW + S8_SC + GDN_R8V + ATTN_KV1 + HC_MIX2 + HC_LAZY。prefill 3,183 ms（ncu1 3,554 ms），GPU 核合计 3,105 ms。数值均为 [事实]。

| 核 | 占比 | 相对 ncu1 | ncu 要点 |
|---|---|---|---|
| gemm_q8_0_s8_lc（dense int8） | 19.4% | 627 → 603 ms | 占用率 32%（寄存器与 smem 各限 2 block）；barrier 2.25 / mio 1.60 / long scoreboard 1.30；L2 请求 1.0 / 4 sector |
| gemm_iq3_s_s8_t128r（MoE） | 16.1% | 568 → 500 ms | 每调度器 2 warp（smem 限 2 block × 4 warp），每 2.6 周期发一条，主要停在 per-32 scale 尾部的固定延迟依赖上 → v3.0.304 改成 8 warp |
| attn_sparse8_mma_g1 | 10.3% | 375 → 321 ms | 占用率 31%（ncu1 16.7%） |
| qw_gdn_recur8v | 8.1% | 302 → 251 ms | 每 SM 1 个 block（32 头 × 4 列块，共 128 个 block），在保持逐位一致的前提下并行度已到上限 [推断] |
| gemm_bf16_f16_mn（HC dz） | 6.8% | — | long scoreboard 8.44；读时归一化让 load 的延迟暴露出来 → 已把乘法挪到 store（s8y） |
| hc_inject_inv_2048 | 5.9% | 278 → 182 ms（HC_LAZY 前为 inject_rms） | DRAM 94% |
| hc_mix_mma2n | 5.0% | 226 → 154 ms | long scoreboard 10.0，每调度器 4 warp |
| moe_combine / quantize_x_q8 / conv_silu / swiglu_q8 / gated_norm 等 | 约 14% | 不变 | DRAM 83 – 95%，只能靠融合 |
