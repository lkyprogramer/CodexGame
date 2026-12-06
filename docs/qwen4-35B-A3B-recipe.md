这个项目值得借鉴，而且与我们当前 **Qwen4 接入 → NVFP4 优化 → DFlash2 → Looped-Qwen4 融合** 的技术路线高度吻合。

它不是一个独立推理引擎，而是基于 vLLM、RadixArk 量化模型和 FlashInfer，针对 DGX Spark 做的 Qwen4-35B-A3B 专项优化部署项目。

真正有价值的不是部署脚本，而是作者解决的几个底层问题：

- Qwen4 超连接架构下 DFlash2 的隐藏状态提取。
- 根据草稿接受率动态调整推测解码深度。
- Draft LM Head 独立 NVFP4 量化。
- NVFP4 KV Cache 与稀疏注意力结合。
- 针对特定 GPU 架构的 GEMM 调优。
- 长上下文与高并发下的运行时调度。

尤其是前面三项，对于你自己的推理引擎有直接的参考价值。

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

myllmbox/qwen4-35B-A3B-recipe · GitHub



## **一、项目实际性能**

作者使用单台 DGX Spark，搭配 RadixArk NVFP4 模型及五层 DFlash2 Drafter，公布了以下数据。

单请求代码生成

# **135 tok/s**

128K Prefill

# **5,849 tok/s**

单请求上下文上限

# **300K**

KV Cache 总容量

# **558.9 万 tokens**

不同任务、不同并发下的总吞吐量（tok/s）

代码混合文本JSON自然语言

0200400600800124681216

以上是项目作者公布的测试数据，吞吐测试关闭了 Thinking，并非独立第三方复测，也不能直接等同于 RTX 4090 上的表现。

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

myllmbox/qwen4-35B-A3B-recipe · GitHub



值得注意的是，代码生成与自然语言生成的速度相差 **2.41 倍**。这说明推测解码的收益高度依赖任务分布，而非一个固定的性能倍数。

## **二、最值得借鉴的六项底层技术**

### **1. DFlash2 隐藏状态提取：P0**

这是 Qwen4 接入 DFlash2 的关键，不能直接沿用 Flash-Next 的实现。

Qwen4 采用四路 Gated Residual 超连接结构，DFlash2 需要提取的不是普通 Transformer 层的输出，而是经过超连接混合及归一化后的 Attention 输入。

Qwen4 主模型与 DFlash2 的特征提取位置示意

RadixArk 的 Drafter 参数如下：

| 参数               | 配置             |
| ---------------- | -------------- |
| 草稿模型参数量          | 395M           |
| 草稿模型层数           | 5              |
| BF16 权重          | 约 790 MB       |
| Target Layer IDs | 19、23、27、31、35 |
| Hidden Size      | 2048           |
| Sliding Window   | 2048           |
| 最大草稿数量           | 7              |
| 验证宽度             | 8              |

