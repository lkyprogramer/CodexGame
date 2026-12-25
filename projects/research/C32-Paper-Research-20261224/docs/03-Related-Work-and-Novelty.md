# 创新性查重与投稿定位

检索截止 2026-12-24；一手来源包括 arXiv 预印本、正式论文、作者项目/模型卡。未做穷尽检索；无直接检索命中不等于证明全球首创。相关工作的目标、训练模型、监督、参数位置与评测差异必须在正式文献表逐项复核。

| 先行 | 已经做到的事 | C32 需要区别之处 |
|---|---|---|
| [Inkling 原始架构，TML](https://thinkingmachines.ai/news/inkling-2-mini/) 与 [Base](https://thinkingmachines.ai/news/inkling-2-mini-base/) (2026) | 原生共享核心、跨遍消息、MessageGate；Base 与后训练 Mini 同谱系 | 不能认领 gate 或 recurrence 架构；研究固定 R3 机器实际 R2 的事后修复 |
| [Goodfire: Interpreting Inkling 2 Mini](https://www.goodfire.com/research/interpreting-inkling-2-mini) (2026) | 已分解原生跨遍消息和层间协作，coda lens | 不声称首次发现消息通路；把已有接口作为受控训练和干预对象 |
| [LoopOPD: Recurrent Self-Improvement](https://arxiv.org/abs/2610.10623) Yi Wang et al. (2026) | 冻结或动态刷新深 terminal 教师，在学生自生成轨迹上监督浅循环 | 深教浅和自监督非首创；现 C32 单 fixed prefix，不是 OPD；比较同深度 soft |
| [Learning from Recurrence](https://arxiv.org/abs/2611.33468) Hui Chen, Joshua Elsdon, Can Goksen (2026) | retrofit OLMo2，通过一遍训练共享 core 写回深遍偏好 | LPW07 是相近复现/扩展；C32 原生固定模型真降执行深度，只更新已有通信接口 |
| [Dory2.0](https://research.nvidia.com/labs/nemotron/dory2.0/) Faisal Ladhak et al. (2026) | 原生弹性深度、深→浅蒸馏、每成功任务成本、末遍 KV、自推测 | 不称首个原生循环蒸馏；Dory2 训练预算条件化，C32 对已发布固定3遍事后小范围修复 |
| [FLUENT](https://arxiv.org/abs/2611.33722) Minseok Seo et al. (2026) | 早期预测蒸馏/最终预测锚定及 exit gate | C32 的 MessageGate 不是 exit gate，且 R3 保护需要独立 NI |
| [LoopDistill v2](https://arxiv.org/abs/2612.12385v2) Yucheng Zhang et al. (2026) | 深度适配轨迹，处理多深度梯度干扰 | 需多 token 任务和真实能力对比；不能夸单 token teacher KL |
| [lookevink Inkling retrofits](https://huggingface.co/lookevink/inkling2-loop-retrofits) (2026, 技术卡) | 冻结原先不循环的主干、门控、P1原样、scalar gate/同参 LoRA/消息 shuffle | 向普通模型加 loop vs 原生固定3遍压浅；R1原样属结构而非首次 |
| [Inkling-2-Mini-Plato model card](https://huggingface.co/smoothovalrock/Inkling-2-Mini-Plato-GGUF) / [代码](https://github.com/Clifford-Swartz/platos-key) | 原生 Mini 的216 attention/controller 矩阵 LoRA 含48 down_proj；3遍表征、外教/自回放、代码工具 | 不能说首次调整原生 Inkling controller；C32 controller-only、真实R2、自身R3 teacher、Base Δ搬运而不在Mini再训 |
| [Adapters](https://proceedings.mlr.press/v97/houlsby19a.html) Houlsby et al. ICML 2019 / [LoRA](https://arxiv.org/abs/2106.09685) Hu et al. ICLR2022 | 冻结主干小参数训练成熟 | C32 完整尺寸矩阵，不是低秩；要等参普通 adapter 同遍启用 |
| [Task Arithmetic](https://arxiv.org/abs/2212.04089) Ilharco et al. ICLR2023 / [Trans-LoRA](https://arxiv.org/abs/2405.17258) / [LoRA-X](https://arxiv.org/abs/2501.16559) | 任务向量加减、跨基础模型适配迁移 | 加向量非首创；具体控制器位置、同源后训练漂移与真实 R2 修复需强反证 |
| [Do Loops Count as Reasoning Steps?](https://arxiv.org/abs/2612.25599) Siqi Zhu et al. (2026) | extra loop 多为预测精炼，状态可振荡，计算匹配下 CoT 有优势 | 不由 NLL 或 hidden cosine 推断真正逐步 latent reasoning |
| [LayerSkip](https://aclanthology.org/2024.acl-long.681/) Elhoushi et al. ACL2024 / [2DSD](https://arxiv.org/abs/2612.35772) Kim et al. (2026) | 浅层/浅遍作为草稿，深目标验证；2DSD token×depth | C32 把 R2 当新 target，是有损模型变化；完整质量与速度对比必须用强 R3 草稿 |
| [LoopDuet](https://arxiv.org/abs/2611.07211) / [LoopQuant](https://arxiv.org/abs/2610.16368) Zhao et al. (2026) | 按 prefill/decode 深度分配与跨遍误差精度；先行早误差传播 | 系统/量化第二方向，不能混进 C32 来宣称新颖 |
| [DraftPort](https://arxiv.org/abs/2612.39087) | 用新目标轨迹对应原特征拟合草稿映射 | R2 的 DFlash2 对齐是独立下一阶段，不是 C32 的核心贡献 |

## 最强可反驳主张
在同谱系、已原生固定 R3 训练的 MoE 模型中，不改 trunk，仅对既有跨遍 controller 施加深度监督的可迁移 additive delta，使真实 R2 在独立任务上胜过同样预算的同深度 soft、普通 adapter、校准对照。它是候选贡献，不是已成立的机制；需证明跨模型不是把窄答案分布偏置搬过去。对结构必要性/普适性要有额外因果与另一架构。

## 必须回答的替代解释
1. 概率锐化/数字先验（同深度 truncated soft，tail/full，温度，固定 output bias，反事实对）。2. 可训练参数规模（匹配参数、mask、更新时钟、调参次数；随机等范数、同类型置换；独立 gate/query）。3. 同一训练模板或 checkpoint 耦合（新族、全部3donor、不调目标、反向，合适时第二同源后代/不同架构但不能声称 ABI 任意兼容）。4. 真正深度与成本（native R3 最佳草稿/质量，计失败时间，分离 token 数与硬件时间）。
