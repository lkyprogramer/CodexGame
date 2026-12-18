# GPT 三引擎融合方案（Yasakani / Perence / FlashRT）评审

**v3.0.285 · 2026-12-09。** 评审对象：仓库 `docs/` 下的 `Qwen4_LoopedQwen4_4090_Yasakani_Perence_FlashRT_Integrated_Exploration_Plan_20261209.md`（下称"方案"，基于 fork `7d31048`、台账 v3.0.284）。方法：通读全文；本地 fork 源码核对涉及我们自己代码的说法；两个只读子代理按文件读取 Yasakani `0f75029`、FlashRT `f0fdc36`、Perence `0a29cc6` 的源码（固定 SHA 均存在）；方案 §6.6 在 4090 上做定向诊断。

## 结论

1. 方案对现状的校准基本准确，事实错误少；但基线停在 `7d31048`，没看到本地后续的 BF16_L、HC_IRMS、PF_OVERLAP，主线偏 Loop、容量和服务，对 ≤200K 的 prefill / decode 提速几乎没有新杠杆。
2. 价值最高的一条是 §6.6（checkpoint 不保存未补全 indexer 块的 raw key）。4090 复现确认是真 bug，h8br serve（`ASTRAL_Q4_REUSE=1`）可触发，已修复（fork `4972f95`）。
3. 可融合的新 prefill 杠杆来自源码复核，不在方案里：INT8 tensor core 的 prefill GEMM、分块 GDN、MoE combine 融合进 down 的 epilogue。
4. 其余条目按触发条件 DEFERRED；RotG4 与"不用更低位宽 KV 填容量缺口"的既定约束冲突，不采纳。

## 1. §6.6：rewind 后 indexer block key 被污染（已修复）

- 源码 [事实]：`Checkpoint` 只保存 GDN、PLE、草稿环（`session.rs`）；`astral_q4_idx_store` 写 `raw[pos % ring]`，`astral_q4_idx_blocks` 补全块时重读整组 4 行（`qwen4.cu`）；ring = min(tmax + 3, capacity)（`memory.rs` 的 `indexer_ring_rows`）。07 中 state-only commit 的核对只论证了 verify / commit 边界。
- 4090 诊断 [事实]（`qwen4-turns`，h8b 无草稿，n 200，turns 后两轮都走 rewind；[脚本](../../tools/q4/q4_ck_tail.sh)，[修复前](../../tools/q4/results/q4_21e_20261209/ck_tail/cmp.txt)，[修复后](../../tools/q4/results/q4_21e_20261209/ck_tail_fix/cmp.txt)）：

| 臂 | checkpoint mod 4 | ring 覆盖 | 修复前第 3 轮 replay_bitwise | 修复后 |
|---|---|---|---|---|
| m1，tmax 128 | 1 | 是 | false（对冷启动 KL 7.25e-2，0/200 token 相同） | true（KL 1.82e-2，169/200，与 m1 tmax 2048 相同） |
| m3，tmax 128 | 3 | 是 | false | true |
| m0，tmax 128 | 0 | 是 | true | true |
| m1，tmax 2048 | 1 | 否 | true | true |

- 触发条件：rewind 路径、checkpoint 位置不是 4 的倍数、上一轮输出不少于 ring 行（tmax 2048 时 2,051；serve 默认 `--tmax 128` 时 131）。
- 修复：Checkpoint 另存每个 QSA 状态未补全块的 pos % 4 行 raw key（至多 3 × 128 f32），rewind 写回。R1 PASS 的范围不变（其生成短于 ring），h8br serve 需换用含修复的二进制。

## 2. 方案工作卡判定

