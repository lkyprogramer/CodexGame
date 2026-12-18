# L4 窗口 29：索引的两个 A 类改动（ASTRAL_Q4_TOPK4、ASTRAL_Q4_IDX_MMA3）

- 日期 2026-12-14；脚本 [q4_l4_w29.sh](../../../q4_l4_w29.sh)；二进制 fork [d2d7782](https://github.com/lkyprogramer/inkling-4090-engine/commit/d2d77827f77f5fefe9da5867821abd471ac082b2)（sha256 前 16 位 257a2561ad6b7762）。
  - precheck：fmt=0、clippy=0，诊断数不变。
- 三个臂：
  - B = 生产 v3.0.431 配置；
  - BT = B + `ASTRAL_Q4_TOPK4=1`；
  - BI = BT + `ASTRAL_Q4_IDX_MMA3=1`。
- 生产停 09:36:50–09:54:54；每步前后都跑 driver guard，全部 0。

## 改动（fork d2d7782，默认关闭）

- **`astral_q4_idx_topk4`**（需同时开 TOPK3）：输出与 topk3 相同，即同样的 kept block、同样的顺序和计数。
  - 第一遍读行：对 key 的高 13 位（指数 + 4 位尾数）做直方图。
  - 第二遍读行：把落在所选 bin 及以上的 key 连同下标按下标顺序拷进 shared memory，最多 8192 个。
  - 低 19 位分两轮（10 + 9 位）在拷贝上确定，kept block 也从拷贝写出。
  - 拷贝放不下时改在整行上做后两轮和有序输出。
  - 用 96 KB 动态 shared memory，与 topk3 一样每 SM 一个 block。
- **`astral_q4_idx_score_mma3`**（需同时开 IDX_MMA）：每个 warp 的 query 片段直接从显存读进寄存器，舍入和片段位置与 score_mma 相同。只有 block key 经过 shared memory，head 之间不再有 barrier。乘积和累加顺序不变，结果逐位相同。

## 结果 [事实]

**selftest**：806 PASS / 0 FAIL，新增项见 [selftest_idx.txt](selftest_idx.txt)。
- topk4 在 topk 的全部 12 个用例上与 `astral_q4_idx_topk` 相同。用例覆盖随机 key、大量相同 key（拷贝放不下的回退路径）、未对齐的行和多组。
- mma3 在 4 个分数用例上与 score_mma 逐位相同（整个分数缓冲区）。
- 128 行 × 51,712 块的计时，idx_select 含打分和选块：

| 位置 | topk3 | topk4 | topk4 + mma3 |
|---|---|---|---|
| 60000 | 56.3 µs | 58.0 µs | 59.0 µs |
| 150000 | 129.6 µs | 123.0 µs | 123.0 µs |
| 206000 | 166.3 µs | 158.1 µs | 161.8 µs |

**qwen4-spec --n 128**：
- 所有臂的 plain 和 spec 输出 token 都与 B 相同（A 类）。
- doc_204800、doc_32768 按 B BT BI 和 BI BT B 各跑一遍，"/" 分隔两遍；其余文本只按 B BT BI 跑一遍。

| 文本 | B prefill | BT prefill | BI prefill | 平均差 BT / BI | 输出 |
|---|---|---|---|---|---|
| doc_204800 | plain 16461/16248; spec 17413/17528 | plain 16039/16071; spec 17299/17350 | plain 16123/16149; spec 17398/17414 | -1.32% / -0.84% | 全同 |
| doc_32768 | plain 2441/2431; spec 2640/2631 | plain 2438/2431; spec 2638/2628 | plain 2443/2438; spec 2640/2638 | -0.09% / 0.15% | 全同 |
| doc_8192 | plain 620; spec 667 | plain 616; spec 668 | plain 615; spec 667 | -0.24% / -0.43% | 全同 |
| zh_8192 | plain 897; spec 663 | plain 616; spec 668 | plain 619; spec 662 | -17.65% / -17.84% | 全同 |
| rs_8192 | plain 664; spec 654 | plain 605; spec 654 | plain 610; spec 661 | -4.51% / -3.67% | 全同 |

- **TOPK4**：200K plain 16,461/16,248 → 16,039/16,071 ms（约 −0.30 s，−1.8%），spec 的 prefill −0.15 s；32K 不变。8K 文本 B 的第一次 plain 偏高，是该文本第一次运行的固定现象（窗口 25、28 也出现），不计入。
- **IDX_MMA3**：比只开 TOPK4 慢 0.1 s 左右，没有收益。

## 解读 [推断]

- topk3 在这批数据上多半在第二遍读行时就把候选压进了 shared memory，实际只读 3 遍，不是事前估计的 5 遍。所以 topk4 只省下约 1/4 的 topk 时间。
- mma3 去掉 barrier 后没有变快，说明 score_mma 的瓶颈也不是 query 加载的延迟。[ncu7](../../q4_21f_20261209/ncu7/key_metrics.txt) 显示 HMMA（f16 输入、f32 累加，GeForce 上半速）约 60% 忙，还有 math pipe throttle。
- 下一步：用 ncu 看 topk4 和 score_mma 的 SASS 热点，再决定索引是否继续做。
