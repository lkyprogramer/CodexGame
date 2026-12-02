# 04 · Astral fork 与 sm_89 移植

上游：`syntheticminds-lab/Astral-Inference-Server` @`49a0a2bee3270ad7518cebe7a059496b250180d1`（S10）。fork 是独立公开仓库 `lkyprogramer/inkling-4090-engine` 的 `main`（S30；早期的分支名 `inkling-4090` 已不用）。§2 的文件和行号指上游这个 commit；v3.0.14 新增的几行指 fork 当前代码。

## 1. 代码地图（只列本项目会碰到的部分）

| crate | 关键文件 | 作用 |
|---|---|---|
| `core` | `src/arch.rs` | 架构档案表，只用于报告和测试 |
| `gpu` | `src/lib.rs`、`sys.rs` | 运行时 dlopen `libcuda.so.1`，不链接 CUDA 运行库；PDL 开关；动态共享内存属性 |
| `kernels-src` | `build.rs`、`cu/*.cu` | 逐个 `.cu` 编成 fatbin，对每个 `ASTRAL_CUDA_ARCHS` 目标使用 `-gencode arch=compute_X,code=sm_X`；可用 `NVCC`、`ASTRAL_NVCC_DEFINES` |
| `kernels` | `src/ops.rs`（GEMV/GEMM）、`src/inkling.rs`（注意力、mix、路由、conv、controller）、`src/dspark.rs`、`src/reference.rs` | 启动器与 CPU 参考实现 |
| `loader` | `src/lib.rs`（GGUF）、`src/inkling_checkpoint.rs`（原生 safetensors 转 GGUF 布局） | 模型加载 |
| `quant` | `src/lib.rs` | GGML 类型表与 NVFP4 重排；kernel 的“真值” |
| `model` | `src/inkling.rs`（`Config`、`Weights`、`Session`、`forward`、`layer`）、`src/dspark.rs` | 前向与投机解码；**循环研究主要改这里** |
| `testing` | `selftest.rs`、`golden.rs`、`kbench.rs` | 验证与基准 |
| `cli` | `src/main.rs` | `hw`、`selftest`、`gguf-info`、`verify-embd`、`verify-model`、`score`、`generate`、`spec-generate`、`cmp-prefill`、`serve`、`kbench`、`version` |

工具链要求：`rust-toolchain.toml` 固定 1.100.0；安装文档要求 nvcc ≥ 12.8；运行时只依赖驱动。

## 2. sm_89 现状（静态阅读结论）

| 位置 | 事实 | 对 4090 的影响 |
|---|---|---|
| `crates/core/src/arch.rs:78` | `from_compute_capability` 不含 (8,9)；第 249–250 行的测试断言 (8,9) 返回 None | `astral hw` 会报 profile 为 null；**不阻塞运行** |
| `crates/hw/src/lib.rs:116` | profile 只用于填充报告字段 | 同上 |
| `crates/kernels/src/lib.rs:38-44` | fatbin 中没有当前 GPU 可用的 SASS 时，加载报 209，并提示重新设置 `ASTRAL_CUDA_ARCHS` | 构建 `89`（sm_80 的 SASS 也能在 8.9 上运行，可用于二分定位） |
| `crates/gpu/src/lib.rs:204` | PDL 只在 cc ≥ 9 启用 | 4090 上没有 PDL；依靠 CUDA graph 摊薄 launch 开销 |
| `crates/kernels/src/ops.rs:902` | wgmma 只在 cc = 9 且构建含 90a 时启用 | 4090 上 Inkling 的预填走 `Gemv::launch_mma`（`mma3` 系列，`mma.sync`）；`launch_mma5` 的 fragment 路径没有接入 Inkling 模型（2026-11-26 按评审核实源码后更正，原文误写为 `mma5`） |
| `crates/kernels/src/ops.rs:1131` | `launch_q` 的共享内存超过 48 KB 就报错 | sm_89 的静态共享内存上限同样是 48 KB，无变化 |
| `crates/kernels-src/cu/inkling.cu` | `#define MAX_CTX 8192`；`logit[MAX_CTX]`（32 KB 静态共享内存）只在 simple / reference 路径 `attn_decode` 里（`head_dim ≠ 128`、`n_rel > 32` 或设了 `ASTRAL_ATTN_SIMPLE` 时才走）。**Inkling 默认形状走 `attn_decode_split`**：split-K 分块 online softmax + merge（decode 每 split 一个 chunk；verify 小批限 split 数、每个 split 循环多个 chunk；大 prefill 走 `attn_prefill`）。另有多处 `min(capacity, MAX_CTX)` 钳位（第 365、952、1041、1125、1150、1445 行附近） | 8192 上限真实存在，但分散在四处：Rust 启动参数检查、CUDA 内的多处钳位、simple 路径的静态共享内存、Session 的缓存分配与位置管理。只删 Rust 检查会留下 CUDA 截断；只加大 `MAX_CTX` 会撑大 simple 路径的共享内存（v3.0.7 按评审核实后更正：原文把 simple 路径当成了解码主路径） |
| `crates/kernels/src/inkling.rs:408,912,1221` | 注意力启动器检查 capacity ≤ MAX_CTX、head_dim 128、`n_rel` 上限 | 同上 |
| `crates/model/src/inkling.rs` `Session::new`（第 519 行检查 capacity ≤ `MAX_CTX`） | 48 个 slot 的 K/V 都按完整 capacity 分配（f16） | 见 [01](01_model.md) §3 |
| `crates/model/src/inkling.rs` `layer` | `attn_prep` 先把本批 `ntok` 个 token 的 K/V 全部写进缓存，再调用注意力；V 的写入路径是 short conv → 不带可学习 gain 的 per-head RMSNorm → F16 | 做 SWA 环形缓冲时，同批早期 query 需要的行可能被同批后写的行覆盖（WP-D） |
| `crates/loader/src/inkling_checkpoint.rs:282,473` | MXFP8 转 Q8_0；要求 `model_type == inkling2_loop` | varloop 原生 checkpoint 预计可直接加载（P5 前验证） |
| kernel 类型 | GEMV/GEMM 入口只有 f32 / bf16 / q8_0 / nvfp4（另有 Qwen 用的 mxfp4） | 只能用 A1 这类 NVFP4 + Q8_0 文件 |
| fork `crates/model/src/inkling.rs` `forward`（v3.0.14 核实，方案 10 §4.1） | slot 编号：prelude、core 第 1 遍、coda 的 slot 等于物理层（0–5、6–17、18–23）；core 第 2、3 遍是 24–35、36–47。visit 是执行顺序，coda 是 visit 42–47 却用 slot 18–23。DSpark 的 taps `[5,23,41,48]` 按 visit 计数，在进入该 visit 前取，48 是最终 norm 之后 | slot、物理层、visit 三者不能混用；改遍数后 taps 的数字不能照搬（T23） |
| fork `crates/kernels/src/ops.rs` `QAct::with_f16` / `Gemv::quantize` / `launch_mma`（v3.0.14 核实） | FP16 平面分配时清零；`quantize` 只写 q / d；`launch_mma` 在 n、k 为 64 的倍数且未设 `ASTRAL_MMA_INT8` 时读 FP16 平面。生产路径的 `rms_q8`、`gate_q8`、`situ_q8` 会写 FP16 平面 | “内存已分配”不等于“数据有效”：只经过 `quantize` 的激活喂给 MMA3 会算出零（T22） |
| fork `crates/model/src/dspark.rs` `Spec::new` | 草稿 K/V 为 FP32，3 层（layer 0、2 为 local，窗口 1024；layer 1 为 global），每层按 capacity + block + 8 行全长分配：约 24 KiB / token | 128K 时约 3.0 GiB，是开 DSpark 跑 128K 能否放下的关键项（[01](01_model.md) §3，T17 / T21） |

