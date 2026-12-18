# v3.0.51 / v3.0.52 方案修改的核对与处置（T53 期间）

2026-12-01，v3.0.54 定稿，v3.0.55 更正，v3.0.56 补读核实（§6）。范围：提交 `6e48c60`（v3.0.51）与 `79086f2`（v3.0.52）对平台计划、Assessment、GR8 计划、rtx4090 极限方案、STRATEGY、02、05、07、09、review.md 的修改。

读取：平台计划全文通读（`docs/Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md`，581 行）；STRATEGY §7（排期）与 review.md 的 GR8 / KV 处置表在 v3.0.55 读全；Assessment、GR8 计划、rtx4090 极限方案、05 在 v3.0.56 全文读完（§6）。对照了 fork `cbfeb12` 的 KV / 预填 / 投机路径、T62 oracle、T53 数据与 29 机的只读状态。**决定是本包的判断，用户可推翻。**

## 1. 裁决一览

| 主题 | 处置 | 依据 |
|---|---|---|
| 统一底座（T63） | 只保留最小部分 **T63-A**（用例清单、回执、归档、离线复算，用于 T62 与 T53）；URL 导入 / AI 会话 / 机制匹配状态机延后（**T63-B**，触发条件见 §3） | 缺的是“漏样本和空负控会被放过”，T62（269 → 237 的重复输入）和 T59 的放行漏洞各发生一次；URL 管线还没有第二个真实案例 |
| T62（草稿上下文导入跳过） | **NO_BENEFIT（时间）**，不上卡；oracle 留作 CPU 夹具 | 导入占 prefill 关键路径 ≤ 0.65%（32K 实测），≥ 3% 门不达标；见 §2 |
| KV：逻辑读窗与 CUDA 全分配分开；kvcache / obs crate | 同意口径分离；**不建 kvcache crate**，`obs` 只做环境变量门控的 JSONL（prefill 分块、spec 轮）；KV 生命周期等 KVX-00 给出可移除的 prefill 时间再定 | 两个 crate 现在各 7 行占位，没有消费方 |
| KV8 在 32K–120K | **候选，未排期**（T53 期间附加的 A/B，原计划没有） | 3 轮交替：plain 32K / 64K / 120K 为 +4.8% / +8.2% / +13.0%；DFlash2 −0.8% / +3.4% / −1.4%；cold prefill +1.2% / +2.6% / +4.9%（KV8 更慢）；KV8 改变数值，默认切换前须过 G2 与任务评测；该轮用 `ASTRAL_SPEC_NO_CHECK=1`，**未校验逐 token 相等** |
| 连续批处理、G8-07（EXLR8） | 同意重开条件：有多会话并存的真实负载才开 | 现在是单会话；分支 `feature/continuous-batching`（`e922641`）存在、未合入；GPT 引用的 H100 数字（147.8 / 410.6 / 594.2 / 646.3 tok/s，TTFT p50 112 → 4822 ms）与该分支文档一致 |
| ncu 权限 | **保持 BLOCKED**；只有用户能逐次决定 | 授予需 root，且是系统级权限；见 02 |
| 自动化探索 / 路线排期 | 不变：M1 → T53 → T52；T63-A 零 GPU，可并行；P2（依赖 lab_window）在 Strata 停机期间 **DEFERRED** | `lab_window.sh` 的内存等待与目录匹配 kill 不能在未授权停机时用 |
| 本地语料路径 | 做成可配置 | `~/Documents/github/inkling-4090-research-corpus/` 在 29 和本机都不存在；本机语料在 `/root/github/inkling-research` |

## 2. 核实与 T53 数据结论

**核实为真（源码 / 现场 / 数据）**
- KV 行布局：`kv_row`，KV8 scales 在 `base + rows × width`；decode 图一次捕获、位置取设备端；prefill 每块捕获并实例化一张一次性图，加载草稿时再捕获一张独立同步的 `store_ctx` 图；`Session::reset` 只清 conv 与 pos（策略状态保留）。
- T62 oracle 的漏洞（GPT 提出，已复现）：269 次执行只有 237 种不同输入，把 W = 16 换成第二次 W = 128，汇总不变且退出码 0。修复放进 T63-A。
- 02 的计数器权限：驱动 610 支持 per-user / per-group capability 节点（NVIDIA 说明页部分读过），但授予需 root 且为系统级。

