# fork 合并到 main 与分支清理（v3.0.466，2026-12-18）

用户确认按建议执行：q4-m0 合并回 main，冗余分支全部删除（含 q4-m0），有独有提交的分支先留归档标签。

## 合并

- PR #4（q4-m0 → main），以 merge commit 合并，没有改写历史。合并后 main = `cb90d319`，两个父提交是 `2231cb1`（K22-A3）和 `cc8ebbd`（q4-m0 / 当前生产）。
- 合并前 main 比 q4-m0 多 1 个提交 K22-A3：Inkling KV8 int8 预填注意力，只改 `inkling.cu`、`inkling.rs`，q4-m0 从没改过这两个文件。
- [事实] `git merge-tree` 预演无冲突，合并后的树等于 q4-m0 加上这两个文件。
- [事实] PR 上的 host CI（fmt、cargo test、Python 测试）通过。
- [事实] 4090 上的 GPU 检查通过（`build.txt`）：
  - `q4_precheck.sh`：fmt 0、clippy 0，nvcc 编译了全部 kernel，各 crate 的警告数与 cc8ebbd 完全相同；
  - release 构建 build=0。
- [推断] Qwen4 行为与 cc8ebbd 相同：Qwen4 代码不引用 Inkling kernel，K22-A3 也没改函数签名。生产仍是 cc8ebbd 的二进制，不需要重新部署。

## 分支清理

完整清单见 `branches.tsv`（分支名、删除前的完整 SHA、类别、保留位置）。

| 类别 | 数量 | 保留位置 |
|---|---|---|
| 提交已全部在 main 里（含 q4-m0、k22a3-attn，以及 4 个与上游同名同 SHA 的分支） | 24 | main |
| squash 合并的 PR 分支（#2、#3），删除时的头提交就是 PR 合并时的头提交 | 2 | `refs/pull/<n>/head` |
| 有其他地方都没有的提交（20 个 K22 实验、lpw-sidecar、r17-pp、t52/t54/t55/t58、q4-m0-a3、feature/continuous-batching、fix/sync-legacy-stream-before-return） | 31 | `archive/<分支名>` 标签 |

- [事实] 57 个分支已删除，远端只剩 main。31 个标签逐个核对过，SHA 与删除前的分支头一致。
- 台账里引用的实验提交（如 lpw-sidecar 的 1568a9c、K22 各候选）都可以通过标签或 SHA 找到。
- **恢复分支**：
  - 有标签的：`git push origin archive/<名>:refs/heads/<名>`；
  - 其余：按 `branches.tsv` 里的 SHA 推回 `refs/heads/<名>`。
- [待确认] `fix/sync-legacy-stream-before-return` 是上游 2.6 加一个 GPU 同步修复（7830280e，`gpu/src/lib.rs`、`vmm.rs`）。按提交说明在 main 里没找到这个修复，要不要合入另议。

## 之后的工作方式

- fork 只有 main 一条线，以后的提交、推送和 PR 都指向 main。
- 4090 的 `q4_precheck.sh`、`q4_hp_iter.sh` 改为把 bundle 里的分支拉到 `refs/remotes/bundle/*`，再按 commit 检出，不再依赖 `q4-m0` 这个名字。4090 上 `src/astral` 自己的 main（Inkling 实验线）不受影响。
- 历史脚本里的 `+q4-m0:refs/heads/q4-m0` 是当时运行的记录，保持原样。
