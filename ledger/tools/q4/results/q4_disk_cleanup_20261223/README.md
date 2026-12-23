# 4090 磁盘清理：Qwen3.8-Flash-Next 与 Qwen3.8-27B（v3.0.504，2026-12-23）

**结论：两个模型及其构建、数据已按用户指示永久删除，释放约 336 GiB。** 根分区可用空间由约 97 GiB 增加到 433 GiB，占用由 89% 降到 51%。生产没有停，清理后两个端口就绪检查都是 200，引擎进程没有变。

## 删除内容

[事实] 逐条清单和大小见 [removed.txt](removed.txt)，共 162 项。

| 类别 | GiB |
|---|---:|
| `/data/models/qwen/qwen38*`：Qwen3.8-27B 的各种量化、NInfer 权重、DFlash2 草稿 | 105.3 |
| `/data/strata-data`：Qwen3.8-Flash-Next 权重、打包文件、MTP 和各次门控数据 | 93.4 |
| `~/ninfer-*`：27B 的 NInfer v4 实验和旧生产目录 | 63.5 |
| `~/strata*`：Strata 各版本、实验目录 | 52.2 |
| lucebox、hyperqwen、buun、`llama.cpp-qwen38*`、`qwen38-*`、27B 评测结果 | 22.1 |

Docker 另删 1 个容器（`ninfer-g1-devel`）和 4 个镜像（`ninfer-4090` 三个标签、`ninfer-v4-bo-toolchain`）。

## 保留内容

- `~/strata-0.2.3` 只留 5 个文件：生产 unit 从这里启动，日志也写在这里。
- `/data/strata-data/prod-observe`：监控 cron 每分钟还在用。
- `ninfer-all` 两个镜像和 `~/inkling-lab-v3/ext/strata-0.2.26*`：属于 Qwen4 的对比实验。
- 源码补丁包 `~/disk-cleanup-20261223/src.tar.xz`（17 MB，sha256 前 16 位 `9e1ddd29a4f46157`）：NInfer v4 和 Strata 实验里没有提交过的源码改动，仓库里没有副本。不含权重、构建产物和运行数据。

## 影响

- **不能再回退到 Strata。** 启动脚本注释和旧回执里的 Strata 回退办法全部失效；生产的回滚链只剩 Qwen4 引擎的旧二进制。
- 旧报告里指向 4090 上 NInfer v4、Strata 原始数据的路径不再存在，结论只能以仓库里的文件为准。
- 监控脚本读不到已删除的 Strata 日志，清理后记录了一条 `sample errors: log`；主机和 GPU 采样不受影响。

## 没有删掉的部分

`~/hyperqwen-ab-20261118/compile-cache`（1.4 GB）和 `~/ninfer-4090/cache`（12 KB）是容器以 root 写入的，普通用户没有权限，要用户用 sudo 删除。三个已停用的 27B systemd unit（`openclaw-qwen38-ninfer`、`-text`、`-work-64k`） 和 `/var/log/llama` 下的日志同样需要 root。
