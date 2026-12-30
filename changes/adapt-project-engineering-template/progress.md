# 实施进度

## 1 · 工作区与模板

本地 feature/sync-template 已从 f8d4600 快进到 dev 的 054f797。无打开的同步 PR，原有工作区差异摘要未改变，索引为空。复用固定模板 c5fc662e 的 45 文件核对结果，含同版 Windows 契约 11 份。保留项目数据忽略项、三类 Host 配置和手动修订的公共规范。暂缓远端 Rulesets 迁移及 Windows 安装器，旧模板基线仍为空。定向复现了规则、队列、发布动作及 Hook 提示回归。下一步恢复项目 CI。

## 2–4 · 恢复项目接口

恢复项目脚本、普通合并限制、PR 和队列、双平台分层及受控发布。候选原件在项目脚本之前产生。原件 head 与计划 head 语义不同，分别对应源提交和临时合并。受控入口兼容两个运行号名称。恢复三类 Agent 入口及手册移动路径提示。现有检查补入 GEMINI.md、模板随附文档和变更 Markdown。首批 CI 与发布契约 45 项通过，发布及 Hook 定向 231 项通过，手册 38 项通过。双亲临时仓库的真实 PowerShell 生成步骤已验证。复核发现运行早于 PR 或检查早于运行的两个反例，补齐时间约束后复验。Host 反馈和 GitHub 作业未实测。

## 5 · 本地复验与最终差异复核

- 基准为本地 dev 的 054f797。复核范围为本次工程适配的工作区差异及新增文件，不含原有 Beads 配置、个人 Skills 和团队交付文件。没有新增项目提交，索引为空。
- 对照 PR 与队列实际入口、校验器、测试和项目文档，修复两个时间顺序反例、队列最后来源树不一致及新文档漏检。对照原项目确认两份本地规则、三份脚本和两个 Hook 已恢复项目实现。新工作流保留候选原件、两条发布参数路径和冻结产物复用，写权限仍限受保护的发布作业。未发现其他阻断本地交付的问题。
- 在项目虚拟环境运行 `python -m pytest -q --tb=short tests/test_ci_policy.py tests/test_release.py tests/test_manual.py`，319 项通过，退出 0。使用项目专属临时目录，避免系统 pytest 共享目录访问被拒。Git 与 PowerShell 候选试验在临时仓库内完成，GitHub 记录及发布动作使用模拟。
- Ruff 检查及格式复核覆盖 60 个文件，mypy 检查 src 下 20 个文件。3 份工作流 YAML、2 份规则 JSON 和 4 份 CI PowerShell 脚本解析通过。文档链接与秘密扫描通过。根手册离线复核通过，仍沿用其声明的 v0.1.12 入口，未变更根手册或本地实施副本。
- Spec Superflow 规划校验通过。本地同步的 replicator-release-evidence 与增量核对一致，共 3 项需求、8 个场景。OpenSpec 10 份主规范严格校验通过。保留原有 OpenSpec 与 Spec Superflow 各自的规范目录。
- 5.2 勾选代表本次授权的工作区复核。build-executor 的正式 final 回执需要不同的实际基线与交付提交，本轮不提交，故未签发回执，未执行 workflow complete 或归档。将来获准提交时应复核实际提交范围。远端门禁、真实 Host、独立第四层与发布均未执行。

## 正式评审与逻辑归档

获得本地提交授权后，按首次执行基线 054f797 至实现提交 773d1b4 完成 final 评审，回执为 pass。详见[评审报告](.superpowers/sdd/reviews/final.md)。在同一实现提交的干净临时工作树内执行 Spec Superflow 2.1.0 的 workflow complete，沿用第 5 阶段三份测试文件，319 项通过，退出 0。Ruff、mypy 和 10 份 OpenSpec 主规范复验通过。工作流返回 verified，状态为 closing。主规范已同步。保留功能分支，未合并、推送、改动远端配置或发布。
