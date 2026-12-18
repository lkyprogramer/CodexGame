# Inkling 4090 DCA 深度残差复用探索与实施方案

> **Implementation Plan · 2026-11-29 · Asia/Shanghai · v1.0**
>
> **交给工程 AI：**按 D00—D07 的依赖顺序执行。各任务均包含输入、拟改文件、接口、验收与停止条件；使用现有实验室的执行合同。若环境提供 superpowers:subagent-driven-development 或 superpowers:executing-plans，可逐项执行，但本文件不依赖插件才能理解。
>
> **状态：设计与源码审阅完成；所有新增 GPU 实现、数值一致性和性能实验均为 NOT_RUN。**本次完成了两个仓库的固定快照审计、既有规划去重、原论文复核与 CPU 静态计数。文中的旧 GPU 数据明确标注来源；没有将它们冒充当前提交上的新实测。

**Goal：**在现有 Inkling 2 Mini 三遍推理中，消除同一 token、相同 depth reader 对不变 embedding/prelude 来源的重复计算，验证能否在不改变模型输出与 T45 一致性合同的前提下取得端到端收益。

**Architecture：**首遍沿用现有算式，顺带保存少量标量；后两遍读取这些标量，仍实时计算动态来源、完整 softmax、value 累加和 controller。另设首核心层 controller 前完整 mix 复用作为独立消融。文本 embedding 分数查表仅为有条件的后备分支。

**Tech Stack：**现有 Rust + CUDA 引擎、RTX 4090 sm_89、A1 GGUF、既有 DSpark/DFlash2 与测试工具；离线分析沿用 Python/NumPy。首轮不增加训练框架、通用运行时、模型格式或新的大模型资产。

**Spec：**本文件第 1—12 节为设计与验收规范；第 13—16 节为实施任务、运行合同、排程与交付；第 17—18 节为证据与复算附录。

## 全局约束

- 只新增已审阅范围内尚未展开的具体子实验，归入现有 K3 的残差实现研究；D00—D07 是本文局部编号，不占用或改写正式 T/K/R 任务编号。
- A1 主模型保持三遍；不截断循环，不删 depth source，不改 reader、controller、专家、KV 或 tokenizer。
- 本次交付是方案，不修改代码、不启动用户 GPU 实验、不修改正式任务状态。
- 实施时沿用当前实验室 guard、实验窗口、独立源码目录和单 GPU 串行规则；不修改驱动、时钟、功耗或生产服务配置。
- 所有新增模式默认关闭；关闭时走原入口，GPU 缓冲不分配，原有输出与执行路径保持一致。
- 数值首先追求与同一提交、同一输入、同一路径的关闭模式逐位一致；不能用跨引擎容差替代这一合同。
- 继续执行既有 G2、T20/T25、T45 验收；保留 D 组历史 FAIL，不重写历史结论。
- 沿用 T16/K3 的端到端 +3% 收益门。最多两轮有证据支持的实现调整；不能因候选只有 +1% 而另创低门槛宣告成功。
- 当前既有优先级继续按 T44 → K15 → K13 → K14 → T47 推进；本方案不抢占其 GPU 窗口。

## Review Focus

1. **来源身份迁移：**首核心层 attention 前的 prelude 在 cur 中，之后位于新 bank 行；缓存绑定语义来源，不能绑定一个固定物理地址。
2. **批量候选行：**每个 verify row 有自己的 E/P；拒绝、短尾、不同 k、reset 与复用地址不得读到旧行。
3. **算术身份：**普通 mix 与 fused mix 当前线程数相同，但编译结果仍须逐位核对；不能依据公式或注释宣称相同。
4. **缓存边界：**只复用 score/inverse RMS 或首核心层 gate 前 mix；不能复用动态 softmax 权重、controller 输出或不同 token 的 prelude。
5. **性能归因：**命中次数、被执行的 kernel、真实提交 token 和额外显存必须同时记录；不把局部工作减少当成整机加速。

---

## 1. 结论与建议投入

**值得保留的是一项范围很小的精确复用实验，不是重新建立“残差信息流推理架构”。**

严格对照代码和已有文档后，上一轮提到的通用残差融合、状态缓存、跨遍消息预计算、routing-aware 量化、动态循环与 JEV，基本都有对应实现或计划。其中 T24 已经把跨遍消息优化写到四级方案，不能再换名字重提。

本次仅保留以下三个候选，前两个组成主实验，第三个有单独继续门。

| 候选 | 精确新增内容 | 不重复的理由 | 建议 |
|---|---|---|---|
| **A：固定 depth 来源分数复用** | 首遍缓存同 token 的 E/P 对 28 个 core depth reader 的 score 与逆 RMS；后两遍复用 | T24 缓存的是上一遍 core 消息；这里缓存的是同一 token 永不变的 depth 前缀 | 先做 D00；通过经济性门后实施 |
| **B：首核心层 gate 前 mix 复用** | 首个 core 层的 attention mix(E,P) 只计算一次，后两遍 controller 直接读取保存结果 | 不缓存 controller，也不跳过该层；在核查文档中未见这项合同 | 与 A 独立对照；首版仅 T≤8 |
| **C：文本 embedding 分数表** | 对实际加载后的 embedding，预生成 token ID → 28 个 score + 1 个 inverse RMS | 不改词表、不改 LM head，不是 T26 的草稿 head 筛选 | 低优先，有显存和增量收益门才做 |

**预期判断偏保守。**旧 T42 的 depth mix 已经只占少量执行时间，而 A 只消除其中一部分 score 工作。它很可能达不到现有 +3% 默认路径准入门。因此完整方案必须允许 D00 就得出 NO_BENEFIT；这种结论是有效交付，而非未完成。

若只批准最小预算，建议只执行：

1. 当前提交上的来源不变量与算术身份确认。
2. 一次有明确范围的 profile，以及上界计算。
3. 将结果归档到 K3 的一个具体子候选。

只有这三项提供新证据，才进入 kernel 实现。

## 2. 固定项目基线

### 2.1 本次实际读取的版本

| 对象 | 固定版本 | 作用 |
|---|---|---|
| 引擎 | lkyprogramer/inkling-4090-engine / main / **d1f4012bc1d04ff49139525f77e5fb5b9296877f** | 所有代码推导的依据 |
| 实验室 | lkyprogramer/CodexGame / 4090-report / **f8fbadded9a5a7f6a30b93b804a056f01153efa6** | 去重、状态、阈值与执行计划 |
| 实验室版本 | **v3.0.27** | 任务真源为 07_tasks.md |
| A1 主模型 | Inkling-2-Mini-UD-Q4_K_XL.gguf | 首轮唯一目标模型 |
| A1 SHA256 | e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3 | 与既有验收相同的权重身份 |
| 官方语义辅助参考 | Transformers **518453161921c2e908a64913949dbaaafba64e3e** 的 modeling_inkling2_loop.py | 区分官方数学与引擎实现 |
| T42 旧 profile | 引擎 **df7f95b**，结果保存在上述实验室快照 | 仅作筛选线索，不能当成 T45 后新数据 |

代码提交时间是北京时间 2026-11-28 21:57:56，实验室快照提交时间是 23:17:24。日期不同的旧文档，涉及状态时以当前任务真源和原始结果为准。[E01][P01][P02][P05]

### 2.2 已发生的变化，不能继续沿用旧判断

- **T45 已 PASS。**普通 decode 已走单行 verify 路径；既有 DSpark 固定 k、adaptive 和 DFlash2 的贪心序列逐位一致性已经形成新的回归合同。
- **K12 原设计已 NO_BENEFIT。**不再把“小批 decode 重构”列为本方案前置新任务。
- **T41 已 PASS。**此前判定器负控制与退出码问题已有修复，本次复用其严格判定规则，不再列为新发现。
- **T25 仍是 RUNNING。**长文 E 子项通过，不等于全部 verify 行数、Session 复用和输出模式覆盖已经完成。
- **T43 已 PASS。**不能继续以“DFlash2 尚未接入”设计现有引擎的基线。
- 旧量化文档固定在 d586fec，状态比当前代码早；它仍是去重依据，但不能覆盖新状态。[P02][P03]

### 2.3 必须实地重建的性能基线

本文不把此前的 142、206 或某个混合负载 tok/s 当作统一当前速度。执行 D00 时，按完全相同的二进制、权重、上下文、草稿器、k、tmax 和输入建立 A/B 基线。

特别是 T45 以后 kernel 组合发生变化，旧 mix 时间份额可能升降。不能用旧占比决定新代码必然有收益，也不能据旧占比永久否定所有后续实现。

