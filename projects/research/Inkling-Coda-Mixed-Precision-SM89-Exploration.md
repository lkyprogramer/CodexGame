# Inkling 混合精度、循环核心与 Coda 质量归因专项探索方案（SM89 / RTX 4090）

**版本：v1.0｜日期：2026-12-23｜状态：研究储备，待授权启动｜关联台账：R8 / T18 / T39 / T46 / LPW07 / T58**

> 核心决策：不新建 MXFP8 生产后端、不替换当前 Qwen4、不重做已有量化调参。真正值得保留的是一个独立、低成本、可证伪的实验：在同一 A4 VarLoop 权重、同一 LoRA、同一循环深度和相同算术条件下，分离最后四层专家的 **原始 MXFP8 表示** 与 **加载后 Q8_0 再量化表示** 的影响，判断其是否构成少遍推理质量缺口的一部分。原版 Inkling 固定三遍和 A4 可变深度模型不可混为一谈。

本文是后续执行合同的建议稿，不是已经实施的改造或 GPU 实测。此前本次调研只运行了公共 checkpoint 文件的 HTTP Range 读取与 CPU 数值计算，不访问用户的生产请求或私有草稿，不影响用户目前的 Qwen4 生产服务。除已经列出的 CPU 抽样，不虚构新的模型级结果。

---

## 1. 为什么值得立一份独立文档