**T62**：loaded-minus-plain prefill（同会话交替）DFlash2 32K +0.67%、64K +0.45%、120K +0.29%、128K −0.14%、200K +0.07%（旧二进制 +0.81 / 0.50 / 0.40 / 0.23 / 0.22），最大单对 0.93%。独立复核：`sp_32768_df2` trace 里每块导入图 GPU 中位 2.02 ms、begin-to-end 约 2.2 ms，对目标块 338–339 ms，即 0.60%–0.65%（DSpark 0.28%）。≥ 3% 门不达标。**显存**：导入缓冲按 `tmax` 在加载时一次分配（源码 `dflash2.rs` 的 `cat / qa_cat / kv` 等，263 行起），跳过导入不改变峰值（推断，未测）。

**⑦ prefill 建图成本**（cur，nsys API trace；capture + instantiate + destroy ÷ begin-to-end）：2K 11.1 ms / 3.4%；32K 161 ms / 2.9%；33,768（带尾块）168 ms / 2.9%；128K（KV8）629 ms / 2.1%；200K 1,009 ms / 1.8%。无探针配对：33,768 为 5.735–5.740 s，trace 5.795 s（探针 ≈ +1.0%）；128K 29.40–29.55 → 29.756（+0.9%）；200K 54.67–55.11 → 55.54（+1.2%），探针也放大 capture 里的 API 调用，所以**真实可去掉的时间低于表中值**，32K 下界估计仍 ≥ 1.9%（扣 1 个百分点），超出基线波动（0.1%–0.5%）。按预注册规则**重开图复用候选，登记 K24**（T53 ⑦）；200K 的真实余量（≈ 0.6%–1.8%）未超出波动（0.8%），单独看不能判定。DFlash2 / DSpark 的 loaded 图各 32 块（node 级，建图相对更贵 3.5%–3.6%）。

**⑥ 步间等待**：graph 级 trace 里，launch 调用 129 µs + 主机 28 µs = **每步主机侧可见 157 µs**，占 unprofiled 步时的 2.3%（1K）/ 1.7%（64K）。它不含图启动与同步唤醒的延迟，不是 GPU 空闲的严格上界；离 5% 线（1K 为 339 µs）还差约 180 µs，按现有证据不单列新项（推断）。node 级看到的 1.10 ms 跨回放来自 profiler 把 launch 调用放大到 1,047 µs，不计入。

**T57 NO_BENEFIT**：按轮内顺序（前一次为 verify，后一次为草稿）量到草稿 head 占一轮 kernel 时间 3.30%（1K）、3.80%（32K），< 5% 门。**K23**：空 kernel 链每 kernel 0.53 µs（991 kernel 0.525 ms / 步，约 7.7%），3% 门要求一步去掉约 380 个 kernel（推断）。

**K20 / K21 / ResidualQuant 份额**：64K plain 一步 `attn_split` 48 次 = 8 次全局 × ≈ 290 µs + 40 次 SWA × 6.8 µs → 全局读 ≈ 2.33 ms / 步 = **25.6%**，SWA ≈ 3%（F16）。32K verify 轮（DFlash2，k ≤ 7）里全局 visit 的 splitm4 合计 ≈ 15.7%（按 kernel 时间）。K20 的上界按这些份额重估；K18 tensor-core 版 DEFERRED（先做 K20）；ResidualQuant 继续 DEFERRED（先有无损的 K20 结果）。

**T53 的其他发现**（详见 07 的执行记录）：DSpark @ 130,944（KV8）能跑：117.9 对 122.5 tok/s（rounds 85 / 76，文本不同，不能直接当 A/B）。DFlash2 在 64K 取 `ASTRAL_ATTN_ROWS` 1 → 4：195.1 → 255.0 tok/s，与默认一致。两臂 plain 输出在 32K、64K、130,944 不同，其余三个长度相同（逐个比过 token）。

