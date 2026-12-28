# vLLM 0.36.0 混合精度 KV Cache：Qwen4 RTX 4090 专项探索方案

> 2026-12-27 · 技术储备 / 待 GPU 实验授权\
> 对象：Qwen4-35B-A3B、Inkling 相关技术储备、RTX4090 SM89、GSQ-RCO/Swift/DFlash2 当前体系。\
> 基于 Astra 6.2 Max 专项源码审计、固定 release 和用户最新源码及台账。本文不是新的 GPU 实测报告，不改生产、权重、配置及原台账。后续在独立 worktree 逐实验执行、TDD、review、验证后决策。

## 0. 执行结论

**值得借鉴的是 vLLM 同版本专门针对 Qwen4Exp QSA 的 NVFP4 KV 实现，以及混合精度的格式契约和页面容量管理。** 用户的 Qwen4 为10层 QSA + 30层 GDN，而不是 full attention + sliding-window attention，所以不直接套用通用 mixed recipe。建议保留生产 FP8，把 NVFP4/FP8 按 QSA 层敏感性配置，作为真实主会话+双子代理有显存容量缺口时的技术储备。4090有专用兼容证据，不依赖原生 FP4 Tensor Core。全10层在204800 tokens 的有效载荷理想节省906.25MiB；真实物理收益需要逐区域向上取整、额外 checkpoint 和实际准入验证。

| 优先级 | 模块 | 成果 | 开启条件 |
|---|---|---|---|
| P0 CPU | VK00 来源、配置与基线 | 固定版本、台账去重与观测 manifest | 可提前准备 |
| P0 CPU | VK01 物理页与 admission oracle | 真实主+两个子代理的容量缺口，最少要压几层 | 实际负载，禁止伪造 OOM |
| P0 CPU / 条件GPU | VK02 QAT NVFP4 编解码参考 | writer/reader 格式、SM89 数值及 gather reference | CPU 先做；GPU 需容量触发和授权 |
| P1 | VK03 真实 QSA 层敏感性 | 2/4/6/10层静态混精的质量与容量 Pareto | VK01 & VK02 |
| P1 | VK04 per-layer state、VMM、park/restore | 混合布局的安全事务，不污染旧 FP8 | 有合格层组合 |
| P1 | VK05 SM89 sparse reader / verify | 微基准、逐位/数值约束、全路径兼容 | VK02/03 |
| P1 | VK06 一主两子与真实 Agent | 200K、xhigh、长检索、并发准入、P95 | 前序全过 |
| P2 | VK07 Inkling 原生循环储备 | 根据 state/visit 语义评估跨循环 KV | 另有容量刚需与授权 |

主线不变：未证实容量缺口或质量优势，不改生产，不扩大上下文、不降低质量、不复活已结束的低精度 MMA 或 persistent kernel 项目。CPU 探针和页账准备本身是技术储备，真正 CUDA 后端和部署必须通过逐级门槛。

## 1. 证据快照与复现约束

等级 A＝固定源码/格式；B＝上游或本地历史实验；C＝算术/模拟；D＝尚未执行计划。不得混淆。

