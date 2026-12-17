# Q4-25 调度与让出：GPU 门、HTTP 门与上线（v3.0.462，2026-12-17）

方案见仓库 `docs/Qwen4_多会话KV分层与调度方案_20261217.md` §5。两次门都在生产停机期间跑，结束后脚本自动恢复生产（ready 200）；驱动检查前后都通过。

## 实现（fork q4-m0 76e66c6，基于 5741f72）

- 开关 `ASTRAL_SCHED=1`。默认关：先进先出，不让出。
- 档位：
  - 先看 `x-astral-priority: interactive | background`；
  - 其次看 Codex 的 `x-openai-subagent`：`collab_spawn`、`thread_spawn`、`review`、`memory_consolidation` 算后台，`compact` 和其他值算交互；
  - 都没有算交互。
  - HTTP 解析只保留这两个 header，各最多 64 字符。
- 选下一个作业（`engine.rs` 的 `pick`）：
  - 先比档，后台等满 60 s 算交互档；
  - 同档内有等满 30 s 的，等得最久的先跑；
  - 否则"成本 − 4096 token × 已等秒数"最小的先跑，相同时等得久的先跑；
  - 成本 = prompt token 数 − 与最近 32 个会话共享的最长前缀（每 1024 token 一个 FNV 前缀标记）。
- 让出（`yields_to`，prefill 每个 launch 前检查一次）：
  - 条件：有更高档的作业在等；或有同档作业在等，它的成本 ×4 小于自己的剩余量，且剩余量 ≥ 8192。自己已等满 30 s 时不再给同档让出。
  - 每个作业最多让出 2 次。
  - 已算的部分登记为该会话的历史，下一个请求切换时把它停放。作业回到队首（排队时间不变），回来后从停放处接着算。
  - decode 不让出。
- 请求日志：
  - `request_prompt` 记 `subagent`；
  - `request_end` 记 `class` 和 `yields`；
  - 让出时记 `request_yield`，含已算 token 数。
- CPU 单测：astral-api 62 个全过，新增 6 个。
  - 覆盖：档位映射、前缀成本、pick 顺序、让出条件、让出后回队首。
  - 持续前台流量模拟：一个前台客户端连续发请求、GPU 不空闲，8 个后台作业陆续到达。每个后台作业都在"60 s + 一个前台作业 + 期间开始的后台作业"之内开始，前台也一直在跑。

## 结果

**GPU 门**（`q4_sched_gate.sh`，二进制 b50d35fc；与上线版只差映射多一个 `thread_spawn`）[事实]

- 顺序执行（SCHED=1）：hp test 与 ref 11/11 相同，没有让出。
- 重叠场景：B 是约 60K token 的冷 prompt，I 是约 2K token 的冷 prompt。B 发出 1.5 s 后发 I，共三对，greedy，各 64 token。

| 阶段 | 调度 | B 的标注 | I 首字（独跑 0.175–0.195 s） | 让出 | B 总耗时（独跑 4.72–4.86 s） |
|---|---|---|---|---|---|
| fifo | 关 | background | 3.39–3.55 s（多 3.2–3.4 s） | 0 | 4.72–4.86 s |
| bg | 开 | background | 0.228–0.259 s（多 0.05–0.06 s） | 3，都在 20,480 token 处 | 5.08–5.27 s |
| cost | 开 | 无（同为交互） | 0.222–0.261 s（多 0.05–0.07 s） | 3，同上 | 5.07–5.27 s |

- 三个阶段各 6 个答案，都与独跑逐位相同。
- B 回来时从停放区恢复：`unparked`，复用 20,480 token，切换 12 ms。
- 过关线是"一个 launch 加一次切换"，取 0.5 s；实测多 0.05–0.07 s。

**HTTP 门**（`q4_sched_http.sh`，二进制 a05798d4）[事实]

- 原有 7 项全过：pi 长会话 + 两个 Codex 会话交替续写。续写首字 77–128 ms，其中一次从 L2 恢复。
- X3：Codex 用 spawn_agent 派一个子代理读 nonce 文件，与 pi 的 p4 同时跑，答案正确。
- X4：`codex exec review --uncommitted`，指出了循环跳过第一个元素。
- 请求头：40 个请求里 33 个不带 `x-openai-subagent`，算交互；2 个 `collab_spawn`、5 个 `review`，算后台。
  - 二进制里的 `thread_spawn` 是 Codex 内部的表名，header 实际发 `collab_spawn`。两个值都映射到后台。
- 本轮没有发生让出：X3 子代理的 prefill 只有 7K token（2 个 launch），没有和 pi 的请求重叠。让出由 GPU 门覆盖。
- 服务日志无 panic / error；MemFree 最低 29.22 GiB。

**上线**（`deploy_sched.txt`）[事实]

- 生产 run.sh 的 PARK 行加 `ASTRAL_SCHED=1`，二进制换成 a05798d4（与推送的 76e66c6 是同一棵树）。45 s ready，主进程环境里有 `ASTRAL_SCHED=1`。
- 经 nginx 的检查（`rs_prodchk.sh`）全部通过：无 key 401、目录、chat 流、responses 流、codex exec。生产请求日志已带 `class` 字段。
- 回滚：`cp bin/astral.364a29a7 bin/astral; cp run.sh.pre-sched-20261217 run.sh; cp IDENTITY.json.pre-sched-20261217 IDENTITY.json`，然后重启。
- 只关调度：PARK 行删掉 `ASTRAL_SCHED=1`，然后重启。

## 没做与限制

- decode 不让出。交互请求赶上后台作业在 decode 时，要等它解码完。[推断] 子代理单次 decode 多在几百 token，约 1–3 s。
- 方案 §5 的工具等待保留（30 s 不降级）和 L2 预取没做。[推断] HTTP 门续写首字已在 77–128 ms，收益小；等真实多会话流量的统计再定。
- 成本没算"预计解码量"：请求只给 max_tokens 上限，没有可靠估值。
- 让出时已算的部分如果不到停放下限（`ASTRAL_Q4_PARK_MIN`，8192 token），不会停放，回来时重算。[推断] 最多重算 1 个 launch（4,096 token，约 0.33 s）。
- pi 默认不带 header，靠成本规则：子代理的冷 prefill 比主会话续写贵，自然排在后面。需要时可按方案 §3 给子代理单独配一个带 `x-astral-priority: background` 的 provider。

## 文件

- `gate.txt`、`gate_sum.txt`：GPU 门日志与汇总（`sched_sum.py`）。
- `http.txt`、`steps.txt`、`http_sum.txt`：HTTP 门（`http_sum.py` + `sched_http_sum.py`）。
- `unit_and_build.txt`：CPU 迭代、预检和构建。
- `deploy_sched.txt`：部署与经 nginx 的生产检查。
- 脚本：
  - `tools/q4/sched/`：`sched_gate.py`、`q4_sched_gate.sh`、`sched_sum.py`、`q4_sched_http.sh`、`sched_http_sum.py`、`q4_deploy_sched.sh`；
  - `tools/q4/hp/hp_serve.sh`：改为也去掉生产 PARK 行的 `ASTRAL_SCHED=1`。
