# NaBi 技术迁移：NemoChonk-95B SM89 异构专家与 NoPE KV 中心化独立探索方案

> 版本：2027-01-02 v1.0；固定证据截至北京时间 11:08。  
> 对象：自研 inkling-4090-engine（Astral Rust/CUDA），重点为 NemoChonk-Nano-95B-A7B-Preview GSQ-RCO IQ3_XXS，保留 IQ2_S 对照；Qwen4-35B-A3B 继续使用现有 GSQ-RCO IQ3_S 混合权重。  
> 硬件：RTX 4090 24 GiB / SM89；Xeon Silver 4216 16C/32T；约 62.5 GiB 可用 RAM；PCIe Gen3×16，历史 pinned H2D 8.1 GB/s，旧异构实验 12.3 GB/s，须按 N0 复测。  
> 本文定位：在 v3.0.566 的 N0–N6 自研路线中增加小型、可证伪的技术检查，不是替代该路线的另一份接入方案；不修改现有引擎、生产服务、权重或台账。新实验和实现一律 NOT_RUN；仅有明确标注的合成 CPU 算术演示。  
> 证据方法：两位 Astra 6.2 Max 分别审计 NaBi CUDA 源码及量化制品，汇总者复核其声明、数学和当前台账。没有下载权重或运行 4090。

## 0. 执行摘要

**先完成 95B 原生计算图、严格 CPU/GPU 等价、热点专家缓存及真实 130–200K 单会话基线。NaBi 最值得带入的是 K-only 中心化的数学分解，以及专家存储描述中明确区分量化格式、位置、字节量。**

| 优先级 | 增量 | 并入原阶段 | 触发与收益条件 |
|---|---|---|---|
| P0 随主线 | 专家描述符及原始字节独立 oracle | N1/N2；沿用既有槽池设计 | 接入真实 GGUF 时自然覆盖；不新增格式 |
| P1 条件 | NoPE K-only 中心化，FP8 K→4bit K | N3，BF16/FP8 基线完成后 | 真实容量不足/未掩盖访存等待，且 K-only 精度及端到端均过门 |
| P1 随主线 | CPU/GPU 跨放置一致性与混合精度的工作表 | N0-a/N1/N2 | 迁移精确整数累加及固定归约思想；现有 IQ 格式优先 |
| P2 技术储备 | Qwen4 PLE INT4，主存压力专用 | 独立触发，不进 95B 队列 | 实际 major faults 或 PLE 等待成为瓶颈 |
| 参考 | NaBi 3.25 对等专家字节黑盒比较 | 仅未来有明确需要时 | 不抢占 95B GPU 时间，不直接替换现用模型 |

本方案不要求另行改造 Qwen4、重跑已经关闭的公开语料逐层挑选量化，也不要求为 NaBi 格式写完整加载器。用户的目标是自研引擎逼近异构模型的硬件极限，因此**外部引擎只提供对照参数和可迁移原理，不以是否比过外部引擎决定停止自研**。

## 1. 固定证据与项目现状

