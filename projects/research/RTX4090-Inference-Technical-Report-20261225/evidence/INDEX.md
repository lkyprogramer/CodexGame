# 证据索引

共 516 条。来源是仓库内的原始文件；逐字摘录、备注和预测字段见同目录的 JSONL。标签为空表示 [事实]。

## Q · Qwen4 阶段（150）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| Q001 | 2026-12-04 | v3.0.169 | Qwen4-35B-A3B 主干为 40 层、hidden 2048，其中 30 层是 GDN 线性递推层，10 层是全注意力层（实际为 QSA 稀疏注意力）；词表 248,320，另有 1 层 MTP。 |  | [20261204/qwen4-review.md](../../../../ledger/research/20261204/qwen4-review.md) |
| Q002 | 2026-12-04 | v3.0.169 | 每层 256 个路由专家，每 token 激活 8 个，另有 1 个共享专家；路由是 softmax 后取 top-8 再归一化。 |  | [20261204/qwen4-review.md](../../../../ledger/research/20261204/qwen4-review.md) |
| Q003 | 2026-12-04 | v3.0.169 | QSA 每 4 个 token 压成一块，检索最多 512 块加尾部，所以可见长度不超过 2,051 时等价于稠密注意力，短提示测不到稀疏路径。 |  | [20261204/qwen4-review.md](../../../../ledger/research/20261204/qwen4-review.md) |
| Q004 | 2026-12-04 | v3.0.169 | PLE 是一张哈希 n-gram 嵌入表，128 份、每份 1,250,028 行，只在第 2 层注入；体积过大，放在主机内存按行读取。 |  | [20261204/qwen4-review.md](../../../../ledger/research/20261204/qwen4-review.md) |
| Q005 | 2026-12-04 | v3.0.169 | 按 11 个 shard 的 header 实测，参照配置 R0（专家 NVFP4、其余 BF16）文本主干需 22.14 GiB 显存，不含 MTP、视觉和 PLE 主表。 |  | [20261204/qwen4-review.md](../../../../ledger/research/20261204/qwen4-review.md) |
| Q006 | 2026-12-04 | v3.0.169 | 只有 10 层注意力有随长度增长的 K/V：BF16 下每 token 20,480 B，8K / 32K / 200K 为 160 MiB / 640 MiB / 3.9 GiB；改 FP8 减半。 |  | [20261204/qwen4-review.md](../../../../ledger/research/20261204/qwen4-review.md) |
| Q007 | 2026-12-04 | v3.0.180 | CPU 参考实现与 transformers 对照，每层输出和 logits 相对差最大 2.5e-7，稀疏注意力选中的位置完全一致。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q008 | 2026-12-04 | v3.0.181 | 全尺寸权重的 CPU 参考与 llama.cpp 在 3 条提示上逐 token NLL 差均值 0.032–0.107。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q009 | 2026-12-04 | v3.0.181 | 去掉 PLE n-gram 表后 NLL 差升到 2.0–5.5，说明这张约 20 GB 的表不能为省内存而省略。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q010 | 2026-12-05 | v3.0.183 | 最大误差统计用的 max 会跳过 NaN，可能把含 NaN 的结果判成通过；改为显式的非有限值检查。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q011 | 2026-12-05 | v3.0.192 | GPU 单 token decode 首次通过质量对照：各语料组 bits-per-byte 与 llama.cpp 相差 −0.0019 到 +0.0026。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q012 | 2026-12-05 | v3.0.192 | prefill 分块长度不变性首轮不过：T=1 时第 39 层 QSA 选中的位置只有 34.7% 相同；原因是 GEMV 按工作量换用不同 kernel，求和次序不同，约 1e-7 的差经 40 层放大。固定 kernel 选择后通过。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q013 | 2026-12-05 | v3.0.193 | 比较脚本本身有漏洞：基线文件缺失或计数全为 0 时仍判 PASS，修正后重跑。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q014 | 2026-12-06 | v3.0.196 | 首个 GPU prefill 版本（R0）通过：不同分块逐位相同，bpb 与 llama.cpp 差约 0.002，显存峰值 23,894 MiB，几乎用满 24 GiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q015 | 2026-12-06 | v3.0.202 | 首次测得各步成本：R0 普通 decode 单步 10.24 ms（约 98 tok/s），8 行 verify 29.7 ms，部分接受后回放提交 4–11.5 ms。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q016 | 2026-12-06 | v3.0.212 | 首版 DFlash2 对 plain 的倍数按实际返回 token 更正为 1.263 / 0.903 / 0.674 / 0.804（a1/a2/a3/l 四条提示），三条提示反而变慢。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q017 | 2026-12-06 | v3.0.214 | BF16 多行 GEMV 一次读权重服务多个 token：8 行 LM head 8.55 → 1.10 ms，8 行 verify 27.4 → 17.2 ms，起草 9.0 → 2.3 ms，输出逐位相同。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q018 | 2026-12-06 | v3.0.215 | 多行共享权重读取后，带草稿每 token 4.51 / 6.41 / 8.74 / 7.32 ms（a1/a2/a3/l），对 plain 为 2.091 / 1.472 / 1.079 / 1.314 倍，四条提示全部变快。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q019 | 2026-12-06 | v3.0.219 | 部分接受时改为只重算状态，不再整段回放，每 token 再快 16.1%–28.1%（四条提示，门限 3%）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q020 | 2026-12-06 | v3.0.222 | 模型自带 MTP 头作草稿，最好的深度 2 每 token 耗时仍是 DFlash2 的 1.364 倍，关闭，保留 DFlash2。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q021 | 2026-12-06 | v3.0.225 | 贪心选取移到 GPU 后，短提示 a1 带草稿 309 tok/s，无草稿 112 tok/s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q022 | 2026-12-06 | v3.0.227 | prefill 时先在 GPU 上按专家排序路由槽、再按专家计算，prefill 快约 15%（6K–12K 三条提示），decode 不变，输出逐位相同。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q023 | 2026-12-07 | v3.0.229 | P1 prefill（稠密 TF32 张量核、专家 f16 GEMM，数值不再逐位相同）比逐位路径快 1.91–1.92 倍，decode 不变。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q024 | 2026-12-07 | v3.0.229 | P1 prefill 对逐位参考 P0 的合并 NLL 之比 0.999906，95% 区间 0.999418–1.000408，看不到质量损失。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q025 | 2026-12-07 | v3.0.236 | 稠密投影由 BF16 改 Q8_0：plain decode 快 16–21%，显存峰值少 1,746 MiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q026 | 2026-12-07 | v3.0.239 | 稠密 Q8_0 对 BF16 的 NLL 比 0.99968，FP8 K/V 对 f16 为 1.00032，两项都接近中性。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q027 | 2026-12-07 | v3.0.239 | 首次跑通 204,800 token：R0 加 Q8 稠密和 FP8 KV，冷 prefill 127.3 s，plain decode 8.78 ms/token，结束时只余 918 MiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q028 | 2026-12-07 | v3.0.240 | 与当时的 Inkling 主二进制相比，Qwen4 的 prefill 慢 3.1–4.2 倍，200K 首 token 128.8 s 对 34.5 s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q029 | 2026-12-07 | v3.0.244 | 加大 prefill 分块：65,536 token 从 33.6 降到 20.1 s（分块 1,024），204,800 从 127.1 降到 89.0 s（分块 512），输出 token 不变。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q030 | 2026-12-07 | v3.0.246 | R0 首次跑通 204,800 带草稿：spec 5.28、plain 8.44 ms/token，首 token 129.78 s；同机 Inkling 为 5.57、11.72 ms 和 34.45 s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q031 | 2026-12-08 | v3.0.250 | 专家改 IQ3_S 的质量代价：完整 IQ3_S GGUF 在 llama.cpp 上，E1 NLL 是 R0 的 1.00558 倍（95% 区间 1.00349–1.00786）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q032 | 2026-12-08 | v3.0.251 | 更小的 IQ3_XXS 专家比 IQ3_S 差 0.38%，超过事先定的 0.3%，不采用。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q033 | 2026-12-08 | v3.0.254 | 底座 H-S（专家 IQ3_S）质量门通过：E1 上界 1.00886、Java 组 1.02773；200K 带草稿时显存余量由约 0.5 GiB 增到 5,300.5 MiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q034 | 2026-12-08 | v3.0.255 | IQ3_S 专家的 decode 比 NVFP4 慢 6.9%（65,536）和 2.8%（204,800），原因是整数解码指令多。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q035 | 2026-12-08 | v3.0.256 | IQ3_S 解码用位运算代替整数转浮点，kernel 19.9 → 13.8 µs，200K 带草稿每 token 5.95 → 5.21 ms，逐位相同。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q036 | 2026-12-08 | v3.0.258 | 换 IQ3_S 省出的显存让带草稿的 200K 可用分块 1,024：冷 prefill 97.7 → 57.9 s，仍余 4,664 MiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q037 | 2026-12-08 | v3.0.263 | 下一层权重提前读进 L2：plain decode 每 token −13.5%（短提示）/ −12.8%（65,536），输出相同；对 verify 没有收益。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q038 | 2026-12-08 | v3.0.265 | 草稿置信度低于 0.35 就截断：带草稿每 token −10% 到 −25%，输出不变。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q039 | 2026-12-08 | v3.0.266 | 同会话前缀复用：续写只算新增 token，1.1 s 对冷算 10–12 s；回退到检查点 23.8 s 对冷启动 59.6 s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q040 | 2026-12-08 | v3.0.271 | 小 kernel 改写：H-S 的 200K 带草稿每 token 4.714 → 4.523 ms，plain 再快 5–7%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q041 | 2026-12-08 | v3.0.275 | 用 CUDA Graph 提交整步 kernel：plain −8% 到 −12%，投机 −2% 到 −7%，输出不变。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q042 | 2026-12-09 | v3.0.283 | P2 prefill 门首次不过：评分段显存不足、余量低于 4 GiB、单条提示的带草稿比较受接受率干扰；瘦身缓冲并改用同轮对照后（P2b）才通过。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q043 | 2026-12-09 | v3.0.284 | P2b：注意力、indexer、GDN、稠密和专家共八项 prefill 改写合计，204,800 冷 prefill 54.7 → 31.3 s，E1 1.00662。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q044 | 2026-12-09 | v3.0.285 | 会话回退后 indexer 的块 key 可能被污染：checkpoint 没有保存未满块的原始 key，已修复。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q045 | 2026-12-09 | v3.0.287 | P3：分块之间重叠上传等三项，204,800 冷 prefill 31.3 → 29.5 s（−5.8%）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q046 | 2026-12-09 | v3.0.290 | P4：稠密与 IQ 专家改用 int8 张量核，204,800 冷 prefill 29.5 → 26.2 s（−11.4%），E1 1.00675。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q047 | 2026-12-09 | v3.0.294 | P5b：BF16 小网格 tile 与稀疏注意力分 4 段，204,800 冷 prefill 26.1 → 24.0 s（−8.2%）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q048 | 2026-12-10 | v3.0.298 | P6b：工作区复用后分块加到 4,096，204,800 冷 prefill 23.06 s（−4.0%）；投机每轮慢 1.9%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q049 | 2026-12-10 | v3.0.299 | ncu 指令级剖析定位 prefill 瓶颈：IQ 专家的原始权重读取 68% 是多余的，稠密 int8 受 barrier 和不合并读取限制，GDN 受共享内存端口限制；随后九项改写都据此设计。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q050 | 2026-12-10 | v3.0.310 | P7：按 ncu 瓶颈做的九项逐位改写合计，204,800 冷 prefill 23.30 → 20.06 s（−13.9%）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q051 | 2026-12-10 | v3.0.315 | 稠密 int8 GEMM 按 64 字节行段读取，是 P8 里最大的单项：204,800 −3.1% / −3.4%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q052 | 2026-12-10 | v3.0.318 | P8：再六项逐位改写，204,800 冷 prefill 20.05 → 18.48 s，131,072 −6.8%，32,768 −5.3%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q053 | 2026-12-10 | v3.0.324 | P9、P10 后 204,800 冷 prefill 为 17.76 s；P10 只改稀疏注意力的 V 排列（18.18 → 17.76 s）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q054 | 2026-12-11 | v3.0.330 | 分块加到 8,192 能让 204,800 再快约 4%，但带草稿只余 2,914.5 MiB，低于当时的 4 GiB 余量规则。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q055 | 2026-12-11 | v3.0.332 | P12 是这一系列的最后一步，204,800 冷 prefill 17,486 ms（−0.5%）；从 P2b 前的 54.7 s 起共约 3.1 倍。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q056 | 2026-12-11 | v3.0.334 | 更宽的稠密 tile 因寄存器溢出反而慢 0.7–1.7%，放弃。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q057 | 2026-12-11 | v3.0.340 | 第一次用真实流式客户端测（HTTP 门 HX1）就暴露缺口：200K 冷请求首个有效输出 19.2–19.3 s，改写或追问同样要 19.1–19.3 s，前缀没有复用。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q058 | 2026-12-11 | v3.0.344 | 每 8,192 token 存一份主机检查点（REUSE_CK）：200K 改写后的首个有效输出 19,149 → 1,138 ms，32K 2,933 → 832 ms，16 组答案与冷算相同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q059 | 2026-12-11 | v3.0.347 | 缓存长文本的分词结果后，200K 追加工具结果的首个有效输出 379 → 53 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q060 | 2026-12-12 | v3.0.360 | 在每次提示末尾再存一个检查点：增长型会话改写最后一段，200K 663 → 89 ms，32K 1,031 → 116 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q061 | 2026-12-12 | v3.0.363 | 采样候选改在 GPU 上找，主机只读几百个值：思考加采样的 decode 约 7.3 → 6.0 ms/token，同一 seed 下输出与主机路径逐字相同（126/126）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q062 | 2026-12-12 | v3.0.366 | 采样请求也走投机解码（按目标概率接受，拒绝时从剩余分布抽样），decode 5.98 → 5.22 ms/token，输出分布不变。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q063 | 2026-12-12 | v3.0.372 | 启动时把主机内存里的 PLE 表读进页缓存：重启后新文本的 prefill 108.4 → 83.1 µs/token，启动多约 9 s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q064 | 2026-12-12 | v3.0.376 | 把 130 个注意力投影换成 Swift 微调版：思考 token 减少 24%（28 题面板），通过数 219 对 220（共 224）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q065 | 2026-12-12 | v3.0.378 | 更难的 36 题面板上 Swift 与原注意力通过数 260 对 264（共 288），差别不显著，保留 Swift。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q066 | 2026-12-12 | v3.0.383 | 在离提示末尾 256 token 处再存一个检查点：改写提问的首个有效输出 200K 667 → 290 ms，32K 594 → 264 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q067 | 2026-12-12 | v3.0.391 | ≥64K 的 prefill 允许在末尾内部切开一次 launch，200K 改写提问 292 → 108 ms；冷请求多约 72 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q068 | 2026-12-12 | v3.0.393 | IQ3_S 专家对 NVFP4 参照：30 道不封顶难题，思考模式都是 222/240，贪心 27 对 24，没有可测的质量代价。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q069 | 2026-12-13 | v3.0.405 | GDN 递推预取下一块并用双缓冲：4,096 token 的 kernel 1,060 → 864 µs（−18.5%），逐位相同；与 HC_MIX64 合用使 204,800 冷 prefill −2.4%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q070 | 2026-12-13 | v3.0.406 | GDN 双缓冲递推加 HC 64 行 mix 上线后，200K 冷请求首个有效输出 16,691 → 16,332 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q071 | 2026-12-13 | v3.0.408 | 投机每轮的 kernel 外空隙更正为约 0.1–1 ms；原先认为的 1.7–2.3 ms（15–20%）大部分是 nsys 逐节点追踪的开销。 | [推断] | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q072 | 2026-12-13 | v3.0.413 | 循环 adapter（同一层组多跑几遍）T3 的思考 token 只少 16% 和 9%，每 token 慢约 1.9 倍，总用时反而多 72%–75%，准确率略低。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q073 | 2026-12-13 | v3.0.415 | 首次上线前的验收（CLI，单路）：200K 冷 prefill 18.26 s、plain 5.84–5.98 ms/步、带草稿 3.54–3.64 ms/token。 |  | [20261213/q4-16-acceptance.md](../../../../ledger/research/20261213/q4-16-acceptance.md) |
| Q074 | 2026-12-13 | v3.0.415 | 同一验收中 32K：冷 prefill 2.75 s、plain 5.18–5.23 ms/步、带草稿 3.29–3.35 ms/token。 |  | [20261213/q4-16-acceptance.md](../../../../ledger/research/20261213/q4-16-acceptance.md) |
| Q075 | 2026-12-13 | v3.0.415 | 部署配置（专家 IQ3_S、稠密 Q8_0、FP8 KV、草稿 Q8_0）204,800 带草稿时显存峰值 19,954 MiB，余 4,610 MiB。 |  | [20261213/q4-16-acceptance.md](../../../../ledger/research/20261213/q4-16-acceptance.md) |
| Q076 | 2026-12-13 | v3.0.416 | 2026-12-13 首次上线：生产由 Strata Qwen3.8 换成自研引擎上的 Qwen4，启动 44 s，常驻显存 20,062 MiB，200K 冷请求首个有效输出 16.24 s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q077 | 2026-12-13 | v3.0.417 | 会话停放：被子代理打断的 196K 主会话 73–83 ms 恢复，之前要冷算 16.3 s（生产实测 150K 会话被打断后首个输出 35 ms 变 12.2 s）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q078 | 2026-12-13 | v3.0.420 | L 阶段起点：200K 的 verify 在宽度 1 / 4 / 8 为 6.12 / 9.62 / 13.57 ms，每多一行加 1.06 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q079 | 2026-12-13 | v3.0.421 | 专家 GEMV 每个 warp 算多行、索引分段 top-k：200K plain 5.85 → 5.48 ms/token，带草稿 256 token 943 → 872 ms，逐位相同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q080 | 2026-12-13 | v3.0.422 | 草稿只算 65,536 个常用词的 LM head 并改写注意力，每轮起草 1.58 → 1.00 ms，输出不变；32K 词表接受率下降，抵掉收益。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q081 | 2026-12-13 | v3.0.423 | 上线后第一次 decode 更新（HX29）：HTTP 贪心 decode 32K 快约 10%、200K 快约 20%，54 对输出全同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q082 | 2026-12-13 | v3.0.424 | 层内互不依赖的工作放到第二条 stream，decode 再快约 3%，输出逐位相同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q083 | 2026-12-13 | v3.0.424 | 自建题集定标：生产配置贪心 362/420（86%），思考 96/105；思考跑两遍 105 题逐字相同。之后所有 B 类改动用它做配对质量门。 |  | [q4_e_cal_20261213/README.md](../../../../ledger/tools/q4/results/q4_e_cal_20261213/README.md) |
| Q084 | 2026-12-13 | v3.0.425 | 专家激活量化成 int8（数值会变，B 类）：质量门 352 对 350、96 对 96，HTTP decode 32K −2.8%、200K −7.6%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q085 | 2026-12-14 | v3.0.426 | L2 权重预读只用于宽度 ≤3 的 verify：带草稿 8K 快 3.7%、200K 快 1.3%；宽度 ≥4 预读反而慢 1–6%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q086 | 2026-12-14 | v3.0.428 | LM head 混合量化：草稿词表的 65,536 行留 Q8_0，其余 182,751 行用 NVFP4 张量核，带草稿每 token 200K −7.2%，8K −3.4% 到 −6.0%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q087 | 2026-12-14 | v3.0.431 | prefill 的 HC 残差流改存 f16：HTTP 冷 prefill 200K 17.05 → 16.49 s（−3.3%），32K −4.6%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q088 | 2026-12-14 | v3.0.435 | 稠密权重压到 6 位通过质量门（greedy 356 对 356，think 94 → 96）；5 位不通过（greedy 345，think 90）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q089 | 2026-12-14 | v3.0.435 | 稠密权重 6 位打包：显存少 360 MB，plain decode 8K −9.4%、32K −6.9%、200K −6% 到 −8%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q090 | 2026-12-15 | v3.0.436 | 专家 IQ3_S 解码 kernel 瓶颈是整数指令而不是带宽；减少指令后宽度 4 / 8 快 8.4% / 13%，HTTP 每轮 −2.5%，逐位相同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q091 | 2026-12-15 | v3.0.437 | 让宽 verify 共用 prefill 的 HC 张量核：宽度 7–8 快 1.5–2.8%，但宽度 2–3 慢 4–7%，且 spec 输出与 plain 不同，关闭。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q092 | 2026-12-15 | v3.0.438 | verify 前的状态快照由 61 次小拷贝改为一次批量拷贝，每轮 decode 快 1.7%，200K 快 3.5%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q093 | 2026-12-15 | v3.0.442 | 宽 verify 的 6 位稠密矩阵改走张量核：宽度 8 verify 200K 11.25 → 10.69 ms，配对 spec decode −5.4%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q094 | 2026-12-15 | v3.0.444 | 宽 verify 的 HC mix 改走张量核：宽度 8 verify 200K 10.58 → 10.06 ms，配对 spec decode −6.0%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q095 | 2026-12-15 | v3.0.445 | v3.0.442–445 四步张量核改动累计：宽度 8 verify 200K 11.25 → 9.77 ms，8K 10.76 → 9.25 ms。 | [推断] | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q096 | 2026-12-15 | v3.0.446 | 继续改写 6 位张量核的访存（v3.0.446–447 三次尝试）都更慢，撤下。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q097 | 2026-12-15 | v3.0.449 | 200K 冷 prefill 的 kernel 时间 15,793 ms，比一天前的 15,754 ms 没有变化；最大项是稠密 Q8 3.0 s 和专家 2.8 s。 |  | [w60/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w60/README.md) |
| Q098 | 2026-12-16 | v3.0.450 | adapter 只跑一遍时本应与原模型相同，在生产环境下却有 24/28 条不同，原因是 16 位残差流只在非循环计划上开启；关掉后 28/28 相同。 |  | [q4_q_20261216/README.md](../../../../ledger/tools/q4/results/q4_q_20261216/README.md) |
| Q099 | 2026-12-16 | v3.0.451 | 新题集上按等算力比较，部署配置 659 tok/s，循环 T3 约 121 tok/s，准确率没有提高，adapter 线停止。 |  | [q4_q_20261216/README.md](../../../../ledger/tools/q4/results/q4_q_20261216/README.md) |
| Q100 | 2026-12-16 | v3.0.452 | 把整步合成持久 kernel 以省去 kernel 边界：去同步部分的收益上限约 3.5%，低于 10% 的立项线，不做。 | [推断] | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| Q101 | 2026-12-16 | v3.0.454 | 用真实 agent（pi）跑编码任务采集：服务端实际计算的 token 有 96.8–96.9% 是新内容，重复计算只占约 3%，继续优化复用没有空间。 |  | [q4_pa_20261216/README.md](../../../../ledger/tools/q4/results/q4_pa_20261216/README.md) |
| Q102 | 2026-12-16 | v3.0.454 | agent 用贪心解码时 52 个任务失败 2 个（工具调用循环、思考写满），占该轮总用时 62%；改用发布方推荐采样后 39 个任务 0 失败，每 token 慢 11–15%。 |  | [q4_pa_20261216/README.md](../../../../ledger/tools/q4/results/q4_pa_20261216/README.md) |
| Q103 | 2026-12-16 | v3.0.455 | 提示查找式草稿（lookup）用于长上下文任务：decode 每 token 2.966 → 2.758 ms，墙钟按等量输出 +3.8%。 |  | [q4_p0_20261216/README.md](../../../../ledger/tools/q4/results/q4_p0_20261216/README.md) |
| Q104 | 2026-12-16 | v3.0.456 | 增加 Responses 接口供 Codex 客户端使用：真实流量 2,983 个工具调用用新旧解析器结果逐个相同，会话内续写复用 97.6–99.9%。 |  | [q4_rs_20261216/README.md](../../../../ledger/tools/q4/results/q4_rs_20261216/README.md) |
| Q105 | 2026-12-17 | v3.0.461 | 停放会话再加主机内存层：子代理恢复中位数 135 ms，冷算 1,595 ms；8K 以上冷算由 17 次降到 7 次。 |  | [q4_hp_20261217/README.md](../../../../ledger/tools/q4/results/q4_hp_20261217/README.md) |
| Q106 | 2026-12-17 | v3.0.462 | 调度分档：2K 交互请求遇到 60K 冷后台请求时，首字 0.228–0.259 s，只多 0.05–0.06 s；不分档时要等 3.39–3.55 s。 |  | [q4_sched_20261217/README.md](../../../../ledger/tools/q4/results/q4_sched_20261217/README.md) |
| Q107 | 2026-12-17 | v3.0.463 | 共享前缀池：新会话复用公共系统提示，首字 0.92 s 降到 0.17 s（复用 10,392 token）。 |  | [q4_pool_20261217/README.md](../../../../ledger/tools/q4/results/q4_pool_20261217/README.md) |
| Q108 | 2026-12-18 | v3.0.465 | 思考预算默认 16,384 token：实验室采样运行最长思考 9,202 token，预算只截断失控的情形，10 次强制收尾都正常结束。 |  | [q4_tb_20261218/README.md](../../../../ledger/tools/q4/results/q4_tb_20261218/README.md) |
| Q109 | 2026-12-18 | v3.0.469 | 2026-12-18 的 HTTP 基准：带草稿 32K 297、200K 274 tok/s，冷请求首个有效输出 2.50 / 16.19 s；主会话续写首字 86–99 ms。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q110 | 2026-12-18 | v3.0.470 | plain decode 的公开数字更正为 8K 228–233 tok/s、200K 206 tok/s，带宽效率 68–70% / 67%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| Q111 | 2026-12-18 | v3.0.470 | 服务路径无草稿 decode：8K 上下文每步 4.285–4.392 ms（三种文本），200K 4.849 ms。 |  | [q4_limit_gap_20261218/README.md](../../../../ledger/tools/q4/results/q4_limit_gap_20261218/README.md) |
| Q112 | 2026-12-18 | v3.0.470 | 生产请求日志：两段时期真实 decode 311 和 290 tok/s，每轮 7.93 / 8.73 ms。 |  | [q4_limit_gap_20261218/README.md](../../../../ledger/tools/q4/results/q4_limit_gap_20261218/README.md) |
| Q113 | 2026-12-18 | v3.0.470 | 外部自报：Seppia 在 4090 上 plain 253.7 tok/s（短）/ 229.2（224K），prefill 16K 19,723 tok/s。 |  | [q4_limit_gap_20261218/README.md](../../../../ledger/tools/q4/results/q4_limit_gap_20261218/README.md) |
| Q114 | 2026-12-18 | v3.0.473 | 同卡实测 NInfer：8K 上下文 plain 每步 3.785 ms（264.2 tok/s），比我们快 13.3%（取我们较快一次）到 16.9%（取平均）。 |  | [q4_diag_ninfer_20261218/README.md](../../../../ledger/tools/q4/results/q4_diag_ninfer_20261218/README.md) |
| Q115 | 2026-12-18 | v3.0.474 | 减少 launch 数量的收益很小：每步少 80 次 launch 只省 30–60 µs，融合路线收益重估 0.15–0.2 ms，暂停。 |  | [q4_w474_20261218/README.md](../../../../ledger/tools/q4/results/q4_w474_20261218/README.md) |
| Q116 | 2026-12-18 | v3.0.475 | NInfer 每步读 2.340 GB 权重，比我们少 12%，差额几乎全在 HC 超连接矩阵。 |  | [q4_dig475_20261218/README.md](../../../../ledger/tools/q4/results/q4_dig475_20261218/README.md) |
| Q117 | 2026-12-18 | v3.0.476 | 单条文本上看到的接受率 1.88 → 3.28 换到 549 个请求后消失：greedy 420 题每轮比值 0.994（区间 0.981–1.007）。 |  | [q4_a0_20261218/README.md](../../../../ledger/tools/q4/results/q4_a0_20261218/README.md) |
| Q118 | 2026-12-18 | v3.0.478 | GDN 与注意力输出投影的多行 kernel 流水化（V1）：服务器每轮 8.807 → 8.579 ms，−2.6%（区间 0.9738–0.9745）。 |  | [q4_v1_20261218/README.md](../../../../ledger/tools/q4/results/q4_v1_20261218/README.md) |
| Q119 | 2026-12-19 | v3.0.480 | 对照模型 Muse Glimmer 1.5 每步 decode 读 14.92 GB 权重，约为 Qwen4（2.666 GB）的 5.6 倍，无草稿速度上限因此低得多。 |  | [glimmer_plan_20261219/README.md](../../../../ledger/tools/q4/results/glimmer_plan_20261219/README.md) |
| Q120 | 2026-12-19 | v3.0.482 | 同一批 agent 任务，Glimmer 用时 1,409 s，Qwen4 454 s，约 3.1 倍。 |  | [glimmer_g2_20261219/README.md](../../../../ledger/tools/q4/results/glimmer_g2_20261219/README.md) |
| Q121 | 2026-12-19 | v3.0.483 | 72 题任务集上 Glimmer 高思考档 65/72，Qwen4 57/72，差 11.1 点；补上漏查的数据库题后差距区间含 0。 |  | [glimmer_g3_20261219/README.md](../../../../ledger/tools/q4/results/glimmer_g3_20261219/README.md) |
| Q122 | 2026-12-20 | v3.0.484 | 两边都用最高思考档重跑：Glimmer 66/72，Qwen4 64/72，差 2.8 点（区间 [−9.7, 15.3]）；每个成功任务用时 Glimmer 363 s、Qwen4 291 s，保留 Qwen4。 |  | [glimmer_xhigh_20261220/README.md](../../../../ledger/tools/q4/results/glimmer_xhigh_20261220/README.md) |
| Q123 | 2026-12-21 | v3.0.487 | HC 张量核再改写（V2）每轮只省 0.033 ms，低于 0.1 ms 停止线，关闭。 |  | [q4_v2_20261221/README.md](../../../../ledger/tools/q4/results/q4_v2_20261221/README.md) |
| Q124 | 2026-12-21 | v3.0.488 | 专家 kernel 再改写（V3）：对每个形状和宽度都取最快写法，加权后每轮也只省 0.066 ms，低于 0.1 ms 停止线，关闭。 |  | [q4_v3_20261221/README.md](../../../../ledger/tools/q4/results/q4_v3_20261221/README.md) |
| Q125 | 2026-12-21 | v3.0.490 | 主机采样改为只在候选里排序（S4-a）：每轮 7,989.8 → 7,824.6 µs，−2.07%（区间 [0.9779, 0.9808]），输出逐位相同。 |  | [q4_s4a_20261221/README.md](../../../../ledger/tools/q4/results/q4_s4a_20261221/README.md) |
| Q126 | 2026-12-21 | v3.0.491 | 替换二进制的上线停机 46 s；12-18 之后的历次上线都在 45–51 s。 |  | [q4_s4a_deploy_20261221/README.md](../../../../ledger/tools/q4/results/q4_s4a_deploy_20261221/README.md) |
| Q127 | 2026-12-22 | v3.0.492 | 逐行代码审查：六项 P0 正确性问题（队列上限、工具调用、stop、会话切换、HTTP 输入限制、矩阵布局检查）全部修复；五项 P1 性能设想逐个测完，没有一项达到开工条件。 |  | [q4_p0p1_20261222/README.md](../../../../ledger/tools/q4/results/q4_p0p1_20261222/README.md) |
| Q128 | 2026-12-22 | v3.0.493 | P0 修复版上线：每轮耗时为旧版的 0.9981（25,416 轮，门限 1.01），没有性能代价，停机 46 s。 |  | [q4_p0_deploy_20261222/README.md](../../../../ledger/tools/q4/results/q4_p0_deploy_20261222/README.md) |
| Q129 | 2026-12-22 | v3.0.494 | 可行性测量：一次 verify 里混合多个会话的行，总行数相同时只贵 3%–5%；超过 8 行成本跳到 22.3–23.2 ms。 |  | [q4_c0_20261222/README.md](../../../../ledger/tools/q4/results/q4_c0_20261222/README.md) |
| Q130 | 2026-12-22 | v3.0.495 | 统一 KV 块池：停放并切换会话由 15–46 ms 降到 0.6–0.9 ms，因为块不再搬动。 |  | [q4_kv1_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv1_20261222/README.md) |
| Q131 | 2026-12-22 | v3.0.497 | 最多 4 个会话轮流 decode：旁边有 1 / 2 / 3 个后台会话时，主会话速度是单独运行的 0.650 / 0.643 / 0.634。 |  | [q4_kv2_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv2_20261222/README.md) |
| Q132 | 2026-12-23 | v3.0.499 | 会话合进同一次 verify 后，主会话速度升到单独运行的 0.91 / 0.81 / 0.82，轮流 decode 时为 0.65 / 0.64 / 0.63。 |  | [q4_kv3_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv3_20261222/README.md) |
| Q133 | 2026-12-23 | v3.0.499 | 合批 verify 的质量检查：208 题通过 181 对 183（不合批），差异在噪声内。 |  | [q4_kv3_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv3_20261222/README.md) |
| Q134 | 2026-12-23 | v3.0.499 | 用自己的日志微调草稿模型并与合批一起上线：12-22 的 174 个真实请求 decode 每 token 3.106 → 2.555 ms，−17.7%。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| Q135 | 2026-12-23 | v3.0.499 | 换一类任务（12-20 的 Pi 重放集，102 个请求），微调草稿每轮耗时只 −3.6%（区间 −8.3% 到 +1.2%，含 0），草稿轮 −6.1%。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| Q136 | 2026-12-23 | v3.0.499 | 草稿微调第一版得到“每轮 +34%”是数据泄漏：按会话随机留出，但留出会话的首条消息与训练会话几乎都重复；改为按日期和来源隔开后作废。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| Q137 | 2026-12-23 | v3.0.499 | 2026-12-22 做合批与草稿微调实验时停生产 26 次，合计约 6 小时 20 分钟，都在请求空闲 120 s 以上时停。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| Q138 | 2026-12-24 | v3.0.506 | 安全修复：关掉多会话时，后台请求中途让出后续写会用到别的会话的 K/V，复现 3/3 答出另一份文档里的内容，修复后 0/3；另修两处会使引擎线程崩溃的旧下标。 |  | [q4_secfix_20261224/README.md](../../../../ledger/tools/q4/results/q4_secfix_20261224/README.md) |
| Q139 | 2026-12-24 | v3.0.507 | 草稿按最近流量再训并压到六位，连同小核合并等改动：12-23、12-24 的 360 个请求每 token 为原来的 0.911（区间 0.894–0.927），每轮留下的草稿 1.958 → 2.088。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| Q140 | 2026-12-24 | v3.0.507 | 草稿由八位压到六位，留出文本每轮 3.648 → 3.646 token，几乎不变；一次起草中位数 1.05 → 0.70 ms。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| Q141 | 2026-12-24 | v3.0.507 | 公共前缀改存两个相近终点里的前一个（工具定义之后、带工作目录的系统消息之前）：360 个请求里找不到可复用前缀的由 111 个降到 8 个，这类新会话首 token 中位数 277 → 78 ms。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| Q142 | 2026-12-24 | v3.0.507 | 用分块判断决定草稿长度（BLOCK_JUDGE）离线扫 36 种设置，最好 +1.20%，低于 1.5% 的立项线，关闭。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| Q143 | 2026-12-24 | v3.0.508 | 上线脚本首次执行因注释里的百分号被 Python 当成格式符而失败，自动回滚到旧版本，修好后重新部署成功；此前生产按用户指示停了约 9 小时 15 分做实验，换版本再停 50 s。 |  | [q4_n24_deploy_20261224/README.md](../../../../ledger/tools/q4/results/q4_n24_deploy_20261224/README.md) |
| Q144 | 2026-12-24 |  | 草稿重训的收益依赖数据新鲜度：加入同几天的会话再快 1.7%，只用更早的数据 0.5%；因此定为每周检查、按条件触发重训。 |  | [retrain/README.md](../../../../ledger/tools/q4/retrain/README.md) |
| Q145 | 2026-12-25 | v3.0.509 | 调度与 KV 池的随机测试：3,000 个种子、487,286 个请求、198,196 次故障注入，没有状态串用或泄漏。 |  | [q4_gov1_20261225/README.md](../../../../ledger/tools/q4/results/q4_gov1_20261225/README.md) |
| Q146 | 2026-12-25 | v3.0.510 | 120 个环境变量收成一个预设参数（114 个值）加 6 个路径变量，避免漏设开关。 |  | [q4_gov2_20261225/README.md](../../../../ledger/tools/q4/results/q4_gov2_20261225/README.md) |
| Q147 | 2026-12-25 | v3.0.511 | 删除 28 个没有收益的可选 kernel 变体，减少约 3,300 行代码，三个主要 GPU 模块 321 个函数反汇编前后相同。 |  | [q4_gov3_20261225/README.md](../../../../ledger/tools/q4/results/q4_gov3_20261225/README.md) |
| Q148 | 2026-12-25 | v3.0.512 | 治理版（预设加文件拆分）上线，中断 51 s，检查全部通过。 |  | [q4_gov_deploy_20261225/README.md](../../../../ledger/tools/q4/results/q4_gov_deploy_20261225/README.md) |
| Q149 | 2026-12-25 | v3.0.513 | 安全扫描余下 20 项处理完：19 项修复、1 项缓解，整段输出逐位相同，耗时约慢 0.09%。 |  | [q4_sec_20261225/README.md](../../../../ledger/tools/q4/results/q4_sec_20261225/README.md) |
| Q150 | 2026-12-25 | v3.0.514 | 前缀缓存可按 cache_salt 隔离：同一 salt 复用 8,192 token，换一个或不带都不复用；默认所有客户端仍共用。 |  | [q4_sec_deploy_20261225/README.md](../../../../ledger/tools/q4/results/q4_sec_deploy_20261225/README.md) |

