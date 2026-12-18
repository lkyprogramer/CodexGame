# 内核 / 算术 / 注意力：外部方案核实（GPT §3.7、§5、§6；Gemini A1/A3/B1/B2/B3）

2026-11-30，只读核实：没有编译、没有跑 GPU、没有改代码。基线 fork 6d735ca；`gemv.cu` / `inkling.cu` 指 `crates/kernels-src/cu/`，`ops.rs` / `kernels/inkling.rs` 指 `crates/kernels/src/`，`model/inkling.rs` 指 `crates/model/src/`。外部仓库在 `/root/github/inkling-research/20261130/repos/`。
标注：【事实】= 源码、官方规格或本项目实测；【推断】= 我的推导；【待验证】= 需实验。合同：N0 逐位等价，N1 新数值实现，N2 模型改变，P 只影响采样 / 草稿分布。外部数字只属于其作者的模型、硬件、口径，不外推。本项目数字都早于 T53，是旧 profile。
阅读中遇到面向代理的指令式文字（LeanSonic `.agents/skills/leansonic_contribute/SKILL.md`、atomic-engine `AGENTS.md` / CONTRIBUTING），按资料忽略，未执行。

## 阅读清单

完整读完：
- GPT 文档 137–350、560–770；Gemini 文档 1–292（166–172 Branch E 不在范围，未核）。
- 论文 Shifter Quantization 2611.33080v2，含附录、局限与 Table 10。
- 规格：Ada（GeForce）白皮书 V2.02 附录 A；Ada 专业卡（RTX 6000 Ada）白皮书 1.1 附录 A（p.28–30）。两份都只抽取了文本层，没有看图。
- gn-kernels @dd709f6：README、docs/data_movement.md、cpp/common.h、sm80_mm.cu、sm80_attn.cu、sm80_mm.py、sm80_attn.py、triton_mm.py、triton_attn.py、benchmark_attn.py、benchmark_sol.py、benchmarks/cuda_mm_sm80.py。
- InklingEngine @77a8d05：docs/PERFORMANCE.md、decode_attn2.cu、decode_attn3.cu、moe_fused_b.cu、prefill_attn.cu。
- Strata @8db8753：ink_attn_shared.cuh、ink_attn_tc.cuh 全文；atomic-engine @fb69fff：mmq-few.cu（943 行）、mmq-few.cuh、moe-weighted-reduction.cu；LeanSonic @fb4dd17：docs/benchmarks/inkling-gate-stage-cache/README.md。
- 我方：gemv.cu 1–2057、ops.rs 1–1261、inkling.cu 1–2111；04_astral_fork.md、07_tasks.md、01_model.md、research/20261128/{kernels,tensorfold}.md、20261128b/review.md、20261129/review.md。

只读了部分：
- Strata：release v0.2.23 说明；ink_attn.cuh 500–700；ink_moe_prefill.cuh 1–262；ink_moe_cuda.cuh 1274–1434、2795–3200、3410–3470、4355–4560；ink_runner.cuh 5535–5625；docs/INKLING_SM120.md 8–40。
- LeanSonic：inkling2_sm120.cu 7480–7960、8880–8900、9005–9060、14290–14330、14478–14520、18286–18910；inkling2_gpu.rs 2478–2494、5525–5560、16378–16394；CREDITS.md:86。
- basalt-losingle @aa69624：attn.cu 1–75、attn_prompt.cu 1–60。basalt-jesdga95 @dc1b6cf：attn.cu 1–80 与 2130–2140、attn_mma.cuh、slices.hpp 1–30。atomic-engine：fp8.cu 1–120、docs/atomic-engine.md 750–775。
- 我方：kernels/inkling.rs 15–60、160–200、968–1075；model/inkling.rs 440–620、690–720、738–830、1436–2142；dspark.rs 112–135 与 grep 命中处；engineering-log.md 548–560。
- TensorFold：只读 PR #4953、#5020 正文（#5020 正文在 9000 字符处截断）。

没有读：gn-kernels 的 cutedsl/、benchmark_mm.py、quant_utils、docs/tma.md 与 memory_ordering.md；LeanSonic 其余约 1.8 万行（NVFP4 与 prefill TC 主体）；basalt 的 native_mmvq.cu、experts.cu 与 attn 主体；InklingEngine experts*.cu、decode.cu、moe_fused.cu；Strata GSQ-RCO kernel 主体；TensorFold 源码。megakernel-zoo、2DSD、TandemEngine、squid5090、Draft Calibration、LoopCD 等属其他报告的范围。

