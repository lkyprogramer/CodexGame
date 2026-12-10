# Q4-21 ncu1：h12b 32,768 prefill 瓶颈表

来源：nsys 统计整段 prefill 各核耗时（[kern_cuda_gpu_kern_sum.csv](kern_cuda_gpu_kern_sum.csv)）；ncu `--set full` 采第二个 4096 token launch 的 160 个核（[raw.csv](raw.csv)）。所有数值都是 [事实]（ncu 2023.3.1，同一二进制 `astral-q4-87624438`）。GPU 核合计 3,428 ms，prefill 3,554 ms。

| 核 | 占比 | ncu 指标 | 瓶颈 | 方向 |
|---|---|---|---|---|
| gemm_q8_0_s8_l（dense int8） | 18.3% | Mem Busy 92%，tensor 26%，issue 38%，占用率 33%（寄存器与 smem 都限到 2 block） | 每 32 宽 k 步两次 barrier（3.27 周期 / 指令）+ long scoreboard 2.64；每行每步 32 B，L2 请求 1.0 / 4 sector，56% sector 多余；scale 每步 2 – 4 B 分散读取 | 加深 k、合并读取，减少 barrier |
| gemm_iq3_s_s8_t128（MoE） | 16.6% | Mem Busy 63%，占用率 16.7%（smem 限制），每 3.0 周期发一条 | 每线程按行取原始字段，68% sector 多余；smem store 4.9 路冲突，load 2.4 路 | 原始块协作合并读进 smem；decode store 布局 |
| attn_sparse8_mma_g | 10.9% | issue 24%，占用率 16.7%（smem 38 KB） | 时延：long scoreboard 2.37、0.29 个可发射 warp | 降 smem 提占用 |
| qw_gdn_recur8 | 8.8% | L1 / MIO 管线 85.6% | smem 读 1.47 亿 wavefront；store 1.9 路冲突 | 减少 smem 读取（寄存器复用） |
| hc_inject_rms_2048 | 8.1% | DRAM 92.5% | 带宽 | 融合 |
| hc_mix_mma | 6.6% | DRAM 41%，占用率 16.7%（157 寄存器） | long scoreboard 7.85，smem store 5.3 路冲突 | 寄存器与布局 |
| gemm_bf16_f16_m | 6.1% | DRAM 55%，tensor 32% | long scoreboard 5.6 + barrier 5.4，smem store 5.3 路冲突 | 布局 |
| moe_combine / quantize_x_q8 / swiglu_q8 / gated_norm / conv_silu 等 | 约 11% | DRAM 84 – 95% | 带宽 | 只能靠融合 |
| iq2_s / iq1_m / iq2_xs 的 f16 mma | 2.6% | — | 无 int8 路径（每 16 值一个 scale） | int8 k16 路径（数值变化） |