## I · Inkling 阶段与循环模型（138）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| I001 | 2026-11-26 | v3.0 | Inkling-2-Mini 有 24 个物理层：prelude 第 0–5 层、core 第 6–17 层跑 3 遍、coda 第 18–23 层，每个 token 共 48 次层访问。 |  | [docs/01_model.md](../../../../ledger/docs/01_model.md) |
| I002 | 2026-11-26 | v3.0.7 | 每遍 core 都从 prelude 的输出重新开始，第二遍起只通过 controller 读取上一遍的消息，不是把上一遍的残差直接往下传；各遍的 KV 和卷积历史分开存放。 |  | [docs/06_loop_research.md](../../../../ledger/docs/06_loop_research.md) |
| I003 | 2026-11-26 | v3.0.7 | 消息门的 gain 和 forget 都是 tanh，取值可正可负，keep = 1 − forget 可以大于 1，不能读成“保留比例”。 |  | [docs/06_loop_research.md](../../../../ledger/docs/06_loop_research.md) |
| I004 | 2026-11-26 | v3.0.12 | trace 探针（80 个位置）中，core 三遍残差流的最大坐标多为第 2027 维，占比依次为 64% / 95% / 88%；forget 多为负，controller 多数情况是放大而不是遗忘。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I005 | 2026-11-27 | v3.0.17 | 主模型 A1（UD-Q4_K_XL GGUF，17.63 GB）是混合精度：NVFP4 专家矩阵 11.47 GB，Q8_0 6.00 GB（注意力、LM head、词嵌入和 8 个专家矩阵）。 |  | [docs/01_model.md](../../../../ledger/docs/01_model.md) |
| I006 | 2026-11-27 | v3.0.15 | f16 KV 的占用：滑窗层固定 480 MiB，全局层每 token 32 KiB；32K 上下文共 1.47 GiB，128K 共 4.47 GiB。 |  | [docs/01_model.md](../../../../ledger/docs/01_model.md) |
| I007 | 2026-11-27 | v3.0.15 | 不开草稿、f16 KV 的实测显存峰值：16K 19,674 MiB，32K 20,190，64K 21,220，128K 23,280 MiB。 |  | [docs/01_model.md](../../../../ledger/docs/01_model.md) |
| I008 | 2026-11-26 | v3.0.7 | A4（TML-d24-varloop-research）与正式版结构相同，但中训练后段按 1:2:6:2:1 抽样 1–5 遍，再以 3 遍做 post-training；A1 固定三遍。 |  | [docs/01_model.md](../../../../ledger/docs/01_model.md) |
| I009 | 2026-11-26 | v3.0.13 | A1 截断遍数后明显退化：c512 × 8 语料上 PPL 在 R = 1 / 2 / 3 时为 6.81 / 6.38 / 3.54，R = 2 对 R = 3 的 KL 均值 0.596。 |  | [results/report.txt](../../../../ledger/tools/t18/results/report.txt) |
| I010 | 2026-11-26 | v3.0.13 | A4 随遍数平滑变化：同一语料上 PPL 在 R = 1 / 2 / 3 / 5 时为 3.667 / 3.626 / 3.563 / 3.543，R = 2 对 R = 3 的 KL 均值 0.021。 |  | [results/report.txt](../../../../ledger/tools/t18/results/report.txt) |
| I011 | 2026-11-28 | v3.0.20 | A4 每减一遍的 decode 收益：R = 1 / 2 / 3 无草稿为 272.7 / 184.5 / 139.3 tok/s；R = 2 仍慢于 A4 三遍加 DSpark 的 200.2 tok/s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I012 | 2026-11-28 | v3.0.20 | 全局层的远历史注意力分散：128K 处按 64 token 分块，即使用 oracle 选块保留一半，漏失质量均值 0.016、最大 0.37，块稀疏不可行。 |  | [results/summary.txt](../../../../ledger/tools/t28/results/summary.txt) |
| I013 | 2026-11-26 | v3.0 | 选择 Astral fork 做底座：Rust 主机加手写 CUDA，整条前向集中在一个文件里，改遍数、加探针、换 KV 布局都是普通代码修改。 |  | [docs/03_engine_landscape.md](../../../../ledger/docs/03_engine_landscape.md) |
| I014 | 2026-11-26 | v3.0 | Astral 作者在 H100 PCIe 上报告无草稿 172 tok/s、带 DSpark 233 tok/s，vLLM 为 130 / 210；作者没有在 sm_89 上测过。 |  | [docs/03_engine_landscape.md](../../../../ledger/docs/03_engine_landscape.md) |
| I015 | 2026-11-26 | v3.0 | Strata 在 Inkling 阶段只列为可选业务对照，没有做同口径实测；仓库里 Strata 和 NInfer 的实测都属于 Qwen4 阶段。 |  | [docs/03_engine_landscape.md](../../../../ledger/docs/03_engine_landscape.md) |
| I016 | 2026-11-26 | v3.0.5 | T14 同 GGUF 配对测量（32 个提示 × 5 轮，512 token，单请求）：Astral 无草稿 143.1 tok/s，llama.cpp 74.7 tok/s，配对比 1.92 倍，G3 门 1.5 倍通过。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I017 | 2026-11-26 | v3.0.7 | v3.0 写的“每 token 约 3 GB → 带宽上限约 330 tok/s”算术不自洽，改为待测假设。 |  | [docs/00_plan.md](../../../../ledger/docs/00_plan.md) |
| I018 | 2026-11-27 | v3.0.15 | 上下文上限从 8,192 提到 132,096（不开草稿）、73,728（开 DSpark）；代价是 1K / 7K 的 decode 慢 0.6% / 0.7%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I019 | 2026-11-26 | v3.0.3 | 移植初期 4 项 MXFP4 自检失败的根因是跨 stream 同步缺陷：清零和上传走默认 stream，kernel 可能读到没传完的数据；修复后连续 3 次 80/80。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I020 | 2026-11-26 | v3.0.3 | W1 语料上 Astral 逐 token 对 llama.cpp 的 KL 均值 0.00180（门 0.005），低于 llama.cpp 自身 ub512 对 ub1 的 0.00201。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I021 | 2026-11-26 | v3.0.4 | 最初的 V7 门（全词表最大差 ≤ 1.0 logit）比参考实现自身噪声还严：llama.cpp 批量对逐 token 就有 19.4% 的位置超过 1.0。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I022 | 2026-11-26 | v3.0.8 | 先冻结规则再看结果的 V7 num-2 在 A、B 两组都判 FAIL（A 组唯一超限位置 max_near 6.31，限 3.13）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I023 | 2026-11-26 | v3.0.9 | Astral prefill 两次运行不逐位一致，根因是两条 split-K 路径的 float atomicAdd；改为固定顺序归约后 24/24 逐位相同，16 token prefill 代价 +2.5%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I024 | 2026-11-26 | v3.0.10 | num-3 在全新保留集 C（80 个位置）上通过：Astral prefill 对 step 的差异为 llama.cpp 自身形状差异的 0.36–0.87 倍，argmax 0 处不同。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I025 | 2026-11-26 | v3.0.11 | 长文档 64 个边界位置按 num-3 判 FAIL，超限只来自 4 个双峰分岔位置，llama.cpp 自身也会翻转；结果照实保留，D 组固定作回归。 |  | [docs/05_validation.md](../../../../ledger/docs/05_validation.md) |
| I026 | 2026-11-26 | v3.0.12 | 只读 trace 探针开与关、图执行与逐步执行都逐位一致；主机按 kernel 公式重算，注意力输出最大相对误差 1.05e-6。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I027 | 2026-11-27 | v3.0.18 | T16 第 1 轮把 decode 改走 dp4a，得到 156.6 tok/s，但 T20 B 组 decode 的 num-3 判 FAIL（kl.max 比值 3.55，限 2），已撤回，无草稿回到 142.0 tok/s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I028 | 2026-11-28 | v3.0.20 | 长文门 num-4L 在独立 E 集（6 份文档，42,171 个密集位置）上通过，但它判不出已撤回的 dp4a（均值比 1.01），只能抓大偏差。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I029 | 2026-11-28 | v3.0.27 | T45 让 decode 一步按“只有一行的 verify”执行，48 个 slot 逐位相同，投机输出与普通贪心 512/512 相同（旧路径 teacher-forced 分歧 8 处）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I030 | 2026-11-29 | v3.0.34 | T50 加入引擎内采样（同位置固定随机数）：两组采样参数下，plain、DSpark 各 k、自适应和 DFlash2 的 256 个 token 全部相同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I031 | 2026-11-28 | v3.0.28 | 全局 KV 改 FP8（KV8）后，128K 处对 f16 的 KL 均值 0.00492，约为 f16 自身分块噪声（0.00330）的 1.5 倍，不随长度增长，高置信翻转 0 处。 |  | [results/kl128.txt](../../../../ledger/tools/t44/results/kl128.txt) |
| I032 | 2026-11-28 | v3.0.28 | KV8 让单卡上下文到 200K：160K / 200K 的普通 decode 为 82.7 / 74.4 tok/s，200K prefill 60.9 s，峰值 22,496 MiB。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I033 | 2026-11-28 | v3.0.28 | 128K–200K 的 needle 检索 9/9 都出现在回复里；原措辞（含“secret”）的最终答案只有 7/9，中性措辞 9/9。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I034 | 2026-11-29 | v3.0.37 | 用 F32 激活的专家下投影做“更准的教师”没有收益：只替换第 6 层的 KL 均值 0.00133，低于参考噪声 0.00201，停止。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I035 | 2026-11-29 | v3.0.35 | 路由后再剪专家不可行：提速 3% 以上的档位 KL 均值都 ≥ 0.016，是限值 0.005 的 3 倍以上。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I036 | 2026-12-03 | v3.0.125 | 把预填的激活改成 INT8（K22-N1）判 FAIL：B 组 num-3 的 KL 比值 2.36 / 2.81 / 2.04，门 ≤ 2。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I037 | 2026-12-03 | v3.0.141 | 预填 MMA 改 f16 累加（N2）快 5%–8%，但 B 组 kl.max 比值 2.04 判 FAIL；改为每 32 个 k 回写（fp4h32）后比值 1.02，130,944 仍快 3.63%。 |  | [n2c_20261203T204254Z/report.txt](../../../../ledger/tools/k22/results/n2c_20261203T204254Z/report.txt) |
| I038 | 2026-12-04 | v3.0.160 | KV8 注意力的 QKᵀ 改 INT8：第 1 步因 1,023 个位置里翻转 2 对 1 判 FAIL；按预先登记扩大样本后，130,944 处 KL 为噪声的 1.24 倍，判 PASS。 |  | [a2s1b_20261204T064208Z/report.txt](../../../../ledger/tools/k22/results/a2s1b_20261204T064208Z/report.txt) |
| I039 | 2026-12-05 | v3.0.192 | KV8 对 f16 的端到端质量差：短窗与长窗 bits-per-byte 相差 ≤ 0.0012。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I040 | 2026-11-28 | v3.0.27 | T45 的副产品是长上下文普通 decode 变快：1K 140.0 → 146.8，32K 115.9 → 125.6，130,944 处 73.9 → 87.7 tok/s（+18.7%）。 |  | [results/t45_long.txt](../../../../ledger/tools/t45/results/t45_long.txt) |
| I041 | 2026-11-28 | v3.0.28 | KV8 初版在 128K 只快 3.3%，未达推断值；用 kernel 变体定位，瓶颈是在途加载数：每次全局访问 530 → 404 µs（−24%），反量化只占约 4%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I042 | 2026-11-28 | v3.0.29 | K18 第 1 步（每 warp 每轮 8 个 key）合入：KV8 普通 decode 在 130,944 处 90.6 → 99.7，160K 82.7 → 92.1，200K 74.4 → 84.2 tok/s。 |  | [results/step1_validate.txt](../../../../ledger/tools/k18/results/step1_validate.txt) |
| I043 | 2026-11-28 | v3.0.27 | K12 换 Q8 内存加载宽度是负结果：8 字节加载使单次调用 38.4 → 52.3 µs，decode 141.7 → 129.6 tok/s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I044 | 2026-11-29 | v3.0.33 | K19 加 DM-02 合入且逐位一致：服务基准（T14）149.6 / 205.8 → 150.5 / 209.2 tok/s（无草稿 / DSpark），首 token 时间 p50 90.7 → 68.6 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I045 | 2026-11-29 | v3.0.35 | kernel 间隙融合（K14）上限不足：每步 48 次激活 kernel 连同间隙约 113 µs，只占 1K decode 的 1.4%，不做。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I046 | 2026-12-01 | v3.0.54 | T53 同口径重测（交替 3 轮）的普通 decode：1K 147.7，32K 125.9，64K 110.1，122,624 90.2（f16），130,944 99.8、204,800 84.5（KV8）tok/s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I047 | 2026-12-01 | v3.0.55 | 步间主机侧可见时间约 157 µs，占 1K / 64K 每步的 2.3% / 1.7%，图执行之后主机开销已不是主要瓶颈。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I048 | 2026-12-01 | v3.0.70 | K20（3 个 query head 共用 KV 读取）单步过线：128K 99.9 → 106.1，200K 85.2 → 92.3 tok/s，但 200K 短输出整请求只省 0.181 s，小于散布 0.229 s，按门判无收益。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I049 | 2026-12-02 | v3.0.76 | 1K decode 的带宽分解：NVFP4 专家每步读 1,576.6 MB，有效 761 GB/s；LM head 945 GB/s，已接近上限。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I050 | 2026-12-02 | v3.0.78 | K25（单行专家专用 kernel）合入：1K decode 147.0 → 151.3 tok/s，64K 110.0 → 112.4 tok/s，三轮无重叠，token 相同。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I051 | 2026-12-02 | v3.0.78 | K25 第一版判定脚本不核对原始日志，伪造的回执（同一轮复制三遍、解码 0 token）也会判 KEEP；改为逐项核对后重跑才采用。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I052 | 2026-12-05 | v3.0.192 | XM-01 中 1K / 8K / 32K 普通 decode 为 153.7 / 150.7 / 144.7 tok/s；“128K”档为 119.8（f16）/ 128.3（KV8）tok/s。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I053 | 2026-12-01 | v3.0.54 | T53 冷 prefill（普通路径，新 / 旧引擎，秒）：32K 5.54 / 6.53，64K 12.10 / 14.09，122,624 26.0 / 29.7，130,944 29.9 / 33.7，204,800 55.35 / 61.34。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I054 | 2026-11-29 | v3.0.34 | K13（长块改 GEMM）只在 ≥ 1,024 token 的块启用：32K 5.746 → 5.502 s，2K 0.341 → 0.329 s；全长度启用时 100 token 反而慢 6%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I055 | 2026-12-02 | v3.0.75 | K24（预填图复用）冷请求在 32K / 128K / 200K 省 1.4% / 1.2% / 1.2%，逐位一致，过 G2 后默认开启。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I056 | 2026-12-02 | v3.0.91 | K22 起点剖析：130,944 预填 kernel 时间 28.9 s，其中全局注意力 9.5 s（33.0%），只达峰值算力的 54%。 |  | [s0_20261202T151204Z/report.txt](../../../../ledger/tools/k22/results/s0_20261202T151204Z/report.txt) |
| I057 | 2026-12-02 | v3.0.100 | K22-A 第 1 步未过门：130,944 预填 −4.79%，门 −5%，200,704 −6.68%，按冻结门记无收益。 |  | [s1_20261202T174957Z/report.txt](../../../../ledger/tools/k22/results/s1_20261202T174957Z/report.txt) |
| I058 | 2026-12-02 | v3.0.103 | K22-A 第 1b 步通过：32,768 −1.31%，130,944 29.179 → 26.343 s（−9.72%），200,704 52.875 → 45.844 s（−13.30%），逐位一致。 |  | [s1b_20261202T195135Z/report.txt](../../../../ledger/tools/k22/results/s1b_20261202T195135Z/report.txt) |
| I059 | 2026-12-02 | v3.0.107 | K22-B（MoE 专家 MMA 加宽）：2,048 −5.83%，32,768 5.377 → 5.084 s（−5.45%），130,944 −4.66%，逐位一致。 |  | [k22b_20261202T224644Z/report.txt](../../../../ledger/tools/k22/results/k22b_20261202T224644Z/report.txt) |
| I060 | 2026-12-03 | v3.0.113 | K22-C：2,048 −4.79%，32,768 −2.16%，130,944 24.982 → 24.559 s（−1.69%），逐位一致。 |  | [k22c_20261203T022605Z/report.txt](../../../../ledger/tools/k22/results/k22c_20261203T022605Z/report.txt) |
| I061 | 2026-12-03 | v3.0.118 | K22-D：2,048 −4.56%，32,768 5.085 → 4.848 s（−4.66%），130,944 −3.65%，逐位一致。 |  | [k22d_20261203T040024Z/report.txt](../../../../ledger/tools/k22/results/k22d_20261203T040024Z/report.txt) |
| I062 | 2026-12-03 | v3.0.128 | K22-G 与 E 合并：2,048 −5.24%，32,768 4.742 → 4.489 s（−5.34%），130,944 23.623 → 22.753 s（−3.68%），逐位一致。 |  | [k22ge_20261203T134516Z/report.txt](../../../../ledger/tools/k22/results/k22ge_20261203T134516Z/report.txt) |
| I063 | 2026-12-04 | v3.0.151 | N3L（KV8 注意力 MMA 改 f16 累加）：130,944 22.518 → 21.487 s（−4.58%），200,704 40.138 → 37.645 s（−6.21%）；KL 为噪声的 1.43 倍。 |  | [n3l_20261203T195432Z/report.txt](../../../../ledger/tools/k22/results/n3l_20261203T195432Z/report.txt) |
| I064 | 2026-12-04 | v3.0.165 | 三项合并后的剖析：kernel 时间 32,768 为 4.18 s，130,944 为 19.46 s，204,800 为 34.43 s；130,944 的全局注意力占比从 33.0% 降到 21.9%。 |  | [prof_20261204T090141Z/report.txt](../../../../ledger/tools/k22/results/prof_20261204T090141Z/report.txt) |
| I065 | 2026-12-04 | v3.0.170 | K22-A3：130,944 19.819 → 19.224 s（−3.00%），200,704 33.956 → 32.583 s（−4.04%），5 轮中位数，逐位一致；v3.0.186 合入，是 Inkling 预填的最终版本。 |  | [a3s1_20261204T145822Z/report.txt](../../../../ledger/tools/k22/results/a3s1_20261204T145822Z/report.txt) |
| I066 | 2026-12-04 | v3.0.173 | K22-P 三个长度 −1.01% / −0.99% / −0.88%，都没到门槛 −2.0% / −1.5% / −1.0%，记无收益，K22 线收尾。 |  | [p_s1_20261204T154033Z/report.txt](../../../../ledger/tools/k22/results/p_s1_20261204T154033Z/report.txt) |
| I067 | 2026-12-05 | v3.0.185 | 预填块长改 4,096（K22-T）在 32,768 / 130,944 / 200,704 快 6.8% / 5.7% / 5.0%，但峰值多约 1.35 GiB，200,704 到 23,808 MiB，超过 23,500 MiB 的限，判放不下。 |  | [ts0_20261205T005625Z/report.txt](../../../../ledger/tools/k22/results/ts0_20261205T005625Z/report.txt) |
| I068 | 2026-11-27 | v3.0.18 | 小批 Q8 改走 dp4a 后，DSpark 服务基准从 173.9 升到 206.3 tok/s（32 个提示 × 5 轮），为无草稿 142.0 的 1.44 倍（1.37–1.52）。 |  | [round2/t14_report.txt](../../../../ledger/tools/t16/results/round2/t14_report.txt) |
| I069 | 2026-11-27 | v3.0.19 | 自适应 burst 策略相对无草稿的几何均值 1.564 倍，好于最好的固定 k = 3（1.508 倍），保留默认（40 个提示，512 token）。 |  | [results/cost_report.txt](../../../../ledger/tools/t21/results/cost_report.txt) |
| I070 | 2026-11-27 | v3.0.19 | 每轮成本近似线性：短上下文 k = 1–7 为 9.24–14.97 ms，约 8.3 + 0.96k ms；草稿精度从 Q8_0 换成 BF16 对接受率没有帮助。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I071 | 2026-11-28 | v3.0.23 | DFlash2 与 DSpark 接受长度之比（llama.cpp，40 个提示，固定 7 个草稿）：短自然语言 1.70、短代码 1.45、长自然语言 0.85、长代码 0.82。 |  | [p0a/summary.txt](../../../../ledger/tools/t43/results/p0a/summary.txt) |
| I072 | 2026-11-28 | v3.0.25 | Astral 实测（burst）DFlash2 全体 251.4 tok/s，DSpark 222.5（1.13 倍）；长自然语言 243.1 对 267.3、长代码 272.8 对 307.9，DSpark 更快。 |  | [p1/df2_report.txt](../../../../ledger/tools/t43/results/p1/df2_report.txt) |
| I073 | 2026-11-28 | v3.0.26 | 双草稿（短用 DFlash2，4,096 token 起用 DSpark）达到 257.6 tok/s，每个负载桶都等于两者中较好的一个。 |  | [p1/sw_report.txt](../../../../ledger/tools/t43/results/p1/sw_report.txt) |
| I074 | 2026-11-28 | v3.0.26 | 开 DFlash2 的最大上下文是 122,880（f16），推断的 132,096 不成立；DSpark 为 114,688。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I075 | 2026-11-29 | v3.0.31 | spec-generate 的 decode 计时用“整轮减另一次 prefill”，200K 时 prefill 的零点几秒波动全部进入 0.3–0.6 s 的 decode；v3.0.28–v3.0.30 的长上下文投机吞吐全部作废。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I076 | 2026-11-29 | v3.0.31 | K18 多行校验（每块 4 行共用一次 KV 读取，输出逐位不变）重测：200K DFlash2 141.2 → 192.5，DSpark 102.6 → 131.2，128K DFlash2 99.8 → 121.8 tok/s。 |  | [results/remeasure.txt](../../../../ledger/tools/k18/results/remeasure.txt) |
| I077 | 2026-11-29 | v3.0.33 | K18 第 4 步的拆分显示 8 行注意力中计算约占 70%、加载约 27%，异步预取收益有限，换张量核会影响 decode 与 verify 的一致性，收尾。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I078 | 2026-12-01 | v3.0.54 | T53 重测 DFlash2 k7：1K 418.3，32K 202.8，64K 255.2，122,624 213.2，130,944 148.6，204,800 181.4 tok/s，逐 token 等于普通贪心。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I079 | 2026-12-01 | v3.0.54 | T21 混合负载下新旧引擎 burst 合计 264.1 对 260.1 tok/s（+1.5%，交替 3 对）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I080 | 2026-11-30 | v3.0.41 | n-gram 查表草稿没有证据支持：短对话中 n = 8 的命中轮只有 0.4% / 0.9%（自然语言 / 代码），n = 4 为 2.6% / 5.3%。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I081 | 2026-11-28 | v3.0.20 | A4 的浅遍自推测（用第 1 遍起草）成本预测约 180 tok/s，只有 A4 加 DSpark 的 0.90 倍，门 1.05 倍，不做。 | [推断] | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I082 | 2026-12-02 | v3.0.79 | 采样请求让草稿与目标共用随机数（C1K，ρ = 0.75），离线首位匹配 0.7042 → 0.7548，18 / 18 组为正。 |  | [20261202T084843Z/summary.txt](../../../../ledger/tools/t54/results/20261202T084843Z/summary.txt) |
| I083 | 2026-12-02 | v3.0.82 | C1K 实测：对话 48 例吞吐几何均值 1.0714 倍（门 1.03），三档 1.094 / 1.056 / 1.065，输出逐 token 不变。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I084 | 2026-12-02 | v3.0.80 | 按草稿置信度截断的离线估计：短上下文 +12.4%、32K +16.4%，oracle 上界 +33.1%；按深度 EMA 的策略最差 −17.6%，关闭。 | [推断] | [20261202T094837Z-w/summary.txt](../../../../ledger/tools/t55/results/20261202T094837Z-w/summary.txt) |
| I085 | 2026-12-02 | v3.0.89 | 全长度启用的实测 A/B（21 例）没有兑现离线预测：短桶只有 1.0155 倍，未过 1.03 门；32K / 64K / 128K / 200K 为 1.058 / 1.027 / 1.082 / 1.170 倍。 |  | [20261202T124852Z-SfEDAG/summary.txt](../../../../ledger/tools/t55/results/20261202T124852Z-SfEDAG/summary.txt) |
| I086 | 2026-12-02 | v3.0.99 | 只在 ≥ 32,768 启用（τ = 0.65）并换新提示复核 9 例：32K / 64K / 128K / 200K 为 1.054 / 1.032 / 1.084 / 1.089，总体 1.0645，合入默认。 |  | [t55d_20261202T165939Z-efMisN/summary.txt](../../../../ledger/tools/t55/results/t55d_20261202T165939Z-efMisN/summary.txt) |
| I087 | 2026-11-28 | v3.0.20 | A4 第 1 / 2 遍提前读出与三遍结果的贪心一致率 0.902 / 0.935（40 个提示，9,256 步）。 |  | [results/report.txt](../../../../ledger/tools/t32/results/report.txt) |
| I088 | 2026-11-28 | v3.0.20 | A1 第 1 / 2 遍提前读出的贪心一致率只有 0.706 / 0.764，浅遍读出路线对 A1 结案。 |  | [results/report.txt](../../../../ledger/tools/t32/results/report.txt) |
| I089 | 2026-12-04 | v3.0.159 | A4（可变遍数）相邻两遍更新方向相反：cos(Δ21, Δ32) 中位数 −0.456，99.7% 的步为负；只看主残差流为 −0.649。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| I090 | 2026-12-04 | v3.0.159 | A1（固定三遍，部署模型）相邻两遍更新近似正交：cos 中位数 −0.029，57.4% 的步为负；只看主残差流时中位数 +0.024，46.8% 为负。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| I091 | 2026-12-04 | v3.0.159 | LoopCD 外推在 A4 上判 FAIL：留出集一致率 0.927、KL 0.033，门为 0.967 / 0.005；外推越大越差（w = 0.5 时一致率 0.906）。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| I092 | 2026-12-04 | v3.0.159 | LoopCD 外推在 A1 上同样 FAIL：留出集一致率 0.760、KL 0.533。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| I093 | 2026-12-04 | v3.0.159 | A4 用 margin 决定早退差一点过门：留出集失配 1.03%、平均 1.606 遍（门 ≤ 1%、≤ 1.6），成本模型约 206 tok/s，记 HOLD。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| I094 | 2026-12-04 | v3.0.159 | A1 早退不可行：留出集失配 1.44%，平均仍要 2.228 遍，成本模型约 165 tok/s。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| I095 | 2026-12-04 | v3.0.156 | T58 首轮作废：开诊断的运行在 CUDA graph 录制期间做同步读回而报错，修复后重跑才有效。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I096 | 2026-12-04 | v3.0.156 | A1 不能降遍预填：两遍预填后接三遍 decode，8K / 32K / 128K 的 KL 均值 0.028 / 0.062 / 0.064，top-1 一致率 0.951 / 0.964 / 0.901，全部超限。 |  | [20261204T052532Z-kl/verdict.txt](../../../../ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt) |
| I097 | 2026-12-04 | v3.0.156 | A4 能承受两遍预填：8K / 32K 的 KL 均值 0.00187 / 0.00161，与自身噪声 0.00187 / 0.00146 持平，高置信翻转 0 处。 |  | [20261204T052532Z-kl/verdict.txt](../../../../ledger/tools/r17/results/20261204T052532Z-kl/verdict.txt) |
| I098 | 2026-12-24 |  | 相邻更新余弦为负只是几何指标，不等于迭代映射的特征值，也不能说明第 3 遍在“纠错”。 | [推断] | [research/Inkling-Limit-Cycle-SM89-Exploration.md](../../../../projects/research/Inkling-Limit-Cycle-SM89-Exploration.md) |
| I099 | 2026-12-24 | v3.0.505 | 反例一：Base 在直接作答算术上 cos &lt; 0 占 100%，但三遍准确率 0 / 0 / 0，第 3 遍没有修正任何一题。 |  | [d1/g1_formal_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g1_formal_summary.txt) |
| I100 | 2026-12-24 | v3.0.505 | 反例二：Mini 在多跳题上 cos &lt; 0 占 100%，第 3 遍却把准确率从 0.375 降到 0.125（修 1 坏 5）。 |  | [d1/g1_formal_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g1_formal_summary.txt) |
| I101 | 2026-12-24 | v3.0.505 | 口径冲突：A100 上 Mini 的 cos 中位数 −0.409、100% 为负，而 4090 上同一模型的 A1 量化版主残差流为 +0.024、46.8% 为负，原因未查明。 | [待验证] | [d1/g1_formal_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g1_formal_summary.txt) |
| I102 | 2026-12-04 | v3.0.148 | 跨遍共享 KV 只省显存、不提速：每遍仍要算当前 token 的 K/V 并读完整前缀，因此不进提速队列。 | [推断] | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I103 | 2026-11-30 | v3.0.40 | M1 第一版 unary 编码有混淆：训练时第 5、6 槽恒为空，k = 5 / 6 的失败不能当作长度泛化失败，旧结论作废。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I104 | 2026-11-30 | v3.0.44 | M1 新编码基线：8 颗种子中 7 颗学会 k ≤ 4 的图追踪，种子 13 失败；k = 5 / 6 外推除一颗外都 ≤ 0.092，接近随机。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I105 | 2026-12-01 | v3.0.49 | 给三遍循环加“专家消息账本”（T37，同一 token 的各遍之间保存专家输出）没有收益：8 对种子的学习曲线面积差中位 +0.596（越大越差），单侧 p = 0.87。 |  | [results/screen_t37_a.json](../../../../ledger/tools/m1/results/screen_t37_a.json) |
| I106 | 2026-12-01 | v3.0.64 | A4 在 128 道合成题（代码、数学、结构化、检索）上 R = 1 / 2 / 3 答对 94 / 114 / 117，R3 对 R1 修 23 坏 0。 |  | [lpw01/report.txt](../../../../ledger/tools/t52/results/20261201/lpw01/report.txt) |
| I107 | 2026-12-01 | v3.0.68 | LPW01 的 +23 多来自 R1 写满长度上限和引用写不全：只看三档都没截断的 112 题、检索只判地点，R3 − R1 只有 +4，R3 − R2 为 0。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I108 | 2026-12-01 | v3.0.66 | LPW01 事后分析曾在本地以 root、无隔离执行模型生成的代码，违反约定；静态扫描 201 个代码块未见危险调用，之后改用沙箱。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I109 | 2026-12-02 | v3.0.76 | LoRA 训练数值门 LPW02 两次宣布 PASS 又撤回（v3.0.64、v3.0.66），第三次在负控失效修复后以“带偏差的 PASS”结案。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I110 | 2026-12-02 | v3.0.84 | 用 HF 在 4090 上生成教师不可行：R1 / R3 仅 5.89 / 2.64 tok/s，1,024 题需 94.86 GPU 小时，改用自有引擎（149.8–292.5 tok/s，约 1.74 小时）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| I111 | 2026-12-03 | v3.0.123 | 首轮筛选（256 题，单种子）：R3 教师训练的 R1 学生（W31）比 R1 教师（S11）高 3.52 pp，过了筛选门但不显著（单侧 p = 0.054，区间含 0），dev 上没有复现。 |  | [eval_20261203T065449Z/summary.txt](../../../../ledger/tools/t52/results/eval_20261203T065449Z/summary.txt) |
| I112 | 2026-12-05 | v3.0.185 | 封存盲测（768 题 × 3 种子，三遍推理）确认：W31 比 S11 高 4.86 pp [+2.44, +8.42]，比底座高 4.56 pp，三颗种子同向。 |  | [lpw07eval_20261204T161836Z/summary.txt](../../../../ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt) |
| I113 | 2026-12-05 | v3.0.185 | 同一批 LoRA 在一遍推理下，W31 比 S11 高 3.34 pp [+1.78, +5.49]，比底座高 5.47 pp。 |  | [lpw07eval_20261204T161836Z/summary.txt](../../../../ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt) |
| I114 | 2026-12-24 | v3.0.505 | A100 诊断：Base 从两遍到三遍的 NLL 差 1.369 [0.980, 1.785]（64 题单 token 合成题），准确率 0.219 → 0.422；Mini 的 NLL 差较小，为 1.028。 |  | [d1/g1_formal_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g1_formal_summary.txt) |
| I115 | 2026-12-24 | v3.0.505 | C32（只训循环控制器，R3 教师软标签）在盲测 64 题上把两遍 NLL 从 3.205 降到 2.205，准确率 0.281 → 0.406（三遍原模型 0.453）。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I116 | 2026-12-24 | v3.0.505 | 三颗种子可复现：盲测 NLL 2.246 ± 0.039，准确率 0.396 ± 0.018，平均闭合 95.4% 的 NLL 差距。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I117 | 2026-12-24 | v3.0.505 | 批量 1 复核时 NLL 改善仍在（3.197 → 2.231，闭合 94.7%），但准确率只升 4.69 pp，区间 [−7.81, +15.62] 含 0；批量 16 时为 +12.5 pp [0, +25.0]。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I118 | 2026-12-24 | v3.0.505 | 分族看增益很不均匀：结构化 JSON 准确率 0.44 → 0.75、多跳 0.38 → 0.56，状态跟踪 0.25 → 0.31，算术 0.06 → 0。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I119 | 2026-12-24 | v3.0.505 | 在多跳题上，同深度的两遍硬标签教师（C22）NLL 0.738、准确率 0.69，好于 C32 的 1.088 / 0.56，所以这部分增益不需要第 3 遍教师。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I120 | 2026-12-24 | v3.0.505 | 硬标签 C32 的总体准确率 0.484 高于软标签的 0.406，但 NLL 更差（2.597 对 2.205）；两个指标给出相反的排序。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I121 | 2026-12-24 | v3.0.505 | 只训 Q / O 投影 LoRA 对两遍几乎无效（闭合 2.8%）；控制器再加 LoRA 与只训控制器持平，却改变了一遍输出（R1 差 4.34）。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I122 | 2026-12-24 | v3.0.505 | Base 上训出的控制器增量直接加到 Mini：两遍 NLL 3.264 → 2.239，准确率 +15.6 pp [+3.1, +29.7]，三遍无显著变化。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| I123 | 2026-12-25 |  | 独立审计：对原生两遍 logits 只乘一个温度 1.55，就能闭合训练集 52.2% 的 NLL 差距，说明相当一部分改善是置信度校准。 |  | [research/C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md](../../../../projects/research/C32-Paper-Direction-Independent-Audit-and-Strategy-20261225.md) |
| I124 | 2026-12-24 | v3.0.505 | 为两遍模型重映射 DFlash2 的 tap 并微调：同模板测试接受长度 4.256 → 5.086（+0.830 [+0.488, +1.221]）。 |  | [reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) |
| I125 | 2026-12-24 | v3.0.505 | 换到 16 条全新模板后总收益消失：接受长度 3.398 → 3.241（−0.156 [−0.359, +0.026]），不带选择器仍有 +0.165，说明选择器过拟合。 |  | [reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/02_DFlash2_36Visit_R2_Alignment_and_DPACE_Report.md) |
| I126 | 2026-12-24 | v3.0.505 | 给现成的 Qwen3.5-2B-Base 加短循环（4 层 × 2 遍）比不加循环差：400 题通过率 0.205 对 0.290（−0.085 [−0.125, −0.048]）。 |  | [d3/d3_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d3/d3_summary.txt) |
| I127 | 2026-12-24 | v3.0.505 | 改装模型的循环门停在 0.017–0.020 没有打开；关掉第 2 遍后 NLL 反而略好（0.0057 [0.0031, 0.0086]），循环没有因果收益。 |  | [reports/03_Short_Core_Bounded_Write_Workspace_Report.md](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/reports/03_Short_Core_Bounded_Write_Workspace_Report.md) |
| I128 | 2026-12-24 | v3.0.505 | 在三遍模型上模拟 INT8 激活，误差主要来自第 1 遍：Mini 上只量化第 1 遍的 KL 均值 0.0351，为三遍全量化的 0.94 倍；只量化第 3 遍仅 0.13 倍。 |  | [d5/d5_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d5/d5_summary.txt) |
| I129 | 2026-12-24 | v3.0.505 | 第 1 遍保留原精度、其余遍做 128 维 Hadamard 旋转再 INT8，Mini 三遍的 KL 均值 0.0375 → 0.0098（−73.8%），max 6.84 → 1.31。 |  | [d5/d5_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d5/d5_summary.txt) |
| I130 | 2026-12-24 | v3.0.505 | 五个方向中四个（1、2、3、5）做了训练或评测，方向 1、2、5 合计 35.15 计算单元；方向 4（Qwen4 QLoRA）只做离线核查，结论是暂缓。 |  | [metrics/cu_usage_ledger.json](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/cu_usage_ledger.json) |
| I131 | 2026-12-01 | v3.0.57 | T60 首轮：8 道编码任务、基础与投机两臂各只自治完成 1 题，隐藏测试都是 15/35；其余 7 题都达到输出上限（1,024 token）。 |  | [results/r01_20261201.md](../../../../ledger/tools/t60/results/r01_20261201.md) |
| I132 | 2026-12-01 | v3.0.57 | T60 中两臂的 20 个相邻后续请求都从零预填，前缀复用节省为 0；加上文件时间差异，本轮不能归因性能。 |  | [results/r01_20261201.md](../../../../ledger/tools/t60/results/r01_20261201.md) |
| I133 | 2026-12-21 |  | 外部模型卡显示：A4 从三遍降到一遍，短文本 PPL 只差 2.8%，编码代理基准 DeepSWE 却差 46.7 pp，降遍不能只凭 PPL 或 KL 放行。 |  | [inkling/Inkling_4090_Native_Loop_Model_and_Engine_Deep_Research_20261221.md](../../../../projects/inkling/Inkling_4090_Native_Loop_Model_and_Engine_Deep_Research_20261221.md) |
| I134 | 2026-12-04 | v3.0.169 | 12-04 用户把主线转向 Qwen4-35B-A3B，Inkling 新的内核探索在 A3 / P / T 结案后暂停。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I135 | 2026-12-07 | v3.0.240 | 转向后的同口径对照（12-07，相同 token 数）：Inkling 预填快得多，204,800 的首 token 时间 34.45 s 对 128.80 s。 |  | [xb01_20261207f/xb01_v2.md](../../../../ledger/tools/q4/results/xb01_20261207f/xb01_v2.md) |
| I136 | 2026-12-07 | v3.0.246 | 普通 decode 从 32K 起 Qwen4 更快，204,800 为 8.44 对 11.72 ms/token；投机解码在 65,536 及以下的同 token 数各档 Inkling 更快，131,072 和 204,800 上 Qwen4 更快（204,800 为 5.28 对 5.57 ms/token）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I137 | 2026-12-07 | v3.0.242 | 长文检索两模型都 28/28；第一次 Inkling 只有 3/28，是 max_tokens 64 截断了推理，已作废重跑。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| I138 | 2026-12-07 | v3.0.242 | 内在质量基本持平：英文、中文的 bits-per-byte 差都含 0，Java 与 Python 上 Qwen4 略差 0.0040 / 0.0045（区间不含 0）。 |  | [xb01_20261207f/xb01_v2.md](../../../../ledger/tools/q4/results/xb01_20261207f/xb01_v2.md) |

