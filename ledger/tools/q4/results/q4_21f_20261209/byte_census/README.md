# 每步字节统计（v3.0.419，2026-12-13）

[q4_byte_census.py](../../../q4_byte_census.py) 只读 4090 上 `models/qwen4` 的 GGUF 与 safetensors 头，不载入权重。按部署的精度计价：稠密 Q8_0（载入时量化），HC 与 router 为 BF16，专家按 GGUF 存储类型，top-8/256、40 层（第 41 块是 MTP，不计）。输出见 [census.json](census.json)。

- 每步权重 3.234 GB：GDN 投影 1.075、HC 0.685、LM head 0.540、专家 0.410、QSA 0.304、共享专家 0.134、router 与 PLE 0.084。
- GDN 递推状态 f32 读写 0.126 GB。
- 按实测读带宽 945.9 GB/s，plain 每步下限约 3.55 ms（8K）；200K 另加索引键与选中 KV 约 0.09 GB，约 3.65 ms。
- 更正：v3.0.407 与 v3.0.415 的"约 2.4–2.6 GB、下限约 2.5–2.6 ms、带宽效率 45–50%"漏了 HC 矩阵和状态读写。按 Q4-16 面板的 5.19 / 5.91 ms，带宽效率约 68% / 62%。
