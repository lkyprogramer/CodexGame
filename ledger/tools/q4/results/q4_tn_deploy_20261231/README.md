# 生产文件换成 `92f063c` 和修好的网关（2026-12-31）

**结论：4090 上 `~/qwen4-prod` 的引擎和抓取网关已更新，服务保持停止，没有启动过。** 用户在知道 M4c 未达标的情况下，于 12-31 确认安装。

| 文件 | 之前 | 现在 |
|---|---|---|
| `bin/astral` | `7d78640`（4282b9b7…） | `92f063c`（4a05ca7d…） |
| `gateway/capture_gw.py` | fc729cda… | 37ff302c… |
| `run.sh` | 28b0a590…，预设 `qwen4-rtx4090@3` | 不变 |

新旧引擎对预设 `@3` 的展开结果逐字节相同。

## 依据

- 工具名补全的门控 TN、TN3 通过：[q4_tool_names_20261230](../q4_tool_names_20261230/README.md)。
- Codex 客户端测试 M4c **按规则不通过**：12 轮只完成 8 轮。服务侧各项检查都达标，371 个请求没有失败：[q4_codex_client3_20261230](../q4_codex_client3_20261230/README.md)。
- 同一回执里的 M4x 只作参考：旧引擎 734 个请求失败 7 个，新引擎 874 个没有失败；完成的轮数是 21/24 和 22/24。

## 没有做的检查

- 装好后没有启动服务，所以没有做上线后的 HTTP 检查，**NOT_RUN**。恢复生产时先经 nginx 跑一遍。

## 回滚

在 `~/qwen4-prod` 下执行；如果服务在运行，之后要重启：

```bash
cp bin/astral.7d786405 bin/astral
cp gateway/capture_gw.py.pre-tn-20261230 gateway/capture_gw.py
cp IDENTITY.json.pre-tn-20261230 IDENTITY.json
```

安装输出：[install.txt](install.txt)；脚本：[deploy_tn.sh](deploy_tn.sh)。
