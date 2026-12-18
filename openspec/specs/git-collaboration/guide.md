# Git 协作指南

要求见 [主规范](spec.md)。

- 编写提交信息时读 [提交指南](commit-guide.md)。
- 创建或评审 PR 时读 [PR 与评审指南](pr-review-guide.md)。
- CI/CD 与发布细则见 [工程指南](../engineering-practices/guide.md)。

## 新项目的分支初始化

新建独立仓库默认选择 SHA-256。已有 SHA-1 仓库继续使用 SHA-1，包括从它克隆、派生或保留历史导入的副本。按 [PROJECT_SETUP.md](../../../PROJECT_SETUP.md) 核对建仓选择和实际结果。

GitHub 的 **Use this template** 会创建独立历史。不要选 **Include all branches**。确认新仓库的默认分支为 `main` 后，在 GitHub 从该分支创建 `dev`。首次开发前两者应指向同一提交。默认分支名称不符时，先核实组织策略并获授权后对齐，避免工作流找不到目标分支。

在新项目的本地克隆中核对以下结果。远端应指向新项目，不能指向模板仓库。

```powershell
git remote get-url origin
git rev-parse --show-object-format=storage
git fetch origin
git rev-parse origin/main origin/dev
git merge-base origin/main origin/dev
```

逐步检查退出码。记录 `sha1` 或 `sha256`，格式未知或与预期不符时先查明原因。全新项目的三个提交 ID 应相同。已有项目允许两端领先或落后，须有共同祖先。找不到共同祖先时先排除浅克隆或引用不全，再报告历史冲突，保留双方提交并由维护者决定如何迁移。禁止强推或强行拼接历史。

