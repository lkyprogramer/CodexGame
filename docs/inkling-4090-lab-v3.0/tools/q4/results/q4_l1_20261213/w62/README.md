# L3 窗口 62：持久 kernel 的同步成本与 CUDA Graph 的 kernel 边界（v3.0.452，2026-12-16）

- 脚本 [q4_l3_w62.sh](../../../q4_l3_w62.sh)，源码 [l3_barrier.cu](../../../l3_barrier.cu)。只是微基准，不改引擎。生产停机，guard 前后为 0（[STATUS](STATUS.txt)）。
- 方法：1,000 个相互依赖的小相位，每个相位读写 8,192 个 float。比较四种形式下每个边界的耗时：
  - graph：把 1,000 个小 kernel 作为一个 graph 重放，即部署的 decode 形式；
  - 原子 barrier：单个持久 kernel，用全局计数器加 sense reversal 做网格同步；
  - grid.sync()：cooperative groups 的网格同步（cooperative launch）；
  - flag 交接：block 0 做完写一个 flag 字，其余 block 等它，代表最便宜的依赖形式。
- 每格取 30 次中的最好值，共跑 3 遍（[MB_r1](MB_r1.jsonl)–[r3](MB_r3.jsonl)）。第 2、3 遍一致，第 1 遍略高。

## 每个边界的耗时 [事实]（µs，第 2–3 遍）

| grid（block 数，每 block 256 线程） | graph | 原子 barrier | grid.sync | flag 交接 |
|---|---:|---:|---:|---:|
| 33 / 64 / 128 | 0.78 | 0.94 | 0.63–0.64 | 0.31 |
| 256 | 0.89 | 1.05 | 0.73 | 0.31 |

## 读数 [推断]

- 在 sm_89 上，持久 kernel 的全网格同步只比 graph 的 kernel 边界便宜约 0.15 µs。自写的原子 barrier 反而比 graph 慢。
- 只有点对点 flag 能把边界降到约 0.3 µs。但 decode 的 GEMV 链每一步都要上一步的完整输出，是全对全依赖，用不上点对点交接。
