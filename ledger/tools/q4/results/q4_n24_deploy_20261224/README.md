# Qwen4 引擎 `2e0310c`、六位草稿和重训草稿上线（v3.0.508，2026-12-24）

**结论：已上线，检查全部通过，生产恢复运行。** 用户 12-24 同意部署并恢复生产。门控见 [v3.0.507 回执](../q4_next24_20261224/README.md)，每 token 耗时预计比原来低约 9%；上线后的真实流量还没有测 [待验证]。

## 改了什么

| 项 | 原来 | 现在 |
|---|---|---|
| 二进制 | fork `3926366`（`e05c3391…`） | fork `2e0310c`（`0b8e26bc…`） |
| 草稿 | `dflash2-ft-0bcffd1d` | `dflash2-ft-d2f2892f`（私人流量训练，不发布） |
| `ASTRAL_Q4_DRAFT` | `q8` | `q6` |
| 新开关，都设 1 | — | `PREFIX_FIRST`、`IDX_FUSE`、`GDN_FUSE`、`ATTN_FUSE`、`DRAFT_ATTN_TC`、`DRAFT_FUSE`、`DRAFT_PAR` |

## 过程

脚本 [n24_deploy.sh](../../n24/n24_deploy.sh)，输出 [deploy.txt](deploy.txt)。

- [事实] 第一次执行在改写 `run.sh` 时失败：我写的注释里有百分号，被 Python 当成格式符。脚本自动回滚，旧版本于 20:30:52 UTC 就绪（[deploy_try1.txt](deploy_try1.txt)）。修好后先在副本上试跑，再重新部署。
- [事实] 新版本 20:32:29 UTC 就绪。生产从 11:15:47 UTC 停到 20:30:52，换版本又停了 50 s。
- [事实] 运行中的二进制、草稿目录和日志行与预期一致；环境变量只差上表 8 处。
- [事实] 经 nginx 的检查通过（无密钥 401、chat 和 Responses 流式、Codex 读随机串），引擎端口 HTTP 检查 12 / 12，panic 0 行，driver guard 未变，剩余显存 1,715 MiB。

## 回滚

停服务后执行，再启动。旧草稿目录还在，`run.sh` 会指回去。

```
cp bin/astral.3926366e bin/astral
cp run.sh.pre-n24-20261224 run.sh
cp IDENTITY.json.pre-n24-20261224 IDENTITY.json
```

## 定期重训

用户决定以后定期重训草稿并保留数据。流程和触发条件见 [retrain/](../../retrain/README.md)。
