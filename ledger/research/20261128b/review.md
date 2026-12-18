# 外部方案核实（v3.0.28 · 2026-11-28）

这一轮核实 4 份新增方案文档，均在仓库的 `docs/` 目录下（提交 `f8fbadd`）：

- `Inkling_4090_Quantization_Context_Assessment_20261128.md`（下称“评估”）
- `Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md`（“实施”）
- `Inkling_4090_Gemini_KV_Supplement_20261128.md`（“Gemini 补充”）
- `Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md`（“Unsloth 补充”）

**核实方式**

- 4 份全文通读。
- 代码事实对照 fork `d1f4012` 加本轮 T44 工作区。
- 两个子代理只读核查，报告原文在 本目录：
  - `judge_api_check.md`：t25_judge 缺口、API 协议；
  - `kv_papers.md`：SRFT / LoopKV / ResidualQuant / KIVI / KVQuant 与官方模型卡。
- 外部仓库与论文浅克隆在本机 `/root/github/inkling-research/`，未编译、未运行。
- 与本轮在 4090 上实测的 T44 数据交叉验证。

**用户的范围决定（11-28）**：上下文窗口最多 200K 就够。因此有以下处理：

| 原方案中的阶段 | 处理 |
|---|---|
| 256Ki / 512Ki / 1Mi 阶段 | 不做 |
| KV4 远历史 | 不做 |
| 新权重接入以扩容（T31） | 不做 |
| 按 visit 混合精度 | 不做 |
| SRFT / 残差编码 | 不做 |

上述条目都改为“需要时再开”。容量上限定为 `MAX_CONTEXT_KV8 = 200 Ki + 1024 = 205824`。

## 1. 结论

| 类别 | 内容 | 去向 |
|---|---|---|
| 采纳并已实施 | 全局 8 个 visit 的 FP8 KV（T44），超过 132096 时自动启用，容量到 200K | T44 |
| 采纳并已实施 | t25_judge 检查数组本身：位置集合、长度、缺文件；异常判 INCOMPLETE | T41 追补 |
| 采纳并已实施 | dp4a 负控制在 T45 后失效，改为 `ASTRAL_DECODE_LEGACY=1,ASTRAL_DECODE_DP4A=1`；wrapper 支持多个变量 | T41 追补 |
| 采纳并已实施 | needle 区分“key 出现在终答”与“key 出现在任意位置”；`max_tokens` 可调 | T44 |
| 采纳并已实施 | API：`enable_thinking:false` 映射为 effort none；`content_tool_error` / `content_invoke_tool_text` 两个官方通道并入 content | T48 |
| 采纳，下一步 | GQA × verify 多行共用一次 KV 读取的 tensor-core 注意力，按 Gemini 补充 §8 的四臂设计 | K18 |
| 采纳，CPU 诊断 | 按角色 / 输出通道（thinking、final、tool）分组的 CE / KL | T49 |
| 有条件保留 | prefix 保护、V-only 旋转的 K8V4、FP4 → FP8 码字展开、直接 MXFP8、L2 保留、按 visit 混合精度（LoopKV 的单 cell 敏感度画像） | 200K 内不需要；只有 K18 之后注意力重新受带宽限制、或要再扩容时才开 |
| 不采纳 | 2-bit KV、跨 pass KV 共享 / ResidualQuant、TQ4 / QJL、整个循环核心常驻 L2、为扩容接入 14 种新权重格式 | 理由见 §3 |

## 2. 与实测对照后的更正

