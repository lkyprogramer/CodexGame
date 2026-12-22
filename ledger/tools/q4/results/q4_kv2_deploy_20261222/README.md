# 多会话轮流 decode 上线（v3.0.498，2026-12-22）

**结论：已上线，检查全部通过。** 生产换成 fork `2a2e331`（main，已推送），并加 `ASTRAL_Q4_SESSIONS=4`。停机 46 s。门控结果见 [q4_kv2_20261222](../q4_kv2_20261222/README.md)（v3.0.497），用户看过结果后同意推送和部署。

证据是 [deploy.txt](deploy.txt)，脚本是 [kv2_deploy.sh](../../kv2/kv2_deploy.sh)。

- [事实] 停机前请求日志已空闲 18,675 s。10:43:27 停止，10:44:13 就绪（4090 本地时间）。
- [事实] 运行中的二进制 sha256 为 `7592dd01…`，与门控用的是同一个。环境变量只多了 `ASTRAL_Q4_SESSIONS=4`。
- [事实] 经 nginx 的检查通过（无 key 401，chat 和 responses 流式、Codex 一步答案正确）；引擎端口 HTTP 检查 12/12；panic 0 行；driver guard 未变；空闲剩余显存 1,561 MiB，与上线前相同。
- [待验证] 真实使用中的并发表现，等积累请求日志后再看。

## 回滚

只想回到一次跑一个会话：删掉 `run.sh` 里的 `export ASTRAL_Q4_SESSIONS=4`，重启。完整回滚：停服务后执行，再启动：

```
cp bin/astral.4457dbb7 bin/astral
cp run.sh.pre-kv2-20261222 run.sh
cp IDENTITY.json.pre-kv2-20261222 IDENTITY.json
```
