# Q4-21 ncu11：GDN 递推（astral_qw_gdn_recur8u4）的指令级 profile

来源：[q4_ncu11.sh](../../../q4_ncu11.sh)。部署二进制和 kernel 环境，plain 32,768，取第 121–123 次 launch（每次 4096 token）。原始数据见 [raw.csv](raw.csv)、[sass.csv](sass.csv)（SASS 级 stall 采样，3 次 launch 首尾相接）、[details.txt](details.txt)。数值为 [事实]，解读为 [推断]。

## 总量（每次 launch）

| 项 | 值 |
|---|---|
| 时间 | 1.134 ms，2.53 M 周期 |
| grid / block / 寄存器 | 128 / 256 / 116，每 SMSP 2 个 warp |
| 每 token 每 warp 指令数 | 121（508.7 M 条 warp 指令 ÷ 1,024 warp ÷ 4,096 token） |
| 每 token 周期 | 612 |
| issue | 39.6% |
| 各 pipe 占用 | LSU 49%，FMA 25%，ALU 13% |
| 共享内存 | 每次 launch 4.19 M 次 bank conflict，39.8 M 条 LDS |

## stall 采样（全部样本）

| 原因 | 占比 |
|---|---|
| short scoreboard | 31.2% |
| selected（正在发射） | 19.8% |
| wait（固定延迟依赖） | 16.7% |
| not selected | 7.6% |
| long scoreboard | 7.3% |
| dispatch | 5.2% |
| barrier | 4.6% |
| branch resolving | 3.5% |

按指令类型（stall 样本占比 / 执行条数占比）：

| 指令 | 样本 | 执行 |
|---|---|---|
| FADD | 33.7% | 7.4% |
| FFMA | 17.8% | 39.6% |
| SHFL | 7.1% | 4.9% |
| STS | 6.7% | 1.0% |
| IADD3 | 6.6% | 5.4% |
| LDS | 4.8% | 7.8% |
| BRA | 4.8% | 1.1% |
| LEA | 4.3% | 5.8% |
| FMUL | 4.1% | 14.0% |

## 解读 [推断]

1. **FADD 是最大的等待点。** 它们在等 SHFL 的结果（short scoreboard），即 k·s 和输出 o 的两次 3 级蝶形归约。归约结构决定了浮点求和顺序，要保持逐位一致就不能改：每列 8 lane，每 lane 两条 8 长的 fma 链，再 xor 1/2/4。所以这部分只能靠调度来藏延迟，不能删。
2. **每 token 121 条指令里，必要的数学只有约 80 条。** 16 FMUL + 48 FFMA + 9 FADD + 6 SHFL + delta。其余约 40 条是地址计算（IADD3/LEA/IMAD 约 13%）、分支和同步（BRA/BSYNC 约 3%）、MOV 等开销。
3. **tile 加载没有预取。** 每 32 个 token 的 tile 都是"全局 load → STS → __syncthreads"，STS 停在 long scoreboard 上，加上 barrier 和 branch，合计约 12–15% 的样本。每次 launch 有 128 个 tile，全局延迟和屏障每次都暴露。
4. **增加 warp 数不可行。** 每 SM 8 个 warp 是问题本身定死的（32 头 × 128 列 × 每列 8 lane）。GDN 每个 token 的计算都依赖上一个 token 的 state，只能逐 token 串行，没法把多个 token 并到一起算出更多 warp。

## 逐位不变的改法（预期，[推断]）

- **A. 寄存器预取下一 tile。** 在处理当前 tile 时把下一 tile 的全局读取放进寄存器，smem 双缓冲，每个 tile 只剩一次屏障。对应约 12% 的 stall，预计 kernel −8–12%。
- **B. 压低 token 循环的开销。** tile 满 32 个 token 时走编译期全展开的分支，地址增量预先算好；输出写回去掉分支，改用谓词。目标是把每 token 的指令从 121 条降到 100 条以内，预计 kernel 再 −5–10%。
- A+B 预计 kernel 1.13 → 约 0.9 ms，200K prefill 约 −0.3 s（−1.7%）。分块版（v3.0.400 调研）的上限是 −0.6–0.8 s，但数值会变，需要质量门。
