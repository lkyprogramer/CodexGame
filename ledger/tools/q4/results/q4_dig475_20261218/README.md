# 深挖：plain decode 比同卡 NInfer 慢 12–13% 的根因 · 2026-12-18

接 v3.0.474 的建议，经用户授权（2026-12-18），停生产做逐 kernel 挖掘。方案见仓库 `projects/qwen4/Qwen4_4090_极限差距复核与诊断方案_20261218.md`。生产二进制 sha256 前缀 5a70227420cb8287（cc8ebbd），环境同生产（102 个变量）。NInfer 用 v3.0.473 的镜像 dd1533c 和 GSQ-RCO IQ3_S artifact。

- 会话脚本：[q4_dig475.sh](../../q4_dig475.sh)（第一版卡住后改成只 profile 图）、[c](../../q4_dig475c.sh)、[d](../../q4_dig475d.sh)、[e](../../q4_dig475e.sh)、[f](../../q4_dig475f.sh)、[g](../../q4_dig475g.sh)。
- 分析脚本：
  - [q4_dig475_ktrace.cpp](../../q4_dig475_ktrace.cpp)：CUPTI 注入式逐 kernel 记录，两个引擎用同一个工具。nsys 2023.3.3 在 NInfer 容器里报 "Can't find UUID for CUDA device 0"，所以自己写了这个。
  - [q4_dig475_ktrace_agg.py](../../q4_dig475_ktrace_agg.py)、[q4_dig475_categories.py](../../q4_dig475_categories.py)：逐 kernel 汇总、按类对比。
  - [q4_dig475_step_gap.py](../../q4_dig475_step_gap.py)：每步的图外空闲。
  - [q4_dig475_ninfer_census.py](../../q4_dig475_ninfer_census.py)：只读 artifact 头做字节统计。
  - [q4_dig475_spec_summary.py](../../q4_dig475_spec_summary.py)：qwen4-spec 结果一行汇总。

## 结论

8K 上我们 plain 4.284 ms/步（dig475g 的 P 臂，3 次平均），NInfer 3.785 ms（v3.0.473），差 0.50 ms。

**根因有三个，按大小排：**

1. **HC 的格式：约 0.20 ms，约四成。** 我们的 HC 是 BF16，NInfer 的 down / up / inject 是 Q8_0，所以我们每步多读 0.32 GB。
2. **kernel 结构和效率：约 0.17 ms，约三分之一。** 主要在 GDN 混合器（每层 5 个小 kernel，NInfer 3 个，+0.10 ms）和稠密投影 / 共享专家（+0.14 ms）。我们的 head 和 router 更快（−0.09 ms），抵掉一部分。
3. **每步在图外的主机往返：约 0.10 ms，约五分之一。** 我们每步都在主机上串行走一遍：单 block argmax（34.5 µs）、同步 D2H、主机处理、同步 H2D，然后才 launch 下一步。NInfer 在图内采样，token 留在设备上，主机可以提前排队。

| 来源（8K，µs/步） | 我们 | NInfer | 差 | 性质 |
|---|---:|---:|---:|---|
| HC（down / up / inject、mix、norm） | 925.5 | 728.0 | +197.5 | 格式：BF16 对 Q8_0，每步多读 0.32 GB |
| 稠密投影 + 共享专家 | 1,085.3 | 940.7 | +144.5 | 一部分字节（+0.067 GB），其余是 kernel 效率 |
| GDN 核心（非 GEMV） | 346.7 | 246.1 | +100.6 | kernel 结构：每层 5 个 kernel 对 3 个 |
| 路由专家 | 908.2 | 871.6 | +36.5 | kernel 效率 |
| QSA 核心 | 387.0 | 358.2 | +28.7 | kernel 效率 |
| router | 118.0 | 157.7 | −39.6 | 我们更快 |
| head 与选 token | 414.5 | 461.1 | −46.6 | 我们更快 |
| 其他 | 13.8 | 7.8 | +6.1 | |
| 只有预读 lane 在跑的时间 | 37.6 | 106.0 | −68.4 | |
| **图内 GPU 忙碌合计**（追踪器下） | 4,236.6 | 3,877.3 | **+359** | |
| 图外主机往返（nsys 图级追踪） | 约 100 | 约 0（被排队掩盖） | **约 +100** | 串行往返 |
| **合计** | | | **约 +460** | 实测差 500，余下 40 µs 在两个追踪器的误差内 [推断] |

