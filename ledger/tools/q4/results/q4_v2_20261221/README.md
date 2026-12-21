# Qwen4 V2：Pi 回放集（阶段 0）与 HC 多行流水微基准（阶段 1）（v3.0.487，2026-12-21）

用户 12-21 同意“先完成 0 和 1”。两个阶段都没有停生产。依据是 v3.0.486 复盘文档 `projects/qwen4/Qwen4_Inkling_4090_Raschka_Review_20261220/README.md` 里的 V2，以及之后给用户的六阶段计划。

## 结论

- **V2 到阶段 1 为止，按停止规则不再继续**。阶段 2–4（prof、server 门、上线）不做。
  - 停止规则：按宽度加权，每轮省下不到 0.1 ms 就停。
  - [事实] 实测 HC mix 每轮只省 0.033 ms。dz 分块归约在每个宽度上都比原 kernel 慢，每轮反而多花 0.050–0.073 ms。
- **两个新 kernel 都和原 kernel 逐位一致**，selftest 866/866 通过。代码留在本地 fork 分支，没有推送，补丁存档在 [fork_6ad7388.patch](../../v2/fork_6ad7388.patch)。
- **阶段 0 的回放集可以复用**：102 个 pi 请求，其中 100 个是 xhigh。同一个 seed 跑两遍，6/6 个请求输出完全相同。之后 V3、S4 的 server 门直接用这套回放集和下文的门限。

## 阶段 1：kernel 与微基准

改动是 fork `q4-v2` 分支上的 `6ad7388`，基于 main `c09b7db`，6 个文件，默认关闭。

- `ASTRAL_Q4_HC_PIPE=dz`：新 kernel `astral_gemv_bf16_mma_sk`。
  - 每 16 行原来用 1 个 block，现在分给 8 个 block，网格从 17 个 block 变成 136 个。
  - 各 block 先写部分和，最后一个到达的 block 按固定 warp 顺序归约，所以加法顺序和原 kernel 相同。
- `ASTRAL_Q4_HC_PIPE=mix`：新 kernel `astral_q4_hc_mix_s4r256_tcp`。
  - 在建 SiLU 表之前就把 up 权重和 n 读进寄存器，其余和 `_tc` 相同。
- `ASTRAL_Q4_HC_PIPE=1` 两者都开。

验证结果（回执在本目录）：

- [precheck.txt](precheck.txt)：fmt、clippy 通过，诊断数和生产 `11f28ca` 一样。第一次提交被 fmt 拦下，改格式后重新提交，所以提交号是 6ad7388。
- [selftest.txt](selftest.txt)：866/866 通过。
  - `astral_gemv_bf16_mma_sk`：N 取 260、256、40，T 取 1–8，每组跑两次，和原 kernel 逐位一致。
  - `astral_q4_hc_mix_s4r256_tcp`：T 取 1–8，带和不带 inject scale，和 `_tc` 逐位一致。
- 微基准 [bench_dz.txt](bench_dz.txt) 和 [bench_mix.txt](bench_mix.txt)：轮流读 24 份权重拷贝，一个 graph 里 240 次 launch，取 7 次的中位数，每次都比对输出的每一位。源码在 [../../v2/](../../v2/)。

微基准结果（单位 µs）：

| T | dz 原 kernel（17 block） | dz 分 8 块（136 block） | mix `_tc` | mix `_tcp` |
|---|---|---|---|---|
| 2 | 7.08 | 8.23 | 6.96 | 6.54 |
| 4 | 6.94 | 7.95 | 7.25 | 6.81 |
| 8 | 7.97 | 7.98 | 7.85 | 7.39 |

dz 的分块数取 2、4、8、16 都比原 kernel 慢，8 块最好。

**按宽度加权**：权重用 pi 宽度直方图 `ab_s_on`，共 40,662 轮。生产环境 `BF16_TC_MIN=2`、`HC_MIX_TC=2`，所以宽度 1 走的是别的 kernel，不计入。每轮有 80 次 dz、81 次 mix。

- [事实] mix：每轮省 0.033 ms。即使每个宽度都按最大差值 0.46 µs 算，每轮最多也只省 0.038 ms。
- [事实] dz：分 2、4、8、16 块时，每轮分别多花 0.073、0.061、0.050、0.059 ms。
- [推断] 原 kernel 用 17 个 block、每个 block 32 个 warp，带宽已经到 530–630 GB/s。分块后多出的部分和写回、原子计数和归约，大约有 1 µs 的固定开销，抵掉了并行度带来的收益。
- [推断] 复盘文档估计 V2 每轮能省 0.1–0.25 ms，上限 0.35 ms。这个估计来自 prof 里 HC 类 kernel 的总时长，但在单独测量时，这些 kernel 已经接近它们的带宽上限。生产对宽度不超过 3 的 verify 还开着 L2 预读（`AHEAD_UP=1`），实际收益只会更小。

每个 GPU 步骤开始前都等请求日志空闲 ≥120 s，`request_during` 全部是 no（[stage1_STATUS.txt](stage1_STATUS.txt)）。

## 阶段 0：Pi 回放集

- 脚本 [v2_stage0.sh](../../v2/v2_stage0.sh)：
  - pi 1.10.0 以 xhigh 档、发布版采样参数，通过采集网关（18343）打生产，生产不停。
  - fixtures 用公开的 CPython 源码（`pa_fixtures.py`）。
  - A 组 4 步跑 2 遍，B 组 5 步（长读 email/http 加编辑和子代理）跑 1 遍。
- [事实] 21 行任务和检查全部 rc 0，见 [stage0_tasks.txt](stage0_tasks.txt)。
- [事实] 用 [q4_v2_487_replay.py](../../v2/q4_v2_487_replay.py) 的 `build` 子命令，从采集记录里按时间窗口取回 102 个 pi 请求，原样恢复，没有跳过任何一条（[replay_build.txt](replay_build.txt)）。
  - 其中 xhigh 100 个，off 2 个，全部是流式请求，`max_tokens` 32768。
  - 请求体中位数约 100 KB，最大约 704 KB。
  - 回放集 `runs/q4/v2s0/replay_set.jsonl` 只保留在 4090 上，不进 git。
- [事实] seed 复现检查：前 6 个请求带 `seed = 487000 + i` 直连引擎 18345，跑两遍。6/6 的 delta 哈希完全相同，prompt 和 completion 的 token 数也相同（[seed_same.txt](seed_same.txt)、[seed_1.jsonl](seed_1.jsonl)、[seed_2.jsonl](seed_2.jsonl)）。
- [待验证] 只验证了前 6 个请求，而且都在同一个热进程里跑。102 个请求从冷启动开始的复现情况，留到第一次 server 门时验证。

## 预先登记的 server 门（供 V3 / S4 使用）

1. 两臂都从冷启动开始，按顺序回放 102 个请求，seed 为 `487000 + i`。每个请求的 delta 哈希必须逐个相同；如果改动的是数值，这一条改为报告分歧数。
2. Pi 回放集上，server ms/round 的比值 ≤0.985，按请求配对的 95% 置信区间上界 <1。
3. 冷 prefill 比值 ≤1.03。
4. 再跑一遍 549 条标准集。

## 生产与驱动

- 生产没有停。阶段 0 的 102 个请求经网关进入了 `~/capture`。
- driver guard 在两个阶段开始前和结束后都是 unchanged（`stage*_guard_*.txt`）。

## 之后

V2 到此结束。HC 剩下的空间只有每轮约 0.03 ms，不值得再做 prof 和 server 门。下一步回到复盘文档的 V3 / S4 顺序，届时用这套回放集和门限。是否开始 V3，等用户决定。