| 对象 | 固定版本 |
|---|---|
| NaBi 上游 | [main/v0.5.1 5f9a87c172e9e9c77d56109680cf3e932fbf1393](https://github.com/colt2822/nabi/tree/5f9a87c172e9e9c77d56109680cf3e932fbf1393)；MIT，Qwen4 文本 v5 单独 CUDA runner |
| NaBi 2.25 模型 | [HF c9b380854c0e81265c9ea12728338ccc1e4b6dea](https://huggingface.co/colt2822/Qwen4-35B-A3B-NABI-2.25bit/tree/c9b380854c0e81265c9ea12728338ccc1e4b6dea)，Apache-2.0；自有二进制，不是 GGUF |
| 用户引擎 main | [7e6a0ecfd467047bee36a5e39761ad42e181a201](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201)，本次未验证实际服务正在运行何版本 |
| 用户台账 | [cc5e0e05e0904c797a2f146e4686b8403ac6abfb/v3.0.566](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/ledger/CHANGELOG.md) |
| 95B 执行入口 | [部署方案 v3.1 第0节（唯一入口）](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/projects/research/2027/0102/NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md) |
| 参考计算图 | [llama.cpp 1642219b9d39a152f273ed18627efc509affa075](https://github.com/ggml-org/llama.cpp/blob/1642219b9d39a152f273ed18627efc509affa075/src/models/nemochonk.cpp#L282-L374) |

### 1.1 现有基础与不能重复的工作

- v3.0.563：18 个 PR 处理完，GPU selftest 1083/1083，当前和 Z10 输出对拍各四组 102/102，内核机器码未变，未部署。共享 GGUF 预检已经实现。不得为 NaBi 再做一套无关加载器预检。
- v3.0.564：Kaggle 公共文本逐层混合筛选三臂全部失败，K122 预测相对误差 0.852，在本地却变成 1.082；Z10 虽有任务改进信号但增加 1.99 GiB，且成本较高，现用专家保持默认。不能把公开语料分层排名当成 95B 或生产 Agent 的选型依据。[真实回执](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/ledger/tools/q4/results/q4_kaggle_mix_20270101/README.md)
- v3.0.561：Qwen4 低位 V（3 位 / 4 位 / 3 位加变换）未通过既定 KL 门，追加 KL 最小仍为短 0.0065、长 0.0098，门为 0.0016。此次仅讨论不同模型的 **K-only** 条件支线，绝不能将其变成重开 Qwen4 V4。
- v3.0.565–566：Qwen4 和 Inkling 暂无独立新项目；NemoChonk 自研为主，N0 与 N1 可并行；先用原权重和 BF16，后评估 FP8。现有 N0/N1 的 CPU 精确参考、N2 图切分、N3 长提示分层推进、N5 MTP、N6 长时间任务验收继续执行。
- Tundra / Marrow 先前已建议独立原始字节 oracle、槽池与失败隔离、冷启动成本归因。本文按实际专家格式 ID、跨设备数据契约加细检查，不另造又一个 packer 或存储系统。

## 2. NaBi 实际做了什么：硬证据与边界

### 2.1 量化定义

NaBi v5 每层 256 个路由专家，40 层；每个专家 gate、up、down 皆为同种格式。F_HIDDEN=2048，F_INTER=512，因此路由权重总数：

N = 40 × 256 × (3 × 2048 × 512) = 32,212,254,720。

32 行×128 列为一个 panel；2-bit 码（四个奇数水平 -3,-1,1,3）+每行每64元素 FP16 scale 合计1152字节（2.25bpw）；3-bit 八个奇数水平 -7…7 + scale 共1664字节（3.25bpw）。3.25 的 pack 已重排成 CUDA 读友好布局。路由 bank 一次保存 256 路由及 1 共享专家，refs 的高位标记 2.25，低位以64B为偏移单位。共享专家恒3.25；packed attention 3.25，router/embedding BF16，head Q8，PLE sidecar INT4。

| SKU 标签 | 高位专家/层 | 低位专家/层 | 路由有效平均 bpw | 仅路由专家精确布局容量 | 对现用12.219 GiB差值 |
|---|---:|---:|---:|---:|---:|
| 2.25 | 64 | 192 | 2.50 | 9.375 GiB | -2.844 GiB |
| 2.9 | 166 | 90 | 2.8984375 | 10.869 GiB | -1.350 GiB |
| 3.25 | 256 | 0 | 3.25 | 12.1875 GiB | -0.0315 GiB |

不计 shared、MTP、embedding、非专家、alignment/toc、KV、工作区或显存驱动。2.25 .nabi 文件约 13.39 GB，INT4 n-gram sidecar 10.56 GB，不能把全部磁盘体积当 GPU 显存。量化包本身非 GGUF，标准 loader 不支持。公开源树未找到注释中提到的 qwen4_export.py：专家选择具体算法、校准数据、拟合细节不能完整复现。可读源码与公开权重不等于开源训练流程。详见 [v5 格式说明](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/docs/QWEN4_NABI_V5.md#L96-L123) 和 [kernel 常量、2-bit unpack](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_moe_fast.cuh#L28-L91)。

### 2.2 作者 4090 结果（非本机结果）

| Qwen4 pack | 512K plain (tok/s) | Hybrid (tok/s) | 512K prefill | HumanEval pass@1 |
|---|---:|---:|---:|---:|
| 2.25 v0.4.0 | 175 | 255 (MTP 单独236) | 9–9.4分钟 | 139/164 (84.8%) |
| 2.9 v0.4.1 | 173.7 | 286.8 | 80.3s | 146/164 (89.0%) |
| 3.25，8631a86 | 176 | 288 | 约80s | 152/164 (92.7%) |
| llama.cpp UD-IQ2_XXS | 不同缓存/模型 | — | — | 151/164 (92.1%) |
| llama.cpp UD-Q4_K_M | 256K/512K OOM（该旧设置） | — | — | 153/164 (93.3%) |

来源 [NaBi README 分档及速度质量](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/README.md#qwen4-speed-and-coding-quality)、[同卡复现方案](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/docs/BAKEOFF.md)。长档 512K 是 523776 输入加 512 输出；不同版本、不同 pod、greedy/no-think；3.25 对 2.25 逐题胜16负3，p=.004，但不等于单独权重量化因果。新 chunked prefill 512K 约79–80秒，旧版慢是实现差异；新旧切块 logits 不是逐位相同。2.9 的 512K 输出 8-gram distinct 约51%，复制草稿会被有利文本抬高。检索三处 code 的单提示不能替代 55 题 xhigh Agent 回归。

2.9 HTTP 在温度1、top-p .95、top-k20 时报告代码393.7 t/s，关闭草稿191.7 t/s；约342–400输出，三次中位数；不是长上下文实质填充海量新代码证明，更非并发吞吐。原版 runner 2.25 4090 峰值16249MiB 只对指定旧测量有效。v0.5.1 提交明确未重新在 GPU benchmark，不能将旧测量伪装为最新实测。

## 3. 为什么不是 NaBi 权重量化移植，而是 95B 设计增量

### 3.1 NemoChonk 的结构与目标

95.2B 总参数、6.7B 活跃，每 token 28 个 MoE block×top10=280 路由专家；每层512 experts，专家 latent768、intermediate4096，两个投影 up/down，原生 squashed ReLU²；8 层 DSA 16 query heads×256、单 KV head×256，独立 indexer 的4 query heads×128 和单 index key，top2048；NoPE。循环三次 Householder 更新，衰减仅第一遍、输出仅最后一遍；残差流与共享专家的依赖关系以原生参考为准。

固定 GSQ-RCO 3.00bpw IQ3_XXS 权重：
[ISTA 固定发布 e914438](https://huggingface.co/ISTA-DASLab/NemoChonk-Nano-95B-A7B-Preview-GSQ-RCO-GGUF/tree/e91443894077fb5c48c426c242fe05e277bf9137)，实际34.46753 GiB（37009231456 B）；SHA256 2cf406d8e2e4d1ac09012c77a5e47a0933ff91d2a80b174dffa053b067285276。路由专家 30.492 GiB，CPU embedding 1.5 GiB，GPU 静态约2.457 GiB。IQ2_S 2.75备选31.713 GiB，仅依据正式主线对照，不自动换。
- 当前配方 11 种专家尺寸（同层尺寸一致），IQ3_XXS up+down 平均2,283,813 B；GPU 只是热点，CPU 直接计算或按需 H2D。
- N0-a 必须复测 31GiB锁页、CPU AVX2/256-bit VNNI、PCIe pinned 与并发争带宽；已知配置下 CPU 专家历史估算43.5µs/MB，PCIe 81–123µs/MB，不能代替本卡真实 N0 数据。
- N2 两段 graph：从同残差得到 router/latent，CPU 执行未驻留专家，GPU mixer、共享专家与已驻留路由专家并行，等待结果后固定路由次序归约。
- N3 130K/200K plain 首目标 ≥100/85 tok/s，130K 冷读≤25秒；是原计划的初始目标，并非本文件新承诺，也不构成自研停止线。

### 3.2 新迁移点 A：NaBi K 中心化在 NoPE 模型更简单

NaBi 的 Qwen4 实现先对 K 归一化，前16 token 用半精度记录，拟合 mean，再重新编码前16行。存储 R_p(k-μ) 之后，注意力打分补 q·R_p μ。RoPE 旋转的64维需位置相关补偿，其他192维对同 query 是常数，可在 softmax 消掉。[写入和重编码](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_prokv.cuh#L47-L105) · [补偿公式](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_moe_fast.cuh#L335-L347) · [gather 实现](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_moe_fast.cuh#L648-L700)。

**Nemo 的 NoPE 条件下，可避免额外逐位置修正：**假设最终入选位置集合 S 固定，每个真实 K 都减去同一向量 μ：

z'_i = (q·(k_i−μ)) × scale + b_i = z_i − (q·μ) × scale。

因此在实数域，softmax(z') 完全等于 softmax(z)。这里 b_i 必须是独立于 K 的原有位置偏置/掩码，且所有参与归一化的真实或虚拟 logits 都遵循同一平移。不能因为 NoPE 就无条件断言整个 attention 无损。实际 FP32 求和次序、BF16/FP16 存储、INT4 量化和反量化都有误差。

原参考 [build_mqa L310–316](https://github.com/ggml-org/llama.cpp/blob/1642219b9d39a152f273ed18627efc509affa075/src/models/nemochonk.cpp#L310-L316) 直接构造 q/k/v，调用同一 attention 入口并传独立 top-k，未在该函数应用 RoPE；仍需沿共享 attention 内部确认 softcap、sink、mask 和 score 精度。这里采用 Nemo 实际投影出来的 K，而不是复制 NaBi 的 Qwen K norm。
**必须区分 DSA cache K 与 indexer K**：后者经过独立投影、归一、带权的 ReLU 类稀疏打分和 top-k [L344–374](https://github.com/ggml-org/llama.cpp/blob/1642219b9d39a152f273ed18627efc509affa075/src/models/nemochonk.cpp#L344-L374)，一般不具有该平移不变性。绝不中心化 indexer，V、MTP、GDP/Householder、残差均不动。

### 3.3 实际可释放多少容量

只算 8 个目标 DSA 层的 K；每层单 head、256维；FP8 payload 每行256B，INT4 group32 的块为16B码+2B FP16 scale，8块每行144B。实际原 FP8 合同若还含 scale 或 FP32 metadata，按实物差额重算。绝对理论上界为无 scale 的128B/行。以下不计 allocated page 对齐、共享 cache、临时工作区或 MTP。

| 总 token | 原 FP8 K payload | 4.5bpw K | 净理论省（未计额外 metadata） | 平均2.284MB专家等效 |
|---:|---:|---:|---:|---:|
| 8,192 | 16 MiB | 9 MiB | 7 MiB | 3 |
| 32,768 | 64 MiB | 36 MiB | 28 MiB | 13 |
| 131,072 | 256 MiB | 144 MiB | 112 MiB | 51 |
| 204,800 | 400 MiB | 225 MiB | 175 MiB | 80 |

200K 时 FP8 K→纯4 bit 理想上界200 MiB，实际4.5bpw例为175 MiB。中心向量 FP32 8×256×4 = 8192 B；校准16行 FP32 约128 KiB，加 epoch/计数，再按实际页和 scratch 对账。若与 BF16 起点对比，K 可省更多，但绝大多数由已计划的 FP8 取得，不算本文增量。175 MiB 相当于原 17.8 GiB 估算专家池的约0.96%，全体14,336位专家中的约0.56%。空余不能自动转成80个槽：11尺寸桶、KV增长/回收、实际页粒度决定可用槽，而且需要这些槽真能改善命中。

**性能上限推导（不是测量）**：NoPE 目标 DSA 的每步最多取8层×2048×256 K元素。若每次只读一次，每步 K 原始 payload约4MiB，降为约2.25MiB，仅省约1.75MiB；按946GB/s历史显存读带宽表示约2µs理想传输量，真实因不同 query、重复访问、解包和归约而变化。单请求 tok/s 不能凭此宣称提升，主价值是容量解除后的冷专家暴露等待而非 attention 直接提速。
以95B 280 experts/token×2.284MB、H2D=8.1GB/s示例：命中字节率改善1个百分点，链路单独等待上限可减少约0.790ms/token；改善0.5pp约0.395ms；CPU 冷算按43.5µs/MB，相应节省约0.278/0.139ms。由于 CPU/GPU/PCIe 重叠，这些上限不能相加，更不能把静态容量1%等同1%命中，更不能将上限当实际端到端。记录实际 exposure 与 bytes-hit 才能判断。

## 4. WP-NB0：合并 N1/N2 的异构字节与放置契约

状态 NOT_RUN。费用：控制机 CPU；与现有 N1 loader 和 N0-a 微基准同批，不另加 GPU 窗口。保持现用 GGUF，不从 NaBi 自有格式重写95B。

### 4.1 描述符最小接口

建议的逻辑字段（不是要求新建统一引擎）：

~~~text
ExpertRef {
  artifact_sha256, layer_id, expert_id,
  projections: [
    {tensor_id, quant_type, logical_rows, logical_cols,
     physical_offset, packed_bytes, block_cols, block_bytes, alignment}
  ],
  tier, slot_id, slot_generation, lease_epoch
}
~~~

- 逻辑层、专家、projection 独立；两投影与 gate/up/down 三投影由列表表达。NaBi 的高位标记只是其文件契约，用户已有 11 个 IQ 尺寸，不采用 bit31 私有约定。
- host canonical 描述与设备只读发布表分开；缓存表只在 token/verify commit 边界更新。每个工作项携带 slot_generation，若被替换或生命周期不符则拒用旧引用；CPU 算和 GPU 算结果回归相同次序。
- 所有权重原字节来自真实 GGUF，独立 oracle 不能复用待测 packer 的 offset 算式。先用小型、不同形状/类型/offset 边界的合成 fixture，后用实际单层几个专家，再生成全量 streaming digest；不复制额外34GiB进RAM。
- 32×128 panel/DP4A 有效的关键是奇整数码与 int8 activation 配套。NaBi 用符号位掩码/OR 得到 32×levels 并 DP4A 点积，再按整数右移恢复，最后固定 fma 次序；它不是 IQ3_XXS 码本。保留本地每32元素激活量化和 IQ references，不强行套奇数 levels 或重新量化已有 GGUF。
- CPU/GPU 同一专家 reference：整数块积按证明的值域求和（s32），scale 读取和浮点乘/加顺序明确；激活、squared ReLU、tanh/clip 以原模型数值为准。固定 route rank 顺序，严禁为了合并专家而改变非结合浮点归约。N0-a 做 AVX2/VNNI 与 GPU 整数基准，真实形状 4096×768、768×4096；使用 1、2、4、8、12、16 线程，冷热状态分别测。NaBi 没有可替本机的 95B CPU kernel。

### 4.2 压缩策略接口（储备，不做量化）

后续若 95B 的真实任务质量和容量测量发现值得探索的非均匀位宽，可让相同描述符表达每个专家不同 dtype。**同一专家格式选择需要本地真实路由分布和误差的独立留出验证；热度用作放置优先级，不自动等于精度敏感度。** 不做公开语料逐层挑格式，不允许使用低位 NaBi 格式冒充 GSQ-RCO。若将来有新品质数据，固定总专家字节预算，先做每专家误差/校准权重与 held-out task 增益核验，预算达到原方案才写 kernel。没有同模型等字节证据不启动。

## 5. WP-NB1：NoPE K-only 中心化 CPU 数学与数值门

状态 NOT_RUN（真实模型）。合成演示已执行，只验证算术恒等和负控，不是模型效果。

### 5.1 先冻结 4+1 臂

| 臂 | K | V / index / selection | 目的 |
|---|---|---|---|
| H0 | 原 FP32/BF16 参考 | 固定参考 | 数学与质量基线 |
| H1 | 高精度 K−μ，计算时不补偿 | 同 H0 | NoPE shift 恒等、mask、softmax、分段归一 |
| H2 | FP8 K，现行 N3 原生基线 | 固定 FP8 V/原 index | 实际比较基线 |
| H3 | 普通 INT4 K，无中心化 | 同 H2 | 单独低位量化的损失 |
| H4 | INT4 K−μ，固定 per-session/per-layer μ | 同 H2 | 中心化提供的真实增量 |

H0/H1 同精度且相同归约、相同候选；H2/H3/H4 固定 quant group、rounding、clamp、零 scale、异值策略，同样 byte budget，避免用 H0 总误差伪称 H4 改善。H3/H4 可用 group32 对称4bit，scale FP16，另测试 group64 但不混同总字节；码本先固定 -7…7，非零 scale 采用一致规则。若 H1 不通过，应先检查 sink、softcap、额外 bias、分块独立 μ、隐藏状态差异；不得直接写 H4 kernel。

### 5.2 μ 的定义与边界

NaBi 前16个归一化 K 拟合均值只供参考。Nemo 本身不是 Qwen 的 K norm：应从真实写入 DSA 层前的目标 K 提取，按绝对有效位置 0..15 选择，使用固定 FP32 累加、按位置顺序。首轮 W=16 作为一个固定试验配置；W=32 等扩展只有独立数据证明16不稳才另设臂，不能在测试集挑最优。

必须避免不同 prefill 切块导致前16部分重编码事件位于不同位置。推荐 canonical 方案：
1. 未达16 个**已提交** token：用原精度存储，center_epoch=0，累积校准 buffer；输出与 H2 一致。
2. 达16 后：在确定的 commit boundary 拟合 μ，等待该 token 的真实计算完成；暂存新页或原子发布指针；重编码全部旧 K，center_epoch=1。
3. 位置16及之后的有效 K 必须在同一个 query 内使用同 μ；如过渡必须混合旧/新页面，则先对旧页面显式补相同常量（或统一解码至同参考），禁止混合同一次 softmax 的 epoch。
4. 以后 μ 固定。新 session reset 释放元数据；prefix share 确认 prefix hash / model hash / cache policy / epoch / μ hash 相符；copy-on-write 页不可污染另一请求。
5. 从早于16的位置 rewind 必须恢复 epoch0、校准计数和真正 K；不能继续使用后来的均值，否则违反因果及 cold/warm parity。MTP 草稿产生的未接受 token 不得参与 μ；verify 跨16先按原精度安全处理或切小 verify，不让 rejected suffix 影响 canonical 状态。
6. 旧 page 的 FP8/INT4 format 与 center metadata 必须在 StateTxn 同步记录，不得从 compressed bytes 猜 epoch。与 N3 checkpoint/rollback 事务一起验收。

**分段 softmax 注意**：若所有 shard 的 K 均减同一个 μ，任意 shard 的 max 整体偏移相同，LSE merge 权重不变；每页各自 mean 会产生不同 offsets，在分块合并时必须还原，否则数学错误。本计划只允许 session-layer 级恒定 μ。虚拟 sink 的 logit 要同样平移或在 FP32 原坐标恢复；对 softcap/tanh 等非线性不能直接使用 shift 恒等，应该在非线性前补回原分数。此项不能通过人工忽略 sink 获得假 PASS。

### 5.3 合成 CPU 验证（已运行；不是模型校准）

纯 Python float64、seed314159，64个256维 K，人工均值偏置 + 小高斯噪声，μ取前16，q随机；int4采用每32行组最大值/7、round-to-even；只验证数学。结果：
- H0/H1 softmax 最大绝对差 6.94e-18。
- 人为保留一个 logits=0 未平移的虚拟 sink 时，差2.21e-4，负控确实揭示错误。
- 普通 K4 最大概率误差0.00593，中心化 K4 0.00146；这是**刻意构造偏置分布的演示**，不能据此声称实际模型精度提升，且 scale 使用 float64 简化未模拟 FP16 舍入。
后续 CPU oracle 扩展随机正负均值、无偏置、稀有异常值、多头、不同 query 方向、sink、mask、自回归位置、按块 LSE 以及 FP16 scale，生成明确的反例。模型实测必须另用独立 held-out 原生 K，不以合成结果判立项。

### 5.4 真实诊断样本合同

- N1/N3 已经需要抽取真实 QSA/DSA K/V/index；优先复用固定 token-pair trace，若没有相同模型/历史模式的记录，不强拼、不单独申请长 GPU 窗口。
- 层覆盖全部8个 DSA 层，长度 8K/32K/131072/204800，短临界0/1/15/16/17、2047/2048/2049、每页末端、最后有效 token、EOS。按代码、自然语言、相似标识符、跨文件检索、长推理分层，按整 prompt 留出，校准与测试隔离。
- 冻结每个 query 的真实 top2048 和因果 mask，记录 Q、K、V、候选位置、index hash、dtype、prefix hash、position、layer、shape、reference logits；逐 token 不可见完整数据只存统计及明确授权的本地 trace。
- 记录 K 每维均值/方差、group absmax、饱和率、量化 MSE/CVaR、query-weighted 误差、QK KL、attention output relative L2/max、最终词表 KL/p99、margin 翻转；cosine 只能辅助。遇到非有限数不得吞掉错误。

## 6. WP-NB2：实装条件、可复现 A/B 与正确性合同

状态 NOT_RUN，**只有 N3 完成 BF16 和 FP8 两档、N2 热点池已经可用、WP-NB1 真实数值门过线且实际有容量压力才开**。建议在隔离 worktree 上实现一个默认关的研究 flag，例如 NCC_K_CENTER4（实际命名遵守现有项目），只影响目标 DSA 的 K；H2 仍为原路径。先 CPU reference，再用 SM89 CUDA 既有 sparse gather 结构接入 INT4 K 解包；V/index/选块、GDP、MTP、输出头保持原样。不要引入 NaBi 的依赖未保证 blockIdx 启动顺序的 CTA 自旋融合（[作者明确说明](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_moe_fast.cuh#L8-L20)）。保持显式依赖与可重放 graph；需要降级就用安全逐 launch 路径。

### 6.1 消融矩阵

| 组 | 固定因素 | 唯一变化 |
|---|---|---|
| A/A | 同权重同 cache/路由/长度/采样，相同二进制 | 重复先测自然噪声 |
| A/B0 | N3 FP8 K/V，固定 index | 仅高精度减 μ 并恒等对照 |
| A/B1 | 相同总 K 字节，V/index相同 | raw4 vs centered4 |
| A/B2 | 相同总显存预算、相同工作区和 draft | FP8, K-only4；释放页确实转为专家槽 |
| A/B3 | 同一量化策略/μ 哈希、状态归属 | 单 token / 宽2/4/8 / 多种 prefill 切块 |
| A/B4 | 同一模型、同 token prefix | cold、warm、restore、rewind到15/16、截断、部分接受、拒绝、取消、EOS |
| A/B5 | 同题同工具同推理强度和随机数 | 130K/200K xhigh真实长任务、失败计入 wall |

强制记录同 request/step 的真实 backend、峰值 GPU/RAM、K缓存 payload/metadata/reservation、slot 个数/字节、实际 hit bytes、CPU 专家时间、PCIe bytes 和实际没被盖住的等待、TTFT/TPOT/P90/P95、接受长度、每成功任务秒数；冷/温前缀分开，固定实际输入而非配置上下文。使用普通无 profiler 的计时作最终速度；采样诊断预算单列。驱动、GPU clocks/power/temp 只观察，不改锁频设置。ABBA 或随机配对、至少三轮，主要门用按整 prompt 聚类的 bootstrap 区间而非独立 token 数。

### 6.2 冻结验收与退出条件

数值门以 95B v3.1 原合同为主，而不是照抄 Qwen4 的容差。建议在首个真实实验前由维护者冻结本文附加门；以下是**拟议**值，不是已通过的结果：

- H0/H1 float64 oracle softmax 最大差≤1e-10（对合理尺度且稳定 softmax）；FP32、BF16路径按同精度 A/A 误差及原主线合同，不强行声称 bit-exact；原正常 K 写入未经研究 flag 必须逐位不变。
- H4 相比 H2 的全词表 KL、p99、top-1 和 margin 翻转，各独立分布/长度都不得突破 N3 允许的已冻结质量门；不能用平均分掩盖相似标识符、长文检索、工具/编码退化。主线数值实现对 llama.cpp 相对于其自身换批差异目标≤1.2，>1.5 不放行；量化臂额外误差还需单独评估，不能拿比值替代任务评审。
- H4 必须在同字节预算上相对 H3 有稳定的 held-out 质量改善，否则不加入中心化机制。
- 真实增量峰值显存至少释放128MiB@200K（拟议工程筛选，避免 metadata 抵消）；释放的不能是未用到的冗余 allocation。实际新增专家槽与热点命中字节、未覆盖等待必须关联到原因。
- 在同内存预算、同级别准确度下，每 committed token 的端到端模型时间改善≥3%，或解决原先真实不适配的 200K 目标且实际质量不退化（单独报告容量价值，绝不虚称速度提升）。更小效果只作技术储备；自研 N4 其他优化不停止。
- 长任务使用当前 55 题×预先约定的重复数，xhigh/max 映射须以模型真实接口为准；所有超时、工具参数失败、截断计入分母。依据主线事先冻结非劣门，同时报告 wall/success、model seconds/success 和最坏任务；没有统计证据则不部署。
- 真实 prefix restore、reject、cancel、reset 与新进程复现必须验证，不以 teacher-forced KL 代替采样或完整任务质量。

失败处理：未达到容量或收益则 NO_BENEFIT；不满足数学/质量则 NO_GO（该候选关，不改变自研主线）；未取得配对数据则 BLOCKED/NOT_RUN；成功才允许建议在独立真实服务候选上验证。feature flag 默认关闭，重启恢复原 FP8；任何 cache policy 变化须丢弃不兼容的 cache/snapshot 并重建，不把旧中间结果跨策略混用。

## 7. WP-NB3：预算与异构热点收益的独立验证

状态 NOT_RUN，纳入 N2/N3/N4 现有日志，不另设队列。核心是解释清楚：**多装数十个专家是否真的改善运行而不是只让监控显示更高显存利用率**。

1. 以实际 pool allocation 而非总权重文件为口径。从分配器记录 11 种尺寸桶的页占用和空洞，模拟释放7/28/112/175MiB 对槽池的实际增量。按 hotness 按层布局做替换，对同一条 route trace 在相同策略/epoch 下作 CPU shadow replay；按字节分别统计请求、命中、miss、evict、占用。
2. **基线保持两个温度的热度与 N0 实测成本模型**。不要因为 NABI 混合位宽就重做热度算法。相同任务和同 commit 轨迹，对比额外预算如何改变 CPU vs H2D 决策；错过 deadline 的等待才计成本，后台 prefetch 占用内存带宽再单列。
3. 在相同 H4 质量条件下测 B2：固定总显存，让释放空间真实转为满足尺寸的槽，并确保 200K KV继续增长和回收。将释放 KV、增加 slots、不同 MTP 配额拆成三个可独立开关的试验，避免把额外 draft 带来的收益全归给中心化。
4. 若 175 MiB 只能换几十个不常用的专家，或者候选 payback 小于阈值，则保留 FP8。若后续 GPU pool 与工作区可变，新增字节也可由 BudgetArbiter 划给原生草稿；必须比对相同总预算和接受数，不预设优先级。
5. 禁止使用 NaBi 的 512K 配置声称 NemoChonk 获得 512K，当前合同只有130–200K单会话。

## 8. 仅作技术储备：Qwen4 主存 PLE

状态 NOT_RUN，不占 95B 队列。NaBi n-gram 行表含160,003,584行×128元素，每行66B（INT4码64B+FP16 scale 2B），header4096，总10,560,240,640B。原 BF16 行256B，但用户已有 [FP8 E4M3 表路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/weights.rs#L1096-L1126)，所以 payload从128到66B 的理想主存节省约9.24GiB，而非从41GB降至10.56GB的外部对照。

[NaBi 量化器](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/tools/qwen4_quantize_ngram.py#L50-L80) 每行5个裁切候选，FP16 scale 舍入后 MSE 选优，实际模型使用有损。只在本地长期 PLE mlock/major fault、缺页延迟、内存竞争已被证实是瓶颈时，分清现有 warmup 和新引入 INT4 解包；对同一 token ID/hash 行、边缘跨页、实际 CPU 读性能、输出与长任务做配对测试，不重复已完成的 pinned cache 或混合精度实验。NemoChonk 没有 PLE，因此绝不让这一项抢占主线。

## 9. 实验执行顺序与明确交接

| 工作包 | 在原路线位置 | 责任与产物 | 下一步条件 |
|---|---|---|---|
| NB0 | N1/N2 | 单层真实字节 oracle、描述符测试、CPU/GPU跨放置 | 同 GGUF 权重严格对拍、无生产变更 |
| NB1 | N3 前可先做合成 CPU；真实 trace 随 N3 | 数学契约、真实4+1臂离线结果、checkpoint contract | H1恒等及H4质量增量；有实际容量需求 |
| NB2 | N3 FP8 合格后 | 默认关 K-only 实装、单位与长任务验收 | 质量、正确性、容量/成本三门齐过 |
| NB3 | N2/N3/N4 已有日志和实验窗口 | 槽模拟、命中字节/冷专家曝光等待 A/B | 真收益才纳入候选 |
| PLE 储备 | 仅 Qwen4 压力触发 | CPU 行量化/真实 A/B | 不影响 Nemo 主线 |

预算：NB0 合成检查与 N1 同批，初始 CPU 1–2小时开发；NB1 合成 oracle 几分钟，真实数据复用成本待测；NB2 为条件项，首轮只跑 8K/32K 各3轮且失败即停，只有短门全过才运行130/200K；真实任务验收沿用 N6，不能节省而删除测试。以上为工时建议，不是保证。任何 GPU 新任务需按用户明确计划排队；本研究没有执行用户硬件。

每个工作包提交给后续执行 Agent 的最小任务包：
- 冻结硬件、引擎 SHA、权重 SHA、配置、输入/结果哈希、采样、cache policy、实验分组、主线原始阈值。
- 输出以 JSONL/JSON 和 Markdown 小报告为主；原始日志不可重复计数，oracle 输入和真实 trace 分离；不上传私人 prompt/密钥。
- CHECKPOINT: task_id、commit、start/end、arm、shape、output_digest、rc、NOT_RUN/INVALID/PASS/NO_GO/NO_BENEFIT、失败非性能原因。先收齐对照再下结论。
- 禁止研究计划被当成已实现代码；用户另行委托实施时才写具体变动，现有 N1/N2/N3 API 未建立的部分用逻辑字段描述，不虚构现成文件路径或命令。

## 10. 逐项验收清单（全部 NOT_RUN，除明确合成试验）

### NB0：格式、字节、放置（12项）
- [ ] NB0-01 读取正式模型/量化 sidecar 指纹与类型、shape、专家数。
- [ ] NB0-02 独立 source oracle 枚举第一/末专家、首末 block，所有11类尺寸。
- [ ] NB0-03 混合类型相同形状/不同尺寸负控，拒绝格式不符、截短、越界、重叠、溢出。
- [ ] NB0-04 模型原始字节与 host pinned view 一致。
- [ ] NB0-05 host slab->GPU slot 读回的 digest/offset/length一致。
- [ ] NB0-06 slot generation 失效拒绝、无 stale 指针读取。
- [ ] NB0-07 CPU scalar 与选定 AVX2/VNNI 的每块整数 dot 一致；值域证明。
- [ ] NB0-08 GPU IQ kernel 对整数块、scale、激活与 CPU reference 对拍。
- [ ] NB0-09 route rank 归约固定；CPU/GPU/cache placement 切换不改变规定输出。
- [ ] NB0-10 失败传播，禁止默默 fallback 更低精度。
- [ ] NB0-11 冷热、线程数与链路并行区分，记录真正暴露等待。
- [ ] NB0-12 Qwen4/Inkling 既有 selftest 与 golden 回归全过。

### NB1：数学、数据、质量门（12项）
- [x] NB1-01 合成 float64 NoPE shift 恒等及不平移 sink 负控（已执行，非模型结果）。
- [ ] NB1-02 固定正式 8 DSA 层及实际 NoPE 参考，检查 sink、softcap、mask。
- [ ] NB1-03 固定 q/k/v/index、候选和绝对位置，不混不同 checkpoint。
- [ ] NB1-04 H0/H1 数学与数值恒等，按独立类型记录舍入。
- [ ] NB1-05 H2/H3/H4 四舍五入、scale、异常值与饱和率。
- [ ] NB1-06 按 prompt 留出，禁止挑测试集的 μ/scale/clipping。
- [ ] NB1-07 all layers 与 8/32/130/200K 覆盖，15/16/17、2047/2048/2049。
- [ ] NB1-08 分段 LSE 合并、prefix sharing 和 epoch 切换负控。
- [ ] NB1-09 真实 K、QK、attention output 误差/尾部，而非 cosine 单指标。
- [ ] NB1-10 真实输出 KL/p99/margin 统一合同；H4 相对 H3 改善。
- [ ] NB1-11 相似标识符/多文件检索稳定，V/index/GDP/MTP不变。
- [ ] NB1-12 确认容量压力并写入决定；无必要则 HOLD。

### NB2/NB3：后端、事务、实效（14项）
- [ ] NB2-01 默认 off 与原 N3 二进制逐位基线一致。
- [ ] NB2-02 kernel SM89 编译和 CPU/GPU oracle 通过。
- [ ] NB2-03 同一候选集及 index 逐位一致，无错误 epoch。
- [ ] NB2-04 各 width 与 cut 尽量一致；不一致按原主线合同处理。
- [ ] NB2-05 cold/warm/restore，prefix hash、μ hash与 cache policy 匹配。
- [ ] NB2-06 reject、截断、EOS、reset、cancel、rewind边界，不泄漏其他请求或未提交 token。
- [ ] NB2-07 峰值 VRAM、页开销、scratch、驱动计入，实际可复用容量过门。
- [ ] NB2-08 同总预算配对，额外专家槽实际分配，回收不泄漏。
- [ ] NB2-09 对照同样路由，hits按字节、CPU算/H2D搬运/等待分段。
- [ ] NB2-10 ABBA 与噪声 CI、真实130K/200K prompt 而非名义 cap。
- [ ] NB2-11 每 committed token 和 wall/success 达合同，输出质量独立判。
- [ ] NB2-12 55题真实任务及多步工具合法性、重复次数、失败计入。
- [ ] NB2-13 长稳态资源检查、driver fingerprint 与服务回滚。
- [ ] NB2-14 结果落台账且回读核实，保留原路径与所有 FAIL/INVALID。

## 11. 总结

这份方案的增量并不是让 NemoChonk 也使用 NaBi 的 2.25-bit，而是让 **Astral 自研异构引擎**得到两条小而清楚的可验证机制：

1. 同一精确权重可以由 CPU 算或 GPU 驻留/搬运计算，其位置、格式、字节量和版本必须毫无歧义；因此为现有的热专家池、归约以及跨设备 oracle 增加明确的契约，避免重复造格式。
2. 95B NoPE attention 提供比 Qwen4 RoPE 更简单的 K-only 中心化机会。在目标200K下额外容量量级仅175MiB，实际可换约80个平均专家槽；是否值得由真实误差和冷专家等待决定。此项必须排在 BF16/FP8 基线之后，且合成数学验证不能替代模型测量。

**总体优先级仍是 N0/N1/N2/N3 主线，而不是从 Qwen4 转向新低比特格式。** 若 NB1/NB2 判定无价值，不阻塞 N4 预定的其他极限优化。质量第一、自研第一、实测第一。

### 附：主要来源索引

- [NaBi README v0.5.1](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/README.md)；[v5 runner/serving/limitations](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/docs/QWEN4_NABI_V5.md)；[同卡基准合同](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/docs/BAKEOFF.md)。
- [NaBi 2.25 model fixed](https://huggingface.co/colt2822/Qwen4-35B-A3B-NABI-2.25bit/tree/c9b380854c0e81265c9ea12728338ccc1e4b6dea)；[2.9](https://huggingface.co/colt2822/Qwen4-35B-A3B-NABI-2.9bit)；[3.25](https://huggingface.co/colt2822/Qwen4-35B-A3B-NABI-3.25bit)。
- [NABI panel v3 规格](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/docs/NABI_V3_SPEC.md)；[MoE DP4A 与调度](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_moe_fast.cuh)；[PRO-KV](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/src/nabi_qwen4_prokv.cuh)；[PLE 行量化](https://github.com/colt2822/nabi/blob/5f9a87c172e9e9c77d56109680cf3e932fbf1393/tools/qwen4_quantize_ngram.py)。
- [Nemo 95B 参考计算图](https://github.com/ggml-org/llama.cpp/blob/1642219b9d39a152f273ed18627efc509affa075/src/models/nemochonk.cpp)；[官方 Preview](https://github.com/mistral/Mistral5-NemoChonk-Preview/tree/16916ca8)。
- [当前新研究取舍](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/projects/research/2027/0102/README.md)；[Nemo v3.1 主线](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/projects/research/2027/0102/NemoChonk-95B-GSQ-RCO-SM89-Hybrid-130K-200K-Deployment-Exploration.md)；[Kaggle mix 回执](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/ledger/tools/q4/results/q4_kaggle_mix_20270101/README.md)；[低位 V 回执](https://github.com/lkyprogramer/CodexGame/blob/cc5e0e05e0904c797a2f146e4686b8403ac6abfb/ledger/tools/q4/results/q4_kv_vsim_20261231/README.md)。

