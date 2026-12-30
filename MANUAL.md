# 竞品图复刻 MCP 快速操作手册 · v0.1.12 · Windows 成员与维护者

## 下载

打开 [v0.1.12 正式版](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/releases/tag/v0.1.12)。已由团队部署的成员可直接去[配置](#配置)。需要安装时，把版本和目标电脑交给维护者。公开附件可匿名下载，无需 Git、GitHub 账号、GitHub CLI 或令牌。

本版提供 `ecommerce_image_replicator_mcp-0.1.12-py3-none-any.whl` 和 `ecommerce_image_replicator_mcp-0.1.12.tar.gz`。它们是 Python 包，不含完整运行环境。请勿解压覆盖已有安装。若页面要求登录、来源不明或文件不全，请停止并联系维护者。

**候选 Windows x64 包，仅供维护者准备，v0.1.12 不适用。** 仅在目标正式版获准交付、独立运行和恢复均已核实后，按该版固定下载页或维护者交接单取包。将 `ecommerce-image-replicator-mcp-<版本号>-windows.zip`（版本号不带 v）、同版 wheel、源码包和 `release-evidence.json` 放入同一下载目录。缺件或混版时停止。成员无需安装开发工具。

维护者从独立可信渠道取得包外 `start_windows.ps1` 和下载目录外的正式记录。核对脚本来源、摘要、标签和完整提交。启动器自动解压至独立空目录。保留每版工具和原解释器。首次安装及升级须可访问依赖源或有已验证的完整缓存。若组织要求签名，按组件相对路径提供获准的 `Publishers` 指纹表。首次运行或恢复时若发布者不符、签名错误、信誉警告或策略阻止，停止并保留现场，把脱敏提示和文件名交给团队维护者或 IT，不解除限制。

**维护者 · v0.1.12**　固定下载页不依赖更新查询。下述受管安装及升级仍需联网访问 GitHub、发行验证接口和依赖源。遇到限流，等额度恢复后再试。无法核实正式版本时保留原安装，不绕过验证。

在安装目录之外用实际服务账号打开普通 PowerShell 7。确认 Git 2.23+、独立 Python 3.12.14 和 uv 已就绪（建议 0.12.23，最低 0.12.7）。核对正式标签与 `release-evidence.json` 中的目标后，取得同版维护工具。已有该目录时先核对其来源、提交和本地改动，不重复克隆。

```powershell
$ErrorActionPreference = 'Stop'
$ExpectedCommit = 'aeaf8605df10fcab3120b237ee423f59934116bd'
if ($ExpectedCommit -notmatch '^[a-f0-9]{40}$') { throw '请先取得正式发布的独立完整提交' }
$Tools = 'D:\MCP-tools\replicator-v0.1.12'
if (Test-Path -LiteralPath $Tools) { throw '工具目录已存在，先核对来源及版本，勿覆盖' }
git clone --branch v0.1.12 --single-branch https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp $Tools
if ($LASTEXITCODE) { throw '取得工具失败' }
$ActualCommit = git -C $Tools rev-parse HEAD
if ($LASTEXITCODE -or $ActualCommit -ne $ExpectedCommit) { throw '工具版本错误' }
$Changes = git -C $Tools status --porcelain
if ($LASTEXITCODE -or $Changes) { throw '请使用同一提交的干净工具副本' }
```

无报错且实际提交与目标一致后，保留这份独立工具和原解释器，供安装、升级和恢复共用。

## 安装

首次安装完成后，请等维护者确认成功再接入客户端。已有安装直接转到[升级](#升级)。

**维护者**　确认 `D:\MCP\ecommerce-image-replicator-mcp` 为空或不存在，且与工具、业务和备份目录互相独立。在安装目录外执行一次。

```powershell
& 'D:\MCP-tools\replicator-v0.1.12\scripts\install.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp' -Tag v0.1.12 -ExpectedCommit 'aeaf8605df10fcab3120b237ee423f59934116bd'
```

退出码为 0、返回 `INSTALL_OK` 且版本和目录正确后再配置。若有 `cleanup_warning`，仅处理提示中的临时目录。遇 `INSTALL_FAILED` 或中断，先核实失败阶段和已写入内容，勿清空原目录。

**候选包维护入口（仅在上述交付条件满足后使用）**　由维护者在普通 PowerShell 中将 `$launcher` 设为可信脚本绝对路径，`$verified` 设为含 `Pins`（记录）、`Files`（下载目录）、`Tools`（独立工具目录）的哈希表，按需加入 `Publishers`。将 `$trusted` 设为 `Get-Content -LiteralPath $verified.Pins -Raw | ConvertFrom-Json` 的结果，`$app` 为独立安装目录。每次只选对应操作。空目录首装使用 `& $launcher @verified -Action install -ProjectDir $app -Tag $trusted.tag -ExpectedCommit $trusted.target`。退出码为零且返回 `INSTALL_OK` 才接入。

## 配置

选择你使用的客户端。请维护者先备份现有配置，只合并下方对应的服务项。已有同名服务就地更新，保留其他服务、权限和设置，避免重复注册。以下为 v0.1.12 Git 安装的任务级配置，客户端须能找到 `uv`。获准的受管包实例改用安装结果 `entry` 对应的绝对路径（安装目录下的 `.venv\Scripts\python.exe`）作为 `command`，将 `args` 换成 `-I`、`-B`、`-m`、`image_replicator`、`--project-root`、安装目录绝对路径六项，保留原工作区和代理选项。

**仅当输入契约显示 Seedance 时**　维护者重启 MCP 后读取 `replicator://input-contract`。若 `provider` 为 `seedance`，该连接只读 `ZHENZHEN_IMAGE_API_KEY`，依次从安装根 `.env`、进程环境、Windows 用户环境取值。已有文件只补缺项，勿写入空值或重复字段，保留旧密钥供旧版使用。修改后重启客户端，确认 `credential_name` 与模型列表。只读发现不能证明密钥有效。获准执行后会上传素材到 `api.seedance.nz`，默认用 NB3 出图并人工复核。旧任务先用原 `run_id` 查询，保留已完成图和未决回执，不跨供应商重发。以下旧版配置与此候选功能分开使用。

**v0.1.12 凭据**　只读发现无需业务密钥。出图前由维护者为实际服务账号配置 `ZHENZHEN_GEMINILLM_API_KEY` 和 `ZHENZHEN_GPTIMAGEGEN_API_KEY`。已有用户环境变量可沿用。需要文件时仅在安装根的 `.env` 缺失时复制 `.env.example`，在本地私密编辑器中填写，保留现有权限。安装根配置优先，缺失字段才回退到进程或用户环境，空值会阻止回退。不要把密钥放入客户端片段、业务目录或日志。

### Codex CLI · `config.toml`

合并目标服务表，已有表时只更新其中的启动项。

```toml
[mcp_servers.ecommerce-image-replicator]
command = "uv"
args = [
  "--directory", 'D:\MCP\ecommerce-image-replicator-mcp',
  "run", "--no-sync", "python", "-m", "image_replicator",
  "--project-root", 'D:\MCP\ecommerce-image-replicator-mcp'
]
```

### Claude Code · `.claude.json`

将服务合并到已有的 `mcpServers` 对象，不重复添加顶层键。

```json
{
  "mcpServers": {
    "ecommerce-image-replicator": {
      "command": "uv",
      "args": [
        "--directory",
        "D:\\MCP\\ecommerce-image-replicator-mcp",
        "run",
        "--no-sync",
        "python",
        "-m",
        "image_replicator",
        "--project-root",
        "D:\\MCP\\ecommerce-image-replicator-mcp"
      ]
    }
  }
}
```

### DeepSeek Harness · `cordis.patch.yml`

仅修改正在使用的配置档。将补丁并入原顶层列表，保留其他补丁和自定义标签。已存在相同 ID 时更新原项。两个代理例外字段会整值替换，请分别保留需要直连的内网地址。

```yaml
- insert:
    - id: mcp-ecommerce-image-replicator
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: ecommerce-image-replicator
        transport: stdio
        command: uv
        args:
          - --directory
          - 'D:\MCP\ecommerce-image-replicator-mcp'
          - run
          - --no-sync
          - python
          - -m
          - image_replicator
          - --project-root
          - 'D:\MCP\ecommerce-image-replicator-mcp'
        env:
          NO_PROXY: "localhost,127.0.0.1,::1"
          no_proxy: "localhost,127.0.0.1,::1"
```

保存后重启当前客户端管理的 MCP 子进程。确认出现 `ecommerce-image-replicator`，请 Agent 只读列出工具并读取 `replicator://input-contract`。能发现 12 个工具、读到工作区模式即表示连接可用。不要用出图测试连通性。若未出现，先核对当前配置档、安装路径和启动账号，再请维护者[诊断](#维护)。

## 升级

v0.1.7、v0.1.8、v0.1.9、v0.1.10、v0.1.11 的受管 Git 安装均可直接升到 v0.1.12。保存工作和原 `run_id`，等任务结束，停用所有共用该安装的 MCP 和自动拉起功能。仍有写入、来源不明、使用 ZIP 安装或有未处理改动时先停下，交给维护者。

**维护者**　按[下载](#下载)准备独立工具。确认空间、权限和备份目录，列全实际业务工作区及状态目录。将示例工作区改为实际路径，多目录传给 `-Workspace` 路径数组，自定义状态根另传 `-StateDir`。工具会保留配置、原环境、任务和产物。

默认执行安全升级。若本地修改导致停止，先核对并处理。只有在备份核实且明确获准覆盖非敏感、可恢复的已跟踪改动时，才在同一命令末尾追加 `-Overwrite`，备份的改动不会自动套用到新版。两种方式只选一种。

```powershell
& 'D:\MCP-tools\replicator-v0.1.12\scripts\upgrade.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp' -Tag v0.1.12 -ExpectedCommit 'aeaf8605df10fcab3120b237ee423f59934116bd' -BackupRoot 'D:\MCP-backups' -Workspace 'D:\EcommerceImageReplicator'
```

检查退出码为 0、`UPGRADE_OK`、目标版本和提交。按备份 ID 保留本次完整备份及 `record.json`，再按[维护](#维护)复核。遇 `UPGRADE_FAILED`、中断或 `PENDING`，保持停服。后者可能涉及上次切换，按 `previous.backup_id` 定位上次记录，不删锁、不重复升级。

**候选包升级**　获准后先识别受支持的旧 Git 安装或带 `.eir-install.json` 的受管包实例，未知来源或内容冲突时停止。沿用上面的停写、备份和恢复要求，包清单不扩大覆盖权限。跨版本包升级在 `$verified` 中加入 `PreviousPins` 指向原版可信记录。指定安装目录外的 `$backup`、全部工作区 `$workspace` 和状态根 `$state`，多目录用数组。执行 `& $launcher @verified -Action upgrade -ProjectDir $app -BackupRoot $backup -Workspace $workspace -StateDir $state -Tag $trusted.tag -ExpectedCommit $trusted.target`。保存返回的 `record`，成功及中断按上文处理。

## 维护

需要停用时，在客户端禁用该服务并关闭自动拉起。遇故障先保存任务号，向维护者提供版本、发生时间、失败阶段和脱敏错误码。不要发送密钥、原始日志或私有图片。

**候选包维护**　按创建记录时的版本使用同批包外入口和可信材料，勿混用下方 Git 版命令。诊断用 `& $launcher @verified -Action diagnose -ProjectDir $app`。停服、保护新增数据并确认可恢复后，将 `$record` 设为本次记录绝对路径，断网运行 `& $launcher @verified -Action rollback -ProjectDir $app -Record $record`。材料不足不联网补齐。卸载仅在获准并停服后用 `& $launcher @verified -Action uninstall -ProjectDir $app`。各动作按下方对应标志复核。

**维护者 · 只读诊断**　用原工具核对安装、依赖和协议。需要核实业务路径时补充实际 `-Workspace`、`-StateDir`，处理中断时用 `-Record` 指定对应记录的绝对路径。

```powershell
& 'D:\MCP-tools\replicator-v0.1.12\scripts\diagnose.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp'
```

退出码为 0 且显示 `DIAGNOSE_OK` 后逐项查看结果。未检查项不算通过。若状态未知、记录不符或出现 `DIAGNOSE_FAILED`，保留现场，先查明原因。

**维护者 · 离线回滚**　保持停服，先保护新增数据。确认原版本安全、数据仍兼容，保留了本次工具、完整备份和原解释器，才用本次记录恢复升级前的实际版本。不要用旧数据库覆盖新增任务。材料缺失、数据不兼容或上次回滚中断时停止并交给项目维护者。

```powershell
& 'D:\MCP-tools\replicator-v0.1.12\scripts\rollback.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp' -Record (Read-Host '本次 record.json 的绝对路径')
```

退出码为 0 且 `ROLLBACK_OK` 对应原提交和备份 ID 才可继续。出现 `ROLLBACK_FAILED` 或 `RECOVERY_MISSING` 时保持停服，核对同一备份的恢复材料，不能拼用其他记录。

**升级或回滚后**　先核对版本、依赖、协议、工作区和数据，再重启客户端的 MCP。复查输入契约、状态目录和工具，用原 `run_id` 调用 `get_run`，确认旧任务和成功图片可见后恢复使用。若未找到，请核查原工作区和绑定。保留密钥、未决回执和成功产物，已提交或结果未知的请求不得重放。

**维护者 · 卸载**　明确获准后停服，先迁出自建文件，保护配置、业务数据和恢复材料。确认安装路径及移除范围后执行。

```powershell
& 'D:\MCP-tools\replicator-v0.1.12\scripts\uninstall.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp'
```

退出码为 0 且显示 `UNINSTALL_OK` 后核对保留项。默认保留配置、任务、产物、恢复材料和共享环境。删除客户端注册或彻底清理数据须另行授权。遇 `UNINSTALL_FAILED` 时核实已移除的文件，不递归删除安装目录。

## 使用

在一个已授权的项目目录放入 `references/detailpages/01.png`、`products/my-product.png` 和描述产品事实的 `brief/product.md`，将该目录的绝对路径告诉 Agent。可以直接发送下面的请求。

> 请读取输入契约和 prepare_inputs，用 inspect_inputs 检查当前项目，只选择第一张参考图。保留原构图、动作和画风，按产品图调整品牌配色。用 prepare_run 和 preflight_run 检查后告诉我选图、费用风险和 run_id，先不要执行。

确认选图和产品事实。**执行会把图片及相关文字发给外部供应商，分析和绘图都可能收费。** 仅在允许外发并明确授权后，让 Agent 对该 `run_id` 调用 `execute_run`。返回 `scheduled` 仅表示已调度。

请 Agent 间隔调用 `get_run` 查看进度。成功后按返回的工作区和相对路径，到 `artifacts/` 查看成品。遇阻塞或结果未知时保留原任务及成功图，先查询并核对回执，不盲目重试。详见 [Agent 使用指南](docs/guidebook-of-ecommerce-image-replicator-mcp.md)。
