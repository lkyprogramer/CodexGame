# Inkling-2-Mini 自有引擎实验室（2026-11-26 — 2026-12-12）

Inkling-2-Mini 在单张 4090 上的自有引擎（Astral fork）研究：实验室 v3 的研究评审、各专题探索方案和外部方案核实。执行记录在 [ledger](../../ledger/)（本阶段对应台账 v3.0.169 之前的部分）；v3.0.169 起主线转向 Qwen4。`atomic-inkling-4090-plan-v2.0/` 是更早的 Atomic 路线执行包，2026-11-26 决定放弃。

| 日期 | 文档 | 内容 |
|---|---|---|
| 2026-12-24 | [Colab_A100_Loop_Exploration_20261224/](Colab_A100_Loop_Exploration_20261224/) | Colab A100-40GB 五大方向循环探索完整汇报、基础 metrics、复现脚本与 AI 接手方案（方向 1/2/5 完结、方向 3 5/7 臂 + Gate 0、方向 4 停线审计） |
| 2026-12-21 | [Inkling_4090_Native_Loop_Model_and_Engine_Deep_Research_20261221.md](Inkling_4090_Native_Loop_Model_and_Engine_Deep_Research_20261221.md) | Inkling 原生循环推理模型与 4090 引擎深度调研及演进方案（含 `Inkling-2-Mini-Base` 与语料库交叉核查） |
| 2026-12-20 | [../qwen4/Qwen4_Inkling_4090_Raschka_Review_20261220/](../qwen4/Qwen4_Inkling_4090_Raschka_Review_20261220/) | Raschka 综述对照：Inkling / Qwen4 / Loop 推理引擎深度复盘与演进反馈 （2 个文件） |
| 2026-12-12 | [Inkling_2_Mini_Base_Exploration_20261212/](Inkling_2_Mini_Base_Exploration_20261212/) | Inkling 2 Mini Base 后续探索方案 （4 个文件） |
| 2026-12-04 | [Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md](Inkling_4090_Loop_Joint_Optimization_Exploration_Plan_20261204.md) | Inkling-4090 循环模型联合优化体系 |
| 2026-12-02 | [Inkling_4090_State_Kernel_and_Diffusion_Followup_20261202.md](Inkling_4090_State_Kernel_and_Diffusion_Followup_20261202.md) | 单张 RTX 4090 上的状态提交、4-bit KV 与块扩散探索方案 |
| 2026-12-01 | [Inkling_4090_Source_Research_Supplement_20261201.md](Inkling_4090_Source_Research_Supplement_20261201.md) | Inkling 2 Mini 在单张 RTX 4090 上的后续实验补充 |
| 2026-12-01 | [Inkling_4090_Engine_Optimization_Assessment_20261201.md](Inkling_4090_Engine_Optimization_Assessment_20261201.md) | 单张 RTX 4090 上的 Inkling 循环推理引擎评估 |
| 2026-12-01 | [Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md](Inkling_4090_Automated_Research_Platform_Architecture_Plan_20261201.md) | Inkling 4090 自动化优化研究平台设计（单人维护与 AI 接入） |
| 2026-11-30 | [rtx4090_extreme_inference_architecture_plan.md](rtx4090_extreme_inference_architecture_plan.md) | RTX 4090 单卡极致推理架构评估与多分支探索优化方案 |
| 2026-11-30 | [Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md](Inkling_4090_Task_Quality_and_Reliability_Supplement_20261130.md) | Inkling × RTX 4090：死循环、任务质量与端到端效率补充研究方案 |
| 2026-11-30 | [Inkling_4090_KV_Independent_Exploration_Plan_20261130.md](Inkling_4090_KV_Independent_Exploration_Plan_20261130.md) | Inkling 4090：KV 独立探索与改造优化方案 |
| 2026-11-30 | [Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md](Inkling_4090_GR8_Independent_Optimization_Plan_20261130.md) | Inkling 4090 × gr8：独立融合研究与后续优化方案 |
| 2026-11-30 | [Inkling_4090_Final_Research_Plan_20261130.md](Inkling_4090_Final_Research_Plan_20261130.md) | Inkling × RTX 4090：后续探索与优化最终方案（融合核验版） |
| 2026-11-29 | [Inkling_T35_LPW_Exploration_v1.md](Inkling_T35_LPW_Exploration_v1.md) | Inkling 循环偏好写回探索方案 |
| 2026-11-29 | [Inkling_4090_Loop_Compressed_Vocabulary_Assessment_20261129.md](Inkling_4090_Loop_Compressed_Vocabulary_Assessment_20261129.md) | Inkling 4090 循环模型专用压缩词表调研评估报告 |
| 2026-11-29 | [Inkling_4090_DCA_Depth_Reuse_Exploration_Plan_20261129.md](Inkling_4090_DCA_Depth_Reuse_Exploration_Plan_20261129.md) | Inkling 4090 DCA 深度残差复用探索与实施方案 |
| 2026-11-29 | [Inkling_4090_CIRU_Incremental_Exploration_Plan_20261129.md](Inkling_4090_CIRU_Incremental_Exploration_Plan_20261129.md) | Inkling 4090：CIRU 调研与后续探索实施方案 |
| 2026-11-28 | [Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md](Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md) | Inkling 4090：Unsloth 深入核查与独立补充 |
| 2026-11-28 | [Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md](Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md) | Inkling 4090：KV 量化、新权重支持与长上下文实施方案 |
| 2026-11-28 | [Inkling_4090_Quantization_Context_Assessment_20261128.md](Inkling_4090_Quantization_Context_Assessment_20261128.md) | Inkling 4090：权重量化、KV Cache 量化与长上下文扩展评估 |
| 2026-11-28 | [Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md](Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md) | Inkling 4090：Mirage、TileLang 与 Basalt 后续探索及验证方案 |
| 2026-11-28 | [Inkling_4090_Gemini_KV_Supplement_20261128.md](Inkling_4090_Gemini_KV_Supplement_20261128.md) | Inkling 4090：Gemini 量化方案核实与增量补充 |
| 2026-11-28 | [Inkling_4090_GN_Kernels_Data_Movement_Exploration_Plan_20261128.md](Inkling_4090_GN_Kernels_Data_Movement_Exploration_Plan_20261128.md) | Inkling 4090 基于 gn-kernels 的数据搬运后续探索方案 |
| 2026-11-28 | [13_inkling_loop_model_extreme_research_plan_20261128.md](13_inkling_loop_model_extreme_research_plan_20261128.md) | Inkling 循环模型底层探索与改造方案 13 |
| 2026-11-27 | [Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md](Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md) | Inkling 4090：因果自适应循环探索与验证方案 |
| 2026-11-27 | [11_inkling4090_new_optimization_plan_20261127.md](11_inkling4090_new_optimization_plan_20261127.md) | Inkling 4090 新一轮底层改造优化方案 |
| 2026-11-27 | [10_molt_loomformer_inkling4090_plan.md](10_molt_loomformer_inkling4090_plan.md) | Inkling 4090 自有引擎底层定制方案 |
| 2026-11-26 | [atomic-inkling-4090-plan-v2.0/](atomic-inkling-4090-plan-v2.0/) | Atomic Engine × Inkling × RTX 4090 完整工程执行包 （96 个文件） |
| 2026-11-26 | [Inkling-4090-Lab-v3-Research-Review-2026-11-26.md](Inkling-4090-Lab-v3-Research-Review-2026-11-26.md) | Inkling 4090 Lab v3 深度评估与研究路线 |

日期取自文件名，文件名没有日期时取入库日期。
