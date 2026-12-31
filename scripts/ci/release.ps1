#requires -Version 7.4
# 第四层沿用 validate.yml 的作业隔离。凭据、草稿及发布只由上游工作流管理。
param([Parameter(Mandatory)][ValidateSet('full','build','install')][string]$Stage)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:GITHUB_EVENT_NAME -cne 'workflow_dispatch' -or
    $env:GITHUB_REF -cne 'refs/heads/main' -or $env:GITHUB_JOB -cne $Stage -or
    $env:GITHUB_WORKFLOW_REF -cne "$env:GITHUB_REPOSITORY/.github/workflows/release.yml@refs/heads/main" -or
    !$env:GITHUB_STEP_SUMMARY) { throw '仅允许受控发布验收工作流调用。' }

Push-Location -LiteralPath (Join-Path $PSScriptRoot '../..')
try {
    # release.py 的 plan 已核对版本、锁文件、目标历史及第三层候选。
    $size = switch (git rev-parse --show-object-format=storage) {
        'sha1' { 40 }
        'sha256' { 64 }
        default { throw 'Unknown Git format' }
    }
    if ($env:TARGET -cnotmatch "^[0-9a-f]{$size}$" -or $env:TARGET -match '^0+$' -or
        (git rev-parse HEAD) -cne $env:TARGET) {
        throw '当前检出与本仓库发布目标不符。'
    }
    switch ($Stage) {
        'full' {
            uv run --no-sync python scripts/check.py --level e2e
            uv run --no-sync python scripts/check.py --level release
            $auditOptions = @()
            if ($env:TAG -cin @('v0.1.13', 'v0.1.14', 'v0.1.15')) {
                $pillow = uv run --no-sync python -c "from importlib.metadata import version; print(version('pillow'))"
                if ($pillow -ceq '13.0.0') {
                    $auditOptions = @('--ignore-vuln', 'CVE-2026-137940')
                    $note = "$env:TAG only · Pillow 13.0.0 · CVE-2026-137940 accepted for unused ImageMath integer division/modulo. See GHSA-rr9w-vmjp-9cg9."
                    Write-Warning $note
                    Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY -Value $note
                }
            }
            uv run --no-sync pip-audit @auditOptions
        }
        'build' {
            if (Test-Path -LiteralPath dist) { throw '构建目录必须为全新目录。' }
            uv build
            python scripts/windows_bundle.py --fetch
            & "$PSScriptRoot/installer.ps1" -Stage build
        }
        'install' {
            # 下载步骤已核对冻结摘要。再确认安装和 stdio 探测未改变附件。
            $before = (Get-FileHash -Path 'dist/*' -Algorithm SHA256).Hash
            uv run --no-sync python scripts/verify_candidate_install.py dist
            $after = (Get-FileHash -Path 'dist/*' -Algorithm SHA256).Hash
            if (Compare-Object $before $after) { throw '安装验证期间发行物发生变化。' }
        }
    }
    Add-Content -LiteralPath $env:GITHUB_STEP_SUMMARY -Value "- $Stage · $env:TAG · $env:TARGET · passed"
} catch [System.Management.Automation.NativeCommandExitException] {
    Write-Warning $_.Exception.Message
    exit $_.Exception.ExitCode
} finally {
    Pop-Location
}