推断：4090 上首次构建、selftest 和 `verify-model` 很可能不需要改代码就能通过；需要改的是性能和上下文长度。这是推断，由 T07/T09 验证。

## 3. 工作包

| WP | 内容 | 对应任务 | 完成判据 |
|---|---|---|---|
| A 上卡 | 构建 `ASTRAL_CUDA_ARCHS=89`；新增 `ArchProfile::Sm89`（family F80，`sm_target` "89"，`cp_async`、int8 TC、FP8 TC 为 true，fp4 为 None），更新第 249 行的测试 | T05、T07、T11 | selftest 全部 PASS；`astral hw` 输出 `sm89` |
| B 观测 | 新增 `ASTRAL_TRACE=<path>`。按 [06](06_loop_research.md) §3 的探针表，只在选定 token 与块边界记录 block / 块 mix / 跨遍消息 / controller / 路由 / 注意力质量 / 读出；坐标用 `(token_position, physical_layer, pass, logical_visit, stage)`；按位置批量取回，不在每个算子后同步，不删 d17a519 的同步 | T15 | 三项对照：探针关闭时与基线逐位一致；开 / 关的数值差异可解释；graph / eager 差异单独报告。性能数据只取关闭探针的正式模式 |
| C 调优 | 先做分阶段基线和热点表（T16 第一步），再按下面 K1–K7 的顺序每次只挑一个候选；工具用 CUDA event、`kbench`、nsys。性能计数器没有权限就记 N/A，**不为 profile 改驱动配置** | T16、T21 | G3；G2 不回退 |
| D 长上下文 | 四段，顺序不能换：① SWA 环形缓冲，在 8K 内验证绝对位置、窗口包含关系与回滚（只存写指针不足以恢复被覆盖的旧值，要按最大未提交长度留余量或保存撤销数据）；同批写入的覆盖问题见下；② 扩展**已有**的 split attention，把有效长度、物理 capacity、绝对 token 位置分开，逐处检查 `MAX_CTX` 钳位、索引类型、scratch 大小和 graph 捕获；③ 长 prefill 分块与参考对照（relative bias、全局位置缩放、sink、门控、短卷积）；④ 16K → 32K → 64K → 128K，每级记峰值显存与时间 | T17 | G4；§5 的边界用例全部通过 |
| E 循环控制 | 遍数可配置（`--passes`，或解析 varloop 配置）；跨遍 KV 策略开关（[06](06_loop_research.md) R4 的三臂签名）；早停钩子。R 变化时 visit 数、KV、conv、块消息、coda 都要随之重建，不跨深度复用缓存 | T18 | A1 默认 3 遍时与改前逐位一致；A4 有自己的三遍基线；A4 在 1–5 遍下可运行 |
| F 草稿器 | 4090 上的 DSpark（现有实现）；DFlash2 移植（5 层 qwen3 类结构，可复用 `qwen.rs` 的 kernel；v3.0.21 拆为 [07](07_tasks.md) T43，taps 与 DSpark 相同，verify 路径不变） | T13、T14、R7 | 投机解码与普通贪心等价（[05](05_validation.md) §3） |
| G 执行映射与消息预计算（v3.0.14，方案 10 §4–§5） | 私有 `inkling_plan.rs` 固定 visit / slot / tap 映射与 graph 身份；第二、三遍入口一次算完该遍 48 个消息（M1 共享源逆 RMS → M2 批量读取 → M3 controller 消息半支），各级独立开关 | T23、T24 | 关闭时逐位一致；中间张量逐项对齐；G2 不回退；端到端有收益 |

### 3.1 调优候选（T16 / T21，评审 §10.3）

