# Qwen4-35B-A3B（2026-12-04 — 至今）

Qwen4-35B-A3B 接入 Astral fork 引擎（[lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine)）、上线和极限优化的各轮方案、外部材料评估与审计。逐项执行记录、门控回执和上线记录在台账：[CHANGELOG](../../ledger/CHANGELOG.md)、[执行台账](../../ledger/docs/07_tasks.md)、[实验回执](../../ledger/tools/q4/results/)。

当前主线是 [先到硬件极限，再做 Loop](Qwen4_4090_Limit_First_Plan_20261213.md)，每个版本的结论都追加在里面。部署说明见 [Qwen4-35B-A3B-Deployment-Guide.md](Qwen4-35B-A3B-Deployment-Guide.md)（v3.0.416 时的配置，之后的变化见 CHANGELOG）。

| 日期 | 文档 | 内容 |
|---|---|---|
| 2026-12-29 | [Qwen4_4090_解码与引擎后续方案_20261229.md](Qwen4_4090_解码与引擎后续方案_20261229.md) | 当前执行方案：草稿接受率、小内核累加、代码治理的顺序、门槛和停止条件，以及 KV 与多会话的重开条件 |
| 2026-12-25 | [Qwen4_4090_任务级测试体系方案_20261225.md](Qwen4_4090_任务级测试体系方案_20261225.md) | 用“解决一个任务的期望耗时”衡量改动：指标、55 道题的题集、固定轨迹回放加真实任务两步测法 |
| 2026-12-24 | [../inkling/Colab_A100_Loop_Exploration_20261224/](../inkling/Colab_A100_Loop_Exploration_20261224/) | Colab A100-40GB 跨模型循环探索归档（含方向 3 Qwen3.5 混合短核心与方向 4 Qwen4-35B-A3B QLoRA 停线审计） |
| 2026-12-22 | [Qwen4_4090_多会话并发与统一KV调度方案_20261222.md](Qwen4_4090_多会话并发与统一KV调度方案_20261222.md) | Qwen4 × RTX 4090：多会话同时 decode 与统一 KV 调度，分步方案和通过条件 |
| 2026-12-20 | [Qwen4_Inkling_4090_Raschka_Review_20261220/](Qwen4_Inkling_4090_Raschka_Review_20261220/) | Raschka 综述对照：Inkling / Qwen4 / Loop 推理引擎深度复盘与演进反馈 （2 个文件） |
| 2026-12-18 | [Qwen4_4090_极限差距复核与诊断方案_20261218.md](Qwen4_4090_极限差距复核与诊断方案_20261218.md) | Qwen4 × RTX 4090：离硬件极限还差多少，下一步怎么查 |
| 2026-12-18 | [Astral_Qwen4_4090_多会话并发调研_20261218.md](Astral_Qwen4_4090_多会话并发调研_20261218.md) | 单张 RTX 4090：Qwen4 多会话并发与吞吐平衡点 |
| 2026-12-17 | [Qwen4_多会话KV分层与调度方案_20261217.md](Qwen4_多会话KV分层与调度方案_20261217.md) | Qwen4 多会话：KV 分层停放与调度方案（2026-12-17） |
| 2026-12-16 | [Q阶段Loop外部调研与验证方案_20261216.md](Q阶段Loop外部调研与验证方案_20261216.md) | 循环推理引擎：Q 阶段外部调研与最小验证方案 |
| 2026-12-16 | [Qwen4_Responses_API_与Codex_App接入评估_20261216.md](Qwen4_Responses_API_与Codex_App接入评估_20261216.md) | Qwen4 / RTX 4090：Responses API 与 Codex App 接入评估 |
| 2026-12-16 | [Qwen4_4090_极限性能复核与下一步_20261216.md](Qwen4_4090_极限性能复核与下一步_20261216.md) | Qwen4 × RTX 4090：剩余性能空间与下一轮验证 |
| 2026-12-16 | [Nefon_与自研Qwen4_瓶颈对照_20261216.md](Nefon_与自研Qwen4_瓶颈对照_20261216.md) | Nefon v0.4.13 × Astral Qwen4：面向现有问题的对照 |
| 2026-12-15 | [Qwen4_4090_Loopy_Executable_Exploration_Plan_20261215.md](Qwen4_4090_Loopy_Executable_Exploration_Plan_20261215.md) | Qwen4 / RTX 4090 × Loopy 后续探索实施方案 |
| 2026-12-14 | [Qwen4_4090_SoloSpec_Implementation_Plan_20261214.md](Qwen4_4090_SoloSpec_Implementation_Plan_20261214.md) | Qwen4 / RTX 4090：基于当前源码的后续探索与改造执行方案 |
| 2026-12-14 | [Qwen4_4090_HexCore_State_Cache_Optimization_Plan_20261214.md](Qwen4_4090_HexCore_State_Cache_Optimization_Plan_20261214.md) | Qwen4 / RTX 4090：状态缓存、Park 与 HexCore 借鉴后续探索改造方案 |
| 2026-12-14 | [Qwen4_4090_Followup_Architecture_Optimization_20261214.md](Qwen4_4090_Followup_Architecture_Optimization_20261214.md) | Qwen4 / RTX 4090：后续底层架构与优化探索执行方案 |
| 2026-12-13 | [Qwen4_4090_Post_Iteration_20261213/](Qwen4_4090_Post_Iteration_20261213/) | Qwen4 上线后，单卡 4090 还有什么值得做 （5 个文件） |
| 2026-12-13 | [Qwen4_4090_Limit_First_Plan_20261213.md](Qwen4_4090_Limit_First_Plan_20261213.md) | Qwen4 · 4090：先到硬件极限，再做 Loop |
| 2026-12-13 | [Qwen4-4090-Next-Phase-Decision-20261213.md](Qwen4-4090-Next-Phase-Decision-20261213.md) | 单张 RTX 4090：Qwen4 收口后，下一阶段做什么 |
| 2026-12-13 | [Qwen4-4090-LSA-KVQuant-Betelgeuse-Exploration-20261213.md](Qwen4-4090-LSA-KVQuant-Betelgeuse-Exploration-20261213.md) | Qwen4 / RTX 4090：LSA、kvquant、Betelgeuse 的独立探索方案 |
| 2026-12-13 | [Qwen4-35B-A3B-Deployment-Guide.md](Qwen4-35B-A3B-Deployment-Guide.md) | openclaw/Qwen4-35B-A3B 部署与使用文档 |
| 2026-12-12 | [Qwen4_4090_Audit_20261212/](Qwen4_4090_Audit_20261212/) | 单 RTX 4090 上的 Qwen4 推理引擎审核与实验决策 （10 个文件） |
| 2026-12-11 | [Qwen4_4090_arXiv_Research_Synthesis_20261211.md](Qwen4_4090_arXiv_Research_Synthesis_20261211.md) | Qwen4 循环推理引擎：15 篇 arXiv 论文的工程取舍与验证路线 |
| 2026-12-11 | [Qwen4_4090_SM89_QSA_KV_Engineering_Plan_20261211.md](Qwen4_4090_SM89_QSA_KV_Engineering_Plan_20261211.md) | Qwen4 单卡稀疏注意力与低位 KV 缓存工程接入方案 |
| 2026-12-09 | [Qwen4_LoopedQwen4_4090_Yasakani_Perence_FlashRT_Integrated_Exploration_Plan_20261209.md](Qwen4_LoopedQwen4_4090_Yasakani_Perence_FlashRT_Integrated_Exploration_Plan_20261209.md) | Qwen4 / Looped-Qwen4 × RTX 4090 三引擎技术融合后续探索方案 |
| 2026-12-08 | [Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md](Qwen4_4090_Quantization_Migration_Exploration_Plan_20261208.md) | Qwen4 / RTX 4090 权重切换、qwen4_fast 机制融合与后续探索完整方案 |
| 2026-12-08 | [Qwen4_4090_NInfer_Execution_Plan_20261208.md](Qwen4_4090_NInfer_Execution_Plan_20261208.md) | Qwen4 / RTX 4090 后续探索执行方案 |
| 2026-12-08 | [Qwen4_4090_Hybrid_Exploration_Plan_20261208.md](Qwen4_4090_Hybrid_Exploration_Plan_20261208.md) | Qwen4 / RTX 4090 Hybrid 独立探索改造方案 |
| 2026-12-07 | [Seppia_vs_Inkling4090_Qwen4_200K_Independent_Exploration_Plan_20261207.md](Seppia_vs_Inkling4090_Qwen4_200K_Independent_Exploration_Plan_20261207.md) | Seppia × 自有 RTX 4090 推理引擎：Qwen4 200K 后续独立探索与优化方案 |
| 2026-12-07 | [Qwen4_LoopedQwen4_Inference_Routing_Foundation_Plan_20261207.md](Qwen4_LoopedQwen4_Inference_Routing_Foundation_Plan_20261207.md) | Qwen4 → Looped-Qwen4：Inference Routing × Dynamo × decodrs × Quasar × Infernix 底层架构与运行时后续优化方案 |
| 2026-12-06 | [qwen4-35B-A3B-recipe.md](qwen4-35B-A3B-recipe.md) | qwen4-35B-A3B（DGX Spark 上的 vLLM 优化项目）借鉴分析 |
| 2026-12-06 | [Qwen4_LoopQwen4_SM89_GPU_Native_ISA_Exploration_Plan_20261206.md](Qwen4_LoopQwen4_SM89_GPU_Native_ISA_Exploration_Plan_20261206.md) | Qwen4／Looped-Qwen4：RTX 4090 原生指令、内核与验证基础探索方案 |
| 2026-12-06 | [Perence_LoopedWSP_Qwen4_4090_Exploration_Plan_20261206.md](Perence_LoopedWSP_Qwen4_4090_Exploration_Plan_20261206.md) | Perence × LoopedWSP：RTX 4090 Qwen4 / Looped-Qwen4 后续探索计划 |
| 2026-12-05 | [Qwen4_LoopQwen4_4090_Foundation_and_Evolution_Plan_20261205.md](Qwen4_LoopQwen4_4090_Foundation_and_Evolution_Plan_20261205.md) | Qwen4 → 自有 Loop Qwen4：4090 推理引擎基础架构与融合优化探索计划 |
| 2026-12-04 | [Qwen4_4090_Integration_Foundation_Plan_20261204.md](Qwen4_4090_Integration_Foundation_Plan_20261204.md) | Qwen4-35B-A3B 在现有 Rust/CUDA 引擎上的集成与基础建设计划 |

日期取自文件名，文件名没有日期时取入库日期。
