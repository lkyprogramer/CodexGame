# Qwen4 V3：路由专家 IQ3 kernel 的 selftest 与微基准（v3.0.488，2026-12-21）

用户 12-21 同意“先写 V3 的 kernel，在 4090 上不停生产跑 selftest 和微基准”。V3 指 v3.0.477 方案里的路由专家 kernel（`astral_gemv_iq3_*_dq` / `_dq3{a,b,c}`）。依据是 prof 显示宽度 4 和 8 时，这部分只达到带宽峰值的 74%。生产全程没有停。

## 结论

- **V3 按停止规则结束**，不申请停机做 prof 和 server 门。
  - [事实] 微基准里，对每个形状、每个宽度都挑最快的变体，按 pi 宽度直方图 `ab_s_on` 加权后，kernel 时间之和每轮只省 **0.066 ms**，低于 0.1 ms 的停止线。
  - 0.066 ms 是上限，实际只会更少，原因有两个：
    - [推断] 路由专家和共享专家在两条流上并行。V1 的经验是 kernel 时间省下 0.45 ms，跨度只少 0.26 ms。
    - [事实] 其中约三分之一来自 IQ3_XXS 的 7 层 gate_up 和 2 层 down。这部分在 HX49（v3.0.441）用 dq3 写法做过 server 门：每轮 1.004，HS1 FAIL，即上了 server 没有收益。
- **新 kernel（按专家紧凑排布的 dq4）是负收益**，放弃。
  - [事实] 和同一 (L,R,P) 的原 kernel 比，紧凑版在 T8 的 down 上从 18.63 µs 涨到 25.29 µs。
  - [推断] 每个 block 开头要做 32 次 shuffle，再沿位掩码走到第 y 位，这段串行前序在每一轮 block 上都要付一次，而原设计里非首个 slot 的 block 只做两次 ballot 就退出了。
- **原版 dq3 网格换 (L,R,P) 有小幅收益**，但总量不够：
  - [事实] iq3_s down 用 l16r2p2 / l16r2p3，在 T3–T8 每次调用省 1.2–1.6 µs。
  - [事实] iq3_s gate_up 已在峰值的 85–90%，换变体没有收益。
  - 输出都逐位一致。
- fork `ee5e19e` 留在本地分支 `q4-v3`，没有推送，补丁存档在 [fork_ee5e19e.patch](../../v3/fork_ee5e19e.patch)。

## 做了什么

**fork `ee5e19e`**（基于 main `c09b7db`，3 个文件，默认关闭）：

- `iq3_grouped_dq3` 的逐 slot 循环原样移进 `iq3_dq3_slots`。
  - [事实] 用 main 的 kernel 编译同一个 bench 做对照（[bench_main_kernels.txt](bench_main_kernels.txt)），生产实际用到的那组 kernel 每次调用相差在 ±0.35 µs 以内，属于噪声范围。
- 新增 `astral_gemv_iq3_{s,xxs}_dq4_l<L>r<R>p<P>`，共 14 组变体：block 按不同专家紧凑排布。开关是 `ASTRAL_Q4_IQ_V3=<gate>,<down>[,<min slots>]`。
- selftest 新增 `iq_v3_cases`，全部变体对照 dq kernel 逐位比较。
- 新增 `ASTRAL_SELFTEST_ONLY=iq3`，只跑 IQ3 专家用例。

**selftest**（[selftest_iq3.txt](selftest_iq3.txt)）：

- [事实] 248/248 通过，包括 dq3 对 dq、dq4 全部变体对 dq，以及环境变量分派路径。
- [事实] 完整 selftest 没能跑。第一次尝试时（[oom_first_try_STATUS.txt](oom_first_try_STATUS.txt)）生产占用 23.1 GB 显存，只剩 993 MiB，selftest 和 bench 一分配就 OOM。
- [推断] 阶段 0 之前空闲显存还有 3,991 MiB。阶段 0 的 102 个请求之后少了约 3 GB，多半是前缀池或停放会话占用的，没有查证。

**微基准**（源码 [q4_v3_488_bench_ex.cu](../../v3/q4_v3_488_bench_ex.cu)）：

- 形状：256 个专家，gate_up 1024×2048（xdiv 8）和 down 2048×512（xdiv 1），T 取 1–8（8–64 个 slot）。
- 显存只够放一份权重。为了让每次读都走 DRAM，一次 launch 新选的专家会避开它之前若干次 launch 用过的专家，使这些 launch 读过的字节 ≥100 MB（L2 是 72 MB）。down 在 T≥4 时 256 个专家不够用，间隔只有 56–81 MB，可能有少量 L2 命中。
- 路由：每个 token 选 8 个不同专家，后面的 token 按概率 q(T) 重复前面 token 的专家，q 按实测每层不同专家数拟合。
  - [事实] 紧凑版那一轮（[bench_packed.txt](bench_packed.txt)）路由生成器有偏差，T8 只有 29 个不同专家。
  - [事实] 修正后的原版网格扫描（[bench_unpacked.txt](bench_unpacked.txt)）在 T8 是 34.4–34.8 个，实测是 36.9。
- 每个变体都在 8 次 launch 上和生产 kernel 逐位比较，全部 mismatch 0。

## 原版网格换变体的结果

每次调用的 µs，格式为“生产 kernel → 最快变体（L r R p P）”：

| 形状 | T2 | T4 | T8 |
|---|---|---|---|
| iq3_s gate_up（27 层） | 15.80 → 16.12（l16r1p2） | 25.60 → 26.06（l32r2p4） | 36.82 → 37.21（l32r2p4） |
| iq3_s down（37 层） | 8.85 → 8.99（l16r2p2） | 14.42 → 13.13（l16r2p2） | 20.39 → 18.76（l16r2p3） |
| iq3_xxs gate_up（7 层） | 16.60 → 14.59（l32r4p2） | 24.66 → 23.30（l32r2p4） | 38.15 → 33.50（l32r2p4） |
| iq3_xxs down（2 层） | 8.79 → 7.91（l32r4p2） | 14.34 → 11.70（l32r4p2） | 26.01 → 16.61（l16r4p2） |

只计正的差值，每轮 kernel 时间之和省下的 µs：

| 宽度 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|
| µs | 37.0 | 15.8 | 50.4 | 62.5 | 72.5 | 79.1 | 89.5 | 111.7 |

按 pi 宽度加权为每轮 0.066 ms。按宽度加权的平均每轮约 8 ms，0.066 ms 不到 1%，预登记的 server 门要求 1.5%，检测不出来。

## 生产与驱动

- 生产没有停。每个 GPU 步骤开始前都等请求日志空闲 ≥120 s，`request_during` 全部是 no（[STATUS.txt](STATUS.txt)）。
- driver guard 在每个步骤前后都是 unchanged。

## 之后

V2 和 V3 都没过停止线。即使两者合计（0.033 + 0.066 ms），也只是 kernel 时间之和的上限，过不了 1.5% 的 server 门。复盘文档顺序里，下一项是 S4（设备侧 token 闭环，每轮约 −0.27 ms）。
