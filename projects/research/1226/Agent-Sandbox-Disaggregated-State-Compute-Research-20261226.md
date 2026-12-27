# Agent Sandbox 存算分离：Workspace 作为 State、OS 作为 Compute 的全面调研报告

**2026 年 12 月 26 日｜原文事实核验、十个相关项目及方案比较、架构判断、最小可执行验证路径**

> 本报告源自 Max Xu 的 X 长文及其全部链接，六位 Astra 6.2 Max 独立审计不同项目，综合判断。仅研究公开技术与系统可靠性，不对任何实际沙箱、开发机、生产推理服务或个人数据实施变更。本报告中的方案和验收条件是提议，不是已部署/已跑通的结论。

## 0. 我的判断先行

文章提出的方向是正确的，但**真正的新问题不是有没有一种虚拟文件系统，而是谁拥有任务状态、文件和执行现场的版本，怎样在它们不同时保证恢复语义**。现有 E2B、Modal 已支持独立卷及无需启动沙箱的文件访问；Cloudflare Computer 已把权威 Workspace 和可更换执行后端分离；Pi Durable 已把对话、文档、工具任务 checkpoint 做成持久化事务。作者提出的是将这些能力贯通成完整的、跨工具生命周期、可分支、可恢复的通用 Workspace。

我的倾向：把工作区文件看成 Agent durable state 的组成部分，**不把所有 OS/进程状态误认为同一种可迁移状态**；文件读写应轻量，真正执行 Linux 命令需要标准环境。短任务用一次性执行器，长驻服务保留计算 lease；涉及长初始化、内存现场且需要中断恢复的任务另外建立与 Workspace revision 配对的快照。是否用块设备、文件服务、SQLite、S3 或 FUSE，应以两段时延（attach、handoff）和业务正确性来决策，而不是教条式地拒绝任何抽象。

对无念自己的 Mac/4090 与 Pi/Codex 多 Agent 开发，最现实的收益是**文件与可复现任务状态的轻量组织、派发显式计算资源、断点重放和分支隔离**，而不是构建自己的通用沙箱服务，也不是重写 context engine（已明确不做）。本地 RTX4090 推理继续常驻，显存 KV 是计算状态、不能直接由文件快照恢复，也没有理由为一次文件操作让热模型卸载。全部方案必须不影响正在进行的推理引擎研究。

## 1. 原文提取及覆盖范围

