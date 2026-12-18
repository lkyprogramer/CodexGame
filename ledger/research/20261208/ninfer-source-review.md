# NInfer（ninfer-all 051c2646）源码研究：对 Qwen4 H-S @ RTX 4090 的可借鉴项

- 日期：2026-12-08；只读研究，没有构建或运行任何代码，也没有接触 4090
- 源码：/root/github/tmp/ext/ninfer-all-051c2646fb（Apache-2.0）。GPT 计划引用的是 7ca9e879，本文没有逐文件对比两个版本，行号以 051c2646 为准
- 对照 fork：/root/github/tmp/q4wt（q4-m0 @ 94122c5）。基线为 H-S：a1 plain 7.0 ms/step，65,536 时 7.45，204,800 时 8.9；200K DFlash2 为 5.19 ms/token；200K prefill 57.9 s
- 标注：[事实] 有文件:行或数据支撑；[推断] 由事实推出、尚未测量；[待验证] 需要在 4090 上测

## 0. 结论

1. [推断] 差距主要在执行组织，不在 IQ 内核算术。
   - 证据：[事实] NInfer 跑 GSQ-RCO IQ3_S（专家类型构成与 H-S 同族，docs/qwen4-35b-a3b.md:32），在带宽略低、L2 只有 6 MB 的 RTX 3090 上 plain 为 174 tok/s（ctx 8192，:438），65,130 tokens 时 165.4 tok/s（INT8 KV，:483）。
   - 对照：我们在 4090 上分别是 143 / 134 tok/s。
   - [推断] 4090 上 NInfer 同资产应在 240–270 tok/s 量级（同表 IQ2_S：3090 183 → 4090 274.6），约为我们的 1.7×。
2. 最值得移植、并且是 C0（值不变）的一项：L2 权重预读（weight read-ahead）。
   - [事实] 用 side stream 和一个只做 __ldcg 的小内核，把下一段权重提前拉进 72 MiB L2。
   - [事实] 4090 上 UD-IQ4_XS 210.4→240.1、IQ2_S 232.8→274.6、NVFP4 HC8 196.3→228.0（:1265-1270）；3090 不变。
   - GPT 计划没有提到这一项。
3. 第二个 C0 候选，是我们代码里能直接看到的长上下文热点：QSA top-512 选择是每个 query 单 CTA 做全量 radix select。
   - [事实] fork 的 qwen4.cu:520 astral_q4_idx_topk 中，grid 等于 query 数，单 CTA 1024 线程，对全部 nb 个 block 做 4 遍直方图。
   - 204,800 时 nb=51,200。NInfer 超过 4,096 blocks 后改为分片选择（qsa_indexer.cu:7-8），结果逐位一致。
   - [待验证] 它占 200K 相对 a1 多出的 1.9 ms 中的多少。
4. DFlash2 置信度 floor 截短 verify 宽度。
   - [事实] NInfer 4090 上 7 drafts 不设 floor ≈ plain（243.0 vs 243.6），6 drafts + floor 0.6 为 325–334，即 +31%（:847-852）。
   - [事实] fork 的 df2_select 已经算出 `chance`，但没有使用（draft.rs:397；qwen4engine.rs:192-197 始终 verify 全部 7 个 draft）。
   - [推断] 我们 200K spec 已是 plain 的 1.71×，说明 verify 成本随宽度增长较平，收益可能远小于 NInfer 的 +31%，取决于 verify(w) 曲线。
5. CUDA Graph、launch 融合和 MoE 少 launch 形态都是 C0。
   - [推断] 收益来自约 900 次 eager launch 之间的空隙，以及 MoE 约 8 个 launch 到 3 个。需要先用 nsys 测量 GPU 空闲间隙再定范围。
6. 不适用：
   - PDL：NInfer 自己限定在 sm90+，pdl_arch.cuh:32/42/56
   - cluster 形态的 HC：sm90+，hyper_connection.cu:17-21
   - Blackwell 专属的 staging 和行形状
   - host/disk 专家、多卡
7. 需要过质量门（C1）的：IQ×q8_1 DP4A、HC8（HC 矩阵改为 Q8_0）、int8 MMQ 专家 prefill、2^-32 定点 MoE 求和。java 余量只有 0.23%（1.0277 vs 1.030），优先级应放在 C0 之后。

