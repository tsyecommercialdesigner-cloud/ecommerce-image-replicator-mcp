# 分层 CI 与受控发布

## 当前约定

[A、B、C 已生效](../openspec/specs/engineering-practices/guide.md#分层持续集成与安全强制升级工程规范)。A 要求首装和升级核对目标 main 推送的 GitHub Actions quality 和同提交的发布全量验收。B 保持默认安全升级与显式强制共用发布检查。C 仅在非空完整差异全部属于根 README.md、MANUAL.md 且验证器可用时裁剪，仍执行文档、秘密和门禁检查。同树不同 SHA 不能代替当前提交的结果。远端配置以当次实际核验为准。

发布入口在 Windows 逐一从 v0.1.7、v0.1.8、v0.1.9、v0.1.10 升级至指定提交声明的版本并回滚。模拟发行只用于隔离副本。发布作业只接收同批已验证的冻结产物，缺失或摘要不符立即停止。

功能分支经评审向 dev 提 PR，不创建常规 CI。dev 推送只跑单元和组件，失败暂停推进。main 的 PR、适用合并队列及合入推送分别验证契约与集成，必需检查为指定来源的 `quality`。保持单人维护和 Agent 评审，不要求外部批准，不绕过门禁。全量验收和 CD 仅走授权发布入口。

| 入口 | 迁移与核对 |
|---|---|
| ci.yml | 取消 `delivery-docs` 标签分流和 full、reuse、confirm 路径。dev 不等待旧 PR 作业，main 先验证失败和修复再启用 quality |
| validate.yml | 从分支完整验收改为 release.yml 专用只读验收。旧 release-candidate 与 verified-release 不再供新流程消费 |
| release.yml | 从同批次验证读取冻结产物，不再按 main 运行下载旧候选。检查定义提交、目标提交、双重证据与资产 |

先确认 dev 不再依赖旧 PR 检查。首个迁移 PR 遵守实际保护，需要过渡时让旧 CI gate 汇总同一验证结果。核对远端质量门禁后才移除兼容检查。迁移失败暂停合入，用受审 PR 恢复可用工作流并按授权恢复配套规则，禁止直接解除保护放行。

## 本地复现与结果

锁定开发环境后运行 `uv run --no-sync python scripts/check.py`（默认 dev），或追加 `--level main`、`--level release`。本地 release 不创建标签或发布。开发层覆盖单元和组件，主分支层覆盖契约及隔离 stdio 集成。全量入口独立收集全部测试。CI 计划日志给出事件、基线、目标 SHA、PR 头、理由和链接，平台报告记录测试数、命令、退出码及耗时。空套件、全部跳过或检查取消都不能满足门禁。

Windows 的 main 常规集成检查包含 `test_git_rollback_preserves_existing_data`，在临时 Git 仓库实际切回原提交并核对保留文件。该用例替代了包安装和协议探针，四个正式起点的完整升级回滚演练仍由发布层执行。

仅完整差异全部属于根 README.md、MANUAL.md 且校验器有效时才用 `--scope docs`。以合并候选和基线或推送前后两端为准，删除与改名旧路径同样参与判断。缺基线或混改使用当前层常规范围，目标 SHA 不明直接失败。发布层忽略裁剪。PR 评审须看当前 dev 提交的集成结果，禁止功能分支直入 main。队列、候选与推送各自核验。

## 第四层与恢复

仅在官方仓库的 main 手动运行 Release。提供 tag、target_sha（完整提交）与 main_run_id（同提交 push 的 CI），先确认环境 release 仅允许 main 且需要授权。publish 默认关闭。只读计划查版本、锁、历史、标签和 quality。validate 执行全套 Windows/Linux、依赖审计、覆盖率及 Windows 历史升级。Linux 构建一次，两平台按相同 artifact ID 下载校验、空缓存安装并从源码外探测。受保护作业仅运行调度提交的发布脚本，拥有 contents 写和 actions 读权限。

release-evidence.json 格式 1 保存 repository、tag、version、target、artifact_id、packages、manifest_sha256、main 和 release。各次验证记录 workflow、event、run_id、attempt、sha、job_id、job。main 绑定目标，release 绑定流程定义，成功作业名为 “validate / verify 目标SHA 清单摘要”。包列表按名称升序，字段 name、size、sha256，键排序的紧凑 UTF-8 JSON 无末尾换行，取 SHA-256。证据自身由附件摘要独立核对。

草稿续发用相同三个参数，并在 draft_id 填入原草稿数字 ID（首次留空）。仅有推送权限的作业能[完整列出草稿](https://docs.github.com/en/rest/releases/releases#list-releases)，在受保护环境按 ID 再核对唯一草稿。获得公开授权后才选 publish。重读原验证尝试、草稿说明及同批冻结包，禁止重建或覆盖。冻结包过期或草稿不完整时暂停，保留原件并核对冲突，另经授权安排新批次。公开状态不明时先只读查标签、Release 和全部附件，禁止直接重试。已公开内容只允许后续修正版处理。

## 历史记录 · main验收、产物复用与分支同步实测

以下提交标识是2026-11-14本轮操作的验收快照，后续文档合并会产生新的分支提交。

### 完整验收与候选

[PR #24](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/pull/24)最终dev提交为`2f9ad6cfeb13cd008852a9f47534e362eaae3668`。[完整验收43552531876](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/actions/runs/43552531876)的Windows/Linux质量、文档、依赖审计、构建、wheel/sdist隔离安装及stdio检查通过，Windows升级/回滚保留验证通过，CI gate成功；对应提交已完成Agent评审。

首次候选记录因构建辅助文件.gitignore混入清单而失败，失败运行没有可发布候选。[修复PR #25](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/pull/25)先经feature→dev合入，再让PR #24针对新head完整重验；候选白名单没有放宽。候选记录使用受验Python环境，未借用系统默认Python版本。

真实候选release-candidate-1包含两个包和candidate.json；已下载并核验归档摘要、文件白名单、PR/head/run/attempt、锁文件摘要及环境：Python：3.12.15，uv：0.12.23。候选source_commit为测试合并提交`526d9ac40d954b722b297b9fca2f44fbd5ba4fb8`，完整tree为`70beafeee156678140175dd9e445494723988254`。Linux锁摘要使用Git中的LF字节，不能拿Windows本地CRLF检出字节直接比较。

| 候选文件 | SHA256 |
|---|---|
| ecommerce_image_replicator_mcp-0.1.7-py3-none-any.whl | `5d0c658be2113582f6e8b9f2a2a6e7160adaccbeaffa773dbcfcb22c6233081a` |
| ecommerce_image_replicator_mcp-0.1.7.tar.gz | `831a3040b4b316dfdde50d07dbdf64be1425b59c7ea82fc15542d859e39f01cd` |

### main按差异确认及原字节复用

PR #24正常合入main提交`64df686011949ba3f1029778f58d66c46743a693`。[main确认43552873229](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/actions/runs/43552873229)的plan实际输出mode=reuse；confirm与CI gate成功，full及scoped跳过，未重复构建或完整测试。

下载verified-release-1后再次校验：wheel、sdist及candidate.json与PR候选逐字节一致；confirmation.json绑定实际main提交、tree、main运行ID/attempt及候选清单摘要；SOURCE_COMMIT与SHA256SUMS一致。此结论基于实际文件和来源校验，不以缓存命中或跳过任务作为复用证据。

这些0.1.7版本文件仅为CI候选，不是新的正式发布，也不替换原v0.1.7附件。产物保留期为30天，过期后不得把本段历史验收当作仍可下载或可直接发布的证明；未来发布必须重新核对目标、版本、候选可用性和授权。

### 取消保护与dev同步

最初远端dev快进被GH006拒绝，原因是要求通过PR修改。随后用户明确授权取消分支保护：本机gh删除main/dev保护并读回，两分支protected=false。当前远端不强制PR/CI或批准人数；工作流与人工执行流程仍遵循feature→dev→main和Agent评审，没有将独立他人批准设为前置条件。

[同步PR #26](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/pull/26)的feature分支从远端dev创建，再快进到已验收main；changedFiles=0，仅同步历史。[同步CI43553414159](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/actions/runs/43553414159)的scoped及CI gate成功，full跳过，Agent评审后正常合并。

同步后dev为`5fc22035f5e01011ddc85fbf0e6e04de78a787a4`，main为`64df686011949ba3f1029778f58d66c46743a693`，完整tree均为`70beafeee156678140175dd9e445494723988254`。本地分别与对应远端分支一致；允许SHA不同但文件内容一致。dev合入没有重复push CI。

### 未发布范围与证据

本轮未调度Release工作流、未触发CD、未创建或更新正式发布/草稿；操作前后全部标签、Release及附件标识和摘要一致。真实供应商请求为0；既有密钥、业务工作区、任务记录、成功图及无关本地文件未修改。实际受控CD仍未在线验证，不因main确认成功而声称发布已验收。

必要本地证据保存在被忽略的.cache中：pr24-candidate-validation.json、pr24-reuse-validation.json、main-rollout-delivery-result.json、dev-sync-delivery-result.json。可共享的长期追溯入口为上述GitHub PR、Agent评审与Actions运行；本地证据不随Git交付，Actions附件遵循保留期限。
