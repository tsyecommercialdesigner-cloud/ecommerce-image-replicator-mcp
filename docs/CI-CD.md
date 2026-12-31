# 分层 CI 与受控发布

## 当前约定

[A、B、C 已生效](../openspec/specs/engineering-practices/guide.md#分层持续集成与安全强制升级工程规范)。合并前按目标分支选层，沿用双模式升级和独立发布入口。

| 事件 | 实际检查 |
| --- | --- |
| 功能分支、dev、main 或标签推送 | 无 CI、CD |
| PR 创建、重开、更新或队列候选面向 dev | Windows 单元和组件 |
| 同类候选面向 main | Windows 与 Linux 契约和集成，常规范围包含干净工具链安装 |
| 独立验收授权 | main 手动调度，端到端和独立全量回归 |

两分支的 GitHub Actions 必需检查均为 `quality`。每个平台的两类结果独立计数，空套件、整类跳过、失败、取消、缺平台和过期结果都阻止合入。第二层不安装额外工具链。第三层常规集成在空目录核对 setup-uv 来源、uv 0.12.23、受管 CPython 3.12.14、实际基础解释器和锁定依赖，实跑 stdio。使用假配置，不请求供应商。远端生效情况另验。

Windows 发布验收从 v0.1.7 至 v0.1.15 的九个 Git 正式版、前两版真实受管包和同版包演练升级与回滚。模拟发行只用于隔离副本。发布作业只接收同批已验证的冻结产物，缺失或摘要不符立即停止。

## 本地复现与结果

第一层按差异选择相关用例。已有锁定环境可用 PowerShell 调用 `./scripts/ci/dev.ps1` 或 `./scripts/ci/main.ps1` 复现本层检查。每次用独立临时报告，按平台和类别扣除跳过项并列明原因。运行编号、尝试号或平台不匹配时停止。本地结果不授予合并资格。

手册按六项操作核对内容，客户端配置分别解析 TOML、JSON 和 YAML。维护命令用 PowerShell。README 中的命令同样只解析语法，不执行示例。缺少有效验证器或无法识别示例时回到本层常规范围。

发行作业、完整提交、附件字节及摘要、实测及未验范围存入 `docs/releases/`，按正式发行证据核对。手册保留固定入口、操作和限制。

锁定开发环境后运行 `uv run --no-sync python scripts/check.py`（默认 dev），或追加 `--level main`、`--level release`。本地 release 不创建标签或发布。开发层覆盖单元和组件，主分支层覆盖契约及隔离 stdio 集成。全量入口独立收集全部测试。CI 计划日志给出事件、基线、目标 SHA、PR 头、理由和链接，平台报告记录测试数、命令、退出码及耗时。空套件、全部跳过或检查取消都不能满足门禁。

Windows 的 main 常规集成检查包含 `test_git_rollback_preserves_existing_data`，在临时 Git 仓库实际切回原提交并核对保留文件。该用例替代了包安装和协议探针，六个正式起点的完整升级回滚演练仍由发布层执行。

在上述命令后追加 `--scope docs` 可复验文档范围。仅候选对目标基线的完整非空差异限于根 README.md、MANUAL.md 且说明内容可验证时裁剪。删除、改名两端、可执行用途、混改及不明差异均按本层常规范围处理。保留手册和秘密检查。第二层验证路径、示例、命令语法与模板，第三层验证契约、相对链接及隔离入口的成功和拒绝路径。第四层忽略裁剪。

## 合并关系核对

本地规则文件要求普通合并、零外部审批和严格的 GitHub Actions `quality`（应用 15368）。本次适配前实查 dev、main 均为经典分支保护，已要求 PR 与此检查并约束管理员，严格更新检查未启用。远端 Rulesets 迁移单独授权，先核对真实失败和成功候选，逐分支确认新规则生效，避免保护空窗。配置文件不能证明线上状态。

本地开发默认使用 uv 0.14.0。CI、构建及 Windows 运行材料沿用验证过的 uv 0.12.23。历史证据按发行时的构建输入读取，禁止直接批量替换版本号。

第三层普通 PR 的 plan 作业在项目脚本之前从事件和实际检出生成 `pr-candidate-v1-<run_id>-<attempt>`，其中 `candidate.json` 的 `head` 是 dev 源提交，`candidate` 是临时合并提交。项目计划 `candidate-<attempt>` 的 `sources[0]` 和 `head` 分别与其对应。核验运行、原件 ID 与 ZIP 摘要、PR、父提交和三者的文件树。允许实际普通合并产生不同提交 ID。作业、步骤和时间另行核实，运行标题和关联列表只作提示。队列按有序父链独立核对，新候选另验最后一个 dev 源提交的文件树。

新候选缺少唯一可验证的原件时停止，过期后需通过新 PR 重新取得合入前证据。受控发布将原件内容、附件编号和摘要随项目计划冻结在格式 3 的候选记录内。恢复或回放时核对已冻结的原尝试，不要求临时原件仍在线。v0.1.13 及以前仍按当时的格式 0–3 读取。

只授权发 PR 时停在报告当前检查结果。日常获准合并后默认停在 dev 只读复核，可积累多项功能。获准批量推进时按完整差异评审 dev → main。连续授权逐层核验，范围扩大时停止。普通合并仅允许 merge，零外部批准且不可绕过。规则导入、发布验收和发布写入均须有各自授权。

普通 PR 的原运行 `head_branch` 须与该 PR 的 `head.ref` 一致，即使提交相同也不能借用其他分支的结果。进入 main 还须确认来自本仓库 dev。合并队列按队列引用和有序父链核对。候选摘要包含 `scope`。核对每个适用平台的 `Run selected PR tests`，常规 main 候选还须通过双平台干净安装。纯文档候选可以跳过该安装，仍须完成本层测试。

合入前记录运行编号与尝试号，合入后在核验命令加 `--attempt <原尝试号>`。以合入前已完成的 quality 和实际双亲为准，禁止用事后重跑补证。

放行前在维护副本执行 `python scripts/verify_release.py --branch main --before-merge --run <候选运行编号>`，目标为 dev 时改用 `--branch dev`。使用可读取该仓库 PR、引用和 Actions 产物的现有授权（脚本读取 `GH_TOKEN`）。核对输出的 PR 号或队列成员与本次操作相符。此命令只读当前基线、开放 PR 源头与合并候选，或队列组头与有序父链，并核实检查作业。无法确认时暂停合并，检查读取权限，按需刷新 PR 或重新入队。CI 的 `--confirm` 仅核对事件和检出。合入后改用下述 `--target`，后续分支前移不会推翻历史核验。

维护者与 Agent 对当前候选评审，核对指定仓库 GitHub Actions 的 `ci.yml` 和 `quality`，不要求外部批准。源、基线或队列组成变化时刷新候选或重新入队，重跑旧事件无效。现有保护要求他人审批时先报告冲突。另获配置授权并核实失败及成功候选后才切换远端规则。

- 普通 PR 例，基线 B、源 S 的候选 C 通过，合并结果 M 的父提交也为 B、S。核对已合并 PR 号、M 与源码树、工具链、依赖锁和构建入参。C 与 M 的 SHA 可以不同。
- 队列例，从 B 依次合并 S1、S2。以组头运行和有序源列表核对实际第一父链 B → M1 → M2 及每个成员的合入记录。组重排、无法证明成员或非预期拓扑时停止，不复用普通 PR 结果。
- 在安装了 Python 的维护副本用只读参数 `python scripts/verify_release.py --branch main --target <合入完整SHA> --run <候选运行编号>` 核对，dev 同理。计划随 CI 报告保存，平台作业名带同一摘要。首次取证缺失时经 PR 重验。正式记录保存计划后无需临时报告。合入只表示候选已验收，不直接发布。

## 第四层与恢复

维护者在 main 手动调度 `release.yml`。各动作均填写 `tag`、`target_sha`、`quality_run_id`、`candidate_attempt`，分别取自目标版本、main 实际合并完整提交、合入前通过的第三层运行及其原尝试。目标仍须属于 main 历史，版本须与目标的项目及锁文件相符。旧参数 `candidate_run_id` 可替代 `quality_run_id`，两个运行号同时填写时必须一致。不得将调度提交当成发布目标。

| action | 另填参数 | 结束位置 |
| --- | --- | --- |
| validate（默认） | 无 | 仅验收。保留摘要里的运行 ID、尝试号、冻结产物 ID 和清单摘要，无草稿或标签 |
| draft | validation_run_id、validation_attempt | 取上一步验收原件，记录草稿 ID 后停止 |
| publish | validation_run_id、validation_attempt | 无已有草稿时创建、核验并公开 |
| resume | draft_id | 仅续发该草稿，验收编号留空，从证明读取 |

例如先选 validate，待整个运行成功后复制其运行编号和尝试号。只需草稿时另获授权选 draft，稍后获准公开时选 resume。每次写入都需独立授权和受保护 release 环境人工批准，只有 publish 作业可写。不要同时填写草稿与验收编号。发布运行不会启动构建或验收。

双平台分别执行隔离 stdio 与模拟供应商任务，再独立发现全套测试。Windows 一次构建 wheel、源码包及适用的 Windows ZIP。两平台核验同一份附件清单，分别安装原 wheel 和源码包。Windows 安装作业再使用原 ZIP 验证六个 Git 起点和包实例的默认与显式覆盖升级及离线回滚。核对 `release-quality`、第三层和第四层原作业、版本、目标、文件集合、大小和 SHA-256。产物过期、来源不符或草稿不完整时停止，保留原件，另获授权才可重新验收。公开状态不明时先只读核实，禁止直接重试或覆盖。

核对格式 3 时，展开原尝试的步骤。两平台须完成全量回归和端到端测试，Windows 还须完成历史升级与回滚。确认一次构建、双平台包摘要与安装验证、汇总摘要及最终门禁均成功。Linux 跳过 Windows 专用步骤符合预期。必需步骤缺失、重名、跳过、失败或取消时，即使作业显示成功也要停止。

### Windows 附件边界与验证

v0.1.12 及以前沿用双包，v0.1.13 和 v0.1.14 使用 wheel、源码包及 `ecommerce-image-replicator-mcp-<版本>-windows.zip`。后续版本另含 `ecommerce-image-replicator-mcp-<版本>-win-x64.exe`。格式 3 的 packages 保留三项，新增 installer 单独记录文件名、长度和 SHA-256。清单摘要绑定两者。第三层 Windows 常规检查编译并探测交接，第四层构建一次、双平台重算清单、Windows 实跑冻结入口。发布时另写 release-evidence.json，续发复用原件，不重编或重封。历史格式 1、2 和旧版格式 3 不追要新附件或新增步骤。

构建机按 `scripts/windows_bundle.py` 固定来源和 SHA-256 获取 Windows x64 组件。保留 PowerShell 7.7.1 许可和第三方声明、MinGit 2.56.1.2 许可、独立 CPython 3.12.14 许可、uv 0.12.23 的 MIT 和 Apache 许可。维护逻辑只用标准库。冻结前核对组件许可、对应源代码供应义务、支持期、恢复联系人、渠道签名与执行策略。需要签名时先签再封装和计算摘要，未获准时暂停该渠道。工具目录从全新临时目录按清单生成，不打入工作区或外部证明。历史演练的模拟证明只写入临时下载副本。跨版受管包使用 [v0.1.14 独立记录](../installer/v0.1.14.json) 、[v0.1.15 独立记录](../installer/v0.1.15.json)与原版材料。同版用例保留。

### 单文件入口的发行记录

v0.1.16 起，维护者首次构建前在受控环境准备一对专用 RSA-3072 密钥，指数 65537。将公开模数的 768 位小写十六进制字符串（不带前缀）配置为仓库变量 `EIR_RELEASE_MODULUS`，对应 PEM 私钥（PKCS#8，无口令）仅写入受保护的 `release` 环境 Secret `EIR_RELEASE_SIGNING_KEY`。使用原有授权流程，禁止在日志、仓库或附件中保存私钥。后续版本沿用，无需逐台准备。构建时 Windows ZIP 和 EXE 固定同一公钥，私钥仅在正式发布或续发步骤提供。变更密钥后须重新核实候选与公钥的匹配关系。

草稿仍为原五件。公开前验证密钥与冻结批次匹配，公开后先回读标签、正式状态、目标和五件原物。使用实际公开时间构造格式 3 记录，对规范化 UTF-8 记录签名（RSA PKCS#1 v1.5、SHA-256），追加第六件 `release-record.json` 并回读六件。原证明与冻结产物保持不变。若公开后中断，暂停分发，先核实线上状态，禁止覆盖原件、重复公开或改用草稿。确实缺件时须单独授权，复核原批次后仅补传缺件并重验。

成员由独立核实的 EXE 请求同仓库固定标签下载地址，使用 Windows 自带验签能力，逐项核对目标与附件。在线路径不读取预置记录。维护目录保留已验证记录供断网恢复。第四层 v0.1.15 包默认升级使用临时测试密钥和模拟固定地址响应运行 Python 引导，依赖来自隔离缓存。覆盖升级使用真实 EXE 和离线材料。删除下载件后用独立 EXE 离线恢复。上述模拟不能代替正式渠道匿名下载和普通账号交互复验。

交付前另用临时实例及虚构值检查[首次配置与更换 API Key](../installer/README.md#首次配置与更换-api-key)。首装检查通过后才能提示，跳过不写空值，已有来源不重新输入。删除下载件后通过独立入口验证取消、更换、复读及其他字段保留。升级和断网回滚核对原配置内容与权限。只记录状态，禁止将真实凭据放入测试、命令行、发行附件或日志。这项检查无需供应商调用。

### 固定版本成员记录（候选流程）

下列脚本用于维护者兼容路径和隔离演练，现行正式版继续使用 [成员手册](../MANUAL.md)。维护者从独立可信渠道交付经核实的 `scripts/start_windows.ps1` 和记录。成员把指定标签的三个附件和 `release-evidence.json` 保存在同一个下载目录，记录放在其外。先核对脚本来源、摘要、来源标记和组织策略。若组织要求签名，按组件相对路径通过 `-Publishers` 提供获准的证书指纹表。被拦截、签名或发布者不符时不要执行包内程序，不解除阻止、不导入证书，联系维护者取得获准材料。

第四层 Windows 迁移验证先跑 v0.1.15、v0.1.14 Git 和受管包，再跑 v0.1.13、v0.1.12，再跑 v0.1.7 至 v0.1.11 和包实例，每项覆盖默认及显式覆盖。每次准备新版本时核对上一正式标签的提交，确保维护脚本和迁移矩阵都包含该起点。先准备锁定依赖缓存，再在离线模式下由包外入口执行维护。逐项检查报告中的 `observations`，Git 起点覆盖诊断、升级和回滚，包实例还覆盖首装与卸载。拒绝代理只统计使用该代理的进程，记录失败尝试。缺少观测时不能填零，断网回滚不得访问外部服务。

在普通 Windows x64 账号下，维护者先准备运行依赖来源或已验证的专用缓存。首装使用空目录，工具路径与安装、业务、下载、备份路径分开。工具按版本保留，应用虚拟环境引用其中的解释器。先从可信记录独立核对版本和完整提交。以下每次只选一项操作，示例变量需替换为已确认的路径。

```powershell
$launcher = 'D:\Trusted\start_windows.ps1'
$pins = 'D:\Trusted\release.json'
$files = 'D:\Downloads\fixed-release'
$tools = 'D:\Tools\fixed-release'
$app = 'D:\Apps\EIR'
$trusted = Get-Content -LiteralPath $pins -Raw | ConvertFrom-Json
$verified = @{ Pins = $pins; Files = $files; Tools = $tools }
```

- 首装运行 `& $launcher @verified -Action install -ProjectDir $app -Tag $trusted.tag -ExpectedCommit $trusted.target`。出现 `INSTALL_OK` 再连接 Host。既有 Git Host 入口在旧安装仍适用，包实例可直接使用返回的 `entry`，即安装目录下的 `.venv\Scripts\python.exe`，参数为 `-I -B -m image_replicator --project-root <安装目录>`。手动合并该项，保留已有工作区及代理参数。
- 诊断运行 `& $launcher @verified -Action diagnose -ProjectDir $app`。只读核对版本、依赖和协议，不测试付费接口。缺失安装或依赖先核实路径和材料。
- 升级前停掉所有关联 Host 及共享状态的写入者，确认在途任务已停止。指定根外备份和全部实际业务目录。运行 `& $launcher @verified -Action upgrade -ProjectDir $app -BackupRoot $backup -Workspace $workspace -StateDir $state -Tag $trusted.tag -ExpectedCommit $trusted.target`。单目录传字符串，多目录分别用 PowerShell 数组传入，如 `-Workspace @($work1, $work2) -StateDir @($state1, $state2)`，不要拼接路径，无业务目录才用 `-NoWorkspace`。原包与目标版本不同时在 `$verified` 中补入 `PreviousPins`，指向原版独立可信记录。默认保护本地修改，仅明确要求覆盖非敏感 Git 跟踪改动时追加 `-Overwrite`。包内容异常、未受管冲突或备份失败均停止。
- 保存成功输出的 `record`。中断时先核对本次备份 ID 和记录，禁止自动续跑。回滚运行 `& $launcher @verified -Action rollback -ProjectDir $app -Record $record`。保留同一批工具和原版材料。旧记录须用创建它的旧工具。原有配置或数据根缺失时先保持停服，核实并补齐后沿用同一记录。材料不足保持停服，不联网补齐、不覆盖新增业务数据。仅退出码零且返回对应的 `UPGRADE_OK` 或 `ROLLBACK_OK` 后重启，复核工具、输入契约和原任务只读查询，不重提任务。
- 卸载前停服，运行 `& $launcher @verified -Action uninstall -ProjectDir $app`。仅清除已核对归属的程序和实例环境，保留私有配置、业务目录和恢复材料，另行处理 Host 注册。
- 非零退出按首次 `stage` 和 `recovery` 操作，不清理原安装。试装清理警告仅针对列出的临时目录，解除占用后再处理。


维护者在正式公开且首次发布运行成功后运行 `python scripts/export_record.py <标签> <完整提交>`，仅在退出码为零时将标准输出的 JSON 通过独立受控渠道交付。记录包含仓库、平台、正式时间、标签、目标、格式、原尝试、首次写入标识、证明摘要、附件清单与适用的引导摘要。用 export_record 的模拟发布测试核对各字段。格式 0 沿用既有登记配对，格式 1、2 仅核实原字段，格式 3 复核原候选、验收及首次写入。历史证明不补发。

记录未就绪时等待或联系维护者。由可信部署入口在包外固定记录路径 `REPLICATOR_RELEASE_RECORD` 和单独的附件目录 `REPLICATOR_RELEASE_FILES`，先核验固定附件和入口再启动。禁止从下载包或同目录摘要取得信任。成员端只读本地证明，不能因为限流而转查 GitHub API。此流程尚待最终 Windows 包及真实公开入口验收。

### 历史与恢复

- v0.1.7–v0.1.9 仅接受既有固定版本和提交配对。v0.1.10 读取格式 1 的 main push，v0.1.11–v0.1.12 读取格式 2 的合入候选。保留原作业、字段与尝试语义。
- 此后采用格式 3。`release-evidence.json` 的 candidate 和 release 分别指向第三层与第四层原尝试，publication 指首次写入。续发不改附件。未知或混用格式停止，不降级。回退工作流时保留格式 3 读取能力，暂停不兼容写入。
- 核对 `publication.run_id` 与 `attempt` 对应的本仓库 main 手动 `release.yml` 原尝试。首次写入作业名为 `publish <标签> <目标提交> <验收运行编号>-<验收尝试号>`。只有首次写入作业自身可在执行中立即回读。续发和外部核验须等原运行及该作业成功。记录缺失或不符时保留草稿并停止，后续重跑成功不能替代原尝试。
- 公开后复核正式 Release 状态、标签指向、实际作业及附件，通过匿名下载补验固定版本入口和本地核验。正式附件可独立于临时构建包读取。复用同批有效安装、升级和回滚证据。入口失败时暂停推荐升级，说明处置方式。核对后回填手册和发行记录，回填不触发发布。

### 发布后团队升级交付

v0.1.14 尚无正式 EXE。v0.1.15 需要预置记录。从 v0.1.16 起联网自动核验发行记录。提供单文件入口的版本，按[安装入口与团队交付](../installer/README.md#正式版团队交付)由维护者独立确认后分发原版 EXE，成员不用脚本。删除下载件后验证长期维护入口、离线回滚和原有任务查询。正式发布后仅获授权时在本地实施副本补记现场结果。以下 ZIP 约定仅适用于历史版本与需要维护者协助的兼容路径。

每次正式发布并核对发行结果后，按[独立工作站分发要求](../openspec/specs/engineering-practices/guide.md#轻量级内部分发与非集中管理终端兼容机制)准备上一正式版到本版的团队升级材料。以下约定仅适用于本项目由维护者协助的升级，复用现有维护工具和验收证据，不改写 Release 附件，不增加 CI 作业。

1. **默认在线版。** 在 `delivery/EIR-<原标签>-to-<目标标签>-online/` 同放同名 ZIP 和 `delivery-manual-for-ecommerce-image-replicator-mcp.md`。ZIP 只带必要入口、校验记录、说明和配置示例。维护者按固定标签、完整提交和可信 SHA-256 核对下载内容，无需登录 GitHub。手册区分 ZIP 大小和实际下载量，说明联网步骤、原目录与备份保留、新旧密钥处理和断网回滚。
2. **验收后分发。** 在隔离环境从交付 ZIP 实跑适用的 Git 和 Windows 受管包升级，保留工具和完整备份，断网回到原版。核对任务记录、成功产物、配置及 MCP 查询。复用同批同条件的证据，只补验差异。交付索引仅链接实际可用的包和手册。
3. **完整包按需备用。** 获取正式附件困难时，维护者可另备含正式附件和所需维护材料的完整包，单独验收并配套提供手册，注明仍需联网的步骤。已切换的工作站沿用本次工具和回滚记录。清理分发副本须有授权，不清理在用工具、原运行时或恢复备份。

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
