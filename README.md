# ecommerce-image-replicator-mcp

基于 Python LangGraph 的电商竞品图复刻 MCP，通过本地 stdio 提供输入准备、生成、恢复、验收和单图修订。
原始竞品图决定构图、关键对象与互动关系；用户产品图与有来源的增量适配产品文案和品牌主题。
默认沿用参考图艺术风格，允许不改变主旨的小幅创意差异。未知提交不自动重复绘图。

## 当前源码的供应商迁移（未发布）

读取 `replicator://input-contract` 确认连接。`provider=seedance` 时只使用 `ZHENZHEN_IMAGE_API_KEY`。默认 `zhenzhen-image-nb-3`，另有四款[静态图模型](docs/WORKFLOW.md#几何变换)。主分析和可选自动复核使用 `zhenzhen/gm-4-hydrogen`，备用分析使用 `zhenzhen/gm-helium`。默认人工复核。旧版工作区可本地查询，未决任务号留在原供应商。见[恢复指南](docs/guidebook-of-ecommerce-image-replicator-mcp.md)。

## 安装与使用

[使用手册](MANUAL.md)适用于 Windows 正式版 [v0.1.12](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/releases/tag/v0.1.12)。成员无需登录 GitHub 或安装 GitHub CLI。当前正式入口和候选 Windows 包的适用限制见[下载](MANUAL.md#下载)。

[安装](MANUAL.md#安装) · [配置](MANUAL.md#配置) · [升级](MANUAL.md#升级) · [维护与恢复](MANUAL.md#维护) · [首次使用](MANUAL.md#使用)

[发行与验收记录](docs/releases/v0.1.12.md)包含正式提交、附件摘要和验证范围。历史版本见[发行记录目录](docs/releases)。

## 任务级工作区

每个项目使用独立目录。授权前核对数据外发和费用，任务结果未知时先查原 `run_id`，避免重复收费。详见 [Agent 使用指南](docs/guidebook-of-ecommerce-image-replicator-mcp.md)、[消费端指令](output-docs/AGENTS.md)及[网络兼容说明](docs/NETWORK-COMPATIBILITY.md)。

## 相关资料

- [任务级工作区](docs/TASK-WORKSPACES.md) · [Host 模板](docs/hosts) · [Host 交付记录](docs/HOST-CONFIG-VALIDATION.md)
- [运行限制](docs/OPERATIONAL-LIMITS.md) · [Windows 路径检查](docs/WINDOWS-PATH-FIX.md) · [后台执行诊断](docs/BACKGROUND-EXECUTION.md)

- [保留验证](docs/UPGRADE-PRESERVATION.md)：Windows隔离验证v0.1.1→v0.1.2→v0.1.1，原文件内容/ACL及任务记录保留，未重复提交。
- [工作流契约](docs/WORKFLOW.md)与[复刻契约](docs/DESIGN-V2.md)：输入及验收边界。
- [验证记录](docs/VALIDATION.md)与[开发交接](docs/HANDOFF.md)：验证范围及历史决策。

## 开发验证

```powershell
uv sync --locked
if ($LASTEXITCODE -ne 0) { throw '锁定安装失败' }
uv run --no-sync python scripts/check.py
if ($LASTEXITCODE -ne 0) { throw '本地质量检查失败' }
```
