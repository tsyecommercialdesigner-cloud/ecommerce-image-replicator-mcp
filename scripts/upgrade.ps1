#Requires -Version 7.0
<#
.SYNOPSIS
关闭相关 MCP 后，在原 Git 安装目录升级，保留原环境。
.DESCRIPTION
请按 MANUAL.md 先核对独立工具副本。在普通 PowerShell 7 中运行一次。
-ProjectDir <安装目录> -Tag v0.1.9 -ExpectedCommit <完整提交> -BackupRoot <备份目录> -Workspace <项目目录>
无项目且无历史任务时可用 -NoWorkspace 代替 -Workspace。
多项目用 -Workspace 目录数组，自定义状态根用 -StateDir。显式直连用 -ProxyMode direct。
失败立即停止，查看 stage 和 recovery。自动化调用请传递 $LASTEXITCODE。
#>
$tokens = $args
$operation = 'upgrade'
. "$PSScriptRoot/maintenance-entry.ps1"
exit $LASTEXITCODE