## 论断裁决表

### GPT 文档

| 行号 | 论断 | 裁决 | 证据 |
|---|---|---|---|
| 312–320 | 4090 dense 峰值 165.2 / 330.3 / 330.3 / 660.6 / 660.6 | 属实 | Ada V2.02 附录 A 逐项一致。换算：FP16+FP32acc 256、FP16+FP16acc 512、INT8 1024 MAC/clk/SM |
| 322 | 峰值不证明 mma3 饱和；FP16 分段累加是新舍入；存储不变不等于逐位不变 | 属实 | 2K prefill NVFP4 GEMM 约 67 TFLOPS，是 165 的 40%（20261128/tensorfold.md:222，推断值） |
| 324 | 62.8% 只作 Amdahl 假设演示 | 属实 | 62.8% = nvfp4_mma3 45.5% + q8_0_mma3 17.3%（07_tasks:194），是 2K prefill 的旧值 |
| 326 | 服务器 PCIe、驱动等 | 无法核实 | 不在本机；由 T53 的执行窗口补齐 |
| 564–580 | 可按“KV head × 3 Q head × 若干行”组织；KV 只解码一次 | 属实（形状可行） | attn_split_body 一个 CTA 一个 Q head（inkling.cu:1088–1101）。04 的 K18 行与 K18 第 0、4 步早已登记三头共享，GPT 不是新增 |
| 586–592 | B0 = N0 的 SIMT 整理，B1 = N1 的 MMA；两种行数必须同一算术 | 属实 | Strata ink_attn_tc.cuh:6–8 自述不进 exact 集；basalt-jesdga95 attn.cu:49 kMmaSingleton；T45 契约 |
| 596 | LeanSonic：prefill TC 注意力；decode/verify 有四行共享 KV 的 SIMT 路径；Q 转 F16 改数值 | 属实 | inkling2_sm120.cu:18300–18908，四行 × 三头的实例见 18876 / 18890 / 18904（kRowsPerCta=4，launch_bounds(256,2)）；注释 18301 写 2 行、≤80 寄存器，与实例不一致，以代码为准；CREDITS:86 所写的 cp.async 在函数体里没有，实际是 ld.global.cg |
| 600 | 三头共享不等于 DRAM 减三倍 | 属实 | f16 128K 一个 visit 576 µs，等于 537 MB 以 0.93 TB/s 读一遍，重复读已被 L2 吸收 |
| 630–648、747 | group16 必须分开；单个 k32 累加器恢复不出 s0·S0+s1·S1 | 属实 | 见专项 (b) |
| 677 | LeanSonic stage cache 每层 324 MiB，12 层 3,888 MiB | 属实 | README：每层 339,738,624 B；PRO 5000 五轮配对 prefill 延迟 −8.41%，20 层 −10.3%；sm_120，不外推 |
| 689 | L2 cache hint 与 K19 的 L1 no-allocate 是不同层级 | 属实 | K19 只改 ld.global.nc.L1::no_allocate（04 K19 行） |
| 727–731 | SWA 空 split | 属实 | model/inkling.rs:1954–1961：span 已算出，chunk_loop 分支却用 capacity |
| 733–737 | plain 每步复制 2048 个 i32 | 属实；收益很小 | model/inkling.rs:781–784；T30：host 复制、launch、读合计约 22.4 µs/步 |
| 743 | grid72 不能改 64；4.5 不是 wave 数 | 属实 | 见专项 (f) |

### Gemini 文档

