# CONVENTIONS.md — 电商竞品图复刻 MCP 使用约定

> 先读 `replicator://input-contract`。仅当 `provider=seedance` 时使用 `ZHENZHEN_IMAGE_API_KEY`，默认 `zhenzhen-image-nb-3`，可选 `zhenzhen-image-nb-3-lowprice`、`zhenzhen-image-g-v2.6-flare`、`zhenzhen-image-g-v2.6-sunburst`、`zhenzhen-image-g-v2.6-lowprice`。不要追加尺寸后缀。主分析与可选 vision 复核用 `zhenzhen/gm-4-hydrogen`，备用分析用 `zhenzhen/gm-helium`。默认 manual。执行前确认外发素材及费用授权，上传限流先等额度恢复，按原 run_id 查询再继续。禁止输出密钥、签名链接或向新服务提交旧任务号。旧版以当前连接的枚举为准。
>
> 升级后先查原 run_id，已有任务号继续查询，已成功直接复用，结果未知先核对。旧 v2 未提交图使用 prepare_analysis_recovery，逐项传 target_image_model 迁移，获授权后执行关联任务。回滚时保留两代记录，旧客户端不得重放新请求。分析失败先看 terminal_http，单有 HTTP 状态码不代表终态。
>
> `model_input_limit` 表示本地超限，核对该图的输入数、文件大小和完整提示词后调整，禁止自动换模。旧 T8 任务出现 `inspect_original_t8_receipt` 时保留原记录，未决项交原供应商核对。只有 `prepare_unsubmitted_images_with_seedance_and_authorize` 才用 `prepare_analysis_recovery` 显式指定同一个 `target_image_model`，检查返回的新 run_id 后再取得执行授权。

> 遇到分析 `outcome_unknown` 或 `verify_analysis_outcome` 立即暂停该图。用 `preflight_run` 读取对应图和分析项的 `attempt_id`，请操作者核对。仅凭没有绘图编号不能断定分析免费。禁止改增量、迁移、改用备用模型或手填分析绕过核对。核实结果或明确接受重复收费风险后，按指南逐项准备恢复，执行另需授权。

本文件写给调用 `ecommerce-image-replicator` MCP 的消费端 Agent，不是服务端开发约定。
**开始工作前完整阅读[消费端使用手册](./docs/guidebook-of-ecommerce-image-replicator-mcp.md)**，尤其是“错误在哪一阶段，就改对应层”和“只恢复分析/文案失败的图片”。

本文适用于当前源码，共 12 个工具。v0.1.6没有recover_postprocess及代理兼容；v0.1.5还没有分析恢复/预检工具；以当前连接的工具schema和资源策略为准。能力缺失请报告版本差异，不自行改安装/Host配置或反复调用不存在的工具。

## 开始前与费用

- 先发现工具，读取 `replicator://input-contract` 和 `prepare_inputs` Prompt；Prompt不是Tool，不猜Host前缀。
- 有旧run_id先get_run；任务模式新输入显式传业务目录绝对路径。相同冻结输入得到同一稳定ID是正常行为，不删库换ID。
- 准备、预检、查询和恢复准备不提交供应商请求；execute_run可能同时产生LLM分析和绘图费用。not_submitted不等于零费用。只执行用户已授权范围。
- 新策略opt-in-v1的null表示不限额，不因null索取预算。字段/策略不明时报告当前实际值，不翻源码、注册表或遍历Host配置。

## 必须守住的输入与复刻边界

- 原竞品图对齐构图、关键对象和互动，保留污渍、水迹、手部、动作及对照角色。只按有来源事实调整产品属性和品牌主题；无明确风格要求沿用参考风格，允许不改主旨的小幅创意差异。
- 不合成未知规格，不将竞品事实冒充用户产品事实。缺文案修订信息先询问；用户明确坚持不改时才保留未解决的参考文案，产品身份与必要品牌/文字色替换仍保留。
- prompts数组对应整组自然顺序；小样本用selected_image_ids，不缩短原组数组。image_id取实际inspect结果，不用“02”猜ID。

## 遇错先定位阶段

- 使用preflight_run看每图analysis、copy_status、transcription、replacement_rule_source和effective_delta；未知文字标pending，不当成校验已通过。
- copy_replacement_unmatched只修正该图完整delta里的规则。全局默认来自冻结product_context；逐图text_replacements=[]可覆盖不适用默认，其它必要规则及产品/配色必须保留。编辑磁盘文件不会更新旧run。
- 分析失败与重试耗尽用prepare_analysis_recovery，仅选blocked且无绘图receipt的图，指定失败的text/visual。它只准备关联恢复run_id，不执行；同request_id+同参数重试准备，后续跟随recovery_run_id。
- 已成功的7张等已有产物不进入恢复updates；原任务/产物/receipt保留。已提交、unknown、pending等状态沿原操作查询/核查task_id，不能用新任务或分析恢复绕过。
- prepare_revision只用于已有下载并后处理成图的视觉修改；不是分析失败的恢复入口。不能把所有blocked都叫终态，也不能靠反复execute重置分析额度。
- scheduled不是完成。有限间隔查询仍不推进时报告状态和脱敏诊断，不忙循环，不因服务进程多就判断根因或杀进程。

