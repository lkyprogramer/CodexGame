# Faster Inkling-2-Mini × ResearchBoost-Agent：循环模型训练、推理与独立验收探索

2026-12-31（北京时间）｜只读源码审计｜三路 Astra 6.2 Max 并行复核

## 1. 结论和优先级

这次研究直接针对 Inkling-2-Mini 的循环架构，价值主要在**优化训练系统的工程方法、独立验证和实验自动化**，不是一个新的循环模型或能直接提升 4090 解码 4.91 倍的 CUDA 补丁。

真正建议保留并有条件实施的方向：

| 优先级 | 模块 | 推荐 |
|---|---|---|
| P0 | IRB-01 离线 trace 分析 | 如果原 Nsight SQLite 仍在，用 CPU 直接借 RBA 的区间统计和重复短核链分析；无需新的 GPU 或模型 token |
| P0 | IRB-02 冻结裁判 | 在已有 TaskBench/ABBA 等门禁上加独立最终验收和已知错误必须被拒绝的负控；不安装整套 RBA |
| P1 | IRB-03 逐 visit 语义 oracle | 下次循环、缓存、多会话协议改动时补真正缺失的边界，不重跑已经通过的前缀实验 |
| P1 | IRB-04 共享权重量化缓存和训练显存 | 仅未来批准新的原生 loop/controller/draft 训练且 profile 显示重复打包或激活重算瓶颈时试 |
| P2 | IRB-05 per-pass 路由统计 | 复用已有 probe 作为任务难度/失败分层诊断，不改变选路，不增加专家副本或重新立项 |
 
当前建议仍然先完成 Thinkingless 四遍真实工具任务、既有循环结构探索和停止条件；不要重开 IR0/IR1、K18/K20/K23 或失败的 C32 旧实验。此文仅提出条件性技术储备，不改变生产代码、配置、权重、台账或 GPU 队列。没有运行用户 4090，也没有复现作者 B200 训练。

## 2. 可追溯版本和硬件

| 对象 | 固定版本/条件 |
|---|---|
| Faster Inkling2 Mini | 04ee94ed0bb9ef5c54372dea4660ef488e151643，Apache-2.0 |
| NeMo Automodel 原基准 | PR #4914，5192b5a9f57d3bfc458c60f6651cb91cdaeaeca0 |
| ResearchBoost Agent | 6e77b56e55b1a9b72bdecf423f265d884b8d6457，Apache-2.0 |
| 自研引擎 | main c5b464c9aaa270a26cef6b1a81e3057130e8ce08 |
| 实验台账 | 4090-report 7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175，v3.0.549 |
| 上游硬件 | 单机 4×B200，EP4（每 GPU 负责专家集合），71.7% 视觉 token |
| 本地硬件 | 单 RTX4090 SM89 24 GB，64 GB RAM |

