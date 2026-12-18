# pi 验收采集（v3.0.454，2026-12-16）

## 结论

用同一批数据给 GPT 复核文档提出的 P0（lookup 草稿）、P1（思考写满没有正文）和 P2（缓存重算）排了序。这批数据来自三轮脚本驱动的 pi 会话（r1、r2、r3），共 1,325 个请求、91 个任务。

| 排名 | 项目 | 实测 | 建议 |
|---|---|---|---|
| 1 | **P1 的根因：pi 默认是 greedy** | [事实] r1、r2 走 greedy（pi 不发采样字段，服务端在没有 temperature 时按 greedy 解码），52 个任务失败 2 个：一个在工具调用里绕圈 742 次，505.8 s 后被我停掉；另一个思考写满 32,768 也没结束，pi 报错退出。两个失败共占 r2 wall 的 62%（558.7 / 905.0 s）。r3 按发布方推荐的采样（temperature 1.0、top_p 0.95、top_k 20），39 个任务 0 失败。[推断] 失败数太少，没有统计显著性；但和模型卡"思考模式用采样"的建议一致 | 先改客户端：在 pi 的 models.json 里加 `samplingParams`。代价是单 token decode 慢 11–15%，见下文 |
| 2 | **P0：lookup 草稿（cap 7）** | 按实测轮次回放，G 8 时引擎 decode 提速：greedy 为 +6.6%，采样为 +6.5%。长读加编辑组 +9–11%，≥ 128K 只有 +3–5%。这是偏乐观的上限：每轮只计 50 µs 的 lookup 开销，不计草稿模型之后的追赶成本。折算到 wall 约 +5% | 可以做一个主机侧原型，不需要新 kernel。原型需要在同一套 pi 任务上测出第二档 wall ≥ +4% 才保留 |
| 3 | **P2：缓存重算** | 服务端计算的 token 中，96.8–96.9% 是新内容（工具读回的文件），真正重算的只有 3.1–3.2%，主要是新会话、子代理冷启动时那段约 1,906 token 的系统提示，每次约 0.2 s | 关闭。prefill 时间花在新内容上，约 1.2 万 token/s，要提速只能靠 prefill 吞吐 |
| 附 | 思考档位 | xhigh 的思考占输出 61–71%（high 为 19–33%），同一批任务 wall 是 high 的 2.1–2.3 倍。两档的检查都全部通过 | pi 继续默认用 high |

## 做了什么

- **引擎**：fork `q4-m0` 提交 e9619d0 新增 `ASTRAL_REQUEST_LOG_ROUNDS=1`。
  - 默认关闭，只用于实验室；提示属于用户内容，生产不开。
  - 打开后，`request_end` 额外记录 `prompt`（token id）、`max_tokens` 和 `round_log`。`round_log` 每轮一条，格式为 `[c0, drafts, accepted, kept, propose_us, verify_us]`，greedy 和采样两条 spec 循环都记录。
  - 关闭时不读时钟，记录内容和以前一致。
  - 预检：fmt 和 clippy 都是 0，各 crate 诊断数与 427567e 相同。qwen4engine 的 9 个单测通过，含新增的 `round_log_is_kept_only_when_recorded`。
  - 二进制 sha 788e3bda7933f8ba，见 [build/](build/build.txt)。
  - 与生产文件 4fdf4bf 之间只多了两个默认关闭的开关（MMA_STAGE、IDX_K16）和这个日志开关。
- **服务**：实验室端口 18344，用生产 run.sh 的副本，只改日志路径、日志开关、二进制和端口（见 [r2/serve_diff.txt](r2/serve_diff.txt)）。生产保持停机，驱动检查前后都是 rc=0。
- **pi**：1.10.0，用单独的 agent dir（`~/pi/agent-pa`，采样版为 `agent-pa-s`），不动生产用的配置。subagent 扩展照 Q4-23，并发为 1。
- **夹具**：CPython 3.11 标准库源码，PSF 许可，公开内容，由 [pa_fixtures.py](../../pa_fixtures.py) 生成。
- **采集脚本**：[q4_pa_run.sh](../../q4_pa_run.sh)（r1）；[q4_pa_run_v2.sh](../../q4_pa_run_v2.sh)（r2，增加重复次数、改用完整 http 包、A3 后立即检查）；[q4_pa_run_v3.sh](../../q4_pa_run_v3.sh)（r3，可指定 pi 包装脚本）。
- **任务**：
  - **第一档**（文件约 55 KB；r2、r3 中实测最长 prompt 为 18–46K），high 与 xhigh 各一遍：
    - A1：给 textwrap 加类型标注；
    - A2：新写 CLI 加测试；
    - A3：用 scout 子代理列出函数，写成 symbols.json，再用 ast 校验；
    - A4：重构 fnmatch.translate 并贴出代码。
  - **第二档**（email 包加完整 http 包，589 KB；实测最长 prompt 156,831），high：
    - B1：完整读 email；
    - B2：完整读 http；
    - B3：在这个长度下加类型标注；
    - B4：新写模块加自测；
    - B5：用子代理查找。
- **分析**：[pa_analyze.py](../../pa_analyze.py) 和 [pa_compare.py](../../pa_compare.py) 在 4090 的 CPU 上离线运行，只输出聚合数字。
  - `requests.csv` 每个请求一行，只含数字。
  - round_log 与输出逐轮比对，0 处不一致。

## 三轮

