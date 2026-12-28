# GPU 忙时的首批改造与验收顺序

[总路线](README.md) · 2026-12-27 · 引擎基线 [ebb983a](https://github.com/lkyprogramer/inkling-4090-engine/tree/ebb983aea0a6ec027587de37315880430cdd9d32) · 台账基线 [431f13ec](https://github.com/lkyprogramer/CodexGame/tree/431f13ecc79fa54ffb05f6e9a31746beaa5de4e0)

**本机改代码，4090 的 CPU 做编译和离线验证。** 先冻结各自输入版本，把需要真机显存、数值或耗时的结论留给独占 GPU 窗口。每个候选单独对相同父版本，组合构建只查集成问题。以下为开发记录，GPU 阶段均为 NOT_RUN。

## 1　已经分开的三项工作

| 顺序与工作树分支 | 改动边界与直接收益 | CPU 能确认什么 | 当前不能确认什么 |
|---|---|---|---|
| 1 · `codex/taskbench-preflight-20261227` | [01 回执完整性](README.md#r01)。在旧比较和合并入口前增加[只读校验](../../../ledger/tools/q4/taskbench/README.md#比较前的-cpu-校验)，保留旧脚本和计分 | 按冻结序号核对每个请求。按题、档位、遍次核对运行与判分。拒绝缺行、重复、错序、错误长度、无效或相交时间窗。同版自比超界时不输出 B/A | 文件名无法证明实际二进制、模型和草稿身份。需另核实验清单，回放长度不能证明输出逐位一致 |
| 2 · `codex/q4-pool-20261227` | [04 页数与准入](README.md#r04)。`qwen4/session/state.rs` 启池时从实际槽位一次计算布局。准入不再反复构造检查点长度数组。容量不足时在释放旧状态前返回 | 两种 KV 精度、256 字节对齐、K/V 各区独立取整、跨页映射范围、末页与容量上限。区分启动的双检查点下限与准入的一份检查点 | 真机映射和回收、池外峰值、调度余量、速度。设备分配过程中失败的恢复策略未改 |
| 3 · `codex/draft-taps-20261227` | [02 有效配置](README.md#r02) → [13 原生循环](README.md#r13)。`dspark.rs`、`dflash2.rs`、`inkling.rs` 共用取层检查。保留合法配置中的特征顺序 | 四个不同的无符号整数，前三项为有效访问位置，第四项等于总访问数。空值、重复、越界、缺失与多余项均不能悄悄通过 | 合法权重加载后的四个特征面是否全部写入，验证及拒绝后续接是否与原版一致 |

**并行边界。** 三棵工作树互不改写。已有两个流式调度候选继续使用各自的 `turns.rs`。本批不会改变调度策略、默认预设、内核、权重或服务配置。两个补丁已在 4090 的隔离源码上通过对 `37de801` 的 `git apply --check`，未验证该分支组合运行。并行集成分支若移动，重新做补丁检查、编译和测试，不能沿用上一次的兼容性结论。

## 2　4090 CPU 复验

[事实] 隔离根目录为 `~/inkling-lab-v3/runs/host-first-20261227-1132/`。输入版本在 `inputs.txt`，两个引擎改动合并的补丁在 `final-changes.patch`。独立源码在 `pool/`、`draft/`，最终组合在 `final/`，任务校验副本在 `taskbench/ledger/`。构建产物和日志保留在原机，工作树有新改动时须重新同步到新目录。

| 复验项 | 已观察到的事实 | 原机证据，相对 `logs/` |
|---|---|---|
| 草稿反例 | 原版接受含空值的五项数组 `[0,null,1,2,8]`，修复后两种配置均拒绝，非升序的合法数组维持原序 | `red-128.log`、`draft-128.log`、`final-taps.log` |
| 页数测试 | 以 2 MiB 粒度及历史布局构造输入，复现 408 MiB 固定区与 104 MiB 检查点。200K 主会话与两个侧会话各前瞻 4096 行，对应 3816、4296、5496 MiB。详见[各侧长度与边界](README.md#r04) | `pool-test-2.log`、`final-source.sha256` |
| 旧回执正控 | [v523](../../../ledger/tools/q4/results/q4_p23_20261226/README.md) 四臂各 54 题、776 请求。A/A 1.0004，B/B 0.9994，B/A 0.9997。另核全量 55 题三遍，147/165，超时 1 次。这些数字仅复核历史样本 | `final-bench-replay.log`、`final-bench-real.log` |
| 负控与包校验 | 6 组测试通过，部分题集按全量输入时失败。包校验 errors 为空 | `final-bench.log`、`final-bench-subset.log`、`final-package.log` |
| 工程回归 | 组合工作区 387 项通过，2 项项目原有忽略，排除 1 项会请求 CUDA 设备的拷贝测试。调整测试位置后复核草稿用例、格式和 CI 指定 Clippy 规则 | `combo-host.log`、`final-fmt.log`、`final-clippy.log`、`final-taps.log` |

[事实] 组合版通过 `ci/check_fatbin.sh` 的 SM89 静态反汇编检查，见 `logs/final-sm89.log`。这项检查不执行设备指令。Clippy 还有非阻断告警。窗口选用 `bin/astral-base` 分别对比 `bin/astral-pool`、`bin/astral-draft`。先核对 `logs/branch-binaries.sha256` 与各自的 `logs/build-*.inputs`，缺文件或摘要不符时重建。`astral-combined-smoke` 只用于检查两项改动能否共同构建。

在 4090 独立目录以实验室环境执行。每次构建前后按 [执行合同](../../../ledger/AGENTS.md) 核对驱动指纹。指定实验室 CUDA 12.8 和目标 89，取消 NVCC 变量会让构建回退到系统 CUDA 12.3，本次在 `gemv.cu` 汇编失败。设备可见性保持关闭，CPU 阶段不运行生成的引擎。

~~~bash
source "$HOME/inkling-lab-v3/env.sh"
export CUDA_VISIBLE_DEVICES="" NVIDIA_VISIBLE_DEVICES=void
export NVCC="$LAB/toolchains/cuda-12.8/bin/nvcc" ASTRAL_CUDA_ARCHS=89
export PATH="$CUDA_HOME/bin:$PATH" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=3 RUST_TEST_THREADS=3
R="$LAB/runs/host-first-20261227-1132"
cd "$R/taskbench/ledger/tools/q4/taskbench" || exit 1
python3 -IB test_tb_preflight.py
python3 -IB tb_preflight.py replay "$HOME/taskbench/runs/replay/set_v1.jsonl" "$LAB/runs/q4/p23fix_20261226_1015/replay"
python3 -IB tb_preflight.py real v1.json "$HOME/taskbench/runs/p23fix_20261226_1015" 1 2 3
~~~

## 3　下批仍可并行的 CPU 工作

| 顺序 | 开发位置与依赖 | 最小可否决用例 | GPU 窗口只补哪一步 |
|---|---|---|---|
| 4 | 01 实验身份。复用 `crates/obs/src/lib.rs` 的 RunReceipt，绑定启动后的有效预设、二进制、模型、草稿、题面与判分器摘要 | 错草稿、旧判分器、重复使用上一臂日志必须失败。真实任务允许请求数量不同。与已有 ABBA 采集脚本共用字段 | 用真实启动值与窗口清单逐项比对 |
| 5 | 03 恢复与驻留。基于 `qwen4engine/sim/{room_tests,park_tests}.rs`，围绕 `room`、`start_plan` 和 `restore_rows` 增加边界场景。沿用第 2 项的单位与取整规则 | 旧位置大于提示长度、只差一页、迁入途中取消、检查点尚未取得、主机层已满。验证不会错误放行或重复扣页 | 把模拟事件与同序真实映射、复制、回收轨迹对齐 |
| 6 | 05–06 流式停顿分析。先消费已有调度日志，沿用队列、预填块、提交、首段发送的实际时间戳。暂不改其他工作树的调度代码 | 延迟到达的交互请求恰好跨过大预填块，恢复请求只剩短后缀。同一事件不得重复计时，证据不足归为未知 | 同窗重放两类请求，比较首段后最大停顿、后台进度与公平性 |
| 7 | 13 循环访问计划。复用第 3 项校验，以物理层、遍次、访问槽、特征面为键检查访问轨迹 | R3 的 48 次访问、R2 的 36 次访问。故意复用同一层跨遍状态或套用不匹配的草稿，应能定位到首个冲突 | 对照逐 token 生成与中断续接的首个差异 |

## 4　GPU 窗口顺序

1. **先验 Qwen4 单项。** 锁定同一基线、模型、草稿与预设。先测容量差一块时保留原会话并重试，再测 4095 → 4096 → 4097 行、裁剪、重新映射、换槽与主机恢复。按池内页、池外峰值、输出 token 和续接状态分别核对。跨页增长或回收不符即停，保留第一个差异。
2. **调度候选另排。** 查已有完整同窗回执，缺什么补什么。先测单个调度改动，避免把页数核算、草稿或其他分支改动算入调度收益。
3. **再验 Inkling 单项。** 在合法 DSpark 和 DFlash2 配置下核对原生 R3，覆盖首轮、续接、拒绝回滚与最终归一化输出。发现未写特征面或首个 token 不同先定位原因。
4. **最后决定是否推进。** 每次只运行一组 GPU 实验。按[任务级门槛](README.md#gates)补内核、HTTP、逐位对拍和对应模型的任务比较。等价路径先看同版自比，再看四臂对照。若数值或行为改变则升级测试档位。当前不启动窗口、不切换服务、不部署。
