# 合批、抽样草稿与微调草稿上线（v3.0.500，2026-12-23）

**结论：已上线，检查全部通过。** 生产换成 fork `a6c44d5`（main，已推送），打开 KV-3 的开关，草稿换成微调后的权重。停机 46 s。门控结果见 [q4_kv3_20261222](../q4_kv3_20261222/README.md) 和 [q4_draftft_20261222](../q4_draftft_20261222/README.md)（v3.0.499），用户看过后同意推送、补测和部署。

## 上线前补的门

真实客户端并发 HTTP 门，用的是最终二进制和要上线的那份草稿文件：14 步 rc 全 0，答案全对，包括主会话一次派三个子代理、旁边另有两个新会话；panic 0 行，driver guard 未变。证据：[http_steps.txt](http_steps.txt)、[http_checks.txt](http_checks.txt)，脚本 [kv3_http.sh](../../kv3/kv3_http.sh)。

- [事实] Codex 各步比 v3.0.497 的门多约 10 s。引擎没有变慢：x1_3 的请求用了 120 ms，Codex 写完答案 10 s 后才退出；上线前在旧版本生产上跑同样的 Codex 检查，也是 12 s。[推断] 是客户端退出时在等，原因没有查。
- [事实] 服务进程的 RSS 峰值 11.0 → 29.7 GiB，因为嵌入表改成内存映射后，页缓存算进了 RSS；同期 MemAvailable 最低 47.4 GiB，上次是 45.6 GiB。

## 上线

证据是 [deploy.txt](deploy.txt)，脚本是 [kv3_deploy.sh](../../kv3/kv3_deploy.sh)，没就绪、草稿不对或开关没生效时自动回滚。

- [事实] 运行中的二进制 sha256 `688e54da…`，草稿 sha256 `0bcffd1d…`，都与门控用的相同。
- [事实] 环境变量只多了七个：`ASTRAL_Q4_LAZY=1`、`ASTRAL_Q4_MERGE=8`、`ASTRAL_Q4_LAZY_DRAFT=1`、`ASTRAL_Q4_CAND_AHEAD=1`、`ASTRAL_Q4_ROW_MAP=1`、`ASTRAL_Q4_DRAFT_TEMP=0.7`、`ASTRAL_Q4_SPEC_SAMPLE_LEAD=0`。
- [事实] 经 nginx 的检查通过（无 key 401，chat 和 responses 流式、Codex 一步答案正确）；引擎端口 HTTP 检查 12/12；panic 0 行；driver guard 未变；剩余显存 1,559 MiB，与上线前基本相同。
- 草稿权重在 `~/qwen4-prod/draft/dflash2-ft-0bcffd1d`，由私人流量训练而来，不发布。
- [待验证] 真实使用中的速度和并发表现，等积累请求日志后再看。

## 回滚

停服务后执行，再启动；`run.sh` 里写着草稿目录，所以旧草稿会一起换回来：

```
cp bin/astral.2a2e3318 bin/astral
cp run.sh.pre-kv3-20261223 run.sh
cp IDENTITY.json.pre-kv3-20261223 IDENTITY.json
```