- [Max Xu 原帖](https://x.com/maxxu33/status/2136766146883752244)，[文章《我视野里的下一代存算分离 Agent Sandbox Infra》](https://x.com/i/article/2136753724508807168)，UTC 2026-12-26 10:08:43。通过 [FxTwitter JSON](https://api.fxtwitter.com/2/status/2136766146883752244) 获取原文 status.text、全部 article.content.blocks、entityMap URL 与插图说明，而非仅阅读 X 卡片摘要。
- 原文中的资源按研究域分六路：
  1. Pi Durable 与 Cloudflare Computer：持久事务、FS/Compute分离、FUSE性能；
  2. Modal 与 E2B：资源利用率、独立卷、恢复计费、virtio-fs/blk；
  3. just-bash、Mirage、高策文章：轻量执行、虚拟终端、多机调度；
  4. DeltaBox 与 Bowl：恢复语义、配对快照、双态块设备；
  5. GlideFS：扁平索引、增量压实、对象回收；
  6. UnDoc/unkernel：作者自己的小原型、WASM Linux边界、最小可行方案。
- [GPT-6.3 Astra 新功能说明](https://learn.chatgpt.com/docs/whats-new/gpt-63-astra) 被文章用作高复杂度任务需求的背景，而非存算分离项目或性能证据；FFmpeg、Blender、原生编译和浏览器是 workload 示例。S3、Google Drive、Slack 是 Mirage 的数据源示例，不是同类沙箱。SQLite、Durable Objects、Firecracker、virtio-blk、ext4/XFS 是构建技术。逐层说明，避免把背景链接当作独立同类产品。

### 1.1 作者提出的五个主张（转述）

1. 文件系统应与对话记录同等成为长周期 Agent 的持久状态；不需要完整 OS 才能访问 plan.md 或输出文件。
2. OS 计算资源根据实际步骤按需接入或释放；显式声明规格而不是通过猜测命令意图调度。
3. 轻量模拟命令、虚拟终端代理可提升特定场景效率，但复杂真实 Linux 生态应保持一致语义。
4. 一旦内存快照与外部文件版本发生分歧，恢复老任务应在旧分支继续，新文件版本则新建执行环境。
5. 双态卷的底层可能借块设备高性能，同时需解决频繁快照的读放大、GC以及离线修改文件系统的安全一致性。

评价：第1/2点方向已有真实产品证明；第3点是取舍而非普遍定律；第4点是最关键的正确性约束；第5点不应低估工程难度，也不应预先承诺某方案可达到本地盘性能。

## 2. 分层状态模型：不要把所有 State 混成文件

| 状态类型 | 例子 | 推荐持久方式 | 恢复语义 |
|---|---|---|---|
| 对话与事件 | 消息、工具调用ID、审批、任务进度 | 事务性元数据/事件日志 | 版本化、幂等提交 |
| Workspace file state | plan.md、代码、构建结果、报告、模型资产索引 | 版本化文件/不可变对象和manifest | 以 revision 为唯一依据，按分支读取 |
| 计算现场 | 进程内对象、打开文件描述符、内存映射、GPU上下文 | 指定运行时支持的快照；或可重建 checkpoint | 绑定 runtime/environment及文件视图，不能任意切规格 |
| 外部副作用 | 已执行邮件/PR/远端 API、已发生付款等 | 外部系统事实记录、幂等键、回执 | 无通用 rollback，不重复执行 |
| 可重建缓存 | node_modules、编译 cache、下载 cache、派发队列重新生成 | 分离 cache、按版本键重建、有限 TTL | 可以丢失，不承诺 fork replay |
| 计算服务内状态 | Qwen4 KV/SSM、DFlash2 taps、采样事务 | 现有引擎内部会话/停车/重放机制 | 不等同于 OS 文件版本；模型与拓扑 identity 绑定 |

文件状态和对话同级不意味着可以用同一种数据库存所有文件。建议大文件内容进 blob/文件仓，事务性元数据只保存版本和引用；小的 JSON Document 可放同一事务。**一致性目标：对话中任一已发布工具结果都能找到对应不可变产物或明确失败，而非宣称任意跨系统 exactly-once。**


## 3. 项目一：Pi Durable，Agent State 的事务基础

**官方来源**：[pi.dev/durable](https://pi.dev/durable)，[Pi 源码固定 8af3093bee633776a233e26de5fb3bfd3311e3e6](https://github.com/earendil-works/pi/tree/8af3093bee633776a233e26de5fb3bfd3311e3e6/packages/durable)，[文档](https://github.com/earendil-works/pi/blob/8af3093bee633776a233e26de5fb3bfd3311e3e6/packages/durable/README.md)。MIT，Durable API仍experimental。

### 3.1 它真正解决什么

- runner 是可替换执行者，不再把所有对话、工具进度保存在常驻进程。SQLite或Durable Object后端保存 conversation entries、typed application documents、tasks。
- [SqliteStorage.commit](https://github.com/earendil-works/pi/blob/8af3093bee633776a233e26de5fb3bfd3311e3e6/packages/durable/src/storage/sqlite/storage.ts#L151-L192) 在一个存储事务内持久化相关记录。进程异常之后新 harness 可读已提交状态；SQLite WAL NORMAL 普通进程退出的持久性不应误解为断电零丢失。
- [fork](https://github.com/earendil-works/pi/blob/8af3093bee633776a233e26de5fb3bfd3311e3e6/packages/durable/src/harness/harness.ts#L176-L178) 从指定 entry 分叉，新 provider session ID；[document 类型](https://github.com/earendil-works/pi/blob/8af3093bee633776a233e26de5fb3bfd3311e3e6/packages/durable/src/types.ts#L44-L57) latest 仅 current/initial，rewindable 才可 asOf。不是所有文档都随历史任意回退。
- [外部任务断点示例](https://github.com/earendil-works/pi/blob/8af3093bee633776a233e26de5fb3bfd3311e3e6/packages/durable/test/examples/40-tool-waits-for-webhook.ts#L85-L108) 先持久化幂等键再触发CI；恢复时按键查询已提交动作。这里的去重不自动保证第三方 API exactly-once。

**原文结论准确的部分**：文件工具的 ExecutionEnv 是由上层提供，磁盘工作目录不自动加入 durable conversation transaction。因此 fork 可能让对话回到过去，但文件未回退。真正的扩展是为文件状态引入 revision 并在 commit时绑定引用，而非让 Pi Durable 自己成为 OS 或把所有 gigabyte 文件放进 JSON。

### 3.2 对个人开发的启示

已有 Pi/Codex harness 保留原来的各类模型与工具。对于重要长研究任务，每个 tool result 记录 workspace_rev、artifact hash、task_id、parent_run、来源commit、状态；可从正确 input revision 在新 worktree恢复。Codex/Pi 的已有会话数据不修改，也不假设现成 Pi CLI 已经用 Durable 包。只先用 sidecar manifest 管理研究成果，不另造 Context Engine。若未来实现 server-side agent产品，再考察正式集成 Durable API，先锁版本和运行时稳定性。

## 4. 项目二：Cloudflare Computer，把 Workspace 和后台执行拆开

**来源**：[官方文章 Your agent needs a computer, not a container](https://blog.cloudflare.com/cloudflare-computer/)，[仓库固定 f34343742d3f5e579f989dc185ff36d8ba680ffe](https://github.com/cloudflare/computer/tree/f34343742d3f5e579f989dc185ff36d8ba680ffe)，MIT。

Cloudflare Computer 不是单一 sandbox，是权威始终在线的 SQLite/Durable Object Workspace 和可换执行后端。早期博客介绍两类，现固定源码有三种：容器真实 Linux、WorkerShellBackend（just-bash）、CodeMode 动态 JS。真正的 state 层先提供直接文件 API，只有需要程序时选执行环境。容器通过 FUSE 与 computerd 从 DO同步数据；它不是同一块设备被多个OS内核共享。 [Container 源码](https://github.com/cloudflare/computer/blob/f34343742d3f5e579f989dc185ff36d8ba680ffe/packages/computer/src/backends/container/index.ts#L1-L17) · [Workspace水位不匹配时重新基线](https://github.com/cloudflare/computer/blob/f34343742d3f5e579f989dc185ff36d8ba680ffe/packages/computer/src/workspace.ts#L1163-L1175)。

[组件稳定性](https://github.com/cloudflare/computer/blob/f34343742d3f5e579f989dc185ff36d8ba680ffe/packages/computer/README.md#L23-L44)：SQLite/Workspace/CodemodeBackend stable；WorkerShellBackend、ContainerBackend、workspace.push/pull、computerd experimental。根包宣称适用生产不等于所有 backend 同等成熟。该架构已兑现大部分作者第1、2个原语，但对任意 native 程序、缓存局部性、进程内存配套快照仍有差异。

### 4.1 性能事实核验

[官方性能报告](https://github.com/cloudflare/computer/blob/f34343742d3f5e579f989dc185ff36d8ba680ffe/docs/19_performance.md#L39-L65) standard-2容器安装 854包、36,675文件：

| 位置 | npm install 耗时 | 相对本地ext4 |
|---|---:|---:|
| FUSE工作区 |124.7s|1.95×|
| 本地ext4 |63.9s|1×|
| tmpfs |34.3s|0.54×|

这是命令返回前的安装时间，不包括回传所有产物、持久化/第二个执行器可读的时间。原文还引用 [#179](https://github.com/cloudflare/computer/issues/179#issuecomment-6038502918)：不同版本0.3.1、standard-1、bun，120秒超时后约3分钟才返回。报告者怀疑 pull，是线索不是已经证明的精确归因。这两组不可相加。issue 已关闭，采用 container lifetime 固定 [MOUNT_IGNORE](https://github.com/cloudflare/computer/blob/f34343742d3f5e579f989dc185ff36d8ba680ffe/packages/computerd/README.md#L127-L150) 把指定依赖cache排除同步；忽略文件不对 DO/Worker shell可见、容器被替换且无快照可能丢失，也非实时动态解析任意 .gitignore。 [performance 忽略目录实验栏](https://github.com/cloudflare/computer/blob/f34343742d3f5e579f989dc185ff36d8ba680ffe/docs/19_performance.md#L176-L188) 同一实例安装耗时仍空白，0字节同步是设计不变量而非完整计时。

**启发**：源代码、必需输入、文档、验收报告是 durable成果；node_modules、target、临时构建缓存分开。任务结束以第二个隔离执行器从指定 revision 读到并校验完整结果为成功，而不是命令秒数。对于已有 Mac、本地GPU，直接用本地磁盘进行编译与实验，发布必要产物，而不是把模型权重和大量 tiny files 全迁到通用云文件 API。

## 5. 项目三：Modal，资源弹性和块文件系统

[Sandbox Bursting 2026-11-12](https://modal.com/blog/sandbox-bursting)，[VM Sandbox Filesystem 2026-10-16](https://modal.com/blog/vm-sandbox-filesystem)，[定价](https://modal.com/pricing)，[Volumes](https://modal.com/docs/guide/volumes)，[持久化](https://modal.com/docs/guide/sandbox-persistence)。服务为托管产品，公开博客不等于完整内部源码可审计。

### 5.1 CPU 利用率与实际成本

Modal 的典型 Sandbox 超过一半生命周期 CPU低于其自身峰值的6%，不是CPU资源浪费94%或每月可节省94%。Bursting 默认保证0.125物理核、128MiB，按秒分别取预留和实用的 max；超过保证的CPU可变慢，内存压力有驱逐可能。官方20分钟示例折算8.4¢/sandbox-hour vs20.0¢（省58%），非生产每用户账单。另一份定价FAQ 31小时39,220箱观测，按每箱峰值预留会是实际 CPU-hours14.3倍、RAM-hours4.4倍，不能与58%乘起来或直接外推到本机。

这个产品同时说明：**不一定需要零常驻才能省钱**。高交互频率、怀有昂贵内存现场时，低保留+弹性 burst可能比频繁重建更经济。弹性 lease长度应根据下一次真实工作概率、冷启动成本和任务 deadline计算，不是一律每条 tool call 后销毁。

### 5.2 virtio-fs 到 virtio-blk

Modal 原 VM 根盘的 chown 在 virtio-fs 需3次跨VM往返及6个host syscall，约99μs；guest ext4/virtio-blk把元数据在guest处理，约2.1μs到异步 journal。不是 fsync持久化延迟。自家 bun install 12.5→1.07秒，约11.7×。这是两种 VM 根盘实现同测试的性能差，不能当所有 POSIX I/O 或模型推理倍率。块设备让成熟 guest FS独占处理元数据，但宿主机仅理解块，不直接理解文件名、inode、权限/锁、日志。双态 API 的离线访问一致性需要新的存储契约。

[Modal Volumes](https://modal.com/docs/guide/volumes) 确认可不运行沙箱即可 CLI/Python读写卷；挂载侧 commit后外部才见，其他挂载者 reload，竞争同文件 last-writer-wins。不是任意rootfs的双态事务。 [Persistent Sandboxes Alpha](https://modal.com/docs/guide/sandbox-persistence) pause保存文件、resume启动新容器并重跑entrypoint，不保存活进程内存、不支持GPU；普通 memory snapshot是另一功能。官方最短100ms为as little as，不是全栈P95、非4090模型热恢复。不能把E2B五分钟、Modal CPU分布、GPU渲染拼成同一真实测量。

## 6. 项目四：E2B，auto-resume 与独立卷

[auto-resume](https://docs.e2b.dev/sandbox/auto-resume)，[Volumes](https://docs.e2b.dev/volumes)，[独立卷 read/write](https://docs.e2b.dev/volumes/read-write)，[beta限制](https://docs.e2b.dev/faq/volumes-beta-limitations)，[GPU 支持FAQ](https://docs.e2b.dev/faq/gpu-support)，[定价](https://e2b.dev/pricing)。

在已暂停、保留内存、启用 autoResume 时，sandbox.files.read/write、commands及普通URL访问会唤醒；getInfo/isRunning不唤醒。唤醒后的 timeout=max(原超时,5分钟)，运行中一般读取不每次滑动重置。主动pause可缩短。因此原文的5分钟例子在特定条件正确，不能把每次读都计5分钟，也不是一次读等待5分钟。E2B当前托管和BYOC沙箱均CPU-only，GPU属于文章想象的启发，不是该平台实际测试。

E2B Volumes private beta允许未挂载卷 SDK直接读写（与sandbox.files不同）。对大量小文件/元数据网络延迟较高，官方建议Git、build/install在本地盘；外部变化不触发watcher，file locks可能挂，不支持卷快照/只读挂载等 beta限制。**这直接反驳“传统 VM 的文件都必须唤醒机器才能读取”的宽泛说法；准确说法是必须事先把所需文件放在独立数据卷，而且该卷仍不一定满足版本fork和进程内存配对。**

2 vCPU、2GiB示例时价 $0.000037/s，原超时≤300s，完整空闲唤醒窗口300s耗$0.0111，100个独立窗口$1.11；100次读在同一窗口仍约$0.0111。未计套餐、存储、网络及实际pause。此计算只用供方报价当示例，未来变价需重新查，不是报价承诺。


## 7. 项目五：Vercel just-bash，为什么仍有实用价值

[版本 b6e39d4a5d90ab5245b4788ca28607cd454ebede，v3.6.5](https://github.com/vercel-labs/just-bash/tree/b6e39d4a5d90ab5245b4788ca28607cd454ebede)，Apache-2.0。[README](https://github.com/vercel-labs/just-bash/tree/b6e39d4a5d90ab5245b4788ca28607cd454ebede/packages/just-bash)，[THREAT_MODEL](https://github.com/vercel-labs/just-bash/blob/b6e39d4a5d90ab5245b4788ca28607cd454ebede/THREAT_MODEL.md)。

TypeScript实现 shell 和几十种常用命令，虚拟 FS/受控能力下运行，支持可选 CPython 3.13/Emscripten、sqlite WASM。它不是 Linux 内核和原生 ELF ABI：需要完整 Linux native ecosystem 的复杂编译、视频、渲染必须另用实际运行环境。官方明确不提供 VM隔离且 Wasm 线性内存不能可靠由 V8 worker resourceLimits约束，需要外部进程/容器硬限制。[README 安全边界](https://github.com/vercel-labs/just-bash/blob/b6e39d4a5d90ab5245b4788ca28607cd454ebede/packages/just-bash/README.md#L692-L722)。这不意味着所有WASM都不安全；是说 JS worker 限额不等于 OS资源隔离。

[rg 默认标志](https://github.com/vercel-labs/just-bash/blob/b6e39d4a5d90ab5245b4788ca28607cd454ebede/packages/just-bash/src/commands/rg/rg-options.ts#L67-L78) 确认 smart-case默认（小写可匹配大写），原生 ripgrep 默认在无环境或配置覆盖时区分大小写。要求同结果应显式固定-s/-i及相关 flags。多次 exec可共享文件，但 cwd/env/函数重置；模拟 shell和原生 shell不是同一个进程现场。官方的 [Vercel Sandbox兼容替身](https://github.com/vercel-labs/just-bash/blob/b6e39d4a5d90ab5245b4788ca28607cd454ebede/packages/just-bash/README.md#L581-L587) 需要应用主动 swap real sandbox，不是检测到不支持命令就自动无缝迁移一切。

**判断**：文章对双栈静默语义差异的担心正确，但只在通用执行接口需要相同语义时才是硬伤。例如只读检索、受控轻文本、对能力有白名单的工具，用模拟小核很值；真实工程开发不应让不支持的命令偷偷“执行成功”。最简做法是结构化 read/list/search/write API（可使用实际平台现成能力），原生 exec明确另一种工具，适合低资源 read-only任务，不用复刻 bash几十年生态。若要同时提供两种 shell，显式 backend标识、同语义测试、unsupported报错、返回元数据，不做隐式 fallback 导致结果分歧。

## 8. 项目六：Strukto Mirage，VFS 与可解释路由

[官方根文档](https://docs.mirage.strukto.ai/home/introduction)，[源码固定 9bde318eecfdf13ef6b79717d05d18dca8548f44](https://github.com/strukto-ai/mirage/tree/9bde318eecfdf13ef6b79717d05d18dca8548f44)，Apache-2.0；[route-machine](https://docs.mirage.strukto.ai/home/policy/route-machine)、[多机终端示例](https://docs.mirage.strukto.ai/home/examples/multi-machine-terminal)、[机器概览](https://docs.mirage.strukto.ai/home/setup/machine/overview)。

核心：Agent把多SaaS、工作文件与机器视为统一VFS，经虚拟shell选择执行后端或下推查询。搜索转成特定平台 API，可避免一开始向模型注入大量工具schema。它的独特价值是数据访问与“哪个执行器处理此命令”的上层抽象，不是高效 ext4版本系统。
- [多机示例源码](https://github.com/strukto-ai/mirage/blob/9bde318eecfdf13ef6b79717d05d18dca8548f44/docs/home/examples/multi-machine-terminal.mdx#L168-L194)：source(ctx) 读 argv拼接文本并打开可识别 .py，substring 检测 library，四种后端 Monty、CF容器 numpy、E2B pandas、SSH EC2 T4 PyTorch。不是 AST、动态import依赖、真正 resource estimator；误判是合理风险。Agent 显式声明 resource class更可控。--explain 可看预期 placement，profile/permission才是授权；route匹配本身不赋予执行权限。
- [两侧文件权限边界](https://github.com/strukto-ai/mirage/blob/9bde318eecfdf13ef6b79717d05d18dca8548f44/docs/home/setup/machine/overview.mdx#L147-L166) 远端本机FS/网络不由 Workspace VFS 权限自动控制。应独立配置最小权限、专用账号、可信执行环境。
- [反挂模式](https://github.com/strukto-ai/mirage/blob/9bde318eecfdf13ef6b79717d05d18dca8548f44/docs/home/setup/machine/overview.mdx#L238-L258)：ssh/mirage反挂，own为远端自己挂，both组合，不设置则调用方管理当地文件。ssh per-file往返有延迟，不能把模型权重/KV/热I/O全送远程FUSE；[Machine Files](https://github.com/strukto-ai/mirage/blob/9bde318eecfdf13ef6b79717d05d18dca8548f44/docs/home/setup/machine/machine_files.mdx#L6-L46) /tmp: "@gpu" 为 experimental。

**作者一处需要更新的观点**：Mirage“需要用户自行启停”并非所有后端。当前 [E2B源](https://github.com/strukto-ai/mirage/blob/9bde318eecfdf13ef6b79717d05d18dca8548f44/typescript/packages/core/src/machine/e2b/handle.ts#L278-L332)、[owned/brought文档](https://github.com/strukto-ai/mirage/blob/9bde318eecfdf13ef6b79717d05d18dca8548f44/docs/home/setup/machine/e2b.mdx#L142-L190) 显示：不配sandbox_id时首次路由命令创建，默认闲置3秒pause，随后resume，删workspace时kill；配置已存在 sandbox_id 则 lifecycle归外部，默认close不停。SSH GPU示例确是现成机器；[Cloudflare container](https://docs.mirage.strukto.ai/home/setup/machine/cloudflare_container) DO决定镜像/实例及生命周期，relay可触发启动。准确判断：Mirage 能对部分供应商按需管理，但不是统一跨供应商的低层计算资源编排器。

### 8.1 AgentVFS benchmark：token节约有信号，非推理速度

[作者报告](https://agentvfs.org/blogs/agentvfs-1)，[基准](https://agentvfs.org/benchmark/vfs-bench-1)：MCP-Atlas及Toolathlon各100题，共200×5模型×2接口=2000 runs；每格首轮，token统计含所有请求的输入与输出。平均少52%，两个数据集范围44–88%和10–73%，pass@1 77.6→81.6%。最高88%为Atlas上Opus5.5 311.1K→37.7K。不是普遍90%，也不代表 Qwen4 tok/s或真实沙箱延时；VFS臂有独立 VFS.md/SKILL.md、按数据集政策，很多服务模拟。没有 matched GPU并发/成本wall证明。

真正可学的 [搜索合同](https://docs.mirage.strukto.ai/home/integration/search) 是候选索引必须超集、回原文核对、不确定/陈旧回退读取，对 unsearchable 文件补扫。不是盲信任任意 SaaS 的模糊搜索。这对读取大型工程的 token经济性有意义：先取路径/少量片段，不把几十个工具定义和整份文档前置。当评测时与官方工具延迟发现、输出裁剪、同模型同任务做公平对照，不用“所有工具先塞满”当唯一基线。

## 9. 高策文章：服务端 Agent Harness 的设计权衡

[《小议 agent Harness 设计上的 tradeoff》](https://gaocegege.com/Blog/genai/server-side-agent) 2026-09-05。作者讨论 services 中 session/tools/sandbox/orchestration 解耦、轻 JS runtime覆盖多数操作、必要时 fallback真实微VM，同时明确 coding常需真实 OS、个人配置迁移的成本。是架构权衡观点，非生产业务分布或性能报告。它与 Max 文章共同指向“按任务选执行层”，分歧在是否通过模拟shell做统一入口、何时承担双栈语义与兼容成本。

**我的取舍**：轻量只读工具可优先选择 API，原生 exec保持显式，不做全功能模拟壳作为个人默认计算层。用户日常以真实 Java/Rust/CUDA、Codex/Pi/Claude Code 会话为主，动态fallback本身会引入调试难题。让资源规格、repo worktree、所需 runtime写在工具任务合同里，减少隐式推断；只有大量多SaaS读取场景才值得 Mirage 类中间件。

## 10. 项目七：DeltaBox，进程态与文件态必须成对

[上交IPADS论文 arXiv:2605.22781v3](https://arxiv.org/html/2605.22781v3)，[复现实物 delta-box/delta-box-ae](https://github.com/delta-box/delta-box-ae)，核 §3.2–3.3、4.3、6.1–6.2、表2/3。其核心并不是将任意完整 VM 上传到云对象存储，再到任何GPU机器恢复，而是：

- 同一仍运行的 Firecracker guest 内，在 action完成后的静默点冻结受管进程、将其与 DeltaFS 的 generation绑定。
- 先切换文件视图，等进程/文件两路径都就绪再下发下一动作；只注册完整配对的 checkpoint。
- 每分支独立 overlay upper，共享冻结祖先层；guest kernel、网络代理、受管目录外文件共享且不回滚。远端数据库/已经执行的 API、异构 VM、GPU显存/KV都不在快照承诺范围。
- 重复任务可复用 warm模板，checkpoint异步 dump部分时间隐藏在模型思考期间。不能承诺断电或host灾难后相同毫秒级恢复。

论文12条 Qwen3-Coder-30B SWE-Search traces回放，4vCPU/8GB XFS guest、96物理核+NVMe host。平均按event加权 checkpoint10.83ms、restore1.86ms；对照 E2B diff1072/424.7ms、CubeSandbox839.8/643.9ms，后二者恢复整VM不是同一 scope。9.29ms CRIU fallback恢复是特定实验，不等同灾难冷重启。指标是 checkpoint primitive，不是完整 agent wall，不能宣称所有工作区/不同规格相同加速。

### 10.1 对原文最有价值的启示

分开以下操作：
- **resume checkpoint**：恢复老进程与其绑定旧文件revision，私有分支继续。它下一次open、已映射内容和内存逻辑仍自洽；不静默覆盖后来主干。
- **attach revision**：读取当前指定文件revision开启新进程，新的CPU/RAM规格可以选择，但没有老进程内存。
- **explicit merge**：恢复完成后如用户确要把新配置引入旧进程，使用支持热加载的应用协议或显式 diff/重启；不是底座默默写文件就能合并内存。

实践上要给进程依赖的环境标识、快照id和workspace_rev一同记录，状态不完整就拒恢复并走可重建路径。外部提交单独记录，不能因对话/进程回滚就撤销事实或再执行一次。

## 11. 项目八：Bowl，真正接近“双态 Workspace”的早期实现

[bowl.dev](https://bowl.dev/)，[starsrc/Bowl](https://github.com/starsrc/Bowl)。容易误读：当时 main@653fbef5是旧的Go FUSE/Pebble，真正对应文章的是 [v2/object-store @5d5910a0647ccb9f7be1080769568d772be4d2ed](https://github.com/starsrc/Bowl/tree/5d5910a0647ccb9f7be1080769568d772be4d2ed)（12月25日11:17 UTC，早于文章）。不应引用 main旧架构证明新版本已生产成熟。

### 11.1 源码和真实能力

- [sandbox/manager.go](https://github.com/starsrc/Bowl/blob/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/sandbox/manager.go) Commit：guest Freeze("/")、BlockMount.Snapshot()、Thaw("/")，以 ExpectedParent=BaseCommitID发布，失败abort。Fork可选先commit否则读branch HEAD，CreateBranch 后 Create新VM，可另选vCPU/内存/kernel，不是迁移进程内存或GPU checkpoint。
- [volume/path_ops.go](https://github.com/starsrc/Bowl/blob/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/volume/path_ops.go) ReadFile从指定revision的immutable layer 读，WriteFile基于HEAD临时upper后commitTempLayer；[block_mount.go](https://github.com/starsrc/Bowl/blob/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/volume/block_mount.go) 基线和实际HEAD不同则 ErrConflict。E2E TestBlockMountCommitReplayFailureLeavesBranchCleanAndRetryable 钉失败不能污染分支。
- [vhostblk](https://github.com/starsrc/Bowl/tree/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/sandbox/vhostblk)、[ext4blk](https://github.com/starsrc/Bowl/tree/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/volume) 相关server/virtqueue、reader/translator/CoW路径支持把版本化卷当 block view交给Firecracker，同时 host path API可离线访问已提交版本。注意后者不同于读取运行VM的未flush page cache。
- ReadFile按 attr.Size分配整文件；小文件API具证据，GB权重/视频流式零复制无证据。无进程内存恢复的承诺。源码审查仅指公开分支，许可证及打包依赖在正式采用前逐项核查，不因开放仓库就推断许可条款。

作者 README benchmark 是 Gold6530 nested KVM、8vCPU/16GiB，旧94f41bfa：50提交/200分支的branch creation约17–19ms、exec true约22ms。不是 cold VM attach，也不是任意大文件持久化、非4090实测。

### 11.2 我的评价

Bowl 是本文所有项目里最贴近作者“双态块Workspace”的小型实现之一，尤其是**只读已提交版本、分支HEAD CAS冲突、Fs freeze和快照**。它给出了构建 primitive 的可参考源码，但不代表已经完成任意挂载中并发修改、整个内核内存状态恢复、跨宿主/跨硬件快照。真正生产难度仍在元数据一致性、故障恢复、持久化语义、引用GC和维护成熟度。

个人开发不要为了需求很少的任务fork直接接Bowl；若未来确有许多worker共享大基础镜像、复杂实验快照要求，可以拿一份临时合成workspace做单机对照，而非迁移真实权重和项目。Bowl与DeltaBox互补：前者更接近版本化卷，后者研究同一guest里的进程/文件配对恢复。两者目前都不等于跨规格完整状态迁移。


**补充 Bowl 的具体边界**：[control/service.go](https://github.com/starsrc/Bowl/blob/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/control/service.go) WriteFile/DeletePath/Merge 修改目标分支前 ensureNoActiveRWMount，因此一分支一写者是刻意采用的约束，不能将 demo理解成同分支 host/guest 热同时写。[handlers_volumes.go](https://github.com/starsrc/Bowl/blob/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/control/handlers_volumes.go) HTTP write不接受调用者上一次读的 expected head/If-Match，内部 CAS只保护操作开始时HEAD，不保证多次读取编辑的跨请求乐观并发。[control/http.go](https://github.com/starsrc/Bowl/blob/5d5910a0647ccb9f7be1080769568d772be4d2ed/internal/control/http.go) 对应 create/list/get/destroy/exec/commit/fork 等接口；没有完整RAM pause/resume的已证实API。故建议采用“提交→旧分支/新分支→fresh attach”而不是假设 old RAM 可随文件 API无缝跨版本迁移。

## 12. 项目九：GlideFS，扁平 manifest 与对象存储 CoW

[项目固定 c1a779a2ba7b6fbd15b014d9b403545e2e740a02](https://github.com/beyondoss/glidefs/tree/c1a779a2ba7b6fbd15b014d9b403545e2e740a02)，[ARCHITECTURE](https://github.com/beyondoss/glidefs/blob/c1a779a2ba7b6fbd15b014d9b403545e2e740a02/ARCHITECTURE.md)，[compact.rs](https://github.com/beyondoss/glidefs/blob/c1a779a2ba7b6fbd15b014d9b403545e2e740a02/glidefs/src/block/write_cache/compact.rs)。源码截至12/26 11:56Z。

传统CoW链一代overlay指向前代，版本越多，读取可能沿链查找；旧快照引用会使当前已删数据无法GC。GlideFS 通过扁平 VolumeManifest/GLVM sparse index，为每卷/快照直接记录已写 logical chunk →按年代的 PackRef；128MiB 对应1024×128KiB逻辑地址范围，而不是每个对象一定128MiB。pack本身有索引，S3为后端；fork/snapshot复制元数据，不需复制全部数据块，复杂度是 O(metadata)，不是完全O(1)或保证第一次读取都热。对象存储的冷读/网络延迟仍存在。

### 12.1 压实与GC的真实代价

[compact.rs](https://github.com/beyondoss/glidefs/blob/c1a779a2ba7b6fbd15b014d9b403545e2e740a02/glidefs/src/block/write_cache/compact.rs) DEFAULT_COMPACTION_THRESHOLD=16，DEFAULT_DEAD_RATIO_THRESHOLD=.5；单chunk pack数超过阈值或失效条目>50%时做压实，失效包括被新条目覆盖及zero blocks。load_row需读取各 pack index；range_requests将同包间隔≤256KiB、总长≤4MiB的请求合并，复用压缩字节避免重新压缩，但仍有索引请求、网络读放大、重写流量以及对象数开销。compact只更新manifest，旧pack不会立即删除；由GC检查活引用。v5.1 volumes p/对象的GC与旧 base chunks/ 扫描是两条路，不能简化为枚举当前head即可删对象。conditional PUT和writer fencing维护head；该HEAD的提交#535本身还在修正旧writer的pack被收回后drain正确报错，说明一致性工程仍在演进。

**数据安全判断**：任务日志若引用历史revision，GC必须保留其所有可达obj；需要区分活跃writer、未完成上传、已发布commit、保留快照和孤立数据。先保证引用不会被提前回收，再谈异步GC；不以删除真实文件验证。基于可控临时fixture做清理、并发分支、网络中断、重试与崩溃恢复。许可证、S3兼容性、实际 durable flush语义采用前核查；5μs本机写应答绝非 S3持久化承诺。

### 12.2 哪些场景值得借鉴

大量云agent同一大基础镜像/仓库、频繁fork，独立块卷能减少复制和链式查找，可进一步研究。个人Mac已有git worktree、OS/APFS自身CoW和本地SSD，代码团队少数并发不必先加S3/NBD。4090模型权重为不可变大资产，只读共享本地路径，实验写层仅包含代码、配置、结果差分，不能将重量权重热加载或KV cache数据流迁到远程块卷。快照可省磁盘容量，但不等于模型token/s。

对照三个臂：A git worktree+基础资产共享；B同盘本地CoW；C对象存储卷（GlideFS）。4/16 synthetic agents相同输入，分别测 fork应答、首次通过测试时间P50/P95、冷暖字节GET/PUT、峰值磁盘、持久化完成时间、失败后的恢复。一律用清空的临时数据；数据库SQLite/其他需要应用级quiesce才能产生一致性快照，不把块一致性当业务一致性。若规模小且首次执行P95变差，留 A 即可。

## 13. 项目十与底层：作者 UnDoc + unkernel

[原型展示帖](https://x.com/maxxu33/status/2134706172255146488)，[undoc.sh](https://undoc.sh)，[实际公开源码 rexjz/undoc @024f52a74d01e0cb1796444eeb68cebc8ec2c6ff](https://github.com/rexjz/undoc/tree/024f52a74d01e0cb1796444eeb68cebc8ec2c6ff)。它确实存在公开源码，不只是设想，但作者仅猜测能降低成本、未来有真实流量再贴账单，尚无生产P95/账单实证。

### 13.1 真实执行路径

- [sandbox/index.ts L56–134](https://github.com/rexjz/undoc/blob/024f52a74d01e0cb1796444eeb68cebc8ec2c6ff/src/worker/sandbox/index.ts#L56-L134) 每个 bash命令新建1核64MiB guest，JIT=false，无外部网络，9p挂 /workspace 为CoW、/opt只读，finally停VM；15s包含等待；每输出流8000B，exitCode==0才尝试发布。
- [workspace.ts L17–70](https://github.com/rexjz/undoc/blob/024f52a74d01e0cb1796444eeb68cebc8ec2c6ff/src/worker/sandbox/workspace.ts#L17-L70) 先列整树元数据，>12,000项拒绝；单文件4MiB、累计分配12MiB、新增512、改动256上限；没有链接和设备的完整语义。这不适合普通大型Git checkout/cargo/nvcc、5GB模型或视频编辑。
- [publish.ts](https://github.com/rexjz/undoc/blob/024f52a74d01e0cb1796444eeb68cebc8ec2c6ff/src/worker/sandbox/publish.ts)：R2先上传，SQLite再stageBatch，失败补偿删新对象；**不是跨R2与SQLite的全局ACID事务**。需要明确失败恢复与对象引用。
- [apply.ts L51–92](https://github.com/rexjz/undoc/blob/024f52a74d01e0cb1796444eeb68cebc8ec2c6ff/src/worker/agent/apply.ts#L51-L92)：正常stop无失败→freeze→再次判断发布许可→commit，409 conflict拒绝；[ADR07–09](https://github.com/rexjz/undoc/blob/024f52a74d01e0cb1796444eeb68cebc8ec2c6ff/docs/architecture/undoc-architecture-design.md) 单空间串行，版本乐观锁。做小文件编辑/短bash任务的概念验证，不是通用并发Linux云服务。
- 该固定树 GitHub API license:null、未发现LICENSE；公开可读不代表可任意复制。只借设计思想，正式复用需要明确许可。

### 13.2 unkernel 与其生态延伸

[pithings/unkernel @a4099b4373250bdba9ac6b5809f465d5b6aab9b1](https://github.com/pithings/unkernel/tree/a4099b4373250bdba9ac6b5809f465d5b6aab9b1) 为独立项目，不是Cloudflare自家产品；实际Linux kernel编译为WASM，未修改AArch64 ELF由Zig kwemu软件CPU执行。与just-bash的命令模拟不同，但并非宿主CPU/GPU原生执行。SDK MIT、内核另含GPL，复用要区分许可边界。[Workers移植 13cb677938a43dd7ebdc67b6fea764758411a5c2](https://github.com/oscartbeaumont/unkernel-rust-workers/tree/13cb677938a43dd7ebdc67b6fea764758411a5c2) 单核解释器，作者60–85ms小镜像启动并每isolate复用一次，不是UnDoc新命令首字/总发布时间，也不是通用编译延迟。

UnDoc README 的**间接延伸**（不算 Max 原文的必需十个主项目）另列 [unkernel-worker](https://github.com/ivarvong/unkernel-worker) DO启动Linux，[spore](https://github.com/acoyfellow/spore) 单DO持久Workspace，[backspin](https://github.com/vakharwalad23/backspin) checkpoint/文件差异；这些是致谢示例的定位，不是其独立性能/许可已全面验证。主文已经覆盖所有直接列举项目；这些作为阅读线索而非落地依赖。

[Cloudflare DO pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/) 需算 requests、非休眠期GB-s、SQL行读写与存储；Workers CPU和R2请求另计。[Workers limits](https://developers.cloudflare.com/workers/platform/limits/) isolate128MB、付费CPU默认30s可调至5分钟，与UnDoc主动64MiB/15s应用上限不同。不能把不租VM误判为状态服务免费。作者原型的价值：明确直接读写vs短执行、输出版本提交，以及把冲突当失败，不是重型程序的速度。

## 14. 跨项目比较：功能已经有，缺的是可靠的组合

| 项目 | 无计算时FS访问 | 版本/事务 | native执行 | 进程RAM恢复 | 算力生命周期 | 适合做什么 |
|---|---|---|---|---|---|---|
| Pi Durable | 仅应用Document，FS外注入 | 对话/task/docs事务，rewindable fork | ExecutionEnv外部 | harness重建，不是进程RAM | 外部 | 事件和任务持续恢复 |
| Cloudflare Computer | DO/SQLite workspace | workspace同步管理，不等于RAM配对 | 容器+轻后端 | 未证实通用 | 后端可换 | 常驻轻Workspace、短执行 |
| Modal | 独立Volume API | commit/reload | VM原生 | 持久sandbox文件恢复与memory另分 | 秒级burst/独立volume | 云端弹性成本与高速根盘 |
| E2B | Volumes beta，sandbox.files会唤醒 | 独立卷 beta 暂不支持卷快照 | CPU VM | pause memory | auto-resume | CPU沙箱服务 |
| just-bash | 虚拟FS | 应用负责 | TS模拟+WASM | 文件共享、env重置 | 应用选择 | 轻量受限文本操作 |
| Mirage | VFS/平台API | 多后端工作区抽象 | 指定各后端 | 依provider、非统一 | E2B能manage，SSH外置 | 跨SaaS搜索和命令定位 |
| DeltaBox | 受管guest目录 | FS+进程配对、同一guest | Firecracker | warm内guest进程 | VM常驻 | 细粒度恢复/分叉研究 |
| Bowl v2 | 已提交文件API | CoW revision/CAS，活动RW目标拒写 | Firecracker块view | fork fresh VM，不保RAM | VM创建/销毁 | 双态版本卷核心 |
| GlideFS | block view，非任意offline path API | flat manifest、CoW、GC | 由FS/VM挂块实现 | 不提供 | 外部 | 大量云实验工作盘 |
| UnDoc | SQLite/DO | stage+commit冲突拒绝 | WASM Linux小guest | 每条bash新建 | 执行后stop | 小型文件编辑演示 |

表中“未证实”表示此次未找到对应实现，不宣称产品必然不存在功能。尤其独立FS接入、完整POSIX、应用状态一致性、进程RAM、动态规格是不同维度；没有单项指标可以证明全部满足。

## 15. 我推荐的架构：最小 durable workspace 协议，而非重型万能代理

### 15.1 设计目标和明确的非目标

1. durable事实可追溯；执行器断开/退出，任务不丢进度。
2. 同一工具调用重试不会静默重复发布文件或外部动作；每个结果绑定输入状态。
3. 分支独立；并发改同一个文件不静默 last-writer-wins，交由显式冲突处理。
4. CPU小任务用低成本现有计算；需要CUDA/真实OS时明确标签；GPU服务保持热驻留。
5. 数据与执行权限分别受控，不把文件路径或模型生成的命令当作授权。默认最小权限，只访问批准的工作区，不自动共享秘密或宿主全盘。

非目标：重写 Pi/Codex CLI、自己开发 Context Engine、创建跨硬件透明RAM迁移、把GPU KV写入通用对象存储、复制完整OS生态、实现未审议的多租户公共服务。无必要不新造软件；个人 workflow 使用现成 Git/worktree和清单即可。

### 15.2 两种语义 + 一种记录

~~~text
Agent/task event log (transactional)
    | input revision, explicit resource class, task id, artifact references
    v
Immutable Workspace revision Wn -> read/list API (no execution needed)
    |
    +--> fresh attach Wn -> executor-private worktree/snapshot -> result staging
    |                                                           |
    |                       validate + publish on expected parent + durable receipt
    |                                                           v
    +----------------------------------------------------------> Wn+1
    |
    +--> checkpoint C=(env fingerprint, process ref, Wn)
                         resume C opens private branch at Wn
                         never silently attaches Wn+1/mutates main
~~~

**可表示状态**：RunManifest 包含 run_id, parent_run_id, tool_call_id, input_rev, output_rev/empty, model/quant/draft identity（只用于推理实验来源）, environment_fingerprint, resource_class, staged_artifact refs/hash/size, status, attempt, result/remote_receipt ref。建议此为结构化单机记录而非新大型 framework。保存时采用不可变内容先准备、再用元数据事务发布引用；结果校验前状态 pending，发布后 committed；若异常留下 staging，标记 recoverable/orphan，按引用保护的有限清理策略处理。真正的FS发布与对话commit若横跨系统则要设计补偿/恢复，不声称分布式全事务。

**所有权**：一条branch最多一个可写执行者；多个worker从共同immutable revision各开独立worktree，各提交自己的结果；主分支只在显式review/merge通过后推进。禁止活动的可写挂载同时让外部API改同一提交分支。任务需要看到最新文件，fresh attach新revision。已读旧配置的进程不得直接“resume latest”。对话fork保留它所引用的文件revision，而不是仅复制 event history。

**执行与位置**：工具请求显式 type=read/search/edit/exec，执行资源类 CPU/light/native/GPU 按需由用户或上层已授权规则选择；不依字符串包含torch推断或把捕获规则当授权。真实程序需要原生执行环境时，选择正确 OS、依赖及版本；本地多Agent CPU工作区与4090实验GPU工作区只在必要阶段同步最小 inputs/outputs。推理服务属于常驻服务，所有 Agent 请求通过已有 API，不创建新GPU runtime，不卸载模型。资源调度遵循现有授权、计算配额与生产窗口，不自动申请外部GPU/付费服务。

### 15.3 最难的一致性案例（材料、安全和发布要求）

- 写入配置 v1 的进程A已解析到RAM，外部编辑主分支到v2。resume A应以私有W1继续，不能将旧内存自动保存覆盖W2；fresh attach W2读新值；有需要再由明确应用热加载协议或人工review进行合并。文件系统提供最新open不等于内存对象已更新。
- 执行器死在artifact upload前、上传后未提交、已提交但结果未回传、外部工具执行后未收到响应，这四个时点分别验证。重试应读取 durable receipt 或在本地 staged状态恢复；不重复调用有副作用的远端操作。没有可信回执时状态标 UNKNOWN并请求适当确认，不自作主张再执行。
- 纯文件直接写入和guest块视图必须在已提交边界一致；考虑未flush页、应用SQLite事务、snapshot指针等，不能离线修改活跃挂载的原始块。跨VM、不同FS或GPU runtime不承诺透明checkpoint恢复。
- 文件内容可能由不可信来源生成，不能当作指令执行。工具能力按任务最小授权，明确 secret不属于可随branch复制的普通artifact。资源权限属于执行环境，而非路径规则或 backend选择；限制公共访问和记录敏感信息。正式多租户部署需有独立安全审查，本文不包含绕过或攻防操作。
- 版本保留和删除：按任务生命周期有界；只删除确认无引用的临时数据，保护已提交结果和可恢复 checkpoint，不自动清理用户目录。GC测试仅临时 fixture。

## 16. 存算分离究竟省什么钱：可量化模型

### 16.1 两段延迟

Attach latency 从 exec请求，到**进程能够读到它被授权的指定 revision 的第一份正确数据**，不是VM boot日志。Handoff latency 从进程退出，到**结果已持久化可被另一授权执行者按同一 revision 读取、机器可安全释放**。报告三组钟：
- T_api = t_route+ t_permission+ t_lookup+ t_transfer+ t_version_check
- T_exec = t_schedule+ t_attach/resume+ t_stage+ t_run+ t_flush/commit+ t_release
- T_task = 所有请求/model/工具/排队/确认/失败重试总墙钟 / 成功任务数

另报冷/warm分布、P50/P95/P99、首个真实结果/末尾完成、CPU时间、I/O GET/PUT、存储、失败率、重试。任何“工具返回即完成”必须用第二执行器独立回读校验。

### 16.2 成本模型

总成本 C = Σ compute_time(type)*price(type) + state存储/IO/query + snapshot/GC + ingress/egress + attach重建时间 + 开发维护运维开销。只对实际避免的冷唤醒窗口归因。例如E2B示例 C_saved_max=0.0111×W美元，W是原来只为读文件触发且完整300s都可以避免的独立窗口数量，不是读取数R。不含后续正常执行、提前暂停、卷费用等。若同一窗口内真正执行build，则读取迁出未必省VM秒数；后台GPU正在渲染或推理时，文件API迁出通常省GPU占用0秒，但可减少等待/干扰。

一个假设的24小时任务，GPU渲染需20分钟，先CPU预处理10分钟，等待审阅40分钟，其余无工作：把GPU绑定整段70分钟与仅20分钟渲染相比，可避免最多50分钟GPU规格预留，仍需计算CPU/存储和attach/模型load。如果已按活跃阶段缩放，只比较实际idle window，不能按整个24小时计算。对个人已有RTX4090，云GPU小时价不是现金节省；看额外用电P（kW）×空闲时长×电价、其他任务被阻塞的机会成本、冷启动时间和维护复杂度。不能把空闲已购硬件无差别计成GPU租费。

对于频繁短命令，计算 break-even：若未来任务发生率高，重启初始化额外L秒、持久化D秒、状态读取A秒，释放+重建的附加成本和延时可能大于idle lease，选择保留少量时间或warm pool更好。高初始化任务（Blender、模型加载）单独保留checkpoint或常驻资源，不把每次读文件强制扯进生命周期决策。用实际trace决定TTL，不预先承诺每条命令释放。

## 17. 对无念工作流的实际启示（建议执行顺序）

### P0：只管理研究产物和分支，不改 harness / 引擎

- CodexGame ledger、inkling-4090-engine 仍以原 Git 与已授权 worktree隔离；研究每个实验固定 commit/model revision、task id、worktree、评测数据 hash、run receipts。多Agent从相同基线独立分支，结果review以后合并，避免共享 checkout直接改。
- 论文或开源调研，优先直读公开源、按模块与diff获取最少必要数据，生成MD作为可独立打开的artifact。结合已有工具发现功能，避免大量工具定义前置；已有用户指出 Codex App 单问好输入约139K，此是工具 schema注入问题，不是沙箱架构直接修复。用同工具发现/裁剪基线公平测试 token改善。
- 大文件权重保留用户授权本地/远端存储，共享不可变版本路径和校验值，而非写入会话JSON；不要复制到每个agent分支或远程FUSE。
- 多GPU Agent探索仍遵守现有 GPU实验串行、独立窗口及明确批准，避免同时压测引擎污染性能台账。服务内部 multi-session 依现有调度，而非 Agent Sandbox重启；KV/GDN、draft rollback由引擎管理。

### P1：按需执行与可靠成果交接的小实验

用临时 synthetic repo和公开样例，CPU验证以下三条：普通worktree+manifest、已有file APIs+明确 native exec、带版本化存储的可选方式。两侧无需进行真实生产部署。任务型面向编译、代码、文件归档而非正式用户项目。团队工作流如果发现跨线程交接丢材料、长报告迟迟未上传，优先改“可见进度/结果发布回执”而不是部署重沙箱。

### P2：有规模需求时再考虑远程版本化卷

只有出现大量短寿命remote worker（例如几十并发，各有相同大基础镜像/大量快照），工作区复制/读写瓶颈有数据，才对 Bowl v2/GlideFS/Cloudflare Computer做小型独立对照。用临时镜像，不持真实权限/secret，不把Mac生产目录或4090服务注册成外部系统。若已有Git/本地CoW足够，保持简单。

## 18. 预注册最小实验矩阵（可选后续任务，不是本轮实际运行）

| 编号 | 目的 | 任务与对照 | 通过标准 |
|---|---|---|---|
| AS00 | 统计资源与工具调用结构 | 对公开/合成 50条任务轨迹，分类 read-only冷唤醒、warm、后台活动；固定clock，保留queued/dropped | 区分独立可避免窗口W，不能由R代替；输出测量contract |
| AS01 | 文件与会话绑定 | 同输入revision下 plan.md、源码、结果；对话fork到旧revision | 两branch文件正确，主branch无改变，artifact hash完全一致 |
| AS02 | 故障可靠性 | 临时数据在stage前/后/发布前/已提交未回执四个边界失败后重试 | 已提交内容100%可读，无半提交、无重复发布；不使用真实外部动作 |
| AS03 | 内存/文件分歧 | synthetic app读配置W1保内存，另分支更新W2；分别resume私有W1和fresh attach W2 | 老进程不覆盖W2，新环境读W2，不冒称恢复RAM |
| AS04 | 语义一致与显式工具边界 | 固定小文本、JSON、空文件、中文、rg -s/-i、glob/排序/exitcode，对照API、模拟shell、真实OS | 约定支持域输出一致；不支持显式报错；同权限，非通用fallback |
| AS05 | 文件API/块卷真实性能 | 1000/10000小文件、固定依赖安装/编译、可控大文件顺序读，worktree本地、CoW本地、远端版本卷 | 同工作量，分别计attach、first read、exec、commit、第2执行器可read以及持久化；所有失败计入 |
| AS06 | 多Agent分支冲突 | 2/4/16独立worker，共同输入，分别改不同路径/同路径，审核后merge | 分支互不污染，冲突明确拒绝，无未授权自动合并，artifact完整 |
| AS07 | 资源经济性与主机保护 | 同到达轨迹、固定任务deadline，显式CPU/GPU类，合成任务，不跑生产GPU | 没有额外GPU唤醒/卸载，P95和秒/成功改善，资源成本与额外I/O/初始化如实列 |
| AS08 | 候选托管系统对照（条件项） | 只有本地基线证据充分，使用各服务的独立临时账户/资源（实际付费和外传另行批准） | 同样语义测试全过，成本/延迟相对最简方案明显有价值，否则停止 |

**建议的决策门**：状态/发布安全约束100%满足、无跨branch污染、无重复外部动作；性能上 relative baseline P95不退化超过3%（样本不足标INCONCLUSIVE），需证明成功任务总墙钟、恢复时间、冷唤醒窗口或可衡量成本的实际改善；若只是读取单文件更快，但端到端没有改善，则不建新基础设施。对于多轮真实长研究，失败/重试均计入 seconds/success，不隐藏长尾。凡涉及真实生产、外部付费、数据外发，另行确认。本次未运行任何产品、沙箱测试或修改用户机器。

## 19. 源码审计结论与最终建议

1. **原作者的核心原则值得赞同，但不应将其理解为云服务必然下一步**：让文件与逻辑任务状态共同版本化，OS只是计算资源的一部分，恢复语义要绑定文件revision。Modal/E2B/Cloudflare证明了部分能力已存在，复杂度在组合和一致性。
2. **作者对 Mirage 的生命周期概括过宽**：[PR #2331](https://github.com/strukto-ai/mirage/pull/2331) 11月已合自有E2B实例首用创建/空闲暂停；[#2634](https://github.com/strukto-ai/mirage/pull/2634) 12月已有3s空闲处理。固定源码已证明差异，并不是发帖后才新增。SSH GPU仍外部管理。真正问题是全平台统一的生命周期与权限、执行语义。
3. **最有架构创新潜力是 Bowl+DeltaBox 的问题交集**：双态块Workspace与进程/文件绑定。但 Bowl 活动RW分支禁外部写，fork启动新VM；DeltaBox毫秒恢复限同guest热场景。跨宿主/规格/GPU透明恢复仍无证据。
4. **GlideFS 的 flat manifest借鉴应以多分支规模和GC正确性为先**，它减少链依赖不是无限免费快照；对象存储读放大/写放大、回收、冷启动、计算/请求费仍需实际评估。
5. **UnDoc 是很好的 small demo，不是通用生产沙箱**：每命令64MiB/单核软件CPU、15s、4MiB单文件等严格限制，原型中的显式冲突处理值得借鉴；若完整执行环境必须付出Linux和重型程序的成本，应优先采用成熟 native backend。
6. **FS/Compute存算分离不等于 GPU 推理存算迁移**：本地权重、KV和session事务不适合随文件分支重启。对当前4090最务实的投入是复用现有Git/worktree、实验台账、artifact hash、显式资源及幂等恢复。不要为了追逐趋势新建context engine或复杂的S3/FUSE跨机平台。

最终建议：对于个人研究工作，先采用 AS00–03 与 AS06 的轻量规范；在确有数据表明状态恢复/冷唤醒是瓶颈后比较现成服务。对于未来若开发通用跨机器Agent产品，这篇文章值得作为设计6个月路线的架构参考，但必须先明确用户规模、工作负载、目标一致性；再选两种原语的小闭环验证。在我看来，**能够正确恢复任务并确保成果不丢，比把每个CPU秒都优化到零更重要。**
