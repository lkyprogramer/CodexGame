# L4 窗口 27：f16 流的 selftest（fork bfbf945）

- 脚本 [q4_l4_w27.sh](../../../q4_l4_w27.sh)；二进制 fork bfbf945（sha256 669f8e7523f3c9d7）。
- precheck：fmt=0、clippy=0；诊断数与 2338c94 相同（kernels 12、model 23、cli 2、testing 4、api 2）。
- 第一次提交 ef9db6c 只因 rustfmt 要把 selftest 的一个闭包拆行而没过，按 4090 上 cargo fmt 的 diff 修正后 amend 成 bfbf945（未推送前）。
- 生产 07:02:33 停机，selftest 之后直接接 [HX38](../hx38/README.md)。

## 改动

- 7 个 16-bit 流 kernel 改为按存储格式的模板：`_b`（BF16，位与 937b211 相同）和 `_h`（f16）。
  - f16 按最近偶数舍入，在 ±65504 饱和（[窗口 26](../w26/README.md) 实测 |x| ≤ 2475），NaN 保留。
- dz GEMM（mn / mw / mwr）与惰性 mix（mix1 / mix2 / mix64，带与不带 QAct）新增 `__half` 实例：f16 读入后用 `__half22float2` 精确展宽。
- `Qwen4Ops::set_stream_f16` / `Gemv::set_stream_f16`，默认值取自 `ASTRAL_Q4_PF_F16S`。
- 会话在 `PF_BF16S` 或 `PF_F16S` 任一打开时分配 16-bit 流。

## 结果 [事实]

- selftest 776 PASS / 0 FAIL：原 770 项，加上 6 项 f16 用例。
- 每项 f16 用例：
  - 读流的 kernel 与 f32 kernel 处理展宽后的同一组值，结果逐位相同；
  - 写流的 kernel 存下的值 = f32 结果按 f16 最近偶数舍入；
  - 1/rms 与 f64 参考值的相对误差 < 4e-6。
- 明细见 [selftest_s16.txt](selftest_s16.txt)，过程见 [STATUS](STATUS.txt)。
