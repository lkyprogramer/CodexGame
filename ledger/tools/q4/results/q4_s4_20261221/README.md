# Qwen4 S4 第一步：每轮 host 往返测量（v3.0.489，2026-12-21）

用户 12-21 同意“开启 S4，包括重启服务、释放显存，现在暂时不使用”。复盘文档里的 S4 是设备侧 token 闭环，估计每轮省约 0.27 ms。按先前说定的做法，第一步只测量：每轮里有多少时间是 GPU 在等 host，省得下 ≥0.1 ms 才写代码。

## 结论

- **过了 0.1 ms 的线，S4 进入写代码阶段，但改动对象要换**：host 往返几乎都集中在 verify 之后的采样阶段（`Session::cand_rows`），不在 draft 和 verify 之间。
  - [事实] 采样阶段每轮平均 364.5 µs（中位 296.7），其中 `astral_q4_sample_cand` kernel 138.9 µs，D2H 拷贝 14.4 µs，其余约 211 µs 是 host 在同步、逐行发拷贝、算二分（[B1_phases.txt](B1_phases.txt)）。
  - [事实] 47.5% 的轮次采样要 launch 3 次 kernel，2.1% 要 4 次，平均 2.06 次（[B1_phases2.txt](B1_phases2.txt)）。原因是生产用默认采样参数（`ASTRAL_Q4_DEFAULT_SAMPLING=1`，带 top_k），某行在 20 nats×temp 的范围里候选超过 4096 个时，host 用二分法缩小范围重新 launch，每次都要同步、拷回行头再决定。
  - [事实] `astral_q4_sample_cand` 每行只用一个 block（1024 线程），每次 launch 平均 67.5 µs。一行是 248,320 个 f32（约 1 MB），相当于单个 SM 约 15 GB/s 的读速度。
  - [事实] 每行候选单独拷一次（行头 1 次 + 每行 1 次），平均每轮 7.2 次 D2H；相邻两次之间约 9 µs，几乎都是 host 开销。
- **估计收益** [推断]：换成一次 launch、每行多个 block、在设备上直接定出 top_k 阈值，再一次拷回全部候选，采样阶段可降到约 50–60 µs，每轮省约 0.25–0.30 ms（扣除 nsys 自身 4.4% 的开销后），即 A 臂每轮 7,974 µs 的 3–4%。高于预登记 server 门要求的 1.5%。
- **输出不变的依据** [推断，待 selftest 和回放验证]：host 的 `Sampling::dist` 对候选按 (logit 降序, id 升序) 排序后截到 top_k，所以只要候选集包含“范围内、值 ≥ 第 k 大值”的全部元素，结果就逐位相同。二分法返回的集合满足这一点，设备上精确求第 k 大值的集合也满足；候选数在范围内不超过 4096 时两者都返回范围内全部元素。

## 做了什么

脚本在 [s4_measure.sh](../../s4/s4_measure.sh) 和 [s4_measure2.sh](../../s4/s4_measure2.sh)。两次都先确认请求日志空闲 ≥120 s，再停生产；实验服务用生产的 run.sh，只改端口和请求日志（打开 `ASTRAL_REQUEST_LOG_ROUNDS=1`），二进制和生产相同（[prod_bin_sha.txt](prod_bin_sha.txt)）。

1. **A 臂**：不挂 profiler，用 v3.0.487 的 Pi 回放集（102 个请求，固定 seed 487000）跑一遍，237 s。
2. **B 臂**：同一回放挂 `nsys profile --trace=cuda --cuda-graph-trace=graph`，247 s。
   - [事实] 每轮 propose+verify 时间 A 7,974.1 µs，B 8,328.2 µs，nsys 本身多出 4.4%（[A_rounds.txt](A_rounds.txt)、[B_rounds.txt](B_rounds.txt)）。
   - [事实] A、B 的 102 个请求输出完全相同（[AB_same.txt](AB_same.txt)），说明冷启动加固定 seed 可复现，profiler 不改输出。
   - [事实] 整段 247 s 的 trace 导入失败：nsys 2023.3 报 “Wrong event order”（[B_import_error.txt](B_import_error.txt)），报告没能生成。
3. **B1 臂**：重启一次，只截 30 s 窗口（`--delay 110 --duration 30`），导出成功。
   - [事实] 图模式下导出的 sqlite 里没有 CUDA graph 执行记录，只有图外的 kernel 和拷贝。所以 [B1_gaps.txt](B1_gaps.txt) 按“相邻两次采样之间”算出的 idle 把 verify 图的执行时间也算了进去，**不能当作 GPU 空闲**，不采用。
   - 采用的是 [q4_s4_phases.py](../../s4/q4_s4_phases.py) 和 [q4_s4_phases2.py](../../s4/q4_s4_phases2.py)：采样阶段全部在图外，可以完整看到。阶段定义为相距 <1 ms 的一串 `sample_cand` launch，从它前面的 H2D 起，到其后最后一次拷贝止。窗口内 3,160 个阶段。

## 按 launch 次数分

| launch 次数 | 占比 | 阶段平均 µs（中位） | kernel µs | 拷贝次数 | 其余 µs |
|---|---|---|---|---|---|
| 1 | 46.0% | 344.2（180.4） | 66.2 | 8.5 | 255.9 |
| 2 | 4.4% | 291.0（228.6） | 140.7 | 7.9 | 144.0 |
| 3 | 47.5% | 387.6（334.6） | 203.4 | 11.0 | 174.5 |
| 4 | 2.1% | 438.6（437.3） | 269.2 | 15.1 | 157.5 |

单次 launch 的阶段平均值被少数大行拉高（单次拷贝平均 2.6 µs，最多 4096 对，32 KB），中位只有 180 µs。

图外其他部分：draft 阶段每轮 120.6 µs，其中 kernel 109.7 µs，基本没有 host 空等；`astral_q4_copy_chunks`（提交时搬状态）每次 107 µs，约 1.5 次/轮，是 kernel 时间，不属于 S4。

## 生产与驱动

- 生产停了两次：03:26:19–03:38:12（A、B 臂）和 03:40:26–03:43:52（B1 臂）。每次停之前请求日志都已空闲（2,599 s 和 3,446 s）。恢复后 `/v1/models` 返回 200（[STATUS.txt](STATUS.txt)）。
- 重启后空闲显存从 993 MiB 回到 4,335 MiB。
- driver guard 在每个臂前后都是 unchanged（guard_*.txt）。

## 下一步

S4-a：设备侧采样候选。
- 新 kernel 每行用多个 block，在设备上求出最大值、范围内的个数和精确的第 k 大值，一次 launch 写出候选；host 只同步一次，用一次拷贝取回全部行头，再用一次拷贝取回全部候选。
- 在 fork 里默认关闭。
- 验证依次是：selftest 对照现有 kernel 加 host 二分的结果逐位比较；102 个请求回放逐位相同；预登记的 server 门（比值 ≤0.985，配对 CI 上界 <1，冷 prefill ≤1.03）。
