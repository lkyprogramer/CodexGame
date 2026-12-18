# L1 窗口 3–4：草稿 propose（v3.0.422，2026-12-13）

fork [5847df8](https://github.com/lkyprogramer/inkling-4090-engine/commit/5847df86f2d319491086bc2116c0050680b8aec2) / [8c38ff8](https://github.com/lkyprogramer/inkling-4090-engine/commit/8c38ff8ad772efbba7160d682b915ee2e5ccc675) / [c5e0b31](https://github.com/lkyprogramer/inkling-4090-engine/commit/c5e0b3193ee3eb2f5685296b0397f45ff6fc1f2d)；脚本 [q4_l1_w3.sh](../../../q4_l1_w3.sh)、[q4_l1_w4.sh](../../../q4_l1_w4.sh)、[draft_vocab.py](../../../draft_vocab.py)、[l1_iq_dp4a_bench.cu](../../../l1_iq_dp4a_bench.cu)。生产在 17:28–17:51、17:58–18:13 UTC 停机，guard 全部 unchanged。

## 改了什么

- `ASTRAL_Q4_DRAFT_ATTN2=1`：草稿注意力拆成 `astral_q4d_attn_part`（每个 (warp, 行, KV 头) 一个 block）和 `_merge`，每个 warp 先读 8 个 key 并算分，再按原顺序更新 softmax。每个输出的运算与原 kernel 相同，selftest 7 例逐位一致。
- `ASTRAL_Q4_DRAFT_VOCAB=<文件>`：草稿的 LM 头只算文件里的 token 行（加载时复制这些行），候选再用 `astral_q4d_remap` 映回 token id。只改变草稿，verify 保证输出不变。
- 词表 [vocab_freq64k.txt](vocab_freq64k.txt)：[draft_vocab.py](../../../draft_vocab.py) 用 checkpoint 的 tiktoken 词表切分四类语料，取出现最多的 65,536 个 id，再加 33 个特殊 token。按 BPE 序号取前 N 个对中文无效（64K 只覆盖 64%），按频率取 64K 时留出文件覆盖 99.4–99.8%，见 [vocab_coverage.txt](vocab_coverage.txt)。

## 结果 [事实]

C = E + IQ_MRX + TOPK_SEG（窗口 2a 的候选），D = C + DRAFT_ATTN2，V3 / V6 = D + 32K / 64K 词表。36 次 qwen4-spec 全部 `equal_to_plain`；每个文档在所有配置下输出 token 的哈希相同。

| | propose ms（8K） | 200K 轮数 | 200K spec ms | 8K 轮数 | 8K spec ms |
|---|---:|---:|---:|---:|---:|
| C | 1.583 | 84 | 873 | 143 | 1273 |
| D（窗口 3，未流水） | 1.565 | 84 | 869 | 143 | 1271 |
| D（窗口 4，8 key 流水） | 1.442 | 84 | 861 | 143 | 1253 |
| V3（32K 词表） | 1.035 | 89 | 878 | 145 | 1214 |
| V6（64K 词表，窗口 4） | 0.998 | 85 | 829 / 846 | 144 | 1195 / 1204 |

- spec ms 取第二遍（每个文档的第一次运行偏慢）。窗口 3 另测两篇留出文档（各 8,192 token）：中文 Markdown 轮数 150 不变，spec 1319 → 1252 ms（V6）；Rust 源码轮数 51 不变，625 → 603 ms。
- 32K 词表在 200K 文档上多 5 轮（+6%），抵掉了省下的时间；64K 只多 0–1 轮。
- 相对部署配置 E（窗口 2a 的 A2）：200K 943 → 829–846 ms（约 −11%），8K 1311 → 1195–1204 ms（约 −9%）。
- 草稿注意力只拆分时几乎没有收益：每个 warp 的 128 个 key 是一条串行链（读、shuffle 求和、softmax 更新），瓶颈是这条链，不是 L2 读量。改成先读和算分 8 个 key 后，每层从约 60 µs 降到约 32 µs。

## 专家 int8 激活微基准（B 类）[事实]

[w4_MB_iq_dp4a.jsonl](w4_MB_iq_dp4a.jsonl)：x 按 32 个一组量化成 int8（与 prefill s8 路径的量化相同），IQ3_S 解成带符号的 int8 字，每 16 个权重 4 条 dp4a。40 层专家时间，最好的 dp4a 变体对比最好的精确 mrx：

| 宽度 | mrx ms | dp4a ms | 变化 |
|---|---:|---:|---:|
| 1 | 0.693 | 0.633 | −9% |
| 2 | 1.271 | 1.061 | −17% |
| 4 | 1.950 | 1.610 | −17% |
| 8 | 3.335 | 2.672 | −20% |

- 输出的均方根相对误差 0.54%。每次 GEMV 前多一次量化 launch 时，收益减少约 0.08 ms / 80 次。
- 带宽只到 690–720 GB/s。按常见宽度 2–4 算，每轮约省 0.2–0.35 ms（2–3%），而且要过质量门。

## 结论

- 部署候选：E + IQ_MRX + TOPK_SEG + DRAFT_ATTN2 + DRAFT_VOCAB（64K）。目标的输出逐位不变，正在跑 HTTP 门 HX29（[q4_hux29_gate.sh](../../../q4_hux29_gate.sh)）。
- propose 还剩约 1.0 ms：8 行 Q8 GEMV 约 0.44 ms、小 kernel 约 0.22 ms、LM 头约 0.16 ms、注意力约 0.15 ms。下一步先做草稿的 8 行 int8 GEMV（只影响接受率，不需要质量门），再做专家 int8 激活（B 类，需要质量门）。
