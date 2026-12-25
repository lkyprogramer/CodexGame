# 部署 fork 535540a（2026-12-25）

**结论：生产已换成 fork `535540a`（安全扫描收尾版），中断 51 秒，上线检查全部通过，没有回滚。** 用户同意后执行；门控见 [q4_sec_20261225](../q4_sec_20261225/README.md)。

- [事实] 06:26:03 停止，06:26:54 UTC 就绪；停前请求日志已空闲 11,683 秒。
- [事实] 只换了二进制（sha256 `b83c1eb0…`）。启动脚本、草稿和预设 `qwen4-rtx4090@1` 不变，两个二进制打印的预设相同。
- [事实] 请求日志权限从 0644 改为 0600。
- [事实] 经 nginx 的聊天、Responses 和真实 Codex 客户端正常；HTTP 检查 12 项通过；驱动指纹不变；没有 panic。
- [事实] 补上 v3.0.513 未在实机单独测的两项：陌生域名的 `Host` 返回 403；11,094 个 token 的提示，同一 `cache_salt` 复用 8,192，换一个或不带都是 0。

原始输出见 [deploy.txt](deploy.txt)。脚本：[sec_deploy.sh](sec_deploy.sh)、[sec_check.py](sec_check.py)。

## 回滚

停止服务，把 `bin/astral.c0ab882d` 换回 `bin/astral`，把 `IDENTITY.json.pre-sec-20261225` 换回 `IDENTITY.json`，再启动。日志权限不用改回。
