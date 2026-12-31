# Proposal

## Why

日常 stdio 入口已固定，但成员仍需手工准备维护材料、运行脚本和保留下载目录。Windows 受管包的虚拟环境还可能依赖工具目录中的解释器，误删会影响启动及恢复。

## What Changes

- 引用现有 Inno Setup 7.1.1 x64 公共 PythonDirect 入口，用独立的嵌入式解释器引导已有 Windows 包。
- 按实例状态和明确授权调用现有 L3 维护核心，沿用安全升级、显式覆盖和按记录回滚。
- 线上只获取固定目标，离线缺件即停。切换前核验应用外长期维护入口，核对业务结果后才提示重启。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `installation-lifecycle` 增加本项目 Windows 入口、独立维护和结果交接要求，保留原有脚本入口和历史证据。

## Impact

涉及 installer、构建助手、维护入口、定向测试和维护者说明。复用项目 Schema 及现有三包证据。发布流水线、正式签名与分发、历史矩阵扩展和成员手册在后续变更处理。本次不改 Host、运行时服务、业务库或已发布附件。
