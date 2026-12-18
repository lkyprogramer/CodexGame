# L4 窗口 49：IQ3_XXS 专家的 dq3 写法（ASTRAL_Q4_IQ_DQ3X，A 类）（v3.0.441，2026-12-15）

- 脚本 [q4_l4_w49.sh](../../../q4_l4_w49.sh)，二进制 fork [d1963e9](https://github.com/lkyprogramer/inkling-4090-engine/commit/d1963e9f448deef82649f08f9968627dc8d4e5f2)（sha256 前 16 位 d2e122cf3d04a104）。
- 改动：`astral_gemv_iq3_xxs_dq3{a,b,c}` 按 v3.0.436 改 IQ3_S 的同样方法改写 `astral_gemv_iq3_xxs_dq`：
  - 符号不用软件模拟的 `__vcmpne4` / `__vsub4`（iq3xxs_grid 的字节是 4–62，没有 0，逐字节取负不会进位）；
  - 每个 lane 的 block 内偏移在循环外算好；
  - L 个 lane 算一行，保留原 kernel 的逐 lane fmaf 链和 xor 蝶形归约。
- 分组模板改为按格式参数化（`iq3_grouped_dq3<F, L, R, P>`）；`launch_ids_dq` 在 `ASTRAL_Q4_IQ_DQ3X=1` 时按 IQ3_S 的同一规则选变体。
- 两个臂：P = 生产 v3.0.439；P3 = P + `ASTRAL_Q4_IQ_DQ3X=1`。生产停 05:06–05:16 UTC，guard 每步前后为 0（[STATUS](STATUS.txt)）。

## 结果 [事实]

- selftest 850 PASS / 0 FAIL。dq3 == dq 的逐位用例共 24 个，其中新增 IQ3_XXS 12 个，全部通过（[S_dq3_cases](S_dq3_cases.txt)）。
- qwen4-spec `--n 128`（[summary](summary.txt)）：plain 与 spec token 全同，轮数相同。

| 文本（顺序） | P spec decode ms | P3 | P3/P |
|---|---:|---:|---:|
| doc_204800（P 先，P 冷） | 384 | 375 | 0.977 |
| doc_204800（P3 先） | 376 | 375 | 0.997 |
| doc_32768（P 先） | 361 | 352 | 0.975 |
| doc_8192（P 先，P 冷） | 454 | 436 | 0.960 |

- 每个窗口的第一个 P 臂是冷的（plain decode 也慢 3%），只有 doc_204800 的第二对可以直接比较：−0.3%。

## 结论

- [推断] 字节相同。IQ3_XXS 只占 gate_up 7 层、down 2 层，热态收益约 0.3–0.6%，进 A 类 HTTP 门 HX49 判定。