## 1. 测量口径与差距定位

| 项 | NInfer（4090 除注明） | 我们（H-S, 4090） | 口径差异 |
|---|---|---|---|
| plain 短上下文 | UD-IQ4_XS 240.1，IQ2_S 274.6（:1267/1269，读前）；3090 IQ3_S 174（:438） | 143（7.0 ms） | 资产、KV（INT8/BF16 vs FP8）、prompt 集均不同 |
| plain 65K | 3090 IQ3_S 165.4（:483）；4090 UD-IQ4_XS 195.8（:1023，旧 build、无读前） | 134（7.45 ms） | 同上 |
| plain ~200K+ | 4090 UD-IQ4_XS 261,666 tokens 时 177.7（:1025，device 专家，旧 build） | 112（8.9 ms，204,800） | 上下文不同；NInfer 长上下文相对短上下文 −15%，我们 −27% |
| prefill | 4090 UD-IQ4_XS 65K 10.4k，261K 8.20k tok/s（:1023/1025） | 204,800 / 57.9 s ≈ 3.54k | NInfer 专家走 int8 MMQ（C1 口径不同） |
| spec | 4090 65K：plain 243.6，DFlash2 6/0.6 为 325.1，7 无 floor 为 243.0（:849-852） | 200K：5.19 ms/token（plain 的 1.71×） | 上下文、drafter 量化、floor 均不同 |
| 专家内核 1 token/8 专家 | gate_up+down = 6.6+5.6 µs（UD-IQ4_XS，:833；只测两 launch，[推断] L2 偏热） | iq3_s 12.5 µs/调用（nsys 原位） | 量化类型、冷热 L2 都不同 |

字节核算（[推断]，按 H-S 权重形状估）：

- 每步约 2.9 GB，7.0 ms 折合约 414 GB/s。
- Q8 部分约 2.05 GB / 2.56 ms，约 800 GB/s，已接近带宽上限。
- BF16 约 395 MB / 0.82 ms，约 480 GB/s。
- 其余约 4.4 ms 只承载约 0.85 GB，约 190 GB/s：延迟受限的小内核、launch 间隙和专家 IQ 解码。

NInfer 的读前和少 launch 形态正是针对这一段。[推断] 按 900 GB/s 估，每步带宽下限约 3.2 ms。

## 2. 逐项分析

### 2.1 GGUF IQ 内核（decode / MoE / verify）

**NInfer 位置与机制**

- [事实] 激活量化 q8_1（src/ops/linear/gguf/q8_1_value.cuh）：
  - 每 32 值一个 int8 块，配 half2(d, sum)。
  - d = amax/127，由 q8_1_scale 计算（:24）。
  - roundf 是 ties-away（:40-41）。对 BF16 输入有无除法的 FMA 校正版本（:46-47），结果精确。
  - Q8Sink 让上游 kernel 在写 BF16 输出时顺手写出 q8_1，省掉单独的量化 launch。
- [事实] IQ3_S 解码与点积（ggml_bridge_vec.cuh）：
  - Decoder<IQ3_S> 在 :836：grid 表复制到 shared memory，negate_bytes 施加符号（:120），dot4 用 DP4A（:130），结果为 `cpu_product(f0, d, dot4(...))`。
  - vec_rows 在 :933：一个 warp 处理 2 行，lane 取 32 值切片，激活用 int4 向量加载。kVecWarps=4（:38）。
- [事实] MoE decode 三个 launch（:2113 起）：
  - moe_decode_prep：激活量化一次，并列出每个专家的 (token, slot) 对。
  - moe_decode_up：gate 和 up 合在一起，输出 silu·up；每 4 个 block 中最后一个顺带把 32 行 middle 量化成 q8_1。参数 kUpWarps=4、kUpPasses=2（:2275-2276），`__launch_bounds__(128,4)`（:2292）。
  - moe_decode_down：down 行、2^-32 定点加权求和、加上共享专家、写 y。kDecodeRowPasses=4（:2269）。
  - 共享专家放在 side stream（moe_experts.h:163 GgufMoeSide）。
- [事实] vector/matrix 分路：
  - ≤8 tokens 全部走 vector。
  - 9–64 tokens：pair 数大于 kGgufMoeVectorPairs=8 的专家走 int8 MMQ，其余仍走 vector（moe_experts.h:72-77）。
  - 超过 64 tokens 全部走 matrix。
