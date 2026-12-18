# NInfer V4 逐阶段记录（2026-10-21 — 2026-10-25）

NInfer V4 纯 Chat 推理性能实验（方案见 [ninfer-flare-v4-md-20261021](../ninfer-flare-v4-md-20261021/)）每一步的实施、实机验证、选择与复盘。总复盘见 [ninfer-v4-retrospective-20261025.md](ninfer-v4-retrospective-20261025.md)。文中指向 `output/` 的证据目录大多没有入库。

| 日期 | 文档 | 内容 |
|---|---|---|
| 2026-10-25 | [ninfer-v4-retrospective-20261025.md](ninfer-v4-retrospective-20261025.md) | NInfer 29 优化改造复盘：完成了什么，哪些有收益，为什么还没有整体提速交付 |
| 2026-10-25 | [ninfer-v4-p14-performance-prep-20261025.md](ninfer-v4-p14-performance-prep-20261025.md) | P1—P4整体性能对照与真实整轮归因：无GPU准备 |
| 2026-10-25 | [ninfer-v4-p14-performance-hardware-20261025.md](ninfer-v4-p14-performance-hardware-20261025.md) | P1—P4整包对照与整轮热点：实机结果 |
| 2026-10-25 | [ninfer-v4-gqa-t4-bc64-hardware-20261025.md](ninfer-v4-gqa-t4-bc64-hardware-20261025.md) | T4 GQA Bc64：数值与Graph通过，性能首筛未通过，配置关闭 |
| 2026-10-25 | [ninfer-v4-export-pipeline-prep-20261025.md](ninfer-v4-export-pipeline-prep-20261025.md) | 导出与 CPU 发布修复：实机对照工具与空账本冻结 |
| 2026-10-25 | [ninfer-v4-export-pipeline-20261025.md](ninfer-v4-export-pipeline-20261025.md) | 导出与 CPU 缓存发布串行阻塞：隔离修复与 CPU 验证 |
| 2026-10-24 | [ninfer-v4-sampled-q-resume-20261024.md](ninfer-v4-sampled-q-resume-20261024.md) | 随机 MTP 接续结果：修复完成，未形成稳定提速信号 |
| 2026-10-24 | [ninfer-v4-sampled-q-hwprep-20261024.md](ninfer-v4-sampled-q-hwprep-20261024.md) | 固定C1/W4/K3随机MTP：完整q与最小实机准备冻结 |
| 2026-10-24 | [ninfer-v4-sampled-q-hardware-20261024.md](ninfer-v4-sampled-q-hardware-20261024.md) | 随机MTP最小实机结果：q与状态通过，Chat对照因预算不足中止 |
| 2026-10-24 | [ninfer-v4-sampled-q-20261024.md](ninfer-v4-sampled-q-20261024.md) | 固定 C1/W4/K3 随机 MTP＋精确 q：CPU/BO 可行性完成 |
| 2026-10-24 | [ninfer-v4-q4-compact-t4-hardware-20261024.md](ninfer-v4-q4-compact-t4-hardware-20261024.md) | Q4 FFN 紧凑布局与五级预取：最小实机结果 |
| 2026-10-24 | [ninfer-v4-q4-compact-t4-20261024.md](ninfer-v4-q4-compact-t4-20261024.md) | Q4 FFN SwiGLU 紧凑 shared 布局与五级预取：候选准备交付 |
| 2026-10-24 | [ninfer-v4-post-w6-selection-20261024.md](ninfer-v4-post-w6-selection-20261024.md) | W6收尾后：结合V4原候选的下一方向评估 |
| 2026-10-24 | [ninfer-v4-post-sampled-selection-20261024.md](ninfer-v4-post-sampled-selection-20261024.md) | 随机 MTP 收尾与下一项准备：Q4 FFN 紧凑 shared 布局 |
| 2026-10-24 | [ninfer-v4-post-q4-selection-20261024.md](ninfer-v4-post-q4-selection-20261024.md) | Q4 方向收尾与下一实验：现有 W6 的完整 decode 边际收益 |
| 2026-10-24 | [ninfer-v4-post-k2-t05-selection-20261024.md](ninfer-v4-post-k2-t05-selection-20261024.md) | K2-T05收尾：下一项选择H1-T01同宽整包Lookup |
| 2026-10-24 | [ninfer-v4-post-h1-selection-20261024.md](ninfer-v4-post-h1-selection-20261024.md) | H1收尾与下一项选择：先验证现有W6扩宽 |
| 2026-10-24 | [ninfer-v4-performance-source-audit-20261024.md](ninfer-v4-performance-source-audit-20261024.md) | 当前 NInfer decode 源码复核：先分清已有机制与新增收益来源 |
| 2026-10-24 | [ninfer-v4-performance-retrospective-20261024.md](ninfer-v4-performance-retrospective-20261024.md) | NInfer性能改造复盘：计划选择和执行验证都需要纠正 |
| 2026-10-24 | [ninfer-v4-performance-reset-20261024.md](ninfer-v4-performance-reset-20261024.md) | NInfer性能复盘与下一项准备：先争取完整decode收益 |
| 2026-10-24 | [ninfer-v4-performance-primary-research-20261024.md](ninfer-v4-performance-primary-research-20261024.md) | NInfer后续性能方向：一手资料与源码核查（2026-10-24） |
| 2026-10-24 | [ninfer-v4-k2-t05-chat-remaining-20261024.md](ninfer-v4-k2-t05-chat-remaining-20261024.md) | K2-T05 Chat接续完成：4/4 PASS，性能收益不足以采用 |
| 2026-10-24 | [ninfer-v4-h3-w6-stage-a-20261024.md](ninfer-v4-h3-w6-stage-a-20261024.md) | H3-T01 Stage A：现有W6最小驱动、BO与CPU准备完成 |
| 2026-10-24 | [ninfer-v4-h3-w6-resume-20261024.md](ninfer-v4-h3-w6-resume-20261024.md) | W6/K5 接续实验：平均收益与稳定性边界 |
| 2026-10-24 | [ninfer-v4-h3-w6-hardware-20261024.md](ninfer-v4-h3-w6-hardware-20261024.md) | H3-T01 Stage A：实机窗口因驱动初始化错误停止 |
| 2026-10-24 | [ninfer-v4-h1-t01-20261024.md](ninfer-v4-h1-t01-20261024.md) | H1-T01：C1/W4请求内整包Lookup CPU实现与冻结 |
| 2026-10-24 | [ninfer-v4-h1-hardware-20261024.md](ninfer-v4-h1-hardware-20261024.md) | H1-T01最小实机：状态一致通过，未获得Lookup采用信号 |
| 2026-10-24 | [ninfer-v4-gqa-t4-bc64-20261024.md](ninfer-v4-gqa-t4-bc64-20261024.md) | T4长上下文GQA：可构建候选在新增spill门禁结束 |
| 2026-10-23 | [ninfer-v4-post-k2-selection-20261023.md](ninfer-v4-post-k2-selection-20261023.md) | K2收尾与下一项选择：GDN correction records |
| 2026-10-23 | [ninfer-v4-post-k1-selection-20261023.md](ninfer-v4-post-k1-selection-20261023.md) | K1收尾与下一项性能改造选择 |
| 2026-10-23 | [ninfer-v4-p4-hw-prep-20261023.md](ninfer-v4-p4-hw-prep-20261023.md) | P4最小实机驱动准备与验证账本 |
| 2026-10-23 | [ninfer-v4-p4-hardware-20261023.md](ninfer-v4-p4-hardware-20261023.md) | P4最小实机验证结果 |
| 2026-10-23 | [ninfer-v4-p4-chat-recheck-20261023.md](ninfer-v4-p4-chat-recheck-20261023.md) | P4最小验收收尾：身份登记修复与两项Chat补测 |
| 2026-10-23 | [ninfer-v4-p4-20261023.md](ninfer-v4-p4-20261023.md) | P4 隔离开发交付（2026-10-23） |
| 2026-10-23 | [ninfer-v4-p3-chat-recheck-20261023.md](ninfer-v4-p3-chat-recheck-20261023.md) | P3 Chat Completions 最小实机验收 |
| 2026-10-23 | [ninfer-v4-k2-t05-prefill-integration-20261023.md](ninfer-v4-k2-t05-prefill-integration-20261023.md) | K2-T05：T1024真实Prefill接入，CPU交付完成 |
| 2026-10-23 | [ninfer-v4-k2-t05-implementation-20261023.md](ninfer-v4-k2-t05-implementation-20261023.md) | K2-T05 CPU实现、BO构建与冻结回执 |
| 2026-10-23 | [ninfer-v4-k2-t05-hardware-20261023.md](ninfer-v4-k2-t05-hardware-20261023.md) | K2-T05最小实机筛选：T1024有整段信号，T512计时不合格 |
| 2026-10-23 | [ninfer-v4-k2-t05-full-prefill-prep-20261023.md](ninfer-v4-k2-t05-full-prefill-prep-20261023.md) | K2-T05 T1024：完整Prefill／Chat实机准备已冻结 |
| 2026-10-23 | [ninfer-v4-k2-t05-full-prefill-hardware-20261023.md](ninfer-v4-k2-t05-full-prefill-hardware-20261023.md) | K2-T05 T1024 完整 Prefill／Chat：诊断构建缺陷，窗口停止 |
| 2026-10-23 | [ninfer-v4-k2-selection-20261023.md](ninfer-v4-k2-selection-20261023.md) | C0收尾与下一项选择：SM89 gated RMSNorm小形状CTA实验 |
| 2026-10-23 | [ninfer-v4-k2-implementation-20261023.md](ninfer-v4-k2-implementation-20261023.md) | K2-T01 CPU实施与最小实机冻结 |
| 2026-10-23 | [ninfer-v4-k2-hardware-20261023.md](ninfer-v4-k2-hardware-20261023.md) | K2-T01最小实机筛选：数值与Graph通过，未出现稳定收益 |
| 2026-10-23 | [ninfer-v4-k1-implementation-20261023.md](ninfer-v4-k1-implementation-20261023.md) | K1-T01 correction Record/Fold：CPU候选与实机冻结 |
| 2026-10-23 | [ninfer-v4-k1-hardware-20261023.md](ninfer-v4-k1-hardware-20261023.md) | K1-T01 最小实机：数值通过，Graph见证失败，净收益未测量 |
| 2026-10-23 | [ninfer-v4-k1-graph-r2-20261023.md](ninfer-v4-k1-graph-r2-20261023.md) | K1-T01 Graph修复与计时补测：通过正确性，未取得净收益信号 |
| 2026-10-23 | [ninfer-v4-k0-20261023.md](ninfer-v4-k0-20261023.md) | V4 K0：最小归因与首项性能改造选择 |
| 2026-10-23 | [ninfer-v4-c0-ttft-pilot-20261023.md](ninfer-v4-c0-ttft-pilot-20261023.md) | C0最小实机补测：L2恢复正常，TTFT收益未证明 |
| 2026-10-23 | [ninfer-v4-c0-l2-preflight-20261023.md](ninfer-v4-c0-l2-preflight-20261023.md) | C0续轮预检拒绝：CPU定位、夹具修复与最小补测准备 |
| 2026-10-23 | [ninfer-v4-c0-hw-prep-20261023.md](ninfer-v4-c0-hw-prep-20261023.md) | C0最小实机驱动与账本准备结果 |
| 2026-10-23 | [ninfer-v4-c0-hardware-20261023.md](ninfer-v4-c0-hardware-20261023.md) | C0最小实机验证结果 |
| 2026-10-23 | [ninfer-v4-c0-hardware-20261023-r2.md](ninfer-v4-c0-hardware-20261023-r2.md) | C0 r2最小实机补测结论 |
| 2026-10-23 | [ninfer-v4-c0-20261023.md](ninfer-v4-c0-20261023.md) | C0-T01 CPU补丁与BO闭合结果 |
| 2026-10-22 | [ninfer-v4-p3-hardware-20261022.md](ninfer-v4-p3-hardware-20261022.md) | P3 Chat Completions 最小实机验收 |
| 2026-10-22 | [ninfer-v4-p3-driver-20261022.md](ninfer-v4-p3-driver-20261022.md) | P3 实机驱动准备与最小窗口 |
| 2026-10-22 | [ninfer-v4-p3-chat-repair-20261022.md](ninfer-v4-p3-chat-repair-20261022.md) | P3 Chat Completions 修补与离线验证 |
| 2026-10-22 | [ninfer-v4-p3-20261022.md](ninfer-v4-p3-20261022.md) | P3 隔离集成：small-T MMA 与三协议增量工具流 |
| 2026-10-22 | [ninfer-v4-p2-observation-driver-20261022.md](ninfer-v4-p2-observation-driver-20261022.md) | P2 请求/job 导出关联与实机驱动交付 |
| 2026-10-22 | [ninfer-v4-p2-http-remaining-20261022.md](ninfer-v4-p2-http-remaining-20261022.md) | P2 剩余 HTTP 验证：C1 关键功能通过，取消采集器停测，现网已恢复 |
| 2026-10-22 | [ninfer-v4-p2-hardware-20261022.md](ninfer-v4-p2-hardware-20261022.md) | P2 最小实机验收：native 通过，HTTP 关联驱动停测，现网已恢复 |
| 2026-10-22 | [ninfer-v4-p2-c3-final-20261022.md](ninfer-v4-p2-c3-final-20261022.md) | P2 最小功能验收通过：C3 七项完成，原服务已恢复 |
| 2026-10-22 | [ninfer-v4-p2-20261022.md](ninfer-v4-p2-20261022.md) | P2 隔离开发交付：异步 export、多 prefill 与故障生命周期 |
| 2026-10-22 | [ninfer-v4-p1-hardware-20261022.md](ninfer-v4-p1-hardware-20261022.md) | P1 最小实机验证与验收结论 |
| 2026-10-22 | [ninfer-v4-p1-followup-20261022.md](ninfer-v4-p1-followup-20261022.md) | P1 追加补证与最终验收结论 |
| 2026-10-22 | [ninfer-v4-p1-contracts-20261022.md](ninfer-v4-p1-contracts-20261022.md) | P1 观测、缓存和故障合同补证 |
| 2026-10-22 | [ninfer-v4-p1-20261022.md](ninfer-v4-p1-20261022.md) | P1 首个可构建补丁与验证结果 |
| 2026-10-21 | [ninfer-v4-p0-audit-20261021.md](ninfer-v4-p0-audit-20261021.md) | V4 P0：B29 / BO / P6 身份与证据审计 |
| 2026-10-21 | [ninfer-v4-bo-build-20261021.md](ninfer-v4-bo-build-20261021.md) | BO 可复现构建与 P0 前端资格结果 |

日期取自文件名，文件名没有日期时取入库日期。