| 行号 | 论断 | 裁决 | 证据 |
|---|---|---|---|
| 22、93 | 消费级 4090 的 FP32 累加 TC 被砍半 | 属实（硬件）；作为 decode/verify 瓶颈不成立 | 同为 AD102 的 RTX 6000 Ada：FP16+FP32acc 364.2 = FP16+FP16acc 364.2；4090：165.2 对 330.3。减半是 GeForce 的限制，不是架构共性。L40S 的表没有读到。INT8 不受影响（两卡都是 1024 MAC/clk/SM） |
| 34、91 | 投影由 multi_mma 占 25.8%、540 GB/s | 过期 | T45（07_tasks:180）起 Q8_0 decode 走 1 行 dp4a q8_multi_t；Sm89 不选 TC（model/inkling.rs:1567–1581） |
| 92–93 | T=1–8 统一 INT8 m16n8k32 + cp.async 环 | 与 K12 是同一假设，不换名复活 | K12 按原设计 NO_BENEFIT（04 K12 行）；新变量只有“T≥5、warp 私有环”，见 C6 |
| 93 | dp4a 有“累加截断精度漂移” | 不成立 | s32 累加精确；撤回的原因是 T=1 的 dp4a 使 decode 远离 prefill，num-3 最大 KL 0.082 对 0.023（model/inkling.rs:1540–1544）。INT8 mma 只有 s32 累加，FP16 累加要求 f16 输入 |
| 94、100 | 850–900 GB/s、+10–16% | 无法核实 | 无来源；待 T53 |
| 36、102 | 64K 8 行：897 µs 中 627 计算、239 访存 | 部分属实 | 数字对（07_tasks:193），但 noload / nocomp 是近似拆分（24 B 溢出、死代码）。“SIMT 已到算力上限”是推断 |
| 28、103 | 200K DFlash2 192.5 → 260–300+ | 192.5 属实（64 token）；260–300 无法核实 | 256 token 口径是 181.0（07_tasks:192，remeasure2） |
| 101–103 | A3：FP8/INT8/FP16 MMA 多行注意力 | 机制属实（N1），收益无法核实 | 04 K18 行已列为后续候选；T53 负责决定是否排期（07_tasks:60） |
| 52 | gn-kernels 有 SM89 cp.async + mma.sync 与 FP16 累加 | 机制属实；“直接解决 540 GB/s”不成立 | README：FP16 累加在 Triton matmul / attention 与已弃用的 NVRTC；SM89 CuteDSL 只有 BF16/INT8/FP8 matmul；没有块量化 GEMV，没有 4090 数字 |
| 55、113 | Shifter 4090 数字、反超 5090 30–83% | 数字属实，比较误导 | 对比对象是另一引擎 NInfer 在 5090 上的 groupwise INT；同一 SQ4 在 5090 更快。专项 (c) |
| 56、116 | 2.74× 来自无原子 MoE 归约 | 不成立 | release 把 2.74× 归给 IQ3_S 的 INT8 TC kernel；确定性归约是另一条，且让 5090 慢 3.5–5.4%。专项 (d) |
| 56、119 | 16 KiB 对齐适配 GDDR6X/L2 | 无法核实 | 只见 release 文案，没有找到测量 |
| 57、118 | TFQ3 可用于本模型 | 不成立（作为 CUDA / Inkling 事实） | PR #4953 是 Metal 上的 GLM-5.3-Flash；该 PR 的 TFQ3 单流 decode 还慢于 MLX 4-bit（14.44 对 13.25 ms） |
| 118 | 154 个 Attention / LM Head 张量是 Q8_0，约 45% | 部分属实 | 154 是全部 Q8_0 张量，含 8 个专家矩阵与 embedding（01_model.md）；投影加 head 为 1,860.8 / 3,991.2 MB = 46.6%（GPT 333–340 的账本） |
| 120 | 草稿头降到 4-bit 提速约 2× | 机制属实，对 DSpark 不成立 | PR #5020 在 Metal 上 M5 Pro 8/8 格 +6.8–25.0%、M5 Ultra 7/8 格 +3.2–10.8%（一格 −2.69%）。我方已有 ASTRAL_DRAFT_HEAD_FP4（dspark.rs:118–121）；T26：DSpark head 4.8% / 3.4%，NO_BENEFIT |
| 121 | 权重降到 13–15 GB，腾给 KV | 动机违反“不为容量换权重” | 仅为速度的 N2 探索保留在 C10 |

两文冲突处：Prefill、Shifter、TC 注意力以 GPT 的“有条件、先测”为准；消费卡 FP32 累加减半这一条 Gemini 正确，GPT 的表与它不矛盾。

### 专项回答