- [事实] 下面几项都**不是**原因：
  - 带宽下限：两边每步的权重字节都没到下限对应的时间。
  - 时钟：两边都是 P2，显存 10,251 MHz，SM 约 2,760 MHz；慢跑和快跑一样（smi 100 ms 采样）。
  - launch 数：我们每步 972 个 kernel，NInfer 979 个，两边都用 CUDA graph。
  - L2 预读：ncu 图级测得开预读不增加 DRAM 字节（每步读 2.793 / 2.782 GB），ncu 下快 11%。
- [事实] **更正 v3.0.470 / v3.0.473 的 [推断]**。当时说"NInfer 每步约 2.8 GB，字节不比我们少，差距全在 kernel 效率"，"2.8 GB"来自窗口 33 引用的作者文档。这次直接解析 NInfer artifact 头：
  - 每步读权重 2.340 GB，比我们的 2.666 GB 少 0.326 GB（12%），其中 0.320 GB 在 HC（[census_ninfer.txt](census_ninfer.txt)）。
  - 它的文本权重加嵌入共 16.07 GB = 14.96 GiB，与它自报显存里的 "weights 15.0 GiB" 吻合，说明加载时没有展开。
  - fork README / 基准页（v3.0.471）里"在相近字节下比 NInfer 慢 15–18%"的说法也因此不准确，需要另行更正。
- [事实] **首轮慢的原因是主机侧抖动。** 每个会话的前几次 qwen4-spec 慢 8–11%（4.56–4.76 ms，之后是 4.19–4.29 ms），两种情况下时钟相同。nsys 图级追踪下，首轮每步之后的空闲 p90 为 313.6 µs，第二轮只有 38.5 µs。
  - [推断] 我们每步在主机上串行往返，主机一抖动就直接加到步长上；NInfer 提前排队，不受影响。
  - 以后测速要先丢弃一次热身。dig475g 已经加了，P 臂 3 次的差在 0.006 ms 以内。
- [事实] **ARGMAX_MB 是现成的 C0 改动**（dig475g）：
  - 8K plain 4.2844 → 4.2584 ms（−26 µs，−0.6%），spec 3.6718 → 3.6589 ms/token。
  - 两臂 plain 和 spec 的 token 都逐个相同，轮数相同。
  - 但从代码看，生产的采样请求（`DEFAULT_SAMPLING=1`、`GPU_SAMPLE=1`）不走 `argmax_rows`，走 `sampled_step` → `cand_rows`。所以它只对 greedy 请求有效。
- [事实] **采样路径也有主机往返，而且更长**（`crates/model/src/qwen4/session.rs` 的 `cand_rows`）：spans 同步 H2D，然后 `sample_cand`、`synchronize`，再两次 D2H，在主机上建分布、抽样，然后才 launch 下一步。耗时本轮没有测 [待验证]。
- [待验证] **附带发现，可能比 kernel 工作更值钱。** 在 doc_8192 上做 greedy spec 时，接受率随数值开关明显变化：

  | 臂 | 接受（token / 轮） | spec（ms/token） |
  |---|---:|---:|
  | P | 1.88 | 3.675 |
  | F = P + `PF_F16S=0` | 2.25 | 3.212 |
  | H = F + `HC_Q8=1` | 3.28 | 2.400 |

  - 这只是一个文本，接受率本来就会随数值变化。
  - 真实流量几乎都是投机解码（decode 占 GPU 时间 91–92%，v3.0.470），所以值得先在标准接受率 / 质量集上复核，再下结论。
- [事实] 所有臂的 greedy spec 输出都在第 6–44 个 token 起与 plain 不同，P 臂也一样。这与窗口 50 的 B 类一致，是生产环境本来就有的，不是本轮的开关造成的。

## 解决方案