- [事实] verify ≤8 列使用和 decode 相同的 kernel，所以 greedy spec 与 plain 逐 token 一致；超过 8 列换内核，可能改变文本（qwen4-35b-a3b.md:1618-1619 与 dflash 文档）。
- [事实] 在 NInfer 的 4090 上试过、无收益的做法：
  - shared-memory 行 staging、拆分加载、其他 block 形状（:854-856）
  - down 每 warp 4 行、ld.global.cs（:819-821）
  - 全宽度 Q8 走 tensor core（慢 4–5%，:1462-1463）
  - GDN conv+gates+recurrence 合成一个 launch
  - 统一 L1/smem 划分（慢 2.5–9%，:1463-1465）
  - static_k 在 sm_89 上更慢（ggml_bridge_vec.cuh 注释：4090 上 68.4–68.8 vs 69.4）

**与 fork 的差异**

- [事实] fork 的 gemv_iq（gemv.cu:259 起）：
  - 一个 warp 处理一行，lane 取 16 元素单元。
  - grid 表通过 __ldg 读全局内存（u64），不放 smem。
  - 激活为 f32，计算用 f32 FMA。
  - H2c 已去掉 I2F，iq_slots4 让最多 4 个 slot 共享解码。
- [事实] H2c 中"shared-memory 行 staging 更慢、对齐读无效"的结论与 NInfer 一致，可以互相印证。
- [事实] fork 已有 astral_quantize_x_q8 和 q8_0/nvfp4 的 dp4a 路径（gemv.cu:522 附近），DP4A 的基础设施已经存在。

**可移植性**

- DP4A：[推断] sm_89 完全适用，但它是 C1，因为激活被量化为 int8（ties-away、half2 的 d/sum）。
- vector/matrix 分路：只影响宽度 ≥9 的调用。我们的 verify 宽度是 8（block 8），不涉及。prefill 的 int8 MMQ 也是 C1。
- 可单独借鉴的 C0 部分：MoE launch 合并（见 2.3）。我们当前的 swiglu、combine、共享专家都是独立 launch。

**收益与风险**

- [推断] IQ3_S 从 12.5 µs 到约 7 µs 量级是可能的，NInfer IQ4_XS 一层 gate_up 约 6.6 µs，但口径偏热。
- 风险是质量门：java 余量 0.23%。
- [待验证] 每步 iq3_s 的实际调用次数（nsys 给的是单次调用时间）。

### 2.2 Dense Q8_0 GEMV

**NInfer**

- [事实] q8_a16_rows.cuh：
  - 每个 warp 处理 R 行（≤8），每 512 输入一个相位，每 lane 16 个 code 直接进寄存器。
  - 无 I2F 解码（:63）：`__byte_perm(biased, 0x4B000000, 0x7660) - 8388736.0f`。
  - 8 个乘积不带 scale 累加，每组只乘一次 scale。
  - kMaxTokens=8。kQ8RowsTogether=4，即最多 4 个矩阵共用一个 launch。
- [事实] 在 4090 上，Q8 用 tensor core 在各宽度都慢 4–5%（:1462）。
- [事实] Q8_0 共享专家在 2–8 列时只量化一次 SwiGLU 输出：4090 上 343.25→345.03（:1605-1609）。

**fork**

- [事实] gemv<2>（gemv.cu:92-95）：每 lane 每次迭代用 uint2 读 8 个 code，转换写法是 `(float)(signed char)`（I2F），激活为 f32 float4，一个 warp 处理一行。
- [推断] 约 800 GB/s，已接近带宽上限。

**评估**

- [推断] 对大矩阵收益很小（<1–2%），因为已受带宽限制。
- 无 I2F 解码是 C0，前提是累加顺序不变（与 H2c 同一思路）。如果改成"8 个乘积不带 scale 累加、最后乘一次 scale"，会改变舍入，属于 C1。
- 真正可能有收益的是把小 Q8 矩阵合并进一个 launch（QSA qkvi、PLE k/v 等）以减少 launch 次数，C0。
- [待验证] 我们 verify（w=8）的 Q8 是否走 q8_0_mma。如果是，参照 NInfer 的结论，值得 A/B 对比 SIMT；但改变路径会改变数值，并影响 spec==plain 这一门。

