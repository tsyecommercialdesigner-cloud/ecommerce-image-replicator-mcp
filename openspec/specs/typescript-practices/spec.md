# typescript-practices Specification

## Purpose

为集成项目中实际存在的 TypeScript 代码定义统一且可验证的风格与类型约束，区分语言约定、框架选择及运行通道，避免将某个框架或编码助手的行为推广为所有项目要求。

详细说明见 [guide.md](guide.md)。

## Requirements

### Requirement: 适用范围与命名
项目 SHALL 只对 TypeScript 代码应用本分类，采用指南中的文件、标识符及测试命名默认值，格式入口和既有框架例外明确记录。

#### Scenario: 适用范围与命名验收
- **WHEN** 项目无 TypeScript 或框架要求固定名称
- **THEN** 标为不适用或保留有依据的名称，不增加无关工具链。

### Requirement: 函数与文档
项目 SHALL 保持单一职责，按指南控制函数长度与参数数量，对外方法提供 JSDoc，注释解释原因。

#### Scenario: 函数与文档验收
- **WHEN** 函数超过默认预算或错误被捕获
- **THEN** 拆分或说明例外；不得空 catch 吞错或保留失效注释代码。

### Requirement: 类型与配置
项目 SHALL 校验 unknown 输入，禁止 any 逃避类型约束；按真实语义定义可选属性和枚举，隔离秘密及环境配置。

#### Scenario: 类型与配置验收
- **WHEN** 外部数据或配置进入接口
- **THEN** 收窄并验证类型，保留缺失与 undefined 的语义差异，不泄露或硬编码凭据。

### Requirement: 日志错误与验证
项目 SHALL 按运行边界使用日志和错误契约，对生成与人工代码执行相同实际检查。

#### Scenario: 日志错误与验证验收
- **WHEN** 项目并非 NestJS 或只完成 AI 审阅
- **THEN** 不强加 NestJS 依赖，不以助手指令代替 lint、类型检查、测试和契约验证。

### Requirement: 包管理与严格类型检查
项目 SHALL 默认使用 pnpm 并固定版本、提交 pnpm-lock.yaml，通过冻结锁文件安装；启用 TypeScript strict 并将实际类型检查纳入 CI。已有 npm 等项目可保留有依据的兼容路径。

#### Scenario: 新项目与既有项目
- **WHEN** 选择包管理器或调整类型配置
- **THEN** 分别验证依赖复现与类型检查，不能认为 pnpm 自动增强类型；记录既有工具链例外且不静默迁移锁文件。
