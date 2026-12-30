# 本地实施进度

2026-12-30，feature/migrate-seedance-provider，基线 f7f1f5d。按维护者最新指示将 vision 复核改为 zhenzhen/gm-4-hydrogen，默认仍为 manual。Neon 只保留原先实测记录。此轮未调用真实服务、未修改生产安装、未提交或发布。

- 1.1–1.2 统一凭据、工具与恢复枚举。原双密钥与旧默认值的失败用例已转为单密钥优先级和 stdio 发现回归。
- 2.1–2.2 上传、分析、复核使用有序链接。复用原任务、分析与复核记录，签名不用于冻结或缓存身份。
- 3.1–3.2 五款静态模型按预处理画布分档。以本地 refs/contracts 的四种静态请求 Schema 对照五款型号各五组尺寸，25 个合法请求通过，25 个超长提示词被拒。仓库测试使用脱敏样例，不依赖私有目录。
- 4.1–4.2 模拟超时回执、失效链接、混合旧任务及跨画布恢复。复现并修复 T8 非方图历史分析因补边变化被拒，以及 2.5 → 2.6 旧链继续迁移的问题。用本地 v0.1.13 标签源码、当前源码、原标签源码依次运行 tests/fixtures/upgrade_probe.py，复用开发依赖和伪密钥。阶段产物数为 1、1、2，累计模拟提交始终为 2。原凭据样例和首图摘要保持一致。仅验证任务兼容，未执行安装器。
- 5.1–5.2 已同步接口文档、工作流、手册与消费端指引。受影响的 17 个测试模块按组运行 python -m pytest -q -rs，108 + 154 + 145 + 121 = 528 项通过，Windows 跳过 1 项 POSIX 权限测试。手册入口测试在并行隐藏进程中一次 stderr 解码失败，单独及原组在普通调用下复验通过。Ruff 检查及 Python 格式检查、mypy src、文档检查、秘密检查、手册 main 离线检查及 10 份主规范严格校验通过。三个历史接口文档中原有的 Python 示例未重排。

本地结论只覆盖离线契约、模拟链路和历史记录兼容性。真实五款成图、复杂视觉复核、线上额度及质量未测试。待维护者授权提交后再进行正式提交范围评审和归档。

## 第六阶段 · 2026-12-30

已在原功能分支完成 6.1–6.5，保留原独立核验记录。新增 35 个参数化测试用例，均使用临时工作区、合成素材和模拟响应。

- 6.1 · C1。原反例经 MCP 补绑后出现第二次绘图 POST。server.py 在补绑时保存成功标记。tests/test_provider.py 的 test_reconciled_success_survives_restart 覆盖重启后终态矛盾、普通轮询对照和排队转成功，各仅一次绘图 POST。
- 6.2 · C2。design.py、recovery.py 和 workflow_v2.py 共用 NB3 低价版精简提示词。tests/test_adaptation.py 的 test_actual_generation_prompt、test_lowprice_analysis_cost_boundary、test_lowprice_exact_prompt_limit_and_receipt 覆盖原先被拦的最简、自动分析和品牌样例，另验 5000 与 5001 字符、上传前拒绝、分析后拒绝及沿冻结回执恢复。独立以本地 OpenAPI 复核五款实际组装请求（图片字段替换为脱敏链接），均通过且超限对照被拒。790×857 最简样例低价 NB3 从 7485 降至 1279 字符，其余四款未变，五张模拟成品均还原原尺寸。
- 6.3 · C3。原反例误填旧号时仍发出查询。server.py 和 receipts.py 复用本地回执检查。tests/test_provider.py 的 test_reconcile_rejects_other_local_receipts 验证旧号、其他操作和历史号码在外发前拒绝，正确新号可补绑，已有产物不变。另以临时 Journal 核对同一操作的共享引用可通过。
- 6.4 · W1、W2。provider.py 分步读取响应并在写入前检查本次传图链接。tests/test_provider.py 的 test_partial_receipt_reuses_header 和 test_upload_echo_never_persisted 覆盖原先丢号的中途超时、完整 504、缺号和冲突号，及分析与复核中的明文、转义斜杠、Unicode 回显和正常输入。原先未拦截的四个转义样例已拒绝，复核失败仍保留成图。
- 6.5 · 依 tasks.md 执行七模块离线 pytest，430 项通过。补充运行 test_consumer_guide、test_optional_limits 和 test_operational_limits，23 项通过。Ruff 检查及格式、mypy src、手册 main 离线检查通过。同步三份接口说明、工作流和两份消费端使用指南。历史外部材料未在线复查。

本轮没有调用真实供应商或验证线上费用、画质和实际 Host，未修改生产安装或提交。正式 Git 范围评审、主规范同步与归档仍待后续授权。

补充核对。Spec Superflow 四份规划校验通过，Revision 3 共 15 项实施任务完成。OpenSpec 对四份文件的相同内容隔离副本执行严格校验通过。本次专用 .cache/seedance-stage6 和临时严格校验目录已清理。

