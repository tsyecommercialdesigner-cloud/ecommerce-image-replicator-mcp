# 电商竞品图复刻：实现契约

## v0.1.6：逐图预检与显式分析恢复

消费端流程、分阶段异常处理和参数示例见[使用手册](guidebook-of-ecommerce-image-replicator-mcp.md)。已发布v0.1.5不含v0.1.6新增工具；以实际发现及analysis_recovery_policy=explicit-pre-image-child-v1确认能力。

preflight_run是无供应商请求的本地检查，可能重建失败图的预处理文件，已生成图跳过并保留。返回每图analysis.text/visual状态、转录、原delta/合成effective_delta、默认规则来源、规则索引和安全字段诊断。文字未取得时不能声称替换校验通过；字面匹配失败在场景分析和绘图之前阻断该图。

prepare_analysis_recovery仅选择blocked、无绘图receipt且位于分析/文案阶段的图；只写关联子manifest、准备幂等记录和原图的恢复指向，不执行。完整delta修正不改变冻结product_context；retry_kinds为选中的失败text/visual开独立有限缓存scope，旧缓存/重试记录保留，成功分析不重置。终态HTTP默认拒绝重开，须明确确认配置已修正。相同request_id+参数幂等，已建立后同ID换参数拒绝；所有写入在工作区执行锁和同一SQLite事务内完成。

恢复后的子任务保持parent_thread_id/parent_run_id追溯，只包含选择的失败图片。原任务manifest、已有job_result、receipt与成功产物保持；原任务再执行会跳过有恢复指向的图片。恢复再次失败时沿恢复任务继续准备，不回原任务另开重复分支。unknown/已提交图片必须沿原操作恢复，已有成图视觉修改仍用prepare_revision。

旧v0.1.5及更早不能识别新增的恢复指向/分析scope，不能在恢复准备后继续与新版混用执行同一工作区；不承诺新恢复任务可降级旧版执行。旧任务读取兼容不等于新记录的反向执行兼容。

分析成功清除活动error等失败字段，历史记录保留；读到旧成功缓存时校验schema/顺序/身份后清理旧标记，不发新分析请求。schema错误只暴露允许字段路径/类型；图流程补齐preprocess、analysis、copy_preflight、resolve_design、generate、postprocess、review阶段诊断。恢复预检拒绝使用isError及安全结构化诊断，不能伪装成已受理。

以上验证仅用隔离受控供应商和实际stdio客户端，不触碰消费端原任务或触发真实收费请求。

本契约对应本次用户要求。供应商文档中的历史观察用于适配，不能视为当前真实调用验证。

## 当前目标：参考图优先复刻

最新用户口径：绘图是创意工作，少量不影响表达主旨和关键关系的装饰/几何/渲染差异可接受。
主题配色由Agent按产品图适配；除用户明确指定外，艺术风格保持各原图默认，不随配色自动改变。

用户明确纠正：原始竞品参考图是视觉对齐目标，提示词和分析描述只是辅助。
保留原图构图、版式、对象数量/身份和互动关系，包括包装、道具、污渍、水迹、手部和演示动作。
允许按有依据的增量修改产品文案、尺寸规格、材料和外观，以及全图品牌配色、色调和艺术风格；
这些要求不能改变主要表达、关键动作或反转对照身份；少量无损主旨的装饰变化不自动失败。
此前静物化、删除表现元素、用布局框代替原图的方案已撤回。历史记录保留，不追认为复刻通过。

新任务使用 alignment_policy=reference-creative-v1。生成必须携带完整原图；验收必须同时携带
原始参考图、成图和产品图，并绑定原图/成图/契约哈希。新输入拒绝 layout/rebuild。
scene/instruction 仅补充产品/品牌说明；结构化对象/布局/排除元素的非空覆盖在准备时拒绝。
验收对原图检查结构、对合法增量检查产品/品牌；不得把允许的配色和艺术风格变化判成结构失败。
已有的按需分析、逐图落盘、稳定ID、小样本选择和有预算的单图修订保留。
详细字段、验收指标、迁移及历史恢复边界见 [当前逐图复刻契约](DESIGN-V2.md)。

