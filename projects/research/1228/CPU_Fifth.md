# 第五批候选 · 不占用 GPU 的开发任务

[接管总览](../4090-Handoff-20261228.md) · [GitHub 分支](GitHub-Branches.md) · [专题取舍](README.md#order) · [验收总则](../1226/README.md#gates)

**状态均为 NOT_RUN。** 这是交给下一批 agent 的任务单。当前交接没有启动第五批。已有 CPU 证据以[批次表](../4090-Handoff-20261228.md#batches)为准。优先处理能避免测错版本、误判概率或错误准入的四项。单独留一个质量评测任务，适合在人手或编译资源有限时与 Rust 任务错峰。

## 1　分工和共同起点

[推断] 同时有四个开发位置时派 5A–5D。5A 和 5B 直接决定后续实验可信度，5C 和 5D 分别解决“少恢复”和“少映射”。若只剩一个位置，按表顺序做。5E 不依赖四项的代码。下表顺序为开发优先级，正在进行的维护交接另由指定负责人处理。

| 顺序 | 交付目标 | 预期价值与影响范围 | 独立工作树建议名 |
|---|---|---|---|
| 5A | 能识别复用了旧产物的对照组 | 已发生一次误归因，影响所有后续试验。仅改离线验收工具 | `q4-b5-build-evidence` |
| 5B | 证明八行分配不会通过抽样后筛选引入偏差，或交付可复现反例 | 保护所有多槽投机方案。优先加 CPU 测试 | `q4-b5-sampling` |
| 5C | 量化短分支恢复能改变多少次等待和回迁 | 低成本淘汰不合法的优化，复用现行模拟器 | `q4-b5-restore` |
| 5D | 找出原精度动态块键真正能增加准入的区间 | 同精度释放容量。先改离线计算，暂不动 VMM | `q4-b5-pool` |
| 5E | 近似名错误的反事实题组与评分检查 | 给 09/10 预留可信质量对照，避免误改专家或索引 | `q4-b5-f2` |

- 5A–5D 从引擎 [`905f2e53a2`](https://github.com/lkyprogramer/inkling-4090-engine/tree/905f2e53a26ba680b1059b757db34178c42d9e0c) 各开独立工作树。该版本已适配 `37de801` 并携带 4090 上的锁文件。不要叠加其他单项分支，也不用 ABBA 的依赖锁。若远端主线前移，先列出新旧差异，明确一次迁移后的新基线再重验。
- 5E 从本交接所在的 `CodexGame/4090-report` 起步，在结果中写明完整父提交。先放独立研究目录，复用已有生成器。保持台账已发布的题本、脚本和结论不变。
- 本机只做 Git、代码和文档。新树按仓库约定优先 `git twig new`，存入 `~/.codex/worktrees/` 的任务专属子目录。每个任务只写约定文件。跨项问题交给整合者，不并发修改公共设置、CI、总表、窗口或台账清单。

<a id="a"></a>

## 2　5A　防止旧二进制被当成新候选

**起点**　`bench/serving/check_experiment.py` 已做 freeze、observe、check，`--print-settings` 和 `q4_assets` 在设备初始化前工作。看 [ABBA 构建反例](../4090-Handoff-20261228.md#incident)。优先扩展原检查器和对应测试，只有构建记录的采集需要独立入口时再拆文件。

1. 用失败夹具复现 D/E 源码不同、构建命令成功、两份可执行文件同摘要的情形。先给出具体二进制对照失败或“无法证明执行了候选”，不能进入收益统计。纯文档、测试或同二进制 A/B 开关模式允许同摘要，按事前声明的差异判定。
2. 按已有清单关联父 SHA、相对变更和未跟踪输入的内容摘要、Cargo.lock、实际工作目录和独立 target 目录、profile、工具链、架构、二进制摘要、有效设置、资产检查、boot 实例、请求完整性。分别给出缺项、错误项和无法由当前日志判断的项。不要把绝对路径、环境全文或模型内容写入公开回执。
3. 正控至少有三类。独立构建且身份相符的 D/E，同一二进制只改变一个开关，未改动的重复基线。负控至少含复用旧目标、错 lock、预览冒充启动、二进制被替换、boot 重用、成员轮冒充独立批次。使用合成小文件和已有离线输出，无须运行服务。
4. 交付错误原因、正负控、一次历史对照复算和运行示例。拿不到实跑记录时不能宣称内核命中。原 524、ABBA 和冻结窗口原件不回填。CPU 足以判断记录一致性，真实进程与设备路径另验。

**验证入口**　`python3 -IB bench/serving/test_check_experiment.py`。若触及回放覆盖，再跑 `test_q4_round_coverage.py`。第二批已有两组历史 ABBA 各四臂缺实测身份，预期仍无法补证。

<a id="b"></a>

## 3　5B　采样协议与截断的 CPU 反例

**写入边界**　`crates/api/src/qwen4engine/sampling.rs` 的测试或同模块测试目录，以及现有 `qwen4engine/tests.rs`。读 `turns.rs`、`qwen4/draft.rs`、`emit_round`。不要在实验期间直接接入调度候选。

1. 按 [TU01](Tundra-Qwen4-Inkling-SM89-Optimization-Exploration.md#tu01) 建立独立小词表参考。错误策略在 p=(1/2,1/2)、q=(7/8,1/8) 上给出 9/16、7/16，反向策略相反。若负控也得到目标分布，先修夹具。
2. 枚举 15×15×4=900 个普通条件、三种根来源共 2,700 个条件，计入 NULL 分支。检查非负、归一、残差和目标质量，1e−12 只约束 FP64 参考。另测零质量、并列、过滤、深度 2–4、首拒绝、EOS、预算、取消和补出 token。
3. 把真实 `block_rows`、`share_rows`、确定性 `judge`、按抽样分布的 `judge_drawn` 接到同一批小输入。固定合法前缀与当前位之前可知的信息，改变本位随机数、未来 token 或可泄漏它们的耗时。若本位准入改变，给出有效提案分布的证明或最小反例。不要把有限种子命中率当作穷举证明。
4. 对成功提交的成员核对 `p+1+kept`，截断允许 kept 小于 accepted，补出一枚待下次消费。取消、重试不得凭空计锚点收益。提交归属已有第四批检查，复用其失败样本。

**验收**　先跑 `cargo test --locked --offline -p astral-api --lib qwen4engine::` 的新增测试过滤器，核对实际选中数大于零，按影响补已有覆盖。提交枚举维度、最大误差、首例分歧和原因。若真实路径没有反例，保留回归测试即可。多支持点设备采样不属于本批，Inkling 另按目标逐位选择验收。

<a id="c"></a>

## 4　5C　只模拟合法提示末检查点

**写入边界**　`crates/api/src/qwen4engine/sim/start_tests.rs`、`sim/park_tests.rs`，必要时为模拟器补只读观察。复用 `residency.rs` 的 `choose_start`、`room_balance`、`restore_rows` 和 `HostParked::own_chain`，不改生产选择、拷贝或缓存格式。

1. 固定同一到达顺序，记录现策略、只变恢复长度、只变来源选择三个对照。列出合法候选与拒绝原因。主会话保持保护，缺测的另一条路径成本标未知。
2. 短提示 8,192，旧位置 92,160。只有同盐、同一代次、已完成且新提示严格扩展的自有提示末端才允许缩短。分别测试只有文本 LCP、共享来源、旧答尾部、前缀恰好相等、改盐、旧完成迟到、回迁失败与取消。检查 donor 可继续、引用计数和临时双份驻留。
3. 主槽 204,800，两个子槽均按旧位置恢复时 5,496 MiB。一槽满足短恢复前提时理想稳态 4,656 MiB。另测旧历史总长 204,800、提示末端 188,416 或 172,032。分别记录真正需搬运的数据、预留和可回收页，不能把所有旧回答都当可省。
4. 交付同一事件序列下等待、改选、冷算与恢复次数、少搬字节、失败原因。缺少真实流量时只报可行区间。按 [KE05](Kaze-Edge-Qwen4-SM89-Architecture-Optimization-Exploration.md) 的机会门，受影响 TTFT P95 或全量固定模型时间上界都不够时停止，不写 DMA 路径。

**验证入口**　`cargo test --locked --offline -p astral-api --lib qwen4engine::sim:: -- --test-threads=1`。模拟器能证明状态机决策，真实带宽、停顿和页映射要留给设备。

<a id="d"></a>

## 5　5D　原精度 QSA 动态块键的准入边界

**写入边界**　`crates/model/src/qwen4/session/state/inspect.rs`、`crates/model/examples/q4_pool.rs`。在现有报告中显式隔离假设结果。运行时 `pool_need`、VMM、内核和现有默认输出不变。

1. 从实际布局和每个 region 的顺序重排、对齐和取整，比较固定块键与按长度映射。不能直接减 252.5 MiB。固定区 408→156 MiB，检查点 104 MiB，K/V 每 4,096 行 40 MiB，十层独立键每 16,384 行 20 MiB。仅适用于本次配置，其他精度或页大小需重新推导。
2. 以[整页表](LeanSonic-Qwen4-SM89-Exact-QSA-Exploration.md#ls02-pages)作为独立期望。200K 加两等长子槽，验证 8,192、32,768、77,824、92,160，另扫 73,728/73,729 和 86,016/86,017。77,824 从 5,176 变 4,880 MiB，92,160 从 5,496 变 5,240 MiB。给出旧位置大于新提示、单满槽增加 8 MiB、每活动槽增长预留可能从 40 变 60 MiB 的反例。
3. 分开列启动下限、短提示起步、恢复、在途副本、额外检查点和增长预留。测试 0、1、页边界、上限、加法溢出和非法输入。5C 和 5D 共享相同输入，在两项分别验证后再试组合，不能相加两笔节省。
4. 如真实任务没有准入变化，停止 VMM 方案。只有能量化少等待、少驱逐且不损害主会话，才申请设备对账。

**验证入口**　`cargo test --locked --offline -p astral-model --lib session::state::inspect`，确认过滤器匹配原有和新增测试。真实配置的 CPU 命令见[第三批记录](../1226/CPU_Third.md)。无需实际分配显存。

<a id="e"></a>

## 6　5E　预制质量验收集

[09 诊断设计](../1226/README.md#r09)已明确分组。只读复用 [evalset](../../../ledger/tools/q4/evalset/evalset.py) 和 [192 题六臂结果](../../../ledger/tools/q4/results/q4_qattr_20261225/verdicts.txt)。生成 48 个独立合成世界，每世界 4 个相关输入，包含原表、近名根互换、无关行扰动和拆分查找。校验图路径、唯一答案、全名及结束符、变体配对和留出隔离。现有深度 2–6，深度 8 单独标记。用故意错名、对换错误、泄漏和缺变体证明评分器能拒绝。

交付固定种子、生成命令、题族摘要、答案校验和空模型结果模板。当前可验证题与判分，不能验证模型得分、QSA 召回或专家修复。不要拿开发集当独立确认集。

## 7　4090 CPU 验证和交付

执行前在 4090 建任务专属持久目录。环境示例只供下一位 agent 在其任务内使用，先核对 [执行合同](../../../ledger/AGENTS.md)。每项用自己的源码副本、日志和空目标目录。不要用保留旧 mtime 的源码覆盖已有 target。并发开发可并行，编译控制总并发，资源紧时排队。仅凭 32 线程不能推算能同时跑几份全量构建。

~~~bash
source "$HOME/inkling-lab-v3/env.sh"
export CUDA_VISIBLE_DEVICES="" NVIDIA_VISIBLE_DEVICES=void
export NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" ASTRAL_CUDA_ARCHS=89
export PATH="$CUDA_HOME/bin:$PATH" CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS=3 RUST_TEST_THREADS=3
: "${RUN:?set RUN to a fresh per-task directory under LAB/runs}"
export CARGO_TARGET_DIR="$RUN/target"
~~~

- 每次构建前后用 `bash "$LAB/pkg/tools/driver_guard.sh" check "$LAB/evidence/driver-baseline.txt"`，保留两次输出。驱动指纹变化或保护失败立刻停，保留证据。遵守现有主机检查，不运行推理、自测、服务、设备拷贝或性能探测。不要把 `--settings-out` 当成仅预览的选项。
- 先跑最小相关测试。只有合并或风险跨模块时才按第四批补全 `cargo test --offline --locked --workspace -- --skip copy_range_to_pinned_async_bounds_noop_and_round_trip` 和 `python3 -IB -m unittest discover -s bench/serving -p 'test_*.py'`。这项筛除会建 CUDA 上下文。新增测试也需逐项确认无 GPU 调用。保留过滤数、忽略数与失败原文。
- 每项回传父 SHA、候选 SHA、变更文件、4090 证据目录、命令及退出码、通过/失败/未测数、最小反例、能支持的结论、撤回方式和下一道门。没有实测时用 NOT_RUN。无收益也交付证据，避免下一批重复开发。
- 整合者先分别检查 5A–5D，再用同一输入交叉核验 5C 与 5D。若选择和准入都不变，转 5E 或真实热点分析。任何一项 CPU 通过都不产生 GPU 窗口或部署授权。
