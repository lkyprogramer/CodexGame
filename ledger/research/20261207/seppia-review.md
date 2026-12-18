# Seppia 方案与 FlashHead 反馈核实（v3.0.243）

输入：
- GPT 文档 `docs/Seppia_vs_Inkling4090_Qwen4_200K_Independent_Exploration_Plan_20261207.md`（CodexGame 根目录，提交 `2d0c2e7`）。它的快照是 Lab v3.0.240 和 fork `3f825885`。
- Reddit 帖子"Qwen4-35B-A3B FlashHead 1.1x speed on top of MTP"（正文由用户贴入；直接抓取被拒，没有读到评论）。
- FlashHead 论文 [arXiv 2603.14591](https://arxiv.org/abs/2603.14591)。

核实方法：
- 本 fork 源码在 `74605e1` 上逐项读。
- Seppia 源码在 `9bb1fcd` 上由子代理逐文件读（只读、没有 clone）。其中 4 处行号由主代理抽查，内容属实。
- 本 Lab 新测的 P1 prefill 剖析（Q4-17f 冒烟的 R 段）。

## 结论

1. **文档的总体判断成立。** 保留自有引擎，按现有容量路线完成 M2b，从 Seppia 借鉴机制放进 M4，Loop 放在普通 Qwen4 之后。
2. **文档对 M4 优先级的猜测被新剖析推翻。** 它把 GDN 分块和主机输入准备列在前面，实测这两项都不是瓶颈。
   - GDN 只占 prefill kernel 时间的 4.7 – 5.1%。
   - 主机输入在剖析里看不出来：GPU 忙碌约 94%。
   - 真正的差距是**每次 launch 的 token 数**：本引擎 128，Seppia 2,048。NVFP4 专家 GEMM 每次 launch 都要把全部专家读一遍，约 780 GB/s，是纯带宽受限。
3. **M4 重排为**：
   - A：tmax 与专家权重复用；
   - B：indexer 打分；
   - C：稠密 GEMM 的算术；
   - D 之后：HC、GDN、只在最后一块算 LM head、主机输入、Graph、投机退让、FlashHead。
   - A 与 200K 带草稿时的显存余量直接冲突，先用 tmax 扫描量化（已排队）。
4. **M2b 的容量已闭合。** Q4-17f 冒烟中，带 DFlash2 的 204,800 余 528.5 MiB，所有输出逐 token、逐轮不变。下一步冻结 M2b 合同。FP8 block keys 不再需要。
5. **FlashHead 只作为草稿侧候选登记。**
   - 它只能用在草稿的 LM head 上（目标照常验证，输出不变）。
   - 在 4090 上的收益估计 ≤ 3%。
   - 额外的 0.4 GB 在 200K 带草稿时放不下，除非改成原地重排行。
   - 排在投机成本表之后。
6. **Seppia 的跨引擎系统对照暂缓。**
   - 它要下载 GGUF、在 4090 上构建，权重格式也和我们不同。
   - 许可证是 BSL 1.1，只能借鉴机制、自行实现。
   - 等 M4-A 之后再看是否需要，不作为任何前置。

## 1. 文档快照之后已经推进的事项

| 文档写的状态（v3.0.240） | 现状 |
|---|---|
| 51133e1 / dfeb0c6 未构建 | 已构建，冒烟通过（v3.0.241）；fork 已推到 `74605e1`（含 Q4-17f） |
| M2b 余量约 96 MiB，待两项杠杆 | arena 省 246 MiB，草稿 Q8 省 238 MiB，Q4-17f 再省 28 MiB；204,800 带草稿余 **528.5 MiB** |
| Inkling needle 待 1,024 重跑 | 28 / 28（v3.0.242），两边都满分，needle 无区分力 |
| Qwen4 的 200K spec 待测 | 冒烟中 kad 为 5.61 ms/token，68 轮，等于 plain；正式数据随 M2b 合同测 |
| 没有 P1 prefill 剖析 | 已测 8,192 / 65,536（见 §4） |

## 2. 文档对本引擎的断言

| 断言 | 结论 | 证据 |
|---|---|---|
| SM89 上 GDN 分块 / 两遍 kernel 的 smem 超限，全部走 recurrent | **属实** | `crates/kernels/src/qwen.rs:25-29` 三个常量分别为 198.5 / 100 / 140.5 KiB；`:248-266` 按 opt-in 上限判可用；sm_89 的上限约 99 KiB |
| 上面这一点是 prefill 的主要瓶颈 | **不成立** | `astral_qw_gdn_recur` 加 conv 只占 4.7%（65,536）和 5.1%（8,192） |
| `Session::upload` 每次 launch 新建 tmax 行的 Vec，并同步上传整个 buffer | **属实** | `session.rs:1905-1920`。剖析中 GPU 忙碌约 94%，这部分的影响看不出来。只作为 C0 整理项，排在后面 |
| 规划常量与实测不符 | **属实** | `memory.rs:35-39`：`RTX4090_BYTES` = 24,564 MiB，实测 total 为 24,109.7 MiB；`FREE_MARGIN` = 1,024 MiB，合同门为 512 MiB。只影响规划报告；判定一直用实测的 `memory.total` 和 end |
| 两遍 GDN 选不到，scratch 仍然分配 | **属实** | `session.rs:1122` 无条件分配 `gdn_scratch`，按文档推算约 5 MiB。M2b 已闭合，不用这项 |
| 每个 tmax 块都算 final mixer 与 LM head | **属实** | 65,536 时 `gemv_q8_0` 有 675 次，GEMV 合计占 2.9% |
| DFlash2 的 propose 用目标的 LM head 算 7 行完整词表 | **属实**（与 FlashHead 相关） | `draft.rs:394-395`：`gemv.launch_ids(…lm_head…)` 之后 `df2_topk` |

## 3. Seppia 源码核实（`9bb1fcd`）

| 项 | 源码事实 | 对本 Lab 的意义 |
|---|---|---|
| prefill 块大小 | `min(profile.prefill_chunk_tokens, 2048, PLE 暂存上限)`，rtx_4090 预设为 2048（`qwen4_forward.cpp:102-108`，`profile.cpp:112-124`） | 本引擎 128，这是 §4 中 MoE 差距的直接原因 |
| MoE prefill | 按专家排序成 tile（`route.cu`），每个 tile 32 / 128 行；IQ4_XS 经 LUT 转成 s8，用 `mma m16n8k32 s8`，激活先量化成 Q8；SwiGLU 融在 epilogue 里（`wgemm.cu`） | 2,048 个 token 时平均每专家 64 行，权重基本每块只读一次 |
| sm_89 的 NVFP4 分组 GEMM | 有：E2M1 经 LUT 转成 E4M3，用 `mma m16n8k32 e4m3`，FP32 累加，激活按行量化为 FP8（`wgemm.cu:403-623`、`:1848-1868`）。它们的 Qwen4 GGUF 跑分没有用这条路径 | 与我们的 NVFP4 权重直接对应。会改变激活的算术，属 C1 |
| 稠密 prefill | 每块把权重反量化成 FP8，激活按行量化为 FP8，用 cuBLASLt E4M3 GEMM（`qwen4_forward.cpp:110-226`） | 本引擎是 Q8_0 × TF32。换 FP8 属 C1 |
| GDN prefill | chunk 32、V tile 32、128 线程；state 放在寄存器里；静态 smem ≤ 48 KiB；FP16 hi/lo 拆分做 3 次 MMA；FP32 state；≥ 128 token 时分 prep + scan 两阶段（`gdn/prefill.cu:14-22`、`:522-781`） | 是 sm_89 上分块的可行布局。数值属 C1，在本引擎只占 5% |
| QSA indexer | M ≥ 64 时用 TC 打分（FP8 转 BF16 MMA），7 ≤ M < 64 用较小的 TC 块，M < 7 用 SIMT；top-k 是融合的 radix + bitonic（`qsa_indexer.cu:1082-1408`） | 对应 M4-B。本引擎是 SIMT 打分加 F32 block keys |
| LM head | 只在最后一块、只算最后一行（`qwen4_forward.cpp:1729-1736`） | 对应 M4 的"中间块跳过 LM head" |
| CUDA Graph | 只用在 decode，prefill 不用 | Graph 不是 prefill 差距的来源 |
| KV | Qwen4 的 `kv=int8` / `k8v4` 实际映射为 FP8（`arch.h:88-90`） | 它们的"INT8 KV"跑分与我们的 FP8 K/V 同类 |
| 跑分 | 242,523 个 token：TTFT 14.6 s（16,616 tok/s），只跑 1 次，功耗上限 400 W，UD-IQ4_XS GGUF；TTFT 在客户端测，到第一个非空 delta 为止（`bench.py:44-66`、`:156`）。跑分标注的 commit `395eded` 不是 `9bb1fcd` 的祖先 | 作者实测，口径与 XB-01 相近，但不是同一资产，也不是独立复现 |
| 分阶段耗时 | 没有公开 Qwen4 的 prefill 分阶段数据 | 只能用本 Lab 自己的剖析 |
| 许可证 | BSL 1.1：生产使用仅限个人非商业、学术或非营利研究，或总财务规模 < 100 万美元的主体；2030-12-07 转为 Apache-2.0 | 只借鉴机制，自行实现，不复制源码 |

## 4. 本 Lab 的 P1 prefill 热点表

配置 ka（P1、稠密 Q8_0、FP8 K/V、arena），plain，tmax 128，fork `74605e1`。在 nsys 下运行，只记 CUDA trace、不采样。[原始 CSV](../../tools/q4/results/q4_17f_smoke_20261207/)

| 类别 | 8,192（3.70 s） | 65,536（32.20 s） | 每 token（65,536） | 204,800 推算 |
|---|---|---|---|---|
| MoE 专家（`gemm_nvfp4_mma3`、排序、路由、合并） | 41.4% | 36.9% | 181 µs | 约 37 s（31%） |
| 稠密 GEMM（Q8_0 / BF16 × TF32） | 29.1% | 27.1% | 133 µs | 约 27 s（23%） |
| QSA indexer 打分与 top-k | 1.5% | 8.9% | 44 µs，随上下文增长 | 约 28 s（23%） |
| QSA 稀疏注意力与合并 | 10.5% | 11.1% | 55 µs | 约 11 s（10%） |
| HC | 8.0% | 7.4% | 36 µs | 约 7 s |
| GDN（recurrent + conv） | 5.1% | 4.7% | 23 µs | 约 5 s |
| GEMV（每块的 LM head 等） | 3.2% | 2.9% | 14 µs | 约 3 s |

204,800 一列是推算：随长度线性增长的项按 65,536 的每 token 成本外推。indexer 打分与已有位置数成正比，按平均位置之比（约 3.1 倍）外推。合计约 120 s，加上约 6% 的空闲，与实测的 127.3 s 一致。

专家带宽 [推算]：
- NVFP4 专家权重约 18.1 GB（32.2B 参数 × 0.5625 字节）。
- tmax 128 时，每块 128 个 token × top-8 = 1,024 个槽位，几乎命中全部 256 个专家。
- 每块要 23 ms，约合 780 GB/s，已接近 4090 的带宽上限，所以 MoE 的时间几乎全是读权重。
- tmax 1024 时读权重的次数降为 1/8，下限约 18 µs/token，可省约 30 s（约 24%）。
- 代价是工作区按每 token 约 256 KiB 增长（`memory.rs:255-265`），tmax 1024 约 256 MiB。另外草稿的 tap 和上下文缓冲也随 tmax 增长。
- 200K 带草稿时只剩 528.5 MiB，不带草稿时剩 1,164.5 MiB。这正是 tmax 扫描要量化的。

## 5. FlashHead

- **方法**（论文摘要）：
  - 不需要训练。把词表做均衡聚类，输出头的计算改成检索：先给成千上万个簇打分（multiprobe），只算可能的那部分词表。
  - 另有采样机制，以及头部的选择性量化。
  - 论文在 Llama-3.2、Gemma-3、Qwen-3 上报告"最高 1.75 倍"的模型级加速，并称输出精度保持。用在目标模型本身时，结果是近似的。
- **帖子**（作者自述，未独立核实）：
  - 用在 Qwen4 的 MTP 草稿头上。目标模型逐个验证，所以输出不变。
  - Strix Halo（llama.cpp b12977，Vulkan）上 decode 从 63.6 提到 70.5 tok/s（+11%）；Jetson AGX Orin 上 +10%。
  - 额外占用约 0.4 GB。
- **对本 Lab 的适用性**：
  - 草稿侧可用（proposer-only），因为 DFlash2 每轮用目标的 LM head 算 7 行完整词表（`draft.rs:394`）。
  - 4090 上的收益估计 [推算]：
    - Q8 LM head 约 0.5 GB，每轮读一次约 0.5 – 0.6 ms。
    - 204,800 时一轮约 21 ms，所以上限约 3%，实际视召回而定。
    - Strix Halo 和 Orin 的带宽远低于 4090，LM head 的占比也不同，帖子里的 10 – 11% 不能照搬。
  - 显存：额外 0.4 GB 在 200K 带草稿时放不下（余量 528.5 MiB）。可行的做法是把现有 LM head 按簇原地重排行，目标侧用索引映射还原，只新增簇中心和映射表 [推断]。
  - 用在目标 LM head 上会改变贪心输出，属 C2，不进主线。
- **决定**：登记为 M4 DFlash2 一项的候选。等投机成本表测出草稿 LM head 的实际占比后再决定是否立项，现在不做。

## 5b. tmax 扫描（v3.0.244 补充）

扫描证实了 §4 的判断：
- 65,536 在 tmax 1024 时 prefill 从 33.6 s 降到 20.1 s，MoE 专家从 11.9 s 降到 3.1 s。
- 204,800 在 tmax 512 时从 127.1 s 降到 89.0 s。

但 200K 带草稿时，工作区每 token 约 1.23 MiB 放不下。plain decode 也随 tmax 变慢，这与 GPT 文档 SEP-03 指出的整块上传一致 [推断]。

因此 SEP-03 从"后移"改为 M4-A 的前置（A1），工作区减负列为 A2。详见 07 的 M4 第 0b 步。

## 6. 计划调整（已写入 07）

1. **M2b**：容量已闭合（Q4-17f）。下一步冻结 M2b 合同（kad 加 Q4-17f，tmax 128，四档带 DFlash2），并顺带补测 XB-01 中 Qwen4 在 163,840 和 204,800 的 spec 格。
2. **M4**：
   - 第 0 步（剖析）完成。
   - 第 0b 步 tmax 扫描已排队：8,192 / 65,536 / 204,800 的速度与余量，204,800 带草稿时 tmax 256 / 512 能否装下。
   - 之后按 A（tmax 与 MoE 权重复用，含工作区与草稿余量的取舍）、B（indexer 打分）、C（稠密算术，C1）的顺序立合同。
   - GDN 的 SM89 分块、主机输入、Graph、FlashHead 都后移。
3. **SEP 卡**的处理：
   - SEP-00 / 13（身份与回执字段）并入现有回执，按需补充。
   - SEP-01（Seppia 系统对照）暂缓。
   - SEP-03 / 04 / 09 后移。
   - SEP-05 降级，按剖析只占 5%。
   - SEP-06 / 07 / 08 对应 M4-B 和 M4-A。
   - SEP-10 / 11 维持原位。
   - SEP-12 即 Q4-18，位置不变。
4. **不变**：KV4 / SealKV、超过 200K、专家分页、Loop 提前，都不进入。