## 3. 去重与排除清单

“NOT_RUN”不代表可以再次作为新方案提出；它代表已经排期。本表同时排除已有实现、已有计划和已经结案的探索。

| 方向 | 当前依据与状态 | 本方案处理 |
|---|---|---|
| mix + RMSNorm + Q8 融合 | 已有 astral_ink_mix_rms_q8 | 不重复实现 |
| Q/K/V controller 合并 | 已有 ctrl_multi，两次 controller 发射后合并输入 norm | 不重复实现 |
| attention-input 多投影合并 | 已有专用路径 | 不重提通用 QKV fusion |
| 残差 bank 分块工作区 | Scratch 已按 tmax 分配，默认 2048 行 | 不新增永久“Residual State Cache”系统 |
| 上一遍固定消息源逆 RMS | **T24/M1，NOT_RUN** | 完全排除新增 |
| 12 层 × 4 port 的 48 消息批算 | **T24/M2，NOT_RUN** | 完全排除新增 |
| controller 消息半投影提前算 | **T24/M3，NOT_RUN** | 完全排除新增 |
| 两源系数、Gram、双投影重建 | **T24/M4，NOT_RUN** | 完全排除新增 |
| visit/slot/tap/graph 统一身份 | T23，NOT_RUN | 复用未来接口；不要求先做全套才能开展本小实验 |
| 量化误差跨遍放大、异常维度保护 | R8、T39、量化补充已有 | 不列新量化方向 |
| 固定深度/动态循环/JEV | T18、T32–T36、Adaptive 方案已有；LS/AD 效率门未过 | 不重启 |
| 多轮历史消息、专家账本、latent workspace | R11–R13、T37–T40 已覆盖 | 不换名提出新 memory 架构 |
| KV8/KV4、新权重格式 | T44、量化实施与 Gemini 补充已有 | 维持原线 |
| MoE 小批、prefill、流水和 merge | K13–K15、MTB 等已有 | 仅作为优先级比较 |
| 草稿 head 低位筛选 | T26，NO_BENEFIT | 不重启 |
| coda prefill 尾裁剪 | T27，NO_BENEFIT | 不重启 |
| 远历史 token 块稀疏 | T28，NO_BENEFIT | 不以 DCA 稀疏历史为理由重启 |
| GPU 连续生成/条件图 | T30，DEFERRED，主机暴露时间约 0.3% | 不列 P0 |
| 循环深度自推测 | T34，NO_BENEFIT | 不重启 |
| 服务协议/Unsloth 思考模式 | Unsloth 补充已提出 | 不混入残差实验 |

去重覆盖当前实验室、方案 10/11/13、Adaptive、Mirage/TileLang/Basalt、量化评估与实施、Gemini 和 Unsloth 补充；另外比对了此前保存的七份文档。Adaptive 的仓库版有追加现场核实章节，实际采用仓库更新版。其他部分差异主要是末尾空行。[P02][P04][P07][P08][P09][P10][P11][P12]

**新增性的准确说法：**在以上核查范围内，未发现 A、B、C 的明确实施合同。K3 本身是宽泛的残差融合/优化方向，因此本文件把它们作为 K3 的具体增量，而不宣称新的算法发明或新的顶层研究项目。

## 4. 从 DCA 能借鉴什么

Google 文章的启发在于把残差看成可选择的历史读取。DCA 原论文的 GRN-v3 使用静态分量加输入相关 ReLU 分量，并独立构造 Q/K/V；它不是 Inkling 当前 softmax depth mix 的原样实现。3× 描述达到相同质量的训练时间；2-DCA 的延迟对照是完整 24-DCA，且属于训练时定义的结构，不是给现有权重运行时删除来源的许可。[S01][S02]

原始 AttnRes 使用固定可学习 pseudo-query，key 归一化而 value 保留原向量；Inkling 的 depth mix 则对来源归一化后同时用于 score 和 value。因此迁移 AttnRes 实现时不能直接复制 value 公式。Moonshot 原论文已经给出两阶段推理与 online-softmax 合并，本方案不把这项既有方法说成新发现。[S03][S04][S05]

对于当前引擎，最有实际意义的推导是：

> **reader 固定，而某些来源在同一 token 的多遍计算中也固定，那么这些 reader-source 对的计算可以做精确记忆化。**

这项推导只涉及已计算值的复用。它不证明模型需要更少循环，也不证明可以丢掉小 attention 权重的来源。

## 5. 当前真实数据流与缓存边界

### 5.1 三类状态必须分清

| 状态 | 在一次 forward 内是否跨遍不变 | 本轮是否可缓存 |
|---|---|---|
| E：当前 token 经现有 embedding 解码和 tok_norm 后的向量 | 是 | A 缓存其 score/inverse；C 可进一步按 token ID 查表 |
| P：当前 token 的 prelude 输出 | 是，每遍重新从 P 开始 | A 缓存 score/inverse；B 缓存基于 E/P 的首个 mix |
| 本遍 core block 累加值和当前 cur | 一般不是 | 仍实时计算 |
| 上一遍的 core 消息 bank/bank_out | 当前遍内固定，下一遍变化 | 属于 T24，本文不修改 |
| KV/conv 历史 | 按执行 slot 独立、随 token 变化 | 本文不缓存或共享 |
| controller 后 Q/K/V/FFN 输入 | 随消息和门变化 | 不复用 |

代码依据是 forward 中 prelude 保存与每遍恢复、layer 中 block 边界写入，以及 mix/controller 的执行顺序。[E02][E03]

### 5.2 物理 bank 行会变化，语义来源不变

以标准 A1、0-based 物理层号表示：

| 时点 | E | P | 其他来源 |
|---|---|---|---|
| prelude 完成 | bank 行 0 | cur，另有 prelude 副本 | 无 core 来源 |
| 第 1 遍 ip=6 attention mix | bank 行 0 | cur | 无 |
| 第 1 遍 ip=6 FFN 及后续 | bank 行 0 | 新写入 bank 行 1 | 本遍动态 cur / core block |
| 第 2 遍 ip=6 attention mix | bank 行 0 | 恢复后的 cur | 无 |
| 第 2 遍 ip=6 FFN 及后续 | bank 行 0 | 新写入 bank 行 3 | 本遍动态来源 |
| 第 3 遍 ip=6 FFN 及后续 | bank 行 0 | 新写入 bank 行 5 | 本遍动态来源 |

行号是该固定结构下的结果，工程实现应从实际 blocks/边界建立映射，不能把 1/3/5 当作所有配置的通用合同。prelude 的这些复制都是 F32 直接拷贝；不经过新的算术变换。[E02]

**禁止只按指针缓存。**P 内容相同，但 bank 地址不同；相反，scratch 地址相同也可能已装入另一 token 或另一批次。

### 5.3 28 个 depth reader 与 48 个 message reader

core 是物理层 [6,18)，其中全局层为 11、17：

- 10 个 SWA 层：attention 只有一个 depth query，另有一个 FFN query。
- 2 个全局层：attention 有 Q/K/V 三个 depth query，另有一个 FFN query。

所以：

$$
N_{\mathrm{reader}}=10\times2+2\times4=28.
$$

T24 的 48 是 12 层 × Q/K/V/FFN 四个跨遍 message reader，属于另一条读取路径。SWA 的 depth mix 最初共用，不妨碍 controller 后的 Q/K/V 分化。[E02][E06]

### 5.4 真实数值类型与工作区

当前 bank/cur/mixed 是 F32。D=2304 时一个向量是 9 KiB，不是 4.5 KiB。默认 tmax=2048、bank_rows=10 的 bank 为 180 MiB，已经有按块复用的生命周期；它不是随完整历史 token 永久增长的 KV cache。[E02]

上一轮按 BF16 计算残差状态的预算不能直接用于当前引擎。本文所有新增预算都按实际 F32 计算。

## 6. 候选 A：固定来源 score 与 inverse RMS 复用

### 6.1 严格沿用现有数学

对某个来源向量 $v_s$、固定 reader $q_j$：

$$
r_s=\operatorname{rsqrt}\!\left(\frac{1}{D}\sum_i v_{s,i}^2+10^{-6}\right),
$$

$$
a_{j,s}=\left(\sum_i v_{s,i}q_{j,i}\right)r_s/\sqrt D,
\qquad
\alpha_{j,s}=\operatorname{softmax}_{s}(a_{j,s}),
$$

$$
x_{j,i}=\sum_s(\alpha_{j,s}r_s)v_{s,i}.
$$

最后一式对应现有 kernel 把逆 RMS 折进系数，再按原 source 顺序执行 FMA。实现必须沿用原来的元素分组、归约和 FMA 顺序，而不是把上式换成任意等价表达式。[E03]

