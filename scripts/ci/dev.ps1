#requires -Version 7.4
# 第二层，单元和组件测试。
& "$PSScriptRoot/pr.ps1" -Level dev
exit $LASTEXITCODE
