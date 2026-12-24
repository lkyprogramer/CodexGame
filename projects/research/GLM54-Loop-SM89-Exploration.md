# GLM-5.4 开放权重：RTX 4090 循环推理引擎独立调研与探索方案
2026-12-23 / 三路 Astra 6.2 Max 并行源码复核，综合报告
本次只读：未改生产、台账、代码、配置或模型；未跑 GPU、未下载完整 GLM-5.4。

## 0. 结论与优先顺序

GLM-5.4 是旗舰级循环模型的有力验证；**对本项目最有价值的是经过训练的跨遍状态更新及历史表示，而不是单纯增加循环次数。** 不重新打开已否决的 Loop Qwen4 v2.2。建议在 Inkling A4 原生循环 checkpoint 上做最小可否决实验；若后续有可信的 20–40B 同架构模型，再评估接入。

| 优先级 | 候选 | 真正的新变量 | 产出 |
|---|---|---|---|
| P0 | G0：内容条件化整块更新 | 匹配难度与 margin 后，原有控制器有效更新量能否因果修复任务 | 决定是否值得训练新门 |
| P0 | K0：双银行混合历史 | 首遍长 KV＋当前遍真实近期 KV，两个版本在同一 softmax 内竞争 | 质量先行；约1.6 GiB理论毛容量 |
| P1 | Q0：跨遍联合校准 | 同一专家权重，以真实各遍激活等预算校准 | 仅随下一项有效量化/训练研究进行 |
| P1 | G1：冻结底座、实际多遍训练 | 深教师＋动态更新小门，等算力孪生对照 | 有能力/整题用时证据才扩展 |

四项均为独立实验建议、flag 默认关闭。GPU 运行和训练需要另行批准，不打乱现有生产和台账。

## 1. 可复核基线与发布证据

