# 执行合同（工程代理必读）

## 范围

在 4090 上用 Astral fork（`lkyprogramer/inkling-4090-engine`）做推理引擎实验。当前主线是 Qwen4-35B-A3B 的生产服务与极限优化，方案见仓库的 `projects/qwen4/Qwen4_4090_Limit_First_Plan_20261213.md`；Inkling-2-Mini 的移植、对齐与循环研究是本包较早的阶段。任务、依赖和验收只以 [07](docs/07_tasks.md) 为准。

## 红线（违反即停止并通知用户）

1. **不动驱动。** 不运行 apt/dpkg/dkms/modprobe/rmmod、NVIDIA 驱动安装器、`nvidia-smi -pl/-pm/-r/-ac`；不以 root 运行任何安装器；CUDA 编译工具只装在非 root 用户的家目录（`~`），版本不超过驱动支持的 CUDA 13.3。
2. **每个安装/构建步骤前后跑 `tools/driver_guard.sh check`**；退出码 3（驱动指纹变化）或任何安装器输出提到 driver / kernel module / DKMS / nouveau，立即停止后续一切操作，保留现场输出，通知用户。
3. **生产停启以用户最新授权和现场状态为准**（[08](docs/08_runbooks.md) 开头）：停之前先告知用户，请求日志空闲满 120 秒才停，窗口结束后恢复并确认健康检查通过。只允许免密的 `systemctl start|stop|restart openclaw-qwen38-next.service`；禁止 kill/pkill 生产进程。`tools/lab_window.sh` 是为旧 Strata 服务写的，依赖 `/metrics`，对现在的 Qwen4 生产会拒绝进入窗口，不要使用。
4. 不 drop page cache、不改 power limit/时钟、不改 systemd unit、不动 `/data/strata-data`；不动生产目录，用户已同意的部署除外。

## 工作规则

- 所有源码、模型、构建、证据放在 `$HOME/inkling-lab-v3/`（下称 `$LAB`），不覆盖机器上已有的任何树。
- 上游一律锁定 commit / revision（[09](docs/09_sources.md)）；升级另立任务，不自动 pull。
- Astral fork 在独立仓库 `lkyprogramer/inkling-4090-engine` 的 `main` 上提交（[09](docs/09_sources.md) S30），每个 commit 一个可归因的改动；保留上游 Apache-2.0 头和 NOTICE，新增文件同样标注。
- 正确性先于速度：先有能失败的测试（selftest、对 llama.cpp 的 golden、贪心序列），再改实现。
- 一次只改一个变量；同一张 GPU 上的实验串行。
- 每个任务交付：输入版本、命令、原始输出、结论；原始输出不能只留摘要。

## 状态与证据

状态只用 `NOT_RUN / RUNNING / PASS / FAIL / BLOCKED / NO_BENEFIT / DEFERRED`。

- 程序能启动 ≠ PASS；作者/社区数字、其他 GPU 上的结果、mock 和合成数据不能写成 4090 结果。
- 阈值在看候选结果之前冻结（[05](docs/05_validation.md)）；不为过测放宽阈值、删除断言或换更简单的样本。
- 一项修正最多两轮有 profiler/数据支撑的尝试，仍失败就按停止规则结案并报告。

更新外部来源、报告数字或据此重开任务时，同一提交交付可访问的清单与回执，按[语料更新规则](research/corpus/README.md#后续更新规则)同步、复算并核对包清单。

## 需要用户介入的情况

驱动风险（红线 1–2）；需要 root；需要停服超过计划窗口；要放弃 Astral 改走其他引擎；要下载未列在 [01](docs/01_model.md) 的大文件（>30 GiB）；部署，以及提 PR、上传权重等对外发布（台账和已过门控的 fork 提交可以直接推送，见仓库根 AGENTS.md 的"提交"一节）。
