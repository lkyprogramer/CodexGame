# GPT「Qwen4 SoloSpec 实施方案」（2026-12-14）核实（v3.0.428）

- 来源：[Qwen4_4090_SoloSpec_Implementation_Plan_20261214.md](https://github.com/lkyprogramer/CodexGame/blob/fd89966ca9feefd22de6003a8ce3d225f86707fd/docs/Qwen4_4090_SoloSpec_Implementation_Plan_20261214.md)。
- 对方的基线：fork 88984c8、台账 v3.0.427。下文源码行号都按 fork 88984c8；本次的工作树是 cd56e43，在 88984c8 之上只多了混合 head。
- 文中提到的 CPU 附件（zip）不在仓库里，所以"22 项 PASS"无法复核。

## 1. 反馈的问题

| 问题 | 核实 | 处理 |
|---|---|---|
| profiler 用 `phases[1]` 当 decode | [事实] [main.rs:1091](https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/cli/src/main.rs#L1091)。带 `--append` 时第二个阶段其实是 append | 已改为按名字查找（fork 2338c94）。[w18 STATUS](../../tools/q4/results/q4_l1_20261213/w18/STATUS.txt) 里 append 那行的 "decode 792.72 ms/token" 就是这个误标；w18 的结论用的是 nsys，不受影响。w19–w22 的 V 步不带 append |
| verify 的计时口径 | [事实] `wall_ms` 包含第一次重复，profiler 的时间段不含。profiler 走 `verify()`：整行 logits 拷回主机（约 1 MB / 行，可分页内存）再 rollback；HTTP 走 `verify_greedy` | 新增 `first_rep_wall_ms` / `steady_wall_ms`，以及 `ASTRAL_PROF_VERIFY=greedy`。台账里 verify_k 的绝对值偏高 [推断]，A/B 差值仍有效。窗口 23 实测偏差 |
| 旧 sweep 无 gate / chance | [事实] JSON 只有 anchor_pos、anchor、path、draft_ms、cands、logits、scores | 不做离线回放，改为直接 GPU 原型（见 2.A） |
| `fingerprint()` 只覆盖 plan | [事实] | 部署身份靠 IDENTITY.json 里的二进制和 run.sh sha，不依赖它 |
| `ROUTE_LOG_VISITS=64` 截断 | [事实] | 只影响 Loop 计划（72 visits）；trunk 是 40 visits，L 阶段无关 |
| `dump_kept` / `kept_blocks` | [事实] 挂了草稿就拒绝；alias 下拒绝，而且会排序 | 不做 QSA 日志，见 2.B |
| 生产停启应走 `lab_window.sh` | 部分属实：包内 AGENTS 第 3 条确实这么写，但 [08 runbooks](../../docs/08_runbooks.md) 开头规定以用户最新授权为准、不经 lab_window | 台账自相矛盾，本版已修正 AGENTS 第 3 条。lab_window 会自动恢复生产，与"探索期间生产可以停"冲突 |
| 门判 HOLD 时退出码仍为 0 | [事实] | 部署是人工读 verdict 后手动执行，没有自动链；以后的门脚本补退出码 |
| HS1 把 completion_tokens < 32 排除出速度分母 | [事实] `q4_http_dec.py` 里 ok 的定义 | 与文档一致 |

## 2. 新增探索

**A. DFlash2 尾部重选**
- 源码前提都成立 [事实]：
  - greedy 路径用 `choice[acc]` 作下一个 anchor（[qwen4engine.rs:532](https://github.com/lkyprogramer/inkling-4090-engine/blob/88984c84c25528bdfd07db185b579766779545eb/crates/api/src/qwen4engine.rs#L532)）；
  - 每次 propose 都会算出 7 行 Top16 候选和 gate，并调用 `df2_select`；
  - `ingest_rows` 不写候选和 gate；`df2_select` 接受切片视图；
  - offset = j+1 的推导正确。
- 账面 [推断]：
  - propose 约 1.0 ms/轮。8K 每轮 7.67 ms、1.82 token；200K 每轮 9.52 ms、2.98 token。
  - 重选轮的成本约为正常轮的 0.88 / 0.90。要不亏，重选轮接受的草稿数需达到正常轮的约 73%（8K）/ 85%（200K）。
  - 上限约 5–6%。
- 处理：不建 trace + 离线回放工具，直接做只接 CLI 的原型 `ASTRAL_Q4_DRAFT_TAIL=one|fb`（fork 2338c94），窗口 23 按上面的门槛判定。
- **结果（v3.0.429，[窗口 23](../../tools/q4/results/q4_l1_20261213/w23/README.md)）：NO_BENEFIT** [事实]。重选轮接受的草稿只有 fresh 的 33–37%（中文约 67%）；spec ms/token 200K +7.7% 到 +8.9%，8K −0.1% 到 +3.7%。另实测 profiler verify 的整行 logits 拷回每行约多 0.11 ms。

**B. QSA 相邻 query 共享 KV 读取（qpair）：不做**
- verify_4 的 `attn_sparse8` 每层 25.5 µs，10 层约 255–260 µs/步，约占 verify_4 的 3%（[w13](../../tools/q4/results/q4_l1_20261213/w13/README.md)）。
- ncu：28.7 µs、0.15 TB/s、只用 4.4 MB，是延迟受限（[ncuv2](../../tools/q4/results/q4_l1_20261213/ncuv2/README.md)）。
- 8 个 GQA head 和相邻行读同一 KV，本来就由 L2 合并 [推断]。
- 上限不到 1–1.5%，记 DEFERRED。

**C. MoE multiplicity 诊断：不做**。只增加诊断，不产生速度。

**D. GDN C32：同意 DEFERRED**
- C64 三个 kernel 的 shared memory 用量（203,264 / 102,400 / 143,872 B）都超过 sm89 的 101,376 B [事实]；C8 用 93,056 B，已有负结果。
- C32 的预算算术正确。但递推池只有 1.17 s，快 2× 也只省约 0.59 s（3.3%），而且改变数值。

**E. 计时修正（PR-0a）：采用**，fork 2338c94。

## 3. 文档过时或遗漏的部分

- NVFP4 head：
  - HX35 HOLD（200K HS1 0.9998，每轮 token −3–4%）；
  - [窗口 21](../../tools/q4/results/q4_l1_20261213/w21/README.md) 查明原因在目标的 head；
  - [窗口 22](../../tools/q4/results/q4_l1_20261213/w22/README.md) 的混合 head 保住了接受率，进入 HX36。
- 遗漏 HC 子系统：
  - 200K prefill 中，HC 混合、注入与 MoE 合并占 2.83 s / 15.8%（[w18](../../tools/q4/results/q4_l1_20261213/w18/README.md)），bf16 HC 流预计可回收约 1.3–1.5 s [推断]；
  - verify_4 中 HC mix 820 + dz 648 µs/步，约 17%（w13）；
  - 专家 GEMV 1.83 ms/步。
  - 这三处都比文档的三个新方向加起来的上限大，排为下一阶段主攻。
