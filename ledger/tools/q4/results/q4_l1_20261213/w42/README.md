# L4 窗口 42：IQ_DQ3 的 selftest 与 qwen4-spec 对照（v3.0.436，2026-12-15）

- 脚本 [q4_l4_w42.sh](../../../q4_l4_w42.sh)，二进制 fork [b5d4f4b](https://github.com/lkyprogramer/inkling-4090-engine/commit/b5d4f4b5d8c92c74b9d56319987448fa6cde9ea3)（sha256 前 16 位 54c62ab9b56b5ed4）。
- 两臂只差一个开关：P = 生产 v3.0.435 的环境，P3 = P + `ASTRAL_Q4_IQ_DQ3=1`。
- 生产停 00:52–01:02 UTC，每步前后 guard 为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]

- selftest 838 PASS / 0 FAIL。新增 12 个用例：IQ3_S 两种形状 × 1–8 个 token，覆盖 xdiv 8 和 xdiv 1，dq3 与 dq 逐位相同（[S_dq_cases.txt](S_dq_cases.txt)）。
- 每个文本上 P3 的 plain 和 spec token 都与 P 相同，spec 与 plain 也相同（[summary](summary.txt)）。

| 文本 | P spec decode（ms / 47–55 轮） | P3 | 变化 |
|---|---:|---:|---:|
| doc_204800（两种顺序） | 398 / 391 | 389 / 387 | −1.5% |
| doc_32768 | 368 | 364 | −1.1% |
| doc_8192 | 470 | 452 | −3.8% |

- plain decode 不变（宽度 1 的 gate_up 仍走原 kernel），差异在噪声内。