| 顺序 | 候选 | 第一个实验 | 继续的条件 |
|---|---|---|---|
| K1 | NVFP4 GEMV 的软件解码与访存 | 真实热点形状上小范围扫描每块行数 / 展开参数 | 原算子通过且端到端有收益 |
| K2 | Q8_0 小形状路径 | T = 1 与 T = 2–8 分别比较 MMA 和 dp4a | 不靠改 dtype 换取隐藏的误差。T = 2–8（verify 与草稿）已采用（T16 第 2 轮，fork `aa837c7`）：sm_89 走 dp4a，DSpark 173.9 → 206.3 tok/s，G2 通过。T = 1（decode）在第 1 轮改成 dp4a（+9.4%），但 T20 B 组 decode 的 num-3 FAIL，已撤回，可用 `ASTRAL_DECODE_DP4A=1` 选用；要重新采用，需先让 decode 与 prefill 的差异回到限值内 |
| K3 | controller / mix / conv 融合 | 只融合时间线上仍独立且可以安全合并的操作（llama.cpp #33060 的五条融合链可作代码参考） | 状态更新顺序与数值门不回退；DCA 方案（外部方案，v3.0.32 核实，[核实报告](../research/20261129/review.md) §4）：首遍固定来源的 depth 分数复用按 T42 数据上界为 decode 1.8%、verify 约 1.5%、2K prefill 约 1.9%，不过 +3% 门，记 NO_BENEFIT |
| K4 | 注意力 split 数 | 按有效长度与 capacity 测空 CTA、split / merge 成本 | 多个长度都没有明显退化 |
| K5 | verify 的数值一致性 | 相同 token 在不同小批形状下的结果 | 能解释并控制接受率变化 |
| K6 | 把 fragment / `mma5` 路径接到 Inkling | 一个真实 MoE 形状，显式计入新布局的权重表示、工作区和数值差异 | 值得扩到整个模型；这是新的布局与 kernel 实验，不是现成开关 |
| K7 | Q8_0 重编码为 FP8 | v3.0.21 改判：不做。e4m3 比 Q8_0 粗（相邻值相对间距 6.7%–12.5%），每权重只省约 6% 字节，decode 受带宽限制，上限约 2.3%；算力受限的 prefill 改走 K13 的 INT8 路线（Q8_0 的 int8 码本身无损） | — |
| K8 | 按真实消费者裁剪激活平面（方案 10 §7.1） | 固定的消费者表：每个激活在当前 kernel 选择下要 Q8、FP16 还是两者；只省去没人读的写入 | 先完成 T22；“请求 FP16 却未写入”在调试模式下报错 |
| K9 | 短 verify 的 MoE 尾部融合（方案 10 §12.3，参考 mlx-serve #1331 的 few_tail，S35） | nv ≤ 8 时把 `moe_combine_t` → `conv_res_par` 合成按 hidden 列的一个 kernel：只读旧 conv、输出每行 hist，接受后仍由 `conv_commit` 提交 | cur、hist 与接受 0 / 部分 / 全部后的下一 token 都对齐 |
| K10 | 短 prefill 的 expert 行数特化 tile（方案 10 §7.2） | 记录每个 expert 的真实行数，按 8 / 16 / 32 / 64 行特化 NVFP4 gate_up / down | 计入分桶、padding、额外 launch 与确定性合并；同一 token / expert 映射核对输出；v3.0.32（GN 方案 DM-02）：先统计真实 count 分布；`gemm_mma3` 的 B 搬运固定搬 64 行，只搬 ceil(count/8) 个 tile 是本项的最小情形，并入 K13 |
| K11 | split 工作区清零（方案 10 §7.3） | 证明每个被求和读取的元素都被唯一写入（含空 expert、尾行、split 数变化）后删 memset | 证明不了就保留清零；不回到浮点 atomicAdd |
| K12 | Q8_0 小 T 统一 kernel（v3.0.21，S43 的 ck_lane / qmmf 契约） | 权重离线重排成 fragment-major，T = 1–8 共用一个 `mma.sync m16n8k32 s8` kernel，每个 lane 一次读 16 B，K 序与 split 只由 (N, K) 决定 | 推断：注意力输入投影现在约 540 GB/s，decode 可快 10%–13%；同时让 Q8_0 部分 decode ≡ verify（T45），K2 不必再在 MMA 与 dp4a 之间取舍。与旧 kernel 同 K 序时逐位一致；T20 三组、num-3、DSpark 接受率。**v3.0.27 实测**：按原设计 NO_BENEFIT（见 [07](07_tasks.md) 的 K12 记录）；decode 与 verify 统一 kernel 的目标由 T45 实现 |
| K13 | prefill 的 INT8 激活 GEMM 与注意力流水（v3.0.21） | 第 0 步（T42 发现）：prefill 中 controller 投影按行走 `astral_gemv_f32`（2K 时占 6.3%），改成 GEMM。v3.0.28 已写代码：`ASTRAL_GEMM_F32=1` 时，非小批的 F32 单矩阵投影走确定性 `sgemm_tn` mode 0；默认关闭，待 G2 与 2K prefill 测时。然后用 ncu 看已有的 int8 路径 `astral_gemm_nvfp4_mma2`（因精度改走 f16 `mma3`）是否卡在 int → float 转换（可改用 0x4B400000 magic number）；prompt 注意力目前 cp.async 提交后立即等待，改多级流水（无损） | 推断：2K prefill 中两个 GEMM 占 62.7%、只到 f16 峰值的 40%，到 2 倍时 prefill 约 +45%。GEMM 激活改 int8 是有损的（与 decode 同一种量化），需 T19 / T20 重判。DM-02（v3.0.32）：`gemm_mma3` 的激活搬运改按 `ceil(count/8)` 个 tile（`MMA_TOK*8` → `ntiles*64`），顺带检查 `mma2`；逐位一致，尾块之外不变。**v3.0.33：DM-02 合入**，prefill 2048 / 512 / 100 token −12% / −24% / −28%，TTFT p50 90.7 → 68.6 ms。**v3.0.34：第 0 步合入**（≥ 1024 token，2K −3%、32K −4.3%），G2 与 num-4L E 集 PASS；INT8 GEMM 与注意力流水未做 |
| K14 | MoE 链融合（v3.0.21，MTB-03 加 Basalt 的 ticket 收尾） | gate / up 行交错重排后在 GU epilogue 里算 SiTU 与 Q8；Down 最后完成的 block 顺带做 combine + conv + residual，verify 时吞掉 K9 | T = 1 时每个 MoE visit 4 个 kernel，中间张量只有几十 KiB，只省 kernel 边界：单做 SiTU 约 1.5%–2.5%，两处合计推断 3%–5%。行置换不改累加顺序，可逐位一致；先单项，过 3% 线再加 ticket。**v3.0.35：NO_BENEFIT**，单项上限 1.4%，合计上限约 4.1%（零成本假设） |
| K15 | split 注意力的 combine 融合与长度决定的 split 映射（v3.0.21，S43 的 ZCAP、S45 的 Basalt） | 最后到达的 split 做合并（自复位计数器）；chunk 到 partial 的映射只由长度决定，不依赖 gridDim | 短上下文约 1%–2%；同时去掉 `astral_ink_attn_split` 的 partial 对 gridDim.y 的依赖（T45）。单行与 verify 行逐位比对、多次 replay。**v3.0.33：NO_BENEFIT**，merge 只占 decode 1.0%–1.6% |
| K16 | token embedding 放主机 pinned 内存（v3.0.21，S45 的 Basalt） | 卡上 zero-copy gather，每 token 经 PCIe 读约 2.4 KB | 腾出约 0.49 GB，推断多约 15K 位置（FP8 KV 下约 30K）；记容量与 decode 时间 A/B |
| K17 | 有界常驻 MoE 片段（v3.0.21，MTB-05 / 06；Mirage 的 Kahn 死锁检查与带 epoch 的计数器、Basalt 的有界等待） | 暂缓：K14 之后仍有边界收益才开；先做 cooperative 启动能否被 graph 捕获的验证 | 上限原为 T42 总间隙 (8.08 − 7.17) ms / 799 kernel ≈ 1.14 µs 每 kernel 推出的 11%–14%，**v3.0.43 作废**：用 T42 原 trace 复核，(8.08 − 7.17) ms 中 867 µs 是跨回放的步间等待，kernel 边界（回放内）只有 38.6 µs / 步；待 T53 ⑤ 的空 kernel 固定成本重估。现实 3%–6% 同样未证；按 MTB 方案 §7.4 的 A / B / C0 / C1 对照分离收益来源 |
| K18 | GQA × verify 多行共用一次 KV 读取的 tensor-core 注意力（v3.0.28，Gemini 补充 §8、SRFT 的 GQA 复用，S47、S48） | 第 0 步（v3.0.28 已做）：两个只测时的 KV8 变体，结论是瓶颈在在途加载数——GK 翻倍让每个全局 visit 快 24%（128K 530 → 404 µs，200K 829 → 631 µs），去掉反量化只快 4%。第 1 步（v3.0.29，fork `b0f65b0`）：KV8 改为 GK8，128K / 200K plain decode +10% / +13%（GK16 更慢）。第 2 步（v3.0.30，fork `b43c180`）：verify 每块 4 行，每个 key 只读一次，逐位不变；200K DFlash2 +36%（v3.0.31 更正，原写 +67%）。第 3 步：转置 butterfly 归约，不合入（一轮只快 2%–4%）。之后再考虑：每个 CTA 负责 1 个 KV head × 3 个 query head × q_len（1–8）行，M = 3–24，QKᵀ 与 PV 走 mma；KV8 每字节只解码一次（`cvt.rn.f16x2.e4m3x2`）；sink 只在 merge 计一次，RPE 用绝对距离；K15 的“最后到达的 split 合并”一并做 | T44 的 nsys：128K 一行 decode 的全局 visit，f16 576 µs（约 0.93 TB/s，已接近带宽），KV8 530 µs（约 0.52 TB/s，未到带宽）；200K KV8 828 µs，占每步 49%。推断：KV8 降到带宽下限约 0.29 / 0.47 ms，decode 上限 128K +18%、200K +25%；f16 单行收益有限，多行 verify 另测。四臂（f16 / KV8 × 现路径 / 融合）分开收益来源；单行与 verify 行逐位一致（T45 契约）；pilot 门：64K / 128K 注意力时间 −10% 且完整请求收益超出噪声。**v3.0.33：第 4 步完成，K18 收尾**，64K FP8 8 行：base 897、只算 627、只加载 239 µs，计算是主体，cp.async 流水不做；tensor-core 版列为后续候选。**v3.0.53 决定：DEFERRED**，先做 K20（SIMT 共享 KV）；T53 的 64K plain 步中全局 visit 读约占 25.6%（8 次 ≈ 290 µs，attn_split 共 48 次），32K verify 轮（DFlash2）全局 splitm4 约 15.7%，K20 达不到收益再回到张量核版 **v3.0.81**：同模型 kern-inkling 的 #9（transposed-MMA split-KV verify）与 #15（两段 bulk+tail、按 wave 定 split 数），以及 KV4 的位放置、写时重排与 FP8 `mma.sync m16n8k32`，并入张量核版的参照设计；这些在 SM89 可用，TMA / wgmma / PDL 部分不可用。重开条件加一条：K22-A 把长预填降下来，或 KVX-01 / 长输出任务让长上下文 decode 的份额足够大（K20 的整请求收益被预填淹没），仍 DEFERRED（[核实](../research/20261202/review.md) §3.3）。 |
| K19 | 专家权重读取走 L1 no-allocate（GN 方案 DM-01，S50，v3.0.32） | `gemm_items`（decode 与 verify）的权重 `qs` 加载由 `__ldg` 改为 `ld.global.nc.L1::no_allocate`，与旧 `gemv_fp4_smem` 写法一致；激活与 aux 不动。先用 `t42_prof.sh` 在 `6ae0d2b` 上重测 `gemm_nvfp4_items` 的占比（T42 时为 verify 的 37.2%，旧代码） | 逐位一致（t45-diff、T20 B 组、SHA）；同一 kernel 的单次耗时与端到端 tok/s 各 3 次交替；无收益即撤，不做 SASS 级调优。**v3.0.33：合入**（fork `3e37ec2`），plain +0.6%、DSpark +1.7% |
| K20 | 三 Q 头共享一次 KV 加载的 SIMT 注意力（v3.0.40，K18 行“一个 CTA 管 1 个 KV head × 3 个 query head”的 N0 部分，从未实现；来源见 [核实报告](../research/20261130/review.md) §7、S57） | 一个 CTA 管 1 个 KV head × 3 个 Q head（verify 再乘行数），K / V 每次只加载、解码一遍；每个（行，头）的算术与顺序不变，fma 写成显式形式。先写 plain KV8 版：编译看寄存器与 spill（R4 已 168、R8 218，GK16 更慢） | 上限 plain KV8 128K / 200K 每步 0.84 / 1.31 ms（推断，K18 第 1 步的旧测量）；逐位一致（t45-diff、T20 B 组），全局 visit ≤ −10% 且整请求超噪声，否则 NO_BENEFIT；**T53（v3.0.53）：64K F16 plain 步中全局读 2.33 ms / 步（25.6%），32K verify 轮全局 splitm4 ≈ 15.7%；K20 排为 T53 后的首个内核候选，收益上限按这个份额算**；**v3.0.70 已做，判 NO_BENEFIT（阈值按上一句；整请求比较用的输出长度与散布规则是我看到 v1 decode 数据之后才定的，不是原文写死的，v3.0.74 更正）**：global visit −16.8% / −18.3%（128K / 200K KV8），逐位一致，decode +6% / +8%，但 200K、256 token 的整请求 +0.181 s 小于散布 0.229 s；原型 `tools/k20/k20.patch` 默认关、未合并，见 [07](07_tasks.md) 的 K20（v3.0.70）行 |
| K21 | N0 小项合并一次 A/B（v3.0.40，S57）：① SWA 的空 split（`model/inkling.rs:1954–1961` 的 chunk_loop 分支改用已算出的 span，24×32 → 24×16 个 CTA，有效 split 与 key 分组不变）；② plain 步只写 token 的首个 4 B（需要带范围检查的局部 H2D 接口，不能去掉同步）；③ `dp4a` 累加的 magic-number 转 float（|S| ≤ 260,096 < 2^22，逐值精确）；④ NVFP4 块 scale 的 `cvt.rn.f16x2.e4m3x2` | 前两项边界：短上下文、1024 边界、SWA 环回绕、ntok 1–8、splits 16 / 32；T45 逐位一致，graph key 若含 grid 需重捕获。一次 A/B 总时长 ≈ 1 h；任一项超不出噪声就单独去掉；每项单独开关，便于归因。②与 T30 同属一块开销 |
| K22 | prefill 的 MoE 流量与 K13 余项（v3.0.40，S57）：MoE 子块 / 把 SiTU 与量化并入 gate / up 的 epilogue；注意力流水（f16 提交后立即 wait 的地方）；INT8 激活 GEMM 对 FP16 累加对照 | T53 的 prefill 分 kernel 时间为准：gate / up 的激活、y 相关 kernel 占比 < 5% 则 C8 记 NO_BENEFIT。流水先做（N0，≈ 45 min，128K KV8 prefill ≥ 2%）；INT8 先用现成 mma2 测 KL（≈ 1 h，KL 不过门就停；N1，需 G2）。宽松上界 2K prefill ≤ 11%（推断）；FP16 累加作 INT8 的对照组（GeForce 的 FP32 累加减半只约束 prefill，见 [kernels.md](../research/20261130/kernels.md)） **v3.0.81 提前注意力部分（记为 K22-A）**：fork `43de30f` 的 `inkling.cu:1890–1891` 仍是 cp.async 提交后立即 `wait_group 0`。按 T53 预填中位推断，130,944 的平均 2048 块 469.2 ms 中随上下文增长的部分为 154.9 ms（33%），204,800 约 43%；注意力快 1.4× 时 130,944 预填约 −9.4%（推断）。kern-inkling 的 #2 / #8 / #12（两段 bulk+tail、SWA 预填双缓冲、三级 SMEM 流水）作参照。第 0 步 eager nsys 测 32K 与 130,944 的全局 / SWA 注意力 kernel 时间与 TFLOP/s（约 15 min GPU）；第 1 步多级流水，门为 130,944 无探针预填 −5% 且预填末位 logits 逐位一致（否则走 G2）；FP8 QK / PV 改数值，另列第 2 步（[核实](../research/20261202/review.md) §3.1）。 **v3.0.86 第 0 步脚本先提交**（[k22a_s0.sh](../tools/k22/k22a_s0.sh)、[合同](../tools/k22/k22a_s0_contract.json)）。源码事实：24 层中 20 层是滑窗层（窗口 1,024），4 层是全局层（5、11、17、23），两类都是 24 个 Q 头、8 个 KV 头。f16 版每个 64-key 块 cp.async 提交后立即等待。130,944 用的 **KV8 版根本不走 cp.async**：`kv8_tile8` 同步读取并反量化进共享内存。所以第 1 步在 KV8 上要做寄存器预取加双缓冲，不只是加深 cp.async 的级数。第 0 步规则（运行前冻结）：130,944 上全局注意力占 kernel 总时间 ≥ 15%，且吞吐不超过 165.2 TFLOP/s 峰值的 60%，才做第 1 步，否则第 1 步记 NO_BENEFIT，K23-A 先做。全局 / 滑窗的划分要通过增长一致性检查。 **v3.0.91 第 0 步：第 1 步 GO**（[报告](../tools/k22/results/s0_20261202T151204Z/report.txt)）：130,944（KV8）全局预填注意力 9,528.1 ms，占 kernel 时间的 33.0%，88.5 TFLOP/s，约为峰值的 54%；滑窗注意力 5.1%。每块的增长与滑窗持平的检查都通过，实测 33% 与 v3.0.81 从块耗时推出的 33% 吻合。**第 1 步设计（KV8 先做）**：原始 int8 K/V 与 scale 用 cp.async 进 2–3 级共享内存环，与上一块的 MMA 重叠；每块在共享内存里反量化一遍到现有的 f16 tile（算术与 `kv8_tile8` 相同），QK / PV 的 MMA 与累加顺序不动，所以末位 logits 应逐位一致。推断：吞吐到峰值 75%（1.39×）时，130,944 预填约 −9%。门不变：无探针 130,944 预填 −5% 且逐位一致，否则走 G2。f16 版（cp.async 提交后立即等待）等 32,768 补测后再定。 **v3.0.92 第 1 步候选（运行前提交）**：fork 分支 `k22a-kv8-prefetch` `5be31e2`（基于 main `1a143d1`）。KV8 分支在当前块做 MMA 时，把下一块的 e4m3 字节与 scale 预取到寄存器，再用同样的算术（`kv8_put8`）反量化进共享内存 tile。线程到行和列的映射不变，块大小不是 128 时 trap。ptxas：KV8 kernel 从 212 寄存器升到 254，无溢出，共享内存 34,816 B，每个 SM 仍 2 个块；f16 kernel 不变。没有改成共享内存多级环，因为那样每块要多约 32 KB，每个 SM 只能放 1 个块。验证脚本 [k22a_s1.sh](../tools/k22/k22a_s1.sh)，合同冻结在 [k22a_s1_contract.json](../tools/k22/k22a_s1_contract.json)：预填 logits 逐字节一致（f16 2048 / 4097 / 32768 / 65536，KV8 65537 / 130944 / 200704），selftest、t45_sha 通过，计时 3 轮且 token 相同；130,944 中位 −5% 以上，200,704 不变慢。KEEP 后再过 G2 才合入。 |
| K23 | 层内融合 / 常驻片段（v3.0.40，S57；K17、K14、K15 的后续） | 门（v3.0.43 修正）：**间隙不是上限**。旧 trace 的回放内间隙只有 47 µs / 步（0.6%），而合并能省的还包括每个被去掉的 kernel 的启动 / 排空固定成本（**v3.0.53：T53 实测空 kernel 链每 kernel 0.53 µs，991 个 kernel 共 0.525 ms / 步，约 7.7%**；回放内间隙 47 µs）。3% 门要求一步减少约 380 个 kernel（推断）。上限 = 去掉的 kernel 数 × 固定成本 + 间隙；某组 ≥ 3% 才写原型；每个候选先列依赖图与每个 buffer 的读写者；grid 屏障不能用 block 屏障代替。K17 的重开条件不变 | 2611.00495：H100 上带 PDL 的分离 kernel 比常驻更快（−60.9 µs），sm_89 没有 PDL，结论不能直接用，但也不支持全模型 megakernel **v3.0.81 重定第 0 步**：以 kern-inkling 的 #6（逐位一致的单遍寄存器缓存 norm / AttnRes）、#11（单遍 controller 加双流小 T）、#14（投影权重拼接加双流成对 GEMM）、#18（4 流 cross-pass）为参照。K25 的 1K nsys 中 `ink_mix` / `rms*` / `ctrl_*` 共 11 种 kernel、17,232 次启动、13.2% GPU 时间（含预填）。零 GPU 列出 decode 步内可合并链与上界，≥ 3% 才写原型（[核实](../research/20261202/review.md) §3.2）。 **第 0 步结果（v3.0.84，零 GPU）**：T53 的 1K plain decode 表（[kern_1000.txt](../tools/t53/results/kern_1000.txt)，二进制 `ae02000b…`，K25 之前）中，AttnRes 深度混合类（`ink_mix` / `mix_rms_q8` / `rms_q8` / `rms_q8_3`）每步 609 µs（busy 6.806 ms 的 8.9%），controller 类（`ctrl_down3` / `ctrl_combine3` / `ctrl_down` / `ctrl_combine`）437 µs（6.4%）。mix 类 decode 时 grid 为 (nq, 1)，nq = 1–4：每个 query 一个 CTA，把 depth + 1 个 2304 维状态读两遍（`inkling.cu:113`、`:190`），只用 1–4 个 SM，单次 3–5 µs。推断上界：mix 类降到 1/4 时每步省约 457 µs，1K plain decode 约 +6%；verify 每行一个 CTA，也受益但份额更小。第 1 步（K23-A）二选一：按维度分到多个 CTA、用固定顺序的两级归约（decode 与 verify 行用同一归约，保住 T45；数值变化走 G2），或照 kern-inkling #6 的寄存器缓存单遍（读一遍，求和顺序不变，可逐位一致）。门：1K plain 整请求 +3% 且超出散布。与 K22-A 第 1 步按实测上界排先后。 **v3.0.89 更正第 0 步的上界（零 GPU，同一张表）**：单 CTA 不等于慢在并行度上。同表里只有一个 CTA、不做深度循环的 `rms_q8` (1,1,1) 每次 3.26 µs，有 288 个 CTA 的 `ctrl_combine` 每次 2.61 µs，`mix` (1,1,1) 3.01 µs，`mix_rms_q8` (1,1,1) 4.95 µs。小 kernel 在图内有约 2.6 µs 的固定下限，与 CTA 数无关；每次读的字节（最多 9 个 2304 维状态，约 83 KB，在 L2 内）也不是瓶颈（推断）。所以多 CTA 只能把 mix 类压到约 2.6 µs：mix_rms_q8 每步 47 次各省约 2.3 µs，mix 每步 52 次各省约 0.4 µs，合计约 130 µs/步，1K plain decode 约 +1.6%，不是 v3.0.84 写的 +6%，过不了 +3% 的门。融合减少 kernel 数也不够（**v3.0.91 再更正**，零 GPU）：同目录的 [gaps_1000.txt](../tools/t53/results/gaps_1000.txt) 显示，图内 kernel 之间的空隙只有 47.3 µs/步（0.6%）；那 1.1 ms 是 replay 之间的边界，节点追踪下偏大。API 追踪下 launch 调用 128.7 µs 加主机 28.2 µs，约占 2.3%（[trace_summary.txt](../tools/t53/results/trace_summary.txt)）。图里一个空 kernel 只要 0.53 µs（[empty.txt](../tools/t53/results/empty.txt)）。所以融合掉一个 kernel 只省约 0.5 µs 启动加一次写回再读（约 1 µs，推断），v3.0.89 写的“约 2.6 µs 加 1.2 µs 空隙”是错的。mix / ctrl / rms 类每步约 194 次启动，即使两两全融合也只省约 100–150 µs，约 +1.5%–2%（推断），过不了 +3% 的门。**K23 暂缓**，排在 K22-A 与 T55d 之后；以后若做“一层一个持久 kernel”再重开。replay 之间的主机开销（约 2.3%）是另一个上界，留作参照。 |
| K24 | prefill 图复用（满块）（v3.0.54，T53 ⑦ 触发） | 现在每个 2048 块的目标预填图都重新 capture / instantiate / destroy：实测 32K 161 ms（占 2.9%）、128K（KV8）629 ms（2.1%）、200K 1,009 ms（1.8%），API 探针约 +1%，真实值偏低，32K 仍超出基线波动（0.1%–0.5%）；200K 扣探针后估计 0.6%–1.8%，与波动（0.8%）相当，不能判定。做法：只有满块（`t == tmax` 且走 flash 路径）时保存并复用图，尾块与 split 路径照旧；**前提已核实（v3.0.56，fork `cbfeb12` 源码通读 prefill 路径；v3.0.57 补读主机侧函数体；v3.0.59 读全 `launch_mma`，见 platform_eval §6）**：默认 flash 路径的满块图里位置只来自设备端 `s.pos`；主机 `pos0` 只进 split 路径的分片数（`inkling.rs:1962`）和诊断分支，加载草稿时的 `store_ctx` 图也只取设备端 `pos`，所以两张图都可复用。原型必须满足：① 每次重放前仍重传 `s.work[0]`、`items_dense`、草稿 `work_pf`（尾块会改写它们）；② 键 = (满块, 草稿是否加载)；草稿换源 / 卸载、capture 模式、`ASTRAL_ATTN_SPLIT_PREFILL` 变化时作废；只在 MoE 走 GPU 归组（`use_mma() && !host_group()`）时复用——此时专家 GEMM 的 grid 取自 `max_items`（由 p32 与 cfg 定，满块为常量，`inkling.rs:2070`；v3.0.60 在 `54f09c3` 读函数体复核：2296–2305 行，`use_mma` 默认真、`host_group` 默认假，`crates/kernels` 相对 `cbfeb12` 未变），host 归组路径的 grid 取决于当块路由，不可复用；③ 尾块、≤ 8 行块、`ntok = 1` 不复用；④ 进程内首个满块仍付一次 capture，32K 单请求（16 个满块）约省 15 / 16，之后的请求全省。先写原型，`ASTRAL_PREFILL_REUSE` 默认关 | 数值逐位不变（T45、`t16_g2.sh`）；无 profiler 的 32K / 128K / 200K 配对 A/B（3 轮交替），收益超出同批散布才改默认，否则 NO_BENEFIT；图缓存的显存与数量固定、有上限。排期：K20 之后，T52 LPW02 之前不抢窗口。**v3.0.72 已做：RUNNING（候选，默认关；`t16_g2.sh` 未跑）**，32K / 128K / 200K 预填各省 1.2%–1.4% 且超出散布，逐位一致，见 [07](07_tasks.md) 的 K24（v3.0.72）行。**v3.0.74：生命周期与 T45 长 t45-diff 均 PASS**（[07](07_tasks.md) 的 K24 收尾行）；fork `k24-reuse` `8e8c033` 改为默认开（`ASTRAL_PREFILL_REUSE=0` 可关）。**v3.0.75：`t16_g2.sh` PASS，fork main 快进到 `8e8c033`（默认开），K24 PASS** |
| K25 | decode 专家 GEMM 逼近带宽地板（v3.0.74；GPT 12-02 补充件 §8.1 指向 T53 ⑧） | **第 0 步（零 GPU）**：用 GGUF 张量表与 T53 的 [`kern_1000.txt`](../tools/t53/results/kern_1000.txt) / [`kern_65536.txt`](../tools/t53/results/kern_65536.txt)，逐个热点 kernel 算“实际字节 / 用时”。已算出一项，属于推断，假设如下：`astral_gemm_nvfp4_items` 每步 88 次，即 44 个 MoE visit × (gate_up, down)，每个 visit 读 top-8 专家；每个专家有 3 × 1152 × 2304 个 NVFP4 值，按 0.5625 B / 值为 4.479 MB；20 个 MoE 层 × 128 专家 × 4.479 MB = 11.47 GB，与 A1 的 nvfp4 总量吻合。由此每步读 1.577 GB，用时 2.071 ms，约 761 GB/s。同一 trace 的 LM head（`gemv_q8_0_dp4a`，201,024 × 2304 的 Q8_0，492 MB）用时 0.521 ms，约 945 GB/s。按 945 GB/s 算，地板 1.668 ms，余量约 0.40 ms / 步，占 1K busy 的 5.9%、64K busy 的 4.4%。Q8_0 `multi_t1`（1K 的 24.7%）的 grid 到矩阵的映射没有核实，留在第 0 步一并算。**第 1 步**：kbench 补 NVFP4 真实布局与路由形状的参照和错误布局负控，再写候选。候选只改访存与调度，不改每个输出元素的累加次序（K2 改了 decode 的算术路径，在 T20 B 组 FAIL） | 第 0 步余量 < 整步 3% 记 NO_BENEFIT。候选须满足三项：同一 kernel 单次耗时与端到端 decode tok/s 各交替 3 次，超出散布；逐位一致（t45-diff、T20 B、SHA、`t16_g2.sh`）；无收益即撤。spec verify 中该 kernel 占 37.9%（T42 重测），另算。排期：K24 收尾与 LPW02 gap3x 之后、T54 之前；零 GPU 的第 0 步随时可做。**v3.0.76 第 0 步完成**（A1 GGUF 张量表 + T53 `kern_1000.txt`，见 [07](07_tasks.md) 的 K25 行）：层 0–19 的专家为 NVFP4（44 visit），层 20–23 为 Q8_0（4 visit）。1K 每步：NVFP4 专家 761 GB/s，Q8_0 专家 842，注意力输入投影 multi 857 / 859，wo 719，LM head 945。按同尺寸 multi 的 857 GB/s 算，可省约 0.32 ms / 步（1K busy 的 4.7%，64K 的 3.5%），其中 NVFP4 占 0.23 ms；按 945 GB/s 算，可省约 0.67 ms。过 3% 门，进入第 1 步（推断，未实测）。**v3.0.78 第 1 步**：采用 decode 时的一行 NVFP4 专家 kernel（`astral_gemm_nvfp4_items1`，逐位相等），fork main 为 `43de30f`。kernel 门上 gate_up 只快 4.87%，没过冻结的 5% 门；down 快 13.9%。采用依据是事后补写的端到端门，以及评审后用加固汇总脚本冻结的独立复现：1K decode +2.9%，64K +2.2%，token 相同；G2 PASS。详见 [07](07_tasks.md) 的“K25 第 1 步”。剩余的 wo（约 1.2%）与 Q8_0 专家（约 0.5%）为推断余量，记 DEFERRED，排在 T54 / T55 之后。**PASS** |

