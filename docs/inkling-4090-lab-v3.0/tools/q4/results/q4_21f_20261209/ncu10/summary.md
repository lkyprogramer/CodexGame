# Q4-21 ncu10：部署 prefill（204,800）的 kernel 分解

来源：[q4_ncu10.sh](../../../q4_ncu10.sh)。二进制 `astral-q4-f777211e`（fork f777211），部署 kernel 环境（H18 + ARENA + PF_NL0 + Swift overlay），走 CLI 的 plain prefill。

- nsys：prefill 17,646 ms（带 trace），kernel 合计 17,078 ms。见 [kern_top.txt](kern_top.txt)，原表 [kern_cuda_gpu_kern_sum.csv](kern_cuda_gpu_kern_sum.csv)。
- ncu：前 8 名 kernel 在后段的 64 次 launch。见 [raw.csv](raw.csv)、[details.txt](details.txt)。

数值均为 [事实]。排序和占比与 nsys8（h17b，v3.0.33x）基本一致，此后的部署项都在主机侧。

## 按类别

| 类别 | kernel | 时间 | 占比 |
|---|---|---|---|
| HC 路径 | combine_inject_inv 1,158 + bf16_f16_mw（dz）1,106 + hc_mix_mma2nq 1,074 + hc_inject_inv 604 | 3.94 s | 23% |
| MoE 专家 | iq3_s t128s 1,527 + t128w 1,296 + iq3_xxs 466 + iq2/iq1 约 450 | 3.74 s | 22% |
| 稀疏注意力 | sparse8_mma_g1u 1,622 + idx_score 806 + idx_topk3 581 + attn_prep8 153 + merge 115 | 3.28 s | 19% |
| dense int8 | gemm_q8_0_s8_lw | 2.97 s | 17% |
| GDN | recur8u4 1,483 + conv_silu 435 + gdn_prep 199 + gated_norm 288 | 2.40 s | 14% |

## ncu 要点（前 8 名，后段中位数）

| kernel | 每次 | 限制因素 |
|---|---|---|
| gemm_q8_0_s8_lw | 357 µs | 177 寄存器，每 SM 1 个 block（16.7%）；L2 tag 72%，imma 28%，issue 31% |
| attn_sparse8_mma_g1u | 121 µs | L2 tag 72%，DRAM 20%，hmma 13%，占用率 31% |
| iq3_s_s8_t128s / t128w | 1.29 ms / 769 µs | issue 58% / 51%，imma 19% / 16%，DRAM 18% / 45% |
| qw_gdn_recur8u4 | 1.13 ms | grid 128（0.5 个 wave），8 warp/SM，issue 40%，DRAM 16% |
| moe_combine_inject_inv | 582 µs | DRAM 95%（已到带宽上限） |
| gemm_bf16_f16_mw（HC dz） | 265 µs | grid 128，56 KB smem，每 SM 1 个 block；DRAM 53%，每条指令 8.7 周期 |
| hc_mix_mma2nq | 320 µs | DRAM 58%，每条指令 20.6 周期（延迟受限），占用率 32% |

## 解读 [推断]

- **GDN 递推的并行度是问题本身定死的。** 32 头 × 128 列 × 每列 8 lane，总共 1,024 个 warp，正好每 SM 8 个，所以按列拆 block 不会增加 warp。recur16 和 chunk8 已证明更多 lane 或小块都更慢。只有张量核上的分块（WY / UT）形式能绕开，但结果不再逐位相同。
- **HC dz 和 hc_mix 是延迟受限，不是带宽受限**（DRAM 53–58%）。两者合计 2.18 s，用逐位不变的改法（更多 block、更多在途加载）有可能把 DRAM 提到 85% 左右。
- **combine_inject 和 hc_inject 已经在带宽上限。** 只有把 HC 的 4 条 f32 流缩成 bf16/f16，读写字节减半，才会再变快；这会改变数值。
- **dense int8 和稀疏注意力都受 L2 tag 请求率限制**（72%）。之前已有 S8_LW、S8_LWN、ATTN_KV1 等多轮改进。
