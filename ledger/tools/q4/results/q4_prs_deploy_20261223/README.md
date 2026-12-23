# 22 个 PR 合入后的引擎上线（v3.0.503，2026-12-23）

**结论：已上线，检查全部通过。** 生产由 fork `a6c44d5` 换成 `ef90d89`，只换二进制，环境变量、草稿和参数都没有变。停机 45 s。合并内容和门控见 [q4_prs_20261223](../q4_prs_20261223/README.md)（v3.0.502）。

## 上线前补的门

真实客户端并发 HTTP 门，用要上线的二进制：14 步 rc 全 0，答案全对，包括主会话一次派三个子代理、旁边另有两个新会话；panic 0 行，driver guard 未变。生产为此停了约 4 分钟。证据：[http_steps.txt](http_steps.txt)、[http_checks.txt](http_checks.txt)。

- [事实] pi 和 Codex 的请求都被接受，没有因为新的 `Content-Type` 规则出现 415。
- [事实] 没有竞争时，从公共前缀池恢复状态由 17–18 ms 降到 11–14 ms（#8）。
- [推断] 并发时有一次恢复用了 687 ms（v3.0.500 的门里最长 306 ms），应是在等另一个会话 1 秒的 prefill；日志没有绝对时间，只能从结束顺序判断。

## 上线

证据是 [deploy.txt](deploy.txt)，脚本是 [prs_deploy.sh](../../prs/prs_deploy.sh)，没就绪、二进制不对、环境变了或开关没生效时自动回滚。

- [事实] 运行中的二进制 sha256 `5f10f250…`，与门控用的相同；113 个 `ASTRAL_` 变量与上线前相同；`run.sh` 只多了注释。
- [事实] 经 nginx 的检查通过（无 key 401，chat 和 responses 流式、Codex 一步答案正确）；引擎端口 HTTP 检查 12/12；panic 0 行；driver guard 未变；剩余显存 1,557 MiB，与上线前基本相同。
- 对客户端的变化：POST 必须带 `Content-Type: application/json`，否则 415；不再默认返回跨域头，浏览器直连要用 `--cors-allow-origin` 打开。

fork 上 27 个 `stitch/*` 分支经用户同意已删除，只剩 `main`；未合入的 5 个仍可从 PR 页面恢复。

## 回滚

停服务后执行，再启动：

```
cp bin/astral.a6c44d51 bin/astral
cp run.sh.pre-prs-20261223 run.sh
cp IDENTITY.json.pre-prs-20261223 IDENTITY.json
```
