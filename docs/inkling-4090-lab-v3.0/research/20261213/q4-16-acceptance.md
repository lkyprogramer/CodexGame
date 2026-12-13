# Q4-16 总验收与交接（v3.0.415，2026-12-13）

结论：**PASS**。Qwen4-35B-A3B 在 RTX 4090 上的普通路径（不含 Loop）达到性能收敛条件，部署配置固定为 v3.0.406。Loop 路径经 LQ-R03 判定没有部署收益（v3.0.413）。

## 1. 部署配置与回滚

- 二进制 `astral-q4-805bf505`（fork 805bf50），`serve-qwen4 "$M" --draft "$D" --ctx 206848 --tmax 4096`。环境为 H18 + SD（ARENA、DRAFT q8、FLOOR 0.35）+ REUSE/TOK/DFEED/SAMPLE/PLE_WARM/OVERLAY/END 标记/DFEED_LAST + `ASTRAL_GDN_R8U=5 ASTRAL_Q4_HC_MIX64=1`（完整 env 链见 [q4_d1_probe.sh](../../tools/q4/q4_d1_probe.sh) 的 `E`）。
- 权重：dense Q8_0 + Swift overlay 130；专家为 ISTA GSQ-RCO IQ3_S 系 GGUF，常驻显存；K/V 为 FP8；草稿为 DFlash2 Q8_0。
- 回滚：去掉 `GDN_R8U=5` 和 `HC_MIX64` 两个开关，或换回二进制 `f777211e`。
- HTTP 门（HX28，[verdict](../../tools/q4/results/q4_21f_20261209/hux28_gate/verdict.txt)）：162 个请求全部通过，greedy 摘要逐位相同。

## 2. 能力表

| 项 | 状态 | 证据 |
|---|---|---|
| 上下文 ≤ 204,800（ctx 206,848），带草稿 | 合格 | 面板 4 档 × 2 轮全部完成，spec 与 plain greedy 逐 token 相同（[sum](../../tools/q4/results/q4_21f_20261209/q416_panel/sum.txt)）；显存按 capacity 预分配，账本对得上（state 2,614,918,144 B，workspace 1,075,783,680 B）。 |
| 显存余量 ≥ 4 GiB（G6） | 合格 | 部署配置，204,800 带草稿、tmax 4096、生成 512 个 token：nvidia-smi 峰值 19,954 MiB，卡总量 24,564 MiB，余 **4,610 MiB**（[STATUS](../../tools/q4/results/q4_21f_20261209/q416_mem/STATUS)，[q4_16_mem.sh](../../tools/q4/q4_16_mem.sh)）。 |
| 质量 | 合格 | H-S 量化门（E1 NLL、needle 28/28，v3.0.25x）；spec 与 plain 等价；IQ grouped selftest 601/601（v3.0.414）。 |
| HTTP 体验 | 合格 | HX28：200K 冷首个有效输出 16.3 s；后续轮次和工具续接 41–54 ms；rewrite 96–108 ms。 |
| Loop（v2.2 adapter） | 不部署 | LQ-R03：t3 的 think 只少 16% 和 9%，wall 却多 72% 到 75%。 |

## 3. 各档性能与 roofline（[sum](../../tools/q4/results/q4_21f_20261209/q416_panel/sum.txt)，CLI qwen4-spec，2 轮）

实测带宽（[membw](../../tools/q4/results/q4_21f_20261209/q416_panel/membw.txt)，[membw.cu](../../tools/q4/membw.cu)）：DRAM 读 945.9 GB/s，D2D 拷贝 931.8 GB/s。

| 档位 | prefill | prefill tok/s | plain ms/步 | spec ms/token（每轮接受数） | spec 加速 |
|---|---:|---:|---:|---:|---:|
| 8,192 | 696 ms | 11.8K | 5.10–5.29 | 4.82–4.93（0.97） | 1.06× |
| 32,768 | 2,750 ms | 11.9K | 5.18–5.23 | 3.29–3.35（2.28） | 1.57× |
| 131,072 | 11,390 ms | 11.5K | 5.55–5.66 | 3.25–3.31（2.56） | 1.71× |
| 204,800 | 18,260 ms | 11.2K | 5.84–5.98 | 3.54–3.64（2.26） | 1.65× |
| 对话 a1/a2/a3/l（D1） | 37–540 ms | — | 5.0–5.3 | 2.2/2.8/4.3/2.7 | 1.2–2.3× |

接受数随文本而变：doc_8192 这段文本每轮只接受 0.97 个 token。

- **decode**：[推断] 每步读取约 2.5 GB（活跃专家、dense、LM head，见 v3.0.409）。按 946 GB/s 算，下限约 2.6 ms/步，plain 的带宽效率短上下文约 50%，200K 约 45%。上下文从 8K 到 200K 只增加约 0.7 ms/步，主要来自 indexer 和稀疏 attention。剩下的差距在 launch 数量和小 GEMV 的效率上，只有 persistent megakernel 能系统性改善（见 §4）。
- **prefill**：每档约 11.2–11.9K tok/s，档位之间基本线性。[推断] 按约 3B 活跃参数（6 GFLOP/token）折算，约 70 TFLOP/s，而 int8 tensor core 的峰值约 660 TOPS。v3.0.295 测得 dense int8 只达到 mma 峰值的 22.5%，瓶颈没有找到。prefill 每个会话只出现一次，之后的轮次靠复用（41–130 ms）。
- CLI 的 204,800 prefill 为 18.26 s，HTTP 冷首个有效输出为 16.3 s。两者口径不同：CLI 包含草稿 feed 和 JSON 记录，HTTP 用的是 DFEED_LAST 等服务路径。以 HTTP 为准。

## 4. 收敛条件逐项

| 候选 | 估计收益 | 结论 |
|---|---|---|
| 去掉 verify 快照 | 上限为每轮 D2D 拷贝 0.23–0.32 ms，占一轮 2–3%（D2/D2b）；替代方案要逐位置写出 GDN 状态，写入量相当 | 净收益 < 3% [推断]，结案 |
| 草稿截断词表 | 净收益 ≤ 2–3%（v3.0.409） | 结案 |
| AHEAD_V 等调参 | 在噪声内（AV 冒烟） | 结案 |
| LSA 式 indexer 剪枝 | prefill ≤ 4%、decode ≤ 3%，且是理想上限（v3.0.414） | 结案 |
| 分块 GDN prefill | 约 4%，但数值会变 | 结案：需要另设近似合同，不在逐位主线上 |
| persistent megakernel | 理论 1.5–2× | DEFERRED：需要数周工程，风险高，用户要求时再开 |
| think 采样下的接受率 | 研究项 | DEFERRED |
| KV4 / 更长上下文 | — | 政策不做 |

所有估计收益 ≥ 3% 的候选都已实测结案，或写明了做不了的原因。暂定的 3% 门槛据此冻结。

## 5. 未解决项与交接

- G6 余量已补测：4,610 MiB。
- 未做：prefill 的 dense int8 效率（22.5% 峰值）瓶颈定位、megakernel、think 接受率。
- 运维：服务启停只用 `systemctl start|stop|restart openclaw-qwen38-next.service`。当前生产服务仍是 Qwen3.8，切换到 Qwen4 由用户决定。