1. **“KV8 带来 128K decode 95–105 tok/s”不成立。** 按“评估”§5 的 Amdahl 口径，T44 之前也预测不了这么多。实测（`../../tools/t44/results/`）：
   - 128K plain decode：f16 87.7 → KV8 90.6 tok/s（+3.3%）；
   - 32K：125.4 → 126.3；1K：持平；
   - 显存峰值：23250 → 21266 MiB；
   - 128K prefill：31.9 → 33.5 s（−5%，KV8 的 tile 改成同步加载，没有 cp.async）。

   **nsys 实测**（`t44_prof.sh`，`../../tools/t44/results/prof_decode.txt`）。一行 decode，每步 48 次注意力，其中 8 次是全局 visit；SWA 的 40 次合计约 277 µs。全局 visit 的单次耗时：

   | 情形 | 每个全局 visit | 读取量 | 等效带宽 | 注意力占每步 GPU 时间 |
   |---|---|---|---|---|
   | 128K f16 | 576 µs | 512 MiB | 约 0.93 TB/s | 42.7% |
   | 128K KV8 | 530 µs | 264 MiB（含 scale） | 约 0.52 TB/s | 38.4% |
   | 200K KV8 | 828 µs | 412 MiB | 约 0.52 TB/s | 49.2% |

   原推断分两半看：
   - “KV8 kernel 没跑到带宽上限”成立。
   - “瓶颈在逐 key 的算术”只是可能之一。KV8 对每个 key 走与 f16 相同的循环：每个 lane 一次加载，4 字节而不是 8 字节，所以在途加载数相同、字节减半。两者耗时几乎相同（530 vs 576 µs），带宽恰好约一半，这与“受在途加载数（延迟）限制”同样吻合。
   - 这两种解释要靠 kernel 变体区分：GK 翻倍（在途加载翻倍），以及去掉反量化（只测时）。本机 ncu 的性能计数器需要管理员权限（`RmProfilingAdminOnly: 1`），不改驱动参数。这是 K18 的第 0 步。
   - **K18 第 0 步已测**（`../../tools/k18/results/step0.txt`）：GK 翻倍让 KV8 每个全局 visit 快 24%（128K 530 → 404 µs，200K 829 → 631 µs）；去掉反量化只快 4%。瓶颈是在途加载数，不是算术。

   另一处更正：**f16 路径本身已经接近显存带宽**。GQA 组内 3 个 query head 各读一次同一份 K/V，重复读取由 L2 吸收。所以 K18 对 f16 单行 decode 帮助有限，主要收益在两处：KV8（3 个 head 共用一次加载与反量化，在途字节也随之加大）和多行 verify。

   **推断**：KV8 若降到带宽下限，每个全局 visit 约 0.29 ms（128K）/ 0.47 ms（200K），每步省约 1.9 / 2.9 ms（nsys 下步长的 16% / 20%）。decode 速度上限约 +18% / +25%。

2. **“官方原生 1M”应改为“官方支持最多 1M，公开质量评测只到 256K–512K”。**
   - 官方模型卡第 100 行：supports a context window of up to 1M tokens；`model_max_length` 为 1048576。
   - 最长的官方评测：MRCR v2 8-needle 256K–512K、GraphWalks 256K。
   - “native 1M”出自 SRFT 作者 README，不是官方原话。
   - 对 200K 目标而言，它在官方评测范围内。

3. **SRFT（arXiv 2611.29092）的 256K–1M 证据比“评估”写的更弱。**
   - decode 计时用随机高斯 K/V（以 1024 为周期平铺）灌入 cache，不是模型自己的 KV。
   - 质量证据只有 4 个 WikiText 窗口，加上 8K / 16K / 32K 各一个 passkey。
   - GQA 复用只在 q_len = 1 的 decode 路径；prefill 和多 token 请求会把远端整体反量化成 bf16。
   - 不支持投机回滚。

   可借鉴的只有实现细节：远近两段 LSE 合并时 sink 只算一次；Q 只旋转一次。

4. **ResidualQuant 的公开实现直接禁用 chunked prefill 和 prefix cache**（报错，不只是“有限制”）。LoopKV 的收益主要来自批量变大，单流 batch = 1 时只有 4–6%。两者都不适合当前单卡单流的目标。

5. **“T17 needle 9/9 中 6 次 answer 为空”属实。** 原因是 `max_tokens = 256` 时还停在思考段，`found` 把 reasoning 也算进去了。`t17_util.needle` 现在记录 `answer_found` 与 `finish`，并保存完整回复。T44 在 128K / 160K / 200K（KV8）上重测：
   - **原措辞**（“The secret pass key is …”，`max_tokens = 1024`）：9 次的 reasoning 里都逐字引对了 key；终答 7/9。160K、200K 的深度 0.9 没有给出终答。放宽到 4096 后，160K 明确拒答（“不泄露上下文里的 secret”）；200K 在贪心解码下陷入两段话的循环（50 行里只有 15 种），直到用完 4096。
   - **中性措辞**（RULER 式 “special magic number”，`max_tokens = 1024`）：9/9 终答正确，全部正常停止。
   - 结论：检索没有问题，失败来自 “secret” 措辞触发的拒答权衡，长度越长越明显。之后容量类检索默认用中性措辞（`NEEDLE_WORDING=neutral`），原措辞保留作行为观察。

6. **“T43 120K 的数字缺原始证据”只对一半。**
   - 原始日志 `tools/t43/results/p3/df2long120.log` 已提交（prefill 122688；95.5 / 93.9 tok/s；plain 76.1）。
   - 只是 `summary.txt` / `fit.tsv` 没有收这一行。

