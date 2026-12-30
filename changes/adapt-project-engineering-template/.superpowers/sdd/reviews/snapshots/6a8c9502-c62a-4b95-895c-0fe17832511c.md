# adapt-project-engineering-template · final

本地 Native 整段评审通过，未发现阻断交付或要求修复的缺陷。

- 起点 054f797cc85682842512bfaa44e69ddafc8b8ef2，取自首次执行的 review_base。
- 终点 773d1b4f125daad1a44b5a7b490079cf14d5019b。共 47 个文件，覆盖 1.1 至 5.2，差异空白检查通过。排除 Beads 配置、个人 Skills 和团队资料。
- 1.1、1.2、4.1、4.2 核对三类入口、PROJECT_SETUP.md 与 docs/CI-CD.md。项目沿用 mypy 和三段发布脚本。Windows 契约和企业运行环境文档仅供参考。规则、分层脚本与 Hook 相对基线无改动，模板 revision 未推进。
- 2.1 至 2.3 核对 ci.yml、ci_policy.py 与 verify_release.py。普通第三层 PR 在项目脚本前记录双亲及受测树。原件 head 对应源提交，candidate 对应受测提交，最终提交核对父链与树。队列按有序成员核对。test_original_record_precedes_project_code、test_original_identity 和 test_queue_evidence_uses_all_members 覆盖生产步骤、身份混淆和多来源。
- 3.1 至 3.3 核对 release.yml、validate.yml、release.py 和 verify_release.py。新旧运行号须唯一，候选与验收尝试分开。检查原件唯一性、有效期、摘要、步骤及最新尝试，保留历史格式与 v0.1.13 的既有路径。受保护发布作业独占写权限。test_original_gate、test_format_three_before_originals、test_no_downgrade_for_future_release 和 test_validate_draft_resume_offline 覆盖拒绝与正常复用。
- 5.1、5.2 对照 progress.md 的本地结果、分支差异、变更规范与主规范。文档和秘密扫描通过。最终测试以 workflow complete 对上述终点的记录为准。远端门禁、真实 Host 和第四层发布未执行。
