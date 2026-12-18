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

### Requirement: 模板建项与分支基线
项目 SHALL 从新仓库的同一初始提交建立 `main` 和 `dev`。通过 GitHub 模板建项时仅生成默认分支，保留新仓库的独立历史。

#### Scenario: 选择与核实仓库对象格式
- **WHEN** 创建独立仓库或接入已有 Git 历史
- **THEN** 项目 SHALL 默认以 SHA-256 新建仓库，克隆、派生或导入已有历史时沿用来源格式。已有 SHA-1 仓库保留原提交和引用。首次评审核实项目实际格式及新建例外原因，禁止为匹配模板而重建仓库或改写历史。

#### Scenario: 首次适配项目
- **WHEN** 新仓库只有初始 `main`
- **THEN** 从该提交创建 `dev`，再从 `dev` 创建 `feature/*`。首次适配依次通过面向 `dev` 和 `main` 的 PR 验收，建仓不豁免合入门禁。

#### Scenario: 首次适配 PR 核验模板版本
- **WHEN** Agent 初始化新项目并准备首次适配 PR
- **THEN** Agent SHALL 在项目功能分支按[模板基线说明](../../../TEMPLATE_SYNC.md#1-核实模板基线)自动核实并填写 `revision`，随首次适配送审。评审核对模板来源、项目初始快照、匹配证据与实际写入结果。无法确认时保留原值并注明原因，不得将项目初始提交当作模板提交。

#### Scenario: 目标分支已存在
- **WHEN** 接入已有仓库或发现模板同时生成了多个分支
- **THEN** 验证远端、默认分支及共同祖先，保留已有提交。历史无关时停止并报告，禁止强推、重置或强行合并无关历史。

### Requirement: 模板更新的分支与评审

项目 SHALL 遵循[模板更新评审](guide.md#模板更新评审)，按授权从项目最新 `dev` 创建 `feature/sync-template`，用独立 PR 迁移选定差异，保留独立历史与现有四级 CI 门禁。禁止将模板仓库直接合入项目、强推或重置项目分支。

#### Scenario: 业务开发或发布准备期间发现模板更新
- **WHEN** Agent 主动检查发现差异
- **THEN** Agent SHALL 先只读报告，不切换当前分支，不把变更混入业务提交、业务 PR 或发布候选。仅在有同步授权时开展独立迁移。提交、推送、提 PR、合并和修改远端规则分别遵守项目已有授权范围。

#### Scenario: 同步变更送审
- **WHEN** 从模板迁入规范或配置
- **THEN** PR 记录来源、三方版本、采纳和保留的内容、待处理项、验证结果及基线变动。按实际影响执行本层检查，不套用单手册回填流程。先经 `dev` 再经 `main` 的 PR 门禁，两次均须当前候选的 `quality` 成功后才能合入。模板同步不触发发布。

#### Scenario: 项目和模板使用不同的对象格式
- **WHEN** 评审跨格式的模板同步 PR
- **THEN** 在各自仓库核实模板基线与项目提交，按路径、类型、模式和原始内容审查差异。保留公共规范和 CI 脚本对两种格式的支持，不得将模板提交用作项目合并或发布证据。

#### Scenario: 基线漂移或撤销
- **WHEN** 合入前项目相关文件或基线已变化，或合入后需要撤销模板更新
- **THEN** 对当前候选重新比较、评审并验证。撤销时在新功能分支通过 PR 恢复对应内容及原基线，不丢弃后续独立修改。

### Requirement: 合入门禁
项目 SHALL 默认采用单人维护模式，由维护者本人、Agent 与 CI/CD 协作完成评审；不要求其他人 Review 或外部 Reviewer 批准。合入前核对当前合并候选的评审结论、[本层必需 CI](../engineering-practices/spec.md#requirement-四级-ci-固定触发边界) 与阻塞问题处理情况。测试未通过不得合并。

项目 SHALL 按[GitHub 合并前门禁](../engineering-practices/spec.md#requirement-github-合并前门禁)执行。`dev` 和 `main` 的 PR 均须核实当前候选的 `quality` 成功且对应正确测试层级。通过 GitHub 公开发行的项目必须启用覆盖两个分支且绑定 `quality` 与预期来源应用的分支 Rulesets。不支持 Rulesets 的私有仓库必须保留 [Agent 合并前核验](pr-review-guide.md#agent-合并前核验)，不得降低通过条件。

#### Scenario: 首次启用或迁移合并门禁
- **WHEN** 按项目根目录 `PROJECT_SETUP.md` 启用或迁移门禁
- **THEN** 公开发行项目 SHALL 按[分阶段配置](../../../PROJECT_SETUP.md#分阶段配置)先完成 `dev` 的 PR 核验和授权合并，再处理 `dev → main`。每阶段须当前候选的 `quality` 成功，获授权的 Agent 通过 `gh` 自动配置或复用规则并核实本分支实际覆盖和失败阻断。手动导入执行相同核验。提交 JSON 不会启用保护，配置规则不授予合并权限。私有仓库不支持时执行 Agent 核验并留证。

#### Scenario: 评审 CI 入口变更
- **WHEN** PR 变更工作流、[分层 CI 脚本](../engineering-practices/spec.md#requirement-分层-ci-脚本接入)或实际测试命令
- **THEN** 核实按目标分支调用 `dev.ps1` 或 `main.ps1`，未接入或测试失败时无法放行。合并授权不包含启动 `release.ps1` 的权限，本地记录不得替代当前 PR 的 `quality`。

#### Scenario: 区分合并与发布授权
- **WHEN** 核对[工作流接入规范](../engineering-practices/spec.md#requirement-github-actions-工作流接入)规定的检查
- **THEN** PR 门禁只接受指定 PR 工作流的 `quality`，采用合并队列时同时核对队列候选。发布前另核对 `release-quality`。两项检查及其授权均不得相互替代。

#### Scenario: Agent 核验当前候选
- **WHEN** Agent 准备合并指向 `dev` 或 `main` 的 PR
- **THEN** 核对源提交、目标基线、当前合并候选、事件、工作流、`quality` 来源、本层必需作业和结论。记录检查链接及授权依据。结果缺失、非成功、来源不符或内容过期时停止，不以手动运行、本地检查或旧候选的通过记录代替。

#### Scenario: 合入门禁验收
- **WHEN** 维护者本人、Agent 与 CI/CD 已完成适用评审，必需检查通过且阻塞问题已解决
- **THEN** 在已有合并授权内继续，不因缺少其他人的 Review 或作者不能批准自己的 PR 而停滞；如实记录评审证据，不伪造平台审批。

#### Scenario: 平台仍要求他人审批
- **WHEN** 实际分支保护或组织策略仍要求外部批准
- **THEN** 报告与单人维护模式的配置冲突，由有权限维护者调整适用策略或满足现有要求，不擅自绕过平台门禁。

### Requirement: main / dev / feature 分支管理
项目 SHALL 将 `main` 定义为稳定发布候选分支，将 `dev` 定义为开发集成分支。每个需求使用从已同步远端且纳入必要 main 变更的 dev 创建的 feature/<需求名> 分支，完成后通过 PR/MR 合回 dev，再由 dev 通过 PR/MR 合入 main。项目 SHALL NOT 在 main 直接开发或将 feature/* 直接合入 main。

#### Scenario: 开发与集成
- **WHEN** 开始一个功能或需求
- **THEN** 从已同步远端且纳入必要 main 变更的 dev 创建语义明确的 feature/* 分支，如 feature/login；完成适用评审和检查后以 dev 为 PR/MR 目标。

#### Scenario: 发布候选合入
- **WHEN** dev 中的累计变更准备合入 main
- **THEN** 创建 dev → main 的 PR/MR，契约测试、集成测试及评审均通过后按授权合入。合并后核对实际提交。只有通过完整发布验收并正式发布的 Release 才能标为稳定交付版本。

#### Scenario: 发布验收未通过
- **WHEN** `main` 候选未通过[发布前完整验收](../engineering-practices/spec.md#requirement-稳定发布候选与稳定交付版本)
- **THEN** 停止发布。从已同步的 `dev` 创建 `feature/*` 分支进行修复，依次通过两个 PR 门禁。重新发起发布时对修复后的目标执行完整第四层验收，不直接修改 `main`，不移动已有正式标签。

### Requirement: 长期分支按需同步
项目 SHALL 分别检查 main 与 dev 的提交历史和实际内容差异，不把 SHA 一致作为日常开发、合并或发布验收的硬条件。长期 dev → main 默认使用 merge commit 保留祖先关系；main 存在 dev 尚未包含的实际变更时 SHALL 及时回同步。正式发布后可按需对齐。远端 `dev` 和 `main` 的同步仍须通过 PR。

#### Scenario: 仅合并历史不同
- **WHEN** dev → main 合并后仅多出合并提交，相关文件内容一致
- **THEN** 记录差异性质，继续从 dev 开发，不为 SHA 不同强制同步或重跑完整 CI/CD；验证复用仍按工程规范核对相关输入。

#### Scenario: main 存在独有实际变更
- **WHEN** main 上的紧急修复、配置或文档更新尚未进入 dev
- **THEN** 通过面向 dev 的同步 PR 合入所需变更，保留 dev 独有提交，验证冲突处理及受影响行为；不通过重置或强推消除分叉。

#### Scenario: 发布后按需同步或更新合并基线
- **WHEN** 已授权在发布后同步 `dev`，或当前 PR 须纳入最新 `main` 基线
- **THEN** 刷新远端状态，需要更新 `dev` 时通过同步 PR 保留双方历史，按 `dev` 层级验证 `quality`。即使可以快进也不得直接推送。同步后重新核验受影响的合并候选。
