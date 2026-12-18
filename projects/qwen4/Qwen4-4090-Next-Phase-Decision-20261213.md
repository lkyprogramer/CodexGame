# 单张 RTX 4090：Qwen4 收口后，下一阶段做什么

**评估日期：2026-12-13｜修订：Qwen4 已生产上线，独占显卡时以实测稳定性决定显存使用。** 原 4 GiB 是 v3.0.415 的历史验收条件，不再作为本方案的固定保留。既有台账不改。 已读取 Mac 两个最新本地检出，工作树干净：CodexGame `4090-report@85040dbffb97241794c83c1bad20ca4629f2758e`（v3.0.416 与部署指南），引擎 `q4-m0@222aea8f2601f978449c1bca410ee941a8458247`。四个 GPT‑6.3 Astra Max 并行复核内核、会话、Loop、普通 Qwen4；所有检查只读，未占用 4090，未改服务。本报告用 **实测 / 源码推导 / 建议门槛** 区分证据。

## 决策：Qwen4 已上线，下一项做主会话＋两个短工位

| 优先级 | 做什么 | 为什么 | 怎么决定投入 |
|---|---|---|---|
| **P0** | 用已上线的 Qwen4 固化真实工作流基线，补客户端 200K 输出预算回归 | HTTP 切换已经验证，不重复迁移；生产依然单会话排队 | 按实际请求记录延迟、前缀命中与容量错误，作为多槽验收对照 |
| **P1** | 一份 Qwen4 权重，常驻一个长主会话和两个独立短槽，首个实际作业配置 8K×2；先共享 GPU 执行器、做协作式轮转 | 保住主会话的 KV/GDN 状态，解决子任务往返挤掉 200K 前缀的问题；按实际工作流使用独占显存 | 先单个 4K 冒烟，再 8K×2；实际任务需要时升到 16K/32K。每档用显存、主会话尾延迟、整个任务到正确交付的时间决定 |
| **P1 并入同一回放** | 对可独立验收的短子任务使用普通 Qwen4 low，验收失败才用 xhigh | 本地 R03 的逐题反事实里明显有净收益空间，直接服务于短工位 | 只凭真实调用、含校验开销和第二次执行成本，达到 ≥10% 任务用时改善且不降质量 |
| **P2，受数据触发** | 若真实工作负载主要耗在生成，先追踪现有 CUDA Graph 的关键路径，再原型一个小的持久化/融合段 | 1.5–2× 只是 plain 路径的乐观上界；当前服务更关键的是 DFlash2 verify 和实际任务关键路径 | 一段原型先过逐位、spec、显存和主会话 P95；足以改善用户等待再考虑扩大 |

**对 Claude 的判断：** 单会话、当前量化、逐位合同下的工程阶段已经收敛，可以冻结基线。它不意味着 4090 的硬件上限已到，也不等于服务和任务效率没有改善空间。当前 Loop v2.2 确实没有 4090 主力部署价值；社区证据允许保留一个研究假设，但不需要现在为它安排 GPU。

## 1. Qwen4 已上线：把生产回执作为下一阶段对照

### 1.1 已确认的生产现状

