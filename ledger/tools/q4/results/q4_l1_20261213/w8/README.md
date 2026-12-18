# L1 窗口 8：路由专家 int8 激活（ASTRAL_Q4_IQ_DQ，B 类）（v3.0.425，2026-12-13）

脚本 [q4_l1_w8.sh](../../../q4_l1_w8.sh)。fork [ae8b942](https://github.com/lkyprogramer/inkling-4090-engine/commit/ae8b9426ecfa8b0ad54b5169c603bd64fd08ca52)（二进制 sha256 fc84c773…）。生产在 19:57–20:17 UTC 停机，guard 全部 unchanged。

## 改动

`ASTRAL_Q4_IQ_DQ=1` 只作用于 8 个 token 以内的 launch（decode 和 verify）：
- IQ3_XXS / IQ3_S 路由专家（gate_up 40 层中 34 层，down 39 层）的激活先量化成 int8，每 32 个值一个 scale；
- 权重的 16 个值解成 int8 网格值，用 dp4a 累加；
- gate_up 读 `quantize(inp)`，不再做 rep_rows；down 读 SwiGLU 直接输出的 int8；
- 其他类型的专家仍走原来的精确路径。

数值会变（B 类）。量化按 token 做，每个 slot 的算术与分组无关，所以 spec 仍与 plain 逐位相同。

## 结果 [事实]

- **selftest**（[摘录](S_selftest_dq.txt)）：742 / 742 PASS。dq 20 项：
  - 8 个 token 的行与复制行的结果逐位相同；
  - 相对 launch_ids 的 RMS 误差约 0.37–0.38%，门限 2%。
- **P：** 16 次 qwen4-spec 全部与 plain 相同。C8 的四个哈希与窗口 4 相同，D8 自身两遍相同。
- **V：** qwen4-prof，每次 verify 的 ms，两遍平均：

| 文档 | C8（生产） | D8（+DQ） | 变化 |
|---|---:|---:|---:|
| 200K w2 | 7.49 | 7.33 | −2.1% |
| 200K w4 | 9.09 | 8.83 | −2.9% |
| 200K w8 | 12.59 | 11.93 | −5.2% |
| 8K w4 | 8.63 | 8.33 | −3.4% |
| 8K w8 | 11.99 | 11.47 | −4.3% |

plain decode 基本不变（200K 第二遍 5.94 → 5.92 ms/token）。

## spec（第二遍）[事实]

| 文档 | C8 | D8 | 说明 |
|---|---|---|---|
| Rust 8K | 581.9 ms，51 轮 | 547.1 ms，50 轮（−6.0%） | 输出相同 |
| 8K | 1157.2 ms，144 轮 | 1105.3 ms，142 轮（−4.5%） | 第 35 个 token 起不同 |
| 200K | 804.6 ms，85 轮 | 805.4 ms，86 轮（持平，每轮 −1%） | 第 2 个 token 起不同 |
| 中文 8K | 1197.0 ms，150 轮 | 1236.1 ms，161 轮（+3.3%，每轮 −3.8%） | 第 43 个 token 起不同 |

## 判断

- [事实] 每轮 verify 快 2–5%，宽度越大越明显。
- [推断] 单条请求的 spec 时间要看文本怎么变：文本一变，接受率和轮数也跟着变。单次比较说明不了速度，所以 HTTP 门要按多条不同回答汇总。
- 进入 B 类门：HX31 测质量（EQ1/EQ2），HX33 测速度（[HX31](../hx31/README.md)、[HX32](../hx32/README.md)、[HX33](../hx33/README.md)）。