## H · 早期与旁支阶段（69）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| H001 | 2026-03-08 |  | Qwen3.5-27B UD-Q4_K_XL 开 262K 上下文单人压测，18 例只成功 6 例（33.3%）；平均显存约 22.7 GB，失败主因是思考输出的结构化解析报 500，不是显存。 |  | [qwen-single-user-bench/single_user_bench_detailed_report.md](../../../../benchmarks/results/qwen-single-user-bench/single_user_bench_detailed_report.md) |
| H002 | 2026-03-08 |  | 对上一条的定位：思考生成本身正常，失败出在 reasoning 的提取和结构化解析路径。这是本仓库第一次把“模型问题”和“服务层问题”分开。 |  | [qwen-single-user-bench/thinking_parse_investigation.md](../../../../benchmarks/results/qwen-single-user-bench/thinking_parse_investigation.md) |
| H003 | 2026-03-08 |  | Opus 蒸馏版与 Qwen3.5-27B 基线的第一轮编码横评：人工总分 131/150 对 121/150，蒸馏版领先。 |  | [summary/model_compare_detailed_report.md](../../../../benchmarks/results/model-compare/20260308-120818/summary/model_compare_detailed_report.md) |
| H004 | 2026-03-08 |  | 三轮合并：平均耗时基线 29.79 s、蒸馏 27.11 s，差距来自基线多次把答案留在思考里，而不是生成速度。 |  | [summary/final_three_round_report.md](../../../../benchmarks/results/model-compare-v2/20260308-130031/summary/final_three_round_report.md) |
| H005 | 2026-03-08 |  | 换成有工具和验证器的 agentic 任务后，蒸馏版 best-of-2 验证通过 1/4，低于基线 3/4；放宽解析后蒸馏版是 4/4，说明差在输出协议而不是解题能力。 |  | [summary/agentic_compare_detailed_report.md](../../../../benchmarks/results/model-compare-agentic/20260308-232041/summary/agentic_compare_detailed_report.md) |
| H006 | 2026-03-09 |  | 27B 稠密对 35B-A3B MoE：MoE 平均生成 135.98 tok/s，是 27B 42.32 tok/s 的 3.2 倍；人工总分 200 对 244，所以没有替换 27B。 |  | [summary/final_compare_report.md](../../../../benchmarks/results/model-compare-27b-vs-35b/20260309-183518/summary/final_compare_report.md) |
| H007 | 2026-03-16 |  | Qwen3.5-35B-A3B 作为公网聊天默认模型评测，平均 152.09 tok/s，请求全部成功；明确不作为编码执行模型。 |  | [20260316-143053/final_evaluation_report.md](../../../../benchmarks/results/qwen35-35b-a3b-uncensored-chat-bench/20260316-143053/final_evaluation_report.md) |
| H008 | 2026-03-24 |  | 蒸馏 v2 对 27B 基线：重跑后的暂定总分 229 对 244，仍低于基线，不替换。 |  | [summary/v1_vs_v2_delta_report.md](../../../../benchmarks/results/model-compare-27b-v2/20260324-125656/summary/v1_vs_v2_delta_report.md) |
| H009 | 2026-03-25 |  | OmniCoder 生成 84.20 tok/s，是 27B 42.17 tok/s 的 2 倍；主 agentic 集 4/4 对 3/4，扩展的 artifact 任务 2/4 对 3/4。报告结论为不替换主模型。 |  | [summary/final_report.md](../../../../benchmarks/results/omnicoder-vs-27b/20260325-omnicoder/summary/final_report.md) |
| H010 | 2026-03-26 |  | Nemotron 平均 209.26 tok/s，是 27B 42.32 tok/s 的 4.9 倍，但首轮 JSON 合同遵守更弱，没有取代 27B。 |  | [summary/final_evaluation_report.md](../../../../benchmarks/results/nemotron-vs-27b/20260326-093607/summary/final_evaluation_report.md) |
| H011 | 2026-04-04 |  | Gemma 4 与 Qwen3.5 UD 对比：编码人工总分 82 对 302，Gemma 多数请求没有返回可用结果，淘汰。 |  | [summary/final_evaluation_report.md](../../../../benchmarks/results/gemma4-vs-qwen35-ud/20260404-run/summary/final_evaluation_report.md) |
| H012 | 2026-04-07 |  | Qwopus v3 与 27B UD：首轮 JSON 可解析 0/8 对 8/8，结构化输出不可用，淘汰。 |  | [summary/final_report.md](../../../../benchmarks/results/qwen27-ud-vs-qwopus-v3/20260407-final/summary/final_report.md) |
| H013 | 2026-04-23 |  | 同为 Q5 级别、128K 上下文，Qwen3.6-27B 人工分 248.8/300，低于 Qwen3.5-27B 的 254.5/300，没有立刻换代。 |  | [summary/final_128k_evaluation_report.md](../../../../benchmarks/results/qwen35-27b-vs-qwen36-27b-q5xl-128k/20260423-113141/summary/final_128k_evaluation_report.md) |
| H014 | 2026-04-23 |  | 首次实测 DFlash 草稿：Qwen3.6-27B Q4_K_M 在 HumanEval 10 题上平均 72.95 tok/s；API 返回空正文，不能上线。 |  | [summary/final_report.md](../../../../benchmarks/results/qwen36-dflash-4090/20260423-172653/summary/final_report.md) |
| H015 | 2026-05-04 |  | lucebox 分支的 DFlash 极限配置平均 152.73 tok/s，平均接受长度 8.06，接受率 50.35%；短输出基准，不含长 agent 上下文。 |  | [summary/final_report.md](../../../../benchmarks/results/qwen36-lucebox-main-maxperf-4090/20260504-114900/summary/final_report.md) |
| H016 | 2026-05-04 |  | 同一分支接长 agent 负载：服务端前缀命中 0、完整命中 0，且快照分配 OOM。短基准的高速没有转成长会话收益。 |  | [summary/final_report.md](../../../../benchmarks/results/qwen36-lucebox-main-fix-long-agent-pflash-4090/20260504-160915/summary/final_report.md) |
| H017 | 2026-05-13 |  | llama.cpp MTP 下提高并发槽不增加总吞吐：np 2 和 np 4 的总吞吐都在约 65 tok/s。 |  | [reports/mtp-extreme-throughput-report.md](../../../../benchmarks/results/qwen36-4090-mtp-extreme-20260513/reports/mtp-extreme-throughput-report.md) |
| H018 | 2026-05-14 |  | Qwen3.6-27B MTP=4 在 24 GB 上稳定的单请求上下文上限是 128K，不是 256K；同时测得 prompt cache 命中时首字阶段快 85.89 倍。次日按 128K 部署为服务。 |  | [reports/final-conclusion.md](../../../../benchmarks/results/qwen36-4090-openclaw-mtp4-c1-cache-20260514/reports/final-conclusion.md) |
| H019 | 2026-05-17 |  | MTP 草稿长度不是越长越好：1,024 token 长生成 n-max=2 为 67.51 tok/s，n-max=4 为 62.44，n-max=6 退到 50.48。 |  | [reports/qwen36-mtp-pr22673-4090-deep-evaluation-report.md](../../../../benchmarks/results/qwen36-4090-mtp-pr22673-deep-20260517/reports/qwen36-mtp-pr22673-4090-deep-evaluation-report.md) |
| H020 | 2026-05-18 |  | TurboQuant PR #146 接入失败：草稿接受率 0，平均 decode 26.16 tok/s，基线生成本身已损坏，KV 压缩部分没有测到。 |  | [reports/qwen36-turboquant-pr146-4090-evaluation-report.md](../../../../benchmarks/results/qwen36-4090-turboquant-pr146-20260518/reports/qwen36-turboquant-pr146-4090-evaluation-report.md) |
| H021 | 2026-05-25 |  | Qwopus3.6 v2 MTP decode 53.72 tok/s，比当时最好的 Qwen n=4 基线 50.67 tok/s 快约 6.0%，低于事先定的 10% 替换门，不换。 |  | [reports/qwopus36-27b-v2-mtp-q4km-4090-evaluation-report.md](../../../../benchmarks/results/qwopus36-27b-v2-mtp-4090-20260525/reports/qwopus36-27b-v2-mtp-q4km-4090-evaluation-report.md) |
| H022 | 2026-06-12 |  | DiffusionGemma-26B-A4B Q4_K_M 在 24 GB 上起不来：4K 上下文还要再分配 8,280 MiB 计算缓冲，OOM。 |  | [reports/diffusiongemma-26b-a4b-q4km-4090-evaluation-report.md](../../../../benchmarks/results/diffusiongemma-26b-a4b-4bit-4090-20260612/reports/diffusiongemma-26b-a4b-q4km-4090-evaluation-report.md) |
| H023 | 2026-06-30 |  | Unlimited-OCR 对高密度长图的模式差别很大：gundam 模式单图 177.03 s，切片后可降到几十秒，长图应先切片。 |  | [reports/unlimited-ocr-3png-sliced-followup.md](../../../../benchmarks/results/unlimited-ocr-4090/reports/unlimited-ocr-3png-sliced-followup.md) |
| H024 | 2026-08-17 |  | Qwen3.8-27B 首轮部署评测，32K 下 MTP n=2 平均 71.88 tok/s；据此给出 MTP n=4、KV q4、全局关思考的灰度推荐。 |  | [reports/04-mtp-32k-matrix.md](../../../../benchmarks/results/qwen38-27b-4090-20260817/reports/04-mtp-32k-matrix.md) |
| H025 | 2026-08-18 |  | 次日用真实采样参数重测，8 月 17 日的推荐（MTP n=4、KV q4、关思考、温度 0 评测）全部作废，改为 MTP n=2。 |  | [reports/final-decision.md](../../../../benchmarks/results/qwen38-27b-4090-20260818/reports/final-decision.md) |
| H026 | 2026-08-18 |  | 重测后 MTP n=2 相对无草稿约 1.51 倍（59 对 39 tok/s）。 |  | [reports/s2-mtp-matrix.md](../../../../benchmarks/results/qwen38-27b-4090-20260818/reports/s2-mtp-matrix.md) |
| H027 | 2026-08-18 |  | 能力画像自制竞赛题 40 道 pass@1 为 39/40，区分度不足，促使后续改用公开编码基准 QCB。 | [推断] | [reports/11-capability-portrait.md](../../../../benchmarks/results/qwen38-27b-4090-20260818/reports/11-capability-portrait.md) |
| H028 | 2026-08-23 |  | QCB Hard 96 题横评：Sharp、Salience 与现用配置都是 45/96，Cold Fusion 46/96，差 1 题，没有可区分的赢家。 |  | [reports/00-s-list-core-decision.md](../../../../benchmarks/results/qwen38-qcb-4090-baseline/reports/00-s-list-core-decision.md) |
| H029 | 2026-08-24 |  | V3 微调版 12 题冒烟 5/12 对 3/12 看似领先，扩到 96 对配对后两边都是 45/96，McNemar 独赢各 16、p=1。小样本领先是噪声。 |  | [reports/00-v3-core-vs-work.md](../../../../benchmarks/results/qwen38-qcb-4090-v3-eval/reports/00-v3-core-vs-work.md) |
| H030 | 2026-08-24 |  | V3 200K 配置扫 MTP 长度，n=3 在真实采样长输出上接受率只有 0.47、74.1 tok/s，维持 n=2。 |  | [reports/01-mtp-n-scan.md](../../../../benchmarks/results/qwen38-27b-4090-eval-20260824/reports/01-mtp-n-scan.md) |
| H031 | 2026-08-25 |  | Ornith-35B MoE decode 约 148 tok/s，QCB 冒烟 5/12；无效输出比例同为 41.7%，不上线。 |  | [reports/00-deploy-smoke.md](../../../../benchmarks/results/ornith-35b-4090-eval-20260825/reports/00-deploy-smoke.md) |
| H032 | 2026-09-02 |  | WorkBuddyBench Code 首批 10 题平均得分 0.1253，没有满分题，说明 27B 级本地模型在长工程任务上还差很远。 |  | [reports/01-slice10.md](../../../../benchmarks/results/qwen38-27b-4090-workbuddy-code/reports/01-slice10.md) |
| H033 | 2026-09-03 |  | Qwen Flash-Next 在 llama.cpp 上靠 CPU 内存放专家，约 60K 上下文下 MTP 把 decode 从 16.9 提到 27.7 tok/s；绝对速度受内存带宽限制。 |  | [reports/02-eval-docker-off.md](../../../../benchmarks/results/qwen38-27b-4090-flash-next-mtp/reports/02-eval-docker-off.md) |
| H034 | 2026-09-04 |  | lucebox DFlash 在温度 0 下 255–261 tok/s；真实采样时默认退回逐 token 解码，只有 53.5 tok/s，显式打开采样验证后为 187 tok/s。温度 0 的基准不能代表服务采样。 |  | [reports/02-spec-ab.md](../../../../benchmarks/results/qwen38-27b-4090-lucebox/reports/02-spec-ab.md) |
| H035 | 2026-09-04 |  | llama.cpp DFlash2 n=4 160K 在 Pi 两轮任务上 7.79 s / 16.23 s，慢于当时现用配置的 4.67 s / 15.26 s，不换。 |  | [reports/02-llama-dflash2.md](../../../../benchmarks/results/qwen38-27b-4090-pi-ab/reports/02-llama-dflash2.md) |
| H036 | 2026-09-06 |  | NInfer 首次合格：185,032 token 针测命中，prefill 93.05 s（约 2,006 tok/s），decode 110 tok/s，无 OOM。单卡 24 GB 第一次把 27B 跑到 185K 且带草稿。 | [推断] | [reports/01-qualify.md](../../../../benchmarks/results/qwen38-27b-4090-ninfer/reports/01-qualify.md) |
| H037 | 2026-09-07 |  | 三引擎同题对比：深上下文 decode llama.cpp 36.7、NInfer 87.2、vLLM 47.4 tok/s；深上下文首字 133.6 / 94.6 / 65.8 s；日常编码 p50 墙钟反而是 llama.cpp 27 s 最短。 |  | [results/COMPARE.md](../../../../benchmarks/results/qwen38-4090-compare/results/COMPARE.md) |
| H038 | 2026-09-08 |  | NInfer 融合版定型：184K decode 87.2 tok/s，与 221K 的 87.5 基本相同，针测全中、Java 3/3，成为生产引擎。 |  | [reports/09-fusion-final.md](../../../../benchmarks/results/qwen38-27b-4090-ninfer/reports/09-fusion-final.md) |
| H039 | 2026-09-08 |  | 真实 Pi 会话接 NInfer 生产后的前缀命中率约 85%（154,961 / 181,806 token）。 |  | [reports/10-pi-prefix-prod.md](../../../../benchmarks/results/qwen38-27b-4090-ninfer/reports/10-pi-prefix-prod.md) |
| H040 | 2026-09-20 |  | NInfer 生产出现新瓶颈：消息数 ≥ 250 的长会话，请求准备（渲染与分词）中位 29.6 s，时间花在 CPU 前端而不是 GPU。 |  | [reports/13-prepare-vs-messages.md](../../../../benchmarks/results/qwen38-27b-4090-ninfer/reports/13-prepare-vs-messages.md) |
| H041 | 2026-09-25 |  | 前端优化 B0/B1：同一长会话准备时间 legacy 101.6 s，B0 10.0 s，B1 4.3–4.5 s，两者合用 0.43 s，输出逐项与 legacy 相等。9 月 30 日上线。 |  | [ninfer/ninfer-44a2c6c-frontend-optimization-v1-review.md](../../../../projects/ninfer/ninfer-44a2c6c-frontend-optimization-v1-review.md) |
| H042 | 2026-10-20 |  | 给 NInfer 生产做正式基线：278 个参考单元全部完成（复用 28，新采 250），保留 4 个原始缺口。 |  | [ninfer-baseline-29-20261020/FINAL-REPORT.md](../../../../benchmarks/results/ninfer-baseline-29-20261020/FINAL-REPORT.md) |
| H043 | 2026-10-25 |  | NInfer V4 总结：做了多个方向后有真实的局部加速，但没有得到可归因、稳定的整体聊天提速，候选一个都没有发布。 |  | [v4/ninfer-v4-retrospective-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-retrospective-20261025.md) |
| H044 | 2026-10-25 |  | V4 卷积直写 Q/K/V：算子段耗时降 36.4834%，完整 prefill 只降 0.313951%，低于 1% 门槛，不采用。 |  | [v4/ninfer-v4-retrospective-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-retrospective-20261025.md) |
| H045 | 2026-10-25 |  | V4 固定 W6 验证宽度：Java / 中文短样本单位 token 耗时降 22.75% / 20.38%，但 Java 后半段反而增加 13.75%，稳定性不过，关闭。 |  | [v4/ninfer-v4-retrospective-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-retrospective-20261025.md) |
| H046 | 2026-10-25 |  | V4 n-gram 草稿替换（H1）：47/128 轮命中，命中草稿接受 86.52%，但三个配对每 token 耗时增加 6.98% / 4.28% / 8.11%。 |  | [v4/ninfer-v4-retrospective-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-retrospective-20261025.md) |
| H047 | 2026-10-25 |  | V4 GQA 分块改宽：32K 算子耗时降 14.865%（32/32 对更快），8K 却增加 14.516%，128K 持平，整体首筛不过。 |  | [v4/ninfer-v4-retrospective-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-retrospective-20261025.md) |
| H048 | 2026-10-25 |  | V4 主机 SHA 改用 OpenSSL：320 MiB 哈希快 2.1491 倍，合成 L2 发布耗时降 53.12%；实际首字收益没有证明。 |  | [v4/ninfer-v4-retrospective-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-retrospective-20261025.md) |
| H049 | 2026-10-25 |  | V4 固定请求序列的四项 HTTP 墙钟合计 9.1380 → 12.3321 s，增加 34.95%，单看某一项更短不能宣布整包胜出。 |  | [v4/ninfer-v4-p14-performance-hardware-20261025.md](../../../../projects/ninfer/v4/ninfer-v4-p14-performance-hardware-20261025.md) |
| H050 | 2026-10-26 |  | Strata v0.2.3 生产配置收口：主要入选项是 6 个逐位等价 kernel 开关（引擎每窗口 −4.4%～−5.3%）、CPU C-state、KV 常驻；冷读 32K–123K −30%。 |  | [reports/SUMMARY-GAINS-20261026.md](../../../../projects/strata/strata_4090_128k_lab/reports/SUMMARY-GAINS-20261026.md) |
| H051 | 2026-10-29 |  | Strata HC 暂存改写（P24）：20 次全新启动、24 个请求配对，100K 首字只改善 0.824%（95% CI −0.035%～1.804%），完整 decode 反而多 4.428%，不采用。 |  | [reports/P24-HC-PAIRED-PERFORMANCE-20261029.md](../../../../projects/strata/strata_4090_128k_lab/reports/P24-HC-PAIRED-PERFORMANCE-20261029.md) |
| H052 | 2026-11-03 |  | 给 Strata 移植 DFlash2 草稿时，CPU 参考与 GPU 在一个长夹具上第 4 个草稿 token 不同。逐层定位到因果边界，但找不到可证实的单点缺陷，按停止条件放弃，D2 未开始。 |  | [reports/DF01-D1U-N2300-CAUSAL-STOP-20261103.md](../../../../projects/strata/strata_4090_128k_lab/reports/DF01-D1U-N2300-CAUSAL-STOP-20261103.md) |
| H053 | 2026-11-04 |  | Strata v0.2.10 对 v0.2.3：冷读首字中位快 2.7%，同输入暖态生成速度降 14.5%，两版任务都是 0/3，不升级。 |  | [reports/V0210-PT0-VERSION-COMPARISON-20261104.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0210-PT0-VERSION-COMPARISON-20261104.md) |
| H054 | 2026-11-20 |  | Strata 尾部专家跳过（rank 7）的任务级配对门：305 题最终通过 296 对 292，损害上界 1.62%，低于预登记的 5%；同一负载 decode 快 1.16 倍，保留。 |  | [reports/V0217-AGENT-GATE-20261120.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0217-AGENT-GATE-20261120.md) |
| H055 | 2026-11-20 |  | 同一开关的数值门：KL 0.047、top-1 一致率 93.4%，agent 片段 KL 0.136。数值差明显但任务级没有可测损害。 |  | [reports/V0217-TAILSKIP-KL-20261120.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0217-TAILSKIP-KL-20261120.md) |
| H056 | 2026-11-20 |  | v0.2.17 上，真实形态的 Pi 模拟（16 题、120 请求）4K–64K decode 约 142–143 tok/s，复用率 95%，读入约占 18% 时间。当天切为生产。 |  | [reports/V0217-PISIM-20261120.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0217-PISIM-20261120.md) |
| H057 | 2026-11-20 |  | 在 Pi 式会话上加 8-gram 索引，按最乐观的上界也只省 0.19% 的 decode 窗口，未写代码就关闭。 |  | [reports/V0217-C01-OFFLINE-20261120.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0217-C01-OFFLINE-20261120.md) |
| H058 | 2026-11-20 |  | Strata 数据优先重基线的决定：没有足够证据直接批准任何一条新的 4090 kernel 优化，先补观测和事件关联。 |  | [docs/00_EXECUTIVE_DECISION.md](../../../../projects/strata/strata_data_first_rebase_20261120/docs/00_EXECUTIVE_DECISION.md) |
| H059 | 2026-11-22 |  | v0.2.19 默认配置 decode 慢 13%（116.9 对 134.7 tok/s），关掉新的默认开关后只与现用版持平，不升级。 |  | [reports/V0219-UPGRADE-GATE-20261122.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0219-UPGRADE-GATE-20261122.md) |
| H060 | 2026-10-29 |  | OCR 选型以 Ovis 为主用候选：有全文参考的 49/105 份整页，严格 micro 字错误率 Ovis 4.6510%、Mini 5.5005%；但在较大的区域文字集合上 Mini 更低（2.7149% 对 4.0524%）。 |  | [reports/final-comparison-20261029.md](../../../../projects/ocr/minicpm-ocr-4090-plan-20261028/execution/reports/final-comparison-20261029.md) |
| H061 | 2026-10-29 |  | 三份完整 PDF 共 49 页、页并发 2 时，Ovis 每秒完成 0.2729 页，Mini 0.1303 页，2.0941 倍，95% 区间 [2.0362, 2.1667]；Mini 增加页并发反而变慢。 |  | [reports/final-comparison-20261029.md](../../../../projects/ocr/minicpm-ocr-4090-plan-20261028/execution/reports/final-comparison-20261029.md) |
| H062 | 2026-11-18 |  | 130K 多会话选型（一条长主会话为主，偶尔派一两个短搜索代理）首选 HyperQwen 0.33 单槽、DFlash2-7、6 GiB KV：热轮输出 154.7 tok/s，结构化正确 16/16；同测 NInfer MTP3 为 96.5 tok/s，工具常开时只有 5/16。 |  | [qwen38/qwen38-27b-4090-130k-multisession-20261118.md](../../../../projects/qwen38/qwen38-27b-4090-130k-multisession-20261118.md) |
| H063 | 2026-11-18 |  | 短请求高并发 C32 下，HyperQwen（vLLM 分支）FP8 KV 为 1,060.9 tok/s，是 NInfer 八槽 189.7 tok/s 的 5.59 倍，NInfer 余下请求在排队。 |  | [qwen38/qwen38-27b-4090-130k-multisession-20261118.md](../../../../projects/qwen38/qwen38-27b-4090-130k-multisession-20261118.md) |
| H064 | 2026-11-18 |  | 排序随负载反转：两个 128K 深会话各追加一小段时，NInfer 用 8.26 s，KVarN 双槽用 25.32 s，NInfer 快约 3 倍。 |  | [qwen38/qwen38-27b-4090-130k-multisession-20261118.md](../../../../projects/qwen38/qwen38-27b-4090-130k-multisession-20261118.md) |
| H065 | 2026-11-18 |  | 会话中途切换 tool_choice 会改写提示开头的工具定义，12 万 token 历史的前缀全部失效，NInfer 每次派发重算 123,731 token。前缀复用的风险主要在客户端请求形态。 |  | [qwen38/qwen38-27b-4090-130k-multisession-20261118.md](../../../../projects/qwen38/qwen38-27b-4090-130k-multisession-20261118.md) |
| H066 | 2026-11-26 | v3.0 | 决定自研（基于 Astral fork）前的调研判断：Inkling-2-Mini 的瓶颈是大量小算子而不是带宽，专用单模型引擎在 4090 上比通用框架快 2–4 倍。 | [推断] | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| H067 | 2026-11-26 | v3.0.5 | 立项后的首个基线：Astral 无草稿 143.1 tok/s，是同一 GGUF 下 llama.cpp 的 1.92 倍，“专用引擎更快”第一次得到自测支持。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| H068 | 2026-12-19 | v3.0.482 | 引入外部竞争者 Glimmer 1.5（llama.cpp）：13 个 pi 任务 × 3 遍全部通过，墙钟 1,409 s 对 Qwen4 自研引擎 454 s，3.1 倍；输出 token 是 1.22 倍。 |  | [glimmer_g2_20261219/README.md](../../../../ledger/tools/q4/results/glimmer_g2_20261219/README.md) |
| H069 | 2026-12-20 | v3.0.484 | 同为 xhigh 档的公平重测：Glimmer 66/72，Qwen4 64/72，差 +2.8 点，95% 区间 [−9.7, 15.3]，分不出高下；成功一次的期望耗时 363 s 对 291 s。Qwen4 保持默认。 |  | [glimmer_xhigh_20261220/README.md](../../../../ledger/tools/q4/results/glimmer_xhigh_20261220/README.md) |

