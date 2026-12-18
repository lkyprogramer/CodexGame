# Inkling 4090 研究清单与回执

`4090-report` 的这个目录是报告读者和研究代理共用的证据入口。单独检出该分支即可查来源、核对回执和复算下表中的数字。全量论文、上游源码检出及作者原始数据包保存在研究机的 `inkling-4090-research-corpus/`。原始清单按字节保留，其中记录的机器路径和 `attachments` 描述采集时的完整归档。仓库另收录了离线复算所需的数值输入。

| 核对内容 | 固定来源与证据 | 本仓库能复核什么 |
| --- | --- | --- |
| 12 月 3 日 new2 的 KV 与循环深度 | [后续探索方案](../20261203/kv-and-loop-followup.md) · [版本、原件和复算命令](snapshots/20261203_new2/manifest.json) · [调研时的 29 身份](snapshots/20261203_new2/host29.json) · [发布时的引擎基线和 KV4 重开条件](snapshots/20261203_new2/publication.json) | 从 Lab 根目录运行 `python3 -IB research/corpus/snapshots/20261203_new2/lab-replay.py` 或同目录的 `fpsa-kv-oracle.py`，可核对三遍存储、T53 墙钟上界、T28/T32 数字与因果缓存反例。另有 [RotG4 和逐题复算输出](snapshots/20261203_new2/yasa-replay.txt)。 |
| SealKV 与单卡 KV4 | [独立探索方案](../20261202/sealkv.md) · [批次清单](snapshots/20261202_sealkv/manifest.json) · [论文表格回执](snapshots/20261202_sealkv/paper.json) | 在 Lab 根目录运行 `python3 -IB research/corpus/snapshots/20261202_sealkv/replay.py`，复算全局 KV 字节、T53 冷请求的 decode 占比、块均值补偿和投机读区反例。[CPU 输出](snapshots/20261202_sealkv/cpu-output.txt) |
| 12 月 2 日 new1、状态提交与 K25 原件 | [批次清单](snapshots/20261202_new1/manifest.json) · [KV4 数据](snapshots/20261202_new1/kv4.json) · [DiCALM 与社区模型](snapshots/20261202_new1/diffusion.json) · [kern 与 Lean](snapshots/20261202_new1/kern_lean.json) · [29 身份与原件 SHA](snapshots/20261202_new1/lab.json) | 用 [CPU 脚本](snapshots/20261202_new1/replay_commit.py)复算 35 个 accept/conv 组合。在 Lab 根目录执行 `python3 -IB tools/k25/test_k25_e2e_sum.py -q`，从 29 取回的 24 份原始生成日志已分别放入两次运行的目录。 |
| 12 月 1 日的论文、MiaAI、Kintsugi、Proofline 和 KV4 | [原始清单](snapshots/20261201_sources/manifest.json) · [CPU 数值](snapshots/20261201_sources/cpu-result.json) · [硬件记录](snapshots/20261201_sources/29-hardware.txt) | 逐项检查 13 个回执及附件的哈希，查看报告引用的计数、成本反例、测试输出。重跑上游代码时使用清单中的版本。 |
| CUDA-Oxide / Lean | [版本、命令与结论](snapshots/20261202_cuda_rust/receipt.json) · [输出日志](snapshots/20261202_cuda_rust/verification.log) · [K20 布局性质](snapshots/20261202_cuda_rust/K20Layout.lean) | 核对证明的对象、工具链、正反例及 5 份附件。编译器与 Lean 工具链按回执中的版本获取。 |
| 九份初稿和 T63-B 来源条件 | [来源、版本与已有任务](snapshots/20261202_lunwen/manifest.json) · [原始查询回执](snapshots/20261202_lunwen/source-lookup.json) | 同一批次三个独立来源分别来自 HF、tqLLM、UW。离线读取固定 URL，比较三个命中、一次重复命中与一个未知版本。 |
| 调度、循环状态和低精度 | [tqLLM / scheduler](snapshots/20261202_lunwen/tq-scheduler.json) · [GDN / RLT](snapshots/20261202_lunwen/gdn-rlt.json) · [低精度](snapshots/20261202_lunwen/low-precision.json) · [舍入反例脚本](snapshots/20261202_lunwen/low-precision.py) | 区分论文或作者设备上的测量、本机 CPU 对拍和仍缺的引擎实验。回执保留输入、脚本或源码位置。 |
| Kernel 与本机墙钟 | [HF / VibeSys](snapshots/20261202_lunwen/hf-vibesys.json) · [K20/K24、R01 的实验分母](snapshots/20261202_lunwen/lab-replay.json) | 用 14 份 B300 原始计时复算设备事件中位数，再用 Lab 的 29 已归档行单独复算 K20 和 K24 的时间。 |
| RightNow、Looped-Qwen 和 TVP | [模型来源](snapshots/20261202_lunwen/cards-loop.json) · [原始复算](snapshots/20261202_lunwen/cards-loop-recompute.json) · [逐题、逐序列与论文表格](snapshots/20261202_publication/numeric-witnesses.json) · [抽取方法与哈希](snapshots/20261202_publication/manifest.json) | 核对 RightNow 100 题选解、200 条 greedy 一致性，以及 Qwen 的 731 个题目/模式条目和作者记录的墙钟。TVP 记录 Qwen3.8-27B 在温度 1 时的 DFlash2 top-16 结果。 |