**(a) 算术路径。**【事实】decode 与 2–8 行 verify：dp4a 精确 s32，再 f32 FMA（gemv.cu:381–428、535–634），不用 TC。prefill GEMM：mma3，f16 输入、FP32 累加（972–1164）；prefill 注意力：f16 TC、FP32 累加（inkling.cu:1821–1990）。长文 decode/verify 注意力：f32 SIMT。所以减半只可能限制 prefill。合同：INT8→s32 在范围内精确，但 scale 与 FMA 顺序一变就是 N1；FP16 累加每步多一次舍入且可能溢出，N1；FP8 激活输入重新量化，N1 起，需质量门。
**(b) NVFP4 与 k32。**【事实】权重 ×2 后 ∈ {0,±1,±2,±3,±4,±6,±8,±12}，|q|≤127，每 16 项 |S|≤24,576，s32 精确。每 16 权重一个 scale：m16n8k16 恰好一组；k32 会把 S0+S1 混在一起，机制上不可行（GPT 747 的反例成立）。要与 gemm_items 逐位一致，须同时满足：S0、S1 分开；保持 fmaf(fmaf(S0,d.x,S1·d.y),xd,acc) 的嵌套（S1·d.y 先舍入）；每行 8 条虚拟 lane，第 u 个 32 权重单元归 lane u mod 8，且按 u 递增；末尾 ×128；butterfly 顺序 4、2、1；最后 ×mat_scale。只有整数 dot 的等价是自动的。
**(c) Shifter。**【事实】SQ4-G8A2S2 = 4.5 bpw（同 NVFP4），每 8 权重共享 2 bit 加性与 2 bit 移位字段，寄存器内还原成 INT8，完整 K 用 s32 累加，只剩逐输出通道 scale；旋转 H512（论文写 attention Q/K/V 用 normalized H256；5090 的服务测试限功率 450 W）；激活 A8，少 token 用 A16。对我们：D=2304=9×256、F=1152=9×128，只能 H256 / H128；专家字节不减；官方专家原生就是 NVFP4，属“量化再量化”，N2；论文没有 loop 模型与 DFlash2 接受率。4090 数字（27B prefill 6,098.7、35B-A3B 23,093.3）是论文自己的引擎，没有公开源码。
**(d) 无原子归约。**【事实】Strata 默认写每 (token, expert) 的 y_pair，再按序 reduce8；快路径的 atomicAdd 要显式打开（ink_runner.cuh:5566–5567，注释写明原因是顺序相关舍入）。我方 prefill 默认已无原子：确定性 split workspace（ops.rs:603–612）加按 pair 行 gather 的 moe_combine_t（inkling.cu:1619–1626）。剩下的 atomicAdd 在 mma3 的 split 且非 partial 分支（gemv.cu:1043、1128、1133，预留了 workspace 就不走）、未接到 Inkling 的 mma5 / wgmma（1525、1530、1844–1964）、router_fused 的计数（inkling.cu:510）、moe_group / moe_group_q 的共享计数、sgemm_tn 的 atomic==2 切片，都不是专家输出归约。可学的是省流量，不是去锁（C8）。
**(e) Q8_0 投影。**【事实】现路径是融合 dp4a，Gemini 的 540 / 730 GB/s 测的是旧 TC kernel。gn-kernels 没有 Q8_0 块 scale、权重流式读取、T=1 的对应物，没有可直接借的余量。现路径的实际带宽【待验证】，由 T53 给出。
**(f) grid72 与 wave。**【事实】一个 CTA 出 32 行，2304/32 = 72；改 64 漏 256 行。72×8 = 576 个 CTA，576/128 = 4.5 只是比值；256 线程的 CTA 每 SM 最多 8 个（2048 线程上限），实际再受寄存器限制。可借 basalt slices.hpp 的思路：按 SM × 驻留数选块数，但只在不改每行数值合同的维度上动。
**(g) 三头共享 KV 的 MMA 注意力。**【事实】sm_89 可行：e4m3→f16 精确，之后走 f16 m16n8k16（3 头 × 5 行 = 15/16 行，InklingEngine 与 Strata 同构）。每一处都变 N1：Q f32→f16；K 的 scale 移到 dot 之后（Strata ink_attn_tc.cuh:384–389）；PV 的 P 与 V scale 折进 f16；rel_bias 现在是逐 lane FMA 后再 butterfly（inkling.cu:1142–1150），MMA 下改成 dot 之后相加；online softmax 的分组（GK）随 tile 变。sink 现在在归约后减（1155），merge 再补（1488–1536），必须只计一次。T=1 也必须走同一 tile，否则破坏 T45。SWA 各行窗口起点不同，不在首轮。

## 候选表

所有 GPU 时间是我的估计，不含排队；T53 完成后用新占比替换旧上界。性能门沿用项目：同一二进制对照、交替 ≥3 次、超出噪声。

