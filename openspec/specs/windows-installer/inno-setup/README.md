# Inno Setup 单文件入口模板

[公共脚本](setup.iss)提供 [Python 直接引导](#python-直接引导)和已构建 EXE 两种模式。后者负责把一个经核验的维护入口放在当前用户目录，提供简体中文向导、可选开始菜单快捷方式和卸载注册。适用范围是 Windows x64 上的首次部署。示例安装一份文本，实际项目提供自己的维护程序。已有安装、旧版迁移、升级与恢复交给[项目维护逻辑](../ADAPTER_CONTRACT.md)。此模板不直接覆盖已有目录。

按 [ADR-002](../ADR-002-windows-installer.md)评估是否采用。Agent Skills 默认整包交付，确需 EXE 也可采用更简单的等效入口。无状态技能无需独立工具。MCP Server 保留 L1 至 L3 分级，L3 要求自包含独立维护程序。已有 Python 逻辑可继续复用。未选用本模板的项目无需安装 Inno Setup。

## 编译最小示例

**正式构建基线为 Inno Setup 7.1.1 x64。** 沿用同版公共脚本时可复用 [ADR-002 原生 Windows 验收记录](../ADR-002-windows-installer.md#正式基线的验收依据)。以下示例供维护者验证环境、排查问题或按[长期版本维护策略](../ADR-002-windows-installer.md#长期版本维护策略)复验，无需每个项目重复运行。

使用[官方 x64 发行件](https://github.com/jrsoftware/issrc/releases/tag/is-7_1_1)和配套简体中文语言文件。先核对来源、许可、安全公告、安装包摘要和 Pyrsys B.V. 发布者签名。按 ADR-002 核实实际调用的 `ISCC.exe` 路径及文件摘要，版本号相同仍需区分 x86 与 x64 编译器。下例使用默认机器级路径，其他安装位置须指向已核验的编译器。

在隔离的 Windows x64 测试账号中，从模板根目录启动 64 位 PowerShell 执行。输出位于本次新建的临时目录。维护仓库内复验时分别进入两类模板根目录执行。

```powershell
$ErrorActionPreference = 'Stop'
$Compiler = Join-Path $env:ProgramFiles 'Inno Setup 7\ISCC.exe'
$Version = & $Compiler --version
if ($LASTEXITCODE -ne 0 -or "$Version".Trim() -ne '7.1.1') { throw '检查编译器版本' }
$Source = (Resolve-Path '.\openspec\specs\windows-installer\inno-setup\project.example.iss').Path
$Out = Join-Path $env:TEMP ("Inno 试编译 " + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Out | Out-Null
& $Compiler -ni "-O$Out" $Source
if ($LASTEXITCODE -ne 0) { throw '示例编译失败' }
$Id = 'OpenSpec-Inno-Demo-bd728cea'
$Exe = Join-Path $Out "$Id-0.0.1-win-x64.exe"
Get-FileHash -LiteralPath $Exe -Algorithm SHA256
```

## Windows 专项验证

仅在确认本次源文件、全新输出目录及本机策略允许后继续。示例默认不签名，策略拦截时停止，不解除安全限制。下列步骤在同一窗口完成，先测试错误路径，然后核对正常安装、重复安装、卸载和非受管文件保留。出现异常时保留现场，不对已有目录重试。静默参数仅用于隔离验证。

```powershell
$App = Join-Path $env:LOCALAPPDATA $Id
$Key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\${Id}_is1"
$Marker = Join-Path $App 'demo.txt'
$Keep = Join-Path $App 'keep.txt'
$Other = Join-Path $Out 'other'
if ((Test-Path -LiteralPath $App) -or (Test-Path -LiteralPath $Key)) { throw '已有同名安装' }
function Invoke-InnoExample([string]$File, [int]$Expected, [string]$Extra = '') {
    $Options = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP- $Extra"
    $Process = Start-Process -FilePath $File -ArgumentList $Options -PassThru -Wait
    if ($Process.ExitCode -ne $Expected) { throw "意外退出码 $($Process.ExitCode)" }
}
Invoke-InnoExample $Exe 7 ('/DIR="' + $Other + '"')
if ((Test-Path -LiteralPath $Other) -or (Test-Path -LiteralPath $App) -or
    (Test-Path -LiteralPath $Key)) { throw '错误目标出现写入' }
Invoke-InnoExample $Exe 0
$ExpectedHash = (Get-FileHash -LiteralPath $Source -Algorithm SHA256).Hash
if ((Get-FileHash -LiteralPath $Marker -Algorithm SHA256).Hash -ne $ExpectedHash -or
    (Get-ItemProperty -LiteralPath $Key).DisplayVersion -ne '0.0.1') { throw '安装内容或注册不符' }
New-Item -ItemType File -Path $Keep -Value 'retain' | Out-Null
Invoke-InnoExample $Exe 7
if ((Get-FileHash -LiteralPath $Marker -Algorithm SHA256).Hash -ne $ExpectedHash) { throw '发生覆盖' }
$Uninstaller = Join-Path $App 'unins000.exe'
Invoke-InnoExample $Uninstaller 0
for ($i = 0; $i -lt 30 -and (Test-Path -LiteralPath $Uninstaller); $i++) { Start-Sleep -Seconds 1 }
if ((Test-Path -LiteralPath $Marker) -or (Test-Path -LiteralPath $Key) -or
    (Test-Path -LiteralPath $Uninstaller) -or
    (Get-Content -LiteralPath $Keep -Raw) -cne 'retain') { throw '卸载边界异常' }
'入口示例通过。未验收业务安装、签名、真实 Host 或离线恢复。'
```

记录编译器、平台、脚本和产物摘要、各步退出码及状态。核实只剩本轮的 `keep.txt` 后移除该测试文件及空目录，清理本轮输出目录，再测另一副本。也可直接销毁隔离环境。勿递归删除成员目录。首次专项与项目[分层验收](../ACCEPTANCE.md)分开记录，示例不得发布。

## Python 直接引导

Python MCP Server 优先用此模式复用自己的维护工具。已构建 EXE 及独立技能沿用[原入口](#接入实际项目)。两种模式共用 `setup.iss`，仅在项目脚本显式定义 `PythonDirect` 时包含 [python-direct.iss](python-direct.iss)。维护逻辑由项目提供，公共脚本不写应用目录、不注册卸载器、不创建持久快捷方式。

### 项目构建输入

校验项目配置和独立发行记录后，在项目 `installer/project.iss` 中静态绑定以下输入。示意中的占位值必须替换。构建仍用上面的 ISCC，禁止直接编译包含文件。

```iss
#define ProjectType "mcp-server"
#define EntryId "example-maintenance"
#define EntryName "Example Maintenance"
#define EntryVersion "1.0.0"
#define TargetArch "x64"
#define PythonDirect
#define PayloadSource AddBackslash(SourcePath) + "maintenance.zip"
#define PayloadSHA256 "<经独立核对的维护 ZIP SHA-256>"
#define RuntimeVersion "<已批准且确有官方嵌入包的 x.y.z>"
#define RuntimeBytes 0
#define RuntimeSHA256 "<经独立核对的运行包 SHA-256>"
; 仅对允许原生 HTTPS 自动重定向的在线入口去掉下一行的注释
; #define EnableRuntimeDownload
#include "..\openspec\specs\windows-installer\inno-setup\setup.iss"
```

- 运行包为官方 Windows x64 原件 `python-<RuntimeVersion>-embed-amd64.zip`。填写准确字节数和两个 SHA-256 值（各 64 个十六进制字符）。固定版本、平台、ABI、下载来源、原件长度和摘要相互对应。不要猜测 Python 3.12.14 的嵌入包地址。
- 项目维护 ZIP 根下提供 `bootstrap.py` 与已锁定、获准分发的运行依赖。不得含未获授权的运行时或 VC DLL。先审查两个 ZIP 的实际清单和解压后空间，排除越界、链接、设备名、大小写冲突、重名及异常膨胀，再将可信摘要绑定到构建。前置核验有缺口就不要启用。用户提供的任意包不能作为引导输入。
- `PayloadSHA256` 与编译载荷必须相符。按原规则核验最终 EXE 与适用签名，独立建立对入口的信任。同一入口默认只用本地材料。仅当项目允许原生下载自动跟随重定向时启用在线选项。要求逐跳域名约束时使用已验证的受控获取方式或保留现有入口。摘要不代替来源与发行资格。

### 操作与交接

1. 双击后选择来源。默认离线，从 EXE 同目录读取匹配文件名的运行包。联网选项仅在编译启用时可见，固定访问 `https://www.python.org/ftp/python/<RuntimeVersion>/<运行包文件名>`。不允许输入 URL、切换全局 Python 或失败后跨渠道重试。维护者可用 `/Bootstrap=online` 或 `/Bootstrap=offline` 预选，静默测试同样适用。
2. 入口核对独立临时副本的长度和摘要，再以 `ArchiveExtraction=full` 分目录展开。用私有 `python.exe -I -B -S` 执行绝对路径的 `bootstrap.py`，工作目录为临时工具目录。项目需按嵌入式解释器的 `._pth` 和隔离参数验证实际导入，按需从已核验的脚本目录定位依赖，不依赖用户环境、当前目录搜索或 `pip`。
3. 参数为 `--mode`、`--launcher`（本次启动的外层 EXE）、`--runtime-archive`、`--maintenance-archive`（两个临时 ZIP 路径）和 `--entry-version`。项目按[适配接口](../ADAPTER_CONTRACT.md)识别实例，提供操作确认及结果。离线仅用本地完整材料与独立可信证据。切换前保留并验证应用外的长期维护入口、运行包、原版与恢复记录。工具如需生成个人离线包，自行完成组装及复验。
4. 引导程序同步等待，项目在完成请求核对、业务复验和结果展示后才可返回零。失败返回非零，入口停止并提示，静默模式安装准备失败为 7。重新打开先检查中断现场。所有临时路径只在本次交接中有效，不从这里异步启动后续维护。入口退出零不单独证明安装或升级成功。

## 接入实际项目

本节仅适用于已构建 EXE 模式，不定义 `PythonDirect`。

1. 按[接入指南](../guide.md)校验项目 TOML 与同版 Schema，再复核项目语义和发行证据。以校验过的配置、固定版本发行记录和构建清单为依据，逐项映射下表。脚本不解析 TOML。禁止直接插入外部文本、凭据、下载地址、命令或未经审阅的包含文件。
2. 仅在项目尚无入口时以 [project.example.iss](project.example.iss) 为起点创建 `installer/project.iss`。移除 `DemoOnly` 及全部示例值，按表定义宏，在 `[Code]` 中实现下述两个函数。最后一行改为 `#include "..\openspec\specs\windows-installer\inno-setup\setup.iss"`。只改项目文件，公共脚本按同版契约更新。
3. 从项目根将上例的 `$Source` 换成项目脚本，使用新的输出目录，仅执行编译部分。核对实际文件名、内容、适用签名和最终摘要。维护入口文件必须已经完成适用签名再计算摘要。按渠道核实外层 EXE 和卸载器的签名。禁止将示例或中间文件混入发布目录。

| 编译输入 | 来源与限制 |
|---|---|
| `ProjectType`、`TargetArch` | 对应 `project.type` 与 `installer.architecture`。仅接受 `agent-skills` 或 `mcp-server`、`x64`、用户范围及 Inno Setup 7.1.1 x64。真实适用范围须另行验证。 |
| `EntryId`、`EntryName` | 从稳定项目标识和必要实例标识确定唯一 AppId，跨版本不变。限 ASCII 字母、数字和连字符，避开设备名、示例及其他实例。名称用安全展示文本，明确是维护入口。 |
| `EntryVersion` | 发行记录中的入口版本，用数字和点。输出为 `<EntryId>-<EntryVersion>-win-x64.exe`。业务目标版本另行核实。 |
| `PayloadSource`、`PayloadSHA256` | 静态绑定一份受控的本地 EXE 绝对路径及独立核实的 SHA-256 十六进制值。冻结构建输入。不能从待测文件临时计算预期值。仅文本示例自算摘要用于比对复制结果。 |
| 可选宏 | 定义 `StartMenuEntry` 创建当前用户的快捷方式，省略时项目需说明如何打开入口。需要签名时 `SigningProfile` 指向构建环境预先批准的 SignTool 名称，使用受控的编译器参数绑定，严禁写入私钥。 |

项目提供以下只读检查。使用静态绑定，缺少实现时项目构建应失败。禁止用无条件放行的函数交付。

- `function CheckEntryInstall(Target: String): String;` 先确认实例、路径、链接目标、权限、材料和恢复入口。仅在允许首次部署时返回空串，否则返回可操作的中文原因。模板另检查目录和卸载键冲突，拒绝偏离当前用户的固定位置。
- `function CanRemoveEntry(Target: String): Boolean;` 仅在确认归属、授权范围、无占用且不再依赖该入口恢复时返回真。缺少依据时拒绝。卸载仅移除本入口受管文件。应用或技能卸载由项目另行确认。

接入时以无业务副作用的本地测试文件和测试函数分别验证两种判定，另试错误摘要、缺少函数和错误类型。预期拒绝时不得覆盖旧文件或误报成功。编译器与安装器退出码分开解释。入口校验未完成时模板保留非零退出码 20，安装准备受阻为 7。仅在本次完整安装结束且核对文件和注册后才确认入口就绪。

模板不自动运行载荷。需要连续引导的项目可在已核验入口后交接，逐项核对[请求与回执](../ADAPTER_CONTRACT.md#请求与结果)，并独立复验实际技能或协议。按[官方安装顺序](https://jrsoftware.org/ishelp/topic_installorder.htm)，执行 `[Run]` 时卸载日志已经落盘，不能依赖它撤销业务变更。遇到故障时报告实际状态，保留原包、受保护数据及恢复入口。诊断按需启用受控日志，归档前脱敏。
