# L4 窗口 46：spec 快照与恢复各一次 launch（ASTRAL_Q4_SNAP_BATCH，A 类）→ GO（v3.0.438，2026-12-15）

- 脚本 [q4_l4_w46.sh](../../../q4_l4_w46.sh)。二进制是 fork b174aca（sha256 前 16 位 49879fae518c0ac6），提交前按 clippy 提示把 `chunks_exact(3)` 改成 `as_chunks::<3>()`，amend 为 [f8b1d34](https://github.com/lkyprogramer/inkling-4090-engine/commit/f8b1d34ed9ce34e0d65adaa4a80206fccb584120)，逻辑不变。
- 改动：verify 前的 GDN conv / ssm 与 PLE conv 状态快照（trunk 61 个缓冲，63 MiB），以及部分接受后的恢复，原来每个缓冲一次 `cuMemcpyDtoDAsync`。现在主机预先建好 64 KiB 分块的描述符（dst、src、长度），一次 `astral_q4_copy_chunks` launch 复制全部。字节相同；任何指针或长度不按 16 字节对齐时回退到逐缓冲路径。
- 两个臂用同一个二进制：P = 生产 v3.0.436 的环境；S = P + `ASTRAL_Q4_SNAP_BATCH=1`。
- 生产停 02:54–03:08 UTC，guard 每步前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[summary](summary.txt)）

- qwen4-txn（`--state-commit --tail 64`）：两臂一致。txn 臂 0 行不同；故障注入臂 gdn 201、ple 201、replay / overrun / hist 200 行不同，与 P 相同。
- qwen4-spec（`--n 256`）：所有文本的 plain 与 spec token 都相同，轮数相同，`equal_to_plain` 都为 true。

| 文本（顺序） | P spec decode ms | S | S/P |
|---|---:|---:|---:|
| doc_204800（P 先） | 827 | 787 | 0.952 |
| doc_204800（S 先） | 806 | 787 | 0.977 |
| doc_8192（P 先） | 935 | 889 | 0.951 |
| doc_8192（S 先） | 914 | 889 | 0.973 |
| doc_32768 | 831 | 796 | 0.958 |
| zh_8192 | 1023 | 985 | 0.962 |
| rs_8192 | 556 | 526 | 0.947 |

- 每个窗口第一个 P 臂是冷的（plain decode 也慢 2–4%），所以“P 先”的比值偏好。两种顺序都跑过的两段，热态配对为 −2.3% 和 −2.7%，约每轮 0.2 ms。

## 结论

- GO，进 A 类 HTTP 门 [HX47](../hx47/README.md)。
