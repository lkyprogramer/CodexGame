# 已有实证与可复现性审计

固定台账 f97906f2，路径 D= `projects/inkling/Colab_A100_Loop_Exploration_20261224/`。证据副本见 evidence/upstream_snapshot/CodexGame/D。方向1 A100-SXM4-40GB PyTorch2.14.1+cu130 / Transformers5.24.1 / Python3.13.18；20.77 CU（全流程含诊断，约2.17h），不是 C32 训练单臂成本。原 report 指定 loader kit SHA 和 Transformers model source SHA，不把 kit hash 当单文件 hash。Base、Mini 模型主分片各19,526,019,168 bytes。

## 1. 精确方法及数据
- 6 prelude+12 core×R+6 coda；R3=48/R2=36 visits。原始 controller + additive FP32 delta（48×3 矩阵 + query）。`g3_train.py:59–135,183–215`；Base→Mini 直接叠 Δ，`g3_confirm.py:263–275`，与 G2d 控制器全量互换是两件事。
- 目标 K=教师 R3 的 top64，p_K=p_i/p(K)，q_i 是学生完整词表概率。Loss = KL(p_K||q_K)−log q(K)，并非 full-vocab KL、亦非仅重新归一学生 top64。教师尾质量均值约14.83%；算术 top64 质量70.2%、多跳73.0%、状态99.0%、结构98.5%。同深度 R2→R2 soft 仍有锐化梯度，必须补；不能用 B0 代替。
- Loss 本身不读取真标签，但 dev 使用标签 NLL 选 best checkpoint（g3_train.py 529–549），不是全流程无标签。固定前缀单位置教师导出，不是学生自采样 OPD。
- 四题族 arith_code / multihop / state_track / struct_json；均 Python 风格断言后 `== ` 单整数 token。train 128，dev 64，confirm 64=32反事实组，切分无精确重复不等于模板 OOD。实际公开 train 和 confirm 数值答案支持集分别81、46种（复算工具）。历史 confirm 已公开并被再分析，绝不可再称未来盲测。
- 三种子共享相同题目；均值/训练SD与逐题簇 bootstrap CI 分开。原 report 32组有放回 10,000次、seed4090；G2/F3统计在其对应样本中比较。层访问差不是实际加速。

## 2. Base 64题、32组确认（bs=16, CHUNK=32）
| 路径 | R2 NLL | R2 Acc | NLL gap closed | R3 NLL/Acc |
|---|---:|---:|---:|---:|
| Native | 3.2050 | 28.1% (18/64) |0%|2.2001/45.3% (29/64)|
| 单矩阵 c22 hard |3.1866|31.2%|1.8%|2.1988/45.3%|
| 单矩阵 c32 hard |3.1874|28.1%|1.7%|2.1904/43.8%|
| 单矩阵 c32 soft |3.1769|28.1%|2.8%|2.1967/43.8%|
| ctrl c22 hard |3.4534|35.9%|−24.7%|2.2202/40.6%|
| ctrl c32 hard |2.5974|48.4% (31/64)|60.5%|2.2030/42.2%|
| ctrl c32 soft s4090 |2.2045|40.6% (26/64)|99.6%|2.0309/42.2%|
| ctrl c32 soft s4091 |2.2529|40.6%|94.7%|2.0446/45.3%|
| ctrl c32 soft s4092 |2.2815|37.5%|91.9%|2.1207/42.2%|
| ctrl+Q/O LoRA |2.1841|43.8%|101.6%|2.0490/40.6%|
| ctrl+gold |1.9909|48.4%|120.8%|1.9178/48.4%|

Base soft 三种子 mean 2.2463 ±.0389 SD，Avg Gap95.4%；逐种子 ΔNLL 对 native R2: −1.0005 [−1.3527,−.6828], −.9521 [−1.3080,−.6389], −.9235 [−1.2625,−.6252]。同目标硬 R3 vs R2 teacher ΔNLL−.8561 [−1.5806,−.2788]，ΔAcc +12.5pp [3.12,21.88]（同控制器）；软 vs hard 不能仅归因深度。同种子标准 bs1 CHUNK8 native3.1973→2.2307, R3 2.1770，94.7%。加 LoRA 对软 ctrl ΔNLL−.0205 [−.0657,.0188]，并非同参纯LoRA。Base R3 主 seed NLL 改善但正确从29→27，不可称能力全保留。

