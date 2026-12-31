# 竞品图复刻 MCP 快速操作手册 · v0.1.14 · Windows 成员与维护者

## 下载

已部署的成员直接看[配置](#配置)。新装或升级请联系团队维护者，提供版本、安装位置和工作区范围。当前 [v0.1.14 正式版](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/releases/tag/v0.1.14) 由维护者协助安装，尚无安装 EXE。公开附件支持匿名下载，成员无需 GitHub 账号、GitHub CLI、令牌或开发工具。

**候选 Windows 单文件入口尚未发布，请勿用于现有安装。** 只有团队确认新版本正式交付、核验文件并为当前用户准备独立记录后，才按该版通知双击唯一的安装 EXE。下载、首次安装或升级通常需要联网。遇意外登录、发布者不符、签名错误、信誉警告或策略阻止，停止并将文件名、版本和脱敏提示交给维护者，不自行解除限制。

**维护者 · v0.1.14**　在工作站上优先用 Windows x64 受管包。在固定发布页取同批 `ecommerce-image-replicator-mcp-0.1.14-windows.zip`、`ecommerce_image_replicator_mcp-0.1.14-py3-none-any.whl`、`ecommerce_image_replicator_mcp-0.1.14.tar.gz` 和 `release-evidence.json` 到同一目录。从独立渠道取得已核验的 [start_windows.ps1](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/blob/v0.1.14/scripts/start_windows.ps1) 和同版可信记录，记录须放在下载目录外。确认目标为 `23db390215679d615adb6685834c6b4dad9ace51`。保留四份附件、记录、独立工具及原解释器。遇限流等额度恢复或改用已核验的同批材料，来源不明、混版或缺件时停止。适用签名要求由维护者核对，按需提供获准的 `Publishers` 指纹表。

**以下 Git 命令块仅供维护者保留 Git 结构时使用。** 与受管包方式二选一，不混用工具、备份或记录。在维护会话把 `$env:REPLICATOR_RELEASE_RECORD` 设为上述独立可信记录的绝对路径，把 `$env:REPLICATOR_RELEASE_FILES` 设为四件附件所在目录的绝对路径。

在安装目录之外用实际服务账号打开普通 PowerShell 7。确认 Git 2.23+、独立 Python 3.12.14 和 uv 已就绪（建议 0.12.23，最低 0.12.7）。核对正式标签与 `release-evidence.json` 中的目标后，取得同版维护工具。已有该目录时先核对其来源、提交和本地改动，不重复克隆。

```powershell
$ErrorActionPreference = 'Stop'
$ExpectedCommit = '23db390215679d615adb6685834c6b4dad9ace51'
if ($ExpectedCommit -notmatch '^[a-f0-9]{40}$') { throw '请先取得正式发布的独立完整提交' }
$Tools = 'D:\MCP-tools\replicator-v0.1.14'
if (Test-Path -LiteralPath $Tools) { throw '工具目录已存在，先核对来源及版本，勿覆盖' }
git clone --branch v0.1.14 --single-branch https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp $Tools
if ($LASTEXITCODE) { throw '取得工具失败' }
$ActualCommit = git -C $Tools rev-parse HEAD
if ($LASTEXITCODE -or $ActualCommit -ne $ExpectedCommit) { throw '工具版本错误' }
$Changes = git -C $Tools status --porcelain
if ($LASTEXITCODE -or $Changes) { throw '请使用同一提交的干净工具副本' }
```

无报错且实际提交与目标一致后，保留这份独立工具和原解释器，供安装、升级和恢复共用。

## 安装

首次安装完成后，请等维护者确认成功再接入客户端。已有安装直接转到[升级](#升级)。

若后续正式交付单文件入口，选择「联网」获取指定材料，或在维护者已备齐材料时选择「离线」。输入实际安装位置，回车使用界面显示的当前用户目录。核对空目录和版本，选择「安装」，输入 `YES`。看到「完成 已通过」及目标版本后再配置。记下显示的维护入口。取消或未通过时保留现场。

**维护者 · Git 首装**　确认 `D:\MCP\ecommerce-image-replicator-mcp` 为空或不存在，且与工具、业务和备份目录互相独立。在安装目录外执行一次。

```powershell
& 'D:\MCP-tools\replicator-v0.1.14\scripts\install.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp' -Tag v0.1.14 -ExpectedCommit '23db390215679d615adb6685834c6b4dad9ace51'
```

退出码为 0、返回 `INSTALL_OK` 且版本和目录正确后再配置。若有 `cleanup_warning`，仅处理提示中的临时目录。遇 `INSTALL_FAILED` 或中断，先核实失败阶段和已写入内容，勿清空原目录。

**维护者 · Windows 包首装**　在普通 PowerShell 7.4+ 中将 `$launcher` 设为可信脚本绝对路径，`$verified` 设为哈希表，例如 `$verified = @{ Pins = 'D:\MCP-tools\v0.1.14\release.json'; Files = 'D:\MCP-files\v0.1.14'; Tools = 'D:\MCP-tools\v0.1.14\runtime' }`，分别替换为记录、附件目录和首次解压时尚不存在的独立工具目录，按需加入 `Publishers`。将 `$trusted` 设为 `Get-Content -LiteralPath $verified.Pins -Raw | ConvertFrom-Json` 的结果并核对目标，`$app` 为独立安装目录。每次只选对应操作。空目录首装使用 `& $launcher @verified -Action install -ProjectDir $app -Tag $trusted.tag -ExpectedCommit $trusted.target`。退出码为零且返回 `INSTALL_OK` 才接入。

## 配置

选择当前客户端对应的格式。Git 安装和 Windows 受管包均直接启动安装目录下的 `.venv\Scripts\python.exe`。自定义位置时同步替换 `command` 和 `--project-root` 对应的安装根，每个参数独立填写。日常启动无需激活环境或查找 uv。不要填写安装器、维护入口或临时解释器。任务级工作区无需指定 `--workspace`。

**维护者**　首次接入先备份配置，只合并目标服务，保留其他服务、权限和设置。已有可用的旧入口可继续使用。确需从 uv 迁移时，先取得授权，备份后只更新该实例的命令和启动参数，保留原有工作目录、工作区、状态目录、访问范围及代理选项。验证失败时停用该项，恢复原配置并核实原环境。缺少解释器或环境损坏时请用独立工具[诊断](#维护)，不要切到系统 Python。

**密钥**　只读发现无需业务密钥。v0.1.14 的 Seedance 只读取 `ZHENZHEN_IMAGE_API_KEY`，依次从安装根 `.env`、进程环境、Windows 用户环境取值。维护者仅为实际运行账号补齐缺项，保留权限，不重复写入。空值不会回退。保留 `ZHENZHEN_GEMINILLM_API_KEY` 和 `ZHENZHEN_GPTIMAGEGEN_API_KEY` 供旧版回滚使用。勿把密钥放入 Host 配置、日志或业务目录。

### Codex CLI · `config.toml`

合并目标服务表，已有表时只更新其中的启动项。

```toml
[mcp_servers.ecommerce-image-replicator]
command = 'D:\MCP\ecommerce-image-replicator-mcp\.venv\Scripts\python.exe'
args = [
  "-I", "-B", "-m", "image_replicator",
  "--project-root", 'D:\MCP\ecommerce-image-replicator-mcp'
]
```

### Claude Code · `.claude.json`

将服务合并到已有的 `mcpServers` 对象，不重复添加顶层键。

```json
{
  "mcpServers": {
    "ecommerce-image-replicator": {
      "command": "D:\\MCP\\ecommerce-image-replicator-mcp\\.venv\\Scripts\\python.exe",
      "args": [
        "-I",
        "-B",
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
        command: 'D:\MCP\ecommerce-image-replicator-mcp\.venv\Scripts\python.exe'
        args:
          - -I
          - -B
          - -m
          - image_replicator
          - --project-root
          - 'D:\MCP\ecommerce-image-replicator-mcp'
        env:
          NO_PROXY: "localhost,127.0.0.1,::1"
          no_proxy: "localhost,127.0.0.1,::1"
```

保存后重启当前客户端管理的 MCP 子进程。使用上述稳定入口后，常规升级和回滚沿用原配置，待维护成功后重新连接，核对实际加载版本与预期一致。确认出现 `ecommerce-image-replicator`，请 Agent 只读列出工具并读取 `replicator://input-contract`。能发现 12 个工具、读到工作区模式后核对 `provider=seedance` 和 `credential_name=ZHENZHEN_IMAGE_API_KEY`。发现成功不能证明密钥有效。不要用出图测试连通性。若未出现，先核对当前配置档、安装路径和启动账号，再请维护者[诊断](#维护)。

## 升级

v0.1.7、v0.1.8、v0.1.9、v0.1.10、v0.1.11、v0.1.12、v0.1.13 的正式 Git 安装可升至 v0.1.14。v0.1.13 受管包需由维护者核实原记录和接管条件。保存工作和原 `run_id`，等任务结束，停用所有共用该安装的 MCP 和自动拉起功能。仍有写入、来源不明、曾直接解压覆盖或有未处理改动时先停下，交给维护者。

**后续单文件版**　先停服，打开目标版本入口，输入原安装目录并选择「升级」。逐行填写全部工作区和自定义状态根，每组以空行结束。确无工作区才输入 `NONE`。默认回车保护本地改动，仅经授权的维护者可输入 `OVERWRITE` 备份后覆盖允许的 Git 改动。确认实例与范围后输入 `YES`，核对「完成 已通过」、目标版本和备份号。未完成时保持停服，不再次提交。

**维护者 · v0.1.14**　按[下载](#下载)准备独立工具。确认空间、权限和备份目录，列全实际业务工作区及状态目录。将示例工作区改为实际路径，多目录传给 `-Workspace` 路径数组，自定义状态根另传 `-StateDir`。工具会保留配置、原环境、任务和产物。

默认执行安全升级。若本地修改导致停止，先核对并处理。只有在备份核实且明确获准覆盖非敏感、可恢复的已跟踪改动时，才在同一命令末尾追加 `-Overwrite`，备份的改动不会自动套用到新版。两种方式只选一种。

```powershell
& 'D:\MCP-tools\replicator-v0.1.14\scripts\upgrade.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp' -Tag v0.1.14 -ExpectedCommit '23db390215679d615adb6685834c6b4dad9ace51' -BackupRoot 'D:\MCP-backups' -Workspace 'D:\EcommerceImageReplicator'
```

检查退出码为 0、`UPGRADE_OK`、目标版本和提交。按备份 ID 保留本次完整备份及 `record.json`，再按[维护](#维护)复核。遇 `UPGRADE_FAILED`、中断或 `PENDING`，保持停服。后者可能涉及上次切换，按 `previous.backup_id` 定位上次记录，不删锁、不重复升级。

**维护者 · Windows 包升级**　按[安装](#安装)设置启动器与材料。获准后先识别受支持的旧 Git 安装或带 `.eir-install.json` 的受管包实例，未知来源或内容冲突时停止。沿用上面的停写、备份和恢复要求，包清单不扩大覆盖权限。跨版本包升级在 `$verified` 中加入 `PreviousPins` 指向原版可信记录。指定安装目录外的 `$backup`、全部工作区 `$workspace` 和状态根 `$state`，多目录用数组，无外置状态根时省略 `-StateDir $state`。执行 `& $launcher @verified -Action upgrade -ProjectDir $app -BackupRoot $backup -Workspace $workspace -StateDir $state -Tag $trusted.tag -ExpectedCommit $trusted.target`。保存返回的 `record`，成功及中断按上文处理。

## 维护

需要停用时，在客户端禁用该服务并关闭自动拉起。遇故障先保存任务号，向维护者提供版本、发生时间、失败阶段和脱敏错误码。不要发送密钥、原始日志或私有图片。

**单文件入口创建的实例**　保留安装目录同级 `.eir-<实例标识>\<目标标签>` 整个目录。删除原下载件后仍可双击其中的 `Maintenance.exe`，选择离线，再选「检查安装」。保持停服并保护新增数据。由维护者确认原版本安全且数据兼容后，选「按原记录回滚」或「核对中断记录」，核对本次备份编号与原版后输入 `YES`。确认「完成 已通过」及原版本再按下文复查。若无匹配记录、材料缺失或结果不明，保留现场。卸载仅在另获授权后选择「卸载程序并保留数据」。

**维护者 · Windows 包维护**　按创建记录时的版本使用同批包外入口和可信材料，勿混用下方 Git 版命令。诊断和卸载当前版本先移除 `$verified` 中的 `PreviousPins`，恢复受管包时重新加入对应原版记录。诊断用 `& $launcher @verified -Action diagnose -ProjectDir $app`。停服、保护新增数据并确认可恢复后，将 `$record` 设为本次记录绝对路径，断网运行 `& $launcher @verified -Action rollback -ProjectDir $app -Record $record`。材料不足不联网补齐。卸载仅在获准并停服后用 `& $launcher @verified -Action uninstall -ProjectDir $app`。各动作按下方对应标志复核。

**维护者 · 只读诊断**　用原工具核对安装、依赖和协议。需要核实业务路径时补充实际 `-Workspace`、`-StateDir`，处理中断时用 `-Record` 指定对应记录的绝对路径。

```powershell
& 'D:\MCP-tools\replicator-v0.1.14\scripts\diagnose.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp'
```

退出码为 0 且显示 `DIAGNOSE_OK` 后逐项查看结果。未检查项不算通过。若状态未知、记录不符或出现 `DIAGNOSE_FAILED`，保留现场，先查明原因。

**维护者 · 离线回滚**　保持停服，先保护新增数据。确认原版本安全、数据仍兼容，保留了本次工具、完整备份和原解释器，才用本次记录恢复升级前的实际版本。不要用旧数据库覆盖新增任务。材料缺失、数据不兼容或上次回滚中断时停止并交给项目维护者。

```powershell
& 'D:\MCP-tools\replicator-v0.1.14\scripts\rollback.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp' -Record (Read-Host '本次 record.json 的绝对路径')
```

退出码为 0 且 `ROLLBACK_OK` 对应原提交和备份 ID 才可继续。出现 `ROLLBACK_FAILED` 或 `RECOVERY_MISSING` 时保持停服，核对同一备份的恢复材料，不能拼用其他记录。

**升级或回滚后**　先核对版本、依赖、协议、工作区和数据，再重启客户端的 MCP。复查输入契约、状态目录和工具，用原 `run_id` 调用 `get_run`，确认旧任务和成功图片可见后恢复使用。若未找到，请核查原工作区和绑定。保留密钥、未决回执和成功产物，已提交或结果未知的请求不得重放。

**维护者 · 卸载**　明确获准后停服，先迁出自建文件，保护配置、业务数据和恢复材料。确认安装路径及移除范围后执行。

```powershell
& 'D:\MCP-tools\replicator-v0.1.14\scripts\uninstall.ps1' -ProjectDir 'D:\MCP\ecommerce-image-replicator-mcp'
```

退出码为 0 且显示 `UNINSTALL_OK` 后核对保留项。默认保留配置、任务、产物、恢复材料和共享环境。删除客户端注册或彻底清理数据须另行授权。遇 `UNINSTALL_FAILED` 时核实已移除的文件，不递归删除安装目录。

## 使用

在一个已授权的项目目录放入 `references/detailpages/01.png`、`products/my-product.png` 和描述产品事实的 `brief/product.md`，将该目录的绝对路径告诉 Agent。可以直接发送下面的请求。

> 请读取输入契约和 prepare_inputs，用 inspect_inputs 检查当前项目，只选择第一张参考图。保留原构图、动作和画风，按产品图调整品牌配色。用 prepare_run 和 preflight_run 检查后告诉我选图、费用风险和 run_id，先不要执行。

确认选图和产品事实。**执行会把图片及相关文字发给外部供应商，分析和绘图都可能收费。** 仅在允许外发并明确授权后，让 Agent 对该 `run_id` 调用 `execute_run`。返回 `scheduled` 仅表示已调度。

请 Agent 间隔调用 `get_run` 查看进度。成功后按返回的工作区和相对路径，到 `artifacts/` 查看成品。遇阻塞或结果未知时保留原任务及成功图，先查询并核对回执，不盲目重试。详见 [Agent 使用指南](docs/guidebook-of-ecommerce-image-replicator-mcp.md)。
