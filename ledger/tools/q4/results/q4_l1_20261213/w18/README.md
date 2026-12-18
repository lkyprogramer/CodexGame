# L1 窗口 18：200K 冷 prefill 与 8K 追加的 nsys 时间线（v3.0.427，2026-12-14）

- 运行脚本：[q4_l1_w18.sh](../../../q4_l1_w18.sh)；分块统计：[l1_nsys_prefill.py](../../../l1_nsys_prefill.py)（以 `astral_q4_embed_streams` 为块起点）。
- fork：[efe72fc](https://github.com/lkyprogramer/inkling-4090-engine/commit/efe72fc018c609f5baa5a6e3eac4f2aadadb21ce)，实验室 E 环境加生产 v3.0.426 的开关。
- 生产在 01:19–01:21 UTC 停机，guard unchanged。

## 结果 [事实]

200K 冷 prefill（[T_doc_204800_prefill.txt](T_doc_204800_prefill.txt)）：
- 50 块，每块 4096 token；118,804 个 kernel；时间跨度 18,133 ms，GPU 忙 17,904 ms（空闲 < 1.3%）。
- 每块耗时随上下文增长：第 0 块 333.5 ms，第 25 块 359.5 ms，第 49 块 383.9 ms。

按类别汇总的 kernel 时间（同一文件的 45 行，按名字归类）：

| 类别 | ms | 占比 | 最后 1/4 块 |
|---|---:|---:|---:|
| 专家（IQ GEMM、排序、路由、SwiGLU） | 3,901 | 21.8% | 1,019 |
| 稠密 Q8_0 GEMM（`gemm_q8_0_s8_lw`） | 3,016 | 16.9% | 786 |
| HC 混合、注入与 MoE 合并 | 2,829 | 15.8% | 736 |
| GDN（递推、conv、gated norm、prep） | 2,087 | 11.7% | 543 |
| 稀疏注意力 | 1,908 | 10.7% | 502 |
| 索引器（score、topk、store） | 1,426 | 8.0% | 590 |
| BF16 GEMM | 1,344 | 7.5% | 350 |
| 草稿模型喂上下文（仅实验室） | 1,191 | 6.7% | 311 |
| 其他 | 192 | 1.1% | 50 |

- **索引器随上下文增长最明显：** 最后 1/4 块占它总时间的 41%（`idx_score_mma` 334 / 821 ms，`idx_topk3` 252 / 590 ms）。其他类别的最后 1/4 都在 25–27%。
- 8K 追加（上下文 196,608，[T_doc_204800_append.txt](T_doc_204800_append.txt)）：2 块 378 / 382 ms，共 759 ms，与冷 prefill 最后几块的单块耗时一致。
  - 注（v3.0.428）：[STATUS](STATUS.txt) 中这一行的 "decode 792.72 ms/token" 是误标。qwen4-prof 在带 `--append` 时把第二个阶段（append）当成了 decode；fork 2338c94 已改为按名字查找。

## 实验室环境与生产的差别 [事实]

- 生产的 run.sh 设了 `ASTRAL_Q4_DFEED_TAIL=1` 和 `ASTRAL_Q4_DFEED_LAST=1`，只把尾部喂给草稿模型；实验室 E 环境没有这两项。
- 所以表中“草稿模型喂上下文”的 1,191 ms（`gemv_q8_0_x8` 864 ms、`gemv_q8_0` 327 ms）只在实验室出现。
- [推断] 生产的 200K 冷 prefill kernel 时间约 16.7 s。早先窗口里“prefill 18.2 s”的实验室数字都含这一项。

## 结论与后续 [推断]

- 没有单一热点：前 3 类合计 54%，最大单个 kernel（稠密 GEMM）17%。
- 稠密 Q8_0 GEMM 已在 Q4-21 试过多种变体（LWS、LWN、LW=2/4/5/6），大多 NO_GO，接近发射瓶颈。
- 可继续的方向（按预期收益）：
  - GDN 分块递推（chunked）：2.1 s 中递推 1.17 s；
  - HC 流降精度（B 类）：2.8 s 中的读写；
  - 索引器：唯一随上下文超线性增长的部分。
- 本窗口只是测量，不改变生产。
