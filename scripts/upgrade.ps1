#Requires -Version 7.0
<#
.SYNOPSIS
关闭相关 MCP 后，在原 Git 安装目录升级，保留原环境。
.DESCRIPTION
请按 MANUAL.md 先核对独立工具副本。在普通 PowerShell 7 中运行一次。
-ProjectDir <安装目录> -Tag v0.1.12 -ExpectedCommit <完整提交> -BackupRoot <备份目录> -Workspace <项目目录>
无项目且无历史任务时可用 -NoWorkspace 代替 -Workspace。
多项目用 -Workspace 目录数组，自定义状态根用 -StateDir。显式直连用 -ProxyMode direct。
显式 -Overwrite 保存并还原两层源码改动，默认安全模式。
原版材料与本次 record.json 在外部备份目录。仅 UPGRADE_OK 后重启。失败立即停止，查看 stage 和 recovery。自动化调用请传递 $LASTEXITCODE。
#>
$tokens = $args
$operation = 'upgrade'
# Verify the shared entry before dot-sourcing it, even for assume-unchanged files.
try {
    $ErrorActionPreference = 'Stop'
    if ($env:REPLICATOR_BUNDLE) {
        if ((Split-Path $PSScriptRoot) -ne $env:REPLICATOR_BUNDLE) { throw 'wrong bundle' }
    } else {
        $files = 'maintenance-entry.ps1','maintenance.py'
        $tracked = @(git -C $PSScriptRoot ls-files -v --error-unmatch -- @files 2>$null)
        if ($LASTEXITCODE -or $tracked.Count -ne 2 -or ($tracked -cnotmatch '^H ')) { throw 'unverified entry' }
        git -C $PSScriptRoot diff --quiet HEAD -- @files 2>$null
        if ($LASTEXITCODE) { throw 'mixed entry' }
    }
} catch {
    [Console]::Error.WriteLine('{"code":"TOOL_SOURCE_INVALID","marker":"UPGRADE_FAILED","stage":"工具来源","switched":false,"backup_verified":false,"recovery":"请重新取得同一固定提交的干净工具副本。"}')
    exit 1
}
. "$PSScriptRoot/maintenance-entry.ps1"
exit $LASTEXITCODE
