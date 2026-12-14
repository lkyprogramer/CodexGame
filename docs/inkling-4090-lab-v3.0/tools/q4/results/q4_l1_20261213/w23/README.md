# L1 窗口 23：DFlash2 尾部重选（`ASTRAL_Q4_DRAFT_TAIL`）与 profiler verify 口径（v3.0.429，2026-12-14）

- 运行脚本：[q4_l1_w23.sh](../../../q4_l1_w23.sh)，基线臂 HY（生产 v3.0.428）。
- fork：[2338c94](https://github.com/lkyprogramer/inkling-4090-engine/commit/2338c946d2ff0e267b90309f71adf356ac7eddeb)；二进制 sha256 7f6b447c…，fmt、clippy 为 0，诊断数与 cd56e43 相同。
- 生产在 04:19:15–04:41:22 UTC 停机，每步 guard 都 unchanged；selftest 764 / 764。
- 来源：GPT SoloSpec 方案的 PR-1 / PR-2（[核实记录](../../../../../research/20261214/qwen4-solospec-plan-review.md)）。机制如下：
  - 提交到位置 C 之后，把上一次 fresh 提议（位置 P）里预测 C + 1.. 的那些候选行；
  - 以目标给出的 anchor 作前驱，重跑同一个 `df2_select`，再按 floor 截断；
  - 每次提议最多用一次。
  - =one：重选被截空时只验证 anchor；=fb：截空时改为 fresh 提议。

## 结果 [事实]

qwen4-spec，256 token。doc 两种顺序各一次，其余一次。所有运行 spec == plain，三臂 token 完全相同。

| 文本 | 轮数 B / T1 / TF | spec ms/token |
|---|---|---|
| doc 200K | 83 / 99 / 97 | B 2.949, T1 3.211 (8.9%), TF 3.177 (7.7%) |
| doc 8K | 142 / 157 / 148 | B 4.080, T1 4.229 (3.7%), TF 4.137 (1.4%) |
| zh 8K | 161 / 176 / 174 | B 4.549, T1 4.546 (-0.1%), TF 4.627 (1.7%) |
| rs 8K | 50 / 64 / 63 | B 2.241, T1 2.287 (2.1%), TF 2.260 (0.8%) |

按来源分的每轮统计（T1 臂；ms，宽度含 anchor）：

| 文本 | fresh 轮 | 重选轮 |
|---|---|---|
| doc 200K | n 106 tok/round 3.28 width 4.04 draft 1.000 verify 7.890 commit 0.350 empty 4 | n 92 tok/round 1.76 width 2.52 draft 0.033 verify 6.813 commit 0.368 empty 14 |
| doc 8K | n 160 tok/round 1.98 width 2.61 draft 0.990 verify 6.179 commit 0.310 empty 48 | n 154 tok/round 1.30 width 2.25 draft 0.034 verify 5.996 commit 0.417 empty 40 |
| zh 8K | n 88 tok/round 1.52 width 2.02 draft 0.989 verify 5.687 commit 0.295 empty 30 | n 88 tok/round 1.40 width 2.09 draft 0.034 verify 5.940 commit 0.375 empty 24 |
| rs 8K | n 38 tok/round 5.11 width 6.42 draft 0.991 verify 9.094 commit 0.434 empty 0 | n 26 tok/round 2.35 width 3.27 draft 0.030 verify 6.758 commit 0.347 empty 1 |

- 重选只需 0.03 ms（fresh 约 1.0 ms）。
- 但重选轮接受的草稿只有 fresh 轮的 33–37%（doc、rs），中文约 67%，而且中文的 fresh 接受率本来就低。
- 方案估算的持平门槛是 73%（8K）/ 85%（200K），差得很远。

profiler verify 的两种口径（基线 HY，第二轮宽度扫描的稳态均值，两种顺序平均，ms）：

| 宽度 | doc 8K：logits / greedy | doc 200K：logits / greedy |
|---|---|---|
| 1 | L 5.176 G 5.047 Δ -0.129 | L 5.651 G 5.516 Δ -0.135 |
| 2 | L 5.987 G 5.755 Δ -0.232 | L 6.594 G 6.348 Δ -0.246 |
| 4 | L 8.072 G 7.626 Δ -0.446 | L 8.524 G 8.081 Δ -0.443 |
| 8 | L 11.213 G 10.353 Δ -0.860 | L 11.813 G 10.934 Δ -0.879 |

- 整行 logits 拷回主机，每行约多 0.11 ms。
- 第一轮宽度扫描的第一次重复含 graph capture，比稳态多约 4 ms（例如 200K verify_1：9.80 vs 5.66）。

## 结论 [推断]

- 尾部重选 NO_BENEFIT。`ASTRAL_Q4_DRAFT_TAIL` 保留为默认关的 CLI 实验开关，不接 HTTP。
- DFlash2 拒绝点之后的行是以 P 为止的上下文预测的；换了前驱也救不回接受率，省下的 propose 时间被多出的轮数抵掉。
- 台账里的 profiler verify 绝对值都包含 logits 拷回（每行约 0.11 ms）。以前的 A/B 差值两臂口径相同，仍然有效。以后报绝对值用 `ASTRAL_PROF_VERIFY=greedy`，与 HTTP 一致。
