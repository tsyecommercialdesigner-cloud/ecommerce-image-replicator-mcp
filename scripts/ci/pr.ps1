#requires -Version 7.4
param([Parameter(Mandatory)][ValidateSet('dev','main')][string]$Level)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
Push-Location -LiteralPath (Join-Path $PSScriptRoot '../..')
try {
    $scope = 'regular'
    if ($env:GITHUB_ACTIONS -eq 'true') {
        if ($env:GITHUB_EVENT_NAME -cnotin 'pull_request','merge_group' -or
            $env:LEVEL -cne $Level -or !$env:GITHUB_STEP_SUMMARY) {
            throw '当前事件或检查层级不符合候选计划。'
        }
        python scripts/ci_policy.py --confirm
        $scope = $env:SCOPE
    } else {
        # 本地复用已有开发环境，不改动已安装依赖。
        uv lock --check
        uv pip check
    }

    # check.py 为两组测试分别创建本次 JUnit，失败或没有执行用例时返回非零。
    uv run --no-sync python scripts/check.py --level $Level --scope $scope
    $reports = $env:CHECK_REPORTS ?? '.cache/validation'
    $report = Get-Content -LiteralPath (Join-Path $reports "$Level.json") -Raw | ConvertFrom-Json
    $groups = if ($Level -eq 'dev') { 'unit','component' } else { 'contract','integration' }
    foreach ($group in $groups) {
        $item = $report.categories.$group
        if ($item.exit -ne 0 -or $item.tests -le 0) { throw "$group 无有效结果。" }
        $line = "- $Level / $scope / $group · $($item.tests) passed · $($report.sha)"
        Write-Host $line
        if ($env:GITHUB_ACTIONS -eq 'true') {
            Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY -Value $line
        }
    }
} catch [System.Management.Automation.NativeCommandExitException] {
    Write-Warning $_.Exception.Message
    exit $_.Exception.ExitCode
} finally {
    Pop-Location
}
