# Radiance 源码级专项审计：Qwen4 / Inkling 在 RTX 4090 的可迁移优化

2026-12-24（北京时间）｜三路 Astra 6.2 Max 并行审计及综合复核
范围：模型前向、GPU backend、QSA/GDN/HC/PLE/MoE、循环状态、草稿、量化、调度、缓存和验证。只读研究，未改生产、配置、模型、已有台账，未运行外部项目代码或 GPU 测试。

## 0. 最终建议：优先做有真实依据的独立探索

Radiance 是一个针对 AMD GPU、具有自有量化和完整运行时的项目。它的价值不在于把 ROCm 内核改成 CUDA，也不在于 README 速度榜，而在于若干具体机制：对相同前向图做死消费者消除、按实际上下文去掉无效索引工作、把 GPU prefill 片长作为延迟控制变量，并通过源码声明约束防止错误草稿配置进入推理。

| 优先级 | 独立实验 | 相比现有引擎的增量 | 实际收益方向 | 启动依赖 |
|---|---|---|---|---|
| P0 | RD-00 Inkling DFlash2 tap 配置校验 | 校验完整整数数组、唯一性、执行槽和 final norm；当前存在漏写 feature plane 的配置边界 | 正确性、防止错误测试，不是 tok/s | 0 GPU，可独立 PR |
| P0 | RD-01 并发 prefill 服务量子 | 当前公平调度一次轮次可能仍是整片4096 token；按主 session 等待压力控制片长 | Pi/Codex 主会话 P95 首字/停顿，不追单路峰值 | 先归因实际等待 |
| P1 | RD-02 Qwen4 non-final prefill 末物理层 KV-only | PF_NL0 已跳 final HC+head，但仍完整算 L39 的注意力读出/O/HC/MoE；只保未来所需状态 | 128K/200K 冷 prefill，预计小百分比、必须 profile | 无 MTP/loop/末层 tap；合法 graph key |
| P1 | RD-03 QSA 全保留短上下文跳打分 | 内核已在 merge 中直接填全部块，但 host 仍发 score+seg+merge | 短请求/子代理，≤2051 raw token 的精确路径 | 先看有效覆盖率及上界 |
| P2（仅研究） | RD-04 lookup 的成本/生存率 shadow | 现有 prompt lookup 优先按0.9^k；若实际启用、有命中，可在合批8行内按边际价值校准 | 减少无效草稿占行，保护主请求 | 不重开已否决 LP-5，不读取私人流量 |
| P1（Inkling 恢复时） | RD-06 DFlash2 gather+quant | 去掉全量 FP32 cat 临时中间 | 9–72MiB 理论常驻容量、少一趟流量 | 不改原特征布局和DSpark |
| P2（随已批准的量化工作） | RD-05 激活协方差＋路由覆盖＋敏感专家配比 | 公开 Hessian、按物理层与专家校准，Inkling 观察不同遍贡献 | 质量/容量：不是整模替换或直接速度 | 先确认同源权重/量化目标 |

如果只选择一个有潜在工程收益的方向，我优先 RD-01：现有主/子会话的恢复、合批已很快，但大块 prefill 可能把另一个 ready session 阻塞到本轮结束。RD-00 是零 GPU 可做的真实鲁棒性修复。RD-02/03 只有实际瓶颈能得到验证才值得消耗 GPU 工时。

## 1. 版本、访问与证据口径