- 本地台账 v3.0.416，发布检查和[部署指南](https://github.com/lkyprogramer/CodexGame/blob/85040dbffb97241794c83c1bad20ca4629f2758e/docs/Qwen4-35B-A3B-Deployment-Guide.md)已归档。[生产身份](https://github.com/lkyprogramer/CodexGame/blob/85040dbffb97241794c83c1bad20ca4629f2758e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/prod_switch/prod_IDENTITY.json)与旧验收二进制同指纹 `5318890b…`、来源 `805bf50`，对外模型 `openclaw/Qwen4-35B-A3B`，`ctx=206848,tmax=4096`；旧 systemd unit 名 `openclaw-qwen38-next.service` 被有意保留，不表示仍在跑 Qwen3.8。旧模型 ID 请求仍可用，实际归因看 `/v1/models` 和生产身份，不能只读客户端请求里的 model 字段。
- [客户端冒烟](https://github.com/lkyprogramer/CodexGame/blob/85040dbffb97241794c83c1bad20ca4629f2758e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/prod_switch/check2.json)和台账确认 10/11；鉴权、旧 ID、SSE、真实工具调用与返回都过。唯一没过是 `max_tokens=50` 的多轮，默认 thinking 消耗完预算；台账记载改到 2,048 后两轮正确。两个同时发来的请求都应答，当前仍是**单执行器排队**，未实现独立多槽或批处理。
- [32K](https://github.com/lkyprogramer/CodexGame/blob/85040dbffb97241794c83c1bad20ca4629f2758e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/prod_switch/ux_32768.jsonl) 与 [200K](https://github.com/lkyprogramer/CodexGame/blob/85040dbffb97241794c83c1bad20ca4629f2758e/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/prod_switch/ux_204800.jsonl) 各 9 条，复算 **18/18 HTTP 200、任务检查通过**。200K 档冷实际 194,824 输入，首个有效输出 **16.245 秒**（首推理），工具参数齐备 **16.410 秒**，工具结果续接首正文 **53.9 ms**、全文完成 **1.146 秒**。这是切换冒烟，不是持续负载 P95 或 204,800 实际输入。
- [Q4-16 性能归档](https://github.com/lkyprogramer/CodexGame/blob/92433d6f71908f999c22197c6462a72a3ad66f19/docs/inkling-4090-lab-v3.0/research/20261213/q4-16-acceptance.md) 是旧的单会话技术基线：四档两轮 CLI greedy 中 spec 与各自 plain 相同，204,800 plain 5.84–5.98 ms/步，spec 3.54–3.64 ms/产出 token。生产启动记录常驻约 20,062 MiB，与另一轮 CLI 峰值 19,954 MiB 是不同采样，详见 §2。所有“已上线”均取自本地部署回执，不代表我另对线上发请求。

### 1.2 把真实客户端输出预算变成一个小回归

服务检查的是带模板、历史和工具 schema 的**已渲染输入**。当前 DFlash2 block=8、预留 9 位：206,848 − 204,800 − 9 = **2,039**。实际 204,800 输入加 `max_tokens=2048` 就会 400；关闭请求的 speculative 后也只有 2,047。若要 4,096 输出，现配置输入至多 **202,743**，还要为下一工具回合另留预算。两次长档上线/验收冒烟都没有触及精确 204,800 的 HTTP 边界。[request_room](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/api/src/engine.rs#L223-L228)。

**先做客户端回归，不动已上线配置：** 用同模板 tokenizer 或本机 `/tokenize` 测含 schema 的完整历史（公网 nginx 当前不转发 tokenize）；覆盖 2,039/2,040、4,096、工具追加和 `finish_reason=length`，不把空正文误判为会话丢失，也不静默截断。保留主会话 effort 与工具 schema 顺序。若真实负载证明确实需要 **204,800 输入 + 4,096 输出**，另在测试窗口验证 `ctx=208908`（加 spec 9 位，再按 4 对齐）。新增 2,060 位置，KV＋块键约增 **22.95 MiB**，其他开销按实测。保持 204,800 输入上限，且本轮扩容不能替代下一轮预算。

### 1.3 下一张任务单就是「保住生产主会话」

1. **先离线固化压力轨迹。** 从原有工作流取匿名 token 长度、工具交接和验收夹具，覆盖长主会话 A、两个真实长度的子任务 B/C、主会话带工具结果恢复。沿用上线回执和当前单会话做基线，不重跑 Qwen3.8 迁移。不复制私有原始提示、不双发带副作用的工具。
2. **只用现有无正文请求日志补生产观察。** 按工作负载记录 prompt/生成 token、排队、前缀命中、prefill 和 decode；把意外 400、5xx、`finish=length` 空正文拆开。缺实时 `/metrics` 可先用现有 `/health`、`/ready` 和 `requests.jsonl`；systemd **开机不自启**已记录，不擅改。
3. **进入独占测试窗口再跑新二进制。** 当前生产 Qwen4 和拟议 1+2 不能在同卡同时装载；新候选须使用经批准的窗口。回退优先回当前生产 Qwen4 的已存产物和配置，只有整个 Qwen4 服务有不可解故障才走部署指南里的 Qwen3.8 备选。任何变更先验主会话不回退、多槽正确性和满载显存，报告才是方案，不是上线授权。

## 2. 一主两短：真正要做的是保住主会话，不是跑三个模型进程

### 2.1 显存账：用生产实测作起点，不硬留 4 GiB

单卡总量 **24,564 MiB**，上线回执常驻约 **20,062 MiB**，生产稳态账面余量约 **4,502 MiB**；独立 CLI 负载测得 4,610 MiB。用 CLI 粗扣约 103 MiB 的 HTTP device checkpoint 得 4,507 MiB，与线上稳态数量级一致，**不要再从 4,502 MiB 重复扣 checkpoint**。4,502 MiB 是当前常驻观察，新增状态、工作区、图和 runtime 峰值共用，不能当可无条件分配的峰值。先测实际高水位，再把确认可用的显存用起来。主会话约 2.9 GiB pinned host marks 属于主机 RAM，另监控 RAM 和 PCIe。

按实际 40 层（30 GDN、10 QSA）推导，每槽固定 GDN/PLE 63.09 MiB，加 FP8 KV（含 FP32 scale）10,400 B/token、FP32 index block key 1,280 B/token 和 raw ring。表中为两个独立 plain 槽共享权重、QSA score 与激活 scratch 的新增私有状态：

| 每短槽总容量 | 两槽状态：prefill 256 / 4096 | 从 4,502 MiB 粗扣 4096 分块状态后 | 用途 |
|---|---:|---:|---|
| 4K | 220 / 257 MiB | 4,245 MiB | 单槽冒烟用 |
| **8K** | **311 / 349 MiB** | **4,153 MiB** | 正式第一档，覆盖既有 4.5–5K 子任务加输出 |
| **16K** | **494 / 531 MiB** | **3,971 MiB** | 工具返回或多轮历史频繁超过 8K 时启用 |
| 32K | 859 / 896 MiB | 3,606 MiB | 仅在实际任务可减少重算或失败时启用 |

以上不含新增 CUDA Graph、logits/输入 staging、额外 arena 上取整、CUDA 模块与碎片，也不含短槽单独草稿或完整快照。增量公式（容量为 4 的倍数）：`66,158,592 + 11,680*C + 5,120*min(C, chunk+3)` bytes。256 只是容量表采用的规划形状，不是已验证的调度粒度。现有 prefill 用全局 tmax=4096；在改造独立 launch_limit 并强制校验前，按表中的 prefill 4096 列预算，不能直接分配 259 行 ring。短槽上下文包括 system、工具描述、返回、历史及输出，plain API 另留 1 个位置；给 worker 传小任务包和必要片段，而不是复制主会话。计算依据：[memory.rs 的预算与实账](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/model/src/qwen4/memory.rs#L228-L306)、[Session::state_ledger](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/model/src/qwen4/session.rs#L2425-L2470)。

### 2.2 内部接口与迁移顺序

**现在是什么：** HTTP 可以同时接连接，但 Job 只有 prompt、采样、取消和响应通道，没有会话标识。[qwen4engine.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/api/src/qwen4engine.rs#L36-L104) 只有一个 `Backend { s: Session, pc: PrefixCache, ... }`，逐请求跑完才拿下一个。前缀复用是针对这一份状态，不是三份会话池。现有 [Session](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/model/src/qwen4/session.rs#L1788-L1854) 同时装权重、scratch、会话状态及 graph。增大 queue 不会增加独立状态。

**第一版怎么拆：** 固定一个 GPU owner。不可变权重、CUDA context、KernelRegistry 及可证安全的 workspace 只保留一份；mutable state 分三份：QSA K/V、index 块和未封口 ring、GDN recurrence/conv、PLE 历史、位置和事务边界、已承诺 token、采样 seed/cursor、停止及 SSE 解析状态。主会话独占原有 draft 状态和主 PrefixCache；短槽须真正脱离 draft 和 taps（[仅传 speculative:false 仍可能在 prefill feed 主草稿](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/model/src/qwen4/session.rs#L2485-L2513)），先只复用本槽完全匹配的前缀，重写就只清本槽重算，暂不增加每槽 device/host 回滚表。QSA 旧行不会因为保存了 GDN checkpoint 就复原，不能把今天的单链 checkpoint 当通用换出格式。

- **阶段 S0：证明有真实收益。** 记录一轮 `A(长主)→B(短)→C(短)→A(带工具结果恢复)`，与 A 独占和现有接口队列比较。看第二次 A 复用多少 token 与花多久；若 B/C 在主会话纯工具等待期运行，不等于 GPU 能三路同时算。先测本地任务真实等待构成。复用你 [11 月 18 日同卡十轮工作流](https://github.com/lkyprogramer/CodexGame/blob/92433d6f71908f999c22197c6462a72a3ad66f19/docs/qwen38-27b-4090-130k-multisession-20261118.md#L29-L50)：Qwen3.8‑27B 的 HyperQwen 双子在同配置下改推理错峰，父任务 73.79→10.27 秒且两组各 20/20；它证明保前缀值得测，不能外推给本次 Qwen4。旧轨迹第二次子输入已到 4.5–5K，所以正式工作流从 8K×2 起，4K 仅作接口冒烟或精简任务。
- **阶段 S1：单 4K 槽冒烟，再到 8K×2。** 先给 B 和 C 共用同一个 4K 物理槽（约 110 MiB），分别跑一次性调用，验证 A 热状态；只有 B/C 都需要保有多轮状态才加第二槽。 从现有请求处理提炼可挂起的 prefill/one-step/verify-round；调度只在小段结束、spec 完整 `commit`、CUDA 完成事件生效时切换。优先用主会话等待工具的空隙，其次严格主优先、短槽有上限/保底。切槽前回收异步 mark，丢弃或重传 staged/prefetch 的输入；主 graph 保地址稳定；短槽 eager 先行，共享 scratch 必须有所有权与事件栅栏，graph 捕获绑定具体地址不能假定可复用。确需调宽度再评估 graph，不给每个 slot 每种形状预捕获。
- **阶段 S2：看实际历史增长升 16K，再评估 32K。** 私有路由由受信任的本地编排器发放 `owner/slot/generation`；对话 ID 不是授权。缓存命中至少绑定模型、模板、精确 token 前缀和会话所有权；最后一次 event 完成后才复用槽位。取消只清本槽未提交事务，SSE 背压按请求隔离；保容量失败短任务排队、回压或回到单槽，不驱逐主会话。现有不传会话路由的客户端仍走原路径。余量优先用来保留实际需要的会话状态；若连续排队再试只对高频宽度捕获 graph，或用小批量共享权重读，不为填满而分配。
- **只有已证明排队仍是瓶颈，再考虑小批量 verify。** [NInfer 的直接实测](https://github.com/iosub/qwen4-ninfer-all/blob/master/docs/qwen4-35b-a3b.md#dflash2-drafting) 证明同卡三请求有吞吐空间：同系 IQ3_S、三请求更新后的聚合值为 chat 414.8 tok/s、math 646.8 tok/s，各自单请求约 287.5/545.8，不能拿来预测主会话的延迟。它未覆盖我们要求的 200K 主会话续接、该测试关闭前缀复用；作者报告宽验证可能改变 greedy rounding，而且更多 graph 形状代价可达数百 MiB。借鉴的是形状预算和主请求保护，不是移植分数。[Sarathi-Serve](https://arxiv.org/abs/2403.02310) 支持“切小 prefill、避免挡住正在 decode 的请求”的设计理由，仍需本机验证其数值和尾延迟。

### 2.3 交付门

| 门 | 怎么测 |
|---|---|
| 状态正确 | 固定 greedy IDs，独占 A 与 A/B/C 交错逐 token 相同、标准化工具结构与参数一致；B/C 横向用不同私有提示做隔离负对照。覆盖相同前缀不同所有者、改尾、工具追加、取消、EOS、槽回收、验证部分接受。采样另验每请求种子与位置边界，同一路径的重现性；更换执行算法的分布等价另验。 |
| 显存/稳定 | 用真实 HTTP 服务，204,800 渲染输入、合规生成预算、两短槽满载、复用/取消/重建一轮和长时压力；记录驱动高水位及各 allocation 账簿。不设固定 GiB 线。预热并预分配主槽、子槽、图和草稿，测 allocator 与驱动高水位，覆盖启动、冷/热、最大 verify、断流、重建及持续混合峰值。按最高已知分配、实测波动与测量误差确定准入水位，先确保主路径的下一个大分配，再收短任务。用零运行时 OOM/意外 5xx、不驱逐主缓存、SLA 不退决定可用上限；越界先排队/拒绝短任务。100 ms 的最低空闲采样不能证明瞬时 0 MiB 稳定。 |
| 主用户体验 | 先冻结 SLO。初筛可采用主会话 P95 首有效输出/工具参数时间 ≤独占 1.10 倍、SSE P95 token 间隙增幅同时按绝对毫秒报告，不允许长短槽频繁制造可见停顿；实际值由阶段 S0 标定。以工具等待与活跃 streaming 两种状态分别计。 |
| 投入回报 | 至少一种高频父任务从开始到正确交付缩短 ≥15%，或在不伤主会话的情况下挽回原队列无法按时完成的子任务；报告子任务 P95、主续接命中率、排队和峰值显存，不以聚合 tok/s 单独放行。 |

## 3. 优化「少算」：短工位优先尝试可验证的 low → xhigh

LQ-R03 的 low 臂本身不是默认推荐：agentic 低档 220/240、xhigh 232/240；代码低档 480/492、xhigh 484/492。值得做的是把低档用于**有独立可执行验收条件**的子任务，如结构化提取能与原文逐项验证、代码修改有独立测试。开放式主任务维持原档，不能用模型自评冒充验收。

在 732 个配对轨迹上，按同题同 seed 模拟 “low 被独立验证判败 → 再跑 xhigh”，用 \(\bar T = (\sum L_i + \sum 1[low_i\text{判败}]X_i)/n\)：

| 任务 | 全用 xhigh 均时 | 理想路由均时 | 为保至少 10% 净收益，校验/排队/误重试可消耗的平均预算 | 双对 / low 独对 / xhigh 独对 / 双错 |
|---|---:|---:|---:|---:|
| Agentic，240 | 6.109 s | 4.478 s（−26.7%） | 1.020 s/单 | 212 / 8 / 20 / 0 |
| 代码，492 | 2.483 s | 1.400 s（−43.6%） | 0.834 s/单 | 474 / 6 / 10 / 2 |

另做了一个确定性干跑：240/240 低档计划都能过 JSON/schema，20 条语义错误没有一条可靠 schema 拦下；按题面输入逐步模拟容量、依赖、迁移前置条件和健康检查，在该归档上 220 通过、20 拦截。它与原评分同源，不是新题泛化证明。第一版应该做这种无副作用状态模拟，而非只做 JSON 验证。

这是**用已知判分作理想验证器的离线反事实**，不是上线质量/时延承诺。换另一个重试 seed，agentic 的理想正确数可从 240 降到 237。实际做法：独立验收，不暴露隐藏标签；有工具副作用的任务先以沙盒/回放试验，只在最终选择后执行一次，不把 low 失败重试变成重复写入。回放下分别测漏判、误判、校验开销和新输出的实际重试时延，然后在新冻结任务上和 stock xhigh 对比。提案门：质量按任务族不退，P95 不恶化，带所有开销后均时 ≥10% 改善。[模板源码](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/api/src/qwen4chat.rs#L406-L416) 将 effort 和工具声明放在开头；在主 200K 上切档可能破坏几乎整条前缀。主会话冻结实际档位与工具顺序，low 和 xhigh 回退用独立短上下文，测真实重新 prefill，并增加业务默认 high 一臂对照。此项可以在隔离服务先做，不依赖三槽改造。

## 4. 只留一个换草稿的低成本对照：Inco DFlash2

[Astra 复核的候选 Inco@c5a9152](https://huggingface.co/incoai/Qwen4-35B-A3B-DFlash2/tree/c5a9152602aa9af9165e518f1df3aa09688217fe) 与[当前 RadixArk@cb9d9b2](https://huggingface.co/RadixArk/Qwen4-35B-A3B-Dflash2/tree/cb9d9b21871526620506c9a6fb4d3f5ffff1bdc7) 的 config 字节一致；读取两份 safetensors 文件头，81 个张量的名称、形状、类型相同，约 395.16M BF16；权重哈希不同。block=8、window=2048、tap 与 selector 形状一致。可在同一引擎、同一量化路径串行替换草稿目录，无需双草稿共驻；形状相同不代表加载语义、接受率、显存峰值都已验证。

[Strata #9365 的第三方 A/B](https://github.com/Niko1221/Strata/issues/9365) 值得借鉴的是方法和初步信号：两臂相同 flags、RTX 4080 Super 上交错各三次，短/4K/16K decode 改善约 5–15%；其 14–31K 真实工具链和约 185K 测试几乎持平。不要按它的「长上下文」名字给我们的 200K 优化预先记功。

**怎么做：** 机会窗口只做一次，无需训练。用 `805bf505`、同 trunk/overlay、部署 Q8 和 floor=.35 固定，先过加载、五个 tap 到对应 hidden 的合同和自身 plain greedy 逐位。小面板先比 8/16K 的代码、工具和普通对话（主概率分布不变；采样不是同 seed 必同文本），有信号再测 32/128/约195K，分 thinking 与 greedy。按每轮实际提交 token、verify 成本、P95 首答案、完整任务计时、长距质量和峰值显存放行；建议真实短任务总时延 ≥3% 改善，长主会话各门不退。接受长度变长但 verify 更慢，不算收益。

**如果真实 thinking 的 decode 仍占比高：** 现有 [采样逻辑](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/api/src/qwen4engine.rs#L531-L545) 用 greedy 草稿当点质量；接受率是目标概率 p(d)。可先在相同 anchor 的**第一提议行**采集目标 p 和实际草稿候选 q，计算接受重叠 Σmin(p,q) 相对 p(d) 能增多少，尚不用改运行时或外推后续行。若信号够大，按[精确投机采样](https://proceedings.mlr.press/v202/leviathan23a.html)重验真 q（从 q 抽、按 min(1,p/q) 接受，拒后从归一化的 (p−q)⁺ 抽），工作量由相同前驱条件下的实际分布与开销决定。[SGLang 实现](https://github.com/sgl-project/sglang/blob/5cabdacefb787f4f75c397f57a725df1c3527b44/python/sglang/srt/speculative/dflash_worker_v2.py#L2130-L2203) 可对照。宽度必须在抽样前定，不把 selector 分数当 q；贪心保逐位，采样用小词表分布测试、真实拒绝/停止/回滚正确性。先做记录与上限评估，有足够收益再实现。

## 5. Persistent megakernel：是什么，为什么先不重写

**一句话：让一组 GPU 线程块留在芯片上，在核内按依赖领取并执行多个阶段，而不是每个小算子都作为一个独立 kernel 等待启动。** 例如一段中把量化矩阵乘、缩放、门控、合并交给常驻 blocks，局部中间值尽量在寄存器/共享内存传递。CUDA Graph 是 CPU 一次重放一张由很多 kernels 组成的图；融合 kernel 负责把一段算术合并；persistent megakernel 更进一步，把任务队列、依赖或阶段调度移到 GPU，一次 launch 可以覆盖多个算子、层或一小段 decode。它不意味着 35B 模型权重常驻寄存器，也不意味着一个 kernel 永不退出。常驻规模过大、寄存器/共享内存占用、同步和不规则 MoE/QSA 会压低占用率，并与 1+2 的公平调度冲突。工程上要能有界退出和让行才能并入服务。[NVIDIA CUDA Graphs](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/cuda-graphs.html) · [NVIDIA grid 同步约束](https://docs.nvidia.com/cuda/cuda-programming-guide/05-appendices/device-callable-apis.html) · [Mirage MPK 作者论文](https://www.usenix.org/conference/osdi26/presentation/cheng)。MPK 最高 1.7× 是作者 A100/H100/B200 等配置的结果，不是 SM89 上已开 Graph 的 Qwen4 预测。

### 5.1 账本能推到哪一步

| 证据 | 可推得的结论 |
|---|---|
| 部署路径已有 `ASTRAL_Q4_GRAPH=2`；[历史图实验](https://github.com/lkyprogramer/CodexGame/blob/92433d6f71908f999c22197c6462a72a3ad66f19/docs/inkling-4090-lab-v3.0/CHANGELOG.md) 报告 plain −8–12%、spec −2–7% | 「没开图→开图」已兑现；新原型必须和 Graph=2 比。已归档的 D2/D2b 更正了 D1 的 15–20% 空隙解释，不能按这一比例算可消除的 launch。按 GPU 时间区间并集计，不能把多 stream 的 kernel 时间相加。 |
| [带宽微基准](https://github.com/lkyprogramer/CodexGame/blob/92433d6f71908f999c22197c6462a72a3ad66f19/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/q416_panel/membw.txt) DRAM 读 945.9 GB/s；验收的 2.5 GB/步是推断而非硬件流量 | 按部署权重目录、8/256 路由比例重算，一次各触达的名义量约 **3.221 GB/步**：非路由 2.811 GB（含 HC 0.687 GB、LM head 0.540 GB），活跃专家约 0.410 GB；不含 KV、工作区和草稿，read-ahead 同一份权重不能另当有效数据。这个假设对应 3.41 ms，plain 8K/200K 现为 5.19/5.91 ms，条件理想比 1.52×/1.74×。缓存重用可能更低，额外交易也可能更高；先实测 DRAM，不能以任何一个推算做理论硬下限。 |
| 204,800 DFlash2 轮次均值 11.716 ms，draft 1.574、verify 9.820、commit 0.318，平均每轮产出约 3.26 token | verify 占约 84%。只改 verify，整轮省 3% 需省 0.351 ms/轮，整轮提速 1.5× 则 verify 约须省 40%。改快 plain 的 t=1，不代表 spec t>1 verify 得到同样的收益。 |
| 同一文档 200K 约 16.3 s HTTP 首有效输出，DFlash2 单看 CLI 约 3.59 ms/token | 量级示例（非同轨迹实测）：只把 512-token 的 decode 提速 15%，整个冷请求也只约省 0.24 秒；热长输出占比高时才有更强商业理由。先看真实负载的 decode 关键路径占比。 |

### 5.2 怎样用最小投入验证

1. **先只测量。** 在已获准的 GPU 窗口把长 think、代码、短工具分别 AB/BA 复测，预热和首轮分开；保留现有 Graph=2，围绕稳态标记 draft/verify/commit 和 graph 节点，采样 DRAM read/write、L2 hit、SM active/occupancy 与可归因的空隙。用不开 trace 的 CUDA event/墙钟交叉对拍。已有面板给了分工，不需要重跑所有内核候选。若整体 decode 占比只有 20%，即便快 1.5×，总任务也只快约 7%，不能靠内核宣传值立项。
2. **最便宜的一刀：现有 Graph 内重叠非路由与路由专家。** [本地实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/222aea8f2601f978449c1bca410ee941a8458247/crates/model/src/qwen4/session.rs#L3890-L4000) 在共享 inp 就绪后串行跑 routed 与 shared，最后 combine；[qwengine 同款模型的实现](https://github.com/satellitedown/qwengine/blob/c1a62a3a3608133bd67b91aabde4379273b08288/src/model/forward.cpp#L333-L369) 用辅 stream 重叠。仅试 verify 2–8 行：事件 fork，原 stream 保持 router/IQ 链，辅 stream 复用相同算术做 shared_gu→SwiGLU→shared_down，combine 前 join，不能跨到下一层 scratch 复用。40 层累计 shared 支路若小于 0.35 ms/轮，完全隐藏也不过 200K spec 的 3% 门；SM89 实测带宽让两条支路互抢资源也会吃掉增益。此项测的是可重叠空间，不冒充 megakernel；拿到收益后再把证实有效的投影/融合段做一段有界 GPU 调度原型。
3. **扩展门高于 3% 的普通小优化。** 建议一个工作日以内完成可测量的小段预研。开发扩展的门是：逐位和 spec-to-plain 一致、实测最高负载与分配回退合格、短任务让行与主会话 P95 不退；真实 decode mix 至少 10% 更快，而且任务级 ≥5% 或能解掉明确 SLA 缺口。对当前 200K 正式合格的二进制不改默认开关。始终以未插桩 A/B 的真实墙钟为准。

如果 A/B 显示痛点主要是长文冷读而非 decode，优先只定位一个大份额的 HC projection 或 dense Q8 prefill 形状。台账的 dense 约 22.5% 算术峰值是一次局部测量，带宽、混合精度和形状都可能限制效率；用本次 HTTP 的关键路径确认占比再设目标。举例：若该家族确占端到端 17%，要换来整体 3%，至少要净减该家族 17.6%，而不是把 TOPS 差直接换成速度。这是测量项，不先列一串 kernel 改造。

## 6. 循环 Qwen4：什么结果才值得重新开题

**当前决策：保留研发基线和结果，不把 v2.2 固定深度接入主会话或短工位。** [冻结 LQ‑R03](https://github.com/lkyprogramer/CodexGame/blob/92433d6f71908f999c22197c6462a72a3ad66f19/docs/inkling-4090-lab-v3.0/tools/q4/results/q4_21f_20261209/lqr03_run/verdict.txt) 的四臂各 244 题 × 3 seeds，无强制截断，比较的是同一当地量化/Swift 路线的 HTTP 无草稿模型。T=3 的 agentic/代码思考 token −16.0%/−8.9%，但墙钟 +71.7%/+75.0%，准确率分别 93.75% 对 96.67%、97.76% 对 98.37%；T=2 仍 +28.3%/+22.7%。能力合同 PASS 不代表已证明质量非劣或时延合格。原先不确定性排查修正了随机 Python hash 导致的题目差异，不构成 runtime 不确定性。

**按全部输出算，而不是只看 think。** 用本地归档按题与 seed 对齐，定义 `c=Σ请求wall/Σcompletion`（含 HTTP 与 prefill，非 kernel 时间）。用同成本率作量级外推，达到同用时需要将全部输出压到 `c_stock/c_loop` 的比例。T2 两组实际少 14.4%/18.0%，打平约需少 33.3%/33.2%；T3 实际少 10.6%/8.6%，打平约需少 47.9%/47.8%。这还没有付上线版普通 Qwen4 带 spec/前缀复用的机会成本。因此「作者少约 47% think」也不能直接推出我们的总用时会打平。

**社区能支持的最窄研究假设：同一底座上，用真正减少执行的早退，只处理有可验证收益的一类难题。** [作者正式修订](https://blog.tiltastech.com/projects/looped-qwen4-controlled-reanalysis/) 使用 FP8 底座和不同预算，宏平均 82.57% vs 81.98%，配对 +31/−28，p=.795；在结构计划和修 bug 的作者设置中确实压缩了 think。从作者 [固定版原始归档](https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B/tree/1574631bdf25566d969a65292cc41234da4228c8/eval_v22) 对齐复算，规划全部输出 −42.5%，批跑 124.85→123.16 秒；代码全部输出 −35.9%，批跑 107.73→76.65 秒。这是特定 FP8 批跑下的正例，并非单张 4090、单请求速度。实际底座路径、stock 输出长度和预算不同，作者还分开了强制收尾与未强制结果；它不足以推翻本地 A/B。[HF 公开对照原始轨迹](https://huggingface.co/datasets/akhilaaa3/qwen4-35b-looped-vs-stock-eval) 的旧 adapter 独立试验 475/臂同为 368 通过、T3 约慢 2.06×；[Reddit DeepSWE 实跑](https://www.reddit.com/r/LocalLLaMA/comments/1yf5r49/qwen435b_looped_tested_on_deepswe_11/) 的 128K 分支也没有显示净优势（作者披露循环关闭 LoopCD、不同物理卡、单次运行）。这些是交叉核验，不代替 4090 实测。

[Adaptive 的 HF 卡](https://huggingface.co/rapid-mlx/Adaptive-Looped-Qwen4-35B-A3B) 给了更有意思的指标：Auto 的平均所选深度约 1.92，以及只提交第一轮状态。真正要借鉴的是把 **选中深度、实际执行深度、提交的 cache** 当三个独立观测量。已读的[固定 vLLM 入口](https://huggingface.co/rapid-mlx/Adaptive-Looped-Qwen4-35B-A3B/blob/9175c630a2eb2b78c59e54e668b29fe12a184fad/vllm_looped_qwen4_exp/modeling_looped_qwen4_exp.py#L1060) 在该路径仍执行两轮额外层再用 mask 选择，选中较浅表示不证明省下 GPU 工作；[独立 M4 Max 复现](https://artus.ai/2026/12/11/qwen4-addons-that-didnt-pay.html) Auto 在 75 题由 63 到 67，decode 80 到 55 tok/s，仅作方向交叉核验。把 Adaptive 的 1× cache 当一种新语义，不能当现有 Loop 的透明显存开关。

**重开门：** 只有出现一批独立、业务相关且 stock（包括 low+验收回退）持续卡住的难题，或者候选引擎能用执行计数和显存高水位证明真早退，才从同一生产任务、同一时间/显存预算的小盲测重新开始：以正确任务/分钟和截止内完成率比当前普通 Qwen4；记录所选与执行 pass 数、真实峰值和端到端，至少覆盖三种子、报告成对区间。质量专用路径可用更高单题延迟换显著的硬题完成率，但不拿平均得分的小波动换主会话退化。没有新的行为证据，仍按现有台账，不追加 128K–200K 固定深度跑分。

## 7. 可直接立项的顺序

| 切片 | 交付物 | 推进依据 |
|---|---|---|
| **先做：冻结生产基线** | 已上线回执＋现网元数据基线；补上 2,039/2,040 与 thinking 耗尽的客户端边界夹具。 | 不重复迁移，不先扩大生产配置。 |
| **紧接：保护主会话** | 带一个独立 4K 物理槽的 A→B→C→A 复现；B/C 先轮流跑，可验证的短任务顺手接入 low→xhigh 反事实与真实校验。 | 确实保护 A 后用 8K×2 跑实际任务；按真实 HTTP 峰值、尾延迟和任务长度决定是否升 16K/32K。 |
| **有独占窗口时：低成本换草稿** | 同 shape 的草稿 A/B，短工作负载有净收益才扩到长文，不更改 trunk 或再占一份草稿显存。 | 是否过 ≥3% 任务门由盲测决定。 |
| **收到瓶颈证据后：内核小段** | 未插桩实测与 trace 对齐的一页关键路径；只给一个小段原型预算。 | 用户端收益明确，再考虑模块级持久化。 |

**我的选择：把「保护主会话」列为下一项工程工作。** 先拿已上线 Qwen4 做对照，证明派完两个子任务还能接着复用主状态，再看独立 8K×2 能把哪些真实工作流做得更快。更快的内核和更深的循环，都应该等这两项把真实等待和质量缺口测清后再排。
