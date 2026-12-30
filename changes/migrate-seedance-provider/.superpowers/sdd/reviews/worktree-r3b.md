# 第六阶段修复后独立复核

2026-12-30，Revision 3，工作区基线与 HEAD 均为 `f7f1f5ddf229ce33782b343523f3c3c8db7b4d12`。本记录仅覆盖未提交工作区，不代替正式提交范围评审。

**暂缓归档。** 6.2 通过。6.4 修复了上轮的斜杠转义反例，但 W2 仍有一种等价 JSON 表示会写入本地诊断。6.5 已有回归通过，需补这一组对照。

## 6.4 与 6.5 需要补齐的 W2 反例

依据为 specs/seedance-provider/spec.md 第 31–33 行。provider.py 第 309 行在非 200 分支记录错误。diagnostics.py 第 18 行仅还原斜杠，若冒号也被转义，原链接前缀和第 42 行的 URL 匹配都失效。

复用 tests/test_provider.py 第 845 行的 test_upload_echo_never_persisted，仅在内存中将 unicode 样例的转换替换为以下两行，分别传入 review=False、True 及 status=400、200。

~~~python
raw = raw.replace("https://", r"https\u003a\u002f\u002f")
assert json.loads(raw) == reply
~~~

两条 HTTP 400 路径都未省略回显，虚构签名可在 .replicator/errors 下的诊断 JSON 读到。检查的 llm、design、review、job_result 记录和服务状态均无该签名。两条 HTTP 200 对照通过。该结果只证明模拟响应下的本地残留，未观察真实供应商响应或真实密钥泄漏。

建议只在已有脱敏函数内处理。检查包含转义的回显时，若无法排除签名链接就省略该字段，保留状态码、诊断编号和普通错误消息。将上述等价表示加入原参数表，保留既有正常对照，无须新增阶段或存储机制。

## 6.2 与其他对照

- 在临时工作区用 HTTPX MockTransport 先生成可复用的分析缓存。34 个文案框和最短场景对应 5218 字符。仅命中文案及仅命中超长场景时，预检均为 blocked，执行均返回 model_input_limit，HTTP 请求列表均为空。无缓存时只上传并执行一次文案分析，未继续分析场景或绘图。
- 12 框对照的最短提示词为 2666 字符，仅补缺失场景后模拟绘图一次。两项均已缓存时无新增分析。5000 与 5001 字符边界回归通过。
- 明文、转义斜杠、Unicode 斜杠的原回显样例和普通合法响应通过。新增混合斜杠与转义连接符对照未发现签名残留。
- 按 progress.md 末尾的定向 pytest 命令独立执行，80 项通过，235 项未选，耗时 56.66 秒。上述额外反例单独执行，未计入这 80 项。Ruff 检查及格式、mypy src、文档检查、聚焦秘密扫描、git diff --check 和四份 Spec Superflow 规划校验均通过。

本次专用临时目录已清理。未调用真实供应商，未改生产安装、实现、测试文件、任务状态或 Git 索引。工作流仍为 executing，正式评审回执与主规范同步均未完成。
