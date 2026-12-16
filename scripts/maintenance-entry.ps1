# Dot-sourced only by the two maintenance scripts. Accept raw tokens so that
# parameter binding cannot prompt or print the caller's values before our try.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$clock=[Diagnostics.Stopwatch]::StartNew()
function Write-MaintenanceResult($result, $rc) {
    if ($rc -ne 0) {
        $result | Add-Member marker ($operation.ToUpperInvariant() + '_FAILED') -Force
    }
    $result | Add-Member elapsed_ms $clock.ElapsedMilliseconds -Force
    $json=ConvertTo-Json -InputObject $result -Compress -Depth 6
    if ($rc -ne 0) { [Console]::Error.WriteLine($json) } else { $json }
}
try {
    $required = if ($operation -eq 'upgrade') {
        'ProjectDir','Tag','ExpectedCommit','BackupRoot'
    } else { 'ProjectDir','Record' }
    $allowed = $required + @('Workspace','StateDir','ProxyMode')
    if ($operation -eq 'upgrade') { $allowed += 'NoWorkspace','Overwrite' }
    $options = @{}
    for ($i = 0; $i -lt $tokens.Count; $i++) {
        $key = $tokens[$i]
        if ($key -isnot [string] -or $key -notmatch '^-(?<name>[a-z]+):?$') { throw 'key' }
        $name = $Matches.name
        if ($name -notin $allowed -or $options.ContainsKey($name)) { throw 'binding' }
        if ($name -in 'NoWorkspace','Overwrite') {
            $value = $true
            if ($i+1 -lt $tokens.Count -and ($tokens[$i+1] -is [bool] -or $tokens[$i+1] -is [switch])) {
                $i++
                $value = [bool]$tokens[$i]
            } elseif ($key.EndsWith(':')) { throw 'switch' }
            $options[$name] = $value
            continue
        }
        $i++
        if ($i -ge $tokens.Count) { throw 'missing' }
        $values = @($tokens[$i])
        if (!$values.Count) { throw 'empty' }
        foreach ($v in $values) {
            if ($v -isnot [string] -or [string]::IsNullOrWhiteSpace($v) -or $v.StartsWith('-')) {
                throw 'value'
            }
        }
        if ($name -in 'Workspace','StateDir') {
            $options[$name] = $values
        } else {
            if ($values.Count -ne 1) { throw 'scalar' }
            $options[$name] = $values[0]
        }
    }
    foreach ($name in $required) {
        if (!$options.ContainsKey($name)) { throw 'required' }
    }
    $mode = if ($options.ContainsKey('ProxyMode')) { $options.ProxyMode } else { 'environment' }
    # Culture-sensitive comparisons can ignore soft hyphens and embedded NULs.
    if ($mode -cmatch '[^A-Za-z]') { throw 'mode' }
    if ([StringComparer]::OrdinalIgnoreCase.Equals($mode, 'direct')) {
        $mode = 'direct'
    } elseif ([StringComparer]::OrdinalIgnoreCase.Equals($mode, 'environment')) {
        $mode = 'environment'
    } else { throw 'mode' }
    $params = @{
        action = $operation
        project = $options.ProjectDir
        proxy_mode = $mode
        workspaces = @()
        states = @()
    }
    if ($options.ContainsKey('Workspace')) { $params.workspaces = $options.Workspace }
    if ($options.ContainsKey('StateDir')) { $params.states = $options.StateDir }
    if ($operation -eq 'upgrade') {
        $params.overwrite = $options.ContainsKey('Overwrite') -and [bool]$options.Overwrite
        $params.tag = $options.Tag
        $params.commit = $options.ExpectedCommit
        $params.backup = $options.BackupRoot
        $params.empty = $options.ContainsKey('NoWorkspace') -and [bool]$options.NoWorkspace
        if ($params.empty -eq ($params.workspaces.Count -gt 0)) { throw 'scope' }
    } else {
        $params.record = $options.Record
    }
} catch {
    Write-MaintenanceResult ('{"code":"PARAMETER_INVALID","stage":"参数预检","switched":false,"backup_verified":false,"recovery":"请核对入口、必填参数、目录数组及 -ProxyMode 选项，修正后再执行。"}' | ConvertFrom-Json) 1
    exit 1
}
try {
    $python = & uv python find --system 3.12 2>$null
    if ($LASTEXITCODE -ne 0 -or !$python) { throw 'Python 3.12' }
    $payload = ConvertTo-Json -InputObject $params -Depth 4 -Compress
    $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($payload))
    $lines = @(& $python -I -B -X utf8 (Join-Path $PSScriptRoot 'maintenance.py') $payload --entry 2>$null)
    $rc = $LASTEXITCODE
    if (!$lines.Count) { throw 'Missing result' }
    $result = $lines[-1] | ConvertFrom-Json -ErrorAction Stop
    if ($rc -ne 0) {
        if (!$result.code -or !$result.stage -or !$result.recovery) { throw 'Invalid diagnostic' }
        Write-MaintenanceResult $result $rc
        exit $rc
    }
    if ($result.status -ne 'passed') { throw 'Missing success' }
    Write-MaintenanceResult $result 0
    exit 0
} catch {
    Write-MaintenanceResult ('{"code":"ENTRY_FAILED","stage":"入口预检","switched":"unknown","backup_verified":"unknown","recovery":"请检查 uv、系统 Python 3.12 和维护工具路径，核对现场后重试。"}' | ConvertFrom-Json) 1
    exit 1
}
