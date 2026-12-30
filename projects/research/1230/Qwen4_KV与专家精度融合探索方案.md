# Qwen4 单卡 4090 的 KV 与 MoE 专家精度联合实验

2026-12-30 ｜ 24 GiB SM89、64 GB 主存 ｜ 只读审计与实施设计 ｜ 配套 kv_expert_budget.py

## 1　先决定是否值得改

建议先验证 **全程 FP8 K、逐行 Phase Q3 V、最近 1,024 个可见位置读原始 FP16 V**。QSA 选块、K 点积、softmax、GDN、PLE、草稿沿用当前实现。并行准备一个最近 K/V 均用 FP16 的对照，判断热 K 的收益。第一次权重试验只加 256 MiB，第二档 512 MiB。编程能力优先，收益看相同任务测试通过率、工具操作正确性和每成功一题时间。

有三个可以提前结案的条件。

1. QX1 最终结果没有支持专家升级，分层测量也找不到稳定改善。此时压缩仅有并发价值，沿用既有容量触发条件，不排新的质量实验。
2. V-only 在保留敏感层和高精度尾部后仍导致历史代码精确引用明显退化。保留现有 FP8，不靠提升专家精度掩盖可复现的回归。
3. pool 缩小后多会话验收或整卡余量不过。回退到更小专家包，或只让 KV 压缩改善驻留。不可把同一份释放的显存重复算给两项目标。

**已有证据能支持原型设计。最终净质量提升未测。** 本文将三路 129K 作为现有能力保护项，将三路 170,000 热前缀驻留作为新增目标。三路 200,000 是压力测试。若要求后三路也全部留显存，专家预算需按最差一档重算。所有容量、门槛、试验先后均标为本方案建议，未改变生产、台账或现有 GPU 队列。

## 2　最新证据和去重

### 2.1 固定版本