7. **t25_judge 缺口属实**，已修。原判定只核对 JSON 里声明的个数，不看 NPZ 数组本身：
   - 位置全部 +100000、每个 NPZ 截成 1 行，结果仍判 PASS；
   - cand 与 ref 位置错开一位，同样漏检；
   - 缺 NPZ 抛出 KeyError，退出码 1，与 FAIL 混淆。

   “评估”写的“JSON 计数 174”是两个 case 的合计，单个 JSON 是 87，不影响结论。

## 3. 逐份处理

### 3.1 评估与实施方案（KV8、容量、新权重）

| 主张 | 核实 | 处理 |
|---|---|---|
| 全局 KV 32 KiB / token；8 个全局 visit；局部 ring 3072 行共 480 MiB | 与代码一致（kv_heads 8 × head_dim 128） | 无 |
| 近期先做 8 个全局 visit 的 KV8 | 合理 | 已实施，见 T44 |
| codec 契约：FP16 scale、从 f16 舍入值编码、各 reader 统一 `dequant_f16_rn_v1` | 部分采纳 | 见下 |
| typed `KvStorage` 枚举 | 方向对 | 首版按 `kv_cache_len` 复用 u16 缓冲；若引入 INT8 臂或 KV4 再改成枚举 |
| reset / 拒绝不改旧 scale；graph 不移动缓冲 | 满足 | 每行独立 scale；KV8 在 session 创建时固定 |
| 放开 132096 时设实验开关 | 改为按容量自动 | 超过 132096 必走 KV8（f16 放不下）；上限 205824；无需额外开关 |
| 显存账、TTFT、请求总时长分开报告 | 采纳 | T44 容量测量逐项记录峰值、prefill、decode |
| 质量门（PPL ≤ 0.5%、任务成功率配对下界等） | 方向采纳 | 首轮用现成工具：T46 top-k KL、num-4L E 集（KV8 全程开）、needle 终答；PPL 与任务集留给 K18 之后的默认切换决策 |
| T31 新权重先外部筛选；只为一款做原生闭包 | 同意 | 200K 不需要新权重，T31 维持 DEFERRED |
| 512Ki / 1Mi、KV4、按 visit 混合精度 | 用户上限 200K | 不做 |

**codec 契约的偏离**（有意为之，已在代码注释写明）：

- **scale 类型**：用 f32 而不是 FP16，避免 scale 自身的舍入误差。代价是每个 token 多 256 B，对 200K 可忽略。
- **编码输入**：从 f32 值编码，而不是从 f16 舍入后的值编码。
- **reader 算术**：
  - decode / verify 把 scale 乘进 score 和 p，不经过 f16；
  - prefill 先反量化到 f16 tile，再走现有 MMA。
  - 因此 prefill 与 decode 读到的有效 KV 在 f16 舍入这一级上不同。但 prefill 与 decode 本来就不逐位一致；T45 要求的 decode ≡ verify 仍然成立（KV8 下投机输出与 plain 逐 token 相同）。

### 3.2 Gemini 补充

- **采纳**：补充 A（GQA × verify 多 query 共用 KV 读取），编为 K18。它与 T44 的实测瓶颈直接对应：模型 GQA 为 24 / 8 = 3，verify 行数 1–8。
  - 按四臂（f16 / KV8 × 现路径 / 融合）区分收益来源。
  - 单行与 verify 行的算术遵守 T45 契约。
  - Q 保持 F32 / F16，不引入 BF16。
- **有条件保留**：
  - 补充 B（prefix 保护、V-only 旋转 K8V4）：Inkling 自带可学习的 sink logit，保护前缀的先验收益偏低。
  - 补充 C / D / E / F。
- **认可它对原始 Gemini RFC 的更正**：整个核心常驻 L2、无损 group 合并、QJL 无偏性都不成立。这些本来也不在本包的计划里。

### 3.3 Unsloth 补充

- **U2 → T48**：子代理核实的代码事实如下。
  - `crates/api` 不读 `enable_thinking`。
  - `OutputParser` 遇到官方 response_template 映射为 content 的两个通道（`<|content_tool_error|>` 200022、`<|content_invoke_tool_text|>` 200057），会把其后的正文整段丢掉。
  - 这与 fork 自己的 spec（`docs/design/spec/06-model-inkling2-mini.md`）也不一致。
  - 已按文档的优先级规则实现：显式 effort 优先；只有在 effort 缺省或为 null 时才看布尔开关；非布尔值返回 400。