```mermaid
flowchart LR
    R[冻结原始竞品参考图] --> G[保留构图、对象与互动]
    A[产品属性与品牌风格增量] --> G
    P[用户产品图] --> G
    G --> O[逐图落盘]
    R --> V[对照结构与合法增量验收]
    O --> V
    P --> V
    V --> S[通过 / 待复核 / 需修订]
```

以下保留通用输入/几何/恢复规则及v1历史流程；与上述目标冲突的旧描述不用于新任务。

## 工作区与顺序

MCP 安装根（读取 `.env`）和 Agent 业务工作区（读取图片、写出产物）是独立路径。
启动时显式给出 `--project-root`，安装根凭据不随业务目录变化。当前源码默认任务级工作区：
`inspect_inputs` / `prepare_run` 传绝对 `workspace`，后续用返回的 `run_id`。
传 `--workspace` 保留旧固定模式和 `thread_id` 恢复；迁移及隔离边界见 [TASK-WORKSPACES.md](TASK-WORKSPACES.md)。
不依赖 Host cwd，也不自动猜测 Agent 当前项目。
每个工作区只允许一个活动图执行者（跨进程文件锁）；单图中的生成任务按并发预算运行。
这是单机 SQLite 方案，不支持多机共享网络文件系统上的并发写入。

输入为 `references/<group>/*.jpg|*.png`、`products/*.jpg|*.png`、`brief/*.md`。
图片组名支持 Unicode 字母、数字、下划线及连字符；每组按文件名自然排序，数字 1、2、10。
同一自然序号的大小写/前导零冲突必须重命名；使用 `inspect_inputs` 返回的顺序。
只接受实际 JPEG/PNG 单帧图片，读取 EXIF orientation 后的显示尺寸作为业务尺寸。
拒绝路径穿越、符号链接和工作区外文件。已发布v0.1.2的文件和返回图片限制为50 MiB；v0.1.3默认不限大小，显式max-input-bytes/max-download-bytes才启用。

`prompts/<group>.json` 可缺省；存在时必须是严格 JSON 数组，长度精确匹配图片数。
重复 JSON 键、NaN、未知字段和代码围栏均拒绝。例：

```json
[
  {},
  {
    "scene": "白色背景中摆放用户的红色陶瓷杯，保持参考图构图。",
    "instruction": "只使用 brief 中明确记载的产品规格。"
  },
  {
    "texts": []
  }
]
```

v1 `{}` 保留基础描述，`scene` 完整覆盖画面描述；新版 scene 仅表达产品/品牌属性说明；`texts` 完整覆盖文案块数组（`[]` 清空文字，但不得重排原区域）；
`instruction` 追加要求。文案块包含 `content`、`css` 和 `box`；box 的 x/y/width/height
以原图宽高归一化到 0..1000，必须处于原图边界内。CSS 是给绘图模型的描述数据，不执行 HTML。
准备阶段冻结全部图片、brief 和增量；之后修改原文件不会改变旧 thread，应再次 prepare。
v1 产品图全部作为绘图参考；图片 1 是竞品构图图，后续图片是用户产品图。
v2 的图片角色由参考策略决定，详见上节。

## v1 StateGraph（保留用于历史任务恢复）

```mermaid
flowchart TD
    A[输入冻结与校验] --> B[图像缩放和填充]
    B --> C[LLM 仅描述文案和位置]
    B --> D[LLM 仅描述非文字画面]
    C --> E[严格 JSON 校验与顺序核对]
    D --> E
    E --> F[按序整合基础描述与 Agent 增量]
    F --> G[并发提交绘图任务并保存 task_id]
    G --> H[轮询并持久化供应商结果和原图]
    H --> I[裁剪和恢复原尺寸]
    I --> J[按原顺序命名 artifacts]
```

图状态使用 `@dataclass GraphState`，SQLite `AsyncSqliteSaver` 负责节点 checkpoint；另一个
SQLite 操作日志负责 LLM 缓存、尝试次数、提交意图、task_id 和结果。两个库作用不同。
图像原件、准备图、LLM 原始 JSON、绘图原图放在工作区 `.replicator/`，恢复需要一并保留。
这些数据可能包含业务信息，只留本地；不进入 Git 或交付物。

