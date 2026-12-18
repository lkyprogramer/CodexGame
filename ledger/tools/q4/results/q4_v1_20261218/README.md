# V1：稠密六位 verify GEMV 的多行流水（v3.0.478）

日期 2026-12-18。按 v3.0.477 的建议做（用户确认："可以"）。fork 提交 [`9f075d4`](https://github.com/lkyprogramer/inkling-4090-engine/commit/9f075d4212ef89573d2b265ef55e9641fe2facb2)（已推送 main，默认关闭），开关 `ASTRAL_Q4_Q6MMA_PIPE=1`。生产共停 5 次，合计约 46 分钟，均已恢复，driver guard 31 次全部 unchanged。

## 结论

**V1 GO**（判据在运行前写定）。新二进制加 `ASTRAL_Q4_Q6MMA_PIPE=1`，在标准集 549 个请求上与生产逐 token 相同（greedy 和 think 全部相同）。服务器 decode 每轮耗时 −2.6%（8.807 → 8.579 ms，95% 区间 0.9738–0.9745）；冷 prefill 不变（+0.7% / +0.8%，门限 3%）；质量 362 / 362、95 / 95。kernel 层面，宽度 4–8 每次 verify 少 0.21–0.26 ms。生产未部署，等用户确认。

## 做了什么

- [事实] v3.0.477 的稠密类（宽度 8 时 1.10 → 2.10 ms）主要来自行块少的矩阵：GDN out / attn out（2048 × 4096，128 个 CTA）、共享 gate_up（1025 × 2048，65 个 CTA）、共享 down（2048 × 512，128 个 CTA）。生产在宽度 3–8 用 `astral_gemv_q6_mma`（每 block 16 行、8 warp），每个 SM 只有 1 个 CTA。ncu（窗口 v1w1，[ncu_summary.txt](ncu_summary.txt)）：2048 × 4096 宽度 8 时 DRAM 吞吐 35.7%，每个调度器 0.14 个可发射 warp，受延迟约束，不是带宽。
- 新 kernel `astral_gemv_q6_mma_p`：用 cp.async 把 16 行权重（nibbles / highs / scales）和 x 按 256 个值一段、4 段深度预取到共享内存，其余（warp 分工、片段、m16n8k16 mma、warp 顺序折叠）与 `astral_gemv_q6_mma` 完全相同，所以结果逐位相同（A 类）。只在行块 < 256、K 是 256 的倍数、x 16 字节对齐时启用，GDN in（768 块）、attn qkv（616 块）仍走原 kernel。
- 微基准（[q4_v1_478_bench_w1.cu](../../q4_v1_478_bench_w1.cu) / [q4_v1_478_bench.cu](../../q4_v1_478_bench.cu)，轮换 > 160 MB 的副本、CUDA graph 计时；[bench_w1.txt](bench_w1.txt)、[bench_w2.txt](bench_w2.txt)）：所有变体、形状、宽度共 650 行，与参考 0 个值不同。单位 µs：

| 矩阵 (N × K) | 流式下限 µs | T | ref | st | P1s4x（采用） | Q 最好（v1w2） |
|---|---|---|---|---|---|---|
| gdn_out/attn_out (2048 × 4096) | 8.18 | 1 | 14.81 | 11.42 | 9.16 | 9.37 (Q3) |
| gdn_out/attn_out (2048 × 4096) | 8.18 | 4 | 15.78 | 11.48 | 9.24 | 10.13 (Q3) |
| gdn_out/attn_out (2048 × 4096) | 8.18 | 8 | 16.97 | 15.93 | 10.08 | 10.67 (Q6) |
| shared_down (2048 × 512) | 2.39 | 1 | 3.14 | 3.12 | 2.58 | 2.65 (Q3) |
| shared_down (2048 × 512) | 2.39 | 4 | 3.04 | 2.95 | 2.55 | 2.62 (Q3) |
| shared_down (2048 × 512) | 2.39 | 8 | 3.89 | 3.79 | 2.66 | 2.71 (Q3) |
| shared_gate_up (1025 × 2048) | 2.95 | 1 | 6.80 | 5.53 | 4.35 | 4.85 (Q6) |
| shared_gate_up (1025 × 2048) | 2.95 | 4 | 7.08 | 5.66 | 4.62 | 5.03 (Q6) |
| shared_gate_up (1025 × 2048) | 2.95 | 8 | 7.37 | 6.34 | 4.74 | 5.31 (Q6) |
| gdn_in (12288 × 2048) | 22.47 | 1 | 24.21 | 25.15 | 24.64 | 25.80 (Q6) |
| gdn_in (12288 × 2048) | 22.47 | 4 | 24.60 | 25.21 | 25.27 | 25.16 (Q3) |
| gdn_in (12288 × 2048) | 22.47 | 8 | 25.39 | 25.38 | 28.36 | 25.64 (Q3) |
| attn_qkv (9856 × 2048) | 18.21 | 1 | 20.86 | 20.26 | 21.19 | 20.06 (Q2) |
| attn_qkv (9856 × 2048) | 18.21 | 4 | 21.23 | 20.33 | 21.44 | 20.31 (Q3) |
| attn_qkv (9856 × 2048) | 18.21 | 8 | 22.32 | 20.62 | 22.88 | 21.69 (Q3) |

  - [事实] 小矩阵：P1s4x（每 CTA 1 个行块、4 段、x 也走 cp.async）在宽度 8 把 2048 × 4096 从 16.97 µs 降到 10.08 µs（下限 8.18），gate_up 7.37 → 4.74，down 3.89 → 2.66。ncu（单次冷启动）上 DRAM 吞吐 35.7% → 58.4%，每个调度器的可发射 warp 0.14 → 0.54。
  - [事实] 大矩阵（GDN in、attn qkv）没有收益：已有的 `_st` 形式和持久化变体 Q（窗口 v1w2）都在 ±1 µs 内，P1s4x 在宽度 8 反而更慢，所以只对行块 < 256 的矩阵启用。

## 验证

- **precheck**（4090，非计时）：fmt 0、clippy 0，release 构建通过。
- **selftest**（窗口 v1w3，[w3_selftest_q6.txt](w3_selftest_q6.txt)）：[事实] 864 PASS、0 FAIL；新增的 `astral_gemv_q6_mma_p` 用例（k 512 / 2048 / 4096 × n 2048 / 1025 × 1–8 token）与 `astral_gemv_q6_mma` 0 个值不同，30 / 30 次走了流水形式。
- **qwen4-prof**（窗口 v1w3，doc_8192，两种顺序的平均，[STATUS_w3.txt](STATUS_w3.txt)、[w3_summary.txt](w3_summary.txt)）：O = 生产二进制，P = 新二进制不开开关，N = 新二进制开开关，单位 ms。

| 臂 | plain | w1 | w2 | w3 | w4 | w5 | w6 | w7 | w8 |
|---|---|---|---|---|---|---|---|---|---|
| O | 5.000 | 4.531 | 5.454 | 6.263 | 6.845 | 7.229 | 7.664 | 8.042 | 8.415 |
| P | 4.936 | 4.532 | 5.452 | 6.256 | 6.852 | 7.226 | 7.657 | 8.036 | 8.408 |
| N | 4.934 | 4.531 | 5.448 | 6.235 | 6.635 | 7.001 | 7.425 | 7.802 | 8.160 |

  - [事实] N 在宽度 4–8 每次 verify 少 0.21–0.26 ms（w8 −0.255 ms，−3.0%）；宽度 1–2 不走 tensor-core 路径，不变；宽度 3 −0.03 ms。P 与 O 一致，开关关闭时没有副作用。O 的 plain 5.000 是首次运行的冷启动偏差。
  - [事实] qwen4-spec `--n 256`：doc_8192 和 zh_8192 上 O 与 N 的 plain、spec token 都相同，轮数 136 / 136、149 / 149，decode 966 → 934 ms、1017 → 971 ms。
- **为什么只有微基准估计的约 60%**（窗口 v1w4，CUPTI 追踪 O / N 的 verify 图，[w4_nodes_verify_8_O.txt](w4_nodes_verify_8_O.txt)、[w4_nodes_verify_8_N.txt](w4_nodes_verify_8_N.txt)、[w4_kernels_verify_8_O.json](w4_kernels_verify_8_O.json)、[w4_kernels_verify_8_N.json](w4_kernels_verify_8_N.json)，宽度 4 同名文件）：
  - [事实] 宽度 8：kernel 时间总和 8864.0 → 8416.4 µs（−448 µs，与微基准相符），图内跨度 8109.1 → 7852.8 µs（−256 µs）；宽度 4：总和 7347.7 → 6942.0 µs，跨度 6611.5 → 6391.2 µs（−220 µs）。宽度 8 的单次时间：GDN out（30 次）17.06 → 10.34 µs，attn out（10 次）17.47 → 10.36 µs，共享 gate_up（40 次）8.15 → 5.43 µs，共享 down（40 次）3.92 → 2.94 µs。
  - [事实] 按重叠平摊的独占时间：q6 @128 −296 µs、@65 −55 µs，而路由专家 kernel（iq3_s / iq3_xxs / iq2 / iq1）和 router 合计 +约 120 µs。
  - [推断] 共享专家（gate_up → swiglu → down）在图里与 router + 路由专家并行，原来就被专家分支盖住，省下的约 190 µs 不在关键路径上；关键路径的收益约等于 GDN out + attn out 的 −273 µs。后续优化要先确认是否在关键路径上：V3 专家 kernel 在，共享专家不在。

## 服务器门（标准集）

判据与脚本：[q4_v1_478_gate.sh](../../q4_v1_478_gate.sh)、[q4_v1_478_gate_verdict.py](../../q4_v1_478_gate_verdict.py)，结果 [verdict.txt](verdict.txt)、[gate_summary.json](gate_summary.json)、[STATUS_gate.txt](STATUS_gate.txt)。两臂各跑一轮，顺序 P → N：P = 生产二进制 cc8ebbd + 生产 run.sh 环境（v3.0.465），N = 9f075d4 二进制 + 同一环境 + `ASTRAL_Q4_Q6MMA_PIPE=1`。内容与 A0（v3.0.476）、HX54b 第 1 轮相同：q4_http_dec.py 32K / 200K 各 12 个 greedy 问题（max_tokens 256），evalset F1,F2,F3,NEG 种子 0–19 greedy 420 题、种子 0–4 think 105 题（max_tokens 4096），用服务器请求日志统计。生产停 31.8 分钟。

| 判据 | 结果 | 数值 |
|---|---|---|
| HS2 | PASS | dec 24 / 24 全部 200 且正常结束；PAIRED 549 / 549，prompt 长度一致 |
| C0 输出相同 | PASS | 输出 token 相同：dec32K 12 / 12、dec200K 12 / 12、greedy 420 / 420；think 105 / 105（只报告） |
| G1 ms / 轮 N/P ≤ 0.985，上界 < 1 | PASS | 0.9741 [0.9738, 0.9745]；P 8.807、N 8.579 ms / 轮，94,291 / 94,291 轮；token / 轮 N/P 1.0000 |
| G2 prefill 不慢 | PASS | 冷首请求 N/P 32K 1.0071、200K 1.0083（门限 1.03）；evalset prefill 525 个请求 38,034 → 37,998 ms，N/P 0.9991（门限 1.02） |
| EQ1 / EQ2 | PASS | greedy 362 / 362（b 0、c 0，420 个答案相同）；think 95 / 95（105 个相同） |

按类（ms / 轮 N/P，95% 配对 bootstrap，4,000 次，种子 478）：

| 类 | 请求 | P ms / 轮 | N ms / 轮 | N/P |
|---|---|---|---|---|
| dec 32K | 12 | 7.380 | 7.309 | 0.9904 [0.9863, 0.9932] |
| dec 200K | 12 | 7.686 | 7.622 | 0.9917 [0.9899, 0.9933] |
| greedy | 420 | 8.787 | 8.550 | 0.9730 [0.9727, 0.9732] |
| think | 105 | 8.985 | 8.771 | 0.9763 [0.9755, 0.9771] |

- [事实] 输出相同，轮数也相同，所以 decode ms / token 同样 −2.6%。dec 32K / 200K 的 ms / token 3.250 → 3.219、3.756 → 3.723。
- [事实] P 臂每轮 token：dec 32K 2.285、dec 200K 2.058、greedy 5.733、think 5.291。
- [推断] dec 类（长文档问答）只有 −1.0% / −0.8%，因为接受少、verify 宽度多在 3 以下，不走流水 kernel；evalset 类宽度大，收益接近 qwen4-prof 宽度 8 的 −3.0%。

## 文件

- 脚本：[q4_v1_478_w1.sh](../../q4_v1_478_w1.sh)（微基准 + ncu）、[q4_v1_478_w2.sh](../../q4_v1_478_w2.sh)（微基准，含持久化变体）、[q4_v1_478_w3.sh](../../q4_v1_478_w3.sh)（selftest + prof + spec）、[q4_v1_478_w4.sh](../../q4_v1_478_w4.sh)（追踪）、[q4_v1_478_gate.sh](../../q4_v1_478_gate.sh) 与 [q4_v1_478_gate_verdict.py](../../q4_v1_478_gate_verdict.py)（服务器门，判据在运行前写定）、[q4_v1_478_ncu_sum.py](../../q4_v1_478_ncu_sum.py)、[q4_v1_478_nodes.py](../../q4_v1_478_nodes.py)。
- 各窗口的 STATUS：[STATUS_w1.txt](STATUS_w1.txt)、[STATUS_w2.txt](STATUS_w2.txt)、[STATUS_w3.txt](STATUS_w3.txt)、[STATUS_w4.txt](STATUS_w4.txt)、[STATUS_gate.txt](STATUS_gate.txt)；门的判定见 [verdict.txt](verdict.txt)、[gate_summary.json](gate_summary.json)。
- 只发布计数和时间，请求和回答内容留在 4090。
