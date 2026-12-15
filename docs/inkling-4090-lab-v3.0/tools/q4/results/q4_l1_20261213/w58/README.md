# L4 窗口 58：6 位 mma 的寄存器上限（ASTRAL_Q4_Q6MMA_LB，v3.0.447，2026-12-15）→ NO_GO

- 脚本 [q4_l4_w58.sh](../../../q4_l4_w58.sh)，fork d956f16（未推送，已撤下）。
  - `astral_gemv_q6_mma_lb4` / `_lb5`：代码不变，用 `__launch_bounds__(256, 4 / 5)` 把寄存器压到 64 / 51 个。
  - 依据是 [ncu12](../ncu12/README.md)：66 个寄存器把 occupancy 限制在 50%。
- 臂：O = 生产二进制 4fdf4bf + 生产环境；A = 新二进制 + `LB=4`；B = 新二进制 + `LB=5`。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]

- selftest 856/0，A、B 与默认版逐位相同（[S_lb.txt](S_lb.txt)）。qwen4-spec 在 4 个提示上 token 全同（[summary.txt](summary.txt)）。
- 宽度 8（[V_widths.txt](V_widths.txt)，ms）：

| 臂 | 200K | 8K |
|---|---:|---:|
| O | 9.80 | 9.28 |
| A | 10.03 | 9.50 |
| B | 11.33 | 10.82 |

- 宽度 3：O 7.14，A 7.21，B 8.90。

## 结论

NO_GO，提交已撤下。
- [推断] 压寄存器带来的溢出或重新排布，代价大于 occupancy 的收益；B 的 51 个寄存器明显溢出。
- 窗口 56–58 连续三次改写 `astral_gemv_q6_mma` 都没有收益。这个 kernel 暂停改动，转向专家与 prefill。
