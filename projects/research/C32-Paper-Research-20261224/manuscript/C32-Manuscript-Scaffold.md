# Retuning Cross-Pass Communication for Two-Pass Inference in a Frozen Looped Language Model

**Working manuscript — NOT submission-ready.** C32 is an internal experiment identifier. Historical pilot, retrospective analyses, and prospective hypotheses are separately labeled. Author list, affiliations and venue are intentionally unset.

## Abstract
**Question.** In an already recurrent language model trained for three passes, how much of the loss incurred by running two passes can be recovered by adapting only its existing cross-pass communication interface? **Method.** Freeze Inkling-2-Mini-Base and train additive full-matrix updates to 144 MessageGate matrices and a cross-pass query (28.42M parameters). A three-pass teacher supervises one answer position in a short executable assertion using a truncated soft distribution. **Observed pilot.** On 64 one-token assertions from 32 paired worlds, native R2/R3 yield ground-truth NLL 3.2050/2.2001 nats. Three independently initialized adapters (two training budgets) yield 2.2045/2.2529/2.2815, recovering 91.9–99.6% of this **NLL gap**, not accuracy or latency. Adding the principal Base delta to the related Mini checkpoint without recipient retraining reduces NLL by 1.0245 nats [−1.3180, −0.7685]. Hard supervision scores more correct tokens descriptively; soft objective does not maximize exact correctness. **Not established.** Improvement in multi-token behavior, an advantage over same-depth soft distillation, general cross-checkpoint transfer, and real hardware savings remain open. A predeclared functional and budget-matched evaluation will determine whether these gains transcend narrow-format calibration.

## 1 Introduction
Depth recurrence separates parameters from executed depth, but fewer passes change target computation and distribution, not merely runtime. We ask whether **the existing recurrent communication interface is a sufficient adaptation locus** for a released fixed-depth model and whether its learned delta continues to help a related post-trained checkpoint. This is not the first deep-to-shallow distillation, an invention of recurrence or its native gates, or proof that a pass constitutes one reasoning step. The paper's candidate contribution is the intersection of native fixed-depth release, frozen recurrent core, controller-only adaptation, actual reduced-depth execution, and direct same-lineage delta transfer. Functional verification is still missing.

### Hypotheses (PROPOSED)
H1: matched R3-soft labels improve independent multi-token success versus R2-soft. H2: the communication interface outperforms a same-budget, same-pass-mask ordinary adapter and position controls. H3: the update transfers across all donor seeds without recipient tuning and meets a predeclared non-inferiority bound at R3. H4 (conditional on quality): R2+C32 lowers failure-inclusive seconds per successful task versus fastest quality-matched R3 on RTX4090. H5 (exploratory): paired interventions distinguish cross-pass information use from output calibration.

## 2 Method
Native Inkling has 6 prelude, 12 shared core, 6 coda; R2/R3 visit 36/48 layers, 25% fewer visits, not a measured latency gain. Packed backbone remains frozen. Each core layer has Q/K/V/MLP message ports and three projections (down, forget, message_gate); 12×4×3=144 matrix deltas plus cross-pass query. Total 28,422,144 parameters, not low-rank factors (~54.2 MiB if entirely BF16). Forward evaluates frozen base linear then adds the delta contribution computed FP32 and cast to base output dtype; query uses its additive delta. Folding in lower precision is a distinct implementation. R1 bypasses the communication interface; finite eight-input comparison yielded zero difference, not a blanket cross-runtime bitwise guarantee.

Let K denote teacher top64, p̃_i=p_i/p(K) and q_i the student's full-vocabulary softmax. Training minimizes:

**L = Σ(i∈K) p̃_i(log p̃_i − log q_i) = KL(p̃ || q(.|K)) − log q(K).**

It is neither full teacher KL nor a teacher-and-student truncated KL. Teacher mass averaged 85.17%, varying by family. Truncation rewards both conditional ordering and mass allocated to K; even R2→R2 soft need not be stationary. The R2-hard control cannot replace R2-soft. Gold labels are absent from the soft loss but used for dev NLL checkpoint selection. The primary seed ran to24 updates, others to16, best8/16/8, so training budgets/LR differ; the confirmatory rerun must equalize them.

## 3 Data and historical pilot
128 train, 64 dev, 64 historical confirm (32 paired worlds), four Python-like assertion families, each scores one next token after `== `. Exact nonoverlap does not imply withheld templates. NLL is gold token loss in nats, accuracy gold top1. Gap recovery=(NLL_R2−NLL_arm)/(NLL_R2−NLL_R3) only for positive interpretable denominators. A group is the unit of resampling (10k cluster bootstrap in archived results), not tokens or repeated seeds.

| Checkpoint / arm | NLL R2 | Correct | Gap recovered |
|---|---:|---:|---:|
| Base native R2 |3.2050|18/64|0|
| Base native R3 (reference) |2.2001|29/64|100%|
| Base soft R3 s4090 |2.2045|26/64|99.6%|
| Base soft R3 s4091 |2.2529|26/64|94.7%|
| Base soft R3 s4092 |2.2815|24/64|91.9%|
| Base hard R3 |2.5974|31/64|60.5%|
| Base hard R2 |3.4534|23/64|−24.7%|
| Mini native R2 |3.2636|15/64|0|
| Mini native R3 |2.0877|30/64|100%|
| Mini R2 + Base s4090 delta |2.2391|25/64|87.1%|