### 第六阶段复核后局部修复 · 2026-12-30

按 worktree-r3.md 重开并完成 6.2、6.4、6.5。沿用 Revision 3，保留原核验记录。

- 6.2。design.py、recovery.py、workflow_v2.py 复用已有分析结果估算提示词长度。tests/test_analysis_recovery.py 中 test_lowprice_partial_analysis_budget 覆盖文案缓存、场景缓存、首次文案分析及各自的正常对照。修复前多发一次分析，修复后任一缓存已足够判定超限时零上传、零新增分析、零绘图。首次文案已超限则不再请求场景。test_lowprice_cached_text_minimum_scene 覆盖场景最少一个字符的边界，5000 字符可成图，5001 字符提前停止。使用 MockTransport 另复验原 34 框样例，已知最短提示词 5218 字符，预检和执行均拦截，缓存命中时 HTTP 记录为空。
- 6.4。diagnostics.py 在错误信息脱敏前统一 JSON 斜杠表示。tests/test_provider.py 的 test_upload_echo_never_persisted 增加 HTTP 400 分析与复核对照。修复前四个转义回显样例残留签名，修复后明文及转义回显均省略，保留 HTTP 状态、诊断编号、错误码和无敏感内容的正常消息。已有成图仍可人工复核。
- 6.5。本次新增 16 个参数化用例。执行下列定向离线命令，退出码 0，80 项通过，235 项未选。Ruff 检查、格式、mypy src 和 Spec Superflow 规划校验通过。同步 docs/WORKFLOW.md 和 docs/API-ENDPOINT-GEMINILLM.md。本次专用临时目录已清理。未连接真实供应商、未改生产安装或提交，未重复执行整套测试。正式提交范围评审及归档仍待后续安排。

```powershell
uv run --offline --no-sync python -m pytest -q -p no:cacheprovider --tb=short tests/test_provider.py tests/test_analysis_recovery.py tests/test_adaptation.py tests/test_consumer_guide.py -k "lowprice or nb_preflight or actual_generation_prompt or upload_echo or diagnostics or http_error or chat_upload or reconcile or partial_receipt or model_limits or vision_review or unknown_resolution or graph_restart_unknown or uncorrected_copy or global_replacements or verified_transcription or consumer_entries or valid_scene_with_stale or success_clears_active"
```

### W2 签名回显修复与定向复验 · 2026-12-30

按 worktree-r3b.md 仅重开并完成 6.4 和 6.5，沿用 Revision 3。

- 6.4。tests/test_provider.py 的 test_upload_echo_never_persisted 新增 unicode_scheme，覆盖分析和自动复核的 HTTP 200 与 400。用 json.loads 核对同时转义冒号和斜杠后内容等价。修复前两个 400 样例均在本地错误文件中保留虚构签名，两个 200 对照通过。diagnostics.py 在现有脱敏前还原嵌入 JSON 中的 ASCII 转义和斜杠，四项均通过。普通错误消息、状态和诊断编号仍可用，传图请求未改。另用本地函数检查 64 种链接表示及 4 个普通消息对照，通过。
- 6.5。下列定向命令退出码 0，85 项通过，234 项未选，耗时 56.73 秒。Ruff 检查及格式、mypy src、聚焦秘密扫描、git diff --check 通过。现有 docs/API-ENDPOINT-GEMINILLM.md 的错误处理指引仍适用。临时数据已清理。本次仅离线模拟，未运行全量回归，未请求真实供应商、改动生产安装或提交。正式评审、主规范同步及归档尚未执行。

```powershell
uv run --offline --no-sync python -m pytest -q -p no:cacheprovider --tb=short tests/test_provider.py tests/test_analysis_recovery.py tests/test_adaptation.py tests/test_consumer_guide.py -k "lowprice or nb_preflight or actual_generation_prompt or upload_echo or redacted_failure or diagnostics or http_error or chat_upload or reconcile or partial_receipt or model_limits or vision_review or unknown_resolution or graph_restart_unknown or uncorrected_copy or global_replacements or verified_transcription or consumer_entries or valid_scene_with_stale or success_clears_active"
```

## 本地归档 · 2026-12-30

按首次执行基线 f7f1f5d 至 01f4d38 完成[正式评审](.superpowers/sdd/reviews/final.md)，结论为 pass。[seedance-provider 主规范](../../specs/seedance-provider/spec.md) 新增 4 项需求和 18 个场景，内容与增量一致。增量未指定 Purpose，沿用 Spec Superflow 默认说明。

在 01f4d38 的干净临时工作树运行 workflow complete。离线缓存缺少 mypy 安装包，临时环境复用开发依赖，离线安装该提交的项目，核对源码路径和 Windows 适用的 97 项锁定版本一致。11 个相关模块 511 项通过，耗时 365.53 秒，退出 0。命令见本目录 .spec-superflow.yaml 的 test_result。工作流结论 verified，状态 closing。仅完成本地归档，保留功能分支。未请求真实供应商、修改生产安装、推送、合并或发布。
