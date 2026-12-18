# L4 HX49：IQ_DQ3X 的 A 类部署门 → HOLD（v3.0.441，2026-12-15）

- 脚本 [q4_hux49_gate.sh](../../../q4_hux49_gate.sh)，二进制 fork [d1963e9](https://github.com/lkyprogramer/inkling-4090-engine/commit/d1963e9f448deef82649f08f9968627dc8d4e5f2)。两臂用同一个二进制：
  - A = 生产 v3.0.439；
  - T = A + `ASTRAL_Q4_IQ_DQ3X=1`。
- 判据同 [HX48](../hx48/README.md)。生产停 05:17–05:49 UTC，guard 每轮前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]（[verdict](verdict.txt)）

| 判据 | 结果 |
|---|---|
| EQR | PASS：greedy T = A 420/420，T = HX48 T 420/420；think 105/105 |
| HS1a | FAIL：444 个配对请求输出全同，轮数相同，每轮 decode T/A 1.0040 |
| HS1b | FAIL：decode ms/token 1.6927 → 1.6994 |
| dec 速率 | 32,768：0.989；204,800：1.009 |
| HS2 / HS3 | PASS |

- 服务端每轮：32K 7.736 → 7.651 ms（−1.1%），200K 7.976 → 8.047 ms（+0.9%）。

## 结论

- HOLD，不上线。IQ3_XXS 只占少数层，变体选择沿用 IQ3_S 在窗口 41 定的阈值，没有针对 IQ3_XXS 的形状重新调。整体收益在噪声内（±1%）。
- [推断] 若要继续，要先用窗口 41 的微基准按 IQ3_XXS 的形状重选变体。上限约 0.05 ms / 宽度 8 verify，不排期。
- `ASTRAL_Q4_IQ_DQ3X` 保留为默认关闭的开关，未上线；生产仍是 87031fb（v3.0.439）。
