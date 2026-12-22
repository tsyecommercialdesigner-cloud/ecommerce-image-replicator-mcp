#Requires -Version 7.0
<#
.SYNOPSIS
按本次升级的 record.json 恢复原程序与环境，保留当前业务数据。
.DESCRIPTION
请按 MANUAL.md 先核对独立工具副本。在普通 PowerShell 7 中运行一次。
-ProjectDir <安装目录> -Record <原升级记录>
多项目用 -Workspace 目录数组，自定义状态根用 -StateDir。显式直连用 -ProxyMode direct。
原目录丢失仍需指定原路径。格式 2 用原工具。只在 ROLLBACK_OK 后重启。失败立即停止，查看 stage 和 recovery。自动化调用请传递 $LASTEXITCODE。
#>
$tokens = $args
$operation = 'rollback'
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
    [Console]::Error.WriteLine('{"code":"TOOL_SOURCE_INVALID","marker":"ROLLBACK_FAILED","stage":"工具来源","switched":false,"backup_verified":false,"recovery":"请重新取得同一固定提交的干净工具副本。"}')
    exit 1
}
. "$PSScriptRoot/maintenance-entry.ps1"
exit $LASTEXITCODE
