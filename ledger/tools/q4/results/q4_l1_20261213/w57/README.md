# L4 窗口 57：6 位 mma 每 block 多个行块（ASTRAL_Q4_Q6MMA_MT，v3.0.446，2026-12-15）→ NO_GO

- 脚本 [q4_l4_w57.sh](../../../q4_l4_w57.sh)，fork f67652b（未推送，已从分支撤下）。生产停机，guard 每步前后为 0（[STATUS](STATUS.txt)）。
- 改动：`gemv_q6_mma<W, MT>`，一个 block 管 16·MT 行，每个 warp 的 x 片段对 MT 个行块复用；每行的块、片段与求和不变。`ASTRAL_Q4_Q6MMA_MT=1`：≥ 512 个行块用 MT 4，≥ 256 用 2。
- 臂：O = 生产二进制 4fdf4bf；P = 新二进制（MT 关，代码已改写）；M = P + `ASTRAL_Q4_Q6MMA_MT=1`。

## 结果 [事实]

- selftest 856/0：MT 2 / 4 与 1 逐位相同（[S_mt.txt](S_mt.txt)）。qwen4-spec：P、M 与 O 全同（[summary.txt](summary.txt)）。
- 逐宽度（[V_widths.txt](V_widths.txt)），宽度 8：200K O 9.78、P 10.25、M 10.89 ms；8K O 9.23、P 9.66、M 10.40 ms。

## 结论

NO_GO，提交已撤下，分支回到 ac68913。
- [推断] 改写后 MT=1 也慢了约 0.47 ms，可能是寄存器压力：行指针与累加器改成数组后可能溢出，或展开方式变了。这个 kernel 对写法很敏感。下一次要先用 ncu 看寄存器和 stall 原因，再改。
