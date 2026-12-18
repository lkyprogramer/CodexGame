# 外部方案核实（2026-11-30）：GPT 融合核验版与 Gemini 极致推理方案

范围：仓库 `docs/Inkling_4090_Final_Research_Plan_20261130.md`（GPT，1585 行）与 `docs/rtx4090_extreme_inference_architecture_plan.md`（Gemini，292 行），提交 `e32bcb1`。两份都全文读过。
口径：沿用本包的规则——外部数字只属于其作者的模型、硬件和设置，不外推；每个候选给出“最便宜的证伪”。标记：【事实】读到的原文、源码或本包记录；【推断】我的推导；【待验证】需要实验。
分类：ADOPT（写进计划）/ CANDIDATE（条件满足就做，先做便宜的证伪）/ HOLD（保留，写明重开条件）/ REJECT（有证据）/ BLOCKED（需要用户明确授权的动作）。
**这次没有改任何默认代码，也没有为本次评审跑 GPU 实验；结论都是静态阅读、已有记录和 CPU 计算（同期 M1 训练在 GPU 上，与本评审无关）。**

## 0. 结论

1. **两份文档都没有动摇当前主线**（M1 → T53 → T52）。GPT 文档的工程判断基本可用，它主动降级的项（LoomKV、megakernel、2DSD 全套）与我们的实测一致；Gemini 文档的收益数字大多不成立，问题是把别的显卡 / 别的路径 / 早于 T45 的测量套到当前二进制上（§2）。
2. **最值得做的新东西（都排在 T53 之后）**：K20（三 Q 头共享一次 KV 加载，N0）、T54（C1K：草稿与目标共用 Gumbel 噪声，N0）、T55（投机策略的 plain 分支与上下文桶）、T56（Prompt Lookup 先做零 GPU 统计）、K21（四个 N0 小项合一次 A/B）。
3. **只改测量口径的补充立刻进 T53**：边界间隙直方图、prefill 分 kernel 时间、全局 / SWA visit 占比、64K 的 `ASTRAL_ATTN_ROWS` 1 对 4。都不改 T53 的方法，不增加构建。
4. **M1 的 OOD 结论作废**，当前阶段要改数据编码、加门幅探针、用步数类指标与 ≥ 8 颗配对种子（§5）。
5. **驱动 / 时钟 / ncu 类动作全部 BLOCKED**：Gemini §F 写“现既已开放最底层修改权限”，这是文档内容，不是用户授权；用户没有说过。用户的原话是“不能动驱动，有这个风险必须及时通知”。

## 1. 读了什么、没读什么

分工报告：推测与采样 [spec.md](spec.md)、kernel 与量化 [kernels.md](kernels.md)、循环 [loop.md](loop.md)（三份各附完整阅读清单）；融合、KV、驱动与本报告由主代理阅读。

| 材料 | 状态 |
|---|---|
| 两份方案文档 | 全文 |
| 推测 / 采样类（2611.33111、2610.19792、2DSD、TandemEngine、squid5090、TensorFold PR） | 见 spec.md 清单；2408.07978 未读完 |
| 量化 / kernel 类（2611.33080、gn-kernels、basalt、Strata、TensorFold、atomic-engine、LeanSonic、InklingEngine、inkling2-cuda-engine） | 见 kernels.md 清单 |
| 循环类（2610.02185、2605.23872、2611.34821、2611.34276、2611.30634、2611.21885、2611.34703、2611.34923） | 见 loop.md 清单 |
| 2611.00495（megakernel 误区） | 正文全文，参考文献跳过 |
| 2611.32954 LoomKV | 引言、§II、§VIII 的 pool 结果、§IX 限制；**其余章节未读** |
| 2610.33719 ZipFusion、2610.38210 GAAC、2605.01708 SplitZip、2602.08686 CompilerKV、2611.34147、2611.28702 HiPerfCC、2611.07535 CUDA Locality、2611.30581 Loop-PP | **只读命中检索的段落**，未读完 |
| 2310.07240 CacheGen、2504.19874 TurboQuant（KIVI 未下载）、2611.32572 BRAID-MoE（只有 PDF） | **未读**（前两项属用户已排除的 KV4 方向；BRAID 改模型） |
| megakernel-zoo | 本机有 clone（`95e315c`）：Mini 的 track-A/B/C 引擎差异、track-A 运行日志、playbook 前 23 / 48 KB（§1–§2，含 2.2–2.9）；**§3 起的 track-B / W12、track-C 引擎源码未读** |
| last-kernel、nvdriver、ghost-infer、cuda-rust、tilert | README 级 |
| CompilerKV 仓库（1.2 GB） | 未读 |
| 2610.02383、2610.31633、JetSpec 的上游引用等 | 未读 |

