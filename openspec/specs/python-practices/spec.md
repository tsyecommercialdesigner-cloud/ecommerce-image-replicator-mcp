# python-practices Specification

## Purpose

为集成项目的 Python 源码与脚本提供可复用且可验证的风格、类型、资源和工具链约定，区分运行时版本、静态检查与实际行为，支持已有项目有依据的兼容与渐进迁移。

详细说明见 [guide.md](guide.md)。

## Requirements

### Requirement: 工具链与版本
项目 SHALL 在开发环境默认用 uv `0.12.9` 统一管理 Python 版本和项目依赖，配合 Ruff 和 Pyright；未显式声明 Python 版本时使用 3.12.14，显式版本和有依据的既有工具链优先。

#### Scenario: 工具链与版本验收
- **WHEN** 版本范围、解释器或工具配置存在差异
- **THEN** 先核对并记录适用版本，不静默覆盖；Pyright按对应语言版本配置，开发、CI和部署一致。

#### Scenario: Python 或 uv 安全更新
- **WHEN** 安全公告涉及项目使用的解释器、uv 或随包 Python 组件
- **THEN** 按[企业版 Python](guide.md#企业版-python)核对影响，验证精确解释器、锁定安装、实际导入及安全恢复。需改变解释器补丁版本时同步项目声明和验证证据，禁止自动退回已失去批准的版本。

#### Scenario: 受管设备使用 IT 提供的 Python 和 uv
- **WHEN** 企业版需要本地 Python 环境
- **THEN** 按[企业版 Python](guide.md#企业版-python)核对 IT 通过 uv 统一管理的解释器路径和补丁版本。安装或维护调用 uv 时按实测范围核验能力，自动按锁准备项目独立环境。日常可直接使用已验证的虚拟环境入口。工具缺失或策略不允许时停止并联系 IT，不另装 uv 或擅自下载解释器。

#### Scenario: 自包含交付 Python 应用或维护工具
- **WHEN** 生成并验收各平台的发行物
- **THEN** 发布端按选定的解释器补丁版本和各自锁定的依赖构建，随包提供私有解释器或等效嵌入运行时。应用与维护工具分别验证原生扩展和资源加载，成员无需系统 Python、uv 或 pip。

#### Scenario: Python 项目使用用户已有的 uv
- **WHEN** 非自包含渠道确需使用成员已有的 uv
- **THEN** 项目解释器精确到补丁版本，以 `uv.lock` 复现依赖，CI/CD 精确锁定 uv。用户已有 uv 按[实测下限与能力](guide.md#用户环境的-uv-预检)检查，不强制与 CI 同版。企业版解释器仅按 IT 政策取得，不要求成员替换系统 Python。

### Requirement: Python 工具链安装验收

使用 Python 工具链的项目 SHALL 按[Python 工具链安装验收](guide.md#python-工具链安装验收)在[第三层集成测试](../engineering-practices/spec.md#requirement-四级-ci-固定触发边界)中安装锁定的 uv 和受管 CPython，核对虚拟环境实际使用的基础解释器，按锁重建依赖并验证项目入口。既有工具链例外须提供等效证据。

#### Scenario: 运行器已有同版本 Python
- **WHEN** 系统解释器或旧虚拟环境也能满足版本声明
- **THEN** 仍须证明受管解释器来自本次安装，项目进程使用预期环境。来源不符、依赖缺失或需要重新解析并修改锁文件时验收失败。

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
