# python-practices Specification

## Purpose

为集成项目的 Python 源码与脚本提供可复用且可验证的风格、类型、资源和工具链约定，区分运行时版本、静态检查与实际行为，支持已有项目有依据的兼容与渐进迁移。

详细说明见 [guide.md](guide.md)。

## Requirements

### Requirement: 工具链与版本
项目 SHALL 默认采用 uv + Ruff + Pyright；未显式声明 Python 版本时使用 3.12.14，显式版本和有依据的既有工具链优先。

#### Scenario: 工具链与版本验收
- **WHEN** 版本范围、解释器或工具配置存在差异
- **THEN** 先核对并记录适用版本，不静默覆盖；Pyright按对应语言版本配置，开发、CI和部署一致。

#### Scenario: Python 项目使用用户已有的 uv
- **WHEN** 安装或维护程序选择 Python 与 uv
- **THEN** 项目解释器精确到补丁版本，以 `uv.lock` 复现依赖，CI/CD 精确锁定 uv。用户已有 uv 按[实测下限与能力](guide.md#用户环境的-uv-预检)检查，不强制与 CI 同版。项目解释器可独立安装，无需替换系统 Python。

### Requirement: 命名与文档
项目 SHALL 采用 PEP 8 基础命名和统一格式，保持函数单一职责并为公开接口说明参数、返回、异常及副作用。

#### Scenario: 命名与文档验收
- **WHEN** 审查新增或生成代码
- **THEN** 执行与人工代码相同检查，以清晰职责判断拆分，不机械规定函数行数。

### Requirement: 类型与数据
项目 SHALL 为公开接口和关键边界标注类型，新项目使用 Pyright strict；限制 Any 和无说明忽略，外部输入运行时校验。

#### Scenario: 类型与数据验收
- **WHEN** 输入来自外部或第三方缺少类型
- **THEN** 验证实际数据并在最小边界补充类型，不用 cast、排除代码或忽略诊断伪造通过。

### Requirement: 异常日志与资源
项目 SHALL 捕获可处理异常并保留异常链，日志脱敏；明确编码和路径基准，可靠关闭资源。

#### Scenario: 异常日志与资源验收
- **WHEN** 异常、路径变化或提前退出
- **THEN** 报告真实失败，不吞错，不依赖Host工作目录，不遗留本次资源。

### Requirement: 异步与取消
项目 SHALL 按需采用异步，避免阻塞事件循环，明确超时、取消及清理行为。

#### Scenario: 异步与取消验收
- **WHEN** 任务超时或取消
- **THEN** 按真实状态恢复和释放资源，不把本地取消等同外部副作用已撤销。

### Requirement: 验证与兼容
项目 SHALL 使用锁定工具与实际配置，分别报告格式、lint、类型、测试和集成结果；已有项目渐进迁移须明确覆盖和依据。

#### Scenario: 验证与兼容验收
- **WHEN** 仅静态检查通过或没有Python代码
- **THEN** 不得宣称行为或Host验收通过；无Python的纯指令项目标为不适用。

### Requirement: 集成边界
MCP Python 实现 SHALL 保持协议 stdout 纯净、日志写 stderr，校验 SDK 边界类型并按协议映射错误。

#### Scenario: 集成边界验收
- **WHEN** 异步工具包含同步I/O
- **THEN** 使用适用异步接口或受控隔离，验证错误、取消和资源释放，不把普通日志写入协议通道。