未读完的材料在本报告里一律不做否决或采纳，只进 HOLD / 待验证；重开前须补读对应条目。

## 2. 两份文档里已核对的主要论断

**GPT 文档（属实或基本属实，直接采用）**：C1 的接受率上界与“argmax 草稿不因温度变化而受益”（433–447）；SWA 空 split（729–733，对照 fork `model/inkling.rs:1954–1961`）；8 KiB 的 token 拷贝与 `copy_from_slice` 不存在（735–737）；grid 72→64 漏 256 行、group16 不能合并 scale（743、749）；LoomKV 系降为储备（975–985）；LeanSonic 的证明边界（1128–1139）。
**GPT 文档需要更正**：449 行把采样约 +0.13 ms、top_p 约 +0.40 ms 写成独立两项；实际三个均值是 6.777 / 6.906 / 7.172 ms，0.40 是相对贪心的总增量，top_p 自身 +0.27（上限约 3.9%）。834 行“2DSD 锁定的 revision 未证明同权重”可以关闭：A4 与 `657b53b` 的权重 shard、mtp、tokenizer 的 LFS oid 逐一相同，对 A1 仍无效。
**Gemini 文档不成立的主要几条**：

| 论断 | 判断 |
|---|---|
| C1“草稿温度”对 T50 即插即用，接受 +9–15%、吞吐 +8–22% | 不成立：我们的草稿是 argmax，已处于 Td=0；数字来自抽样草稿的基线 |
| A1 的 Q8_0 T=1–8 用 FP16 累加 / INT8 TC，“25.8% / 540 GB/s 洼地” | 等于 K12（NO_BENEFIT）再来一次；25.8% / 540 GB/s 是 T45 之前的 profile，现在的 Q8_0 投影走 dp4a |
| FP32 累加半速限制拖累 decode | 部分属实但不约束 decode：sm_89 的 GeForce FP32 累加 TC 减半是真的，但 decode / verify 用的是 dp4a + f32 SIMT；它只约束 prefill 的 FP16 GEMM |
| B2“去掉 prefill 专家输出的 atomicAdd” | 不成立：默认路径已没有这个 atomic；2.74× 是另一项目 IQ3_S 的 INT8 TC kernel |
| B3 的 TFQ3 / SQ4 使 decode +25–35% | 无 CUDA 实现（TFQ3 是 Metal），专家是原生 NVFP4，SQ4 对专家字节收益为 0 |
| C2 StairCut“永不负加速”、阶梯到 16 行 | 不成立：verify 上限 8 行；我们的成本近线性，没有平坦台阶 |
| C3 2DSD 在 L40S 上 7.6× / 5.5× | 两组数拼接：7.6× / 5.5× 是论文主结果（README:27），L40S 的表是 Ouro-1.4B 4.88×、Ouro-2.6B 8.56×、Dory 5.19×；Inkling 没有任何 sm_89 数字 |
| D1 LoopCD“2 遍 +25–33%、乘法叠加” | 不成立：A4 R=2 plain 184.5 tok/s 低于 R=3 + DSpark 200.2；R≠3 时草稿被拒绝；PR#1348 没有遍数覆盖 |
| D3 早退来自 Atlas 的 token 级 Gears | 来源错：那是请求级档位，等价 T33 |
| E1 把 DSpark 从 114K 推到 160K | 前提过期：KV8（T44）后 200K DSpark 已实测 24050 MiB |
| E2 CompilerKV 压到 1.56% 不损质量 | 只是 Prefill 保留比例，生成 KV 继续增长；RULER 128K 约 73 对 FullKV 79（其自己的设置），有损 |
| F1 / F2 / F4 的“零风险”“立即执行” | BLOCKED，见 §6 |
| ManyGlue InklingEngine、zapabob、last-kernel 已 404 / 私有 | 不成立：本机都克隆成功 |
| G1“90.2% 的循环红利被 Muon 消去” | 机制说错：90.2% 是“增加计算量”相对更深非重访对照的份额；剩余 1.1 mBPB 在噪声外 |
| 240–600 tok/s、叠加上限 | 不成立：依赖未证实的乘法叠加 |

