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

- 首次发布前逐项核对适用步骤。后续候选先在验收记录中核对目标版本和操作，保留现行正式版入口。公开后核对真实标签、完整提交、附件和验证作业，再按下方权限处理实施副本。发行证据留在发布记录中。

- 修改遵守当前规范与设计边界；新增架构决策说明备选、理由和影响。任务须有交付物及可执行完成判断，测试与必要文档随任务交付。
- 分支和标签推送不触发 CI/CD。普通 PR、同步 PR 及合并队列按目标分支检查当前候选。dev 在 Windows 跑单元和组件，main 在 Windows、Linux 跑契约和集成。两分支均要求 GitHub Actions 的 `quality`，两类均须实跑。合入后只读核对候选关系与输入。保持单人维护和 Agent 评审，不要求外部批准，不绕过门禁。全量验收和 CD 仅走授权发布入口。未经授权不提交、推送、合并或发布。
- 保留用户配置与数据；接口校验、授权和副作用控制由实现落实，详细要求见工程主规范。

## Verification

- 新测试或切换模型／恢复会话前，先读取持久测试资源清单并核对遗留；先复用或清理再新建，资源创建与释放均更新清单，不只留在聊天记忆中。

- 使用真实存在的验证命令；记录执行内容、退出结果、关键输出及未验证项。测试未运行或失败不记为通过。
- 发现缺陷时重新打开任务或补充修复任务；测试结论按任务／版本分类收录，随后主动扫描并清理本次独立测试安装、共享测试目录中的任务资源、缓存、测试 worktree、临时配置及生成物，恢复既有配置的临时字段改动并复查残留；细则见[测试收尾要求](openspec/specs/engineering-practices/spec.md#requirement-测试结论归档与主动清理)。

## 手册维护

- 写根手册前完整阅读[主规范](openspec/specs/manual-writing/spec.md)和[指南](openspec/specs/manual-writing/guide.md)。写后发现未读、规范变化或上下文失效时立即补读。只改一行也要复核最终全文。按下载、安装、配置、升级、维护、使用核对适用内容，可合并标题。README 只链接操作入口。先核对成员动作、成功标志与停止条件，再核对维护者接手、来源、密钥、付费授权与原版恢复。三类 stdio 配置各一份，保留其他服务。只解析示例。
- 从项目根运行 `uv run --no-sync python scripts/check_manual.py --level main`。本地实施副本逐份追加 `--manual ".local/manuals/<正式标签>/MANUAL.md"`，替换为实际路径。断网复核追加 `--offline`，单列待核实的发布事实。CI 只查根手册，不能把离线通过当成正式验收。记录命令、退出结果、问题及未验证项。授权内主动纠正后对实际文件全文复验，合规不重写，缺依据、失败未解或无进展时暂停对应交付并报告。
- 项目级 `scripts/hooks/` 以 `PostToolUse` 提醒为主，`PreToolUse` 仅辅助。分别核对 Codex 补丁、Claude Code 写入、Antigravity App 和 Agy CLI 的真实反馈，事件模拟不算宿主验证。终端、外部编辑、失败、缺反馈或未接入时先查实际差异，按相同步骤人工复核。移动检查两端，有意删除只查意图与引用，不重建。不得改全局设置。
- Skill 写入按[规范](openspec/specs/skill-writing/spec.md)及[指南](openspec/specs/skill-writing/guide.md)复核，逐份执行 `uv run --no-sync python scripts/hooks/guard_skill_write.py <实际路径>`。只读结构反馈不证明行为正确，另验触发、资源、权限及失败路径。

- 历史副本按适用能力检查。v0.1.11 起支持六项任务的完整格式，带包外启动器时核对五条行内维护命令。更早版本只检查声明、隐私与链接，以非零退出提示操作未核实，由维护者对照原版说明确认，不补造新版入口。

### 发布后回填与下版本整理

- 核实正式标签、完整提交、实际入口、附件摘要和验收作业后，仅获授权的本地 Agent 可回填。读取 `git show refs/tags/<正式标签>:MANUAL.md`，不切换分支。标签正文可能仍指向上一版，先核对目标版本的实际操作和提交。仅在副本不存在时初始化 `.local/manuals/<正式标签>/MANUAL.md`，首行注明标签、成员与维护者及本地用途。已有副本只增量补记，冲突保留原记录待确认。修正移位链接，在实际路径校验后再使用。仅写脱敏操作事实，不收录凭据、个人路径或台账，不自动提交、发 PR 或触发 CI。
- 下版本对照标签原文、实施副本与当前根手册，只把经复验仍适用的通用步骤随正常版本 PR 送审。无副本或无权限时按可信发行记录区分已知与未知，不声称现场验证，不阻塞开发、合并或发布。误装、恢复失败或数据风险立即提示停用相应步骤，获授权后单独纠正。分别检查 Git 跟踪清单和实际分发内容，误收私有材料即停。

## Commands

- 项目测试用 `uv run --no-sync python scripts/check.py`，默认 dev，按需追加 `--level main` 或 `--level release`，本地不发布。
- 代码检查用 `uv run --no-sync ruff check src scripts tests` 和 `uv run --no-sync mypy src`。
- 锁定开发安装用 `uv sync --locked`，构建用 `uv build`。
- OpenSpec 校验：`openspec validate "<change-name>" --type change --strict`；实际 change 名称与参数以已安装版本和指引为准。

## Completion Report

- 报告完成的任务与文档修订、实际验证结果、阻塞和未验证事项，以及主规范同步与归档的实际状态。