Base soft mean 2.2463±0.0389 training SD. Base s4090 ΔNLL −1.0005 [−1.3527,−.6828], Δacc+12.50pp [0,25.00]. Mini transfer ΔNLL−1.0245 [−1.3180,−.7685], Δacc+15.62pp [3.12,29.69]. In R3, Base s4090 NLL2.0309 vs2.2001 but correct27/64 vs29/64; Mini adapted R3 NLL2.0544 vs2.0877, ΔNLL−.0332 [−.2051,.0860], correct29/64 instead of30/64. No non-inferiority proven. Hard R3 teacher gives +7.81pp descriptively relative to principal soft seed; exact cluster percentile CI [−3.125,+20.3125]pp not excluding zero.

**Retrospective both-assertions-correct metric:** Base R2 4/32, soft seeds9/9/6, hard R3 teacher12, native R3 11. Mini R2 4, transferred9, native R3 11. For Mini 5 repaired,0 broken, exact two-sided McNemar p=.0625. This is post-hoc, same worlds, not independent confirmation. Arithmetic remains0/8 groups; most Mini repairs are structured JSON. No multi-token results, real 4090 metrics or production parity in this table.

## 4 Related work
Use [Inkling](https://thinkingmachines.ai/news/inkling-2-mini/), [Base](https://thinkingmachines.ai/news/inkling-2-mini-base/), [Goodfire interpretation](https://www.goodfire.com/research/interpreting-inkling-2-mini), [Plato](https://huggingface.co/smoothovalrock/Inkling-2-Mini-Plato-GGUF), [community retrofits](https://huggingface.co/lookevink/inkling2-loop-retrofits), [LoopOPD](https://arxiv.org/abs/2610.10623), [Learning from Recurrence](https://arxiv.org/abs/2611.33468), [LoopDistill](https://arxiv.org/abs/2612.12385v2), [FLUENT](https://arxiv.org/abs/2611.33722), [Dory2](https://research.nvidia.com/labs/nemotron/dory2.0/), [LoRA](https://arxiv.org/abs/2106.09685), [Task Arithmetic](https://arxiv.org/abs/2212.04089), [2DSD](https://arxiv.org/abs/2612.35772). Relevant prior art already modifies the native controller, performs cross-depth distillation or adds task vectors; non-overlap is NOT established by lack of a search hit. The narrow question is controller-only repair of **actual** two-pass native fixed-depth inference and direct donor delta transport, with newly tested functional outcomes. LPW07 is internal prior evidence on A4/LoRA/different depth and trajectory; do not pool it.

## 5 Prospective evaluation (NOT RUN, preregister before evaluation)
1. Separate 48-world/96-prompt pilot from independent sealed final; graph paths, generated code with hidden tests, offline typed tool state machine. Whole-task success includes syntax errors, timeouts, truncation and nontermination. Primary comparative endpoint macro-average domain success, world paired bootstrap; secondary both-correct.
2. Teacher-depth × hard/soft balanced 2×2; compare truncated vs tail/full, calibration, entropy-matched shallow teacher; same-budget non-controller adapter with matched pass activation; within-type delta permutation/equal-norm random, gate/query component controls. Match seeds, total steps, actual optimizer/LR clocks, dev search budgets; evaluate all 3 donor deltas and reverse transfer separately. 
3. Lock seeds/generator/contract/code/seal before unblinding; sample size based on independent paired discordance/variance simulation. R3 success NI only if lower 95% CI >−3pp (proposed), not absence of statistical significance; domain failures and repair/break rates explicit. 
4. After functional and runtime parity, on isolated SM89 compare native R2/R3 no draft, C32-R2, strongest admissible R3 draft and C32 matched draft only if available. Random paired order, cold/warm, failures/timeouts included, time per success, full latency and memory. ≥10% actual cost reduction with quality + latency gates is proposed, not achieved.

| Prospective exhibit | Status |
|---|---|
| New sealed functional performance | NOT RUN |
| Teacher/source localization attribution | NOT RUN |
| Donor × target transfer matrix | NOT RUN |
| Actual R2 engine parity/quality | NOT RUN |
| RTX4090 cost per successful task | NOT RUN |

## 6 Discussion and negative results
The 1-nat loss change merits replication but does not prove reasoning. If it vanishes against R2-soft or probability calibration, reframe as a narrow calibration result. If controller equally matches ordinary adapters, do not assert uniquely mechanistic learning. If output correctness weakens, report that despite lower NLL. If strongest R3 speculative decoder wins in wall time, omit acceleration claim. A real new study must match task budget, decode policy and quantization, not cherry-pick speed. Same-lineage transport is not generalization across independent architectures.

## 7 Ethics and reproducibility
Train/verify synthetic and licensed tasks, do not export production requests, logs, secrets, sealed evaluation or private weights. Upstream licenses/author attribution and derivatives verified before release. Current evidence = pinned public source and historical experiment receipts; no claimed new GPU work. Missing donor/teacher/kit requires authorized acquisition. No public submission/release made.

Primary pinned evidence: [D1 report](https://github.com/lkyprogramer/CodexGame/blob/f97906f28e52e227c30115ac8c2b5b6bb0718768/projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/01_Inkling_Base_Mini_Loop_Diagnostics_and_C32_Distillation_Report.md); [training](https://github.com/lkyprogramer/CodexGame/blob/f97906f28e52e227c30115ac8c2b5b6bb0718768/projects/inkling/Colab_A100_Loop_Exploration_20261224/scripts/d1/g3_train.py); [confirmation results directory](https://github.com/lkyprogramer/CodexGame/tree/f97906f28e52e227c30115ac8c2b5b6bb0718768/projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1); [engine](https://github.com/lkyprogramer/inkling-4090-engine/tree/3926366e6a03b0fa2342dca30639c7707dcb2de5). All pilot numbers from A100 or **post-hoc CPU computation**, not SM89.
