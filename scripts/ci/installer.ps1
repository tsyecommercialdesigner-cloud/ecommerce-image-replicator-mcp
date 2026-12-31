#requires -Version 7.4
param([ValidateSet('probe','build','runtime')][string]$Stage='probe')
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
$work = Join-Path $PWD '.cache/installer-input'
New-Item -ItemType Directory -Force $work | Out-Null
function Get-PinnedInput($url, $hash) {
    $file = Join-Path $work ($url.Split('/')[-1])
    if (!(Test-Path -LiteralPath $file)) {
        curl.exe -q -fsSL --retry 2 --max-time 180 -o $file $url
    }
    if ((Get-FileHash -LiteralPath $file).Hash -ne $hash) { throw '安装构建输入不符' }
    return $file
}
$runtime = Get-PinnedInput 'https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip' '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
if ($Stage -eq 'runtime') { return }
$setup = Get-PinnedInput 'https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe' '8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0'
$sig = Get-AuthenticodeSignature -LiteralPath $setup
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Pyrsys B\.V\.') { throw '编译器发布者不符' }
$compiler = Join-Path $work 'compiler'
if (Test-Path $compiler) { throw '请使用新构建目录' }
$p = Start-Process -FilePath $setup -ArgumentList @('/PORTABLE=1','/CURRENTUSER','/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/NOICONS',('/DIR="'+$compiler+'"')) -PassThru -WindowStyle Hidden -Wait
if ($p.ExitCode) { throw '无法准备固定编译器' }
uv run --no-sync python scripts/build_installer.py --compiler "$compiler/ISCC.exe" --runtime $runtime --output "$work/out" --stage $Stage
if ($Stage -eq 'build') {
    $exe = Get-Item "$work/out/*.exe"
    $status = (Get-AuthenticodeSignature -LiteralPath $exe.FullName).Status
    if ($status -notin 'Valid','NotSigned') { throw '入口签名异常' }
    Write-Host "Windows installer Authenticode $status"
    Copy-Item -LiteralPath $exe.FullName -Destination dist
}
