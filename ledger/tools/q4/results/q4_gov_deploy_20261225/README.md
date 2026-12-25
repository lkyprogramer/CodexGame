# 部署引擎治理版本 c0ab882（v3.0.512，2026-12-25）

**结论：已部署，生产正常，没有回滚。** 用户 2026-12-25 同意部署。门控见 [v3.0.511 回执](../q4_gov3_20261225/README.md)，部署输出见 [deploy.txt](deploy.txt)，脚本是 [gov_deploy.sh](../../gov/gov_deploy.sh)。

| 项目 | 之前（v3.0.508） | 现在 |
|---|---|---|
| 引擎 | fork `2e0310c` | fork `c0ab882`，sha256 `c08ddeeb…` |
| 启动脚本 | 逐个写出全部变量 | `--preset qwen4-rtx4090@1` 加 5 个路径变量 |
| 草稿 | `dflash2-ft-d2f2892f` | 不变 |

- [事实] 03:10:09 UTC 停止，03:11:00 UTC 就绪，中断 51 秒。停之前请求日志已空闲 221 秒。
- [事实] 部署前比较了新旧启动方式给出的全部设置：只少了 `ASTRAL_Q4_TMAX`，服务端本来就不读它。
- [事实] 上线检查：经 nginx 的 5 项检查正常（含 Codex 读写文件并答对），引擎端口的 12 项检查全过，panic 0 行，驱动未变，空闲显存 1.7 GiB。

## 行为变化

- 请求体超过 8 MiB 返回 413；真实请求最大 703 KB。
- 每个请求最多 16 条 stop，每条最多 256 字节。
- 环境里有不认识的 `ASTRAL_*` 变量时，服务拒绝启动，并一次列出全部问题。

## 回滚

在 `~/qwen4-prod` 下：停服务，`cp bin/astral.2e0310c5 bin/astral; cp run.sh.pre-preset-20261225 run.sh; cp IDENTITY.json.pre-preset-20261225 IDENTITY.json`，再启动。三个文件要一起换回：旧程序不认识 `--preset`。
