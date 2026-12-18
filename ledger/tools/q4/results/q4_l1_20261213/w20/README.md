# L1 窗口 20：LM head 改 NVFP4 并用 tensor core 计算（`ASTRAL_Q4_HEAD=nvfp4`）（v3.0.427，2026-12-14）

- 运行脚本：[q4_l1_w20.sh](../../../q4_l1_w20.sh)。
- fork：[2a7a5f4](https://github.com/lkyprogramer/inkling-4090-engine/commit/2a7a5f4320b3d5c4773e20f800ec5e424301f2de) 和 [88984c8](https://github.com/lkyprogramer/inkling-4090-engine/commit/88984c84c25528bdfd07db185b579766779545eb)（rustfmt）。二进制 sha256 9e13d321…，构建时 fmt、clippy 均为 0。
- 各臂配置：
  - H0 = 生产（v3.0.426）；
  - NV = H0 再加 `ASTRAL_Q4_HEAD=nvfp4`。
- 生产在 01:53–02:10 UTC 停机，guard 全部 unchanged。

## 实现

- **加载：** BF16 的 `lm_head.weight` 在加载时量化成 NVFP4，用 ModelOpt 的取整（`astral_quant::quantize_bf16_nvfp4`，多线程；结果与线程数无关）。然后重排成 mma A 片段顺序的 tile（`nvfp4_head_tiles`）。
- **kernel：** `astral_gemv_nvfp4_tc`（gemv.cu），即 [窗口 19](../w19/README.md) 的 `tc_m4`。
  - token j 对应 mma 第 j 列，结果与一次 launch 算几个 token 无关，所以 verify 的行等于 decode 的行。
  - 超过 8 个 token 时按 8 个一组分次 launch。
- **草稿模型：** 草稿模型的 64K 词表 head 从同一份 NVFP4 tile 里取行，按同一个矩阵尺度重新 tile（draft.rs `set_vocab`）。
- **自检：** 加了 `head_tc_cases`（selftest.rs）。

## 自检 [事实]（[S_selftest_head.txt](S_selftest_head.txt)）

- 全部 763 PASS、0 FAIL。新增 3 项：
  - n1000 k2048、n4096 k1024 两个形状：对 f64 参考的 max_scaled_err 8.9e-7 和 5.7e-7（门限 1e-4）；
  - 1、2、3、5、8 个 token 的 launch 与 11 个 token 的 launch 逐位相同；
  - 量化结果与线程数无关；tile 往返无损。
- 自检里顺带测的 GPU 时间：1 token 327 µs（Q8_0 574 µs）。这个计时只取 4 次 launch。下面 verify_1 的差值说明，在模型里它约等于窗口 19 测的 295 µs [推断]。
- 自检里 Q8_0 4 token 的 2289 µs 走的是逐 token 的 ids 路径，不是生产的 xNr4 路径，不能拿来比较。

## qwen4-prof [事实]

每个 launch 的 ms，两种运行顺序取平均；verify 取第二轮。

| | 8K H0 | 8K NV | 差 | 200K H0 | 200K NV | 差 |
|---|---:|---:|---:|---:|---:|---:|
| verify_1 | 5.350 | 5.074 | −0.276 | 5.841 | 5.545 | −0.296 |
| verify_2 | 6.146 | 5.845 | −0.301 | 6.744 | 6.423 | −0.321 |
| verify_3 | 7.337 | 6.948 | −0.389 | 7.946 | 7.653 | −0.293 |
| verify_4 | 8.251 | 7.890 | −0.361 | 8.692 | 8.402 | −0.290 |
| verify_6 | 9.827 | 9.472 | −0.355 | 10.281 | 10.048 | −0.233 |
| verify_8 | 11.380 | 11.018 | −0.362 | 11.857 | 11.704 | −0.153 |
| propose | 1.004 | 1.190 | (+0.19) | 1.009 | 0.935 | −0.074 |

- 8K 的 propose：NV 第一轮是 1.45 ms，第二轮 0.93；H0 两轮都是 1.00。第一轮的 1.45 是离群值。
- [待验证] 200K 宽 verify（6–8 个 token）省得比 8K 少（verify_8 −0.15 vs −0.36 ms），原因未查。

## qwen4-spec（256 token）[事实]

| | plain ms/token H0 → NV | spec ms/token H0 → NV | 每轮 token H0 → NV | 每轮 ms H0 → NV |
|---|---|---|---|---|
| doc 200K | 5.308 → 5.043（−5.0%） | 3.139 → 3.057（−2.6%） | 2.98 → 2.84 | 9.52 → 8.78 |
| doc 8K | 4.857 → 4.545（−6.4%） | 4.162 → 4.218（+1.4%） | 1.82 → 1.66 | 7.67 → 7.05 |
| zh 8K | 4.880 → 4.558（−6.6%） | 4.600 → 4.142（−10.0%） | 1.60 → 1.69 | 7.43 → 7.09 |

- **spec == plain：** 12 次运行全部 true。同一臂两种顺序的 token 序列逐个相同。
- **两臂 token 不同（B 类）：** 第一个不同的 token 在 200K 是第 0 个，8K 是第 35 个，zh 是第 6 个。所以接受率跟着文本变：2 篇变差，1 篇变好。
- **每轮耗时稳定下降 0.34–0.74 ms。** spec ms/token 的变化主要取决于接受率，单篇文档说明不了问题。所以速度门用多条回答汇总（HX35，HX33 的设计）。
- prefill 不变：200K 约 16.97 s（这是 qwen4-spec 的实验室 E 环境，含草稿模型喂全文）。

## 结论 [推断]

- 速度：plain −5% 到 −6.6%，每轮 verify −0.3 ms，与窗口 19 的预期一致。
- 进入 B 类门 HX35：EQ1/EQ2 质量门加多回答速度门。