E 与 P 在三遍中相同，q 也是同一个物理层的同一 reader，因此其 $a_{j,s}$ 与 $r_s$ 可以复用。

**不能缓存 $\alpha$。**其他来源会改变 softmax 的分母和最大值，即使 E/P 的 score 固定，其最终权重仍可能改变。

### 6.2 最小实现

首遍执行原 mix 或 fused mix 时，在已经得到 score 与 inverse RMS 的位置写出：

~~~text
cache[token_row][reader_id][source_id: E|P][score|inverse_rms]
~~~

后两遍：

1. 对 E/P，读取缓存标量，跳过这两个来源的平方和与 dot 计算。
2. 对其他来源，照常加载、平方和、dot。
3. 对全部来源重新执行原 softmax。
4. 对全部来源执行原顺序的 value FMA。
5. fused 路径继续原输出 RMS/Q8；普通路径继续原 controller。

不额外发射“先算全部缓存”的 kernel。首遍本来就需要算这些值，缓存写出应与该工作同次完成。

首版不共享不同 reader 的 inverse RMS，即便数学上它相同。保留冗余标量能简化读取与位等价验证；跨 reader 归约合并可留给已有 K3/T24 的后续实现，不夹带进本改动。

### 6.3 精确工作量

标准 A1 每遍 core 的 source-score 计数为：

| 物理层 | attention query 数 | attention source 数 | FFN source 数 | 总 source-score |
|---|---:|---:|---:|---:|
| 6 | 1 | 2 | 3 | 5 |
| 7–10，每层 | 1 | 3 | 3 | 6 |
| 11 | 3 | 3 | 3 | 12 |
| 12 | 1 | 3 | 4 | 7 |
| 13–16，每层 | 1 | 4 | 4 | 8 |
| 17 | 3 | 4 | 4 | 16 |
| **合计** | **16 个 attention + 12 个 FFN reader** | — | — | **96** |

其中每遍有 28×2=56 个固定来源对，40 个动态来源对。三遍：

$$
C_{\mathrm{base}}=3\times96=288,
\quad
C_A=96+2\times40=176.
$$

减少 112 个 source-score 计算，即 **core score 阶段这项计数的 38.89%**。它不是整个 mix 的 38.89%，更不是整个模型的 38.89%。

score 阶段名义少读：

$$
112\times2304\times4=1,032,192\text{ bytes/token}=1008\text{ KiB/token}.
$$

这些数据可能大量来自 L2；value 阶段还会读取同样来源，因此不能把 1008 KiB 直接除以显存峰值带宽预测提速。

### 6.4 容量与命中合同

$$
B_A=28\times2\times2\times4\times T=448T\text{ bytes}.
$$

| T | 标量缓存 |
|---:|---:|
| 1 | 448 B |
| 8 | 3.5 KiB |
| 512 | 224 KiB |
| 2048 | 896 KiB |

此表表示有效 T 行的工作集。实际 Session 按 tmax 一次预分配：默认 tmax=2048 时驻留896 KiB，即使当前只decode一行，也不是只分配448 B。不在每个token或forward内申请/释放显存。

标准 A1、R=3、scores 模式每个有效 token 必须出现：

- 首遍写入 56 个 source pair；
- 后两遍合计命中 112 个 source pair；
- 动态来源照常计算；
- 跨遍 message mix 的缓存命中数为 0。

若实际执行的计数不符，先修映射或明确 fallback；不能只看最终 logits 通过便判该优化已经命中。

## 7. 候选 B：首核心层 gate 前完整 mix 复用

### 7.1 不变量

每遍开始都恢复相同 P，ip=6 的 attention depth mix 只读 E、P 和同一个 reader，因此其输出 $x_{\mathrm{entry}}$ 在实数数学上完全相同。

当前第一遍 fused mix 已写出 raw mixed 到 scratch，所以存在可捕获的实际 F32 输出。后续 scratch 会被其他层覆盖，必须另存一个独立缓冲。[E02][E03]

第二、三遍仍然计算各自的上一遍消息，仍运行原 controller：

$$
x'=(x-\tanh(f)\odot x)+\tanh(g)\odot m.
$$

只把其中的 x 换成保存的同值向量；m、f、g 和所有后续路径都不缓存。

### 7.2 实现边界

- 仅标准配置的第一个 core attention reader。
- 首版仅 ntok≤8，覆盖 decode 和当前 verify。
- 第一遍保存 raw mixed；第二、三遍把 controller 的输入视图指向保存缓冲。
- 优先直接读视图，不先把缓冲复制回 s.mixed。
- SWA 下 x_stride=D；不能误用三 query 布局。
- 不用于 ip=6 的 FFN；FFN 前已有本遍 attention 和 controller 的影响。
- 不用于 ip=12；其本遍 block2 来源已经随循环改变。
- 不缓存 controller 后的输入、Q/K/V、attention 输出或 conv 状态。

第一版可以先用一次 D2D 保存验证接线，再单独对照“在已有输出写入处追加保存”的版本。不能同时改保存方式与其他 kernel 算术后把收益混在一起。

### 7.3 容量与组合计数

$$
B_B=2304\times4\times T=9216T\text{ bytes}.
$$

T≤8 固定缓冲最大 72 KiB；若直接按 tmax=2048 分配则是 18 MiB，本轮不默认采用后者。

单独 B 在三遍中省两次首 core attention mix。与 A 同开时，原本属于这两次 mix 的四个标量命中不再执行，因此：

- 标量命中 **108 次/token**；
- 完整 entry mix 复用 **2 次/token**。

上述组合计数仅适用于 B 实际启用的 T≤8。首版回退规则固定为：

| 模式 | T≤8：scalar命中 / entry复用 | T>8：scalar命中 / entry复用 |
|---|---:|---:|
| off | 0 / 0 | 0 / 0 |
| scores | 112 / 0 | 112 / 0 |
| entry | 0 / 2 | 0 / 0，回退原路径 |
| scores_entry | 108 / 2 | 112 / 0，仅B回退，保留A |

这些都是标准A1、R=3下的每token计数。回退必须写明原因；不允许T>8时误把整个scores_entry关闭，也不能把B省量全部额外加在A上。

## 8. 候选 C：文本 embedding 分数查表

### 8.1 只在经济性门通过后启动

A 已把每个 E reader 的计算从每 token 三次降为一次。C 进一步把剩下的一次搬到模型加载或离线生成阶段。

对每个实际 embedding 行，保存：

~~~text
table[token_id][28 core reader scores + 1 shared depth inverse_rms]
~~~

这里最后一项是 **depth mix 对实际 E 的 inverse RMS**，不是 embedding 的 tok_norm 内部 inverse RMS。二者之间还有 learned norm weight 等变换，不能混用。

不包括 final output reader，不改变 tokenizer、有效词表、LM head 或采样。

**共享inverse的附加证明门：**建表前逐位验证28个reader在所有支持算术身份下，对同一实际E得到相同inverse RMS。若不一致，C回退或停止；不自动增加列数、不顺手统一归约树、不放宽位等价门。负控制必须包含“score列正确，但inverse来自错误epsilon、错误归约路径或token_norm内部值”的表。

### 8.2 预算与额外收益

表行数以实际 embedding tensor 的 n 为准。当前标准资产 padded 行数是 201024；有效词表 200058 是另一概念。[P06]

$$
B_C=201024\times29\times4=23,318,784\text{ bytes}=22.2385\text{ MiB}.
$$

若按当前 8 个全局 visit 的 FP16 KV 斜率 32 KiB/token，仅这张表约占 711.63 个 token 的容量，另有分配对齐和生成暂存。不能把它当作扩大上下文的优化。

**在 A 之上的边际工作减少只有 28 个 E-score/token：176→148。**不能把 A 的 112 和 C 独立运行时的 84 相加；其中后两遍的 E 计算已被 A 消除了。

### 8.3 生成与身份

必须使用当前实际加载的 embedding 解码、tok_norm 与 depth-score 算法产生表值。不能从 BF16 原始模型算表，再用于 Q8_0 embedding 的 A1。

表头至少包含：

~~~text
format_version
embedding_codes_and_scales_sha256
tok_norm_sha256
core_readers_sha256
embedding_rows / effective_vocab / hidden_dim
tok_norm_eps / depth_norm_eps
arithmetic_signature / sm_arch
table_body_sha256
~~~

生成器按小批 token ID 调用与目标模型一致的算术；预先冻结全表逐位核对或分块完整核对规则。新 dtype、模型权重、reader、kernel 编译身份或设备算术变化，必须重新生成或直接回退。

