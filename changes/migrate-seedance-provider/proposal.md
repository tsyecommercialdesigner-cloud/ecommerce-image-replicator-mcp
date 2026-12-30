# 迁移参考图分析、绘图及成图复核至 Seedance

## Why

现有服务使用 T8 的双密钥、Base64 图片、模型名后缀和异步回执。新供应商使用单密钥、短期素材链接和不同的任务接口。目标是让消费端依旧通过现有 MCP 工具复刻竞品参考图，保留构图、对象与互动关系，最终文件恢复原始像素尺寸。保留工作区、任务历史和成功产物。

## What Changes

以 dev 的 f7f1f5d 为基线。下列模型及密钥由维护者指定。改动限现有 Provider、配置、画布处理、任务记录、工具契约和配套文档与测试。复用现有 LangGraph、SQLite、代理配置与下载校验，不引入新服务、数据库或额外审批步骤。

| 职责 | 请求 model |
|---|---|
| 文案及场景主分析 | `zhenzhen/gm-4-hydrogen` |
| 备用分析 | `zhenzhen/gm-helium` |
| vision 成图复核 | `zhenzhen/gm-4-hydrogen` |
| 默认静态图 | `zhenzhen-image-nb-3` |
| 可选静态图 | `zhenzhen-image-g-v2.6-flare` |
| 可选低价静态图 | `zhenzhen-image-nb-3-lowprice` |
| 可选静态图 | `zhenzhen-image-g-v2.6-sunburst` |
| 可选低价静态图 | `zhenzhen-image-g-v2.6-lowprice` |

### 凭据和图片输入

- 服务根为 `https://api.seedance.nz`。上传、聊天、生成、查询统一使用 Bearer 和 `ZHENZHEN_IMAGE_API_KEY`。复用 config.py 的安装根 .env → 进程环境 → Windows 用户环境优先级。仅缺失时向下查找，沿用空值和重复项报错，不回退至其他供应商密钥，不修改用户环境。离线准备、历史查询、纯本地后处理无须密钥。
- 按 上传契约（本地 `refs/contracts/upload/openapi.yaml`） 逐个 POST /v1/files/upload，发送 multipart 字段 file。检查单文件 50 MB 及型号更严限制。按上传额度处理 429，实际请求使用含签名的完整 URL。一次执行内按内容复用有效链接，保持输入顺序，过期重新上传不触发重复绘图。签名、密钥不进入日志、提示词、任务指纹或对外诊断。下载结果不携带 API 鉴权。
- 保留文本与场景分支、原有主备尝试策略、逐图增量预检和本地结构校验。复核只在 vision 模式使用 Hydrogen，保留手动默认值。聊天 POST /v1/chat/completions，传非流式图文消息，读取 choices[0].message.content。使用下文实测的 image_url 和结构化输出写法，保留截断、缺项和顺序错误诊断。

### 绘图、画布与恢复

- 原有 MCP 参数 image_model 与恢复目标 target_image_model 对新提交仅枚举上表五款。通过 POST /v1/image/generations 提交，图片按现有顺序放入 images。默认单张静态图，不自动启用额外计费的提示词优化，不接入 GIF、分层、视频或自动估价。
- Nano Banana 3（本地 `refs/contracts/images/nano-banana-3-series/openapi.yaml`） 使用 aspect_ratio、顶层大写 resolution，省略 size、n 和 output_format。标准和低价均最多 14 张输入，提示词分别最多 10000 和 5000 字符，低价每张最多 10 MB。超限在上传及付费提交前明确提示，不静默截断或切换型号。
- GPT Image 2.6（本地 `refs/contracts/images/gpt-image-2.6-series/openapi.yaml`） 最多 16 张输入、32000 字符。Flare 和 Sunburst 保留精确 size 与顶层小写 resolution，按指南建议处理 3840 单边、16 对齐、面积及比例。低价版用比例 size 和 metadata.resolution，小写档位，显式 png、n=1，避免 2k/4k 使用仅限 1k 的比例。取消旧型号后缀及 Flare 特例。
- 建议保留实际提交画布长边的 1024、2048 分档点，自动最高 4K，不自动提高至 8K。比例型模型选择可用且补边最少的比例，等比缩放并记录补边，后处理先对齐预期比例再裁掉补边，恢复原宽高。比例不符沿用保留原件和本地恢复流程。实际发送的画布与分析坐标变换须一致。
- 保存 task_id 或 id，超时可用 X-Task-Id 时优先查询，冲突或无可靠回执时保留未决状态。沿用 5 秒轮询 GET /v1/image/generations/{task_id}，受理与成功分开。识别 NOT_START、SUBMITTED、IN_PROGRESS、SUCCESS、FAILURE 以及 GPT 的 completed、failed。校验返回的任务号（若有），优先 data.result_url，兼容 data.data.content.image_url，尽快下载，失败原因脱敏。轮询失败、链接失效或后处理失败不重新绘图。
- 任务身份使用稳定的供应商、模型、素材和请求设置。保留旧版 2.5、2.6、分析及复核记录的本地读取。旧未决回执不得发往新域名，也不得以新任务自动补交。仅对确认未提交的旧图复用现有显式迁移路径，冻结新请求并沿用执行授权边界。

