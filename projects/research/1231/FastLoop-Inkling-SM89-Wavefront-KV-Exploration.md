# FastLoop × Inkling-2-Mini：RTX 4090 混深度流水线与近窗 KV 后续探索方案

> 版本：2026-12-31（北京时间）独立研究方案  
> 范围：原生 Inkling-2-Mini R3、单 RTX 4090 SM89 24 GB、自研 Rust/CUDA 推理引擎。  
> 依据：此前两个 Astra 6.2 Max 专项审计（论文/上游源码、引擎/历史台账），本次再核实两仓分支头。  
> 状态：设计与探索计划，未实现、未跑 GPU、未改变生产或现有实验台账。  
> 实施约束：由后续执行者按门控逐包完成，每包独立回执、可停止、可回滚；当前 QX3 和 Thinkingless 真实任务不插队。

**核心结论：FastLoop 最值得借鉴的是跨 token 混循环深度的对角解码，以及 R=4096 固定距离逐循环 KV 保留。两条线独立：前者探索速度，后者探索容量。两条都必须维持原生 R3；不能把 Dory 的 2.2 倍性能套到 Inkling，不能重开已经失败的少遍预填。**

## 1. 决策摘要

| 方向 | 相对已有工作的真实增量 | 建议 |
|---|---|---|
| FL-W：固定距离 4096 窗口 | R4-B 已设计但未运行。论文 Appendix N 首次给本次审计提供原版 Inkling 的窗口质量正证据 | P0：补到旧 R4-B 合同；CPU 因果 oracle 先行，容量触发才做 GPU |
| FL-P：混深度对角流水线 | T32/T34 估算串行浅遍起草→批量补算，未测同一物理层跨深度批量执行 | P0：旧轨迹与成本模型；P1：W=2/3 原型，R3 全 KV、全深预填 |
| FL-J：两线组合 | 需要验证最近状态可读终遍 donor、完整回滚与 prefix checkpoint 语义 | P2：只有各自独立验收通过才考虑，不乘法叠加收益 |

### 1.1 固定版本与现场