以下情形不命中：inputs_embeds、图像/软提示替换后的 embedding、运行时 embedding/reader adapter、token ID 越界、表不完整或 hash 不符。

**C 的唯一继续门：**C的对照基线是已经通过验收并固定的A/B配置，C的边际吞吐仍独立要求≥3%，按第11.4节同一统计规则判断；最终组合对off的总收益另报，不能用A/B已有收益替C过门。若尚无通过验收的A/B配置，C保持DEFERRED。先测该基线剩余E-score的可消除时间与查表成本，连保守上界也不能支持C独立过门，或长上下文容量优先场景无法承担新增显存，就不生成全表。按当前成本线索，C大概率只会停留在上界评估。

## 9. 数值正确性与算术身份

### 9.1 不能被过期注释误导

CUDA 源码注释曾写 mix 使用 256 threads，但当前 Rust launcher 实际使用：

~~~text
mix:          block.x = next_multiple_of_32(D / 4)
mix_rms_q8:   block.x = D / 4
~~~

D=2304 时两者都是 **576 threads、18 warps**。两段 score 源码的 float4 分组、warp_sum、warp 间累加和 score 缩放形式相同。[E03][E04]

这为首遍 fused 输出供后遍 plain 使用提供了基础，但还不是实测位等价证据。编译器的寄存器分配、重关联或将寄存器值写入缓存的过程都应核实。

### 9.2 第一层门：只读观测

新增观测必须与 s.dbg 分开。当前开启 s.dbg 会关闭某些融合，从而改变被观察的路径；直接打开旧 debug 然后证明两种路径一致，会遗漏实际生产 kernel。

建议新增只写出选定统计量的诊断入口，保持原融合选择不变，捕获：

~~~text
forward_id, token_row, physical_layer, port, pass,
source_kind, bank_row_or_cur, arithmetic_signature,
inverse_rms_bits, score_bits, mixed_bits
~~~

先证明诊断开关不改变最终输出，再比较相同 E/P 在三遍的统计量，以及首 core raw mix 的全部元素。

生产测时关闭诊断、计数原子操作和张量导出。profile 只用于定位，墙钟统计使用无插桩二进制/模式。

### 9.3 不一致时如何处理

按以下顺序诊断，不放宽阈值：

1. 核对来源、reader、row、RMS epsilon 与 score 缩放。
2. 核对物理行迁移，尤其 ip=6 attention 的 P 来自 cur。
3. 核对 launcher 的实际 block、编译选项和指令计算顺序。
4. 核对缓存是否被其他层、下一批次或 graph replay 覆盖。
5. 若确有原路径间算术差异，首版不自动退化，A/B当前臂停止。第二遍写、第三遍读只能作为另一项尚未实施的变体；其省量为56次/token，需重新定义populate/reuse策略、计数、接口及收益门。B也不能在位差未解决时继续复用首遍输出。
6. 不把“统一归约树”偷偷纳入缓存补丁；若需要这一改造，作为独立数值变化候选，重新走既有 G2/T45 合同。

无法在两轮内保持严格要求，当前精确缓存路线记 FAIL 或 NO_BENEFIT；不能改称“基本无损”后默认开启。

### 9.4 正确性验证必须同时看局部与全局

局部完整比较包括：

- 56 个首遍固定 pair 的 score/inverse bits；
- 后两遍同 pair 的缓存值；
- 所有 mix 输出，含普通与 fused 输出；
- fused 输出的 normed、Q8 codes、scales 与 half 平面；
- controller 输入、输出；
- 受影响层的 router IDs/weights；
- 最终 logits 与 token 序列。

跨引擎保留现有 G2/num-3/num-4L；同引擎新旧路径另外要求逐位一致。两种门不能互相代替。

## 10. 缓存生命周期与推测解码

### 10.1 最小生命周期

A/B 的缓存只属于 **一次 forward 的当前有效 token rows**：

1. embedding/prelude 正常产生；
2. 第一遍填充本次 rows；
3. 同次 forward 的后两遍消费；
4. forward 结束后，其内容不再有跨调用意义。

它不是模型 KV，不属于已提交前缀，不需要随接受长度持久保存。下一次 forward 必须重新填充所有将读取的 rows。

首版不支持从第二遍中途恢复、部分 core replay 或读取跨 forward 旧缓存。未来若 T34 等新增这种执行模式，默认 fallback，不能延长缓存生命周期来迁就它。

### 10.2 图执行

graph 捕获时保存的是固定设备地址和静态动作；每次 replay 都必须包含本次首遍的缓存写入，再执行后遍读取。

- 同 stream 顺序作为生产者/消费者依赖。
- 不依赖 host 每层同步、不新增设备到主机读回。
- 多 stream/多 Session 不共享可变 A/B 缓冲。
- 模式、容量、模型身份和算术身份进入 graph/session 配置。
- 切换模式重建 Session/graph；不在已有 graph 下热切环境变量。
- 诊断版可使用 generation/valid-row 标记证明无旧读，生产版不要求额外计数 kernel。

已有 T23 的完整 visit plan 不应被本小优化重新实现。这里只建立必要的局部 reader/source 映射；T23 未来提供正式接口时再接入。

### 10.3 verify、拒绝与 reset

测试必须覆盖：

- k=1/3/6、adaptive 和 DFlash2 k=7；
- 1—8 个有效输入行，以及更大 prefill 的形状；
- 全拒绝、部分接受、全接受；
- 长候选轮之后接短候选轮；
- 未使用 tail 预填不同哨兵；
- 同 Session A→reset→B→reset→A；
- prefill→decode→verify 转换；
- 容量边缘和 EOS/取消后的下一请求。

每个 row 的 P 依赖该 row 的实际 prefix，不能因为 token ID 相同而跨 row 合并。C 只可共享 E 的静态表，A/B 的 P 不受此例外影响。

## 11. 性能上界与停止规则

### 11.1 已核实的旧 profile

T42 的旧 df7f95b、1K plain decode 记录：[P05]

| 项 | 时间 |
|---|---:|
| 每步 GPU busy | 7.168 ms |
| 每步 GPU span | 8.082 ms |
| 所有 mix 相关 kernel | 441.3 μs |
| 四 query 跨遍 message mix，属 T24 | 61.9 μs |
| 剩余 depth mix，包括其 fused 后处理 | 379.4 μs |

379.4/8082≈4.69% 是该旧 profile 中 depth mix 的 span 份额。假设其余计算、并发关系与缓存行为不变，若把这些 kernel 完全变为零成本，Amdahl筛选模型的吞吐倍数上界约为：

$$
S_{\mathrm{all\ depth}}=\frac{1}{1-379.4/8082}\approx1.0493.
$$

但 A 只减少部分 score，不删除 value、controller、绝大多数 launch，甚至 379.4 μs 中还包含 fused RMS/Q8。因此约 +4.93% 只是“不可能实现的全部删除”上界，不是本候选预测。

A 的 38.89% 工作计数也不能直接乘 4.69% 当成严格时间上界；不同 kernel 的固定成本、访存命中和占用率并不线性。若做比例估算，只能标成乐观筛选模型。

### 11.2 D00 的上界需要当前数据

对每个关心的负载桶，记录：

- 当前端到端基线 $T_0$；
- 受影响 depth kernel 的时间；
- 其中固定来源 score 所占可移除部分；
- B 首层两个 mix 的时间及新增保存/读取成本；
- 新 cache 读写与寄存器占用成本；
- DSpark/DFlash2 中草稿、verify、commit 的完整轮次时间。

无合法分项计时时，可在独立重放 microbench 中使用“score 预先给定”作为零成本 oracle。但必须包含获得缓存的首遍成本、保持输出工作、使用真实 shape；oracle 只作可消除时间的乐观估计，不能作为可交付吞吐。

### 11.3 3% 门的换算

要求吞吐至少 +3%，等价于总时间至少减少：

$$
\Delta T_{\min}=T_0(1-1/1.03)\approx2.9126\%T_0.
$$

对测量上界要同时给出重复运行的区间和模型假设；使用可节省时间区间的保守上端作判断。若该上端仍小于 $\Delta T_{\min}$，无需开发完整集成。区间跨门、归因无法约束或只有单次oracle估值时，记BLOCKED/证据不足；不能把噪声中的点估计当作严格证明。结论写为：

~~~text
status: NO_BENEFIT
stage: upper_bound
reason: cannot_meet_existing_end_to_end_gate
~~~

若测量不完整，只能 BLOCKED，不能把未知写成 NO_BENEFIT。

### 11.4 正式性能准入

