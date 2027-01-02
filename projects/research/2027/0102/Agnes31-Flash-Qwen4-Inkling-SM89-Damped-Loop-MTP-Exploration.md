# Agnes 3.1 Flash：阻尼循环、权重共享与原生 MTP 的 4090 独立探索方案

**日期：2027-01-01（北京时间） | 目标环境：RTX 4090 / SM89 / 24GB，64GB RAM | 状态：研究方案，已做局部权重静态审计；新引擎实验 NOT_RUN**

本文件用于后续派发给工程 Agent；不是生产切换授权，也不意味着已经跑过 Agnes GPU 测试。以现有 Qwen4 与 Inkling 的真实任务质量、长上下文和并发为约束。保留生产模型、配置、权重和台账；所有候选在隔离目录、独立模型 ID、独立缓存命名空间中运行。

## 1. 决策摘要

**推荐把 Agnes 作为 Qwen4 系循环模型的优先外部对照，而不是直接替换现有 Qwen4。** 最具研究价值的是发布方已经提供一个显式展开成 48 层的阻尼循环检查点，内部沿用 Qwen4 同类的 GDN、QSA、MoE、HC、PLE 结构。这可以先用普通顺序执行复现参考输出，随后仅对检查点中经过逐字节证实完全相同的张量共享物理存储，再验证是否存在真实任务收益。三个 Astra 6.2 Max 并行审计已取得实物证据：官方 BF16 样本部分一致，但 Numaro IQ3_S 多组 routed experts 确实不一致，**固定 Numaro IQ3_S 的 12 组 routed expert 同位矩阵，36/36 两两比较都已经发现不同字节**，另有四组 router 全量 SHA256 一致，已证实可去重16MiB文件字节；整体指针去重的反事实上限323.1MiB，低于新增两路长上下文 KV 678.53MiB。这个新证据直接改变优先级：先核对完整48层语义与质量，去重只做剩余 CPU 核查，不为其开启 GPU 工程窗口。它比再次盲目复制 Qwen4 的四层、降低 Inkling 的 R3 循环次数或直接重写 kernel 更容易建立可靠证据。

| 优先级 | 工作 | 真正需要证明的价值 |
|---|---|---|
| P0 | A31-01 官方及 GGUF 检查点审计 | 阻尼是否已编码，哪些张量可完全相等共享 |
| P0 | A31-02 48 层原样执行、参考对照 | 在 SM89 复用现有 Qwen4 算子，不另建引擎 |
| P2（条件） | A31-03 权重物理去重、状态独立 | 已否证现成 IQ3_S 的大规模 expert alias；余量≤323.1MiB，仅 CPU 核查；重新量化才有更大潜力 |
| P1 | A31-04 原生 MTP + 现有查找投机 | 实际接受率、每轮开销、严格验证与采样正确性 |
| P1 | A31-05 同一任务质量和秒数 | xhigh 真正编码/工具任务胜率及时间，不以公开榜单替代 |
| P1 | A31-06 双长会话、主+双子代理 | 48 层额外状态与去重释放显存的净效益 |
| P2 | A31-07 阻尼机制与 Inkling 外部对照 | 分离训练能力、迭代计算、显式思考长度；形成研究证据 |

先做 A31-01 的几何、模板和元数据核查，随后 A31-02 原样 target；不以去重成功为 A31-02 的前提；后续可按独立实验分组。当前量化已经否证整张 expert alias；余项只做低成本静态核验，绝不靠相似度强行合并。新模型达到同等质量并且实际任务收益显著，才提出单独部署评审。

## 2. 固定证据与版本

