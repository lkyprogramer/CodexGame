# 2026-12-06 核实：SM89 ISA 方案、myllmbox recipe 与三条反馈

v3.0.197。核实对象：

- CodexGame `ca1d35f` 拉下的两份 GPT 文档：`docs/Qwen4_LoopQwen4_SM89_GPU_Native_ISA_Exploration_Plan_20261206.md`（下称 ISA 方案）和 `docs/qwen4-35B-A3B-recipe.md`（下称 recipe）；
- 用户转来的三条反馈：DFlash2 取层、思考循环、同卡 MTP 与 DFlash2 对照。

外部来源登记为 S73（[09](../../docs/09_sources.md)）。两份文档都已全文通读。外部仓库按固定 commit 读源码。下载内容一律当作不可信数据，放在独立目录，没有执行任何第三方代码。外部工具链和 recipe 的逐条核对由两个只读子代理完成；结论引用的文件和行号已抽查。

标注约定：**[事实]** 读源码、文档或运行结果得到；**[推断]** 有证据支撑、未直接测量；**[待验证]** 尚无证据，后续要测。

## 结论

1. **DFlash2 取层**：反馈成立 [事实]。配置 id `[19,23,27,31,35]` 对应零起点第 `[20,24,28,32,36]` 层 attention 侧 HC mix 的输出（PLE 之后，`[T, 2048]`）。两个社区实现各加一次 1，不会叠加。官方训练口径无法直接核对（模型卡要求的 RadixArk build 不公开），所以真实权重 A/B 照做：queue 2026-12-06a，合同见 07 的 Q4-11 行。
2. **同卡 MTP 与 DFlash2**：数字与 NInfer 原文一致 [事实]。DFlash2 在 4K 以上变慢，主要原因是每轮接受的 token 下降（4090 上从 1,009 token 的 2.92 降到 3,965 token 的 2.37），而 MTP 一直在 2.1–2.4 [事实]。草稿窗口为 2,048 可能是原因 [推断]。对照卡登记到 Q4-13 / 14，不放 Q4-12（Q4-12 是状态事务）。在有自己的数据之前，不定默认草稿，也不定切换阈值。
3. **思考循环**：halocline PR #14 的描述属实 [事实]。登记为 T60 的离线用例，"检测并结束本轮思考"与"改写旧思考"分开测，阈值自己扫，不照搬作者的。
4. **ISA 方案**：采纳它的主张：在 CUDA / PTX 之上补产物审计、合同和证据，直接改 SASS 只作为有条件的后续。有 4 处修正：
   - 它的快照停在 v3.0.195，现在 M1 已收口；
   - NCU 计数器在本环境属于禁止项（需要解锁驱动权限），改用 nsys 加 CUDA event；
   - 外部工具链有 5 处细节与文中不符；
   - 文中提到的 `lab_window.sh` 本 Lab 不用。
   
   NISA 工作包映射到 F03 / F04，首个交付是零 GPU 的产物清单工具。M2 和 Loop 的顺序不变。
5. **recipe**：仓库里只有脚本，补丁在 Docker 镜像里，数字都是作者自报 [事实]。可借鉴、已登记为候选的有：动态草稿深度、草稿 LM head 低精度化、PLE 表的异步预取。另外，SGLang PR 在 KV 不是 FP4 时会对 K/V 做一次 FP4 量化再反量化 [事实]，这会影响和参考实现的数值对齐，登记为 Q4-13 的 [待验证] 项。

## 1. M1 收口

Q4-10b、Q4-10c 和 LQ-F01 都 PASS，M1（Q4-05 – Q4-10）收口。数字见 [07](../../docs/07_tasks.md) 的 Q4-10 行和 LQ 行。之后的 Qwen4 工作以 F01 的 visit 执行器为基线。

## 2. DFlash2 取层（反馈 1a，recipe 第 4 节）