| 轮 | 解码 | 内容 | 请求 | 任务失败 | 回执 |
|---|---|---|---|---|---|
| r1 | greedy（pi 默认） | 1 遍；第二档只含 email 加 http 的 3 个文件，最长 prompt 124K | 78 | 0 | [analysis](r1/analysis.txt)、[tasks](r1/tasks.txt) |
| r2 | greedy | 3 遍；第二档为完整 http 包 | 971 | 2 | [analysis](r2/analysis.txt)、[tasks](r2/tasks.txt)、[循环](r2/loop.txt)（[pa_loopstat.py](../../pa_loopstat.py)、[pa_sess.py](../../pa_sess.py)） |
| r3 | 发布方推荐的采样 | 与 r2 相同，pi 用 `samplingParams`（[pa_pi_sampled.py](../../pa_pi_sampled.py)） | 276 | 0 | [analysis](r3/analysis.txt)、[tasks](r3/tasks.txt) |

r1 的 symbols 检查放在 A4 之后才跑，而 A4 改了 fnmatch.py 的行号，所以报了失败。用原始源码复核，两档都通过（10 个符号）。r2 起改为 A3 跑完立即检查。

## greedy 与采样（r2 对 r3，同一套任务，各 3 遍；[compare_r2_r3.txt](compare_r2_r3.txt)）

| 组 | greedy：失败 / wall（不含失败任务的 wall） | 采样：失败 / wall | decode ms/token（greedy → 采样） | 输出 token（greedy → 采样） |
|---|---|---|---|---|
| 第一档 high | 1 / 568.3 s（62.5 s） | 0 / 100.3 s | 2.38 → 2.73 | 19,479 → 30,100 |
| 第一档 xhigh | 1 / 193.5 s（140.6 s） | 0 / 209.4 s | 2.38 → 2.70 | 51,831 → 69,695 |
| 第二档 | 0 / 143.2 s | 0 / 144.7 s | 2.80 → 3.12 | 29,266 → 26,566 |

- **greedy 的两个失败**：
  - **a_high.4.r3**：模型反复执行 `grep -n _translate_class fnmatch.py; sed -n 'X,Yp'`，每次往回挪 2 行，同一组命令重复约 18 次，一次编辑都没做。
    - 742 个请求里只有 135 种不同的回答；上下文从 13K 涨到 188K，pi 中途压缩过一次。
    - 505.8 s 后被我按 PID 停掉，否则会一直跑到 1,800 s 超时。
  - **a_xhigh.1.r3**：一个请求思考了 32,768 个 token，没有输出 `</think>`，pi 报 "Response was truncated" 后以 rc=1 退出。平均 1.4 ms/token，说明内容高度重复（DFlash2 每轮接受很多）。
- **采样的代价**：
  - 单 token decode 慢 11–15%，因为 spec-sampled 每轮接受的 token 更少：第一档 2.9–3.3 个，greedy 是 3.4–4.1 个。
  - 第一档的输出也更长。
  - 如果只比较 greedy 正常结束的任务，采样的第一档 wall 更长。把失败也算进去，greedy 总 wall 是 905 s，采样是 454 s。
- **生产日志** [待验证]（[pa_prodloop.py](../../pa_prodloop.py)）：890 个请求里，662 个是 greedy，228 个是 spec-sampled。有 36 个请求的回答在前 50 个请求里已经出现过 3 次以上，但其中混有门控脚本的重复提问，无法区分哪些是循环。

## 各项明细（以 r2、r3 为主；r1 的数字相近）

- **P0**：G = 4 / 8 / 16 时，greedy 为 +5.3% / +6.6% / +4.2%，采样为 +5.5% / +6.5% / +4.5%。
  - 按上下文长度：16–64K 为 +9.4–9.5%，64–128K 为 +17–19%（这一档只占 decode 时间的 5–6%），≥ 128K 为 +2.9–4.6%。
  - 绕圈任务单独成组，不计入汇总；它的 +40% 是在加速无效的循环，不算收益。
  - 回放方法写在 pa_analyze.py 的文件头。
  - [推断] 采样下用"与实际采样输出一致"来代替接受，对单个位置是无偏的。
- **P1**：
  - 除两个失败任务外，没有思考未闭合的请求，也没有正文为空的请求。
  - 生产日志里那 16 个停在 4,096 的请求，[推断] 来自测试脚本自己设的上限；pi 的上限是 32,768。
- **P2**：
  - 按 token 计，复用率为 95.0%（r2）和 95.7%（r3）。
  - 新增 ≥ 4,096 token 的续写（读文件）占 prefill 的 68–72%，首 token 中位数 0.86–1.09 s，最长 3.6 s。
  - prefill 占引擎时间：第一档 4–10%，第二档 33%。
- **引擎时间占 wall 的 78–94%**，其余是 pi、工具、HTTP 和排队。

## 数据位置

- 本页链接的回执已归档（路径中的家目录已去掉）。
- 原始请求日志（含 prompt 的 token id，内容是公开夹具）和 pi 会话保存在 4090 上，供 P0 原型复用：
  - `runs/q4/pa/r2`（334 MB）、`runs/q4/pa/r3`（57 MB）；
  - `~/pi/work/pa_r2`、`~/pi/work/pa_r3`。
- r1 的原始数据已删除。
- 核实 GPT 复核文档的记录见 [memo_review.md](memo_review.md)（v3.0.453）。
