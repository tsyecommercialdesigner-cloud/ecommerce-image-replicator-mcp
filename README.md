# ecommerce-image-replicator-mcp

> 自 v0.1.8 起，优先读取 `replicator://input-contract` 的 `run_options_schema`。新任务只传 `gpt-image-2.6-flare`（默认）或 `gpt-image-2.6-sunburst`，无需手填后缀。按提交画布长边 1024 / 2048 / 4096 分档，总像素仅校验合法性。Flare 4K 的 model 保留 -4k，request_model 传基础名。旧版 v0.1.7 仍用 2.5，按实际连接的工具 schema 选择。
>
> 升级后先查原 run_id，已有任务号继续查询，已成功直接复用，结果未知先核对。旧 v2 未提交图使用 prepare_analysis_recovery，逐项传 target_image_model 迁移，获授权后执行关联任务。回滚时保留两代记录，旧客户端不得重放新请求。分析失败先看 terminal_http，单有 HTTP 状态码不代表终态。
>
> 遇到分析 `outcome_unknown` 或 `verify_analysis_outcome` 立即暂停该图。用 `preflight_run` 读取对应图和分析项的 `attempt_id`，请操作者核对。仅凭没有绘图编号不能断定分析免费。禁止改增量、迁移、改用备用模型或手填分析绕过核对。核实结果或明确接受重复收费风险后，按指南逐项准备恢复，执行另需授权。

基于 Python LangGraph 的电商竞品图复刻 MCP，通过本地 stdio 提供输入准备、生成、恢复、验收和单图修订。
原始竞品图决定构图、关键对象与互动关系；用户产品图与有来源的增量适配产品文案和品牌主题。
默认沿用参考图艺术风格，允许不改变主旨的小幅创意差异。未知提交不自动重复绘图。

## 发布状态

