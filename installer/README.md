# Windows 独立维护入口

供维护者本地构建和验证。当前入口尚未作为正式发行物发布。沿用[项目维护核心](../scripts/maintenance.py)和 [Windows 安装契约](../openspec/specs/windows-installer/guide.md)，不给成员增加全局依赖。原有 PowerShell 入口、Git 安装和受管包继续有效。

## 构建

在 Windows x64 项目根使用已按锁准备的开发环境。按 [ADR-002](../openspec/specs/windows-installer/ADR-002-windows-installer.md)核对 Inno Setup 7.1.1 x64 官方安装包、签名和实际 ISCC。引导用 [Python 3.14.11 官方 Windows x64 嵌入包](https://www.python.org/downloads/release/python-31411/)，保留官方原件和许可。维护和应用仍使用 Windows 包中的私有 Python 3.12.14。构建端复用开发环境的 jsonschema，成员端引导只使用标准库。

新候选由已有工作流调用 [构建脚本](../scripts/ci/installer.ps1)。第三层使用 probe 验证编译和交接，第四层使用 build 将目标提交和三包摘要嵌入入口，再把最终 EXE 纳入冻结清单。上一版受管包记录单独内嵌。演练使用隔离确认，不能充当已发布记录。不能把候选、探测件或示例交给成员。

下列示例只用于回放 v0.1.14 等已公开应用的历史材料。示例假定维护者已在项目缓存的 installer-input 中准备编译器、运行包、独立可信记录和同版应用附件。请使用未占用的输出目录。

```powershell
$InputDir = Join-Path $PWD '.cache/installer-input'
uv run --no-sync python scripts/build_installer.py `
    --compiler "$InputDir/compiler/ISCC.exe" `
    --runtime "$InputDir/python-3.14.11-embed-amd64.zip" `
    --pins "$InputDir/release.json" `
    --previous "$InputDir/previous.json" `
    --files "$InputDir/files" `
    --output "$InputDir/output"
if ($LASTEXITCODE -ne 0) { throw '构建未通过' }
```

- release.json 是从受控渠道独立取得的正式应用记录。files 仅含发行证明 release-evidence.json、wheel、源码包和 Windows ZIP。目标须与项目版本一致。previous.json 是需要接管的旧受管包记录，仅验证 Git 升级或首装可省略。切勿从未知 ZIP 自制记录。
- 构建助手按本地 Schema 和实际项目约束校验，确认编译器、引导包及发行材料后才编译。公共脚本不改动。输出的 EXE 大小与摘要仅用于本地复核。公开前仍须完成正式授权、冻结、适用签名和渠道验收。

## 正式版团队交付

1. v0.1.14 未发布安装 EXE。后续版本正式公开后，维护者核对固定标签、完整提交、验收作业、EXE、三包和证明。按 [CI 与发布](../docs/CI-CD.md) 复用原批次验证结果。仅从受控环境运行 `uv run --no-sync python scripts/export_record.py <正式标签> <完整提交>` 导出正式记录。不要以下载目录中的同名文件替代。
2. 经授权将确认的 UTF-8 记录独立放至成员的 `%LOCALAPPDATA%\ecommerce-image-replicator-mcp\releases\<正式标签>\release.json`。维护者先核对原始 EXE 的名称、摘要、大小、来源标记及适用的签名和策略。要求签名且未通过时停止，不能修改已冻结入口或降低系统防护。
3. 成员只取固定版本的原版 EXE，按下文双击操作。联网获取应用材料使用固定公开下载路径，无需 GitHub 账号或 API。离线备用由维护者备齐下列材料和独立记录，保留现有工作区、状态、旧密钥、备份与原工具。首次运行后保留实例旁的维护目录。
4. 用普通账号在适用渠道先验收，检查删除下载件后仍可维护，升级后和离线恢复后均从 Host 确认工具、输入契约和旧任务。未通过时保持停服。真实发布及现场结果只按授权写入本地对应标签实施副本。

## 验证操作

1. 原生向导默认离线。首次使用轻量入口时，明确选择联网才会获取官方引导包及固定版本应用材料。备用离线布局把匹配的嵌入 ZIP、files 和已备齐目标与原版锁定依赖的 uv 缓存 cache 放在 EXE 旁。缺件停止，不自动换源。不得把未核实的缓存交给成员。
2. 选择已有实例时输入其原绝对路径。首装可以采用当前用户的默认目录。仅查看状态不准备应用。关闭相关 Host 后确认操作，逐行输入工作区和自定义状态根。确无工作区才输入 NONE。升级默认保护修改，仅获授权的维护者输入 OVERWRITE。最后输入 YES 确认。
3. 程序切换前，在应用同级的 `.eir-<实例摘要前16位>/<目标标签>/` 保留 Maintenance.exe、匹配的运行包、实例路径、发行记录、已核实附件和独立工具。请保留整个目录。应用的虚拟环境可能引用其中的解释器。卸载默认保留配置、数据和恢复材料。
4. 检查或恢复时双击该实例对应版本的 Maintenance.exe，选择离线。未完成操作先核对中断记录。按本次备份编号选择回滚，恢复实际原版。若原版由旧脚本接管，继续使用当时的原工具与记录。不要跨目录搬运记录。安装来源不明、文件占用、回执不符或原材料缺失时保持停服，保留现场交给维护者。
5. 成功以维护工具的业务结果为准。安装、升级和恢复均由原核心核对依赖、版本、协议及适用的数据保护条件。按提示重新连接 Host，另验已有任务。无需重放任务或调用供应商。

## 定向复验

```powershell
uv run --no-sync python -m pytest tests/test_installer.py -q
```

真实入口只在隔离实例验证。分别记录来源、操作、原版和目标、业务回执及本地结果。删除测试下载件并确认临时目录消失后，再从持久入口执行离线恢复。普通成员权限、真实 Host、发布签名、正式渠道和完整历史矩阵按授权分层验证。
