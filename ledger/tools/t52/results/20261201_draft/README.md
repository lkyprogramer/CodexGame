# LPW02 草稿探针（2026-12-01，29）：仅可行性，不是门

脚本：`lpw02_62fd09ec.py.txt`（按哈希还原，与 `identity.txt` 一致）与当时的 `lpw_model.py`（`059964f6…`）。

- `status.txt` 的 rc=0 **不代表通过**：这版 `dequant`、`module`、`grad` 失败时也返回 0，`grad` 没有判定线。
- `grad.txt` 的方向导数只有 ε 0.1 / 0.3 / 1.0；首轮 3e-3 / 1e-2 / 3e-2（−1.55 / −0.28 / 1.65）的原始输出没有归档。
- `grad.txt` 的“base parameters changed []”没有意义（没有优化器步，只比 20 个参数和）；重载一行损失 1.76092 对 1.76328，不能证明重载一致。
- guard：本次回执前后各一次；此前多数探针只有事前 guard，`caus.py` 与两次 `calib.py` 没有跑 guard。