Heman 的文章 [LLM Quantization (FP8, MXFP8 & NVFP4): 0 to 1 LLM Inference](https://x.com/heman10x/status/2135505253500104974) 是量化工程教程，不是新的循环推理算法论文。文章以官方 Inkling-2-Mini 的原始 checkpoint 为实例，读出真实的 packed weight、FP8 scale 与 outer scale，解释了如何复原权重。

真正值得吸收的不是“4 位比 8 位快”这一常识，而是以下三个可操作判断：

1. 量化格式必须由真实权重、scale 形状和数值共同决定，不能根据文件名、配置里的 block shape 或模型总参数数量推测。
2. 区分共享循环核心（重复执行）和一次性的 coda 输出端。权重表示误差、算术误差、路由不连续、跨遍状态传播、输出读出误差分别可能产生不同影响。
3. 你的 A4 原生加载存在一个明确的转换边界：原始四层 MXFP8 专家 → Q8_0。这个转换不等价于恒等映射，但是否改变模型行为仍有待对照。它可以嵌入 R8，而不必为此开启新推理后端。

**现阶段优先级：研究储备／R8 的子实验，不是新的主线。** 生产仍以当前 Qwen4 工作流和质量合同为准。

---

## 2. 模型结构、精度布置及硬件事实

### 2.1 物理层、pass 与 logical visit

官方 [Inkling-2-Mini 模型卡](https://thinkingmachines.ai/model-card/inkling-2-mini/) 与项目 [06_loop_research.md §2、R8](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/06_loop_research.md#L11-L21) 均支持如下划分：

| 区段 | 物理层（0-based） | R3 时访问次数 | 官方路由专家储存格式 |
|---|---|---:|---|
| Prelude | 0–5 | 6 | NVFP4 |
| Recurrent Core | 6–17 | 12×3=36 | NVFP4（共享参数） |
| Coda 前段 | 18–19 | 2 | NVFP4 |
| Coda 后段 | 20–23 | 4 | MXFP8 |
| 合计 | 24 个物理层 | 48 个逻辑 visit | 混合精度 |

R1=24 visits，R2=36，R3=48，R4=60，R5=72。物理层的量化配方不随遍数变化；最后四层 MXFP8 不是第三遍循环，也不是每次循环最后 4 个 layer。其他权重包含 BF16 及 FP32 等类型，特别是小而敏感的 router bias 与循环 cross-pass 投影不能按照“其他全 BF16”擅自降精度。

这个区分决定了因果边界：固定同一 token 及其历史，已经完成的 core 跨遍轨迹不可能由随后执行的 coda 权重转换倒因果生成。Coda 误差可以改变当前 logits、答案置信度和自由生成时随后输入的 token，后者又会通过真实新历史影响未来 core；两种影响必须分开。

### 2.2 格式与算术不能混淆

| 格式 | 单元素 / 共享 scale | 理论原始 payload（含块 scale） | SM89 意义 |
|---|---|---:|---|
| BF16 | 16 bit | 16 bpw | 原生 BF16 MMA |
| FP8 E4M3 | 8 bit，另有外部 scale 策略 | 8 bpw 起 | Ada 支持 FP8 算术/转换；实际 kernel 路径需验证 |
| MXFP8 | E4M3，32 个数一个 UE8M0 指数 | 8.25 bpw | 不代表 Ada 支持 Blackwell 的原生块缩放 Tensor Core |
| MXFP4 | E2M1，32 个数一个 UE8M0 指数 | 4.25 bpw | 不代表原生 FP4 |
| NVFP4 | E2M1，16 个数一枚 E4M3，另有 FP32 outer scale | 4.5 bpw + outer scale | Ada 上主要通过软件解码/其他 MMA 或 GEMV 路线 |
| GGUF Q8_0 | 32 个 int8 加一个 FP16 scale | 8.5 bpw | 成熟 Q8_0 / dp4a / f16 MMA 等现有路径；实际设备布局可能 repack |

NVFP4 的原始约定可参考 [NVIDIA NVFP4 技术说明](https://developer.nvidia.com/blog/introducing-nvfp4-for-efficient-and-accurate-low-precision-inference/) 与 [OCP MX v1.0 规范](https://www.opencompute.org/documents/ocp-microscaling-formats-mx-v1-0-spec-final-pdf)。配置、权重编码与执行时激活精度是三个独立变量。不能因源模型声明了 MXFP8 激活就认为当前引擎已经执行原生 W8A8；也不能把权重解码成 BF16 称为恢复训练前的 BF16 参数。

### 2.3 原始权重解码

对于 NVFP4，文章的 Inkling 示例中每专家外层 scale 为 amax/denominator（示例 denominator 为 2688）。权重还原为：
 
    W = E2M1(nibble) × E4M3(block_scale) × expert_amax / denominator

对于 MXFP8：

    W[e,row,col] = E4M3(weight_byte[e,row,col])
                   × 2**(UE8M0_scale[e,row,col//32] − 127)

UE8M0 0xFF 是保留 NaN，不能当有效指数。相同字节 0x73 按 E4M3 解码等于 176；按 UE8M0 解释是 2^-12。两者不可互换。NVFP4 的 nibble 顺序和 gate/up 切分也必须保持。

### 2.4 真实 header 核验

本次用 HTTP Range 读取公开模型文件首 8 字节和 JSON header（不下载完整权重）。固定原版 revision 5703cc202c340ac1bfcaa761345d5fd4cfc1d21c，另读取 A4 @91a57fe。原版主 shard 19,526,019,168 bytes；主 header JSON 148,408 bytes，共 1,244 个张量（header 元数据不算张量）。A4 主文件尺寸同样由历史台账记录，且本次成功读取同尺寸 header。原版还有 635,801,416-byte 草稿文件；主模型与草稿总下载尺寸不是运行显存。

| 样例 | 权重 shape | scale shape | 结论 |
|---|---|---|---|
| L8 w13 | U8 [128,2304,1152] | F8_E4M3 [128,2304,144] + F32 amax[128] + denominator[1] | 2304 逻辑列，每 16 元素共享 |
| L22 w13 | F8_E4M3 [128,2304,2304] | U8 [128,2304,72] | 每行 32 列共享，无额外专家 outer scale |
| L20 w2（A4） | F8_E4M3 [128,2304,1152] | U8 [128,2304,36] | 同为 [1,32] 实际存储 |

官方配置的 MXFP8 weight_block_shape 写作 [32,32]，真实存储却是每行 32 列各自 scale；A4 L22 的前两行有 25/72 组 scale 不同，验证了不能跨 32 行合用 scale。具体原始配置见 [原版 hf_quant_config.json](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/5703cc202c340ac1bfcaa761345d5fd4cfc1d21c/hf_quant_config.json) 和 [A4 原始模型](https://huggingface.co/thinkingmachines/TML-d24-varloop-research/tree/91a57fe)。

---

## 3. 你的实际引擎与历史证据

### 3.1 当前版本锚点（2026-12-23）

- [引擎 main ef90d89626d868e135f58d31d1f5b62d1d42cdd1](https://github.com/lkyprogramer/inkling-4090-engine/commit/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)
- [台账 4090-report 44ddfe22cfee4e95f9e17901f2263b234d25c0b8 / v3.0.504](https://github.com/lkyprogramer/CodexGame/commit/44ddfe22cfee4e95f9e17901f2263b234d25c0b8)
- [实际生产 v3.0.503 部署回执](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/q4/results/q4_prs_deploy_20261223/README.md)
- 硬件为 RTX 4090 24 GiB，SM89，生产 Qwen4-35B-A3B GSQ-RCO 混合专家、Swift 注意力 overlay、FP8 QSA K/V、微调 DFlash2 草稿、最多 8 总 verify 行与四会话池。本文不触碰这些资产和配置。

旧 Inkling 实验的资产需按 [01_model.md](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/01_model.md#L62-L73) 单独登记：

| 代号 | 模型与格式 | 使用边界 |
|---|---|---|
| A1 | 正式 Inkling-2-Mini，Unsloth UD-Q4_K_XL GGUF @8078d14；17,629,760,736 B | 固定三遍模型、既有规范和 G2 门 |
| A4 | thinkingmachines/TML-d24-varloop-research @91a57fe；19,526,019,168 B 主 shard + 635,801,416 B 草稿 | 可变深度模型；原生 checkpoint 加载时 MXFP8 → Q8_0 |
| W31 | LPW07 的 R3 teacher → R1 core Q/O LoRA（1,032,192 参数候选）；必须冻结实际 adapter/hash | 与同底座同预算对照，不能跨 checkpoint 合并结果 |

A4 在中训练按 1:2:6:2:1 采样 1–5 遍，然后固定 R3 post-training。A1 与 A4 的 744 个加载后张量名、类型、shape 一致，不代表权重值相同。严禁用 A1/A4 间的质量差直接估量转换误差，或在对照中改变 adapter、采样、历史策略。

### 3.2 已有源码，不是新的 loader bug

| 路径 | 实际行为 | 可复用点 |
|---|---|---|
| [crates/loader/src/inkling_checkpoint.rs](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/loader/src/inkling_checkpoint.rs) | Recipe::ExpertScale；NVFP4 无损 nibble/gate-up 重排；Recipe::Mxfp8ToQ8 | 模型 catalog 和 scale 验证 |
| [Mxfp8ToQ8 L506–520](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/loader/src/inkling_checkpoint.rs#L506-L520) | 每专家每行读原 E4M3×UE8M0，按照 sr*k/32+j/32 索引，再量化 Q8_0 | 目标转换边界明确 |
| [crates/quant/src/lib.rs L1436–1459](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/quant/src/lib.rs#L1436-L1459) | block32、d=amax/127、FP16 scale、按 round() 计算 int8 | CPU oracle 对照 |
| [R8 调研定义](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/06_loop_research.md#L69-L72) | 已拆分权重/算术/路由/跨遍传播/coda | 本方案直接挂 R8，不另开主线 |

现有 tests 已覆盖 FP8 decoders、non-finite 溯源、gate/up 拆行以及可选的完整 GGUF 转换匹配。需要的是 *真实原始 A4 权重的精确解码 vs 引擎再量化结果的因果对照*，不是再次证明现有 loader 支持相同格式。

### 3.3 已做过哪些与本问题相关的实验

| 历史实验 | 已确认结果 | 对本方案的约束 |
|---|---|---|
| T18 可变遍数 | A4 R1/R2/R3 PPL=3.6669/3.6262/3.5631；R1 对 R3 top-1=93.24%，KL=.0408。A1 R1 PPL=6.8125，R3=3.5359；R1 对 R3 top-1=71.13%，KL=.6739 | 两者训练不同。只有同 A4 的精度干预能判断 coda 误差 |
| T39 expert-down 算术补偿 | 固定 A1 NVFP4 权重，F32 SiLU/激活与 down GEMV 参照；2040 位置，L6 native→teacher KL .00133，噪声尺度 .00201，NO_BENEFIT | 已否决同一权重下单纯调整 down 算术。不是 MXFP8→Q8_0 权重表示对照 |
| K22-N1 INT8 预填 | G2 set B 的 KL 指标超门，含预填误差传播到 decode/verify，停止 | 不能无质量门地用动态低精激活、INT8 等方案代替自变量 |
| K22-N2c f16acc 分块 | 分块回写后过 G2/num-4L，32K prefill 4.424→4.222s；200K −3.44% | 算术优化有明确单独合同，非本方案 |
| T58 LoopCD-Hidden | A4 核心 Δ21/Δ32 中位 cosine −.456，正向外推失败；局部分数/早退也未过原门 | 输出端不会解释已经出现的 core 奇偶振荡；另见 Limit Cycle 独立方案 |
| LPW07 | 固定教师与学生训练合同；W31 的 R1 改善但仍未达到原始 R3 能力 | 若检验学生端质量缺口，要冻结 adapter 和封存测试，不把已有学生优势误算成 coda 增益 |

数据出处：[07_tasks T18](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L268)、[T39](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L315)、[T58 verdict](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t58/results/20261204T062834Z/verdict.txt)。这些是历史回执，不能把历史 GPU 速度直接视为当前 Qwen4 速度。

---

## 4. 本次新的 CPU 实测：转换误差到底多大

### 4.1 复现条件

- 使用公开 **A4 @91a57fe** 的原始 safetensors，不是作者的 AtomicChat 2-bit GGUF，也不是 Qwen4 模型。
- Range GET：HTTP 206 且 Content-Range 必须与请求一致；拒绝整 shard 下载。
- 遍历原始 row block，按引擎的 E4M3 与 UE8M0 解码规则重构 FP32 values，再以每 32 元素 amax/127 转换为 Q8_0（scale 存 FP16，int8 round-to-nearest ties away from zero）。
- 最后将 Q8_0 解码回 FP32 并计算误差指标；仅 CPU，不测 GPU kernel、不测模型输出。
- 两次独立的抽样核验，不是同一个样本复制两遍。

| 样本 | 精确位置/行数 | 权重数 | block 数 | 相对 L2/Frobenius 误差 | 余弦相似度 | max abs error |
|---|---|---:|---:|---:|---:|---:|
| A | L20.w13 expert 0 行 0–63 | 147,456 | 4,608 | **0.53872%** | 0.999985584 | 0.00036621 |
| B | L22.w13 expert 0 行 0–31 | 73,728 | 2,304 | **0.5442%** | 未记录 | 约 0.000341 |

样本 A 中 147,452 个非零权重发生数值变化；这不等于模型质量下降。极小的再量化误差在绝大多数权重都可能出现，但其方向、实际激活分布、路由和 margin 决定了对最终 logits 的影响。两个来自不同物理层的抽样误差接近，足以说明转换存在量化误差，但**不能外推为全模型困惑度、任务成功率、跨循环推理效果或速度**。

定义：

    relative_error = sqrt(sum((W_native - W_q8)^2) / sum(W_native^2))
    cosine = dot(W_native, W_q8) / (norm(W_native) * norm(W_q8))

相对误差 0.54% 是上述张量级范数，不是准确率下降 0.54 pp。

### 4.2 容量与性能理论边界

A4 实际 header 中 L20–23 每层有 w13=679,477,248 元素和 w2=339,738,624 元素。末四层合计 4,076,863,488 个专家参数。MXFP8 含 scale 8.25 bpw，Q8_0 文件格式 8.5 bpw，差 0.25 bit/weight。

    4,076,863,488 × (0.25/8) = 127,401,984 B = 121.5 MiB

这是 **原始表示字节量差**；没有计设备重排、scale 展开、align、临时 buffer、工作区或显存分配器。不是声称新增 121.5 MiB 可用 GPU KV 空间。若全部直接转 BF16，反而可能增加大量存储；研究参考应逐抽取或逐专家重建，不能为 oracle 把全部 MXFP8 专家全量常驻展开。

另一个关键点是 L20–23 不随 R 增加而重复，共 4 个访问。假定同等有效带宽条件下，仅减少 0.25 bpw 本身的权重流量上限约为该部分的 2.94%（而非全模型）；实际 kernel 吞吐、dequant、布局差异可完全抵消。SM89 没有 Blackwell 原生 MX/NV block-scale MMA。因此这是质量归因探索，**不把它作为 decode 加速项目**。

### 4.3 可复现 CPU 小脚本（建议纳入研究工具，不运行用户 GPU）

以下代码给出抽样的独立数值参照。缩短下载范围，用标准库即可。正式归档时保存模型完整 revision（通过 HF model API 解析 91a57fe 后固定，不自动使用 main）、实际对应 SHA、HTTP Content-Range、tensor name、shape、采样行、源码版本及每段小字节 SHA256。不要用不受控的 header 申请巨量内存。脚本是对本次操作的可复现整理，不是已提交工具。

```python
# Python 3.10+, CPU only. No full checkpoint download.
import json, math, struct, hashlib, urllib.request

REV = "91a57fe"  # execute: resolve and pin complete revision first
URL = ("https://huggingface.co/thinkingmachines/"
       f"TML-d24-varloop-research/resolve/{REV}/"
       "model-00001-of-00001.safetensors")
f32 = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]
f16 = lambda x: struct.unpack("<e", struct.pack("<e", x))[0]

def range_get(a, b):
    req = urllib.request.Request(URL, headers={"Range": f"bytes={a}-{b}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status != 206 or not r.headers.get("Content-Range", "").startswith(f"bytes {a}-{b}/"):
            raise RuntimeError("Not an exact range response")
        data = r.read(b-a+2)
    assert len(data) == b-a+1
    return data

N = struct.unpack("<Q", range_get(0,7))[0]
assert 0 < N < 1_000_000
header = json.loads(range_get(8, 7+N))
start = 8+N
def e4m3(b):
    e, m = (b >> 3) & 15, b & 7
    if e == 15 and m == 7:
        raise ValueError("NaN")
    a = (m/8)*2**-6 if e == 0 else (1+m/8)*2**(e-7)
    return -a if b & 128 else a

def read_first_rows(key, rows):
    v, sc = header[key], header[key+"_scale"]
    e, n, k = v["shape"]
    assert v["dtype"] == "F8_E4M3" and sc["dtype"] == "U8"
    assert sc["shape"] == [e,n,k//32] and k % 32 == 0
    assert 0 < rows <= min(n,64)
    def read(t, cnt):
        a, end = t["data_offsets"]
        assert cnt <= end-a
        return range_get(start+a, start+a+cnt-1)
    return read(v, rows*k), read(sc, rows*k//32)

def probe(layer, rows):
    key = f"model.llm.layers.{layer}.mlp.experts.w13_weight"
    w, scales = read_first_rows(key, rows)
    x2 = y2 = xy = err2 = maxerr = 0.0
    for i, s in enumerate(scales):
        assert s != 255
        vals = [f32(e4m3(b)*2**(s-127)) for b in w[32*i:32*i+32]]
        d = f32(max(map(abs, vals))/127.0)
        inv = f32(1.0/d) if d else 0.0
        dh = f16(d)
        for x in vals:
            qf = f32(x*inv)
            q = math.floor(qf+0.5) if qf >= 0 else math.ceil(qf-0.5)
            y = f32(dh*max(-128,min(127,q)))
            x2 += x*x; y2 += y*y; xy += x*y
            err2 += (x-y)**2; maxerr = max(maxerr,abs(x-y))
    return {"layer":layer,"rows":rows,"weights":len(w),
            "blocks":len(scales),
            "relative_l2":math.sqrt(err2/x2),
            "cosine":xy/math.sqrt(x2*y2),"max_abs":maxerr,
            "weights_sha256":hashlib.sha256(w).hexdigest(),
            "scales_sha256":hashlib.sha256(scales).hexdigest()}

for layer, rows in [(20,64),(22,32)]:
    print(json.dumps(probe(layer,rows),sort_keys=True))
```

严格 parity 应再通过实际 Rust quantize_q8_0_into 的测试 fixture 对拍 byte-level output，尤其是负数 ties、subnormal、FP16 scale underflow、非有限值等边界。上述 FP32 近似模拟不能取代 Rust 实际实现或 CUDA 性能测试。本次 CPU 样本的原始响应未作为完整持久数据集保存；日后以固定 revision 和小范围请求复现即可。

---

## 5. 唯一研究假设与因果设计

### H-QC：输出端权重表示的附加误差可能扩大少遍质量缺口

对同一 A4 权重、同 adapter A、同固定前缀 X、同循环遍数 R，令：

    core_state(R, X, A) = S_R
    logits_Q8(R) = coda_Q8(S_R)
    logits_MX(R) = coda_MXdecoded(S_R)

两条 coda 路线只在物理层 20–23 的 w13/w2 权重表示不同。原生 MX decoded 是 *原始量化权重的参考解码*，而非未量化 BF16 教师。所有其他权重、router、attention、embedding、残差、activation、accumulation、K/V dtype、batch/chunk、seed 和序列保持一致。主实验使用同一算术参考，比较 W_native 与 W_q8 作为输入权重；不能一臂 FP32 累加、一臂 INT8/dp4a，把算术差掺进去。

以平均 NLL 为例，定义：

    gap_Q8 = NLL(R1,Q8) − NLL(R3,Q8)
    gap_MX = NLL(R1,MX) − NLL(R3,MX)
    interaction = gap_Q8 − gap_MX

interaction>0 表示原生 coda 权重参考有助于缩小浅深深度的 NLL 缺口；不是证明真实跨遍推理发生了什么。若两者同样改善而 gap 不变，说明只是共通读出改善，不是少遍特有。若只在 R1 与少数类型有信号，才按任务、置信度和路由进一步分析。若无稳定交互效应，不重开后端。

### 5.1 两层对照，必须分别命名

**A. Shadow coda 读出诊断**

- 在同一真实 teacher-forced 位置 capture 完成的 core 状态、进入 coda 的 bank/current（完整有效状态）、layer 20 边界及该位置对应历史快照。
- 固定本 R 的 core 输出，分别将相同输入送入原始权重与 Q8_0 的 *相同参考算术* coda。先用 layer20–23 的真实算子顺序隔离末端表示，再恢复全部 coda 6 层读出检查。
- 若只替换单个矩阵或只在 one-token 重算而沿用原 coda KV 历史，这是反事实的 shadow 诊断，不是新模型完整推理。必须标注历史来自哪一臂；单位置分支结果不写回主缓存。
- 用两臂完全相同的 Q8_0 权重跑两次作零效应对照。参考实现误差或不同 chunk 的噪声单列；任何核心边界输出变化都使隔离试验 INVALID。

**B. End-to-end format-only replay**

- 对每个 R 和每种格式，从空状态重建完整前缀，coda 自己计算对应的 KV/conv/history，不能让原生 coda 偷用 Q8_0 历史。对固定 token 序列，前缀相同因而 core 在两个格式臂之间应一致（同算术约定）；真实 coda 路由可以因其前层变化而改变，必须记录。
- 对同一真实 harness 自由生成时，各臂独立生成并使用自己的历史。分岔后不可宣称同一 token 的 core 状态仍一样；以配对任务成功和时间为主。
- 如果无法让两种权重的算术一致，例如只支持 Q8_0 fast path 而无等价 MX 参考，先走 shadow/CPU oracle；不要假报 end-to-end 因果证据。

### 5.2 预注册四臂矩阵

Phase QC1 在 A4 无 adapter 上先做；仅在真实 A4 少遍实验工作重启且已有 adapter 已经过对应质量门时，沿用同一矩阵单独重复 W31。两种 adapter 不能混成一个总体统计。

| Arm | Depth R | Coda 20–23 路由专家 | 算术 | 历史策略 |
|---|---:|---|---|---|
| A | 1 | 当前 Q8_0 | 统一参考 | 独立 R1/Q8 |
| B | 1 | 原始 MXFP8 参考解码 | 同 A | 独立 R1/MX |
| C | 3 | 当前 Q8_0 | 同 A | 独立 R3/Q8 |
| D | 3 | 原始 MXFP8 参考解码 | 同 A | 独立 R3/MX |

R2 是可选诊断，只有 R1/R3 存在可解释交互信号时再增加。不要强制加 R4/R5、动态早停、多轮权重或共享 KV 等不属于本问题的变量。不同 R 不共享 KV/conv 状态；这不是 R9 的历史浅/深实验。量化权重变体不同也应拥有不同 cache identity。

---

## 6. 分阶段执行与停止门（只在授权后执行）

门限均是本方案建议预注册值，不是把新阈值写回旧台账。若既有 R8/G2/LPW07 的正式合同更严格，取更严格的值；若数据不足，标 HOLD 而非 PASS。不得根据封存集结果反向选阈值。

### QC0｜零 GPU、真实权重与 oracle（优先）

**目标**：从已经确认的两次小样本扩展为能明确定位边界的可复现 fixture，而非穷举整个模型。

1. 校验 A4 完整 revision、主 shard SHA/大小、量化 config、adapter（若有）、tokenizer 和引擎/台账 HEAD。
2. 选 L20 与 L23 的 w13/w2，expert 0 和另一个预先固定 ID，边界行 0/1、较后行、列块 31/32 与行边界；另获取 L8 NVFP4 作为负对照。每个样本不超过 64 行；预计仅数 MB。
3. Rust 实际 quantize_q8_0_into 与 CPU oracle 对照，覆盖 E8M0 0/127/254/255、E4M3 signed zero/subnormal/NaN、每专家 outer scale、gate/up 分离、不同 row scales、最后 block、half scale 舍入。
4. 记录每个权重块的相对误差、最大绝对误差、scale 统计、不同 row scale、是否溢出/非有限。L8 负对照不改变权重格式。正常值误差要区别于 scale 解码错误。
5. 按现有量化算术基准构造固定激活向量：随机同范数、真实经允许的公共合成任务捕获输入（如果已存在合法的离线记录），计算矩阵输出误差和 cosine，不能用随机激活直接外推真实 logits。

**验收**：header 和样本哈希固定、Rust fixture 与 oracle 解码一致，异常格式 fail closed。如果发现原先未知的格式错误，先单独立正确性任务；若只有小权重差异且当前没有少遍质量探索窗口，记录 QC0、停止。两次已有抽样属于初步 QC0 实测，扩展矩阵未运行。本方案不强制为 QC0 开额外 GPU。

### QC1｜固定状态、离线 coda 参考配对（条件执行）

**开工条件**：R8 / A4 实验已重启，QC0 可复现，具有合法可重放的公共/合成输入且可以获得同 R 的 core/coda 边界（不读取生产私有日志）。先选择 64–128 个独立任务/文档，按数学、代码、结构遵循、中文/英文等域分组；每题固定至少 16 个有效 teacher-forced positions（高/低 margin、R1/R3 分歧、最终答案/思考区分）。避免从全部位置反向挑结果；R1/R3 分歧组只作富集诊断，另外报告随机抽样总体。

- 使用现有 T46 oracle/采集接口：增强 trace manifest 和 coda snapshots，不改变生产 server。
- 报告全词表 NLL（真实下一个 token、固定 token IDs）、原始 weight 的教师概率、同 R 对应 KL、top-1 一致率、logit top1-top2 margin、正确 token rank；不能只用 top-128 KL。T46 top-2048 下界可作粗筛，正式判据全词表。
- 在固定 layer 输入的局部 oracle 指标上分别记录 W13/SiLU/down、mix/head 输出偏移；L20–23 的 route top8 与第 8/9 margin，先固定真实 baseline routing 再视需要允许真实路由（分开 reporting，不混用）。
- 计算按任务/文档配对的置信区间，避免把数千 token 当独立样本；用 1,000+ 次固定种子 cluster bootstrap，报告各域样本数。两种格式之间必须使用同一采样位置、权重/adapter、R 和 chunk 路由配置。
- 自由生成前验证，A/A 参考实际误差低于候选配对差；同 core 边界 bitwise 或预登记的数值容差，超出则 INVALID；shadow 不修改基线状态。

**建议进入 QC2 的最低门槛（设计目标）**：

1. 在开发集里 gap_Q8 明确非零，interaction 的任务级 95% CI 下界 >0，且缩小至少 10% 的正向 gap（或预注册绝对 NLL 改善 >=0.005 nats/position；至少一种门成立，但不得忽略 CI）。
2. 高置信正确 token 的翻转率不恶化；报告低 margin 改善是否由高 margin 损失换来。没有单域明显的质量回退。
3. 同 R3 不得出现实质性的退化（开发集 NLL 相对变差 <1%，置信区间不支持明显扩大）；如果格式显著改善 R3 但不缩小浅深差，记为 general readout effect，不进入少遍优化。
4. 任何证据只能来自实测，不将 0.54% 权重误差当作本门的先验结果。

不满足则 **NO_BENEFIT 或 HOLD**（不足以检出效应）。不改算法，不调阈值直到“成功”。

### QC2｜完整独立历史、自由生成任务门（只有 QC1 达标）

在隔离研究路径下才做真实生成，对照同一 A4/adapter，四臂分别从空会话（R1/R3 × 两种格式）。先 8K/32K，长上下文 128K/200K 仅在短任务有明确收益且预算允许后测。主指标是实际任务结果而不是 teacher-forced KL：

- 复用 A4/LPW 合同中有效 dev 题与可公开复验的代码/数学/结构任务；按题配对，统一输出预算、stop、tool chain、temperature、seed。固定三种随机种子（greedy 单列）。失败、超时、输出截断、复读和实际代码测试失败都记入。
- 在事前冻结的独立 dev 或新盲测中报告 paired difference 和 cluster bootstrap；若决定使用 LPW07 sealed768 作为最终盲测，仅在所有候选、规则、超参及任务门已冻结且用户授权后使用一次，不从封存集选择 checkpoint/阈值。
- 质量建议门：同 R 的原生 coda 参照不劣于现用 Q8_0，任务成功率配对差 95% CI 下界 >= −1.5 pp；R1 相对 R3 的成功率差距确有收窄，预登记至少 2 个百分点绝对改善的目标（小样本只能 HOLD，不能硬判）。同 R3 及所有工具/结构正确性守门不得退化。
- 先比较模型质量（format-only reference），再比较真实运行成本（在未来 SM89 实现条件成熟时）。不要用慢速 CPU shadow 或 BF16 展开当作“更快”的部署数据。

预算建议：QC1 初筛最多一个小研究窗口（例如 1–2 GPU·h，以当时实际容量/吞吐重新估算），QC2 第一个小型配对门最多 4 GPU·h；不足以进行可信统计时停并保留结果，而不是扩展到高成本长测。预算是建议上限，不是开跑授权。生产 Qwen4 不停机；若没有独立 GPU 或离线可用时段，保持延期。

### QC3｜条件性工程路线（非当前任务）

只有 QC2 质量获益明确并且真实使用需要时，才评估是否值得加入新的表示路径。

- 先问“是否值得保存原始 MXFP8 语义”，再问“如何在 SM89 快速执行”。不默认装新库/改驱动/增加永久 BF16 副本。
- 最小实现可为 research-only feature flag（建议命名，例如 ASTRAL_INKLING_CODA_MX_REF=1，现不存在，不是有效命令）。flag 默认 OFF，明确限定 A4、指定物理层及 tensor names；诊断路径优先 FP32/FP16 reference，不在生产 API 暴露。
- 仅在需要性能路线时，提出独立 kernel 合同，区分存储 MXFP8、software scale、FP8/FP16 tensor core 或其它具体 SM89 dispatch。核对 SASS/实际 kernel、scratch 和 GPU copy，不套用 SM120 的 tcgen05/原生 NVFP4。
- 若要追求速度，采用等质量同任务时间而不是 bw 或文件大小。解码实际 tokens/s、接受率、ms/round、prefill、显存峰值以及真实任务 wall-clock 均通过；至少 5% 净端到端收益，95% CI 排除 0，P95 ITL/TTFT <=1.03×，保留已有 DSpark/DFlash2 兼容门，才考虑生产实现。
- 质量收益路线与性能收益路线分开。即使参考权重使任务成功率更高，额外显存/延迟太大，也不应该部署。关闭 flag 必须恢复所有既有行为；原始模型文件和转换结果独立可追溯。

---

## 7. 与作者仓库的交叉验证

作者 [inkling-lab @104c69b1e8877f73d9d9df8646a550f450b6291e](https://github.com/Heman10x-NGU/inkling-lab/tree/104c69b1e8877f73d9d9df8646a550f450b6291e) 是 16 GB MacBook Air M4 的 Metal profiling 与权重研究工具，README 给出 32K 工作缓冲与 swap、CPU 流式读取权重、Metal per-node profiler、删轮对照。许可证为 MIT（仍需核对具体文件与引用作品许可）。

他的删轮实验在 AtomicChat Inkling-2-Mini-AD-IQ2_XXS-Q2.gguf、调优文本下运行，跟 A4 配方、训练和硬件均不一致。[raw loop skip result](https://github.com/Heman10x-NGU/inkling-lab/blob/104c69b1e8877f73d9d9df8646a550f450b6291e/results/loop_skip_tune.txt)：

| 深度 | PPL | 对 R3 的 top-1 | KL |
|---|---:|---:|---:|
| R3 | 2.164 | 100% | 0 |
| R2 | 4.124 | 74.118% | .618 |
| R1 | 4.939 | 69.052% | .785 |

它与 A1 直接截断明显退化的趋势一致，但不支持“所有少遍模型一定失效”或“量化误差是删轮失败的根本原因”。你的 A4 本身可变遍数训练，T18 的 R1/R3 top-1 已达 93.24%，不能以作者 69% 推翻。PPL 也不是实际 Agent 任务完成率。

真正可复用的是 [scripts/official.py](https://github.com/Heman10x-NGU/inkling-lab/blob/104c69b1e8877f73d9d9df8646a550f450b6291e/scripts/official.py) 的 HTTP Range/shape inspection 思路；其 decode_fp4 的抽样用途需要注意每专家 amax/denom：若仅恢复 nibble×block scale 可作单专家方向/余弦探针，但不能直接作为绝对权重值、跨专家尺度、 logits 的金标准。这里应使用你的现有原生 loader 与独立绝对尺度 oracle，不引入该仓库的完整 Metal patch 或生成测试数据。

---

## 8. 实验交付、风险控制与决策表

### 8.1 每次实验必须生成的回执

建议在未来既有 R8 台账下新建隔离研究目录，不立即写入或修改现有仓库。需要用户授权才创建代码分支/commit/PR。实际执行时保留：

- manifest.json：起止时间、source URL/revision/checksum、header length、tensor、scale layout、行/列及专家编号、实际 Range、原始小样本 SHA、引擎和量化函数 commit、环境、数据集/任务版本及 seed。
- fixture.json / numeric_summary.json：块解码 oracle、实际 Rust 输出、CPU L2/cos/maxabs、非有限/舍入边界、原始/重排 shape，统一 units。
- runs.jsonl：每任务每位置 R/prompt/format/adapter/checkpoint/chunk/runtime state identity、shadow 与独立历史标签、NLL/top1/margin/route 变更、异常次数；不记录用户私有 prompt 或输出。
- verdict.md：先给 baseline/臂数/覆盖，再给 gate 判决 PASS/HOLD/NO_BENEFIT/INVALID，标明尚未测的项目，不根据微基准外推生产。
- rollback.md：flag off、卸载研究 checkpoint、恢复原研究 cache namespacing，验证 Qwen4 服务未被触碰；若将来正式部署需独立批准与回滚 gate。

### 8.2 决策表

| 证据 | 决定 | 后续 |
|---|---|---|
| CPU 权重误差小且没有活动中的 A4 少遍质量研究 | HOLD（当前状态） | 保留证据、R8 有窗口才继续 |
| 存储 layout/非有限值错误 | INVALID | 单独正确性核对和修复申请，不能当收益 |
| shadow 误差可测但无 gap interaction | NO_BENEFIT for loop | 不重开量化后端，不反复调参 |
| 同一 checkpoint 中读出 gap 明显收窄且 quality gate 达标 | CONDITIONAL GO | 进入独立历史和自由生成门 |
| 自由生成质量或显存、耗时 gate 不过 | HOLD/NO_BENEFIT | 仅保留研究参考 |
| 真正的收益与完整 SM89 门均成立 | 提交新的实现决策 | 独立 PR、审查、批准、回滚 |

当前唯一已经做的事情：确认读取真实布局，复现两次局部权重转换误差，核实原 loader 和台账。**当前状态仍为 HOLD，不申请 GPU，不修改生产。**

### 8.3 与之前独立探索方案的关系

- Limit Cycle 方案：验证 core 内跨遍方向振荡、coda 读出与实际任务表现。此文只针对 coda 权重精度，不改变已完成的 core 状态，也不引入新的 damping 系数。
- Inkling SelfSpec 方案：目标是减少真实 decode 耗时、保留正确性。本方案的质量精度变量必须单独验证，不在 spec 接受率评估混入新 coda 语义。
- Qwen4 生产：当前模型/量化方案不同。没有证据要求重算 Qwen4 的模型精度、加大行数、重开 16-row C3b 或修改主/子会话调度。

---

## 9. 最终交接给后续 Agent 的任务简报

> 仅当用户重新启动 Inkling R8/少遍质量研究时执行。以 A4 @91a57fe、同一个明确校验的 adapter、相同 R（1/3）及原始 checkpoint 为唯一对象。首先用 HTTP Range 和既有 Rust 量化 oracle 复现 L20/L22 样本，确认 [1,32] scales、MXFP8→Q8_0 附加误差及实际源码。再采用 R1/R3 × 两种 coda 权重表示的四臂，先 shadow 冻结 core 读出，再独立历史 replay。按任务而非 token 聚类统计 NLL、top-1、margin、路由和实际生成成功率，测差距交互项；无稳定信号即停止。没有实验证据、不允许改生产、不重开 T39、不得降低质量/上下文换速度、不用封存题选阈值。真正通过质量门才讨论 SM89 适配和实际性能。

**最终建议**：这篇文章提供了一个有价值的精度归因方法，尤其对“少遍模型差在 core 还是最终读出”提出了一条可验证的分离路径。然而原始 checkpoint 的 coda 转换误差仅在两个小样本测得约 0.54%，未显示模型级损害；现有 loader 已正确处理文中重点格式。把这个项目作为 R8 后续的低成本辅助对照，而不是新 kernel 或更换权重的理由。

---

## 来源与证据索引

1. [原始 X 长文](https://x.com/heman10x/status/2135505253500104974)，文章标题 LLM Quantization (FP8, MXFP8 & NVFP4): 0 to 1 LLM Inference；正文通过 FxTwitter 读取完整 content.blocks。
2. [作者 repo 104c69b](https://github.com/Heman10x-NGU/inkling-lab/tree/104c69b1e8877f73d9d9df8646a550f450b6291e)，[README](https://github.com/Heman10x-NGU/inkling-lab/blob/104c69b1e8877f73d9d9df8646a550f450b6291e/README.md)，[删轮结果](https://github.com/Heman10x-NGU/inkling-lab/blob/104c69b1e8877f73d9d9df8646a550f450b6291e/results/loop_skip_tune.txt)。
3. [Thinking Machines 原始模型卡](https://thinkingmachines.ai/model-card/inkling-2-mini/)，[原版量化 config 固定版本](https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/5703cc202c340ac1bfcaa761345d5fd4cfc1d21c/hf_quant_config.json)，[A4 @91a57fe](https://huggingface.co/thinkingmachines/TML-d24-varloop-research/tree/91a57fe)。
4. [Open Compute Project FP8 规范](https://www.opencompute.org/documents/ocp-8-bit-floating-point-specification-ofp8-revision-1-1-final-pdf)，[OCP MX](https://www.opencompute.org/documents/ocp-microscaling-formats-mx-v1-0-spec-final-pdf)，[NVIDIA NVFP4](https://developer.nvidia.com/blog/introducing-nvfp4-for-efficient-and-accurate-low-precision-inference/)。
5. [用户引擎固定 commit](https://github.com/lkyprogramer/inkling-4090-engine/tree/ef90d89626d868e135f58d31d1f5b62d1d42cdd1)，[loader 原始表示转换](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/loader/src/inkling_checkpoint.rs#L506-L520)，[Q8_0 实际函数](https://github.com/lkyprogramer/inkling-4090-engine/blob/ef90d89626d868e135f58d31d1f5b62d1d42cdd1/crates/quant/src/lib.rs#L1436-L1459)。
6. [模型资产台账](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/01_model.md)，[R8 研究定义](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/06_loop_research.md#L71)，[T18 report](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/tools/t18/results/report.txt)，[T39 台账](https://github.com/lkyprogramer/CodexGame/blob/44ddfe22cfee4e95f9e17901f2263b234d25c0b8/ledger/docs/07_tasks.md#L315)。

