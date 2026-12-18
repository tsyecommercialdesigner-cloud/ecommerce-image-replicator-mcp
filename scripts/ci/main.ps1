#requires -Version 7.4
# 第三层，契约和集成测试。CI 另在干净环境验证工具链。
& "$PSScriptRoot/pr.ps1" -Level main
exit $LASTEXITCODE