| 项 | 结论 | 证据 |
|---|---|---|
| llama.cpp 分支转换时加 1 | [事实] | [winjw7/llama.cpp `aa17c1c` conversion/qwen.py:991](https://github.com/winjw7/llama.cpp/blob/aa17c1ca5b649f70f3671e61bd56ed2a9ec6a3cf/conversion/qwen.py#L986-L992)：非 inkling2 目标时 `[i + 1 for i in target_layer_ids]`，写入 `dflash.target_layers` |
| llama.cpp 取的张量 | [事实] | 同仓库 `src/models/qwen4exp.cpp:507-536`：35B-A3B 时 `capture_attn_mix`，取 `attn_mix.cur` |
| decodrs 加载时加 1 | [事实] | [lingster/decodrs `cdc00ad` qwen4/dflash/mod.rs:47-65](https://github.com/lingster/decodrs/blob/cdc00ad86cee3636f3b9d63e183836ee4a4c46d0/crates/decodrs-model/src/qwen4/dflash/mod.rs#L47-L65)：`capture_layers = target_layer_ids.map(l + 1)`；GGUF 由它自带的转换脚本写入原始 id，键为 `dflash2.target_layer_ids`，arch 必须是 `dflash2` |
| 两边会不会叠加 | 不会 [事实] | 两边的 arch 和键名不同，decodrs 拒收 llama.cpp 产出的 GGUF |
| SGLang | [事实] 只在未合并的 PR #55182（head `b69214f3`）里 | `qwen4_exp.py:1968-1984` 在 `attn_boundary.prepare` 之后 capture；main 上的通用路径取的是 4 流 residual `[T, 8192]`，与草稿 fc 的输入宽度 10,240 对不上；SGLang cookbook 写明这一改动还没进镜像 |
| 4 流均值的代价 | 作者自报 | 一个 fork 的说明称取 4 流均值时接受率约 18%，改取 `attn_mix.cur` 后为 55–73%；未独立复现 |
| 官方训练口径 | [待验证]，无法直接核对 | 模型卡指向私有的 `radixark/sglang-day0-qwen4@e5465283` |

**本引擎**：
- 原始 id 只在 `DraftTaps::tap_layer_ids` 移位一次。fork [`1af963d0`](https://github.com/lkyprogramer/inkling-4090-engine/commit/1af963d0) 新增 `DraftSpec::taps`，再加单测：原始 id、实际层和移位两次的结果分别断言。
- Qwen4 层没有单独的 input_layernorm：每流 RMSNorm 在 HC mix 之前，attention 直接读 mix 的输出。所以"layernorm 之前还是之后"在这里不成立，取点就是 `hc_step` 里 mix 之后的 `s.inp` [事实，读 `session.rs`]。
- A/B 的 4 个 arm 里有"漏加 1"和"加两次"两个对照，判定在运行前冻结。

**附带发现：KV 的 FP4 往返** [事实，未影响本轮]：PR #55182 在 KV dtype 不是 fp4 时，会对 K/V 做 FP4 量化再反量化（`qwen4_exp.py:2119-2122,2243`）。子代理把它解读为"模型按 NVFP4 KV 做过量化感知训练"，这一点 [待验证]。

影响：
- P0 用 FP16 KV，语义跟随 transformers 参考，不受影响。
- 在 Q4-13 里把接受率与 RadixArk 的数字对比、或与 SGLang 逐位对齐时，要把这一步算进去。
- 用户约束"不为容量上 KV4"不变；这里只涉及数值对齐，不是容量方案。

## 3. 同卡 MTP 与 DFlash2（反馈 2）

来源：[NInfer `009f86c` docs/qwen4-35b-a3b.md](https://github.com/iamwavecut/ninfer-all/blob/009f86c484dd9d476e5b521b500a85e8d0a31fb8/docs/qwen4-35b-a3b.md)。4090 表格，decode tok/s，括号内为每轮 token 数：

| 提示 token | 无草稿 | MTP | DFlash2 |
|---:|---:|---:|---:|
| 1,009 | 207.1 | 313.2 (2.27) | 350.1 (2.92) |
| 3,965 | 203.5 | 314.8 (2.36) | 286.3 (2.37) |
| 33,225 | 198.0 | 278.8 (2.11) | 275.9 (2.23) |
| 65,130 | 195.8 | 277.3 (2.12) | 256.8 (2.12) |

- [事实] 四组数字与反馈一致。5090 和 3090 上，DFlash2 也是在 1K 到 4K 之间失去领先。
- [事实] 原文说每次带草稿的运行都写出与无草稿相同的 token。262,144 上下文时，4090 只有无草稿能启动（workspace 缩到 928 MiB），MTP block 的权重导致启动 OOM，DFlash2 没测。
- [事实] NInfer 的 MTP 在专家驻卡时每轮起草 2 个 token，草稿概率不高于 0.5 时停止；DFlash2 每轮 8 行。
- [推断] DFlash2 的差距来自接受长度，不是 verify 开销：从 1K 到 4K，DFlash2 每轮 token 从 2.92 降到 2.37，MTP 基本不变。一个可能的原因是草稿的滑动窗口：DFlash2 只看最近 2,048 个位置的目标特征。也可能是各长度用了不同内容的提示。用同一份长提示、按位置分段统计接受长度，可以把两者分开。
- 对本 Lab 的影响：
  - 我们的上限是 200K，262K 的边界不直接适用；但 MTP 权重多占的显存要记进账本。
  - 本引擎目前**没有 MTP 实现**，对照卡要先补 MTP（登记为 Q4-13M）。

**处理**（07 新增 Q4-13 / 14 行）：
- 用我们自己的 NVFP4，在 1K / 4K / 32K / 65K 比较无草稿、MTP、DFlash2。
- 记录：首 token、decode tok/s、峰值显存、每轮 verify 耗时、每轮 token 数，DFlash2 另按上下文位置分段统计。
- 现在不定默认草稿，也不把 4K 当作切换阈值。
- 反馈建议放进 Q4-12，但 Q4-12 在本台账里是设备状态事务（= LQ-F02），所以放到依赖它的 Q4-13 / 14。

## 4. 思考循环（反馈 1b）

[事实] [T-Crypt/halocline PR #14](https://github.com/T-Crypt/halocline/pull/14) 已合并：

- **现象**：Qwen4-35B-A3B 连续 30 轮在思考里重复短句（每轮约 5,000 行，只有 15–150 个不同的行），每轮跑满 24,576 token 的思考上限，之后仍发出合理的工具调用。原有的单 token 重复检测没有触发。
- **两项改动**：
  - 行循环检测：思考的最后 128 个非空行里，不同的行不超过 24 个时，按预算耗尽的方式结束思考；
  - 改写历史：之前轮次的 `reasoning_content` 里有这种循环时，从循环开始处截断，并标记 `[repeated lines removed]`。
- **调参**：在 53,278 个存档的思考轮次上调参，37 个循环抓到 36 个，其余 53,241 轮没有误报。
- **原因**：回放 A/B 表明循环是模型在 temperature 1.0 下自己的行为，两个构建上分别是 5 / 160 和 2 / 160（Fisher p = 0.45）。presence penalty 1.0 下 0 / 70，不显著，作者没有采用。

**处理**（07 的 T60 段新增登记，NOT_RUN）：

- **CPU 部分可以现在做**：
  - 合成一条有工具调用的多轮轨迹，其中一轮的思考是重复行；
  - 检测器对思考文本按行统计；
  - 阈值在一个网格上扫，记录误报和漏报，不照搬作者的 128 / 24。
- **在线部分（需要 Qwen4 的服务路径，即 Q4-15）分 3 个 arm**：
  - 不处理；
  - 检测到后结束本轮思考；
  - 结束本轮思考，并改写旧轮次的思考。
- **指标**：任务是否完成、相邻请求实际复用的前缀 token（KVX-00 的记账口径）、总耗时。
- **风险**：改写旧思考会改变 prompt 前缀，前缀缓存会失效。第三个 arm 要单独报告复用 token 的损失，不能和第二个 arm 混在一起算。

## 5. ISA 方案

### 5.1 采纳的部分

- 在 CUDA / PTX 之上补三份附件：产物清单、KernelContract、证据回执。直接改写 SASS 不是 M1、M2 或 Loop 的前置条件。
- NISA-00 – 18 只是待映射的工作包，不另开一条执行队列。正式状态仍只由 07 维护。
- 首个交付按它 16.3 节的建议：做一个工具，对现行二进制列出指定 symbol 的可复核产物清单，并证明这个 symbol 确实在 Q4 请求中命中。

### 5.2 引擎源码陈述的核对

全部属实 [事实，读 fork `q4-m0`]：

- Q4 的 GEMV 都走 `Gemv::launch_ids` → `raw` → 普通的 `GEMV_ENTRY`，不走 Inkling 的 K25 items1 或 IMMA 路径（`session.rs` 的 `mm`、`ops.rs` 的 `raw` / `launch_ids`）。`launch_invariant` 打开时不选 rowblock kernel。
- MoE 先用 `rep_rows` 复制输入，再按 expert id 调 GEMV。
- `build.rs` 在不设 `ASTRAL_CUDA_ARCHS` 时默认编 sm_80。本 Lab 的构建脚本都显式设为 89；产物清单要断言 sm_89 cubin 存在，不能只看构建成功。

### 5.3 外部工具陈述的核对

主体成立，有 5 处细节与文中不符。所有固定 commit 都等于各仓库当前 HEAD。

| 项目 | 结论 | 与文中不符之处 |
|---|---|---|
| cubit | 编码表只有 Blackwell 系；寄存器分配器只支持 sm120；验证开关只打印不中止；legality-diff 是相对比较；MIT | 表里还有 SM100a / SM103a，不只 SM120 系；文中的"strict edition"实际名为 `sm120-silicon`（4 个数组为空）；移动指令后默认拒绝重建，要加 `--allow-stale-metadata` 才会生成可能过期的元数据，并非悄悄出坏文件 |
| cicuvc 汇编器 | 有 SM89 配置和 4090 上的微基准笔记；自动控制码只支持 sm120；依赖检查默认只告警；runner 自建 context、默认 stream 0；**没有许可证** | — |
| nv_isa_solver | 以 nvdisasm 为基准做模糊测试，默认 SM90a，MIT | — |
| CuAssembler | 版本表含 89，但预置指令库只到 SM86，遇到 SM89 改用空库；MIT | 许可证文件名是 `LICENCE.md` |
| qwentin | 用标准 nvcc / ptxas 编 SM120，MIT | — |
| vLLM-Moet | SM120 + EXL3；Apache-2.0；KL 用教师 top-64 重新归一化近似 | 生成器只有一部分在仓库外，`gen_m8_guard.py` 在仓库里 |

总体判断 [事实]：在这些 commit 上，没有任何公开工具能对 SM89 SASS 做端到端的调度、编码并生成合法控制码；也没有 4090 上端到端的收益数据。cicuvc 没有许可证，代码不能复用，只能参考它的测量结论。

### 5.4 在本环境的修正

- **快照过时**：文中写 Q4-10b / c、F01 未完成，现在都已 PASS。
- **profiler**：
  - 文中建议用 NCU 并关闭 clock control。本环境里 NCU 的硬件计数器需要解锁驱动的性能计数权限，按用户的驱动约束属于禁止项。
  - 改用 nsys 的 CUDA trace（只记 kernel 起止，不读硬件计数器）、CUDA event 计时，以及 `cuobjdump` / `nvdisasm` 对 cubin 的静态分析。nsys 在 4090 上是否可用、能否在不改权限的情况下 trace，属于 [待验证]，在 NISA-04 前确认。
- **`lab_window.sh`**：文中 17.3 节讨论了它的并发边界。本 Lab 不使用该脚本，只用 `sudo -n systemctl` 控制服务，所以不适用。
- **引用 [P03]**：指向私有的 chatgpt.com 链接，无法核对，不作为证据。

### 5.5 映射到台账

| 工作包 | 落点 | 状态 |
|---|---|---|
| NISA-00 快照 | 本文 | 完成 |
| NISA-01 产物清单 | LQ-F03 的身份部分：binary sha256 → fatbin → sm_89 cubin → symbol，加资源用量（`cuobjdump -res-usage`） | NOT_RUN，零 GPU，排在 R00 之后 |
| NISA-02 合同附件 | LQ-F04：首条合同挂到 `GEMV_ENTRY` 的 symbol 上，内容为 launch 不变性 | NOT_RUN |
| NISA-03 负控 | 复用 `q4_kept.py` 和 T63 的拒收规则 | 随 F04 |
| NISA-04 热点表 | 需要独占的 GPU 窗口；profiler 按 5.4 节修正 | DEFERRED（M2 之后） |
| NISA-05、09–11、18 | CUDA / PTX 候选及其验证 | DEFERRED（有热点证据后） |
| NISA-06–08 直接 SASS | 只在 CUDA / PTX 候选已有、余量明确、工具链合法时才考虑 | DEFERRED（有条件） |
| NISA-12–17 | Registry、graph、Loop / spec 重新资格、证明、搜索 | DEFERRED |

## 6. recipe

| 主张 | 结论 | 证据或说明 |
|---|---|---|
| myllmbox 仓库内容 | [事实] 只有 README、`recipe.yaml` 和几个脚本；补丁在镜像 `myllmbox/qwen4-35b-a3b-vllm:v1` 里，没有源码 | @`a04ddda2` |
| 135 tok/s、300K 上下文 | 作者自报 | 135 是关闭思考时的数字，开启思考、单请求写代码时是 94 |
| 动态草稿深度 7→2、窗口 48 | [事实，配置] | `recipe.yaml:17-24`；登记为 Q4-14 的候选 |
| 草稿 LM head 用 NVFP4 | [事实，配置] | 每轮候选要对 7 行跑全词表 GEMV（248,320 × 2,048 的 BF16，约 1 GB）。按 4090 约 1 TB/s 的带宽，每轮约 1 ms，NVFP4 可降到约 0.27 GB [推算]；登记为 Q4-14 的候选 |
| NVFP4 KV、FP8 indexer、BF16 SSM | [事实，配置] | SGLang cookbook 写明 FP8 indexer 只支持 SM90 / 100 / 12x，不含 SM89；KV4 按用户约束不用于容量 |
| PLE 表放在 pinned host memory，上一层运行时异步取行 | [事实] vLLM 博客 `2026-12-04-qwen4-35b-a3b.md` @`189330f9` 第 79 行 | 与 ISA 方案候选 F（PLE 供给）是同一个方向；登记为 P1 decode 的候选 [待验证] |
| sm_89 上 NVFP4 回退到 Marlin | 博客和 recipe 里都没找到 | vLLM 代码里 Marlin FP4 只要求 capability ≥ 7.5，是否实际选中 [待验证] |
| RadixArk 模型卡 AL 4.354 | [事实] | 是 2,430 个请求的总 token 除以总步数，不是 6 个数据集的平均；在 GB300、并发 64、上下文 40,960 下测得 |
| tonyd2wild 双 3090：MTP 163.8 / 187.1，DFlash2 152.2 / 329.4 | 作者自报 | vLLM 上的 INT4 W4A16；它的取点同样是 20–36 层的 block 输入 |

## 7. 计划调整

| 项 | 调整 | 推荐与理由 |
|---|---|---|
| Q4-11 第 2 步 | 首测 `NextAttnInput`；原始 id 与实际层分开记；单测要求只移位一次；保留 4 个 arm 的真实权重 A/B | 已落地（v3.0.196）。社区一致不等于官方口径，A/B 成本只有约 30 分钟。v3.0.198：A/B PASS，合并接受数 4.01，比次优高 1.14；严格复核 PASS |
| Q4-13 / 14 | 新增对照卡（无草稿 / MTP / DFlash2 × 1K / 4K / 32K / 65K）；补 MTP 实现（Q4-13M）；KV FP4 往返列为 [待验证] | 推荐先做 DFlash2 的贪心多轮（Q4-13），再做 MTP：两者共用 Q4-12 的状态事务，MTP 草稿更小，晚一步不影响对照卡的设计 |
| T60 | 思考循环离线用例，先做检测，再单独测改写 | 改写会破坏前缀缓存，两者混测会把收益和代价混在一起 |
| F03 / F04 | 加产物清单（NISA-01），首条合同挂到实际 symbol | 零 GPU，能发现"优化对象没运行"或"验证的是另一份产物"这类问题；排在 R00 Rust 参考之后 |
| NISA 其余 | DEFERRED；直接 SASS 有条件 | 公开工具链对 SM89 不完整，没有 4090 端到端收益数据；先用 CUDA / PTX 和热点证据 |
| 顺序 | Q4-11 第 2 步 → R00 Rust 参考 → Q4-12 → F03 / F04 → R01 | M2 与 Loop 交替用 GPU，规则不变 |

## 8. 未核实与风险

- 官方 DFlash2 训练取点：私有 build，只能靠 A/B 判定。
- NVFP4 KV 量化感知训练的说法；sm_89 上 vLLM 是否选 Marlin。
- 所有第三方吞吐数字都是单次或少数几次的自报结果。
- nsys 在 4090 上能否不改权限就 trace kernel。
- DFlash2 接受长度随上下文下降的原因：窗口还是提示内容。