首次适配从 `origin/dev` 创建 `feature/project-setup`，按[分支职责与合并路线](#分支职责与合并路线)依次提 PR。Agent 在该分支按[模板基线说明](../../../TEMPLATE_SYNC.md#1-核实模板基线)自动核实 [.template.json](../../../.template.json)。仅在原值为 `null` 且唯一确认实际版本时填写 `revision`。在首次适配 PR 分别记录项目初始提交和模板提交，附匹配依据或未核实原因。模板基线核验沿用现有评审流程，不新增 CI 触发。

## 模板更新评审

按[主动检查](../../../TEMPLATE_SYNC.md#主动检查)先报告版本、影响和建议。检查无需创建分支或 PR。已有同一目标的同步 PR 时先复核其范围和进度，避免重复创建 PR。未获同步授权时保留业务工作区原状。

1. 获准后按[分支职责与合并路线](#分支职责与合并路线)，从项目最新 `dev` 创建 `feature/sync-template`。模板在独立副本中只读比较，不对业务仓库执行跨库拉取或无关历史合并。按 [TEMPLATE_SYNC.md](../../../TEMPLATE_SYNC.md) 保存三方版本和差异结论。模板与项目格式不同时，在各自仓库核对完整提交，按文件比较。评审公共 CI 改动时确认仍支持 SHA-1 和 SHA-256。
2. 单独向 `dev` 提交模板同步 PR，排除业务改动、凭据和未解决的冲突。复核权限、可执行行为及项目定制的变动与维护者确认记录。单独说明保留的定制、暂缓项及基线推进理由。基线与对应改动同一 PR 评审，不单独先合入新版 `revision`。
3. 沿用[四级 CI](../engineering-practices/spec.md#requirement-四级-ci-固定触发边界)。`feature/*` 推送不触发 CI。面向 `dev` 的 PR 仅运行单元和组件测试，`dev → main` 的 PR 仅运行契约和集成测试，当前候选的 `quality` 成功后才能分别合入。端到端和全量回归只在获授权的发布前执行。模板变动不触发跨仓库工作流。
4. 合入前复查目标分支的基线及同路径变更。发生漂移时重新比较，不能复用过期候选结果。撤销时按同一路线同时复核文件与基线。

## 分支职责与合并路线

| 分支 | 职责与来源 | 合入目标 |
|---|---|---|
| main | 稳定发布候选分支，接收通过第三层的 dev 合并候选 | 按授权进入第四层发布验收 |
| dev | 开发集成，作为 feature/* 的基线 | 通过 PR/MR 合入 main |
| feature/* | 从已同步远端并纳入必要 main 变更的 dev 创建，每个需求独立，如 feature/login | 通过 PR/MR 合回 dev，不直接进入 main |

main 不直接开发；创建分支前核对工作区、基线和目标分支，保留未提交修改。评审采用维护者本人、Agent 与 CI/CD 协作，无需其他人的 Review，具体证据与平台门禁按[PR 与评审指南](pr-review-guide.md)执行。

`main` 保持具备进入发布验收的条件。正式 Release 是经过完整验收的稳定交付版本，按发行标签、完整提交及附件摘要识别。`main` 可以领先于最近一次正式 Release，`dev` 也可积累新功能。dev → main 默认使用 merge commit；不为消除合并提交改用 squash，避免长期 dev 的旧提交反复出现在后续 PR。

合并后先刷新远端，再分别检查提交差异和文件树差异。仅 main 新增合并提交且内容一致时无需同步；main 有 dev 缺失的实际修复、配置或文档变更时，通过面向 dev 的同步 PR 回流。可用 main 为基线创建同步分支并合并 dev，解决冲突、保留双方提交后向 dev 提交 PR；实际分支策略以仓库配置为准。

正式发布后仅[按需同步](spec.md#requirement-长期分支按需同步)。若当前 `dev → main` PR 需要纳入最新 `main` 基线，通过面向 `dev` 的同步 PR 保留祖先关系，再重新核验更新后的 `dev → main` 候选。遇并发变更先重新核对，禁止直接快进推送或强推。

## 日常集成与发布节奏

通过 GitHub 公开发行的项目按[分支门禁配置](../engineering-practices/guide.md#github-分支门禁配置)逐个核实当前目标分支的有效 Rulesets。首次接入按 `PROJECT_SETUP.md` 核查[预置工作流](../engineering-practices/guide.md#工作流触发与检查结果)和配套脚本。按[分阶段配置](../../../PROJECT_SETUP.md#分阶段配置)先处理指向 `dev` 的真实 PR，获授权合入后再处理 `dev → main`。每阶段只在当前候选的 `quality` 通过后，由获授权的 Agent 使用 `gh` 复用或配置对应规则。手动导入作为备用。合并前复核实际保护和最新候选，缺少证据时停止。不得把 `release-quality` 设为分支合并条件。不支持 Rulesets 的私有仓库由 Agent 在每次合并前[核验当前 PR](pr-review-guide.md#agent-合并前核验)。平台允许点击合并或没有列出必需检查，都不能证明验收通过。

提交前按需[本地运行对应脚本](../engineering-practices/guide.md#脚本适配与本地验证)，在 PR 中区分本地与平台结果。向 `dev` 合入核对 `dev.ps1`，向 `main` 合入核对 `main.ps1`。有旧入口时先对照实际覆盖，再移除重复调用。不得用 `release.ps1` 补跑普通 PR。

遵守[四级 CI 固定触发边界](../engineering-practices/spec.md#requirement-四级-ci-固定触发边界)。功能分支推送不触发 CI。合并前，`feature/* → dev` PR 只跑单元和组件测试，`dev → main` PR 只跑契约和集成测试。核实当前候选的 `quality` 与本层全部必需作业均成功后才可合并。合并后核对提交与候选的关系，不重复运行推送 CI。仅在授权发布前运行端到端和全量回归测试，两者通过后才可发布。保留第三层 PR 编号、源与基线 SHA、`ci.yml` 运行 ID、实际合并提交及文件树核对结果。发布前凭该记录从 `main` 发起 `release.yml`，核对 `release-quality`、同批产物及摘要后，按单独授权发布。
