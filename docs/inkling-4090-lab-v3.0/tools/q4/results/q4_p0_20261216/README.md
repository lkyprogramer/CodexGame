# P0 主机侧 lookup 原型与 pi A/B（v3.0.455，2026-12-16）

**结论**
- **decode 提速稳健**：同一套 pi 任务上，fork 009a130 开 `ASTRAL_Q4_LOOKUP=8` 后，第二档（长上下文）decode 每 token 快 7–8%。三组独立对照都在这个范围：greedy +8.3%，采样 +7.1% 和 +7.3%。
- **墙钟提升落在门槛边缘**：第二档墙钟三组合计（按等量输出折算）+3.8%，原始值 +3.9%，预设门槛是 ≥ +4%。三组分别为 +4.8%、+3.1%、+3.8%，差异在噪声范围内。
- **无副作用**：0 失败，检查全部通过，首 token 时间不变。
- **已部署**：按授权"改变数值的优化可上生产"，只更新了生产文件，生产保持停机，冒烟通过。回滚命令见下文。
- **A 已生效**：生产用的 pi（`~/pi/agent-dir`）现在发送发布方推荐的采样参数。

## A：pi 采样参数（`pa_pi_release_sampling.py`、`pa_capture_check.py`）

- [事实] 改动前，pi 在 high / xhigh / off 三档都不发采样字段，服务端按 greedy 解码。
- [事实] 改动后三档都发 `temperature 1, top_p 0.95, top_k 20`（`capture_check.txt`；抓包只记录请求体字段，不记录请求头）。
- 原文件备份为 `models.json.pre-v3.0.455`，sha 前缀 28ddca6d…，与改动前一致。撤回命令：`python3 -IB pa_pi_release_sampling.py --revert`。只改客户端，服务端与其他客户端不受影响。

## 实现（fork 009a130，`crates/api/src/qwen4engine.rs`）

- **机制**：每轮在 anchor 处，取"提示 + 已发送 token"的最后 n 个 token，在此前最近一次出现的位置之后取最多 block − 1 = 7 个 token 作为草稿，替代 DFlash2 的提案。
  - 开放寻址表：每个 n-gram 只记最近位置；命中后逐 token 核对，表最多用一半槽位。
  - 草稿上下文仍由 `Session::commit` 喂入所有已提交 token。
  - lookup 提案和 DFlash2 一样是单点草稿，所以采样轮保持目标分布，greedy 轮属于 B 类（数值可变）。
- **开关**：`ASTRAL_Q4_LOOKUP=<n>`（2..=64），默认关闭；`ASTRAL_Q4_LOOKUP_MIN`（最短提案长度，默认 1）。
  - 开启后，请求日志多出 `lookup_rounds` 和 `lookup_accepted` 两个字段，实验室 round log 每轮多一个第 7 元素。
- **验证**：precheck fmt=0、clippy=0，各 crate 诊断数与 427567e 相同；release build=0，二进制 sha 前缀 6b21db94…；qwen4engine 单测 12 个全部通过（新增 3 个）。见 `build/`。

## 离线扫参（实验前，`pa_lookup_sweep*.py`）

- [事实] 在 r3 / r2 日志上，最短提案长度 1–7 的结果完全相同：命中时几乎都有 7 个 token 可用（`sweep_g_lmin.txt`）。
- [事实] DFlash2 的草稿宽度是自适应的。verify+commit 耗时随宽度增长：宽 1 约 4.7 ms，宽 8 约 9.0 ms。
- [事实] 匹配长度 L 越长，接受越多：L ≥ 64 时平均接受 6.7–7.0；L 为 8–11 时为 3.3–3.6，其中 20–26% 一个都不接受。
- [事实] 即便如此，"命中就给满 7 个"仍优于所有按 L 收窄宽度的策略（门槛 Lmin12–64、斜坡 ramp2–6），在三份日志上都成立（`sweep_width.txt`）。所以没有加宽度策略，n 取 8。

## A/B（`q4_pa_run_v4.sh`、`q4_pa_ab_chain*.sh`、`pa_ab.py`；同一二进制，只切换开关）

