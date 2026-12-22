# Claude Code Project Guide

## Shared Project Rules

开始工作时先读取并遵守根目录 [AGENTS.md](AGENTS.md)。项目背景、真实命令和公共协作规则以该文件及仓库现状为依据。

手册或 Skill 写入及无 Hook 反馈时均执行 [手册维护要求](AGENTS.md#手册维护)，按六项任务核对成员和维护者的操作。模板基线核实与选择性同步见 [模板同步指南](TEMPLATE_SYNC.md)。

## OpenSpec

使用 OpenSpec 2.0 Skills，先通过 status / instructions 获取当前状态和指引，再规划、修订、实施、同步或归档；学习阶段逐份生成、逐份审阅，明确 apply 后实施。
默认配置为 `openspec/config.yaml`，当前变更为 `openspec/changes/<change-name>/`，主规范为 `openspec/specs/<capability-path>/spec.md`；使用 store 等配置时，以实际返回的根目录和产物路径为准。
只读取当前阶段已存在且适用的产物，详细规则按 AGENTS.md 的链接查阅。

## Review Focus

- proposal：动机、范围、能力映射与影响。
- specs：可观察行为、成功/失败场景与验收条件。
- design：模块、契约、决策理由与技术权衡。
- tasks：依赖、交付物与验证方式。

按 [工程指南](openspec/specs/engineering-practices/guide.md#分层持续集成与安全强制升级工程规范) 区分 dev 集成、main 候选与实际提交及受控发布。仅经授权操作远端。
