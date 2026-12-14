# L4 窗口 31：当前生产配置的 200K prefill 分类时间线（v3.0.434，2026-12-14）

- 脚本 [q4_l4_w31.sh](../../../q4_l4_w31.sh)。方法同[窗口 18](../w18/README.md)（nsys 套一个 qwen4-prof 阶段，[l1_nsys_prefill.py](../../../l1_nsys_prefill.py) 分块），但环境直接取自生产 run.sh 的 ASTRAL_* 导出（85 个变量，去掉请求日志，见 [prod_env.txt](prod_env.txt)），实验室独有的项（全量草稿喂入）不再计入。
- 二进制 fork beb0e0f（sha256 前 16 位 156f6c4e3b72ad39，与生产相同）。生产停 14:28:06–14:30:30 UTC，guard 前后为 0（[STATUS](STATUS.txt)）。
- 分类按 kernel 名归并（同窗口 18 的口径；HC 含 combine_inject / inject / mix / rms / add，bf16 GEMM 主要是 HC dz）。

## 200K 冷 prefill [事实]（[T_doc_204800_prefill.txt](T_doc_204800_prefill.txt)）

50 块 × 4096，117,973 个 kernel；span 15,990 ms，GPU 忙 15,754 ms（窗口 18：18,133 / 17,904）。每块 296 → 316 → 345 ms（第 0 / 25 / 49 块）。

| 类 | 窗口 18（ms） | 现在（ms） | 占比 | 最后 1/4 块 |
|---|---:|---:|---:|---:|
| 专家（IQ GEMM、排序、路由、SwiGLU） | 3,939 | 3,966 | 25.2% | 1,037 |
| 稠密 Q8_0 GEMM（`gemm_q8_0_s8_lw`） | 3,016 | 3,030 | 19.2% | 790 |
| HC（combine_inject、inject、mix 等） | 2,820 | 2,131 | 13.5% | 555 |
| GDN（递推、conv、norm、prep） | 2,087 | 2,095 | 13.3% | 546 |
| 稀疏注意力 | 2,003 | 2,008 | 12.8% | 528 |
| BF16 GEMM（HC dz） | 1,344 | 1,342 | 8.5% | 350 |
| 索引器（score、topk、store） | 1,426 | 1,102 | 7.0% | 430 |
| 草稿喂入 | 1,191 | 12 | 0.1% | 12 |
| 其他 | 68 | 61 | 0.4% | 16 |

- 两个窗口之间的变化来自 PF_F16S（HC −0.69 s）、TOPK5（索引 −0.32 s）和生产的尾部草稿喂入（−1.18 s，原先只是实验室口径的差别）。
- 8K 追加（上下文 196,608，[T_doc_204800_append.txt](T_doc_204800_append.txt)）：2 块 327 / 343 ms，共 669 ms（窗口 18 为 759 ms）。

## 与可达参照的距离 [推断]

参照：L0 的 cuBLASLt INT8 大形状 478–589 TOPS、FP16 142–177 TFLOPS；[每步字节统计](../../q4_21f_20261209/byte_census/README.md) 的稠密 Q8 约 1.51 GB（约 14.2 亿参数）。

- 稠密 Q8：每 token 约 2.85 GOP，200K 共约 583 TOP，现在 3.03 s，约 190 TOPS；按 cuBLASLt 的 70%（335–412 TOPS）应为 1.4–1.7 s。差距来自 Q8_0 每 32 个元素一个 scale：在输出逐位不变的约束下，每组累加都要单独换算成 fp32，tile 受寄存器限制（台账 v3.0.334，S8_LWN NO_GO）。去掉这一约束只能改量化格式（B 类）。
- 专家：每个专家每块只分到约 128 个 token；cuBLASLt 在 N=128 时只有 29–44 TOPS，我们约 100 TOPS，已高于这个形状的现成库。
- 索引 score：已到 f16→f32 张量峰值约 70%（[ncu11](../ncu11/README.md)）。
- GDN 递推 1.17 s：串行依赖，并行度由问题本身决定；分块形式（B 类）的上限约 −0.6 到 −0.8 s。
- 合计：200K 冷 prefill 15.75 s，离 L4 目标 ≤11 s 还差约 4.7 s。剩下的 A 类候选每项都 ≤3%，主要空间在 B 类（稠密改格式、GDN 分块）。
