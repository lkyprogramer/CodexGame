# 复现、运行时适配与隔离门

## A. 固定资产与来源
|资产|固定值/状态|
|---|---|
|Base|thinkingmachines/Inkling-2-Mini-Base@b733a3f3232b24bf3f8015d80ca16705d972d40a|
|Mini|thinkingmachines/Inkling-2-Mini@5703cc202c340ac1bfcaa761345d5fd4cfc1d21c|
|reference|Python3.13.18、Torch2.14.1+cu130、Transformers5.24.1、tokenizers0.23.1、safetensors0.8.0；原A10040GB driver580.82.07|
|modeling source SHA|1c8e65b45a11c13ecad86c088105acd5e4567123ef6599844a95912d242e9f28|
|原 kit记录 SHA|f053c1429755630660e7fc498612d814b8bc7004c5f7e5ba92b62f349f93c7f9；需确认 kit/loader 粒度|
|当前 git lpw_model.py|059964f6abea156bd2d234c033417679f6720249bf613426ed3e1f8dfe9b1fdc，不冒充历史 kit|
|donor s4090|g3b_ctrl_c32_kl_best_delta.safetensors；cae89f52bb93fabd632b542cf478f56c6245cbb77f6fd7cb3bde93a9c04ecc9a|
|donor s4091|bc3fafad064d1a659512d5777a7b7b3ca54f3375b2a3950a2cfdeaf1431a4c70|
|donor s4092|b0b77f1a9c73d40a2c0885b060b6335750034f135dc3afedadd63eeb544d32b4|
|teacher gzip|g3_teachers_B.json.gz e625dbdae38312b59e1f30d54e9fb7d3ebc71505522411a5bd0eeb0443e82ba5|
|旧数据 SHA|train 2235ccb2c5dec7b6674685efa425e83b3a12ec28f89addf32a7d2618ae382f69；dev 5a37da25b8516a0aac9fa2703d43264e5fc1838adbef1336480534ec382fe8bc；confirm afbd2a9b9d5846c07dbef3ab38488166c55532bc346c7ce6e19e6ffab4f70d73|
|正式confirm gzip|bf75601714b7ebe97327686906b39f24076ba63bc804d46b6c7f07e64bd5b777，公开归档逐题可复算|

Base/Mini shard 各19,526,019,168B；原 fast_verify_model_dir 主shard只核大小，不足；独立取上游HF LFS SHA验证每个文件。donor三份及teacher gzip的上述SHA从公开签收读取，**原始二进制未取得/检验**，不在压缩包里；资产保管人本地只读授权，核sha后导入隔离目录。还需 `pins.json`、`cases.json`、原 kit 及历史训练所有臂、已授权模型文件才能从头复现。原公开生成器可以离线在临时目录运行并验证128/64/64三个字节hash（本包工具复核）；不覆盖台账。公开 confirm 回执以数组同序读取，若无case_id不能假称进行了键匹配。

## B. 加性 controller ABI
HF v5.24.1 [MessageGate源](https://github.com/huggingface/transformers/blob/v5.24.1/src/transformers/models/inkling2_loop/modeling_inkling2_loop.py#L74-L157)：
- H=2304/rank=64。12 physical layers[6..17] ×4 ports(q,k,v,mlp)=48，48 down[64,4608] +48 forget[2304,64]+48 message[2304,64]；query[12,4,2304]。145 tensors，28,422,144 scalars；FP32 108.42 MiB/BF16估54.21 MiB。
- 训练参考 `y=base(x); out=y+cast(linear(x.float(), delta), y.dtype)`；query先相加，再物理层选择。down输入 RMS hidden/msg concat；原 gate tanh，非 sigmoid；原权重固定。将(W+Δ).bf16再一次 matmul 并不等价，另作 folded arm、需测。
- 真实 HF loader `ledger/tools/t52/lpw_model.py` 专家原 packed NVFP4/MXFP8 以浮点参考运算，不能误称纯原生 BF16。加载器当前 Git 与历史 kit digest 不同，先鉴别。
- sidecar manifest: format_version, base/model SHA, donor SHA, H, rank, core physical range, pass policy, dtype, tensor key/shape/bytes/offset, mapping fingerprint; trainable 白名单；finite，拒绝重复/不明键、错维度、错base、错版本、错误 R，哈希许可在 GPU allocation/graph 前执行。无 sidecar/零增量逐位恒等；R1不调用控制器。建议 `--c32-sidecar --c32-mode reference|folded`（**拟议**，当前没有已验上线实现）。
 
## C. 引擎固定实现边界
engine3926366 `crates/model/src/inkling.rs:91–136` ASTRAL_PASSES=2 可实际重建36slots，不等于已加载C32；`Weights::load:384–402` GGUF q/k/v/ffn 对 HF q/k/v/mlp，gain(message)在forget之前、[2H,rank]拼接、query层读取；`forward:1716–1746` 首遍 loop_i=None，后续从prelude重启读上一遍bank；`layer:2121–2172,2421–2440` decode、小批、prefill融合 ctrl_rms_q8/FFN 均须核对。`inkling/probe.rs` 可比 rank 与gain/forget顺序。用 onehot/sentinel 测映射和转置，不只核shape。访问减少 R3→R2 真执行48→36，不允许保留48仅裁输出。
 
## D. 隔离验证
| 门 | 实验 | 判定 |
|---|---|---|
| R0 CPU | 合成小 tensor参考逐步 vs folded、145键核对、onehot顺序负控/缺键/NaN/错误rank/错rev | fail closed，零delta恒等；真实 donor 无需取得即可跑合成检查 |
| R1 GPU | 同一已授权 GGUF/量化：原始R2、零deltaR2、参考C32R2、原始R3、R3+C32；R1原始/零/非零。对齐 HF 参考 | 同backend A/B与R1逐位；36/48slot；first divergence msg、RMS concat、down、tanh门、末遍/coda/softcap logits；分开 HF 与量化基线误差 |
| R2 行为 | 新 domain 隐藏test，独立判分和 H1/2/3；short/long prefill、增量、拒绝rollback，graph on/off、batch shape | 冻结阈值，错误即停止不得解盲; R2与R3不期待逐token相同 |
| R3 性能 | C32 reference vs R3/2 no draft，实际自然EOS；成功后 folded separately | task secs/success+quality+P95；不以forced512 tok/s替代 |
| R4 可选草稿 | R3 tap[5,23,41,48] vs R2[5,17,29,36]，需参考FC/tap/selector校验、独立 retrain | `inkling.rs:1124–1146,dflash2.rs:74–98,238–240` 最后tap=slot数；16 OOD prompts selected退化已记录。仅真质量过门后进入 |

实验独立 checkout/进程/端口、临时副本；默认关闭；cache/graph namespace以 base/donor/R/layout SHA 分离，冷建、不得使用旧 KV/conv。构建命令 `ASTRAL_CUDA_ARCHS=89 cargo build --release`，需获准硬件窗口、保持driver guard，非当前执行。退出实验进程即回滚，不合并生产、不改历史台账。

## E. 现有材料与实际复算边界
完整 D1 公开合成数据、10臂逐题回执、G1/G2摘要和10脚本已收进包，SHA验证在evidence/；原生训练需外部模型、teacher、donor、kit、pins和缺失cases。历史脚本 RUN=Path(__file__).parent，需在临时目录放 formal_confirm.jsonl、g3/下所有gzip+.sha256；不要直接运行快照源。不足逐题标聚合非复现，数组按固定顺序且长度断言。下游用户可先用包内 CPU 工具真正复算。未读私有实际请求或运行GPU。
