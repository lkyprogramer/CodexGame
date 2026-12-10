# 2026-12-10 核实：loopedqwen v2.2 与对本项目的借鉴

**v3.0.308 · 2026-12-10。** 对象：用户转来的 `jasontitus/loopedqwen` `24e130a4`（`docs/SCORECARD_QWEN4_35B.md` 与全仓）和 HF `sliderforthewin/Looped-Qwen4-35B-A3B` main `1574631b`（v2.2 adapter 于 `bdabe89e` 发布）。仓库在控制机 `--depth 1` 克隆后由一个只读子代理通读，我抽查了关键引用；没有执行仓库里的任何代码。adapter 只下载了 `ckpt_best.safetensors`（51 MB）和 `ckpt_best.json`，在控制机上用 python 标准库读取。

## 结论

1. **性能基准不换** [推断]。v2.2 的 T=3 对 stock xhigh 只是打平（配对 +31 / −28，p = 0.795，SCORECARD:55-62），收益只在对 stock_low 和对 T=2 时显著。评测上下文最多 36,864（QWEN4_ENGINE_OPTIMIZATIONS.md:28），没有测过 ≥128K。代价方面，T=3 是 72 个层次对 40 个，H100 吞吐 1,209 对 2,164 tok/s。按层次比例估算，我们的 204,800 prefill 会从约 20 s 增到约 33–36 s；每 token KV 约为 1.7–1.8 倍，204.8K 时多出约 1.6 GB。T=1 与 stock 逐位相同是作者的说法（SCORECARD），所以现在的 stock 基准就是循环模型 T=1。
2. **加校验比对** [事实]。HF 上的 adapter 已经换代：v2.2 是 46 个 F32 张量，共 12,812,288 个参数，`lora_rank` 为 0，step 180，sha256 `c1c81ce7…`，下载后已复核与 json 一致。我们 LQ-R00、R01、R02b、PW05 的结论都基于 v1.0（`7b08957d`，730 个张量，sha256 `ba5ee7d8…`），对 v2.2 不自动成立。
3. **引擎侧没有能直接搬来用的** [推断]。仓库里的 Qwen4 优化是 vLLM 在 H100 上做多请求服务的配置（高并发批、FULL_DECODE_ONLY 图、LoRA 热切换等，ENGINE_OPTIMIZATIONS:61-117），我们是单会话 4090。"CUDA-Graph routed-MoE bypass"是在指定层跳过路由专家的有损档位：fast_k10 的宏平均 58.48%，stock 为 82.04%（FAST_SLOW_THINKING_QWEN4.md:14-17），不做。
4. **"KV 省 46%–49%"不是缓存机制** [事实]，指的是 agentic 和代码修复类任务的思考 token 变少了（SCORECARD:73）。每个 extra pass 用独立的 QSA KV 和索引器缓存，每 token KV 约从 12 KB 增到 20 KB（ENGINE_OPTIMIZATIONS:74；modeling_looped_qwen4_exp.py:551）。

## 静态核对（控制机）

- **v2.2 能直接载入** [事实]。张量名和形状与 `LoopRef::open` 读的 46 项逐一对应：entry 10 项，4 个 mixer 各 9 项；没有 LoRA 张量。loop_config 的各模式字段（`s_hat_mode` 为 rms_match，`mixer_source` 为 core_exit，`delta_rms_match` 与 `per_pass_conditioning` 为 true，`loop_cd_omega` 为 0）都在 loop_ref 已实现的范围内。所以 v2.2 应能直接载入 [推断]，要在 4090 上实际载入确认 [待验证]。
- **gate 幅度复算** [事实]。按 loop_ref 的折叠方式（base + pass[p] + rem[r]，槽位 clamp 到 1）算 max|tanh(g_state)|：T=2 为 24.80%，T=3 的两遍为 24.39% 和 24.77%；均值只有约 4%。scorecard 写的 24.69% 与此接近但不完全相同，作者的统计口径没有给出 [待验证]。其余 gate 的最大值都在 4.7% 以内。
- **v2.2 自带的验证集 NLL** [事实]：T1 0.30492，T2 0.28818，T3 0.28836。T3 并不比 T2 好。

