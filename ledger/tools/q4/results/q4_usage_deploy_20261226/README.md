# 部署 fork 52f00d6（2026-12-26）

**结论：生产已恢复，并换成 fork `52f00d6`（聊天接口返回思考 token 数），上线检查全部通过，没有回滚。** 用户同意后执行；门控见 [q4_usage52_20261225](../q4_usage52_20261225/README.md)。

- [事实] 上线前生产已处于停止状态；00:59:49 开始，01:00:40 UTC 就绪。
- [事实] 只换了二进制（sha256 `eca7f6b8…`）。启动脚本、草稿和预设 `qwen4-rtx4090@1` 不变，两个二进制打印的预设相同。
- [事实] 经 nginx 的聊天、Responses 和真实 Codex 客户端正常；HTTP 检查 12 项、`Host` 与缓存隔离检查全部通过；驱动指纹不变；没有 panic。
- [事实] 新字段在线可用：开思考时流式和非流式都返回 `reasoning_tokens` 12（总输出 16），关思考时为 0。

原始输出见 [deploy.txt](deploy.txt)。脚本：[usage_deploy.sh](usage_deploy.sh)、[usage_check.py](usage_check.py)。

## 回滚

停止服务，把 `bin/astral.535540a4` 换回 `bin/astral`，把 `IDENTITY.json.pre-usage-20261226` 换回 `IDENTITY.json`，再启动。
