# Q4-26 共享前缀池：GPU 门、HTTP 门与上线（v3.0.463，2026-12-17）

方案见仓库 `docs/Qwen4_多会话KV分层与调度方案_20261217.md` §6。各门都在生产停机期间跑，结束后脚本自动恢复生产（ready 200）；驱动检查前后都通过。

## 实现（fork q4-m0 42ae1d4，基于 76e66c6；二进制由同一棵树的 af9f7a0e 构建）

- 开关 `ASTRAL_Q4_PREFIX_POOL=<n>`，要求同时开主机层 `ASTRAL_Q4_HOST_PARK`。默认关：不切分、不存。
- 锚点（`qwen4chat.rs` 的 `render_anchored`，chat 与 Responses 共用）：
  - 第一个锚点在 effort + 工具定义那一轮之后；
  - 第二个锚点在开头连续的 system / developer 消息之后（有这些消息时）。
  - 同一个客户端每个新会话的第一段都相同；同一设置（例如同一工作目录）下第二段也相同。
- 未命中（`run_tokens`）：状态还没算到的锚点，依次先 prefill 到锚点，在锚点处把状态拷到主机层作为共享前缀（池里已有则跳过）。
  - 只存不少于 `ASTRAL_Q4_PREFIX_MIN`（默认 1024）token 的锚点；
  - 与下一个锚点相距不到该值的锚点不存，但仍在那里切开 prefill，这样所有路径在锚点之后的 launch 都相同。
- 命中（`switch`）：最长的共享前缀比所有停放 / 驻留会话的命中都长时，从主机层恢复一份副本（池项保留），从锚点接着算。
- 淘汰：最多 n 项，最久未用先走；主机层 TTL 到期也走；主机层要给停放会话腾地方时先丢池项。
- 日志：`request_end` 记 `anchors`、`pool`（stored / split）、`pool_ms`、`pool_entries`；park 来源为 `pool` / `switched-pool`。
- CPU 单测：astral-api 64 个全过（新增锚点测试与 `oldest` 测试），astral-model qwen4 9 个全过。

## 结果

**GPU 门**（`q4_pool_gate.sh`，二进制 af9f7a0e，`gate_sum.txt`）[事实]

- G1：hp test（PARK 2000）与 ref 11/11 逐位相同。hp 的 prompt 锚点只有 13 / 35 token，池不触发，验证的是池代码不改变原有停放路径。
- 共享前缀：PX = 约 1.4 万字符的系统消息 + 24 个工具，锚点 6,496 / 10,392 token；N1–N3 是三个新会话，N4 工具相同但系统消息不同；O1–O3 是其他会话。
  - A 轮（N1 未命中并存池）与 B 轮（N4 先未命中，N3、N2、N1 依次命中）的 7 个答案逐位相同：从池起步与未命中答案一致。
  - 新会话首字：不开池 0.918 / 0.931 s，开池 0.168 / 0.176 s（复用 10,392 token，恢复 25–37 ms）。
  - N4 只共享工具段：0.946 → 0.537 s（复用 6,496，再存自己的第二段）。
  - 未命中的代价：N1 1.142 s，不开池 0.957 s，多约 0.19 s（两次切分 + 存池 119 ms）。
- 大前缀（520 个工具，约 13.9 万 token，同 Codex App 带插件时的实测量级）：
  - M2 首字 11.252 → 0.492 s（复用 139,300 token，恢复 148 ms）；
  - M1 未命中 11.56 → 11.88 s（存池 312 ms）。两个锚点相距 22 token，只存一份。
- 与不开池比（参考项）：A 7 个答案中 6 个相同，大前缀 3 个中 1 个相同。差异来自锚点处切开 prefill，数值类别与已上线的续写（continue）相同，R1 门已覆盖。

**HTTP 门**（`q4_sched_http.sh`，二进制 af9f7a0e，`ASTRAL_Q4_PREFIX_POOL=12`，开池两次 + 不开池对照一次，`http_sum.txt`）[事实]

- 7 项检查三次都通过，X3 子代理读 nonce、X4 review 都通过；所有步骤 rc=0，服务日志无 panic / error。
- 新会话首请求（开池两次 / 不开池）：