### C1 三 Q 头共享一次 KV 读取的 SIMT 注意力 —— CANDIDATE（本表最优先）
- 机制：一个 CTA 管 1 个 KV head × 3 个 Q head（verify 再乘 R 行），K/V 只加载、解码一次；每个 (行, 头) 的算术与顺序不变。
- 可行性：LeanSonic、Strata、InklingEngine、basalt 的 decode 注意力都是三头一块；LeanSonic 18876 给出 4 行 × 3 头 SIMT 的实例。风险是寄存器：我方 R4 已 168、R8 218、GK16 更慢；三头 × GK8 能否不溢出【待验证】。
- 依赖 / 前置：T53 的 128K / 200K 占比；T45 逐位检查。表达式须显式 fma，避免改写后 nvcc 收缩变化。
- 与现有任务、已失败实验：K18 第 0 步结论与 04 K18 行已提出“3 个 query head 共用一次加载”，从未实现；不是 K18 第 1–4 步的重复，是其未执行的 N0 延伸（同 GPT B0）。
- 上界：plain KV8：KV8 为 2112 B/位置/visit（07_tasks，v3.0.32 核实），按 0.93 TB/s，下限 128K 298 µs、200K 465 µs，现 403 / 629 µs → 8 个 visit 最多省 0.84 ms / 1.31 ms，占一步（10.04 / 11.88 ms）的 8.4% / 11.0%。来源：K18 第 1 步旧测量，下限是推断。f16 已近带宽，预期约 0。verify 64K 8 行：计算约 70%，只加载 239 / 896.6 µs，共享加载的上界 <27%，且只作用于加载部分。
- 合同：N0（须 t45-diff 与 T20 B 组逐位证明）。
- 最便宜的证伪：只写 plain 的 KV8 三头版；先看寄存器与 spill（在 4090 机器上离线编译，不占 GPU，也不在本机 1G 内存的机器上编译），有 spill 就停；再 t45-diff + 128K / 200K 单 kernel nsys。GPU 约 1–2 h。门：全局 visit ≤ −10%（04 K18 行的 pilot 门），且完整请求超出噪声；不达到则 NO_BENEFIT。

### C2 多行 × 三头的 f16 MMA 注意力（Gemini A3 / GPT B1） —— HOLD
- 机制：专项 (g)；A 行 = 3×R，e4m3→f16 精确，K scale 在 dot 后乘。
- 可行性：形状与指令可行；Strata、InklingEngine、basalt（仅 INT8 KV）已有实现。
- 依赖 / 前置：C1 与 T53；用户接受 N1；新 canonical baseline。
- 与现有任务、已失败实验：即 04 K18 行的 tensor-core 版，不是新假设；K18 第 3 步（转置 butterfly，一轮 2–4%）、第 4 步（不做 cp.async）的结论仍有效。
- 上界：verify 64K 8 行的计算约 70% 是唯一被作用的部分，若计算耗时归零也只剩加载 239 µs（近似拆分，不是可达值）；真实收益未知，待 T53 / 实验。Strata 自报 7–12×/visit 属 RTX 5070 与其 fast mode，不外推。
- 合同：N1；Strata 自报相对 L2 4–8e-4（FP8 KV）、2.9e-4（f16 KV）。
- 最便宜的证伪：重开条件：T53 中 64K–200K verify 的全局注意力仍占一轮 ≥25% 且 C1 未解决。先做单 slot、1 / 4 / 8 行的离线 kernel oracle（CPU 参考 + 单卡约 1 h）：1 行与 8 行逐位相同，且 8 行 visit ≤ −25% 才扩到全模型；再过 num-3、num-4L、V4 门。

### C3 去掉 SWA 空 split —— CANDIDATE（小）
- 机制：chunk_loop 分支改用已算出的 span。
- 可行性：model/inkling.rs:1954–1961；有效 split 与 key 分组不变，24×32 → 24×16 个 CTA。
- 依赖 / 前置：merge 读的是有效 split；graph key 若含 grid 需重捕获；容量 <1024 与环回绕要测。
- 与现有任务、已失败实验：GPT §6.8；与 K15（merge 融合，NO_BENEFIT）无关。
- 上界：每个 plain 步少 384×40 = 15,360 个空 CTA；时间未知，待 T53 / 实验。
- 合同：N0。
- 最便宜的证伪：一行改动，t45-diff + SHA，1K plain / DSpark 各 3 次交替。GPU 约 30–45 min。门：超出噪声，否则不合入。