[image](https://www.google.com/s2/favicons?domain=https://huggingface.co\&sz=32)

Hugging Face+1

**对我们的启发：** 不应该为 DFlash2 单独硬编码五个层的提取逻辑，而应该建立统一的中间状态捕获机制。

建议抽象以下接口（拟议设计，并非现有代码）：

```
HiddenStateTap {
    physical_layer_id,
    logical_layer_id,
    loop_iteration,
    capture_point,
    tensor_layout,
}
```

这对于未来 Looped-Qwen4 特别重要。同一物理层可能被执行多次，不同循环轮次的隐藏状态存在语义差异。

后续 DFlash2、EAGLE、LoopCD、动态循环控制器都可以复用相应的状态捕获基础设施。

### **2. GPU 端动态草稿深度：P0**

这是该项目中我认为**最值得直接吸收的性能优化策略**。

作者没有固定使用 DFlash2 spec7，而是根据每个请求的实际接受情况动态调整。

配置如下：

| 参数         | 配置          |
| ---------- | ----------- |
| 初始草稿深度     | 7           |
| 最小草稿深度     | 2           |
| 历史统计窗口     | 48 步        |
| 晋升阈值       | 35%、20%     |
| 降级阈值       | 8%、4%       |
| 1～3 并发最大深度 | 7           |
| 4～7 并发最大深度 | 6           |
| 8+ 并发最大深度  | 5           |
| 状态统计       | GPU 端，无额外同步 |

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

GitHub

结合 RadixArk 公布的原始接受长度，可以看出动态调节的必要性。

### **DFlash2 平均每次验证产出 token 数**

Temperature=1.0，最大验证宽度为 8

GSM8K

5.54

MATH-500

5.02

HumanEval

4.52

MBPP

4.52

AIME 2026

3.98

MT-Bench

2.79

全部 2,430 次请求平均值

**4.354**

[image](https://www.google.com/s2/favicons?domain=https://huggingface.co\&sz=32)

Hugging Face

不过，我不建议直接照搬作者的阈值机制。我们可以进一步优化为**成本感知的自适应推测解码控制器**：

\\[ k^\*=\arg\max_k \frac{\mathbb E[N\_{\text{commit}}(k)]} {T\_{\text{draft}}(k)+T\_{\text{verify}}(k)+T\_{\text{state}}(k)} \\]

决策依据不只是接受率，还应该包括上下文长度、QSA 索引耗时、MoE 专家命中情况、循环执行深度以及状态回滚成本。

这也可以解决之前 Flash-Next 上 DFlash2 在部分场景端到端收益不足的问题。

### **3. Draft LM Head 独立量化：P1**

Qwen4 的词表大小达到 248320，隐藏维度为 2048，因此 LM Head 本身就有约 5.09 亿参数。

BF16 LM Head

**约 1.02 GB**

NVFP4 Draft LM Head

**约 0.27 GB**

草稿输出头权重读取量降低约 73.5%

该项目在加载模型时额外构造一个 NVFP4 Draft Head，主模型仍使用原始 BF16 Head 验证草稿。

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

myllmbox/qwen4-35B-A3B-recipe · GitHub



这对于 4090 这种带宽敏感的单卡推理非常有意义。

不过，需要注意两个问题：

- 新建量化 Head 会额外占用约 270 MB 显存，而不是直接释放主模型 Head 的显存。
- 需要确保概率拒绝采样使用实际量化 Draft Head 的提议分布，否则可能破坏推测解码的分布一致性。

我们可以进一步测试 INT4、NVFP4、FP8 Draft Head，以及结合 DFlash2 Selector 的稀疏词表投影优化。

### **4. NVFP4 KV Cache + FP8 Indexer + BF16 State：P0**

这个项目再次证明，Qwen4 不适合沿用传统统一 KV Cache 管理方式。

Qwen4 的 40 层中，30 层为 Gated DeltaNet，10 层为 QSA。不同类型的状态必须独立管理。

[image](https://www.google.com/s2/favicons?domain=https://vllm-project.github.io\&sz=32)

vLLM Blog



**Unified State Manager**

统一生命周期与事务管理

QSA KV

NVFP4

Indexer

FP8

GDN State

BF16

Draft KV

BF16

按 vLLM 公布的约 1M context / 8 GiB 口径估算：

| 上下文长度 | 主模型缓存估算  |
| ----- | -------- |
| 32K   | 0.25 GiB |
| 64K   | 0.5 GiB  |
| 128K  | 1 GiB    |
| 256K  | 2 GiB    |
| 512K  | 4 GiB    |
| 1M    | 8 GiB    |

以上是近似线性估算，不包括所有运行时工作区、草稿模型缓存及其他额外分配。

特别值得关注的是，RadixArk 明确指出，DFlash2 草稿模型使用目标模型默认 FP4 KV 时会在 CUDA Graph Capture 阶段失败，因此当前推荐 BF16 Draft KV。

[image](https://www.google.com/s2/favicons?domain=https://huggingface.co\&sz=32)

Hugging Face



后续我们做循环模型融合时，应当将 `snapshot`、`commit`、`rollback`、`fork`、`prefix_reuse` 等能力统一下沉到状态管理层，而不是让各个模型独立实现。

### **5. N-gram Engram 分层存储：P0**

这是 DGX Spark 的方案不能直接搬到 4090 的地方。

| 项目          | DGX Spark     | 你的 RTX 4090          |
| ----------- | ------------- | -------------------- |
| GPU 架构      | Blackwell     | Ada                  |
| 内存体系        | 统一内存          | 独立显存                 |
| 可用容量        | 128GB         | 24GB VRAM + 64GB RAM |
| 原生 FP4 运算   | 支持            | 不支持                  |
| Engram 存储策略 | GPU 可直接访问统一内存 | 应优先考虑 Host RAM       |

DGX Spark 的内存体系与 4090 完全不同。

[image](https://www.google.com/s2/favicons?domain=https://docs.nvidia.com\&sz=32)

DGX Spark User Guide



RadixArk 这个 NVFP4 模型的完整权重仍然有 46.9GB，只有 Routed Experts 使用 NVFP4，其他大量权重仍然保留 BF16。即便将约 20GB 的 Engram 表移到 CPU，剩余部分也不能简单认为能全部装进 24GB 显存。

[image](https://www.google.com/s2/favicons?domain=https://huggingface.co\&sz=32)

Hugging Face



对于我们，更合理的探索方向是：

- Host RAM 中的 Engram 表使用 FP8 或更低比特存储。
- GPU 端建立热点 Engram Row Cache。
- 通过独立 CUDA Stream 异步预取。
- 与第一层 Transformer 的计算重叠。
- 在实际 Agent 长上下文负载下统计命中率及 PCIe 传输开销。

vLLM 官方已经实现了基于 Pinned Host Memory 的异步 Engram 获取，可以直接作为参考实现。

[image](https://www.google.com/s2/favicons?domain=https://vllm-project.github.io\&sz=32)

vLLM Blog



### **6. 针对 Ada 的 NVFP4 执行后端：P0**

我在配置文件里还发现一个值得关注的细节：

```
moe-backend: marlin
kv-cache-dtype: nvfp4
attention-config.indexer_kv_dtype: fp8
mamba-ssm-cache-dtype: bfloat16
```

即使是在 Blackwell 的 DGX Spark 上，这个项目仍然选择 Marlin 来执行 NVFP4 专家权重，Activation 使用 BF16。

对于 4090，我们同样可以采用 NVFP4 存储、W4A16 计算路径。vLLM 已经支持在没有原生 FP4 GEMM 的 GPU 上回退到 Marlin。

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

GitHub



因此，你之前规划的 NVFP4 路线是有实际工程依据的，但要区分：

**NVFP4 权重格式支持，不等于原生 NVFP4 计算支持。**

应该针对 SM89 单独设计 Kernel Dispatch、解量化融合、GEMV/GEMM 路径及量化权重布局，而不是直接移植 SM121 Kernel。

## **三、额外发现了一个更值得参考的项目**

[tonyd2wild/Qwen4-35B-A3B-RTX3090](https://github.com/tonyd2wild/Qwen4-35B-A3B-RTX3090?utm_source=chatgpt.com)

这个项目在双 RTX 3090 上实现了 W4A16、FP8 Engram、MTP 和 DFlash2，而且公开了量化脚本、补丁和测试数据。

### **单请求 MTP 与 DFlash2 性能对比**

双 RTX 3090，TP2，NVLink，关闭 Thinking，tok/s

**代码生成**

&#x20;MTP&#x20;

187.1

DFlash2

329.4

**自然语言**

&#x20;MTP&#x20;

163.8

DFlash2

152.2

[image](https://www.google.com/s2/favicons?domain=https://github.com\&sz=32)

GitHub

代码生成提升约 76%，自然语言反而下降约 7%。

这进一步支持了我们不应该固定使用一种推测解码方式的判断。

未来推理引擎可以构建统一策略控制器，在不同负载下动态选择：

**Adaptive Inference Controller**

任务特征、接受率、上下文、显存、执行成本

Native MTP

DFlash2

N-gram Draft

Normal Decode

**统一验证与状态事务层**

未来扩展：Loop-aware Speculative Decoding

## **四、建议纳入我们后续探索台账的内容**

结合当前 Qwen4 接入及循环模型融合方向，我建议以下优先级，不打断现有计划。

| 探索项目                           | 优先级 | 借鉴价值   |
| ------------------------------ | --- | ------ |
| Qwen4 DFlash2 Hidden State Tap | P0  | 极高     |
| GPU-side Adaptive Speculation  | P0  | 极高     |
| NVFP4 SM89 执行后端                | P0  | 极高     |
| 混合精度状态管理                       | P0  | 极高     |
| Engram 异步获取与缓存                 | P0  | 极高     |
| Draft LM Head 量化               | P1  | 高      |
| MTP / DFlash2 动态选择             | P1  | 高      |
| CUDA Graph 动态草稿调度              | P1  | 高      |
| Loop-aware DFlash2             | P2  | 战略价值极高 |
| DGX Spark 专用 GEMM 参数           | P3  | 低      |
| Linux Host 调优脚本                | P3  | 低      |

## **五、综合评价**

底层架构参考价值

9

Qwen4 接入参考价值

9.5

4090 直接移植价值

5

推测解码优化价值

9.5

循环模型长期参考价值

8.5

基于当前技术路线的主观工程价值评分，满分 10 分。

这个项目本身公开的主要是部署配置和脚本，底层修改封装在 Docker 镜像中，本次没有取得完整补丁进行源码级审计，也没有重新核查你当前引擎的最新代码和台账。因此，以上是技术借鉴评估，不是已确认的代码差异或性能收益。

**我认为真正值得我们长期投入的，是将动态草稿深度、混合精度状态管理、隐藏状态捕获和循环深度控制统一到一个运行时框架中。**

未来 Looped-Qwen4 不仅可以动态决定每次生成多少个草稿 token，还可以动态决定每个 token 需要执行多少轮内部循环。两个维度联合优化，才有机会真正突破单卡推理的性能与模型质量之间的制约关系。