# HorizonKV 对单卡 4090 的启发与边界

**2026-12-27 · HKV v0.3.0 · Qwen4 QSA 与 Inkling 原生循环 KV**

[推断] **最值得先做的是对同一层的多行选块去重，严格保留每行可见集合。其次才是用历史选集猜搬运顺序，在消费时用当前行的精确结果补缺。** 前者在全驻留下也有机会，后者只在确有换入流量时有用。Qwen4 现有 FP8 与 HKV 的 INT8 每块只差 32 B。把 200K 上下文连索引一起改成作者的文件表示，十层原始字节仅少 138.64 MiB。作者的主要容量收益来自把完整历史移出热区，同时按周期复用稀疏工作集。后者改变了哪些历史会影响输出。

[推断] 当前不引入 NVMe、不降原生索引精度、不复用旧选集代替逐行 QSA、不把循环模型多次访问合成一份 KV。先接入[总路线 03–05](README.md#r03)的状态与计量、[09](README.md#r09) 的近名错误定位、[11](README.md#r11) 的冗余读取筛查。只有 [12](README.md#r12) 的原精度容量方案仍会失败，才按 [18b](README.md#r18b) 做 RAM 分层。本文给出判断标准，[第三批 CPU 记录](CPU_Third.md)单列本地回放的实际覆盖范围。

[原理与四条实现](#methods) · [Qwen4 热路径](#path) · [复现实验与反证](#evidence) · [容量和带宽](#budget) · [与已有改造逐项对照](#local) · [续接与投机](#state) · [按成本排序的实验](#experiments)

<a id="methods"></a>

## 1　先分清四条实现和证据来源

[事实] 固定 [Ash Hart 的公开仓库](https://github.com/ashhart/HKV)、[v0.3.0 发布提交 c4f6dca](https://github.com/ashhart/HKV/commit/c4f6dca86d3561062c38acea929e9e09b0f889af)及其 [MIT 许可](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/LICENSE)。作者将项目说明为从 PALIMPSEST-LM 导出的实现。下文的外部数字均来自作者或注明的社区材料。本次静态阅读代码、脚本和原始回执，未运行外部代码或复现实机性能。引擎参照 [ebb983a](https://github.com/lkyprogramer/inkling-4090-engine/tree/ebb983aea0a6ec027587de37315880430cdd9d32)，台账参照 [4090-report 431f13e](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0)。版本与上线情况分开见[版本表](README.md#baseline)。

[事实] **HKV 这个名字覆盖了不同的模型、检索粒度、执行器和精度。** 某条分支公开了 GPU 内核或精确检索选项，不能用来填补另一条分支的验证缺口。

| 路径 | 写什么、读什么 | 哪一部分能与本机比较 |
|---|---|---|
| [Qwen4 专用 MLX](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2464-L2577) | 30 层递推继续保留原状态，10 层全局注意力把每 4 token 的 K/V 与模型原生池化索引封存。预填逐行检索，增量可复用工作集 | 与本机 QSA 的结构最接近。作者的 MLX、Metal、统一内存与本机 Rust、CUDA、独显的执行边界不同 |
| [普通 GQA 接入](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/horizonkv/attach.py#L149-L248)和[分层执行](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/engine.py#L1264-L1315) | L0 留开头，L1 留近期，L2 选择性保留，L4 可选归档。默认 `l4_frac=0.5` 只给部分层/组配冷库，跳过不支持的局部或特殊注意力。另有 [Metal 解码](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/flash_decode.py) | [覆盖范围讨论](https://github.com/ashhart/HKV/issues/3)提示先查实际启用层、组及被丢历史。不能假设全部组随时可回取，也不能把通用 GQA 的门控和内核算到 Qwen4 |
| [DeepSeek MLA / PyTorch](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/horizonkv/torch_mla.py#L765-L922) | 先把非旋转查询与上投影合并，用压缩潜变量 512 维及旋转分量 64 维算分，归约潜变量后再还原输出 | [610K CPU 回执](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase9_torch_mla_610k_cpu_receipt.json#L1-L57)是单层合成张量和增强信号。两种本机模型均没有这份原生潜变量合同 |
| [vLLM connector](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/horizonkv/vllm_connector.py#L1-L48) | MLA 外部缓存原型。默认 `full_restore` 恢复已存切片，`dc_box_demand` 需要注意力后端参与 | “恢复全部切片”只说明覆盖范围，量化已发生。没有给出本机 QSA、DFlash2 拒绝、循环卷积或并发恢复的等价实现 |

[事实] 从机制看，[Quest](https://proceedings.mlr.press/v235/tang24l.html) 按查询对页内各维极值打分，[ArkVale](https://proceedings.neurips.cc/paper_files/paper/2024/hash/cd4b49379efac6e84186a3ffce108c37-Abstract.html) 用摘要召回备份历史，[InfiniGen](https://www.usenix.org/conference/osdi24/presentation/lee) 研究提前预测与传输，[ShadowKV](https://proceedings.mlr.press/v267/sun25b.html) 将低秩 K 与 V 换出组合。HKV 把“给冷块排队、再读细粒度键、保留小工作集、跨步安排读取”组合到具体实现。**检索对象有三种**，GQA 的原始注意力键、Qwen4 的池化索引键、MLA 的潜变量。它们的分数与等价参照不可互换。这里列出机制上的可比工作，不据此认定来源或首创。

<a id="path"></a>

## 2　从一行输入追到最终参与 softmax 的值

### 2.1　热窗、归档、索引与两种尾部

[事实] [缓存定义](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L274-L385)、[量化与封箱](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L1104-L1215)和[前向](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2464-L2577)限定当前专用实现批量为 1。下表按一层、无加密、整块计算。K/V 都有 2 个头，每头 256 维。索引键由另一条投影做 4 行均值、归一化和按块位置的旋转。索引键不能由已经旋转过的注意力 K 随意替代。

| 记录 | 内容 | 字节 |
|---|---|---:|
| `.kv` 每 4 token | K 和 V 各 `4 × 2 × 256` 个 INT8，按 token、头、K/V 分别附 FP16 尺度 | 4,096 + 32 = 4,128 |
| `.idx` 每块 | 一条 128 维 FP16 索引键，读后用 FP32 算分 | 256 |
| `.sbox` 每 64 块 | 覆盖 256 token，128 维上下端点分别向外量化为 INT8，附共享尺度及填充 | 260 |
| 热窗与工作集 | 留最近 512 token，另存解码选出的反量化 K/V、位置和年龄 | 见[实测分母](#evidence) |

[事实] 完整块也写入归档，热窗与归档重叠。多行输入立即处理完整块，单步可攒批刷新，异步读期间还会推迟写入。要分别保留未够 4 行、已够 4 行但未落库、已入库但未够 64 块成箱的数据。可见 2,048 行以内走稠密分支也可能已读到反量化的完整块。热窗长度本身不承诺最后 512 行都用原精度算注意力。

### 2.2　多行输入先选后并，再按行取回

[事实] [默认索引扫描](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2396-L2462)对每个查询绝对位置 `p` 只允许完整块 `b < floor((p+1)/4)` 参与竞争。4 个索引头的分数按 `sum_h max(0, q_h · k_b) / sqrt(128)` 合并。分片处理 128 行、32,768 个键，合并保留至多 512 块，[同分偏小编号](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2148-L2196)。再补本行可见的未满块。对 0 起始位置，`p=2046` 是 511 个完整块加 3 行，`p=2047` 是 512 个完整块，`p=2048` 另加 1 行。共享一次归档读取时，位置 2046 不得看见位置 2047。

[事实] [按行索引和位图](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2739-L2817)先产生每行的编号及可见掩码，再用按块标记的数组去重，按递增编号取并集。局部查找表把每行编号映到紧凑缓冲。[大并集](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2868-L2935)在超过 512 行且并集超过 32,768 块时先读一份 INT8，再各按 512 行切片反量化和计算。小提示 `S≤256` 还会用末行给下一轮预热。**并集只决定搬运范围，每行仍保有独立逻辑列表。** 这部分有机会做到与本机逐位一致，涉及中间格式、顺序或归约变化时需另证。

### 2.3　单步刷新有三重近似

[事实] [同步路径](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2041-L2145)与[异步路径](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L1693-L1838)都从可见历史检索。完整箱数大于 400 时，首个满足条件的整箱边界为 102,656 token。此时单步先扫全部箱摘要。令 `q⁺=max(q,0)`、`q⁻=min(q,0)`，上下端点为 `u,l`，尺度为 `s`。每头用 `s(q⁺·u + q⁻·l) + ε` 估上界，用 `s q·(u+l)/2` 估中心，按原分数的非负截断及求和合并。正负分量分别取能使点积最大的端点。即使各维的极值来自互不相同的键，这个上界也可以成立，代价是它可能很松。

1. **候选受限。** 上界和中心各取 128 箱并集，补开头 8 箱、近期约 4 箱及未成箱索引尾，再对候选 FP16 键精排。没有要求所有未读箱的上界低于第 512 名。上界保守也无法保证截断后不漏。异步 NumPy 的 `argpartition` 还需单查截止位同分与 FP32 归约差异。较短历史绕过箱筛选，仍存在下面两项变化。
2. **可见集扩张。** [刷新与使用](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2579-L2695)把选中块、分数最高 32 块各自的后继、最后 16 块去重，外加尾部。最多 560 个归档块再加新行。这些额外块能进入注意力。即使设 `ri=1`，也未恢复原生逐行 512 块合同。
3. **查询与时间改变。** 刷新间隔 `ri` 内，旧集合追加此后所有新位置，未逐行重排。[异步](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2695-L2737)用本步查询发起下一次工作，消费时等待 `future.result()`，从热区补回快照边界后的数据。补齐新行无法追回旧历史中被新问题激活的块。一个等待完毕的 future 也计作 hit，不能由此推算截止前到达率、当前需求命中率或保留的注意力质量。

[事实] [默认组装](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L2969-L3024)的 `ri=16`，10 层按 `floor(j×ri/10)` 错峰，预热后年龄可为负。**启用精确剪枝是另一路径。** 多行 `S≥64`、箱数至少 256 且 `use_certified_qbox=True` 时才尝试双边界剪枝，默认关闭。上界只保证其参照表示上的分数性质。即便对已存 FP16 键精确，也推不出对本机 FP32 索引或完整模型逐位相同。


<a id="evidence"></a>

## 3　作者到底测到了什么

### 3.1　还原 1M 试验

[事实] [机器与版本说明](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/README.md#L84-L116)、[环境约束](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/constraints-apple-silicon.txt)、[原始参数与记录](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L1-L124)给出 Apple M5 Max、128 GiB 统一内存、Python 3.14.5、MLX 0.33.0、`mlx-lm` 开发版 [bd0c171d](https://github.com/ml-explore/mlx-lm/tree/bd0c171d51c5791b9640688ae23b915cf3fdf4b5)和 [MLX 4bit 文本模型](https://huggingface.co/mlx-community/Qwen4-35B-A3B-4bit-text)。Qwen4 依赖 `qwen4_exp`。Phase 10 记录的 `qwen4_hkv.py` 与基准脚本 SHA-256 前缀为 `ebf83f91e8919333`、`b532acd005cfbd64`，作者明确说明先测量、后加密与加固持久化。现有记录未提供完整模型及数据快照哈希，不能宣称公开提交已按同一制品复跑。

[事实] [基准脚本](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/46_bench_v030_breakthroughs.py#L250-L360)以 `--tokens 1048576 --chunk-size 1024 --n-gen 256 --settle-s 15`、默认 seed 2026 运行。把 [WikiText-2 raw test](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/data_mix.py#L19-L33)按文章打乱，循环填满，在 5%–95% 的八个位置写入七位数与名称。实际写点会在分块边缘向前挪。MLX 缓存上限 2 GiB，脚本主动清理并检查进程占用。问题与生成在 1,048,576 行后追加，不能把它当成本机最大上下文内同时容纳输入、草稿和输出的证明。

| 量 | [原版 MLX 回执](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase8_qwen4_35b_stock_1m_receipt.json#L1-L15) | [HKV Phase 10](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L30-L124) | 应怎样读 |
|---|---:|---:|---|
| 预填 token/s | 554.3 | 436.4 | HKV 耗时 2,402.8 s。按前者反推多约 511 s，速率低 21.3%，属跨轮描述 |
| 预填末全局注意力缓存 | 25.00 GiB | 10.00 MiB | [原版统计](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/42_eval_qwen4_35b_1m.py#L129-L138)合计 CacheList 的 K/V 与索引状态。HKV 只留热窗，解码工作集尚为空 |
| 持续解码后活跃全局注意力缓存 | 未给同口径记录 | [51.83 MiB](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L686-L709) | `ri=32` 异步错峰，10.89 MiB 热区和 40.93 MiB 工作集分别取整显示。另有 61.55 MiB 递推状态，合计约 113.38 MiB |
| 预填末归档文件 | 无 | 10,970.16 MiB | 约 10.71 GiB。`l4_host_mib=0` 仅指被统计的有效主机尾部等，在整块边界可为零 |
| MLX 峰值 | 57.595 GiB | 预填 31.310 GiB，全程 32.189 GiB | HKV 进程 `phys_footprint` 预填末 35.067 GiB，结束 36.304 GiB，生命周期最大 40.001 GiB。原版 RSS 与此口径不同 |

[推断] 25 GiB 除以 10 MiB 得 2,560 倍，换成 51.83 MiB 只剩约 494 倍，二者都只比较选定的常驻子集。按[计数代码](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L973-L1039)，还需单计位置、预分配未占用部分、临时并集、异步结果、运行时和文件页。统一内存的 MLX 与进程占用也不能相加。这份运行记录没有证明把模型搬到 24 GiB 独显就会装下。

### 3.2　持续吞吐和尾时延分开判断

[事实] 以下取自同一快照的 [ri32 三组](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L125-L149)、[错峰](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L406-L428)、[加异步](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L686-L709)、[ri16 三组](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L966-L1549)及[末尾复测](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L1806-L1829)。每组独立贪心生成 256 步。三列时延单位均为 ms。

| 刷新间隔 | 方式 | 层刷新数 | token/s | p50 | p95 | p99 |
|---:|---|---:|---:|---:|---:|---:|
| 32 | 同步同相 | 80 | 76.31 | 10.75 | 11.66 | 82.96 |
| 32 | 同步错峰 | 80 | 74.95 | 10.95 | 19.33 | 21.97 |
| 32 | 异步错峰 | 80 | 82.98 | 11.60 | 14.84 | 15.60 |
| 16 | 同步同相 | 160 | 64.95 | 10.80 | 81.01 | 84.43 |
| 16 | 同步错峰 | 160 | 65.26 | 17.46 | 18.90 | 19.30 |
| 16 | 异步错峰 | 160 | 80.27 | 12.54 | 14.65 | 15.71 |
| 32 | 首组复测 | 80 | 74.79 | 11.02 | 12.07 | 83.70 |

[推断] `ri=32` 时，p99 降幅中 60.99 ms 出现在错峰一步，余下 6.37 ms 出现在加异步后。p50 和 p95 相对首组反而增大。异步 80 次 future 共等 0.27 ms，说明这些 future 消费时额外等待少。它没有给出当前查询需要却未被预测的块及其代价。每组约 3 秒，p99 依赖极少数样本，同版本吞吐复测比约 0.9801，未过本机 0.99–1.01 灵敏度门。

[事实] [计时函数](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/46_bench_v030_breakthroughs.py#L163-L247)用 token 42 热身，手动将年龄设为 `1+floor(j×ri/10)` 或 1，以平衡刷新次数。计时不含快照、热身、关闭及最终排空。[分组顺序](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/46_bench_v030_breakthroughs.py#L422-L455)在进入整个循环前等待一次，未见每组之间休眠，和 README 的“组间 15 秒”说法有差别。各组的模型输入随各自输出发展，错峰改变使用哪一步的查询，异步还改变执行器。它回答了这个近似系统能否平滑尾部，未隔离同选集上的纯传输增益。

[事实] [原版计时](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/42_eval_qwen4_35b_1m.py#L756-L875)的 36.4 token/s 来自八次提问后每次最多 15 步，逐 token 取回标量。另一个[旧版同步回执](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase8_qwen4_35b_1m_receipt.json)的 64 步 `ri=1` 为 12.7、`ri=32` 为 56.5 token/s。把 82.98 与 36.4 相除会混入步数、同步、版本和查询策略。现有数据无法给出同合同相对原版的持续解码倍数。

### 3.3　检索、生成和恢复的证据强度

- [事实] [8/8 的判法](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/46_bench_v030_breakthroughs.py#L456-L520)是每题复制一份快照，以多行问题的末行预热，接着最多 15 次单步，正确数字作为子串出现即算通过。`ri=32` 下这八题没有经历工作集的周期刷新。另一次双键提问只查两个值都出现，未查次序和依赖关系。缺失测试接受多种否定措辞，只排除八个已植入的数。另有 98 token 追问。三者均不能替代有干扰、会改口的长生成。
- [事实] [因果检查](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L113-L124)在 1,024 行块中从第 510 行起改写，前 510 行最大 logit 差为零。它覆盖一次块内切分的未来泄漏，未对照原版所有行，也未覆盖拒绝与重放。[README](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/README.md#L126-L132)另报可选 certified QBox 与全扫 logit 差为零，剪掉 0/5,160 箱，1,091.6 对 840.2 ms。本次主回执 `certified_qbox_ab=null`，未带 `--bench-qbox`。将该数列作作者报告的负例。
- [事实] [冷会话记录](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_1m_receipt.json#L2087-L2100)保存 8.81 s，打开 14.94 ms，首次问题 859.1 ms，合计 874.1 ms。[脚本](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/46_bench_v030_breakthroughs.py#L541-L584)复用已加载的模型，首次查询计到 logits。没有独立进程启动、重载权重、清空操作系统文件页或真实 HTTP 首字节的证据。
- [事实] [单一留出流](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase9_groundbreaking_receipt.json#L66-L105)在 32K/64K 各用逐行 256 token、`ri=16`，KL 为 0.03068/0.04458 nats，top-1 一致 91.80%/90.23%。PPL 低 2.213%/1.474% 不足以判断提高。这两个长度还没有触发单步的箱截断。
- [事实] [约 64K 的代码符号题](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase9_coding_agent_qwen4_64k_receipt.json#L1-L50)与[同题 HKV](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase9_coding_agent_qwen4_64k_receipt.json#L215-L236)共 12 题，原版 10、HKV 9、窗口淘汰基线 0。单文件均 6/6，跨文件 4/6 降到 3/6。原版到 HKV 预填 2,254.9 → 880.9、解码 65.9 → 56.8 token/s。单轮查找没有验证补丁、工具调用和整题解出成本。
- [事实] [回执验证器](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/verify_receipts.py#L170-L210)会查字段、数字与材料是否相符。它不会重建输入、重放推理或生成缺失的同窗对照。

### 3.4　其他模型只能回答哪些问题

| 外部材料 | [事实] 关键结果 | [推断] 对选择的约束 |
|---|---|---|
| [GQA 冷块读取](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/l4_archive.py#L1107-L1371)与[单组模拟](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase9_groundbreaking_receipt.json#L1-L65) | 16 行块，按头候选并集再打分并可扩邻域。Llama-3.1-8B 第 15 层第 0 组、65,536 行、64 查询、每头 256 token，262,144 次对量化键的上界检查无低估。DC-Box 的 top32 召回 85.99%、质量占比 34.33%、输出余弦 0.85555。简化的旋转前 SVD32 分别为 94.09%、36.06%、0.89392 | 单组 `pread` 2,369,384 B 乘 256 组才得到 578.5 MiB，对照 1,024 MiB 也是模拟。不能把无低估解释成 top-k 完整，把节省的读取字节解释成更好的恢复质量 |
| [Qwen3 30B](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase8_qwen3_30b_moe_receipt.json)与[按层重算](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase9_groundbreaking_receipt.json#L107-L122) | 256K 全驻精简路径 1,597.6/58.6 token/s，原版 260.8/11.5。短文逐步 PPL 上升 6%–7%。带冷库的流式预填 0/8，按层预填 8/8，298.4/24.1 token/s | 42.38 MiB 在提问前取样，短答无中途刷新。改变写历史的顺序值得单独测，不能把快路径速度和按层路径的召回拼成一组 |
| [旧版 Llama 评测](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/README.md#L238-L291)、[1M 压力](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase7_1m_proof_receipt.json)与[500 事实](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase8_nvme_l4_500_receipt.json) | 六任务每项 20 例，主存冷库加训练门控均分 58.12 对 55.75，去掉 2Wiki 为 57.78 对 58.44。1M 用 16.48 GiB 主存，0/8。另一批 NVMe 500 个事实抽查 19/20，20 问共 139.84 s，原版 19.37 s | 旧[评测脚本](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/scripts/41_eval_phase7_full_receipt.py#L231-L232)依赖额外门控权重。不能给当前免校准接入背书，也不能靠外存扩展位置编码的能力 |
| [旧 MLX MLA](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/README.md#L174-L192)、[社区 GB10](https://github.com/ashhart/HKV/issues/11)、[异构后端提案](https://github.com/ashhart/HKV/pull/6) | 旧 MLX 长分块曾绕开 L4。社区 v0.2.1 在统一内存 GB10 做 610K × 60 层合成检索 480/480，重开 41.82 ms、首次查询 6,550.61 ms。另有面向其他硬件的 GQA 提案 | 无 Transformer 全链路，逻辑读取不等于独显 PCIe 流量。不能当作本提交在 SM89 上的端到端证据 |


<a id="budget"></a>

## 4　把相同长度放到同一张账上

### 4.1　Qwen4 存一份历史要多少钱

[事实] [本机配置](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/config.rs#L356-L386)和[状态布局](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/state.rs#L154-L217)对应十个 QSA 层，FP8 K/V、各自 FP32 尺度、每块一个 FP32 索引键。按完整四行块，一层 K/V 为 `4 × (2 × 2 × 256 + 2 × 2 × 4) = 4,160 B`，索引 512 B。下表是逻辑有效字节，未计未池化索引尾、递推、位置、草稿、工作区、页对齐、保留容量或多份快照。1M 仅作同形状外推，超过本机 Qwen4 上限 206,848。

| 总 token | 本机 K/V 与尺度 MiB | 本机索引 MiB | 本机合计 MiB | HKV 无加密三文件 MiB | 原始差 MiB |
|---:|---:|---:|---:|---:|---:|
| 65,536 | 650.00 | 80.00 | 730.00 | 685.63 | 44.37 |
| 131,072 | 1,300.00 | 160.00 | 1,460.00 | 1,371.27 | 88.73 |
| 204,800 | 2,031.25 | 250.00 | 2,281.25 | 2,142.61 | 138.64 |
| 1,048,576 | 10,400.00 | 1,280.00 | 11,680.00 | 10,970.16 | 709.84 |

[推断] 每 token 十层本机 `(4160+512)×10/4=11680 B`，HKV `(4128+256+260/64)×10/4=10970.15625 B`。按 200K，K/V 和尺度省 15.625 MiB，索引省 125 MiB，箱摘要多 1.984 MiB，净省约 6.08%。把历史留在主存或盘上确实可以释放更多显存，前提是另付热区、地址映射、紧凑缓冲和持续调入成本。**改编码、移走历史、减少参与注意力的历史是三项独立变量。**

[推断] [04 的历史布局反例](README.md#r04)中，主 204,800 加两个 92,160 的提示行账为 5,376 MiB，纳入前瞻后为 5,496 MiB，比 5,120 MiB 池差 376 MiB。即便把三个提示的全部记录都换成上表表示，理论差约 263.4 MiB，尚小于该缺口。这个反例只排除“等比例缩小所有记录就够”的乐观估计。实际要逐区域取整，按容量预分配的索引和尺度不随有效行数同比变化。主加两个 8K 或两个 32K 在同一反例中尚有余额，不据此启动主动分页。

### 4.2　一次恢复、每步读取、重新预填的成本不同

[推断] 用[本机历史 H2D 8.1 GB/s](README.md#baseline)作连续单向串行参照。2026-12-27 快照为 Gen3 ×16，主存总计约 62.46 GiB，SwapFree 为 0。容量预算另留 PLE、文件页、锁页和系统空间，不能把主存总量视为空闲。下列数字未含调度、散读、反量化和并发争用，允许重叠时还要单测关键路径。

| 路径 | 最小算式或反例 | 对顺序的影响 |
|---|---|---|
| 200K 每步全搬 FP32 索引 | 250 MiB / 8.1 GB/s ≈ 32.36 ms。[历史单步](../../../ledger/tools/q4/results/q4_final_20261225/verdict.txt)约 4.87 ms，投机约 2.42 ms/输出 token | 先保留原索引在设备。按需映射减少空洞与每次全量换入要分开 |
| 一行十层选中块全部缺失 | 5,120 × 4,160 B = 20.3125 MiB，约 2.63 ms。八行无去重、缺 3.2% 约 0.67 ms | 若只许暴露 0.25 ms，连续搬运也只够 486 个块，约占八行 40,960 次引用的 1.19%。这里约束的是**未隐藏的字节** |
| 稀疏块仍用原 VMM 整页回填 | 每层单独 K 或 V 区域，每行 512 B，2 MiB 页跨 4,096 行即 1,024 逻辑块。200K 恰好 50 页。若 512 次独立均匀抽块，期望触达 `50×(1−0.98^512)≈49.998` 页 | 只取约 1% 的块也可能触及几乎所有页。按区分别量真实页并集。整页无收益时，按块紧凑暂存需要独立的寻址与回退设计 |
| HKV 单层刷新，按整箱对齐 | 1M 共 4,096 箱，读摘要 1.016 MiB，最多按 268 箱估算 4.188 MiB 的细键、560 块约 2.205 MiB 的 K/V。200K 为 800 箱，摘要 0.198 MiB，细键上限不随之等比缩小 | 前两项在 1M 相对全扫单层 FP16 索引 64 MiB 更划算。200K 全扫仅 12.5 MiB。实际要扣掉候选重叠，加上尾部及合并间隙 |
| 默认 1,024 行分片的 HKV 预填 | 从第 3 片起扫已封索引，十层逻辑读约 `10×256 B×256×Σ(j=3..1024) j≈320.31 GiB`，200K 约 12.27 GiB | 最终文件大小不代表预填流量。1M 一层的逐块标记约 0.25 MiB、i32 查表约 1 MiB，整层 INT8 并集最坏 1,032 MiB，分片消费仍要计整份原始缓冲 |

[事实] 作者[合并读实现](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L1533-L1613)允许相邻编号差至 8、单段至 256 块，最多 16 路 `pread`。4,128 B 记录越过 4 KiB 边界，单次无缓存按页读可能放大。Linux [缓存处理](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L225-L255)使用尽力执行的 [posix_fadvise](https://man7.org/linux/man-pages/man2/posix_fadvise.2.html)，不同于直接 I/O 或显存直读。核算需分成逻辑需求、实际请求长度、物理存储读取、锁页拷贝、PCIe 字节和最终暴露时间。相邻合并可减少调用次数，也会读入间隙。

<a id="local"></a>

## 5　逐项核对本机已经解决的问题

### 5.1　Qwen4 的本地参照

| 环节 | [事实] 引擎与回执 | [推断] HKV 带来的增量和禁区 |
|---|---|---|
| 选择器 | [CUDA 索引](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/qwen4/index.cuh#L1-L107)和[参考实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/qsa_ref.rs#L88-L130)对池化键算分，截止位同分优先小编号。16 个查询头共用 2 个 KV 头，4 个索引头。完整 512 块加至多 3 个残行 | 保存原值、原顺序和可见性。箱截断、旧查询替代、FP16 索引各自都会换掉边界候选。[DoSA/FlashIndexer](../DoSA-FlashIndexer-Hyperopt-SM89-Exploration-v2.md)的精确臂先验全扫和确定性同分 |
| K/V 编码 | [M2a](../../../ledger/tools/q4/results/q4_17_m2a_20261207e/m2a_check.txt)的旧 FP8 对照汇总 NLL 比 1.000317，区间 0.999666–1.000978，检索 28/28。第 35 层选集重合均值 0.866059，p01 为 0.46875 | 全局平均可接受仍会有局部漂移。保持 FP8 原字节和尺度。真正保护近期原精度须按 [KVarN](../KVarN-Precision-Tail-Qwen4-SM89-Exploration.md)单验，不能把 HKV 512 行热窗直接充作精度保护 |
| 稀疏算分与低位化 | [QSA 工程原案](../../qwen4/Qwen4_4090_SM89_QSA_KV_Engineering_Plan_20261211.md)的[诊断复核](../../../ledger/research/20261211/qsa-kv-plan-review.md)在旧 g1u 测得 70.1 µs，去掉 QK 为 62.5 µs，去掉 PV 为 69.5 µs | 旧诊断删了乘积，未测减少 DRAM。箱筛选先按 [LSA 的影子验证](../../qwen4/Qwen4-4090-LSA-KVQuant-Betelgeuse-Exploration-20261213.md)确认候选，再与当前精确核比较。不能借旧算术诊断预测 HKV 的端到端收益 |
| 草稿借用历史 | [DFly2.1 研究](../DFly2.1-Target-KV-Index-Sharing-SM89-Exploration.md)只让草稿用已提交视图，要求逐层来源和生产代可追踪 | 草稿猜错可由精确 target 验证。反过来让 target 用旧选择验草稿，会直接改变接受分布。两者不共用等价声明 |
| 稀疏读取与多行 | [launch](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/launch.rs#L334-L399)、[行映射](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels/src/qwen4_rows.rs#L506-L542)和[消费](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kernels-src/cu/qwen4/attn.cuh#L82-L186)区分单路、多行和分段。[KV-3](../../../ledger/tools/q4/results/q4_kv3_20261222/README.md)已合批至总共 8 行 | 先统计哪些行真正同会话、同层、同代，再看[RF04](Refract-Qwen4-Inkling-SM89-Optimization-Exploration.md)的并集。8 行上限不等于 8 行都能共享。多行 QSA 的工作不能按 HKV 的单步分支估 |
| 驻留与停放 | [KV-1](../../../ledger/tools/q4/results/q4_kv1_20261222/README.md)测过 102+43 条输出一致，显存内切换 15–46 → 0.6–0.9 ms，另付映射。[KV-2](../../../ledger/tools/q4/results/q4_kv2_20261222/README.md)每轮 4 MiB 后台搬运，轮时比 1.0244，13 组中 4 组超过 1.03 | 现有整会话迁移发生在调度边界。先量真实停放和恢复，只有活跃集持续超池才考虑每层缺块。不能把整会话传输余量当成每个 query 的保证 |
| 前缀与恢复 | [前缀检查](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/prefix.rs#L108-L117)及[旧组合回执](../../../ledger/tools/q4/results/q4_next24_20261224/README.md)已有跨请求复用。历史新请求未命中 111 → 8、TTFT 277 → 78 ms，属于多项变更一起测得 | 先比较保留整槽、恢复整槽和重算差额。HKV 的只读基底与私有增量适合启发短分支试验，不能把作者打开文件的毫秒数代替本机恢复到可消费的成本 |
| 失败与准入 | [P1](../../../ledger/tools/q4/results/q4_p1_20261226/README.md)把 512 个压力种子的容量失败从 11 降到 0，[P2/P3](../../../ledger/tools/q4/results/q4_p23_20261226/README.md)包含原子发布、固定引用和重试。固定回放比 0.9997，未配对实际通过 157 → 147 / 165 | 先保留 [room/start_plan](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/api/src/qwen4engine/residency.rs#L1282-L1378) 的恢复峰值和 [VMM](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/gpu/src/vmm.rs#L277-L384) 整组提交。约 328 ms 的首段后空档尚未证明来自分页，不能为解释它主动加一层存储 |

[事实] [Q4-24 分层停放](../../qwen4/Qwen4_多会话KV分层与调度方案_20261217.md)与[主机压力回执](../../../ledger/tools/q4/results/q4_hp_20261217/README.md)已观察到主机层占到约 17 GiB 时挤出表页，新文本预填慢 19.5%。后来即使空闲量充足，旧锁页方式仍让表驻留从 20.02 降到 14.96 GiB。改为先映射、触页再注册后的对照保住了 20.02 GiB。**这是历史故障及其修正**，不能说现有主机层一直会发生同样的问题。

[推断] 因此先按 [HexCore 的分阶段成本](../../qwen4/Qwen4_4090_HexCore_State_Cache_Optimization_Plan_20261214.md)与[统一池调度](../../qwen4/Qwen4_4090_多会话并发与统一KV调度方案_20261222.md)把当前热切换、真正降级、重入、下一次检查点分开。MF02 沿用已有主机预算，避免再开一份独立锁页池。测新文本与重复文本各自的表驻留、缺页、拷贝重叠和主会话进展。主存够放冷文件不保证留得住热表。

[事实] 本次还对照三条本地工作分支。以下是读取时的实现边界，尚无这里新增的测试或部署结论。

| 本地版本 | 实际变更 | 与 HKV 的关系 |
|---|---|---|
| `codex/q4-pool-20261227`，基于 `ebb983a` 的工作区 | `crates/model/src/qwen4/session/state.rs` 的 `PoolLayout` 统一区域跨度、已映射行、需求和尺寸核对，按场景区分准入与启动时检查点 | 给 [VK01](VLLM036-Qwen4-SM89-Mixed-KV-NVFP4-Exploration.md) 提供实账。整区映射没有实现离散冷块回填 |
| `codex/q4-residency-20261227`，`008dbe8` 加工作区测试 | `crates/api/src/qwen4engine/residency.rs` 的 `QuarantinedBack` 保存未排空恢复的槽、持有者、检查点和来源，`reap_failed_copies` 在流排空后回收 | 活跃预取会引入更多持有者。复制失败后不能在仍可能写入的目标上立即复用地址 |
| `codex/loop-visits-20261227`，基于 `ebb983a` 的工作区 | `crates/model/src/inkling.rs` 与新增 `inkling/visits.rs` 的 `VisitPlan` 对齐 visit、层、核心遍次、槽、输入平面、末端归一化和草稿取点 | 为恢复与观测提供身份。它没有把重复访问的内容变成可共享的缓存 |

### 5.2　Inkling 先做续接，保留完整的全局历史

[事实] [访问到槽的映射](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L133-L191)与[状态分配](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L739-L760)给出原生 R3 的 24 份物理层权重、`6+12×3+6=48` 次访问，8 个全局槽和 40 个滑窗槽。以 0 起始，访问 6、18、30 都读第 6 层权重，却分别使用槽 6、24、36。访问 42 才回到尾段第 18 层、槽 18。滑窗默认分配 `min(C, round_up_64(n_swa+max(tmax,QITEM_ROWS)))` 行，保住最早查询的窗口及本批预写。各槽另有 K、V、注意力输出、FFN 输出四组短卷积。

[事实] [注意力入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/inkling.rs#L2299-L2375)带相对偏置、额外查询分量和学习到的 sink，原生全局层没有 QSA 的 512 块选择器。KV8 只作用于全局槽。按 8 KV 头、每头 128 个一字节数与 4 B 尺度，K/V 共 `8×(128+4)×2=2112 B` 每槽每行。R3 八槽 204,800 行的逻辑量 3,300 MiB，尚未计环和卷积。若每步全从主存读，以上述带宽约 427 ms。只取一部分会改变原生注意力，即便找全最高分项也改变 softmax 分母。

[推断] 能直接借的是只读前缀、私有尾部、并发读生命周期和**同槽多行**分摊加载。[K18](../../../ledger/tools/k18/results/step2.txt)已有多行共享一份键的研究基础。不要按物理层号跨遍复用，不用简单点积上界替代完整得分，不给原本已固定长度的滑窗再叠一份外存。只有 [13](README.md#r13) 的 R3 精确恢复成立，才做 [17](README.md#r17) 的写者干预。R2 自建历史，不能用 R3 成本或质量作替身。

[事实] [T44](../../../ledger/tools/t44/results/kl128.txt)在 130,944 行的 KV8 对 FP16 平均 KL 0.00492，同精度分块噪声 0.00330。[R17 A1](../../../ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt)在 8K、32K、130,944 行的浅历史移交平均 KL 0.02803、0.06211、0.06361，全超当时门槛。前者检验同层编码，后者涉及历史来源。HKV 的长上下文读回结果没有消除跨遍来源错误，也不构成重开 A1 的依据。


[事实] [Inkling 独立 KV 方案](../../inkling/Inkling_4090_KV_Independent_Exploration_Plan_20261130.md)早已把精确追加、有限检查点、近似后缀与跨遍共享拆开。[T60 的 R01](../../../ledger/tools/t60/results/r01_20261201.md)每臂各有 12 个完整块符合前缀条件，按记录估算可少约 3.73/3.77 s，但 20 个后续请求均从零预填，实际节省为零。用 [Atomic 分层设计](../../inkling/atomic-inkling-4090-plan-v2.0/docs/35_tier_cache_design.md)区分原样恢复、无损编码和直接分页三项成本时，也必须先找到附带全部卷积与控制状态的安全检查点。只命中中间的 KV 块，仍需从最近完整边界重算。

<a id="state"></a>

## 6　把冷历史接入投机与恢复需要保住什么

[事实] HKV 的[快照](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L667-L733)共享只读基底并隔离后续变化。[序列化](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L3304-L3354)记录位置、年龄、刷新参数、索引尾、工作集与递推相关状态，[发布](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L3404-L3438)分代切换活动清单，[重开](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L3465-L3513)在双方都提供模型身份时核对。缓存[不支持任意裁剪](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/palimpsest/mlx_x0/qwen4_hkv.py#L471-L505)。这些机制适合复用完整前缀，不能直接承担本机单轮内部分接受的事务。

[推断] 先区分预测元数据和推理状态。若旧集合只用于搬运，丢弃它最多导致下一次多等。若旧集合参与 attention，刷新年龄、相位、上一轮选块、追加行和按哪种输入粒度建成历史都会影响下一行。同一串 token 经多行预填或逐步生成，走的恰是两条不同的检索路径。**仅检查前缀哈希相同就复用旧状态，证据不足。**

[待验证] 在 [03](README.md#r03) 的已有状态合同内做下列负控，每个错误都要先被检测到。

| 触发 | 必须观察到的行为 | 最小反例 |
|---|---|---|
| [StateTxn](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/kvcache/src/lib.rs#L116-L196)从已提交位置 `p` 打开一步，接受 `a` 个草稿 | 提交端点仅为 `p+1+a`，额外采出的 token 尚未消费。拒绝行不得进入后续 K/V、池化键、卷积、递推、预测来源或可恢复清单 | 从 `p mod 4=3` 开始并跨两个块，仅接受锚点，换不同后缀续跑。被拒行曾封满的块应按新历史重建 |
| 临时结果跨流返回、取消、槽重用 | 键至少区分模型与运行档、会话、代、层或访问槽、绝对块和有效末端。失效回包丢弃，底层写入完成前目标仍被持有 | 延迟旧代读取，取消后复用同一数字槽。不得命中新代同编号块，也不能提前归还缓冲 |
| [检查点](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/state.rs#L619-L644)、停放恢复与分叉 | 先结算未决状态。连同[尺度、索引](https://github.com/lkyprogramer/inkling-4090-engine/blob/ebb983aea0a6ec027587de37315880430cdd9d32/crates/model/src/qwen4/session/state.rs#L462-L491)、GDN、PLE、草稿取点和部分块一起复算。相同布局下仍核对权重、分词、位置、精度、策略和前缀身份 | 在 3/4、255/256、511/512、刷新前后与滑窗回绕处分叉。分别关闭父分支、恢复子分支，连续多步对照未停放路径 |
| 单步和多行验证 | 精确臂对每一行重算当前 QSA，拒绝后只用已提交历史预测。若要让过期块影响输出，另定义逐祖先串行的状态转移，再验证批量路径等同 | 固定下一行输入，在相同前缀分别做 1 步、多行验证、全拒、部分接受和多行重放。首个差异定位到层、行、块或递推状态 |
| 文件式归档 | 旧代可读、新代完整后才发布。容量用尽、截断、文件与元数据错代、读失败必须拒绝错误快照并走已有恢复或重算 | 只在独立测试目录模拟一项失败，验证旧代未变、未发布增量不可读、分支相互隔离、无残留持有者 |

[事实] [安全说明](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/SECURITY.md)把静态文件保护、运行中主机和整代回退分开。GQA 没有同等的持久化支持，vLLM 路径也不能沿用其加密结论。[另一次 128K 三组配对](https://github.com/ashhart/HKV/blob/c4f6dca86d3561062c38acea929e9e09b0f889af/reports/phase10_v030_crypto_receipt.json)中启用保护后预填耗时约增 24.01% ± 3.05%，文件约增 0.47%，384 个贪心 token 相同。比较双方都是 HKV，不能据此认定对原模型无损。若将来确需文件缓存，权限、来源身份、保留和清理策略单列，私有题及生产内容不出原机。

<a id="experiments"></a>

## 7　下一步只回答能改变决定的问题

### 7.1　已有真实选块先排除一个捷径

[事实] [第三批 CPU 回放](CPU_Third.md)使用历史 Q4-10a 同一条 6,144 token 样本。第 3、39 层各五份选块记录在层内逐字节一致，故每层只取一份。只看位置 4,096–6,143，每层 2,048 行 × 512 个完整块，共 1,048,576 次引用。不含部分块和所有解码时序。前两列都以全部引用为分母，最后一列只计算冷块引用。

| 层 | 相邻 2/4/8 行组内可去重的引用比例 | 每 1/8/32 行更新一次旧集合，覆盖当前引用的比例 | 最近 256 完整块常驻，32 行更新时仅看冷需求 |
|---|---|---|---|
| 3 | 43.421% / 67.755% / 81.572% | 86.862% / 80.090% / 76.721% | 覆盖 70.848%，漏 192,403 / 659,997 |
| 39 | 43.391% / 67.640% / 81.506% | 86.847% / 79.426% / 75.326% | 覆盖 69.701%，漏 204,277 / 674,193 |

[推断] 设本行原生完整块集合为 `S_t`。组内去重看 `1−|∪S_t|/Σ|S_t|`，旧集合覆盖看 `Σ|S_t∩P_t|/Σ|S_t|`，`P_t` 取每组开始前一行的真实选择。两行同为 512 块时，组内去重等于这对相邻行交集比例的一半。两个现象可同时成立，**值得量共享加载，不能免除补缺。** 最近 256 个完整块是 1,024 token，和作者 512 token 热窗不同。旧集合代理没有模拟作者的候选箱、后继、局部补充、追加策略及异步执行。两层同一短前缀没有测到大于 400 箱的分支、真正的多行验证、L2 命中或 200K 带宽。

### 7.2　按依赖做最小区分实验

[待验证] 下表给出现有方案里的执行次序。先冻结输入、可见行、检索预算、时序和停止条件，每次只改一项。多余的 arm 在前一项无价值时直接取消。

| 次序及现有方案 | 唯一变化与必要对照 | 否决或晋级依据 |
|---|---|---|
| ① [RF04](Refract-Qwen4-Inkling-SM89-Optimization-Exploration.md) 同槽读取 | 原生逐行对同槽 2/4 行共享读取，8 行只作上界。固定 FP8、索引、每行列表、块顺序、归约和尾掩码。原始列表、排序归并、位图查表分别计建表与消费成本 | 先看当前 8K、32K、128K、200K 的真实多行分布和实际执行内核。量 L2、DRAM、额外寄存器与共享内存、整轮和每输出 token。若连全模型 3% 的可信空间都没有，停止该内核 |
| ② [QH00](LoopKV-WriterReader-QSA-CopyHeads-SM89-Exploration.md) 质量归因 | 固定输入与候选数，先查源块是否在本行原生集合。原生有、预测无则补原块，原生无才比较等预算 gold 与 sham 替换 | 前者是搬运遗漏，后者才检验选择器。看源和干扰项分数、首个错 token、换名反事实。原生日志本身错误或安慰剂同效时停重排 |
| ③ [VK01](VLLM036-Qwen4-SM89-Mixed-KV-NVFP4-Exploration.md) 与 [MF00](MFlashKV-Qwen4-SM89-LongContext-Reserve-Exploration.md) 容量 | 同一实际到达序列比较原池、减少不必要的换出、可行时等精度增池、索引按实际行映射。逐区对账峰值、等待、映射失败、主机会话和 PLE 争用 | 不再缺容量则停止。只差少数页时按 [12](README.md#r12) 验最小改动，不能以热窗很小为由跳过完整账 |
| ④ MF01 纯搬运预测 | N 全驻、E0 精确按需、E1 最近提交行、E1 固定 8/16/32 行、E2 跨层提前量、E3 知道未来但服从同带宽和缓冲上限。再固定完全相同的预测列表，对比同相、错峰、错峰加异步 | 只移动发起时间，消费都用本行原生结果。测截止前有效字节、按时覆盖、补读、过早驱逐、浪费、p50/p95/p99 与主路进展。若 E3 每轮省不到 0.25 ms、端到端省不到 5%，也不能新增可用容量，即停。预测至少隐藏可行上界的 80% 才进实机筛选 |
| ⑤ MF02 原精度 RAM | 用紧凑暂存区与固定地址，保留完整 FP32 索引。分别量只读、真实拷贝、争用和消费。与相同预算下整槽停放及重算比较 | 容量线须净省至少 512 MiB 或新增能准入的真实组合，主路 p95 回退不超 3%、吞吐回退不超 2%。纯提速按每解成本比的配对 95% 上界 ≤0.90。未达标撤暂存路径 |
| ⑥ 有真实瓶颈才独立启动 | 反复重读拖慢冷预填才比较 MF04 按层方案。主存也无法容纳才考虑 MF05 独立普通文件试验。若仍需改行为，拆成索引降精度、截箱、额外邻块进入注意力、周期冻结、异步旧查询、驻留奖励各自一臂 | 预填线要求净收益至少 10%。任何近似先测跨刷新边界的独立留出流与长任务，含近名、跨文件、被更正事实、缺失和连续工具轮。不要把改质量的结果和纯搬运合并 |

[待验证] 检查刷新要覆盖 102,656 前后、整数块尾及 `ri−1/ri/ri+1`，让问题在刷新后突然转向远处未见块。每条持续生成至少跨多次实际刷新，记录每层何时真的读库、何时才使用。先对同一固定输入逐行看选集、保留的 softmax 概率质量、KL、top-1 和输出误差，再独立自由生成。若某臂扩张到 560 块，另给同字节的当前查询对照，避免把多读误判为更会选。精确剪枝只有在未读块的保守上界严格低于当前截止分，或同分也确认无法赢时才跳过。若高维边界太松，回到原生全扫。

[待验证] 所有候选沿用[验收标准](README.md#gates)与[任务级测试](../../../ledger/tools/q4/taskbench/README.md)。同窗 A B B A，先过同版本 0.99–1.01。逐位同做固定回放，数值变化加至少两遍真实任务，行为变化全 55 题每臂至少三遍。按题配对、保留重复层级，比较通过率差的 95% 下界与 −3 个百分点，任一域点估下降超过 5 个百分点即停。报全部尝试的墙钟和模型时间除以通过数，同时报通过数、思考 token、工具成本与 [v1](../../../ledger/tools/q4/taskbench/v1.json) 差异。

[推断] **回滚单位是一次独立改动。** 仅换读取方式时丢弃预测与暂存，待在途写入排空，恢复逐行读取。若换了精度、选集或写历史的策略，隔离该版本快照，从原生可信前缀重算，禁止把近似历史继续交给原生对照。未经过上述门槛，保留当前全驻和整槽停放路径，不将论文、作者数据或 CPU 回放标为部署结论。
