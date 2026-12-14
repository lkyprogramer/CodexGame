# 窗口 34：6 位打包稠密权重（v3.0.435）

- fork [69f27b4](https://github.com/lkyprogramer/inkling-4090-engine/commit/69f27b4203e4e887e72b3c34bd8e451beeff211a)。新开关 `ASTRAL_Q4_DENSE_Q6=1` 把 `ASTRAL_Q4_DENSE_LOW` 指定的组（值已限制在 ±31，即 [HQ42](../hq42/README.md) 的 T6）按 6 位打包存储。
  - 每行布局：先是 K/2 字节的低 4 位，再是 K/4 字节的高 2 位。block scale 仍用 Q8_0 的平面。
  - decode：GEMV（单槽和共享矩阵 x2/x4/x8、r2/r4）读打包行，在寄存器里还原成 Q8_0 的 int8 字节，求和顺序与 Q8_0 内核完全一样。
  - prefill：每次 launch 先把矩阵解包成 Q8_0 副本（放在每个 stream 自己的 workspace），int8 / f16 GEMM 再读这份副本。
  - 没有 6 位形式的路径（launch_q、items、mma、multi）遇到打包矩阵会直接报错拒绝。
- 脚本：[q4_l4_w34.sh](../../../q4_l4_w34.sh)。三个 arm 用同一个二进制（sha 前缀 924d3fde5c013f48）：
  - B：生产 v3.0.433；
  - B6：B 加 `DENSE_LOW=gdn,qsa,shared,ple`，Q8_0 布局；
  - B6P：B6 加 `DENSE_Q6=1`。
- 文件：[STATUS.txt](STATUS.txt)、[summary.txt](summary.txt)、[selftest_q6.txt](selftest_q6.txt)，以及各 arm 的 P_*.json（已去掉 ids）。

## 结果 [事实]

- selftest 822/822 通过。新用例 `astral_gemv_q6` 覆盖 1–8 token 和 40 / 300 token 的 GEMM，结果与 Q8_0 逐位相等。
- B6P 与 B6 的 plain 和 spec token 在 200K（两种顺序）、32K、8K 下全部相同，说明打包没有改变任何数值。
- 权重从 15,752,531,074 B 降到 15,392,717,954 B（−360 MB，即这四组值字节的 1/4）。

| 上下文 | plain decode B6 → B6P（ms/token） | 变化 | plain prefill B6 → B6P | spec decode B6 → B6P（同 token） |
|---|---|---:|---|---|
| 8K | 4.715 → 4.274 | −9.4% | 620 → 619 ms | 475 → 459 ms（55 轮） |
| 32K | 4.666 → 4.342 | −6.9% | 2,455 → 2,465 ms | 374 → 368 ms（47 轮） |
| 200K（顺序 1 / 2） | 5.170 / 5.082 → 4.765 / 4.766 | −7.8% / −6.2% | 15,988 / 16,026 → 16,085 / 16,089 ms（+0.4–0.6%） | 412 / 395 → 391 / 391 ms（47 轮） |

- 生产 B 的 plain：8K 4.768、32K 4.686、200K 5.279 / 5.082 ms/token。B6P 相对 B 分别是 −10.4%、−7.3%、−6 到 −10%。
- spec 轮数随文本变化：B 与 B6 的输出不同，200K 上 B 用 37 轮、B6 用 47 轮；8K 上 B 用 70 轮、B6 用 55 轮。因此 B 与 B6/B6P 的 spec 耗时不能直接比较，HTTP 门用多回答汇总口径判断。

## 解读

- [推断] plain 每步省 0.32–0.44 ms，与计划 §L4 B 类第 1 项的预计（0.35–0.4 ms）一致。8K plain 4.27 ms 已接近退出线 4.18 ms。
- [推断] verify 的收益小（8K 每轮约 −0.29 ms，200K 约 −0.1 ms）。多行共享内核每读一份权重要做多行计算，解包的 ALU 开销被摊薄得少，带宽节省也被稀释。
- [推断] prefill 多出约 60–100 ms，来自每个 chunk 都要解包一次。之后可以让 int8 GEMM 的 tile loader 直接读 6 位数据，省掉这一步。
- 之后：[HX42](../hx42/README.md) 和 [HX43](../hx43/README.md) 都卡在 HS3；prefill 路径的修正见[窗口 35 / 36](../w36/README.md)；[HX45](../hx45/README.md) 通过并上线。