| 对象 | 已复核身份 |
|---|---|
| 论文 | [FastLoop arXiv:2612.43564v1](https://arxiv.org/html/2612.43564v1)，Berghaus 等，2026-12-27 |
| 官方代码 | [David-Berghaus/fastloop@57fcb50b784a12e84206bce385aa783e386d9af9](https://github.com/David-Berghaus/fastloop/tree/57fcb50b784a12e84206bce385aa783e386d9af9)，Apache-2.0；论文发布许可与代码许可证分开 |
| 本地引擎 | [inkling-4090-engine@92f063c3bfd64de4d0ec0cfb8399351e79082cea](https://github.com/lkyprogramer/inkling-4090-engine/tree/92f063c3bfd64de4d0ec0cfb8399351e79082cea) |
| 实验台账 | [CodexGame 4090-report v3.0.552@8fba6c8cf5f1aebd3c4a43eea099606e0edb0388](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/CHANGELOG.md#L3-L30) |
| 硬件 | RTX 4090 24GB Ada SM89，Xeon Silver 4216，约 62.5 GiB 可用 RAM，PCIe Gen3×16，历史 pinned H2D 吞吐约 8.1 GB/s；实测 GPU 带宽约 946 GB/s |
| A1 | Inkling-2-Mini 固定 R3，实际模型文件和张量类型按实验身份校验；不能用 GGUF 文件名替代实际加载类型 |
| A4 | TML-d24-varloop-research，独立研究 checkpoint，A4 结果不得外推 A1 |
| 当前进展 | v547 前缀复用验收通过；v548 专家 IR0/IR1 已关闭；v551 M4c 服务侧通过、整题 8/12 未达 10/12 门，生产未更新；v552 QX2-K 两候选过质量探索门，QX3 正进行；Thinkingless 四遍真实任务排其后 |
| 用户目标 | 在 24GB 预算内改善真实任务每成功秒数、质量与两个子代理的交互；保护现有 Qwen4 服务与计划，不另建 Qwen4 提速支线 |

文中“实测”指论文或用户既有回执；“推算”指公式结果，不是真实 GPU 结果；“待验”表示新设计未执行。新建议阈值全部需在运行前冻结，不能把它们写成现有台账已经承诺的门。

## 2. FastLoop 技术与证据

### 2.1 对角流水线：跨 token 重用物理层权重

传统顺序执行：

    t   : 前导 E → R1 → R2 → R3 → coda D → 下一个 token
    t+1 : 前导 E → R1 → R2 → R3 → coda D → 下一个 token

理想无失配的跨 token 调度（只画核心，不省略 E、D 的实际成本）：

| 波次 | 老 token | 次老 token | 最新 token | 是否能正式输出 |
|---|---|---|---|---|
| 1 | t,R1 | — | — | 否 |
| 2 | t,R2 | t+1,R1 | — | 否 |
| 3 | t,R3 | t+1,R2 | t+2,R1 | 是，最老行全深度预测 |
| 4 | t+1,R3 | t+2,R2 | t+3,R1 | 是 |
| 5 | t+2,R3 | t+3,R2 | t+4,R1 | 是 |

同一物理核心层可对不同绝对位置、不同 pass 的在途行进行小批矩阵计算，把一次 HBM 权重读服务多个行。浅层输出是提案，只有最老 token 完成最终遍才可确认后继。如果某一位置预测变化，最早不一致的后缀全部失效，从新 token 的 P0/R1 重新开始。即使后代 token ID 碰巧相同，也不能保留依赖旧前缀的隐藏态、历史或 conv。

WaveFront 与 LoopSpec 已有重叠循环，FastLoop 的增量是每遍校验、固定窗口/不同预填深度、固定随机场及其形式化精确性契约。不是首次发明跨 token 管线，不是 early exit，也不是为每个 pass 开一条独立 CUDA stream 重复读权重。保留 R3 全计算语义才有机会解决此前固定模型少遍质量下降的问题。

[论文 §3](https://arxiv.org/html/2612.43564v1#S3)；[官方调度器 core.py](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/core.py#L463-L518)。

### 2.2 三项改造的消融，而不是一个神奇加速比

论文 Table 2/4，Dory1.0-4B，A100 80GB，BF16，B=1，512 个输出 token：

| 配置 | 1K tok/s | 32K tok/s | 128K tok/s | 128K TTFT | 128K 峰值 GB |
|---|---:|---:|---:|---:|---:|
| R4 串行，完整逐遍 KV | 51 | 45 | 33 | 42.3s | 24.6 |
| 仅对角并行，完整 KV | 116 | 96 | 76 | 42.3s | 24.6 |
| + R=64 逐遍窗口 | 117 | 99 | 78 | 42.2s | 13.6 |
| + 一遍文档预填 | 117 | 98 | 76 | 16.0s | 13.6 |
| 默认 FastLoop R=4096 | 112 | 95 | 75 | 16.1s | 14.1 |

真正的 decode 改善源自对角调度；窗口主要省容量；浅 prefill 改善 TTFT。三者不应相乘。Dory RTX 3090 24GB、64K 串行→FastLoop 21.8→48.0 tok/s；峰值 25.2→12.9 十进制 GB。不能把这个 2.2× 乘到用户的 DFlash2，也不能把 GB 与 GiB 混用。

作者 Dory 在 SWE-bench Verified 500 题，269/500→262/500，差 −1.4pp [−4.8,+2.0]，平均秒/题 1418→748，但生成 token 增约17%。银行工具 194 试验 11.9%→10.8%，1536→877 秒、输出 token 增约31%。这些是实际任务上的有希望证据，但没有证明质量零损、统计等效或多用户提升。论文并未给出原生 Inkling wavefront 或 RTX4090 SM89 的速度实测。

[论文 §4 / Tables 2–5](https://arxiv.org/html/2612.43564v1#S4)，[Appendix K](https://arxiv.org/html/2612.43564v1#A11)。

### 2.3 源码证据链与可借鉴部分

| 上游固定文件 | 技术与边界 |
|---|---|
| [registry.py L21–34](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/models/registry.py#L21-L34) | Dory/Ouro/Huginn 注册；无 Inkling adapter |
| [core.py L363–379](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/core.py#L363-L379) | 对在途行执行 E+F+D；不能将 coda/head 成本算为零 |
| [core.py L429–434](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/core.py#L429-L434) | 每波次一次 host 同步，并非 GPU 自主调度或多用户共享 |
| [core.py L463–518](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/core.py#L463-L518) | 维持在途宽度、首个失配重启、丢后续、提交正式输出 |
| [core.py L76–104](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/core.py#L76-L104) / [L155–236](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/core.py#L155-L236) | 实际环含对齐、guard 和 dummy stride；近端、远端分两个读取范围 |
| [kernels.py L295–337](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/backends/cuda/kernels.py#L295-L337) | split-K 双范围读；本地须保留已有相对位置偏置和 FP8 scale |
| [sampling.py L14–49](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/src/fastloop/sampling.py#L14-L49) | 固定 seed/绝对 token 位置/vocab ID 的 Gumbel 场，各深度各自 top-p |
| [lean/README.md L42–112](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/lean/README.md#L42-L112) | 精确性只在固定 prefill、同 cache rule、因果/确定性算子、同随机场下成立 |
| [llama.cpp port README L44–53](https://github.com/David-Berghaus/fastloop/blob/57fcb50b784a12e84206bce385aa783e386d9af9/ports/llama.cpp/README.md#L44-L53) | Dory 补丁注明跨 chunk 深预填的先前块 cache entries 可能不同；不要以名字 full-depth 代替实际身份校验 |

官方版本只有两提交，未见 Appendix N 的完整可执行 Inkling native adapter、原始测试数据和复现 harness。Apache-2.0 代码可遵守许可证/声明等条件复用；移植涉及依赖时再逐项核查。推荐独立移植方法、契约和小规模 oracle，不引入整套 Python/Triton/MLX。

作者数学证明不是低精度逐位证书：Dory FP32 含环覆盖的 2×10240 token 对拍相同；全深预填、完整 KV 下 BF16 的 110 个配对长回答无一全文相同。不要把“不同的长回答”误写为每个 token 都不同。严格的本地路径对拍仍必需。

## 3. 最关键的 Inkling 直接证据

### 3.1 Appendix N：固定窗口成立的先验与否定项

作者使用 HF BF16 三遍、chunk≤1024、禁用显式 reasoning、短 greedy 或选项概率，SWA 及每遍短卷积状态独立；正窗口只改变 global attention 的历史读取。对同物理层，距离严格小于 R 的 token 读同遍 KV，较远读第三遍 KV；当前 token 始终读自身所在遍。位置标记检查器每配置检查 14,166 次读取。测试为 MultiHop、RULER 风格（8K/32K）、LongBench-v2，不是 200K 或真实 Agent 工具链。

| 方法 | A4 varloop | A1 Inkling Mini |
|---|---:|---:|
| R4096 综合任务差（pp） | +0.6 [−0.7,+1.8]，840对 | +3.3 [+1.0,+5.6]，560对 |
| R1024 诊断窗综合差（pp） | +0.3 [−1.1,+1.7] | +3.7 [+1.3,+6.1] |
| 32K PG19 NLL 差 | +.001 [−.001,+.003] | +.008 [+.003,+.014] |
| 32K retained cache | 1.25→0.78 GB | 1.25→0.78 GB |
| 一遍文档预填，问题/回答三遍 | −3.9pp [−5.6,−2.2]，840对 | −16.1pp [−20.7,−11.8]，206对 |
| 单遍对终遍 teacher-forced greedy 一致 | .88–.94 | .61–.80 |

作者预先规定两 checkpoint R4096 pooled CI 下界 >−2pp，均过门，但某些任务变差：A4 R4096 的 32K variable tracking −8pp [−15,−0.7]；A1 R1024 的 LongBench-v2 −7.5pp [−17.5,0]。因此不推荐直接用 R1024，也不能把 R4096 的综合分当作所有任务非劣。0.47 GB 是保留存储量降低，参考实现实际峰值没有下降。

单遍文档预填 A1 length-cap hit 18%→47%，参考实现的峰值约增1.6 GiB。与已有 R17 降深负结果相符，不重开。本文的 FL-W 一定完整三遍计算，只改变历史读取及物理存储；FL-P 的第一阶段甚至不改变缓存策略。

[Appendix N Table 20](https://arxiv.org/html/2612.43564v1#A14) · [PDF](https://arxiv.org/pdf/2612.43564#page=24)。

## 4. 本地结构、台账去重和技术障碍

### 4.1 原生 Inkling 的状态复杂性

[架构 spec](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/docs/design/spec/06-model-inkling2-mini.md#L10-L52)；[visits.rs L37–59](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/visits.rs#L37-L59)。

24 个物理层，hidden=2304，前导 0..5 一次、核心 6..17 三遍、coda 18..23 一次，共48 visit：8 global、40 SWA。全局层物理 ID 5/11/17/23；11/17 各有三遍，不能让共享权重变成共享逻辑缓存。每遍从该 token 自己的 prelude 出发，后两遍读取同 token 上一遍 bank/out 的跨遍消息，第一遍无 controller。每遍 short-conv 的 K/V/attn-out/FFN-out 四路历史独立，最近三行原输入必须可定位并恢复。

无 RoPE，24Q/8KV、D128，learned relative bias、sink、全局长度缩放依赖绝对位置；SWA window1024。不能直接将 Dory 注意力内核换进来。

源代码 [forward L1779–1835](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L1779-L1835) 表明当前一行或多行 forward 按同一 pass/slot/loop_i 执行；已有浅出口诊断会另跑六层 coda 与 head 并保存恢复状态。对角 W=3 不等于现有普通 ntok=3 verify：每行拥有不同 pass、prelude、bank、cache 和 conv，需要逐行身份和分批调度。浅 coda 使用的前驱上下文可以是近似的（提案任意），但正式 R3 coda 必须只读正确的已提交历史。两种状态不可混为一个数组。

[spec graph 与 accept/conv_commit L1388–1415](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L1388-L1415) 是同步的同深度整批验证、接受连续前缀、回写 conv 和 draft；不是任意深度后代失效的事务。T45 已有一行和多行 verify 数值一致契约，继续以它作为精确性基础。

### 4.2 已有实验：避免重复探索

| 旧工作 | 事实与决议 | 新方案的处理 |
|---|---|---|
| [T32](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/t32/results/report.txt#L14-L26) | A1 40序列、9256步 R1/R2 greedy 对 R3 一致 .7058/.7638；A4 .9016/.9353。浅核心精确前缀检查360条0不同 | 直接复用已有回执、原始轨迹可得性；原始逐步 JSONL 未随仓库归档，缺失再限量补采 |
| [T34/T32 成本](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md#L283-L283) | A4 先串行浅遍起草、后补剩余遍，短 prompt 预测180 tok/s vs DSpark200.2，NO_BENEFIT；A1 先验更弱 | 不重开旧实现。不把旧成本模型当对角混深度合批的真实测量 |
| [T58](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md#L381-L381) | LoopCD-Hidden FAIL，token early exit HOLD；A1 .7043/.7591 左右浅出口一致 | 不把早退、训练控制器或外推当作本方案 |
| [T45](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md#L294-L294) | 一行 decode=多行 verify，48 slot 第0行逐位一致，草稿与 plain greedy 等价 | 回归必须保留；新增 mixed-depth 逐行等价 |
| [R17 v156](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md#L382-L382) | A1 二遍预填后复制 KV/conv 至三遍，8K/32K/130944 KL .0280/.0621/.0636，全部失败；A4 过门 | 不再试少遍 prefill |
| [R4-B](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md#L72-L72) / [设计](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/research/20261130/loop.md#L129-L146) | 固定 W={1,8,16}，NOT_RUN；先 A4；prompt 原生、decode 共享；容量线 | 并入 R4096，分离 decode-only 与归档全文两种策略。不重复项目 |
| [C32 整题](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/q4/results/c32_whole_question_20261228/README.md) | R2+C32 7/48 对 R3 48/48，关闭 | 不换权重或减深 |
| [IR0/IR1](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md#L9-L25) | 多行专家 1–5% kernel，整轮<3%；并排布局比值1.000；同权重复重放11%假快为 L2 偏差 | 不重开原 kernel/layout，只测真实不同 pass 路由交集、权重地址轮换 |
| [v547 prefix](https://github.com/lkyprogramer/CodexGame/blob/8c3427276d2c8a101f7173f63d407ce16b1eeb61/ledger/tools/q4/results/inkling_prefix_20261230/README.md) | GPU5/5，后11轮 TTFT 9.72→.97s，回答不变，GPU +4MiB，多个点来自同一历史 | 新 global ring 会改变只追加假设，必须重新验旧点和多独立会话 |
| LastKV / LEND / DFly2.1 | 其他已归档研究：训练 donor reader 或目标头组给草稿，目标 KV 按各自算法变更 | FL-W 不训练，读同物理层末遍；FL-P 不改变 target KV。不混合权重或草稿训练 |
| [v552 当前顺序](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/CHANGELOG.md#L3-L18) | QX3 进行、Thinkingless 四遍任务随后 | 只读与 CPU 准备先做，GPU 不排在已有计划之前 |

还有一个特别重要的历史信号：A1 长代码 R1=.8973、R2=.8101。浅层猜测并不单调收敛，每遍校验可能触发没有必要的替换。边际一致率不能反推出实际 wave 提交率，因为 R1/R2 均错误时仍可能猜不同 ID；教师强制诊断 coda 读的是正确历史，而对角时浅 coda 可能读混深度在途历史。必须用实际自由生成及固定因果对照，不能据 .76 推断 76% 接受率、速度或必然提升。


## 5. FL-W：4096 窗口与实际释放全局 KV 的架构设计

### 5.1 精确定义语义，禁止按 chunk 改变模型

记 p 为 0-based core pass，R=4096（含 query 的窗口宽度），u 为历史绝对位置，t 为当前 query。分别定义两种 target：

- A（当前 A1 完整逐遍）：所有 u≤t，读取同物理层同 p 的有效 KV。
- B(R)（窗口化逐遍 KV）：对 11/17 两个核心 global 物理层，若 t−u<R，读取同 p；若 t−u≥R，读取同物理层末遍 p=2 的历史。u=t 总是当前自己所在遍；不读未来或其他层 donor；SWA、前导/末端 global、所有短卷积、所有跨遍消息一律不共享。

B 的末遍读自身同遍历史。R1/R2 的远端才共享。在精确数学中，B 的顺序运行和 B 自己的批次执行应相等，但 B 和 A 的输出可以不同，质量要通过独立评估。论文的 R=4096 条件是距离严格小于 4096，不能把阈值写成 ≤4096（off-by-one）。

需明确两个 B 的不同实验身份：

| 配置 | 读历史的语义 | 物理容量含义 |
|---|---|---|
| B-D（旧 R4-B 先导） | 原生 full-depth/full-KV prefill，decode 位置按固定窗切换；保留原生 prompt 早遍行或在独立阶段归档 | 只压已新增历史不等于释放整个 prompt。初阶段不声称有 1.58 GiB |
| B-F（候选全历史窗） | 完整 R3 prefill 的每个 query 也遵循 B(R)，已提交旧行按末遍 donor 归档 | 真正缩短早遍 global KV 分配并保持最终 donor；才有全容量节省 |

另可做 B-C（诊断用）：以 A 完整 prefill 生成全部 KV，冻结最后位置，丢弃早遍远端副本，之后按照 B decode；这是“原生文档 prefill 后压读”的不同语义与基线，不等同 B-F。转换期间峰值通常不降，B-C 的节省只会在转换后生效。禁止把 B-C 的质量和 B-F 的 prefill 峰值拼成一个结果。

### 5.2 Chunk 与未来 donor 的因果问题

以 2048 token chunk、R4096 为候选：每次处理 chunk 后完成所有三遍，然后归档其末遍行。当同一 chunk 内某行做 R1 时前面同 chunk 的 token 可能尚未完成 R3。只要 chunk size C_chunk≤R，chunk 内最远距离 C_chunk−1<R，全部只能读同遍的因果历史；跨 chunk 的远端 donor 在此前完整结束才能可读。若将来做大于 R 的 chunk，必须拆分或改变执行次序，禁止在缺末遍时悄悄退化为近端读。这会使策略依赖 microbatch 大小，不能通过 exact gate。

定义 valid span = [earliest_query−R+1, last_write]，同遍环按该最大绝对跨度、对齐和在途保护分配，而不是恰好 4096 行。现有 SWA 路径处理「先写全批、再读第一行」会分配 window+max(tmax,QITEM_ROWS) 并向64对齐，见 [inkling.rs L157–185](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L157-L185)。global near ring 可沿用类似保护思路，不改变既有 SWA 闭环。

测试 R−1 / R / R+1、第一块、最后块、环 wrap、chunk1/8/64/1024/2048/4096/4097（最后一个必须拆分或拒绝）；所有 query 读取集合、真实 absolute_pos、pass、slot 身份要与逐 token CPU oracle 一致。因果检查包括 t<R、文档末端、首个生成、被取消的 batch、verify≥最大跨度、连续失配，然后回到旧 prefix checkpoint。窗口大小写入 cache identity，改变 R 或 policy 禁止复用旧缓存。

### 5.3 200K 显存预算的严格计算

本地原生 FP8 global KV 不是仅 2 KiB/token/slot。见 [kv_cache_len](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/kernels/src/inkling.rs#L207-L214)：单 K 或 V 行有 8×128 E4M3 bytes + 8×FP32 scale =1056B。K+V=2112B/行。F16 每行 K+V=4096B。FP8 只用于 global，所有 SWA 仍为 f16；conv/模型权重/草稿不减少。

8 global slots → 4 full slots（5、11R3、17R3、23）+4 early near rings（11R1/R2、17R1/R2）。令 C 为实际可存储位置数，R=4096，不考虑额外 guard、页对齐、临时重叠时：

    saved_bytes = 4 × max(0, C−R) × row_bytes
    full_global_bytes = 8 × C × row_bytes
    retained_global_bytes = 4 × C × row_bytes + 4 × min(C,R) × row_bytes

| C（实际预算示例） | 行格式 | 完整 global MiB | 窗口 global MiB | 理论省 MiB | 备注 |
|---:|---|---:|---:|---:|---|
| 32768 | F16/BF16 | 1024 | 576 | 448 | 0.4375GiB=0.4698 十进制GB；与 Appendix N 的 0.47GB 差值口径相符 |
| 32768 | FP8+scale | 528 | 297 | 231 | 强制 FP8 诊断，实际默认格式需记录 |
| 130944 | FP8+scale | 2109.94 | 1087.97 | 1021.97 | 约 1.0GiB gross |
| 204800 | FP8+scale | 3300 | 1683 | 1617 | 约1.5791GiB gross |
| 204800 | F16（纯理论） | 6400 | 3264 | 3136 | 不对应本机通常200K的实际格式 |

如果 near ring 为 R+2048=6144 的物理行数，额外开销 4×2048×2112 /2^20=16.5MiB；实际还可能需要 graph scratch、拒稿 overlay、KV 重排 staging、allocator padding。只在保留 full donor 的同时真正缩短四个 early buffer 后，才计实际释放。以 C=204800 为例，理论净约1600.5MiB 减去其余开销。C 应以实际分配 capacity 计算，而非当前已用 token；若预留 output 或 max_context_kv8=205824，则使用现场真实 C。

显存评估需分三张表：模型常驻/共享分配；每个 session 的 target/draft KV、conv/状态、快照等；按请求瞬态 workspace、graph、preload 和峰值。不能将释放 1.58GiB 自动说成可容纳另外一条 200K 会话。多个完全独立会话如果各自真实分配类似容量，才可以合计；共享前缀只计同一物理 allocation 一次。用户没有强制保留 4GB，仍以确切的现场可用显存、当前 kernel 工作集与真实准入避免 OOM/重算为准。不得拿 Qwen4 的 KV 布局或 QX3 2.2GiB 专家换权预算直接抵扣 Inkling 的资源。

### 5.4 旧 prefix checkpoint 是关键隐藏成本

现有 [prefix.rs L3–12,22–46](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling/prefix.rs#L3-L46) 仅把短卷积、SWA ring、草稿 ring 备份到 pinned host，每个保存点对齐 tmax，全局 KV 只追加。将早遍 global 改为 ring 后，回退到旧保存点 b 时，当时 b−R 相关 early planes 可能已覆盖。不能宣称 5/5 旧验收已覆盖。

优先采用 fail-closed 策略：
1. FL-W v0 禁用跨请求 prefix reuse，仅用于纯冷预填/单会话因果 reference；baseline 同样关闭，不能把 baseline 冷算惩罚归因于 candidate。
2. FL-W v1 保存每个 checkpoint 边界实际需要的全部 early rows/scale/position/version/tag、ring 相位，以及原有短状态。满窗四环额外 4×4096×2112=33MiB/点，默认四点额外132MiB pinned RAM；不含对齐或 staging。理论单向搬33MiB 最低约4.27ms（8.1GB/s），实测从开始到可读单独报告。
3. 若旧点缺行、错 session、模型资产或 R 改变，明确回退安全重算；禁止用“当前最后 R 行”修补旧点。

新增反例源自本轮巡检：vLLM [PR #77906](https://github.com/vllm-project/vllm/pull/77906) 表明不同 KV group 的已可恢复公共边界可能早于当前结束位置。例：full block16、SWA block4、window8、计算到28，恢复只能命中16，所需 SWA[8,16)不是当前尾窗[20,28)。我们无此已确认 bug，借其构造测试：不同 slot/环对齐的 checkpoint 只能选择所有成分共同可恢复的边界，恢复必须验证所需历史范围。实际 CPU 快照缓存各自独立；不每次 decode 从 PCIe 搬 window。

---

## 6. FL-P：混深度 wavefront 的“精确”设计与 SM89 性能模型

### 6.1 最小可实现接口

建议新建独立模块（名字是设计候选，执行者根据实际仓库组织确认，不宣称已存在）：

| 文件建议 | 职责 |
|---|---|
| crates/model/src/inkling/wave_state.rs（新） | RowId、WaveSlot、PassState、状态机、失配事务、逻辑版本 |
| crates/model/src/inkling/wave_oracle.rs（新或测试） | 纯 CPU 参考调度、可读前驱集合、序列生成不变量，用小词表和 mock F |
| crates/model/src/inkling/visits.rs | 利用现有物理层↔visit 映射，验证混合行自身的 slot，不改变原有 visit_plan |
| crates/model/src/inkling.rs | 抽取最小 stage 入口；旧 forward 路径仍为权威 baseline；实验 feature flag 下调用 |
| crates/kernels/src/inkling.rs / crates/kernels-src/cu/inkling.cu | 仅在成本门过后，扩展必要的 per-row gather/scatter、ctrl mask、split attention 和 conv 的批处理 |
| crates/model/src/inkling/prefix.rs | FL-W 编排及 FL-P 关闭/无在途时 snapshot；各自 gate 通过后才接入 |
| ledger/tools 等独立实验目录 | 计划 ID FL00–FL07、合同、基线、脚本、原始轨迹、判定、sha256 和回滚；提交由后续执行者另行授权 |

建议数据契约（不是必须锁死的 Rust 类型命名，只锁定语义）：

    RowId = (model_epoch, session_id, abs_pos, token_version)
    StageId = (RowId, physical_layer, core_pass, logical_slot)
    WaveSlot = {
        token_id, row_id, prelude, residual_bank,
        previous_pass_bank, previous_pass_out, depth_ready,
        coda_proposal, full_depth_prediction, transaction_id
    }
    CacheTag = (RowId, layer, pass/slot, valid_end, state_kind)

要求：身份不随 CUDA 行号重排；稳定排序键只为执行效率；被拒绝行的 token_version 不可复用。每行持有独立的 residual bank 索引和消息源，p=0 不应用 loop controller，p>0 按行生成各自消息并从自己的原始 prelude 重启。不得共享物理权重对应的 mutable cache。所有快照以“同模型、同 sampler、同会话、整 token 已提交”为前提。

### 6.2 三阶段逐步原型（不是直接写巨型 kernel）

P-seq：新 CPU 状态机用原始完整 forward 或逐行 mock stage 驱动，分离 correctness 与性能。先实现 W=1（行为必须等于原始 AR），然后 W=2，最后 W=3。W=1 不是性能候选，是验证状态机没有改变原生语义的反例控制。

P-eager：将一层调用拆成 stage-local row gather→计算→散写，保留逐行 ctrl/attention/conv 语义；首版允许不同 pass 分成子调用，以建立正确性，不宣称重用权重提速。W=2 示例每波 (p2,p1) 或 (p3,p2) 时要能从各自 cache slot 安全读取。最终全深 coda 由最早的 R3 row 独独提交；浅 coda 使用私有 scratch/provisional overlay。提案 coda 对旧在途前驱的历史可以利用可得临时信息，但它是任意 proposal，绝不能污染 target 的正式历史。

P-grouped：只有 P-eager 正确且成本模型有余量时，才将同物理层 q/k/v/FFN 的小矩阵和实际路由专家 job table 合批。共享 model weights，private states：
- gather 多行 per-pass inputs，各自行实际 Q/K/V/FFN controller；第一遍 mask 禁止额外变换，其他遍逐行保留原算术顺序；
- 多行路由基于各自 hidden，收集 (expert_id,row_id,route_slot,weight,pass,position)，稳定排序/group，复用一次专家读取但最终 combine 按原始 route_slot 顺序还原；
- attention/conv 按 StageId 各读自己的 logical slot，真实绝对位置与 predecessor version；即使同一物理层也不跨 pass 读错 scale 或 bias；
- 同一物理层路由并集统计必须来自实际记录，不用固定专家重复同地址来测 L2 热缓存，也不重复已关闭的 IR0/IR1 实验；
- 保证 coda、head、E 读取量全部进入 performance receipt，包括 shallow readout、EMA/版本维护、同步和 graph bucket switch。

本地 graph key 应至少区分 W、实际有效行排列/pass mask、cache policy/R、模型/draft/采样配置、容量与 buffer epoch。行 mask/dynamic pos/token_version 属设备动态输入，不以每个 token 重录 graph；shape 不支持或 graph 失效时先回安全 eager/串行，而不是重放旧指针。先确认各 W 的数值一致性，再以固定宽度 graph 缓存减少 host 往返。生产默认 off；不要同时切换 CUDA graph backend 或持久 kernel。

### 6.3 提案、最早失配与状态回滚

状态不变量：
I1 已提交的历史是目标 R3 顺序 reference 在同 cache policy/同 sampler 下的精确前缀。
I2 每一StageId 若标 ready，其同 token 前一 stage，以及位置小于 t 的同逻辑 pass 依赖，均已完成且版本一致；不能因更深 pass 已存在就允许跳过缺失的同 pass 读取。
I3 tentative rows 的有效范围由 owner/version 限定，未完成所有 pass 的 token 绝不被外发。
I4 最早失配位置 m 之后，所有依赖旧 token/member version 的后代 KV、conv、prelude、bank、head、grammar 状态整体作废；不是仅修改 logits 或 token ID。
I5 首次提交后的目标 sampler 状态、工具 parser、日志、输出计数和 cache 的最终 pos 一致，不能重复 emit。EOS、停止词、工具边界、用户取消立即停止新提案并收敛/丢弃所有未提交工作。

推荐初版所有当前在途 write 使用隔离的 transaction overlay（有效期由 RowId + version + pass 管理），比在权威环覆盖后做复杂逆操作稳妥。已提交 row 写入权威历史的先后顺序以原始目标 reference 为准；对于早期 pass 前驱可读 tentative 数据，只限相同版本的因果祖先。每个逻辑 slot 保存截止 m 的三行必要 conv 输入；通过 checkpoint+replay 恢复，绝不以另一 pass 的 conv 代替。正式 coda 的 KV 必须是 full-depth coda 输出，浅 coda 的临时 KV/conv 不得进入正式 checkpoint。

模拟案例（枚举分支用固定词表 mock）：

    wave01: t=100 R1 预测 A
    wave02: t=100 R2 仍预测 A；t=101(A) R1 预测 B
    wave03: t=100 R3 预测 X；t=101(A) R2；t=102(B) R1
    commit: X（此时确定下一个 token）
    invalidate: 101(A)的所有 tentative states，102(B)全部后代
    restart: t=101(X), version+1, R1
    assertion: 下一完整目标路径恰等于顺序 R3 在 X 之后的路径

最早失配由 oldest→youngest 顺序决定，一波若有两个失配以后者为无效信息。对于纯中间提案修正尚未有最终提交，应更新未确认位置但不 emit；只在 depth=K 老行预测达到提交条件时发出对应后继。初始 prefill 产生的第一 token 已由全深度确定，不重复计算输出或把候选当作正式 token。最后一 token/eos 与 max_tokens 边界显式 flush；pipeline fill/drain 和短回答吞吐必须真实计时。

### 6.4 随机采样、工具与形式化验证

论文对同一个 position/vocab 随机场用 Gumbel-max，深度间共享随机数，各深度在自己的 nucleus 采样，实现相同 sampler 下的路径式等价。对本地：

- 首期仅 greedy + 同一明确 tie-break，要求 logits/slot state/最终 token 逐位一致于固定 baseline（T45 已有 batch invariance）。
- 第二期单独测试 stochastic，沿用本地 [Philox/top-p implementation](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/kernels-src/cu/inkling.cu#L441-L447)，本地 top-p 截点同分保留规则与论文不同。已有目标采样状态仅在正式提交按旧契约推进，暂存提案不能消耗该 RNG 流。对照相同 seed、已提交 prefix、绝对位置、合法候选集合和精度路径；若采用随机索引场，须先证明对本地采样语义的兼容性，否则开独立 sampler 实验，不属于 exact 线，不冒称同 seed 同输出。
- 记录 greedy、温度0.6/1.0，top-p/top-k/min-p、同分截点、penalty、logit bias、grammar、max_tokens；未覆盖参数显式回旧路径。
- 工具 parser 和 grammar 需遵循“只消费 committed token”，浅提案永远不会触发真实调用。已取消的后代也不发送 SSE、不推进 parser、不产生 usage/统计。对工具名、JSON/Unicode 参数分片、stop/EOS、失败/取消响应恢复做 CPU 固定 fixture，不给外部系统发真实写操作。
- 利用 Lean 定理的 invariant 形式，编写一个独立的小词表有限状态穷举 oracle，断言相同前缀/前向决定、每遍重启、环覆盖、拒绝/cancel、容差外必须回退。可以用 sTLA+/既有协议审计做可选建模，但不是依赖，更不能以形式证明替代 CUDA 数值和真实任务门。

### 6.5 速度上界：必须超过已有草稿路径

已归档 [T53 原始矩阵](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/tools/t53/results/matrix.txt#L23-L31) 及 [汇总](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md#L326-L326)。

| 旧同 prompt 条件 | plain R3 | DFlash2 | DSpark | 对角候选要打平 DFlash2 | 再快5%的门 |
|---|---:|---:|---:|---:|---:|
| 130,944 | 99.8 | 148.6 | 117.9 tok/s | ≤6.73 ms/commit | ≤6.41 ms/commit |
| 204,800 | 84.5 | 181.4 | 138.3 tok/s | ≤5.51 ms/commit | ≤5.25 ms/commit |

这些是历史比较的门槛示意，最终用当前 SHA、同模型/输入、输出长度/采样、相同 cache policy 的 ABBA 测量更新。1K 的 DFlash2 约418.8tok/s（127 token，7.06/轮）也很强，不能用长文低接受 case 代替所有负载。200K 示例已有7.08提交/轮、95.4%草稿接受，朴素“再省一次草稿”并无轻松的大收益。

成本公式：

    m = Σ wave_elapsed_ms / N_commit
      = mean(wave_elapsed_ms) × (N_wave / N_commit)
    wave_elapsed = E + core_grouped + coda/head + finalize + host/device sync
    speed = 1000 / m

必须含填充、排空、拒稿、无 commit 的波次、rollback、所有浅 coda/head、采样、GPU 图切换。不要用“浅 R2 一致率 .7638 → 1/.7638 倍加速”。

历史 A4 T32 的 R1/R2/R3 plain 3.67/5.42/7.18ms（短样本）、100K 6.06/9.02/11.96ms，估计核心每遍约1.75ms，E+D 固定开销约1.92ms；假使 W3 每波全合批成本仍仅 R1 3.67ms，理论相对 A4 R3 是1.96倍且无拒稿。这只是乐观成本下界，既不适用 A1，也不包含多行 MoE 权重 union 和反复 coda。不能用它声称200K 已能超越 DF2。示意门槛表（非实测）：

| 波次平均 ms | waves/commit=1.05 | 1.2 | 1.5 | 2.0 |
|---:|---:|---:|---:|---:|
| 3.5 | 272.1 | 238.1 | 190.5 | 142.9 tok/s |
| 4.5 | 211.6 | 185.2 | 148.1 | 111.1 |
| 5.5 | 173.2 | 151.5 | 121.2 | 90.9 |
| 6.5 | 146.5 | 128.2 | 102.6 | 76.9 |

在 200K，要过5%门 5.25ms/commit，当 wave=4.5ms 时最多约1.167波/commit；wave=5.5ms 就算理想每波一次提交也达不到（本方案 K=3 逐波最多一枚正式后继）。因此只要实际 200K wave + 真实废稿超过门，即不为追赶分数扩大重构。可在低接受率的真实短工具代码路径探索有效的 fallback/自动选择，但不能以 hindsight oracle 决策作为线上速度。

MoE 核心：128专家 top8，假设每行独立均匀选择，仅为诊断参考，W=3 的独立专家期望并集 128×(1−(120/128)^3)=22.53 相比3×8=24，只省约6.1%的专家读取次数；实际路由可能更相关，或者互异。即使 dense/controller 权重高度复用，专家不一定。需要按不同物理层/循环深度、实际 expert bytes、唯一 union、重复读取、L2命中与 batch 占用建模；同栈固定重复基准会虚高，IR0/IR1 已经证明要使用真实地址重放。若 CPU 模型在乐观下界不能过门，先退出，不写复杂 GPU kernel。


## 7. 独立工作包与执行步骤

以下每包独立回执、明确 PASS/HOLD/NO_GO；仅 CPU 预研可不等待 GPU 窗口。建议新文件位置 §6.1，执行者查当前 AGENTS.md 后冻结确切路径。未过上一门不进入下一门，不改旧台账结果。先写负控、确定失败，再实现、对拍；提交实验代码另需按仓库流程。

### FL00 — 资料冻结、旧轨迹盘点与合同（P0 / CPU）

产物 material_index.json、contract.json、baseline.csv、trace_schema.md。

- [ ] 固定引擎/台账/上游 commits、模型 A1/A4 文件 hash、真实载入张量类型、tokenizer、draft SHA、binary/driver fingerprint、环境参数和输入/输出预算。
- [ ] 核对 T32/T34/T58、R4、R17、T45、T53、C32、IR0/1、prefix、Thinkingless 和 LastKV/LEND；逐项记录已完成、已止损和新设计增量，避免重复。
- [ ] 盘点历史原运行 trace；原始逐步 JSONL 未随仓库保留时标 MISSING_RAW。优先授权读取历史机器现存记录，缺失再限量补采，不从聚合数字拟造。
- [ ] 定义逐位置 proposal/verify、router union、版本、wave 和时间的数据结构。私有代码/工具参数不外传，报告只留聚合及脱敏必要样例。
- [ ] 划分校准/留出集，按独立任务/会话而非相邻 token 分割；固定题集 hash、seed、裁判、输出上限、终止和异常规则。
- [ ] 以 T53 历史数据建立 comparator，标记仅作成本门示意，开始 GPU 实验前重测当前强基线。
- [ ] 两条线独立 flags、目录、账目；确认生产 default 不变，实验端口隔离。

退出：身份合同可审计，缺失轨迹只影响实际收益预测，不阻止 CPU oracle。禁止因材料不全重跑所有旧实验。

### FL01 — R4-B 固定窗口 CPU oracle（P0 / CPU）

依赖 FL00；产物 window_policy_reference、golden_cases、read_tag_checks。沿用已有 R4，不新建重复项目。使用小整数/位置标签参考和独立逐 token checker。

- [ ] 构造 24物理层→48逻辑 slot 的微型 fixture，记录每次读取的 session/abs_pos/layer/pass/version；只有11/17早遍远端可以切 donor。
- [ ] 实现 A full、B(R) 两种逐 token reference；B-D、B-F 分开；R=4096 primary、R=1024诊断、∞正对照；旧 W=1/8/16 只用于原 R4 因果控制。
- [ ] 覆盖 t=R−1/R/R+1，u=t−R/t−R+1/t，窗口不重叠、不缺 key、self 永远当前 pass，拒绝未完成或未来 donor。
- [ ] chunk 1/8/64/1024/2048/4096 与 B 逐 token oracle 对拍，4097 必须拆分/拒绝；故意同 chunk 读未生成 donor 的负控应失败。
- [ ] 注入 slot 乱序、跨会话 cache、pass 混用、FP8 scale错位、环 wrap 覆盖/poison old epoch；checker 必须抓到每种已植入错误。
- [ ] verify 宽度1/2/4/8，accept 0/partial/all、取消、EOS、连续失配和满窗批次，检查保护跨度。
- [ ] 验证共同可恢复边界反例（full16/local4、结束28但恢复16），需要恢复 b 对应近端历史而非现在尾窗；缺状态只能重算。
- [ ] CPU allocator 字节函数算出实际 ring 宽和对齐额外开销；cache key 包含 window/policy/model epoch，禁止旧 cache 跨策略复用。

退出：所有正例0 causal violation、所有负控被抓、边界矩阵过门，才排 FL02。沿用 R4 的容量/依赖触发（不能因本报告插队），A4 先导条件保留。

### FL02 — GPU 窗口质量与物理容量先导（P1 / 经旧容量门与 GPU 窗口许可）

依赖 FL01。先 A4，再 A1；短 F16 reference，再 FP8。当前 probe 不支持 KV8 当 F16 读，[源码](https://github.com/lkyprogramer/inkling-4090-engine/blob/92f063c3bfd64de4d0ec0cfb8399351e79082cea/crates/model/src/inkling.rs#L1514-L1528)。独立解码 E4M3 与 per-head FP32 scale 的有界小样本，禁止经 PCIe 整体转储长 KV。

- [ ] 实验开关建议 ASTRAL_INK_GLOBAL_HISTORY=full|window4096（候选名，未实现前不可用于生产）；关闭完全旧行为，缓存身份包括策略与 R。
- [ ] 首版只实现双范围逻辑 mask/read，保留完整 allocation。对 F16 和 FP8 的 B reference 逐位置对拍；语义未过门不可改变物理 layout。
- [ ] 仅缩短 11/17 的4个 early global slot，末遍 donor 只追加。对齐、ring tag、guard、实际 scale 独立检查，记录 planned/allocated、峰值等。
- [ ] A full、B-D R4096、B-F R4096 三臂；R1024 诊断；8K/32K teacher-forced 先比较 B sequential/B chunk/verify 的自身等价，再比较 A vs B 质量（不是 lossless）。
- [ ] 同 checkpoint 验 Appendix N 的趋势：PG19、8K/32K RULER-style 各子任务、Hotpot/MuSiQue/2Wiki、LongBench-v2。重点报告 A4 variable tracking 与 A1 LongBench-v2，预定义题集 hash。
- [ ] 初筛过后才排65536/130944/204800；保持同权重、同输出容量，分别测 retained/physical allocation/实际 peak/有无可用额外准入。记录 prefill conversion peak 不可隐瞒。
- [ ] 若 B-D/B-F 只能关闭 prefix 工作，则 baseline 也关闭；先单独记录冷算对照，不能把 prefix 关闭收益/损失归因于 KV 压缩。
- [ ] 真实容量收益须对应明确需求；实际释放 ≥512MiB 或解决已知准入缺口、通过第8节质量门才能 FL03；若只有 retained 降而峰值/准入不改善则 HOLD，不能宣称节省完成。

### FL03 — 窗口化 prefix、独立会话与恢复（P1 / 容量线）

依赖 FL02。目标是保护真实多 Agent 服务，不能靠容量数字放行。

- [ ] 单 A session 12 turn 递增历史。同策略自己的 cold/warm ABBA，对照输出和状态；完整 A 和窗口 B 的分布差异不混为 cache exactness。
- [ ] 先保存两个以上 checkpoints，跑超 R 覆盖所有 near ring，再恢复旧点，比较 b−R..b−1 所需 early planes、scale、ring phase 和 conv；缺失即安全冷算。
- [ ] 独立 A→B→A、A→B→C→A，真实不同 salt/token 历史、旧 checkpoint tags，0错误复用；同一前缀多个保存点不可冒充三会话。
- [ ] 异构粒度 common boundary 反例；记录保存/恢复新增实际 pinned 主机 bytes、H2D、cache hit/miss、cold/prefix TTFT；不在 per-token 热路径传整个 window。
- [ ] 对照 1×200K、2×128K、主+2短、3独立长会话（按现场目标和预算实际准入）；不因显存不足降权重或截上下文。轮换/停放和 GPU 真批处理分别标记。
- [ ] 验证原 DFlash2/DSpark verify 下0/部分/全接受、EOS/取消/恢复、stream 工具语义；已知工具名字提前结束的 TN case 与 JSON/Unicode 参数必须覆盖。
- [ ] 测 TTFT/P95/中途最大等待/峰值/真实准入及成功任务秒数；恢复代价若抵消主会话体验则标 HOLD 或退回 full，不只看显存。

退出：每种自身策略输出正确恢复，0跨会话污染、真实容量价值、成功任务与尾延迟达门。

### FL04 — 对角调度离线成本筛选（P0 / CPU，与 FL01独立）

依赖 FL00。产物 wave_replay.py（建议名）/cost_bounds.csv/replay_receipt。只读历史数据，不重复 T32 全套。

- [ ] 还原 A1/A4 分域浅/深 logits/picks、T53 成本；缺每步 picks/路由/耗时时标 NOT_IDENTIFIED，不能假设错误位置的后续预测。
- [ ] 实现 teacher-forced 正确路径的 optimistic replay 与带 suffix invalidation 的情景模拟；错误后缀没有真实 hidden 的情况只报告 bounds，不伪装实测。
- [ ] 比较 W1/2/3、every-loop vs final-loop 检查，以及原固定深度草稿；统计 E(wave/commit)、replacement、rollback、discarded core、fill/drain、EOS/短工具输出比例。
- [ ] 按真实层/pass/位置收集 expert route IDs 与载入 bytes，比较并集大小、重复读、dense/coda/head；不测固定重复同地址 L2 样本。
- [ ] A1/A4 分开，考虑 T32 长代码 pass1 比 pass2 高的非单调现象；边际一致率不能还原真正 wave acceptance。
- [ ] 用现有 per-stage 实测/946GB/s 带宽物理下界、graph/sync、事务成本形成 optimistic/middle/pessimistic。门参照130944 ≤6.41ms/200K ≤5.25ms per commit。
- [ ] 如果乐观成本都不可能较最强 baseline ≥5%，或需要不可信的专家复用/接受率，NO_GO，不实现大规模 GPU 改造；有余量则冻结 W 和成本预算。
- [ ] 缺原始逐步数据而确需补采时，经后续安排，仅固定短/长代码、数学、工具各少量样本（建议8例/类）；沿已有 T32 诊断，先验先行，不能先跑一整套后挑收益桶。

### FL05 — 因果波前 CPU oracle、native exact-only W1/2（P0 CPU → P1 小窗）

依赖 FL04 未被成本证伪。独立 full-cache/full-prefill R3，不开 DFlash2/DSpark，不引入 R4/训练/量化。先 mock、后 native stage。

- [ ] 实现 RowId/StageId/version 和确定性小词表 mock F、per-pass cache/conv、固定 sampler，穷举短序列任意错提案，最终输出等于顺序 R3。
- [ ] 验证 R1/R2/R3 失配、连续两次、同 wave 多处失配、token ID 相同但前缀版本变化、max_tokens/stop/EOS/cancel；所有后代 invalidated，usage/parser 仅正式提交。
- [ ] poison 未提交 KV/coda/conv，关闭 version/slot 检查时负控须失败；正确模式0非法读。
- [ ] W1 native 保持旧基线，48 visit 隐藏、logits/hash、T45 数值顺序及缓存完整对拍；shallow coda 不污染正式 state。
- [ ] W2 以逐行 stage driver 验同物理层不同 pass 的私有 prelude/bank/message/conv。可以为 correctness 暂分 pass 子调用，不声称 weight reuse。
- [ ] candidate flag 建议 ASTRAL_INK_LOOP_WAVE=0|1|2|3，默认0；取消或 graph key/缓存不支持时，回已提交 checkpoint 串行 replay。
- [ ] greedy bit-exact 后再验证 stochastic。本地 target RNG 只按正式 token 推进，proposal 不消耗；如无法复现原 seed 路径，限制为 greedy，不换生产 sampler。
- [ ] 含所有浅 coda/head、同步、fill/drain 的初步延迟回执；P-eager 慢不是不正确，不可由正确性推出速度。

退出：CPU 穷举过门、W1/W2 与原顺序在完整 R3/完整 KV 下逐 token 一致、0非法交易、旧 T45/G2 回归不退化。失败→证伪/回滚，不临时放宽 numerical exact 约束。

### FL06 — mixed-depth grouped W2/3 性能与真实任务（P1/P2）

依赖 FL05 exact 门和 FL04 可信成本余量。先测真实小层实例，再决定完整核心；不换专家 layout，不重开 IR0/IR1。4090 无原生 FP4 Tensor Core，使用实际 SM89 算术路径。

- [ ] 固定真实模型不同 layer/pass 的 router/expert records、实际地址轮换，比较 W1/2/3 微基准，同时测随机路由、完全重用合成正/负控，防止 L2 假快。
- [ ] 分项计 prelude/ctrl/attention/MoE/coda/head/采样/事务/host wait；GPU timeline 与真实墙钟并报，不改驱动/权限。
- [ ] 逐层 verify：p=0 无 controller、各行 pass/slot/pos/scale 正确、MoE combine 按原 route slot、coda commit 只合法 row。之后才试固定 W1/2/3 graph bucket，动态有效行 mask/token/version。
- [ ] 比较 W2/W3、每遍纠错/终遍纠错，baseline 完整 R3 以及最强 DF2/DSpark，不能只报 plain 加速比。
- [ ] 实测1K/8K/32K/64K/130944/204800，固定输出256/512和自然长度分别计时；短工具≤128输出另分桶，包括 fill/drain/reject/TTFT。
- [ ] 按步骤8.2 冻结同题同预算 ABBA 验收；运行真实工具与代码隐藏断言，比较每成功任务秒数、P95、输出 token、失败率，非简单重复 pattern 测试。
- [ ] 若对角总体不敌 DF2，但某真实低接受桶有效，必须训练外（不用改模型）基于可见当前信息选择并在留出集证明整体收益，不允许事后选择 oracle。
- [ ] 默认关闭并验旧路径输出、显存和行为不变，归档 SHA、flag、编译/测试日志、manifest、verdict。无收益则结案，不扩工程。

### FL07 — 两线组合与将来部署前门（P2 / 双线各自通过后）

- [ ] 在独立分支比较 A/plain、A/wave、B-F/plain、B-F/wave 四象限；B wave 对 B reference exact，A/B 属质量差异；不把速度和字节节省相乘。
- [ ] R≥W 只是近端覆盖的必要条件，另证读时 donor 已提交、版本相同、写批跨度足够、归档不会消耗未确认行。
- [ ] 重跑 FL01/03/05 高风险边界：R−1/R/R+1、cross-chunk、旧 checkpoint、环越界、独立 session、拒绝/cancel/resume、工具 grammar/输出一致。
- [ ] 真实 peak/准入与成功秒数/P95都过门才讨论启用。默认 off，需独立实验实例，生产切换另经用户决定。

## 8. 预注册实验矩阵与质量门

### 8.1 阶段分层及测试组合

| 层级 | 重点 | 对照和测试 | 放行 |
|---|---|---|---|
| G0 CPU | ownership、位置、环、版本、事务 | mock F + independent oracle、故意错读/错覆盖 | 0非法读/commit；全负控捕获 |
| G1 GPU 数值 | 每个候选对自己的语义 reference | A、B-D、B-F，F16/FP8、chunk 1/8/64/1024/2048/4096、verify1/2/4/8、accept0/partial/all | FL-P greedy exact，FL-W B 自身不同执行方式等价 |
| G2 分布 | A 与 B 的模型质量差异 | 8K/32K→129K/200K，PG19、multi-key/variable tracking/MultiHop、真实代码工具轨迹 | KL/NLL/翻转、各任务质量，不能称无损 |
| G3 性能 | 真实提交速率和 peak/准入 | 1K–200K，ABBA、固定长度和自然长度，冷/温上下文 | 见8.2，真实收益而非解析字节 |
| G4 真实任务 | 代码、工具、自然推理及多会话 | 现有 TaskBench 55题×现行尝试数，同题/seed/预算/裁判、隐藏断言 | 当前质量合同过门，成功秒数、P95 |
| G5 组合部署前 | 回归和故障/恢复 | 双线各已过门、四象限、独立会话、重启/取消/回滚 | 全门后另呈用户决定 |

### 8.2 具体合同建议（运行前冻结，已有合同优先）

1. **FL-P exact**：固定 R3/完整 KV/完整 prefill/同 sampler，greedy 最终 token 完全相同；logits bit-hash、各 visit 隐藏状态和逻辑缓存核对。同精度、同算术次序；若新低精度核引起分歧，应恢复同 kernel 算术或另立近似线，不能修改 exact gate 成“近似相同”。
2. **FL-W B 自身**：B sequential vs B chunk/verify/graph 的读取集合/位置/逻辑 slot 一致，执行数值沿现有 T45/一致性合同。A vs B 允许输出变化，必须专门通过质量门。A 和 B 的 prefill/缓存规则不能混淆。
3. **窗口质量**：沿 R4/T44/G2 已有门；补充论文 R4096 pooled paired bootstrap 95% CI lower >−2pp（A1/A4各自），individual cell ≤−5pp 作为警报，包括长距离工具名/参数/隐藏断言及 32K variable tracking。提议严格初筛 KL mean ≤max(2×同核噪声,.005)，p99≤max(2×噪声,.05)，但须以本地现有冻结合同和参考精度为准，不能直接用论文 NLL .008 代替 KL。功效不足则 INCONCLUSIVE，不能擅自放宽。
4. **真实任务质量**：冻结现有 TaskBench 任务、独立题/attempt 的 paired bootstrap、同工具与预算。长期建议真实成功率差95%CI下界≥−2pp，当前现行台账门优先且关键工具错误不能被 pooled 掩盖。量化/输出长度/思考 token 和 timeout 分别报告。如样本无足够功效就明确不成立，不能拿 12 个并发轮次泛化能力。
5. **FL-W 容量**：同权重/草稿/上下文真实物理释放优先≥512MiB 或满足已确认容量缺口；相同功能下实际峰值、prefix恢复、准入实证。建议 P95≤baseline×1.05，不能因新方案让长主会话频繁冷算，保留回退。单请求 decode 没提速不等于失败，但真实任务时间损失要报告。
6. **FL-P 速度**：同最强合法 DF2/DSpark 的全轮平均最终提交吞吐≥5%改善、配对区间下界>0，或预先定义真实低接受桶有等效收益且在线选择整体不退化。成功秒/题目标≥5%改善，CI无可确认恶化，TTFT/P95/中途 pause/失败率满足既有门。短回答和 fill/drain 不能省略。
7. **协议与安全**：0错版本/错会话读，0重复/额外工具调用，stream 首曝光的工具名/ns/call_id/delta/done/final 一致；取消未确认行不触发工具/API副作用。OOM、驱动指纹变化、排期冲突立即停。
8. **可比性**：同模型、KV策略、上下文、温度、tie-break、草稿、实际 GPU/功耗、预填复用率。固定长度至少5组随机 ABBA；自然输出任务按完整合同。方差/冻结门不同需新合同，不覆盖旧 FAIL。

### 8.3 自由生成与教师强制

Teacher-forced 适合找首次数值差异、KL、浅层 picks、实际专家 route；错误后缀不存在时是乐观先验。真实自由生成必须由候选自己生成，允许 proposal 错误再以正确全 R3 确认；绝不允许用 reference 的未来 token 帮它重启/选臂。记录 fixed length/natural/teacher forced/oracle 四种标记，实际输出、拒稿、停止、重复和任务成功。完整任务与真实会话的 P95 和每成功秒数是最终判定，不仅 tok/s。

## 9. 数据回执、实现与复现要求

建议每个实验独立目录与合同版本，先保存 contract.json 后运行。不得把用户私有输入原文、工具敏感参数传出实验现场。

| 文件 | 必须保存 |
|---|---|
| identity.json | engine/ledger SHA、模型与 draft SHA256、tokenizer hash、tensor inventory、binary/driver fingerprint、GPU/功耗、所有 env、配置、时间 |
| cases_manifest.jsonl | 脱敏 case_id/input_hash、长度、输出预算、seed、cache state、裁判版本；私有内容仅在授权现场保留 |
| wave.jsonl | session salt hash、abs_pos、token_version、layer/pass/slot/visit、wave_id、depth before/after、proposed/checked/committed IDs、earliest invalid、discarded/core work、expert union、elapsed_us、sync_us、cache policy、allocation |
| window_reads.jsonl | query_pos/key_pos/logical slot/donor slot/version、ring index、scale hash、reference match、invalid_reason；只抽样小切片 |
| memory.csv | planned/allocated/peak/steady各项日期时间；权重、global full/early near、SWA、conv、草稿、graph/scratch、host pinned、H2D、free、准入数量 |
| eval.csv | task_id、pair/control、passed/failure reason、tool contract、wall/model seconds、prefill/reuse、TTFT/最长pause、output tokens、accepted、retries、peak |
| verdict.md | 每个预先冻结 gate 的 PASS/FAIL/HOLD/INVALID/NOT_RUN，区间、首分歧、停止原因、下一步；不覆盖旧报告 |

执行者先阅读当前 AGENTS.md 和现场守卫，运行 CPU unit/独立 oracle，测试本方案默认开关关闭与基线一致。GPU 命令、测试入口与具体 flags 应在确定最新源码后冻结，不能把本文建议名当已有 CLI；确定当前 GPU 窗口后只按合同执行。异常/基线失败记 INVALID，保留旧日志和修复版本；不同合同不得混合。报告源文件/函数对应实际 commit、输入/模型二进制 SHA、测试回执及 manifest，不能只录屏或口述。

## 10. 风险与回滚清单

| 风险 | 预防 / 检测 | 回退 |
|---|---|---|
| 共享权重误作共享 pass state | 每行独立 pass/slot/version、所有读记录 | FL-P=0，旧 forward |
| 浅 coda 污染正式 coda | speculative overlay、只读有效已提交或同版本祖先 | 丢弃 tentative，从最后 commit replay |
| 拒稿后 conv/隐藏态未恢复 | 四路逐 slot 原输入与历史校验、poison 测试 | 旧 checkpoint 冷/温 replay |
| 跨 chunk 读不存在的末遍 | R≥批内跨度、拆分大 chunk、boundary digest | full policy，拒旧 cache |
| 压缩逻辑不降实际峰值 | allocator+GPU 实测分项、prefill transient | HOLD，关闭 compact layout |
| 旧 prefix checkpoint 被环覆盖 | 保存共同恢复边界的 near planes 与 phase | 缺成分即冷算 |
| 低精度/采样分歧 | T45、同 sampler、严格 exact | 原核/顺序算；近似另立合同 |
| 专家并集大、复用弱 | 真实地址轮换、全波成本评估 | NO_GO，不重开 IR0/1 |
| 主机同步吞掉净收益 | GPU timeline + wall + P95 | W1或旧 DF2/DSpark |
| 工具/停止词/取消异常 | 只消费 committed tokens，0外部 tentative 副作用 | 立即关闭新 path、恢复已提交状态 |
| 两种技术叠加退化 | A/B × seq/wave 四臂与独立 gates | 两 flags 独立停用 |

资源预算：FL00/01/04 和 mock FL05 首先为 CPU；FL02/FL05 native 只允许小窗口 fixture，限时/样本执行前冻结。FL02 long、FL03、FL06 需独立 GPU 窗口按门控决定，不预订资源、不启动自动执行、不抢 QX3/Thinkingless。若新策略要改驱动/生产模型/服务配置，退出并另请用户决定。每项止损于第一不可修复 gate，未见可信 ≥5% 实测上限或容量实际缺口，不做长周期工程。

## 11. 综合路线、潜在研究贡献与停止条件

    FL00 合同
       ├─ FL01 CPU 固定历史窗 → FL02 A4/A1 窗口质量与容量 → FL03 prefix/三会话
       └─ FL04 CPU 轨迹与上界 → FL05 exact W1/W2 → FL06 grouped W2/3 真实收益
       两条独立通过 → FL07 组合（可选）

最值得先派发 FL01 + FL04，两项 CPU 可独立，确认 4096 fixed distance 与可恢复边界，并判断混深度实际成本。FL04 若缺数据，只按已归档历史筛选，再有限补采。若对角调度的真正收益不足，不为论文复现强行工程化。窗口若没有真实容量触发，保持储备。

潜在研究问题：对原生 R3 looped MoE，保持 per-visit 权威状态、私有 shallow coda、事务式失配、同物理层跨 token 混深度，能否让 SM89 单卡在同任务质量下领先当前高接受 DFlash2？与 WaveFront、LoopSpec、FastLoop 的区别必须明确；贡献若存在，应是 Inkling 特有跨遍控制/短卷积/coda 事务、高度受限 SM89 的实际小批复用与长上下文 Agent 真实门，而不是借来的算法本身。即使 FL-P NO_GO，也得到有价值的负证据（实际专家并集、非单调浅预测、coda 的代价），补充 T34 的串行起草负结论。无实际数据就不声称能发表论文。

**最终目标是每成功任务时间与服务可用性，而不是绝对 tok/s 跑分。** FL-W 容量使将来有更多可分配的显存，但不自动等同可用多会话、更高精度权重或性能提升。不要通过少遍、精度退化、缩上下文、降低 xhigh 或破坏工具语义获得收益。

## 12. 来源与执行交接

优先读取 [arXiv:2612.43564](https://arxiv.org/abs/2612.43564)、[全文 v1](https://arxiv.org/html/2612.43564v1)、[Appendix N](https://arxiv.org/html/2612.43564v1#A14)、[官方固定代码](https://github.com/David-Berghaus/fastloop/tree/57fcb50b784a12e84206bce385aa783e386d9af9)、[Lean 证明](https://github.com/David-Berghaus/fastloop/tree/57fcb50b784a12e84206bce385aa783e386d9af9/lean)。源码级锚点详见 §2、§4；窗口因果与恢复见 §5；混深度事务、成本模型 §6；可领取工作包 §7；合同和回执 §8–10。执行者先查当前 [07_tasks](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/docs/07_tasks.md) 、[CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/8fba6c8cf5f1aebd3c4a43eea099606e0edb0388/ledger/CHANGELOG.md)，若台账推进，重新排除已完成和已否决事项。不能覆盖用户最新决定。

本文交付的是独立研究与后续执行合同建议。所有新增实验均为 NOT_RUN；文中数值是明确标注的历史实测或理论推算。本次没有修改任何生产资产或执行 GPU 实验。

