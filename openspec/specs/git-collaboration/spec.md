# git-collaboration Specification

## Purpose

为集成项目提供与语言和 Agent Harness 无关的提交及 PR 协作基准，以真实差异、检查和评审证据组织交付，同时明确当前授权、合入门禁与发布之间的边界。

详细说明见 [guide.md](guide.md)。

## Requirements

### Requirement: 提交信息
项目 SHALL 按实际暂存差异使用 Conventional Commits，scope 来自实际模块，subject 简明描述动作并遵循团队约定。

#### Scenario: 提交信息验收
- **WHEN** 生成提交信息
- **THEN** 核对改动与验证事实，标记破坏性变更；未获授权不得提交。

### Requirement: PR 范围与证据
项目 SHALL 保持 PR 目标聚焦，按模板说明问题、行为变化、需求及实际验证，执行受影响的真实检查。

#### Scenario: PR 范围与证据验收
- **WHEN** 检查未配置、未运行或失败
- **THEN** 明确记录，不填虚假通过，不强制使用某一语言或助手的命令。

### Requirement: 评审责任
项目 SHALL 核对需求、接口、边界、权限、安全及适用性能问题；命名、类型和格式依据实际检查结果判断。

#### Scenario: 评审责任验收
- **WHEN** 使用 AI 或 Harness 规则辅助评审
- **THEN** 人工核验结论并补齐未覆盖内容，不把规则文件当作质量保证。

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

### Requirement: 长期分支按需同步
项目 SHALL 分别检查 main 与 dev 的提交历史和实际内容差异，不把 SHA 一致作为日常开发、合并或发布验收的硬条件。长期 dev → main 默认使用 merge commit 保留祖先关系；main 存在 dev 尚未包含的实际变更时 SHALL 及时回同步。正式发布后可按需快进对齐，但不是每次合并后的必做步骤。

#### Scenario: 仅合并历史不同
- **WHEN** dev → main 合并后仅多出合并提交，相关文件内容一致
- **THEN** 记录差异性质，继续从 dev 开发，不为 SHA 不同强制同步或重跑完整 CI/CD；验证复用仍按工程规范核对相关输入。

#### Scenario: main 存在独有实际变更
- **WHEN** main 上的紧急修复、配置或文档更新尚未进入 dev
- **THEN** 通过面向 dev 的同步 PR 合入所需变更，保留 dev 独有提交，验证冲突处理及受影响行为；不通过重置或强推消除分叉。

#### Scenario: 正式发布后选择快进
- **WHEN** 正式发布完成，已有授权包含 dev 对齐且平台策略允许直接更新
- **THEN** 刷新远端状态，确认 dev 是 main 的祖先且无独有提交后执行快进；不满足条件则保留现状并走适用同步 PR，不伪造快进或绕过保护。普通合并授权不自动包含直接更新 dev 的授权，已有明确授权无需重复确认。
