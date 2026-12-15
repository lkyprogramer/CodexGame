# L4 窗口 47：state-only verify 的 record 直写（ASTRAL_Q4_REC_DIRECT，A 类）→ 进 HTTP 门（v3.0.438，2026-12-15）

- 脚本 [q4_l4_w47.sh](../../../q4_l4_w47.sh)，二进制 fork [87031fb](https://github.com/lkyprogramer/inkling-4090-engine/commit/87031fba6be1d643031410ed1aba37c986cce7cb)（sha256 前 16 位 d6f221a29a543eab）。
- 改动：state-only verify 原来先把 GDN 的 qkvz、a/b 投影和 PLE gate 的输出写进 scratch，再复制到 record（每个 verify graph 61 个 memcpy 节点）。现在这些投影直接写 record，后续 conv、递推、输出门和 PLE conv 从 record 读。字节相同；没有 record 的 launch（plain、prefill、replay 模式）仍用 scratch。
- 两个臂用同一个二进制：P = 生产 v3.0.438（含 SNAP_BATCH）；S = P + `ASTRAL_Q4_REC_DIRECT=1`。
- 生产停 03:48–04:02 UTC，guard 每步前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[summary](summary.txt)）

- qwen4-txn：两臂一致（txn 0 行，gdn / ple 201，replay / overrun / hist 200）。
- qwen4-spec：所有 token 与轮数相同，`equal_to_plain` 都为 true。
- spec decode S/P：P 先的五段 0.948–0.969；两种顺序都跑过的两段，热态配对 doc_204800 787 → 782、doc_8192 889 → 883（都是 0.993）。

## 结论

- [推断] 每个窗口第一个 P 臂是冷的，热态收益约 −0.7%（每轮约 0.05 ms），与评审时估计的 0.05–0.15 ms 下沿一致。
- 字节相同、改动小，进 A 类 HTTP 门 HX48 判定（见 v3.0.439）。