两类 LLM 节点并行；各自按配置的图片数和实际编码后请求字节数贪心分批。
系统提示要求单个严格 JSON 对象，其 images 数组显式分隔图片对象。
请求携带 `response_format=json_schema` 和 `strict=true`；这是本实现的 structured-output
策略，不向供应商发送未定义的 `structured_output` 字段。返回逐项进行 Pydantic 严格验证，
数量、image_id 及顺序必须与输入完全一致；不靠输出位置猜测丢失图片的身份。
发送前展开 Pydantic 的本地 `$defs`/`$ref`，以兼容供应商转发到 Gemini 的
`generation_config.response_schema`。该转发链路还拒绝 `additionalProperties` 与
`exclusiveMinimum`：出站 schema 对前者使用描述约束，对后者使用 inclusive minimum 加严格大于描述；
完整原始 schema 同时放入系统提示，返回仍使用原始 Pydantic 模型严格校验，
拒绝未知字段和零宽高等不合格结果。出站 schema 是兼容子集，不等价于完整本地验证，不降级自由文本。
文案位置是模型估计值，结构校验不能证明视觉定位准确，真实质量需人工/视觉验收。

## 几何变换

以 `https://api.seedance.nz` 为根，所有 API 使用 `ZHENZHEN_IMAGE_API_KEY`。执行时逐图上传，保持首张参考图与后续产品图顺序。`options.image_model` 支持下表。长边按实际提交画布分档，≤1024 为 1K，≤2048 为 2K，其余最高 4K。型号不追加后缀。

| 型号 | 画布及参数 | 输入上限（含参考图） |
|---|---|---|
| `zhenzhen-image-nb-3`（默认） | aspect_ratio 和大写 resolution | 14 张，10000 字符 |
| `zhenzhen-image-nb-3-lowprice` | 同上，每张 ≤10 MB | 14 张，5000 字符 |
| `zhenzhen-image-g-v2.6-flare`、`zhenzhen-image-g-v2.6-sunburst` | 精确 size、顶层小写 resolution | 16 张，32000 字符 |
| `zhenzhen-image-g-v2.6-lowprice` | 比例 size、小写 metadata.resolution，9:21、1:2、2:1 仅 1K | 16 张，32000 字符 |

NB3 低价版的 5000 字符按最终绘图提示词计算。预检和执行使用同一精简格式，内部复核清单与详细边界保留在本地。参考构图、手部动作、污渍、产品事实、文案、品牌及裁切要求仍随请求发送。

预检会计入已验证的文案或场景缓存。只要已有内容足以判定超限，就返回 `model_input_limit`，不再上传或请求缺失的分析。若刚完成的文案分析已能确定超限，也会在请求场景分析前停止。已执行的分析可能收费。最终提示词恰好 5000 字符可用，超限不提交绘图，不自动截断或换模。

GPT 精确尺寸采用 16 对齐、单边 ≤3840、比例 ≤3:1、面积 655360–8294400。比例型选择补边最少的可用比例，原图等比缩放并居中补边。输出比例偏差 ≤1% 时先归一到画布，裁掉补边并恢复原始尺寸，超出时保留原件供本地处理。
输出保留供应商实际 JPEG/PNG 编码类别；JPEG 处理会重新编码，缩放也不能保证像素无损。
命名为 `<group>_<组内从001开始的编号>_<真实task_id>.png|.jpg`。

## 恢复与副作用

LLM 每批主模型 `zhenzhen/gm-4-hydrogen` 最多尝试三次，之后备用 `zhenzhen/gm-helium` 最多三次。
无效 JSON、数量/顺序错误、截断均计入尝试次数；次数和成功结果持久化，resume 不重置预算。
LLM 缓存按实际分析请求确定，仅修改 Agent 增量可复用反推结果。
HTTP 400/401/403/404/413/415/422 表示需要修正请求或配置，立即阻塞该批次，
不自动重试或切换备用模型；恢复相同请求仍阻塞。其他错误仍遵守上述尝试上限。
LLM 非 200 响应在 `.replicator/errors/<diagnostic_id>.json` 保存限长的脱敏错误字段、
状态码、响应长度和 SHA-256；不保存原始 HTTP 正文、请求头或输入图片。
非 JSON 和超大错误正文只保留元数据。工具错误与操作日志引用 diagnostic_id，
不直接展示上游错误正文。请求 schema 修复会形成新的分析缓存键，旧尝试记录保留。