## 语义分歧：s_hat

- [事实] 作者 vLLM 服务路径里，Qwen4 用的 `HCPreFoldedWorkspaceEntry`（vllm_looped_qwen38/layers.py:185，由 modeling_looped_qwen4_exp.py:574 构造）在 :262 写死 `s_hat = ns * rms_per_stream(a)`，即 mul_ref_rms，不读 `s_hat_mode`。同一文件 :465 的非 HC 版本才用 rms_match；MLX 实现按配置区分两种（looped_qwen38_flash.py:541）。v2.2 的 json 写的是 rms_match，loop_ref 按 json 走。
- [事实] 两种算法每个 stream 差一个因子 1 / rms(n_s(s))。v2.2 的 `norm_s` 满足 |w| ≤ 0.011，rms(1+w) 在 0.9996–0.9999 之间。[推断] 所以 ŝ 的差别约 0.04%，再乘上 ≤ 25% 的 gate，对质量影响可以忽略。但如果拿作者的输出逐位或逐 logit 对拍，就必须用 `MulRefRms` 模式（loop_ref 已支持）。
- [事实] 作者 vLLM 的 LoopCD RMS 按 8192 全局算，不按 `loop_cd_rms_mode`（loop_guards.py:33-40）。ω = 0 时没有影响。

## 计划调整（v3.0.308 起执行）

| 条目 | 决定 | 理由 |
|---|---|---|
| 性能基准 | 不换，仍是 stock（H-S h12b，P7 后换 h13b） | 见结论 1 |
| LQ-V22a（新增） | 做：4090 小校验（约 1 h，排在 P7 和 COMB_INJ 冒烟之后） | 用 v2.2 走 loop_ref 和引擎：T=1 与 stock 逐位一致；T=2/T=3 引擎与 loop_ref 一致（同 LQ-R02b 的门）；rms_match 与 mul_ref_rms 两种 s_hat 的 logit 差和 top-1 一致率；断言每个 visit 的 FP8 KV scale 和 QSA 索引器状态互相隔离（作者的坑，ENGINE_OPTIMIZATIONS:85、modeling:9-13）；T=3 在 50K / 100K / 204.8K 的 prefill 时间和显存峰值（成本数据） |
| LQ-R03 | 维持在普通 Qwen4 里程碑之后，合同修订 | 主臂改为 v2.2；借用作者协议：思考预算 28,672 / 总上限 32,768、avg@3（seed = 42 + rep·10000 + i）、stock_low 对照、配对符号检验（scripts/vllm_eval_v4_six_arm.py:781,909-919）。先跑 agentic 和代码修复两类，作者只在这两类上报了 token 收益；另补 128K–200K 的 NLL 和 needle 检查 |
| T=3 作为长 prompt 默认 | 不做 | 质量打平，KV 多约 1.6 GB，prefill 约 1.8 倍 |
| routed-MoE bypass、Fast-Slow 路由 | 不做 | 有损；唯一不需新权重的 t3→t1 档墙钟仍比 stock 慢（2,284 s 对 1,848 s，FAST_SLOW:17,20），而且换档靠整段重新 prefill |
| 延迟 HC（只在 mixer 边界合并） | 记为 Loop 路径的候选 | 只影响 extra pass 的 launch 数；我们的 HC_LAZY 已经是同类思路 |
| 层敏感度先验 | 记为候选 | 作者的"丢路由专家"KL 排序（fast_slow_qwen4.py:42-45）可作为专家分位宽的先验，需要我们自己实测 KL |
| PLE 行的 H2D 拷贝 | 加入 Q4-21 prefill 候选 [待验证] | 作者在辅助 stream 上预取 PLE；我们的构建已与上一次 launch 重叠（PF_OVERLAP），但 `upload` 里 `copy_prefix_from_slice` 仍是从 pageable 内存同步拷贝（session.rs:2601-2606）。下次 nsys 先量它的时长 |
