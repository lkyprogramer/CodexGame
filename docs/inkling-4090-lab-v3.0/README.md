# Inkling-2-Mini × RTX 4090 自有引擎实验室 v3.0

**版本：3.0.231 · 2026-12-07（Asia/Shanghai）。v3.0.169 起主线重心转向 Qwen4-35B-A3B 接入，见 [Qwen4 接入评估](research/20261204/qwen4-review.md)。本包是设计与执行输入；P0 与 T07–T14 已在 4090 上执行，结果见 [07](docs/07_tasks.md) 的执行记录。v3.0.7 按用户的研究评审核实后修订了验证口径、任务与研究设计；v3.0.14 并入方案 10（新增 T22–T25、R11–R13）；v3.0.17 并入方案 11（新增 T26–T31，评估 GSQ-RCO 资产后不替换 A1）；v3.0.19 核实并编排方案 12（新增 T32–T36、R14）；v3.0.20 完成 T27、T26、T25 长上下文、T28、T32；v3.0.21 并入方案 13、MTB 方案与 TensorFold 等外部调研（新增 T37–T47、K12–K17、R15，T33 暂缓）；v3.0.22 起按新顺序执行（T41、T42、T43、T45、T46 PASS；DFlash2 + DSpark 按长度切换，T43 Phase 2 沿 T21 协议的混合负载 257.6 tok/s；decode ≡ verify，投机输出与无草稿逐 token 相同）；v3.0.28–v3.0.31 完成 T44、T48 外部方案核实与 K18 第 1–3 步、更正 `spec-generate` 计时；v3.0.32 核实 5 份外部方案（新增 K19、T50–T52、R16）；v3.0.40 核实 2 份外部方案（新增 K20–K23、T54–T58，M1 修正），见 [CHANGELOG](CHANGELOG.md)。**

## 目标

