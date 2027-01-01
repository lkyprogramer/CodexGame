# FROST × MultiFloat × OptiQ：Qwen4 / Inkling 单 RTX 4090 等字节量化质量探索方案

**版本 1.0 | 2027-01-01（北京时间） | 独立研究计划，非部署指令**

本文件整合三位 Astra 6.2 Max 的独立源码审计和主审交叉核实。目标是在现有显存、内核、上下文及真实任务约束下，进一步改善模型质量，而不是引入另一套量化格式。**全部新实验 NOT_RUN；未修改引擎、生产权重、配置、硬件、台账或现有实验队列。**

固定取证版本：

| 对象 | 固定 SHA |
|---|---|
| [用户引擎 main](https://github.com/lkyprogramer/inkling-4090-engine/tree/0e0f3e7041368a412c7a1033a574ce223da0e9dd) | 0e0f3e7041368a412c7a1033a574ce223da0e9dd |
| [CodexGame 4090-report v3.0.561](https://github.com/lkyprogramer/CodexGame/tree/3f333ab005f202bd06a5224223d33085a6d8da9b) | 3f333ab005f202bd06a5224223d33085a6d8da9b |
| [Tundra v0.3.0](https://github.com/alesha-pro/Tundra/tree/2c2b251d6cf02d5f981d0e074efbb23d77af213d) | 2c2b251d6cf02d5f981d0e074efbb23d77af213d |
| [FROST 模型](https://huggingface.co/alesha-pro/Qwen4-35B-A3B-FROST-Uncensored-GGUF/tree/92556e2207e49fdeddb5cb1892525d1bbdeb60f4) | 92556e2207e49fdeddb5cb1892525d1bbdeb60f4 |
| [MultiFloat / BSMF](https://github.com/srose69/mf/tree/83ad8fd30afb3562e90a277e38de00bacae1a15e) | 83ad8fd30afb3562e90a277e38de00bacae1a15e |
| [MF论文与实验证据](https://github.com/srose69/mf-paper/tree/cdd06292a2ee3b4363ec76fd0d2af04fcd345348) | cdd06292a2ee3b4363ec76fd0d2af04fcd345348 |
| [OptiQ](https://github.com/srose69/optiq/tree/9c643016cd303a447dbedbffa9f325af64703001) | 9c643016cd303a447dbedbffa9f325af64703001 |

硬件：RTX4090 24GiB（Ada SM89），Xeon Silver4216 16C/32T，62.5GiB可用RAM，PCIe Gen3×16，已测pinned H2D约8.1GB/s、显存946GB/s。Qwen4-35B-A3B 为生产主线；Inkling-2-Mini R3为既定研究线。执行时先重新核对源码/台账及 MQ 结果，不要求恢复到本文旧版本。

## 1. 执行结论与优先级

**最推荐同原生 GGUF 类型、同物理字节的量化优化。** 借鉴 OptiQ 对真实 token 的异常误差及多专家合成输出的关注，MF 的最终离散尺度优化思想，以及 FROST 的投影分角色和冷专家校准经验。尽可能保留现有 Z10 或经 MQ 实际选定的基线、CUDA执行路径和并发容量。新编码格式不优先；无SM89同条件质量与收益证据，不宜更换现有模型。

| 工作包 | 优先级 | 做什么 | 开始条件 |
|---|---|---|---|
| EQ-00 | P0 | 冻结身份、样本和既有量化生成器 | CPU只读 |
| EQ-01 | P0 | 实际路由同token多专家+shared合成误差诊断 | 可信路由/参考已有资料；优先 |
| EQ-02 | P0 | 同格式最终合法尺度及码字局部重选 | 先审查真实生成器，缺口成立 |
| EQ-03 | P1 | 冷专家有效样本量、投影条件化与等字节分配 | MQ结束后并入ZeroLattice ZL-03 |
| EQ-04 | P0 | 长尾指标、真任务、运行时与双会话验收 | CPU指标先行，GPU在当前队列之后 |
| EQ-05 | P2 | FROST/BSMF新格式储备、同形微基准及ABI安全 | 仅有独立质量/容量信号后开 |

**红线：** 保留FP8 KV、现有上下文、日常xhigh、独立会话状态与Inkling原生R3；不通过改变thinking/token预算、减少上下文、降精KV、牺牲工具正确性或专家spill换收益。不能直接根据FROST的投机吞吐预测4090，也不能根据SQNR/KL推断真实任务提升。

与之前 ZeroLattice 文档的关系：ZL-03 已提出等字节逐专家/投影分配。本文件的新增是**固定每个tensor量化类型和物理字节，再优化合法码字**及合计误差诊断，不再立逐层混合精度项目。EQ-03作为ZL-03细化；ZL-02的原生状态负控保持原计划，不因量化重新建立回滚状态机。

## 2. FROST：模型、真实字节与性能质量

### 2.1 编码

HF 79.9K参数是索引到321,376字节的可选控制向量，而真正主分片为35B模型权重。Uncensored控制向量独立、可选，本方案不启用，不把行为改变混入质量。

FROST3 GGUF私有类型160每128个权重60B；FROST4类型161每128个权重74B，即3.75/4.625bpw；FROST3.5 gate/up用160、down用161，平均4.0417bpw。每块16组×8值，码表索引、量化码和块尺度共同编码，尺度符号用于选择表bank。不是标准既有IQ3_S、IQ4_XS，GGUF容器相同不等于可直接加载。

| 版本 | 首分片字节 | GiB | 实际 routed bpw |
|---|---:|---:|---:|
| FROST3 |18,450,588,704|17.18|3.75|
| FROST3.5 |19,624,993,824|18.28|4.0417|
| FROST4 |21,973,804,064|20.46|4.625|
| UD-IQ4_XS 上游对照 |未取字节清单|19.11|混合|
| GSQ-RCO IQ3_S 本地 QX2-K |以本地清单为准|15.47|混合|
| Dynamic3.5 UD-IQ3_S 本地 |以本地清单为准|17.10|混合|

三种FROST共用11.52十进制GB≈10.73GiB CPU IQ4_NL ngram，另有草稿、CPU vision等。不能用首分片体积直接推断实际VRAM，尤其用户使用不同PLE和overlay。转换器确实对down升精度、dense多用Q8；但F3.5的3bit码表采用ZERO，F3默认FREE，**F3→3.5不是纯down调精消融**。从源码看 Tundra 的FROST是独立MIT实现，MF是数值格式启发、OptiQ是评测方法启发；FROST4 GPTAQ不等于OptiQ产物。[1–3]

### 2.2 上游同条件性能

RTX3090 300W，Tundra0.3.0，32,768-token INT8 cache，43输入128输出，3轮中位，不含加载/预填；非4090、非长上下文多会话。

| 版本 | Plain T=0 | DFlash2 T=0 | DFlash2 T=.8 | PP8192 |
|---|---:|---:|---:|---:|
| FROST3 |176.7|237.5|235.5|5757|
| FROST3.5 |176.6|238.2|230.4|5731|
| FROST4 |172.3|186.6|207.5|5671|
| UD-IQ4_XS |180.8|213.3|206.3|5850|

F3.5对UD的plain慢2.32%，T0投机快11.67%，PP8192慢2.03%。差异可能来自草稿接受率、目标分布和轮数，不是单 kernel 提速。36组贪心 paired plain/spec一致（1920 tokens）只证明各自量化的验证路径在这些输入相同，不能证明对应不同量化结果一致。

容量测量单请求填至容量前256token、生成64token、10,240专家在load/decode常驻，prefill可临时借用显存，CPU vision：

| 版本 | INT8最大点 / 峰值MiB | FP16最大点 / 峰值MiB | K8 V4最大点 / MiB |
|---|---|---|---|
| F3 |262144 /22377|229376 /24169|262144 /21777|
| F3.5 |262144 /23553|163840 /23915|262144 /22901|
| F4 |131072 /24285|65536 /24145|163840 /24289|

F3.5的261888重复文本长测189.6tok/s；F4的130816输入后207.7tok/s。F4要262144时需主机KV：98304 resident、2.58GiB pinned、261888重复文本+64生成，195.6tok/s，峰值24111MiB、cache hit83.6%。不是双路独立长会话，也不是用户xhigh真实任务。K8/V4容量结果不能推翻本地v561低位V否决。

### 2.3 模型保真度

固定BF16参考、主集48 prompts/24,249 positions，独立留出32 prompts/7,738 positions。CVaR1%是最坏1%位置的总变差均值。1-nat flip是teacher第一名领先第二名至少1nat而候选改变第一名。

| 版本 | 主集CVaR1% | 主集翻转 | 留出CVaR1% | 留出翻转 | p_teacher≥.90翻转 主/留出 |
|---|---:|---:|---:|---:|---:|
| F4 GPTAQ |.4259|94|.3968|17|9/0|
| F3.5 |.4973|162|.4878|31|11/3|
| F3 |.5535|194|.5127|39|17/4|
| UD-IQ4_XS |.4761|125|.4455|22|12/2|

F4 mean TV 主/留出.03309/.03101，UD .03637/.03342；但17 vs22个翻转不是显著编程任务优势，也缺满足teacher置信阈值的分母。F3.5质量并未优于UD-IQ4_XS，F3更弱。暂时没有与Z10同一模型/量化、真实agent及SM89条件的能力证明。[1][2]

### 2.4 以本机专家实际字节重算

Qwen4 40层×256 experts×3 projections×2048×512 =32,212,254,720 routed参数，不含shared、dense、PLE、head。裸专家字节 = N×bpw/8；GiB除2^30。执行时由真实tensor manifest再核算padding与pack。

| 方案 | 仅专家GiB | 对 Z10 约14.209GiB增量 |
|---|---:|---:|
| 现用较低精度专家 |约12.219|−1.990（由QX5差值反推）|
| Z10实际GGUF专家文件 |14.209（15256789824 bytes）|0|
| F3理论payload |14.0625|−0.1465|
| F3.5理论payload |15.15625|+0.9473|
| F4理论payload |17.34375|+3.1348|

新格式可能额外需要码表、pack、索引、GPU workspace、对齐与图副本，故裸payload不是完整驻留。现Z10 QXP池4310MiB，least free531MiB，下限448MiB，只有83MiB余量。F3.5约增加970MiB，等资源条件不支持；F4更不支持。F3节省约150MiB但没有真任务质量证明。**结论：不直接替换。**

## 3. MF/BSMF：有价值的是编码搜索与精确参考，不是直接移植后端

MF以分段均匀整数格点表达低精度数字，BSMF加块/行等尺度，权重4/6/8bits，块8/16/32，真实成本约w+4/b bpw，另行尺度、padding/header。MF8-A/MF16-A每32值比例字节，整数点积累加后舍入输出。所谓exact/bit-identical指对同一量化输入计算一致，不是量化后等价BF16、不是工具任务一致。

论文Qwen3.5-0.8B第11层7个权重矩阵：

| 格式 | 实际bpw | SQNR |
|---|---:|---:|
| BSMF4 b8 |4.502|23.42dB|
| Q4_K |4.500|22.64dB|
| NVFP4 |4.500|20.49dB|
| BSMF4 b16 |4.252|21.92dB|

b8仅在特定样本比Q4_K高0.78dB，b16体积较小却更差。尺度消融：在同表示字节中找最小重建误差的尺度比取最近log-scale高0.89dB，比从不裁剪高1.71dB，整tensor拟合码表仅+0.03dB。是单层小模型不是 Qwen4 MoE、长上下文、真实任务。此结果支持检查最终尺度的选择，不支持新格式全面优越。[4–6]

GPU基准是P4 Pascal SM61 实测读带宽148GB/s，BSMF4b16 N1=124GB/s（b8=130）；N8的1832Gop/s是算子吞吐而非tokens/s。GTX1080有后续结果，没有SM89真实整模型。dp4a指令可在Ada运行，但与本机Tensor Core内核不等价。当前MF Profile Q使用64×64 GEMM tile，1–8小行可能浪费；公共LinearOn还拆两或三个激活平面，存在额外kernel和workspace。不能借其exact承诺直接认为本机数值更精确或速度更快。

本机已实现原生IQ3_S、IQ4_XS、Q4_K、NVFP4及int8 prefill，最小路径是**只改编码**。未来如引入新格式，可借鉴独立CPU整数oracle、故意注入尺度符号和累加错误应使测试失败的验收模板。现阶段不新开发BSMF或MF激活/KV后端。[7–9]

## 4. OptiQ：不更换格式的质量优化思路

OptiQ从 llama.cpp 衍生（上游8e821c7），是离线校准和搜索工具，支持标准GGUF K/legacy/IQ类型，包括IQ3_S、IQ4_XS、Q4_K等。直接选择现有表示合法的码字、符号及尺度，考虑真实激活、路由后的专家贡献与尾部异常误差，输出标准GGUF，未被原codec支持的张量依配方处理。它不是新的CUDA推理后端。评估是把候选放在相同参考轨迹上打分，不是让量化模型独立完成真实工具任务。新研究重点不是复制其受限代码/数学表述，而是使用自有基础误差指标独立验证假设。[10–19]

### 4.1 为什么关注实际合成输出

设token t的实际路由集合S_t，r(t,e)为模型真实combine时的权重；冻结同一输入后，delta(t,e)为专家低精/可信高精参考输出差向量，g_t为共享专家的实际门。处于真实线性合并节点时，独立诊断的实际输出误差就是：

    u_t = sum_{e in S_t} r(t,e) * delta(t,e) + g_t * delta(t,shared)

这是一般线性组合定义，不是复用OptiQ原创推导。必须确认当前模型真实合并、HC、门权重、归一化与非线性顺序。存在非线性时在合适的中间位置独立比较，不可将前后所有误差硬相加。

独立专家误差范数平方的和忽略了同token交叉项，实际误差可能同向放大也可能相互抵消。只有当group评分确实比独立专家MSE或频率更善于预测**新留出**的高置信翻转和真实工具错误，才进入搜索。不要为使校准误差抵消而在多个专家上拟合偶然关联；必须用未知任务测试泛化。

### 4.2 上游制作成本和证据边界

作者离线Q4_K制作：2×48GB SM89，CUDA12.4，约100万token（1011×1024序列），8并行。普通layer4 237.9s，layer0 218.2s，PLE layer1 845.9s，layer22/32/33/35重层780–1136s；layer4 gate/up capture24+search26.7s，down组capture13.1+search39.3s。更低q2_K/q3_K layer3输出组509.6s，缩小问题行后122.8s。这些是制作时间，不是推理性能；用户单24GiB不等价双48GB。

实现中确实存在Qwen4Exp的阶段分解、group output、目标和码字网格搜索；layer sweep按误差和MiB估算，与本地ZeroLattice等字节分配有重合，不必单开。OptiQ文档所谓无teacher forcing是参考回答不是固定数据集标签，实际把参考生成的续文作为候选输入打分；不是闭环执行。Inkling只公开复验L5–8，跨OS layer0字节一致也不是三遍R3能力质量。不能用其作者指标替换本地MQ。

## 5. 本机当前真实实验与排重

### 5.1 QX一路到Z10已经完成什么

QX2-K固定同Q8_0参考，同llama.cpp、同ngram表、128段对话24989输出位置、最长24576：

| 整文件 | GiB | 平均KL | p99 | Top1一致 |
|---|---:|---:|---:|---:|
| GSQ-RCO IQ3_S |15.47|.0214|.264|96.07%|
| Dynamic3.5 UD-IQ3_S |17.10|.0136|.170|96.62%|
| GSQ-RCO Q3_K_XL |17.48|.0161|.195|96.78%|

QX3只换0–39层专家，其它Q8_0，现用expert KL .0204；NVFP4多4.66GiB KL.0123；v3.5全专家多2.23GiB KL.0119。QX1真任务NVFP4约+5.6pp但无法保双/三路长会话。QX5选择Z10（0–29/35–39用v3.5，30–34保留现有）多1.990GiB，平均KL .01223、回收比例1.005 [0.912,1.118]。全v3.5 .01188/回收1.048（+2.234GiB），区间重叠，不宣称有统计显著差别。

**Z10已在14层down使用Q4_K**，专家文件120tensor，融合后80个专家矩阵走int8 prefill。同形状1024×2048、2200rows，IQ3_S89μs/IQ4_XS118μs/Q4_K167μs。FROST3.5 down精度不是新方向。已有 CPU decoder八个实际block对llama.cpp逐位一致，QX5 GPU1084/1084等门通过；最新main0e0f3e7 17PR处理后CPU584、GPU1082/1082（删除两项对应未用内核），Pi四组102逐位一致，CI/HTTP通过，未部署。生产目录最后记92f063c/@3，服务保持停止。不得假称Z10为当前已上线模型。[20–25]

### 5.2 MQ和系统容量的硬约束

- 近似名80计分世界：off 76.8→93.7 (+17.0pp CI[9.8,25.2]); 首次留出74→92；thinking93.8→93.3（CI跨0）。旧near-name留出已经打开，后续仅可回归，不能再作为首次盲测。
- MQ 正式为 **high**，用户日常为 **xhigh**，必须分开比较。现MQ先M5、fresh A5后决定是否继续M5，完整M10 vs A17，当前正式真任务结论未出。每个5遍需275唯一尝试且实际preflight PASS；两条超时但通过隐藏测试的试验报告两口径取较差。默认门真实任务≥+3pp且CI下界>0、近名不WORSE、模型秒/成功≤57.4；不能降低。
- QXM单173173实际prompt冷14.437s，175142 warm命中173473首字187ms；QXP 4310MiB池双路165010+177054=342064 token，未换出、P90 prefix TTFT414ms、最大711ms、最低idle531MiB，预冻结下限448MiB；两小时真任务soak待验。原3800MiB池的1024MiB门独立，不混淆。
- v561低位V全部否决：FP8 K固定，4bit V短/长新增KL .0065/.0098；3bit .0174/.0290；3bit+Hadamard .0071/.0101；规定上界≤.0016。继续 FP8 K/V。Tundra KVarN PR46现已关闭未合，拆issue62及63–68（Q4 adapter#65仍draft），不是新发布实证。
- Inkling R3不变，v558 204800 prefix19/19一致，R17降深/低遍状态复用失败，C32-R2能力不足，Thinkingless计划保持。量化路径与 native R3 调度/循环语义独立，不能为了小模型效果重启少遍。

以上是本文开题时的固定台账状态，不是永远有效；执行Agent先看最新版本，MQ未收口不加新的 GPU 任务。[26–30]

## 6. EQ-00：冻结身份和可用样本

首先读取最新 main/ledger/MQ；若MQ否决Z10，后续基线回到真实选用资产，而非默认用Z10。生成固定身份清单：engine/build/model、真实tensor及文件hash、shape/type/physical byte/offset、量化来源、pack/GPU实际驻留、PLE/attention Swift overlay、tokenizer、draft、top_k/top_p/temp/effort、设备、会话池、任务数据版本。

| 数据 | 来源 | 用途 |
|---|---|---|
| 旧QX、已揭盲近名 | 已有授权记录 | 回归和开发，不能称新holdout |
| DEV | 独立训练/校准输入，任务规则冻结 | 候选选择 |
| HOLDOUT-new | 完全未用来拟合的文件名、工具参数、语义域及对话 | 一次评估 |
| SEALED | 固定任务/seed与隐藏断言 | 正式质量门 |
| 参考 | 真BF16权重/激活或明确Q8_0参考 | 不混身份，不从低精反推BF16 |

优先复用现有匿名化真实轨迹与已采集的 teacher logits / hidden slices，尤其任务失败、近似名、工具名、代码多轮。可能没有同模型身份的逐专家输入和输出；缺数据就记录BLOCKED，不凭空生成参考。GPU补采集在当前队列结束且明确批准后才可进行，先最小样本。只记录必要匿名ID、token位置、shape和激活切片; 真实私人文本能不用则不存。标注 actual router top-k以及路由权重、共享门、投影、同token实际输出、输入范数、confidence/margin、最终实际任务结果。

冻结初次运行阈值，记录时间戳、生成器版本，按task/session聚类而非把重复位置视为独立题。注意低频专家可能缺样本而不是低风险。

- [ ] EQ00-1：锁执行时main、台账和当前MQ/MX状态，不改变现队列。
- [ ] EQ00-2：真实权重来源/格式/字节和pack状态明确。
- [ ] EQ00-3：查实际v3.5量化生成器，不将一般llama.cpp源码当真实厂商版本。
- [ ] EQ00-4：排重QX2–5、ZeroLattice ZL-03和现有否决项。
- [ ] EQ00-5：新盲集与开发集、旧揭盲集分开，保存hash和预注册停止线。
- [ ] EQ00-6：缺可信参考/激活时只做覆盖审计，记录BLOCKED，禁止假造数据。

产出 identity.json、tensor_manifest.json、dataset_contract.json、evidence_map.md、待验证问题表。

## 7. EQ-01：实际路由的多专家合成误差诊断（核心新方向）

### 7.1 最小设计

假设同一token各专家输出误差可能相关，用实际路由后的整体误差比独立专家频率或MSE更能定位罕见错误。先CPU诊断，不改权重。已有 QX3 层组收益集中0–4、20–29、35–39，30–34无明显收益作为负控。从1个高收益层+1个低收益层开始；若可信现有数据可得，建议64–256个位置/层，覆盖代码、工具参数、相似名、普通对话与思考片段。建议预算，不假装已采集。

在完全同一真实输入上，依模型正确的combine顺序从专家参考/量化输出之差合成。先冻结已选专家和权重，测weight-induced error；另外标注实际低精路由变化、非线性、HC或共享gate引入的误差，不把这些混合后归因单个 down。对于SwiGLU后的down，使用对应实际中间输入而非上投影输入，shared expert按真实gate处理。

独立统计：
- 路由频率、路由权重和有效样本数；
- 独立加权专家误差平方和；
- routed真实合计误差Norm²；
- routed+shared合计误差Norm²；
- 合成误差减独立贡献之和的交叉项，对应放大/抵消；
- 与参考输出范数的相对误差，近零参考有预冻结保护，并统计触发；
- 按task及domain关联下游teacher高置信翻转、实际tool失败、隐藏断言，不在训练集自证。

| Arm | 依据 | 目的 |
|---|---|---|
| G0 | 热度/调用频率 | 最简单对照 |
| G1 | 各专家独立加权平方误差 | 传统估计 |
| G2 | 同token routed合成误差 | 主假设 |
| G3 | routed+shared的合成误差 | 检查共享贡献 |
| GR | 同规模随机排序，至少3固定seed | 防过拟合 |
| GN | 打乱token与路由匹配的离线负控 | 判断是否真正利用routing |

每项相同数据和标签，按task/session聚类。比较高风险位置的排序相关、Top-N命中、PR曲线（有足够样本才算），以错误覆盖和胜于频率/独立误差判断，不只看若干被选例子。对真实标签缺失的位置仅报告代用指标，标明没有闭环因果证据。

### 7.2 离线门（拟定，开跑前冻结）

G2/G3在新留出上比G0/G1的尾错误定位覆盖有≥10%相对改善或同预算多定位≥2个真实可解释错误，且不同任务域趋势一致、有足够样本及不确定性说明。若训练集改善、留出无用，停止；不因总体KL降低就进入重编码。随机/打乱对照不应取得相同改善，否则相关性疑似样本偏差。

- [ ] G-1：参考真实完整merge顺序正确，同冻结输入路由核验，误差仅归属实际存在的计算。
- [ ] G-2：缺样本数、路由权重、域和低幅值参考保护可追踪。
- [ ] G-3：G0–G3/GR/GN相同数据、独立冻结，输出每token/任务统计。
- [ ] G-4：独立留出定位改善过预写门；不把teacher保真当真实任务成功。
- [ ] G-5：误差抵消/放大在可控对照成立，不在不同权重或不同route下硬解释。
- [ ] G-6：出现候选失败时区分模型内容、工具名、模板、HTTP、超时等真实来源。
- [ ] G-7：交付group_error_trace.jsonl、heldout_predictor.json、tail_attribution.md，NO_BENEFIT则关题，无GPU全量重制。

## 8. EQ-02：标准GGUF同字节局部联合重选

### 8.1 不重复已有量化

GGML IQ4_XS 已做重要性加权连续尺度搜索（ntry=7等），最后将子尺度四舍五入到6bit整数并重选nibbles；Q4_K也有scale/min优化。先通过真实源版本审计 v3.5 或选定现模型的量化程序，看末步是否已有更强联合搜索。有等价算法则不重做单纯scale search。只有存在缺口时，**固定入盘FP16整体超块scale，考察最邻近的合法离散6bit子尺度及相应码字**。这是独立一般离散搜索假设，不复制OptiQ实现，也不改变权重类型、结构、GPU内核或存储大小。IQ3_S码本/符号不同需独立oracle，不假设一个算法适合所有类型。[31]

首个候选只选已确认敏感的1–2层中一个 down 的IQ4_XS或Q4_K tensor、几十个块或少量行；需真实高精参考权重（BF16或明确Q8_0），不能从旧GGUF反推权重再自证保真。

### 8.2 CPU流程和独立候选

    对每个选中、已授权、可解析的标准GGUF block:
        保存原block作为默认候选
        核验原bytes decode + encode原码值可往返
        固定原有overall scale和物理格式
        对合法子尺度的小邻域（例如当前位置±1或±2）:
            用自有规则选合法weight codes
            检查打包、范围、物理字节、引用权重
            按冻结真实activation与参考输出评分
            若尾部风险不增加且预写目标改善，保留候选
        否则保留原block
    用全新冻结留出集一次评估，不再根据留出结果回调

代码搜索可在CPU做并独立比较：仅单矩阵 NLL/输出误差 vs EQ-01合成尾风险，不把多个误差来源混成单一未知标尺。Q4_K 的 offset/min 和IQ4_XS的6bit子尺度、nibbles须分别使用真实格式oracle；NaN/Inf、极端比例、FP16次正规、边界与sign情况下测试必须明确，不能产生不合法码。所有其它权重逐字节不变，整体文件identity会改变但实际bytes不增加。若只是同等质量且实际部署流程更费时，判断无收益。

| Arm | 变更 | 约束 |
|---|---|---|
| C0 | 原权重完全不变 | 冻结baseline |
| C1 | 真实源生成器已有末步策略 | 有来源才对照 |
| C2 | 相邻合法尺度重选与码字，普通activation误差 | 同类型、同合法布局 |
| C3 | C2加已冻结的合成输出尾风险 | 只有EQ-01过门 |
| C4 | 同量的随机/热度选块 | 对照定位能力 |
| C5 | 低收益层或域外块 | 验过拟合 |
| CN | 故意错位/越界/错误符号解析 | 必须失败，永不部署 |

建议预写通过门：开发集先选规则，独立留出均方和worst-tail不退化；至少某目标尾指标可信相对改善≥5%或已确证的高置信错误位置减少；新域/稀有工具未明显退化。小样本报告区间和缺测，不承诺真实收益。GPU完整测试只在CPU信号成立并获窗口批准后安排，避免因优化器慢而占GPU长期制作。

- [ ] C-1：确认真实生成器缺口、不重复已有末步联合优化。
- [ ] C-2：合法block往返和独立decoder正确，故意异常测试能变红。
- [ ] C-3：改动tensor/block/range有diff清单，未选张量逐byte不变。
- [ ] C-4：原精度类型、实际payload、设备布局和工作区不增加，不发明新backend。
- [ ] C-5：同真实激活和候选数量，控制随机/热度与独立组误差，新留出过门。
- [ ] C-6：保存参考权重来源、scale/code改动、每域风险、失败和完整候选hash。
- [ ] C-7：若同源原厂量化器已同等或更优、留出尾误差无益或数据不足，停止。
- [ ] C-8：只输出isolated asset/receipts，实际部署另获授权，当前MQ和Inkling队列保持。

## 9. EQ-03：冷专家的样本可靠性、同字节投影分配

**继承原 ZeroLattice ZL-03 而不另起一条路线。** EQ-02要求每张量type和字节固定；本包才允许不同已支持格式之间的重分配，但总物理byte不能超过经MQ选中的基线，且不得牺牲并发。

FROST校准按专家/真实router权重积累一阶、二阶统计，为冷专家采用pooled prior收缩，避免少数位置决定全部权重。有效样本量的标准统计量 n_eff=(sum w)^2/sum(w^2)（非负权重）可看出即便出现次数多，极不均衡权重也可能只提供少量可靠信息。对低n_eff的专家，先记录不确定性，用同层/同投影稳定统计作参考或保留现精度，不在极少数据后贸然降精。作者全量校准预估需要165GiB host RAM，远超本机，不能搬整套工作流。其margin和GPTAQ模式也不同，发布F4结果不能归于margin方法。[33]

gate/up/down的输入分布和下游位置不同，真实层重要性不等价专家内部角色重要性。现Z10的按层混合和14层down Q4_K 已做，未来探索要固定等物理字节并比较独立随机/频率基线后才算新增证据。若逐专家不同格式破坏已有grouped kernel、出现多余pack/dispatch、专家host fallback，则技术上不符合原目标；先尝试可兼容的同一投影粗粒度，不新写内核。

| Arm | 配置 | 理由 |
|---|---|---|
| A0 | MQ实际选定base | 不预设Z10部署 |
| A1 | 既有Z10按层方案 | 历史对照 |
| A2 | 同字节、投影分角色 | 区分W1/up/gate和W2/down |
| A3 | 同字节、冷专家有效样本可靠性 | 保护罕见真实输入 |
| A4 | 同字节、真实routed合计误差 | EQ-01成立后 |
| AR | 相同字节和改动数的随机分配，多seed | 避免挑赢家 |
| AC | 低收益层30–34等独立对照 | 反证泛化 |

若候选超过显存预算、需要改变现有kernel配置、只能牺牲上下文，即判失败。量化样本按设备可承受的小slice流式读取，避免把整个权重/大Hessian常驻RAM，更不抢占PLE的文件页缓存。W2低样本也要考虑维度与耦合，不能假设完整Hessian可无成本计算。任何新方法按真实资产估计 CPU RAM/临时磁盘，完成小样本才设下一步预算。

- [ ] A-1：明确和ZL-03共享同一实验计划、不重复开新项目；MQ已结束才能正式立项。
- [ ] A-2：真实字节含padding、量化scale、format indices、pack及workspace不超预算。
- [ ] A-3：所有低频专家样本有效量及域缺失明示，收缩规则开发集冻结。
- [ ] A-4：相同实测字节下独立分配/随机/组评分对照，不仅比较理论bpw。
- [ ] A-5：沿用已有native kernels，核查grouped GEMV/prefill形状，性能不显著退化。
- [ ] A-6：不改变PLE、attention overlay、draft、cache及effort，不混合其它改造。
- [ ] A-7：同字节候选质量胜基线且真实容量保持才继续；否则关闭或待新证据。

## 10. EQ-04：统一保真质量、真实任务和容量门

### 10.1 保真指标不是任务准确率

当前本地QX用KL及Top1。新增建议使用Tundra MIT边界的简单、通用指标校验，或独立自有实现：
- TV=0.5×sum_v|p_v−q_v|，完整词表同位置、同teacher；CVaR1%取最大ceil(1%×n)位置的均值；
- KL、TV、p99/max、Top1，以及高置信1nat margin flip（teacher第一、第二logit相差≥1nat）、p_teacher≥.9翻转。每项都列**合格位置数为分母**及错误次数，不能只看翻转少。
- 按prompt/task聚类bootstrap和新留出域分开统计。LDD之类需参考hidden与head真实权重，不具备数据则缺测，不臆造。
- 若存储仅top-k或尾桶KL下界，标示其估计口径，并用同一参考核对；不得作为完整全词表分布。
- 先冻结保真门：平均KL及CVaR1%不劣、至少一个核心尾指标可信改善、任何高风险真实域不劣。不能通过降低其它域能力改善平均数；在真实工具任务验证之前只称保真信号。

### 10.2 闭环质量与生产验收

MQ formal high 与日常 xhigh 分别测试记录。新候选需自己匹配的独立任务与seed/参照，不直接借旧Z10成功率；55题真实agent任务、近似名全新holdout、编程和工具参数、实际文件/副作用/最后输出格式同时检查。沿用现MQ至少+3pp、CI下界>0、近名不WORSE、model/success≤57.4秒的默认决策门（如执行时更新以最新预注册合同为准）。正信号但区间跨0只能说明未证实，需要保护默认，不宣布胜利。将超时两统计口径取较差结论；实际模型输出长短变化要单报。

| 类别 | 指标 |
|---|---|
| 任务 |成功/尝试，真实工具名称、参数、副作用、隐藏测试、最终格式|
| 成本 |wall sec/success、全部模型时间/success、生成/思考/实际提交tokens、失败及重试|
| 交互 |冷热TTFT、P50/P90/P95/P99、最长输出停顿、真实线程重叠|
| 推理 |显式kernel路径、ABBA、plain/spec每轮耗时、accepted/proposed/kept、全prompt一致|
| 资源 |最少VRAM、pinned/RAM/PLE residency、是否swap/eviction实际发生|
| 参考 |等效偏差、相同模型同policy、相关状态与cache正确|

容量保持：原3800 MiB池≥1024 MiB、QXP 4310 MiB专门阈值448 MiB不能混用；实际双路129K/170K、总342K负载和冷后no eviction，命中P90≤1.5s、最少idle达对应条件，并两小时真任务soak。当前531MiB为已观察最低，不等于空余可任意花，固定同物理byte是硬条件。

Inkling仅在现研究队列后独立评估保持原生R3，每visit实际状态及前缀cache语义正确。不同遍的量化噪声相关性需单独量化，不能因Q4结果推定循环模型优越；现有C32、R17、T32/T34等停止线不弱化。

- [ ] V-1：等类型、字节、模型和采样可比，所有变更范围明示。
- [ ] V-2：盲测不参与调参，分母、失败、超时全保留，旧揭盲只能回归。
- [ ] V-3：CPU/GPU量化参考、格式oracle、native kernel现有测试、CI/HTTP均通过。
- [ ] V-4：TV/CVaR/KL/高置信翻转按同一位置和域冻结，实际改善可信。
- [ ] V-5：独立生成的coding、近名、tool和隐藏测试达到正式门，最终输出格式不降级。
- [ ] V-6：正式high与日常xhigh分开，模型/总墙钟每成功任务时间不恶化；超时双口径。
- [ ] V-7：固定硬件/条件ABBA，报告接受token/轮及实际时间，不能将减少推理长度当kernel加速。
- [ ] V-8：保双长会话与实际显存空闲，零panic/no room和状态污染，两小时压力必须完成。
- [ ] V-9：未满足任何正式门时保持现baseline；质量档的取舍由用户决定。

## 11. EQ-05：FROST/BSMF技术储备，同形微基准和ABI安全

FROST CUDA使用SM80+的signed-int8 MMA m16n8k32/s32，K64解包后16个prefill行分两组8行重复利用，激活scale不同的K32须分开累积。此指令在SM89原则可用，而不是已有4090可用构建或实测速率。我们现有native INT8 expert kernel已有类似计算复用；FROST类型160/161、码表和布局开销带来新成本。MF dp4a没有Tensor Core专门优化，小N表现未证实，不能据旧Pascal结果推断达到4090带宽。只在当前本机等字节研究之后，有真实同模型处理质量+资源的显著新证据才申请试验，默认DEFERRED。

若开题，仅用固定形状小权重块，比对相同SM89真实数据、同byte/质量、N1/2/4/8/16及真实专家token行数。分阶段计pack/unpack、反量化、slot/row布局、访存、smem/register、MMA、launch及graph。无整轮≥3%可期收益或相同显存质量优势则不整模型接入。任何仅居于大batch的优势，须确认真实稀疏MoE下足够行数才有效。

Tundra针对每进程码表绑定做过冲突测试，首次加载不把H2D混进已录graph（只应有指定marker）。这类ABI安全和初始化负控可用于未来独立格式实现：必须绑定model/codec/table hash、特殊维度、endianness、scale range，错误表/非法类型拒绝，不能跨session或模型重用错码表。MF CPU整数oracle与故意尺度/符号错码的变异测试也有参考。测试冻结合法输入和实际参考，不能宣称exact即还原BF16。

- [ ] F-1：新证据＋用户批准才开，当前MQ未结束不做。
- [ ] F-2：源码许可、文件级授权、独立参考与descriptor校验明确。
- [ ] F-3：格式解析/未知type、table冲突、维度、边界、graph冷加载测试和故障注入通过。
- [ ] F-4：SM89真实算子数据和同字节整轮成本成立；不将3090/1080/P4数字直接移植。
- [ ] F-5：新格式真实任务/容量门全部合格后才评估；否则保留现有原生路径。

## 12. 执行顺序、预算、交付与回滚

| 阶段 | 先后 | 建议预算 |
|---|---|---|
| R0 | EQ-00真实量化来源审计 | CPU、已有输入、半日内初筛 |
| R1 | EQ-01真实合成误差 + EQ-04指标计算 | CPU只读，1–2层起步，缺数据则停 |
| R2 | EQ-02少数敏感block local search | CPU小样本，有限次候选、固定体积 |
| R3 | MQ/现队列结束后 EQ-03 | 与ZL-03合并，不独立全模型重做 |
| R4 | 已通过CPU且用户批准的独立SM89窗口 | 初次建议≤60min GPU，结果冻结再延长 |
| R5 | 真任务与系统完整验收 | 依据最新MQ/MX预算及规则，不提前部署 |
| R6 | EQ-05技术储备 | 独立触发才进入 |

以上时限为建议研究预算非已运行。全量1M token 2×48GB GPU、165GiB RAM作者流程均不在计划；固定峰值RAM、临时磁盘和CPU预算，逐专家切片避免挤掉PLE的OS cache；保留原模型/二进制/config哈希，candidate资产不同路径，不修改现有文件。不要在GPU上跑独立全量量化的尝试看是否内存够。

建议 Artifact 结构：

    equal-byte-quant-exploration/
      README.md
      contract.json               # 运行前规则、身份、预算、停止线
      identity.json
      tensor_manifest.json
      source_evidence.md
      dataset_contract.json       # 新留出/开发/封存和hash
      route_group/                # EQ-01 error trace & predictor
      code_scale/                 # EQ-02 legal block search receipts
      allocation/                 # EQ-03 equal-byte ZL-03共同结果
      fidelity/                   # full distribution/metrics/denominators
      tool_eval/                  # independent tasks, success & failures
      runtime/                   # decode/prefill & QXP/ABBA
      verdict.json
      SHA256SUMS

所有回执保持原失败，任务状态PASS、FAIL、NO_BENEFIT、BLOCKED、DEFERRED、NOT_RUN明确。CPU测试覆盖建议枚举、随机、异常、故障注入；实际模型cache/模型指纹改变应让旧cache不能混用。若同格式候选不同权重，恢复旧权重必须重新用匹配模型身份处理缓存；不能假装字节不变就允许跨版本复用状态。每轮都要备份原可信资产和对应配置，隔离测试关闭后恢复原路径，不改线上服务。

- [ ] ALL-1：保留当前MQ/Z10、QXP两小时和Inkling实际计划顺序。
- [ ] ALL-2：本文件开题时所有新实验NOT_RUN；任何运行必须有新版本收据，外部数据不能成为本机PASS。
- [ ] ALL-3：同类型、同byte的encoder优化与type-reallocation独立对照，不能混合的变化归因。
- [ ] ALL-4：至少一种增量有独立留出和真实任务的可复核质量/资源净收益，所有故障和超时报告完整。
- [ ] ALL-5：遵守许可，固定代码证据、独立实现、CI/GPU/HTTP验收、缓存身份和版本回滚门。
- [ ] ALL-6：失败保留证据且按现台账关闭，不重复已NO_GO。未经授权不合PR、不部署、不下载整套模型。

## 13. 许可证与固定证据索引

Tundra FROST代码标MIT，HF权重标Apache-2.0。作者明确MF与OptiQ只作思想和评测参考、独立clean-room。MF当前83ad8fd版本AGPL-3.0-only或商业许可，Tundra独有例外及付费推理署名条件不自动转给其他引擎；论文仓有独立Apache-2.0脚本、CC-BY4.0文图授权。OptiQ原始工具及原创数学阐述受OptiQ-RG-1.0约束，继承llama.cpp/ggml文件作者改动MITNC No-Claude，上游原代码原许可仍在；对分发、对应源码、网络访问与原创数学阐述的再利用均有条件。本文只以一般算法和统计指标独立推导、引用源点，不复制受限实现；若真要使用相应库，先确认文件许可与授权，未经用户要求不联系第三方。

**外部原始资料**

1. [Tundra FROST 格式、基准与容量](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/docs/FROST.md)
2. [HF模型固定revision](https://huggingface.co/alesha-pro/Qwen4-35B-A3B-FROST-Uncensored-GGUF/blob/92556e2207e49fdeddb5cb1892525d1bbdeb60f4/README.md)
3. [投影精度选择](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/tools/tundra_quantize_frost.py#L293-L307) · [FREE/ZERO](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/tools/tundra_quantize_frost.py#L462-L479)
4. [MF格式](https://github.com/srose69/mf/blob/83ad8fd30afb3562e90a277e38de00bacae1a15e/usage/formats.md#L66-L108)
5. [MF Qwen实验表](https://github.com/srose69/mf-paper/blob/cdd06292a2ee3b4363ec76fd0d2af04fcd345348/tables/main_qwen.tex)
6. [尺度消融](https://github.com/srose69/mf-paper/blob/cdd06292a2ee3b4363ec76fd0d2af04fcd345348/tables/ablate_qwen.tex) · [拟表消融](https://github.com/srose69/mf-paper/blob/cdd06292a2ee3b4363ec76fd0d2af04fcd345348/tables/fit_qwen.tex)
7. [P4算子数据](https://github.com/srose69/mf-paper/blob/cdd06292a2ee3b4363ec76fd0d2af04fcd345348/mf.tex#L275-L301)
8. [MF CUDA分派](https://github.com/srose69/mf/blob/83ad8fd30afb3562e90a277e38de00bacae1a15e/kernels/cuda/entry.cuh#L119-L140) · [拆分激活面](https://github.com/srose69/mf/blob/83ad8fd30afb3562e90a277e38de00bacae1a15e/src/cuda/linear.cu#L25-L60)
9. [数值变异测试](https://github.com/srose69/mf/blob/83ad8fd30afb3562e90a277e38de00bacae1a15e/tests/CMakeLists.txt#L47-L63)
10. [OptiQ固定仓库](https://github.com/srose69/optiq/tree/9c643016cd303a447dbedbffa9f325af64703001)
11. [Tundra独立实现关系](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/docs/RESEARCH.md#L30-L36) · [TV/CVaR等指标](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/bench/quality_metrics.py#L96-L184)
12. [OptiQ Qwen4阶段](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/tools/optiq/arch/qwen4exp/arch.cpp#L9-L35)
13. [输出组实现](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/tools/optiq/stage/engine/group.cu#L134-L220)
14. [目标函数实现](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/tools/optiq/stage/engine/objective.cu#L58-L139)
15. [Grid搜索实现](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/tools/optiq/stage/engine/grid.cu#L556-L665)
16. [层预算扫描](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/tools/optiq/layer-sweep/layer-sweep.cpp#L16-L36)
17. [离线制作时间](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/docs/performance.md#L7-L41)
18. [评测协议](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/docs/optiq-quality.md#L111-L125)
19. [验证范围](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/docs/verification.md)

**本地原始回执**

20. [QX2-K整文件同条件](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_file_kl_20261230/README.md)
21. [QX3只换专家](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_expert_mix_20261231/README.md)
22. [QX5选Z10及Q4_K内核](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_q4k_kernels_20261231/README.md)
23. [Z10专家文件真实bytes](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_q4k_kernels_20261231/experts-z10.json)
24. [17PR实际验收](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_prs_20261231/README.md)
25. [本地Qwen4模型配置](https://github.com/lkyprogramer/inkling-4090-engine/blob/0e0f3e7041368a412c7a1033a574ce223da0e9dd/crates/model/src/qwen4/config.rs#L367-L383)
26. [MQ冻结质量门](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_quality_plan_20261231/rules_mq.txt) · [MQ说明](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_quality_plan_20261231/README.md)
27. [QXP/near-name](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_near_20261231/README.md) · [QXP规则](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_mx_near_20261231/rules_qxp.txt)
28. [低位V否决及超时处理](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/tools/q4/results/q4_kv_vsim_20261231/README.md)
29. [PR46关闭](https://github.com/alesha-pro/Tundra/pull/46) · [split issue62](https://github.com/alesha-pro/Tundra/issues/62) · [Q4 adapter #65](https://github.com/alesha-pro/Tundra/pull/65)
30. [台账CHANGELOG](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/CHANGELOG.md) · [历史任务清单](https://github.com/lkyprogramer/CodexGame/blob/3f333ab005f202bd06a5224223d33085a6d8da9b/ledger/docs/07_tasks.md)
31. [GGML现有IQ4_XS尺度与码字搜索](https://github.com/ggml-org/llama.cpp/blob/6ea86e84164929ef675bc0dbbfaef131f9117427/ggml/src/ggml-quants.c#L5189-L5242)
32. [FROST SM80+ CUDA](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/engine/src/q4_lite/frost_kernel.cuh#L69-L85) · [MMA](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/engine/src/q4_lite/frost_kernel.cuh#L146-L162) · [K64复用](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/engine/src/q4_lite/frost_kernel.cuh#L238-L305)
33. [FROST量化校准](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/tools/tundra_frost_calibrate.py#L152-L215) · [margin方法](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/tools/tundra_frost_calibrate.py#L227-L250)
34. [codebook绑定测试](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/engine/tests/modular/frost_host_test.cpp#L125-L140) · [冷加载graph测试](https://github.com/alesha-pro/Tundra/blob/2c2b251d6cf02d5f981d0e074efbb23d77af213d/engine/tests/modular/frost_gpu_test.cu#L91-L111)
35. [MF许可例外](https://github.com/srose69/mf/blob/83ad8fd30afb3562e90a277e38de00bacae1a15e/LICENSE-EXCEPTIONS) · [商业许可](https://github.com/srose69/mf/blob/83ad8fd30afb3562e90a277e38de00bacae1a15e/COMMERCIAL.md) · [论文仓许可](https://github.com/srose69/mf-paper/tree/cdd06292a2ee3b4363ec76fd0d2af04fcd345348#license)
36. [OptiQ许可范围](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/LICENSING.md) · [Restricted Grant](https://github.com/srose69/optiq/blob/9c643016cd303a447dbedbffa9f325af64703001/licenses/LicenseRef-OptiQ-Restricted-1.0.txt)

---

### 直接派发给后续 Agent 的任务

> 先读取最新源码、台账和MQ结果，冻结真实被选定的基线模型与物理字节，不把Z10误称已经部署。执行EQ-00审查实际量化生成器与可用真实轨迹；EQ-01先在可信参考切片中离线比较真实路由加权合成误差与独立专家误差，确认新留出的异常位置预测能力；EQ-02只在真实生成器存在缺口、独立留出有信号时，对少数敏感down或其它已证实位置做同原生GGUF类型的合法码字和末步尺度重选。保持其它所有权重和物理字节不变，不复制受限实现。EQ-03投影/专家预算纳入已有ZL-03，勿重复按层Z10和down升精旧实验。EQ-04以真实高置信翻转、独立编程与工具任务、秒/成功、两路长上下文容量和状态正确性为裁决，保留现有MQ质量门及xhigh工作流。EQ-05只作技术储备，未有同等资源质量突破不造新格式内核。所有GPU实验排在现队列之后且另需授权；保留全回执、失败、评估脚本和回滚资产，不改生产配置或部署模型。

**最终建议：** 用真实路由和实际输出误差把已经付出的每个bit利用好。在相同24GB和已有kernel下提高少数严重错误对应的专家质量，比跟进又一套新量化容器更可能解决当前模型真实编程能力问题。若同字节小实验没有在新留出展现改善，按合同果断结案；保持FP8 KV及当前探索主线。