| 组 | 轮数 | 第二档 decode ms/token（关→开） | 第二档墙钟（关→开） | 输出 token（关→开） | 按等量输出折算 |
|---|---|---|---|---|---|
| greedy，只跑第二档 | 3 | 2.751 → 2.540（+8.3%） | 135.6 → 131.3 s（+3.3%） | 27,518 → 28,274 | +4.8% |
| 采样，第一档 + 第二档 | 3 | 3.049 → 2.846（+7.1%） | 145.0 → 135.5 s（+7.0%） | 27,793 → 25,978 | +3.1% |
| 采样，只跑第二档，先开后关 | 5 | 3.037 → 2.832（+7.3%） | 254.7 → 248.3 s（+2.6%） | 51,262 → 52,257 | +3.8% |
| 三组合计 | 11 | 2.966 → 2.758（+7.6%） | 535.3 → 515.1 s（+3.9%） | 106,573 → 106,509 | +3.8% |

- [事实] 开关会让两臂轨迹分叉：greedy 下 78 个请求只有 3 个输出完全相同，采样下全部不同。所以墙钟按"开臂实测 ms/token × 输出差"折算到等量输出再比较。
- [事实] 按上下文分档的 decode 提速：
  - 16–64K：+39% 到 +55%；
  - 64–128K：+13% 到 +17%；
  - 16K 以下：+8% 到 +12%；
  - 128K 及以上：+0.2% 到 +1.8%（这一档 lookup 命中少）。
- [事实] 轮次统计：
  - 开臂中，lookup 轮平均 4.7–5.7 个 token（含目标自己的那个 token），verify+commit 8.9–9.4 ms；DFlash2 轮 2.3–3.2 个 token，约 6.7–7.5 ms，另加 1 ms propose。
  - 首轮建表在 150K 上下文时最多约 7 ms，每个请求只发生一次（`ab/vacc_*.txt`）。
- [事实] 第一档（采样，3 轮）：
  - xhigh：decode +5.1%，墙钟 +5.9%；
  - high：每 token −0.4%（噪声内）。开臂的 high 轨迹走长了（输出 49K 对 26K），墙钟不可比。
- [事实] 失败与检查：六个臂都是 0 失败，检查全部通过。
- [事实] 首 token 时间：中位数 55–72 ms，两臂相当（`ab/ttft.txt`）。lookup 在首 token 之后才启动。
- [事实] 按请求统计，decode 每 token 的中位数下降 12–14%。
- 运行环境：每个臂前后驱动守卫 rc=0，生产 inactive。

## 部署（`q4_deploy_p0.sh`，`deploy_p0.txt`）与冒烟（`q4_p0_smoke.sh`，`smoke/`）

- [事实] 生产文件：
  - 二进制 6b21db94…（fork 009a130，已推送）；
  - run.sh 在 `ASTRAL_Q4_BF16_TC_MIN=2` 之后加了 `export ASTRAL_Q4_LOOKUP=8`；
  - IDENTITY.json 同步更新。
  - 4fdf4bf..009a130 之间的其他开关都保持关闭。生产仍是 inactive。
- **回滚**（在 `~/qwen4-prod` 下）：`cp bin/astral.4fdf4bf0 bin/astral; cp run.sh.pre-p0-20261216 run.sh; cp IDENTITY.json.pre-p0-20261216 IDENTITY.json`
- [事实] 冒烟：用部署后的 run.sh 和二进制，在实验室 18344 端口、独立日志下启动。
  - 启动日志里有 `prompt lookup` 一行。
  - 一个复读型请求跑了 12 轮，其中 10 轮来自 lookup，接受 59/68 个草稿 token，finish stop。
- 恢复生产时照常运行 prod_check。

## GPT 12-16 Nefon 对照文档的核查

见 [nefon_review.md](nefon_review.md)。工具参数截断问题属实，但这是格式层面的歧义，真实流量中出现 0 次，建议排在 P0 之后修。其余建议不改变排期。

## 文件

- `capture_check.txt`：A 改动前后的请求字段。
- `build/`：预检与构建回执。
- `sweep_g_lmin.txt`、`sweep_width.txt`：离线扫参输出。
- `ab/`：各组 `pa_ab.py` 输出、每臂的 tasks / run / serve_diff、首 token 时间、verify 拆分。
- `deploy_p0.txt`、`smoke/`：部署与冒烟回执。
- `nefon_review.md`、`parse_call_port.txt`、`toolscan.txt`：GPT 文档核查。
- 原始请求日志留在 4090 的 `runs/q4/pa/ab*_*`，不发布。
