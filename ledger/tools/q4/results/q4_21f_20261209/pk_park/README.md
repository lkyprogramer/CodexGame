# Q4-23 会话停放与 pi 接入（v3.0.417，2026-12-13）

fork `q4-m0` a82adce（实现，二进制 sha256 `658beac4…`）；464b3e8 只改注释（Q4-22 → Q4-23）。

## 改动

- **会话停放**（`ASTRAL_Q4_PARK=<MiB>`，需要 REUSE）。新请求不是当前会话的延续，并且会丢掉当前会话至少 `ASTRAL_Q4_PARK_MIN`（默认 8192）个 token 时，先停放当前会话：把边界以下的 QSA K/V 行、索引块键和一个 checkpoint（GDN、PLE、raw tail、草稿 ring）拷到它自己的显存缓冲。之后它的请求到来时，按 continue/rewind 命中长度选中这个会话，拷回后照常续写。预算放满时先丢久未使用的（64 个请求以上），再丢最短的。代码在 `Session::park/unpark`、`PrefixCache::take_chain/put_chain`、`qwen4engine::switch`。
- `ASTRAL_CLAMP_MAX_TOKENS=1`：`max_tokens` 超过剩余上下文时截到剩余量。
- 溢出的报错改为含 `exceeds the context window`，pi 等客户端认得这句话，会自动压缩历史并重试。
- `ASTRAL_REQUEST_LOG_TOKENS=0`：请求日志不写生成的 token id。

## 停放前的问题 [事实，生产实测]

150K 主会话中间插入一个 6K 请求后，主会话下一轮的首个输出从 35 ms 变成 12.2 s：`reset()` 清零整块 KV，主会话要冷重算。

## 实验室门（[gate.txt](pk_gate/gate.txt)，端口 18344，生产停服期间，driver guard 前后都正常）[事实]

- **逐位一致**：参考顺序 A1 A2 A3 B1 B2 C1 C2（每个会话不中断）与交错顺序 A1 A2 B1 C1 B2 C2 A3 相比，7/7 的回答文本和 token id 都相同（[ref.json](pk_gate/ref.json)、[test.json](pk_gate/test.json)、request 日志）。
  - A 约 150K，B 约 12K，C 约 10K；C2 为采样（seed 7），B2 为 high effort。
  - B2 改了 effort，所以在两个顺序里都是 cold。
- **150K**：A3 在两个子会话之后由停放区恢复，首个输出 76 ms（不中断时 34 ms），park_ms 43。
- **196K**（[big.out](pk_gate/big.out)）：A1 冷 16.3 s。中间夹 B、D、E 子会话后，A3、A4 恢复的首个输出 83 ms 和 73 ms，拷回 48 ms；子会话 B2、D2 恢复 37–43 ms。
  - 停放区最多同时有 3 个会话，共 3,428 MB。显存峰值 23,874 / 24,564 MiB（[big.mem_peak.txt](pk_gate/big.mem_peak.txt)）。
- **截断与报错**：`max_tokens=32768` 遇到长 prompt 返回 200（截断）。284K token 的 prompt 返回 400，消息含 `exceeds the context window of 206848 tokens`。
- **构建**（[build.txt](pk_build/build.txt)）：fmt 0，astral-api 单测 42/42，clippy 0 错误；新增代码没有带来告警，现有告警都在原有文件。

## 生产（[IDENTITY](prod_IDENTITY.json)、[run.sh](prod_run.sh)）[事实]

- 换成 a82adce，加 `ASTRAL_Q4_PARK=3400 ASTRAL_CLAMP_MAX_TOKENS=1`；30 s 后就绪。
- 旧二进制保留为 `bin/astral.805bf505`，run.sh 和 IDENTITY 都有 `.pre-park-20261213` 备份。
- [客户端检查](pk_prod/check.json) 9/11：
  - multi_turn 不过，与 v3.0.416 相同：max_tokens=50 被思考用完。
  - too_large_max_tokens_is_4xx 现在得到 200，是 CLAMP 有意改变的行为。

## pi 1.10.0 实测（4090 上用户目录安装，Node 22.24；[配置脚本](scripts/pi_setup.py)，请求摘要 [pi_requests.jsonl](pi_requests.jsonl)）[事实]

pi 经 nginx 28343 访问，key 在请求时从 nginx 配置读取，不写进文件；thinking 级别为 high。

- **修 bug**（[pi_t1](pi_t1/out.txt)）：4 个请求，2 s 完成，测试通过。
- **长主会话加 scout 子代理**（[out1](pi_t2/out1.txt)、[out2](pi_t2/out2.txt)）：
  - 主会话用 read 读到 160K（12 个请求，全部 continue）。
  - 用 `-c` 重启 pi 后前缀照常复用。
  - scout 子代理 3 个请求，各约 2K token。
  - 主会话 unparked，拷回 43 ms，首个输出 105 ms。
- **并行两个 scout**（[out3](pi_t2/out3.txt)）：`MAX_CONCURRENCY=1` 时依次执行；主会话 unparked，首个输出 130 ms。
- **自动压缩**（[out5](pi_t2/out5.txt)）：主会话到 180K 后，pi 发出两个摘要请求（9,792 和 780 token），然后以 19,886 token 的新上下文继续读完，退出码 0。

## pi 接入要点（详见部署指南 4.7）

- `thinkingLevelMap` 必须配置（默认的 medium 会得到 400；off 要映射成字符串）。
- `compat.supportsStore=false`，`contextWindow=204800`，`maxTokens=32768`。
- subagent 扩展：`MAX_CONCURRENCY=1`，`executionMode: "sequential"`，删掉 agent 文件里的 `model:`。

## 已知限制 [推断]

- 压缩后，旧主会话会在停放区占着位置，直到久未使用或空间不够时才被丢弃。期间可能先挤掉更短的子会话，代价是子会话重算一次（< 3 s）。
- 子会话短于 8192 token 不停放，切回时冷算（< 1 s）。
- 停放区按 3,400 MiB 实测，没有覆盖 `--ctx` 以外的形状；改 ctx 或草稿时要重测显存峰值。
