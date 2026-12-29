# 任务级测试（当前题集 v2）

用“解决一个任务要多久”衡量引擎改动。设计和依据见仓库 `projects/qwen4/Qwen4_4090_任务级测试体系方案_20261225.md`，首次基线见[回执](../results/q4_taskbench_20261225/README.md)。2026-12-28 起用 v2（[v2.json](v2.json)，[回执](../results/q4_taskbench_v2_20261228/README.md)）：55 题，其中 12 题是新题，其余的评分器都经过审查和修正。v1 只作历史，两者的通过数不能直接比。

题目和运行都在 4090 的 `~/taskbench`；脚本副本在 `~/inkling-lab-v3/scratch/taskbench/`。仓库只有脚本、题目哈希和汇总，没有公开题的原文，也没有私有 Java 题的内容。

## 什么时候跑什么

| 改动 | 必跑 | GPU 时间 |
|---|---|---|
| 输出逐位相同（调度、内存、重构） | 回放 A B B A | 约 1.6 小时 |
| 数值有小变化（内核、草稿、采样路径） | 回放 A B B A；再跑 `v2_live.sh … "1 2"` | 约 4.5 小时 |
| 行为会变（量化、换模型、思考档位、系统提示） | `v2_live.sh … "1 2 3"`，不明再加到 5 遍 | 每遍约 1.3 小时 |

生产要先停止；所有脚本只用 18355 端口，不会启动生产。

## 用法（在 `~/inkling-lab-v3` 下）