### 2.3 Qwen4 模型实现（HC / router / GDN / QSA / PLE / 融合 / Graph）

| 项 | NInfer 位置与机制 | fork 现状 | sm_89 | 类别 | 预估 |
|---|---|---|---|---|---|
| L2 权重读前 | 见下文"L2 权重读前" | 无 | 适用（L2≥16 MiB 才启用） | C0 | [事实] NInfer +12–18%；[推断] 我们 5–15% |
| HC read/write | [事实] hyper_connection.cu:1-21：sm<90 下 read 为 4 个 launch（norm→down+inject GEMV→up+mix→write）；write_read 把上一步的 write 并入下一次 norm，FP32 stack 存储仍是舍入边界（hyper_connection.h:73-80）；Q8_0 HC 有专用内核 | [事实] 每半层 rms_groups 4.7 µs、mm(hc.dz) BF16 5.4 µs、hc_mix 6.6 µs、hc_inject，各自独立 | write_read 适用；cluster 版本仅 sm90+ | 融合为 C0；HC8 为 C1 | [推断] 省约 81 个 launch，约 0.1–0.2 ms/step |
| HC8 | [事实] GGUF 转换中 HC 一律按 Q8_0 行读（:40-42/:285）；5090 HC8 带来 +6% | BF16 HC 约 345 MB/step | 适用 | C1 | [推断] 省约 160 MB/step，约 0.2 ms（≈3%）；质量风险 |
| router | [事实] moe_route.cu:1-11/35：logits GEMV 一行一个 warp、按 16B 流式读；≤8 tokens 时选择逻辑在 GEMV 的最后一个 CTA 内执行（完成计数器），并列时取较低 index | [事实] router GEMV 与 router 选择分开（选择 6.6 µs×40，[待验证] nsys 的 "router" 是否就是选择 kernel） | 适用（staging 仅 Blackwell） | C0（选择规则一致时） | [推断] 约 0.15–0.25 ms/step |
| MoE | 见 2.1：三个 launch，共享专家放 side stream | [事实] rep_rows、gate_up、swiglu、down、shared_gu、swiglu、shared_down、moe_combine，约 8 个 launch | 适用 | swiglu 并入 gate_up 尾部、共享专家并行为 C0；定点求和为 C1 | [推断] 0.2–0.4 ms/step |
| GDN | [事实] gates 在 conv launch 内计算；三者合一已试过无收益（:1463） | [事实] conv_silu、gdn、gated_norm 分开 | 适用 | C0 | 小 |
| QSA 选择 | [事实] qsa_indexer.cu:1-8：decode 时每个 token 一个 CTA，每 64 blocks 打分；radix select；超过 4,096 blocks 时每 4,096 个 block 一个 CTA 先保留最优 512 个，由最后一个 CTA 汇总；grid 按 capacity 定尺寸，graph 可在任意位置重放 | [事实] qwen4.cu:520 astral_q4_idx_topk：grid 等于 query 数，单 CTA 做 4 遍全量直方图 | 适用 | C0（选出的集合与顺序相同） | [推断] 200K 时可能有 0.1–0.5 ms/step；[待验证] |
| QSA 准备 | [事实] norm、rope、KV append 合成一个 launch；indexer 链放在 side stream | [事实] attn_prep8、idx_prep、idx_select 分开 | 适用 | C0 | 小到中 |
| PLE | [事实] PLE 行投影放在 side stream | [事实] fp8_rows、key/value mm、ple_gate、ple_conv、add 全部串行 | 适用 | C0 | 小到中 |
| CUDA Graph | [事实] executor.cpp:1139-1142 有 decode_graphs 和 17 种 verify_graphs；bind_segments 约在 :7340 处分段捕获；decode 仅在 t==1、不需要 host、不在 verify 时使用 graph；prefill 走 eager | [事实] Qwen4 路径全 eager（session.rs:2041 launch 末尾 synchronize）；GraphExec 已有（crates/gpu/src/graph.rs:11/22），inkling/qwen35/dspark 在用 | 适用 | C0 | [推断] 取决于 GPU 空闲间隙，可能 0.3–1 ms/step |
| PDL | [事实] pdl_arch.cuh:32/42/56 全部包在 `__CUDA_ARCH__ >= 900` 内 | [事实] fork 也只在 cc≥9 时启用（gpu/src/lib.rs:263） | 不适用 | — | 0 |

