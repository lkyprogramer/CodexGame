# NInfer 执行方案与 Hybrid 方案评审（GPT 20261208）

**v3.0.262 · 2026-12-08。** 评审对象：[NInfer 执行方案](https://github.com/lkyprogramer/CodexGame/blob/df8cf49/docs/Qwen4_4090_NInfer_Execution_Plan_20261208.md)（全文已读）、[Hybrid 方案](https://github.com/lkyprogramer/CodexGame/blob/df8cf49/docs/Qwen4_4090_Hybrid_Exploration_Plan_20261208.md)（子代理全文阅读并核实，见 [hybrid-plan-review.md](hybrid-plan-review.md)）、NInfer-all 源码（`iamwavecut/ninfer-all@051c2646`，Apache-2.0，只读，未构建或运行；子代理报告见 [ninfer-source-review.md](ninfer-source-review.md)，关键位置已抽查）。

## 0. 结论

1. **NInfer 方案的主线判断基本正确，但写于 v3.0.256，其中三项已经完成**：NX-01（大块 prefill）已由容量 C1 完成，H-S 带草稿的 200K 首 token 时间 59.6 s，R0 为 101.7 s；NX-04（M4-C 在 H-S 上的 C1 门）即 H4 PASS；NX-02B（Q8 去 I2F）已试，逐位相同但无收益（H2c 第 5 步）。
2. **方案漏掉了两个最大的杠杆**：
   - **L2 权重读前（C0）。** [事实] NInfer 在每层开始时，用 side stream 上的小 kernel 把后续权重拉进 L2；源码注释写明 4090 上 32 个 128 线程 block +12 – 18%，64 个 block −17 – 26%（`src/ops/moe_experts/moe_expert_prefetch.cu:117-120`）。我们 decode 的主体是受带宽限制的稠密 GEMV（下表），这一项最值得先做。
   - **稠密层改用 GSQ-RCO GGUF 自带的量化（C1，"H-D"）。** [事实] F0 中完整 IQ3_S GGUF（稠密 IQ4_XS – Q8_0，head Q6_K）在 llama.cpp 上 E1 为 1.0056（上界 1.0079），java 1.0202，比 H-S（稠密仍是 Q8_0）的 java 1.0277 还好（[F0 结果](../../tools/q4/results/qm_f0_20261208/IQ3_S_cmp_E1_vs_r0k.json)）。[推断] 稠密层每步约 2.55 ms，可省 30 – 40%，即每步 0.8 – 1.1 ms，约占 decode 的 12 – 15%。需要实现 K-quant / IQ4_XS 的 GEMV 与 MMA，并做 GGUF 稠密张量到我们布局的映射。
3. **差距的量级** [事实]：NInfer 自报 4090 plain decode，NVFP4 转换版 228 tok/s（4.4 ms），UD-IQ4_XS 240 tok/s，GSQ-RCO IQ2_S 275 tok/s；我们 H-S 约 143 tok/s（7.0 ms），R0 约 147 tok/s。[推断] 差距主要来自执行组织（L2 读前、launch 合并、Graph）和稠密层字节数，不在 IQ kernel 算术。口径不同：资产、KV 格式、prompt 集都不一样，只能当方向。
4. **Hybrid（草稿重训）现在不做**。HB-00 只保留零代码诊断版，按条件再做（理由见 hybrid-plan-review.md §0）。[事实] 200K 冷请求的 decode 只占请求时间约 2%，草稿改进要等 Q4-18 同会话复用落地后才有实际意义。

## 1. decode 每步的成本构成（新测，NX-00 第 1 步）

[事实] [q4_q8attr.sh](../../tools/q4/q4_q8attr.sh)，H-S，a1 plain，127 步，tmax 1024，二进制 `94122c5`。形状由 nsys sqlite 的 grid 推出（[结果](../../tools/q4/results/q8attr_20261208/attr.txt)）。矩阵身份按形状推断。

| kernel / N（推断身份） | 每步次数 | 单次 | 每步 | 有效带宽 |
|---|---:|---:|---:|---:|
| Q8 12288×2048（GDN 输入投影） | 30 | 30.9 µs | 0.93 ms | ≈ 865 GB/s |
| Q8 2048（输出投影等） | 81 | 7.4 µs | 0.60 ms | – |
| Q8 248320×2048（LM head） | 1 | 573 µs | 0.57 ms | ≈ 942 GB/s |
| BF16 264（HC dz） | 80 | 7.8 µs | 0.62 ms | – |
| Q8 9856（QSA 投影） | 10 | 25.0 µs | 0.25 ms | – |
| Q8 1032 | 40 | 4.4 µs | 0.17 ms | – |
| IQ 专家合计 | – | – | 0.97 ms | – |

稠密 Q8 合计约 2.55 ms/步，BF16 约 0.83 ms/步，两者都接近带宽上限。spec 时还要加上 verify 的 x8 head（每轮 778 µs）。

## 2. 对 NInfer 方案各项的处置

| 编号 | 方案内容 | 处置 |
|---|---|---|
| NX-00 | 基线与归因 | 第 1 步已做（上表）；轮成本拆分可直接用 spec JSON 的每轮数据 |
| NX-01 | 200K + DFlash2 大块 prefill | **已完成**（C1：tmax 1024，首 token 59.6 s 对 R0 101.7 s） |
| NX-02A | 中间块跳过 final mixer / head | [事实] 存在（`session.rs:2208-2218` 每块 `plain(chunk, 1, …)`，final mixer 处理整块 t 行）；[推断] 200K 只省 < 1%，排后 |
| NX-02B | Q8 去 I2F | **已试，无收益**（H2c 第 5 步） |
| NX-03 | 固定 k / plain 回退 / 动态 k | 保留。NInfer 证据：4090 上 7 个 draft 无阈值约等于 plain，6 个 draft、阈值 0.6 为 +31%；我们的 fixed-7 已是 plain 的 1.7×，收益取决于 verify(w) 曲线 [待验证] |
| NX-04 | M4-C 正式门 | **已完成**：H4 PASS；只对长输入开启 |
| NX-05 | IQ×Q8 DP4A | 同意排后（C1，java 余量小）；若做 H-D，java 余量会变化，届时再评估 |
| NX-06 | 按专家命中数分路 | 排后；对 prefill 有意义，decode 无关 |
| NX-07 | Graph / GPU accepted-prefix | 保留，先测 launch 间隙 |
| NX-08 / 09 | Q4-18、Q4-16 | 同意，是普通主线的完成门 |
| NX-10 – 12 | PLE、BF16 PLE、草稿来源 | 同意条件触发 |
| — | **L2 权重读前（方案未列）** | **建议第一优先**（C0） |
| — | **H-D：稠密层用 GGUF 自带量化（方案未列）** | **建议第二优先**（C1，已有 F0 质量证据） |
| — | QSA top-k 分片选择（方案未列） | 200K decode 比 a1 多 1.9 ms，先测 `idx_topk` 占比 |

## 3. 建议的执行顺序（不影响已完成的 H3 / H4 结论）

1. **L2 读前原型（C0）**：每层开始时在 side stream 上读前下一层权重；block 数扫 16 / 32 / 48。门：逐 token 相同，a1 / 65,536 / 200K 的 decode 与 spec 有超出噪声的收益。fork 的 FFI 需先补 `cuStreamWaitEvent`。
2. **NX-03 第 0 步**：用现有 spec JSON 的每轮数据测 verify(w)，并确认 `chance` 与接受的对应关系；只离线估算，不改代码。
3. **H-D 评估**：先在 4090 上列出 GGUF 稠密张量的类型与形状（只读 header），给出 kernel 工作量和收益上界，再决定是否立项。
4. 然后进入 Q4-18（M5）与 Q4-16（M6）。

## 4. 对台账的更正（来自 Hybrid 评审）

- [事实] v3.0.257 写的"每轮 verify 用时 17.9 ms"是整轮均摊（draft + verify + commit），不是纯 verify。
- [事实] C1 的首 token 时间用的是 plain 段的 prefill；带草稿的 spec 段 prefill 为 H-S tmax 1024 59.58 s、R0 tmax 128 101.69 s，结论（少约 41%）不变。
- [事实] spec JSON 的 tokens 截断到 `--n`，日志里的 produced 可能多 2 – 3 个。