沿用 G3 的 32 个 prompt、每种配置 5 次、丢弃 warm-up、case 等权配对统计；新增形状桶单独报告。[P03]

本方案为小收益候选提出更明确的验收记录，执行前冻结：

- 预先指定主负载stratum，沿用paired_stats.py的case等权log-effect口径，要求gmean_speedup≥1.03；
- 倍率置信区间要求speedup_ci95[0]>1.0，而不是>0；原始median可以报告，但不与几何均值判定混用；
- 至少30个独立case才有该helper的置信区间，5次重复不等于5倍独立case。少于30个的形状桶只能描述，不作为正式准入；其结论保持BLOCKED或仅作诊断；
- 每个stratum分别调用统计工具，不把它拒绝的mixed strata硬拼成一张CSV。固定主stratum后，不根据候选结果改挑获胜桶；
- 预先列明的关键路径中，TTFT 和 ITL p95 不得回退超过2%；
- 不能靠减少实际输出数、改变 EOS、关闭草稿或改变 k 获得表面收益；
- 若仅某个形状通过，只能对该预先声明的形状启用，不做全局默认；
- 新增缓冲若使该形状的现有承诺容量 OOM，必须回退或判不准入。

上面关于区间和 p95 的值是本方案建议的新实验规则，不冒充已批准的历史阈值；既有 G2/num-3/num-4L 与 +3% 门不变。实施时在观察候选结果前写入冻结规则。

### 11.5 资源停止条件

出现以下任一情况立即停止当前臂：

- 不可解释的 score/mixed/最终 logits 位差；
- cache 读到未填行、不同 token 或不同前缀状态；
- 同引擎新旧路径 token SHA 不同；
- 缓存命中与预定语义计数不符；
- 构建后 off 模式出现新开销或变化；
- 两轮有 profile 支持的调整后仍未达既有收益门；
- 显存增量不符合预算，或只靠挤掉长上下文容量取得微小速度收益；
- 实验室现有 guard 或窗口约束触发停止。

## 12. 备选方案为何不进入本轮

### 12.1 完整两阶段向量摘要

对固定来源先保存 $(m,Z,U)$，再与 live cur 合并，实数上可行；Moonshot 已提出这一思路。它改变求和分组，且需要每个 reader 的高维 U。[S04]

以 core 每 block 14 个 reader、D=2304、F32 计算，摘要向量约126 KiB/token；同时保留两个 core block 约252 KiB/token，tile128 就是31.5 MiB。对于当前只有少数来源的模型，额外写回与加载可能抵消收益。

因此它仅作为 D00 显示标量复用不足、但固定来源 value 读取确有显著成本时的后续证据方向；本轮不实现，不与 A 的严格位等价承诺混在一起。

### 12.2 静态/动态裁剪 depth 来源

DCA 的 k 设置不是训练后直接剪枝保证。Inkling 的来源本就很少，剪一个可能伤到关键信息；动态 top-k 又增加评分与控制成本。与已有 R11、T47 等研究相邻，本轮不投入训练或蒸馏。

### 12.3 在 producer 中提前算后继 score

将最终写回的 cur 同时用于计算未来 reader score，可能减少一次扫描，但不是自动减少 dot 数量；还必须匹配实际存储值的舍入、conv 边界和下一个消费者。该路线会触碰已有 K14 等 producer 融合，本轮不叠加。

### 12.4 一次加载所有状态到 shared memory

小工作集不等于可以跨 kernel 永久驻留。不同 CTA/kernel 的寄存器和 shared memory 生命周期不能混用；L2 命中也不是持久驻留保证。更大的常驻执行单元属于已有 MTB/K17 方向，本轮不重开。

---

## 13. 拟改文件与接口

以下全是 **拟新增或拟修改**，当前仓库尚不存在这些新接口或开关。

### 13.1 文件地图

| 文件 | 动作 | 责任 |
|---|---|---|
| crates/model/src/inkling.rs | 修改 | Scratch 可选 cache，forward 生命周期，首 core 输入视图接入 |
| crates/model/src/inkling/depth_reuse.rs | NEW | 模式解析、28 reader 映射、语义来源与支持条件 |
| crates/kernels/src/inkling.rs | 修改 | 新 cache kernel launcher 与参数校验 |
| crates/kernels-src/cu/inkling.cu | 修改 | 保留原入口；新增保存/复用分支的候选入口 |
| crates/testing/src/selftest.rs | 修改 | 局部 score/mix/量化平面对拍 |
| crates/cli/src/main.rs | 修改 | 诊断与微基准入口的显式分派 |
| bench/depth_reuse/plan.py | NEW | 静态 reader/source 计数、预算、manifest |
| bench/depth_reuse/run.py | NEW | 复用现有命令完成分阶段采集，不覆盖旧结果 |
| bench/depth_reuse/judge.py | NEW | 完整性、bit parity、命中、收益与预算综合判定 |
| bench/depth_reuse/test_judge.py | NEW | 负控制、缺项与退出码测试 |
| docs/configuration/environment_variables.md | 修改 | 新模式与 fallback 说明 |
| docs/benchmarks/inkling2_mini_rtx4090.md | 只在实测后修改 | 结果、适用桶与 no-go 条件 |
| 实验室 K3 的附加记录 | 只在执行后追加 | 不改旧任务结论，不预先写 PASS |

C 的 builder/加载文件只有 D06 获准后创建；不提前搭建通用派生缓存管理框架。

### 13.2 建议模式

拟新增环境变量：

~~~text
ASTRAL_DEPTH_REUSE=off|scores|entry|scores_entry
~~~

默认 off。启动时解析一次，写入 Session 和 graph 身份；非法值返回配置错误，不能静默当成 off。

C 若进入实施，单独采用可选 table 参数及独立身份，不在本阶段预设一个含义模糊的 all 模式。

### 13.3 局部类型合同

~~~rust
// NEW：具体buffer/view类型沿用现有Dev/DevMut，不改通用运行时。
enum DepthReuseMode { Off, Scores, Entry, ScoresEntry }
enum FixedDepthSource { Embedding, Prelude }
enum CacheAction { Disabled, Populate, Reuse }
enum DepthPort { AttnShared, AttnQ, AttnK, AttnV, Ffn }

struct DepthReader {
    physical_layer: usize,
    port: DepthPort,
    reader_id: u32,
}

struct DepthReusePlan {
    readers: Vec<DepthReader>,
    dim: usize,
    core_start: usize,
    core_end: usize,
    block_size: usize,
    arithmetic_signature: [u8; 32],
}

struct DepthScoreCell {
    score: f32,
    inverse_rms: f32,
}
~~~

GPU ABI 的 DepthScoreCell 要固定8字节并有布局断言；表的 source 维度固定为 E/P 两项。reader_id 由加载后的 query 数构建，不能从 QKV controller 数量推断。

内部函数的建议合同：

~~~text
build_depth_reuse_plan(weights) -> Result<DepthReusePlan>
resolve_fixed_sources(plan, physical_layer, port, blocks, boundary)
    -> Result<[SourceLocation; 2]>
score_cache_offset(token_row, reader_id, source_id, reader_count) -> usize
select_cache_action(mode, pass_index, supported_shape) -> CacheAction
~~~

SourceLocation 为 BankRow(row) 或 Current。首版不支持不满足已验证结构的模型：报告具体 fallback 原因，并走原 kernel。对“原本应支持但映射错误”的情况报错，不悄悄降低命中掩盖缺陷。

### 13.4 CUDA 修改原则

- 原 astral_ink_mix 与 astral_ink_mix_rms_q8 入口保持原逻辑，off 仍使用它们。
- 新入口使用相同 score 表达式、block 形状、softmax 与 value FMA。
- Populate 在原 score 已算出后追加缓存写出。
- Reuse 仅跳过两个来源的 ss/dot，所有线程仍按原规则参与同步和归约。
- 对小数据，减少算术未必减少时间；必须看 register 数、local-memory spill、占用率与实际 kernel 时间。
- B 的读取视图与 A 的缓存分开，便于独立编译与消融。
- 不将新的 log-sum-exp 摘要、FP16 缓存、FP8 或近似数学夹带进精确缓存实现。

## 14. 可由 AI 顺序执行的任务

### D00：冻结身份、去重与当前收益上界

**输入：**本文件、两个仓库实际 HEAD、A1 资产、当前 K3/T44 状态。

**文件：**NEW bench/depth_reuse/plan.py；输出到独立 runs/depth_reuse 目录。

**接口：**生成 manifest.json、source_pairs.json、budget.json、baseline_profile.json、gate.json。