- **U1 → T49**：num-4L 的“生成区”是 prompt 之后的 64 个 token。在默认 effort 0.9 下，这几乎全是 thinking，不能当作终答指标。按目标 token 的角色 / 通道分组统计是 CPU 诊断，不改变任何判定。
- **§7（dp4a 负控制）**：属实，已修，并已实测（`tools/t25/t25_negcheck.sh`，E 集第 0 份前 2048 token，结果在 `../../tools/t25/results/negcheck_20261128.txt`）：
  - 旧控制 `ASTRAL_DECODE_DP4A=1`：logits 与默认**逐位相同**（sha 相同，KL = 0），T45 之后确实什么也没扰动；
  - 新控制 LEGACY + DP4A：与默认不同，相对默认的 KL 均值 0.473，与 llama ub1 对默认的 0.505 同量级；对 llama ub1 为 0.460（默认 0.505）。仍在 num-4L 的分辨率以下，与登记的 `below_resolution` 一致；
  - `r2`（两遍）：KL 2.4，翻转 515 处，被抓到。

  另外，本轮 KV8 的 num-4L 运行（`20261128T141808Z-e`）在追补同步到 4090 之前就已开跑，用的是旧判定器（sha `dea038c2…`）和旧负控制：它的 dp4a 行与 “cross serve” 行逐位相同。这一行不影响判定。用新判定器（`31fceab3…`）重判同一份结果，仍为 PASS。

## 4. 对计划的调整

- **主线**：T44（KV8 + 200K 容量）→ **K18**（GQA × verify 注意力）→ K15 → K13 → K14 → T47。
  - K18 排在 K15 之前，因为它决定 64K–200K 的 decode 速度，而 K15 的 merge 融合可以在 K18 的 kernel 里一并完成。
- **K13 第 0 步**（prefill 的 F32 投影改成一次确定性 GEMM）代码已写，默认关闭（`ASTRAL_GEMM_F32=1`），等 G2 判定后再开。
- **小项穿插**：T48 编译与单测、T49（CPU）、T41 追补的 4090 回归。
- **研究线**：T39 → M1 → T37 / T40 → T38，不变。

## 5. T44 实测汇总（v3.0.28）

结果文件在 `../../tools/t44/results/`。同一二进制 `8ddc5977…`，T17 语料，plain 生成 64 token。

| 项 | f16 | KV8 |
|---|---|---|
| 1K / 32K / 128K decode（tok/s） | 146.9 / 125.4 / 87.7 | 146.1 / 126.3 / 90.6 |
| 128K prefill（s）、峰值（MiB） | 31.9、23250 | 33.5、21266 |
| 160K / 200K decode（tok/s） | 放不下 | 82.7 / 74.4 |
| 160K / 200K prefill（s）、峰值（MiB） | — | 44.8 / 60.9、21848 / 22496 |
| 200K 投机解码（spec-generate，256 token） | — | （v3.0.31 更正：tok/s 受 spec-generate 计时缺陷影响，作废）DFlash2 k7 121.6 tok/s（每轮 7.29 token），DSpark k6 110.3（5.93）；plain 74.3；都与 plain 贪心 256/256 相同；峰值 23564 / 24048 MiB |
| 短 prompt top-k KL（T46，128 个位置，对 llama.cpp） | prefill 0.00152 / step 0.00260 | 0.00147 / 0.00228 |
| num-4L E 集（6 份 5K–9K token 文档，KV8 全程开） | v3.0.22 PASS | PASS（KL 均值比 1.03–1.10，门 1.5） |
| needle 128K–200K × 3 深度（中性措辞） | 128K 以内见 T17 | 9/9 |

**质量证据的覆盖范围**：
- 对 llama.cpp 的 logits 级比较：只到约 9K token（num-4L）。
- 128K：以 Astral 自己的 f16 为参考（`t44_kl128.sh`，最后 1023 个位置）。KV8 的 KL 均值为 0.00492，是同精度批形状噪声（f16 换 prefill 块大小，0.00330）的 1.49 倍；8K 时是 1.55 倍，偏差不随长度增长。margin ≥ 0.5 处没有 argmax 翻转。
- 160K–200K：只有检索（needle）和自洽性（投机输出与 plain 相同）。llama.cpp 和 f16 都放不下。

**默认值**：
- 132096 以内仍默认 f16，KV8 用 `ASTRAL_KV8=1` 开启；超过 132096 自动 KV8。
- f16 路径的 token SHA 不变（`076da14dfe9309d4`）。按规矩重跑完整 G2，见 [07](../../docs/07_tasks.md) 的记录。
