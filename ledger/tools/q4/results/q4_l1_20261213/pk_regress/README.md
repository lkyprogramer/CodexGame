# Park 回归：fork beb0e0f + TOPK5（v3.0.433，2026-12-14）

- 脚本 [q4_pk_regress.sh](../../../q4_pk_regress.sh)、[q4_pk_serve2.sh](../../../q4_pk_serve2.sh)：Q4-22 的 park 门（[pk_park](../../q4_21f_20261209/pk_park/README.md) 的 pk_gate.sh / pk_gate.py）换成 v3.0.431 生产环境 + `ASTRAL_Q4_TOPK5=1`，三段 ref / test / big 各起一个新服务（端口 18344，生产停 09:20–09:23 本地时间），driver guard 前后为 0。
- 修复内容（fork [beb0e0f](https://github.com/lkyprogramer/inkling-4090-engine/commit/beb0e0fef40d0124924dba70e480684a79328080)，来自[方案核实](../../../../../research/20261214/qwen4-gpt-arch-cache-plans-review.md)的 F01 / F03 / F02）：
  - 切换时 target 在恢复前仍占显存：停放当前会话除预算外还要求 `cuMemGetInfo` 的空闲显存 ≥ 所需 + 256 MiB；只有能放下时才淘汰其他 lane。
  - `GpuDraft::save_ring` 先分配齐再发布，形状不符时整体替换。
  - `park_bytes` 的草稿 ring 用实际字节（tmax 4096 时 40 MiB，原估 64 MiB）。

## 结果 [事实]

- ref 与 test（交错顺序，含停放和恢复）7 / 7 回答相同。
- big（196K 主会话 A 与 B、D、E 子会话交错）：A3、A4 恢复的首个输出 86 ms、73 ms；B2、D2 37 ms、52 ms。显存峰值 23,420 MiB（[big.mem.txt](big.mem.txt)），与 v3.0.417 的 23,874 MiB 同级。
- 先前一版（fork dc7f8e3，按"预算也计入 target"准入）在 D2 时为腾预算淘汰了 A，A4 变成 15.5 s 冷算；改为按设备空闲显存判断后恢复正常。这一版未上线。
- clamp / overflow：过大 max_tokens 返回 200（CLAMP），284K prompt 返回 400。