绘图 POST /v1/image/generations，images 为有序临时链接，不开启提示词优化。get_run 返回 model、request_model 和 resolution。以 task_id、id 或 X-Task-Id 确定唯一回执，含超时响应。GET /v1/image/generations/{task_id} 默认每五秒查询，NOT_START、SUBMITTED、IN_PROGRESS 均未完成。SUCCESS 或 completed 时优先下载 data.result_url，其次 data.data.content.image_url。下载失败沿原任务号恢复。FAILURE 或 failed 表示明确失败。自动复核只在 vision 模式用 Hydrogen 一次，异常转人工。

旧 T8 2.5 和 2.6 只在本地读取回执与产物，不向新服务转发。新任务每个绘图操作总计最多三次 POST 尝试。仅明确未建立连接，或尚未确认成功的任务被明确报告 FAILURE，才按原策略重试。后者可能再次收费。已确认成功后再收到 FAILURE 属于状态矛盾，保留原号并停止重提。
已知 task_id 的超时/查询失败/下载失败只恢复查询或下载，不能重新提交。
无可靠回执的 HTTP 错误、读写超时、标识缺失或冲突，或进程在“提交中”退出，均属于结果未知，
自动停止 POST。通过供应商查询/后台取得原 task_id，再调用 reconcile_submission 绑定并恢复。
若无法找回 task_id，保持阻塞，不宣称框架能在没有供应商幂等键的情况下保证恰好执行一次。

读取正文中途超时，若响应头带唯一可信的 `X-Task-Id`，按该号查询。不要从半截正文猜测号码。完整响应中的标识互相冲突时保持未决。

补绑只使用同一工作区、同一张图、同一次提交的供应商号码。当前工作区可识别的 T8 号码、其他操作号码或以往失败尝试的号码会在外发前被拒绝。补绑查询确认成功时保存成功标记，重启后沿用原号查询下载。临时签名仅用于传图，分析及复核若回显上传链接，即使经过 JSON 转义，也会在写入前被拒绝。复核失败时保留成图并转人工确认。

`execute_run` 是明确的收费执行入口；取消 Host 请求或终止 MCP 不撤销已发生的上游任务。
下次启动后再次 execute 相同 run_id 恢复（固定模式兼容 thread_id）。提交间隙用 durable 意图记录保护，
成功输出下载完成后使用原子写入落盘。最终产物已存在且内容不同时拒绝覆盖。

## 历史 T8 验证边界

最新reference-creative-v1策略通过116项本地测试。A14第06张的蓝色水彩与擦拭关系保留，
少量页眉装饰已被用户明确接受，已登记通过。A15全套按产品主题配色、默认继承各参考艺术风格，
实际进度和结论见 [VALIDATION.md](VALIDATION.md)，不能继续使用此前严格判定作为当前标准。
下方首图记录是早期供应商兼容性验证范围，不能代替当前视觉验收结论。

受控替身与真实 LangGraph/SQLite、官方 MCP SDK stdio 客户端用于验证流程和协议。
2026-10-27 已在 Windows 使用用户级密钥完成首图小样本：gemini-3.8-flash 的文案与画面
严格 JSON 分析各一次成功；gpt-image-2.5-flare-2k 接收一张参考图和一张产品图 Data URL，
一次提交成功，返回 800×1360 PNG 并恢复为 790×1357。
仅此单图范围通过；备用模型成功路径、批量上限、更多尺寸/模型和全面视觉质量尚未验证。
本次供应商结果域名 files.anyroutes.cn 经用户授权仅加入测试启动参数，未扩大全局默认白名单。
v0.1.3采用opt-in-v1：三项启动限制缺省为None，资源返回null，表示不限制；显式正整数才启用相应限制，0/负值非法。未指定token限制时省略max_tokens，供应商上限仍生效。已发布v0.1.2仍采用0阻塞旧策略；不将当前源码行为追认为旧版行为。
下载仅允许显式 HTTPS 域名，无重定向，不向图像 URL 发送 API 密钥；域名还应由部署环境的
网络出口策略限制。应用层 DNS 检查不能独立提供完整网络隔离。

