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

校准回执保留实际工具读写、各公开测试退出码及隐藏测试回执。CPU 夹具的 request ID 仅供关联顺序。四组操控分别为已知正确解、空解、修复了 False 但忽略未知键的可信错解、导入失败。另检查修改公开测试文件会被拒绝。8 题输入已核对。8 个独立判题均通过已知正确解并拒绝空解。AT002 另在本机非嵌套 Seatbelt 里，用真实 Pi 和回环假模型执行读、改、公开测试和独立判题。两臂各 4 次 SSE，均正常终止，首请求原始字节相同。其余 7 个判题的已知正确解和空解也在独立 Seatbelt 中复验。真实模型和 GPU 未运行。

## 真实 Pi 启动

控制机运行已安装的 Pi 1.6.0、Node v22.19.0 和 Python 3.11+ 标准库。QCB 源包保留在控制器侧。推荐在控制机装载 Pi，通过 SSH 把单个 29 实验服务的回环端口转发到控制机回环端口。这样可独立限制文件工具访问，并继续以 29 的实验服务作为唯一模型。每臂使用自己的服务和事件目录，逐臂执行。两臂的 `--output` 使用同一父目录下的两个新目录，便于 Pi 复用同一个物理工作区。

启动服务时将 `ASTRAL_REQUEST_LOG` 指向该臂新建的日志文件。先在服务端核对实际监听 PID、可执行文件 SHA-256 与模型身份，再提供相应的 T59 live 归档。本驱动复算外层退出 0、历史矩阵 12 格和补测 2 格，并要求提供的服务 SHA 等于该归档候选 SHA。随后通过转发端点核对模型 ID 与上下文容量。归档中的 d735c91 是负控，历史 cbfeb12 结果缺完整 live 补测，两者的原有回执不提供 T60 准入。比较相同引擎的两个模式可共用该引擎的通过回执，两项不同的引擎须各自持有合格候选回执。只有一项合格时按单臂报告，不计算跨版本增益。

从冻结的 Lab checkout 运行一臂。

```bash
python3 -IB tools/t60/run_pi.py \
  --pi /Users/luo/.nvm/versions/node/v22.19.0/bin/pi \
  --node /Users/luo/.nvm/versions/node/v22.19.0/bin/node \
  --qcb-root "$qcb_root" --output "$new_arm_dir" --arm cand \
  --url "http://127.0.0.1:$forwarded_port/v1" --engine-listen-port "$engine_port" \
  --model "$served_model_id" --context "$served_context" \
  --t59-run "$accepted_t59_dir" --server-sha256 "$observed_server_sha256"
```

默认使用非嵌套 macOS Seatbelt 环境。已有等效隔离时可传 `--isolation-launcher`。该可执行文件接收含 `read`、`write`、`metadata` 和 `loopback_port` 的一个 JSON 参数，后接命令及参数。它须保持工作目录和精简环境、开放指定本次工作区及运行时、隐藏宿主和其他任务，且只开放指定回环端口。`metadata` 是 Pi 继承的日志文件所需的逐项元数据权限。保留内容读取和重新打开写入的隔离。判题的端口为 null，判题环境不访问模型。启动前用两个本地监听器验证允许端口可达、另一端口不可达，并检查试验区可写，控制器标记文件不可读，控制器区不可写。之后用已知正确解验证独立判题环境。受控 Codex 进程中实测嵌套 `sandbox-exec` 被系统拒绝。现场应使用非嵌套启动或已有的等效隔离。

驱动为 Pi 配置私有应用目录、临时目录和精简环境。隐藏测试、参考解和真实凭据保留在工具进程可见范围之外。每臂按清单顺序运行 8 题，固定日期、temperature=0、reasoning_effort=none、单次回复最多 1024 token。每题只尝试一次，默认禁用 Pi 自动重试。每次最多用 60 秒运行 Pi、30 秒独立判题，模型装载和取消清理另计。遇到超时或未闭合 SSE 时，停止后续题并保留分母，等待调度者确认服务已释放。

每题归档原始 Pi JSONL、实际 HTTP 请求与 SSE 响应、有效参数、请求 ID、usage、工具事件、提交及判题。临时 `paired-workspace` 仅在本臂运行期间持有，每题先封存提交再清理初态。Pi 会把工作区绝对路径写入请求。对同模型配置的两个对照臂，比较每题 `http-001.request.json` 原始字节和 `first_request_sha256`。

通过本地检查的真实运行仅记 `capture_status=PASS`，这时 `autonomous_complete` 为空。控制器还须绑定实际服务 PID 与二进制 SHA，使用每题 `http.jsonl.request_id` 与该臂引擎 `ASTRAL_REQUEST_LOG` 的 `(boot, request_id)` 逐项配对，再确定资格、自主完成与 KVX-00。控制端与 GPU 端各自保留时间基准。

```bash
T60_TEST_PI=/Users/luo/.nvm/versions/node/v22.19.0/bin/pi \
T60_TEST_NODE=/Users/luo/.nvm/versions/node/v22.19.0/bin/node \
T60_QCB_ROOT="$qcb_root" T60_TEST_ISOLATED=1 \
python3 -B -m unittest discover -s tests -p 'test_t60*.py'
```

## R01 实测与离线复判

R01 的两臂使用同一受测二进制，`base` 表示 plain，`cand` 表示默认 DSpark k=6。原始采集程序的退出码为 1，代表有任务未通过。判定器能在保留这个失败分母的情况下逐请求核对实际服务。[分题结果](results/r01_20261201.md) · [台账与暂停项目](../../docs/07_tasks.md#r01-handoff)

将 29 的 `gpu-01/pi-controller-R01.tar.gz` 解包到 `$CONTROL`，将 29 的 `gpu-01/pi-R01` 服务归档放在 `$ENGINE`。从 Lab 包根目录使用已有归档即可复算，`$OUT` 为本次新建目录。

```bash
for arm in base cand; do
  python3 -IB tools/t60/check_arm_engine.py "$CONTROL/pi-R01/$arm" "$ENGINE/$arm" > "$OUT/$arm.joined.json"
  python3 -IB tools/t60/kvx00.py measure --arm-dir "$CONTROL/pi-R01/$arm" --engine-dir "$ENGINE/$arm" \
    --tokens "$CONTROL/pi-R01/$arm.tokens.json" --output "$OUT/$arm.kvx.json"
done
```

新实验在所属服务退出前，用 `kvx00.py collect --url "$URL" --arm-dir "$ARM_DIR" --output "$TOKEN_FILE"` 保留其实际 prompt IDs。R01 的清单在 `c7b660b8`；当前清单新增了初始工作区时间。用当前清单对 R02 单独编号，避免混用两次实验的输入身份。
