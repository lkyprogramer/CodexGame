# GitHub 交接索引 · 2026-12-28

[接管总览](../4090-Handoff-20261228.md) · [第五批 CPU 任务](CPU_Fifth.md) · [1226 研究路线](../1226/README.md)

按 **分支取代码，按提交复现实验**。下表是交接时点的 Git 对象。短号链接均固定到完整提交。引擎有 30 条相关分支，CodexGame 有 7 条，另有持续更新的 [4090-report](https://github.com/lkyprogramer/CodexGame/tree/4090-report)。单项与组合有重叠，不要把所有分支依次合并。后续新建工作树从远端分支或固定提交开始，不依赖旧工作树中的未跟踪文件。

## 1　选择正确起点

| 要做的事 | 下载哪个版本 |
|---|---|
| 继续 01–05 的主机侧改造 | `inkling-4090-engine` 的 `codex/q4-stack-20261227`。四批源码首次组合提交为 [8e333f6](https://github.com/lkyprogramer/inkling-4090-engine/commit/8e333f60812239053f992b340469dc02d0a8c413)，后一提交补入已测依赖锁 |
| 接管在途流式实验 | 引擎 D 和 E，另取 [ABBA 现场源码](https://github.com/lkyprogramer/CodexGame/tree/ddd36ed84c236ddf96523563c169d78d2a3c591b/projects/research/1228/abba_snapshot) 与 [12 份分析脚本](https://github.com/lkyprogramer/CodexGame/tree/ddd36ed84c236ddf96523563c169d78d2a3c591b/ledger/tools/q4/results/q4_abba_20261227)。不使用第四批的可执行文件 |
| 复查第四批窗口 | 下表 preview、control、trials 和 [冻结脚本](../1226/q4_window/README.md)。先读[交接约束](../4090-Handoff-20261228.md#window)，原交接约定已变化 |
| 复查某一项为何这样写 | 选择第 4 节单项分支，按其父版本做差异。前三批有以旧主线开发的分支。适配后的代码以四批组合为准 |

在新的本地副本中按需获取。以下只下载源码，不构建、不启动服务。

~~~sh
git clone --branch 4090-report https://github.com/lkyprogramer/CodexGame.git
git clone --branch codex/q4-stack-20261227 https://github.com/lkyprogramer/inkling-4090-engine.git
git -C CodexGame fetch origin
git -C inkling-4090-engine fetch origin
git -C inkling-4090-engine rev-parse HEAD
~~~

已有仓库先看 `git status` 和 `git worktree list`。旧审阅线程的四份快照使用独立索引生成。原机器上同名本地分支仍可能指向旧父提交且有未提交文件。按 `origin/codex/…` 和下表链接核实，不要用旧本地分支覆盖远端。

## 2　引擎审阅与 ABBA

| 引擎分支 | 固定提交 | 归属 |
|---|---|---|
| `codex/p1-fixes-20261226` | [`a997255ad1`](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378) | A · P1，R01–03，已进主线 |
| `codex/p23-fixes-20261226` | [`ebb983aea0`](https://github.com/lkyprogramer/inkling-4090-engine/tree/ebb983aea0a6ec027587de37315880430cdd9d32) | B · P2/P3，R04–19，已进主线 |
| `codex/inkling-pr-batch-20261227` | [`37de801c00`](https://github.com/lkyprogramer/inkling-4090-engine/tree/37de801c00985a90e1bd973797a61365aad85c10) | D · #32–55 的合并基线，交接时等于 origin/main |
| `codex/stream-local-20261227` | [`a9304d459e`](https://github.com/lkyprogramer/inkling-4090-engine/tree/a9304d459e90776bdcb3b2cb7af46e8234eba437) | 早期参考，未验收，不用于主比较 |
| `codex/abba-f-20261227` | [`2df0b9d53b`](https://github.com/lkyprogramer/inkling-4090-engine/tree/2df0b9d53b41abe221d8329d9a171da982a544a9) | C · 基于 B 的 200 ms 版本，停顿移到后段，未过门 |
| `codex/abba-integrated-20261227` | [`2933b1f8a0`](https://github.com/lkyprogramer/inkling-4090-engine/tree/2933b1f8a072552055877edb79e32ddade55ef94) | E · 基于 D 的 384 ms 版本，保留现场三个源码文件，GPU 验收待重做 |

[事实] E 的首份本地快照 [1d4eb1a](https://github.com/lkyprogramer/inkling-4090-engine/commit/1d4eb1a7196f8f984b477df8d24bfa06e84cafb0) 与现场差异仅为测试中一条迭代器表达式的格式。最终分支按现场换行保存。`new/changed.sha256` 记录三个相对 D 的修改文件。重建 D/E 共同使用 [ABBA 的 Cargo.lock](https://github.com/lkyprogramer/CodexGame/blob/ddd36ed84c236ddf96523563c169d78d2a3c591b/projects/research/1228/abba_snapshot/new/src/Cargo.lock)，SHA-256 为 `e89138073b7497e542603cf279fcfea82597ca5edd8af5929c61251df55bb3fe`。旧队列有两个已知问题，仅留作复盘。

## 3　组合与可复建的第四批源码

| 引擎分支 | 固定提交 | 用途 |
|---|---|---|
| `codex/q4-stack-20261227` | [`905f2e53a2`](https://github.com/lkyprogramer/inkling-4090-engine/tree/905f2e53a26ba680b1059b757db34178c42d9e0c) | **后续 CPU 改造起点**。四批合并适配，含 Cargo.lock。不得作为第四批单因素对照 |
| `codex/q4-window-preview-20261228` | [`1549433728`](https://github.com/lkyprogramer/inkling-4090-engine/tree/1549433728a53955da844ff1777e8ecbaac34fd2) | 窗口预览版，主线加配置导出 |
| `codex/q4-window-control-20261228` | [`ec86b0b071`](https://github.com/lkyprogramer/inkling-4090-engine/tree/ec86b0b0719da2b77b5bfbfef1690c517447ffa9) | 窗口基础版，加提交归属、资产和准入等基础改造 |
| `codex/q4-window-trials-20261228` | [`6cdbc4a9e1`](https://github.com/lkyprogramer/inkling-4090-engine/tree/6cdbc4a9e19e8bc025c0caad293c736e60548687) | 窗口试验版，两个优化默认关闭。正式对照只切换单个变量 |
| `codex/q4-window-fourth-20261228` | [`15aba9562a`](https://github.com/lkyprogramer/inkling-4090-engine/tree/15aba9562a282d354ab3ff9adef6e13acc7c48d7) | 独立六项第四批，含离线统计工具，单独做主机回归 |

[事实] 用 Git 内容指纹对照 4090 已有源码和锁文件。上述顺序依次为 544、523、528、528、529 个文件，分别对应第四批 `q4-stack`、第三批 `q4-effective-pr`、第四批 `control`、`trials`、`fourth`。忽略 Git 元数据、构建目录与 Python 缓存。五份树的 Cargo.lock 均为 `8721f56b277705c00a70d6671768321e44c28f40e873109b6f873d50e30c9e4e`。锁文件与 ABBA 不同。源码相同仍须独立核实可执行文件及实际命中。

## 4　引擎单项分支

| 引擎分支 | 固定提交 | 批次与改动 |
|---|---|---|
| `codex/q4-pool-20261227` | [`c881b6d56c`](https://github.com/lkyprogramer/inkling-4090-engine/tree/c881b6d56c630bfade514c30dca3b3ac6ddbccbf) | 1 · 根据实槽切分、池预算与检查点计算准入 |
| `codex/draft-taps-20261227` | [`a497d22991`](https://github.com/lkyprogramer/inkling-4090-engine/tree/a497d22991951c2289f10b5d2c9276885ce46863) | 1 · 原生 Inkling、DSpark、DFlash2 草稿取层检查 |
| `codex/exp-identity-20261227` | [`4a3657622e`](https://github.com/lkyprogramer/inkling-4090-engine/tree/4a3657622ef1cfd377ad457466a3c021aac01209) | 2 · 冻结计划、观察各臂身份、ABBA 一致性 |
| `codex/q4-stalls-20261227` | [`69a5fee0dd`](https://github.com/lkyprogramer/inkling-4090-engine/tree/69a5fee0ddfc3ca89e91c88ed6dddc468fa869c0) | 2 · SSE 文本停顿和主机事件重叠分析 |
| `codex/q4-residency-20261227` | [`c2d6806789`](https://github.com/lkyprogramer/inkling-4090-engine/tree/c2d680678998f7c3b453d0dbc3aa76df3c59781b) | 2 · 回迁和换页模拟，父版本为 008dbe8 |
| `codex/loop-visits-20261227` | [`a1e185f6f6`](https://github.com/lkyprogramer/inkling-4090-engine/tree/a1e185f6f6392d2c31777f6230d565dd359fb07c) | 2 · Inkling R1/R2/R3 的访次、特征与状态槽检查 |
| `codex/q4-iq-planes-20261227` | [`5c20d31c71`](https://github.com/lkyprogramer/inkling-4090-engine/tree/5c20d31c711f99cf4b764cef12cce53597de99e2) | 2 · 预填 qa.h、qx.h 的可选省写，来自 #35985 的启发 |
| `codex/q4-effective-20261227` | [`e8c14429a7`](https://github.com/lkyprogramer/inkling-4090-engine/tree/e8c14429a76dd1610a709232a36a37b1bc7c7399) | 3 · 旧基线的预设备配置导出 |
| `codex/q4-effective-pr-20261227` | [`ef1d40bbbc`](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef1d40bbbc1ad944909b44f5df276fdd8313124c) | 3 · 新主线的预设备配置导出，另见带锁的 preview |
| `codex/q4-pool-inspect-20261227` | [`22d24de5ce`](https://github.com/lkyprogramer/inkling-4090-engine/tree/22d24de5cee502cccada6f65f0aacf6541043398) | 3 · 配置驱动的页池、启动与回迁估算 |
| `codex/q4-kept-replay-20261227` | [`05d9b6b6a1`](https://github.com/lkyprogramer/inkling-4090-engine/tree/05d9b6b6a1e1efd78a7bbe568af033e4840fa0d8) | 3 · 同槽 QSA 读取重叠、历史选块覆盖 |
| `codex/q4-qsa-all-20261227` | [`ead1277e94`](https://github.com/lkyprogramer/inkling-4090-engine/tree/ead1277e945494933e7cb8c415f99be187ff3aa5) | 3 · 短历史全选行省打分，默认关 |
| `codex/q4-tap-skip-20261227` | [`4e38c7b4b1`](https://github.com/lkyprogramer/inkling-4090-engine/tree/4e38c7b4b1e530da748c9c41d4dbec8c0e4f6b88) | 3 · 跳过无消费者的草稿特征复制，默认关 |
| `codex/q4-assets-20261227` | [`948e5bada3`](https://github.com/lkyprogramer/inkling-4090-engine/tree/948e5bada3b698156abd6f878116d5e4b54dac3d) | 4 · 目标、草稿、词表与资产元数据检查 |
| `codex/q4-share-owner-20261227` | [`bec4c60d32`](https://github.com/lkyprogramer/inkling-4090-engine/tree/bec4c60d32ec996cd3a74f1fdd2391082fd01768) | 4 · 合批验证结果绑定原成员与提交事务 |
| `codex/q4-start-plan-20261227` | [`5f26a11511`](https://github.com/lkyprogramer/inkling-4090-engine/tree/5f26a11511f4a3419e5eb5d71b23f66abf319ee0) | 4 · 调度准入选择和模拟器使用相同判定 |
| `codex/q4-round-coverage-20261227` | [`f8d7881cd3`](https://github.com/lkyprogramer/inkling-4090-engine/tree/f8d7881cd3d199d11234249373827a3bb9cb4855) | 4 · 分离合批参与、接受、截断、保留 |
| `codex/q4-pf-last-20261227` | [`927a026edd`](https://github.com/lkyprogramer/inkling-4090-engine/tree/927a026eddfe0ca27577b9b76d1c3a16049de020) | 4 · 末层仅推进状态，默认关 |
| `codex/q4-greedy-read-20261227` | [`78211dff3c`](https://github.com/lkyprogramer/inkling-4090-engine/tree/78211dff3ce09839ea058ae823560db0d97b99fa) | 4 · 合批贪心回读提前，默认关 |

## 5　CodexGame 研究和验证分支

| 研究分支 | 固定提交 | 用途 |
|---|---|---|
| `codex/p1-receipts-20261226` | [`8ad9cf9dba`](https://github.com/lkyprogramer/CodexGame/tree/8ad9cf9dba1b552e9431b95542a03affc3baf6d3) | 已发布的 v522 P1 记录 |
| `codex/p23-receipts-20261226` | [`13a21e3260`](https://github.com/lkyprogramer/CodexGame/tree/13a21e3260a0677029fbbab1b5de01c92f5dfca6) | 已发布的 v523 P2/P3 记录 |
| `codex/taskbench-preflight-20261227` | [`fda69e7715`](https://github.com/lkyprogramer/CodexGame/tree/fda69e7715700def64151bbf979fd087da6653b1) | 首批代码、预检和清单，已合入报告 |
| `codex/hkv-research-20261227` | [`f0589d874b`](https://github.com/lkyprogramer/CodexGame/tree/f0589d874bccd944453b2a60a85695ad51757d35) | 第三批、HorizonKV 与四份旧方案增补，已合入报告 |
| `codex/q4-fourth-20261227` | [`472a01db6b`](https://github.com/lkyprogramer/CodexGame/tree/472a01db6b4d168ecf804ad4faac53988ed19e26) | 第四批验收和负载覆盖，已合入报告 |
| `codex/q4-handoff-20261227` | [`c0ec00ba1e`](https://github.com/lkyprogramer/CodexGame/tree/c0ec00ba1e41aa93268ddabfd593665a5a070fca) | 第四批已冻结的窗口脚本、测试和旧执行单，已合入报告 |
| `codex/abba-g-20261227` | [`ddd36ed84c`](https://github.com/lkyprogramer/CodexGame/tree/ddd36ed84c236ddf96523563c169d78d2a3c591b) | 独立历史快照，基于 v523，含现场编排源码和分析脚本，未并入正式台账 |

报告分支包含第一、三、四批的详细记录和第二批的[汇总](../4090-Handoff-20261228.md#batches)。ABBA 分支保留历史脚本和构建输入，刻意隔离尚未验收的结果。脚本会引用特定目录、端口和环境，部分可操作实验进程。禁止从快照一键重放。权重、二进制、生产配置、请求响应、任务内容和运行中租约不进入 GitHub。
