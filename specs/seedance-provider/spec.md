# seedance-provider

## Purpose

The seedance-provider capability documents the published behavior for users and maintainers.

## Requirements

### Requirement: Resolve a single credential for the selected service

服务 SHALL 只使用 ZHENZHEN_IMAGE_API_KEY 访问 api.seedance.nz 的上传、聊天、生成和任务查询接口。服务 SHALL NOT 将此密钥转发至素材或结果文件的下载地址。

#### Scenario: Several credential sources exist
- **WHEN** 安装根 .env、进程环境、Windows 用户环境均设置了该变量
- **THEN** 使用 .env 的值，移除该项后才使用进程值，再移除进程项才读取用户值。显式无效值报错，不读取旧供应商变量，也不回显凭据

#### Scenario: A user inspects an existing local run offline
- **WHEN** 用户未配置新密钥且仅查询工作区已有记录
- **THEN** 返回本地状态，不上传、不调用供应商

### Requirement: Use visual input for analysis and review

服务 SHALL 将本地素材逐张通过 multipart 字段 file 上传，保留完整临时链接，以 image_url.url 按原顺序提交给指定的视觉模型。服务 SHALL 在本地验证分析或复核结果的结构及归属。

#### Scenario: Primary analysis fails and fallback becomes eligible
- **WHEN** 文案或场景分析达到现有主模型切换条件
- **THEN** 从 zhenzhen/gm-4-hydrogen 切换到 zhenzhen/gm-helium，保留已成功的分支，结果未明的请求不得自动重放

#### Scenario: The caller requests visual review
- **WHEN** 选择 vision 并生成可复核产物
- **THEN** 由 zhenzhen/gm-4-hydrogen 对照参考图、成图和适用产品素材。结果不完整时保留产物并提示人工复核。manual 模式不产生复核请求

#### Scenario: Signed links change across executions
- **WHEN** 相同素材的临时签名到期
- **THEN** 仅在后续需要素材时刷新链接，不改变冻结任务身份，不丢失原有回执，不向日志或 MCP 返回签名参数

#### Scenario: W2 Reject plain and escaped echoes of signed upload links
- **WHEN** 分析或 vision 复核返回的 JSON 含有本次签名上传链接的明文或等价转义形式
- **THEN** 服务 SHALL 在落盘和传递给后续节点前拒绝该输出，诊断文件、任务记录、绘图提示词和 MCP 返回均不含该签名，已有成图保留

#### Scenario: W2 Keep legitimate visual inputs intact
- **WHEN** 请求按顺序引用签名图片，模型返回不含链接的合法文本
- **THEN** 原始传图字段保留完整签名和顺序，正常分析及复核可完成

### Requirement: Preserve reference framing across five static models

新任务 SHALL 默认使用 zhenzhen-image-nb-3，另可显式选择 zhenzhen-image-nb-3-lowprice、zhenzhen-image-g-v2.6-flare、zhenzhen-image-g-v2.6-sunburst、zhenzhen-image-g-v2.6-lowprice。服务 SHALL 根据实际提交画布和型号组织参数，保留参考图构图和原始输出尺寸。

#### Scenario: The reference does not match a supported ratio
- **WHEN** 输入 790×857 的参考图并使用默认型号
- **THEN** 按支持比例等比补边，提交 aspect_ratio 和大写 resolution，省略 size、n、output_format，按记录还原到 790×857。超出可还原范围时保留原件并报告原因

#### Scenario: The same canvas selects different GPT request formats
- **WHEN** 画布为 1280×1600
- **THEN** Flare 与 Sunburst 可使用精确 size 和顶层 resolution=2k，低价版使用 size=4:5 和 metadata.resolution=2k，省略顶层 resolution。型号均不追加档位后缀

#### Scenario: Inputs exceed model limits
- **WHEN** Nano Banana 3 低价版预检收到超过 5000 字符的提示词或超过 14 张图片
- **THEN** 指明受影响图片和限制，不静默截断、不换模、不提交该图

#### Scenario: C2 Generate with the actual prompt on all five models
- **WHEN** 对同一张 790×857 参考图和一张产品图，分别使用空文案与单字符场景、由分析补齐文案与场景、含产品事实及品牌色的常用增量
- **THEN** 五款型号 SHALL 分别按选定型号完成模拟成图并还原原尺寸，每图仅一次绘图 POST。NB3 低价版实际提示词不超过 5000 字符，保留构图、对象互动、文案、产品和品牌约束

#### Scenario: C2 Use identical prompt limits in preflight and execution
- **WHEN** 低价 NB3 的实际提示词恰好达到 5000 字符或超过该值，或已知输入单独就足以超限
- **THEN** 其余输入合法时边界值可提交。超限图返回 model_input_limit，不截断、不换模，绘图 POST 为零。可提前判定时上传和分析均为零，需要分析时在绘图前复核。已有回执不因提示词调整重新提交

### Requirement: Keep asynchronous receipts bound to the original service

服务 SHALL 通过 POST /v1/image/generations 提交新任务，按同一供应商的任务标识查询 GET /v1/image/generations/{task_id}。未决或已成功的提交 SHALL NOT 因恢复、轮询或下载失败被重复发送。

#### Scenario: A submission times out with a usable identifier
- **WHEN** 收到唯一可信的 task_id、id 或 X-Task-Id
- **THEN** 保存原标识并按该标识查询，排队及在途状态继续轮询，成功后及时下载。缺少可靠标识或多个标识冲突时保留未决状态，不自动重提

#### Scenario: An old provider has an outstanding job
- **WHEN** 打开含旧供应商任务号或旧成功产物的工作区
- **THEN** 本地查询保留原有任务及产物，不将旧任务号发给 Seedance，不默认换模重绘，仅允许对已确认未提交的项目显式迁移

#### Scenario: C1 Retain a successful reconciliation across restarts
- **WHEN** 首次绘图提交结果未知，补绑查询确认 SUCCESS，重启后再次查询同号却收到 FAILURE
- **THEN** 服务 SHALL 与正常轮询先成功后失败的情况一样，保留任务号和成功事实，绘图 POST 累计一次。仍在排队的正确回执按原号继续查询并可完成下载

#### Scenario: C3 Refuse a known conflicting receipt before querying
- **WHEN** 对新任务补绑当前工作区已知属于 T8 或另一绘图操作的号码，或直接对 T8 任务请求补绑
- **THEN** 服务 SHALL 在外发前拒绝，供应商查询和新增绘图均为零，旧记录、成功产物与新任务原有未决状态保持不变

#### Scenario: C3 Allow a valid new receipt
- **WHEN** 同一工作区同时保留旧任务和新任务，未决新任务提供无本地归属冲突且查询核实有效的新号
- **THEN** 允许按原操作补绑，正常恢复无需新建任务，旧记录不变

#### Scenario: W1 Recover a header receipt when the response body times out
- **WHEN** 提交响应头已含唯一合法 X-Task-Id，正文完整或仅读取部分即超时
- **THEN** 在无已知冲突时服务 SHALL 保存并查询原号。无可靠号码、响应头号码互相冲突或完整正文与头部号码冲突时保留未决。两类路径均不得因超时自动重提