| 步骤 | 开池 | 不开池 |
|---|---|---|
| p1（pi 首轮，1,992 token，未命中） | 313 / 312 ms | 182 ms |
| x1_1（Codex 首个会话，9,257 token，未命中） | 901 / 901 ms | 760 ms |
| x2_1（Codex 另一工作目录，11.4 万 token） | 8,582 / 8,593 ms，从池复用 4,046 | 8,784 ms |
| x3（Codex 第三个工作目录，9,289 token） | 690 / 695 ms，从池复用 4,046 | 908 ms |
| x4 review（3,302 token，未命中） | 425 / 424 ms | 299 ms |

  - 这套门里每个 Codex 步骤都在不同工作目录，第二段系统消息都不同，所以只共享工具段（4,046 token）。同目录新会话的收益看 GPU 门（0.92 → 0.17 s）。
  - 每个客户端设置第一次出现时多约 0.13 s（切分 + 存池）。
  - 第二次开池中，X3 子代理的两次后续请求从池里复用 6,657 token，首字 138 / 146 ms（冷启动 705 ms）。
- 续写首字 77–128 ms，与上线版相同；池项最多 10 个；服务器 RSS 峰值 7.25 GiB（不开池 5.73 GiB），MemFree 最低 23.85 GiB。
- 判分修正（v3.0.463）：p3 的期望行号原来用 `grep "raise IncompleteRead"` 生成，其中 467、514 是注释（`# Ideally, we would raise IncompleteRead ...`）。开池两次的回答准确列出 6 处真正的 raise，但没提这两行注释，按旧判分判了 FAIL。
  - 改为只认代码行（`b5.code`：567 597 621 632 640 695），三次及更早各轮重新判分后 p3 都通过。
  - 旧 `b5.expected` 保留，脚本另写 `b5.code`。
- 早一轮（64dda810，两个锚点都存）的 HTTP 门 x1_2 FAIL：nonce 反转后末尾 3 位写错（`...f8c24`，应为 `...f82c4`）。这一请求走的是该会话自己的停放副本，没有用池（`rounds.txt`）。[推断] 是模型偶发错误；最终版两次开池 x1_2 都通过。

**上线**（`deploy_pool.txt`）[事实]

- 生产 run.sh 的 PARK 行加 `ASTRAL_Q4_PREFIX_POOL=12`，二进制换成 af9f7a0e。45 s ready，主进程环境里有该变量；驱动检查未变。
- 经 nginx 的检查（`rs_prodchk.sh`）全部通过：无 key 401、目录、chat 流、responses 流、codex exec。生产日志里 Codex 首请求已存池（锚点 4,047 / 8,028，池 2 项），续写照常 continue。
- 回滚：`cp bin/astral.a05798d4 bin/astral; cp run.sh.pre-pool-20261217 run.sh; cp IDENTITY.json.pre-pool-20261217 IDENTITY.json`，然后重启。
- 只关池：PARK 行删掉 `ASTRAL_Q4_PREFIX_POOL=12`，然后重启。

## 没做与限制

- 锚点只认开头的工具与 system / developer 消息。Codex 的环境上下文（cwd 等）在第一条 user 消息里，不在锚点内。
- 未命中多出的约 0.13 s 只在每个客户端设置第一次出现时付一次；池项被淘汰后会再付。
- 共享前缀只在主机层，不常驻显存：命中要恢复一次（约 10K token 25–37 ms，13.9 万 token 148 ms）。
- 池容量按项数（12）计，不按字节；主机层紧张时先丢池项。[推断] 10K token 一项约几百 MiB，12 项在 30 GiB 主机层内。

## 文件

- `gate.txt`、`gate_sum.txt`：GPU 门日志与汇总（`pool_sum.py`）。
- `http.txt` / `http2.txt` / `http_off.txt`、`steps*.txt`、`http_sum.txt`：HTTP 门两次开池与不开池对照（`http_sum.py` + `sched_http_sum.py`）。
- `rounds.txt`：早几轮（d66c55fd 单锚点、64dda810 两锚点都存）的检查结果。
- `unit_and_build.txt`：CPU 迭代、预检和构建。
- `deploy_pool.txt`：部署与经 nginx 的生产检查。
- 脚本：
  - `tools/q4/pool/`：`pool_gate.py`、`q4_pool_gate.sh`、`pool_sum.py`、`q4_deploy_pool.sh`；
  - `tools/q4/hp/hp_serve.sh`：也去掉生产 PARK 行的 `ASTRAL_Q4_PREFIX_POOL=N`；
  - `tools/q4/hp/http_sum.py`：加池列，p3 用 `b5.code`；
  - `tools/q4/sched/q4_sched_http.sh`、`tools/q4/hp/q4_hp_http.sh`：另写 `b5.code`。
