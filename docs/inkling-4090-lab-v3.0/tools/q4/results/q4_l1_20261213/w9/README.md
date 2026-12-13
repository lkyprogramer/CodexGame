# L1 窗口 9：草稿层 GEMV 走 int8 tensor core（ASTRAL_Q4_DRAFT_S8）（v3.0.425，2026-12-13）

脚本 [q4_l1_w9.sh](../../../q4_l1_w9.sh)。fork [38649fe](https://github.com/lkyprogramer/inkling-4090-engine/commit/38649fedb19507e1e94144ec962d257d5d41559f)（sha256 3e8dcf20…）。B9 = 生产（v3.0.425，含 IQ_DQ），S9 = B9 + `ASTRAL_Q4_DRAFT_S8=1`。生产在 21:16–21:35 UTC 停机，guard 全部 unchanged。

## 改动

草稿每层的 aproj、wqkv、wo、mproj、wgu、wdown 改走 `launch_q_multi_mma`（int8 激活）。激活在 add_rms_q8、df2_conv 和 swiglu_q8 里顺带量化。LM 头和选择仍走 f32。只改变草稿，不改变目标模型的输出。

## 结果 [事实]

- 16 次 qwen4-spec 全部与 plain 相同。B9 与 S9 的 token 哈希相同，轮数相同（200K 86、8K 142、中文 161、Rust 50）。
- **propose 每次（ms，qwen4-prof）：**

| 文档 | B9 | S9 |
|---|---:|---:|
| 200K | 1.024 / 1.025 | 1.092 / 1.073 |
| 8K | 1.013 / 1.002 | 1.065 / 1.082 |

- spec 每轮的 draft 时间从 0.99 ms 升到 1.06 ms（+7%）。verify 和 plain 不变。

## 结论

**NO_BENEFIT，不上线。** [推断] 草稿每步只解一个 token。int8 MMA 的 tile 大多空转，再加上量化本身的开销，抵消了权重字节减半的收益。草稿后续改做 kernel 合并，不再换精度。