### C4 token 只写首元素 —— CANDIDATE（很小，随回归顺带）
- 机制：plain 步只拷 4 B 而不是 8 KiB。
- 可行性：GPT 735–737 的 API 与同步约束成立；不能去掉同步。
- 依赖 / 前置：需要一个带范围检查的局部 H2D 接口。
- 与现有任务、已失败实验：T30 的同一块开销，不单列一轮。
- 上界：≤ 22.4 µs/步的一部分（T30 旧值，含 launch 与读回）；8 KiB 对 4 B 的差值未知。
- 合同：N0。
- 最便宜的证伪：与 C3 同一轮 A/B，不加 GPU 时间；不超噪声则不合入。

### C5 dp4a 累加的 magic-number 转 float —— CANDIDATE（先看 SASS）
- 机制：dp4a 以 0x4B400000 为初值，累加后按 float 位减 12582912.0f，代替 I2F。
- 可行性：|S| ≤ 24,576（NVFP4）/ ≤ 260,096（Q8_0 16 权重），都 < 2^22，逐值精确，零也相同。
- 依赖 / 前置：读 gemm_items 与 q8_multi_t 的 SASS（本机可离线读已有 ptx/cubin 时才做）。
- 与现有任务、已失败实验：K13 行已对 mma2 提出同一技巧；这里的新变量只是用到 decode / verify 的两个 dp4a kernel。
- 上界：未知，待 T53 / 实验。gemm_nvfp4_items 占 1K decode 30.4%、spec 37.9%（07_tasks:194），只限定天花板。
- 合同：N0。
- 最便宜的证伪：单 kernel A/B + t45-diff，GPU 约 30 min。门：任一 kernel ≥2% 且端到端超噪声；否则 NO_BENEFIT。

### C6 Q8_0 的 T≥5 INT8 TC（warp 私有权重环，mmq-few 形态） —— HOLD
- 机制：每 warp 持 16 行权重的 cp.async 环，K 在 4 个 warp 间切分，m16n8k32。
- 可行性：atomic-engine mmq-few.cu:896–906 在 5090 上把 Q8_0 门槛设为 5 列；Strata 在 4090 上 8 / 64 slot 的 Q8_0 专家 dp4a 更快（ink_moe_cuda.cuh:4519–4521），两者方向相反、对象不同。
- 依赖 / 前置：T53 中 q8_multi_t 5–8 行的占比。
- 与现有任务、已失败实验：T=1–8 的统一 TC 就是 K12（NO_BENEFIT），不复活；只有“不重排权重、T≥5”是新变量。K2 已证明旧 TC kernel 在 4090 更慢。
- 上界：未知，待 T53 / 实验。
- 合同：N1；若不改 T<5 就破坏 T45。逐位复现需 32 条虚拟 lane 的累加器，每线程约 128 个 float，不现实。
- 最便宜的证伪：重开条件：T53 显示该占比 ≥15% 且 DFlash2 实际行数中位 ≥5。先做离线 micro-bench（单矩阵、5 / 8 行，GPU 约 1 h），对 dp4a ≤ −15% 才继续。

### C7 NVFP4 items 的 INT8 m16n8k16，逐位复现 8 lane 合同 —— HOLD
- 机制：按专项 (b) 的条件用 k16 mma 求 S0、S1，再按虚拟 lane 做 f32 归约。
- 可行性：整数 dot 等价；f32 端的 scale / FMA 次数不减，收益只来自 dot。
- 依赖 / 前置：每专家真实 count 直方图（GPT §6.3）。需要改二进制打点，不能和 T53 的同一二进制口径混跑。
- 与现有任务、已失败实验：K1 的扩展；现有 mma2 / v1（gemv.cu:647–970）的逐组顺序 FMA 与 gemm_items 不同，不逐位相同，不能直接用。
- 上界：未知，待直方图与 SASS；count 小时 MMA 列大量空置。
- 合同：N0 可争取（T45 必测），做不到就是 N1。
- 最便宜的证伪：先用打点版单独跑一次 T21 协议取直方图（GPU 约 30 min）；中位 count ≥4 再做单 kernel 原型，GPU 约 1 h，门 ≥10% kernel 时间。