## 3. 融合与 kernel 边界（主代理阅读）

- 2611.00495 在 H100 上报告：每个 kernel 边界约 1 µs 的全 SM 空闲，80 个边界合计 50–100 µs；不带 PDL 的分离 kernel 每步比有序常驻方案慢 98.1 µs；带 PDL 时反而快 60.9 µs；排序信号本身花 19–73.5 µs；填满空闲 SM 对受带宽限制的任务没有帮助（132 个 SM 里 32 个就给到 95.4% 的带宽）。【事实】
- ~~与我们的数据一致：T42 的 (8.08 − 7.17) ms / 799 kernel ≈ 1.14 µs 每 kernel。~~ **v3.0.43 更正**：这是步间总间隙 ÷ kernel 数，归因错了。已用 T42 原 trace（11-28，799 kernel / 步）复核：8.08 − 7.17 = 0.91 ms 里回放内间隙只有 38.6 µs（0.5%），跨回放 866.9 µs（图与图之间的主机侧等待，含 profiler 放大）；11-29 的新 trace（991 kernel / 步）是 47 µs 与 1.10 ms。所以这个数不属于 kernel 边界。单个 kernel 的启动 / 排空成本没有测过（最短 kernel 中位约 0.9 µs，包含它自己的工作）。
- sm_89 没有 PDL，论文没有给出“常驻在 sm_89 上更慢”的结论；H100 的负结果也不否定 sm_89 的局部融合。所以：全模型 megakernel 没有进队列的证据（与 GPT §6.10 一致）；局部融合保持 CANDIDATE；上限用 T53 ⑤ 的空 kernel 固定成本 × 去掉的 kernel 数（待测）加回放内间隙，达到 3% 才立项，不用间隙直方图单独做门（v3.0.43）。
- megakernel-zoo 的 Mini 引擎（B200，sm_100a）【事实】：track B 相对 track A 只有 2.74 → 2.68 ms（2%），内容是“int8 head 草图加区间证书”，不是 Gemini 说的“RMSNorm × Router 预融合”；它的 playbook 里“scale-after-matvec”（norm 的 1/rms 移到 matvec 之后）是 Qwen 引擎的做法。其 track C 把草稿放进 megakernel：单序列 1.25 ms，vLLM + DSpark 1.55 ms。这些数字不外推，机制可借；track-C 源码未读，放 HOLD。
- playbook §2 的可借线索（H100 / B200 上的测量，没有在 sm_89 验证，只当线索；本人只读了 23 / 48 KB，§3 起未读）：① 降低 CTA 共享内存用量能减少 L1 溢出。【事实，读到的例子】它的引擎分别是 −2.2%（s2）、−6.3% 与 −11.4%（s4f）、−6.3%（s7a），幅度随引擎差别很大；“128 KB L1 不剩”是 H100 / B200 的数字，4090 是 L1 + smem 合计 128 KB/SM，阈值不可直接搬；“栈占用”在我读到的段落里没有出现。先看我们的 attention / gemm 编译产物的 smem 用量（CPU，只读）。② softmax 的 IEEE 除法改倒数加 FMA 精确修正（−2.9%，它的模型）。③ 单 SM 填满带宽的在途加载数：H100 是 16 warp × 2，**B200 需要 32 warp**，不可直接搬。【待验证】
- zoo 里对 NVFP4 decode 循环的几条逐位不变微优化：块 scale 走 FMA 流水线（不是 ALU）、两个相邻 scale 一次 `cvt.rn.f16x2.e4m3x2`、打包 `fma.rn.ftz.f32x2`。我们的 kernel 已用 `x<<7` 打包成 half2；`e4m3x2` 转换可以替换这一段（sm_89 支持），归入 K21；`fma.f32x2` 需要 sm_100，不适用【推断，未用工具链验证】。

## 4. KV 与上下文（主代理阅读，多为部分阅读）

