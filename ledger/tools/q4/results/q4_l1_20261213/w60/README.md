# L4 窗口 60：v3.0.445 部署配置的 200K prefill 分类时间线（v3.0.449，2026-12-15）

- 脚本 [q4_l4_w60.sh](../../../q4_l4_w60.sh)，方法同[窗口 31](../w31/README.md)。环境取自生产 run.sh（[prod_env.txt](prod_env.txt)），二进制 4fdf4bf。生产停机，guard 前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]

- 冷 doc_204800（[T_doc_204800_prefill.txt](T_doc_204800_prefill.txt)）：50 块，126,073 个 kernel，忙 15,793 ms。窗口 31 为 15,754 ms。
- 前几项与窗口 31 相差都在 ±1% 以内：

| kernel | ms |
|---|---:|
| 稠密 `gemm_q8_0_s8_lw` | 3,017 |
| 稀疏注意力 | 1,640 |
| 专家 IQ3_S GEMM | 2,840 |
| GDN 递推 | 1,168 |
| HC dz BF16 GEMM | 1,108 + 211 |
| `moe_combine_inject` | 919 |
| 索引 score | 823 |
| HC mix | 800 |

- 新出现的项：`astral_q6_to_q8` 101 ms，即 DENSE_Q6 六位行在每块转换的开销。
- 8K 追加（[T_doc_204800_append.txt](T_doc_204800_append.txt)）：672 ms，窗口 31 为 669 ms。

## 读数 [推断]

- `moe_combine_inject` 每次 0.48 ms。按每个 token 约 104 KB 计算（8 个 f32 专家输出、共享输出、4 条 f16 流的读写），已接近带宽。要再降只能把专家输出改成 f16（B 类，约 −0.3 s）。
- 稠密 GEMM 已用 magic-number 转换，每次 mma 约 12 条 ALU 指令，受发射限制。要再降需把 scale 粒度从每 32 个改成每 128 个，激活也要按 128 个量化。激活有离群通道，质量风险大，暂不做。
- 自窗口 31 以来，prefill 没有新的 A 类候选。≤ 11 s 的目标需要多项 B 类或结构性改动（GDN 分块、稠密改格式、专家输出 f16），每项约 2–8%。
