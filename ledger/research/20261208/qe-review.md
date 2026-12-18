# haschka/qe 调研与 IQ3_S 迁移的可借鉴点

v3.0.249 · 2026-12-08。对象：[haschka/qe](https://github.com/haschka/qe/tree/faf141ca00260568ff97cdcb7f6afa19f4f5beae)（MIT，`faf141c`）。用户转来一份 GPT 对 QE 的评价，要求深入评估、及时补充文档。

- **读法**：浅克隆到控制机（不含二进制和 .o），只读，没有构建或运行任何内容。两个子代理分别读了 `src/kern_iq.c` / `src/moe.c`，以及 `ideas.md` / `docs/DESIGN.md` / `docs/ARCH.md`。下文引用的 QE 行号由主代理抽查。`src/ple.c` 和我们的 `session.rs` 由主代理自己读。
- **标注**：[事实] 来自源码或原文；[推断] 是我的推算；[待验证] 需要实测。

## 0. 结论

1. **QE 与我们的处境不同。**
   - 它是 CPU 引擎：Core Ultra 7 265 + 双通道 DDR5-5600。
   - 跑的是 Qwen3.8-Flash-Next 的 Unsloth UD-IQ4_XS：routed gate/up 为 IQ3_S，down 为 IQ4_NL（`src/kern_iq.c:1-12`，`docs/ARCH.md:51-66`）。
   - 模型、资产、硬件都不同，它的质量结论不能迁移到 ISTA GSQ-RCO 资产上 [事实]。
2. **对 IQ3_S 迁移的直接价值有限，GPT 给的 9.2 / 10 偏高。我评约 5 / 10。**
   - QE 只实现了 IQ3_S。我们 6 种格式里另外 5 种（29 / 120 个张量）在 QE 里只有类型尺寸表（`src/kern_iq.c:2338-2351`，`src/gguf.c:107-111`）[事实]。
   - QE 的多 token 共享解码与单 token 结果不逐位一致，靠 1e-3 相对容差兜底（`include/qe.h:338-344`）[事实]。它默认开启的 int8 激活路径，作者记录的代价是下一 token loss 平均 +1.10 nats、最差 +4.69，每 5 次贪心选择变 1 次（`src/moe.c:158-184`）[事实]。两者都不符合我们 spec 与 plain 逐 token 相同、C1 要过质量门的合同。
   - 可借的是 IQ3_S 的位语义、码本放 shared memory、无分支符号展开，以及"每个 tile 只解码一次、供多个 token 用"的结构。累加链必须保持与 T=1 相同。
3. **最有价值的一条是"字节比不等于时间比"**（`ideas.md:51-57, 234-239, 818-833`）[事实]。
   - QE 实测的 CPU 速率：Q8_0 78.1 GB/s，IQ4_NL 70.0 GB/s，IQ3_S 51.1 GB/s。
   - T ≥ 16 时，IQ3_S 只有 Q8_0 的 0.88–0.96 倍。512 宽的 prefill 卡在解码，不卡带宽。
   - 这印证了 [quant-migration-review.md](quant-migration-review.md) §6 的判断：H-S 的 prefill MoE 初版可能比 NVFP4 慢。所以 H2 写 4 条路径之前，先做 6 种格式 × 路径的 GPU 微基准（见 §3 的 QE-02）。
4. **GPT 关于我们 PLE 上传的判断属实，而且这是一个与量化无关、可以立即做的 C0 改造** [事实 + 推断]。
   - QE 的 PLE 只占 decode 的 0.007%（`docs/DESIGN.md:47, 63-65`）。
   - 我们的 `Session::upload`（`3d74c59` 的 `session.rs:1917-1949`）对每个 token 做 1 次嵌入 pread，再为 16 个 PLE 行各做一次 `format!`、一次 HashMap 查找和一次 pread（`safetensors.rs:108` 的 `read_exact_at`）。
   - `launch` 结尾无条件 `stream.synchronize()`（`session.rs:2091`），`prefill_chunks` 逐块串行（`session.rs:2121-2132`），所以 prefill 的主机侧准备完全没有与 GPU 重叠。
   - M4-C D0 的 65,536 / tmax 1024：墙钟 16.57 s，kernel 合计 15.13 s，差 1.44 s（8.7%）。这 1.44 s 里 upload 占多少需要实测 [待验证]。
   - 按每个 pread 0.5–1 µs 推算，204,800 的 prefill 约有 350 万次 pread，即 1.7–3.5 s [推断]。
   - 登记为 M4-E，见 §4。
5. **MoE 调度：GPT 的结论不成立，只有思路可参考。**
   - QE 的 `down_det` 解决的是 CPU 每线程部分和占用的 4.8 GB 内存（`ideas.md:3384-3399`）[事实]。
   - 我们的 GPU 路径是每个 slot 单独输出，再由 `moe_combine` 按 route 顺序合并（`session.rs:2411`），本来就是确定性的，没有 GB 级工作区 [事实]。
   - GPT 说"不同专家层用不同 IQ 格式会造成 CTA 负载不均"不成立：一次 launch 只处理一层，同层 gate / up 同格式 [事实，GGUF 头]。

## 1. GPT 说法逐条核实

| GPT 说法 | 判定 | 证据 |
|---|---|---|
| kern_iq.c 2617 行，含标量参考、码本与符号展开、子块 scale、单 token 浮点 / 整数路径、多 token 共享解码、多行共享激活、按 bucket 宽度的专用核 | 属实，但有限定 | 2616 行。多种宽度形态默认关闭，例如 park 单测快 1.16–1.32 倍、进引擎后专家阶段慢 16%（`kern_iq.c:1957`）。共享解码不逐位一致。只有 IQ3_S |
| "已对你即将引入的格式做过深入探索"，价值 9.2，P0 | 部分属实，价值高估 | 只覆盖 6 种格式中的 1 种，只有 AVX2 CPU 实现。QE 自己的 kernel 测试只比对自己的标量实现（`bench/bench_kern.c:1-23`），没有在真实 GGUF 块上逐块对比 ggml |
| ple.c 五项优化：Huge Pages、Row ID 排序、去重、issue / collect、两路组相联编码行缓存 | 代码属实，效果说法不实 | 五项都在（`src/ple.c:13-22`）。但 huge pages 是整个 arena 的 THP，不是 PLE 专属。gather 冷 5.1 µs、热 2.2 µs，占一步的 0.007%；row cache 被作者定为 P3 整洁项（`ideas.md:470-476`）。自然文本上去重从未命中，cache 首遍命中 36.8% |
| 我们 `session.rs` 的 `upload()` 仍是逐行读取、临时缓冲、动态字符串、准备完再上传 | 属实 | 见 §0 第 4 条 |
| moe.c 动态领取 + 固定 bucket 顺序累加，省约 4.8 GB | 属实 | 语境是 CPU 每线程 T × K 部分和，每层 100 MB × 48 层。QE 的 decode 按 route 顺序、prefill 按专家 id 顺序，两者不逐位相同，作者明确只用 nats 定价（`src/moe.c:1309-1318`） |
| 访存账与容量账分开（每 token 读 5568 MiB） | 属实 | `docs/DESIGN.md:215-238`，只算权重，没算 KV |
| ideas.md 七项失败 / 成功实验 | 全部属实 | 子代理逐条给出原文位置；SIMD exp2 单算子快 7.1–7.4 倍、端到端 1.000 倍且代价 0.67 nats，见 `ideas.md:656-671` |

## 2. 对 H 路线实现的具体输入

- **CPU oracle（H1）**：以 ggml 的 `dequantize_row_*` 为底本（MIT；QE 的 `ref/ggml-quants.c` 收有 6 种格式的全部函数，可作阅读副本），不以 QE 为底本。
  - fixture 用 4090 上 gguf-py 对真实 ISTA 张量解出的块，要求逐块相同。
  - 码本按 ggml 头生成，并记录 sha256。QE 用 `tools/gen_tables.py` 做同样的事。
- **IQ3_S 位语义** [事实，与 ggml `dequantize_row_iq3_s` 一致]：
  - 块 110 B：`d`（f16）、`qs[64]`、`qh[8]`、`signs[32]`、`scales[4]`。
  - 码本 512 个 u32，每个装 4 个取自 {1, 3, …, 15} 的值。索引为 `qs | ((qh >> k) & 1) << 8`。
  - 子块 scale 为 `d · (1 + 2 · nib)`。
- **GPU 实现约束**：
  - 码本只有 2 KiB，放 `__shared__`。QE 的 iGPU 探针表明，查表在 lane 间串行会让性能只剩峰值的 4%（`ideas.md:3264-3271`），所以要防 bank conflict。
  - 符号展开用 `(g ^ m) - m`，不用分支。
- **P1 的数值合同** [推断]：
  - 码值（IQ3_S 为 ±1..15，IQ2 为 8 / 25 / 43，IQ1_M 为 ±1 ± 1/8）在 f16 中都是精确的。
  - 但 `d · (1 + 2 · nib) · 码值` 最多需要约 20 位有效位，f16 放不下。因此不能像 NVFP4 那样把 scale 预乘进 f16 权重（`gemv.cu` 约 1222 行）。
  - 应当用原始码值 tile 做 f16 mma，每个子块（32 个 k）单独用 f32 累加，再乘子块 scale 折叠进总和。这样唯一的舍入只剩激活 f32 → f16，与现在 NVFP4 P1 相同。
- **多 token 共享解码**：沿用 `nvfp4_slots4` 的结构，每个 slot 的累加链与 T=1 相同，保证 spec 与 plain 逐 token相同。不用 QE 那种把 scale 移到权重上、并改变累加链数量的做法。

## 3. GPT 建议的 QE-01 – QE-08：处置

| 编号 | 内容 | 处置 | 理由 |
|---|---|---|---|
| QE-01 | IQ3_S CPU oracle | **采纳，并入 H1**，扩展到 6 种格式 | 以 ggml 为底本，用真实块做 fixture |
| QE-02 | IQ3_S 多行共享解码 | **采纳**，作为 H2 的设计约束；H2 之前加一个微基准步骤（H1b） | 先量 6 种格式 × T = 1 / 8 / 64 的速率与 NVFP4 之比，再定 prefill 是否需要专门 kernel |
| QE-03 | PLE gather 主机微基准 | **采纳并提前**，改为 M4-E 的第 0 步：在引擎里给 upload 计时，不写独立微基准 | 与量化无关，C0 |
| QE-04 | PLE 编码行缓存 | **暂缓** | 作者自己定为 P3；我们的问题是系统调用次数和串行，不是 DRAM 延迟 |
| QE-05 | IQ MoE 按代价分配的工作表 | **暂缓**，条件：H1b 显示同一 launch 内各 item 代价差异大 | 一次 launch 内格式不混合；我们已有 64 token 一项的工作表（`moe_mma_items`） |
| QE-06 | 访存账扩展 | **部分采纳**：H3 的速度报告加一张"每 token 字节 × 每种格式实测速率"表 | 显存账本（`memory.rs`）和 nsys kernel 汇总已经有了 |
| QE-07 | 量化后重测 DFlash2 的 k | **采纳**，放在 H4 | QE 主步提速后关掉了投机（`ideas.md:3016-3026`）；专家变便宜后最优 k 会移动 |
| QE-08 | IQ 权重 + INT8 激活 | **暂缓**（P2），需单独的 C1 合同 | QE 整行单 scale 的 int8 激活实测 +1.10 nats，风险已有记录 |

GPT 提议的"两轮尝试端到端收益不足 3% 即结案"，采纳为 QE 派生项的结案规则。它不替代各里程碑已冻结的门。

## 4. M4-E：主机侧输入与 GPU 重叠（新登记，C0）

- **第 0 步（计量）**：给 `upload` 加计时（嵌入行、PLE 行、H2D 各自的时间），跑 65,536 / 204,800 tmax 1024 的 prefill。同时用 nsys 时间线核对 launch 之间的空隙。
- **第 1 步**：
  - 载入时把 PLE 每个分片解析成（文件，基址偏移），去掉每行的 `format!` 与 HashMap 查找。
  - 嵌入行与 PLE 行写进复用的 pinned 暂存区。
- **第 2 步**：prefill 时整个 prompt 已知，在 GPU 跑第 i 块时，主机线程准备第 i + 1 块的行（相当于 QE 的 issue / collect）。上一块的 `synchronize` 之后只做 H2D。`ple_history` 的推进顺序不变。
- **门**：
  - C0：a1 / a2 / a3 / l、204,800 带草稿的输出与轮数，以及 E1 / 长文档 NLL 都逐位相同。
  - 两轮尝试后 prefill 墙钟改善不到 3% 即结案。
- **不做**：huge pages、row cache（QE 的 PLE 数据表明它们只是延迟层面的优化）。

## 5. 未覆盖与风险

- 只读了与 IQ3_S、MoE、PLE、访存账、质量方法相关的部分；QE 的 vision、HTTP、TUI 部分没看。
- QE 的速率数字全部来自 CPU，GPU 上的比例必须在 4090 上重新测，不能迁移。
- "2 MiB 页下每 token 1.00 个页表项"（`docs/ARCH.md:390-391`）与 16 个 head 区间相隔 GB 级的事实不自洽，未深究，对我们无影响。
