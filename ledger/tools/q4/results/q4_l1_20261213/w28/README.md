# L4 窗口 28：prefill 的 MoE 专家输出 y 改 f16（ASTRAL_Q4_PF_Y16）

- 日期 2026-12-14；脚本 [q4_l4_w28.sh](../../../q4_l4_w28.sh)；二进制 fork e4b7141（sha256 前 16 位 2b1055140362213b）。
  - precheck：fmt=0、clippy=0，诊断数与 bfbf945 相同。
  - 第一次提交 c4b85f1 编译失败：SWQ 入口给 y 传 `nullptr`，新加的 y 类型模板参数推导不出来。改成 `(float*)nullptr` 后 amend 成 e4b7141（未推送前）。
- 基线 B = 生产 v3.0.431 配置（HEAD=hybrid + PF_F16S）；BY = B + `ASTRAL_Q4_PF_Y16=1`。B 类改动。
- 生产停 08:38:17–08:50:44；每步前后都跑 driver guard，全部 0。

## 改动（fork e4b7141）

- **动机**：[ncu10](../../q4_21f_20261209/ncu10/summary.md) 中 200K 的 down GEMM（t128w）用了 1296 ms，DRAM 45%。MoE 输出 y 是 f32，每 token 每层 top-8 × 2048 = 64 KB；200K 时写、读各约 537 GB，是 down GEMM 和 moe_combine_inject_inv 的主要 DRAM 流量。
- **范围**：只在保存 16-bit 流（PF_F16S）的 prefill launch 中生效，并且 down GEMM 要走 IQ t128w kernel（IQ_S8 + IQ_T128 + IQ_RAW + IQ_W8、不走 IQ_T256、不切 K）。
  - y 存成 f16，写在 y 原来的显存里（`DeviceBuffer::view_as_mut::<u16>`），不增加显存。
  - 合并时精确展宽读回：融合路径用 `astral_q4_moe_combine_inject_inv_2048_hy`，非融合路径用 `astral_q4_moe_combine_y16`。
  - 其他情况（decode / verify、BF16 流、split-K、其他 GEMM 变体）回落到 f32 y。
- **新 kernel**：
  - gemv.cu：`gemm_iq_s8` 加 y 类型模板参数（默认 f32，原 kernel 不变），新增 6 个 `astral_gemm_*_s8_t128wh`，按最近偶数舍入，在 ±65504 饱和。
  - qwen4.cu：`moe_combine_inject_inv_2048_s` 加 y 类型参数，新增 `_hy` 和 `astral_q4_moe_combine_y16`。

## 结果 [事实]

**selftest**：784 PASS / 0 FAIL，比 776 多 8 项，见 [selftest_y16.txt](selftest_y16.txt)。
- 6 种 IQ 类型，down 形状 2048 × 512，6000 个 slot 分布在 16 个专家上：f16 y 逐个等于 t128w f32 结果的 f16 舍入。
- 两个 combine 读 f16 y，与 f32 kernel 处理展宽后的同一组值相比，结果逐位相同。

**qwen4-spec --n 128**：prefill ms 有 plain 和 spec 两组。doc_204800、doc_32768 两种顺序各跑一遍，"/" 分隔；其余文本一遍。

| 文本 | B prefill | BY prefill | 平均差 | 首个不同 token | spec ms/token B / BY |
|---|---|---|---|---|---|
| doc_204800 | plain 16301/16245; spec 17403/17490 | plain 15787/15824; spec 17062/17088 | -2.49% | 17/128 | 2.709 / 2.946 |
| doc_32768 | plain 2442/2437; spec 2638/2626 | plain 2368/2371; spec 2570/2562 | -2.67% | 2/128 | 2.961 / 2.849 |
| doc_8192 | plain 615; spec 666 | plain 600; spec 650 | -2.36% | 34/128 | 4.064 / 3.790 |
| zh_8192 | plain 736; spec 666 | plain 599; spec 647 | -11.11% | 5/128 | 4.476 / 4.202 |
| rs_8192 | plain 623; spec 656 | plain 594; spec 638 | -3.62% | 128/128 | 2.173 / 2.162 |

- **prefill 提速**：200K −2.5%（plain 16.27 → 15.81 s，−0.47 s），32K −2.7%，8K −2.4% 到 −3.6%。
  - zh_8192 的 B plain 736 ms 偏高（窗口 25 也出现过 706 ms），按 spec 那次算是 −2.9%。
- **重复性**：两臂各自两遍的 token 完全一致；所有运行 spec == plain。
- **输出变化**：BY 的贪心输出在第 2–34 个 token 处与 B 分开，rs_8192 128 个全同。需要过 B 类门。
- **decode**：rs_8192 两臂输出相同，ms/token 2.173 / 2.162，decode 没变。其他文本的差别来自输出内容不同。

## 解读 [推断]

- 实测 200K 省 0.47 s，落在事前估计 0.3–0.5 s 内。y 的写读字节减半，down GEMM 和合并 kernel 一起受益。
- 下一步：B 类门 HX40，规则与 HX39 相同，A = 生产 v3.0.431。

**结果**：[HX40](../hx40/README.md) HOLD（EQ1 greedy 356 → 342），不上线。
