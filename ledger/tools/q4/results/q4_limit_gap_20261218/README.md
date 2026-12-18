# 极限差距复核：字节统计重跑、真实流量汇总、外部数字核对（v3.0.470，2026-12-18）

方案文档在仓库 `projects/qwen4/Qwen4_4090_极限差距复核与诊断方案_20261218.md`。本回执只放证据。本轮没有用 GPU，生产服务一直在运行。

## 1. 按当前配置重跑每步字节统计 [事实]

- 脚本 [q4_byte_census2.py](../../q4_byte_census2.py)：复用 v3.0.419 的 [q4_byte_census.py](../../q4_byte_census.py)（不改它）读头文件的函数，按部署的格式计价：
  - gdn、qsa、shared、ple 为六位打包，每元素 0.8125 B；
  - LM head 为 hybrid：65,536 行 Q8_0，其余 182,784 行 NVFP4，每 64 个值 36 B；
  - HC 和 router 为 BF16；
  - 专家按 GGUF 的存储类型，取 top-8 / 256 的平均。
  在此之外，按上下文加上 f32 索引键（10 层，每 4 个位置一个 128 维键）和选中位置的 FP8 K/V（每层 2,048 个位置）。
- 在 4090 上用 CPU 运行（`nice python3 -IB q4_byte_census2.py <models/qwen4>`），只读头，不载入权重。输出见 [census2.json](census2.json)。

| | GB |
|---|---:|
| GDN 投影 | 0.822 |
| HC（BF16） | 0.685 |
| 专家（top-8） | 0.410 |
| LM head（hybrid） | 0.353 |
| QSA | 0.232 |
| 共享专家 | 0.102 |
| router 与 PLE | 0.059 |
| 其他小张量 | 0.003 |
| **每步权重合计** | **2.666** |
| GDN 状态读写 | 0.126 |

| 上下文 | 索引键 | 选中 K/V | 合计 | 下限（945.9 GB/s） |
|---|---:|---:|---:|---:|
| 8,192 | 0.010 | 0.021 | 2.823 GB | 2.985 ms |
| 32,768 | 0.042 | 0.021 | 2.855 GB | 3.018 ms |
| 204,800 | 0.262 | 0.021 | 3.075 GB | 3.251 ms |

- 相对 v3.0.419 的 3.234 GB：
  - 六位稠密 −0.357 GB（gdn −0.253、qsa −0.072、shared −0.032），与 HX45 记录的权重 −360 MB 一致；
  - hybrid head −0.187 GB；
  - 其余各类不变。
- 对照服务路径的 plain（[窗口 59](../q4_l1_20261213/w59/summary.txt) 的 O 臂，即生产二进制 4fdf4bf，GPU argmax）：
  - 8K 为 4.285 / 4.380 / 4.392 ms（rs / doc / zh），带宽效率 68.0–69.7%；
  - 200K 为 4.849 ms，效率 67.0%。
  - [窗口 63](../q4_l1_20261213/w63/README.md) 的 kernel 并集忙 4.302 / 4.788 ms，对应 69.4% / 67.9%。
- 口径说明：
  - 07 里写 NVFP4 部分为 182,751 行，与这里的 182,784 行相差 33 行，约 34 KB，可以忽略；
  - Swift overlay 只替换数值，不改形状；
  - L2 预读只是把同一批字节提前读，不重复计。

## 2. 生产请求日志汇总 [事实]

- 脚本 [q4_limit_gap_agg.py](../../q4_limit_gap_agg.py) 在 4090 上读生产请求日志，只输出每次启动的计数和比值，不输出 prompt、回答、token id 和 boot id。日志里没有墙钟，启动按文件顺序编号；少于 20 个请求的启动（健康检查）不计。输出见 [prod_agg.txt](prod_agg.txt)。
- 最近两次生产启动（#19、#21，都是采样投机）：

  | | #19 | #21（当前） |
  |---|---:|---:|
  | 请求 | 49 | 110 |
  | decode 占 GPU 时间 | 90.9% | 92.4% |
  | decode tok/s | 311 | 290 |
  | 每轮 token | 2.47 | 2.53 |
  | 每轮 ms | 7.93 | 8.73 |
  | lookup 轮占比 | 5.0% | 7.9% |
  | prompt 复用 | 94.1% | 97.8% |
  | 冷请求 | 4 | 4 |

- [推断] #4（644 个请求，几乎全是冷请求，每轮 6.08 个 token）是评测负载，不代表日常使用。#0–#2 是 12-13 前后的早期启动。

## 3. 外部数字核对

子代理检索的来源中，我打开原文核对过的：

| 来源 | 核对到的内容 |
|---|---|
| [Seppia README](https://github.com/sfumato-ai/seppia)（v0.8.0） | 4090、UD-IQ4_XS、int8 KV：plain 短上下文 253.7 tok/s，224K decode 229.2；prefill 16K 19,723、224K 17,752 tok/s；DFlash2 + suffix 的 agent 443.8；运行条件 temperature 0.0 |
| [NInfer qwen4-execution.md](https://github.com/iamwavecut/ninfer-all/blob/HEAD/docs/qwen4-execution.md#weight-read-ahead) | 权重预读：4090 UD-IQ4_XS 210.4 → 240.1 tok/s；L2 小于 16 MiB 的卡不启用 |
| [NInfer gpu-comparison.md](https://github.com/iamwavecut/ninfer-all/blob/HEAD/docs/gpu-comparison.md) | 4090 带草稿的中位数：UD-IQ4_XS 403.6（512）/ 370.5（32,768）；GSQ-RCO IQ2_S 589.6 / 453.8 |
| [JGamboa README](https://github.com/JGamboa/ninfer-4090-windows) | Qwen4 稠密 Q5/Q6 变体：decode +7–10%，困惑度 +0.79% |

没有亲自核对、只来自子代理或旧回执的：
- JGamboa 的 273 tok/s（3.66 ms，来自其提交说明）；
- NInfer IQ3_S 的 3.73 ms 与每步约 2.8 GB（[窗口 33](../q4_l1_20261213/w33/README.md) 当时引用的作者文档）；
- Strata、llama.cpp、Basalt 的第三方审计数；
- LiteRT-LM 和 SGLang 改版的数字。

## 4. 对子代理结论的更正

- L2 预读：本引擎已有（`astral_q4_read_ahead`，AHEAD / AHEAD_V / AHEAD_UP）。
- verify 专家去重：已经按并集读（窗口 61）。
- "对手领先来自字节"：按本次统计，我们 2.666 GB 对 NInfer 约 2.8 GB，不成立。
- suffix 草稿 +15–40%：pi 真实流量上，lookup 的上限约为墙钟 +5%（[pi 验收采集](../q4_pa_20261216/README.md)），且已由 v3.0.455 拿到；跨请求缓存只有 +0.1–1.0%（[回执](../q4_ds_20261218/README.md)）。
