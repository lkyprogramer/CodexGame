# L4 窗口 48：spec 每轮的状态复制还剩多少（nsys，O / H / R 三臂）（v3.0.439，2026-12-15）

- 脚本 [q4_l4_w48.sh](../../../q4_l4_w48.sh)，分析沿用 D2b（[q4_d2b_gaps.sh](../../../q4_d2b_gaps.sh)），二进制 fork [87031fb](https://github.com/lkyprogramer/inkling-4090-engine/commit/87031fba6be1d643031410ed1aba37c986cce7cb)。
- 三个臂：O = 不开 SNAP_BATCH（v3.0.436）；H = 生产 v3.0.438（SNAP_BATCH）；R = H + REC_DIRECT（v3.0.439 生产）。
- qwen4-spec `--n 256`，a3 与 doc_204800，各臂 token 与轮数相同（a3 123 轮，200K 97 轮）。
- 生产停 04:38–04:48 UTC，guard 每步前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]

graph 级 trace（每个 graph 作为整体；nsys 放大了主机 API 开销，绝对值比 CLI 高）：

| 文本 | 臂 | ms/轮 | 图外 D2D 次数 / 轮 | D2D 设备 ms/轮 | D2D 之后到 H2D 的间隙 ms/轮 | 图外 kernel ms/轮 |
|---|---|---:|---:|---:|---:|---:|
| a3 | O | 8.427 | 100.2 | 0.280 | 0.295 | 0.290 |
| a3 | H | 7.720 | 0 | — | — | 0.453 |
| a3 | R | 7.626 | 0 | — | — | 0.453 |
| 200K | O | 8.961 | 83.6 | 0.232 | 0.259 | 0.217 |
| 200K | H | 8.418 | 0 | — | — | 0.355 |
| 200K | R | 8.380 | 0 | — | — | 0.355 |

- O 每轮主机发 84–100 次 `cuMemcpyDtoDAsync`（主机 API 0.39–0.48 ms/轮）。H / R 没有了这些调用，D2D 之后的间隙也消失，`astral_q4_copy_chunks` 之后到 H2D 只剩约 0.01 ms/轮。
- node 级 trace（200K，可以看到 verify graph 内部）：H 每轮 61 个 D2D 节点（6.5 MB，设备 0.056 ms），R 为 0；设备忙 7.996 → 7.931 ms/轮。
- 这一版 nsys（2023.3.3）的 sqlite 仍没有 GRAPH_TRACE 表（与 D2b 相同），graph 级的忙 / 空闲不可用。各文件见 `gaps_N_<臂>_<文本>_<graph|node>.txt`。

## 结论

- [事实] 快照与 record 的主机提交和图内复制节点都已去掉。
- [推断] 剩余的快照设备复制约 0.14–0.16 ms/轮（H 与 O 的图外 kernel 时间差），约占每轮 1.7–2%。这是 GDN / PLE 状态双缓冲的上限；双缓冲要改 conv / 递推 kernel 的读写指针，并让 verify graph 按 bank 分两套，暂缓。
- [推断] graph 级每轮 8.38 ms 减去 node 级设备忙 7.93 ms，约 0.45 ms/轮（5%）是非 kernel 时间，主要在 draft 与 verify 之间的主机往返（每轮 7 次 H2D、3 次 D2H、约 12 次同步）。node 级会放大 launch 开销，这个差值只是估计 [待验证]。