**L2 权重读前**

机制：

- [事实] executor.cpp:6382-6420：每层开始时，在 side stream 上依次读：
  - 本层尾部：mixer 输出投影、MoE HC down/up、router、共享专家
  - 下一层头部：attention HC；GDN 层为 qkv/z/a/b，QSA 层为 q/k/v/index/gate
- [事实] moe_expert_prefetch.cu:140：每个 32B sector 读一个字，使用 __ldcg。
- [事实] moe_expert_prefetch.cu:148-162：read_ahead_kernel 每 4 行轮询一次 turn 字，让较晚的 launch 让路。
- [事实] 4090 上 32 个 128 线程 block 有 +12–18%，64 个 block 反而 −17–26%（moe_expert_prefetch.cu:119）。
- [事实] 预算为整块 L2。Gemma4 在 4090 上 276.1→301.0（weight_read_ahead.h:20）。kWeightReadAheadColumns=2（:28）。

fork 现状与移植成本：

- [事实] fork 的 FFI 中没有 cuStreamWaitEvent，只有 cuEventRecord 和 cuStreamCreate（gpu/src/sys.rs:118/123）。需要补 event wait、side stream 和一个小 kernel，再在 layer_forward 中按层给出 span 列表。

风险：

- 与主流抢 SM 和带宽（block 数必须调优）。
- eager 模式下每层多 1 个 launch。
- 仅在 decode/verify（≤8 列）时启用。

### 2.4 投机解码

**NInfer**

- DFlash2：
  - [事实] 5 层 local、block 宽 K+1≤16，用 top-16 候选选择器（dflash2.h、docs/maintainer/dflash.md:384-424）。
  - [事实] Qwen4 drafter 的特征是 attention_read（第 l+1 个 block 的 attention 读）。在 3090 上，code/AIME 每轮保留 token 数为：
    - mean of streams：2.47 / 4.26
    - attention_read：3.95 / 5.89
  - [待验证] 我们的 draft 特征口径（fork dflash2.rs/draft.rs）是否与此一致；不一致时，接受率差距可能很大。
- floor 截短：
  - [事实] executor.cpp:9100-9110：在第一个 confidence ≤ draft_min_p 的 draft 处截断 verify extent。
  - [事实] MTP 链可以用 conditional graph node 在 GPU 上提前停止，4090 上 287.7→332.1（:868-878）。
- 默认配置：
  - [事实] MTP 2 drafts、floor 0.5，加上 lookup-ngram 8（≤7 tokens），见 :883-890。
  - [事实] DFlash2 在 3,965–65,130 tokens 区间输给 MTP（:1020-1023），在 261,666 tokens（host 专家）时略胜。
- [事实] 多请求 batch 按"期望 tokens/秒"选择宽度（:1612-1619），与单请求无关。
- [事实] 试过但未采用：
  - 按轮切换 MTP 和 DFlash2：最多 +4.6%，被维护两套状态的 3–4% 成本抵消
  - 32K 行 proposal head：无收益（:1460-1462）
- [事实] 接受、提交和状态：
  - accept 在设备上完成（speculative_round.h:91-142）。
  - 提交 N 个 token 时，KV、GDN Fold、计数器和 frontier 一起推进；GDN Fold 用的就是该 verify block 的记录，不重算（dflash.md:275-289）。

**fork**

- [事实] qwen4engine.rs:185-210 的流程：host 端依次执行 propose → verify_greedy → take_while → commit。
- [事实] draft.rs:397 df2_select 的 cap 为 0.0，算出的 `chance` 不导出；verify 始终覆盖全部 block−1 个 draft。
- [事实] 部分接受时 state-only commit（session.rs:1248，LQ-PW05），思路与 NInfer 的 Fold 记录相同。

**可移植性**

