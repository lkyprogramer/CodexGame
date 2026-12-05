# 09 · 来源登记

读取日期均为 2026-11-26（S32–S39 为 2026-11-27，S41–S46 为 2026-11-28，S55–S58 为 2026-11-30）。“锁定”是本包使用的版本；升级需要另立任务。

| ID | 来源 | 锁定 | 用途 |
|---|---|---|---|
| S01 | HF `thinkingmachines/Inkling-2-Mini` | `c9d028302cd0f035fdf8e7e91f089a4ce94d2195` | 配置、分词器、DSpark（A3） |
| S02 | HF `thinkingmachines/TML-d24-varloop-research` | `91a57fe2b779bbd12c0f74d1f518cbd5b84e8d0d` | varloop 研究模型（A4） |
| S03 | HF `unsloth/Inkling-2-Mini-GGUF` | `8078d149286eec7193795413b9e0643da6d11fa1` | A1、A2、A6 |
| S04 | HF `ggml-org/Inkling-2-Mini-GGUF` | `0bdc580634ceac4c4d921f452777bf44228de9af` | 未选用（类型不受 Astral 支持），备查 |
| S05 | HF `incoai/Inkling-2-Mini-DFlash2` | `4f9088ea66c21f2b99ed657d1941c306b03e84d2` | A5 |
| S06 | ModelScope 镜像（同名仓库） | 以 HF LFS SHA256 校验，不锁 revision | 4090 下载渠道 |
| S10 | GitHub `syntheticminds-lab/Astral-Inference-Server` | `49a0a2bee3270ad7518cebe7a059496b250180d1` | 自有引擎底座；spec 01/03/06/08、engineering-log、`bench/golden_llamacpp.sh` |
| S11 | GitHub `turbo-tan/tqllm` | `7df840632cd3f108de459e0944b9b6d115532689`；镜像 `ghcr.io/turbo-tan/tqllm:1.7.0` | 可选对照（O1） |
| S12 | GitHub `Indras-Mirror/Xolotl` | `3435d55daaccad3f60377e7b7886835e0c00f87d` | 4090 速度参照 |
| S13 | GitHub `Atlas3DSS/atlas-ingine` | `f0f2740b3e8c8ec0d7245676e22177c1fa44876e` | 4090 速度上界参照 |
| S14 | GitHub `yanghu819/loopbridge` | `cae30a0291d048e33c4c8d7459a441cbbd79c269` | R4、R6 方法参考 |
| S15 | GitHub `prototux/llamacpp-inkling2mini` | `694eb0e30c7204d463f6910c395915a28b940977` | R4 反例 |
| S16 | GitHub `Eriskii/erisinky` | `3890bd523577af0b7d438edddf62ea27b64028ec` | Rust 写法参考 |
| S17 | Strata v0.2.22 与 HF `strata-engine/Inkling-2-Mini-Strata` | `04996a1…`（v2.1 记录） | 可选业务对照（O2） |
| S20 | GitHub `ggml-org/llama.cpp` b12751 | `532d67426bb874f06a8acc6959af81b34206f7f9` | 数值参考 |
| S21 | HF transformers `models/inkling2_loop/modeling_inkling2_loop.py` | `3d2d3b3f7bed13f858da128cd932a2f8d36e1490`（v3.0.7 起；此前记为浮动的 main，读取时 85,906 B） | 语义第二参考；controller 的 tanh 门、per-pass cache 已按此 commit 核实 |
| S22 | llama.cpp PR：已合并 #32217、#32694、#32704、#32799、#32855、#32218、#33053；#33073（DFlash2）于 2026-11-26 合入（`55d4828`，首个包含它的 release 为 b12785，2026-11-28 核实）；未合并（2026-11-26 查询）#33060（head `89478df`）、#33063（`a5e1731`）、#33049（`39e7ac1`）、#33062（`93e5e76`）；#33072 已关闭未合并 | 未合并的按 head commit 记录，采用前另立任务 | 长上下文 bias 语义、4090 融合（K3）、DFlash2 契约、NVFP4 转换的参考 |
| S23 | conda 频道 `nvidia/label/cuda-12.8.1` | label 即版本 | 用户目录 CUDA 编译工具 |
| S24 | rustup / static.rust-lang.org；备用 rsproxy.cn | Rust 1.100.0（由 S10 的 `rust-toolchain.toml` 决定） | 用户目录 Rust |
| S25 | HF transformers PR #51161（last-history KV） | 动态 PR 页，状态以 2026-11-26 查询为准（open） | R4 的 B 臂 |
| S26 | Goodfire, *Interpreting Inkling 2 Mini*（2026-11-20），https://www.goodfire.com/research/interpreting-inkling-2-mini/ | 文章 | T15 / R2 的第一个复现目标 |
| S27 | LoomKV，arXiv:2611.32954v1 | v1 | KV 无损编码参考（[06](06_loop_research.md) §4） |
| S28 | Inkling SRFT KV，arXiv:2611.29092v1；GitHub `aminems/inkling-1m-mlx` | `51e1653dc55aa4153e809d43f76ace45ea7e7769` | 模型特定的有损 KV 量化参考 |
| S29 | GitHub `SqueezeAILab/2DSD` 分支 `feat/inkling-dspark` | `962874f303c3142406ab3eecfae2bb51567815c9` | 完整 coda 读出与 feature 契约参考 |
| S30 | GitHub `lkyprogramer/inkling-4090-engine`（本项目的 Astral fork） | `e484873` 起 | 自有引擎的代码真源 |
| S31 | 用户提交的研究评审，CodexGame 仓库 `docs/Inkling-4090-Lab-v3-Research-Review-2026-11-26.md` | 提交 `1747d69` | v3.0.7 修订的依据；其中外部来源按本表核实 |
| S32 | 方案 10，CodexGame 仓库 `docs/10_molt_loomformer_inkling4090_plan.md`（提案 1.0，基于 fork `18bf3e3`、本包 `9f6d4b0`） | 提交 `f145b79` | v3.0.14 新增 T22–T25、R11–R13 与 T16 / T17 / T21 细化的依据；其中代码结论按 fork 源码核实 |
| S33 | MoLT，arXiv:2611.34923v1（*Mixture-of-Loops Transformer*）；GitHub `hustvl/MoLT` | `1313b83adf05f666726bf009014f5f50ae345b23` | R12、R13 的严格前缀反馈参考 |
| S34 | LoomFormer，arXiv:2611.30634v2（*Rewirable Circuits in Transformers with Loom Attention*）；GitHub `Caiyun-AI/LoomFormer` | `e52e5761d36066ed62e061a044d8314437cb7b11` | R11、R13 的矩阵深度接口参考 |
| S35 | GitHub `ddalcu/mlx-serve` PR #1331（已合并） | head `ad695002aa89fda7ac27b901d7474ddc84299af8`，merge `6ba6d34ea0bc265dc19b5b737fa21138b2a228e1` | 开放 verify、few_tail（K9）、成本阶梯、请求隔离、末行 head 的工程参考（T21、T25） |
| S36 | GitHub `ddalcu/mlx-serve` PR #1330（open draft） | 2026-11-27 查询 head `5e556773ecf6923ada146b44bab534bf05e02ae3`（方案 10 记录时为 `6a22c34`，此后有新提交） | 只作参考，不是 #1331 的超集；采用前另立任务 |
| S37 | 方案 11，CodexGame 仓库 `docs/11_inkling4090_new_optimization_plan_20261127.md`（基于 fork `744e32a`、本包 `19a431a` / v3.0.14） | 提交 `e1941a9` | v3.0.17 新增 T26–T31 的依据。源码结论已按 fork `3f5a49d` 核实；它的外部来源（S01–S16）没有逐条复核，引用时标“方案 11 所述” |
| S38 | HF `ISTA-DASLab/Inkling-2-Mini-GSQ-RCO-GGUF`（GSQ arXiv:2604.18556，RCO arXiv:2605.00649） | revision `f0da1097633dd7c2f5733e4077cff861be122245` | [01](01_model.md) §4.1 的候选资产；ModelScope 镜像缺 dspark 文件 |
| S39 | HF `abenzerps/Inkling-2-Mini-GSQ-RCO-GGUF` | revision `78c95a16e097cb30ff975a0374293188aae0c339` | 同上；`SHA256SUMS.txt` 与 ModelScope 一致 |
| S40 | 方案 12，CodexGame 仓库 `docs/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md`（GPT，基于 fork `aa837c7`、本包 `159edbb` / v3.0.18） | 提交 `ccc951d`；§16 为本包 v3.0.19 的核实与编排补充 | T32–T36、R14 的依据；第 1–15 节的 NEW 接口全部未实现 |
| S41 | 方案 13，CodexGame 仓库 `docs/13_inkling_loop_model_extreme_research_plan_20261128.md`（GPT，基于 fork `7108b78`、本包 `475d4c8`） | 提交 `e3c61f4` | T37–T40 的设计、T41 的部分依据；对本包已有工作的核实发现见 [07](07_tasks.md) 的 v3.0.21 记录 |
| S42 | MTB 方案，CodexGame 仓库 `docs/Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md`（GPT，基于 fork `e83ef7d`、本包 `32ca786`） | 提交 `e3c61f4` | T41、T42、K14、K17 |
| S43 | GitHub `MiaAI-Lab/Inkling-2-Mini-RTX-5090-TensorFold`（RTX 5090 / sm_120 上对 `jschmied/TensorFold` `dc2ca8a` 的 0001–0028 补丁集） | `86f1d69` | T44（0003 的 FP8 KV）、T45（qmmf 契约）、K12、K13、K15；分析见 [tensorfold.md](../research/20261128/tensorfold.md)。sm_120 专有的 0014、0024、0025 在 sm_89 上不可用 |
| S44 | DFlash2：HF `incoai/Inkling-2-Mini-DFlash2`（A5，[01](01_model.md) §4）；`z-lab/dflash` `07ebd93`；论文 arXiv 2602.06036；`tonyd2wild/Inkling-2-Mini-NVFP4-DGX-Spark` `2fe0eb5`（vLLM 补丁与 CPU 参考 `inkling2_dflash2_ref.py`）；llama.cpp #33073（见 S22） | 同左 | T43；分析见 [dflash2.md](../research/20261128/dflash2.md) |
| S45 | `mirage-project/mirage` `ed771bd`（mpk）、`tile-ai/tilelang` `640fdca`、`losingle/basalt` `aa69624` | 同左 | T44 的 INT8 臂、T47、K14–K17；分析见 [kernels.md](../research/20261128/kernels.md) |
| S46 | LoopTitan（arXiv 2611.34821v1，`datamllab/LoopTitan` `a9f526a`）、QDA（arXiv 2611.23388v1，`humanfia/qda` `dc39a02`）、Self-Rewriting（arXiv 2611.21885v2） | 同左 | T37–T40 的先验、T46、R15；分析见 [papers.md](../research/20261128/papers.md) |
| S47 | 仓库 `docs/Inkling_4090_Quantization_Context_Assessment_20261128.md`、`..._Implementation_Plan_20261128.md`（提交 `f8fbadd`）；SRFT（arXiv 2611.29092，`aminems/inkling-1m-mlx` `51e1653`）；LoopKV（arXiv 2611.04137）；ResidualQuant（arXiv 2610.10381，`heejunkim00/ResidualQuant` `f4c3ccc`）；KIVI（2402.02750）；KVQuant（2401.18079）；官方模型卡 `thinkingmachines/Inkling-2-Mini` | 同左 | T44、K18；核实见 [核实报告](../research/20261128b/review.md)、[kv_papers.md](../research/20261128b/kv_papers.md) |
| S48 | 仓库 `docs/Inkling_4090_Gemini_KV_Supplement_20261128.md`（提交 `f8fbadd`） | 同左 | K18（补充 A）；其余补充有条件保留 |
| S49 | 仓库 `docs/Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md`（提交 `f8fbadd`）；官方 `tokenizer_config.json`（`1fb4134`，sha256 `bf09342d…`） | 同左 | T48、T49、T41 追补；核实见 [judge_api_check.md](../research/20261128b/judge_api_check.md) |
| S50 | 仓库 `docs/Inkling_4090_GN_Kernels_Data_Movement_Exploration_Plan_20261128.md`（提交 `8e5db0b`）；`gau-nernst/gn-kernels` `be171b4` | 同左 | K19、K13 的 DM-02、T51；核实见 [核实报告](../research/20261129/review.md) |
| S51 | 仓库 `docs/Inkling_4090_CIRU_Incremental_Exploration_Plan_20261129.md`（提交 `8e5db0b`）；CIRU Unbound `632ca1b`（HF） | 同左 | T50；核实见 [核实报告](../research/20261129/review.md) |
| S52 | 仓库 `docs/Inkling_4090_DCA_Depth_Reuse_Exploration_Plan_20261129.md`（提交 `8e5db0b`） | 同左 | K3 附注（NO_BENEFIT）；核实见 [核实报告](../research/20261129/review.md) |
| S53 | 仓库 `docs/Inkling_4090_Loop_Compressed_Vocabulary_Assessment_20261129.md`（提交 `8e5db0b`）；BytePiece `d09ed7c` | 同左 | R16（DEFERRED）；核实见 [核实报告](../research/20261129/review.md) |
| S54 | 仓库 `docs/Inkling_T35_LPW_Exploration_v1.md`（提交 `8e5db0b`）；arXiv 2611.33468v1；Unsloth `dd63efc`（AGPL-3.0，仅作工具） | 同左 | T52；核实见 [核实报告](../research/20261129/review.md) |
| S55 | 仓库 `docs/Inkling_4090_Final_Research_Plan_20261130.md`（GPT，1585 行）与 `docs/rtx4090_extreme_inference_architecture_plan.md`（Gemini，292 行），提交 `e32bcb1` | 同左 | K20–K23、T54–T58、T52 / R4 增项；核实见 [核实报告](../research/20261130/review.md) |
| S56 | 本轮核实的外部仓库（浅克隆，HEAD 前 10 位）：2DSD `235daccf8e`、atomic-engine `fb69fff021`、basalt（jesdga95）`dc1b6cf34d`、basalt（losingle）`aa69624810`、CompilerKV `5e2c85881e`、cuda-rust `605955c633`、GAAC `a2cbcb5eb2`、ghost-infer `b6cd02e099`、gn-kernels `dd709f643e`、inkling2-cuda-engine `a0de119c24`、InklingEngine `77a8d05340`、last-kernel `74867c26ee`、LeanSonic `fb4dd17bc9`、magnitude `efb5f4e69f`、megakernel-zoo `95e315c808`、mlx-serve `47dbf8ca36`、nvdriver `ca94124c0f`、rsi-loopers `765453d138`、SplitZip `f6960f1487`、squid5090 `124afb8511`、Strata `8db8753d55`、TandemEngine `afa079e803`、TensorFold `b6bbe11e65`、tilert `0ea19371f1` | 同左 | 各仓库的阅读范围与限制见 [核实报告](../research/20261130/review.md) §1；AGPL 等许可证只作机制参考，不复制代码 |
| S57 | 本轮核实的论文：2611.33111、2610.19792、2611.00495、2611.32954、2610.33719、2610.38210、2605.01708、2602.08686、2611.34147、2611.28702、2611.07535、2611.30581、2611.33080、2610.02185、2605.23872、2611.34821、2611.34276、2611.30634、2611.34923、2611.21885、2611.34703、2408.07978（仅定理式） | 见报告 | 哪些读完、哪些只读命中段落或未读（2611.32572、2310.07240、2504.19874）见 [核实报告](../research/20261130/review.md) §1 |
| S58 | [RoCoKV 原文](https://arxiv.org/html/2611.25433v1)，§2.2–2.4、图 4、表 1–2 与附录 C | arXiv:2611.25433v1。作者在 §3.1 注 1 说明计划在论文接收后公开源码，本次依据为论文 | [T61](../STRATEGY.md#rocokv) 的预算与排序对照、A40 性能及质量基线。跨遍复用为本项目扩展 |
| S59 | 仓库三份文档（提交 `81dd605`）：`Inkling_4090_Engine_Optimization_Assessment_20261201.md`、`..._GR8_Independent_Optimization_Plan_20261130.md`、`..._KV_Independent_Exploration_Plan_20261130.md` | 见 [核实](../research/20261201/review.md) | T62、T60 的 KVX-00 / pi-adapted、GR8 / KV 处置表 |
| S62 | v3.0.48 补读：2605.07721、2607.15456、2610.02383、2609.29812、2610.10381（正文与附录）；gr8 `8a6c3df7`、cql-handoff、antidoom、Loop-SGLang、vllm-rlt 源码（部分） | 同左 | T62、R4 / T61 的先验；见 [核实](../research/20261201/review.md) §8 |
| S63 | 仓库 `docs/Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md`。早版 `8ec53d5`、`f3c122d`，本轮评审基线 `6e48c60d`。 | v3.0.52 对照 `cbfeb12f` 的 KV 与投机路径、T62 CPU 枚举和 29 只读权限。早版的 T37/T59 状态以 07 的运行记录为准。 | [T63](07_tasks.md#t63-foundation) 为已排期的零 GPU 首个交付，CLI 和框架待实施。GPU 实验按 T53/T52、T60 等既有窗口。 v3.0.54 的裁决与核对见 [platform_eval](../research/20261201/platform_eval.md)：T63 拆成 T63-A（清单 / 回执 / 归档 / 离线复算）与延后的 T63-B，T62 记 NO_BENEFIT，ncu 仍 BLOCKED。 |
| S60 | 论文：2611.19446、2611.34147、2610.28577、2609.37725、2602.22603、2611.37942、2611.32954、2602.08686、2611.35534（图与参考文献未读） | 正文版本见 [核实](../research/20261201/review.md) §1 | 不采用 / DEFERRED 的依据，与 R4、T61 的先验 |
| S61 | pi-adapted：`harness-hub/Inkling-2-Mini-pi-adapted` `14b5b5a` 与 GGUF `610e917`；`metazero/...-pi-adapted-GGUF` `22aa54b` | 卡片已读，权重未下载未加载 | T60 行为候选 |
| S64 | 论文 arXiv 2611.33919v1（DiCALM，全文 HTML）；社区 checkpoint `summerAIO/Diffusion-Inkling-2-mini` `a9a1e96`（README、NOTICE、config、权重索引、`run_diffusion.py`、`block_diffusion.py`） | 全文已读；checkpoint 只读源码与配置，权重未下载 | 块扩散 DEFERRED，代价模型与重开条件见 [核实](../research/20261202/review.md) §3.5 |
| S65 | 论文 arXiv 2611.30027v2（Hopper 4-bit KV，全文）；`thomaszhang2661/kv4-hopper` `37d7174`（README、作者 CSV、`store_fp4.cu`、`decode_fp4*.cu`） | 全文与源码已读 | KV4 保持 DEFERRED；FP8 MMA 与写时重排并入 K18 张量核版与 K22-A 第 2 步（[核实](../research/20261202/review.md) §3.1、§3.3、§3.4） |
| S66 | `pegainfer-project/kern` `c037bb1`、`kern-rsi-demo` `1700a53`、`kern-inkling-2mini` `959c4ca`（README、优化历史 18 项、precision / workload / score）；CUDA-Oxide proofs preview `32b93c1`；Proofline `d464f10` | 列出的文件已读 | K22-A、K23、K18、KVX-03a、T63-B 的参照（[核实](../research/20261202/review.md) §3） |
| S67 | [SealKV](https://arxiv.org/abs/2612.02036v1)，arXiv 2612.02036v1 | 正文、附录、LaTeX 表格和 [CPU 回执](../research/corpus/snapshots/20261202_sealkv/manifest.json) | [独立探索方案](../research/20261202/sealkv.md)。T44/T46 的等预算 K-only 对照，KVX-03/T45 的逐行精度边界。KV4 保持 DEFERRED。 |
| S68 | TALA `78c96fc`、FPSA 2026 论文及 2025 前身实现 `31101d2`、OasisKV v2 与 BasinKV `19685d0`、Yasakani v0.5.0 `2de82f8`、Looped Qwen `3a33fb4` | [版本、原件 SHA 和复算回执](../research/corpus/snapshots/20261203_new2/manifest.json) | [单卡后续探索方案](../research/20261203/kv-and-loop-followup.md)。RotG4 并入 T44/T46 等字节对照，稀疏选择、跨遍历史和影子读出分别归 T61、R4 和 T58。 |
| S69 | SageAttention（arXiv 2410.02367 v9）、SageAttention2（2411.10958 v7）、SageAttention2++（2505.21136 v3）、INT-FlashAttention（2409.16997 v2）、FlashAttention-3（2407.08608 v2）§3.3 / §4.3；`thu-ml/SageAttention` `cd00653`（`csrc/mma.cuh`、`csrc/qattn/attn_utils.cuh`、`qk_int_sv_f8_cuda_sm89.cuh`、`sageattention/core.py`、`quant.py`）；PTX ISA 9.5 mma | 全文与源码已读（子代理精读，仓库引用按 commit 抽查） | K22-A 第 2 步拆为 2a（INT8 QKᵀ）、2b（FP8 PV），不做 FP8 QKᵀ；先等 K22-N4（[核实](../research/20261203/attn-lowprec.md)） |
| S70 | [GPT 循环联合优化方案](https://github.com/lkyprogramer/CodexGame/blob/2aefdf52b34ddfaddf7cae12d2981a0623b4c41b/docs/Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md) `2aefdf5`；BeNice（arXiv 2610.31633 v1，作者仓库 `sandyresearch/parcae` `4b86c2a`）；Fixed Points（2610.06833 v1，`ifm-ai/xllm-loop` `755c7b3`）；vLLM PR #69028 head `eb7981b`（`inkling2/nvidia/attention.py`、`ops/sconv.py`、`configs.py`、`tests/models/inkling2/test_model.py`）；Huginn（2502.05171 v2）§6 | 方案全文已读；论文全文与源码由子代理精读，关键引文和行号已抽查 | 跨遍共享 KV 只省容量，R4 留作容量线；降深 prefill 立为 R17；T58 提前（[核实](../research/20261204/loopjoint.md)） |
| S71 | TandemLLM/TandemEngine tag v0.20.0 `fce433f5`（AGPL-3.0）：release notes、`docs/qwen4-35b-a3b.md`、`models/qwen4-35b-a3b/measurements/`、`ops/profiles/*qwen4*`、`ops/prices/qwen4-35b-a3b/`、`engine/models/qwen4_moe/`（`describe.py`、`names.py`、`kernels.py`、`ple.py`、`mtp_head.py`、`dflash2_head.py`、`spec.py`、`csrc/kernels/qwen4_sm121.cu`）、`tests/test_qwen4_moe.py`、`engine/drafters/dflash2.py` | 文档和测量文件已读；源码由子代理逐项对照我们 fork `67b537b4`，关键行号已抽查 | Qwen4 评估 §2.4、§2.5：P1 范围、Q4-10 的边界测试和性能候选、Q4-11 的参照。只参考机制，不复制代码 |
| S72 | sgl-project/SpecForge `9d585d67` 的 DFlash2 代码（`specforge/modeling/draft/`、`algorithms/objectives/inputs.py`、`config/draft/architecture/`）；sgl-project/sglang PR #55182 head `b69214f3`（`models/qwen4_exp.py`、`models/qwen3_vl.py`、`layers/hyperconnection.py`、`models/dflash.py`、`speculative/dflash_worker_v2.py`）、`c19e9c7d` 的 DFlash 代码；main `5c750e67` 的 `docs/cookbook/autoregressive/Qwen/Qwen4-35B-A3B.mdx` | 子代理读源码并对照我们的 Inkling DFlash2；tap 采样、卷积和 cookbook 的关键行已抽查 | Qwen4 评估 §2.4、§2.6：Q4-11 的草稿语义、移植清单和参照数字 |

v2.x 中的其他来源（Atomic、Ghost、Magnitude、CUDA Rust 等）只作方法参考（[03](03_engine_landscape.md)），不再锁定，仍保存在 `docs/atomic-inkling-4090-plan-v2.0/docs/02_evidence_register.md`。