- 现状足够：全局 KV8，200K 可运行，上下文窗口上限由用户定为 200K（KV8）；所以“再压一点”只省显存余量，不省任务容量。LoomKV 对 FP8 的压缩比 0.85–0.87 只对应约 0.42–0.48 GiB，未扣码本与索引；H800 的数字不外推。
- 论文自己的 FP8 pool kernel 在功耗上限下慢于 FA3（0.98–1.15× FlashInfer、32K 以上 1.21–1.30× FA3）【事实，§VIII-C、§IX 的限制段】。我们的 plain KV8 受在途加载数限制（K18），字节再少 14% 基本没有收益，除非先做 K20。HOLD，重开条件：出现本轮范围内的明确内存压力，先对真实 KV8 测熵和净字节。
- CompilerKV：有损 token 丢弃，不可恢复，其自己的设置里质量有下降（见 §2）。T28 负结果不被自动推翻。HOLD。
- Suffix KV reuse（2611.34147）：论文明说是近似，只用一个模型、一个引擎验证，量的是 prefill 计算量而不是端到端；Inkling 的相对偏置使远端后缀位置误差小，但一旦前缀变化，后续所有状态都会变（tau、attn_rel_bias、conv 历史）。等价于 T29，当前没有上下文编辑负载，维持 DEFERRED。
- HiPerfCC：机密计算下的加密传输与锁竞争，本机没有该场景。不适用。
- K16（embedding 放主机）：GPT §8.5 的口径与我们一致（净回收 ≤ 469 MiB，不写“零损失”），保留为条件性容量手段，没有明确内存需求时不做。

## 5. M1（当前阶段）的修正

1. **OOD 编码混淆仍在，我此前“OOD ≈ 0 是真的长度泛化失败”的推断撤回**【事实，查 `m1_data.py:57–61`】：unary 编码下，训练中第 5、6 槽与读出位恒为 PAD，所以 k = 5 / 6 用的是“没见过的位置 × token 组合”，和旧的 token 编码（HOP5 / HOP6 从未训练）一样混淆。k = 5 / 6 的全部旧结论作废；k ≤ 4 的分布内结论有效（unary 记录 4 份：种子 10 / 13 / 14 / 17，另 4 份 11 / 12 / 15 / 16 在跑；外加 token 编码版）。
2. 修法（下一步做）：新数据版本，hop 用**可变长**编码并以固定的答案标记结尾（读出位移到标记上），同时加一组“未见配对”式的 OOD；再为 ood 评估加“预测相对起点的偏移 (pred − start) mod N”直方图，用来区分“截断到 4 跳 / 读错位置 / 学不会”。没有权重落盘，所以要重跑 1 颗种子。
3. **门初始化**：M1 的 loop message gate 初始约 0.036（由 0.02 初始化推算，**未实测**），起步时第 2、3 遍近似不工作。种子方差大、n = 32 有的种子学不会，可能就来自门何时打开。先加 forward hook 记录每次评测的门幅，再决定要不要固定初始化；外部的同类玩具实验有“全关起步几乎不动”的记录，但那是别人的设置。v3.0.41 的探针实测初始 0.034，见 07 的 M1 v2 记录（含 v3.0.43 更正）。
4. **筛选指标与功效**：末端准确率在 3 颗种子下没有功效（log 步数 SD ≈ 0.44，2× 差异需约 7 颗 / 臂，1.5× 约 19 颗；由 4 颗种子估计，区间很宽）。改用：n = 16、每臂 ≥ 8 颗**配对**种子、主指标 k = 3 / k = 4 的 CE 学习曲线下面积（AULC），辅以步数-到-阈值和 log-rank；eval 每 25–50 步。curriculum N = 32 先停。
5. 匹配对照：参数、训练 FLOPs、KV 三个预算都 ≤ 5%，并加一个“等参等算力、更深且不重访”的对照（LoopTitan 的 deeper control）；JSON 现在没有 FLOPs / KV，补算并写进 `m1_check.py` 的等预算断言。两种优化器都报告自己的种子 SD。短训练对循环可能有系统性负偏，不能用几千步的结果否定 T37 / T38。

## 6. BLOCKED：需要用户明确授权才做

| 动作 | 来源 | 说明 |
|---|---|---|
| 改 `/etc/modprobe.d/nvidia.conf` 的 `NVreg_RestrictProfilingToAdminUsers=0` / 以 root 跑 ncu | Gemini F1、Phase 0.1 | 改驱动模块参数，属用户划定的红线 |
| GDDR6X 超频、`nvidia-smi -lgc` 锁频 | Gemini F2、Phase 0.2 | 用户红线之内（不改时钟 / 不 `-pl/-lgc`） |
| `unlock_ada_tensor`、`nvdriver`、VMM 驱动补丁、VFIO 测试 | Gemini F3 / F4、Phase 3 | 驱动修改；nvdriver 的 AD10x 路径在其 README 中是“离线 oracle 验证、等待真机测试”（README:60、98 行附近），未在 4090 上证明 |