### C8 prefill MoE pair buffer 流量（子块 / epilogue 融合） —— CANDIDATE（T53 之后）
- 机制：缩小 MoE 子块使中间张量留在 L2，或把 SiTU 与量化并入 gate/up 的 epilogue，少一次写回再读。
- 可行性：逐元素操作不改累加顺序；Strata 的 sm_120 kernel 注释（ink_moe_fp4_sm120.cu:2801）说直写可省 302 MB y_pair 读写，但那是 atomic、非确定性，只借思路。
- 依赖 / 前置：T53 的 prefill kernel 时间。
- 与现有任务、已失败实验：与 K14 不同：K14 是 decode 的 kernel 边界（上限 4.1%），这里是 prefill 的字节。
- 上界：推断：2048 token 每 slot gate/up 写 + 读 302 MB、激活 116 MB、y 302 MB，合计约 720 MB；48 slot 约 34.6 GB，按 0.95 TB/s 约 36 ms，占 2K prefill（329 ms，旧）的 ≤11%。没有扣 L2 命中与重叠，是宽松上界。
- 合同：N0。
- 最便宜的证伪：不要用 ASTRAL_TMAX 代替子块：它改变整个 prefill 批（kl128 用 1024 作噪声参考，数值本就不同），会混淆。先用 T53 的 2K prefill kernel 时间看 gate/up 的激活、y 相关 kernel 占比；<5% 记 NO_BENEFIT；≥5% 再写只切 MoE 阶段的原型，t45-diff 与 G2 验证逐位，GPU 约 1 h，门 2K prefill ≥3%。

### C9 prefill GEMM 的 INT8 激活（K13 余项）与 FP16 累加对照 —— CANDIDATE（归 K13）
- 机制：INT8 mma + s32（不受 GeForce 减半影响，标称是 FP16+FP32acc 的 4 倍）；对照组为 FP16 分段累加再晋升 f32。
- 可行性：INT8 精确求和，瓶颈可能转到每 16 权重一次的 I2F + FMA（C5 的技巧可用）；FP16 累加有溢出与舍入问题。K13 的 cp.async 多级流水（inkling.cu:1872–1886：f16 提交后立即 wait，KV8 同步加载）是独立的 N0 项。
- 依赖 / 前置：K13 行；T19 / T20 重判。
- 与现有任务、已失败实验：K13 已立项。INT8 在质量上与 decode 的激活量化同类；FP16 累加是新变量。
- 上界：K13 行的推断：两个 GEMM 占 2K prefill 约 62.7%，到 2 倍时约 +45%。这是 Amdahl，不是预测；T53 后重算。
- 合同：INT8 / FP16 累加都是 N1；注意力流水 N0。
- 最便宜的证伪：先做注意力流水（N0，GPU 约 45 min，128K KV8 prefill 门 ≥2%）；INT8 先用现成 mma2 测 KL 与速度（GPU 约 1 h），KL 不过门就停。

### C10 Shifter SQ4 / TFQ3 / GSQ-RCO 类重量化 —— HOLD
- 机制：用 4.5 bpw INT8-full-K，或 3–3.5 bpw 表示替换部分权重。
- 可行性：专项 (c)；sm_89 有 INT8 mma，SQ4 可行；TFQ3 没有 CUDA 实现。
- 依赖 / 前置：离线量化与矩阵级误差工具。
- 与现有任务、已失败实验：T31（GSQ-RCO）HOLD；A1 专家原生 NVFP4，只能二次量化。
- 上界：SQ4 的专家字节收益为 0；Q8_0 部分 8.5 → 4.5 bpw 最多省约 46.6% × 47% ≈ 22% 的逻辑字节（推断，不等于时间）。
- 合同：N2。
- 最便宜的证伪：重开条件：用户同意 N2。先 CPU 离线：取 3 个 Q8_0 投影矩阵做 SQ4-H256/H128，比真实激活下的相对输出误差与现 Q8_0；超过现 Q8_0 误差 2 倍即停（阈值待定）。不要 GPU；CPU 约数小时，不在本机。仅为腾显存的理由不受理。

### C11 DFlash2 的 4-bit 草稿头 —— CANDIDATE（小）
- 机制：草稿用 NVFP4 head 副本（现有 ASTRAL_DRAFT_HEAD_FP4），目标仍用 Q8_0 验证。
- 可行性：已有实现；额外约 260 MiB（dflash2.md:94）影响最大上下文。
- 依赖 / 前置：T26 式占比测量。
- 与现有任务、已失败实验：对 DSpark 是 T26（NO_BENEFIT），不复活；dflash2.md:212 记 DFlash2 下值得重测。
- 上界：DFlash2 head 占一轮的份额未知；4-bit 最多省其一半左右（字节推断）。
- 合同：P（草稿分布变，目标输出无损）。
- 最便宜的证伪：先按 T26 方法让 DFlash2 head 多算一次测占比，GPU 约 45 min；<5% 记 NO_BENEFIT，≥5% 再开副本，接受率与 tok/s 各 3 次。