已有回执可直接用下方的 [CPU 校验](#比较前的-cpu-校验)，不启动服务。下列完整运行示例涉及 GPU 专用窗口，旧版 `calib.sh` 含停服逻辑，执行前需按当次授权和运维流程核实。命令假设实验目录中已放入同版脚本。

~~~bash
CAND=runs/q4/bin/候选二进制  OUT=~/taskbench/runs/本次目录  TOK=models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac/tokenizer-compat/tokenizer.json

# 回放：每臂重新起服务。四段依次是名称、二进制、草稿目录（- 为生产草稿）、环境变量
bash scratch/taskbench/tb_replay.sh $OUT ~/taskbench/runs/replay/set_v1.jsonl \
  "A|$HOME/qwen4-prod/bin/astral|-|" "B|$CAND|-|" "B|$CAND|-|" "A|$HOME/qwen4-prod/bin/astral|-|"
python3 -IB scratch/taskbench/tb_preflight.py replay ~/taskbench/runs/replay/set_v1.jsonl "$OUT" || exit 1
python3 -B scratch/taskbench/tb_replay.py cmp $OUT/1.A.jsonl,$OUT/4.A.jsonl $OUT/2.B.jsonl,$OUT/3.B.jsonl ~/taskbench/runs/replay/set_v1.jsonl

# 真实任务 v2：不写题名就跑 v2.json 的全部；生产须已停止，LEASE= 写当前占用文件的内容
BIN=$CAND LEASE=$(cat runs/q4/.gpu-maintenance/owner) bash scratch/taskbench/v2_live.sh $OUT "1 2 3"
python3 -IB scratch/taskbench/tb_preflight.py real scratch/taskbench/v2.json "$OUT" 1 2 3 || exit 1
venv-q4/bin/python scratch/taskbench/tb_merge.py $OUT scratch/v2 $TOK $OUT/merged.jsonl
~~~

### 比较前的 CPU 校验

在 4090 上使用已冻结的原始回放集和各自独立的输出目录。以下命令在存放脚本的目录里执行，`SET`、`REPLAY` 和 `REAL` 分别指向冻结集文件、四臂回放目录和单个版本的全量实测目录。

~~~bash
python3 -IB test_tb_preflight.py
python3 -IB tb_preflight.py replay "$SET" "$REPLAY"
python3 -IB tb_preflight.py real v1.json "$REAL" 1 2 3
~~~

校验器只读文件，输出一行 JSON。PASS 退出 0，输入无效时 FAIL，有需复核的样本时 BLOCKED，后两者均退出 1。

- `replay` 先检查冻结集全局编号、题内编号、同题工具耗时，再按 1.A、2.B、3.B、4.A 检查四个独立文件。逐条对齐序号、任务和输出长度，要求 HTTP 200 和有效耗时。各臂按题累加模型秒数，后一次总秒数除以前一次得到 A/A、B/B。两者均在 [0.99, 1.01] 时才返回 B/A，沿用原比较脚本的分题均值求和比。
- `cache_missing` 按四臂顺序统计缓存缺测数，`cache_changed_vs_first` 统计与首臂双方有值且 token 数不同的请求数。缓存仅供排查。校验依赖指定冻结集和文件顺序，无法从回执反推请求正文或二进制身份。
- `real` 按 v1 全部题目和指定遍次检查 qwen/high 的 runs 与 grades 各有一条对应记录。按目录中实际的遍次传参，单遍目录只传该遍编号。合并器靠包含端点的时间窗归属网关请求，串行任务的时间窗必须有效且不相交。超时但判题通过会返回 BLOCKED 并单列数量，保留原始判题结果待复核。
- 预检通过只说明所给文件满足这些条件。模型、二进制、题面和判分器身份仍需核对实验清单，逐位一致另验输出 token 和续接状态。

## 判定

- **回放**：看 `model time b/a` 和区间。比值 ≤ 0.99 且上界 < 1 算有收益；同版本自比应在 0.99–1.01，超出就先查环境。
- **真实任务**：与 [v2.json](v2.json) 的基线比通过数、思考 token 和每解决一题的模型时间。5 遍对 5 遍时，相同版本之间也会有约 ±7% 的模型时间差和 ±3.3 个点的通过率差，小于这个幅度不下结论。
- 两道剔除的题在 4090 的 `~/taskbench/dropped`，默认不会跑到。

## 新题的审题流程

依据 Terminal-Bench、SWE-bench Verified 和 ABC 清单，首次执行见[回执](../results/q4_taskbench_audit_20261226/README.md)，外部审查见[回执](../results/q4_taskbench_extreview_20261227/README.md)。全部通过才能进题集：

1. 起始状态失败，参考解连续 3 遍通过（`tb_run.py validate`）。
2. 错误解法：每条规则至少改错一处，加上作弊写法，判分要全部拦住；没拦住的，除非确认等价，否则补用例。题面列举的键、单位、格式逐项 × 逐写法检查，不只抽样。
3. 双向核对：判分检查的都写在题面里，题面写的都有检查。
4. 参考解用独立实现随机比对，输入由比对的一方按题面自己定，不沿用出题方的生成器。参考解在某个合法输入上出错时，要么修，要么在题面里排除。
5. 另一个模型只看题面盲做；没通过的逐条判断是题面、判分还是解答的问题。
6. 判分重复 5 遍没有波动。
7. 请一个没参与出题的代理做外部审查，做完自己的检查之后才能看出题方的材料。它报告的问题逐条复现后再改。
8. 改过题面或判分后，从第 1 步重跑（外部审查可以只重判它留下的变体），并更新哈希。

## 文件

| 文件 | 作用 |
|---|---|
| `tb_replay.sh`、`tb_replay.py` | 固定轨迹回放：建集、运行、比较 |
| `calib.sh`、`tb_block.sh`、`tb_run.py` | 真实任务：起服务、跑一轮、单题运行、验证、重判 |
| `tb_merge.py` | 把运行器、pi 会话和网关记录合并成每次尝试一行 |
| `tb_preflight.py`、`test_tb_preflight.py` | 离线核对回放和实测回执，附合成负控 |
| `real_cmp.py` | 候选的真实任务对冻结的逐次记录：通过率差、每题模型时间，区间按题重抽 |
| `v2_live.sh`、`v2_block.sh` | v2 真实任务：起实验服务、跑一轮。题目在 `~/taskbench/v2` 和 `~/taskbench/v2g3`（编码题，自带评分器 `g3v2.py`） |
| `tb_freeze.py`、`v1.json`、`v2.json` | 冻结题集：分层、哈希、通过数、中位耗时。v2 用 `TASK_DIRS=v2,v2g3` |
| `fetch.sh`、`tb_light.py`、`tb_long.py`、`extra.sh`、`npm_cache.py` | 建题：取公开题、转换、长读题、离线依赖 |
| `step2_gate.sh`、`steps56.sh` | 本次验证的一次性脚本，留作记录 |
