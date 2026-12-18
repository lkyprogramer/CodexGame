# 极限差距诊断轮（方案第 2 项）· 2026-12-18

方案见仓库 `projects/qwen4/Qwen4_4090_极限差距复核与诊断方案_20261218.md` §5 第 2 项。生产二进制 sha256 前缀 5a70227420cb8287（fork cc8ebbd），环境取自生产 run.sh（102 个变量，去掉请求日志）。

## 结论

- **门没有通过，第 3 项不开工。** 第一条（同卡 NInfer 快 ≥12%）是 BLOCKED，不是不满足：NInfer 当前镜像的 `ninfer_bench` 无法加载这个模型。第二条按 ncu 的隔离时长看满足 [推断]。
- [事实] 服务路径 plain decode 复测：8K 4.29–4.56 ms，32K 4.36–4.41 ms，128K 4.58–4.70 ms，是字节下限的 65–70%。与窗口 59 一致（8K 4.285–4.392 ms）。
- [推断] 缺口里有一块与带宽无关：每步 471 次低带宽 kernel 共 1.27 ms，只读 66 MB。前三个是 `router_fused_x8` 0.22 ms、`hc_inject_rms_2048` 0.19 ms、`attn_sparse8` 0.14 ms，合计 0.55 ms。
- [事实] ncu 逐 kernel 重放不能直接当时间线用：每步合计 8.96 ms、4.41 GB，而真实是 4.29 ms、2.67 GB。原因是 Q4-17R 的 `astral_q4_read_ahead` 在旁路 stream 上预取 L2，串行重放时与主路不再重叠（每步 40 次、1.91 GB、3.58 ms），后面 kernel 的 DRAM 字节也随之变化。

## 1. 服务路径 plain decode（S，`qwen4-spec --n 256`，GPU argmax，doc_204800 的前缀）

| 上下文 | ms / token（两次） | tok/s | 下限 ms | 效率 |
|---:|---:|---:|---:|---:|
| 8,192 | 4.5584 / 4.2877 | 219.4 / 233.2 | 2.985 | 65.5% / 69.6% |
| 32,768 | 4.4118 / 4.3578 | 226.7 / 229.5 | 3.018 | 68.4% / 69.3% |
| 131,072 | 4.6982 / 4.5788 | 212.8 / 218.4 | 3.152 | 67.1% / 68.8% |

- 8K、32K 的下限取自 v3.0.470 的字节统计。131,072 的下限是 [推断]：按同一统计在 8K 与 204,800 之间对 f32 索引键做线性插值（0.168 GB）。`q4_byte_census2.py --ctx 131072` 这次在 4090 上报 KeyError，没有重跑。
- 8K 第一次（4.56 ms）明显慢于第二次，峰值功耗也低（355 W，第二次 397 W），可能是刚停生产后的第一次运行 [推断]。32K、128K 的峰值功耗 450–452 W，到了 450 W 功率上限。峰值可能出现在 prefill 段，这次没有按阶段拆分 [待验证]。见 [smi_S.txt](smi_S.txt)。

## 2. 同卡 NInfer（N）：BLOCKED

- 模型 `WaveCut/Qwen4-35B-A3B-GSQ-RCO-IQ3_S-NInfer-all` 和 n-gram 表（IQ4_NL）经 hf-mirror 下载，sha256 与发布值一致。镜像 `ghcr.io/iamwavecut/ninfer-all` 按 digest `sha256:f2265ec0…` 拉取（构建于 2026-12-18，revision dd1533c；ghcr 直连约 30 KB/s，改走南京大学镜像，内容由 digest 校验）。
- [事实] 加载器要求单独传表（"pass its table artifact with --ngram-table PATH"）。但这个版本 `ninfer_bench` 的参数解析不认 `--ngram-table`，也不认 `--no-ngram-table`；`--config` 文件里的 `ngram-table =` 同样被拒。不给表则无法加载。
- 能传表的只有 `ninfer-serve`。用它测速要改走 HTTP 文本提示，这一轮没做。
- 另外，作者文档说 GSQ-RCO 不该搭 IQ4_NL 表（建议 BF16）。这只影响输出质量，不影响 decode 速度 [推断]。

## 3. ncu（K，doc_8192，qwen4-prof decode 8 步、verify 3,8，全量 launch）

- 方法：`sudo -n ncu --clock-control none --cache-control none --graph-profiling node`，指标为时长与 DRAM 读写字节。以 LM head kernel `astral_gemv_nvfp4_tc` 为步边界，每步 994 次 launch，取最后 4 步平均。fork 没有 `cudaProfilerStart`，所以抓全量；第一窗口因我把 `--verify` 写成单个 3（会话要求 ≥ 草稿块 8）而失败，第二窗口重跑。
- 按类（[ncu_steps.json](ncu_steps.json)）：读预取被串行化以后，head 类（含 read_ahead）3.87 ms，稠密 GEMV 2.47 ms、1.47 GB（593 GB/s），HC 0.69 ms（405 GB/s），专家 0.76 ms（537 GB/s）。这些带宽数是隔离测得的，不代表真实并发下的值。
- 低带宽 kernel（< 200 GB/s，不含 read_ahead，[ncu_lowbw_decode.json](ncu_lowbw_decode.json)）：每步 471 次、1.267 ms、65.7 MB。它们只依赖 launch 延迟和计算，在真实执行中也在主 stream 上串行，所以隔离时长大体能代表真实时长 [推断]。真实时间线上的占比需要用 nsys 对照 [待验证]。
- verify_3 那组的 994 次步段与 decode 完全相同（`ASTRAL_PROF_PHASES` 没有改变 ncu 所见的 launch 序列），verify 自己的步段（1052 / 979 次）只出现一次，没有单独汇总。

## 4. 门与建议

- 门的第一条 BLOCKED，按方案"记录结论后收手"，第 3 项不开工。
- 建议补一次很短的 NInfer 同卡测速（改用 `ninfer-serve` 走 HTTP，停生产约 20 分钟），把门补完整再决定。若用户直接接受 NInfer 自报的 3.73 ms，那么第二条指向的目标比原方案宽：除了 HC 链路的 `inject_rms`，还有 router 融合与稀疏注意力这几处低带宽 kernel。

## 运行记录

- 两个窗口：11:31:31–11:39:10 UTC、11:39:56–11:47:54 UTC，各停生产约 8 分钟。停之前请求日志已空闲 6,617 s。每个窗口结束都确认生产 active、`/v1/models` 返回 200。driver guard 共 24 次检查，全部 unchanged。见 [status.txt](status.txt)。
- 脚本：[q4_diag472.sh](../../q4_diag472.sh)（第一窗口）、[q4_diag472b.sh](../../q4_diag472b.sh)（第二窗口，补跑 N 与 K）、[q4_diag472_ncu_steps.py](../../q4_diag472_ncu_steps.py)、[q4_diag472_ncu_lowbw.py](../../q4_diag472_ncu_lowbw.py)。
