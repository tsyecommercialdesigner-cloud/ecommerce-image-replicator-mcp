# TypeScript 代码风格指南

规范性要求见 [spec.md](spec.md)。仅在项目包含 TypeScript 源码或脚本时适用；纯指令 Skill 和其他语言项目无需引入 TypeScript 工具链。

## 命名与文件

- 自有源码文件默认 kebab-case，例如 `task-result.ts`；测试默认同名加 `.spec.ts`。既有框架、生成器或测试框架要求其他名称时记录依据并保持一致，不机械重命名。
- 变量与函数 camelCase，类和接口 PascalCase，不变配置常量 SCREAMING_SNAKE_CASE；布尔变量使用 is、has、can、should 等表达含义的前缀。
- 技能入口仍固定为 `SKILL.md`，规范入口为 `spec.md`；语言源码命名规则不覆盖这些格式要求。

## 函数与注释

- 函数保持单一职责，默认不超过 30 个非空非注释行；超过时先考虑拆分，确需保持完整流程时说明理由并评审。
- 参数默认不超过 4 个，更多时使用具有明确类型的参数对象。
- 对外 public 方法提供 JSDoc，说明用途、参数、返回及重要错误；内部注释解释原因与约束，避免复述代码。删除失效的注释代码，禁止空 catch 吞错。

## 类型与配置

- 自有代码禁止用 any 逃避校验，未知输入用 unknown 并收窄；Record<string, unknown> 只适用于真实的键值对象，不是任意值的替代。
- 纯数据结构优先 interface，可选属性使用 `?`；区分字段缺失与字段存在但值为 undefined，协议要求后者时保留其语义。
- 默认以 enum 表达命名枚举；已有契约采用联合字面量或 const 对象时按兼容性保留并说明选择，不将不同表示机械互换。
- 秘密、账号凭据和环境相关 URL、端口不硬编码；允许经说明的非秘密默认值，并提供配置入口。

## 日志与错误

- 使用项目日志与错误约定，诊断不得污染机器可读输出；MCP stdio 的 stdout 仅供协议使用。
- 不强制所有项目依赖 NestJS。采用 NestJS 时使用其 Logger；HTTP 层按语义使用适用的异常类。MCP 层遵循 MCP 错误契约，Skill 脚本遵循退出码与输出契约。
- 普通 TypeScript 可使用类型化领域错误或 Error，再在边界映射并脱敏；不得为套用框架习惯丢失原始诊断或改变接口语义。

## 验证

使用项目锁定的格式、lint、类型检查和测试入口；如未配置则明确缺口，不声称 AI 或规则文件保证了命名、注释和返回格式。生成代码与人工代码接受相同检查。

## pnpm 与严格类型检查

新项目默认 pnpm；在 package.json 的 packageManager 中填写真实确定版本并提交 pnpm-lock.yaml。CI 与本地使用相同版本，通过 `pnpm install --frozen-lockfile` 安装，锁不一致即失败。源码构建阶段必须安装开发依赖，必要时显式 `--prod=false`；仅无构建的运行安装可用 `--prod`。生命周期构建权限按实际版本和依赖审查，不全局绕过限制。
已有 npm 项目可继续 `npm ci` 和 package-lock.json；记录依据、版本和验证，不同时维护同一项目的多个竞争锁文件。包管理器解决依赖复现，类型严格性由编译器与检查配置落实。

在实际 tsconfig 中合并如下要求，继承配置不得将 strict 子检查悄悄关闭；例外须具体说明与验证：

```json
{
  "compilerOptions": {
    "strict": true
  }
}
```

将 TypeScript 作为锁定开发依赖，实际 package.json 配置 typecheck 脚本，常见单项目入口为 `tsc --noEmit`；project references 等布局采用经验证的等效命令。CI执行 `pnpm run typecheck` 并检查退出码，仅转译或打包成功不能代替类型检查。外部JSON和工具参数仍需运行时校验；不以 any、无依据断言或忽略注释绕过错误。

参考：[pnpm 安装](https://pnpm.io/cli/install)、[TypeScript strict](https://www.typescriptlang.org/tsconfig/strict.html)。
