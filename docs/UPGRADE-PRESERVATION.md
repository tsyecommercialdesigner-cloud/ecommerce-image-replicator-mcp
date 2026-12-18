# 升级与回滚保留验证

## Windows v0.1.9 生产安装升级至 v0.1.11

2026-12-18（北京时间），使用 [v0.1.11 正式版](https://github.com/tsyecommercialdesigner-cloud/ecommerce-image-replicator-mcp/releases/tag/v0.1.11) 的独立工具按默认保护模式直接升级。目标提交为 `8d63383d87fb224fcfce98e51eb7853dea9cfee2`，运行环境为 Python 3.12.14 和 uv 0.12.9。升级和诊断均以退出码 0 完成，分别返回 `UPGRADE_OK` 和 `DIAGNOSE_OK`，63 个已安装包通过依赖兼容性检查。

| 检查项 | 实测结果 |
| --- | --- |
| 数据保留 | 密钥文件、2 个工作区的 97 个文件、7 条任务绑定及访问权限与升级前一致。3 张成功图均可解码，SHA-256 与备份一致。 |
| 旧任务 | 重新启用后，Codex 当前连接用原 `run_id` 查询到 `partial`（3 个作业、2 张图）和 `accepted`（1 个作业、1 张图）。另 2 条在隔离副本中查到 `blocked` 和 `prepared`。升级前已有 3 条绑定缺少任务清单，原样保留。 |
| 工具与契约 | 独立 stdio 验证返回 0.1.11、12 个工具、1 个资源和 1 个提示。Codex 当前连接发现同一组工具。读取 `replicator://input-contract` 确认服务沿用任务级模式和原状态目录，三项预算均未设限。 |
| 回滚准备 | 已核对历史备份、本次恢复记录、原源码包、旧虚拟环境和离线依赖材料，并完成旧版离线试装。生产安装保留在 v0.1.11。 |

Codex 当前连接未直接显示握手版本或提示列表。通过其启动目录、Git 标签和安装包元数据核对版本。未验证远端密钥认证，未发起供应商请求。安装与恢复步骤见[使用手册](../MANUAL.md#5-启动排障与更新)。

## Windows v0.1.10 本地候选

正式操作见[更新章节](../MANUAL.md#5-启动排障与更新)。本次三组隔离 Git 克隆分别验证 v0.1.7 默认、v0.1.8 显式关闭覆盖和 v0.1.9 强制升级与回滚。各组测试凭据、任务、成功图、ACL 及新增未决回执保留，真实供应商请求为零。覆盖模式另核对同一文件的两层内容及删除状态。使用候选替身，仅覆盖本地流程。正式发行、真实 Host 和生产未验收。

## 历史操作（v0.1.9）

关闭使用这些项目和状态目录的 MCP 服务，按[手册](../MANUAL.md#5-启动排障与更新)运行一次升级。工具检查占用、实际目录和本地改动，备份后保留旧环境，安装并验证目标。日常出图、绑定和查询无需维护凭据。

- 成功后保存返回的 record.json 路径，重启 Host，只读查询原任务。需要恢复时先停服，使用同一工具和本次记录回滚。新增项目也要列入备份。
- 失败时按 stage 和 recovery 处理。发现损坏或遗留数据库日志时保留整套文件，交维护者从备份核查。勿手动删日志、替换数据库文件或通过重启清除异常。
- 维护期间禁止其他进程写入。不支持不同版本同时写同一状态库或手工回退历史日志。正常停服的旧版无需补装任何组件。

## v0.1.6 → v0.1.7 → v0.1.6

Windows本地及PR/合入/标签CI保留验证通过。基线 `1459ebd0e4b63de6bc5a75e41458846f7e6dce83`，发布目标 `88ef28e76bdcd2cf7f3738e25e157ff7841a6cb3`。升级前旧任务的.env字节/ACL、索引、工作区、成功产物保留；pending receipt沿原身份恢复，三阶段假提交总数保持2，真实供应商请求0，临时环境清理完成。
运行 `uv run --no-sync python tests/upgrade_roundtrip.py --candidate v0.1.7 --baseline v0.1.6` 可复现，先获取相关标签。首次本地升级检查发现旧夹具工具数遗漏12工具，已按新能力标识补齐，不降低旧版断言；修复后的Windows CI通过。
两种下载包另验证精确790×857恢复、保留7成功图/receipt、重启幂等及代理environment/direct初始化。新本地恢复标记不能交旧版执行；回滚只覆盖升级前旧任务，不混用版本，不删新状态，移除旧版不支持的--proxy-mode参数。

## v0.1.5 → v0.1.6 → v0.1.5

Windows本地候选及PR/合入/标签CI通过。基线 `b1c1bd1bcdba05ec50ec5e33a83797c90ec5751f`，发布目标 `1459ebd0e4b63de6bc5a75e41458846f7e6dce83`。
升级前旧任务的.env字节/ACL、工作区、索引和成功产物保留，pending receipt恢复不重复提交；三阶段假供应商提交总数保持2，真实请求0。临时环境已清理。
运行 `uv run --no-sync python tests/upgrade_roundtrip.py --candidate v0.1.6 --baseline v0.1.5` 可复现，先获取v0.1.1至v0.1.6标签。
此回滚不覆盖新增恢复记录的旧版执行；新指向/retry scope旧版不识别，禁止混用新旧服务执行同一工作区。两种发布包安装后另验证关联恢复准备、幂等/重启绑定和7图保留，见[实际发布记录](releases/v0.1.6.md)。

## v0.1.4 → v0.1.5 → v0.1.4

2026-10-28，Windows本地候选及PR、合入、标签CI通过。基线 `a77ed089de3031cbefdbd235608b6631a95d3e40`，发布目标 `b1c1bd1bcdba05ec50ec5e33a83797c90ec5751f`。
测试.env字节/ACL、工作区、旧任务索引、receipt/checkpoint与成功产物保留。已完成任务可查询，pending receipt沿原身份恢复；三阶段假供应商提交总数均为2，没有重复提交或真实收费请求。
临时安装已清理。运行 `uv run --no-sync python tests/upgrade_roundtrip.py --candidate v0.1.5 --baseline v0.1.4` 复现，先获取v0.1.1至v0.1.5标签。
源码/wheel隔离安装后也验证初始化失败可见blocked/phase、同一run_id可以恢复，详见[发布记录](releases/v0.1.5.md)。不覆盖实际消费Host或任意未来版本降级。

## v0.1.3 → v0.1.4 → v0.1.3

2026-10-28，Windows本地候选及PR、合入、标签CI均通过。v0.1.3基线为
`f437164d10a8a7dd7fd21bd85ee1deccf7b4533e`，v0.1.4发布目标为
`a77ed089de3031cbefdbd235608b6631a95d3e40`。
隔离测试保留.env字节/ACL、工作区文件/ACL、原任务索引及产物；已完成任务可查询，pending receipt沿原任务恢复。
三阶段假供应商提交总数均为2，没有重提；真实供应商请求为0。临时安装由finally清理。
运行 `uv run --no-sync python tests/upgrade_roundtrip.py --candidate v0.1.4 --baseline v0.1.3`，
须先获取v0.1.1、v0.1.2、v0.1.3、v0.1.4标签；报告在.cache/validation，不能在成员真实安装目录执行。
发布附件隔离安装和CI链接见[实际发布记录](releases/v0.1.4.md)。不覆盖实际Host跨账号权限切换或任意未来版本降级。

## v0.1.1 → v0.1.2 → v0.1.1 历史验证

2026-10-28，Windows、Python 3.12，普通离线测试凭据与假供应商；网络仅用于Git/锁定依赖安装。
本地结果通过，真实供应商请求为0。实际Host产品、跨提升权限账号切换未验证。

| 阶段 | 精确源码目标 | 验证 |
|---|---|---|
| 原版 | c85f396c559411a68bdd5a2cba4bbbe858ab3245 | 无开发依赖安装，固定工作区stdio发现8工具；准备已完成及待完成两种任务 |
| 升级 | 036ef5e3246ce32f23ddd8138284fc1d18f357ed | 同目录切换并锁定安装，任务模式stdio发现9工具；import_run/get_run读取两条旧任务 |
| 回滚 | c85f396c559411a68bdd5a2cba4bbbe858ab3245 | 同目录重新锁定安装，恢复固定workspace及thread_id，stdio发现8工具并可查询原任务 |

在每次Git切换及uv安装前后，对测试.env、业务目录所有文件逐一比较SHA256和Windows安全描述符
（Owner/Group/DACL），包括SQLite/checkpoint及原产物；升级后创建的任务索引在回滚时也保留。
旧文件不覆盖，目录不迁移。这里验证原文件权限保留，不代表备份副本自动继承完全相同ACL。

假供应商在原版完成一张图，第二条任务在查询时中断，留下已提交编号。
升级后的图工作流从checkpoint续查并下载，回滚后的重放仍复用记录；总共仅两次假提交，
后两个阶段的submit入口一旦被调用就失败。原已完成产物哈希和ACL始终保持。
MCP的导入与查询通过实际SDK子进程验证；工作流续查使用进程内替身注入，未宣称真实供应商恢复成功。

复现：在开发仓库获取两个正式标签且安装开发依赖后，执行
`uv run --no-sync python tests/upgrade_roundtrip.py`。脚本从当前Git对象库创建无共享对象的干净副本，
先核对标签完整SHA，再依次安装；不读取维护者真实.env或修改Host。
所有生成环境放在仓库.cache下，成功或失败均清理，仅保留脱敏报告：

- `.cache/validation/upgrade-preservation.json`
- `.cache/validation/upgrade-preservation-log.json`

Windows CI增加同一检查并随原有evidence artifact归档；CI结果以相应PR/合入提交的运行记录为准。
脚本和报告说明属于发布后的维护补充，不回写或覆盖v0.1.2标签及附件。
验证范围限这两个正式版本的既有已完成/待完成任务，不保证未来schema、所有新增修订或任意降级组合。

## v0.1.3交付补充

2026-10-28已对v0.1.2→发布目标f437164d10a8a7dd7fd21bd85ee1deccf7b4533e→v0.1.2通过相同保留验证；Windows PR/合入及标签CI均执行。
`uv run --no-sync python tests/upgrade_roundtrip.py --candidate v0.1.3`可在维护副本复现，须先获取v0.1.2/v0.1.3标签。
测试.env内容/ACL、旧已完成及待完成任务、业务文件、原产物和索引保留，沿原task_id恢复而不重复POST。
不承诺v0.1.3新建null选项任务或新修订可由旧版执行；回滚保留新增数据，必要时升回恢复。
实际CI、附件和安装结果见[发布记录](releases/v0.1.3.md)。
