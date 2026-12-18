# L1 窗口 21：草稿的 head 行改回 Q8_0（`ASTRAL_Q4_HEAD_DRAFT=q8`），检验 HX35 接受率下降的原因（v3.0.428，2026-12-14）

- 运行脚本：[q4_l1_w21.sh](../../../q4_l1_w21.sh)。
- fork：[da98b98](https://github.com/lkyprogramer/inkling-4090-engine/commit/da98b98461c92d89091724948857c8208cdbe89e) 和 [18727d4](https://github.com/lkyprogramer/inkling-4090-engine/commit/18727d49d1f6bcd2fcd48c0bad421b3a5dc31130)（rustfmt）。二进制 sha256 064c13a3…，构建时 fmt、clippy 均为 0。
- 各臂配置：
  - H0 = 生产（v3.0.426）；
  - NV = H0 + `ASTRAL_Q4_HEAD=nvfp4`；
  - NQ = NV + `ASTRAL_Q4_HEAD_DRAFT=q8`：目标仍用 NVFP4 head，草稿的 64K 词表行从 checkpoint 的 BF16 行量化成 Q8_0，与 Q8_0 head 的那些行逐位相同。
- 生产在 02:54–03:09 UTC 停机，guard 全部 unchanged。

## 假设

[HX35](../hx35/README.md) 中每轮 token 少了 3–4%。一种可能是草稿的 head 行也换成了 NVFP4，降低了草稿与目标的一致率。NV 与 NQ 的目标相同，文本也相同，比较两者的轮数就能检验这一点。

## 结果 [事实]

qwen4-spec，256 token。doc 两种顺序各跑一次，zh、rs 只跑一次。

| | 轮数 H0 / NV / NQ | spec ms/token H0 / NV / NQ | plain ms/token H0 / NV / NQ |
|---|---|---|---|
| doc 200K | 86 / 92 / 96 | 3.156 / 3.040 / 3.185 | 5.329 / 5.047 / 4.972 |
| doc 8K | 142 / 155 / 153 | 4.161 / 4.214 / 4.223 | 4.846 / 4.557 / 4.496 |
| zh 8K | 161 / 152 / 149 | 4.704 / 4.205 / 4.163 | 4.872 / 4.622 / 4.491 |
| rs 8K | 50 / 52 / 50 | 2.228 / 2.054 / 2.037 | 4.773 / 4.483 / 4.480 |

- 12 + 6 次运行 spec == plain 全部 true；NV 与 NQ 的 token 逐个相同。
- 轮数合计：H0 439、NV 451、NQ 448。NQ 没有恢复接受率，200K 反而更差（96 vs 92）。

## 结论 [推断]

- 草稿 head 的精度不是原因。接受率下降来自目标 head 的量化噪声：它改变了目标在低差距位置的 top-1，而草稿是照 BF16 目标训练的。草稿与目标用同一份 head 时一致率反而略好。
- `ASTRAL_Q4_HEAD_DRAFT=q8` 不采用（默认关，代码保留）。
- 改用混合 head（[窗口 22](../w22/README.md)，`ASTRAL_Q4_HEAD=hybrid`）：64K 高频行保持 Q8_0（与 H0 逐位相同），其余 182,751 行用 NVFP4。目标的 top-1 几乎总在高频行里，所以应与 H0 基本一致。