| # | 内容 | 预计收益（8K plain） | 数值 | 依据 |
|---|---|---|---|---|
| A0 | 在标准接受率 / 质量集上对比 F、H 臂和 P 臂，不改代码 | 投机解码一侧，可能远大于下面各项（单文本 −13% / −35% ms/token） | H 臂会改变数值 | 上表 [待验证] |
| S0 | 生产加 `ASTRAL_Q4_ARGMAX_MB=1` | greedy 请求每步 −26 µs（实测）；采样请求 0 | C0 | dig475g |
| S1 | HC 的 down / up / inject 改为 Q8_0，配 NInfer 那样的窄 kernel（全部权重 load 在 PDL wait 之前发出；65 个 CTA，每个 4 行） | −0.15～0.20 ms | 改数值，需要质量门和接受率门；先例 v3.0.270 dz-q8，E1 0.99973 | HC 类 +197.5 µs；H 臂只改 dz / inject、用通用 q8 GEMV，就已 −0.092 ms |
| S2 | GDN 的 prep + conv_silu + conv_state 融合成一个 conv kernel（NInfer 的 `causal_conv1d_smallt` 是 2.15 µs/层，我们三个合计 4.7 µs）；recurrence 调优（5.4 对 4.6 µs/层） | −0.08～0.10 ms | 运算顺序不变时可以做到 C0 | GDN 核心 +100.6 µs |
| S4 | 设备侧 token 闭环：选 token / 采样放进图里，token 留在设备上，拷贝改异步，先排下一步再读 token | −0.05～0.10 ms/步，并且不再受主机抖动影响 | greedy 可以做到 C0；采样需要在 GPU 上复现同样的确定性抽样 | 图外约 100 µs；首轮 p90 313.6 µs |
| S3 | 稠密投影：K-quant 混合格式，或提高现有 GEMV 的效率 | −0.05～0.14 ms | 改格式需要质量门 | 稠密类 +144.5 µs，其中字节 +0.067 GB |
| S5 | 路由专家、QSA | 不超过 0.06 ms | | +36.5 / +28.7 µs |

- [推断] S1 + S2 + S4 合计约 −0.28～−0.40 ms，8K plain 可以到 3.9–4.0 ms，接近 NInfer 的 3.785 ms；再加 S3 约可持平。
- **建议顺序：**
  1. A0。不改代码，停机约 30 分钟。真实流量是投机解码，单文本上接受率差了 1.7 倍；就算不成立，结果也是 S1 质量门的基线。
  2. S0。随下一次部署一起上。
  3. S1 → S2 → S4，最后 S3。S1 收益最大且有先例；S2 可以做到 C0；S4 要改服务循环，改动面最大。

## 证据

### 1. 每步权重字节

| 类（GB/步） | 我们（v3.0.470，q4_byte_census2.py） | NInfer（artifact 头） | 差 | 格式（我们；NInfer） |
|---|---:|---:|---:|---|
| GDN 投影 | 0.822 | 0.688 | −0.135 | q6 打包；每张量 IQ4_XS / Q4_K / Q5_K / Q6_K，多数 Q5_K |
| HC | 0.685 | 0.365 | −0.320 | BF16；down / up / inject Q8_0，norm BF16 |
| LM head | 0.353 | 0.417 | +0.064 | hybrid nvfp4 + q8；Q6_K |
| 路由专家（top-8 / 256） | 0.410 | 0.410 | 0 | 同一来源 |
| QSA 投影 | 0.232 | 0.242 | +0.010 | |
| 共享专家 | 0.102 | 0.134 | +0.032 | ；Q8_0 |
| router | 0.042 | 0.042 | 0 | BF16 |
| PLE | 0.017 | 0.042 | +0.025 | ；BF16 |
| **合计** | **2.666** | **2.340** | **−0.326** | |

### 2. ncu 图级 DRAM（[ncu_graph.csv](ncu_graph.csv)，图 1–3，跳过第一次重放）

| 臂 | DRAM 读（GB/步） | 写（MB/步） | ncu 下时长（ms） | L2 命中 | DRAM 占峰值 |
|---|---:|---:|---:|---:|---:|
| AHEAD 16（生产） | 2.793 | 99.9 | 5.03 | 45.7% | 58.5% |
| AHEAD 0 | 2.782 | 97.8 | 5.69 | 22.6% | 51.5% |

实测 2.89 GB/步（读加写），与字节统计的 2.823 GB（权重 2.666 GB，加上 GDN 状态和 8K 的 KV / 索引）吻合。

### 3. 逐 kernel 时间（[kernels_ours.json](kernels_ours.json)、[kernels_ninfer.json](kernels_ninfer.json)、[categories.json](categories.json)）

- 方法：
  - 每个基本时间段平均分给其中正在运行的非预读 kernel，算出各 kernel 的墙钟份额，所以各类份额之和等于忙碌时间。
  - 我们每步是一个图；NInfer 每步 4 个图（26 + 146 + 289 + 513 个节点）。
  - 去掉首尾各两次重放，每边各取 251 步。
- 追踪器本身有开销：我们 plain 5.496 ms/步（图外的 launch 变慢，图内跨度 4,237.8 µs），NInfer 4.04–4.14 ms/token。所以只比图内的忙碌时间。
- HC 明细：
  - 我们：dz（`gemv_bf16`）463 µs，`hc_mix` 292 µs，`hc_inject_rms` 155 µs。
  - NInfer：`hc_down_narrow_q8` 325 µs，`hc_up_mix_q8` 216 µs，norm 128 µs，`decode_store` 44 µs。