| 对象 | 固定版本 / 证据入口 |
|---|---|
| 官方检查点、模型代码、评测 | [Agnes-AI revision 1dee682](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/tree/1dee682a8f3fd044fe6fc58c4306cb39124db1e5) |
| 几何 | [config.json](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/config.json) |
| 参数分片映射 | [model.safetensors.index.json](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/model.safetensors.index.json) |
| 官方执行 | [modeling_agnes_moe.py](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py)、[configuration_agnes_moe.py](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/configuration_agnes_moe.py) |
| 公开量化 | [Numaro GGUF 固定 b4cd2d7](https://huggingface.co/Numaro/Agnes-3.1-Flash-NumaroQ-GGUF/tree/b4cd2d734fef55bc2473941fea6d7a5e1d81722d/IQ3_S)，主文件 SHA256 015d7ebb148995b13d33db3d04071386391b0c266051f40360fc74985b2c139d，host PLE 480705c10d0f8bfcd580f7eaf0add13f5c7350b0dcc25e472bf63e1ded41ee45 |
| Strata 原型 | [PR #12908](https://github.com/Niko1221/Strata/pull/12908)，head 30729db9a04cf8b18d428e7558582576480954ac，open；[文件 diff](https://github.com/Niko1221/Strata/pull/12908/files) |
| 原型额外质量验证 | [T-2516 固定台账](https://github.com/rocktboy1982/pancake-strata/blob/7ffd8c0c960a985485b2480bcffda3004dbcdd11/TEST_LEDGER.md#L2193-L2196) |
| 自研引擎参考 | [main 7e6a0ec](https://github.com/lkyprogramer/inkling-4090-engine/tree/7e6a0ecfd467047bee36a5e39761ad42e181a201) |
| 实验台账参考 | [4090-report f8c5f347 / v3.0.563](https://github.com/lkyprogramer/CodexGame/tree/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger) |

证据等级：A=用户同环境已完成实验；B=外部源码与固定权重元数据；C=外部结果，硬件或配置不同；D=本方案测算或待验证假说。所有性能预测均为 D。已用 HTTP 206 Range 读取官方与 GGUF 局部张量和 GGUF 元数据；未读取全部 BF16 张量字节、未下载大权重、未在 4090 执行。源码许可需分别记录：官方模型卡 Apache-2.0，Numaro 卡 Apache-2.0；Strata 此 [固定 LICENSE](https://github.com/rocktboy1982/pancake-strata/blob/30729db9a04cf8b18d428e7558582576480954ac/LICENSE) 为 MIT，其依赖单独核验，不能由模型卡推断引擎代码复用权。

## 3. 对比：为什么 Agnes 值得单独作为循环正对照

| 项 | 当前 Qwen4 35B A3B | Agnes 3.1 Flash | Inkling 2 Mini |
|---|---|---|---|
| 执行深度 | 40 层 | 48 层，16–19 对应 20–23、24–27 | 当前 native R3，24 个物理层 / 48 visits |
| 计算结构 | GDN/QSA 混合，MoE、HC、PLE | 36 GDN + 12 QSA，256 选 8 + shared，HC4，PLE L2 | 原生 recurrent，visit 独立 KV 和短卷积状态 |
| 循环语义 | 原版不是训练过的循环；历史 Looped-Qwen adapter | 发布方宣称 4 层三遍阻尼、检查点级展开 | 原生循环训练；旧浅循环尝试有质量问题 |
| 权重布局 | 现有 mixed IQ3_S，Z10 为候选 | 42B/4.4B active（发布口径），加 20B host ngram、0.9B MTP、0.45B vision | 物理层共享不等于状态共享 |
| 草稿 | 已有 DFlash2、DSpark2、lookup 等 | 原生 1 层 MTP；必须使用对应权重和正确 hidden | 已有 native R3 + draft 研究 |
| 任务要求 | xhigh、真实工具、200K、并发 | 完全未在本机验证 | 作为独立循环比较组 |

Agnes 的官方几何：hidden=2048，16 Q heads / 2 KV heads，head_dim=256，旋转 64 维；稀疏索引 4 query heads、1 key head、dim128，4:1 压缩、每查询预算 2048 token；GDN 16 K heads/32 V heads、维度128、conv4；HC 4 流、rank256；PLE bigram/trigram 10M 表项、128 分片，层号 2（1-based）；vocab248320，最大位置 1,048,576。详见固定 config。

结构相同只说明 kernel 有复用机会，并不表示 tokenizer、模板、权重、路由、稀疏索引或数值契约均相同。尤其是模型卡的 1M 是模型位置上限，不等于单卡可承受的驻留长度。

### 3.1 关键区别：权重复用 vs 计算复用 vs 状态复用

发布方给出的更新为：

```
h_{r+1} = h_r + (F(h_r) - h_r) / 3
r = 0, 1, 2，F 对应一组四层。
```

固定官方源码 [DecoderLayer](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py#L1526) 和 [顺序执行](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py#L1668) 没有运行时显式的 1/3 更新或三遍循环控制器。初始化为 48 个独立模块；残差由 HC 注入路径产生。README 称其已在 checkpoint 层面构造。因此：
1. **先逐层原样执行**，不人为额外乘 1/3，否则有重复阻尼风险。
2. 检查点 index 显式列出三组层的张量及分片路径。路径不同不证明字节不同，路径或前缀接近更不证明权重相等。
3. Strata 比较少量未量化张量，路由有 2.5–7% 差异；既不能证明训练前后同权，也不能证明全部重复层逐位相等。需要在 BF16 和目标 GGUF 上独立验证。
4. GDN [读取/更新](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py#L523)、[QSA 压缩尾](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py#L1327)、[KV update](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py#L1456) 都由 layer_idx 区分。即使三个 visit 共享同一块只读权重，其 K/V、索引、卷积历史和递推状态仍必须分离。
5. 三遍执行不会因为只存一份权重自然减为一遍计算；4090 L2 远小于整个 MoE 块，不能把显存节省直接换算为带宽减少或 token/s 增加。

### 3.2 官方评测：值得检验的质量信号，不是部署结论

来源：[发布方评测 JSON](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/assets/benchmarks.json)。Agnes 一列来自发布者 xhigh / T1 / p.95 / top_k20；对照列引用外部榜单，未统一测试器、预算与评分。

| 任务 | Agnes | Qwen4 | 差值（分） |
|---|---:|---:|---:|
| DeepSWE 1.1 | 73.45 | 61.8 | +11.65 |
| Terminal-Bench 4.1 | 27.87 | 21.7 | +6.17 |
| HLE-Diamond | 23.8 | 11.1 | +12.7 |
| GPQA-Diamond | 85.86 | 86.9 | -1.04 |
| AA-Omni 不幻觉率 | 28.02 | 80.0 | -51.98 |
| AA-Omni 净分 | -4.33 | 2.0 | -6.33 |
| MMMU-Pro | 74.05 | 76.0 | -1.95 |

最重要的是编码潜力与可靠性之间的风险：不能看到 DeepSWE +11.65 就推断自研项目成功率也提升 11.65pp，也不能用模型更敢答、输出更长或者更高思考成本换取表面榜单。用本机真实任务做 paired test，逐题核对正确文件和 tool 语义。

## 4. Strata 原型的真正价值

[PR #12908](https://github.com/Niko1221/Strata/pull/12908) 仅新增 48 层几何与 pack/加载适配，13 个文件 +84/-22，未新增或修改计算 kernel。该 PR 尚未合入，GPU 证据来自 RX 7900 XT 20GB，非 SM89；SYCL 构建明确拒绝 Agnes。源码证明的是 e.g. 48 trunk + 1 MTP 索引处理可以较少改动，而非已落实三遍权重只存一份。

- `engine/include/strata/core/geometries/agnes31.hpp`：编译几何；`generate.cpp`：访问及层数设置；`terminal/tools/iq_pack.py`：根据 block_count 与 nextn_predict_layers 定位草稿，不将 blk.40 误当 MTP；核查缺失 metadata 的默认路径。
- T-2513：greedy、lookup-max-t16 两臂均开，8K 原生 MTP 开关前后约 78.5–78.7 → 128.6–128.7 tok/s；28K 约 54.5/69.2 →112.3/112.0 tok/s。短 copy/edit 测例约243–246 tok/s 基本不变。28K 输出 token 数存在 186/196 差异，不可算作同工作量的精确加速。
- T-2516：固定同一 binary，48 forced prompts，每臂 11,920 positions，两个统计差异 -0.214、-0.046 个百分点，内部 gate PASS。只是开关差分的数值回归；不是参考模型一致性、不是 Qwen4 对 Agnes 的任务质量、不是 CUDA 结果。
- 关联台账指出重复层 packed blob 大小不相等。必须先审计每个矩阵的类型、scale、payload、布局和对齐，不能简单按照 16→20→24 映射整块指针。

真正借鉴：**沿用本地现成的访问规划，只补模型几何、精确存储 identity 和动态索引缺口**；先让原样 48 visits 得出正确结果。

### 4.1 本次实物审计：权重去重究竟还能做多少？

官方 BF16 index 表明每逻辑层 24 张量，三遍4层合计288张量、96个同名三元组。已通过 HTTP 206 并检查 Content-Range，抽取 L16/20/24 的 routed down、gate_up、router、attention HC norm 各前2048B，三者分别完全一致；对应 SHA256 前12位为 1ddb1a76a52d、7e672381a1c2、729142cc377e、460f19d8c196，GDN A_log 全64B一致（86f25d020b8f）。这是 checkpoint 共享的局部正证据，不能证明全部 tensor 相等。L20–27 全 BF16 payload 13,598,102,784 B（12.664GiB），其中专家占12,884,901,888 B（94.76%），完全相同才可省这些磁盘/显存字节；不能把 BF16 上限外推到 GGUF。

**Numaro IQ3_S 实物相反**：已读取 11,019,808 B GGUF header/目录，1085张量/65元数据项，block_count49、nextn1。正确配对 16+j/20+j/24+j (j=0…3)，87组同角色 tensor 的 type/shape 全一致；但是实际 expert byte prefix 已不同，例如 j=0：

| 张量 | L16 / L20 / L24 前256B SHA256 前16位 |
|---|---|
| gate_exps | 40c344f3ff7860d1 / ca71af57da056df5 / 1089347ef514c667 |
| up_exps | 5c4cb9b56d418545 / 70b3006276d2ab01 / 2142c36ac3042e80 |
| down_exps | bed979bd4582518c / eacb24c0bca66dc1 / d365afe8147bbd8d |
| router | c88d516c844fbaf8（三者前缀均同，后续完整 hash 亦相同） |

各三元组任意两者均不同，前缀的单个不同字节就否决整张量 exact alias。两路独立代理随后覆盖 j=0..3 的全部12组 routed gate/up/down：36个 tensor 首256B均成功读取；12/12组的三份均不相同。另一路以2KiB取样，36/36两两比较同样不等。L19/23/27 的 down_exps 前256B哈希 bf32d6dd85916d5b / b195ea9c02aacd29 / 69bbdd0c11fb3750。这个结果排除全部12组同角色整张量原字节 alias；不排除源 BF16 等价或未来分块共享，但后者当前尚无证据。**量化器可能独立选择码字、尺度或混合策略，不能由 BF16 同源推断量化 byte-equal。** 本档名 IQ3_S，实际 j=0 gate/up/down_exps 均为 ggml type22 IQ2_S，单张82MiB；现引擎 [matrix.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/kernels/src/ops/matrix.rs#L41-L72) 支持 Iq2S 类型识别，但须验证真实 route/prefill/verify dispatch，不能套用当前 IQ3_S/DQ3 热路径。通过这一最低成本读取已排除一大块原设想。所有范围用 GGUF data_start+tensor.offset、长度256/2048、状态206及 Content-Range 复核；下载前需验证固定文件 hash。不要为获得 exact alias 直接合并不等 tensor。进一步已完整读取 12 张 router FP32（每张 2,097,152B），四组三遍完整 SHA256 均组内相等，前16位分别 5c1bf7243deadbb0、7a0ddca364ce60ca、1232d185691e8fbc、b76035fce16a5472。故确证可减少16MiB 重复文件 payload，待核其余71组约307.104MiB。固定 GGUF 的同位整张量可去重文件字节区间现在为 [16,323.104]MiB（非已测实际显存）。参见[固定 GGUF 主分片](https://huggingface.co/Numaro/Agnes-3.1-Flash-NumaroQ-GGUF/blob/b4cd2d734fef55bc2473941fea6d7a5e1d81722d/IQ3_S/Agnes-3.1-Flash-NumaroQ-IQ3_S-00001-of-00002.gguf)。

### 4.2 现有代码具体缺口

- [ExecutionPlan::looped](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/plan.rs#L188-L246) 已维护 weight_layer/visit/state_slot、PLE 单次、extra GDN/QSA 独立状态，并拒绝重复状态槽。无需重复发明 visit abstraction。
- [config.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/config.rs#L203-L228) 已按层数与类型构建，但 model_type 及元数据须适配。
- [attach_mtp](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/drafts.rs#L89-L105) 当前拒绝 loop/已有 draft；[checkpoint_on](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/state.rs#L698-L715) 明确拒绝 open-step/MTP/loop，[graph 捕获](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session/launch.rs#L822-L885) 同样排除 MTP/loop。Agnes 先作为普通展开 trunk，不打开既有 LoopedQwen 适配器；MTP 单会话通过后，再为事务/恢复增加明确合同，不得删掉保护绕过测试。
- [plan fingerprint](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/plan.rs#L292-L323) 不独立包含新 damping/实际量化/草稿 artifact；cache/graph 模型身份需要包含全 manifest 与执行语义。当前 DFlash2 taps [19,23,27,31,35]（NextAttnInput [20,24,28,32,36]）不能简单整体+8；Agnes 必须使用对应原生 MTP 或专门训练的 draft。



## 5. 4090 容量与速度预算

### 5.1 量化候选

Numaro 的公开主 GGUF（不含 host PLE）与 32K 测试：

| 量化 | 主分片十进制 GB | 主分片 GiB（约） | PRO 6000 实测 MiB@32K | 以本机 24,564MiB 相减的余量* |
|---|---:|---:|---:|---:|
| IQ3_S | 18.838 | 17.54 | 19,659 | 4,905 |
| IQ4_XS | 24.058 | 22.41 | 24,557 | 7 |
| Q4_K_M | 25.971 | 24.19 | 26,317 | -1,753 |

\* 跨设备的算术示意，不能视为 4090 实测。外部使用 Q8_0 KV、MTP2，布局、allocator、显存单位、模型加载及 vision 会变化。固定文件主分片 18,837,544,480 B、host 分片 11,531,207,872 B；单独的 11.531GB PLE 约10.74GiB 应优先在 RAM。当前用户约62.5GiB 可用，不能同时把多个量化、全量 BF16 与大页缓存常驻 RAM；官方 index total_size=127,244,626,680 bytes≈118.50GiB，无法全载入本机 RAM。校验以逐分片 streaming/mmap/range 为主，磁盘预算确认后下载，避免同时下载整个权重集。

IQ3_S 是起步容量候选，IQ4_XS 是质量对照（可在 CPU/分片参考或其它可用设备离线核验，非必须部署）。Numaro 报告 IQ3_S 与 IQ4_XS 的 code KL .02776/.01248、code top1 95.98%/97.08%，说明更高精度可能收益明显，不能默认量化后保持任务能力。IQ3_S 工具 off 240/240、thinking 59/60，属于发布者合成检查。优先对照相同 checkpoint、相同 template、相同张量分配，而不是用名字 IQ3_S 认定与 Qwen4 GSQ-RCO 等价。

### 5.2 KV 与重复权重的容量公式

按本地 [memory.rs FP8 QSA 分配](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/memory.rs#L191-L205)，每 QSA 层每 token 2(K,V)×2(kv heads)×(256+4B scale)=1040B；只算 K/V+scale，Agnes 12 层为12480B/token，Qwen4 10 层10400B/token：

| 合计 token | Agnes KV MiB | 相对 Qwen4 增量 MiB |
|---:|---:|---:|
| 32768 | 390.00 | 65.00 |
| 204800 | 2437.50 | 406.25 |
| 2×129024（与容量示例一致） | 3071.25 | 511.88 |
| 342064 | 4071.20 | 678.53 |

若沿用 [本地原生 MTP 分配](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/memory.rs#L290-L293) 的全长 FP16 K/V，单层额外2048B/token，204800 capacity 即400MiB，另计 MTP 权重、索引和工作区；如果替换现有 DFlash2 必须减去实际释放项，不能双算。若索引仅按1个128维池化 key/4 token、INT8，则32 B/token/layer（FP16 两倍）；实际按 scale、浮点 tail、page padding、候选选择、scratch、draft 独立缓存与 GDN state 逐字节计。36 GDN 比30多6层；若每层 32×128×128 FP32，单会话多12MiB（不含卷积/中间量）。这是条件预算，不是整个模型或 GPU 实测。

每个 routed gate/up/down 的理论元素数：256×2048×512×3=805,306,368。额外8层6,442,450,944元素；假设每权重有效 3.5/4.0/4.5 bits，且额外全部精确相同，理论上为2.625/3.000/3.375 GiB。**这不是 Numaro 实物上限。** Numaro IQ3_S 从实际目录按 tensor span 统计 L20–27，expert 2,063,597,568B=1968MiB，其余338,799,104B≈323.10MiB；全体精确相等的反事实总上限约2.237GiB（含布局 padding；真实 alloc 另测）。已经通过两路独立的 256B/2048B 样本比较，排除四个同位层的全部12组 expert 的整张直接 alias；需从上界扣除1968MiB。**75组非 routed-expert tensor 的反事实最大空间仅323.104MiB；其中16MiB router 已证实为相同文件字节，其余71组≤307.104MiB 未知。** 该上限还包含对齐，并非实际 VRAM 分配收益。

```
S_exact = Σ 每个完全相同的物理存储类 [(引用数−1)×实际分配字节]
VRAM_peak = nonaliased_weights + MTP + active_KV + parked_state
          + QSA_index + GDN/conv + graph/workspace + allocator/driver + reserve
```

超过采样证据的保守容量预测：按100%重复 experts 去重的理想模型算2–3GiB并不适用于当前 GGUF。即使其余323MiB全部相同，也不足以抵消双长342064的额外678.53MiB KV；按本机 [session.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/7e6a0ecfd467047bee36a5e39761ad42e181a201/crates/model/src/qwen4/session.rs#L8-L11) pooled index 的两分支（ASTRAL_Q4_IDX_K16=1 为 FP16）增量合计约720–762MiB；204800时增量约431–456MiB（均未计 GDN/MTP，须读取有效 flag 与 allocator 证据）。现成 IQ3_S 只能对剩余非专家张量做低成本 hash；上界本身已低于512MiB工程门槛，不开 GPU alias 窗口，不打乱当前队列。将官方 BF16 相同权重以同一个量化结果输出，是一个**新量化模型**方案：只有完整 BF16 equality + 同等或更高 bit allocation + 与独立量化版本同条件非劣任务质量三门通过，才可以考虑，不允许叫作当前 GGUF 的无损改造。

此前 Z10 双长342064 tokens min idle531MiB、floor448MiB，仅83MiB余量；[v562 结果](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/tools/q4/results/q4_mx_tasks_20270101/README.md) 两小时完整运行仍 NOT_RUN。先独立测 Agnes 的实际 pool 和驱逐情况，不能继承 Z10 通过结论。释放显存优先高精度或主+子容量，不设强制4GiB预留。

### 5.3 端到端性能 break-even

粗模型：单 token 原样 48 层相对 40 层执行成本上升，线性近似 ratio 1.20（实际受权重精度、访存、MTP、HC 和上下文影响）。原版不使用草稿的基准为 D0；Agnes 每次 verify 需要测得 proposal+verify+commit，定义相同工作量的平均接受输出 A。

```
effective_ms/token = (propose_ms + verify_ms + commit_ms + scheduler_ms)/accepted_tokens
model_time/task = prefill_ms + generated_tokens * effective_ms/token + retries
seconds/success = 全部任务总墙钟时间 / 完成且通过任务数
```

若纯模型每 token 成本比当前 Qwen4 高 1.20×，在同等质量下需要输出 token 数减少 >16.7% 才能持平。假设基线相同，计算以下示意，不是预言：

| 每 token 耗时比 | 输出 token 比 | 模型 decode 总时间相对基线 | 解释 |
|---:|---:|---:|---|
| 1.20 | 1.00 | 1.20 | 慢20% |
| 1.20 | 0.90 | 1.08 | 慢8% |
| 1.20 | 0.80 | 0.96 | 快4% |
| 1.05 | 0.85 | 0.8925 | 快10.75% |
| 0.90（假设 MTP 足够强） | 0.90 | 0.81 | 快19% |

历史 55题×5 高思考（非 xhigh）中，current/Z10 的 model seconds/success=41.2/53.8，wall seconds/success=93.1/127.1；当前模型计算占约44.3%。即使模型阶段减少 20%，在同等成功数且外部工具成本不变下，理论整体墙钟仅少8.9%。在 Xhigh 新 baseline 重测这一比例，不能将旧 high 数据用于直接宣称优越。若成功率变高，可用总消耗/成功数识别价值，即使 token/s 较低也可能值得。

## 6. A31-01：检查点字节与阻尼审计（CPU 先行，P0）

**假说**：可找到完全相同的权重存储，同时维持真实的 48 层基准。Damping 已在发布检查点编码，实际数学位置从原始训练/转换证据确认，不能从同名层推断。针对已证不等的12组专家不再逐字节读取整张；仅研究源 BF16 完整一致性或新量化时才需要重开。

建议脚本 `tools/agnes/a31_01_manifest.py`（拟建，非当前文件）。先获取固定版本配置、index、Tokenizer、MTP 文件、量化头；禁止执行下载来的 trust_remote_code，先审阅并隔离。Safetensors 读取只需前8字节 header length、header 条目（dtype/shape/data_offsets）；再逐 tensor 流式 SHA256。GGUF 解析类型、逻辑形状、offset 及实际片段长度，不能将 padding 混入有效 payload，亦不能忽略 quant scale。只下载目标层涉及的分片或支持的字节范围，使用 bounded memory；全部源权重需要时另行确认存储预算。

```text
for visit=16..27:
    structural_layer=16 + (visit-16)%4
    for tensor in ordered_layer_tensors[visit]:
        key = (dtype, shape, layout, bytes_sha256, quant_metadata_hash)
        emit(visit, structural_layer, suffix, file, offset, len, key)
        compare same suffix at visit+/-4,+/-8
```

记录完全相等、类型/尺度不同、形状不符、数值近似（只研究，不合并）四类。分开核查 routed experts、shared gate/up/down、router、GDN/QSA projections、norm、HC block_inject、PLE、output gate；不能因为 sampled norm 相同就跳过 expert。矩阵差异可用分块 max abs、cosine、relative norm、每专家直方图，若怀疑某组仅乘以常数，拟合 `W_v ≈ c W_0` 并验证 residual 以及非线性/quant 影响；只作为阻尼证据，不能强行用 scale alias。把三个 4 层段首尾的 HC hidden、injection、层状态记录为 reference trace。

**验收**：所有候选 byte equality 100%、无未知 padding/scale 合并，生成可重放 manifest 与 savings；如果全层不等就保留独立权重，只推进真实相等项。若无足够收益，转 A31-02，不为 alias 强行重训。

产物：`manifest.jsonl`、`tensor_alias_map.json`、`damping_evidence.md`、`capacity.xlsx` 或 CSV、`sha256sums.txt`。

## 7. A31-02：几何最小接入与参考正确性（P0）

候选 branch/model ID 与生产独立，例如 `agnes31-lab`，不可修改正在服务的 provider。保留现有 Qwen4 40 层分支、对应 model fingerprint。默认先不开共享、草稿、视觉、采样；48 层同一公式的普通 text-only target。

1. loader 支持 48 trunk 及明确 MTP suffix；按文件 metadata 验证每个 tensor，不能把 40 当 hardcoded draft 层、忽略最后8个 block 或让 tokenizer fallback 到 Qwen4。
2. 将几何与执行访问号分离，确认 DB/allocator/shape/graph keys 从 model descriptor 派生。复用当前 GDN/QSA/HC/MoE/PLE kernels 的前提是所有参数、布局、tie order 与 dtype 匹配；发现不匹配只新增隔离分支。
3. tokenizer / special tokens / chat template 独立审计，官方 `generation_config.json` T=1,p=.95,k20，eos ids 248046/248044。xhigh reasoning effort、工具名/argument 转义、stop tokens 及 BOS/EOS 重复必须与发布方规则比较。不要偷换到当前 Qwen4 模板以获得较短输入/更好缓存命中。
4. 官方 PyTorch reference [忽略 MTP 权重](https://huggingface.co/Agnes-AI/Agnes-3.1-Flash/blob/1dee682a8f3fd044fe6fc58c4306cb39124db1e5/modeling_agnes_moe.py#L2492)，可用于 target 层边界、logits 检验，不能直接当 MTP oracle。先用同一权重/同一精度，必要时逐层 CPU reference、短 prompt、模型分段验证而不必把 118GiB 全载入 RAM。
5. 量化误差与引擎误差分开：同 GGUF CPU dequant + scalar math 对新 CUDA，官方 BF16 对分片 dequant reference 是量化 fidelity。两种误差不能混在一个 KL 数字中。

实验：固定 32/256/2K/8K token prompts；teacher-forced 每 token 层 0、15、19、23、27、47 与最终 logits、各 GDN state、QSA selected ids/tails；比较单次 prefill、chunks 1/8/31/32/33、切块不同与 prefix-hit；phase 1 在能运行的最短长度通过后才增加。既有 exact kernel/CPU fixture 要优先复用，reference 若只提供 torch BF16 则先定义该格式数值误差限，不声称 BF16 vs GGUF bit-identical。对于同量化/同 kernel layout 的 feature flag，要求 bitwise/readback state exact。任何非有限、层缺漏、错误 cache key、工具 schema 差异均停止。

## 8. A31-03：非侵入式共享存储（P2，固定 IQ3_S 不开 GPU 窗口）

最小设计（已有 ExecutionPlan 已具备 Visit/state_slot 区分；此处只展示所需 storage identity 层，绝不是重构现有 planner 的要求）：

```rust
struct Visit { weight_set: WeightSetId, state_slot: VisitId, layer_kind: Kind }
struct WeightBlob { identity: ContentIdentity, device_addr: DevicePtr, byte_len: usize }
struct ModelPlan { visits: Vec<Visit>, mtp: Option<MtpPlan> }
```

`weight_set` 仅包含 manifest 确认等价的不可变存储引用；`state_slot` 永远是完整的逻辑访问号，不使用 weight_set id。将 alias mapping 与 storage ownership 解开（Arc/生命周期/引用计数），禁止双重释放；graph replay 不得指向已回收地址；上传一次，推理层可分别持有相同 pointer。应支持 partial alias（例如只对某些专家投影相等），不是强制按整个层去重。

本工作包的 GPU 部分仅对未来通过完整源权重审计或新的统一量化 artifact 重新预注册；现成 Numaro IQ3_S 不执行。

**Feature Flag 提议**：`AGNES_EXACT_WEIGHT_ALIAS=1`，default off。固定同一模型与随机种子、CUDA 图、quant layout。A=原样48层，B=仅 byte-identical alias，C=若 B 通过将实际释放显存分给 capacity，D=用释放显存提升指定权重精度（D 是单独质量研究，不属于 bitwise 等价）。

检查：初始上传哈希，地址 alias/不 alias 清单，单层输出、整个 forward、prefill/verify、拒绝草稿后的状态回滚、EOS、reset、prefix-hit、session 迁移、日志不漏数据；50 个种子 greedy+sampling。要求 A/B 相同输入相同 sampler 时输出与所有状态逐位一致。容量验收：实际显存节省 ≥ 512MiB 才进入双长会话压力验证；低于此阈值若实现几乎零维护成本可保留实验，不进入生产。预期收益只写实测 MiB，不将节省显存宣传为提升 decode 速度。 

## 9. A31-04：原生 MTP、查找与未来并行草稿（P1）

现有 Qwen4 已经有 draft/verify、位置 RNG、lazy fold、lookup 与多 session 合并 verify。[Q4-13M 历史](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L2102-L2107) 46次实测，fresh/输出一致，GPU/CPU≤5.3e−4，但最佳深度2 MTP ms/token 仍为 DFlash2 的1.364倍。Agnes 是不同 target，不凭旧结果拒绝，也不得认为 native 一定更快。不能把已有投机功能当作 Agnes 新创新。值得验证的是 Agnes 发布的对应 MTP 在循环训练改变了 target logits 的前提下，是否更贴合 target、减少 propone/verify 净时间。其 GGUF 对应 blk.48，官方 safetensors 用独立 `mtp.*`；确保 embedding 重用、final HC mixer / hidden 接口及 position/RoPE 匹配。

A 没有草稿，B 仅原生 MTP（K=1/2/3/4 且按实际实现可用范围），C 仅已有 N-gram/lookup，D MTP+lookup 统一候选选择；旧 Qwen4 DFlash2 作为现有生产性能参照，不直接把 draft 权重塞给 Agnes。先以相同 target 和 greedy 验证所有 token，然后用现有 position-seed 测采样耦合（若随机方法变化则独立验证分布而不是假装 seed 可比）。收集每轮 candidate 来源、propose time、verify width、accept length、retry、cache state commit/rollback、spec TTFT、inter-token p95。

参考 Strata 8K/28K 的开关收益，但硬件和草稿长度不同，不作为预期本机速度。CPU 离线 replay 先筛选真实 coding 里的接受率与重合率。独立计入 draft KV/workspace；在两路/三路并发时只启用可证明不超显存的草稿宽度。若收益 <3% 整轮或增加真实任务失败，停在当前 target baseline。可推进门槛：相同模型质量及正确性不降，真实 trace model-time 改善 ≥5%，且 seconds/success 改善 ≥3%，置信区间不跨零再进一步。

## 10. A31-05 / 06：真正部署价值，不只跑分（P1）

### 10.1 相同环境的质量与速度

冻结当前 Qwen4 模型 hash、draft、实际 xhigh template、generation limits、tools、harness 版本与题目 sha256。对照组：Qwen4 current、Qwen4 Z10（若适合单列且非已部署）、Agnes IQ3_S 原样 target、Agnes alias（同模型正确性门）、Agnes matched MTP 以及独立的高精度参考。运行以题为单位交错 A/B 顺序、同 seeds、同工具缓存策略、外部工具超时等；不要混入 off、low 结果替代 xhigh。

- 先 smoke：20–30 题，包括 tool call 双层 JSON、转义、缺失文件、编辑代码、执行测试、重试、long-context retrieval、无正确答案拒绝/校准；工具参数必须合法，真实 repo 文件与单测验收。任务集固定，不以作者提供的答案脚本 hash 顺序错误复现旧误判。
- 完整评估：既有 55 TaskBench×5 轮及可复用 Pi/Codex 真实任务集合，额外对长会话、难题/未知问题、停止误判和工具选择错误分桶。记录 pass@1、成功任务耗时、知识幻觉、思考/输出 token、prefill/TTFT、p50/p95、预算超时、异常原因。
- 建议非劣门：paired-bootstrap 95%置信区间成功率差下界≥-2pp，内容错误/工具错误/安全错误不能恶化；+相同性能层面的比较要求 seconds/success 降 ≥5%（95% CI 支持）。若质量提升显著（建议 >3pp 且下界>0）但速度下降，可单列质量优先候选，按真实任务时间/价值得失评审，而非自动部署。宁可维持原模型，也不通过减少 thinking token 上限掩盖难题退化。
- 公开榜单仅用于选择测试集；不要把 xhigh top_k=20 与当前默认参数静默混用。主分析采用实际生产采样，额外运行匹配官方 T/p/k 作可解释的对照；严格记录参数。

### 10.2 长上下文与并发

当前 4090 已实现真正交错并发/合并 verify 和完整 session parking、历史两长会话容量 gates；不是重新做 FIFO 或引入新调度器。按相同模型内 A/B 先核对 B0/B1，再跨模型比较。

| 场景 | 输入组合 | 要观察 |
|---|---|---|
| M0 | 8K/32K 单会话 | 正确性、冷与热 TTFT、plain/spec |
| M1 | 128K/200K 单会话 | KV/索引成本、实际连续生成 512/2048、长任务质量 |
| M2 | 两个129K（沿用台账 MX gate） | 首 token P90≤1.5s、无稳态 eviction、idle≥1024MiB |
| M3 | 196K main + 2×8K/16K 小 agent | 三方真实 overlap、主恢复、每路 token/s 与 ITL 独立计数 |
| M4 | combined 342064 token 的 Z10 对照 | 使用已有压力输入，容量 floor448MiB；两小时稳定性测试缺口不能自动判 PASS |
| M5 | Pi/Codex xhigh 实际多轮调用 | API tool schema、cancel/EOS/retry、parking、前缀身份 |

验收规则：peak≤设备范围、无 CUDA OOM、无 scoreboard 路由错配；相同模型 alias 前后输出一致；每路顺序正确，不拿多路合计吞吐替代单路 P95；保留原有每 session 独立 KV、GDN、PLE、indexer tail、MTP/lookup 状态及 position RNG。若模型模板改变前缀 salt，允许预期冷启动但明确计入耗时。混合 workload 主会话恢复 P90、不饥饿和真实任务成功必须优于或至少不劣原生产合同。

## 11. A31-07：阻尼循环机制研究与 Inkling 迁移（P2）

这一工作包的目标是解释何时循环真正有价值，而不是再执行一次旧浅循环试验。历史反例：
- [Looped Qwen LQ-R03](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/docs/07_tasks.md#L2933-L2951) t3 相比原版思考 token -16%/-9%，token 时间约1.9×，端到端 +72–75%；t2 也更慢。低思考 effort 虽更快但能力有损，不代表原生训练的阻尼结构不会成功。
- [Inkling C32-R2](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L277-L282) 48道自然思考 coding 题仅7/48，native R3 48/48；每成功题时间约21.2× 更差。C32 已结案，不重启。
- [Inkling R17 last-loop KV](https://github.com/lkyprogramer/CodexGame/blob/f8c5f3479e96fdee00cf5af91e028970e8213f35/ledger/CHANGELOG.md#L2702-L2707) 拷贝 KL .028/.0621/.0636（8K/32K/130944）失败；不同 visit 的卷积和 KV 独立是现有不变量，不能用 Agnes 的权重共享理由改掉它。
- v561 3/4bit V 额外 KL .0065/.0098，超过 .0016 gate；这一探索不重开 KV 低比特路线。最新 v563 18 PR 中5合入13拒绝，机器码不变，#108 Q4_K decode 变慢 .8%、#100 长 prefill +.3% 均拒绝；不是 kernel 再优化窗口。

研究矩阵（固定已训练模型权重，不重新训练）：
1. A 原始 Qwen4 40 层；B Agnes 原样48层；C Inkling native R3。只比较各自正确的原生运行，本质是模型间比较，不能把全部能力差归功于阻尼。
2. 对 Agnes 的三遍 4-layer 组记录同 tokenizer teacher-forced hidden/logit trajectory，layer 19/23/27 表示、相邻增量 norm、余弦、top1、熵、正确答案首次 top1 的 visit；中间 hidden 经过 final mixer/输出头仅是诊断，未训练 intermediate head 的读数不能替代模型答案。
3. 用固定图遍历难度 ladder（2/4/6/8 hops；随机节点命名；保证单 token 答案并固定 prompt 长度）做 linear probe 与 held-out graph split，评估中间节点真实可读性。加入同范数随机干预/不同节点 activation patching 验证因果链，区分 predictive refinement 与 stepwise composition。每个 difficulty bucket 至少 200 独立样本，且多 seeds；probe 不看测试标签。
4. 仅在 isolate 实验中修改一遍阻尼系数或拷贝权重，分别录得 endpoint 与 next token state；如果 checkpoint 已融合阻尼但无法恢复原 F，不应解释为对 1/3 进行严格反事实干预。先有训练/转换公式和源权重才可做 1/3 vs 1.0 的单因素 ablation；否则只是不同模型扰动。
5. 真正迁移给 Inkling 的做法是验证稳定、受训练的残差更新、独立 visit 状态和 draft 对齐是否改善难度区间。仅在有训练/小 adapter 条件和独立 held-out task set 时开新实验；不以当前失败的 C32/EarlyExit 改名重跑。动态循环 stop 不能仅靠 cosine 小或置信度提升，仍需真实任务非劣及 causal state correctness。

可发表的候选假说：**经过训练或 checkpoint 级构造的稳定循环模型，在相同单卡显存下通过权重与逻辑状态解耦，能以额外的计算深度换取更高的成功/秒；收益受任务相对难度约束。** 这不是论文结论，需要 matched training/control、真正成功/秒的改进、重复性和可复现数据。仅证实 alias 省内存没有新算法创新。

## 12. 项目执行计划、验收与回滚

建议候选分支目录（均为拟新增，不宣称当前存在）：
```
research/20270101/agnes31/
  00_source_lock.json
  01_tensor_identity.jsonl
  02_reference_parity.jsonl
  03_alias_budget.csv
  04_mtp_acceptance.jsonl
  05_taskbench_paired.jsonl
  06_concurrency_trace.jsonl
  07_loop_mechanism.md
  decision.md
```

| 阶段 | 估计工程投入（非承诺） | GPU预算 | 决策 |
|---|---|---|---|
| A31-01 | 0.5–2 工程日 | 0 | 所有必需元数据可核实；确定 alias 净收益 |
| A31-02 | 1–3日（成熟算子复用） | 首次短窗口 | 同格式 parity，MTP off |
| A31-03 | 现成 IQ3_S 仅 CPU 余项；新 artifact 另排 | 0（现成 IQ3_S） | 上界323.1MiB已低于512MiB；新版本方可重开 |
| A31-04 | 1–3日 | 专项窗口 | 单独比较 native MTP 与 lookup |
| A31-05/06 | 3–6日或按任务时长 | 完整 eval | 真实质量、成功/秒与长并发 |
| A31-07 | 2–5日 CPU/少量 GPU；训练另排 | 不占主线 | 仅在有明确机制证据后启动 |

### 验收清单（每项记录 RUN/NOT_RUN/PASS/FAIL/BLOCKED）

- [ ] 固定官方、GGUF、Strata PR、实际 main 和 ledger SHA；禁止悄悄更新权重。
- [ ] 检查官方 license、第三方 kernel/packer 许可。
- [ ] 统计实际 BF16/quant bytes、RAM、disk、host PLE。
- [ ] 解析 48 trunk、1 MTP、36/12 GDN/QSA、vocab 与 PLE 层号。
- [ ] 证明 damping 是否编码；参考未证实时不施加额外 1/3。
- [ ] 每候选 exact tensor identity 包含 dtype、shape、layout、scale、payload。
- [ ] 相似性和精确性分类，禁止 lossy alias。
- [ ] 按实际物理分配生成 savings，估计和实测分列。
- [ ] 确认每 visit state 唯一，禁止 Kv/conv/SSM 混用。
- [ ] 原生48层 MTP-off reference 冷 prefill / decode 对齐。
- [ ] 32/256/2K/8K layer-wise golden trace。
- [ ] prefill chunk 1/8/31/32/33 的边界正确。
- [ ] QSA pooled index、tail、causal mask、top-k tie 一致。
- [ ] GDN FP32 state/conv histories 与参考对齐。
- [ ] PLE tokenizer hash、BOS/EOS、特殊 token、模板逐项测试。
- [ ] HC residual 与 router 选择对照；不会二次阻尼。
- [ ] blk.40–47 全部执行且 MTP blk.48 只用作草稿。
- [ ] 量化误差与实现误差分别记录。
- [ ] exact alias 前后 greedy bitwise 输出。
- [ ] alias 前后相同 sampler/seed 语义与 state bitwise。
- [ ] allocator ownership/graph pointer 与释放或重建无 UAF/double-free。
- [ ] prefix cold/warm、parking/restore、cancel、EOS 回滚一致。
- [ ] 测量 alias 和未 alias 的 GPU high-water、host memory。
- [ ] 新 MTP 和旧 lookup 的 candidate/verify/commit 单独计时。
- [ ] greedy plain/spec token exact。
- [ ] 采样位置 RNG / residual correction 原契约或分布检验。
- [ ] 0/1/2/3/4 或实际 supported widths 逐级验证。
- [ ] 真实 workload 攒出接受率和每轮实际成本。
- [ ] TaskBench 55×5 paired 随机顺序、固定任务及 seed。
- [ ] xhigh 原生 template/tool budgets；code 文件和单测通过。
- [ ] 真实工具错误、幻觉、format/content failure 分开统计。
- [ ] 质量 CI 与 seconds/success CI，预注册门槛。
- [ ] 8/32/128/200K capacity，MTP 与 workspace 计入。
- [ ] 2×129K MX gate：P90、idle、eviction。
- [ ] main+2 子 agents 三路真 overlap，验证独立状态。
- [ ] Z10 高压输入等价重放，不以跨设备结果替代。
- [ ] 两小时持续读写/回滚验收独立记录。
- [ ] Loop 机制固定测试集、难度分桶、probe train/test 隔离。
- [ ] 因果 intervention 随机控制，避免仅凭读出概率声称推理。
- [ ] 记录性能/质量负结果，不覆盖原历史台账。
- [ ] 所有 flags default off，隔离权重与 cache namespace。
- [ ] 完整决策日志、复现命令、结果 SHA；真实生产切换另审。

**部署回滚**：现生产 Qwen4 binary、参数、权重 hash 保持；在独立 lab 端口验证，不能同时占用现生产 GPU 而不获批准。回滚关掉 feature flags 并恢复原模型/对应缓存命名空间，禁止不同模型复用 session/KV 文件；重启后跑已存在的 HTTP/chat/responses/工具/前缀验证。未通过任一步不继续扩大实验，无需修改生产。

**最终建议**：先把全部力气放在原始 checkpoint 的真实 reference parity 与 tensor-level 权重去重证据。此前实验中，未经训练的循环和浅循环失败，不能推出这个训练过/检查点构造过的模型也无价值；但没有同条件真实质量和净耗时数据，也不能说它已经解决了问题。目前 IQ3_S expert payload 两路抽样已否决全部12组 routed exact alias，因此先验证 A31-02 的完整展开模型和实际 native MTP 价值；仅将确认相等的 tensor 纳入 A31-03。若按原生容量无法双长驻留，则评估从官方 BF16 相同源权重统一量化的新模型分支，重新做质量与容量门。最值得优先验证的是更强真实编程能力能否抵消额外八层计算，最终提升成功/秒。