完整论文目录的身份可从 [arXiv 索引](papers/arxiv_index.json) 查起。各论文的 `source-info.json` 和 RTAQ 三个模型的发布清单随仓库保存。[RTAQ 发布资料](papers/2611.37751_RTAQ/model-cards)

## 从干净检出核对

在 Lab 根目录（仓库的 `ledger/`，v3.0.467 前为 `docs/inkling-4090-lab-v3.0`）执行。前两条使用 Python 标准库，均可断网。第三条同时核对文档、脚本和回执在发布包内的 SHA-256。

```sh
python3 -IB tools/corpus_evidence.py
python3 -IB research/corpus/replay_20261202.py
sha256sum --quiet -c PACKAGE_MANIFEST.sha256
```

复算应得到 Looped-Qwen 通过数 619/626、总生成量 8,099,925/5,327,600、各组墙钟之和 13,455.88/13,175.37 秒。RightNow 的 N=2/4/8/16/32 选解数为 81/86/90/90/92。200 条序列与 stock 的相同比例分别为 stock 重采 200/200、DSpark 6/200、DFlash2 保留 cap 7/200、关闭 cap 6/200。这些是对作者原始运行记录的复算。29 的 K20/K24 只使用本包的实验行。本页并未发起新的 GPU 测量。

要从原始数据重建数值摘录，按[摘录回执](snapshots/20261202_publication/numeric-witnesses.json)中的固定地址取得 RightNow 评测 ZIP 及 arXiv e-print，从 e-print 取出 `member` 指定的表格，核对源文件 SHA 后，向[抽取脚本](snapshots/20261202_publication/extract.py)依次传入 ZIP 和表格路径。输出可与同一回执逐字节比较。上游研究的精度、吞吐或证明迁移到 Astral / SM89，仍按所属任务验收。[07 任务台账](../../docs/07_tasks.md#t63-foundation)

## 后续更新规则

1. 增改来源版本、报告数字、结论或任务重开依据时，在同一提交更新报告、对应批次的 `manifest.json` 或 `receipt.json`、关联回执及数据摘要。冻结过的输入和结论用新批次补充，保留原有版本、分母和负例。报告链接使用本仓库的相对路径或固定版本的一手来源。
2. 每条影响决策的数字要能找到原始测量方、模型/硬件、样本分母、指标、固定版本、源数据位置和复算方式。作者报告、本机 CPU 复算、29 实测分别标明。缺输入时，将该项保留为待验证，写出具体缺项。
3. 新批次在全量语料库的 `snapshots/<批次>/manifest.json` 登记非空 `receipts`，每项含 `file`、`sha256` 与用途。小型数值输入或复算脚本登记为 `attachments`。批次根目录的附件随回执发布，正文要用的嵌套数值输入在 [replay-inputs.txt](replay-inputs.txt) 登记。论文正文、权重、完整上游检出及大型原始日志保留固定来源和校验值。
4. 在维护机从 Lab 根目录运行下列命令。同步前会检查来源声明的哈希，对照会检出未发布的新批次或字节差异。复算涉及的数字后，更新包清单并提交相关文件。现有的 `check_package.py` 也会执行语料检查。需要变更任务状态时，将判据和证据链接写入 07。

```sh
python3 -IB tools/corpus_evidence.py --sync-from "$HOME/Documents/github/inkling-4090-research-corpus"
python3 -IB tools/corpus_evidence.py --compare-with "$HOME/Documents/github/inkling-4090-research-corpus"
bash tools/make_manifest.sh
python3 -IB tools/check_package.py
```
