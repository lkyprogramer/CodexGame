# L1 窗口 22：混合 LM head（`ASTRAL_Q4_HEAD=hybrid`）（v3.0.428，2026-12-14）

- 运行脚本：[q4_l1_w22.sh](../../../q4_l1_w22.sh)。
- fork：[79d47b7](https://github.com/lkyprogramer/inkling-4090-engine/commit/79d47b75849e145c50ee1fd9d62dd8ae395e9c15) 和 [cd56e43](https://github.com/lkyprogramer/inkling-4090-engine/commit/cd56e43a553e36edb22c149927e3b812cc9b4da8)（rustfmt / clippy）。二进制 sha256 61aadf62…；fmt、clippy、build 均为 0。
- 机制：
  - `ASTRAL_Q4_DRAFT_VOCAB` 的 65,536 行保持 Q8_0，与生产 head 的这些行逐位相同；
  - 其余 182,751 行在加载时量化成 NVFP4，走 tensor core（窗口 19/20 的 `astral_gemv_nvfp4_tc`）；
  - 新 kernel `astral_gemv_head_scatter` 按行号把两部分写回完整词表顺序；
  - 草稿直接复用 Q8 那部分作自己的词表子集。
- 两臂：H0 = 生产（v3.0.426）；HY = H0 + `ASTRAL_Q4_HEAD=hybrid`。
- 生产在 03:18:57–03:36:13 UTC 停机；每一步前后 guard 都 unchanged。

## 结果 [事实]

自检：764 PASS、0 FAIL。head 用例 4 / 4 通过，其中新增的 `head_split`（n 3000、k 1024，t ∈ {1,2,3,5,8,11}）验证了：
- Q8 行与单独的 Q8_0 矩阵逐位相同；
- NVFP4 行与单独的 NVFP4 矩阵逐位相同。

V 步（qwen4-prof，两种顺序取平均，ms）：

| 阶段 | doc 8K H0 → HY | doc 200K H0 → HY |
|---|---|---|
| decode / token | 5.544 → 5.249 (-0.295) | 6.019 → 5.868 (-0.151) |
| propose | 1.002 → 1.013 (0.011) | 1.012 → 1.015 (0.002) |
| verify_1 | 5.349 → 5.194 (-0.155) | 5.824 → 5.665 (-0.159) |
| verify_2 | 6.151 → 5.998 (-0.153) | 6.739 → 6.596 (-0.143) |
| verify_4 | 8.238 → 8.094 (-0.144) | 8.668 → 8.527 (-0.141) |
| verify_8 | 11.417 → 11.211 (-0.205) | 11.816 → 11.819 (0.003) |

每次 verify 省约 0.14–0.16 ms，是全 NVFP4 head（窗口 20：0.28–0.36 ms）的一半左右。原因：仍有 26% 的行走 Q8_0，而且多了一次 launch 和 scatter。200K 的 verify_8 没有收益 [待验证]。

P 步（qwen4-spec，256 token，ms/token）：

| 文本 | 轮数 H0 / HY | spec H0 → HY | plain H0 → HY | HY 与 H0 的 token |
|---|---|---|---|---|
| doc 200K | 86 / 83 | H0 3.135 HY 2.910 (-7.2%) | H0 5.301 HY 5.135 (-3.1%) | 第 0 个就不同（64973 vs 13514） |
| doc 8K | 142 / 142 | H0 4.145 HY 4.004 (-3.4%) | H0 4.840 HY 4.597 (-5.0%) | 256 个全同 |
| zh 8K | 161 / 161 | H0 4.628 HY 4.455 (-3.7%) | H0 4.907 HY 4.597 (-6.3%) | 全同 |
| rs 8K | 50 / 50 | H0 2.200 HY 2.069 (-6.0%) | H0 4.771 HY 4.591 (-3.8%) | 全同 |

- 所有运行 spec == plain，同臂重复运行可以复现。
- 对比全 NVFP4 head（窗口 21）：NV 的轮数是 92 / 155 / 152 / 52，HY 回到了 H0 的水平。

## 结论 [推断]

- 混合 head 保住了接受率：三份 8K 文本的输出与 H0 完全相同，200K 只有首 token 落到草稿词表以外的行时才可能不同。plain 和 spec 每 token 快 3–7%。
- 这是 B 类（182,751 行换了精度），进入 HX36 正式门：[q4_hux36_gate.sh](../../../q4_hux36_gate.sh)，设计与 HX35 相同，另加服务端每轮统计。
- `ASTRAL_Q4_HEAD=nvfp4`（HX35 HOLD）保留为选项，不部署。
