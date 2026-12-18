# L4 窗口 33：L0c 同卡外部对照（NInfer）BLOCKED，改用作者自报数据（v3.0.434，2026-12-14）

- 脚本 [q4_l4_w33.sh](../../../q4_l4_w33.sh)：镜像 `ghcr.io/iamwavecut/ninfer-all:cuda12.9`（ninfer_bench 2026-12-04.2+e626020，XM-02 时拉取，从未运行），`docker run --rm --gpus all --network none`，模型和语料只读挂载。生产停 14:42:53–14:43:27 UTC，guard 前后为 0（[STATUS](STATUS.txt)）。
- 结果 [事实]：四次运行都在加载时退出，报 `entry length differs from directory`（[N_pp_err.txt](N_pp_err.txt)）。4090 上的 UD-Q4_K_M artifact 只有 11,811,160,064 B（正好 11 GiB），而 2026-12-04 的 aria2 日志显示全长 23 GiB，下载停在 3% 后改由控制机中转，没有传完。这个 artifact 有 23.11 GiB，本来也放不进 4090 的显存，所以不能当作"全部在卡上"的对照。
- 作者文档（[qwen4-35b-a3b.md](https://github.com/iamwavecut/ninfer-all/blob/master/docs/qwen4-35b-a3b.md)，第三方自报，450 W，INT8 KV）中与我们最接近的是 GSQ-RCO IQ3_S（16.98 GiB，专家与我们同源）：
  - 不带草稿的 greedy decode 267–268 tok/s（3.73 ms/token，短上下文），127K 摘要 239.7 tok/s（4.17 ms）。
  - prefill（UD-IQ4_XS）：33K 约 10.6k tok/s，127K 约 9.6–10.1k tok/s。

## 对照 [推断]

| 指标 | NInfer（自报） | 我们（v3.0.433） |
|---|---:|---:|
| plain decode，短上下文 | 3.73 ms | 4.6–4.8 ms（8K，CLI） |
| plain decode，长上下文 | 4.17 ms（127K） | 5.13 ms（200K） |
| prefill | 约 10.6k tok/s（33K） | 约 12.2–12.8k tok/s（32K 面板 HTTP 冷请求，含分词），13.0k（200K kernel） |

- prefill 我们更快。
- plain decode 我们慢约 20–25%，其中一部分来自字节：我们每步读 3.234 GB（稠密 Q8_0、HC 为 BF16），NInfer 作者此前给的是约 2.8 GB/步。按字节折算，带宽利用率是我们约 69–73%、NInfer 约 79%。剩下约 8% 是实现上的差距，其余要靠减少字节（B 类）。
- 如果要在本卡上实测，需要下载 GSQ-RCO IQ3_S 的 NInfer artifact（16.98 GiB）。按上次 hf-mirror 约 0.45 MB/s 的速度，大约要 11 小时，暂不做。