- 尺寸后处理失败且已downloaded时，先核对recover_postprocess及downloaded-local-v1能力；用原run_id和明确image_ids纯本地恢复，不调用execute收尾、不重新绘图、不从日志URL下载raw交成品。新能力已随v0.1.7发布，正式v0.1.6不具备。小幅比例偏差由MCP恢复原图完整宽高；明显偏差、文件缺失或哈希变化按手册诊断处理。

## 隐私、恢复与交付

- 密钥由MCP读取安装根.env并按字段回退环境变量；业务目录不另存密钥，不把密钥、代理认证URL或原始响应放进brief/共享日志。不伪造缺失stderr，不把“没有记录”当成反证。
- 不编辑journal/registry/checkpoint，不递归查找私有Host配置，不擅自改代理/凭据或直接调用API绕过工具拒绝。
- 正式v0.1.6的HTTPX不兼容独立[::1]；v0.1.7提供httpx-bracketed-ipv6-v1，默认保留代理并在客户端兼容合法IPv6绕过规则，不改全局环境。显式直连由操作者设置--proxy-mode direct并重启复核；仍验证证书。不删除所有方括号条目，不把NO_PROXY写进仅读取Key的.env期待生效。
- 保留安装索引、业务工作区完整.replicator、原输入、receipt/checkpoint和成功产物。按image_id汇总原任务与恢复任务，区分生成成功、视觉验收与缺口，不覆盖原成功文件或改标旧失败图。

## 复制到消费项目

将本文件与相邻 `docs/guidebook-of-ecommerce-image-replicator-mcp.md` 一起合并到消费项目根目录；三种约定任选一种，核心正文一致。保留项目已有约定与文件，不能覆盖为MCP服务端的开发流程。仓库docs/为手册维护源，output-docs/docs/为同步交付副本。

>
**逐图恢复顺序**

若旧记录只保留部分成员信息，切换令牌上限后可能无法确认分析类型。保留原配置和任务号，先做离线核对。历史绑定丢失时，已记录的任务号仍可能属于其他图。即使状态为 `new`，历史中存在成功、未决或矛盾记录也应暂停。

若父任务提示 `missing_image_receipt`，记录 `conflict_thread_id` 和 `conflict_index`（从 0 开始），用已知的原 `run_id` 查询。可查询不代表可以继续执行。不要把内部线程号当作 `run_id`，也不要换请求号重建任务。向维护者提供错误码和原定位，其他无冲突图片可独立处理。

1. 在原工作区用原 `run_id` 调用 `get_run` 和 `preflight_run`。按 `image_id` 核对原因、原操作和 `recovery_action`。保留已成功图。旧 T8 2.5/2.6 未提交图即使显示 `blocked`，也仅在明确提示可迁移时准备 Seedance 子任务。
2. 迁移会保留可核实的原分析证据。切换令牌上限后先离线预检，已成功或核实的文字不重复请求。六次失败不会因换配置自动清零。只有确认要重试的失败项才列入 `retry_kinds`。未决项先核实对应 `attempt_id`，单独确认重复计费风险后才可选择重试。
3. 即使没有成品，历史任务号仍须与操作键相符。`new` 回执带空任务号或空结果也须暂停。只沿有效 `recovery_run_id` 继续，同参数重入沿用原 `request_id`。父子关联缺失或相互矛盾时停止该图，向维护者报告原任务、图号和错误码。勿补写数据库、直接下载或换号重提。准备不会自动执行，执行前核对授权范围。

> 遇到 `unverified_analysis_history` 时，请操作者恢复原令牌上限后离线预检。遇到 `missing_image_receipt`（含空关联和无效回执）、`legacy_receipt_conflict` 或 `legacy_receipt_unverified` 时，按原图核对操作和任务号，禁止按尺寸或顺序认领结果。遇到 `broken_recovery_link` 时暂停该图，保留原 run_id 和 image_id，核对恢复目标与原工作区。其他可独立核实的图仍可查询。不要换模型、改 request_id 或新建任务绕过。

请按 `preflight_run` 的逐图 `recovery_action` 操作。即使分析已耗尽，出现 `outside_analysis_recovery` 也须先检查原失败阶段，`preprocess` 应核对冻结输入。`missing_image_receipt` 表示回执缺失，须核对原绘图操作。两者都不能用重开分析恢复。


v0.1.8 的未决分析保护跨令牌上限、并发、分批与恢复范围生效。遇到 `outcome_unknown` 时按原 `attempt_id` 核对，不得通过改参数重新冻结来重试。若 `attempt_image_ids` 包含多张图，先核对原批次全部成员，在同一次准备中逐图提交核对结果。已有 `recovery_run_id` 时沿该任务查询。只有明确接受重复收费风险才可请求重试，执行仍需另获授权。

### 本机维护

使用已核实的固定版本维护副本。成员按对应版本 MANUAL 第 2、5 节操作。首次安装用 `install.ps1`，仅选择空目录。启动异常先用 `diagnose.ps1 -ProjectDir <安装目录>`，有本次记录时加 `-Record`。只报告脱敏阶段、未验证项和下一步，勿查源码、遍历宿主配置或提交生成任务。诊断不会修复或验证远端凭据。停服后按授权运行 `uninstall.ps1`，保留密钥、状态、工作区、图片和恢复资料，注册项另行确认。已有任务先按原标识只读查询。