v3.0.14 补充（方案 10 §7.4–§7.6、§12.4）：后置候选有 expert gate / up 与 SiTU 的 epilogue 融合、单 token 输入用固定 pinned packet 上传（先用 `ASTRAL_STEP_TIMING` 看占比，且不删 d17a519 的同步）；K4 注意力可试一个 CTA 覆盖同一 KV head 的 3 个 Q head（GQA = 3）、以及全局层远端（距离 ≥ 1024、bias 为零）的快循环，跨 1024、window 和 split 边界的 tile 走完整路径。Loom 的转置 / 补齐布局与 Metal 的阈值不是 4090 的参数，没有带宽或 cache miss 证据就不换格式。

Ada 有 FP16 / BF16 / INT8 / FP8 Tensor Core，没有 TMA、wgmma、TMEM 和原生 block-scaled FP4。NVFP4 在 4090 上只能软件解码，“Ada 支持 FP8”不代表 Q8_0 可以直接喂给 FP8 MMA；把所有专家常驻展开成 BF16 会超出 24 GB 预算。每次调优之后：同一输入的 graph / eager 对照、G2 回归。固定遍数 R = 1–5 可以各有自己的执行图；逐 token 动态深度要等 R6 / R9 的数据支持。

v3.0.17 补充（方案 11，[09](09_sources.md) S37；任务见 [07](07_tasks.md) T26–T31）：
- T26（草稿 head 的完整分数筛选）只改草稿提案。
- T27（末层 coda 的 prefill 裁剪）只用于不开草稿的 prefill，属于数学等价改动，但小行数可能走不同的 kernel，舍入要单独测。
- T28（全局远块稀疏）是目标模型的近似，只用于单 token decode，先做 dense shadow。
- T29、T30 暂缓。
- 平台约束：PDL 只在 CC ≥ 9.0 可用，fork 已按此判断，4090 上没有；CUDA 条件图在本机的可用性没有验证（T30 暂缓，暂时不需要）。
- 不采用：全模型 megakernel、自制 Python → SASS 编译器、把 5090 的 EXLR8 数字当本机目标。