Mini native R2 3.2636 (15/64)→2.2391 (25/64)；dNLL−1.0245 [−1.3180,−.7685]，dAcc+15.62pp [+3.12,+29.69]，原 R3 NLL2.0877，87.1% gap。M R3 2.0877→2.0544，dNLL−.0332 [−.2051,.0860]，不等价于预注册非劣。OOD 8条不能代表生成泛化。

## 3. 更严格的事后行为指标（复算依据原始 gzip）
| 双题全对/32世界 | R2 | delta R2 | R3 |
|---|---:|---:|---:|
| B |4|9/9/6（seed4090/4091/4092）|11|
| M |4|9（仅 B s4090）|11|

M +5 repaired/0 broken, exact two-sided paired sign/McNemar p=.0625；三组 JSON、一组 multihop、一组 state，arith 无改善。Base hard R3 teacher 12/32，高于 soft。该复算不是独立确认。NLL与成功率不一致本身值得研究。用 tools/recompute_historical_c32.py 重新生成可核对 CSV/JSON；不以 95.4% 作为 success-recovery。

## 4. 与其他结果的关系
LPW07 A4 三种子配对779训练/768封存评估；W31−S11 R3 +4.86pp CI[2.44,8.42], 对B0 +4.56pp。共享 A4 Q/O rank8 sidecar，监督整段生成，不同 R1→R3 因果问题。未把 LPW07 封存题/原文复制到包。D2 当前 16 跨模板 OOD 独立 prompts/928重叠blocks：raw +.1649，但 selected 3.3976→3.2414，−.1562 CI[−.3588,.0259]；不能将同模板 5.0856 宣传为真实部署收益。D5 短序列假量化，raw lm_head 与最终 logit_softcap 口径不同（d5_loopquant.py:341–351 / lpw_model.py:338–341），先修科研口径；不并入 C32 主结论。

## 5. 额外独立审计发现（本轮新增）
- **训练预算不完全匹配。** `g3_confirm_summary.txt:1–4` 主种子 s4090 运行到 step24，另外两个仅16，best分别8/16/8；`g3_train.py:150–158,489–520` LR 时钟依赖 total_steps。因此严谨表述为三个不同种子/两种预算方向一致，不能说“唯一变量是随机种子”。P1 统一总步数、调度和 checkpoint 选择次数。
- Hard−soft(s4090) 的描述性正确率 +7.8125pp；独立代理按32组精确卷积的组 bootstrap 百分位 [−3.125,+20.3125]pp，包含0；双题全对12对9，6修3退。不可声称硬标签确定优越。
- Mini R3 原30/64=46.9%，迁移29/64=45.3%，ΔAcc −1.56pp [−9.38,+6.25]。反事实组增益不等于完整生成。
- train/dev/confirm 不同答案 81/53/46；同族 confirm 答案在 train 集合的命中数 9/16算术、0/16多跳、16/16状态、7/16结构。有词面无重叠与答案分布重叠，不是新模板 OOD。
- bs1 模式 Acc 对 R2 +4.69pp, CI[−7.81,+15.62]；NLL增益稳，离散正确率未获同强证据。

## 6. 可复现材料边界
原 `scripts/d1/g3_train.py` 依赖同级 `lpw_model.py` 与 `pins.json`、models/B、M、教师 gzip 与对应 SHA、cases.json 等。库中 `ledger/tools/t52/lpw_model.py` 是参考，须先复原原 kit hash（报告记录 f053c1429755630660e7fc498612d814b8bc7004c5f7e5ba92b62f349f93c7f9）。教师 gzip e625dbdae38312b59e1f30d54e9fb7d3ebc71505522411a5bd0eeb0443e82ba5 未随 Git 提供；主 donor 外部资产同样。未得到授权与完整字节不承诺开箱重训。`g3_confirm_results.json.gz` SHA bf75601714b7ebe97327686906b39f24076ba63bc804d46b6c7f07e64bd5b777；以实际包内校验为准。
