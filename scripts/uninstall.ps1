#Requires -Version 7.0
<#
.SYNOPSIS
停服后仅卸载已确认的程序和专属依赖，保留用户数据。
.DESCRIPTION
-ProjectDir <安装目录> [-Workspace <目录数组>] [-StateDir <目录数组>] [-UvPath <绝对路径>]
从固定维护副本执行一次。非零退出查看 stage 和 recovery。
#>
$tokens = $args
$operation = 'uninstall'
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
    [Console]::Error.WriteLine('{"code":"TOOL_SOURCE_INVALID","marker":"UNINSTALL_FAILED","stage":"工具来源","switched":false,"backup_verified":false,"recovery":"请重新取得同一固定提交的干净工具副本。"}')
    exit 1
}
. "$PSScriptRoot/maintenance-entry.ps1"
exit $LASTEXITCODE