| 入口 | 本次核查 |
|---|---|
| [引擎 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/c5b464c9aaa270a26cef6b1a81e3057130e8ce08) | c5b464c，Qwen4 状态、分配、调度、专家 loader、lazy verify、CUDA QSA |
| [4090-report 变更记录](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/CHANGELOG.md#L1-L65) | c15f88b，v3.0.548，核对 12-30 的实验目录与前次审计后增量 |
| [部署预设实际打印](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/tools/q4/results/q4_cand3_deploy_20261230/settings3.txt) | 7d786405 @3 的配置证据，主线、已安装产物和实验分支分开 |
| [PhaseAttn v6 patch](https://github.com/jacksonjp0311-gif/phase-attn/blob/5e1bd3a1b83ff322c14bb0c0c4d3cf2cfd94120b/llamacpp/phaseattn_llamacpp_vulkan_v6_1579b0254.patch) | 5e1bd3a，重点复核 frontier、状态恢复、温度及多流限制 |
| [v6 结果](https://github.com/jacksonjp0311-gif/phase-attn/blob/5e1bd3a1b83ff322c14bb0c0c4d3cf2cfd94120b/benchmarks/phaseattn_v6_biphasic_receipt.json) | AMD 8060S Vulkan，作者汇总报告 |
| [Tundra PR 46](https://github.com/alesha-pro/Tundra/pull/46) · [编码定义](https://github.com/Anbeeld/Tundra/blob/b47823a46b9998d6a6bcb920376c9239997a5d64/engine/include/strata/core/kv_kvarn.hpp) | b47823a，读取时 open，128×128、768 B 头已核实 |
| [KVarN 原审计](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/projects/research/1230/KVarN-Precision-Tail-Tundra-PR46-Qwen4-SM89-Exploration-v2.md) · [本机复核](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/projects/research/1230/README.md) | 旧报告的上游 SHA 有变，用本机复核修正输出预留和排队条件 |

读取范围为上述版本的关键文件和台账，结合前次同引擎快照的源文件。未穷读所有历史原始运行附件。未连接用户 GPU、读取真实会话正文、编译 CUDA、下载或重打包模型。脚本自检只覆盖预算与边界。审计结论按代码、台账、作者报告、设计推算区分。

### 2.2 当前关键约束

- [候选回执](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/tools/q4/results/q4_cand3_20261229/README.md) 中 @3 三路 129K 复用首字 P90 两轮 553、735 ms，全部负载最差停顿 658 ms。三路约 170K 为 2.46 s。最小空闲 1,035 MiB，若保持 1,024 MiB 门，仅多 11 MiB。新 ring 必须进入 pool 或等量缩池。当前生产目录版本以安装记录为准，未检查实时服务状态。
- [M4b](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/tools/q4/results/q4_codex_client2_20261230/README.md) 使用 dc564b4b，359 请求中 354 完成、3 次把 exec_command 写成 exec、2 次被中断。495 次工具参数全对，12 轮并发都成立，任务 10/12，整体 FAIL。工具名前缀补全及 M4c 仍待验。后续 A/B 都要分开统计原始模型输出、服务修正和客户端最终结果。别用修复后服务评候选、修复前服务评基线。
- [QX1 规则](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/tools/q4/results/q4_quant35_20261230/rules_qx1.txt) 以多 4.66 GiB 的 NVFP4 专家估计质量空间，ctx 131072，55 题最长 104,519。v547 记录前三遍不能判，追加两遍。v548 未披露最终结果。保留其原判据，提升至少 3 个百分点，或每成功任务输出 token 比不高于 0.90 且区间支持改善。NVFP4 是参考点，不能证明任意局部高精度替换的理论上限。
- [QX2 材料](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/tools/q4/results/q4_quant35_20261230/README.md) 中 Dynamic 3.5 UD-IQ3_S 专家多约 2.23 GiB，64/120 张量类型暂不支持。[1229 复核](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/projects/research/1229/README.md) 记有 56/120 可加载、27 个同类型。可读和可组合是两个条件，gate/up 必须成对检查。
- @3 关键变量为 KV=fp8、IDX_K16=1、KVPOOL=5840、HOST_PARK=30720、DRAFT=q6、LAZY=1、LAZY_DRAFT=1、GRAPH=2、ATTN_MMA/SHARE=1、IQ_NO_F16=both。这里省略 ASTRAL_Q4_ 前缀。运行时还需保存实际资产、Swift overlay、草稿、模型、编译产物和有效环境的摘要。host park 的配置上限不能当作实占，也不能把 64 GB 主存全给样本。

### 2.3 不重做的工作

| 旧工作 | 本方案处理 |
|---|---|
| v183 raw ring、32 MiB score cap、v539 f16 pooled key | 直接使用。上游 8× 索引收益不计 |
| Q4-17b FP8 KV、Q4-23/24 停放、KV1/2/3 多会话 | 固定对照并扩展状态格式 |
| [12-11 QSA 复核](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/research/20261211/qsa-kv-plan-review.md) | 去掉 QK/PV 乘法仅节约诊断核 10.8%/0.9%，不重开纯 MMA 提速 |
| [历史 KV4、SealKV、RotG4](https://github.com/lkyprogramer/CodexGame/blob/c15f88baa106aa6cf16bb06ea35e5b1c44eb8f67/ledger/docs/07_tasks.md) | 使用既有的逐 query 边界负控。此次第一臂沿通道量化 V，消除时间封组改写前缀的问题 |
| 近名替换、草稿重训、专家频率启发式 | high/low 近名已关闭。只用作回归集，不根据频率盲升专家 |
| 释放 GPU checkpoint 约 312 MiB、HC 12 位约 160 MiB | 预算均计 0。只有实测净释放才纳入。HC 曾有小值丢低位，须按数值变化处理 |
| M4b、QX1、B2r、Inkling 主线 | 沿用原队列与原始结果。v546 记录探索优先转 Inkling。当前方案先做无 GPU 的条件核查 |

推荐用现有 trial 的模型、权重、adapter、KV 格式、tail 语义、调度、数据、长度、seed 和评估器共同确定实验身份。身份不同的旧结果仅作先验。三路总量经常超过约 47 万 token 且无损措施不足是容量分支的原触发条件。独立的质量分支由专家收益触发，两者分开记录。

## 3　v6 让融合有了外部实证，也暴露了移植风险

[作者的 v6 报告](https://github.com/jacksonjp0311-gif/phase-attn/blob/5e1bd3a1b83ff322c14bb0c0c4d3cf2cfd94120b/README.md) 已加入 FP16 尾部。其 Q2/E8、W512、35 层增强、历史 K 增益的组合，在 CODE-24 从 v5 17/24 升至 22/24，MATH-60 为 57/60，42K 工具参数 16/16。极低位 E8/E8 在 CODE-24 有 23/24，却只有 12/16 参数和 4/22 跨轮事实。这说明代码小样本和长程工具记忆必须分测。多个因素同时变化，没有给出单独尾部在 Astral 上的效应。35 层应作为候选加一层随机对照，不预定为本机敏感层。

| v6 patch 位置 | 读到的实现 | 本机处理 |
|---|---|---|
| [L1869–1889](https://github.com/jacksonjp0311-gif/phase-attn/blob/5e1bd3a1b83ff322c14bb0c0c4d3cf2cfd94120b/llamacpp/phaseattn_llamacpp_vulkan_v6_1579b0254.patch#L1869-L1889) | 单流、非转置 V、检查物理 cell，起点取 n_kv−W | 按 slot、绝对 query 位置分类，不能全批共享一个边界 |
| [L2009–2042](https://github.com/jacksonjp0311-gif/phase-attn/blob/5e1bd3a1b83ff322c14bb0c0c4d3cf2cfd94120b/llamacpp/phaseattn_llamacpp_vulkan_v6_1579b0254.patch#L2009-L2042) | restore 使环跟踪失效，n_tokens>W 返回 0 | 明确保留尾部原值，跨 chunk 不降级。v6 新增 CIDX，修正 v5 缺索引的问题，尾部仍须另验 |
| [L2745–2829](https://github.com/jacksonjp0311-gif/phase-attn/blob/5e1bd3a1b83ff322c14bb0c0c4d3cf2cfd94120b/llamacpp/phaseattn_llamacpp_vulkan_v6_1579b0254.patch#L2745-L2829) | ring 重排 mask、两段 LSE、按 K 类型设分数增益 | 首选单次稀疏遍历，冷热共享归一化。FP8 K 默认增益 1 |
| [v5 Q3](https://github.com/jacksonjp0311-gif/phase-attn/blob/276416d06d17e782af4e7ec7cd5dce051dc8490b/llamacpp/phaseattn_llamacpp_vulkan_v5_1579b0254.patch#L109-L185) | 每 64 维 8 级标量码本、LSQ half scale、26 字节 | 复用编码定义，自写 SM89 读写路径。不得把 Vulkan 数据当 CUDA 成绩 |

上游 78.5% 尾部注意力质量来自其统计样本。实测时，对每层、head、query 记录热位置数量、热位置概率质量、远历史代码标识符命中率及 compiler error 传播。K 量化 NMSE 与点积衰减的关系依赖分布，不能从均方误差直接推出每个 query 的温度。FP8 K 全程只有 V 切换时，不引入跨区温度差。K7/K6 后才校准，按层在训练集拟合，验证集同时约束冷热质量比与远程检索。

## 4　首版实现合同

### 4.1 双写 V，保留一个 K 坐标系

对每个位置，从投影输出分别生成现有 FP8 K、永久 Q3 V 和临时 FP16 V。临时值在量化前分叉。每层每头各自对连续 64 维算 RMS，用 v5 阈值选 level，求 d=Σ(x·level)/Σ(level²)，写 half d、16 B 低位和 8 B 高位。256 维每头 104 B。零块 d=0。首版无旋转、无均值，先测值误差，随后只增加通过离线消融的变换。

QSA 依旧取最多 512 个四行块和因果尾。每个 query 在原本选中的 token 中读取冷热 V。热尾不强迫新增 K/V 位置，不能把 W 个 token 无条件追加到已选位置，否则会改变模型稀疏注意力。K 的读法、索引及 softmax 在本层固定输入时完全沿用，后层仍可能因隐藏态变化而选到不同块。

拟议算法。q、j 是从零开始的绝对位置，W 含当前 token。W=0 表示禁用。

~~~text
first_hot(q) = max(0, q + 1 - W)
对每个原有可见位置 j <= q
    若 j >= first_hot(q)，从当前 launch 原值或已提交的尾部读 V
    否则从本 slot 的 Q3 历史平面读 V
    K 始终按现有 FP8 读取
    在同一 online softmax 中更新 max、分母和加权和
每个 query 的每个 ID 只能计一次
~~~

第一版纯 Q3 只需一个 PV 累加器。加 H64 后，冷 V 存 H(V−μ)，热 V 用原坐标。令 a_j=exp(s_j−m)，Z=Σa，C=Σ冷 a·V编码解码值，H热=Σ热 a·V原，Z冷=Σ冷 a。输出为

~~~text
y = (H64_inverse(C) + Z冷 × μ + H热) / Z
~~~

μ 是同层同 KV head 的静态向量。仅当热区也减去同一个 μ 才能整体加回。分段 split 在最大值改变时，C、H热、Z冷、Z 一起 rescale，最终按统一最大值归并。空分区贡献 0，两边都空沿用引擎遮罩约定。在 sigmoid gate、Wo 之前完成恢复。另一臂可在写入时也把热 V 旋转，减少第二累加器，但需单独评估 FP16 舍入和热尾原值约定。

### 4.2 环、事务和深回退

最易遗漏的是长 prefill 与短 verify 对环的生命周期要求不同。把 4,096 行大批预填先写入 1,024 行环再算 attention 会覆盖前排 query 仍需的值。建议按以下方式做。

1. 已提交环保存最近 W 行原始 V，每个 slot 有 owner、epoch、absolute start、有效长度。当前 launch 原始投影用独立 scratch 或原有未被复用的投影缓冲读取。先验证缓冲的存活期。不允许把 scratch 指针当持久状态。大块 prefill 无法保留全投影时按子块流水，切分前后严格对照。
2. 对 launch 内每个 query，旧热行从已提交环取，新热行从当前批取，新行若已在该 query 的冷区，读取已写入且满足因果约束的 Q3。按 query 分类，不能按整轮最后一行分类。同一 gather ID 被两行共享时，精度类别不同必须分开加载。
3. verify 将候选热 V 保存在临时区域。按引擎返回的真实提交区间更新环，包括实际提交的 anchor，防止漏一行。不能让后续层覆盖待提交的临时值。Q3 历史按位置追加，拒绝行逻辑无效，回退后覆盖。环容量与候选 scratch 分开计量。脚本 guard=256 只是假设，按最大并发未提交行修订。
4. commit 后保存 GDN recurrence/conv、PLE、QSA 原始未闭合尾、pool keys、draft ring 及新 V 尾。prompt-end checkpoint 需能在滑过 W 后独立恢复准确尾。可复制 W 行到 checkpoint 或保留可验证的 host 副本并计入恢复延迟。若缺失，从更早的完整检查点回放。Q3 升回 FP16 无法找回原值。
5. host park 按有效行复制量化平面和热尾，异步传输完成前 pin 页，event 和 generation 双校验。cancel/unmap 不得让晚到 DMA 写入新 owner。恢复先校验 schema、token prefix、model/overlay/expert/codec/mean 哈希，核对 plane 长度和 finite，再原子发布 slot。升级专家时所有旧状态均失效。
6. 保持 GDN F32、本机 PLE 和 draft 实现。v6 的 Q8 recurrent packet、跨 LoRA 跳过失效都不进入本实验。普通 MTP 在非池模式单测，现有 pool 与 lazy 路径限制继续显式报错。

### 4.3 若后续启用 KVarN K

使用完整的 128-token 时间块，D256 拆成两个 slice，每个 slice 按 768+2048b 字节计算，两头每层每 128 行共四个 slice。只对 K 用 KVarN 时，V 仍沿通道逐行 Q3。建议先用同一冷热边界，再单独试不同 K/V 边界。K 的 H128 作用于 RoPE 后坐标，冷查询须应用相应 H128，热 K 使用原始 q。V 的 H64 不能照搬到冷 K。

本方案统一定义含当前 token 的窗口，分组后 first_hot=128×floor(max(0,q+1−W)/128)。W1024 首次跃迁 q=1150→1151。既有 KVarN 文档采用 q−W，跃迁 1151→1152。**两个约定相差一行**，测试两种边界，导入上游结果须按其定义。若需完全对齐旧文档，按旧约定实现，并把预算尾部多一行。W≥128 时新进入冷区的组已在过去形成。组的统计只从完整有效行取，不能包含未来、padding、别的 slot 或被拒绝的草稿。长批跨闭组时使用批内临时封组结果，提交后才发布正式有效范围。恢复点落在半组内时保留重新封组所需原始 K。先通过独立单步 oracle，再开多行与 CUDA Graph。


## 5　沿现有引擎改哪些位置

下表的新增类型和行为属于设计。建议以单独实验二进制实现，默认关闭。没有给现网添加参数。

| 源码定位 | 改动与可测合同 |
|---|---|
| [state.rs L250–295](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/state.rs#L250-L295) · [映射](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/state.rs#L540-L558) | 现有十层共二十个对称区域，每行每平面 512 B。替换为逐层 K、V 的行数到页数映射，scale 属于独立分区。mapped_rows 取所有平面有效覆盖的最小值，并限定 committed_len。不能继续由 K 字节推 V 偏移 |
| [检查点与拷贝](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/state.rs#L827-L1116) · [恢复](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/state.rs#L1144-L1393) · [hostpark](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/hostpark.rs) | 区分逻辑绝对行和物理 ring 索引。长度由同一描述符计算。保存有效尾、游标、epoch 和半组状态，host arena 按新长度计费。多 checkpoint 按实际份数加收 |
| [QsaKv](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session.rs#L120-L154) · [verify](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session.rs#L1420-L1587) | 增加显式混合格式和按层表。验收矩阵覆盖单步、批验证、回退、普通预填、预填结束快照及取消。未知格式直接拒绝 |
| [lazy 基址](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/lazy.rs#L148-L183) · [图路径](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/lazy.rs#L421-L545) · [launch](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/launch.rs#L336-L400) | 清理 lazy 中固定 FP8 假设，图内基址稳定，动态传 slot 指针表、q0、有效行与提交代次。图缓存键加入布局、V 步长、保护层、窗口、内核和权重版本。切 slot 后更新设备描述符须先于图执行 |
| [attention](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/qwen4/attn.cuh#L82-L224) · [MMA](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels-src/cu/qwen4/attn_mma.cuh) · [索引长度](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/kernels/src/qwen4.rs#L27-L43) | 保留 index.cuh 和 IDX_K16。先写通用 PV reader，再接 MMA/SHARE 的 V tile。禁用静默回落，打印各路径实际调用次数。验证相同输入的 selected IDs、QK、LSE 与参考输出 |
| [memory](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/memory.rs#L289) · [room_balance](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/api/src/qwen4engine/residency.rs#L1360-L1380) · [调度](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/api/src/qwen4engine/residency.rs#L1492-L1580) | 同步改 need、启动规划、增长、驱逐和回收。保留现行水位语义，按实际增长差计算，补足缺失检查点。核对 L226、L1868 的提前量及双块请求，静态表不能替代调度重放 |

可迁移的 Rust 核心片段。输入限于已经检查的本模型容量，返回单层单平面大小，外层另算 scale、热区和固定状态。

~~~rust
fn first_hot(q: usize, w: usize, group: usize) -> usize {
    assert!(group > 0);
    (q + 1).saturating_sub(w) / group * group
}
enum Plane { Fp8, V3(usize), KVar(u8) }
fn bytes(p: Plane, n: usize, page: usize) -> usize {
    let raw = match p {
        Plane::Fp8 => n * 512,
        Plane::V3(stride) => { assert!(stride >= 104); n * 2 * stride },
        Plane::KVar(b) => {
            assert!(b == 6 || b == 7);
            n.div_ceil(128) * 4 * (768 + 2048 * usize::from(b))
        }
    };
    raw.div_ceil(page) * page
}
~~~

SM89 先比较 104 B 紧排、scale 和位流分离、128 B 对齐。26 B 小块不能无条件按 16 B 对齐加载，末行做越界测试。每个 warp 解码选中的 V 到寄存器或共享内存，按原 PV 需要的 lane 排列写入。避免展开完整历史 FP16。分别测 Q3 写入、索引、gather、解包、PV、graph launch 与停放传输。用 CUDA event 在真实 stream 上计时，另跑无插桩端到端。若无性能计数器权限，记录 ptxas 寄存器、spill 和事件耗时即可。不可把存储比当加速比。

## 6　逐页预算和专家可用额度

单位 MiB，1 MiB=2²⁰ B。沿用 5,840 池，按槽位 cap 206,848、ahead 4,096、页 2 MiB、固定项 385.75 试算。固定项假设包含一份 checkpoint 和完整 FP8 scale。两份启动检查点、不同模型布局或实测页粒度需重新导出固定项。先把现有 FP8 的 need(0)、need(4096)、need(129000)、need(cap) 与实际 map 日志逐项对齐，有未知差额即不批准缩池。

- FP8 K+V 每行 10,240 B。V3 后每行 7,200 B，主体减少 29.6875%。单 200,000 行少约 579.8 MiB，尚未计页和热尾。若已有 V scale 仍保留，不得扣除脚本中每十层约 15.78 MiB 的 scale 节余。
- V 环按十层、两头、256 维、半精度计 10 KiB/行。W1024 加 256 行 guard 共 12.5 MiB，向上取到 14 MiB，另存一份 10 MiB 快照。三槽共 72 MiB。KV 热尾重新按分区取整。KVarN 增加最多 127 行对齐尾和分块头。
- 下面为**未扣额外预留的池内余量**。每格先对每槽加 ahead 并封顶，再对每层每平面取整。负值只说明该静态驻留目标放不下，仍可停放。保护两层指两层历史保留 FP8，其余八层 V3，热环仍含十层。K7/K6 都带 KV 热尾。

| 已用行 | FP8 | V3 无尾 | V3+V尾 | V3+KV尾 | 保护两层 | K7+V3 | K6+V3 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 3×129000 | 722 | 1910 | 1838 | 1772 | 1598 | 1976 | 2216 |
| 3×170000 | −478 | 1070 | 998 | 932 | 686 | 1136 | 1496 |
| 3×174080 | −598 | 1010 | 938 | 872 | 614 | 1076 | 1436 |
| 3×200000 | −1318 | 470 | 398 | 332 | 38 | 596 | 956 |
| 204800+129000+129000 | 2 | 1410 | 1338 | 1272 | 1054 | 1496 | 1776 |

以三路 170000 为例，V 尾方案相对基线少用 1476，其中 478 先填驻留缺口。998 再扣实验池缓冲 256 得 742。若 stride 改为 128，另有共享临时区 64，则只剩 438。三路 200000 紧排、无额外 scratch 也仅剩 142。**首个 256 包并不保证覆盖三路 200000 全驻留**。若仅保三路 129000，原 FP8 也有 466 理论空间，先试无压缩缩池。K7 对比同样 KV 尾仅多 204，K6 多 564，先确认确实需要这些字节。

~~~bash
python3 kv_expert_budget.py --test
python3 kv_expert_budget.py --lengths 170000 170000 170000 --pad 128 --scratch 64
python3 kv_expert_budget.py --lengths 200000 200000 200000 --window 512 --reserve 256
~~~

脚本第二列数值为扣除额外池缓冲后的余量。scratch 默认全局一次，逐槽分配要填合计。检查点数量、scale 存活、尾部分配是否共页需按实测修改 budget()。工具不模拟时间序列、host、graph 私有内存或权重重打包。整卡另外要求最小空闲 ≥1024。若内存池预分配，必须实际缩池并重启隔离进程。用整卡峰值核账，新增常驻权重、重排临时副本和图录制峰值只扣一次。主存记录 RSS、锁页、host arena 高水位、可用 RAM 和 swap，出现持续换页即中止。

## 7　把释放的空间换成编程能力

### 7.1 实际能装什么

[配置样本](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/config.rs#L366-L375) 给出 40 层、256 个 routed experts、top8、2048×512。单层单投影有 268,435,456 个参数，每参数实际增加 1 bit 即 32 MiB，gate/up 同升 64，三矩阵 96，全部 routed experts 3840。256 MiB 理想上等于八个单投影或四对 gate/up 各升一位。含元数据、padding、额外副本时按真实字节重排。A3B 只反映激活规模。

[weights.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/weights.rs#L376-L416) 的 from_iq 要求 gate 和 up 共用 GemvType，down 可独立。[入口](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/weights.rs#L880-L895) 和 [分支](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/weights.rs#L989-L994) 按 experts_gguf 路径整体选择 IQ 或原专家。[planes.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/c5b464c9aaa270a26cef6b1a81e3057130e8ce08/crates/model/src/qwen4/session/planes.rs#L117-L145) 还受 IQ_NO_F16=both 约束。首选由同一高精度母本离线生成一个完整 IQ 专家文件，只替换被选中的整层 down 或 gate+up，其他张量保持原字节。先检查生产与候选母本、合并顺序、张量排列及 router 一致。禁止把现有低位值再扩位冒充升级。

逐层导出 manifest，含 tensor、源版本、shape、量化类型、文件区间、加载后实际分配、dispatch、是否保留半精度副本。即使能加载，也要让 decode、prefill、verify 的实际 M 维度分别命中支持的内核。若需要新类型，先独立做单矩阵与路由批次 parity，不能混入首轮。逐专家异构会增加路由重排、分组、launch 和图组合，只有同层内误差极度集中且整层替换无效才考虑。

### 7.2 选择顺序

1. 读 QX1 最终回执和逐题差分。若大包无收益，只在发现特定任务稳定受益且独立集能复现时继续。优先筛掉没有可加载来源和没有正向改进的张量。
2. 在独立校准集采真实路由、权重、FFN 输入，覆盖 Java 多文件、Rust/CUDA、脚本、JSON 参数、长日志及稀有符号。按项目隔离校准与验收，避免同一仓库切片泄漏。只存聚合统计或离线授权样本。
3. 对固定输入、相同 top8，重算替换前后完整 MoE 加权输出。以高精度母本为参照，用每任务归一化平方误差的下降除新增实占 MiB 排序，按任务等权。另记最差分位、下一层 router 翻转和关键 token NLL。不要再次乘路由频率。
4. 每层枚举不变、down、gate/up、三者四种组合，按实际增量上取整到 MiB，做多选背包，每层只能选一项。联合误差直接重测。产出 128、256、512 MiB 和同成本随机对照。改变 KV 后复测排序，若排序不稳先扩校准集。
5. 闭环重新生成补丁并跑测试。局部 MSE、平均 KL 仅用于筛选。多位升级可能改变路由、回答长度、草稿接受率和停放时序，按完成任务的总时间决定价值。

## 8　实验矩阵和判定

各行按依赖执行，沿用台账已有数据，不做全笛卡尔积。试验编号仅供本文使用。

| 编号 | 唯一主要变量 | 必须得到的证据 |
|---|---|---|
| T01 | 锁定 @3 和新 main 各自构建 | 打印版本、配置、资产、量化与真实路径，重放 FP8 水位，校准脚本 |
| T02 | FP8 池缩小 128/256，权重不动 | 三路 129000、混合 204800、三路 170000 的驱逐与恢复曲线。证明可分配额度 |
| T03 | 权重替换，FP8 KV | 先复用 QX1，再在共用短上下文测局部升级与随机对照。无收益时停止质量线 |
| T04 | 逐行 V3 无尾 | 独立标量编解码、固定 ID 注意力回放，按层记录误差。确定是否需要保护层 |
| T05 | V 尾 W=512/1024/2048 | 先 1024，短窗测成本，长窗测救回上限。增加 FP8 历史+同尾对照以分离热精度红利 |
| T06 | 同 W 热 K+V | 对比只热 V，若质量无清晰收益保留 FP8 K |
| T07 | 静态 μ、H64、二者组合或保护 1/2 层 | 每次只变一个因素。用同成本随机保护层对照，测远距标识符、路径和工具参数 |
| T08 | 单步→分块→lazy→GRAPH=2 | 覆盖 T09 的状态边界后再启用 SHARE/MMA 优化，禁止基线和候选使用不同调度而不披露 |
| T09 | 停放、切 Agent、取消、重试、草稿拒绝 | 状态机正确性零容忍，按下节执行 |
| T10 | FP8/候选 KV × 原/升级权重 | 四臂配对，报告专家净收益和融合交互，先 256，实测足够再 512 |
| T11 | 三路压力及长稳态 | 129000、170000、174080、200000、混合长度，含慢客户端和轮流续写。200K 附近限制输出不超真实 cap |
| T12 | 可选 K7，必要时 K6 | 先核对相对 KV 尾的新增空间能否装下一档有效专家包。收益不足时不碰 K |

### 8.1 独立正确性门

- CPU 参考从原始投影和逐 query 可见 ID 重算。覆盖全零、常数、极值、阈值两侧、最后一个 head、跨页首尾、空分片、全冷和全热。分开比较量化误差与内核实现误差。相同舍入下编码字节精确，解码后以 FP32 直接求和为参考。先测现有 FP8 的 GPU 归约误差，预注册容差再看候选，不能用量化损失放宽实现误差。
- 采 q 在 W±2、W+127±2、2W±2、4096±2、页界和 cap 附近。分块 1、4、127、128、129、W+1、4096。变更未来 token 时已提交前缀不得变化。不同 agent 共前缀后分别追加互斥文件名，A→B→A、交错执行和独占执行同格式对照。检查 token、位置、选块、有效范围、环、GDN recurrent/conv、PLE、draft、logits。相同路径的恢复字节必须一致，跨 kernel 数值比较沿用已锁定容差。
- 对实际 DFlash2 验证长度遍历接受数 0…k，覆盖 bonus、首 token 拒绝、EOS、停止串、取消和重发。用被接受 token 串逐步回放目标，比较提交后下一步。额外覆盖深回退超过 W、半组恢复、停车 DMA 尚未完成即复用、graph replay 交换槽。MTP 单独在已支持模式验，不能把 DFlash2 通过当作 MTP 通过。任何跨槽污染、错误命中或状态不一致立即停。
- 前缀不变性限于相同 token、相同模型及状态语义。不同系统提示、工具定义、position、adapter、专家包或 codec 均不能直接共享后继状态。即使 V 为唯一改动，后续 DeltaNet 输入也会变化。跨精度比较看任务质量，禁止把状态差别解释为可直接复用。

### 8.2 编程质量和性能门

A=当前 FP8+原权重，B=候选 KV+原权重，C=FP8+升级权重，D=候选 KV+升级权重。在共同可装的上下文、相同采样和工具修正版本下，B−A 测 KV，C−A 测专家，D−B 测压缩后专家，D−B−C+A 测交互。若 C 长程装不下，只在短程做完整四臂，长程报告 A/B/D 和缺失原因。额外保留原生产容量的 A 对照。

以下为建议预注册条件，既有台账更严时沿用原门。

1. **功能**。先复用 55 题作筛选，再用独立仓库盲测。增加 129K、170K、接近 200K 的跨文件重命名、相似重载、远程定义、补丁冲突、测试失败修复、JSON schema 和精确路径。按 1%、25%、50%、90% 和热尾内外放针，打乱位置。记录编译、隐藏测试、补丁能否应用、错误文件、无关编辑和超时。关键错误可稳定重现即否决。
2. **工具**。沿用 M4b/M4c 同协议，分开统计模型原始名称、参数、服务修正、客户端拒绝、中断、重试和最终任务。对 exec_command/exec 加定向回归，修复后需重跑同版本基线。长程工具参数、路径与任务成功率各自过门，平均分不能抵销。
3. **统计**。固定请求顺序的随机化方案、seed 和样本量。按仓库或任务聚类、配对 bootstrap 10000 次，重复 seed 留在同一簇。B−A、D−A 的 pass@1 差值 95% 下界分别要求 ≥−1 个百分点，核心长程分层同验。55 题不足以宣称这一精度，区间太宽标未决，按先导试验不一致率扩样。新增专家投入另要求 D 对 A 达到 QX1 原收益判据，且 D 对 B 有正向证据。检查失败转成功与成功转失败的原题，不以减少输出掩盖未完成。
4. **速度与容量**。同机同负载至少五轮交错，分别记录冷/热 TTFT、TPOT、有效输出速率、接受长度分布、每成功任务耗时含失败成本、停放次数和字节、P90/P99 与最坏停顿。建议三路 129K 复用 P90 ≤0.8 s 且不比配对基线慢超过 10%，单流 decode 和 prefill 降幅各 ≤5%，每成功任务耗时增幅 ≤5%。170000 新目标要求稳态不因容量驱逐，200000 可停放但必须正确完成。整卡最小空闲 ≥1024 MiB，零 OOM、零 swap 抖动。短样本不报告可靠 P99。

## 9　实施、交付和回滚

- **阶段零，离线**。更新 ledger HEAD，先找 QX1 最终裁决、M4c、实际部署与新 KV 实验，按第 2 节去重。导出布局与权重清单，计算 T02、T03。无源权重、无收益或无容量需求则归档，零 GPU 改动。
- **阶段一，独立实验目录**。新增布局描述符、标量参考和状态测试。冻结 FP8 老路径。先验证 V3 无尾，再做 V ring，随后恢复、lazy、图、MMA。每项可单独禁用，未知组合启动失败。不要在线双写全长 FP8 与 Q3。
- **阶段二，独占测试窗口**。使用独立端口、缓存目录、模型清单、日志和合成会话。先跑小上下文四臂，再实测缩池。24 GiB 不假定能同时加载两份模型。无空闲测试窗口时停在离线步骤，不能自动停生产。
- **阶段三，验收**。通过 T11 后做至少一次两小时多轮持续重放和重启恢复演练。保存 manifest、按请求的聚合指标、配对差分、置信区间、失败分类、分配轨迹和回退结果。建议每条记录包含 trial、parent、commit、build、asset、layout、slot_epoch、ctx、committed、mapped、park_bytes、free_min、draft_accept、finish_reason、test_result。避免记录生产 prompt 和生成 token。
- **回退**。实验出现状态错误、显存越门或稳定质量回归，停止新请求，等待 stream 和 DMA 完成，销毁图、映射及实验缓存。恢复同一已验证二进制、原权重、原池大小及完整 @3 环境。新状态不导回旧引擎，使用原版本未变化快照或从原 token 重放。复验 FP8 配置、单步、三路 129K、停放恢复、工具名与最小空闲。生产切换须另行决定。

## 10　最终选择表

| 实测结果 | 建议 |
|---|---|
| FP8 缩池可装有效专家包且多路达标 | 先用这条最短路径，V3 仅为更高驻留目标继续 |
| B 长程退化，热尾加长无效 | 查远处冷 V 的信息损失，先保护敏感层或放弃。不要继续降低 K |
| B 通过，D 没有额外质量收益 | 保留原专家，按真实并发需求决定是否保留压缩 |
| D 通过且三路 170000 达标 | 选择实测最小有效专家包，留下预留，不强行用尽显存 |
| 只有 K6 才能装下下一档 | 先用较短上下文证明该档专家的增量价值，再承担分组、温度和新状态成本 |

本文的可执行验证仅为配套 Python 预算模型的分页、边界和单调性自检。Rust 片段为移植示例，未编译。没有新增 GPU 成绩，未把作者报告或旧台账改写为本机融合结果。
