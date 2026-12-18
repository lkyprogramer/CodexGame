# GPT 方案 v1.3（Inference Routing × Dynamo × decodrs × Quasar × Infernix）核实与计划调整

v3.0.230，2026-12-07。方案原文：[Qwen4_LoopedQwen4_Inference_Routing_Foundation_Plan_20261207.md](https://github.com/lkyprogramer/CodexGame/blob/591d3fe9317c56fcebaa66945467e66a293fde04/docs/Qwen4_LoopedQwen4_Inference_Routing_Foundation_Plan_20261207.md)（`591d3fe`，3,895 行，来源 S77）。

## 0. 结论

- **用户目标（2026-12-07）**：单会话最长 200K 上下文的极致推理性能，并在同一口径下与 Inkling 已达到的成绩对比（各上下文段的 prefill / decode 速度，以及质量）。先把普通 Qwen4 做到极致，尽快完成服务层接入，打好地基；之后再做 Looped-Qwen4。
- **核实方法**：
  - 第 0–2、10、17–18、22 节由主代理通读，并对照台账与 fork 源码。
  - 外部来源由两个只读子代理按固定 SHA 逐文件核对，本机没有克隆仓库，也没有运行任何外部代码：
    - Dynamo v1.7.1 `c3420db`、NIXL v1.5.2 `e72c52c`、W01–W07；
    - decodrs `4606b83`、Quasar v0.17.0 `d48a36b`、Infernix `ec64030`。
- **准确性**：抽查约 60 条可落到源码或原文的论断，没有发现错引。三个外部引擎都是 Apache-2.0，移植时保留 NOTICE 与出处即可。
- **三处偏差**：
  - 0.4 / 10.6 节说"慢客户端会困住唯一的 GPU owner"，当前代码中不成立：输出通道无界，但 max_tokens 不超过剩余上下文，积压有上限。真正的服务缺口见下一节第 1 项。
  - 3.1 节把"专家分页"写成 W01 的原文方向；原文只在未来工作里放了一个链接。
  - 文档写于 v228，Q4-14d 当时 RUNNING；v3.0.229 已判 PASS。
- **对目标最重要、但文档漏掉的事实**：
  - 24 GB 上跑 Qwen4 的外部实测上限：decodrs 带 DFlash2 只给到 32K。
  - 同一引擎上 Qwen4 与 Inkling 的速度比例。
  - 长 prefill 期间的断连检测。
  - 公开 Loop adapter 的复测结果，见第 2 节。
- **计划调整（采纳，第 3 节）**：
  - 先完成"普通 Qwen4 里程碑"，依次是：Q4-15 服务薄适配 → XB-01 同口径对照 → Q4-17 200K 容量 → Q4-18 同会话增量复用，最后由 Q4-16 做总验收与交接。
  - Q4-15、Q4-16 沿用 12-04 接入方案（§11.13–11.14）的编号；Q4-17、Q4-18、XB-01 是本版新增。
  - LQ-R03 及后续 Loop 工作后移到这个里程碑之后。
  - Dynamo / NIXL / KVBM、NVMe 层、多会话调度、在线路由控制器不立项。

## 1. 文档核实

| 范围 | 结果 | 要点（证据） |
|---|---|---|
| Dynamo D01–D19 | 正确 | 缓存 credit 只降评分，booked prefill 照算（router-design L85）；收到取消信号不等于已停止；drain 时 `/health` 503、`/live` 200；bootstrap 与 prefill 完成分开跟踪（admission.rs L96-99） |
| NIXL 1.5.2 与 main | 正确 | release 对活动请求的语义不同（1.5.2 nixl.h L380-388；main L403-435 新增 `cancelXferReq`） |
| KVBM 退役 | 基本正确 | v1.7.0 起不再构建交付；v1.7.1 只是版本号对齐，这些 crate 是否仍对外发布未核实 |
| W02 vLLM NVMe 层 | 正确但有遗漏 | 漏了"128K 前缀命中约 0.4 s，未命中多约 7 s"，以及盘池最多只服务 16% 的 prompt token |
| W03 SGLang 专家分页 | 正确但有遗漏 | 漏了四点：原文限定无投机解码；decide/copy 在 GPU 上并被 Graph 捕获；有 PCIe 4.0 x8 的数据点；结果与原生逐位相同 |
| W04 / W05 / W06 | 正确 | Ada 一行在 TE 2.21.0 的支持表中 NVFP4 为 No |
| W07 vLLM APC | 正确但太浅 | 补充：GDN 状态只存在块网格上；请求结束时保留最近一个 decode 检查点；稀疏注意力的匹配单位须是压缩比的整数倍；ReplaySSM 不支持投机 |
| decodrs tail loop | 正确，而且更常触发 | `session.rs:294-382`：只要 EOS 早于 max_tokens 且上下文未满就会进入 tail，把旧 anchor 再喂一次并写进前缀缓存的 key。我方要有对应的回归用例 |
| decodrs 其余 | 正确 | 专家 slot 先发布后上传、上传失败不回滚（`paged_exp.rs:214-223`）；HTTP token 通道无界；forced-function 被当成 auto；decode 是 W4A8（int8 激活 + dp4a），不是 W4A16 |
| Quasar | 正确 | 显存低于 32 GB 时规划器判不可装；AOT 只编 12.0a / 12.1a；HC 的确定性开关写死为关 |
| Infernix | 正确 | 遇到非 CC 12.0 直接抛异常（`engine.cpp:63`）；Loop adapter 有 13 个 site，rank ≤ 32 |

## 2. 对目标影响最大的外部事实

除特别注明外，下面的数字都是作者报告，硬件与本机不同，只用来形成假设或作合理性锚点。

| 方向 | 事实 | 对本项目的含义 |
|---|---|---|
| 同引擎两模型比例 | decodrs 在同一张 3090 上单流 greedy，提示约 90 / 2K / 8.2K token：<br>• plain decode：Inkling 118.6 / 115.6 / 113.6，Qwen4 155.7 / 151.4 / 151.3 tok/s<br>• prefill：Inkling 1,259 / 2,050 / 1,892，Qwen4 2,025 / 3,121 / 2,948 tok/s | [推断] 同一引擎上，Qwen4 的 decode 应约为 Inkling 的 1.3 倍，prefill 约为 1.5 倍。<br>本机现状 [事实]：Qwen4 plain decode 约 8.9 ms / token（约 112 tok/s），DFlash2 在 l 提示上约 4.4 ms / token；P1 加 Q4-14e 后 prefill 约 2,000 tok/s（l 3.03 s，e3_12k 5.97 s）。<br>Inkling 在本机为 1K plain 150.5 tok/s，128K prefill 31.9 s（约 4,100 tok/s）。<br>两项都还有明显差距，prefill 差得最多 |
| 24 GB 容量 | • decodrs：权重 19.22 GiB（NVFP4 专家 + Q8_0 稠密，PLE 放主存），带 DFlash2 的上限是 32K<br>• Infernix：Dense8 19.5 GiB 对 BF16 21.7 GiB，PPL 4.7177 对 4.7195，plain decode 272 对 213 tok/s；INT8 KV 每 token 约 11 KB，PPL 4.7207 | 200K 只能靠以下几项组合：稠密 Q8（P1-Q8D）、FP8 KV 与 indexer、DFlash2 草稿 Q8（decodrs 量化后 287 MiB）、prefill scratch 封顶，再加完整峰值账。<br>v3.0.174 的规划表 [事实]，200K 时的余量：P1 −1,069 MiB，P2 FP8 KV +994 MiB，P2 NVFP4 KV +1,869 MiB；草稿的 753.7 MiB 和 F03 中 251.7 MiB 的差额都没有计入。<br>[推断] FP8 KV 加 DFlash2 的余量接近 0，必须实测 |
| 稠密 Q8 也是 decode 提速 | LM head 为 248,320 × 2,048，BF16 下 [推算] 每个 decode 步读 0.95 GiB；Q8 减半。Infernix 的 2-bit 粗筛 head：greedy 墙钟 −1.5% 到 −7.6%，token 不变 | P1-Q8D 同时服务容量和 decode 速度，收益要分开记账 |
| 专家分页 | decodrs 用 160 / 256 个 slot 时，decode 从 222.8 降到 122.1 tok/s；W03 的结果逐位不变，但未在投机解码下验证 | 只作为 C0 后备，不进入主路线。第一步只做离线的专家局部性统计（CPU） |
| prefill 注意力 | decodrs 的 two-part f16 QSA：16K 下注意力快 1.37–1.50 倍，32K 端到端 +14.9%（SM86） | 作为 C1 候选，在 Q4-17 之后的 prefill 热点里排期 |
| 前缀复用 | W02：128K 命中多约 0.4 s，未命中多约 7 s（MI355X）。[推算] 本机 200K 未命中约 2 分钟 | 单用户长会话的多轮请求必须做同会话增量复用（Q4-18）。它依赖服务层和完整状态边界 |
| 公开 Loop adapter | Infernix 复测 sliderforthewin：参考文本上 T = 2 / 3 的 NLL 反而 +0.10%；只在自生成答案上 T = 2 降 0.66%，发布者宣称的 −4.5% 没有复现；打分吞吐 9,193 → 5,551（T = 2）→ 3,956 tok/s（T = 3） | R03 的价值有疑问。R03 须包含同类复测；Loop 后移不损失进度 |

## 3. 调整后的顺序

| 顺序 | 工作 | 进入条件 | 退出条件 | GPU |
|---|---|---|---|---|
| 1 | Q4-14e 结案 | queue 2026-12-07a 运行中 | 严格检查判定 | 约 1 h |
| 2 | **Q4-15 Qwen4 服务薄适配**（第 4 节） | 无。代码在控制机编辑，构建与测试在 4090 的非计时窗口 | 协议 fixture、HTTP 与 CLI 的 token 逐个相同、取消与准入测试、T59 子集都通过 | E2E 约 0.5 h |
| 3 | **XB-01 同口径对照** | Q4-15 PASS | 同一 harness、同一 HTTP 接口下的对照表：<br>• Inkling 用现行主二进制，Qwen4 用当前默认二进制加 P1<br>• 档位 1K / 8K / 32K，plain 与 spec 各 ≥ 3 轮交替<br>• 指标：TTFT、prefill tok/s、每返回 token 的 decode 时间、峰值显存<br>• 质量：XM E1（已有）、E3，E4 tiny 首轮<br>• 64K–200K 列为"容量未达"，等 Q4-17 后补 | 约 2 h |
| 4 | **Q4-17 200K 容量里程碑** | F03 峰值账闭合（含草稿、P1 scratch、Q4-14e） | 带 DFlash2 的单会话在 32K / 64K / 128K / 200K 实测装得下，每项数值改动各过质量门（XM E1 分组与合并、长窗 124 KiB、E3）。分步：<br>• 稠密 Q8_0（含 LM head）<br>• FP8 KV 与 indexer<br>• 草稿 Q8_0<br>• prefill scratch 封顶 | 分步计 |
| 5 | XB-01 补齐 64K–200K | Q4-17 PASS | 完整分段对照表 | 约 2 h |
| 6 | **Q4-18 同会话增量复用** | Q4-15 PASS；状态完整边界（QSA、GDN、PLE、草稿） | 新请求的 token 是上一轮已提交 token 的延伸时，跳过已算的前缀，输出与重算逐位相同 | 有 |
| 7 | 余下的 Qwen4 热点 | 按新账本 | 每项单独合同：tmax 512 的 MoE、two-part f16 QSA、LM head 粗筛、decode Graph、动态 k、verify 记录直写 | 有 |
| 8 | Q4-16 总验收与交接 | 2–6 完成 | 能力表（上下文、草稿、精度档是否合格）、资产与回执、未解决项 | 复核 |
| 9 | Loop：LQ-R03 起 | 普通 Qwen4 里程碑完成 | 原合同，另加公开 adapter 的复测 | 有 |

理由：

- 服务层几乎都是 CPU 工作，可以与 GPU 队列并行，而且是同口径对照的前提。
- 200K 是硬门槛：容量不解决，长上下文的性能与对比数据就产生不了。
- 前缀复用对单用户长会话收益最大，但依赖前两项。

## 4. Q4-15 第一版范围

采纳两个子代理的结论，并按本项目实际收紧：

- **Backend**：引擎线程驱动一个 `Backend`，Inkling 的 Session 与 Qwen4 的会话各实现一份，原有 Inkling 路径行为不变。
- **Qwen4 协议适配**：
  - 按发布包的 `encoding_qwen4.py` 分段编码：控制串作为脚手架段，数据段不识别控制 token，防止注入。
  - 推理段与正文段由 `</think>` 分开；工具调用解析 XML 形式，参数按工具的 JSON schema 定型，与发布包的 `qwen4_detector.py` 一致。
  - 只收文本：图像、视频、音频直接返回 400；不支持的 reasoning_effort 返回 400。
- **执行**：
  - greedy 加 DFlash2（与 qwen4-spec 相同的轮次）；temperature > 0 时走 plain 主机采样，不开草稿。
  - prefill 在每个 tmax launch 前检查取消。
  - 停止后不再进入任何 tail（对应 decodrs 的问题）。
- **准入**：
  - 容量在启动时一次性分配；请求的提示、输出与投机余量必须放得下，否则返回 400，不会中途 OOM。
  - 连接数有上限；`/health` 区分是否可接新请求。
- **回执**：请求日志记录 prefill 时长与 token 数、decode 轮数、接受数、每返回 token 的时间。
- **不在第一版**：输出背压 credit（积压已由 max_tokens 封顶）、SIGTERM drain、多会话、前缀复用（Q4-18）、投机下的随机采样。

## 5. 不立项或后置

| 内容 | 理由 |
|---|---|
| Dynamo runtime、etcd / NATS / ZMQ、Planner、KVBM、NIXL | 单卡单会话用不到；KVBM 已停止交付；单卡没有对端 |
| 事件回放、lease、异步 TransferTicket | 等出现异步消费者再做 |
| NVMe 层 | W02 的条件与本机不符；QSA KV 不是 MLA 压缩格式，盘带宽需求更高 |
| 专家分页设为默认 | 只作 C0 后备 |
| 在线 GMSR / DLB 控制器、跨 T 自动路由 | 只保留"固定配置 + 离线成本表 + shadow 记录" |
| Quasar 的 SM120 kernel、PDL、FP4 张量核，以及整套 SGLang | 硬件不符 |
| 把 decodrs 的 int8 激活 GEMV 记为 C0 | 改了算术，要走 C1 / C2 合同 |

## 6. 待用户决定（附推荐）

- **是否允许在 4090 的隔离 venv 里运行模型发布包自带的参考编码器**（`encoding_qwen4.py` 加 `tiktoken`，无网络），用来生成 Q4-15 的逐 token 协议 fixture。
  - **推荐：允许。** 文件来自模型发布方，已通读，是纯 Python；它是 token 级协议的唯一权威实现。
  - 不允许时的替代：用 jinja2 沙箱渲染兼容模板，加 HF tokenizers 作 fixture。模板注释写明，消息中含控制串样文本时，这种方式与编码器不一致，fixture 只能覆盖不含这类文本的情形。
- **loop_math**（此前待定）：推荐不变，仍为允许。

## 7. 证据等级

- [事实]：在固定 SHA 源码或原文中看到。
- [作者]：外部作者报告的测量。
- [推断] / [推算]：本 Lab 的估计。
- 本文没有新的 4090 测量；本机现状数字来自 v3.0.227–v3.0.229 的正式回执与冒烟。

## 8. GPT 第二轮反馈的评估（v3.0.231）

用户转来 GPT 对 v3.0.230 的第二轮反馈：赞成"普通 Qwen4 的 200K 极限性能"作为唯一核心里程碑，并建议补四项。下面先核对它引用的事实，再说明采纳了什么、做了哪些修改。

**事实核对**（均为台账中的原文）：

| 论断 | 结果 | 依据 |
|---|---|---|
| 124 KiB 长窗远不到 200K token | 正确 | Q4-10 卡：en 36,690–55,338 token，zh 44,770–48,497 token |
| Inkling 200K 指 204,800 个输入 token | 正确 | T53 与 K18 的合同都按 204,800 计，输出与投机余量另计 |
| Inkling T53：130,944（KV8）plain 99.8，204,800 plain 84.5，DFlash2 181.4 tok/s | 正确，但不是最新 | K18 之后 200K DFlash2 为 192.5 tok/s。XB-01 会用现行主二进制当场重测，不引用历史数字 |
| Qwen4 现状：plain 约 112 tok/s，l 提示 DFlash2 约 226 tok/s，P1 prefill 约 1,700–2,000 tok/s | 正确 | v3.0.226–229 的回执与 Q4-14e 冒烟 |

**采纳**：

1. **Q4-17 提前**：加第 0 步，在 CPU 上做 F03 峰值账闭合，以及稠密 Q8_0、FP8 KV / indexer 的实现与离线误差估算，与 Q4-15 并行；GPU 步骤仍串行。
2. **XB-01 改为贯穿全程的基线**：分两套矩阵。
   - 相同 token 长度：比引擎与模型结构的效率。
   - 相同文本：两个 tokenizer 的 token 数不同，所以比 bytes/s、端到端时间和正确完成任务所需时间。
   - 每个里程碑后重跑，形成演进曲线。
   - 档位沿用 Inkling 历史合同的长度定义。
3. **真正的 200K 质量门**：多位置 needle、多跳检索、QSA 选块 recall、按长度分档的 NLL。没有高精度参照的档位标为证据不足，不拿投机自洽当质量证据。
4. **Q4-16 加性能收敛条件**：
   - 阶段占比对照 roofline；
   - 估计收益 ≥ 3% 的候选都已实测结案；
   - 剩余方向估计都低于 3%，或写明做不了的原因；
   - 3% 暂定，XB-01 第 1 轮后冻结。
5. **Q4-18 分两种参照**：P0 严格路径要求逐位相同；P1 性能路径的增量结果与冷重算本来不会逐位相同，按 KL / NLL 与 token 一致率定门。这一点原计划写成"与重算逐位相同"，对 P1 不成立，已改正。
6. **M4 方向清单**：MoE tmax 扫描、稠密 f16 / W8A16 mma、QSA 各子阶段、decode 的 Graph 与融合、DFlash2 按 T55 方法重新拟合（不沿用 Inkling 的系数）、GDN chunked。

**修改后采纳**：

- **分档速度目标**（如短上下文 plain 150 / 180 / 200+ tok/s）只作参照，不作硬门。数值在 XB-01 第 1 轮和 roofline 之后冻结，与 GPT 自己的说明一致。
- **用 CPU 参照证明 200K 质量**：35B MoE 在主机上跑 20 万 token 的参照前向要以天计，[推算] 不可行。所以 204,800 档只做任务级对照，并标为证据不足；精度对照在稠密 Q8 之后放在 128K 以内做，那里 f16 KV 参照装得下。

**本 Lab 补充的发现**：prefill 现在每个 tmax 块都计算一次 final mixer 与 LM head（`prefill_chunks` 对每块都取 nl = 1）。204,800 时约 1,600 次，[推算] 多花 1–2 s。中间块可以跳过，输出逐位不变（C0），列入 M4。

**仍待用户决定**：是否允许运行发布包的参考编码器（§6）。GPT 也建议允许，但这仍需用户本人确认。Q4-15 的 G1 先用发布包模板做版式与控制 token 的检查，逐 id 对照等用户决定后再做。

## 9. GPT 第三轮巡检的评估（v3.0.235）

GPT 对 bfe4384（v3.0.233）做了巡检，提出三点，并建议 Q4-17 先做不带草稿的 204,800。逐条核对如下。

**事实核对**：

| 论断 | 结果 | 依据 |
|---|---|---|
| Q4-15 的 G1–G7 回执还没公布 | 已过时 | queue 2026-12-07d 判 PASS，回执随 v3.0.234（a5e7533）发布 |
| 14d 的 P1 不保证逐 token 相同；a2 切到 P1 后 DFlash2 验证轮数 43 → 46，prefill 加 decode 约 +6% | 数字正确 | 14d STATUS：P0 43 轮 194 token，P1 46 轮 192 token。按 q14d.json 的分项中位数算，843 → 894 ms（+6.0%），与 GPT 的 839 → 890 只差取整口径 |
| 四项杠杆做齐、带草稿时，206,848 只剩 517.5 MiB；FP8 K/V 每 token 每头一个 f32 scale 要 31.6 MiB | 正确，本 Lab 的投影账漏了 scale | `q4_17_budget.py` 的 `fp8_qsa_kv` 注明 "scales not counted"。每 token 有 10 层 × 2 头 × K/V = 40 行，每行一个 f32 scale，即 160 B；206,848 × 160 B = 31.6 MiB |

**对第 2 点的判断：不按长度切 P1。**

- 每轮耗时在 P0 与 P1 下几乎相同：a1 18.75 / 18.78 ms，a2 18.63 / 18.50，a3 18.43 / 18.68，l 19.94 / 20.05。a2 的 +6% 全部来自多出的 3 轮。
- 轮数变化来自轨迹：P1 改变了 prefill 的数值，greedy 轨迹和草稿特征随之变化，接受长度也跟着变。其余提示的方向相反：a1 0 轮，a3 −1，l −1，e3_8k −2，e3_12k −3。
- 按分项估算的端到端：a1 −2.0%，a2 +6.0%，a3 −1.6%，l −42%。三个短提示合计 +0.8%。prefill 在每个提示上都更快（1.08–1.35 倍）。
- 结论：现有数据不支持"P1 系统性拖慢短请求"。但只有 3 个短提示，不能排除。XB-01 第 1 轮在 1K 与 8K 档加一组 P0 spec 对照，并预先登记规则：按配对 bootstrap，只有 P1 的端到端更慢且 95% 区间不含 0，才对短请求改用 P0。

**对第 3 点：采纳并重算**（[budget_v235.json](../../tools/q4/results/q4_17_budget_20261207/budget_v235.json)，单测 6 / 6）。FP8 K/V 和 FP8 block keys 都计入每行一个 f32 scale；block keys 的 scale 按 indexer 维 ≥ 128 取上限 10 B/token。206,848 处的余量 [推算]：

| 杠杆 | 带 DFlash2 | 不带草稿 |
|---|---|---|
| FP8 K/V + 稠密 Q8 | 44.9 MiB | **928.9 MiB** |
| + FP8 block keys | 232.3 | 1,116.3 |
| + 权重 arena | 484.0（低于 512） | 1,368.0 |
| + 草稿 Q8 | 842.1 | 1,368.0 |

- 带草稿时，四项不够，必须再做草稿 Q8；留 512 MiB 余量的最大容量是 238,351。
- 不带草稿时，只需要已经写好的两项（Q4-17a 稠密 Q8、Q4-17b FP8 K/V）。留 512 MiB 余量的最大容量是 243,469。
- scale 继续按 Inkling KV8 的做法，每 (位置, kv 头) 一个 f32。改成 f16 能省 15.8 MiB，但改动了已验证的数值方案，不划算。

**采纳 GPT 的顺序建议，M2 拆成两步**：

- **M2a**：不带草稿的 204,800，只用 Q4-17a 与 Q4-17b。门：真正 204,800 个输入 token、零截断（提交位置等于输入长度）、输出正确（Q4-17 的长上下文质量门），并实测余量。之后跑 XB-01 第 2 轮：plain 全部档位与 Inkling 对照（相同 token 数与相同文本两套）；spec 测到容量允许的档位（FP8 K/V 加稠密 Q8 时约 165K，所以 128K 可以测，160K 不一定装得下）。
- **M2b**：带 DFlash2 的 204,800。需要 FP8 block keys、权重 arena 和草稿 Q8，设独立的容量门，实测账本过线后才跑。之后补测 XB-01 中 204,800 的 spec 档。
- 理由：M2a 不用等草稿也装进 24 GB，就能先拿到 200K 的速度与质量对照；Inkling 在 200K 也有 plain 成绩，plain 对 plain 的比较是成立的。
