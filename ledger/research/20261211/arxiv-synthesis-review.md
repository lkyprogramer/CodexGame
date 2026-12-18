# GPT arXiv 研究综述（15 篇）评审：结合 h18br 主线的取舍

- 评审对象：`docs/Qwen4_4090_arXiv_Research_Synthesis_20261211.md`（仓库根目录下，包外；提交 `83ad5f49`）。
- 方法：全文通读；15 篇论文加交叉证据 Hopper KV4 v2，由两个子代理分组读 arXiv 原文逐条核对，循环类 7 篇一组，会话、快照、草稿类 8 篇一组。文档引用的引擎代码（fork `9fac610`）和台账条目由主代理逐处核对，子代理的关键依据也做了抽查。
- 标注：[事实] 表示可在原文或代码中直接核对，[推断] 表示推理所得，[待验证] 表示需要实验确认。

## 结论

1. 文档的数字大部分与原文一致，取舍方向基本合理：只借测法，不复活 KV4、IQ_T256，不训练。主要问题是误引、遗漏关键条件，以及优先级排序；具体见下文“需要更正的表述”。
2. 本项目主线是单会话 200K prefill / decode 的极限性能，这 15 篇都不能直接改进 h18br 的 17.49 s prefill 或 5.2–5.9 ms/步的 plain decode [推断]。
   - 循环类 7 篇：收益都是相对“自身全深度循环”计算的，上界只是把 Looped-Qwen4 拉回接近 stock 的成本。
   - 会话、快照类：作用在多轮续接上。
   - 草稿类：作用在投机 decode 上。冷启动 200K 的 CLI 场景中 decode 只占 4.7% [事实，按 P12 推算]。
3. 值得做、且对本项目有实际收益的只有两项：
   - **FreeLong 式草稿远程上下文**：在 200K 下抬高每轮接受数。
   - **HTTP 续接缺口统计**：找出本该续接却走 cold 的请求。
   两项都先做零 GPU 或 CPU 分析。
4. 文档的 P0 之一（5B，循环 CPU 状态契约）应降级：
   - LQ 的循环收益本身还没证实。LQ-R03 为 NOT_RUN [事实]；v2.2 T3 对 stock xhigh 打平，p = 0.795；验证集 NLL T3 0.28836 不优于 T2 0.28818 [事实，research/20261210/loopedqwen-v22-review.md]。
   - visit 隔离在 LQ-V22a 里已经有断言。

## 逐项取舍（调整后）

| 文档条目 | 调整 | 理由 |
|---|---|---|
| A HTTP 工具续接 | 保留，改为先在 CPU 回放统计“首分歧位置 × 改写类型”，候选产物是“消息边界多 checkpoint” | PrefixCache 只保存上一轮 hist 和一个 ck_prompt 的 checkpoint [事实，session.rs]。改写和注入的首分歧落在上一 prompt 内部时只能走 cold（200K 约 17.5 s）[推断]。每个 checkpoint 约 63 MiB（memory.rs：66,158,592 B），可以放 host RAM [推断]。源码注释已声明续接结果与 cold 只“接近”而非逐位相同，验收看路由正确、没有陈旧状态和任务终态，不要求逐 token 等于 cold |
| B 循环 CPU 状态契约 | 降级，等 LQ-R03 出净收益后再做；LQ-R03 运行时顺带测 3 项近零成本指标 | 3 项指标：浅轮与全深 argmax 一致率 α、每个 visit 的更新范数和余弦、Altum 式“修好 / 弄坏”配对口径 |
| LoopExit | 只留一个可证伪试验：中点 KV 替代的 ΔNLL，门槛远小于循环本身带来的约 0.017 nats | 原文 coda 镜像布线需要训练；从标准 checkpoint 做 CPT 改造代价大（Table 6）[事实] |
| C1 草稿距离（FreeLong） | 升为草稿线第一项；先零 GPU：把 200K 逐轮提交的 token 分为“远端拷贝 / 近窗 / 无匹配” | 证据和上界见下文 |
| C2 草稿精度（OPQSpec） | 与“草稿前向占比”合并为一次测量，占比低于 5% 就判 NO_BENEFIT（T57 先例） | 草稿已是 Q8（省 238 MiB [事实]）；OPQSpec 主结果是把 FP16 压到 3–4 bpw，2 bpw 崩溃 [事实]。收益主要在显存，不在速度 |
| C3 动作 / 重叠（SpecRouter、HeadStart） | SpecRouter 只借 greedy 下精确的离线反事实和后缀拷贝的提案测法；HeadStart 不适用 | HeadStart 需要训练 probe 和 adapter，用 green context 限 64 SM；4090 上草稿和 verify 都受带宽限制，重叠的净收益只有个位数百分比 [推断] |
| D1 QSA 重复读取（Sieve） | 归到“跨 query 共享 gather”（QSA 评审已登记）的前置统计，加上 verify 8 行的统计 | Sieve 的重叠是同一次追加内相邻 query 之间的，只用于 prefill 和追加 [事实]。稀疏注意力占 204,800 prefill 的 9.4%，注意力快 1.5× 时整段约省 3% [推断] |
| D2 RAM 快照（StateTier） | 只做原样（exact）快照，删掉 INT8 阶段 | StateTier 只评估了 GPU 层；吞吐收益来自多请求弹性池 [事实]。单会话 INT8 每份只省约 45 MiB |
| TRACE、KV4、RLD、Altum、LOON、LoopAhead、DMO | 同意文档：只借评价或测法，或者不适用 | — |

