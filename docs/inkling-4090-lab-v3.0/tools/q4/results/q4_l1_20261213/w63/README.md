# L3 窗口 63：部署配置 decode 每步的设备空闲（v3.0.452，2026-12-16）

- 脚本 [q4_l3_w63.sh](../../../q4_l3_w63.sh)，解析脚本 [l3_crit.py](../../../l3_crit.py)。环境取自生产 run.sh（[prod_env.txt](prod_env.txt)），二进制 4fdf4bf。生产停机，guard 每次运行前后为 0（[STATUS](STATUS.txt)）。
- 第一次运行时 `--verify 4` 低于草稿块 8，qwen4-prof 报错，没有数据。改成 `--verify 4,8` 后重跑，即本目录的结果。
- 方法：
  - 只看 decode，文本 doc_8192 和 doc_204800。
  - nsys 开 graph node 追踪，用 l3_crit.py 统计。计算 kernel 的并集不含 L2 预取 kernel `astral_q4_read_ahead`，后者在旁路 stream 上。统计内容为并集中的空闲段、主 stream 的间隙，另附 [l1_nsys_steps 的分类](T_doc_8192_decode_steps.txt)。
  - 同一阶段不开 nsys 再跑 3 次，取真实墙钟（W_*_prof.json）。

## 结果 [事实]（µs/步，61 步平均）

| | 8K | 200K |
|---|---:|---:|
| nsys 下每步 span | 6,201 | 6,535 |
| 全部 kernel 的并集忙 | 4,302 | 4,788 |
| 计算 kernel 的并集忙（不含 read_ahead） | 4,265 | 4,752 |
| 并集中最长的一段空闲（每步 1 段） | 1,860 | 1,712 |
| 其余空闲：742 段，其中约 738 段 &lt; 1 µs | 76 | 72 |
| 不开 nsys 的 decode 墙钟，3 次（ms/token） | 4.947 / 4.949 / 4.952 | 5.421 / 5.422 / 5.428 |
| 墙钟 − 全部 kernel 的并集忙 | 0.65 ms | 0.63 ms |

## 读数

- [事实] graph 内几乎没有设备空闲：并集空闲约 75 µs/步，占 1.5%。4 条 stream 叠在一起后，主 stream 自己的空档大多是在等旁路 stream。
- [推断] 持久 kernel 去掉 kernel 边界能拿回的上限：
  - graph 内空闲约 0.075 ms，加上约 700 个依赖边界 × 0.15 µs（窗口 62 中 grid.sync 与 graph 的差）约 0.1 ms，合计约 0.18 ms/token，即 3.5%。
  - 即使每个边界都能换成 0.3 µs 的 flag（不现实），也只有约 0.4 ms，即 8%。
  - 两者都低于 L3 的 10% 门槛。
- 每步有一段 graph 外的空闲：
  - [事实] nsys 下为 1.7–1.9 ms，被 node 追踪放大；不开 nsys 时按墙钟推算约 0.64 ms/token。
  - [推断] 它属于 qwen4-prof 的 plain decode 循环：每个 token 一次 graph 重放加一次主机同步。生产走 spec，v3.0.440 测得每轮非 kernel 时间约 0.13 ms（1.6%）。
  - 已查明（v3.0.453，GPT 的复核文档 2026-12-16 提示）[事实]：qwen4-prof 的 decode 循环里，`sess.step` 每个 token 都把整张 logits 读回主机，再在 CPU 上做 argmax。走 GPU argmax 的 qwen4-spec plain，在[窗口 59](../w59/summary.txt) 中为 8K 4.38 ms、200K 4.85 ms，与本表的并集忙 4.30 ms 和 4.79 ms 只差 0.06–0.08 ms。所以这 0.64 ms 是测量工具自身的开销，生产路径上不存在，不排优化。
- 未覆盖：持久 kernel 的另一项收益是跨算子把下一步的权重预读进共享内存，让受延迟限制的小 kernel 少等一次读。这里测不出来，需要写原型 kernel。按用户 2026-12-16 的意见，暂不占 4090 写新 kernel。
