# replicator-release-evidence

## Purpose

The replicator-release-evidence capability documents the published behavior for users and maintainers.

## Requirements

### Requirement: Map third-layer PR records to the project plan

本项目 SHALL 分别识别普通 PR 的源提交、受测临时合并提交和最终合入提交。新第三层 PR 的候选原件与项目检查计划必须能相互核对。

#### Scenario: The final merge has a different commit ID
- **WHEN** 同一仓库、PR、运行和尝试的原件摘要有效，原件 `head` 等于唯一的 `plan.sources[0]`，`candidate` 等于 `plan.head`，`tree` 等于 `plan.inputs.tree`，且基线相同
- **THEN** 若实际合入的双亲依次为基线和源提交，合入树、源树与受测树一致，且合入前必需作业与步骤通过，则允许实际合入 ID 与临时合并 ID 不同

#### Scenario: The plan is for a different source or attempt
- **WHEN** 项目计划将临时合并 ID 当成源提交，或原件绑定了其他运行或尝试
- **THEN** 拒绝进入第四层，即使两个文件树相同或作业名称匹配

#### Scenario: A queue contains multiple sources
- **WHEN** 项目处理 `merge_group` 记录
- **THEN** 按队列成员的实际有序父链和受测树核对，禁止取首个来源伪装成普通 PR，等效证据不足时拒绝发布

### Requirement: Resolve one candidate identity across release inputs

发布入口 SHALL 将新版 `quality_run_id` 和原项目的 `candidate_run_id` 解析到同一 `CANDIDATE_RUN`，保留候选尝试号与第四层验收尝试号的独立含义。

#### Scenario: A maintainer uses the previous input
- **WHEN** 只提供有效旧运行号，或新旧运行号相同，且提供对应有效候选尝试号
- **THEN** 继续对同一第三层候选做完整核验，不能用第四层运行号代替候选运行号

#### Scenario: The supplied inputs disagree
- **WHEN** 新旧运行号不同、两者均缺失或候选尝试号无效
- **THEN** 在构建、创建草稿或公开发布前停止并指出输入冲突或缺失

### Requirement: Separate new evidence from historical replay

发布核验器 SHALL 按实际证据来源和已支持的发行格式区分新候选验证与历史回放，不以找不到新附件作为切换旧逻辑的依据。

#### Scenario: A new candidate lacks a verifiable original
- **WHEN** 新普通 PR 的原件缺失、过期、重复或下载摘要不符
- **THEN** 拒绝使用该候选，不补造原件，不仅凭旧计划、标题或 PR 关联列表放行

#### Scenario: A historical record contains the original frozen evidence
- **WHEN** 回放格式 0 至 3 的已发行记录，且该版本要求的原始记录及摘要可独立核实
- **THEN** 沿用该版本的验证路径，不要求历史运行额外提供新格式临时附件，不替换记录中的原始尝试

#### Scenario: Publication resumes from an accepted draft
- **WHEN** 已授权的 `resume` 指向指定草稿及已验收的冻结产物
- **THEN** 匹配草稿、目标、原验收记录与附件摘要后才允许复用，错配即停止，不重新构建或覆盖已发布文件
