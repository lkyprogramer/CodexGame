# SRFT / LoopKV / ResidualQuant / KIVI / KVQuant 与官方上下文声明核查

> v3.0.28 外部方案核实（2026-11-28 下午）：子代理只读核查报告，原文保存。文中 scratchpad 路径是本机临时目录，可能已清理；仓库路径与行号对应当时的 fork 工作区（`d1f4012` 加未提交的 KV8 改动）。外部仓库浅克隆在本机 `/root/github/inkling-research/repos/`（`inkling-1m-mlx` `51e1653`、`ResidualQuant` `f4c3ccc`），论文文本在 `papers/`。

我已核实这四类来源，这次只读，没有改任何仓库或文档。主要结论有三条：

- **SRFT 的方法确有出处，但 1M 的结论证据很薄。** 256K–1M 的计时用的是随机合成数据，不是模型自己的 KV。
- **官方只说"最多支持 1M"，没说"原生 1M"。** 官方公布的长上下文成绩最长只到 256K–512K。
- **最值得先做的是让 GQA 的 3 个 query head 和 verify 行共用同一次 KV 读取。** 但 SRFT 只提供了 q_len=1 的先例，verify 场景只能算我们自己的推断。

下文路径前缀：`$M`=`/root/github/inkling-research/repos/inkling-1m-mlx`（已固定到 51e1653），`$RQ`=`/root/github/inkling-research/repos/ResidualQuant`（f4c3ccc）。LoopKV、ResidualQuant、KIVI、KVQuant 的论文已转成文本放在 `/root/github/inkling-research/papers/*.txt`，官方模型卡在 `/root/github/inkling-research/hf/Inkling-2-Mini-card/`。

## 1. SRFT（2611.29092，作者代码 inkling-1m-mlx）

**事实（源码可查）**
- **存储格式**：只压缩 8 个全局 visit。K 和 V 各用一组随机 ±1 符号，再做实数 FFT 正交旋转（SRFT），之后按 2-bit Lloyd–Max 量化。
  - K 每个 (token, head) 存一个 fp16 RMS scale，编码时用的是舍入后的那个 scale（`$M/src/kv_lm2_metal.py:41-53`）。
  - V 不存 scale（:55-61），理由是 V 做过单位 RMS 归一化。等效约 2.06 bit。
  - 旋转符号按 visit 区分（`$M/src/m6_accel.py:121-122,248`）。
- **近端精确窗**：近窗用 bf16 保存，长度在 1024–1279 之间浮动。攒满 1280 个 token 时，一次把最老的 256 个溢出到远端并量化（m6_accel.py:162-176）。
- **远近合并**：
  - 远端算出 (o, lse)，计算时不含 sink。
  - 近端加上 RPE（超过 1024 的部分补 0）和按 query 区分的 sink，sink 只算一次（m6_accel.py:199-221）。
  - 两边用 LSE 合并（:226-229）。
  - Q 只在进入时旋转一次，远端输出只做一次逆旋转（:261-263）。
  - 这和我们文档 §8.2 的数值约定一致。
- **GQA 复用**：一个 simdgroup 服务一个 KV head，3 个 Q head 留在寄存器里，每个 K/V 字节只解码一次（kv_lm2_metal.py:111-153）。但每个 key、每个 head 仍要做一次 `simd_sum`，Q 也被转成 half。
- **只覆盖 q_len=1**：只有单 token decode 走这条快路径（m6_accel.py:260）。prefill 和多 token 请求会把整个远端解量化成 bf16，再做稠密注意力（:268-271）。
- **不支持投机回滚**：`GlobalLM2Cache` 没有 `trim()`。server 是 1024 一块的 chunked prefill，也没有接投机解码（`$M/server.py:315`）。
- **256K–1M 的证据**：`$M/benchmarks/bench_lm2_1m.py:20-57` 用随机高斯 K/V（每段 1024 个 token，以 1024 为周期平铺）直接灌满 cache，只计时 20 个 token（:79-85）。
- **质量证据**：只有 4 个 4096 窗口的 WikiText-2 和 8K/16K/32K 各一个 passkey（main.tex:187-207；`paper_data.json`）。仓库里没有评测脚本。作者自己在 main.tex:218 也承认了这些局限。

**规划文档的偏差**
- §7 说"直接构造的 cache"，属实，但说得偏轻：灌进去的根本不是模型的 KV，所以这组计时无法佐证任何长上下文质量。
- 文档没写出 GQA 复用只覆盖 q_len=1，verify 和 prefill 都没有受益。
- 推断（未测）：按这份代码做一次真实的 1M prefill，每个 chunk、每个全局 visit 都会临时生成数 GiB 的 bf16/f32 中间量。19.49 GiB 峰值只是 decode 的数字。

## 2. LoopKV（2611.04137）与 ResidualQuant（2610.10381）

**LoopKV（事实）**
- 敏感度测法：以 (loop, layer) 为一个 cell，每次只量化一个 cell、其余保持精确，在 16 段模型自己生成的长文本上算 fp32 KL（§3.1）。
- 各 cell 损伤之和与整体 KL 的相关系数为 0.98（§2.4）。Ouro-1.4B 上做 72 个 cell 的画像约需 3 GPU 小时。
- 最敏感的是哪一遍因模型而异：Ouro 是第一遍，Dory 和 Huginn 是最后一遍（§2.4 P1）。
- 编码用 KIVI 式：K 按通道、V 按 token，32 个一组。sink 32 个 + 窗口 256 个保持 bf16，32-token 的 page 离开窗口后才编码（§2.3、§4）。
- 跨遍共享方面，所有遍都读最后一遍的 KV 时，MATH500 掉 44.4 分；只让第 3 遍读第 4 遍时掉 ≤1 分（附录 L）。
- 收益主要来自能让更多请求常驻（批量更大），少读字节只贡献 4–6%（§5.4）。这一点对我们单流 batch=1 的场景帮助不大。
- 实现上可借鉴的一点：近端和远端 block 在同一次 launch 里跑，最后到达的 block 负责做 LSE 合并（§3.4）。