### FreeLong 方向的证据与上界

- P12 的 204,800 长提示：82 轮出 256 token，每轮 3.12 个；短提示每轮 2.9–6.8 个 [事实，p12_gate/STATUS]。NInfer 从 1K 到 4K，每轮从 2.92 降到 2.37 [事实，07_tasks]。这些与草稿 2,048 窗口吻合，但混入了内容差异 [推断]。
- 显存：草稿的上下文是每 token 一行 h 维的 `ctx = hidden_norm(fc·taps)`（draft.rs:6–9）[事实]。200K 用 BF16 存约 0.78 GiB，可放 host 内存按需上传 [推断]。文档的“7.81 GiB”是按原始五路 tap 估的，算错了对象。
- 选块：FreeLong 的工作集是 512 个近窗 token 加按目标 retrieval head 选的句子，共 2K，每次 verify 后重建并重新编号位置 [事实]。可以考虑直接复用 QSA 索引器的 top-k 块 [推断，待验证]。
- 上界：每轮从 3.12 个升到 4.2–5 个时，200K 投机 decode 每 token 快 25–38% [推断]。这影响的是长输出和多轮代理场景，不影响冷启动的首字时间。

## 需要更正的表述 [事实，子代理核对原文]

- **RLD**：MMLU 上 RLD 在 T4/8/16 分别是 65.7/65.9/65.9，各深度都稳定，只是始终低于原版 T4 的 68.3。文档“T16 才稳定”不对。
- **DMO**：MAUVE 0.261 和 0.866 是两种训练目标各自的值，不是前后改进。
- **Frozen-KV**：§4.3 证明冻结前每多跑一轮标准循环，剩余所需轮数减半，支持中点设计；文档只写了“没证明中点必败”。
- **TRACE**：4.7 / 3.2 是绝对百分点的 regret，不是相对下降。“严风险配置全回退”言过其实，BM25 在 α = 0.10 时只退到 k≈16。
- **StateTier**：“短共享前缀”实际是 16-shot、约 6K；56.9 / 62.1 / 43.8% 来自 Qwen3.8-27B。
- **Sieve**：“与 KV 头共享读取不同”原文没有这句话。
- **OPQSpec**：EAGLE-3 的对照是 matched 而非 paired。EAGLE-4 的 +11.4% 含 Ring 通信改动，草稿本身只贡献 +1.7%。
- **SpecRouter**：原文 Prop. 1 说 greedy 下离线反事实是精确的，与文档“走过的轨迹不能评估未选动作”相反。
- **HeadStart**：按 Table 4 算约 1.03–1.10，1.11 复现不出。
- **KV4 v2**：1.10–1.76× 合并了两个变体；batch 1 整步只快 1.01–1.05×，prefill 慢 7%。44%→29% 的同条件下 FP8 已是 31%。
- **FreeLong**：7.81 GiB 估错了对象，见上文。

## 文档里属实的项目侧论断 [事实，主代理核对 fork `9fac610` 与台账]

- 工具 schema 渲染在第一个 system turn（qwen4chat.rs）。所以 TRACE 式动态 schema 每轮都会把前缀打到 cold。
- HTTP 的 `prefill_ms` 从第 93 行起计时，不含第 46 行 `begin()` 里的 rewind 和 reset（qwen4engine.rs）。
- T3 循环 plan 的状态槽为 GDN 54 / QSA 18（memory.rs 测试）；kept-block 采集要求 `SCRATCH_ALIAS=0`（session.rs）。
- **静态缺陷**：CLI `--sweep` 用 `det.cand_ids.len() / path.len()` 反推候选宽度（main.rs:1474）。设置了 draft floor 时，path 被截短（draft.rs:450–460），候选按行切分会错位；path 截成空时整数除零 panic。只影响诊断工具，不影响生产投机路径。
- 台账引用核对无误：草稿 Q8 省 238 MiB；LQ-V22a 的 32K T3 OOM 在 24,020 MiB；184,583 token 续接 1.24 s，对应冷算 50.8 s；R17 降深在 Inkling 上过不了 KL 门。

## 对后续计划的修改

1. **主线不变**：在逐位约束下继续 decode 和 prefill 的 kernel 工作。nsys10/11 与 ncu9 显示，dz GEMV（bf16，33 个 block）DRAM 38.7%、占用率 16%，属于延迟受限；专家 GEMV（iq3_s）受指令限制。这两项都是逐位杠杆，15 篇论文都没有覆盖。
2. **修复 sweep 的 floor 缺陷**（工具层面）。
3. **零 GPU 的 FreeLong 分析**：用 200K 逐轮日志做接受 token 分类，必要时补一次 sweep。远端类明显偏低时，再立移距实验和 ctx 外存方案。
4. **HTTP 续接**：先在 CPU 上构造工具多轮回放，统计首分歧位置 × 改写类型，再决定是否做消息边界多 checkpoint。
5. **循环线**：等 LQ-R03 的排期，届时附带 α、更新范数和余弦、修好 / 弄坏配对三项测量。