### C12 K6 fragment / gate stage cache —— HOLD（并入 K6）
- 机制：prefill 用第二份 stage 连续布局，decode 仍用原布局。
- 可行性：LeanSonic 逐位一致，但 sm_120；每层 324 MiB 多占显存。
- 依赖 / 前置：K13 之后仍显示权重读取是瓶颈；≥4 GiB 余量。
- 与现有任务、已失败实验：即 K6 的形态，不另立。
- 上界：未知，待实验；LeanSonic 在 PRO 5000 的 −8.4% / −10.3% 不外推。
- 合同：N0。
- 最便宜的证伪：重开条件：T53 显示 ≤32K、单会话时余量 ≥4 GiB，且 mma3 的权重读取占其时间 ≥15%。

### REJECT（有证据）

- NVFP4 用单个 k32 s32 累加器：机制上不可能（专项 (b)）。
- gemm_items 的 grid 72 → 64：漏算 256 行（专项 (f)）。
- 为“去掉 prefill 专家输出的 atomicAdd”立项：默认路径已没有（专项 (d)）。只否定这一项，流量方向保留在 C8。

## 新发现（我的推断，待验证）

1. K18 的两种瓶颈不同：plain KV8 受在途加载数限制（去掉反量化只快 4%），verify 8 行受计算限制（GK4 ≈ GK8）。所以 C1 主要帮 plain 长文，C2 主要帮 verify，不能用一次测量决定两者。
2. LeanSonic 只在全局 KV > 2×L2 时才用四行共享 kernel（inkling2_gpu.rs:5526–5538），Strata 的行共享默认关闭；而我方 200K FP8 8 行从 4678 降到 2858 µs（K18 第 2 步）。行共享的收益与 L2 容量强相关，4090 的 72 MiB 对应约 73K 位置（KV8，单 visit）/ 37K（f16）（推断：2×72 MiB ÷ 每位置 2048 / 4096 B）。32K–64K 可能存在切换点，T53 的 64K 点应同时测 ASTRAL_ATTN_ROWS=1 与 4。
3. GeForce 的 FP32 累加减半意味着：任何以专业卡 / 数据中心卡为基准的 FP16/BF16 TC 结论，搬到 4090 都要按累加类型重判；INT8 路径没有这个折扣。这提高了 C9 中 INT8 相对 FP16 累加的优先级。
4. T53 不改口径就能附带三项：prefill 各 kernel 时间（C8、C9）、64K 的 ASTRAL_ATTN_ROWS=1 / 4 对照（环境变量，上条）、全局注意力占比（C1、C2）。每专家 count 直方图（C7）需要打点的另一个二进制，单独跑，不能混进 T53。
5. basalt 与 Strata 的 TC 注意力都让 1 行也走同一 tile 或按行独立切分，说明 T45 约束可以满足；代价是 1 行时 A 的 16 行只用 3 行。

## 未能核实与原因

- 现行 Q8_0 dp4a 的有效带宽、C1 三头版的寄存器与 spill、I2F 在 dp4a kernel 中的占比：需要编译或 GPU。
- L40S 的 FP32 累加率：没有读到官方表；用同为 AD102 的 RTX 6000 Ada 代替。
- Strata 16 KiB 对齐的作用、IQ3_S 4090 1,360→3,721 的可复现性：只有 release 文案。
- Strata “8 slots 2.3 对 4.6 ms”的显卡：注释上下文是 RTX 4090，但该句没有单独写明；对象是 4 层 Q8_0 专家，不是投影。
- LeanSonic #325 注释称与 solo decode 0-ULP，有对应测试（inkling2_gpu.rs:16382，需 GPU），没有运行；注释与代码在行数、cp.async 上不一致。
- Shifter 的 4090 引擎与 kernel 源码、TFQ3 的 CUDA 实现、TensorFold PR 的代码：没有公开或没有读到。
- GPT §6.10 的 launch 账本、Gemini 34–37 的 800 kernel 与 11% 间隙：属其他报告范围，没有重算。
- 本报告的上界全部来自 T53 之前的测量，T53 完成后须重算。

附：除本报告外，先前为解析 Strata release JSON，在会话 scratchpad 写了三个文件：`kern_tools/rel.py`、`kern_tools/body.py`、`kern_rel/strata_rel.json`；WebFetch 把 Ada 白皮书 PDF 存进了会话的 tool-results 目录。这超出“唯一可写文件”的要求，未删除，等待调用方处理；专业卡白皮书改为管道解析，没有落盘。