| 对象 | 固定证据 |
|---|---|
| vLLM release | [v0.36.0](https://github.com/vllm-project/vllm/releases/tag/v0.36.0)，审计 tag 770a0d5 |
| mixed recipe | [PR #69031](https://github.com/vllm-project/vllm/pull/69031)，merge e72bba74b8bfcab1b86cf323f8fefe1e41c0d9f5 |
| Qwen4 SM8x/SM90 | [PR #73459](https://github.com/vllm-project/vllm/pull/73459)，merge 479741e5b4066245cba005ed9ce7a9f23c7396fc |
| Qwen4 SM11x/12x | [PR #72087](https://github.com/vllm-project/vllm/pull/72087)，merge 4f086f584f278420bc675d92c0dbaf97b92f9173 |
| Qwen4 Intel XPU | [PR #71939](https://github.com/vllm-project/vllm/pull/71939) |
| 本地引擎 | [main a997255ad1c8ed9b116d2f94a075ead7f23f3378](https://github.com/lkyprogramer/inkling-4090-engine/tree/a997255ad1c8ed9b116d2f94a075ead7f23f3378) |
| 本地实验台账 | [4090-report 8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger](https://github.com/lkyprogramer/CodexGame/tree/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger)，v3.0.522 |
| 原FP8验收 | [M2a 结果](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_17_m2a_20261207e/m2a_check.txt) |
| 历史低位KV核实 | [v328 QSA/KV review](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/research/20261211/qsa-kv-plan-review.md) |
| 任务合同 | [07_tasks](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/docs/07_tasks.md)、[AGENTS](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/AGENTS.md)、[CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/CHANGELOG.md) |
| F2质量/真实任务 | [F2归因](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md)、[taskbench](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_taskbench_20261225/README.md) |

2026-12-27 再次检查两仓 HEAD，仍为上述版本。执行前刷新版本，将变更作为新候选；记录模型、二进制、权重和依赖 hash。上游 Apache-2.0，如复用须核对固定源码及依赖许可、保留 copyright/NOTICE。不得从 PR 描述直接推断最终源代码。

## 2. 上游真正做了什么

### 2.1 通用 mixed recipe

v0.36.0 #69031 新增：

| recipe | Full attention | Sliding-window |
|---|---|---|
| nvfp4_swa_fp8 | NVFP4 | FP8 |
| nvfp4_4over6_swa_fp8 | NVFP4_4over6 | FP8 |

Full attention KV 随上下文增长，SWA 清晰有界，因此令主要容量消耗方低精度，较短窗口保留高精度。4over6 的通用 store 在 per-16组比较 max/6 和 max/4 的重构误差，选择更优；读布局与 NVFP4 一致；**Qwen4 专用 QSA 没有支持 4over6**。不是任意逐层、逐 token 或 K/V 分档的在线系统。

[CacheConfig](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/config/cache.py) 的 KV_CACHE_DTYPE_RECIPES 将 recipe 展开为 full dtype 和内部 SWA dtype；不允许与 skip_layers sliding_window 矛盾共存，仍支持单独 skip 层保留模型 dtype。[Attention](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/model_executor/layers/attention/attention.py) 按层实际类型选逻辑 dtype，[FlashInfer](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/v1/attention/backends/flashinfer.py) 的 _resolve_cache_dtype 基于实际 group spec 和层，而不只看全局 cache_dtype。实际存储 uint8 不代表语义相同，FP8/NVFP4 的读者必须明确。上游还将 SWA dtype 纳入 weight-cache、FlashInfer autotune、NIXL 兼容 hash，避免误配。

页对齐：PR 的 D128 示例 full block64 tokens、SWA block32 tokens，后者约11% padding；skip_page_size_padded 处理不同精度的页面。此策略是上游 page cache 布局设计，不是通用最优。当前本地 VMM 每区域独立 mapping，有机会不强制同宽；直接照抄这种 padding 反而可能浪费显存。

### 2.2 实验数字的正确读法

#69031 在 B200 TP1 North-Mini-Code-1.0-fp8（13 full+36 SWA，4KV heads×128）上：
- max_model_len=200000 时全 FP8 9.36M → mixed13.44M tokens，容量1.44×。不是速度1.44×，不是单请求13M上下文。
- 800个24576输入/4096输出请求同时到达、关闭 prefix cache、max batched tokens8192，BF16 3421、NVFP4 5725、NVFP4+未量化SWA 4703、mixed5417 output tok/s。1.58× 对 BF16，不是对 FP8，也不是4090单路。
- 并发32时 mixed3259 vs BF16 2605 tok/s，median TPOT9.1 vs11.7ms；并发128时 4880 vs3504 tok/s，25.5 vs36.1ms。
- 另一组 AIME/RULER（max model len320K）：

| dtype | AIME25 avg@8 | RULER 131K |
|---|---:|---:|
| BF16 | 82.1±5.5 | 68.5 |
| NVFP4 | 77.9±6.0 | 63.7 |
| NVFP4_4over6 | 80.4±5.9 | 65.4 |
| mixed NVFP4/FP8 | 81.2±6.2 | 65.2 |
| mixed 4over6/FP8 | 82.1±5.3 | 65.5 |

RULER13 tasks×100示例，质量仍非无损；没有同表全FP8 RULER分数。不能把高并发和不同模型的测量嫁接到本地。
[test_fp8.py](https://github.com/vllm-project/vllm/blob/v0.36.0/tests/quantization/test_fp8.py) 中 recipe test 准入 SM100 family；该测试不能证明通用 recipe 在4090 QSA运行。必须看专用实现。

## 3. 真正可借鉴的 Qwen4 QSA NVFP4

### 3.1 缓存语义

本地模型40层，10 QSA（常见0起始层3,7,11,15,19,23,27,31,35,39，实际以当前 ModelSpec 与 visit/state ID映射为准），30 GDN。QSA 保留可被未来选择的全历史 K/V，但每 query 只选512个4-token块（2048 token）+最多3个未满块尾。**QSA不是SWA**，旧 token 仍可能被选中，不能丢弃窗口之外的历史。GDN conv/SSM 状态是固定递推状态，indexer、PLE、draft ring 另有 ABI。NVFP4 只变目标 QSA KV。上游明确 Qwen4 针对 NVFP4 KV 做过训练，但用户的 GSQ-RCO/Swift overlay 不完全等同原生 BF16 或 FP8 checkpoint，仍需独立质量评价。

### 3.2 固定实现及硬件

- [Qwen4ExpQSAImpl: capability](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/models/qwen4_exp/nvidia/qsa.py#L439-L459) 和[SM80–90 reader](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/models/qwen4_exp/nvidia/qsa.py#L521-L588)：RTX4090的 SM89 在范围内，通过 FlashInfer qsa_sparse_paged_attention 消费 NVFP4；BF16 Q、D256、per16 E4M3 scale，非 Blackwell FP4 MMA。这是支持证据，不是用户实测性能。
- [QAT writer 固定源码](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/models/qwen4_exp/nvidia/ops/qsa_nvfp4.py#L23-L122)：_store_qat_row、_store_nvfp4_kernel、qsa_store_nvfp4_cache，给 post-RoPE K/V 编码。blob d49ca71bd8230210c1bfab9bd662c397e44ad413。审计特别修正：#73459 PR描述说全部arch software RNE，但最终 diff 和 tag 使用 NATIVE_E4M3=current_platform.supports_fp8()，true 为 native float8e4nv，false 为整数软件转换；不能写成4090 release一律走software RNE。按真实tag、上游 CPU数学参考及本地 Byte differential 判断，任何双重舍入差异明确登记。
- #73459 A100 PCIe40GB TP1 W4A16，32K，GSM8K 1319题 BF16→NVFP4 容量339595→713406（2.10×），均87.0%，137.0→136.6 tok/s，8K预填11725→12000 tok/s。SM86双3090测试支持旧设备，并非4090单卡。这里 BF16 是对手，不是本地 FP8。
- #72087 SM11x–12x Triton 专线，针对 cvt.rn.f16x2.e2m1x2、even/odd half、split-K gated merge。GB10 2.6GiB相同KV预算，FP8→NVFP4 slots141241→187122（1.32×），GSM8K 500题 thinking off .948→.950，133.8→132.1tok/s；单QSA微基准快不等于整步快。SM120/121 的指令、tile和寄存器选择不能直接复制给SM89。
- #71939 Intel XPU 通过一次取 packed byte 解码两 nibble 和 shared scale 改进 gather；可借布局思想，不能借具体 GPU kernel。该 PR 2112-token page 从FP8→NVFP4总容量1.34×，改到3776-token大页却因8K尾部浪费而降低容量。启示是页大小/内部碎片决定实际收益。

## 4. 自有引擎现状与旧实验去重

RTX4090 24564MiB，SM89，DRAM 历史945.9GB/s；Xeon Silver4216 16C/32T，62.46GiB RAM，PCIe Gen3×16 pinned H2D约8.1GB/s。现用 GSQ-RCO mixed专家（12.22GiB专家常驻，非全模型）、Swift attention overlay、Q6 dense、BF16 HC、hybrid head、Q6 DFlash2 T3、FP8 QSA，FP32 pooled block indexer。xhigh用于Pi/Codex。已验容量206848（204800输入+2048 reserve）。用户不强制保留4GiB，但仍需要真实峰值安全余量。

v522候选 a997255 固定回放3104次、model ratio0.9995 CI[.9987,1.0002]，512容量压力失败11→0，实际任务157/165对历史非配对249/275并保留两次超时。生产恢复52f00d6，候选未部署。执行时必须把现用与候选版本分开，不擅自迁移服务。

| 台账事实 | 本次处理 |
|---|---|
| Q4-17b/M2a FP8 对 f16：E1 pooled NLL ratio1.00032 CI[.99967,1.00098]，needle28/28，层3选块同、128K最低层recall=.866 | 保留已验证FP8为主基线 |
| M2b 204800+draft装下，早期余528.5MiB，后续GSQ-RCO节约大幅改善 | 不拿早期压力重开今天的容量问题 |
| v328 g1u 70.1µs，移除QK62.5（−10.8%），移除PV69.5（−0.9%） | 不是纯MMA瓶颈，拒绝用Blackwell peak推断 |
| v328 B1/B2 D16/K8V4/按slot压缩 DEFERRED，P11余4158.5MiB | 原生 QAT NVFP4 是新增证据，非撤销已关闭结论 |
| Inkling v3.0.28 T44 已8个global visits用FP8、SWA保持其它格式 | 按注意力类型混精不算新思想，不能逐visit盲加压缩 |
| C3a≤8，2/4并发 aggregate1.108/1.305未过1.2/1.4；C3b9/12/16验证未得益 | 容量改善不代表调度扩吞吐，无重复探索 |
| F2 只换 IQ3_S专家178/192→164/192（p=.0047），全配置 off165；think183 vs R0 186 | 权重误差已归因，不将它冒认为KV误差；锁定权重，F2作为敏感质量门 |

v517历史 8/32/128/200K prefill .641/2.470/10.098/16.106s，plain4.32/4.36/4.66/4.87ms/step，spec2.31/2.26/2.43/2.42ms/token。Pi102 T3 80763 tokens/23341round=3.4601 committed/round，2.103ms/token、7.2755ms/round，width8 verify median8.032ms。Taskbench high（非xhigh）55×5 249/275，wall86.7s/success，model28.7s；旧draft model+5.7%/wall+2.1%。测试须重新同期配对，不把历史当新候选 baseline。

## 5. 真正的显存账及性能收益边界

### 5.1 有效 payload

现用每D256 K或V向量256B FP8 code+4B f32 scale=260B；上游 NVFP4每16值一组，128B packed E2M1+16B scales=144B。每层2heads×2(K/V)×260=1040B/token，NVFP4=576B/token，差464B/token/层。10层全FP8=10400B、全NVFP4=5760B，比1.806×但仅指QSA KV payload。

| 压到 NVFP4 的 QSA 层 | bytes/token | 单主204800节省MiB | 主+2×32768节省MiB |
|---:|---:|---:|---:|
| 0 | 10400 | 0 | 0 |
| 2 | 9472 | 181.25 | 239.25 |
| 4 | 8544 | 362.50 | 478.50 |
| 6 | 7616 | 543.75 | 717.75 |
| 10 | 5760 | 906.25 | 1196.25 |

单8K理论36.25MiB；主204800+2×8192全层978.75MiB；主+2×92160全层1721.875MiB。公式 m×464×ΣL_i/2^20，未计 indexer、GDN、草稿、checkpoint、物理粒度。不等于多1.8倍完整 context。

### 5.2 真实 VMM 物理页而不是逻辑字节

[SlotShape/map_rows](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/state.rs#L173-L216) 现在用统一 row/region/fp8，每层 K/V 各 region 独立按 granule G 映射，FP8 scales 按 capacity 固定 carved，不是随 token增长。
[enable_pool/fresh_state/pool_need/pool_fixed/pool_bytes](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/state.rs#L1058-L1138)：VirtualRange granularity，fixed_at=2×layers×region；原 pool_need=(checkpoint_blocks+fixed_blocks+2×layers×ceil(rows×row/G))×G。整池预分配时节省的首先是可用 blocks，nvidia-smi 全卡占用不一定下降。

候选 packed 方案：FP8每K或V row=2×256=512B，固定区按 cap×2 heads×4B scale；NVFP4 row=2×(128+16)=288B，scale与code一起随 row增长，取消该层旧 fixed scales。若独立存scale region，按真实新布局另算，不能用这个估计。每层分别设 row_l、region_l、VA base、mapped_l，统一逻辑 committed length。定义：

- dynamic(L) = Σ_l G×[ceil(L×rowK_l/G)+ceil(L×rowV_l/G)]。
- fixed = G×ceil(Σ_buffers round_up(bytes,256)/G)。包含剩余FP8固定scales、indexer raw/bkeys、GDN/PLE、draft ring。
- need = dynamic + fixed + prompt-end checkpoint；**另计完整恢复时额外 checkpoint、parking copy、verify provisional row、临时 reserve/copy峰值**。必须按实际 slot capacity、grow/restore、spare reuse，禁止用平均占用当峰值。

假定 G=2MiB、C=206848（仅示例；执行查询真实 G 与 slot shape），每 region 算术：

| mapped L | FP8 region pages | NVFP4 region pages | 全10层 dynamic节省 |
|---:|---:|---:|---:|
| 8192 | 2 | 2 | 0MiB |
| 32768 | 8 | 5 | 120MiB |
| 204800 | 50 | 29 | 840MiB |
| 92160 | 23 | 13 | 400MiB |

原 cap=206848，10层 FP8 scales 共160×206848/2^20=31.5625MiB，去除时和其它 fixed buffers 一起取整，不能把该值硬加上实际页收益。主+2×32K的例子 dynamic省1080MiB，再计各slot的fixed节省；8K短子可能完全没有 dynamic page收益。主200K压4/6层 dynamic省336/504MiB。避免把所有层补齐为同一最大row，抵消NVFP4收益。

历史经验预算5120MiB，状态≈每slot(408+104)+40×ceil(L/4096)MiB，200K+2×8K约3696，200K+2×32K约4176，+2×90Ki约5376（静态差256）。v522 已修复短分支完整恢复准入，必须用实际新峰值重算，不可将静态估算当真实 capacity OOM。示例中200K+2×90Ki压2层 dynamic省168+80+80=328MiB，可能填静态gap但不保证满峰值；选择最小满足真实页差的 mask，不先全10层降精度。

### 5.3 加速收益预计

最多2051 tokens query，10层逻辑读取差2051×4640=9,516,640B，若全部从 DRAM 以945.9GB/s读，理想字节时间差约10.1µs，相对历史200K 4.87ms plain约0.2%量级。它不是实际性能上限：gather不连续、缓存命中、调度、读scale/反量化、CTA occupancy均会改变耗时。多 row verify 有选块重叠，不能把10µs简单乘8。v328的g1u归因验证乘法并非主成本，NVFP4的潜力是减少gather存储字节/容量；只有实际测量了真实物理 bytes、读解码、proposal/verify及整个请求效果，才能提速度收益。主要机会是减少因为容量不足而发生的 host parking/排队/冷算，若原本不缺容量则无此收益。

## 6. 对应源码与最小架构

| 模块 | 当前证据 | 可迁移方案 |
|---|---|---|
| 配置 | [QsaKv F16/Fp8](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session.rs#L113-L163)；同文件778、856–882全局kv8 | 新增静态 layer plan，现有 ASTRAL_Q4_KV 默认路径不变 |
| Codec | QsaKv::new/copy_rows 同layout；existing NVFP4 GEMV是专家权重，不是KV | 独立 QSA packed codec 与 reader/writer。同布局按byte拷，异构禁止隐式转码 |
| VMM | SlotShape统一 row/region/fp8、每区域映射页 | LayerSlotShape 每层K/V region独立 row/base/region、fixed lengths。checked integer和原子式预留事务 |
| Park/checkpoint | [state.rs 946–973](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/state.rs#L946-L973) 已校验段数/大小 | 保留 precheck，新增 dtype/scale group/schema/identity，park_bytes/unpark/copy_rows同步更改，不认为旧路径有漏洞 |
| QSA reader | 现有稀疏keep、FP8/half、g1u/VT3 | 用同原始 Q&keep 逐层 reference，packed一次取2 nibble及共享scale，选中的row局部解码或寄存器融合；不能完整KV反量化 |
| Writer | FP8 per-token/head f32 scale | 独立 per16 E2M1+E4M3 post-RoPE writer，保持indexer/Q/GDN不变 |
| Verify/graph | 跨slot verify、lazy commit、CUDA Graph | 新 plan/layout进入已有graph/缓存身份（已有等价身份就复用），不同版不共享graph/address语义，临时provisional写与commit分离 |
| Draft | Q6 DFlash2 T3，独立ring与state | 首轮不压草稿，针对同目标格式验证spec/plain、acceptance与reject/rollback |

拟新增（不是现有接口）QsaKvCodecSpec {version,format,group_size,code_bytes_per_head,scale_dtype,scale_layout}，QsaLayerPlan[(layer_id,visit_id,state_id,spec)]。开关 ASTRAL_EXP_QSA_NVFP4=0/1、ASTRAL_EXP_QSA_NVFP4_LAYERS=静态明确名单（默认空）；先检查未知格式/非QSA/重复/越界、unsupported SM 后 allocation。禁止动态 per-visit 降档、跨格式KV复用、停车时反复有损重编码。原旧路径保持 bitwise，实验 feature 默认关闭。

## 7. 统一实验合同

- 固定权重/Swift/dense/head/草稿 SHA、tokenizer/template、reasoning effort、context、输出budget、采样参数、设备driver/build、clock和thermal；除 KV 计划外全部一致。索引器、GDN、draft不改。先同版本左右同期对比。
- CPU工作可先做；GPU窗口须未来明确授权、同卡串行 ABBA/BAAB、禁止并行争抢GPU。没有 ncu 权限用已可用的 CUDA event/trace/PTXAS regs-spill，不改driver配置。
- 精度变更属于B/C类，不能要求与旧FP8位级输出相同；新默认无改动路径按原A类 bitwise。**同目标、同一格式和模板的 greedy spec/plain必须逐token相同**，这是自洽正确性，不等价与FP8同质量；采样按现有 lossless 合同和统计。
- 长度8/32/128/196–200K（含输出reserve），cold/warm prefix、park/restore、cancel、自动压缩、跨多轮工具；off/xhigh分开。真实任务包含失败、超时、工具错误和重试，不删除。
- 台账 E1/T17、needle28、F2 192以及新增冻结盲验证近名、多跳、长工具轨迹和真实taskbench。题/世界/seed cluster配对，CI不把多seed当成独立题；诊断集与确认集严格拆分。
- metrics: logical+physical KB、pool_need/bytes/free、checkpoint/fixed/graph peak、GPU/RSS、PCIe/SSD、TTFT/ITL/TPOT/P95、queue/reject、restore/parking、spec rounds accepted/committed、proposal/verify、wall sec/success（全部失败耗时在分子）、model compute。

| Gate | 建议预注册门（现有repo合同更严则遵循其） |
|---|---|
| G0 重开 | 真实≤200K主＋双子因KV容量出现拒绝/换出/冷重算，或未来批准的明确容量目标；逐页计算证明可消除缺口。否则CPU储备、GPU DEFERRED |
| G1 Codec/身份 | CPU byte reference+GPU同码解码精确对照，边界/负控、非法layout拒绝、同格式恢复bitwise、默认FP8不变 |
| G2 数值及selector | 沿用M2a参考：E1每组ratio1±1%，pooled upper95%≤1.005；T17每档ΔNLL≤.02 nats、平均≤.01；同Q/index输入kept ids一致，端到端每层平均recall≥.75，且实际相对FP8严查退化并分层报告 |
| G3 任务质量 | 28needle不低于同期FP8，200K多跳/F2 off/xhigh分开；真实xhigh单侧95%非劣下界≥−3pp，关键检索/工具不得系统退化；CI不足为INCONCLUSIVE |
| G4 容量 | 同场目标上下文、恢复/增长/verify峰值无OOM、实际pool页兑现；不缩短206848可验容量，不强制4GiB余量 |
| G5 体验 | 单路/主恢复P95不劣超过3%，真实容量瓶颈消除；聚合有用吞吐建议+20%或seconds/success ratio的单侧95%上界≤.90，P95总时延≤1.03；只少bytes无体验改善不切换 |
| G6 工程 | default bitwise replay、GPU selftests、fmt/tests/现行clippy门、独立review、hash/manifest/check_package通过；生产另行授权 |

样本量按pilot的paired discordance估计。若真实差0、分歧率10%，单侧95%宽3pp的简化正态约301独立配对，80%power约688（聚类/多重比较更高）；F2192题是诊断，不能凭“无显著差别”声称等效。另锁定如384新paired cases，再按CI扩样或判不确定。严禁用 holdout 选择最优压缩层。

## 8. VK00：资产收据和实验隔离（P0）

拟新增目录（执行时与 repo AGENTS 实际规则对齐，不覆盖原台账）：ledger/tools/q4/experiments/mixed_kv/{manifest.json,capacity.py,codec_oracle.py,sensitivity.py,tests/}，输出 ledger/tools/q4/results/q4_mixed_kv_<date>/。尽量复用现有F2/needle/runner及 package 检查。

- [ ] 固定上文源码、tag/commits、权重/草稿/overlay/模板 hash、CUDA与driver，重新读取QSA层/visit/state映射、QsaKv、SlotShape、park/restore、graph和txn。标识实际 production 与候选二进制。未经批准不停止服务，也不加载新权重。
- [ ] 写 baseline_receipt.json 和历史负结果索引：T44、Q4-17b、M2a/M2b、v328、C3a/C3b、v522。只用合成/公开或用户许可的脱敏 fixture，不访问实际私密 prompts；冻结 E1/T17/F2/needles/新heldout、数据hash及判定。
- [ ] G0–6预先写入 manifest，记录 GPU支持性、工作区、实际VMM granularity，明确唯一变量是KV格式。版本变化新建arm、不事后改 gate。

交付：source-map.md、baseline_receipt.json、prior-findings.md、manifest.sha256。只有可识别的版本、完整依赖及明确实验权限继续。

## 9. VK01：CPU物理页与容量准入 oracle（P0）

[推断] 补一个[同长度、同内容范围的 HKV 对照](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#budget)。200K 十层从原生 2,281.25 MiB 变为无加密归档 2,142.61 MiB，K/V 与尺度只省 15.625 MiB，主要差额来自索引降精度。维持原生 FP32 索引作为主对照，分别报告改编码、按实际行映射、历史移出设备三项收益。不要将存盘后只计热区的显存数字用于混合编码决策。以 [04](README.md#r04) 的启动前瞻、实际检查点和峰值重算缺口。

只读目标是确定是否值得做新格式。建议接口 region_blocks(rows,row_bytes,G)->int；predict_state(plan,cap,mapped_rows,checkpoint_count,granule)->Breakdown；admit(trace,total_pool,restore_reserve)->events。Breakdown分dynamic/fixed/checkpoint/transient/reserve，基于现有pool_need做独立复算。

- [ ] 测试 row512/288、G=2MiB下8192、32768、204800、92160准确页数（第5节），包括0/1行、整除、末行、超cap、overflow/非法shape；固定FP8 scales按cap，所有fixed按256B carve和G整体取整，packed scale不另重复计费。G与实际slotcap不能硬编码。
- [ ] 对账当前FP8 pool_need、pool_fixed、pool_bytes，按实际 checkpoint count、spare slot、restore spike、verify临时rows、映射后的row count 分解。预测和receipt不一致先找原因，不把未知开销假定为可压缩。
- [ ] 对 m=1/2/4/6/10 做页差矩阵（packed scale vs separate region，首推packed）；计算真实可腾页和满足gap+安全reserve的最小m；不将所有region全padding到最大宽度导致收益消失。
- [ ] 用真实脱敏/合成的固定arrival traces计算主204800+2×8192、+2×32768、+2×92160及正常grow、cancel、park/restore、失败准入重试，逐时刻charge/physical page owner/peak。v522完整恢复峰值检查必须保留，不能只算已经commit的行。
- [ ] 对照目前真实业务有没有因KV容量被拒绝、host parking、淘汰、冷重算；若全slot已热驻、阻塞来自GPU算子而不是VMM，则 NO_CAPACITY_GAP，GPU DEFERRED；只要页级模型显示可以兑现真实缺口才启动下一步。禁止人为打爆VRAM证明需求。

输出 capacity.json（各slot、各layer、cap、rows、granule、code/scale尺寸、dynamic/fixed/ck及额外峰值、predict vs actual）、admission_trace.csv、推荐最小m及理由。CPU PASS仅证明正确账本，不代表实现通过。无真实缺口继续保留CPU储备，不跑GPU。

## 10. VK02：QAT NVFP4 codec oracle（P0）

### 10.1 数值规范

每D256 K或V向量分16组，每组16值。E2M1正幅值0/.5/1/1.5/2/3/4/6，符号位组成 nibble。scale=clip(amax/6,[2^-9,448])，转E4M3FN后使用真实解码scale进行E2M1舍入，中点为.25/.75/1.25/1.75/2.5/3.5/5×scale，按值域交替 >/≥ 对应ties-to-even；以固定tag实际运算为准。amax非有限时上游写0x7F NaN scale（不是有限480）；本地必须明确定义异常处理并与reference对照，生产输入非有限应明确报错/现有规范防污染。signed zero、subnormal、clipping与K/V上下文身份不可忽略。

此QAT KV codec没有专家权重NVFP4的tensor global scale；不要套用权重GEMV读取。K、V都是实际post-RoPE/相应attention input，独立 per16 scale。拟CPU接口 encode_vec_f32(values[256],version,rounding_mode)->144 bytes；decode_vec(bytes[144],version)->256 floats。单独 CPU精确RNE与tag实际native cast，不用GPU被测结果充当oracle。

- [ ] TDD：E2M1全部16 codes × 合法E4M3scale组合独立decode参考，正负0、smallest subnormal、tie、clip、NaN sentinel、跨group/尾/stride；拒绝非法长度、dtype、未知version和不支持head shape。
- [ ] 覆盖BF16所有正有限amax可达scale与float32关键边界；CPU reference vs v0.36 writer实际byte，注明 SM89 native分支和 software reference，不从PR旧描述断言双重舍入已经修复。不同版本结果不同则严格记 codec版本；禁止无声地改变舍入。
- [ ] 同一原始Q/K/V和kept/tail，float64高精attention计算 FP8与NVFP4 error；独立同packed bytes 解码参考用来测实现误差。比较softmax/gate/PV输出，含因果尾、空mask、跨block、NaN/边界行为；把实现bug和有损量化误差分开。
- [ ] G0且授权后在SM89独立CUDA微核 smoke，以1/2/4/8rows、多head、跨slot/页读写、same bytes decode vs CPU；核对实际device/ptx/sass、是否显式fallback、reg/spill、packed bytes。FlashInfer参考作为外部独立对照，不为一个功能把整个vLLM/PyTorch加入Rust生产。
- [ ] 非法slot/未映射区/越界pos、错误scale和stride必须拒绝或按已有slot_mapping合法忽略，任何失败不得写其它slot；同layout bitwise copy，不要求合法 encode(decode(bytes))一定保持旧编码（重新计算scale可能选另一合法表示）。

G1：所有已知向量/边界通过，GPU数值容差预注册（使用同bytes reference以及正常 FP32/BF16 累加误差决定 maxAbs/relative 容差），异常行为明确。仅此成功不能证明真实模型质量；才准VK03。产出 codec_vectors.json、byte_diff.jsonl、oracle_report.md 和SM89 smoke receipt。

## 11. VK03：真实 QSA 层敏感性与最小 mask（P1）

同一次前向采集少量 raw post-RoPE prequant K/V、Q、kept/tail与stage输出，只用公开/合成fixture的必要切片。不要把已有FP8解码再NVFP4当“原始精确数据”，避免复合量化误差。先固定相同 Q/index/selected indices 比较注意力误差，再让整模型自由生成、观察后续层selector drift。first QSA layer（3）在相同输入下选择集应完全不受本层K/V格式改变；后续层差异可能由前面数值改变导致，非必然 bug。

以真实 E1/T17、near-name F2、N-hop、工具/密码式标识符检索、中文与代码多轮作为诊断。按 layer/head/位置/难度记录 attention相对误差、QK/PV/K/V误差、softmax KL、正确答案与 distractor logprob margin、首次错误 token、后层kept recall。比较同编号、同 QSA选择与真实最终任务，不能仅用平均KL。

| arm | 目的 |
|---|---|
| A | 实际部署权重+现用FP8，plain和现有DFlash2分别测 |
| R | 同权重 BF16 KV，在可装下的短上下文作为精度参照 |
| L_i | 每次1个QSA层NVFP4，十层逐个诊断 |
| M2/M4/M6 | 按诊断排序的低敏感层最小候选，m由VK01容量决定 |
| M10 | 全NVFP4容量/质量边界；不是默认 |
| N_m | 同m随机或预设早/晚层负控，检验敏感性筛选价值 |
| K-only/V-only | 条件性的纯数值诊断，若需不同 K/V region必须另设ABI，不是首期部署格式 |

- [ ] 分 train/diagnostic、validation、confirm，冻结case、seed、mask选择规则；首先同输入CPU attention对比，按层输出诊断rank；如要聚合rank，预注册评价指标和tie break。
- [ ] 小pilot逐layer，先对短/中长位置；以最小有效m为核心，不强制每个m都上GPU。比较相同m的N_m（例如层顺序固定、同规模随机，记录seed），预防选择过拟合。mask在诊断集定型，holdout只用一次确认。
- [ ] 8K/32K/128K/204800逐段扩大，前一层级正确与VRAM gate过才推进。E1/T17和28needle复验；F2重复历史192用于诊断，加全新≥384盲化或根据CI扩样；思考 off/xhigh各自配对。200K BF16参照装不下时报告限制，而不以缩短参照冒充同长度对比。
- [ ] 自由生成多跳、罕见近名工具参数、状态跟踪、代码、人机多轮，记录模型输出长度、截断/无效tool/timeout、accuracy和paired difference。锁定同模型权重，不用其他量化/Swift/draft改变覆盖KV误差。
- [ ] 同格式target与相同sampling下 greedy plain/spec逐token一致；单列实际 rounds、acceptance（含bonus）、proposal/verify时延，不能用另一个目标模型的 self-consistency说明质量不变。
- [ ] 配对 CI和关键slice门均过才选择最少满足实际页收益的mask；若M10质量差、M2剩余gap大，则停，不扩大到其它QSA层来凑收益。只报告可兑现性。

交付 layer_sensitivity.csv、mask_manifest.json、paired_ci.csv、raw_eval.jsonl（脱敏）和质量报告。每个arm标实体层ID/visitID、dtype/map、原始诊断与盲验证身份。G2/G3失败不能被速度或容量抵消；G4未过不得申请生产切换。

## 12. VK04：per-layer布局和状态事务（P1）

目标是最小 typed layout，而不是重写已运行的VMM。仅G0–3正证据后启动。拟定 LayerKvRegion {codec, logical layer/visit/state ID, K/V row_bytes, region block lengths, VA base offsets, mapped blocks, fixed scale offsets}；StateLayoutIdentity 纳入现有 target/model/adapter身份、各层codec版本、scale group/offset、cap兼容、tokenizer和graph原有约束。若已有身份等效则复用，不新增重复概念。

- [ ] TDD planner：全FP8计划row/region/offset与旧代码完全一致；混合按每region prefix sum计算，独立checked arithmetic和G对齐；测试mask为空、任意非连续层、layer/visit/state编号错置、重复选择、非法type、capacity变化、lastrow/尾。用VK01独立CPU oracle对照，不共享错误实现。
- [ ] TDD pool事务：先计算所有region映射增量和必要checkpoint/restore峰值，一次 preflight 总资源，失败前旧state不变；故障注入第k区map失败，只撤销本次新映射，旧owner/path可继续，重试不双重释放或悬空。保留v522失败所有权及完整回迁准入。
- [ ] QsaKv::new、copy_rows、bytes、park_bytes、pool_need、pool_fixed、checkpoint_lens按每层codec。FP8 scales保持固定区，packed NVFP4按row存数据和scale；若不同schema，fail before mutate而非在park/unpark隐式有损转换。
- [ ] TDD state sequence：fresh→prefill→decode→verify provisional→commit/reject/rollback→park/unpark→resume→cancel/free。覆盖主196K、两短slot、跨页增长、多rows、partial tail、pool不足、spare reuse、failed restore/cancel后重新进入。比较原不中断同格式bytes及后续greedy，全路径无 stale position/owner。
- [ ] Cache/graph identity：不同codec、不同mask、不同model/draft/config不得复用旧prefix/parked bytes与graph（即使 buffer size巧合同一），以已有等价身份或显式新增字段保障。固定session plan、同一预编译图只能读取对应状态布局；首版不引入在线 per-session动态精度、更不允许同session口感切换。
- [ ] 验证 return/error 路径与cleanup：多次失败/重试/cancel，不漏页、不重复归还、不破坏仍持有对象；每步实际free blocks和预测对账，所有slots释放后pool free恢复。copy前验证源/目标数量/size/layout，不因为新字段减少原有 prechecks。
- [ ] default flag off 做原回放/完整原格式验证；新feature只进独立实验branch、独立model ID。先小规模 layout/allocator tests，再GPU正确性；禁止为此修改原生产预设。

预计数天起，依状态事务复杂度；前置条件不成立则不投入。实施路径建议最小修改 session.rs 的 QsaKv和plan、session/state.rs 的 SlotShape/map_rows/park/unpark/pool_need，必要时新 qsa_kv_layout.rs；避免一patch重写大型文件。独立审查 rollback、lazy commit、mapping lifetime和v522容量失败路径。

## 13. VK05：SM89稀疏读核与 DFlash2 verify（P1）

候选A：独立上游FlashInfer reference（小矩阵、固定版本），验证QAT格式与同kept对照；不把整个vLLM/PyTorch带入生产。
候选B：本地CUDA packed reader，保持现有选择、split-K/softmax/gate，select后读取每4bit nibble和 per16 E4M3 scale。每字节一次取两nibble、每组scale复用一次，按SM89测算选择half或寄存器解码/小表，禁止完全解压200K KV。已有权重NVFP4解码表可借理念，但不能复用专家权重布局/scale语义。

- [ ] 真实Qwen4 geometry：16Q/2KV×D256，512×4选块、0–3tail，长短 context；B1/B2/4/8 verify、同expert/session无关的 kept lists，真实与随机散布各一组，记录selected-block union及重合率（现有Refract union方案已讨论，统一复用探针）。
- [ ] CPU float64 reference和GPU同 packed bytes 的stagewise比对；测试same-kv量化读路径、因果tail、masked或split空分片、duplicate IDs（按现有定义）、非法越界、align、mixed slots/state IDs。QSA输入/选择同源，避免把quantization error混入解码正确性。
- [ ] 对照 X0原FP8，X1 NVFP4 reference，X2同NVFP4合并读取。单独A/B码本读取成本vs布局/融合；用 CUDA events及可用profiler观察实际bytes、L2、reg/local spill、occupancy、scratch和full kernel耗时；同 seed 温度ABBA按相同shape，不拿SM120/GB10 tile参数直接设置。整体延迟以无profiler fixed workload确认。
- [ ] 若发现多query重复解码是主瓶颈，才验证 once-load union，必须保持每个row的membership/causal mask，不能剪块或额外读隐藏历史而影响数值。避免重做无效的FP8QK/PV或宽9–16 verify。
- [ ] DFlash2 同target/同codec greedy spec/target-only逐token等价；包括reject/rollback、多row跨页、provisional失效、lazy commit、prefix hit、park/unpark后继续。草稿 Q6 与其ring保持原格式，target taps按既有定义，不能因为目标NVFP4而默认用其它draft。
- [ ] 记录实际 committed tokens/round、bonus、accept率、proposal和verify耗时；同目标 acceptance可能变化，且单QSA快不代表整个 spec快。Amdahl按同期占比 s 与该模块时间比 r，用 s(1−r)仅做估计，随后全路径 ABBA 证明。
- [ ] 若任何 shape无法通过同codec数值/skip-tail检查或内存scratch抵消收益，关闭新kernel；容量型candidate可允许小幅单路损失（G5约3%），最终是否有真实并发益处由VK06判，不以微基准提速替换质量。

上游4over6疑似质量优势不混入首版；Qwen4专用reader未支持该变体，若以后验证则独立新codec/train质量合同，不能借当前NVFP4测试通过直接放行。

## 14. VK06：200K主会话＋两个子代理验收（P1）

容量节约≠GPU并发吞吐提升。当前已支持会话停放、VMM与跨slot批量验证（C3a等），目标是减少实际队列、换出或冷算，并保留主session低延迟。A=同期FP8生产等效配置，B=通过质量门的minimal NVFP4 mask，同全部权重、model、config、template和admission条件，仅改变codec。

| 轨迹 | 配置 |
|---|---|
| 单路 | 8/32/128/196–200K，cold/warm，plain/spec，固定256/512token及真实xhigh任务 |
| 主+2×8K | 长主先建立状态，两个短子不同prefix，分别于稳定decode后固定t=2s、t=3s到达 |
| 主+2×32K | 相同arrival时间与输出预算，前缀/工具不同；观察实际page可用 |
| 主+2×90Ki | 仅真实业务需求且G0成立，避免虚构必须容量 |
| 真实Agent | 固定开放到达与闭环worker各自报告；成功率、工具格式、时间、恢复与公平性 |

- [ ] 每种重复至少5次固定token回放、真实任务按CI冻结。区分enqueue/admission/prefill/first-token/finish/park/restore，记录poolfree/peak、拒绝/evict、cold recompute、H2D/D2H bytes、恢复时延及真实有用吞吐。计总wall包括全部timeout/失败/重试，不删除。
- [ ] 同期输出 p50/p95 TTFT、ITL、TPOT、P95 E2E、主恢复P95、子代理完成时间与fairness；闭环与开放环不同不可混用。主+双子峰值窗口要包括正常grow、provisional verify、park、restore和cancel；不靠人为OOM证明需要容量。
- [ ] 同格式不限时续写 vs 交错后恢复比较真实greedy输出、bytes及checkpoint ownership。若40层精度mask改变则不和旧目标bitwise作要求；实际xhigh任务对FP8做非劣评价。
- [ ] G0–6全部通过且确认先前容量瓶颈真正消失：候选可多保住要求的slot、不需要旧host swap/cold算，主恢复不劣超过3%，整体有用吞吐/秒每成功任务实质改善，P95不过门即停止。若仅poolfree增加但原来都热驻，结论为“技术储备，未带来当前可用收益”。
- [ ] 验证原Chat/Responses、pi prompt auto-compaction、max_tokens截断、strict:true不支持函数返回400等API合同、xhigh正常。此次不新增功能声称，不改变原端口或默认模型。G6、PR review通过后仍需要单独用户部署授权。

产物：run_receipt.jsonl、page/queue timelines、paired success CIs、P95对比、recommended-mask.md。回退原FP8，必须使用原cache namespace或合法新建状态，绝不可把NVFP4 buffer交旧reader。保持原binary原模型和配置只读。

## 15. VK07：Inkling循环模型的后续技术储备（P2）

[推断] [全局槽与滑窗账](HorizonKV-Qwen4-Inkling-SM89-Research-20261227.md#local)按访问逐一计费。R3 八个全局 KV8 槽在 204,800 行合计 3,300 MiB，原生全局注意力没有 QSA 的候选集合。冷块按需选读会改变注意力，不能计入同精度分层。先验同一槽跨行精确共享和完整槽恢复，跨遍、量化和新稀疏选择器各自单列。

Inkling原生 loop 中共享权重不等于共享state；已有T44 global visits FP8、SWA其它精度。新vLLM混合recipe不是Inkling的新发现，也不证明可以按visit新压4bit。只有用户明确批准新的容量目标和上下文问题才重开。

- [ ] 先读旧 Inkling KV4、LoopKV writer/reader、T44 和固定 R3 结果，按global/SWA state、conv/coda、controller/checkpoint及过期语义盘点动态/固定容量。沿用VK01的逐页账方法，不套Qwen4 10QSA公式。
- [ ] 若有实际新增容量问题，在固定 native R3 拓扑、真实自建历史 writer/current reader下测试最小角色层的量化，区分多pass实际访问与权重共享。不能混用R2写的cache给R3或复用不同pass状态；不改变C32实验。
- [ ] 验证跨loop恢复、尾部rollover、多步工具检索、自由生成及已定质量门。不得以Qwen4 GSM8K或其它硬件的NVFP4数据作为Inkling质量证据。当前仅保存CPUcodec/schema工具，无GPU计划。

## 16. 任务、预估工作量、交付包与回滚

| 任务 | 粗略工作量（不含设备等待） | 输出 |
|---|---|---|
| VK00 | 半天CPU | 固定证据与配置、研究对照 |
| VK01 | 0.5–1天CPU | 物理页oracle、是否重开 |
| VK02 | 1–2天CPU＋获批的小GPU窗口 | codec向量、byte reference、SM89正确性 |
| VK03 | 依pilot与置信区间1–3窗口 | 层敏感性、minimal mask、质量 |
| VK04 | 2–5日或更久 | 安全layout/transactions/allocator |
| VK05 | 2–5日或更久 | SM89 sparse read、spec正确/微基准 |
| VK06 | 1–2窗口起，真实任务按预算 | admission/真实任务/尾延迟与吞吐 |
| VK07 | 暂存不立项 | 独立Inkling条件 |

以上估算不是承诺。VK01无真实缺口则停在CPU储备，VK03无合格mask则停止后端工程。依赖为 VK00→VK01/CPU-VK02→有授权的GPU-VK02→VK03→VK04/VK05→VK06；CPU可并行准备，同一GPU必须串行。

未来研究回执：
- manifest.json：每arm模型/权重/overlay/draft/二进制/codec plan/hash、driver/设备、各slot cap/context、seed/template/effort、数据版本及冻结gate。
- source-map.md、capacity.json、page_receipts.jsonl：按层codec/row/region/G/cap/scale offsets/动态页、fixed/checkpoint/临时峰值，预测和实测解释。
- codec report/negative vectors：CPU/GPU已知向量、非法场景、rounding/finite/copy身份验证。
- layer_sensitivity.csv、mask_manifest、paired_quality.jsonl和CI：完整盲化分组、failed case、output truncation、kept perturbation、NLL与质量。
- timing/queue/restore traces：逻辑/物理显存、实际admission、accepted/committed/round、spec/TTFT/ITL/P95、秒/成功及硬件状态；失败不删。
- decision.md、negative_results.md、manifest.sha256以及现有check_package、测试门、复现命令、独立review。尚未执行不得标PASS。

关键失败模式 → 对应verify：
1. 同uint8不同dtype/layout错读 → VK02 codec negative及VK04identity；2. short slot rounding/fixedscale或checkpoint漏计 → VK01/04；3. 某region mapping失败导致状态丢owner → VK04 fault injection/v522回归；4. DFlash2 provisional、尾部block、cache prefix和park后使用stale → VK03/05/06；5. 量化损伤近名或工具正确、思考变长 → VK03/06 paired xhigh及off；6. 将旧权重量化风险误认为KV → 单因素arm；7. 只看到理论容量和最高tok/s → VK06真实P95和全部失败的secs/success；8. GPU占满/生产不兼容 → 隔离窗口、G4与默认feature关闭。任何未知格式或错误shape不允许默默fallback。

回滚：原FP8权重/二进制/启动配置只读且有checksum，独立试验端口/modelID/cache、worktree。任门失败停止当前实验臂、释放本臂资源、销毁新codec的临时cache，不改变原生产；原缓存不能被混精计划读取。未来获得单独切换授权时先保存真实恢复命令/旧build/hash/健康回放，失败恢复并复测。不可自动停、重启当前生产，不删用户原有未提交文件，不使旧结果成为伪PASS。所有停止与重开条件有回执可查。

## 17. 最后决策

首要是 CPU 页级精确账与数值oracle，**真正需要容量后再用最小层mask做原生NVFP4和FP8混合**。在4090上这是有实质支持且值得保留的低位cache方向；仍不代表可以无损替换现FP8或加倍速度。如果一主两子实际经常因VMM水位换出/冷重算，2/4层安全降精度即可填平部分缺口，会比全NVFP4更合适。原本已容纳所有目标会话、或质量/时延门不过，则维持现有策略。无需为了这次release放弃当前Qwen4/C32工程。

## 18. 源码与研究引用

- [release v0.36.0](https://github.com/vllm-project/vllm/releases/tag/v0.36.0) · [混合格式PR69031](https://github.com/vllm-project/vllm/pull/69031) · [Qwen4旧架构PR73459](https://github.com/vllm-project/vllm/pull/73459) · [Blackwell PR72087](https://github.com/vllm-project/vllm/pull/72087) · [XPU PR71939](https://github.com/vllm-project/vllm/pull/71939)。
- [CacheConfig](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/config/cache.py) · [FlashInfer](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/v1/attention/backends/flashinfer.py) · [KV interface](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/v1/kv_cache_interface.py) · [recipe tests](https://github.com/vllm-project/vllm/blob/v0.36.0/tests/quantization/test_fp8.py)。
- [QSA implementation](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/models/qwen4_exp/nvidia/qsa.py) · [writer](https://github.com/vllm-project/vllm/blob/v0.36.0/vllm/models/qwen4_exp/nvidia/ops/qsa_nvfp4.py) · [QSA reference tests](https://github.com/vllm-project/vllm/blob/v0.36.0/tests/models/qwen4_exp/test_qsa_reference.py)。
- [本地 QsaKv](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session.rs#L113-L163) · [state/VMM](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/model/src/qwen4/session/state.rs) · [权重NVFP4（非KV）](https://github.com/lkyprogramer/inkling-4090-engine/blob/a997255ad1c8ed9b116d2f94a075ead7f23f3378/crates/kernels-src/cu/gemv/nvfp4.cuh)。
- [旧 QSA KV审计](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/research/20261211/qsa-kv-plan-review.md) · [实验台账](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/docs/07_tasks.md) · [F2](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_qattr_20261225/README.md) · [taskbench](https://github.com/lkyprogramer/CodexGame/blob/8ad9cf9dba1b552e9431b95542a03affc3baf6d3/ledger/tools/q4/results/q4_taskbench_20261225/README.md)。

所有新实验尚未运行，不影响当前生产及既定计划。
