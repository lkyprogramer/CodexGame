# T63-A：冻结用例清单、回执与离线复核（零 GPU）

标准库 CLI。一个配方给出用例（输入、预期、负控），`plan` 冻结清单和工具 blob 的哈希，`run` 逐例执行并写出 [05 §7](../../docs/05_validation.md) 的回执，`verify` 离线复核，`replay` 在新目录重跑并比对结果。目录一律新建，不覆盖。

```bash
python3 -B tools/t63/lab.py plan t62 "$PLAN"      # 407 例：基础 237 个不同输入，另有 6 + 72 + 9 + 1 个负控
python3 -B tools/t63/lab.py run "$PLAN" "$RUN"
python3 -B tools/t63/lab.py verify "$PLAN" "$RUN"
python3 -B tools/t63/lab.py replay "$PLAN" "$RUN" "$NEW"
```

`verify` 拒绝：缺用例、重复用例（漏一种再复制另一种也会被两条规则同时抓到）、意外用例、没有负控、负控没有失败、用例失败或执行出错、任一文件哈希不符、输入哈希不符、工具 blob 变化、`metrics.json` 与逐行结果不一致。计划本身不可信：`verify` 与 `run` 都用配方重新推导用例表并比对，删一例或重复一例的计划直接拒绝（v3.0.59 起；v3.0.58 只核对 `plan_id`，删例会漏）。

配方 `t62`：`tools/t62/oracle.py` 的读窗规则，基础矩阵只按不同输入计 237 例（历史脚本打印 269 次执行，是重复）。配方 `t53`：`tools/t53/results` 里逐行归档的结果（矩阵 96、KV8 18、fill 6、prefill 18、rows 6，加 `pf.txt` 39、`t21.txt` 6、`fill_t21.txt` 6，以及 3 条按长度的 `pf.txt` 一致性用例，共 198 例），按行解析并复算 decode 中位与散布；10 个人为改坏的行 / 块作负控。`pf.txt` 的 3 个长度 ×（3 次无探针 + 1 次 nsys）= 12 次预填，分块用例核对“每 2,048 token 一张图”、建图分项之和与占比；它的 GPU 行是 `nan`（nsys 没有 kernel 表），照登记为未测。`t21.txt` 与 `fill_t21.txt` 归档行没有数值，只核 rc 与 guard。未登记：`gaps_*`、`kern_*`、`trace_summary`、`empty`、`identity`。T53 的墙钟、prefill 与显存只登记，不重算。

回执是完整性凭据，不防有意篡改：重建 `evidence.sha256` 的人可以伪造 `positions.jsonl`，所以采信前先 `replay`。`tools/t63/results/` 保留两份本机产出的回执。