- [官网模型卡](https://huggingface.co/zai-org/GLM-5.4)，初始实际权重 [cd20088dd857fdd2f08cf7a040e7d82a1133e32c](https://huggingface.co/zai-org/GLM-5.4/tree/cd20088dd857fdd2f08cf7a040e7d82a1133e32c)，[config](https://huggingface.co/zai-org/GLM-5.4/blob/cd20088dd857fdd2f08cf7a040e7d82a1133e32c/config.json)，[权重索引](https://huggingface.co/zai-org/GLM-5.4/blob/cd20088dd857fdd2f08cf7a040e7d82a1133e32c/model.safetensors.index.json)。索引 282 个分片，780,221,386,756 B=726.64 GiB 张量载荷。最新 e123c583 仅更新 License。不能将模型权重载荷等同运行时显存。
- [官方研究博客](https://z.ai/blog/glm-5.4)（11-23）：从已预训练底座继续训练，控制门、混合 KV、跨遍索引共同学习；1B/4B/30B/750B 逐步验证。HF 所引 arXiv 2602.15763 是 GLM-5 系列报告，不是 GLM-5.4 完整训练配方；尚无完整可复刻损失权重、训练数据、迭代成本。
- [Transformers day-0 PR #52355](https://github.com/huggingface/transformers/pull/52355) 此时仍 open；固定源码 [253bd4a](https://github.com/zRzRzRzRzRzRzR/transformers/blob/253bd4a79290501c0b8872347e2ce5a15a237566/src/transformers/models/glm_loop/modeling_glm_loop.py)；[SGLang 同期支持](https://www.sglang.io/blog/glm-5.4-day0-support)、[vLLM 同期支持](https://vllm.ai/blog/2026-12-23-glm54-day0)、[部署配方](https://recipes.vllm.ai/zai-org/GLM-5.4)（nightly 0.37.0 或专用镜像）。不将预览支持当稳定 pip 已发布。
- [最新许可](https://huggingface.co/zai-org/GLM-5.4/blob/e123c583d8cea643b7fec941d9b4b925a4ca4c2b/LICENSE) 是自定义 GLM-5.4 License，不是 MIT/Apache；要求保留声明，并对满足营收门槛的 MaaS 商用者额外审核（最新版连续12月超过10亿美元；初版100亿美元已过时）。借鉴数学和测试，不复制未经审查的实现。
- 本机项目动态核实：引擎 [ef90d89626d868e135f58d31d1f5b62d1d42cdd1 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)；台账 [44ddfe22cfee4e95f9e17901f2263b234d25c0b8 4090-report v3.0.504](https://github.com/lkyprogramer/CodexGame/tree/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger)。生产为 Qwen4 v503，历史实测与当前部署分开叙述。

## 2. 底层架构与硬件现实

| 属性 | GLM-5.4 | Inkling A1/A4 | Loop Qwen4 v2.2 |
|---|---|---|---|
| 物理主干层数 | 78 | 24 | 40 |
| 执行顺序 | 26+28×2+24=106 | 6+12×R+6，R3=48 | 40+16×(R−1)，T2=56,T3=72 |
| 核心状态 | 残差继续；每轮入口学习标量门，出口融合 | 每遍从 prelude 重启，上遍 block/message bank 控制 | 四流 HC、低秩 adapter、pass/rem mixer |
| 历史 | 首遍 DSA 长程，次遍复用索引和远程 KV＋自身128窗口 | 各 visit KV/conv 独立，现有 SWA ring | 每额外遍 12 GDN＋4 QSA 独立槽 |
| 训练 | 预训练底座继续训练架构 | A1 固定3遍；A4 1–5遍训练，3遍后训练 | 外部 v2.2；本机不具部署收益 |
| 动态深度 | 固定2；β控制写入而不是跳计算 | A4可请求级改深度，早退需补历史 | 旧线已 STOP |

754B 总参数（含视觉与 MTP），256路由专家选8，加共享专家；hidden6144，64头，MLA latent512，DSA top-2048，1,048,576 context。公开 active 参数口径 vLLM 约32B，RadixArk 约42B physical /56B repeated-compute-equivalent，不把它当作精确逐 token FLOPs 或存储容量。

4090+62.5GiB RAM 不适合全模。官方 MXFP8 张量载荷 726.64GiB，NVFP4 约434.18GiB；即便全模型理论2-bit裸权重也需175.55GiB（忽略元数据与临时空间）。不下载全模、不承诺单卡速度。真实 Day-0 SGLang 是8卡 GB300/B300/H200 等。其 540.2 tok/s 是 8×GB300、TP8、NVFP4、GSM8K贪心、NextN 5步加图融合；vLLM AgentX 的465tok/s/user是12卡、K7及合成接受长度；高并发65.6K tok/s/GPU是输入+输出、约97%前缀复用，均不是4090对照。[SGLang](https://www.sglang.io/blog/glm-5.4-day0-support)；[vLLM](https://vllm.ai/blog/2026-12-23-glm54-day0)。

## 3. 门控 Progressive Update：为什么不是再跑一次

### 3.1 精确代码与真实权重

每轮 r 入口：β_r = sigmoid(W_r RMSNorm(x_r)+b_r)。完整运行共享28层得到 z_r，出口 x_(r+1)=x_r+β_r(z_r−x_r)。每 token 每轮一个标量，非逐层、非逐维；总参数2×(6144+1)=12290。β 不决定是否执行计算，内部 K/V 在计算中仍产生。[Transformers 721–773](https://github.com/zRzRzRzRzRzRzR/transformers/blob/253bd4a79290501c0b8872347e2ce5a15a237566/src/transformers/models/glm_loop/modeling_glm_loop.py#L721-L773)；[SGLang 290–309](https://github.com/sgl-project/sglang/blob/d02244e9373bc948a5e4ae218b7f9c2c0b087240/python/sglang/srt/models/glm_loop.py#L290-L309)。

两路子代理独立 HTTP Range 读取了官方 [第1分片](https://huggingface.co/zai-org/GLM-5.4/blob/cd20088dd857fdd2f08cf7a040e7d82a1133e32c/model-00001-of-00282.safetensors) 中的完整两组门张量：bytes 1903173240–1903197819，206 返回24580B；SHA256 97bc225e5de70723eb10c43bcdd551634f27dbed5919cc0f1e58eefbde1754c8。BF16 weight[1,6144]+bias[1]；L2范数首/次0.27458/0.17185，bias −0.0334473/−0.0149536，权重余弦−0.11673。两组确为不同且非零的训练参数。仅在归一化输入为零时 sigmoid(bias)≈0.49164/0.49626；**不是实际门值均值**。官方称首遍更保守、次遍更强且难 token 首遍增幅更大，实际需要真实 hidden 证明。不能从权重大小推导难度或稳定收敛。

### 3.2 为什么这与本项目不同

- [Inkling forward](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L1716-L1747)：每遍回到 prelude 并用上遍 block bank / bank_out 产生逐层消息，gain/forget 可正可负；不能直接复制 GLM 的整轮 residual 继续语义。
- [Qwen4 v2.2 loop_ref](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/qwen4/loop_ref.rs#L3-L20) 已有 prelude anchor、按遍/剩余遍数逐元素门、RMS 匹配和 mixer；不是没有门。但 GLM 真正从当前 token 的区域入口计算独立标量更新。
- [T58](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L381)：A4 相邻增量余弦中位−0.456，99.7%负向；正外推留出约0.927（门0.967）失败；早退1.03%失配略过1%门。A1 R2出口0.759，更不适合。GLM 表明可以学习步长，不证明现有 A4 动态系统收敛或现成门可直接迁移。
- [既有 R5/R6/R10](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/06_loop_research.md#L64-L74) 已规划 controller消融、早停、局部稳定性；新 G0 是相对难度匹配后检验有效更新量是否有**超越现有 probe 的新增因果信号**，不再重复早退。

### 3.3 G0 最小诊断合同（先做这一个）

先 A4、A1 对照。64–128 组独立 dev fixture：同张64节点有向图、同终点1/2/4/6/8 hop、同长度和答案 token 格式＋能执行评分的代码题；按图seed/代码模板拆分，不用LPW07封存集调参。固定 teacher-forced prefix，记录 pass、logical pos、原生 gain/forget、标准化边界 ||Δh||/||h||、正确 token margin、正确中间节点 probe、路由及 coda lens。用常数门、原生、同难度/位置内打乱门、正确 donor 与随机等范数消息做控制，一次只改一项，单点干预后重算下游；持续干预重建该臂自身 KV/conv。

先问匹配 baseline margin/熵后，更新量是否提升正确修复预测（建议门：holdout PR-AUC +0.05 且聚类bootstrap CI下界>0），以及真实中间节点干预是否使后续答案按预期改变。若无新增信号 HOLD；不能仅因 probe 可读就称推理发生。额外训练只有在有信号时才进入 G1。记录每遍实际计算时间、完整 coda/head 成本；不把 shadow lens 当真实浅模型。

## 4. 最有价值的系统新机制：双银行循环注意力

### 4.1 正确数学

第二轮查询用第二轮新 hidden 重新计算。第一池：首遍同物理层的 top-2048 位置的 K/V；第二池：当前遍自己的最近128位置（含当前 token）。相同逻辑位置可以出现两次，是不同版本而非重复错误。两个池通过同一 softmax 竞争，不能取平均、去重、覆盖或直接复用首轮输出。若 o_i 为各池归一化 attention，l_i 为 logsumexp(scores)，m=max(l1,l2)：
    out = [exp(l1−m)*o1 + exp(l2−m)*o2]/[exp(l1−m)+exp(l2−m)]
理想实数中等价于拼接一次 softmax；vLLM 先在 MLA 512维 latent 合并再做一次上投影。[Transformers attention 397–445](https://github.com/zRzRzRzRzRzRzR/transformers/blob/253bd4a79290501c0b8872347e2ce5a15a237566/src/transformers/models/glm_loop/modeling_glm_loop.py#L397-L445)；[SGLang LSE merge](https://github.com/sgl-project/sglang/blob/d02244e9373bc948a5e4ae218b7f9c2c0b087240/python/sglang/srt/layers/attention/dsa/dsa_loop.py#L1988-L2018)；[vLLM dual pool](https://github.com/vllm-project/vllm/blob/2f98c38c50381499e16c0cde6c2a3528cc8362a1/vllm/models/glm_loop/nvidia/attention.py#L2399-L2468)。

本次做了 CPU 数学 sanity：seed54、32+8随机score的两池 LSE merge 与拼接结果差0.0。只验证数学小例子，不是 GPU/模型质量结论。Inkling 的显式 attention sink 两池只计一次；当两份 K/V 完全一样，重复该位置会让其 softmax 权重隐式获得 +ln2 的 logit 优势，必须设负控。

### 4.2 本机容量收益上界（不是性能承诺）

GLM 假定每 slot 每 token 相同载荷 c，naive106Nc vs hybrid(78N+28×128)c，在1M时长历史理论少26.4%。实际 block rounding、精度、元数据、MTP、临时空间另计；vLLM 的某些 PCP×DCP preset 还设 loop_kv_cache_swa:false，不能把逻辑 mask 视为实际释放。

Inkling A1/A4 物理全局层5/11/17/23，其中11、17处于共享 core。R3共8全局+40 SWA slots；只有后两遍的4个全局 slots 可缩短，原有SWA片不重复优化。[slot/ring](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L133-L180)；[KV8 容量](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/model/src/inkling.rs#L522-L528)。历史 A1 FP8 KV 行 2×(8×128+8×4)=2112 B/pos/slot。

200K=204800：4×204800×2112/2^30=1.6113 GiB 毛上界。W128、tmax2048例，64行对齐后2176行/ring，4个约17.53MiB，新载荷净节省≈1.594GiB（不含 buffer/metadata）。W512/2048分别需20.625/33MiB。A4 200K未按此测试，不能说实测释放。Inkling 无GLM DSA，后遍仍扫首遍长历史，所以空间节省不代表 decode 提速。

### 4.3 K0 唯一真正的新 R4-D 消融

[旧 R4](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/06_loop_research.md#L67) 已含 per-pass、last-history、first-pass，不能重提共享 KV。新对照如下：

| 臂 | 历史 | 用途 |
|---|---|---|
| A | 当前遍原生全长 | baseline |
| B | 首遍全长 | 旧 first-only 诊断 |
| C | 首遍远端与当前遍近端，不重叠 | 每位置一份 |
| D | 首遍全长+当前遍真实近端，联合 softmax | 新 GLM-like |
| E | 首遍全长+首遍自身近端重复一份 | 控制重复键带来的 recency bias |

保持相同 later-pass Q、相对位置、独立 conv；查询窗口 [p−W+1,p]，只可见当前/过去；不能读未来行或被拒绝的候选。R3扩展为每个后遍真实自己的窗口，GLM官方只有2遍。先单层11或17、单次访问、8K/32K shadow；W128/512/2048 在 dev 冻结选择，不能假定128通用。

[R17 旧负证据](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L382)：prefill 第3遍不执行，将第2遍 KV+conv 整块复制，A1三长度KL .0280/.0621/.0636 vs .0061/.0050/.0057 门，失败。A4短档≈噪声。D 计算完整深度、保留真实当前遍局部，既非R17也非无损换缓存。T28远距稀疏（oracle保远块1/8）已有漏质量，勿引入DSA top2048裁剪；T61 first-pass候选复用DEFERRED。

### 4.4 质量／工程验收

1. CPU：拼接oracle、empty/all-masked bank、同位置双版本、sink once、边界/环wrap、chunk vs token prefill、verify accept/reject/rollback/tail；分开数学误差与新目标差异。
2. GPU若获批：teacher-forced按R17门 mean KL≤max(2×噪声,.005)，p99≤max(2×噪声,.05)，top1/margin 按长度报告；不过停止。再真实自由生成≥2K、任务代码执行/长检索/多跳/工具格式、自然停止与复读率；独立配对 NI CI下界≥−1.5pp，不能用 teacher-forced 代替真实历史。
3. D 必须优于纯重复或替换控制，再考虑128K/200K、分块/回滚、多 session；额外净显存节省≥1GiB且实测 P95任务时间比≤1.03，并带来真实容量价值；不假设吞吐必然获益。
4. 建议实验开关 ASTRAL_EXP_LOOP_DUAL_BANK 默认 off；cache identity 绑定权重/pass/窗口/精度/历史语义。撤回时重新构建 session，不混用旧缓存，不修改生产。

## 5. 跨遍索引共享：有条件的 Qwen4 学习项

GLM 第一遍每四层共享一次全索引，第二遍同物理层复用第一遍选集，仍重算自己的 query 和注意力。MTP 也可复用对应选集。[源码736–769](https://github.com/zRzRzRzRzRzRzR/transformers/blob/253bd4a79290501c0b8872347e2ce5a15a237566/src/transformers/models/glm_loop/modeling_glm_loop.py#L736-L769)。Qwen4 的512×4 pooled block QSA 与 GLM2048 raw token DSA 不等价；后遍 query 改变可能漏掉关键块。普通生产只有一遍，不能直接获益；Inkling没有该 DSA。只有新的 loop checkpoint 真正产生任务价值，且 index stage 占比显著时，做同prefix跨遍选集 overlap/正确键 recall/漏键概率质量/难度分层诊断，严格 causal 与 tie，优先保留现有精确路径；不重开 T61、DoSA exact compaction 或旧 Q1。没有新权重质量信号就不单立 GPU 项。

## 6. 多遍激活联合校准（不是再换一次量化）

[RadixArk NVFP4](https://huggingface.co/RadixArk/GLM-5.4-NVFP4) 与 [SGLang day-0](https://www.sglang.io/blog/glm-5.4-day0-support)：用512×2048=1,048,576 tokens 覆盖两遍激活，共19,200物理路由专家、57,600投影；统计为两遍合计覆盖，并非每遍各全覆盖。共享专家、attention、门、NextN等保持高精度。Miles 回放按实际遍区分专家路由。相同权重不代表相同输入或专家ID。

本机 R3/R8已规划路由、量化传播，T15已有 trace；上次 Coda Mixed Precision 是 MXFP8→Q8_0 末层转换误差，不同问题。新变量：同一物理专家的同一份权重，以等采样预算首遍 vs 联合多遍量化校准。A4 官方已原生 NVFP4+MXFP8，转BF16不等于未量化原权重；没有同源较高精度原始资产，不做伪校准。将诊断附在原本批准的后续训练/表示转换，不另排GPU项目。

记录 (checkpoint,layer,pass,expert,activation_kind)，各遍8/9 margin、Jaccard、覆盖率、激活分位、误差与真实路由。等样本数/bit/codebook，A首遍、B联合、C预注册后遍加权。固定路由与自由路由分别评估；KV/门/草稿不改。只有同容量下独立任务质量改善、或有限降精容量改善而质量不退才推进。Blackwell W4A4/SM100融合不能直接搬SM89。

## 7. 训练证据与成本：GLM 正例不推翻本机负例

[官方30B对照图](https://cdn.bigmodel.cn/markdown/feishu-66636cb34d-3.jpg)，相同参数量但循环组总训练算力多约10%，200K长上下文SFT后评估；从图读取：

| 任务 | 普通→loop正确率/分数 | 输出长度变化 |
|---|---|---|
| AIME25 |19.17→30.42 +11.25pp|−2%|
| GPQA-Diamond |47.58→56.26 +8.68pp|−11.7%|
| AA-LCR |40.33→47.67 +7.34pp|−9.7%|
| MMLU-Pro |71.65→75.05 +3.40pp|−14.9%|
| IFBench |50.20→53.47 +3.27pp|−13%|

AIME 最大质量收益但输出只短2%；说明能力–算力折衷，不是普遍提速。若所有层耗时相同，GLM 106/78≈1.359，至少减少26.42%总输出才能抵消额外层访问（忽略缓存/索引/草稿及prefill，非官方速度）。真实成本需看完成同质任务的墙钟。

LQ-R03 [原始 stats](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_21f_20261209/lqr03_run/stats.txt)：T3 总输出 agentic1170→1045.7（−10.6%）、HEF464.9→424.9（−8.6%），wall/token≈1.92，两类需总输出少约48%才回本，未达到。T2 总输出−14.4%/−18.0%，约1.5×每token成本需少33%。仅 thinking tokens下降不等于总输出下降。[12-16 Q1](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L3351-L3364) 进一步确认六个同算力比较无信号；stock+low更低成本领先14–47pp，direct多跳组合T3+0.7pp[−4.7,+5.3]。F1.perm/F3 direct截断未有效测、low段未跑，结论仅对旧v2.2。当天 stock/T2/T3无草稿230/155/121 tok/s，部署带draft约640；T3同生成时间需输出≤52.6%无草稿或≤18.9%当日部署，不外推当前v503。

**我们自己的真实正证据是 [LPW07 W31](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L393-L399)**：同779题、98步、3 seeds，sealed768，R3 W31−S11 +4.86pp CI[2.44,8.42]，R1 +3.34pp。W31 是单遍学生从三遍教师监督，不能声称已训练跨遍门。它使后续真正多遍训练值得研究，但 R1绝对质量仍待与原生R3比，长上下文与草稿未验。

### G1 有条件训练合同

G0 先过；训练只在实验环境。固定 A4、共同数据/顺序、R3教师、固定 Q/O LoRA 参数集或小门预算（若加门则对照也有同等参数预算）、同 optimizer/steps/data seed。至少三臂：W31式 R1 深教师基线、真实 R2/R3 无内容门/常数门、真实 R2/R3 内容条件门。两后臂匹配实际 token×pass、训练 wall 与参数；不同深度基线单列实际成本，勿把额外算力算成门收益。先小 dev，冻结门设计与选择后再独立留出，不用既有封存集调参。要求质量增益 CI lower>0、 R3能力不退（NI −1.5pp）、R2/R1真实生成及重建历史；若要替代现有全深+DSpark，则完整任务正确率非劣且≥10%整题墙钟改善、P95≤1.03，含草稿兼容与长上下文。初次训练预算仅在获批后按现成 LPW 成本重算；无信号不扩展。

有社区独立结构小型参照 [GLM5.4-5B-1130](https://huggingface.co/jm2787/GLM5.4-5B-1130/blob/8c2df57/README.md)（非官方小模型/非旗舰蒸馏，3+2×2+1、约10.8GB checkpoint，4K且每token重算前缀）。若确需训练门行为对照，先静态审计 pinned remote code 和SM89依赖；不能作为性能替代，也不在生产安装。

## 8. 系统实现真正值得保留的规则

- 权重物理层共享，KV/conv/graph/checkpoint按执行 visit 标识，而不是 layer_id。Inkling已经具备 n_slots/visit_slot/ring，不重复造拆槽调度器。
- 草稿特征按实际执行slot（vLLM GLM DFlash2 taps 82/88/94/100/106），不能直接用物理层号；跨遍依赖、reject、回滚必须保持。我们已有 DSpark/DFlash2 和 T45 等正确性门。
- GLM 第二遍 fused kernel SM100/103，特化 TP≥2，含跨卡 allreduce；本机SM89单卡不搬硬件特化。可借数学 LSE 合并及 pass-aware tracing，先参考实现、后根据profile决定是否融合。
- 同组专家两遍路由独立；不得将相同激活或索引选集错当成专家输出复用。
- GLM 在8×B300同1K/256固定负载3步draft比5步快（328.3 vs320.1 tok/s），虽然5步接受更多；与我们 C3a 8行、C3b>8 行已结案的原则一致。生产继续以实际提交token/round wall、主会话P95为准，而非盲求接受长度。

## 9. 可执行顺序和停止线

1. 先 CPU 确认 gate/slot/两个bank数学、版本与证据，核实是否有可用的合法历史 trace。T15既有 trace 并不保证完整真实跨遍 Q/K/V，缺则记 BLOCKED 等授权采集，不承诺凭空复原。
2. 优先 G0（机制判断）与小规模 K0（容量假设，独立语义），先 dev 与固定前缀，一次只改变量。实验设计不需要旗舰权重、GPU亦未申请。
3. 若 G0无增量，不训练。若 K0不过质量，不写 ring/fusion 或服务；若过且有真实容量需求，再进行 GPU合同、长序列与回滚。
4. Q0 仅附下一次真实量化资产/适配器训练，不重新量化已压过的 A4 伪造原始权重。G1仅在通过机制门且确有可比训练资源时执行。
5. 新目标留在独立实验分支，baseline/配置/权重hash固定，后续回滚只关闭flag、清除对应实验session。任何模型质量改变公开标注非无损。禁止凭旗舰评分替换Qwen4生产。继续关注真正发布的较小同架构权重、官方训练方法和跨遍缓存后续证据。

**最终判断：** GLM-5.4 的开放意义是，我们终于可以检查训练过的循环门和真正的双历史银行语义，而不是停留在概念宣传。对自己的原生 Inkling 研究，最有区分力的新实验是 D 相对 C/E 的跨遍历史消融，以及 G0 难度条件的更新量证据。对已经高度优化的普通 Qwen4，当前不需要改变部署或重新跑已失败 adapter。