- [ ] 核对实际 HEAD 与本文快照；有变化时只阅读相关 diff，更新身份，不自动套旧行号。
- [ ] 再查任务真源是否已新增等价候选；如已覆盖，标记 duplicate 并停止重复实现。
- [ ] 根据实际配置列出28个reader、96/56 source pair计数；把全部列表写入清单。
- [ ] 固定 off 二进制、权重、模型配置、草稿器、tmax、capacity、输入和编译选项。
- [ ] 复用 T42 方法，对 plain decode、verify、DSpark/DFlash2、prefill 选定桶重做最小 profile。
- [ ] 估算 A/B 的合法可消除时间与显存；不得把全部 depth mix 时间直接当 A 收益。
- [ ] 在候选实现之前冻结 G2、3%准入、辅助区间/p95、窗口与预算规则。
- [ ] 输出继续/停止结论。上界不足即 NO_BENEFIT；缺数据为 BLOCKED。

**必要测试：**静态计数错误、缺少基线kernel/shape实际执行证据、空profile必须非零退出；不得给PASS。D00只要求潜在复用计数，不要求尚未实现的cache命中；真实populate/hit计数从D02开始要求，避免前置依赖循环。

**验收：**任何人仅凭清单可复算是否值得进入 D01。D00 通过表示值得继续，不表示加速成立。

### D01：证明可缓存值与局部来源映射

**文件：**NEW depth_reuse.rs；既有 mix 的独立只读统计出口；测试扩展。

**输入：**D00的 frozen manifest。**输出：**invariants.jsonl 与 bit_parity.json。

- [ ] 先写 reader map 与 source migration 的 CPU 测试，包含 ip=6 attention 的 P=cur、FFN 后 P=bank、跨遍新行。
- [ ] 为真实mix添加保持融合开关不变的统计导出，不使用会关闭融合的 s.dbg 作为唯一证据。
- [ ] 同一输入下对比观测开/关的 logits，证明观测不改变结果。
- [ ] 在 T=1、3、8、512、2048 的合法实际路径抽样 E/P，逐位比较三遍score/inverse。
- [ ] 完整比较首 core raw mixed 的D个元素，不以sum或首尾采样代替。
- [ ] 加入故意错误来源、旧token、错reader、错eps的负控制。
- [ ] 若 fused/plain 不能逐位对应，依第9.3节诊断；不能直接进入缓存实现。

**验收：**支持形状有完整证据；不支持形状有显式fallback；所有负控制都失败。

### D02：实现 A 的最小标量缓存

**文件：**inkling.rs、depth_reuse.rs、kernel wrapper、CUDA候选入口、selftest。

**输入：**D01验证的来源与算术身份。**输出：**scores 模式。

- [ ] 写 Populate→Reuse 的局部对拍测试，再运行确认新功能未实现时测试失败。
- [ ] 加入可选448T字节缓冲；off不分配。
- [ ] 首遍在原score已计算的位置写缓存，后两遍复用。
- [ ] 保留所有动态来源、softmax、value FMA、controller与后续norm。
- [ ] 检查有效row、reader、source维度及stride。
- [ ] 验证每token 56写入/112命中；逐位比较所有局部输出与Q8平面。
- [ ] 运行一次局部microbench，记录首遍新增代价和两次后遍节省，不能只报告后两遍速度。
- [ ] 将该实现保存为一个独立提交；此处不自动推送。

**验收：**候选与off局部逐位相同；无额外缓存准备kernel；无新host同步；容量符合预算。

### D03：实现 B 的首 core 输出复用

**文件：**inkling.rs/候选输出接口/selftest。

**输入：**D01的entry不变量。**输出：**entry 与 scores_entry 模式。

- [ ] 建立只缓存ip=6 attention且controller仍执行的测试。
- [ ] 分配最多8行raw mix缓冲；T>8走明确fallback。
- [ ] 第一遍保存raw mixed，后两遍controller直接用保存视图，保持SWA stride=D。
- [ ] 对照一次D2D保存与融合写出方式，分开计时，不把两种都算成两轮以外的无上限调参。
- [ ] 覆盖后续层覆写s.mixed、第二/三遍消息变化以及同tokenID不同prefix。
- [ ] combined模式在T≤8验证108次scalar命中+2次entry复用；T>8验证112次scalar命中+0次entry，B单独模式回退off。
- [ ] 将B与A分开提交，保持可独立回滚。

**验收：**A/B单独和组合四臂均能解释其计数与成本；B没有跳过controller或改变MoE输入。

### D04：集成图、状态与T45回归

**文件：**Session/graph配置、bench/depth_reuse/run.py、judge.py、test_judge.py。

**输入：**off/scores/entry/scores_entry四臂。**输出：**完整数值证据与状态判定。

- [ ] 编写负控制：跨row读取、使用旧缓存、漏首遍填充、source调换、未命中却宣称命中、输出截断。
- [ ] 先运行判定器离线测试，确认空日志、缺case、重复row、NaN、子命令非零都失败。
- [ ] 在相同token前缀下逐位比较候选/off logits；需要的diagnostic中间量完整保存。
- [ ] 跑T45原有3prompt×256token×5策略回归，并新增候选/off token SHA比较。
- [ ] 按风险覆盖verify 1—8行、accept 0/部分/全部、adaptive切图、长轮接短轮。
- [ ] 跑A→reset→B→reset→A、新Session对照、取消/EOS后的复用。
- [ ] 执行现有G2/num-3、D固定回归与num-4L所需子集；保留历史D失败而检查新增回退。
- [ ] 将T25中被本候选覆盖的子项单列，不把整个T25改成PASS。

**验收：**所有完整性与一致性门通过，才进入D05。任一未知项保留BLOCKED，不用“小样本看着正常”代替。

### D05：无插桩端到端对照与结案

**输入：**D04通过的候选；D00冻结负载与规则。

- [ ] 关闭probe、计数原子和tensor dump，确认命中的候选与验证版一致。
- [ ] 串行按baseline→candidate→baseline配对，5次重复并剔除warm-up。
- [ ] 四臂先分别测，组合收益不能简单相加。
- [ ] 同时记录TTFT、ITL p50/p95、生成吞吐、prefill吞吐、实际提交token、草稿接受长度与峰值显存。
- [ ] 按case等权bootstrap，报告区间和每个预声明形状桶。
- [ ] 有明确瓶颈证据时最多进行第二轮修改；不得无止境扫参数。
- [ ] 达到准入门则PASS；数值通过但收益不足则NO_BENEFIT；未完成则BLOCKED。
- [ ] 提出具体启用范围。默认修改仍走项目现有集成流程，不在报告里预先宣布上线。

**验收：**原始输出、规则、二进制/源码身份、命中证据都可恢复；只有摘要或hash不算完整证据。

### D06：有条件评估 C

**前置：**A/B通过D04，且D00/D05显示C仍有独立经济性；模型和显存需求允许。

**拟新增文件：**crates/model/src/inkling/embedding_scores.rs、对应builder入口和测试；只有门通过才创建。

- [ ] 计算A之上仅28次E-score的残余上限，并扣除lookup/显存成本。
- [ ] 先只生成一小块表，验证实际Q8 decode→tok_norm→depth norm/score逐位一致。
- [ ] 用相同embedding值但错误scale、tok_norm、reader、算术身份验证失效规则。
- [ ] 逐位证明28个reader的E inverse RMS可共享；故意用错误depth inverse或token_norm inverse验证拒绝。证明失败则停止C，不改表宽掩盖问题。
- [ ] 门通过才按实际embedding n生成全表，分块完整验证并写版本身份。
- [ ] 只在文本embedding路径接入；inputs_embeds/adapter/格式不匹配一律fallback。
- [ ] 与A/B及现有KV8计划分别测增量，报告约22.24MiB实际驻留和上下文代价。
- [ ] C相对已固定A/B基线独立达到gmean_speedup≥1.03、speedup_ci95[0]>1.0及其余验收门，才考虑常驻；否则NO_BENEFIT。组合相对off的收益另报。

**验收：**C的边际基线与规则唯一且事前冻结，不能用A已有收益为C背书。

### D07：关闭实验并更新证据

**输入：**各臂的真实终态。**输出：**一页结论、完整结果目录与一个K3追加记录。

- [ ] 写明已实现、已测试、未测试和无收益的具体范围。
- [ ] 给出最终代码差异、默认开关状态、有效形状、显存代价。
- [ ] 保留off路径、失败负控制和NO_BENEFIT证据。
- [ ] 本候选若失败，记录重新打开所需的新证据，例如更换热点结构或循环次数；不写“以后继续试”。
- [ ] 不改写T24、T25、T34、K12的既有状态。
- [ ] 用户需要推送或外部发布时，按既有项目授权与现场合同执行；本方案本身不包含推送动作。

