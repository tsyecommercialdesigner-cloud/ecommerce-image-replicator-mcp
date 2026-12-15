#Requires -Version 7.0
<#
.SYNOPSIS
按本次升级的 record.json 恢复原程序与环境，保留当前业务数据。
.DESCRIPTION
请按 MANUAL.md 先核对独立工具副本。在普通 PowerShell 7 中运行一次。
-ProjectDir <安装目录> -Record <原升级记录>
多项目用 -Workspace 目录数组，自定义状态根用 -StateDir。显式直连用 -ProxyMode direct。
失败立即停止，查看 stage 和 recovery。自动化调用请传递 $LASTEXITCODE。
#>
$tokens = $args
$operation = 'rollback'
. "$PSScriptRoot/maintenance-entry.ps1"
exit $LASTEXITCODE
