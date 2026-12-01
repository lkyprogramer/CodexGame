# T60 tiny 任务输入与 AT002 CPU 校准

[tiny.json](tiny.json) 冻结 8 道既有 QCB 1.0.0 Python 标准库题，覆盖单文件、缺陷修复、仓库工程和多轮工具。使用 QCB 的原题面、初始工作区和隐藏测试。T60 独立运行需要在工具目录之外提供清单指定的 QCB 源包。提交和工作区快照的 SHA-256 覆盖相对文件路径、普通文件内容和可执行位。来源为 Phase 0 的 QCB 复用条款及 [T60 / T63 台账](../../docs/07_tasks.md#t63-foundation)。

AT002 检查 CLI 配置优先级，要求显式的 False、0、空字符串胜过低优先级配置。它的公开测试只检查 False，适合用来检验独立判题能否拒绝通过了公开测试的错误交付。CPU 夹具使用既有 QCB 文件工具，依次读代码、运行公开测试、写入补丁、再运行公开测试。判题器只把提交的 `app/config.py` 重放到新的初始工作区，并独立运行原版 3 个隐藏测试，要求实际退出码为 0 和三个用例全部通过。程序 `verify-at002` 返回 0 表示产物通过、1 表示隐藏测试或完整性判据失败、2 表示输入或可见文件改动越界。

从 Lab 包根目录运行。

```bash
qcb_root="$(cd ../qwen38-coding-benchmark-4090-v1.0.0 && pwd)"
python3 -IB tools/t60/tiny.py --qcb-root "$qcb_root" check

scratch="$(mktemp -d)"
python3 -IB tools/t60/tiny.py --qcb-root "$qcb_root" materialize AT002 "$scratch/workspace"
# 工具工作结束并封存后，在独立验证环境内执行。
python3 -IB tools/t60/tiny.py --qcb-root "$qcb_root" verify-at002 "$scratch/workspace"

T60_QCB_ROOT="$qcb_root" T60_SHOW_CPU_TRACE=1 python3 -B tests/test_t60_tiny.py
```

校准回执保留实际工具读写、各公开测试退出码及隐藏测试回执。CPU 夹具的 request ID 仅供关联顺序。四组操控分别为已知正确解、空解、修复了 False 但忽略未知键的可信错解、导入失败。另检查修改公开测试文件会被拒绝。8 题输入已核对。真实 Pi、引擎事件和其余七题的提交判定未运行。

## Pi 接入合同

锁定同版本的 Pi 1.6.0 和任务工具集合。控制机核对过 `--version`，并在空配置目录核对了清单中的参数。为每次尝试复制工作区，非特权工具进程只能看到本次工作区。隐藏测试、参考解、其它试验、用户配置和宿主目录留在工具环境之外。Pi 配置目录隔离与操作系统文件访问隔离分别落实。固定实际送达引擎的 system prompt 日期行、采样配置与输出预算，两臂使用同样的工具、题序和初态。工具超时与模型超时共享原来的 60 秒尝试预算，独立复验最多 30 秒。每题每臂一次，完整双臂上限 24 分钟，装载和取消清理另计。

捕获真实 Pi JSON 事件、Astral 请求 ID、工具结果、工具副作用、最终提交及进程退出码。控制端在独立环境按冻结原件重验提交和受保护文件。`verify-at002` 的通过只表示 AT002 产物正确。自主完成、协议、预算、KVX-00 和逐轮引擎耗时由真实 T60 运行另行归档。
