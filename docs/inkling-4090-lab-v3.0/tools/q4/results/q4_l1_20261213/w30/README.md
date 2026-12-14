# L4 窗口 30：ASTRAL_Q4_TOPK5（抽样确定候选区间的 top-k，A 类）

- 日期 2026-12-14；脚本 [q4_l4_w30.sh](../../../q4_l4_w30.sh)；二进制 fork [b8d4f0b](https://github.com/lkyprogramer/inkling-4090-engine/commit/b8d4f0bf9e3961faebbcd2c949e08524e170dcf6)（sha256 前 16 位 d17deddc269f06f4）。
  - precheck：fmt=0、clippy=0，诊断数不变。
- 三个臂：B = 生产 v3.0.431 配置；BT = B + `ASTRAL_Q4_TOPK4=1`；B5 = B + `ASTRAL_Q4_TOPK5=1`。
- 生产停 13:30:38–13:48:58；每步前后 driver guard 全部 0。

## 改动（fork b8d4f0b，默认关闭）

- topk4 的核体改为模板 `topk4_body<SAMPLE>`，导出 `astral_q4_idx_topk4`（不抽样）和 `astral_q4_idx_topk5`（抽样）。
- topk5 的第一遍只读样本：每 64 个 key 取前 8 个，做 13 位直方图，取样本中第 max(1, K/4) 大的 key 所在的 bin 作下界。
- 第二遍把 ≥ 下界的 key 按下标顺序拷进 shared memory（上限 8192）。拷贝数在 [K, 8192] 内时，在拷贝上做 13 位直方图，代替整行那一遍；否则按 topk4 的步骤走。输出与 topk3 相同（同样的 kept block、顺序和计数）。
- 选择优先级 topk5 > topk4 > topk3（都需要 TOPK3）。

## 结果 [事实]

**selftest**：821 PASS / 0 FAIL（[selftest_idx.txt](selftest_idx.txt)）。topk5 在全部 topk 用例上与参考相同；128 行 × 51,712 块的 idx_select 计时：

| 位置 | topk4 | topk5 |
|---|---|---|
| 60000 | 57.8 µs | 52.3 µs |
| 150000 | 122.4 µs | 104.8 µs |
| 206000 | 157.0 µs | 132.2 µs |

**qwen4-spec --n 128**：每个文本所有臂的 plain / spec token 都相同（A 类）。doc_204800、doc_32768 按 B BT B5 和 B5 BT B 各一遍（"/" 分隔）。

| 文本 | B prefill | BT prefill | B5 prefill | BT / B5 平均差 |
|---|---|---|---|---|
| doc_204800 | plain 16352/16331；spec 17497/17635 | plain 16100/16147；spec 17410/17427 | plain 16023/16034；spec 17313/17322 | −1.08% / −1.66% |
| doc_32768 | plain 2451/2443；spec 2650/2638 | plain 2446/2444；spec 2643/2644 | plain 2448/2444；spec 2645/2648 | −0.04% / +0.03% |
| doc_8192 | plain 619；spec 665 | plain 616；spec 663 | plain 620；spec 668 | −0.42% / +0.27% |
| zh_8192 | plain 631；spec 669 | plain 616；spec 665 | plain 615；spec 664 | −1.46% / −1.62% |
| rs_8192 | plain 617；spec 654 | plain 610；spec 657 | plain 613；spec 661 | −0.38% / +0.18% |

- 200K plain：16,342 → 16,029 ms（−0.31 s，−1.9%），比 TOPK4 再快约 0.1 s；spec 的 prefill −0.25 s。32K 和 8K 在噪声内。
- 结论：TOPK5 进入 A 类 HTTP 上线门 HX41（脚本 [q4_hux41_gate.sh](../../../q4_hux41_gate.sh)，结果见 v3.0.433）。