**ResidualQuant（事实）**
- 以最后一遍为 INT4 anchor，其他遍存 INT2 残差，系数 α 用最小二乘求出，旋转用 OptR-H。
- 当前 token 在 anchor 算完之前，必须先保留 bf16 副本（§3.2、§4）。
- 代码里硬性禁用了 chunked prefill 和前缀缓存（`$RQ/plugins/residual_quantization/src/residual_quantization/scheduler.py:9-20`；README.md:169）。
- 只支持全注意力的 cache（install_cache.py:50）。
- 实验模型是带 RoPE 的 Ouro 和 Huginn，上下文只到 2–16K。

**规划文档 §7 的表述基本准确**，而且实际限制比"有限制"更硬：是直接报错禁用。

**推断**：Inkling 只有核心层 11 和 17 有 3 遍，跨遍共享或残差最多只能覆盖 4/8 的全局 visit。前提是近窗长度 ≥ prefill chunk 长度，并且只在提交后才编码。

## 3. 官方模型卡

- **事实**：模型卡第 100 行写的是"supports a context window of up to 1M tokens"，`config.json` 里是 `model_max_length: 1048576`，与之一致。模型卡没有说明这个长度对应什么精度、框架或硬件。
- 官方公布的最长评测是 MRCR v2 8-needle 256K–512K（46.4%）和 GraphWalks 256K（69.7%）。
- 发布说明里检索不到"1M"或"million"。
- **规划文档 §8.1 的偏差**："原生 1M"这个说法出自 SRFT 的 README，不是官方原话。应改写为"官方支持长度 1M，公开质量证据只到 512K"。

## 4. KIVI 与 KVQuant（只摘与本题相关的点）

- **KIVI**：K 按通道量化的依据是固定的离群通道（§3.2，图 2）。按通道分组要跨多个 token，所以最近 R≤128 个 token 保持全精度，攒满一组再量化（§3.3）。
- **KVQuant**：
  - 只有 K 按通道量化有收益（§3.1）。
  - 离群问题本质是 RoPE 造成的，所以要在加 RoPE 之前量化（§3.2）。
  - scale 可以离线校准，从而避开跨 token 分组（§3.6）。
  - 保留第一个 token 为 FP16 的理由是 attention sink（§3.5）。
- **推断**：Inkling 没有 RoPE，K 有 L2 裁剪，SRFT 作者测得所有 48 个 visit 的 F_off 都只有 0.18–0.41 bit（main.tex:76）。这些前提都比 KIVI/KVQuant 宽松。另外 Inkling 自带可学习的 sink logit，因此"保护前缀 token"的先验收益偏低。

## 5. 建议采纳的顺序（以下都是推断，需要在 4090 上实测）

1. **GQA 分组 + verify 多行的 tensor-core 解码注意力**（即补充文档 §8 的 A2/A3）。
   - 每个 CTA 负责 1 个 KV head × 3 个 Q head × q_len 行，拼成 M=3–24，用 mma 计算 QKᵀ 和 PV。
   - FP8 只解码一次，用 `cvt.e4m3x2` 转 f16。
   - 收益机制：现在是计算受限，主要开销是每个 key、每个 head 都要做解码、shuffle 归约和 exp。分组后解码和 L2 读取都降到原来的 1/3（×行数），mma 去掉了 shuffle，瓶颈会回到 DRAM。
   - 上限估算：FP8 下 128K 每个 visit 约 264 MiB，按约 0.9 TB/s 算约 0.3 ms。总收益 ≤ 8×(实测 t_attn − 0.3 ms)。T42 的 610 µs 是 T45 之前测的，需要重新跑 nsys。
   - Q 保持 F32/F16，并沿用 T45 的逐位一致约定。
2. **把 merge 融合进注意力 kernel**（K15）：参考 LoopKV §3.4 的"最后到达的 block 按固定顺序合并"。T42 测得 128K 时 merge 占 12%。按固定顺序合并就能保持确定性。
3. **近窗 FP16 + 只对已提交的 token 编码远端**：参考 SRFT 的溢出写法，sink 只算一次。速度上中性，但这是之后做远端低 bit 的质量护栏，也让回滚不碰远端。
4. **全局 visit 的 (visit, K/V) 共 16 个 cell 敏感度画像**：照 LoopKV §3.1 的方法，接入 T46 的评测闭环，先验证损伤是否可加，再决定哪些 cell 能降到 4 bit。
5. **远端 V 降到 4 bit**：只旋转 V，利用单位 RMS 免存 scale，但要先统计 V 的实际 norm。主要收益是容量：K8V4 让 128K 全局 KV 从 2 GiB 降到约 1.5 GiB。只有完成第 1 项、瓶颈回到 DRAM 之后才有速度收益。
6. **K 用 INT8 按 token 还是 FP8**：同一字节数下，INT8 对近高斯分布的 MSE 通常更低。按通道的差异可以通过一个静态均衡向量折进 Q，不影响流式写入和回滚。先测真实 post-prep 的 K 的通道统计，再决定。

**暂不做**：2-bit KV（SRFT 自己报的 lm2 ΔPPL +1.9%）、跨遍共享和 ResidualQuant（时序与 chunked prefill 冲突，而且收益来自批量）、LoopKV 的 V 位平面按需读取、QJL。
