# 默认采样上线与跨请求草稿缓存的离线评估（v3.0.464，2026-12-18）

来源：对三份外部材料的调研（looping 博客、qwen4-agentic-playbook、BigRabbit arXiv 2612.22935），用户确认后按建议执行。第 1 项已上线；第 2 项离线评估后不做；第 3 项（思考预算）另做。

## 第 1 项：chat 请求不带采样字段时用发布方推荐的采样

**为什么**：v3.0.454 的 pi 验收里，贪心解码跑 52 个任务失败 2 个，一个绕圈，一个思考写不完；改成采样后 0 失败。之前只在客户端修过（pi 的 `samplingParams`）。不配这项的客户端（例如用户 Mac 上原来的 pi 配置）仍然拿到贪心解码。`/v1/responses` 早已默认用发布方推荐的采样，chat 没有。

**实现**（fork q4-m0 549a92a，基于 42ae1d4）：
- 开关 `ASTRAL_Q4_DEFAULT_SAMPLING=1`，默认关。
- 打开后，Qwen4 `/v1/chat/completions` 请求缺失或为 null 的 `temperature` / `top_p` / `top_k` 填发布方推荐值 1.0 / 0.95 / 20，与 `/v1/responses` 共用一个函数（`responses::release_sampling`）。
- 请求发了的字段优先；显式 `temperature: 0` 仍是贪心。
- `/v1/completions` 的默认仍是贪心，实验室的逐位门用它。
- `request_prompt` 日志多一个 `sampling_filled`，记补了几个字段。
- 单测：astral-api 65 个全过（新增 1 个），clippy 0（`unit_and_build.txt`）。

**GPU 门**（`q4_ds_gate.sh`，五次全新 lab 服务器，带生产开关，`gate_sum.txt`、`drivers.txt`）[事实]：

| 检查 | 结果 |
|---|---|
| 开关关闭时，新二进制与现部署二进制（af9f7a0e）输出相同（R1–R4 chat、C1 completions） | 5/5 逐位相同 |
| 开关打开、不带字段：R1–R3 补 3 个字段并采样，R4（只给 0.6）补 2 个，C1 仍贪心 | 通过 |
| 开关打开、显式发送 1.0 / 0.95 / 20（R4 为 0.6 / 0.95 / 20），与不带字段的输出相同 | 5/5 逐位相同 |
| 开关打开、`temperature: 0`，与开关关闭时的贪心输出相同 | R1–R3、C1 逐位相同 |

**HTTP 门**（`q4_sched_http.sh`，`PI_WRAP=pi-pa`：pi 不发采样字段，`http_sum.txt`、`http_sampling.txt`）[事实]：
- 原 7 项检查、X3 子代理读 nonce、X4 review 全过；11 步 rc 全为 0，服务日志无 panic / error。
- pi 的 30 个 chat 请求全部补了 3 个字段、按 spec-sampled 解码；Codex 的 21 个 Responses 请求不变。

**上线**（`deploy_ds.txt`）[事实]：
- 生产换成 549a92a，run.sh 的 PARK 行加 `ASTRAL_Q4_DEFAULT_SAMPLING=1`，停机约 45 s。
- 经 nginx 的检查全过：无 key 401、模型目录、chat 流、responses 流、codex exec。不带字段的 chat 检查请求补了 3 个字段，按 spec-sampled 解码。
- 回滚：`cp bin/astral.af9f7a0e bin/astral; cp run.sh.pre-ds-20261218 run.sh; cp IDENTITY.json.pre-ds-20261218 IDENTITY.json`，然后重启。只关默认采样时，去掉 PARK 行上的开关重启即可。

**影响**：
- [推断] 不发采样字段的客户端 decode 慢约 11–15%，因为采样下每轮接受的 token 更少（v3.0.454 实测）。要速度的客户端可以显式传 `temperature: 0`。
- 实验室工具：`hp_serve.sh` 照样去掉生产 PARK 行上的这个开关，所以逐位门不受影响。其他从生产 run.sh 派生的实验室脚本会继承它；凡是依赖"不传就是贪心"的请求，需要显式写 `temperature: 0`。