## 15. 运行接口与证据规范

### 15.1 现有命令与拟新增命令分开

以下是当前已存在的能力，可复用：[E07][P13]

~~~bash
"$DCA_AST_BIN" selftest
"$DCA_AST_BIN" dump-final-logits "$DCA_A1" "$DCA_POSITIONS_TSV" "$DCA_OUT"

ASTRAL_SPEC_FIXED=1 "$DCA_AST_BIN" dump-verify-logits \
  "$DCA_A1" "$DCA_DRAFT" 3 "$DCA_POSITIONS_TSV" "$DCA_OUT"

python3 "$DCA_ENGINE/bench/llamacpp_compare/logit_compare.py" \
  judge-paired "$DCA_POSITIONS_TSV" "$DCA_CANDIDATE_JSONL" \
  "$DCA_REFERENCE_JSONL" "$DCA_RULE_NUM3"
~~~

DCA_POSITIONS_TSV是既有工具使用的位置清单，每行格式为name<TAB>L1,L2,...<TAB>token_ids...；它不是下文的JSON运行清单。新增depth-reuse-dump也读取这一TSV，运行器另外读取DCA_RUN_MANIFEST_JSON。

变量由执行器从现场env与锁定资产清单解析；不得把某个旧runs/LATEST默认为新实验输入。所有路径使用独立目录。shell脚本不得吞掉子命令失败，必须保留原始退出码及工具身份，再按第15.4节映射顶层退出码。

以下接口均为 **NEW，需要先完成相应任务才存在**：

~~~bash
python3 bench/depth_reuse/plan.py \
  --engine-root "$DCA_ENGINE" --lab-root "$DCA_LAB" \
  --model "$DCA_A1" --positions "$DCA_POSITIONS_TSV" \
  --engine-commit d1f4012bc1d04ff49139525f77e5fb5b9296877f \
  --lab-commit f8fbadded9a5a7f6a30b93b804a056f01153efa6 \
  --out "$DCA_RUN"

"$DCA_AST_BIN" depth-reuse-dump "$DCA_A1" \
  --manifest "$DCA_POSITIONS_TSV" --out "$DCA_RUN/invariants"

python3 bench/depth_reuse/run.py \
  --manifest "$DCA_RUN_MANIFEST_JSON" --stage correctness

python3 bench/depth_reuse/run.py \
  --manifest "$DCA_RUN_MANIFEST_JSON" --stage performance

python3 bench/depth_reuse/judge.py \
  --manifest "$DCA_RUN_MANIFEST_JSON" --results "$DCA_RUN" \
  --rules "$DCA_RUN/rules.json"

python3 -m unittest discover -s bench/depth_reuse -p 'test_*.py'
~~~

plan.py的输出合同固定为在DCA_RUN下写manifest.json、source_pairs.json、budget.json；后续DCA_RUN_MANIFEST_JSON必须解析为同一个DCA_RUN/manifest.json。positions.tsv作为独立文件，由该JSON记录其路径和hash。DCA_LAB指实验室包根目录；run.py将产物写到manifest所在根目录的对应子目录，judge.py的results参数指同一根目录。

这些命令是待实现接口规范，不声称现在可直接运行。D00的plan CLI第一版可固定A1标准结构，但必须核对实际加载配置；不要只按常量生成看似正确的报告。

### 15.2 建议结果目录

~~~text
runs/depth_reuse/<run-id>/
  manifest.json
  rules.json
  source_pairs.json
  identities/
  invariants/
  negative_controls/
  logits/
  token_sequences/
  performance/
  profiles/
  memory/
  verdict.json
  report.md
~~~

不依赖目录中“碰巧存在多少文件”决定预期样本数。预期case、row、位置、词表宽度和策略来自manifest。

### 15.3 manifest 必填字段

~~~json
{
  "schema": "inkling-depth-reuse-v1",
  "status": "NOT_RUN",
  "engine_commit": "d1f4012bc1d04ff49139525f77e5fb5b9296877f",
  "lab_commit": "f8fbadded9a5a7f6a30b93b804a056f01153efa6",
  "binary_sha256": null,
  "source_diff_sha256": null,
  "model_sha256": "e64276656f072e9b2197a61723667cbdb71da66a716ffd966e572c21088f3cd3",
  "gpu_arch": "sm_89",
  "passes": 3,
  "dim": 2304,
  "core_depth_readers": 28,
  "depth_norm_eps": 0.000001,
  "mode": "off",
  "arithmetic_signature": null,
  "tmax": null,
  "capacity": null,
  "input_manifest_sha256": null,
  "draft_identity": null,
  "sampling": "greedy",
  "probe_enabled": false,
  "expected_cases": [],
  "expected_negative_controls": []
}
~~~

这是示意模板，null和空清单不允许进入正式验收。实际记录还须按现有合同补入driver/toolkit、模板、token IDs、reasoning mode、EOS、实际kernel/shape、policy初态等身份。

### 15.4 判定器规则

- 退出0：该阶段所有必要项完成且通过。
- 退出1：已测且不达门，包括数值失败或明确NO_BENEFIT。
- 退出2：输入/清单/证据不完整或格式错误。
- 退出3：只有明确来自现场guard的停止。

以上是新顶层wrapper的约定，不是所有子工具通用的约定。每次调用必须记录child_tool、child_exit_code、child_verdict、failure_reason，再映射顶层结果。现有t25_judge.py的退出3表示INVALID，例如负控制未按预期被抓住；必须映射为证据无效（顶层退出2，状态FAIL，原因judge_invalid），不能误报现场guard。不能仅凭裸数字3识别来源，也不能把任何非零子结果当成功。

最终状态遵守现有枚举：NOT_RUN、RUNNING、PASS、FAIL、BLOCKED、NO_BENEFIT、DEFERRED。可额外记录reason，但不新增含义混乱的“半PASS”。

必须有至少以下负控制：错reader、错source、旧forward缓存、漏row、重复row、NaN、token截断、zero-hit伪优化、子命令失败、性能日志多匹配、错模型LUT。对有意失败的fixture，要检查它确实以预期原因失败。

## 16. 预算、顺序与主线衔接

### 16.1 建议预算

以下是规划预算，不是实测耗时，也不占用未获安排的现场窗口。

| 阶段 | 工程预算 | GPU预算上限 | 超预算处理 |
|---|---:|---:|---|
| D00身份/静态计数/上界 | 半个工程日以内 | 约1 GPU小时 | 证据不足先BLOCKED，不进入大改 |
| D01不变量与位对拍 | 约1工程日 | 约1–2小时 | 两轮无法证明则停止 |
| D02 A | 约1–2工程日 | 约1–2小时 | 局部净收益不明确不继续集成 |
| D03 B | 约半天到1天 | 约1小时 | 保存成本抵消则NO_BENEFIT |
| D04/D05完整回归 | 取决于既有工具复用 | 另一个有界窗口，建议≤4小时 | 不扩大可选测试来拖延结案 |
| D06 C | 单独立预算，默认不做 | 先pilot，后决定 | 上界或容量门不过即停 |

预算适用于有人审查、逐阶段推进的实验，不是要求AI在后台一次性完成所有分支。最多两轮实现调整仍遵守原合同，不因列了多个任务就变成每任务各无限调参。

### 16.2 与其他工作的关系

| 既有工作 | 关系 |
|---|---|
| T44 KV8 | 优先级更高；A/B只占小型临时缓冲，但新基线更快后需重估残差占比 |
| K15 attention merge | 不互相改同一kernel；合并后仍需新的配对基线 |
| K13 prefill/controller | 可能改变执行形状与fused路径；A的算术身份需随之核对 |
| K14 MoE尾融合 | 可能移动bank生产点；以实际stored值和source映射为准 |
| T24消息预计算 | 数学对象不同；两者组合必须测总净值，不相加宣传 |
| T23执行计划 | 可接其正式映射，不为本实验重新建一套通用plan |
| 新量化权重/adapter | A每forward重算首遍，对新权重要重新验证；C必须失效重建 |
| 动态循环/中途resume | 首版不支持部分forward复用，必须fallback |

### 16.3 最小决策流程