### 第六阶段的修订范围与验收

工作区独立核验发现，短提示词通过接口 Schema 后，实际工作流仍可能无法生成图片。补绑、超时和签名回显也存在正常路径未覆盖的差异。保留前五阶段成果，按 [技术设计](design.md) 补齐以下行为。

- **C1、C3** 人工补绑与正常轮询共享已成功的判定。先排除本工作区明确属于 T8 或另一绘图操作的号码，补绑成功后即使恢复时收到相反终态，原图也只能有一次绘图 POST。
- **C2** 五款模型都要用工作流实际生成的提示词完成模拟出图。NB3 低价版保留 5000 字符上限，精简对外表达并保留构图、互动关系、产品事实和品牌约束。预检与执行使用同一规则，已有回执继续按原操作恢复。
- **W1、W2** 正文读取超时时保留唯一可信的响应头任务号。传图使用完整签名，分析和复核回显的链接无论是否经过 JSON 转义，均不得进入持久记录、诊断、绘图提示词或 MCP 返回。

验收采用现有测试套件、临时工作区和模拟供应商，逐项保留反例与正常对照，统计上传、分析、绘图及查询各自的调用次数。保留原模型、主备与默认复核策略、旧任务和授权边界。无需新增服务、数据库表、审计流程、跨工作区扫描或额外模型调用。历史实测仅证明当时覆盖的能力。

## Evidence

2026-12-30 在维护者授权下，按指定优先级从用户级环境读取密钥。依据 Gemini 契约（本地 `refs/contracts/chat/gemini-series/openapi.yaml`） 的三个请求分支，消息内容只声明字符串。以下为当前账户的实测扩展，保留原始 OpenAPI 原文。

分别上传两张临时合成 PNG。当时三款候选模型各调用一次（Neon 仅为历史试验，现已按维护者要求改用 Hydrogen 复核），无重试。用户消息为一个 text 项和两个按序排列的 `{"type":"image_url","image_url":{"url":"<完整上传链接>"}}` 项。请求包含 stream=false、max_tokens=2048 和 response_format.type=json_schema、json_schema.strict=true。提示中未提供两组数字、颜色或形状。以服务返回的模型名、finish_reason、JSON 解析和两张卡片逐字段有序相等为验收条件。

| 模型 | HTTP | 实际结果 | total_tokens |
|---|---|---|---:|
| Hydrogen | 200 | 两张全对，stop | 2665 |
| Helium | 200 | 两张全对，stop | 2697 |
| Neon | 200 | 两张全对，stop | 2771 |

两次上传均为 HTTP 200。聊天共 8133 tokens，未核对账单金额。此次验证覆盖双图识别及简单 JSON，不证明任意严格 Schema 得到强制执行，也未覆盖实际长图、整条 LangGraph 或复杂复核。五款绘图各以一组合法和一组违规请求通过离线 OpenAPI 对照，未调用绘图服务。

## Impact

新执行需配置统一密钥。继续保护旧工作区、密钥文本和成功文件。保留历史发行手册及旧安装样本的适用检查，更新当前指南、手册校验与秘密扫描。refs/contracts 为本地输入，实施时仅将必要的脱敏样例用于自动化，避免未跟踪文件成为 CI 依赖。不改生产安装、远端配置或发布状态。