### 指定文案与文字主题的提交前解析（plan version 6）

文字LLM节点保留参考图转录和CSS作为分析证据，不把参考CSS直接当作最终主题。
Agent将明确文案修改提交为`text_replacements: [{"old":"青苹果","new":"橙子","source":"products/my-product.png"}]`。
构造阶段进行不区分大小写的字面替换，保留原box和排版；规则未匹配、重叠、串联、与显式texts冲突时阻止绘图。
替换后的最终texts标记为explicit_replacement，提交前检查旧值不残留、新值存在，并为每条规则添加成图验收项。
自然语言instruction依然可用，但精确产品标签等必须通过结构化替换或完整texts表达，不能只依赖模型自行解释说明。

Agent指定`design.brand_style.text_color`（六位HEX）时，构造阶段覆盖结构化text块CSS的foreground color，
消除旧CSS的重复color声明，保留字号、字重、坐标和背景。未指定时保留原文字样式，不猜测品牌色。
它独立于文本内容的reference_transcription角色：文字可保持原文，但最终文字颜色应使用品牌色。
提交前逐块校验，出图新增text_theme检查；抗锯齿和自然色差允许，明显保留旧主题字色不通过。
此配置不代表更换艺术媒介，也不对未被结构化为text块的报告影像、印章或场景物体强行改色。
任意自然语言的全部语义无法由静态校验保证；成图仍需视觉验收。

### 文案待修订时的用户选择

已有明确修订信息（例如05的青苹果→橙子）直接执行修订，不重复索取。
若文案处于待修订且缺少修订信息，Agent先说明具体字段并询问用户补充。只有用户明确选择继续不修改时，
该部分文案才沿用原竞品参考配置；无回复不视为同意。将用户选择及回退字段写入此次brief/修订记录。
回退仅针对未确定的文案，不撤销产品身份/花色替换，也不撤销品牌主题及文字颜色适配；保留已有事实支持的修改。
参考图的参数和宣称仍是参考来源，不变成已核实产品事实。不虚构缺失参数，不删除污渍、手或对象互动。
通过新修订任务生成并重新验收，不能直接把旧needs_revision结果改成accepted，也不以此触发无限自动重绘。
现有text_replacements、texts、brand_style与prepare_revision能力即可表达该分支；询问和用户选择由Agent负责，
服务端继续执行结构、文案和文字主题校验。当前05修订信息已明确，不需要启用未确定文案的回退。


## v0.1.8 恢复检查

分析前与绘图提交前均检查同工作区未决回执。出现 conflict_run_id 时先查询该任务的 conflict_index。已有编号沿原任务恢复，未知结果先核对，禁止改大小写、改增量或换系列重试。


旧 v2 任务迁移使用 prepare_analysis_recovery，每项 updates 指定相同 target_image_model。仅迁移未提交图，按图跟随既有恢复链并继承末端冻结输入和成功范围。新任务预检已证明耗尽时可直接准备，无需先执行。

## 分析请求发出后失去响应（v0.1.8 ）

1. `get_run` 出现 `analysis_outcome_unknown` 时，保留原 run_id。调用 `preflight_run`，按 `jobs[].image_id` 找到 `analysis.text` 或 `analysis.visual`。记录该项的 `attempt_id`、型号和次数。即使上次有 HTTP 错误，也不能拿它推断这次结果。不要向外发原图、密钥或原始响应。
2. 让操作者向供应商核对该次分析。调用 `prepare_analysis_recovery` 时沿用原 run_id，固定 request_id，按图提交 updates。将所有未决项的类型和尝试标识放入 `unknown_attempts`。每项只选下列一种处理方式。
   - 已核实成功时，传 `verified_text`（含原 image_id 与完整 texts）或 `verified_visual`（含原 image_id 与非空 scene）。只接受与该次请求对应的可信结果，不能自行估计。服务校验身份和结构后复用，不再请求该项。
   - 确认无法取回且操作者明确接受重复收费风险后，才可传 `accept_duplicate_charge=true` 和对应的 `retry_kinds`。示例仅表示单个 update 的结构，两个占位符取自本次预检，不能照抄。