| 编号 | 判定 | 理由 |
|---|---|---|
| YPF-00 / 01 scratch 生命周期 | 并入 Q4-21 已登记的 tmax 4096 项 | 与现有后续项一致；采纳一条约束：tmax 4096 会把 LoopScratch 从 385 MiB 翻到 770 MiB，普通 prefill 与 Loop 的 tmax 分开配置 |
| YPF-02 成本感知宽度控制 | 低优先级，只做 CPU 离线上界 | NX-03 已测 verify(w) 每行约 +1 ms、chance 校准，Q4-17T 的累计 chance 阈值就是线性成本下该目标的最优形式；τ 0.25 – 0.35 平台、0.45 / 0.55 更慢。[推断] 余量 ≤ 2 – 3% |
| YPF-03 小边界融合 | 部分已做 | HC inject → 下一 norm 即 HC_IRMS；后续见第 3 节 |
| YPF-04 / 05 / 06 Loop Graph、checkpoint、草稿 | 保持原顺序 | 都等 LQ-R03；Loop checkpoint 须继承本次 raw 尾组修复 |
| YPF-07 RotG4 | 不采纳（DEFERRED） | 与既定约束冲突；Yasakani 公开 KL 多为 512 token 窗口，几乎全落在 BF16 sink + ring 内，4-bit 部分没测到；Q 也要旋转、注意力在旋转域、输出逆 FWHT，读路径改动大 |
| YPF-08 LNORD | DEFERRED | 需要从 BF16 重新量化；转换器只有单一 `moe_k`，与 IQ GGUF 不兼容 |
| YPF-09 / 10A / 10B / 11 | DEFERRED | Perence 的 L2 规划函数全仓无调用，实际策略是 decode 时 pin SSM 状态；我们 GDN 状态约 60 MiB，相对 72 MB L2 偏大 |
| §12.4 测量方法 | 部分采纳 | <3% 候选用交错配对；门里加全过程最小 free 采样 |

方案对外部项目的偏差（子代理核对）：FlashRT 控制器的输入是草稿 mask 行经目标 LM head 的最大概率，在 propose 之后、verify 之前决定，W ∈ 2..8，没有 plain 回退，r 是实测 tokens/ms 的 EMA；relaxed-thinking / chunk-saves 在 `qwen36_dflash.md`；Perence 在 5090 上 64K 以后走稠密注意力，其 205K 数字不可比；Yasakani 的 CUDA prefill（max_ctx > 131072 时 chunk 64、每 chunk 同步、标量 indexer 打分）不能当 200K 参照。

## 3. 新增 prefill / decode 杠杆（均 [推断]，先做微基准）

1. **INT8 prefill GEMM**：`astral_gemm_q8_0_f16_l` 用 f16 输入、f32 累加的 mma（4090 峰值约 165 TF）；按 dense 约 1.4 B 参数/token 估算已达约 100 TF/s。`iq3_s_mma` 同类，约 50 – 70 TF/s。INT8 mma（m16n8k32，峰值约 660 TOPS）配合每 32 元 int8 激活量化：Q8_0 一个块正好一个 k32 步，IQ3_S 码值可直接解成 int8（Yasakani `q4_linear_moe.cu`、llama.cpp MMQ 的做法）。预计 dense 5.7 s + IQ 5.9 s 合计可省 3 – 5 s。数值与 P0 / decode 同类（int8 激活），仍按 C1 过门。激活量化可融进 HC_IRMS。
2. **分块 GDN**：Perence chunk16，bf16x3 MMA，状态 FP32 寄存器常驻，对 FP32 顺序递推误差约 3e-5（`v28_prefill.cuh`、`v27_lmhead_gdn.cuh`）；`gdn_recur8` 1.85 s，预计省 0.8 – 1.2 s。代价：失去"换 tmax 逐位一致"。
3. **小融合**：moe_combine 进 down epilogue（0.78 s）、idx_topk 两遍 radix（1.25 s，只做精确 key）、gate 融进稀疏注意力。
4. **decode**：n-gram lookup 草稿与 DFlash2 混合（纯 host，FlashRT 文档 +7 – 11%）、shared expert 侧流、专家权重 evict_first。

修订后的执行顺序：checkpoint 修复（已完成）→ P3 门（BF16_L + HC_IRMS + PF_OVERLAP + 修复）→ INT8 GEMM（dense → IQ3_S）→ 分块 GDN → 第 3 节小融合 → scratch 合并与 tmax 4096；YPF-02 只做离线上界，Loop / 容量项按原触发条件。