- [推断] floor 规则的 host 端改动很小（读回 chance 后决定 verify 长度），是 C0：greedy 只改变 verify 的长度，不改变 target 的 argmax。前提是我们的 verify 在不同宽度下数值不变；[待验证] w<8 时 spec==plain 是否仍成立（gate_up 在不同宽度可能走 launch_ids/grouped/sorted/mma 不同路径）。
- [推断] lookup-ngram（prompt lookup）是纯 host 实现，C0。对复制、改写类任务收益很大：3090 copy 2K 为 497 vs 266 tok/s（qwen4-35b-a3b.md:897-905 一带）。是否值得做，取决于目标负载。

**收益与风险**

- [推断] 我们 spec 的加速比（1.71×）高于 NInfer DFlash2 的 1.31×（65K），说明 verify 宽度的边际成本较低。floor 的收益上限要用 verify(w) 曲线加上 chance–接受校准离线估出，与 GPT 计划 NX-03 一致。NInfer 的规则可以作为第一个候选：k∈{4,6,7} × floor∈{0.5,0.6,0.7}。

### 2.5 长上下文与 KV

- KV 格式与驻留：
  - [事实] NInfer 默认 INT8 KV。--kv-resident auto 时，device 专家下 32,768 个位置的 block 常驻设备，其余流式加载（qwen4-35b-a3b.md:1062；executor.h:93-100）。
  - [事实] 4090 上 261,666 tokens + device 专家：plain 可以跑，MTP 会 OOM（:1025）。
- [事实] prefill_chunk 默认 2048（executor.h:49）；文档中 4090 的 prompt-length 表使用 1024 chunk。
- [事实] NInfer 4090 从 133 到 261K tokens，plain 从 4.79 ms 变为 5.63 ms（+0.84 ms）。我们从 a1 到 204,800 是 +1.9 ms。
  - [推断] 差距的一部分来自 idx_topk 单 CTA（2.3 节），一部分来自 pooled key 打分。打分读取 FP32 [128, nb]：每个 QSA 层约 26 MB，10 层约 0.26 GB/step，NInfer 也同样要读。
  - [待验证] 在 204,800 用 nsys 看 astral_q4_idx_score/_topk 的耗时。
- [推断] prefill 3.54k vs 8.2k tok/s，主要差在专家 int8 MMQ 和 tensor-core attention 上。这部分属于 C1，或者是大改动，不建议插入当前计划。

### 2.6 公开 4090 数据（口径警示）

见第 1 节表格。要点：

- NInfer 不同 build 的数据不可混用：read-ahead 在 2026-12-07 合入，prompt-length 表来自旧 build。
- 资产差异：UD-IQ4_XS 每 token 读取量约 2.2 GB，H-S 约 2.9 GB（[推断]）。
- KV 格式（INT8/BF16 vs FP8）与 prompt 集都不同。
- 最接近同资产的对比是 3090 IQ3_S。用它做"下限对照"（3090 带宽 936 GB/s、L2 6 MB，均不优于 4090）比直接对比 4090 UD-IQ4_XS 更可靠。

### 2.7 looped-qwen（简述）

- [事实] Looped Qwen4-35B-A3B 把 12–27 层每个 token 跑 3 遍，adapter 有 12.8M 参数（docs/looped-qwen.md:665-680）。
- [事实] 3090 code prompt：无 draft 100.6/97.4 tok/s（IQ2_S/IQ3_S），基座为 180.9/174.1，约 0.56×。
- [推断] 对我们的意义：
  - 跨 pass 重读同一批权重，正是 L2 读前和 graph 的受益场景。
  - 没有发现 NInfer 为 loop 做的专门内核优化。
  - 与 GPT 计划 :629 的"跨 pass 权重缓存先证明复用距离"一致。

## 3. 移植候选排序（收益/成本）

