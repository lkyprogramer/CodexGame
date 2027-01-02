# NemoChonk 95B-A7B：Astral RTX 4090 单会话 130–200K 异构推理部署调研与实施方案

> 版本：2027-01-02 / **v3.1（唯一执行入口，先读第 0 节）**；原 v1.0 正文为 2027-01-01；源证据截点：2027-01-01 23:55（UTC+8）  
> 目标：RTX4090 24GiB SM89 + Xeon Silver 4216（16C/32T）、约62.5GiB可用RAM、PCIe Gen3×16、既有 pinned H2D 约8.1GB/s。  
> **模型：未修改的 NemoChonk-Nano-95B-A7B-Preview ISTA-DASLab GSQ-RCO IQ3_XXS（3.00 bpw）优先，IQ2_S（2.75 bpw）作为容量/速度备选。文本单会话 131072–204800 总窗口，原生 MTP、精确路由 GPU 热点专家缓存、CPU RAM 异步预取、模型原生精度优先 KV。**  
> 状态：只读源码调研/工程计划。新工作包全部 NOT_RUN；不改生产部署、模型文件、现有 Qwen4/Inkling 台账、不占用4090、不自行启动训练。  
> 方法：五个 Astra 6.2 Max 专项审计 + 汇总者独立核对模型卡、配置、HF 文件大小和 SHA、公开实验日志。外部数值为报告值；本机未跑 NemoChonk。

## 0. 定案（v3.1，2027-01-02）：以本节为准

> **目标（用户确定）**：用自研引擎测试和探索这种异构模型在本机 4090 上的推理极限，不是为了使用这个模型。**自研是主线，不设“比不过就停”的停止线**；其他引擎只作速度和质量的对照。单个优化想法仍按事先写定的规则决定去留。

本节是 NemoChonk 接入的**唯一执行入口**。第 1–14 节和 [Tundra 融合版 v2](Tundra-v031-Qwen4-NemoChonk95B-SM89-Integrated-Exploration-v2.md) 保留作资料；与本节冲突时按本节做。进度：N0-a 已测（0.14），N0-b 第一部分已测（0.15，目标已上调），N1 的代码已开始写；其余 NOT_RUN。

### 0.1 结论

1. **自研代码现在就开始写。** 参考引擎的测量和它并行，只提供对照数字，不决定是否继续。
2. [推断] **原方案的速度目标定低了。** 一台 8 GB 显存、PCIe 14.2 GB/s 的机器，已做到 11.3 万 token 首字 33 秒、之后约 85 tok/s（0.2 表）。4090 的目标改为 130K 不用草稿 ≥100 tok/s。
3. [推断] **最大的设计改动：没命中显存的专家，默认由 CPU 直接算，不再默认搬进显存。** 本机旧数据显示，CPU 算一个专家比经 PCIe 搬一次便宜约一半（0.4）。开工前先用微基准确认。
4. [推断] **CPU 和 GPU 的专家计算做成逐位相同。** 专家放在哪里都不改变输出，缓存、预取、换入换出就能沿用我们逐位对比的验收办法。看过的参考引擎都没做到。

### 0.2 参考引擎：看谁，学什么

