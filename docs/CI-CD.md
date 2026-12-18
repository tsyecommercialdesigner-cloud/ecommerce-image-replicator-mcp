# 分层 CI 与受控发布

## 当前约定

[A、B、C 已生效](../openspec/specs/engineering-practices/guide.md#分层持续集成与安全强制升级工程规范)。合并前按目标分支选层，沿用双模式升级和独立发布入口。

| 事件 | 实际检查 |
| --- | --- |
| 功能分支、dev、main 或标签推送 | 无 CI、CD |
| PR 创建、重开、更新或队列候选面向 dev | Windows 单元和组件 |
| 同类候选面向 main | Windows 与 Linux 契约和集成，常规范围包含干净工具链安装 |
| 正式发布授权 | main 手动调度，端到端和独立全量回归 |

两分支的 GitHub Actions 必需检查均为 `quality`。每个平台的两类结果独立计数，空套件、整类跳过、失败、取消、缺平台和过期结果都阻止合入。第二层不安装额外工具链。第三层常规集成在空目录核对 setup-uv 来源、uv 0.12.23、受管 CPython 3.12.14、实际基础解释器和锁定依赖，实跑 stdio。使用假配置，不请求供应商。远端生效情况另验。

发布入口在 Windows 逐一从 v0.1.7、v0.1.8、v0.1.9、v0.1.10、v0.1.11 升级至指定提交声明的版本并回滚。模拟发行只用于隔离副本。发布作业只接收同批已验证的冻结产物，缺失或摘要不符立即停止。

## 本地复现与结果

手册按六项操作核对内容，客户端配置分别解析 TOML、JSON 和 YAML。维护命令用 PowerShell。README 中的命令同样只解析语法，不执行示例。缺少有效验证器或无法识别示例时回到本层常规范围。

发行作业、完整提交、附件字节及摘要、实测及未验范围存入 `docs/releases/`，按正式发行证据核对。手册保留固定入口、操作和限制。

锁定开发环境后运行 `uv run --no-sync python scripts/check.py`（默认 dev），或追加 `--level main`、`--level release`。本地 release 不创建标签或发布。开发层覆盖单元和组件，主分支层覆盖契约及隔离 stdio 集成。全量入口独立收集全部测试。CI 计划日志给出事件、基线、目标 SHA、PR 头、理由和链接，平台报告记录测试数、命令、退出码及耗时。空套件、全部跳过或检查取消都不能满足门禁。

Windows 的 main 常规集成检查包含 `test_git_rollback_preserves_existing_data`，在临时 Git 仓库实际切回原提交并核对保留文件。该用例替代了包安装和协议探针，四个正式起点的完整升级回滚演练仍由发布层执行。

在上述命令后追加 `--scope docs` 可复验文档范围。仅候选对目标基线的完整非空差异限于根 README.md、MANUAL.md 且说明内容可验证时裁剪。删除、改名两端、可执行用途、混改及不明差异均按本层常规范围处理。保留手册和秘密检查。第二层验证路径、示例、命令语法与模板，第三层验证契约、相对链接及隔离入口的成功和拒绝路径。第四层忽略裁剪。

## 合并关系核对

放行前在维护副本执行 `python scripts/verify_release.py --branch main --before-merge --run <候选运行编号>`，目标为 dev 时改用 `--branch dev`。使用可读取该仓库 PR、引用和 Actions 产物的现有授权（脚本读取 `GH_TOKEN`）。核对输出的 PR 号或队列成员与本次操作相符。此命令只读当前基线、开放 PR 源头与合并候选，或队列组头与有序父链，并核实检查作业。无法确认时暂停合并，检查读取权限，按需刷新 PR 或重新入队。CI 的 `--confirm` 仅核对事件和检出。合入后改用下述 `--target`，后续分支前移不会推翻历史核验。

维护者与 Agent 对当前候选评审，核对指定仓库 GitHub Actions 的 `ci.yml` 和 `quality`，不要求外部批准。源、基线或队列组成变化时刷新候选或重新入队，重跑旧事件无效。现有保护要求他人审批时先报告冲突。另获配置授权并核实失败及成功候选后才切换远端规则。

- 普通 PR 例，基线 B、源 S 的候选 C 通过，合并结果 M 的父提交也为 B、S。核对已合并 PR 号、M 与源码树、工具链、依赖锁和构建入参。C 与 M 的 SHA 可以不同。
- 队列例，从 B 依次合并 S1、S2。以组头运行和有序源列表核对实际第一父链 B → M1 → M2 及每个成员的合入记录。组重排、无法证明成员或非预期拓扑时停止，不复用普通 PR 结果。
- 在安装了 Python 的维护副本用只读参数 `python scripts/verify_release.py --branch main --target <合入完整SHA> --run <候选运行编号>` 核对，dev 同理。计划随 CI 报告保存，平台作业名带同一摘要。首次取证缺失时经 PR 重验。正式记录保存计划后无需临时报告。合入只表示候选已验收，不直接发布。

## 第四层与恢复

只有新建发行的当前运行和当前尝试仍在执行时，才可在所有必需验证作业成功后先核对本批附件。原草稿续发、外部复核、安装、升级和手册回填均要求原发布尝试已成功。失败、取消或尚无最终结论时停止，后续重跑成功也不能替代原结论。

首次取证使用当前验证尝试。草稿续发、正式附件复核、手册回填、首装和两种升级均按证据中各自的 `run_id` 和 `attempt` 查询原尝试及其作业。例如第 3 次已冻结，随后第 4 次重跑，仍只核实第 3 次。原作业缺失、失败或与提交、附件不符时停止，不借用第 4 次结果。格式 1 的字节规则与早期版本的例外范围不变。

仅在官方仓库的 main 手动运行 Release。提供 tag、target_sha（完整提交）与 candidate_run_id（第三层已合并 PR 或队列的运行编号），先确认环境 release 仅允许 main 且需要授权。`create_draft` 与 `publish` 互斥，默认都关闭，仅做只读验收。已获草稿授权时选 `create_draft`，已获公开授权时选 `publish`。首次验收必须通过 `release-quality` 才能进入受保护的写入作业。只读计划查版本、锁、历史、标签和 quality。validate 执行全套 Windows/Linux、依赖审计、覆盖率及 Windows 历史升级。Linux 构建一次，两平台按相同 artifact ID 下载校验、空缓存安装并从源码外探测。受保护作业仅运行调度提交的发布脚本，拥有 contents 写和 actions 读权限。

首装、两种升级和回填均按独立取得的目标标签及完整提交选择规则。版本按数字比较，缺证时停止，不降级尝试。可作为升级起点的版本仍须另列在 `KNOWN`。原记录回滚不依赖在线查询。

| 目标 | 所需发行依据 |
| --- | --- |
| v0.1.7、v0.1.8、v0.1.9 | 已登记的标签与完整提交配对、官方非草稿且非预发布的 Release、标签实际指向。无需新版附件或作业字段 |
| v0.1.10 | 原格式 1，目标 main 推送的 quality、对应包清单的发布验证作业及原附件 |
| v0.1.11 及后续版本 | 格式 2，第三层合并候选及实际合入关系、第四层各作业、同批包及摘要 |

v0.1.10 的 release-evidence.json 格式 1 保存 repository、tag、version、target、artifact_id、packages、manifest_sha256、main 和 release。各次验证记录 workflow、event、run_id、attempt、sha、job_id、job。main 绑定目标，release 绑定流程定义，成功作业名为 “validate / verify 目标SHA 清单摘要”。包列表按名称升序，字段 name、size、sha256，键排序的紧凑 UTF-8 JSON 无末尾换行，取 SHA-256。证据自身由附件摘要独立核对。

新版格式 2 保留顶层版本、完整目标、包清单和摘要。candidate 替换 main，保存计划与第三层实际作业。release 分开记录调度定义提交及针对目标的全量、构建、安装和汇总作业。按仓库、事件、工作流、运行、尝试及作业 ID 核实。发布前只要求对应的验收作业完成，运行结束后另核最终状态。验证附件自身摘要不加入包清单。

草稿续发只选 `publish`，不重复运行第四层，在受保护作业内核验原草稿的完整证据。使用相同三个参数，并在 draft_id 填入原草稿数字 ID（首次留空）。仅有推送权限的作业能[完整列出草稿](https://docs.github.com/en/rest/releases/releases#list-releases)，在受保护环境按 ID 再核对唯一草稿。获得公开授权后才选 publish。重读原验证尝试、草稿说明及同批冻结包，禁止重建或覆盖。冻结包过期或草稿不完整时暂停，保留原件并核对冲突，另经授权从已确认目标重新构建并重验第四层。公开状态不明时先只读查标签、Release 和全部附件，禁止直接重试。已公开内容只允许后续修正版处理。公开后复核非草稿、非预发布、目标、附件和最终运行状态，记录续发运行与原验证运行。

公开后优先单独回填手册。只有两个 PR 的差异都局限于已核验的手册发布事实时才按单手册路径处理。涉及操作变化、模板迁移或其他文件时按实际范围复验。候选阶段保留上一正式版入口，发布记录和 README 另行更新。回填不再发布。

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
