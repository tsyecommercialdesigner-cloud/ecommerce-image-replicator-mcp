# Project Working Agreement

## Project Context

- 项目目标：以竞品参考图为构图基准生成适配产品及品牌的电商图片。业务事实以代码、依赖和当前变更文档为准。
- Python 默认 uv + Ruff + Pyright，未声明版本时使用 3.12.14；TypeScript 默认 pnpm 与严格类型检查，既有项目保留有依据的兼容路径。命令默认 Windows PowerShell；规划用简体中文，保留 OpenSpec 英文标题与关键字。

## OpenSpec Workflow

- 存量项目按 [模板同步指南](TEMPLATE_SYNC.md) 在新变更、同步请求或发布准备时只读核对来源。首次迁移另看 [项目接入](PROJECT_SETUP.md)。保留项目专属配置，部分同步不推进 `.template.json`，不得将模板当前提交倒填为建项版本。
- 使用 OpenSpec 2.0 Skills；先定位当前 change，目标不明确先澄清。
- 通过 `openspec status` 和 `openspec instructions` 获取状态、指引与真实输出路径；使用 store 等配置时以其返回路径为准。
- 读取 `openspec/config.yaml` 与当前阶段已存在且适用的 proposal、specs、design、tasks；未创建或跳过的产物按指引处理。
- 学习阶段逐份生成、逐份审阅；实施由明确 apply 请求开始。需求或设计变化时先修订文档并检查一致性，再实施。
- 按需读取 [工程主规范](openspec/specs/engineering-practices/spec.md) 和 [手册主规范](openspec/specs/manual-writing/spec.md)，细节见各分类的 guide.md；涉及 Python 时读 [Python 规范](openspec/specs/python-practices/spec.md)，涉及 TypeScript 时读 [语言规范](openspec/specs/typescript-practices/spec.md)，提交或评审时读 [Git 协作规范](openspec/specs/git-collaboration/spec.md)。

## Engineering Practices

- main/dev 日常不强求 SHA 一致；main 独有实际变更经同步 PR 回流，正式发布后可依授权及快进条件按需对齐，细则见 Git 协作规范。

- 首次发布前逐项核对适用步骤。后续候选先在验收记录中核对目标版本和操作，保留现行正式版入口。公开后核对真实标签、完整提交、附件和验证作业，再回填版本、入口与操作限制。发行证据留在发布记录中。

- 修改遵守当前规范与设计边界；新增架构决策说明备选、理由和影响。任务须有交付物及可执行完成判断，测试与必要文档随任务交付。
- 分支和标签推送不触发 CI/CD。普通 PR、同步 PR 及合并队列按目标分支检查当前候选。dev 在 Windows 跑单元和组件，main 在 Windows、Linux 跑契约和集成。两分支均要求 GitHub Actions 的 `quality`，两类均须实跑。合入后只读核对候选关系与输入。保持单人维护和 Agent 评审，不要求外部批准，不绕过门禁。全量验收和 CD 仅走授权发布入口。未经授权不提交、推送、合并或发布。
- 保留用户配置与数据；接口校验、授权和副作用控制由实现落实，详细要求见工程主规范。

## Verification

- 新测试或切换模型／恢复会话前，先读取持久测试资源清单并核对遗留；先复用或清理再新建，资源创建与释放均更新清单，不只留在聊天记忆中。

- 使用真实存在的验证命令；记录执行内容、退出结果、关键输出及未验证项。测试未运行或失败不记为通过。
- 发现缺陷时重新打开任务或补充修复任务；测试结论按任务／版本分类收录，随后主动扫描并清理本次独立测试安装、共享测试目录中的任务资源、缓存、测试 worktree、临时配置及生成物，恢复既有配置的临时字段改动并复查残留；细则见[测试收尾要求](openspec/specs/engineering-practices/spec.md#requirement-测试结论归档与主动清理)。

## 手册维护

- 每次写根 MANUAL.md 前完整阅读 [主规范](openspec/specs/manual-writing/spec.md) 和 [指南](openspec/specs/manual-writing/guide.md)。按下载、安装、配置、升级、维护、使用组织适用内容，相邻步骤可合并。先写成员动作、成功标志和停止条件，维护者操作就近标明。README 链接到手册。
- 本地 stdio 仅列 Codex CLI 的 TOML、Claude Code 的 JSON 和 DeepSeek Harness 的 YAML 各一份，其他命令用 PowerShell。保留已有配置，不写密钥。写后运行 `uv run --no-sync python scripts/check_manual.py --level main`，分别按成员和维护者视角复核固定入口、配置合并、付费边界和原版恢复，修改后重验。示例只解析，不执行。记录实际检查及未验证项。
- 经授权且支持写前事件时可在项目级将事件 JSON 经 stdin 传给 `python scripts/guard_manual_write.py`。Claude Code 的 Write/Edit、Codex 的补丁及 DSH 插件写入须分别核对版本和授权。Claude-3p、Cherry Studio、终端重定向和外部编辑器不假设可拦截。提醒不能证明已读，未接入时照上条人工执行，不修改全局设置。

## Commands

- 项目测试用 `uv run --no-sync python scripts/check.py`，默认 dev，按需追加 `--level main` 或 `--level release`，本地不发布。
- 代码检查用 `uv run --no-sync ruff check src scripts tests` 和 `uv run --no-sync mypy src`。
- 锁定开发安装用 `uv sync --locked`，构建用 `uv build`。
- OpenSpec 校验：`openspec validate "<change-name>" --type change --strict`；实际 change 名称与参数以已安装版本和指引为准。

## Completion Report

- 报告完成的任务与文档修订、实际验证结果、阻塞和未验证事项，以及主规范同步与归档的实际状态。