| # | 项 | 类别 | 成本 | 预估收益 | 证据 |
|---|---|---|---|---|---|
| 1 | L2 权重读前（side stream + __ldcg + turn 让路，32×128 blocks） | C0 | 中：FFI 补 cuStreamWaitEvent、小 kernel、每层 span 表、调优 | NInfer 4090 +12–18%；我们 [推断] 5–15% | moe_expert_prefetch.cu:106-162/119；executor.cpp:6382-6420；qwen4-35b-a3b.md:1265-1270 |
| 2 | QSA idx_topk 按 4,096-block 分片选择 | C0 | 低：单 kernel，可用现有 oracle 逐位对拍 | 200K 时 [待验证]，可能 0.1–0.5 ms/step | qsa_indexer.cu:1-8；fork qwen4.cu:520 |
| 3 | DFlash2 confidence floor 截短 verify（复用 chance） | C0（需复核 spec==plain） | 低 | [待验证]：取决于 verify(w)；NInfer +31% 是上限参考 | executor.cpp:9100-9110；qwen4-35b-a3b.md:849-852；fork draft.rs:397 |
| 4 | Launch 融合：router 选择进 GEMV 的最后 CTA；hc_inject 并入下一 rms；swiglu 进 gate_up 尾部；共享专家 side stream | C0（保持累加顺序） | 中 | [推断] 合计 0.4–0.8 ms/step | moe_route.cu:7-8；hyper_connection.h:73-80；moe_experts.h:163 |
| 5 | Qwen4 decode/verify CUDA Graph | C0 | 中高：QSA 按位置变化的 chunk 循环要改成按 capacity 定尺寸、PLE 的 host 输入、失效规则 | [推断] 0.3–1 ms/step，先测空闲间隙 | executor.cpp:1139-1142/~7340-7470；fork graph.rs |
| 6 | IQ×q8_1 DP4A（含 Q8Sink 顺带量化） | C1 | 中 | [推断] 专家部分可能 −30–40% | ggml_bridge_vec.cuh:836/933；q8_1_value.cuh:24-47 |

另有低成本可选项：lookup-ngram（C0，依赖负载）、小 Q8 矩阵合并 launch（C0），以及 HC8（C1，约 3%）。

## 4. 不适用项

- PDL / griddepcontrol：只在 sm90+ 生效，4090 上不编译（pdl_arch.cuh:32-58；fork lib.rs:263 同样限定）。
- HC 的 cluster 两 launch 形态：依赖 sm90 cluster（hyper_connection.cu:17-21, 807-949）。
- Blackwell 专属：router 输入 staging、Q8 8 行 block、kWeightReadAheadColumns=8、NVFP4 W4A4 激活。
- host/disk 专家、expert DMA、多卡和 pipeline stage、batch 宽度选择：H-S 是单卡单请求、device 专家。
- n-gram 表的 disk/page cache 读取：只在 host/disk 场景有意义；我们的 PLE 行已经在设备上。
- 已被 NInfer 在 4090 证伪、不必再试的：
  - shared-memory 行 staging（与 H2c 结论一致）
  - ld.global.cs
  - Q8 全宽度 tensor core
  - GDN 三合一 launch
  - 统一 L1/smem 划分

## 5. 需要在 4090 上验证的问题

1. nsys（a1 / 65,536 / 204,800）：每步 GPU 空闲间隙总和，以及 launch 数，决定 graph 和融合的上限；204,800 时 astral_q4_idx_topk 和 _score 的耗时；"router 6.6 µs" 对应哪个 kernel；每步 iq3_s 的调用次数。
2. 读前原型：side stream 用 32×128 blocks 做 __ldcg 读前，对比 a1 / 65K 的 ms/step 和输出逐位一致性；block 数扫 16/32/48。
3. verify(w) 曲线（w=1..8）与 chance–接受校准：离线估算 floor∈{0.5,0.6,0.7} × k∈{4,6,7} 的期望 ms/token；并确认 w<8 时 spec==plain 仍逐 token 一致。
4. idx_topk 分片版本与现版本逐位对拍（kept 集合与顺序），以及 200K 时的收益。
5. 若推进 C1：先只量化专家激活（q8_1），跑 H3 的 java 等门，确认余量是否够用。

## 6. 与 GPT 计划（Qwen4_4090_NInfer_Execution_Plan_20261208.md）的对照

- 一致之处：
  - PDL 排除（计划 :422）
  - DP4A 归为 C1（NX-05）
  - 9–64 tokens 的 vector/matrix 分路规则（NX-06）
  - Graph 按 host 间隙决定范围（NX-07）
  - 动态 k 先做离线上界（NX-03）
- 补充：
  - 计划没有提到 L2 权重读前（本文第 1 名）和 QSA 选择分片（第 2 名）。
  - NX-03 可以直接以 NInfer 的"第一个 ≤floor 的 draft 截断"规则作为第一个固定策略候选，并引用 4090 的"7 drafts 无 floor ≈ plain"数据作为动机。
