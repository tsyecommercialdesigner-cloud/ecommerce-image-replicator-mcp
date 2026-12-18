# typescript-practices Specification

## Purpose

统一 TypeScript 与 JavaScript 的 Node.js 和包管理要求，并为 TypeScript 代码规定风格、类型检查与验证方式。

详细说明见 [guide.md](guide.md)。

## Requirements

### Requirement: 适用范围与命名
项目 SHALL 将本分类的 Node.js 和包管理要求应用于实际使用该工具链的 TypeScript 与 JavaScript 项目。TypeScript 专属的命名、格式和类型规则仅适用于 TypeScript 代码，记录既有框架例外。

#### Scenario: 适用范围与命名验收
- **WHEN** 项目无 TypeScript 或框架要求固定名称
- **THEN** 跳过不适用的 TypeScript 要求或保留有依据的名称，纯 JavaScript 项目无需引入 TypeScript 编译器。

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

### Requirement: Node.js 版本与包管理器

项目 SHALL 默认使用 Node.js `24.24.0`，Windows 上由 NVM for Windows `2.0.1` 安装和选择版本。使用配套 npm 安装普通版 pnpm `11.25.0`，按项目锁文件复现依赖。

#### Scenario: 新建 TypeScript 或 JavaScript 项目
- **WHEN** 准备开发、构建或发布环境
- **THEN** 先核对实际 Node.js 和 npm，再验证普通版 pnpm 的来源与精确版本。项目不得依赖独立版 pnpm 管理解释器，不因 npm 安装 pnpm 而改换项目锁文件。

### Requirement: Node.js 工具链安装验收

使用 Node.js 工具链的项目 SHALL 按[Node.js 工具链安装验收](guide.md#nodejs-工具链安装验收)在[第三层集成测试](../engineering-practices/spec.md#requirement-四级-ci-固定触发边界)中实际安装并核验 Node.js、配套 npm 和项目包管理器，冻结安装依赖并验证交付入口。Windows 默认经 NVM for Windows 安装和选版。

#### Scenario: 项目目录改变实际工具版本
- **WHEN** 切换 Node.js 或进入项目目录后，同名入口、全局前缀或项目配置可能改变命令解析
- **THEN** 复核实际进程及包管理器来源和版本。发现预装工具替代、未经批准的版本切换或锁文件不匹配时停止。纯 JavaScript 项目验证运行行为，无需增加 TypeScript 编译步骤。

### Requirement: 包管理与严格类型检查
项目 SHALL 默认使用 pnpm，在开发、构建和发布环境固定版本并提交 pnpm-lock.yaml，通过冻结锁文件安装；含 TypeScript 源码时启用 strict 并将实际类型检查纳入 CI。已有 npm 等项目可保留有依据的兼容路径。

#### Scenario: 新项目与既有项目
- **WHEN** 选择包管理器或调整类型配置
- **THEN** 分别验证依赖复现和适用的类型检查。记录既有工具链例外且不静默迁移锁文件。

#### Scenario: Node.js 安全更新
- **WHEN** nvm、Node.js、npm 或 pnpm 的安全修复影响项目
- **THEN** 按[企业版 Node.js](guide.md#企业版-nodejs)区分候选版本与正式批准版本，验证锁定安装、运行入口、原生模块及受影响的网络行为。仅允许回退到仍获安全批准且经验证兼容的运行时。

#### Scenario: 受管设备运行 TypeScript 构建产物或 JavaScript 入口
- **WHEN** 企业版需要本地 Node.js
- **THEN** 按[企业版 Node.js](guide.md#企业版-nodejs)验证 IT 通过 nvm 管理的 Node.js 与已构建入口。需要安装依赖时检查 npm 安装的普通版 pnpm 或既有项目所需的包管理器，核实版本、锁格式与必要参数。不得要求成员安装编译器、擅自更换全局工具或借用其他项目的模块。

#### Scenario: 企业运行时与项目选版冲突
- **WHEN** 项目声明、全局命令转发或当前目录会触发未经批准的下载或版本切换
- **THEN** 停止相关操作并报告给 IT，不改项目锁和全局环境。使用获准的例外部署时复验同一入口及原生扩展。

#### Scenario: 自包含交付 TypeScript 应用或维护工具
- **WHEN** 生成并验收各平台的发行物
- **THEN** 在发布端完成锁定安装和编译，随包提供已构建入口、私有 Node.js 或等效运行时、运行依赖和资源。应用与维护工具分别验证模块加载和原生组件兼容性，成员无需全局 Node.js、包管理器或编译器。

#### Scenario: 用户机器已有 Node.js 或包管理器
- **WHEN** 非自包含渠道确需使用外部 Node.js 或包管理器
- **THEN** 按[分层版本策略](../engineering-practices/guide.md#工具链分层版本管理)核对所需运行时及包管理器的兼容性和实际能力。仅在组织允许的源码构建环境使用专属固定工具链。预构建交付无需安装未使用的编译工具。不得仅因全局版本与 CI 不同就强制替换。
