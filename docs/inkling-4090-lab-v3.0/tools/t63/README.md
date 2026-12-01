# T63-A：冻结用例清单、回执与离线复核（零 GPU）

标准库 CLI。一个配方给出用例（输入、预期、负控），`plan` 冻结清单和工具 blob 的哈希，`run` 逐例执行并写出 [05 §7](../../docs/05_validation.md) 的回执，`verify` 离线复核，`replay` 在新目录重跑并比对结果。目录一律新建，不覆盖。

```bash
python3 -B tools/t63/lab.py plan t62 "$PLAN"      # 407 例：基础 237 个不同输入，另有 6 + 72 + 9 + 1 个负控
python3 -B tools/t63/lab.py run "$PLAN" "$RUN"
python3 -B tools/t63/lab.py verify "$PLAN" "$RUN"
python3 -B tools/t63/lab.py replay "$PLAN" "$RUN" "$NEW"
```

`verify` 拒绝：缺用例、重复用例（漏一种再复制另一种也会被两条规则同时抓到）、意外用例、没有负控、负控没有失败、用例失败或执行出错、任一文件哈希不符、输入哈希不符、工具 blob 变化、`metrics.json` 与逐行结果不一致。

配方 `t62`：`tools/t62/oracle.py` 的读窗规则，基础矩阵只按不同输入计 237 例（历史脚本打印 269 次执行，是重复）。配方 `t53`：`tools/t53/results` 里逐行归档的结果（矩阵 96、KV8 18、fill 6、prefill 18、rows 6，共 144 行），按行解析并复算 decode 中位与散布；4 个人为改坏的行作负控。T53 的墙钟、prefill 与显存只登记，不重算。

回执是完整性凭据，不防有意篡改：重建 `evidence.sha256` 的人可以伪造 `positions.jsonl`，所以采信前先 `replay`。`tools/t63/results/` 保留两份本机产出的回执。
