# Glimmer G0 + G1：采集网关上线，模型和 llama.cpp 就位（v3.0.481，2026-12-19）

## 结论

1. [事实] 采集网关**已上线**。所有经 18343 / 28343 的生成请求，完整的提示和回答都会记录在 4090 的 `~/capture`，不进 git。
2. [事实] G0 的门全部通过。400 KB 请求的 p95 增加 4.89 ms，离 5 ms 的门限很近；短请求只增加 0.37 ms。
3. [事实] G1 完成：两个模型文件的 sha256 与发布记录一致，llama.cpp `b4db4eb` 编译通过。

## G0 门

| 条件 | 结果 |
|---|---|
| 回答与直连一致 | chat 和 Responses、流式和非流式共 4 种都相同（去掉 id、时间戳和耗时字段后比较，temperature 0） |
| 首个内容 token 的延迟增加 p95 ≤ 5 ms | 短请求 +0.37 ms；400 KB 请求 +4.89 ms（配对差中位数 +2.94 ms）。各 80 对，ABBA 顺序 |
| 采集出错不影响请求 | 单元测试：目录建不了、超配额、运行中目录被删、请求不是 JSON，请求都正常返回。线上杀掉网关，3 秒后已恢复，引擎进程不变 |
| 还原请求 | pi 和 Codex 的 38 条请求全部逐字节还原，归成 7 个会话。另外 62 条来自测试脚本，它们的 JSON 带多余空格，只能还原内容，不能逐字节还原 |
| 11 步真实客户端 HTTP 门 | 11 步 rc 0，x3 / x4 检查通过，panic / error 0 |
| 经 nginx 的检查 | 无 key 返回 401；模型目录、chat、Responses、codex exec 正常 |

- 没有测真的磁盘满，只测了同一个暂停分支的配额触发。
- 原定抽 20 个会话，门里的真实客户端会话只有 7 个，改为检查它们的全部 38 条请求。
- 第一版延迟脚本（`cap_lat.py`）每对都先测直连，顺序有偏，结果作废；以 `lat2.py` 为准。

## 怎么用

- 给任务打标签（在仓库目录里运行 `task.py`，可复制到任何有 Python 3.9 和 git 的机器）：
  - 开始：`task.py start "任务描述"`
  - 结束：`task.py end accept|edited|rejected --test "mvn -q test"`
  - 7 天后：`task.py survive`，统计当时新增的行还有多少在 HEAD 里
  - 从别的机器用时设 `CAPTURE_URL=http://<服务地址>:28343` 和 `CAPTURE_KEY`
- 看状态：`curl -s http://127.0.0.1:18343/v1/capture/status`
- 看统计（不含内容）：`python3 ~/qwen4-prod/gateway/capture_gw.py stat`
- 配额 30 GB；剩余磁盘低于 40 GB 时停止采集，请求照常。

## 部署与回滚

- 服务启动脚本改为先起网关（18343），引擎改到 18345。`run.sh` 没有改，已有的实验脚本不受影响。网关异常退出 1 秒后自动重启，引擎退出时它一起退出。
- 回滚：把 `~/strata-0.2.3/run-iq3_xxs.sh.pre-gateway-20261219` 复制回原名，重启服务。
- 生产停机：HTTP 门 4 分 20 秒，切换 49 秒。driver guard 未变。

## G1

| 文件 | 字节 | sha256 |
|---|---:|---|
| `Muse-Glimmer-1.5-30B-UD-Q4_K_XL.gguf` | 15,686,273,120 | `638bff03d01a73b9a6efb869f8044e629f42664e947d1fc41956cdc192d584fa` |
| `dflash-Muse-Glimmer-1.5-30B-Q4_K_M.gguf` | 1,883,987,232 | `06617fd223cfaaa9ced6eb06d926a63e28b91f3ddfe9601de39933203f0e4be9` |

- llama.cpp 用固定提交的源码包、现有 CUDA 12.8 工具链编译，只编 sm_89。没有装系统包，没有动驱动。
- 对比题目用的 JDK 21.0.13.1 和 Maven 3.10.3 装在用户目录，校验和与发布方一致。

## 文件

- `gate_http.txt`：HTTP 门和采集统计；`deploy.txt`：上线记录、延迟、一致性和经 nginx 的检查；`build.txt`：编译结果
- 代码在 `ledger/tools/capture/`：`capture_gw.py`、`task.py`、`start.sh`、`test_capture_gw.py`（9 项）、`cap_gate.sh`、`cap_wrap.sh`、`cap_deploy.sh`、`lat2.py`、`glimmer_llama_build.sh`