ncu 相关的问题不用改驱动也能回答大部分：K18 已用“只测时”变体拆开加载与计算；T53 再补边界间隙直方图（nsys，不改权限）。**我不会自己启用这些动作；用户如要开 ncu，需要单独说明范围和回滚方式。**

## 7. 候选登记

| ID | 名称 | 合同 | 上界 / 门 | 最便宜的证伪 | 状态 |
|---|---|---|---|---|---|
| K20 | 三 Q 头共享一次 KV 加载（SIMT 注意力；K18 未执行的 N0 部分） | N0 | plain KV8 128K / 200K 每步 ≤ 0.84 / 1.31 ms（推断，K18 第 1 步旧测）；门：全局 visit ≤ −10% 且整请求超噪声 | 先编译看寄存器 / spill，有 spill 就停；再 t45-diff + 单 kernel nsys，≈ 1–2 h GPU | **CANDIDATE（T53 后首选）** |
| K21 | N0 小项合一次 A/B：SWA 空 split、token 首元素 4 B 拷贝、dp4a 的 magic-number 转 float、scale 对 `cvt e4m3x2` | N0 | 各 < 2%，可能合计可测 | SASS + t45-diff + 1K plain / DSpark 3 次交替 ≈ 1 h；超不出噪声就不合入 | CANDIDATE |
| K22 | prefill：MoE 子块 / 流量（C8）与 K13 余项的注意力流水、INT8 对 FP16 累加（C9） | N0 / N1 | 宽松上界 2K prefill ≤ 11%（C8）；K13 行推断 INT8 把两个 GEMM 加到 2 倍时 +45%，不是预测 | 先看 T53 的 prefill 分 kernel 时间；流水 N0 先做（≈ 45 min），KV8 128K prefill 门 ≥ 2% | CANDIDATE（归 K13 / K22） |
| K23 | 层内融合 / 常驻片段 | N0 | v3.0.43：旧“1.14 µs × kernel 数”作废（主要是跨回放等待）；改为空 kernel 固定成本 × 去掉的 kernel 数 + 回放内间隙，待测 | T53 ⑤ 的空 kernel 链与回放内间隙直方图；单组 ≥ 3% 才立项 | CANDIDATE / HOLD |
| T54 | C1K：草稿与目标共用 Gumbel 噪声（Philox(seed, 位置, id)） | N0 | 单步接受 ≥ (1−TV)/(1+TV)；数值未知 | 零 GPU：读 runs/t50 与 T45 同 prompt 的 k1 输出，再用 dump-verify-logits 一次导出，CPU 算 C1 / C1K / C2 三条曲线；最优 Td 的 Lpos ≥ C1 × 1.05 且 ≥ 2/3 prompt 组为正才写内核。两份旧数据已试（1.21 / 1.25 与 0.91 / 0.83），样本太少，**不足以判断** | CANDIDATE（首选） |
| T55 | 投机策略：补 plain（k = 0）分支、上下文桶、草稿源选择、两草稿状态不共享 | N0 | 选 k 部分 ≤ 2.3%；plain / 草稿源部分待 T53 | 零 GPU 用已有逐轮日志算 oracle；oracle < burst 1.5% 就只做 plain 与草稿源 | CANDIDATE |
| T56 | Prompt Lookup / n-gram 草稿 | N0（greedy / C1） | 只在复制类负载有意义 | 零 GPU：T21 / T25 输出 token 离线匹配；命中轮 ≥ 15% 且命中平均多收 ≥ 1 token | CANDIDATE（先统计） |
| T57 | DFlash2 的 4-bit 草稿头 / shortlist | P / N0 | DFlash2 head 占比**未测**（T53）；DSpark 上界 ≈ 2.4–4% | 先按 T26 方法测 head 占比 ≈ 45 min；< 5% 记 NO_BENEFIT | CANDIDATE（先测占比） |
| T58 | LoopCD-Hidden 的离线 L0 / L1 与 token 级早退的 margin 列 | N2（测量 P） | 现状 R = 2 + DSpark 低于 R = 3 + DSpark；A4 一致率门 0.935 → ≥ 0.967 且 KL ≤ 0.005 | 一次 ls-diag 扩展：L0 dump A4 / A1 的 cur / A_r 全向量（≈ 10 min GPU），L1 的 ω 扫 + margin 列（≈ 20 min）；cos² < 0.25 或 ω* < 0.1 直接转 HOLD | CANDIDATE（测量；改 decode 另判） |
| T52+ | T52 增项：**W33 臂**（3 遍教师 → 3 遍训练）、按题 ≥ 512 的功效（或声明只判方向）、分遍替换诊断、匹配续写长度 | — | 见 loop.md (c) | 写进 LPW03 合同，不增加首轮 GPU 预算；128 题只用来“判方向” | **ADOPT** |
| R4+ | R4-B 必须带固定窗口 W（含 query 自身，cut = pos − W + 1），W ≥ 最大在途行数；PR 51161 的 last_loop 语义依赖 chunk 划分【推断，待最小复现】 | N2 | — | CPU 因果 oracle；8K 内三臂 KL；W ∈ {1, 8, 16} | ADOPT（定义）/ 实验不插队 |
| M1 修正 | §5：数据版本 v2、门幅 hook、AULC 指标、等预算断言 | — | 见 §5 | 先 hook 与 OOD 偏移直方图（1 颗种子 2,500 步） | **ADOPT（本阶段执行）** |
| T53+ | 边界间隙直方图（nsys，不改权限）、prefill 分 kernel 时间、全局 / SWA visit 占比、64K `ASTRAL_ATTN_ROWS` 1 / 4 | — | 只测量 | 同一二进制、同一轮 | **ADOPT（并入 T53）** |
| C2 行 × 头 MMA 注意力（K18 tensor-core 版） | verify 计算约 70%，归零后也只剩 239 µs | N1 | T53 64K–200K verify 全局注意力 ≥ 25% 一轮且 K20 未解决 | — | HOLD |
| C6 / C7 / C10（Q8_0 的 T ≥ 5 INT8 TC；NVFP4 items 的 k16 mma；SQ4 / TFQ3 / GSQ-RCO 重量化）、C12（K6 fragment cache）、squid shortlist、2DSD 调度 oracle、varloop DFlash2 给 A4、top-8 corrector、JetSpec++ 的 J1-R1、token 级早退、TFLT 子步、R13 结构（LoomFormer / MoLT / DCA 训练端）、请求级档位 T33、KV 无损压缩、CompilerKV、Suffix KV | 各见 spec / kernels / loop 的 HOLD 段 | N0–N2 | 重开条件写在各报告 | — | HOLD（待验证） |
| M1 的 LoopCD / DCA / LoopTitan 结论外推 | — | — | — | — | 不外推 |
| REJECT | 单个 k32 s32 累加器做 NVFP4；items 的 grid 72 → 64；去掉 prefill 专家输出 atomicAdd（默认路径已无）；JetSpec++ 双 GPU pipeline；DCA 的推理端深度复用（已测 1.8 / 1.5 / 1.9%，R13 训练端另议）；Q8_0 T = 1–8 统一 TC（K12，NO_BENEFIT） | | | | REJECT |

证伪费用都按“先 CPU / 已有数据、再短 GPU、最后改代码”排序。所有上界都来自 T53 之前的测量，**T53 完成后重算**。

## 8. 仍然不确定的地方

- 2408.07978（C1K 的证明）没有读完，C1K 的 (1−TV)/(1+TV) 只核对了定理式。
- KV、megakernel、CUDA 放置类论文多为部分阅读；T53 以外的相关判断都只到 HOLD。
- K20 的寄存器压力、K21 各小项的实际增益、M1 门幅、A4 的逐遍激活、C1K 的真实接受率：没有测量。
- 两个代理的中断草稿曾被标注“未审”，最终报告已覆盖。**v3.0.43 更正**：原文说我抽查过 Q8_0 的当前路径与 2DSD oid 比对，**没有**，那两项来自 kernels.md / spec.md 的代理结论。我自己核对过的是：SWA 空 split、8 KiB 的 token 拷贝、Policy 没有 plain 分支与 H100 回退、T50 三个均值、T32 记录、unary 的槽位与读出位、NVFP4 items kernel 源码。其余引用行号没有逐条复核；E2（CompilerKV）与 HiPerfCC 的结论只基于命中段落，保持【待验证】。
