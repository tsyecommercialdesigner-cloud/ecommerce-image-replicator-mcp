# Independent launcher. Obtain this file and the record through the trusted channel.
param(
    [Parameter(Mandatory)][string]$Pins,
    [Parameter(Mandatory)][string]$Files,
    [Parameter(Mandatory)][string]$Tools,
    [Parameter(Mandatory)][ValidateSet('install','upgrade','diagnose','rollback','uninstall')][string]$Action,
    [string]$PreviousPins,
    [string[]]$Workspace,
    [string[]]$StateDir,
    [hashtable]$Publishers = @{},
    [Parameter(ValueFromRemainingArguments)][string[]]$Arguments
)
$ErrorActionPreference = 'Stop'
# Pass each path as a separate native argument, including paths containing spaces.
foreach ($name in 'Workspace','StateDir') {
    if ($PSBoundParameters.ContainsKey($name)) {
        $Arguments = @($Arguments) + @("-$name") + $PSBoundParameters[$name]
    }
}
try {
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Windows x64 required' }
    $Pins = (Resolve-Path -LiteralPath $Pins).Path
    $Files = (Resolve-Path -LiteralPath $Files).Path
    $Tools = [IO.Path]::GetFullPath($Tools)
    $r = Get-Content -LiteralPath $Pins -Raw -Encoding UTF8 | ConvertFrom-Json
    if ((Split-Path $Pins) -eq $Files -or $r.platform -ne 'windows-x86_64' -or
        $r.repository -ne 'tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp' -or
        !$r.published -or $r.packages.Count -ne 3 -or $r.target -cnotmatch '^[a-f0-9]{40}$') { throw 'record' }
    if ((Get-FileHash -LiteralPath "$Files/release-evidence.json").Hash -ne $r.evidence_sha256) { throw 'evidence' }
    $zip = $null
    foreach ($p in $r.packages) {
        if ($p.name -ne [IO.Path]::GetFileName($p.name)) { throw 'name' }
        $file = Get-Item -LiteralPath "$Files/$($p.name)"
        if ($file.Length -ne $p.size -or (Get-FileHash -LiteralPath $file.FullName).Hash -ne $p.sha256) { throw 'asset' }
        if ($p.name.EndsWith('-windows.zip')) { $zip = $file.FullName }
    }
    if (!$zip) { throw 'zip' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (!(Test-Path -LiteralPath $Tools)) { [IO.Compression.ZipFile]::ExtractToDirectory($zip,$Tools) }
    $archive = [IO.Compression.ZipFile]::OpenRead($zip)
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $entries = @{}
        foreach ($item in $archive.Entries) {
            $path = [IO.Path]::GetFullPath((Join-Path $Tools $item.FullName))
            if (!$path.StartsWith($Tools+'\','OrdinalIgnoreCase') -or $entries.ContainsKey($path)) { throw 'path' }
            $entries[$path] = $true
            $stream = $item.Open()
            try { $original = [BitConverter]::ToString($hash.ComputeHash($stream)) } finally { $stream.Dispose() }
            $stream = [IO.File]::OpenRead($path)
            try { $actual = [BitConverter]::ToString($hash.ComputeHash($stream)) } finally { $stream.Dispose() }
            if ($actual -ne $original) { throw 'changed component' }
        }
        foreach ($item in Get-ChildItem -LiteralPath $Tools -Force -Recurse) {
            if ($item.DirectoryName -like '*\__pycache__' -and $item.Extension -eq '.pyc') { continue }
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                (!$item.PSIsContainer -and !$entries.ContainsKey($item.FullName))) { throw 'unexpected file' }
        }
    } finally { $archive.Dispose(); $hash.Dispose() }
    if ((Get-FileHash -LiteralPath "$Tools/scripts/maintenance-entry.ps1").Hash -ne $r.bootstrap_sha256) { throw 'bootstrap' }
    foreach ($name in $Publishers.Keys) {
        $signature = Get-AuthenticodeSignature -LiteralPath "$Tools/$name"
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $Publishers[$name]) { throw 'publisher' }
    }
    $old = $env:REPLICATOR_PREVIOUS
    $saved = $env:REPLICATOR_BUNDLE,$env:REPLICATOR_RELEASE_RECORD,$env:REPLICATOR_RELEASE_FILES
    try {
        $env:REPLICATOR_BUNDLE,$env:REPLICATOR_RELEASE_RECORD,$env:REPLICATOR_RELEASE_FILES = $Tools,$Pins,$Files
        $env:REPLICATOR_PREVIOUS = $PreviousPins
        & "$Tools/private/pwsh/pwsh.exe" -NoLogo -NoProfile -NonInteractive -File "$Tools/scripts/$Action.ps1" @Arguments
        exit $LASTEXITCODE
    } finally {
        $env:REPLICATOR_PREVIOUS = $old
        $env:REPLICATOR_BUNDLE,$env:REPLICATOR_RELEASE_RECORD,$env:REPLICATOR_RELEASE_FILES = $saved
    }
} catch {
    [Console]::Error.WriteLine("包外检查失败，请核对可信材料、发布者、来源标记和系统策略，联系维护者。$($_.Exception.Message)")
    exit 1
}
