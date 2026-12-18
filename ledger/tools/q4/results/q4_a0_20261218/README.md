# A0：在标准集上复核接受率 · 2026-12-18 → REFUTED

v3.0.475 建议先做的一步。dig475 在 doc_8192 上做 greedy spec，H 臂的接受率是 3.28 token / 轮，P 臂只有 1.88。这次在标准集上复核这个跳升是否成立。

- 脚本：[q4_a0_476.sh](../../q4_a0_476.sh)，判据（运行前写在脚本头）见 [q4_a0_476_verdict.py](../../q4_a0_476_verdict.py)；事后补算见 [q4_a0_476_ci.py](../../q4_a0_476_ci.py)。
- 二进制：生产 cc8ebbd，sha256 前缀 5a70227420cb8287，两臂共用。
- 两臂：
  - P：生产 run.sh 环境（v3.0.465，102 个变量）。
  - H：P + `ASTRAL_Q4_PF_F16S=0` + `ASTRAL_Q4_HC_Q8=1`（HC 的 dz / inject 走通用 q8 GEMV）。
  - 不设单独的 F 臂：HX38 / HX39 已在 444 个配对请求上测过 PF_F16S，接受率不变；并且 decode 的 launch 走不到 16-bit 流。
- 每臂一轮，内容与 HX54b 第 1 轮相同：
  - q4_http_dec.py 在 32,768 和 204,800 token 上各问 12 个问题（greedy，max_tokens 256）；
  - evalset F1,F2,F3,NEG，greedy 420 题、think 105 题，max_tokens 4096；
  - 服务端请求日志。

## 结果 [事实]（[verdict.txt](verdict.txt)、[ci.txt](ci.txt)、[a0_summary.json](a0_summary.json)）

| 类 | 请求数 | token / 轮，P → H | H/P（95% 区间） | ms / 轮 H/P | ms / token H/P |
|---|---:|---|---|---|---|
| greedy | 420 | 5.733 → 5.696 | 0.994（0.981–1.007） | 1.015（1.012–1.019） | 1.022（1.010–1.034） |
| think（spec-sampled） | 105 | 5.291 → 5.541 | 1.047（1.010–1.089） | 1.021（1.012–1.031） | 0.975（0.946–1.002） |
| dec 32K + 200K | 24 | 2.151 → 2.177 | 1.012（0.964–1.061） | 1.016（1.005–1.028） | 1.004（0.967–1.045） |

- 区间是按请求配对重采样 4,000 次的 bootstrap。
- 判据（只统计 mode 为 `spec` 的 444 个请求）：
  - ACC1 FAIL：输出逐 token 相同的 50 个请求，轮数 H/P 1.0013（判据 ≤ 0.97）；
  - ACC2 FAIL：token / 轮 H/P 0.9944（判据 ≥ 1.03），ms / token H/P 1.0211（判据 ≤ 0.97）；
  - 所以 **A0 REFUTED**。
- 冷 prefill 首请求（中位数）：32K 2,480 → 2,742 ms（+10.6%），200K 16,090 → 17,705 ms（+10.0%）；追问 336 → 367 ms、78 → 88 ms。
- 质量：
  - EQ1 PASS：greedy P 362 / H 354，b 25 c 17（界 10.63），相同答案 50 个。通过数正好在 pass(P) − 8 的边上。
  - EQ2 PASS：think P 95 / H 94。
- HS2 PASS：两臂各 24 个 dec 请求，全部 200 并正常结束。

## 结论

- [事实] **接受率跳升不成立。** greedy 420 题上 token / 轮几乎不变（0.994），输出相同的请求轮数也不变（1.0013）。dig475 在单文本上看到的 1.88 → 3.28 是内容噪声：数值一变，greedy 轨迹就变，不同轨迹的可预测性不同。
- [事实] **H 臂在真实流量的形态下反而更慢。** 每个 verify 轮慢 1.5–2.1%，冷 prefill 慢约 10%。
  - [推断] 原因是 `HC_Q8` 走通用 q8 GEMV。它在 plain 一步（1 个 token）上比 BF16 快 0.092 ms，但在 verify 宽度（每轮 3–9 个 token）和 prefill 上，不如生产的 BF16 tensor-core 路径（HC_MMA、HC_MIX_TC、BF16_TC_MIN）。
  - [推断] prefill 多出的约 10% 里，约 3.4% 是关掉 PF_F16S 的代价（HX38 / 39），其余来自 HC_Q8 的宽路径。
- [待验证] think 类（采样投机，和真实流量同类）的 token / 轮高 4.7%，区间下界 1.010。但只有 105 个请求，两臂的采样输出不同，又是三类里单独挑出的一类，证据弱；而且 ms / token 的区间包含 1。
- [推断] 质量上，H 同时关掉了 PF_F16S。HX38 里 PF_F16S=1 让 greedy 从 349 升到 356（+7），这里的 −8 与撤掉它相符。HC_Q8 本身的影响本轮无法分离。

## 对 v3.0.475 方案的影响

- 接受率这条路不成立，方案里不再考虑。
- **S1 的前提要改。** 真实流量几乎都是 verify 轮，所以 HC 改 Q8 必须同时给出 verify 宽度和 prefill 的高效路径，否则会像 H 臂一样让真实流量变慢。NInfer 的做法是：窄调用用 q8 kernel，宽调用先反量化为 BF16 再走 cuBLAS。S1 的门要以服务器 ms / 轮和冷 prefill 首请求为主，不能只看 plain。
- S2（GDN conv 融合）和 S4（设备侧 token 闭环）的收益也要按 verify 轮重估。采样路径上，S4 对应的是每轮一次 `cand_rows` 往返。
- 建议下一步：用 dig475 的 CUPTI 追踪器取一次 verify 轮（每轮 4–8 个 token）的按类时间，停机约 10 分钟。先确定 verify 宽度下各类的成本，再定 S1 kernel 的形状。

## 运行记录

- 生产停机 15:32:06–16:03:36 UTC（约 31 分钟），停之前请求日志已空闲 12,965 s。16:04:22 生产 active，`/v1/models` 返回 200。
- driver guard 跑了 4 次（前、P 后、H 后、结束），全部 unchanged。
- 判据代码只统计 mode 为 `spec` 的请求，所以 think 类（`spec-sampled`）不在 ACC 数字里，由 q4_a0_476_ci.py 补算。这个疏漏不影响判定：判据规定的 ACC1 / ACC2 本来就是对 444 个 spec 请求定义的。
- 原始请求日志和答案留在 4090 的 `runs/q4/a0_476/`，不发布。
