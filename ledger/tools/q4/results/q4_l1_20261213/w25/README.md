# L4 窗口 25：prefill 的 HC 残差流改 BF16（ASTRAL_Q4_PF_BF16S）

- 日期 2026-12-14；脚本 [q4_l4_w25.sh](../../../q4_l4_w25.sh)；二进制 fork 937b211（sha256 前 16 位 d6f8fe23b866e5f1，precheck fmt=0 clippy=0，诊断数与 2338c94 相同）。
- 基线 B = 生产 v3.0.428 配置（HEAD=hybrid）；BF = B + `ASTRAL_Q4_PF_BF16S=1`。B 类改动。
- 生产停 05:31:22–05:43:58；每步前后都跑 driver guard，全部 0。

## 改动（fork 937b211）

- **范围**：prefill launch（多于 16 个 token，并走惰性 HC 路径）把 4 条残差流存成 BF16，原来是 f32。惰性 HC 路径即 HC_LAZY + HC_IRMS + HC_MMA + HC_FUSE、4 × 2048、FAST_SMALL、P1 dense、BF16_L 同时满足。
  - 读流的 kernel 精确展宽每个值。
  - 写流的 kernel 按原 f32 算法计算，再按最近偶数舍入存回；inject 的 1/rms 按存下的值平方求和。
- **不受影响的路径**：decode / verify 仍用 f32 流。流不跨 launch 保存，所以 spec == plain 不受影响。loop / teacher / dump / trace / MTP 时自动回落到 f32。
- **新 kernel**：
  - qwen4.cu：`*_b`：embed_streams、rms_groups_2048、ple_gate、add、hc_inject、hc_inject_inv_2048、moe_combine_inject_inv_2048。
  - gemv.cu：模板加流类型参数，默认 f32，原 kernel 不变；新增 `astral_gemm_bf16_f16_{mnb,mwb,mwrb}`、`astral_q4_hc_mix_mma{_nb,2nb,_nqb,2nqb,64nqb}`。

## 结果 [事实]

**selftest**：770 PASS / 0 FAIL，新增 6 项见 [selftest_bf16s.txt](selftest_bf16s.txt)。
- 读流的 kernel 与 f32 kernel 处理展宽后的同一组值，结果逐位相同。
- 写流的 kernel 存下的值 = f32 结果按最近偶数舍入。
- 1/rms 与 f64 参考值的相对误差 < 4e-6。

**qwen4-spec --n 128**：prefill ms 有两组，plain 和 spec 各 prefill 一次。doc_204800 和 doc_32768 两个顺序各跑一遍，"/" 分隔两遍；其余文本一遍。

| 文本 | B prefill（plain / spec） | BF prefill（plain / spec） | 平均差 | 首个不同 token | spec ms/token B / BF |
|---|---|---|---|---|---|
| doc_204800 | 16986/16994 | spec 18169/18281 | 16283/16315 | spec 17554/17599 | -3.80% | 61/128 | 2.978 / 3.098 |
| doc_32768 | 2563/2559 | spec 2757/2752 | 2450/2450 | spec 2647/2648 | -4.09% | 2/128 | 2.890 / 2.892 |
| doc_8192 | 648 | spec 697 | 615 | spec 667 | -4.72% | 34/128 | 4.066 / 4.443 |
| zh_8192 | 706 | spec 696 | 616 | spec 667 | -8.51% | 5/128 | 4.824 / 4.827 |
| rs_8192 | 652 | spec 687 | 606 | spec 658 | -5.61% | 128/128 | 2.215 / 2.190 |

- **prefill 提速**：200K −3.8%（plain 约 16.99 → 16.30 s，−0.67 s），32K −4.1%，8K −4.7% 到 −8.5%（zh 的 B plain 706 ms 偏高，按 spec 那次是 −4.2%）。
- **重复性**：两个臂各自两遍的 token 完全一致；所有运行 spec == plain。
- **输出变化**：BF 的贪心输出在第 2–61 个 token 处与 B 分开，rs_8192 128 个全同。这是数值改动的预期结果，需要过 B 类门。
- **decode**：ms/token 的差别来自输出不同带来的接受率差异（如 doc_8192 的 71 vs 82 轮），不是 decode 本身变了。decode 代码没有改。

## 解读 [推断]

- 实测 −0.67 s（200K），低于事前估计的 1.0–1.3 s。原因：
  - combine_inject 每 token 读 64 KB 的 MoE 输出 y（f32），这部分没变；
  - dz GEMM 和 mix 受延迟限制，字节减半只换来部分时间。
- 下一步：B 类门 HX37（EQ1 / EQ2 质量；HS1 decode 不退步 ≤ 1.02；HS3 冷 prefill 首个有效输出 ≤ 0.99 A）。

**结果**：
- [HX37](../hx37/README.md) HOLD：think 97 → 92。
- 随后改为 f16 流（[窗口 26](../w26/README.md) 幅值、[窗口 27](../w27/README.md) selftest），[HX38](../hx38/README.md) / [HX39](../hx39/README.md) 通过并上线。