### 3.2 SWA 环形缓冲的同批覆盖问题（评审 §11.3，已核实代码顺序）

当前 `layer` 先为整批写入 K/V 再做注意力。C 个连续 query、窗口 W 时，同一批需要可见的行最多是 W + C − 1 行；只有 W 行的取模环形缓冲会覆盖同批早期 query 仍要读的行，**即使 C ≤ W 也不安全**。方案二选一并写入设计：给 ring 额外的 staging / 容量（W = 1024、C = 512 时，40 个 SWA visit 合计约多 79.8 MiB，未含投机回滚余量），或者按依赖交错写读的 tile 方案。无论哪种，都用逐 token 的完整缓存作对照。

**T17 的选择（v3.0.14；fork `9593eb4`，v3.0.15 在 4090 上验证，[07](07_tasks.md) T17）**：采用“额外容量”。SWA slot 的物理行数为 W + max(tmax, 8)，向上取整到 64（默认 tmax 2048 时为 3072 行），位置 j 存在第 j mod rows 行；全局 slot 行数等于 capacity。三个坐标分开：绝对位置（相对 bias、全局层的对数缩放都只用它）、有效长度（session 的 pos，决定哪些位置可读）、物理行（只用于寻址）。这样一批 prefill 写入的行不会覆盖本批最早 query 仍要读的行；verify 被拒绝的行只覆盖已经出窗的位置，之后真正走到这些位置时会重写，所以不需要撤销数据；草稿 KV 仍按全长线性分配，它写入未提交行的做法继续安全。代价是显存：默认分块下 40 个 SWA slot 共 480 MiB（理想的 1024 行为 160 MiB），`ASTRAL_TMAX=512` 时 240 MiB。方案 10 §6.3 的“只读 ring + 本批 delta”能把 SWA 压到 160 MiB 加一份 8 MiB 的共享 prefill delta（verify 另需每个 SWA slot 8 行的小 delta，合计约 1.25 MiB），但所有注意力 kernel 都要改成双段读取，并引入显式的 commit；列为显存不够时的后续候选。