- GDN 核心，每层：
  - 我们：prep 2.0 + conv_silu 1.7 + conv_state 1.0 + recur 5.4 + gated_norm 1.4 µs。
  - NInfer：`causal_conv1d_smallt`（一并输出拆分结果）2.15 + recurrent 4.6 + rmsnorm 1.6 µs。

### 4. 因果 A/B：HC 字节（dig475d，8K，每臂 3 次，交错运行）

| 臂 | r1 | r2 | r3 | 稳态（r2–r3） |
|---|---:|---:|---:|---:|
| P 生产 | 4.7598 | 4.2933 | 4.2858 | 4.290 |
| F = P + `PF_F16S=0` | 4.6391 | 4.2840 | 4.2840 | 4.284 |
| H = F + `HC_Q8=1`（只改 dz / inject，走通用 q8 GEMV） | 4.5575 | 4.1966 | 4.1880 | 4.192 |

- H 比 F 少读 0.162 GB，快 0.092 ms，即 0.57 ms/GB，约为下限速率的 54%。
- [推断] 用 NInfer 那样的窄 kernel，并把 up 也改成 Q8，收益会更大。
- `HC_Q8=1` 和 `PF_F16S=1` 不能同时开（报错 "16-bit streams … off the lazy inject"），所以先设 F 臂作对照。

### 5. 图外主机往返（[step_gap.txt](step_gap.txt)，nsys `--cuda-graph-trace=graph`）

- 一个步边界的时间线，以 4 字节 D2H 结束为 0：
  - `astral_q4_argmax_rows` 在 −44.3 至 −9.7 µs；
  - D2H 4 B 在 −0.9 至 0；
  - 主机处理约 36 µs；
  - H2D 4096 B、2048 B、4 B 在 +35.5 至 +49.4 µs 之间完成；
  - 然后 launch 下一个图。
- 步长中位数 4,430 / 4,440 µs（nsys 下）。首轮均值 4,513 µs，空闲 p90 313.6 µs；第二轮均值 4,443 µs，空闲 p90 38.5 µs。
- 代码路径：`step_greedy` → `plain(&[token])`（同步 H2D）→ `cuGraphLaunch` → `greedy_rows`（图外的 argmax）→ `stream.synchronize()` → D2H。

### 6. ARGMAX_MB A/B（dig475g，先丢弃一次热身，8K 每臂 3 次交错，128K 各 1 次）

| 臂 | 8K plain（ms/步） | 8K spec（ms/token） | 128K plain | 128K spec |
|---|---:|---:|---:|---:|
| P | 4.2815 / 4.2872 / 4.2845 | 3.6707 / 3.6698 / 3.6749 | 4.6769 | 2.4773 |
| A = P + `ARGMAX_MB=1` | 4.2561 / 4.2557 / 4.2634 | 3.6596 / 3.6579 / 3.6592 | 4.5461 | 2.4121 |

- 8K 每步 −26 µs，与 v3.0.345 的 kernel 实测（35.8 → 4.4 µs）一致。
- spec 每轮少约 24 µs（每轮一次 verify argmax）。
- 128K 只有一对，差 0.13 ms，比 argmax 能解释的大，不作解读 [待验证]。

所有 qwen4-spec 结果见 [spec_runs.txt](spec_runs.txt)。

## 运行记录

- 生产停机 12:29:04–约 13:32 UTC（约 63 分钟），停之前请求日志已空闲 1,982 s。13:33:17 生产 active，`/v1/models` 正常返回，显存 19,776 MiB。
- driver guard 跑了 42 次，全部 unchanged。nvidia-smi 只做只读查询，没有改功耗、时钟或模式。
- 七次会话的时间和结果见 [status.txt](status.txt)，其中三处失败：
  - dig475 第一版在 ncu 图模式下 profile 草稿头的 eager kernel 时卡住，按 PID 停掉后改为只 profile 图（dig475b）。
  - dig475–475d 的 NInfer nsys 部分都失败了：先是 launch 参数和启动时序不对，后来在容器里报 UUID 错。改用自己写的 CUPTI 追踪器（dig475e）。
  - dig475c 的 HC_Q8 臂与 PF_F16S 冲突，dig475d 加了 F 臂作对照。
- 4090 上留下的东西：
  - `runs/q4/dig475*`（约 260 MB，含追踪原始文件和 sqlite）。其中 dig475 的 ncu-rep 由 ncu 以 root 写出，普通用户删不掉。
  - `scratch/dig`（ktrace.so 等）。
  - v3.0.473 留下的 NInfer 模型（28 GB）和镜像 `ninfer-all:diag472`。