## N · 负结果（55）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| N001 | 2026-12-21 | v3.0.487 | V2 把 HC 残差流的 mix/dz 改成多行分块写法，预期每轮省 0.1–0.25 ms；实测 mix 只省 0.033 ms，dz 每个宽度都更慢，每轮多花 0.050–0.073 ms。低于每轮 0.1 ms 的停止线，关闭。 |  | [q4_v2_20261221/README.md](../../../../ledger/tools/q4/results/q4_v2_20261221/README.md) |
| N002 | 2026-12-21 | v3.0.488 | V3 给专家 GEMV 按形状挑最快变体，按真实 pi 宽度分布加权后 kernel 时间之和每轮只省 0.066 ms（且是上限），低于 0.1 ms 停止线；紧凑版在 T8 的 down 上反而从 18.63 µs 涨到 25.29 µs。 |  | [q4_v3_20261221/README.md](../../../../ledger/tools/q4/results/q4_v3_20261221/README.md) |
| N003 | 2026-12-15 | v3.0.447 | 6 位稠密多行 kernel 压寄存器：设想 66 个寄存器限制了占用率，压到 51 个后宽度 8 从 9.80 变 11.33 ms（200K），溢出代价更大。与前两次改写一起，连续三次没有收益，暂停改这个 kernel。 |  | [w58/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w58/README.md) |
| N004 | 2026-12-15 | v3.0.446 | 6 位稠密 kernel 的 split-K 分段：窄宽度 3 省 0.18 ms，宽度 8 反而多 0.17–0.20 ms；真实流量以宽验证为主，默认关闭。 |  | [w56/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w56/README.md) |
| N005 | 2026-12-18 | v3.0.474 | launch 融合：原设想融合每步省 0.35–0.4 ms。已有实测是 ROUTER_FUSE 每步减少 80 次 launch 只省 30–60 µs，重估上限 0.15–0.2 ms/步（约 4%），补不上与 NInfer 约 0.5 ms 的差距，没有实现就暂停。 |  | [q4_w474_20261218/README.md](../../../../ledger/tools/q4/results/q4_w474_20261218/README.md) |
| N006 | 2026-12-16 | v3.0.452 | L3 持久 kernel：微基准里全网格同步每个边界 0.63–0.64 µs，graph 边界 0.78 µs，只便宜约 0.15 µs；折算上限约 3.5%，低于立项门 10%，不做。 |  | [w62/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w62/README.md) |
| N007 | 2026-12-16 | v3.0.452 | 部署配置下 decode 图内几乎没有设备空闲：并集空闲约 75 µs/步，占 1.5%，说明再减少 kernel 边界没有空间。 |  | [w63/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w63/README.md) |
| N008 | 2026-12-13 | v3.0.425 | 已有的两个 GEMV 开关重测：NARROW 让 plain 慢约 1%，ILP 在宽度 2–4 慢约 1%，NO_BENEFIT。瓶颈不是 block 数，而是每个 kernel 的串行段。 |  | [w11/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w11/README.md) |
| N009 | 2026-12-14 | v3.0.427 | 宽验证只预读 HC 权重进 L2：宽度 4 从 8.66 ms 变成 8.72–9.01 ms，三档预读距离都更慢，关闭。 |  | [w17/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w17/README.md) |
| N010 | 2026-12-14 | v3.0.426 | HC 走 tensor core 的微基准：单 token 每个 HC 步 13.62 → 18.10 µs；只有宽度 8 的 mix 变快。整体照搬不划算。 |  | [w16/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w16/README.md) |
| N011 | 2026-12-15 | v3.0.437 | 宽验证复用 prefill 的 HC 张量核路径：宽度 7–8 快 1.5–2.8%，宽度 4 慢约 1%，宽度 2–3 慢 4–7%，NO_GO。 |  | [w45/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w45/README.md) |
| N012 | 2026-12-18 | v3.0.476 | HC 权重改 Q8_0：标准集上每轮 token 比值 0.994（0.981–1.007），冷 prefill 32K +10.6%、200K +10.0%，两道门都不过，撤下。 |  | [q4_a0_20261218/README.md](../../../../ledger/tools/q4/results/q4_a0_20261218/README.md) |
| N013 | 2026-12-08 | v3.0.270 | plain decode 用 HC dz 的 Q8_0 版：预期约 4%，实测 65,536 只快 1.3%、短上下文 0.4%，还是有损改动，不采用。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| N014 | 2026-12-15 | v3.0.441 | IQ3_XXS 专家的 dq3 多行 kernel：444 个配对请求输出全同，但每轮 decode 比值 1.0040，没有变快，HOLD。 |  | [hx49/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hx49/README.md) |
| N015 | 2026-12-11 | v3.0.334 | 128×256 tile 的 int8 GEMM（s8_lwn）想缓解 L2 带宽瓶颈：逐位一致，但寄存器溢出，端到端慢 0.7–1.7%，NO_GO。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N016 | 2026-12-11 | v3.0.333 | IQ3 解码改用 256 线程：仍慢约 5%，说明瓶颈不在解码，结案。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N017 | 2026-12-14 | v3.0.431 | prefill 残差流整体改 BF16：greedy 门和速度都过，think 105 题 97 → 92 不过（判据 ≥ A−3），HOLD。后来换成 f16 残差流才上线。 |  | [hx37/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hx37/README.md) |
| N018 | 2026-12-14 | v3.0.432 | prefill MoE 输出改 f16：200K prefill 快约 2.5%，但 greedy 420 题 356 → 342，不过质量门，不再重试。 |  | [hx40/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hx40/README.md) |
| N019 | 2026-12-14 | v3.0.435 | 稠密主干权重降到 5 位：greedy 420 题 356 → 345，think 105 题只有 90，两道门都不过；同批的 6 位（356 / 96）通过并上线。 |  | [hq42/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hq42/README.md) |
| N020 | 2026-12-14 | v3.0.435 | 让 int8 GEMM 直接读 6 位打包权重：32K prefill +1.8%，200K +2.1%，不如每次 launch 先解包一次（只多 0.4–0.6%），弃用融合解包。 |  | [w36/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w36/README.md) |
| N021 | 2026-12-14 | v3.0.428 | LM head 改 NVFP4：每轮耗时 32K −6.1%、200K −3.9%，但每轮 token 4 组全部下降 3.1–4.2%，抵消收益，不上线。 |  | [hx35/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hx35/README.md) |
| N022 | 2026-12-15 | v3.0.436 | prefill 一次 launch 8,192 token：200K 冷 prefill −3.5%（约 0.55 s），但多占的工作区让主会话 KV 无法停放，每次子代理之后要多等约 15 s，保持 4,096。 |  | [w43/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w43/README.md) |
| N023 | 2026-12-10 | v3.0.314 | 用锁页内存加速 prefill 上传：204,800 token ±0.1%，无收益；所针对的“约 5 ms 上传空隙”其实是 decode 图在执行。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N024 | 2026-12-15 | v3.0.448 | 索引器 block 键改 f16：200K 每轮快约 2.2%（0.9778），32K 的 ms/token 1.018 不过门；两次门都 HOLD，没有上线。 |  | [hx54b/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hx54b/README.md) |
| N025 | 2026-12-14 | v3.0.429 | 草稿尾部重选（SoloSpec 思路，重选只花 0.03 ms）：重选轮接受数只有新草稿的 33–37%，200K 每 token 反而慢 8.9%，关闭。 |  | [w23/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w23/README.md) |
| N026 | 2026-12-14 | v3.0.429 | 草稿置信度下限 0.35 复查：0.30–0.45 区间是平的，差异都在单次运行噪声内，NO_BENEFIT，保持 0.35。 |  | [w24/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w24/README.md) |
| N027 | 2026-12-23 | v3.0.500 | 更宽的验证（9–16 行）与按成本截断草稿：4 路吞吐按真实接受率推算 0.753 对 0.765 tok/ms，更差；换截断规则最多再得 0.4%，都不做。 | [推断] | [q4_kv3_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv3_20261222/README.md) |
| N028 | 2026-12-24 | v3.0.507 | 整块校验草稿：实测 +0.36% / +0.53%，离线 36 种设置最好 +1.20%，低于事先定的 1.5%，补丁不进 fork。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| N029 | 2026-12-18 | v3.0.464 | 跨请求的草稿缓存（DS）：真实范围内 decode 只快 0.1–1.8%、墙钟 0.1–1.0%，远低于 +4% 门；只有把同题重放算进去才到 1.3–4.2%。 |  | [q4_ds_20261218/README.md](../../../../ledger/tools/q4/results/q4_ds_20261218/README.md) |
| N030 | 2026-12-15 | v3.0.440 | suffix / lookup 加长草稿：长文复述的事后最优上限 +11% 到 +44%，但可实现的门控策略都在 ±6% 内，对话类为 0，DEFERRED。 | [推断] | [qwen4/Qwen4_4090_Limit_First_Plan_20261213.md](../../../../projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md) |
| N031 | 2026-12-06 | v3.0.224 | DMTP 草稿不移植：模型卡口径接受长度只有现用 DFlash2 的 0.83–0.87 倍，乐观上界 1.05 倍，低于立项门 1.18–1.22 倍。 | [推断] | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N032 | 2026-12-06 | v3.0.222 | MTP 作默认草稿：每 token 耗时几何平均最好也是 DFlash2 的 1.364 倍（深度 2），长文上 DFlash2 快 19%，MTP 只作可选。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N033 | 2026-12-22 | v3.0.492 | GPT 代码复核的五个性能猜想逐项实测后都不做：每轮 7 次同步上传现共约 50 µs，最多省约 28 µs，低于立项线 0.1 ms。 |  | [q4_p0p1_20261222/README.md](../../../../ledger/tools/q4/results/q4_p0p1_20261222/README.md) |
| N034 | 2026-12-22 | v3.0.495 | GPU 发起的 DMA：调研后不采纳，本机瓶颈是 PCIe Gen3 带宽，不是提交开销。 | [推断] | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N035 | 2026-12-13 | v3.0.413 | 循环三遍（T3）能力基线：think 长度减少 16% 和 9%，但墙钟增加 72%–75%。按合同 PASS，却没有部署价值，不上线。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| N036 | 2026-12-16 | v3.0.451 | v2.2 循环 adapter 能力测试（Q1）：第一段结束后按预登记的无效停止规则判 NO_SIGNAL，整条线停止；三遍推理只有 121 tok/s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N037 | 2026-11-28 | v3.0.27 | K12 按 16 字节加载重排 Q8_0 dp4a kernel：预期 decode 快 10–13%；实测 8 字节加载反而慢 36%，K 切 8 份只快 1.6%，NO_BENEFIT。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N038 | 2026-11-29 | v3.0.35 | K14 激活函数融合：零成本上限也只占 1K decode 8.009 ms 的 1.4%，低于自定的 3% 线，未写代码即停。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| N039 | 2026-11-29 | v3.0.33 | K15 与 K18 第 4 步：多行注意力约 70% 时间在逐行计算、27% 在加载，异步加载的上限只有 1.6%，收尾。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N040 | 2026-11-29 | v3.0.31 | K18 转置 butterfly：逐位一致，但一轮只快 2%–4%，不合入。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N041 | 2026-11-28 | v3.0.29 | K18 把注意力分组加宽到 16 个 KV：每个全局 visit 128K 从 403 变 897 µs，200K 从 629 变 1,397 µs，更慢。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| N042 | 2026-12-01 | v3.0.70 | K20 KV8 注意力预读：decode 128K +6.2%、200K +8.3%，但按原文的整请求门，200K 256 token 省 0.181 s 没超出散布 0.229 s，先判 NO_BENEFIT。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N043 | 2026-11-29 | v3.0.35 | T47 尾部专家剪枝：能带来 3% 以上速度的档位 KL 均值都 ≥ 0.016，超过限值 0.005 三倍多，NO_BENEFIT。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N044 | 2026-11-28 | v3.0.20 | 草稿 base head 低比特筛选（T26）与尾段 prefill 裁剪（T27）：head 只占一轮 4.8%（门 5%），裁剪只快 2.2–4.0%，都不做。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N045 | 2026-11-28 | v3.0.20 | T28 影子跳读历史 KV：即使用 oracle 只保留一半，最大漏失仍有 0.22–0.37，可证明安全的跳读为零，停止。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N046 | 2026-11-28 | v3.0.20 | 减少循环遍数做目标近似（T32/T34）：A4 单遍一致率 0.90/0.94，加草稿 200.2 tok/s，不如原路径加草稿，T34 NO_BENEFIT。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N047 | 2026-12-04 | v3.0.159 | T58 LoopCD 自蒸馏代理：留出集一致率 0.927，低于门 0.967；相邻两遍的更新方向相反（余弦中位数 −0.456），外推思路不成立。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N048 | 2026-12-04 | v3.0.156 | R17 部署模型少跑一遍：prefill 约降到 0.73–0.74 倍，但 KL 均值按各自限值超限 4.6–12.4 倍，对部署模型结案。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N049 | 2026-12-01 | v3.0.49 | T37 训练草稿阶段 A：8 次运行全部完成，学习曲线面积差中位 +0.596、p 0.87，筛选不过，按预注册不跑阶段 B。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N050 | 2026-12-03 | v3.0.125 | K22-N1 prefill 专家 int8 激活：B 组 KL 比值 2.36 / 2.81 / 2.04，超过门 2，FAIL。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N051 | 2026-12-03 | v3.0.138 | K22-N3 注意力 PV 用 f16 累加：三个长度快 1.10% / 1.43% / 4.65%，32,768 未达 2% 门，不跑完整质量门。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N052 | 2026-12-04 | v3.0.154 | K22-N4：130,944 只快 0.15%、200,704 快 0.36%，门槛 3%，关闭。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N053 | 2026-12-04 | v3.0.164 | K22-A 2b 把注意力概率 P 也压成 FP8：误差比 1.443 / 1.502 / 1.527，65,536 以上超过门 1.5，不做。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N054 | 2026-12-05 | v3.0.185 | prefill 块长 2,048 → 4,096：快 5.0%–6.8%，但峰值多约 1.35 GiB，200,704 上 23,808 MiB 超过 23,500 MiB 限，NO_FIT。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| N055 | 2026-12-04 | v3.0.173 | K22-P 把四个注意力投影合成一次分组张量核启动：三档 prefill 快 1.01% / 0.99% / 0.88%，门槛 2.0% / 1.5% / 1.0%，NO_BENEFIT。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |

## P · 预测对实测（40）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| P001 | 2026-12-18 | v3.0.478 | V1 稠密 6 位多行 kernel：预测宽度 8 每次验证省 0.8–1.0 ms，实测省 0.255 ms（−3.0%），约为预测的四分之一。 |  | [q4_v1_20261218/README.md](../../../../ledger/tools/q4/results/q4_v1_20261218/README.md) |
| P002 | 2026-12-21 | v3.0.487 | V2 HC 多行：复盘文档预测每轮省 0.1–0.25 ms，实测 mix 只省 0.033 ms，dz 反而更慢，关闭。 |  | [q4_v2_20261221/README.md](../../../../ledger/tools/q4/results/q4_v2_20261221/README.md) |
| P003 | 2026-12-21 | v3.0.488 | V3 专家 kernel：预测带宽效率到 90% 时每轮省约 0.4 ms，微基准按真实宽度加权只省 0.066 ms（上限），关闭。 |  | [q4_v3_20261221/README.md](../../../../ledger/tools/q4/results/q4_v3_20261221/README.md) |
| P004 | 2026-12-21 | v3.0.490 | S4-a 采样阶段改在设备上定阈值：预测每轮省 0.25–0.30 ms，实测每轮 7,989.8 → 7,824.6 µs，省 0.165 ms（比值 0.9793，102 个真实请求）。 |  | [q4_s4a_20261221/README.md](../../../../ledger/tools/q4/results/q4_s4a_20261221/README.md) |
| P005 | 2026-12-18 | v3.0.476 | HC 改 Q8_0 的接受率：单一文本上每轮 token 1.88 → 2.25/3.28（+20% 到 +74%），420 题标准集实测 5.733 → 5.696（−0.6%）。 |  | [q4_a0_20261218/README.md](../../../../ledger/tools/q4/results/q4_a0_20261218/README.md) |
| P006 | 2026-12-23 | v3.0.499 | 两会话合批 decode：按 Pi 回放预测合计吞吐 1.19–1.35 倍，真实轮次重放实测 1.108 倍。 |  | [q4_kv3_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv3_20261222/README.md) |
| P007 | 2026-12-23 | v3.0.499 | 四会话合批 decode：预测 1.12–1.51 倍，真实轮次重放实测 1.305 倍，落在区间内；但没到方案自定的 1.4 倍门。 |  | [q4_kv3_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv3_20261222/README.md) |
| P008 | 2026-12-06 | v3.0.227 | Q4-14c prefill 按专家归组：预测长提示 prefill 少约 35%，实测快 14.8%–15.1%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P009 | 2026-12-04 | v3.0.173 | K22-P 注意力投影合并：预测 32,768 prefill 快 3%–5%，实测 1.01%，未过 2% 门。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P010 | 2026-12-03 | v3.0.136 | K22-I 逐元素 kernel 精简：预测 32,768 prefill 省 130–200 ms，剖析实测 kernel 总时间少 73.9 ms，合入。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P011 | 2026-12-03 | v3.0.117 | K22-D 稠密 GEMM 改 mma4：预测 32,768 prefill 快 4%–7%，实测 4.66%，落在区间下端，合入。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P012 | 2026-12-02 | v3.0.100 | K22-A 第 1 步 KV8 预读：预测 130,944 prefill 约 −9%，第一版实测 −4.79%，差一点没过 5% 门；改进的 1b 到 −9.72% 才合入。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P013 | 2026-12-01 | v3.0.72 | K24 复用 prefill 图：按 capture 占比预测 128K / 200K 省 2.1% / 1.8%，冷请求实测各省 1.2%–1.4%，合入。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P014 | 2026-12-02 | v3.0.78 | K25 单行 NVFP4 专家 kernel：预测每步省约 0.32 ms，1K decode 实测 147.0 → 151.3 tok/s，折合约 0.19 ms/步。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P015 | 2026-12-02 | v3.0.89 | T55 按累积接受概率截窗：离线预测五个上下文桶快 4.5%–16.4%，端到端总体快 6.9%，短桶只有 1.55%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P016 | 2026-11-28 | v3.0.25 | T43 换 DFlash2 草稿：按成本表预测混合负载 +19%–26%，按同一协议实测对 DSpark +13%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P017 | 2026-11-28 | v3.0.26 | T43 最大上下文：预测开草稿可回到 132,096 token，实测只能到 122,880，131,072 即 OOM。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P018 | 2026-11-28 | v3.0.29 | T44 FP8 KV：预测 128K decode 从 73.7 到 95–105 tok/s（+29%～+42%），实测同批 87.7 → 90.6（+3.3%）。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P019 | 2026-11-28 | v3.0.29 | K18 提高 KV8 在途加载：预测上限 128K +18%、200K +25%，实测 128K 90.6 → 99.6（+9.9%）、200K 74.4 → 84.2（+13.2%）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P020 | 2026-11-28 | v3.0.27 | K12 注意力投影重排：预测 decode 快 10%–13%，实测 K 切 8 份只快 1.6%，8 字节加载反而慢 36%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P021 | 2026-12-01 | v3.0.70 | K20 KV8 注意力流水：预测上限 128K / 200K 每步省 0.84 / 1.31 ms，实测 99.9 → 106.1、85.2 → 92.3 tok/s，折合约 0.58 / 0.90 ms，约七成。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P022 | 2026-12-13 | v3.0.425 | 专家 int8 激活：微基准推算每轮省 2%–3%，HTTP 实测 32K 2.8%、200K 7.6%，长上下文低估。 |  | [qwen4/Qwen4_4090_Limit_First_Plan_20261213.md](../../../../projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md) |
| P023 | 2026-12-14 | v3.0.435 | 6 位稠密权重：预测 plain 每步省 0.35–0.4 ms，实测 8K 4.77 → 4.27 ms（省 0.50），32K 省 0.35 ms，达到或超过预测。 |  | [qwen4/Qwen4_4090_Limit_First_Plan_20261213.md](../../../../projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md) |
| P024 | 2026-12-14 | v3.0.435 | 同一改动在多行验证上：预测同样省 0.35–0.4 ms，实测每轮只省约 0.1–0.3 ms。 |  | [qwen4/Qwen4_4090_Limit_First_Plan_20261213.md](../../../../projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md) |
| P025 | 2026-12-14 | v3.0.431 | prefill HC 与残差流改 16 位：预测 200K prefill 省 1.0–1.3 s，实测 17,049 → 16,486 ms，省 0.56 s。 |  | [hx39/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/hx39/README.md) |
| P026 | 2026-12-15 | v3.0.444 | HC mix 走张量核：预测宽度 8 每次上限省约 0.9 ms，实测省 0.52 ms，上线。 |  | [w53/README.md](../../../../ledger/tools/q4/results/q4_l1_20261213/w53/README.md) |
| P027 | 2026-12-16 | v3.0.455 | 提示查找（Lookup）墙钟：按真实轮次回放预测约快 5%，按等量输出折算实测 +3.8%。 |  | [qwen4/Qwen4_4090_Limit_First_Plan_20261213.md](../../../../projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md) |
| P028 | 2026-12-08 | v3.0.252 | M4-E 让 prefill 的主机侧输入与 GPU 计算重叠：预测 204,800 prefill 省约 7%（约 4 s），实测省 5.3%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P029 | 2026-12-07 | v3.0.244 | prefill 块长 128 → 1,024：预测 204,800 prefill 省约 30 s（24%），扫描实测 127.1 → 83.56 s，省约 43.5 s，低估。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P030 | 2026-12-07 | v3.0.236 | Q4-17 不带草稿的 204,800 余量：账本预测 929 MiB，实测 918 MiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P031 | 2026-12-07 | v3.0.241 | 权重改单一连续区：预测省约 252 MiB，实测 246 MiB。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P032 | 2026-12-07 | v3.0.241 | 草稿改 Q8_0：预测上界 358 MiB，实测省 238 MiB。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P033 | 2026-12-07 | v3.0.243 | 带 DFlash2 的 204,800 余量：预测 500–529 MiB，实测 528.5 MiB，容量闭合。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P034 | 2026-12-07 | v3.0.244 | prefill 块长每加 1 token 的工作区：预测约 256 KiB（0.25 MiB），实测约 1.23 MiB，低估约 5 倍。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P035 | 2026-12-06 | v3.0.208 | 循环三遍比一遍多占显存：16K 下预测 322 MiB，实测 324 MiB。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| P036 | 2026-12-08 | v3.0.252 | H-S 方案把路由专家换成 IQ3_S：预测省 4.66 GiB，实测权重少 4.66 GiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P037 | 2026-12-22 | v3.0.497 | 统一 KV 池每 4,096 token：方案预测 45.6 MiB，实测 40 MiB。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P038 | 2026-12-04 | v3.0.156 | R17 部署模型少跑一遍：算术预测 prefill 上界省约 25%，实测降到 0.73–0.74（省 26%–27%）；质量不过，关闭。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| P039 | 2026-12-23 | v3.0.499 | 草稿微调：离线在 12-20 Pi 重放集上每轮接受 +6.4%，引擎里草稿轮每 token −6.1%，整体 −3.6%（95% 区间 −8.3% 到 +1.2%）。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| P040 | 2026-12-24 | v3.0.507 | 整块校验草稿：离线 36 种设置最好 +1.20%，实测 +0.36% / +0.53%，关闭。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |

## C · 更正与事故（35）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| C001 | 2026-11-29 | v3.0.31 | 原写 K18 后 200K DFlash2 投机 128.9 → 215.4 tok/s，更正为 141.2 → 192.5。工具用“整轮减另一次 prefill”算 decode，长上下文误差大；由 kernel 耗时对不上而发现，v3.0.28–30 的长上下文投机吞吐全部作废。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C002 | 2026-12-18 | v3.0.470 | 原写不带草稿 decode 8K / 200K 为 202 / 184 tok/s，更正为服务路径 228–233 / 206。原数取自剖析工具墙钟，每 token 含约 0.64 ms 主机端 argmax。已发布到 fork README，次版更正。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C003 | 2026-12-10 | v3.0.314 | 原判 prefill 块间约 5 ms 空闲是上传等待，还据此试了锁页内存；更正为 decode 步的 CUDA 图在执行，追踪工具默认不逐个列图内 kernel。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C004 | 2026-12-13 | v3.0.408 | 原写每轮有 1.7–2.3 ms（15–20%）kernel 外间隙，更正为大部分是 nsys 节点级追踪自身的开销：同一负载 nsys 下每轮 12.57 ms，直接测 9.95 ms。 |  | [docs/07_tasks.md](../../../../ledger/docs/07_tasks.md) |
| C005 | 2026-12-08 | v3.0.255 | 原写 H-S 的 decode 比原权重慢 12%（跨会话比较），同会话背靠背重测为慢 6.9%（65,536）和 2.8%（204,800）。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C006 | 2026-12-06 | v3.0.212 | 投机倍数 1.30 / 0.91 / 0.67 / 0.83 更正为 1.263 / 0.903 / 0.674 / 0.804：原来按产出 token 平均，末轮多产出又被丢弃的 token 也算了进去。由用户转来的复核意见发现。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C007 | 2026-12-16 | v3.0.453 | 回放 lookup 时假设一轮可验证 8–16 个草稿 token，实际接口一轮最多 8 行（草稿加 anchor），按上限 7 重算。用户另指出评估器只索引 anchor 位置，漏了已接受的 token。 |  | [qwen4/Qwen4_4090_Limit_First_Plan_20261213.md](../../../../projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md) |
| C008 | 2026-12-23 | v3.0.499 | 草稿微调首版得到“每轮 +34%”，作废：按会话随机留出，但首条用户消息与训练会话几乎相同（相似度中位数 1.00）。改按日期和来源隔开后，整天留出的 12-22 会话每 token −17.7%。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| C009 | 2026-12-20 | v3.0.484 | Glimmer G3 报告的“xhigh 档”实际以 high 档发出（客户端配置漏了映射），该节结论作废，公平重跑后成功率 66/72 对 64/72，分不出高下。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C010 | 2026-12-19 | v3.0.483 | Glimmer high 档成功率领先 +11.1 点 [4.2, 19.4]，盲评发现 s12 隐藏测试漏查 MySQL 兼容性，补上后变为 +8.3 点 [−1.4, 18.1]，区间含 0。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C011 | 2026-12-07 | v3.0.240 | 跨模型长文检索里 Inkling 得分低，原因是 max_tokens 64 截断了思考，判为无效；放宽到 1,024 token 后两边都是 28 / 28。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C012 | 2026-09-10 |  | NInfer extreme v2 报告“W5 比 MTP3 慢 18.5%”作废：每个样本只生成 5 个 token，且几乎全部命中缓存，量到的是固定开销。 |  | [extreme_v2/REPORT.md](../../../../benchmarks/results/qwen38-4090-compare/extreme_v2/REPORT.md) |
| C013 | 2026-11-23 |  | Strata v0.2.20 初测快 4.4%，是上游把无采样参数的请求改成贪心、草稿接受率变高造成的；采样对齐后慢 9.9%（117.7 对 130.6 tok/s），不升级。 |  | [reports/V0220-UPGRADE-GATE-20261123.md](../../../../projects/strata/strata_4090_128k_lab/reports/V0220-UPGRADE-GATE-20261123.md) |
| C014 | 2026-10-28 |  | OCR 对比中 Ovis 的分辨率参数放错层级，没有控制住缩放；改到顶层后视觉 token 由 8,580 变 8,025，两边输入才可比，此前相关结果重跑。 |  | [minicpm-ocr-4090-plan-20261028/execution-report.md](../../../../projects/ocr/minicpm-ocr-4090-plan-20261028/execution-report.md) |
| C015 | 2026-11-26 | v3.0.8 | 数值门 num-2 在 A、B 两组都判 FAIL，分析后认定是规则自身的两个缺陷：窗口最大值被极小概率 token 主导；绝对限值不能跨位置分布迁移。改为同位置配对比值的 num-3，并用新的保留集判定。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C016 | 2026-11-26 | v3.0.7 | V7 复判里“1.18 ≤ 3.15”“0.0147 ≤ 0.0284”两侧不是同一统计量（一侧 u16 截断 log-prob，一侧 float32 原始 logits），该 PASS 改为有条件通过，统一口径后在 T19 复判。 |  | [docs/05_validation.md](../../../../ledger/docs/05_validation.md) |
| C017 | 2026-12-02 | v3.0.74 | K20 注意力流水的整请求门原写“事先写死”，实际输出长度和散布规则是看到 decode 数据后才定的，如实更正。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C018 | 2026-12-22 | v3.0.497 | 多会话搬运成本门“≤ 1.03”没写按组还是合并；合并口径 1.0244 通过，但按单组看 13 组有 4 组超过。口径是看过数据后定的，报告中写明。 |  | [q4_kv2_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv2_20261222/README.md) |
| C019 | 2026-11-27 | v3.0.18 | 把 dp4a 用于 decode 后无草稿从 143.1 提到 156.6 tok/s 并记 PASS，但质量门漏跑了 T20；补跑后 B 组 KL 最大值比 3.55（门 2），撤回，回到 142.0 tok/s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C020 | 2026-12-01 | v3.0.66 | 训练环境任务 LPW02 的 PASS 先后撤回两次：第一次验收条件没有回执，第二次有空检查、未设种子、滑窗没越过等问题。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C021 | 2026-12-18 | v3.0.475 | 原写 NInfer 每步读约 2.8 GB 权重、比我们多，据此断定差距在 kernel 效率；解析它的权重文件头后更正为 2.340 GB，比我们 2.666 GB 少 12%，约四成差距来自 HC 的格式。 |  | [q4_dig475_20261218/README.md](../../../../ledger/tools/q4/results/q4_dig475_20261218/README.md) |
| C022 | 2026-11-26 | v3.0.5 | T13 初稿把草稿接受率低归因于提示缺少生成标记，是误判：Inkling 模板本来没有生成标记，模型自己先输出它。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C023 | 2026-12-02 | v3.0.89 | 小 kernel 改多 CTA 的上界原估 +6%，用同表中已有的 288 CTA kernel 对照后更正为约 +1.6%，后来按图内空隙再定为 1.5%–2%，暂缓。 | [推断] | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C024 | 2026-12-02 | v3.0.78 | K25 汇总脚本 v1 会接受伪造回执（复制轮次、0 token、重复行），由外部评审指出并复现；改为先逐项对照原始日志，第一次的 KEEP 不作依据，重跑后采用。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C025 | 2026-12-06 | v3.0.198 | 草稿比较器按“有这个 arm 的提示”合并，一条提示缺对照时仍会 PASS；原始数据在任何判定下都会被删除。用合成数据复现后，改为逐提示检查四个对照。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C026 | 2026-10-20 |  | NInfer V3 评审发现统计工具对 p95 规则静默忽略，恶化 100 倍仍判 PASS，不接受其结论。 |  | [ninfer/ninfer-hyperqwen-v3-review-29-20261020.md](../../../../projects/ninfer/ninfer-hyperqwen-v3-review-29-20261020.md) |
| C027 | 2026-12-01 | v3.0.53 | 断连测试脚本 T59 在 HTTP 客户端失败时仍返回 0；新判定脚本逐格核对，并堵住端口被旧服务占用、两臂同一二进制等四类假通过。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C028 | 2026-11-26 | v3.0.9 | prefill 两次运行不逐位一致，根因是两条拆分路径用 float atomicAdd 合并，舍入取决于完成顺序；改为各写工作区再按固定顺序归约，16 token prefill 多 2.5%。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C029 | 2026-11-27 | v3.0.14 | 为拆分路径加的 GEMM 自测，输入平面全为零，等于没测；补写有效输入后先在旧代码上复现失败，再确认修复。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C030 | 2026-12-05 | v3.0.183 | 数值检查用的最大值函数会跳过 NaN，非有限值可能漏过；改为先数非有限值再比较原始值。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C031 | 2026-12-24 | v3.0.508 | 第一次部署因脚本注释里的百分号出错，自动回滚到旧版本；修好后重新部署成功，换版本停 50 s。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C032 | 2026-12-23 | v3.0.499 | 多会话与草稿微调阶段共停生产 26 次、约 6 小时 20 分，其中 4 次是脚本或显存错误造成的白停。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C033 | 2026-12-25 | v3.0.511 | v3.0.510 声称用新预设重放真实请求，实际仍用生产环境变量，因为门控脚本没读启动参数；次版用预设重跑，逐位相同，结论成立。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C034 | 2026-12-07 | v3.0.232 | 队列里的构建步调用的 IO 保护脚本把队列自己当成计时阶段，结果没有编译也没有跑任何门；加标志跳过后修复。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| C035 | 2026-12-01 | v3.0.66 | 分析模型输出时曾在没有隔离的环境执行模型生成的代码，违反自定规则；事后静态扫描 201 个代码块没有发现危险调用，沙箱完成前停止执行。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |

## S · 环境与补充（29）

| 编号 | 日期 | 版本 | 结论 | 标签 | 来源 |
|---|---|---|---|---|---|
| S001 | 2026-11-26 | v3.0 | 显卡为 RTX 4090，24,564 MiB 显存。 |  | [docs/02_site_and_safety.md](../../../../ledger/docs/02_site_and_safety.md) |
| S002 | 2026-11-26 | v3.0 | 主机为 Xeon Silver 4216（16C/32T）、62.46 GiB 内存、无 swap；PCIe Gen3 x16，锁页内存到显存约 8.1 GB/s。 |  | [docs/02_site_and_safety.md](../../../../ledger/docs/02_site_and_safety.md) |
| S003 | 2026-11-26 | v3.0 | Inkling 每层 128 个专家，每 token 激活 8 个。 |  | [docs/01_model.md](../../../../ledger/docs/01_model.md) |
| S005 | 2026-12-22 | v3.0.494 | 12-18 以来的真实流量里，会话重叠只占忙碌时间的 0.11%。 |  | [qwen4/Qwen4_4090_多会话并发与统一KV调度方案_20261222.md](../../../../projects/qwen4/Qwen4_4090_%E5%A4%9A%E4%BC%9A%E8%AF%9D%E5%B9%B6%E5%8F%91%E4%B8%8E%E7%BB%9F%E4%B8%80KV%E8%B0%83%E5%BA%A6%E6%96%B9%E6%A1%88_20261222.md) |
| S006 | 2026-12-22 | v3.0.499 | 同一份微调草稿，离线每轮 token 数在 12-22 真实会话上 2.741 → 3.536（+29%）。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| S007 | 2026-12-22 | v3.0.499 | 同一份微调草稿，离线每轮 token 数在公开数据上 2.679 → 2.903（+8%）。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| S008 | 2026-12-22 | v3.0.499 | 同一份微调草稿，离线每轮 token 数在另一组 Pi 重放集上 3.872 → 4.120（+6.4%）。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| S009 | 2026-12-22 | v3.0.499 | 训练所用的 1,115 个会话只有 38 类任务，测试日的会话与它们相近；收益取决于以后的流量像不像训练数据。 | [推断] | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| S010 | 2026-12-24 | v3.0.507 | 只用前几天数据重训，对最新两天只好 0.5%；加入同几天的会话再好 1.7%。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| S011 | 2026-12-04 | v3.0.159 | A4 只跑两遍就读出，与三遍的贪心一致率 0.929、KL 均值 0.0325。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| S012 | 2026-12-04 | v3.0.159 | A1 只跑两遍就读出，与三遍的贪心一致率 0.759、KL 均值 0.482。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| S013 | 2026-12-05 | v3.0.185 | 封存盲测三遍推理通过率：底座 0.7500，自蒸馏 0.7448–0.7513，深遍教师 0.7917–0.7982。 |  | [lpw07eval_20261204T161836Z/summary.txt](../../../../ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt) |
| S014 | 2026-12-05 | v3.0.185 | 同一盲测的数学题上各臂持平（底座 0.578，深遍教师 0.594–0.599）。 |  | [lpw07eval_20261204T161836Z/summary.txt](../../../../ledger/tools/t52/results/lpw07eval_20261204T161836Z/summary.txt) |
| S015 | 2026-12-24 | v3.0.505 | C32 盲测：未训练两遍 NLL 3.205、准确率 0.281；三遍 2.200、0.453。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| S016 | 2026-12-24 | v3.0.505 | 用标准答案直接训练控制器的参照臂，两遍 NLL 1.991、准确率 0.484，好于三遍教师蒸馏。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| S017 | 2026-12-24 | v3.0.505 | 控制器增量也改善三遍推理（NLL 2.200 → 2.031）。 |  | [d1/g3_confirm_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d1/g3_confirm_summary.txt) |
| S018 | 2026-12-24 | v3.0.505 | D5 模拟（Base 三遍）：整体 INT8 的 KL 均值 0.03289，只保护第 1 遍 0.01231，只保护最后一遍 0.03334（没有改善）。 |  | [d5/d5_summary.txt](../../../../projects/inkling/Colab_A100_Loop_Exploration_20261224/metrics/d5/d5_summary.txt) |
| S019 | 2026-12-18 | v3.0.475 | 与 NInfer 的解码差距约四成来自超连接矩阵的格式，其余在内核效率。 |  | [ledger/CHANGELOG.md](../../../../ledger/CHANGELOG.md) |
| S020 | 2026-12-24 | v3.0.507 | 校验轮的小核合并：102 个请求逐位相同，每轮 7.512 → 7.366 ms（−1.94%）。 |  | [q4_next24_20261224/README.md](../../../../ledger/tools/q4/results/q4_next24_20261224/README.md) |
| S021 | 2026-12-17 | v3.0.461 | 生产引擎的活动会话容量为 206,848 token。 |  | [qwen4/Qwen4_多会话KV分层与调度方案_20261217.md](../../../../projects/qwen4/Qwen4_%E5%A4%9A%E4%BC%9A%E8%AF%9DKV%E5%88%86%E5%B1%82%E4%B8%8E%E8%B0%83%E5%BA%A6%E6%96%B9%E6%A1%88_20261217.md) |
| S022 | 2026-12-22 | v3.0.499 | 第一版草稿（只用私人流量训练）在另一组 Pi 重放集上离线每轮 token 数为 3.872 → 4.093（+5.7%）；加入公开数据的第二版为 4.120（+6.4%）。 |  | [q4_draftft_20261222/README.md](../../../../ledger/tools/q4/results/q4_draftft_20261222/README.md) |
| S023 | 2026-12-22 | v3.0.495 | 统一 K/V 池按 2 MiB 物理块按需映射 K/V，每会话其余固定状态约 408 MiB（含 FP8 缩放、索引、GDN、PLE、草稿环）常驻映射，4 会话 CUDA 图在池外多占 232 MiB。 |  | [q4_kv1_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv1_20261222/README.md) |
| S024 | 2026-12-22 | v3.0.495 | 统一 K/V 池设为 5,120 MiB 时，交错门控测试中最低剩余显存为 1,543 MiB（旧停放路径跑同组测试最低 857 MiB）。 |  | [q4_kv1_20261222/README.md](../../../../ledger/tools/q4/results/q4_kv1_20261222/README.md) |
| S025 | 2026-12-13 | v3.0.415 | 首次上线配置按容量预分配：单会话状态 2,614,918,144 B（2,493.8 MiB），tmax 4,096 工作区 1,075,783,680 B（1,025.9 MiB）；实测显存读带宽 945.9 GB/s、D2D 拷贝 931.8 GB/s。 |  | [20261213/q4-16-acceptance.md](../../../../ledger/research/20261213/q4-16-acceptance.md) |
| S026 | 2026-12-17 | v3.0.461 | 62.46 GiB 无交换分区主机上，锁页内存涨 18.4 GB 会挤走约 15.7 GB 文件页缓存，使模型分片与 20.02 GiB PLE/词嵌入表掉出页缓存，每请求读表耗时由 71–77 ms 恶化到 671–706 ms。 |  | [q4_hp_20261217/README.md](../../../../ledger/tools/q4/results/q4_hp_20261217/README.md) |
| S027 | 2026-12-04 | v3.0.159 | T58 中 A1 的合并探针（L0 all −0.029，57.4% 为负）拆开后，跨遍注意力残差库（L0 a）余弦中位数为 −0.111（72.8% 为负），主干流（L0 cur）为 +0.024（46.8% 为负）。 |  | [20261204T062834Z/verdict.txt](../../../../ledger/tools/t58/results/20261204T062834Z/verdict.txt) |
| S028 | 2026-12-25 | v3.0.514 | C32 控制器增量（s4090）144 个门矩阵的精确 float64 奇异值分解显示平均稳定秩为 2.76 / 64（三独立种子平均后为 2.55 / 64，秩 4 累计能量 66.1%、秩 8 为 77.2%），delta_query 仅占总能量的 0.68%。 |  | [svd_tools/README.md](../../../../projects/research/c32_prep_20261225/svd_tools/README.md) |
| S029 | 2026-12-25 | v3.0.514 | 同一批 128 道训练模板上，C32 软标签增量（s4090）与三遍硬标签增量（c32_hard）的全局余弦为 0.583（前 4 左奇异子空间重叠 0.450），与两遍硬标签增量（c22_hard）降至 0.314（重叠 0.246）；跨种子重叠为 0.395–0.442。 |  | [svd_tools/README.md](../../../../projects/research/c32_prep_20261225/svd_tools/README.md) |
| S030 | 2026-12-25 | v3.0.514 | 针对 C32 缺失对照，已在 CPU 侧备齐引擎增量加载分支（exp/c32-delta，零运行时开销）、12 组奇异谱匹配负控、144 对反事实多 token 探针（mt_probe_v1）及等步长 c22_kl 与温度校准脚本。 |  | [c32_prep_20261225/README.md](../../../../projects/research/c32_prep_20261225/README.md) |