Radiance 主仓 [Codeberg](https://codeberg.org/StillDeadcode/radiance)，[main API](https://codeberg.org/api/v1/repos/StillDeadcode/radiance/branches/main) 返回 fdf733d9307ee462d1ac270973b7b7c18fde8609，2026-12-23 09:15:10+01:00，发布 v2.13.0。以 [固定源码](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609) 为准；官方网站展示 v2.4.1/2.5.0 的滞后页面不代表当前实现。云端直接 git clone / curl 返回429，未取得全仓本地克隆；已用网页读取服务从官方 Forgejo API 的 [固定树](https://codeberg.org/api/v1/repos/StillDeadcode/radiance/git/trees/fdf733d9307ee462d1ac270973b7b7c18fde8609?recursive=1)、按提交的原始源码/文档及 blob 读取所需函数，三路独立交叉核对。没有下载巨型模型、编译或运行未知代码，性能数字始终是作者公开报告或本机历史台账，未做同卡新跑分。

本机仓库动态获取：

- [inkling-4090-engine main ef90d89626d868e135f58d31d1f5b62d1d42cdd1](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)
- [CodexGame 4090-report 44ddfe22cfee4e95f9e17901f2263b234d25c0b8，ledger v3.0.504](https://github.com/lkyprogramer/CodexGame/tree/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger)
- [v503 生产部署回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md)
- [v504 磁盘清理回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_disk_cleanup_20261223/README.md) 已删旧 Qwen3.8/Strata 相关部分资产；不默认恢复历史服务。所有实验设计以 prod Qwen4 v503 现有模型/配置为性能对照。Inkling 实验保留分别 A1/A4 精确身份，历史数据非当前部署。

硬件：RTX4090 24GiB Ada SM89，Xeon Silver4216 16C/32T，62.5GiB RAM，PCIe3×16 pinned H2D约8–11GB/s，现有服务约206848上下文，Qwen4 采用混合 GSQ-RCO专家、Swift BF16注意力、Q6/Q8 dense、FP8 PLE host、FP8 QSA、DFlash2 sampled draft，不额外强制预留4GiB。v500 C3a 已经实现合批：单主247tok/s；主＋1/2/3子主224/200/202（0.91/0.81/0.82），不是旧串行推理。4路合计提升1.305×，C3b >8行明确关闭。历史带宽/轮次不是所有当前负载的数值。

## 2. 底层设计对比

| 维度 | Radiance v2.13.0 | 我们 |
|---|---|---|
| 软件架构 | C++20/HIP；模型架构、量化器、kernel library 三种 C ABI动态插件（ABI52），注册 shape/dtype/device 条件，loader 检查 ABI layout fingerprint | Rust，模型计划与 CUDA kernel registry 有明确定义；专注单卡，已有 reference/selftest |
| GPU | RDNA4 gfx1200/1201；RDNA3/2/3.5、部分 CDNA/Vega 与 libgeneric HIP，x86 AVX fallback；raw AQL/KFD，HIP graph | Ada SM89、CUDA Graph，CUDA stream/VMM、FP8 software/dequant、SM89 tensor/dp4a |
| 模型封装 | RAD2/.rad 自描述容器、tokenizer/chat模板、vision/draft，recipe可对每权重设置不同形式；1.x若干旧格式拒绝 | GGUF/safetensors 及覆盖层，严控当前权重一致性；模型加载和数值检查 |
| Qwen4 | 40层 qwen4exp 适配，4-token pages QSA、GDN、HC、PLE；TP1/2/4；vision、MTP/DFlash2 | 单卡 40层，10 QSA/30 GDN、QSA稀疏真实状态、session pool，DFlash2、Responses API |
| Inkling | 24物理层48执行 visit，固定6+12×3+6；per-visit KV/conv；DFlash2 | 同物理/执行映射；A1/A4、多遍实验、原厂DSpark和DFlash2 |
| 调度 | 多模型、多卡，step 混合/批处理、prefix VRAM/RAM/SSD、持续预分配、AQL replay | C1/C2 elastic session pool、host park、C3a <=8 verify rows、主会话优先和前缀重用 |
| 低精度 | IQR trellis W4/5/6 + rotated INT8、I8/I6R/I4R KV、BF16/INT8/部分原生格式 | GSQ-RCO IQ-K混合专家、FP8 KV；Inkling NVFP4/Q8_0 和 SM89专项核 |

来源：[README](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/README.md)、[architecture map](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/docs/ARCHITECTURES.md)、[PLUGIN](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/docs/PLUGIN.md)。Radiance 的 ABI 能声明每核是否安全并发、是否 collective/读页、具体 M/N/K、precision，运行时优先级和硬件事实匹配。学习的是「契约＋reference＋边界测试」，不是把 HIP、AQL/KFD、wave32/64、RDNA WMMA、LDS、VOPD 或 TP collectives 搬给4090。SM89没有原生 NVFP4/MXFP4 tensor MMA, 不能把 AMD IQR kernel 的性能当 CUDA 可达。代码 Apache-2.0 [LICENSE](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/LICENSE)；移植时要逐文件校核 NOTICE/第三方组件模型许可，保留版权声明；建议独立写数学/测试，不导入整个大框架。

## 3. Qwen4：真正的性能差集

### 3.1 RD-02：非末段纯 prefill 的 L39 只写状态

Radiance 实证：
[arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2230-L2236](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2230-L2236) 中 kv_only_last_chunk 判断纯prefill、无decode、无输出行、无末尾特征消费者、debug/校准/control/native MTP 等条件；[pipelined L2287-L2294](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2287-L2294) 与 [serial L2402-L2413](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2402-L2413) 走 QSA store + main attn.store_kv 后结束末层；[QsaIndexer::store L430-L448](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/qwen4exp_fp8/rad_qsa.h#L430-L448) 保留每块 key 和 raw tail，不计算 query/score/select。关键是 L39 的 K/V 供未来 token 使用，但对当前非末段输出不必计算 attention 后半和 FFN；未来 token 的 L39 K/V 只依赖 L38。

本机区别：[session.rs L6320–6352](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6320-L6352) 完整 layer_forward 每个 visit；[L6385–6400](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6385-L6400) 已跳 final mixer/head（nl=0），但未跳物理 L39；[L6474–6503](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6474-L6503) 既有 PF_NL0。台账 [HX24](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L2661-L2673) 已部署，200K冷 prefill 中位数省128ms/−0.75%，不重复优化 LM head。

[plan.rs L328–355](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/plan.rs#L328-L355) release trunk 最后一层39为QSA、DFlash2 fixture config [19,23,27,31,35] 转 next-input [20,24,28,32,36]，没有末层 tap。生产当前私有调优草稿必须运行时看真实 plan/taps，不假设 fixture等于线上，不读取私人模型内容。MTP 读取最终 streams 全行，不能偷算。任何实际 consumer（输出、probe、训练、trace、loop、native MTP、draft最后tap）存在，原路径。中间 cache mark/yield 必须证明只依赖保存的状态；不得对最终块/verify执行这一改变。

**上界而非承诺**：假设40层同等耗时，完整一层最多2.5%，但保留其 KV/index/准备，真实收益低于这个简单均摊或可能因末层 QSA较重而不同。现有 W60 冷 200K 16.5177s profiling, index+topk约1.087s；不能把10个QSA全部省掉。旧W60 busy 15,793ms：若假设10个QSA、40个MoE均摊，(1640+823)/10+(2840+919)/40≈340ms/200K（约2.15%，只是筛查，不是完整上界或实测收益）；单独测 L39 各stage、仅统计非最终 launch 可删除 work、非 profiler的 task wall。若总可回收时间 <1% 即 STOP，不写新核；若 >2% 值得进入可运行候选。候选第一步只删 L39 无后续消费者的 graph 节点，原 KV 写及 FP32 index/tail 如旧、保持原有 fused projection 的数值顺序；不先改 projection 权重排布。

实验合同：
- A 当前 v503；B KV-only（ASTRAL_EXP_Q4_PF_LAST_KV_ONLY 默认0），同二进制、同权重和采样/前缀配置。graph key 绑定 full/KV-only/nl/tap、纯 prefill，并保证 stale scratch 不被读取。必要时先 eager 验证再 capture，负控故意丢 block key 应失败。
- 8K、32K、128K、200K cold/partial reuse/marks/rewind、跨4-token block 边界及tmax剩余；比 QSA packed codes/scales、raw tail、block key、其他GDN/PLE状态、下一块/最终 logits 与后续64–256 token，plain/spec 双路径，sampled exact 同合同。真实 DFlash2 tap bytes、接受长度不退。若改动为完全语义相同，逐位/逐token 门不可放宽；因 kernel 改 shape 导致舍入漂移须另立合同，不当等价上线。
- ABBA 每档≥3轮，不挂 profiler 做 TTFT/冷 prefill wall；长档≥2%改善且 CI上界<1.0，短、warm、decode 不退>1%；如收益<1%或任何状态/输出差异 FAIL/HOLD。单独的 final mixer 只算 nl行有潜在 tiny 增量（现 L6390–6399 先对 t 行 HC 后截最后 nl），需要单独量上界，不能把两项收益简单相加。
- 旧 Inkling T27 [合同与失败](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L277) 已测试跳末层读出、全候选上限128K约4%，且原生DSpark需要全部特征，NO_BENEFIT。不在 Inkling 重做。Qwen4 不同 tap/状态消费者才是新机会。

### 3.2 RD-03：QSA 在预算内不需要选择，缩短短 session 开销

[QSA.md](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/docs/QSA.md) 给出精确条件：4 raw token/block、512完整 blocks、未满块 tail 0–3 按因果无条件读。若当前 query 有 N=p+1 个可见 token 且 N≤2051，floor(N/4)≤512，则所有完整块都能保留，无需按分数选择；N=2052 是第一处需要剔除一个完整 block。Radiance在短范围内复用统一选择/直接用表并保持后续状态构建。它明确不改变注意力 kernel 规约顺序，即便两个集合相同，dense vs sparse 的规约次序改变可能在近tie处改变输出。Radiance自身短路径关于NaN的语义要与本机区分。

**本次直接核对了本机核心逻辑：**
- [qwen4.rs::idx_select L1412–1526](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/qwen4.rs#L1412-L1526) 仍启动 score+topK；
- [qwen4_rows.rs L331–365](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/qwen4_rows.rs#L331-L365) lazy多session 发 score、seg topK、merge三段；
- [qwen4.cu L1296–1308](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1296-L1308) merge 已有 nb<=K 时按升序输出 [0..nb−1] 及 nkept=nb，直接 return，根本不需要读 score；attention [L1404–1439](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L1404-L1439) 独立处理 tail。当前 [session L7169–7190](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L7169-L7190) 每层 idx_prep/idx_select/no-short-key。**所以增量不是新top-k算法，而是将已有全选语义提前、避免 score/seg 的 launch 和无用 work。**
- 本机 score kernel 已根据真实可见位置 causal skip（如[qwen4.cu L599–648](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels-src/cu/qwen4.cu#L599-L648)），Radiance 的 causal tile skip 不可当成新成果。

定义 per-row 阈值而不是 session slot/batch索引。只有本次 launch 所有 query 均≤2051，才用全量 fill graph；混合长/短时初版保守回退正常路径。不论多少 rows，QSA index 的 **持久 raw_keys、完整 block keys 和 tail 必须更新**，否则 crossing 2052 后读坏历史；不要绕过整段 idx_prep；若要再省 query norm/proj，第二阶段确保将来不读取被删的 scratch，且原 key projection 计算顺序不变。本机10 QSA 层，lazy 每层约3节点→1填充，理论少20节点/轮；按历史 graph ~0.8–0.9µs依赖切换约16–18µs（纯 launch节省估算，不含score work），对5ms仅约0.3–0.4%。**不能宣称3–10%整轮**。早期 prompt 较短的子会话才有意义；真实 Pi system+tools 可能一开始就超2K。若兼容直接用共享 logical fill（每row有独立长度，但层间相同）只需一次，第二阶段才研究。统计实际短行占比，不读用户私有请求。

测试：CPU枚举 N=1..2056、随机 finite/恶劣 scores、跨四token组、2051/2052、同组多个不同长度与prefix rollback。GPU A/B 比对 nkept/kept live extent、packed KV/index/tail 与跨阈值后 logits，覆盖4/8 row verify、主200K+短子会话的混合长短fallback、停放/恢复、不同seed，保持原 sparse attention规约。Feature flag ASTRAL_EXP_Q4_ALL_BLOCKS，短图独立 capture；阈值绑定 k*compress+(compress−1)，不是硬编码2048。仅当合成 <=2K轮次至少快5%或缩短短子任务端到端≥3%、且有真实短流量才扩大；长档不能退化>1%、输出位级相同。若 CPU trace/轮次上界不足或短行覆盖低，直接归档 HOLD。

### 3.3 RD-03b：索引 live 范围与物理 stride 解耦（比短阈值覆盖更广）

Radiance [QsaIndexer::step L447–541](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/qwen4exp_fp8/rad_qsa.h#L447-L541) 区分物理 pitch 与当前有效 score grid，并把是否越过全选边界加入 [pass_key L2570–2595](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/qwen4exp_fp8/qwen4exp_fp8.cpp#L2570-L2595)。实际走保守分桶上界，不每pos重捕 graph；不能安全区分时不使用缓存图。原先厂商报道 33/36 个 launches 是12 QSA层的 Flash-Next，不是本机10层35B。

本机 [qwen4_rows.rs 349–364](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/kernels/src/qwen4_rows.rs#L349-L364) 传入 capacity/compress，始终发全档 grid/seg，虽然超过有效查询的 CTA 提前 return，仍有调度工作、分段 merge、scratch 元数据。以服务206848 raw=51,712 blocks；8K raw=2,048 blocks；假设TOPK_SEG=4096，一个短session用1段而非满容量13段。理论减少的是**空 CTA / 选择段**，不是 25× 有效 attention/GEMM 加速。历史 [台账2316–2328](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L2316-L2328) 已注意到固定容量分13段，旧回退主因 GEMV_ST，不能据此断言瓶颈。

建议 RD-03a 全选校验通过后，单独测 8K/32K 等典型不同长短 session 的 effective extent，图选择用预先确定的保守上限桶（例如2048/8192/32768/131072/206848，包含当前 verify 的所有在途行；不是建议直接加5倍 graph）；不同步读回设备、不改变物理 stride/分配、只改变 grid/segment count，读者与 writer/merge统一布局，mixed取各row最大上界再验证。先 eager/profile 估可删空 CTA 的真实时间，若<1%轮次则停止；过门再少量 graph buckets，测捕获开销、图数量与 peak VRAM，随机跨桶/rollback/park/restore 确保 kept 列表顺序和所有 live row 的数值逐位一致。验收：短/中档真实 task wall ≥3%或短档轮次≥5%，200K及主会话P95不退化，图内存不可影响现有容量。测试与 RD-03a 分离，不能把收益相加。

## 4. Inkling：原生循环、状态与草稿

### 4.1 不必重做的模型架构

[inkling2.cpp L6–42](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2.cpp#L6-L42) 与 [L2236–2273](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2.cpp#L2236-L2273)：24独立物理层、6 prelude +12 core ×3 +6 coda=48执行槽；执行18/30保存上一轮 block/output 后回到prelude；每个 visit 独立8 full/40 local KV 与短卷积；controller 形式为 (1−tanh(Fg))x+tanh(Gg)msg。和本机 [inkling.rs L133–180](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L133-L180)、[L1716–1747](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1716-L1747) 是相同模型机制。Radiance 非新 loop 模型；[L547–580](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2.cpp#L547-L580) 明确拒绝非6..18三遍、非release schedule和原厂 inkling2_dspark 元数据；该固定版本不能据README称支持原厂DSpark，即便其较早HF model card有DSpark对照。tree verify也不支持相应路径。

本机 A4 可在训练范围1–5遍执行；T32/T34 既有深度自推测收益不足、R17 A1降深prefill失败、T58早退HOLD、LPW07 深教师正收益均不是 Radiance 解决的内容。近期 GLM双银行/limit cycle/混合精度探索独立，不混淆。

Radiance 的 loop_ctl/loop_ctl_blend、attn_res_mix3、gemm_nt_q_multi、shortconv+add 等融合值得核对而不是盲目搬。我们 [inkling.rs L2082–2174](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L2082-L2174) ctrl_multi 合批3控制器、合并输入RMS/量化、prefill ctrl_rms_q8；K22-I 已通过并合入（3档提速2.55/1.65/1.17%），K22-F只有约0.35%未过0.5%门。已有成熟 controller 不能宣传 Radiance 的融合数为可省 kernel 数。GPU前向 math/量化不同，需逐 operator profile 净收益；无证据不立全局 mega kernel 项。Radiance 仅支持该固定循环，反而不如本机研究灵活。

### 4.2 RD-00：确凿的 CPU-only draft tap 合同增量

Radiance [InkDflash2::declare L90–127](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2_dflash2.h#L90-L127) 要求 tap application 有序、不同、末项是 final norm，明确拒绝该路径不支持的 coupling；[L8–28](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2_dflash2.h#L8-L28) 定义 [5,23,41,48]（执行 slot 进入层的三组 residual，加最终 norm）；实际是5层 block drafter、7候选+anchor，target verify。拒绝 coupling 不是 Radiance 全局不支持 sampled inference。

我们的 [Df2Config::from_dir L74–105](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L74-L105) 将 target_layer_ids 用 filter_map(as_u64) 读取，然后只要求过滤后 len=4；非法数组元素可能被静默丢弃。 [Session::enable_spec L1131–1144](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1131-L1144) 只检查末项=n_slots 和前3范围。 [forward L1684–1690](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1684-L1690) 用 position 查匹配，只写第一匹配的 feature plane。

具体反例：配置 [5,5,41,48] 在 R3（48 slots）通过当前范围检查，forward visit=5只写 plane0，plane1 没有源；原始数组 [5,"bad",23,41,48] 被过滤成4个整数而通过。已有正常模型不受此影响，不能称已有生产质量事故；但坏配置可能损害草稿接受率、造成无效对比或隐蔽状态错误。target verify 仍在，因此也不能声称这个直接错误导致错误目标输出。

建议单独小 PR（本报告不提交）：解析所有数组项、不合法立即失败，校验严格递增/唯一、前三项为执行槽、最后一项=当前 n_slots。若未来非单调 tap 明确是合法训练布局，逐个支持 feature mapping；永远不静默排序（会改变 fc 特征顺序）。在 load 或 allocation 前失败。CPU tests：
1. release [5,23,41,48] 正例；合法变深模型明确适配时用相应 slot 计划（不拿固定48硬编码所有模型）。
2. 重复、中间负数、浮点/字符串/NaN JSON、额外非法项、乱序、越界、缺/超项、末项错误、usize转换异常均拒绝；同结构但不同slot count也拒绝。
3. 单独验证每 plane 唯一一次写、final norm 特征与已有gold一致；保留原 DSpark 的既有合同，如不支持的配置明确 fail closed。
4. 现有 host tests/fmt/clippy/CI 通过，合法DFlash2输出路径不改，0 GPU。收益是稳健性，不是速度。

### 4.3 RD-06：Inkling DFlash2 融合 gather + 现有量化

这是另一个可明确计算容量、而不改模型的细节。Radiance [InkDflash2 tap L69–85, L192–196](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2_dflash2.h#L69-L85) 用 per-token 的四路相邻布局直接形成 fc 输入。

本机 [dflash2.rs L273–284](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L273-L284) 常驻 cat:f32[tmax,4*d]；[store_ctx L329–346](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/dflash2.rs#L329-L346) 调 df2_gather4(feats→cat) 然后 quant(cat→qa_cat) 两次。目标是保留已训练模型所需 [4][tmax][d] 的FP32特征布局，不动DSpark，而把原 gather 索引融合到QAct量化 kernel（读取四通道、按原 block 取 max/scale/舍入与 f16 plane），不分配整个 cat。不能照搬 Radiance BF16 输入改变精度。

d=2304，少 16*d*tmax bytes：tmax256=9MiB；2048=72MiB。每8行 ingest 少中间写读 16*d*8*2=.5625MiB 逻辑流量、一个 kernel。不是GiB，不承诺大幅decode加速；现生产Qwen4不用Inkling此路径，只有 Inkling 恢复研究或卡容量边际不足时才做。

RD-06 flag ASTRAL_EXP_INK_DF2_GATHER_QUANT 默认关。CPU 构造 row/tap/stride 映射（非零 offset、每tap独特值）、float 边界0、Inf/NaN按既有契约，饱和/tie、不同rows和tmax末行。GPU先比较Q8 codes、scales、f16 sideplane 和 fc输出逐位，k=1/3/7 rows=1/8/tmax、chunk boundary、spec rollback；T45/G2 sampled/greedy 行为不变。实卡验收真实 peak GPU内存减≥64MiB且无性能退化，或端到端≥3%改善；若不能采用较大tmax且减内存不足以换来实际容量，则不继续。注意 loader allocation flag 必须真的不分配 cat；仅不读写不能声称省显存。

## 5. 量化与权重：为什么不直接替换，如何学习校准

### 5.1 硬件/模型基线不是一回事

Radiance IQR-V4 文档 [IQR.md](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/docs/IQR.md)：输入维度128分组 FWHT，GPTQ Hessian、computed tail-biting trellis 下行、16-bit state、整数 MAC/byte-sum，配合 int8 activations，以 per-row/per-group scales 解码权重。当前 Qwen4 路由专家为 GSQ-RCO GGUF多类型（历史120张 routed 专家矩阵91 IQ3_S、16 IQ3_XXS、5IQ2_S、4IQ2_XXS、2IQ1_M、2IQ2_XS，约12.21875GiB），60多GiB IQR模型包不代表 GPU 常驻，也不能直接解释 GSQ 格式。我们 [session L465–466/L802–809/L1070–1081](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1070-L1081) 的 gate_up/down 按物理层使用覆盖所有专家的 typed GemvMatrix，不能让一部分专家变BF16只靠一个开关。

[官方 Qwen4 convert 核实](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/docs/QWEN4-35B.md)：主 recipe IQR4 gate/up、W4NL down，MTP保留，PLE约19.07GiB；保护10个专家后文件39.27GiB、routed16.25GiB（含MTP），未必 fits 4090。与 HF BF16 只有217个短文本位置，193/217 top1/KL.03972（R9700/BF16 KV/无草稿）；Radiance BF16 CPU自身199/217/KL.02402，不是无误差真值。另测 223 held-out文档、651762 positions，IQ6R/IQ5R/IQ8R 的 mean KL .1566/.1648/.1689，BF16权重＋int8 KV control 已.1366；这些不同后端和长上下文误差不能用简单“均值相减”归因权重。官方 benchmark的稳定位置 median KLD 另报值得学习；独立质量评估保留全量、tail、top1、task pass、真正Pi/xhigh，不只筛稳定位置提漂亮数字。

[社区 davetha IQ4R-V4](https://huggingface.co/davetha/Qwen4-35B-A3B-Radiance-IQ4R-V4)，R9700 32GB TP1、~20.5GiB GPU目标、host PLE、int8 KV、200K config。2K/8K/16K/32K/64K prefill9404/9085/8908/8786/8682 tok/s；BetterBench MTP 0/2/3/4平均138/215/204/192 tok/s（不同 benchmark、权重、设备、草稿、greedy）。深度2最优说明每步更多接受不保证速度，与本机现有 DFlash2 轮成本相吻合。未发布该卡详细KL和同本机GSQ质量；不推荐换包或用其作为速度基准。

[官方 Inkling IQ4R-V4 card](https://huggingface.co/StillDeadcode/inkling-2-mini-iq4r-v4) 包14.43GiB（含Vision及IncoAI DFlash2）。ref release NVFP4＋末四层rotated int8＋trunk BF16，并非全原始BF16真值。97篇115522位置，top512+tail KL .0066，p99 .073，top1 97.6%，PPL2.896 vs ref2.884；all-int8专家26.1GiB，KL.0042 p99 .052 top1 98.2%。实际发布包从 all-int8 expert容器采约538K tokens Hessian；最新 recipe 可用 release weights解包后BF16参考；DFlash2自身无对应 Hessian、fallback quant。不可称真正未量化权重训练蒸馏。 [recipe](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/data/recipes/inkling2-mini-iq4r-v4.recipe)。

两张R9700 200K配置、TP2、greedy、400 output 的报告：essays/code/arithmetic 单流 DFlash2 190/240/358 tok/s，原先DSpark 152/203/253，8流聚合658/790/1116；单流 step13.5–14.6ms，主要接受率差（2.59/3.50/5.39 vs1.92/2.80/3.73 tokens/round）。上下文的200K是配置，不证明每个 prompt 实际填满。我们的 Inkling历史 [T53] 200K KV8 plain84.5/DFlash2 181.4/DSpark138.3、T32 A4 R3 139.3，DSpark200.2另一合同，不能拿异硬件不同prompt计算速度倍数。两边的相近目标草稿已有T43/T54/T55，现有 T54改善约7.14%且63序列逐token同一；T57头部占比约3.3–3.8%无净收益，不能重做。Radiance v2.13 当前拒原厂DSpark，卡片作者旧跑分不代表该源码现在支持。

### 5.2 RD-05：同预算的专家 Hessian/路由分布，以及质量噪声控制

真正值得学习的是测量流程。Qwen4 官方 [脚本与文档](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/scripts/experiments/qwen4_35b_calibrate.py) 32×256=8192 trunk tokens /8160 MTP teacher-forced pairs，计算 gram=x^T x、energy=trace；down实际路由≥2048行才单专家Gram，66专家达到；其他回退层 pooled。10个受保护专家在5层各自pre-down energy贡献32.81–47.38%，能源集中**不是**误差贡献或任务重要性，BF16保护只能作为候选。公开 [gostar77 Grams](https://huggingface.co/gostar77/qwen4-35b-a3b-hessians)，IQ5R/6R包63.31/67.19GiB，不能盲用他人 Hessian，尤其我们的 Swift overlay、不同 PLE 和量化底座可能改变分布。

Inkling [calib L400–425](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2.cpp#L400-L425)、[L1811–1853](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/arch/inkling2/inkling2.cpp#L1811-L1853) 按物理层/共享 gate_up、专家下投输入聚合，跨实际 loop visit；稀少专家走 pooled down。此前 GLM54 报告已有多遍联合校准的思想；Radiance 新增可直接借鉴的**稀有专家 fallback、实际路由行数和 energy/Gram 置信**。不是重新展开 R8/PPL研究。若现有A4原生混合 FP4/FP8 权重没有未量化原值，只做统计和同表示转换误差，不把反量化权重叫原始真值。

独立合同（仅计划）：随下一次已批准训练/量化窗口，开发集公共中文/英文/代码/工具序列；物理层/visit/expert/route margin 分类、同步统计 n、trace、对角二阶矩、必要时Gram（2048×2048 FP64 压力大，先小层分块）。首遍校准 vs 按遍联合 vs per-pass均衡采样预算，权重固定；罕见专家使用 pooled fallback，并报告覆盖量而非仅平均。对于Qwen4，优先检查已出现且可复现的质量回归，保持 Swift/Ple/FP8 KV/草稿/采样相同，冻结路由诊断后自由路由全运行。低成本实验先只统计和单专家误差，不改打包/生产；同字节预算强对照质量不退、若有容量缺口才扩展格式。健康模型不重新全量重量化。

## 6. 运行时：4090 最值得关注的并发改善（RD-01）

### 6.1 现有瓶颈证据，不凭猜测重写 scheduler

当前主会话和子代理 **不是全串行**：C3a 已将8个总 verify rows在不同 session 间分配，按 state offset 合并图、lazy GDN/PLE、batch draft、async host park，同时保持 session 各自状态。[C3a回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_kv3_deploy_20261223/README.md)。1–8有效 verify rows历史成本4.40/5.38/6.11/6.48/6.85/7.27/7.64/8.02ms，宽16实测12.61ms，但调度加权效益0.753<0.765 tokens/ms，C3b CLOSED，不应重开。主会话 solo247，1/2/3子224/200/202 tok/s，合批有价值；旧轮流时约65/64/63% solo。

但 [v503回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md) 中无争用公共前缀恢复仅11–14ms，而一例并发恢复687ms（上一版最长306ms），猜测等待另一个会话的约1s prefill，未记录足够时间戳，不能确认因果。C3a历史亦有主+3一次 TTFT1144ms vs46ms。优先关注真实用户体验长尾，而非多1%峰值。

本机 [Turns::next/charge L1872–1935](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L1872-L1935) 是 class 时间份额＋每请求公平，prefill 按半权重；[take_turn L2636–2724](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2636-L2724) 一次轮次是一个 prefill launch 或 decode round，单个长 launch 尚不可在内部被抢占。调优公平份额不能立刻打断正在执行的GPU work。

### 6.2 Radiance 的新细节

[MixedStepTarget](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/metrics.h#L123-L197) 基于实际 GPU forward＋drafter 服务时间反馈，不包括排队/HTTP。miss deadline 按 target/observed 立即降低到合法量子；连续3个代表性满片 <95% target 后谨慎提升，不一次吞回全部余量（至多1/4恢复；允许量子探针）。busy时限定模型 prefill 工作量，空闲不影响满速 prefill，负载制造的短尾、冷缓存、排队不作为增加片长的证据。实际 value 不跨项目照搬。

本机限制：[PrefillRun::plan L3173–3191](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L3173-L3191) 在开始按 tmax、checkpoint marks 规划所有 ends；[L6470–6509](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L6470-L6509) 草稿 feed window/下一片 prefetch 依赖 ends；[qwen4engine.rs L3173–3177,L3226–3255](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L3226-L3255) 有意让公共前缀冷/热路径相同分块。不能中途随机改 tokens 或 tmax；小片可能使原本相同的数值路径变动、影响 DFlash2 selector或 prefix bytes。Radiance [geometry.h](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/geometry.h) 的 prefix_exact 也限定形状/空闲条件。

### 6.3 RD-01a：零风险先定位长尾

仅在授权实验环境使用公开/合成数据，无生产明文日志读取或保存。复现 main 160/196K warm前缀＋两个8/32/60K background prefill再交错工具调用；记录匿名 event_id、queue arrival、eligible、activate、copy submit/complete/fence、prefill begin/end/rows、first ready/decode begin/end、HTTP first token，汇总主 TTFT/ITL/interruption duration、背景完成时长、aggregate completed tasks/s。模型/scales、缓存布局、优先级、tmax和草稿保持现部署，按固定seed arrival offsets 交替30组/每类，随机 arrival offset覆盖片开始/中间/末尾，区分以下原因：
- 正在跑长 prefill，foreground ready→next GPU turn等待；
- host/L1恢复 copy、显存 admission/block mapping；
- 其他 session 已 ready 但公平调度顺序、drafter/CPU或 HTTP。
若长尾不可复现、主要不是可缩片的 prefill、或背景任务几乎无竞争，STOP。现有 v503 687ms不能直接当成修完能省0.67s。

### 6.4 RD-01b：固定合法量子先于闭环

A=现行4096 token tmax、原公平；B=同内存容量/graph机制下，以合法且预先确定的 2048 或1024 工作片（可先测单个固定备选，若需要512再测），只有 contention时限制；先不拼混合 prefill/verify，也不重新实现 continuous batching。C=若B有效，在合法 buckets 中采用上游反馈原则：例如目标 prefill 服务片40/80/160ms在基线 p95与背景预算后预注册，而非固定源码默认；miss立即缩，连续3个满片有余量才升，慢慢回到默认；真实 clock 计含设备耗时/实际等待原因，不用 HTTP lag校准。盲目过小会降低GEMM效率、增加 graph launches 和 draft/copy 次数。open session 不满足 mark/staging invariant 时原路径；初版只在创建 PrefillRun 时按 busy 选择合法计划，运行中若安全重规划则另作后续。保留每个原 checkpoint mark与 exact-cold/hit 规范、prefetch staged cache identity、DFEED_TAIL 等草稿依赖；slice固定 tmax scratch 仍可用，但需重新审计分块数值。

验证：
- CPU计划：非对齐 mark、4096边界、短尾/取消/恢复、已预取下片尺寸、重复arrival、缺数据、饥饿、反馈过载（burst stale样本不得放宽）。
- GPU验证：同一请求冷/暖、prefix复用/rewind、固定seed greedy/样本、对比下一64/256输出、真实 DFlash2 acceptance/old prompt mark；不允许缩上下文或改变逻辑策略换速度。任何非精确结果另立非等价合同，不混入生产。
- 30组以上/臂、条件分层和配对 bootstrap。主恢复/TTFT或主ITL P95至少改善20%（以已确证原因的长尾为分母），置信区间上界<1；任务aggregate完成耗时/吞吐恶化≤3%，solo端到端≤1.01，背景不饿死，整体最大上下文不缩；不降低任务通过率。
- ASTRAL_EXP_BUSY_PF_QUANTUM 默认0；feature flag单独建分支，保留 tmax全容量路线，关闭后恢复原 graph/plan、必要时清理实验 cache。真实面向主会话 P95收益才有生产价值。锁定 GPU驱动、温度、电源与模型hash；这不是内核提速项目。

## 7. Prompt lookup 成本门、投机正确性（RD-04，有条件）

Radiance [LookupGate](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/lookup.h) / [advance,pays](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/lookup.cpp#L64-L107) 记录每次确定性 lookup proposal、长/短匹配类别及后续真实 token 的共同前缀。估计生存概率 S_j=P(首j个全接受)，E[extra]=ΣS_j。单步 R 行本期预期发射 B 个 token；加 k draft 的收益需满足 E[extra]×T(R)>B×[T(R+k)−T(R)]。按实际纯decode行数 [StepCost](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/step_cost.h) 维护成本、平滑测量。长匹配阈值8等常数来自其 DeepSeek 测试，不照搬；尤其本方模型专家重叠、上下文长度、move copy、batch size 会影响台阶成本，需分桶并区分纯decode vs transfer mixed。

本机 [qwen4engine.rs L2803–2824](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2803-L2824) pre-draw block_rows q^depth×主2，share_rows优先主再按概率；[L2947–2967,2997–3004](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/api/src/qwen4engine.rs#L2947-L2967) prompt lookup 有匹配时先占行并用固定0.9^k估价。真增量仅在实际开着 lookup 且足以挤占有收益的 neural/其他 session row时：先 shadow 统计 held lookup 生存率，预测边际价值，不重新实现 suffix 草稿。

- [LP-5/LP-5b](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L3365-L3374) cap7后旧轨迹替换仍更慢；正常模型已有置信截断0.35、单路回归上界0.4%，不重跑。利用此前 FuseSpec 跨session pre-draw oracle 合同，在同一8行预算（主+2子=3anchor+5草稿）只加lookup价值一臂；lookup 未启用/命中很少就无工作。
- Radiance目标 draw 独立 draft，所以确定性提案 shadow与目标输出等前缀可计作实际反事实，在我们的 sampled 推理需要先验证其接受和抽样合同。已经采到的神经草稿不能以自身被抽 token 的质量决定是否验证该 token，否则条件选择改变 q 分布；不能用事后输出当真实神经草稿反事实。只对公开/合成 greedy 或已证明固定随机 coupling 的确定性 lookup 做 shadow；不读私人 retained logs。
- [draft_depth.h](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/draft_depth.h) 指出动态深度选择当前 draft 的 admissibility 只读本token前的祖先、已冻结成本或其自身分布的 max、绝不读取被选token自身或未来。我们的 draft.rs已刻意使用 max chance，judge_drawn已有20万位置抽样频率和接受率测试。新质量门参考 [mtp_rrs_test.cpp](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/tests/mtp_rrs_test.cpp)：小词表已知条件概率，比较前3token**联合分布**，多session竞争、不同seed、EOS、rej/bonus、lookup vs neural 混合；负控依赖被抽token或未来必须检出偏差；无需移植其 tree verifier。
- CPU held-out oracle：全时序候选可见性要明确，不能以不生成的候选当已观察，按题/日切分。保持8行，不扩16，不修改主优先。只在 oracle 模拟整体 wall≥5%且主P95 TTFT/ITL≤1.03、分布门全部通过后，另立采样安全运行合同；观测不足记 HOLD，避免投入工程。

## 8. 其他底层机制的对照与工程规范

| Radiance 技术 | 我们已有实际 | 是否增量 |
|---|---|---|
| GDN anchor + factor record 推迟重放 [abi/rad_gdn_anchor.h](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/abi/rad_gdn_anchor.h) | [session L1680–1723](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/session.rs#L1680-L1723) StateOnly、Lazy 已不覆盖 committed recurrence；下轮 replay accepted records，prepare qkv/beta/g且 per-visit独立。REC_DIRECT已去61个 memcpy graph节点、HX48上线 | 本质同类，不再重做。上游每K/V128 head factor648 f32 记录含每32行重复key，未证更小更快；GDN C32既已延期 |
| 固定预分配和op liveness的 scratch alias [rad_bufplan.cpp](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/build/rad_bufplan.cpp) | Qwen4 SCRATCH_ALIAS、VMM、多visit内重用资源；本机别名已有gate | 只借生命周期/声明检查和测试，不重写 allocator |
| shared pinned step metadata [batch.h](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/sched/batch.h) / AQL | 本机 per-row offset table、pin/graph；旧v493/v495同步上传上限约28µs | 对已低开销路径，无理由移植HIP/AQL |
| 三层KV和 stream ring [kvstream/plan.h](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/kvstream/plan.h) 同内存视图按max分配 | C1/C2 GPU弹性页＋chunked async park/restore，活动FP8 QSA；host lane copy Gen3带宽有限 | 冷页/大模型 offload不同问题。仅容量瓶颈真实发生时比较峰值 staging，不流式搬整个活动KV |
| mmap PLE 冷页 prefetch，4K MADV_WILLNEED/mincore sample [rowprefetch.h](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/runtime/rowprefetch.h) | 当前 ROW_MAP mmap热页、prefill提前host建行、现有行缓存；非每 token必从SSD读 | 仅有 major faults或冷row延迟临界路径才加无阻塞预取工具，不改变 hot配置 |
| DFlash2/MTP adaptive window、grammar/tool API/Responses | DSpark/T55、Q4采样＋同轮成本、Pi与Codex Responses实现已部署 | 本机 Q4-13M 深度2最佳但ms/token=1.364×DFlash2，异硬件MTP排名不能推翻。仅 RD-00/RD-04/06增量 |
| 参考核、shape bucket核选择、数值 oracle [runtime/oracle.cpp](https://codeberg.org/StillDeadcode/radiance/src/commit/fdf733d9307ee462d1ac270973b7b7c18fde8609/core/runtime/oracle.cpp) | 877自测、CPU参考、negative controls、G2合同比对 | 借具体测试：带真实 dynamic row stride、非零offset、repeat重读相同操作数、shape→选中的实际kernel/flag；只在上述新改变相关的隔离fixture运行。每op拷贝+sync昂贵，不加生产 |

Radiance v2.10.1 的 RDNA4 IQ8R 多项优化合计（32/64K prefill +16.5%、c1 decode ~6%、greedy ~20%）含 WMMA/LDS、两rank allreduce；不是 v2.13 新结果或本机可叠加收益。[上游 changelog](https://radiance.stilldeadco.de/changelog)。用户要求找真正值得投入者，故表中已实现/异硬件/过去被否决者仅作为避免重复的边界，不列工程路线。

## 9. 实验计划、验收与资源

| 任务 | 先决条件 | 第一步/预算建议（提议，无执行） | 必须过门 |
|---|---|---|---|
| RD-00 tap | 无 | 0GPU，最小 CPU tests及配置校验 | 负控全拒，正常配置一致，CI|
| RD-01a | 用户批准隔离采样 | 30组/class A-only；先记录阶段时间，估30–60分钟 GPU | 可复现长尾且阻塞归因 |
| RD-01b | a 证明且合法量子 | 先两个固定形状，闭环作为第三臂，实际预算由a决定 | 主P95≥20%，背景吞吐损失≤3%，质量/恢复不退 |
| RD-02 | L39可省阶段 >1–2% | 只记录stage时间、再写最小 KV-only flag | 200K wall改善≥2%，逐位与状态不变 |
| RD-03/03b | short/bucket workload暴露 | CPU阈值、再单独A/B短与live extent | 短≤2K轮≥5%或任务≥3%，长无回退 |
| RD-06 | Inkling容量/恢复实验重启 | 去 cat 原子改变，不改DSpark | 真实peak ≥64MiB容量或≥3%wall，全部输出不变 |
| RD-04/05 | 真实路径启用且有症状 | 并入已计划 oracle/量化，不单开GPU | 成本/质量门；无增量即停 |

通用合同：在独立分支/实验运行，基线和候选各注明 engine HEAD、模型/草稿hash、flags、设备 SM89、driver、context、tmax、vs same-seed、向量格式、采样参数、warm/cold、测量时间。先 CPU reference 和负控，再最小模型/固定响应，再真GPU与不挂 profiler wall；至少 ABBA 配对重复、题或请求聚类 bootstrap，不只最快一次。以完成任务/墙钟/P95/TTFT/ITL为主要指标，对所谓 equal 输出要求 bit-exact 时不得放宽；有损量化单独合同用 task NI。单独验证缓存mark、half-completed QSA block、slot迁移、拒草稿、EOS/取消、session交错及回滚。Feature flags 不作为生产的长期混乱开关：实验默认0，成功另立部署批准，失败删除实验实现或保留可重现回执，不动现有调度/台账。

本次 CPU sanity 实测（非模型）：枚举2056个可见长度，随机分数的 top512 升序集合与全选在 N≤2051 时一致、超阈值不同；验证 4×512+3=2051；当前 TOPK_SEG_S=4096，51712 blocks→13段；验证Inkling cat 2048×4×2304×4 =72MiB、8行写读 .5625MiB。无GPU，无任何吞吐、质量或模型加载新实验。

**总结：** 这次不是发现能比现有引擎快几十个百分点的全新底层。Radiance 的真正价值是把模型语义契约和运行时无用工作消除得比较细。建议马上把 tap 校验列为后续小修；优先消除主会话在后台大段 prefill 上的长尾，之后试验末物理层 KV-only 和 QSA有效范围。在Inkling恢复研究时，融合草稿gather＋quant，若真的要重新量化才引入联合统计。生产 Qwen4 权重、草稿、8行上限和已验证的循环策略都保持不变。