**[v0.1.11 正式版](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/releases/tag/v0.1.11)** 已于北京时间 2026-12-17 20:20:52 发布，标签指向 [`8d63383d87fb224fcfce98e51eb7853dea9cfee2`](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/commit/8d63383d87fb224fcfce98e51eb7853dea9cfee2)。Windows 和 Linux 发布验收通过。三个公开附件的 SHA-256、安装验证和作业链接见[发行记录](MANUAL.md#v0111-发行记录)。

在 Windows 隔离环境中，wheel 和源码包均安装成功。使用正式版脚本完成了首装、诊断、卸载，以及从 v0.1.7 至 v0.1.10 四个版本分别升级和回滚。测试未调用真实供应商。

维护遇到 `PENDING` 时保持停服，按上次记录[只读诊断](MANUAL.md#一次只读诊断)，不要重复升级。首装缺依赖时先补齐，卸载前请迁出放在 `.venv` 中的自建脚本。详见[恢复与卸载](MANUAL.md#5-启动排障与更新)。

首装返回 `INSTALL_OK` 并带有 `cleanup_warning` 时，安装已通过验证，无需重装。解除占用或核对权限后，仅清理提示中的 `eir-install-*` 临时目录，保留安装目录。若返回 `INSTALL_FAILED`，先按 `stage` 和 `recovery` 处理首个错误，再单独处理清理提示。

开发与 CI 固定 uv 0.12.23，项目 Python 3.12.14。Windows 本轮已测 uv 0.12.7、0.12.8、0.12.9、0.12.23。当前支持下限 0.12.7，仍须能处理原版与目标锁文件及所需参数。可用 `-UvPath` 传专用 uv.exe 的绝对路径，预检与执行使用同一文件，无需更改系统 PATH。

合入 main 仅表示具备发布候选资格。安装和两种升级按目标版本核验。v0.1.7～v0.1.9 核对登记版本和精确提交，v0.1.10 保留原 main 推送和发布验证，后续目标核对合并候选与实际发布验收。资格不明时停止。发布后优先单独回填主分支手册，不移动标签或覆盖附件。

新用户按[固定标签安装](MANUAL.md#2-项目初始化)。从 v0.1.7、v0.1.8、v0.1.9 或 v0.1.10 升级时先停服，使用独立工具目录，按[第 5 节](MANUAL.md#5-启动排障与更新)执行一次 `scripts/upgrade.ps1`。默认保护本地修改，仅显式 `-Overwrite` 允许备份后替换已核准的改动。保留本次记录，需要恢复时单独用 `scripts/rollback.ps1`。成功后重启 Host 并只读核对旧任务。

历史版本 [v0.1.8](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/releases/tag/v0.1.8) 已于 2026-12-14 15:19（北京时间）正式发布，标签指向 [`4fc5cd50f3100727be0a56031892ee78e17a356b`](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/commit/4fc5cd50f3100727be0a56031892ee78e17a356b)。 Windows 和 Linux 验收通过，六份附件已核对 SHA-256。详见[安装、升级和附件校验](MANUAL.md)、[版本说明](docs/releases/v0.1.8.md)和[发布流程](docs/CI-CD.md)。

## 任务级工作区

v0.1.7新增代理兼容：默认 `--proxy-mode environment`，保留HTTP/HTTPS/ALL代理与NO_PROXY绕过规则，在本客户端兼容合法的方括号IPv6条目，不修改进程或用户环境。仅需直连时由操作者显式加 `--proxy-mode direct`，忽略代理但继续使用CA环境并校验证书；不自动降级直连。规则见[网络兼容说明](docs/NETWORK-COMPATIBILITY.md)。

消费端 Agent 从[使用手册](docs/guidebook-of-ecommerce-image-replicator-mcp.md)开始，按“阶段→诊断→修改位置→恢复入口”处理问题。可复制入口在[output-docs](output-docs/AGENTS.md)：AGENTS.md / CLAUDE.md / CONVENTIONS.md 均相对链接到随包交付的 docs 手册，复制时保留该目录。

v0.1.6新增 `preflight_run` 和 `prepare_analysis_recovery`（v0.1.5没有）：逐图预检文本替换、查看成功缓存及安全错误位置，并仅为未提交的失败图准备关联恢复任务。成功图和原任务保留，准备不执行；分析和绘图仍需单独授权execute。不要把分析失败交给需要已有成图的prepare_revision，也不要通过编辑磁盘文件假定旧冻结任务已更新。

启动不再必须传 `--workspace`。Agent 在 `inspect_inputs` / `prepare_run` 中提供当前项目的绝对目录，
后续以返回的 `run_id` 生成、查询、验收、修订与恢复。不同项目独立日志、checkpoint、输出和执行锁。
目录不会随Agent当前项目自动改变；Agent须明确提供目录。任务绑定用于同账号路由，不是多用户权限沙箱。

旧 `--workspace` 配置与 `thread_id` 继续兼容；任务模式通过 `import_run` 绑定已有任务。
升级保留安装根私有 `.env`、状态目录的 `.replicator`，以及各业务目录的 `.replicator` 和 `artifacts`；不自动迁移旧任务。
详见[任务级工作区](docs/TASK-WORKSPACES.md)及[使用手册](MANUAL.md)。

## 安装与使用

**普通用户安装和升级无须注册 GitHub 账号、安装 GitHub CLI 或执行 `gh auth login`。** 本仓库公开，使用 Git 通过 HTTPS 获取源码，维护工具默认匿名核验发行信息。若同事共用网络遇到限流，请错开升级，等额度重置后再试。详见[查询匿名额度、重试条件与可选认证](MANUAL.md#匿名访问限流)。

Windows建议PowerShell 7、Git、Python 3.12.14和uv 0.12.23，安装于 `D:\MCP\ecommerce-image-replicator-mcp`。
从本仓库取得手册指定的正式版本标签，按[手册](MANUAL.md#2-项目初始化)核对完整SHA并执行 `uv sync --locked --no-dev`。
凭据固定读取安装根 `.env`，逐字段回退至进程及Windows用户环境；业务工作区不参与凭据查找。
密钥为 `ZHENZHEN_GEMINILLM_API_KEY` 和 `ZHENZHEN_GPTIMAGEGEN_API_KEY`。
已有用户级密钥时，不要创建含空密钥字段的 `.env`；空值会阻止环境变量回退。
日常启动使用 `uv run --no-sync`，不临时安装依赖；执行仍需用户授权及有效密钥，三项限制按下述策略处理。

**v0.1.3已将三项执行限制改为按需启用**：默认不限制，无需业务人员配置数值。
input-contract的execution_limit_policy为opt-in-v1时，batch_images、request_bytes、output_tokens的null分别表示未启用批次图数、请求字节、输出token限制；未设置token限制时省略上游max_tokens。
可独立通过--max-batch-images、--max-request-bytes、--max-output-tokens设置正整数；显式0或负数无效。调整后只重启当前Host/profile的MCP并读取资源复核，沿原run_id恢复。
已发布v0.1.2仍采用默认0且阻塞执行的旧策略，需要升级实际服务才能改变；标签和附件未修改。详见[限制策略与恢复](MANUAL.md#执行预算预检配置与原任务恢复)。
供应商上限、凭据、费用授权及其它运行边界仍生效。

业务目录包含 `references/<group>/`、`products/`、`brief/` 和可选 `prompts/`；产物在 `artifacts/`。
MCP配置见 [.mcp.json.example](.mcp.json.example)，四类Host完整JSON/TOML/YAML配置及三类CLI×三种Shell流程见[MANUAL](MANUAL.md#4-客户端配置v017)。
Agent先读服务资源和提示，无需强制配置配套Skill、AGENTS.md或CLAUDE.md。

- [v0.1.9 版本说明](docs/releases/v0.1.9.md)及[交付验证记录](MANUAL.md)。
- [升级与回滚](MANUAL.md#5-启动排障与更新) 支持从 v0.1.7、v0.1.8、v0.1.9 或 v0.1.10 升至 v0.1.11 并按需回滚至原版本，保留密钥、原工作区模式、显式限制和状态目录。
- [保留验证](docs/UPGRADE-PRESERVATION.md)：Windows隔离验证v0.1.1→v0.1.2→v0.1.1，原文件内容/ACL及任务记录保留，未重复提交。
- [工作流契约](docs/WORKFLOW.md)与[复刻契约](docs/DESIGN-V2.md)：输入及验收边界。
- [验证记录](docs/VALIDATION.md)与[开发交接](docs/HANDOFF.md)：验证范围及历史决策。

## 开发验证

```powershell
uv sync --locked
if ($LASTEXITCODE -ne 0) { throw '锁定安装失败' }
uv run --no-sync python scripts/check.py
if ($LASTEXITCODE -ne 0) { throw '本地质量检查失败' }
```

SDK锁定MCP Python 2.3.0，协议测试为2026-07-28 discover流程。已验证DSH Desktop 0.2.1-rc.2宿主派生的初始化；完整Host业务与旧协议兼容另计。
v0.1.2已修复旧v0.1.1的serverInfo展示版本问题，旧发布附件保持不变；旧运行目录ACL仍不自动修复。

Host模板见 [docs/hosts](docs/hosts)，包含Cherry Studio、Codex、Claude Code、Claude-3p及DSH。
DSH区分web/desktop/multica的加载方式；desktop由App启动，不能用npm CLI代替。
v0.1.3发布包含三份消费端指南；旧v0.1.2服务需按升级流程更新，不能仅复制新指南改变服务行为。
核对来源与验证范围见[Host交付记录](docs/HOST-CONFIG-VALIDATION.md)。

v0.1.3另将输入/下载大小、下载域名名单、轮询/HTTP超时和新任务并发/修订额度改为默认不限制、显式设置才生效。
业务文本长度上限已移除；完整检查清单与保留的校验见[运行限制审计](docs/OPERATIONAL-LIMITS.md)。旧任务已冻结额度继续有效。

v0.1.4已修复Windows并发准备图片的路径包含检查误拒绝。升级并重启当前MCP后，沿原run_id查询与恢复，不重建任务；unknown先核查原供应商task_id。真实越界、junction或权限错误仍拒绝，见[根因与恢复边界](docs/WINDOWS-PATH-FIX.md)。

v0.1.5已修复v0.1.4后台Provider初始化异常未落盘、任务注册未清理的缺口。初始化失败可见blocked/phase，修正已确认问题或更新并重启实际服务后沿原run_id恢复，保留receipt和成功产物。消费端具体触发原因仍须脱敏stderr确认，排查边界见[后台执行诊断](docs/BACKGROUND-EXECUTION.md)。

>
**v0.1.8 逐图恢复顺序**

若旧记录只保留部分成员信息，切换令牌上限后可能无法确认分析类型。保留原配置和任务号，先做离线核对。历史绑定丢失时，已记录的任务号仍可能属于其他图。即使状态为 `new`，历史中存在成功、未决或矛盾记录也应暂停。

若父任务提示 `missing_image_receipt`，记录 `conflict_thread_id` 和 `conflict_index`（从 0 开始），用已知的原 `run_id` 查询。可查询不代表可以继续执行。不要把内部线程号当作 `run_id`，也不要换请求号重建任务。向维护者提供错误码和原定位，其他无冲突图片可独立处理。

1. 在原工作区用原 `run_id` 调用 `get_run` 和 `preflight_run`。按 `image_id` 核对原因、原操作和 `recovery_action`。保留已成功图。旧 2.5 未提交图即使显示 `blocked`，也仅在明确提示可迁移时准备 2.6 子任务。
2. 迁移会保留可核实的原分析证据。切换令牌上限后先离线预检，已成功或核实的文字不重复请求。六次失败不会因换配置自动清零。只有确认要重试的失败项才列入 `retry_kinds`。未决项先核实对应 `attempt_id`，单独确认重复计费风险后才可选择重试。
3. 即使没有成品，历史任务号仍须与操作键相符。`new` 回执带空任务号或空结果也须暂停。只沿有效 `recovery_run_id` 继续，同参数重入沿用原 `request_id`。父子关联缺失或相互矛盾时停止该图，向维护者报告原任务、图号和错误码。勿补写数据库、直接下载或换号重提。准备不会自动执行，执行前核对授权范围。

> v0.1.8 遇到 `unverified_analysis_history` 时，请操作者恢复原令牌上限后离线预检。遇到 `missing_image_receipt`（含空关联和无效回执）、`legacy_receipt_conflict` 或 `legacy_receipt_unverified` 时，按原图核对操作和任务号，禁止按尺寸或顺序认领结果。遇到 `broken_recovery_link` 时暂停该图，保留原 run_id 和 image_id，核对恢复目标与原工作区。其他可独立核实的图仍可查询。不要换模型、改 request_id 或新建任务绕过。

v0.1.8 恢复保护会在发送前一并保存分析意图、原分析键和批次成员，确认成功或确定失败后原子解除未决状态。切换令牌上限或并发前保留原工作区及任务记录。旧任务关联损坏或回执归属冲突时只暂停受影响的图片。先用 `preflight_run` 核对原操作，禁止通过重新冻结、换模型或回滚绕过。

### 本机维护

使用已核实的固定版本维护副本。成员按对应版本 MANUAL 第 2、5 节操作。首次安装用 `install.ps1`，仅选择空目录。启动异常先用 `diagnose.ps1 -ProjectDir <安装目录>`，有本次记录时加 `-Record`。只报告脱敏阶段、未验证项和下一步，勿查源码、遍历宿主配置或提交生成任务。诊断不会修复或验证远端凭据。停服后按授权运行 `uninstall.ps1`，保留密钥、状态、工作区、图片和恢复资料，注册项另行确认。已有任务先按原标识只读查询。