用单张 RTX 4090 和自有 Rust/CUDA 引擎，在给定时间与显存预算内正确交付更多任务。固定三遍的 A1 提供数值与执行基线，变深度、训练及量化产物用独立任务对照。现阶段聚焦单活跃会话、最高 200K。工程与模型实验的取舍、29 现场证据和下一轮验收见[综合研究总方案](STRATEGY.md)，多轮协议（T59）、任务验收（T60）和 RoCoKV（T61）的状态见[执行台账](docs/07_tasks.md)。[T63](docs/07_tasks.md#t63-foundation) 排入一个人可完成的零 GPU 底座交付，复用 T62 的逐项回执和 T60 的真实任务夹具。

## 已确认的决策（用户，2026-11-26）

| 决策 | 内容 |
|---|---|
| 自有引擎 | fork **Astral**（Rust 主机侧 + 手写 CUDA，Apache-2.0），在 4090（sm_89）上移植和扩展 |
| 编译工具 | 在 hhtele 用户目录安装新版 CUDA 编译工具（12.8），不用系统的 12.3 |
| 模型 | 先用量化 GGUF（unsloth `Mainline_Support/UD-Q4_K_XL`），原生 checkpoint 只取分词器和 DSpark 草稿器 |
| 驱动 | **绝对不动驱动**；任何可能触及驱动的步骤先停下通知用户，见 [02](docs/02_site_and_safety.md) |
| 底座 | 放弃 v2 的 Atomic 路线；上游 llama.cpp 只作数值参考 |

## 四层分工

| 层 | 实现 | 作用 |
|---|---|---|
| 自有引擎 | Astral fork（分支 `inkling-4090`） | 主力：移植、观测、循环实验 |
| 参考 | llama.cpp mainline b12751（同一 GGUF）；HF transformers `inkling2_loop`（语义） | 判定数值对错 |
| 速度参照（可选） | tqllm 精确模式（Docker）、Xolotl、atlas-ingine | 只看 4090 上能做到多快，不维护 |
| 业务对照（可选） | 生产 Strata 新版 + SQ-20 包 | 与现 Qwen3.8 在同一套 Pi 任务上比较 |

外部研究引用的来源、数值输入、回执及更新规则位于[共享语料目录](research/corpus/README.md)。

## 阅读顺序

1. [AGENTS](AGENTS.md)：执行合同与红线。
2. [00 总计划](docs/00_plan.md)：第一性原理、阶段、门槛、停止规则。
3. [07 任务](docs/07_tasks.md)：唯一的任务清单与依赖；[08 手册](docs/08_runbooks.md)：命令。
4. 按需：[01 模型](docs/01_model.md) · [02 现场与安全](docs/02_site_and_safety.md) · [03 引擎调研](docs/03_engine_landscape.md) · [04 Astral 移植](docs/04_astral_fork.md) · [05 验证方法](docs/05_validation.md) · [06 循环研究](docs/06_loop_research.md) · [09 来源](docs/09_sources.md)。v3.0.21 的四份外部调研报告在 `research/20261128/`（子代理撰写，关键源码位置已抽查；收益数字多为推断）。v3.0.28 对 4 份新增外部方案的核实在 [research/20261128b/review.md](research/20261128b/review.md)，附两份子代理报告。v3.0.32 对 5 份新增外部方案的核实在 [research/20261129/review.md](research/20261129/review.md)。v3.0.40 对 2 份方案的核实在 [research/20261130/review.md](research/20261130/review.md)（附三份代理报告，未读完的材料在其 §1 逐项标注）。

## 包内工具

| 工具 | 用途 |
|---|---|
| `tools/driver_guard.sh` | 驱动指纹快照与比对；有变化即退出码 3，必须停下通知用户 |
| `tools/ms_fetch.py` | 从 ModelScope 列文件、按 SHA256 预检、生成 aria2c 输入；下载后逐个校验并写 lock |
| `tools/lab_window.sh` | 停生产→跑实验→自动恢复生产并等 health；前后都做驱动比对 |
| `tools/preflight.py` | 只读硬件清单（沿用 v2） |
| `tools/paired_stats.py` | 配对延迟统计，case 等权 bootstrap（沿用 v2） |
| `tools/check_package.py` | 本包结构自检：链接、代码块、shell 语法、任务/来源 ID 引用 |
| `tools/make_manifest.sh` | 按 git 可见的文件（跟踪的与未忽略的新文件）重新生成 `PACKAGE_MANIFEST.sha256` 并自检 |

`python3 -B -m unittest discover -s tests -v` 运行工具测试，`python3 -B tools/check_package.py` 做结构自检，`sha256sum -c PACKAGE_MANIFEST.sha256` 校验包完整性；本次结果见 [VALIDATION](VALIDATION.md)。v2.x 文档包（`docs/atomic-inkling-4090-plan-v2.0`）保留为历史，不再执行。

## Astral fork 仓库

fork 已拆成独立的公开项目 **[lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine)**（GitHub fork，基线为上游 `49a0a2b`），4090 上的 `$LAB/src/astral` 跟踪其 `main`（远端名 `fork`）。原先放在本包 `patches/astral/` 里的补丁已删除，代码以该仓库为准：

| 提交 | 内容 |
|---|---|
| `c240d53` | `ArchProfile::Sm89`；修正 `mxfp4_block` 测试的期望值（T11） |
| `d17a519` | 同步上传 / 清零之后先等 legacy stream 完成（修复 T07 的 MXFP4 失败） |
| `d3b402e` | `astral dump-logits` 和 `cmp-prefill` 的诊断输出（T12） |
| `6b78ffc` | `bench/llamacpp_compare/`：从本包 `tools/w1`、`tools/w2`、`tools/t14` 迁过去的通用分析脚本 |
| `8189c6f`、`e484873` | 4090 移植文档、基准文档、README / NOTICE / CHANGELOG、GitHub 模板与 CI |
| `a8ca269`、`f8c976e` | 同口径 logits 比较（`dump-final-logits`、`final_logits.cpp`、`logit_compare.py` 的 num-2 / num-3）（T19） |
| `35de94a` | prefill split-K 改为固定顺序归约，prefill 运行间逐位可复现（T19） |
| `18bf3e3` | decode 路径与 DSpark verify 行的 logits 导出（T20） |
| `2c2f424` | `astral trace` 只读探针（T15） |
| `02259e1` | `ASTRAL_PASSES` 遍数覆盖、varloop 原生加载（T18） |
| `744e32a` | `Gemv::quantize` 写 FP16 平面，selftest 的 GEMM 用例检查输入（T22） |
| `9593eb4` | SWA 环形缓冲，上下文到 128K + 1024（T17） |
| `3f5a49d` | sm_89 的 decode 投影改走 dp4a（T16 第 1 轮；因 T20 B 组 decode FAIL 已在 `aa837c7` 撤回） |
| `aa837c7` | sm_89 上 DSpark 的小批改走 dp4a，decode 回到 tensor core；DSpark 206.3 tok/s（T16 第 2 轮） |
| `7108b78` | 草稿 sliding-window K/V 改为 ring（逐位相同）、可选 FP16、`ASTRAL_SPEC_LOG`；DSpark 最大容量 73728 → 106496（T21） |
| `e83ef7d` | `dump-logits` 的 `ASTRAL_DUMP_FIRST`：长文档逐位置诊断（T25） |
| `df7f95b` | 草稿 K/V 默认 FP16，DSpark 最大容量 114688；`ls-diag` 与块稀疏注意力影子探针（T25、T36） |
| `509062f` | DFlash2 草稿器（T43 Phase 1） |
| `d586fec` | `serve --draft-alt`：按上下文长度换草稿器（T43 Phase 2） |
| `d1f4012` | decode 按“只有一行的 verify”执行，投机输出与 plain 逐 token 相同（T45） |
| `198fcc8` | 全局 KV FP8 与 200K 上下文（T44）；`enable_thinking` 与两个 content 通道（T48）；`generate @file`；`ASTRAL_GEMM_F32` 实验开关（K13 第 0 步，默认关闭） |
| `b0f65b0` | KV8 的 split 注意力每个 warp 每轮 8 个 key；128K / 200K decode +10% / +13%（K18 第 1 步） |
| `b43c180` | verify 注意力每块 4 行，每个 key 只读一次，逐位不变；200K DFlash2 +36%（K18 第 2 步；提交信息里的 tok/s 有误，见 `6ae0d2b`） |
| `6ae0d2b` | `spec-generate` 直接计 decode 循环的时间；更正 200K / 128K 的投机吞吐 |

本包只保留实验室专用内容：驱动守卫、停服窗口、ModelScope 下载、执行记录和调用这些分析脚本的 shell 脚本。