~~~mermaid
flowchart TD
    A["D00 固定身份与测收益上界"] --> B{"现有门有可能达到"}
    B -->|"否"| C["记录 NO_BENEFIT"]
    B -->|"是"| D["D01 证明来源与位等价"]
    D --> E{"证明通过"}
    E -->|"否"| F["诊断后停止或缩小范围"]
    E -->|"是"| G["分别实现 A 与 B"]
    G --> H["D04 正确性与状态回归"]
    H --> I["D05 配对性能与容量"]
    I --> J{"满足既有准入门"}
    J -->|"否"| C
    J -->|"是"| K["限定形状保留候选"]
~~~

C表支线不在主流程中自动启动，只在残余成本和容量门均有证据支持时单独评估。

## 17. 本次已完成的核验与交付边界

本次完成：

- 固定读取引擎main与实验室4090-report的完整提交。
- 阅读残差mix、fused mix、controller接线、bank边界和forward循环代码。
- 对当前任务表与已有附加方案建立排除表，检查NOT_RUN与NO_BENEFIT。
- 复核Google DCA、原论文、AttnRes与官方Inkling数学差异。
- 用CPU静态计数重算28 readers、96/56 source pair、288→176、448B、896KiB、72KiB、22.2385MiB与C的增量28次。
- 将跨遍消息T24与本轮固定depth前缀严格分开。
- 给出实现文件、接口、测试、命令、证据格式、验收与退出路径。

未进行：

- 用户RTX 4090上的新profile或benchmark；
- 新CUDA kernel编译和运行；
- A/B/C的位等价、吞吐或质量实测；
- 引擎代码或正式任务表修改。

因此，本文对“算式可复用”的判断基于源码与数学；对“值得部署”的判断仍由D00—D05决定。

**最终建议：先把D00作为一个低成本、可提前结束的K3子实验。不要因为DCA论文有显著训练收益，就给这项本地残差微优化设定不真实的速度目标。**

## 18. 来源与复算

### 18.1 引擎固定源码

- [E01] [引擎固定提交](https://github.com/lkyprogramer/inkling-4090-engine/commit/d1f4012bc1d04ff49139525f77e5fb5b9296877f)。
- [E02] [model/src/inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/model/src/inkling.rs)：Config/Scratch、forward与layer。
- [E03] [kernels-src/cu/inkling.cu](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels-src/cu/inkling.cu)：mix、mix_rms_q8、controller。
- [E04] [kernels/src/inkling.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels/src/inkling.rs)：mix实际launch形状。
- [E05] [只读探针实现](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/model/src/inkling/probe.rs)。
- [E06] [官方Transformers固定实现](https://github.com/huggingface/transformers/blob/518453161921c2e908a64913949dbaaafba64e3e/src/transformers/models/inkling2_loop/modeling_inkling2_loop.py)。
- [E07] [既有llama.cpp比较工具](https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/bench/llamacpp_compare/README.md)。

### 18.2 项目任务与已有文档

- [P01] [实验室固定提交](https://github.com/lkyprogramer/CodexGame/commit/f8fbadded9a5a7f6a30b93b804a056f01153efa6)。
- [P02] [07_tasks任务真源](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/07_tasks.md)。
- [P03] [05_validation验证合同](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/05_validation.md)。
- [P04] [方案10，尤其T24/M1–M4](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/10_molt_loomformer_inkling4090_plan.md)。
- [P05] [T42原始decode profile](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t42/results/dec1000.kernels.txt)。
- [P06] [模型与资产清单](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/01_model.md)；旧容量段落与当前状态需分开读。
- [P07] [方案11](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/11_inkling4090_new_optimization_plan_20261127.md)。
- [P08] [方案13，T37–T40](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/13_inkling_loop_model_extreme_research_plan_20261128.md)。
- [P09] [Adaptive方案及现场补充](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md)。
- [P10] [Mirage TileLang Basalt方案](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md)。
- [P11] [量化与上下文实施](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md)。
- [P12] [Gemini补充](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Gemini_KV_Supplement_20261128.md)与[Unsloth补充](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Unsloth_Protocol_Evaluation_Supplement_20261128.md)。
- [P13] [T45逐token一致性回归脚本](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t45/t45_sha.sh)。
- [P14] [K候选表](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md)与[R研究表](https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/06_loop_research.md)。

### 18.3 原始研究

- [S01] [Google Research：Supercharging transformer residual connections](https://research.google/blog/supercharging-transformer-residual-connections/)，2026-11-23。
- [S02] [DeepCrossAttention原论文v2](https://arxiv.org/html/2502.06785v2)，ICML 2025。
- [S03] [Moonshot AttnRes官方仓库](https://github.com/MoonshotAI/Attention-Residuals)，含原始K/V伪代码。
- [S04] [Attention Residuals原论文](https://arxiv.org/pdf/2603.15031)，§4与Algorithm 1。
- [S05] [Thinking Machines：Inkling 2 Mini](https://thinkingmachines.ai/news/inkling-2-mini/)。
- [S06] [Goodfire：Interpreting Inkling 2 Mini](https://www.goodfire.com/research/interpreting-inkling-2-mini/)，仅作残差读写机制研究背景；其异常维度观察不等于普遍量化保护规则。

### 18.4 可独立复算的静态清单

~~~python
# 仅复算本方案标准A1的静态预算，不代表GPU测试。
D, R, TMAX = 2304, 3, 2048
rows = []
for ip in range(6, 18):
    nq = 3 if ip in (11, 17) else 1
    block = (ip - 6) // 6
    attn_sources = 2 + block + (0 if ip % 6 == 0 else 1)
    ffn_sources = 3 + block
    rows.append((nq + 1, nq * attn_sources + ffn_sources,
                 2 * (nq + 1)))

readers = sum(x[0] for x in rows)
pairs = sum(x[1] for x in rows)
fixed = sum(x[2] for x in rows)
assert (readers, pairs, fixed) == (28, 96, 56)
assert R * pairs - (R - 1) * fixed == 176

score_cache_bytes = readers * 2 * 2 * 4 * TMAX
entry_small_bytes = D * 4 * 8
lookup_bytes = 201024 * (readers + 1) * 4

assert score_cache_bytes == 917504
assert entry_small_bytes == 73728
assert lookup_bytes == 23318784

print("source-score:", R * pairs, "->", 176)
print("score cache KiB:", score_cache_bytes / 1024)
print("small entry KiB:", entry_small_bytes / 1024)
print("lookup MiB:", lookup_bytes / 2**20)
~~~

预期输出：288→176；896 KiB；72 KiB；22.238525390625 MiB。执行器仍必须读取现场配置，不能用这个脚本代替模型身份与真实运行验证。


[E01]: https://github.com/lkyprogramer/inkling-4090-engine/commit/d1f4012bc1d04ff49139525f77e5fb5b9296877f
[E02]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/model/src/inkling.rs
[E03]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels-src/cu/inkling.cu
[E04]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/kernels/src/inkling.rs
[E05]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/crates/model/src/inkling/probe.rs
[E06]: https://github.com/huggingface/transformers/blob/518453161921c2e908a64913949dbaaafba64e3e/src/transformers/models/inkling2_loop/modeling_inkling2_loop.py
[E07]: https://github.com/lkyprogramer/inkling-4090-engine/blob/d1f4012bc1d04ff49139525f77e5fb5b9296877f/bench/llamacpp_compare/README.md
[P01]: https://github.com/lkyprogramer/CodexGame/commit/f8fbadded9a5a7f6a30b93b804a056f01153efa6
[P02]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/07_tasks.md
[P03]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/05_validation.md
[P04]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/10_molt_loomformer_inkling4090_plan.md
[P05]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t42/results/dec1000.kernels.txt
[P06]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/01_model.md
[P07]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/11_inkling4090_new_optimization_plan_20261127.md
[P08]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/13_inkling_loop_model_extreme_research_plan_20261128.md
[P09]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Adaptive_Loop_Exploration_Plan_20261127.md
[P10]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Mirage_TileLang_Basalt_Exploration_Plan_20261128.md
[P11]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Quantization_Context_Implementation_Plan_20261128.md
[P12]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/Inkling_4090_Gemini_KV_Supplement_20261128.md
[P13]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/tools/t45/t45_sha.sh
[P14]: https://github.com/lkyprogramer/CodexGame/blob/f8fbadded9a5a7f6a30b93b804a056f01153efa6/docs/inkling-4090-lab-v3.0/docs/04_astral_fork.md
[S01]: https://research.google/blog/supercharging-transformer-residual-connections/
[S02]: https://arxiv.org/html/2502.06785v2
[S03]: https://github.com/MoonshotAI/Attention-Residuals
[S04]: https://arxiv.org/pdf/2603.15031
[S05]: https://thinkingmachines.ai/news/inkling-2-mini/
[S06]: https://www.goodfire.com/research/interpreting-inkling-2-mini/