| 引擎（固定版本） | 许可 | 与我们的关系 | 取什么 | 不取什么 |
|---|---|---|---|---|
| [antchonk](https://github.com/Makdok/antchonk)，`57d107a4` | MIT | **最接近的设计**：显存放不下、链路慢、CPU 算冷专家，支持同一发布者的 GSQ-RCO 文件 | 每 token 29 个可重放图、CPU 算未命中、整段提示按层读、双衰减热度、用 KL 对拍 llama.cpp | 只在 Windows 和 8 GB 卡上验证过；Linux 构建 [待验证] |
| [Strata](https://github.com/Niko1221/Strata) ncx，`3a78c82f`（v0.2.49） | MIT | 功能最全，有 4090 的 GSQ-RCO 内核和实测 | 按尺寸分类的槽池、shortcut 重叠、循环状态延迟提交、草稿来源按成本切换、自检工具 | 驻留 ≥35% 就关掉 CPU 专家的固定规则；Python 参考实现（是小型夹具，公式不同） |
| [llama.cpp](https://github.com/ggml-org/llama.cpp)，`1642219b` | MIT | **数值基准** | 计算图和各算子的顺序 | 速度路径 |
| [官方 Preview](https://github.com/mistral/Mistral5-NemoChonk-Preview)，`16916ca8` | Apache-2.0 | 公式的第二来源 | 循环层和张量排列 | – |
| [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada/tree/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f)，`ae4b8b59`（v0.12.0-ada.4） | MIT | **唯一专为 RTX 40 系写、又有 4090 同族文件实测的引擎**（0.13） | 速度对照；循环层长提示内核、短追问分流、多块共用一遍专家 | FP32 的稀疏 down（改输出）、输出头 2 位粗筛（余量是实测值，不是证明） |
| chonk.cpp v2.6.0、fast-local | MIT | 次要对照 | 避开 v2.5.0 / v2.5.1（启动崩溃） | 近似换专家 |
| nimblechonk | 无标准许可 | 只读 | KV 布局思路 | 不复制代码 |

[事实] 各来源自报的数字（都没有在我们机器上复现）：

| 机器与文件 | 条件 | 读 tok/s | 写 tok/s |
|---|---|---:|---:|
| RTX 5060 8 GB，PCIe 14.2 GB/s，DDR4 39.5 GB/s，antchonk，C2-Lite | 113K 提示 / 238K 提示 | 3,442 / 2,956 | 84.7 / 66.3 |
| 同上，antchonk，IQ2_XXS | 57.8K 提示，首字 16.7 s | – | 96 |
| RTX 4090，Strata ncx，IQ2_S，无草稿 | 4K，命中 90.5% | 2,673 | 90.6 |
| RTX 4090，Strata 0.2.47 分支，IQ3_S，DMTP-5 | 131K | 8,945 | 约 183 |
| Titan RTX，Gen3 11.1 GB/s，Strata，Ultra 包，无草稿 | 32K | 646 | 48.5 |
| RTX 4090，Basalt-Ada，GSQ-RCO IQ3_S（[#332](https://github.com/KurrynDev13/Basalt-Ada/pull/332) 评论；主机、草稿设置和写的文本都没写明） | 16K：主线 / 加 IQ3_S 张量核 | 1,820 / 5,590 | 约 225 |
| RTX 4090，Basalt-Ada，原版 MXFP4（[#335](https://github.com/KurrynDev13/Basalt-Ada/pull/335)） | 16K / 64K | 6,965 / 7,993 | – |
| RTX 5060 Ti 16 GB，Gen3 x8 7.1 GB/s，DDR4 37.4 GB/s，6 核，Basalt，MXFP4，带 MTP | 读 64K；写对话 | 2,285 | 76.9 |

没有找到“4090 + IQ3_XXS + 130K–200K”的公开实测，由 N0 补上。

### 0.3 模型合同里必须照做的细节

[事实] 来自 llama.cpp `src/models/nemochonk.cpp:237-428`，shortcut、残差、MoE、MTP 部分已逐行核对：

1. 每个 block 开头，从**同一份**残差流做两次读取：mixer 用 `attn_read` + `attn_norm`，MoE 用**另一套** `moe_read` + `ffn_pre_exp_norm`（这就是 shortcut）。
2. router 和 `latent_down` 吃 shortcut；**共享专家吃 mixer 写回之后的流**（`ffn_read` + `ffn_norm`）。所以可以提前的是路由和专家计算，共享专家不行。
3. MoE 的顺序：专家加权和 → 768 维 RMSNorm → `latent_up` → 加共享专家。
4. 残差写回用完整的 3×3 矩阵。Strata 只取对角线；我们加载时检查非对角是否为 0，不为 0 就走完整矩阵。GGUF 已给出最终矩阵，运行时不需要 retention 公式。
5. 选专家用 `sigmoid(logits) + bias`；权重用不含 bias 的 sigmoid，归一后乘 3.16。激活是 `relu(16·tanh(x/16))²`。
6. 循环层每 token 做 3 次 Householder 更新，衰减只在第一次，读出只在最后一次；先乘 SiLU 门，再做每头 RMSNorm。
7. K/V/beta 在 checkpoint 里按 householder 优先排列。[推断] 排反了不会报错，只会让输出变差，要有专门的单测。
8. 上下文不超过 2,048 时不走稀疏选择，但索引键也必须写入。
9. 28 个 MoE、4 个普通 FFN，另有 8 个 block 没有 FFN。按 GGUF 元数据生成执行计划，不写死层号。

专家大小（up + down，按发布方的分配表计算）：IQ3_XXS 平均 2,283,813 B，最大 2,703,360 B；IQ2_S 平均 2,086,327 B。两个文件各有 11 种尺寸，同一层内尺寸相同。

### 0.4 关键判断：冷专家由 CPU 算还是搬进显存

[事实] 本机旧实测（Strata 跑 Qwen3.8 Flash-Next，专家平均 1.746 MB）：

- CPU：引擎内每个未命中约 76 µs，即 43.5 µs/MB；单独压测时约 28–34 µs/MB（[成本表](../../../strata/strata_4090_128k_lab/reports/P2-PR3871-20261026.md)）。
- PCIe：当时探测 12.3 GB/s，即 81 µs/MB；Qwen4 阶段的记录是约 8.1 GB/s。**两个数矛盾，N0 重测。**
- 内存是双通道，读带宽上限约 36 GB/s，CPU 和 PCIe 共用。PCIe 分担从 10% 加到 50%，CPU 每个专家慢 24%（[阶段 trace](../../../strata/strata_4090_128k_lab/reports/P2-NP3-TRACE-20261026.md)）。

**这一段是开工前的推算；本机实测见 0.14，结论不变：默认由 CPU 算。**

[推断] 换算到 IQ3_XXS（每 token 280 个专家，平均 2.284 MB），单位 ms/token：

| 命中率 | 每层未命中 | 搬运 12.3 GB/s | 搬运 8.1 GB/s | CPU 计算（按引擎内速率） | 内存带宽下限 |
|---:|---:|---:|---:|---:|---:|
| 80% | 2.0 | 10.4 | 15.8 | 5.6 | 3.6 |
| 85% | 1.5 | 7.8 | 11.8 | 4.2 | 2.7 |
| 90% | 1.0 | 5.2 | 7.9 | 2.8 | 1.8 |
| 95% | 0.5 | 2.6 | 3.9 | 1.4 | 0.9 |

- 路由在 mixer 之前就知道，CPU 可以和 mixer、已驻留专家同时算。命中 90% 时每层约 1 个、约 100 µs，[推断] 大部分能被同层的 GPU 时间盖住。
- **反例要认真对待**：[事实] Strata 在 4090 上测得搬运更快（90.6 对 77.2 tok/s），但那台机器的链路是 10–23 GB/s。3090（90.7 对 83.7–85.5）上结论相同。
- 所以顺序是：**N0 微基准 → 定默认值 → 两条路径都实现，由实测成本选择**，不写死比例。

### 0.5 架构

```text
GPU 图 A_l：残差读取 → router / latent_down → 写出专家号和 latent（映射内存）
      │                                   │
      │                                   └→ 主机：查驻留表，未命中分给 CPU 池（或少量搬运）
      ├→ mixer（循环层或稀疏注意力）→ 写回残差流 → 共享专家
      └→ 已驻留专家（GPU 分组内核）
GPU 图 B_l：等 CPU 结果的标志 → 按路由名次固定顺序求和 → norm → latent_up → 写回
```

| 部件 | 定案 | 依据 |
|---|---|---|
| 专家内存 | 30.5 GiB 专家**一次性读入并锁页**，CPU 直接在上面算，GPU 直接从上面搬，不经中转缓冲 | 中转复制要多占双通道内存的带宽。Qwen4 锁页变慢，是因为挤掉了 20 GiB 的 PLE 页缓存，这个模型没有那张表。[待验证] N0 先测锁 31 GiB 的影响 |
| 显存槽池 | 11 种尺寸各一类，同尺寸替换；从统一预算里切块，KV 增长时按块收回 | 同层专家尺寸相同；Strata、antchonk 都这样做 |
| 驻留策略 | 两个半衰期（约 64 和 600 token）的热度；写的时候每 token 最多后台换几个；只在 token 之间改表 | antchonk 有实测；命中率不单独作为验收指标 |
| 图 | 每层在“需要知道路由”处切开，其余可重放 | [事实] antchonk 自报：单独发射约 8 µs，图内约 0.4 µs |
| 循环状态 | 验证时不改状态，只记录每行的更新量，下一轮先补上被接受的行 | 直接沿用 Qwen4 的 `Lazy`；Strata 独立得出同样的做法 |
| KV | 先用 BF16（10,240 B/token，200K 约 1.95 GiB），FP8 作第二步 | 先排除精度因素；FP8 能省约 1 GiB，约合 450 个专家 |
| 稀疏选择 | 先抽样得到阈值，再算全部分数、只留过阈值的，取前 2,048；数量不对就全量重做 | 结果与全量相同；2–8 行共用一次索引读取 |
| 长提示 | **按层推进、多块一起过**：一层的缺失专家只搬一次，供最多 32K token 使用 | antchonk 自报：16K 提示的传输量从 85.9 降到 21.6 GiB |
| 短追问（≤4K） | CPU 算用得少的专家，PCIe 搬用得多的，两边并行 | 同上，2,000 token 从 1.19 秒降到 0.86 秒 |
| 前缀复用 | 每 4,096 token 和每次回答结束存一份循环状态（约 27 MiB）到主存 | 沿用 Qwen4 的检查点和停放 |
| 草稿 | 先用提示内查找（不占显存），再试裁剪专家的 MTP（约 250 MiB）；完整 MTP 占 2.47 GiB，放最后 | 完整 MTP 会挤掉约 1,160 个专家 |

200K 显存预算 [推断]：主干和输出头 2.46，KV 1.95，循环状态 0.05，工作区 0.75，驱动与上下文 0.5，余量 0.25，裁剪草稿 0.25，合计 6.2 GiB；**专家池约 17.8 GiB，占全部专家字节的 58%**。

[推断] 速度推算：每 token 的显存读取下限约 3.5 ms（200K 约 3.9 ms）。按 Qwen4 达到的 67% 效率是 5.2–5.9 ms，再加 1–2.5 ms 没盖住的冷专家时间，约 125–160 tok/s，不含草稿。

**逐位相同怎么做**：两边都用每 32 个值一组的 int8 激活量化，块内做整数累加（没有舍入误差），再按固定顺序把各组的浮点结果相加；tanh 和平方用同一份多项式。现有 GPU 的 IQ 内核已经用每 32 个值一组的 int8 激活，要补固定的求和顺序和 CPU 版本。[待验证] 如果 CPU 因此慢 10% 以上，就退回“默认不逐位、验收时用严格模式”。

### 0.6 现有引擎：能用的和缺的

[事实] 按 fork `7e6a0ec` 逐项核对：

| 部件 | 现状 | 要做什么 |
|---|---|---|
| IQ 系列 GPU 内核 | IQ1_M 到 IQ3_S、IQ4_XS、Q4_K 都有分组和排序两种入口 | 补 768↔4096 两投影形状、新激活、按槽地址取专家 |
| CPU 专家内核 | **没有**，只有很慢的参考解码 | 新写 AVX2 和 256 位 VNNI 两版，实测选一个 |
| `mem` 的 `SlabPool` / `BudgetArbiter` | 已写好，但只有自检在用 | 拿来做槽池。**要先改**：现在 2.28 MB 的块会占一个 4 MiB 分块，浪费约 45%，需要支持一个分块放多个槽 |
| `kvcache` 的 `StateTxn` | Qwen4 在用 | 直接复用 |
| `kvcache` 的 `StateLayout` | 没有使用者 | 由 NemoChonk 第一个使用，登记每种状态怎么回退 |
| 服务层 | HTTP、排队、请求循环共用；会话停放、合批、统计写死在 `qwen4engine` | 抽出小接口，Qwen4 路径保持逐位不变 |
| 指标 | Qwen4 的 `Stats` 是私有结构；`obs` 的回执只有 Inkling 命令行在用 | 按 0.7 统一 |
| 锁页内存 | 已有 `PinnedBuffer::registered` | 复用 |

**为后续模型留的边界**：只抽已经有两个使用者的东西，不先造框架。

- 共用：专家存储与槽池、CPU 计算池、传输调度、状态事务、检查点、图生命周期、指标、对拍工具、任务测试。
- 每个模型自己写：计算图、内核形状、状态布局、模板和工具解析、草稿。
- 接口以“(层, 专家) → 若干投影，每个投影有类型和形状”为单位。两投影和 gate/up/down 三投影都能表示，以后的混合模型可以直接接。

### 0.7 指标：第一天就记录

默认开启汇总，逐层明细按开关记录；不记录内容。

| 组 | 字段 |
|---|---|
| 每请求 | 输入 / 复用 / 输出 token，首字时间，读和写的时间，结束原因，思考 token |
| 每轮 | 提交 token 数，草稿来源和接受数，执行行数 |
| 专家 | 请求数，命中数，**命中字节**，CPU 算的个数和时间，搬运字节，后台换入换出数 |
| 等待 | GPU 等 CPU、GPU 等搬运、主机等路由各多久（只记没被盖住的部分） |
| 内存 | 各类槽数、KV 已映射、显存余量、锁页量、可用主存、磁盘读字节 |
| 身份 | 引擎提交、模型文件 SHA、预设、KV 精度、CPU 指令集、实测 PCIe 带宽 |

验收看“每个已提交 token 的时间”和“每解决一题的时间”，命中率只用来解释原因。

### 0.8 质量：三件事分开测

1. **实现对不对**：同一批 token，对 llama.cpp 算 KL，并以 llama.cpp 换批大小后的自身差异为尺子。比值目标 ≤1.2，超过 1.5 不放行。长度取 6K、20K、60K、130K、200K；长文本要用推理文本，[事实] antchonk 发现代码文本看不出选块数设错。
2. **模型行不行**：先测相似行查找。[事实] [Strata #12900](https://github.com/Niko1221/Strata/issues/12900) 报告同一文件从约 13.8K 起只答对 5/30 和 6/30，唯一事实 8/8，原因未知，也没有 CUDA 对照。我们的用途正好是相似函数名和多文件代码，所以要最先测。它用来区分“模型本身的问题”和“我们实现的问题”，不阻塞性能工作。
3. **值不值得用**：现有 55 题任务测试，对照 Qwen4 的 802 / 935（85.8%）。思考强度用 high 和 max 各测。历史思考必须保留在提示里：[事实] 有来源报告丢掉后 DeepSWE 从 72.2% 降到 54.5%。

### 0.9 执行顺序

每步的判定规则在运行前写定；每步结束更新台账。没达到目标时，按等待时间分解找原因并继续优化，不停自研。

| 步骤 | 内容 | 目标 |
|---|---|---|
| **N0-a 机器** | 锁页搬运带宽；AVX2 与 256 位 VNNI 的每专家耗时（8 / 12 / 16 线程）；两者并行时互相拖慢多少；大页和锁 31 GiB 的影响 | 得到 0.4 的实测表，算出本机真正的下限 |
| **N0-b 对照** | 同一 IQ3_XXS 文件：Basalt-Ada（环境见 0.13）、Strata、antchonk（能在 Linux 构建时）、llama.cpp；同时导出真实激活，统计 down 的零列比例；8K / 32K / 128K / 200K 真实填满 | 得到要超过的数字；只占自研不用 GPU 的时间 |
| **N0-c 质量对照** | 相似行查找；55 题 | 模型本身的质量记录，与自研结果比较 |
| **N1 数值**（与 N0 并行开始） | 加载、CPU 参考、全部 GPU 算子，专家先同步搬运 | 0.8 第 1 条；现有 Qwen4 / Inkling 回归全过 |
| N2 异构写 | 槽池、CPU 池、提前路由、图切分、热度换入 | 8K 和 32K 超过最好的对照；不同放置方式输出逐位相同 |
| N3 长上下文 | 按层推进的长提示、稀疏选择、检查点、KV 增长时收回槽 | 130K / 200K 无草稿 ≥100 / ≥85 tok/s，130K 冷读 ≤25 秒；这是第一个目标，不是终点 |
| **N4 逼近极限** | 0.11 的清单逐项做；每项单独 A/B | 每 token 时间接近下限：先到下限的 1.5 倍（Qwen4 现在的水平），再继续 |
| N5 草稿 | 提示内查找 → 裁剪 MTP → 完整 MTP → 按需自训，同总显存比较 | 每 token 时间降低，输出分布不变 |
| N6 服务与任务 | 接口、工具调用、取消、恢复、两小时稳态；55 题 5 遍 | 真实任务下的速度和质量结论 |

部署不在目标内；要上线时另行批准。

条件项，只在实测指向它时才做：IQ2_S 文件（命中是瓶颈且 IQ3_XXS 质量有余）、FP8 KV、KVarN 低位 KV、映射内存直读、自训草稿。

磁盘：4090 剩 87 GB。IQ3_XXS 加 MTP 是 40.5 GB，放得下；再放 IQ2_S 要先清理。

权重许可（Mistral 5 Ecosystem Open Weight License）的使用条款要在 N0 前读一遍 [待验证]；权重不随仓库分发。

### 0.10 对原文的更正

| 位置 | 原文 | 更正 |
|---|---|---|
| §1、§9.1 | 冷专家默认全部搬到 GPU 算 | 改为由实测成本选择，预期 CPU 为主（0.4） |
| §2.1 | shortcut 接在“同一层输入” | 有独立的读取权重和 norm；共享专家读 mixer 之后的流 |
| §3.3 | Strata 只作外部对照 | ncx 已有 4090 的 GSQ-RCO 路径，是主要参考；漏了 antchonk |
| §4、§9 | 不应把全部专家锁页 | 该负例来自 Qwen4 的 PLE 表，不适用；改为先测再定 |
| §6 | 目标 ≥30，争取 45–60 tok/s | 提高到 130K ≥100 tok/s |
| §6 | 链路按 8.1 GB/s | 本机另有 12.3 GB/s 的探测值，N0 重测 |
| §3.4 | 以 3090 的 131K / 262K 数据作参考 | 来自旧引擎和 Q4_K_M，不作目标 |
| §8.3 | 首期不用图 | 切分位置从一开始就按图设计；先以普通发射验证数值 |
| §12.3 | 人工工期估算 | 删除，改用 0.9 的步骤和目标 |

### 0.11 逼近极限的探索清单

从历次探索文档、论文、参考引擎和 Qwen4 的实测经验里挑出，全部 NOT_RUN。上限是 [推断]，N2 有了实测分解后重排顺序。

| 想法 | 来源 | 针对什么 | 上限或已知效果 |
|---|---|---|---|
| 路由提前，CPU 与 mixer 同时算 | fast-local、Strata | 冷专家等待 | 命中 90% 时约 2.8 ms/token 里能盖住的部分 |
| CPU、PCIe、GPU 三路按实测成本分工 | 本机旧实测、antchonk | 冷专家等待 | 受双通道内存 36 GB/s 限制：命中 90% 时下限 1.8 ms |
| 专家内存用大页，CPU 内核用 256 位 VNNI | 本机旧实测 | CPU 计算 | 旧引擎内 43.5 µs/MB，压测 28–34 |
| 按“省下的等待时间 / 字节”选驻留专家 | Tundra NCX | 命中 | 旧模型上推算不到 1%；这里先用路由记录离线比 |
| 下一层权重提前读进 L2 | Qwen4 `AHEAD` | 主干 | Qwen4 短上下文 −13.5% |
| 投影和归一化等小内核合并 | Qwen4 `FUSE`、chonk.cpp | 发射开销 | Qwen4 −1.9% 每轮 |
| 循环状态延迟提交，并让状态留在 L2 | Qwen4 `Lazy`、GDN-L2 文档 | 验证轮 | 状态只有 24 MiB，比 Qwen4 更可能留住 |
| 索引打分：抽样阈值、多行共读、按实际长度发射 | antchonk、Strata、Tundra #83 | 200K 写 | 索引读取约 0.44 ms/token |
| 专家输出按列分段，留在 L2 | Shifter | 长提示 | Qwen4 上推算约 5%；这里每专家输出只有 768 维，要重算 |
| FP8 KV，省下的显存给专家 | 官方原生格式 | 200K 命中 | 约 450 个专家 |
| CPU 的 down 投影跳过零列 | Basalt-Ada（0.13） | 冷专家等待 | 取决于零列比例，先测；可做到逐位相同 |
| 用本机流量训练草稿 | Qwen4 草稿微调 | 每轮 token 数 | Qwen4 每 token −17.7% |
| IQ2_S 文件 | 发布方 | 命中和传输 | 专家字节少 8.6%；质量另测 |

### 0.12 从 Water 和 NaBi 补充的五条（v3.0.568）

来源是 Water `c7fae9d` 的源码、实测笔记和失败记录，逐条核对过；数字都是它自报的，没有在我们机器上复现。

1. **全部专家在显存里时，一步要多久。** [事实] RTX 3090、1.5 位专家：位置 500 为 6.05 ms，位置 16,000 为 6.4–6.5 ms；三个流并行，内核合计 10.0 ms，压在 6.7 ms 里；16K 提示约 5,100 tok/s。[推断] 它每 token 约读 3.7 GB，约为带宽下限的 1.5 倍，和 0.5 推算用的 67% 效率一致。所以“GPU 部分 5.2–5.9 ms”有了旁证，冷专家等待要另加。
2. **N1 对拍要分两种：自由路由和固定路由。** [事实] 它在 Qwen4 上只把第 0 层不到 1% 的权重改动一个最小刻度，KL 就有 0.036；固定专家选择后，前几层的 KL 去掉约 95%。[推断] 只看自由路由的 KL，会把选专家的翻转当成内核错误，或者掩盖内核错误。做法：用 llama.cpp 的路由逐层对拍数值，再单独报告路由翻转率和自由路由的 KL。
3. **草稿越长，冷专家越多。** [事实] 它在 DeepSeek-V4.1 上，一次验证 6 个 token，不重复的专家是单 token 的 3.2–3.8 倍；每产出一个 token 要用的专家，数学题从 240 降到 197，散文反而升到 394。[推断] N5 选草稿长度时要把冷专家的 CPU 时间算进去，不能照搬 Qwen4 的长度。
4. **命中率只用没参与挑选的数据报告。** [事实] 同一来源：按校准文本选出的常驻专家，校准时覆盖 94.5%，换文本后只有 75.6%。
5. **1–8 行时，GPU 不按专家合并。** [事实] 它试过两次，绝大多数情况更慢：重复的专家已经在 L2 里，合并反而造成快慢不均。CPU 侧和长提示仍然要合并，每个专家只读一次。

新增两个待办：down 投影按输入维拆块（N4，先看内核时间再决定）；K 减均值后存 4 位（条件项，FP8 KV 之后，且显存确实不够时）。

不做：重新分配专家精度、Water 的新编码、NaBi 的单次发射排队。理由见 [核查结论](README.md)。

### 0.13 从 Basalt-Ada 补充的内容（v3.0.569）

来源是 [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada) `ae4b8b59` 的源码、PR 和自报实测；引用到的部分都对照过源码或 PR 原文，速度数字没有在我们机器上复现。[探索文档](Basalt-Ada-NemoChonk95B-SM89-Hybrid-Optimization-Exploration.md) 的九项逐项判定见 [核查结论](README.md)。

1. **down 投影可以跳过激活为零的列，并且输出逐位不变。这是这次最值得测的一条。**
   - [事实] 激活是 `relu(…)²`，它的[源码注释](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/kernels/cpu/mxfp4_avx512.cpp#L329-L336)写明隐藏值“大多是精确的零”，所以 CPU 只读用到的列。没有给出比例。
   - [事实] 它用 FP32 算，和密集版不逐位相同。[推断] 我们按 0.5 的约定在块内做整数累加，零列贡献恰好是 0，跳过不改变任何一位；量化后变成 0 的小值也能一起跳。
   - [推断] CPU 路径受内存带宽限制，少读就是少等。我们的 4 位重排格式每专家 3.44 MB，文件原格式平均 2.28 MB；down 按列存放后，**能跳过的列超过约 67% 时，重排格式才比原格式读得少**。一次跳 4 列比逐列跳容易实现，但能跳的更少。
   - 代价：全部专家按重排格式存要约 46 GiB 主存，和 GPU 上传用的原格式（30.5 GiB）放不下两份。候选做法是只给长期不在显存的专家存重排格式。
   - 规则：先用真实激活统计零列比例（N0-b 一起做），再定 CPU 的专家格式；在此之前 N0-a 的格式结论只算“密集时”的结论。
2. **激活的软截幅要用同一份算式。** 0.3 第 5 条的 `16·tanh(x/16)` 在 CPU 和 GPU 的数学库里结果不同。[事实] [#367](https://github.com/KurrynDev13/Basalt-Ada/pull/367) 在真实专家上测到，CPU 与 GPU 的 up 投影每 16,384 个值有约 5,800 个不同，改成同一份算式后为 0。我们用只含乘加和一次除法的近似式，两边逐位相同，误差对双精度参考单独报告。
3. **循环层的长提示内核要单独写。** [事实] 沿用写路径的逐行内核会明显变慢：分段预取版在 4090 上让 16K / 64K 整段提示快 5.3% / 6.9%（[#335](https://github.com/KurrynDev13/Basalt-Ada/pull/335)）；BF16 张量核版把 4060 Ti 上 16K 提示的循环扫描从 1,064 ms 降到 290 ms（[#324](https://github.com/KurrynDev13/Basalt-Ada/pull/324)），要占 62 MiB 工作区，状态误差约 3e-3。顺序：先写 FP32 分段版，再测张量核版，后者按有损改动过质量门。
4. **长提示一遍专家供更多 token 用。** [事实] 它一遍最多过 3 个 16K 块，另加不超过 4K 的尾块，每个整块多占约 0.56 GiB。[推断] 200K 配置下冷专家约 12.7 GiB，按 12.3 GB/s 搬一遍约 1.1 秒；130K 提示从每遍 32K 改为 48K，少搬一遍。多占的显存会挤掉专家，块数按两者的实测时间选。
5. **短追问怎么分给 CPU 和 PCIe。** [事实] 它按行数从多到少排序，依次搬进显存，直到再搬一个会比 CPU 算完剩下的还晚；CPU 一个任务的成本算作“一半是读权重，一半随行数”，搬运和 CPU 的单价都用上一层的实测更新（[源码](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/src/models/mistral5/routed_split.hpp#L61-L99)）。N2 采用这个结构，系数用 N0-a 的实测值。
6. **主机等待的规则。** [事实] 它修过一个问题：GPU 用宽松读看到完成标志后，必须再做一次系统范围的获取屏障，才能读 CPU 写好的结果（[源码](https://github.com/KurrynDev13/Basalt-Ada/blob/ae4b8b5964920cb0d6b2d8c9796136f43f2e7f2f/include/basalt/kernels/doorbell.cuh)）。图里如果用标志位等 CPU，照此实现，并测取消、超时和迟到写入。
7. **它的 CPU 内核不能直接当本机的参考速度。** [事实] 它的 IQ3_S 解码用 AVX-512 gather；我们在本机实测，编译器生成的 gather 让同一内核慢到约 4.7 ms/专家，去掉后约 1.24 ms（都是单核初测）。[推断] 原因是本机处理器的微码缓解措施。对照结果里要注明这一点。

**在本机运行它**：[事实] 驱动 610.57 满足它的要求（R580 以上）；系统 glibc 2.36、GCC 12 都低于要求（2.38 / GCC 13）。[待验证] 用自带新版 glibc 的隔离目录运行发布包，不动系统和驱动；跑不起来就不投入更多时间。

### 0.14 N0-a 实测（v3.0.570）

回执：`ledger/tools/q4/results/nemo_n0a_20270102/`。激活是随机数（没有零列），CPU 和 PCIe 各自单独跑。

| 项目 | 实测 | 定案 |
|---|---|---|
| 冷专家 | CPU 101 µs（12 线程，4 位重排格式）；PCIe 12.17 GB/s，每专家 188 µs | 默认 CPU 算 |
| 内存格式 | 每层 2–4 个未命中：原格式 142 µs，重排格式 100 µs | 重排格式，并改为逐列跳零（见下） |
| 线程 | 12 线程与 16 线程差 2.8%；每层只有 1 个未命中时 8 线程更快（108 µs，12 线程 138 µs） | 默认 12，随任务量调整 |
| 512 位指令、大页 | 都没有更快 | 不用 |
| 锁 31 GiB | `mlock` 超出系统限额；向 CUDA 登记成功，12.2 秒 | 用 CUDA 登记 |
| CPU 与 GPU 逐位一致 | 五种 IQ 格式全部相同，自检 1,088 / 1,088 | 0.5 的设计前提成立 |

[推断] 每 token 的冷专家时间（ms，密集激活，没有计入 GPU 同时计算能盖住的部分）：

| 命中率 | 每层未命中 | PCIe 搬运 | CPU 计算 |
|---:|---:|---:|---:|
| 80% | 2.0 | 10.5 | 5.7 |
| 85% | 1.5 | 7.9 | 4.3 |
| 90% | 1.0 | 5.3 | 3.0 |
| 95% | 0.5 | 2.6 | 1.5 |

- **零列比例**（0.13 第 1 条）：[事实] int8 量化后 88.3%–89.3% 的列是零，三份公开文本一致；相邻 4 列全零的只有 62.8%–64.9%。按事先写的规则，先写“重排格式 + 逐列跳零”的内核，计时通过才算数；已通过，见 0.15。
- **CPU 和 PCIe 同时跑**：已重测，见 0.15。
- 主存：全部专家按重排格式要约 46 GiB，加上 GPU 上传用的原格式 30.5 GiB，放不下。新内核的存放格式要一起解决这个问题。

### 0.15 N0-b 第一部分实测和新目标（v3.0.571）

回执：`ledger/tools/q4/results/nemo_n0b_20270102/`。

- **跳零内核采用**：up 用 4 位重排格式，down 按列存放，只读非零列。真实激活下平均每专家 103.3 → 83.1 µs；12 线程、每层 2–4 个未命中时约 72 µs。输出逐位不变。
- **CPU 和 PCIe 同时跑**：PCIe 保持约 12 GB/s，CPU 从 101 变成 147 µs，合计顶到 35 GB/s 内存带宽。默认仍由 CPU 算；[推断] 未命中多时两条路一起用约快 18%，N2 按实测成本分工。
- **要超过的对照**（Basalt-Ada，同一文件，本机实测）：

| 提示长度 | 读 tok/s | 写，无草稿 | 写，默认草稿 |
|---|---:|---:|---:|
| 8K | 约 1,750 | 141–151 | 183–230 |
| 32K | 约 1,860 | 148–149 | 186–265 |
| 125K–141K | 约 1,860 | 126–136 | 172–208 |
| 163K–180K | 约 1,870 | 126–133 | 146–189 |

- **目标上调（替换 0.9 里 N2、N3 的数字）**：
  - N2：8K 和 32K 无草稿 >151 tok/s。
  - N3：130K 无草稿 >136，180K–200K >133 tok/s；130K 冷读 ≤25 秒不变，对照是 67–76 秒。
  - N4：每 token 时间先到下限的 1.5 倍，即约 5.3 ms（约 190 tok/s），再继续。
  - N5：带草稿时，130K 散文和代码 >208 tok/s。
- [推断] **长提示是差距最大的地方**：冷专家每遍约 12.7 GiB，按 12 GB/s 搬一遍约 1.1 秒，130K 分 4–5 遍只要约 5 秒；对照要 67 秒以上，时间不在 PCIe 上。优先写 IQ 张量核的长提示路径。
- [事实] 对照的显存放 58% 的专家，写的命中率是 93%–99%。[推断] 每 token 约 3–20 个未命中，比 0.4 表假设的少；GPU 部分的效率因此比冷专家更重要。

### 0.16 N1 完成和首次测速（v3.0.572）

回执：`ledger/tools/q4/results/nemo_n1_20270102/`。

- **N1 数值部分完成**：[事实] CPU 参考、显卡单块、整个模型三级都与 llama.cpp 对齐；专家的放置不改变短批输出的任何一位。0.5 的前提在整模型上成立。
- **首次测速**（每层 280 槽，未调优）：8K / 32K 读约 3,750 tok/s，写 96–99 tok/s，命中率约 94%。N2 的目标（写 >151 tok/s）还没有达到。
- **写路径下一步，按占用排序**（8K，10.1 ms/token）：
  1. 主机发射约 3.7 ms：每层在“需要知道路由”处切成两张 CUDA 图。位置相关的参数改成从显存读。
  2. 等路由 3.1 ms：[推断] 其中一部分是显卡因发射慢而空等，改图之后重测再定。
  3. CPU 算冷专家 2.4 ms：被换出的专家在空闲时重排成 CPU 格式，初始放置按热度而不是编号。
- **长提示已按层推进**：一层的专家一次供 8,192 个 token 使用，每部分 1,024 个。[推断] 130K 光计算约 4,300 tok/s，另外每遍搬专家约 0.5 秒（16 遍约 8 秒）；25 秒目标需要约 5,200 tok/s。两处都要改：稀疏层的计算（每 token 10.5 µs，循环层 4–5 µs），以及每遍供更多 token 使用。

## 1. 决策摘要

> 本节为 v1.0 原文。执行顺序、默认路径和目标以第 0 节为准。

**可启动落地、值得优先做，但不能把“能加载/短跑 120 tok/s”直接当作 200K 稳定生产验收。** 这个模型与用户过去尝试的 Qwen3.8-Flash-Next 一样需要异构，区别在于它最适合把 90.2B 路由专家的压缩字节放在主机内存，由 GPU 执行绝大多数热/冷计算，而不是全盘 SSD 串行读取。NemoChonk 的8层稀疏注意力相对 32 层递归 GDP，原生 FP8 K/V + 独立 indexer 本身已非常省内存；真正瓶颈是 expert traffic 与 130–200K index scan、长 prefill 以及原生 MTP 的空间/速度取舍。

建议不重写 Astral 为 llama.cpp，也不直接搬 SM120 NVFP4。先用最新 chonk.cpp 同权重黑盒验证能在用户硬件上完成 130/200K，再把正确的模型数学、CPU/GPU所有权契约与少量精确 CUDA 算子迁入自己的 Rust/CUDA runtime。使用用户拥有的充足RAM避免对Gen5 NVMe的依赖。第一阶段禁用近似路由、CPU lossy quant、压缩未验证的 KV、任何跳算；保持同权重与正确 reference 的功能等价。

| ID | 实施工作 | 核心产出 | 决策 |
|---|---|---|---|
| NC-00 | 合法权重/硬件清单+同文件外部控制 | 固定revision、hash、参考引擎短/长测试、真实显存/PCIe | P0 |
| NC-01 | NemoChonk GGUF加载、文本tokenizer和真实架构 | 40block/72子层映射、2投影专家、GDP3/DSA/wide residual | P0 |
| NC-02 | 精确SM89数值reference | CPU reference、GPU各算子/逐层、32/128/2048以上输出合同 | P0 |
| NC-03 | RAM→GPU专家缓存及异步重叠 | 固定地址slots、精确top10、known-route prefetch、事件与统计 | P0 |
| NC-04 | FP8/高精度KV、indexer、长prefill预算 | 131K/204.8K可运行、低workspace全局top2048、逐段一致 | P0 |
| NC-05 | 原生 MTP1/2/3、事务式验证 | target-first共用验证纪律，draft cache/回退，接受率及每轮成本 | P1 |
| NC-06 | 低bit KV精度tail及 CPU冷专家替代 | 只有确定内存/传输瓶颈才进入；单项A/B，质量门 | P2条件 |
| NC-07 | 多轮真实 Agent/API/生产候选 | Chat/Responses解析、单会话恢复、真实编程、长稳态和资源保护 | P0 |
| NC-08 | 性能归因与候选发布 | 同权重对比、可回滚feature flags、独立CI、开关收敛 | P0 |

关键优先级：**先有正确 target，再上异构缓存，再扩大窗口，再MTP，最后才尝试进一步 KV 压缩**。NC-00 外部验证和 NC-01 schema 可并行；其它遵循依赖关系。NemoChonk 是独立模型profile，不能在 24GiB 同时常驻现有Qwen4满配；调用时使用经批准的独占测试窗口。正式双模型切换/常驻管理是后续独立决策。

## 2. 模型与量化的真实合同

### 2.1 原生架构：与Qwen4绝非直接替换 loader

[原模型卡](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview)、[原 params.json](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/blob/main/params.json)、[官方 vLLM 参考](https://github.com/mistral/Mistral5-NemoChonk-Preview)。95.2B总、6.7B active、context max 1048576、n4-v6约262144词表。官方硬件 H100/H200；不等于4090可直接运行原厂vLLM。正式生产 text profile先不加载 vision；未来视觉另行测试。

| 部件 | NemoChonk规格 | 迁移关注点 |
|---|---|---|
| 主干 | hidden3072，72子层标识，40执行blocks | 不能把72个编号当72层完整attention；GGUF实际 tensor 和 pattern映射 |
| mixer | GDP3（32），DSA稀疏MQA（8） | 不能直接当现有GDN/QSA执行；需独立数学、状态 |
| MoE | 28块；512 routed、top10、1 shared | 目标专家是 up/down 两投影，latent768 / FFN4096，非 Qwen gate/up/down |
| router | normalized sigmoid、score-space balancing bias、routed scale3.16 | bias用于选专家、归一化用何值必须与 reference核对；不许近似替换 |
| 路由激活 | squared ReLU + tanh clamp(scale16) | 明确运算次序、精度，不是SwiGLU |
| shortcut MoE | router/latent 读 mixer **之前**的残差流，有独立的读取权重和 norm；共享专家读 mixer **之后**的流（见 0.3） | **已知目标route可以和 mixer 计算重叠**，不必预测未来token |
| residual | 3路wide residual；GGUF 已给出最终 3×3 矩阵，运行时不需要 retention 公式 | state/layout不同于现有QwenHC，需单测 |
| GDP3 | 24 Q/K heads×128、24 V×64、conv4、softplus decay、mamba2 gate、3 Householder | recurrent矩形状态 FP32、conv边界、chunk/step、快照都需保真 |
| DSA | 16Q×256、1 KV×256；index4Q×128、top2048、NoPE、FP8 index/KV | 独立索引与主K/V；同一物理cell/逻辑位置；无RoPE != 随意改pos |
| MTP | 官方1层、depth3、最后target activation、MoE + DSA、自有draft索引/KV | 非DFlash2、非DSpark；需实现模型自身输入/状态，官方draft KV非FP8配置 |
| 词表/模板 | 262144，Mistral reasoning low/high/max | 用户xhigh映射max需显式、保留潜在差异；不能拿Qwen模版缓存互用 |

Qwen4既有 FP8 KV、CUDA grouped experts、state park、MTP验证纪律、session/API可复用工程思想；数学路径必须新建。模型本身参数跨72子层编号（MoE FFN可能融合进相邻mixer执行块），NC-01 从官方pattern/实际metadata生成执行计划，不硬写“每隔N层DSA”。

### 2.2 精确文件与推荐

量化发行：https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF  
固定 HF revision **e91443894077fb5c48c426c242fe05e277bf9137**，HF API 文件元数据（未下载整个35GB权重，SHA为发行方LFS值，落地时完整验算）。

| 文件后缀 | 文件 bytes | 整体GiB | 不含embedding的GPU权重GiB（卡中四舍五入）| SHA256 |
|---|---:|---:|---:|---|
| IQ3_XXS | 37,009,231,456 | 34.46753 | 32.95 | 2cf406d8e2e4d1ac09012c77a5e47a0933ff91d2a80b174dffa053b067285276 |
| IQ2_S | 34,051,706,464 | 31.71312 | 30.19 | b069ce9b8cccaf8d7fd03c632e9558d175b5d6b530da5990813cab950755816d |
| MTP-MXFP4 | 3,530,486,464 | 3.288 | 未按GPU逐tensor分解 | 4942af977da20f2b75220d138f9bbbf43196831cc9ce42111c9b803b9dc879fd |

文件全名：`NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-{IQ3_XXS|IQ2_S}.gguf`，侧车 `mtp-NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf`。模型未修改，不使用uncensored/Heretic版本做严格质量baseline。Embedding 262144×3072 BF16 = 1.5GiB，CPU按行取（非矩阵乘、与模型文件的bpw定义不同）；output独立、GPU矩阵乘。侧车、vision projector不计主模型bpw。全权重并不能全GPU常驻；异构为必要路径而非选择。

RCO按tensor分配，不是统一IQ3_XXS。模型卡的路由分配（每列28 tensor）：

| 标称文件 | up各类型 | down各类型 | output |
|---|---|---|---|
| IQ3_XXS 3.00 | IQ2_XS1、IQ2_S5、IQ3_XXS10、IQ3_S12 | IQ2_XXS2、IQ2_XS6、IQ2_S8、IQ3_XXS11、IQ3_S1 | IQ4_XS |
| IQ2_S 2.75 | IQ1_M1、IQ2_XXS1、IQ2_XS2、IQ2_S9、IQ3_XXS11、IQ3_S4 | IQ2_XXS6、IQ2_XS8、IQ2_S9、IQ3_XXS4、IQ3_S1 | IQ4_XS |

217个被搜索的非路由tensor涵盖GDP投影、共享专家和output；DSA投影、dense FFN、latent外围投影为Q8_0/BF16、norm/router等F32/BF16。具体 [tensor-allocation](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137/tensor-allocation)。因此缓存slot和kernel需要按 up/down 各自类型及shape分桶；不能将所有矩阵repack成新格式导致二次量化。

### 2.3 质量：优先3.00，2.75仅在实证有价值

同一作者high档、5项均值；数学/GPQA/LCB多个runs，TB/DeepSWE单run。不是4090 GGUF异构长窗质量，部分评测dequant后在vLLM跑。

| 版本 | AIME25 | GPQA-D | LCBv6 | TB2.1 | DeepSWE1.1 | 均值/保留率 |
|---|---:|---:|---:|---:|---:|---:|
| 原始MXFP4 |93.96|89.56|88.57|86.52|70.80|85.88/100%|
| IQ3_S 3.25 |92.71|89.39|89.14|87.64|69.91|85.76/99.9%|
| IQ3_XXS 3.0 |92.08|90.91|89.90|86.52|69.03|85.69/99.8%|
| IQ2_S 2.75 |90.21|90.07|87.81|87.64|68.14|84.77/98.7%|
| IQ2_XS 2.5 |91.67|90.74|88.00|77.53|60.18|81.62/95.0%|
| IQ2_XXS 2.25 |93.33|88.89|89.71|82.02|57.52|82.29/95.8%|

两个目标档仅差2.75GiB左右文件容量，但专家cache能多驻留，真实命中率/传播成本必须同任务测。2.5/2.25档在Agentic任务掉分明显，不作为首期上线候选。官方AA Intelligence Index v5.0.2同表：NemoChonk max 35.6、Qwen4 xhigh 24.7、Qwen3.8 Flash-Next 28.2、Inkling2 Small30.7；指标不是用户本地量化/实际仓库任务结果。NemoChonk可能作为复杂任务的高质量慢模型，Qwen4保持日常高吞吐模型，最终根据秒/成功任务和质量决策，不直接替换。

权重许可证 Mistral 5 Ecosystem Open Weight License（不是Apache/MIT）；GSQ文件遵循原模型许可。先确认本地使用、对外API/分发的条款与本项目相符，尤其不把模型制品随公开引擎仓库再分发。代码许可与权重许可分离。

## 3. 两个指定项目、同权重外部基线及可迁移方向

### 3.1 NimbleChonk：学习系统分层与正确的长窗成本，不搬其假定

main 固定 [7c01a6dd26fd4a54446f6de153fadff290ced216](https://github.com/hamb1y/nimblechonk/tree/7c01a6dd26fd4a54446f6de153fadff290ced216)。实际 main 源码 version.h 是1.2.5；README的v1.4发布实物固定 [c0575954086b4bf2b4d7353f1790237a3dba237d](https://github.com/hamb1y/nimblechonk/releases/tag/v1.4.0)，两树分叉，以下引用main为源码设计证据、release为性能来源，不混用。主路径 C++20/CUDA/NVRTC、不同CPU SIMD分派、原生MXFP4 packed专家、VRAM/RAM/SSD层次、radix会话恢复。其 native bundle 不是标准GSQ-RCO GGUF，Ada只是编译检查（两种代表kernel、多架构），sm120 RTX5070Ti端到端实测。许可证 [NOTICE](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/NOTICE#L4-L24) 自有Hamb License非OSI，不默认可复制，原ChonkStream部分另MIT；优先独立实现协议/架构，不复制受限部分。

| 同项目性能 | 硬件/条件 | 实际读法 |
|---|---|---|
| 78.0 cold →164.8/168.1 warm | v1.4 RTX5070Ti 16GB + Ryzen9900X/30GiB DDR5，45→512、3次greedy | 热缓存同输出，不是SM89 |
| Pi agent median169.9/mean168.8；1% low81.8 | 8请求、11467生成token、medium effort | 短样例，非xhigh/200K |
| 109193输入后256输出74.2/92.0，prefill3406 | 5070Ti+i7-14700、历史配置 | 真实长窗锚但非用户CPU/GPU |
| 早期213.4 math | 旧版数值修复前，短重复数学，spec | 不当当前性能 |
| 256位置量化检查 top1 100%、median KL .00034 | 特定短检验 | 不等价长窗整题/生产质量 |
| MTP | 专用裁剪草稿、B2验证、2bit192专家示例及固定32768对 | 不能当完整官方 MTP-3 |

[README/BENCHMARKS](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/BENCHMARKS.md#L20-L35)、[GPU attention](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/core/kernels/gpu/attn.h#L57-L79)、[CPU dispatch](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/core/common/cpudispatch.cpp#L26-L48)、[draft定义](https://github.com/hamb1y/nimblechonk/blob/7c01a6dd26fd4a54446f6de153fadff290ced216/core/spec/mtpdraft.h#L1-L40)。

其主干原生FP8每层每token K/V 516B+index132B（含该实现row scale），×8=5184 B/token，131072为648MiB、204800为1012.5MiB；未计MTP、GDP、workspace与pool对齐。它的 CPU 高速路径要求VBMI等组合，Cascade Lake Xeon4216虽有AVX512 VNNI，不等于Zen5 AVX512/VBMI，预期原分派选AVX2；上线前查CPU flags/内存NUMA，用实际指令和吞吐门验证。候选可借鉴固定专家槽、精确输入输出、统计与cache恢复、host RAM 异步管道；**先不搬 RHT4 GDP、裁剪草稿、CPU vision/head2 量化**，这些会改变数值或与本模型合同无关。

### 3.2 fast-local-nemochunk：最值得借的是 shortcut 已知路由 I/O 重叠

固定 [72b5c5d90010beac4921d4d66655f274086533ff](https://github.com/mtanski/fast-local-nemochunk/tree/72b5c5d90010beac4921d4d66655f274086533ff)，llama.cpp 80ca635e13 + chonk.cpp v1.1 的四提交栈（chonk补丁6cca8f10、fusions127a5b1c、缓存d57577a0等）。MIT；复用具体代码应保留许可声明及上游NOTICE，移植测试优先。原作者24GB RTX4090＋32GB DDR5＋Gen5 NVMe；用Q8_0-MXFP4 target、Q3Kout/Q2Kexp MTP2、q8_0 KV、-c16384，和GSQ-RCO不同。

| 公开数据 | cold | warm | 4157 in prefill | 4157→128 decode |
|---|---:|---:|---:|---:|
| stock v1.1 + MTP2 |36.3|39.0|853|30.7|
| io_uring 8G |106.89|121.83|925.2|78.94|
| 8G + S3-FIFO |103.32|119.16|926.0|87.87|
| 6G L2 |107.1|118.6|913|75.7|
| EXL3 sc3.12+MTP2 |153.5|141.6|2187|143.2|

短测51→256；长一点的是4K，而非130K。S3-FIFO一行与iouring一行MTP接受率38.7→51.2%，作者未干净分离原因，不能直接叠加增益。Exp35 MTP2曾使4K从35.13降到30.68，少1535MiB L1；MTP3相对MTP2另一次4K约−12%。WT2 PPL从6.6753→6.7217（+0.0464，约+0.70%），比较64×512切段中每段后255位置、非32K连续。核心风险：高速preset使用margin stickiness，将部分未命中的原选专家替换成近分数已驻留项，cache大小变化本身会改变输出；曾仅改变60MiB cache使PPL越过其质量门。对用户不接受这一改变。原仓库有exact preset，须实测该路径而不是用近似数据估计。

- [实际 shortcut](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/models/nemochonk.cpp#L245-L272)：同一层输入先得到 router，再异步提交所需专家读取，mixer及shared FFN与之重叠，routed expert真正消费前等待。对RAM路径用H2D完成event；不需NVMe sentinel或投机替换。
- [cache入口](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L6311-L6327)、[等待点](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L6520-L6552)、[近似路由代码](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L4767-L4918)、[Exp log](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/EXPERIMENT_LOG.md#L641-L655)。
- 对32GB RAM设计三层exclusive GPU L1→pinned RAM L2→SSD读取、S3-FIFO、io_uring及O_DIRECT预填。用户62.5GiB足以容纳整个GSQ压缩文件+运行时，优先普通完整只读RAM backing、少量 pinned staging 双/多缓冲；在冷热prefill时控制CPU内存拷贝与锁页，不将全部几十GB锁页。SSD主要储存权重/冷启动，稳态绝不靠SSD按专家读取。
- 原文独立draft预取冷专家曾导致4K −3.1%，应先保证同层已知路由预取，未来预测投机只能是后台低优先级、无副作用。
- 五个融合点 softcap+ReLU²、HC read/write、GDP gate/rollback-safe direct write只在对照数值过门后选择。外部41 case standalone harness不代表模型端到端精确或用户SM89量化合同已经通过。

最值得直接参考的是 **模型依赖图**，不是三层缓存原样复制或近似路由。第一阶段真正需要全局缓存以实现动态分配与高效 grouped kernel；若预取未命中，必须读真实专家，不能选择相似专家。

### 3.3 同权重引擎基线与对比表

直接使用GSQ-RCO量化的同卡外部锚点是 chonk.cpp v2.4.1（需固定版本和完整文件hash）：RTX4090，ISTA IQ3_XXS + 原生MXFP4 sidecar MTP-2；22.6GiB peak VRAM、33.7GiB RAM、15.6GiB expert cache，cold101.87、warm127.48、edit103.55 tok/s。未公开充分prompt长度/seed、只有少量prompt，不能承诺130/200K。-ot比较同时关闭草稿和cache，不能将速度差全归给缓存。原文 [bench](https://github.com/V3sr/chonk.cpp/blob/main/docs/benchmarks/nemochonk.md)。

| 路线 | 精度 | 适配意义 |
|---|---|---|
| chonk.cpp v2.4.1 | 同ISTA IQ3_XXS、MTP2 | NC-00 最强黑盒执行参考 |
| fast-local | Q8_0-MXFP4、量化draft、部分近似路由 | 精确shortcut overlap、缓存事务；质量数字不是GSQ |
| nimblechonk | native MXFP4/SM120、定制draft | KV成本、缓存与硬件dispatch；不作SM89对照 |
| Strata ncx | 支持 GSQ-RCO 文件，有 4090 实测（见 0.2） | 主要参考之一；利用历史同机 Strata 经验 |
| antchonk | 同一发布者的 GSQ-RCO 文件，CPU 算冷专家（见 0.2） | 与本机瓶颈最接近的公开设计 |
| ZeroLattice | 5090/2.18bpw、自有布局 | 0 offload的26.5GiB主权重已超4090，低bit质量不同 |
| 本引擎 | 原生Qwen4/Inkling | 复用GPU/CPU工程组件、API和验收；新模型单独profile |

既有 ZeroLattice 报告的332.9 tok/s 是 GPU graph replay，1830tok/s是提示已知编辑草稿的有效生成，不是未知编程，2M的上下文状态关闭draft/shortlist。此处不使用其营销数字作预期。Strata的 DMTP 和模型原生 MTP 不可混为一谈，控制组注明草稿版本。 

### 3.4 必须补齐的源级限制和真正的精确基线

- fast-local 的历史 exact 实测 [Exp38a/b](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/EXPERIMENT_LOG.md#L203-L220)：12GiB L2，未开MTP、L1 13081MiB，短42.73/66.09、4K prefill966.8、decode56.57；MTP2、L1 11806MiB，短49.32/69.86、4K905.6/53.31。比宣传数字更适合作精确异构压力参考，但原模型格式不同，不是最终 exact preset 的同机全功能新跑分。preset仅不新增 margin 环境变量，执行时清理继承 `LLAMA_MOE_MARGIN_*`/MISS_DROP 等并遥测 substitute=drop=0。[脚本](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/scripts/run_chonk.sh#L103-L126)。
- **fast-local 的选择性流式prefill不能直接支持本IQ3_XXS**：`begin_prefill` 要求单CUDA、CPU share=0、连续两矩阵且都为GGML_TYPE_MXFP4，否则回退。[源码](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L5815-L5849)。本项目需要真正混合dtype的按专家聚合、分组搬运与不同 stride/layout，逐形状记录 fastpath/fallback，不能引用其925tok/s作为IQ预填预测。其图内lookup/fill也只在特定≤8行、pinned专家条件可用，mmap不是同一合同。
- [fast-local cache test](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/tests/test-moe-cache-ops.cpp#L612-L680) 多次同graph重放，逐项核查cache slot/map/LRU/clock等；[混合prefill、draft、shift测试](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/tests/test-moe-cache-ops.cpp#L983-L1045) logits NMSE受控，不是所有logits bit-identical。移植这种状态验证风格，并新增异步复制失效、MTP撤回、长窗索引等压力例。
- [NimbleChonk release 性能方差](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/docs/PERFORMANCE_VARIANCE.md#L5-L24) 202.23 vs 161.35是旧数学第三遍的MTP/B1，无输出hash。值得研究其[CPU/GPU同权重迁移曾漂移](https://github.com/hamb1y/nimblechonk/issues/6)：W1 activation rounding不同产生同seed输出变化，发布分支[修复提交](https://github.com/hamb1y/nimblechonk/commit/7eb6308eca967c3af77af53736e57cb4b39cd0ee)。Ada社区 [RTX4070复核](https://github.com/hamb1y/nimblechonk/issues/10) 在1024ctx、4088位置NVFP4 GDP KL=.012339/top1=95.377%，MXFP8 GDP .007746/96.526%（原生MXFP4权重+F16 KV llama reference），不是长窗、不是完全无损。证明需要测试固定route、精确rounding和跨CPU/GPU迁移，而非PPL接近就放行。
- NimbleChonk是热GPU、温RAM CPU执行、冷SSD的混合路线，[tier](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/core/tier/tier.cpp#L1844-L1869)；[有限前瞻](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/core/tier/tprov.h#L53-L79)。SSD前瞻不是RAM→GPU DMA。已在RAM时盲目前瞻可能反慢；用户CPU弱于Zen5，冷CPU计算必须另过门。
- chonk v2.4.1 launcher [654312d0192932a4abcab2043c8fa10ca48a52e4](https://github.com/V3sr/chonk.cpp/tree/654312d0192932a4abcab2043c8fa10ca48a52e4)，engine 5234e8a3778cffc64ef9724629a20f35d79430bd，llama.cpp base 80ca635e13fe0baadbb82861e5937b0400ce7ba2。 [release](https://github.com/V3sr/chonk.cpp/releases/tag/v2.4.1)。launcher `estimate_context_mib` 按index head_count估算，可能多算4查询头；[实际index reshape](https://github.com/ggml-org/llama.cpp/blob/80ca635e13fe0baadbb82861e5937b0400ce7ba2/src/models/nemochonk.cpp#L319-L347) 是单index key行。以实际pool分配作准，不靠公式调低安全余量。
- 独立长窗存在明确实测：[Strata 3090、Q4_K_M](https://github.com/Niko1221/Strata/blob/main/docs/benchmarks/2026-12-17-nemochonk-nano-95b-rtx3090-pl280w.md) commit 783a94ad7、Threadripper Pro3945WX、Gen4x16、125GiB。131072 plain prefill507.73/decode59.10，MTP2 423.02/67.03；262144 plain448.00/58.42，MTP2 393.27/53.23。每次生成128，状态重置。这是长窗原生模型可行性参考，不是4090+IQ3结果；MTP在长窗可能净负收益。

## 4. 当前 Astral 与同机历史台账：复用什么，缺什么

入场快照：[main 7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201)、[CodexGame 4090-report f8c5f3479e96fdee00cf5af91e028970e8213f35 v3.0.563](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger)。同轮再次核实远端HEAD。v563 main未部署；生产目录最后登记92f063c+@3停服务，实际live状态未确认。不得从代码main推出当前线上版本。

| 当前代码 | 可复用部分 | Nemo需要新增/验收 |
|---|---|---|
| [model lib](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/lib.rs#L10-L15) | 模块边界、模型业务接口 | 新 Nemo module，不污染qwen4 |
| [qwen4 config](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/config.rs#L21-L29) | shape validation风格 | GDP3/DSA/72编号→40block执行计划 |
| [weights](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L381-L425) | 现有量化GPU矩阵、loader验证 [L516-L526](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L516-L526) | 当前整个专家平面upload，并无通用CPU冷专家pool；独立owner/backend |
| [quant ggml types](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/quant/src/lib.rs#L149-L173)、[expert selftest](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/testing/src/selftest/experts.rs#L640-L646) | 现成解码和CPU oracle/SM89 grouped验证 | 实际混合dtype、新2投影形状 768↔4096，不能假定原Qwen形状的fast route |
| [MXFP4 MMA](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels-src/cu/mxfp4_mma.cu#L4-L19) | SM80+解包→寄存器FP16、MMA f32 accumulate，B≤8 | MTP专家格式、E8M0及tensor顺序；split-K atomic求和确定性 |
| [PinnedBuffer](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L632-L647)、[async copy](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L844-L860)、[stream.wait_event](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/gpu/src/lib.rs#L1004-L1009) | 直接复用双缓冲、事件、range拷贝 | slot生命周期、DMA并发、缓存策略与budget |
| [StateLayout](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kvcache/src/lib.rs#L3-L29)、[StateTxn](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kvcache/src/lib.rs#L149-L192) | Truncate / SnapshotReplay / Ring / Recompute与anchor+j逻辑合同 | 设备状态 GDP/DSA/index/MTP 独立physical snapshot/replay |
| [qwen4 MTP](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/mtp_ref.rs#L3-L9)、[lazy guard](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/lazy.rs#L161-L185) | target-first commit纪律 | 原lazy还要求mtp.is_none，不把merged DFlash2当原生MTP兼容 |
| [Responses](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/api/src/responses.rs#L3-L21) | API结构与SSE、工具调用等测试风格 | model-specific Tekken/template/parser、sampling min_p、effort |
| [CHANGELOG v563](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L3-L20) | 最新CI 1083/1083、102/102既有回放 | 原有模型回归全通过仍不证明Nemo正确 |

历史同机数据是真实边界，不能重造已经失败的通用优化：

| [Strata旧报告目录](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/strata/strata_4090_128k_lab/reports) | 实测 | 新方案结论 |
|---|---|---|
| V0217-PRODUCTION-SWITCH-20261120 | Qwen3.8 Flash-Next 97,786 in +1024 out，128.7tok/s，cold prefill20.892s | 曾在本机异构长窗跑通；另一模型，不能预测Nemo |
| P2-NPRES-PCIEFRAC-20261026 | CPU专家时间−7–11%，改PCIe miss比例后GPU等待+2–5%，端到端仅0–2.1% | PCIe优先并非总好，使用实际exposed stall |
| P23/P24-HC | 100K多留601专家、少搬8.187GB；六组配对TTFT仅+0.824% CI跨0，decode反慢4.428% | 命中率/bytes不是最终验收 |
| [V0220-UPGRADE](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/strata/strata_4090_128k_lab/reports/V0220-UPGRADE-GATE-20261123.md#L5-L16) | 命中88.7→93%，40题117.7 vs130.6tok/s（−9.9%） | slot/预取策略必须按端到端配对 |
| P2-KVRES/P3-COMBINATION | 释放1.41GiB换870slot；八组未达4% | 不盲目压KV换更多专家 |
| [P7长检索](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/projects/strata/strata_4090_128k_lab/reports/P7-LONG-RETRIEVAL-ROOTCAUSE-20261028.md#L1-L7) | 关MTP仍检索错邻行/提前EOS | 原生质量与后端问题区分，千万不只跑needle |
| [HP-P 内存报告](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/docs/design/rtx4090-architecture-and-systems-report.md#L112-L117) | pinned加18.4GB驱逐15.7GB page cache；PLE71–77→671–706ms；decode298–311→252–260 | 该负例因 20 GiB 的 PLE 表被挤出页缓存，NemoChonk 没有这张表；是否全量锁页由 N0 实测决定（见 0.5） |
| v561 Qwen4 3/4bit V | 增量KL .0065/.0098> .0016 | 旧模型低bit质量门不搬作Nemo通过证据 |
| v562 Z10 | 质量提升不等稳健；秒/成功127.1 vs93.1；容量长稳态未过 | 当前Qwen4不变，Nemo只按独立完整合同挑战 |

既往Qwen4 200K生产验收约5–6ms plain/3.3–3.6ms spec，是更小常驻模型；Nemo预期不会轻易达到相同速度。单会话独立profile优先能力，不以peak tok/s代替完成工程任务的代价。

## 5. 显存、主存、上下文与可行性精算

### 5.1 真实 GGUF tensor 目录（Range 取证）

专项审计对三个固定文件读取前22MiB（HTTP206，未下载整个权重），解析1048/1048/29 tensors并逐字节与文件总长对齐。出入embedding输出head与metadata不可混计。

| 字节归属 | IQ3_XXS target | IQ2_S target |
|---|---:|---:|
| 路由 up/down |32,740,737,024 (30.4922GiB)|29,909,581,824 (27.8555GiB)|
| CPU BF16 embedding |1,610,612,736 (1.5GiB)|同|
| GPU IQ4_XS output |427,819,008|同|
| 其余tensor |2,210,815,904|2,084,446,112|
| 头与metadata / padding |约19.25MB |同类|
| 非专家GPU静态tensor上界（非全量allocation实测） |**2.4574GiB**|**2.3397GiB**|

MTP 29 tensors: routed MXFP4 1,711,276,032B=1.59375GiB；独立输入embedding及output Q8_0 各855,638,016B=0.796875GiB；其余88,750,080B。将draft embedding作为CPU lookup，MTP GPU静态tensor≈2.4733GiB（加上对齐/工作区另记）。**不可别名 target BF16 embedding、IQ4_XS output 与 draft Q8_0**，虽词表形状相同，字节/精度并不一致。整体权重（含MTP）约37.756GiB主存文件覆盖，实际mmap page-cache与RSS不要双重计算。

真实QType集合：IQ3_XXS 包括 F32/BF16/Q8_0/Q4_K/IQ4_XS/IQ2_XS/IQ2_S/IQ2_XXS/IQ3_XXS/IQ3_S，IQ2_S再加 IQ1_M（1个routed、2个非routed）；MTP MXFP4(ggml_type39)+Q8_0+F32。逐tensor校验 shape、bytes、block-size、offset排列和专家stride。标准IQ3_XXS块98B/256=3.0625 bits/weight，不等标称3.0的整模型平均。这也是为什么必须支持混合 dtype 而不是只按文件名 dispatch。

### 5.2 KV 的真实行布局与预算（总窗口包括输出）

130K指131072 total tokens；200K采用204800 total。生产API应显式留输出预算，128K需精确定义，若实际输入128000，加3072输出恰为131072；若输入131072则需额外输出预算；若要求完整200K输入再生成，配置应按输入+输出扩展，另重新算显存，不以静默裁剪达标。

Target 8个DSA attention，每层每token一份K 256、一份V 256、单头index key 128（4个是查询头；非4行key）。32 GDP固定状态单seq FP32矩形 32×24×128×64×4=24MiB，加conv约30MiB，另存回滚/状态快照。MTP单层、depth3是复用同一层，不代表必需三份完整cache；官方mtp.fp8_kv_cache=false，原生BF16 draft K/V，单份索引可FP8。下列各行是不同后端的数学上界/紧凑payload或布局，不能直接相加或冒充设备实测。

| 仅target KV+index | 每token八层 bytes | 131072 GiB | 204800 GiB |
|---|---:|---:|---:|
| BF16 K/V + BF16 index |10240|1.250|1.953|
| Strata Q8_0 K/V + BF16 index |6400|.781|1.221|
| Strata FP8 E4M3 + scales + BF16 index |6208|.758|1.184|
| chonk per-row Q8_0 包括index（紧凑） |5440|.664|1.038|
| Nimble native FP8 K/V + FP8 index + scale |5184|.633|.989|
| Hyperflare 64 tokens/页的参考（native FP8） |5280|.645|1.007|
| Hyperflare 含一份原生MTP（BF16 KV+FP8 index） |6436|.786|1.228|

[Strata fit实现](https://github.com/Niko1221/Strata/blob/0ad1f3d24c201765f14a0946cff9b4547b2c0daf/terminal/strata_control/nemochonk_fit.py#L59-L64)、[Hyperflare布局说明](https://huggingface.co/blog/geudrik/packing-small-kv-prefix-cache-planes-at-256-bytes#why-4-kib-per-plane-padding-wastes-memory-on-hybrid-sparse-attention-models)、[nimble GPU attn](https://github.com/hamb1y/nimblechonk/blob/c0575954086b4bf2b4d7353f1790237a3dba237d/core/gpu/kernels/attn.h#L57-L79)。不同scale粒度/页padding带来差异；每个分配单元应报告 actual padded bytes。1K context warm smoke不足以证明所有分配；使用整个204800填满验证。

关键：204800 FP8 V裸payload仅400MiB，V-only 8→4/3bit理想省200/250MiB，扣group scale、FP16 tail、稀疏gather额外工作区后更少；Q8→Q4 K/V全压也大约只省400MiB（按Strata planner）。**不需要先做极端KV压缩**；保持模型原生FP8、index独立，优先把2.75GiB权重档差异/2.47GiB MTP与热点缓存空间作为大旋钮。用户不再强制预留4GiB；余量根据真实GPU idle、display、长稳态及最大请求峰值确定。

### 5.3 初始显存预算示例（可调，非实测）

先用 FP8参考布局5280B/token、MTP额外1156B/token；目标静态tensor明确；暂选运行余量1.0GiB、workspaces/graph/driver 1.75GiB、GDP/conv/snapshot 0.25GiB。所有这些项需NC-00/04实测，若长prefill workspace超过预估缩缓存或chunk，不降质量。计算 pool=24−static−MTP−KV−state−working−reserve。

| profile | static target | MTP static GPU | KV+index（131K / 200K）| 初始可给热池（131K/200K） |
|---|---:|---:|---:|---:|
| IQ3_XXS no-draft |2.457|0|.645/1.007|17.90 /17.54 GiB |
| IQ3_XXS full MTP |2.457|2.473|.786/1.228|15.28 /14.84 GiB |
| IQ2_S no-draft |2.340|0|.645/1.007|18.02 /17.65 GiB |
| IQ2_S full MTP |2.340|2.473|.786/1.228|15.40 /14.96 GiB |

推荐实测分档 8/10/12/14/15/16 GiB exact cache，在通过预算与安全门后把可用余量增量放入热池。以上是物理可分配上限示意，没有把临时batch额外临时池、CPU pinned、alignment或exactCUDA allocator混成同一个数字。首跑先用12GiB、ctx131072、MTP off，测峰值再扩，而不是直接赌17.54GiB。MTP导致200K可用热池减少约2.69GiB，必须测整体秒/成功。热池占总专家字节比例与hit-rate不是同一量；17.54/30.49≈57.5%，14.84/30.49≈48.7%，实际路由可能不均匀但不能假设95%命中。

主存计划（GiB预算示意）：target canonical 34.47GiB文件映射（含embed）；MTP 3.29GiB 文件；pinned H2D ring0.125–0.5GiB；CPU activation/backend scratch0.5–2GiB、索引/trace0.25–1GiB、server/OS/其他保留≥8GiB；约46.6–49.3GiB，尚有余量供prefill临时缓冲及文件页缓存。不能同时再复制整份专家为malloc，不能把整个模型 + 原Qwen4常驻模型拼在RAM里而不测 MemAvailable/PSS。NVMe禁止稳态按expert读取；冷启动可由文件页填入RAM，测一次全读耗时（如假设SSD顺序1.5GB/s，34.47GiB/1.5≈24.7s仅理想IO下界，不预设磁盘速度）。若实际偶发major faults/SSD热阶段读取，则先减锁页与进程负载，而非塞另一个8GiB重复RAM L2。记录page fault、PSS/RSS、cgroup memory、MemAvailable、PCIe/DMA、NVMe实际bytes。

## 6. 性能模型：同机实测优先，不用宣传 tok/s 保证

每个 routed expert有两张768×4096矩阵，6,291,456参数；3.00档实际所有expert字节30.4922GiB/14336≈2.178MiB，2.75档≈1.99MiB。每生成步28×10=280专家请求，未复用平均 ~609.8MiB（639.5MB）压缩权重，2.75约557MiB（584.2MB）。以真实按dtype字节加权统计，不仅计expert个数。

纯 cold H2D 若全miss：3.00档8.1GB/s≈79.0ms/token，仅总线理论≤12.67tok/s，不含GPU计算。命中率H针对**所需实际字节**，不针对slot个数；无草稿B1、连续每步请求，假设miss全部搬运、没有重复H2D。T_dma=(1−H)×639.5MB/8100MB/s。

| 假设字节命中H | H2D占用ms/目标步 | 总线单项硬上限 tok/s | 另假设T_other=8ms完全串行 | 理想完全重叠上界 |
|---:|---:|---:|---:|---:|
| 70% |23.68|42.2|31.6|42.2|
| 80% |15.79|63.3|42.0|63.3|
| 90% |7.89|126.7|62.9|125|
| 95% |3.95|253.2|83.7|125|
| 97% |2.37|422.0|96.4|125|

8ms是为了敏感性分析而选的假设，不是4090 Nemo kernel 速度；需实测其他计算路径，完全重叠也不是每层可实现。100tok/s总时间10ms意味着每步总线至多81MB，要求H≥87.3%且其他计算被完美重叠；若计算不可重叠8ms，实际剩余2ms预算约16MB，需要≥97.5%字节命中。有MTP时每verify round包含多行相同/不同专家复用、被拒绝行、额外draft成本，必须以有效提交 token归一。CPU计算冷专家不走同重量H2D，但增加host DRAM吞吐及跨设备同步。

fast-local Ex58在5→11.25GiB L1报告38.2→22.7MiB/tok，对用户8.1GB/s纯传输4.95→2.94ms/**计数input token**。源码计数分母为每个input ubatch的n_tokens，不是实际commit；不能用这个数据直接反推输出速度。 [计数逻辑](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-moe-cache.cpp#L2682-L2729) 。NC-03应同时记录 `H2D_total_bytes / N_committed`、包含拒绝draft的N_executed、路由专家byte union及重复H2D，并报告传输占用同exposed GPU wait差别。物理链路实测8.1GB/s是既有pinned流量，不等CPU pageable路径，NUMA与D2H/H2D竞争须单独测。

> **已被 0.9 取代**：130K / 200K 无草稿目标为 ≥100 / ≥85 tok/s。下段为 v1.0 原文。

**首期性能验收建议而不是预测：** 131K no-draft 以≥30tok/s和可交互为最低探索门，争取≥45–60tok/s，200K同样至少30、目标40–55；MTP/热缓存后可探索50–90tok/s，短窗同权重 chonk baseline 100+可用作上限校准但不承诺。若低于30，先查 exact baseline 与链路/DSA瓶颈；若短基线达标而200K退化，先优化index与prefill workspace，不牺牲模型质量。冷prefill单独验收，假设500/1000tok/s则130K分别约262/131s，200K约410/205s，不是实测。目标以实际prefix复用可减少重复prefill，冷TTFT和warm增量分别报告，长上下文真实Agent秒/成功率才决定生产价值。 

## 7. NC-00：先证实同权重黑盒，硬件/资源/基线冻结

另一份更接近目标窗口的原始证据：[第三方4090审计固定12b07a8](https://github.com/adeism/mistral-5-nano-nemochonk-95b-rtx4090-audit/blob/12b07a841c38ef0ee2682a3d59b2ddf7056c7443/docs/engines/strata-0.2.44-gsq-rco.md)。4090+i9-13900K/128GB DDR5/PCIe4、Strata 0.2.44，IQ3_S 3.25bpw + DMTP5（不同量化&草稿）。实际120146 / 240707 input，cold TTFT32.031/84.531s（pp3783/2862tok/s），填充后decode113.3/120.9tok/s，三深度needle通过；同机H2D16.9–23.2GB/s是用户2.1–2.9倍，不能简单比例折算总速度。默认显存reserve导致长prefill停滞，减少热槽6367→5134才恢复，256K min free1007MiB。此证明真实240K的容量可行性与动态scratch必要性，不证明该用户200K任务质量或速度。与本机旧Strata台账一起作为边界。

### 7.1 只读清单与文件准备

在获用户批准的独立GPU窗口，首先执行只读信息采集（此文档未执行）：

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used,memory.free,pci.link.gen.current,pci.link.width.current,power.limit --format=csv
lscpu
numactl --hardware  # 若已安装
free -h
lsblk -o NAME,SIZE,TYPE,ROTA,MODEL
df -h
cat /proc/meminfo | head -25
```

真实显存/NUMA、CUDA工具链、PCIe Gen3×16是否协商到位、GPU occupancy与可用SSD空间确认；不修改驱动、系统配置或firmware。检查前台Qwen4服务是否占用；不要主动停服务，使用获准隔离窗口。下载权重到用户授权的模型目录（先测free disk，主档+sidecar至少40.54GB十进制，备用档再34.05GB，安装/参考制品/临时空间另计）。固定revision，如下命令仅为实施模板：

```bash
REV=e91443894077fb5c48c426c242fe05e277bf9137
REPO=ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF
MODEL_DIR=/path/to/approved/model-dir
hf download "$REPO" --revision "$REV" \
  --include 'NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf' \
  --include 'mtp-NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf' \
  --local-dir "$MODEL_DIR"
(cd "$MODEL_DIR"; sha256sum *IQ3_XXS.gguf mtp-*MXFP4.gguf)
```

对照§2文件SHA，异常立刻停止。原始官方学术 reference revision [001e8a39c5a0559a4da5683056bcc5547f0a2a18](https://huggingface.co/mistralai/NemoChonk-Nano-95B-A7B-Preview/tree/001e8a39c5a0559a4da5683056bcc5547f0a2a18)；GPU装不了原全精度则参考外部GPU或CPU短序列回放，禁止一次性把已量化95B全部dequant成BF16（约180GiB，不适配62.5GiB RAM；fast-local早期有直接OOM反例）。

### 7.2 同权重参考引擎命令示意

使用固定 [chonk release v2.4.1](https://github.com/V3sr/chonk.cpp/releases/tag/v2.4.1) launcher和engine，确认SHA、许可及实际binary；不使用未知一键install。安装到实验位置，先打印命令审查，不启动服务：

```bash
TARGET="$MODEL_DIR/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-IQ3_XXS.gguf"
MTP="$MODEL_DIR/mtp-NemoChonk-Nano-95B-A7B-Preview-MXFP4.gguf"
chonk -m "$TARGET" --preset quality --nvme-direct-decode off \
  --cache-mib 12288 --host 127.0.0.1 --port 18761 -np 1 -c 131072 \
  --temp 0 --print-cmd
# 其后先换 -c 204800；另一个A/B臂才加下列3个参数，并继续print-cmd
# -md "$MTP" --spec-type draft-mtp --spec-depth 2
```

参数以固定launcher源码、--help、dry run显示为准。只有确认路由精确、单会话/端口、权重、缓存上限与draft设置，才在已批准独立窗口去掉 --print-cmd；如需要 target FP8 cache而该版本仅Q8，记录外部Q8基线，不伪称FP8。清理当前shell继承的近似路由选项，而不是修改系统环境。启动后记录health、统计接口（如 /chonk_stats）与模型loader实际CUDA/host cache字节。输出控制：目标fill token数与生成数分开，131072总窗用129024输入+2048输出、204800用202752+2048（模板额外token计入输入），同时专门验证16/128/512长输出。若实际API声明 max context大于137K但prompt未填满，视NOT_RUN。

| A0参考组 | 模型 | 窗口 | 草稿 | cold/warm/quality |
|---|---|---|---|---|
| A0a | IQ3_XXS | 8K、32K | off | 3次固定任务、逐token / PPL |
| A0b | 同 | 131072 | off | 满窗，cold全新、专家暖前缀冷、prefix追加分别测 |
| A0c | 同 | 204800 | off | 同上，实际输入、VRAM、RAM、长检索 |
| A0d | 同 | 同A0b/c | MTP2，后MTP1/3 | 质量和秒/任务，与off等总显存 |
| A0e | IQ2_S | 仅A0成功后 | off/最佳MTP | 重新算真实热pool与真实任务质量 |

如外部基准在目标硬件上无法通过，仍可推进NC-01/02小样本参考，但禁止先承诺目标速度或大规模优化。参考模型输出差异须定位为不同精度、backend/模板或采样，不能为追求bitwise把模型数学改错。C0可保存短输入、逐层hidden/logits、actual router ids及状态参考；不把未验证的第三方推理作为唯一金标准。

## 8. NC-01/02：Astral 原生模型适配和数值正确性路线

### 8.1 模块骨架（建议新增路径，未存在）

```text
crates/model/src/nemochonk/
  mod.rs             # independent model kind, capability + inspect
  config.rs          # strict official/gguf config, block schedule
  weights.rs         # mmap packed logical tensors, GPU static upload
  router.rs          # normalized sigmoid, score bias, exact selection
  gdp.rs             # reference recurrence + GPU dispatch
  dsa.rs             # sparse index, gather, softmax, K/V
  residual.rs        # wide residual 3 streams + HC read/write semantics
  session.rs         # per-model state, forward/prefill/decode
  moe/
    catalog.rs       # byte ranges, rank, quant/stride
    residency.rs     # exact slot lease / generation / event lifetimes
    dispatch.rs      # up/down, shape grouping, canonical reduce
    prefetch.rs      # known routes and bounded staging rings
  mtp.rs             # native head input and recursive proposal
crates/kernels-src/cu/  # new GDP3 / DSA / MoE shape kernels behind flags
crates/testing/src/selftest/nemochonk/
crates/api/src/nemochonkengine/  # reuse protocol only
research/nemochonk/              # manifest, fixtures, per-case receipts
```

实际repo规范、已有模块名在开始实施时由Agent检查后确认；新 model_kind `nemochonk-nano`、`NemoSpec`、`NemoSession`、`NemoBackend` 为概念接口，不直接改Qwen4Spec。GGUF reader从原metadata获得tensor name、kind、shape、stride、offset后解析；不提供自动猜测未知格式fallback。未支持某个真实type时明确定义Unimplemented错误，不能零填充/换量化偷偷继续。仅metadata和小tensor range读取可在无GPU状态下做首期TDD。原词表真实 renders对比 Mistral tokenizer，保留 tool-call/result special tokens、用户角色和reasoning，token ID不能复用Qwen词表。一致 prompt cache key 包含模型哈希、量化revision、template版本、effort、prefix tokenIDs、状态layout。

### 8.2 精确数值验证拆层（先 reference 后优化）

| 部件 | 小测试 | 扩展测试 |
|---|---|---|
| router | 独立CPU FP32 ref，固定 logits/bias、ties、极值、10/512排序；分清bias和最终weight | 同真实token每层10个id、归一化权重与固定顺序 |
| expert | 每个实际dtype up[768,4096]/down[4096,768]、极端scale、单样本与1/2/4/8 rows | 分组不同专家，重复专家、多投影不同dtype，冷热迁移 |
| activations | latent RMSNorm、ReLU²/softcap公式，fused vs unfused | 量化/CPU/GPU rounding固定、NaN/Inf |
| GDP3 | 3 Householder、conv kernel4、gate/decay、FP32 state update | one-shot vs chunk1/127/128/129、prefix replay、state snapshot |
| residual | 3路残差读写、retention和mix权重 | 深层hidden对照，near-tie和长时间稳定性 |
| DSA | 全量N≤2048 causal reference，tie/NoPE | N>2048真实top2048，随机稀疏indices、sum order |
| lm head | 实际IQ4_XS head，CPU ref logits、262144 vocab sampler | packed logits稀疏选择保tie与min_p；不擅自词表裁剪 |
| MTP sidecar | standalone MXFP4专家及Q8_0 embedding/head | native propose逐depth、target合约测试，无草稿前不打开 |

先以scalar CPU/已有CPU reference作对照，gpu kernel也要在SM89实物上run而非只编译。顺序：1层→全40block→短prompt输出→32K→131K→204.8K。每层提供 tensor shapes/hidden, logits, KL, max abs error/NMSE, top1、token id、router count、state digest。对同编码质量严格要求缓存slot/route和量化权重内容exact，浮点计算比较同一后端强参考；不能把bitwise跨backend设成不可能却无记录的门，先锁定确定性accum，再预注册容差、同时提供greedy输出与任务质量。若某些tie导致不同argmax，定位分歧前层、不能跳过。

### 8.3 CUDA graph、状态与安全

首期 eager+预分配buffers；只在稳定slot与指针后捕获不含未知 host wait/动态分配的device子图。CPU router readback、缺页 handling、动态事件与图的边界显式分段；bucket shapes按真实MTP宽度/专家分组，已取消请求不能重用过期事件。建议提供 `graph=off|piecewise|...`，默认off直到一致性成立。无现成static persistent megakernel需求，用户L3已证否大图收益；对新模型先测graph gap，只有该模型真实有瓶颈再尝试CUDA Graph。所有原 Qwen4/Inkling 单测及API回归必须运行；任何原路径变慢或正确性退化，提交需局部隔离。

## 9. NC-03：异构专家缓存 + CPU RAM 异步预取的可执行架构

### 9.1 对照路径：常驻RAM，全部专家仍GPU计算

> v1.0 的默认路径。v3.0 改为按实测成本在 CPU 计算和搬运之间选择（见 0.4、0.5）；本路径保留为对照组。

```text
Target decode input
    │
    ├─ Shortcut router/latent (GPU, true top10)
    │       └─ exact ids + byte manifest
    │            ├─ hot hit: reserve slot lease
    │            └─ cold miss: RAM backing -> pinned staging -> H2D DMA
    │                                  └─ completion event
    ├─ mixer (GDP / DSA) + independent shared branch ────┐
    │                                                   │
    └─ stream waits on required slot-ready events only ──┘
          -> grouped IQ/MXFP4 up -> activation -> down
          -> scatter in canonical router rank -> deterministic reduce
          -> residual / next block / logits
```

Shortcut 的关键不是预测未来的专家，而是目标同层路由在mixer之前已确知。读取 router id的小D2H event，CPU查表/提交DMA，无须全stream sync；写event仅在实际routed计算前依赖。已知route可以按真实epoch检索共享RAM backing；冷专家正确读同一权重，无论缓存是否命中，top10、weight、output reduction不应变。prefill以 `(layer, expert, quant_up, quant_down, shape)` group，先 gather routing，分chunk加载一次算多token，而不是每个token分别copy；全局槽预算严格限制峰值，tile不足时分组或动态batch，不能读已被evict slot。

### 9.2 Catalog、slot、event、可观测性

每个专家 manifest：key=(model_hash, physical_layer, expert_id, projection_id, dtype, quant_layout_version)，data_offset/length/stride、校验摘要。CPU backing用唯一只读mmap或整块已授权pageable store（不重复一份拷贝）；canonical实际expert数据不改。slot池按dtype和shape分桶、优先一对up/down逻辑bundle，并记录各自地址；固定slot地址方便graph、避免运行时 cudaMalloc；若用统一raw slab则明确对齐/context与各tensor stride。

```text
slot_state = EMPTY | LOADING(epoch, key) | READY(epoch, key, last_use_event)
           | IN_USE(epoch, key, refcount)
acquire(key, request_generation):
  if READY with same key and epoch: pin lease, mark demand, return
  if LOADING same key: join completion, no duplicate H2D
  else choose unleased, last_use_complete victim
       reserve new epoch; copy actual raw bytes via bounded staging
       publish slot mapping only after H2D completion
on_use: compute_stream waits slot.ready; mark release with compute event
on_cancel: invalidate request generation; never free while DMA or compute running
```

async prefetch队列层级：target已确定miss优先；prefill当前chunk次之；高置信历史hot promotion、预测后续层是可丢弃低优先级提示。峰值inflight staging字节与请求数硬上限；cache miss优先暂停背景请求。LRU baseline，LFU/decayed frequency/S3-FIFO后续A/B；若长Agent场景域切换导致热门专家漂移，按 layer/frequency/recency/bytes和实际复用提高保留优先级，防止一次性大prefill污染decode热池。不得因high score而替换真实专家，也不得在取消后异步复写新epoch数据。缓存重开时仅预热专家列表、无需加载会话或训练数据；模型SHA变化失效。

**明确关于hit-rate：** count_hit 和 byte_hit 分开；prefill/load/executed/committed分开；热度不能由短重复math推断coding；支持每层 histogram、working set intersection、promotion/eviction、parallel transfer间隙、PCIe total/exposed wait。自由选择可变池的前提是实际时间节省而非更多hits。记录：
- 每轮真实 target router ids/weights、draft rows、accepted/kept/committed、每层实际dtype/unique experts。
- H2D/D2H/D2D/SSD字节、DMA queue wait、staging fill/evict、GPU active/offload wait、CPU cold算子时间、每轮GPU event。
- 同一无trace run测性能，probe D2H会改变同步，单独 trace臂只分析工作分布。

### 9.3 CPU冷专家实算（v3.0 起为首选候选，见 0.4）

另一种异构不是仅storage tiering，而是**CPU RAM直接用压缩权重计算冷专家**，传latent到CPU（例如768个BF16/FP32元素，仅1.5/3KiB），CPU并行up/ReLU²/down，按router rank回传输出到GPU；固定求和次序。与上述miss H2D整块2.178MiB不同。Xeon4216支持AVX512-VNNI但缺上游依赖VBMI，不能拿Zen5吞吐做估计。需本机 CPUID、XCR0、NUMA、物理核数、实测内存带宽；AVX2 fallback先通，独立优化可选的AVX512F/BW/VNNI kernels需真实支持检查，不装新CPU指令前端。禁止以低精度CPU近似替换GPU算法来获得“无损”名义。

阶段：单专家CPU vs CUDA oracle；测1/2/4/8/12/16物理核，线程池/绑核与GPU提交保留核心；记录pageable read、解包/activation/compute、latent transfer、queue wait和reduce。并行上限由内存通道决定而非核数，假设30/50/70GB/s时均值2.178MiB一次读的下界0.076/0.046/0.033ms/专家，不是整个CPUFFN耗时。对于短reuse high、GPU热迁移胜，CPU尾专家若 `T_cpu_exposed < T_dma_exposed + T_gpu_exposed` 才用，所有时间均用实测每层队列分布。初次只做固定C0切分（0/10/20/30% miss cold CPU），其后才自适应。MTP/verify可同一专家跨行合并，CPU转发必须正确顺序并考虑取消/拒绝；无收益就保留全部GPU执行的exact路径（不阻主线）。

### 9.4 关键消融矩阵（同权重、固定显存预算）

| A/B | 缓存/调度 | 评价 |
|---|---|---|
| B0 | 正确但简单：已知route同步H2D，LRU | 参考，短/长 |
| B1 | pinned环+DMA event，固定LRU | 只测重叠增益 |
| B2 | shortcut route提前、与mixer/shared重叠 | 精确依赖图收益 |
| B3 | per-layer分桶或全局shape池；S3-FIFO vs LRU | 工作集/命中/端到端 |
| B4 | chunked gather load-once-compute-many | 冷prefill、warm prefill |
| B5 | 固定hot seed vs 无seed / decayed frequency | 域迁移，cold cache与warm分开 |
| B6 | CPU冷专家实算 | 每层实际time+数值等价 |
| B7 | 有限未来预测（可选） | 错误预测只增加可丢弃I/O，端到端真实收益>3% |

任何新子优化须同预算、同route和逐token/语义验证、实际任务时间改善≥3%方纳入默认。低于门保留为NOT_DEFAULT而不是排列组合无限试验。旧同机负例不再单独重复相同假设，只有Nemo结构差异（shortcut、2投影、真实分布）可重新提出。

## 10. NC-04：130–200K 长上下文、KV与 sparse indexer

### 10.1 优先支持原生精度，禁止缩窗冒充200K

先实现明确的F16 reference和官方 FP8 E4M3+scale目标K/V方案，index key独立精度（按官方或同口径reference），一页或连续pool aligned固定分配。若使用 Q8_0 backend 对照，Q8_0是独立编码，记录误差边界；生产默认候选用经过整题校验的更高精度。不要复制Qwen QSA的512×4 block策略；Nemo每个query按真实DSA top2048位置选择，应从实际模型算分、causal mask，再gather。不会访问未来位置、跨session、被拒行或无效填充；位置 / token id / page id / epoch 一一对应。

具体长prefill风险：fast-local [DSA indexer](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/models/nemochonk.cpp#L286-L319)、[mask矩形](https://github.com/mtanski/fast-local-nemochunk/blob/72b5c5d90010beac4921d4d66655f274086533ff/src/llama-graph.cpp#L3751-L3783) 回退会物化 [n_kv,n_ubatch] 分数/mask，204800×4096×2B ≈1.5625GiB，仅一张mask；如果 FP32 或同层多个buffer更大。token chunk128/256/512/1024测峰值；2048以上必须先证明workspace余量。避免一上来大ubatch。采用按tile streamed index / 稳定top-k merge并稀疏gather，先保原score量化、tie排序、causal位、row scale。无全长softmax矩形，对选中2048做稳定归一，必要时FP32 accumulate，精度参考单测。对照小N≤2048全量、2047/2048/2049边界、长重复/近义检索。cache的K,V/index一行提交必须一致，target和draft独立。只保sink+tail、稀疏丢中间、截短到32K都不是全上下文通过。

### 10.2 KVarN + Precision Tail 条件实验（NC-06）

[project-maya PR2149](https://github.com/mw00/project-maya/pull/2149) 后续maintainer合入v1.2.38 3f853fb6b；另一硬件双3090，K6V6 PT1024在32K Q8 191.25→167.25MiB，8K均值KL .00040602→.00045220，所谓524288容量仅实际512+32填充。不能直接据此证明Nemo 200K质量。当前I/O约束下KV压缩省几百MiB，潜在GPU热专家slot增益可能有限；只当FP8+scratch+MTP导致资源瓶颈、且有证据几百MiB热池能改善请求时才跑。

建议实验序列：T0 target FP8 K/V + index原生；T1 K FP8 / V保持最近1024或2048高精度、历史V4；T2 V3（只有T1通过）；T3 KVarN asymmetric（只有确切 K/V失真及质量验证）；index/key保持原生精度，MTP保持原生BF16 KV，GDP状态不压。每次同真实总显存：压缩释放部分给expert pool vs 固定expert池两套对照，区分效果来自KV算子还是expert更多。按分组/scale/精度尾实际净bytes及带宽核算，不报理想节省。如果仅节省<128MiB或实际E2E <3%、质量门未过，则维持原生。注意真实模型 DSA topk索引对相似行高度敏感，K/V压缩改hidden进而改indexer，必须复测后续位置。

### 10.3 长窗质量门：模型本身和后端必须分离

[Strata #12900](https://github.com/Niko1221/Strata/issues/12900) 同 IQ3_XXS、RX6900 XT、v0.2.48 报单针8/8到54K，而相似行任务13.8K起两次启动5/30、6/30，14,685位置0/5，未归因模型或后端。对用户最要紧是近名函数/参数/多文件配置和工具往返正确性。必须在16K/32K先加同名/近似行反例，随后64/128/200K。每档满窗三深度随机事实、近干扰多针、多段证据拼接、深位置代码修改、跨两个turn索引恢复。不能将提前EOS、输出超限、修改错误归类为“能分配”成功。固定 prompt/needle 位置、答案精确匹配，不靠改提示把历史失败冲销；对同一失败与至少两参考实现比较。

## 11. NC-05：原生MTP闭环、精确验证与收益门

官方 n_layers1/depth3、target_activation_layers=-1；MTP独立Q8_0 embedding、routed MXFP4、Q8_0 output及一层DSA。原target最后hidden与下一token embedding等输入组合必须按原参考实现，不能用Qwen4的HC MTP或DFlash taps。 [官方spec参考](https://github.com/mistral/Mistral5-NemoChonk-Preview)、[GGUF MTP说明](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF#speculative-decoding)。

实现顺序：
1. MTP off目标模型pass; native draft standalone 单步与官方/同文件ref compare。
2. 1 draft -> target verify，接受0或1、anchor/correction/EOS；确保target-next token与plain合同一致，再扩展2/3 proposals。
3. 定义事务：`begin(anchor, offered)` snapshot GDP/conv；target verify逐位置保存必要state及索引，draft cache独立；`commit(accepted)` 按模型语义实际提交anchor+被接受的连续前缀/纠正token；`rollback()` 删除未接受K/V/index、restore/replay GDP+conv、清除draft悬挂页并restore RNG/position。避免target或draft在回退后读到未来非法index；不重复commit anchor。复用 `StateTxn` 的逻辑边界，逐设备state正确性重新验。
4. 目标采样：greedy要求严格等同plain；非零temperature、top_p和min_p使用正确目标分布与rejection correction或原引擎经证明的position seed合同，不能仅从top-k里挑草稿；MTP仅影响候选与成本，不能变更目标概率。模型参数未知的采样回退到非投机，保留功能。
5. 测 accept0/1/j=0...k/full、草稿碰EOS、下一轮强制校正、断开/取消、前缀热恢复、会话位置超过32768/131072/204800。比对下轮状态digest与plain，同seed 256/1024 free-running；对采样分布不能仅靠单seed输出一致证明分布无偏。
6. A/B：同total GPU budget，plain与MTP1/2/3；若额外MTP占2.69GiB挤掉hot cache造成PCIe miss增加，可能关MTP更快。另计CPU embedding读取；只有full original draft通过后再考虑draft专家RAM tier节省显存，不裁掉目标专家、草稿专家压缩需单独验证速度/质量。
7. adaptive draft width按context、accept EMA、真实exposed verify和proposal成本选择。当前轮预计每commit成本高于plain时降档/停；不以高acceptance率必然等价速度。作者CPU短例 IQ2_XXS + T1接受率：数学58%、代码43%、prose32%；不是IQ3_XXS或xhigh。固定目标温度0比较短/长；真实 pi/Codex sampling分别测。

若短context有益、长context负益，可在profile按独立经验证阈值关MTP，不改变主目标状态字节/采样。候选从MTP切换plain需要确认同一target cache与RNG完全保持；若存在artifact template、模型权重不同，则不复用cache、冷prefill。

## 12. NC-07/08：真Agent、生产隔离和质量门

### 12.1 独立服务和接口

模型第一版只支持文本，单GPU单session，明确model-id、ctx上限、min_p、Mistral low/high/max。pi默认xhigh时映射max，保留原始请求字段/生效tier用于审计，不伪称与原Qwen4的xhigh等价。REST兼容参考Chat/Responses当前协议：流式tool_call参数JSON和id分片、reasoning与answer分离、工具结果role、EOS/stop、取消断开、长prompt超限错误和max_output剩余处理。首期既有Qwen4/API模型目录不变，实验port127.0.0.1仅本机（18761作为示意，检查冲突）；不要默认开放外网或写入真正服务配置。待模型正确、部署授权后新增独立model provider，模型切换重建cache；不能把现有134K Qwen prefix直接搬Nemo。单会话不代表无需处理断开/恢复，context身份必须保留，model_version/quant/cache layout/precision/effort不同都需要明确的有效性规则。

### 12.2 测试矩阵与建议上线门（预注册后不可事后松绑）

| Gate | 指标 | 最低合同 |
|---|---|---|
| G0 权重/配置 | 所有实际tensor/type/hash/shape、MTP文件、模板 | 100%已校验；未知dtype拒绝 |
| G1 primitive | CPU↔GPU oracle、router ids/rank、quant unpack、GDP/DSA等 | 固定reference及容差；所有确定性route exact；0非法地址/NaN |
| G2 模型 | greedy plain vs same-file ref | 逐层和输出；先要求同实现路径bitwise，跨实现误差有归因并预注册，不强行改参考 |
| G3 缓存 | 不同cache大小/冷暖/async on/off、强制evict/CPU-GPU | 同一后端相同数值语义的固定seed、slot generation/状态一致；0替专家 |
| G4 上下文 | 131072、204800**真实填满**，多深度/近似行/多处补丁 | 相对同权重高精度参考非劣，失败不筛除；没有原生质量则不宣称长窗过关 |
| G5 MTP | greedy/parity及采样分布，接受/拒绝/EOS/拒后续写 | 无target语义变化，出错回退plain，额外收益≥3%实际模型time且任务耗时不恶化 |
| G6 性能 | cold TTFT、prefix-cache增量、plain/spec decode、P50/P95、秒/成功 | 参考§6，真实配对任务；缓存/内核候选改善≥3% |
| G7 资源 | full-context allocated/reserved/peak/idle，PSS/majorfault，H2D/SSD | 无OOM、无swap、稳态不从SSD读专家、可观察余量 |
| G8 真实agent | 代码修改/隐藏测试/参数语义/目标文件状态/结束格式 | 模型能力相对同文件参考不降低；Qwen4生产实用性独立比较 |
| G9 稳健性 | 2h 130K与200K多轮会话、cancel/EOS/prefix, 无泄漏 | 0进程crash、0数据错乱、状态回放、显存/RAM稳定；任何不满足未通过 |

质量基线分三类，不能混成一个口径：(a) 同一GSQ GGUF，固定高精度KV、exact router、no draft 的正确实现对候选后端；(b) 原始MXFP4或更高质量权重在独立有条件环境的代表用例，以归因量化本身能力损失；(c) 现行Qwen4 xhigh真实同任务的实用挑战者对比，允许不同模型答案但必须严格验证目标语义。高/Max档与Qwen4 xhigh按实际设置分别记录。

任务至少使用已有TaskBench 55题和现实代码Agent样例的授权保留集，按中短/长/多工具难度分层，扩展独立repo和相似符号负例；报告每个失败、超时、无输出与格式问题，不能仅统计有输出的case。初筛每臂≥30 paired tasks，最终目标至少55×5（与旧测口径同组size，但新模型真实xhigh/max），按任务/会话聚类bootstrap，非劣门建议点估计不下降、95%下界≥−1pp；若统计功效不足，则不能宣称1pp非劣。对2.75若质量不逊且实际秒/成功显著改善或3.0无法稳定满足200K，才选更小档；不要只看作者99%均分。最终prod候选还应检查相对原Qwen4在复杂任务能力上的增加是否抵销更慢的解码/TTFT，如果没有，就只保留独立实验模型。性能用总尝试时间/成功数（失败时间计入），token/s仅辅助。

### 12.3 预算、执行顺序与停机条件

本次不执行任何部署。用户后续发派时先同步最新ledger复核已做内容，固定snapshot并在独立worktree/分支NC项目，NO_GO有记录不重复。每GPU window前确认停机授权、恢复步骤、原服务健康与测试资源，不更改prod；时间只是预估工程量而非承诺，代码量取决于GPU math和模型正确性。

里程碑、通过条件和停止线见 **0.9**（原 M0–M7 表和人工工期估算已删除）。

多路代码/测试可并行，但GPU仅一张，运行串行批准窗口；不要为了时间牺牲正确性。Gate可分小PR：loader和tests→exact GPU→异构→long ctx→MTP→优化/服务，既有测试必须全通过。默认新flag off，待独立profile配置+授权。保留旧版本binary/模型manifest、cache独立命名空间和旧prod启动命令，以便退出实验后恢复，已分配状态全部释放；进程崩溃不应影响旧服务配置。

## 13. 可直接派发的任务票与验收清单

每票写入独立研究目录与新ledger条目（原历史不改）；每个 receipt 含代码commit、模型SHA、config、context实际token count、RNG/采样、temperature/effort、cache大小、kernel variant、peak memory、GPU小时、成功/失败、原始日志链接和当前判断。先锁参考与baseline，再派实现与验证；实现者不能自己改写验收门。

### NC-00 控制组
- [ ] 00-01 固定HF revision/sha256/原始配置/许可，完整下载前确认空间。
- [ ] 00-02 读取引擎/台账最新commit，验证4090/CPU/NUMA/PCIe/RAM真实条件。
- [ ] 00-03 固定chonk reference launcher及engine，先print-cmd，无生产改动。
- [ ] 00-04 测同GGUF MTP-off 8K/32K，对照artifact hash、输出和数值。
- [ ] 00-05 131072/204800真实填窗，cold/expert warm/prefix warm分组、原始回执。
- [ ] 00-06 2.75/3.0备选路径，MTP等总预算控制、失败记录。

### NC-01/02 模型与精确GPU
- [ ] 01-01 真实GGUF目录1048 tensors +29 MTP；统计每dtype/stride/实际byte。
- [ ] 01-02 配置72操作映射40block，32GDP/8DSA/28MoE/4dense。
- [ ] 01-03 独立Nemo model kind及tokenizer/tool/effect template对照。
- [ ] 01-04 CPU mmap backing，拒绝未知type/错shape/错误offset。
- [ ] 02-01 两投影expert oracle，所有IQ混合类型 up/down 1/2/4/8 rows。
- [ ] 02-02 router true top10、ties、bias/weight/latent norm、fixed reduce。
- [ ] 02-03 squared ReLU + clamp、wide residual数学。
- [ ] 02-04 GDP3 3 Householder+conv、step/chunk/snapshot parity。
- [ ] 02-05 DSA N≤2048/超过阈值、single K index、sparse gather正确。
- [ ] 02-06 head/greedy logits逐层比对及32K整序列；SM89真实test。
- [ ] 02-07 旧Qwen4/Inkling完整CI regression。

### NC-03 异构专家
- [ ] 03-01 实际packed值/slot manifest按dtype+shape+stride验证。
- [ ] 03-02 bounded pinned staging/cuda stream/event，比同步复制。
- [ ] 03-03 known-route shortcut提前读取，避免无谓全局同步。
- [ ] 03-04 epoch+lease+evict correctness，重复miss并入LOADING。
- [ ] 03-05 注入延迟copy/取消/换页/乱序完成，固定rank结果。
- [ ] 03-06 8/10/12/14/15/16GiB cache扫，memory safe envelope。
- [ ] 03-07 短与长域切换、LRU/LFU/S3-FIFO同预算，cold/warm拆分。
- [ ] 03-08 prefill mixed IQ group load-once，记录实际fastpath。
- [ ] 03-09 CPU冷专家可选，AVX flags/线程/NUMA/time/correctness。
- [ ] 03-10 总H2D及exposed wait / committed token，原生路由零替换。
- [ ] 03-11 full RAM稳态major faults/SSD bytes=0工作目标，不因锁页驱逐。

### NC-04/06 长上下文、KV
- [ ] 04-01 BF16原生ref与FP8 scale/index独立映射，actual padded allocation。
- [ ] 04-02 chunk 128/256/512/1024预算，低临时矩形的stable global top2048。
- [ ] 04-03 2K阈值与块边界、TopK tie/位置/causality。
- [ ] 04-04 8/32/64/128/200K真实token fill，输出预算与tag。
- [ ] 04-05 近似行/同名函数/多needle/多文件Agent及深位置回合，全部原始失败保留。
- [ ] 04-06 prefix延续/cold replay/park/unpark不丢index/GDP状态。
- [ ] 06-01 仅有客观资源瓶颈才验证KVarN/FP8K history V4+FP16 tail。
- [ ] 06-02 固定hot池与节省后扩大hot池两组，quality and time双门。

### NC-05 MTP
- [ ] 05-01 原生MXFP4/Q8_0独立权重，禁止与target别名。
- [ ] 05-02 depth1/2/3 ref逐步输出+last hidden合同；MTP状态独立。
- [ ] 05-03 target-first verifier严格采样/min_p/RNG合同。
- [ ] 05-04 accept0/partial/all、EOS、连续reject、取消、超32K/130K。
- [ ] 05-05 GDP/conv/DSA payload/index + draft position 事务恢复，下一轮plain一致。
- [ ] 05-06 全长MTP分配、同GPU预算off/1/2/3，算出每commit真实成本。
- [ ] 05-07 adaptive窗口关闭规则有长窗实证，不借DMTP跑分。

### NC-07/08 生产候选
- [ ] 07-01 model-specific Chat、Responses SSE、tool fragments、reasoning与effort。
- [ ] 07-02 独立model/provider/cache identity、localhost独立端口。
- [ ] 07-03 55任务及近似符号保留集，真实max vs Qwen4 xhigh对照。
- [ ] 07-04 timeout/无输出全部计入失败和wall，按任务聚类置信区间。
- [ ] 07-05 131K/204800 2h长稳态，无OOM/SSD miss/crash、日志与恢复证据。
- [ ] 08-01 所有feature flag关闭可回退，原有生产配置/weights不变。
- [ ] 08-02 分PR review、单测/CI与GPU质量门，既有历史不覆盖。
- [ ] 08-03 明确哪档权重/哪种KV/是否开启MTP及具体证据。
- [ ] 08-04 上线另获批准，不从本计划推导权限。

## 14. 最终结论与优先交付物

**我认为这个模型值得正式作为第二条推理模型产品线。** 3.0 BPW 保住作者约99.8%基座任务均分，且其32层GDP/8层DSA使200K的高质量KV成本小到约1GiB。真正困难的是正确实现模型数学和让冷expert访问充分与GPU计算重叠，而不是进一步压低KV。用你已拥有的64GB主存建立精确的canonical压缩权重backing+GPU cache+可观测known-route异步预取，比为32GB机器设计的SSD三级缓存更自然。CPU cold实算是可选策略，但必须按Xeon4216实际数值/吞吐验证。MTP-native应保留工程支持，不强制所有长度默认开启。先验证质量，再看热池和MTP净收益；如果200K长任务本身能力超过Qwen4且能交互，较慢的tok/s亦可能有价值。

建议首个实施派工只覆盖 M0–M2 的最小正确路径及NC-03数据结构/短reference验证，之后逐里程碑解锁。交付给Agent的原则：**不近似换专家、不删KV中段、不缩水窗口、不以短重复提示代替实际任务、不以改评测标准换PASS**。

附：所有公开源链接在各章就地列出；固定版本表：NimbleChonk main7c01a6d/release c057595，fast-local72b5c5d，chonk launcher654312d/engine5234e8a，Strata planner0ad1f3d，独立4090审计12b07a8，HF e9144389，官方001e8a39，Astral7e6a0ec、CodexGame f8c5f347。开始真正实现前复核最新变更并将版本替换为本次实验锁，不混用不同版本与口径。

> 本文件是研究与落地方案，全部新增任务 NOT_RUN；未改源码、生产配置、历史台账，未下载完整GGUF或运行GPU推理。模型替换及上线不在本次授权范围。
