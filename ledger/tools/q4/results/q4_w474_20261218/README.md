# 第 3 项第一步：生产 decode 的 nsys 时间线与融合目标复核 · 2026-12-18

方案见仓库 `projects/qwen4/Qwen4_4090_极限差距复核与诊断方案_20261218.md` §5 第 3 项。脚本 [q4_w474_nsys.sh](../../q4_w474_nsys.sh)、[q4_nsys_critical.py](../../q4_nsys_critical.py)。生产二进制 sha256 前缀 5a70227420cb8287（cc8ebbd），环境同生产（102 个变量）。

## 结论

- **原定的 launch 融合收益被高估，暂停实现。** 我原来按每次 launch 约 2.2 µs 估算，HC 链和 `moe_combine` 的融合每步能省 0.35–0.4 ms。窗口 10 的实测否定了这个前提：`ROUTER_FUSE` 每步减少 80 次 launch，只省了 30–60 µs，图里每个 kernel 边界不到 1 µs（kernel 都用 PDL）。按此重估只能省 0.15–0.2 ms/步（约 4%）[推断]，补不上和 NInfer 之间的约 0.5 ms。
- [事实] 这次的时间线与窗口 61 一致。8K decode 每步 994 个 kernel，主 stream 678 个，主 stream kernel 合计 2.81 ms。只有逐节点追踪下的步跨度是 6.04 ms，真实服务一步是 4.29 ms，多出来的是逐节点追踪自身的开销。
- [事实] 从代码看关键路径（`layer_forward`，`ASTRAL_Q4_PAR`）：第二条 lane 只放 `wab`、attention prep 和共享专家；router 和路由专家在本 stream 上。MoE 层的串行链是：mix → router_fused → gate_up → swiglu → down → join → moe_combine → inject_rms → 下一位置的 dz GEMV → mix。
- [事实] 按"主 stream 每个空隙等的是间隙内最后结束的旁路 kernel"做的归因（[critical.json](critical.json)）没有意义：逐节点追踪把 677 个间隙每个都撑到约 4.8 µs，间隙里几乎总有某个并发 kernel 恰好结束，归因不反映因果。
- 建议的下一步：在同一张卡上对 NInfer 也取一次 decode 的逐 kernel 时间线，按类（稠密、专家、HC、GDN、注意力、head）和我们逐项对比，先找到 0.5 ms 具体在哪几类，再决定改哪些 kernel。

## 数据

- 三段步表（8K decode、8K verify_3、200K decode）：[timeline.txt](timeline.txt)。
- 主 stream 的大项（8K decode，µs/步）：gemv_q6 668、gemv_bf16 560（HC 的 dz 等）、hc_mix 280、nvfp4 head 258、gdn_recur 157、attn_sparse8 156、q8_0 head 154、hc_inject_rms 153。

## 运行记录

生产停机 12:14:28–12:18:21 UTC（约 4 分钟），停之前请求日志已空闲 1,107 s；之后生产 active，`/v1/models` 返回 200。driver guard 全部 unchanged（见 [timeline.txt](timeline.txt) 末尾）。sqlite 导出留在 4090 的 `runs/q4/w474/`，供后续分析。
