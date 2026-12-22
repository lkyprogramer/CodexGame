# 代码评审 P0 修复上线（v3.0.493）

日期 2026-12-22（UTC）。接 [v3.0.492](../q4_p0p1_20261222/README.md)；用户同意停生产、跑完整部署门，通过后上线。

## 结论

**已上线。** 生产换成 fork `0cbfa6a` 的二进制（sha256 `ac2008c6…`），环境变量不变。固定 seed 的 Pi 回放输出与原生产逐个相同，速度不变。最直接的改进：请求命中 `stop` 后，下一轮能复用前缀；原生产的二进制在同样的测试里复用 0 个 token。

## 部署门

判据写在 [p0d_stage1.sh](../../p0d/p0d_stage1.sh) 开头，先于运行。N = `0cbfa6a`，P = 原生产二进制 `b0399f7`，都用生产 run.sh 的环境。以下都是 [事实]：

| 检查 | 结果 |
|---|---|
| 完整 selftest | 875 / 875 通过（[摘要](selftest_summary.txt)） |
| `qwen4-turns --score` | 第一次报错退出；只改 `ASTRAL_Q4_MOE_NOREP=0` 重跑后通过，见下文 |
| Pi 回放 102 个请求 | N、P 都和 v3.0.490 的 S1 臂（即原生产配置）102/102 相同（[N](same_N.txt)、[P](same_P.txt)） |
| 每轮耗时 N/P | 0.9981（7,837.5 / 7,852.3 µs，25,416 轮；门限 1.01），两臂各跑一遍 |
| prefill N/P | 0.9985（门限 1.03） |
| `stop` 后复用、错误请求 | N 12/12（[N](N_check.txt)），P 6/12（[P](P_check.txt)） |
| 真实客户端 HTTP 门（pi p1–p4，Codex x1–x4） | 11 步 rc 全 0，答案 7/7，X3、X4 通过，panic / error 0 行（[http/](http/http_sum.txt)） |

`stop` 复用的对比（约 5,250 个 token 的提示，greedy，命中 `stop` 后接着问）：

| 请求 | 原生产复用 | 新版本复用 |
|---|---|---|
| completions | 0 | 5,303 / 5,322 |
| completions（流式） | 0 | 5,306 / 5,325 |
| chat（流式） | 0 | 5,293 / 5,388 |

### `--score` 第一次为什么失败
- [事实] 报错是 `qwen4 rep out: buffer has 131072 elements, need 16777216`（[score_first.txt](score_first.txt)），所以第一阶段的总判定是 FAIL（[verdict.txt](verdict.txt)），其余 8 项都通过。
- [事实] 原因与 P0 无关：生产开关 `ASTRAL_Q4_MOE_NOREP=1` 自 fork `86be64d`（2026-12-09）起，只按 8 个 token 分配复制激活的缓冲；而 `--score` 的 `p0_prefix` 对照要关掉 P1，一次跑 1,024 个 token。长度检查拦住了它，没有越界。
- [推断] 线上服务不受影响：只有这个命令行对照会在运行中关掉 P1。
- [事实] 重跑只改这一个开关，分体 LM head 和 `ASTRAL_P1_PREFILL=all` 不变，判据不变：两轮各 4,096 个位置，平均 NLL 差最大 3.70e-3（门限 0.01），argmax 一致率最低 0.9814（门限 0.97），回放逐位一致（[score2_verdict.txt](score2_verdict.txt)）。P0 要验证的多行 LM head 路径由此跑通。
- 没有修改这个限制：以后用生产开关跑 `--score`，要加 `ASTRAL_Q4_MOE_NOREP=0`。

## 上线

脚本 [p0d_deploy.sh](../../p0d/p0d_deploy.sh)，输出 [deploy.txt](deploy.txt) [事实]：

- 请求日志空闲 11,101 s 后停服务，停机 46 s。运行中的进程就是新二进制，ASTRAL_ 环境与之前相同，空闲显存 4,335 MiB，driver guard 未变。
- 经 nginx：无 key 401；模型目录、chat 流、Responses 流正常；codex exec 读到 nonce。
- 引擎端口 18345 上复测 12/12 通过（[prod_18345_check.txt](prod_18345_check.txt)）。
- deploy.txt 里有一行 FAIL（超大 `Content-Length` 没有答复）：脚本测的 18343 是采集网关，它先按 `Content-Length` 等请求体，请求没有到引擎。不是引擎的问题。

生产共停三次，合计约 22 分钟：06:07:50–06:21:30（第一阶段）、06:23:24–06:31:20（`--score` 重跑和 HTTP 门）、06:32:11–06:32:57（部署）。每次停之前请求日志都空闲了至少 120 s。

## 仍待验证

- [待验证] `switch()` 出错时保留会话：没有制造出错场景，只靠读代码确认。
- [待验证] 连续工具调用丢标记：只有单测；HTTP 门的工具调用都正常，但没有专门触发这种输出。
- [待验证] 收请求 120 s 期限和写超时没有在线上实测。

## 回滚

```bash
sudo -n /usr/bin/systemctl stop openclaw-qwen38-next.service
cp bin/astral.b0399f78 bin/astral; cp run.sh.pre-p0d-20261222 run.sh; cp IDENTITY.json.pre-p0d-20261222 IDENTITY.json
sudo -n /usr/bin/systemctl start openclaw-qwen38-next.service
```