## 3. T63 拆分

- **T63-A（零 GPU，标准库 + 现有脚本）**：一个 CLI（`plan / run / verify / replay`）。清单 = 用例 ID、输入哈希、预期负控与判据；`verify` 拒绝缺用例、重复用例、空负控、负控未失败、哈希不符；先落在 T62（修 269 → 237 的重复）和 T53（矩阵、fill、kv8、pf 的回执与哈希）。
- **T63-B（v3.0.54 评估为 DEFERRED）**：URL 导入、AI 会话的机制清单、匹配状态机。触发条件：一周内 ≥ 3 个新外部来源，或 T63-A 被真实实验调用 ≥ 5 次。v3.0.77 已凭[共享清单与复算](../corpus/README.md)验证来源数，[07 台账](../../docs/07_tasks.md#t63-foundation)记为重开待执行（NOT_RUN）。
- 8 题 tiny 与 KVX-00 账本归 T60；T63-A 不访问 GPU、不控制服务。

## 4. 我自己的更正（T53 与本轮）

- 先前把 ⑥ 归为“不能拆出 / 空 kernel 链 0.525 ms 是步间上界”：错。graph 级 trace 的 API 时间线给出主机侧 157 µs / 步。
- v3.0.54 已发布、v3.0.55 更正：散布写成 < 0.5%（实际 decode 到 0.67%、补测 0.85%、1K prefill 到 4.1%）；⑥ 写成“≤ 157 µs”（不是严格上界）；“文本不同”写成推断（现已逐个比过 token）；07 的 T63 验收节与拆分矛盾。
- 补测 DSpark 第一格期间，我在 29 上跑过一次 sqlite 分析（单线程，nice 10），违反“测量时不加 CPU 负载”的约束；T21 交替期间也读过一次轮次日志。该格 118.4 tok/s，其余两次 117.4 / 117.9，看不出影响，但不能排除。
- 把 ⑦ 写成“未超出 5% 的关注线，不重开”：错，规格没有 5% 这条线，正确规则是“超出基线波动即重开”，32K 已满足。
- T62 的“峰值显存两臂相同”不能作为跳过导入的证据：两臂是新旧二进制，都没有跳过。
- T57 原来按“k 与 k+1 行数均分”推断草稿份额，现在改为按轮内顺序直接量。
- T53 计划内漏测与错序：DSpark @ 130,944 被误判为“同限制”跳过；T21 两臂按 cur ×3 / old ×3 顺序跑；两者已由 `t53_fill.sh` 补齐（T21 交替结果与原结果一致：264.1 / 260.1 对 264.4 / 260.0）。
- `t21_analyze.py` 曾被我放宽为“任意丢弃开头段直到数量匹配”，改回只丢“pos 4、4 轮”的热身段，并要求每个请求起点等于提示长度（`tests/test_t21.py`）；热身为每个草稿各 4 轮由 `engine.rs:123–134` 与 6 份日志核实。我一次操作失误把这份改动回滚了（`git checkout`），从 29 上已同步的同一版取回并按哈希核对。
- 另见 07：T53 期间我擅自加了 KV8 对照（18 次，约 22 min GPU），未在原计划内，如实列出。

## 5. 未核实

- pi-autoresearch 统计；平台计划里其他论文的引用；NVIDIA 说明页其余部分；Assessment 与 GR8 计划里来自外部项目 / 论文的性能数字（GR8 #615–#695、EXLR8 卡、pi-adapted 卡等）只核对了它们“未跑本机”的标注，没有逐条复核原文。
- 图复用（K24）的正确性：前提已由源码核实（§6），重放与逐位对照仍只有原型能证明。
- GSM8K 约 0.88 的下降（读图）不改变 ResidualQuant 判定。

## 6. v3.0.56 补读与核实（用户 2026-12-01 要求）

**读取**：Assessment（29,446 字符）、GR8 计划（54,993）、rtx4090 极限方案（29,603）、05（15,660）全文读到末尾。下列数字为亲手复算或读元数据 / 源码 / T53 日志所得。

**容量（G8）**。A1 的 GGUF 头：`sliding_window` 1024、`relative_extent` 1024、`loop.count` 3、24 物理层、`vocab_size_unpadded` 200058；A5 `config.json`：hidden 2304、heads 32 / 8、window 2048、block 8、5 层。源码 `cbfeb12`。
- SWA：`kv_rows = (n_swa + max(tmax, 8))` 取 64 的倍数 = 1024 + 2048 = **3,072 行**（`inkling.rs:154`，`PREFILL_TMAX` 2048），40 槽共 **480 MiB**，一致。`ASTRAL_TMAX` 更小时环会变短（例 1024 → 2,048 行，−160 MiB），代价是 prefill 分块变小，未评估。
- 导入五缓冲 72 / 56.25 / 18 / 14.0625 / 16 = **176.3125 MiB**；512 行 44.078，差 **132.234 MiB**；逐个由 `Df2::new` 的分配式得到，一致。
- 草稿逻辑权重 648,578,048 B（Q8 体 440,875,008，含重复 `wkv` 25,067,520；codebook 204,859,392；hproj 2,359,296；F32 小向量 484,352），与文档一致；日志 0.65 GB 两种口径都四舍五入为 0.65，不能区分；`Df2.bytes` 的累加式不含最后一项，与文档相符。D01 / D10 的 140.42 / 197.86 MiB 由 4.5 bpw 编码预算复算，一致。
- Scratch：静态合计 1,100.5 MiB（文档 1,099.98 不含 kdyn/vdyn 的 0.5，余差 0.06 未拆）；bank / gu / y / msgs / qa_ff / qa3 / attn_work 逐项一致。**一处需补充**：`attn_work` 38.28 MiB 按 `capacity/64` 片分配，默认 `decode_mt` / verify 路径只用 ≤ 3.05 MiB（见 review.md G8-05）。**v3.0.57 读了主机侧函数体，v3.0.59 更正措辞**：`attn_work` 的大小是公式值（24 头 × `capacity/64` 片 × 130 × 4 B，200K 时 3,216 片 = 38.28 MiB），**没有实测过分配**；v3.0.57 写“与实测分配一致”是错的。默认路径（`decode_mt` 的单 token 步与 2–8 token 的 verify 步）片数上限 `graph_splits()` = 32、行数 ≤ `QITEM_ROWS` = 8（`ops.rs:453`），上界 8 × 24 × 32 × 130 × 4 B = 3.05 MiB。全容量分片（`capacity/64`）只用于 `ASTRAL_DECODE_LEGACY` 的单 token 步（SWA 层按 `min(capacity, n_swa)`）。`ASTRAL_ATTN_SPLIT_PREFILL` 的预填按 `(pos0 + nt)/64` 取片，不是全容量；同一分支在 `hd != 128`、`n_rel > 16` 或 `n_rel` 非 4 的倍数时也会走（A1 / A4 不触发：`key_length` 128、`relative_length` 16，见 29 的 `runs/t18/20261126T151206Z/a1_tensors.txt`、`a4_tensors.txt`）。`ASTRAL_SMALL_MMA` 让 2–8 token 走 `attn_prefill`，不会用全容量分片（v3.0.57 写它会是错的）。**v3.0.60 在 `54f09c3` 复核**（`kernels` 相对 `cbfeb12` 未变）：`decode_mt`（1788 行）默认真、`use_mma`（1838）默认真、`host_group`（1833）默认假，分片逻辑在 2179–2187；v3.0.59 写“默认走 GPU 归组”所依据的函数体当时没有读，现在读了，结论不变。
- 实测（T53 的 96 个 `.mem`，三轮一致）：200K 峰值 plain / DFlash2 / DSpark = **22,496 / 23,566 / 24,050 MiB**，后两个与历史值完全相同；DFlash2 相对 plain 为 +1,070 MiB（32K–200K 同值，1K 为 +990）；DSpark 在 32K 为 +882、200K 为 +1,554。1,070 中可由静态形状解释的约 930（权重 618.5 + 缓冲 176 + 特征 72 + conv 历史 9.75 + 草稿 KV 环 40 + 草稿 / 验证 logits 11.5），其余（图、分配器）未拆。

**K24 前提**：成立，见 04 K24。`pos0` 在默认 flash 路径只影响 split 路径的分片数和诊断分支；`attn_prefill` / `attn_prep` / `store_ctx` 的 launch 参数里位置都是设备指针。**v3.0.57 更正措辞**：v3.0.56 写这句时只读了这些函数的内核侧，未读主机侧函数体；现在补读了 `attn_prefill`、`attn_prep`、`head_prep`（`DevIndex`，调用点 `DevIndex::of(&s.pos, 0)`）、`store_ctx`（DSpark 与 DFlash2）和 `KvBuf::r()`，结论不变。**v3.0.59 读全 `launch_mma`**（`ops.rs:684-811`）：参数不含位置，grid 由 `n_items` 定；默认 prefill 走 GPU 归组（`inkling.rs:2067`），`max_items` 在满块上是常量，host 归组路径的 grid 取决于当块路由，已加为 04 K24 条件 ② 的限制。工作表 `work_pf` 每块由主机重传（条件 ①）。v3.0.57 写“只读了内核侧”不准确：v3.0.56 当时读过哪些未逐一记录。

**全文读完后更正的旧数字（不改变决策）**

| 文档位置 | 原写法 | 现状 |
|---|---|---|
| Assessment §5 | 跨回放 0.87–1.10 ms / 步 | T53 的 node 级 trace 也是 1,094–1,101 µs，其中 launch 调用被 profiler 放大到 1,047 µs；graph 级主机侧 157 µs / 步（T53 ⑥）。T42 旧 trace 的 0.87 ms 推断为同一原因，未单独核 |
| rtx4090 §1.2 | 799 kernel / 步、空隙约 11%（≈ 0.91 ms）、可收割 6%–8% | T53 现为 992 kernel / 步（1K 与 64K），回放内间隙 47 µs（0.6% / 0.5%）；步间另计（同上）。K23 每 kernel 0.53 µs，单项 3% 门要去掉约 380 个（T53 ⑤） |
| rtx4090 §1.2 / A3 | 200K DFlash2 192.5 tok/s | T53：181.4（cur）/ 179.7（old）；192.5 是 64 输出 token 的旧测量（`tools/k18/results/remeasure.txt`，63 个解码 token） |
| rtx4090 §1.2 / E1 | DSpark 114K 上限 | 当时（F16 全局 KV）的容量；KV8 下 130,944 已跑通（117.9 tok/s，T53） |
| rtx4090 §4 / §5 | F2 时钟、C1 / D1 标 P0 立刻执行；门“KL ≤ 0.002” | F2 属 BLOCKED；C1（草稿温度）v3.0.40 已判不成立：我们的草稿是 argmax，已处于 Td = 0，能做的只有 C1K（T54）；D1 归 T58；正式门在 05 §3 |
| rtx4090 E4 | 无 RoPE、距离 > 1024 不敏感，适合 suffix 复用 | 前半成立：`rope.dimension_count` = 0；`tau(pos)` 只乘 q 与 r，不进 K/V；rel_bias 在距离 ≥ 1024 为 0。但后缀 K/V 仍依赖被编辑内容（SWA / 全局注意力与 conv），属有损，归 T29 |
| GR8 §1 / §19.3 / §20 | 首个原型为 G8-01 | 已由 T62 / T57 判 NO_BENEFIT（时间）；G8 其余 DEFERRED 不变 |

**确认是否需要调整**：决策没有变化。新增三处：K24 前提改为已核实并写明原型条件（04）；G8-05 登记 35 MiB 的 `attn_work` 候选（review.md）；05 §7 的运行记录格式目前没有任何运行遵守，T63-A 的回执承担它（05、07）。三份包外方案各加一行指到这里，正文不改。