[文章](https://ai4ai-for-anything.github.io/blog/Inkling2-Mini/) · [Faster 固定源码](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/tree/04ee94ed0bb9ef5c54372dea4660ef488e151643) · [NeMo 基线](https://github.com/NVIDIA-NeMo/Automodel/tree/5192b5a9f57d3bfc458c60f6651cb91cdaeaeca0) · [RBA 固定源码](https://github.com/DAGroup-PKU/ResearchBoost-Agent/tree/6e77b56e55b1a9b72bdecf423f265d884b8d6457) · [当前引擎](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08) · [台账](https://github.com/lkyprogramer/CodexGame/tree/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger)。

两个开源项目的许可证不代表全部模型权重、数据、依赖有相同许可证；若引用源码保留原许可证、版权、NOTICE（如有）及修改记录。

## 3. 性能核实：为什么能快近 5 倍

对齐后为 GBS256、4096 长度 packed sequences（约 104.5 万有效 token/优化器步），四卡总吞吐，FusedAdamW。最终每卡 microbatch 16、梯度累积4；基线8×8。原始未打包版本 GBS64、89.7% padding、每步约2.7万有效 token，不能将其与最终的55.7×比值解释成同一训练 workload 或单一优化。

| 配置 | 4 卡有效训练 tok/s | 秒/step | 注 |
|---|---:|---:|---|
| 原始未打包 | 1,293 | 20.87 | 非同等工作量 |
| packed BF16 基线 | 14,662 | 71.31 | 可比基线 |
| PR #4914 全开调优 + packing | 30,473 | 34.31 | 已优化基准 |
| 新融合+NVFP4+FSDP2 | 64,396 | 16.24 | 无 EPLB |
| 纯 B200 MXFP8 备选 | 64,400 | 16.24 | 无 TE/HybridEP |
| + EPLB v1 | 69,977 | 14.94 | 零额外专家副本 |
| +32 副本、10 次 MoE 缓存 | 71,494 | 14.63 | 推荐长跑，余6.8GiB |
| +48 副本、4 次 MoE 缓存 | 71,984 | 14.53 | 峰值，余0.13GiB |
| 人工均匀路由 | 78,837 | 13.26 | 改变真实路由，仅诊断上限 |

4.91× = 71.31/14.53，2.36× = 34.31/14.53。+48 峰值只比 +32 长跑配置快约0.69%，却几乎耗尽显存，两者还改变 MoE 缓存次数和 LM head backward 路线，不是单变量副本消融。上游训练 tok/s 计有效输入、视觉和 prompt，非全部监督 token（数据中非监督位用 −100 mask）。

### 3.1 瓶颈和质量证据

packed BF16 71.31s 内，dense/MoE matmul 7.50s（10.5%）；未融合 AttnRes、ShortConv、MessageController、归一化等36.10s（50.6%）；其它14.33s（20.1%）；跨卡等待9.40s（13.2%）。小核融合联合把36.10降至2.46s，是最主要收益，不是单纯矩阵量化。

配置冻结视觉、不冻结 language；跳过长样本、没有验证集；FP32 主权重/BF16 moments、关闭 checkpoint 保存。作者只报告相同批次5步 loss，Step5 0.802–0.814；EPLB v1 与未开启差0.0001。没有长训练收敛、代码和工具成功率、200K 上下文、R3→R2 或 Thinkingless 质量证明。博客中“loss 对齐”不能扩展为严格训练/推理无损。

[训练配置](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/configs/inkling2/inkling2_mini_sft_4gpu_nvfp4.yaml#L44-L116) · [公开验证说明](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/README.md#L81-L87)。

**复现边界：** 脚本 REFERENCE=1 仅 unset 多个开关，并显式禁掉 CUDA/Gluon；vision varlen、FP32 FSDP coalesce 与 MC_3WAY 的代码默认仍可开启。复现原基准应用独立 NeMo 5192b5a 加最小 packing，输出实际命中 kernel/开关，而非只看 REFERENCE 名称。这不是指控作者测量错误，而是实验可复现合同。
[reference launcher](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/scripts/train_inkling2_sft.sh#L26-L37) · [vision 默认](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/vision.py#L503-L516) · [3way 默认](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_message_controller.py#L713-L735)。

## 4. 架构改造源码审计

物理参数层24：L0–5、L18–23 各1次，中段 L6–17 循环3轮，共48次访问。24Q头、8KV头、head_dim128、40局部SWA / 8全局注意力；局部窗口1024；动态相对偏置特征16维；每层128专家 top8、中间维1152；4路宽4 ShortConv。重复物理参数不等于 KV、卷积、bank、route 或 activations 同一。

### 4.1 核心新旧核的边界

| 技术 | Faster 训练侧行为 | 本地实际状况 |
|---|---|---|
| 文本/视觉 packing | 10.3%→99.7% 有效槽，视觉 microbench330.9→169.1ms | 本地文本 prefill 非固定4K padding；仅以后多模态训练有相似瓶颈 |
| AttnRes/Controller 融合 | 避免大量 eager 小核运输 | 本地已有小M三路控制器、RMS/Q8 融合；17%是上游反向不是 decode |
| ShortConv 寄存器滑窗 | 静态 taps、宽4、prefix=3、非FP32、最后轴连续，跨t复用 | 本地 decode 已融合，串行 conv_res 已三寄存器滑窗；并行记录每行 history 供 verify 回滚 |
| Relative bias | 不在整个 forward→backward 区间存活大展开表 | 本地已在 QK tile 直接算16维偏置，远区跳过 |
| NVFP4 weight caching | 同一权重跨GA/pass/recompute/backward缓存，最多36→1重打包，省0.55s/step | GGUF 已加载到设备，无每pass重打包 |
| Loop-aware EPLB | 物理层跨pass统计，重排专家到各卡，减少EP流量 | 单卡没有 All-to-All；真重放专家布局已经结案 |
| Activation checkpoint cache | 只复用同一访问的前向结果供反向重算 | 不等于跨visit或跨token复用 |
| Chunked CE / FSDP | 大词表训练显存与通信 | 训练阶段有参考；不替换本地 LM head/推理 |
| B200 FP4 MMA/TMA/Gluon | Blackwell 原生硬件 | SM89 无原生FP4 TC/TMA；不可简单改目标后运行 |

### 4.2 源码与博客存在的两个重要差别

**相对位置偏置。** 文章概述称在片上直接重算、不展开大表。固定代码实际上仍在完整 forward 调用中构造 prof_2d，通过 torch.empty 和 torch.bmm 物化临时展平表，再传给 Gluon/Triton attention，随后释放；backward 仅从 compact relative/table 恢复并重建临时 prof_2d，还分配 dprof_2d。正确表述是减少 forward 到 backward 之间持久保存的大中间量，并非运行过程绝不物化大表。SM89 fallback 仍有显式 aligned profiles，gated 路径还要求 CC major≥9。
[alloc/BMM L1048–1078](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_attention.py#L1048-L1078) · [forward L2077–2103](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_attention.py#L2077-L2103) · [backward L2120–2163](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_attention.py#L2120-L2163)。
本地 [inkling.cu L1838–1858](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L1838-L1858)、[L1909–1948](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L1909-L1948) 已直接融入QK。外部 16.3 GiB 是训练峰值整体减少，不是本地 KV 能节省的显存。

**三路 MessageController。** 仅 local 层共用 destination/norm 的 QKV 能走三路路径，global 保持独立。上游不是整个 controller 一次 launch：先 norm，再 down 和 message/gain-forget 的 matmul/bmm，最后 gate+RMS epilogue。其 CUDA 特化编译 sm_100a，另有 Triton fallback。 
[model.py L201–228](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/model.py#L201-L228) · [triton_message_controller L544–574](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_message_controller.py#L544-L574) · [SM100a L2549–2561](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/cuda_kernels.py#L2549-L2561)。
本地小M已 down3+combine3 两发、三路norm/Q8一发，[inkling.rs L2184–2215](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L2184-L2215)，大M K22-I 已 apply+RMS+Q8，[L2221–2235](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L2221-L2235)。后续只有在真实 profile 暴露足量的局部读 destination 重复，才考虑合并现有后两段；不能伪装为第一次引入 QKV 融合，也不能把 BF16/FP32 舍入路径改变当逐位等价。

### 4.3 ShortConv：用真实时间账直接限制收益

上游静态宽4 fast path [triton_convolution.py L208–248](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_convolution.py#L208-L248) · [L331–353](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/triton_convolution.py#L331-L353)。
本地 decode [L580–590](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L580-L590)、[L658–681](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L658-L681) 已合并K/V conv+norm+cache 写，[L843–872](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L843-L872) 已有三值滚动寄存器及 residual。并行路径 [L1249–1300](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L1249-L1300) 是 FP32、可能动态 taps，不能照抄 BF16 静态训练版本；verify 为每行写 hist，供回滚。

IR0 60K spec trace 中 conv_par、conv_res_par 均不在 Top12；第12名占累计kernel持时1.4%、四舍五入上界1.45%。两个核即使完全消失，整轮理论节省小于 2×1.45%×17.207/18.739≈2.67%；6K 同口径上界约3.89%。历史 32K/131K/200K 冷 prefill 的这两个核也不在 Top12，最后一名占比分别1.46/1.52/1.38%，假设两核均提速2倍，kernel持时节省上限也只约1.47/1.53/1.39%。这些是条件上界，不是实测，若 overlap 则更不能直接相加成墙钟。没有3%级收益证据，不新开试验。
[IR0 trace](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_expert_launch_20261230/nsys_summary.txt) · [旧 cold prefill trace](https://github.com/lkyprogramer/CodexGame/tree/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/k22/results/prof_20261204T090141Z)。

### 4.4 MoE 精度、布局与训练缓存

上游 [layers.py L293–309](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/layers.py#L293-L309) 为交错 gate/up、在 down GEMM 前乘 router weight，再作 cast；本地 [inkling.cu L829–840](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/inkling.cu#L829-L840) 读两半布局，激活后先 Q8，[inkling.rs L2533–2559](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L2533-L2559)、[L2641–2652](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling.rs#L2641-L2652) down 后加权。数学实数线性可交换标量，但隔量化/舍入并非逐位等价。这是跨实现 reference 的关键边界，而非本地已证实错误。

步内缓存实际条件包括 optimizer generation、tensor version、data pointer、recipe（部分路径 dtype）；不是仅按物理层共用一个缓存。冻结权重推理根本不重复打包，无直接省时。 [experts.py L2445–2472](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/moe/experts.py#L2445-L2472) · [L3490–3503](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/moe/experts.py#L3490-L3503)。模型前向每遍回到 prelude，bank 只用上一遍，每次 visit 重算路由，[model.py L736–788](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/nemo_automodel/components/models/inkling2/model.py#L736-L788)；本地 visit slot 明确独立。缓存物理参数和重算同一次访问不同于跨 pass KV 共享、缩短循环。

## 5. 本地台账对比和止损

- IR0/IR1 已关闭：6K/60K 专家相对带宽下限的可消除部分只占全轮5.8%/4.5%；真实22层12.7GB不同权重布局时间比1.000，人工只复用同一权重+11% 属 L2。只算一行比多行快1–5%，整体不足3%。[IR0/IR1](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_expert_launch_20261230/README.md)。
- K18 四行共享 KV 200K DFlash2 141.2→192.5 tok/s、逐位相同。K20 局部快16.8–18.3%，但请求改善0.181s小于散布0.229s；K23 1K plain 融合预估改为1.5–2%，不足3%。[历史](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/docs/04_astral_fork.md#L76-L82)。60K 每轮18.739ms，累计GPU kernel17.207ms，FP16 global splitm4 24.7%累计时间≈22.68% round；如果假定这一核耗时减半、其他不变，上限1.128×，不是实现预测。
- v547 prefix 已5项GPU验收，12-turn ABBA逐位一致，2–12轮首token 9.721→0.968秒，显存23532→23536MiB，decode基本不变；不等于不同客户端并发共享。[回执](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_prefix_20261230/README.md)。
- 55题原版 Inkling47/55、每成功模型373.2s/墙钟434.5s、29K输出；Qwen4候选92/110、38.4s/85.5s、12.9K输出。去掉重复 prefill 预计176s，尚非实测。Thinkingless四遍待验；前三项收口后若 model s/success>76.8s（Q4×2）且没有更高通过率，只作研究不部署。[项目转向](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_turn_20261230/README.md)。
- C32 28.42M learnable controller/query 已有单token NLL 有效但自由生成失败：R2+C32 7/48、442s vs R3 48/48、143s；R2多次达到生成上限，不能因为新训练实现更快就重新立项。[C32整题](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/c32_whole_question_20261228/README.md)。

## 6. IRB-01：零 token、零新 GPU 的 trace 分析

RBA 的标准库 Python kernel_util.py 可以脱离 agent 单独用于只读 Nsight SQLite/Kineto；分 stream 找重复小核链，合并时间区间得到 GPU 时间并集，标识 graph 是否捕获到节点。这里恰好存在可复用的本地改进点：[ir0_sum.py L6–20](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/ledger/tools/q4/results/inkling_expert_launch_20261230/ir0_sum.py#L6-L20) 已按相邻 accept 划分 verify 轮，但 tot=sum(busy.values()) 是 kernel 持时和，而存在多流并行时不等于墙钟并集。**这不是已证明旧结论错了**；必须读取原始 SQLite（是否仍留存未知）才能核实。
[工具读取 L77–106](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/skills/kernel-utilization-analysis/scripts/kernel_util.py#L77-L106) · [union L127–137](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/skills/kernel-utilization-analysis/scripts/kernel_util.py#L127-L137) · [统计 L254–284](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/skills/kernel-utilization-analysis/scripts/kernel_util.py#L254-L284) · [小核链 L327–367](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/skills/kernel-utilization-analysis/scripts/kernel_util.py#L327-L367)。

最小实施：
1. 先查历史 runs/q4/conc/ir0/nsys6000.sqlite、nsys60000.sqlite 是否留存；只读拷贝到隔离分析目录。只有汇总 txt 则无法重建完整时序，记录缺失，禁止为这个目的重跑。
2. 继承相邻 accept 划定的同一窗口，输出 kernel sum、union、span、overlap、idle、per stream、family/short-chain。用合成相交区间 [0,5] 与 [3,7] 校验 sum=9、union=7、overlap=2、span=7；单流对照 sum=union。
3. 实际 kernel bytes 必须来自显式权重/布局模型；blocks/SM 不是 occupancy；无 ncu 硬计数器时带宽仅估算，使用本机同口径有效带宽而非套 Blackwell 名义峰。
4. 仅新候选或排序有实质变化再唤一轮 Agent，并解释 Amdahl 上限；IR0/IR1/K23 已结案不因计算口径修饰而重开。未经新计划授权不运行 GPU。

## 7. IRB-02：冻结裁判与低 token 实验控制

RBA 是 harness 而非训练出的新优化模型。本案博客明确 Neon + 人工监督；不等于已通过 RBA 全部统计门禁。其源码将结构、收益、逐位、统计层分开，优化者结束后由外部 harness 跑 final，并用哈希检查任务/裁判文件、不收 quick/skip-timing 或未达阈值的结果。真正可借鉴：先证明 judge 能抓到故意坏的实现；独立最终裁判；所有候选对固定原 baseline，而非每次把较差版本当新参考。上游统计门针对训练的单种子3σ不能替代本地任务非劣门。

[规则](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/docs/judge.md#L5-L34) · [accept.py L18–59](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/goal/clawo/accept.py#L18-L59) · [judge.sh L13–32](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/goal/clawo/judge.sh#L13-L32)。

**为什么不直接装整套：** init_task 脚本创建空 bench/task，需要自定义验收器；某内置 LLaVA 样例 check 不接通用 harness 的 --final，存在版本兼容边界。其 run.sh 默认 token/单轮时长未设上限，采用本机 Codex/Claude/agy 和 claw-orchestrator，bubblewrap 不可用时回退 direct、默认 host network，可能复制宿主登录凭据。不能直接在生产目录或服务上运行。本文不运行外部脚本或取得凭据。
[初始化](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/goal/init_task.sh#L13-L20) · [样例 check](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/tasks/llava/bench/bench.py#L1202-L1211) · [运行预算](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/goal/clawo/run.sh#L10-L22) · [隔离文档](https://github.com/DAGroup-PKU/ResearchBoost-Agent/blob/6e77b56e55b1a9b72bdecf423f265d884b8d6457/docs/goal-mode.md#L34-L61)。

本地 [AGENTS.md L17–27](https://github.com/lkyprogramer/CodexGame/blob/7d6e9a744e5cd2764f8d4f0555d3b34e7ecce175/AGENTS.md#L17-L27) 已有 AA 0.99–1.01、ABBA、逐位 replay/real2/real3、每成功任务秒数，不是新贡献。建议最小“裁判包装器”而不是新平台；仅在用户另行批准时增加项目代码。

    冻结任务、基线及输入 → 自动 CPU controls（known-good + known-bad）
       → 已批候选 → 复用 selftest/replay/real gates
       → 独立 final + 指纹/结构化 receipt
       → 只给 LLM 新差异、异常和选择；通过仍不能自动上线

字段建议：experiment_id（已有任务号）、baseline_commit、candidate_commit、model_manifest_sha256、judge_sha256、data_manifest_sha256、driver_fingerprint、固定上下文/采样、max_gpu_jobs、wallclock_cap、有限 agent_token_cap、现有 quality_gate、allow_production=false。裁判与输入只读，候选进程仅在隔离 worktree 可写；无可用隔离就停止。禁止外发私有请求日志、token 与凭据。无 GPU 新窗口的 controls 优先：
- 历史 M4b 三路HTTP已达标、但3/359坏工具名被拒，必须FAIL；模拟 HTTP全绿不能绕过任务成功。
- v547 同会话冷/热逐位相同为正例，故意错 salt/history、截断 replay 为负例；已有原始数据缺失则明确使用合成 fixture，不算实际生产证据。
- 伪造 receipt、quick-only、缺失 real gate、改变裁判 hash 或错误量化/模型指纹，全部拒绝完成。
- 阈值调整在新候选前冻结；若事后发现 baseline 合同冲突需审批、记录原规则及重判，不能为了让候选过关修改。
- 只用结构化结果和阈值剔除，失败再短调用 agent；不因预先写了优化计划就持续消费模型额度。最多按已有任务预算执行，不创建无界 loop，不自动部署。

## 8. IRB-03：逐 visit 与边界 oracle（优先未来验证，不重跑既有验收）

上游 test_loop、test_packing、test_reference、test_triton_attention、test_triton_convolution 五个测试文件已经与原 NeMo PR 5192b5a 逐字等同；它们是有用的现成**独立参照**，并非这次 RBA 新增贡献。
[attention pair/非零起点 L331–449](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/tests/unit_tests/models/inkling2/test_triton_attention.py#L331-L449) · [负对照 L470–505](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/tests/unit_tests/models/inkling2/test_triton_attention.py#L470-L505) · [同地址重写 L578–598](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/tests/unit_tests/models/inkling2/test_triton_attention.py#L578-L598) · [packing](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/tests/unit_tests/models/inkling2/test_packing.py#L33-L77) · [loop 消融](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/tests/unit_tests/models/inkling2/test_loop.py#L348-L365)。

触发：下一次变更 multi-session state ownership、循环或 verify/prefix 事务时，只增加未覆盖的组合。已完成的19轮 prefix-check 和换客户端/取消等不要重复。
- CPU独立参考检查各访问的 (physical_layer, pass, logical_slot) 与 bank/route 的模型定义；不减 R3，不跨pass复用 KV、conv 或结果。
- 对 relative distance、sample 边界、非零起点、tile端点（1023/1024/1025），每个可见 pair 一次；sink 只加到 softmax 分母；ShortConv 不能跨段；故意关闭偏置/sink 或 offset+1 必须被 oracle 检出。
- **真正的新边界候选：** 同一物理地址的 prefix/shape/代际数据重写后重用，引擎不得凭地址复用过期状态；已有 restore/verify/partial rollback 和三会话独立身份组合。只有出现新的变化才运行 GPU；保留 precise index/state equality 与真实 float 误差门。上游 BF16 rounding/router weighting 顺序不同，非等价 reference 不要求逐位相同。
- 现有模型数值合同、selftest、固定温度/种子、token parity，保持不变；新 NUMERICAL variant 必须单列质量 eval。

## 9. IRB-04 与 IRB-05：未来新训练条件储备

### IRB-04：训练权重版本与选择性激活复用

触发：已正式批准新的原生 Inkling R3 controller/draft 训练，并且 profile 证明重复打包或 activation/CE 是瓶颈。不能以该文重开 C32 原失败目标。

A=原训练；B=同math、同权重、同布局和 dtype 的版本化 cache。CPU 先测同一物理权重分别经过3轮和多 microbatch 时，码字/scale/梯度是否匹配；缓存键包括 storage identity、物理层、optimizer generation、version、device、dtype、layout/transposed、recipe。更新/重载、adapter 合并、更换 pointer、随机旋转策略变化必须失效；存在 stochastic rounding 时必须明确 RNG 合同。同一 visit 的前向→activation checkpoint 重算可复用不变结果，**不同 visit 不能共享激活或 route**；共享专家梯度要正确聚合，禁止 detach / 跳 backward。

另有大词表训练显存问题：作者 padded V201024，loss有效词表200058；65536行完整 FP32 logits≈49.1GiB，已采用分块 CE；改造释放临时 buffer 再省1.8GiB、head快25%。单卡若未来实测训练 head/teacher 是瓶颈才检查 token/vocab chunk、softcap/loss 融合和 teacher 目标流式存储，保留尾部概率语义、相同梯度/训练目标。28.42M C32 参数 BF16约54MiB，不等于训练总显存，激活和 LM head 可能大得多；先重新量真实峰值。不能把上游 NVFP4 FP4原生 MMA、FSDP 或 EP4 移植到24GB SM89。四卡终态单卡约159.4GiB，训练容量不匹配。

候选仅在同质量与真实 step wall time 有预注册收益（先按实际任务定门）、显存不超、负例通过、跨 pass 梯度正确时推进。验证多步训练曲线后还要看真实完整任务、结束率、模型时间/成功、工具语义、draft接受率和自由生成，不以5步loss或短答案 NLL取代。原 cache off/原训练路径为回退。

### IRB-05：跨 pass 路由统计与数据覆盖

EPLB v1 以24物理层分别合算三pass expert heat；平均负载不均1.359→1.021，通信4.08→2.84s，+48复制本地命中25→63.3%，通信2.22s。人工均匀路由属于不等价诊断。单卡没有跨卡通信和副本命中收益，无需复制专家。源 [calibrate_eplb.py L230–251](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/scripts/calibrate_eplb.py#L230-L251) · [L268–299](https://github.com/AI4AI-for-Anything/Faster-Inkling2-Mini/blob/04ee94ed0bb9ef5c54372dea4660ef488e151643/scripts/calibrate_eplb.py#L268-L299)。

对后续合法的新研究，复用已有 [probe.rs L24–31](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling/probe.rs#L24-L31)、[L464–481](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/inkling/probe.rs#L464-L481) 已有 top8/weight/visit 坐标，不重新建路由跟踪器。按真实 coding/agent 任务域与成功/失败分层统计 physical layer × pass × expert，观察后轮是否独特、覆盖是否不足；不改选路、权重、精度或 KV，不推断每路热度高就该少算其他专家。仅有明确研究问题才利用已许可的诊断记录，保存聚合计数，不外发原始数据。当前优先 Thinkingless 既有工具 ABBA，保留质量停止门。

## 10. 实施顺序、验收、回滚

| 工作 | 资源 | 继续门 | 回滚 |
|---|---|---|---|
| IRB-01 原 trace 解析 | CPU、已有文件 | 真存在 trace，统计 oracle 正确 | 保留原汇总，缺数据不重跑 |
| IRB-02 裁判验证 | CPU，复用历史/合成 | 正例过，负例拒，未跑/篡改不得 PASS | 原 TaskBench |
| IRB-03 新协议 oracle | CPU 先行；已批准 GPU 窗口 | 精确 identity，数值合同/真实 replay 通过 | 原协议候选开关 |
| IRB-04 新训练 | 需独立批准与预算 | 实际瓶颈、同目标梯度、有效 step/质量收益 | cache off、原配置 |
| IRB-05 路由诊断 | 许可已有聚合 | 提出可证伪、非重复的真实问题 | 不改变选路 |

- [ ] 固定版本和当前台账，检查 IR0/1、K18/K20/K23、C32 结案。
- [ ] 分清训练/推理、有效输入/监督 token、microbatch/GA、源码实际 fast path、作者测量与本地实测。
- [ ] 用原始 trace 分别计算 sum/union/span，验证已知合成区间；不重造数据。
- [ ] 冻结 judge/input/model/driver/配置与失败门；保证 known-bad 必拒。
- [ ] 保持现有 AA/ABBA 与真实任务验收，不降级为训练 loss/cosine 或 greedy smoke。
- [ ] 按 physical layer/visit/identity 存状态和梯度，测试同址重写、不跨 session、取消/恢复/拒绝/部分接受。
- [ ] 新 activation 精度或路由 weighting 改动必须单列质量实验；不宣称逐位等价。
- [ ] 先量实际训练 cache 和 peak bytes，验证 invalidation/random/math，限制预算。
- [ ] 只对未覆盖的新候选做测试，保留历史已通过收据。
- [ ] 全程生产只读、无默认网络/凭据暴露；无法隔离停止。
- [ ] 质量和每成功任务 model s/success、TTFT/P95、最长停顿联合判定。
- [ ] 结果不足或重复即关闭，不自动运行新 GPU 或上线。
- [ ] 按现有前三步停止条件，若 Inkling 仍>2×且未更强，仅作研究。

## 11. 最终判断

相比直接照抄 4×B200 的 SFT kernel，最值得目前动手的是 RBA 自带的 CPU 只读分析器，尤其是用原 IR0/IR1 的数据补区间并集以避免重复计重叠；其次为现有任务裁判加独立验收和故意错误的 controls。训练侧的权重版本缓存、per-pass 统计、数值 oracle 都有明确价值，但须适用真实研究问题；它们不是改变 R3、偷减工作量或自动宣布长期质量达到目标的证据。
