# 任务级测试（tb1）

用“解决一个任务要多久”衡量引擎改动。设计和依据见仓库 `projects/qwen4/Qwen4_4090_任务级测试体系方案_20261225.md`，首次基线见[回执](../results/q4_taskbench_20261225/README.md)。

题目和运行都在 4090 的 `~/taskbench`；脚本副本在 `~/inkling-lab-v3/scratch/taskbench/`。仓库只有脚本、题目哈希和汇总，没有公开题的原文，也没有私有 Java 题的内容。

## 什么时候跑什么

| 改动 | 必跑 | GPU 时间 |
|---|---|---|
| 输出逐位相同（调度、内存、重构） | 回放 A B B A | 约 1.6 小时 |
| 数值有小变化（内核、草稿、采样路径） | 回放 A B B A；再跑 `calib.sh … "1 2"` | 约 4.5 小时 |
| 行为会变（量化、换模型、思考档位、系统提示） | `calib.sh … "1 2 3"`，不明再加到 5 遍 | 每遍约 1.3 小时 |

生产要先停止；所有脚本只用 18355 端口，不会启动生产。

## 用法（在 `~/inkling-lab-v3` 下）

~~~bash
CAND=runs/q4/bin/候选二进制  OUT=~/taskbench/runs/本次目录  TOK=models/qwen4/radixark-qwen4-35b-a3b-nvfp4@7d83fac/tokenizer-compat/tokenizer.json

# 回放：每臂重新起服务。四段依次是名称、二进制、草稿目录（- 为生产草稿）、环境变量
bash scratch/taskbench/tb_replay.sh $OUT ~/taskbench/runs/replay/set_v1.jsonl \
  "A|$HOME/qwen4-prod/bin/astral|-|" "B|$CAND|-|" "B|$CAND|-|" "A|$HOME/qwen4-prod/bin/astral|-|"
python3 -B scratch/taskbench/tb_replay.py cmp $OUT/1.A.jsonl,$OUT/4.A.jsonl $OUT/2.B.jsonl,$OUT/3.B.jsonl ~/taskbench/runs/replay/set_v1.jsonl

# 真实任务：不写题名就跑全部；BIN= 换引擎
BIN=$CAND bash scratch/taskbench/calib.sh $OUT "1 2 3"
venv-q4/bin/python scratch/taskbench/tb_merge.py $OUT scratch/v2 $TOK $OUT/merged.jsonl
~~~

## 判定

- **回放**：看 `model time b/a` 和区间。比值 ≤ 0.99 且上界 < 1 算有收益；同版本自比应在 0.99–1.01，超出就先查环境。
- **真实任务**：与 [v1.json](v1.json) 的基线比通过数、思考 token 和每解决一题的模型时间。5 遍对 5 遍时，相同版本之间也会有约 ±7% 的模型时间差和 ±3.3 个点的通过率差，小于这个幅度不下结论。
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
| `tb_freeze.py`、`v1.json` | 冻结题集：分层、哈希、通过数、中位耗时 |
| `fetch.sh`、`tb_light.py`、`tb_long.py`、`extra.sh`、`npm_cache.py` | 建题：取公开题、转换、长读题、离线依赖 |
| `step2_gate.sh`、`steps56.sh` | 本次验证的一次性脚本，留作记录 |
