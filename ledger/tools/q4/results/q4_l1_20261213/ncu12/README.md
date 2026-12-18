# L4 ncu12：6 位稠密 GEMV 的 ncu（v3.0.447，2026-12-15，仅探索，不下结论）

- 脚本 [q4_l4_ncu12.sh](../../../q4_l4_ncu12.sh)。二进制为生产用的 4fdf4bf，环境取自部署后的 run.sh，doc_8192。用 `sudo -n ncu --clock-control none --cache-control none` 跑 7 个 section，每个 kernel 跳过前 100 次 launch，采 40 次。生产停机，guard 每次运行前后为 0（[STATUS](STATUS.txt)）。
- 汇总表：[summary.txt](summary.txt)。代表性的完整 details：[V 768 grid](details_V_768.txt)、[D 1536 grid](details_D_1536.txt)。
- ncu 逐 kernel 重放，权重留在 L2 里（L2 命中率 100%，DRAM 0%），所以这里的时长只反映 L2 热、受延迟限制的情况，不是实际的 DRAM 时间。

## 12288 行，同一批字节 [事实]

| | `astral_gemv_q6_mma`（verify_8） | `astral_gemv_q6`（decode，1 token） |
|---|---:|---:|
| 时长 | 20.6 µs | 10.1 µs |
| 每线程寄存器 | 66（每 SM 3 个 block） | 40（每 SM 6 个 block） |
| 理论 / 实际 occupancy | 50% / 49% | 100% / 80% |
| 每个调度器的可调度 warp | 0.61 | 2.94 |
| 每条指令的周期 | 15.95 | 13.77 |
| 执行的 warp 指令数 | 8.86 M | 7.61 M |

主要 stall 是 L1TEX scoreboard，即等待访存返回。

## 读数 [推断]

- 张量核形式的指令数与 1 token 形式相近，单步只多出 8 倍的 token 数。慢的原因是可调度 warp 太少，访存延迟没有被掩盖。
- 用 launch_bounds 压寄存器以提高 occupancy，见[窗口 58](../w58/README.md)：不成立。
