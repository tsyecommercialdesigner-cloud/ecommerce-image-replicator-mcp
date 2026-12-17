# Git 协作指南

要求见 [主规范](spec.md)。

- 编写提交信息时读 [提交指南](commit-guide.md)。
- 创建或评审 PR 时读 [PR 与评审指南](pr-review-guide.md)。
- CI/CD 与发布细则见 [工程指南](../engineering-practices/guide.md)。

## 分支职责与合并路线

| 分支 | 职责与来源 | 合入目标 |
|---|---|---|
| main | 稳定、可发布；通过 dev 的 PR/MR 接收已验证版本 | 按授权发布 |
| dev | 开发集成，作为 feature/* 的基线 | 通过 PR/MR 合入 main |
| feature/* | 从已同步远端并纳入必要 main 变更的 dev 创建，每个需求独立，如 feature/login | 通过 PR/MR 合回 dev，不直接进入 main |

main 不直接开发；创建分支前核对工作区、基线和目标分支，保留未提交修改。评审采用维护者本人、Agent 与 CI/CD 协作，无需其他人的 Review，具体证据与平台门禁按[PR 与评审指南](pr-review-guide.md)执行。

日常 main 保持可发布，dev 可积累功能，内容或 SHA 不同均属正常。dev → main 默认使用 merge commit；不为消除合并提交改用 squash，避免长期 dev 的旧提交反复出现在后续 PR。

合并后先刷新远端，再分别检查提交差异和文件树差异。仅 main 新增合并提交且内容一致时无需同步；main 有 dev 缺失的实际修复、配置或文档变更时，通过面向 dev 的同步 PR 回流。可用 main 为基线创建同步分支并合并 dev，解决冲突、保留双方提交后向 dev 提交 PR；实际分支策略以仓库配置为准。

正式发布后可按需对齐：确认当前授权及分支保护允许、dev 为 main 祖先且无独有新提交，再快进本地与远端 dev；远端并发更新导致拒绝时重新核对，不强推。需要 PR 的仓库走同步 PR，不要求最终 SHA 相同。这里的“同步 dev”不等于每次创建 feature 前必须与 main 指向同一提交。

## 日常集成与发布节奏

功能推送与面向 dev 的 PR 不创建常规 CI，由维护者与 Agent 评审，无须外部批准。dev 推送运行 Windows 单元与组件，失败暂停推进。main PR、适用队列和推送分别运行双平台契约与集成，要求 GitHub Actions 对当前提交给出 quality，禁止绕过。仅授权发布入口运行全量验收与 CD。按[工程指南](../engineering-practices/guide.md#分层持续集成与安全强制升级工程规范)执行 A、B、C。
