# Qwen4 代码评审：P0 修复与 P1 测量（v3.0.492，2026-12-22）

**结论**：P0 的六项正确性问题已修复并推送到 fork `main`，**没有部署**。P1 的五项性能改造逐项测完，没有一项达到预先写定的开工条件，全部关闭，不写代码。生产没有停过。

依据是 fork 的[评审文档](https://github.com/lkyprogramer/inkling-4090-engine/blob/0cbfa6a/docs/design/qwen4-code-review-20261221.md)（先在 `6d6c31b` 完成核实和改写）。

## P0：修复内容

| 项目 | 修复 | 提交 |
|---|---|---|
| QUAL-1 队列上限 | `==` 改为 `>=`，请求让出并重新入队后上限仍有效 | `4057e1a` |
| QUAL-4 工具调用 | 上一个调用没关闭又开始新的：当前调用已写完就开始下一个，否则标记按文本保留 | `4057e1a` |
| QUAL-5 `stop` 字符串 | 命中后通知引擎按 stop token 结束，保留前缀缓存，返回真实的 `cached_tokens` | `4057e1a` |
| MEM-2 `switch()` | 停放当前会话出错时，目标会话放回停放列表 | `4057e1a` |
| SEC-1 / SEC-3 HTTP | 收请求 120 s 期限；单行 16 KiB、128 条、共 64 KiB；写超时；格式错误返回 400 / 413 / 431 / 501 | `4057e1a` |
| MEM-4 GEMV 布局 | 各入口拒绝 split / tile LM head 和六位行；`read_ahead` 只接受由设备缓冲构造的区间 | `3d2a4d7` |
| MEM-1（部分） | 图捕获闭包 panic 时会结束捕获 | `3d2a4d7` |
| selftest 过滤 | `ASTRAL_SELFTEST_ONLY=<组名,...>`，组名写错报错 | `cc5dbb4` |

### 验证
- [事实] 4090 上 fmt、clippy 退出码 0；`astral-api` 75 项、`astral-kernels` 3 项、`astral-model` 77 项单测通过（[checks.txt](checks.txt)）。验证的提交 `1695d83` 与 `cc5dbb4` 的代码树相同。
- [事实] 把旧逻辑逐处放回，四个新测试各自失败（[mutation.txt](mutation.txt)）。
- [事实] selftest 跑了 12 组：10 组共 40 个用例通过；`head_tc`、`q8_s8_l` 显存不足，没有跑成（[状态](selftest_status.txt)、[输出](selftest.txt)）。生产占用后只剩约 1 GB。
- **没有验证**：完整 selftest、真实模型上的输出一致性、`stop` 后的前缀复用、`qwen4-turns --score` 路径。都需要停生产，放在部署门里做。`switch()` 的出错路径没有单测，只靠读代码确认。

## P1：测量结果

| 项目 | 开工条件 | 实测 | 结论 |
|---|---|---|---|
| PERF-6 每轮 7 次同步上传 | 每轮可省 ≥0.1 ms | 现在共约 50 µs，最快写法约 22 µs，最多省约 28 µs（[数据](perf6_uploads.txt)） | 不做 |
| PERF-9 Lookup 首轮建表 | 200K 时明显 | 200K 为 4.9 ms，每个请求一次（[数据](perf9_lookup.txt)） | 不做 |
| PERF-3 稀疏注意力的 bank conflict 与 scale | 微基准有收益 | 两项都在 PV 阶段；去掉整个 PV，K=512 时 70.0 → 69.8 µs（[v3.0.487 selftest](../q4_v2_20261221/selftest.txt)），更早的诊断测得 PV 占 0.9% | 不做 |
| PERF-5 indexer 打分 | 微基准有收益 | 现行 97.11 µs，`uint2` 97.38，再加 `ldmatrix` 102.35（[数据](perf5_indexer.txt)） | 不做 |
| PERF-1 8 行/block 并复用 `red` | 明显低于 10.08 µs | 2048 × 4096、T=8：最好 13.35 µs，现行 10.14 µs（[数据](perf1_q6gemv.txt)） | 不做 |

- 所有 kernel 变体与现行 kernel 逐位一致。
- [推断] PERF-1 变慢的原因：每个 block 都要重新暂存一份 x，block 数翻倍，x 的拷贝也翻倍；而 128 个 block 本来就能同时驻留。
- PERF-6 的 7 次按 `propose` 25.3 + `upload`（t=5）19.9 + `ingest_rows` 5.1 µs 计算，是相对无上传的增量，后接 150 µs kernel。微基准不含生产进程里 CPU 缓存变冷的影响 [推断：量级不变]。
- PERF-5 的绝对时间高于 [ncu11](../q4_l1_20261213/ncu11/README.md) 的 61.5 µs，测法不同，只用来做相对比较。

## 环境
- 微基准和 selftest 都在生产旁边跑，开跑前生产请求日志空闲 ≥120 s，运行期间没有新请求。driver guard 前后均 rc 0。
- 源码和脚本在 [bench/](bench/)；`perf1_bench.cu` 由 [q4_v1_478_bench.cu](../../q4_v1_478_bench.cu) 扩展。
