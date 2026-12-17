# Spec Delta

## MODIFIED Requirements

### Requirement: 合入门禁
项目 SHALL 默认采用单人维护模式，由维护者本人、Agent 与 CI/CD 协作完成评审。维护者核对 Agent 的评审结论、适用检查和未验证项，不要求其他人 Review 或外部 Reviewer 批准。合入前核对当前提交的评审结论、必需 CI 与阻塞问题处理情况，按已有授权合入并复验。main 要求通过 PR 及 GitHub Actions 来源的必需 `quality`，不得绕过保护。

#### Scenario: 合入门禁验收
- **WHEN** 维护者本人、Agent 与 CI/CD 已完成适用评审，必需检查通过且阻塞问题已解决
- **THEN** 在已有合并授权内继续，不因缺少其他人的 Review 或作者不能批准自己的 PR 而停滞。如实记录评审证据，不伪造平台审批。

#### Scenario: 平台仍要求他人审批
- **WHEN** 实际分支保护或组织策略仍要求外部批准
- **THEN** 报告与单人维护模式的配置冲突，由有权限维护者调整适用策略或满足现有要求，不擅自绕过平台门禁。

#### Scenario: 主分支候选门禁不可确认
- **WHEN** 候选发生变化，或必需 `quality` 缺失、未成功、来源错误或仅对应旧候选
- **THEN** 暂停合入，核对当前候选的评审与对应事件的实际检查结果。不得用同名状态、本地成功、旧结果或发布授权代替门禁。

### Requirement: main / dev / feature 分支管理
项目 SHALL 保持 main 稳定可发布，以 dev 作为开发集成分支。每个需求使用从已同步远端且纳入必要 main 变更的 dev 创建的 feature/<需求名> 分支，完成后通过 PR/MR 合回 dev，再由 dev 通过 PR/MR 合入 main。项目 SHALL NOT 在 main 直接开发或将 feature/* 直接合入 main。

#### Scenario: 开发与集成
- **WHEN** 开始一个功能或需求
- **THEN** 从已同步远端且纳入必要 main 变更的 dev 创建语义明确的 feature/* 分支，如 feature/login。按改动完成本地检查与评审，向 dev 提 PR。功能分支推送和面向 dev 的 PR 均不创建常规 CI。

#### Scenario: 发布候选合入
- **WHEN** dev 已通过当前推送的适用检查并准备合入 main
- **THEN** 仅经 dev → main PR 推进。PR 和适用合并队列分别对各自候选执行 Windows 与 Linux 契约和集成检查，按单人维护评审与必需门禁合入。

#### Scenario: 开发分支收到推送
- **WHEN** 功能合入 dev 或 dev 收到其他推送
- **THEN** 在 Windows 执行单元与组件检查。失败暂停推进，成功后可继续积累功能，无须立即合入 main。

#### Scenario: 主分支合入后复验
- **WHEN** main 收到合入推送，即使文件树与已验候选相同
- **THEN** 对实际 SHA 独立执行 Windows 与 Linux 契约和集成检查并核对 `quality`。失败或结果不明时不得发布。成功后仍须另获发布授权，只有受控入口执行全量验收和 CD。

#### Scenario: 仅文档变更
- **WHEN** dev 推送或 main 各事件的差异符合工程规范条款 C
- **THEN** 可在该事件所属层内裁剪，核实当前提交的实际文档检查结果，保留必需门禁。范围无法确认时执行本层常规检查。
