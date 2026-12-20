# AGENTS.md

给 AI 编码代理的最小必要上下文。

## 项目速览

- 项目：`social-mcp`，面向海内外社媒（当前为小红书、X）的 MCP 服务，提供登录、登录态检查、基于登录态的帖子搜索与结构化 Markdown 导出，以及 X 草稿式发帖 UI 自动化。
- 技术栈：Python 3.11+、uv、官方 `mcp` Python SDK（`MCPServer`，stdio 传输）、Playwright 仅作 CDP 客户端。
- 登录判定：小红书通过 `/explore` 页面状态 `window.__INITIAL_STATE__.user.loggedIn`（游客态也会下发 `web_session`，不能只看 cookie）；X 通过 `auth_token` cookie。逻辑位于 `src/social_mcp/platforms/`。
- 文档：用户侧用法与环境变量见 [README.md](README.md)。

## 不能破的约定

1. **复用本机 Chromium 内核**：只探测并启动用户已安装的 Chrome / Edge / Chromium，不下载 Playwright 浏览器，不执行 `playwright install`，不引入 Node / npm 运行时。
2. **独立 profile**：始终使用 `SOCIAL_MCP_HOME/profiles/<浏览器名>`（默认 `~/.social-mcp/profiles/...`），绝不读写用户日常浏览器 profile。
3. **不泄露登录凭据**：工具返回与日志中不得出现 cookie 值、账号密码或 token；`check_login` 只返回登录布尔状态与必要元信息。
4. **登录必须由用户手动完成**：不得自动填写账号密码、自动过验证码或绕过风控；`open_login` 只负责打开可见窗口与登录页。
5. **默认 dry run，用户明确授权才真发帖**：`prepare_post` 默认 `dry_run=true`，只填入编辑器不点击 Post；仅在用户明确说“允许发帖”“可以发帖”“确认发布”等授权语时才可传 `dry_run=false`。禁止自动重试发布；已有未发送草稿不得覆盖。
6. **stdio 输出干净**：MCP 协议的 stdout 只能由 SDK 写入；日志与诊断一律走 stderr 或 `logging`，不要 `print`。
7. **懒加载重依赖**：`playwright` 只在真正操作浏览器时导入，保持 `browser_status`、`list_platforms` 与测试收集的冷启动速度。
8. **中文注释与文档**：代码注释、docstring、README、错误提示统一中文；文档不使用破折号堆叠，只陈述当前已验证行为。

## 目录结构

| 路径 | 职责 |
| --- | --- |
| `src/social_mcp/cli.py` | 命令行入口：`serve`、`doctor`、`--version` 与日志配置 |
| `src/social_mcp/server.py` | MCP 协议层：只注册工具并转发到服务层 |
| `src/social_mcp/services/auth.py` | 登录、登出态检查与平台列表 |
| `src/social_mcp/services/posting.py` | 发帖编排：dry run 草稿填入、显式授权发布、媒体与登录校验 |
| `src/social_mcp/services/search.py` | 搜索编排、帖子去重与结构化 Markdown 导出 |
| `src/social_mcp/services/runtime.py` | 浏览器串行锁、CDP 连接、实例状态与关闭 |
| `src/social_mcp/models.py` | 跨平台帖子记录 `PostRecord` |
| `src/social_mcp/browser/launcher.py` | 浏览器探测、分离进程启动、CDP 端口自发现、Playwright 接入 |
| `src/social_mcp/platforms/base.py` | 平台元数据、URL 匹配、适配器基类 |
| `src/social_mcp/platforms/x.py` | X 登录判定、搜索结果抓取、发帖编辑器填入与 Post 按钮点击 UI 自动化 |
| `src/social_mcp/platforms/xiaohongshu.py` | 小红书页面状态登录判定与搜索结果抓取 |
| `src/social_mcp/config.py` | `SOCIAL_MCP_HOME` 路径解析 |
| `src/social_mcp/errors.py` | 可预期错误，工具层转为 `ToolError` |
| `tests/` | 离线单元测试、MCP stdio 端到端测试、真实浏览器集成测试 |

## 常用命令

```shell
uv sync
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
SOCIAL_MCP_INTEGRATION=1 uv run pytest -m browser
```

## 改动须知

- 新增平台：在 `platforms/` 新建适配器并继承 `PlatformAdapter`，注册到 `platforms/__init__.py`，补充登录判定、URL 匹配与必要的 UI 自动化测试。
- 新增 MCP 工具：`server.py` 只做参数转发与错误转换，业务逻辑放到 `services/`，站点特定逻辑放到 `platforms/`。
- 新增或修改发帖自动化：默认必须是 dry run，只有 `dry_run=false` 且在用户明确授权后才点击发布；发布结果不确定时不得自动重试；复用 `services/runtime.py` 的串行锁与连接管理；更新对应平台选择器测试与真实浏览器集成测试。
- 搜索与导出：搜索为只读操作，复用 `services/runtime.py` 的串行锁与 CDP 连接，在临时标签页执行；返回结构化结果并保存 Markdown 到 `SOCIAL_MCP_HOME/exports/`。不得返回 cookie 或原始页面 HTML。
- 修改浏览器启动参数或 profile 逻辑后，必须跑真实浏览器集成测试，确认分离进程、CDP 接入与跨重启 cookie 持久化仍然成立。