## 4. 提交纪律

- 每个 WP 一个系列的 commit。commit message 写明动机，以及修改前后的 selftest、`verify-model` 结果。
- 新增的环境变量写入 `docs/configuration/environment_variables.md`；默认行为与上游保持一致，所有新行为都必须显式开启。
- 保留 SPDX 头和 Apache-2.0 NOTICE；新文件写 `Copyright (c) 2026 <本人>`，涉及 llama.cpp 的部分注明 MIT 来源。
- fork 已按用户要求公开为 [lkyprogramer/inkling-4090-engine](https://github.com/lkyprogramer/inkling-4090-engine)（v3.0.6）；4090 上的 `$LAB/src/astral` 跟踪它的 `main`。新的推送、向上游提 PR 仍需用户逐次同意。

## 5. 长上下文的语义风险

全局层的相对 bias 带对数缩放的位置，超过 `rel_extent` 1024 之后的距离处理必须与 llama.cpp 完全一致（#33053 的 indexed bias 与 dense fallback 两条路径）。验证方法：在 16K 和 32K 上用 llama.cpp b12751（`-ub 128`，控制 dense bias 的显存）生成 KLD 基准，Astral 对齐后才进入 64K / 128K。64K 以上 llama.cpp 的 dense 回退放不进显存，只能对照 Astral 自己在 32K 与 64K 之间的一致性、困惑度和 needle 类检索，结论标注为“无外部参考”；“能分配”不等于“已验证”。llama.cpp #33063（CUDA / HIP 的 indexed-bias Flash Attention，未合并）可能补上参考路径，需按具体 commit 另行验证，不自动升级 S20。

边界用例（序列长度；trace 另存零基 `token_position`，不要把长度和下一个写入下标混用）：

- 窗口边界 1023 / 1024 / 1025，以及真正绕环前后；
- prefill 分块大小 1、一个不整齐的值、常规值；同批先写后读时，最早 query 的历史没有被覆盖；
- verify 接受 0、部分、全部；绕环覆盖发生之后的拒绝与回滚；
- 相同前缀 reset 后重算；相同前缀但有效长度不同，检查旧状态没有泄漏；
- 全局层拆成 near / far 两段时，sink 只参与一次归一化；
- 当前 capacity 8191 / 8192（生成与投机要预留剩余容量），扩展后加 8193。
- v3.0.14 补充（方案 10 §6.6）：分块 1 / 7 / 511 / 512 / 1024 / 2048，重点是分块 ≥ W 与跨环；verify 输入 2 / 3 / 4 / 5 / 7 / 8 行（3 / 5 / 7 对应自适应 k = 2 / 4 / 6），接受 0 个 draft 时仍提交 anchor，接受全部时不提前提交 bonus；拒绝发生在环尾、连续两轮拒绝、上一轮长候选到下一轮短候选的旧尾行隔离；reset 后复用同一地址；最后不足一轮的容量；query 位于 ring 最早的有效行；sink 占主导的头；graph 与 eager、trace 开 / 关、prefill → decode → verify 的交界。未写入的行和暂存区填不同的哨兵值，输出不得依赖它们。每个关键测试配一个负控制（错 slot、错一行 bias、提前提交一行），测试必须能失败。

新注意力实现与**同一份 KV** 上的参考计算比较；不同内容的 KV 或不同 cache 策略，不能用同一个“实现一致性”测试掩盖。

## 6. 调试回退

`ASTRAL_NO_GRAPH=1`（eager 执行）→ 融合开关（`ASTRAL_NO_FUSE_MIX`、`ASTRAL_NO_FUSE_ROUTER`、`ASTRAL_NO_BATCH_CTRL`、`ASTRAL_SIDE_BF16`）→ `ASTRAL_CUDA_ARCHS=80` 构建（sm_80 SASS）→ `verify-model` 定位到具体算子 → 对该 kernel 写 selftest 用例。