```json
{
  "image_id": "<原图标识>",
  "unknown_attempts": {"visual": "<该图场景尝试标识>"},
  "accept_duplicate_charge": true,
  "retry_kinds": ["visual"]
}
```

3. 有剩余次数时沿用，前三次主模型，后三次备用。六次已用完才为显式指定项重开有限次数。旧 T8 2.5/2.6 v2 迁移还需逐项传相同的 target_image_model，已有子任务先跟随 recovery_run_id 到末端。终态修复确认 `allow_terminal_http_retry` 不能代替风险确认。
4. 准备只登记一次关联，不联网。并发占锁时等待，原参数和 request_id 重入取原关联。标识过期或状态改变时重新预检。获得执行授权后再对关联任务调用 `execute_run`，原任务及成功图保持不变。


v0.1.8 恢复保护会在发送前一并保存分析意图、原分析键和批次成员，确认成功或确定失败后原子解除未决状态。切换令牌上限或并发前保留原工作区及任务记录。旧任务关联损坏或回执归属冲突时只暂停受影响的图片。先用 `preflight_run` 核对原操作，禁止通过重新冻结、换模型或回滚绕过。

> v0.1.8 在预检、查询、准备、绑定、执行与本地取回前逐图核对关联和回执。准备期间证据变化会撤销本次写入，请重读原任务后离线核对。

**v0.1.8 逐图恢复顺序**

若旧记录只保留部分成员信息，切换令牌上限后可能无法确认分析类型。保留原配置和任务号，先做离线核对。历史绑定丢失时，已记录的任务号仍可能属于其他图。即使状态为 `new`，历史中存在成功、未决或矛盾记录也应暂停。

若父任务提示 `missing_image_receipt`，记录 `conflict_thread_id` 和 `conflict_index`（从 0 开始），用已知的原 `run_id` 查询。可查询不代表可以继续执行。不要把内部线程号当作 `run_id`，也不要换请求号重建任务。向维护者提供错误码和原定位，其他无冲突图片可独立处理。

1. 在原工作区用原 `run_id` 调用 `get_run` 和 `preflight_run`。按 `image_id` 核对原因、原操作和 `recovery_action`。保留已成功图。旧 T8 2.5/2.6 未提交图即使显示 `blocked`，也仅在明确提示可迁移时准备 Seedance 子任务。
2. 迁移会保留可核实的原分析证据。切换令牌上限后先离线预检，已成功或核实的文字不重复请求。六次失败不会因换配置自动清零。只有确认要重试的失败项才列入 `retry_kinds`。未决项先核实对应 `attempt_id`，单独确认重复计费风险后才可选择重试。
3. 即使没有成品，历史任务号仍须与操作键相符。`new` 回执带空任务号或空结果也须暂停。只沿有效 `recovery_run_id` 继续，同参数重入沿用原 `request_id`。父子关联缺失或相互矛盾时停止该图，向维护者报告原任务、图号和错误码。勿补写数据库、直接下载或换号重提。准备不会自动执行，执行前核对授权范围。

> v0.1.8 遇到 `unverified_analysis_history` 时，请操作者恢复原令牌上限后离线预检。遇到 `missing_image_receipt`（含空关联和无效回执）、`legacy_receipt_conflict` 或 `legacy_receipt_unverified` 时，按原图核对操作和任务号，禁止按尺寸或顺序认领结果。遇到 `broken_recovery_link` 时暂停该图，保留原 run_id 和 image_id，核对恢复目标与原工作区。其他可独立核实的图仍可查询。不要换模型、改 request_id 或新建任务绕过。