## 第 2 项：跨请求草稿缓存（离线评估，不做）

**问题**：qwengine 的 `QWENGINE_SUFFIX_CACHE` 把最近 65,536 个输出 token 存成环形缓存，按 8 和 4 个 token 的窗口匹配，作者在 5090 上自报 coding-turn2 从 720 涨到 1,592 tok/s。我们已上线的 lookup（`ASTRAL_Q4_LOOKUP=8`）只查当前上下文。跨请求这一种以前从来没评估过。

**方法**（`pa_ring.py`、`q4_ring_run.sh`；只输出汇总数字）：
- 在 v3.0.454–455 的 5 组实验室 pi 运行上回放：ab_g_off、ab_s_off、ab2_s_off、r2、r3，都关着 lookup，每轮都是实测的 DFlash2 轮。贪心和采样两种都有。
- 每轮先查当前上下文（已上线的 lookup），没命中再查环形缓存，再没命中才用 DFlash2。
- 计时模型同 `pa_lookup_sweep2.py`：lookup 轮按 50 µs 加实测 verify 中位数计。草稿模型的追赶不计，所以结果偏乐观。
- 三种范围：
  - **session**：只借同一 pi 会话的早先请求（含子代理）；
  - **others**：再加另一任务族的会话；
  - **all**：所有早先请求，包括前几遍重放的同一批题目。all 是基准测试的假象，只作上限参考。

**结果**（`ring/*.txt`，相对"只开 lookup"）[事实]：

| 运行 | 解码 | session 8 / 8+4 墙钟 | others 8 / 8+4 墙钟 | all 8 / 8+4 墙钟（上限） |
|---|---|---|---|---|
| ab_g_off（第二档） | 贪心 | +0.15% / +1.02% | +0.15% / +1.02% | +3.83% / +4.18% |
| ab_s_off（两档） | 采样 | +0.09% / +0.60% | +0.63% / +0.94% | +3.91% / +3.33% |
| ab2_s_off（第二档） | 采样 | +0.13% / +0.97% | +0.13% / +0.97% | +2.96% / +2.54% |
| r2（两档） | 贪心 | +0.06% / +0.17% | +0.23% / +0.25% | +1.37% / +1.30% |
| r3（两档） | 采样 | +0.10% / +0.49% | +0.56% / +0.66% | +3.46% / +2.50% |

- 校准：同一回放下，单开 lookup 算出 decode +6.5–10.2%，与 v3.0.455 实测的 +7–8% 一致。
- 真实范围（session、others）：decode +0.1–1.8%，墙钟 +0.1–1.0%，远低于墙钟 ≥ +4% 的门槛。
- 只有把同一批题目重放的输出也算进去（all），墙钟才到 +1.3–4.2%。qwengine 的 turn2 数字也属于这种情况。
- [推断] 原因：同一会话里前几轮的输出大多已经在 prompt 里，当前上下文的 lookup 已经覆盖了。
- **结论**：不改引擎，跨请求草稿缓存结案。

## 文件

- `gate.txt`、`gate_sum.txt`、`drivers.txt`：GPU 门。
- `http.txt`、`steps.txt`、`http_sum.txt`、`http_sampling.txt`：HTTP 门。
- `unit_and_build.txt`：单测与构建。
- `deploy_ds.txt`：部署与经 nginx 的生产检查。
- `ring/`：第 2 项的回放结果。
- 脚本：`tools/q4/ds/`（ds_gate.py、ds_sum.py、q4_ds_gate.sh、q4_deploy_ds.sh）；`tools/q4/pa_ring.py`、`tools/q4/q4_ring_run.sh`。修改：`hp/hp_serve.sh`（去掉新开关）、`sched/q4_sched_http.sh`（`PI_WRAP`）。
