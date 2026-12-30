# 迁移任务与验收

## 1. 配置与契约

- [x] 1.1 改造 config.py、.env.example 和 Provider。以伪密钥验证 .env、进程、Windows 用户三级覆盖与缺失、空值、重复项，确保不回退旧密钥，未授权阶段零外发。
- [x] 1.2 同步 models.py、server.py、输入契约和恢复参数。用 MCP 发现测试核实五款枚举、默认 NB3、三个 Gemini 角色及手动复核默认值，旧任务仍可查询。

## 2. 上传、分析与复核

- [x] 2.1 在现有 HTTP 客户端接入单文件上传。模拟签名保留、输入顺序、内容复用、到期、限流、超限、无效响应及敏感信息脱敏。上传失败不得提交绘图。
- [x] 2.2 按双图实测方式适配 provider.py、analysis.py、design.py 和工作流。用模拟回执验证主备切换、Hydrogen 独立复核、手动跳过、JSON 乱序、截断、结构不符、原有增量规则及缓存身份。签名轮换不得改变任务身份。

## 3. 五款静态图与画布

- [x] 3.1 复用现有几何与后处理函数，按型号选择合法比例或精确尺寸。覆盖分档边界、低价版比例例外、790×857、长图及补边还原，用输出像素和裁切区域验证无拉伸、无内容丢失。
- [x] 3.2 用脱敏固定样例测试五款的字段位置、大小写、图片与提示词上限、PNG 及错误参数。禁止旧后缀、静默换模及额外提示词优化。测试不依赖本机私有文件。

## 4. 异步回执与旧任务

- [x] 4.1 适配新提交、轮询和下载。覆盖不同 ID 来源、超时响应头、冲突、重启、两种终态命名、缺失结果、链接失效及错误脱敏。验证提交结果未知时零自动重放。
- [x] 4.2 复用现有路由、回执及恢复检查。以旧 2.5、2.6 和新任务混合样例验证不会把旧 ID 发给新服务，不覆盖原图或成功产物，仅明确未提交项可按授权迁移。

## 5. 文档与复验

- [x] 5.1 更新接口说明、操作手册、README、消费端指南和对应校验脚本，保留历史记录。区分供应商声明、已实测扩展和未验证能力。按手册规范复核并离线执行手册检查。
- [x] 5.2 在隔离测试目录运行受影响的配置、Provider、工作流、恢复、MCP 与手册测试，补做 Ruff、mypy、文档和秘密检查。记录结果及未覆盖项，默认不追加收费调用。真实绘图另行授权。

## 6. 独立核验后的集中修复

以下各项均须将反例和正常对照写入仓库永久回归测试。使用临时工作区、伪密钥、模拟供应商及合成图片，复用现有测试模块。前五阶段的勾选仅记录原实施进度。

- [x] 6.1 **C1** 在 server.py 补绑时沿用 workflow.py 的成功标记。在 test_mcp.py 或 test_provider.py 经真实工具入口和 ImageWorkflow 模拟首次提交超时、补绑成功、重启后同号失败。修复前确认出现第二次绘图 POST，修复后与正常轮询先成功但缺下载链接、再失败的对照均只提交一次，保留原号和成功标记。另验在途转成功仍可下载。
- [x] 6.2 **C2** 统一 design.py、recovery.py、workflow_v2.py 的预检和实际提示词。用 test_adaptation.py、test_analysis_recovery.py 或 test_contracts.py 复现 790×857、单产品图、空 texts、单字符 scene 及缺省分析两个样例，覆盖先分析两次才被拦下的问题。另用常用文案与品牌增量核对五款实际请求、语义约束、一次成图和原尺寸还原。覆盖低价 NB3 的 5000 与 5001 字符、已知超限零上传零分析、分析后超限零绘图、旧回执恢复不重提。
- [x] 6.3 **C3** 在 server.py 和现有 receipts.py 归属检查范围内处理误绑。test_mcp.py 或 test_analysis_recovery.py 用同工作区不同图的 T8 2.6 Flare pending 与新 unknown，覆盖直接补绑旧任务、给新任务误填旧号及其他操作号码。断言冲突时零外发、原记录与成功产物不变。正确新号经查询仍可补绑。
- [x] 6.4 **W1、W2** 在 provider.py 处理正文读取超时及 JSON 转义回显。test_provider.py 用模拟响应流覆盖完整 504、同头半途 ReadTimeout、缺号和冲突号，断言可用时查询原号，否则保持未决，均无第二次 POST。另用虚构签名覆盖分析与复核的明文及转义斜杠回显，核对诊断文件、llm、design、复核记录、提示词及 MCP 返回均无泄漏。正常传图保留完整签名和顺序，合法输出可用。
- [x] 6.5 **集中复验** 完成 6.1–6.4 后按下列命令离线运行受影响测试和静态检查，核对操作指引与实际恢复行为，按需修正文档。在 progress.md 记录各反例与正常对照的测试位置、结果、未覆盖项和临时资源清理情况。保留原独立核验记录，不将模拟结果表述为真实服务验收。

### 第六阶段离线复验命令

在仓库根目录使用已有开发环境。定向复现时可用 pytest 的 `-k` 筛选相应用例。阶段收尾执行以下检查，逐条核对退出码。

```powershell
uv run --offline --no-sync python -m pytest -q -rs tests/test_provider.py tests/test_mcp.py tests/test_workflow.py tests/test_adaptation.py tests/test_analysis_recovery.py tests/test_contracts.py tests/test_postprocessing.py
uv run --offline --no-sync ruff check src tests
uv run --offline --no-sync ruff format --check src tests
uv run --offline --no-sync python -m mypy src
git diff --check
```
